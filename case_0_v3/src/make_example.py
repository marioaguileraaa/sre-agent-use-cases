"""Regenerate examples/orphaned-managed-disks: the files the builder hands back for one idea, in the default and a branded design.

python src/make_example.py

Runs scaffold offline (no managed identity, so status READY), then the same tool with a fictional brand (Contoso) for the
branded report, and copies the results with stable names. Everything comes from the self-test: synthetic data, no network.
"""
import base64
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "orphaned-managed-disks"
LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 168 40" width="168" height="40">
<rect x="0" y="2" width="36" height="36" rx="10" fill="#0E5A5A"/>
<path d="M25.5 13.2a9.2 9.2 0 1 0 0 13.6" fill="none" stroke="#FF7A59" stroke-width="4.6" stroke-linecap="round"/>
<text x="46" y="28.6" font-family="Segoe UI, Arial, sans-serif" font-size="22" font-weight="700" fill="#0E5A5A" letter-spacing="-0.3">Contoso</text>
</svg>"""
BRAND = {"name": "Contoso", "primary": "#0e5a5a", "accent": "#ff7a59", "font": "nunito"}

spec_ = importlib.util.spec_from_file_location("kit", ROOT / "sre-usecase-builder-kit.py")
kit = importlib.util.module_from_spec(spec_)
spec_.loader.exec_module(kit)
os.environ.pop("AZURE_CLIENT_ID", None)
spec = json.loads((EXAMPLE / "orphaned-managed-disks-spec.json").read_text(encoding="utf-8"))
work = Path(tempfile.mkdtemp(prefix="example-"))
os.chdir(work)
result = kit.main("scaffold", json.dumps(spec))
if result.get("status") != "READY":
    sys.exit(json.dumps(result, indent=1, default=str)[:3000])
folder = work / "sre-usecase-builder" / spec["name"]
for path in folder.rglob("*"):
    if path.is_file() and not path.name.endswith(("-scaffold.json", "-case.zip")):
        target = EXAMPLE / path.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
report = Path(result["self_test_report"])
shutil.copyfile(report, EXAMPLE / "selftest-report.html")
if result.get("self_test_pdf"):
    shutil.copyfile(result["self_test_pdf"], EXAMPLE / "selftest-report.pdf")
branded = dict(spec, name=spec["name"] + "-contoso", brand=BRAND)
config, meta, errors, _ = kit._validate(branded)
assert not errors, errors
code = kit._build_code(config, meta, "data:image/svg+xml;base64," + base64.b64encode(LOGO.encode()).decode())
_, run, _ = kit._run(code, "self_test")
files = run.get("files") or {}
html = next(v for k, v in files.items() if k.endswith(".html"))
shutil.copyfile(html, EXAMPLE / "selftest-report-branded.html")
pdf = next((v for k, v in files.items() if k.endswith(".pdf")), None)
if pdf:
    shutil.copyfile(pdf, EXAMPLE / "selftest-report-branded.pdf")
print("example written to", EXAMPLE, "| verification:", json.dumps(result["verification"])[:300], "| branded pdf:", run.get("pdf"))
