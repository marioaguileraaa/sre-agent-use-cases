"""Turns the offline HTML report of a case into a Live Report of the Azure SRE Agent portal.

Each tool of this repository is one file that you can paste into the portal, so it cannot import this module: it has a copy of the block
between the two markers, and a test of the case checks that the copy is the same."""
import html
import re

# @@LIVE-REPORT-BEGIN@@ The same block as shared/live-report/live_report.py: change it there and copy it here (a test compares them).
LIVE_CSP = ("default-src 'none'; script-src 'nonce-{REPORT_NONCE}'; style-src 'nonce-{REPORT_NONCE}'; img-src data:; font-src data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'")


def to_live(page, hide=()):
    """The offline HTML report as a Live Report of the Azure SRE Agent portal, with the same look.

    The portal writes a nonce where the page says {REPORT_NONCE} and its viewer refuses style attributes, so each distinct one becomes a rule.
    hide: CSS selectors of what the viewer blocks, such as the print and download buttons."""
    rules = {}

    def number(match):
        return f' data-ls="{rules.setdefault(html.unescape(match.group(1)).strip().rstrip(";"), len(rules))}"'

    def tag(match):
        return re.sub(r'\sstyle="([^"]*)"', number, match.group(0))

    parts = re.split(r"(?s)(<script\b.*?</script>|<style\b.*?</style>)", page)
    page = "".join(part if part.startswith(("<script", "<style")) else re.sub(r'<[a-zA-Z][^<>]*\sstyle="[^<>]*>', tag, part) for part in parts)
    css = "".join(f'[data-ls="{n}"]{{{";".join(x.strip() + "!important" for x in style.split(";") if x.strip())}}}' for style, n in rules.items())
    css += ",".join(hide) + "{display:none!important}" if hide else ""
    page = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', lambda _: f'<meta http-equiv="Content-Security-Policy" content="{LIVE_CSP}">', page, count=1)
    page = re.sub(r"<(style|script)>", r'<\1 nonce="{REPORT_NONCE}">', page)
    return page.replace("</head>", f'<style nonce="{{REPORT_NONCE}}">{css}</style></head>', 1)
# @@LIVE-REPORT-END@@
