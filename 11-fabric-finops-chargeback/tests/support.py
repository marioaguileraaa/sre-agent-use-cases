"""Offline harness for the tests: loads the tool, imitates Azure, Fabric and Microsoft Graph, and builds small saved reads. No network and no packages."""
import datetime as dt
import json
import os
import re
import sys
import tempfile
import types
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "generate-fabric-chargeback-report.py"
SOURCE = TOOL.read_text(encoding="utf-8")
LIMIT = 3500
LINKS = ("report_url", "snapshot_url", "chargeback_csv_url", "meters_csv_url")
VIEWS = ("overview", "actions", "meters", "daily", "changes", "chargeback", "capacity", "people", "groups", "items", "governance", "coverage")


def uid(n):
    return f"0000000a-0000-0000-0000-0000000000{n:02d}"


SUB, CAPACITY, SCAN, CLIENT, PERSON = uid(2), uid(3), uid(4), uid(5), uid(41)
WORKSPACES = [uid(10 + n) for n in range(6)]
EXCLUDED, REPORT_ITEM, ITEM_GROUP, EXCLUDED_GROUP, FOREIGN_GROUP = uid(19), uid(29), uid(39), uid(38), uid(37)
MAIL, NAME, GROUP_NAME = "reserved@example.invalid", "Private Person", "Finance analysts"
FAB, PBI = "https://api.fabric.microsoft.com/v1", "https://api.powerbi.com/v1.0/myorg"
AZURE = "https://management.azure.com/subscriptions"
ARM = f"{AZURE}/{SUB}/providers"
GRAPH, DFS = "https://graph.microsoft.com/v1.0/groups", "https://onelake.dfs.fabric.microsoft.com"
RID = f"/subscriptions/{SUB}/resourceGroups/rg-synthetic/providers/Microsoft.Fabric/capacities/demo"
PAGE = "?$top=999&$skiptoken=a%2Bb%26c&$count=true"
REGION = "wabi-north-europe-redirect.analysis.windows.net"  # where the links to the next page of Power BI come from
VAULT = "https://example.vault.azure.net"
THREAD = "0b6f2a3c-1d4e-4f50-8a9b-0c1d2e3f4a5b"


def item(n):
    return uid(20 + n)


def group(n):
    return uid(30 + n)


def size(answer):
    return len(json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


@lru_cache(maxsize=None)
def compiled(settings):
    """The tool with some constants of its CONFIGURE block changed, as a person or deploy.ps1 would do: one line each, found exactly once."""
    text = SOURCE
    for name, value in settings:
        text, found = re.subn(rf"(?m)^    {name} = .*$", lambda _: f"    {name} = {value}", text)
        if found != 1:
            raise AssertionError(f"{name}: {found} lines")
    return compile(text, str(TOOL), "exec")


def load(settings=()):
    namespace = {"__name__": "fabric_tool"}
    exec(compiled(settings), namespace)
    return namespace["main"]


def tool(**constants):
    """The tool with the Client ID of the agent identity, the only constant that is always needed, and any other one."""
    return load(tuple((name, repr(value)) for name, value in dict({"MANAGED_IDENTITY_CLIENT_ID": CLIENT}, **constants).items()))


@contextmanager
def folder():
    """A temporary working directory, always removed."""
    before = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="fabric-test-") as name:
        try:
            os.chdir(name)
            yield Path(name)
        finally:
            os.chdir(before)


def in_chat(here, place="/root/sreagent"):
    """The folder of a chat, as the platform names it in the two places where a tool can run."""
    class Thread(type(Path())):
        def as_posix(self):
            return f"{place}/terminalRoot/tmp/ThreadFiles/{THREAD}"
    return patch("pathlib.Path.cwd", return_value=Thread(here))


@contextmanager
def offline():
    """No sockets and no Azure packages: any attempt fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("The tool tried to use the network")

    with patch("socket.socket", refuse), patch("socket.create_connection", refuse), patch("socket.getaddrinfo", refuse), \
            patch.dict(sys.modules, {"requests": None, "azure": None, "azure.identity": None}), patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": ""}):
        yield


@contextmanager
def clock(*moment):
    """Now is this moment, in UTC. The local time is the one of Madrid in winter, also in a computer without time zones: a Windows without the package tzdata."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*moment, tzinfo=timezone.utc).astimezone(tz)
    with patch("datetime.datetime", Clock), patch("zoneinfo.ZoneInfo", lambda name: timezone(timedelta(hours=1))):
        yield


