"""Who answers for each finding, why a cost rose, the AI spend and what the agent costs (offline)."""
import unittest
from datetime import date, timedelta

from support import SUB_A, SUB_B, PathOpener, budget, configure, empty_raw, http_error, load_tool, now, resource_id, tag_filter

VM = "microsoft.compute/virtualmachines"
AKS = resource_id("rg-aks", "aks1", "microsoft.containerservice/managedclusters")


def cost_rows(start, end, amount, service="Virtual Machines", changes=None):
    """Daily cost of one service; changes: {day: new amount from that day on}."""
    rows, day = [], start
    while day <= end:
        amount = (changes or {}).get(day, amount)
        rows.append({"Cost": amount, "UsageDate": int(day.strftime("%Y%m%d")), "ServiceName": service, "PricingModel": "OnDemand", "Currency": "USD"})
        day += timedelta(days=1)
    return rows


def by_month(rid, before, review, current=0.0, service="Virtual Machines"):
    return [{"Cost": cost, "BillingMonth": f"{month}-01T00:00:00", "ResourceId": rid, "ServiceName": service, "Currency": "USD"}
            for month, cost in (("2026-09", before), ("2026-10", review), ("2026-11", current)) if cost]


def event(when, operation, rid, status="Succeeded", created=False, caller="ops@example.com", **more):
    return {"eventTimestamp": when, "operationName": {"value": operation}, "category": {"value": "Administrative"}, "status": {"value": status}, "subStatus": {"value": "Created" if created else ""},
            "resourceId": rid, "caller": caller, "correlationId": when + operation, **more}


def day_costs(day, **resources):
    """What Cost Management answers for the cost by resource of an unusual day: {resource ID: (each day before, that day)}."""
    rows = [[after if i == 0 else before, int((day - timedelta(days=i)).strftime("%Y%m%d")), rid, "USD"] for rid, (before, after) in resources["costs"].items() for i in range(8)]
    return {"properties": {"columns": [{"name": c} for c in ("Cost", "UsageDate", "ResourceId", "Currency")], "rows": rows}}


class OwnerTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def owner(self, rid="", rg="rg-a", **raw):
        return self.tool.owner_text(self.tool.owner_of(empty_raw(**raw), SUB_A, rg, rid))

    def test_the_closest_owner_wins_and_a_cost_center_only_counts_without_an_owner(self):
        rid = resource_id("rg-a", "vm1", VM)
        rgs = {SUB_A: {"rg-a": {"name": "RG-A", "tags": {"CostCenter": "CC-1", "Technical Owner": "web-team"}, "managed_by": ""}}}
        everything = {"tags": {rid: {"owner": "shop-team"}}, "rgs": rgs, "sub_tags": {SUB_A: {"Owner": "platform"}}}
        self.assertEqual(self.owner(rid, **everything), "shop-team (tag owner of vm1)")
        self.assertEqual(self.owner(rid, **dict(everything, tags={rid: {"owner": "TBD", "costcenter": "CC-9"}})), "web-team (tag Technical Owner of resource group RG-A)")
        rgs[SUB_A]["rg-a"]["tags"] = {"cost-center": "CC-1"}
        self.assertEqual(self.owner(rid, **dict(everything, tags={})), "platform (tag Owner of subscription Prod)")
        self.assertEqual(self.owner(rid, rgs=rgs), "CC-1 (tag cost-center of resource group RG-A)")
        self.assertEqual(self.owner(rid), "")

    def test_owner_tags_in_english_spanish_and_catalan_and_what_is_not_one(self):
        named = lambda *keys: [next(iter(self.tool.owner_tags({k: "x"})), None) for k in keys]
        self.assertEqual(named("Owner", "BusinessOwner", "owner-email", "Responsable t\u00e9cnico", "Propietario", "propietari"), [0] * 6)
        self.assertEqual(named("Equipo", "SupportTeam", "Centro de coste", "CECO", "Departament", "BU"), [1, 1, 2, 2, 3, 3])
        self.assertEqual(named("CreatedBy", "ManagedBy", "Environment", "TeamsChannel", "Ownership"), [None] * 5)
        self.assertEqual(self.tool.owner_tags({"OwnerEmail": "a@example.com", "Owner": "web-team"})[0][:2], ("Owner", "web-team"))

    def test_a_group_that_azure_manages_answers_to_the_owner_of_the_resource_that_manages_it(self):
        nodes = resource_id("mc_aks1", "pool", "microsoft.compute/virtualmachinescalesets")
        rgs = {SUB_A: {"mc_aks1": {"name": "MC_aks1", "tags": {}, "managed_by": AKS}, "rg-aks": {"name": "rg-aks", "tags": {"Owner": "api-team"}, "managed_by": ""}}}
        self.assertEqual(self.owner(nodes, "mc_aks1", rgs=rgs), "api-team (tag Owner of resource group rg-aks)")
        self.assertEqual(self.owner(nodes, "mc_aks1", rgs=rgs, tags={AKS: {"team": "k8s"}, nodes: {}}), "api-team (tag Owner of resource group rg-aks)")  # an owner before a team

    def test_the_owner_of_a_budget_comes_from_its_filter_its_group_or_what_it_pays_for(self):
        config, periods = configure(self.tool), self.tool.review_periods(now().date())
        rid = resource_id("rg-a", "vm1", VM)
        budgets = [budget("by-owner", 100, 90, 95, only=tag_filter("Owner", "web-team")), budget("by-app", 100, 90, 95, only=tag_filter("Application", "shop")),
                   budget("by-group", 100, 90, 95, rg="rg-a"), budget("whole", 100, 90, 95)]
        costs = {b["id"]: {"now": {(rid, "Virtual Machines"): 90.0}, "before": None} for b in budgets}
        raw = empty_raw(budgets=budgets, budget_costs=costs, tags={rid: {"owner": "shop-team"}}, rgs={SUB_A: {"rg-a": {"name": "rg-a", "tags": {"team": "apps"}, "managed_by": ""}}})
        owners = {b["name"]: self.tool.owner_text(b["owner"]) for b in self.tool.cost_control(raw, config, periods)["budgets"]}
        self.assertEqual(owners, {"by-owner": "web-team (tag Owner in the budget's filter)", "by-app": "shop-team (tag owner of vm1)", "by-group": "apps (tag team of resource group rg-a)", "whole": ""})


