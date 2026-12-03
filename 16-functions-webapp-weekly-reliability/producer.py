"""Optional application-side receipt writer, not a tool/permission of the SRE specialist.

The application passes managed-identity TableClient/ContainerClient scoped to dedicated stores.
Business operations, logging configuration and role assignments are out of scope.
"""
import hashlib
import json
import re
from datetime import timedelta

from durable import OUTCOMES, RUN_ID, SAFE_KEY, manifest, utc


def week_partition(key,anchor):
    if not re.fullmatch(SAFE_KEY,key):
        raise ValueError("invalid job alias")
    date=utc(anchor).date()
    return key+"_"+(date-timedelta(days=date.weekday())).strftime("%Y%m%d")


def insert(table,row):
    from azure.core.exceptions import ResourceExistsError
    try:
        table.create_entity(entity=row)
    except ResourceExistsError:
        # A retry is idempotent only if every producer-owned field is identical.
        prior=table.get_entity(row["PartitionKey"],row["RowKey"])
        if dict(prior)!=row:
            raise ValueError("conflicting receipt; never upsert") from None


def start(table,key,run,at,trigger,mode,slot=None):
    if not re.fullmatch(RUN_ID,run) or trigger not in ("manual","timer") or mode not in ("apply","dry_run"):
        raise ValueError("run, trigger or mode")
    utc(at)
    if (trigger=="timer")!=bool(slot):
        raise ValueError("a timer requires its explicit scheduled occurrence")
    pk=week_partition(key,slot or at)
    row={"PartitionKey":pk,"RowKey":"start."+run,"AtUtc":at,"Trigger":trigger,"Mode":mode}
    if slot:
        row["SlotUtc"]=slot
    insert(table,row)
    return pk


def finish(table,container,pk,run,at,outcome,document,allowed_dependencies):
    from azure.core.exceptions import ResourceExistsError
    if outcome not in OUTCOMES or not re.fullmatch(RUN_ID,run) or not re.fullmatch(SAFE_KEY+r"_\d{8}",pk):
        raise ValueError("invalid terminal receipt")
    first=table.get_entity(pk,"start."+run)
    if utc(at)<utc(first["AtUtc"]):
        raise ValueError("finish before start")
    body=json.dumps(document,separators=(",",":"),sort_keys=True,allow_nan=False).encode("utf-8")
    if len(body)>8388608:
        raise ValueError("oversized manifest; use an approved extended contract, never truncate")
    sha=hashlib.sha256(body).hexdigest()
    count=len(document["actions"])
    m=manifest(body,run,sha,count,allowed_dependencies)
    if (first["Mode"]=="dry_run")!=m["parameters"]["dry_run"]:
        raise ValueError("mode mismatch")
    key,week=pk.rsplit("_",1)
    blob=container.get_blob_client(f"v1/{key}/{week}/{run}.json")
    try:
        blob.upload_blob(body,overwrite=False)
    except ResourceExistsError:
        if blob.get_blob_properties().size!=len(body) or hashlib.sha256(blob.download_blob().readall()).hexdigest()!=sha:
            raise ValueError("conflicting manifest; never overwrite") from None
    insert(table,{"PartitionKey":pk,"RowKey":"final."+run,"AtUtc":at,"Outcome":outcome,"ManifestSha256":sha,"ActionCount":count})
