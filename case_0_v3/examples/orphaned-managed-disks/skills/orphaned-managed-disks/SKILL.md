---
name: orphaned-managed-disks
description: Find managed disks not attached to any VM, with size, SKU and age, so storage waste can be reviewed and cleaned up before it keeps adding cost. Use when the user asks about orphaned managed disks (not attached to any vm), wants the report, the latest status, what changed since the last report, or to publish it.
---

# Orphaned managed disks (not attached to any VM)

**Business value:** Find managed disks not attached to any VM, with size, SKU and age, so storage waste can be reviewed and cleaned up before it keeps adding cost.
**Data sources:** disks (Azure Resource Graph) - read-only, with the agent managed identity.
**Publishing target:** none (thread only). **History / comparison:** none.

## Tool

Always use `run-orphaned-managed-disks`. Never answer from memory or invent numbers.

| Parameter | Values | Use |
|---|---|---|
| `mode` | `report` (default), `discover`, `self_test` | `report` for any status question; `discover` to troubleshoot data/columns; `self_test` only to prove the tool works without Azure access |
| `publish` | `no` (default), `yes` | `yes` only when the user asks to publish/save/share or in the scheduled run |
| `lookback_days` | integer, 0 = default 7 | when the user gives a period ("last 30 days") |

## Workflow

1. Call `run-orphaned-managed-disks` with `mode=report` (and `lookback_days` if the user gave a period).
2. Check `status`:
   - `OK` - answer with the structure below.
   - `PARTIAL` - answer with the data you have and say clearly which source failed (`sources[].status`, `sources[].error`); a failed source is **unknown, not zero**.
   - `FAILED` - do not show a report. Explain the error with the troubleshooting table and give the exact fix.
   - `SIMULATED` - only after `self_test`: say the data is synthetic.
3. If the user asks to publish, call again with `publish=yes` and give the `published[].url` links.

## Answer structure (user's language)

1. **Verdict** - one sentence: healthy / needs attention / critical, with the count of critical+high findings.
2. **Key indicators** - table of `kpis` with the change versus `previous_report_utc` from `comparison.kpis` (arrow and delta; say "first run" if there is no history).
3. **What changed** - `new_findings` and `resolved_findings` since the previous report.
4. **Top findings** - up to 10 from `top_findings`, most severe first, with the affected item.
5. **Report** - links from `files`: the HTML report first, then the PDF (same design, for e-mail and printing), then CSV/JSON; and `published` when present. Never rebuild, restyle or summarise the report into another document: deliver these files.
6. **Next step** - one concrete action for the owner of the most severe finding.

## Rules evaluated

| Rule | Severity | Title | Condition |
|---|---|---|---|
| `premium_unattached_30d` | high | Premium/Ultra disk unattached 30+ days | `IsPremium` = "yes" AND `DaysUnattached` ≥ 30 |
| `large_unattached` | medium | Large disk (>=512 GB) unattached | `SizeGB` ≥ 512 |
| `unattached_30d` | low | Disk unattached 30+ days | `DaysUnattached` ≥ 30 |
| `recently_unattached` | info | Recently unattached disk (<30 days) - verify owner | `DaysUnattached` < 30 |

## Indicators

| Indicator | Calculation | Better when |
|---|---|---|
| Orphaned disks | count | lower |
| Orphaned capacity (GB) | sum of `SizeGB` | lower |
| Premium/Ultra orphaned | count where `IsPremium` = "yes" | lower |
| Unattached 30+ days | count where `DaysUnattached` ≥ 30 | lower |

## Troubleshooting

| `sources[].status` | Meaning | Fix |
|---|---|---|
| `FORBIDDEN` / `UNAUTHORIZED` | The agent managed identity lacks the permission | Grant the permission listed in the setup guide for that source, wait 5-10 minutes, run again |
| `NOT_FOUND` | Workspace, site, folder, file or container does not exist | Check the value in CONFIG (run `mode=discover`) |
| `BAD_REQUEST` | Query or path rejected | Fix the query in CONFIG; test it in the portal first |
| `CONFIG_ERROR` | Placeholder `<...>` still in CONFIG or missing identity | Edit CONFIG in the tool code |
| `AUTH_FAILED` | No managed identity token | Check the agent identity; `identity_client_id` or `AZURE_CLIENT_ID` |
| `NETWORK_ERROR` / `HTTP_ERROR` | Transient | Run again later |

## Guardrails

- Read-only: never change Azure resources, permissions or files other than publishing this report when asked.
- Never invent values, owners or dates; unknown is not zero.
- Do not paste the full CSV in chat; give the links.
