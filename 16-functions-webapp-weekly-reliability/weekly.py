"""Read-only weekly reliability review with separately scoped telemetry, receipts and code evidence."""

import errno
import hashlib
import json
import re
import socket
import ssl
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import formatdate
from html import escape
from pathlib import Path
from uuid import UUID

from code_context import agent_code_receipt, validate_repository_access
from durable import (
    CHUNK_BYTES,
    EvidenceGap,
    chunk_suffix,
    collect_ledger,
    ledger_config,
    slots,
    stamp,
    utc,
    validate_jobs,
)
from insights_evidence import collect_insights, validate_insights
from insights_example import SAMPLE_WINDOW, EMPTY_WINDOW, CODE_REPOSITORY, ALIASES, citation_items, sample_telemetry
from run_correlation import collect_run_correlation, validate_run_correlation

CONFIG = None
BRAND = {"name": "", "accent": "#2c605a", "lang": "en", "logo": ""}
TEMPLATE = None
DURABLE_TEMPLATE = None
GUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
RID = rf"/subscriptions/{GUID}/resourceGroups/[a-zA-Z0-9_.()-]{{1,90}}/providers/"
COMPONENT_RID = RID + r"Microsoft\.Insights/components/[a-zA-Z0-9][a-zA-Z0-9_.()-]{0,254}"
ARM = "https://management.azure.com"
LOGS_AUDIENCE = "https://api.loganalytics.io"
LOGS_ENDPOINT = "https://api.loganalytics.azure.com"
METRICS = {
    "requests": "Requests",
    "http5xx": "Http5xx",
    "executions": "FunctionExecutionCount",
    "on_demand": "OnDemandFunctionExecutionCount",
    "always_ready": "AlwaysReadyFunctionExecutionCount",
}
EVENT_FIELDS = (
    "PartitionKey,RowKey,AtUtc,Trigger,Mode,SlotUtc,Outcome,ManifestSha256,ActionCount,Complete,EventCount"
)


