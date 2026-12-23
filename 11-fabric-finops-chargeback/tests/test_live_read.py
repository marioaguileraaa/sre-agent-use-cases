"""The live read against fictional answers of Azure, Fabric and Microsoft Graph: what it asks, what it never asks and what it says when something is missing."""
import io
import itertools
import json
import os
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlsplit

from support import (ARM, AZURE, DFS, EXCLUDED, EXCLUDED_GROUP, FAB, FOREIGN_GROUP, GRAPH, GROUP_NAME, ITEM_GROUP, LIMIT, MAIL, NAME, PAGE, PBI, PERSON, RID, SUB, VIEWS, WORKSPACES, FabricAPI, Page, Response,
                     bad_joins, files, fixed, folder, group, size, sys, tool, uid)

UNREAD = ("top_identities", "top_items", "spark_notebooks", "access_by_group", "failed_refreshes", "stale_refreshes", "tenant_settings", "items_unchanged_90_days", "idle_workspaces_on_paid_capacity")


def run(api, period="last_7d", constants=None, **call):
    """One live run: the answer, the page and the complete JSON. Nothing private may appear in any output, nor in what the tool prints."""
    log = io.StringIO()
    with folder(), patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": ""}), patch.dict(sys.modules, api.modules()), patch("time.sleep"), redirect_stdout(log), redirect_stderr(log):
        answer = tool(**(constants or {}))(period=period, **call)
        page, data, *tables = files(answer)
    everything = "\n".join([page, json.dumps(data), json.dumps(answer), log.getvalue(), *tables])
    private = ["fictional-token", group(0), ITEM_GROUP] + ([] if call.get("identities") == "visible" else [NAME, PERSON, "example.invalid"])
    problems = [text for text in private if text in everything] + bad_joins(answer, page, data, *tables) + Page(page).problems
    if problems or size(answer) > LIMIT:
        raise AssertionError((size(answer), problems))
    return answer, page, data


def urls(api):
    return [url for _, url, _ in api.calls]


