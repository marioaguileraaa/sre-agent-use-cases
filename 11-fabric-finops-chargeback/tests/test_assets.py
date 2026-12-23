"""What is deployed, what the agent reads and what the guide says are the same thing (offline)."""
import ast
import importlib.util
import inspect
import json
import re
import unittest

from support import ROOT, SOURCE, TOOL, VIEWS, load

README, PROMPTS, DEPLOY = ((ROOT / name).read_text(encoding="utf-8") for name in ("README.md", "subagent-instructions-and-prompts.md", "iac/deploy.ps1"))
SKILL = (ROOT / "skills/fabric-chargeback-live/SKILL.md").read_text(encoding="utf-8")
NAME = "generate-fabric-chargeback-report"


def constant(name):
    """The value of a constant of the tool, as it is written in its code."""
    return ast.literal_eval(re.search(rf"(?m)^ *{name} = (.+?)(?:  +#.*)?$", SOURCE).group(1))


def block(heading):
    """The text to copy under a heading of the prompts file, as iac/deploy.ps1 finds it."""
    return re.search(rf"(?ms)^#+ {re.escape(heading)}\s*$.*?^```text\n(.*?)\n```", PROMPTS).group(1)


def anchors(text):
    """The links that GitHub makes for the headings of a page."""
    found = {}
    for title in re.findall(r"(?m)^#{1,6} (.+?)\s*$", re.sub(r"(?ms)^ *```.*?^ *```", "", text)):
        slug = re.sub(r"[^\w\- ]", "", re.sub(r"[`*]", "", title).lower()).replace(" ", "-")
        found[slug] = found.get(slug, -1) + 1
    return {slug if n == 0 else f"{slug}-{n}" for slug, last in found.items() for n in range(last + 1)}


