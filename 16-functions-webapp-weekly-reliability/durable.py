"""Provider-independent reconciliation of append-only run events and safe manifest bytes."""
import hashlib
import itertools
import json
import re
import statistics
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

RUN_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
SAFE_KEY = r"[a-z][a-z0-9-]{0,30}"
ROOT_BYTES = 8 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
CHUNK_ACTIONS = 4096
MAX_CHUNKS = 4096
READ_CHUNK_BUDGET = 64 * 1024 * 1024
SAFE_PARAMETERS = {"dry_run", "limit", "retention_days", "max_delete", "lookback_days"}
RANGE_FIELDS = ("input_range", "output_range", "delete_candidates_range", "applied_deletes_range",
                "action_errors_range", "process_errors_range")
OUTCOMES = ("success", "partial", "failure", "timeout", "interrupted", "cancelled", "unknown")
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
WEEKDAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]


class EvidenceGap(Exception):
    """Finite reason for evidence we cannot verify; never include response bodies."""

    def __init__(self,status,http=None):
        super().__init__(status)
        self.http=http


def utc(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?Z", value):
        raise ValueError("UTC timestamp with Z required")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def stamp(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def nat(value):
    return type(value) is int and 0 <= value <= 2**53-1


def _cron_set(expr, lo, hi, names=()):
    known = {name: lo+i for i,name in enumerate(names)}
    def number(token):
        if token in known:
            return known[token]
        if not re.fullmatch(r"[0-9]{1,3}", token):
            raise ValueError("unsupported NCRONTAB field")
        return int(token)
    values = set()
    for part in expr.upper().split(","):
        base, sep, stride = part.partition("/")
        step = number(stride) if sep else 1
        if base == "*":
            first, last = lo, hi
        else:
            a, dash, b = base.partition("-")
            first = number(a)
            last = number(b) if dash else hi if sep else first
        if not lo <= first <= last <= hi or not 1 <= step <= hi+1:
            raise ValueError("unsupported NCRONTAB range")
        values.update(range(first, last+1, step))
    return sorted(values)


def slots(job, window):
    """None means not safely enumerable. UTC output distinguishes both sides of a DST fold."""
    if job.get("deployment") in ("not_deployed","unknown"):
        return None
    if job.get("enabled") is False or job.get("schedule_kind")=="manual_only":
        return []
    if job.get("enabled") is not True or job.get("schedule_kind")=="unknown":
        return None
    try:
        sec, minute, hour, dom, month, dow = job["cron"].split()
        fields = [_cron_set(sec,0,59),_cron_set(minute,0,59),_cron_set(hour,0,23),
                  _cron_set(dom,1,31),_cron_set(month,1,12,MONTHS),_cron_set(dow,0,6,WEEKDAYS)]
        zone = ZoneInfo(job["zone"])
        start, end = utc(window["start"]), utc(window["end"])
        if "effective_from" in job:
            start=max(start,utc(job["effective_from"]))
        if "effective_until" in job:
            end=min(end,utc(job["effective_until"]))
        if end<=start:
            return []
    except (ValueError, KeyError, TypeError, AttributeError, ZoneInfoNotFoundError):
        return None
    day, last = start.astimezone(zone).date(), (end - timedelta(microseconds=1)).astimezone(zone).date()
    out = set()
    while day <= last:
        if day.day in fields[3] and day.month in fields[4] and (day.weekday()+1)%7 in fields[5]:
            if len(fields[0])*len(fields[1])*len(fields[2]) > 12000:
                return None
            for h,m,s in itertools.product(fields[2], fields[1], fields[0]):
                local = datetime(day.year,day.month,day.day,h,m,s,tzinfo=zone)
                possibilities = sorted({local.replace(fold=f).astimezone(timezone.utc)
                    for f in (0,1) if local.replace(fold=f).astimezone(timezone.utc).astimezone(zone) == local})
                if len(possibilities) == 2:
                    fold = job.get("fold","unknown")
                    if fold not in ("first","second","both"):
                        return None
                    if fold != "both":
                        possibilities = [possibilities[0 if fold=="first" else 1]]
                out.update(stamp(t) for t in possibilities if start <= t < end)
                if len(out)>12000:
                    return None
        day += timedelta(days=1)
    return sorted(out)


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def chunk_suffix(key, part, run, page):
    if (not re.fullmatch(SAFE_KEY,key) or not re.fullmatch(r"\d{8}",part) or not re.fullmatch(RUN_ID,run)
            or not nat(page) or not 1<=page<=MAX_CHUNKS):
        raise ValueError("invalid derived chunk location")
    return f"v2/{key}/{part}/{run}/actions-{page:06d}.json"


def chunk_actions(index, run, count, read_chunk, budget):
    if not nat(budget):
        raise EvidenceGap("invalid")
    chunks = index["chunks"]
    if (not isinstance(chunks,list) or not 1<=len(chunks)<=MAX_CHUNKS
            or not nat(index["action_count"]) or index["action_count"]!=count):
        raise EvidenceGap("count_mismatch")
    pos,total=1,0
    for page,entry in enumerate(chunks,1):
        if (not isinstance(entry,dict) or set(entry)!={"page","first","count","bytes","sha256"}
                or not all(nat(entry[k]) for k in ("page","first","count","bytes"))
                or entry["page"]!=page or entry["first"]!=pos or not 1<=entry["count"]<=CHUNK_ACTIONS
                or not 1<=entry["bytes"]<=CHUNK_BYTES or not re.fullmatch(r"[a-f0-9]{64}",entry["sha256"])):
            raise EvidenceGap("invalid")
        pos+=entry["count"]
        total+=entry["bytes"]
    if pos!=count+1:
        raise EvidenceGap("count_mismatch")
    if total>budget:
        raise EvidenceGap("too_large")
    if read_chunk is None:
        raise EvidenceGap("partial_result")
    for page,entry in enumerate(chunks,1):
        raw=read_chunk(page)
        if not raw or not isinstance(raw,bytes):
            raise EvidenceGap("not_found")
        if len(raw)!=entry["bytes"] or hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
            raise EvidenceGap("digest_mismatch")
        segment=json.loads(raw,object_pairs_hook=unique_fields)
        if (not isinstance(segment,dict) or set(segment)!={"v","run","page","actions"}
                or type(segment["v"]) is not int or segment["v"]!=2 or segment["run"]!=run
                or not nat(segment["page"]) or segment["page"]!=page or not isinstance(segment["actions"],list)):
            raise EvidenceGap("invalid")
        if len(segment["actions"])!=entry["count"]:
            raise EvidenceGap("count_mismatch")
        yield from segment["actions"]


def manifest(raw, run, digest, count, allowed_dependencies, *, read_chunk=None, chunk_budget=READ_CHUNK_BUDGET):
    if not raw or not isinstance(raw,bytes):
        raise EvidenceGap("not_found")
    if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest) or not nat(count):
        raise EvidenceGap("invalid")
    if len(raw)>ROOT_BYTES:
        raise EvidenceGap("too_large")
    if hashlib.sha256(raw).hexdigest()!=digest:
        raise EvidenceGap("digest_mismatch")
    try:
        doc=json.loads(raw,object_pairs_hook=unique_fields)
        if (not isinstance(doc,dict) or type(doc["v"]) is not int or doc["v"] not in (1,2) or doc["run"]!=run):
            raise ValueError("schema")
        required={"v","run","dependencies","parameters","counts"} | ({"actions"} if doc["v"]==1 else {"chunks","action_count"})
        if set(doc)-{"lineage"}!=required:
            raise ValueError("schema")
        if doc["v"]==1:
            actions=doc["actions"]
            if not isinstance(actions,list) or len(actions)!=count:
                raise EvidenceGap("count_mismatch")
        else:
            actions=chunk_actions(doc,run,count,read_chunk,chunk_budget)
        kinds=dict.fromkeys(("read","write","delete","skip"),0)
        results=dict.fromkeys(("ok","failed","skipped"),0)
        complete_deletes=0
        complete_writes=0
        for i,action in enumerate(actions,1):
            if (set(action)!={"seq","kind","ref","result"} or not nat(action["seq"]) or action["seq"]!=i or
                    not re.fullmatch(r"[0-9a-f]{64}",action["ref"]) or action["kind"] not in kinds or action["result"] not in results):
                raise ValueError("action")
            kinds[action["kind"]]+=1
            results[action["result"]]+=1
            complete_deletes+=int(action["kind"]=="delete" and action["result"]=="ok")
            complete_writes+=int(action["kind"]=="write" and action["result"]=="ok")
        params=doc["parameters"]
        counts=doc["counts"]
        if (not {"dry_run","limit"}<=set(params)<=SAFE_PARAMETERS or
            type(params["dry_run"]) is not bool or not all(nat(v) for k,v in params.items() if k!="dry_run")
            or not {"input","output","warnings"}<=set(counts)<={"input","output","warnings","errors"}
            or not all(nat(v) for v in counts.values())):
            raise ValueError("safe parameters and counters")
        if params["dry_run"] and (complete_deletes or complete_writes):
            raise EvidenceGap("mode_mismatch")
        lineage=doc.get("lineage",{})
        if not isinstance(lineage,dict) or set(lineage)-{"produced","consumed"}:
            raise ValueError("lineage")
        for typ,item in lineage.items():
            fields={"as_of_utc","version"} | ({"read_utc"} if typ=="consumed" else set())
            if set(item)!=fields or not re.fullmatch(r"[a-f0-9]{64}",item["version"]):
                raise ValueError("lineage version")
            for k in fields-{"version"}:
                utc(item[k])
        deps=[]
        if not isinstance(doc["dependencies"],list):
            raise TypeError("dependencies")
        for dep in doc["dependencies"]:
            if (set(dep)!={"name","ms","state"} or dep["name"] not in allowed_dependencies or
                dep["state"] not in ("ok","failed","timeout","unknown") or not nat(dep["ms"])):
                raise ValueError("passive dependency")
            deps.append({"name":dep["name"],"state":dep["state"],"ms":dep["ms"]})
        return {"status":"verified",**({"format_version":2,"verified_chunks":len(doc["chunks"])} if doc["v"]==2 else {}),
                "sha256":digest,"count":count,"actions":kinds,"results":results,
                "applied_deletes":0 if params["dry_run"] else complete_deletes,
                "parameters":params,"counts":counts,"dependencies":deps,"lineage":lineage}
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
        raise EvidenceGap("invalid") from None


def run_controls(job, m):
    observed = {
        "input": m["counts"]["input"], "output": m["counts"]["output"], "warnings": m["counts"]["warnings"],
        "delete_candidates": m["actions"]["delete"], "applied_deletes": m["applied_deletes"],
        "action_errors": m["results"]["failed"], "process_errors": m["counts"].get("errors"),
    }
    controls = {}
    for key, value in observed.items():
        bounds = (([0, job["warnings_max"]] if "warnings_max" in job else None)
                  if key == "warnings" else job.get(key + "_range"))
        status = ("not_reported" if value is None else "no_basis" if bounds is None else
                  "below" if value < bounds[0] else "above" if value > bounds[1] else "within")
        controls[key] = {"value": value, "bounds": bounds, "status": status}
    return controls


def assess(job, window, events, read_blob, read_chunk=None):
    expected=slots(job,window)
    groups, seal, valid={},None,True
    for event in events:
        key=event.get("RowKey")
        if key=="seal":
            if seal is not None:
                valid=False
            seal=event
            continue
        match=re.fullmatch(r"(start|final)\.("+RUN_ID+")",key or "")
        if not match:
            valid=False
            continue
        typ,run=match.groups()
        group=groups.setdefault(run,{})
        if typ in group:
            valid=False
            group[typ]=None
        else:
            group[typ]=event
    sealed=bool(valid and seal and seal.get("Complete") is True and nat(seal.get("EventCount"))
                and seal["EventCount"]==len(events)-1)
    runs,occupied,manual,unknown_trigger={}, {}, 0, False
    for run,group in sorted(groups.items()):
        first,last=group.get("start"),group.get("final")
        r={"id":run,"at":None,"end":None,"slot":None,"mode":"unknown","trigger":"unknown","outcome":"unknown",
           "integrity":"verified","duration_ms":None,"start_lag_s":None,"timing":"unknown","parameter_state":"unknown",
           "freshness":"unknown","lookback_gap_s":None,"baseline":None,"volume":"unknown",
           "warning_state":"unknown","controls":{},"manifest":{"status":"missing_final"}}
        runs[run]=r
        try:
            if first:
                at=utc(first["AtUtc"])
                mode,trigger=first["Mode"],first["Trigger"]
                if mode not in ("apply","dry_run") or trigger not in ("timer","manual"):
                    raise ValueError("start")
                anchor=utc(first["SlotUtc"]) if trigger=="timer" else at
                if not utc(window["start"])<=anchor<utc(window["end"]):
                    raise ValueError("wrong partition")
                r.update(at=first["AtUtc"],mode=mode,trigger=trigger)
                if trigger=="manual":
                    manual+=1
                else:
                    r["slot"]=stamp(anchor)
                    occupied[r["slot"]]=occupied.get(r["slot"],0)+1
                    lag=r["start_lag_s"]=round((at-anchor).total_seconds(),3)
                    if "max_lag_s" in job:
                        r["timing"]="late" if lag>job["max_lag_s"] else "early" if lag<0 else "on_time"
            else:
                r["integrity"]="missing_start"
                unknown_trigger=True
            if last:
                end=utc(last["AtUtc"])
                if last["Outcome"] not in OUTCOMES or (first and end<at):
                    raise ValueError("final")
                r.update(end=last["AtUtc"],outcome=last["Outcome"],
                         duration_ms=round((end-at).total_seconds()*1000) if first else None)
                try:
                    m=manifest(read_blob(run),run,last.get("ManifestSha256"),last.get("ActionCount"),job.get("dependencies",[]),
                               read_chunk=(lambda page,run=run:read_chunk(run,page)) if read_chunk else None)
                    if first and (mode=="dry_run")!=m["parameters"]["dry_run"]:
                        raise EvidenceGap("mode_mismatch")
                    r["manifest"]=m
                    r["controls"]=run_controls(job,m)
                    for field,key in (("volume","input"),("warning_state","warnings")):
                        control=r["controls"][key]
                        if control["bounds"] is not None:
                            r[field]="within" if control["status"]=="within" else "outside"
                    if job.get("expected_parameters"):
                        matches=[m["parameters"].get(k)==v if k in m["parameters"] else None
                                 for k,v in job["expected_parameters"].items()]
                        r["parameter_state"]="outside" if False in matches else "unknown" if None in matches else "within"
                except EvidenceGap as ex:
                    r["manifest"]={"status":str(ex)}
                    if ex.http is not None:
                        r["manifest"]["http"]=ex.http
            elif first:
                r["integrity"]="missing_final"
        except (KeyError,ValueError,TypeError):
            r["integrity"]="invalid"
            unknown_trigger=True
    dates=set(expected or [])
    safe_absence=sealed and not unknown_trigger and expected is not None
    days=[stamp(utc(window["start"])+timedelta(days=i))[:10] for i in range(7)]
    return {"key":job["key"],"status":"verified" if sealed else "unsealed","enabled":job.get("enabled"),
            "cron":job.get("cron"),"zone":job.get("zone"),"fold":job.get("fold","unknown"),
            "expected_days":[sum(slot.startswith(day) for slot in dates) for day in days] if expected is not None else [None]*7,
            "deployment":job.get("deployment","deployed"),"schedule_kind":job.get("schedule_kind","timer"),
            "effective_from":job.get("effective_from"),"effective_until":job.get("effective_until"),"lookback_days":job.get("lookback_days"),
            "expected_dependencies":job.get("dependencies",[]),"expected":len(dates) if expected is not None else None,
            "matched":len(dates & occupied.keys()) if expected is not None and (sealed or runs) else None,
            "not_recorded":len(dates-occupied.keys()) if safe_absence else None,"missing":None,
            "unmatched_slots":sorted(dates-occupied.keys()) if safe_absence else None,
            "extra":len(occupied.keys()-dates) if expected is not None and (sealed or runs) else None,
            "duplicates":sum(n-1 for n in occupied.values()) if sealed or runs else None,
            "manual":manual if sealed or runs else None,"runs":list(runs.values())}


def baseline(run,pool,required_parameters=()):
    m=run["manifest"]
    if (run["duration_ms"] is None or run["integrity"]!="verified" or m["status"]!="verified"
            or not set(required_parameters).issubset(m["parameters"])):
        return None
    durations=[p["duration_ms"] for p in pool if p["outcome"]=="success" and p["integrity"]=="verified"
               and p["manifest"]["status"]=="verified" and p["duration_ms"] is not None
               and (p["mode"],p["trigger"],p["manifest"]["parameters"])==
                   (run["mode"],run["trigger"],m["parameters"])]
    if len(durations)<3:
        return None
    median=statistics.median(durations)
    return {"n":len(durations),"median_ms":median,"ratio":round(run["duration_ms"]/median,2) if median>0 else None}


def validate_jobs(jobs):
    """Validate the declared inventory; a storage account is not part of a schedule."""
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= 24:
        raise ValueError("expected one to 24 jobs")
    seen = set()
    for job in jobs:
        if not isinstance(job, dict) or set(job) - {
            "key",
            "cron",
            "zone",
            "enabled",
            "fold",
            "dependencies",
            *RANGE_FIELDS,
            "baseline_keys",
            "deployment",
            "upstream",
            "max_lag_s",
            "lookback_days",
            "expected_parameters",
            "warnings_max",
            "schedule_kind",
            "effective_from",
            "effective_until",
        }:
            raise ValueError("ledger job keys")
        k = job.get("key")
        if not isinstance(k, str) or not re.fullmatch(SAFE_KEY, k) or k in seen:
            raise ValueError("unique safe job key")
        seen.add(k)
        if job.get("schedule_kind", "timer") not in ("timer", "manual_only", "unknown"):
            raise ValueError("schedule_kind")
        for boundary in ("effective_from", "effective_until"):
            if boundary in job:
                utc(job[boundary])
        if (
            "effective_from" in job
            and "effective_until" in job
            and utc(job["effective_from"]) >= utc(job["effective_until"])
        ):
            raise ValueError("empty effective schedule")
        if job.get("deployment", "deployed") not in ("deployed", "not_deployed", "unknown"):
            raise ValueError("deployment")
        for field in ("max_lag_s", "lookback_days", "warnings_max"):
            if field in job and not nat(job[field]):
                raise ValueError("invalid threshold")
        expected = job.get("expected_parameters", {})
        if (
            not isinstance(expected, dict)
            or set(expected) - SAFE_PARAMETERS
            or any(type(v) is not bool if k == "dry_run" else not nat(v) for k, v in expected.items())
        ):
            raise ValueError("expected parameters")
        required = job.get("baseline_keys", [])
        if (
            not isinstance(required, list)
            or not all(isinstance(s, str) and s in SAFE_PARAMETERS for s in required)
            or len(required) != len(set(required))
        ):
            raise ValueError("baseline_keys")
        if job.get("enabled") is not None and type(job["enabled"]) is not bool:
            raise ValueError("enabled: true, false or null")
        if job.get("fold", "unknown") not in ("unknown", "first", "second", "both"):
            raise ValueError("fold")
        for key, pat in (("zone", r"[a-zA-Z0-9_+/-]{1,64}"), ("cron", r"[a-zA-Z0-9 */,?-]{1,100}")):
            if job.get(key) is not None and (
                not isinstance(job[key], str) or not re.fullmatch(pat, job[key])
            ):
                raise ValueError("ledger " + key)
        deps = job.get("dependencies", [])
        if (
            not isinstance(deps, list)
            or len(deps) > 32
            or not all(isinstance(s, str) and re.fullmatch(SAFE_KEY, s) for s in deps)
            or len(set(deps)) != len(deps)
        ):
            raise ValueError("dependency aliases")
        for field in RANGE_FIELDS:
            if field not in job:
                continue
            band = job[field]
            if (
                not isinstance(band, list)
                or len(band) != 2
                or not all(nat(x) for x in band)
                or band[0] > band[1]
            ):
                raise ValueError(field)
    for j in jobs:
        if "upstream" in j and (j["upstream"] not in seen or j["upstream"] == j["key"]):
            raise ValueError("upstream must be a different configured job")
    return seen



def ledger_config(cfg):
    if not isinstance(cfg,dict) or set(cfg)-{"reference"}!={"account","table","container","dataset","jobs"}:
        raise ValueError("ledger keys")
    for k,pat in (("account",r"[a-z0-9]{3,24}"),("table",r"[a-zA-Z][a-zA-Z0-9]{2,62}"),
                  ("container",r"[a-z0-9](?:[a-z0-9]|-(?!-)){1,61}[a-z0-9]")):
        if not isinstance(cfg[k],str) or not re.fullmatch(pat,cfg[k]):
            raise ValueError("ledger "+k)
    if cfg["dataset"]!="operational" or not isinstance(cfg["jobs"],list) or not 1<=len(cfg["jobs"])<=24:
        raise ValueError("ledger dataset / jobs")
    seen=validate_jobs(cfg["jobs"])
    if "reference" in cfg:
        ref=cfg["reference"]
        allowed={j["key"] for j in cfg["jobs"] if j.get("deployment","deployed")=="deployed"}
        if (not isinstance(ref,dict) or set(ref)!={"job","week","run","sha256","count"}
            or not isinstance(ref["job"],str) or ref["job"] not in allowed
            or not isinstance(ref["week"],str) or not re.fullmatch(r"\d{8}",ref["week"])
            or not isinstance(ref["run"],str) or not re.fullmatch(RUN_ID,ref["run"])
            or not isinstance(ref["sha256"],str) or not re.fullmatch(r"[a-f0-9]{64}",ref["sha256"]) or not nat(ref["count"])):
            raise ValueError("one explicit, approved receipt reference for a deployed job required")
    return cfg


def collect_ledger(cfg,window,source):
    if cfg is None:
        return {"dataset":None,"status":"not_configured","jobs":[]}
    jobs=[]; history_by_job={}

    def period(job,w):
        part=w["start"][:10].replace("-","")
        events=source.events(cfg,job["key"],part)
        reads={}
        def blob(run):
            try:
                body=source.blob(cfg,job["key"],part,run)
            except EvidenceGap as ex:
                reads[str(ex)]=reads.get(str(ex),0)+1
                raise
            reads["ok"]=reads.get("ok",0)+1
            return body
        chunk=getattr(source,"chunk",None)
        assessed=assess(job,w,events,blob,(lambda run,page:chunk(cfg,job["key"],part,run,page)) if chunk else None)
        assessed.update(table_read="ok",table_http=200 if getattr(source,"transport",None)=="azure-rest" else None,
                        records_read=len(events),blob_reads=reads)
        return assessed

    for job in cfg["jobs"]:
        try:
            if job.get("deployment")=="not_deployed":
                raise EvidenceGap("not_deployed")
            current=period(job,window)
        except EvidenceGap as ex:
            current=assess(job,window,[],lambda _:None)
            current["status"]=str(ex)
            current.update(table_read=str(ex),table_http=ex.http,records_read=None,blob_reads={})
        pool=[]
        history=0
        history_states={}
        fields=(job.get("cron") or "").split()
        horizon=13 if len(fields)==6 and fields[3]!="*" else 4
        want_history=(current["runs"] or job.get("lookback_days") or job.get("enabled") is True
                      or any(j.get("upstream")==job["key"] for j in cfg["jobs"]))
        if want_history and job.get("deployment","deployed")=="deployed" and current["table_read"]=="ok":
            for n in range(1,horizon+1):
                monday=utc(window["start"])-timedelta(days=7*n)
                w={"start":stamp(monday),"end":stamp(monday+timedelta(days=7))}
                try:
                    previous=period(job,w)
                except EvidenceGap as ex:
                    history_states[str(ex)]=history_states.get(str(ex),0)+1
                    continue
                history_states[previous["status"]]=history_states.get(previous["status"],0)+1
                if previous["status"]=="verified":
                    history+=1
                    pool.extend(previous["runs"])
        history_by_job[job["key"]]=pool
        previous_starts=sorted(utc(r["at"]) for r in pool if r["at"])
        for r in sorted(current["runs"],key=lambda x:x["at"] or ""):
            r["baseline"]=baseline(r,pool,set(job.get("baseline_keys",[])) | set(job.get("expected_parameters",{})))
            if r["at"]:
                at=utc(r["at"])
                if job.get("lookback_days") and previous_starts:
                    prior=[x for x in previous_starts if x<at]
                    if prior:
                        r["lookback_gap_s"]=int((at-max(prior)).total_seconds())
                previous_starts.append(at)
        current["history_weeks"]=history
        current["history_states"]=history_states
        current["history_horizon"]=horizon
        seen_starts=[utc(r["at"]) for r in pool+current["runs"] if r["at"]]
        current["last_seen"]=stamp(max(seen_starts)) if seen_starts else None
        current["next_slot"]=None
        if current["expected"] is not None and job.get("enabled") is True:
            for n in range(8):
                start=utc(window["end"])+timedelta(days=n*7)
                upcoming=slots(job,{"start":stamp(start),"end":stamp(start+timedelta(days=7))})
                if upcoming is None or upcoming:
                    current["next_slot"]=upcoming[0] if upcoming else None
                    break
        jobs.append(current)
    all_runs={j["key"]:history_by_job[j["key"]]+j["runs"] for j in jobs}
    for job,current in zip(cfg["jobs"],jobs):
        if "upstream" not in job:
            continue
        for r in current["runs"]:
            read=r["manifest"].get("lineage",{}).get("consumed")
            if not read or not r["at"] or not r["end"] or not utc(r["at"])<=utc(read["read_utc"])<=utc(r["end"]):
                continue
            versions=[(utc(p["end"]),p["manifest"]["lineage"]["produced"]) for p in all_runs[job["upstream"]]
                      if p["outcome"]=="success" and p["integrity"]=="verified" and p["end"]
                      and p["mode"]=="apply" and p["manifest"].get("lineage",{}).get("produced")
                      and utc(p["end"])<=utc(read["read_utc"])]
            if versions:
                newest=max(at for at,_ in versions)
                unique={(v["version"],v["as_of_utc"]) for at,v in versions if at==newest}
                if len(unique)==1:
                    r["freshness"]="matches_observed" if (read["version"],read["as_of_utc"]) in unique else "different_observed"
    complete=all(j["status"]=="verified" and all(r["integrity"]=="verified" and r["manifest"]["status"]=="verified"
                 for r in j["runs"]) for j in jobs if j["deployment"]!="not_deployed")
    container={"status":"not_attempted","http":None}
    if hasattr(source,"container_metadata"):
        try:
            container={"status":"ok","http":source.container_metadata(cfg)}
        except EvidenceGap as ex:
            container={"status":str(ex),"http":ex.http}
    reference=None
    ref=cfg.get("reference")
    if ref and ref["week"]==window["start"][:10].replace("-",""):
        job=next(j for j in jobs if j["key"]==ref["job"])
        hit=next((r for r in job["runs"] if r["id"]==ref["run"]),None)
        reference={"table_read":job["table_read"],"table_http":job["table_http"],
                   "event_pair":hit["integrity"] if hit else "not_observed" if job["table_read"]=="ok" else "unknown"}
        read_http=200 if getattr(source,"transport",None)=="azure-rest" else None
        blob_http=None
        try:
            if hit and hit["end"]:
                m=hit["manifest"]
                if m["status"]!="verified":
                    raise EvidenceGap(m["status"],m.get("http"))
                blob_http=read_http
            else:
                body=source.blob(cfg,ref["job"],ref["week"],ref["run"])
                blob_http=read_http
                chunk=getattr(source,"chunk",None)
                def reference_page(page):
                    nonlocal blob_http
                    try:
                        return chunk(cfg,ref["job"],ref["week"],ref["run"],page)
                    except EvidenceGap as ex:
                        blob_http=ex.http
                        raise
                m=manifest(body,ref["run"],ref["sha256"],ref["count"],job["expected_dependencies"],
                           read_chunk=reference_page if chunk else None)
            if m["sha256"]!=ref["sha256"] or m["count"]!=ref["count"]:
                raise EvidenceGap("digest_mismatch",read_http)
            reference.update(manifest="verified",blob_http=blob_http)
        except EvidenceGap as ex:
            reference.update(manifest=str(ex),blob_http=ex.http if ex.http is not None else blob_http)
    return {"dataset":cfg["dataset"],"container":container,"reference":reference,
            "status":"verified" if complete and any(j["deployment"]!="not_deployed" for j in jobs) else "partial","jobs":jobs}
