#!/usr/bin/env python3
"""Capture the field guide's figures from the sample reports in this repository.

    python site/capture_figures.py             only the reports that changed since the last capture
    python site/capture_figures.py 11 15       just these plates
    python site/capture_figures.py --all       every plate and the sharing image
    python site/capture_figures.py --check     change nothing; exit 1 if a figure is older than its report

For every case of site/cases.json whose "full" is an HTML report it writes, in site/img/plates:

    NN-narrow.webp          the first screen of the report on a phone
    NN-detail.webp          one part of the report at reading size ("detail" in cases.json describes it)
    NN-detail-narrow.webp   the same part on a phone

and their sizes in site/figures.json, which app.js reads. It also draws the image for sharing the guide,
site/img/og.jpg, from site/og.html and the text of the cover. The wide plates (NN.webp) are left alone.

Needs `pip install playwright pillow` and Microsoft Edge (elsewhere, `playwright install chromium`).
The browser never opens a window.
"""
import argparse
import hashlib
import io
import json
import re
import sys
from dataclasses import astuple, dataclass, replace
from pathlib import Path

from PIL import Image
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
PLATES = SITE / "img" / "plates"
FIGURES = SITE / "figures.json"
INDEX = ROOT / "index.html"
OG_PAGE = SITE / "og.html"
OG_IMAGE = SITE / "img" / "og.jpg"

WIDE = 1440      # Browser width of the wide plates, which the detail enlarges.
READING = 620    # The plate page shows this width at about its real size, so the report's 14 px stay 14 px.
PHONE = 390
DENSITY = 2
MARGIN = 14


@dataclass(frozen=True)
class Part:
    """A part of a report, found by its own headings or ids: a new run of the same report still matches, and a
    report that no longer does stops the script instead of giving a wrong picture."""
    first: str              # It starts with this element...
    last: str = ""          # ...and ends with this one. Empty: the same element.
    view: int = READING     # Browser width.
    window: tuple = ()      # (left, width) to show of a drawing wider than the page, from its left edge.


@dataclass(frozen=True)
class Figure:
    detail: Part = None
    phone: Part = None      # Empty: the same part as the detail, at phone width.
    press: str = ""         # A button to press before looking for the detail.
    screen: str = ".meta"   # Where the first screen ends on a phone: after the report's own notice about its data.
    hide: str = ""          # Controls that would fill that first screen.


NEXT_STEPS = ':has(> h3:text-is("What to do next"))'
DO_NOW = 'div.card:has(> h3:text-is("What to do now"))'
CHECKS = 'div.card:has(> h3:text-is("Owner checks by reason"))'
LOAD = 'div.card:has(> h3:text-is("sqlmi-core-prd"))'
ACT_NOW = 'div.card:has(> h3:text-is("Who must act now"))'

CASES = {
    "00": Figure(Part("#start h2", "#start .start-row:nth-child(2)")),
    "01": Figure(Part("#posture-title", ".posture__row--expiring-soon"),
                 Part("#posture-title", ".posture__row--critical", PHONE)),
    "02": Figure(Part("#actions-h", "#actions .actions > li:nth-child(2)")),
    "03": Figure(Part(CHECKS), Part(CHECKS, "#reason-bars > div:nth-child(6)", PHONE)),
    "04": Figure(Part(NEXT_STEPS), Part(NEXT_STEPS, f"{NEXT_STEPS} li:nth-child(3)", PHONE),
                 press='button:text-is("contoso-aks-prod-01")', screen=".fleet-kpi:nth-child(2)", hide=".no-print"),
    "05": Figure(Part("section#next", "#next-steps > li:nth-child(3)")),
    # 06 has no detail: its sample month has no failed job, so an enlarged part would add nothing.
    "06": Figure(),
    "08": Figure(Part(".graph svg", view=1240, window=(446, 676)), Part(".graph svg", view=1240, window=(676, 446)),
                 press='button:text-is("dbx-analytics-prod")', screen="#fleet-lead"),
    "09": Figure(Part("#machines-table tbody tr:nth-child(1)", "#machines-table tbody tr:nth-child(2)"),
                 Part("#machines-table tbody tr:nth-child(2)", view=PHONE), screen="#cover-tags .on"),
    "10": Figure(Part(DO_NOW), Part(DO_NOW, "#top-actions > li:nth-child(3)", PHONE), screen="#hero-meta .on"),
    "11": Figure(Part("#acciones .save-strip", "#acciones ol.actions > li:nth-child(1)"),
                 Part("#acciones .save-strip", "#acciones ol.actions > li:nth-child(1) .val", PHONE), screen=".prov"),
    "12": Figure(Part(LOAD)),
    "13": Figure(Part("section#actions"), Part("section#actions", "#actions .steps > li:nth-child(3)", PHONE)),
    "14": Figure(Part("#rc-1 .events > li:nth-child(2)"),
                 Part("#rc-1 .events > li:nth-child(2)", "#rc-1 .events > li:nth-child(2) .diff tr:nth-child(4)", PHONE),
                 screen=".hl > li:nth-child(2)"),
    "15": Figure(Part(ACT_NOW, "#budgets .bcl > li:nth-child(1)"),
                 Part(ACT_NOW, '#budgets .bcl > li:nth-child(1) div:has(> dt:text-is("What is expected"))', PHONE)),
    "16": Figure(Part("#finding-catalog-busy"), screen="#executive"),
}


