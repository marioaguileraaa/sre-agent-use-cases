import hashlib
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import UUID

import durable as d

W = {"start": "2026-03-23T00:00:00Z", "end": "2026-03-30T00:00:00Z"}
JOB = {"key": "timer-a", "cron": "0 0 9 * * MON", "zone": "UTC", "enabled": True,
       "fold": "unknown", "dependencies": ["dep-a"]}
RID = str(UUID(int=1))


def fixture(n=1):
    blob = json.dumps({"v": 1, "run": RID, "actions": [
        {"seq": i+1, "kind": "delete", "ref": f"{i+1:064x}", "result": "ok"} for i in range(n)],
        "dependencies": [{"name": "dep-a", "state": "timeout", "ms": 100}],
        "parameters": {"limit": 1500, "dry_run": False}, "counts": {"input": n, "output": n, "warnings": 1}}).encode()
    events = [
        {"RowKey": "start."+RID, "AtUtc": "2026-03-23T09:00:01Z", "Trigger": "timer",
         "Mode": "apply", "SlotUtc": "2026-03-23T09:00:00Z"},
        {"RowKey": "final."+RID, "AtUtc": "2026-03-23T09:00:05Z", "Outcome": "partial",
         "ManifestSha256": hashlib.sha256(blob).hexdigest(), "ActionCount": n},
        {"RowKey": "seal", "Complete": True, "EventCount": 2}]
    return events, blob