class CauseTests(unittest.TestCase):
    """Today is 3 November 2026: October is reviewed against September."""

    def setUp(self):
        self.tool = load_tool()
        self.config = configure(self.tool)
        self.p = self.tool.review_periods(now().date())

    def test_the_days_to_look_at_depend_on_how_the_cost_grew(self):
        days = lambda changes, amount: self.tool.rise_days({self.tool.parse_day(r["UsageDate"]): r["Cost"] for r in cost_rows(self.p["daily_start"], self.p["today"], 10.0, changes=changes)}, amount, self.p)
        spike = days({date(2026, 10, 12): 300.0, date(2026, 10, 13): 10.0}, 290.0)
        self.assertEqual(spike, (date(2026, 10, 12), date(2026, 10, 12)))
        first, last = days({date(2026, 10, 14): 40.0}, 540.0)
        self.assertTrue(first <= date(2026, 10, 14) <= last and (last - first).days <= 8, (first, last))
        first, last = days({date(2026, 9, 20): 40.0}, 600.0)  # it began the month before, and October has it whole
        self.assertTrue(first <= date(2026, 9, 20) <= last and (last - first).days <= 8, (first, last))
        slowly = {self.p["daily_start"] + timedelta(days=i): 10.0 + i / 4 for i in range(60)}
        self.assertEqual(days(slowly, 230.0), (self.p["review_start"], self.p["review_end"]))

    def cause(self, events, rid=resource_id("rg-a", "vm1", VM), rg="rg-a", new=False, status="complete", **more):
        rise = dict({"sub": SUB_A, "rg": rg, "rid": rid, "start": date(2026, 10, 14), "end": date(2026, 10, 14), "new": new, "manager": "",
                     "events": self.tool.activity_changes(events), "status": status}, **more)
        return self.tool.explain(rise)

    def test_confidence_depends_on_what_changed_and_how_close_it_is(self):
        vm1, vm2 = resource_id("rg-a", "vm1", VM), resource_id("rg-a", "vm2", VM)
        write, start = "Microsoft.Compute/virtualMachines/write", "Microsoft.Compute/virtualMachines/start/action"
        seen = lambda *a, **k: (lambda w: (w["state"], w["confidence"], w.get("resource")))(self.cause(*a, **k))
        self.assertEqual(seen([event("2026-10-14T08:00:00Z", start, vm1)]), ("found", "high", "vm1"))
        self.assertEqual(seen([event("2026-10-13T08:00:00Z", write, vm1)]), ("found", "medium", "vm1"))
        self.assertEqual(seen([event("2026-10-13T08:00:00Z", write, vm2, created=True)]), ("found", "medium", "vm2"))
        self.assertEqual(seen([event("2026-10-13T08:00:00Z", write, vm2, created=True)], new=True), ("found", "high", "vm2"))
        self.assertEqual(seen([event("2026-10-13T08:00:00Z", "Microsoft.Resources/deployments/write", resource_id("rg-a", "web", "microsoft.resources/deployments"))]), ("found", "low", "web"))
        self.assertEqual(seen([event("2026-10-13T08:00:00Z", start, resource_id("rg-b", "vm9", VM))]), ("none", "", None))  # the same type in another group is a coincidence
        self.assertEqual(seen([event("2026-10-13T08:00:00Z", write, vm1), event("2026-10-12T09:00:00Z", start, vm1)]), ("found", "high", "vm1"))  # the clearest one, not the last one

    def test_what_cannot_raise_a_cost_what_failed_and_other_days_are_not_a_cause(self):
        vm1, start = resource_id("rg-a", "vm1", VM), "Microsoft.Compute/virtualMachines/start/action"
        noise = [event("2026-10-14T08:00:00Z", "Microsoft.Authorization/roleAssignments/write", vm1 + "/providers/microsoft.authorization/roleassignments/1", created=True),
                 event("2026-10-14T08:00:00Z", "Microsoft.Compute/virtualMachines/deallocate/action", vm1), event("2026-10-14T08:00:00Z", "Microsoft.Insights/diagnosticSettings/write", vm1),
                 event("2026-10-14T08:05:00Z", start, vm1, status="Failed"), event("2026-10-11T23:59:00Z", start, vm1), event("2026-10-15T00:01:00Z", start, vm1),
                 event("2026-10-14T08:00:00Z", start, resource_id("rg-b", "vm9", VM))]
        self.assertEqual(self.tool.why_text({"why": self.cause(noise)}), "No change found: probably usage.")
        self.assertIn("only partly read", self.cause(noise, status="partial")["text"])
        self.assertIn("could not be read", self.cause([], status="denied")["text"])

    def test_the_text_says_what_who_and_when_and_the_author_can_be_hidden(self):
        vm1 = resource_id("rg-a", "vm1", VM)
        started = [event("2026-10-14T08:00:00Z", "Microsoft.Compute/virtualMachines/start/action", vm1, status="Started"), event("2026-10-14T08:02:00Z", "Microsoft.Compute/virtualMachines/start/action", vm1)]
        started[1]["correlationId"] = started[0]["correlationId"]
        self.assertEqual(self.tool.why_text({"why": self.cause(started)}), "vm1 was started on 14 Oct 2026, 08:00 UTC, by ops@example.com (high confidence).")
        started[0]["caller"] = started[1]["caller"] = "5d2c8f7a-3b1e-4a96-8c04-7e6b9d1f2a35"
        self.assertIn("by an application (5d2c8f7a)", self.cause(started)["text"])
        rise = {"sub": SUB_A, "rg": "rg-a", "rid": vm1, "start": date(2026, 10, 14), "end": date(2026, 10, 14), "new": False, "manager": "",
                "events": self.tool.activity_changes(started), "status": "complete"}
        hidden = self.tool.explain(rise, show_authors=False)
        self.assertEqual((hidden["who"], hidden["text"]), ("", "vm1 was started on 14 Oct 2026, 08:00 UTC"))

    def test_sizes_come_with_the_old_and_the_new_value_and_a_smaller_one_is_not_a_cause(self):
        def change(name, path, old, new, happened="2026-10-14T10:00:00.1230000Z"):
            return {"rid": resource_id("rg-a", name, VM), "happened": happened, "who": "ops@example.com", "changes": {path: {"previousValue": old, "newValue": new, "propertyChangeType": "Update"}}}
        rows = [change("vm1", "properties.hardwareProfile.vmSize", "Standard_D2s_v5", "Standard_D8s_v5"), change("vm2", "sku.capacity", "5", "2"), change("vm3", "properties.provisioningState", "Updating", "Succeeded")]
        found = self.tool.size_changes(rows)
        self.assertEqual([(x["rid"].split("/")[-1], x["detail"]) for x in found], [("vm1", ("Standard_D2s_v5", "Standard_D8s_v5"))])
        rise = {"sub": SUB_A, "rg": "rg-a", "rid": resource_id("rg-a", "vm1", VM), "start": date(2026, 10, 14), "end": date(2026, 10, 14), "new": False, "manager": "",
                "events": found, "status": "complete"}
        self.assertEqual(self.tool.why_text({"why": self.tool.explain(rise)}), "vm1 went from Standard_D2s_v5 to Standard_D8s_v5 on 14 Oct 2026, 10:00 UTC, by ops@example.com (high confidence).")
        scale = event("2026-10-14T03:00:00Z", "Microsoft.Insights/AutoscaleSettings/ScaleupResult/Action", resource_id("rg-a", "rule", "microsoft.insights/autoscalesettings"), category={"value": "Autoscale"},
                      properties={"ResourceName": resource_id("rg-a", "vm1", VM), "OldInstancesCount": "2", "NewInstancesCount": "6"})
        self.assertIn("vm1 went from 2 to 6 instances", self.cause([scale])["text"])

    def test_a_service_that_scales_by_itself_is_nobodys_decision(self):
        nodes, person, app = resource_id("mc_aks1", "pool-vmss", "microsoft.compute/virtualmachinescalesets"), "ops@example.com", "5d2c8f7a-3b1e-4a96-8c04-7e6b9d1f2a35"
        def cause(who, manager=AKS, steps=((2, 3), (3, 6), (4, 5))):
            rows = [{"rid": nodes, "happened": f"2026-10-14T1{i}:00:00.1230000Z", "who": who, "changes": {"sku.capacity": {"previousValue": str(old), "newValue": str(new)}}} for i, (old, new) in enumerate(steps)]
            return self.tool.explain({"sub": SUB_A, "rg": "mc_aks1", "rid": nodes, "start": date(2026, 10, 14), "end": date(2026, 10, 14), "new": False, "manager": manager,
                                      "events": self.tool.size_changes(rows), "status": "complete"})
        for who in (app, "System", "Microsoft.Insights/autoscaleSettings", ""):
            with self.subTest(who=who):
                self.assertEqual((cause(who)["change"], cause(who)["who"], self.tool.why_text({"why": cause(who)})),
                                 ("auto", "", "pool-vmss scaled by itself from 3 to 6 instances on 14 Oct 2026, 11:00 UTC (high confidence)."))
        self.assertIn("went from 3 to 6 instances on 14 Oct 2026, 11:00 UTC, by ops@example.com", cause(person)["text"])
        self.assertIn(", by an application (5d2c8f7a)", cause(app, manager="")["text"])  # a pipeline could have done it
        day = date(2026, 10, 30)  # inside the 14 days that Resource Graph keeps
        def answer(method, path, body):
            if method == "GET":
                return {"value": []}
            if path.endswith("/query"):
                return day_costs(day, costs={nodes: (100.0, 260.0)})
            return {"data": [{"id": "/c/1", "rid": nodes, "happened": "2026-10-30T09:00:00Z", "who": app, "changes": {"sku.capacity": {"previousValue": "3", "newValue": "9"}}}]}
        daily = cost_rows(self.p["daily_start"], self.p["today"], 100.0, changes={day: 260.0, day + timedelta(days=1): 100.0})
        finding = next(f for f in self.review(daily, by_month(nodes, 3000.0, 3160.0), answer)[0]["findings"] if f["title"].startswith("Unusual cost"))
        self.assertIn("scaled by itself from 3 to 9 instances", finding["cause"])
        self.assertEqual(finding["action"], "Nobody decided it: the service scaled with the load. Check the usage of pool-vmss and the limits of its autoscaling.")

    def review(self, daily, resources, answer, months=(), seconds=600, status=None):
        """The whole path: what grew, what is read from Azure and what the report says. status: how the cost by resource of the months was read."""
        raw = empty_raw(cost={SUB_A: {"daily": daily, "monthly": list(months), "resources": resources, **({"resources_status": status} if status else {})}}, rgs={SUB_A: {
            "mc_aks1": {"name": "MC_aks1", "tags": {}, "managed_by": AKS}, "rg-aks": {"name": "rg-aks", "tags": {"Owner": "api-team"}, "managed_by": ""}}})
        a = self.tool.analyze(raw, self.config, self.p, now())
        opener = PathOpener(answer)
        reader = self.tool.Reader(lambda: "token", self.tool.time.monotonic() + seconds, opener)
        self.tool.read_causes(reader, self.config, raw, a["rises"], self.p)
        return self.tool.build_snapshot(raw, self.config, self.p, now(), {}, a=a), opener

    def test_an_unusual_day_reads_the_group_of_the_nodes_and_the_one_of_their_cluster(self):
        nodes = resource_id("mc_aks1", "pool-vmss", "microsoft.compute/virtualmachinescalesets")
        day = date(2026, 10, 14)
        daily = cost_rows(self.p["daily_start"], self.p["today"], 100.0, changes={day: 260.0, day + timedelta(days=1): 100.0})
        scaled = event("2026-10-13T06:40:00Z", "Microsoft.ContainerService/managedClusters/agentPools/write", AKS + "/agentPools/np1")
        def answer(method, path, body):
            return day_costs(day, costs={nodes: (100.0, 260.0)}) if path.endswith("/query") else {"value": [scaled]}
        snapshot, opener = self.review(daily, by_month(nodes, 3000.0, 3160.0), answer)
        self.assertEqual([(m, p.split("/providers/")[1]) for m, p, _ in opener.calls], [("POST", "microsoft.costmanagement/query")] + [("GET", "microsoft.insights/eventtypes/management/values")] * 2)
        asked = opener.calls[0][2]
        self.assertEqual((asked["timePeriod"]["from"][:10], asked["timePeriod"]["to"][:10], asked["dataset"]["filter"]["dimensions"]["values"]), ("2026-10-07", "2026-10-14", ["Virtual Machines"]))
        finding = next(f for f in snapshot["findings"] if f["title"].startswith("Unusual cost"))
        self.assertIn("Mostly pool-vmss.", finding["evidence"])
        self.assertEqual(finding["cause"], "aks1/np1 was changed on 13 Oct 2026, 06:40 UTC, by ops@example.com (medium confidence).")
        self.assertEqual((finding["owner"], finding["owner_source"]), ("api-team", "tag Owner of resource group rg-aks"))
        self.assertIn("expected", finding["action"])
        page = self.tool.render_html(snapshot)
        self.assertIn('<span class="cf cf-medium">medium confidence</span>', page)
        out = self.tool.query_view(snapshot, {"view": "anomalies", "limit": 5})["rows"][0]
        self.assertEqual((out["mostly"], out["owner"]), ("pool-vmss", "api-team (tag Owner of resource group rg-aks)"))

    def test_an_unusual_day_is_not_blamed_on_what_grew_other_days_of_the_month(self):
        day, spiked, grew = date(2026, 10, 14), resource_id("rg-spike", "vm-a", VM), resource_id("rg-later", "vm-b", VM)
        daily = cost_rows(self.p["daily_start"], self.p["today"], 100.0, changes={day: 260.0, day + timedelta(days=1): 100.0, date(2026, 10, 20): 150.0})
        months = by_month(spiked, 1500.0, 1660.0) + by_month(grew, 1500.0, 2100.0)
        started = [event("2026-10-13T06:00:00Z", "Microsoft.Compute/virtualMachines/start/action", rid) for rid in (spiked, grew)]
        def answer(method, path, body):
            return day_costs(day, costs={spiked: (50.0, 210.0), grew: (50.0, 50.0)}) if path.endswith("/query") else {"value": started} if method == "GET" else {"data": []}
        unusual = self.review(daily, months, answer)[0]["unusual"][0]
        self.assertEqual((unusual["driver"], unusual["why"]["resource"], unusual["why"]["confidence"]), ("vm-a", "vm-a", "high"))

    def limited(self, seconds, times=99):
        """Cost Management that refuses the first requests and says how long to wait."""
        left = [times]

        def refuse():
            left[0] -= 1
            return http_error("https://management.azure.com/x", 429, {"x-ms-ratelimit-microsoft.costmanagement-entity-retry-after": str(seconds)}) if left[0] >= 0 else None
        return refuse

    def spike(self, costs, refuse=lambda: None, resources=(), seconds=600):
        """An unusual day of one service. On that day a person created something of the same service in another group."""
        day = date(2026, 10, 14)
        daily = cost_rows(self.p["daily_start"], self.p["today"], 100.0, changes={day: 260.0, day + timedelta(days=1): 100.0})
        other = event("2026-10-14T09:00:00Z", "Microsoft.Compute/virtualMachines/write", resource_id("rg-other", "vm-unrelated", VM), created=True, caller="somebody@example.com")
        def answer(method, path, body):
            return refuse() or day_costs(day, costs=costs) if path.endswith("/query") else {"value": [other]} if method == "GET" else {"data": []}
        return self.review(daily, list(resources) or by_month(resource_id("rg-a", "vm1", VM), 3000.0, 3160.0), answer, seconds=seconds)

    def nobody(self, snapshot, opener, state, text):
        """No change, no resource and no person: neither in the JSON, nor in the page, nor in the chat."""
        unusual = snapshot["unusual"][0]
        self.assertEqual((unusual["driver"], unusual["owner"], unusual["why"]["state"], unusual["why"]["confidence"]), ("", False, state, ""))
        self.assertEqual([m for m, _, _ in opener.calls if m == "GET"], [])  # the Activity Log is not even read
        chat = self.tool.query_view(snapshot, {"view": "anomalies", "limit": 5})
        self.assertEqual(chat["rows"][0]["likely_cause"], text)
        self.assertNotIn("owner", chat["rows"][0])
        for output in (self.tool.json.dumps(snapshot, default=str), self.tool.render_html(snapshot), self.tool.json.dumps(chat)):
            self.assertNotRegex(output, "vm-unrelated|somebody|low confidence")
        self.assertEqual(next(f for f in snapshot["findings"] if f["title"].startswith("Unusual cost"))["cause"], text)
        return chat

    def test_when_azure_limits_the_cost_of_the_day_no_change_and_nobody_is_named(self):
        snapshot, opener = self.spike({}, self.limited(30))
        chat = self.nobody(snapshot, opener, "cost_unread", "The cost by resource of that day could not be read, so the cause is unknown. Run the review again in some minutes.")
        missing = "Cost by resource of the unusual days: Azure limited the requests"
        self.assertEqual((snapshot["status"], chat["coverage"]["status"], chat["coverage"]["not_read"]), ("ok", "ok", [missing]))  # an optional source, but the answer says it
        self.assertIn(f"Not read completely in this run: {missing}. What depends on it is unknown, not zero.", self.tool.render_html(snapshot))
        stem = "finops-review-2026-10-20261103T070000Z-0a1b2c3d"
        report = self.tool.report_envelope(snapshot, {k: self.tool.Path("/x") / (stem + v) for k, v in self.tool.ARTIFACT_SUFFIXES.items()}, self.tool.Path("/x"), stem)
        self.assertEqual(report["coverage"]["not_read"], [missing])

    def test_it_waits_for_as_long_as_azure_asks_while_there_is_time(self):
        vm1 = resource_id("rg-a", "vm1", VM)
        waited = []
        self.tool.time.sleep = waited.append
        snapshot, _ = self.spike({vm1: (100.0, 260.0)}, self.limited(90, times=2))
        self.assertEqual((snapshot["unusual"][0]["driver"], snapshot["unusual"][0]["why"]["state"], waited), ("vm1", "none", [91, 91]))
        self.assertNotIn("not_read", self.tool.compact_coverage(snapshot))
        waited.clear()  # a wait never takes the time of the Activity Log
        snapshot, opener = self.spike({vm1: (100.0, 260.0)}, self.limited(90, times=2), seconds=150)
        self.assertEqual((snapshot["unusual"][0]["why"]["state"], waited, len(opener.calls)), ("cost_unread", [], 1))

    def test_a_rise_that_is_spread_or_without_a_resource_says_so_and_names_nobody(self):
        many = {resource_id(f"rg-{i}", f"vm{i}", VM): (25.0, 65.0) for i in range(4)}
        self.nobody(*self.spike(many), "spread", "The rise is spread over several resources. No single change explains it.")
        unnamed = "Azure does not link that cost to a resource group, so the cause is unknown."
        self.nobody(*self.spike({"": (100.0, 260.0)}), "unnamed", unnamed)
        snapshot, opener = self.spike({f"/subscriptions/{SUB_A}/providers/microsoft.security/pricings/servers": (100.0, 260.0)})  # it is known, but it has no group
        self.assertEqual((snapshot["unusual"][0]["driver"], self.tool.why_text(snapshot["unusual"][0]), [m for m, _, _ in opener.calls]), ("servers", unnamed, ["POST"]))
        # half of the answer is not enough: what is missing could be what grew most
        def half(method, path, body):
            page = day_costs(date(2026, 10, 14), costs={resource_id("rg-a", "vm1", VM): (0.0, 160.0)})
            page["properties"]["nextLink"] = "https://management.azure.com/subscriptions/" + SUB_A + "/providers/Microsoft.CostManagement/query?api-version=1&$skiptoken=2"
            return page
        pages = iter([half, lambda *_: http_error("https://management.azure.com/x", 403)])
        daily = cost_rows(self.p["daily_start"], self.p["today"], 100.0, changes={date(2026, 10, 14): 260.0, date(2026, 10, 15): 100.0})
        snapshot, opener = self.review(daily, by_month(resource_id("rg-a", "vm1", VM), 3000.0, 3160.0), lambda *a: next(pages)(*a))
        self.nobody(snapshot, opener, "cost_unread", "The cost by resource of that day could not be read, so the cause is unknown. Run the review again in some minutes.")
        self.assertEqual(snapshot["coverage"]["not_read"], ["Cost by resource of the unusual days: partly read (no permission)"])

    def day_of(self, rises, costs):
        """An unusual day with several services. rises: {service: rise of that day}. costs: the ones by resource of the service that rose most. Somebody started vm1."""
        day, vm1 = date(2026, 10, 14), resource_id("rg-a", "vm1", VM)
        daily = [r for service, rise in rises.items() for r in cost_rows(self.p["daily_start"], self.p["today"], 100.0, service=service, changes={day: 100.0 + rise, day + timedelta(days=1): 100.0})]
        started = event("2026-10-14T06:00:00Z", "Microsoft.Compute/virtualMachines/start/action", vm1, caller="somebody@example.com")
        return self.review(daily, by_month(vm1, 3000.0, 3060.0), lambda method, path, body: day_costs(day, costs=costs) if path.endswith("/query") else {"value": [started]} if method == "GET" else {"data": []})

    def test_a_resource_has_to_explain_half_of_the_day_and_not_half_of_its_service(self):
        spread = "The rise is spread over several resources. No single change explains it."
        vm1, vm2 = resource_id("rg-a", "vm1", VM), resource_id("rg-b", "vm2", VM)
        snapshot, opener = self.day_of({"Virtual Machines": 60.0, "SQL Database": 60.0, "Storage": 60.0}, {vm1: (100.0, 160.0)})  # vm1 is all the rise of its service and a third of the day
        self.nobody(snapshot, opener, "spread", spread)
        self.assertEqual(opener.calls, [])  # no service reaches half of the day, so there is nothing to read
        self.nobody(*self.day_of({"Virtual Machines": 120.0, "SQL Database": 60.0}, {vm1: (50.0, 110.0), vm2: (50.0, 110.0)}), "spread", spread)  # half of its service
        snapshot, _ = self.day_of({"Virtual Machines": 120.0, "SQL Database": 60.0}, {vm1: (50.0, 160.0), vm2: (50.0, 60.0)})
        self.assertEqual((snapshot["unusual"][0]["driver"], snapshot["unusual"][0]["why"]["state"]), ("vm1", "found"))

    def test_what_went_down_does_not_make_a_third_of_the_rise_look_like_its_cause(self):
        spread = "The rise is spread over several resources. No single change explains it."
        vm = lambda n, before, after: {resource_id("rg-a" if n == 1 else f"rg-{n}", f"vm{n}", VM): (before, after)}
        three = {**vm(1, 50.0, 90.0), **vm(2, 50.0, 90.0), **vm(3, 50.0, 90.0)}
        for rises, costs in (({"Virtual Machines": 120.0, "Backup": -50.0}, three),  # another service fell
                             ({"Virtual Machines": 80.0, "SQL Database": 80.0, "Storage": 80.0, "Backup": -90.0}, vm(1, 50.0, 130.0)),  # and there are three services
                             ({"Virtual Machines": 70.0}, {**three, **vm(4, 60.0, 10.0)}),  # another resource of the same service fell
                             ({"Virtual Machines": 80.0, "SQL Database": 80.0}, {**vm(1, 50.0, 85.0), **vm(2, 50.0, 85.0)})):  # a part of the service has no resource
            with self.subTest(rises=rises):
                self.nobody(*self.day_of(rises, costs), "spread", spread)
        # a clear cause stays: neither what fell nor many small ups and downs hide it
        small = {k: v for n in range(10, 90) for k, v in vm(n, 10.0, 15.0 if n % 2 else 5.0).items()}
        for rises, costs in (({"Virtual Machines": 160.0, "Backup": -90.0}, vm(1, 100.0, 260.0)), ({"Virtual Machines": 160.0}, {**vm(1, 100.0, 260.0), **small})):
            with self.subTest(rises=rises, resources=len(costs)):
                unusual = self.day_of(rises, costs)[0]["unusual"][0]
                self.assertEqual((unusual["driver"], unusual["why"]["state"]), ("vm1", "found"))
        # the same from one month to the next: three machines grew 400 and two were removed
        costs = {n: (100.0, 500.0) if n < 4 else (350.0, 0.0) for n in range(1, 6)}
        resources = [r for n, pair in costs.items() for r in by_month(resource_id(f"rg-{n}", f"vm{n}", VM), *pair)]
        months = [{"Cost": c, "BillingMonth": f"{m}-01T00:00:00", "ResourceGroupName": f"rg-{n}", "ServiceName": "Virtual Machines", "Currency": "USD"} for n, pair in costs.items() for m, c in zip(("2026-09", "2026-10"), pair) if c]
        jumps = {j["name"]: j for j in self.review(cost_rows(self.p["daily_start"], self.p["today"], 20.0), resources, lambda *_: {"value": []}, months)[0]["jumps"]}
        self.assertEqual((jumps["Virtual Machines"]["driver"], jumps["Virtual Machines"]["owner"], self.tool.why_text(jumps["Virtual Machines"])), ("", False, spread))
        self.assertEqual(jumps["rg-1"]["driver"], "vm1")

    def test_a_jump_and_a_new_service_follow_the_same_rule(self):
        months = lambda service, before, review: [{"Cost": c, "BillingMonth": f"{m}-01T00:00:00", "ResourceGroupName": f"rg-{i}", "ServiceName": service, "Currency": "USD"}
                                                  for i in range(4) for m, c in (("2026-09", before), ("2026-10", review)) if c]
        spread = [r for i in range(4) for r in by_month(resource_id(f"rg-{i}", f"vm{i}", VM), 100.0, 200.0) + by_month(resource_id(f"rg-{i}", f"st{i}", "microsoft.storage/storageaccounts"), 0.0, 50.0, service="Storage")]
        created = event("2026-10-14T09:00:00Z", "Microsoft.Compute/virtualMachines/write", resource_id("rg-other", "vm-unrelated", VM), created=True, caller="somebody@example.com")
        asked = []
        def answer(method, path, body):
            asked.append((method, path))
            return {"value": [created]} if method == "GET" else {"data": []}
        def run(**more):
            asked.clear()
            raw = {"daily": cost_rows(self.p["daily_start"], self.p["today"], 20.0), "monthly": months("Virtual Machines", 100.0, 200.0) + months("Storage", 0.0, 50.0), "resources": spread, **more}
            snapshot, opener = self.review(raw["daily"], raw["resources"], answer, raw["monthly"], status=more.get("resources_status"))
            self.assertNotRegex(self.tool.json.dumps(snapshot, default=str), "vm-unrelated|somebody")
            rows = {x["name"]: x for x in snapshot["jumps"] + snapshot["new"]}
            return snapshot, [(rows[name]["driver"], rows[name]["owner"], self.tool.why_text(rows[name])) for name in ("Virtual Machines", "Storage")], rows, [p for p in opener.queries if "resourceGroupName" not in p]
        _, services, rows, loose = run()
        self.assertEqual(services, [("", False, "The rise is spread over several resources. No single change explains it.")] * 2)
        self.assertEqual((self.tool.why_text(rows["rg-0"]), loose), ("No change found: probably usage.", []))  # a group is a place to look at, and every read names one
        _, services, rows, loose = run(resources_status="partial")
        self.assertEqual(services, [("", False, "The cost by resource could not be read completely, so the cause is unknown. Run the review again in some minutes.")] * 2)
        self.assertEqual((rows["rg-0"]["driver"], self.tool.why_text(rows["rg-0"]), loose), ("", "No change found: probably usage.", []))

    def test_the_days_to_read_never_end_before_they_begin(self):
        old, new = resource_id("rg-old", "vm-old", VM), resource_id("rg-new", "vm-new", VM)
        daily = [r for r in cost_rows(self.p["daily_start"], self.p["today"], 20.0) if r["UsageDate"] >= 20260910]  # the service was there before the new group
        months = [{"Cost": c, "BillingMonth": f"{m}-01T00:00:00", "ResourceGroupName": rg, "ServiceName": "Virtual Machines", "Currency": "USD"} for rg, m, c in (("rg-old", "2026-09", 400.0), ("rg-old", "2026-10", 420.0), ("rg-new", "2026-10", 200.0))]
        raw = empty_raw(cost={SUB_A: {"daily": daily, "monthly": months, "resources": by_month(old, 400.0, 420.0) + by_month(new, 0.0, 200.0)}})
        rises = self.tool.analyze(raw, self.config, self.p, now())["rises"]
        self.assertTrue(all(x["start"] <= x["end"] for x in rises))
        self.assertEqual([(x["start"], x["end"]) for x in rises if x["new"]], [(self.p["review_start"], self.p["review_end"])])

    def test_a_change_in_another_subscription_is_not_a_cause(self):
        away = resource_id("rg-a", "vm1", VM, sub=SUB_B)
        events = [event("2026-10-14T08:00:00Z", "Microsoft.Compute/virtualMachines/start/action", away)]
        self.assertEqual([self.cause(events, rid="", rg=rg)["state"] for rg in ("", "rg-a")], ["none", "none"])

    def test_a_smaller_size_is_not_a_cause_and_an_unknown_direction_is_less_sure(self):
        grows = self.tool.grows
        self.assertEqual([grows(*x) for x in (("Standard_D2s_v5", "Standard_D8s_v5"), ("P1v3", "P3v3"), ("2", "10"), ("Standard_LRS", "Premium_LRS"), ("Standard", "Premium"))], [True] * 5)
        self.assertEqual([grows(*x) for x in (("Standard_D8s_v5", "Standard_D2s_v5"), ("S3", "S0"), ("10", "9.5"), ("Premium_LRS", "Standard_LRS"))], [False] * 4)
        self.assertEqual([grows(*x) for x in (("Standard_B2ms", "Standard_D2s_v5"), ("S1", "P1v3"))], [None] * 2)
        def seen(old, new):
            rows = [{"rid": resource_id("rg-a", "vm1", VM), "happened": "2026-10-14T10:00:00Z", "who": "ops@example.com", "changes": {"properties.hardwareProfile.vmSize": {"previousValue": old, "newValue": new}}}]
            why = self.tool.explain({"sub": SUB_A, "rg": "rg-a", "rid": resource_id("rg-a", "vm1", VM), "start": date(2026, 10, 14), "end": date(2026, 10, 14), "new": False, "manager": "",
                                     "events": self.tool.size_changes(rows), "status": "complete"})
            return why["state"], why["confidence"]
        self.assertEqual([seen("Standard_D2s_v5", "Standard_D8s_v5"), seen("Standard_B2ms", "Standard_D2s_v5"), seen("Standard_D8s_v5", "Standard_D2s_v5")], [("found", "high"), ("found", "medium"), ("none", "")])

    def test_an_operation_that_is_not_known_to_have_finished_is_only_a_lead(self):
        start = "Microsoft.Compute/virtualMachines/start/action"
        why = self.cause([event("2026-10-14T08:00:00Z", start, resource_id("rg-a", "vm1", VM), status="Started")])
        self.assertEqual((why["confidence"], why["text"]), ("low", "a change of vm1 was requested on 14 Oct 2026, 08:00 UTC, but the log does not say that it finished, by ops@example.com"))
        done = [event("2026-10-14T08:00:00Z", start, resource_id("rg-a", "vm1", VM), status="Started"), event("2026-10-14T07:00:00Z", start, resource_id("rg-a", "vm2", VM))]
        self.assertEqual((self.cause(done)["resource"], self.cause(done)["confidence"]), ("vm2", "medium"))  # what did finish comes first

    def test_a_rise_spread_over_many_resources_names_its_group_or_none(self):
        spread = [r for i in range(4) for r in by_month(resource_id("rg-aks", f"vm{i}", VM), 100.0, 200.0)] + [r for i in range(3) for r in by_month(resource_id("rg-b", f"vm{i}", VM), 100.0, 110.0)]
        months = [{"Cost": cost, "BillingMonth": f"{m}-01T00:00:00", "ResourceGroupName": rg, "ServiceName": "Virtual Machines", "Currency": "USD"}
                  for rg, values in (("rg-aks", (400.0, 800.0)), ("rg-b", (300.0, 330.0))) for m, cost in zip(("2026-09", "2026-10"), values)]
        snapshot, opener = self.review(cost_rows(self.p["daily_start"], self.p["today"], 20.0), spread, lambda *_: {"value": []}, months)
        jumps = {j["name"]: j for j in snapshot["jumps"]}
        self.assertEqual({name: (j["driver"], self.tool.owner_text(j["owner"])) for name, j in jumps.items()},
                         {"Virtual Machines": ("", "api-team (tag Owner of resource group rg-aks)"), "rg-aks": ("", "api-team (tag Owner of resource group rg-aks)")})
        self.assertEqual([m for m, _, _ in opener.calls], ["GET", "POST"])  # both are the same place, so its log is read once, and then the changes of size
        self.assertIn(f"rid startswith '/subscriptions/{SUB_A}/resourcegroups/rg-aks/'", opener.calls[1][2]["query"])

    def test_the_activity_log_filter_is_one_that_azure_accepts(self):
        urls = []
        def capture(request, timeout=None):
            urls.append(self.tool.unquote(request.full_url))
            raise http_error(request.full_url, 403)
        reader = self.tool.Reader(lambda: "token", self.tool.time.monotonic() + 600, type("O", (), {"open": staticmethod(capture)})())
        rec = self.tool.receipt("activity_log", "src_activity_log")
        self.tool.read_activity(reader, SUB_A, "rg-a", date(2026, 10, 12), date(2026, 10, 14), rec)
        self.assertEqual([u.split("&", 1)[1] for u in urls], ["$filter=eventTimestamp ge '2026-10-12T00:00:00Z' and eventTimestamp le '2026-10-14T23:59:59Z' and resourceGroupName eq 'rg-a'"])
        self.assertEqual(rec["status"], "denied")

    def test_when_the_activity_log_is_denied_the_review_goes_on_and_says_it(self):
        day = date(2026, 10, 14)
        daily = cost_rows(self.p["daily_start"], self.p["today"], 100.0, changes={day: 260.0, day + timedelta(days=1): 100.0})
        vm1 = resource_id("rg-a", "vm1", VM)
        snapshot, _ = self.review(daily, by_month(vm1, 3000.0, 3160.0), lambda method, path, body: day_costs(day, costs={vm1: (100.0, 260.0)}) if path.endswith("/query") else http_error("https://management.azure.com/x", 403))
        finding = next(f for f in snapshot["findings"] if f["title"].startswith("Unusual cost"))
        self.assertEqual(finding["cause"], "The Activity Log could not be read, so the cause is unknown.")
        self.assertIn("Check what started", finding["action"])
        self.assertEqual({s["id"]: (s["status"], s.get("optional")) for s in snapshot["coverage"]["sources"]}, {"cost_days": ("complete", True), "activity_log": ("denied", True)})
        self.assertEqual((snapshot["status"], self.tool.compact_coverage(snapshot)["not_read"]), ("ok", ["Changes before the rises (Activity Log): no permission"]))


class AiSpendTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        self.config = configure(self.tool)
        self.p = self.tool.review_periods(now().date())

    def test_the_name_of_the_model_comes_from_real_meter_names(self):
        """Names of the public Azure retail price list."""
        for category, meter, name in (
                ("Azure OpenAI GPT5", "5.4 mini pp cd Inp Gl 1M Tokens", "gpt-5.4-mini"), ("Azure OpenAI GPT5", "5.4 longco opt Dz 1M Tokens", "gpt-5.4"), ("Azure OpenAI GPT5", "GPT 5 Nano Batch outpt Glbl 1M Tokens", "gpt-5-nano"),
                ("Azure OpenAI GPT6", "6.2 astra ShCo Cd Wr 12hr Gl 1M Tokens", "gpt-6.2-astra"), ("Azure OpenAI", "o3 0416 Outp Data Zone Tokens", "o3-0416"), ("Azure OpenAI Reasoning", "o4 mini ft hosting Dz Unit", "o4-mini"),
                ("Azure OpenAI Media", "Sora 2 pro dzone Second", "sora-2-pro"), ("Azure Grok Models", "4.7 Inp glbl 1M Tokens", "grok-4.7"), ("Azure Deepseek Models", "V4 Flash Inp DZ Tokens", "deepseek-v4-flash"),
                ("Azure Phi Models", "Phi-4-reasoning Inp glbl Tokens", "phi-4-reasoning"), ("Azure Document Intelligence", "S0 Batch Read Pages", "Azure Document Intelligence"), ("Azure Speech", "S1 Text To Speech Characters", "Azure Speech")):
            with self.subTest(meter=meter):
                self.assertEqual(self.tool.ai_name(category, meter, "microsoft.cognitiveservices/accounts"), name)
        self.assertEqual(self.tool.ai_name("Azure OpenAI", "Provisioned Managed Global Unit"), "Azure OpenAI provisioned throughput")
        self.assertEqual(self.tool.ai_name("Dv5 Series", "D4 v5", "microsoft.machinelearningservices/workspaces"), "Machine Learning compute")

    def raw(self, meters=True):
        account, agent = resource_id("rg-ai", "aif1", "microsoft.cognitiveservices/accounts"), resource_id("rg-ops", "agent1", "microsoft.app/agents")
        resources = by_month(account, 40.0, 100.0, 30.0, "Foundry Models") + by_month(agent, 5.0, 20.0, 6.0, "Foundry Tools") + by_month(resource_id("rg-a", "vm1", VM), 300.0, 300.0)
        rows = [dict(x, MeterSubCategory="Azure OpenAI GPT5", Meter=meter, Cost=x["Cost"] * part) for x in by_month(account, 40.0, 100.0, 30.0) for meter, part in (("5.4 Inp Gl 1M Tokens", 0.25), ("5.4 opt Gl 1M Tokens", 0.75))]
        rows += [dict(x, MeterSubCategory="Azure Agent Unit", Meter="SRE Agent Unit") for x in by_month(agent, 5.0, 20.0, 6.0)]
        cost = {"daily": cost_rows(self.p["daily_start"], self.p["today"], 14.0), "monthly": [], "resources": resources, "ai": rows if meters else None, "ai_status": "complete" if meters else "denied"}
        return empty_raw(cost={SUB_A: cost}, agents=[{"id": agent, "name": "agent1"}], rgs={SUB_A: {"rg-ai": {"name": "RG-AI", "tags": {"Owner": "ai-team"}, "managed_by": ""}}})

    def test_ai_spend_by_model_and_resource_leaves_the_agent_out(self):
        snapshot = self.tool.build_snapshot(self.raw(), self.config, self.p, now(), {})
        ai = snapshot["ai"]
        self.assertEqual((ai["cost"], ai["prev"], ai["month_to_date"]), (100.0, 40.0, 30.0))
        self.assertEqual([(m["name"], m["cost"], m["resources"]) for m in ai["models"]], [("gpt-5.4", 100.0, 1)])
        self.assertEqual([(r["name"], r["rg"], r["top"], r["owner"]["name"]) for r in ai["resources"]], [("aif1", "RG-AI", "gpt-5.4", "ai-team")])
        self.assertEqual(snapshot["agent"], {"name": "agent1", "currency": "USD", "cost": 20.0, "month_to_date": 6.0})
        page = self.tool.render_html(snapshot).replace("\u00a0", " ")
        self.assertIn('id="ai"', page)
        self.assertIn("This agent (agent1) cost 20.00 USD in October and 6.00 USD so far in November.", page)

    def test_without_the_split_by_model_the_resources_are_still_there_and_without_ai_there_is_no_section(self):
        snapshot = self.tool.build_snapshot(self.raw(meters=False), self.config, self.p, now(), {})
        self.assertEqual((snapshot["ai"]["cost"], snapshot["ai"]["models"], snapshot["ai"]["split"]), (100.0, [], "unread"))
        self.assertIn("The split by model could not be read. See Coverage.", self.tool.render_html(snapshot))
        raw = self.raw()
        raw["cost"][SUB_A].update(ai=None, resources=by_month(resource_id("rg-a", "vm1", VM), 300.0, 300.0))
        snapshot = self.tool.build_snapshot(raw, self.config, self.p, now(), {})
        self.assertIsNone(snapshot["ai"])
        self.assertNotIn('id="ai"', self.tool.render_html(snapshot))
        self.assertEqual(self.tool.agent_line(snapshot), "This agent (agent1) has no recorded cost yet.")  # a new agent: no amount without a currency
        raw["cost"][SUB_A]["resources"] = None  # not read is not the same as no cost
        self.assertIsNone(self.tool.agent_cost(raw, self.p))

    def test_the_ai_view_asks_one_query_per_subscription_and_finds_the_agent_by_its_identity(self):
        config = configure(self.tool, subs=(SUB_A, SUB_B))
        raw, agent = self.raw(), resource_id("rg-ops", "agent1", "microsoft.app/agents")
        def answer(method, path, body):
            if path.endswith("microsoft.resourcegraph/resources"):
                if body["query"].startswith("resourcecontainers"):
                    return {"data": [{"id": f"/subscriptions/{x}", "type": "microsoft.resources/subscriptions", "name": x[:4], "subscriptionId": x, "tags": {}} for x in (SUB_A, SUB_B)]}
                return {"data": [{"id": agent, "name": "agent1", "identities": '{"x":{"clientid":"' + config["client_id"] + '"}}'}, {"id": agent + "2", "name": "another", "identities": "{}"}]}
            rows = raw["cost"][SUB_A]["ai"] if SUB_A in path else []
            columns = ["Cost", "BillingMonth", "ResourceId", "MeterSubCategory", "Meter", "Currency"]
            return {"properties": {"columns": [{"name": c} for c in columns], "rows": [[r[c] for c in columns] for r in rows]}}
        opener = PathOpener(answer)
        out = self.tool.query_view(self.tool.run_review(config, now(), opener, "LIVE", "ai"), {"operation": "query", "view": "ai", "limit": 15})
        costs = [body["dataset"] for _, path, body in opener.calls if path.endswith("/query")]
        self.assertEqual((len(opener.calls), len(costs)), (4, 2))
        self.assertEqual([[d["dimensions"]["name"] for d in c["filter"]["or"]] for c in costs], [["ServiceName", "ResourceType"]] * 2)
        self.assertEqual((out["status"], out["headline"].replace("\u00a0", " ")), ("ok", "AI services cost 100 USD in October, up 150% on September, and 30.00 USD so far in November. The most expensive: gpt-5.4."))
        self.assertEqual([next(iter(r)) for r in out["rows"]], ["model", "resource"])
        self.assertIn("agent1) cost 20.00", out["agent"])


    def quick_view(self, answers, limit=15):
        """The ai view; answers: {subscription: rows of its AI cost, or an HTTP error code}."""
        columns = ["Cost", "BillingMonth", "ResourceId", "MeterSubCategory", "Meter", "Currency"]
        def answer(method, path, body):
            if path.endswith("microsoft.resourcegraph/resources"):
                return {"data": [{"id": f"/subscriptions/{x}", "type": "microsoft.resources/subscriptions", "name": f"sub-{x[0]}", "subscriptionId": x, "tags": {"Owner": "platform-engineering"}} for x in answers]
                        if body["query"].startswith("resourcecontainers") else []}
            rows = answers[path.split("/")[2]]
            return http_error("https://management.azure.com/x", rows) if isinstance(rows, int) else {"properties": {"columns": [{"name": c} for c in columns], "rows": [[r[c] for c in columns] for r in rows]}}
        return self.tool.query_view(self.tool.run_review(configure(self.tool, subs=tuple(answers)), now(), PathOpener(answer), "LIVE", "ai"), {"operation": "query", "view": "ai", "limit": limit})

    @staticmethod
    def meters(sub=SUB_A, cost=100.0, currency="USD", name="aif1", meter="5.4 opt Gl 1M Tokens"):
        return [{"Cost": cost, "BillingMonth": "2026-10-01T00:00:00", "ResourceId": resource_id("rg-ai", name, "microsoft.cognitiveservices/accounts", sub), "MeterSubCategory": "Azure OpenAI GPT5", "Meter": meter, "Currency": currency}]

    def test_the_answer_never_passes_its_limit_with_many_accounts(self):
        for accounts in range(24, 60, 3):
            rows = [r for i in range(accounts) for r in self.meters(name=f"account-with-a-long-name-{i:03d}", cost=100.0 + i)]
            out = self.quick_view({SUB_A: rows}, limit=50)
            self.assertLessEqual(self.tool.response_bytes(out), self.tool.TRANSPORT_BYTES, accounts)
            self.assertEqual(out["row_count"], len(out["rows"]))

    def test_ai_cost_that_was_not_read_is_unknown_and_no_model_is_called_the_most_expensive(self):
        out = self.quick_view({SUB_A: 403})
        self.assertEqual((out["status"], out["headline"], out["split_by_model"]), ("error", "The AI cost could not be read, so it is unknown.", "unread"))
        out = self.quick_view({SUB_A: self.meters(), SUB_B: 403})
        self.assertEqual((out["status"], out["split_by_model"]), ("partial", "partial"))
        self.assertTrue(out["headline"].endswith("The split by model is incomplete. See Coverage. Some subscriptions are missing: see the coverage."), out["headline"])
        self.assertEqual(self.quick_view({SUB_A: []})["headline"], "No AI cost in October or so far in November.")
        raw = self.raw()
        raw["cost"][SUB_A]["ai_status"] = "partial"
        page = self.tool.render_html(self.tool.build_snapshot(raw, self.config, self.p, now(), {}))
        self.assertIn("The split by model is incomplete. See Coverage.", page)
        self.assertNotIn("of the AI spend is gpt-5.4", page)

    def test_a_subscription_in_another_currency_is_named_and_not_lost(self):
        out = self.quick_view({SUB_A: self.meters(cost=100.0), SUB_B: self.meters(SUB_B, 200.0, "EUR")})
        self.assertEqual((out["status"], out["summary"]["currency"], out["summary"]["cost"]), ("partial", "EUR", 200.0))
        self.assertEqual(out["coverage"]["issues"], ["Excluded from totals (other billing currency): sub-1"])


