"""Optional, aggregate-only Application Insights evidence, independent of the run ledger.

The transport implements query_insights(binding, query, window): one read-only POST
to https://api.loganalytics.azure.com/v1<component ARM ID>/query by default, with
Prefer: include-permissions=true. Only explicit workspace context uses the
/v1/workspaces/<guid>/query route. The binding contains only component_id and,
for workspace context only, workspace_id. Both use https://api.loganalytics.io/.default.
Bound the response, reject redirects/non-200s/partial-response headers with EvidenceGap,
and return the decoded REST body. No SDK, token, discovery or fallback belongs here.
"""

import json
import re
from datetime import timedelta

from durable import SAFE_KEY, EvidenceGap, nat, stamp, utc

_AI_GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_AI_RG = r"[a-z0-9_.()-]{0,89}[a-z0-9_()-]"
_AI_COMPONENT = (
    rf"/subscriptions/{_AI_GUID}/resourceGroups/{_AI_RG}"
    r"/providers/microsoft\.insights/components/[a-z0-9][a-z0-9_.()-]{0,254}"
)
_AI_WORKSPACE_ARM = (
    rf"/subscriptions/{_AI_GUID}/resourceGroups/{_AI_RG}"
    r"/providers/microsoft\.operationalinsights/workspaces/[a-z0-9][a-z0-9-]{2,61}[a-z0-9]"
)
_AI_NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
_AI_SOURCES = 8
_AI_JOBS = 24
_AI_SIGNALS = ("requests", "exceptions", "dependencies")
_AI_GAPS = {
    "api_error",
    "budget",
    "denied",
    "dns_error",
    "identity",
    "invalid",
    "not_found",
    "partial_result",
    "query_rejected",
    "source_timeout",
    "throttled",
    "tls_error",
    "too_large",
    "unavailable",
}


def _ai_text(value, pattern, flags=0):
    return (
        isinstance(value, str)
        and re.fullmatch(pattern, value, re.ASCII | flags) is not None
    )


def _ai_allowed(allowed_jobs):
    if isinstance(allowed_jobs, (str, bytes)) or allowed_jobs is None:
        raise ValueError("insights: approved job aliases required")
    try:
        iterator = iter(allowed_jobs)
    except TypeError:
        raise ValueError("insights: approved job aliases required") from None
    aliases = set()
    for alias in iterator:
        if (
            not _ai_text(alias, SAFE_KEY)
            or alias in aliases
            or len(aliases) >= _AI_JOBS
        ):
            raise ValueError("insights: invalid job inventory")
        aliases.add(alias)
    return aliases


def _ai_validate(cfg, allowed):
    if not isinstance(cfg, dict) or not cfg or set(cfg) - {"sources", "web_sources"}:
        raise ValueError("insights: sources required")
    functions, web = cfg.get("sources", []), cfg.get("web_sources", [])
    if (
        not isinstance(functions, list)
        or not isinstance(web, list)
        or not 1 <= len(functions) + len(web) <= _AI_SOURCES
    ):
        raise ValueError("insights: expected one to eight sources")
    components, groups, aliases = {}, set(), set()
    for i, group in enumerate([*functions, *web]):
        is_web = i >= len(functions)
        if not isinstance(group, dict) or set(group) - {"context", "workspace_id"} != {
            "component_id",
            "role",
            "site_alias" if is_web else "functions",
        }:
            raise ValueError("insights: invalid source keys")
        context = group.get("context", "resource")
        workspace, component, role = (
            group.get("workspace_id"),
            group["component_id"],
            group["role"],
        )
        if not (
            _ai_text(component, _AI_COMPONENT, re.IGNORECASE)
            and _ai_text(role, _AI_NAME)
            and (
                (context == "resource" and "workspace_id" not in group)
                or (
                    context == "workspace"
                    and _ai_text(workspace, _AI_GUID, re.IGNORECASE)
                )
            )
        ):
            raise ValueError(
                "insights: expected a component ARM ID, exact role and explicit workspace context for a GUID"
            )
        workspace, component = (
            workspace.lower() if workspace else None,
            component.lower(),
        )
        if (
            components.setdefault(component, workspace) != workspace
            or (component, role) in groups
        ):
            raise ValueError("insights: ambiguous or duplicate source")
        groups.add((component, role))
        if is_web:
            alias = group["site_alias"]
            if not _ai_text(alias, r"web-0[1-8]") or alias in aliases:
                raise ValueError("insights: expected a unique approved web site alias")
            aliases.add(alias)
            continue
        bindings = group["functions"]
        if not isinstance(bindings, dict) or not 1 <= len(bindings) <= _AI_JOBS - len(
            aliases
        ):
            raise ValueError("insights: expected one to 24 bindings across all sources")
        operations = {}
        for alias, binding in bindings.items():
            if (
                not _ai_text(alias, SAFE_KEY)
                or alias in aliases
                or (allowed is not None and alias not in allowed)
            ):
                raise ValueError("insights: unapproved or duplicate job alias")
            aliases.add(alias)
            if not isinstance(binding, dict) or set(binding) not in (
                {"operation"},
                {"operation", "job_value"},
            ):
                raise ValueError(
                    "insights: expected an operation and optional job_value"
                )
            operation = binding["operation"]
            if not _ai_text(operation, _AI_NAME) or (
                "job_value" in binding and not _ai_text(binding["job_value"], _AI_NAME)
            ):
                raise ValueError("insights: invalid operation or job_value")
            values = operations.setdefault(operation, set())
            value = binding.get("job_value")
            if value in values or (values and (value is None or None in values)):
                raise ValueError(
                    "insights: shared operation requires distinct confirmed jobKey values"
                )
            values.add(value)
    return cfg