class AssetTests(unittest.TestCase):
    def test_every_route_registers_the_same_parameters_and_texts(self):
        signature = inspect.signature(load()).parameters
        schema = json.loads((ROOT / "tool-parameters.schema.json").read_text(encoding="utf-8"))["properties"]
        self.assertEqual({k: v["default"] for k, v in schema.items()}, {k: p.default for k, p in signature.items()})
        self.assertEqual((schema["operation"]["enum"], schema["view"]["enum"], schema["period"]["enum"]), (list(constant("OPERATIONS")), list(VIEWS), list(constant("PERIODS"))))
        self.assertEqual(constant("VIEWS"), VIEWS)
        for name, prop in schema.items():
            self.assertIn(f"| `{name}` | {'int' if prop['type'] == 'integer' else 'string'} | No | `{prop['description']}` |", PROMPTS)
            self.assertIn(f"| `{name}` |", README)
        description = re.search(r"(?m)^description: (.+)$", SKILL.split("---\n")[1]).group(1)
        self.assertNotIn(": ", description)  # a plain YAML value
        self.assertIn(f"| Description | `{description}` ", PROMPTS)
        # iac/deploy.ps1 takes its texts from the prompts file with these expressions
        for name, pattern in (("tool", r"^\| Description \| `([^`]+)` \|"), ("subagent", r"^\| Handoff description [^|]*\| `([^`]+)` \|"), ("task", r"^\| Description \(not a field[^|]*\| `([^`]+)` \|")):
            self.assertIn(pattern.lstrip("^"), DEPLOY, name)
            self.assertTrue(80 < len(re.search("(?m)" + pattern, PROMPTS).group(1)) <= 1000, name)
        for heading in ("Copy-ready subagent instructions", "Scheduled task prompt"):
            self.assertIn(heading, DEPLOY)
            self.assertGreater(len(block(heading)), 300)

    def test_the_agent_and_the_guide_know_every_view(self):
        instructions = block("Copy-ready subagent instructions")
        for view in VIEWS:
            for name, text in (("skill", SKILL), ("guide", README)):
                self.assertIn(f"`{view}`", text, f"{view} in the {name}")
            self.assertRegex(instructions, rf"\b{view}\b")
        for field in ("read_from", "read_at"):  # an answer can come from an earlier reading of its chat, and the agent has to say it
            self.assertTrue(field in SKILL and field in instructions and field in SOURCE)
        for verdict in ("Access needed", "Partial view", "Action required", "Review recommended", "On track"):
            self.assertTrue(f'"{verdict}"' in SOURCE and f"*{verdict}*" in README, verdict)
        self.assertTrue("Access needed" in SKILL and "Access needed" in instructions)
        for view in re.findall(r"(?m)^\| [^|]+ \| `(\w+)` \| ", PROMPTS):
            self.assertIn(view, VIEWS)

    def test_the_subagent_keeps_the_report_in_the_portal_by_every_route(self):
        instructions = block("Copy-ready subagent instructions")
        self.assertIn("$portalTools = 'ListReports', 'SaveReport'", DEPLOY)
        for text in (instructions, SKILL, README, PROMPTS):
            self.assertTrue("ListReports" in text and "SaveReport" in text and "GetReport" not in text)
        for text in ("live_report.description word for word", "live_report.file exactly as htmlPath"):
            self.assertIn(text, instructions)
        for text in ("`live_report.description` word for word", "`live_report.file` exactly as `htmlPath`"):
            self.assertIn(text, SKILL)
        self.assertIn("*Fabric FinOps report, last 30 days (fabric-chargeback-live)*", README)
        shared = ROOT.parent / "shared" / "live-report" / "live_report.py"
        if shared.is_file():  # only the whole repository has it
            copy = lambda path: re.search(r"(?s)# @@LIVE-REPORT-BEGIN@@.*?# @@LIVE-REPORT-END@@", path.read_text(encoding="utf-8")).group(0)
            self.assertEqual(copy(TOOL), copy(shared))

    def test_the_owner_rules_are_the_ones_of_the_azure_case(self):
        path = ROOT.parent / "15-azure-finops-monthly-review" / "generate-azure-finops-review.py"
        if not path.is_file():
            self.skipTest("only the whole repository has case 15")
        spec = importlib.util.spec_from_file_location("azure_review", path)
        azure, fabric = importlib.util.module_from_spec(spec), {"__name__": "fabric_tool"}
        spec.loader.exec_module(azure)
        exec(compile(SOURCE, str(TOOL), "exec"), fabric)
        self.assertEqual((fabric["OWNER_WORDS"], fabric["NO_OWNER"]), (azure.OWNER_WORDS, azure.NO_OWNER))
        for tags in ({"Owner": "a", "OwnerEmail": "b"}, {"cost-center": "CC-1", "Equipo": "datos"}, {"BusinessOwner": "TBD", "dept": "Finance"}, {"Centro de coste": " 7 "}, {"CreatedBy": "x"}, {}, None):
            self.assertEqual(fabric["owner_tags"](tags), azure.owner_tags(tags), tags)

    def test_the_guide_explains_the_whole_configuration(self):
        lines = SOURCE.splitlines()
        shown = {31: "MANAGED_IDENTITY_CLIENT_ID", 34: "FEDERATED_APP_CLIENT_ID", 35: "TARGET_FABRIC_TENANT_ID", 40: "CROSS_TENANT_CERT_KEYVAULT_URL", 41: "CROSS_TENANT_CERT_NAME", 43: "LOCAL_TIMEZONE"}
        for number, name in shown.items():  # the lines that images/newui-code-config.png shows
            self.assertTrue(lines[number - 1].startswith(f"    {name} = "), f"line {number}: {lines[number - 1]}")
        names = re.findall(r"(?m)^    ([A-Z_]+) = ", SOURCE[SOURCE.index("# ---- CONFIGURE"):SOURCE.index("# ---- BRAND")])
        self.assertEqual(names[:6], list(shown.values()))
        for name in names:
            self.assertIn(f"| `{name}` |", README)
            self.assertRegex(README, rf"(?m)^{name} +?= ")
        brand = re.findall(r"(?m)^    ([A-Z_]+) = ", SOURCE[SOURCE.index("# ---- BRAND"):SOURCE.index("TOOL_NAME, TOOL_VERSION")])
        self.assertEqual(brand, re.findall(r"(?m)^\| `(BRAND_\w+)` \| ", README))
        self.assertEqual(constant("READ_SECONDS") + 120, 300)  # the timeout that the guide gives
        self.assertIn("$readSeconds + 120", DEPLOY)
        for text in (README, PROMPTS):
            self.assertRegex(text, r"\| Timeout(?: \(seconds\))? \| [`*]+300[`*]+")

    def test_the_links_of_the_guide_work(self):
        pages = {"README.md": README, "subagent-instructions-and-prompts.md": PROMPTS}
        for page, text in pages.items():
            for target in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"(?ms)^ *```.*?^ *```", "", text)):
                with self.subTest(page=page, target=target):
                    path, _, anchor = target.partition("#")
                    if path.startswith("https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/"):
                        self.assertTrue((ROOT / path.split("/11-fabric-finops-chargeback/")[1]).is_file())
                    elif not path.startswith("http") and (not path.startswith("../") or (ROOT.parent / "shared").is_dir()):
                        self.assertTrue(not path or (ROOT / path).exists())
                        if anchor and path.endswith((".md", "")) and (not path or path in pages):
                            self.assertIn(anchor, anchors(pages.get(path, text)))
        used = set(re.findall(r"images/([\w-]+\.png)", README))
        self.assertEqual(sorted(p.name for p in (ROOT / "images").glob("[01]*.png") if p.name not in used), [])  # no picture is left over
        self.assertIn(f"passes {unittest.TestLoader().discover(str(ROOT / 'tests')).countTestCases()} offline tests", README)


if __name__ == "__main__":
    unittest.main()
