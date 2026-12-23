"""The contract of the tool, the demo with simulated data and the answers for the chat."""
import csv
import inspect
import io
import itertools
import json
import re
import tokenize
import unittest
from pathlib import Path
from unittest.mock import patch

from support import (CAPACITY, LIMIT, LINKS, MAIL, ROOT, SOURCE, TOOL, VIEWS, FabricAPI, Page, bad_joins, clock, files, folder, load, offline, replay, size, small_read, sys, tool, uid)


def visible(text):
    return re.sub(r"base64,[A-Za-z0-9+/=]+", "base64,", text)


class ContractTests(unittest.TestCase):
    def test_signature_and_constants(self):
        self.assertEqual([(p.name, p.default) for p in inspect.signature(load()).parameters.values()],
                         [("operation", "report"), ("period", "last_30d"), ("identities", "masked"), ("view", "overview"), ("limit", 15)])
        # deploy.ps1 and the tests write one line for each constant
        for name in ("MANAGED_IDENTITY_CLIENT_ID", "FEDERATED_APP_CLIENT_ID", "TARGET_FABRIC_TENANT_ID", "CROSS_TENANT_CERT_KEYVAULT_URL", "CROSS_TENANT_CERT_NAME", "LOCAL_TIMEZONE",
                     "SUBSCRIPTION_IDS", "WORKSPACE_IDS", "READ_ONELAKE", "READ_GROUP_MEMBERS", "AGENT_ACCESS_GROUP", "READ_SECONDS"):
            self.assertEqual(len(re.findall(rf"(?m)^    {name} = .*$", SOURCE)), 1, name)

    def test_the_tool_parses_before_python_3_12(self):
        """Older versions reject an f-string that contains its own quotes, a backslash or a comment. On them, compiling is the test."""
        compile(SOURCE, str(TOOL), "exec")
        if not hasattr(tokenize, "FSTRING_START"):
            return
        quotes, wrong = [], []
        for part in tokenize.generate_tokens(io.StringIO(SOURCE).readline):
            text = part.string.lstrip("rRbBuUfF")
            quote = text[:3] if text[:3] in ('"' * 3, "'" * 3) else text[:1]
            if quotes and (part.type in (tokenize.STRING, tokenize.FSTRING_START) and (any(q == quote or q == quote[0] for q in quotes) or "\\" in part.string) or part.type == tokenize.COMMENT):
                wrong.append(part.start[0])
            if part.type == tokenize.FSTRING_START:
                quotes.append(quote)
            elif part.type == tokenize.FSTRING_END:
                quotes.pop()
        self.assertEqual(wrong, [])

    def test_a_wrong_configuration_stops_live_runs_before_any_network_call(self):
        other = "FEDERATED_APP_CLIENT_ID and TARGET_FABRIC_TENANT_ID go together"
        cases = ((load(), "MANAGED_IDENTITY_CLIENT_ID"), (tool(FEDERATED_APP_CLIENT_ID=uid(7)), other), (tool(TARGET_FABRIC_TENANT_ID=uid(7)), other),
                 (tool(SUBSCRIPTION_IDS=["my subscription"]), "SUBSCRIPTION_IDS"), (tool(WORKSPACE_IDS=["finance"]), "WORKSPACE_IDS"),
                 (tool(READ_SECONDS="300"), "READ_SECONDS"))
        with folder() as here, offline():
            for main, text in cases:
                for operation in ("report", "summary"):
                    with self.subTest(text=text, operation=operation):
                        answer = main(operation=operation)
                        self.assertEqual((answer["status"], answer["operation"], answer["error"]["code"], answer["read_only"]), ("error", operation, "configuration_required", True))
                        self.assertIn(text, answer["error"]["message"])
            self.assertFalse(list(here.iterdir()))

    def test_invalid_parameters_return_clear_errors(self):
        main = load()
        cases = (({"operation": "delete"}, "operation must be one of: report, summary, self_test."), ({"period": "last_90d"}, "period must be one of"), ({"identities": "everyone"}, "masked, visible"),
                 ({"operation": "summary", "view": "all"}, "view must be one of"), ({"view": "meters"}, "operation=summary"), ({"limit": 0}, "1 to 50"), ({"limit": 51}, "1 to 50"),
                 ({"limit": True}, "1 to 50"), ({"limit": "many"}, "1 to 50"), ({"operation": 7}, "operation must be one of"))
        with offline():
            for call, text in cases:
                with self.subTest(call=call):
                    answer = main(**call)
                    self.assertEqual((answer["status"], answer["error"]["code"]), ("error", "invalid_parameter"))
                    self.assertIn(text, answer["error"]["message"])

    def test_missing_packages_and_unexpected_errors_are_reported_without_details(self):
        with folder() as here, offline():
            answer = tool()()
            self.assertEqual(answer["error"]["code"], "dependency_missing")
            self.assertEqual(answer["error"]["message"], "The agent is new and is still preparing Python. Ask again in 5 minutes.")
            self.assertFalse(list(here.iterdir()))
        api = FabricAPI()
        with folder(), patch.dict(sys.modules, api.modules()), patch("html.escape", side_effect=RuntimeError(MAIL)), patch("time.sleep"):
            answer = tool()()
        self.assertEqual(answer["error"]["code"], "unexpected_error")
        self.assertIn("RuntimeError", answer["error"]["message"])
        self.assertNotIn(MAIL, json.dumps(answer))


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {}
        for days in (30, 14, 7):
            with folder() as here, offline(), clock(2026, 12, 22, 9, 30, 0):
                answer = load()(operation="self_test", period=f"last_{days}d")
                cls.runs[days] = (answer, *files(answer), sorted(p.name for p in here.iterdir()))

    def test_the_offline_report_says_that_it_is_simulated(self):
        for days, (answer, page, data, chargeback, meters, names) in self.runs.items():
            with self.subTest(days=days):
                self.assertEqual(len(names), 4)
                self.assertTrue(all(name.startswith("fabric-finops-simulated-") for name in names))
                self.assertEqual((answer["status"], answer["operation"], answer["data_mode"], data["data_mode"], answer["coverage"]["status"]), ("ok", "self_test", "synthetic", "synthetic", "complete"))
                self.assertIn("SIMULATED DATA as of 18 Dec 2026", answer["note"])
                self.assertIn("SIMULATED DATA</title>", page)
                self.assertIn("Simulated data as of 18 Dec 2026", page.split('class="secnav"')[0])
                self.assertIn("Simulated data as of 18 Dec 2026", page.split("<footer>")[1])
                self.assertNotIn("Live data", page)
                self.assertEqual(len(data["cost_daily"]), days)
                self.assertGreater(len(chargeback.splitlines()), 8)
                self.assertGreater(len(meters.splitlines()), days)

    def test_the_page_is_offline_and_in_english(self):
        page = self.runs[30][1]
        self.assertIn('<html lang="en">', page)
        self.assertIn("default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'", page)
        self.assertEqual(re.findall(r'<(?:img|script|link|iframe)[^>]*\s(?:src|href)="([^"]*)"', page), [])
        self.assertTrue(all(url.startswith("https://learn.microsoft.com/") for url in re.findall(r'<a href="(http[^"]*)"', page)))
        self.assertEqual(re.findall(r'<section class="sec" id="([^"]+)"', page),
                         ["actions", "costs", "changes", "usage", "consumers", "chargeback", "access", "commitments", "governance", "questions", "coverage", "conclusion"])
        for anchor in re.findall(r'href="#([^"]+)"', page):
            self.assertIn(f'id="{anchor}"', page)

    def test_the_configuration_does_not_change_the_demo(self):
        with folder(), offline(), clock(2026, 12, 22, 9, 30, 0):
            answer = tool(READ_ONELAKE=False, READ_GROUP_MEMBERS=False, WORKSPACE_IDS=[uid(11)], SUBSCRIPTION_IDS=[uid(12)])(operation="self_test")
        for key in ("headline", "chargeback", "top_actions"):
            self.assertEqual(answer[key], self.runs[30][0][key])

    def test_the_demo_is_the_same_until_the_next_18th_and_can_cross_the_year(self):
        figures = lambda data: {key: value for key, value in data.items() if key not in ("generated_utc", "analysis_seconds")}
        for day in ((2026, 12, 18), (2026, 12, 31), (2027, 1, 1), (2027, 1, 17)):
            with self.subTest(day=day), folder(), offline(), clock(*day, 23, 59, 59):
                self.assertEqual(figures(files(load()(operation="self_test"))[1]), figures(self.runs[30][2]))
        with folder(), offline(), clock(2027, 1, 18, 11, 30, 0):
            answer = load()(operation="self_test")
            page, data = files(answer)[:2]
        self.assertEqual((answer["from"], answer["to"]), ("2026-12-19", "2027-01-17"))
        self.assertIn("19 Dec 2026 to 17 Jan 2027", page)
        self.assertEqual([m["month"] for m in data["cost_monthly"]], [f"2026-{n:02d}" for n in range(2, 13)] + ["2027-01"])
        self.assertFalse(re.search(r"\b(2025|2028)\b", visible(page)))

    def test_the_demo_tells_the_same_story_in_every_month(self):
        for month in range(1, 13):  # The 18th falls on a different weekday in each one.
            for days in (30, 7):
                with self.subTest(month=month, days=days), folder(), offline(), clock(2027, month, 20, 8, 0, 0):
                    answer = load()(operation="self_test", period=f"last_{days}d")
                    data = files(answer)[1]
                    self.assertGreater(answer["headline"]["possible_saving_per_month"], 0)
                    if days == 30:
                        self.assertEqual((answer["actions_total"], len(data["low_use_days"])), (15, 2))
                        self.assertEqual([m["kind"] for m in data["capacity_changes"]], ["size", "no pause", "start"])
                        self.assertEqual(data["change"]["reasons"][0]["reason"], "Size of the capacity")

    def test_the_page_is_well_formed_and_every_sentence_is_joined_well(self):
        self.assertTrue(bad_joins("One.. Two") and bad_joins({"a": ["One.Two"]}) and bad_joins("<!doctype html><p><b>One</b> . Two</p>"))
        for days, (answer, page, data, chargeback, meters, _) in self.runs.items():
            with self.subTest(days=days):
                self.assertEqual(Page(page).problems, [])
                self.assertEqual(len(Page(page).ids), len(set(Page(page).ids)))
                self.assertEqual(bad_joins(answer, page, data, chargeback, meters), [])

    def test_figures_reconcile_to_the_cent(self):
        for days, (answer, _, data, chargeback, meters, _) in self.runs.items():
            with self.subTest(days=days):
                total = data["headline"]["total_cost"]
                self.assertEqual(round(sum(r["total"] for r in data["chargeback_by_workspace"]) + sum(data["chargeback_not_assignable"].values()), 2), total)
                self.assertTrue(all(round(r["direct"] + r["idle_share"], 2) == r["total"] for r in data["chargeback_by_workspace"]))
                short = answer["chargeback"]
                self.assertEqual(round(sum(r["total"] for r in short["top"]) + short["other_workspaces"] + short["not_allocated"], 2), short["total"])
                self.assertAlmostEqual(sum(float(r["total"]) for r in csv.DictReader(io.StringIO(chargeback))), total, places=2)
                self.assertAlmostEqual(sum(float(r["cost"]) for r in csv.DictReader(io.StringIO(meters))), total, places=2)
                self.assertAlmostEqual(data["subscription_context"]["by_service"]["Microsoft Fabric"], total, places=2)
                self.assertAlmostEqual(sum(d["cu_h_billed"] for d in data["cost_daily"]) / (data["headline"]["on_hours"] * 64), 1, delta=0.02)
                change = data["change"]
                self.assertAlmostEqual(sum(r["effect"] for r in change["reasons"]), change["delta"], delta=0.03)
                self.assertAlmostEqual(change["cost"] - change["cost_before"], change["delta"], delta=0.011)
        month = self.runs[30][2]
        self.assertAlmostEqual(month["cost_monthly"][-1]["cost"], sum(d["cost"] for d in month["cost_daily"] if d["date"].startswith("202612")), delta=0.2)
        self.assertEqual(len(month["cost_monthly"]), 12)

    def test_every_section_has_something_to_explain(self):
        data = self.runs[30][2]
        self.assertEqual({a["kind"] for a in data["actions"]}, {"saving", "avoidable cost", "scenario", "check", "risk", "governance point"})
        self.assertEqual(set(data["reservation"]["breakeven_uptime_pct"]), {"1y", "3y"})
        self.assertEqual([s["sku"] for s in data["size_scenarios"]], ["F32", "F16", "F8"])
        self.assertTrue(any(w["days_with_work_cut"] for w in data["pause_whatif"]) and any(not w["days_with_work_cut"] and w["hours_saved"] for w in data["pause_whatif"]))
        for key in ("failed_refreshes", "stale_refreshes", "idle_workspaces_on_paid_capacity", "low_use_days", "tenant_settings", "spark_notebooks", "access_by_group", "capacity_changes"):
            self.assertTrue(data[key], key)
        self.assertEqual({c["sku"] for c in data["capacities"]}, {"F64", "F8", "FT1"})
        self.assertEqual(data["onelake"]["objects_complete"], data["onelake"]["objects_targeted"])
        owners = {a["owner_source"] for a in data["actions"] if a["owner"]}
        self.assertEqual(owners, {"tag owner of resource group rg-fabric-prod", "admin group of Data Platform", "admin group of Finance Reporting"})

    def test_people_are_masked_and_shown_only_on_request(self):
        for _, page, data, chargeback, meters, _ in self.runs.values():
            for text in (page, json.dumps(data), chargeback, meters):
                self.assertNotRegex(visible(text), r"contoso\.example|\buser\d\d")
            self.assertRegex(page, r"Person \d{3}")
            self.assertIn("Data engineering", page)  # groups keep their name
        with folder(), offline(), clock(2026, 12, 22, 9, 30, 0):
            answer = load()(operation="self_test", identities="visible")
            page, data = files(answer)[:2]
        self.assertIn("user19@contoso.example", page)
        self.assertNotRegex(page, r"Person \d{3}")
        self.assertIn("People visible", page)
        self.assertEqual((data["identities"], data["headline"]), ("visible", self.runs[30][2]["headline"]))

    def test_english_numbers_and_no_spanish(self):
        page, data = self.runs[30][1], self.runs[30][2]
        self.assertIn(f'{data["headline"]["total_cost"]:,.2f}<small>USD</small>', page)
        self.assertNotRegex(page, r"\d{1,3}(\.\d{3})+,\d\d")
        words = ("el la los las que por para una uno sin coste costes capacidad periodo ahorro horas uso reparto fuentes gobierno acceso grupo persona encendida pausa reserva carga "
                 "actividad cobertura lectura datos informe precio medidor cuaderno sesiones disponible revisar evaluar simulado").split()
        spanish = re.compile(r"(?<![\w-])(" + "|".join(words) + r")(?![\w-])|[\u00e1\u00e9\u00ed\u00f3\u00fa\u00f1\u00bf\u00a1]", re.I)
        source = re.sub(r'(?s)frozenset\("""[^"]*"""', "", SOURCE)  # the words of the name of a team are also in Spanish and Catalan
        for text in [source, page, json.dumps(data, ensure_ascii=False), *self.runs[30][3:5], (ROOT / "skills" / "fabric-chargeback-live" / "SKILL.md").read_text(encoding="utf-8")]:
            found = spanish.search(visible(text))
            self.assertIsNone(found, found and visible(text)[max(0, found.start() - 60):found.end() + 60])