def validate_insights(cfg, allowed_jobs):
    """Validate a local allowlist against explicitly approved job aliases; never discover bindings.

    sources[] = {component_id, role, functions: {alias: {operation, job_value?}}}.
    web_sources[] = {component_id, role, site_alias}, with web-01 through web-08.
    Optional context defaults to "resource". Only context="workspace" accepts and
    requires a workspace_id GUID; neither route retries or escalates to the other.
    The operator confirms the exact host operation and emitting role. job_value
    additionally binds jobKey in customDimensions (resource) or Properties (workspace).
    """
    if cfg is None:
        return None
    allowed = (
        _ai_allowed(allowed_jobs)
        if isinstance(cfg, dict) and cfg.get("sources")
        else set()
    )
    return _ai_validate(cfg, allowed)


_AI_TICKS_SECOND = 10_000_000
_AI_TICKS_DAY = 86_400 * _AI_TICKS_SECOND


def _ai_elapsed(left, right):
    return (left[0] - right[0]) // timedelta(microseconds=1) * 10 + left[1] - right[1]


def _ai_window(window):
    if not isinstance(window, dict) or set(window) != {"start", "end"}:
        raise ValueError("insights: UTC start and end required")

    def boundary(value):
        # Kusto's seventh fractional digit is a 100-ns tick; datetime alone
        # would silently move a just-after-midnight boundary to midnight.
        if (
            isinstance(value, str)
            and value[19:20] == "."
            and _ai_text(value[20:], r"[0-9]{1,7}Z")
        ):
            fraction = value[20:-1].ljust(7, "0")
            return utc(value[:20] + fraction[:6] + "Z"), int(fraction[6])
        return utc(value), 0

    start, end = boundary(window["start"]), boundary(window["end"])
    if not 0 < _ai_elapsed(end, start) <= 7 * _AI_TICKS_DAY:
        raise ValueError("insights: nonempty UTC window of at most seven days required")
    return start, end


_AI_COUNTS = (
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
)
_AI_DAY_PREDICATES = {
    "DayRows": "",
    "DayFailed": " and Success == false",
    "DayUnknown": " and isnull(Success)",
}
_AI_COLUMNS = {
    "Alias": "string",
    "Signal": "string",
    **dict.fromkeys(_AI_COUNTS, "long"),
    "P95Ms": "real",
    "LastFailureUtc": "datetime",
    "LastHttp503Utc": "datetime",
    "LastExceptionUtc": "datetime",
    **dict.fromkeys(_AI_DAY_PREDICATES, "string"),
}
_AI_WEB_COLUMNS = {
    "Alias": "string",
    **dict.fromkeys(
        (
            "Rows",
            "KnownItems",
            "SampledRows",
            "UnknownWeightRows",
            "Http5xxRows",
            "UnknownCodeRows",
            "DurationRows",
        ),
        "long",
    ),
    "P95Ms": "real",
    "LastHttp5xxUtc": "datetime",
    **dict.fromkeys(_AI_DAY_PREDICATES, "string"),
}
_AI_SCOPE = (
    "| where TimeGenerated >= windowStart and TimeGenerated < windowEnd\n"
    "    | where _ResourceId =~ componentId and AppRoleName == emitterRole"
)
_AI_WORKSPACE_TABLES = {
    "requests": "AppRequests",
    "web": "AppRequests",
    "exceptions": "AppExceptions",
    "dependencies": "AppDependencies",
}
_AI_CLASSIC_FIELDS = {
    "requests": "Properties = customDimensions, OperationName = operation_Name, OperationId = operation_Id, "
    "ResultCode = resultCode",
    "exceptions": "OperationId = operation_Id, ExceptionType = ['type']",
    "dependencies": "OperationId = operation_Id, DependencyType = ['type'], ResultCode = resultCode",
    "web": "Properties = customDimensions, Url = url, ResultCode = resultCode",
}


def _ai_scan(group, kind):
    with_duration = kind in ("requests", "web")
    if group.get("context") == "workspace":
        optional_ms = (
            '\n    | extend DurationMs = column_ifexists("DurationMs", real(null))'
            if with_duration
            else ""
        )
        return f"{_AI_WORKSPACE_TABLES[kind]}\n    {_AI_SCOPE}{optional_ms}"
    # The transport pins this route to one component ARM ID. The application
    # schema does not expose a workspace-style _ResourceId. Filter before joins.
    table = "requests" if kind == "web" else kind
    with_success = kind in ("requests", "dependencies")
    success_text = (
        '\n    | extend SuccessText = trim(@"\\s+", tostring(column_ifexists("success", "")))'
        if with_success
        else ""
    )
    success = (
        ', Success = case(SuccessText =~ "true", true, SuccessText =~ "false", false, bool(null))'
        if with_success
        else ""
    )
    optional_duration = (
        '\n    | extend DurationText = tostring(column_ifexists("duration", ""))'
        if with_duration
        else ""
    )
    # Resource releases expose numeric milliseconds or a timespan; direct
    # division on a real does not type-check. Neither form is an identity filter.
    ms = (
        ", DurationMs = coalesce(todouble(DurationText), totimespan(DurationText) / 1ms)"
        if with_duration
        else ""
    )
    return (
        f"{table}\n    | where timestamp >= windowStart and timestamp < windowEnd\n"
        f"    | where cloud_RoleName == emitterRole{optional_duration}{success_text}\n"
        f"    | project TimeGenerated = timestamp, ItemCount = itemCount, {_AI_CLASSIC_FIELDS[kind]}{ms}{success}"
    )


def _ai_literals(group, window):
    component = (
        f"let componentId = '{group['component_id']}';\n"
        if group.get("context") == "workspace"
        else ""
    )
    return f"""let windowStart = datetime({window["start"]});
let windowEnd = datetime({window["end"]});
{component}let emitterRole = '{group["role"]}';"""


def _ai_daily_kql(predicates):
    counts = ",\n            ".join(
        f"{key}{i} = countif(RequestDay == {i}{predicate})"
        for key, predicate in predicates.items()
        for i in range(7)
    )
    # A packed string of exactly seven natural counts has a stable REST cell type.
    vectors = ",\n         ".join(
        f"{key} = tostring(pack_array({', '.join(key + str(i) for i in range(7))}))"
        for key in predicates
    )
    return counts, vectors