class ScopeTests(unittest.TestCase):
    def scopes(self, api, expected, access=None):
        """Spark and OneLake are asked only for the expected workspaces. The scanner and the groups, for all of them unless the configuration says which."""
        self.assertEqual({url.split("/")[-3] for url in urls(api) if "/spark/livySessions" in url}, expected)
        self.assertEqual({url[len(DFS) + 1:] for url in urls(api) if url.startswith(DFS)}, expected)
        access = set(WORKSPACES + [EXCLUDED]) if access is None else access
        self.assertEqual([set(kw["json"]["workspaces"]) for _, url, kw in api.calls if url.endswith("/getInfo")], [access])
        groups = {group(WORKSPACES.index(w)) for w in access - {EXCLUDED}} | ({ITEM_GROUP} if WORKSPACES[0] in access else set()) | ({EXCLUDED_GROUP} if EXCLUDED in access else set())
        self.assertEqual({urlsplit(url).path.split("/")[3] for url in urls(api) if url.startswith(GRAPH)}, groups)

    def test_without_configuration_it_reads_what_the_identity_can_open(self):
        api = FabricAPI()
        answer, page, data = run(api)
        self.assertEqual((answer["status"], answer["coverage"]["status"], answer["coverage"]["auth_mode"], data["headline"]["total_cost"]), ("ok", "complete", "same_tenant", 4.8))
        self.assertEqual((data["onelake"]["bytes"], data["onelake"]["objects_complete"], len(data["access_by_group"])), (7 * 1024, 6, 8))
        self.assertIn("Live data", page)
        self.assertNotIn("imulated", page)
        self.scopes(api, set(WORKSPACES))
        self.assertEqual(next(kw["json"]["workspaces"][0] for _, url, kw in api.calls if url.endswith("/getInfo")), EXCLUDED)  # the scan takes time: first the ones on a capacity
        for expected in (f"{FAB}/admin/workspaces{PAGE}", f"{ARM}/Microsoft.CostManagement/query{PAGE}", f"{GRAPH}/{group(0)}/transitiveMembers/microsoft.graph.user{PAGE}"):
            self.assertIn(expected, urls(api))
        shared = next(g for g in data["access_by_group"] if g["items"])
        self.assertEqual((shared["group"], shared["member_operations"], shared["items"][0]["permission"]), (GROUP_NAME, 1, "Read"))

    def test_every_request_only_reads(self):
        api = FabricAPI()
        run(api, "last_30d")
        for method, url, kwargs in api.calls:
            self.assertFalse(kwargs["allow_redirects"])
            self.assertTrue(method == "GET" or method == "POST" and ("/Microsoft.CostManagement/query" in url or url.endswith("/admin/workspaces/getInfo")), (method, url))
            self.assertIn(urlsplit(url).netloc, {"management.azure.com", "api.fabric.microsoft.com", "api.powerbi.com", "graph.microsoft.com", "onelake.dfs.fabric.microsoft.com", "prices.azure.com"})

    def test_spark_and_onelake_are_read_only_where_the_identity_can_enter(self):
        for visible in ([WORKSPACES[0], WORKSPACES[5]], [WORKSPACES[1]], []):
            with self.subTest(visible=visible):
                api = FabricAPI()
                api.visible = visible
                answer, page, data = run(api)
                self.assertEqual((data["sources"]["workspace_discovery"]["status"], data["sources"]["workspace_discovery"]["count"]), ("ok" if visible else "pending", len(visible)))
                self.assertEqual(data["status"], "ok" if visible else "partial")
                self.scopes(api, set(visible))
                if not visible:
                    self.assertIn("give it, or its group, the Viewer role on each one", answer["coverage"]["how_to_fix"])
        for failure, status in (("discovery-denied", "denied"), ("discovery-timeout", "error"), ("discovery-throttled", "error"), ("discovery-loop", "partial"), ("discovery-escape", "partial"), ("discovery-invalid", "partial")):
            with self.subTest(failure=failure):
                api = FabricAPI(failure)
                _, _, data = run(api)
                self.scopes(api, set())
                self.assertEqual((data["status"], data["sources"]["workspace_discovery"]["status"], data["sources"]["cost"]["status"]), ("partial", status, "ok"))
                self.assertEqual([data["sources"][name]["status"] for name in ("spark", "onelake", "access_workspaces", "access_items", "group_members")], ["pending", "pending", "ok", "ok", "ok"])
        api = FabricAPI("admin-denied")
        _, _, data = run(api)
        self.scopes(api, set(WORKSPACES))
        self.assertEqual((data["sources"]["workspaces"]["status"], data["sources"]["spark"]["status"]), ("denied", "ok"))

    def test_the_configuration_can_narrow_the_scope(self):
        api = FabricAPI()
        _, _, data = run(api, constants={"WORKSPACE_IDS": WORKSPACES[:2], "SUBSCRIPTION_IDS": [SUB]})
        self.scopes(api, set(WORKSPACES[:2]), access=set(WORKSPACES[:2]))
        self.assertNotIn(f"{FAB}/workspaces", urls(api))
        self.assertEqual(data["status"], "ok")
        api = FabricAPI()
        _, page, data = run(api, constants={"READ_ONELAKE": False, "READ_GROUP_MEMBERS": False})
        self.assertFalse(any("graph.microsoft.com" in s or "storage.azure.com" in s for s in api.scopes))
        self.assertFalse(any(url.startswith((GRAPH, DFS)) for url in urls(api)))
        self.assertEqual((data["status"], data["optional_sources_not_read"]), ("ok", ["onelake", "group_members"]))
        self.assertIn("It is turned off in the configuration of the tool.", page)

    def test_spark_is_asked_only_where_there_is_a_capacity(self):
        api = FabricAPI("no-capacity")
        _, _, data = run(api)
        self.assertEqual({url.split("/")[-3] for url in urls(api) if "/spark/livySessions" in url}, {WORKSPACES[0]})
        self.assertEqual((data["sources"]["spark"]["status"], data["sources"]["spark"]["note"]), ("ok", "1/1 workspaces read"))

    def test_people_are_shown_only_on_request(self):
        api = FabricAPI()
        _, page, data = run(api, identities="visible")
        self.assertIn(MAIL, page)
        self.assertIn(f"{NAME} ({MAIL})", page)
        self.assertEqual(data["identities"], "visible")
        api = FabricAPI()
        run(api)
        self.assertFalse(any("displayName" in url for url in urls(api) if url.startswith(GRAPH)))  # it does not even ask for the names


