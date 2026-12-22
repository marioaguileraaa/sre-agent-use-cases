"""Writes sample-report/: the complete report with SIMULATED data, byte for byte the same while the tool does not change.

    python tests/render_sample.py

Run it after every change of the tool; test_sample_report.py fails when the published sample is out of date."""
import time
import types
from datetime import datetime, timezone
from unittest.mock import patch

from support import ROOT, load_tool

FOLDER = ROOT / "sample-report"
STEM = "finops-review-simulated"
MOMENT = datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc)


def documents():
    tool = load_tool("finops_sample")
    clock = types.SimpleNamespace(monotonic=lambda: 0.0, time=time.time, sleep=lambda seconds: None)
    with patch.object(tool, "time", clock):  # the seconds of each read are always 0.0
        today = tool.self_test_today(MOMENT)
        config = dict(tool.validate_config(self_test=True), subscriptions=[sub for sub, _ in tool.SELF_TEST_SUBS])
        snapshot = tool.run_review(config, MOMENT, tool.SelfTestOpener(tool.review_periods(today)), "SIMULATED", "", today)
        contents = tool.build_documents(snapshot, tool.resources_for_csv(snapshot), "", STEM)
    return {STEM + tool.ARTIFACT_SUFFIXES[key]: data for key, data in contents.items()}


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True)
    for name, data in documents().items():
        (FOLDER / name).write_bytes(data)
        print(f"{len(data):>9,} bytes  sample-report/{name}")