def _ai_query(group, window):
    # All interpolated literals have closed grammars. No chat arguments, dynamic
    # column names, workspace references, arbitrary filters or client-side raw trace.
    cases = []
    for alias, binding in sorted(group["functions"].items()):
        condition = f"IsHost and OperationName == '{binding['operation']}'"
        if "job_value" in binding:
            condition += f" and JobTag == '{binding['job_value']}'"
        cases.append(f"{condition}, '{alias}'")
    mapping = ",\n        ".join(cases)
    daily_counts, daily_vectors = _ai_daily_kql(_AI_DAY_PREDICATES)
    return f"""{_ai_literals(group, window)}
let RequestRows = materialize(
    {_ai_scan(group, "requests")}
    | extend IsHost = tostring(Properties["Category"]) == "Host.Results",
             JobTag = iff(gettype(Properties["jobKey"]) == "string", tostring(Properties["jobKey"]), "")
    | extend Alias = case(
        {mapping},
        "")
    | project Alias, OperationId, ItemCount, Success, DurationMs, RequestDay = toint((TimeGenerated - windowStart) / 1d),
              ObservedMinute = bin(TimeGenerated, 1m), NoCode = isempty(ResultCode)
);
let Owners = materialize(
    RequestRows
    | where isnotempty(OperationId)
    | summarize Unbound = countif(isempty(Alias)), Candidates = make_set(Alias, 2) by OperationId
    | where Unbound == 0 and array_length(Candidates) == 1
    | project OperationId, Owner = tostring(Candidates[0])
);
union
    (RequestRows
    | where isnotempty(Alias)
    | join kind=leftouter Owners on OperationId
    | project Alias, Signal = "requests", ItemCount, Success, ObservedMinute, RequestDay, NoCode, ExplicitHttp503 = false,
              RetainedMs = iff(isfinite(DurationMs) and DurationMs >= 0.0, DurationMs, real(null)),
              Correlatable = isnotempty(Owner), Class = ""),
    ({_ai_scan(group, "exceptions")}
    | where isnotempty(OperationId)
    | join kind=inner Owners on OperationId
    | project Alias = Owner, Signal = "exceptions", ItemCount, Success = bool(null), RetainedMs = real(null),
              ObservedMinute = bin(TimeGenerated, 1m), RequestDay = int(null), NoCode = false, ExplicitHttp503 = false,
              Correlatable = false, Class = iff(ExceptionType in
                  ("System.TimeoutException", "TimeoutError", "java.util.concurrent.TimeoutException"), "timeout", "other")),
    ({_ai_scan(group, "dependencies")}
    | where isnotempty(OperationId)
    | join kind=inner Owners on OperationId
    | project Alias = Owner, Signal = "dependencies", ItemCount, Success, RetainedMs = real(null),
              ObservedMinute = bin(TimeGenerated, 1m), RequestDay = int(null), NoCode = isempty(ResultCode),
              ExplicitHttp503 = DependencyType =~ "HTTP" and Success == false and ResultCode == "503",
              Correlatable = false, Class = case(DependencyType =~ "HTTP", "http", DependencyType =~ "SQL", "sql", "other"))
| extend UnknownWeight = isnull(ItemCount) or ItemCount < 1
| summarize Rows = count(), KnownItems = sumif(tolong(ItemCount), not(UnknownWeight)),
            SampledRows = countif(ItemCount > 1), UnknownWeightRows = countif(UnknownWeight),
            FailedRows = countif(Success == false),
            KnownFailedItems = sumif(tolong(ItemCount), Success == false and not(UnknownWeight)),
            FailedUnknownWeightRows = countif(Success == false and UnknownWeight),
            UnknownSuccessRows = countif(Signal != "exceptions" and isnull(Success)),
            DurationRows = countif(isnotnull(RetainedMs)), P95Ms = percentile(RetainedMs, 95),
            CorrelatableRows = countif(Correlatable),
            TimeoutRows = countif(Class == "timeout"), HttpRows = countif(Class == "http"),
            SqlRows = countif(Class == "sql"), FailedHttpRows = countif(Class == "http" and Success == false),
            FailedSqlRows = countif(Class == "sql" and Success == false),
            FailedNoCodeRows = countif(Success == false and NoCode), Http503Rows = countif(ExplicitHttp503),
            HttpFailedNoCodeRows = countif(Class == "http" and Success == false and NoCode),
            LastFailureUtc = maxif(ObservedMinute, Success == false), LastHttp503Utc = maxif(ObservedMinute, ExplicitHttp503),
            LastExceptionUtc = maxif(ObservedMinute, Signal == "exceptions"),
            {daily_counts}
            by Alias, Signal
| extend {daily_vectors}
| project {", ".join(_AI_COLUMNS)}"""


def _ai_web_query(group, window):
    counts, vectors = _ai_daily_kql(
        {"DayRows": "", "DayFailed": " and Is5xx", "DayUnknown": " and not(ValidCode)"}
    )
    return f"""{_ai_literals(group, window)}
{_ai_scan(group, "web")}
| where Url matches regex @"(?i)^https?://[^/?#\\s]+" or
        tostring(Properties["http.request.method"]) in ("GET","POST","PUT","PATCH","DELETE","HEAD","OPTIONS","TRACE","CONNECT")
| extend ValidCode = strlen(ResultCode) == 3 and ResultCode matches regex @"^[1-5][0-9][0-9]$",
         RequestDay = toint((TimeGenerated - windowStart) / 1d),
         ObservedMinute = bin(TimeGenerated, 1m), UnknownWeight = isnull(ItemCount) or ItemCount < 1,
         RetainedMs = iff(isfinite(DurationMs) and DurationMs >= 0.0, DurationMs, real(null))
| extend Is5xx = ValidCode and ResultCode startswith_cs "5"
| summarize Rows = count(), KnownItems = sumif(tolong(ItemCount), not(UnknownWeight)),
            SampledRows = countif(ItemCount > 1), UnknownWeightRows = countif(UnknownWeight),
            Http5xxRows = countif(Is5xx), UnknownCodeRows = countif(not(ValidCode)),
            DurationRows = countif(isnotnull(RetainedMs)), P95Ms = percentile(RetainedMs, 95),
            LastHttp5xxUtc = maxif(ObservedMinute, Is5xx),
            {counts}
            by Alias = '{group["site_alias"]}'
| where Rows > 0
| extend {vectors}
| project {", ".join(_AI_WEB_COLUMNS)}"""


