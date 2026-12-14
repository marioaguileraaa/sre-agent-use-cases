"""Local tests for sre-usecase-builder-kit: every recipe must scaffold to READY with a passing self_test."""
import copy
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kit", ROOT / "sre-usecase-builder-kit.py")
kit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kit)
os.environ.pop("AZURE_CLIENT_ID", None)
FILL = {"<workspace customerId>": "00000000-0000-0000-0000-000000000001", "<subscription id>": "00000000-0000-0000-0000-000000000002"}


def fill(obj):
    if isinstance(obj, dict):
        return {k: fill(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill(v) for v in obj]
    if isinstance(obj, str):
        for a, b in FILL.items():
            obj = obj.replace(a, b)
        obj = obj.replace("https://<tenant>.sharepoint.com/sites/<site>", "https://contoso.sharepoint.com/sites/ops")
        obj = obj.replace("<library folder, e.g. Shared Documents/Certificates>", "Certificates").replace("<folder for reports>", "Reports/certs")
    return obj


failures = 0
work = Path(tempfile.mkdtemp(prefix="kit-test-"))
os.chdir(work)
cat = kit.main("catalog")
assert cat["status"] == "OK" and len(cat["recipes"]) >= 6
BUDGET = 4000


def budget(label, res):
    global failures
    size = len(json.dumps(res, ensure_ascii=False, default=str))
    if size > BUDGET:
        failures += 1
        print(f"FAIL budget {label}: {size} chars")
    return size


print(f"PASS catalog index {budget('catalog', cat)} chars")
for topic in ["spec", "operators", "graph", "sharepoint_file", "all", "nope"]:
    budget("catalog " + topic, kit.main("catalog", topic))
recipes = []
for item in cat["recipes"]:
    detail = kit.main("catalog", item["name"])
    budget("catalog " + item["name"], detail)
    recipes.append({"name": item["name"], "spec": detail["spec"]})
for recipe in recipes:
    for variant, s in (("raw", copy.deepcopy(recipe["spec"])), ("filled", fill(copy.deepcopy(recipe["spec"])))):
        r = kit.main("scaffold", json.dumps(s))
        size = budget(f"scaffold {recipe['name']}", r)
        ok = r["status"] in ("READY", "READY_WITH_INPUTS")
        if variant == "filled" and r["status"] != "READY":
            ok = False
        fired = r.get("verification", {}).get("self_test", "")
        print(f"{'PASS' if ok else 'FAIL'} {recipe['name']:28s} {variant:6s} {r['status']:18s} {size:5d}ch {fired[:90]}")
        if not ok:
            failures += 1
            print(json.dumps({k: r.get(k) for k in ("errors", "stage", "self_test", "lint", "verification")}, indent=1, default=str)[:3000])
        for w in r.get("warnings", []):
            if "never fired" in w:
                failures += 1
                print("   FAIL", w)
# get: every part fits and pages reassemble the full content
name = recipes[1]["spec"]["name"]
for part in kit.GET_PARTS:
    first = kit.main("get", f"{name}/{part}")
    budget(f"get {part}", first)
    text, pages = first.get("content", ""), first.get("pages", 0)
    for p in range(2, pages + 1):
        nxt = kit.main("get", f"{name}/{part}/{p}")
        budget(f"get {part}/{p}", nxt)
        text += nxt["content"]
    ok = first["status"] == "OK" and len(text) > 20
    if part == "code":
        ok = ok and text == (work / "sre-usecase-builder" / name / f"run-{name}.py").read_text(encoding="utf-8")
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'} get {part:12s} pages={pages} chars={len(text)}")
bad_get = kit.main("get", "nope/answer")
failures += bad_get["status"] != "NOT_FOUND"
# generated guides describe today's portal (Build + configure > Agent Canvas), not the retired Builder and Settings paths
folder = work / "sre-usecase-builder" / name
docs = [(folder / f"{name}-{kind}.md").read_text(encoding="utf-8") for kind in ("SETUP", "BUILDER-BLOCKS")]
docs.append(kit._answer_md(json.loads((folder / f"{name}-scaffold.json").read_text(encoding="utf-8"))))
stale = sorted({old for old in ("Builder >", "Settings >", "Custom Agent", "Create (arrow)", "/agent " + name) for d in docs if old in d})
ok = not stale and all("Build + configure > Agent Canvas" in d for d in docs)
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} SETUP, BUILDER-BLOCKS and answer use today's portal labels {stale}")
# lint negative cases
bad = {"eval": "def main(x: str = ''):\n    return eval(x)\n",
       "delete": "import requests\ndef main(x: str = ''):\n    return requests.delete('https://management.azure.com/x').status_code\n",
       "method": "import requests\ndef main(x: str = ''):\n    return requests.request('DELETE', 'https://x').status_code\n",
       "nodefault": "def main(x: str):\n    return {}\n",
       "secret": "def main(x: str = ''):\n    client_secret = 'abcdefghijklmnop'\n    return {}\n",
       "subprocess": "import subprocess\ndef main(x: str = ''):\n    return {}\n"}
