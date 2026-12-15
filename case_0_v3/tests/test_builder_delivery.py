"""Offline regression tests for honest live readiness and preview-first delivery."""
import copy
import importlib.util
import json
import os
import re
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("builder_delivery_kit", ROOT / "sre-usecase-builder-kit.py")
kit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(kit)


def receipt(name, rows=1, columns=("id",), status="OK"):
    return {"id": name, "status": status, "rows": rows, "columns": [{"name": c} for c in columns]}


class BuilderDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old = Path.cwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, old)
        self.spec = {
            "name": "delivery-check", "title": "Delivery check", "description": "Review resources",
            "sources": [{"id": name, "type": "resource_graph", "query": "resources | project id"} for name in ("items", "count_only")],
            "rules": [{"id": "flag", "dataset": "items", "when": {"field": "id", "op": "not_empty"}}],
            "kpis": [{"id": "total", "dataset": "count_only", "label": "Rows", "agg": "count"}],
            "keys": {"items": ["id"]},
        }

    def scaffold(self, discover, spec=None, extra_warnings=(), permissions=()):
        spec = copy.deepcopy(spec or self.spec)
        config, _, errors, _ = kit._validate(copy.deepcopy(spec))
        self.assertEqual(errors, [])
        selftest = {"status": "SIMULATED", "files": {"sample.html": "/sample.html", "sample.pdf": "/sample.pdf"},
                    "kpis": [], "pdf": "OK"}
        runs = []

        def run(code, mode):
            runs.append(mode)
            return {}, discover if mode == "discover" else selftest, 0

        with ExitStack() as stack:
            for name, value in {
                "_live_possible": True, "_env_cached": {"status": "OK"}, "_brand_resolve": "",
                "_build_code": "CONFIG = {}\n\ndef main():\n    return {}\n", "_lint": {"status": "PASS", "errors": []},
                "_rule_coverage": (["flag"], []), "_permissions": list(permissions),
            }.items():
                stack.enter_context(mock.patch.object(kit, name, return_value=value))
            stack.enter_context(mock.patch.object(kit, "_run", side_effect=run))
            if extra_warnings:
                real_validate = kit._validate

                def validate(value):
                    c, m, e, w = real_validate(value)
                    return c, m, e, w + list(extra_warnings)

                stack.enter_context(mock.patch.object(kit, "_validate", side_effect=validate))
            result = kit._scaffold(spec)
        folder = Path.cwd() / "sre-usecase-builder" / spec["name"]
        full = json.loads((folder / f"{spec['name']}-scaffold.json").read_text(encoding="utf-8"))
        self.assertLessEqual(kit._size(result), kit.RESULT_BUDGET)
        self.assertEqual(result["case_zip"]["name"], spec["name"] + "-case.zip")
        self.assertEqual(result["case_zip"]["url"], full["iac"]["zip"])
        self.assertNotIn("blocks", result)
        self.assertIn("Do not fetch all pages", result["next"])
        return result, full, runs, config

    def test_each_expected_source_requires_nonempty_live_input(self):
        cases = [
            ("all-real", [receipt("items"), receipt("count_only")], "READY_LIVE_VERIFIED"),
            ("empty-unreferenced", [receipt("items"), receipt("count_only", rows=0)], "READY"),
            ("empty-with-columns", [receipt("items", rows=0), receipt("count_only")], "READY"),
            ("all-empty", [receipt("items", rows=0, columns=()), receipt("count_only", rows=0, columns=())], "READY"),
            ("missing-receipt", [receipt("items")], "READY"),
            ("no-receipts", [], "READY"),
            ("failed-unreferenced", [receipt("items"), receipt("count_only", status="FORBIDDEN")], "READY_LIVE_ISSUES"),
            ("missing-field", [receipt("items", columns=("name",)), receipt("count_only")], "READY_LIVE_ISSUES"),
            ("rows-but-no-required-columns", [receipt("items", columns=()), receipt("count_only")], "READY_LIVE_ISSUES"),
        ]
        for label, sources, expected in cases:
            with self.subTest(label=label):
                result, full, _, _ = self.scaffold({"status": "OK", "sources": sources})
                self.assertEqual(result["status"], expected)
                self.assertEqual(len(full["live_evidence"]), 2)
                if label.startswith("empty") or label == "all-empty":
                    self.assertTrue(any("not a permission failure" in w for w in full["warnings"]))

    def test_empty_or_incomplete_result_is_not_vacuously_verified(self):
        for live in ({}, {"status": "OK"}, {"status": "OK", "sources": [receipt("unexpected")]}):
            with self.subTest(live=live):
                result, full, _, _ = self.scaffold(live)
                self.assertEqual(result["status"], "READY")
                self.assertEqual([x["status"] for x in full["live_evidence"]], ["NO_EVIDENCE", "NO_EVIDENCE"])

    def test_no_field_references_still_need_rows_and_receipts(self):
        config = {"sources": [{"id": "count_only"}]}
        self.assertEqual(kit._referenced_fields(config), {})
        self.assertEqual(kit._field_check(config, {"sources": []})[0]["status"], "NO_EVIDENCE")
        for count, expected in [(0, "NO_ROWS"), (1, "OK"), (None, "NO_EVIDENCE"), (True, "NO_EVIDENCE"), (-1, "NO_EVIDENCE")]:
            with self.subTest(count=count):
                live = {"sources": [receipt("count_only", rows=count, columns=())]}
                self.assertEqual(kit._field_check(config, live)[0]["status"], expected)

    def test_real_failures_are_distinct_from_empty_success(self):
        for live in ({"status": "CRASH", "error": "collector failed"},
                     {"status": "PARTIAL", "sources": [receipt("items"), receipt("count_only", status="FORBIDDEN")]}):
            result, _, _, _ = self.scaffold(live)
            self.assertEqual(result["status"], "READY_LIVE_ISSUES")

    def test_zero_findings_does_not_invalidate_real_input(self):
        live = {"status": "OK", "sources": [receipt("items"), receipt("count_only")], "findings": []}
        result, _, _, _ = self.scaffold(live)
        self.assertEqual(result["status"], "READY_LIVE_VERIFIED")

    def test_pending_inputs_prevent_discover_but_keep_zip_and_preview(self):
        spec = copy.deepcopy(self.spec)
        spec["sources"][0]["subscriptions"] = ["<subscription id>"]
        result, full, runs, _ = self.scaffold({"status": "OK"}, spec)
        self.assertEqual(result["status"], "READY_WITH_INPUTS")
        self.assertNotIn("discover", runs)
        self.assertTrue(full["pending_inputs"])
        self.assertIn("-WhatIf", result["preview"]["command"])

    def test_budget_keeps_complete_zip_identity_and_simulated_sample(self):
        spec = dict(self.spec, name="a" * 32, brand={"name": "Test brand " + "x" * 2000})
        permissions = [{"status": "TO_GRANT", "need": "role " + "n" * 100, "scope": "/" + "s" * 200,
                        "why": "source read", "command": "az example"}] * 20
        result, full, _, _ = self.scaffold({"status": "OK", "sources": []}, spec, ["warning " + "x" * 5000] * 100, permissions)
        self.assertGreater(result["warning_count"], 100)
        self.assertEqual(result["self_test_label"], "SIMULATED sample; not live evidence")
        self.assertEqual(result["self_test_report"], "/sample.html")
        self.assertEqual(json.dumps(result).count(json.dumps(full["iac"]["zip"])), 1)
        self.assertTrue(result.get("details_omitted") or result["summary_limited"])
        setup = (Path(result["case_zip"]["url"]).parent / (spec["name"] + "-SETUP.md")).read_text(encoding="utf-8")
        self.assertIn("warning " + "x" * 5000, setup)
        with mock.patch.object(kit, "RESULT_BUDGET", kit._size(result) - 1):
            fallback, _, _, _ = self.scaffold({"status": "OK", "sources": []}, spec, ["warning " + "x" * 5000] * 100, permissions)
            self.assertTrue(fallback["details_omitted"])

    def test_zip_preview_and_manual_paging_have_no_side_effects(self):
        result, full, runs, _ = self.scaffold({"status": "OK", "sources": [receipt("items"), receipt("count_only")]})
        self.assertEqual(runs, ["discover", "self_test"])
        with zipfile.ZipFile(result["case_zip"]["url"]) as archive:
            text = archive.read("delivery-check/README.md").decode()
            setup = archive.read("delivery-check/delivery-check-SETUP.md").decode()
            self.assertIn("Create", archive.read("delivery-check/delivery-check-BUILDER-BLOCKS.md").decode())
        for doc in (text, setup, kit._answer_md(full)):
            blocks = re.findall(r"```powershell\n(.*?)```", doc, re.S)
            preview = [b for b in blocks if "-WhatIf" in b]
            execute = [b for b in blocks if "./iac/deploy.ps1" in b and "-WhatIf" not in b]
            self.assertEqual(len(preview), 2)
            self.assertEqual(len(execute), 2)
            self.assertTrue(all(b.count("./iac/deploy.ps1") == 1 for b in preview + execute))
            self.assertTrue(all("git clone" not in b and "Expand-Archive" not in b for b in preview + execute))
            self.assertTrue(all("<agent" not in b and "<download" not in b for b in blocks))
            self.assertIn("costs", doc)
        pages = []
        number = 1
        while True:
            part = kit._get(f"delivery-check/answer/{number}")
            self.assertEqual(part["status"], "OK")
            self.assertLessEqual(kit._size(part), 4000)
            pages.append(part["content"])
            if part["next"] == "complete":
                break
            number += 1
        self.assertEqual("".join(pages), kit._answer_md(full))
        self.assertIn("### Block 4", "".join(pages))

    def test_both_install_routes_keep_compatible_specialist_description(self):
        module_spec = importlib.util.spec_from_file_location("builder_install", ROOT / "deploy-to-sre-agent.py")
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        case = json.loads((ROOT / "iac" / "case.json").read_text(encoding="utf-8"))
        self.assertEqual(case["agents"][0]["handoffDescription"], module.AGENT_HANDOFF)
        self.assertIn("Not for running an existing report", module.AGENT_HANDOFF)
        self.assertIn("supply the spec", module.AGENT_HANDOFF)


if __name__ == "__main__":
    unittest.main()
