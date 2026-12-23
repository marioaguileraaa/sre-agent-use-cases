"""Writes sample-report/: the complete report with SIMULATED data, byte for byte the same while the tool does not change.

    python tests/render_sample.py

Run it after every change of the tool; test_sample_report.py fails when the published sample is out of date."""
from unittest.mock import patch

from support import LINKS, ROOT, clock, folder, load, offline

FOLDER = ROOT / "sample-report"
STEM = "fabric-finops-simulated"


def documents():
    with folder() as here, offline(), clock(2026, 12, 22, 7, 0, 0), patch("time.monotonic", lambda: 0.0):  # the seconds of the analysis are always 0.0
        answer = load()(operation="self_test")
        names = [answer[key].replace("\\", "/").rsplit("/", 1)[1] for key in LINKS]
        return {name.replace(STEM + "-20261222T070000Z", STEM): (here / name).read_bytes() for name in names}


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True)
    for name, data in documents().items():
        (FOLDER / name).write_bytes(data)
        print(f"{len(data):>9,} bytes  sample-report/{name}")
