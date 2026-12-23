"""Nothing private reaches this public case. The common checks are in shared/tests/privacy_checks.py; the names of the simulated estate are checked here (offline)."""
import re
import sys
import unittest
from datetime import date

from support import ROOT, load_tool

sys.path.insert(0, str(ROOT.parent / "shared" / "tests"))
try:
    from privacy_checks import GUID, PrivacyChecks
except ImportError:
    raise unittest.SkipTest("only the whole repository has the shared checks") from None

TOOL = load_tool("finops_privacy")
# Azure Advisor recommendation types.
ADVISOR_TYPES = {"84b1a508-fc21-49da-979e-96894f1665df", "89515250-1243-43d1-b4e7-f9437cedffd8", "e10b1381-5f0a-47ff-8c7b-37bd13d7c974", "94aea435-ef39-493f-a547-8408092c22a7",
                 "48eda464-1485-4dcf-a674-d0905df5054a"}
# Invented for the simulated Kubernetes volume, for the application that creates the simulated AI account and for the chat thread of the link tests.
INVENTED = {"5d2c8f7a-3b1e-4a96-8c04-7e6b9d1f2a35", "2b8e51f4-7c1a-4d0e-9a63-41c07fd9be2a", "0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b", "12345678-1234-4abc-8def-123456789abc"}
# Every word that names something in the simulated estate. Add a word only if it cannot identify an organization or a person.
GENERIC_WORDS = set("""
    adf afd afw agent aif aks api app approval approved apps asp asrreplica assistant backup bas baseline budget build campaign catalog commerce contoso
    contributor costcenter customer data dev developer development devops digital disk finops gpt gpu group groups head hub ingest inherit invoices jumpbox kubernetes
    lake landing lead legacy limits load loadtest log marketing migration mini monitoring monthly nat need network nic nodepool nonprod old operations orders osdisk
    owner perf pip platform prod production require resource root rsv sandbox security services shared shop site sizes snap sql sqldb sqlsrv sre stdatalakeprod
    stdevapps stwebprod team technology tenant test testing that tools unused vgw virtualmachines vmss web westeurope weu zone""".split())


class PrivacyTests(PrivacyChecks, unittest.TestCase):
    CASE, PLATES, KNOWN_GUIDS = ROOT, "15*", ADVISOR_TYPES | INVENTED | set(TOOL.POLICY_IDS)

    def test_the_simulated_estate_uses_only_generic_names(self):
        tool = TOOL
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


if __name__ == "__main__":
    unittest.main()
