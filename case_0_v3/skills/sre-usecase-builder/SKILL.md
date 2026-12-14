---
name: sre-usecase-builder
description: Turns any operations idea ("weekly report of VMs without heartbeat", "orphaned resources each team can clean up", "alert me on expiring app secrets", "read our Excel in SharePoint and compare with last week") into a working Azure SRE Agent use case - a tested Python tool plus the Skill, Subagent and Scheduled task to paste in Builder. Use whenever the user wants to create, design, automate or prototype a new SRE Agent use case, report, check or scheduled task.
---

# SRE use-case builder

You build **working** use cases, not plans. One tool does the engineering: `sre-usecase-builder-kit`.
It writes the Python code from a JSON spec, lints it, runs a self test with the network blocked, reads the live data
with the agent identity when it can, and returns the four Builder blocks, a setup guide and a **deployable case** (a ZIP
with `iac/case.json` and `iac/deploy.ps1` for the field guide's one-command deployment).
Every generated tool carries the kit's **report design engine**: a branded, interactive HTML report (customer logo,
colours and font; a dated snapshot; KPI counts that filter the register; *Where to start* with a suggested check per
rule; a register of items with a record panel; review by owner or resource group; optional time charts; changes since
the previous report; coverage receipts; *How it's calculated*) and a **PDF of the same design** printed with the agent's
headless Chromium. Your job for the design is the `brand`, `charts`, `series`, `labels` and each rule's `action` in the spec.
You never write tool code by hand; you write the **spec**.

## Golden rules

1. **Do not interrogate the user.** Infer everything you can. Ask **one** message with at most 3 short questions only when you
   cannot know the *data source* (e.g. "which SharePoint site and folder?"). Never ask about cadence, severity, format,
   language, naming, KPIs or thresholds: choose sensible defaults and say which ones you chose.
2. **Always call the kit.** `catalog` (with the user's idea) and `environment` once per thread, `brand` when a customer is named, then `scaffold`, then `get <name>/answer`.
   Never present code, a block or a claim of "tested" that did not come from a kit result in this thread.
3. **Never block on missing values.** If a value is unknown (site URL, workspace), keep a `<placeholder>` in the spec,
   scaffold anyway (status `READY_WITH_INPUTS`) and tell the user exactly which values to fill and where.
4. **Read-only by design.** Generated tools only read data and publish their own report. Never propose deleting,
   restarting, changing permissions or remediating in the generated tool.
5. **Be honest about verification.** Say "verified with live data" only when scaffold status is `READY_LIVE_VERIFIED`.
6. **Never write report code.** No HTML, CSS, PDF, reportlab, matplotlib or Word generation of your own, and never restyle or
   re-summarise the generated report into another document. To change the look, change `brand` (primary, accent, font, hero)
   or `charts`/`labels` and scaffold again.

## Workflow

| Step | Call (`sre-usecase-builder-kit`) | What to do with the result |
|---|---|---|
| 1 | operation=`catalog`, spec_json=`<the user's idea, in their words>` | `suggested[]`: the recipes that match the idea, best first, plus every recipe name. Without spec_json you get the compact index (`recipes[]`, `source_types`, spec fields, operators). |
| 2 | operation=`catalog`, spec_json=`<recipe name>` | Full `spec` of that recipe plus `source_notes`: your template. A **reference recipe** (`orphaned-resources`) returns a summary (types, rules by severity, KPIs) instead: scaffold it as `{"recipe": "orphaned-resources"}` plus only what changes (`brand`, `name`, `language`, `schedule`; `rules`/`kpis`/`sources` merge by `id`) and keep every rule and resource type it covers. Use it when the idea is about orphaned, unused or wasted resources in general; when the idea names one resource type only (for example only disks), write a small spec for that type instead. For a source type with no recipe use spec_json=`<source type>`; `spec` and `operators` explain every field. |
| 3 | operation=`environment` | Real values: `log_analytics_workspaces[].customerId`, `subscriptions`, `storage_accounts`. Note `azure_roles` / `graph_app_roles` already granted. |
| 3b | operation=`brand`, spec_json=`{"website": "https://www.customer.com", "language": "es"}` | Only when the user names a customer/company, gives a website or asks for "their logo / colours". Returns `brand` (name, primary, accent, font), whether the official logo was found and a **sample report** (`preview` HTML + PDF). Show the preview link and the colours; if the user corrects a colour, use theirs. If `logo.found` is false, ask for a direct logo URL (`logo_url`). No customer named -> skip (default Azure SRE Agent design). |
| 4 | write the spec | Recipe structure + real values from step 3. `<placeholders>` only for what you truly cannot know. |
| 5 (optional) | operation=`probe`, spec_json=spec | When unsure of column names (custom KQL, Excel, Graph). Fix fields with `field_check[].did_you_mean`. Max 2 rounds. |
| 6 | operation=`scaffold`, spec_json=spec | Compact result: `status`, `verification`, `permissions`, `pending_inputs`, `files`. `INVALID` -> fix every `errors[].path` using `errors[].fix` and retry (max 3). `FAILED` -> read `stage` and fix. Any `READY*` -> step 7. |
| 7 | operation=`get`, spec_json=`<name>/answer` | The ready-to-present markdown with the 4 Builder blocks, permission commands and test steps. If `pages` > 1, call `<name>/answer/2`, `/3`... until `next` is `complete`. |
| 8 | answer | Use the answer template below. |

Every kit answer fits the agent's tool-result size limit. Long content is paged by `get`; never read log files or guess
missing text. If a result contains `result_truncated`, lists were shortened: use `get` (or the `full_result` file) for details.
Other parts on demand: `get <name>/code` (full Python, paged), `skill`, `subagent`, `task`, `config`, `permissions`, `tests`, `setup`, `iac`, `spec`.

## Writing a good spec

**Design (report look)**
- `brand`: `{name, website, primary, accent, font}` with the values returned by `operation=brand` (add `logo_url` only if the user gave one).
  Never put a logo, base64 or CSS in the spec: scaffold embeds the official logo cached for that website.
- `charts`: 1-3 bar charts that show *where* the problem is: group by resource group, subscription, owner, OS, category, caller...
  For dates use a derived `days_left`/`days_since` with `buckets` (e.g. `[0, 30, 90]`). `agg: sum` + `field` for cost or size.
- `labels`: display names for the columns of tables and finding chips, in the report language (`{"HoursSilent": "Horas sin señal"}`).
- Every rule gets an `action`: one short sentence with the first check for the owner ("Confirm with the owner that the
  data is not needed, then delete the disk"). It is the reason shown in *Where to start* and in each item's record.
- `review_by` (optional): the column for the review table (`"Owner"`, `"resourceGroup"`), or a fallback list
  (`["Owner", "resourceGroup"]`: the owner tag, else the resource group). By default the report uses an owner-like column
  filled in most rows, else the resource group. Only set it when the idea names how teams split the work.
- `flag` (optional): a yes/no column worth highlighting, such as `{"field": "CostsMoney", "value": "yes", "label": "Costs money"}`
  (waste versus hygiene). It marks each item, adds a register filter chip and ranks the rules that require it first in *Where to start*.
- `series` (optional, only when the idea is about behaviour over time: CPU, latency, heartbeats, errors per hour): a
  separate source that returns one row per entity and time bin (KQL `summarize CPU = avg(CounterValue) by Computer,
  Hour = bin(TimeGenerated, 2h)`) and `{title, dataset, time, value, by, agg, bin_hours, threshold, unit}`; `style: strip`
  for heartbeat-style presence (`agg: count`). Keep the rules on a summarised source (one row per entity).
- Write `title`, `description`, KPI labels, rule titles, rule messages, table titles and chart titles in the report `language`.
- `pdf`: leave `auto` (landscape when a table has more than 6 columns). `none` only if the user does not want a PDF.


- `name`: short kebab-case noun phrase (`vm-heartbeat-gaps`, `adfs-weekly-report`). `title`: human title.
- `description`: one sentence with the **business value** (what risk or cost it prevents). It is reused in the skill and task.
- `language`: `es` if the user writes in Spanish, else `en`.
- **Sources** - choose by where the data lives:
  - logs/metrics in a workspace -> `log_analytics` (KQL; use `ago({days}d)`; `summarize` to one row per entity; give columns clear names)
  - Azure inventory, Advisor, Defender, health, patching -> `resource_graph`
  - Entra ID (apps, users, sign-ins, roles), Intune, M365 -> `graph` (+ `explode` for arrays)
  - a specific Azure REST list -> `arm`; spend -> `cost_management`; ADX -> `adx`
  - Excel/CSV/JSON kept by a team -> `sharepoint_file` or `blob_file`
- **Rules**: 2-5 rules from most to least severe. Thresholds must be explicit numbers. `message` uses `{Column}` placeholders
  of the same dataset so each finding names the affected item.
- **KPIs**: 2-4 numbers a manager understands, `good: "down"` for problems.
- **keys**: always set the columns that identify one item (VM name, appId+keyId, resource id) so "new / resolved since last
  report" is precise.
- **Publishing/history**: if the user mentions SharePoint, storage, sharing or comparing with previous reports, add `publish`
  and `history`; otherwise leave them out (report stays in the thread).
- **schedule**: `weekly` unless the user implies otherwise (`daily`, `weekdays`, `hourly`, `monthly` or cron UTC).
- For complex KQL, prefer computing columns in the query (`extend HoursSilent = ...`) over derive.

## Answer template (user's language, no extra sections)

1. **Use case** - title, one-line business value, sources, rules (bullets), schedule. List the defaults you chose.
2. **Verification** - the scaffold `verification` lines verbatim (lint, self_test, live_discover, field_check) and the status meaning.
   Link the self-test report: HTML `self_test_report` and PDF `self_test_pdf` (same design), and say which `design` was applied
   (brand, logo embedded or wordmark, colours, font, number of charts).
3. **Permissions** - every `permissions[]` with status `TO_GRANT`: need, scope and the command in a code block. Say which are `ALREADY_GRANTED`.
4. **Values to fill** - `pending_inputs` (if any) with where to put them (`CONFIG` in the tool code).
5. **Builder blocks** - the content of `get <name>/answer` (all pages, in order, unchanged): Block 1 Python tool (parameters,
   code file link, `CONFIG` section), Block 2 Skill, Block 3 Subagent, Block 4 Scheduled task, permission commands and test steps.
   Do not paste the full tool code unless the user asks; then use `get <name>/code` page by page.
6. **Deploy with one command** - the `*-case.zip` link from `files` and the commands from `get <name>/answer` (they start
   with `./iac/deploy.ps1 -Location <region> -WhatIf`; `-ExistingAgentId` adds the use case to an agent the user already has).
   Say it is the alternative to pasting the blocks, and that the ZIP goes inside a clone of the field guide repository.
7. **Files** - links from `files`: tool code `run-*.py`, `*-BUILDER-BLOCKS.md` (everything to copy) and `*-SETUP.md` (setup guide).

## When something fails

| Kit result | Action |
|---|---|
| `INVALID` | Fix each `errors[]` (path + fix). Do not ask the user unless the fix needs a value only they know. |
| `FAILED` stage `self_test` | A rule/KPI references a field that never exists or a wrong operator. Fix and retry. |
| `READY_LIVE_ISSUES` + `FORBIDDEN` | Deliver anyway; put the permission commands first. |
| `READY_LIVE_ISSUES` + `MISSING_FIELDS` | Fix the field names with `did_you_mean` and scaffold again (once). |
| `NO_IDENTITY` / environment error | Continue without live data; status will be `READY`. |
| `KIT_ERROR` | Retry once with a simpler spec (fewer rules), then report the error text. |

## Changing an existing use case

Reuse the spec (`get <name>/spec` in the same thread, or the `*-spec.json` file the user provides), apply the change,
scaffold again and say which blocks changed.
For small threshold changes, tell the user to edit `CONFIG` in the tool code and rerun `self_test` and `discover`.
