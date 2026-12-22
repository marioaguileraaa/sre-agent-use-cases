import unittest
from datetime import date, datetime, timedelta, timezone

from support import SUB_A, budget, configure, empty_raw, load_tool, now


def daily_rows(start, end, per_day, extra=None):
    rows, d = [], start
    while d <= end:
        rows.append({"Cost": per_day, "UsageDate": int(d.strftime("%Y%m%d")), "ServiceName": "Storage", "PricingModel": "OnDemand", "Currency": "USD"})
        for svc, amount in (extra or {}).get(d, {}).items():
            rows.append({"Cost": amount, "UsageDate": int(d.strftime("%Y%m%d")), "ServiceName": svc, "PricingModel": "OnDemand", "Currency": "USD"})
        d += timedelta(days=1)
    return rows


def monthly(month, rg, service, cost):
    return {"Cost": cost, "BillingMonth": f"{month}-01T00:00:00", "ResourceGroupName": rg, "ServiceName": service, "Currency": "USD"}


def resource(month, rid, cost, location="EU West"):
    return {"Cost": cost, "BillingMonth": f"{month}-01T00:00:00", "ResourceId": rid, "ResourceLocation": location, "Currency": "USD"}


def rid(rg, rtype, name):
    return f"/subscriptions/{SUB_A}/resourcegroups/{rg}/providers/{rtype}/{name}"


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        self.config = configure(self.tool)
        self.periods = self.tool.review_periods(now().date())
        self.start, self.today = self.periods["daily_start"], self.periods["today"]

    def raw(self, daily=None, months=None, resources=None, **extra):
        return empty_raw(cost={SUB_A: {"daily": daily if daily is not None else daily_rows(self.start, self.today, 100.0),
                                       "monthly": months if months is not None else [], "resources": resources if resources is not None else []}}, **extra)

    def analyze(self, raw, config=None):
        return self.tool.analyze(raw, config or self.config, self.periods, now())

    def test_unusual_day_needs_the_median_the_same_weekday_and_the_floor(self):
        spike, small = date(2026, 10, 20), date(2026, 10, 27)
        extra = {spike: {"Virtual Machines": 80.0}, small: {"Bandwidth": 15.0}}
        d = self.start
        while d <= self.today:  # a weekly job every Thursday is normal: the same weekday a week before cost the same
            if d.weekday() == 3:
                extra[d] = {"Backup": 30.0}
            d += timedelta(days=1)
        a = self.analyze(self.raw(daily=daily_rows(self.start, self.today, 100.0, extra)))
        self.assertEqual([u["date"] for u in a["unusual"]], ["2026-10-20"])
        self.assertEqual(a["unusual"][0]["drivers"][0]["service"], "Virtual Machines")
        self.assertEqual(a["unusual"][0]["severity"], "high")

    def test_forecast_uses_settled_days_and_the_seven_day_run_rate(self):
        a = self.analyze(self.raw())
        self.assertEqual(a["totals"]["mtd"], 300.0)  # 1-3 Nov as recorded so far
        self.assertEqual(a["totals"]["settled_days"], 1)  # 3 Nov minus 2 days of latency
        self.assertAlmostEqual(a["totals"]["forecast"], 3000.0)
        self.assertEqual(a["totals"]["run_rate"], 100.0)

    def test_a_day_that_azure_has_not_settled_and_looks_doubled_is_explained_next_to_the_month_to_date(self):
        yesterday = self.today - timedelta(days=1)
        self.assertGreater(yesterday, self.periods["complete"])
        note = "This figure may go down: Azure is still processing 2 Nov, which shows 180 USD against a typical 100 USD."
        for extra, told in ((80.0, True), (55.0, False)):  # 180 and 155 against a typical day of 100
            snapshot = self.tool.build_snapshot(self.raw(daily=daily_rows(self.start, self.today, 100.0, {yesterday: {"Virtual Machines": extra}})), self.config, self.periods, now(), {})
            self.assertEqual(self.tool.kpis(snapshot).get("month_to_date_note"), note if told else None)
            self.assertEqual(note in self.tool.plain(self.tool.render_html(snapshot)), told)
            self.assertEqual((snapshot["unusual"], snapshot["totals"]["forecast"]), ([], 3000.0))

    def test_month_over_month_jump_and_new_service(self):
        months = [monthly("2026-09", "rg-app", "Virtual Machines", 1000), monthly("2026-10", "rg-app", "Virtual Machines", 1500),
                  monthly("2026-09", "rg-app", "Storage", 1000), monthly("2026-10", "rg-app", "Storage", 1100),
                  monthly("2026-10", "rg-ai", "Foundry Tools", 200)]
        a = self.analyze(self.raw(months=months))
        jumps = {(j["kind"], j["name"]): j for j in a["jumps"]}
        self.assertEqual(jumps[("service", "Virtual Machines")]["severity"], "high")
        self.assertNotIn(("service", "Storage"), jumps)
        self.assertEqual({(n["kind"], n["name"]) for n in a["new"]}, {("service", "Foundry Tools"), ("rg", "rg-ai")})
        self.assertEqual(a["totals"]["review"], 2800.0)
        self.assertEqual(a["totals"]["prev"], 2000.0)

    def test_budget_status_and_findings(self):
        raw = self.raw(budgets=[budget("over", 1000, 1100, 1300), budget("fc", 1000, 500, 1200), budget("risk", 1000, 850, 880), budget("ok", 1000, 300, 600)])
        snapshot = self.tool.build_snapshot(raw, self.config, self.periods, now(), {})
        status = {b["name"]: b["status"] for b in snapshot["budgets"]}
        self.assertEqual(status, {"over": "over", "fc": "forecast_over", "risk": "risk", "ok": "ok"})
        sev = {f["title"]: f["severity"] for f in snapshot["findings"] if f["category"] == "budget"}
        self.assertEqual(sorted(sev.values()), ["critical", "high", "medium"])
        self.assertFalse([f for f in snapshot["findings"] if f["category"] == "governance"])

    def test_subscription_without_budget_gets_a_suggested_amount(self):
        snapshot = self.tool.build_snapshot(self.raw(), self.config, self.periods, now(), {})
        gov = [f for f in snapshot["findings"] if f["category"] == "governance"]
        self.assertEqual(len(gov), 1)
        self.assertIn("3,300\u00a0USD", gov[0]["action"])  # 110% of the 3,000 forecast

    def test_commitment_options_count_once(self):
        def rec(kind, term, look, amount):
            sub_cat = "Reservations" if kind == "ri" else "SavingsPlans"
            problem = "Consider virtual machine reserved instance" if kind == "ri" else "Consider purchasing a savings plan"
            return {"id": f"/x/{kind}{term}{look}", "subscriptionId": SUB_A, "problem": problem,
                    "ext": {"recommendationSubCategory": sub_cat, "term": term, "lookbackPeriod": look, "savingsAmount": str(amount),
                            "savingsCurrency": "USD", "vmSize": "Standard_D4s_v5" if kind == "ri" else "", "region": "westeurope", "scope": "Single"}}
        raw = self.raw(advisor=[rec("ri", "P1Y", "30", 150), rec("ri", "P3Y", "30", 280), rec("ri", "P1Y", "7", 140), rec("sp", "P1Y", "30", 120)])
        a = self.analyze(raw)
        self.assertEqual(a["commitment"]["best_saving"], 150.0)
        self.assertEqual(a["commitment"]["items"][0]["saving_3y"], 280.0)
        self.assertEqual(a["commitment"]["alternatives"][0]["kind"], "sp")
        self.assertEqual(a["savings_total"], 150.0)

    def test_only_open_recommendations_count_and_the_1_year_figure_has_only_1_year_options(self):
        """Same shape as a real subscription, with invented sizes: 32 cost recommendations, 14 of them already completed."""
        def rec(name, status, term="", look="", amount=None, size=""):
            kind = "SavingsPlans" if name == "plan" else "Reservations"
            ext = {"recommendationSubCategory": kind, "term": term, "lookbackPeriod": look, "savingsAmount": amount, "savingsCurrency": "USD", "vmSize": size} if term else {}
            return {"id": f"/adv/{name}{term}{look}", "subscriptionId": SUB_A, "resourceId": "" if term else rid("rg-a", "microsoft.compute/virtualmachines", name), "value": name,
                    "status": status, "problem": "Consider virtual machine reserved instance" if term and name != "plan" else "Consider purchasing a savings plan" if term else "Right-size or shutdown underutilized virtual machines", "ext": ext}
        def size(name, status, year=None, three=None):
            return [rec(name, status, term, look, str(amount - cut), "Standard_" + name) for term, amount in (("P1Y", year), ("P3Y", three)) if amount
                    for look, cut in (("30", 0), ("60", 1), ("7", 2))]
        still_open = size("D4s_v5", "New", 170, 270) + size("E8s_v5", "New", three=22) + [rec("plan", "New", "P1Y", "30", "120"), rec("plan", "New", "P3Y", "30", "190")] + [rec(f"vm{i}", "New") for i in range(7)]
        completed = size("F4s_v2", "Completed", 13, 20) + size("B2ms", "Completed", 3, 5) + [rec("vm8", "Completed"), rec("vm9", "Completed")]
        self.assertEqual((len(still_open), len(completed)), (18, 14))
        a = self.analyze(self.raw(advisor=still_open + completed))
        c = a["commitment"]
        self.assertEqual((c["best_saving"], [(i["sku"], i["term"], i["saving"], i["saving_3y"]) for i in c["items"]]), (170.0, [("Standard_D4s_v5", "P1Y", 170.0, 270.0)]))
        self.assertEqual([(i["kind"], i["saving"]) for i in c["alternatives"]], [("sp", 120.0)])
        self.assertEqual([(i["sku"], i["term"], i["saving"]) for i in c["not_1_year"]], [("Standard_E8s_v5", "P3Y", 22.0)])
        self.assertEqual((a["savings_total"], a["advisor_left_out"]), (170.0, {"completed": 14}))
        compute = [dict(row, ServiceName="Virtual Machines") for row in daily_rows(self.start, self.today, 100.0)]
        snapshot = self.tool.build_snapshot(self.raw(daily=compute, advisor=still_open + completed), self.config, self.periods, now(), {})
        evidence = next(f["evidence"] for f in snapshot["findings"] if f["category"] == "commitment").replace("\u00a0", " ")
        self.assertIn("170.00 USD a month (1 year). Options without a 1-year term are not counted: 22.00 USD a month.", evidence)
        rows = self.tool.query_view(snapshot, {"view": "savings", "limit": 50})["rows"]
        self.assertEqual([(r["commitment"], r.get("in_total", True)) for r in rows if "commitment" in r], [("Standard_D4s_v5", True), ("Standard_E8s_v5", False)])

    def test_advisor_configuration_and_state_decide_what_is_listed(self):
        def vm(name, cpu="4", group="rg-a", **more):
            return {"id": "/adv/" + name, "subscriptionId": SUB_A, "resourceGroup": group, "resourceId": rid(group, "microsoft.compute/virtualmachines", name), "value": name, "status": "New",
                    "typeId": "e10b1381-5f0a-47ff-8c7b-37bd13d7c974", "problem": "Right-size or shutdown underutilized virtual machines",
                    "ext": {"savingsAmount": "10", "savingsCurrency": "USD", "MaxCpuP95": cpu}, **more}
        def setting(group="", exclude="false", cpu=""):
            return {"id": "/cfg/" + group, "itemType": "microsoft.advisor/configurations", "subscriptionId": SUB_A, "resourceGroup": group, "exclude": exclude, "cpu": cpu}
        rows = [vm("open"), vm("busy", cpu="7"), vm("sandbox", group="rg-test"), vm("tracked", tracked="true"), vm("dismissed", status="Dismissed"),
                vm("snoozed", suppressions=["rule"]), vm("done", status="Completed"), setting(cpu="5"), setting("RG-Test", "True")]
        a = self.analyze(self.raw(advisor=rows))
        self.assertEqual([s["name"] for s in a["savings"]], ["open"])
        self.assertEqual(a["advisor_left_out"], {"busy": 1, "excluded": 1, "tracked": 1, "postponed": 2, "completed": 1})
        self.assertEqual(self.analyze(self.raw(advisor=[vm("open"), setting(exclude="true")]))["savings"], [])
        for column in ("itemType", "status", "tracked", "suppressions", "suppression", "exclude", "cpu", "savings"):
            self.assertIn(f" {column}=", self.tool.Q_ADVISOR)

    def test_when_advisor_fails_the_headline_says_it_and_nothing_is_recommended_without_a_figure(self):
        compute = [dict(row, ServiceName="Virtual Machines") for row in daily_rows(self.start, self.today, 100.0)]
        disk = rid("rg-a", "microsoft.compute/disks", "d1")
        idle = [{"id": disk, "name": "d1", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "unattached_disk"}]
        def review(status, source="advisor", **more):
            receipts = [dict(self.tool.receipt(key, "src_" + key), status=status if key == source else "complete") for key in ("idle", "advisor")]
            return self.tool.build_snapshot(self.raw(daily=compute, resources=[resource("2026-10", disk, 20.0)], receipts=receipts, **more), self.config, self.periods, now(), {})
        commitments = lambda s: [f["title"] for f in s["findings"] if f["category"] == "commitment"]
        read, failed = review("complete", idle=idle), review("error", idle=idle)
        self.assertEqual((len(commitments(read)), commitments(failed)), (1, []))
        self.assertTrue(failed["headline"]["text"].endswith("1 savings opportunity is worth about 20.00 USD a month. This is incomplete: Azure Advisor could not be read."))
        self.assertTrue(review("denied")["headline"]["text"].endswith("Savings are unknown: Azure Advisor could not be read."))
        self.assertTrue(review("partial", "idle")["headline"]["text"].endswith("Savings are unknown: Idle resources could not be read in full."))
        for view in ("summary", "savings"):
            self.assertNotIn("savings_note", self.tool.query_view(read, {"view": view, "limit": 5})["kpis"])
            self.assertEqual(self.tool.query_view(failed, {"view": view, "limit": 5})["kpis"]["savings_note"], "Incomplete: Azure Advisor could not be read.")
        page = self.tool.render_html(failed)
        self.assertIn("This list is unknown: Azure Advisor could not be read. See Coverage.", page)
        self.assertNotIn("has no open cost recommendations", page)
        self.assertEqual(page.count("<b>Not read</b>"), 2)  # commitments and recommendations: not zero

    def test_advisor_saving_uses_the_customers_prices_before_list_prices(self):
        def saving(ext, savings=None):
            return self.tool.advisor_saving({"ext": ext, "savings": savings}, "USD")
        prices = {"contracted": {"dailyPotentialSavings": 2, "dailyPotentialSavingsInBillingCurrency": 1.8}, "retail": {"dailyPotentialSavings": 3},
                  "billingCurrency": "EUR", "providerCurrency": "USD"}
        self.assertEqual(saving({"savingsAmount": "40", "savingsCurrency": "USD"}, prices), (40.0, "USD", False))
        self.assertEqual(saving({"savingsAmount": ""}, prices), (54.75, "EUR", False))
        self.assertEqual(saving({}, dict(prices, contracted=None)), (91.25, "USD", True))
        self.assertEqual(saving({}), (None, "USD", False))
        plan = {"id": "/adv/1", "subscriptionId": SUB_A, "resourceId": rid("rg-a", "microsoft.web/serverfarms", "asp-web"), "value": "asp-web", "problem": "Right-size the App Service plan",
                "ext": {}, "savings": dict(prices, contracted=None)}
        snapshot = self.tool.build_snapshot(self.raw(advisor=[plan]), self.config, self.periods, now(), {})
        self.assertIn("91.25\u00a0USD a month at list price", next(f["evidence"] for f in snapshot["findings"] if "asp-web" in f["title"]))

    def test_idle_resources_use_last_month_cost_and_skip_replica_disks(self):
        disk, asr, vm, os_disk, nic = (rid("rg-a", "microsoft.compute/disks", "d1"), rid("rg-a", "microsoft.compute/disks", "vm9_osdisk-asrreplica"),
                                      rid("rg-a", "microsoft.compute/virtualmachines", "vm1"), rid("rg-a", "microsoft.compute/disks", "vm1_os"),
                                      rid("rg-a", "microsoft.network/networkinterfaces", "nic1"))
        idle = [{"id": disk, "name": "d1", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "unattached_disk", "size": 128, "sku": "Premium_LRS"},
                {"id": asr, "name": "vm9_osdisk-asrreplica", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "unattached_disk"},
                {"id": vm, "name": "vm1", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "deallocated_vm", "osDisk": os_disk, "dataDisks": []},
                {"id": nic, "name": "nic1", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "orphaned_nic"}]
        resources = [resource("2026-10", disk, 20.0), resource("2026-10", os_disk, 7.5), resource("2026-10", asr, 3.0)]
        a = self.analyze(self.raw(resources=resources, idle=idle))
        by_name = {s["name"]: s for s in a["savings"]}
        self.assertNotIn("vm9_osdisk-asrreplica", by_name)
        self.assertEqual(by_name["d1"]["saving"], 20.0)
        self.assertEqual(by_name["vm1"]["saving"], 7.5)
        self.assertEqual(by_name["nic1"]["saving"], 0.0)
        snapshot = self.tool.build_snapshot(self.raw(resources=resources, idle=idle), self.config, self.periods, now(), {})
        nic_finding = next(f for f in snapshot["findings"] if "nic1" in f["title"])
        self.assertEqual((nic_finding["severity"], nic_finding["category"]), ("info", "hygiene"))

    def vm_off_now(self, day, compute, status="complete", check="deallocated_vm", **item):
        """The review of a VM that is off while it runs, with one disk of 7.50 USD a month. compute: what the VM cost in each month."""
        vm, disk = rid("rg-a", "microsoft.compute/virtualmachines", "vm1"), rid("rg-a", "microsoft.compute/disks", "vm1_os")
        periods = self.tool.review_periods(date(2026, 11, day))
        rows = [dict(resource(month, vm, cost), ServiceName="Virtual Machines") for month, cost in compute.items()] + [dict(resource("2026-10", disk, 7.5), ServiceName="Storage")]
        raw = self.raw(daily=daily_rows(periods["daily_start"], periods["today"], 100.0), resources=rows,
                       idle=[{"id": vm, "name": "vm1", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": check, "vmSize": "Standard_D4s_v5", "osDisk": disk, "dataDisks": [], **item}],
                       receipts=[dict(self.tool.receipt("cost_resources", "src_cost_resources"), status=status)])
        raw["cost"][SUB_A].update(resources_status=status, resources=rows if status in ("complete", "partial") else None)
        snapshot = self.tool.build_snapshot(raw, self.config, periods, datetime(2026, 11, day, 7, tzinfo=timezone.utc), {})
        return snapshot, next((f for f in snapshot["findings"] if "vm1" in f["title"]), None)

    def test_a_vm_that_stops_every_evening_is_in_use_and_not_waste(self):
        for day, compute, months in ((20, {"2026-09": 300.0, "2026-10": 324.0, "2026-11": 180.0}, "this month, so it is in use"),
                                     (3, {"2026-09": 300.0, "2026-10": 324.0}, "this month or in October, so it is in use"),  # early in the month, the one before counts too
                                     (20, {"2026-11": 0.0}, "this month, so it is in use")):  # hours covered by a reservation, with the invoice view of the cost
            with self.subTest(day=day, compute=compute):
                snapshot, finding = self.vm_off_now(day, compute)
                self.assertEqual((finding, snapshot["savings"]["total"], snapshot["savings"]["items"], snapshot["savings"]["vms_in_use"]["names"]), (None, 0, [], ["vm1"]))
                self.assertIn(f"1 VM was off when the review ran and is not in this list: it had compute cost {months}.", self.tool.render_html(snapshot))

    def test_a_vm_without_compute_shows_the_proof_and_only_its_disks_count(self):
        for day, compute, since in ((20, {"2026-10": 324.0}, "1 Nov 2026"), (20, {"2026-09": 12.0}, "1 Oct 2026"), (20, {}, "1 Sep 2026"), (3, {"2026-09": 12.0}, "1 Oct 2026")):
            with self.subTest(day=day, compute=compute):
                snapshot, finding = self.vm_off_now(day, compute)
                self.assertIn(f"Standard_D4s_v5 \u00b7 Deallocated and no compute cost since {since} \u00b7 disks only \u00b7 7.50\u00a0USD a month", finding["evidence"])
                self.assertEqual((finding["title"], finding["saving"], snapshot["savings"]["total"], snapshot["savings"]["vms_in_use"]["names"]), ("Deallocated VM: vm1", 7.5, 7.5, []))
        self.assertEqual(self.vm_off_now(8, {"2026-10": 324.0})[1], None)  # six settled days are not enough

    def test_without_its_compute_cost_a_vm_is_only_something_to_check(self):
        for status in ("partial", "error", "skipped"):
            with self.subTest(status=status):
                snapshot, finding = self.vm_off_now(20, {}, status=status)
                self.assertEqual((finding["title"], finding["saving"], finding["severity"], finding["category"]), ("To check: deallocated VM vm1", None, "info", "hygiene"))
                self.assertTrue(finding["evidence"].endswith("Deallocated now, but its compute cost could not be read, so it may be in use"))
                self.assertNotIn(finding["id"], {f["id"] for f in snapshot["actions"]})
                self.assertEqual(snapshot["savings"]["total"], 0)
                self.assertIn("The cost of each resource could not be read", snapshot["headline"]["text"])
                row = self.tool.query_view(snapshot, {"view": "savings", "limit": 5})["rows"][0]
                self.assertEqual(row, {"check": "deallocated_vm", "name": "vm1", "rg": "rg-a", "detail": finding["evidence"], "to_check": True, "in_total": False})
                page = self.tool.render_html(snapshot)
                self.assertIn("<b>to check</b>", page)
                self.assertIn("Those rows are not in the total.", page)

    def test_what_is_off_or_loose_for_the_moment_is_never_added(self):
        snapshot, finding = self.vm_off_now(20, {"2026-10": 324.0, "2026-11": 180.0}, check="stopped_vm")  # it pays for compute in both states: nobody knows since when
        self.assertIn("stopped when the review ran \u00b7 up to 324.00\u00a0USD a month", finding["evidence"])
        self.assertEqual((finding["severity"], finding["saving"], snapshot["savings"]["total"]), ("medium", None, 0))
        self.assertIn("<b>up to 324.00\u00a0USD</b>", self.tool.render_html(snapshot))
        disk = rid("rg-a", "microsoft.compute/disks", "d")
        def disk_review(**item):
            idle = [{"id": disk, "name": "d", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "unattached_disk", "size": 64, "sku": "Premium_LRS", **item}]
            snapshot = self.tool.build_snapshot(self.raw(resources=[resource("2026-10", disk, 20.0)], idle=idle), self.config, self.periods, now(), {})
            return snapshot["savings"]["total"], next(f for f in snapshot["findings"] if f["resource_id"] == disk)
        total, finding = disk_review(detached="2026-11-01T18:00:00Z")  # two days ago: a cluster that stops at night, or a VM that is being rebuilt
        self.assertEqual((total, finding["title"], finding["saving"]), (0, "To check: unattached disk d", None))
        self.assertIn("unattached since 1 Nov 2026 \u00b7 up to 20.00\u00a0USD a month", finding["evidence"])
        self.assertEqual([disk_review(**item)[0] for item in ({"detached": "2026-09-01T18:00:00Z"}, {}, {"name": "pvc-1"}, {"name": "pvc-1", "detached": "2026-09-01T18:00:00Z"})], [20, 20, 0, 20])

    def test_advisor_and_resource_graph_findings_are_not_double_counted(self):
        disk = rid("rg-a", "microsoft.compute/disks", "d1")
        idle = [{"id": disk, "name": "d1", "resourceGroup": "rg-a", "subscriptionId": SUB_A, "check": "unattached_disk"}]
        advisor = [{"id": "/adv/1", "subscriptionId": SUB_A, "problem": "Review unattached disks and decide whether you still need them",
                    "resourceId": disk, "value": "d1", "ext": {}}]
        a = self.analyze(self.raw(resources=[resource("2026-10", disk, 20.0)], idle=idle, advisor=advisor))
        self.assertEqual(len([s for s in a["savings"] if s["id"] == disk]), 1)
        self.assertEqual(a["savings_total"], 20.0)
        self.assertEqual(a["savings"][0]["also"], ["advisor"])

    def test_allocation_counts_resource_group_tags_only_with_inheritance(self):
        r1, r2 = rid("rg-a", "microsoft.compute/disks", "d1"), rid("rg-b", "microsoft.compute/disks", "d2")
        raw = self.raw(resources=[resource("2026-10", r1, 60.0), resource("2026-10", r2, 40.0)],
                       tags={r1: {"costcenter": "CC1", "OWNER": "team-a", "environment": "prod"}},
                       rgs={SUB_A: {"rg-b": {"name": "rg-b", "tags": {"costcenter": "CC2", "owner": "team-b", "Environment": "dev"}}}})
        self.assertEqual(self.analyze(raw)["allocation"]["all_pct"], 100.0)
        self.tool.TAG_INHERITANCE = False
        config = configure(self.tool)
        alloc = self.analyze(raw, config)["allocation"]
        self.assertEqual(alloc["all_pct"], 60.0)
        self.assertEqual(alloc["rgs"][0]["rg"], "rg-b")

    def test_excluded_resource_groups_hide_idle_findings(self):
        self.tool.EXCLUDED_RESOURCE_GROUPS = [r"^rg-sandbox"]
        config = configure(self.tool)
        idle = [{"id": rid("rg-sandbox-1", "microsoft.compute/disks", "d1"), "name": "d1", "resourceGroup": "rg-sandbox-1", "subscriptionId": SUB_A,
                 "check": "unattached_disk"}]
        self.assertEqual(self.analyze(self.raw(idle=idle), config)["savings"], [])

    def test_mixed_currency_subscription_is_excluded_from_totals(self):
        raw = self.raw(months=[monthly("2026-10", "rg", "Storage", 100)])
        raw["subs"].append("22222222-2222-2222-2222-222222222222")
        raw["cost"]["22222222-2222-2222-2222-222222222222"] = {"daily": [dict(r, Currency="EUR") for r in daily_rows(self.start, self.today, 1.0)],
                                                              "monthly": [dict(monthly("2026-10", "rg", "Storage", 5), Currency="EUR")], "resources": []}
        a = self.analyze(raw)
        self.assertEqual(a["currency"], "USD")
        self.assertEqual(a["other_currency"], ["22222222-2222-2222-2222-222222222222"])
        self.assertEqual(a["totals"]["review"], 100.0)


if __name__ == "__main__":
    unittest.main()
