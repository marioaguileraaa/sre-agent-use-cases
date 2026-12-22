"""Nothing private reaches this public case: names, paths, identifiers, addresses and image metadata (offline).

The checks below need no list of names. To add yours (customers, people, private repositories, lab resources), write one per
line in a file OUTSIDE the repository and point PRIVATE_TERMS_FILE to it: the test then also reads the rest of the
repository, the file names, the branch name and the commits that are not on origin/main yet."""
import os
import re
import subprocess
import unittest
from datetime import date
from pathlib import Path
from uuid import UUID

from support import ROOT, load_tool

REPO = ROOT.parent
TEXT_TYPES = {".css", ".csv", ".html", ".js", ".json", ".md", ".ps1", ".psm1", ".py", ".svg", ".txt", ".bicep", ".yml", ".yaml", ""}
GUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})")
LOCAL_PATH = re.compile(r"(?i)\b[a-z]:[\\]{1,2}(?:users|repos?|git|src|temp)[\\]|[\\]{2}\?[\\]|/(?:home|users)/[a-z0-9._-]+/|\bapp" r"data\b|\.copi" r"lot\b|session-st" r"ate|work" r"trees?\b")
PLACEHOLDER_HOSTS = {"azuresre.ai", "sre-agent-xxxx--yyyy.zzzz.region.azuresre.ai"}
# Public identifiers: Azure role definitions (Reader, Cost Management Reader) and Azure Advisor recommendation types.
PUBLIC_GUIDS = {"acdd72a7-3385-48ef-bd42-f606fba81ae7", "72fafb9e-0641-4937-9268-a91bfd8191a3", "84b1a508-fc21-49da-979e-96894f1665df",
                "89515250-1243-43d1-b4e7-f9437cedffd8", "e10b1381-5f0a-47ff-8c7b-37bd13d7c974", "94aea435-ef39-493f-a547-8408092c22a7",
                "48eda464-1485-4dcf-a674-d0905df5054a"}
# Invented for the simulated Kubernetes volume, for the application that creates the simulated AI account and for the chat thread of the link tests.
FICTIONAL_GUIDS = {"5d2c8f7a-3b1e-4a96-8c04-7e6b9d1f2a35", "2b8e51f4-7c1a-4d0e-9a63-41c07fd9be2a", "0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b", "12345678-1234-4abc-8def-123456789abc"}
# Every word that names something in the simulated estate. Add a word only if it cannot identify an organization or a person.
GENERIC_WORDS = set("""
    adf afd afw agent aif aks api app approval approved apps asp asrreplica assistant backup bas baseline budget build campaign catalog commerce contoso
    contributor costcenter customer data dev developer development devops digital disk finops gpt gpu group groups head hub ingest inherit invoices jumpbox kubernetes
    lake landing lead legacy limits load loadtest log marketing migration mini monitoring monthly nat need network nic nodepool nonprod old operations orders osdisk
    owner perf pip platform prod production require resource root rsv sandbox security services shared shop site sizes snap sql sqldb sqlsrv sre stdatalakeprod
    stdevapps stwebprod team technology tenant test testing that tools unused vgw virtualmachines vmss web westeurope weu zone""".split())
PNG_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB", b"gAMA", b"cHRM", b"pHYs", b"sBIT", b"bKGD", b"iCCP"}


def git(*args):
    try:
        result = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else None


def files(*folders):
    """Files git would publish under these folders (tracked, or new and not ignored); without git, everything on disk."""
    listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *(str(f) for f in folders))
    paths = [REPO / name for name in listed.split("\0") if name] if listed is not None else [p for f in folders for p in f.rglob("*") if "__pycache__" not in p.parts]
    return sorted({p for p in paths if p.is_file()})


