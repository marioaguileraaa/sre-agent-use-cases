"""Offline synthetic REST/contract tests. They do not execute or certify Azure KQL."""

import json
import re
import unittest
from copy import deepcopy
from uuid import UUID

from durable import EvidenceGap
from run_correlation import collect_run_correlation, validate_run_correlation


COMP = (f"/subscriptions/{UUID(int=1)}"
        "/resourceGroups/fixture/providers/Microsoft.Insights/components/fixture")
WORK = str(UUID(int=10)).upper()
WARM = COMP.split("/providers/")[0] + "/providers/Microsoft.OperationalInsights/workspaces/fixture"
SOURCE_SHA, WEB_SHA = "Ab12" * 10, "cd34" * 16
W = {"start": "2026-03-23T00:00:00Z", "end": "2026-03-30T00:00:00Z"}
LAST = "2026-03-25T13:02:00Z"
EARLIER = "2026-03-24T11:00:00Z"
SECRET = "https://private.invalid/not-for-the-report"
AI = {"sources": [{"component_id": COMP, "role": "FixtureFunctions", "functions": {
    "job-a": {"operation": "FixtureSync", "job_value": "First"},
    "job-b": {"operation": "FixtureSync", "job_value": "Second"},
}}]}
CFG = {"component_id": COMP, "deployed_revision": SOURCE_SHA, "web_revision": WEB_SHA,
       "dependency_alias": "dep-a", "functions": {"job-a": {"symbol": "FixtureSync"},
                                                  "job-b": {"symbol": "FixtureSync", "job_value": "Second"}}}
COUNTS = ("Runs", "Starts", "Finals", "FinalSuccess", "FinalPartial", "FinalFailure", "FinalTimeout",
          "FinalInterrupted", "FinalCancelled", "FinalUnknown", "ResponseRuns", "Http503Runs", "DeadlineRuns",
          "NoStatusDeadlineRuns")
TIMES = ("LastFinalUtc", "LastResponseUtc", "LastHttp503Utc", "LastDeadlineUtc")
SCHEMA = {"Alias": "string", **dict.fromkeys(COUNTS, "long"), **dict.fromkeys(TIMES, "datetime")}
NEEDED = ["AppTraces", "AppRequests", "AppDependencies"]


def row(alias="job-a", **values):
    return {**dict.fromkeys(COUNTS, 0), **dict.fromkeys(TIMES),
            "Alias": alias, "Runs": 1, "Starts": 1, **values}


def rest(*rows):
    # REST cell order is defined by the table metadata, not our query order.
    cols = list(reversed(SCHEMA))
    return {
        "permissions": {"resources": [{"resourceId": COMP, "dataSources": [WARM]}],
                        "dataSources": [{"resourceId": WARM, "allowTables": list(NEEDED),
                                         "denyTables": ["AppExceptions"]}]},
        "tables": [{"name": "PrimaryResult",
                    "columns": [{"name": k, "type": SCHEMA[k]} for k in cols],
                    "rows": [[r[k] for k in cols] for r in rows]}],
    }


class Fixture:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def query_insights(self, binding, query, window):
        self.calls.append((binding, query, window))
        if len(self.calls) != 1:
            raise AssertionError("unexpected fallback or per-alias query")
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def read(body, *, window=W, cfg=CFG, insights=AI):
    return collect_run_correlation(cfg, insights, window, Fixture(body))