for label, code in bad.items():
    res = kit.main("lint", code=code)
    ok = res["status"] == "FAIL"
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'} lint-negative {label}: {res['errors'][:1]}")
good = kit.main("lint", code="import requests\ndef main(mode: str = 'report') -> dict:\n    return {'q': \"AzureActivity | where OperationNameValue endswith '/DELETE'\"}\n")
failures += good["status"] != "PASS"
print(f"{'PASS' if good['status'] == 'PASS' else 'FAIL'} lint-positive read-only query mentioning DELETE")
inv = kit.main("scaffold", json.dumps({"name": "X", "sources": [{"id": "a", "type": "nope"}], "rules": [{"id": "r", "dataset": "b", "when": {"field": "f", "op": "zz"}}]}))
failures += inv["status"] != "INVALID"
print(f"{'PASS' if inv['status'] == 'INVALID' else 'FAIL'} invalid spec -> {len(inv.get('errors', []))} errors with fixes")
# the portal's Tool Name takes 36 characters: names over 32 are rejected (the tool is run-<name>) with a shorter suggestion
long_spec = dict(fill(copy.deepcopy(recipes[0]["spec"])), name="unattached-public-ip-addresses-cost")
long_res = kit.main("scaffold", json.dumps(long_spec))
name_err = next((e for e in long_res.get("errors", []) if e["path"] == "name"), {})
suggested = name_err.get("fix", "").rsplit("e.g. ", 1)[-1]
_, edge_meta, edge_errors, _ = kit._validate(dict(long_spec, name="a" * 32))
ok = (long_res["status"] == "INVALID" and "36-character" in name_err.get("error", "") and suggested == "unattached-public-ip-addresses"
      and not edge_errors and len(edge_meta["tool"]) == 36)
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} tool name limit: 35-char name rejected (suggests {suggested}), 32-char name gives a 36-char tool")
# KPI aggregation alias written by the model ("aggregation" instead of "agg") must be normalized, not silently ignored
alias_spec = {"name": "kpi-alias-check", "description": "alias", "sources": [{"id": "rows", "type": "resource_graph", "query": "resources | project id, resourceGroup",
              "sample_rows": [{"id": "a", "resourceGroup": "rg1"}, {"id": "b", "resourceGroup": "rg1"}, {"id": "c", "resourceGroup": "rg2"}]}],
              "kpis": [{"id": "groups", "label": "Groups", "dataset": "rows", "aggregation": "distinct", "field": "resourceGroup"}],
              "rules": [{"id": "any", "dataset": "rows", "severity": "low", "when": {"field": "id", "op": "not_empty"}}], "keys": {"rows": ["id"]}}
alias_res = kit.main("scaffold", json.dumps(alias_spec))
alias_code = (work / "sre-usecase-builder" / "kpi-alias-check" / "run-kpi-alias-check.py").read_text(encoding="utf-8")
ok = alias_res["status"] in ("READY", "READY_WITH_INPUTS") and "'agg': 'distinct'" in alias_code and "'aggregation'" not in alias_code
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} kpi alias 'aggregation' normalized to 'agg'")
# ---------- report design: brand palette, logo sanitising, charts, font, PDF
from collections import Counter
il = kit._brand_palette(Counter({"#0077c8": 13, "#0b4272": 8, "#0094f6": 5, "#1b2a37": 12, "#ffd100": 2}), Counter({"#0077c8": 2, "#ffd100": 1}))
ok = il and il["primary"] == "#0b4272" and il["accent"] == "#ffd100"
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} brand palette (navy hero + yellow accent) -> {il and (il['primary'], il['accent'])}")
vs = kit._brand_palette(Counter({"#ff0033": 226, "#ed002f": 35, "#ab192d": 34, "#262626": 44}), Counter({"#ed002f": 5}))
ok = vs and vs["primary"] == "#ff0033" and vs["dark"] is None
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} brand palette (bright red -> light hero) -> {vs and (vs['primary'], vs['accent'], vs['dark'])}")
dirty = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20" onload="alert(1)"><script>alert(2)</script><a href="javascript:x"><rect width="40" height="20" fill="#ff0000"/></a><image href="https://evil/x.png"/></svg>'
clean = kit._svg_clean(dirty) or ""
ok = clean and "script" not in clean and "onload" not in clean and "javascript" not in clean and "evil" not in clean and 'viewBox="0 0 40 20"' in clean
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} svg sanitiser strips scripts, handlers and external refs")
failures += kit._svg_clean(b'<!DOCTYPE x [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>') is not None
import socket
import requests
from unittest import mock


