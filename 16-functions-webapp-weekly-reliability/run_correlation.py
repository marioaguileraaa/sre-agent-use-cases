"""Opt-in correlation of observed runs, never a ledger, deployment lookup or diagnosis.

The local five-key configuration is the operator's attestation: the marker is
authorized, the registered symbols were reviewed at the deployed Functions SHA,
and the dependency alias and Web App SHA were independently verified. Do not
derive any of this configuration from telemetry, a repository HEAD or a URL.
`insights` is the primary inventory already authorized by the caller.

Wire contract: RUN_CORRELATION plus one space and a flat JSON object, at most
2,048 characters of JSON. Only the seven sre.* marker keys below are recognized.
START has no terminal meaning; its outcome may be absent/empty. FINAL requires
an explicit outcome from durable.OUTCOMES. A dependency names the Web App only
with private_tls=true, the exact web_revision and a compatible HTTP response:
state `ok` for 200, `failed` for any other status. A 503 additionally requires
Success=false. State `timeout` after TLS has no web_revision. Its no-recorded-
status subset requires both a missing HTTP status attribute and a native empty
or "0" code: this is not proof the peer never responded. State `unconfirmed`
does not identify a peer. Ordinary auxiliary properties are never exported.

The component endpoint is the boundary for classic requests/traces/dependencies;
its marker must also match customDimensions['InvocationId']. Explicit workspace
context uses App* tables and _ResourceId. On any row a conflicting native
InvocationId vetoes both identities. No query is retried in another dialect.
"""

import json
import re

from durable import OUTCOMES, SAFE_KEY, EvidenceGap, nat
from insights_evidence import _AI_COMPONENT, _AI_GAPS, _ai_literals, _ai_minute, _ai_primary, _ai_text, _ai_validate, _ai_window


_RC_BASE = ("sre.invocation_id", "sre.run_id", "sre.alias", "sre.function", "sre.source_revision")
_RC_ZERO_GUID = "-".join("0"*n for n in (8,4,4,4,12))
_RC_MARK = (*_RC_BASE, "sre.stage", "sre.outcome")
_RC_DEP = (*_RC_BASE, "sre.dependency", "sre.state", "sre.private_tls")
_RC_TABLES = frozenset({"apprequests", "apptraces", "appdependencies"})
_RC_FINAL = {value: "Final" + value.title() for value in OUTCOMES}
_RC_COLUMNS = {
    "Alias": "string",
    **dict.fromkeys(("Runs", "Starts", "Finals", *_RC_FINAL.values(),
                     "ResponseRuns", "Http503Runs", "DeadlineRuns", "NoStatusDeadlineRuns"), "long"),
    **dict.fromkeys(("LastFinalUtc", "LastResponseUtc", "LastHttp503Utc", "LastDeadlineUtc"), "datetime"),
}


def _rc_group(cfg, insights):
    if not isinstance(cfg, dict) or set(cfg) != {
        "component_id", "deployed_revision", "web_revision", "dependency_alias", "functions"
    }:
        raise ValueError("run_correlation: expected only the approved component, two revisions, dependency alias and functions")
    if not all(_ai_text(sha, r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})") and sha.strip("0")
               for sha in (cfg["deployed_revision"], cfg["web_revision"])):
        raise ValueError("run_correlation: full non-null deployed Git object IDs required")
    if not _ai_text(cfg["dependency_alias"], SAFE_KEY) or not _ai_text(cfg["component_id"], _AI_COMPONENT, re.IGNORECASE):
        raise ValueError("run_correlation: invalid dependency alias or component")
    _ai_validate(insights, None)
    groups = [g for g in insights.get("sources", []) if g["component_id"].lower() == cfg["component_id"].lower()]
    if len(groups) != 1:
        raise ValueError("run_correlation: expected exactly one matching primary Functions source")
    group, functions = groups[0], cfg["functions"]
    if not isinstance(functions, dict) or not 1 <= len(functions) <= len(group["functions"]):
        raise ValueError("run_correlation: empty or oversized function mapping")
    for alias, b in functions.items():
        primary = group["functions"].get(alias)
        if (primary is None or not isinstance(b, dict) or set(b) not in ({"symbol"}, {"symbol", "job_value"})
                or not _ai_text(b["symbol"], r"[A-Za-z][A-Za-z0-9_-]{0,126}")
                or b["symbol"] != primary["operation"]
                or ("job_value" in b and ("job_value" not in primary or b["job_value"] != primary["job_value"]))):
            raise ValueError("run_correlation: registered symbol and optional job binding must match the primary source")
    return group


