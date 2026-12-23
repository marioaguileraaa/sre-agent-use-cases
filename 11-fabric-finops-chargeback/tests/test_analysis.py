"""Conclusions over small saved reads: coverage, settled days, why the cost changed, owners, price paid and masked people."""
import json
import unittest
from datetime import timedelta

from support import (CAPACITY, FIRST_DAY, GROUP_NAME, MAIL, NAME, PERSON, RID, WORKSPACES, bad_joins, bill, files, folder, power, replay, size, small_read, thirty_days, uid)


def day(n):
    """Day n of the thirty days of the saved read: 0 is 16 November and 29 is 15 December. The settled ones are 0 to 27."""
    return FIRST_DAY + timedelta(days=n)


def key(n):
    return day(n).strftime("%Y%m%d")


def run(raw, constants=None, **call):
    with folder():
        answer = replay(json.loads(json.dumps(raw)), constants, **call)
        page, data, chargeback, meters = files(answer)
    problems = bad_joins(answer, page, data, chargeback, meters)
    if problems:
        raise AssertionError(problems)
    return answer, page, data, chargeback


class CoverageTests(unittest.TestCase):
    def test_thirty_days_use_the_27_that_fabric_keeps_and_are_complete(self):
        answer, page, data, _ = run(thirty_days(), limit=50)
        self.assertEqual((answer["status"], answer["coverage"]["status"], answer["coverage"]["activity_days_read"]), ("ok", "complete", "27 of 30"))
        used = data["pause_analysis"]
        self.assertEqual((used["evaluable"], used["intervals_used"], used["intervals_on_days_without_activity_data"]), (True, 25, 3))
        # 25 intervals x (5 h after the last activity - 1 h of margin) x 0.20 EUR per hour, in 28 settled days: the days that were not read add nothing.
        self.assertEqual(data["headline"]["monthly_saving_identified"], 21.43)
        self.assertIn("3 intervals that touch days without activity data", page)
        self.assertIn("Activity data: 27 of 30 days.", page)
        self.assertEqual({w["pause_hour_utc"]: w["hours_saved"] for w in data["pause_whatif"]}[18], 50)
        self.assertEqual((data["people_with_access"]["without_activity"], data["idle_workspaces_on_paid_capacity"]), (1, ["Operations example"]))
        raw = thirty_days(unread=4)  # one of the days that Fabric does keep was not read
        self.assertEqual(run(raw)[0]["coverage"]["status"], "partial")

    def test_absence_needs_14_complete_days_and_spark(self):
        few, spark = thirty_days(unread=17), thirty_days()
        spark["sources"]["spark"]["status"] = "partial"
        for raw in (few, spark):
            data = run(raw)[2]
            self.assertIsNone(data["people_with_access"]["without_activity"])
            self.assertIsNone(data["idle_workspaces_on_paid_capacity"])
            self.assertFalse(any("without recorded activity" in a["title"] for a in data["actions"]))
        self.assertEqual(run(few)[2]["pause_analysis"]["intervals_used"], 11)
        self.assertIsNone(data["headline"]["monthly_saving_identified"])

    def test_who_could_run_spark_where_it_was_not_read_is_not_called_inactive(self):
        raw = dict(thirty_days(), scope=WORKSPACES[:1])
        raw["access"] += [{"ws": WORKSPACES[1], "item_id": None, "ptype": "User", "email": f"{role.lower()}@example.invalid", "right": role} for role in ("Contributor", "Viewer")]
        for scope, inactive, unknown in ((WORKSPACES[:1], 2, 1), (WORKSPACES[:2], 3, 0)):  # the second one: Spark was read in both workspaces
            answer, page, data, _ = run(dict(raw, scope=scope))
            self.assertEqual((data["people_with_access"]["without_activity"], data["people_with_access"]["activity_not_known"]), (inactive, unknown))
            self.assertEqual(f"Not known for {unknown} more" in page, bool(unknown))
        raw["access"].append({"ws": WORKSPACES[1], "item_id": None, "ptype": "Group", "name": GROUP_NAME, "gid": uid(31), "right": "Contributor"})
        for members, inactive, unknown in (({}, 0, 3), ({uid(31): [{"id": uid(41), "upn": "viewer@example.invalid", "name": "", "created": None}]}, 1, 2)):  # a viewer can also be in that group
            raw["sources"]["group_members"]["status"], raw["group_members"] = "ok" if members else "optional", members
            data = run(raw)[2]
            self.assertEqual((data["people_with_access"]["without_activity"], data["people_with_access"]["activity_not_known"]), (inactive, unknown))
            with folder():
                rows = replay(json.loads(json.dumps(raw)), operation="summary", view="groups")["rows"]
            self.assertEqual([r["spark_not_read_in"] for r in rows], ["1 workspace"])

    def test_missing_cost_is_unknown_and_not_zero(self):
        raw = small_read()
        raw["cost_rows"], raw["sources"]["cost"] = [], {"status": "error", "http": 403}
        answer, page, data, _ = run(raw)
        self.assertEqual((answer["status"], answer["headline"]["cost"], data["change"], data["chargeback_by_workspace"]), ("partial", None, None, None))
        self.assertIn("HTTP 403", answer["cost_unavailable_reason"])
        self.assertIn("The change cannot be explained in this run.", page)
        self.assertNotIn("cost_note", answer)

    def test_a_capacity_that_is_paused_when_the_report_runs_can_be_in_use(self):
        raw = thirty_days()
        base = run(raw)[2]
        raw["pbi_capacities"][0]["state"] = raw["arm_capacities"][0]["state"] = "Paused"
        idle = json.loads(json.dumps(raw))  # with little use, it is still a capacity that somebody uses
        for row in idle["cost_rows"]:
            row["qty"] = 22 if row["meter"].startswith("Compute") else 2
        self.assertFalse([a["title"] for a in run(idle)[2]["actions"] if "paused capacity" in a["title"]])
        data = run(raw)[2]
        self.assertEqual(data["capacities"][0]["finding"], base["capacities"][0]["finding"] + ", paused now")
        self.assertEqual((data["idle_workspaces_on_paid_capacity"], data["headline"]["on_hours"]), (["Operations example"], base["headline"]["on_hours"]))
        spare = RID.lower().replace("demo", "spare")  # another capacity, without workspaces: some are only for Copilot
        raw["pbi_capacities"].append({"id": uid(90), "name": "spare", "sku": "F8", "state": "Paused", "region": "swedencentral", "admins": 0})
        raw["arm_capacities"].append(dict(raw["arm_capacities"][0], id=spare, name="spare", sku="F8"))
        decide = lambda data: any("spare" in a["title"] for a in data["actions"])
        self.assertTrue(decide(run(raw)[2]))
        used = dict(raw, cost_rows=raw["cost_rows"] + [dict(bill(day(12), "Copilot in Fabric", 10), rid=spare)])
        self.assertFalse(decide(run(used)[2]))
        unread = json.loads(json.dumps(raw))
        unread["sources"]["cost"]["status"] = "error"
        self.assertFalse(decide(run(unread)[2]))

    def test_the_work_on_a_capacity_whose_bill_was_not_read_takes_no_part_of_this_one(self):
        raw, far = small_read(), WORKSPACES[1]
        raw["cost_rows"].append(bill(day(27), "Spark Memory Optimized", 10))
        raw["livy"] = [{"ws": w, "item": f"Prepare {n}", "op": "Notebook", "user_id": PERSON, "state": "Failed", "start": "2026-12-13T10:00:00Z", "end": "2026-12-13T11:00:00Z", "running_s": 3600} for n, w in enumerate(WORKSPACES[:2])]
        raw["access"] += [{"ws": w, "item_id": None, "ptype": "Group", "name": f"Unit {n}", "gid": uid(31 + n), "right": "Viewer"} for n, w in enumerate(WORKSPACES[:2])]
        raw["group_members"] = {uid(31 + n): [{"id": uid(41), "upn": "operator@example.invalid", "name": "", "created": None}] for n in range(2)}
        raw["sources"]["group_members"] = {"status": "ok"}
        costs = lambda data: {r["workspace"]: r["total"] for r in data["chargeback_by_workspace"]}
        self.assertEqual(sum(costs(run(raw)[2]).values()), 34.6)
        raw["pbi_capacities"].append(dict(raw["pbi_capacities"][0], id=uid(90), name="prod", sku="F64"))
        raw["workspaces"][1]["capacity_id"] = uid(90)
        answer, page, data, table = run(raw)
        self.assertEqual((costs(data), data["chargeback_not_assignable"], data["headline"]["total_cost"]), ({"Sales example": 34.6}, {}, 34.6))
        self.assertIn("The cost of 1 workspace on prod (F64) is not known: its bill was not read.", answer["reading"])
        self.assertIn("The cost of 1 workspace on prod (F64) is not known: its bill was not read.</b> The work done there takes no part of the cost below.", page)
        self.assertNotIn("without allocated cost in the period", page)  # that would be a zero
        self.assertRegex(table, rf"(?m)^Operations example,{far},prod,F64,1,1,0,1\.00(,)+EUR$")
        self.assertEqual({g["group"]: (g["member_cost"], g["cost_of_accessible_resources"]) for g in data["access_by_group"]}, {"Unit 0": (2.84, 34.6), "Unit 1": (None, None)})
        people = data["people_with_access"]["consumers"]  # one of them works in both workspaces
        self.assertEqual({p["operations"]: p["cost"] for p in people}, {2: 31.76, 3: 2.84})
        self.assertEqual({(r["workspace"], r["cost"]) for p in people for r in p["top_resources"]}, {("Sales example", 31.76), ("Sales example", 2.84), ("Operations example", None)})
        self.assertEqual([(n["notebook"], n["cost"]) for n in data["spark_notebooks"]], [("Prepare 0", 1), ("Prepare 1", None)])
        self.assertEqual([a["value"] for a in data["actions"] if "failed Spark" in a["title"]], [1])
        raw["workspaces"][0]["capacity_id"] = uid(90)  # and now nobody works on the capacity of this bill
        _, page, data, _ = run(raw)
        self.assertEqual((data["chargeback_by_workspace"], round(sum(data["chargeback_not_assignable"].values()), 2)), ([], 34.6))
        self.assertIn("None of the recorded use ran on a capacity of this bill.", page)

    def test_without_a_capacity_it_says_what_to_do(self):
        answer, page, _, _ = run(dict(small_read(), cost_rows=[], arm_capacities=[]))
        for text in (page, answer["coverage"]["how_to_fix"]):
            self.assertIn("Give the agent identity Reader and Cost Management Reader on the subscription of demo (F2): run grant-fabric-finops-access.ps1 with that subscription.", text)
        self.assertEqual(answer["verdict"], "Access needed")
        self.assertNotIn("how_to_fix", run(small_read())[0]["coverage"])

    def test_without_a_cost_the_main_capacity_is_the_one_that_was_on(self):
        """Somebody started and paused one today, after the period. The other one was on yesterday, and Azure has not published its cost yet."""
        raw, second = dict(small_read(), cost_rows=[], generated_utc="2026-12-16T12:00:00Z"), RID.lower().replace("demo", "second")
        raw["arm_capacities"].append(dict(raw["arm_capacities"][0], id=second, name="second", state="Paused"))
        raw["pbi_capacities"].append(dict(raw["pbi_capacities"][0], id=uid(90), name="second", state="Paused"))
        raw["activity_log"] = [power(day(30), hour, op) for hour, op in ((8, "resume"), (9, "suspend"), (10, "resume"))] + [dict(power(day(29), hour, op), rid=second) for hour, op in ((8, "resume"), (18, "suspend"))]
        answer, _, data, _ = run(raw)
        self.assertEqual((data["focus_capacity"]["name"], answer["headline"]["hours_on"], answer["headline"]["cost"], answer["verdict"]), ("second", 10, None, "Partial view"))

    def test_mixed_currencies_stop_the_report(self):
        raw = small_read()
        raw["cost_rows"][1]["currency"] = "USD"
        with folder():
            answer = replay(raw)
        self.assertEqual((answer["status"], answer["error"]["code"]), ("error", "mixed_currencies"))

    def test_an_optional_source_without_permission_is_not_a_gap(self):
        answer, page, data, _ = run(small_read())
        self.assertEqual((data["status"], data["optional_sources_not_read"], answer["coverage"]["optional_not_read"]), ("ok", ["onelake", "group_members"], "OneLake sizes and group members"))
        self.assertIn("Who belongs to each group is not read.", page)
        self.assertIn("Optional, not granted", page)
        for name, status in (("onelake", "partial"), ("group_members", "error"), ("onelake", None)):
            raw = small_read()
            raw["sources"][name] = {"status": status} if status else None
            self.assertEqual(run(raw)[2]["status"], "partial", (name, status))

    def test_workspaces_that_the_identity_cannot_open_are_a_known_gap(self):
        raw = thirty_days()
        raw["cost_rows"].append(bill(day(29), "Spark Memory Optimized", 10))
        raw["events"].append(dict(raw["events"][-1], wsid=WORKSPACES[1]))
        raw["livy"] = [{"ws": WORKSPACES[0], "item": "Prepare", "op": "Notebook Scheduled Run", "user_id": PERSON, "state": "Succeeded", "start": "2026-12-15T10:00:00Z", "end": "2026-12-15T11:00:00Z",
                        "running_s": 3600, "cap": CAPACITY}]
        for scope, expected in ((WORKSPACES[:1], True), (WORKSPACES[:2], False)):
            answer, page, data, _ = run(dict(raw, scope=scope))
            gap = "Spark was not read in 1 other workspace of this capacity"
            self.assertEqual([gap in text for text in (page, answer["saving_basis"], answer["reading"])], [expected] * 3)
            self.assertEqual({r["workspace"]: r["spark_hours"] for r in data["chargeback_by_workspace"]}, {"Sales example": 1, "Operations example": None if expected else 0})