class _Redirect:
    status_code, headers = 302, {"Location": "https://10.0.0.5/admin"}

    def close(self):
        pass


fake_dns = lambda host, *a, **k: [(0, 0, 0, "", ("10.0.0.5" if host.startswith("10.") else "93.184.216.34", 443))]
with mock.patch.object(socket, "getaddrinfo", fake_dns), mock.patch.object(requests, "get", return_value=_Redirect()) as got:
    try:
        kit._brand_get("https://www.contoso-example.com/")
        ok = False
    except ValueError as exc:
        ok = "public https" in str(exc) and got.call_count == 1
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} brand fetch refuses a redirect to a private address before requesting it")
design_spec = fill(copy.deepcopy(next(r["spec"] for r in recipes if r["name"] == "entra-app-secrets-expiry")))
design_spec.update(name="design-check", language="es", brand={"name": "Contoso Salud", "primary": "#0b4272", "accent": "#ffd100", "font": "nunito"})
res = kit.main("scaffold", json.dumps(design_spec))
html_files = sorted((work / "run-design-check").glob("selftest-*.html"))
page = html_files[-1].read_text(encoding="utf-8") if html_files else ""
payload = json.loads(page.split("<script type='application/json' id='rd'>", 1)[1].split("</script>", 1)[0]) if "id='rd'" in page else {}
items = [it for ds in payload.get("ds", []) for it in ds["items"]]
checks = {"status READY": res.get("status") == "READY", "font embedded": "@font-face{font-family:'Nunito Sans'" in page,
          "brand colours": "--hero-stripe:#ffd100" in page and "#0b4272" in page, "charts rendered": "Secrets by days to expiry" in page and "\u2264 30" in page,
          "csp without network": "default-src 'none'" in page and "connect-src" not in page and "https://" not in page.split("<script type='application/json'")[0].split("</style>")[1].replace("https://portal.azure.com", ""),
          "sidebar index with counts": "class='idx'" in page and "href='#register'" in page and "class=n>" in page,
          "every KPI count is a register filter": page.count("data-kpi=") == len(payload.get("kpis", [])) > 0 and all("kp" in it for it in items),
          "where to start with View N buttons": "id='start'" in page and "data-rule=" in page and "Ver " in page,
          "register by item with inspector": "class='rt'" in page and "id='insp'" in page and any(it["w"] == 0 for it in items) and all("x" in it and "r" in it for it in items),
          "no review section without an owner or group column": "id='review'" not in page, "changes as an event log": "class='ev'" in page,
          "receipts and unknown is not zero": "class='receipts'" in page and "nunca cuentan como cero" in page,
          "how it's calculated closed": "<details class='how'>" in page and "Cómo se calcula" in page,
          "spanish ui": "Por dónde empezar" in page and "Instantánea fechada" in page, "labels": "Days left" in json.dumps(payload, ensure_ascii=False),
          "design summary": res.get("design", {}).get("font") == "nunito"}
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} design {label}")
pdfs = sorted((work / "run-design-check").glob("selftest-*.pdf"))
print(f"INFO pdf rendered locally: {bool(pdfs)} ({res.get('verification', {}).get('self_test', '')[-60:]})")
logo = "data:image/svg+xml;base64," + __import__("base64").b64encode(clean.encode()).decode()
cfg, meta, errs, _ = kit._validate(design_spec)
code = kit._build_code(cfg, meta, logo)
ok = "BRAND_LOGO = (" in code and kit._lint(code)["status"] == "PASS"
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} logo embedded as BRAND_LOGO and lint PASS")
bad_chart = dict(design_spec, charts=[{"dataset": "secrets"}, {"dataset": "nope", "by": "x"}, {"dataset": "secrets", "by": "x", "agg": "sum"}])
inv = kit.main("scaffold", json.dumps(bad_chart))
ok = inv["status"] == "INVALID" and len([e for e in inv["errors"] if e["path"].startswith("charts")]) >= 3
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} invalid charts rejected with fixes")
hb = fill(copy.deepcopy(next(r["spec"] for r in recipes if r["name"] == "vm-heartbeat-gaps")))
hb.update(name="hb-check", language="es")
hb["rules"].insert(0, {"id": "silent_7d", "dataset": "heartbeat", "severity": "critical", "title": "Silent > 7 days",
                       "when": {"field": "HoursSilent", "op": "gt", "value": 168}, "message": "{Computer} silent for {HoursSilent} h"})
