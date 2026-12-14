"""Auto scope, workspace discovery, overrides, budgets, adaptive resolution, artifact size at 1,500 machines and the
actionable report filters. All readers are SIMULATED; nothing here calls Azure."""

import copy
import csv
import importlib.util
import io
import json
import re
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from test_infrastructure_operations import CLIENT, REFERENCE, TENANT, parameters, tool

SUB_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SUB_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SUB_OTHER_TENANT = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SUB_DISABLED = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
WS_ONE = "55555555-5555-4555-8555-555555555555"


def arc_row(subscription, name, group="rg-fleet"):
    return {"id": f"/subscriptions/{subscription}/resourceGroups/{group}/providers/Microsoft.HybridCompute/machines/{name}",
            "name": name, "type": "microsoft.hybridcompute/machines", "resourceGroup": group, "location": "test-region",
            "tags": {"Owner": "Synthetic team"}, "properties": {"status": "Connected", "osType": "Linux"}}


def machine_id(subscription, name, group="rg-fleet"):
    return f"/subscriptions/{subscription}/resourcegroups/{group}/providers/microsoft.hybridcompute/machines/{name}"


def workspace_resource(subscription, name):
    return f"/subscriptions/{subscription}/resourcegroups/rg-monitor/providers/microsoft.operationalinsights/workspaces/{name}"


def page(rows):
    return {"data": rows, "count": len(rows), "totalRecords": len(rows), "resultTruncated": "false"}


class ScopeClient:
    """Source-shaped replies; every request passes the tool's own endpoint guard first."""

    def __init__(self, config, inventories, discovery=None, workspaces=None, deny=()):
        self.config, self.inventories, self.discovery, self.workspaces = config, inventories, discovery, workspaces or []
        self.deny, self.calls, self.closed = set(deny), [], False

    def close(self):
        self.closed = True

    def request(self, method, url, source, body=None, deadline=None):
        tool._validate_endpoint(method, url, body, self.config)
        self.calls.append((method, url, source, copy.deepcopy(body)))
        if source in self.deny:
            raise tool.EvidenceError("api_failed", f"{source} returned HTTP 403; evidence is unavailable.", source, 403)
        if source == "subscription_discovery":
            if body["query"] == tool._subscription_count_query():
                return page([{"tenantId": TENANT, "state": "Enabled", "subscriptions": 5}])
            return page(self.discovery)
        if source == "subscription":
            subscription = url.split("/subscriptions/")[1].split("?")[0]
            return {"subscriptionId": subscription, "tenantId": TENANT, "state": "Enabled", "displayName": "Configured " + subscription[:4]}
        if source == "inventory":
            return page(self.inventories[body["subscriptions"][0]])
        if source == "arc_extensions":
            return page([])
        if source == "workspace_discovery":
            return page(self.workspaces)
        if source in ("Heartbeat", "Perf", "InsightsMetrics"):
            return {"tables": [{"name": "PrimaryResult", "columns": [], "rows": []}]}
        if source in ("resource_health", "monitor_alerts"):
            return {"value": []}
        raise AssertionError("Unexpected source " + source)


def auto_config(**overrides):
    return {"tenant_id": TENANT, "client_id": CLIENT, "subscription_ids": None, "workspace_ids": None, "arc_baselines": [], **overrides}


def discovery_rows():
    return [
        {"subscriptionId": SUB_A, "name": "Synthetic small", "tenantId": TENANT, "state": "Enabled", "resources": 2, "arc_machines": 2},
        {"subscriptionId": SUB_B, "name": "Synthetic large", "tenantId": TENANT, "state": "Enabled", "resources": 3, "arc_machines": 3},
        {"subscriptionId": SUB_OTHER_TENANT, "name": "Other tenant", "tenantId": "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee", "state": "Enabled", "resources": 9, "arc_machines": 9},
        {"subscriptionId": SUB_DISABLED, "name": "Disabled", "tenantId": TENANT, "state": "Disabled", "resources": 9, "arc_machines": 9},
    ]


