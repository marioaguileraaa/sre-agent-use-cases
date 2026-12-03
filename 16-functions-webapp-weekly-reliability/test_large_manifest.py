import hashlib
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import build_tool
import durable
import producer
import segmented_example as sample
import weekly


WEEK = "20250203"
PK = f"{sample.JOB}_{WEEK}"
ROOT = f"v1/{sample.JOB}/{WEEK}/{sample.RUN}.json"


def small_pages():
    store = sample.MemoryLedger()
    # Keep corruption cases small; the full-size round trip below uses the real production limits.
    with patch.object(producer, "ROOT_BYTES", 1), patch.object(producer, "CHUNK_ACTIONS", 4):
        sample.write_run(store, sample.document(9))
    return store


class LargeManifestTest(unittest.TestCase):
    def test_interrupted_large_list_resumes_without_duplicate_pages_or_early_final(self):
        store = sample.MemoryLedger()
        payload = sample.document()
        self.assertGreater(len(producer.encode(payload)), durable.ROOT_BYTES)
        first = durable.chunk_suffix(sample.JOB, WEEK, sample.RUN, 1)
        second = durable.chunk_suffix(sample.JOB, WEEK, sample.RUN, 2)
        final_key = (PK, "final."+sample.RUN)
        client = store.get_blob_client
        order = []

        def watch_blob(path):
            blob = client(path)
            upload = blob.upload_blob
            def put(data, *, overwrite):
                if path == second and interrupt:
                    raise OSError("fixture stopped after the first page")
                upload(data, overwrite=overwrite)
                order.append(path)
            blob.upload_blob = put
            return blob

        insert = store.create_entity
        def watch_row(entity):
            insert(entity)
            order.append(entity["RowKey"])

        with patch.object(producer, "exists_error", return_value=FileExistsError), \
                patch.object(store, "get_blob_client", side_effect=watch_blob), \
                patch.object(store, "create_entity", side_effect=watch_row):
            interrupt = True
            with self.assertRaises(OSError):
                sample.write_run(store, payload)
            self.assertEqual(list(store.blobs), [first])
            self.assertNotIn(final_key, store.rows)
            interrupt = False
            sample.write_run(store, payload)
            complete_order = order.copy()
            sample.write_run(store, payload)
            self.assertEqual(order, complete_order)
            self.assertEqual(order[-2:], [ROOT, final_key[1]])
            self.assertEqual(len(store.blobs), 21)
            self.assertEqual(len(store.rows), 2)

            index = json.loads(store.blobs[ROOT])
            self.assertEqual(len(index["chunks"]), 20)
            self.assertTrue(all(0 < e["count"] <= 4096 and 0 < e["bytes"] <= 1024**2 for e in index["chunks"]))
            self.assertEqual(hashlib.sha256(store.blobs[ROOT]).hexdigest(), store.rows[final_key]["ManifestSha256"])
            snap = weekly.collect_durable([], sample.WINDOW, store, sample.CFG, provenance="synthetic")
            run = snap["durable"]["jobs"][0]["runs"][0]
            m = run["manifest"]
            self.assertEqual((m["status"], m["format_version"], m["verified_chunks"], m["count"]),
                             ("verified", 2, 20, 80123))
            self.assertEqual((m["actions"]["delete"], m["results"]["skipped"], m["applied_deletes"]), (80123,80123,0))
            for text in (json.dumps(snap), weekly.render(snap)):
                self.assertNotIn(payload["actions"][-1]["ref"], text)
                self.assertNotIn("actions-000020.json", text)

            # A different page must never be accepted as an idempotent retry.
            different = b"!" + store.blobs[second][1:]
            store.blobs[second] = different
            with self.assertRaisesRegex(ValueError, "conflicting"):
                sample.write_run(store, payload)
            self.assertEqual(store.blobs[second], different)
            self.assertEqual(order, complete_order)

    def test_budget_index_schema_and_global_sequence_are_checked_without_partial_counts(self):
        store = small_pages()
        index = json.loads(store.blobs[ROOT])
        fetch = store.chunk
        def page(number):
            return fetch(sample.CFG, sample.JOB, WEEK, sample.RUN, number)
        def verify(doc, reader=page, **kwargs):
            raw = producer.encode(doc)
            return durable.manifest(raw, sample.RUN, hashlib.sha256(raw).hexdigest(), doc["action_count"], [],
                                    read_chunk=reader, **kwargs)

        never = Mock(side_effect=AssertionError("index rejected before fetching any page"))
        with self.assertRaisesRegex(durable.EvidenceGap, "too_large"):
            verify(index, never, chunk_budget=sum(e["bytes"] for e in index["chunks"])-1)
        over_default = {**index,"action_count":65,"chunks":[
            {**index["chunks"][0],"page":n,"first":n,"count":1,"bytes":1024**2} for n in range(1,66)]}
        with self.assertRaisesRegex(durable.EvidenceGap, "too_large"):
            verify(over_default, never)
        with self.assertRaisesRegex(durable.EvidenceGap, "invalid"):
            verify(index, never, chunk_budget=float("nan"))
        for field, value in (("path", "not-a-page-number"), ("first", 2), ("count", 4097), ("bytes", 1024**2+1)):
            bad = deepcopy(index)
            bad["chunks"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(durable.EvidenceGap, "invalid"):
                verify(bad, never)
        never.assert_not_called()
        with self.assertRaisesRegex(durable.EvidenceGap, "partial_result"):
            verify(index, None)

        last = json.loads(page(3))
        last["actions"][-1]["seq"] -= 1
        body = producer.encode(last)
        adjusted = deepcopy(index)
        adjusted["chunks"][-1].update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        with self.assertRaisesRegex(durable.EvidenceGap, "invalid"):
            verify(adjusted, lambda n: body if n == 3 else page(n))

        original = dict(store.blobs)
        def missing_last(cfg, key, week, run, number):
            if number == 3:
                raise durable.EvidenceGap("not_found", 404)
            return page(number)
        def corrupt_last(cfg, key, week, run, number):
            return b"!" + page(number)[1:] if number == 3 else page(number)
        def budget_at_last(cfg, key, week, run, number):
            if number == 3:
                raise durable.EvidenceGap("budget")
            return page(number)
        for reader, status in ((missing_last,"not_found"), (corrupt_last,"digest_mismatch"), (budget_at_last,"budget")):
            with self.subTest(status=status), patch.object(store, "chunk", side_effect=reader):
                snap = weekly.collect_durable([], sample.WINDOW, store, sample.CFG, provenance="synthetic")
                r = snap["durable"]["jobs"][0]["runs"][0]
                self.assertEqual((r["outcome"], r["manifest"]["status"], r["controls"]), ("success",status,{}))
                self.assertNotIn("count", r["manifest"])
                self.assertNotIn("verified_chunks", r["manifest"])
                self.assertIsNone(r["baseline"])
        self.assertEqual(store.blobs, original)

    def test_built_reader_verifies_segments_without_importing_the_writer_or_demo(self):
        store = small_pages()
        code = build_tool.build()
        namespace = {"__name__":"__main__"}
        with patch.dict(sys.modules, {"durable":None,"producer":None,"segmented_example":None,"azure.identity":None}), \
                patch("socket.create_connection",side_effect=AssertionError("offline only")):
            exec(compile(code,"<standalone>","exec"),namespace)
            snap=namespace["collect_durable"]([],sample.WINDOW,store,sample.CFG,provenance="synthetic")
            html=namespace["render"](snap)
        self.assertNotIn("finish",namespace)
        self.assertEqual(snap["durable"]["jobs"][0]["runs"][0]["manifest"]["verified_chunks"],3)
        self.assertNotIn("actions-000003.json",html)

    def test_unexpected_action_data_is_rejected_before_writing_pages_or_final(self):
        store = sample.MemoryLedger()
        doc = sample.document(9)
        doc["actions"][-1]["extra"] = "not part of the evidence contract"
        with patch.object(producer, "ROOT_BYTES", 1), patch.object(producer, "CHUNK_ACTIONS", 4), \
                self.assertRaisesRegex(durable.EvidenceGap,"invalid"):
            sample.write_run(store, doc)
        self.assertFalse(store.blobs)
        self.assertEqual(list(store.rows), [(PK,"start."+sample.RUN)])

    def test_reader_uses_only_the_approved_container_and_a_bounded_numbered_page(self):
        cfg = {"account":"seedfixture","container":"seed-lists"}
        source = weekly.AzureSource(None)
        with patch.object(source, "read", return_value=(b"page",{})) as read:
            self.assertEqual(source.chunk(cfg,sample.JOB,WEEK,sample.RUN,2),b"page")
            url,storage,limit = read.call_args.args
            parts = urlsplit(url)
            self.assertEqual((parts.scheme,parts.netloc,parts.query),("https",cfg["account"]+".blob.core.windows.net",""))
            self.assertEqual(parts.path,f"/seed-lists/v2/{sample.JOB}/{WEEK}/{sample.RUN}/actions-000002.json")
            self.assertEqual((storage,limit),(True,1024**2))
            read.reset_mock()
            for key,week,run,number in ((sample.JOB,WEEK,sample.RUN,0),(sample.JOB,WEEK,sample.RUN,4097),
                                        ("invalid/job",WEEK,sample.RUN,1),(sample.JOB,"invalid",sample.RUN,1),
                                        (sample.JOB,WEEK,"not-a-run",1)):
                with self.assertRaises(ValueError):
                    source.chunk(cfg,key,week,run,number)
            read.assert_not_called()

    def test_v1_keeps_canonical_bytes_path_and_never_asks_for_pages(self):
        store = sample.MemoryLedger()
        doc = sample.document(3)
        sample.write_run(store, doc)
        expected = json.dumps(doc, separators=(",", ":"), sort_keys=True, allow_nan=False).encode("utf-8")
        self.assertEqual(store.blobs, {ROOT:expected})
        final = store.get_entity(PK, "final."+sample.RUN)
        self.assertEqual(final["ManifestSha256"], hashlib.sha256(expected).hexdigest())
        never = Mock(side_effect=AssertionError("v1 has no pages"))
        with patch.object(store, "chunk", never):
            snap = weekly.collect_durable([], sample.WINDOW, store, sample.CFG, provenance="synthetic")
        m = snap["durable"]["jobs"][0]["runs"][0]["manifest"]
        self.assertEqual((m["status"],m["count"]), ("verified",3))
        self.assertNotIn("format_version", m)
        self.assertNotIn("verified_chunks", m)
        never.assert_not_called()

        # A v1 root at the inclusive reader boundary is valid; one extra byte is not.
        limit = expected.ljust(durable.ROOT_BYTES, b" ")
        self.assertEqual(durable.manifest(limit,sample.RUN,hashlib.sha256(limit).hexdigest(),3,[])["count"],3)
        with self.assertRaisesRegex(durable.EvidenceGap, "too_large"):
            durable.manifest(limit+b" ",sample.RUN,final["ManifestSha256"],3,[])

    def test_approved_reference_derives_pages_without_replacing_denied_table_evidence(self):
        store = small_pages()
        final = store.get_entity(PK, "final."+sample.RUN)
        cfg = {**sample.CFG, "reference":{"job":sample.JOB,"week":WEEK,"run":sample.RUN,
                                          "sha256":final["ManifestSha256"],"count":9}}
        with patch.object(store, "events", side_effect=durable.EvidenceGap("denied",403)), \
                patch.object(store, "chunk", wraps=store.chunk) as pages:
            d = durable.collect_ledger(cfg, sample.WINDOW, store)
            self.assertEqual([c.args[1:] for c in pages.call_args_list], [(sample.JOB,WEEK,sample.RUN,n) for n in (1,2,3)])
            self.assertEqual((d["reference"]["event_pair"],d["reference"]["table_http"],d["reference"]["manifest"]),
                             ("unknown",403,"verified"))
            self.assertIsNone(d["reference"]["blob_http"])  # No HTTP was used by the fixture.
            self.assertFalse(d["jobs"][0]["runs"])
            pages.side_effect=durable.EvidenceGap("source_timeout")
            with patch.object(store, "transport", "azure-rest", create=True):
                failed=durable.collect_ledger(cfg, sample.WINDOW, store)["reference"]
            self.assertEqual((failed["manifest"],failed["blob_http"],failed["table_http"]),("source_timeout",None,403))


if __name__ == "__main__":
    unittest.main()
