"""Weekly read-only reliability review. No Application Insights or Log Analytics queries."""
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
from pathlib import Path
from uuid import UUID

from durable import (
    CHUNK_BYTES, ROOT_BYTES, EvidenceGap, chunk_suffix, collect_ledger, ledger_config, stamp, utc,
)

CONFIG = None
BRAND = {"name": "", "accent": "#245573", "lang": "en", "logo": ""}
TEMPLATE = None
GUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
RID = rf"/subscriptions/{GUID}/resourceGroups/[a-zA-Z0-9_.()-]{{1,90}}/providers/"
ARM = "https://management.azure.com"
METRICS = {
    "requests": "Requests", "http5xx": "Http5xx", "executions": "FunctionExecutionCount",
    "on_demand": "OnDemandFunctionExecutionCount", "always_ready": "AlwaysReadyFunctionExecutionCount",
}
EVENT_FIELDS = "PartitionKey,RowKey,AtUtc,Trigger,Mode,SlotUtc,Outcome,ManifestSha256,ActionCount,Complete,EventCount"


def validate_config(config):
    if not isinstance(config,dict) or set(config) not in ({"identity","sites"},{"identity","sites","ledger"}):
        raise ValueError("config: identity, sites, optional ledger")
    if not isinstance(config["identity"],str) or not re.fullmatch(GUID,config["identity"]):
        raise ValueError("config: UAMI client ID")
    if "ledger" in config:
        ledger_config(config["ledger"])
    sites=config["sites"]
    if not isinstance(sites,list) or len(sites)>8 or not (sites or config.get("ledger")):
        raise ValueError("config: up to eight sites or an approved ledger required")
    seen=set()
    for site in sites:
        if not isinstance(site,dict) or set(site)!={"kind","resource_id"}:
            raise ValueError("config: site keys")
        rid=site["resource_id"]
        if (site["kind"] not in ("function","web") or not isinstance(rid,str) or not re.fullmatch(
            RID+r"Microsoft\.Web/sites/[a-zA-Z0-9-]{2,60}(?:/slots/[a-zA-Z0-9-]{1,60})?",rid,re.IGNORECASE) or rid.lower() in seen):
            raise ValueError("config: unique Microsoft.Web/sites resource ID and kind")
        seen.add(rid.lower())
    return config


