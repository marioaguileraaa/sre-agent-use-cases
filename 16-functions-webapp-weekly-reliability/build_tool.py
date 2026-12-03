"""Build a standalone Azure SRE Agent Python tool, or render an offline fixture."""
import argparse
import ast
import base64
import json
import re
from pathlib import Path

import weekly

ROOT = Path(__file__).resolve().parent


def load_json(path):
    return Path(path).read_text(encoding="utf-8-sig")


def brand_settings(brand=None, default_lang=None):
    settings = dict(weekly.BRAND)
    if brand:
        b = json.loads(load_json(brand))
        if set(b) - {"name", "accent", "lang", "png"}:
            raise ValueError("brand: name, accent, lang, optional png")
        for key in ("name", "accent", "lang"):
            if key in b:
                settings[key] = b[key]
        if b.get("png"):
            base = Path(brand).resolve().parent
            path = (base / b["png"]).resolve()
            if not path.is_relative_to(base):
                raise ValueError("brand: PNG must be inside the brand folder")
            image = path.read_bytes()
            if not image.startswith(b"\x89PNG\r\n\x1a\n") or len(image) > 160000:
                raise ValueError("brand: approved PNG, maximum 160000 bytes")
            settings["logo"] = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
    if default_lang:
        settings["lang"] = default_lang
    if (settings["lang"] not in ("ca", "es", "en") or not re.fullmatch(r"#[a-fA-F0-9]{6}", settings["accent"])
        or not isinstance(settings["name"], str) or len(settings["name"]) > 80):
        raise ValueError("brand: invalid values")
    return settings


def build(config=None, brand=None, default_lang=None):
    settings = brand_settings(brand, default_lang)
    values = {"CONFIG = None": weekly.validate_config(config) if config is not None else None,
              "TEMPLATE = None": (ROOT / "report.html").read_text(encoding="utf-8")}
    code = (ROOT / "weekly.py").read_text(encoding="utf-8")
    lines = code.splitlines()
    brand_line, = [l for l in lines if l.startswith("BRAND = ")]
    values[brand_line] = settings
    for line, value in values.items():
        if lines.count(line) != 1:
            raise ValueError("unexpected template marker")
        lines[lines.index(line)] = line.split(" = ")[0] + " = " + repr(value)
    dependency, = [n for n in ast.parse(code).body if isinstance(n, ast.ImportFrom) and n.module == "durable"]
    lines[dependency.lineno-1:dependency.end_lineno] = [(ROOT / "durable.py").read_text(encoding="utf-8")]
    code = "\n".join(lines) + "\n"
    compile(code, "<weekly-tool>", "exec")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Local allowlist; not needed for synthetic fixtures")
    parser.add_argument("--brand", type=Path, help="Optional brand JSON; default is neutral")
    parser.add_argument("--default-lang", choices=("ca", "es", "en"))
    parser.add_argument("--output", type=Path, help="Standalone Python tool for the catalog")
    parser.add_argument("--sample", type=Path, help="Write offline HTML with synthetic evidence")
    parser.add_argument("--snapshot", type=Path, help="Write the corresponding synthetic JSON")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--metrics-only", action="store_true", help="Omit durable application receipts; keep weekly platform metrics")
    mode.add_argument("--execution-metrics", action="store_true", help="Show only function execution counters in a synthetic open week")
    mode.add_argument("--segmented-manifest", action="store_true", help="Verify a separate large synthetic action list in memory")
    args = parser.parse_args()
    if not any((args.output, args.sample, args.snapshot)):
        parser.error("select --output, --sample or --snapshot")
    code = build(json.loads(load_json(args.config)) if args.config else None, args.brand, args.default_lang)
    if args.output:
        args.output.write_bytes(code.encode("utf-8"))
    if args.sample or args.snapshot:
        if args.segmented_manifest:
            from segmented_example import make_snapshot
            snap = make_snapshot()
        else:
            snap = weekly.demo_snapshot(telemetry=not args.metrics_only, execution_only=args.execution_metrics)
        if args.sample:
            args.sample.write_bytes(weekly.render(snap, brand_settings(args.brand, args.default_lang)).encode("utf-8"))
        if args.snapshot:
            args.snapshot.write_bytes(json.dumps(snap, indent=2, allow_nan=False).encode("utf-8"))


if __name__ == "__main__":
    main()