class WhereTheWorkRanTests(unittest.TestCase):
    """The activity log says the capacity of most operations. The bill of each capacity is shared only among the work that ran on it."""
    DEV, TRIAL, USERS, SHARED, OLD, FAR = (uid(n) for n in range(90, 96))
    NAMES = {CAPACITY: "demo", DEV: "dev", TRIAL: "Trial-demo", USERS: "Premium Per User - Reserved", SHARED: "Shared On Premium - Reserved", OLD: "oldcap", FAR: "elsewhere"}

    def event(self, ws, where, who=MAIL, at="2026-12-14T10:00:00Z", activity="ViewReport"):
        return {"t": at, "u": who, "a": activity, "itt": "Report", "it": "Report", "wsid": ws, "cap": where, "capn": self.NAMES.get(where, "")}

    def tenant(self):
        """The small one, with two more bills: dev (2 EUR of Power BI and 3 without use) and one that was deleted (1.50 EUR, and 1 of Spark)."""
        raw, other = small_read(), lambda name: RID.lower().replace("demo", name)
        raw["pbi_capacities"] += [dict(raw["pbi_capacities"][0], id=cid, name=self.NAMES[cid], sku=sku) for cid, sku in ((self.DEV, "F2"), (self.TRIAL, "FT1"), (self.USERS, "PP3"))]
        raw["arm_capacities"].append(dict(raw["arm_capacities"][0], id=other("dev"), name="dev"))
        raw["cost_rows"] += [dict(bill(day(25), meter, quantity), rid=other(name)) for name, meter, quantity in (("dev", "Power BI", 20), ("dev", "Compute Pool", 30), ("oldcap", "Power BI", 15), ("oldcap", "Spark Memory Optimized", 10))]
        raw["workspaces"][1]["capacity_id"] = self.TRIAL  # it moved
        raw["workspaces"].append({"id": uid(88), "name": "Pro example", "type": "Workspace", "capacity_id": ""})
        raw["scope"].append(uid(88))
        sales, operations = WORKSPACES[:2]
        raw["events"] = [self.event(ws, where, who) for ws, where, who, times in (
            (sales, CAPACITY, MAIL, 4), (sales, self.DEV, MAIL, 2), (sales, self.OLD, MAIL, 2), (sales, self.FAR, MAIL, 1), (operations, CAPACITY, "operator@example.invalid", 1), (operations, self.TRIAL, "operator@example.invalid", 5),
            (uid(88), self.SHARED, "pro@example.invalid", 4), (uid(88), self.USERS, "pro@example.invalid", 1), (uid(89), CAPACITY, MAIL, 1)) for _ in range(times)]
        raw["livy"] = [{"ws": ws, "item": "Prepare", "op": "Notebook", "user_id": who, "state": "Succeeded", "start": "2026-12-14T10:00:00Z", "end": "2026-12-14T10:10:00Z", "running_s": 600, "cap": where}
                       for ws, who, where in ((sales, PERSON, self.OLD), (operations, uid(42), self.TRIAL))]
        raw["access"] = [{"ws": w["id"], "item_id": None, "ptype": "Group", "name": f"Team {n}", "gid": uid(31 + n), "right": "Viewer"} for n, w in enumerate(raw["workspaces"])]
        raw["group_members"] = {uid(31 + n): [{"id": uid(41 + n), "upn": who, "name": "", "created": None}] for n, who in enumerate((MAIL, "operator@example.invalid", "pro@example.invalid"))}
        raw["sources"]["group_members"] = {"status": "ok"}
        return raw

    def split(self, data):
        return {r["workspace"]: (r["direct"], r["idle_share"], r["total"]) for r in data["chargeback_by_workspace"]}, data["chargeback_not_assignable"]

    def test_the_bill_of_each_capacity_goes_to_the_work_that_ran_on_it(self):
        """demo has 33.60 EUR for 6 operations: 4 of Sales, 1 of Operations and 1 of a workspace that was deleted. dev has 5 EUR for 2 operations of Sales."""
        raw = self.tenant()
        answer, page, data, table = run(raw)
        expected = {"Sales example": (9.47, 17.93, 27.4), "Operations example": (1.87, 3.73, 5.6)}, {"oldcap, a capacity that Fabric no longer lists": 2.5, "Workspaces deleted or not in the inventory": 5.6}
        self.assertEqual((self.split(data), data["headline"]["total_cost"]), (expected, 41.1))
        self.assertEqual(data["not_in_the_chargeback"], {"operations_not_on_a_paid_capacity": 10, "spark_sessions_not_on_a_paid_capacity": 1, "operations_on_a_capacity_that_is_not_in_the_bill": 1, "operations_on_a_capacity_no_longer_listed": 3, "workspaces_not_on_a_paid_capacity": ["Pro example"]})
        for text in ("10 operations and 1 Spark session did not run on a paid capacity, so no part of the cost goes to that work.", "1 operation ran on elsewhere, which is not in this bill.", "3 operations ran on a capacity that Fabric no longer lists (oldcap), so its cost is not allocated."):
            self.assertIn(text, page)
            self.assertIn(text, answer["reading"])
        for text in ("<b>1 workspace not on a paid capacity:</b> Pro example.", "The bill of each capacity is shared only among the work that ran on it.", "The capacity under each name is the one of today"):
            self.assertIn(text, page)
        self.assertRegex(table, r"(?m)^Operations example,.*,Trial-demo,FT1,.*,5\.6000,")
        # what each group used is what its workspace takes, and there is a reason where nothing is paid
        self.assertEqual([(g["group"], g["member_cost"], g["cost_of_accessible_resources"], g.get("member_cost_note")) for g in data["access_by_group"]], [("Team 0", 27.4, 27.4, None), ("Team 1", 5.6, 5.6, None), ("Team 2", None, None, "not on a paid capacity")])
        with folder():
            rows = replay(json.loads(json.dumps(raw)), operation="summary", view="groups")["rows"]
        self.assertEqual([(r["cost_of_its_use"], r["cost_of_what_it_can_open"]) for r in rows], [(27.4, 27.4), (5.6, 5.6), ("not on a paid capacity", "not on a paid capacity")])
        # a workspace that moves later keeps its cost, and a capacity that was deleted and created again is the same one
        raw["workspaces"][0]["capacity_id"] = self.TRIAL
        raw["pbi_capacities"][0]["id"] = uid(99)
        self.assertEqual(self.split(run(raw)[2]), expected)
        # an operation without its capacity counts where the workspace is now
        raw["workspaces"][1]["capacity_id"] = uid(99)
        raw["events"].append({"t": "2026-12-14T11:00:00Z", "u": "operator@example.invalid", "a": "ReadArtifact", "itt": "Report", "it": "Report", "wsid": WORKSPACES[1]})
        self.assertEqual(self.split(run(raw)[2])[0]["Operations example"], (3.2, 6.4, 9.6))

    def test_only_work_on_the_capacity_can_stop_its_pause(self):
        raw, base = thirty_days(), run(thirty_days())[2]["headline"]["monthly_saving_identified"]
        late = [self.event(WORKSPACES[1], self.TRIAL, at=(day(n) + timedelta(hours=19.5)).isoformat()) for n in range(3, 30)]
        raw["pbi_capacities"].append(dict(raw["pbi_capacities"][0], id=self.TRIAL, name="Trial-demo", sku="FT1"))
        for name, where, capn, today, saving in (("on a trial, and now it is on the capacity", self.TRIAL, "Trial-demo", CAPACITY, base), ("on the capacity, and now it is on a trial", CAPACITY, "demo", self.TRIAL, 0),
                                                 ("on the capacity, before someone created it again", uid(98), "demo", self.TRIAL, 0), ("nobody knows where", uid(97), "", self.TRIAL, 0)):
            with self.subTest(name):
                raw["workspaces"][1]["capacity_id"] = today
                data = run(dict(raw, events=raw["events"] + [dict(e, cap=where, capn=capn) for e in late]))[2]
                self.assertEqual(data["headline"]["monthly_saving_identified"], saving)