class AzureTests(unittest.TestCase):
    def estate(self, api, others, capacity_error=None, cost_error=None, deleted=False, log_error=None):
        """More subscriptions without a capacity. capacity_error and cost_error: what the first one answers when it is asked for its capacities or its cost.

        deleted: the first one had a capacity in the period, with a cost of 5.00 EUR on a settled day. log_error: what its Activity Log answers."""
        ask, subs = api.request, [SUB] + others

        def request(method, url, **kwargs):
            if url == AZURE:
                api.calls.append((method, url, kwargs))
                return Response({"value": [{"subscriptionId": sid, "displayName": f"Subscription {n}", "state": "Enabled"} for n, sid in enumerate(subs)] + [{"subscriptionId": uid(98), "displayName": "Closed", "state": "Disabled"}]})
            if url.startswith(AZURE + "/") and not url.startswith(f"{AZURE}/{SUB}/"):
                api.calls.append((method, url, kwargs))
                if capacity_error and url.endswith("/Microsoft.Fabric/capacities") and others[0] in url:
                    return Response({"error": {"code": capacity_error[1], "message": MAIL}}, capacity_error[0])
                if cost_error and "/Microsoft.CostManagement/query" in url and others[0] in url:
                    return Response({"error": {"code": "NotSupported", "message": MAIL}}, cost_error)
                if log_error and "/Microsoft.Insights/" in url and others[0] in url:
                    return Response({"error": {"code": "AuthorizationFailed", "message": MAIL}}, log_error)
                if deleted and "/Microsoft.CostManagement/query" in url and others[0] in url and kwargs["json"]["dataset"]["granularity"] == "Daily":
                    row = [int((api.yesterday - timedelta(days=4)).strftime("%Y%m%d")), "Compute Pool Capacity Usage CU", RID.replace(SUB, others[0]), 5, 50, "EUR"]
                    return Response({"properties": {"columns": [{"name": name} for name in ("UsageDate", "Meter", "ResourceId", "Cost", "UsageQuantity", "Currency")], "rows": [row]}})
                return Response({"properties": {"columns": [{"name": "Cost"}], "rows": []}} if method == "POST" else {"value": []})
            return ask(method, url, **kwargs)
        api.request = request
        return api

    def test_with_many_subscriptions_the_cost_is_read_where_there_is_a_capacity(self):
        asked = lambda api: {url.split("/")[4] for url in urls(api) if "/Microsoft.CostManagement/query" in url}
        api = self.estate(FabricAPI(), [uid(50 + n) for n in range(10)])
        _, page, data = run(api)
        self.assertEqual((asked(api), data["status"], data["sources"]["arm"]["note"], data["sources"]["cost"]["note"]), ({SUB}, "ok", "11/11 subscriptions complete.", "1/1 subscriptions complete. 10 without a capacity now were not asked"))
        self.assertIn("The cost was not read in 10 subscriptions without a capacity now, so a capacity that was deleted there in the period is missing.", page)
        self.assertFalse(any(uid(98) in url for url in urls(api)))  # a disabled subscription is not read
        api = self.estate(FabricAPI(), [uid(50), uid(51)], deleted=True)  # with a few, a capacity that no longer exists is not lost
        answer, page, data = run(api)
        self.assertEqual((asked(api), data["headline"]["total_cost"]), ({SUB, uid(50), uid(51)}, 9.8))
        self.assertNotIn("without a capacity now", page + json.dumps(answer))
        context = [url.split("/")[4] for _, url, kw in api.calls if "/Microsoft.CostManagement/query" in url and kw["json"]["dataset"]["granularity"] == "Monthly"]
        self.assertEqual(sorted(context), [SUB, uid(50)])  # the months are asked only where there is or was a capacity
        _, page, data = run(self.estate(FabricAPI(), [uid(50), uid(51)], deleted=True, log_error=403))  # its hours on are not zero: they are not known
        self.assertEqual((data["sources"]["activity_log"]["status"], data["status"], data["headline"]["total_cost"], data["headline"]["on_hours"]), ("partial", "partial", 9.8, None))
        api = self.estate(FabricAPI(), [uid(50 + n) for n in range(6)])
        run(api, constants={"SUBSCRIPTION_IDS": [SUB, uid(50)]})
        self.assertEqual(asked(api), {SUB, uid(50)})

    def test_a_subscription_that_never_used_fabric_is_not_a_gap_and_a_denied_one_is(self):
        _, _, data = run(self.estate(FabricAPI(), [uid(50)], (409, "MissingSubscriptionRegistration")))
        self.assertEqual((data["status"], data["sources"]["arm"]["status"]), ("ok", "ok"))
        # the same answer about anything else is a gap: without the Activity Log, the hours on are not known
        api = FabricAPI()
        ask = api.request
        api.request = lambda method, url, **kwargs: Response({"error": {"code": "MissingSubscriptionRegistration"}}, 409) if "/Microsoft.Insights/" in url else ask(method, url, **kwargs)
        _, _, data = run(api)
        self.assertEqual((data["status"], data["sources"]["activity_log"]["status"], data["headline"]["on_hours"]), ("partial", "error", None))
        _, _, data = run(self.estate(FabricAPI(), [uid(50)], (403, "AuthorizationFailed")))
        self.assertEqual((data["status"], data["sources"]["arm"]["status"], data["sources"]["arm"]["http"]), ("partial", "partial", 403))

    def test_a_subscription_without_a_capacity_never_leaves_the_report_without_its_cost(self):
        for error in (400, 403, 404):
            with self.subTest(error=error):
                answer, _, data = run(self.estate(FabricAPI(), [uid(50)], cost_error=error))
                self.assertEqual((answer["coverage"]["status"], answer["coverage"]["note"]),
                                 ("complete", "The cost was not read in 1 subscription without a capacity now, so a capacity that was deleted there in the period is missing."))
                self.assertEqual((data["status"], data["headline"]["total_cost"], data["sources"]["cost"]["http"], data["sources"]["cost"]["note"]),
                                 ("ok", 4.8, 200, "1/2 subscriptions complete. The rest have no Fabric capacity now"))
        # nobody knows whether this one has a capacity, so its cost is a gap
        _, _, data = run(self.estate(FabricAPI(), [uid(50)], (403, "AuthorizationFailed"), cost_error=403))
        self.assertEqual((data["status"], data["sources"]["cost"]["status"], data["headline"]["total_cost"]), ("partial", "partial", None))

    def test_without_the_reader_role_it_says_which_roles_are_missing(self):
        answer, _, data = run(FabricAPI("no-reader"))
        self.assertEqual((data["status"], data["headline"]["total_cost"], data["sources"]["subscriptions"]["status"], data["sources"]["cost"]["status"]), ("partial", None, "pending", "pending"))
        self.assertIn("it needs Reader and Cost Management Reader", data["sources"]["subscriptions"]["note"])
        self.assertIn("Permission pending", answer["coverage"]["gaps"][0])

    def test_the_owner_comes_from_the_resource_group_when_the_capacity_has_none(self):
        _, _, data = run(FabricAPI("group-owner"))
        owners = {(a["owner"], a["owner_source"]) for a in data["actions"] if a["owner"]}
        self.assertTrue(owners <= {("data-and-analytics", "tag BusinessOwner of subscription Synthetic subscription"), (GROUP_NAME, "admin group of Unit 0")}, owners)

    def test_periods_are_closed_utc_days_and_include_the_weeks_to_compare(self):
        end = datetime(2026, 12, 16, tzinfo=timezone.utc)
        for n, shift in ((7, 7), (14, 14), (30, 28)):
            with self.subTest(days=n), fixed():
                api = FabricAPI()
                _, page, data = run(api, f"last_{n}d")
                dates = [(end - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n, 0, -1)]
                keys = [d.replace("-", "") for d in dates]
                self.assertEqual((data["window_utc"], data["window_hours"], [r["date"] for r in data["cost_daily"]]), ([dates[0], "2026-12-16"], n * 24, keys))
                self.assertIn("to 15 Dec 2026", page)
                before = (end - timedelta(days=n + shift)).strftime("%Y-%m-%d")
                first = {"Daily": before, "Monthly": "2026-01-01", "None": dates[0]}
                for body in (kw["json"] for _, url, kw in api.calls if "/Microsoft.CostManagement/query" in url):
                    self.assertEqual(body["timePeriod"], {"from": first[body["dataset"]["granularity"]] + "T00:00:00Z", "to": "2026-12-15T23:59:59Z"})
                log = next(kw["params"]["$filter"] for _, url, kw in api.calls if url.endswith("/eventtypes/management/values"))
                self.assertIn(f"eventTimestamp ge '{before}T00:00:00Z'", log)
                asked = sorted(url for url in urls(api) if "/admin/activityevents" in url)
                self.assertEqual(asked, [f"{PBI}/admin/activityevents?startDateTime='{d}T00:00:00.000Z'&endDateTime='{d}T23:59:59.999Z'" for d in dates[-27:]])
                self.assertEqual((data["activity_coverage"]["incomplete_dates"], data["status"]), (keys[:-27], "ok"))

    def test_period_edges_and_history_do_not_change_the_period(self):
        with fixed():
            _, _, data = run(FabricAPI("edges"))
            self.assertEqual((data["headline"]["total_cost"], data["headline"]["on_hours"], data["focus_capacity"]["auto_suspend_utc"]), (4.8, 106, "22:00"))
            self.assertEqual((data["sources"]["activity"]["count"], data["spark_notebooks"][0]["sessions"], data["spark_notebooks"][0]["hours"]), (2, 2, round(35 / 60, 2)))
            _, _, plain = run(FabricAPI())
            _, page, history = run(FabricAPI("history"))
        for name in ("headline", "subscription_context", "cost_daily", "chargeback_by_workspace", "reservation", "change"):
            self.assertEqual(history[name], plain[name])
        self.assertEqual([(r["cost"], r["in_progress"]) for r in history["cost_monthly"]], [(777, False), (4.8, True)])
        self.assertIn("it is not added to the period or to the chargeback", page)