def validate_run_correlation(cfg, insights):
    """None disables the lane. A primary job_value is always enforced, even if not repeated here."""
    if cfg is not None:
        _rc_group(cfg, insights)
    return cfg


def _rc_anti_variants(facts, *keys):
    # Input has one row per distinct tuple; unlike dcount this is an exact veto.
    return "\n".join(f"| join kind=leftanti ({facts} | summarize Variants=count() by {k}"
                     f" | where Variants > 1 | project {k}) on {k}" for k in keys)


def _rc_views(group, window):
    workspace = group.get("context") == "workspace"
    views = _ai_literals(group, window)
    for logical, table, extra in (
        ("HostInput", "requests", ()),
        ("MarkerInput", "traces", (("Message", "message"),)),
        ("DepInput", "dependencies", (("Id", "column_ifexists('id', '')"), ("DependencyType", "['type']"),
                                       ("Success", "case(success =~ 'true', true, success =~ 'false', false, bool(null))"),
                                       ("ResultCode", "resultCode"))),
    ):
        fields = (("TimeGenerated", "timestamp"), ("OperationId", "operation_Id"),
                  ("OperationName", "operation_Name"), ("Properties", "customDimensions"), *extra)
        if workspace:
            table = "App" + table.title()
            scope = ("TimeGenerated >= windowStart and TimeGenerated < windowEnd\n"
                     "    | where _ResourceId =~ componentId and AppRoleName == emitterRole")
        else:
            scope = ("timestamp >= windowStart and timestamp < windowEnd\n"
                     "    | where cloud_RoleName == emitterRole")
        columns = ", ".join(("Id=column_ifexists('Id', '')" if a == "Id" else a)
                            if workspace else f"{a}={b}" for a, b in fields)
        views += f"\nlet {logical} = {table}\n    | where {scope}\n    | project {columns};"
    return views


