"""Consistency of the deployable assets: main() signature, parameter schema, deploy spec, skill and deploy script (offline)."""

import importlib.util
import inspect
import json
import re
import types
import unittest

from support import ROOT, TOOL, load_tool


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.t = load_tool("finops_review_assets")
        self.signature = inspect.signature(self.t.main)
        self.spec = json.loads((ROOT / "deploy" / "sre-agent-components.json").read_text(encoding="utf-8"))["finops"]
        self.case = json.loads((ROOT / "iac" / "case.json").read_text(encoding="utf-8"))
        self.readme, self.prompts = ((ROOT / name).read_text(encoding="utf-8") for name in ("README.md", "subagent-instructions-and-prompts.md"))
        self.skill = (ROOT / self.spec["skill"]["file"]).read_text(encoding="utf-8")

    def test_schema_matches_main_signature_and_defaults(self):
        schema = json.loads((ROOT / "tool-parameters.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(list(schema["properties"]), list(self.signature.parameters))
        for name, prop in schema["properties"].items():
            self.assertEqual(prop["default"], self.signature.parameters[name].default, name)
        self.assertEqual(schema["properties"]["operation"]["enum"], list(self.t.OPERATIONS))
        self.assertEqual(schema["properties"]["view"]["enum"], list(self.t.VIEWS))

    def test_deploy_spec_matches_tool_and_restricts_the_agent(self):
        spec = self.spec
        self.assertGreater(spec["tool"]["timeoutSeconds"], self.t.MAX_COLLECTION_SECONDS + 60)
        self.assertEqual([p["name"] for p in spec["tool"]["parameters"]], list(self.signature.parameters))
        self.assertEqual({p["name"]: p["type"] for p in spec["tool"]["parameters"]}["limit"], "int")
        self.assertFalse(any(p["required"] for p in spec["tool"]["parameters"]))
        self.assertFalse(spec["agent"]["allowParallelToolCalls"])
        self.assertEqual(spec["schedule"]["cronExpression"], "0 7 3 * *")
        self.assertTrue(spec["schedule"]["agentPrompt"].startswith("@" + spec["agent"]["name"] + " "))
        skill = (ROOT / spec["skill"]["file"]).read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\nname: " + spec["skill"]["name"] + "\n"))
        self.assertIn("  - " + spec["tool"]["name"] + "\n", skill)
        self.assertEqual(spec["tool"]["name"], self.t.TOOL_NAME)

    def test_the_subagent_can_save_the_report_in_the_portal_by_every_route(self):
        platform = self.case["agents"][0]["platformTools"]
        self.assertEqual(platform, self.spec["agent"]["platformTools"])
        instructions = (ROOT / "subagent-instructions.txt").read_text(encoding="utf-8")
        for name in platform:
            self.assertIn(name, instructions)
            self.assertIn(name, self.readme)
        # it never replaces the report of somebody else: the name and a fixed description, which is all that ListReports tells, say who made it
        self.assertEqual(platform, ["ListReports", "SaveReport"])
        for text in (instructions, self.skill, self.readme):
            self.assertNotIn("GetReport", text)
        self.assertIn("live_report.description word for word", instructions)
        self.assertIn("`live_report.description` word for word", self.skill)
        self.assertIn("live_report.file exactly as htmlPath", instructions)
        self.assertIn("`live_report.file` exactly as `htmlPath`", self.skill)
        for kind in ("", "_sim"):
            self.assertIn(self.spec["agent"]["name"], self.t.TEXT["live_name" + kind])
            self.assertIn(self.t.TOOL_NAME, self.t.TEXT["live_note" + kind])
        self.assertEqual(len({self.t.TEXT[key] for key in ("live_name", "live_name_sim", "live_note", "live_note_sim")}), 4)
        shared = ROOT.parent / "shared" / "live-report" / "live_report.py"
        if shared.is_file():  # only the whole repository has it
            block = lambda path: re.search(r"(?s)# @@LIVE-REPORT-BEGIN@@.*?# @@LIVE-REPORT-END@@", path.read_text(encoding="utf-8")).group(0)
            self.assertEqual(block(TOOL), block(shared))

    def test_every_deployment_route_registers_the_same_texts(self):
        spec, case = self.spec, self.case
        self.assertEqual(case["tools"][0]["description"], spec["tool"]["description"])
        self.assertEqual(case["agents"][0]["handoffDescription"], spec["agent"]["handoffDescription"])
        self.assertEqual((case["tasks"][0]["description"], case["tasks"][0]["cronExpression"]), (spec["schedule"]["description"], spec["schedule"]["cronExpression"]))
        for text in (spec["tool"]["description"], spec["agent"]["handoffDescription"]):
            self.assertLessEqual(len(text), 1000)
            self.assertIn(text, self.readme)
            self.assertIn(text, self.prompts)
        for text in [spec["skill"]["description"], spec["schedule"]["description"]] + [p["description"] for p in spec["tool"]["parameters"]]:
            self.assertIn(text, self.prompts)
        self.assertIn("```text\n" + spec["schedule"]["agentPrompt"] + "\n```", self.prompts)
        self.assertIn("```text\n" + spec["schedule"]["agentPrompt"] + "\n```", self.readme)
        self.assertIn("```text\n" + (ROOT / "subagent-instructions.txt").read_text(encoding="utf-8") + "```", self.prompts)
        front_matter = self.skill.split("---\n")[1]
        self.assertIn("description: " + spec["skill"]["description"] + "\n", front_matter)
        self.assertNotIn(": ", spec["skill"]["description"])  # a plain YAML value

    def test_the_agent_and_the_guide_know_every_view(self):
        instructions = (ROOT / "subagent-instructions.txt").read_text(encoding="utf-8")
        for view in self.t.VIEWS:
            for name, text in (("skill", self.skill), ("guide", self.readme)):
                self.assertIn(f"`{view}`", text, f"{view} in the {name}")
            self.assertRegex(instructions, rf"\b{view}\b")
        for kind, threshold in self.t.RECOMMENDED_ALERTS:  # the skill repeats the table that the tool applies
            who = self.t.TEXT[f"pb_{kind}_{threshold}_who"]
            self.assertIn(f"| {kind.capitalize()} {threshold}% | {who} |", self.skill)

    def test_one_command_deployment_can_set_every_constant(self):
        source = TOOL.read_text(encoding="utf-8")
        for constant in self.case["constants"]:  # the rule of shared/iac: assigned once at the start of a line
            pattern = rf"""(?m)^([ \t]*{constant["name"]}[ \t]*(?::[^=\r\n]+)?=[ \t]*)("(?:[^"\\\r\n]|\\.)*"|\[[^\]\r\n]*\]|None)"""
            self.assertEqual(len(re.findall(pattern, source)), 1, constant["name"])
        for item in self.case["tools"] + self.case["skills"]:
            self.assertTrue((ROOT / item["file"]).is_file(), item["file"])
        self.assertLessEqual(len(self.case["tools"][0]["name"]), 36)

    def test_the_guide_points_to_the_right_lines_images_and_policies(self):
        lines = TOOL.read_text(encoding="utf-8").splitlines()
        rows = re.findall(r"(?m)^\| (\d{2}) \| `([A-Z_]+)` \| `(.*?)` \|", self.readme)
        self.assertGreaterEqual(len(rows), 13)
        for number, name, default in rows:
            self.assertTrue(lines[int(number) - 1].startswith(f"{name} = {default}"), f"line {number}: {lines[int(number) - 1][:70]}")
        self.assertTrue(lines[35].startswith("MANAGED_IDENTITY_CLIENT_ID = ") and lines[36].startswith("SUBSCRIPTION_IDS = "))
        for target in re.findall(r"(?:\]\(|src=\")((?:images|sample-run|sample-report|deploy|iac|tests|skills)/[^)\"#]*)", self.readme):
            self.assertTrue((ROOT / target).exists(), target)
        for policy in self.t.POLICY_IDS:
            self.assertIn(policy, self.readme)
        total = sum(len(re.findall(r"(?m)^    def test_", path.read_text(encoding="utf-8"))) for path in (ROOT / "tests").glob("test_*.py"))
        self.assertIn(f"{total} offline unit tests", self.readme)

    def test_deploy_script_configures_the_generic_tool(self):
        loader = importlib.util.spec_from_file_location("deploy_case15", ROOT / "deploy" / "deploy-sre-agent-components.py")
        deploy = importlib.util.module_from_spec(loader)
        loader.loader.exec_module(deploy)
        args = types.SimpleNamespace(agent_client_id="12345678-1234-4abc-8def-123456789abc", subscription_id=["aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"],
                                     management_group_id="", client_name="Contoso", project_tag=["Proyecto, CostCenter"])
        configured = deploy.configure_code(TOOL.read_text(encoding="utf-8"), args)
        self.assertIn('MANAGED_IDENTITY_CLIENT_ID = "12345678-1234-4abc-8def-123456789abc"', configured)
        self.assertIn('SUBSCRIPTION_IDS = ["aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"]', configured)
        self.assertIn('CLIENT_NAME = "Contoso"', configured)
        self.assertIn('PROJECT_TAG_KEYS = ["Proyecto", "CostCenter"]', configured)

    def test_generic_file_keeps_placeholders(self):
        lines = TOOL.read_text(encoding="utf-8").splitlines()
        self.assertIn('MANAGED_IDENTITY_CLIENT_ID = "<YOUR_MANAGED_IDENTITY_CLIENT_ID>"', lines)
        self.assertTrue(any(line.startswith('SUBSCRIPTION_IDS = ["<YOUR_SUBSCRIPTION_ID>"]') for line in lines))

    def test_tool_uses_only_standard_library_and_azure_identity(self):
        source = TOOL.read_text(encoding="utf-8")
        imports = {line.split()[1].split(".")[0] for line in source.splitlines() if line.startswith(("import ", "from "))}
        self.assertFalse(imports - {"base64", "calendar", "csv", "hashlib", "html", "io", "json", "math", "os", "re", "ssl", "tempfile", "time",
                                    "unicodedata", "collections", "datetime", "pathlib", "urllib", "uuid"})
        self.assertIn("from azure.identity import ManagedIdentityCredential", source)
        self.assertIn('# Version ' + re.search(r'(?m)^TOOL_VERSION = "(.+)"', source)[1] + " - ", source)
        self.assertTrue(source.isascii())


if __name__ == "__main__":
    unittest.main()