_AI_PARTIAL_MARKERS = {
    "warning",
    "warnings",
    "querywarnings",
    "partialerror",
    "partialdata",
    "partialresult",
    "partialresults",
    "partialtables",
    "ispartial",
    "partial",
    "truncated",
    "istruncated",
    "nextlink",
    "@odata.nextlink",
    "haspartialerrors",
}
_AI_PARTIAL_CODES = {
    "partial",
    "partialerror",
    "partialfailure",
    "partialsuccess",
    "partialqueryfailure",
    "partialresult",
    "partialresults",
    "e_query_result_set_too_large",
    "e_runaway_query",
}


def _ai_partial_error(error, depth=0):
    # Only inspect bounded, structured API codes, never diagnostic message text.
    if depth > 4:
        return False
    if isinstance(error, list):
        return any(_ai_partial_error(item, depth + 1) for item in error[:16])
    if not isinstance(error, dict):
        return False
    code = error.get("code")
    return (
        isinstance(code, str) and len(code) < 80 and code.lower() in _AI_PARTIAL_CODES
    ) or any(
        _ai_partial_error(error.get(k), depth + 1)
        for k in ("details", "innererror", "innerError")
    )


def _ai_alert(field, value):
    if field in _AI_PARTIAL_MARKERS:
        if (
            value
            or isinstance(value, dict)
            or (field in {"partialdata", "partialtables"} and value is not None)
        ):
            raise EvidenceGap("partial_result")
    elif field in ("error", "errors"):
        if value is not None and not (field == "errors" and value == []):
            raise EvidenceGap(
                "partial_result" if _ai_partial_error(value) else "api_error"
            )
    elif field == "status":
        if not isinstance(value, str) or len(value) > 64:
            raise EvidenceGap("invalid")
        if value.lower().replace("_", "") in _AI_PARTIAL_CODES:
            raise EvidenceGap("partial_result")
        if value.lower() != "success":
            raise EvidenceGap("api_error")
    else:
        return False
    return True


def _ai_statistics(value):
    # Optional REST statistics are never exported; they too can carry warnings.
    if not isinstance(value, dict):
        raise EvidenceGap("invalid")
    pending, budget = [value], 512
    while pending:
        node = pending.pop()
        budget -= len(node)
        if budget < 0:
            raise EvidenceGap("too_large")
        if isinstance(node, dict):
            for key, item in node.items():
                if not isinstance(key, str) or len(key) > 128:
                    raise EvidenceGap("invalid")
                _ai_alert(key.lower(), item)
            children = node.values()
        else:
            children = node
        pending.extend(item for item in children if isinstance(item, (dict, list)))


_AI_PERMISSION_TABLES = {
    spelling: classic
    for classic in ("requests", "exceptions", "dependencies", "traces")
    for spelling in (classic, "app" + classic)
}


