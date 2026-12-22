"""Budget control and cost guardrails: levels, thresholds, who acts, alerts, policies and the findings they raise (offline)."""
import json
import re
import unittest
from datetime import date, datetime, timedelta, timezone

from support import FIVE_ALERTS, SUB_A, SUB_B, budget, configure, cost_alert, empty_raw, load_tool, resource_id, tag_filter

NOW = datetime(2026, 11, 19, 7, 0, tzinfo=timezone.utc)  # a Thursday, 19 of 30 days
VM = "microsoft.compute/virtualmachines"
ACTION_GROUP = f"/subscriptions/{SUB_A}/resourceGroups/rg/providers/microsoft.insights/actionGroups/ag-finops"


def service_filter(name):
    return {"dimensions": {"name": "ServiceName", "operator": "In", "values": [name]}}


class ControlCase(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool("finops_cost_control")
        self.config = configure(self.tool)
        self.periods = self.tool.review_periods(NOW.date())

    def raw(self, resources=(), **extra):
        daily, day = [], self.periods["daily_start"]
        while day <= self.periods["today"]:
            daily.append({"Cost": 100.0, "UsageDate": int(day.strftime("%Y%m%d")), "ServiceName": "Storage", "PricingModel": "OnDemand", "Currency": "USD"})
            day += timedelta(days=1)
        monthly = [{"Cost": 3000.0, "BillingMonth": "2026-10-01T00:00:00", "ResourceGroupName": "rg-a", "ServiceName": "Storage", "Currency": "USD"}]
        return empty_raw(**{"cost": {SUB_A: {"daily": daily, "monthly": monthly, "resources": list(resources)}}, **extra})

    def snapshot(self, config=None, **extra):
        return self.tool.build_snapshot(self.raw(**extra), config or self.config, self.periods, NOW, {})

    def control(self, *budgets, periods=None, **extra):
        return self.tool.cost_control(self.raw(budgets=list(budgets), **extra), self.config, periods or self.periods, "USD")

    def rows(self, *budgets, **extra):
        return {b["name"]: b for b in self.control(*budgets, **extra)["budgets"]}

    def chat(self, snapshot, view="alerts"):
        return self.tool.query_view(snapshot, {"view": view, "limit": 15})


class BudgetTests(ControlCase):
    def test_the_level_comes_from_the_id_and_the_filter(self):
        both = {"and": [tag_filter("Project", "Shop"), service_filter("Storage")]}
        rows = self.rows(budget("sub", 1000, 100), budget("group", 1000, 100, rg="rg-Data"), budget("tagged", 1000, 100, only=tag_filter("CostCenter", "CC-1")),
                         budget("both", 1000, 100, only=both), budget("service", 1000, 100, only=service_filter("Storage")), budget("odd", 1000, 100, only={"not": {"tags": {}}}),
                         rgs={SUB_A: {"rg-data": {"name": "rg-Data", "tags": {}}}})
        self.assertEqual({k: b["level"] for k, b in rows.items()}, {"sub": "subscription", "group": "resource_group", "tagged": "tag", "both": "tag", "service": "filter", "odd": "filter"})
        self.assertEqual({k: rows[k]["scope"] for k in ("sub", "group", "tagged", "both")}, {
            "sub": "subscription Prod", "group": "resource group rg-Data (subscription Prod)", "tagged": "tag CostCenter = CC-1 (subscription Prod)",
            "both": "tag Project = Shop and ServiceName = Storage (subscription Prod)"})
        self.assertEqual(rows["both"]["query"], both)
        self.assertIsNone(rows["odd"]["query"])  # an unknown filter is never sent as "no filter"

    def test_the_highest_threshold_crossed_sets_who_acts_and_the_next_step(self):
        cases = {"quiet": (100, 300, ""), "half": (550, 850, "actual_50"), "plan": (600, 950, "forecast_90"), "review": (850, 1050, "actual_80"),
                 "decide": (850, 1200, "forecast_110"), "escalate": (1010, 1500, "actual_100")}
        control = self.control(*[budget(name, 1000, spent, forecast) for name, (spent, forecast, _) in cases.items()])
        rows = {b["name"]: b for b in control["budgets"]}
        self.assertEqual({k: b["step"] for k, b in rows.items()}, {k: v[2] for k, v in cases.items()})
        self.assertEqual([b["name"] for b in control["budgets"]][:4], ["escalate", "decide", "review", "plan"])
        self.assertEqual({k: rows[k]["who"] for k in ("plan", "review", "decide", "escalate")},
                         {"plan": "Budget owner", "review": "Budget owner and FinOps lead", "decide": "Department head and FinOps", "escalate": "Department head and Finance"})
        self.assertFalse(rows["half"]["act_now"])  # 55% spent with 63% of November gone: on pace
        ahead = self.rows(budget("fast", 1000, 750, 850))["fast"]
        self.assertTrue(ahead["act_now"])
        self.assertIn("75% is spent and 63% of the period has passed", ahead["do"])

    def test_the_operator_of_the_alert_decides_at_the_exact_threshold(self):
        self.assertEqual(self.rows(budget("b", 1000, 800, 810, operator="GreaterThan"))["b"]["step"], "actual_50")
        self.assertEqual(self.rows(budget("b", 1000, 800, 810))["b"]["step"], "actual_80")

    def test_a_missing_azure_forecast_is_unknown_and_crosses_nothing(self):
        row = self.rows(budget("new", 1000, 0.0))["new"]
        self.assertEqual((row["forecast"], row["forecast_pct"], row["status"], row["rank"]), (None, None, "ok", 0))
        snapshot = self.snapshot(budgets=[budget("new", 1000, 500.0)])
        self.assertEqual(self.chat(snapshot)["rows"][0]["forecast"], "unknown")
        self.assertIn(">Unknown<", self.tool.render_html(snapshot))

    def test_only_a_live_monthly_budget_without_filter_covers_its_subscription_or_adds_to_the_total(self):
        partial = [budget("group", 9000, 10, rg="rg-a"), budget("tagged", 9000, 10, only=tag_filter("CostCenter", "CC-1")), budget("yearly", 90000, 10, grain="Annually"),
                   budget("past", 9000, 10, window={"startDate": "2026-01-01T00:00:00Z", "endDate": "2026-10-01T00:00:00Z"})]
        snapshot = self.snapshot(budgets=partial)
        self.assertEqual((snapshot["budget_total"], [x["name"] for x in snapshot["no_budget"]]), (0.0, ["Prod"]))
        self.assertIn("No monthly budget visible: Prod", [f["title"] for f in snapshot["findings"]])
        snapshot = self.snapshot(budgets=partial + [budget("whole", 5000, 10)])
        self.assertEqual((snapshot["budget_total"], snapshot["no_budget"]), (5000.0, []))

    def test_a_management_group_budget_follows_the_same_rule(self):
        config = dict(self.config, management_group="mg-1")
        filtered, yearly = budget("tagged", 9000, 10, mg="mg-1", only=tag_filter("CostCenter", "CC-1")), budget("yearly", 90000, 10, mg="mg-1", grain="Annually")
        snapshot = self.snapshot(config, budgets=[filtered, yearly])
        self.assertEqual((snapshot["budget_total"], len(snapshot["no_budget"])), (0.0, 1))
        self.assertEqual({b["name"]: b["scope"] for b in snapshot["budgets"]}["tagged"], "tag CostCenter = CC-1 (management group mg-1)")
        quick = lambda *budgets: self.tool.light_snapshot(self.raw(budgets=list(budgets)), config, self.periods, NOW, {}, "alerts")["no_budget"]
        self.assertEqual([x["name"] for x in quick(filtered, yearly)], ["Prod"])
        whole = budget("whole", 5000, 4900, 6000, mg="mg-1")
        self.assertEqual((self.snapshot(config, budgets=[filtered, whole])["budget_total"], quick(filtered, whole)), (5000.0, []))
        # its cost is not read, and the report says why instead of blaming the coverage
        self.assertIn("Not read for this kind of budget", self.tool.render_html(self.snapshot(config, budgets=[whole])))

    def test_the_period_and_the_elapsed_time_follow_the_grain(self):
        period = self.tool.budget_period
        self.assertEqual(period("Monthly", date(2025, 3, 1), date(2027, 1, 19)), (date(2027, 1, 1), date(2027, 1, 31)))
        self.assertEqual(period("Quarterly", date(2025, 2, 1), date(2027, 1, 19)), (date(2026, 11, 1), date(2027, 1, 31)))
        self.assertEqual(period("Annually", date(2025, 4, 1), date(2027, 1, 19)), (date(2026, 4, 1), date(2027, 3, 31)))
        self.assertEqual(period("BillingMonth", None, date(2027, 1, 19)), (None, None))

    def test_only_non_production_is_proposed_for_stopping_and_only_over_budget(self):
        prod, dev = resource_id("rg-prod", "vm-prod", VM), resource_id("rg-dev", "vm-dev", VM)
        rgs = {SUB_A: {"rg-prod": {"name": "rg-prod", "tags": {"Environment": "Production"}, "managed_by": ""}, "rg-dev": {"name": "rg-dev", "tags": {"environment": "non-prod"}, "managed_by": ""}}}
        spent_now, spent_before = {(prod, "Virtual Machines"): 900.0, (dev, "Virtual Machines"): 150.0}, {(prod, "Virtual Machines"): 600.0, (dev, "Virtual Machines"): 150.0}

        def card(spent, only_prod=False):
            b = budget("b", 1000, spent, spent)
            return self.rows(b, rgs=rgs, budget_costs={b["id"]: {"now": {k: v for k, v in spent_now.items() if not only_prod or k[0] == prod}, "before": spent_before}})["b"]

        over = card(1050)
        self.assertIn("stop or scale down 1 non-production resource (150\u00a0USD this period). Production is never stopped.", over["auto"])
        self.assertEqual([(d["name"], round(d["growth"] or 0)) for d in over["drivers"]], [("vm-prod", 50), ("vm-dev", 0)])
        self.assertIn("production is never stopped", card(1050, only_prod=True)["auto"])
        self.assertNotIn("stop or scale down", card(850)["auto"])


class AlertTests(ControlCase):
    def test_missing_and_additional_alerts_and_who_is_notified(self):
        row = self.rows(budget("b", 1000, 100, 200, alerts=(("Actual", 80), ("Actual", 95)), emails=["a@example.com", "b@example.com"], roles=["Owner"], groups=[ACTION_GROUP]))["b"]
        self.assertEqual((row["missing"], row["extra"]), (["actual_50", "forecast_90", "forecast_110", "actual_100"], ["actual_95"]))
        self.assertEqual(self.tool.recipients(row["notifications"]), "2 email addresses, role Owner, action group ag-finops")

    def test_azure_accepts_five_alerts_of_each_type_so_the_room_is_counted_by_type(self):
        def note(*alerts):
            return re.findall(r"Replace [^.]+\.", self.tool.alert_chips(self.rows(budget("b", 1000, 100, 200, alerts=alerts))["b"]))
        actual, forecast = [("Actual", v) for v in (60, 70, 80, 90)], [("Forecasted", 100), ("Forecasted", 125)]
        self.assertEqual(note(*actual, *forecast), ["Replace one actual alert to make room: Azure accepts five of each type."])  # 50% and 100% are missing
        self.assertEqual(note(*actual[:2], *forecast), [])
        self.assertEqual(note(*FIVE_ALERTS, *[("Forecasted", v) for v in (95, 100, 105)]), [])
        self.assertEqual(note(*[("Forecasted", v) for v in (95, 100, 105, 120, 130)]), ["Replace 2 forecast alerts to make room: Azure accepts five of each type."])

    def test_the_answer_names_the_alerts_that_were_crossed_and_says_nobody_only_without_them(self):
        forecast = budget("forecast", 1000, 700, 1380, alerts=(("Forecasted", 100), ("Forecasted", 125), ("Forecasted", 150)), groups=[ACTION_GROUP])
        actual = budget("actual", 1000, 700, 1380, alerts=(("Actual", 60),), emails=["a@example.com"])
        silent = budget("silent", 1000, 850, 900, alerts=(("Actual", 80), ("Actual", 95)), groups=[ACTION_GROUP])
        silent["properties"]["notifications"]["Actual_80_0"]["enabled"] = False
        snapshot = self.snapshot(budgets=[forecast, actual, silent])
        rows = {r["budget"]: r for r in self.chat(snapshot)["rows"]}
        self.assertEqual(rows["forecast"]["told"], "action group ag-finops, at forecast 100% and forecast 125%; no alert is set at forecast 110%")
        self.assertEqual(rows["actual"]["told"], "1 email address, at actual 60%; no alert is set at forecast 110%")
        self.assertEqual(rows["silent"]["told"], "nobody: no alert is set at actual 80% and no other was crossed")
        self.assertEqual((rows["silent"]["missing_alerts"], snapshot["budget_control"]["silent"]), ("all five", 1))
        self.assertNotIn("@", json.dumps(self.chat(snapshot)))  # the chat counts the addresses, the report lists them
        self.assertEqual(self.tool.render_html(snapshot).count("so nobody was told"), 1)

    def test_a_long_answer_keeps_the_urgent_budgets_and_names_the_rest(self):
        budgets = [budget(f"over-{i}", 100, 150, 200, rg=f"rg-{i}") for i in range(3)] + [budget(f"plan-{i}", 100, 10, 95, rg=f"rg-p{i}") for i in range(3)] + [budget(f"calm-{i:02}", 100, 10, 20) for i in range(20)]
        out = self.tool.query_view(self.snapshot(budgets=budgets), {"view": "alerts", "limit": 50})
        self.assertLessEqual(self.tool.response_bytes(out), self.tool.TRANSPORT_BYTES)
        self.assertEqual([r["budget"] for r in out["rows"]][:6], ["over-0", "over-1", "over-2", "plan-0", "plan-1", "plan-2"])
        self.assertTrue(all("automation" in r for r in out["rows"][:3]))  # only the texts that the skill already has are dropped
        self.assertEqual((out["transport_capped"], out["rows_total"]), (True, 26))
        self.assertRegex(out["not_shown"], r"^calm-\d\d, .* and \d+ more$")

    def test_alerts_of_this_period_are_told_apart_and_dismissed_ones_ignored(self):
        alerts = [cost_alert("b", "Budget", 0.8, "2026-11-01", "2026-11-12"), cost_alert("b", "BudgetForecast", 1.1, "2026-11-01", "2026-11-18"),
                  cost_alert("b", "Budget", 1.25, "2026-09-01", "2026-09-28"), cost_alert("b", "Budget", 0.5, "2026-11-01", "2026-11-08", status="Dismissed")]
        control = self.control(budget("b", 1000, 850, 1200), alerts=alerts)
        self.assertEqual([(a["type"], a["threshold"], a["current"]) for a in control["alerts"]], [("forecast", 110.0, True), ("actual", 80.0, True), ("actual", 125.0, False)])
        self.assertEqual((control["summary"]["active_alerts"], control["summary"]["older_alerts"]), (2, 1))
        self.assertEqual((control["budgets"][0]["raised"], control["budgets"][0]["new_alert"]), (date(2026, 11, 18), True))
        monday = self.tool.review_periods(date(2026, 11, 16))
        friday = self.control(budget("b", 1000, 850, 900), periods=monday, alerts=[cost_alert("b", "Budget", 0.8, "2026-11-01", "2026-11-13")])
        self.assertTrue(friday["budgets"][0]["new_alert"])  # raised on Friday, seen on Monday

    def test_the_spend_of_an_alert_is_the_latest_one_not_the_one_of_the_day_it_was_raised(self):
        page = self.tool.render_html(self.snapshot(budgets=[budget("b", 1000, 900, 950)], alerts=[cost_alert("b", "Budget", 0.8, "2026-11-01", "2026-11-12")]))
        self.assertIn("Latest reported spend", page)
        self.assertIn("updates its spend every day", page)


class GuardrailTests(ControlCase):
    VM_SKU, STORAGE, LOCATION, TYPES, AKS = ("cccc23c7-8427-4f53-ad12-b6a63eb452b3", "7433c107-6db4-4ad1-b57a-a76dce0154a1", "e56962a6-4747-49cd-b67b-bf8b01975c4c",
                                             "6c112d4e-5bc7-47ae-a041-ea2d9dccd749", "e345eecc-fa47-480f-9e88-67dcc122b164")
    REQUIRE, INHERIT = "96670d01-0a4d-4649-9c89-2d3abc0a5025", "cd3aa116-8754-49c9-a813-ad46512ece54"
    MG = "/providers/Microsoft.Management/managementGroups/landing"

    def guard(self, assignments, states=(), resources=(), types=()):
        def assignment(i, definition, scope, enforcement="Default", effect="", name="", tag="", excluded=()):
            return {"id": f"/assignments/{i}", "defid": definition, "name": name or f"a{i}", "scope": scope, "enforcement": enforcement, "effect": effect, "tag": tag, "notScopes": list(excluded)}
        landing = {"landing": "Landing zone"}
        raw = empty_raw(subs=[SUB_A, SUB_B], sub_names={SUB_A: "Prod", SUB_B: "Dev"}, sub_mgs={SUB_A: landing, SUB_B: landing},
                        policies={"assignments": [assignment(i, *a[0], **a[1]) for i, a in enumerate(assignments)], "states": states if states is None else list(states),
                                  "resources": resources if resources is None else list(resources), "types": list(types)})
        guard = self.tool.guardrails(raw)
        return guard, {x["key"]: x for x in guard["policies"]}

    def test_states_scopes_and_initiatives(self):
        assignments = [((self.VM_SKU, self.MG), {}), ((self.STORAGE, f"/subscriptions/{SUB_A}"), {"effect": "Audit"}), (("baseline", self.MG), {"name": "Baseline", "enforcement": "DoNotEnforce"}),
                       ((self.TYPES, self.MG), {"effect": "Disabled"}), ((self.AKS, f"/subscriptions/{SUB_A}/resourceGroups/rg-aks"), {"effect": "Deny"})]
        states = [{"defid": self.VM_SKU, "assignment": "/assignments/0", "scope": self.MG, "effect": "deny", "evaluated": 5, "noncompliant": 2},
                  {"defid": self.STORAGE, "assignment": "/assignments/1", "scope": "", "effect": "audit", "evaluated": 3, "noncompliant": 0},
                  {"defid": self.LOCATION, "assignment": "/assignments/2", "scope": self.MG, "effect": "deny", "initiative": "/sets/baseline", "evaluated": 9, "noncompliant": 1}]
        failing = [{"defid": self.VM_SKU, "resource": resource_id("rg", x, VM)} for x in ("vm1", "vm2")] + [{"defid": self.LOCATION, "resource": resource_id("rg", "vm1", VM)}]
        guard, by_key = self.guard(assignments, states, failing)
        self.assertEqual({k: (x["state"], x["covered"], x["noncompliant"]) for k, x in by_key.items() if x["state"] != "none"},
                         {"vm_sku": ("deny", 2, 2), "storage_sku": ("audit", 1, 0), "locations": ("not_enforced", 2, 1), "not_allowed_types": ("disabled", 0, 0), "aks_limits": ("deny", 0, None)})
        self.assertTrue(by_key["locations"]["assignments"][0]["initiative"])
        self.assertIn("ready to move to Deny. Extend it to the other subscription.", by_key["storage_sku"]["next"])
        self.assertIn("enable enforcement", by_key["locations"]["next"])
        self.assertIn("covers only resource groups", by_key["aks_limits"]["next"])
        self.assertEqual((guard["summary"]["assigned"], guard["summary"]["enforced"]), (4, 2))
        self.assertEqual(guard["summary"]["noncompliant"], 2)  # vm1 fails two policies and counts once

    def test_recommends_audit_first_and_only_what_is_needed(self):
        _, by_key = self.guard([((self.TYPES, self.MG), {"effect": "Audit"})], types=[{"id": "microsoft.datafactory/factories", "found": 2}])
        self.assertTrue(by_key["storage_sku"]["next"].startswith("Assign it in Audit"))
        self.assertIn("enforcement disabled", by_key["vm_sku"]["next"])  # this built-in can only deny
        self.assertEqual({k for k, x in by_key.items() if not x["needed"]}, {"allowed_types", "ml_idle", "aks_limits"})
        self.assertTrue(by_key["adf_cores"]["needed"])

    def test_excluded_scopes_and_tag_policies(self):
        guard, by_key = self.guard([((self.VM_SKU, self.MG), {"excluded": [f"/subscriptions/{SUB_B}"]}), ((self.REQUIRE, self.MG), {"tag": "costcenter"}), ((self.INHERIT, self.MG), {"tag": "CostCenter"}),
                                    ((self.REQUIRE, self.MG), {"tag": "Region", "enforcement": "DoNotEnforce"}), ((self.REQUIRE, self.MG), {"tag": "Owner", "effect": "Disabled"})])
        self.assertEqual(by_key["vm_sku"]["covered"], 1)
        tags = {x["tag"]: x for x in guard["tags"]}
        self.assertEqual((tags["CostCenter"]["required_rg"], tags["CostCenter"]["inherited"]), ("deny", "modify"))
        self.assertEqual((tags["Department"]["required_rg"], tags["Region"]["required_rg"], tags["Region"]["recommended"]), ("none", "not_enforced", False))
        self.assertEqual((tags["Owner"]["required_rg"], guard["summary"]["tags_covered"]), ("disabled", 1))  # a disabled policy requires nothing

    def test_what_was_not_read_is_unknown_not_missing(self):
        snapshot = self.snapshot()
        self.assertIsNone(snapshot["guardrails"])
        self.assertFalse([f for f in snapshot["findings"] if "guardrail" in f["title"]])
        self.assertIn("could not be read", self.tool.render_html(snapshot))
        self.assertEqual(self.chat(snapshot, "guardrails")["rows"], [])
        _, by_key = self.guard([((self.STORAGE, self.MG), {"effect": "Audit"})], states=None, resources=None)
        self.assertEqual((by_key["storage_sku"]["state"], by_key["storage_sku"]["noncompliant"]), ("audit", None))
        self.assertIn("No results yet", by_key["storage_sku"]["next"])


class FindingsTests(ControlCase):
    def test_the_new_notices_are_grouped_and_never_push_the_savings_out(self):
        idle = [{"id": resource_id("rg-a", f"disk{i}"), "name": f"disk{i}", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "unattached_disk"} for i in range(6)]
        resources = [{"Cost": 30.0 + i, "BillingMonth": "2026-10-01T00:00:00", "ResourceId": x["id"], "ServiceName": "Storage", "ResourceLocation": "EU West", "Currency": "USD"} for i, x in enumerate(idle)]
        snapshot = self.snapshot(resources=resources, idle=idle, budgets=[budget(f"over-{i}", 100, 150, 200, alerts=(("Actual", 80),), rg=f"rg-{i}") for i in range(9)],
                                 tags={x["id"]: {"CostCenter": "1", "Owner": "a", "Environment": "dev", "Project": "Shop"} for x in idle},
                                 policies={"assignments": [], "states": [], "resources": [], "types": None},
                                 alerts=[cost_alert(f"over-{i}", "Budget", 0.8, "2026-09-01", "2026-09-20") for i in range(9)])
        titles = [f["title"] for f in snapshot["findings"]]
        self.assertEqual(sum(x.startswith("Over budget") for x in titles), 9)
        for grouped in ("9 budgets without all the recommended alerts", "9 cost alerts from earlier periods are still open", "7 of 8 cost guardrails are not assigned", "6 of 6 cost tags have no policy that requires them"):
            self.assertEqual(titles.count(grouped), 1, titles)
        actions = [f["category"] for f in snapshot["actions"]]
        self.assertEqual((len(actions), actions.count("budget"), actions.count("savings")), (8, 2, 6))

    def test_free_places_go_to_the_next_findings(self):
        snapshot = self.snapshot(budgets=[budget(f"over-{i}", 100, 150, 200, rg=f"rg-{i}") for i in range(4)])
        self.assertEqual([f["category"] for f in snapshot["actions"]].count("budget"), 4)


if __name__ == "__main__":
    unittest.main()
