"""Invented observations and real teaching-source anchors; no Azure or GitHub client."""
import json
import math
from datetime import timedelta

from durable import stamp, utc
from insights_evidence import (_AI_COLUMNS, _AI_COUNTS, _AI_DAY_PREDICATES, _AI_WEB_COLUMNS,
                               _ai_bundle, _ai_decode, _ai_decode_web, _ai_window)

SAMPLE_WINDOW = {"start": "2025-02-03T00:00:00Z", "end": "2025-02-10T00:00:00Z"}
EMPTY_WINDOW = {"start": "2025-01-27T00:00:00Z", "end": "2025-02-03T00:00:00Z"}
CODE_ROOT = "16-functions-webapp-weekly-reliability/example-functions"
CODE_COMMIT = "b0ba8e8f49495f8796cc25eba62e6c2b00ca2816"
CODE_REPOSITORY = {"host": "github.com", "owner": "marioaguileraaa", "name": "sre-agent-use-cases", "roots": [CODE_ROOT]}

DAILY_RUNS = {
    "CatalogRead": [15, 20, 20, 15, 12, 10, 8],
    "CatalogBusy": [0, 0, 2, 1, 1, 0, 2],
    "CatalogSlow": [0, 1, 0, 2, 0, 1, 0],
    "CatalogValidation": [0, 0, 0, 1, 1, 1, 0],
}
ALIASES = {"CatalogRead": "catalog-read", "CatalogBusy": "catalog-busy",
           "CatalogSlow": "catalog-slow", "CatalogValidation": "catalog-validation"}
CALL = ("catalog_client.py", "read_available_count", 23, "calls_http")
HANDLING = {
    "CatalogBusy": ("function_app.py", "catalog_busy", 33, "returns_partial"),
    "CatalogSlow": ("function_app.py", "catalog_slow", 41, "handles_timeout"),
    "CatalogValidation": ("function_app.py", "catalog_validation", 54, "propagates_failure"),
}


def observations():
    """Generate evidence in memory; no event IDs, payloads, real hosts or exception messages."""
    for operation, daily in DAILY_RUNS.items():
        for day, count in enumerate(daily):
            for i in range(count):
                dep_ms = 1000 if operation == "CatalogSlow" else 11 + (i + 2 * day) % 12
                yield {
                    "operation": operation, "alias": ALIASES[operation], "day": day,
                    "host_failed": operation == "CatalogValidation",
                    "host_ms": dep_ms + 9 + (i + day) % 6, "dependency_ms": dep_ms,
                    "dependency_failed": operation in ("CatalogBusy", "CatalogSlow"),
                    "dependency_code": {"CatalogBusy": "503", "CatalogSlow": ""}.get(operation, "200"),
                    "exception": operation == "CatalogValidation",
                }


def citation_items(candidates):
    """Return only reviewed locations for candidates originating from this synthetic example."""
    items = []
    for candidate in candidates:
        alias = candidate["alias"]
        operation = candidate.get("operation") or next((op for op, value in ALIASES.items() if value == alias), None)
        if operation not in HANDLING or alias != ALIASES[operation]:
            continue
        for file, symbol, line, handling in (CALL, HANDLING[operation]):
            items.append({"alias": alias, "path": CODE_ROOT+"/"+file, "symbol": symbol, "line": line,
                          "commit": CODE_COMMIT, "handling": handling})
    return items


def sample_responses(window, available):
    """Build the two independent synthetic query responses. No HTTP or permission check took place."""
    def at(day):
        return stamp(utc(window["start"])+timedelta(days=day, hours=9, minutes=12))
    def body(schema, records):
        return {"tables":[{"name":"PrimaryResult", "columns":[{"name":k,"type":v} for k,v in schema.items()],
                           "rows":[[r[k] for k in schema] for r in records]}]}
    def p95(values):
        return sorted(values)[math.ceil(.95*len(values))-1]
    def vectors(rows, failed):
        counts=[sum(r["day"]==i for r in rows) for i in range(7)]
        failures=[sum(r["day"]==i for r in failed) for i in range(7)]
        return {"DayRows":json.dumps(counts), "DayFailed":json.dumps(failures), "DayUnknown":json.dumps([0]*7)}
    records=[]
    events=[e for e in observations() if available and utc(at(e["day"])) < utc(window["end"])]
    for alias in ALIASES.values():
        rows=[e for e in events if e["alias"]==alias]
        if not rows:
            continue
        def append(signal, kept, **extra):
            records.append({**dict.fromkeys(_AI_COUNTS,0),**dict.fromkeys(_AI_DAY_PREDICATES,json.dumps([0]*7)),
                            "Alias":alias,"Signal":signal,"Rows":kept,"KnownItems":kept,"P95Ms":None,
                            "LastFailureUtc":None,"LastExceptionUtc":None,"LastHttp503Utc":None,**extra})
        bad=[r for r in rows if r["host_failed"]]
        append("requests",len(rows),FailedRows=len(bad),KnownFailedItems=len(bad),DurationRows=len(rows),
               CorrelatableRows=len(rows),P95Ms=p95([r["host_ms"] for r in rows]),
               LastFailureUtc=at(bad[-1]["day"]) if bad else None,**vectors(rows,bad))
        bad=[r for r in rows if r["dependency_failed"]]
        codes=[r for r in bad if r["dependency_code"]=="503"]
        missing=sum(r["dependency_code"]=="" for r in bad)
        append("dependencies",len(rows),FailedRows=len(bad),KnownFailedItems=len(bad),HttpRows=len(rows),
               FailedHttpRows=len(bad),Http503Rows=len(codes),FailedNoCodeRows=missing,HttpFailedNoCodeRows=missing,
               LastFailureUtc=at(bad[-1]["day"]) if bad else None,LastHttp503Utc=at(codes[-1]["day"]) if codes else None)
        exceptions=[r for r in rows if r["exception"]]
        if exceptions:
            append("exceptions",len(exceptions),LastExceptionUtc=at(exceptions[-1]["day"]))
    web=[]
    days=[n if available and utc(at(i))<utc(window["end"]) else 0 for i,n in enumerate((21,24,18,26,29,12,10))]
    errors=[n if days[i] else 0 for i,n in enumerate((0,0,2,1,1,1,2))]
    if sum(days):
        web.append({"Alias":"web-01","Rows":sum(days),"KnownItems":sum(days),"SampledRows":0,"UnknownWeightRows":0,
                    "Http5xxRows":sum(errors),"UnknownCodeRows":0,"DurationRows":sum(days),"P95Ms":86,
                    "LastHttp5xxUtc":at(max(i for i,n in enumerate(errors) if n)) if sum(errors) else None,
                    "DayRows":json.dumps(days),"DayFailed":json.dumps(errors),"DayUnknown":json.dumps([0]*7)})
    return body(_AI_COLUMNS,records),body(_AI_WEB_COLUMNS,web)


def sample_telemetry(window, available):
    bounds = _ai_window(window)
    functions, web = sample_responses(window, available)
    return _ai_bundle(_ai_decode(functions,list(ALIASES.values()),None,bounds),
                      _ai_decode_web(web,"web-01",None,bounds))