def _ai_permission_state(
    permissions,
    component,
    needed=frozenset({"apprequests", "appexceptions", "appdependencies"}),
    *,
    context=None,
):
    # Resource-context may silently skip RBAC-filtered workspaces/tables on HTTP 200.
    # Compare advertised vs. visible sources in memory; never export their names.
    if not isinstance(permissions, dict):
        raise EvidenceGap("invalid")
    if context not in (None, "resource", "workspace"):
        raise EvidenceGap("invalid")
    keys = set(permissions)
    if (
        not {"resources", "dataSources"}
        <= keys
        <= {"resources", "dataSources", "workspaces"}
    ):
        raise EvidenceGap("partial_result")
    resources, visible = permissions["resources"], permissions["dataSources"]
    if not isinstance(resources, list) or not isinstance(visible, list):
        raise EvidenceGap("invalid")
    if len(resources) != 1 or len(visible) > 64:
        raise EvidenceGap("partial_result")
    if (
        not isinstance(needed, (set, frozenset, list, tuple))
        or not 1 <= len(needed) <= 8
        or not all(
            isinstance(k, str) and k.lower() in _AI_PERMISSION_TABLES for k in needed
        )
    ):
        raise EvidenceGap("invalid")
    needed = {_AI_PERMISSION_TABLES[k.lower()] for k in needed}

    def rule(entry, keys):
        if not isinstance(entry, dict):
            raise EvidenceGap("invalid")
        if not keys <= entry.keys() <= keys | {"denyTables", "allowTables"}:
            raise EvidenceGap("partial_result")
        for field in ("denyTables", "allowTables"):
            if field not in entry:
                continue
            tables = entry[field]
            if (
                not isinstance(tables, list)
                or len(tables) > 256
                or not all(_ai_text(name, r"[a-zA-Z0-9_.-]{1,128}") for name in tables)
            ):
                raise EvidenceGap("partial_result")
            names = {
                _AI_PERMISSION_TABLES.get(name.lower(), name.lower()) for name in tables
            }
            unknown_group = any(
                "." in name and name != "tables.custom" for name in names
            )
            if (field == "denyTables" and (names & needed or unknown_group)) or (
                field == "allowTables" and not needed <= names
            ):
                raise EvidenceGap("partial_result")

    def component_entry(entry):
        if not isinstance(entry, dict) or set(entry) != {"resourceId"}:
            raise EvidenceGap("partial_result")
        rid = entry["resourceId"]
        if (
            not _ai_text(rid, _AI_COMPONENT, re.IGNORECASE)
            or rid.lower() != component.lower()
        ):
            raise EvidenceGap("partial_result")

    resource = resources[0]
    if "workspaces" in keys or (
        isinstance(resource, dict) and "dataSources" not in resource
    ):
        if context != "resource" or "workspaces" not in keys or len(visible) != 1:
            raise EvidenceGap("partial_result")
        component_entry(resource)
        component_entry(visible[0])
        backing = permissions["workspaces"]
        if not isinstance(backing, list) or len(backing) != 1:
            raise EvidenceGap("partial_result")
        entry = backing[0]
        if (
            not isinstance(entry, dict)
            or set(entry) != {"resourceId", "allowTables"}
            or not _ai_text(entry["resourceId"], _AI_WORKSPACE_ARM, re.IGNORECASE)
            or not isinstance(entry["allowTables"], list)
        ):
            raise EvidenceGap("partial_result")
        # An empty reported allowlist is not a grant. Even a compatible nonempty
        # list here is not the independent advertised-vs-visible workspace graph.
        if entry["allowTables"]:
            rule(entry, {"resourceId"})
        return "visible_rows_only"
    rule(resource, {"resourceId", "dataSources"})
    rid = resource["resourceId"]
    if (
        not _ai_text(rid, _AI_COMPONENT, re.IGNORECASE)
        or rid.lower() != component.lower()
    ):
        raise EvidenceGap("partial_result")
    sources = resource["dataSources"]
    if not isinstance(sources, list) or len(sources) > 64:
        raise EvidenceGap("partial_result")
    workspace_pattern = (
        rf"/subscriptions/{_AI_GUID}/resourceGroups/{_AI_RG}"
        r"/providers/microsoft\.operationalinsights/workspaces/[a-z0-9][a-z0-9-]{0,62}"
    )
    expected, actual = set(), set()
    for rid in sources:
        if (
            not _ai_text(rid, workspace_pattern, re.IGNORECASE)
            or rid.lower() in expected
        ):
            raise EvidenceGap("partial_result")
        expected.add(rid.lower())
    for entry in visible:
        rule(entry, {"resourceId"})
        rid = entry["resourceId"]
        if not _ai_text(rid, workspace_pattern, re.IGNORECASE) or rid.lower() in actual:
            raise EvidenceGap("partial_result")
        actual.add(rid.lower())
    if not expected or actual != expected:
        raise EvidenceGap("partial_result")
    return "scope_checked"


def _ai_envelope(obj, required, optional=()):
    if not isinstance(obj, dict) or len(obj) > 24:
        raise EvidenceGap("invalid")
    unexpected = False
    for key, value in obj.items():
        if not isinstance(key, str) or len(key) > 64:
            raise EvidenceGap("invalid")
        if key == "statistics" and "tables" in required:
            _ai_statistics(value)
        elif (
            key not in required
            and key not in optional
            and not _ai_alert(key.lower(), value)
        ):
            unexpected = True
    if unexpected or not required.issubset(obj):
        raise EvidenceGap("invalid")


def _ai_blank(status, http, permission_check="not_reported"):
    return {
        "status": status,
        "http": http,
        "permission_check": permission_check,
        **dict.fromkeys(_AI_SIGNALS),
    }


def _ai_minute(value, expected, bounds):
    if not expected and value is None:
        return None
    if not expected or not _ai_text(
        value, r"\d{4}-\d\d-\d\dT\d\d:\d\d:00(?:\.0{1,7})?Z"
    ):
        raise EvidenceGap("invalid")
    try:
        minute = utc(value[:19] + "Z")
    except ValueError:
        raise EvidenceGap("invalid") from None
    if not bounds[0] <= (minute, 0) < bounds[1]:
        raise EvidenceGap("invalid")
    return stamp(minute)


def _ai_day_vectors(row, bounds, expected, last_failure):
    vectors = []
    for key in _AI_DAY_PREDICATES:
        text = row[key]
        if not isinstance(text, str) or len(text) > 160:
            raise EvidenceGap("invalid")
        try:
            values = json.loads(text)
        except ValueError:
            raise EvidenceGap("invalid") from None
        if (
            not isinstance(values, list)
            or len(values) != 7
            or not all(nat(n) for n in values)
        ):
            raise EvidenceGap("invalid")
        vectors.append(values)
    if tuple(map(sum, vectors)) != expected:
        raise EvidenceGap("invalid")
    days, failed_days = [], []
    span = _ai_elapsed(bounds[1], bounds[0])
    for i, (n, f, u) in enumerate(zip(*vectors)):
        if f + u > n or (n and i * _AI_TICKS_DAY >= span):
            raise EvidenceGap("invalid")
        days.append(n or None)
        failed_days.append(f if n and (f or not u) else None)
    if last_failure:
        idx = max(i for i, f in enumerate(failed_days) if f)
        minute = _ai_elapsed((utc(last_failure), 0), bounds[0])
        if (
            minute + 60 * _AI_TICKS_SECOND <= idx * _AI_TICKS_DAY
            or minute >= (idx + 1) * _AI_TICKS_DAY
        ):
            raise EvidenceGap("invalid")
    return days, failed_days


def _ai_retained(row):
    n, sampled, unknown = row["Rows"], row["SampledRows"], row["UnknownWeightRows"]
    known, items = n - unknown, row["KnownItems"]
    duration, p95 = row["DurationRows"], row["P95Ms"]
    if (
        not n
        or not 0 <= sampled <= known
        or not known + sampled <= items <= known + sampled * (2**31 - 2)
        or duration > n
        or (duration == 0) != (p95 is None)
        or (
            p95 is not None
            and (type(p95) not in (float, int) or not 0 <= p95 <= 2**53 - 1)
        )
    ):
        raise EvidenceGap("invalid")
    return {
        "rows": n,
        "items": None if unknown else items,
        "sampled_rows": sampled,
        "unknown_weight_rows": unknown,
    }