class LookTests(unittest.TestCase):
    NEUTRAL = ("#f3f7fa", "#062e26", "#0b5345", "#083d33", "#cfe8e0", "#8fe0cb", "#117865", "#e6f4f1", "#bfe0d7", "#bfe3d9", "#cfe9e3", "#a3c8be", "#e8f4f0", "#1d8573", "11,83,69")
    COLORS = re.search(r"(?s)\n    BRAND_COLORS = (\{.*?\n    \})", SOURCE)[1]

    def page(self, *changes):
        """The page of the demo with some changes in the code of the tool."""
        text, namespace = SOURCE, {"__name__": "fabric_tool"}
        for old, new in changes:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        exec(compile(text, str(TOOL), "exec"), namespace)
        with folder(), offline(), clock(2026, 12, 22, 9, 30, 0):
            return files(namespace["main"](operation="self_test", period="last_7d"))[0]

    def test_the_explanation_of_a_meter_has_room(self):
        """With three long names in the last column, the browser left the first one so narrow that the explanation took seven lines."""
        page = self.page()
        table = page[page.index("<h3>Cost by meter</h3>"):].partition("</table>")[0]
        self.assertIn('<table class="stk meters"', table)
        self.assertIn("table.meters th:first-child{width:30%}", page)
        self.assertIn("table.meters td.w{max-width:0}", page)  # the names of the last column do not take room from it
        self.assertRegex(table, r'<td class=w[^>]*><span class="it" title="([^"]+)">\1</span>')

    def test_a_brand_changes_only_its_block(self):
        block = SOURCE[SOURCE.index("# ---- BRAND"):SOURCE.index("TOOL_NAME, TOOL_VERSION")]
        self.assertLess(SOURCE.index("LOCAL_TIMEZONE = "), SOURCE.index("# ---- BRAND"))  # after the constants, whose lines are in a picture of the guide
        rest = SOURCE.replace(block, "").lower()
        self.assertEqual([color for color in self.NEUTRAL if color in rest], [])
        names = re.findall(r'(?m)^        "(\w+)": "#[0-9a-f]{6}",', self.COLORS)
        self.assertEqual(len(names), self.COLORS.count('": "'))
        own = "{" + ", ".join(f'"{name}": "#{n + 16:02x}{n + 32:02x}{n + 48:02x}"' for n, name in enumerate(names)) + "}"
        for logo, shown in (("<svg viewBox='0 0 9 9'><path d='M0 0h9v9H0z'/></svg>", "<span class=\"wm\"><svg viewBox='0 0 9 9'><path d='M0 0h9v9H0z'/></svg><span class=\"vh\">Example &amp; Group</span></span>"),
                            ("data:image/png;base64,iVBORw0KGgo=", '<span class="wm"><img class="logo" src="data:image/png;base64,iVBORw0KGgo=" alt="Example &amp; Group"></span>'),
                            ("", '<span class="wm">Example &amp; Group</span>')):
            with self.subTest(logo=logo[:10]):
                page = self.page((self.COLORS, own), ('BRAND_NAME = "Azure SRE Agent"', 'BRAND_NAME = "Example & Group"'), ('BRAND_LOGO = ""', f"BRAND_LOGO = {logo!r}"))
                self.assertIn(shown, page)
                self.assertEqual([color for color in self.NEUTRAL if color in page.lower()], [])
                self.assertEqual(Page(page).problems, [])
                self.assertIn("Generated by Azure SRE Agent", page)  # the brand is of the company, and the agent still makes the report

    def test_the_warnings_of_the_summary_can_be_read_on_the_color_of_the_brand(self):
        def light(color):
            parts = [int(color[n:n + 2], 16) / 255 for n in (1, 3, 5)]
            return sum(w * (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4) for w, p in zip((0.2126, 0.7152, 0.0722), parts))
        ratio = lambda a, b: (max(light(a), light(b)) + 0.05) / (min(light(a), light(b)) + 0.05)
        for summary, text in (("#0b5345", "#ffffff"), ("#fff1ec", "#262626")):  # a dark summary, and a light one
            page = self.page(('"summary_top": "#0b5345"', f'"summary_top": "{summary}"'), ('"summary_bottom": "#083d33"', f'"summary_bottom": "{summary}"'), ('"summary_text": "#ffffff"', f'"summary_text": "{text}"'))
            found = re.findall(r"--(?:sim|act|look|good):(#[0-9a-f]{6})", page)
            self.assertEqual(len(found), 4)
            for color in found:
                self.assertGreaterEqual(ratio(color, summary), 4.5, (color, summary))


