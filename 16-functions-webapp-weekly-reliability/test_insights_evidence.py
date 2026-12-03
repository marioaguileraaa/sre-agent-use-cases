import json
import unittest
from copy import deepcopy
from datetime import timedelta
from uuid import UUID

from durable import EvidenceGap
from insights_evidence import (
    _ai_permission_state,
    _ai_primary,
    collect_insights,
    demo_insights,
    validate_insights,
)

W = {"start": "2026-03-23T00:00:00Z", "end": "2026-03-30T00:00:00Z"}
WORKSPACE = str(UUID(int=10)).upper()
COMPONENT = (
    f"/subscriptions/{UUID(int=1)}"
    "/resourceGroups/fixture/providers/Microsoft.Insights/components/fixture"
)
PRIVATE = "https://not-for-the-report.invalid/private"
BACKING = (
    COMPONENT.split("/providers/")[0]
    + "/providers/Microsoft.OperationalInsights/workspaces/backing-fixture"
)
LAST = "2026-03-26T14:37:00Z"
COUNTS = [
    "Rows",
    "KnownItems",
    "SampledRows",
    "UnknownWeightRows",
    "FailedRows",
    "KnownFailedItems",
    "FailedUnknownWeightRows",
    "UnknownSuccessRows",
    "DurationRows",
    "CorrelatableRows",
    "TimeoutRows",
    "HttpRows",
    "SqlRows",
    "FailedHttpRows",
    "FailedSqlRows",
    "FailedNoCodeRows",
    "Http503Rows",
    "HttpFailedNoCodeRows",
]
COLUMNS = {
    "Alias": "string",
    "Signal": "string",
    **dict.fromkeys(COUNTS, "long"),
    "P95Ms": "real",
    "LastFailureUtc": "datetime",
    "LastHttp503Utc": "datetime",
    "LastExceptionUtc": "datetime",
    "DayRows": "string",
    "DayFailed": "string",
    "DayUnknown": "string",
}


def group(bindings=None, **changes):
    return {
        "component_id": COMPONENT,
        "role": "FixtureFunctions",
        "functions": {"timer-a": {"operation": "FixtureTimer"}}
        if bindings is None
        else bindings,
        **changes,
    }


def row(alias="timer-a", signal="requests", **fields):
    result = {
        **dict.fromkeys(COUNTS, 0),
        "Alias": alias,
        "Signal": signal,
        "Rows": 1,
        "KnownItems": 1,
        "P95Ms": None,
        "LastFailureUtc": LAST if fields.get("FailedRows") else None,
        "LastHttp503Utc": LAST if fields.get("Http503Rows") else None,
        "LastExceptionUtc": LAST if signal == "exceptions" else None,
        **fields,
    }
    idx = 3 if result["LastFailureUtc"] == LAST else 0
    for column, count in (
        ("DayRows", "Rows"),
        ("DayFailed", "FailedRows"),
        ("DayUnknown", "UnknownSuccessRows"),
    ):
        days = [0] * 7
        if signal == "requests":
            days[idx] = result[count]
        result.setdefault(column, json.dumps(days))
    return result


def rest(*rows):
    # REST returns cells in column order. Deliberately do not use the collector's order.
    columns = list(reversed(COLUMNS))
    return {
        "tables": [
            {
                "name": "PrimaryResult",
                "columns": [{"name": k, "type": COLUMNS[k]} for k in columns],
                "rows": [[r[k] for k in columns] for r in rows],
            }
        ]
    }


def web_source(**changes):
    return {
        "component_id": COMPONENT,
        "role": "FixtureWeb",
        "site_alias": "web-01",
        **changes,
    }


def web_rest(*overrides):
    schema = {
        "Alias": "string",
        "Rows": "long",
        "KnownItems": "long",
        "SampledRows": "long",
        "UnknownWeightRows": "long",
        "Http5xxRows": "long",
        "UnknownCodeRows": "long",
        "DurationRows": "long",
        "P95Ms": "real",
        "LastHttp5xxUtc": "datetime",
        "DayRows": "string",
        "DayFailed": "string",
        "DayUnknown": "string",
    }
    row = {
        "Alias": "web-01",
        "Rows": 3,
        "KnownItems": 5,
        "SampledRows": 1,
        "UnknownWeightRows": 0,
        "Http5xxRows": 1,
        "UnknownCodeRows": 1,
        "DurationRows": 2,
        "P95Ms": 5.0,
        "LastHttp5xxUtc": LAST,
        "DayRows": "[1,0,0,2,0,0,0]",
        "DayFailed": "[0,0,0,1,0,0,0]",
        "DayUnknown": "[1,0,0,0,0,0,0]",
    }
    return {
        "tables": [
            {
                "name": "PrimaryResult",
                "columns": [{"name": k, "type": t} for k, t in schema.items()],
                "rows": [
                    [{**row, **override}[k] for k in schema] for override in overrides
                ],
            }
        ]
    }


class Fake:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def query_insights(self, binding, query, window):
        self.calls.append((binding, query, window))
        response = next(self.responses)
        if isinstance(response, EvidenceGap):
            raise response
        return response


def read(response, window=W):
    return collect_insights({"sources": [group()]}, window, Fake(response))


def classic_permissions():
    return {
        "resources": [{"resourceId": COMPONENT}],
        "dataSources": [{"resourceId": COMPONENT}],
        "workspaces": [{"resourceId": BACKING, "allowTables": []}],
    }