def _ai_signal(row, bounds):
    if not all(nat(row[k]) for k in _AI_COUNTS):
        raise EvidenceGap("invalid")
    out = _ai_retained(row)
    n, unknown, items = row["Rows"], row["UnknownWeightRows"], row["KnownItems"]
    known = n - unknown
    failed, failed_unknown, failed_items = (
        row["FailedRows"],
        row["FailedUnknownWeightRows"],
        row["KnownFailedItems"],
    )
    failed_known = failed - failed_unknown
    duration, p95, correlatable = (
        row["DurationRows"],
        row["P95Ms"],
        row["CorrelatableRows"],
    )
    timeout, http, sql = row["TimeoutRows"], row["HttpRows"], row["SqlRows"]
    f_http, f_sql = row["FailedHttpRows"], row["FailedSqlRows"]
    no_code, http503, http_no_code = (
        row["FailedNoCodeRows"],
        row["Http503Rows"],
        row["HttpFailedNoCodeRows"],
    )
    if (
        failed + row["UnknownSuccessRows"] > n
        or failed_unknown > min(unknown, failed)
        or failed_known > known
        or not failed_known <= failed_items <= items - (known - failed_known)
        or (failed_known == 0 and failed_items != 0)
        or (failed_known == known and failed_items != items)
        or correlatable > n
        or timeout + http + sql > n
        or f_http > http
        or f_sql > sql
        or not 0 <= failed - f_http - f_sql <= n - http - sql
        or http503 + http_no_code > f_http
        or not 0 <= no_code - http_no_code <= failed - f_http
    ):
        raise EvidenceGap("invalid")
    signal = row["Signal"]
    last_failure = _ai_minute(row["LastFailureUtc"], failed, bounds)
    last_http503 = _ai_minute(row["LastHttp503Utc"], http503, bounds)
    last_exception = _ai_minute(row["LastExceptionUtc"], signal == "exceptions", bounds)
    is_request = signal == "requests"
    days, failed_days = _ai_day_vectors(
        row,
        bounds,
        (n, failed, row["UnknownSuccessRows"]) if is_request else (0, 0, 0),
        last_failure if is_request else None,
    )
    # All accepted strings are fixed-width UTC minutes; a 503 is a subset of failures.
    if last_http503 and (
        last_http503 > last_failure
        or (http503 == failed and last_http503 != last_failure)
    ):
        raise EvidenceGap("invalid")
    if signal != "exceptions":
        out.update(
            failed_rows=failed,
            failed_items=None if failed_unknown else failed_items,
            unknown_success_rows=row["UnknownSuccessRows"],
            failed_no_code_rows=no_code,
            last_failure_utc=last_failure,
        )
    if signal == "requests":
        if timeout or http or sql:
            raise EvidenceGap("invalid")
        out.update(
            duration_rows=duration,
            p95_ms=p95,
            correlatable_rows=correlatable,
            days=days,
            failed_days=failed_days,
        )
    elif duration or correlatable:
        raise EvidenceGap("invalid")
    elif signal == "exceptions":
        if failed or row["UnknownSuccessRows"] or http or sql:
            raise EvidenceGap("invalid")
        out["classes"] = {"timeout": timeout, "other": n - timeout}
        out["last_exception_utc"] = last_exception
    else:
        if timeout:
            raise EvidenceGap("invalid")
        out["classes"] = {"http": http, "sql": sql, "other": n - http - sql}
        out["failed_classes"] = {
            "http": f_http,
            "sql": f_sql,
            "other": failed - f_http - f_sql,
        }
        out.update(
            http_503_rows=http503,
            http_failed_no_code_rows=http_no_code,
            last_http_503_utc=last_http503,
        )
    return out


class _AiPermissionGap(EvidenceGap):
    """Malformed/restricted permission metadata, distinct from an absent report."""


def _ai_primary(body, component, schema, limit, needed, *, context=None):
    _ai_envelope(body, {"tables"}, ("permissions",) if component else ())
    permission_check = "not_reported"
    if "permissions" in body:
        try:
            permission_check = _ai_permission_state(
                body["permissions"], component, needed, context=context
            )
        except EvidenceGap as exc:
            raise _AiPermissionGap(exc.args[0]) from None
        if permission_check == "visible_rows_only" and set(body) != {
            "permissions",
            "tables",
        }:
            raise _AiPermissionGap("partial_result")
    tables = body["tables"]
    if not isinstance(tables, list) or not tables:
        raise EvidenceGap("invalid")
    # A query-status/auxiliary result can describe truncation or other partial
    # execution (even on HTTP 200). Never salvage a plausible-looking first table.
    if len(tables) != 1:
        raise EvidenceGap("partial_result")
    table = tables[0]
    _ai_envelope(table, {"name", "columns", "rows"})
    if table["name"] != "PrimaryResult":
        raise EvidenceGap("partial_result")
    columns, rows = table["columns"], table["rows"]
    if (
        not isinstance(columns, list)
        or len(columns) != len(schema)
        or not isinstance(rows, list)
    ):
        raise EvidenceGap("invalid")
    names = []
    for col in columns:
        if (
            not isinstance(col, dict)
            or set(col) != {"name", "type"}
            or not isinstance(col["name"], str)
        ):
            raise EvidenceGap("invalid")
        name = col["name"]
        if name not in schema or col["type"] != schema[name] or name in names:
            raise EvidenceGap("invalid")
        names.append(name)
    if len(rows) > limit:
        raise EvidenceGap("too_large")
    if any(
        not isinstance(values, list) or len(values) != len(names) for values in rows
    ):
        raise EvidenceGap("invalid")
    return permission_check, [dict(zip(names, values)) for values in rows]


