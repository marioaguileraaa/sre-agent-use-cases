"""The published sample is what the tool writes today, and nobody can take it for a real bill (offline)."""
import json
import unittest

from render_sample import FOLDER, STEM, documents


class SampleReportTests(unittest.TestCase):
    def test_the_published_sample_is_up_to_date(self):
        expected = documents()
        self.assertEqual(sorted(p.name for p in FOLDER.iterdir()), sorted(expected))
        for name, data in expected.items():
            published = (FOLDER / name).read_bytes()
            if name.endswith((".html", ".json")):
                published = published.replace(b"\r\n", b"\n")  # a checkout may change the line endings
            self.assertTrue(published == data, f"{name} is out of date: run python tests/render_sample.py")

    def test_the_sample_says_that_it_is_simulated(self):
        page = (FOLDER / f"{STEM}.html").read_text(encoding="utf-8")
        self.assertIn("SIMULATED data as of 18 Dec 2026", page)
        self.assertNotIn("Live data", page)
        snapshot = json.loads((FOLDER / f"{STEM}-snapshot.json").read_text(encoding="utf-8"))
        self.assertEqual(snapshot["provenance"], "SIMULATED")
        self.assertTrue(all(s["name"].startswith("Contoso ") for s in snapshot["scope"]["subscriptions"]))


if __name__ == "__main__":
    unittest.main()