class DurableTest(unittest.TestCase):
    def test_calendar_six_fields_monthly_disabled_and_dst(self):
        self.assertEqual(d.slots(JOB, W), ["2026-03-23T09:00:00Z"])
        self.assertEqual(d.slots({**JOB, "cron": "0 0 9 1 * *"}, W), [])
        self.assertEqual(d.slots({**JOB, "enabled": False}, W), [])
        self.assertEqual(d.slots({**JOB,"cron":None,"schedule_kind":"manual_only"},W),[])
        self.assertIsNone(d.slots({**JOB,"schedule_kind":"unknown"},W))
        self.assertEqual(d.slots({**JOB,"effective_until":W["start"]},W),[])
        self.assertIsNone(d.slots({**JOB, "cron": "%UNKNOWN%"}, W))
        dst = {**JOB, "zone": "Europe/Berlin", "cron": "0 30 2 * * SUN"}
        self.assertEqual(d.slots(dst, W), [])  # nonexistent local 02:30
        fall = {"start": "2026-10-19T00:00:00Z", "end": "2026-10-26T00:00:00Z"}
        self.assertIsNone(d.slots(dst, fall))
        self.assertEqual(d.slots({**dst, "fold": "both"}, fall),
                         ["2026-10-25T00:30:00Z", "2026-10-25T01:30:00Z"])

    def test_manifest_verifies_every_action_and_exports_no_action_references(self):
        rows, blob = fixture(1203)
        p = d.assess(JOB, W, rows, lambda r: blob)
        run = p["runs"][0]
        self.assertEqual((p["matched"], p["not_recorded"], run["duration_ms"]), (1, 0, 4000))
        self.assertEqual(run["manifest"]["actions"]["delete"], 1203)
        self.assertNotIn(f"{1203:064x}", json.dumps(p))
        self.assertEqual(run["manifest"]["dependencies"][0]["state"], "timeout")
        broken = json.loads(blob); broken["actions"][-1]["seq"] -= 1
        bad = json.dumps(broken).encode(); rows[1]["ManifestSha256"] = hashlib.sha256(bad).hexdigest()
        r = d.assess(JOB, W, rows, lambda r: bad)["runs"][0]
        self.assertEqual(r["manifest"], {"status": "invalid"})
        self.assertEqual(d.assess(JOB, W, rows, lambda r: blob)["runs"][0]["manifest"]["status"], "digest_mismatch")

    def test_partial_sources_never_prove_absence_or_termination(self):
        rows, _ = fixture()
        partial = d.assess(JOB, W, rows[:1], lambda r: None)
        self.assertIsNone(partial["missing"])
        self.assertEqual((partial["runs"][0]["outcome"],partial["runs"][0]["integrity"]), ("unknown","missing_final"))
        empty = d.assess(JOB, W, [{"RowKey":"seal","Complete":True,"EventCount":0}], lambda r: None)
        self.assertEqual(empty["not_recorded"], 1)
        self.assertIsNone(empty["missing"])

    def test_manual_never_satisfies_timer_retries_do_not_hide_missing_slots(self):
        rows, blob = fixture()
        second = deepcopy(rows[0]); second["RowKey"]="start."+RID[:-1]+"2"
        manual = deepcopy(rows[0]); manual.update(RowKey="start."+RID[:-1]+"3", Trigger="manual"); del manual["SlotUtc"]
        rows = [*rows[:2],second,manual,{"RowKey":"seal","Complete":True,"EventCount":4}]
        p=d.assess({**JOB,"cron":"0 0 9 * * MON,TUE"}, W, rows, lambda r: blob)
        self.assertEqual((p["matched"],p["duplicates"],p["manual"],p["not_recorded"]), (1,1,1,1))

    def test_duration_baseline_requires_comparable_verified_runs(self):
        rows, blob=fixture(); rows[1]["Outcome"]="success"
        r=d.assess(JOB,W,rows,lambda r:blob)["runs"][0]
        pool=[{**r,"duration_ms":v} for v in (900,1000,1100)]
        self.assertIsNone(d.baseline(r,pool[:2]))
        self.assertIsNone(d.baseline({**r,"mode":"dry_run"},pool))
        self.assertEqual(d.baseline(r,pool)["median_ms"],1000)

    def test_baseline_requires_all_parameter_keys_and_values_not_just_the_batch_limit(self):
        events,body=fixture()
        run=d.assess(JOB,W,events,lambda _:body)["runs"][0]
        run["manifest"]["parameters"].update(retention_days=45,lookback_days=2,max_delete=4)
        history=[dict(deepcopy(run),outcome="success",duration_ms=ms) for ms in (1200,1600,2000)]
        self.assertEqual(d.baseline(run,history),{"n":3,"median_ms":1600,"ratio":2.5})
        for key in ("retention_days","lookback_days","max_delete"):
            for change in ("different","missing"):
                with self.subTest(key=key,change=change):
                    other=deepcopy(history)
                    if change=="missing":
                        del other[0]["manifest"]["parameters"][key]
                    else:
                        other[0]["manifest"]["parameters"][key]+=1
                    self.assertIsNone(d.baseline(run,other))
        for item in [run,*history]:
            del item["manifest"]["parameters"]["lookback_days"]
        self.assertIsNone(d.baseline(run,history,{"lookback_days"}))
        self.assertIsNone(d.baseline({**run,"integrity":"invalid"},history))

    def test_private_control_policy_rejects_invalid_ranges_and_baseline_keys(self):
        cfg={"dataset":"operational","account":"seedfixture","table":"SeedReceipts","container":"seed-lists"}
        valid={"output_range":[0,0],"delete_candidates_range":[0,8],"applied_deletes_range":[0,1],
               "action_errors_range":[0,2],"process_errors_range":[0,3],"baseline_keys":["lookback_days"]}
        d.ledger_config({**cfg,"jobs":[{**JOB,**valid}]})
        for field,value in (("output_range",[2,1]),("process_errors_range",[False,1]),("applied_deletes_range",[0]),
                            ("action_errors_range",[-1,3]),("baseline_keys",["lookback_days","lookback_days"]),
                            ("baseline_keys",["unapproved"]),("baseline_keys","limit")):
            with self.subTest(field=field,value=value), self.assertRaisesRegex(ValueError,field):
                d.ledger_config({**cfg,"jobs":[{**JOB,**valid,field:value}]})

    def test_denial_is_not_no_activity_or_zero_and_no_blob_is_attempted(self):
        class Denied:
            def events(self,*args):
                raise d.EvidenceGap("denied",403)
            def container_metadata(self,cfg):
                raise d.EvidenceGap("denied",403)
            def blob(self,*args):
                raise AssertionError("no event authorised this read")
        result=d.collect_ledger({"dataset":"operational","jobs":[JOB]},W,Denied())
        out=result["jobs"][0]
        self.assertEqual(out["status"],"denied")
        self.assertEqual((out["table_http"],out["records_read"],out["blob_reads"]),(403,None,{}))
        self.assertEqual(result["container"],{"status":"denied","http":403})
        for field in ("matched","duplicates","manual","not_recorded","missing"):
            self.assertIsNone(out[field])

    def test_empty_table_and_readable_container_are_not_run_evidence(self):
        class Empty:
            transport="azure-rest"
            def events(self,*args):
                return []
            def container_metadata(self,cfg):
                return 200
        result=d.collect_ledger({"dataset":"operational","jobs":[JOB]},W,Empty())
        j=result["jobs"][0]
        self.assertEqual((j["table_read"],j["table_http"],j["records_read"],j["status"]),("ok",200,0,"unsealed"))
        self.assertEqual(result["container"],{"status":"ok","http":200})
        self.assertIsNone(j["not_recorded"])
        self.assertFalse(j["blob_reads"])

    def test_preview_baseline_uses_full_prior_weeks(self):
        events,blob=fixture()
        class ThursdayHistory:
            def events(self,cfg,key,part):
                monday=datetime.strptime(part,"%Y%m%d").replace(hour=9,tzinfo=timezone.utc)
                at=monday if part=="20260323" else monday+timedelta(days=3)
                rows=deepcopy(events)
                rows[0].update(AtUtc=d.stamp(at),SlotUtc=d.stamp(at))
                rows[1].update(AtUtc=d.stamp(at+timedelta(seconds=30)),Outcome="success")
                return rows
            def blob(self,*args):
                return blob
        cfg={"dataset":"operational","jobs":[{**JOB,"cron":"0 0 9 * * MON-FRI"}]}
        preview={"start":W["start"],"end":"2026-03-24T11:00:00Z"}
        job=d.collect_ledger(cfg,preview,ThursdayHistory())["jobs"][0]
        self.assertEqual(job["history_states"],{"verified":4})
        self.assertEqual(job["runs"][0]["baseline"],{"n":4,"median_ms":30000,"ratio":1.0})

    def test_not_deployed_never_reads_storage(self):
        cfg={"dataset":"operational","jobs":[{**JOB,"deployment":"not_deployed"}]}
        job=d.collect_ledger(cfg,W,object())["jobs"][0]
        self.assertEqual((job["status"],job["runs"],job["history_states"]),("not_deployed",[],{}))
        self.assertIsNone(job["expected"])

    def test_exact_reference_does_not_replace_denied_table_or_expand_to_other_blobs(self):
        _,body=fixture()
        class SplitAccess:
            transport="azure-rest"
            def __init__(self):
                self.requested=[]
            def events(self,*args):
                raise d.EvidenceGap("denied",403)
            def blob(self,cfg,key,week,run):
                self.requested.append((key,week,run))
                return body
        ref={"job":JOB["key"],"week":"20260323","run":RID,"sha256":hashlib.sha256(body).hexdigest(),"count":1}
        cfg={"dataset":"operational","account":"seedfixture","table":"SeedReceipts","container":"seed-lists","jobs":[JOB],"reference":ref}
        source=SplitAccess()
        result=d.collect_ledger(d.ledger_config(cfg),W,source)
        self.assertEqual(source.requested,[(JOB["key"],ref["week"],RID)])
        self.assertEqual(result["reference"],{"table_read":"denied","table_http":403,"event_pair":"unknown","manifest":"verified","blob_http":200})
        self.assertEqual(result["jobs"][0]["runs"],[])
        mismatched=d.collect_ledger({**cfg,"reference":{**ref,"sha256":"0"*64}},W,source)["reference"]
        self.assertEqual((mismatched["manifest"],mismatched["blob_http"],mismatched["table_http"]),("digest_mismatch",200,403))
        with self.assertRaises(ValueError):
            d.ledger_config({**cfg,"jobs":[{**JOB,"deployment":"not_deployed"}]})

    def test_dry_runs_reject_applied_mutations_and_warnings_compare_only_verified_lists(self):
        _,body=fixture()
        for kind in ("write","delete"):
            doc=json.loads(body); doc["parameters"]["dry_run"]=True; doc["actions"][0]["kind"]=kind
            raw=json.dumps(doc).encode()
            with self.subTest(kind=kind), self.assertRaisesRegex(d.EvidenceGap,"mode_mismatch"):
                d.manifest(raw,RID,hashlib.sha256(raw).hexdigest(),1,JOB["dependencies"])
        rows,body=fixture()
        self.assertEqual(d.assess({**JOB,"warnings_max":0},W,rows,lambda _:body)["runs"][0]["warning_state"],"outside")
        self.assertEqual(d.assess({**JOB,"warnings_max":1},W,rows,lambda _:body)["runs"][0]["warning_state"],"within")
        self.assertEqual(d.assess({**JOB,"warnings_max":0},W,rows,lambda _:b"invalid")["runs"][0]["warning_state"],"unknown")

    def test_freshness_compares_what_was_read_not_just_success(self):
        rows,blob=fixture()
        class Source:
            def events(self,cfg,key,part):
                if part!="20260323":
                    return []
                events=deepcopy(rows)
                events[1]["Outcome"]="success"
                if key=="consumer":
                    events[0]["AtUtc"]="2026-03-23T09:00:10Z"
                    events[1]["AtUtc"]="2026-03-23T09:00:20Z"
                events[1]["ManifestSha256"]=hashlib.sha256(self.blob(cfg,key,part,RID)).hexdigest()
                return events
            def blob(self,cfg,key,part,run):
                m=json.loads(blob)
                v={"version":("a" if key=="producer" else "b")*64,"as_of_utc":W["start"]}
                if key=="consumer":
                    v["read_utc"]="2026-03-23T09:00:12Z"
                m["lineage"]={"produced" if key=="producer" else "consumed":v}
                return json.dumps(m).encode()
        cfg={"dataset":"operational","jobs":[{**JOB,"key":"producer"},{**JOB,"key":"consumer","upstream":"producer"}]}
        result=d.collect_ledger(cfg,W,Source())["jobs"][1]["runs"][0]
        self.assertEqual(result["freshness"],"different_observed")

    def test_actual_evidence_vs_calendar_on_first_of_month_sunday(self):
        w={"start":"2026-10-26T00:00:00Z","end":"2026-11-02T00:00:00Z"}
        first=d.slots({**JOB,"cron":"0 17 2 1 * *"},w)
        next_=d.slots({**JOB,"cron":"0 22 2 * * SUN"},w)
        self.assertEqual((d.utc(next_[0])-d.utc(first[0])).total_seconds(),300)
        self.assertIsNone(d.slots({**JOB,"deployment":"not_deployed"},w))


if __name__ == "__main__":
    unittest.main()
