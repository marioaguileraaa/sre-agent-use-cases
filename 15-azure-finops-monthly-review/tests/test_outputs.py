import csv
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from support import TOOL, load_tool


class SelfTestOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_tool("finops_outputs")
        cls.cwd = os.getcwd()
        cls.work = Path(tempfile.mkdtemp(prefix="finops-test-"))
        os.chdir(cls.work)
        cls.network = patch("socket.socket.connect", side_effect=AssertionError("unexpected network access"))
        cls.network.start()
        cls.result = cls.tool.main(operation="self_test")
        cls.snapshot = json.loads(Path(cls.result["snapshot_path"]).read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.network.stop()
        os.chdir(cls.cwd)
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_self_test_writes_five_files_without_configuration(self):
        r = self.result
        self.assertEqual((r["status"], r["provenance"], r["artifact_status"]), ("ok", "SIMULATED", "written"))
        for key in ("report_path", "snapshot_path", "findings_csv_path", "costs_csv_path", "projects_csv_path"):
            path = Path(r[key])
            self.assertTrue(path.is_file(), key)
            stem = path.name.split(".")[0]
            for suffix in ("-snapshot", "-findings", "-cost-by-resource", "-cost-by-project"):
                stem = stem.replace(suffix, "")
            self.assertTrue(self.tool.STEM_RX.fullmatch(stem))
        self.assertLessEqual(self.tool.response_bytes(r), self.tool.TRANSPORT_BYTES)
        self.assertGreater(r["kpis"]["savings_month"], 0)
        self.assertEqual(r["sharing_mode"], "local_files_only")

    def test_html_is_self_contained_and_printable(self):
        page = Path(self.result["report_path"]).read_text(encoding="utf-8")
        self.assertIn("Content-Security-Policy", page)
        self.assertIn("default-src 'none'", page)
        self.assertIn('<html lang="en">', page)
        self.assertIn("@page{size:A4", page)
        self.assertIn("SIMULATED data as of 18 ", page)
        self.assertEqual(page.count("SIMULATED data (self-test)"), 2)  # the footer on screen and on every printed page
        self.assertNotIn("Internal use", page)
        self.assertNotRegex(page, r"<link\b|<img[^>]+src=\"https?:|<script[^>]+src=|@import|url\(https?:")
        for href in re.findall(r'href="(https?://[^"]+)"', page):
            self.assertTrue(href.startswith(("https://portal.azure.com/", "https://learn.microsoft.com/")), href)
        order = [page.index(f'<section class="sec" id="{section}"') for section in ("actions", "budgets", "trend", "breakdown", "projects", "ai", "changes", "savings", "guardrails", "allocation", "register", "coverage")]
        self.assertEqual(order, sorted(order))
        for text in ("Who must act now", "Department head and Finance", "Recommended alerts", "Who is notified", "Cost guardrails", "it never stops or changes a resource", "Likely cause", "Owner: ", "gpt-5.4-mini", "This agent (sre-agent-platform) cost"):
            self.assertIn(text, page)

    def test_the_simulated_estate_shows_every_situation_of_budgets_and_guardrails(self):
        s = self.snapshot
        self.assertEqual({b["step"] for b in s["budgets"]}, {"actual_100", "forecast_110", "actual_80", "forecast_90", "actual_50", ""})
        self.assertEqual({b["level"] for b in s["budgets"]}, {"subscription", "resource_group", "tag"})
        self.assertTrue(any(b["forecast"] is None and b["status"] == "ok" for b in s["budgets"]))
        self.assertTrue(any(len(b["missing"]) == 5 for b in s["budgets"]) and any(not b["missing"] and b["status"] != "ended" for b in s["budgets"]))
        self.assertEqual({x["state"] for x in s["guardrails"]["policies"]}, {"deny", "audit", "not_enforced", "none"})
        self.assertTrue(s["budget_control"]["older_alerts"] and s["budget_control"]["active_alerts"] and s["no_budget"])
        spent = {b["name"]: b["spent"] for b in s["budgets"]}
        self.assertTrue(all(a["spend"] == spent[a["budget"]] for a in s["cost_alerts"] if a["current"]))  # an alert carries the spend of today
        with Path(self.result["findings_csv_path"]).open(encoding="utf-8-sig", newline="") as stream:
            findings = list(csv.DictReader(stream))
        self.assertTrue({"budget", "governance"} <= {f["category"] for f in findings})
        self.assertIn("Over budget: budget-rg-dev-apps", [f["title"] for f in findings])

    def test_the_demo_looks_the_same_on_any_day(self):
        steps = []
        for moment in (datetime(2027, 1, 18, 12, tzinfo=timezone.utc), datetime(2027, 2, 2, 9, tzinfo=timezone.utc), datetime(2028, 2, 29, 23, tzinfo=timezone.utc)):
            with patch.object(self.tool, "utc_now", return_value=moment):
                out = self.tool.main(operation="self_test", view="alerts")
            steps.append([(r["budget"], r.get("crossed", "").split(",")[0]) for r in out["rows"][:4]])
        self.assertEqual(steps[0], steps[1])
        self.assertEqual(steps[0], steps[2])

    def test_every_view_of_the_demo_fits_the_answer_and_says_that_it_is_simulated(self):
        for view in self.tool.VIEWS[1:]:
            with self.subTest(view=view):
                out = self.tool.main(operation="self_test", view=view, limit=50)
                self.assertEqual((out["operation"], out["provenance"]), ("self_test", "SIMULATED"))
                self.assertLessEqual(self.tool.response_bytes(out), self.tool.TRANSPORT_BYTES)
                self.assertTrue(out["rows"])
        out = self.tool.main(operation="self_test", view="alerts")
        shown = [r["budget"] for r in out["rows"]] + out.get("not_shown", "").split(", ")
        self.assertEqual(sorted(x for x in shown if x), sorted(b["name"] for b in self.snapshot["budgets"]))  # what does not fit is still named
        self.assertTrue(all(r.get("told") or r.get("notifies") for r in out["rows"]))

    def test_csv_files_are_guarded_against_formula_injection(self):
        self.assertEqual(self.tool.csv_cell("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(self.tool.csv_cell("-cmd"), "'-cmd")
        self.assertEqual(self.tool.csv_cell(-13.184), "-13.18")  # a negative amount stays a number in a spreadsheet
        rows = Path(self.result["findings_csv_path"]).read_text(encoding="utf-8-sig").splitlines()
        self.assertTrue(rows[0].startswith("severity,category,title"))
        self.assertGreater(len(rows), 5)

    def test_snapshot_round_trips_and_query_views_fit_the_transport_budget(self):
        snapshot = json.loads(Path(self.result["snapshot_path"]).read_text(encoding="utf-8"))
        self.assertEqual((snapshot["provenance"], snapshot["version"]), ("SIMULATED", self.tool.TOOL_VERSION))
        self.assertEqual(len(snapshot["scope"]["subscriptions"]), 3)
        self.assertTrue(snapshot["unusual"] and snapshot["jumps"] and snapshot["new"] and snapshot["budgets"] and snapshot["no_budget"])
        for view in self.tool.VIEWS:
            out = self.tool.query_view(snapshot, {"view": view, "limit": 50})
            self.assertLessEqual(self.tool.response_bytes(out), self.tool.TRANSPORT_BYTES, view)
            self.assertTrue(out["rows"], view)

    def test_names_are_escaped_in_the_html(self):
        snapshot = json.loads(Path(self.result["snapshot_path"]).read_text(encoding="utf-8"))
        evil = '<img src=x onerror="alert(1)">'
        snapshot["resources"][0]["name"] = snapshot["budgets"][0]["name"] = snapshot["cost_alerts"][0]["budget"] = snapshot["guardrails"]["policies"][0]["scopes"][0] = evil
        snapshot["budgets"][0]["emails"] = [evil]
        page = self.tool.render_html(snapshot)
        self.assertNotIn(evil, page)
        self.assertGreaterEqual(page.count("&lt;img src=x"), 5)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool("finops_contract")

    def test_placeholders_return_configuration_required(self):
        result = self.tool.main()
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error"]["code"], "configuration_required")
        self.assertTrue(result["read_only"])

    def test_parameters_are_validated(self):
        self.assertEqual(self.tool.main(operation="delete")["error"]["code"], "invalid_parameter")
        for refused in ({"operation": "report", "view": "alerts"}, {"operation": "report", "limit": 5}, {"operation": "self_test", "limit": 5}, {"operation": "self_test", "project": "Shop"}):
            self.assertEqual(self.tool.main(**refused)["error"]["code"], "invalid_combination", refused)
        self.assertEqual(self.tool.main(operation="query", limit=500)["error"]["code"], "invalid_parameter")

    def test_native_links_point_to_the_thread_files(self):
        thread = "0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b"
        root = Path(f"/root/sreagent/terminalRoot/tmp/ThreadFiles/{thread}")
        stem = "finops-review-2026-10-20261103T070000Z-0a1b2c3d"
        paths = {k: root / self.tool.OUTPUT_DIRECTORY / (stem + v) for k, v in self.tool.ARTIFACT_SUFFIXES.items()}
        links = self.tool.sharing_fields(root, paths, stem)
        self.assertEqual(links["sharing_mode"], "native_ui")
        self.assertEqual(links["report_url"], f"/api/files/tmp/ThreadFiles/{thread}/finops-review-reports/{stem}.html")

    def test_the_agent_reads_the_links_before_the_figures(self):
        thread = Path("/root/sreagent/terminalRoot/tmp/ThreadFiles/0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b")
        stem = "finops-review-2026-10-20261103T070000Z-0a1b2c3d"
        today = self.tool.self_test_today(datetime(2026, 11, 20, tzinfo=timezone.utc))
        config = dict(self.tool.validate_config(self_test=True), subscriptions=[s for s, _ in self.tool.SELF_TEST_SUBS])
        snapshot = self.tool.run_review(config, datetime(2026, 11, 20, 7, tzinfo=timezone.utc), self.tool.SelfTestOpener(self.tool.review_periods(today)), "SIMULATED", "", today)
        out = self.tool.report_envelope(snapshot, {k: thread / self.tool.OUTPUT_DIRECTORY / (stem + v) for k, v in self.tool.ARTIFACT_SUFFIXES.items()}, thread, stem)
        self.assertEqual(list(out)[3:8], ["report_url", "snapshot_url", "findings_csv_url", "costs_csv_url", "projects_csv_url"])
        self.assertEqual([k for k in out if k.endswith("_path")], [])
        self.assertGreaterEqual(len(out["top_actions"]), 3)
        self.assertIn("budgets need action", out["budget_control"])
        self.assertTrue(all(x["evidence"][-1] in ".)" or len(x["evidence"]) < 130 for x in out["top_actions"]), out["top_actions"])  # no figure is cut in the middle
        # SaveReport only finds a path of the workspace, so the folder that the agent runs in is not part of it
        file = f"tmp/ThreadFiles/{thread.name}/finops-review-reports/{stem}-live.html"
        self.assertEqual(out["live_report"], {"name": "Azure FinOps review (finops-reviewer, simulated data)", "description": self.tool.TEXT["live_note_sim"], "file": file})
        for place in ("/root/sreagent", "/usr"):
            self.assertEqual(self.tool.live_report(snapshot, Path(f"{place}/terminalRoot/tmp/ThreadFiles/{thread.name}"), stem)["file"], file, place)
        # another run gives the same name and description: that is how the next review finds its report
        live = [self.tool.live_report(dict(snapshot, provenance="LIVE"), thread, name) for name in (stem, stem.replace("2026-10", "2026-11"))]
        self.assertEqual([(x["name"], x["description"]) for x in live], [("Azure FinOps review (finops-reviewer)", "Monthly Azure FinOps review, made by generate-azure-finops-review. Each run updates it.")] * 2)
        self.assertIsNone(self.tool.live_report(snapshot, Path("/tmp/elsewhere"), stem))
        self.assertLessEqual(self.tool.response_bytes(out), self.tool.TRANSPORT_BYTES)
        # with a long cause in each action, the three of them are still there
        cause = "aks-prod-weu/nodepool1 went from Standard_D4s_v5 to Standard_D8s_v5 on 10 Nov 2026, 09:05 UTC, by platform-operations@example.com (medium confidence)."
        rises = dict(snapshot, actions=[dict(f, category="anomaly", cause=cause) for f in snapshot["actions"]])
        out = self.tool.report_envelope(rises, {k: thread / self.tool.OUTPUT_DIRECTORY / (stem + v) for k, v in self.tool.ARTIFACT_SUFFIXES.items()}, thread, stem)
        self.assertEqual([x["likely_cause"] for x in out["top_actions"]], [cause] * 3)
        self.assertIn("first_budget", out)
        self.assertLessEqual(self.tool.response_bytes(out), self.tool.TRANSPORT_BYTES)

    def test_a_repeated_request_is_only_news_when_something_is_missing(self):
        for status, expected in (("ok", None), ("partial", 3)):
            snapshot = {"coverage": {"status": status, "throttled": 3, "sources": [], "other_currency_subscriptions": []}, "scope": {"subscriptions": ["a"]}}
            self.assertEqual(self.tool.compact_coverage(snapshot).get("throttled"), expected, status)

    def test_the_cause_keeps_its_confidence_when_the_answer_is_short(self):
        first = "aks-prod-weu/a-node-pool-with-a-long-name went from Standard_D4s_v5 to Standard_D8s_v5 on 10 Nov 2026, 09:05 UTC, by platform-operations@example.com (high confidence)."
        finding = {"severity": "high", "category": "anomaly", "title": "T", "evidence": "E.", "saving": None, "scope": "", "owner": ""}
        self.assertGreater(len(first), 130)
        for cause, expected in ((first + " 2 more changes in those days.", first), (first, first), ("No change found: probably usage.", "No change found: probably usage.")):
            self.assertEqual(self.tool.compact_finding(dict(finding, cause=cause), 130)["likely_cause"], expected)

    def test_the_report_of_the_portal_is_an_extra_that_never_loses_the_review(self):
        folder = Path(tempfile.mkdtemp(prefix="finops-live-")).resolve() / "0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b"
        folder.mkdir()
        before = os.getcwd()
        try:
            os.chdir(folder)
            with patch.object(self.tool, "THREAD_ROOT_RX", re.compile(r".*/([0-9a-f-]{36})")):
                result = self.tool.main(operation="self_test")
                self.assertTrue(result["live_report"]["file"].startswith(f"tmp/ThreadFiles/{folder.name}/finops-review-reports/finops-review-"), result["live_report"])
                page = (folder / result["live_report"]["file"].split(folder.name + "/")[1]).read_text(encoding="utf-8")
                self.assertIn("nonce-{REPORT_NONCE}", page)
                self.assertEqual(len([k for k in result if k.endswith("_url")]), 5)  # it is not a sixth file for the user
                with patch.object(self.tool, "to_live", side_effect=ValueError("no")):
                    result = self.tool.main(operation="self_test")
            self.assertEqual((result["status"], result["artifact_status"], "live_report" in result), ("ok", "written", False))
            self.assertEqual(len(list((folder / "finops-review-reports").iterdir())), 11)
        finally:
            os.chdir(before)
            shutil.rmtree(folder.parent, ignore_errors=True)

    def test_the_page_for_the_portal_keeps_the_content_and_has_no_inline_style(self):
        page = ('<html><head><meta http-equiv="Content-Security-Policy" content="old"><style>.a{color:red}</style></head><body><p class="a" style="width:5%; color:var(--x)" title="1 &gt; 0">One</p>'
                '<i style="width:5%; color:var(--x)"></i><i style="content:&quot;a&quot;">style="kept"</i><script>var s="<p style=\'x\'>"</script></body></html>')
        live = self.tool.to_live(page, (".print", "#export"))
        self.assertIn('<p class="a" data-ls="0" title="1 &gt; 0">One</p><i data-ls="0"></i><i data-ls="1">style="kept"</i><script nonce="{REPORT_NONCE}">var s="<p style=\'x\'>"</script>', live)
        self.assertIn('<style nonce="{REPORT_NONCE}">[data-ls="0"]{width:5%!important;color:var(--x)!important}[data-ls="1"]{content:"a"!important}.print,#export{display:none!important}</style></head>', live)
        self.assertIn("script-src 'nonce-{REPORT_NONCE}'", live)
        self.assertNotIn("unsafe-inline", live)
        config = dict(self.tool.validate_config(self_test=True), subscriptions=[s for s, _ in self.tool.SELF_TEST_SUBS])
        today = self.tool.self_test_today(datetime(2026, 12, 20, tzinfo=timezone.utc))
        page = self.tool.render_html(self.tool.run_review(config, datetime(2026, 12, 20, tzinfo=timezone.utc), self.tool.SelfTestOpener(self.tool.review_periods(today)), "SIMULATED", "", today))
        live = self.tool.to_live(page, self.tool.LIVE_HIDDEN)
        markup = lambda text: re.sub(r"(?s)<(style|script)\b.*?</\1>", "", text)
        self.assertNotRegex(markup(live), r"\sstyle=")
        self.assertEqual(re.sub(r"<[^>]+>", "", markup(live)), re.sub(r"<[^>]+>", "", markup(page)))
        self.assertEqual(len(re.findall(r"<(?:style|script)\b", live)), live.count('nonce="{REPORT_NONCE}"'))

    def test_sidecar_token_claims_are_recognized(self):
        import base64
        claims = {"iss": "adc-msi-sidecar", "clientId": "abc", "scp": "https://management.azure.com/.default"}
        token = "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".s"
        self.assertTrue(self.tool.claim_check(token, "abc").startswith("verified"))

    def test_every_report_text_key_exists(self):
        source = TOOL.read_text(encoding="utf-8")
        keys = set(re.findall(r'\btn?\("([a-z_0-9]+)"', source))
        missing = sorted(k for k in keys if not k.endswith("_") and k not in self.tool.TEXT)
        self.assertEqual(missing, [])
        checks = ("unattached_disk", "unused_public_ip", "stopped_vm", "deallocated_vm", "empty_plan", "orphaned_nic", "old_snapshot",
                  "idle_load_balancer", "idle_nat_gateway")
        for check in checks:
            self.assertIn("chk_" + check, self.tool.TEXT)
            self.assertIn("a_idle_" + check, self.tool.TEXT)
            self.assertIn(f"'{check}'", source)
        steps = [self.tool.alert_key(kind, value) for kind, value in self.tool.RECOMMENDED_ALERTS]
        for key in [f"pb_{step}_{part}" for step in steps for part in ("who", "do")] + [f"gr_{g['key']}{part}" for g in self.tool.GUARDRAILS for part in ("", "_why")]:
            self.assertIn(key, self.tool.TEXT)
        for prefix, values in (("sev_", self.tool.SEVERITIES), ("gs_", self.tool.POLICY_STATES + ("none", "unneeded")),
                               ("bs_", ("over", "forecast_over", "risk", "ok", "ended", "not_started")),
                               ("lvl_", ("management_group", "subscription", "resource_group", "tag", "filter")), ("st_", ("complete", "partial", "denied", "error", "skipped", "not_configured", "simulated")),
                               ("cat_", ("budget", "anomaly", "savings", "commitment", "allocation", "governance", "hygiene", "data")),
                               ("why_", tuple(self.tool.CHANGE_RANK) + ("auto", "none", "partial", "unread")), ("conf_", ("high", "medium", "low")), ("gap_", ("advisor", "idle", "cost", "none", "part")), ("a_idle_check_", ("deallocated_vm", "unattached_disk")),
                               ("metric_", ("AmortizedCost", "ActualCost")), ("pm_", ("OnDemand", "Reservation", "SavingsPlan", "Spot"))):
            for value in values:
                self.assertIn(prefix + value, self.tool.TEXT)

    def test_nothing_is_left_unformatted_in_the_report(self):
        today = self.tool.self_test_today(datetime(2026, 12, 20, tzinfo=timezone.utc))
        config = dict(self.tool.validate_config(self_test=True), subscriptions=[s for s, _ in self.tool.SELF_TEST_SUBS])
        snapshot = self.tool.run_review(config, datetime(2026, 12, 20, tzinfo=timezone.utc), self.tool.SelfTestOpener(self.tool.review_periods(today)), "SIMULATED", "", today)
        visible = re.sub(r"(?s)<(style|script)\b.*?</\1>|<[^>]+>", " ", self.tool.render_html(snapshot))
        self.assertEqual(re.findall(r"\{[a-z_]+\}|\b(?:pb|gr|gs|bc|bs|al|ch|lvl|told|own|why|conf|ai|agent)_[a-z0-9_]+", visible), [])


if __name__ == "__main__":
    unittest.main()
