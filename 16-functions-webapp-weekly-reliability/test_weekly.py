import json
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import UUID

import build_tool
import weekly


SUB = str(UUID(int=1))
BASE = f"/subscriptions/{SUB}/resourceGroups/example/providers/"
SITE = {"kind": "function", "resource_id": BASE + "Microsoft.Web/sites/app-example"}
WINDOW = {"start": "2026-03-23T00:00:00Z", "end": "2026-03-30T00:00:00Z"}


def metrics(name, points):
    return {"value": [{"name": {"value": name}, "timeseries": [{"data": [
        {"timeStamp": d, "total": n} for d, n in points]}]}]}


class NoLogs:
    def definitions(self,site):
        return {k:"ok" for k in ("requests","http5xx","executions")}

    def metric(self, site, name, window):
        return metrics(name, [(window["start"], 0 if name != "Http5xx" else 4)])

class WeeklyTest(unittest.TestCase):
    def test_definitions_choose_flex_over_classic_and_preserve_zero_and_missing_points(self):
        demand,ready="OnDemandFunctionExecutionCount","AlwaysReadyFunctionExecutionCount"
        def caps(names):
            return weekly.metric_capabilities({"value":[{"name":{"value":n},"supportedAggregationTypes":aggs}
                                                       for n,aggs in names]})
        source=MagicMock()
        source.definitions.return_value=caps([(demand,["Total"]),(ready,["Total"]),("FunctionExecutionCount",["Total"]),
                                              ("OnDemandFunctionExecutionUnits",["Total"])])
        def points(site,name,w):
            values={demand:[4,0,9,3,7,0,2],ready:[1,0,None,6,0,1,1]}[name]
            return metrics(name,[(weekly.stamp(weekly.utc(w["start"])+timedelta(days=i)),n)
                                 for i,n in enumerate(values) if n is not None])
        source.metric.side_effect=points
        out=weekly.platform_lanes(SITE,WINDOW,source,execution_only=True)
        self.assertEqual(list(out),["on_demand","always_ready"])
        self.assertEqual([c.args[1] for c in source.metric.call_args_list],[demand,ready])
        self.assertEqual(out["on_demand"],{"status":"ok","days":[4,0,9,3,7,0,2]})
        self.assertEqual(out["always_ready"],{"status":"partial","days":[1,0,None,6,0,1,1]})

        source.reset_mock()
        source.definitions.return_value=caps([("FunctionExecutionCount",["Total"])])
        source.metric.side_effect=lambda site,name,w: metrics(name,[])
        out=weekly.platform_lanes(SITE,WINDOW,source,execution_only=True)
        self.assertEqual(out,{"executions":{"status":"empty","days":[None]*7}})
        source.metric.assert_called_once_with(SITE,"FunctionExecutionCount",WINDOW)

    def test_unavailable_flex_counters_do_not_trigger_fallback_or_turn_into_zero(self):
        source=MagicMock()
        source.definitions.return_value={"always_ready":"ok","executions":"ok"}
        source.metric.side_effect=weekly.EvidenceGap("denied",403)
        out=weekly.platform_lanes(SITE,WINDOW,source,execution_only=True)
        self.assertEqual(out,{"on_demand":{"status":"not_offered","days":[None]*7},
                              "always_ready":{"status":"denied","http":403,"days":[None]*7}})
        source.metric.assert_called_once_with(SITE,"AlwaysReadyFunctionExecutionCount",WINDOW)
        source.reset_mock()
        source.definitions.return_value=weekly.metric_capabilities({"value":[
            {"name":{"value":"OnDemandFunctionExecutionCount"},"primaryAggregationType":"Average"},
            {"name":{"value":"OnDemandFunctionExecutionUnits"},"primaryAggregationType":"Total"}]})
        self.assertEqual(weekly.platform_lanes(SITE,WINDOW,source,True)["on_demand"]["status"],"aggregation_unsupported")
        for error in (weekly.EvidenceGap("denied",403),weekly.EvidenceGap("partial_result")):
            source.definitions.side_effect=error
            lane=weekly.platform_lanes(SITE,WINDOW,source,True)["executions"]
            self.assertEqual((lane["status"],lane["days"],lane.get("http")),(str(error),[None]*7,error.http))
        source.metric.assert_not_called()
        with self.assertRaisesRegex(weekly.EvidenceGap,"partial_result"):
            weekly.metric_capabilities({"value":[],"nextLink":"not-consumed"})

    def test_execution_metrics_operation_reads_function_counters_only(self):
        fake=MagicMock(spec_set=["definitions","metric"])
        fake.definitions.return_value={"on_demand":"ok","always_ready":"ok","requests":"ok","http5xx":"ok"}
        fake.metric.side_effect=lambda site,name,w: metrics(name,[(w["start"],0)])
        web={**SITE,"kind":"web","resource_id":SITE["resource_id"]+"-web"}
        cfg={"identity":SUB,"sites":[web,SITE],"ledger":{"account":"seedfixture","table":"SeedReceipts",
             "container":"seed-lists","dataset":"operational","jobs":[{"key":"catalog-refresh"}]}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"cwd",return_value=Path(tmp)), \
                patch.object(weekly,"CONFIG",cfg), patch.object(weekly,"AzureSource",return_value=fake), \
                patch.dict("sys.modules",{"azure.identity":MagicMock()}):
            result=weekly.main("execution_metrics")
            snap=json.loads(Path(result["snapshot_path"]).read_text(encoding="utf-8"))
        fake.definitions.assert_called_once_with(SITE)
        self.assertEqual([call.args[:2] for call in fake.metric.call_args_list],
                         [(SITE,"OnDemandFunctionExecutionCount"),(SITE,"AlwaysReadyFunctionExecutionCount")])
        self.assertTrue(snap["execution_metrics_only"] and snap["provisional"])
        self.assertTrue(result["key"].startswith("metrics-v2-"))
        self.assertEqual(([a["alias"] for a in snap["apps"]],snap["durable"]["jobs"]),(["fn-01"],[]))

    def test_standalone_hydrates_without_io_and_self_test_needs_no_network_or_identity(self):
        code=build_tool.build()
        namespace={"__name__":"__main__"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"cwd",return_value=Path(tmp)), \
                patch("urllib.request.build_opener",side_effect=AssertionError("network source in offline mode")), \
                patch.dict("sys.modules",{"azure.identity":None}), redirect_stdout(io.StringIO()) as output:
            exec(compile(code,"<standalone>","exec"),namespace)
            self.assertEqual(list(Path(tmp).iterdir()),[])
            result=namespace["main"]("self_test")
            html=Path(result["report_path"]).read_text(encoding="utf-8")
            snap=json.loads(Path(result["snapshot_path"]).read_text(encoding="utf-8"))
            self.assertEqual((snap["schema_version"],snap["source"],snap["insights"]["status"]),(2,"synthetic","ok"))
            self.assertEqual(snap["durable"]["status"],"not_configured")
            self.assertEqual(Path(result["report_path"]).read_bytes(),namespace["render"](snap).encode("utf-8"))
            self.assertEqual(Path(result["snapshot_path"]).read_bytes(),json.dumps(snap,indent=2).encode("utf-8"))
            self.assertEqual((namespace["BRAND"]["name"],namespace["BRAND"]["lang"],namespace["BRAND"]["logo"]),("","en",""))
            self.assertIn('<html lang="en">',html)
            self.assertEqual(output.getvalue(),"")
            with self.assertRaisesRegex(ValueError,"config"):
                namespace["main"]("report")

    def test_closed_week_in_utc_even_at_dst_and_on_monday(self):
        for day in (30, 31):
            self.assertEqual(weekly.closed_week(datetime(2026, 3, day, tzinfo=timezone.utc)), WINDOW)

    def test_container_access_is_a_metadata_head_and_transport_failures_keep_their_reason(self):
        source=weekly.AzureSource(None)
        source.opener=MagicMock()
        response=source.opener.open.return_value.__enter__.return_value
        response.status=200
        response.read.return_value=b""
        with patch.object(source,"token",return_value="fixture"):
            self.assertEqual(source.container_metadata({"account":"seedfixture","container":"seed-lists"}),200)
            request=source.opener.open.call_args.args[0]
            self.assertEqual((request.get_method(),request.full_url.partition("?")[2]),("HEAD","restype=container"))
            for exc,state in ((weekly.socket.gaierror(),"dns_error"),(weekly.ssl.SSLError(),"tls_error"),(TimeoutError(),"source_timeout")):
                source.opener.open.side_effect=weekly.urllib.error.URLError(exc)
                with self.subTest(state=state), self.assertRaisesRegex(weekly.EvidenceGap,state) as raised:
                    source.container_metadata({"account":"seedfixture","container":"seed-lists"})
                self.assertIsNone(raised.exception.http)

    def test_allowlist_rejects_paths_connections_and_duplicate_sites(self):
        for site in ({**SITE, "resource_id": SITE["resource_id"] + "/config"},
                     {**SITE, "resource_id": SITE["resource_id"] + "?x=1"},
                     {**SITE, "telemetry": {"workspace": "any"}},
                     {**SITE, "settings": {"connectionString": "never"}}):
            with self.subTest(site=site), self.assertRaises(ValueError):
                weekly.validate_config({"identity": SUB, "sites": [site]})
        with self.assertRaises(ValueError):
            weekly.validate_config({"identity": SUB, "sites": [SITE, SITE]})

    def test_no_logs_retains_real_zero_and_http_without_inventing_failures(self):
        snapshot = weekly.collect([SITE], WINDOW, NoLogs())
        app = snapshot["apps"][0]
        self.assertEqual(app["lanes"]["requests"]["days"], [0, None, None, None, None, None, None])
        self.assertEqual(app["lanes"]["http5xx"]["days"][0], 4)
        self.assertEqual(snapshot["durable"], {"dataset":None,"status":"not_configured","jobs":[]})
        self.assertNotIn("app-example", json.dumps(snapshot))

    def test_boundaries_duplicates_and_partial_api_results_do_not_become_totals(self):
        data = metrics("Requests", [(WINDOW["start"], 2), (WINDOW["end"], 12)])
        self.assertEqual(sum(v or 0 for v in weekly.metric_lane(data, "Requests", WINDOW)["days"]), 2)
        data["value"][0]["timeseries"][0]["data"] *= 2
        with self.assertRaises(weekly.EvidenceGap):
            weekly.metric_lane(data, "Requests", WINDOW)
        with self.assertRaises(weekly.EvidenceGap):
            weekly.metric_lane({"error":{},"value":[]},"Requests",WINDOW)

    def test_metrics_and_durable_fixtures_remain_separate(self):
        with_data=weekly.durable_snapshot()
        job=with_data["durable"]["jobs"][0]
        self.assertEqual((job["expected"],job["not_recorded"],job["duplicates"],job["manual"]),(5,1,1,1))
        runs=job["runs"]
        self.assertEqual([r["outcome"] for r in runs],["success","cancelled","success","timeout","unknown","failure"])
        self.assertEqual([r["duration_ms"] for r in runs],[90000,45000,35000,180000,None,52000])
        self.assertEqual((runs[3]["start_lag_s"],runs[3]["manifest"]["dependencies"]),
                         (60,[{"name":"seed-index","state":"timeout","ms":1600}]))
        self.assertEqual(runs[4]["integrity"],"missing_final")
        self.assertEqual(runs[5]["manifest"],{"status":"digest_mismatch"})
        info=weekly.coverage(with_data)
        self.assertEqual(info["container_metadata"],{"status":"not_attempted","http":None})
        proof=info["functions"]["catalog-refresh"]
        self.assertEqual((proof["records_read"],proof["table_http"],proof["blob_reads"],proof["manifests_verified"]),(12,None,{"ok":5},4))
        self.assertIsNone(job["missing"])
        limited=weekly.durable_snapshot(telemetry=False)
        self.assertEqual(limited["durable"]["status"],"not_configured")
        self.assertEqual(with_data["apps"],limited["apps"])
        self.assertEqual(sum(limited["apps"][-1]["lanes"]["http5xx"]["days"]),9)

    def test_same_week_reuse_does_not_overwrite_or_mix_synthetic_and_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            real = weekly.collect([SITE], WINDOW, NoLogs())
            first = weekly.write_report(real, path)
            second = weekly.write_report(real, path)
            sample = weekly.demo_snapshot(WINDOW)
            demo = weekly.write_report(sample, path)
            self.assertTrue(second["reused"])
            self.assertNotEqual(first["report_path"], demo["report_path"])
            self.assertEqual(json.loads(Path(first["snapshot_path"]).read_text(encoding="utf-8")), real)

    def test_verified_manifest_controls_distinguish_intent_effect_action_and_process_errors(self):
        job=weekly.durable_snapshot()["durable"]["jobs"][0]
        regular,cancelled,retry,timeout,unfinished,unverified=job["runs"]
        self.assertEqual(timeout["baseline"],{"n":10,"median_ms":85000,"ratio":2.12})
        self.assertIsNone(cancelled["baseline"])
        self.assertEqual(timeout["controls"],{
            "input":{"value":3,"bounds":None,"status":"no_basis"},
            "output":{"value":1,"bounds":[2,5],"status":"below"},
            "warnings":{"value":1,"bounds":[0,0],"status":"above"},
            "delete_candidates":{"value":3,"bounds":[0,2],"status":"above"},
            "applied_deletes":{"value":0,"bounds":[0,0],"status":"within"},
            "action_errors":{"value":1,"bounds":[0,1],"status":"within"},
            "process_errors":{"value":None,"bounds":[0,1],"status":"not_reported"}})
        self.assertEqual(cancelled["controls"]["process_errors"],{"value":2,"bounds":[0,1],"status":"above"})
        self.assertEqual(cancelled["controls"]["action_errors"]["value"],0)
        self.assertEqual(regular["controls"]["process_errors"],{"value":0,"bounds":[0,1],"status":"within"})
        self.assertEqual(retry["controls"]["delete_candidates"],{"value":2,"bounds":[0,2],"status":"within"})
        self.assertEqual(retry["controls"]["applied_deletes"],{"value":1,"bounds":[0,0],"status":"above"})
        self.assertEqual((unfinished["controls"],unverified["controls"]),({},{}))


if __name__ == "__main__":
    unittest.main()