class InsightsTest(unittest.TestCase):
    def test_absence_does_not_inspect_source_inventory_or_window(self):
        class NoAccess:
            def __getattribute__(self, name):
                raise AssertionError(
                    "an unconfigured collector must not access the source"
                )

        obj = NoAccess()
        self.assertIsNone(validate_insights(None, obj))
        self.assertEqual(
            collect_insights(None, obj, obj),
            {"status": "not_configured", "functions": {}},
        )
        with self.assertRaises(ValueError):
            collect_insights({}, W, obj)

    def test_only_confirmed_inventory_sources_and_disjoint_bindings(self):
        def shared(a, b):
            return group(
                {
                    "timer-a": {"operation": "SharedHandler", **a},
                    "timer-b": {"operation": "SharedHandler", **b},
                }
            )

        good = {"sources": [shared({"job_value": "jobA"}, {"job_value": "jobB"})]}
        self.assertEqual(validate_insights(good, ("timer-a", "timer-b")), good)
        invalid = [
            {"sources": []},
            {**good, "query": "anything"},
            {"sources": [group(url=PRIVATE)]},
            {"sources": [group(credentials=PRIVATE)]},
            {"sources": [group(workspace_id=PRIVATE)]},
            {"sources": [group(workspace_id=WORKSPACE)]},
            {"sources": [group(context="workspace")]},
            {"sources": [group(context="workspace", workspace_id=PRIVATE)]},
            {"sources": [group(context="resource", workspace_id=WORKSPACE)]},
            {"sources": [group(context="auto")]},
            {"sources": [group(component_id=COMPONENT + "/child")]},
            {
                "sources": [
                    group(
                        component_id=COMPONENT.replace(
                            "resourceGroups/fixture", "resourceGroups/.."
                        )
                    )
                ]
            },
            {"sources": [group(role="role' or true")]},
            {"sources": [group({"timer-a": {"operation": "GET /private"}})]},
            {"sources": [group({"timer-a": {"operation": "Op", "job_value": None}})]},
            {"sources": [group({"timer-a": {"operation": "Op", "filter": PRIVATE}})]},
            {
                "sources": [
                    group({"timer-a": {"operation": "Op", "job_value": "x' | take 1"}})
                ]
            },
            {"sources": [group({"unapproved": {"operation": "Op"}})]},
            {"sources": [shared({}, {})]},
            {"sources": [shared({}, {"job_value": "A"})]},
            {"sources": [shared({"job_value": "A"}, {})]},
            {"sources": [shared({"job_value": "A"}, {"job_value": "A"})]},
            {"sources": [group(), group(role="OtherEmitter")]},
            {
                "sources": [
                    group(),
                    group(
                        {"timer-b": {"operation": "Other"}},
                        component_id=COMPONENT.upper(),
                    ),
                ]
            },
            {
                "sources": [
                    group(),
                    group(
                        {"timer-b": {"operation": "Other"}},
                        context="workspace",
                        workspace_id=WORKSPACE[:-1] + "b",
                    ),
                ]
            },
        ]
        for cfg in invalid:
            with (
                self.subTest(case=invalid.index(cfg)),
                self.assertRaises(ValueError) as err,
            ):
                validate_insights(cfg, {"timer-a", "timer-b"})
            self.assertNotIn(PRIVATE, str(err.exception))

    def test_one_bounded_read_per_exact_scope_and_single_owner_not_per_request_join(
        self,
    ):
        first = group(
            {
                "timer-a": {"operation": "SharedHandler", "job_value": "jobA"},
                "timer-b": {"operation": "SharedHandler", "job_value": "jobB"},
            }
        )
        second = group({"timer-c": {"operation": "MiscTimer"}}, role="DifferentEmitter")
        cfg = {"sources": [first, second]}
        validate_insights(cfg, {"timer-a", "timer-b", "timer-c"})
        source = Fake(rest(row()), EvidenceGap(PRIVATE, 403))
        report = collect_insights(cfg, W, source)
        self.assertEqual(report["status"], "partial_result")
        self.assertEqual(
            [
                report["functions"][k]["status"]
                for k in ("timer-a", "timer-b", "timer-c")
            ],
            ["ok", "empty", "denied"],
        )
        self.assertEqual(len(source.calls), 2)
        for binding, query, window in source.calls:
            self.assertEqual((binding, window), ({"component_id": COMPONENT}, W))
            self.assertIn(f"datetime({W['start']})", query)
            self.assertIn(f"datetime({W['end']})", query)
            for table in ("requests", "exceptions", "dependencies"):
                self.assertRegex(
                    query,
                    rf"{table}\s+\| where timestamp >= windowStart and timestamp < windowEnd"
                    r"\s+\| where cloud_RoleName == emitterRole",
                )
            self.assertIn('tostring(Properties["Category"]) == "Host.Results"', query)
            self.assertIn(
                "Unbound = countif(isempty(Alias)), Candidates = make_set(Alias, 2) by OperationId",
                query,
            )
            self.assertIn("Unbound == 0 and array_length(Candidates) == 1", query)
            self.assertNotIn("where isnotempty(Alias)", query.split("let Owners")[0])
            self.assertEqual(query.count("join kind=inner Owners on OperationId"), 2)
            self.assertIn("join kind=leftouter Owners on OperationId", query)
            self.assertIn("percentile(RetainedMs, 95)", query)
            self.assertIn("Rows = count()", query)
            self.assertIn(
                'ExplicitHttp503 = DependencyType =~ "HTTP" and Success == false and ResultCode == "503"',
                query,
            )
            self.assertEqual(query.count("ExplicitHttp503 = false"), 2)
            self.assertIn(
                "LastFailureUtc = maxif(ObservedMinute, Success == false)", query
            )
            self.assertIn(
                "LastHttp503Utc = maxif(ObservedMinute, ExplicitHttp503)", query
            )
            self.assertIn(
                'LastExceptionUtc = maxif(ObservedMinute, Signal == "exceptions")',
                query,
            )
            self.assertEqual(query.count("ObservedMinute = bin(TimeGenerated, 1m)"), 3)
            for raw in (
                "innerunique",
                "dcount(",
                "percentilew(",
                "AppTraces",
                "AppMetrics",
                "union *",
                "OuterMessage",
                "Target",
                "Stack",
                "InvocationId",
                "workspace(",
                "app(",
                "resource(",
            ):
                self.assertNotIn(raw, query)
            self.assertNotIn("OperationId", query.rsplit("| project ", 1)[1])
            self.assertNotIn("ResultCode", query.rsplit("| project ", 1)[1])
        first_query = source.calls[0][1]
        self.assertIn(
            "IsHost and OperationName == 'SharedHandler' and JobTag == 'jobA', 'timer-a'",
            first_query,
        )
        self.assertIn(
            "IsHost and OperationName == 'SharedHandler' and JobTag == 'jobB', 'timer-b'",
            first_query,
        )
        self.assertNotIn("timer-c", first_query)
        for raw in (
            PRIVATE,
            COMPONENT,
            WORKSPACE,
            "FixtureFunctions",
            "SharedHandler",
            "jobA",
        ):
            self.assertNotIn(raw, json.dumps(report))

    def test_workspace_is_an_explicit_separate_route_never_a_retry(self):
        workspace_mode = {
            "sources": [group(context="workspace", workspace_id=WORKSPACE)]
        }
        resource_mode = {"sources": [group(context="resource")]}
        for cfg, expected in (
            (
                workspace_mode,
                {"component_id": COMPONENT, "workspace_id": WORKSPACE.lower()},
            ),
            (resource_mode, {"component_id": COMPONENT}),
        ):
            validate_insights(cfg, ["timer-a"])
            source = Fake(EvidenceGap("denied", 403))
            self.assertEqual(collect_insights(cfg, W, source)["status"], "denied")
            self.assertEqual([binding for binding, _, _ in source.calls], [expected])

    def test_web_only_and_mixed_lanes_do_not_require_storage_or_conflate_roles(self):
        cfg = {"sources": [], "web_sources": [web_source()]}
        validate_insights(cfg, None)
        fake = Fake(web_rest({}))
        result = collect_insights(cfg, W, fake)
        self.assertEqual(
            (result["status"], result["scope"], result["functions"]),
            ("ok", "web_window", {}),
        )
        item = result["web_apps"]["web-01"]
        self.assertEqual((item["scope"], item["http"]), ("web_window", 200))
        self.assertEqual(
            item["requests"],
            {
                "rows": 3,
                "items": 5,
                "sampled_rows": 1,
                "unknown_weight_rows": 0,
                "http_5xx_rows": 1,
                "unknown_status_rows": 1,
                "duration_rows": 2,
                "p95_ms": 5.0,
                "days": [1, None, None, 2, None, None, None],
                "http_5xx_days": [None, None, None, 1, None, None, None],
                "last_http_5xx_utc": LAST,
            },
        )
        ((binding, query, window),) = fake.calls
        self.assertEqual((binding, window), ({"component_id": COMPONENT}, W))
        self.assertIn("where cloud_RoleName == emitterRole", query)
        self.assertIn(r'where Url matches regex @"(?i)^https?://[^/?#\s]+"', query)
        self.assertIn('Properties["http.request.method"]', query)
        self.assertIn("Http5xxRows = countif(Is5xx)", query)
        for forbidden in (
            "Host.Results",
            "OperationId",
            "AppDependencies",
            "AppExceptions",
            "AppTraces",
            "Success",
        ):
            self.assertNotIn(forbidden, query)
        self.assertNotIn("Url", query.rsplit("| project ", 1)[1])
        self.assertNotIn("ResultCode", query.rsplit("| project ", 1)[1])
        mixed = {"sources": [group()], "web_sources": [web_source()]}
        validate_insights(mixed, ["timer-a"])
        source = Fake(rest(row()), EvidenceGap("denied", 403))
        out = collect_insights(mixed, W, source)
        self.assertEqual(out["status"], "partial_result")
        self.assertEqual(out["functions"]["timer-a"]["requests"]["rows"], 1)
        self.assertNotIn("web-01", out["functions"])
        self.assertEqual(
            (
                out["web_apps"]["web-01"]["status"],
                out["web_apps"]["web-01"]["requests"],
            ),
            ("denied", None),
        )
        self.assertEqual(len(source.calls), 2)

    def test_resource_and_workspace_have_fixed_distinct_dialects_for_both_lanes(self):
        for context in ("resource", "workspace"):
            opts = {"context": context}
            if context == "workspace":
                opts["workspace_id"] = WORKSPACE
            cfg = {"sources": [group(**opts)], "web_sources": [web_source(**opts)]}
            source = Fake(rest(row()), web_rest({}))
            self.assertEqual(collect_insights(cfg, W, source)["status"], "ok")
            function, web = (query for _, query, _ in source.calls)
            for query, n in ((function, 3), (web, 1)):
                self.assertEqual(
                    query.count("column_ifexists("),
                    3 if n == 3 and context == "resource" else 1,
                )
                self.assertNotIn("isfuzzy", query)
                if context == "resource":
                    self.assertEqual(
                        query.count("where cloud_RoleName == emitterRole"), n
                    )
                    self.assertEqual(
                        query.count(
                            "where timestamp >= windowStart and timestamp < windowEnd"
                        ),
                        n,
                    )
                    self.assertEqual(
                        query.count("TimeGenerated = timestamp, ItemCount = itemCount"),
                        n,
                    )
                    self.assertIn("Properties = customDimensions", query)
                    self.assertIn("ResultCode = resultCode", query)
                    self.assertIn(
                        'DurationText = tostring(column_ifexists("duration", ""))',
                        query,
                    )
                    self.assertIn(
                        "DurationMs = coalesce(todouble(DurationText), totimespan(DurationText) / 1ms)",
                        query,
                    )
                    self.assertNotIn("duration / 1ms", query)
                    for field in (
                        "AppRequests",
                        "AppExceptions",
                        "AppDependencies",
                        "_ResourceId",
                        "AppRoleName",
                        "componentId",
                    ):
                        self.assertNotIn(field, query)
                else:
                    self.assertEqual(
                        query.count(
                            "where _ResourceId =~ componentId and AppRoleName == emitterRole"
                        ),
                        n,
                    )
                    self.assertEqual(
                        query.count(
                            "where TimeGenerated >= windowStart and TimeGenerated < windowEnd"
                        ),
                        n,
                    )
                    self.assertIn(f"let componentId = '{COMPONENT}'", query)
                    self.assertIn("AppRequests", query)
                    self.assertIn('column_ifexists("DurationMs", real(null))', query)
                    for field in (
                        "cloud_RoleName",
                        "customDimensions",
                        "operation_Name",
                        "operation_Id",
                        "duration / 1ms",
                        "totimespan",
                        "SuccessText",
                    ):
                        self.assertNotIn(field, query)
            if context == "resource":
                for field in (
                    "OperationName = operation_Name",
                    "OperationId = operation_Id",
                    "DependencyType = ['type']",
                    "ExceptionType = ['type']",
                ):
                    self.assertIn(field, function)
                self.assertIn("Url = url", web)
                self.assertNotIn("operation_Id", web)
                self.assertNotIn("SuccessText", web)
            else:
                self.assertIn("AppExceptions", function)
                self.assertIn("AppDependencies", function)
            self.assertNotIn("Host.Results", web)
        err = Fake(EvidenceGap("query_rejected", 400))
        denied = collect_insights({"sources": [group()]}, W, err)
        self.assertEqual(denied["status"], "query_rejected")
        self.assertEqual([b for b, _, _ in err.calls], [{"component_id": COMPONENT}])

    def test_classic_success_accepts_only_trimmed_boolean_literals_in_requests_and_dependencies(
        self,
    ):
        samples = [" True ", "\tFaLse\n", "0", "1", "", "failed", None]
        decoded = [
            {"true": True, "false": False}.get(s.strip().lower())
            if isinstance(s, str)
            else None
            for s in samples
        ]
        failed, unknown = decoded.count(False), decoded.count(None)
        aggreg = {
            "Rows": len(samples),
            "KnownItems": len(samples),
            "UnknownSuccessRows": unknown,
            "FailedRows": failed,
            "KnownFailedItems": failed,
        }
        source = Fake(
            rest(
                row(**aggreg, CorrelatableRows=len(samples)),
                row(
                    signal="dependencies",
                    **aggreg,
                    HttpRows=len(samples),
                    FailedHttpRows=failed,
                    Http503Rows=failed,
                ),
            )
        )
        f = collect_insights({"sources": [group()]}, W, source)["functions"]["timer-a"]
        ((_, query, _),) = source.calls
        self.assertEqual(
            query.count(
                r'SuccessText = trim(@"\s+", tostring(column_ifexists("success", "")))'
            ),
            2,
        )
        self.assertEqual(
            query.count(
                'Success = case(SuccessText =~ "true", true, SuccessText =~ "false", false, bool(null))'
            ),
            2,
        )
        self.assertNotIn("tobool(", query)
        self.assertNotIn("Success = success", query)
        self.assertEqual(
            (
                f["requests"]["rows"],
                f["requests"]["failed_rows"],
                f["requests"]["unknown_success_rows"],
            ),
            (7, 1, 5),
        )
        self.assertEqual(
            (
                f["dependencies"]["http_503_rows"],
                f["dependencies"]["unknown_success_rows"],
            ),
            (1, 5),
        )

    def test_numeric_timespan_and_absent_duration_leave_other_requests_intact(self):
        cfg = {"sources": [group()], "web_sources": [web_source()]}
        # These are typed source fixtures and their aggregate REST values; this
        # is offline contract coverage, not an execution of Kusto against Azure.
        for raw, expected in (
            ({"duration": 125.25}, 125.25),
            ({"duration": timedelta(microseconds=61250)}, 61.25),
            ({}, None),
        ):
            with self.subTest(raw=raw):
                duration = raw.get("duration")
                ms = (
                    duration / timedelta(milliseconds=1)
                    if isinstance(duration, timedelta)
                    else duration
                )
                n = int(ms is not None)
                source = Fake(
                    rest(row(DurationRows=n, P95Ms=ms)),
                    web_rest({"DurationRows": n, "P95Ms": ms}),
                )
                result = collect_insights(cfg, W, source)
                self.assertEqual(result["status"], "ok")
                function = result["functions"]["timer-a"]["requests"]
                web = result["web_apps"]["web-01"]["requests"]
                self.assertEqual(
                    (function["rows"], web["rows"], web["http_5xx_rows"]), (1, 3, 1)
                )
                for signal in (function, web):
                    self.assertEqual(
                        (signal["duration_rows"], signal["p95_ms"]), (n, expected)
                    )
                for _, query, _ in source.calls:
                    self.assertIn('tostring(column_ifexists("duration", ""))', query)
                    self.assertIn(
                        "coalesce(todouble(DurationText), totimespan(DurationText) / 1ms)",
                        query,
                    )
                    self.assertIn("isfinite(DurationMs) and DurationMs >= 0.0", query)
                    self.assertNotIn("todouble(duration / 1ms)", query)

    def test_web_scope_schema_and_permission_rejections_never_leak_other_apps(self):
        for groups in (
            {
                "sources": [group()],
                "web_sources": [web_source(role="FixtureFunctions")],
            },
            {"web_sources": [web_source(site_alias=PRIVATE)]},
            {"web_sources": [web_source(), web_source(role="Other")]},
            {"web_sources": [web_source(workspace_id=WORKSPACE)]},
            {"web_sources": [web_source(query=PRIVATE)]},
        ):
            with self.assertRaises(ValueError):
                validate_insights(groups, {"timer-a"})
        cfg = {"web_sources": [web_source(context="workspace", workspace_id=WORKSPACE)]}
        validate_insights(cfg, None)
        empty = Fake(web_rest())
        self.assertEqual(collect_insights(cfg, W, empty)["status"], "empty")
        self.assertEqual(
            empty.calls[0][0],
            {"component_id": COMPONENT, "workspace_id": WORKSPACE.lower()},
        )
        for response, status in (
            (web_rest({"Alias": PRIVATE}), "invalid"),
            (web_rest({"Http5xxRows": 3}), "invalid"),
            (web_rest({"P95Ms": PRIVATE}), "invalid"),
            (web_rest({"DayFailed": "[1,0,0,0,0,0,0]"}), "invalid"),
            (web_rest({}, {}), "too_large"),
            ({**web_rest({}), "warnings": [PRIVATE]}, "partial_result"),
        ):
            out = collect_insights(cfg, W, Fake(response))
            self.assertEqual(out["status"], status)
            self.assertIsNone(out["web_apps"]["web-01"]["requests"])
            self.assertNotIn(PRIVATE, json.dumps(out))
        workspace = (
            COMPONENT.split("/providers/")[0]
            + "/providers/Microsoft.OperationalInsights/workspaces/sample"
        )
        perms = {
            "resources": [{"resourceId": COMPONENT, "dataSources": [workspace]}],
            "dataSources": [{"resourceId": workspace, "allowTables": ["AppRequests"]}],
        }
        cfg = {"web_sources": [web_source()]}
        self.assertEqual(
            collect_insights(cfg, W, Fake({**web_rest({}), "permissions": perms}))[
                "status"
            ],
            "ok",
        )
        with self.assertRaises(EvidenceGap):
            _ai_permission_state(
                perms, COMPONENT, {"apptraces", "apprequests", "appdependencies"}
            )
        perms["dataSources"][0]["allowTables"].extend(["AppTraces", "AppDependencies"])
        self.assertEqual(
            _ai_permission_state(
                perms, COMPONENT, {"apptraces", "apprequests", "appdependencies"}
            ),
            "scope_checked",
        )
        self.assertEqual(
            _ai_permission_state(
                perms, COMPONENT, {"traces", "requests", "dependencies"}
            ),
            "scope_checked",
        )
        perms["dataSources"][0]["allowTables"] = ["requests", "traces", "dependencies"]
        self.assertEqual(
            _ai_permission_state(perms, COMPONENT, {"AppTraces", "AppRequests"}),
            "scope_checked",
        )
        required = {"apprequests", "apptraces", "appdependencies"}
        for spelling in (
            "requests",
            "AppRequests",
            "traces",
            "AppTraces",
            "dependencies",
            "AppDependencies",
        ):
            perms["dataSources"][0]["denyTables"] = [spelling]
            with self.assertRaisesRegex(EvidenceGap, "^partial_result$"):
                _ai_permission_state(perms, COMPONENT, required)

    def test_resource_permissions_cannot_silently_hide_tables_or_workspaces(self):
        workspace = (
            COMPONENT.split("/providers/")[0]
            + "/providers/Microsoft.OperationalInsights/workspaces/sample"
        )
        resource = {"resourceId": COMPONENT, "dataSources": [workspace]}
        visible = {"resourceId": workspace.upper()}
        full = {
            "resources": [{**resource, "denyTables": ["Unrelated"]}],
            "dataSources": [visible],
        }
        body = rest(row())
        complete = read({**body, "permissions": full})
        self.assertEqual(
            complete["functions"]["timer-a"]["permission_check"], "scope_checked"
        )
        self.assertEqual(complete["status"], "ok")
        self.assertNotIn(workspace.lower(), json.dumps(complete).lower())
        for partial in (
            {"resources": [resource], "dataSources": []},
            {
                "resources": [{**resource, "resourceId": COMPONENT + "-other"}],
                "dataSources": [visible],
            },
            {
                "resources": [
                    {**resource, "dataSources": [workspace, workspace + "-other"]}
                ],
                "dataSources": [visible],
            },
            {
                "resources": [{**resource, "denyTables": ["AppDependencies"]}],
                "dataSources": [visible],
            },
            {
                "resources": [resource],
                "dataSources": [{**visible, "allowTables": ["AppRequests"]}],
            },
            {
                "resources": [resource],
                "dataSources": [{**visible, "denyTables": ["*"]}],
            },
            {
                "resources": [resource],
                "dataSources": [{**visible, "scopeException": PRIVATE}],
            },
        ):
            out = read({**body, "permissions": partial})
            self.assertEqual(out["status"], "partial_result")
            self.assertIsNone(out["functions"]["timer-a"]["requests"])
            self.assertNotIn(workspace, json.dumps(out))
            self.assertNotIn(PRIVATE, json.dumps(out))
        missing = read(body)
        self.assertEqual(
            missing["functions"]["timer-a"]["permission_check"], "not_reported"
        )

    def test_classic_component_envelope_exposes_only_returned_rows_on_resource_route(
        self,
    ):
        perms = classic_permissions()
        cfg = {
            "sources": [
                group(
                    {
                        "timer-a": {"operation": "First"},
                        "timer-b": {"operation": "Second"},
                    }
                )
            ],
            "web_sources": [web_source()],
        }
        primary = {
            **rest(row(Rows=11, KnownItems=11, CorrelatableRows=9)),
            "permissions": perms,
        }
        web = {**web_rest({}), "permissions": perms}
        # Round-trip copies as independent REST bodies. No operator data is used.
        source = Fake(*(json.loads(json.dumps(doc)) for doc in (primary, web)))
        out = collect_insights(cfg, W, source)
        self.assertEqual(out["status"], "ok")
        observed, absent, site = (
            out["functions"]["timer-a"],
            out["functions"]["timer-b"],
            out["web_apps"]["web-01"],
        )
        for item in (observed, absent, site):
            self.assertEqual(item["permission_check"], "visible_rows_only")
        self.assertEqual(
            (observed["requests"]["rows"], site["requests"]["rows"]), (11, 3)
        )
        self.assertIsNone(observed["exceptions"])
        self.assertIsNone(observed["dependencies"])
        self.assertEqual(absent["status"], "empty")
        self.assertIsNone(absent["requests"])
        self.assertNotIn(BACKING, json.dumps(out))
        self.assertNotIn(COMPONENT, json.dumps(out))
        needed = {"apprequests", "apptraces", "appdependencies"}
        permission, _ = _ai_primary(
            primary, COMPONENT, COLUMNS, 1, needed, context="resource"
        )
        self.assertNotEqual(permission, "scope_checked")
        for context in ("workspace", None):
            with self.assertRaisesRegex(EvidenceGap, "^partial_result$"):
                _ai_primary(primary, COMPONENT, COLUMNS, 1, needed, context=context)
        workspace_cfg = {
            "web_sources": [web_source(context="workspace", workspace_id=WORKSPACE)]
        }
        rejected = collect_insights(workspace_cfg, W, Fake(web))["web_apps"]["web-01"]
        self.assertEqual(
            (rejected["status"], rejected["permission_check"], rejected["requests"]),
            ("partial_result", "restricted_or_unverifiable", None),
        )
        only_web = classic_permissions()
        only_web["workspaces"][0]["allowTables"] = ["requests"]
        self.assertEqual(
            read({**primary, "permissions": only_web})["status"], "partial_result"
        )
        allowed = collect_insights(
            {"web_sources": [web_source()]}, W, Fake({**web, "permissions": only_web})
        )
        self.assertEqual(
            allowed["web_apps"]["web-01"]["permission_check"], "visible_rows_only"
        )

    def test_classic_component_envelope_rejects_restrictions_ambiguity_and_missing_attestations(
        self,
    ):
        base = classic_permissions()
        for updates in (
            {"resources": [], "dataSources": []},
            {"resources": base["resources"] * 2},
            {"dataSources": base["dataSources"] * 2},
            {"workspaces": base["workspaces"] * 2},
            {"resources": [{"resourceId": COMPONENT + "-other"}]},
            {"dataSources": [{"resourceId": BACKING}]},
            {"dataSources": [{"resourceId": COMPONENT, "allowTables": []}]},
            {"resources": [{"resourceId": COMPONENT, "denyTables": []}]},
            {"workspaces": []},
            {"workspaces": None},
            {"workspaces": [BACKING]},
            {"workspaces": [{"resourceId": BACKING}]},
            {"workspaces": [{"resourceId": WORKSPACE, "allowTables": []}]},
            {"workspaces": [{"resourceId": COMPONENT, "allowTables": []}]},
            {"workspaces": [{"resourceId": BACKING + "/other", "allowTables": []}]},
            {
                "workspaces": [
                    {"resourceId": BACKING, "allowTables": [], "denyTables": ["traces"]}
                ]
            },
            {
                "workspaces": [
                    {"resourceId": BACKING, "allowTables": [], "warnings": [PRIVATE]}
                ]
            },
            {"workspaces": [{"resourceId": BACKING, "allowTables": "AppRequests"}]},
            {
                "workspaces": [
                    {
                        "resourceId": BACKING,
                        "allowTables": ["AppRequests", "AppDependencies"],
                    }
                ]
            },
        ):
            out = read({**rest(row()), "permissions": {**base, **updates}})[
                "functions"
            ]["timer-a"]
            self.assertEqual(
                (out["status"], out["permission_check"], out["requests"]),
                ("partial_result", "restricted_or_unverifiable", None),
            )
            self.assertNotIn(PRIVATE, json.dumps(out))
        missing_workspace = {k: v for k, v in base.items() if k != "workspaces"}
        self.assertEqual(
            read({**rest(row()), "permissions": missing_workspace})["status"],
            "partial_result",
        )
        for extra, expected in (
            ({"warnings": [PRIVATE]}, "partial_result"),
            ({"error": {"code": "Other", "message": PRIVATE}}, "api_error"),
        ):
            out = read({**rest(row()), "permissions": base, **extra})
            self.assertEqual(out["status"], expected)
            self.assertIsNone(out["functions"]["timer-a"]["requests"])

    def test_retained_rows_weighted_items_and_correlated_signals_stay_separate(self):
        req = row(
            Rows=4,
            KnownItems=6,
            SampledRows=1,
            FailedRows=1,
            KnownFailedItems=3,
            UnknownSuccessRows=1,
            DurationRows=3,
            P95Ms=911.5,
            CorrelatableRows=2,
        )
        exc = row(
            signal="exceptions", Rows=3, KnownItems=6, SampledRows=1, TimeoutRows=1
        )
        dep = row(
            signal="dependencies",
            Rows=5,
            KnownItems=9,
            SampledRows=2,
            FailedRows=2,
            KnownFailedItems=5,
            UnknownSuccessRows=1,
            HttpRows=2,
            SqlRows=2,
            FailedHttpRows=1,
        )
        record = read(rest(exc, dep, req))["functions"]["timer-a"]
        self.assertEqual(record["status"], "ok")
        self.assertEqual(
            record["requests"],
            {
                "rows": 4,
                "items": 6,
                "sampled_rows": 1,
                "unknown_weight_rows": 0,
                "failed_rows": 1,
                "failed_items": 3,
                "unknown_success_rows": 1,
                "failed_no_code_rows": 0,
                "last_failure_utc": LAST,
                "duration_rows": 3,
                "p95_ms": 911.5,
                "correlatable_rows": 2,
                "days": [None, None, None, 4, None, None, None],
                "failed_days": [None, None, None, 1, None, None, None],
            },
        )
        self.assertEqual(
            record["exceptions"],
            {
                "rows": 3,
                "items": 6,
                "sampled_rows": 1,
                "unknown_weight_rows": 0,
                "classes": {"timeout": 1, "other": 2},
                "last_exception_utc": LAST,
            },
        )
        self.assertEqual(
            record["dependencies"],
            {
                "rows": 5,
                "items": 9,
                "sampled_rows": 2,
                "unknown_weight_rows": 0,
                "failed_rows": 2,
                "failed_items": 5,
                "unknown_success_rows": 1,
                "failed_no_code_rows": 0,
                "last_failure_utc": LAST,
                "classes": {"http": 2, "sql": 2, "other": 1},
                "failed_classes": {"http": 1, "sql": 0, "other": 1},
                "http_503_rows": 0,
                "http_failed_no_code_rows": 0,
                "last_http_503_utc": None,
            },
        )

    def test_absence_unknown_weights_and_explicit_zero_failures_are_distinct(self):
        empty = read(rest())
        self.assertEqual(
            empty,
            {
                "status": "empty",
                "scope": "function_window",
                "business_run_correlation": "not_established",
                "functions": {
                    "timer-a": {
                        "status": "empty",
                        "http": 200,
                        "permission_check": "not_reported",
                        "requests": None,
                        "exceptions": None,
                        "dependencies": None,
                    }
                },
            },
        )
        report = read(rest(row(Rows=2, KnownItems=2, UnknownSuccessRows=2)))[
            "functions"
        ]["timer-a"]
        self.assertEqual(report["status"], "ok")
        self.assertEqual(
            (
                report["requests"]["failed_rows"],
                report["requests"]["failed_items"],
                report["requests"]["unknown_success_rows"],
            ),
            (0, 0, 2),
        )
        self.assertIsNone(report["requests"]["p95_ms"])
        self.assertIsNone(report["exceptions"])
        self.assertIsNone(report["dependencies"])
        for failed_unknown, known_failed, expected in ((1, 0, None), (0, 2, 2)):
            req = row(
                Rows=3,
                KnownItems=3,
                SampledRows=1,
                UnknownWeightRows=1,
                FailedRows=1,
                KnownFailedItems=known_failed,
                FailedUnknownWeightRows=failed_unknown,
            )
            out = read(rest(req))["functions"]["timer-a"]["requests"]
            self.assertIsNone(out["items"])
            self.assertEqual(out["failed_items"], expected)
            self.assertEqual(
                (out["rows"], out["sampled_rows"], out["unknown_weight_rows"]),
                (3, 1, 1),
            )

    def test_explicit_503_missing_code_and_latest_failure_are_independent(self):
        req = row(CorrelatableRows=1)
        dep = row(
            signal="dependencies",
            Rows=3,
            KnownItems=8,
            SampledRows=1,
            FailedRows=2,
            KnownFailedItems=7,
            HttpRows=2,
            FailedHttpRows=2,
            Http503Rows=1,
            HttpFailedNoCodeRows=1,
            FailedNoCodeRows=1,
            LastHttp503Utc="2026-03-26T14:12:00.0000000Z",
            LastFailureUtc=LAST,
        )
        f = read(rest(req, dep, row(signal="exceptions")))["functions"]["timer-a"]
        self.assertEqual(
            f["dependencies"]["http_503_rows"], 1
        )  # retained rows, not weighted items
        self.assertEqual(f["dependencies"]["last_http_503_utc"], "2026-03-26T14:12:00Z")
        self.assertEqual(f["dependencies"]["last_failure_utc"], LAST)
        self.assertEqual(f["dependencies"]["http_failed_no_code_rows"], 1)
        self.assertIsNone(f["requests"]["last_failure_utc"])
        self.assertNotIn("http_503_rows", f["requests"])
        self.assertNotIn("last_failure_utc", f["exceptions"])
        self.assertEqual(f["exceptions"]["last_exception_utc"], LAST)
        # A failed HTTP row without a code, or a failed SQL row, is not a recorded HTTP 503.
        other = row(
            signal="dependencies",
            Rows=2,
            KnownItems=2,
            FailedRows=2,
            KnownFailedItems=2,
            HttpRows=1,
            FailedHttpRows=1,
            SqlRows=1,
            FailedSqlRows=1,
            FailedNoCodeRows=1,
            HttpFailedNoCodeRows=1,
        )
        observed = read(rest(req, other))["functions"]["timer-a"]["dependencies"]
        self.assertEqual(
            (observed["http_503_rows"], observed["last_http_503_utc"]), (0, None)
        )
        self.assertEqual(observed["http_failed_no_code_rows"], 1)

    def test_daily_counts_reconcile_and_unknown_success_does_not_make_a_clean_day(self):
        req = row(
            Rows=6,
            KnownItems=11,
            SampledRows=1,
            FailedRows=1,
            KnownFailedItems=1,
            UnknownSuccessRows=1,
            DayRows="[2,1,0,3,0,0,0]",
            DayFailed="[0,0,0,1,0,0,0]",
            DayUnknown="[0,1,0,0,0,0,0]",
        )
        out = read(rest(req))["functions"]["timer-a"]["requests"]
        self.assertEqual(out["days"], [2, 1, None, 3, None, None, None])
        self.assertEqual(out["failed_days"], [0, None, None, 1, None, None, None])
        for changes in (
            {"DayRows": "[2,1,0,4,0,0,0]"},
            {"DayFailed": "[0,0,0,0,0,0,0]"},
            {"DayFailed": "[0,0,1,0,0,0,0]"},
            {"DayFailed": "[1,0,0,0,0,0,0]"},
            {"DayUnknown": "[0,0,0,0,0,0,0]"},
            {"DayRows": "[true,1,0,3,0,0,0]"},
            {"DayRows": PRIVATE},
            {"DayFailed": "[]"},
            {"DayFailed": "[0,0,0,1,0,0,0,0]"},
        ):
            self.assertEqual(read(rest({**req, **changes}))["status"], "invalid")
        # With a one-day window, trailing slots cannot contain even a successful retained row.
        bad = row(DayRows="[0,1,0,0,0,0,0]")
        short = {"start": W["start"], "end": "2026-03-24T00:00:00Z"}
        self.assertEqual(read(rest(bad), short)["status"], "invalid")

    def test_impossible_codes_and_minutes_discard_the_group(self):
        req = row(CorrelatableRows=1)
        dep = row(
            signal="dependencies",
            Rows=2,
            KnownItems=2,
            FailedRows=1,
            KnownFailedItems=1,
            HttpRows=2,
            FailedHttpRows=1,
            Http503Rows=1,
        )
        self.assertEqual(read(rest(req, dep))["status"], "ok")
        for changes in (
            {"Http503Rows": 2},
            {"Http503Rows": True},
            {"SqlRows": 2, "HttpRows": 0, "FailedHttpRows": 0},
            {"HttpFailedNoCodeRows": 1, "FailedNoCodeRows": 1},
            {"FailedNoCodeRows": 1},
            {"LastHttp503Utc": None},
            {"LastFailureUtc": None},
            {"LastHttp503Utc": W["end"]},
            {"LastHttp503Utc": "2026-03-26T14:38:00Z"},
            {"LastHttp503Utc": W["start"]},
            {"LastFailureUtc": "2026-03-26T14:37:01Z"},
            {"LastFailureUtc": "2026-03-26T14:37:00.0000001Z"},
            {"LastFailureUtc": "2026-03-22T23:59:00Z"},
            {"LastFailureUtc": "2026-02-31T12:00:00Z"},
            {"LastFailureUtc": "2026-03-26T15:37:00+01:00"},
            {"LastFailureUtc": PRIVATE},
            {"LastExceptionUtc": LAST},
        ):
            with self.subTest(changes=changes):
                result = read(rest(req, {**dep, **changes}))
                self.assertEqual(result["status"], "invalid")
                self.assertIsNone(result["functions"]["timer-a"]["requests"])
                self.assertNotIn(PRIVATE, json.dumps(result))
        for bad in (
            row(LastFailureUtc=LAST),
            row(LastHttp503Utc=LAST),
            row(LastExceptionUtc=LAST),
            row(signal="exceptions", LastExceptionUtc=None),
            row(signal="exceptions", LastExceptionUtc=W["end"]),
        ):
            self.assertEqual(
                read(rest(req, bad) if bad["Signal"] == "exceptions" else rest(bad))[
                    "status"
                ],
                "invalid",
            )
        good = row(
            FailedRows=1,
            KnownFailedItems=1,
            FailedNoCodeRows=1,
            LastFailureUtc=W["start"],
        )
        self.assertEqual(read(rest(good))["status"], "ok")
        self.assertEqual(
            read(rest(good), {**W, "start": "2026-03-23T00:00:01Z"})["status"],
            "invalid",
        )
        self.assertEqual(
            read(rest(good), {**W, "start": "2026-03-23T00:00:00.0000001Z"})["status"],
            "invalid",
        )
        self.assertEqual(
            read(rest(good), {**W, "end": "2026-03-23T00:00:00.0000001Z"})["status"],
            "ok",
        )

    def test_denial_partial_warnings_and_api_errors_never_publish_the_returned_rows(
        self,
    ):
        base = rest(row())
        cases = [
            (EvidenceGap(PRIVATE, 403), "denied", 403),
            (EvidenceGap(PRIVATE, 401), "identity", 401),
            (EvidenceGap(PRIVATE, 429), "throttled", 429),
            (EvidenceGap(PRIVATE), "unavailable", None),
            (EvidenceGap("budget"), "budget", None),
            (EvidenceGap("partial_result", 206), "partial_result", 206),
            (
                {**base, "error": {"code": "BadArgumentError", "message": PRIVATE}},
                "api_error",
                200,
            ),
            ({"error": {"code": "OtherError", "message": PRIVATE}}, "api_error", 200),
            (
                {**base, "error": {"code": "PartialError", "message": PRIVATE}},
                "partial_result",
                200,
            ),
            (
                {
                    **base,
                    "error": {
                        "details": [{"innererror": {"code": "PartialQueryFailure"}}]
                    },
                },
                "partial_result",
                200,
            ),
            ({**base, "warnings": [{"message": PRIVATE}]}, "partial_result", 200),
            ({**base, "isPartial": True}, "partial_result", 200),
            ({**base, "status": "PartialFailure"}, "partial_result", 200),
            ({**base, "@odata.nextLink": PRIVATE}, "partial_result", 200),
            ({**base, "partialTables": []}, "partial_result", 200),
            (
                {**base, "statistics": {"query": {"warnings": [PRIVATE]}}},
                "partial_result",
                200,
            ),
            (
                {"tables": [{**base["tables"][0], "warnings": [PRIVATE]}]},
                "partial_result",
                200,
            ),
            (
                {
                    "tables": [
                        *base["tables"],
                        {"name": "QueryStatus", "rows": [[PRIVATE]]},
                    ]
                },
                "partial_result",
                200,
            ),
            ({**base, "error": {}}, "api_error", 200),
        ]
        for response, status, http in cases:
            with self.subTest(status=status, http=http):
                result = read(response)
                self.assertEqual(result["status"], status)
                self.assertEqual(
                    result["functions"]["timer-a"],
                    {
                        "status": status,
                        "http": http,
                        "permission_check": "not_reported",
                        "requests": None,
                        "exceptions": None,
                        "dependencies": None,
                    },
                )
                self.assertNotIn(PRIVATE, json.dumps(result))

    def test_schema_alias_signal_duplicates_and_impossible_owners_fail_closed(self):
        base = rest(row())
        extra_column = deepcopy(base)
        extra_column["tables"][0]["columns"].append(
            {"name": "Payload", "type": "string"}
        )
        extra_column["tables"][0]["rows"][0].append(PRIVATE)
        wrong_type = deepcopy(base)
        wrong_type["tables"][0]["columns"][0]["type"] = "bool"
        duplicate_column = deepcopy(base)
        duplicate_column["tables"][0]["columns"][0] = duplicate_column["tables"][0][
            "columns"
        ][1]
        invalid = [
            None,
            {"tables": []},
            {},
            extra_column,
            wrong_type,
            duplicate_column,
            {**base, "unexpected": PRIVATE},
            rest(row(), row()),
            rest(row(alias=PRIVATE)),
            rest(row(signal=PRIVATE)),
            rest(row(Rows={"raw": PRIVATE})),
            rest(row(), row(signal="exceptions")),
            rest(row(signal="dependencies")),
            rest(
                row(CorrelatableRows=1),
                row(signal="exceptions", FailedRows=1, KnownFailedItems=1),
            ),
            rest(
                row(CorrelatableRows=1),
                row(signal="dependencies", DurationRows=1, P95Ms=3),
            ),
        ]
        for index, response in enumerate(invalid):
            with self.subTest(index=index):
                result = read(response)
                self.assertEqual(result["status"], "invalid")
                self.assertIsNone(result["functions"]["timer-a"]["requests"])
                self.assertNotIn(PRIVATE, json.dumps(result))

    def test_source_response_count_weight_and_duration_bounds(self):
        invalid = [
            {"Rows": 0},
            {"Rows": True},
            {"KnownItems": 2**53},
            {"SampledRows": -1},
            {"KnownItems": 2},
            {"SampledRows": 1},
            {"SampledRows": 1, "KnownItems": 2**31},
            {"UnknownWeightRows": 2},
            {"FailedRows": 2},
            {"FailedRows": 1},
            {"KnownFailedItems": 1},
            {"FailedUnknownWeightRows": 1},
            {"UnknownSuccessRows": 2},
            {"CorrelatableRows": 2},
            {"DurationRows": 2, "P95Ms": 5},
            {"DurationRows": 1},
            {"P95Ms": 0},
            {"HttpRows": 1},
            *[
                {"DurationRows": 1, "P95Ms": value}
                for value in (True, "26", -2, float("nan"), float("inf"), 2**53)
            ],
        ]
        for fields in invalid:
            with self.subTest(fields=fields):
                self.assertEqual(read(rest(row(**fields)))["status"], "invalid")
        self.assertEqual(read(rest(*[row()] * 4))["status"], "too_large")
        valid_zero = read(rest(row(DurationRows=1, P95Ms=0)))["functions"]["timer-a"][
            "requests"
        ]
        self.assertEqual((valid_zero["duration_rows"], valid_zero["p95_ms"]), (1, 0))

    def test_budget_and_window_validation_precede_transport(self):
        cfg = {"sources": [group()]}
        source = Fake()
        for window in (
            {**W, "filter": PRIVATE},
            {**W, "end": W["start"]},
            {**W, "end": "2026-03-30T00:00:01Z"},
            {**W, "start": "2026-03-23T00:00:00+00:00"},
            {**W, "end": "2026-03-30T00:00:00Z) | take 1"},
        ):
            with self.subTest(window=window), self.assertRaises(ValueError):
                collect_insights(cfg, window, source)
        many = {f"job-{i}": {"operation": f"Op{i}"} for i in range(25)}
        with self.assertRaises(ValueError):
            collect_insights({"sources": [group(many)]}, W, source)
        groups = [
            group({f"job-{i}": {"operation": "Op"}}, role=f"Role{i}") for i in range(9)
        ]
        with self.assertRaises(ValueError):
            collect_insights({"sources": groups}, W, source)
        self.assertFalse(source.calls)

    def test_demo_is_deterministic_bounded_and_not_a_live_http_read(self):
        out = demo_insights(["job-c", "job-a", "job-b"])
        self.assertEqual(out, demo_insights(("job-a", "job-b", "job-c")))
        self.assertEqual(out["functions"]["job-c"]["status"], "empty")
        self.assertIsNone(out["functions"]["job-a"]["http"])
        self.assertGreater(out["functions"]["job-a"]["exceptions"]["rows"], 0)
        self.assertNotIn(WORKSPACE, json.dumps(out))
        custom = {"start": "2026-12-01T10:13:00Z", "end": "2026-12-01T11:13:00Z"}
        sample = demo_insights(["job-a", "job-b"], custom)["functions"]
        dep = sample["job-a"]["dependencies"]
        self.assertEqual(
            (dep["http_503_rows"], dep["http_failed_no_code_rows"]), (1, 1)
        )
        self.assertLessEqual(custom["start"], dep["last_http_503_utc"])
        self.assertLess(dep["last_http_503_utc"], dep["last_failure_utc"])
        self.assertLess(dep["last_failure_utc"], custom["end"])
        self.assertEqual(sample["job-b"]["dependencies"]["http_503_rows"], 0)
        web = demo_insights([], custom, web_aliases=["web-01"])
        self.assertEqual(web["scope"], "web_window")
        self.assertEqual(
            sum(v or 0 for v in web["web_apps"]["web-01"]["requests"]["days"]), 7
        )
        self.assertIsNone(web["web_apps"]["web-01"]["http"])
        self.assertIsNone(sample["job-b"]["dependencies"]["last_http_503_utc"])
        narrow = {"start": "2026-12-01T10:13:01Z", "end": "2026-12-01T10:13:59Z"}
        short = demo_insights(["job-a"], narrow)["functions"]["job-a"]
        self.assertEqual(short["requests"]["failed_rows"], 0)
        self.assertIsNone(short["requests"]["last_failure_utc"])
        self.assertIsNone(short["exceptions"])
        with self.assertRaises(ValueError):
            demo_insights([PRIVATE])


if __name__ == "__main__":
    unittest.main()