def _ai_decode(body, aliases, http, bounds, component=None, *, context=None):
    permission_check, rows = _ai_primary(
        body,
        component,
        _AI_COLUMNS,
        len(aliases) * len(_AI_SIGNALS),
        {"apprequests", "appexceptions", "appdependencies"},
        context=context,
    )
    result = {alias: _ai_blank("empty", http, permission_check) for alias in aliases}
    for row in rows:
        alias, signal = row["Alias"], row["Signal"]
        if (
            not isinstance(alias, str)
            or alias not in result
            or signal not in _AI_SIGNALS
        ):
            raise EvidenceGap("invalid")
        if result[alias][signal] is not None:
            raise EvidenceGap("invalid")
        result[alias][signal] = _ai_signal(row, bounds)
    for item in result.values():
        requests = item["requests"]
        if (item["exceptions"] or item["dependencies"]) and not (
            requests and requests["correlatable_rows"]
        ):
            raise EvidenceGap("invalid")
        if requests:
            item["status"] = "ok"
    return result


def _ai_web_blank(status, http, permission_check="not_reported"):
    return {
        "scope": "web_window",
        "status": status,
        "http": http,
        "permission_check": permission_check,
        "requests": None,
    }


def _ai_decode_web(body, alias, http, bounds, component=None, *, context=None):
    permission_check, rows = _ai_primary(
        body, component, _AI_WEB_COLUMNS, 1, {"apprequests"}, context=context
    )
    item = _ai_web_blank("empty", http, permission_check)
    if not rows:
        return {alias: item}
    row = rows[0]
    if row["Alias"] != alias or not all(
        nat(row[k]) for k, kind in _AI_WEB_COLUMNS.items() if kind == "long"
    ):
        raise EvidenceGap("invalid")
    retained = _ai_retained(row)
    n = retained["rows"]
    codes5xx, uncoded, duration, p95 = (
        row["Http5xxRows"],
        row["UnknownCodeRows"],
        row["DurationRows"],
        row["P95Ms"],
    )
    if codes5xx + uncoded > n:
        raise EvidenceGap("invalid")
    latest = _ai_minute(row["LastHttp5xxUtc"], codes5xx, bounds)
    days, error_days = _ai_day_vectors(row, bounds, (n, codes5xx, uncoded), latest)
    item.update(
        status="ok",
        requests={
            **retained,
            "http_5xx_rows": codes5xx,
            "unknown_status_rows": uncoded,
            "duration_rows": duration,
            "p95_ms": p95,
            "days": days,
            "http_5xx_days": error_days,
            "last_http_5xx_utc": latest,
        },
    )
    return {alias: item}


def _ai_bundle(functions, web=None):
    states = {item["status"] for item in functions.values()}
    if web:
        states.update(item["status"] for item in web.values())
    if not states:
        return {"status": "not_configured", "functions": {}}
    if len(states) == 1:
        status = states.pop()
    else:
        status = "ok" if states <= {"ok", "empty"} else "partial_result"
    return {
        "status": status,
        "scope": "function_window" if functions else "web_window",
        "business_run_correlation": "not_established",
        "functions": functions,
        **({"web_apps": web} if web else {}),
    }


def collect_insights(cfg, window, source):
    """Read each approved source once; a gap invalidates all signals of that source only.

    A missing signal is None, never a zero failure/execution count. rows are
    retained telemetry rows (duplicates included), not distinct runs; failed_rows
    counts only explicit Success=false. In the application schema only trimmed,
    case-insensitive "true"/"false" values count as known; numeric/text codes
    never stand in for Success. items are sums of ItemCount, not exact
    invocation totals; a missing/nonpositive weight makes its subtotal unknown.
    sampled_rows counts observed weights >1, not proof of complete ingestion.
    p95_ms is Kusto's unweighted approximate p95 of duration_rows finite,
    nonnegative retained request durations. An absent/unsupported duration
    leaves these rows counted, with no measured latency. Class counts are retained rows;
    timeout matches a fixed exception-type allowlist, not a timed-out run.
    Only failed HTTP dependency rows with ResultCode exactly "503" qualify as
    http_503_rows. No-code counts require a null/empty ResultCode; neither these
    nor other failures identify a target or cause. Last times are UTC minutes of
    retained TimeGenerated, not proof that failures persisted or runs terminated.
    Request days count retained rows in seven successive UTC 24-hour bins from
    the window start, not timer punctuality. No samples yield null; without an
    explicit failure, unknown Success values preclude a zero in failed_days.
    Correlation is unique only among requests in this exact component/role/window;
    no InvocationId, receipt UUID or Git revision is joined. Empty results do not
    prove inactivity; no signal establishes a business run, its cause or outcome.
    Without advertised permissions, visible tables/workspaces may be RBAC-filtered
    (permission_check=not_reported). Reported partial access discards the group.
    The classic resource/component permission envelope with one backing workspace
    attests only visible aggregates (visible_rows_only), never scope completeness.
    Rejected permission metadata is labeled restricted_or_unverifiable.
    web_apps is separate: an HTTP(S) scheme or a standard HTTP method on an
    instrumented web request establishes protocol. Only an explicit three-digit
    500–599 ResultCode counts as HTTP 5xx, independent of the SDK Success flag.
    """
    if cfg is None:
        return {"status": "not_configured", "functions": {}}
    _ai_validate(
        cfg, None
    )  # The integration checks approved inventory with validate_insights.
    bounds = _ai_window(window)
    functions, web = {}, {}
    for group in [*cfg.get("sources", []), *cfg.get("web_sources", [])]:
        is_web = "site_alias" in group
        aliases = (group["site_alias"],) if is_web else group["functions"]
        target = web if is_web else functions
        context = group.get("context", "resource")
        binding = {"component_id": group["component_id"]}
        if context == "workspace":
            binding["workspace_id"] = group["workspace_id"].lower()
        http = None
        try:
            query = _ai_web_query(group, window) if is_web else _ai_query(group, window)
            body = source.query_insights(binding, query, window)
            http = 200
            if is_web:
                target.update(
                    _ai_decode_web(
                        body,
                        group["site_alias"],
                        http,
                        bounds,
                        group["component_id"],
                        context=context,
                    )
                )
            else:
                target.update(
                    _ai_decode(
                        body,
                        aliases,
                        http,
                        bounds,
                        group["component_id"],
                        context=context,
                    )
                )
        except EvidenceGap as exc:
            if type(exc.http) is int and 100 <= exc.http <= 599:
                http = exc.http
            reason = exc.args[0] if exc.args else None
            status = {
                206: "partial_result",
                400: "query_rejected",
                401: "identity",
                403: "denied",
                404: "not_found",
                408: "source_timeout",
                413: "too_large",
                429: "throttled",
                504: "source_timeout",
            }.get(
                http,
                reason
                if isinstance(reason, str) and reason in _AI_GAPS
                else "unavailable",
            )
            blank = _ai_web_blank if is_web else _ai_blank
            check = (
                "restricted_or_unverifiable"
                if isinstance(exc, _AiPermissionGap)
                else "not_reported"
            )
            target.update({alias: blank(status, http, check) for alias in aliases})
    return _ai_bundle(functions, web)


