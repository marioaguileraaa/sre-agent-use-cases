"""The page in a real browser, without network. It needs Playwright and Microsoft Edge (elsewhere, its Chromium): without them, it is skipped."""
import importlib.util
import unittest

from support import CAPACITY, FIRST_DAY, GROUP_NAME, MAIL, RID, SUB, WORKSPACES, bill, files, folder, group, item, replay, sys, thirty_days, timedelta, uid

MARK = "0123456789abcdef" * 2
OPERATIONS = ("GetDatasourceDetailsWithCredentialsAsync", "GenerateDataflowSasTokenForExternalStorageAccounts", "UpdateWorkspaceManagedPrivateEndpointConnectionStatus")
WIDE = """width => [...document.querySelectorAll("body *")].filter(e => e.getBoundingClientRect().right > width + 1 && !e.closest(".tw, .chart, .links"))
    .slice(0, 5).map(e => `${e.tagName}.${e.className}: ${e.textContent.slice(0, 60)}`)"""


def long_names():
    """A saved read in which no name has a space where a line can break. Fabric gives names like these to some items, and to the operations of its services."""
    raw, read = thirty_days(before=28), {"status": "ok", "http": 200, "count": 1}
    name = lambda what, n=0: f"{what}OntologyModel{n}_graph_{MARK}"
    day = lambda n: f"{FIRST_DAY + timedelta(days=n):%Y-%m-%d}"
    for n, workspace in enumerate(raw["workspaces"]):
        workspace["name"] = name("Workspace", n)
    for n, artifact in enumerate(raw["items"]):
        artifact.update(name=name("Item", n), updated="2025-01-01T00:00:00Z")
    for n, event in enumerate(raw["events"]):
        event.update(it=name("Report", n % 3), wsid=WORKSPACES[n % 2])
    raw["events"] += [{"t": f"{day(20 + n % 5)}T1{n % 9}:00:00Z", "u": user, "a": OPERATIONS[n % 3], "itt": "SemanticModelRefreshableItem", "it": name("Dataset", n), "wsid": WORKSPACES[0]}
                      for n, user in enumerate(("Power BI Service", "StreamingProcessorBackgroundServicePrincipal" + MARK, MAIL, uid(77)) * 3)]
    raw["pbi_capacities"][0]["name"] = raw["arm_capacities"][0]["name"] = "capacity" + MARK + MARK[:23]  # 63 characters, the most that Azure accepts
    raw["arm_capacities"][0]["tags"] = {"Owner": "data_platform_team_" + MARK, "CostCenterOfTheDataPlatform_" + MARK: "platform_team_" + MARK}
    raw["arm_capacities"][0]["sub_name"] = raw["subscriptions"][0]["name"] = name("Subscription")
    raw["livy"] = [{"ws": WORKSPACES[n % 2], "item": name("Notebook", n % 4), "op": "Notebook Scheduled Run", "user_id": uid(41), "state": "Failed" if n % 4 == 0 else "Succeeded",
                    "start": f"{day(n)}T10:00:00Z", "end": f"{day(n)}T11:00:00Z", "running_s": 3600, "cap": CAPACITY} for n in range(3, 28)]
    raw["cost_rows"] += [bill(FIRST_DAY + timedelta(days=n), meter, quantity) for n in range(-28, 30) for meter, quantity in (("Spark Memory Optimized", 5), ("Copilot and AI", 3), ("EventhouseUptimeAndStreaming" + MARK, 2))]
    raw["access"] += [{"ws": workspace, "item_id": None, "ptype": "Group", "name": f"sg_analytics_business_users_{n}_{MARK}", "gid": group(n), "right": "Contributor"} for n in range(3) for workspace in WORKSPACES[:2]]
    raw["access"].append({"ws": WORKSPACES[0], "item_id": item(1), "item": name("Shared"), "item_type": "SemanticModel", "ptype": "Group", "name": GROUP_NAME, "gid": group(3), "right": "ReadWriteReshareExplore"})
    raw["group_members"] = {group(n): [{"id": uid(41), "upn": MAIL, "name": "", "created": f"{day(25)}T00:00:00Z"}, {"id": uid(42), "upn": "operator@example.invalid", "name": ""}] for n in range(4)}
    raw["refreshables"] = [{"id": uid(80 + n), "name": name("Model", n), "kind": "SemanticModel", "ws": name("Workspace"), "wsid": WORKSPACES[0], "last_status": "Completed" if n else "Failed", "last_error": not n,
                            "last_start": "2026-06-01T09:00:00Z", "last_end": "2026-06-01T10:00:00Z", "sched_enabled": True, "count": 5, "failures": 2} for n in range(3)]
    raw["onelake"] = [{"ws": WORKSPACES[0], "item": name("Lakehouse"), "item_id": item(2), "type": "Lakehouse", "bytes": 5_000_000_000, "files": 1200, "http": 200, "truncated": False, "err": None}]
    raw["items"].append({"id": item(2), "ws": WORKSPACES[0], "name": name("Lakehouse"), "type": "Lakehouse"})
    raw["tenant_settings"] = [{"name": "x", "title": "Users can create Fabric items", "enabled": True, "group": "g", "groups": ["sg_creators_" + MARK], "excluded": 0}]
    raw["sub_costs"] = [{"sub": SUB, "service": service, "rid": f"/subscriptions/{SUB}/resourcegroups/rg-{MARK}/providers/x/y/fabric{MARK}", "cost": cost} for service, cost in (("Microsoft Fabric", 90), ("DatabricksAndMachineLearning_" + MARK, 40))]
    raw["cost_monthly"] = [{"month": f"2026-{n:02d}", "rid": RID.lower(), "cost": 60 + n} for n in range(1, 13)]
    raw["sources"].update({key: dict(read) for key in ("group_members", "onelake", "refreshables", "tenant_settings")})
    return raw


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright is not installed")
class ScreenTests(unittest.TestCase):
    def test_no_name_makes_the_page_wider_than_the_screen(self):
        from playwright.sync_api import Error, sync_playwright

        with folder():
            page = files(replay(long_names()))[0]
        for text in (*OPERATIONS, "WorkspaceOntologyModel0_graph_", "NotebookOntologyModel1_graph_", "sg_analytics_business_users_1_", "Access and use by group", "LakehouseOntologyModel0_graph_"):
            self.assertIn(text, page)
        with sync_playwright() as driver:
            try:
                browser = driver.chromium.launch(headless=True, **({"channel": "msedge"} if sys.platform == "win32" else {}))
            except Error as exc:
                if "is not found" in str(exc) or "Executable doesn't exist" in str(exc):
                    self.skipTest("There is no browser for Playwright")
                raise
            for width in (320, 390, 800, 1440):
                with self.subTest(width=width):
                    screen = browser.new_page(viewport={"width": width, "height": 844}, is_mobile=width < 500, has_touch=width < 500)
                    screen.set_content(page)
                    screen.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
                    self.assertEqual((screen.evaluate("document.documentElement.scrollWidth"), screen.evaluate(WIDE, width)), (width, []))
            browser.close()


if __name__ == "__main__":
    unittest.main()