class AnswerTests(unittest.TestCase):
    THREAD = "0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b"

    def check(self, answer):
        self.assertLessEqual(size(answer), LIMIT)
        self.assertEqual(list(answer)[:3], ["status", "operation", "data_mode"])
        self.assertTrue(answer["period"] and answer["coverage"]["activity_days_read"] and answer["read_only"])

    def in_chat(self, here, place="/root/sreagent"):
        """The folder of a chat, as the platform names it in the two places where a tool can run."""
        thread = self.THREAD

        class Thread(type(Path())):
            def as_posix(self):
                return f"{place}/terminalRoot/tmp/ThreadFiles/{thread}"
        return patch("pathlib.Path.cwd", return_value=Thread(here))

    def test_every_view_of_the_demo_fits_and_writes_no_files(self):
        with folder() as here, offline():
            main = load()
            for period, view, limit in itertools.product(("last_30d", "last_7d"), VIEWS[1:], (1, 50)):
                with self.subTest(period=period, view=view, limit=limit):
                    answer = main(operation="self_test", period=period, view=view, limit=limit)
                    self.check(answer)
                    self.assertEqual((answer["view"], answer["data_mode"]), (view, "synthetic"))
                    self.assertIn("SIMULATED DATA", answer["note"])
                    self.assertLessEqual(len(answer.get("rows", [])), limit)
                    self.assertEqual(answer.get("rows_shown", 0), len(answer.get("rows", [])))
                    self.assertEqual(bad_joins(answer), [])
            self.assertFalse(list(here.iterdir()))

    def test_the_answer_of_a_report_has_what_a_short_answer_needs(self):
        with folder() as here, offline(), clock(2026, 12, 22, 9, 30, 0), self.in_chat(here):
            answer = load()(operation="self_test")
            self.check(answer)
            self.assertEqual(list(answer)[3:8], ["sharing_mode", *LINKS])
            self.assertEqual((answer["sharing_mode"], answer["verdict"], len(answer["top_actions"])), ("native_ui", "Action required", 3))
            self.assertIn("mostly because of the size: F32 to F64 on 09 Nov, by Person", answer["summary"])
            self.assertNotIn("<", answer["summary"])
            self.assertEqual(answer["cost_note"], "The last 2 days can still change")
            self.assertTrue(all("(tag owner of resource group rg-fabric-prod)" in a["owner"] for a in answer["top_actions"]))
            self.assertFalse([a for a in answer["top_actions"] if "alternative" in a["unit"].lower()])  # three different things to do, not two ways of the same one
            # the report for the portal: the same name and description in every run, and a file that is not one more link for the user
            live = answer["live_report"]
            self.assertEqual((live["name"], live["description"]), ("Fabric FinOps report, last 30 days (fabric-chargeback-live, simulated data)",
                                                                   "Microsoft Fabric FinOps report with SIMULATED data, made by generate-fabric-chargeback-report. Each demo updates it."))
            self.assertRegex(live["file"], rf"^tmp/ThreadFiles/{self.THREAD}/fabric-finops-simulated-[\w-]+-live\.html$")  # SaveReport only finds a path of the workspace
            page = (here / live["file"].rsplit("/", 1)[1]).read_text(encoding="utf-8")
            self.assertIn("nonce-{REPORT_NONCE}", page)
            self.assertNotRegex(re.sub(r"(?s)<(script|style)\b.*?</\1>", "", page), r"<[^>]+\sstyle=")
            self.assertEqual(len(list(here.iterdir())), 5)
            with self.in_chat(here, "/usr"):
                self.assertEqual(load()(operation="self_test")["live_report"]["file"].split("fabric-finops-")[0], f"tmp/ThreadFiles/{self.THREAD}/")
            # with people visible it stays out of the portal, where everybody who can open the agent would read it
            shown = load()(operation="self_test", identities="visible")
            self.assertNotIn("live_report", shown)
            self.assertEqual(len(list(here.glob("*-live.html"))), 2)

    def test_a_failure_with_the_portal_never_loses_the_report(self):
        with folder() as here, offline(), self.in_chat(here), patch("pathlib.Path.write_text", side_effect=OSError("full")):
            answer = load()(operation="self_test")
        self.assertEqual((answer["status"], "live_report" in answer), ("ok", False))

    def test_a_very_large_tenant_keeps_the_page_small_and_the_total_right(self):
        raw = small_read()
        raw["cost_rows"] = [dict(row, cost=row["cost"] * 1000) for row in raw["cost_rows"]]
        many = [f"10000000-0000-4000-8000-{n:012d}" for n in range(500)]
        raw["workspaces"] += [{"id": wid, "name": f"Workspace {n}", "type": "Workspace", "capacity_id": CAPACITY} for n, wid in enumerate(many)]
        raw["scope"] += many
        raw["events"] += [{"t": "2026-12-15T10:00:00Z", "u": "user@example.invalid", "a": "ViewReport", "itt": "Report", "it": f"Report {n}", "wsid": wid} for n, wid in enumerate(many[:400])]
        raw["livy"] = [{"ws": many[0], "item": "Prepare", "op": "Notebook Scheduled Run", "user_id": uid(41), "state": "Succeeded", "start": f"2026-12-15T{n // 60 % 24:02d}:{n % 60:02d}:00Z",
                        "end": f"2026-12-15T{n // 60 % 24:02d}:{n % 60:02d}:50Z", "running_s": 50, "cap": CAPACITY} for n in range(600)]
        raw["access"] += [{"ws": wid, "item_id": None, "ptype": "Group", "name": f"Group {n % 90}", "gid": f"20000000-0000-4000-8000-{n % 90:012d}", "right": "Viewer"} for n, wid in enumerate(many + many)]
        with folder():
            answer = replay(raw)
            page, data, table, _ = files(answer)
        self.check(answer)
        self.assertEqual(Page(page).problems, [])
        self.assertLess(len(page), 700_000)
        self.assertEqual(page.count('<i class="sp"'), 1)  # sessions one after another are one line of the chart
        self.assertRegex(page, r"\d+ more workspaces: the CSV file has all of them")
        self.assertIn("The first 40 of 90 groups: the JSON file has all of them.", page)
        self.assertIn(">and 4 more<", page)
        charged = [row for row in data["chargeback_by_workspace"] if row["total"]]
        self.assertGreater(len(charged), 400)
        self.assertGreaterEqual(table.count("\n"), len(charged))
        self.assertAlmostEqual(sum(row["total"] for row in charged) + sum(data["chargeback_not_assignable"].values()), data["headline"]["total_cost"], 2)

    def test_links_come_first_and_survive_a_very_large_tenant(self):
        raw = small_read()
        long_name = "\u00c1rea de an\u00e1lisis \u2013 \u5206\u6790 " * 6
        raw["scope"] = [uid(n) for n in range(6, 60)]
        for n in range(6, 60):
            raw["workspaces"].append({"id": uid(n), "name": f"{long_name}{n}", "type": "Workspace", "capacity_id": CAPACITY})
            raw["events"] += [{"t": "2026-12-15T10:00:00Z", "u": f"user{n}@example.invalid", "a": "ViewReport", "itt": "Report", "it": f"{long_name}{n}", "wsid": uid(n)}] * 3
        raw["sources"].update({f"token_{key}": {"status": "error", "note": "Could not get the read credential"} for key in ("fab", "pbi", "arm", "sto", "gr")})
        with folder() as here:
            with self.in_chat(here):
                answer = replay(raw, limit=50)
            self.check(answer)
            self.assertEqual(list(answer)[3:8], ["sharing_mode", *LINKS])
            for key in LINKS:
                self.assertRegex(answer[key], rf"^/api/files/tmp/ThreadFiles/{self.THREAD}/fabric-finops-[\w.-]+$")
                self.assertTrue((here / answer[key].rsplit("/", 1)[1]).exists())
            self.assertIn("live_report", answer)
            capped = 0
            for view in VIEWS:
                short = replay(raw, operation="summary", view=view, limit=50)
                self.check(short)
                capped += bool(short.get("transport_capped"))
            self.assertGreater(capped, 2)


if __name__ == "__main__":
    unittest.main()