def fixed():
    return clock(2026, 12, 16, 18, 37, 42)


class Page(HTMLParser):
    """The visible text of a page, one piece for each block, and the structure of its tags."""
    INLINE, EMPTY, HIDDEN = {"a", "b", "em", "i", "u"}, {"br", "img", "meta"}, {"script", "style"}

    def __init__(self, page):
        super().__init__()
        self.texts, self.open, self.problems, self.ids = [""], [], [], []
        self.feed(page)
        self.problems += [f"not closed: {tag}" for tag in self.open]

    def handle_starttag(self, tag, attrs):
        if tag not in self.EMPTY:
            self.open.append(tag)
        if tag not in self.INLINE:
            self.texts.append("")
        for name, value in attrs:
            if not re.fullmatch(r"[a-z][a-z-]*", name) or name == "class" and not all(re.fullmatch(r"[a-z][\w-]*", c) for c in (value or "?").split()):
                self.problems.append(f"{tag} {name}={value}")
            if name == "id":
                self.ids.append(value)
            if name in ("title", "aria-label", "alt", "data-copy"):
                self.texts += [value, ""]

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            self.problems.append(f"unexpected end: {tag}")
        if tag not in self.INLINE:
            self.texts.append("")

    def handle_data(self, data):
        if self.open and self.open[-1] not in self.HIDDEN:
            self.texts[-1] += data