class SettledDayTests(unittest.TestCase):
    """Azure can add, correct or repeat the cost of the last days: they are in the total, with a warning, and in no conclusion."""

    def distorted(self, factor):
        raw = thirty_days(before=28)
        for row in raw["cost_rows"]:
            if row["date"] == key(29):
                row["qty"], row["cost"] = row["qty"] * factor, row["cost"] * factor
        return run(raw)

    def test_a_repeated_or_missing_day_changes_the_total_and_nothing_else(self):
        base = run(thirty_days(before=28))
        self.assertEqual((base[0]["cost_note"], base[2]["days_to_watch"], base[2]["settled_through"]), ("The last 2 days can still change", [], "2026-12-13"))
        for factor, text in ((2, "Tue 15 Dec shows 200% of what its hours on explain, so the total can go down"), (0.25, "Tue 15 Dec shows 25% of what its hours on explain, so the total can go up")):
            with self.subTest(factor=factor):
                answer, page, data, _ = self.distorted(factor)
                self.assertAlmostEqual(data["headline"]["total_cost"], 72 + 2.4 * (factor - 1), places=2)
                self.assertEqual(answer["cost_note"], text)
                self.assertIn("The cost of the period can still change.", page)
                self.assertIn(text, page.split('class="secnav"')[0])  # next to the figure
                for name in ("change", "size_scenarios", "reservation", "capacity_changes"):
                    self.assertEqual(data[name], base[2][name], name)
                for name in ("utilization_pct_while_on", "hourly_cost_when_on", "monthly_saving_identified"):
                    self.assertEqual(data["headline"][name], base[2]["headline"][name], name)
                self.assertEqual([x["settled"] for x in data["cost_daily"]], [True] * 28 + [False] * 2)

    def test_the_last_days_change_neither_the_pause_nor_the_reservation(self):
        base, late = thirty_days(before=28), thirty_days(before=28)
        prices = {"region": "swedencentral", "meter": "Fabric Capacity CU", "type": "Reservation", "term": "1 Year", "price": 500, "currency": "EUR"}
        late["activity_log"] = [e for e in late["activity_log"] if e["t"] < day(28).isoformat() or e["op"].endswith("resume/action")]  # never paused again
        late["events"] = [e for e in late["events"] if e["t"] < day(28).isoformat()]  # their activity has not arrived yet
        for raw in (base, late):
            raw["prices"].append(prices)
        base, late = run(base)[2], run(late)[2]
        self.assertEqual((base["headline"]["on_hours"], late["headline"]["on_hours"]), (360, 336 + 40))  # the total does have them
        self.assertEqual((base["headline"]["monthly_saving_identified"], base["reservation"]["time_on_pct_settled_days"]), (21.43, 50))
        for name in ("pause_whatif", "pause_analysis", "reservation"):
            self.assertEqual(late[name], base[name], name)
        self.assertEqual(late["headline"]["monthly_saving_identified"], base["headline"]["monthly_saving_identified"])

    def test_a_day_without_cost_yet_is_pending_and_not_free(self):
        raw = thirty_days()
        raw["cost_rows"] = [r for r in raw["cost_rows"] if r["date"] != key(29)]
        raw["cost_rows"] += [bill(day(28), "Compute Pool", 0.001)]
        answer, page, _, _ = run(raw)
        self.assertIn("not published yet", page)
        self.assertIn("Tue 15 Dec shows 0% of what its hours on explain, so the total can go up", answer["cost_note"])

    def test_low_use_days_are_settled_and_have_activity_data(self):
        raw = thirty_days()
        for row in raw["cost_rows"]:
            if row["date"] in (key(0), key(24), key(29)):  # without activity data, good, and not settled
                row["qty"], row["cost"] = (24, 2.4) if row["meter"].startswith("Compute") else (0, 0)
        self.assertEqual(run(raw)[2]["low_use_days"], [key(24)])


