"""Offline example for large action lists. Never imported by the deployed specialist."""
import hashlib
from types import SimpleNamespace
from uuid import UUID

import durable
import producer
import weekly


COUNT = 80123
JOB = "seed-shelf-audit"
RUN = str(UUID(int=20250203*100+11))
WINDOW = {"start": "2025-02-03T00:00:00Z", "end": "2025-02-10T00:00:00Z"}
START, END = "2025-02-05T07:15:00Z", "2025-02-05T07:18:12Z"
CFG = {"dataset": "synthetic", "jobs": [
    {"key": JOB, "enabled": True, "schedule_kind": "manual_only", "zone": "UTC", "applied_deletes_range": [0, 0]}
]}


class MemoryLedger:
    """Just the Table/Blob methods used by the fixture writer and reader; no network or disk."""
    def __init__(self):
        self.rows = {}
        self.blobs = {}

    def get_entity(self, pk, rk):
        return self.rows[pk, rk].copy()

    def create_entity(self, entity):
        key = entity["PartitionKey"], entity["RowKey"]
        if key in self.rows:
            raise FileExistsError
        self.rows[key] = entity.copy()

    def get_blob_client(self, name):
        def upload(body, *, overwrite):
            if overwrite:
                raise ValueError("the fixture must never overwrite evidence")
            if name in self.blobs:
                raise FileExistsError
            self.blobs[name] = body
        return SimpleNamespace(
            upload_blob=upload,
            get_blob_properties=lambda: SimpleNamespace(size=len(self.blobs[name])),
            download_blob=lambda: SimpleNamespace(readall=lambda: self.blobs[name]),
        )

    def events(self, cfg, key, week):
        return [r.copy() for (pk, _), r in self.rows.items() if pk == f"{key}_{week}"]

    def read(self, name):
        try:
            return self.blobs[name]
        except KeyError:
            raise durable.EvidenceGap("not_found") from None

    def blob(self, cfg, key, week, run):
        return self.read(f"v1/{key}/{week}/{run}.json")

    def chunk(self, cfg, key, week, run, page):
        return self.read(durable.chunk_suffix(key, week, run, page))


def document(count=COUNT):
    return {
        "v": 1, "run": RUN, "parameters": {"dry_run": True, "limit": count},
        "counts": {"input": count, "output": 0, "warnings": 0, "errors": 0}, "dependencies": [],
        "actions": [{"seq": i, "kind": "delete", "result": "skipped",
                     "ref": hashlib.sha256(f"fictional-seed-packet:{i}".encode("ascii")).hexdigest()}
                    for i in range(1, count+1)],
    }


def write_run(store, payload):
    partition = producer.start(store, JOB, RUN, START, "manual", "dry_run")
    producer.finish(store, store, partition, RUN, END, "success", payload, [])
    return partition


def make_snapshot():
    store = MemoryLedger()
    partition = write_run(store, document())
    store.create_entity({"PartitionKey": partition, "RowKey": "seal", "Complete": True, "EventCount": 2})
    return weekly.collect_durable([], WINDOW, store, CFG, provenance="synthetic")
