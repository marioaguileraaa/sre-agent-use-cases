# generate-fabric-chargeback-report
# Microsoft Fabric FinOps: what it costs, why the cost changed, when the capacity is on, who uses it and what can be saved.
# Two auth modes, no secrets in the code:
#   A) Same tenant (default): the SRE Agent managed identity reads Fabric/Azure directly.
#   B) Cross-tenant: a multi-tenant app in the Fabric tenant, signed in with a federated credential (or its certificate from Key Vault).
# Live sources, all read-only: Power BI/Fabric admin APIs (activity, workspaces, items, refreshes, settings, access), Spark sessions,
#   OneLake sizes, group members (Microsoft Graph), Azure Cost Management, Azure Activity Log and public Azure prices.
# operation="self_test" builds the complete report from SIMULATED data: no network, no identity and no configuration.
# Read-only: it never pauses, resizes or changes anything. Version 6.5, December 2026


def main(operation: str = "report", period: str = "last_30d", identities: str = "masked", view: str = "overview", limit: int = 15, data: str = "recent") -> dict:
    """Microsoft Fabric FinOps and chargeback: the report (HTML + JSON + 2 CSV) or one short answer, from live data. Read-only."""
    import bisect
    import csv
    import html
    import io
    import json
    import math
    import os
    import re
    import time
    from collections import Counter, defaultdict
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from urllib.parse import quote, urlsplit

    # ---- CONFIGURE (see README, step "Configure the tool") ---------------------------------------
    # Client ID of the SRE Agent user-assigned managed identity. Required in both modes.
    MANAGED_IDENTITY_CLIENT_ID = "<SRE_AGENT_UAMI_CLIENT_ID>"
    # Option A - same tenant: leave the two values below untouched (or set them to "").
    # Option B - cross-tenant: client ID of the multi-tenant app and tenant ID where Fabric lives.
    FEDERATED_APP_CLIENT_ID = "<FEDERATED_APP_CLIENT_ID>"
    TARGET_FABRIC_TENANT_ID = "<TARGET_FABRIC_TENANT_ID>"
    # Option B signs in with the federated credential of the app: there is nothing to store and nothing to renew.
    # Optional second way: a certificate of the app in a Key Vault of the SRE Agent tenant (the agent identity needs
    # "Key Vault Secrets User" on it). Use it if Microsoft Entra ID rejects the federated credential (AADSTS5002723).
    # With both, the certificate goes first, and the report says which one signed in.
    CROSS_TENANT_CERT_KEYVAULT_URL = ""   # e.g. "https://<vault>.vault.azure.net"
    CROSS_TENANT_CERT_NAME = ""           # e.g. "sre-agent-fabric-cross-tenant"
    # Time zone shown next to UTC in pause recommendations (IANA name, e.g. "Europe/Madrid", "Europe/Berlin").
    LOCAL_TIMEZONE = "Europe/Madrid"
    # Optional. Without changes, the tool finds everything that its identity can read.
    SUBSCRIPTION_IDS = []                 # only these subscriptions
    WORKSPACE_IDS = []                    # only these workspaces for Spark, OneLake and access. Empty: access in all, Spark and OneLake where the identity can open them
    READ_ONELAKE = True                   # sizes of lakehouses and warehouses, if the identity has permission
    READ_GROUP_MEMBERS = True             # members of the groups with access, if the identity has permission in Microsoft Graph
    AGENT_ACCESS_GROUP = "sg-sre-agent-fabric"  # group that gives the agent its access: it is left out of the use by group
    READ_SECONDS = 180                    # time to read the data. In a very large tenant raise it, and the timeout of the tool to this value plus 120
    # ---- BRAND (optional): a version with your own brand changes only this block -------------------
    BRAND_NAME = "Azure SRE Agent"        # in the header, or the text that a screen reader says for your logo
    BRAND_LOGO = ""                       # your logo in the place of the name: the code of an SVG, or an address that starts with data:image
    BRAND_FONTS = {
        "text": '"Segoe UI",system-ui,-apple-system,"Helvetica Neue",Roboto,Arial,sans-serif',
        "titles": '"Palatino Linotype",Palatino,Georgia,serif',
        "faces": "",                      # @font-face rules with data: addresses, for fonts that not every computer has
    }
    BRAND_COLORS = {
        "page": "#f3f7fa",                # background of the page, very light
        "bar": "#062e26",                 # header and footer: background...
        "bar_text": "#ffffff",            # ...text...
        "bar_soft": "#cfe8e0",            # ...and secondary text
        "summary_top": "#0b5345",         # summary: background, from the top...
        "summary_bottom": "#083d33",      # ...to the bottom (it can be light: the colors of the warnings follow it)
        "summary_text": "#ffffff",
        "summary_soft": "#cfe8e0",        # secondary text of the summary
        "accent": "#117865",              # links, icons and the selected section
        "strong": "#0b5345",              # darker: hours with most use, print button
        "soft": "#e6f4f1",                # very light: background of the possible saving
        "line": "#bfe0d7",                # light: its border and the selected text
        "main": "#1d8573",                # bars of what was used, of Fabric and of the time on
        "on": "#cfe9e3",                  # light: hours on
        "on_unread": "#a3c8be",           # hours on without activity data (stripes)
    }
    # ------------------------------------------------------------------------------------------------

    TOOL_NAME, TOOL_VERSION = "generate-fabric-chargeback-report", "6.5"
    FABRIC_API = "https://api.fabric.microsoft.com/v1"
    PBI_API = "https://api.powerbi.com/v1.0/myorg"
    ARM_API = "https://management.azure.com"
    MIN_ABSENCE_DAYS = 14      # Days with complete activity data needed before "no recorded activity" is stated.
    SETTLE_DAYS = 2            # Azure can take up to 48 hours to settle the cost of a day: the conclusions leave out the last two.
    ANSWER_BYTES = 3500        # The platform cuts longer tool results without warning.
    PERIODS = {"last_30d": 30, "last_14d": 14, "last_7d": 7}
    OPERATIONS = ("report", "summary", "self_test")
    VIEWS = ("overview", "actions", "meters", "daily", "changes", "chargeback", "capacity", "people", "groups", "items", "governance", "coverage")
    OPTIONAL_SOURCES = ("onelake", "group_members")
    DEMO_NOTE = "This demo includes the two optional sources: OneLake sizes and the members of each group."
    guid = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)

    class ToolError(Exception):
        """An expected problem with a plain message that is safe to show: never a token or a raw response."""

        def __init__(self, code, message):
            super().__init__(message)
            self.code, self.message = code, message

    # ================================================================== 0. PARAMETERS, CONFIGURATION AND PERIOD
    def answer_size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def bounded(out):
        """Final guard. Lists lose their last rows; links, status, period and coverage are never trimmed."""
        fixed = {"status", "operation", "view", "data_mode", "sharing_mode", "period", "from", "to", "currency", "cost_without", "coverage", "error", "summary", "cost_note", "live_report", "read_at", "read_from",
                 "read_only", "transport_capped"}

        def lists():
            for key, value in out.items():
                if key in fixed or key.endswith("_url"):
                    continue
                if isinstance(value, list) and value:
                    yield value
                elif isinstance(value, dict):
                    yield from (inner for inner in value.values() if isinstance(inner, list) and inner)

        while answer_size(out) > ANSWER_BYTES:
            longest = max(lists(), key=answer_size, default=None)
            if longest is None:
                # Only free text is left. Drop it from the end: what matters most comes first.
                spare = [key for key in out if key not in fixed and not key.endswith("_url")]
                if not spare:
                    break
                del out[spare[-1]]
            else:
                longest.pop()
            out["transport_capped"] = True
        if answer_size(out) > ANSWER_BYTES and isinstance(out.get("summary"), str):  # the last resort: a shorter summary
            room = max(200, len(out["summary"]) - (answer_size(out) - ANSWER_BYTES) - 10)
            out["summary"] = out["summary"][:room].rsplit(" ", 1)[0] + "…"
        if isinstance(out.get("rows"), list) and "rows_shown" in out:
            out["rows_shown"] = len(out["rows"])
        return out

    def failure(code, message):
        name = operation.strip()[:40] if isinstance(operation, str) and operation.strip() else "report"
        return bounded({"status": "error", "operation": name, "error": {"code": code, "message": message[:900]}, "read_only": True})

    def _configured(v):
        return bool((v or "").strip()) and not v.strip().startswith("<")

    def is_guid(value):
        return isinstance(value, str) and bool(guid.fullmatch(value.strip()))

    def guid_list(value):
        return isinstance(value, (list, tuple)) and bool(value) and all(is_guid(v) for v in value)

    def is_paid_sku(sku):
        """F2, F64... but not the trial capacities (FT1, FTL64)."""
        return bool(re.fullmatch(r"F\d+", (sku or "").strip(), re.I))

    def count(n, one, many=None):
        return f"{n:,} {one if n == 1 else many or one + 's'}"

    def P(s):
        if not s:
            return None
        try:
            # Python 3.9 and 3.10 require an explicit UTC offset and 3 or 6 fractional digits.
            value = re.sub(r"Z$", "+00:00", str(s).strip())
            value = re.sub(r"(?<=:\d\d)\.(\d+)(?=[+-]|$)", lambda m: "." + m[1][:6].ljust(6, "0"), value)
            parsed = datetime.fromisoformat(value)
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (ValueError, OverflowError):
            return None

    def floor_day(t):
        return t.replace(hour=0, minute=0, second=0, microsecond=0)

    def option(name, value, allowed_values, default):
        if value is None or value == "":
            return default
        text = value.strip().lower() if isinstance(value, str) else None
        if text not in allowed_values:
            raise ToolError("invalid_parameter", f"{name} must be one of: {', '.join(allowed_values)}.")
        return text

    def read_parameters():
        op = option("operation", operation, OPERATIONS, "report")
        days = option("period", period, tuple(PERIODS), "last_30d")
        visible = option("identities", identities, ("masked", "visible"), "masked") == "visible"
        chosen = option("view", view, VIEWS, "overview")
        if op == "report" and chosen != "overview":
            raise ToolError("invalid_parameter", "view works with operation=summary and operation=self_test. operation=report always "
                            "writes the complete report: call it without view.")
        rows = 15 if limit is None or limit == "" else limit
        if isinstance(rows, str) and re.fullmatch(r"\s*\d{1,3}\s*", rows) or isinstance(rows, float) and rows.is_integer():
            rows = int(rows)
        if isinstance(rows, bool) or not isinstance(rows, int) or not 1 <= rows <= 50:
            raise ToolError("invalid_parameter", "limit must be a whole number from 1 to 50.")
        return op, days, visible, chosen, rows, option("data", data, ("recent", "now"), "recent") == "now"

    def check_configuration():
        """Stop a live run before any network call when the configuration is not complete."""
        wrong = []
        if not is_guid(MANAGED_IDENTITY_CLIENT_ID):
            wrong.append("MANAGED_IDENTITY_CLIENT_ID needs the Client ID of the agent identity")
        if _configured(FEDERATED_APP_CLIENT_ID) != _configured(TARGET_FABRIC_TENANT_ID):
            wrong.append("FEDERATED_APP_CLIENT_ID and TARGET_FABRIC_TENANT_ID go together: set both, or none when Fabric is in the tenant of the agent")
        for name, value in (("SUBSCRIPTION_IDS", SUBSCRIPTION_IDS), ("WORKSPACE_IDS", WORKSPACE_IDS)):
            if value and not guid_list(value):
                wrong.append(name + " must be empty or a list of IDs")
        if isinstance(READ_SECONDS, bool) or not isinstance(READ_SECONDS, (int, float)) or READ_SECONDS < 30:
            wrong.append("READ_SECONDS must be a number of seconds, 30 or more")
        if wrong:
            raise ToolError("configuration_required", "Check the CONFIGURE block of the tool: " + "; ".join(wrong)
                            + ". Nothing was read. operation=self_test works without configuration.")

    CROSS_TENANT = _configured(FEDERATED_APP_CLIENT_ID) and _configured(TARGET_FABRIC_TENANT_ID)
    AUTH_MODE = "cross_tenant" if CROSS_TENANT else "same_tenant"
    OWN_IDENTITY_ID = (FEDERATED_APP_CLIENT_ID if CROSS_TENANT else MANAGED_IDENTITY_CLIENT_ID or "").strip().lower()
    try:
        run_mode, period_key, show_ids, view_key, max_rows, read_now = read_parameters()
        demo = run_mode == "self_test"
        # Test hook: build the report from a saved read. It never applies to self_test.
        replay = "" if demo else os.environ.get("FABRIC_FINOPS_REPLAY") or ""
        if not demo and not replay:
            check_configuration()
        replayed = json.loads(Path(replay).read_text(encoding="utf-8")) if replay else {}
    except ToolError as exc:
        return failure(exc.code, exc.message)
    except (OSError, ValueError):
        return failure("replay_not_readable", "The file in FABRIC_FINOPS_REPLAY could not be read. That variable is only for tests.")
    simulated = demo or bool(replay)
    data_mode = "synthetic" if demo else "synthetic_replay" if replay else "live"
    if demo:
        READ_ONELAKE, READ_GROUP_MEMBERS = True, True  # The demo shows everything, whatever the configuration says.
        AUTH_MODE, OWN_IDENTITY_ID = "none (simulated data)", "00000000-0000-0000-0000-000000000033"
    # Workspaces for Spark and OneLake: the configured ones or, without them, the ones that the agent identity can open in this run.
    allowed = set() if demo else {wid.strip().lower() for wid in WORKSPACE_IDS}
    discovering = not allowed

    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    gen = P(replayed.get("generated_utc")) or now_utc
    made = now_utc if demo else gen
    if demo:
        # The simulated data is always "as of" an 18th: the demo looks the same on any day and its current month is never almost empty.
        today = floor_day(now_utc)
        gen = (today if today.day >= 18 else today.replace(day=1) - timedelta(days=1)).replace(day=18)
    ref_iso = gen.strftime("%Y-%m-%dT%H:%M:%SZ")
    days_n = int(replayed.get("period_days") or PERIODS[period_key])
    period_label = f"Last {days_n} closed UTC days"
    win1 = floor_day(gen)
    win0 = win1 - timedelta(days=days_n)
    last_day = win1 - timedelta(days=1)
    win_hours = days_n * 24
    all_days = [(win0 + timedelta(days=i)).strftime("%Y%m%d") for i in range(days_n)]
    cost_period = {"from": win0.strftime("%Y-%m-%dT00:00:00Z"), "to": last_day.strftime("%Y-%m-%dT23:59:59Z")}
    # The settled days are compared with the same weekdays just before the period, so both queries start earlier.
    shift = 28 if days_n == 30 else days_n
    read0 = win0 - timedelta(days=shift)
    read_days = [(read0 + timedelta(days=i)).strftime("%Y%m%d") for i in range(shift)] + all_days
    read_period = {"from": read0.strftime("%Y-%m-%dT00:00:00Z"), "to": cost_period["to"]}
    # Separate context only: 12 calendar months through yesterday, never an input to the selected period.
    history_start = last_day.replace(day=1)
    for _ in range(11):
        history_start = (history_start - timedelta(days=1)).replace(day=1)
    history_period = {"from": history_start.strftime("%Y-%m-%dT00:00:00Z"), "to": cost_period["to"]}
    # The activity API offers 28 UTC dates including today, which is never a closed day.
    activity_dates = all_days[-27:]
    cwd = Path.cwd()
    m_tid = re.fullmatch(r"/(?:root/sreagent|usr)/terminalRoot/tmp/ThreadFiles/([0-9a-fA-F-]{36})", cwd.as_posix())

    def file_url(name):
        return f"/api/files/tmp/ThreadFiles/{m_tid.group(1)}/{quote(name, safe='')}" if m_tid else str(cwd / name)

    # ================================================================== SHORT ANSWERS (only from the JSON of a reading, so a saved one gives the same as a new one)
    import hashlib
    READING = f"fabric-finops-{period_key}-reading.json"  # what a question leaves for the next ones of its chat
    # A saved reading is good only for the same settings: with other ones, its figures could be of another tenant.
    SETTINGS = hashlib.sha256(repr([MANAGED_IDENTITY_CLIENT_ID, FEDERATED_APP_CLIENT_ID, TARGET_FABRIC_TENANT_ID, LOCAL_TIMEZONE, SUBSCRIPTION_IDS, WORKSPACE_IDS,
                                    READ_ONELAKE, READ_GROUP_MEMBERS, AGENT_ACCESS_GROUP]).encode("utf-8")).hexdigest()[:12]

    def cut(text, size=90):
        text = str(text or "")
        return text if len(text) <= size else text[: size - 1].rstrip() + "…"

    def last_reading():
        """The last report or question of this chat with the same period, settings and names, and less than one hour. None: the sources have to be read."""
        found = []
        for path in [*cwd.glob("fabric-finops-*-snapshot.json"), cwd / READING] if m_tid else []:
            try:
                full = json.loads(path.read_text(encoding="utf-8"))
                age = (now_utc - P(full["generated_utc"])).total_seconds()
                same = (full["tool"], full["version"], full["data_mode"], full["chat"]["settings"], full["identities"], full["window_utc"]) == (
                    TOOL_NAME, TOOL_VERSION, "live", SETTINGS, "visible" if show_ids else "masked", [win0.strftime("%Y-%m-%d"), win1.strftime("%Y-%m-%d")])
                if same and 0 <= age < 3600:
                    found.append((age, full))
            except (OSError, ValueError, TypeError, KeyError):
                continue
        return min(found, key=lambda x: x[0])[1] if found else None

    def read_on(full, source):
        """When the data was read, in UTC and in the local time, and whether it is of this call (fresh) or of an earlier one of this chat (saved)."""
        when, local = P(full["generated_utc"]), ""
        try:
            from zoneinfo import ZoneInfo
            local = f" ({when.astimezone(ZoneInfo(LOCAL_TIMEZONE)):%H:%M} {LOCAL_TIMEZONE.split('/')[-1].replace('_', ' ')})"
        except Exception:
            pass  # without time zone data, only UTC
        return {"read_at": f"{when:%Y-%m-%d %H:%M} UTC{local}", "read_from": source}

    def window(full):
        end = datetime.strptime(full["window_utc"][1], "%Y-%m-%d") - timedelta(days=1)
        return {"period": full["period"], "from": full["window_utc"][0], "to": end.strftime("%Y-%m-%d"), "currency": full["currency"], **({"cost_without": full["cost_without"]} if full["cost_without"] else {})}

    def action_rows(chosen):
        owner = lambda a: None if a["owner_source"] is None else f"{a['owner']} ({a['owner_source']})" if a["owner"] else a["owner_source"]
        rows = [{"kind": a["kind"], "title": cut(a["title"], 100), "value": a["value"], "unit": f"{a['unit']}, {a['basis']}" if a["value"] else None, "owner": owner(a)} for a in chosen]
        return [{k: v for k, v in row.items() if v is not None} for row in rows]

    def overview(full, size):
        h, chat, split = full["headline"], full["chat"], full["chat"]["chargeback"]
        shown = [{"workspace": cut(r["workspace"], 60), "total": r["total"], "share_pct": r["share_pct"]} for r in (full["chargeback_by_workspace"] or [])[:min(size, 3)]]
        out = {"verdict": chat["verdict"], "summary": chat["summary"], **({"cost_note": full["cost_note"]} if full["cost_note"] else {}),
               "headline": {"cost": h["total_cost"], "on_without_use": h["on_without_use"], "hours_on": h["on_hours"], "time_on_pct": h["uptime_pct"], "used_while_on_pct": h["utilization_pct_while_on"],
                            "price_per_hour_on": h["hourly_cost_when_on"], "possible_saving_per_month": h["monthly_saving_identified"]},
               "saving_basis": chat["saving_basis"], "top_actions": action_rows([a for a in full["actions"] if a["basis"] != "alternative"][:min(size, 3)]), "actions_total": len(full["actions"])}
        if split:
            out["chargeback"] = {"top": shown, "other_workspaces": round(split["workspaces"] - sum(r["total"] for r in shown), 2), "not_allocated": round(split["total"] - split["workspaces"], 2), "total": split["total"]}
        else:
            out["cost_unavailable_reason"] = full["cost_unavailable_reason"]
        out["reading"] = "Savings are estimates and overlap: never add them up. The chargeback is a model, not an invoice." + chat["caution"]
        return out

    def rows_answer(rows, not_read="", **extra):
        """`not_read` explains why there are no rows: the source was not read, which is not the same as zero."""
        if not_read:
            return dict(extra, not_read=not_read, rows=[], rows_total=None)
        return dict(extra, rows=rows[:max_rows], rows_shown=min(len(rows), max_rows), rows_total=len(rows))

    def view_answer(full, name):
        chat, h, cost_why = full["chat"], full["headline"], full["cost_unavailable_reason"] or ""
        if name == "overview":
            return overview(full, max_rows)
        if name == "actions":
            return rows_answer(action_rows(full["actions"][:50]), reading="Estimates, not guarantees. They overlap: never add them up.")
        if name == "meters":
            return rows_answer([{"meter": cut(m["meter"], 60), "type": m["category"], "quantity": m["quantity"], "unit": m["unit"], "cost": m["cost"], "share_pct": m["share_pct"]} for m in full["meters"]],
                               not_read=cost_why, total_cost=h["total_cost"])
        if name == "daily":
            rows = []
            for x in reversed(full["cost_daily"]):
                row = {"date": f"{x['date'][:4]}-{x['date'][4:6]}-{x['date'][6:]}", "hours_on": x["on_hours"], "cost": x["cost"], "cu_h_billed": x["cu_h_billed"], "cu_h_used": x["cu_h_used"]}
                rows.append(dict(row, **({} if x["activity_complete"] else {"activity": "not read"}), **({} if x["settled"] else {"cost_can_change": True})))
            return rows_answer(rows, order="newest first")
        if name == "changes":
            c_ = full["change"]
            rows = [{k: v for k, v in m.items() if v is not None and k != "kind"} for m in full["capacity_changes"] or []]
            return dict({"summary": c_["summary"] if c_ else "The change cannot be explained: it needs the billed cost of the period and of the weeks before."},
                        **({"compared": {k: c_[k] for k in ("from", "to", "before_from", "before_to", "cost", "cost_before", "delta", "on_hours", "on_hours_before")}, "reasons": c_["reasons"]} if c_ else {}),
                        **rows_answer(rows, not_read="" if full["capacity_changes"] is not None else ("No Fabric capacity was found in the subscriptions that were read" if (full["sources"].get("activity_log") or {}).get("status") == "ok" else
                                                                                                                     "The Activity Log was not read completely") + ": who started, paused or resized the capacity is not known.",
                                      reading="Rows are what was different from the usual routine. No rows means that nothing was different."))
        if name == "chargeback":
            if cost_why:
                return rows_answer([], not_read=cost_why)
            split = chat["chargeback"]
            rows = [{"workspace": cut(r["workspace"], 60), "direct": r["direct"], "unused_share": r["idle_share"], "total": r["total"], "share_pct": r["share_pct"], "operations": r["operations"], "spark_h": r["spark_hours"]}
                    for r in full["chargeback_by_workspace"] or []]
            return rows_answer(rows, total_cost=split["total"], workspaces_total=split["workspaces"], not_allocated={cut(n, 70): v for n, v in list(full["chargeback_not_assignable"].items())[:10]},
                               workspaces_without_cost=split["workspaces_without_cost"], workspaces_not_on_a_paid_capacity=split["not_paid"], reading="A model, not an invoice. Workspaces plus not allocated add up to the total." + ("" if len(rows) <= max_rows else " Not all workspaces are listed.") + chat["caution"])
        if name == "capacity":
            return {"main_capacity": full["focus_capacity"], "hours_on": h["on_hours"], "time_on_pct": h["uptime_pct"], "pause_basis": chat["pause_basis"],
                    "pause_options": [{"pause_utc": f"{w['pause_hour_utc']:02d}:00", "hours_avoided": w["hours_saved"], "saving_per_month": w["saving_per_month"], "days_with_activity_affected": w["days_with_work_cut"]} for w in full["pause_whatif"]],
                    "possible_saving_per_month": h["monthly_saving_identified"], "reservation": full["reservation"], "size_options": full["size_scenarios"], "reading": "Pause options replace each other. Check short peaks before any change of size."}
        if name == "people":
            p_ = full["people_with_access"]
            return rows_answer([{"identity": x["identity"], "kind": "person" if x["kind"] == "user" else "app", "operations": x["operations"], "active_days": x["active_days"], "spark_h": x["spark_hours"], "workspaces": [cut(w, 40) for w in x["workspaces"][:2]]} for x in full["top_identities"] or []],
                               not_read="" if full["top_identities"] is not None else "The Fabric activity was not read: who uses Fabric is not known.", people_with_access=p_["total"], without_recorded_activity=p_["without_activity"], activity_not_known=p_["activity_not_known"],
                               without_activity_basis=p_["without_activity_basis"], new_accounts=p_["new"])
        if name == "groups":
            return rows_answer([{"group": g["group"], "members": g["members"], "active": g["active_members"], "operations": g["member_operations"], "cost_of_its_use": g.get("member_cost_note", g["member_cost"]), "cost_of_what_it_can_open": g.get("cost_of_accessible_resources_note", g["cost_of_accessible_resources"]),
                                 **({"spark_not_read_in": count(g["workspaces_without_spark_data"], "workspace")} if g["workspaces_without_spark_data"] else {}),
                                 "scope": [cut(f"{r['workspace']} ({r['role']})", 50) for r in g["roles"][:3]] + [cut(f"{i['item']} ({i['permission']})", 50) for i in g["items"][:2]]} for g in full["access_by_group"] or []],
                               not_read="" if full["access_by_group"] is not None else "The access lists were not read: the groups with access are not known.",
                               members_read=full["people_with_access"]["group_membership"], reading="A person can belong to several groups: never add groups up.")
        if name == "items":
            return rows_answer([{"item": cut(i["item"], 60), "type": i["type"], "workspace": cut(i["workspace"], 40), "operations": i["operations"], "identities": i["identities"]} for i in full["top_items"] or []],
                               not_read="" if full["top_items"] is not None else "The Fabric activity was not read: the most used items are not known.",
                               spark=None if full["spark_notebooks"] is None else [{"notebook": cut(n["notebook"], 50), "workspace": cut(n["workspace"], 40), "sessions": n["sessions"], "failed": n["failed"], "hours": n["hours"], "cost": n.get("cost_note", n["cost"])} for n in full["spark_notebooks"][:max_rows]])
        if name == "governance":
            listed = lambda key, text: None if full[key] is None else [text(r) for r in full[key][:max_rows]]
            return {"capacities": listed("capacities", lambda c: {"name": cut(c["name"], 40), "sku": c["sku"], "state": c["state"], "workspaces": c["workspaces"], "finding": c["finding"], "tags": c["tags"]}),
                    "failed_refreshes": listed("failed_refreshes", lambda r: cut(f"{r['item']} ({r['workspace']}), {r['last'] or 'date not known'}", 90)),
                    "stale_refreshes": listed("stale_refreshes", lambda r: cut(f"{r['item']} ({r['workspace']}), {r['days']} days", 90)),
                    "paid_workspaces_without_recorded_activity": listed("idle_workspaces_on_paid_capacity", lambda n: cut(n, 50)), "absence_basis": full["people_with_access"]["without_activity_basis"],
                    "items_unchanged_90_days": full["items_unchanged_90_days"], "onelake": chat["onelake"], "tenant_settings": listed("tenant_settings", lambda r: f"{cut(r['setting'], 80)}: {'on' if r['enabled'] else 'off'}"),
                    "reading": "null means that the source was not read."}
        return rows_answer([{k: v for k, v in (("source", r["name"]), ("status", r["status"]), ("http", r["http"]), ("records", r["count"]), ("note", cut(r["note"], 90) or None)) if v is not None} for r in full["sources"].values()])

    def question(full, **origin):
        """The complete answer to one question. origin: when the data was read, or that it is simulated."""
        out = dict({"status": full["status"], "operation": run_mode, "data_mode": full["data_mode"], "view": view_key}, **origin, **window(full), **view_answer(full, view_key), coverage=full["chat"]["coverage"], read_only=True)
        if view_key == "actions":
            # Every action is listed; the reasons and the evidence are added in order while the answer fits.
            for row, a in zip(out["rows"], full["actions"]):
                row.update(why=cut(a["why"], 230), evidence=cut(a["evidence"], 150))
                if answer_size(out) > ANSWER_BYTES - 60:
                    del row["why"], row["evidence"]
                    out["details"] = "Reasons and evidence are given for the first actions. The report has all of them."
                    break
        return bounded(out)

    # ================================================================== 1. LIVE READ (read-only requests to approved hosts)
    def collect():
        """Read every source once, in parallel, and keep the status of each one."""
        T0 = time.monotonic()
        sources = {}
        late = []  # Reads that stopped because the time was over.
        sent = []  # Path of every request.

        def src(name, status, http=None, count=None, note=None, started=None):
            sources[name] = {"status": status, "http": http, "count": count, "note": note,
                             "seconds": round(time.monotonic() - (started or T0), 1)}

        def left():
            return READ_SECONDS - (time.monotonic() - T0)

        def no_time(margin=3):
            if left() < margin:
                late.append(margin)
                return True
            return False

        def retry_delay(headers, attempt):
            from email.utils import parsedate_to_datetime

            waits = []
            for key, value in headers.items():
                if not key.lower().endswith("retry-after"):
                    continue
                value = str(value).strip()
                if re.fullmatch(r"[0-9]+", value):
                    delay = float(value)
                else:
                    try:
                        deadline = parsedate_to_datetime(value)
                        if deadline.tzinfo is None:  # HTTP's legacy asctime format is UTC.
                            deadline = deadline.replace(tzinfo=timezone.utc)
                        delay = (deadline - datetime.now(timezone.utc)).total_seconds()
                    except (TypeError, ValueError, OverflowError):
                        return None
                waits.append(max(0.0, delay))
            return max(waits, default=4.0 * (attempt + 1))

        def req(method, url, tok, params=None, body=None, headers=None, timeout=25, retries=2):
            parsed = urlsplit(url)
            if parsed.scheme != "https" or parsed.netloc not in {
                "management.azure.com", "api.fabric.microsoft.com", "api.powerbi.com", "graph.microsoft.com",
                "onelake.dfs.fabric.microsoft.com"
            }:
                raise ValueError("Continuation outside the approved hosts")
            # Cost Management queries are read-only. Never replay a scan submission or other mutation.
            if method != "GET" and not (method == "POST" and parsed.netloc == "management.azure.com"
                                        and parsed.path.endswith("/providers/Microsoft.CostManagement/query")):
                retries = 0
            err = None
            for attempt in range(retries + 1):
                if no_time():
                    return None, None, {}
                sent.append(parsed.path)
                h = {"Authorization": "Bearer " + tok, "Accept": "application/json"}
                h.update(headers or {})
                try:
                    r = requests.request(method, url, params=params, json=body, headers=h,
                                         timeout=max(3, min(timeout, left())), allow_redirects=False)
                except requests.RequestException:
                    err = "transport error"
                    continue
                if r.status_code == 429 and attempt < retries:
                    wait = retry_delay(r.headers, attempt)
                    if wait is None or not math.isfinite(wait) or left() < wait + 3:
                        return 429, None, r.headers
                    time.sleep(wait)
                    continue
                try:
                    data = r.json()
                except ValueError:
                    data = None
                return r.status_code, data, r.headers
            return None, err or "error", {}

        def pages(url, token, field, params=None, body=None, headers=None, page_size=None, timeout=25):
            """Follow only the same collection. Of the link to the next page only the query is used, so the token never goes to another host."""
            endpoint, seen, rows = urlsplit(url), set(), []
            original = dict(params or {})
            skip = 0
            while True:
                key = (url, skip)
                if key in seen or len(seen) >= 500 or no_time():
                    return rows, None, "More pages pending: page or time limit reached"
                seen.add(key)
                st, data, _ = req("POST" if body else "GET", url, token, params=params, body=body,
                                  headers=headers, timeout=timeout)
                if st != 200 or not isinstance(data, dict):
                    detail = data if isinstance(data, dict) else {}
                    code = detail.get("errorCode") or (detail.get("error") if isinstance(detail.get("error"), dict) else {}).get("code")
                    if code in ("MissingSubscriptionRegistration", "SubscriptionNotRegistered") and "/providers/Microsoft.Fabric/" in url:
                        return rows, 200, None  # Fabric was never used in this subscription, so it has no capacity.
                    return rows, st, code if code in ("CapacityNotActive", "WorkspaceHasNoCapacityAssigned") else "Too many requests: run the report again later" if st == 429 else "Read not available"
                payload = data.get("properties") if body else data
                batch = next((payload[name] for name in field.split("|") if isinstance(payload.get(name), list)), None) if isinstance(payload, dict) else None
                if batch is None:
                    return rows, st, "Incomplete response"
                if body:
                    cols = [c.get("name") for c in payload.get("columns") or []]
                    if not cols or any(not isinstance(r, list) or len(r) != len(cols) for r in batch):
                        return rows, st, "Incomplete cost columns"
                    batch = [dict(zip(cols, row)) for row in batch]
                if not all(isinstance(r, dict) for r in batch):
                    return rows, st, "Invalid rows"
                rows.extend(batch)
                link = payload.get("continuationUri") or payload.get("@odata.nextLink") or payload.get("nextLink")
                if link:
                    after = urlsplit(link)  # Power BI gives the server of its region, with the same path.
                    if after.scheme != "https" or after.path.lower() != endpoint.path.lower():
                        return rows, None, "Continuation outside the allowed scope"
                    url, params = endpoint._replace(query=after.query).geturl(), None
                elif payload.get("continuationToken"):  # It comes already encoded.
                    url, params = endpoint._replace(query="continuationToken=" + quote(payload["continuationToken"], safe="%")).geturl(), None
                elif page_size and len(batch) == page_size:
                    skip = len(rows)
                    params = dict(original, **{"$skip": skip})
                    url = endpoint.geturl()
                elif payload.get("lastResultSet") is False:
                    return rows, st, "Next page not available"
                else:
                    return rows, st, None

        def result_status(rows, st, error):
            if not error:
                return "ok"
            if rows:
                return "partial"
            if st in (401, 403):
                return "denied"
            return "paused" if error == "CapacityNotActive" else "error"

        try:
            import requests
            from azure.identity import ClientAssertionCredential, ManagedIdentityCredential
        except Exception:  # not there yet, or installed only in part. The skill repeats the message word for word.
            raise ToolError("dependency_missing", "The agent is new and is still preparing Python. Ask again in 5 minutes.") from None

        uami = (ManagedIdentityCredential(client_id=MANAGED_IDENTITY_CLIENT_ID) if _configured(MANAGED_IDENTITY_CLIENT_ID)
                else ManagedIdentityCredential())
        ways, problems = [], []  # Ways to sign in. The first one that gets a token is used.
        if CROSS_TENANT and _configured(CROSS_TENANT_CERT_KEYVAULT_URL) and _configured(CROSS_TENANT_CERT_NAME):
            http = None
            try:
                from azure.identity import CertificateCredential
                kv_tok = uami.get_token("https://vault.azure.net/.default").token
                kv_r = requests.get(f"{CROSS_TENANT_CERT_KEYVAULT_URL.strip().rstrip('/')}/secrets/{CROSS_TENANT_CERT_NAME.strip()}?api-version=7.4",
                                    headers={"Authorization": "Bearer " + kv_tok, "Accept": "application/json"}, timeout=30, allow_redirects=False)
                http = kv_r.status_code
                ways.append(("certificate of Key Vault", CertificateCredential(tenant_id=TARGET_FABRIC_TENANT_ID, client_id=FEDERATED_APP_CLIENT_ID,
                                                                              certificate_data=kv_r.json()["value"].encode("utf-8"))))
            except Exception:
                problems.append("The certificate of Key Vault could not be read" + (f" (HTTP {http})" if http not in (None, 200) else ""))
        if CROSS_TENANT:
            ways.append(("federated credential", ClientAssertionCredential(tenant_id=TARGET_FABRIC_TENANT_ID, client_id=FEDERATED_APP_CLIENT_ID,
                                                                           func=lambda: uami.get_token("api://AzureADTokenExchange/.default").token)))
        for way, cred in ways or [("", uami)]:
            tokens, refused = {}, {}
            for key, scope in (("fab", "https://api.fabric.microsoft.com/.default"),
                               ("pbi", "https://analysis.windows.net/powerbi/api/.default"),
                               ("arm", "https://management.azure.com/.default"),
                               ("sto", "https://storage.azure.com/.default"),
                               ("gr", "https://graph.microsoft.com/.default")):
                if (key == "sto" and not READ_ONELAKE) or (key == "gr" and not READ_GROUP_MEMBERS):
                    continue
                try:
                    tokens[key] = cred.get_token(scope).token
                except Exception as exc:
                    tokens[key] = None
                    reason = re.search(r"AADSTS\d+", str(exc))  # the code of Microsoft Entra ID says what to fix, and nothing else is shown
                    refused[key] = f" ({reason[0]})" if reason else ""
            if any(tokens.values()):
                break
            problems.append(f"The {way} was not accepted{refused['fab']}")
        for key, reason in refused.items():
            src("token_" + key, "error", note="Could not get the read credential" + reason)
        if CROSS_TENANT:
            signed = any(tokens.values())
            src("cross_tenant_auth", "ok" if signed else "error", note=". ".join([f"Signed in with the {way}" if signed else "No way to sign in worked"] + problems))

        raw = {"generated_utc": ref_iso, "period_days": days_n, "auth_mode": AUTH_MODE, "read_from": read_period["from"]}
        own_capacity = {}  # Capacity of each workspace that the identity can open: without one, it has no Spark.

        def c_capacities():
            t = time.monotonic()
            caps, st, err = pages(f"{PBI_API}/admin/capacities", tokens["pbi"], "value")
            raw["pbi_capacities"] = [{"id": (c.get("id") or "").lower(), "name": c.get("displayName"), "sku": c.get("sku"),
                                      "state": c.get("state"), "region": c.get("region"), "admins": len(c.get("admins") or [])}
                                     for c in caps]
            src("capacities", result_status(caps, st, err), st, len(caps), err, t)

        def c_workspaces():
            t = time.monotonic()
            rows, st, err = pages(f"{FABRIC_API}/admin/workspaces", tokens["fab"], "workspaces")
            out = [{"id": (w.get("id") or "").lower(), "name": w.get("name"), "type": w.get("type"),
                    "state": w.get("state"), "capacity_id": (w.get("capacityId") or "").lower()} for w in rows]
            raw["workspaces"] = out
            src("workspaces", result_status(rows, st, err), st, len(out), err, t)
            return out

        def discover_scope():
            # Only the current identity's non-admin listing can authorize scoped reads.
            t = time.monotonic()
            if not tokens.get("fab"):
                src("workspace_discovery", "error", note="Fabric credential not available", started=t)
                return
            try:
                rows, st, err = pages(f"{FABRIC_API}/workspaces", tokens["fab"], "value", timeout=15)
            except (ValueError, TypeError, AttributeError):
                src("workspace_discovery", "error", note="Invalid discovery response", started=t)
                return
            ids = set()
            for row in rows:
                wid = row.get("id")
                if not isinstance(wid, str) or not guid.fullmatch(wid):
                    err = "Invalid workspace ID"
                    break
                ids.add(wid.lower())
                own_capacity[wid.lower()] = (row.get("capacityId") or "").lower()
            if err:
                src("workspace_discovery", result_status(ids, st, True), st, len(ids),
                    "The list of workspaces is incomplete, so none is read in detail", t)
            elif not ids:
                src("workspace_discovery", "pending", st, 0, "The agent identity cannot open any workspace yet.", t)
            else:
                allowed.update(ids)
                src("workspace_discovery", "ok", st, len(ids), started=t)

        def c_items():
            t = time.monotonic()
            rows, st, err = pages(f"{FABRIC_API}/admin/items", tokens["fab"], "itemEntities")
            out = []
            for i in rows:
                cp = i.get("creatorPrincipal") or {}
                out.append({"id": (i.get("id") or "").lower(), "type": i.get("type"), "name": i.get("name"),
                            "state": i.get("state"), "updated": i.get("lastUpdatedDate"),
                            "ws": (i.get("workspaceId") or "").lower(), "cap": (i.get("capacityId") or "").lower(),
                            "creator_id": (cp.get("id") or "").lower(), "creator_name": cp.get("displayName"),
                            "creator_upn": (cp.get("userDetails") or {}).get("userPrincipalName"),
                            "creator_type": cp.get("type")})
            raw["items"] = out
            src("items", result_status(rows, st, err), st, len(out), err, t)
            return out

        def c_activity():
            t = time.monotonic()
            res, limited = {}, []

            def one_day(key):
                if limited:
                    return key, None, [], "Not asked"
                day = f"{key[:4]}-{key[4:6]}-{key[6:]}"
                url = (f"{PBI_API}/admin/activityevents?startDateTime='{day}T00:00:00.000Z'&endDateTime='{day}T23:59:59.999Z'")
                rows, st, err = pages(url, tokens["pbi"], "activityEventEntities", timeout=30)
                if st == 429:
                    limited.append(key)
                evs = []
                for e in rows:
                    when = P(e.get("CreationTime"))
                    if not when or when.strftime("%Y%m%d") != key:
                        continue
                    evs.append({
                        "t": e.get("CreationTime"), "u": e.get("UserId") or e.get("UserKey") or "",
                        "a": e.get("Activity") or e.get("Operation") or "",
                        "ws": e.get("WorkSpaceName") or e.get("WorkspaceName") or "",
                        "wsid": (e.get("WorkspaceId") or "").lower(),
                        "it": (e.get("ItemName") or e.get("ArtifactName") or e.get("ObjectDisplayName") or e.get("DatasetName")
                               or e.get("ReportName") or e.get("DashboardName") or ""),
                        "itt": e.get("ArtifactKind") or e.get("ItemType") or e.get("ObjectType") or "",
                        "ua": (e.get("UserAgent") or "")[:80],
                        "cap": (e.get("CapacityId") or "").lower(), "capn": e.get("CapacityName") or "",
                    })
                return key, st, evs, err

            # This API accepts 200 requests an hour, and a day only counts with all of its pages: the newest days go first, and only a few at a time.
            with ThreadPoolExecutor(max_workers=4) as ex:
                for day, st, evs, err in ex.map(one_day, reversed(activity_dates)):
                    res[day] = (st, evs, err)
            events, complete_dates, last_st = [], [], None
            for day in sorted(res):
                st, evs, err = res[day]
                last_st = st if st != 200 else last_st
                if not err:
                    complete_dates.append(day)
                events.extend(evs)
            raw["events"] = events
            ok_days = len(complete_dates)
            raw["activity_dates_ok"] = complete_dates
            raw["activity_days_requested"] = len(activity_dates)
            coverage = "ok" if ok_days == len(activity_dates) else ("partial" if ok_days or events else result_status([], last_st, True))
            raw["activity_requests"] = sent.count(urlsplit(f"{PBI_API}/admin/activityevents").path)
            src("activity", coverage, 429 if limited else last_st or (200 if ok_days else None), len(events),
                note=f"{ok_days}/{len(activity_dates)} days read" + (" · the limit of 200 requests an hour was reached" if limited else "") + f" · {count(raw['activity_requests'], 'request')}"
                     + (" · Fabric keeps 27 closed days" if len(activity_dates) < days_n else ""), started=t)

        def c_refreshables():
            t = time.monotonic()
            rows, st, err = pages(f"{PBI_API}/admin/capacities/refreshables", tokens["pbi"], "value",
                                  params={"$top": "500", "$expand": "capacity,group"}, page_size=500, timeout=30)
            out = []
            for r in rows:
                lr = r.get("lastRefresh") or {}
                sc = r.get("refreshSchedule") or {}
                out.append({"id": r.get("id"), "name": r.get("name"), "kind": r.get("kind"),
                            "ws": (r.get("group") or {}).get("name"), "wsid": ((r.get("group") or {}).get("id") or "").lower(),
                            "cap": (r.get("capacity") or {}).get("displayName"), "sku": (r.get("capacity") or {}).get("sku"),
                            "last_type": lr.get("refreshType"), "last_start": lr.get("startTime"), "last_end": lr.get("endTime"),
                            "last_status": lr.get("status"), "last_error": bool(lr.get("serviceExceptionJson")),
                            "sched_enabled": bool(sc.get("enabled")), "sched_days": sc.get("days") or [], "sched_times": sc.get("times") or [],
                            "count": r.get("refreshCount"), "failures": r.get("refreshFailures"),
                            "avg_s": r.get("averageDuration"), "median_s": r.get("medianDuration"),
                            "per_day": r.get("refreshesPerDay")})
            raw["refreshables"] = out
            src("refreshables", result_status(rows, st, err), st, len(out), err, t)

        def c_livy(workspaces):
            t = time.monotonic()
            win = {w["id"]: w for w in workspaces}

            def one(w):
                rows, st, err = pages(f"{FABRIC_API}/workspaces/{w['id']}/spark/livySessions", tokens["fab"], "value", timeout=20)
                out = []
                for s in rows:
                    out.append({"ws": w["id"], "item": s.get("itemName"), "op": s.get("operationName"),
                                "user_id": ((s.get("submitter") or {}).get("id") or "").lower(), "state": s.get("state"),
                                "submitted": s.get("submittedDateTime"), "start": s.get("startDateTime"), "end": s.get("endDateTime"),
                                "queued_s": (s.get("queuedDuration") or {}).get("value"),
                                "running_s": (s.get("runningDuration") or {}).get("value"),
                                "cap": (s.get("capacityId") or "").lower()})
                return st, out, err

            sessions, codes, errs, unread, total = [], Counter(), Counter(), {}, len(win)
            with ThreadPoolExecutor(max_workers=8) as ex:
                for wid, (st, out, err) in zip(win, ex.map(one, win.values())):
                    if err == "WorkspaceHasNoCapacityAssigned":
                        total -= 1  # It has no Spark, so it does not count.
                        continue
                    codes[str(st)] += 1
                    if err:
                        unread[wid] = "paused" if err == "CapacityNotActive" else "error"
                        errs["on a capacity that is paused now" if err == "CapacityNotActive" else "× " + err] += 1
                    sessions.extend(out)
            raw["livy"] = sessions
            raw["livy_http"] = dict(codes)
            raw["spark_unread"] = unread
            done = total - len(unread)
            status = ("not_applicable" if not total else "ok" if done == total else "partial" if done or sessions else
                      "paused" if set(unread.values()) == {"paused"} else
                      "denied" if codes["401"] or codes["403"] else "error")
            http = next((int(x) for x in ("403", "401", "429", "404", "200") if codes[x]), None)
            src("spark", status, http, len(sessions), " · ".join([f"{done}/{total} workspaces read" if total else "No workspace on a capacity"] + [f"{n} {reason}" for reason, n in errs.items()]), t)

        def c_onelake(items):
            t = time.monotonic()
            targets = [i for i in items if i.get("type") in ("Lakehouse", "Warehouse") and i.get("ws") in allowed]

            def one(it):
                tot, files, cont, st, seen, err = 0, 0, None, None, set(), None
                while True:
                    if not guid.fullmatch(it["id"]) or cont in seen or len(seen) >= 500 or no_time():
                        err = "incomplete"
                        break
                    seen.add(cont)
                    params = {"resource": "filesystem", "recursive": "true", "directory": it["id"]}
                    if cont:
                        params["continuation"] = cont
                    st, data, headers = req("GET", f"https://onelake.dfs.fabric.microsoft.com/{it['ws']}", tokens["sto"],
                                            params=params, headers={"x-ms-version": "2023-08-03"}, timeout=20)
                    if st != 200 or not isinstance(data, dict) or not isinstance(data.get("paths"), list):
                        err = "paused" if headers.get("x-ms-error-code") == "CapacityNotActive" else "incomplete"
                        break
                    for p in data["paths"]:
                        if str(p.get("isDirectory")).lower() != "true":
                            length = str(p.get("contentLength", ""))
                            if not length.isdecimal():
                                err = "incomplete"
                                break
                            tot += int(length)
                            files += 1
                    cont = headers.get("x-ms-continuation")
                    if err or not cont:
                        break
                return {"ws": it["ws"], "item": it["name"], "item_id": it["id"], "type": it["type"], "bytes": tot,
                        "files": files, "http": st, "truncated": bool(err or cont), "err": err}

            with ThreadPoolExecutor(max_workers=8) as ex:
                out = list(ex.map(one, targets))
            raw["onelake"] = out
            okn = sum(not o["truncated"] for o in out)
            denied = sum(o["http"] in (401, 403) for o in out)
            asleep = sum(o["err"] == "paused" for o in out)
            status = ("ok" if okn and okn == len(out) and sources["items"]["status"] == "ok" else
                      "partial" if okn or any(o["http"] == 200 or o["files"] for o in out) else
                      "optional" if denied else "paused" if out and all(o["err"] == "paused" for o in out) else
                      "error" if out or sources["items"]["status"] != "ok" else "not_applicable")
            http = next((o["http"] for o in out if o["http"] != 200), 200 if out else None)
            src("onelake", status, http, okn, "Optional: it needs Contributor, or Viewer and OneLake ReadAll" if status == "optional" else
                f"{okn}/{len(out)} items read" + (f" · {denied} denied" if denied else "") + (f" · {asleep} on a capacity that is paused now" if asleep else "") + " · names and sizes only", t)

        def c_arm():
            t = time.monotonic()
            asked = {sid.strip().lower() for sid in SUBSCRIPTION_IDS}
            listed, st, err = pages(f"{ARM_API}/subscriptions", tokens["arm"], "value", params={"api-version": "2022-12-01"})
            subs = [{"id": str(s.get("subscriptionId") or "").lower(), "name": s.get("displayName") or s.get("subscriptionId"), "tags": s.get("tags") or {}}
                    for s in listed if (s.get("state") or "Enabled") in ("Enabled", "Warned", "PastDue")]
            if asked:
                known = {s["id"]: s for s in subs}
                subs = [known.get(sid) or {"id": sid, "name": sid, "tags": None} for sid in sorted(asked)]
            raw["subscriptions"] = subs
            none = "The agent identity cannot read any subscription yet: it needs Reader and Cost Management Reader"
            src("subscriptions", "pending" if not subs and not err else result_status(subs, st, err), st, len(subs), err or (None if subs else none), t)
            caps, rows, logs = [], [], []
            notes = {}
            statuses = {"arm": {}, "cost": {}, "activity_log": {}, "cost_monthly": {}, "sub_costs": {}}
            failures = {}

            def record(key, s, st, err):
                statuses[key][s["id"]] = not err
                if err:
                    failures.setdefault(key, st)
                    notes[key] = err

            def finish(key, records, expected):
                done = sum(statuses[key].values())
                code = failures.get(key, 200 if done else None)
                missing = [s["id"] for s in expected if not statuses[key].get(s["id"])]
                # Without a capacity now and without a cost of Fabric, a subscription has little to add: a problem there does not leave the report without the
                # rest of the cost. A capacity that was deleted there could be missing, and the coverage says it.
                with_fabric = {c["sub"] for c in caps} | {r["rid"].split("/")[2] for r in rows if r["rid"].startswith("/subscriptions/")}
                harmless = key != "arm" and missing and done and all(statuses["arm"].get(sid) and sid not in with_fabric for sid in missing)
                if not subs:
                    src(key, "pending" if sources["subscriptions"]["status"] == "pending" else "error", None, 0, none if not err else "The subscriptions were not read", t)
                elif not expected:
                    src(key, "ok", 200, 0, "No subscription with a Fabric capacity", t)
                elif harmless and caps:
                    src(key, "ok", 200, len(records), f"{done}/{len(expected)} subscriptions complete. The rest have no Fabric capacity now", t)
                else:
                    status = "ok" if done == len(expected) else "partial" if done or records else result_status([], code, True)
                    left = len(subs) - len(expected) if key in ("cost", "activity_log") else 0
                    src(key, status, code, len(records), f"{done}/{len(expected)} subscriptions complete. {notes.get(key) or (f'{left} without a capacity now were not asked' if left else '')}".strip(), t)

            def capacities_of(s):
                return s, pages(f"{ARM_API}/subscriptions/{s['id']}/providers/Microsoft.Fabric/capacities", tokens["arm"], "value", params={"api-version": "2023-11-01"})

            with ThreadPoolExecutor(max_workers=8) as pool:
                for s, (found, st, err_) in pool.map(capacities_of, subs):
                    record("arm", s, st, err_)
                    for c in found:
                        p = c.get("properties") or {}
                        rg = re.search(r"/resourceGroups/([^/]+)/", c.get("id") or "", re.I)
                        caps.append({"name": c.get("name"), "id": (c.get("id") or "").lower(), "sub": s["id"], "sub_name": s["name"],
                                     "rg": rg.group(1) if rg else "", "sku": (c.get("sku") or {}).get("name"), "location": c.get("location"),
                                     "state": p.get("state"), "admins": len((p.get("administration") or {}).get("members") or []),
                                     "tags": c.get("tags") or {}, "created": (c.get("systemData") or {}).get("createdAt")})
            finish("arm", caps, subs)
            raw["arm_capacities"] = caps
            # A capacity that was deleted in the period still has a cost, so up to ten subscriptions are asked for it. With more, only the ones
            # with a capacity now, and the report says it. Those always go first: the time is limited.
            holders = {c["sub"] for c in caps}
            billed = sorted((s for s in subs if asked or len(subs) <= 10 or s["id"] in holders), key=lambda s: s["id"] not in holders)

            def tags_of(place):
                sid, rg = place
                st, data, _ = req("GET", f"{ARM_API}/subscriptions/{sid}/resourcegroups/{quote(rg, safe='')}", tokens["arm"], params={"api-version": "2021-04-01"}, timeout=15)
                return place, st, (data.get("tags") or {}) if st == 200 and isinstance(data, dict) else None

            def log_of(s):
                # Until now, and not only until the last closed day: a start of today says that the capacity was paused before it.
                flt = f"eventTimestamp ge '{read_period['from']}' and eventTimestamp le '{ref_iso}' and resourceProvider eq 'Microsoft.Fabric'"
                return pages(f"{ARM_API}/subscriptions/{s['id']}/providers/Microsoft.Insights/eventtypes/management/values", tokens["arm"], "value",
                             params={"api-version": "2015-04-01", "$filter": flt}, timeout=30)

            places = sorted({(c["sub"], c["rg"].lower()) for c in caps if c["rg"]})
            with ThreadPoolExecutor(max_workers=8) as pool:
                tag_reads, log_reads = pool.map(tags_of, places), zip(billed, pool.map(log_of, billed))
                raw["group_tags"] = [{"sub": place[0], "rg": place[1], "tags": tags} for place, _, tags in tag_reads]
                for s, (activity, st, err_) in log_reads:
                    record("activity_log", s, st, err_)
                    for e in activity:
                        when = P(e.get("eventTimestamp"))
                        if not when or when < read0:
                            continue
                        logs.append({"t": e.get("eventTimestamp"), "op": (e.get("operationName") or {}).get("value") or "",
                                     "status": (e.get("status") or {}).get("value") or "", "rid": (e.get("resourceId") or "").lower(),
                                     "caller": e.get("caller") or ""})
            raw["activity_log"] = logs

            only_fabric = {"dimensions": {"name": "ResourceType", "operator": "In", "values": ["microsoft.fabric/capacities"]}}
            total = {"cost": {"name": "Cost", "function": "Sum"}}
            by = lambda *names: [{"type": "Dimension", "name": name} for name in names]
            # The daily cost of every subscription goes first: the rest is context.
            queries = (("cost", read_period, {"granularity": "Daily", "aggregation": dict(total, qty={"name": "UsageQuantity", "function": "Sum"}),
                                              "grouping": by("ResourceId", "Meter"), "filter": only_fabric}),
                       ("cost_monthly", history_period, {"granularity": "Monthly", "aggregation": total, "grouping": by("ResourceId"), "filter": only_fabric}),
                       ("sub_costs", cost_period, {"granularity": "None", "aggregation": total, "grouping": by("ServiceName", "ResourceId")}))
            extra_rows = {"cost_monthly": [], "sub_costs": []}
            first_query, places = True, billed
            for key, window, dataset in queries:
                if key != "cost":  # the context is only read where Fabric has a cost or a capacity
                    places = [s for s in billed if s["id"] in holders or any(f"/subscriptions/{s['id']}/" in r["rid"] for r in rows)]
                for s in places:
                    if no_time():
                        notes.setdefault(key, "Time limit reached; some subscriptions are pending")
                        break
                    if not first_query and left() > 5:
                        time.sleep(1.5)  # Cost Management limits how often it is asked.
                    first_query = False
                    found, st, err_ = pages(f"{ARM_API}/subscriptions/{s['id']}/providers/Microsoft.CostManagement/query?api-version=2023-11-01", tokens["arm"], "rows",
                                            body={"type": "ActualCost", "timeframe": "Custom", "timePeriod": window, "dataset": dataset}, timeout=40)
                    if not err_ and any(type(r.get("Cost")) not in (int, float) for r in found):
                        err_ = "Some rows have no cost"
                    record(key, s, st, err_)
                    for r in found:
                        rid, cost, currency = (r.get("ResourceId") or "").lower(), float(r.get("Cost") or 0), r.get("Currency")
                        if key != "cost":
                            extra_rows[key].append({"month": str(r.get("BillingMonth") or "")[:7], "service": r.get("ServiceName") or "", "rid": rid,
                                                    "cost": cost, "currency": currency, "sub": s["id"]})
                        elif str(r.get("UsageDate")) in read_days:
                            rows.append({"date": str(r.get("UsageDate")), "rid": rid, "meter": r.get("Meter") or "", "cost": cost,
                                         "qty": float(r.get("UsageQuantity") or 0), "currency": currency})
            raw["cost_rows"] = rows
            finish("activity_log", logs, billed)
            finish("cost", rows, billed)
            raw["subs_without_cost"] = len(subs) - sum(statuses["cost"].values())
            raw.update(extra_rows)
            for key in ("cost_monthly", "sub_costs"):
                finish(key, extra_rows[key], places)
            # Public Azure prices for the regions of the capacities (no identity needed).
            t2 = time.monotonic()
            prices = []
            regions = sorted({c["location"].replace(" ", "").lower() for c in caps if c.get("location")})
            completed = 0
            for region in regions:
                url = "https://prices.azure.com/api/retail/prices"
                params = {"$filter": f"serviceName eq 'Microsoft Fabric' and armRegionName eq '{region}'",
                          "currencyCode": next((row["currency"] for row in rows if row.get("currency")), "USD")}
                seen = set()
                while url and url not in seen and len(seen) < 500 and not no_time():
                    parsed = urlsplit(url)
                    if parsed.scheme != "https" or parsed.netloc != "prices.azure.com" or parsed.path != "/api/retail/prices":
                        break
                    seen.add(url)
                    try:
                        r = requests.get(url, params=params, timeout=max(3, min(20, left())), allow_redirects=False)
                        d = r.json() if r.status_code == 200 else {}
                        if not isinstance(d.get("Items"), list):
                            break
                    except Exception:
                        break
                    for p in d.get("Items", []) or []:
                        prices.append({"region": region, "meter": p.get("meterName"), "product": p.get("productName"), "type": p.get("type"),
                                       "term": p.get("reservationTerm"), "price": p.get("unitPrice"), "unit": p.get("unitOfMeasure"),
                                       "currency": p.get("currencyCode")})
                    url, params = d.get("NextPageLink"), None
                    if not url:
                        completed += 1
                        break
            raw["prices"] = prices
            src("prices", "not_applicable" if not regions else "ok" if prices and completed == len(regions) else "partial" if prices else "error",
                200 if prices else None, len(prices), f"{completed}/{len(regions)} regions complete" if regions else "No capacity to look for", t2)

        def c_tenant_settings():
            t = time.monotonic()
            ts, st, err = pages(f"{FABRIC_API}/admin/tenantsettings", tokens["fab"], "tenantSettings|value")  # the service uses the first name, and its documentation the second one
            raw["tenant_settings"] = [{"name": s.get("settingName"), "title": s.get("title"), "enabled": bool(s.get("enabled")),
                                       "group": s.get("tenantSettingGroup"), "groups": [g.get("name") for g in s.get("enabledSecurityGroups") or []],
                                       "excluded": len(s.get("excludedSecurityGroups") or [])} for s in ts]
            src("tenant_settings", result_status(ts, st, err), st, len(ts), err, t)

        def _acc_row(wid, iid, iname, itype, u, right):
            return {"ws": wid, "item_id": iid, "item": iname, "item_type": itype, "ptype": u.get("principalType") or "",
                    "name": u.get("displayName") or "", "email": (u.get("emailAddress") or "").lower(),
                    "gid": (u.get("graphId") or u.get("identifier") or "").lower(), "right": right or ""}

        def c_access():
            # Who can use what: workspace roles (Power BI admin API) and item permissions (admin scanner API), read-only.
            t = time.monotonic()
            wsl, st, err = pages(f"{PBI_API}/admin/groups", tokens["pbi"], "value",
                                 params={"$top": 5000, "$expand": "users", "$filter": "type eq 'Workspace' and state eq 'Active'"},
                                 page_size=5000, timeout=40)
            wsl = [w for w in wsl if w.get("id") and (discovering or w["id"].lower() in allowed)]
            on_paid = {w["id"].lower(): bool(w.get("isOnDedicatedCapacity")) for w in wsl}
            ids = sorted(on_paid, key=lambda wid: (not on_paid[wid], wid))  # The scan takes time: the workspaces on a capacity go first.
            expected = len(ids) if discovering else len(allowed)
            if not err and (not ids or len(ids) != expected or any(not isinstance(w.get("users"), list) for w in wsl)):
                err = "Some workspaces or their roles are missing"
            acc = []
            for w in wsl:
                wid = (w.get("id") or "").lower()
                for u in w.get("users") or []:
                    acc.append(_acc_row(wid, None, None, None, u, u.get("groupUserAccessRight")))
            src("access_workspaces", result_status(wsl, st, err), st, len(acc),
                f"{len(ids)}/{expected} workspaces read. {err or ''}".strip(), t)
            t2 = time.monotonic()
            n_art, done, scan_err = 0, 0, None
            scan_http = None
            for i in range(0, len(ids), 100):
                if no_time(25):
                    scan_err = "Scan time limit reached"
                    break
                st1, s, _ = req("POST", f"{PBI_API}/admin/workspaces/getInfo", tokens["pbi"],
                                params={"lineage": "false", "datasourceDetails": "false", "datasetSchema": "false",
                                        "datasetExpressions": "false", "getArtifactUsers": "true"},
                                body={"workspaces": ids[i:i + 100]}, timeout=30)
                scan_http = st1
                if st1 not in (200, 202) or not isinstance(s, dict) or not re.fullmatch(r"[\w-]+", s.get("id") or ""):
                    scan_err = f"getInfo HTTP {st1}"
                    break
                ok = False
                for _ in range(25):
                    if no_time(15):
                        break
                    time.sleep(2)
                    st2, s2, _ = req("GET", f"{PBI_API}/admin/workspaces/scanStatus/{s['id']}", tokens["pbi"], timeout=15)
                    scan_http = st2
                    if st2 != 200:
                        break
                    status = (s2 or {}).get("status") if isinstance(s2, dict) else None
                    if status in ("Succeeded", "Failed"):
                        ok = status == "Succeeded"
                        break
                if not ok:
                    scan_err = "Scan not finished"
                    break
                st3, res, _ = req("GET", f"{PBI_API}/admin/workspaces/scanResult/{s['id']}", tokens["pbi"], timeout=40)
                scan_http = st3
                if st3 != 200 or not isinstance(res, dict):
                    scan_err = f"scanResult HTTP {st3}"
                    break
                batch = set(ids[i:i + 100])
                scanned = set()
                for w in res.get("workspaces") or []:
                    wid = (w.get("id") or "").lower()
                    if wid not in batch or w.get("error") or w.get("scanError"):
                        continue
                    scanned.add(wid)
                    for kind, arts in w.items():
                        if kind == "users" or not isinstance(arts, list):
                            continue
                        for a in arts:
                            if not isinstance(a, dict) or not a.get("users"):
                                continue
                            n_art += 1
                            iid, iname = a.get("id") or a.get("objectId"), a.get("name") or a.get("displayName")  # dataflows have objectId, and dashboards displayName
                            for u in a["users"]:
                                right = next((v for k2, v in u.items() if k2.endswith("UserAccessRight")), "")
                                if iid and iname:
                                    acc.append(_acc_row(wid, iid.lower(), iname, a.get("type") or kind, u, right))
                                else:
                                    scan_err = "Incomplete item"
                done += len(scanned)
                if scanned != batch or res.get("continuationUri") or res.get("continuationToken"):
                    scan_err = "Incomplete scan result"
            if not ids or done != expected or err:
                scan_err = scan_err or "Incomplete access inventory"
            src("access_items", result_status(done, scan_http, scan_err), scan_http, n_art,
                note=f"{done}/{expected} workspaces scanned" + (f" · {scan_err}" if scan_err else ""), started=t2)
            acc = [r for r in acc if r["right"].lower() not in ("", "none", "removed")]
            raw["access"] = acc
            # Optional: group members (GroupMember.Read.All and User.Read.All application permissions of Microsoft Graph).
            t3 = time.monotonic()
            if not READ_GROUP_MEMBERS or not tokens.get("gr"):
                return
            gids = sorted({r["gid"] for r in acc if r["ptype"] == "Group"})
            members, issues = {}, Counter()
            for gid in gids:
                if no_time():
                    issues["time limit"] += len(gids) - len(members) - sum(issues.values())
                    break
                if not guid.fullmatch(gid):
                    issues["ID not available"] += 1
                    continue
                url = (f"https://graph.microsoft.com/v1.0/groups/{gid}/transitiveMembers/microsoft.graph.user"
                       f"?$select=id,userPrincipalName,createdDateTime{',displayName' if show_ids else ''}&$count=true&$top=999")
                users, gst, failure = pages(url, tokens["gr"], "value", headers={"ConsistencyLevel": "eventual"}, timeout=20)
                if gst in (401, 403) and not members:
                    issues[gst] += len(gids)
                    break  # Without the permission, every group gives the same answer.
                if failure or any(not u.get("userPrincipalName") for u in users):
                    issues[gst if gst and gst != 200 else failure or "unidentified users"] += 1
                    continue
                members[gid] = [{"id": (u.get("id") or "").lower(), "upn": u["userPrincipalName"].lower(), "name": u.get("displayName") or "",
                                 "created": u.get("createdDateTime")} for u in users]
            raw["group_members"] = members
            if scan_err:
                issues["incomplete access list"] += 1
            code = next((k for k in issues if isinstance(k, int)), 200 if members else None)
            status = ("ok" if not issues else "optional" if code in (401, 403) and not members else "partial" if members or issues[400] or scan_err else "error")
            if status == "optional":
                src("group_members", status, code, 0, "Optional: it needs GroupMember.Read.All and User.Read.All in Microsoft Graph", t3)
                return
            notes = [f"{len(members)}/{len(gids)} groups complete"]
            for cause, count in issues.items():
                label = ("HTTP 400: the group is not visible yet or the request is not valid; try again after propagation"
                         if cause == 400 else f"HTTP {cause}" if isinstance(cause, int) else cause)
                notes.append(f"{label} ({count})")
            src("group_members", status, code, sum(map(len, members.values())), " · ".join(notes), t3)

        def scope_ready():
            if discovery is None:
                return True
            discovery.result()
            return bool(allowed)

        def chain_workspace_livy():
            inventory = {w["id"]: w["capacity_id"] for w in c_workspaces()}
            if scope_ready():  # The inventory can still have the capacity that a workspace had before: it is only for the ones that the identity does not list.
                c_livy([{"id": wid} for wid in sorted(allowed) if own_capacity.get(wid, inventory.get(wid, "not known"))])

        def chain_items_onelake():
            its = c_items()
            if READ_ONELAKE and tokens.get("sto") and scope_ready():
                c_onelake(its)

        for key, enabled in (("group_members", READ_GROUP_MEMBERS), ("onelake", READ_ONELAKE)):
            if not enabled:
                src(key, "disabled", note="Turned off in the configuration of the tool")
        jobs = (("pbi", c_activity, ("activity",)), ("fab", chain_workspace_livy, ("workspaces", "spark")),
                ("fab", chain_items_onelake, ("items", "onelake")),
                ("arm", c_arm, ("subscriptions", "arm", "cost", "activity_log", "cost_monthly", "sub_costs", "prices")),
                ("pbi", c_capacities, ("capacities",)), ("pbi", c_refreshables, ("refreshables",)),
                ("fab", c_tenant_settings, ("tenant_settings",)),
                ("pbi", c_access, ("access_workspaces", "access_items", "group_members")))
        with ThreadPoolExecutor(max_workers=8) as ex:
            discovery = ex.submit(discover_scope) if discovering else None
            futures = [(ex.submit(fn) if tokens.get(key) else None, keys) for key, fn, keys in jobs]
            if discovery is not None:
                futures.append((discovery, ("workspace_discovery",)))
            for future, keys in futures:
                failed = future is not None and future.exception() is not None
                for key in keys:
                    if key not in sources:
                        src(key, "error", note="Read interrupted" if failed else "Credential or previous source not available")
        if late:
            src("budget", "partial", note=f"The {READ_SECONDS} seconds to read the data were not enough")
        raw["scope"] = sorted(allowed)
        raw["sources"] = sources
        raw["collect_seconds"] = round(time.monotonic() - T0, 1)
        return raw

    # ================================================================== 2. SIMULATED DATA (operation=self_test)
    def simulate():
        """A fictional company with the same shape as a live read: without network, and with the same figures until the next 18th."""
        from random import Random

        price, storage_price, cur = 0.22, 0.0245, "USD"

        def gid(n):
            return f"00000000-0000-0000-0000-{n:012d}"

        def dice(day, stream):
            return Random(day.toordinal() * 100 + stream).random

        def stamp_of(t):
            return t.strftime("%Y-%m-%dT%H:%M:%SZ")

        def at(day, hour):
            return day + timedelta(seconds=round(hour * 3600))

        sub, main_cap, dev_cap, trial_cap = gid(2), gid(3), gid(4), gid(5)
        # The main capacity grew from F32 to F64 some weeks ago, on a working day.
        resized = last_day - timedelta(days=38)
        resized -= timedelta(days=max(0, resized.weekday() - 4))
        resized_hour = 9.67
        prefix = f"/subscriptions/{sub}/resourcegroups/rg-fabric-prod/providers/microsoft.fabric/capacities/"
        main_rid, dev_rid = prefix + "fabprodweu", prefix + "fabdevweu"
        pause_job, pipeline_app = gid(31), gid(32)
        ws = {"sales": (11, "Sales Analytics", main_cap), "finance": (12, "Finance Reporting", main_cap),
              "mkt": (13, "Marketing Insights", main_cap), "supply": (14, "Supply Chain", main_cap),
              "data": (15, "Data Platform", main_cap), "lab": (16, "Data Science Sandbox", trial_cap),
              "old": (17, "Legacy Reports", main_cap), "metrics": (18, "Microsoft Fabric Capacity Metrics", "")}
        # Workspace, type, name, days since the last change and, for OneLake items, GiB and files.
        catalog = [
            ("sales", "Report", "Sales performance", 6), ("sales", "Report", "Pipeline review", 12), ("sales", "SemanticModel", "Sales model", 3),
            ("sales", "Warehouse", "SalesWarehouse", 2, 640, 5210), ("sales", "Lakehouse", "SalesLakehouse", 2, 910, 18420),
            ("sales", "Notebook", "Prepare sales orders", 9), ("sales", "DataPipeline", "Load sales orders", 21), ("sales", "DataAgent", "Sales assistant", 15),
            ("finance", "Report", "Monthly close", 4), ("finance", "Report", "Budget versus actual", 17), ("finance", "SemanticModel", "Finance model", 5),
            ("finance", "Warehouse", "FinanceWarehouse", 3, 320, 2940), ("finance", "Dataflow", "Cost center mapping", 44), ("finance", "Notebook", "Reconcile ledgers", 11),
            ("mkt", "Report", "Campaign performance", 8), ("mkt", "Report", "Customer segments", 26), ("mkt", "SemanticModel", "Marketing model", 7),
            ("mkt", "Lakehouse", "MarketingLakehouse", 2, 760, 15380), ("mkt", "Notebook", "Score customers", 13), ("mkt", "DataAgent", "Marketing assistant", 10),
            ("supply", "Report", "Stock and deliveries", 5), ("supply", "Report", "Delivery planning", 19), ("supply", "SemanticModel", "Supply model", 6),
            ("supply", "Eventhouse", "SupplyEventhouse", 4), ("supply", "Eventstream", "Delivery events", 33), ("supply", "Lakehouse", "SupplyLakehouse", 3, 540, 9760),
            ("supply", "DataPipeline", "Load deliveries", 28),
            ("data", "Lakehouse", "BronzeLakehouse", 1, 1480, 41250), ("data", "Lakehouse", "SilverLakehouse", 1, 820, 22600), ("data", "Warehouse", "GoldWarehouse", 2, 410, 3870),
            ("data", "Notebook", "Ingest CRM data", 16), ("data", "Notebook", "Build customer dimension", 18), ("data", "Notebook", "Data quality checks", 35),
            ("data", "Notebook", "Explore tables", 8), ("data", "SparkJobDefinition", "Compact tables", 61), ("data", "DataPipeline", "Morning ingestion", 23),
            ("data", "DataPipeline", "Hourly order copy", 40), ("data", "Environment", "Spark runtime", 72),
            ("lab", "Notebook", "Demand forecast experiment", 4), ("lab", "MLModel", "Demand model", 9), ("lab", "Lakehouse", "SandboxLakehouse", 12, 36, 610),
            ("old", "Report", "Regional indicators", 187), ("old", "Report", "Old sales dashboard", 241), ("old", "SemanticModel", "Legacy model", 187),
            ("old", "Report", "Store ranking", 310), ("old", "Dashboard", "Management dashboard", 263),
            ("metrics", "SemanticModel", "Fabric Capacity Metrics", 54), ("metrics", "Report", "Fabric Capacity Metrics", 54),
        ]
        people = {n: {"id": gid(40 + n), "upn": f"user{n:02d}@contoso.example"} for n in range(1, 29)}
        # Name, members (person numbers), roles by workspace and items shared one by one.
        teams = {
            21: ("Sales team", (1, 2, 3, 4, 5, 6, 7), {"sales": "Viewer"}, ()),
            22: ("Finance team", (8, 9, 10, 11), {"finance": "Admin"}, ()),
            23: ("Marketing team", (12, 13, 14, 15, 16, 17, 18), {"mkt": "Viewer"}, ()),
            24: ("Supply team", (19, 20, 21, 22), {"supply": "Viewer"}, ()),
            25: ("Data engineering", (23, 24, 25), {"data": "Admin", "sales": "Contributor", "finance": "Contributor",
                                                    "mkt": "Contributor", "supply": "Contributor", "lab": "Admin"}, ()),
            26: ("Business analysts", (3, 9, 26, 27), {}, (("sales", "Sales performance"), ("finance", "Budget versus actual"))),
            27: (AGENT_ACCESS_GROUP, (), {key: "Viewer" for key in ws}, ()),
        }
        # Workspace, item, activity, item type, who (person numbers or the pipeline app) and operations on a normal working day.
        habits = [
            ("sales", "Sales performance", "ViewReport", "Report", (1, 2, 3, 4, 5, 6, 26), 36), ("sales", "Pipeline review", "ViewReport", "Report", (1, 2, 5), 13),
            ("sales", "SalesWarehouse", "QueryWarehouse", "Warehouse", (3, 4, 24), 17), ("sales", "Sales assistant", "CopilotInteraction", "DataAgent", (1, 4, 6), 8),
            ("finance", "Monthly close", "ViewReport", "Report", (8, 9, 10), 15), ("finance", "Budget versus actual", "ViewReport", "Report", (8, 10, 26), 9),
            ("finance", "FinanceWarehouse", "QueryWarehouse", "Warehouse", (9, 10), 12),
            ("mkt", "Campaign performance", "ViewReport", "Report", (12, 13, 14, 15, 16, 17), 41), ("mkt", "Customer segments", "ViewReport", "Report", (12, 14, 16), 14),
            ("mkt", "Marketing assistant", "CopilotInteraction", "DataAgent", (13, 14, 15, 17), 12),
            ("supply", "Stock and deliveries", "ViewReport", "Report", (19, 20, 21), 27), ("supply", "Delivery planning", "ViewReport", "Report", (19, 21), 10),
            ("supply", "SupplyEventhouse", "QueryEventhouse", "Eventhouse", (20, 21), 14),
            ("data", "GoldWarehouse", "QueryWarehouse", "Warehouse", (23, 24), 15), ("data", "BronzeLakehouse", "OpenLakehouse", "Lakehouse", (23, 24, 25), 6),
            ("lab", "Demand forecast experiment", "OpenNotebook", "Notebook", (25,), 4),
        ]
        runs_by_app = [("sales", "Load sales orders", (6.35, 10.35, 14.35)), ("data", "Morning ingestion", (6.1,)), ("supply", "Load deliveries", (6.5, 12.5)),
                       ("data", "Hourly order copy", tuple(h + 0.25 for h in range(8, 18)))]
        # Workspace, notebook or job, how it starts, hour (UTC), minutes and person who owns it.
        jobs = [("data", "Ingest CRM data", "Notebook Scheduled Run", 6.15, 26, 23), ("data", "Build customer dimension", "Notebook Pipeline Run", 6.65, 19, 23),
                ("sales", "Prepare sales orders", "Notebook Pipeline Run", 7.0, 12, 24), ("finance", "Reconcile ledgers", "Notebook Scheduled Run", 7.25, 9, 24),
                ("mkt", "Score customers", "Notebook Scheduled Run", 13.0, 31, 25), ("data", "Explore tables", "Notebook Interactive Run", 9.6, 38, 24),
                ("data", "Compact tables", "Spark Job Scheduled Run", 17.85, 34, 23)]
        jobs += [("data", "Data quality checks", "Notebook Scheduled Run", h + 0.5, 5, 23) for h in range(8, 18)]
        hour_weight = ((6, .2), (7, 1.0), (8, 1.6), (9, 1.8), (10, 1.7), (11, 1.2), (12, .8), (13, 1.2), (14, 1.6), (15, 1.4), (16, 1.0), (17, .45), (18, .1))
        # CU-hours that each kind of work uses on a normal working day.
        load = (("Power BI Capacity Usage CU", 88), ("Spark Memory Optimized Capacity Usage CU", 66), ("Data Warehouse Capacity Usage CU", 44),
                ("Eventhouse Capacity Usage CU", 21), ("Copilot and AI Capacity Usage CU", 19), ("Data Movement Capacity Usage CU", 15),
                ("OneLake Read Operations Capacity Usage CU", 8), ("Data Orchestration Capacity Usage CU", 6), ("OneLake Write Operations Capacity Usage CU", 5))

        def working(day):
            return day.weekday() < 5 and (day.month, day.day) not in ((1, 1), (12, 25), (12, 26))

        # Two real-life surprises, in days that are already settled: a Friday when nobody paused the capacity, and a Sunday start that nobody used.
        settled = last_day - timedelta(days=SETTLE_DAYS)
        sunday = settled - timedelta(days=(settled.weekday() - 6) % 7)
        saturday = settled - timedelta(days=(settled.weekday() - 5) % 7)
        left_on = next(x for x in (saturday - timedelta(days=7 * weeks) for weeks in (1, 0, 2)) if working(x - timedelta(days=1)))  # not after a bank holiday
        workdays = [d for d in (last_day - timedelta(days=i) for i in range(days_n)) if working(d)]
        late_days = {workdays[i] for i in (2, 7) if i < len(workdays)}

        def progress(day, days):
            return max(0.0, min(1.0, (day - history_start).days / days))

        def day_plan(day):
            """Hours on (start and end, 24 = not paused that day) and resume and suspend events of the main capacity."""
            r = dice(day, 1)
            if day == left_on:
                return 0.0, 14.0, False, True
            if day == sunday:
                return 9.7, 14.0, True, True
            if not working(day):
                return None
            start = 6.0 + r() * 0.08
            end = 17.5 + 5.0 * progress(day, 270) + (r() - 0.4) * 0.3
            return (start, 24.0, True, False) if day == left_on - timedelta(days=1) else (start, end, True, True)

        def pace(day):
            """How busy the day is: Mondays more, Fridays less, and less a year ago than now."""
            return (1.12, 1.08, 1.0, 1.02, 0.82)[day.weekday()] * (0.9 + 0.2 * dice(day, 2)()) * (0.62 + 0.38 * progress(day, 300))

        def stored_gib(day):
            return 3050 + (sum(row[4] for row in catalog if len(row) > 4) - 3050) * progress(day, 360)

        def billed(day):
            """Meter, quantity and cost of one day. Billed CU-hours are hours on x CU plus a small settlement at the pause."""
            rows, plan, used = [], day_plan(day), {}
            if plan:
                hours_on = plan[1] - plan[0]
                before = hours_on if day < resized else min(max(resized_hour - plan[0], 0), hours_on) if day == resized else 0
                capacity = before * 32 + (hours_on - before) * 64
                if working(day):
                    r, busy = dice(day, 3), pace(day)
                    used = {meter: units * busy * (0.93 + 0.14 * r()) for meter, units in load}
                    total = capacity * (1.002 + 0.012 * r())
                else:
                    used = {"Eventhouse Capacity Usage CU": capacity * 0.004, "OneLake Read Operations Capacity Usage CU": capacity * 0.002}
                    total = capacity * 1.0004
                used["Compute Pool Capacity Usage CU"] = total - sum(used.values())
                rows = [(meter, round(units, 3), round(round(units, 3) * price, 4)) for meter, units in used.items()]
            gib = round(stored_gib(day) / 30.4, 3)
            return rows + [("OneLake Storage Data Stored", gib, round(gib * storage_price, 4))]

        cost_rows, months = [], defaultdict(Counter)
        day = history_start
        while day < win1:
            for meter, quantity, cost in billed(day):
                months[day.strftime("%Y-%m")][main_rid] += cost
                if day >= read0:
                    cost_rows.append({"date": day.strftime("%Y%m%d"), "rid": main_rid, "meter": meter, "cost": cost, "qty": quantity, "currency": cur})
            if working(day) and day < win1 - timedelta(days=100):
                months[day.strftime("%Y-%m")][dev_rid] += round(8 * 10.5 * price, 4)
            day += timedelta(days=1)

        events, sessions, power = [], [], []

        def log(t, who, activity, key, item, kind, agent=""):
            number, name = (ws[key][0], ws[key][1]) if key in ws else (19, "Migration tests") if key else (0, "")
            events.append({"t": stamp_of(t), "u": who, "a": activity, "ws": name, "wsid": gid(number) if number else "",
                           "it": item, "itt": kind, "ua": agent})

        for day in (read0 + timedelta(days=i) for i in range((win1 - read0).days)):
            plan = day_plan(day)
            if plan:
                start, end, resumed, suspended = plan
                who = people[19]["upn"] if day == sunday else pause_job
                power += [(at(day, start), "resume", who)] if resumed else []
                power += [(at(day, end), "suspend", pause_job)] if suspended else []
            if day == resized:
                power.append((at(day, resized_hour), "write", people[23]["upn"]))
            if day == left_on - timedelta(days=9):
                power.append((at(day, 11.4), "write", people[24]["upn"]))  # Somebody changed a tag: it does not change the cost.
            if not working(day) or day < win0:
                continue
            r, busy = dice(day, 4), pace(day)
            for key, item, how, hour, minutes, owner in jobs:
                failed = item == "Score customers" and day.weekday() == 2
                begin = at(day, hour + r() * 0.08)
                seconds = round(minutes * 60 * (0.85 + 0.3 * r()) * (0.35 if failed else 1))
                sessions.append({"ws": gid(ws[key][0]), "item": item, "op": how, "user_id": people[owner]["id"], "state": "Failed" if failed else "Succeeded",
                                 "submitted": stamp_of(begin - timedelta(seconds=20)), "start": stamp_of(begin), "end": stamp_of(begin + timedelta(seconds=seconds)),
                                 "queued_s": 20, "running_s": seconds, "cap": main_cap})
            if day.strftime("%Y%m%d") not in activity_dates:
                continue  # As in a live run, the activity API does not offer these days.
            r, weights = dice(day, 5), sum(w for _, w in hour_weight)
            for key, item, activity, kind, who, normal in habits:
                who = [p for p in who if dice(day, 10 + p)() < 0.5 + 0.055 * (p * 7 % 10)] or who[:1]
                for _ in range(round(normal * busy * (0.85 + 0.3 * r()))):
                    pick, hour = r() * weights, 6
                    for hour, weight in hour_weight:
                        pick -= weight
                        if pick <= 0:
                            break
                    minute = r() * (0.75 if hour in (6, 18) else 0.99)
                    log(at(day, hour + (0.22 if hour == 6 else 0) + minute), people[who[int(r() * len(who))]]["upn"], activity, key, item, kind)
            for key, item, hours in runs_by_app:
                for hour in hours:
                    log(at(day, hour + r() * 0.03), pipeline_app, "RunPipeline", key, item, "DataPipeline")
            log(at(day, 6.7), pipeline_app, "RefreshDataflow", "finance", "Cost center mapping", "Dataflow")
            for person in (2, 9, 20):
                log(at(day, 9 + 5 * r()), people[person]["upn"], "CopilotInteraction", "", "", "Copilot")
            if day.weekday() in (1, 3):
                for _ in range(2):
                    log(at(day, 10 + 4 * r()), people[5]["upn"], "ViewReport", "deleted", "Migration check", "Report")
            for key, model in (("sales", "Sales model"), ("finance", "Finance model"), ("mkt", "Marketing model"), ("supply", "Supply model")):
                log(at(day, 6.8 + 0.3 * r()), "Power BI Service", "RefreshDataset", key, model, "Dataset")
            log(at(day, 7.9), OWN_IDENTITY_ID, "ExportActivityEvents", "", "", "", "AzureSREAgent")
            if day in late_days:
                for hour in (19.2, 19.45):
                    log(at(day, hour + 0.1 * r()), people[9]["upn"], "ViewReport", "finance", "Monthly close", "Report")

        item_id = {(key, row[2]): gid(70 + n) for n, (key, row) in enumerate(
            [(row[0], row) for row in catalog if len(row) > 4 or row[2] in ("Sales performance", "Budget versus actual")])}
        access = []

        def grant(key, item, right, **who):
            kind = next((row[1] for row in catalog if row[0] == key and row[2] == item), None)
            access.append(dict({"ws": gid(ws[key][0]), "item_id": item_id[key, item] if item else None, "item": item, "item_type": kind,
                                "ptype": "User", "name": "", "email": "", "gid": "", "right": right}, **who))

        for number, (name, _, roles, shared) in teams.items():
            for key, role in roles.items():
                grant(key, None, role, ptype="Group", name=name, gid=gid(number))
            for key, item in shared:
                grant(key, item, "Read", ptype="Group", name=name, gid=gid(number))
        for number, key, role in ((28, "old", "Viewer"), (28, "finance", "Viewer"), (23, "data", "Admin")):
            grant(key, None, role, email=people[number]["upn"], gid=people[number]["id"])
        created = {n: stamp_of(at(win1 - timedelta(days=5 if n == 17 else 400 + 9 * n), 9)) for n in people}
        last_work = workdays[0]
        refreshes = [("sales", "Sales model", "Dataset", 0, "Completed", True), ("finance", "Finance model", "Dataset", 0, "Failed", True),
                     ("mkt", "Marketing model", "Dataset", 0, "Completed", True), ("supply", "Supply model", "Dataset", 0, "Completed", True),
                     ("finance", "Cost center mapping", "Dataflow", 0, "Completed", True), ("old", "Legacy model", "Dataset", 143, "Completed", False)]
        settings = [("Users can use Copilot, AI agents and other AI experiences powered by Azure OpenAI", True, 1),
                    ("Capacities can be designated as Fabric Copilot capacities", False, 0), ("Users can create Fabric items", True, 0),
                    ("Service principals can access read-only admin APIs", True, 1), ("Show user data in the Fabric Capacity Metrics app and reports", False, 0),
                    ("Users can access a standalone, cross-item Power BI Copilot experience", True, 1), ("Publish to web", True, 1),
                    ("Guest users can access Microsoft Fabric", True, 0), ("Users can access data stored in OneLake with apps external to Fabric", True, 0)]
        other_costs = [("Virtual Machines", "rg-apps-prod", "vm-apps-prod", 124.0), ("SQL Database", "rg-apps-prod", "sql-orders", 65.2), ("Storage", "rg-apps-prod", "stappsprod01", 21.3),
                       ("Log Analytics", "rg-monitoring", "log-platform", 14.1), ("Key Vault", "rg-apps-prod", "kv-apps-prod", 0.4),
                       ("Storage", "rg-fabric-prod", "stfabriclanding", 2.1), ("Functions", "rg-fabric-prod", "func-fabric-ingest", 0.9)]
        onelake = [{"ws": gid(ws[row[0]][0]), "item_id": item_id[row[0], row[2]], "item": row[2], "type": row[1], "bytes": row[4] * 1024 ** 3,
                    "files": row[5], "http": 200, "truncated": False, "err": None} for row in catalog if len(row) > 4]
        raw = {
            "generated_utc": ref_iso, "period_days": days_n, "auth_mode": AUTH_MODE, "read_from": read_period["from"], "collect_seconds": 0.0, "scope": [gid(n) for n, _, _ in ws.values()],
            "activity_dates_ok": list(activity_dates), "activity_days_requested": len(activity_dates),
            "workspaces": [{"id": gid(n), "name": name, "type": "Workspace", "state": "Active", "capacity_id": cap} for n, name, cap in ws.values()],
            "pbi_capacities": [{"id": main_cap, "name": "fabprodweu", "sku": "F64", "state": "Active", "region": "West Europe", "admins": 2},
                               {"id": dev_cap, "name": "fabdevweu", "sku": "F8", "state": "Suspended", "region": "West Europe", "admins": 1},
                               {"id": trial_cap, "name": "Trial-demo", "sku": "FT1", "state": "Active", "region": "West Europe", "admins": 1}],
            "arm_capacities": [{"name": rid.rsplit("/", 1)[-1], "id": rid, "sub": sub, "sub_name": "Contoso Data", "rg": "rg-fabric-prod", "sku": sku,
                                "location": "West Europe", "state": state, "admins": 1, "tags": tags, "created": stamp_of(history_start - timedelta(days=90))}
                               for rid, sku, state, tags in ((main_rid, "F64", "Active", {"costCenter": "CC-1200", "environment": "prod"}), (dev_rid, "F8", "Paused", {}))],
            "subscriptions": [{"id": sub, "name": "Contoso Data", "tags": {"BusinessOwner": "data-and-analytics"}}],
            "group_tags": [{"sub": sub, "rg": "rg-fabric-prod", "tags": {"owner": "data-platform"}}],
            "items": [{"id": item_id.get((row[0], row[2]), ""), "type": row[1], "name": row[2], "state": "Active", "updated": stamp_of(at(win1 - timedelta(days=row[3]), 10)),
                       "ws": gid(ws[row[0]][0]), "cap": ws[row[0]][2]} for row in catalog],
            "events": events, "livy": sessions, "cost_rows": cost_rows, "onelake": onelake, "access": access,
            "group_members": {gid(n): [{"id": people[p]["id"], "upn": people[p]["upn"], "created": created[p]} for p in members] for n, (_, members, _, _) in teams.items()},
            "cost_monthly": [{"month": month, "rid": rid, "cost": round(cost, 4), "currency": cur} for month in sorted(months) for rid, cost in months[month].items()],
            "sub_costs": [{"service": "Microsoft Fabric", "rid": main_rid, "cost": round(sum(c["cost"] for c in cost_rows if c["date"] in all_days), 4), "currency": cur}]
            + [{"service": service, "rid": f"/subscriptions/{sub}/resourcegroups/{group}/providers/{name}", "cost": round(per_day * days_n, 2), "currency": cur}
               for service, group, name, per_day in other_costs],
            "activity_log": [{"t": stamp_of(t), "op": "Microsoft.Fabric/capacities/" + (what if what == "write" else what + "/action"), "status": "Succeeded", "rid": main_rid, "caller": who} for t, what, who in power],
            "prices": [{"region": "westeurope", "meter": "Compute Pool Capacity Usage CU", "type": "Consumption", "price": price, "currency": cur},
                       {"region": "westeurope", "meter": "Fabric Capacity CU", "type": "Reservation", "term": "1 Year", "price": 1147.0, "currency": cur},
                       {"region": "westeurope", "meter": "Fabric Capacity CU", "type": "Reservation", "term": "3 Years", "price": 3300.0, "currency": cur}],
            "tenant_settings": [{"title": title, "enabled": on, "groups": ["Simulated group"] * groups} for title, on, groups in settings],
            "refreshables": [{"name": model, "kind": kind, "ws": ws[key][1], "last_start": stamp_of(at(last_work - timedelta(days=ago), 6.8)), "last_status": state,
                              "last_error": state == "Failed", "sched_enabled": scheduled} for key, model, kind, ago, state, scheduled in refreshes],
        }
        full = f"{len(ws)}/{len(ws)} workspaces "
        notes = {"activity": f"{len(activity_dates)}/{len(activity_dates)} days read" + (" · Fabric keeps 27 closed days" if len(activity_dates) < days_n else ""),
                 "spark": f"{len(ws) - 1}/{len(ws) - 1} workspaces read", "access_workspaces": full + "read.", "access_items": full + "scanned",
                 "onelake": f"{len(onelake)}/{len(onelake)} items read · names and sizes only", "group_members": f"{len(teams)}/{len(teams)} groups complete",
                 "arm": "1/1 subscriptions complete.", "cost": "1/1 subscriptions complete.", "activity_log": "1/1 subscriptions complete.",
                 "cost_monthly": "1/1 subscriptions complete.", "sub_costs": "1/1 subscriptions complete.", "prices": "1/1 regions complete"}
        records = {"subscriptions": 1, "workspace_discovery": len(ws), "capacities": 3, "workspaces": len(ws), "items": len(catalog), "activity": len(events), "refreshables": len(refreshes), "tenant_settings": len(settings),
                   "arm": 2, "cost": len(cost_rows), "activity_log": len(power), "cost_monthly": len(raw["cost_monthly"]), "sub_costs": len(raw["sub_costs"]), "prices": 3,
                   "spark": len(sessions), "access_workspaces": sum(a["item_id"] is None for a in access), "access_items": 2, "onelake": len(onelake),
                   "group_members": sum(len(team[1]) for team in teams.values())}
        raw["sources"] = {key: {"status": "ok", "http": None, "count": n,
                                "note": notes.get(key), "seconds": 0.0} for key, n in records.items()}
        return raw

    # ================================================================== 3. ANALYSIS
    def build(raw):
        """Analyse one read (live, replayed or simulated), write the report files when asked and return the short answer."""
        t_an = time.monotonic()
        E = html.escape
        GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
        WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

        def dmon(t, fmt=""):
            # locale-independent "06 Oct" (+ optional strftime suffix such as " %H:%M" or " %Y")
            return f"{t.day:02d} {MON[t.month - 1]}" + (t.strftime(fmt) if fmt else "")

        def fn(v, d=0):
            return f"{(v or 0):,.{d}f}"

        def pc(v, d=1):
            return f"{fn((v or 0) * 100, d)}%"

        def hhmm(t):
            return t.strftime("%H:%M") if t else "—"

        own_sp = OWN_IDENTITY_ID
        sources = raw.get("sources") or {}
        # The workspaces with Spark and OneLake. A saved read without them (an old one) had all of its inventory.
        allowed = {wid.lower() for wid in raw["scope"]} if "scope" in raw else {(w.get("id") or "").lower() for w in raw.get("workspaces") or []}
        if not allowed:
            for key in ("spark", "onelake"):
                if (sources.get(key) or {}).get("status") != "disabled":
                    sources[key] = {"status": "pending", "note": "The agent identity cannot open any workspace yet"}
        act_days = min(int(raw.get("activity_days_requested") or 0), len(activity_dates))
        # Older replay files contain counts only. Never infer which dates succeeded on partial reads.
        complete_dates = set(raw.get("activity_dates_ok") or []) & set(activity_dates)
        if "activity_dates_ok" not in raw and act_days and raw.get("activity_days_ok") == act_days:
            complete_dates = set(activity_dates[-act_days:])
        act_ok = len(complete_dates)
        missing_dates = [k for k in all_days if k not in complete_dates]
        # Fabric keeps 28 days of activity, today included: the older days of a long period are a known limit and not a failure.
        activity_src = sources.get("activity", {})
        if activity_src.get("status") == "ok" and set(activity_dates) - complete_dates:
            activity_src["status"] = "partial"
        # Coverage is judged per interval and per date: a day that was not read never counts as idle time.
        spark_ok = sources.get("spark", {}).get("status") in ("ok", "not_applicable")
        absence_ok = spark_ok and act_ok >= MIN_ABSENCE_DAYS

        def was_read(*keys):
            """True when all these sources gave data, complete or partial. Without it, a count is unknown and never zero."""
            return all((sources.get(key) or {}).get("status") in ("ok", "partial") for key in keys)

        def and_list(words):
            return " and ".join(x for x in (", ".join(words[:-1]), words[-1]) if x) if words else ""

        use_read = was_read("activity")

        def fully_read(start, end):
            """True when every UTC date touched by [start, end) has complete activity data."""
            day = floor_day(start)
            while day < end:
                if day.strftime("%Y%m%d") not in complete_dates:
                    return False
                day += timedelta(days=1)
            return True

        # WORKSPACE_IDS also limits the access lists. The inventory is always the one of the whole tenant.
        for key in OPTIONAL_SOURCES:
            if not sources.get(key):
                sources[key] = {"status": "error", "note": "No evidence from this source"}
        access = [a for a in raw.get("access", []) if (discovering or a.get("ws") in allowed) and
                  (a.get("right") or "").lower() not in ("", "none", "removed")]
        group_ids = {a["gid"] for a in access if a.get("ptype") == "Group" and guid.fullmatch(a.get("gid") or "")}
        gmembers = {gid: group for gid, group in (raw.get("group_members") or {}).items()
                    if gid in group_ids and sources["group_members"]["status"] in ("ok", "partial")}
        if sources["group_members"]["status"] == "ok" and group_ids != set(gmembers):
            sources["group_members"].update(status="partial", note="Some groups could not be resolved")

        # Report-local aliases keep links between tables without exposing names, UPNs or directory IDs.
        aliases = {}

        def alias(kind, key):
            return aliases.setdefault((kind, key), f"{kind} {len(aliases) + 1:03d}")

        personal = {w["name"].casefold() for w in raw.get("workspaces", []) if w.get("name") and (w.get("type") or "").lower() in ("personal", "personalgroup")}
        private_names = {a["name"].casefold() for a in access if a.get("name") and a.get("ptype") != "Group"} | personal
        private_names.update(i["creator_name"].casefold() for i in raw.get("items", []) if i.get("creator_name"))
        private_names.update(m["name"].casefold() for group in gmembers.values() for m in group if m.get("name"))
        apps = ({a["name"].casefold() for a in access if a.get("name") and a.get("ptype") not in ("Group", "User")}
                | {i["creator_name"].casefold() for i in raw.get("items", []) if i.get("creator_name") and (i.get("creator_type") or "User") != "User"})
        people_names = private_names - (apps - {a["name"].casefold() for a in access if a.get("name") and a.get("ptype") == "User"} - personal
                                        - {i["creator_name"].casefold() for i in raw.get("items", []) if i.get("creator_name") and (i.get("creator_type") or "User") == "User"}
                                        - {m["name"].casefold() for group in gmembers.values() for m in group if m.get("name")})

        def words_of(text):
            """The words of a text without case, accents or separators: "Owner_Groß" is owner and gross."""
            plain = "".join(ch for ch in unicodedata.normalize("NFKD", str(text).casefold()) if not unicodedata.combining(ch))
            return tuple(w for w in re.split(r"[\W_]+", plain) if w)

        def contains(words, part):
            return bool(part) and any(words[i:i + len(part)] == part for i in range(len(words) - len(part) + 1))

        def person_in(text):
            """The person of this tenant that a text names, or the address in it. Empty when there is none."""
            address = re.search(r"[^\s@()<>,;:]+@[^\s@()<>,;:]+", text)
            if address:
                return address[0].lower()
            words = words_of(text)
            return next((known for n in name_sizes for i in range(len(words) - n + 1) for known in [known_people.get(words[i:i + n])] if known), "")

        def hide(text):
            """What somebody wrote in Azure (a team, a cost center, the name of a subscription), or an alias when there is a person or an ID in it."""
            person = "" if show_ids else person_in(text)
            return alias("Person", person) if person else alias("Resource", text.casefold()) if not show_ids and guid.search(text) else text

        def safe_label(value):
            if value and not show_ids and ("@" in value or guid.search(value) or value.casefold() in private_names):
                return alias("Personal workspace" if value.casefold() in personal else "Resource", value.casefold())
            return value

        for collection, fields in (("workspaces", ("name",)), ("items", ("name",)), ("events", ("ws", "it", "capn")),
                                   ("livy", ("item",)), ("onelake", ("item",)), ("refreshables", ("ws", "name")),
                                   ("access", ("item",)), ("pbi_capacities", ("name",)), ("arm_capacities", ("name",))):
            for record in raw.get(collection) or []:
                for field in fields:
                    if record.get(field):
                        record[field] = safe_label(record[field])
        workspaces = raw.get("workspaces") or []
        ws_name = {(w.get("id") or "").lower(): (w.get("name") or "") for w in workspaces}
        ws_cap = {(w.get("id") or "").lower(): (w.get("capacity_id") or "").lower() for w in workspaces}
        _wn = Counter((w.get("name") or "").lower() for w in workspaces)
        ws_by_name = {(w.get("name") or "").lower(): (w.get("id") or "").lower() for w in workspaces if _wn[(w.get("name") or "").lower()] == 1}
        items = raw.get("items") or []
        _inm = Counter((i.get("name") or "").lower() for i in items)
        item_ws = {(i.get("name") or "").lower(): (i.get("ws") or "").lower() for i in items if _inm[(i.get("name") or "").lower()] == 1}
        item_type_by_name = {(i.get("name") or "").lower(): i.get("type") or "" for i in items if _inm[(i.get("name") or "").lower()] == 1}
        creators = {}
        for i in items:
            cid = (i.get("creator_id") or "").lower()
            if cid and i.get("creator_upn"):
                creators[cid] = (i.get("creator_name") or "", (i.get("creator_upn") or "").lower())
        for group in gmembers.values():
            for member in group:
                if member.get("id") and member.get("upn"):
                    creators[member["id"].lower()] = (member.get("name") or "", member["upn"].lower())
        names = {upn: name for name, upn in creators.values() if name}
        by_name = {name.casefold(): upn for upn, name in names.items()}
        # A name of one word that is also usual in the name of a team, such as Dev, only counts when it is the whole value.
        known_people = {words: by_name.get(name, name) for name in people_names for words in [words_of(name)] if words and not (len(words) == 1 and words[0] in TEAM_WORDS)}
        name_sizes = sorted({len(words) for words in known_people})
        logins = {u.lower().partition("@")[0]: u.lower() for u in [e.get("u") or "" for e in raw.get("events") or []] + [a.get("email") or "" for a in access] + list(names) if "@" in u}
        pbi_caps = raw.get("pbi_capacities") or []
        pcap = {(c.get("id") or "").lower(): c for c in pbi_caps}

        def pkey(u):
            u = (u or "").strip()
            lu = u.lower()
            if lu in creators:
                return creators[lu][1]
            return lu

        def pkind(k):
            if k == own_sp:
                return "sre"
            if "@" in k:
                return "user"
            if GUID.match(k):
                return "app"
            if k in ("", "unknown", "none", "null"):
                return "unknown"
            return "system"

        def plabel(k):
            kind = pkind(k)
            if kind == "sre":
                return "SRE Agent (this read)"
            if kind == "unknown":
                return "No identity in the event"
            if show_ids:
                return f"{names[k]} ({k})" if names.get(k) else k
            if kind == "system" and k in ("power bi service", "microsoft fabric", "system"):
                return {"system": "System"}.get(k, k.title().replace("Bi", "BI"))
            return alias({"user": "Person", "app": "App"}.get(kind, "System"), k)

        def ev_cat(a, itt):
            al, t = (a or "").lower(), (itt or "").lower()
            if t == "llmplugin" or any(k in al for k in ("aiskill", "dataagent", "copilot", "openai", "aichat", "llm")):
                return "ai"
            if t in ("functionset", "appbackend", "graphqlapi", "userdatafunction") or any(k in al for k in ("functionset", "graphql", "userdatafunction")):
                return "api"
            if t.startswith(("ontology", "graph", "digitaltwin")) or any(k in al for k in ("ontology", "digitaloperations", "graph")):
                return "iq"
            if t in ("synapsenotebook", "notebook", "lakehouse", "environment", "sparkjobdefinition", "mlmodel", "mlexperiment") \
                    or any(k in al for k in ("notebook", "spark", "lakehouse", "livy")):
                return "spark"
            if t.startswith(("kusto", "eventstream", "eventhouse", "reflex", "kql")) or any(k in al for k in ("kusto", "eventstream", "eventhouse", "kql")):
                return "rti"
            if t in ("datawarehouse", "warehouse", "sqlanalyticsendpoint", "sqldbnative", "sqldatabase", "mirroreddatabase") \
                    or any(k in al for k in ("warehouse", "sqldatabase", "sqlendpoint")):
                return "db"
            if any(k in al for k in ("pipeline", "dataflow", "copyjob")):
                return "df"
            if t in ("report", "dataset", "model", "dashboard", "app", "semanticmodel") or any(k in al for k in ("report", "dataset", "dashboard", "refresh", "analyzedby")):
                return "pbi"
            return "other"

        def is_admin_act(a):
            return a.endswith(("AsAdmin", "ViaAdminApi")) or a in ("ExportActivityEvents", "GetDatasourceDetailsWithCredentialsAsync")

        # ---------------------------------------------------------------- activity events
        evs = []
        for e in raw.get("events") or []:
            t = P(e.get("t"))
            if not t or t.strftime("%Y%m%d") not in activity_dates:
                continue
            k = pkey(e.get("u"))
            kind = "sre" if "AzureSREAgent" in (e.get("ua") or "") else pkind(k)
            a = e.get("a") or ""
            wsid = (e.get("wsid") or "").lower()
            it = e.get("it") or ""
            if not wsid and e.get("ws"):
                wsid = ws_by_name.get(e["ws"].lower(), "")
            if not wsid and it:
                wsid = item_ws.get(it.lower(), "")
            itt = e.get("itt") or item_type_by_name.get(it.lower(), "")
            if it.strip().lower() in ("unknown", "none", "null"):
                it = "(no name in the log)"
            work = kind in ("user", "app") and not is_admin_act(a)
            evs.append({"t": t, "k": k, "kind": kind, "a": a, "ws": wsid, "it": it, "itt": itt, "cat": ev_cat(a, itt), "work": work, "cap": e.get("cap") or "", "capn": e.get("capn") or ""})
        work_ev = [e for e in evs if e["work"]]
        # Most operations say the capacity where they ran. It is the right one, also if the workspace moved or was deleted later. Without it, the one where the workspace is now.
        cap_names = {e["cap"]: e["capn"] for e in evs if e["cap"] and e["capn"]}
        listed_caps = {(c.get("name") or "").lower(): c for c in pbi_caps if c.get("name")}

        def capacity_of(cid):
            """The capacity in the list of Fabric, or {}, and its name. One that was deleted and created again has a new ID and the same name."""
            cap = pcap.get(cid) or listed_caps.get(cap_names.get(cid, "").lower()) or {}
            return cap, cap.get("name") or cap_names.get(cid, "")

        # ---------------------------------------------------------------- Spark / Livy sessions
        livy = []
        for s in raw.get("livy") or []:
            if (s.get("ws") or "").lower() not in allowed:
                continue
            st, en, sub = P(s.get("start")), P(s.get("end")), P(s.get("submitted"))
            run = float(s.get("running_s") or 0)
            if not st and en and run > 0:
                st = en - timedelta(seconds=run)
            if not st or st >= win1:
                continue
            if not en:
                if (s.get("state") or "").lower() == "running":
                    en = gen
                else:
                    en = st + timedelta(seconds=run)
            if en <= max(st, win0):
                continue
            queued = min(float(s.get("queued_s") or 0), max(0, (st - max(sub or win0, win0)).total_seconds()))
            st, en = max(st, win0), min(en, win1)
            overlap = (en - st).total_seconds()
            op = s.get("op") or ""
            livy.append({"ws": (s.get("ws") or "").lower(), "item": (s.get("item") if (s.get("item") or "").strip().lower() not in ("", "unknown", "none", "null") else "(no name in the log)"), "op": op, "user": pkey(s.get("user_id")),
                         "state": s.get("state") or "", "start": st, "end": en, "run": min(run, overlap) if run > 0 else overlap,
                         "queued": queued, "sched": "schedul" in op.lower(), "pipe": "pipeline" in op.lower(),
                         "cap": (s.get("cap") or "").lower()})
        if "spark" in sources and sources["spark"].get("count") is not None:
            sources["spark"]["count"] = len(livy)
        livy_total_s = sum(x["run"] for x in livy)

        # ---------------------------------------------------------------- cost (Azure Cost Management, billed meters)
        # Amber is only for capacity that was on without use. Lightness keeps the others apart for colour-blind readers.
        CATS = {
            "idle": ("On without use (Compute Pool)", "#dd9f2f"),
            "pbi": ("Power BI", "#3575cc"),
            "spark": ("Spark and notebooks", "#196065"),
            "db": ("Warehouse and SQL", "#4aa7ad"),
            "df": ("Data Factory", "#b1c3ea"),
            "ai": ("AI · Copilot and data agents", "#5e3092"),
            "rti": ("Real-Time Intelligence", "#a88bd2"),
            "iq": ("Fabric IQ · Ontology and Graph", "#26415d"),
            "api": ("APIs and functions", "#a4569d"),
            "onelake": ("OneLake transactions", "#b7c7d3"),
            "storage": ("OneLake storage", "#33465a"),
            "overage": ("Capacity overage", "#985726"),
            "other": ("Other meters", "#8395a5"),
        }

        def meter_cat(m):
            ml = (m or "").lower()
            if "compute pool" in ml:
                return "idle"
            if "overage" in ml:
                return "overage"
            if "data stored" in ml or "storage" in ml:
                return "storage"
            if ml.startswith("onelake"):
                return "onelake"
            if any(k in ml for k in ("copilot", "ontology ai", "operations agents", "ml model")):
                return "ai"
            if "spark" in ml:
                return "spark"
            if ml.startswith(("ontology", "graph", "digital twin", "fabric planning")):
                return "iq"
            if any(k in ml for k in ("eventhouse", "eventstream", "activator", "rti ", "map ", "anomaly")):
                return "rti"
            if any(k in ml for k in ("data warehouse", "sql database", "sql db", "cosmos")):
                return "db"
            if "power bi" in ml:
                return "pbi"
            if any(k in ml for k in ("data movement", "data orchestration", "dataflow", "airflow", "dbt", "ssis", "vnet")):
                return "df"
            if "graphql" in ml or "user data functions" in ml:
                return "api"
            return "other"

        def short_meter(m):
            for suf in (" Capacity Usage CU", " OD On-Demand Usage CU", " Usage CU"):
                if m.endswith(suf):
                    return m[: -len(suf)]
            return m

        d0 = win0.strftime("%Y%m%d")
        every_row = [c for c in raw.get("cost_rows") or [] if str(c.get("date") or "") in read_days]
        crow = [c for c in every_row if c["date"] in all_days]
        currencies = {c["currency"] for rows in (every_row, raw.get("sub_costs") or [])
                      for c in rows if c.get("currency")}
        if len(currencies) > 1:
            raise ToolError("mixed_currencies", "The cost records use more than one currency. Run the report for each subscription or "
                            "currency separately: amounts are never added or converted.")
        CUR = next(iter(currencies), "USD")
        monthly_rows = [r for r in raw.get("cost_monthly") or []
                        if history_start.strftime("%Y-%m") <= (r.get("month") or "") <= last_day.strftime("%Y-%m")]
        if any(r.get("currency") != CUR for r in monthly_rows):
            monthly_rows = []
            sources.setdefault("cost_monthly", {}).update(status="partial", note="History left out: different or unconfirmed currency")

        def money(v, d=2):
            return f"{fn(v, d)} {CUR}"

        arm_caps = raw.get("arm_capacities") or []
        cap_by_rid = {(c.get("id") or "").lower(): c for c in arm_caps}
        total_cost = sum(c["cost"] for c in crow)
        meters, cat_cost = {}, Counter()
        day_cat = defaultdict(Counter)
        cap_cost = Counter()
        for c in crow:
            cat = meter_cat(c["meter"])
            m = meters.setdefault(c["meter"], {"name": short_meter(c["meter"]), "cat": cat, "cost": 0.0, "qty": 0.0, "days": set()})
            m["cost"] += c["cost"]
            m["qty"] += c["qty"]
            if c["cost"] > 0.005:
                m["days"].add(c["date"])
            cat_cost[cat] += c["cost"]
            day_cat[c["date"]][cat] += c["cost"]
            cap_cost[c["rid"]] += c["cost"]
        # Without a cost, the main capacity is the one with starts and pauses in the period, which can have a cost that Azure has not published yet. If there is none, one that is on now.
        switched = Counter((e.get("rid") or "").lower() for e in raw.get("activity_log") or [] if (e.get("op") or "").lower().endswith(("/resume/action", "/suspend/action")) and win0 <= (P(e.get("t")) or win1) < win1)
        focus_rid = cap_cost.most_common(1)[0][0] if cap_cost else max(cap_by_rid, key=lambda rid: (switched[rid], (cap_by_rid[rid].get("state") or "").lower() == "active"), default="")
        focus = cap_by_rid.get(focus_rid, {})
        focus_name = focus.get("name") or (focus_rid.rsplit("/", 1)[-1] if focus_rid else "—")
        focus_sku = focus.get("sku") or next((c.get("sku") for c in pbi_caps if (c.get("name") or "").lower() == focus_name.lower()), "") or ""
        m_cu = re.search(r"(\d+)", focus_sku or "")
        focus_cu = int(m_cu.group(1)) if m_cu and focus_sku.upper().startswith("F") else 0
        focus_region = (focus.get("location") or "").replace(" ", "").lower()
        focus_pbi = next((c for c in pbi_caps if (c.get("name") or "").lower() == focus_name.lower()), {})
        focus_pbi_id = (focus_pbi.get("id") or "").lower()
        # The pause of the main capacity only needs the Spark sessions of its own workspaces.
        spark_unread = raw.get("spark_unread") or {}
        focus_unread = [why for wid, why in spark_unread.items() if not focus_pbi_id or ws_cap.get(wid, "") in (focus_pbi_id, "")]
        spark_known = spark_ok or bool(spark_unread) and not focus_unread
        asleep = not spark_known and ("paused" in focus_unread or sources.get("spark", {}).get("status") == "paused")  # it is paused now, so Fabric does not give them
        pause_sources_ok = spark_known and sources.get("activity_log", {}).get("status") == "ok"

        def valid_price(value):
            return type(value) in (float, int) and math.isfinite(value) and value > 0

        prices = [p for p in raw.get("prices", []) if p.get("currency") == CUR and valid_price(p.get("price"))
                  and sources.get("prices", {}).get("status") == "ok"]
        list_price = next((p.get("price") for p in prices if p.get("region") == focus_region and p.get("type") == "Consumption"
                           and p.get("meter") == "Compute Pool Capacity Usage CU"), None)
        settled_day = (last_day - timedelta(days=SETTLE_DAYS)).strftime("%Y%m%d")
        settled_days = [k for k in all_days if k <= settled_day]
        # The price is the one in the bill: it already has the discounts of the customer. The public price is used only without it.
        paid_rows = [c for c in every_row if c["rid"] == focus_rid and c["date"] <= settled_day and meter_cat(c["meter"]) not in ("storage", "overage") and c["qty"] > 0]
        paid_rows = [c for c in paid_rows if c["date"] in settled_days] or paid_rows
        paid_qty = sum(c["qty"] for c in paid_rows)
        paid = sum(c["cost"] for c in paid_rows) / paid_qty if paid_qty > 0.5 and sources.get("cost", {}).get("status") == "ok" else None
        # A reservation is billed apart, so the hours that it covers cost nothing here and a pause does not save them.
        reserved = paid is not None and paid < 0.6 * (list_price or 0) or paid == 0
        price_cu = paid if paid is not None else list_price
        price_src = ("No price available" if price_cu is None else "Fictional price (simulated data)" if simulated else
                     "Azure Retail Prices API · " + (focus_region or "region") if paid is None else "What you paid: cost ÷ CU-hours" +
                     (f", {'about the same as' if abs(paid / list_price - 1) < 0.02 else f'{abs(paid / list_price - 1) * 100:.0f}% ' + ('below' if paid < list_price else 'above')} the public price" if list_price else ""))
        price_cu = float(price_cu or 0)
        hourly = focus_cu * price_cu
        res = {}
        for p in prices:
            if p.get("region") == focus_region and p.get("type") == "Reservation" and "capacity" in (p.get("meter") or "").lower():
                term = re.fullmatch(r"([13])\s+years?", str(p.get("term") or "").strip(), re.I)
                if term and focus_cu and focus_region:
                    yrs = int(term[1])
                    res[yrs] = float(p["price"]) / yrs

        # ---------------------------------------------------------------- hours on, rebuilt from resume and suspend events
        first_day = read0 if raw.get("read_from") == read_period["from"] else win0  # Older saved reads start with the period.

        def created_in_window(rid, evl):
            # A capacity created inside the period was not running before its creation. ARM systemData.createdAt
            # is the evidence; without it, the first successful write counts when no state change precedes it and
            # the invoice for this capacity starts on that day or later (it did not exist when the period began).
            created = P((cap_by_rid.get(rid) or {}).get("created"))
            if created:
                return created if created > first_day else None
            states = [t for t, op, _ in evl if op.endswith("/resume/action") or op.endswith("/suspend/action")]
            writes = [t for t, op, _ in evl if op.endswith("/write") and t > first_day]
            if not writes or (states and min(states) < writes[0]):
                return None
            billed = sorted(c["date"] for c in every_row if c["rid"] == rid and c["cost"] > 0.005)
            return writes[0] if billed and billed[0] > first_day.strftime("%Y%m%d") and billed[0] >= writes[0].strftime("%Y%m%d") else None

        def intervals_for(rid, state):
            evl, later = [], []
            for e in raw.get("activity_log") or []:
                t = P(e.get("t"))
                if t and first_day <= t and (e.get("rid") or "").lower() == rid and (e.get("status") or "").lower() == "succeeded":
                    (evl if t < win1 else later).append((t, (e.get("op") or "").lower(), e.get("caller") or ""))
            evl.sort()
            created = created_in_window(rid, evl)
            start0 = created or first_day
            out, cur, seen, ops = [], None, False, []
            for t, op, caller in evl:
                if op.endswith("/resume/action"):
                    ops.append(("resume", t, caller))
                    if cur is None:
                        cur = t
                    seen = True
                elif op.endswith("/suspend/action"):
                    ops.append(("suspend", t, caller))
                    if cur is None and not seen:
                        cur = start0
                    if cur is not None:
                        out.append((cur, t))
                    cur = None
                    seen = True
                elif op.endswith("/write"):
                    ops.append(("write", t, caller))
            if cur is not None:
                out.append((cur, win1))
            if not seen:
                # Writes (creation, scaling, tags) do not switch the capacity on or off: without a resume or suspend it kept the same state for
                # the whole period, or since it was created inside it. That is its state now or, if somebody started or paused it today, the one before.
                today = next((op for _, op, _ in sorted(later) if op.endswith(("/resume/action", "/suspend/action"))), "")
                was_on = today.endswith("/suspend/action") if today else (state or "").lower() == "active"
                out = [(start0, win1)] if was_on else []
            return [(max(a, first_day), min(b, win1)) for a, b in out if b > first_day and a < win1 and a < b], ops, created

        every_iv, every_op, focus_created = intervals_for(focus_rid, focus.get("state"))
        focus_iv = [(max(a, win0), b) for a, b in every_iv if b > win0]
        focus_ops = [x for x in every_op if x[1] >= win0]
        on_hours = sum((b - a).total_seconds() for a, b in focus_iv) / 3600
        uptime = on_hours / win_hours
        on_day = Counter()
        for a, b in every_iv:
            d = a
            while d < b:
                nx = min(b, floor_day(d) + timedelta(days=1))
                on_day[d.strftime("%Y%m%d")] += (nx - d).total_seconds() / 3600
                d = nx
        callers_resume = Counter(pkey(c) for o, t, c in focus_ops if o == "resume")
        callers_suspend = Counter(pkey(c) for o, t, c in focus_ops if o == "suspend")
        susp_times = [t for o, t, c in focus_ops if o == "suspend" and t >= win0]
        auto_suspend = bool(callers_suspend) and all(pkind(k) == "app" for k in callers_suspend)

        # ---------------------------------------------------------------- per day: hours on x CU, billed CU-hours and used CU-hours
        day_cu = defaultdict(lambda: {"billed": 0.0, "pool": 0.0, "cost": 0.0})
        for c in every_row:
            if c["rid"] != focus_rid:
                continue
            dc = day_cu[c["date"]]
            dc["cost"] += c["cost"]
            cat = meter_cat(c["meter"])
            if cat not in ("storage", "overage"):
                dc["billed"] += c["qty"]
                if cat == "idle":
                    dc["pool"] += c["qty"]
        last_cost_day = max((k for k, v in day_cu.items() if v["cost"] > 0.05), default=None)
        hours_known = sources.get("activity_log", {}).get("status") == "ok" and bool(focus_rid)

        # The size of the capacity on each settled day, from its own bill: CU-hours for each hour on.
        def billed_size(k):
            rate = day_cu[k]["billed"] / on_day[k] if k in day_cu and on_day.get(k, 0) >= 1 else 0
            return next((2 ** n for n in range(1, 12) if abs(rate / 2 ** n - 1) <= 0.06), None)

        def who_resized(old, new, first, last):
            """(moment, day, who) of a change of size between two days with a bill: only what is sure. A change of tags is a write too, so the bill has to
            agree with the moment. If two people could have done it, nobody is named; if one did several changes that fit, their moment is not known."""
            fits = []
            for t, who in ((t, who) for op, t, who in every_op if op == "write" and first <= t.strftime("%Y%m%d") <= last):
                error = 0.0
                for k in (k for k in read_days if first <= k <= last and on_day.get(k, 0) >= 1 and k in day_cu):
                    day0 = datetime.strptime(k, "%Y%m%d").replace(tzinfo=timezone.utc)
                    before = sum(max((min(b, t, day0 + timedelta(days=1)) - max(a, day0)).total_seconds(), 0) for a, b in every_iv) / 3600
                    error = max(error, abs(day_cu[k]["billed"] / (before * old + (on_day[k] - before) * new) - 1))
                if error <= 0.12:
                    fits.append((error, t, who))
            near = [x for x in fits if x[0] - min(fits)[0] <= 0.05]
            moments, days, people_ = ({f(x) for x in near} for f in (lambda x: x[1], lambda x: x[1].strftime("%Y%m%d"), lambda x: pkey(x[2])))
            return (near[0][1] if len(moments) == 1 else None, min(days) if len(days) == 1 else None, near[0][2] if len(people_) == 1 else "")

        sized = [(k, billed_size(k)) for k in read_days if k <= settled_day] if hours_known else []
        sized = [(k, size) for k, size in sized if size]
        resizes = []
        for i in range(1, len(sized)):
            (day_a, old), (day_b, new) = sized[i - 1], sized[i]
            after = {size for _, size in sized[i:i + 3]}
            # A change is firm when three days in a row agree on each side. The last one can also agree with the size that the capacity has now.
            if old == new or {size for _, size in sized[max(0, i - 3):i]} != {old} or after != {new} or len(sized) - i < 3 and new != focus_cu:
                continue
            moment_, day, who = who_resized(old, new, day_a, day_b)
            # The day of the change has a bill between the two sizes. Without it and without a write that fits, it is only known that it was after the last day with the old one.
            mixed = next((k for k in read_days if day_a < k < day_b and k in day_cu and on_day.get(k, 0) >= 1 and min(old, new) < day_cu[k]["billed"] / on_day[k] < max(old, new)), None)
            resizes.append({"from": old, "to": new, "t": moment_, "who": who, "day": day or mixed or day_b, "mixed": mixed, "after": None if day or mixed else day_a})
        if focus_cu and len(sized) > 1 and sized[-1][1] == sized[-2][1] != focus_cu:
            # Azure says that the capacity has another size now. The bill of the last days cannot confirm yet when it changed, so nobody is named.
            last = sized[-1][0]
            resizes.append({"from": sized[-1][1], "to": focus_cu, "t": None, "who": "", "after": last, "day": min(k for k in all_days if k > last)})

        def cu_of(k):
            """The size of the capacity on a day: what it had after the last change. On the day of a change, the old and the new one count by hours."""
            size = resizes[0]["from"] if resizes else focus_cu
            for r in resizes:
                if r["t"] and r["t"].strftime("%Y%m%d") == k and on_day.get(k, 0) > 0:
                    day0 = floor_day(r["t"])
                    before = sum(max((min(b, r["t"]) - max(a, day0)).total_seconds(), 0) for a, b in every_iv) / 3600
                    return (before * r["from"] + max(on_day[k] - before, 0) * r["to"]) / on_day[k]
                if r.get("mixed") == k and not r["t"]:
                    return day_cu[k]["billed"] / on_day[k]
                if r["day"] <= k:
                    size = r["to"]
            return size

        daily = []
        for k in all_days:
            dc = day_cu.get(k, {"billed": 0.0, "pool": 0.0, "cost": 0.0})
            oh = on_day.get(k, 0.0)
            prov = cu_of(k) * oh
            consumed = max(dc["billed"] - dc["pool"], 0)
            daily.append({"date": k, "on_h": oh, "prov": prov, "billed": dc["billed"], "pool": dc["pool"], "consumed": consumed,
                          "util": (consumed / dc["billed"]) if dc["billed"] > 0.5 else None, "cost": dc["cost"],
                          "ratio": (dc["billed"] / prov) if prov > 0.5 else None, "lag": bool(last_cost_day and k > last_cost_day), "settled": k <= settled_day})
        # Conclusions use only settled days: Azure can still add, correct or even repeat the cost of the last ones.
        cu_billed = sum(x["billed"] for x in daily if x["settled"])
        cu_pool = sum(x["pool"] for x in daily if x["settled"])
        cu_consumed = max(cu_billed - cu_pool, 0)
        util_all = cu_consumed / cu_billed if cu_billed else 0
        cu_cost_focus = sum(c["cost"] for c in crow if c["rid"] == focus_rid and meter_cat(c["meter"]) not in ("storage", "overage") and c["date"] in settled_days)
        idle_cost = cat_cost.get("idle", 0.0)
        consumption_cost = total_cost - idle_cost - cat_cost.get("storage", 0.0)
        billed_days = [x for x in daily if x["cost"] > 0.05 and x["on_h"] > 0.5 and x["settled"]]
        # A day that is not settled should cost what its hours on explain. Far from it, the total of the period will move.
        unsettled = []
        for x in daily:
            expected = x["prov"] * price_cu if hours_known else 0
            if x["settled"] or expected < 1:
                continue
            share = sum(c["cost"] for c in crow if c["rid"] == focus_rid and c["date"] == x["date"] and meter_cat(c["meter"]) not in ("storage", "overage")) / expected
            if share > 1.6 or share < 0.6:
                unsettled.append({"date": x["date"], "share": share, "cost": x["cost"]})
        match_days = [x for x in billed_days if x["consumed"] < 0.02 * max(x["prov"], 1)]
        match_err = max((abs(x["ratio"] - 1) for x in match_days if x["ratio"]), default=None)
        lowuse_days = [x for x in match_days if pause_sources_ok and x["date"] in complete_dates]
        lowuse_cost = sum(x["cost"] for x in lowuse_days)
        on_billed_hours = sum(x["on_h"] for x in billed_days)

        # ---------------------------------------------------------------- time on after the last activity, per on-interval
        def on_focus(x):
            """Whether this work can have needed the main capacity. When nobody knows where it ran, it counts: a doubt cannot make a pause look safe."""
            if not focus_pbi_id:
                return True
            if x["cap"]:
                cap, name = capacity_of(x["cap"])
                return (cap.get("id") or "").lower() == focus_pbi_id if cap else not name
            return not x["ws"] or ws_cap.get(x["ws"], focus_pbi_id) in (focus_pbi_id, "")

        work_times = sorted(e["t"] for e in work_ev if on_focus(e))
        livy_focus = [x for x in livy if x["start"] and (not x["cap"] or on_focus(x))]
        import bisect
        runs = []
        for a, b in focus_iv:
            covered = pause_sources_ok and fully_read(a, b)
            ongoing = b == win1
            i0, i1 = bisect.bisect_left(work_times, a), bisect.bisect_left(work_times, b)
            acts = work_times[i0:i1]
            spans = [(max(x["start"], a), min(x["end"] or b, b)) for x in livy_focus if x["start"] < b and (x["end"] or b) > a]
            last_cands = ([acts[-1]] if acts else []) + [s[1] for s in spans]
            last = max(last_cands) if last_cands else None
            tail = (b - (last or a)).total_seconds() / 3600 if covered and not ongoing else None
            runs.append({"a": a, "b": b, "covered": covered, "ongoing": ongoing, "last": last, "tail": tail})
        BUFFER_H = 1.0
        # The activity of the last days can also arrive late, so the conclusions about the pause leave them out too.
        settled_end = win1 - timedelta(days=SETTLE_DAYS)
        old_runs = [r for r in runs if r["b"] <= settled_end]
        cov_runs = [r for r in old_runs if r["covered"] and r["last"] is not None]
        pause_evaluable = bool(cov_runs and hourly > 0)
        pause_needs = [text for text, known in (("the starts and pauses of the capacity", (sources.get("activity_log") or {}).get("status") == "ok"),
                                                ("the Fabric activity", act_ok > 0), ("all the Spark sessions", spark_known)) if not known]
        pause_reason = (f"It needs {and_list(pause_needs)}" + (", and the capacity is paused now: run the report with the capacity on." if asleep else ".") if pause_needs else
                        "No Fabric capacity was found in the subscriptions that were read." if not focus_rid else
                        "The capacity was not on in the period." if not focus_iv else
                        "No start-to-pause interval of the settled days has recorded activity and complete activity data." if not cov_runs else
                        "A reservation covers the capacity, so a pause does not reduce its cost." if reserved and hourly <= 0 else
                        "There is no valid price per hour to estimate the saving.")
        # Spark is read only in the workspaces that the identity can open: the others on this capacity could be running a session.
        blind_ws = sum(1 for w in workspaces if focus_pbi_id and ws_cap.get((w.get("id") or "").lower()) == focus_pbi_id and (w.get("id") or "").lower() not in allowed)
        blind_note = f" Spark was not read in {count(blind_ws, 'other workspace')} of this capacity: check {'it' if blind_ws == 1 else 'them'} before you pause." if blind_ws else ""
        unread_runs = sum(not r["covered"] for r in old_runs)
        silent_runs = sum(r["covered"] and r["last"] is None for r in old_runs)
        tail_h = sum(r["tail"] or 0 for r in cov_runs)
        tail_save_h = sum(max((r["tail"] or 0) - BUFFER_H, 0) for r in cov_runs)
        tail_save = tail_save_h * hourly
        per_month = 30.0 / len(settled_days)
        whatif = []
        for H in range(17, 24) if pause_evaluable else ():
            saved, conflicts, days_hit = 0.0, 0, 0
            for r in cov_runs:
                stop = floor_day(r["b"]) + timedelta(hours=H)
                if r["b"] <= stop:
                    continue
                st = max(r["a"], stop)
                saved += (r["b"] - st).total_seconds() / 3600
                days_hit += 1
                if (r["last"] and r["last"] > stop):
                    conflicts += 1
            whatif.append({"hour": H, "saved_h": saved, "save": saved * hourly, "days": days_hit, "conflicts": conflicts})
        safe = [w for w in whatif if w["conflicts"] == 0 and w["saved_h"] > 0]
        best_safe = max(safe, key=lambda w: w["saved_h"]) if safe else None
        suspend_hour_med = sorted(t.hour + t.minute / 60 for t in susp_times)[len(susp_times) // 2] if susp_times else None

        # ---------------------------------------------------------------- reservation and size (public prices and hours on)
        settled_on = sum(on_day.get(k, 0.0) for k in settled_days)
        settled_uptime = settled_on / (24 * len(settled_days))
        payg_year_cu = price_cu * 8760
        breakeven = {y: (v / payg_year_cu) for y, v in res.items()} if payg_year_cu and hours_known and not reserved else {}
        cost_src = sources.get("cost") or {}
        cost_http = cost_src.get("http")
        fabric_keys = ("workspaces", "items", "capacities", "activity")
        fabric_denied = any((sources.get(k) or {}).get("status") == "denied" for k in fabric_keys)
        fabric_off = fabric_denied and not any(was_read(k) for k in fabric_keys)
        no_subs = (sources.get("subscriptions") or {}).get("status") in ("pending", "denied")
        n_subs = len(raw.get("subscriptions") or [])
        read_subs = ("the subscription" if n_subs == 1 else f"the {n_subs} subscriptions") + (" of the configuration" if SUBSCRIPTION_IDS else " that the agent can read")
        # Capacities that Fabric lists and that are not there or in the bill. A trial, Premium Per User and one that was deleted have no bill.
        in_azure = {(a.get("name") or "").lower() for a in arm_caps} | {rid.rsplit("/", 1)[-1] for rid in cap_cost}
        unseen = [c for c in pbi_caps if (c.get("name") or "").lower() not in in_azure and not re.match("FT|PP", c.get("sku") or "", re.I) and not re.search("delet|invalid|fail", c.get("state") or "", re.I)]
        arm_src = sources.get("arm") or {}
        azure_listed = arm_src.get("status") == "ok" or arm_src.get("http") in (401, 403)  # after any other error, a capacity can be there
        unseen_paid = [c for c in unseen if is_paid_sku(c.get("sku"))] if azure_listed else []
        only_one = len(unseen_paid) == 1
        its = "its" if only_one else "their"

        def caps_text(caps):
            return and_list([f"{c.get('name') or 'without a name'} ({c.get('sku') or 'size not known'})" for c in caps[:3]] + ([f"{len(caps) - 3} more"] if len(caps) > 3 else []))

        def no_azure_bill(caps):
            return f"{caps_text(caps)} {'has' if len(caps) == 1 else 'have'} no bill in Azure as a Fabric capacity (F), so {'its' if len(caps) == 1 else 'their'} cost is not in this report."

        # Cost Management can answer without a single row. That is a zero only when it is known that no capacity could have a cost. If not, the cost is not known.
        bill_gap = cost_short = ""
        if cost_src.get("status") == "ok" and not crow:
            if unseen_paid:
                bill_gap = f"{'The capacity' if only_one else 'The capacities'} {caps_text(unseen_paid)} {'is' if only_one else 'are'} not in {read_subs}."
                cost_short = "The capacity is in another subscription"
            elif hours_known and on_hours > 0:
                bill_gap = f"Azure has not given the cost of the {fn(on_hours, 0 if on_hours >= 10 else 1)} hours that the capacity was on: it can take up to 48 hours."
                cost_short = "Azure has not published it yet"
            elif not was_read("capacities") or unseen and not azure_listed:
                bill_gap = f"There is no Fabric cost in {read_subs}" + (", and Azure did not give the list of capacities." if was_read("capacities") else "." if fabric_denied else ", and Fabric did not give the list of capacities.")
                cost_short = "No Fabric cost where the agent can read"
            elif unseen:
                bill_gap = no_azure_bill(unseen)
                cost_short = "Not billed in Azure as Fabric"
        if bill_gap:
            cost_src.update(status="partial", note=bill_gap)
        # With a bill, a capacity that is not in it is a part of the cost that is missing: the total and its split are only about the rest.
        cost_without = "" if bill_gap else caps_text(unseen_paid)
        not_read_why = f"{its} subscription is not in the configuration" if SUBSCRIPTION_IDS else f"the agent cannot read {its} subscription"
        if cost_without and arm_src.get("status") == "ok":
            arm_src.update(status="partial", note=f"The cost of {cost_without} is missing: {not_read_why}")
        cost_ok = cost_src.get("status") == "ok"
        # Before the approval of Fabric, or if its list fails, nobody knows whether there are more capacities in other subscriptions.
        caps_complete = (sources.get("capacities") or {}).get("status") == "ok"
        more_caps = cost_ok and bool(crow) and not caps_complete
        NOT_PAID = "not on a paid capacity"
        azure_ids = {**{rid.rsplit("/", 1)[-1]: rid for rid in cap_cost}, **{(a.get("name") or "").lower(): (a.get("id") or "").lower() for a in arm_caps}}
        gone_rids = [rid for rid, _ in cap_cost.most_common() if caps_complete and rid not in cap_by_rid and rid.rsplit("/", 1)[-1] not in listed_caps]  # deleted in the period
        first_rid = next((rid for rid, _ in cap_cost.most_common() if rid not in gone_rids), "")

        def payer(cid):
            """What pays the work of a capacity, and the ID in Azure of that capacity. "bill": the bill of this report. "gone": this bill, of a capacity that Fabric no longer lists.
            "none": nothing, because it is a trial, Premium Per User or no capacity at all. "other": a bill that is not here."""
            if cid is None:  # the workspace is not in the inventory, so nobody knows where it ran
                return "bill", first_rid
            cap, name = capacity_of(cid)
            # Without a capacity, the activity log gives the one that Microsoft shares, which Fabric does not list: "Shared On Premium - Reserved" or "Reserved Capacity for Pro Workspaces".
            if not cid.strip("0-") or re.match("FT|PP", cap.get("sku") or "", re.I) or not cap and re.match(r"shared (on premium|capacity)\b|reserved capacity for pro\b|premium per user|trial", name, re.I):
                return "none", ""
            if not cap and not name:
                return ("gone" if gone_rids else "other", "") if caps_complete else ("bill", first_rid)
            rid = azure_ids.get(name.lower())
            return ("other", "") if not rid else ("gone" if rid in gone_rids else "bill", rid)

        def work_cost(cost, pays):
            """The cost of some work: NOT_PAID when nothing of it ran on a paid capacity, and None when it is not known."""
            if cost >= 0.005 or pays <= {"bill"}:
                return cost
            return NOT_PAID if pays == {"none"} else cost if pays == {"bill", "none"} else None

        amount = lambda cost: cost if isinstance(cost, (int, float)) else 0.0
        all_of = lambda sets: set().union(*sets)
        for x in work_ev + livy:
            x["at"] = x["cap"] or ws_cap.get(x["ws"])
        pays_of = {cid: payer(cid) for cid in {None, *ws_cap.values(), *(x["at"] for x in work_ev + livy)}}
        ws_pays = defaultdict(set, {wid: {pays_of[cid][0]} for wid, cid in ws_cap.items()})
        for x in work_ev + livy:
            x["pay"], x["rid"] = pays_of[x["at"]]
            ws_pays[x["ws"]].add(x["pay"])
        # The first action says who has to approve the access. If the cost is not known for that reason, the report starts with it.
        need_fabric = fabric_denied and (fabric_off or not was_read("capacities"))
        need_azure = not cost_ok and (no_subs or cost_http in (401, 403) or bool(bill_gap and unseen_paid))
        cost_short = cost_short or ("The agent has no access to it" if need_azure else "Not available in this run")
        cost_fact, cost_next = ((bill_gap, "") if bill_gap else ("The agent cannot read any Azure subscription.", "") if no_subs else
                                ("Azure Cost Management limited the requests (HTTP 429).", "Run the report again in a few minutes.") if cost_http == 429 else
                                (f"Cost access was denied (HTTP {cost_http}).", "Check the read roles on the subscription.") if cost_http in (401, 403) else
                                (f"Azure Cost Management did not return costs (HTTP {cost_http or 'no response'}).", "Run the report again in a few minutes."))
        cost_why = f"{cost_fact} {cost_next}".strip()
        annual_payg_cu = (cu_cost_focus * 365.0 / len(settled_days) if cost_ok and cu_cost_focus > 0 else
                          hourly * settled_on * 365.0 / len(settled_days) if hourly and hours_known else None)
        annual_res = {y: focus_cu * v for y, v in res.items()}
        avg_cu_on = (cu_consumed / on_billed_hours) if on_billed_hours else 0
        peak_day = max(billed_days, key=lambda x: x["consumed"] / max(x["on_h"], 0.1), default=None)
        peak_day_avg = (peak_day["consumed"] / max(peak_day["on_h"], 0.1)) if peak_day else 0
        sizes = []
        s = focus_cu // 2
        while cost_ok and hours_known and hourly and peak_day and s >= 2 and len(sizes) < 3:
            sizes.append({"sku": f"F{s}", "cu": s, "save_month": on_billed_hours * (focus_cu - s) * price_cu * 30.0 / len(settled_days),
                          "peak_load": peak_day_avg / s, "avg_load": avg_cu_on / s})
            s //= 2

        # ---------------------------------------------------------------- why the cost changed: the settled days against the same weekdays just before
        before_days = [(read0 + timedelta(days=i)).strftime("%Y%m%d") for i in range(len(settled_days))]

        def money_of(days):
            rows = [c for c in every_row if c["date"] in days]
            own = [c for c in rows if c["rid"] == focus_rid]
            work = [c for c in own if meter_cat(c["meter"]) not in ("storage", "overage")]
            part = lambda cat: sum(c["cost"] for c in own if meter_cat(c["meter"]) == cat)
            return {"cost": sum(c["cost"] for c in rows), "cu_cost": sum(c["cost"] for c in work), "cu": sum(c["qty"] for c in work), "storage": part("storage"), "overage": part("overage"),
                    "others": sum(c["cost"] for c in rows if c["rid"] != focus_rid), "hours": sum(on_day.get(k, 0.0) for k in days)}

        change = None
        if cost_ok and first_day == read0 and settled_days:
            now_, old_ = money_of(settled_days), money_of(before_days)
            delta = now_["cost"] - old_["cost"]
            effects = []
            if min(now_["cu"], old_["cu"]) > 0.5:
                p1, p0 = now_["cu_cost"] / now_["cu"], old_["cu_cost"] / old_["cu"]
                if hours_known and min(now_["hours"], old_["hours"]) > 0.5:
                    s1, s0 = now_["cu"] / now_["hours"], old_["cu"] / old_["hours"]
                    effects += [("hours", (now_["hours"] - old_["hours"]) * s0 * p0), ("size", now_["hours"] * (s1 - s0) * p0)]
                else:
                    effects.append(("cu", (now_["cu"] - old_["cu"]) * p0))
                effects.append(("price", now_["cu"] * (p1 - p0)))
            else:
                effects.append(("hours", now_["cu_cost"] - old_["cu_cost"]))
            effects += [(key, now_[key] - old_[key]) for key in ("overage", "storage", "others")]
            small = max(0.5, 0.005 * max(now_["cost"], old_["cost"]))
            shown = sorted((e for e in effects if abs(e[1]) >= small), key=lambda e: -abs(e[1]))
            change = {"now": now_, "before": old_, "delta": delta, "pct": delta / old_["cost"] if old_["cost"] > 0.5 else None, "effects": shown}
        # The starts and pauses of a normal day are routine. What explains the cost is what was different: a night without a pause, a start by
        # somebody else, another size or a new capacity.
        whole = [(a, b) for a, b in every_iv if a > first_day and b < win1]
        lengths = sorted((b - a).total_seconds() / 3600 for a, b in whole)
        usual_length = lengths[len(lengths) // 2] if len(lengths) >= 5 else None
        starters = Counter(pkey(who) for op, _, who in every_op if op == "resume")
        usual_starter = next((who for who, n in starters.most_common(1) if n >= 5 and n >= 0.6 * sum(starters.values())), None)
        by_op = {op: [(t, who) for op_, t, who in every_op if op_ == op] for op in ("resume", "suspend")}
        moves = []
        for r in resizes:
            moves.append({"t": r["t"] or datetime.strptime(r["day"], "%Y%m%d").replace(tzinfo=timezone.utc), "exact": bool(r["t"]), "kind": "size", "what": f"Size changed from F{r['from']} to F{r['to']}" + (f", some time after {dmon(datetime.strptime(r['after'], '%Y%m%d'))}" if r.get("after") else ""),
                          "who": r["who"], "did": "changed by", "hours": None, "cost": None})
        if focus_created:
            moves.append({"t": focus_created, "exact": True, "kind": "created", "what": "The capacity was created", "who": "", "did": "", "hours": None, "cost": None})
        for a, b in focus_iv if hours_known else ():
            a = next((x for x, y in every_iv if y == b), a)
            hours, rate = (b - a).total_seconds() / 3600, cu_of(b.strftime("%Y%m%d") if b < win1 else all_days[-1]) * price_cu
            started = next((who for t, who in by_op["resume"] if t == a), None)
            paused = next((who for t, who in by_op["suspend"] if t == b), None)
            long_ = usual_length and hours - usual_length >= max(3, 0.25 * usual_length)
            odd = usual_starter and started is not None and pkey(started) != usual_starter
            if long_ or odd:
                what = " ".join(x for x in (f"Started outside the routine: {plabel(usual_starter)} usually does it." if odd else "", f"Not paused for {hours:.1f} h: it is usually on for {usual_length:.1f} h." if long_ else "") if x)
                moves.append({"t": a, "until": b, "exact": True, "kind": "start" if odd else "no pause", "what": what.rstrip("."), "who": started if odd else paused or "", "did": "started by" if odd else "paused by", "hours": hours,
                              "cost": (hours if odd else hours - usual_length) * rate})
        moves.sort(key=lambda m: (m["kind"] not in ("size", "created"), -(m["cost"] or 0), m["t"]))
        author = lambda m: f"{m['did']} {plabel(pkey(m['who']))}" if m["who"] else "still on" if m.get("until") == win1 else ""

        # ---------------------------------------------------------------- Spark notebooks
        nb = {}
        for x in livy:
            key = (x["ws"], x["item"])
            n = nb.setdefault(key, {"ws": x["ws"], "item": x["item"], "sessions": 0, "sched": 0, "pipe": 0, "failed": 0, "run": 0.0, "billed": Counter(), "pays": set(),
                                    "queued": 0.0, "users": Counter(), "first": None, "last": None})
            n["sessions"] += 1
            n["sched"] += x["sched"]
            n["pipe"] += x["pipe"]
            n["failed"] += x["state"].lower() == "failed"
            n["run"] += x["run"]
            if x["pay"] == "bill":
                n["billed"][x["rid"]] += x["run"]
            n["pays"].add(x["pay"])
            n["queued"] += x["queued"]
            n["users"][x["user"]] += 1
            if x["start"]:
                n["first"] = min(n["first"] or x["start"], x["start"])
                n["last"] = max(n["last"] or x["start"], x["start"])
        spark_cost = cat_cost.get("spark", 0.0)
        nb_list = sorted(nb.values(), key=lambda n: -n["run"])
        cap_cat = defaultdict(Counter)  # the bill of each capacity, by type of use
        for c in crow:
            cap_cat[c["rid"]][meter_cat(c["meter"])] += c["cost"]
        spark_run = Counter()
        for x in livy:
            if x["pay"] == "bill":
                spark_run[x["rid"]] += x["run"]

        def spark_part(seconds):
            """The part of the Spark cost of some sessions. seconds: their running time on each capacity."""
            return sum((cap_cat[rid]["spark"] * (run / spark_run[rid]) for rid, run in seconds.items() if spark_run[rid]), 0.0)
        for n in nb_list:
            n["share"] = n["run"] / livy_total_s if livy_total_s else 0
            n["cost"] = work_cost(spark_part(n["billed"]), n["pays"])
        livy_failed = [x for x in livy if x["state"].lower() == "failed"]

        # ---------------------------------------------------------------- chargeback by workspace (meter cost x usage signal)
        DRIVER = {"spark": "seconds that each Spark session ran", "ai": "AI, Copilot and data agent requests",
                  "iq": "Ontology and Graph operations", "rti": "Eventhouse, Eventstream and KQL operations",
                  "db": "Warehouse and SQL operations", "pbi": "Power BI operations",
                  "df": "pipeline and dataflow operations", "api": "function and API calls"}
        # The bill of each capacity is shared among the work that ran on it, and never with the work of another one.
        drv = defaultdict(Counter)  # (capacity, type of use): use of each workspace
        for x in livy:
            if x["pay"] == "bill":
                drv[x["rid"], "spark"][x["ws"] or "?"] += x["run"]
        for e in work_ev:
            if e["cat"] in DRIVER and e["cat"] != "spark" and e["pay"] == "bill":
                drv[e["rid"], e["cat"]][e["ws"] or "?"] += 1
        drv_tot = {key: sum(w.values()) for key, w in drv.items()}
        alloc, cap_direct, unassigned = defaultdict(Counter), defaultdict(Counter), Counter()
        for rid, cats in cap_cat.items():
            for cat, cost in cats.items() if rid not in gone_rids else ():
                if cat in DRIVER and drv_tot.get((rid, cat)):
                    for ws, v in drv[rid, cat].items():
                        part = cost * v / drv_tot[rid, cat]
                        alloc[ws][cat] += part
                        cap_direct[rid][ws] += part
                elif cat != "idle":
                    unassigned[cat] += cost
        direct_ws = {ws: sum(c.values()) for ws, c in alloc.items()}
        direct_total = sum(v for ws, v in direct_ws.items() if ws != "?")
        known_direct = {rid: sum(v for ws, v in w.items() if ws != "?") for rid, w in cap_direct.items()}
        idle_unshared = sum(cats["idle"] for rid, cats in cap_cat.items() if rid not in gone_rids and not known_direct.get(rid))
        ws_ev = Counter(e["ws"] for e in work_ev if e["ws"])
        ws_ai = Counter(e["ws"] for e in work_ev if e["ws"] and e["cat"] == "ai")
        ws_spark = Counter()
        for x in livy:
            ws_spark[x["ws"]] += x["run"] / 3600
        ws_items = Counter((i.get("ws") or "").lower() for i in items)
        cb = []
        for w in workspaces:
            wid = (w.get("id") or "").lower()
            cid = ws_cap.get(wid, "")
            d_ = direct_ws.get(wid, 0.0)
            idle_share = sum((cap_cat[rid]["idle"] * (w[wid] / known_direct[rid]) for rid, w in cap_direct.items() if known_direct[rid] and wid in w), 0.0)
            cb.append({"id": wid, "name": ws_name.get(wid) or w.get("name") or wid, "type": w.get("type") or "", "cap": (pcap.get(cid) or {}).get("name") or ("Capacity not known" if cid else "Not on a capacity"),
                       "sku": (pcap.get(cid) or {}).get("sku") or "", "items": ws_items.get(wid, 0), "events": ws_ev.get(wid, 0),
                       "ai": ws_ai.get(wid, 0), "spark_h": ws_spark.get(wid, 0.0), "direct": d_, "idle": idle_share,
                       "total": d_ + idle_share, "by_cat": alloc.get(wid, Counter()), "pays": ws_pays[wid]})
        cb.sort(key=lambda r: (-r["total"], -r["events"], r["name"].lower()))
        no_ws_cost = sum(alloc.get("?", Counter()).values())
        unassigned_total = sum(unassigned.values())
        # The report can run while the capacity is paused, for example early in the morning. With a cost in the period, it is a paid one too.
        cost_by_name = {(a.get("name") or "").lower(): cap_cost.get((a.get("id") or "").lower(), 0.0) for a in arm_caps}
        paid_caps = {(c.get("id") or "").lower() for c in pbi_caps if is_paid_sku(c.get("sku")) and ((c.get("state") or "").lower() == "active" or cost_by_name.get((c.get("name") or "").lower(), 0) > 0.005)}
        # Spark is read only in the workspaces that the identity can open, so only there can the absence of use be stated.
        idle_ws = [r for r in cb if absence_ok and r["id"] in allowed and r["events"] == 0 and r["spark_h"] == 0 and ws_cap.get(r["id"]) in paid_caps and r["type"] != "Personal"]

        # ---------------------------------------------------------------- access and use by group
        # The unused part of a capacity goes with its own work. The factor of the first one is applied to every sum, and here is the difference of the others.
        idle_rate = {rid: cap_cat[rid]["idle"] / known for rid, known in known_direct.items() if known}
        idle_factor = idle_rate.get(first_rid, 0.0)
        idle_weight = lambda rid: (1 + idle_rate.get(rid, 0.0)) / (1 + idle_factor)
        item_direct = Counter()
        ires_ops, ires_cost, ires_last = defaultdict(Counter), defaultdict(Counter), defaultdict(dict)
        ires_pays, item_pays = defaultdict(lambda: defaultdict(set)), defaultdict(set)
        for e in work_ev:
            if not discovering and e["ws"] not in allowed:
                continue
            c_ = e["cat"]
            share = cap_cat[e["rid"]][c_] / drv_tot[e["rid"], c_] * idle_weight(e["rid"]) if c_ != "spark" and drv_tot.get((e["rid"], c_)) else 0.0
            if e["it"]:
                item_direct[(e["ws"], e["it"].lower())] += share
            _rk = (e["ws"], e["it"] or "(no item)")
            ires_ops[e["k"]][_rk] += 1
            ires_cost[e["k"]][_rk] += share
            ires_pays[e["k"]][_rk].add(e["pay"])
            item_pays[(e["ws"], e["it"].lower())].add(e["pay"])
            ires_last[e["k"]][_rk] = max(ires_last[e["k"]].get(_rk, e["t"]), e["t"])
        for x in livy:
            sh = cap_cat[x["rid"]]["spark"] * x["run"] / drv_tot[x["rid"], "spark"] * idle_weight(x["rid"]) if drv_tot.get((x["rid"], "spark")) else 0.0
            item_direct[(x["ws"], (x["item"] or "").lower())] += sh
            _rk = (x["ws"], x["item"] or "(no item)")
            ires_ops[x["user"]][_rk] += 1
            ires_cost[x["user"]][_rk] += sh
            ires_pays[x["user"]][_rk].add(x["pay"])
            item_pays[(x["ws"], (x["item"] or "").lower())].add(x["pay"])
            if x["start"]:
                ires_last[x["user"]][_rk] = max(ires_last[x["user"]].get(_rk, x["start"]), x["start"])
        cb_by_id = {r["id"]: r for r in cb}

        def blind(wid, role):
            """Whether somebody with this role could have run Spark in a workspace where the sessions were not read. A viewer cannot run it."""
            return wid not in allowed and ws_cap.get(wid, "not known") != "" and (role or "").lower() != "viewer"

        item_ops, ws_ops = Counter((e["ws"], e["it"].lower()) for e in work_ev if e["it"]), Counter()
        for (wid, _), n_ in item_ops.items():
            ws_ops[wid] += n_
        grp = {}
        people = {}
        for a in access:
            wid, pt = a["ws"], a["ptype"]
            where = ("ws", wid) if not a["item_id"] else ("it", wid, (a["item"] or "").lower(), a["item"] or "", a["item_type"] or "")
            if pt == "Group":
                group_key = a["gid"] or a["name"].lower()
                g = grp.setdefault(group_key, {"id": a["gid"], "name": a["name"] if a["name"] and (show_ids or "@" not in a["name"]) else alias("Group", group_key), "ws": {}, "items": {},
                                                                 "technical": (a["name"] or "").lower() == AGENT_ACCESS_GROUP.lower()})
                if where[0] == "ws":
                    g["ws"][wid] = a["right"]
                else:
                    g["items"][(wid, where[2])] = (where[3], where[4], a["right"])
            elif pt == "User" and a["email"]:
                p_ = people.setdefault(a["email"], {"via": set(), "ws": set(), "items": set(), "created": None, "blind": False})
                p_["via"].add("direct")
                p_["blind"] = p_["blind"] or where[0] == "ws" and blind(wid, a["right"])
                (p_["ws"] if where[0] == "ws" else p_["items"]).add(wid if where[0] == "ws" else (wid, where[2]))
        members_known = bool(gmembers)
        for g in grp.values():
            mem = gmembers.get(g["id"]) if g["id"] else None
            g["members"], g["blind"] = mem, sum(blind(wid, role) for wid, role in g["ws"].items())
            if mem is not None and not g["technical"]:
                for m in mem:
                    if not m["upn"]:
                        continue
                    p_ = people.setdefault(m["upn"], {"via": set(), "ws": set(), "items": set(), "created": None, "blind": False})
                    p_["via"].add(g["name"])
                    p_["blind"] = p_["blind"] or g["blind"] > 0
                    p_["ws"].update(g["ws"])
                    p_["items"].update(g["items"])
                    p_["created"] = p_["created"] or P(m.get("created"))
            exp_ws = sum(cb_by_id[w]["total"] for w in g["ws"] if w in cb_by_id)
            exp_it = sum(item_direct.get(k, 0.0) for k in g["items"] if k[0] not in g["ws"]) * (1 + idle_factor)
            g["exposure"] = work_cost(exp_ws + exp_it, all_of([*(ws_pays[w] for w in g["ws"]), *(item_pays.get(k) or {pays_of[ws_cap.get(k[0])][0]} for k in g["items"])]))
            g["item_ops"] = sum(ws_ops[w] for w in g["ws"]) + sum(item_ops[k] for k in g["items"] if k[0] not in g["ws"])
            if mem is not None:
                upns = {m["upn"] for m in mem if m["upn"]}
                g["n_members"] = len(upns)
                g["new"] = sum(1 for m in mem if P(m.get("created")) and win0 <= P(m.get("created")) < win1)

                def _in_scope(rk, g=g):
                    return rk[0] in g["ws"] or (rk[0], rk[1].lower()) in g["items"]
                gr_ops, gr_cost, mdet = Counter(), Counter(), []
                for u in upns:
                    own = [rk for rk in ires_ops.get(u, {}) if _in_scope(rk)]
                    if not own:
                        continue
                    for rk in own:
                        gr_ops[rk] += ires_ops[u][rk]
                        gr_cost[rk] += ires_cost[u][rk]
                    top = sorted(own, key=lambda rk: (-ires_cost[u][rk], -ires_ops[u][rk]))[:5]
                    mdet.append({"k": u, "ops": sum(ires_ops[u][rk] for rk in own),
                                 "cost": work_cost(sum(ires_cost[u][rk] for rk in own) * (1 + idle_factor), all_of(ires_pays[u][rk] for rk in own)),
                                 "top": [(rk, ires_ops[u][rk], work_cost(ires_cost[u][rk] * (1 + idle_factor), ires_pays[u][rk])) for rk in top]})
                mdet.sort(key=lambda r: (-amount(r["cost"]), -r["ops"], r["k"]))
                g["res"] = sorted(((rk, gr_ops[rk], work_cost(gr_cost[rk] * (1 + idle_factor), all_of(ires_pays[u][rk] for u in upns if rk in ires_pays[u]))) for rk in gr_ops), key=lambda t: (-amount(t[2]), -t[1]))
                g["mdetail"] = mdet
                g["member_ops"] = sum(m["ops"] for m in mdet)
                g["member_cost"] = work_cost(sum(amount(m["cost"]) for m in mdet), all_of(ires_pays[u][rk] for u in upns for rk in gr_ops if rk in ires_pays[u]))
                g["active"] = len(mdet)
            else:
                g["n_members"] = g["active"] = g["member_ops"] = g["member_cost"] = g["new"] = None
                g["res"] = g["mdetail"] = None
        grp_list = sorted([g for g in grp.values() if not g["technical"]], key=lambda g: (-amount(g["member_cost"]), -amount(g["exposure"]), g["name"].lower()))
        grp_tech = [g for g in grp.values() if g["technical"]]
        # Without its members, a group that can run Spark where it was not read could have anybody in it.
        any_member = any(g["blind"] and g["members"] is None and not g["technical"] for g in grp.values())
        people_list = []
        for upn, p_ in people.items():
            own = [rk for rk in ires_ops.get(upn, {}) if rk[0] in p_["ws"] or (rk[0], rk[1].lower()) in p_["items"]]
            ops = sum(ires_ops[upn][rk] for rk in own)
            new = bool(p_["created"] and win0 <= p_["created"] < win1)
            people_list.append({"k": upn, "via": sorted(p_["via"], key=lambda v: (v != "direct", v.lower())), "n_ws": len(p_["ws"]), "n_items": len(p_["items"]),
                                "ops": ops, "cost": work_cost(sum(ires_cost[upn][rk] for rk in own) * (1 + idle_factor), all_of(ires_pays[upn][rk] for rk in own)),
                                "last": max((ires_last[upn][rk] for rk in own if rk in ires_last[upn]), default=None), "new": new,
                                "top": [(rk, ires_ops[upn][rk], work_cost(ires_cost[upn][rk] * (1 + idle_factor), ires_pays[upn][rk]))
                                        for rk in sorted(own, key=lambda rk: (-ires_cost[upn][rk], -ires_ops[upn][rk]))[:3]],
                                "created": p_["created"], "blind": p_["blind"] or any_member})
        people_list.sort(key=lambda r: (r["ops"] == 0, -r["ops"], r["k"]))
        no_activity = [r for r in people_list if absence_ok and not r["ops"] and not r["blind"]]
        not_known = sum(1 for r in people_list if absence_ok and not r["ops"] and r["blind"])  # they can run Spark where it was not read
        new_people = [r for r in people_list if r["new"]]
        gm_src = sources.get("group_members") or {}

        # ---------------------------------------------------------------- who answers for each action
        group_tags = {(g["sub"], g["rg"]): g["tags"] for g in raw.get("group_tags") or []}
        sub_tags = {x["id"]: x.get("tags") for x in raw.get("subscriptions") or []}

        group_names = {(a.get("name") or "").casefold() for a in access if a.get("ptype") == "Group"}

        def owner_name(value, kind):
            """The owner that a tag says. With names hidden, somebody of this tenant keeps the alias of the rest of the report. A tag for a team, a cost center or a
            department (kind 1 to 3) says what it is; one for an owner can have any name, so what does not say that it is a team stays hidden too."""
            key, words = value.casefold(), words_of(value)
            if show_ids:
                return value
            person = person_in(value) or ("" if kind else by_name.get(key) or logins.get(key) or (key if key in people_names or guid.search(value) else ""))
            if person or kind:
                return alias("Person", person) if person else hide(value)
            team = any(w in TEAM_WORDS for w in words) and all(w in TEAM_WORDS or w.isdigit() for w in words) or key in group_names
            return value if team else alias("Owner", key)

        def tag_name(tag):
            """The name of a tag. With names hidden, only its usual words: some have the name of the owner in it."""
            if show_ids:
                return tag
            if person_in(tag) or guid.search(tag):
                return "…"
            parts = re.split(r"(?<=[a-zà-ÿ])(?=[A-ZÀ-Ý])|(?<=[^\W_])(?=[\W_])|(?<=[\W_])(?=[^\W_])", tag)  # WorkloadOwner has two words
            usual = lambda part: all(w in TEAM_WORDS or w in TAG_WORDS or w.isdigit() and len(w) < 4 for w in words_of(part))
            return re.sub(r"…(?:[\W_]*…)+", "…", "".join(part if usual(part) else "…" for part in parts))

        def owner_of(cap):
            """Owner of a capacity by its own tags or, without them, by the ones of its resource group or its subscription. None when no tag says it."""
            places = [(cap.get("tags"), "", cap.get("name")), (group_tags.get((cap.get("sub"), (cap.get("rg") or "").lower())), "resource group ", cap.get("rg")),
                      (sub_tags.get(cap.get("sub")), "subscription ", cap.get("sub_name"))]
            found = [(owner_tags(tags), what, str(place or "")) for tags, what, place in places]
            for kind in range(len(OWNER_WORDS)):
                for tags, what, place in found:
                    if kind in tags:
                        tag, value, _ = tags[kind]
                        name = owner_name(value, kind)
                        where = name if name != value and contains(words_of(place), words_of(value)) else hide(place)  # a subscription with the name of its owner
                        return {"name": name, "source": f"tag {tag_name(tag)} of {what}{where}"}
            return None

        ws_admins = defaultdict(list)
        for g in grp_list:
            for wid, role in g["ws"].items():
                if (role or "").lower() == "admin":
                    ws_admins[wid].append(g["name"])

        def owner_in(workspace_ids):
            """The group that administers a workspace, when an action is about only one. Fabric has no owner tags in these APIs."""
            ids = set(workspace_ids)
            names_ = ws_admins.get(next(iter(ids)), []) if len(ids) == 1 else []
            return {"name": ", ".join(names_[:2]), "source": f"admin group of {ws_name.get(next(iter(ids))) or 'the workspace'}"} if names_ else False

        # ---------------------------------------------------------------- who: principals, items, heatmap
        princ = {}
        for e in evs:
            p = princ.get(e["k"])
            if p is None:
                p = princ[e["k"]] = {"k": e["k"], "kind": e["kind"], "events": 0, "work": 0, "days": set(), "cats": Counter(),
                                     "acts": Counter(), "items": Counter(), "ws": Counter(), "first": e["t"], "last": e["t"]}
            p["events"] += 1
            p["work"] += e["work"]
            p["days"].add(e["t"].date())
            p["cats"][e["cat"]] += 1
            p["acts"][e["a"]] += 1
            if e["it"]:
                p["items"][e["it"]] += 1
            if e["ws"]:
                p["ws"][e["ws"]] += 1
            p["first"], p["last"] = min(p["first"], e["t"]), max(p["last"], e["t"])
        for x in livy:
            p = princ.setdefault(x["user"], {"k": x["user"], "kind": pkind(x["user"]), "events": 0, "work": 0, "days": set(), "cats": Counter(),
                                             "acts": Counter(), "items": Counter(), "ws": Counter(), "first": x["start"], "last": x["start"]})
            p.setdefault("spark_h", 0.0)
            p["spark_h"] = p.get("spark_h", 0.0) + x["run"] / 3600
            p["nb"] = p.get("nb", 0) + 1
        humans = sorted([p for p in princ.values() if p["kind"] in ("user", "app")], key=lambda p: -(p["work"] + p.get("nb", 0)))
        nonhuman = sorted([p for p in princ.values() if p["kind"] not in ("user", "app")], key=lambda p: -p["events"])
        item_use = {}
        for e in work_ev:
            if not e["it"]:
                continue
            key = (e["ws"], e["it"])
            r = item_use.setdefault(key, {"ws": e["ws"], "it": e["it"], "itt": e["itt"], "n": 0, "cats": Counter(), "users": set(), "last": e["t"]})
            r["n"] += 1
            r["cats"][e["cat"]] += 1
            r["users"].add(e["k"])
            r["last"] = max(r["last"], e["t"])
        top_items = sorted(item_use.values(), key=lambda r: -r["n"])[:15]
        heat = [[0] * 24 for _ in range(7)]
        for e in work_ev:
            heat[e["t"].weekday()][e["t"].hour] += 1
        heat_max = max((max(r) for r in heat), default=0)

        # ---------------------------------------------------------------- inventory & governance
        item_types = Counter(i.get("type") or "?" for i in items)
        stale_cut = win1 - timedelta(days=90)
        stale_items = [i for i in items if (P(i.get("updated")) or win1) < stale_cut]
        stale_types = Counter(i.get("type") or "?" for i in stale_items)
        refs = []
        for r in raw.get("refreshables") or []:
            ls = P(r.get("last_start"))
            age = (win1 - ls).days if ls else None
            # Refreshes of the period, plus the ones that have not run for more than 60 days.
            if ls and not win0 <= ls < win1 and age <= 60:
                continue
            status = (r.get("last_status") or "").lower()
            level = "crit" if status == "failed" else ("warn" if (age is not None and age > 60) else "ok")
            err = "Error detail withheld" if r.get("last_error") else ""
            _rws = r.get("ws") or ""
            _rid = ws_by_name.get(_rws.lower(), "")
            if _rid:
                _rws = ws_name.get(_rid) or _rws
            refs.append({"name": r.get("name") or "", "ws": _rws, "wsid": (r.get("wsid") or _rid).lower(), "kind": r.get("kind") or "", "type": r.get("last_type") or "",
                         "last": ls, "age": age, "status": {"completed": "Succeeded", "failed": "Failed", "disabled": "Disabled", "unknown": "In progress"}.get(status, r.get("last_status") or "—"),
                         "sched": bool(r.get("sched_enabled")), "level": level, "err": err})
        refs.sort(key=lambda r: ({"crit": 0, "warn": 1, "ok": 2}[r["level"]], -(r["age"] or 0)))
        ref_failed = [r for r in refs if r["level"] == "crit"]
        ref_stale = [r for r in refs if r["level"] == "warn"]
        ts = raw.get("tenant_settings") or []
        TS_RULES = [
            ("copilot, ai agents and other ai experiences powered by azure openai", "Turns on Copilot and data agents, the source of the AI cost."),
            ("designated as fabric copilot capacities", "Lets AI use run on its own capacity, which makes chargeback easier."),
            ("users can create fabric items", "Decides who can create items that use paid capacity."),
            ("service principals can access read-only admin apis", "Lets this report read the activity log and the inventory."),
            ("show user data in the fabric capacity metrics", "Shows users in the Capacity Metrics app, useful to check use per person."),
            ("standalone, cross-item power bi copilot", "Copilot across items: it can increase AI use."),
            ("operations agents", "Operations agents use their own AI meters."),
            ("publish to web", "Reports can be made public on the internet."),
            ("guest users can access microsoft fabric", "Guests can use the capacity of the company."),
            ("users can access data stored in onelake with apps external", "Reads from external apps create billable transactions."),
        ]
        ts_rows = []
        for key, why in TS_RULES:
            for s_ in ts:
                if key in (s_.get("title") or "").lower():
                    scope = count(len(s_["groups"]), "security group") if s_.get("groups") else ("Entire organization" if s_.get("enabled") else "—")
                    ts_rows.append({"title": s_.get("title"), "group": s_.get("group"), "enabled": s_.get("enabled"), "scope": scope, "why": why})
                    break
        targets = {(i["ws"], i["id"]) for i in items if i.get("ws") in allowed and i.get("type") in ("Lakehouse", "Warehouse")
                   and guid.fullmatch(i.get("id") or "")}
        ol = [o for o in raw.get("onelake") or [] if (o.get("ws"), o.get("item_id")) in targets]
        ol_ok = [o for o in ol if o.get("http") == 200 and not o.get("truncated") and not o.get("err")
                 and sources["onelake"]["status"] in ("ok", "partial")]
        if sources["onelake"]["status"] == "ok" and (not ol_ok or len(ol_ok) != len(targets)):
            sources["onelake"].update(status="partial", note="Some items were not read completely")
        ol_bytes = sum(o.get("bytes") or 0 for o in ol_ok)
        ol_state = sources["onelake"]["status"]
        ol_summary = ("OneLake sizes: turned off in the configuration" if ol_state == "disabled" else "OneLake sizes: optional, the identity has no permission" if ol_state == "optional" else
                      "OneLake sizes: no items to read" if ol_state == "not_applicable" else "OneLake sizes: not read" if not targets else
                      f"OneLake sizes: {len(ol_ok)} of {len(targets)} items read, names and sizes only")
        # An optional source without permission is a decision and not a gap.
        left_out_sources = [key for key in OPTIONAL_SOURCES if sources[key].get("status") in ("disabled", "optional")]
        checks = [v for key, v in sources.items() if key not in left_out_sources]
        partial = any(v.get("status") not in ("ok", "not_applicable") for v in checks)
        scope_summary = (f"Spark, OneLake and access are read only in the {count(len(allowed), 'workspace')} of the configuration" if not discovering else
                         f"Spark and OneLake are read in the {count(len(allowed), 'workspace')} that the agent identity can open" if allowed else
                         "The agent identity cannot open any workspace yet, so Spark and OneLake are not read")
        ws_on_cap = Counter(ws_cap.values())
        caps_tbl = []
        # Without the Fabric list, the capacities of the subscriptions are still known. Their workspaces and items are not.
        caps_from_azure = not pbi_caps and not was_read("capacities") and bool(arm_caps)
        for c in [dict(a, id="", region=a.get("location")) for a in arm_caps] if caps_from_azure else pbi_caps:
            cid = (c.get("id") or "").lower()
            arm = next((a for a in arm_caps if (a.get("name") or "").lower() == (c.get("name") or "").lower()), None)
            rid = (arm or {}).get("id", "").lower() or next((r for r in cap_cost if r.rsplit("/", 1)[-1] == (c.get("name") or "").lower()), "")
            cost = cap_cost.get(rid, 0.0) if rid else None if c in unseen else 0.0  # None: its bill was not read
            sku = c.get("sku") or ""
            st = c.get("state") or ""
            nws = ws_on_cap.get(cid, 0) if cid and was_read("workspaces") else None
            off, unused = st.lower() in ("suspended", "paused"), False
            if arm and not (arm.get("tags") or {}):
                tagnote = "No tags"
            elif arm:
                tagnote = count(len(arm["tags"]), "tag")
            else:
                tagnote = "Subscription not read" if c in unseen_paid else "No Azure resource found"
            if sku.upper().startswith("FT"):
                find, lvl = "Trial capacity", "info"
            elif sku.upper().startswith("PP"):
                find, lvl = "Premium Per User (a license, not capacity)", "neutral"
            elif cid == focus_pbi_id if cid else (arm or {}).get("id", "").lower() == focus_rid:
                known = ([f"On {pc(uptime, 0)} of the period"] if hours_known else []) + ([f"{pc(util_all, 0)} used"] if cost_ok and cu_billed else []) + (["paused now"] if off else [])
                find, lvl = ", ".join(known) or "Active", "warn" if cost_ok and cu_billed and util_all < 0.3 else "ok"
            elif off and nws == 0 and cost_ok and cost is not None and cost < 0.005:  # to be paused now is not enough: it also has no cost in the period
                find, lvl, unused = "Paused, no workspaces and no cost: still needed?", "warn", True
            elif off:
                find, lvl = "Paused now, with cost in the period" if (cost or 0) >= 0.005 else "Paused", "ok"
            else:
                find, lvl = "Active", "ok"
            if c in unseen_paid:
                find, lvl = find + ". Its cost is not in this report", "warn"
            mcu = re.search(r"(\d+)", sku)
            caps_tbl.append({"name": c.get("name") or "", "sku": sku, "state": st, "region": c.get("region") or "", "admins": c.get("admins"),
                             "ws": nws, "items": sum(1 for i in items if (i.get("cap") or ws_cap.get(i.get("ws")) or "").lower() == cid) if cid and was_read("items") else None, "cost": cost, "tags": tagnote,
                             "finding": find, "lvl": lvl, "unused": unused, "arm": bool(arm), "rg": (arm or {}).get("rg") or "",
                             "hourly_if_on": (int(mcu.group(1)) * price_cu) if mcu and is_paid_sku(sku) else None})
        paused_empty = [c for c in caps_tbl if c["unused"]]
        trials = [c for c in caps_tbl if c["sku"].upper().startswith("FT")]
        untagged = [c for c in caps_tbl if c["arm"] and c["tags"] == "No tags"]
        cm_ws = next((w for w in workspaces if "capacity metrics" in (w.get("name") or "").lower()), None)
        cm_items = [i for i in items if cm_ws and (i.get("ws") or "").lower() == (cm_ws.get("id") or "").lower()]
        cm_installed = bool(cm_ws) and any((i.get("type") or "") in ("SemanticModel", "App") for i in cm_items)

        # ================================================================== 4. LOOK
        def clear(color, alpha):
            """A color of the brand, partly transparent."""
            return "rgba(" + ",".join(str(int(color[n:n + 2], 16)) for n in (1, 3, 5)) + f",{alpha:.2f})"

        C = BRAND_COLORS
        dark = sum(w * int(C["summary_top"][n:n + 2], 16) for w, n in ((0.2126, 1), (0.7152, 3), (0.0722, 5))) < 128  # the warnings of the summary have to be read on it
        BRAND_CSS = BRAND_FONTS["faces"] + ":root{" + ";".join(f"--{name}:{value}" for name, value in {
            "paper": C["page"], "bar": C["bar"], "bar-text": C["bar_text"], "bar-soft": C["bar_soft"], "bar-line": clear(C["bar_text"], 0.22),
            "hero1": C["summary_top"], "hero2": C["summary_bottom"], "hero-text": C["summary_text"], "hmuted": C["summary_soft"], "hline": clear(C["summary_text"], 0.22),
            "veil": clear(C["summary_text"], 0.08), "veil2": clear(C["summary_text"], 0.14), "accent": C["accent"], "accent2": C["strong"], "accent-soft": C["soft"], "accent-line": C["line"],
            "main": C["main"], "on": C["on"], "on2": C["on_unread"], "font": BRAND_FONTS["text"], "display": BRAND_FONTS["titles"],
            **dict(zip(("sim", "sim-line", "act", "act-line", "look", "good", "good-line"), ("#fec84b", "rgba(254,200,75,.55)", "#ffb868", "rgba(253,176,34,.55)", "#fedf89", "#8ff0c0", "rgba(117,224,167,.5)")
                       if dark else ("#93370d", "rgba(147,55,13,.45)", "#93370d", "rgba(147,55,13,.45)", "#7a2e0e", "#085d3a", "rgba(8,93,58,.45)")))}.items()) + "}"
        CSS = BRAND_CSS + """
:root{--ink:#0f1f2e;--text:#233444;--muted:#4b5e71;--faint:#5b6f82;--soft:#f5f9f9;--line:#d9e4ea;--line2:#e8eff3;--ctl:#bccbd5;--grid:#d7e2e8;--axis:#b4c6d3;
--shadow:0 1px 2px rgba(16,24,40,.05),0 8px 24px rgba(16,24,40,.06)}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px;scrollbar-color:#C3CCD6 var(--paper);-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--text);font:15px/1.5 var(--font);font-variant-numeric:tabular-nums;overflow-wrap:break-word}
::selection{background:var(--accent-line);color:var(--ink)}a{color:var(--accent);text-underline-offset:3px}a:hover{color:var(--accent2)}
button{font:inherit;color:inherit}:focus-visible{outline:3px solid var(--accent);outline-offset:2px}.top :focus-visible{outline-color:var(--bar-text)}
.vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skip{position:absolute;left:12px;top:-80px;z-index:50;background:#fff;color:var(--ink);padding:8px 14px;border-radius:8px;font-weight:600}.skip:focus{top:10px}
.wrap{max-width:1320px;margin:0 auto;padding:0 clamp(16px,3.6vw,40px)}.nw{white-space:nowrap}code{font-family:"Cascadia Mono",Consolas,monospace;font-size:13px}
.top{background:var(--bar);color:var(--bar-text)}.top .wrap{display:flex;align-items:center;gap:16px;min-height:60px}
.wm{display:inline-flex;align-items:center;gap:10px;font-weight:700;font-size:16.5px;white-space:nowrap}.wm i{display:grid;place-items:center;width:28px;height:28px;border-radius:7px;background:#fff}.wm i svg{width:18px;height:18px;fill:var(--accent2)}.wm>svg,.logo{display:block;height:36px;width:auto;max-width:220px}
.tt{color:var(--bar-soft);font-size:14px;padding-left:16px;border-left:1px solid var(--bar-line);white-space:nowrap}
.acts-top{margin-left:auto;display:flex;align-items:center;gap:10px}.chip{font-size:12.5px;font-weight:600;color:var(--bar-soft);border:1px solid var(--bar-line);border-radius:999px;padding:4px 11px;white-space:nowrap}
.pbtn{display:inline-flex;align-items:center;gap:8px;min-height:38px;padding:0 14px;border:1px solid var(--bar-line);border-radius:9px;background:#fff;color:var(--accent2);font-weight:700;font-size:14px;cursor:pointer;white-space:nowrap;transition:background-color .15s}
.pbtn:hover{background:var(--accent-soft)}.pbtn svg{width:16px;height:16px;flex:none}
.hero{color:var(--hero-text);padding:clamp(28px,4vw,46px) 0 104px;background:linear-gradient(180deg,var(--hero1),var(--hero2))}
.hero-in{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:24px 48px;align-items:start}
h1{margin:0 0 14px;font-size:clamp(31px,3.3vw,44px);line-height:1.12;font-weight:700;letter-spacing:-.01em;text-wrap:balance}h1,.sh h2,.verdict .w{font-family:var(--display)}
.lead{margin:0;max-width:64ch;font-size:17.5px;line-height:1.5;color:var(--hmuted);text-wrap:pretty}.lead b{color:var(--hero-text);font-weight:600}.lead+.lead{margin-top:10px}.prov{margin:12px 0 0;max-width:80ch;font-size:14px;color:var(--hmuted)}
.meta{display:flex;flex-wrap:wrap;gap:8px;margin-top:20px}.meta span{max-width:100%;overflow-wrap:anywhere;font-size:12.5px;padding:5px 11px;border-radius:999px;border:1px solid var(--hline);color:var(--hmuted)}
.meta .sim,.meta .warn{color:var(--sim);border-color:var(--sim-line);font-weight:700}
.verdict{border-radius:16px;padding:20px 22px;background:var(--veil);border:1px solid var(--hline)}.verdict .k{font-size:13px;font-weight:600;color:var(--hmuted)}
.verdict .w{display:block;margin-top:2px;font-size:28px;line-height:1.15;font-weight:700}.verdict p{margin:8px 0 0;font-size:14px;color:var(--hmuted)}.verdict p b{color:var(--hero-text)}
.v-action{border-color:var(--act-line)}.v-action .w{color:var(--act)}.v-review .w{color:var(--look)}
.v-ok{border-color:var(--good-line)}.v-ok .w{color:var(--good)}
.dist{grid-column:1/-1}.dist-h{font-size:13.5px;color:var(--hmuted);margin-bottom:8px}.dist-h b{color:var(--hero-text)}
.track{display:flex;gap:2px;height:12px;border-radius:999px;overflow:hidden;background:var(--veil2)}.track i{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:6px 22px;margin-top:10px;font-size:13.5px;color:var(--hmuted)}.legend span{display:inline-flex;align-items:center;gap:7px}.legend b{color:var(--hero-text)}
.sw{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:7px;flex:none}.legend .sw,.keys .sw{margin-right:0}
.kpis{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:14px;margin-top:-72px;position:relative;z-index:2}
.kpi{background:#fff;border:1px solid var(--line);border-radius:16px;padding:16px 18px;box-shadow:var(--shadow);min-width:0}
.kpi .v{font-size:29px;line-height:1.1;font-weight:700;letter-spacing:-.02em;color:var(--ink);white-space:nowrap}.kpi .v small{font-size:14px;font-weight:600;color:var(--muted);letter-spacing:0;margin-left:4px}
.kpi .l{margin-top:8px;font-size:13.5px;line-height:1.35;font-weight:600;color:var(--ink)}.kpi .s{margin-top:4px;font-size:12.5px;line-height:1.4;color:var(--muted)}
.alloc{display:flex;flex-wrap:wrap;gap:6px 22px;align-items:baseline;margin-top:14px;padding:12px 18px;background:#fff;border:1px solid var(--line);border-radius:16px;font-size:14px}.alloc strong{color:var(--ink);font-weight:600}.alloc span{min-width:0;max-width:100%;overflow-wrap:anywhere}.alloc a{margin-left:auto;font-weight:600}
.secnav{position:sticky;top:0;z-index:20;background:var(--paper);border-bottom:1px solid var(--line);margin-top:22px}
.secnav .links{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none}.secnav .links::-webkit-scrollbar{display:none}.secnav .links.ovf{padding-right:40px;-webkit-mask-image:linear-gradient(90deg,#000 calc(100% - 44px),transparent);mask-image:linear-gradient(90deg,#000 calc(100% - 44px),transparent)}
.secnav a{white-space:nowrap;text-decoration:none;color:var(--muted);font-size:13px;font-weight:600;padding:12px 9px 10px;border-bottom:2px solid transparent}
.secnav a:hover,.secnav a.on{color:var(--ink);border-bottom-color:var(--accent)}.secnav a:focus-visible{outline-offset:-3px;border-radius:6px}.secnav small{color:var(--faint);font-size:12px;margin-left:5px;font-weight:600}
.body{padding-top:30px;padding-bottom:40px}.sec{margin:0 0 44px}.sh{margin:0 0 14px}.sh h2{margin:0;font-size:26px;font-weight:700;line-height:1.2;color:var(--ink)}
.sh p{margin:5px 0 0;color:var(--muted);max-width:76ch;font-size:14.5px;text-wrap:pretty}
.card{background:#fff;border:1px solid var(--line);border-radius:16px;padding:20px 22px;box-shadow:var(--shadow);min-width:0}
.card h3{margin:0 0 3px;font-size:16.5px;line-height:1.35;color:var(--ink)}.card h3.gap{margin-top:22px;padding-top:18px;border-top:1px solid var(--line2)}
.card .sub{margin:0 0 14px;font-size:13.5px;color:var(--muted);max-width:120ch;text-wrap:pretty}.card p.tx{margin:10px 0 0;font-size:14px;max-width:76ch;text-wrap:pretty}
.card>div:first-child>h3:only-child{margin-bottom:12px}.ch{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:flex-start;justify-content:space-between}.ch>div{flex:1 1 320px;min-width:0}
.g2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.g2.top-a{align-items:start}.g2>*{min-width:0}.mt{margin-top:16px}
.st{display:inline-block;border-radius:6px;padding:0 8px;font-size:12px;font-weight:700;line-height:21px;white-space:nowrap}
.st-ok{background:#DCFAE6;color:#085D3A}.st-warn{background:#FEF0C7;color:#93370D}.st-crit{background:#FEE4E2;color:#B42318}.st-info{background:#D1E9FF;color:#175CD3}.st-neutral{background:#EAECF0;color:#344054}
.save{display:flex;flex-wrap:wrap;gap:6px 28px;align-items:center;margin:0 0 14px;padding:16px 22px;background:var(--accent-soft);border:1px solid var(--accent-line);border-radius:16px}
.save .big{font-size:28px;line-height:1.1;font-weight:700;letter-spacing:-.02em;color:var(--ink);white-space:nowrap}.save .big small{font-size:14px;font-weight:600;color:var(--muted);letter-spacing:0}.save p{margin:0;flex:1 1 420px;font-size:14px;max-width:118ch;text-wrap:pretty}
.afilter{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 12px}.btn{display:inline-flex;align-items:center;border:1px solid var(--ctl);background:#fff;border-radius:999px;padding:7px 14px;font-size:13.5px;line-height:1.4;font-weight:600;cursor:pointer;color:var(--ink);white-space:nowrap}
.btn:hover{background:var(--soft)}.btn small{margin-left:6px;font-size:12px;color:var(--faint)}.btn[aria-pressed=true]{background:var(--ink);border-color:var(--ink);color:#fff}.btn[aria-pressed=true] small{color:#fff}.acount{margin-left:auto;color:var(--muted);font-size:13px}
ol.actions{list-style:none;margin:0;padding:0}ol.actions li{display:grid;grid-template-columns:34px minmax(0,1fr) 256px;gap:6px 16px;padding:16px 0;border-top:1px solid var(--line2)}ol.actions li[hidden]{display:none}
ol.actions li:first-child{border-top:0;padding-top:4px}ol.actions li:last-child{padding-bottom:4px}ol.actions .no{width:28px;height:28px;border-radius:50%;background:var(--soft);border:1px solid var(--line);display:grid;place-items:center;font-weight:700;font-size:13px;color:var(--ink)}
.a-t{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px}.a-t b{font-size:15.5px;color:var(--ink);font-weight:600;overflow-wrap:anywhere;min-width:0}.a-do{margin:4px 0 0;font-size:14px;max-width:84ch;text-wrap:pretty}.a-ev{margin:4px 0 0;color:var(--muted);font-size:13.5px;max-width:92ch;overflow-wrap:anywhere}
.a-side{text-align:right}.a-sv{display:block;font-size:19px;font-weight:700;color:var(--ink);white-space:nowrap}.a-sv small{font-size:12.5px;color:var(--muted);font-weight:600}.a-wh{display:block;margin-top:4px;font-size:13px;color:var(--muted)}.a-ow{display:block;margin-top:8px;font-size:13px;color:var(--ink)}.a-ow small{display:block;font-size:12px;color:var(--muted)}
.up{color:#b42318}.down{color:#067647}
.dc{position:relative;height:240px;margin:16px 0 0 46px;border-bottom:1px solid var(--axis)}.dgrid{position:absolute;inset:0}.dgrid span{position:absolute;left:-46px;right:0;border-top:1px dashed var(--grid);font-size:12px;color:var(--faint);line-height:0}.dgrid span:first-child{border-color:transparent}
.dgrid em{position:relative;top:-1px;font-style:normal;background:#fff;padding-right:6px}.dbars{position:absolute;inset:0;display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:0 4px}.db{display:flex;flex-direction:column-reverse;height:100%;min-width:0;padding:0 8%}
.db.soft i{opacity:.5}.db i{display:block;flex:none}.db i.g{border-top:1px solid #fff}.db:hover{background:rgba(63,84,104,.09)}.don{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:0 4px;margin:5px 0 0 46px}.don i{height:4px;margin:0 8%;border-radius:2px;background:var(--accent2)}
.dx{position:relative;height:24px;margin-left:46px;font-size:12px;color:var(--muted)}.dx span{position:absolute;top:5px;transform:translateX(-50%);white-space:nowrap}.dx .e{transform:none}.dx b{color:var(--ink);font-weight:600}
.tl{margin-top:14px;font-size:12.5px}.tl-r{display:grid;grid-template-columns:76px minmax(0,1fr) 76px;gap:0 10px;align-items:center;height:23px}.tl-r>span{text-align:right;color:var(--muted);white-space:nowrap}.tl-r>b{text-align:right;font-weight:400;color:var(--muted)}.tl-r.mo>span{color:var(--ink);font-weight:600}
.tl-t{position:relative;height:18px;border-radius:3px;overflow:hidden;background:repeating-linear-gradient(90deg,#dfe8ec 0 1px,transparent 1px 12.5%),var(--soft)}.tl-t i{position:absolute;top:0;bottom:0}.tl-t .on{background:var(--on)}.tl-t .un{background:repeating-linear-gradient(135deg,var(--on2) 0 2px,var(--accent-soft) 2px 5px)}
.tl-t .tail{background:#e6b65c}.tl-t .op{top:auto;bottom:4px;border-radius:1px;background:var(--accent2)}.tl-t .sp{top:auto;height:3px;background:#7b55a3;min-width:2px}.tl-h{height:22px}.tl-h>b{color:var(--ink);font-weight:600;white-space:nowrap}.tl-x{position:relative;height:18px;color:var(--faint)}.tl-x i{position:absolute;font-style:normal;transform:translateX(-50%)}.tl-x u{text-decoration:none}
.chart{overflow-x:auto}.mc{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:12px;height:230px;margin-top:10px}.mcol{display:flex;flex-direction:column;justify-content:flex-end;height:100%;min-width:0;text-align:center}.mv{margin-bottom:4px;font-size:12.5px;font-weight:700;color:var(--ink);white-space:nowrap}
.mtrack{flex:none;display:flex;flex-direction:column-reverse;margin:0 16%;border-radius:4px 4px 0 0;overflow:hidden}.mtrack i{display:block;flex:none}.mtrack i+i{border-bottom:1px solid #fff}.now .mtrack{opacity:.5}.mx{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:12px;padding-top:6px;border-top:1px solid var(--axis);font-size:12.5px;color:var(--muted);text-align:center}.mx b{color:var(--ink);font-weight:600}
.keys{display:flex;flex-wrap:wrap;gap:6px 18px;margin:10px 0 0;padding:0;list-style:none;font-size:12.5px;color:var(--muted)}.keys li{display:inline-flex;align-items:center;gap:7px}
.bars{list-style:none;margin:12px 0 0;padding:0}.bars li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;padding:9px 0;border-top:1px solid var(--line2);font-size:14px}.bars li:first-child{border-top:0;padding-top:2px}
.bars b{color:var(--ink);white-space:nowrap}.bars.thin{margin-top:8px}.bars.thin li{padding:5px 0}.bars .t{grid-column:1/-1;height:9px;border-radius:999px;background:#EAECF0;overflow:hidden}.bars .t i{display:block;height:100%;border-radius:999px;min-width:2px}.bars small{grid-column:1/-1;color:var(--muted);font-size:12.5px;overflow-wrap:anywhere}
.tw{overflow-x:auto;background:linear-gradient(90deg,#fff 30%,rgba(255,255,255,0)) left/36px 100% no-repeat local,linear-gradient(270deg,#fff 30%,rgba(255,255,255,0)) right/36px 100% no-repeat local,radial-gradient(farthest-side at 0 50%,rgba(16,24,40,.16),rgba(16,24,40,0)) left/14px 100% no-repeat scroll,radial-gradient(farthest-side at 100% 50%,rgba(16,24,40,.16),rgba(16,24,40,0)) right/14px 100% no-repeat scroll}
table{width:100%;border-collapse:collapse;font-size:14px}table.dense td{padding-top:6px;padding-bottom:6px}tr[hidden]{display:none}.more{margin:12px 0 0;text-align:center}th,td{padding:9px 12px;border-bottom:1px solid var(--line2);text-align:left;vertical-align:top}
thead th{background:var(--soft);font-size:12px;letter-spacing:.04em;text-transform:uppercase;color:var(--ink);white-space:nowrap;border-bottom:1px solid var(--line)}
tbody tr:last-child>*{border-bottom:0}td.n,th.n{text-align:right;white-space:nowrap}tfoot td{border-top:1px solid var(--line2);border-bottom:0;color:var(--muted)}tfoot tr.tot td{background:var(--soft);border-top:1px solid var(--line);font-weight:700;color:var(--ink)}
table.meters th:first-child{width:30%}table.meters th:nth-child(2){width:17%}table.meters th:last-child{width:21%}table.meters td.w{max-width:0}.it{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
table.fit thead th,table.fit .sb{white-space:normal}table.fit td.w{min-width:230px}
.rn{display:block;color:var(--ink);font-weight:600;overflow-wrap:anywhere}.ty{display:flex}.ty .sw{margin-top:6px}.sm{display:block;color:var(--muted);font-size:12.5px;overflow-wrap:anywhere}.muted{color:var(--muted)}
.sb{font:inherit;color:inherit;letter-spacing:inherit;text-transform:inherit;background:none;border:0;padding:0;cursor:pointer;white-space:nowrap}.sb:hover{color:var(--accent2)}
.sb:after{content:"";display:inline-block;width:8px;height:5px;margin-left:6px;vertical-align:2px;background:currentColor;clip-path:polygon(0 0,100% 0,50% 100%);opacity:.28}table.fit .sb{position:relative;padding-right:14px;text-align:inherit}table.fit .sb:after{position:absolute;right:0;bottom:6px;margin:0}th[aria-sort] .sb:after{opacity:1}th[aria-sort=ascending] .sb:after{clip-path:polygon(50% 0,100% 100%,0 100%)}
.po{display:none}.mini{display:flex;width:132px;height:7px;border-radius:999px;overflow:hidden;background:#EAECF0;margin-top:6px}.mini i{display:block;height:100%}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 16px;padding:0;list-style:none}.tiles li{background:#fff;border:1px solid var(--line);border-radius:14px;padding:14px 16px;box-shadow:var(--shadow);font-size:13px;color:var(--muted);min-width:0;overflow-wrap:anywhere}
.tiles b{display:block;margin:2px 0;font-size:22px;line-height:1.25;font-weight:700;letter-spacing:-.01em;color:var(--ink)}.tiles .h{color:var(--ink);font-weight:600}.card .tiles{margin:12px 0 0}.card .tiles li{box-shadow:none;background:var(--soft)}.tiles.six{grid-template-columns:repeat(6,minmax(0,1fr))}.tiles.six b{font-size:21px}.tiles.auto{grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
.note{display:flex;gap:10px;align-items:flex-start;margin:0 0 16px;padding:11px 14px;border-radius:12px;background:#fff;border:1px solid var(--line);font-size:13.5px;color:var(--text)}.note svg{width:17px;height:17px;flex:none;margin-top:2px;color:var(--accent)}.note p{margin:0;max-width:150ch;text-wrap:pretty}.note b{color:var(--ink)}
.note.warn{background:#FFFAEB;border-color:#FEDF89;color:#7A2E0E}.note.warn b{color:#7A2E0E}.note.warn svg{color:#B54708}.card+.note,.tiles+.note{margin-top:16px}.card .note{margin:14px 0 0;background:var(--soft)}.card .note.warn{background:#FFFAEB}
.heat{table-layout:fixed;font-size:12px}.heat th,.heat td{padding:1px;border:0;background:none;text-transform:none;letter-spacing:0;color:var(--muted);font-weight:600}.heat thead th{text-align:center;font-size:12px}.heat th:first-child{width:44px}.heat td i{display:block;height:20px;border-radius:4px;background:var(--soft)}
details{border-top:1px solid var(--line2)}details:first-of-type{border-top:0}details>summary{cursor:pointer;padding:11px 0;font-size:14px;color:var(--ink)}details>summary::marker{color:var(--accent)}details>div{padding:4px 0 18px 16px}details h3{font-size:14.5px}
.qs{display:grid;grid-template-columns:1fr 1fr;gap:16px}.qs ul{list-style:none;margin:8px 0 0;padding:0}.qs li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:start;padding:9px 0;border-top:1px solid var(--line2);font-size:14px}.qs li:first-child{border-top:0}.qs .btn{padding:3px 11px;font-size:12.5px}
ul.plain{margin:8px 0 0;padding-left:18px;font-size:14px}ul.plain li{margin:4px 0;max-width:80ch}ul.how{list-style:none;padding-left:17px}ul.how .sw{margin-left:-17px}
.gauge{position:relative;height:12px;margin-top:18px;border-radius:999px;background:#EAECF0}.gauge i{display:block;height:100%;border-radius:999px;background:var(--main)}.gauge u{position:absolute;top:-5px;bottom:-5px;width:2px;background:var(--ink)}.gx{display:flex;justify-content:space-between;margin-top:8px;font-size:12px;color:var(--faint)}
footer{background:var(--bar);color:var(--bar-soft);font-size:12.5px;padding:18px 0}footer .wrap{display:flex;justify-content:space-between;gap:8px 16px;flex-wrap:wrap}
@media (max-width:1200px){.kpis{grid-template-columns:repeat(3,minmax(0,1fr))}.tiles.six{grid-template-columns:repeat(4,minmax(0,1fr))}}
@media screen and (max-width:960px){.hero-in,.g2,.qs{grid-template-columns:minmax(0,1fr)}.tt{display:none}.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media screen and (max-width:720px){.top .wrap{min-height:60px}h1{font-size:29px}.lead{font-size:16px}.hero{padding-bottom:88px}.a-ow{margin-top:4px}.sh h2{font-size:24px}
.kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:-64px}.kpi{padding:12px 13px;border-radius:13px}.kpi .v{font-size:23px}.kpi .v small{font-size:12px}.kpi .l{font-size:13px;margin-top:5px}.kpi .s{font-size:12px}.kpi:last-child:nth-child(odd){grid-column:1/-1}
.chip{display:none}.pbtn{padding:0 10px}.pbtn span{display:none}.meta .m-gen{display:none}.verdict{padding:14px 16px}.verdict .w{font-size:22px}.alloc a{margin-left:0;width:100%}
.card{padding:16px 15px;border-radius:14px}details>div{padding-left:0}.save{padding:14px 16px}.save .big{font-size:26px}
ol.actions li{grid-template-columns:30px minmax(0,1fr)}.a-side{grid-column:2;text-align:left}.a-sv{font-size:16px}.a-wh{margin-top:0}.acount{margin-left:0;width:100%}.dc{height:190px;margin-left:36px}.dgrid span{left:-36px}.dbars,.don{gap:0 2px}.don,.dx{margin-left:36px}.dx b{display:none}.mw{min-width:620px}.tl{font-size:11px}.tl-r{grid-template-columns:62px minmax(0,1fr) 40px;gap:0 6px}.tl-h>b{visibility:hidden}.tl-x u{display:none}.heat th:first-child{width:30px}.heat th.x span{display:none}.heat td,.heat th{padding:.5px}
.tiles{gap:10px}.tiles li{padding:12px 13px}.tiles b{font-size:21px}.tiles.six{grid-template-columns:repeat(2,minmax(0,1fr))}
table.stk thead{display:none}table.stk,table.stk tbody,table.stk tfoot{display:block;width:100%}table.stk tr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:4px 14px;padding:11px 0;border-bottom:1px solid var(--line)}table.stk tr[hidden]{display:none}table.stk tbody tr:last-child,table.stk tfoot tr:last-child{border-bottom:0}
table.stk .nw{white-space:normal}table.stk td{display:block;border:0;padding:0;text-align:left!important;white-space:normal;background:none!important;min-width:0}table.stk td:first-child,table.stk td.w{grid-column:1/-1;max-width:none;min-width:0}table.stk td:empty{display:none}table.stk td[data-h]:before{content:attr(data-h);display:block;color:var(--muted);font-size:12px;font-weight:400}table.stk td:first-child:before,table.pair td:before{content:none!important}table.stk tfoot tr{border-top:1px solid var(--line2)}
.tw{overflow:visible;background:none}.it{white-space:normal}table.stk .tot td{border:0}table.pair tr{grid-template-columns:minmax(0,1fr) auto}table.pair td:first-child{grid-column:1}table.pair td.n{grid-area:1/2;text-align:right!important}table.pair td.w{color:var(--muted)}}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}.pbtn{transition:none}}
@media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}html{scroll-behavior:auto}body{background:#fff;font-size:12.5px}.secnav,.afilter,.pbtn,.btn,.more,.skip{display:none!important}.wrap{max-width:none;padding:0 2mm}a{color:inherit;text-decoration:none}
.top .wrap{min-height:44px}.hero{padding:18px 0 66px}.hero-in{grid-template-columns:minmax(0,1fr) 230px;gap:14px 24px}h1{font-size:28px}.lead{font-size:14px}.prov{font-size:12px}.verdict{padding:12px 14px}.verdict .w{font-size:20px}.verdict p{font-size:12.5px}
.kpis{grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;margin-top:-52px}.kpi{padding:10px 11px;box-shadow:none}.kpi .v{font-size:19px}.kpi .v small{font-size:11px}.kpi .l{font-size:11.5px}.kpi .s{font-size:11px}.alloc{padding:9px 12px;font-size:12px}
.card,.save,.tiles li{box-shadow:none}.card{padding:13px 15px}.body{padding-top:18px}.sec{margin:0 0 22px}.sh h2{font-size:21px}.sh{break-inside:avoid}.sh:after{content:"";display:block;height:130px;margin-bottom:-130px}.sh,.card h3,.card .sub,.ch,.card>div:first-child,details h3,summary{break-after:avoid}.kpi,.verdict,ol.actions li,tr,.bars li,.note,.tiles,.save,.qs .card{break-inside:avoid}
.keep{break-inside:avoid}.it{white-space:normal}table{font-size:11px}th,td{padding:5px}td:first-child{min-width:112px}table.slim{font-size:10px}table.slim th,table.slim td{padding:4px}table.slim td:first-child{min-width:52px}table.slim .st{font-size:9.5px}table.slim .muted{display:none}table.fit td.w{min-width:130px}.card p.tx{margin-top:7px;font-size:12px}.bars li{padding:7px 0;font-size:12.5px}.card h3.gap{margin-top:14px;padding-top:12px}.rn,.sm,.a-t b{overflow-wrap:break-word}.st{white-space:normal;line-height:1.35;padding:2px 6px}.sm{font-size:10.5px}thead{display:table-header-group}tfoot{display:table-row-group}thead th{font-size:10px;letter-spacing:.02em;white-space:normal}.sb{display:none}.po{display:inline}.tw,.chart{overflow:visible;background:none}.mw{min-width:0}tr[hidden]{display:table-row!important}.dc,.tl,.mc{break-inside:avoid}.dc{height:190px}.mc{height:180px}.tl-r{height:19px}.tl-t{height:15px}.tiles b{font-size:18px}.tiles li{padding:9px 11px;font-size:11.5px}.tiles.auto{grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}.tiles.one{grid-template-columns:minmax(0,1fr)}.tiles.auto b{font-size:14.5px}.tiles.auto li{padding:8px 9px;font-size:10.5px}.mini{width:90px}
.a-sv{font-size:15px}ol.actions li{grid-template-columns:30px minmax(0,1fr) 150px;padding:10px 0}footer{display:none}}
"""
        JS = """
(function(){
  function all(s,r){return [].slice.call((r||document).querySelectorAll(s));}
  function value(cell){return cell.hasAttribute('data-v')?cell.getAttribute('data-v'):cell.textContent;}
  function number(cell){var n=parseFloat(value(cell).replace(/,/g,''));return isNaN(n)?-Infinity:n;}
  function page(table){
    var size=+table.dataset.page||0; if(!size) return;
    [].forEach.call(table.tBodies[0].rows,function(r,i){r.hidden=!table.hasAttribute('data-all')&&i>=size;});
  }
  all('table[data-page]').forEach(function(table){
    var total=table.tBodies[0].rows.length, box=document.createElement('p'), button=document.createElement('button');
    box.className='more'; button.type='button'; button.className='btn'; button.textContent='Show all '+total+' rows';
    button.addEventListener('click',function(){
      var open=table.toggleAttribute('data-all'); page(table); button.textContent=open?'Show fewer rows':'Show all '+total+' rows';
      if(!open) table.closest('.card').scrollIntoView({block:'start'});
    });
    box.appendChild(button); table.closest('.tw').after(box); page(table);
  });
  all('table[data-sortable]').forEach(function(table){
    var heads=all('thead th[data-sort]',table);
    heads.forEach(function(th){
      var button=th.querySelector('.sb'); if(!button) return;
      button.addEventListener('click',function(){
        var up=th.getAttribute('aria-sort')==='descending', col=th.cellIndex, numeric=th.dataset.sort==='num', body=table.tBodies[0];
        heads.forEach(function(o){o.removeAttribute('aria-sort');}); th.setAttribute('aria-sort',up?'ascending':'descending');
        var rows=[].slice.call(body.rows);
        rows.sort(function(a,b){
          var x=a.cells[col], y=b.cells[col]; if(!x||!y) return 0;
          var d=numeric?number(x)-number(y):value(x).localeCompare(value(y),'en',{numeric:true});
          return up?d:-d;
        });
        rows.forEach(function(r){body.appendChild(r);}); page(table);
      });
    });
  });
  function save(name,text){
    var a=document.createElement('a'); a.href=URL.createObjectURL(new Blob(['\\ufeff'+text],{type:'text/csv;charset=utf-8'})); a.download=name;
    document.body.appendChild(a); a.click(); setTimeout(function(){URL.revokeObjectURL(a.href); a.remove();},1000);
  }
  all('[data-csv]').forEach(function(b){b.addEventListener('click',function(){var s=document.getElementById(b.dataset.csv); if(s) save(b.dataset.name,s.textContent);});});
  all('[data-copy]').forEach(function(b){
    b.addEventListener('click',function(){
      var text=b.dataset.copy, label=b.textContent;
      function done(){b.textContent='Copied'; setTimeout(function(){b.textContent=label;},1500);}
      function fallback(){var t=document.createElement('textarea'); t.value=text; t.style.position='fixed'; t.style.opacity='0'; document.body.appendChild(t); t.select(); try{document.execCommand('copy'); done();}catch(e){} t.remove();}
      if(navigator.clipboard&&window.isSecureContext) navigator.clipboard.writeText(text).then(done,fallback); else fallback();
    });
  });
  all('[data-print]').forEach(function(b){b.addEventListener('click',function(){window.print();});});
  var filter=document.querySelector('.afilter'), list=document.querySelector('ol.actions');
  if(filter&&list){
    var total=all('li[data-kind]',list), label=filter.querySelector('.acount');
    filter.addEventListener('click',function(ev){
      var b=ev.target.closest('button[data-kind]'); if(!b) return;
      all('button[data-kind]',filter).forEach(function(o){o.setAttribute('aria-pressed',String(o===b));});
      var n=0; total.forEach(function(li){var on=b.dataset.kind==='all'||li.dataset.kind===b.dataset.kind; li.hidden=!on; if(on) n++;});
      label.textContent=(n===total.length?'':n+' of ')+total.length+' actions';
    });
  }
  var opened=[];
  window.addEventListener('beforeprint',function(){
    all('details:not([open])').forEach(function(d){d.open=true;opened.push(d);});
    all('ol.actions li[hidden]').forEach(function(li){li.hidden=false;opened.push(li);});
  });
  window.addEventListener('afterprint',function(){opened.forEach(function(x){if(x.tagName==='DETAILS') x.open=false; else x.hidden=true;}); opened=[];});
  var strip=document.querySelector('.secnav .links'), links=all('.secnav a');
  if(strip){
    var parts=all('section.sec[id]'), waiting=false;
    var mark=function(){
      waiting=false;
      var end=window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-4, now=null;
      parts.forEach(function(s){if(end||s.getBoundingClientRect().top<=window.innerHeight*0.45) now=s;});
      links.forEach(function(a){
        var on=!!now&&a.getAttribute('href')==='#'+now.id;
        if(on===a.classList.contains('on')) return;
        a.classList.toggle('on',on);
        if(on){a.setAttribute('aria-current','true'); if(strip.scrollWidth>strip.clientWidth) strip.scrollLeft+=a.getBoundingClientRect().left-strip.getBoundingClientRect().left-24;}
        else a.removeAttribute('aria-current');
      });
    };
    window.addEventListener('scroll',function(){if(!waiting){waiting=true; window.requestAnimationFrame(mark);}},{passive:true}); mark();
  }
  function fit(){
    all('.tw,.chart').forEach(function(w){
      var wide=w.scrollWidth>w.clientWidth+1, card=w.closest('.card'), title=card&&card.querySelector('h3');
      if(wide){w.tabIndex=0; w.setAttribute('role','region'); w.setAttribute('aria-label',(title?title.textContent:'Table')+' (scrolls sideways)');}
      else if(w.hasAttribute('tabindex')){w.removeAttribute('tabindex'); w.removeAttribute('role'); w.removeAttribute('aria-label');}
    });
    if(strip){strip.classList.remove('ovf'); strip.classList.toggle('ovf',strip.scrollWidth>strip.clientWidth+1);}
  }
  all('.chart[data-end]').forEach(function(c){c.scrollLeft=c.scrollWidth;});
  var timer; fit(); window.addEventListener('resize',function(){clearTimeout(timer); timer=setTimeout(fit,200);});
})();
"""
        CSP = "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        STROKE = 'viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"'
        # The mark of this guide goes with its name. Your logo takes the place of both.
        ICON_MARK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9.2 3h5.6l6.2 18h-4.5l-1.5-4.6H8.4L9.9 12h3.8L12 6.6 6.4 21H2z"/></svg>'
        ICON_PRINT = (f'<svg {STROKE}><path d="M6 9V3h12v6"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/>'
                      '<path d="M6 14h12v7H6z"/></svg>')
        ICON_WARN = f'<svg {STROKE}><path d="M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>'
        ICON_INFO = f'<svg {STROKE}><circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/></svg>'

        # ================================================================== 5. ACTIONS (every figure comes from the analysis above)
        def ws_label(wid):
            if not wid or wid == "?":
                return "No workspace in the event"
            return ws_name.get(wid) or ("Not in the inventory" if was_read("workspaces") else "Name not read")

        def item_kind(name):
            """API type names in plain words: SemanticModel, KQLDatabase, MLModel."""
            special = {"GraphQLApi": "GraphQL API", "SQLEndpoint": "SQL endpoint", "KQLDatabase": "KQL database", "KQLDashboard": "KQL dashboard", "KQLQueryset": "KQL queryset",
                       "MLModel": "ML model", "MLExperiment": "ML experiment", "SQLDatabase": "SQL database"}
            words = special.get(name) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name or "")
            return words if name in special else words[:1] + words[1:].lower()

        def dlabel(k):
            dt = datetime.strptime(k, "%Y%m%d")
            return f"{WD[dt.weekday()]} {dmon(dt)}"

        def moment(t):
            return f"{WD[t.weekday()]} {dmon(t, ' %H:%M')}"

        def utc_hour(hour):
            """Hour in UTC with the local hour next to it. Only UTC when the time zone data is not available."""
            try:
                from zoneinfo import ZoneInfo
                local = (last_day + timedelta(hours=hour)).astimezone(ZoneInfo(LOCAL_TIMEZONE))
            except Exception:
                return f"{hour:02d}:00 UTC"
            return f"{hour:02d}:00 UTC ({local:%H:%M} {LOCAL_TIMEZONE.split('/')[-1].replace('_', ' ')})"

        n_cov = len(cov_runs)
        days_read = f"{act_ok} days with complete activity data"
        pause_basis = f"{count(n_cov, 'start-to-pause interval')} with recorded activity, in the {count(len(complete_dates & set(settled_days)), 'settled day')} with complete activity data"
        actions = []
        activity_limited = activity_src.get("http") == 429 and activity_src.get("status") != "ok"
        fewer_days = "Power BI accepts 200 requests an hour for the activity" + (  # to wait only helps when somebody else had used part of them
            f", and these {days_n} days need more. " + ("Ask for the last 7 days." if days_n > 7 else "The report uses the newest ones.") if (raw.get("activity_requests") or 0) > 150 else
            ", and part of them were used before this run. Run the report again in an hour" + (", or ask for the last 7 days." if days_n > 7 else "."))
        guide_step = "B2" if raw.get("auth_mode") == "cross_tenant" else "A2"
        how_to_fix = (f"A Fabric administrator can approve the agent identity: step {guide_step} of the guide has the script and the two tenant settings." if fabric_denied else
                      "The agent identity cannot open any workspace yet: give it, or its group, the Viewer role on each one." if not allowed else fewer_days if activity_limited else "The reason is in Coverage.")
        spark_fix = ("Fabric gives them only while the capacity is on, and the capacity is paused now: run the report with the capacity on." if asleep else
                     f"The agent identity needs the Viewer role on each workspace.{'' if allowed else ' It cannot open any yet.'}" if not allowed or sources.get("spark", {}).get("status") == "denied" else "The reason is in Coverage.")
        elsewhere = 0 if asleep else sum(why == "paused" for why in spark_unread.values())  # on another capacity
        split_days = f"The split uses {act_ok} of the {act_days} days of activity: it can change when all of them are read." if use_read and act_ok < act_days else ""
        more_time = "Some reads need more time: raise READ_SECONDS in the code of the tool, and the timeout of the tool to that value plus 120 seconds."
        two_roles, grant = "Reader and Cost Management Reader", "run grant-fabric-finops-access.ps1 with that subscription"
        elsewhere_too = bool(bill_gap) and not arm_caps and not was_read("capacities")  # nobody knows yet whether there is a capacity in another subscription
        whose = caps_text(unseen_paid) if bill_gap and unseen_paid else "the capacity"
        then_add = " Then add it to SUBSCRIPTION_IDS in the code of the tool." if SUBSCRIPTION_IDS else ""
        read_fix = lambda of: f"Give the agent identity {two_roles} on the subscription of {of}: {grant}.{then_add}"
        cost_fix = " ".join(read_fix(of) for of in ([whose] if need_azure else []) + ([cost_without] if cost_without else [])) or (
            f"If the capacity is in another subscription, give the agent identity {two_roles} there: {grant}. A trial capacity has no bill.{then_add}" if elsewhere_too else "")
        see_fix = "“What to do next” says how to fix it." if need_fabric else "The note at the top says how to fix it." if fabric_denied or not allowed else how_to_fix

        def sentence(text):
            """The text with exactly one mark at the end, so that another sentence can follow."""
            text = str(text or "—").strip()
            return text if text[-1] in "…!?" else text.rstrip(" .") + "."

        def act(kind, title, why, evidence, source, value=None, per="", basis="", owner=False):
            """owner: who answers for it, None when no tag says it and False when the action is not about one place."""
            actions.append({"kind": kind, "title": title, "why": sentence(why), "evidence": sentence(evidence), "src": source.rstrip(" ."), "value": value, "per": per, "basis": basis, "owner": owner})

        def owner_of_all(caps):
            found = [owner_of(next((a for a in arm_caps if (a.get("name") or "").lower() == c["name"].lower()), {})) for c in caps]
            return found[0] if found and all(x == found[0] for x in found) else False

        focus_owner = owner_of(focus) if focus else False

        asks = []  # who has to approve what: for the verdict, and in one sentence for the summary
        subscription_owner = {"name": "Subscription owner", "source": "or its User Access Administrator"}
        if need_fabric:
            if not cost_ok:
                asks.append(("Fabric administrator", f"approve the agent identity (step {guide_step} of the guide)", "A <b>Fabric administrator</b> has to approve the agent identity."))
            denied = [v for k, v in sources.items() if v.get("status") == "denied" and k not in ("subscriptions", "arm", "activity_log", "cost", "cost_monthly", "sub_costs", "group_members")]
            codes = and_list([str(code) for code in sorted({v["http"] for v in denied if v.get("http")})])
            act("access", "Approve the agent identity in Microsoft Fabric",
                ("Fabric denied it access, so who uses Fabric, the chargeback, the pause saving and the governance are not known. " if fabric_off else "Fabric denied it part of the data, so a part of this report is not known. ")
                + f"Step {guide_step} of the guide has a script for this: it adds the identity to a group and turns on two read-only tenant settings for that group. Wait 15 minutes and ask for the report again.",
                f"Fabric and Power BI denied {count(len(denied), 'read')} of this report" + (f" (HTTP {codes})" if codes else ""), "Fabric and Power BI admin APIs", owner={"name": "Fabric administrator", "source": "the role that can approve it"})
        if need_azure:
            asks.append(("Subscription owner", f"give the agent identity two read roles on the subscription of {whose}", f"The <b>owner of the subscription</b> of {E(whose)} has to give the agent identity two read roles."))
            act("access", f"Give the agent identity access to the {'subscription of ' + whose if bill_gap else 'cost of Fabric'}",
                f"{cost_why} So its cost {'and its hours on are' if bill_gap or no_subs else 'is'} not known. {read_fix(whose)}",
                f"Fabric lists {caps_text(unseen_paid)}. {count(n_subs, 'subscription')} read" if bill_gap else "Azure lists no subscription for this identity" if no_subs else f"Cost Management answered HTTP {cost_http}",
                "Fabric admin API and Azure Resource Manager" if bill_gap else "Azure Resource Manager" if no_subs else "Azure Cost Management", owner=subscription_owner)
        elif need_fabric and elsewhere_too:
            asks.append(("", "", "If the capacity is in another subscription, its owner has to give the agent identity access there too."))
            act("access", "If the capacity is in another subscription, give the agent identity access there too",
                f"There is no Fabric capacity and no Fabric cost in {read_subs}. The agent identity needs {two_roles} on the subscription of the capacity: {grant}. A trial capacity has no bill.", f"{count(n_subs, 'subscription')} read, without a Fabric capacity", "Azure Resource Manager and Cost Management", owner=subscription_owner)
        if cost_without:
            act("access", f"Give the agent identity access to the subscription of {cost_without}",
                f"Fabric lists {'this capacity, but it is' if only_one else 'these capacities, but they are'} not in {read_subs}. So the total, the chargeback and the savings do not include {'it' if only_one else 'them'}. {read_fix(cost_without)}",
                f"Fabric lists {cost_without}. {count(n_subs, 'subscription')} read", "Fabric admin API and Azure Resource Manager", owner=subscription_owner)

        headline_save = 0.0
        if pause_evaluable and tail_save_h > 0:
            m_tail = tail_save * per_month
            headline_save += m_tail
            worst = sorted(cov_runs, key=lambda r: -(r["tail"] or 0))[:3]
            act("save", "Pause the capacity sooner after work ends",
                f"The capacity stayed on for {fn(tail_h, 1)} h after the last recorded activity. With a margin of one hour, the estimated saving is "
                f"{fn(tail_save_h, 1)} h at {money(hourly)} per hour. It is based on {pause_basis}.{blind_note}",
                "; ".join(f"last activity {moment(r['last'])}, paused {moment(r['b'])} UTC ({fn(r['tail'], 1)} h)" for r in worst),
                "Activity Log, Fabric activity and Spark", m_tail, "/month", "estimate", focus_owner)
        if best_safe and best_safe["save"] > 0:
            act("save", f"Alternative: test a fixed pause at {utc_hour(best_safe['hour'])}",
                f"No recorded activity was affected at that time, and {fn(best_safe['saved_h'], 1)} h would have been avoided. "
                f"It replaces the previous action: do not add both savings.{blind_note}",
                "; ".join(f"with a pause at {w['hour']:02d}:00 UTC, {fn(w['saved_h'], 1)} h avoided and "
                          + (f"activity affected on {count(w['conflicts'], 'day')}" if w["conflicts"] else "no activity affected") for w in whatif if best_safe["hour"] - 1 <= w["hour"] <= best_safe["hour"]),
                "Activity Log and Fabric activity", best_safe["save"] * per_month, "/month", "alternative", focus_owner)
        if lowuse_days:
            act("save", f"Review {count(len(lowuse_days), 'day')} with almost no use",
                "The capacity was on, but nearly all the cost was the Compute Pool meter. Ask who needed it and whether tests or demos can share the same days.",
                "; ".join(f"{dlabel(x['date'])}: {fn(x['on_h'], 1)} h on, {money(x['cost'])}" for x in lowuse_days),
                "Cost Management and Activity Log", lowuse_cost, "", "in the period, to check", focus_owner)
        if breakeven.get(1) and annual_payg_cu is not None:
            be = breakeven[1]
            delta = annual_payg_cu - annual_res[1]
            if (settled_uptime - be) * delta > 0:
                act("save" if delta > 0 else "avoid", "Evaluate a one-year reservation" if delta > 0 else "Stay on pay-as-you-go: a one-year reservation would cost more",
                    f"The capacity was on for {pc(settled_uptime)} of the settled days. A one-year reservation pays off above {pc(be)}. Check that this pattern is stable before you decide.",
                    f"Pay-as-you-go at this rate: {money(annual_payg_cu, 0)} per year. One-year reservation: {money(annual_res[1], 0)} per year",
                    "Public Azure prices and " + ("Cost Management" if cost_ok else "Activity Log"), abs(delta), "/year", "estimate", focus_owner)
        if sizes and peak_day_avg and sizes[0]["peak_load"] < 0.8:
            s0 = sizes[0]
            act("scenario", f"Evaluate a smaller size: from {focus_sku} to {s0['sku']}",
                f"Work used {fn(avg_cu_on, 1)} CU on average while the capacity was on. On the busiest day ({dlabel(peak_day['date'])}) the average was {fn(peak_day_avg, 1)} CU, "
                f"{pc(s0['peak_load'], 0)} of an {s0['sku']}. Averages hide short peaks: check them in the Capacity Metrics app before you change the size.",
                f"Billed CU-hours minus Compute Pool CU-hours, over {fn(on_billed_hours, 1)} hours with cost",
                "Cost Management", s0["save_month"], "/month", "scenario, to check", focus_owner)
        for n in [n for n in nb_list if n["sched"] >= 3 and n["pays"] != {"none"}][:2]:
            act("review", f"Review how often “{n['item']}” runs",
                f"{count(n['sched'], 'scheduled run')} and {fn(n['run'] / 3600, 1)} h of Spark, {pc(n['share'], 0)} of all Spark time. The capacity cannot be paused while it runs.",
                f"Workspace {ws_label(n['ws'])}; first run {moment(n['first'])}, last run {moment(n['last'])} UTC",
                "Spark sessions and Spark meter", amount(n["cost"]) or None, "", "Spark cost in the period", owner_in([n["ws"]]))
        for c in paused_empty:
            if c["hourly_if_on"]:
                act("risk", f"Decide what to do with the paused capacity {c['name']} ({c['sku']})",
                    f"It has no workspaces and no cost in the period. If someone switched it on, it would cost about {money(c['hourly_if_on'])} per hour.",
                    f"Resource group {c['rg'] or '—'}; {c['tags'][:1].lower() + c['tags'][1:]}", "Azure Resource Manager and Fabric", c["hourly_if_on"] * 24 * 30, "/month", "if it stayed on", owner_of_all([c]))
        if livy_failed:
            wasted = sum(x["run"] for x in livy_failed)
            act("review", f"Review {count(len(livy_failed), 'failed Spark session')}", f"{'It' if len(livy_failed) == 1 else 'They'} used {fn(wasted / 3600, 1)} h of Spark.",
                ", ".join(sorted({x["item"] for x in livy_failed}))[:240], "Spark sessions",
                spark_part(Counter({rid: sum(x["run"] for x in livy_failed if x["pay"] == "bill" and x["rid"] == rid) for rid in spark_run})) or None, "", "Spark cost in the period", owner_in(x["ws"] for x in livy_failed))
        ai_cost = cat_cost.get("ai", 0.0)
        cop_set = next((r for r in ts_rows if "copilot capacities" in (r["title"] or "").lower()), None)
        if ai_cost > 0:
            act("gov", "Evaluate a separate capacity for Copilot",
                f"AI cost {money(ai_cost)}, {pc(ai_cost / total_cost if total_cost else 0)} of the total. On its own capacity it would be easier to charge back.",
                f"Tenant setting “{cop_set['title']}”: {'on' if cop_set['enabled'] else 'off'}" if cop_set else "AI meters in Cost Management", "Cost Management and tenant settings" if cop_set else "Cost Management", owner=focus_owner)
        if untagged:
            act("gov", "Tag every capacity with its cost center",
                "Tags such as costCenter, owner and environment let you split the cost and set budgets by area in Cost Management.",
                ", ".join(f"{c['name']} ({c['sku']})" for c in untagged), "Azure Resource Manager", owner=owner_of_all(untagged))
        if ref_failed:
            act("gov", f"Fix {count(len(ref_failed), 'failed refresh', 'failed refreshes')}", "The people who use these models may be looking at old data.",
                "; ".join(f"{r['name']} ({r['ws']})" + (f", last run {dmon(r['last'])}" if r["last"] else "") for r in ref_failed), "Power BI refreshes", owner=owner_in(r["wsid"] for r in ref_failed))
        if idle_ws:
            act("gov", f"Review {count(len(idle_ws), 'paid workspace')} without recorded activity",
                f"No operations or Spark sessions in the {days_read}. Ask the owners before you archive anything.",
                ", ".join(r["name"] for r in idle_ws[:12]) + (" …" if len(idle_ws) > 12 else ""), "Fabric inventory and activity", owner=owner_in(r["id"] for r in idle_ws))
        if trials:
            act("gov", "Plan the end of the trial capacity", "Decide which work needs a paid capacity before the trial ends.",
                ", ".join(f"{c['name']} (" + ", ".join(count(c[k], word) for k, word in (("ws", "workspace"), ("items", "item")) if c[k] is not None) + ")" if c["ws"] is not None or c["items"] is not None else c["name"] for c in trials), "Fabric capacities")
        if stale_items:
            act("gov", f"Review {count(len(stale_items), 'item')} unchanged for more than 90 days", "Check whether people still use them before you retire them.",
                ", ".join(f"{item_kind(t)}: {n}" for t, n in stale_types.most_common(6)), "Fabric inventory")

        # ================================================================== 6. CHARTS AND TABLES
        def pill(level, text):
            return f'<span class="st st-{level}">{E(text)}</span>'

        def swatch(color):
            return f'<span class="sw" style="background:{color}"></span>'

        def cat_sw(cat):
            return swatch(CATS.get(cat, CATS["other"])[1])

        def keys(pairs):
            return '<ul class="keys">' + "".join(f"<li>{swatch(color)}{E(label)}</li>" for color, label in pairs) + "</ul>"

        def table(cols, rows, foot=(), empty="No records.", sortable=True, page=0, cls=""):
            """cols: (label, kind). Kinds: t text, n number, x text, w long text and r number without sorting. A cell is html or (html, sort value). page: rows shown before "Show all"."""
            head = []
            for label, kind in cols:
                right = ' class="n"' if kind in "nr" else ""
                sort = sortable and kind in "tn"
                head.append(f'<th scope="col"{right}' + (f' data-sort="{"num" if kind == "n" else "txt"}"><button type="button" class="sb">{label}</button><span class="po">{label}</span></th>' if sort else f">{label}</th>"))

            def cells(row):
                out = []
                for (label, kind), cell in zip(cols, row):
                    text, sort_value = cell if isinstance(cell, tuple) else (cell, None)
                    out.append(f'<td{" class=n" if kind in "nr" else " class=w" if kind == "w" else ""} data-h="{label}"' + (f' data-v="{E(str(sort_value))}"' if sort_value is not None else "") + f">{text}</td>")
                return "".join(out)

            body = "".join(f"<tr>{cells(row)}</tr>" for row in rows) or f'<tr><td colspan="{len(cols)}" class="muted">{empty}</td></tr>'
            tail = "".join(f'<tr{" class=tot" if total else ""}>{cells(row)}</tr>' for row, total in foot)
            return (f'<div class="tw"><table class="stk{cls}"{" data-sortable" if sortable and rows else ""}{f" data-page={page}" if page and len(rows) > page + 2 else ""}><thead><tr>{"".join(head)}</tr></thead><tbody>{body}</tbody>'
                    + (f"<tfoot>{tail}</tfoot>" if tail else "") + "</table></div>")

        def name_cell(title, small="", key=None):
            plain = re.fullmatch(r"(Person|Group|App|System|Resource) \d+", title or "")
            return f'<span class="rn{" nw" if plain else ""}">{E(title)}</span>' + (f'<span class="sm">{small}</span>' if small else ""), key or title

        def tag(text):
            return f'<span class="nw">{E(text)}</span>'

        def first(lines, size):
            """Lines of a cell. A group can open hundreds of workspaces."""
            return "<br>".join(lines[:size] + ([f'<span class="muted">and {len(lines) - size} more</span>'] if len(lines) > size else [])) or "—"

        def type_cell(cat):
            return f'<span class="ty">{cat_sw(cat)}<span>{E(CATS.get(cat, CATS["other"])[0])}</span></span>'

        def num(value, text=None):
            return (text if text is not None else fn(value)), round(value, 5)

        def tiles(rows, cls=""):
            return f'<ul class="tiles{cls}">' + "".join(f'<li><span class="h">{label}</span><b>{value}</b>{small}</li>' for label, value, small in rows) + "</ul>"

        def note(text, warn=False):
            return f'<div class="note{" warn" if warn else ""}">{ICON_WARN if warn else ICON_INFO}<p>{text}</p></div>'

        def bars(rows):
            """Rows: label (html), value (html), share of the bar from 0 to 1, colour and small text."""
            return '<ul class="bars">' + "".join(
                f'<li><span>{label}</span><b>{value}</b><span class="t"><i style="width:{max(0, min(share, 1)) * 100:.1f}%;background:{color}"></i></span>'
                + (f"<small>{small}</small>" if small else "") + "</li>" for label, value, share, color, small in rows) + "</ul>"

        def card(title, body, sub="", button="", cls=""):
            head = f"<div><h3>{title}</h3>" + (f'<p class="sub">{sub}</p>' if sub else "") + "</div>"
            return f'<div class="card{cls}">' + (f'<div class="ch">{head}{button}</div>' if button else head) + f"{body}</div>"

        def axis(value):
            """A round top for the scale and how many equal parts it has."""
            if value <= 0:
                return 1, 1
            unit = 10 ** math.floor(math.log10(value))
            return next((m * unit, parts) for m, parts in ((1, 5), (1.5, 3), (2, 4), (2.5, 5), (3, 3), (4, 4), (5, 5), (6, 3), (8, 4), (10, 5)) if value <= m * unit * 1.0001)

        cat_order = [c for c, _ in sorted(cat_cost.items(), key=lambda kv: (kv[0] != "idle", kv[0] == "storage", -kv[1])) if cat_cost[c] > 0.005]

        def chart_days():
            totals = [sum(day_cat[k].values()) for k in all_days]
            top, parts = axis(max(totals))
            decimals = 0 if top / parts >= 1 and float(top / parts).is_integer() else 1 if top / parts >= 0.1 else 2
            grid = "".join(f'<span style="bottom:{100 * i / parts:.2f}%"><em>{fn(top * i / parts, decimals)}</em></span>' for i in range(parts + 1))
            columns, hours, marks = [], [], []
            for i, k in enumerate(all_days):
                on, dt = on_day.get(k, 0), datetime.strptime(k, "%Y%m%d")
                tip = [f"{dlabel(k)}: {money(totals[i]) if day_cat[k] else 'no billing records'}"] + [f"{CATS[c][0]}: {money(day_cat[k][c])}" for c in cat_order if day_cat[k].get(c, 0) > 0] + ([f"Capacity on: {fn(on, 1)} h"] if hours_known else [])
                layers = "".join(f'<i{" class=g" if day_cat[k][c] / top > 0.013 else ""} style="height:{100 * day_cat[k][c] / top:.2f}%;background:{CATS[c][1]}"></i>' for c in cat_order if day_cat[k].get(c, 0) > 0)
                columns.append(f'<div class="db{"" if k <= settled_day else " soft"}" title="{E(chr(10).join(tip))}">{layers}</div>')
                hours.append(f'<i style="opacity:{min(0.15 + 0.85 * on / 24, 1) if on > 0.05 else 0:.2f}"></i>')
                if days_n <= 7 or (i % 2 == 0 if days_n <= 14 else dt.weekday() == 0):
                    place = f'class="e" style="right:{100 * (days_n - 1 - i) / days_n:.2f}%"' if days_n > 14 and i > days_n - 3 else f'style="left:{100 * (i + 0.5) / days_n:.2f}%"'
                    marks.append(f"<span {place}><b>{WD[dt.weekday()]}</b> {dmon(dt)}</span>")
            best = max(range(len(all_days)), key=lambda i: totals[i])
            label = f"Cost by day, from {dlabel(all_days[0])} to {dlabel(all_days[-1])}. Highest day: {dlabel(all_days[best])}, {money(totals[best])}."
            return (f'<div class="dc" role="img" aria-label="{E(label)}"><div class="dgrid">{grid}</div><div class="dbars" style="--n:{len(all_days)}">{"".join(columns)}</div></div>'
                    + (f'<div class="don" style="--n:{len(all_days)}" aria-hidden="true">{"".join(hours)}</div>' if hours_known else "") + f'<div class="dx" aria-hidden="true">{"".join(marks)}</div>')

        act_hour = Counter((t.strftime("%Y%m%d"), t.hour) for t in work_times)
        ah_max = max(act_hour.values(), default=1)
        tails = [(r["last"], r["b"]) for r in cov_runs if r["tail"] and r["tail"] > 0.05]

        spark_spans = []  # [start, end, sessions, item]. Sessions that overlap or follow each other are one line in the chart.
        for x in sorted(livy_focus, key=lambda x: x["start"]):
            end = x["end"] or x["start"]
            if spark_spans and x["start"] <= spark_spans[-1][1] + timedelta(minutes=5):
                spark_spans[-1][1], spark_spans[-1][2] = max(spark_spans[-1][1], end), spark_spans[-1][2] + 1
            else:
                spark_spans.append([x["start"], end, 1, x["item"]])

        def chart_hours():
            def bar(cls, a, b, day0, tip, extra=""):
                start, end = max(a, day0), min(b, day0 + timedelta(days=1))
                if end <= start:
                    return ""
                left, width = (start - day0).total_seconds() / 864, max((end - start).total_seconds() / 864, 0.25)
                return f'<i class="{cls}" style="left:{left:.2f}%;width:{width:.2f}%{extra}" title="{E(tip)}"></i>'

            rows_ = []
            for k in all_days:
                day0, unread = datetime.strptime(k, "%Y%m%d").replace(tzinfo=timezone.utc), k not in complete_dates
                bars_ = [bar("on un" if unread else "on", a, b, day0, f"On from {moment(a)} to {moment(b)} UTC" + (". No activity data for this day" if unread else "")) for a, b in focus_iv]
                bars_ += [bar("tail", a, b, day0, f"On after the last activity: {moment(a)} to {moment(b)} UTC ({fn((b - a).total_seconds() / 3600, 1)} h)") for a, b in tails]
                for hh in range(24):
                    n_ = act_hour.get((k, hh), 0)
                    if n_:
                        start = day0 + timedelta(hours=hh)
                        end = next((a for a, _ in tails if start < a < start + timedelta(hours=1)), start + timedelta(hours=1))  # Work ends at the last activity.
                        gap = (end - start) * 0.14
                        bars_.append(bar("op", start + gap, end - gap, day0, f"{dlabel(k)}, {hh:02d}:00 UTC: {count(n_, 'operation')}", f";height:{14 + 58 * math.sqrt(n_ / ah_max):.0f}%"))
                bars_ += [bar("sp", a, b, day0, f"Spark, {item if n_ == 1 else count(n_, 'session')}: {hhmm(a)} to {hhmm(b)} UTC") for a, b, n_, item in spark_spans if a < day0 + timedelta(days=1) and b > day0]
                rows_.append(f'<div class="tl-r{" mo" if day0.weekday() == 0 else ""}"><span>{dlabel(k)}</span><div class="tl-t">{"".join(bars_)}</div><b>{fn(on_day.get(k, 0), 1)} h</b></div>')
            scale = "".join(f'<i style="left:{hh / 24 * 100:.2f}%">{hh:02d}<u>:00</u></i>' for hh in range(0, 25, 3))
            label = f"Hours on and hours with activity for each day, in UTC. The capacity was on for {fn(on_hours, 1)} hours." + (f" In the settled days, {fn(tail_h, 1)} of them were after the last recorded activity." if cov_runs else "")
            return f'<div class="tl" role="img" aria-label="{E(label)}"><div class="tl-r tl-h"><span></span><div class="tl-x">{scale}</div><b>Hours on</b></div>{"".join(rows_)}</div>'

        def chart_week():
            head = "".join(f'<th scope="col"{"" if hh % 3 == 0 else " class=x"}><span>{hh:02d}</span></th>' for hh in range(24))
            rows_ = []
            for d_ in range(7):
                cells = []
                for hh in range(24):
                    v = heat[d_][hh]
                    shade = f' style="background:{clear(BRAND_COLORS["strong"], 0.14 + 0.86 * math.sqrt(v / max(heat_max, 1)))}"' if v else ""
                    cells.append(f'<td title="{WD[d_]} {hh:02d}:00 UTC: {count(v, "operation")}"><i{shade}></i></td>')
                rows_.append(f'<tr><th scope="row">{WD[d_]}</th>{"".join(cells)}</tr>')
            return f'<table class="heat"><thead><tr><th><span class="vh">Day</span></th>{head}</tr></thead><tbody>{"".join(rows_)}</tbody></table>'

        mon = defaultdict(Counter)
        for r in monthly_rows:
            if r.get("month"):
                mon[r["month"]][(r.get("rid") or "").rsplit("/", 1)[-1] or "Fabric capacities"] += r.get("cost") or 0
        mon_keys = sorted(mon)
        cur_month = win1.strftime("%Y-%m")
        mon_tot = {k: sum(v.values()) for k, v in mon.items()}
        mon_caps = sorted({c for v in mon.values() for c in v}, key=lambda c: -sum(mon[k][c] for k in mon_keys))
        MON_COL = ["#3f5468", "#a9bccb", "var(--main)", "#7b55a3", "#3f78b5"]

        def chart_months():
            top, columns, marks, words = max(mon_tot.values()) or 1, [], [], []
            for k in mon_keys:
                name, now_ = f"{MON[int(k[5:7]) - 1]} {k[:4]}", k == cur_month
                parts = [(c, mon[k][c], MON_COL[j % len(MON_COL)]) for j, c in enumerate(mon_caps) if mon[k].get(c, 0) > 0]
                tip = chr(10).join([f"{name}{' (month to date)' if now_ else ''}: {money(mon_tot[k])}"] + [f"{c}: {money(v)}" for c, v, _ in parts])
                layers = "".join(f'<i style="height:{100 * v / (mon_tot[k] or 1):.2f}%;background:{color}"></i>' for _, v, color in parts)
                columns.append(f'<div class="mcol{" now" if now_ else ""}" title="{E(tip)}"><div class="mv">{fn(mon_tot[k])}</div><div class="mtrack" style="height:{88 * mon_tot[k] / top:.1f}%">{layers}</div></div>')
                marks.append(f"<div><b>{name[:3]}</b> {'to date' if now_ else k[:4]}</div>")
                words.append(f"{name}: {money(mon_tot[k])}")
            return (f'<div class="chart" data-end><div class="mw"><div class="mc" style="--n:{len(mon_keys)}" role="img" aria-label="{E("; ".join(words))}">{"".join(columns)}</div>'
                    f'<div class="mx" style="--n:{len(mon_keys)}" aria-hidden="true">{"".join(marks)}</div></div></div>')

        METER_HELP = [
            ("compute pool", "Capacity that was on and that no work used. Fabric bills the whole capacity while it is on."),
            ("capacity overage", "Use above the size of the capacity, billed at the overage price."),
            ("copilot and ai", "Copilot, data agents and other AI features."), ("ontology ai", "AI functions over the ontology."),
            ("operations agents", "Agents that watch real-time data."), ("spark", "Notebooks, Spark jobs and lakehouse loads."),
            ("ontology", "Fabric IQ: business model of the data."), ("graph", "Fabric IQ: graph of related data."),
            ("onelake cache", "Data kept in cache for fast queries."), ("onelake storage", "Data stored in OneLake."), ("onelake", "Reads and writes in OneLake."),
            ("eventhouse", "Real-time database: running time and queries."), ("eventstream", "Intake and processing of real-time events."), ("activator", "Alerts and rules over real-time data."),
            ("data warehouse", "Warehouse queries and SQL queries on lakehouses."), ("sql database", "SQL database in Fabric."), ("power bi", "Reports, queries and model refreshes."),
            ("data movement", "Copy steps in pipelines."), ("data orchestration", "Running and coordinating pipelines."), ("dataflow", "Dataflows Gen2."),
            ("user data functions", "User data functions."), ("graphql", "API for GraphQL."), ("mirroring", "Copies of external databases in OneLake."),
        ]

        def meter_help(name):
            return next((text for key, text in METER_HELP if key in name.lower()), "Fabric meter billed on the capacity.")

        subc = raw.get("sub_costs") or []
        sub_total = sum(r["cost"] for r in subc)
        sub_svc = Counter()
        for r in subc:
            sub_svc[r["service"] or "Other"] += r["cost"]
        fabric_sub = sub_svc.get("Microsoft Fabric", 0.0)
        fab_adj = sorted([r for r in subc if r["cost"] >= 0.01 and r["service"] != "Microsoft Fabric" and "fabric" in r["rid"]], key=lambda r: -r["cost"])

        def rshort(rid):
            p = rid.split("/")
            return p[-1], p[p.index("resourcegroups") + 1] if "resourcegroups" in p else ""

        drv_top = {}
        for cat in DRIVER:
            w = Counter()
            for (rid, c), use in drv.items():
                for ws, v in use.items() if c == cat else ():
                    w[ws] += cap_cat[rid][cat] * v / drv_tot[rid, cat]
            if sum(w.values()):
                drv_top[cat] = [(ws_label(k), v / sum(w.values())) for k, v in w.most_common(3)]
        item_by_cat = defaultdict(Counter)
        for e in work_ev:
            if e["it"] and e["pay"] == "bill":
                item_by_cat[e["cat"]][e["it"]] += 1
        for x in livy:
            if x["pay"] == "bill":
                item_by_cat["spark"][x["item"]] += x["run"]

        # Work and workspaces that take no part of this bill.
        unread_caps = [c for c in pbi_caps if cost_ok and pays_of.get((c.get("id") or "").lower(), ("", ""))[0] == "other" and (c.get("id") or "").lower() in ws_cap.values()]
        unread_ws = sum(ws_cap[w] in {(c.get("id") or "").lower() for c in unread_caps} for w in ws_cap)
        no_cost_there = f"The cost of {count(unread_ws, 'workspace')} on {caps_text(unread_caps)} is not known: {'its' if len(unread_caps) == 1 else 'their'} bill was not read." if unread_caps else ""
        unpaid_ops, unpaid_runs = sum(e["pay"] == "none" for e in work_ev), sum(x["pay"] == "none" for x in livy)
        no_longer = "a capacity that Fabric no longer lists"
        far_ops, gone_ops = (Counter(capacity_of(x["at"])[1] for x in work_ev + livy if x["pay"] == pay and not capacity_of(x["at"])[0]) for pay in ("other", "gone"))
        named = lambda ops: and_list([n for n in ops if n][:3] + (["others"] if "" in ops and len(ops) > 1 or len(ops) > 3 else [])) if any(ops) else ""
        no_part = []
        if unpaid_ops or unpaid_runs:
            no_part.append(f"{and_list([count(n, word) for n, word in ((unpaid_ops, 'operation'), (unpaid_runs, 'Spark session')) if n])} did not run on a paid capacity, so no part of the cost goes to that work.")
        if far_ops:
            no_part.append(f"{count(sum(far_ops.values()), 'operation')} ran on {named(far_ops) or 'a capacity'}{', which is' if named(far_ops) and len(far_ops) == 1 else ', which are' if named(far_ops) else ' that is'} not in this bill.")
        if gone_ops:
            no_part.append(f"{count(sum(gone_ops.values()), 'operation')} ran on {no_longer if len(gone_ops) == 1 else 'capacities that Fabric no longer lists'}{f' ({named(gone_ops)})' if named(gone_ops) else ''}, so {'its' if len(gone_ops) == 1 else 'their'} cost is not allocated.")
        no_part = " ".join(no_part) if cost_ok else ""

        def cash(value):
            return "—" if not cost_ok or value is None else value if value == NOT_PAID else money(value)

        # The chargeback is shown in cents that add up exactly to the billed total (largest remainder, at most one cent per row).
        extra_rows = []
        cb_sum = sum(r["total"] for r in cb)
        residual = total_cost - cb_sum - no_ws_cost - unassigned_total
        spark_read = bool(livy) or was_read("spark")
        # Hours of Spark are known only where every session of the workspace could be read.
        spark_hours = lambda hours, known=True: hours if hours > 0 or spark_ok and known else None
        spark_bias = (f"Spark was not read in {count(blind_ws, 'other workspace')} of this capacity, so the whole Spark cost is shared among the workspaces that were read. Their part may be too high."
                      if blind_ws and livy_total_s and spark_cost > 0.005 else "")
        no_signal = lambda c: "no use was recorded" if (spark_read if c == "spark" else use_read) else "the use was not read"
        if idle_unshared > 0.005:
            # Without any use to share it, the unused capacity belongs to nobody.
            extra_rows.append(["Capacity on without use, not shared: " + no_signal("idle"), idle_unshared])
            residual -= idle_unshared
        if no_ws_cost > 0.005:
            extra_rows.append(["Operations without a workspace in the event", no_ws_cost])
        gone_cost = Counter()
        for rid in gone_rids:
            gone_cost[rid.rsplit("/", 1)[-1]] += cap_cost[rid]
        for name, v in gone_cost.items():
            residual -= v
            if v > 0.005:
                extra_rows.append([f"{name}, {no_longer}", v])
        if abs(residual) > 0.005:
            extra_rows.append(["Workspaces deleted or not in the inventory" if was_read("workspaces") else "Workspaces without a name: the list was not read", residual])
        for c, v in unassigned.most_common():
            if v > 0.005:
                extra_rows.append([f"{CATS[c][0]}: {no_signal(c)}" if c in DRIVER else f"Shared platform cost: {CATS[c][0]}", v])
        exact = [r["total"] for r in cb] + [v for _, v in extra_rows]
        cents = [math.floor(v * 100 + 1e-7) for v in exact]
        total_c = round(total_cost, 2)
        spare = round(total_c * 100) - sum(cents)
        for i in sorted(range(len(exact)), key=lambda i: cents[i] - exact[i] * 100)[:max(0, min(spare, len(exact)))]:
            cents[i] += 1
        for r, value in zip(cb, cents):
            r["total_c"] = value / 100
            r["direct_c"] = round(min(r["direct"], r["total_c"]), 2)
            r["idle_c"] = round(r["total_c"] - r["direct_c"], 2)
        for row, value in zip(extra_rows, cents[len(cb):]):
            row.append(value / 100)
        for g in [g for g in grp_list if g["exposure"] not in (None, NOT_PAID)]:
            g["exposure"] += sum(cb_by_id[w]["total_c"] - cb_by_id[w]["total"] for w in g["ws"] if w in cb_by_id)
        cb_sum_c = round(sum(r["total_c"] for r in cb), 2)

        def size_text(r):
            return f"F{r['from']} to F{r['to']} {'after' if r.get('after') else 'on'} {dmon(r['t'] or datetime.strptime(r.get('after') or r['day'], '%Y%m%d'))}" + (f", by {plabel(pkey(r['who']))}" if r["who"] else "")

        reasons = []  # label, detail and effect in money
        if change:
            now_, old_ = change["now"], change["before"]
            by_size = "; ".join([size_text(r) for r in resizes[:2]] + ([f"and {count(len(resizes) - 2, 'more change')}"] if len(resizes) > 2 else [])) or (f"{fn(old_['cu'] / old_['hours'], 1)} CU to {fn(now_['cu'] / now_['hours'], 1)} CU" if min(old_["hours"], now_["hours"]) > 0.5 else "")
            by_price = f"{fn(old_['cu_cost'] / old_['cu'], 4)} to {fn(now_['cu_cost'] / now_['cu'], 4)} {CUR}" if min(old_["cu"], now_["cu"]) > 0.5 else ""
            born = f"the capacity was created on {dmon(focus_created)}" if focus_created else ""  # it has more hours now because it did not exist before
            of_new = f" ({born})" if born else ""
            detail = {"hours": ("Hours on", f"{fn(old_['hours'], 0)} h to {fn(now_['hours'], 0)} h{of_new}" if hours_known else born), "size": ("Size of the capacity", by_size),
                      "cu": ("Capacity on", f"{fn(old_['cu'])} to {fn(now_['cu'])} CU-hours{of_new}"), "price": ("Price per CU-hour", by_price), "overage": ("Capacity overage", "Use above the size of the capacity"),
                      "storage": ("OneLake storage", "Data stored"), "others": ("Other capacities", "")}
            reasons = [(*detail[key], round(value, 2)) for key, value in change["effects"]]
            rest = round(round(change["delta"], 2) - sum(value for *_, value in reasons), 2)
            if rest:
                reasons.append(("Small differences", "", rest))

        def change_text(page=False):
            """One sentence: how much the cost changed and the main reason."""
            if not change:
                return ""
            bold = (lambda x: f"<b>{x}</b>") if page else (lambda x: x)
            n_, share = len(settled_days), change["pct"]
            if share is None:
                return "There was no cost in the weeks before to compare with."
            if abs(share) < 0.02:
                return f"The cost is about the same as in the {n_} days before ({share:+.1%})."
            up = change["delta"] > 0
            text = f"The last {n_} settled days cost {bold(money(abs(change['delta']), 0) + (' more' if up else ' less'))} than the {n_} before ({share:+.0%})"
            main = next((r for r in reasons if (r[2] > 0) == up and r[0] != "Small differences"), None)
            words = {"Hours on": "the hours on", "Size of the capacity": "the size", "Capacity on": "the time and size of the capacity", "Price per CU-hour": "the price", "Capacity overage": "the overage",
                     "OneLake storage": "the storage", "Other capacities": "other capacities"}
            if main:
                text += f", mostly because of {words[main[0]]}" + (f": {E(main[1]) if page else main[1]}" if main[1] and main[0] not in ("Capacity overage", "OneLake storage") else "")
            return text + "."

        # ================================================================== 7. PAGE
        ok_src = sum(1 for v in checks if v.get("status") in ("ok", "not_applicable"))
        settled_cost = sum(c["cost"] for c in crow if c["date"] in settled_days)
        settled_idle = sum(c["cost"] for c in crow if c["date"] in settled_days and meter_cat(c["meter"]) == "idle")
        idle_pct = settled_idle / settled_cost if settled_cost else idle_cost / total_cost if total_cost else 0
        stor = cat_cost.get("storage", 0.0)
        period_dates = f"{dmon(win0, ' %Y') if win0.year != last_day.year else dmon(win0)} to {dmon(last_day, ' %Y')}"
        est_on = hourly * on_hours
        lead, second = [], []
        log_read = (sources.get("activity_log") or {}).get("status") == "ok"  # then, without hours on, what is missing is the capacity
        if cost_ok:
            lead.append(f"{'In this simulation, ' if simulated else ''}Microsoft Fabric cost <b>{money(total_cost)}</b> in the last {days_n} closed days"
                        + (f", <b>without {E(cost_without)}</b>: {not_read_why}" if cost_without else f" in {read_subs}" if more_caps else "") + ".")
            if more_caps:
                lead.append("<b>Other capacities are not known</b>: " + ("a <b>Fabric administrator</b> has to approve the agent identity first." if fabric_denied else "Fabric did not give their list."))
            if focus_cu and cu_billed:
                used = f"{'only ' if util_all < 0.6 else ''}<b>{pc(util_all, 0)}</b> of what was paid for in that time."
                lead.append(f"The {E(focus_sku)} capacity was on for <b>{fn(on_hours, 0)} hours</b> ({pc(uptime, 0)} of the time), and work used {used}" if hours_known else
                            f"While the {E(focus_sku)} capacity was on, work used {used}")
            if change:
                second.append(change_text(True))
            if headline_save >= 1:
                second.append(f"Pausing the capacity one hour after the last activity could save about <b>{money(headline_save, 0)} a month</b>.")
        else:
            if need_fabric:
                lead.append(f"The agent <b>cannot read Microsoft Fabric{' or any Azure subscription' if no_subs else ''} yet</b>." if fabric_off else "The agent <b>can read only a part of Microsoft Fabric</b>.")
                lead += [] if no_subs and fabric_off else [E(cost_fact.replace("the agent can read", "it can read"))]
                lead.append("So what Fabric costs, who uses it and what can be saved are <b>not known</b>.")
            elif asks or bill_gap:
                lead += ["What Microsoft Fabric costs is <b>not known yet</b>.", E(cost_fact)]
            else:
                lead.append("The billed cost could not be read in this run.")
            second += [text for _, _, text in asks]
            if price_cu and focus_cu and on_hours and hours_known:
                lead.append(f"As a reference, {fn(on_hours, 0)} hours of an {E(focus_sku)} capacity at the public price are about <b>{money(est_on, 0)}</b>. This is not the bill.")
        provenance = ("All data is simulated: a fictional company built inside the tool, without network."
                      if simulated else "Read with the agent identity, read-only. This is an analysis, not an invoice. A source that was not read is reported as unknown, never as zero.")
        n_kind = Counter(a["kind"] for a in actions)
        kind_words = {"access": ("approval", "approvals"), "save": ("saving", "savings"), "avoid": ("avoidable cost", "avoidable costs"), "scenario": ("scenario", "scenarios"),
                      "review": ("check", "checks"), "risk": ("risk", "risks"), "gov": ("governance point", "governance points")}
        if asks:
            v_cls, v_word, v_line = "review", "Access needed", " ".join(f"<b>{who}</b>: {E(what)}." for who, what, _ in asks if who)
        elif not cost_ok:
            v_cls, v_word, v_line = "review", "Partial view", "The cost of the period is not known yet." if bill_gap else "The billed cost could not be read in this run."
        else:
            v_cls, v_word = (("action", "Action required") if idle_pct >= 0.5 else
                             ("review", "Review recommended") if idle_pct >= 0.2 or headline_save >= 1 or n_kind.get("risk") else ("review", "Partial view") if cost_without or more_caps else ("ok", "On track"))
            v_line = (f"<b>{pc(idle_pct, 0)}</b> of the cost {'that was read ' if cost_without else ''}is capacity that was on and that no work used." if crow else "There was no Fabric cost in the period.") + (
                f" The cost of <b>{E(cost_without)}</b> is missing." if cost_without else " Other capacities are not known." if more_caps else "")
        v_more = (f"<b>{count(len(actions), 'proposed action')}</b>: " + ", ".join(count(n_kind[k], *kind_words[k]) for k in kind_words if n_kind.get(k)) + ".") if actions else "No actions were found with the data that was read." if partial else "No actions were found."
        parts_of_cost = [("Used by work", consumption_cost, "var(--main)"), ("On without use", idle_cost, CATS["idle"][1]), ("Storage", stor, CATS["storage"][1])]
        dist = ""
        if cost_ok and total_cost:
            dist = (f'<div class="dist"><div class="dist-h">Where the cost goes · <b>{money(total_cost)}</b></div><div class="track" role="img" aria-label="'
                    + E("; ".join(f"{label}: {money(v)}" for label, v, _ in parts_of_cost if v > 0)) + '">'
                    + "".join(f'<i style="width:{v / total_cost * 100:.2f}%;background:{color}"></i>' for _, v, color in parts_of_cost if v > 0) + '</div><div class="legend">'
                    + "".join(f'<span>{swatch(color)}{label} <b>{money(v)}</b> {pc(v / total_cost)}</span>' for label, v, color in parts_of_cost if v > 0) + "</div></div>")

        def kpi(value, unit, label, small):
            return f'<div class="kpi"><div class="v">{value}{f"<small>{unit}</small>" if unit else ""}</div><div class="l">{label}</div><div class="s">{small}</div></div>'

        # What may still move is said next to the figure.
        cost_note = "; ".join(f"{dlabel(x['date'])} shows {pc(x['share'], 0)} of what its hours on explain, so the total can " + ("go down" if x["share"] > 1 else "go up") for x in unsettled) or f"The last {SETTLE_DAYS} days can still change"
        kpis = [kpi(fn(total_cost, 2), E(CUR), "Cost of the period", E((f"Without {cost_without}. " if cost_without else f"Only in {read_subs}. " if more_caps else "") + cost_note) if crow else "No Fabric cost") if cost_ok else
                kpi("—", "", "Cost of the period", cost_short),
                kpi(fn(on_hours, 1), "h", "Hours on", f"of {fn(win_hours)} h ({pc(uptime, 0)} of the time)") if hours_known else kpi("—", "", "Hours on", "No capacity was found" if log_read else "The agent cannot read any subscription" if no_subs else "The Activity Log was not read completely"),
                kpi(pc(util_all, 0), "", "Capacity used while on", f"{fn(cu_consumed)} of {fn(cu_billed)} billed CU-hours did work") if cost_ok and cu_billed else
                kpi("—", "", "Capacity used while on", "Needs the billed CU-hours"),
                kpi(fn(hourly, 2), E(CUR), "Price per hour on", f"{focus_cu} CU × {fn(price_cu, 4)} {E(CUR)} per CU-hour") if hourly else
                kpi("0", E(CUR), "Price per hour on", "A reservation covers it") if reserved and focus_cu else
                kpi("—", "", "Price per hour on", "No valid price or capacity size"),
                kpi(fn(headline_save, 0 if headline_save >= 100 else 2), f"{E(CUR)}/month", "Possible saving", "Pausing one hour after the last activity") if pause_evaluable else
                kpi("—", "", "Possible saving", pause_reason)]
        simulated_text = f"Simulated data as of {dmon(gen, ' %Y')}" if demo else "Simulated data (test replay)"
        meta = [f'<span class="sim">{simulated_text}</span>' if simulated else "<span>Live data</span>",
                '<span class="warn">Partial coverage</span>' if partial else "", f"<span>{period_dates} · {days_n} days</span>",
                f"<span>{'Capacity' if cost_without or more_caps else 'Main capacity'} {E(focus_name)}{' (' + E(focus_sku) + ')' if focus_sku else ''}</span>" if focus_rid else "",
                f"<span>{ok_src} of {len(checks)} sources {'simulated' if simulated else 'read'} completely</span>", f"<span>{'People visible' if show_ids else 'People masked'}</span>",
                f'<span class="m-gen">Generated {dmon(made, " %Y %H:%M")} UTC</span>']
        nav = [("actions", "Actions", len(actions)), ("costs", "Costs", None), ("changes", "Why it changed", None), ("usage", "Hours on", None), ("consumers", "Who uses it", None), ("chargeback", "Chargeback", None),
               ("access", "Access", None), ("commitments", "Reservation", None), ("governance", "Governance", None), ("questions", "Questions", None),
               ("coverage", "Coverage", None), ("conclusion", "Next step", None)]

        def section(key, title, sub, body):
            return f'<section class="sec" id="{key}" aria-labelledby="h-{key}"><div class="sh"><h2 id="h-{key}">{title}</h2><p>{sub}</p></div>{body}</section>'

        body = []
        if demo:
            body.append(note(f"<b>{simulated_text}.</b> The demo always ends on the 18th of a month, so it looks the same on any day. {DEMO_NOTE}"))
        else:
            body.append(note(f"<b>Read-only. Not an invoice.</b> {E(scope_summary)}."))
        unread = len(missing_dates)
        if fabric_off:
            if cost_ok:
                body.append(note("<b>Fabric denied access to the agent identity.</b> " + ("This report has the billed cost, the hours on, the reservation and the size. " if cost_ok and hours_known else "")
                                 + f"Who uses Fabric, the chargeback, the pause saving and the governance are not known yet. {see_fix}", True))
        elif not use_read:
            body.append(note(f"<b>The Fabric activity was not read.</b> Who uses Fabric, the chargeback and the pause saving need it. No day is treated as idle. {how_to_fix}", True))
        elif missing_dates:
            body.append(note(f"<b>Activity data: {act_ok} of {days_n} days.</b> " + (fewer_days + " " if activity_limited else "") + ("The Fabric activity API only offers the last 28 UTC dates, today included. " if days_n > 27 else "")
                             + f"{count(unread, 'day')} without data {'is' if unread == 1 else 'are'} never treated as idle: {'it adds' if unread == 1 else 'they add'} no saving. "
                             "The chargeback uses the activity of the days that were read.", activity_src.get("status") != "ok"))
        if use_read and not spark_read:
            body.append(note(f"<b>The Spark sessions were not read.</b> The pause saving and the Spark part of the chargeback need them. {spark_fix}", True))
        if "budget" in sources:
            body.append(note(f"<b>The time to read the data was not enough.</b> {more_time}", True))
        if not cost_ok:
            if not asks or cost_next or hourly:
                body.append(note(f"<b>The billed cost is not available.</b> {E(cost_why)}" + (f" {E(cost_fix)}" if elsewhere_too and not asks else "") + (" Estimates use the public price: they are not the bill and not a guaranteed saving." if hourly else ""), True))
        elif not crow:
            body.append(note("<b>No Fabric cost in the period.</b> " + (f"The capacity {E(focus_name)} {'was not on' if hours_known else 'has no cost'} in these {days_n} days." if focus_rid else
                                                                        "Fabric lists no capacity with a bill in Azure. A trial capacity has none.")))
        elif unsettled:
            body.append(note(f"<b>The cost of the period can still change.</b> {E(sentence(cost_note))} Azure corrects it when it finishes processing that day. The conclusions leave out the last {SETTLE_DAYS} days.", True))
        if cost_ok and reserved:
            body.append(note("<b>A reservation probably covers this capacity.</b> The bill shows " + (f"{fn(price_cu, 4)} {E(CUR)} per CU-hour, far below the public price of {fn(list_price, 4)}" if price_cu else "no cost for its hours on")
                             + ". A reservation is billed apart, so this report does not include it, and a pause saves only what is not covered.", True))

        # ---------------------------------------------------------------- actions
        kind_pill = {"access": ("Approval", "warn"), "save": ("Saving", "ok"), "avoid": ("Avoidable cost", "info"), "scenario": ("Scenario", "info"), "review": ("Check", "warn"), "risk": ("Risk", "warn"), "gov": ("Governance", "neutral")}
        ali = []
        for n_, a in enumerate(actions, 1):
            label, level = kind_pill[a["kind"]]
            side = (f'<span class="a-sv">{money(a["value"], 0 if a["value"] >= 100 else 2)}<small>{a["per"]}</small></span><span class="a-wh">{E(a["basis"])}</span>') if a["value"] else ""
            if a["owner"] is not False:
                side += f'<span class="a-ow">Owner: <b>{E(a["owner"]["name"])}</b><small>{E(a["owner"]["source"])}</small></span>' if a["owner"] else '<span class="a-wh">No owner in the tags</span>'
            ali.append(f'<li data-kind="{a["kind"]}"><span class="no">{n_}</span><div><div class="a-t">{pill(level, label)}<b>{E(a["title"])}</b></div><p class="a-do">{E(a["why"])}</p>'
                       f'<p class="a-ev">Evidence: {E(a["evidence"])} Source: {E(a["src"])}.</p></div><div class="a-side">{side}</div></li>')
        chips = "".join(f'<button type="button" class="btn" data-kind="{k}" aria-pressed="false">{label}<small>{n_kind[k]}</small></button>' for k, (label, _) in kind_pill.items() if n_kind.get(k))
        afilter = (f'<div class="afilter" role="group" aria-label="Filter actions by type"><button type="button" class="btn" data-kind="all" aria-pressed="true">All<small>{len(actions)}</small></button>{chips}'
                   f'<span class="acount" aria-live="polite">{len(actions)} actions</span></div>') if len(actions) > 3 else ""
        left_out = [count(silent_runs, "interval without recorded activity", "intervals without recorded activity")] if silent_runs else []
        left_out += [count(unread_runs, "interval that touches a day without activity data", "intervals that touch days without activity data")] if unread_runs else []
        save_text = (f"Estimated saving if the capacity is paused one hour after the last recorded activity, based on {pause_basis}."
                     + (f" Left out: {' and '.join(left_out)}." if left_out else "") + " Days without data add no saving, so the estimate is on the low side. The other actions are not added to this figure." + blind_note
                     if pause_evaluable else f"The saving of an earlier pause cannot be estimated. {pause_reason}")
        body.append(section("actions", "What to do next", "Savings, risks and checks found in this period, each with its evidence. Monthly figures project the period to 30 days. "
                            "The owner comes from your tags or, inside a workspace, from its admin group. " + ("For an approval, it is the role that can give it. " if n_kind.get("access") else "") + "A person decides and acts: the agent changes nothing.",
                            ("" if asks and not pause_evaluable else f'<div class="save"><span class="big">{fn(headline_save, 0 if headline_save >= 100 else 2) + f" {E(CUR)}<small> a month</small>" if pause_evaluable else "No estimate"}</span><p>{save_text}</p></div>') + afilter
                            + '<div class="card"><ol class="actions">' + ("".join(ali) or '<li><span class="no">–</span><div><div class="a-t"><b>No actions</b></div><p class="a-do">No opportunities were found with the data that could be read.</p></div></li>')
                            + "</ol></div>"))

        # ---------------------------------------------------------------- costs
        if not cost_ok:
            body.append(section("costs", "Where the money goes", "Cost by meter, by day and by month.", note(f"<b>This section needs the billed cost.</b> {E(cost_why)}", True)))
        else:
            lag = (f" It does not include {E(cost_without)}." if cost_without else f" Only in {read_subs}: other capacities are not known." if more_caps else "") + (f" {E(sentence(cost_note))}" if crow else "")
            by_cat = []
            for c in cat_order:
                tops = drv_top.get(c)
                who = ("Used mostly in " + ", ".join(f"{E(n)} ({pc(s, 0)})" for n, s in tops)) if tops else ("Not linked to one workspace" if c not in DRIVER else no_signal(c)[:1].upper() + no_signal(c)[1:])
                by_cat.append((cat_sw(c) + E(CATS[c][0]), f"{money(cat_cost[c])} · {pc(cat_cost[c] / total_cost if total_cost else 0)}", cat_cost[c] / max(cat_cost.values()), CATS[c][1], who))
            mrows = []
            for m in sorted(meters.values(), key=lambda m: -m["cost"]):
                if m["cost"] < 0.005:
                    continue
                tops = item_by_cat.get(m["cat"]) if m["cat"] in DRIVER else None
                mrows.append((name_cell(m["name"], E(meter_help(m["name"]))), type_cell(m["cat"]), num(m["qty"], f"{fn(m['qty'], 1)} {'GB-month' if m['cat'] == 'storage' else 'CU-h'}"),
                              num(len(m["days"])), num(m["cost"], f"<b>{money(m['cost'])}</b>"), num(m["cost"] / total_cost if total_cost else 0, pc(m["cost"] / total_cost if total_cost else 0)),
                              "".join(f'<span class="it" title="{E(k)}">{E(k)}</span>' for k, _ in tops.most_common(3)) if tops else "—"))
            how = (f'<p class="tx">A Fabric capacity is paid for every hour it is on, whether it is used or not: {money(hourly)} per hour for this {E(focus_sku or "capacity")}.</p>'
                   '<p class="tx">Each kind of work (Power BI, Spark, warehouse…) is billed for the capacity units (CU) that it uses. The rest appears as “Compute Pool”: capacity that was on and that no work used. '
                   'Do not charge it to one team without an agreed rule.</p>'
                   '<p class="tx">When the capacity is paused, Fabric settles the pending operations at once. That is why a day can cost a little more than hours on × CU.'
                   + ("" if match_err is None else " On the days with almost no use, the bill matched the hours on." if match_err < 0.001 else
                      f" On the days with almost no use, the largest difference was {pc(match_err)}.") + "</p>")
            side = card("How to read the cost", how)
            if subc:
                svc = bars([(E(s), f"{money(v)} · {pc(v / sub_total, 0) if v >= sub_total * 0.005 else '&lt;1%'}", v / max(sub_svc.values()), "var(--main)" if s == "Microsoft Fabric" else "#a9bccb", "") for s, v in sub_svc.most_common(6) if v >= 0.5])
                if fab_adj:
                    others = "".join(f'<li><span>{E(rshort(r["rid"])[0])} <span class="muted">· {E(r["service"])}, {E(rshort(r["rid"])[1])}</span></span><b>{money(r["cost"])}</b></li>' for r in fab_adj[:6])
                    svc += (f'<h3 class="gap">Other resources with “fabric” in the name or resource group</h3><p class="sub" style="margin:0">{money(sum(r["cost"] for r in fab_adj))} in total. They are not part of the '
                            f'Fabric cost. Check whether they belong to the solution.</p><ul class="bars thin">{others}</ul>')
                side += card("Fabric in the subscription" if len({r.get("sub") for r in subc}) == 1 else "Fabric in the subscriptions", svc, f"Same period, all services: Fabric is {pc(fabric_sub / sub_total if sub_total else 0, 0)} of {money(sub_total)}.", cls=" mt")
            blocks = [card(f"Cost by day, in {E(CUR)}", chart_days() + keys([(CATS[c][1], CATS[c][0]) for c in cat_order]), ("The line under each day shows the hours on: darker means more hours. " if hours_known else "") + f"The last {SETTLE_DAYS} days are lighter: their cost can still change.", cls=" keep"),
                      f'<div class="g2 top-a mt">{card("Cost by type of use", bars(by_cat))}<div>{side}</div></div>']
            if mon_keys:
                blocks.append(card(f"Cost by month, in {E(CUR)}", chart_months() + (keys([(MON_COL[j % len(MON_COL)], c) for j, c in enumerate(mon_caps)]) if len(mon_caps) > 1 else ""),
                                   f"From {dmon(history_start, ' %Y')} to {dmon(last_day, ' %Y')} UTC. This is separate context: it is not added to the period or to the chargeback. Months without records are not shown.", cls=" mt keep"))
            blocks.append(card("Cost by meter", table([("Meter", "t"), ("Type of use", "t"), ("Quantity", "n"), ("Days", "n"), ("Cost", "n"), ("Share", "n"), ("Most used items", "w")], mrows,
                                                      [(("Total", "", "", "", money(total_cost), "100%", ""), True)], cls=" meters"), "The meters add up to the cost of the period. Days: the ones with cost.",
                               '<button class="btn" type="button" data-csv="csv-meters" data-name="fabric-daily-cost-by-meter.csv">Download CSV by day and meter</button>', " mt"))
            body.append(section("costs", "Where the money goes", f"What Fabric billed, by day, by type of use and by meter.{lag}", "".join(blocks)))

        # ---------------------------------------------------------------- why it changed
        span = lambda days: f"{dmon(datetime.strptime(days[0], '%Y%m%d'))} to {dmon(datetime.strptime(days[-1], '%Y%m%d'), ' %Y')}"
        signed = lambda v, cents=False: f'<span class="{"up" if v > 0 else "down"}">{"+" if v > 0 else "−" if v < 0 else ""}{money(abs(v), 0 if abs(v) >= 100 and not cents else 2)}</span>'
        why = []
        if not change:
            why.append(note("<b>The change cannot be explained in this run.</b> It needs the billed cost of the period and of the weeks before.", True))
        else:
            n_ = len(settled_days)
            why.append(tiles([(f"These {n_} days", money(change["now"]["cost"], 0), span(settled_days)), (f"The {n_} days before", money(change["before"]["cost"], 0), span(before_days)),
                              ("Change", signed(change["delta"]), f"{change['pct']:+.0%}" if change["pct"] is not None else "No cost before"),
                              ("Hours on", f"{fn(change['now']['hours'], 0)} h" if hours_known else "—", f"{fn(change['before']['hours'], 0)} h before" if hours_known else "The Activity Log was not read")]))
            erows = [(f'<span class="rn">{label}</span>', E(detail), signed(value, True)) for label, detail, value in reasons]
            why.append(card("What explains the change", table([("Reason", "x"), ("Detail", "w"), ("Effect", "r")], erows, [(("Change", "", signed(round(change["delta"], 2), True)), True)], sortable=False, cls=" pair") if erows else
                            '<p class="tx">Nothing stands out: the hours on, the size and the price are about the same.</p>',
                            f"The settled days of the period against the same weekdays just before. The last {SETTLE_DAYS} days are left out, because their cost can still change."))
        if hours_known:
            routine = f"In the whole period: {count(sum(callers_resume.values()), 'start')} and {count(sum(callers_suspend.values()), 'pause')}."
            if usual_starter and usual_length:
                routine += f" On a usual day, {E(plabel(usual_starter))} starts it and it is on for {fn(usual_length, 1)} h. Only what was different is listed."
            elif focus_iv and not whole:
                routine += " It was on all the time."
            moved = [(tag(moment(m["t"]) if m["exact"] else dmon(m["t"])) + (f'<span class="sm">to {moment(m["until"])}</span>' if m.get("until") else ""), E(m["what"]),
                      E(author(m)[:1].upper() + author(m)[1:]) or "—", fn(m["hours"], 1) + " h" if m["hours"] else "—", money(m["cost"], 0) if m["cost"] else "—") for m in moves[:12]]
            why.append(card("Changes in the capacity", table([("When (UTC)", "x"), ("What happened", "w"), ("Who", "x"), ("Hours on", "r"), ("Extra cost", "r")], moved, sortable=False) if moved else
                            '<p class="tx">Nothing different: the starts and pauses follow the usual routine.</p>', routine, cls=" mt"))
        else:
            why.append(note("<b>Who started, paused or resized the capacity is not known.</b> " + ("No Fabric capacity was found in the subscriptions that were read." if log_read else
                                                                                                         "It comes from the Azure Activity Log, and it was not read completely."), True))
        body.append(section("changes", "Why the cost changed", "Hours on, size and price against the weeks before, and what was different in the capacity: what, when and who.", "".join(why)))

        # ---------------------------------------------------------------- hours on and pause
        effect = lambda w: pill("ok", "No activity affected") if w["conflicts"] == 0 else pill("warn", f"Activity affected on {count(w['conflicts'], 'day')}")
        wrows = [(f'<span class="rn nw">{utc_hour(w["hour"])}</span>', f"{fn(w['saved_h'], 1)} h", money(w["save"]), money(w["save"] * per_month, 0), str(w["days"]), effect(w)) for w in whatif if w["saved_h"] > 0.05]
        starters = ", ".join(E(plabel(c)) for c, _ in callers_resume.most_common(2))
        usage = []
        if not hours_known:
            usage.append(note("<b>The hours on are not known.</b> " + ("No Fabric capacity was found in the subscriptions that were read." if log_read else
                              "The starts and pauses come from the Azure Activity Log, and it was not read completely. The hour-by-hour view and the pause options need it too."), True))
        else:
            usage.append(tiles([("Hours on", f"{fn(on_hours, 1)} h", count(len(focus_iv), "start-to-pause interval")),
                        ("On after the last activity", f"{fn(tail_h, 1)} h" if cov_runs else "—", f"in {count(n_cov, 'interval')} with recorded activity" if cov_runs else E(pause_reason)),
                        (("Usual automatic pause" if auto_suspend else "Usual pause") if susp_times else "Usual pause", f"{int(suspend_hour_med):02d}:{int((suspend_hour_med % 1) * 60):02d} UTC" if susp_times else "—",
                         f"last pause on {moment(susp_times[-1])}" if susp_times else "No pauses in the period"),
                        ("Who switches it on", str(len(callers_resume)) if callers_resume else "—", starters or "No starts in the period")]))
        hatch = "repeating-linear-gradient(135deg,var(--on2) 0 2px,var(--accent-soft) 2px 5px)"
        on_days = {k for k in all_days if on_day.get(k, 0) > 0}
        legend = [(color, label) for color, label, shown in (("var(--on)", "On", on_days & complete_dates), ("#e6b65c", "On after the last activity", tails), ("var(--accent2)", "Operations per hour", act_hour),
                                                             ("#7b55a3", "Spark", livy_focus), (hatch, "On, without activity data", on_days - complete_dates)) if shown]
        if hours_known:
            usage.append(card("Hour by hour", chart_hours() + keys(legend), "One row per day, in UTC. It compares the hours on with the operations and Spark sessions that were recorded."
                              + (f" The activity of the last {SETTLE_DAYS} days can still arrive, so the chart does not say how long the capacity stayed on after it." if on_days & set(all_days[len(settled_days):]) else "")
                              + (f" {count(unread, 'day has', 'days have')} no activity data: that does not mean that nobody worked." if missing_dates else ""), cls=" keep"))
            usage.append(card("What if the capacity were paused earlier?", table([("Pause at", "x"), ("Hours avoided", "r"), ("In the settled days", "r"), ("Per month", "r"), ("Days", "r"), ("Effect on work", "w")], wrows, sortable=False) if wrows else
                              f'<p class="tx">{"An earlier pause between 17:00 and 23:00 UTC would not have avoided any hours in these intervals." if whatif else "It cannot be estimated. " + pause_reason}</p>',
                              f"Based on {pause_basis}. These options replace each other: never add them up. No conflict in this data does not rule out one on other days.{blind_note}" if whatif else "", cls=" mt keep"))
        if cost_ok:
            drows = []
            for x in daily:
                day_cell = (f'<span class="rn nw">{dlabel(x["date"])}</span>' + ("" if x["date"] in complete_dates else '<span class="sm">no activity data</span>'), x["date"])
                on_cell = num(x["on_h"], f"{fn(x['on_h'], 1)} h") if hours_known else "—"
                if x["date"] not in day_cu:
                    drows.append((day_cell, on_cell, "—", "—", "—", ("no billing records" if x["settled"] else "not published yet", -1), "—"))
                    continue
                drows.append((day_cell, on_cell, num(x["billed"]), num(x["consumed"]), num(x["util"] or 0, pc(x["util"], 0) if x["util"] is not None else "—"),
                              num(x["cost"], (money(x["cost"]) if not x["lag"] else "pending") + ("" if x["settled"] else '<span class="sm">can still change</span>')), num(x["ratio"] or 0, fn(x["ratio"], 2) if x["ratio"] is not None else "—")))
            usage.append(card("Cost and hours on by day", table([("Day", "t"), ("Hours on", "n"), ("CU-hours billed", "n"), ("CU-hours used", "n"), ("Used", "n"), ("Cost", "n"), ("Ratio", "n")], drows, page=14, cls=" dense"),
                              "Ratio: billed CU-hours divided by the hours on × the size of the capacity that day. A value of 1.00 means that the bill matches the hours on.", cls=" mt"))
        else:
            usage.append(note(f"<b>The CU-hours by day need the billed cost.</b> {E(cost_why)}", True))
        body.append(section("usage", "Hours on and hours used", "When the capacity was on, when people and jobs used it, and what an earlier pause would change.", "".join(usage)))

        # ---------------------------------------------------------------- who uses it
        def topcat(p):
            c = [k for k, _ in p["cats"].most_common(3) if k in CATS]
            return "".join(f'<span class="ty">{cat_sw(k)}<span>{E(CATS[k][0].split(" ·")[0].split(" (")[0])}</span></span>' for k in c[:2]) or "—"

        def seen_at(t):
            return (tag(dmon(t, " %H:%M")), t.isoformat()) if t else ("—", "")

        def hours_cell(hours):
            return num(hours, f"{fn(hours, 1)} h") if hours is not None else ("—", -1)

        prow = [(name_cell(plabel(p["k"]), "" if p["kind"] == "user" else "App or service principal"), num(p["work"]) if use_read else "—", num(len(p["days"])) if use_read else "—", topcat(p),
                 "<br>".join(E(ws_label(w)) for w, _ in p["ws"].most_common(2)) or "—", hours_cell(spark_hours(p.get("spark_h", 0))), seen_at(p["last"])) for p in humans[:25]]
        irows = [(name_cell(r["it"], E(item_kind(r["itt"]))), E(ws_label(r["ws"])), num(r["n"]), num(len(r["users"])), topcat(r), seen_at(r["last"])) for r in top_items]
        nrows = [(name_cell(plabel(p["k"])), num(p["events"]), E(", ".join(a for a, _ in p["acts"].most_common(3)))) for p in nonhuman[:8]]
        n_users = sum(1 for p in humans if p["kind"] == "user")
        if use_read or spark_read:
            who = (tiles([("Active people", str(n_users), "with recorded operations") if use_read else ("Active people", "—", "The activity was not read"),
                          ("Apps and service principals", str(len(humans) - n_users), "with recorded operations") if use_read else ("Apps and service principals", "—", "The activity was not read"),
                          ("Work operations", fn(len(work_ev)), f"of {fn(len(evs))} events") if use_read else ("Work operations", "—", "The activity was not read"),
                          ("Spark sessions", fn(len(livy)), f"{fn(livy_total_s / 3600, 1)} h running" if livy else "None recorded") if spark_read else ("Spark sessions", "—", "Not read")])
                   + card("People and apps", table([("Identity", "t"), ("Operations", "n"), ("Active days", "n"), ("Type of use", "x"), ("Workspaces", "x"), ("Spark", "n"), ("Last (UTC)", "t")], prow, empty="No operations were recorded on the days that were read.", page=12),
                                   (f"The {len(prow)} most active of {len(humans)}, " if len(humans) > len(prow) else "In ") + "order of operations plus Spark sessions.")
                   + (card("When work happens", chart_week(), "Operations by weekday and hour, in UTC. Darker means more operations.", cls=" mt keep") if work_ev else "")
                   + (card("Most used items", table([("Item", "t"), ("Workspace", "t"), ("Operations", "n"), ("Identities", "n"), ("Type of use", "x"), ("Last (UTC)", "t")], irows, page=10), cls=" mt") if irows else "")
                   + (card("System identities", table([("Identity", "t"), ("Events", "n"), ("Operations", "w")], nrows), "Fabric and Power BI processes that are not linked to a person. They are not part of the work operations.", cls=" mt") if nrows else ""))
        else:
            who = note(f"<b>The use was not read.</b> The people, apps and items that use Fabric are not known: this is not zero use. {see_fix}", True)
        body.append(section("consumers", "Who uses it", f"Operations in the Fabric activity log ({act_ok} of {days_n} days read) and Spark sessions. Administrative operations and the agent's own reads are left out. "
                            + ("People are shown because you asked for it." if show_ids else "People are masked."), who))

        # ---------------------------------------------------------------- chargeback
        cb_zero = [r["name"] for r in cb if r["total"] < 0.005 and r["pays"] in ({"bill"}, {"bill", "none"})]
        cb_free = [r["name"] for r in cb if r["pays"] == {"none"}]
        cbrows, charged = [], [r for r in cb if r["total"] >= 0.005]
        cb_shown, cb_rest = (charged, []) if len(charged) <= 120 else (charged[:100], charged[100:])
        for r in cb_shown:
            mini = "".join(f'<i style="width:{v / r["direct"] * 100:.1f}%;background:{CATS[c][1]}" title="{E(CATS[c][0])}: {money(v)}"></i>' for c, v in r["by_cat"].most_common() if r["direct"] > 0 and v > 0)
            cbrows.append(((f'<span class="rn">{E(r["name"])}</span><span class="sm">{E(" ".join(x for x in (r["cap"], r["sku"]) if x))} · {count(r["items"], "item")}</span>' + (f'<span class="mini">{mini}</span>' if mini else ""), r["name"]),
                           num(r["events"]) if use_read else "—", num(r["ai"]) if use_read else "—", hours_cell(spark_hours(r["spark_h"], r["id"] in allowed)), num(r["direct"], money(r["direct_c"])), num(r["idle"], money(r["idle_c"])), num(r["total"], f"<b>{money(r['total_c'])}</b>"),
                           num(r["total"] / total_cost if total_cost else 0, pc(r["total"] / total_cost if total_cost else 0))))
        nbrows = [(name_cell(n["item"], E(ws_label(n["ws"]))), num(n["sessions"]), num(n["sched"]), num(n["failed"], pill("warn", str(n["failed"])) if n["failed"] else "0"), num(n["run"], f"{fn(n['run'] / 3600, 1)} h"),
                   num(n["share"], pc(n["share"], 0)), num(amount(n["cost"]), cash(n["cost"])), seen_at(n["last"])) for n in nb_list[:15]]
        if cost_ok and not total_c:
            cb_block = note(f"<b>The cost of the period is {money(0)}, so there is nothing to allocate.</b>")
        elif cost_ok and not direct_total:
            why_not = ("The chargeback shares each meter by its recorded use, and the use was not read." if not (use_read and spark_read) else "No use was recorded on the days that were read." if not (work_ev or livy) else
                       "No recorded use matches the meters of this bill." if any(x["pay"] == "bill" for x in work_ev + livy) else "None of the recorded use ran on a capacity of this bill.")
            cb_block = note(f"<b>No cost could be allocated to a workspace.</b> {why_not} The whole cost of the period, {money(total_c)}, stays as not allocated." + (f" {E(no_part)}" if no_part else "") + ("" if use_read and spark_read else f" {see_fix}"), True)
        elif cost_ok:
            foot = [((f"{len(cb_rest)} more workspaces: the CSV file has all of them", fn(sum(r["events"] for r in cb_rest)) if use_read else "—", "", "", money(sum(r["direct_c"] for r in cb_rest)), money(sum(r["idle_c"] for r in cb_rest)),
                      money(sum(r["total_c"] for r in cb_rest)), pc(sum(r["total"] for r in cb_rest) / total_cost if total_cost else 0)), False)] if cb_rest else []
            foot += [((E(n), "", "", "", "", "", money(v), pc(exact_v / total_cost if total_cost else 0)), False) for n, exact_v, v in extra_rows] + [(("Total", "", "", "", "", "", money(total_c), "100%"), True)]
            several = "" if sum(cost > 0.005 and rid not in gone_rids for rid, cost in cap_cost.items()) < 2 else "The bill of each capacity is shared only among the work that ran on it."
            rules = '<ul class="plain how">' + "".join(f"<li>{cat_sw(c)}<b>{E(CATS[c][0])}</b> ({money(cat_cost[c])}): {'by ' + d if drv_top.get(c) else 'not shared, ' + no_signal(c)}.</li>" for c, d in DRIVER.items() if cat_cost.get(c, 0) > 0.005)
            rules += (f"<li>{cat_sw('idle')}<b>{E(CATS['idle'][0])}</b> ({money(idle_cost)}): in proportion to the direct cost of each workspace.</li>"
                      f"<li>{cat_sw('storage')}<b>Storage, OneLake transactions and other meters</b>: shared platform cost. There is not enough evidence to link them to one workspace.</li></ul>")
            recon = tiles([("Workspaces", money(cb_sum_c), "allocated by the model"), ("Not allocated", money(round(total_c - cb_sum_c, 2)), "shared or without a workspace"), ("Total cost", money(total_c), f"billed in the period, without {E(cost_without)}" if cost_without else "billed in the period")], " auto one")
            cb_block = ((note(f"<b>{E(no_cost_there)}</b> The work done there takes no part of the cost below.", True) if unread_caps else "")
                        + (note(f"<b>Part of the activity is not known.</b> {split_days}", True) if split_days else "")
                        + (note(f"<b>Part of Spark is not known.</b> {spark_bias} Give the agent identity the Viewer role on every workspace of the capacity.", True) if spark_bias else "")
                        + f'<div class="g2">{card("How each cost is allocated", rules, several)}{card("Reconciliation", recon + "<p class=tx>The model does not measure the exact CU of each person or workspace. To check individual use, open the Capacity Metrics app.</p>")}</div>'
                        + card("Chargeback", table([("Workspace", "t"), ("Operations", "n"), ("AI requests", "n"), ("Spark", "n"), ("Direct cost", "n"), ("Unused share", "n"), ("Total", "n"), ("Share", "n")], cbrows, foot, "No cost could be allocated to a workspace.", page=25),
                               "Direct cost is the cost of the work done in the workspace. Unused share is its part of the capacity that was on without use. The small bar shows the types of use."
                               + (" The capacity under each name is the one of today: work that ran on another one before takes its part of that other bill." if any(r["total"] >= 0.005 and pays_of[ws_cap.get(r["id"])][0] != "bill" for r in cb) else ""),
                               '<button class="btn" type="button" data-csv="csv-chargeback" data-name="fabric-chargeback-by-workspace.csv">Download chargeback CSV</button>', " mt"))
            for listed_, text_ in ((cb_zero, "without allocated cost in the period"), (cb_free, NOT_PAID)):
                if listed_:
                    cb_block += f'<p class="sm" style="margin:12px 4px 0"><b>{count(len(listed_), "workspace")} {text_}:</b> {E(", ".join(sorted(listed_, key=str.lower)[:40]))}{f" and {len(listed_) - 40} more" if len(listed_) > 40 else ""}.</p>'
            if no_part:
                cb_block += f'<p class="sm" style="margin:12px 4px 0">{E(no_part)}</p>'
        else:
            cb_block = note(f"<b>The cost is not known, so there is nothing to allocate.</b> {E(cost_why)}" + (" “Who uses it” shows the activity that was read." if use_read else ""), True)
        body.append(section("chargeback", "Chargeback by workspace", "A model, not an invoice. Each meter is allocated with the best usage signal available, and the workspaces plus the part that is not allocated add up to the cost of the period.",
                            cb_block + ("" if not spark_read else card("Spark notebooks and jobs", table([("Notebook or job", "t"), ("Sessions", "n"), ("Scheduled", "n"), ("Failed", "n"), ("Running time", "n"), ("% of Spark", "n"), ("Cost", "n"), ("Last (UTC)", "t")], nbrows,
                                                                              empty="No sessions were recorded in the workspaces that were read."),
                                            f"The Spark cost ({money(spark_cost)}) is split by the seconds that each session ran." if cost_ok and nbrows else "Spark is read only in the workspaces that the agent identity can open.", cls=" mt"))))

        # ---------------------------------------------------------------- access and groups
        acc_ok = (sources.get("access_workspaces") or {}).get("status") in ("ok", "partial")

        def resources(top, numbers=False):
            return "<br>".join(f'{E(rk[1])} <span class="muted">· {E(ws_label(rk[0]))}' + (f" · {count(o, 'operation')}" + (f" · {cash(c)}" if cost_ok else "") if numbers else "") + "</span>" for rk, o, c in top) or "—"

        if acc_ok:
            gmax, grows, gdet = 40, [], []
            for g in grp_list[:gmax]:
                scope = [f"{E(ws_label(w))} · {E(role)}" for w, role in g["ws"].items()] + [f"{E(ws_label(k[0]))} · {E(v[0])} · {E(v[2])}" for k, v in g["items"].items()]
                known = g["n_members"] is not None
                grows.append((name_cell(g["name"]), first(scope, 8),
                              ((f'{g["active"]} of {g["n_members"]}' + (f'<span class="sm">{count(g["new"], "new account")}</span>' if g["new"] else "")) if known else "—", g["active"] if known else -1),
                              (fn(g["member_ops"] if known else g["item_ops"]) + f'<span class="sm">{"by its members" if known else "on what it can open"}</span>', g["member_ops"] if known else g["item_ops"]),
                              num(amount(g["member_cost"]) or 0, cash(g["member_cost"]) + (f'<span class="sm">without Spark in {count(g["blind"], "workspace")}</span>' if g["blind"] else "")), num(amount(g["exposure"]), cash(g["exposure"]))))
                if g.get("res") is None:
                    continue
                head = f'<summary><b>{E(g["name"])}</b> · {g["active"]} of {count(g["n_members"], "member")} with recorded activity' + (f' · {"cost not known" if g["member_cost"] is None else cash(g["member_cost"])}' if cost_ok else "") + "</summary>"
                if g["res"]:
                    inner = ("<h3>Resources its members used</h3>" + table([("Item", "t"), ("Workspace", "t"), ("Operations", "n"), ("Cost", "n")],
                                                                          [(name_cell(rk[1]), E(ws_label(rk[0])), num(o), num(amount(c), cash(c))) for rk, o, c in g["res"][:12]])
                             + '<h3 class="gap">Use by member</h3>' + table([("Person", "t"), ("Operations", "n"), ("Cost", "n"), ("Resources used", "w")],
                                                                             [(name_cell(plabel(m["k"])), num(m["ops"]), num(amount(m["cost"]), cash(m["cost"])), resources(m["top"], True)) for m in g["mdetail"][:25]])
                             + (f'<p class="sm">The 25 members with the highest use, of {len(g["mdetail"])}.</p>' if len(g["mdetail"]) > 25 else ""))
                else:
                    inner = '<p class="muted">No recorded activity of its members on these resources. Check the coverage.</p>'
                gdet.append(f"<details>{head}<div>{inner}</div></details>")
            pmax, arows = 40, []
            for r in people_list[:pmax]:
                state = pill("ok", "Active") if r["ops"] else pill("warn", "No recorded activity") if absence_ok and not r["blind"] else pill("neutral", "Not known")
                arows.append((name_cell(plabel(r["k"])), first([tag("Direct" if v == "direct" else v) for v in r["via"]], 5),
                              num(r["n_ws"] + r["n_items"], "<br>".join(x for x in (count(r["n_ws"], "workspace") if r["n_ws"] else "", count(r["n_items"], "shared item") if r["n_items"] else "") if x)), num(r["ops"]),
                              num(amount(r["cost"]), cash(r["cost"])), resources(r["top"]), seen_at(r["last"]), state + (" " + pill("info", "New") if r["new"] else "")))
            if "group_members" in left_out_sources:
                members_note = note("<b>Who belongs to each group is not read.</b> " + ("It is turned off in the configuration of the tool." if gm_src.get("status") == "disabled" else
                                    "It is optional: it needs two read permissions in Microsoft Graph (step 2b of the guide). Without them, the use of each group is not known."))
            elif gm_src.get("status") != "ok":
                members_note = note(f"<b>Group members were not read completely.</b> {E(sentence(gm_src.get('note') or 'Not read'))} Unknown does not mean that nobody used it.", True)
            else:
                members_note = ""
            technical = (f'<p class="sm" style="margin:12px 0 0">{E(", ".join(g["name"] for g in grp_tech))} is left out: it is the technical group that gives the agent its read access '
                         f'({count(len(grp_tech[0]["ws"]), "workspace")} and {count(len(grp_tech[0]["items"]), "item")}).</p>') if grp_tech else ""
            acc_block = (tiles([("Groups with access", str(len(grp_list)), "to workspaces or items"), ("People identified", str(len(people_list)), "with direct or group access" if members_known else "with direct access only"),
                                ("Without recorded activity", str(len(no_activity)) if absence_ok else "—", f"in the {days_read}" + (f". Not known for {not_known} more" if not_known else "") if absence_ok else f"Needs Spark and {MIN_ABSENCE_DAYS} days of activity data ({act_ok} read)"),
                                ("New accounts", str(len(new_people)) if members_known else "—", "created in the period" if members_known else "Needs the members of the groups")])
                         + members_note + card("Use by group", table([("Group", "t"), ("Scope and role", "w"), ("Active members", "n"), ("Operations", "n"), ("Cost of its use", "n"), ("Cost of what it can open", "n")], grows,
                                                                     empty="No groups were found in the workspaces that were read.", cls=" fit") + technical,
                                               "Costs include the share of unused capacity. A person can belong to several groups, so never add these columns up. “Cost of what it can open” is not use: it is the cost of all the resources of the group." + (f" {E(no_cost_there)}" if unread_caps else "")
                                               + (f" The first {gmax} of {len(grp_list)} groups: the JSON file has all of them." if len(grp_list) > gmax else ""))
                         + (card("Detail by group", "".join(gdet), "Open a group to see the resources that its members used and the use of each member.", cls=" mt") if gdet else "")
                         + card("People with access", table([("Person", "t"), ("Access through", "x"), ("Scope", "n"), ("Operations", "n"), ("Cost of their use", "n"), ("Resources", "w"), ("Last (UTC)", "t"), ("Status", "x")], arows,
                                                            empty="No people were found in the workspaces that were read.", page=12, cls=" slim fit"),
                                "No recorded activity does not prove that an access is not needed." + (f" {E(no_cost_there)}" if unread_caps else "") + (f" The first {pmax} of {len(people_list)}." if len(people_list) > pmax else ""), cls=" mt"))
        else:
            acc_block = note(f"<b>The access was not read.</b> The groups and people with access are not known: this does not mean that nobody has access. {see_fix}", True)
        items_note = (sources.get("access_items") or {}).get("note") if acc_ok else ""
        body.append(section("access", "Access and use by group", ("Roles and permissions in the active workspaces" if discovering else "Roles and permissions in the workspaces of the configuration") + (f" ({E(items_note)})" if items_note else "") + (". " if show_ids else ". People are masked. ") +
                            "“New” means that the account was created in the period, not that the person joined the group.", acc_block))

        # ---------------------------------------------------------------- reservation and size
        same_res = bool(annual_res.get(1) and annual_res.get(3) and abs(annual_res[3] - annual_res[1]) / annual_res[1] < 0.01)
        compare = [("Pay-as-you-go at this rate", annual_payg_cu, "var(--main)")] if annual_payg_cu else []
        compare += [(f"1-year or 3-year reservation ({focus_sku}), same price per year", annual_res[1], "#a9bccb")] if same_res else [(f"{y}-year reservation ({focus_sku})", annual_res[y], "#a9bccb") for y in (1, 3) if annual_res.get(y)]
        compare += [(f"Pay-as-you-go, always on ({focus_sku})", hourly * 8760, "#dd9f2f")] if hourly else []
        top_cost = max((v for _, v, _ in compare), default=1)
        if not annual_res:
            be_note = "A reservation cannot be evaluated: there are no valid reservation prices for this capacity, region and currency."
        elif reserved:
            be_note = "The bill suggests that a reservation already covers this capacity, so another one is not evaluated."
        elif not breakeven:
            be_note = "A reservation cannot be evaluated: a valid price or the hours on are missing."
        elif settled_uptime > min(breakeven.values()):
            be_note = "The time on is above at least one break-even point. Check that the demand will continue before you buy."
        else:
            be_note = "The time on is below every break-even point: with this pattern, pay-as-you-go is cheaper."
        be_tiles = [("Time on", pc(settled_uptime, 0) if hours_known else "—", f"{fn(settled_on, 0)} h of {fn(24 * len(settled_days))} h, in {len(settled_days)} settled days" if hours_known else "Not read completely")]
        be_tiles += [(f"{y}-year reservation", pc(b), "minimum time on") for y, b in sorted(breakeven.items())]
        gauge = ""
        if breakeven:
            points = "; ".join(f"{y}-year reservation: {pc(b)}" for y, b in sorted(breakeven.items()))
            gauge = (f'<div class="gauge" role="img" aria-label="Time on: {pc(settled_uptime)}. Break-even points: {points}."><i style="width:{min(settled_uptime, 1) * 100:.1f}%"></i>'
                     + "".join(f'<u style="left:{b * 100:.1f}%"></u>' for b in breakeven.values() if b <= 1) + '</div><div class="gx" aria-hidden="true"><span>Never on</span><span>Always on</span></div>'
                     + keys([("var(--main)", "Time on"), ("#0f1f2e", "Break-even points")]))
        if cost_ok and hours_known and hourly and peak_day:
            srows = [(f'<span class="rn">{E(focus_sku)} (current)</span>', str(focus_cu), pc(avg_cu_on / focus_cu, 0), pc(peak_day_avg / focus_cu, 0), "—", pill("neutral", "Current"))]
            srows += [(f'<span class="rn">{s_["sku"]}</span>', str(s_["cu"]), pc(s_["avg_load"], 0), pc(s_["peak_load"], 0), money(s_["save_month"], 0),
                       pill("ok", "Fits on average") if s_["peak_load"] < 0.6 else pill("warn", "Tight") if s_["peak_load"] < 0.9 else pill("neutral", "Too small")) for s_ in sizes]
            size_html = card("Size scenarios", table([("Size", "x"), ("CU", "r"), ("Average load", "r"), ("Busiest day", "r"), ("Saving per month", "r"), ("Assessment", "x")], srows, sortable=False),
                             f"Load is the CU that work used per hour on, divided by the CU of the size. The busiest day was {dlabel(peak_day['date'])}. Averages hide short peaks: check them in the Capacity Metrics app before you change the size.", cls=" mt keep")
        else:
            size_html = note("<b>The size cannot be evaluated.</b> It needs a valid price, the hours on and the billed CU-hours of the period.", True)
        yearly = bars([(E(n), money(v, 0), v / top_cost, color, "") for n, v, color in compare]) if compare else '<p class="tx">There are no valid prices for this capacity, region and currency.</p>'
        price_text = f"Pay-as-you-go price: {fn(price_cu, 4)} {E(CUR)} per CU-hour. {E(price_src)}." if price_cu else f"{E(price_src)}."
        yearly += f'<p class="sm">{price_text}</p>' if compare else ""
        body.append(section("commitments", "Reservation and size", f"Reference prices for {E(focus.get('location') or 'the region')} and the hours on of the settled days. A reservation is paid 24 hours a day, so compare it with the time the capacity is on.",
                            f'<div class="g2">{card("Cost per year", yearly)}'
                            f'{card("Break-even point", tiles(be_tiles, " auto") + gauge + f"<p class=tx>{be_note}</p>")}</div><div class="mt"></div>{size_html}'))

        # ---------------------------------------------------------------- governance
        state_word = {"suspended": "Paused", "paused": "Paused", "active": "Active"}
        crows = [(name_cell(c["name"], E(" · ".join(x for x in (c["region"], c["rg"]) if x))), E(c["sku"]), E(state_word.get(c["state"].lower(), c["state"])), fn(c["ws"]) if c["ws"] is not None else "—", fn(c["items"]) if c["items"] is not None else "—",
                  money(c["cost"]) if cost_ok and (c["arm"] or c["cost"]) else "—", E(c["tags"]), pill(c["lvl"], c["finding"])) for c in caps_tbl]
        kind_word = {"dataset": "Semantic model", "dataflow": "Dataflow"}
        rrows = [(name_cell(r["name"], E(r["ws"])), E(kind_word.get(r["kind"].lower(), r["kind"])), (tag(dmon(r["last"], " %Y")), r["last"].isoformat()) if r["last"] else "—", num(r["age"] or 0, fn(r["age"]) if r["age"] is not None else "—"),
                  (pill("warn", f"No refresh in {fn(r['age'])} days") + f'<span class="sm">Last result: {E(r["status"].lower())}</span>') if r["level"] == "warn" else pill(r["level"], r["status"]) + (f'<span class="sm">{E(r["err"])}</span>' if r["err"] else ""),
                  "Yes" if r["sched"] else "No") for r in refs[:20]]
        trows = [(name_cell(r["title"], E(r["why"])), pill("info" if r["enabled"] else "neutral", "On" if r["enabled"] else "Off"), E(r["scope"])) for r in ts_rows]
        gib = 1024 ** 3
        ol_value = (f"{fn(ol_bytes / gib)} GiB" if ol_bytes >= 100 * gib else f"{fn(ol_bytes / gib, 2)} GiB" if ol_bytes >= gib else f"{fn(ol_bytes)} bytes") if ol_ok else "—"
        orows = [(name_cell(o["item"], E(item_kind(o["type"]))), E(ws_label(o["ws"])), num(o["bytes"], f"{fn(o['bytes'] / gib, 1)} GiB" if o["bytes"] >= gib else f"{fn(o['bytes'])} bytes"), num(o["files"])) for o in sorted(ol_ok, key=lambda o: -(o["bytes"] or 0))]
        gov_unread = [label for key, label in (("capacities", "the capacities in Fabric"), ("workspaces", "the workspaces"), ("items", "the items"), ("refreshables", "the refreshes"), ("tenant_settings", "the tenant settings")) if not was_read(key)]
        gov = tiles([("Capacities", str(len(caps_tbl)) if caps_tbl or was_read("capacities") else "—", f"{sum(c['state'].lower() == 'active' for c in caps_tbl)} active" + (", read from Azure" if caps_from_azure else "") if caps_tbl or was_read("capacities") else "Not read"),
                     ("Workspaces", fn(len(workspaces)), f"{sum((w.get('capacity_id') or '').lower() in paid_caps for w in workspaces)} on paid capacity") if was_read("workspaces") else ("Workspaces", "—", "Not read"),
                     ("Items", fn(len(items)), f"{fn(len(stale_items))} unchanged in 90 days") if was_read("items") else ("Items", "—", "Not read"),
                     ("OneLake size", ol_value, E(ol_summary.split(": ")[-1][:1].upper() + ol_summary.split(": ")[-1][1:]))])
        gov += note(f"<b>Not read:</b> {and_list(gov_unread)}. {see_fix}", True) if gov_unread else ""
        gov += card("Capacities", table([("Capacity", "x"), ("SKU", "x"), ("State", "x"), ("Workspaces", "r"), ("Items", "r"), ("Cost", "r"), ("Tags", "x"), ("Finding", "w")], crows, sortable=False),
                    "Read from the Azure subscriptions. The workspaces and items of each capacity are not known." if caps_from_azure else "") if crows else ""
        gov += card("Items by type", tiles([(E(item_kind(t)), fn(n), "") for t, n in item_types.most_common(12)], " six"), cls=" mt keep") if item_types else ""
        gov += card("OneLake size by item", table([("Item", "t"), ("Workspace", "t"), ("Size", "n"), ("Files", "n")], orows, page=10), "Names and sizes only: the content of the files is never read. This is not the size of the whole tenant.", cls=" mt") if orows else ""
        gov += "" if not was_read("refreshables") else card("Refreshes", table([("Item", "t"), ("Type", "t"), ("Last refresh", "t"), ("Age (days)", "n"), ("Status", "x"), ("Scheduled", "x")], rrows, page=12, empty="No refreshes were recorded in the period."),
                    "Refreshes of the period, and models without a refresh in more than 60 days.", cls=" mt")
        gov += "" if not was_read("tenant_settings") else card("Tenant settings that affect the cost", table([("Setting", "x"), ("Status", "x"), ("Applies to", "x")], trows, empty="None of the settings that affect the cost was returned.", sortable=False), cls=" mt")
        body.append(section("governance", "Inventory and governance", "Capacities, items, refreshes and settings found in the sources that could be read.", gov))

        # ---------------------------------------------------------------- questions
        QS = [("Cost", [f"How much did Fabric cost in the last {days_n} closed days, and which meters explain it?", "Which days cost the most, and was the capacity used on those days?",
                        "How much of the cost is capacity that was on without use?", "Why did the cost change against the weeks before?", "Who started or resized the capacity outside the usual routine?"]),
              ("Savings", ["At what time could the capacity be paused without affecting recorded activity?", "Does a one-year reservation pay off with the current hours on?",
                           "Could we move to a smaller size? Give me the average load and the busiest day.", "Which capacities are paused or empty, and what would they cost if they were on?"]),
              ("Who uses it", ["Show the chargeback by workspace and explain the method.", "What part of the cost cannot be allocated, and why?", "Which Spark notebooks cost the most, and which ones fail?",
                               "How much does AI cost, and which workspaces use it?"]),
              ("Governance", ["Which refreshes failed, and since when?", "Which paid workspaces have no recorded activity, and how many days were read?", "Which tenant settings affect the cost?",
                              "Which sources could not be read, and what does that change?"])]
        qhtml = "".join(f'<div class="card"><h3>{g}</h3><ul>' + "".join(f'<li><span>{q}</span><button type="button" class="btn" data-copy="{E(q)}" aria-label="Copy: {E(q)}">Copy</button></li>' for q in qs) + "</ul></div>" for g, qs in QS)
        pick = "choose <b class=nw>/agent</b> and <b class=nw>fabric-chargeback-live</b>"
        body.append(section("questions", "Questions for the agent", f"Open a new chat, {pick}, and paste one. In a demo, add “use only the simulated data”." if simulated else
                            f"Paste one in the chat of this report: for one hour, the agent answers with the same data. In a new chat, {pick} first, and it reads the sources again.",
                            f'<div class="qs">{qhtml}</div>'))

        # ---------------------------------------------------------------- coverage
        SRC_LBL = {"subscriptions": ("Subscriptions", "Azure Resource Manager"), "cost": ("Cost by day and meter", "Azure Cost Management"), "cost_monthly": ("Cost by month", "Azure Cost Management"), "sub_costs": ("Cost by service", "Azure Cost Management"),
                   "arm": ("Capacities in the subscriptions", "Azure Resource Manager"), "activity_log": ("Starts, pauses and changes", "Azure Activity Log"), "prices": ("Public prices", "Azure Retail Prices API"),
                   "workspace_discovery": ("Workspaces that the identity can open", "Fabric API"), "capacities": ("Fabric capacities", "Fabric admin API"), "workspaces": ("Workspaces", "Fabric admin API"),
                   "items": ("Items", "Fabric admin API"), "activity": ("Activity log", "Power BI admin API"), "refreshables": ("Refreshes", "Power BI admin API"),
                   "tenant_settings": ("Tenant settings", "Fabric admin API"), "spark": ("Spark sessions", "Fabric API"), "access_workspaces": ("Workspace access", "Power BI admin API"),
                   "access_items": ("Item access", "Metadata scanner API"), "onelake": ("OneLake sizes", "OneLake API"), "group_members": ("Group members", "Microsoft Graph"),
                   "cross_tenant_auth": ("Credential of the other tenant", "Microsoft Entra ID"), "budget": ("Reading time", "Limit of this tool")}
        # The reads run in parallel: a fixed order keeps the table and the gaps the same in every run.
        rank = {key: n for n, key in enumerate(SRC_LBL)}
        sources = dict(sorted(sources.items(), key=lambda kv: (rank.get(kv[0], -1), kv[0])))
        STATUS = {"ok": ("neutral", "Simulated") if simulated else ("ok", "Read"), "partial": ("warn", "Partial"), "error": ("crit", "Not read"), "paused": ("neutral", "Capacity paused"), "pending": ("warn", "Permission pending"),
                  "disabled": ("neutral", "Turned off"), "optional": ("neutral", "Optional, not granted"), "denied": ("crit", "Denied"), "not_applicable": ("neutral", "Nothing to read")}

        def source_name(key):
            if key.startswith("token_"):
                service = {"fab": "Fabric", "pbi": "Power BI", "arm": "Azure", "sto": "OneLake", "gr": "Microsoft Graph"}.get(key[6:], key[6:])
                return f"Read credential for {service}", "Microsoft Entra ID"
            return SRC_LBL.get(key, (key, ""))

        srcrows = []
        for k, v in sources.items():
            (label, where), (level, word) = source_name(k), STATUS.get(v.get("status"), ("neutral", v.get("status") or "—"))
            has_count = v.get("count") or v.get("status") == "ok" and v.get("count") is not None
            srcrows.append((name_cell(label, E(where)), pill(level, word), str(v.get("http") or "—"), fn(v["count"]) if has_count else "—", f"{fn(v.get('seconds') or 0, 1)} s", E(sentence(v["note"])) if v.get("note") else ""))
        srcrows.append((name_cell("Capacity Metrics app", "Power BI"), pill("info", "Found, not read") if cm_installed else pill("neutral", "Not found"), "—", "—", "—",
                        "This tool does not read the app. Use it to check short peaks and throttling."))
        cost_left_out = (f"The cost was not read in {count(raw['subs_without_cost'], 'subscription')} without a capacity now, so a capacity that was deleted there in the period is missing."
                         if raw.get("subs_without_cost") and cost_ok else "")
        method = [("The cost comes from fictional amounts" if simulated else "The cost is the billed cost in Cost Management (ActualCost)") + f", by day and meter, in {E(CUR)}. Days are UTC days.",
                  f"The use, the pause, the size and the reservation leave out the last {SETTLE_DAYS} days, because their cost and their activity can still change. The price per hour is the one in your bill.",
                  "The change compares the settled days with the same weekdays just before, and splits the difference in this order: hours on, size and price.",
                  "Hours on are rebuilt from the start and pause events of the capacity. A change of size is confirmed with the CU-hours of the bill.", "Activity means operations of people and apps plus Spark sessions. Administrative operations and the agent's own reads do not count.",
                  "The pause saving uses an interval, from start to pause, only when every UTC day it touches has complete activity data. The month is the saving × 30 ÷ settled days.",
                  f"“Without recorded activity” is stated only with at least {MIN_ABSENCE_DAYS} days of complete activity data and all Spark sessions read."]
        limits = [f"The activity API offers 28 UTC dates, today included. Days in the period: {days_n}; requested: {act_days}; read completely: {act_ok}.", "Cost Management can take 24 to 48 hours to settle the cost of a day.",
                  "Averages per hour do not show short peaks. Check size and throttling in the Capacity Metrics app.", "The admin APIs return metadata of the whole tenant, such as the roles in each workspace. Spark and OneLake are read only in the workspaces that the agent identity can open.",
                  "A reservation is billed apart. The report warns when the bill suggests that one covers the capacity, but it does not include its cost.",
                  "The chargeback is a model based on usage signals. Agree the rules before you charge anyone."]
        other_bill = no_azure_bill([c for c in unseen if c not in unseen_paid]) if cost_ok and azure_listed and len(unseen) > len(unseen_paid) else ""  # Premium (P) is not billed in Azure
        if other_bill:
            limits.insert(0, E(other_bill))
        if cost_left_out:
            limits.insert(0, cost_left_out + " To include it, give the identity Cost Management Reader there and list the subscription in SUBSCRIPTION_IDS.")
        learn = [("How a Fabric capacity is billed", "https://learn.microsoft.com/fabric/enterprise/azure-billing"), ("Pause and resume a capacity", "https://learn.microsoft.com/fabric/enterprise/pause-resume"),
                 ("Fabric capacity reservations", "https://learn.microsoft.com/azure/cost-management-billing/reservations/fabric-capacity"), ("Capacity Metrics app", "https://learn.microsoft.com/fabric/enterprise/metrics-app")]

        def bullets(rows):
            return '<ul class="plain">' + "".join(f"<li>{row}</li>" for row in rows) + "</ul>"

        links = bullets(f'<a href="{url}" target="_blank" rel="noopener noreferrer">{label}</a>' for label, url in learn)
        body.append(section("coverage", "Coverage, sources and method", "What was read, how completely, and how each number is calculated.",
                            card("Sources", table([("Source", "x"), ("Status", "x"), ("HTTP", "r"), ("Records", "r"), ("Time", "r"), ("Notes", "w")], srcrows, sortable=False))
                            + f'<div class="g2 mt">{card("Method", bullets(method) + "<h3 class=gap>Microsoft Learn</h3>" + links)}{card("Limits", bullets(limits))}</div>'))
        closing = ("First, the access: “What to do next” says who has to approve it, and how. Then ask for the report again." if asks else
                   f"No cost could be allocated to a workspace yet: the {money(total_c)} of the period{f', without {E(cost_without)},' if cost_without else ''} stay as not allocated." if cost_ok and not direct_total else
                   f"The model allocates {money(cb_sum_c)} to workspaces and leaves {money(round(total_c - cb_sum_c, 2))} as not allocated: together, the {money(total_c)} of the period{f', without {E(cost_without)}' if cost_without else ''}." if cost_ok else
                   "Without the billed cost, the chargeback cannot be reconciled or closed.")
        body.append(section("conclusion", "Conclusion and next step", "What this report supports, and what still needs a decision.",
                            f'<div class="card"><p class="tx" style="margin-top:0">{closing}</p>'
                            + ("" if asks else '<p class="tx">Agree the allocation rules with Finance and the workspace owners before you use them to charge. Treat every saving as a hypothesis: check peaks, coverage and business hours, then let a person apply the change.</p>') +
                            f'<p class="tx">{provenance}</p></div>'))

        # ================================================================== 8. FILES AND ANSWERS
        def dec(v, d=4):
            return f"{(v or 0):.{d}f}"

        def csv_text(header, rows):
            def safe(value):
                # A name that starts like a formula must not run when the file is opened in a spreadsheet.
                text = str(value)
                return "'" + text if text[:1] in "=+-@\t\r" and text and not re.fullmatch(r"-?\d+(\.\d+)?", text) else text

            stream = io.StringIO()
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(header)
            writer.writerows([safe(value) for value in row] for row in rows)
            return stream.getvalue()

        cats_cb = [c for c in cat_order if c in DRIVER]
        share_of = lambda v: dec(v / total_cost * 100 if total_cost else 0, 2)
        cb_csv = csv_text(["workspace", "workspace_id", "capacity", "sku", "items", "operations", "ai_requests", "spark_hours"] + [f"cost_{c}" for c in cats_cb] + ["direct_cost", "unused_capacity_share", "total", "percentage", "currency"],
                          [[r["name"], r["id"], r["cap"], r["sku"], r["items"], r["events"] if use_read else "", r["ai"] if use_read else "", "" if spark_hours(r["spark_h"], r["id"] in allowed) is None else dec(r["spark_h"], 2)] + [dec(r["by_cat"].get(c, 0)) if cost_ok and work_cost(r["total"], r["pays"]) is not None else "" for c in cats_cb] + ([dec(r["direct"]), dec(r["idle"]), dec(r["total"]), share_of(r["total"])] if cost_ok and work_cost(r["total"], r["pays"]) is not None else [""] * 4) + [CUR] for r in cb]
                          + [[n] + [""] * (7 + len(cats_cb)) + [dec(v), "", dec(v), share_of(v), CUR] for n, v, _ in extra_rows if cost_ok])
        cap_nm = {rid: (c.get("name") or rid.rsplit("/", 1)[-1]) for rid, c in cap_by_rid.items()}
        mt_csv = csv_text(["date", "capacity", "meter", "type_of_use", "quantity", "cost", "currency"],
                          [[f"{c['date'][:4]}-{c['date'][4:6]}-{c['date'][6:8]}", cap_nm.get(c["rid"], c["rid"].rsplit("/", 1)[-1]), c["meter"], CATS[meter_cat(c["meter"])][0], dec(c["qty"]), dec(c["cost"]), c.get("currency") or CUR]
                           for c in sorted(crow, key=lambda c: (c["date"], -c["cost"]))])

        def script_block(name, text):
            escaped = text.replace("</", "<\\/")
            return f'<script type="text/plain" id="{name}">{escaped}</script>'

        mode_title = "SIMULATED DATA" if simulated else "partial coverage" if partial else "live data"
        page_title = f"Microsoft Fabric FinOps · {period_label} · {mode_title}"
        footer_right = simulated_text if simulated else "Internal use"
        page_css = ('@page{size:A4;margin:11mm 10mm 14mm;@bottom-left{content:"' + page_title + (" as of " if demo else " · ") + gen.strftime("%Y-%m-%d") + '";font:8pt "Segoe UI",sans-serif;color:#4b5e71}'
                    '@bottom-right{content:counter(page) " / " counter(pages);font:8pt "Segoe UI",sans-serif;color:#4b5e71}}')
        highlights = "".join(f'<span>{E(r["name"])} <b>{money(r["total_c"])}</b></span>' for r in cb[:3] if r["total"] >= 0.005)
        alloc_strip = f'<div class="alloc"><strong>Top workspaces in the chargeback model</strong>{highlights}<a href="#chargeback">See the chargeback</a></div>' if cost_ok and highlights else ""
        links_nav = "".join(f'<a href="#{key}">{label}' + (f'<small aria-hidden="true">{n}</small>' if n else "") + "</a>" for key, label, n in nav)
        intro = "".join(f'<p class="lead">{" ".join(part)}</p>' for part in (lead, second) if part)
        brand = (f'<img class="logo" src="{E(BRAND_LOGO)}" alt="{E(BRAND_NAME)}">' if BRAND_LOGO.startswith("data:") else f'{BRAND_LOGO}<span class="vh">{E(BRAND_NAME)}</span>' if BRAND_LOGO else
                 (f"<i>{ICON_MARK}</i>" if BRAND_NAME == "Azure SRE Agent" else "") + E(BRAND_NAME))
        html_doc = "".join([
            f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="color-scheme" content="light"><meta name="referrer" content="no-referrer"><title>{E(page_title)}</title><style>{CSS}{page_css}</style></head><body><a class="skip" href="#main">Skip to content</a>'
            f'<header class="top"><div class="wrap"><span class="wm">{brand}</span><span class="tt">Microsoft Fabric FinOps and chargeback</span><div class="acts-top"><span class="chip">Read-only</span>'
            f'<button class="pbtn" type="button" data-print aria-label="Print / PDF">{ICON_PRINT}<span>Print / PDF</span></button></div></div></header>'
            f'<main id="main"><section class="hero" aria-labelledby="ttl"><div class="wrap hero-in"><div><h1 id="ttl">Microsoft Fabric FinOps: last {days_n} days</h1>{intro}<p class="prov">{provenance}</p>'
            f'<div class="meta">{"".join(meta)}</div></div><aside class="verdict v-{v_cls}" aria-label="Verdict"><div class="k">Verdict</div><span class="w">{v_word}</span><p>{v_line}</p><p>{v_more}</p></aside>{dist}</div></section>'
            f'<div class="wrap"><div class="kpis">{"".join(kpis)}</div>{alloc_strip}</div><nav class="secnav" aria-label="Sections"><div class="wrap"><div class="links">{links_nav}</div></div></nav>'
            f'<div class="wrap body">', "".join(body), f'</div></main><footer><div class="wrap"><span>Generated by Azure SRE Agent · {TOOL_NAME} {TOOL_VERSION} · read-only · {made.strftime("%Y-%m-%dT%H:%M:%SZ")}</span><span>{footer_right}</span></div></footer>',
            script_block("csv-meters", mt_csv), script_block("csv-chargeback", cb_csv), f"<script>{JS}</script></body></html>"])

        def r2(v):
            return round(float(v or 0), 2)

        def r2_or_none(v):
            return None if v is None else r2(v)

        def use_cost(value, key="cost"):
            """The cost of some use in the JSON. Instead of a number, the reason when it did not run on a paid capacity."""
            return {key: None if not cost_ok or value in (None, NOT_PAID) else r2(value), **({f"{key}_note": NOT_PAID} if cost_ok and value == NOT_PAID else {})}

        def percent(v):
            """Share of the cost, with the same decimals as the page."""
            return round(v / total_cost * 100, 1) if total_cost else None

        def iso(k):
            return f"{k[:4]}-{k[4:6]}-{k[6:]}"

        full = {
            "status": "partial" if partial else "ok", "data_mode": data_mode, "tool": TOOL_NAME, "version": TOOL_VERSION, "optional_sources_not_read": left_out_sources,
            "note": f"{simulated_text}. {DEMO_NOTE}" if demo else "Simulated data from a test replay." if simulated else "Analysis of live data. It is not an invoice.",
            "auth_mode": raw.get("auth_mode", AUTH_MODE), "generated_utc": made.strftime("%Y-%m-%dT%H:%M:%SZ"), "period": period_label,
            "window_utc": [win0.strftime("%Y-%m-%d"), win1.strftime("%Y-%m-%d")], "window_end_exclusive": True, "window_hours": win_hours, "currency": CUR, "cost_without": cost_without if cost_ok and cost_without else "other capacities: they are not known, because Fabric has not given their list" if more_caps else None, "identities": "visible" if show_ids else "masked",
            "settled_through": iso(settled_day), "cost_note": cost_note if cost_ok and crow else None, "days_to_watch": [{"date": iso(x["date"]), "share_of_expected_pct": round(x["share"] * 100), "cost": r2(x["cost"])} for x in unsettled],
            "change": None if not change else {"summary": change_text(), "days_compared": len(settled_days), "from": iso(settled_days[0]), "to": iso(settled_days[-1]), "before_from": iso(before_days[0]), "before_to": iso(before_days[-1]),
                                               "cost": r2(change["now"]["cost"]), "cost_before": r2(change["before"]["cost"]), "delta": r2(change["delta"]), "delta_pct": round(change["pct"] * 100, 1) if change["pct"] is not None else None,
                                               "on_hours": round(change["now"]["hours"], 1) if hours_known else None, "on_hours_before": round(change["before"]["hours"], 1) if hours_known else None,
                                               "reasons": [{"reason": label, "detail": detail, "effect": r2(value)} for label, detail, value in reasons]},
            "capacity_changes": None if not hours_known else [{"when_utc": m["t"].strftime("%Y-%m-%d %H:%M" if m["exact"] else "%Y-%m-%d"), "until_utc": m["until"].strftime("%Y-%m-%d %H:%M") if m.get("until") else None, "kind": m["kind"], "what": m["what"],
                                                                "who": author(m) or None, "hours_on": round(m["hours"], 1) if m["hours"] else None, "extra_cost": r2(m["cost"]) if m["cost"] else None} for m in moves[:50]],
            "activity_coverage": {"period_days": days_n, "requested_days": act_days, "complete_days": act_ok, "incomplete_dates": missing_dates},
            "cost_available": cost_ok, "cost_unavailable_reason": None if cost_ok else cost_why,
            "headline": {"total_cost": r2(total_cost) if cost_ok else None, "consumed_by_workloads": r2(consumption_cost) if cost_ok else None, "on_without_use": r2(idle_cost) if cost_ok else None,
                         "storage": r2(stor) if cost_ok else None, "on_hours": round(on_hours, 1) if hours_known else None, "uptime_pct": round(uptime * 100, 1) if hours_known else None, "utilization_pct_while_on": round(util_all * 100, 1) if cost_ok and cu_billed else None,
                         "hourly_cost_when_on": r2(hourly) if hourly else None, "on_hours_x_public_price": r2(est_on) if hourly and hours_known else None,
                         "idle_after_last_work_hours": round(tail_h, 1) if cov_runs else None, "monthly_saving_identified": r2(headline_save) if pause_evaluable else None},
            "pause_analysis": {"evaluable": pause_evaluable, "reason": None if pause_evaluable else pause_reason, "intervals_used": n_cov, "intervals_without_recorded_activity": silent_runs,
                               "intervals_on_days_without_activity_data": unread_runs, "days_with_complete_activity_data": act_ok, "days_in_period": days_n},
            "focus_capacity": {"name": focus_name, "sku": focus_sku, "region": focus_region, "state": focus.get("state"), "price_per_cu_hour": round(price_cu, 4) if price_cu else None, "price_source": price_src, "public_price_per_cu_hour": round(list_price, 4) if list_price else None, "reservation_suspected": reserved,
                               "auto_suspend_utc": hhmm(susp_times[-1]) if susp_times else None},
            "cost_by_category": {CATS[c][0]: r2(cat_cost[c]) for c in cat_order},
            "meters": [{"meter": m["name"], "category": CATS[m["cat"]][0], "quantity": round(m["qty"], 2), "unit": "GB-month" if m["cat"] == "storage" else "CU-h", "cost": r2(m["cost"]), "share_pct": percent(m["cost"]), "explanation": meter_help(m["name"])}
                       for m in sorted(meters.values(), key=lambda m: -m["cost"]) if m["cost"] >= 0.01],
            "cost_daily": [{"date": x["date"], "on_hours": round(x["on_h"], 2) if hours_known else None, "activity_complete": x["date"] in complete_dates, "cost": r2(x["cost"]) if x["date"] in day_cu else None,
                            "cu_h_billed": round(x["billed"], 1) if x["date"] in day_cu else None, "cu_h_used": round(x["consumed"], 1) if x["date"] in day_cu else None,
                            "utilization_pct": round(x["util"] * 100, 1) if x["util"] is not None else None, "cost_pending": x["lag"], "settled": x["settled"]} for x in daily],
            "low_use_days": [x["date"] for x in lowuse_days], "history_period_utc_inclusive": history_period,
            "cost_monthly": [{"month": k, "cost": r2(mon_tot[k]), "in_progress": k == cur_month, "by_capacity": {c: r2(v) for c, v in mon[k].items()}} for k in mon_keys],
            "subscription_context": {"total": r2(sub_total) if subc else None, "fabric_share_pct": round(fabric_sub / sub_total * 100, 1) if sub_total else None, "by_service": {s: r2(v) for s, v in sub_svc.most_common(10)},
                                     "fabric_named_resources": [{"resource": rshort(r["rid"])[0], "service": r["service"], "cost": r2(r["cost"])} for r in fab_adj[:10]]},
            "actions": [{"kind": kind_words[a["kind"]][0], "title": a["title"], "why": a["why"], "evidence": a["evidence"], "value": r2(a["value"]) if a["value"] else None, "unit": (CUR + a["per"]) if a["value"] else "", "basis": a["basis"], "source": a["src"],
                         "owner": a["owner"]["name"] if a["owner"] else None, "owner_source": a["owner"]["source"] if a["owner"] else "No owner in the tags" if a["owner"] is None else None} for a in actions],
            "pause_whatif": [{"pause_hour_utc": w["hour"], "hours_saved": round(w["saved_h"], 1), "saving_per_month": r2(w["save"] * per_month), "days_with_work_cut": w["conflicts"]} for w in whatif],
            "reservation": {"evaluable": bool(breakeven), "assessment": be_note, "time_on_pct_settled_days": round(settled_uptime * 100, 1) if hours_known else None, "breakeven_uptime_pct": {f"{y}y": round(b * 100, 1) for y, b in breakeven.items()}, "annual_payg_current": r2(annual_payg_cu) if annual_payg_cu is not None else None,
                            "annual_reservation": {f"{y}y": r2(v) for y, v in annual_res.items()}},
            "size_scenarios": [{"sku": s_["sku"], "avg_load_pct": round(s_["avg_load"] * 100), "peak_day_load_pct": round(s_["peak_load"] * 100), "saving_per_month": r2(s_["save_month"])} for s_ in sizes],
            "chargeback_by_workspace": [{"workspace": r["name"], "capacity": r["cap"], "operations": r["events"] if use_read else None, "ai_queries": r["ai"] if use_read else None, "spark_hours": r2_or_none(spark_hours(r["spark_h"], r["id"] in allowed)), "direct": r["direct_c"], "idle_share": r["idle_c"], "total": r["total_c"], "share_pct": percent(r["total"])} for r in cb if r["total_c"] >= 0.01] if cost_ok else None,
            "chargeback_not_assignable": {n: v for n, _, v in extra_rows} if cost_ok else None,
            "not_in_the_chargeback": None if not cost_ok else {"operations_not_on_a_paid_capacity": unpaid_ops, "spark_sessions_not_on_a_paid_capacity": unpaid_runs, "operations_on_a_capacity_that_is_not_in_the_bill": sum(x["pay"] == "other" for x in work_ev + livy), "operations_on_a_capacity_no_longer_listed": sum(x["pay"] == "gone" for x in work_ev + livy),
                                                              "workspaces_not_on_a_paid_capacity": cb_free},
            "access_by_group": None if not acc_ok else [{"group": g["name"], "workspaces": [ws_label(w) for w in g["ws"]], "roles": [{"workspace": ws_label(w), "role": role} for w, role in g["ws"].items()],
                                 "items": [{"item": v[0], "type": v[1], "workspace": ws_label(k[0]), "permission": v[2]} for k, v in g["items"].items()], "members": g["n_members"], "workspaces_without_spark_data": g["blind"], "active_members": g["active"], "new_members": g["new"],
                                 "member_operations": g["member_ops"], **use_cost(g["member_cost"], "member_cost"), "member_scope": "operations of the group members on the workspaces and items granted to the group",
                                 **use_cost(g["exposure"], "cost_of_accessible_resources"),
                                 "resources_consumed_by_members": [{"item": rk[1], "workspace": ws_label(rk[0]), "operations": o, **use_cost(c)} for rk, o, c in (g["res"] or [])[:15]],
                                 "members_consumption": [{"person": plabel(m["k"]), "operations": m["ops"], **use_cost(m["cost"]),
                                                          "top_resources": [{"item": rk[1], "workspace": ws_label(rk[0]), "operations": o, **use_cost(c)} for rk, o, c in m["top"]]} for m in (g["mdetail"] or [])[:25]]} for g in grp_list],
            "people_with_access": {"total": len(people_list) if acc_ok else None, "without_activity": len(no_activity) if absence_ok else None, "activity_not_known": not_known if absence_ok else None, "without_activity_basis": f"in the {days_read}" if absence_ok else f"not evaluated: it needs all Spark sessions and at least {MIN_ABSENCE_DAYS} days with complete activity data",
                                   "new": len(new_people) if members_known else None, "group_membership": "read" if members_known and gm_src.get("status") == "ok" else gm_src.get("status") or "not_read",
                                   "without_activity_list": [plabel(r["k"]) for r in no_activity][:25],
                                   "consumers": [{"person": plabel(r["k"]), "via": r["via"], "operations": r["ops"], **use_cost(r["cost"]),
                                                  "top_resources": [{"item": rk[1], "workspace": ws_label(rk[0]), "operations": o, **use_cost(c)} for rk, o, c in r["top"]]} for r in people_list if r["ops"]][:30]},
            "top_identities": None if not use_read and not spark_read else [{"identity": plabel(p["k"]), "kind": p["kind"], "operations": p["work"] if use_read else None, "active_days": len(p["days"]) if use_read else None, "spark_hours": r2_or_none(spark_hours(p.get("spark_h", 0))), "workspaces": [ws_label(w) for w, _ in p["ws"].most_common(3)]} for p in humans[:50]],
            "top_items": None if not use_read else [{"item": r["it"], "type": r["itt"], "workspace": ws_label(r["ws"]), "operations": r["n"], "identities": len(r["users"])} for r in top_items],
            "spark_notebooks": None if not spark_read else [{"notebook": n["item"], "workspace": ws_label(n["ws"]), "sessions": n["sessions"], "scheduled": n["sched"], "failed": n["failed"], "hours": round(n["run"] / 3600, 2), **use_cost(n["cost"])} for n in nb_list[:15]],
            "capacities": None if not caps_tbl and not was_read("capacities") else [{"name": c["name"], "sku": c["sku"], "state": c["state"], "workspaces": c["ws"], "items": c["items"], "cost": r2_or_none(c["cost"]) if cost_ok else None, "finding": c["finding"], "tags": c["tags"]} for c in caps_tbl],
            "failed_refreshes": None if not was_read("refreshables") else [{"item": r["name"], "workspace": r["ws"], "last": r["last"].strftime("%Y-%m-%d") if r["last"] else None, "error": r["err"]} for r in ref_failed],
            "stale_refreshes": None if not was_read("refreshables") else [{"item": r["name"], "workspace": r["ws"], "last": r["last"].strftime("%Y-%m-%d") if r["last"] else None, "days": r["age"]} for r in ref_stale],
            "idle_workspaces_on_paid_capacity": [r["name"] for r in idle_ws] if absence_ok else None, "items_unchanged_90_days": len(stale_items) if was_read("items") else None,
            "tenant_settings": None if not was_read("tenant_settings") else [{"setting": r["title"], "enabled": r["enabled"], "scope": r["scope"]} for r in ts_rows],
            "onelake": {"status": ol_state, "bytes": ol_bytes if ol_ok else None, "objects_complete": len(ol_ok), "objects_targeted": len(targets) if allowed and ol_state != "disabled" else None,
                        "objects": [{"workspace": ws_label(o["ws"]), "item": o["item"], "type": o["type"], "files": o["files"], "bytes": o["bytes"]} for o in ol_ok]},
            "capacity_metrics_app": "found; this tool does not read it" if cm_installed else "not found",
            "sources": {k: {"name": source_name(k)[0], "status": v.get("status"), "http": v.get("http"), "count": v.get("count"), "note": v.get("note")} for k, v in sources.items()},
            "raw_counts": {k: len(v) for k, v in raw.items() if isinstance(v, list) and v}, "analysis_seconds": round(time.monotonic() - t_an, 1),
        }

        # ---------------------------------------------------------------- what the short answers need and the rest of the JSON does not have
        def plain(text):
            return html.unescape(re.sub(r"<[^>]+>", "", text))

        together = defaultdict(list)
        for k, v in sources.items():
            if v.get("status") not in ("ok", "not_applicable") and k not in left_out_sources:
                word = STATUS.get(v.get("status"), ("", v.get("status") or "Unknown"))[1]
                together[(word, "" if v.get("status") == "denied" else cut(v.get("note"), 90))].append(source_name(k)[0])
        issues = [f"{word}: {', '.join(names)}" + (f" ({why})" if why else "") for (word, why), names in together.items()]
        coverage = {"status": "partial" if partial else "complete", "auth_mode": raw.get("auth_mode", AUTH_MODE), "activity_days_read": f"{act_ok} of {days_n}"}
        if issues:
            coverage["gaps"] = [cut(x, 240) for x in issues[:5]] + ([f"and {len(issues) - 5} more: use view=coverage"] if len(issues) > 5 else [])
        fixes = [how_to_fix] if fabric_denied or not allowed else []
        if activity_limited:
            fixes.append(fewer_days)
        if asleep:
            fixes.append("The capacity is paused now, and Fabric does not give its Spark sessions: run the report with the capacity on.")
        elif elsewhere:
            fixes.append(f"{count(elsewhere, 'workspace is', 'workspaces are')} on another capacity that is paused now: to read Spark there, run the report with that capacity on.")
        if cost_fix:
            fixes.insert(1 if need_fabric else 0, cost_fix)
        if "budget" in sources:
            fixes.append(more_time)
        if fixes:
            coverage["how_to_fix"] = " ".join(fixes)
        if cost_left_out or other_bill:
            coverage["note"] = f"{cost_left_out} {other_bill}".strip()
        if left_out_sources:
            coverage["optional_not_read"] = and_list([{"onelake": "OneLake sizes", "group_members": "group members"}[key] for key in left_out_sources])
        full["chat"] = {"settings": SETTINGS, "verdict": v_word, "summary": plain(" ".join(lead + second)), "coverage": coverage, "caution": "".join(" " + x for x in (no_cost_there, no_part, split_days, spark_bias) if x), "onelake": ol_summary,
                        "saving_basis": f"Pause one hour after the last activity. {pause_basis[:1].upper() + pause_basis[1:]}.{blind_note}" if pause_evaluable else pause_reason,
                        "pause_basis": pause_basis + "." + blind_note if pause_evaluable else pause_reason,
                        "chargeback": {"workspaces": cb_sum_c, "total": total_c, "workspaces_without_cost": len(cb_zero) if direct_total else None, "not_paid": len(cb_free)} if cost_ok else None}
        demo_note = {"note": f"SIMULATED DATA as of {dmon(gen, ' %Y')}. {DEMO_NOTE}"} if demo else {}
        if run_mode == "summary" or view_key != "overview":
            if m_tid and not simulated and not show_ids:
                try:  # The next questions of this chat use this reading. It has no names of people.
                    (cwd / READING).write_text(json.dumps(dict(full, operation=run_mode), ensure_ascii=False, default=str), encoding="utf-8")
                except OSError:
                    pass
            return question(full, **(demo_note if simulated else read_on(full, "fresh")))
        stem = f"fabric-finops-{'simulated-' if simulated else ''}{stamp}"
        base = next(name for name in (stem + (f"-{n}" if n else "") for n in range(1000)) if not (cwd / f"{name}.html").exists())
        files = {"report_url": (f"{base}.html", html_doc.encode("utf-8")), "snapshot_url": (f"{base}-snapshot.json", json.dumps(dict(full, operation=run_mode), ensure_ascii=False, indent=1, default=str).encode("utf-8")),
                 "chargeback_csv_url": (f"{base}-chargeback-by-workspace.csv", ("\ufeff" + cb_csv).encode("utf-8")), "meters_csv_url": (f"{base}-daily-cost-by-meter.csv", ("\ufeff" + mt_csv).encode("utf-8"))}
        for name, data in files.values():
            (cwd / name).write_bytes(data)
        urls = {key: file_url(name) for key, (name, _) in files.items()}
        answer = dict({"status": full["status"], "operation": run_mode, "data_mode": data_mode}, sharing_mode="native_ui" if m_tid else "local_files", **urls, **demo_note, **window(full),
                      **overview(full, max_rows), coverage=coverage, read_only=True)
        if m_tid and not show_ids:
            # The same report for the portal. It is an extra, and only without people: everybody who can open the agent can read it there.
            # The file is a path of the workspace, because SaveReport does not find an absolute one.
            try:
                (cwd / f"{base}-live.html").write_text(to_live(html_doc, (".pbtn", "[data-csv]", "[data-copy]")), encoding="utf-8")
                kind = ", simulated data" if simulated else ""
                answer["live_report"] = {"name": f"Fabric FinOps report, last {days_n} days (fabric-chargeback-live{kind})", "file": f"tmp/ThreadFiles/{m_tid.group(1)}/{base}-live.html",
                                         "description": f"Microsoft Fabric FinOps report{' with SIMULATED data' if simulated else ''}, made by {TOOL_NAME}. Each {'demo' if simulated else 'run'} updates it."}
            except (OSError, ValueError):
                pass
        # What a short answer needs least goes first. The three actions are the last thing to lose.
        for spare in (lambda: answer.pop("saving_basis"), lambda: answer["headline"].pop("time_on_pct"), lambda: answer.get("chargeback", {}).pop("top", None)):
            if answer_size(answer) > ANSWER_BYTES:
                spare()
        return bounded(answer)

    try:
        last = last_reading() if run_mode == "summary" and not simulated and not read_now else None
        return question(last, **read_on(last, "saved")) if last else build(simulate() if demo else replayed or collect())
    except ToolError as exc:
        return failure(exc.code, exc.message)
    except OSError as exc:
        return failure("files_not_written", f"The report files could not be written ({type(exc).__name__}). Nothing was changed.")
    except Exception as exc:
        # The type and the line help support. The text of the error is not returned: it could contain data.
        trace = exc.__traceback__
        while trace.tb_next:
            trace = trace.tb_next
        return failure("unexpected_error", f"Unexpected {type(exc).__name__} at line {trace.tb_lineno}. Nothing was changed. Run the report again; if it happens again, share this message.")


# ------------------------- helpers that main() uses -------------------------
import html
import re
import unicodedata

# Tags that say who answers for a capacity, best first: its owner, its team, its cost center, its department. Compared without accents, case or separators.
OWNER_WORDS = (frozenset({"owner", "owners", "propietario", "propietaria", "propietari", "responsable", "responsible"}), frozenset({"team", "equipo", "equip", "squad"}),
               frozenset({"costcenter", "costcentre", "centrocoste", "centrocostes", "centrodecoste", "centrodecostes", "centredecost", "ceco", "cc"}),
               frozenset({"department", "departamento", "departament", "dept", "businessunit", "unidaddenegocio", "bu"}))
NO_OWNER = frozenset({"", "-", ".", "n/a", "na", "no", "none", "null", "unknown", "tbd", "todo", "unassigned", "pending", "pendiente", "ninguno"})


# Words of the name of a team, in English, Spanish and Catalan and without accents. With the names of people hidden, an owner tag is shown only if all its words are here.
TEAM_WORDS = frozenset("""and of the for de del la las los el y i e admin admins administracio administracion administration ai analitica analysis analysts analytics app application applications apps architecture area
    arquitectura audit auditoria azure backend bi billing board bu business capacity ccoe cdo center central centre cfo chain cio client clientes clients cloud coe comercial commerce commercial compliance comptabilitat compras
    contabilidad control controlling core corporate cost costes costs crm cto customer customers dades data database datos delivery departament departamento department desarrollo desenvolupament design dev developers
    development devops digital direccio direccion distribution division dwh ecommerce education emea energy engineering engineers enginyeria enterprise equip equipo erp europe experience external fabric facilities finance
    finances financial finanzas finops frontend general global governance group groups growth grup grupo health hq hr human iberia infra infraestructura infrastructure ingenieria innovacio innovacion innovation insights
    insurance integration integrations intelligence internal international inventory iot it lab labs lakehouse landing latam lead leads legal logistica logistics loyalty maintenance managed management managers manufacturing
    marketing media microsoft ml mlops mobile negoci negocio network networks office oficina online operaciones operacions operations ops organization partner partners payments payroll people planning plataforma platform
    platforms pmo portfolio power pricing procurement produccio produccion product producte productes production producto productos products project projecte projectes projects proyecto proyectos purchasing qa quality region
    regional reporting reports research resources retail revenue risk rrhh sales sap science scientists secops security seguretat seguridad servei serveis service services servicio servicios shared shop sistemas sistemes
    soporte sre staging store stores strategy suport supply support system systems team teams tech technical technologies technology tecnologia tesoreria test ti transformation transport treasury unidad unit unitat vendes
    ventas warehouse web workplace""".split())


# Other usual words in the name of a tag that says who answers for something.
TAG_WORDS = frozenset().union(*OWNER_WORDS) | frozenset("""accountable alias approver by code codi codigo contact contacte contacto
    display domain domini dominio email env environment escalation first full functional id key landing level mail main manager name nom nombre number object org organisation organization party person primary resource
    second secondary short solution sponsor steward stream subscription tag tecnic tecnico tenant upn user usuari usuario value workload zone""".split())


def owner_tags(tags):
    """{place in OWNER_WORDS: (tag, value, number of words)}. Of two tags in the same place, the one with the simplest name wins: Owner before OwnerEmail."""
    best = {}
    for key, value in (tags.items() if isinstance(tags, dict) else ()):
        plain = "".join(ch for ch in unicodedata.normalize("NFKD", str(key)) if not unicodedata.combining(ch))
        words = [w for w in re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", plain).lower()) if w]
        spans = {"".join(words[i:j]) for i in range(len(words)) for j in range(i + 1, len(words) + 1)}
        rank = next((i for i, names in enumerate(OWNER_WORDS) if spans & names), None)
        value = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
        if rank is not None and value.casefold() not in NO_OWNER and (rank not in best or len(words) < best[rank][2]):
            best[rank] = (str(key)[:64], value[:80], len(words))
    return best


# @@LIVE-REPORT-BEGIN@@ The same block as shared/live-report/live_report.py: change it there and copy it here (a test compares them).
LIVE_CSP = ("default-src 'none'; script-src 'nonce-{REPORT_NONCE}'; style-src 'nonce-{REPORT_NONCE}'; img-src data:; font-src data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'")


def to_live(page, hide=()):
    """The offline HTML report as a Live Report of the Azure SRE Agent portal, with the same look.

    The portal writes a nonce where the page says {REPORT_NONCE} and its viewer refuses style attributes, so each distinct one becomes a rule.
    hide: CSS selectors of what the viewer blocks, such as the print and download buttons."""
    rules = {}

    def number(match):
        return f' data-ls="{rules.setdefault(html.unescape(match.group(1)).strip().rstrip(";"), len(rules))}"'

    def tag(match):
        return re.sub(r'\sstyle="([^"]*)"', number, match.group(0))

    parts = re.split(r"(?s)(<script\b.*?</script>|<style\b.*?</style>)", page)
    page = "".join(part if part.startswith(("<script", "<style")) else re.sub(r'<[a-zA-Z][^<>]*\sstyle="[^<>]*>', tag, part) for part in parts)
    css = "".join(f'[data-ls="{n}"]{{{";".join(x.strip() + "!important" for x in style.split(";") if x.strip())}}}' for style, n in rules.items())
    css += ",".join(hide) + "{display:none!important}" if hide else ""
    page = re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]*>', lambda _: f'<meta http-equiv="Content-Security-Policy" content="{LIVE_CSP}">', page, count=1)
    page = re.sub(r"<(style|script)>", r'<\1 nonce="{REPORT_NONCE}">', page)
    return page.replace("</head>", f'<style nonce="{{REPORT_NONCE}}">{css}</style></head>', 1)
# @@LIVE-REPORT-END@@