class Mismatch(Exception):
    """The report does not have the part this script looks for."""


def number(folder):
    head = folder.split("-")[0]
    return head if head.isdigit() else "00"


def reports():
    cases = json.loads((SITE / "cases.json").read_text(encoding="utf-8"))["cases"]
    return {folder: case for folder, case in cases.items() if str(case.get("full", "")).endswith(".html")}


def fingerprint(*parts):
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part if isinstance(part, bytes) else repr(part).encode())
    return digest.hexdigest()[:16]


def report_key(folder, case):
    settings = (WIDE, READING, PHONE, DENSITY, MARGIN)
    # Line endings change between checkouts; the report does not.
    report = (ROOT / case["full"]).read_bytes().replace(b"\r\n", b"\n")
    return fingerprint(report, astuple(CASES[number(folder)]), settings)


def cover_text():
    """The title and the promise of the guide's own cover, so the sharing image cannot say anything else."""
    index = INDEX.read_text(encoding="utf-8")
    return {"h1": re.search(r'<h1 id="title">(.*?)</h1>', index, re.S)[1],
            ".promise": re.search(r'<p class="promise">(.*?)</p>', index, re.S)[1]}


def og_key():
    page = OG_PAGE.read_text(encoding="utf-8")
    shown = [path for path in sorted(PLATES.glob("*.webp")) if path.name in page]
    styles = (SITE / "styles.css").read_text(encoding="utf-8")
    return fingerprint(page, styles, cover_text(), *(path.read_bytes() for path in shown))


def load_figures():
    return json.loads(FIGURES.read_text(encoding="utf-8")) if FIGURES.exists() else {}


def box(page, selector):
    try:
        found = page.locator(selector).first.bounding_box(timeout=5000)
    except BrowserError:
        found = None
    if not found:
        raise Mismatch(f"nothing matches {selector!r}")
    return found


def settle(page):
    """Wait until the page stops growing or moving, and go back to its top."""
    page.evaluate("""async () => {
        const pause = () => new Promise((done) => requestAnimationFrame(() => setTimeout(done, 150)));
        await document.fonts.ready;
        for (let last = -1; last !== document.documentElement.scrollHeight;) {
            last = document.documentElement.scrollHeight;
            await pause();
        }
        scrollTo({ top: 0, behavior: "instant" });
        await pause();
    }""")


def isolate(page, start, end):
    """Blank what the report shows above and below the part, so nothing of its neighbours appears in the margin."""
    page.evaluate("""([top, bottom]) => {
        for (const node of document.body.querySelectorAll("*")) {
            const place = node.getBoundingClientRect();
            const outside = place.top + scrollY >= bottom - 1 || place.bottom + scrollY <= top + 1;
            if (place.height && outside) node.style.setProperty("visibility", "hidden", "important");
        }
    }""", [start["y"], end["y"] + end["height"]])


def picture(page, left, top, width, height):
    raw = page.screenshot(full_page=True, clip={"x": left, "y": top, "width": width, "height": height})
    return Image.open(io.BytesIO(raw)).convert("RGB")


def save(image, name):
    """Screens with few colours are smaller and sharper without loss; the rest take a high-quality lossy file."""
    exact, close = io.BytesIO(), io.BytesIO()
    image.save(exact, "WEBP", lossless=True, quality=100, method=6)
    image.save(close, "WEBP", quality=84, method=6)
    best = exact if exact.tell() <= close.tell() * 1.15 else close
    (PLATES / name).write_bytes(best.getvalue())
    return {"src": f"site/img/plates/{name}", "width": image.width, "height": image.height}


def open_report(browser, case, width, press="", hide=""):
    page = browser.new_page(viewport={"width": width, "height": 900}, device_scale_factor=DENSITY,
                            reduced_motion="reduce", color_scheme="light", locale="en-US", timezone_id="UTC")
    page.goto((ROOT / case["full"]).as_uri(), wait_until="load")
    if press:
        page.locator(press).first.click(timeout=5000)
    if hide:
        page.add_style_tag(content=f"{hide} {{ display: none !important }}")
    settle(page)
    return page


