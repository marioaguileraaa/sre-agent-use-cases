import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from uuid import UUID

import insights_example as fixture
import build_tool
import weekly
from code_context import agent_code_receipt


def policy():
    base = f"/subscriptions/{UUID(int=7)}/resourceGroups/fixture/providers/"
    component = base+"Microsoft.Insights/components/seed-fixture"
    return {
        "identity":str(UUID(int=2)), "sites":[{"kind":"function","resource_id":base+"Microsoft.Web/sites/seed-intake"},
                                               {"kind":"web","resource_id":base+"Microsoft.Web/sites/seed-web"}],
        "function_keys":list(fixture.ALIASES.values()), "repository_access":deepcopy(fixture.CODE_REPOSITORY),
        "insights":{"sources":[{"component_id":component,"role":"seed-functions",
                                 "functions":{alias:{"operation":op} for op,alias in fixture.ALIASES.items()}}],
                    "web_sources":[{"component_id":component,"role":"seed-web","site_alias":"web-01"}]},
        "ledger":{"account":"seedfixture","table":"SeedReceipts","container":"seed-lists","dataset":"operational",
                  "jobs":[{"key":"catalog-refresh"}]},
    }


class FixtureAzure:
    """Emulate the two query responses; there are intentionally no storage or repository methods."""
    def __init__(self):
        self.queries = []

    def definitions(self, site):
        return {k:"ok" for k in ("requests","http5xx","on_demand","always_ready")}

    def metric(self, site, name, window):
        return {"value":[{"name":{"value":name},"timeseries":[]}]}

    def query_insights(self, binding, query, window):
        self.queries.append((binding,query))
        function = "let emitterRole = 'seed-functions'" in query
        if not function and "let emitterRole = 'seed-web'" not in query:
            raise AssertionError("Unexpected emitter")
        return fixture.sample_responses(window,True)[0 if function else 1]


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2025,2,6,12,tzinfo=timezone.utc)