res = kit.main("scaffold", json.dumps(hb))
page = sorted((work / "run-hb-check").glob("selftest-*.html"))[-1].read_text(encoding="utf-8")
ok = "3/3 rules fired" in res.get("verification", {}).get("self_test", "") and "LastHeartbeat-0" not in page and "OSType-" not in page
failures += not ok
print(f"{'PASS' if ok else 'FAIL'} self_test spreads stacked thresholds and types columns by name -> {res.get('verification', {}).get('self_test', '')[:90]}")
cfg, meta, errs, _ = kit._validate(hb)
tool = {"__name__": "tool"}
exec(compile(kit._build_code(cfg, meta, ""), "tool.py", "exec"), tool)
arm = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-web/providers/Microsoft.Compute/disks/web-01_OsDisk"
cell = tool["_item_td"]({"item": arm, "name": "web-01_OsDisk"})
checks = {"register shows ARM item as name + group + portal link": "rg-web" in cell and "portal.azure.com" in cell and "class='mono'" not in cell,
          "chart label shortens resource types": tool["_short_label"]("microsoft.compute/virtualmachines/extensions") == "virtualmachines/extensions"
          and tool["_short_label"]("rg-web") == "rg-web",
          "long tokens get break points": tool["_breakable"]("microsoft.network/networksecuritygroups") == "microsoft.<wbr>network/<wbr>networksecuritygroups"}
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} {label}")
# ---------- one-command deployment (IaC) of a generated use case: the case folder the shared engine shared/iac expects
import csv
import re
import zipfile

iac_dir = work / "sre-usecase-builder" / "design-check"
case_json = json.loads((iac_dir / "iac" / "case.json").read_text(encoding="utf-8"))
tool_code = (iac_dir / "run-design-check.py").read_text(encoding="utf-8")
with zipfile.ZipFile(iac_dir / "design-check-case.zip") as zf:
    zipped = set(zf.namelist())
need = {"design-check/" + p for p in ("iac/case.json", "iac/deploy.ps1", "iac/tool-parameters.schema.json", "skills/design-check/SKILL.md",
                                      "subagent-instructions.txt", "run-design-check.py", "README.md", "design-check-BUILDER-BLOCKS.md")}
signature = re.search(r"(?ms)^def main\((.*?)\)\s*(?:->\s*[^:\r\n]+)?:", tool_code)
deploy = (iac_dir / "iac" / "deploy.ps1").read_text(encoding="utf-8")
checks = {"zip has the case folder": need <= zipped,
          "case.json names, roles and Graph permission": case_json["tools"][0]["name"] == "run-design-check" and len(case_json["tools"][0]["name"]) <= 36
          and case_json["graphAppRoles"] == ["Application.Read.All"] and case_json["roles"] == [] and case_json["tasks"][0]["cronExpression"] == "0 7 * * 1"
          and case_json["agents"][0]["skills"] == ["design-check"] and case_json["skills"][0]["file"] == "skills/design-check/SKILL.md",
          "IDENTITY_CLIENT_ID assigned once, as the engine's constants need": len(re.findall(r'(?m)^[ \t]*IDENTITY_CLIENT_ID[ \t]*=[ \t]*""', tool_code)) == 1,
          "main() parameters readable by the engine": bool(signature) and [m.group(1) for m in re.finditer(r"(\w+)\s*:\s*\w+", signature.group(1))] == ["mode", "publish", "lookback_days"],
          "deploy.ps1 finds the engine and passes -WhatIf and -ExistingAgentId": "shared/iac/SreAgentCase.psm1" in deploy and "[switch] $WhatIf" in deploy
          and "[string] $ExistingAgentId" in deploy and "Invoke-SreCaseDeployment" in deploy,
          "SETUP and answer give the one-command deployment": "./iac/deploy.ps1 -Location" in (iac_dir / "design-check-SETUP.md").read_text(encoding="utf-8")
          and "deploy.ps1" in kit._answer_md(json.loads((iac_dir / "design-check-scaffold.json").read_text(encoding="utf-8")))}