class MissingDataTests(unittest.TestCase):
    def test_azure_roles_alone_give_cost_and_hours_but_never_a_false_zero(self):
        with fixed():
            answer, page, data = run(FabricAPI("fabric-denied"), "last_30d")
        self.assertEqual((data["status"], data["headline"]["total_cost"], data["headline"]["on_hours"]), ("partial", 4.8, 14))
        for name in UNREAD:
            self.assertIsNone(data[name], name)
        self.assertEqual([(c["name"], c["workspaces"], c["items"]) for c in data["capacities"]], [("demo", None, None)])
        self.assertEqual(sum(data["chargeback_not_assignable"].values()), 4.8)
        self.assertIn("Fabric denied access to the agent identity.", page)
        self.assertIn("step A2 of the guide has the script and the two tenant settings", answer["coverage"]["how_to_fix"])
        for wrong in ("None recorded", "No operations were recorded", "No refreshes were", "deleted or not in the inventory", "with recorded operations", "No records."):
            self.assertNotIn(wrong, page)

    def test_everything_denied_never_shows_zero_as_evidence(self):
        _, page, data = run(FabricAPI("all-denied"))
        self.assertEqual(data["status"], "partial")
        for name in ("total_cost", "monthly_saving_identified", "on_hours", "uptime_pct", "utilization_pct_while_on"):
            self.assertIsNone(data["headline"][name], name)
        for name in UNREAD + ("capacities", "chargeback_by_workspace", "chargeback_not_assignable", "change", "capacity_changes"):
            self.assertIsNone(data[name], name)
        self.assertIn("The billed cost could not be read", page)

        def zeros(value, path=""):
            if isinstance(value, dict):
                return [x for k, v in value.items() for x in zeros(v, f"{path}.{k}")]
            if isinstance(value, list):
                return [x for v in value for x in zeros(v, path)]
            return [path] if value == 0 and not isinstance(value, bool) else []

        api = FabricAPI("all-denied")
        with folder(), patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": ""}), patch.dict(sys.modules, api.modules()), patch("time.sleep"):
            for view in VIEWS:
                if view != "actions":
                    answer = tool()(operation="summary", view=view)
                    self.assertEqual([x for x in zeros(answer) if x not in (".actions_total", ".rows.records")], [], view)
                    self.assertTrue(answer.get("rows") or "rows" not in answer or answer["not_read"], view)
                    self.assertTrue(any(gap.startswith("Denied: ") for gap in answer["coverage"]["gaps"]), view)

    def test_the_two_optional_sources_are_not_a_failure(self):
        api = FabricAPI("denied")
        _, page, data = run(api)
        self.assertEqual((data["status"], data["onelake"]["status"], data["onelake"]["bytes"], data["sources"]["group_members"]["status"]), ("ok", "optional", None, "optional"))
        self.assertTrue(all(g["members"] is None for g in data["access_by_group"]))
        self.assertEqual(len([url for url in urls(api) if url.startswith(GRAPH)]), 1)  # without the permission, one answer is enough
        self.assertIn("it needs two read permissions in Microsoft Graph (step 2b of the guide)", page)
        _, _, data = run(FabricAPI("tokens"))
        self.assertEqual((data["status"], data["onelake"]["status"], data["sources"]["group_members"]["status"]), ("partial", "error", "error"))
        self.assertEqual(data["sources"]["token_gr"]["note"], "Could not get the read credential (AADSTS5002723)")

    def test_partial_answers_stay_partial(self):
        _, page, data = run(FabricAPI("mixed"))
        for name in ("access_items", "group_members", "onelake", "spark"):
            self.assertEqual(data["sources"][name]["status"], "partial")
        self.assertEqual((data["sources"]["group_members"]["http"], data["onelake"]["objects_complete"]), (400, 4))
        self.assertIn("the group is not visible yet", page)
        _, _, data = run(FabricAPI("loop"))
        self.assertEqual((data["sources"]["spark"]["status"], data["onelake"]["status"], data["onelake"]["bytes"]), ("partial", "partial", None))
        api = FabricAPI("escape")
        _, _, data = run(api)
        self.assertEqual(data["sources"]["group_members"]["status"], "partial")
        self.assertFalse(any(FOREIGN_GROUP in url for url in urls(api)))

    def test_a_gap_in_the_activity_only_removes_the_interval_that_touches_it(self):
        with fixed():
            _, _, data = run(FabricAPI("one-gap"))
            self.assertEqual((data["pause_analysis"]["intervals_used"], data["pause_analysis"]["intervals_on_days_without_activity_data"]), (1, 1))
            self.assertEqual((data["headline"]["idle_after_last_work_hours"], data["activity_coverage"]["incomplete_dates"], data["status"]), (8, ["20261212"], "partial"))
            _, page, data = run(FabricAPI("gap"))
            self.assertIsNone(data["headline"]["monthly_saving_identified"])
            self.assertFalse(data["pause_whatif"])
            self.assertNotIn("No activity affected", page)

    def test_a_row_without_a_cost_is_not_a_cost_of_zero(self):
        answer, page, data = run(FabricAPI("null-cost"))
        self.assertEqual((data["status"], data["sources"]["cost"]["status"], data["headline"]["total_cost"], answer["headline"]["cost"]), ("partial", "partial", None, None))
        self.assertIn("Some rows have no cost", data["sources"]["cost"]["note"])
        self.assertNotIn("reservation probably covers", page)

    def test_known_zero_no_signal_and_missing_price(self):
        with fixed():
            _, page, quiet = run(FabricAPI("quiet"))
            self.assertEqual((quiet["headline"]["monthly_saving_identified"], quiet["pause_analysis"]["intervals_without_recorded_activity"]), (None, 1))
            self.assertIn("No estimate", page)
            _, _, invalid = run(FabricAPI("invalid"))
            self.assertIsNone(invalid["focus_capacity"]["price_per_cu_hour"])
            self.assertFalse(invalid["size_scenarios"] or invalid["pause_whatif"])
            _, page, zero = run(FabricAPI("zero"))
            self.assertEqual((zero["headline"]["idle_after_last_work_hours"], zero["headline"]["monthly_saving_identified"]), (0.5, 0))
            self.assertIn("0.00 EUR<small> a month", page)
            _, page, priced = run(FabricAPI("reservation"))
            self.assertEqual((priced["reservation"]["evaluable"], priced["reservation"]["annual_reservation"]), (True, {"1y": 1200.0}))
            self.assertNotIn("A reservation cannot be evaluated", page)

    def test_the_time_limit_leaves_the_rest_pending_and_never_marks_it_as_read(self):
        api = FabricAPI()
        limit = {"READ_SECONDS": 105}
        with patch("time.monotonic", side_effect=itertools.chain([10], itertools.repeat(200))):
            answer, page, data = run(api, constants=limit)
        self.assertFalse(api.calls)
        for text in (answer["coverage"]["how_to_fix"], page):
            self.assertIn("raise READ_SECONDS in the code of the tool, and the timeout of the tool to that value plus 120 seconds", text)
        with patch("time.monotonic", side_effect=itertools.chain([10], itertools.repeat(200))):
            _, _, data_ = run(FabricAPI(), constants={"READ_SECONDS": 400})
        self.assertEqual((data_["status"], "budget" in data_["sources"]), ("ok", False))
        self.assertEqual((data["status"], data["sources"]["budget"]["status"], data["headline"]["total_cost"], data["onelake"]["bytes"]), ("partial", "partial", None, None))
        # the time ends after the daily cost: it is there, and the context that was not read says so
        now, api = [0.0], FabricAPI()
        ask = api.request

        def slow(method, url, **kwargs):
            answer = ask(method, url, **kwargs)
            if url.endswith("/Microsoft.CostManagement/query" + PAGE):
                now[0] = 104.0
            return answer
        api.request = slow
        with patch("time.monotonic", lambda: now[0]):
            _, _, data = run(api, constants=limit)
        self.assertEqual((data["headline"]["total_cost"], data["sources"]["cost"]["status"], data["sources"]["activity_log"]["status"]), (4.8, "ok", "ok"))
        for name in ("sub_costs", "cost_monthly"):
            self.assertNotEqual(data["sources"][name]["status"], "ok")
            self.assertRegex(data["sources"][name]["note"], "0/1.*pending")

    def throttled(self, retry_after, second_page=False, elapsed=0, scan=False):
        api, now, calls, waits = FabricAPI(), [0.0], [], []
        address = f"{FAB}/admin/items"
        target = f"{PBI}/admin/workspaces/getInfo" if scan else address + (PAGE if second_page else "")
        ask = api.request

        def request(method, url, **kwargs):
            if second_page and url == address:
                return Response({"itemEntities": ask(method, url, **kwargs).json()["itemEntities"][:2], "continuationUri": address + PAGE})
            if url == target:
                calls.append((method, now[0]))
                if len(calls) == 1:
                    now[0] += elapsed
                    if retry_after is None:
                        raise RuntimeError("transport")
                    return Response({}, 429, Retry_After=retry_after)
            return ask(method, url, **kwargs)

        def sleep(seconds):
            if seconds not in (1.5, 2):  # Pauses between cost queries and scan checks.
                waits.append(seconds)
                now[0] += seconds

        api.request = request
        with patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": ""}), patch.dict(sys.modules, api.modules()), fixed(), patch("time.monotonic", lambda: now[0]), patch("time.sleep", sleep), folder():
            data = files(tool(READ_SECONDS=105)(period="last_7d"))[1]
        return data, calls, waits

    def test_retry_after_is_respected_or_the_source_stays_partial(self):
        for header, seconds in (("7", 7), ("60", 60), ("Wed, 16 Dec 2026 18:38:42 GMT", 60)):
            with self.subTest(header=header):
                data, calls, waits = self.throttled(header)
                self.assertEqual((waits, calls, data["status"]), ([seconds], [("GET", 0), ("GET", seconds)], "ok"))
        for header, elapsed in (("120", 0), ("60", 45), ("NaN", 0)):
            with self.subTest(header=header, elapsed=elapsed):
                data, calls, waits = self.throttled(header, second_page=True, elapsed=elapsed)
                found = data["sources"]["items"]
                self.assertEqual((waits, len(calls), found["status"], found["http"], found["count"]), ([], 1, "partial", 429, 2))
        for header in ("7", None):
            with self.subTest(scan=header):  # a scan is a request that starts work: it is never repeated
                data, calls, waits = self.throttled(header, scan=True)
                self.assertEqual((calls, waits), ([("POST", 0)], []))
                self.assertNotEqual(data["sources"]["access_items"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