class InsightsWorkflowTests(unittest.TestCase):
    def test_native_second_pass_uses_frozen_first_pass_only_for_report_and_preview(self):
        for mode,closed in (("report",fixture.SAMPLE_WINDOW),("preview",fixture.EMPTY_WINDOW)):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp).resolve()
                transport=FixtureAzure()
                cfg=policy()
                with patch.object(weekly,"CONFIG",cfg), patch.object(Path,"cwd",return_value=root), \
                        patch.object(weekly,"datetime",FixedClock), patch.object(weekly,"closed_week",return_value=closed), \
                        patch.dict("sys.modules",{"azure.identity":MagicMock()}), \
                        patch.object(weekly,"AzureSource",return_value=transport) as azure:
                    first=weekly.main(mode)
                    azure.assert_called_once()
                    self.assertEqual(len(transport.queries),2)
                    self.assertEqual([b for b,_ in transport.queries],[{"component_id":cfg["insights"]["sources"][0]["component_id"]}]*2)
                    self.assertIn("dependencies",transport.queries[0][1])
                    self.assertNotIn("dependencies",transport.queries[1][1])
                    self.assertEqual(first["coverage"]["durable"],"not_configured")
                    self.assertEqual(first["code_lookup"]["roots"],[fixture.CODE_ROOT])
                    initial=Path(first["snapshot_path"]).read_bytes()
                    base={"key":first["key"],"revision":first["revision"]}
                    items=fixture.citation_items(first["code_lookup"]["candidates"])
                    self.assertEqual(len(items),6)
                    with patch.object(weekly,"AzureSource",side_effect=AssertionError("second pass used Azure")), \
                            patch.object(weekly,"collect",side_effect=AssertionError("second collection")):
                        invalid=[items[0],{**items[0],"handling":"handles_timeout"}]
                        with self.assertRaisesRegex(ValueError,"invalid_citation_pair"):
                            weekly.main(mode,json.dumps({**base,"items":invalid}))
                        retry=weekly.main(mode,json.dumps({**base,"items":[i for i in items if i["handling"]=="calls_http"]}))
                        self.assertEqual(retry["key"],first["key"])
                        args=json.dumps({**base,"items":items})
                        final=weekly.main(mode,args)
                        again=weekly.main(mode,args)
                        self.assertTrue(again["reused"])
                        self.assertEqual((final["key"],again["revision"]),(first["key"],final["revision"]))
                        self.assertNotEqual(first["revision"],final["revision"])
                        after=json.loads(Path(final["snapshot_path"]).read_bytes())
                        code=after.pop("agent_code")
                        self.assertEqual(after,json.loads(initial))
                        self.assertEqual(Path(first["snapshot_path"]).read_bytes(),initial)
                        self.assertEqual((code["source"],code["base_revision"],code["revision"]),
                                         ("agent_code_access",first["revision"],fixture.CODE_COMMIT))
                        for item in items:
                            c=next(x for x in code["functions"][item["alias"]]["citations"] if x["handling"]==item["handling"])
                            self.assertTrue(c["file_url"].endswith(f"/blob/{fixture.CODE_COMMIT}/{item['path']}#L{item['line']}"))
                            self.assertTrue(c["revision_url"].endswith("/commit/"+fixture.CODE_COMMIT))
                        with self.assertRaises(ValueError):
                            weekly.main("preview" if mode=="report" else "report",args)
                        with patch.object(weekly,"CONFIG",{**cfg,"identity":str(UUID(int=4))}),self.assertRaises(ValueError):
                            weekly.main(mode,args)
                        with self.assertRaises(ValueError):
                            weekly.main(mode,json.dumps({**base,"items":[{**items[0],"alias":"catalog-read"}]}))
                        Path(first["report_path"]).write_bytes(b"edited")
                        with self.assertRaisesRegex(ValueError,"changed"):
                            weekly.main(mode,args)
                    self.assertEqual(len(transport.queries),2)

    def test_citation_validation_enforces_limits_and_does_not_accept_synthetic_keys_as_live(self):
        policy_value=fixture.CODE_REPOSITORY
        candidates=[{"alias":"catalog-slow","operation":"CatalogSlow"}]
        a,b=fixture.citation_items(candidates)
        doc={"key":"weekly-v2-live-2025-02-03-"+"1"*12,"revision":"2"*16}
        def verify(items):
            return agent_code_receipt(json.dumps({**doc,"items":items}),policy_value,["catalog-slow"])
        verify([a,b])
        for invalid in ([a,b,a],[a,{**b,"handling":"no_handling_verified"}],[a,{**b,"path":a["path"]}],
                        [a,{**b,"handling":"calls_http"}],[a,{**b,"commit":"a"*40}],
                        [{**a,"path":"outside/client.py"}],[{**a,"line":0}],[a]*13,[]):
            with self.subTest(count=len(invalid)),self.assertRaises(ValueError):
                verify(invalid)
        with self.assertRaisesRegex(ValueError,"too_large"):
            agent_code_receipt(" "*16385,policy_value,["catalog-slow"])
        doc["key"]="weekly-v2-synthetic-2025-02-03-seed-insights"
        with self.assertRaisesRegex(ValueError,"invalid_base_key"):
            verify([a])

    def test_resource_context_transport_uses_logs_token_and_never_redirects_or_broadens_scope(self):
        cfg=policy()
        src=weekly.AzureSource(None)
        response=MagicMock(status=200,headers={});response.read.return_value=b'{"tables":[]}'
        src.opener=MagicMock();src.opener.open.return_value.__enter__.return_value=response
        binding={"component_id":cfg["insights"]["sources"][0]["component_id"]}
        with patch.object(src,"token",return_value="fixture") as token:
            src.query_insights(binding,"print n=1",fixture.SAMPLE_WINDOW)
            req=src.opener.open.call_args.args[0]
            self.assertEqual((req.method,req.full_url),("POST",weekly.LOGS_ENDPOINT+"/v1"+binding["component_id"]+"/query"))
            self.assertIn("include-permissions=true",req.get_header("Prefer"))
            token.assert_called_once_with(weekly.LOGS_AUDIENCE)
            with self.assertRaises(ValueError):
                src.read("https://example.invalid/query",query_body={"query":"print n=1"})
            src.opener.open.assert_called_once()

    def test_empty_window_preserves_inventory_and_returns_no_citations(self):
        snap=weekly.demo_snapshot(telemetry=False)
        self.assertEqual((snap["window"],snap["insights"]["status"]), (fixture.EMPTY_WINDOW,"empty"))
        self.assertEqual(set(snap["function_keys"]),set(fixture.ALIASES.values()))
        self.assertTrue(all(v["status"]=="empty" and v["requests"] is None for v in snap["insights"]["functions"].values()))
        self.assertIsNone(snap["insights"]["web_apps"]["web-01"]["requests"])
        self.assertNotIn("agent_code",snap)
        html=weekly.render(snap)
        summary=html.split('<div id="fallback">')[1].split('</table>')[0]
        self.assertIn("catalog-slow",summary)
        self.assertIn("Not observed",summary)
        self.assertNotIn("<td>0</td>",summary)

    def test_isolated_configured_tool_can_complete_both_passes_without_local_source_modules(self):
        cfg=policy()
        code=build_tool.build(cfg)
        namespace={"__name__":"__main__"}
        unavailable={name:None for name in ("code_context","insights_evidence","insights_example","durable","run_correlation")}
        with tempfile.TemporaryDirectory() as tmp, patch.dict("sys.modules",{**unavailable,"azure.identity":MagicMock()}), \
                patch.object(Path,"cwd",return_value=Path(tmp)),patch("socket.socket.connect",side_effect=AssertionError("offline only")):
            exec(compile(code,"<standalone>","exec"),namespace)
            source=FixtureAzure()
            namespace["AzureSource"]=lambda credential:source
            namespace["closed_week"]=lambda:fixture.SAMPLE_WINDOW
            first=namespace["main"]("report")
            args={k:first[k] for k in ("key","revision")}
            args["items"]=fixture.citation_items(first["code_lookup"]["candidates"])
            namespace["AzureSource"]=Mock(side_effect=AssertionError("enrichment must not construct a transport"))
            final=namespace["main"]("report",json.dumps(args))
            self.assertEqual(len(source.queries),2)
            self.assertEqual(final["coverage"]["agent_code"]["aliases"],["catalog-busy","catalog-slow","catalog-validation"])
            self.assertEqual(final["key"],first["key"])
            self.assertNotEqual(first["revision"],final["revision"])
            self.assertNotIn("materialize_git",namespace)

    def test_receipt_report_does_not_query_application_insights_or_git(self):
        src=FixtureAzure()
        src.query_insights=Mock(side_effect=AssertionError("unexpected telemetry read"))
        cfg=policy();cfg.pop("ledger")
        with tempfile.TemporaryDirectory() as tmp, patch.object(weekly,"CONFIG",cfg),patch.object(Path,"cwd",return_value=Path(tmp)), \
                patch.dict("sys.modules",{"azure.identity":MagicMock()}),patch.object(weekly,"AzureSource",return_value=src):
            result=weekly.main("report_durable")
            self.assertTrue(result["key"].startswith("durable-v2-"))
            self.assertNotIn("code_lookup",result)
            self.assertNotIn("insights",json.loads(Path(result["snapshot_path"]).read_bytes()))
            src.query_insights.assert_not_called()
            with self.assertRaises(ValueError):
                weekly.main("report_durable","{}")
