"""The live read against fictional answers of Azure, Fabric and Microsoft Graph: what it asks, what it never asks and what it says when something is missing."""
import io
import itertools
import json
import os
import re
import threading
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlsplit

from support import (ARM, AZURE, CAPACITY, DFS, EXCLUDED, EXCLUDED_GROUP, FAB, FOREIGN_GROUP, GRAPH, GROUP_NAME, ITEM_GROUP, LIMIT, MAIL, NAME, PAGE, PBI, PERSON, REGION, RID, SUB, VAULT, VIEWS, WORKSPACES, FabricAPI, Page, Response,
                     bad_joins, clock, files, fixed, folder, group, in_chat, size, sys, tool, uid)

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

    def test_people_are_shown_only_on_request(self):
        api = FabricAPI()
        _, page, data = run(api, identities="visible")
        self.assertIn(MAIL, page)
        self.assertIn(f"{NAME} ({MAIL})", page)
        self.assertEqual(data["identities"], "visible")
        api = FabricAPI()
        run(api)
        self.assertFalse(any("displayName" in url for url in urls(api) if url.startswith(GRAPH)))  # it does not even ask for the names


class RealShapeTests(unittest.TestCase):
    """What the first run with a real tenant found. The simulated services had an easier shape, so the tests did not see it."""

    def test_every_page_of_the_activity_is_read_from_the_approved_server(self):
        api = FabricAPI()
        api.parts, event = 4, api.events(str(api.yesterday))[0]
        api.events = lambda day: [dict(event, CreationTime=f"{day}T{hour:02d}:00:00Z") for hour in (9, 12, 15)]  # one in each page but the first
        _, page, data = run(api)
        source = data["sources"]["activity"]
        self.assertEqual((source["status"], source["count"], data["activity_coverage"]["complete_days"], data["top_identities"][0]["operations"]), ("ok", 21, 7, 21))
        self.assertNotIn("no activity data", page)
        asked = [url for url in urls(api) if "/admin/activityevents" in url]
        self.assertEqual((len(asked), {urlsplit(url).netloc for url in asked}), (7 * 4, {"api.powerbi.com"}))  # the token of the agent never goes to the server of the link
        self.assertIn("28 requests", source["note"])

    def limited(self, period, accepted, parts=3, retry_after="1800"):
        """Power BI accepts some requests and then answers that the limit of the hour is over. parts: requests that each day needs."""
        api, asked = FabricAPI(), []
        api.parts, ask = parts, api.request

        def request(method, url, **kwargs):
            if "/admin/activityevents" in url:
                asked.append(url)
                if len(asked) > accepted:
                    api.calls.append((method, url, kwargs))
                    return Response({"error": {"code": "TooManyRequests", "message": MAIL}}, 429, Retry_After=retry_after)
            return ask(method, url, **kwargs)
        api.request = request
        return api, asked, *run(api, period)

    def test_when_the_requests_of_the_hour_run_out_the_newest_days_are_there(self):
        with fixed():
            api, asked, answer, page, data = self.limited("last_30d", 40)
        done = [d["date"] for d in data["cost_daily"] if d["activity_complete"]]
        self.assertEqual(done, [d["date"] for d in data["cost_daily"]][-len(done):])  # without holes, up to yesterday
        self.assertGreaterEqual(len(done), 40 // 3 - 3)  # at most the few that were being read are lost
        self.assertLessEqual(len(asked), 40 + 4)  # and nothing else is asked
        why = "Power BI accepts 200 requests an hour for the activity, and "
        self.assertEqual((data["status"], data["sources"]["activity"]["status"], data["sources"]["activity"]["http"]), ("partial", "partial", 429))
        for text in (page, answer["coverage"]["how_to_fix"]):
            self.assertIn(why + "part of them were used before this run. Run the report again in an hour, or ask for the last 7 days.", text)
        self.assertIn(f"{len(done)}/27 days read", answer["coverage"]["gaps"][0])
        self.assertIn(f"The split uses {len(done)} of the 27 days of activity", page)
        self.assertIn(f"The split uses {len(done)} of the 27 days of activity", answer["reading"])
        self.assertNotIn("budget", data["sources"])  # more time to read would not help
        self.assertNotIn("READ_SECONDS", json.dumps(answer))
        for accepted in (3, 0):  # one day, or none
            with self.subTest(accepted=accepted), fixed():
                _, _, answer, page, data = self.limited("last_7d", accepted)
                for text in (page, answer["coverage"]["how_to_fix"]):
                    self.assertIn(why + "part of them were used before this run. Run the report again in an hour.", text)
        self.assertEqual([x["operations"] for x in data["top_identities"]], [None])  # known only by a Spark session
        for period, parts, text in (("last_30d", 12, "these 30 days need more. Ask for the last 7 days."), ("last_7d", 40, "these 7 days need more. The report uses the newest ones.")):
            with self.subTest(parts=parts), fixed():  # a large tenant: to wait an hour would change nothing
                _, _, answer, page, data = self.limited(period, 200, parts)
                self.assertGreaterEqual(data["activity_coverage"]["complete_days"], 200 // parts - 4)
                self.assertIn(why + text, answer["coverage"]["how_to_fix"])
                self.assertNotIn("in an hour", page)

    def test_a_paused_capacity_is_not_a_missing_role(self):
        with fixed():
            answer, page, data = run(FabricAPI("paused"))
        self.assertEqual([data["sources"][name]["status"] for name in ("spark", "onelake")], ["paused", "paused"])
        self.assertNotIn("Viewer role", page + json.dumps(answer))
        on = "run the report with the capacity on"
        self.assertRegex(page, rf"The Spark sessions were not read\.</b>[^<]*Fabric gives them only while the capacity is on, and the capacity is paused now: {on}\.")
        self.assertIn(on, answer["coverage"]["how_to_fix"])
        for name in ("Possible saving", "The saving of an earlier pause cannot be estimated.", "What if the capacity were paused earlier?"):
            self.assertRegex(page, rf"(?s){re.escape(name)}.{{0,220}}the capacity is paused now: {on}", name)
        self.assertIn(on, answer["saving_basis"])
        self.assertIn("6 on a capacity that is paused now", data["sources"]["spark"]["note"])

    def spark(self, api, **constants):
        """The workspaces that were asked for their Spark sessions, and the status and the note of the source."""
        _, _, data = run(api, constants=constants)
        return {url.split("/")[-3] for url in urls(api) if "/spark/livySessions" in url}, data["sources"]["spark"]["status"], data["sources"]["spark"]["note"]

    def test_a_workspace_without_capacity_is_not_asked_for_spark_nor_counted(self):
        on_capacity, results = set(WORKSPACES[:4]), {"paused": ("paused", "0/4 workspaces read \u00b7 4 on a capacity that is paused now"), None: ("ok", "4/4 workspaces read")}
        lists = (f"{FAB}/workspaces", f"{FAB}/admin/workspaces")
        for (failure, result), (first, second) in itertools.product(results.items(), (lists, lists[::-1])):  # the two lists arrive in any order
            with self.subTest(failure=failure, first=first):
                api, over = FabricAPI(failure), threading.Event()
                api.free, ask = WORKSPACES[4:], api.request

                def request(method, url, **kwargs):
                    if url.startswith(second + "?") or url == second:
                        over.wait(10)
                    answer = ask(method, url, **kwargs)
                    if url == first + PAGE:
                        over.set()
                    return answer
                api.request = request
                self.assertEqual(self.spark(api), (on_capacity, *result))
        for failure, result in results.items():  # with WORKSPACE_IDS there is only the list of the administrator, and Spark says that they have none
            api = FabricAPI(failure)
            api.free = WORKSPACES[4:]
            self.assertEqual(self.spark(api, WORKSPACE_IDS=WORKSPACES), (set(WORKSPACES), *result))
        self.assertEqual(self.spark(FabricAPI("no-capacity"), WORKSPACE_IDS=WORKSPACES), ({WORKSPACES[0]}, "ok", "1/1 workspaces read"))
        api = FabricAPI()
        api.free = WORKSPACES
        self.assertEqual(self.spark(api), (set(), "not_applicable", "No workspace on a capacity"))

    def test_another_capacity_that_is_paused_does_not_hide_the_saving_of_the_main_one(self):
        api, other = FabricAPI("reservation"), WORKSPACES[5]
        ask = api.request

        def request(method, url, **kwargs):
            answer = ask(method, url, **kwargs)
            if "/spark/livySessions" in url and other in url:
                return Response({"errorCode": "CapacityNotActive", "message": MAIL}, 404)
            if url.partition("?")[0] in (f"{FAB}/admin/workspaces", f"{FAB}/workspaces"):
                for row in answer.json().get("workspaces") or answer.json().get("value") or []:
                    row["capacityId"] = uid(61) if row["id"] == other else row["capacityId"]
            return answer
        api.request = request
        with fixed():
            answer, page, data = run(api)
        self.assertEqual((data["sources"]["spark"]["status"], data["sources"]["spark"]["note"]), ("partial", "5/6 workspaces read \u00b7 1 on a capacity that is paused now"))
        self.assertIsNotNone(data["headline"]["monthly_saving_identified"])
        self.assertIn("1 workspace is on another capacity that is paused now", answer["coverage"]["how_to_fix"])

    def test_a_dashboard_and_a_dataflow_are_complete_items(self):
        _, _, data = run(FabricAPI())
        self.assertEqual((data["status"], data["sources"]["access_items"]["status"], data["sources"]["group_members"]["status"]), ("ok", "ok", "ok"))
        items = next(g["items"] for g in data["access_by_group"] if g["items"])
        self.assertEqual({(i["item"], i["permission"]) for i in items}, {("Summary", "Read"), ("Board", "ReadReshare"), ("Flow", "ReadWrite")})

    def test_the_tenant_settings_are_read_with_either_name(self):
        for name in ("tenantSettings", "value"):
            with self.subTest(name), fixed():
                api = FabricAPI()
                api.settings = name
                data = run(api)[2]
                self.assertEqual((data["sources"]["tenant_settings"]["status"], [(r["setting"], r["enabled"]) for r in data["tenant_settings"] or []]), ("ok", [("Users can create Fabric items", True)]))

    def test_the_sign_in_to_the_other_tenant_says_which_way_worked(self):
        two = {"FEDERATED_APP_CLIENT_ID": uid(70), "TARGET_FABRIC_TENANT_ID": uid(71)}
        both = dict(two, CROSS_TENANT_CERT_KEYVAULT_URL=VAULT, CROSS_TENANT_CERT_NAME="agent-certificate")
        federated, certificate = "Signed in with the federated credential", "Signed in with the certificate of Key Vault"
        for constants, vault, refused, note in ((two, None, (), federated), (both, 200, (), certificate),
                                                (both, 403, (), f"{federated}. The certificate of Key Vault could not be read (HTTP 403)"),
                                                (both, 200, ("certificate",), f"{federated}. The certificate of Key Vault was not accepted (AADSTS700027)")):
            with self.subTest(note=note):
                api = FabricAPI()
                api.vault, api.refused = vault, refused
                answer, _, data = run(api, constants=constants)
                self.assertEqual((data["sources"]["cross_tenant_auth"]["status"], data["sources"]["cross_tenant_auth"]["note"]), ("ok", note))
                self.assertEqual((data["status"], data["auth_mode"], data["headline"]["total_cost"]), ("ok", "cross_tenant", 4.8))
        api = FabricAPI()
        api.refused = ("certificate", "federated")
        answer, _, data = run(api, constants=both)
        self.assertEqual((data["sources"]["cross_tenant_auth"]["status"], data["sources"]["cross_tenant_auth"]["note"]),
                         ("error", "No way to sign in worked. The certificate of Key Vault could not be read (HTTP 403). The federated credential was not accepted (AADSTS700027)"))
        self.assertEqual((data["status"], answer["coverage"]["status"], data["headline"]["total_cost"]), ("partial", "partial", None))


class SavedReadingTests(unittest.TestCase):
    """For one hour, the questions of a chat use its last report or question. A second reading would spend the requests that Power BI accepts."""

    def api(self, failure=None):
        with fixed():  # its yesterday is the one of the chat
            return FabricAPI(failure)

    @contextmanager
    def chat(self, api, place="/root/sreagent"):
        """A chat in its own folder, at 18:37 UTC. It gives the way to call the tool some minutes later."""
        def ask(minutes=0, constants=None, **call):
            moment = datetime(2026, 12, 16, 18, 37, 42) + timedelta(minutes=minutes)
            with clock(*moment.timetuple()[:6]), patch.dict(sys.modules, api.modules()), patch("time.sleep"), in_chat(here, place):
                return tool(**(constants or {}))(**dict({"operation": "summary", "period": "last_7d"}, **call))
        with folder() as here, patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": ""}):
            yield here, ask

    def test_no_view_loses_anything_when_it_comes_from_a_saved_reading(self):
        calls = [dict(view=view, limit=limit) for view in VIEWS for limit in (1, 50)]
        for failure in (None, "reservation", "edges", "gap", "mixed", "paused", "denied", "no-reader", "all-denied"):
            with self.subTest(failure=failure):
                api = self.api(failure)
                with self.chat(api) as (_, ask):
                    fresh = [ask(data="now", **call) for call in calls]
                for first in ({"operation": "report"}, {"view": "coverage"}):  # the file of a report, and the one that a question leaves
                    with self.chat(api) as (_, ask):
                        ask(**first)
                        asked = len(api.calls), len(api.scopes)
                        saved = [ask(minutes=30, **call) for call in calls]
                        self.assertEqual((len(api.calls), len(api.scopes)), asked)  # not even a token
                    for call, new, old in zip(calls, fresh, saved):
                        self.assertEqual((new["read_from"], old["read_from"]), ("fresh", "saved"))
                        self.assertEqual(dict(old, read_from="fresh"), new, call)
                        self.assertEqual(old["read_at"], "2026-12-16 18:37 UTC (19:37 Madrid)")
                        self.assertLessEqual(size(old), LIMIT)

    def test_when_a_question_reads_the_sources_again(self):
        api = self.api()
        for place in ("/root/sreagent", "/usr"):
            with self.chat(api, place) as (_, ask):
                self.assertEqual([ask(operation="report")["status"], ask(59)["read_from"], ask(61)["read_from"], ask(62)["read_from"]], ["ok", "saved", "fresh", "saved"])
        cases = (("another period", 0, {}, {"period": "last_14d"}), ("names shown", 0, {}, {"identities": "visible"}), ("names hidden again", 0, {"identities": "visible"}, {}),
                 ("new data", 0, {}, {"data": "now"}), ("other settings", 0, {}, {"constants": {"WORKSPACE_IDS": WORKSPACES[:1]}}), ("after midnight", 320, {}, {"minutes": 325}),
                 ("after a demo", 1793, {"operation": "self_test"}, {"minutes": 1794}))  # half past midnight of an 18th: the demo has the same days
        for name, minutes, first, then in cases:
            with self.subTest(name), self.chat(api) as (_, ask):
                self.assertEqual(ask(minutes, **dict({"operation": "report"}, **first))["status"], "ok")
                self.assertEqual(ask(**dict({"minutes": minutes}, **then))["read_from"], "fresh")
        with self.chat(api) as (_, ask):  # each chat has its own
            self.assertEqual(ask()["read_from"], "fresh")
        for name, damage in (("another version", lambda text: text.replace('"version": "', '"version": "0.')), ("half a file", lambda text: text[:len(text) // 2]), ("no object", lambda text: "[1]")):
            with self.subTest(name), self.chat(api) as (here, ask):
                ask()
                file, = here.iterdir()
                file.write_text(damage(file.read_text(encoding="utf-8")), encoding="utf-8")
                self.assertEqual(ask()["read_from"], "fresh")
        with self.chat(api) as (here, ask), patch("pathlib.Path.write_text", side_effect=OSError("full")):
            self.assertEqual([ask()["read_from"], ask()["read_from"], list(here.iterdir())], ["fresh", "fresh", []])
        with fixed(), patch.dict(sys.modules, api.modules()), patch("time.sleep"), folder() as here:  # outside a chat, nothing is kept
            self.assertEqual([tool()(operation="summary")["read_from"] for _ in range(2)] + list(here.iterdir()), ["fresh", "fresh"])

    def test_the_next_questions_use_the_newest_reading(self):
        api = self.api()
        with self.chat(api) as (_, ask):
            ask(operation="report")
            api.failure = "gap"  # what the sources say changes after the report
            before, new = ask(10, view="daily"), ask(20, data="now", view="daily")
            self.assertNotEqual(new["rows"], before["rows"])
            self.assertEqual((new["read_from"], new["read_at"]), ("fresh", "2026-12-16 18:57 UTC (19:57 Madrid)"))
            self.assertEqual(ask(30, view="daily"), dict(new, read_from="saved"))
            ask(40, operation="report")
            self.assertEqual(ask(50)["read_at"], "2026-12-16 19:17 UTC (20:17 Madrid)")

    def test_a_question_leaves_no_names_of_people(self):
        api = self.api()
        with self.chat(api) as (here, ask):
            self.assertIn(MAIL, json.dumps(ask(identities="visible", view="people")))
            self.assertEqual(list(here.iterdir()), [])
            ask(view="people")
            file, = here.iterdir()
            self.assertEqual(file.name, "fabric-finops-last_7d-reading.json")
            text = file.read_text(encoding="utf-8")
            self.assertEqual([private for private in (NAME, PERSON, "example.invalid", "fictional-token", group(0)) if private in text], [])
            shown = ask(operation="report", identities="visible")
            self.assertIn(MAIL, json.dumps(ask(10, identities="visible", view="people")))
            self.assertEqual((shown["status"], ask(10, identities="visible")["read_from"], ask(10)["read_from"]), ("ok", "saved", "saved"))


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
                asked = sorted(url for url in urls(api) if "/admin/activityevents?startDateTime" in url)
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


class AccessTests(unittest.TestCase):
    """Cost Management can answer without a single row. That is a zero only when it is known that no capacity could have a cost."""
    FABRIC, AZURE = "Fabric administrator (the role that can approve it)", "Subscription owner (or its User Access Administrator)"

    def read(self, failure=None, constants=None, **state):
        with fixed():
            api = FabricAPI(failure)
            for name, value in state.items():
                self.assertTrue(hasattr(api, name))
                setattr(api, name, value)
            return run(api, constants=constants)

    def test_without_access_the_report_starts_with_who_has_to_approve_it(self):
        fabric, cost, two = "fabric-denied", {"CostManagement/query": 403}, (("demo", "F2", "Active"), ("prod", "F64", "Suspended"), ("trial", "FTL4", "Active"), ("old", "F8", "Deleted"))
        other = {"FEDERATED_APP_CLIENT_ID": uid(70), "TARGET_FABRIC_TENANT_ID": uid(71)}
        for failure, state, owners, reason, fix in (
                (fabric, dict(capacity=None, bill=[]), [self.FABRIC, self.AZURE], "There is no Fabric cost in the subscription that it can read.", "step A2 of the guide has the script and the two tenant settings. If the capacity is in another subscription"),
                (fabric, dict(capacity="Paused", log=(), bill=[], constants=other), [self.FABRIC], "There is no Fabric cost in the subscription that it can read.", "step B2 of the guide"),
                (fabric, dict(bill=[]), [self.FABRIC], "Azure has not given the cost of the 14 hours that the capacity was on: it can take up to 48 hours.", "step A2"),
                (fabric, dict(http={"CostManagement/query": 429}), [self.FABRIC], "Azure Cost Management limited the requests (HTTP 429).", "step A2"),
                (fabric, dict(http=cost), [self.FABRIC, self.AZURE], "Cost access was denied (HTTP 403).", "on the subscription of the capacity: run grant-fabric-finops-access.ps1"),
                ("all-denied", {}, [self.FABRIC, self.AZURE], "The agent cannot read Microsoft Fabric or any Azure subscription yet.", "step A2"),
                ("no-reader", {}, [self.AZURE], "The agent cannot read any Azure subscription.", "on the subscription of the capacity"),
                (None, dict(http=cost), [self.AZURE], "Cost access was denied (HTTP 403).", "on the subscription of the capacity"),
                (None, dict(capacity=None, bill=[]), [self.AZURE], "The capacity demo (F2) is not in the subscription that the agent can read.", "on the subscription of demo (F2)"),
                (None, dict(http={"Microsoft.Fabric/capacities": 403}, bill=[]), [self.AZURE], "The capacity demo (F2) is not in the subscription that the agent can read.", "on the subscription of demo (F2)"),
                (None, dict(capacity=None, bill=[], listed=two), [self.AZURE], "The capacities demo (F2) and prod (F64) are not in the subscription that the agent can read.", "on the subscription of demo (F2) and prod (F64)"),
                (None, dict(capacity=None, bill=[], constants={"SUBSCRIPTION_IDS": [SUB]}), [self.AZURE], "is not in the subscription of the configuration.", "Then add it to SUBSCRIPTION_IDS")):
            with self.subTest(failure=failure, **state):
                answer, page, data = self.read(failure, **state)
                self.assertEqual((answer["verdict"], answer["status"], answer["coverage"]["status"], answer["headline"]["cost"]), ("Access needed", "partial", "partial", None))
                self.assertRegex(page, r'<aside class="verdict v-review"[^>]*><div class="k">Verdict</div><span class="w">Access needed</span><p><b>' + owners[0].split(" (")[0])
                self.assertRegex(answer["summary"], r"^(The agent cannot read Microsoft Fabric|What Microsoft Fabric costs is not known yet\.)")
                self.assertIn(reason, answer["summary"])
                self.assertIn(fix, answer["coverage"]["how_to_fix"])
                self.assertEqual([a.get("owner") for a in answer["top_actions"] if a["kind"] == "approval"], owners)
                self.assertEqual({a["kind"] for a in data["actions"][:len(owners)]}, {"approval"})  # before any other action
                self.assertNotRegex(page, r"(?<![\d.,])0(\.00)? (EUR|USD)|(?<![\d.,])0\.00<small>|0\.0000|On track")  # nor in the CSV files, which are in the page
                first = page[page.index("What to do next</h2>"):page.index(">Approval</span>")]
                self.assertNotIn("No estimate", first)  # the approval is the first thing to read there
                self.assertNotIn("Agree the allocation rules", page)

    def test_an_empty_bill_is_a_zero_only_when_nothing_could_have_a_cost(self):
        paused, later = dict(capacity="Paused", log=()), (("15T08:00:00", "resume"), ("15T18:00:00", "suspend"))
        for name, state, verdict, cost, text in (
                ("paused all the time", paused, "On track", 0, "The capacity demo was not on in these 7 days."),
                ("paused, with what OneLake keeps", dict(paused, bill=[[20261212, "OneLake Storage Data Stored", 0.06, 2]]), "On track", 0.06, "<b>0%</b> of the cost is capacity that was on"),
                ("a trial, Premium Per User and one that was deleted", dict(capacity=None, listed=(("trial", "FTL4", "Active"), ("users", "PP3", "Active"), ("old", "F64", "Deleted"))), "On track", 0, "Fabric lists no capacity with a bill in Azure."),
                ("no capacity", dict(capacity=None, listed=()), "On track", 0, "There was no Fabric cost in the period."),
                ("the cost of yesterday", {}, "Partial view", None, "Azure has not given the cost of the 14 hours that the capacity was on"),
                ("the cost of yesterday, and paused since", dict(capacity="Paused", log=later), "Partial view", None, "Azure has not given the cost of the 10 hours that the capacity was on"),
                ("a Premium capacity", dict(capacity=None, listed=(("big", "P1", "Active"),)), "Partial view", None, "big (P1) has no bill in Azure as a Fabric capacity (F)"),
                ("Fabric failed", dict(capacity=None, http={FAB: 500, PBI: 500}), "Partial view", None, "and Fabric did not give the list of capacities"),
                ("Azure failed", dict(http={"Microsoft.Fabric/capacities": 500}), "Partial view", None, "and Azure did not give the list of capacities")):
            with self.subTest(name):
                answer, page, data = self.read(**dict({"bill": []}, **state))
                self.assertEqual((answer["verdict"], answer["headline"]["cost"], data["headline"]["total_cost"]), (verdict, cost, cost))
                self.assertIn(text, page)
                self.assertEqual(bool(re.search(r"The cost of the period is 0\.00 \w+, so there is nothing to allocate", page)), cost == 0)
                self.assertEqual([a for a in data["actions"] if a["kind"] == "approval"], [])
                self.assertEqual(answer["coverage"]["status"], "partial" if cost is None else "complete")
                self.assertEqual("how_to_fix" in answer["coverage"], name == "Fabric failed")

    def test_the_hours_on_are_not_known_without_a_capacity(self):
        """The Activity Log was read, so it is not what is missing."""
        answer, page, data = self.read(capacity=None, bill=[])
        self.assertEqual((data["sources"]["activity_log"]["status"], answer["headline"]["hours_on"], answer["saving_basis"]), ("ok", None, "No Fabric capacity was found in the subscriptions that were read."))
        self.assertNotIn("Activity Log was not read", page)
        self.assertNotIn("The capacity was not on", page)

    def test_a_capacity_that_starts_today_was_not_on_before(self):
        """The report asks to run it with the capacity on. Somebody starts it, and its last pause is older than what is read."""
        for log, capacity, hours in (([("16T09:00:00", "resume")], "Active", 0), ([("16T09:00:00", "resume"), ("16T10:00:00", "suspend")], "Paused", 0),
                                     ([("16T09:00:00", "suspend")], "Paused", 168), ([], "Active", 168), ([], "Paused", 0)):
            with self.subTest(log=log, capacity=capacity):
                answer, _, data = self.read(capacity=capacity, log=log, bill=[[20261212, "OneLake Storage Data Stored", 0.06, 2]])
                self.assertEqual((answer["headline"]["hours_on"], data["change"]["on_hours_before"]), (hours, hours and 120))

    def test_the_capacity_of_each_operation_is_the_one_of_the_activity_log(self):
        listed = (("demo", "F2", "Active"), ("trial", "FT1", "Active"))
        for ran, unpaid, not_allocated in (((CAPACITY.upper(), "demo"), 0, 0), ((uid(91).upper(), None), 1, 2.4), ((uid(97).upper(), "Reserved Capacity for Production"), 0, 2.4),
                                           *(((uid(97).upper(), shared), 1, 2.4) for shared in ("Shared On Premium - Reserved", "Reserved Capacity for Pro Workspaces", "Shared Capacity"))):
            with self.subTest(ran[1]):
                _, page, data = self.read(listed=listed, ran=ran)
                self.assertEqual((data["not_in_the_chargeback"]["operations_not_on_a_paid_capacity"], data["chargeback_not_assignable"].get("Power BI: no use was recorded", 0)), (unpaid, not_allocated))
                self.assertEqual("1 operation did not run on a paid capacity" in page, bool(unpaid))

    def test_the_total_says_which_paid_capacity_it_does_not_include(self):
        """Fabric lists the capacities of the whole tenant, and the bill has only the ones of the subscriptions that the agent can read."""
        both, idle = (("demo", "F2", "Active"), ("prod", "F64", "Paused")), dict(capacity="Paused", log=(), bill=[[20261212, "OneLake Storage Data Stored", 0.06, 2]])
        no_access, not_asked = "the agent cannot read its subscription", "its subscription is not in the configuration"
        for name, state, why, verdict in (("no access", {}, no_access, "Action required"), ("nothing else to say", idle, no_access, "Partial view"), ("out of the configuration", dict(constants={"SUBSCRIPTION_IDS": [SUB]}), not_asked, "Action required")):
            with self.subTest(name):
                answer, page, data = self.read(listed=both, **state)
                cost = data["headline"]["total_cost"]
                self.assertEqual((answer["verdict"], answer["status"], answer["coverage"]["status"], answer["cost_without"], data["cost_without"]), (verdict, "partial", "partial", "prod (F64)", "prod (F64)"))
                self.assertIn(f"Microsoft Fabric cost {cost:.2f} EUR in the last 7 closed days, without prod (F64): {why}.", answer["summary"])
                self.assertEqual(answer["coverage"]["gaps"], [f"Partial: Capacities in the subscriptions (The cost of prod (F64) is missing: {why})"])
                self.assertRegex(answer["coverage"]["how_to_fix"], r"on the subscription of prod \(F64\): run grant-fabric-finops-access\.ps1 with that subscription\." + (" Then add it to SUBSCRIPTION_IDS" if why == not_asked else "$"))
                self.assertEqual((answer["top_actions"][0]["title"], answer["top_actions"][0]["owner"]), ("Give the agent identity access to the subscription of prod (F64)", self.AZURE))
                self.assertEqual([(c["name"], c["cost"]) for c in data["capacities"]], [("demo", cost), ("prod", None)])
                for text in ('The cost of <b>prod (F64)</b> is missing.</p>', '<div class="l">Cost of the period</div><div class="s">Without prod (F64). ', "by type of use and by meter. It does not include prod (F64).", f"the {cost:.2f} EUR of the period, without prod (F64)"):
                    self.assertIn(text, page)
                self.assertNotIn("still needed?", page)  # it is paused and has no workspaces, but nobody knows whether it has a cost
        for name, state, note in (("its cost was read, and not the list", dict(capacity=None), None), ("Premium, which Azure does not bill", dict(listed=both[:1] + (("big", "P1", "Active"),)), "big (P1) has no bill in Azure as a Fabric capacity (F), so its cost is not in this report.")):
            with self.subTest(name):
                answer, _, data = self.read(**state)
                self.assertEqual((answer["coverage"]["status"], answer["coverage"].get("note"), data["cost_without"], data["capacities"][0]["cost"]), ("complete", note, None, 4.8))
                self.assertEqual([a for a in data["actions"] if a["kind"] == "approval"], [])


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
        self.assertEqual((answer["verdict"], [(a["title"], a["owner"]) for a in answer["top_actions"]]), ("Action required", [("Approve the agent identity in Microsoft Fabric", AccessTests.FABRIC)]))  # with the cost, the verdict is about the cost
        self.assertIn("step A2 of the guide has the script and the two tenant settings", answer["coverage"]["how_to_fix"])
        # nobody knows yet whether there are more capacities in other subscriptions
        self.assertIn("Microsoft Fabric cost 4.80 EUR in the last 30 closed days in the subscription that the agent can read. Other capacities are not known: a Fabric administrator has to approve the agent identity first.", answer["summary"])
        for text in ('<div class="l">Cost of the period</div><div class="s">Only in the subscription that the agent can read. ', "no work used. Other capacities are not known.</p>", "by type of use and by meter. Only in the subscription that the agent can read: other capacities are not known."):
            self.assertIn(text, page)
        with fixed():
            for state, reason in ((dict(failure="fabric-denied"), "a Fabric administrator has to approve"), (dict(http={f"{PBI}/admin/capacities": 500}), "Fabric did not give their list.")):
                api = FabricAPI(state.pop("failure", None))
                api.capacity, api.log, api.bill, api.http = "Paused", (), [[20261212, "OneLake Storage Data Stored", 0.06, 2]], state.get("http", {})
                quiet = run(api)[0]
                self.assertEqual((quiet["verdict"], quiet["headline"]["cost"], quiet["cost_without"]), ("Partial view", 0.06, "other capacities: they are not known, because Fabric has not given their list"))
                self.assertIn(f"Other capacities are not known: {reason}", quiet["summary"])
        for wrong in ("None recorded", "No operations were recorded", "No refreshes were", "deleted or not in the inventory", "with recorded operations", "No records."):
            self.assertNotIn(wrong, page)

    def test_everything_denied_never_shows_zero_as_evidence(self):
        _, page, data = run(FabricAPI("all-denied"))
        self.assertEqual(data["status"], "partial")
        for name in ("total_cost", "monthly_saving_identified", "on_hours", "uptime_pct", "utilization_pct_while_on"):
            self.assertIsNone(data["headline"][name], name)
        for name in UNREAD + ("capacities", "chargeback_by_workspace", "chargeback_not_assignable", "change", "capacity_changes"):
            self.assertIsNone(data[name], name)
        self.assertIn("The agent <b>cannot read Microsoft Fabric or any Azure subscription yet</b>.", page)

        def zeros(value, path=""):
            if isinstance(value, dict):
                return [x for k, v in value.items() for x in zeros(v, f"{path}.{k}")]
            if isinstance(value, list):
                return [x for v in value for x in zeros(v, path)]
            return [path] if value == 0 and not isinstance(value, bool) else []

        for failure, capacity in (("all-denied", "Active"), ("fabric-denied", None)):  # the second one can read a subscription, and there is no capacity in it
            api = FabricAPI(failure)
            api.capacity, api.bill = capacity, []
            with folder(), patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": ""}), patch.dict(sys.modules, api.modules()), patch("time.sleep"):
                for view in VIEWS:
                    with self.subTest(failure=failure, view=view):
                        answer = tool()(operation="summary", view=view)
                        self.assertEqual([x for x in zeros(answer) if x not in (".actions_total", ".rows.records")], [])
                        self.assertTrue(answer.get("rows") or "rows" not in answer or answer["not_read"])
                        self.assertTrue(any(gap.startswith("Denied: ") for gap in answer["coverage"]["gaps"]))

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
        self.assertIn("Continuation outside the allowed scope", data["sources"]["group_members"]["note"])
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