access_spec = {"name": "access-check", "sources": [
    {"id": "la", "type": "log_analytics", "workspace_id": "00000000-0000-0000-0000-000000000001", "query": "Heartbeat | take 1"},
    {"id": "files", "type": "blob_file", "account": "stopsfiles", "container": "registers", "pattern": "*.csv"},
    {"id": "cost", "type": "cost_management", "scope": "/subscriptions/00000000-0000-0000-0000-000000000002"}],
    "rules": [{"id": "r", "dataset": "la", "when": {"field": "Computer", "op": "not_empty"}}], "keys": {"la": ["Computer"], "files": ["Name"], "cost": ["ResourceGroupName"]}}
cfg, meta, errs, _ = kit._validate(access_spec)
roles, graph, hosts, data_plane, manual = kit._iac_access(cfg)
case2 = kit._case_json(cfg, meta, "run-access-check.py", (roles, graph, hosts, data_plane, manual))
checks["roles by source type, Blob data access through the case grant script"] = (roles == ["Log Analytics Reader", "Cost Management Reader"] and hosts == ["stopsfiles.blob.core.windows.net"]
    and data_plane == [("stopsfiles", "registers", "Storage Blob Data Reader")] and case2["grantScript"]["file"] == "iac/grant-data-access.ps1"
    and "Grant-Container 'stopsfiles' 'registers' 'Storage Blob Data Reader'" in kit._grant_ps1(meta, data_plane, manual))
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} iac {label}")
# ---------- time series: validation, line chart with threshold and inspector, heartbeat-style strips
series_spec = {"name": "series-check", "title": "Series check", "language": "en", "lookback_days": 7,
               "sources": [{"id": "servers", "type": "log_analytics", "workspace_id": "00000000-0000-0000-0000-000000000001", "query": "Perf | take 1"},
                           {"id": "cpu", "type": "log_analytics", "workspace_id": "00000000-0000-0000-0000-000000000001", "query": "Perf | take 1"},
                           {"id": "beats", "type": "log_analytics", "workspace_id": "00000000-0000-0000-0000-000000000001", "query": "Heartbeat | take 1"}],
               "rules": [{"id": "hot", "dataset": "servers", "severity": "high", "title": "Hot", "when": {"field": "AvgCPU", "op": "gte", "value": 85}, "message": "{Computer}"}],
               "series": [{"title": "Average CPU", "dataset": "cpu", "time": "Hour", "value": "CPU", "by": "Computer", "bin_hours": 2, "threshold": 85, "unit": "%"},
                          {"title": "Heartbeat by hour", "dataset": "beats", "time": "Hour", "by": "Computer", "agg": "count", "style": "strip"}],
               "keys": {"servers": ["Computer"], "cpu": ["Computer", "Hour"], "beats": ["Computer", "Hour"]}}
res = kit.main("scaffold", json.dumps(series_spec))
page = sorted((work / "run-series-check").glob("selftest-*.html"))[-1].read_text(encoding="utf-8") if res.get("status") == "READY" else ""
bad = kit.main("scaffold", json.dumps(dict(series_spec, series=[{"dataset": "cpu", "value": "CPU", "agg": "median", "style": "area", "bin_hours": 48}])))
checks = {"line chart with threshold and interval inspector": "class='ts'" in page and "class='thr'" in page and "data-ts='0'" in page and "id='time'" in page,
          "heartbeat strips worst first": "class='hb'" in page and "with gaps" in page,
          "invalid series rejected with fixes": bad["status"] == "INVALID" and len([e for e in bad["errors"] if e["path"].startswith("series")]) >= 4}
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} series {label}")
# ---------- large input: the HTML stays under 4,800,000 bytes, the register says what it embeds, the chat answer stays short
big_spec = {"name": "big-check", "title": "Big check", "language": "en",
            "sources": [{"id": "rows", "type": "resource_graph", "query": "resources | take 1"}],
            "rules": [{"id": "hot", "dataset": "rows", "severity": "high", "title": "Large", "when": {"field": "SizeGB", "op": "gte", "value": 512}, "message": "{Name} {SizeGB} GB in {resourceGroup}"},
                      {"id": "old", "dataset": "rows", "severity": "low", "title": "Old", "when": {"field": "Days", "op": "gte", "value": 30}, "message": "{Name} unattached {Days} days"}],
            "kpis": [{"id": "n", "label": "Rows", "dataset": "rows"}, {"id": "gb", "label": "GB", "dataset": "rows", "agg": "sum", "field": "SizeGB", "good": "down"}],
            "tables": [{"title": "Rows", "dataset": "rows", "columns": ["Name", "resourceGroup", "location", "Sku", "SizeGB", "Days", "Owner", "Notes"]}],
            "charts": [{"title": "By group", "dataset": "rows", "by": "resourceGroup"}], "keys": {"rows": ["id"]}}