def validate_config(config):
    if not isinstance(config, dict) or not {"identity", "sites"} <= set(config) <= {
        "identity",
        "sites",
        "ledger",
        "function_keys",
        "inventory",
        "insights",
        "web_dependency_aliases",
        "run_correlation",
        "repository_access",
        "environment",
    }:
        raise ValueError("config: identity, sites and approved source/inventory bindings only")
    if not isinstance(config["identity"], str) or not re.fullmatch(GUID, config["identity"]):
        raise ValueError("config: UAMI client ID")
    if "ledger" in config:
        ledger_config(config["ledger"])
    if "environment" in config and config["environment"] not in ("demonstration", "operational"):
        raise ValueError("config: environment must be demonstration or operational")
    keys = config.get("function_keys", [])
    if (
        not isinstance(keys, list)
        or len(keys) > 24
        or any(not isinstance(k, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", k) for k in keys)
        or len(keys) != len(set(keys))
    ):
        raise ValueError("config: explicit inventory of function aliases")
    stored_jobs = config.get("ledger", {}).get("jobs", [])
    declared_jobs = config.get("inventory", [])
    declared_keys = validate_jobs(declared_jobs) if "inventory" in config else set()
    stored_keys = {j["key"] for j in stored_jobs}
    if declared_keys & stored_keys:
        raise ValueError("config: declare each schedule once, in inventory or ledger.jobs")
    allowed = set(keys) | stored_keys | declared_keys
    if len(allowed) > 24:
        raise ValueError("config: maximum 24 function aliases")
    web_deps = config.get("web_dependency_aliases", [])
    declared = {dep for j in [*stored_jobs, *declared_jobs] for dep in j.get("dependencies", [])}
    if (
        not isinstance(web_deps, list)
        or len(web_deps) > 24
        or any(not isinstance(d, str) or d not in declared for d in web_deps)
        or len(set(web_deps)) != len(web_deps)
    ):
        raise ValueError("config: Web App dependency aliases must already be in the approved job map")
    validate_insights(config.get("insights"), allowed)
    if "repository_access" in config:
        validate_repository_access(config["repository_access"])
    validate_run_correlation(config.get("run_correlation"), config.get("insights"))
    sites = config["sites"]
    if (
        not isinstance(sites, list)
        or len(sites) > 8
        or not (sites or config.get("ledger") or config.get("insights"))
    ):
        raise ValueError(
            "config: up to eight sites, an approved ledger or bound Application Insights required"
        )
    seen = set()
    for site in sites:
        if not isinstance(site, dict) or set(site) != {"kind", "resource_id"}:
            raise ValueError("config: site keys")
        rid = site["resource_id"]
        if (
            site["kind"] not in ("function", "web")
            or not isinstance(rid, str)
            or not re.fullmatch(
                RID + r"Microsoft\.Web/sites/[a-zA-Z0-9-]{2,60}(?:/slots/[a-zA-Z0-9-]{1,60})?",
                rid,
                re.IGNORECASE,
            )
            or rid.lower() in seen
        ):
            raise ValueError("config: unique Microsoft.Web/sites resource ID and kind")
        seen.add(rid.lower())
    web_sites = {f"web-{n + 1:02}" for n in range(sum(s["kind"] == "web" for s in sites))}
    if any(s["site_alias"] not in web_sites for s in (config.get("insights") or {}).get("web_sources", [])):
        raise ValueError("config: each Web App telemetry alias must identify an approved Web App in sites")
    return config


def closed_week(now=None):
    date = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    end = date - timedelta(days=date.weekday())
    return {
        "start": (end - timedelta(days=7)).isoformat() + "T00:00:00Z",
        "end": end.isoformat() + "T00:00:00Z",
    }


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class AzureSource:
    transport = "azure-rest"

    def __init__(self, credential):
        self.credential = credential
        self.opener = urllib.request.build_opener(NoRedirect())
        self.deadline = time.monotonic() + 360

    def token(self, audience):
        from azure.core.exceptions import ClientAuthenticationError, ServiceRequestError
        from azure.identity import CredentialUnavailableError

        try:
            return self.credential.get_token(audience + "/.default").token
        except (ClientAuthenticationError, CredentialUnavailableError, ServiceRequestError):
            raise EvidenceGap("identity") from None

    def read(self, url, storage=False, limit=262144, head=False, *, query_body=None):
        if time.monotonic() >= self.deadline:
            raise EvidenceGap("budget")
        if query_body is not None and (
            storage
            or head
            or not re.fullmatch(
                re.escape(LOGS_ENDPOINT) + r"/v1(?:/workspaces/" + GUID + "|" + COMPONENT_RID + r")/query",
                url,
                re.IGNORECASE,
            )
        ):
            raise ValueError("Invalid logs query target.")
        token = self.token(
            LOGS_AUDIENCE if query_body is not None else "https://storage.azure.com" if storage else ARM
        )
        headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
        body = None
        if query_body is not None:
            headers.update(
                {"Content-Type": "application/json", "Prefer": "include-permissions=true, wait=12"}
            )
            body = json.dumps(query_body, allow_nan=False).encode("utf-8")
        if storage:
            headers.update(
                {
                    "x-ms-version": "2020-12-06",
                    "x-ms-date": formatdate(usegmt=True),
                    "Accept": "application/json;odata=nometadata",
                }
            )
        try:
            with self.opener.open(
                urllib.request.Request(
                    url,
                    data=body,
                    headers=headers,
                    method="POST" if body is not None else "HEAD" if head else "GET",
                ),
                timeout=15,
            ) as response:
                if response.status != 200:
                    raise EvidenceGap("partial_result", response.status)
                if query_body is not None and any(
                    response.headers.get(k) for k in ("x-ms-continuation", "x-ms-partial-error", "Warning")
                ):
                    raise EvidenceGap("partial_result", response.status)
                body = response.read(limit + 1)
                if len(body) > limit:
                    raise EvidenceGap("too_large")
                return body, response.headers
        except urllib.error.HTTPError as ex:
            raise EvidenceGap(
                {
                    400: "query_rejected" if storage or query_body is not None else "metric_rejected",
                    401: "identity",
                    403: "denied",
                    404: "not_found",
                    429: "throttled",
                }.get(ex.code, "unavailable"),
                ex.code,
            ) from None
        except (urllib.error.URLError, OSError) as ex:
            reason = getattr(ex, "reason", ex)
            status = (
                "dns_error"
                if isinstance(reason, socket.gaierror)
                else "tls_error"
                if isinstance(reason, ssl.SSLError)
                else "source_timeout"
                if isinstance(reason, TimeoutError)
                else "unavailable"
            )
            raise EvidenceGap(status) from None

    def query_insights(self, binding, query, window):
        if (
            not isinstance(binding, dict)
            or set(binding) not in ({"component_id"}, {"component_id", "workspace_id"})
            or not isinstance(binding["component_id"], str)
            or not re.fullmatch(COMPONENT_RID, binding["component_id"], re.IGNORECASE)
        ):
            raise ValueError("Invalid Application Insights component binding.")
        if "workspace_id" in binding:
            if not isinstance(binding["workspace_id"], str) or not re.fullmatch(
                GUID, binding["workspace_id"]
            ):
                raise ValueError("Invalid workspace GUID.")
            path = "/workspaces/" + binding["workspace_id"]
        else:
            path = binding["component_id"]
        raw, _ = self.read(
            f"{LOGS_ENDPOINT}/v1{path}/query",
            limit=524288,
            query_body={"query": query, "timespan": window["start"] + "/" + window["end"]},
        )
        return self.document(raw)

    def container_metadata(self, cfg):
        self.read(
            f"https://{cfg['account']}.blob.core.windows.net/{cfg['container']}?restype=container",
            True,
            0,
            head=True,
        )
        return 200

    @staticmethod
    def document(raw):
        try:
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise EvidenceGap("invalid")
            return obj
        except (ValueError, UnicodeError):
            raise EvidenceGap("invalid") from None

    def definitions(self, site):
        namespace = (
            "Microsoft.Web/sites/slots" if "/slots/" in site["resource_id"].lower() else "Microsoft.Web/sites"
        )
        u = (
            ARM
            + site["resource_id"]
            + "/providers/Microsoft.Insights/metricDefinitions?"
            + urllib.parse.urlencode({"api-version": "2018-01-01", "metricnamespace": namespace})
        )
        raw, _ = self.read(u, limit=1048576)
        return metric_capabilities(self.document(raw))

    def metric(self, site, name, window):
        namespace = (
            "Microsoft.Web/sites/slots" if "/slots/" in site["resource_id"].lower() else "Microsoft.Web/sites"
        )
        params = {
            "api-version": "2023-10-01",
            "metricnames": name,
            "metricnamespace": namespace,
            "timespan": window["start"] + "/" + window["end"],
            "interval": "P1D",
            "aggregation": "Total",
            "AutoAdjustTimegrain": "false",
        }
        raw, _ = self.read(
            ARM
            + site["resource_id"]
            + "/providers/Microsoft.Insights/metrics?"
            + urllib.parse.urlencode(params)
        )
        return self.document(raw)

    def events(self, cfg, key, part):
        pk = key + "_" + part
        params = {"$filter": f"PartitionKey eq '{pk}'", "$select": EVENT_FIELDS}
        base = "https://" + cfg["account"] + ".table.core.windows.net/" + cfg["table"] + "()?"
        rows, seen = [], set()
        while True:
            raw, headers = self.read(base + urllib.parse.urlencode(params), True, 2097152)
            page = self.document(raw).get("value")
            if not isinstance(page, list) or any(
                not isinstance(e, dict) or e.get("PartitionKey") != pk for e in page
            ):
                raise EvidenceGap("invalid")
            rows.extend(page)
            np = headers.get("x-ms-continuation-NextPartitionKey")
            nr = headers.get("x-ms-continuation-NextRowKey")
            if not np and not nr:
                return rows
            if len(rows) > 20000 or len(seen) >= 100:
                raise EvidenceGap("too_large")
            if (np, nr) in seen:
                raise EvidenceGap("partial_result")
            seen.add((np, nr))
            for name, val in (("NextPartitionKey", np), ("NextRowKey", nr)):
                if val:
                    params[name] = val
                else:
                    params.pop(name, None)

    def blob(self, cfg, key, part, run):
        url = f"https://{cfg['account']}.blob.core.windows.net/{cfg['container']}/v1/{key}/{part}/{run}.json"
        return self.read(url, True, 8388608)[0]

    def chunk(self, cfg, key, part, run, page):
        suffix = chunk_suffix(key, part, run, page)
        return self.read(
            f"https://{cfg['account']}.blob.core.windows.net/{cfg['container']}/{suffix}", True, CHUNK_BYTES
        )[0]


def metric_lane(data, name, window):
    try:
        if data.get("error"):
            raise EvidenceGap("unavailable")
        (metric,) = data["value"]
        if metric["name"]["value"] != name or metric.get("errorCode", "Success") != "Success":
            raise EvidenceGap("metric_rejected")
        series = metric["timeseries"]
        if not isinstance(series, list) or len(series) > 1:
            raise EvidenceGap("invalid")
        start, end = utc(window["start"]), utc(window["end"])
        days, seen = [None] * 7, set()
        for point in series[0]["data"] if series else []:
            ts = datetime.fromisoformat(point["timeStamp"].replace("Z", "+00:00"))
            if ts.tzinfo is None:
                raise EvidenceGap("invalid")
            ts = ts.astimezone(timezone.utc)
            if not start <= ts < end:
                continue
            i = (ts.date() - start.date()).days
            if ts.time() != datetime.min.time() or i in seen:
                raise EvidenceGap("invalid")
            seen.add(i)
            value = point.get("total")
            if value is not None:
                if type(value) not in (int, float) or not 0 <= value <= 2**53 - 1 or int(value) != value:
                    raise EvidenceGap("invalid")
                days[i] = int(value)
        n = sum(x is not None for x in days)
        return {"status": "ok" if n == 7 else "partial" if n else "empty", "days": days}
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise EvidenceGap("invalid") from None


def metric_capabilities(data):
    if data.get("nextLink") or data.get("error"):
        raise EvidenceGap("partial_result")
    values = data.get("value")
    if not isinstance(values, list):
        raise EvidenceGap("invalid")
    reverse = {name.lower(): key for key, name in METRICS.items()}
    result = {}
    for d in values:
        if (
            not isinstance(d, dict)
            or not isinstance(d.get("name"), dict)
            or not isinstance(d["name"].get("value"), str)
        ):
            raise EvidenceGap("invalid")
        key = reverse.get(d["name"]["value"].lower())
        if key:
            kinds = d.get("supportedAggregationTypes") or [d.get("primaryAggregationType")]
            if not isinstance(kinds, list):
                raise EvidenceGap("invalid")
            result[key] = (
                "ok"
                if any(isinstance(k, str) and k.lower() == "total" for k in kinds)
                else "aggregation_unsupported"
            )
    return result


def platform_lanes(site, window, source, execution_only=False):
    prefix = [] if execution_only else ["requests", "http5xx"]
    try:
        cap = source.definitions(site)
    except EvidenceGap as ex:
        keys = prefix + (["executions"] if site["kind"] == "function" else [])
        return {
            k: {"status": str(ex), "days": [None] * 7, **({"http": ex.http} if ex.http else {})} for k in keys
        }
    keys = list(prefix)
    if site["kind"] == "function":
        keys.extend(
            ["on_demand", "always_ready"]
            if {"on_demand", "always_ready"}.intersection(cap)
            else ["executions"]
        )
    lanes = {}
    for key in keys:
        try:
            status = cap.get(key, "not_offered")
            if status != "ok":
                raise EvidenceGap(status)
            lanes[key] = metric_lane(source.metric(site, METRICS[key], window), METRICS[key], window)
        except EvidenceGap as ex:
            lanes[key] = {"status": str(ex), "days": [None] * 7, **({"http": ex.http} if ex.http else {})}
    return lanes


def declared_inventory(jobs, window):
    result = []
    start = utc(window["start"])
    days = [(start + timedelta(days=i)).date().isoformat() for i in range(7)]
    for job in jobs:
        expected = slots(job, window)
        result.append(
            {
                "key": job["key"],
                "deployment": job.get("deployment", "unknown"),
                "enabled": job.get("enabled"),
                "schedule_kind": job.get("schedule_kind", "unknown"),
                "cron": job.get("cron"),
                "zone": job.get("zone"),
                "expected_dependencies": list(job.get("dependencies", [])),
                "expected": None if expected is None else len(expected),
                "expected_days": [sum(slot[:10] == day for slot in expected) for day in days]
                if expected is not None
                else [None] * 7,
            }
        )
    return result


def collect(
    sites,
    window,
    source,
    ledger=None,
    execution_only=False,
    *,
    insights=None,
    function_keys=(),
    inventory=(),
    durable_only=False,
    web_dependency_aliases=(),
    run_correlation=None,
    environment=None,
    provenance="live",
):
    if execution_only or durable_only:
        snapshot = collect_durable(sites, window, source, ledger if durable_only else None, execution_only, provenance=provenance)
        if durable_only:
            snapshot["durable_only"] = True
        return snapshot
    ai = collect_insights(insights, window, source)
    correlation = collect_run_correlation(run_correlation, insights, window, source)
    # Storage is a separately requested route, even if configured for the same specialist.
    snapshot = collect_durable(sites, window, source, provenance=provenance)
    scope = hashlib.sha256(
        json.dumps(
            [
                sites,
                insights,
                run_correlation,
                sorted(function_keys),
                inventory,
                sorted(web_dependency_aliases),
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()[:12]
    snapshot.update({
        "scope": scope,
        "function_keys": sorted(function_keys),
        "inventory": declared_inventory(inventory, window),
        "web_dependency_aliases": [] if execution_only else sorted(web_dependency_aliases),
        "insights": ai,
        "run_correlation": correlation,
    })
    if environment:
        snapshot["environment"] = environment
    return snapshot


def collect_durable(sites,window,source,ledger=None,execution_only=False,*,provenance="live"):
    counts={"function":0,"web":0}
    apps=[]
    for site in sites:
        kind=site["kind"]
        if execution_only and kind!="function":
            continue
        counts[kind]+=1
        alias=("fn" if kind=="function" else "web")+f"-{counts[kind]:02}"
        lanes=platform_lanes(site,window,source,execution_only)
        apps.append({"alias":alias,"kind":kind,"lanes":lanes})
    scope=hashlib.sha256(json.dumps([sites,ledger],sort_keys=True).encode()).hexdigest()[:12]
    return {"schema_version":2,"source":provenance,"scope":scope,"window":window,"apps":apps,
            "durable":collect_ledger(None if execution_only else ledger,window,source)}



def durable_snapshot(window=None,telemetry=True,*,execution_only=False):
    """Invented seed-catalog workload, using the normal collectors and no Azure clients."""
    window=window or {"start":"2025-02-03T00:00:00Z",
                      "end":"2025-02-06T12:00:00Z" if execution_only else "2025-02-10T00:00:00Z"}
    job={"key":"catalog-refresh","cron":"0 0 6 * * MON-FRI","zone":"UTC","enabled":True,
         "dependencies":["seed-index"],"max_lag_s":45,"warnings_max":0,"expected_parameters":{"limit":40},
         "baseline_keys":["lookback_days"],"output_range":[2,5],"delete_candidates_range":[0,2],
         "applied_deletes_range":[0,0],"action_errors_range":[0,1],"process_errors_range":[0,1]}
    cfg={"account":"seedfixture","table":"SeedReceipts","container":"seed-lists","jobs":[job],"dataset":"synthetic"}
    series={
        "seed-intake":{"Requests":[82,88,85,91,94,58,62],"Http5xx":[0,0,0,0,2,0,0],
                       "OnDemandFunctionExecutionCount":[4,0,9,3,7,0,2],
                       "AlwaysReadyFunctionExecutionCount":[1,0,None,6,0,1,1]},
        "stock-counter":{"Requests":[2,1,2,1,3,1,2],"Http5xx":[0]*7,
                         "FunctionExecutionCount":[34,32,35,None,40,33,38]},
        "catalog-web":{"Requests":[160,170,140,180,190,160,180],"Http5xx":[0,0,1,0,7,1,0]}}
    sites=[{"kind":"web" if k=="catalog-web" else "function","resource_id":k} for k in series]

    class Fixture:
        def __init__(self):
            self.manifests={}

        def definitions(self,site):
            return metric_capabilities({"value":[{"name":{"value":name},"primaryAggregationType":"Total"}
                                                  for name in series[site["resource_id"]]]})

        def metric(self,site,name,w):
            points=[{"timeStamp":stamp(utc(w["start"])+timedelta(days=i)),"total":n}
                    for i,n in enumerate(series[site["resource_id"]][name])]
            return {"value":[{"name":{"value":name},"timeseries":[{"data":points}]}]}

        def events(self,cfg,key,part):
            base=datetime.strptime(part,"%Y%m%d").replace(hour=6,tzinfo=timezone.utc)
            current=part==window["start"][:10].replace("-","")
            previous=part==(utc(window["start"])-timedelta(days=7)).strftime("%Y%m%d")
            runs=([(0,35,90,"success"),(1,10,45,"cancelled"),(1,115,35,"success"),
                   (2,60,180,"timeout"),(3,30,None,None),(5,0,52,"failure")] if current
                  else [(0,12,80,"success"),(1,15,85,"success"),(2,10,90,"success")])
            rows=[]
            for i,(day,delay,duration,status) in enumerate(runs,1):
                run=str(UUID(int=int(part)*100+i))
                slot=base+timedelta(days=day)
                at=slot+timedelta(seconds=delay)
                apply_retry=current and day==1 and status=="success"
                start={"RowKey":"start."+run,"AtUtc":stamp(at),"Mode":"apply" if apply_retry else "dry_run",
                       "Trigger":"manual" if day==5 else "timer"}
                if day!=5:
                    start["SlotUtc"]=stamp(slot)
                rows.append(start)
                if status is None:
                    continue
                names=("elm","ash","alder")
                ref=lambda name: hashlib.sha256(name.encode("ascii")).hexdigest()
                actions=[{"seq":n,"kind":"read","ref":ref(name),"result":"ok"} for n,name in enumerate(names,1)]
                counts={"input":3,"output":3,"warnings":int(status!="success")}
                if status=="timeout":
                    actions[-1]["result"]="failed"
                    for name in ("birch","maple","cherry"):
                        actions.append({"seq":len(actions)+1,"kind":"delete","ref":ref(name),"result":"skipped"})
                    counts["output"]=1
                else:
                    counts["errors"]=2 if status=="cancelled" else 0
                if apply_retry:
                    for name,result in (("maple","ok"),("cherry","skipped")):
                        actions.append({"seq":len(actions)+1,"kind":"delete","ref":ref(name),"result":result})
                lookback=5 if status=="cancelled" or (previous and day in (0,1)) else 2
                body=json.dumps({"v":1,"run":run,"actions":actions,
                    "dependencies":[{"name":"seed-index","state":"timeout" if status=="timeout" else "ok",
                                     "ms":1600 if status=="timeout" else 85}],
                    "parameters":{"dry_run":not apply_retry,"limit":40,"lookback_days":lookback},"counts":counts},
                    separators=(",",":")).encode()
                # The manual run's list has the right length but different bytes than its final receipt.
                self.manifests[run]=body.replace(ref("ash").encode(),ref("birch").encode()) if day==5 else body
                rows.append({"RowKey":"final."+run,"AtUtc":stamp(at+timedelta(seconds=duration)),
                    "Outcome":status,"ManifestSha256":hashlib.sha256(body).hexdigest(),"ActionCount":len(actions)})
            return rows+[{"RowKey":"seal","Complete":True,"EventCount":len(rows)}]

        def blob(self,cfg,key,part,run):
            return self.manifests[run]
    snap=collect_durable(sites,window,Fixture(),cfg if telemetry else None,execution_only,provenance="synthetic")
    if execution_only:
        snap.update(execution_metrics_only=True,provisional=True)
    return snap


def report_key(snap):
    return (
        (
            "metrics"
            if snap.get("execution_metrics_only")
            else "durable"
            if snap.get("durable_only")
            else "preview"
            if snap.get("provisional")
            else "weekly"
        )
        + "-v2-"
        + snap["source"]
        + "-"
        + snap["window"]["start"][:10]
        + "-"
        + snap["scope"]
    )


def demo_snapshot(window=None, telemetry=True, *, with_code=True):
    """AI-first offline example; source anchors point to the immutable teaching app, not an Azure deployment."""
    window = window or (SAMPLE_WINDOW if telemetry else EMPTY_WINDOW)
    function_keys = sorted(ALIASES.values())
    snap = {
        "schema_version": 2, "source": "synthetic", "scope": "seed-insights", "window": window,
        "function_keys": function_keys, "inventory": [], "web_dependency_aliases": [],
        "apps": (durable_snapshot(window, telemetry=False)["apps"] if telemetry else
                 [{"alias":"web-01","kind":"web","lanes":{
                     "requests":{"status":"partial","days":[None,None,None,None,35,28,None]},
                     "http5xx":{"status":"partial","days":[None,None,None,None,0,1,None]}}}]),
        "durable": {"dataset": None, "status": "not_configured", "jobs": []},
        "insights": sample_telemetry(window, telemetry), "run_correlation": {"status": "not_configured", "functions": {}},
    }
    if with_code and telemetry:
        candidates = code_candidates(snap, {})
        items = citation_items(candidates)
        if items:
            revision = hashlib.sha256(render(snap).encode("utf-8")).hexdigest()[:16]
            receipt = json.dumps({"key":report_key(snap), "revision":revision, "items":items})
            _, _, evidence = agent_code_receipt(receipt, CODE_REPOSITORY, [c["alias"] for c in candidates], synthetic=True)
            snap["agent_code"] = {**evidence, "base_revision": revision}
    return snap


def static_summary(snap, lang):
    """Useful evidence even in an HTML previewer that strips or cannot run scripts."""
    messages = {
        "en": ("Read-only summary", "Synthetic example · no live reads", "Live observation", "Function", "Host request rows",
               "Failed host rows", "Failed dependency rows", "Exception rows", "Not observed",
               "Enable JavaScript for the full interactive report, or open the accompanying JSON. The end boundary is exclusive."),
        "es": ("Resumen de solo lectura", "Ejemplo sintético · sin lecturas en vivo", "Observación en vivo", "Función",
               "Solicitudes del host", "Fallos del host", "Dependencias fallidas", "Filas de excepción", "No observado",
               "Active JavaScript para el informe interactivo o abra el JSON adjunto. El límite final queda excluido."),
        "ca": ("Resum de només lectura", "Exemple sintètic · sense lectures en directe", "Observació en directe", "Funció",
               "Sol·licituds del host", "Fallades del host", "Dependències fallides", "Files d’excepció", "No observat",
               "Activeu JavaScript per a l’informe interactiu o obriu el JSON adjunt. El límit final queda exclòs."),
    }
    heading,example,live,alias_label,*labels=messages[lang]
    gap,note=labels[-2:]
    cols=(("requests","rows"),("requests","failed_rows"),("dependencies","failed_rows"),("exceptions","rows"))
    funcs=snap.get("insights",{}).get("functions",{})
    aliases=sorted(set(funcs)|set(snap.get("function_keys",[]))|{j["key"] for j in snap.get("inventory",[])})
    def row(alias):
        x=funcs.get(alias,{})
        values=[(x.get(group) or {}).get(field) if x.get("status")=="ok" else None for group,field in cols]
        return "<tr><th scope=\"row\">"+escape(alias)+"</th>"+"".join("<td>"+(str(n) if type(n) is int else gap)+"</td>" for n in values)+"</tr>"
    w=snap["window"]
    return ("<h2>"+heading+"</h2><p>"+(example if snap["source"]=="synthetic" else live)+" · "+
            escape(w["start"])+" → "+escape(w["end"])+"</p><div class=\"sheet\"><table><thead><tr>"+
            "".join("<th scope=\"col\">"+l+"</th>" for l in [alias_label,*labels[:-2]])+"</tr></thead><tbody>"+
            "".join(row(a) for a in aliases)+"</tbody></table></div><p>"+note+"</p>")


def render(snap, brand=None):
    def safe(obj):
        return json.dumps(obj, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")

    if snap.get("durable_only") or snap.get("execution_metrics_only") or "insights" not in snap:
        template = DURABLE_TEMPLATE if DURABLE_TEMPLATE is not None else Path(__file__).with_name("durable-report.html").read_text(encoding="utf-8")
        style = dict(BRAND if brand is None else brand)
        if not style["name"] and not style["logo"] and style["accent"]=="#2c605a":
            style["accent"]="#245573"
        return template.replace("__REPORT_DATA__", safe(snap)).replace("__REPORT_BRAND__", safe(style))
    template = (
        TEMPLATE
        if TEMPLATE is not None
        else Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    )

    lang = (BRAND if brand is None else brand).get("lang", "en")
    titles = {"ca": "Revisió setmanal de fiabilitat", "es": "Revisión semanal de fiabilidad"}
    if lang not in ("en", *titles):
        lang = "en"
    if lang != "en":
        template = (
            template.replace('<html lang="en">', f'<html lang="{lang}">', 1)
            .replace("<title>Weekly reliability review</title>", f"<title>{titles[lang]}</title>", 1)
            .replace('data-msg="title">Weekly reliability review<', f'data-msg="title">{titles[lang]}<', 1)
            .replace('<option value="en" selected>', '<option value="en">', 1)
            .replace(f'<option value="{lang}">', f'<option value="{lang}" selected>', 1)
        )
    # The report can show observed signals without receiving repository or operation bindings.
    markers = {
        "__STATIC_SUMMARY__": static_summary(snap,lang),
        "__REPORT_DATA__": safe(snap),
        "__REPORT_BRAND__": safe({"lang": lang}),
        "__REPORT_FINDINGS__": safe(code_candidates(snap, {})),
    }
    return re.sub("__STATIC_SUMMARY__|__REPORT_DATA__|__REPORT_BRAND__|__REPORT_FINDINGS__", lambda m: markers[m[0]], template)


def coverage(snap):
    return {
        "window": snap["window"],
        "provisional": bool(snap.get("provisional")),
        "dataset": snap["durable"]["dataset"],
        "environment": snap.get("environment"),
        "durable": snap["durable"]["status"],
        "container_metadata": snap["durable"].get("container", {"status": "not_attempted", "http": None}),
        "reference": snap["durable"].get("reference"),
        "insights": {
            "status": snap.get("insights", {}).get("status", "not_configured"),
            "functions": {
                k: {"status": v["status"], "http": v.get("http")}
                for k, v in snap.get("insights", {}).get("functions", {}).items()
            },
            "web_apps": {
                k: {"status": v["status"], "http": v.get("http")}
                for k, v in snap.get("insights", {}).get("web_apps", {}).items()
            },
        },
        "run_correlation": {"status": snap.get("run_correlation", {}).get("status", "not_configured")},
        "agent_code": {
            "status": ("example_citations" if snap.get("source")=="synthetic" else "reported") if snap.get("agent_code") else "not_received",
            "aliases": sorted(snap.get("agent_code", {}).get("functions", {})),
        },
        "functions": {
            j["key"]: {
                "partition": j["status"],
                "table_read": j["table_read"],
                "table_http": j["table_http"],
                "records_read": j["records_read"],
                "blob_reads": j["blob_reads"],
                "runs": len(j["runs"]) if j["status"] == "verified" or j["runs"] else None,
                "manifests_verified": sum(r["manifest"]["status"] == "verified" for r in j["runs"]),
            }
            for j in snap["durable"]["jobs"]
        },
        "platform": {a["alias"]: {k: v["status"] for k, v in a["lanes"].items()} for a in snap["apps"]},
    }


def write_report(snap, root):
    root = root.resolve(strict=True)
    name = report_key(snap)
    html = render(snap)
    revision = hashlib.sha256(html.encode("utf-8")).hexdigest()[:16]
    dest = root / (name + "-" + revision)
    files = ("report.html", "snapshot.json")
    if dest.is_symlink() or any((dest / f).is_symlink() for f in files):
        raise ValueError("unsafe report directory")
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "new"
        stage.mkdir()
        (stage / files[0]).write_bytes(html.encode("utf-8"))
        (stage / files[1]).write_bytes(json.dumps(snap, indent=2, allow_nan=False).encode("utf-8"))
        try:
            stage.rename(dest)
            reused = False
        except OSError as ex:
            if ex.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not dest.is_dir():
                raise
            previous = json.loads((dest / files[1]).read_text(encoding="utf-8"))
            if (
                previous != snap
                or not (dest / files[0]).is_file()
                or (dest / files[0]).read_bytes() != html.encode("utf-8")
            ):
                raise ValueError("incomplete previous report") from ex
            snap, reused = previous, True
    res = {
        "key": name,
        "revision": revision,
        "source": snap["source"],
        "reused": reused,
        "coverage": coverage(snap),
        "report_path": str(dest / files[0]),
        "snapshot_path": str(dest / files[1]),
    }
    if re.fullmatch(r"/root/sreagent/terminalRoot/tmp/ThreadFiles/" + GUID, root.as_posix(), re.IGNORECASE):
        for key, f in zip(("report_url", "snapshot_url"), files):
            res[key] = "/api/files/tmp/ThreadFiles/" + root.name + "/" + dest.name + "/" + f
    return res


def repository_policy_digest(config):
    return hashlib.sha256(
        json.dumps(config, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def code_candidates(snap, config):
    signals = {}

    def add(alias, name):
        signals.setdefault(alias, set()).add(name)

    for alias, item in snap.get("insights", {}).get("functions", {}).items():
        if item.get("status") != "ok":
            continue
        for lane, field in (
            ("requests", "failed_rows"),
            ("dependencies", "failed_rows"),
            ("exceptions", "rows"),
        ):
            if (item.get(lane) or {}).get(field, 0) > 0:
                add(alias, lane)
    for alias, item in snap.get("run_correlation", {}).get("functions", {}).items():
        if item.get("status") != "ok":
            continue
        if (item.get("web_app") or {}).get("http_503_runs"):
            add(alias, "web_http_503")
        if item.get("client_deadline"):
            add(alias, "client_deadline")
        if any(n for k, n in (item.get("final_outcomes") or {}).items() if k != "success"):
            add(alias, "marked_final")
    for job in snap["durable"]["jobs"]:
        alias = job["key"]
        if job.get("duplicates") or job.get("not_recorded"):
            add(alias, "schedule")
        for r in job["runs"]:
            if r["outcome"] not in ("unknown", "success"):
                add(alias, "final")
            if r.get("timing") == "late" or r.get("integrity") == "missing_final":
                add(alias, "timing")
            if r.get("freshness") == "different_observed" or any(
                c.get("status") in ("above", "below") for c in r.get("controls", {}).values()
            ):
                add(alias, "business_control")
    operations = {
        k: binding["operation"]
        for source in (config.get("insights") or {}).get("sources", [])
        for k, binding in source["functions"].items()
    }
    return [
        {
            "alias": alias,
            "signals": sorted(names),
            **({"operation": operations[alias]} if alias in operations else {}),
        }
        for alias, names in sorted(signals.items())
    ]


def finish_report(snap, root, config):
    result = write_report(snap, root)
    policy = (config or {}).get("repository_access")
    if policy and snap.get("repository_policy_sha256") and not snap.get("agent_code"):
        result["code_lookup"] = {
            "repository": f"https://{policy['host']}/{policy['owner']}/{policy['name']}",
            "roots": policy["roots"],
            "candidates": code_candidates(snap, config),
            "source": "use_the_connected_read_only_repository",
        }
    return result


def enrich_report(raw, operation, root, config):
    policy = config.get("repository_access")
    if not policy:
        raise ValueError("Code access has not been configured for this tool.")
    approved = set(config.get("function_keys", [])) | {
        j["key"] for j in [*config.get("inventory", []), *(config.get("ledger") or {}).get("jobs", [])]
    }
    key, revision, receipt = agent_code_receipt(raw, policy, approved)
    prefix = "preview" if operation == "preview" else "weekly"
    if not re.fullmatch(prefix + r"-v2-live-\d{4}-\d{2}-\d{2}-[a-f0-9]{12}", key) or not re.fullmatch(
        r"[a-f0-9]{16}", revision
    ):
        raise ValueError("Use the key and revision of the first call in this thread and mode.")
    root = root.resolve(strict=True)
    directory = root / (key + "-" + revision)

    def original(name, limit):
        path = directory / name
        if (
            directory.is_symlink()
            or path.is_symlink()
            or not path.is_file()
            or path.resolve(strict=True) != path
        ):
            raise ValueError(
                "First-pass files missing or unsafe. Use the same thread; do not substitute another report."
            )
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("First-pass file exceeds the code-enrichment read limit.")
        return data.decode("utf-8")

    snap = json.loads(original("snapshot.json", 16 * 1024 * 1024))
    html = original("report.html", 32 * 1024 * 1024)
    if (
        snap.get("source") != "live"
        or snap.get("agent_code")
        or report_key(snap) != key
        or snap.get("repository_policy_sha256") != repository_policy_digest(config)
        or hashlib.sha256(html.encode()).hexdigest()[:16] != revision
        or render(snap) != html
    ):
        raise ValueError("First-pass revision, scope or content changed. No sources were queried.")
    if not set(receipt["functions"]) <= {x["alias"] for x in code_candidates(snap, config)}:
        raise ValueError("Code citation is not for a function with an observed finding in this snapshot.")
    for record in receipt["functions"].values():
        for citation in record["citations"]:
            change = citation.get("path_change")
            if change and not (
                utc(snap["window"]["start"]) <= utc(change["at"]) < utc(snap["window"]["end"])
            ):
                raise ValueError(
                    "Cited path change is outside the original telemetry window; omit that change."
                )
    snap["agent_code"] = {**receipt, "base_revision": revision}
    return finish_report(snap, root, config)


def main(operation: str = "report", code_context: str = "") -> dict:
    """Report the closed UTC week, preview the current week, or run the offline self-test."""
    if operation not in (
        "report",
        "preflight",
        "self_test",
        "preview",
        "execution_metrics",
        "report_durable",
    ):
        raise ValueError(
            "operation: report | preflight | self_test | preview | execution_metrics | report_durable"
        )
    if not isinstance(code_context, str):
        raise TypeError("code_context must be a bounded JSON string or empty.")
    if code_context:
        if operation not in ("report", "preview"):
            raise ValueError("Code citations can enrich only report or preview.")
        validate_config(CONFIG)
        return enrich_report(code_context, operation, Path.cwd(), CONFIG)
    if operation == "self_test":
        snap = demo_snapshot()
    else:
        validate_config(CONFIG)
        from azure.identity import ManagedIdentityCredential

        source = AzureSource(ManagedIdentityCredential(client_id=CONFIG["identity"]))
        window = closed_week()
        if operation in ("preview", "execution_metrics"):
            window = {"start": window["end"], "end": stamp(datetime.now(timezone.utc))}
        snap = collect(
            CONFIG["sites"],
            window,
            source,
            CONFIG.get("ledger"),
            execution_only=operation == "execution_metrics",
            insights=CONFIG.get("insights"),
            function_keys=CONFIG.get("function_keys", ()),
            inventory=CONFIG.get("inventory", ()),
            durable_only=operation == "report_durable",
            web_dependency_aliases=CONFIG.get("web_dependency_aliases", ()),
            run_correlation=CONFIG.get("run_correlation"),
            environment=CONFIG.get("environment"),
        )
        if operation in ("preview", "execution_metrics"):
            snap["provisional"] = True
            if operation == "execution_metrics":
                snap["execution_metrics_only"] = True
            for j in snap["durable"]["jobs"]:
                j["not_recorded"] = j["unmatched_slots"] = None
        if operation == "preflight":
            return {"operation": operation, "source": "live", "coverage": coverage(snap)}
        if operation in ("report", "preview") and CONFIG.get("repository_access"):
            snap["repository_policy_sha256"] = repository_policy_digest(CONFIG)
    return finish_report(snap, Path.cwd(), CONFIG if operation != "self_test" else None)