class RunCorrelationTest(unittest.TestCase):
    def test_absence_does_not_inspect_any_other_input(self):
        class NoAccess:
            def __getattribute__(self, key):
                raise AssertionError("unconfigured lane touched another argument")
        denied = NoAccess()
        self.assertIsNone(validate_run_correlation(None, denied))
        self.assertEqual(collect_run_correlation(None, denied, denied, denied),
                         {"status": "not_configured", "functions": {}})

    def test_only_exact_explicit_primary_bindings_and_full_git_pins(self):
        self.assertEqual(validate_run_correlation(CFG, AI), CFG)
        invalid = [
            ({}, AI), (CFG, None), ({**CFG, "url": SECRET}, AI),
            ({**CFG, "credential": SECRET}, AI), ({**CFG, "query": "take 1"}, AI),
            ({**CFG, "workspace_id": WORK}, AI), ({**CFG, "role": "Override"}, AI),
            ({**CFG, "component_id": COMP + "/extra"}, AI), ({**CFG, "component_id": SECRET}, AI),
            ({**CFG, "deployed_revision": "a" * 7}, AI), ({**CFG, "web_revision": "g" * 40}, AI),
            ({**CFG, "web_revision": "0" * 64}, AI), ({**CFG, "dependency_alias": SECRET}, AI),
            ({**CFG, "functions": {}}, AI),
            ({**CFG, "functions": {"unapproved": {"symbol": "FixtureSync"}}}, AI),
            ({**CFG, "functions": {"job-a": {"symbol": "fixturesync"}}}, AI),
            ({**CFG, "functions": {"job-a": {"symbol": "FixtureSync", "job_value": "Second"}}}, AI),
            ({**CFG, "functions": {"job-a": {"symbol": "FixtureSync", "filter": SECRET}}}, AI),
            (CFG, {"sources": [{**AI["sources"][0], "role": "x' | take 1"}]}),
            (CFG, {"sources": AI["sources"] + [{"component_id": COMP.upper(), "role": "DifferentRole",
                                                "functions": {"third": {"operation": "FixtureThird"}}}]}),
            (CFG, {"web_sources": [{"component_id": COMP, "role": "Website", "site_alias": "web-01"}]}),
        ]
        for i, (cfg, ai) in enumerate(invalid):
            with self.subTest(case=i):
                source = Fixture(None)
                with self.assertRaises(ValueError) as err:
                    collect_run_correlation(cfg, ai, W, source)
                self.assertNotIn(SECRET, str(err.exception))
                self.assertEqual(source.calls, [])

    def test_only_aggregate_observed_facts_survive(self):
        report = read(rest(row(Runs=3, Starts=2, Finals=2, FinalSuccess=1, FinalTimeout=1,
                               ResponseRuns=2, Http503Runs=1, DeadlineRuns=2, NoStatusDeadlineRuns=1, LastResponseUtc=LAST,
                               LastHttp503Utc=EARLIER, LastDeadlineUtc=LAST, LastFinalUtc=LAST)))
        self.assertEqual(report["status"], "ok")
        a = report["functions"]["job-a"]
        self.assertEqual((a["status"], a["confirmed_runs"], a["confirmed_trace_markers"]), ("ok", 3, 4))
        self.assertEqual(a["final_outcomes"], {"success": 1, "partial": 0, "failure": 0, "timeout": 1,
                                               "interrupted": 0, "cancelled": 0, "unknown": 0})
        self.assertEqual(a["last_final_utc"], LAST)
        self.assertEqual(a["web_app"], {"dependency_alias": "dep-a", "response_runs": 2, "http_503_runs": 1,
                                        "last_response_utc": LAST, "last_http_503_utc": EARLIER})
        self.assertEqual(a["client_deadline"], {"runs": 2, "without_recorded_http_status_runs": 1, "last_utc": LAST})
        self.assertEqual(report["functions"]["job-b"]["status"], "empty")
        for private in (COMP, WARM, WORK, "FixtureFunctions", "FixtureSync", SOURCE_SHA, WEB_SHA, "First", "Second"):
            self.assertNotIn(private, json.dumps(report))

    def test_no_signal_is_not_zero_and_deadline_never_confirms_peer_or_final(self):
        empty = read(rest())
        self.assertEqual(empty["status"], "empty")
        for item in empty["functions"].values():
            self.assertIsNone(item["confirmed_runs"])
            self.assertTrue(all(v is None for k, v in item.items() if k != "status"))
        with_deadline = read(rest(row(DeadlineRuns=1, NoStatusDeadlineRuns=1, LastDeadlineUtc=LAST)))["functions"]["job-a"]
        self.assertEqual(with_deadline["confirmed_runs"], 1)
        self.assertEqual(with_deadline["client_deadline"], {"runs": 1, "without_recorded_http_status_runs": 1, "last_utc": LAST})
        self.assertIsNone(with_deadline["web_app"])
        self.assertIsNone(with_deadline["final_outcomes"])
        self.assertNotIn(CFG["dependency_alias"], json.dumps(with_deadline))
        observed = read(rest(row(Starts=0, Finals=1, FinalUnknown=1, LastFinalUtc=LAST,
                                 ResponseRuns=1, LastResponseUtc=LAST)))["functions"]["job-a"]
        self.assertEqual(observed["final_outcomes"]["unknown"], 1)
        self.assertEqual(observed["web_app"]["http_503_runs"], 0)
        self.assertIsNone(observed["web_app"]["last_http_503_utc"])

    def test_scoped_query_conflict_vetoes_precede_selection_and_export(self):
        source = Fixture(rest())
        ai = deepcopy(AI)
        ai["sources"][0].update(context="workspace", workspace_id=WORK)
        collect_run_correlation(CFG, ai, W, source)
        (binding, q, window), = source.calls
        self.assertEqual((binding, window), ({"component_id": COMP, "workspace_id": WORK.lower()}, W))
        for table in ("AppRequests", "AppTraces", "AppDependencies"):
            self.assertRegex(q, table + r"\s+\| where TimeGenerated >= windowStart and TimeGenerated < windowEnd"
                             r"\s+\| where _ResourceId =~ componentId and AppRoleName == emitterRole")
        self.assertNotIn("cloud_RoleName", q)
        self.assertNotIn("case(success =~", q)
        self.assertIn("NativeInv, NeedNative=NativePresent", q)
        for literal in (W["start"], W["end"], COMP, "FixtureFunctions", SOURCE_SHA, WEB_SHA):
            self.assertIn(literal, q)
        self.assertIn("Properties['Category']) == 'Host.Results'", q)
        self.assertIn("idProp(Properties, 'InvocationId')", q)
        self.assertIn("Symbol == 'FixtureSync' and JobTag == 'First', 'job-a'", q)
        self.assertIn("Symbol == 'FixtureSync' and JobTag == 'Second', 'job-b'", q)
        self.assertIn("Message startswith_cs 'RUN_CORRELATION '", q)
        marker_keys = json.loads(re.search(r"let markerKeys = dynamic\((\[.*?\])\);", q)[1])
        self.assertEqual(set(marker_keys), {"sre." + k for k in (
            "invocation_id", "run_id", "alias", "function", "source_revision", "stage", "outcome")})
        self.assertIn("Alias=prop(B,'sre.alias')", q)
        self.assertIn("Alias=prop(Properties,'sre.alias')", q)
        self.assertIn("set_difference(Keys, markerKeys)", q)
        self.assertIn("countof(Raw, ':') == array_length(Keys)", q)
        self.assertIn("isnotempty(NativeInv) and ClaimedInv == NativeInv", q)
        self.assertIn("pack_array(ClaimedInv, NativeInv)", q)
        self.assertIn("not(coalesce(Good and Agrees,false))", q)
        for fields, src in ((("Inv", "Op"), "Hosts"), (("Run", "Inv", "Op"), "Tuples")):
            for key in fields:
                self.assertIn(f"join kind=leftanti ({src} | summarize Variants=count() by {key}"
                              f" | where Variants > 1 | project {key}) on {key}", q)
        self.assertIn("by Run, Inv, Op, Alias, Symbol, Rev", q)
        self.assertIn("make_set_if(Outcome, Stage == 'FINAL', 2)", q)
        self.assertIn("array_length(Outcomes) <= 1", q)
        self.assertIn("join kind=leftanti SpanConflicts on Op", q)
        self.assertIn("Bad == 0", q)
        self.assertLess(q.index("by Run, Inv, Op, Alias, Symbol, Rev"), q.index("Rev == sourceRevision"))
        self.assertIn("join kind=inner Owners on Inv, Op, Alias, Symbol", q)
        self.assertNotIn("dcount(", q)
        self.assertNotIn("sum(ItemCount)", q)
        self.assertEqual(set(q.rsplit("| project ", 1)[1].split(", ")), set(SCHEMA))
        for not_used in ("Target", "Data", "Url", "ParentId", "AppExceptions", "workspace(", "search *"):
            self.assertNotRegex(q, r"\b" + re.escape(not_used) + r"(?:\b|$)")

    def test_guid_and_http_guards_in_generated_query(self):
        source = Fixture(rest())
        collect_run_correlation(CFG, AI, W, source)
        (binding, q, _), = source.calls
        self.assertEqual(binding, {"component_id": COMP})
        for table in ("requests", "traces", "dependencies"):
            self.assertRegex(q, f"= {table}" + r"\s+\| where timestamp >= windowStart and timestamp < windowEnd"
                             r"\s+\| where cloud_RoleName == emitterRole")
        for absent in ("_ResourceId", "AppRoleName", "AppRequests", "AppTraces", "AppDependencies"):
            self.assertNotIn(absent, q)
        for projected in ("TimeGenerated=timestamp", "OperationId=operation_Id", "OperationName=operation_Name",
                          "Properties=customDimensions", "Message=message", "DependencyType=['type']", "ResultCode=resultCode",
                          "Success=case(success =~ 'true', true, success =~ 'false', false, bool(null))",
                          "Id=column_ifexists('id', '')", "NativeInv, NeedNative=true"):
            self.assertIn(projected, q)
        pattern = re.search("let guidPattern = @'([^']+)';", q)[1]
        for value in (WORK, WORK.lower(), WORK.replace("-", "")):
            self.assertRegex(value, pattern)
        for value in (WORK + "x", "-" + WORK, WORK.replace("-", "--", 1), WORK[:-1] + "z", "not-a-guid"):
            self.assertNotRegex(value, pattern)
        self.assertIn("v matches regex guidPattern and v !in", q)
        self.assertIn("strcat('opaque:', v)", q)
        self.assertIn("set_difference(depKeys, Keys)", q)
        self.assertIn("Response=Targeted and DependencyType =~ 'HTTP' and Tls == 'true' and PeerRev == webRevision", q)
        self.assertIn("(State == 'ok' and ResultCode == '200') or (State == 'failed' and ResultCode != '200')", q)
        self.assertIn("(not(HasHttpAttr) or AttrCode == ResultCode)", q)
        self.assertIn("Http503=Response and Success == false and ResultCode == '503'", q)
        self.assertIn("State == 'timeout' and Tls == 'true' and not(HasPeer)", q)
        self.assertIn("NoStatusDeadline=Deadline and (isempty(ResultCode) or ResultCode == '0') and not(HasHttpAttr)", q)
        required = json.loads(re.search(r"let depKeys = dynamic\((\[.*?\])\);", q)[1])
        self.assertNotIn("sre.web_revision", required)
        self.assertNotIn("State == 'unconfirmed'", q)  # validity only, never a response or deadline

    def test_incomplete_rbac_or_partial_result_invalidates_every_alias(self):
        incomplete = []
        missing = rest(row())
        del missing["permissions"]
        incomplete.append(missing)
        for key, value in (("allowTables", ["AppRequests", "AppDependencies", "AppExceptions"]),
                           ("denyTables", ["AppTraces"]), ("denyTables", ["tRaCeS"]), ("denyTables", ["Tables.Unknown"])):
            bad = rest(row())
            bad["permissions"]["dataSources"][0][key] = value
            incomplete.append(bad)
        bad = rest(row())
        bad["permissions"]["dataSources"].clear()
        incomplete.append(bad)
        bad = rest(row())
        bad["tables"].append({"name": "QueryStatus", "rows": [[SECRET]]})
        incomplete.append(bad)
        for body in [*incomplete, {**rest(row()), "error": {"code": "PartialError", "message": SECRET}},
                     {**rest(row()), "statistics": {"query": {"warnings": [SECRET]}}}]:
            with self.subTest(case=incomplete.index(body) if body in incomplete else "envelope"):
                result = read(body)
                self.assertEqual(result["status"], "partial_result")
                for item in result["functions"].values():
                    self.assertIsNone(item["confirmed_runs"])
                    self.assertIsNone(item["web_app"])
                self.assertNotIn(SECRET, json.dumps(result))
        classic_allow = rest(row())
        classic_allow["permissions"]["dataSources"][0]["allowTables"] = ["requests", "dependencies", "traces"]
        self.assertEqual(read(classic_allow)["status"], "ok")

    def test_denial_transport_failure_and_no_fallback(self):
        for err, expected in ((EvidenceGap(SECRET, 403), "denied"), (EvidenceGap(SECRET, 206), "partial_result"),
                              (EvidenceGap(SECRET, 504), "source_timeout"), (EvidenceGap(SECRET), "unavailable"),
                              (EvidenceGap("budget"), "budget")):
            for workspace in (False, True):
                ai = deepcopy(AI)
                if workspace:
                    ai["sources"][0].update(context="workspace", workspace_id=WORK)
                source = Fixture(err)
                result = collect_run_correlation(CFG, ai, W, source)
                self.assertEqual(len(source.calls), 1)
                self.assertEqual(result["status"], expected)
                self.assertNotIn(SECRET, json.dumps(result))

    def test_closed_schema_invalid_order_values_or_dates_discard_the_batch(self):
        bad_rows = [
            row(SECRET), row([], Runs=1), row(Runs=None), row(Runs=0), row(Runs=True), row(Runs=2**53),
            row(Starts=-1), row(Runs=3), row(Starts=2), row(Finals=2, FinalUnknown=2),
            row(Finals=1, LastFinalUtc=LAST), row(FinalFailure=1), row(DeadlineRuns=2), row(NoStatusDeadlineRuns=1),
            row(ResponseRuns=2, LastResponseUtc=LAST), row(Http503Runs=1, LastHttp503Utc=LAST),
            row(ResponseRuns=1), row(LastDeadlineUtc=LAST), row(LastHttp503Utc=SECRET),
            row(ResponseRuns=1, Http503Runs=1, LastResponseUtc=EARLIER, LastHttp503Utc=LAST),
            row(DeadlineRuns=1, LastDeadlineUtc="2026-03-25T12:00:12Z"),
            row(DeadlineRuns=1, LastDeadlineUtc="2026-03-25T12:00:00.0000001Z"),
            row(DeadlineRuns=1, LastDeadlineUtc="2026-02-31T12:00:00Z"),
            row(DeadlineRuns=1, LastDeadlineUtc=W["end"]),
        ]
        bodies = [rest(row("job-b"), r) for r in bad_rows] + [rest(row(), row()), {**rest(row()), "payload": SECRET}]
        for mutate in (lambda t: t["columns"].append({"name": "Message", "type": "string"}),
                       lambda t: t["columns"][0].update(type="string"),
                       lambda t: t["columns"].__setitem__(1, t["columns"][0]),
                       lambda t: t["rows"][0].append(SECRET)):
            body = rest(row())
            mutate(body["tables"][0])
            bodies.append(body)
        for i, body in enumerate(bodies):
            with self.subTest(case=i):
                result = read(body)
                self.assertEqual(result["status"], "invalid")
                self.assertTrue(all(item["confirmed_runs"] is None for item in result["functions"].values()))
                self.assertNotIn(SECRET, json.dumps(result))
        self.assertEqual(read(rest(row(), row(), row()))["status"], "too_large")

    def test_half_open_tick_window_and_intersecting_minute_labels(self):
        tiny = {"start": "2026-03-25T13:02:59.9999999Z", "end": "2026-03-25T13:03:00Z"}
        self.assertEqual(read(rest(row(DeadlineRuns=1, LastDeadlineUtc=LAST)), window=tiny)["status"], "ok")
        for outside in ("2026-03-25T13:01:00Z", tiny["end"]):
            self.assertEqual(read(rest(row(DeadlineRuns=1, LastDeadlineUtc=outside)), window=tiny)["status"], "invalid")
        for window in ({"start": W["end"], "end": W["end"]}, {**W, "start": "2026-03-22T23:59:59.9999999Z"},
                       {**W, "start": W["start"].replace("Z", "+00:00")}, {**W, "end": SECRET}):
            source = Fixture(None)
            with self.assertRaises(ValueError):
                collect_run_correlation(CFG, AI, window, source)
            self.assertEqual(source.calls, [])


if __name__ == "__main__":
    unittest.main()