cfg, meta, errs, _ = kit._validate(big_spec)
big_tool = {"__name__": "big"}
exec(compile(kit._build_code(cfg, meta, ""), "big.py", "exec"), big_tool)
big_rows = [{"id": f"/subscriptions/00000000-0000-0000-0000-000000000002/resourceGroups/rg-{i % 40:02d}/providers/Microsoft.Compute/disks/disk-{i:05d}",
             "Name": f"disk-{i:05d}", "resourceGroup": f"rg-{i % 40:02d}", "location": "westeurope", "Sku": "Premium_LRS", "SizeGB": (i * 37) % 2048,
             "Days": i % 90, "Owner": f"team-{i % 25}", "Notes": "x" * 120} for i in range(50000)]
big_tool["_synthetic"] = lambda src, now: [dict(r) for r in big_rows]
big_tool["requests"] = None
before = set(Path.cwd().rglob("*.html"))
big_result = big_tool["main"](mode="self_test")
big_html = next(p for p in set(Path.cwd().rglob("selftest-big-check-*.html")) - before)
size = big_html.stat().st_size
big_page = big_html.read_text(encoding="utf-8")
written = {p.name: p.stat().st_size for p in big_html.parent.iterdir() if p.name.startswith(big_html.name.rsplit(".", 1)[0])}
row_parts = sorted(big_html.parent.glob(big_html.name.rsplit(".", 1)[0] + "-rows*.csv"))
rows_back = sum(sum(1 for _ in csv.reader(p.read_text(encoding="utf-8-sig").splitlines())) - 1 for p in row_parts)
checks = {f"HTML {size:,} bytes for 50,000 rows (limit 4,800,000)": size <= 4_800_000,
          f"every file of the run within 4,800,000 bytes (largest {max(written.values()):,})": max(written.values()) <= 4_800_000,
          f"the data CSV is split into {len(row_parts)} parts that keep all 50,000 rows": len(row_parts) > 1 and rows_back == 50000,
          "receipt says how many items the register embeds": "the register embeds" in big_page and "50,000" in big_page,
          "review by owner when an owner column is filled": "Review by owner" in big_page and "data-grp='team-" in big_page,
          f"chat answer {len(json.dumps(big_result, ensure_ascii=False))} characters (about 3,000 at most)": len(json.dumps(big_result, ensure_ascii=False)) <= 3000}
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} size {label}")
# ---------- unknown is not zero: a failed source shows unknown KPIs and not-evaluated rules; owner detection skips yes/no flags
two = {"name": "partial-check", "title": "Partial check", "language": "en",
       "sources": [{"id": "vms", "type": "resource_graph", "query": "resources | take 1"}, {"id": "logs", "type": "resource_graph", "query": "resources | take 1"}],
       "rules": [{"id": "big", "dataset": "vms", "severity": "medium", "title": "Big", "when": {"field": "Cores", "op": "gte", "value": 16}, "message": "{Name}"},
                 {"id": "err", "dataset": "logs", "severity": "high", "title": "Errors", "when": {"field": "Errors", "op": "gt", "value": 0}, "message": "{Name}"}],
       "kpis": [{"id": "vms", "label": "Machines", "dataset": "vms"}, {"id": "errs", "label": "Machines with errors", "dataset": "logs", "good": "down"}],
       "keys": {"vms": ["Name"], "logs": ["Name"]}}
cfg, meta, errs, _ = kit._validate(two)
partial = {"__name__": "partial"}
exec(compile(kit._build_code(cfg, meta, ""), "partial.py", "exec"), partial)
partial["_client_id"] = lambda: "00000000-0000-0000-0000-0000000000c1"
vm_rows = [{"Name": f"vm-{i}", "Cores": [4, 16, 32][i % 3], "MissingOwner": "yes" if i % 2 else "no", "TeamOwner": ""} for i in range(9)]


def fake_source(src, limit, days):
    if src["id"] == "logs":
        raise partial["SourceError"]("FORBIDDEN", "403 on the logs source", 403)
    return [dict(r) for r in vm_rows], {}


