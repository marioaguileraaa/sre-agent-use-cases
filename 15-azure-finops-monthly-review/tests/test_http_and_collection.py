import time
import unittest

from support import KQL_WORDS, SUB_A, PathOpener, Response, ScriptedOpener, budget, configure, http_error, kql_aliases, load_tool, now, resource_id, tag_filter

QUERY_URL = f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.CostManagement/query?api-version=2025-03-01"
ARG_URL = "https://management.azure.com/providers/Microsoft.ResourceGraph/resources?api-version=2024-04-01"


class AllowlistTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def test_only_read_endpoints_are_allowed(self):
        check = self.tool.Reader.check_url
        check("POST", QUERY_URL)
        check("POST", ARG_URL)
        check("GET", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Consumption/budgets?api-version=2023-05-01")
        check("GET", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Consumption/tags?api-version=2023-05-01")
        check("GET", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.CostManagement/alerts?api-version=2025-03-01")
        check("POST", QUERY_URL.replace("/providers/Microsoft.CostManagement", "/resourceGroups/rg-a/providers/Microsoft.CostManagement"))
        for method, url in (("GET", QUERY_URL), ("DELETE", ARG_URL), ("PUT", ARG_URL),
                            ("POST", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Compute/virtualMachines/vm1/deallocate"),
                            ("POST", QUERY_URL.replace("https://", "http://")), ("POST", QUERY_URL.replace("management.azure.com", "evil.example.com")),
                            ("GET", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Consumption/budgets/../../x"),
                            ("GET", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Consumption/tags/x"),
                            ("PATCH", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.CostManagement/alerts"),
                            ("GET", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.CostManagement/alerts/one"),
                            ("PUT", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Consumption/budgets/b1"),
                            ("PUT", f"https://management.azure.com/subscriptions/{SUB_A}/providers/Microsoft.Authorization/policyAssignments/a1")):
            with self.subTest(method=method, url=url):
                with self.assertRaises(self.tool.FinOpsError) as ctx:
                    check(method, url)
                self.assertEqual(ctx.exception.code, "unsafe_endpoint")


class ThrottlingAndPagingTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()

    def reader(self, script, budget=600):
        opener = ScriptedOpener(script)
        return self.tool.Reader(lambda: "token", time.monotonic() + budget, opener), opener

    def test_cost_query_waits_for_any_retry_after_header_and_follows_next_link(self):
        page1 = {"properties": {"columns": [{"name": "Cost"}, {"name": "UsageDate"}, {"name": "ServiceName"}, {"name": "Currency"}],
                                "rows": [[10.0, 20261001, "Storage", "USD"]], "nextLink": QUERY_URL + "&$skiptoken=abc"}}
        page2 = {"properties": {"columns": [{"name": "Cost"}, {"name": "UsageDate"}, {"name": "ServiceName"}, {"name": "Currency"}],
                                "rows": [[5.0, 20261002, "Storage", "USD"]], "nextLink": None}}
        throttled = http_error(QUERY_URL, 429, {"x-ms-ratelimit-microsoft.costmanagement-clienttype-retry-after": "17",
                                                "x-ms-ratelimit-microsoft.costmanagement-entity-retry-after": "30"})
        reader, opener = self.reader([throttled, Response(page1), Response(page2)])
        rec = self.tool.receipt("cost_daily:x", "src_cost_daily", SUB_A)
        rows = self.tool.cost_query(reader, SUB_A, {"type": "AmortizedCost"}, rec)
        self.assertEqual([r["Cost"] for r in rows], [10.0, 5.0])
        self.assertEqual(rec["status"], "complete")
        self.assertEqual(rec["pages"], 2)
        self.assertEqual(reader.throttled, 1)
        self.assertEqual(reader.waited, 31)  # the longest retry-after wins (+1 s)
        self.assertIn("$skiptoken=abc", opener.calls[2][1])
        self.assertEqual(opener.calls[2][2], {"type": "AmortizedCost"})  # the body is re-posted with the next link

    def test_persistent_throttling_marks_the_source_as_error_not_as_zero_cost(self):
        hdr = {"x-ms-ratelimit-microsoft.costmanagement-entity-retry-after": "5"}
        reader, _ = self.reader([http_error(QUERY_URL, 429, hdr) for _ in range(6)])
        rec = self.tool.receipt("cost_monthly:x", "src_cost_monthly", SUB_A)
        self.assertIsNone(self.tool.cost_query(reader, SUB_A, {}, rec))
        self.assertEqual(rec["status"], "error")
        self.assertEqual(rec["errors"][0]["http_status"], 429)

    def test_denied_subscription_is_reported_as_denied(self):
        reader, _ = self.reader([http_error(QUERY_URL, 403)])
        rec = self.tool.receipt("cost_monthly:x", "src_cost_monthly", SUB_A)
        self.assertIsNone(self.tool.cost_query(reader, SUB_A, {}, rec))
        self.assertEqual(rec["status"], "denied")
        self.assertIn("Reader", rec["errors"][0]["message"])

    def test_wait_longer_than_the_remaining_budget_is_not_attempted(self):
        hdr = {"x-ms-ratelimit-microsoft.costmanagement-qpu-retry-after": "60"}
        reader, opener = self.reader([http_error(QUERY_URL, 429, hdr)], budget=30)
        rec = self.tool.receipt("cost_daily:x", "src_cost_daily", SUB_A)
        self.assertIsNone(self.tool.cost_query(reader, SUB_A, {}, rec))
        self.assertEqual(len(opener.calls), 1)
        self.assertEqual(reader.waited, 0)

    def test_transport_errors_are_retried_once(self):
        reader, opener = self.reader([TimeoutError("read timed out"), TimeoutError("read timed out")])
        rec = self.tool.receipt("cost_daily:x", "src_cost_daily", SUB_A)
        self.assertIsNone(self.tool.cost_query(reader, SUB_A, {}, rec))
        self.assertEqual(len(opener.calls), 2)
        self.assertEqual(rec["errors"][0]["code"], "transport_failed")

    def test_resource_graph_paging_with_skip_token(self):
        reader, opener = self.reader([Response({"data": [{"id": "/a"}], "$skipToken": "t1"}), Response({"data": [{"id": "/b"}, {"id": "/a"}]})])
        rec = self.tool.receipt("tags", "src_tags")
        rows = self.tool.arg_query(reader, {"subscriptions": [SUB_A]}, "resources | project id", rec)
        self.assertEqual([r["id"] for r in rows], ["/a", "/b"])
        self.assertEqual(opener.calls[1][2]["options"]["$skipToken"], "t1")

    def test_collection_continues_when_one_cost_query_fails(self):
        config = configure(self.tool)
        periods = self.tool.review_periods(now().date())
        containers = Response({"data": [{"id": f"/subscriptions/{SUB_A}", "type": "microsoft.resources/subscriptions", "name": "Prod", "subscriptionId": SUB_A}]})
        empty_arg = Response({"data": []})
        cost_ok = Response({"properties": {"columns": [{"name": "Cost"}, {"name": "UsageDate"}, {"name": "ServiceName"}, {"name": "PricingModel"},
                                                       {"name": "Currency"}], "rows": [[3.0, 20261101, "Storage", "OnDemand", "USD"]]}})
        tag_keys = Response({"properties": {"tags": []}})
        budgets_and_alerts, policies = [Response({"value": []})] * 2, [Response({"data": []}) for _ in range(4)]
        script = [containers, empty_arg, empty_arg, empty_arg, *budgets_and_alerts, *policies, tag_keys, http_error(QUERY_URL, 403), cost_ok,
                  Response({"properties": {"columns": [], "rows": []}})]
        reader, _ = self.reader(script + [empty_arg])
        raw = self.tool.collect(reader, config, periods)
        statuses = {r["id"]: r["status"] for r in raw["receipts"]}
        self.assertEqual(statuses["cost_monthly"], "denied")
        self.assertEqual(statuses["cost_daily"], "complete")
        snapshot = self.tool.build_snapshot(raw, config, periods, now(), {})
        self.assertEqual(snapshot["status"], "partial")
        self.assertTrue(any(f["category"] == "data" for f in snapshot["findings"]))


class ResourceGraphQueryTests(unittest.TestCase):
    def test_no_query_names_a_column_with_a_word_of_the_language(self):
        """Azure answers HTTP 400 to "project kind=...", and the simulated data does not read the queries, so it cannot notice."""
        tool = load_tool()
        config, today, sent = dict(configure(tool), subscriptions=[sub for sub, _ in tool.SELF_TEST_SUBS]), tool.self_test_today(now()), set()
        for view in ("", *tool.LIGHT_VIEWS):
            opener = tool.SelfTestOpener(tool.review_periods(today))
            answer = opener.arg
            opener.arg = lambda query, answer=answer: sent.add(query) or answer(query)
            tool.run_review(config, now(), opener, "SIMULATED", view, today)
        constants = {value for name, value in vars(tool).items() if name.startswith("Q_")}
        self.assertEqual(constants - sent, set())  # every query of the tool is checked
        self.assertTrue(any(query.startswith("resources | where id in~") for query in sent) and tool.q_idle(tool.SNAPSHOT_MAX_AGE_DAYS) in sent)
        self.assertEqual({word: query[:80] for query in sent for word in kql_aliases(query) if word in KQL_WORDS}, {})
        wrong = "t | where a == 'x | project on=1' | project id=tolower(id), kind=tolower(type), type=b | extend a=iff(b == 1, 'by=', c) | summarize count=count(), n=sum(x) by limit=bin(x, 1)"
        self.assertEqual([name for name in kql_aliases(wrong) if name in KQL_WORDS], ["kind", "count", "limit"])


class QuickViewTests(unittest.TestCase):
    """alerts and guardrails read only what they need, and say what they could not read."""

    def setUp(self):
        self.tool = load_tool()
        self.config = configure(self.tool)

    def run_view(self, view, budgets=(), fail=None):
        def answer(method, path, body):
            if fail and fail in path:
                return http_error(QUERY_URL, 403)
            if path.endswith("microsoft.resourcegraph/resources"):
                rows = [{"id": f"/subscriptions/{SUB_A}", "type": "microsoft.resources/subscriptions", "name": "Prod", "subscriptionId": SUB_A, "tags": {}}]
                return {"data": rows if body["query"].startswith("resourcecontainers") else []}
            if path.endswith("/budgets"):
                return {"value": [{k: v for k, v in b.items() if k != "_scope"} for b in budgets]}
            if path.endswith("/alerts"):
                return {"value": []}
            return {"properties": {"columns": [{"name": "Cost"}, {"name": "ResourceId"}, {"name": "ServiceName"}, {"name": "Currency"}],
                                   "rows": [[30.0, resource_id("rg-a", "vm1", "microsoft.compute/virtualmachines"), "Virtual Machines", "USD"]]}}
        opener = PathOpener(answer)
        snapshot = self.tool.run_review(self.config, now(), opener, "LIVE", view)
        return self.tool.query_view(snapshot, {"operation": "query", "view": view, "limit": 15}), opener

    def test_alerts_reads_one_budget_list_and_only_the_costs_of_the_budgets_that_need_action(self):
        out, opener = self.run_view("alerts", [budget("calm", 1000, 100, 200), budget("over", 100, 120, 200, rg="rg-a"), budget("tagged", 100, 95, 120, only=tag_filter("CostCenter", "CC-1"))])
        # the list of the subscription already includes the budgets of its resource groups
        self.assertEqual([p for m, p, _ in opener.calls if m == "GET"], [f"/subscriptions/{SUB_A}/providers/microsoft.consumption/budgets",
                                                                        f"/subscriptions/{SUB_A}/providers/microsoft.costmanagement/alerts"])
        costs = [(path, body["type"], body["dataset"].get("filter")) for _, path, body in opener.calls if path.endswith("/query")]
        self.assertEqual(costs, [(f"/subscriptions/{SUB_A}/resourcegroups/rg-a/providers/microsoft.costmanagement/query", "ActualCost", None)] * 2 +
                         [(f"/subscriptions/{SUB_A}/providers/microsoft.costmanagement/query", "ActualCost", tag_filter("CostCenter", "CC-1"))] * 2)
        self.assertEqual([r["budget"] for r in out["rows"]], ["over", "tagged", "calm"])
        self.assertIn("vm1", out["rows"][0]["drivers"])
        self.assertEqual((out["no_monthly_budget"], out["no_monthly_budget_total"]), ([], 0))

    def test_guardrails_uses_only_resource_graph_and_sees_what_is_assigned_above(self):
        out, opener = self.run_view("guardrails")
        self.assertEqual({(m, p) for m, p, _ in opener.calls}, {("POST", "/providers/microsoft.resourcegraph/resources")})
        self.assertEqual([b["options"].get("authorizationScopeFilter") for _, _, b in opener.calls if "policyresources" in b["query"]], ["AtScopeAboveAndBelow"] * 3)
        self.assertEqual((out["summary"]["assigned"], out["summary"]["tags_covered"]), (0, 0))

    def test_a_denied_source_is_reported_and_is_never_a_zero(self):
        out, _ = self.run_view("alerts", fail="/budgets")
        self.assertEqual(out["status"], "error")
        self.assertIn("budgets: denied", out["coverage"]["issues"][0])
        out, _ = self.run_view("alerts", [budget("b", 1000, 900, 950)], fail="/alerts")
        self.assertEqual((out["status"], len(out["rows"])), ("partial", 1))
        out, _ = self.run_view("alerts", [budget("b", 1000, 900, 950)], fail="/query")
        self.assertEqual(out["rows"][0]["drivers"], "Not available: see Coverage.")


if __name__ == "__main__":
    unittest.main()