def _rc_query(cfg, group, window):
    cases = []
    for alias in sorted(cfg["functions"]):
        primary = group["functions"][alias]
        condition = f"Symbol == '{primary['operation']}'"
        if "job_value" in primary:
            condition += f" and JobTag == '{primary['job_value']}'"
        cases.append(f"{condition}, '{alias}'")
    mapping = ",\n        ".join(cases)
    outcome_counts = ",\n    ".join(f"{key}=countif(Terminal == '{value}')" for value, key in _RC_FINAL.items())
    # Never filter to an expected revision, tuple or terminal value before
    # constructing the conflict sets: a contradictory row is itself evidence.
    native_marker = "true" if group.get("context") != "workspace" else "NativePresent"
    return f"""{_rc_views(group, window)}
let sourceRevision = '{cfg["deployed_revision"]}';
let webRevision = '{cfg["web_revision"]}';
let dependencyAlias = '{cfg["dependency_alias"]}';
let identityKeys = dynamic({json.dumps(_RC_BASE)});
let markerKeys = dynamic({json.dumps(_RC_MARK)});
let depKeys = dynamic({json.dumps(_RC_DEP)});
let outcomes = dynamic({json.dumps(OUTCOMES)});
let guidPattern = @'^(?:[0-9A-Fa-f]{{32}}|[0-9A-Fa-f]{{8}}(?:-[0-9A-Fa-f]{{4}}){{3}}-[0-9A-Fa-f]{{12}})$';
let guidKey = (v:string) {{
    iff(strlen(v) in (32,36) and v matches regex guidPattern and v !in ('00000000000000000000000000000000','{_RC_ZERO_GUID}'),
        tolower(replace_string(v, '-', '')), '')
}};
let operationKey = (v:string) {{
    case(v matches regex guidPattern, guidKey(v), v matches regex @'^[A-Za-z0-9_|.:+-]{{1,128}}$', strcat('opaque:', v), '')
}};
let prop = (b:dynamic, k:string) {{ iff(gettype(b[k]) == 'string', tostring(b[k]), '') }};
let idProp = (b:dynamic, k:string) {{ iff(gettype(b[k]) in ('guid', 'string'), guidKey(tostring(b[k])), '') }};
let Hosts = materialize(
    HostInput
    | where tostring(Properties['Category']) == 'Host.Results'
    | project Inv=idProp(Properties, 'InvocationId'), Op=operationKey(OperationId), Symbol=OperationName, JobTag=prop(Properties,'jobKey')
    | extend Alias=case(
        {mapping}, '')
    | distinct Inv, Op, Symbol, Alias
);
let Owners = Hosts
{_rc_anti_variants("Hosts", "Inv", "Op")}
| where isnotempty(Inv) and isnotempty(Op) and isnotempty(Alias);
let Markers =
    MarkerInput
    | where Message startswith_cs 'RUN_CORRELATION '
    | project Op=operationKey(OperationId), OpName=OperationName, At=TimeGenerated,
              NativeInv=idProp(Properties,'InvocationId'), NativePresent=coalesce(set_has_element(bag_keys(Properties),'InvocationId'),false),
              Raw=substring(Message, strlen('RUN_CORRELATION '), 2049)
    | extend B=parse_json(Raw)
    | extend Keys=bag_keys(B), Stage=prop(B,'sre.stage'), Outcome=prop(B,'sre.outcome'), Symbol=prop(B,'sre.function')
    | extend Good=gettype(B) == 'dictionary' and strlen(Raw) <= 2048
                 and array_length(set_difference(identityKeys, Keys)) == 0
                 and array_length(set_difference(Keys, markerKeys)) == 0 and countof(Raw, ':') == array_length(Keys)
                 and (isempty(OpName) or OpName == Symbol)
                 and ((Stage == 'START' and (not(set_has_element(Keys,'sre.outcome')) or
                         (gettype(B['sre.outcome']) == 'string' and (isempty(Outcome) or Outcome matches regex @'^[A-Za-z][A-Za-z0-9_-]{{0,30}}$'))))
                      or (Stage == 'FINAL' and set_has_element(outcomes, Outcome)))
    | project Run=idProp(B,'sre.run_id'), ClaimedInv=idProp(B,'sre.invocation_id'), NativeInv, NeedNative={native_marker}, Op, Alias=prop(B,'sre.alias'),
              Symbol, Rev=prop(B,'sre.source_revision'), Good, Stage, Outcome, At, Response=false, Http503=false, Deadline=false, NoStatusDeadline=false;
let Instrumented = materialize(
    DepInput
    | extend Keys=bag_keys(Properties)
    | where array_length(set_intersect(Keys, depKeys)) > 0 or set_has_element(Keys,'sre.web_revision')
    | extend Label=prop(Properties,'sre.dependency'), State=prop(Properties,'sre.state'), PeerRev=prop(Properties,'sre.web_revision'),
             HasPeer=set_has_element(Keys,'sre.web_revision'), Symbol=prop(Properties,'sre.function'), Tls=tostring(Properties['sre.private_tls']),
             HasHttpAttr=set_has_element(Keys,'http.response.status_code'), Attr=Properties['http.response.status_code']
    | extend Targeted=Label == dependencyAlias, ResponseCode=ResultCode matches regex @'^[1-5][0-9]{{2}}$',
             AttrCode=iff(gettype(Attr) in ('string','long','int'), tostring(Attr), '')
    | extend Good=array_length(set_difference(identityKeys, Keys)) == 0 and isnotempty(Label)
                 and (isempty(OperationName) or OperationName == Symbol)
                 and (not(Targeted) or (array_length(set_difference(depKeys, Keys)) == 0 and (not(HasPeer) or PeerRev == webRevision)
                      and Tls in ('true','false') and State in ('ok','failed','timeout','unconfirmed'))),
             Response=Targeted and DependencyType =~ 'HTTP' and Tls == 'true' and PeerRev == webRevision
                      and ResponseCode and (not(HasHttpAttr) or AttrCode == ResultCode) and isnotnull(Success)
                      and ((State == 'ok' and ResultCode == '200') or (State == 'failed' and ResultCode != '200'))
                      and (ResultCode != '503' or Success == false),
             Deadline=Targeted and DependencyType =~ 'HTTP' and State == 'timeout' and Tls == 'true' and not(HasPeer)
    | project Run=idProp(Properties,'sre.run_id'), ClaimedInv=idProp(Properties,'sre.invocation_id'), Op=operationKey(OperationId),
              NativeInv=idProp(Properties,'InvocationId'), NeedNative=set_has_element(Keys,'InvocationId'),
              Alias=prop(Properties,'sre.alias'), Symbol, Rev=prop(Properties,'sre.source_revision'), Good, Targeted,
              Span=Id, State, PeerRev, Tls, ResultCode, HasHttpAttr, AttrCode, Success, At=TimeGenerated, Response, Deadline,
              NoStatusDeadline=Deadline and (isempty(ResultCode) or ResultCode == '0') and not(HasHttpAttr),
              Http503=Response and Success == false and ResultCode == '503'
);
let SpanConflicts = Instrumented
    | where Targeted
    | distinct Op, Span, State, PeerRev, Tls, ResultCode, HasHttpAttr, AttrCode, Success
    | summarize Variants=count() by Op, Span
    | where Variants > 1 | project Op;
let Tuples = materialize(
    union Markers, (Instrumented | project Run, ClaimedInv, NativeInv, NeedNative, Op, Alias, Symbol, Rev, Good, Stage='', Outcome='', At, Response, Http503, Deadline, NoStatusDeadline)
    | extend Agrees=not(NeedNative) or (isnotempty(NativeInv) and ClaimedInv == NativeInv),
             Invs=iff(isnotempty(NativeInv) and NativeInv != ClaimedInv, pack_array(ClaimedInv, NativeInv), pack_array(ClaimedInv))
    | mv-expand Inv=Invs to typeof(string)
    | summarize Bad=countif(not(coalesce(Good and Agrees,false))), Starts=countif(Stage == 'START'),
                Outcomes=make_set_if(Outcome, Stage == 'FINAL', 2), FinalAt=maxif(At, Stage == 'FINAL'),
                ResponseAt=maxif(At, Response), Http503At=maxif(At, Http503), DeadlineAt=maxif(At, Deadline), NoStatus=countif(NoStatusDeadline)
              by Run, Inv, Op, Alias, Symbol, Rev
);
Tuples
{_rc_anti_variants("Tuples", "Run", "Inv", "Op")}
| join kind=leftanti SpanConflicts on Op
| where Bad == 0 and isnotempty(Run) and isnotempty(Inv) and isnotempty(Op) and Rev == sourceRevision
        and array_length(Outcomes) <= 1 and (Starts > 0 or isnotnull(FinalAt))
| join kind=inner Owners on Inv, Op, Alias, Symbol
| extend Terminal=tostring(Outcomes[0])
| summarize Runs=count(), Starts=countif(Starts > 0), Finals=countif(isnotnull(FinalAt)),
    {outcome_counts},
    ResponseRuns=countif(isnotnull(ResponseAt)), Http503Runs=countif(isnotnull(Http503At)), DeadlineRuns=countif(isnotnull(DeadlineAt)), NoStatusDeadlineRuns=countif(NoStatus > 0),
    LastFinalUtc=max(FinalAt), LastResponseUtc=max(ResponseAt), LastHttp503Utc=max(Http503At), LastDeadlineUtc=max(DeadlineAt)
  by Alias
| extend LastFinalUtc=bin(LastFinalUtc,1m), LastResponseUtc=bin(LastResponseUtc,1m),
         LastHttp503Utc=bin(LastHttp503Utc,1m), LastDeadlineUtc=bin(LastDeadlineUtc,1m)
| project {", ".join(_RC_COLUMNS)}"""