def demo_insights(allowed_jobs, window=None, web_aliases=()):
    """Fictitious aggregates and UTC minutes inside the supplied window; no transport or HTTP read."""
    aliases = sorted(_ai_allowed(allowed_jobs))
    site_keys = sorted(_ai_allowed(web_aliases))
    if any(not _ai_text(a, r"web-0[1-8]") or a in aliases for a in site_keys):
        raise ValueError("insights: invalid synthetic web site alias")
    if window is None:
        window = {"start": "2026-03-23T00:00:00Z", "end": "2026-03-30T00:00:00Z"}
    bounds = _ai_window(window)
    minute = timedelta(minutes=1)
    (start, _), (end, end_tick) = bounds
    base = start.replace(second=0, microsecond=0)
    first = int((base, 0) < bounds[0])
    span = (end - base - timedelta(microseconds=0 if end_tick else 1)) // minute - first

    def at(percent):
        return (
            stamp(base + (first + span * percent // 100) * minute)
            if span >= 0
            else None
        )

    rows = []

    def add(alias, signal, **fields):
        row = {
            **dict.fromkeys(_AI_COUNTS, 0),
            "Alias": alias,
            "Signal": signal,
            "P95Ms": None,
            "LastFailureUtc": None,
            "LastHttp503Utc": None,
            "LastExceptionUtc": None,
            **dict.fromkeys(_AI_DAY_PREDICATES, "[0,0,0,0,0,0,0]"),
            **fields,
        }
        rows.append([row[k] for k in _AI_COLUMNS])

    for i, alias in enumerate(aliases):
        if i % 3 == 2:
            continue
        n = 4 + i
        counts, failures = [0] * 7, [0] * 7
        for percent, count in ((10, n - 2), (45, 1), (80, 1)):
            when = at(percent)
            day = _ai_elapsed((utc(when), 0), bounds[0]) // _AI_TICKS_DAY if when else 0
            counts[day] += count
            if when and percent == 80:
                failures[day] = 1
        add(
            alias,
            "requests",
            Rows=n,
            KnownItems=n + 2,
            SampledRows=1,
            FailedRows=int(span >= 0),
            KnownFailedItems=int(span >= 0),
            FailedNoCodeRows=int(span >= 0 and i % 3 == 1),
            LastFailureUtc=at(80),
            DurationRows=n,
            P95Ms=150.0 + i,
            CorrelatableRows=n - 1,
            DayRows=json.dumps(counts),
            DayFailed=json.dumps(failures),
        )
        if span < 0:
            continue
        if i % 3 == 0:
            add(
                alias,
                "exceptions",
                Rows=2,
                KnownItems=2,
                TimeoutRows=1,
                LastExceptionUtc=at(72),
            )
            add(
                alias,
                "dependencies",
                Rows=5,
                KnownItems=5,
                FailedRows=2,
                KnownFailedItems=2,
                HttpRows=3,
                SqlRows=1,
                FailedHttpRows=2,
                Http503Rows=1,
                FailedNoCodeRows=1,
                HttpFailedNoCodeRows=1,
                LastHttp503Utc=at(65),
                LastFailureUtc=at(75),
            )
        else:
            add(
                alias,
                "dependencies",
                Rows=2,
                KnownItems=2,
                HttpRows=2,
                FailedHttpRows=1,
                FailedRows=1,
                KnownFailedItems=1,
                FailedNoCodeRows=1,
                HttpFailedNoCodeRows=1,
                LastFailureUtc=at(50),
            )

    def body(schema, cells):
        return {
            "tables": [
                {
                    "name": "PrimaryResult",
                    "columns": [{"name": k, "type": t} for k, t in schema.items()],
                    "rows": cells,
                }
            ]
        }

    web = {}
    for alias in site_keys:
        when = at(60)
        day = _ai_elapsed((utc(when), 0), bounds[0]) // _AI_TICKS_DAY if when else 0
        days, errors = [5] + [0] * 6, [0] * 7
        days[day] += 2
        errors[day] = int(when is not None)
        row = {
            "Alias": alias,
            "Rows": 7,
            "KnownItems": 9,
            "SampledRows": 1,
            "UnknownWeightRows": 0,
            "Http5xxRows": errors[day],
            "UnknownCodeRows": 1,
            "DurationRows": 6,
            "P95Ms": 122.0,
            "LastHttp5xxUtc": when,
            "DayRows": json.dumps(days),
            "DayFailed": json.dumps(errors),
            "DayUnknown": "[1,0,0,0,0,0,0]",
        }
        web.update(
            _ai_decode_web(
                body(_AI_WEB_COLUMNS, [[row[k] for k in _AI_WEB_COLUMNS]]),
                alias,
                None,
                bounds,
            )
        )
    return _ai_bundle(_ai_decode(body(_AI_COLUMNS, rows), aliases, None, bounds), web)
