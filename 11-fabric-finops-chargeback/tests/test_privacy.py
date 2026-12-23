"""Nothing private reaches this public case. The checks are in shared/tests/privacy_checks.py (offline)."""
import re
import sys
import unittest

from support import ROOT, SOURCE

sys.path.insert(0, str(ROOT.parent / "shared" / "tests"))
try:
    from privacy_checks import PrivacyChecks
except ImportError:
    raise unittest.SkipTest("only the whole repository has the shared checks") from None


class PrivacyTests(PrivacyChecks, unittest.TestCase):
    CASE, PLATES, KNOWN_GUIDS = ROOT, "11*", {"0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b"}  # the chat thread of the link tests

    def test_the_configuration_has_only_placeholders(self):
        block = SOURCE[SOURCE.index("# ---- CONFIGURE"):SOURCE.index('TOOL_NAME, TOOL_VERSION')]
        self.assertEqual(re.findall(r'(?m)^    (?:MANAGED|FEDERATED|TARGET)\w+ = "([^"]*)"', block), ["<SRE_AGENT_UAMI_CLIENT_ID>", "<FEDERATED_APP_CLIENT_ID>", "<TARGET_FABRIC_TENANT_ID>"])
        self.assertEqual(re.findall(r'(?m)^    (?:CROSS_TENANT_CERT|SUBSCRIPTION_IDS|WORKSPACE_IDS)\w* = (\S+)', block), ['""', '""', "[]", "[]"])


if __name__ == "__main__":
    unittest.main()