def strings(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield str(key)
            yield from strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from strings(inner)
    elif isinstance(value, str):
        yield value


def bad_joins(*outputs):
    """Sentences joined with two full stops, a space before the mark or no space after it. Outputs: page, JSON, answer or CSV."""
    wrong = re.compile(r"\.\.|\s[.,;:](?=\s|$)|[a-z)%\d]\.[A-Z][a-z]|,,|;;|[.!?]\s*[,;]|\u2026\.|\(\s|\s\)|\(\)")
    found = []
    for output in outputs:
        texts = strings({k: v for k, v in output.items() if k not in LINKS + ("live_report",)}) if isinstance(output, dict) else Page(output).texts if output.startswith("<!doctype") else re.split(r"[,\n]", output)
        texts = [re.sub(r"\w+\.Read\.All\b", "Permission", text) for text in texts]  # names of Microsoft Graph permissions
        found += [text[max(0, m.start() - 40):m.end() + 40] for text in texts for m in wrong.finditer(text)]
    return found


class Response:
    def __init__(self, data, status=200, **headers):
        self.data, self.status_code, self.headers = data, status, {k.replace("_", "-"): v for k, v in headers.items()}

    def json(self):
        return self.data


class FabricAPI:
    """Fictional answers of every source, with the shape of the real ones. `failure` selects one problem at a time."""

    def __init__(self, failure=None):
        self.failure, self.visible, self.calls, self.scopes = failure, list(WORKSPACES), [], []
        self.parts, self.vault, self.refused = 2, 403, ()  # pages of each day of activity, answer of Key Vault and ways to sign in that Entra refuses
        self.free = ()  # workspaces without capacity: the list of the identity says so, and the one of the administrator can still have their old one
        self.capacity, self.log, self.listed = "Active", None, (("demo", "F2", "Active"),)  # its state in Azure (None: it is not in the subscriptions), its starts and pauses, and what Fabric lists
        self.bill, self.http = None, {}  # rows of the daily cost (None: the usual ones, []: none), and an error for the addresses that have a text
        self.settings = "tenantSettings"  # the name that the service gives to the list of tenant settings. Its documentation calls it "value"
        self.ran = CAPACITY.upper(), "demo"  # the capacity that the activity log gives for each operation
        self.yesterday = (dt.datetime.now(timezone.utc) - timedelta(days=1)).date()

    def modules(self):
        requests, azure, identity = types.ModuleType("requests"), types.ModuleType("azure"), types.ModuleType("azure.identity")
        requests.RequestException = RuntimeError
        requests.request = self.request
        requests.get = lambda url, **kw: self.request("GET", url, **kw)
        identity.ManagedIdentityCredential = lambda **kwargs: self
        identity.ClientAssertionCredential = lambda **kwargs: self.way("federated")
        identity.CertificateCredential = lambda **kwargs: self.way("certificate")
        azure.identity = identity
        return {"requests": requests, "azure": azure, "azure.identity": identity}

    def get_token(self, scope):
        self.scopes.append(scope)
        if self.failure == "tokens" and ("graph" in scope or "storage" in scope):
            raise RuntimeError(f"AADSTS5002723: No certificate thumbprint nor keyId for {MAIL}")
        return types.SimpleNamespace(token="fictional-token")

    def way(self, name):
        """A credential for the other tenant."""
        def get_token(scope):
            if name in self.refused:
                raise RuntimeError(f"AADSTS700027: refused for {MAIL}")
            return types.SimpleNamespace(token="fictional-token")
        return types.SimpleNamespace(get_token=get_token)

    def events(self, day):
        """The activity of one day."""
        event = {"CreationTime": f"{self.yesterday}T12:00:00Z", "Activity": "ViewReport", "UserId": MAIL, "WorkspaceId": WORKSPACES[0], "ReportName": "Summary", "ArtifactKind": "Report", "CapacityId": self.ran[0], "CapacityName": self.ran[1]}
        if self.failure == "edges":
            return [dict(event, CreationTime="2026-12-" + t) for t in ("08T23:59:59.9999999Z", "09T00:00:00Z", "16T00:59:59.9999999+01:00", "16T00:00:00Z")]
        if self.failure in ("one-gap", "zero", "invalid", "reservation") and day == "2026-12-10":
            return [dict(event, CreationTime="2026-12-10T12:00:00Z")]
        return [event] if day == str(self.yesterday) else []

    def power(self, *moments):
        return Response({"value": [{"resourceId": RID, "eventTimestamp": f"2026-12-{t}Z", "caller": NAME, "status": {"value": "Succeeded"},
                                    "operationName": {"value": f"Microsoft.Fabric/capacities/{op}/action"}} for t, op in moments]})

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        base, second, failure = url.partition("?")[0], url.endswith(PAGE), self.failure
        params, everything = kw.get("params") or {}, WORKSPACES + [EXCLUDED]
        for part, code in self.http.items():
            if part in url:
                return Response({"error": {"code": "Failed", "message": MAIL}}, code, Retry_After="900")
        if failure == "all-denied" and "prices.azure.com" not in url or failure == "fabric-denied" and url.startswith((FAB, PBI)):
            return Response({"error": {"code": "Forbidden", "message": MAIL}}, 403)
        if base == AZURE:
            return Response({"value": [] if failure == "no-reader" else [{"subscriptionId": SUB, "displayName": "Synthetic subscription", "state": "Enabled", "tags": {"BusinessOwner": "data-and-analytics"}}]})
        if base == f"{AZURE}/{SUB}/resourcegroups/rg-synthetic":
            return Response({"name": "rg-synthetic", "tags": {"team": "platform-team"}})
        if base == f"{FAB}/workspaces":
            rows = [dict({"id": w, "displayName": NAME, "type": "Workspace"}, **({} if w in self.free else {"capacityId": CAPACITY})) for w in self.visible]
            if failure == "discovery-denied":
                return Response({"message": MAIL}, 403)
            if failure == "discovery-timeout":
                raise RuntimeError(NAME)
            if failure == "discovery-throttled":
                return Response({}, 429, Retry_After="120")
            if failure == "discovery-escape":
                return Response({"value": rows, "continuationUri": f"{FAB}/admin/workspaces" + PAGE})
            if failure == "discovery-loop":
                return Response({"value": rows, "continuationUri": base + PAGE})
            if failure == "discovery-invalid":
                return Response({"value": rows + [{"id": "../admin"}]})
            if len(rows) > 1 and not second:
                return Response({"value": rows[:1], "continuationUri": base + PAGE})
            return Response({"value": rows[1:] if second else rows})
        if base == f"{FAB}/admin/workspaces":
            if failure == "admin-denied":
                return Response({}, 403)
            rows = [{"id": w, "name": f"Unit {n}", "type": "Workspace", "capacityId": "" if failure == "no-capacity" and n else CAPACITY, "state": "Active"} for n, w in enumerate(everything)]
            return Response({"workspaces": rows[3:]} if second else {"workspaces": rows[:3], "continuationUri": base + PAGE})
        if base == f"{FAB}/admin/items":
            if failure == "items-denied":
                return Response({}, 403)
            rows = [{"id": item(n), "workspaceId": w, "capacityId": CAPACITY, "name": f"Store {n}", "type": "Lakehouse" if n % 2 else "Warehouse",
                     "creatorPrincipal": {"id": PERSON, "type": "User", "displayName": NAME, "userDetails": {"userPrincipalName": MAIL}}} for n, w in enumerate(everything) if w not in self.free]
            return Response({"itemEntities": rows + [{"id": REPORT_ITEM, "workspaceId": WORKSPACES[0], "name": "Summary", "type": "Report"}]})
        if base.startswith(VAULT + "/secrets/"):
            return Response({"value": "fictional certificate"} if self.vault == 200 else {"error": {"code": "Forbidden", "message": MAIL}}, self.vault)
        if base.endswith("/spark/livySessions") and base.split("/")[-3] in self.free:
            return Response({"requestId": uid(60), "errorCode": "WorkspaceHasNoCapacityAssigned", "message": f"The workspace of {NAME} has no capacity"}, 400)
        if failure == "paused" and (base.endswith("/spark/livySessions") or base.startswith(DFS + "/")):
            return Response({"requestId": uid(60), "errorCode": "CapacityNotActive", "message": f"The capacity of {NAME} is not active"}, 404, x_ms_error_code="CapacityNotActive")
        if base.endswith("/spark/livySessions"):
            if failure == "mixed" and WORKSPACES[3] in base:
                return Response({"message": MAIL}, 403)
            if failure == "loop" and WORKSPACES[0] in base:
                return Response({"value": [], "continuationUri": base + PAGE})
            row = {"itemName": "Prepare", "state": "Succeeded", "submitter": {"id": PERSON, "type": "User"}, "startDateTime": f"{self.yesterday}T10:00:00Z",
                   "endDateTime": f"{self.yesterday}T10:30:00Z", "runningDuration": {"value": 1800, "timeUnit": "Seconds"}}
            if failure == "edges" and WORKSPACES[0] in base:
                spans = [("08T23:30", "09T00:00"), ("08T23:45", "09T00:15"), ("15T23:40", "16T00:10"), ("16T00:00", "16T00:30")]
                return Response({"value": [dict(row, startDateTime=f"2026-12-{a}:00Z", endDateTime=f"2026-12-{b}:00Z") for a, b in spans]})
            return Response({"value": [row] if WORKSPACES[0] in base else []})
        if base.startswith(DFS + "/"):
            if failure == "denied" or failure == "mixed" and WORKSPACES[0] in base:
                return Response({"error": {"message": MAIL}}, 403)
            if failure == "mixed" and WORKSPACES[2] in base:
                raise RuntimeError(NAME)
            answer = Response({"paths": [{"name": MAIL, "isDirectory": "true"}, {"name": "Files/" + MAIL, "contentLength": "1024"}]})
            if WORKSPACES[1] in base and not params.get("continuation") or failure == "loop":
                answer.headers["x-ms-continuation"] = "opaque&part=2"
            return answer
        if base == f"{FAB}/admin/tenantsettings":
            return Response({self.settings: [{"title": "Users can create Fabric items", "enabled": True, "enabledSecurityGroups": [{"name": GROUP_NAME}]}]})
        if base == f"{PBI}/admin/capacities":
            return Response({"value": [{"id": CAPACITY if name == "demo" else uid(90 + n), "displayName": name, "sku": sku, "state": state, "region": "swedencentral", "admins": [MAIL]} for n, (name, sku, state) in enumerate(self.listed)]})
        if base == f"{PBI}/admin/capacities/refreshables":
            return Response({"value": [{"name": "Model", "group": {"id": WORKSPACES[0], "name": "Unit 0"}, "configuredBy": [MAIL],
                                        "lastRefresh": {"status": "Failed", "serviceExceptionJson": MAIL}}]})
        if base == f"{PBI}/admin/activityevents":
            # Every day comes in pages, and the first one can be empty. The link to the next one is in the server of the region, and its token is already encoded.
            mark = re.fullmatch(r"continuationToken=%2BRID%3A([\d-]+)%23RT%3A(\d+)%23FPC%3AAQ%3D%3D", url.partition("?")[2])
            first = re.match(r"startDateTime='([\d-]+)T", url.partition("?")[2])
            if not mark and not first:
                raise AssertionError("Unexpected address " + url)
            day, part = (mark[1], int(mark[2])) if mark else (first[1], 0)
            if failure in ("gap", "one-gap") and day == "2026-12-12":
                return Response({}, 403)
            rows, last = self.events(day), part == self.parts - 1
            token = None if last else quote(f"+RID:{day}#RT:{part + 1}#FPC:AQ==", safe="")
            return Response({"activityEventEntities": rows[part - 1:] if last else rows[part - 1:part] if part else [], "continuationToken": token,
                             "continuationUri": token and f"https://{REGION}/v1.0/myorg/admin/activityevents?continuationToken={token}", "lastResultSet": last})
        if base == f"{PBI}/admin/groups":
            rows = [{"id": w, "users": [{"principalType": "Group", "graphId": group(n) if w != EXCLUDED else EXCLUDED_GROUP, "displayName": GROUP_NAME, "groupUserAccessRight": "Admin" if n == 0 else "Viewer"}]}
                    for n, w in enumerate(everything)]
            rows[0]["users"].append({"principalType": "User", "graphId": PERSON, "emailAddress": MAIL, "displayName": NAME, "groupUserAccessRight": "Member"})
            rows[-1]["isOnDedicatedCapacity"] = True
            if "type eq 'Workspace'" not in params.get("$filter", ""):  # a large tenant has thousands of personal ones
                rows.append({"id": uid(18), "type": "PersonalGroup", "users": []})
            return Response({"value": rows})
        if base == f"{PBI}/admin/workspaces/getInfo":
            return Response({"id": SCAN, "status": "NotStarted"}, 202)
        if base == f"{PBI}/admin/workspaces/scanStatus/{SCAN}":
            return Response({"status": "Succeeded"})
        if base == f"{PBI}/admin/workspaces/scanResult/{SCAN}":
            rows = [{"id": w, "reports": []} for w in everything]
            for row, owner in ((rows[0], ITEM_GROUP), (rows[-1], EXCLUDED_GROUP)):
                row["reports"].append({"id": REPORT_ITEM, "name": "Summary", "users": [{"principalType": "Group", "graphId": owner, "displayName": GROUP_NAME, "reportUserAccessRight": "Read"}]})
            reader = {"principalType": "Group", "graphId": ITEM_GROUP, "displayName": GROUP_NAME}
            rows[0]["dashboards"] = [{"id": uid(28), "displayName": "Board", "tiles": [], "users": [dict(reader, dashboardUserAccessRight="ReadReshare")]}]  # it has no name
            rows[0]["dataflows"] = [{"objectId": uid(27), "name": "Flow", "users": [dict(reader, dataflowUserAccessRight="ReadWrite")]}]  # it has no id
            if failure == "mixed":
                del rows[4]
            return Response({"workspaces": rows})
        if base.startswith(GRAPH + "/"):
            if failure == "denied":
                return Response({"error": {"message": MAIL}}, 403)
            if failure == "mixed" and group(3) in url:
                return Response({"error": {"code": "Request_BadRequest", "message": "Group not visible " + NAME}}, 400)
            if failure == "escape" and group(0) in url:
                return Response({"value": [], "@odata.nextLink": base.replace(group(0), FOREIGN_GROUP) + PAGE})
            if group(0) in url and not second:
                return Response({"value": [], "@odata.nextLink": base + PAGE})
            user = {"id": PERSON, "userPrincipalName": MAIL, "createdDateTime": f"{self.yesterday}T09:00:00Z"}
            if "displayName" in url:
                user["displayName"] = NAME
            return Response({"value": [user] if group(0) in url or ITEM_GROUP in url else []})
        if base == f"{ARM}/Microsoft.Fabric/capacities":
            return Response({"value": [] if self.capacity is None else [{"id": RID, "name": "demo", "sku": {"name": "F2"}, "location": "swedencentral", "tags": {"environment": "test"} if failure == "group-owner" else {"owner": MAIL}, "properties": {"state": self.capacity}}]})
        if base == f"{ARM}/Microsoft.Insights/eventtypes/management/values":
            start, end = re.fullmatch(r"eventTimestamp ge '([^']+)' and eventTimestamp le '([^']+)' and resourceProvider eq 'Microsoft.Fabric'", params["$filter"]).groups()
            if self.log is not None or self.capacity is None:
                return self.power(*(x for x in self.log or () if start <= f"2026-12-{x[0]}Z" <= end))
            if failure in ("quiet", "zero", "invalid", "reservation"):
                return self.power(("10T10:00:00", "resume"), ("10T12:30:00", "suspend"))
            if failure in ("edges", "gap"):
                return self.power(("08T12:00:00", "suspend"), ("09T00:00:00", "resume"), ("12T22:00:00", "suspend"), ("15T12:00:00", "resume"), ("16T00:00:00", "suspend"))
            if failure == "one-gap":
                return self.power(("10T08:00:00", "resume"), ("10T20:00:00", "suspend"), ("12T08:00:00", "resume"), ("12T22:00:00", "suspend"))
            return Response({"value": [{"resourceId": RID, "eventTimestamp": f"{self.yesterday}T10:00:00Z", "caller": NAME, "status": {"value": "Succeeded"},
                                        "operationName": {"value": "Microsoft.Fabric/capacities/resume/action"}}]})
        if base == f"{ARM}/Microsoft.CostManagement/query":
            kind = kw["json"]["dataset"]["granularity"]
            if kind == "Daily":
                columns = ["UsageDate", "Meter", "ResourceId", "Cost", "UsageQuantity", "Currency"]
                rows = [[int(self.yesterday.strftime("%Y%m%d")), "Power BI Capacity Usage CU" if second else "Compute Pool Capacity Usage CU", RID, 2.4, 24, "EUR"]]
                if failure == "invalid" and not second:
                    rows = []
                if self.bill is not None:
                    rows = [[date, meter, RID, cost, quantity, "EUR"] for date, meter, cost, quantity in self.bill]
                if failure == "null-cost" and not second:
                    rows[0][3] = None
                if failure == "edges" and not second:
                    rows += [[date, "Compute Pool Capacity Usage CU", RID, 999, 1, "USD"] for date in (20261201, 20261216)]
            elif kind == "Monthly":
                columns, rows = ["BillingMonth", "ResourceId", "Cost", "Currency"], [[str(self.yesterday), RID, 4.8, "EUR"]]
                if self.bill is not None:
                    rows = []
                if failure == "history":
                    rows += [["2025-12-01", RID, 888, "USD"], ["2026-01-01", RID, 777, "EUR"]]
            else:
                columns, rows = ["ServiceName", "ResourceId", "Cost", "Currency"], [["Microsoft Fabric", RID, 4.8, "EUR"]]
            properties = {"columns": [{"name": c} for c in columns], "rows": rows}
            if kind == "Daily" and not second and self.bill is None:
                properties["nextLink"] = base + PAGE
            return Response({"properties": properties})
        if base == "https://prices.azure.com/api/retail/prices":
            good = failure == "reservation"
            rows = [{"meterName": "Compute Pool Capacity Usage CU", "unitPrice": -1 if failure == "invalid" else 0.1, "currencyCode": "EUR", "type": "Consumption"}]
            if failure in ("invalid", "reservation"):
                rows += [{"meterName": "Fabric Capacity CU", "reservationTerm": "1 Year", "unitPrice": 600 if good else 0, "currencyCode": "EUR", "type": "Reservation"},
                         {"meterName": "Fabric Capacity CU", "reservationTerm": "invalid", "unitPrice": 100, "currencyCode": "EUR", "type": "Reservation"}]
            return Response({"Items": rows})
        raise AssertionError("Unexpected address " + url)


def small_read():
    """A saved read of seven days: an F2 that is always on, two workspaces and 33.60 EUR."""
    start = datetime(2026, 12, 9, tzinfo=timezone.utc)
    days = [start + timedelta(days=n) for n in range(7)]
    one, two = WORKSPACES[:2]
    costs = [bill(day, meter, quantity) for day in days for meter, quantity in (("Compute Pool", 32), ("Power BI", 16))]
    days = [day.strftime("%Y%m%d") for day in days]
    ok = {"status": "ok", "http": 200, "count": 1}
    return {"generated_utc": "2026-12-16T00:00:00Z", "period_days": 7, "auth_mode": "same_tenant", "scope": [one, two], "activity_dates_ok": days, "activity_days_requested": 7,
            "workspaces": [{"id": one, "name": "Sales example", "type": "Workspace", "capacity_id": CAPACITY}, {"id": two, "name": "Operations example", "type": "Workspace", "capacity_id": CAPACITY}],
            "pbi_capacities": [{"id": CAPACITY, "name": "demo", "sku": "F2", "state": "Active", "region": "swedencentral", "admins": 0}],
            "subscriptions": [{"id": SUB, "name": "Synthetic subscription", "tags": {}}], "group_tags": [{"sub": SUB, "rg": "rg-synthetic", "tags": {}}],
            "arm_capacities": [{"id": RID.lower(), "name": "demo", "sub": SUB, "sub_name": "Synthetic subscription", "sku": "F2", "location": "swedencentral", "state": "Active", "rg": "rg-synthetic", "tags": {}}],
            "items": [{"id": item(0), "ws": one, "name": "Sales report", "type": "Report"}, {"id": item(1), "ws": two, "name": "Operations report", "type": "Report"}],
            "access": [{"ws": one, "item_id": None, "ptype": "User", "email": MAIL, "right": "Viewer"}, {"ws": two, "item_id": None, "ptype": "User", "email": "operator@example.invalid", "right": "Viewer"}],
            "events": [{"t": t, "u": u, "a": "ViewReport", "itt": "Report", "it": name, "wsid": w} for t, u, name, w in (
                ("2026-12-14T10:00:00Z", MAIL, "Sales report", one), ("2026-12-15T10:00:00Z", MAIL, "Sales report", one), ("2026-12-15T11:00:00Z", "operator@example.invalid", "Operations report", two))],
            "cost_rows": costs, "cost_monthly": [], "sub_costs": [], "activity_log": [], "livy": [], "refreshables": [], "tenant_settings": [],
            "prices": [{"region": "swedencentral", "meter": "Compute Pool Capacity Usage CU", "type": "Consumption", "price": 0.1, "currency": "EUR"}],
            "sources": dict({key: dict(ok) for key in ("subscriptions", "cost", "activity", "arm", "prices", "activity_log", "capacities", "workspaces", "items", "spark", "access_workspaces", "access_items")},
                            onelake={"status": "optional"}, group_members={"status": "optional"})}


def power(day, hour, op, who=uid(6)):
    """A start, a pause or a change of the capacity in the Azure Activity Log."""
    return {"t": (day + timedelta(hours=hour)).isoformat(), "op": "Microsoft.Fabric/capacities/" + (op if op == "write" else op + "/action"), "status": "Succeeded", "rid": RID.lower(), "caller": who}


def bill(day, meter, quantity, price=0.1):
    return {"date": day.strftime("%Y%m%d"), "rid": RID.lower(), "meter": meter + " Capacity Usage CU", "qty": quantity, "cost": quantity * price, "currency": "EUR"}


FIRST_DAY = datetime(2026, 11, 16, tzinfo=timezone.utc)


def thirty_days(unread=3, before=0):
    """Thirty closed days, until 15 December, with the F2 on from 08:00 to 20:00 UTC and the last activity at 15:00.

    unread: first days without activity data. before: days before the period that are also there, to compare with them."""
    raw = small_read()
    days = [FIRST_DAY + timedelta(days=n) for n in range(30)]
    raw.update(period_days=30, activity_dates_ok=[d.strftime("%Y%m%d") for d in days[unread:]], activity_days_requested=27, events=[], activity_log=[], cost_rows=[])
    if before:
        raw["read_from"] = (FIRST_DAY - timedelta(days=before)).strftime("%Y-%m-%dT00:00:00Z")
    for n in range(-before, 30):
        day = FIRST_DAY + timedelta(days=n)
        raw["activity_log"] += [power(day, h, op) for h, op in ((8, "resume"), (20, "suspend"))]
        raw["cost_rows"] += [bill(day, meter, quantity) for meter, quantity in (("Compute Pool", 16), ("Power BI", 8))]
        if n >= unread:
            raw["events"].append({"t": (day + timedelta(hours=15)).isoformat(), "u": MAIL, "a": "ViewReport", "itt": "Report", "it": "Sales report", "wsid": WORKSPACES[0]})
    return raw


def replay(raw, constants=None, **call):
    """Runs the tool over a saved read."""
    Path("read.json").write_text(json.dumps(raw), encoding="utf-8")
    with patch.dict(os.environ, {"FABRIC_FINOPS_REPLAY": str(Path("read.json").resolve())}):
        return tool(**(constants or {}))(**call)


def files(answer):
    """The page, the complete JSON and the two CSV files of an answer."""
    if answer["status"] == "error":
        raise AssertionError(answer)
    texts = [Path(answer[key]).read_text(encoding="utf-8-sig") for key in LINKS]
    return texts[0], json.loads(texts[1]), texts[2], texts[3]