partial["source_resource_graph"] = fake_source
partial_result = partial["main"](mode="report")
partial_page = next(Path.cwd().glob("run-partial-check/partial-check-*.html")).read_text(encoding="utf-8")
checks = {"status PARTIAL with the failed source named": partial_result["status"] == "PARTIAL" and any(s["status"] == "FORBIDDEN" for s in partial_result["sources"]),
          "KPI of the failed source is unknown, not 0": partial_result["kpis"][1]["value"] is None and "class='v unk'" in partial_page,
          "rules of the failed source are not evaluated": "err: not evaluated" in partial_page,
          "review falls back from a yes/no flag column": "id='review'" not in partial_page or "MissingOwner" not in partial_page.split("id='review'", 1)[1][:400]}
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} coverage {label}")
# ---------- orphaned resources: the idea picks the recipe, references merge by id, the flag and the review fallback reach the report
idea = ("I need a weekly report of orphaned Azure resources, like unattached disks, unused public IPs and network cards, empty App Service "
        "plans and old snapshots, so each team can clean up what it no longer uses.")
suggested = kit.main("catalog", idea)
merged, _ = kit._expand_recipe({"recipe": "orphaned-resources", "name": "waste-check", "rules": [{"id": "snapshot_old", "severity": "low"}, {"id": "vnet_no_subnets", "drop": True}],
                                "labels": {"Owner": "Team"}})
orphan_ids = [r["id"] for r in merged["rules"]]
cfg, meta, errs, _ = kit._validate(merged)
orphans = {"__name__": "orphans"}
exec(compile(kit._build_code(cfg, meta, ""), "orphans.py", "exec"), orphans)
orphan_rows = [{"id": f"/subscriptions/00000000-0000-0000-0000-000000000003/resourceGroups/rg-{n}/providers/x/{n}", "ResourceName": n, "Kind": kind, "CostsMoney": paid,
                "resourceGroup": f"rg-{n}", "Sku": sku, "SizeGB": size, "AgeDays": age, "Owner": owner, "Evidence": "Not attached"}
               for n, kind, paid, sku, size, age, owner in [("d1", "Managed disk", "yes", "Premium_LRS", 256, 45, "data-team"), ("d2", "Managed disk", "yes", "Standard_LRS", 64, 3, ""),
                                                            ("n1", "Network interface", "no", "", None, None, "web-team"), ("p1", "App Service plan", "no", "F1", None, None, "")]]
orphans["_client_id"] = lambda: "00000000-0000-0000-0000-0000000000c2"
orphans["source_resource_graph"] = lambda src, limit, days: ([dict(r) for r in orphan_rows], {})
orphan_result = orphans["main"](mode="report")
orphan_page = next(Path.cwd().glob("run-waste-check/waste-check-*.html")).read_text(encoding="utf-8")
review_part = orphan_page.split("id='review'", 1)[1][:4000] if "id='review'" in orphan_page else ""
checks = {"the video sentence suggests orphaned-resources first": suggested.get("suggested", [{}])[0].get("recipe") == "orphaned-resources",
          "a Spanish idea finds it too": kit.main("catalog", "informe semanal de recursos huérfanos y discos sin usar").get("suggested", [{}])[0].get("recipe") == "orphaned-resources",
          "recipe reference: rules merge by id and drop": "vnet_no_subnets" not in orphan_ids and next(r for r in merged["rules"] if r["id"] == "snapshot_old")["severity"] == "low",
          "recipe reference: labels merge, name overrides": merged["labels"]["Owner"] == "Team" and merged["labels"]["Kind"] == "Type" and not errs and meta["tool"] == "run-waste-check",
          "flag chip and markers in the register": '"flag":"Costs money"' in orphan_page and '"f":1' in orphan_page,
          "flagged rules carry the pill in Where to start": orphan_page.count("class='fpill'") >= 2,
          "review falls back to the resource group without owner tag": "rg-d2 (resource group)" in review_part and "rg-p1 (resource group)" in review_part,
          "many KPIs: the chat lists the non-zero ones and names the zero ones": isinstance(orphan_result["kpis"], dict) and "Snapshots" in orphan_result.get("kpis_zero", "")
                                                                                  and len(json.dumps(orphan_result, ensure_ascii=False)) <= 3000,
          "credit for the adapted detection logic": "dolevshor/azure-orphan-resources" in orphan_page}
for label, cond in checks.items():
    failures += not cond
    print(f"{'PASS' if cond else 'FAIL'} orphans {label}")
# ---------- environment: principal (object) id of the agent identity with and without the oid claim
# Since November 2026 the sandbox sidecar hands out placeholder tokens without oid; the id is looked up instead.
import base64
import types

CID, TID, SUB = "00000000-0000-0000-0000-0000000000c1", "00000000-0000-0000-0000-0000000000d1", "00000000-0000-0000-0000-000000000002"
SIDECAR = {"iss": "adc-msi-sidecar", "cid": CID, "clientId": CID, "kind": "msi", "scp": "user_impersonation", "iat": 1, "exp": 2, "tid": TID}
AGENTS = f"/subscriptions/{SUB}/resourceGroups/rg-agent/providers/Microsoft.App/agents/"
P = {n: f"00000000-0000-0000-0000-0000000000a{n}" for n in range(1, 6)}


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