def closed_week(now=None):
    date=(now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    end=date-timedelta(days=date.weekday())
    return {"start":(end-timedelta(days=7)).isoformat()+"T00:00:00Z","end":end.isoformat()+"T00:00:00Z"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None


class AzureSource:
    transport="azure-rest"

    def __init__(self,credential):
        self.credential=credential
        self.opener=urllib.request.build_opener(NoRedirect())
        self.deadline=time.monotonic()+360

    def token(self,audience):
        from azure.core.exceptions import ClientAuthenticationError, ServiceRequestError
        from azure.identity import CredentialUnavailableError
        try:
            return self.credential.get_token(audience+"/.default").token
        except (ClientAuthenticationError,CredentialUnavailableError,ServiceRequestError):
            raise EvidenceGap("identity") from None

    def read(self,url,storage=False,limit=262144,head=False):
        if time.monotonic()>=self.deadline:
            raise EvidenceGap("budget")
        token=self.token("https://storage.azure.com" if storage else ARM)
        headers={"Authorization":"Bearer "+token,"Accept":"application/json"}
        if storage:
            headers.update({"x-ms-version":"2020-12-06","x-ms-date":formatdate(usegmt=True),
                            "Accept":"application/json;odata=nometadata"})
        try:
            with self.opener.open(urllib.request.Request(url,headers=headers,method="HEAD" if head else "GET"),timeout=15) as response:
                if response.status!=200:
                    raise EvidenceGap("partial_result",response.status)
                body=response.read(limit+1)
                if len(body)>limit:
                    raise EvidenceGap("too_large")
                return body,response.headers
        except urllib.error.HTTPError as ex:
            raise EvidenceGap({400:"query_rejected" if storage else "metric_rejected",401:"identity",403:"denied",
                404:"not_found",429:"throttled"}.get(ex.code,"unavailable"),ex.code) from None
        except (urllib.error.URLError,OSError) as ex:
            reason=getattr(ex,"reason",ex)
            status=("dns_error" if isinstance(reason,socket.gaierror) else "tls_error" if isinstance(reason,ssl.SSLError)
                    else "source_timeout" if isinstance(reason,TimeoutError) else "unavailable")
            raise EvidenceGap(status) from None

    def container_metadata(self,cfg):
        self.read(f"https://{cfg['account']}.blob.core.windows.net/{cfg['container']}?restype=container",True,0,head=True)
        return 200

    @staticmethod
    def document(raw):
        try:
            obj=json.loads(raw)
            if not isinstance(obj,dict):
                raise EvidenceGap("invalid")
            return obj
        except (ValueError,UnicodeError):
            raise EvidenceGap("invalid") from None

    def definitions(self,site):
        namespace="Microsoft.Web/sites/slots" if "/slots/" in site["resource_id"].lower() else "Microsoft.Web/sites"
        u=ARM+site["resource_id"]+"/providers/Microsoft.Insights/metricDefinitions?"+urllib.parse.urlencode(
            {"api-version":"2018-01-01","metricnamespace":namespace})
        raw,_=self.read(u,limit=1048576)
        return metric_capabilities(self.document(raw))

    def metric(self,site,name,window):
        namespace="Microsoft.Web/sites/slots" if "/slots/" in site["resource_id"].lower() else "Microsoft.Web/sites"
        params={"api-version":"2023-10-01","metricnames":name,"metricnamespace":namespace,
                "timespan":window["start"]+"/"+window["end"],"interval":"P1D","aggregation":"Total","AutoAdjustTimegrain":"false"}
        raw,_=self.read(ARM+site["resource_id"]+"/providers/Microsoft.Insights/metrics?"+urllib.parse.urlencode(params))
        return self.document(raw)

    def events(self,cfg,key,part):
        pk=key+"_"+part
        params={"$filter":f"PartitionKey eq '{pk}'","$select":EVENT_FIELDS}
        base="https://"+cfg["account"]+".table.core.windows.net/"+cfg["table"]+"()?"
        rows,seen=[],set()
        while True:
            raw,headers=self.read(base+urllib.parse.urlencode(params),True,2097152)
            page=self.document(raw).get("value")
            if not isinstance(page,list) or any(not isinstance(e,dict) or e.get("PartitionKey")!=pk for e in page):
                raise EvidenceGap("invalid")
            rows.extend(page)
            np=headers.get("x-ms-continuation-NextPartitionKey")
            nr=headers.get("x-ms-continuation-NextRowKey")
            if not np and not nr:
                return rows
            if len(rows)>20000 or len(seen)>=100:
                raise EvidenceGap("too_large")
            if (np,nr) in seen:
                raise EvidenceGap("partial_result")
            seen.add((np,nr))
            for name,val in (("NextPartitionKey",np),("NextRowKey",nr)):
                if val:
                    params[name]=val
                else:
                    params.pop(name,None)

    def blob(self,cfg,key,part,run):
        url=f"https://{cfg['account']}.blob.core.windows.net/{cfg['container']}/v1/{key}/{part}/{run}.json"
        return self.read(url,True,ROOT_BYTES)[0]

    def chunk(self,cfg,key,part,run,page):
        suffix=chunk_suffix(key,part,run,page)
        return self.read(f"https://{cfg['account']}.blob.core.windows.net/{cfg['container']}/{suffix}",True,CHUNK_BYTES)[0]


def metric_lane(data,name,window):
    try:
        if data.get("error"):
            raise EvidenceGap("unavailable")
        metric,=data["value"]
        if metric["name"]["value"]!=name or metric.get("errorCode","Success")!="Success":
            raise EvidenceGap("metric_rejected")
        series=metric["timeseries"]
        if not isinstance(series,list) or len(series)>1:
            raise EvidenceGap("invalid")
        start,end=utc(window["start"]),utc(window["end"])
        days,seen=[None]*7,set()
        for point in (series[0]["data"] if series else []):
            ts=datetime.fromisoformat(point["timeStamp"].replace("Z","+00:00"))
            if ts.tzinfo is None:
                raise EvidenceGap("invalid")
            ts=ts.astimezone(timezone.utc)
            if not start<=ts<end:
                continue
            i=(ts.date()-start.date()).days
            if ts.time()!=datetime.min.time() or i in seen:
                raise EvidenceGap("invalid")
            seen.add(i)
            value=point.get("total")
            if value is not None:
                if type(value) not in (int,float) or not 0<=value<=2**53-1 or int(value)!=value:
                    raise EvidenceGap("invalid")
                days[i]=int(value)
        n=sum(x is not None for x in days)
        return {"status":"ok" if n==7 else "partial" if n else "empty","days":days}
    except (ValueError,KeyError,TypeError,IndexError,AttributeError):
        raise EvidenceGap("invalid") from None


def metric_capabilities(data):
    if data.get("nextLink") or data.get("error"):
        raise EvidenceGap("partial_result")
    values=data.get("value")
    if not isinstance(values,list):
        raise EvidenceGap("invalid")
    reverse={name.lower():key for key,name in METRICS.items()}
    result={}
    for d in values:
        if not isinstance(d,dict) or not isinstance(d.get("name"),dict) or not isinstance(d["name"].get("value"),str):
            raise EvidenceGap("invalid")
        key=reverse.get(d["name"]["value"].lower())
        if key:
            kinds=d.get("supportedAggregationTypes") or [d.get("primaryAggregationType")]
            if not isinstance(kinds,list):
                raise EvidenceGap("invalid")
            result[key]="ok" if any(isinstance(k,str) and k.lower()=="total" for k in kinds) else "aggregation_unsupported"
    return result


def platform_lanes(site,window,source,execution_only=False):
    prefix=[] if execution_only else ["requests","http5xx"]
    try:
        cap=source.definitions(site)
    except EvidenceGap as ex:
        keys=prefix+(["executions"] if site["kind"]=="function" else [])
        return {k:{"status":str(ex),"days":[None]*7,**({"http":ex.http} if ex.http else {})} for k in keys}
    keys=list(prefix)
    if site["kind"]=="function":
        keys.extend(["on_demand","always_ready"] if {"on_demand","always_ready"}.intersection(cap) else ["executions"])
    lanes={}
    for key in keys:
        try:
            status=cap.get(key,"not_offered")
            if status!="ok":
                raise EvidenceGap(status)
            lanes[key]=metric_lane(source.metric(site,METRICS[key],window),METRICS[key],window)
        except EvidenceGap as ex:
            lanes[key]={"status":str(ex),"days":[None]*7,**({"http":ex.http} if ex.http else {})}
    return lanes


def collect(sites,window,source,ledger=None,execution_only=False,*,provenance="live"):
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


def demo_snapshot(window=None,telemetry=True,*,execution_only=False):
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
    snap=collect(sites,window,Fixture(),cfg if telemetry else None,execution_only,provenance="synthetic")
    if execution_only:
        snap.update(execution_metrics_only=True,provisional=True)
    return snap


def report_key(snap):
    return ("metrics" if snap.get("execution_metrics_only") else "preview" if snap.get("provisional") else "weekly")+"-v2-"+snap["source"]+"-"+snap["window"]["start"][:10]+"-"+snap["scope"]


def render(snap,brand=None):
    template=TEMPLATE if TEMPLATE is not None else Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    def safe(obj):
        return json.dumps(obj,ensure_ascii=True,separators=(",",":"),allow_nan=False).replace("<","\\u003c")
    return template.replace("__REPORT_DATA__",safe(snap)).replace("__REPORT_BRAND__",safe(BRAND if brand is None else brand))


def coverage(snap):
    return {"window":snap["window"],"provisional":bool(snap.get("provisional")),"dataset":snap["durable"]["dataset"],"durable":snap["durable"]["status"],
            "container_metadata":snap["durable"].get("container",{"status":"not_attempted","http":None}),
            "reference":snap["durable"].get("reference"),
            "functions":{j["key"]:{"partition":j["status"],"table_read":j["table_read"],"table_http":j["table_http"],
                         "records_read":j["records_read"],"blob_reads":j["blob_reads"],"runs":len(j["runs"]) if j["status"]=="verified" or j["runs"] else None,
                         "manifests_verified":sum(r["manifest"]["status"]=="verified" for r in j["runs"])} for j in snap["durable"]["jobs"]},
            "platform":{a["alias"]:{k:v["status"] for k,v in a["lanes"].items()} for a in snap["apps"]}}


def write_report(snap,root):
    root=root.resolve(strict=True)
    name=report_key(snap)
    revision=hashlib.sha256(json.dumps(snap,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:16]
    dest=root/(name+"-"+revision)
    files=("report.html","snapshot.json")
    if dest.is_symlink() or any((dest/f).is_symlink() for f in files):
        raise ValueError("unsafe report directory")
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage=Path(temp)/"new"; stage.mkdir()
        (stage/files[0]).write_bytes(render(snap).encode("utf-8"))
        (stage/files[1]).write_bytes(json.dumps(snap,indent=2,allow_nan=False).encode("utf-8"))
        try:
            stage.rename(dest)
            reused=False
        except OSError as ex:
            if ex.errno not in (errno.EEXIST,errno.ENOTEMPTY) or not dest.is_dir():
                raise
            previous=json.loads((dest/files[1]).read_text(encoding="utf-8"))
            if (previous!=snap or
                not (dest/files[0]).is_file() or not (dest/files[0]).stat().st_size):
                raise ValueError("incomplete previous report") from ex
            snap,reused=previous,True
    res={"key":name,"revision":revision,"source":snap["source"],"reused":reused,"coverage":coverage(snap),
         "report_path":str(dest/files[0]),"snapshot_path":str(dest/files[1])}
    if re.fullmatch(r"/root/sreagent/terminalRoot/tmp/ThreadFiles/"+GUID,root.as_posix(),re.IGNORECASE):
        for key,f in zip(("report_url","snapshot_url"),files):
            res[key]="/api/files/tmp/ThreadFiles/"+root.name+"/"+dest.name+"/"+f
    return res


def main(operation: str = "report") -> dict:
    """Review the closed week, preview the open week, check execution counters or run the offline example."""
    if operation not in ("report","preflight","self_test","preview","execution_metrics"):
        raise ValueError("operation: report | preflight | self_test | preview | execution_metrics")
    if operation=="self_test":
        snap=demo_snapshot()
    else:
        validate_config(CONFIG)
        from azure.identity import ManagedIdentityCredential
        source=AzureSource(ManagedIdentityCredential(client_id=CONFIG["identity"]))
        window=closed_week()
        if operation in ("preview","execution_metrics"):
            window={"start":window["end"],"end":stamp(datetime.now(timezone.utc))}
        snap=collect(CONFIG["sites"],window,source,CONFIG.get("ledger"),execution_only=operation=="execution_metrics")
        if operation in ("preview","execution_metrics"):
            snap["provisional"]=True
            if operation=="execution_metrics":
                snap["execution_metrics_only"]=True
            for j in snap["durable"]["jobs"]:
                j["not_recorded"]=j["unmatched_slots"]=None
        if operation=="preflight":
            return {"operation":operation,"source":"live","coverage":coverage(snap)}
    return write_report(snap,Path.cwd())