def _rc_blank(status):
    return dict.fromkeys(("confirmed_runs", "confirmed_trace_markers", "final_outcomes",
                          "last_final_utc", "web_app", "client_deadline")) | {"status": status}


def _rc_item(row, alias, bounds):
    if not all(nat(row[k]) for k, kind in _RC_COLUMNS.items() if kind == "long"):
        raise EvidenceGap("invalid")
    runs, starts, finals = row["Runs"], row["Starts"], row["Finals"]
    responses, http503, deadlines = row["ResponseRuns"], row["Http503Runs"], row["DeadlineRuns"]
    no_status = row["NoStatusDeadlineRuns"]
    outcomes = {value: row[k] for value, k in _RC_FINAL.items()}
    if not (0 < runs and max(starts, finals) <= runs <= starts + finals <= 2**53 - 1
            and sum(outcomes.values()) == finals and http503 <= responses <= runs and no_status <= deadlines <= runs):
        raise EvidenceGap("invalid")
    # A minute labels a bin, not the event time. The first bin can straddle
    # start; the underlying TimeGenerated predicates still use the exact ticks.
    (start, _), end = bounds
    minute_bounds = ((start.replace(second=0, microsecond=0), 0), end)
    last_final, last_response, last_503, last_deadline = (
        _ai_minute(row[k], n, minute_bounds) for k, n in (
            ("LastFinalUtc", finals), ("LastResponseUtc", responses),
            ("LastHttp503Utc", http503), ("LastDeadlineUtc", deadlines))
    )
    if last_503 and last_503 > last_response:
        raise EvidenceGap("invalid")
    return {
        "status": "ok", "confirmed_runs": runs, "confirmed_trace_markers": starts + finals,
        "final_outcomes": outcomes if finals else None, "last_final_utc": last_final,
        "web_app": {"dependency_alias": alias, "response_runs": responses, "http_503_runs": http503,
                    "last_response_utc": last_response, "last_http_503_utc": last_503} if responses else None,
        "client_deadline": {"runs": deadlines, "without_recorded_http_status_runs": no_status,
                            "last_utc": last_deadline} if deadlines else None,
    }