def run_environment(claims, uami=(), agents=(), sami=None, graph=None):
    calls = []

    def fake_request(method, url, **kw):
        query = (kw.get("json") or {}).get("query", "")
        calls.append(f"{url} {query}")
        if "/subscriptions?" in url:
            return _Resp(200, {"value": [{"subscriptionId": SUB, "displayName": "lab"}]})
        if "Microsoft.ResourceGraph" in url:
            return _Resp(200, {"data": list(uami) if "userassignedidentities" in query else list(agents) if "microsoft.app/agents" in query else []})
        if "/identities/default" in url:
            return _Resp(200, {"properties": (sami or {}).get(url.split("/providers/Microsoft.ManagedIdentity")[0].rsplit("/", 1)[-1], {})})
        if "roleAssignments" in url:
            return _Resp(200, {"value": [{"properties": {"roleDefinitionId": "/providers/Microsoft.Authorization/roleDefinitions/r1", "scope": f"/subscriptions/{SUB}"}}]})
        if "roleDefinitions" in url:
            return _Resp(200, {"properties": {"roleName": "Reader"}})
        if "servicePrincipals" in url:
            return _Resp(200, {"value": graph}) if graph else _Resp(403, {"error": {"code": "Authorization_RequestDenied"}})
        return _Resp(404, {"error": url})

    token = ".".join(base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in ({"alg": "none"}, claims, {}))
    identity = types.ModuleType("azure.identity")
    identity.ManagedIdentityCredential = lambda client_id: types.SimpleNamespace(get_token=lambda scope: types.SimpleNamespace(token=token))
    with mock.patch.dict(sys.modules, {"azure.identity": identity}), mock.patch.dict(os.environ, {"AZURE_CLIENT_ID": CID}), \
            mock.patch.object(requests, "request", fake_request):
        return kit._environment(), calls


env_cases = [  # label, token claims, lookup data, expected principal_id and principal_id_source
    ("token with oid (older platforms)", {"aud": kit.ARM, "oid": P[1], "tid": TID}, {}, P[1], "token"),
    ("sidecar token, user-assigned identity found in Resource Graph", SIDECAR, {"uami": [{"principalId": P[2]}]}, P[2], "resource_graph"),
    ("sidecar token, system-assigned identity confirmed through ARM", SIDECAR,
     {"agents": [{"id": AGENTS + "other", "identity": {"type": "SystemAssigned", "principalId": P[5]}},
                 {"id": AGENTS + "mine", "identity": {"type": "SystemAssigned", "principalId": P[3]}}],
      "sami": {"other": {"clientId": "00000000-0000-0000-0000-0000000000c2", "principalId": P[5]}, "mine": {"clientId": CID, "principalId": P[3]}}},
     P[3], "resource_graph"),
    ("sidecar token, service principal found in Microsoft Graph", SIDECAR, {"graph": [{"id": P[4]}]}, P[4], "graph"),
    ("sidecar token without tid, identity not visible", {k: v for k, v in SIDECAR.items() if k != "tid"}, {}, None, None),
]
for label, claims, lookups, principal, source in env_cases:
    env, calls = run_environment(claims, **lookups)
    ident = env.get("identity") or {}
    listed = [c for c in calls if "assignedTo(" in c]
    ok = (ident.get("principal_id"), ident.get("principal_id_source")) == (principal, source) and not any("assignedTo('None')" in c for c in calls)
    if principal:
        ok = ok and env["status"] == "OK" and bool(listed) and all(f"assignedTo('{principal}')" in c for c in listed) \
            and env["azure_roles"] == [{"role": "Reader", "scope": f"/subscriptions/{SUB}"}]
    else:
        ok = ok and env["status"] == "PARTIAL" and not listed and env["azure_roles"] == [] and ident.get("tenant_id") is None \
            and any(e.startswith("principal_id unknown") for e in env["errors"])
    if source == "token":
        ok = ok and ident.get("tenant_id") == TID and not any("userassignedidentities" in c or "servicePrincipals" in c for c in calls)
    budget("environment " + label, kit._env_summary(env))
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'} environment {label} -> principal_id {ident.get('principal_id')} ({ident.get('principal_id_source')})")
print("work dir:", work)
print("FAILURES:", failures)
sys.exit(1 if failures else 0)