class ChangeTests(unittest.TestCase):
    """The settled days against the same weekdays just before, and what was different in the capacity."""

    def test_nothing_different_is_said_so(self):
        answer, page, data, _ = run(thirty_days(before=28))
        change = data["change"]
        self.assertEqual((change["days_compared"], change["from"], change["to"], change["before_from"], change["before_to"]), (28, "2026-11-16", "2026-12-13", "2026-10-19", "2026-11-15"))
        self.assertEqual((change["cost"], change["cost_before"], change["delta"], change["reasons"], data["capacity_changes"]), (67.2, 67.2, 0, [], []))
        self.assertIn("The cost is about the same as in the 28 days before (+0.0%).", answer["summary"])
        self.assertIn("Nothing stands out", page)
        self.assertIn("Nothing different: the starts and pauses follow the usual routine.", page)

    def test_a_change_of_size_says_from_what_to_what_when_and_who(self):
        raw = thirty_days(before=28)
        for row in raw["cost_rows"]:
            if row["date"] < key(-10):
                row["qty"], row["cost"] = row["qty"] / 2, row["cost"] / 2
        raw["arm_capacities"][0]["sku"] = raw["pbi_capacities"][0]["sku"] = "F4"
        for row in raw["cost_rows"]:
            row["qty"], row["cost"] = row["qty"] * 2, row["cost"] * 2
        raw["activity_log"] += [power(day(-10), 7, "write", MAIL), power(day(5), 12, "write", MAIL)]  # the second one only changes a tag
        answer, page, data, _ = run(raw)
        self.assertEqual([(m["when_utc"], m["what"], m["who"]) for m in data["capacity_changes"]], [("2026-11-06 07:00", "Size changed from F2 to F4", "changed by Person 001")])
        self.assertEqual([(r["reason"], r["detail"], r["effect"]) for r in data["change"]["reasons"]], [("Size of the capacity", "F2 to F4 on 06 Nov, by Person 001", 43.2)])
        self.assertIn("mostly because of the size: F2 to F4 on 06 Nov, by Person 001.", answer["summary"])
        self.assertNotIn(MAIL, page)
        # with the size of each day, the bill matches the hours on before and after the change
        self.assertTrue(all(abs(x["cu_h_billed"] / (x["on_hours"] * 4) - 1) < 0.01 for x in data["cost_daily"]))

    def test_a_change_of_size_inside_the_period_uses_the_size_of_each_day(self):
        raw = thirty_days(before=28)
        for row in raw["cost_rows"]:
            if row["date"] >= key(10):
                row["qty"], row["cost"] = row["qty"] * 2, row["cost"] * 2
        raw["arm_capacities"][0]["sku"] = "F4"
        raw["activity_log"].append(power(day(10), 7.5, "write"))
        data = run(raw)[2]
        self.assertEqual([m["what"] for m in data["capacity_changes"]], ["Size changed from F2 to F4"])
        self.assertEqual((data["days_to_watch"], data["change"]["reasons"][0]["effect"]), ([], 43.2))

    def resized(self, *writes, **call):
        """The capacity goes from F2 to F4 on day 10 at 14:00. writes: hour and person of each change that the Activity Log has on that day."""
        raw = thirty_days(before=28)
        for row in raw["cost_rows"]:
            factor = 1 if row["date"] < key(10) else 1.5 if row["date"] == key(10) else 2
            row["qty"], row["cost"] = row["qty"] * factor, row["cost"] * factor
        raw["arm_capacities"][0]["sku"] = "F4"
        raw["activity_log"] += [power(day(10), hour, "write", who) for hour, who in writes]
        return [(m["when_utc"], m["who"]) for m in run(raw, identities="visible")[2]["capacity_changes"]]

    def test_the_author_of_a_change_of_size_is_the_one_that_the_bill_confirms(self):
        other = "other@example.invalid"
        self.assertEqual(self.resized((9, other), (14, MAIL)), [("2026-11-26 14:00", "changed by " + MAIL)])  # the first one only changed a tag
        self.assertEqual(self.resized((14, MAIL), (18, other)), [("2026-11-26 14:00", "changed by " + MAIL)])
        self.assertEqual(self.resized((13.9, other), (14, MAIL)), [("2026-11-26", None)])  # it could be any of the two
        self.assertEqual(self.resized((9, other)), [("2026-11-26", None)])  # the bill says that it was not then
        self.assertEqual(self.resized(), [("2026-11-26", None)])

    def test_several_changes_of_the_same_person_leave_the_moment_open(self):
        raw = thirty_days(before=28)  # off from day 10 to day 12: a change of tags and one of size, and the bill cannot tell them apart
        off = lambda date: key(10) <= date <= key(12)
        raw["activity_log"] = [e for e in raw["activity_log"] if not off(e["t"][:10].replace("-", ""))] + [power(day(11), 10, "write", MAIL), power(day(12), 14, "write", MAIL)]
        raw["cost_rows"] = [dict(r, qty=r["qty"] * f, cost=r["cost"] * f) for r in raw["cost_rows"] if not off(r["date"]) for f in [2 if r["date"] > key(12) else 1]]
        raw["arm_capacities"][0]["sku"] = "F4"
        answer, _, data, _ = run(raw, identities="visible")
        self.assertEqual([(m["who"], m["what"]) for m in data["capacity_changes"] if m["kind"] == "size"], [("changed by " + MAIL, "Size changed from F2 to F4, some time after 25 Nov")])
        self.assertIn(f"F2 to F4 after 25 Nov, by {MAIL}", answer["summary"])

    def test_a_change_of_size_in_the_last_days_has_no_author_until_the_bill_settles(self):
        for writes in ((), ((14, MAIL),), ((9, "other@example.invalid"), (14, MAIL))):  # it can also be of today, which is not read
            raw = thirty_days(before=28)
            raw["arm_capacities"][0]["sku"] = "F4"
            raw["activity_log"] += [power(day(28), hour, "write", who) for hour, who in writes]
            data = run(raw, identities="visible")[2]
            self.assertEqual([(m["when_utc"], m["who"], m["what"]) for m in data["capacity_changes"]], [("2026-12-14", None, "Size changed from F2 to F4, some time after 13 Dec")])

    def test_the_overage_is_not_a_bigger_capacity(self):
        base, raw = thirty_days(before=28), thirty_days(before=28)
        raw["cost_rows"] += [dict(bill(day(n), "x", 24, 0.3), meter="Capacity Overage CU") for n in range(10, 14)]
        base, (answer, page, data, _) = run(base)[2], run(raw)
        self.assertEqual((data["capacity_changes"], data["headline"]["utilization_pct_while_on"], data["days_to_watch"]), ([], base["headline"]["utilization_pct_while_on"], []))
        self.assertEqual([(r["reason"], r["effect"]) for r in data["change"]["reasons"]], [("Capacity overage", 28.8)])

    def test_the_reasons_always_add_up_to_the_change(self):
        for extra in (0.03, 0.6, 9):
            raw = thirty_days(before=28)
            raw["cost_rows"].append(dict(bill(day(5), "x", 1, extra), meter="OneLake Storage Data Stored"))
            change = run(raw)[2]["change"]
            self.assertEqual((round(sum(r["effect"] for r in change["reasons"]), 2), change["delta"]), (extra, extra))
        raw = thirty_days(before=28)  # two effects that round up, and their sum down
        next(r for r in raw["cost_rows"] if r["date"] == key(5) and r["meter"].startswith("Power"))["cost"] += 1.006
        raw["cost_rows"].append(dict(bill(day(5), "x", 1, 1.006), meter="OneLake Storage Data Stored"))
        change = run(raw)[2]["change"]
        self.assertEqual(([r["effect"] for r in change["reasons"]], change["delta"]), ([1.01, 1.01, -0.01], 2.01))

    def test_without_evidence_in_the_bill_a_write_is_not_a_change_of_size(self):
        raw = thirty_days(before=28)
        raw["activity_log"].append(power(day(10), 9, "write"))
        self.assertEqual(run(raw)[2]["capacity_changes"], [])

    def test_hours_price_and_storage_are_told_apart_and_add_up(self):
        raw = thirty_days(before=28)
        raw["activity_log"] = [e for e in raw["activity_log"] if not (e["op"].endswith("suspend/action"))]
        for n in range(-28, 30):
            hours = 12 if n < 0 else 15
            raw["activity_log"].append(power(day(n), 8 + hours, "suspend"))
        raw["cost_rows"] = [bill(day(n), "Compute Pool", 2 * (12 if n < 0 else 15), 0.1 if n < 0 else 0.12) for n in range(-28, 30)]
        raw["cost_rows"] += [dict(bill(day(n), "x", 10, 0.1 if n < 0 else 0.2), meter="OneLake Storage Data Stored") for n in range(-28, 30)]
        change = run(raw)[2]["change"]
        effects = {r["reason"]: r["effect"] for r in change["reasons"]}
        # 84 more hours x 2 CU x 0.10; 840 CU-hours x 0.02 more; 28 days x 1.00 more of storage
        self.assertEqual(effects, {"Hours on": 16.8, "Price per CU-hour": 16.8, "OneLake storage": 28.0})
        self.assertAlmostEqual(sum(effects.values()), change["delta"], places=2)

    def test_a_night_without_pause_and_a_start_by_somebody_else_are_listed_with_their_cost(self):
        raw = thirty_days(before=28)
        drop = {(day(20) + timedelta(hours=20)).isoformat(), (day(21) + timedelta(hours=8)).isoformat(), (day(24) + timedelta(hours=8)).isoformat()}
        raw["activity_log"] = [e for e in raw["activity_log"] if e["t"] not in drop] + [power(day(24), 14, "resume", MAIL)]
        answer, page, data, _ = run(raw)
        moves = {m["kind"]: m for m in data["capacity_changes"]}
        self.assertEqual(set(moves), {"no pause", "start"})
        night = moves["no pause"]
        self.assertEqual((night["when_utc"], night["until_utc"], night["hours_on"], night["extra_cost"]), ("2026-12-06 08:00", "2026-12-07 20:00", 36.0, 4.8))
        self.assertRegex(night["who"], r"^paused by App \d{3}$")
        other = moves["start"]
        self.assertEqual((other["when_utc"], other["hours_on"], other["extra_cost"]), ("2026-12-10 14:00", 6.0, 1.2))
        self.assertRegex(other["who"], r"^started by Person \d{3}$")
        self.assertIn("Only what was different is listed.", page)
        with folder():
            short = replay(raw, operation="summary", view="changes")
        self.assertEqual((short["rows_total"], [r["what"] for r in short["rows"]]), (2, ["Not paused for 36.0 h: it is usually on for 12.0 h", "Started outside the routine: App 001 usually does it"]))

    def test_an_old_saved_read_or_a_denied_log_says_what_is_missing(self):
        _, page, data, _ = run(thirty_days())  # it has no days before the period
        self.assertIsNone(data["change"])
        self.assertIn("It needs the billed cost of the period and of the weeks before.", page)
        raw = thirty_days(before=28)
        raw["activity_log"], raw["sources"]["activity_log"] = [], {"status": "denied", "http": 403}
        _, page, data, _ = run(raw)
        self.assertEqual((data["capacity_changes"], data["change"]["on_hours"], data["change"]["delta"]), (None, None, 0))
        self.assertIn("Who started, paused or resized the capacity is not known.", page)

    def test_a_new_capacity_is_not_compared_with_nothing(self):
        raw = thirty_days(before=28)
        raw["cost_rows"] = [r for r in raw["cost_rows"] if r["date"] >= key(4)]
        raw["activity_log"] = [e for e in raw["activity_log"] if e["t"] >= day(4).isoformat()]
        raw["arm_capacities"][0]["created"] = (day(4) + timedelta(hours=8)).isoformat()
        answer, _, data, _ = run(raw)
        self.assertIn("There was no cost in the weeks before to compare with.", answer["summary"])
        self.assertEqual([m["what"] for m in data["capacity_changes"]], ["The capacity was created"])
        # Created in the days before: it has more hours now because it did not exist, not because somebody left it on.
        for created, log, text in ((-10, True, "the hours on: 120 h to 336 h (the capacity was created on 06 Nov)."), (-28, True, "about the same as"),
                                   (-10, False, "the time and size of the capacity: 240 to 672 CU-hours (the capacity was created on 06 Nov).")):
            with self.subTest(created=created, log=log):
                raw = thirty_days(before=28)
                raw["cost_rows"] = [r for r in raw["cost_rows"] if r["date"] >= key(created)]
                raw["activity_log"] = [e for e in raw["activity_log"] if e["t"] >= day(created).isoformat()] if log else []
                raw["sources"]["activity_log"] = raw["sources"]["activity_log"] if log else {"status": "denied", "http": 403}
                raw["arm_capacities"][0]["created"] = (day(created) + timedelta(hours=8)).isoformat()
                answer, page, data, _ = run(raw)
                self.assertIn(text, answer["summary"])
                self.assertEqual("the capacity was created on" in page, created == -10)
                self.assertEqual([r["detail"].endswith("(the capacity was created on 06 Nov)") for r in data["change"]["reasons"]], [True] if created == -10 else [])