def _rc_gap(exc):
    reason = exc.args[0] if exc.args else None
    return {206: "partial_result", 400: "query_rejected", 401: "identity", 403: "denied", 404: "not_found",
            408: "source_timeout", 413: "too_large", 429: "throttled", 504: "source_timeout"}.get(
                exc.http if type(exc.http) is int else None,
                reason if isinstance(reason, str) and reason in _AI_GAPS else "unavailable")


def collect_run_correlation(cfg, insights, window, source):
    """One aggregate-only read, no fallback. Unreported/partial permissions cannot verify uniqueness.

    Counts are observed distinct runs, not call attempts or extrapolated totals.
    Trace markers count at most one START and one FINAL per accepted run. Only
    web_app != None authorizes the peer label. A run can have both a verified
    response and a client deadline on different calls; neither proves a cause.
    empty means no qualifying unambiguous tuple, not no activity. All uniqueness
    checks are local to retained records in the authorized component/role/window.
    """
    if cfg is None:
        return {"status": "not_configured", "functions": {}}
    group, bounds = _rc_group(cfg, insights), _ai_window(window)
    binding = {"component_id": group["component_id"]}
    if group.get("context") == "workspace":
        binding["workspace_id"] = group["workspace_id"].lower()
    query = _rc_query(cfg, group, window)
    aliases = cfg["functions"]
    try:
        body = source.query_insights(binding, query, window)
        permission, rows = _ai_primary(body, binding["component_id"], _RC_COLUMNS, len(aliases), _RC_TABLES)
        if permission != "scope_checked":
            raise EvidenceGap("partial_result")
        functions = {a: _rc_blank("empty") for a in aliases}
        for row in rows:
            a = row["Alias"]
            if not isinstance(a, str) or a not in aliases or functions[a]["status"] != "empty":
                raise EvidenceGap("invalid")
            functions[a] = _rc_item(row, cfg["dependency_alias"], bounds)
        return {"status": "ok" if rows else "empty", "functions": functions}
    except EvidenceGap as exc:
        status = _rc_gap(exc)
        return {"status": status, "functions": {a: _rc_blank(status) for a in aliases}}