def inventories():
    return {SUB_A: [arc_row(SUB_A, "small-" + str(index)) for index in range(2)],
            SUB_B: [arc_row(SUB_B, "large-" + str(index)) for index in range(3)]}


class AutoScopeTests(unittest.TestCase):
    def collect(self, client, **overrides):
        with patch.object(tool, "AzureReadClient", return_value=client):
            return tool._collect_live(client.config, parameters(**overrides), REFERENCE)

    def test_auto_scope_reads_arg_without_subscriptions_and_the_biggest_subscription_first(self):
        client = ScopeClient(auto_config(), inventories(), discovery_rows(), [
            {"machine": machine_id(SUB_B, "large-0"), "workspaceResourceId": workspace_resource(SUB_B, "law-synthetic"), "workspaceId": WS_ONE},
        ])
        data = self.collect(client)
        discovery = [call for call in client.calls if call[2] == "subscription_discovery"]
        self.assertTrue(discovery and all("subscriptions" not in call[3] for call in discovery))
        inventory = [call[3]["subscriptions"] for call in client.calls if call[2] == "inventory"]
        self.assertEqual(inventory, [[SUB_B], [SUB_A]])
        self.assertEqual(data["summary"]["resources"], 5)
        scope = data["scope"]
        self.assertEqual(scope["subscription_mode"], "auto")
        self.assertEqual([row["name"] for row in scope["subscriptions"]], ["Synthetic large", "Synthetic small"])
        self.assertEqual(scope["subscriptions_read"], 2)
        receipts = [row for row in data["sources"] if row["source"] == "inventory"]
        self.assertEqual([row["subscription_name"] for row in receipts], ["Synthetic large", "Synthetic small"])
        note = next(row for row in data["sources"] if row["source"] == "subscription_discovery")["note"]
        self.assertIn("1 in another tenant, 1 not Enabled", note)
        self.assertIn("3 other visible subscription(s) have no supported resources", note)
        for text in (json.dumps(scope), json.dumps([row for row in data["sources"] if not row.get("resource_id")])):
            for subscription in (SUB_A, SUB_B, SUB_OTHER_TENANT, SUB_DISABLED):
                self.assertNotIn(subscription, text, "Coverage names subscriptions by display name, never by GUID.")
        self.assertEqual({row["subscription"] for row in data["resources"]}, {"Synthetic large", "Synthetic small"})
        self.assertTrue(client.closed)

    def test_repeated_subscription_display_names_stay_distinct_in_coverage_and_filters(self):
        rows = [dict(row, name="Shared name") for row in discovery_rows()[:2]]
        data = self.collect(ScopeClient(auto_config(), inventories(), rows))
        names = [row["name"] for row in data["scope"]["subscriptions"]]
        self.assertEqual(len(set(names)), 2)
        self.assertTrue(all(name.startswith("Shared name (S") for name in names))
        self.assertEqual({row["subscription"] for row in data["resources"]}, set(names))

    def test_workspace_discovery_follows_dcr_associations_caps_ten_and_queries_each_for_its_machines(self):
        rows = [arc_row(SUB_A, "machine-" + str(index)) for index in range(12)]
        associations = [{"machine": machine_id(SUB_A, "machine-" + str(index)),
                         "workspaceResourceId": workspace_resource(SUB_A, "law-" + str(index)),
                         "workspaceId": f"{index + 1:08d}-0000-4000-8000-000000000000"} for index in range(12)]
        associations.append({"machine": machine_id(SUB_A, "machine-0"), "workspaceResourceId": workspace_resource(SUB_A, "law-1"),
                             "workspaceId": "00000002-0000-4000-8000-000000000000"})
        client = ScopeClient(auto_config(), {SUB_A: rows}, discovery_rows()[:1], associations)
        data = self.collect(client)
        receipt = next(row for row in data["sources"] if row["source"] == "workspace_discovery")
        self.assertEqual(receipt["status"], "partial")
        self.assertEqual(receipt["records"], tool.MAX_WORKSPACES)
        self.assertIn("2 not read", receipt["note"])
        self.assertEqual(data["scope"]["workspaces"][0]["name"], "law-1")
        self.assertEqual(data["scope"]["workspaces"][0]["selected_machines"], 2)
        queried = [call for call in client.calls if call[2] == "Heartbeat"]
        self.assertEqual(len(queried), tool.MAX_WORKSPACES)
        first = next(call for call in queried if "00000002-0000-4000-8000-000000000000" in call[1])
        self.assertIn(machine_id(SUB_A, "machine-0"), first[3]["query"])
        self.assertIn(machine_id(SUB_A, "machine-1"), first[3]["query"])
        self.assertNotIn(machine_id(SUB_A, "machine-2"), first[3]["query"])
        heartbeat = [row for row in data["sources"] if row["source"] == "Heartbeat"]
        self.assertEqual(heartbeat[0]["workspace"], "law-1")
        self.assertNotIn("00000002-0000-4000-8000-000000000000", json.dumps(data["scope"]) + json.dumps(heartbeat))

    def test_discovery_denied_is_an_explicit_error_and_workspace_denial_keeps_the_inventory(self):
        client = ScopeClient(auto_config(), inventories(), discovery_rows(), deny=("subscription_discovery",))
        with patch.object(tool, "AzureReadClient", return_value=client), self.assertRaises(tool.EvidenceError) as caught:
            tool._collect_live(client.config, parameters(), REFERENCE)
        self.assertEqual(caught.exception.code, "scope_discovery_failed")
        self.assertEqual(caught.exception.http_status, 403)
        self.assertFalse(any(call[2] == "inventory" for call in client.calls))
        self.assertLessEqual(tool._response_bytes(tool._failure(caught.exception)), 3500)
        client = ScopeClient(auto_config(), inventories(), discovery_rows(), deny=("workspace_discovery",))
        data = self.collect(client)
        self.assertEqual(data["summary"]["resources"], 5)
        self.assertEqual(next(row for row in data["sources"] if row["source"] == "workspace_discovery")["status"], "error")
        self.assertEqual(next(row for row in data["sources"] if row["source"] == "guest_logs")["status"], "not_configured")
        self.assertFalse(any(call[2] in ("Heartbeat", "Perf", "InsightsMetrics") for call in client.calls))
        empty = ScopeClient(auto_config(), {}, [])
        with patch.object(tool, "AzureReadClient", return_value=empty), self.assertRaises(tool.EvidenceError) as caught:
            tool._collect_live(empty.config, parameters(), REFERENCE)
        self.assertEqual(caught.exception.code, "scope_empty")

    def test_explicit_lists_override_discovery(self):
        config = auto_config(subscription_ids=[SUB_A], workspace_ids=[WS_ONE])
        client = ScopeClient(config, inventories())
        data = self.collect(client)
        self.assertFalse(any(call[2] in ("subscription_discovery", "workspace_discovery") for call in client.calls))
        self.assertEqual([call[2] for call in client.calls][:2], ["subscription", "inventory"])
        self.assertEqual([call[3]["subscriptions"] for call in client.calls if call[2] == "inventory"], [[SUB_A]])
        self.assertEqual(data["scope"]["subscription_mode"], "configured")
        self.assertEqual(data["scope"]["subscriptions"][0]["name"], "Configured aaaa")
        self.assertTrue(all(WS_ONE in call[1] for call in client.calls if call[2] in ("Heartbeat", "Perf", "InsightsMetrics")))
        self.assertEqual(next(row for row in data["sources"] if row["source"] == "Heartbeat")["workspace"], "W1")
        with patch.object(tool, "SUBSCRIPTION_IDS", "auto"), patch.object(tool, "LOG_WORKSPACE_IDS", []), \
             patch.object(tool, "TENANT_ID", TENANT), patch.object(tool, "MANAGED_IDENTITY_CLIENT_ID", CLIENT):
            configured = tool._config()
        self.assertIsNone(configured["subscription_ids"])
        self.assertIsNone(configured["workspace_ids"])
        for invalid in ("all", [SUB_A, SUB_A], ["not-a-guid"], [SUB_A] * 201):
            with self.subTest(invalid=str(invalid)[:30]), patch.object(tool, "SUBSCRIPTION_IDS", invalid), \
                 patch.object(tool, "TENANT_ID", TENANT), patch.object(tool, "MANAGED_IDENTITY_CLIENT_ID", CLIENT), \
                 self.assertRaises(tool.EvidenceError):
                tool._config()

    def test_resource_page_and_time_budgets_skip_whole_subscriptions_and_say_so(self):
        client = ScopeClient(auto_config(), inventories(), discovery_rows())
        with patch.object(tool, "MAX_RESOURCES", 2):
            data = self.collect(client)
        self.assertEqual([call[3]["subscriptions"] for call in client.calls if call[2] == "inventory"], [[SUB_A]])
        skipped = next(row for row in data["sources"] if row["source"] == "inventory" and row["status"] == "not_collected")
        self.assertEqual(skipped["subscription_name"], "Synthetic large")
        self.assertIn("3 resources exceed the 2 left", skipped["note"])
        self.assertEqual(data["scope"]["subscriptions_not_read"], 1)
        self.assertEqual(data["status"], "partial")
        client = ScopeClient(auto_config(), inventories(), discovery_rows())
        with patch.object(tool, "SCOPE_PAGE_BUDGET", 1):
            data = self.collect(client)
        self.assertEqual(len([call for call in client.calls if call[2] == "inventory"]), 1)
        self.assertIn("page scope budget", next(row for row in data["sources"] if row["status"] == "not_collected" and row["source"] == "inventory")["note"])