class OwnerTests(unittest.TestCase):
    def owner(self, capacity=None, group=None, subscription=None, creator=NAME, subscription_name="Synthetic subscription", access=(), **call):
        raw = thirty_days()
        raw["access"] += access
        raw["arm_capacities"][0]["sub_name"] = subscription_name
        raw["arm_capacities"][0]["tags"] = capacity or {}
        raw["group_tags"][0]["tags"], raw["subscriptions"][0]["tags"] = group or {}, subscription or {}
        raw["items"][0].update(creator_id=PERSON, creator_name=creator, creator_upn=MAIL)
        answer, page, data, _ = run(raw, **call)
        action = next(a for a in data["actions"] if a["title"] == "Pause the capacity sooner after work ends")
        return action["owner"], action["owner_source"], page, answer

    def test_the_closest_tag_that_names_an_owner_wins(self):
        self.assertEqual(self.owner({"Owner": "data-platform"}, {"owner": "other"})[:2], ("data-platform", "tag Owner of demo"))
        self.assertEqual(self.owner({"environment": "prod"}, {"Responsable": "data-platform"})[:2], ("data-platform", "tag Responsable of resource group rg-synthetic"))
        self.assertEqual(self.owner({"owner": "TBD"}, {}, {"BusinessOwner": "analytics"})[:2], ("analytics", "tag BusinessOwner of subscription Synthetic subscription"))
        self.assertEqual(self.owner({"costCenter": "CC-1200"}, {"team": "data-platform"})[:2], ("data-platform", "tag team of resource group rg-synthetic"))
        name, source, page, answer = self.owner({"environment": "prod"})
        self.assertEqual((name, source, answer["top_actions"][0]["owner"]), (None, "No owner in the tags", "No owner in the tags"))
        self.assertIn("No owner in the tags", page)

    def test_a_person_in_a_tag_is_masked(self):
        for value in (MAIL, NAME, uid(77)):
            with self.subTest(value=value):
                name, source, page, answer = self.owner({"owner": value})
                self.assertRegex(name, r"^Person \d{3}$")
                self.assertEqual(source, "tag owner of demo")
                self.assertNotIn(value, page + json.dumps(answer))
        self.assertEqual(self.owner({"owner": MAIL}, identities="visible")[0], MAIL)

    def test_an_owner_tag_is_shown_only_if_it_says_that_it_is_a_team(self):
        for value in ("Data platform", "Equipo de anal\u00edtica", "BI & Data", "data-team_2", "TI"):
            self.assertEqual(self.owner({"owner": value})[0], value)
        for value in ("Alice Example", "Example, Alice", "alice.example", "Alice", "P0012345", "Alice Example (data team)", "Phoenix"):
            with self.subTest(value=value):
                name, source, page, answer = self.owner({"owner": value})
                self.assertRegex(name, r"^Owner \d{3}$")
                self.assertEqual(source, "tag owner of demo")  # where to read it
                self.assertNotIn(value.lower(), (page + json.dumps(answer)).lower())
                self.assertEqual(self.owner({"owner": value}, identities="visible")[0], value)
        login = self.owner({"owner": MAIL.partition("@")[0]})[0]  # the login of somebody with activity keeps the alias of that person
        self.assertEqual(login, self.owner({"owner": MAIL})[0])
        self.assertRegex(self.owner({"owner": "data@platform.test"})[0], r"^Person \d{3}$")  # an address made of usual words

    def test_a_person_is_found_in_any_form(self):
        long = "Mar\u00eda del Carmen de la Cruz Garc\u00eda Example"
        for person, value in ((long, "Data - " + long), ("Florian Gro\u00df", "data / FLORIAN GROSS"), ("Florian Gro\u00df", "data / Florian Gro\u00df"), ("N\u00faria Example", "Nuria Example (BI)"), ("Aroha", "data / Aroha"), ("Dev", "Dev")):
            for tag in ("owner", "team") if value != "Dev" else ("owner",):
                with self.subTest(person=person, value=value, tag=tag):
                    name, _, page, answer = self.owner({tag: value}, creator=person)
                    self.assertRegex(name, r"^Person \d{3}$")
                    self.assertNotIn(value, page + json.dumps(answer, ensure_ascii=False))

    def test_the_origin_of_an_owner_does_not_give_the_name_away(self):
        self.assertRegex(" ".join(self.owner({"Owner_Alice Example": "Alice Example"})[:2]), r"^Owner \d{3} tag Owner_\u2026 of demo$")
        self.assertRegex(self.owner({}, {}, {"owner": "Alice Example"}, subscription_name="Azure of Alice Example")[1], r"^tag owner of subscription Owner \d{3}$")
        self.assertRegex(self.owner({}, {}, {"owner": "data"}, subscription_name=f"Azure of {MAIL}")[1], r"^tag owner of subscription Person \d{3}$")
        for tag, shown in (("BusinessOwner-email", "BusinessOwner-email"), ("WorkloadOwner", "WorkloadOwner"), ("Propiet\u00e0ria", "Propiet\u00e0ria"), ("Owner_2", "Owner_2"),
                           ("AliceExampleOwner", "\u2026Owner"), ("Owner 12345678Z", "Owner \u2026")):
            self.assertEqual(self.owner({tag: "data"})[1], f"tag {shown} of demo")
        self.assertEqual(self.owner({"Owner_Alice Example": "Alice Example"}, identities="visible")[1], "tag Owner_Alice Example of demo")

    def test_an_application_with_the_name_of_a_team_does_not_hide_the_team(self):
        app = {"ws": WORKSPACES[0], "item_id": None, "ptype": "App", "name": "data-platform", "email": "", "gid": uid(50), "right": "Contributor"}
        self.assertEqual(self.owner({"owner": "data-platform"}, access=[app])[0], "data-platform")
        self.assertRegex(self.owner({"owner": "data-platform"}, access=[app, dict(app, ptype="User", email="team@example.invalid")])[0], r"^Person \d{3}$")  # somebody has that name too

    def test_other_tags_are_shown_without_the_people_in_them(self):
        self.assertEqual(self.owner({"team": "Phoenix"})[:2], ("Phoenix", "tag team of demo"))
        self.assertEqual(self.owner({"costCenter": "CC-1200"})[0], "CC-1200")
        for text in (f"{NAME} and {MAIL}", f"data / {NAME}", f"data-{NAME.lower().replace(' ', '.')}"):
            self.assertRegex(self.owner({"team": text})[0], r"^Person \d{3}$")
        for tag in ("team " + MAIL, "Owner_dev@platform.test", "Owner_" + NAME, "team " + uid(77)):  # also an address made of usual words
            self.assertEqual(self.owner({tag: "Data platform"})[1], "tag \u2026 of demo")
        self.assertEqual(self.owner({"team 2 600123456": "Data platform"})[1], "tag team 2 \u2026 of demo")  # a phone or an employee number
        name, source, page, answer = self.owner({"team " + MAIL: "Phoenix"})
        self.assertNotIn(MAIL, page + json.dumps(answer))

    def test_inside_a_workspace_the_owner_is_its_admin_group(self):
        raw = small_read()
        raw["refreshables"] = [{"name": "Model", "ws": "Sales example", "wsid": WORKSPACES[0], "last_start": "2026-12-15T06:00:00Z", "last_status": "Failed"}]
        raw["access"] += [{"ws": WORKSPACES[0], "item_id": None, "ptype": "Group", "name": GROUP_NAME, "gid": uid(31), "right": "Admin"},
                          {"ws": WORKSPACES[0], "item_id": None, "ptype": "Group", "name": "sg-sre-agent-fabric", "gid": uid(32), "right": "Admin"}]
        action = next(a for a in run(raw)[2]["actions"] if "failed refresh" in a["title"])
        self.assertEqual((action["owner"], action["owner_source"]), (GROUP_NAME, "admin group of Sales example"))
        raw["access"] = raw["access"][:2]
        action = next(a for a in run(raw)[2]["actions"] if "failed refresh" in a["title"])
        self.assertEqual((action["owner"], action["owner_source"]), (None, None))  # nobody is guessed


