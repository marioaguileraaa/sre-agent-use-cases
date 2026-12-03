import ast
from pathlib import Path
import unittest

import insights_example as example


class TeachingSourcesTest(unittest.TestCase):
    def test_synthetic_observations_keep_host_dependency_and_exception_failures_distinct(self):
        events = list(example.observations())
        self.assertEqual(len(events), 113)
        busy = [e for e in events if e["operation"] == "CatalogBusy"]
        slow = [e for e in events if e["operation"] == "CatalogSlow"]
        failed = [e for e in events if e["host_failed"]]
        self.assertEqual((len(busy), len(slow), len(failed)), (6, 4, 3))
        self.assertTrue(all(e["dependency_failed"] and e["dependency_code"] == "503" and not e["host_failed"] for e in busy))
        self.assertTrue(all(e["dependency_failed"] and e["dependency_code"] == "" and not e["host_failed"] for e in slow))
        self.assertTrue(all(e["exception"] and not e["dependency_failed"] for e in failed))

    def test_fixture_citations_identify_real_distinct_source_lines_not_made_up_snippets(self):
        candidates = [{"alias": alias, "operation": op} for op, alias in example.ALIASES.items()]
        items = example.citation_items(candidates)
        self.assertEqual({i["alias"] for i in items}, {"catalog-busy", "catalog-slow", "catalog-validation"})
        for alias in {i["alias"] for i in items}:
            pair = [i for i in items if i["alias"] == alias]
            self.assertEqual(len({i["path"] for i in pair}), 2)
            self.assertEqual(sum(i["handling"] == "calls_http" for i in pair), 1)
            for item in pair:
                root = Path(__file__).resolve().parent
                relative = Path(item["path"]).relative_to(Path(example.CODE_ROOT))
                source = (root / "example-functions" / relative).read_text(encoding="utf-8")
                symbol, = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)
                           and node.lineno <= item["line"] <= node.end_lineno]
                self.assertEqual(symbol.name, item["symbol"])
                statement = source.splitlines()[item["line"]-1].strip()
                anchor = {"calls_http": "client.get(", "handles_timeout": "except Timeout:",
                          "propagates_failure": "raise CatalogValidationError(", "returns_partial": 'state="degraded"'}
                self.assertIn(anchor[item["handling"]], statement)
                self.assertEqual(item["commit"], example.CODE_COMMIT)
        self.assertEqual(example.citation_items([{"alias":"another-job", "operation":"CatalogSlow"}]), [])