def image_chunks(data):
    """Chunk names of a PNG or WebP file: metadata always travels in its own chunk."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        position = 8
        while position + 8 <= len(data):
            yield data[position + 4:position + 8]
            position += 12 + int.from_bytes(data[position:position + 4], "big")
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        position = 12
        while position + 8 <= len(data):
            size = int.from_bytes(data[position + 4:position + 8], "little")
            yield data[position:position + 4]
            position += 8 + size + size % 2


def fictional(value):
    """Zeros with a short ending, or groups made of repeated or consecutive digits, such as 11111111-2222-3333-4444-555555555555."""
    groups = value.lower().split("-")
    return value.startswith("00000000-0000-0000-0000-") or value.lower() in FICTIONAL_GUIDS or all(len(set(g[1:])) == 1 for g in groups)


class PrivacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_tool("finops_privacy")
        site = [REPO / "site" / "cases.json"] + sorted((REPO / "site" / "img" / "plates").glob("15*"))
        cls.files = files(ROOT) + [p for p in site if p.is_file()]
        cls.texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in cls.files if p.suffix.lower() in TEXT_TYPES}

    def test_no_local_paths_real_addresses_or_agent_endpoints(self):
        self.assertGreater(len(self.texts), 25)
        for path, text in self.texts.items():
            with self.subTest(file=path.relative_to(REPO).as_posix()):
                self.assertEqual([m.group(0) for m in LOCAL_PATH.finditer(text)], [])
                self.assertEqual(sorted({d for d in EMAIL.findall(text) if not d.lower().endswith(("example.com", ".example"))}), [])
                self.assertEqual(sorted({h for h in re.findall(r"(?i)[a-z0-9][a-z0-9.-]*azuresre\.ai", text) if h.lower() not in PLACEHOLDER_HOSTS}), [])
                self.assertNotIn("onmicrosoft" ".com", text)

    def test_every_identifier_is_public_invented_or_a_pseudonym(self):
        known = PUBLIC_GUIDS | set(self.tool.POLICY_IDS)
        for path, text in self.texts.items():
            with self.subTest(file=path.relative_to(REPO).as_posix()):
                found = {g.lower() for g in GUID.findall(text)}
                if "sample-run" in path.parts:  # a real run: every identifier was replaced with a version 5 UUID
                    self.assertEqual(sorted(g for g in found - known if UUID(g).version != 5), [])
                else:
                    self.assertEqual(sorted(g for g in found - known if not fictional(g)), [])

    def test_the_simulated_estate_uses_only_generic_names(self):
        tool = self.tool
        opener = tool.SelfTestOpener(tool.review_periods(date(2026, 12, 18)))
        names = [n for _, n in tool.SELF_TEST_SUBS] + [v for m in tool.SELF_TEST_MGS for v in m.values()] + [n for _, n in tool.SELF_TEST_RULES]
        activity = opener.activity("eventTimestamp ge '2026-01-01' and eventTimestamp le '2027-01-01'")
        names += [x["caller"].split("@")[0] for x in activity] + [tool.full_name(x["resourceId"]) for x in activity]
        names += [row[i] for row in tool.SELF_TEST_ESTATE for i in (1, 4)] + [x["name"] for x in opener.arg("resources | where type in~")]
        names += [v for tags in list(tool.SELF_TEST_TAGS.values()) + list(tool.SELF_TEST_RG_TAGS.values()) for v in tags.values()]
        names += [f"{x['name']} {x['scope'].split('/')[-1]}" for x in opener.policies("policyassignments'")]
        for sub, _ in tool.SELF_TEST_SUBS:
            for item in opener.budgets(sub):
                notes = item["properties"]["notifications"].values()
                names += [item["name"], *(str(v) for v in (item["properties"]["filter"].get("tags") or {}).get("values", []))]
                names += [e.split("@")[0] for n in notes for e in n["contactEmails"]] + [r for n in notes for r in n["contactRoles"]] + [g.split("/")[-1] for n in notes for g in n["contactGroups"]]
            names += [a["properties"]["costEntityId"] for a in opener.alerts(sub)]
        words = {w for name in names if not GUID.search(name) for w in re.findall(r"[a-z]{3,}", name.lower())}
        self.assertGreater(len(words), 60)
        self.assertEqual(sorted(words - GENERIC_WORDS), [])

    def test_images_carry_no_metadata(self):
        images = [p for p in self.files if p.suffix.lower() in (".png", ".webp")]
        self.assertGreater(len(images), 30)
        for path in images:
            with self.subTest(file=path.name):
                chunks = set(image_chunks(path.read_bytes()))
                self.assertEqual(chunks - PNG_CHUNKS if b"IHDR" in chunks else chunks & {b"EXIF", b"XMP "}, set())
        self.assertFalse([p for p in self.files if p.suffix.lower() in (".jpg", ".jpeg", ".gif", ".pdf", ".docx", ".pptx", ".xlsx")])  # formats this test cannot read

    @unittest.skipUnless(os.environ.get("PRIVATE_TERMS_FILE"), "set PRIVATE_TERMS_FILE to check your own list of private names")
    def test_no_private_term_anywhere(self):
        source = Path(os.environ["PRIVATE_TERMS_FILE"]).resolve()
        self.assertFalse(source.is_relative_to(REPO), "keep the list of private names outside the repository")
        terms = [x.strip() for x in source.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
        self.assertTrue(terms)
        rx = re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorted(map(re.escape, terms), key=len, reverse=True)) + r")(?![a-z0-9])", re.I)
        checked = {"branch": git("rev-parse", "--abbrev-ref", "HEAD") or "", "new commits": git("log", "--format=%an %ae %cn %ce %B", "origin/main..HEAD") or ""}
        for path in files(REPO):
            checked[path.relative_to(REPO).as_posix()] = path.name + "\n" + (path.read_text(encoding="utf-8", errors="replace") if path.suffix.lower() in TEXT_TYPES else "")
        self.assertGreater(len(checked), 100)
        self.assertEqual({name: len(rx.findall(text)) for name, text in checked.items() if rx.search(text)}, {})  # where, without repeating the name


if __name__ == "__main__":
    unittest.main()
