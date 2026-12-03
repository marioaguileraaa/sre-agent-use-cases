"""Optional application-side receipt writer, not a tool/permission of the SRE specialist.

The application passes managed-identity TableClient/ContainerClient scoped to dedicated stores.
Business operations, logging configuration and role assignments are out of scope.
"""

import hashlib
import json
import re
from datetime import timedelta

from durable import (
    CHUNK_ACTIONS,
    CHUNK_BYTES,
    MAX_CHUNKS,
    OUTCOMES,
    ROOT_BYTES,
    RUN_ID,
    SAFE_KEY,
    chunk_suffix,
    manifest,
    utc,
)


def exists_error():
    from azure.core.exceptions import ResourceExistsError

    return ResourceExistsError


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode("utf-8")


def immutable_blob(blob, body):
    try:
        blob.upload_blob(body, overwrite=False)
    except exists_error():
        if (
            blob.get_blob_properties().size != len(body)
            or hashlib.sha256(blob.download_blob().readall()).digest() != hashlib.sha256(body).digest()
        ):
            raise ValueError("conflicting manifest or page; never overwrite") from None


def week_partition(key, anchor):
    if not re.fullmatch(SAFE_KEY, key):
        raise ValueError("invalid job alias")
    date = utc(anchor).date()
    return key + "_" + (date - timedelta(days=date.weekday())).strftime("%Y%m%d")


def insert(table, row):
    try:
        table.create_entity(entity=row)
    except exists_error():
        # A retry is idempotent only if every producer-owned field is identical.
        prior = table.get_entity(row["PartitionKey"], row["RowKey"])
        if dict(prior) != row:
            raise ValueError("conflicting receipt; never upsert") from None


def start(table, key, run, at, trigger, mode, slot=None):
    if (
        not re.fullmatch(RUN_ID, run)
        or trigger not in ("manual", "timer")
        or mode not in ("apply", "dry_run")
    ):
        raise ValueError("run, trigger or mode")
    utc(at)
    if (trigger == "timer") != bool(slot):
        raise ValueError("a timer requires its explicit scheduled occurrence")
    pk = week_partition(key, slot or at)
    row = {"PartitionKey": pk, "RowKey": "start." + run, "AtUtc": at, "Trigger": trigger, "Mode": mode}
    if slot:
        row["SlotUtc"] = slot
    insert(table, row)
    return pk


def finish(table, container, pk, run, at, outcome, document, allowed_dependencies):
    if outcome not in OUTCOMES or not re.fullmatch(RUN_ID, run) or not re.fullmatch(SAFE_KEY + r"_\d{8}", pk):
        raise ValueError("invalid terminal receipt")
    first = table.get_entity(pk, "start." + run)
    if utc(at) < utc(first["AtUtc"]):
        raise ValueError("finish before start")
    if (
        not isinstance(document, dict)
        or set(document) - {"lineage"} != {"v", "run", "actions", "parameters", "counts", "dependencies"}
        or type(document["v"]) is not int
        or document["v"] != 1
        or document["run"] != run
        or not isinstance(document["actions"], list)
    ):
        raise ValueError("unexpected producer input schema")
    count = len(document["actions"])
    if count > MAX_CHUNKS * CHUNK_ACTIONS:
        raise ValueError("producer contract limit: retain the source journal, do not truncate")
    # Each valid action contains a 64-byte ref. Above this count one v1 document cannot fit.
    body = encode(document) if count <= ROOT_BYTES // 64 else None
    pages = []

    def page(number):
        first = (number - 1) * CHUNK_ACTIONS
        return encode(
            {
                "v": 2,
                "run": run,
                "page": number,
                "actions": document["actions"][first : first + CHUNK_ACTIONS],
            }
        )

    if body is None or len(body) > ROOT_BYTES:
        for number, offset in enumerate(range(0, count, CHUNK_ACTIONS), 1):
            data = page(number)
            if len(data) > CHUNK_BYTES:
                raise ValueError("producer chunk size exceeded; retain the source journal")
            pages.append(
                {
                    "page": number,
                    "first": offset + 1,
                    "count": min(CHUNK_ACTIONS, count - offset),
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
        body = encode(
            {
                **{k: v for k, v in document.items() if k != "actions"},
                "v": 2,
                "action_count": count,
                "chunks": pages,
            }
        )
    sha = hashlib.sha256(body).hexdigest()
    m = manifest(
        body,
        run,
        sha,
        count,
        allowed_dependencies,
        read_chunk=page if pages else None,
        chunk_budget=MAX_CHUNKS * CHUNK_BYTES,
    )
    if (first["Mode"] == "dry_run") != m["parameters"]["dry_run"]:
        raise ValueError("mode mismatch")
    key, week = pk.rsplit("_", 1)
    for entry in pages:
        data = page(entry["page"])
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("source changed during publication; retain the source journal")
        immutable_blob(container.get_blob_client(chunk_suffix(key, week, run, entry["page"])), data)
    immutable_blob(container.get_blob_client(f"v1/{key}/{week}/{run}.json"), body)
    insert(
        table,
        {
            "PartitionKey": pk,
            "RowKey": "final." + run,
            "AtUtc": at,
            "Outcome": outcome,
            "ManifestSha256": sha,
            "ActionCount": count,
        },
    )