class UnreadTests(unittest.TestCase):
    def test_budgets_that_could_not_be_read_are_not_missing_in_the_quick_view(self):
        tool = load_tool()
        def answer(method, path, body):
            if path.endswith("microsoft.resourcegraph/resources"):
                return {"data": [{"id": f"/subscriptions/{SUB_A}", "type": "microsoft.resources/subscriptions", "name": "Prod", "subscriptionId": SUB_A, "tags": {}}]}
            return http_error("https://management.azure.com/x", 403) if path.endswith("/budgets") else {"value": []}
        for mg in ("", "mg-1"):
            out = tool.query_view(tool.run_review(configure(tool, subs=() if mg else (SUB_A,), mg=mg), now(), PathOpener(answer), "LIVE", "alerts"), {"operation": "query", "view": "alerts", "limit": 5})
            self.assertEqual((out["no_monthly_budget"], out["no_monthly_budget_total"]), ([], 0), mg)

    def test_unread_tags_and_budgets_are_unknown_and_not_missing(self):
        tool = load_tool()
        config, p = configure(tool), tool.review_periods(now().date())
        cost = {SUB_A: {"daily": cost_rows(p["daily_start"], p["today"], 100.0), "monthly": [], "resources": by_month(resource_id("rg-a", "vm1", VM), 3000.0, 3000.0)}}
        def review(status, **more):
            return tool.build_snapshot(empty_raw(cost=cost, receipts=[dict(tool.receipt("tags", "src_tags"), status=status)], **more), config, p, now(), {})
        read, failed = review("complete"), review("error", budgets_unread=[SUB_A])
        titles = lambda s: " ".join(f["title"] for f in s["findings"] if f["category"] in ("allocation", "governance"))
        self.assertTrue("misses" in titles(read) or "cost has no" in titles(read) or read["allocation"]["untagged_pct"] == 100)
        self.assertEqual((read["allocation"]["untagged_pct"], failed["allocation"]), (100.0, None))
        self.assertIn("No monthly budget visible", titles(read))
        self.assertEqual(titles(failed), "")
        self.assertIn("The resource tags could not be read, so this is unknown.", tool.render_html(failed))
        self.assertFalse(any(f["owner_source"] for f in failed["findings"]))


if __name__ == "__main__":
    unittest.main()