class PriceTests(unittest.TestCase):
    def test_the_price_is_the_one_that_is_paid(self):
        raw = thirty_days()
        for row in raw["cost_rows"]:
            row["cost"] = row["cost"] * 0.8
        data = run(raw)[2]
        self.assertEqual((data["focus_capacity"]["price_per_cu_hour"], data["focus_capacity"]["public_price_per_cu_hour"], data["headline"]["hourly_cost_when_on"]), (0.08, 0.1, 0.16))
        self.assertEqual((data["headline"]["monthly_saving_identified"], data["focus_capacity"]["reservation_suspected"]), (17.14, False))

    def test_a_reserved_capacity_promises_no_saving_from_a_pause(self):
        raw = thirty_days()
        raw["prices"].append({"region": "swedencentral", "meter": "Fabric Capacity CU", "type": "Reservation", "term": "1 Year", "price": 500, "currency": "EUR"})
        for row in raw["cost_rows"]:
            row["cost"] = 0.0
        raw["cost_rows"].append(dict(bill(day(3), "x", 10), meter="OneLake Storage Data Stored"))
        answer, page, data, _ = run(raw)
        self.assertEqual((data["focus_capacity"]["reservation_suspected"], data["headline"]["monthly_saving_identified"], data["reservation"]["evaluable"]), (True, None, False))
        self.assertIn("A reservation probably covers this capacity.", page)
        self.assertEqual(answer["saving_basis"], "A reservation covers the capacity, so a pause does not reduce its cost.")
        self.assertFalse(any("reservation" in a["title"].lower() or "Pause" in a["title"] for a in data["actions"]))

    def test_the_total_and_its_parts_round_the_same_way(self):
        raw = small_read()
        # The first amount whose half cent rounds in one direction as an amount and in the other as cents.
        half = next(x for x in (n / 100 + 0.005 for n in range(100, 9000)) if round((x + 8.0) * 100) != round(round(x + 8.0, 2) * 100))
        for row in raw["cost_rows"]:
            row["cost"] = 0.0
        raw["cost_rows"][0]["cost"], raw["cost_rows"][1]["cost"] = half, 8.0
        data = run(raw)[2]
        self.assertEqual(round(sum(r["total"] for r in data["chargeback_by_workspace"]), 2), data["headline"]["total_cost"])