def fleet_snapshot(machines, period, extensions_per_machine=4):
    """SIMULATED 1,500-machine fleet: four extensions, guest CPU, memory and two volumes, heartbeats and signals."""
    params = parameters(operation="report", period=period)
    rows = [{**arc_row(SUB_A, f"srv-{index:05d}", f"rg-fleet-{index % 40:02d}"),
             "tags": {"Owner": f"team-{index % 25}", "Environment": "prod" if index % 3 else "dev"},
             "properties": {"status": "Connected" if index % 50 else "Disconnected", "osType": "Linux", "agentVersion": "1.40.0",
                            "osName": "Synthetic Linux", "osSku": "Synthetic Linux 1", "osVersion": "1.0"}}
            for index in range(machines)]
    resources = tool._normalize_resources(rows, SUB_A, "Synthetic fleet")
    window = tool._adapt_resolution(params, resources)
    catalog = (("synthetic-monitor", "Synthetic.Monitor", "SyntheticMonitor"), ("synthetic-security", "Synthetic.Security", "SyntheticSensor"),
               ("synthetic-dependency", "Synthetic.Dependency", "SyntheticDependency"), ("synthetic-patch", "Synthetic.Patch", "SyntheticPatch"))
    raw_extensions = [{"id": resource["resource_id"] + "/extensions/" + name, "name": name, "type": "microsoft.hybridcompute/machines/extensions",
                       "location": "test-region", "properties": {"publisher": publisher, "type": kind, "typeHandlerVersion": "1.30",
                       "provisioningState": "Failed" if index % 40 == 0 and name == "synthetic-patch" else "Succeeded",
                       "enableAutomaticUpgrade": True, "autoUpgradeMinorVersion": True, "instanceView": {"typeHandlerVersion": "1.30.0.0"}}}
                      for index, resource in enumerate(resources) for name, publisher, kind in catalog[:extensions_per_machine]]
    extensions = tool._normalize_arc_extensions(raw_extensions, resources, SUB_A, REFERENCE)
    seconds, start, end = window["grain_seconds"], tool._time(window["start_utc"], "test"), tool._time(window["end_utc"], "test")
    first = int(start.timestamp()) // seconds * seconds
    log_rows = []
    for index, resource in enumerate(resources):
        if index % 20 == 19:
            continue
        instant = first
        while instant < end.timestamp():
            bin_start = tool._time(tool._iso(tool.datetime.fromtimestamp(instant, tool.UTC)), "test")
            low, high = max(bin_start, start), min(bin_start + timedelta(seconds=seconds), end) - timedelta(seconds=1)
            count = max(1, int((high - low).total_seconds()) // 60)
            for namespace, name, tags, value in (
                ("Processor", "UtilizationPercentage", '{"vm.azm.ms/totalCpus":"4"}', 5 + (index * 7 + instant // seconds) % 80),
                ("Memory", "AvailableMB", '{"vm.azm.ms/memorySizeMB":"16384"}', 2000 + (index * 13 + instant // seconds) % 9000),
                ("LogicalDisk", "FreeSpacePercentage", '{"vm.azm.ms/mountId":"/"}', 20 + (index * 3) % 60),
                ("LogicalDisk", "FreeSpacePercentage", '{"vm.azm.ms/mountId":"/data"}', 30 + (index * 5) % 60),
            ):
                value = float(value) + 0.123
                log_rows.append({"resource_id": resource["resource_id"], "namespace": namespace, "name": name, "tags": tags,
                                 "time_utc": tool._iso(bin_start), "mean": value, "minimum": value * 0.9, "maximum": value * 1.05,
                                 "total": value * count, "count": count, "first_sample_utc": tool._iso(low), "last_sample_utc": tool._iso(high)})
            instant += seconds
    series, _ = tool._normalize_guest(log_rows, "InsightsMetrics", "law-synthetic", resources, window)
    heartbeats = [{"resource_id": resource["resource_id"], "source": "Heartbeat:law-synthetic", "count": 100, "first_sample_utc": window["start_utc"],
                   "last_sample_utc": tool._iso(end - timedelta(minutes=45 if index % 30 == 0 else 3)),
                   "age_at_window_end_minutes": 45 if index % 30 == 0 else 3, "qualification": "Agent telemetry recency, not application health."}
                  for index, resource in enumerate(resources) if index % 20 != 19]
    sources = [tool._source("inventory", "complete", REFERENCE, machines, pages=2, subscription="S1", subscription_name="Synthetic fleet"),
               tool._source("arc_extensions", "complete", REFERENCE, len(extensions), pages=6,
                            subscription_rows_read=len(extensions), declared_subscription_rows=len(extensions))]
    scope = {"subscription_mode": "auto", "workspace_mode": "auto",
             "subscriptions": [{"label": "S1", "name": "Synthetic fleet", "resources_found": machines, "resources_read": machines, "status": "read"}],
             "workspaces": [{"label": "W1", "name": "law-synthetic", "machines": machines, "selected_machines": machines}]}
    data = tool._finish_snapshot(resources, series, sources, heartbeats, {}, [], [], auto_config(), params, REFERENCE, machines,
                                 extensions, scope=scope)
    data["provenance"] = "SIMULATED"
    return data


class ScaleTests(unittest.TestCase):
    def test_adaptive_resolution_keeps_small_fleets_fine_and_coarsens_large_ones(self):
        small = [{"resource_id": str(index)} for index in range(40)]
        large = [{"resource_id": str(index)} for index in range(1500)]
        cases = (("last_24h", small, "PT5M", "default"), ("last_7d", small, "PT1H", "default"),
                 ("last_24h", large, "PT2H", "adaptive"), ("last_7d", large, "PT12H", "adaptive"),
                 ("previous_month", large, "P1D", "adaptive"))
        for period, resources, grain, basis in cases:
            with self.subTest(period=period, resources=len(resources)):
                params = parameters(operation="report", period=period)
                window = tool._adapt_resolution(params, resources)
                self.assertEqual((window["grain"], window["resolution"]["basis"]), (grain, basis))
                self.assertLessEqual(window["expected_bins"], tool.MAX_BINS)
                self.assertEqual(window["resolution"]["selected_resources"], len(resources))
        params = parameters(period="last_24h", grain="PT5M")
        window = tool._adapt_resolution(params, large)
        self.assertEqual((window["grain"], window["resolution"]["basis"]), ("PT5M", "requested"))

    def test_capacity_review_keeps_its_observed_time_with_wider_bins(self):
        resource = tool._normalize_resources([arc_row(SUB_A, "quiet")], SUB_A, "Synthetic")[0]

        def review(window):
            series = [{"resource_id": resource["resource_id"], "metric": metric, "series_id": metric, "grain_seconds": window["grain_seconds"],
                       "summary": {"observed_bins": window["expected_bins"], "expected_bins": window["expected_bins"],
                                   "mean": mean, "minimum_observation": low, "maximum_observation": high}}
                      for metric, mean, low, high in (("cpu_percent", 4.0, 1.0, 12.0), ("memory_available_percent", 70.0, 55.0, 80.0))]
            signals = tool._resource_signals([resource], series, [], [], REFERENCE, window)
            return [row for row in signals if row["kind"] == "capacity_review"]

        fine = parameters(operation="report", period="last_24h")["window"]
        wide = tool._adapt_resolution(parameters(operation="report", period="last_24h"), [{"resource_id": str(index)} for index in range(1500)])
        self.assertEqual((fine["grain"], wide["grain"]), ("PT5M", "PT2H"))
        self.assertTrue(review(fine), "288 five-minute bins exceed the 72-bin minimum.")
        self.assertTrue(review(wide), "A day of two-hour bins is the observed time of 288 five-minute bins.")
        short = dict(fine, expected_bins=60)
        self.assertFalse(review(short), "Fewer than 72 bins at the default resolution stay below the minimum.")
        self.assertIn("With wider bins", wide["resolution"]["note"])
        self.assertNotIn("With wider bins", fine.get("resolution", {}).get("note", ""))

    def test_1500_machine_fleet_keeps_every_artifact_within_the_limit_and_discloses_the_profile(self):
        started = time.monotonic()
        data = fleet_snapshot(1500, "last_7d")
        self.assertEqual(data["summary"]["resources"], 1500)
        self.assertEqual(data["window"]["grain"], "PT12H")
        with tempfile.TemporaryDirectory(prefix="case03-fleet-") as temporary:
            with patch.object(tool.Path, "cwd", return_value=Path(temporary)):
                result = tool._write_report(data)
            self.assertLessEqual(len(json.dumps(result).encode("utf-8")), 3500)
            for key in ("report_path", "resources_csv_path", "signals_csv_path", "snapshot_path"):
                with self.subTest(artifact=key):
                    self.assertLessEqual(Path(result[key]).stat().st_size, tool.MAX_ARTIFACT_BYTES)
            self.assertIn(result["artifact_profile"]["series_points"], ("compact", "capped"))
            written = tool._unpack_snapshot(json.loads(Path(result["snapshot_path"]).read_text(encoding="utf-8")))
            self.assertEqual(len(written["resources"]), 1500)
            self.assertEqual(len(written["series"]), len(data["series"]))
            self.assertEqual([item["summary"] for item in written["series"]], [item["summary"] for item in data["series"]])
            self.assertIn("artifact_profile", written)
            self.assertEqual(written["signals"], data["signals"])
            markup = Path(result["report_path"]).read_text(encoding="utf-8")
            self.assertIn('"infra-ops-columnar"', markup)
            rows = list(csv.DictReader(io.StringIO(Path(result["resources_csv_path"]).read_text(encoding="utf-8-sig"))))
            self.assertEqual(len(rows), 1500)
            self.assertEqual(json.loads(rows[0]["arc_extensions"])[0], "Synthetic.Dependency/SyntheticDependency · 1.30.0.0 · Succeeded · auto-upgrade on · unknown")
        self.assertLess(time.monotonic() - started, 120)

    def test_small_fleets_keep_complete_extension_records_in_the_csv(self):
        data = fleet_snapshot(3, "last_2h")
        rows = tool._resource_export_rows(data)
        self.assertEqual(rows[0]["arc_extensions"][0], data["extensions"][0])
        self.assertEqual(rows[0]["heartbeat"], data["resources"][0]["heartbeat"])
        self.assertNotIn("artifact_profile", data)

    def test_codec_three_is_lossless_and_smaller(self):
        data = fleet_snapshot(40, "last_24h")
        packed = tool._pack_snapshot_v3(data)
        self.assertEqual(packed["encoding_version"], "3.0")
        self.assertEqual(tool._unpack_snapshot(json.loads(json.dumps(packed))), data)
        self.assertLess(len(json.dumps(packed)), len(json.dumps(tool._pack_snapshot(data))))
        broken = dict(packed, strings=[[999, "x"]] + packed["strings"][1:])
        with self.assertRaises(tool.EvidenceError):
            tool._unpack_snapshot(broken)


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Optional installed Playwright enables the offline browser check.")
class ActionableCountTests(unittest.TestCase):
    def test_every_count_filters_the_register_shows_a_chip_and_export_writes_exactly_those_rows(self):
        from playwright.sync_api import Error, sync_playwright

        data = fleet_snapshot(60, "last_24h")
        markup = tool._render_html(data, tool._json_document(data))
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
            except Error as exc:
                if "is not found" in str(exc) or "Executable doesn't exist" in str(exc):
                    self.skipTest("Optional local Microsoft Edge installation is not available.")
                raise
            try:
                page = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000}).new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.set_content(markup, wait_until="load")
                controls = page.evaluate("[...document.querySelectorAll('[data-filter]')].map(b => ({spec: JSON.parse(b.dataset.filter), text: b.innerText}))")
                kinds = {control["spec"]["k"] for control in controls}
                self.assertTrue({"assessment", "owner_check", "reason", "type", "type_assessment", "check_severity", "subscription", "all"} <= kinds, kinds)
                for index, control in enumerate(controls):
                    with self.subTest(control=control["text"][:40]):
                        page.evaluate("i => document.querySelectorAll('[data-filter]')[i].click()", index)
                        shown = page.evaluate("window.infraReport.getFilteredResources().length")
                        numbers = [int(value) for value in re.findall(r"\d+", control["text"])]
                        expected = len(data["resources"]) if control["spec"]["k"] == "all" else numbers[0] if numbers else None
                        if expected is not None:
                            self.assertEqual(shown, expected)
                        if control["spec"]["k"] != "all":
                            self.assertTrue(page.is_visible("#active-row .fchip"))
                        page.evaluate("window.infraReport.clearFilters()")
                page.click("#kpis button.kpi[data-filter*='owner_check']")
                expected_ids = page.evaluate("window.infraReport.getFilteredResources().map(r => r.resource_id)")
                self.assertEqual(sorted(expected_ids), sorted(action["resource_id"] for action in data["actions"]))
                self.assertIn("With an owner check", page.inner_text("#active-row"))
                with page.expect_download() as downloaded:
                    page.click("#export-resources")
                rows = list(csv.DictReader(io.StringIO(Path(downloaded.value.path()).read_text(encoding="utf-8-sig"))))
                self.assertEqual([row["resource_id"] for row in rows], expected_ids)
                self.assertEqual({row["subscription"] for row in rows}, {"Synthetic fleet"})
                page.click("#active-row .fchip button")
                self.assertEqual(page.evaluate("window.infraReport.getFilteredResources().length"), len(data["resources"]))
                self.assertTrue(page.is_hidden("#active-row"))
                page.click("#kpis button.kpi[data-filter*='owner_check']")
                complete = int(page.inner_text("#coverage-bars .tot[data-source-status='complete']"))
                page.click("#coverage-bars .tot[data-source-status='complete']")
                self.assertTrue(page.is_visible("#source-active .fchip"))
                self.assertTrue(page.is_hidden("#active-row"))
                sources = page.evaluate("window.infraReport.getFilteredSources()")
                self.assertEqual(len(sources), complete)
                self.assertTrue(all(row["status"] == "complete" for row in sources))
                self.assertEqual(errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
