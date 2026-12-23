"""Nothing private reaches this public repository: names, paths, identifiers, addresses and image metadata (offline).

The tests of a case use it as a base class and say what the case invented:

    class PrivacyTests(PrivacyChecks, unittest.TestCase):
        CASE = ROOT                       # the folder of the case
        PLATES = "15*"                    # its pictures in the website
        KNOWN_GUIDS = {...}               # public identifiers, and the ones invented for its demo and its tests

The checks need no list of names. To add yours (customers, people, private repositories, lab resources), write one per
line in a file OUTSIDE the repository and point PRIVATE_TERMS_FILE to it: the last test then also reads the rest of the
repository, the file names, the branch name and the commits that are not on origin/main yet."""
import os
import re
import subprocess
import unittest
from pathlib import Path
from uuid import UUID

REPO = Path(__file__).resolve().parents[2]
TEXT_TYPES = {".css", ".csv", ".html", ".js", ".json", ".md", ".ps1", ".psm1", ".py", ".svg", ".txt", ".bicep", ".yml", ".yaml", ""}
GUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})")
LOCAL_PATH = re.compile(r"(?i)\b[a-z]:[\\]{1,2}(?:users|repos?|git|src|temp)[\\]|[\\]{2}\?[\\]|/(?:home|users)/[a-z0-9._-]+/|\bapp" r"data\b|\.copi" r"lot\b|session-st" r"ate|work" r"trees?\b")
FICTIONAL_DOMAINS = ("example.com", ".example", ".test", "example.invalid", "contoso.com")
PLACEHOLDER_HOSTS = {"azuresre.ai", "sre-agent-xxxx--yyyy.zzzz.region.azuresre.ai"}
# Azure roles: Reader, Cost Management Reader and SRE Agent Administrator. Then the application ID of Microsoft Graph.
PUBLIC_GUIDS = {"acdd72a7-3385-48ef-bd42-f606fba81ae7", "72fafb9e-0641-4937-9268-a91bfd8191a3", "e79298df-d852-4c6d-84f9-5d13249d1e55", "00000003-0000-0000-c000-000000000000"}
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
    return value.startswith("00000000-0000-0000-0000-") or all(len(set(group[1:])) == 1 for group in value.lower().split("-"))


class PrivacyChecks:
    CASE, PLATES, KNOWN_GUIDS = None, "", frozenset()

    @classmethod
    def setUpClass(cls):
        site = [REPO / "site" / "cases.json"] + sorted((REPO / "site" / "img" / "plates").glob(cls.PLATES))
        cls.files = files(cls.CASE) + [p for p in site if p.is_file()]
        cls.texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in cls.files if p.suffix.lower() in TEXT_TYPES}

    def test_no_local_paths_real_addresses_or_agent_endpoints(self):
        self.assertGreater(len(self.texts), 15)
        for path, text in self.texts.items():
            with self.subTest(file=path.relative_to(REPO).as_posix()):
                self.assertEqual([m.group(0) for m in LOCAL_PATH.finditer(text)], [])
                self.assertEqual(sorted({d for d in EMAIL.findall(text) if not d.lower().endswith(FICTIONAL_DOMAINS)}), [])
                self.assertEqual(sorted({h for h in re.findall(r"(?i)[a-z0-9][a-z0-9.-]*azuresre\.ai", text) if h.lower() not in PLACEHOLDER_HOSTS}), [])
                self.assertNotIn("onmicrosoft" ".com", text)

    def test_every_identifier_is_public_invented_or_a_pseudonym(self):
        for path, text in self.texts.items():
            with self.subTest(file=path.relative_to(REPO).as_posix()):
                unknown = {g.lower() for g in GUID.findall(text)} - PUBLIC_GUIDS - set(self.KNOWN_GUIDS)
                pseudonyms = "sample-run" in path.parts  # a real run: every identifier was replaced with a version 5 UUID
                self.assertEqual(sorted(g for g in unknown if not fictional(g) and not (pseudonyms and UUID(g).version == 5)), [])

    def test_images_carry_no_metadata(self):
        images = [p for p in self.files if p.suffix.lower() in (".png", ".webp")]
        self.assertGreater(len(images), 20)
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