def cut(browser, case, part, press="", hide=""):
    """One part of the report as a picture, its width in CSS pixels and the id of the section it belongs to."""
    page = open_report(browser, case, part.view, press, hide)
    start, end = box(page, part.first), box(page, part.last or part.first)
    left, width = 0, part.view
    if part.window:
        left, width = start["x"] + part.window[0], part.window[1]
    section = page.locator(part.first).first.evaluate("(node) => node.closest('section[id], article[id]')?.id || ''")
    isolate(page, start, end)
    top = max(0, round(start["y"]) - MARGIN)
    image = picture(page, left, top, width, round(end["y"] + end["height"]) + MARGIN - top)
    page.close()
    return image, width, section


def capture(browser, folder, case):
    no, figure = number(folder), CASES[number(folder)]
    entry = {"key": report_key(folder, case)}
    if not case.get("showcase"):  # That plate has its own composition, for every screen.
        screen, _, _ = cut(browser, case, Part("body", figure.screen, PHONE), hide=figure.hide)
        entry["narrow"] = save(screen, f"{no}-narrow.webp")
    if figure.detail:
        image, width, section = cut(browser, case, figure.detail, figure.press)
        small, small_width, _ = cut(browser, case, figure.phone or replace(figure.detail, view=PHONE), figure.press)
        entry["detail"] = {**save(image, f"{no}-detail.webp"), "times": round(WIDE / width, 1)}
        # A link can open the report at this part only when nothing has to be pressed first.
        if section and not figure.press:
            entry["detail"]["anchor"] = section
        entry["detail"]["narrow"] = {**save(small, f"{no}-detail-narrow.webp"), "times": round(WIDE / small_width, 1)}
    return entry


def draw_og(browser):
    page = browser.new_page(viewport={"width": 1200, "height": 630}, reduced_motion="reduce")
    page.goto(OG_PAGE.as_uri(), wait_until="load")
    for selector, html in cover_text().items():
        page.locator(selector).evaluate("(node, html) => { node.innerHTML = html; }", html)
    settle(page)
    raw = page.screenshot()
    page.close()
    Image.open(io.BytesIO(raw)).convert("RGB").save(OG_IMAGE, "JPEG", quality=88, optimize=True, progressive=True, subsampling=0)
    # Social networks keep an image for as long as its address does not change.
    index = INDEX.read_bytes().decode("utf-8")
    address = f'{OG_IMAGE.name}?v={fingerprint(OG_IMAGE.read_bytes())[:8]}"'
    INDEX.write_bytes(re.sub(r'og\.jpg(\?v=\w+)?"', address, index).encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Capture the field guide's figures from the sample reports.")
    parser.add_argument("plates", nargs="*", metavar="NN", help="plate numbers, such as 11 15")
    parser.add_argument("--all", action="store_true", help="capture every plate, changed or not")
    parser.add_argument("--check", action="store_true", help="only say which figures are out of date")
    options = parser.parse_args()

    known = reports()
    unknown = sorted(set(options.plates) - {number(folder) for folder in known})
    if unknown:
        parser.error(f"no plate with an HTML report: {', '.join(unknown)}")
    undescribed = sorted(number(folder) for folder in known if number(folder) not in CASES)
    if undescribed:
        print(f"Add these plates to CASES in {Path(__file__).name}: {', '.join(undescribed)}", file=sys.stderr)
        known = {folder: case for folder, case in known.items() if number(folder) in CASES}

    figures = load_figures()
    plates = figures.get("plates", {})
    stale = [folder for folder, case in known.items() if plates.get(folder, {}).get("key") != report_key(folder, case)]
    if options.check:
        old = [number(folder) for folder in stale] + (["og.jpg"] if figures.get("og") != og_key() else [])
        print(f"Out of date: {', '.join(old)}" if old else "Every figure matches its report.")
        return 1 if old or undescribed else 0

    if options.plates:
        chosen = [folder for folder in known if number(folder) in options.plates]
    else:
        chosen = list(known) if options.all else stale
    failed = False
    with sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True, **({"channel": "msedge"} if sys.platform == "win32" else {}))
        for folder in chosen:
            try:
                plates[folder] = capture(browser, folder, known[folder])
                print(f"{number(folder)}  {known[folder]['full']}")
            except (Mismatch, BrowserError) as problem:
                failed = True
                print(f"{number(folder)}  NOT CAPTURED: {str(problem).splitlines()[0]}", file=sys.stderr)
        if options.all or figures.get("og") != og_key():
            draw_og(browser)
            figures["og"] = og_key()
            print("og  site/img/og.jpg")
        browser.close()

    figures["plates"] = {folder: plates[folder] for folder in known if folder in plates}
    FIGURES.write_text(json.dumps(figures, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 1 if failed or undescribed else 0


if __name__ == "__main__":
    sys.exit(main())