class PrivacyOfTheReportTests(unittest.TestCase):
    def test_people_are_masked_in_every_output(self):
        raw = small_read()
        raw["items"][0].update(creator_id=PERSON, creator_name=NAME, creator_upn=MAIL)
        raw["items"].append({"id": uid(28), "ws": WORKSPACES[0], "name": NAME, "type": "Report"})
        raw["workspaces"].append({"id": uid(18), "name": NAME, "type": "PersonalGroup", "capacity_id": ""})
        answer, page, data, chargeback = run(raw)
        for text in (page, json.dumps(data), chargeback, json.dumps(answer)):
            self.assertNotIn("example.invalid", text)
            self.assertNotIn(NAME, text)
        self.assertRegex(page, r"Personal workspace \d{3}")
        self.assertIn(MAIL, run(raw, identities="visible")[1])

    def test_names_that_look_like_formulas_are_safe_in_the_csv(self):
        raw = small_read()
        raw["workspaces"][0]["name"] = "=HYPERLINK(1)"
        chargeback = run(raw)[3]
        self.assertIn("'=HYPERLINK(1)", chargeback)
        self.assertNotIn("\n=HYPERLINK", chargeback)

    def test_the_answer_stays_small(self):
        self.assertLess(size(run(thirty_days(before=28))[0]), 3500)
        raw = thirty_days(before=28)
        raw["arm_capacities"][0].update(sku="F4", tags={"owner": "x" * 256})
        for row in raw["cost_rows"]:
            if row["date"] >= key(10):
                row["qty"], row["cost"] = row["qty"] * 2, row["cost"] * 2
        raw["activity_log"].append(power(day(10), 7, "write", "y" * 3000 + "@example.invalid"))
        answer = run(raw, identities="visible")[0]
        self.assertLessEqual(size(answer), 3500)
        self.assertTrue(answer["summary"].endswith("\u2026") and answer["report_url"] and answer["period"])


if __name__ == "__main__":
    unittest.main()
