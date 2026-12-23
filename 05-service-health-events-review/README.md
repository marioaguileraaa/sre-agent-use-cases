# 05 - Read-only Service Health events review

**Implementation state: LIVE_VALIDATED in the approved lab on 2026-10-14 UTC.**
The normal default-window run and one manual execution of the monthly task
each produced four verified native downloads. The generic package and masked
lab captures are published in this **repository**. Those dated receipts
are reference evidence, not a deployment into your subscription or proof of
complete historical coverage. Follow the customer setup below in your own
approved SRE Agent.

**Report size fix, validated live on 14 December 2026.** A default run in the
lab had failed with `artifact_size_exceeded` (JSON 3,629,089 bytes, HTML
5,148,263 bytes for 23 events): the feed repeats each event's update history
for every impacted region. The JSON now writes a value repeated inside a record
once, and the HTML no longer embeds the JSON. The same default run then wrote
the report: HTML 651,203, JSON 482,539 and events CSV 476,308 bytes. The events
request now also asks the source to leave out HealthAdvisory, which cut the
native page from 11.4 MB to 3.5 MB. See
[the dated note](#14-december-2026-report-size-fix).

This case gives operators one source-qualified review of Microsoft-published
service incidents and planned maintenance for a fixed approved subscription.
It complements resource availability/alert reviews: those are different sources
from `Microsoft.ResourceHealth/events`. Consolidation can reduce repeated portal
inspection; no incident-prevention, outage, SLA, compliance or savings outcome
is claimed.

## Deploy everything with one command (IaC)

**The easiest way:** run [`./Install.ps1`](../Install.ps1) in the root of the repository. It asks a few questions and
installs this case, alone or with others, in a new agent or in the one you have ([details](../shared/iac/README.md)).
The script of this section asks no questions, for automation.

Same tenant. One PowerShell script creates the Azure SRE Agent and sets it up for this case, instead of the manual
steps below.

| What | Created by |
|---|---|
| Resource group, Log Analytics, Application Insights, the Azure SRE Agent and its user-assigned managed identity (outbound access in **Limited** mode), and SRE Agent Administrator for you | [`shared/iac/agent.bicep`](../shared/iac/agent.bicep) |
| **Reader** for the identity on the subscription it reviews | [`iac/deploy.ps1`](iac/deploy.ps1) |
| The tool `generate-service-health-report` with your subscription, tenant and the identity's client ID, the skill and the subagent `service-health-live`, and the monthly task `Monthly Service Health events review` (`0 10 1 * *` UTC) | [`iac/case.json`](iac/case.json), through the agent API |

**You need:** Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI 2.60 or later; **Owner** or **User
Access Administrator** on the subscription; and a region where Azure SRE Agent is available.

**In Cloud Shell**, the script asks you to sign in once more with a code. Some organizations block this; if yours does,
run the script from PowerShell 7 on your computer ([details](../shared/iac/README.md#azure-cloud-shell)).

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases/05-service-health-events-review
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral           # about 5 minutes
```

The tool reviews one subscription: the current `az` subscription, or the one you pass with `-SubscriptionIds`.
`-ExistingAgentId` (add the case to an agent you already have), `-SkipGrant`, `-SkipScheduledTask` and the other
parameters are described in [shared/iac](../shared/iac/README.md#parameters).

When it finishes, wait about **15 minutes** (a new agent prepares its Python environment and the permissions
propagate). Then open **New chat**, type `/agent`, pick `service-health-live` and ask *Generate the Service Health
report for the previous month and give me the four files.* It is safe to run the script again; it prints the
commands that remove everything it created.

Checked on 11 December 2026 in a lab: deployed in 5 min 13 s; the saved tool answered a coverage query with live
Service Health data in 19 seconds, and adding the case again to the same agent with `-ExistingAgentId` took
22 seconds and created no duplicates.

## Before the meeting: customer inputs and access

| Bring or confirm privately | Ready when |
|---|---|
| Access to this guide and its files | Attendees open this repository, or use an approved offline copy or a screen-shared guide. |
| Existing SRE Agent and human setup access | You can open the intended agent; the setup user has the SRE roles in step 1. No new agent, paid resource or GitHub connector is required to paste the standalone tool. |
| Approved source scope | Record the **monitored** tenant/subscription, existing SRE UAMI Client ID and separate Object/Principal ID privately. The monitored subscription is not automatically the subscription hosting the SRE Agent. |
| Source-read access and an access administrator | Existing assignments cover the two ARM reads below, or the customer's authorized administrator has approved the required scoped access. No Graph/Global Administrator step from another case applies. |
| Deployment files and editor | Download the complete standalone Python file, parameter schema, runtime `SKILL.md`, specialist instructions and monthly prompt. Use private staging outside the generic Git checkout; cloning/building is optional. |
| Branding and acceptance owner | Blank logo/`Customer` is acceptable. If desired, prepare an authorized small PNG/JPEG privately. Agree who may submit the first chat and, separately, one manual task acceptance, download the files and review blind spots. |

**Walkthrough:** [One command (IaC)](#deploy-everything-with-one-command-iac) |
[1. Permissions](#1-confirm-scope-and-separate-permissions) |
[2. Configure/create tool](#2-configure-a-private-copy-and-install-the-actual-tool) |
[3. Create skill/specialist](#3-install-and-restrict-the-runtime-specialist) |
[4. First chat](#4-generate-a-report-and-ask-grounded-questions) |
[5. Four files](#5-inspect-the-actual-files-and-native-delivery) |
[6. Monthly task](#6-configure-and-verify-the-monthly-task) |
[Troubleshooting](#troubleshooting-and-boundaries).

The setup pictures are captures of **the portal on 16 November and
9 December 2026** (the Python tool menu, the custom agent form, the scheduled
task form and the readbacks were taken again on 9 December),
taken read-only on the lab agent: the creation forms show this guide's names,
values and files typed or pasted but nothing saved, tested, sent or run, and
the readback panels show the **actual saved lab objects** under this guide's
names. They are not customer-specific values to copy. The annotated report
pictures are **SIMULATED renders of the current report design** from the
offline demo fixtures (`tests/offline_demo.py`, re-rendered on 14 December
2026); they contain no customer, tenant or lab identifiers. Earlier
portal releases called the authoring area **Builder** or **Build + setup**
(today: **Build + configure**), and **Skills** or **Skill builder**. Use the
named object/field and saved readback when a label differs; do not infer
access or successful deployment from a visible button.

![Simulated Service Health report overview rendered from the offline demo fixtures](images/report-01-overview.png)

**SIMULATED offline-demo render.** The hero names the fictitious client
`Contoso`; the tool default is `Customer`. Callout **1** keeps the dated
reference, the requested last-update window, the retained lookback and the
coverage state (here **Partial coverage**, two incomplete resource reads) in
view. Callout **2** shows the separate review counts; the temporal views overlap
and are not additive. The hero's review status, the "Review next" steps and the
type/state bar summarise the same evidence; none is a workload-health verdict.
The bar's note also says that HealthAdvisory records were excluded upstream and
are not counted.

## Source and evidence contract

```mermaid
flowchart LR
    subgraph Triggers["1. Invocation"]
        CHAT["Normal Chat<br/>(report or query)"]
        TASK["Monthly Task<br/>0 10 1 * * UTC"]
    end
    subgraph Runtime["2. Restricted SRE Specialist"]
        AGENT["Custom Agent: service-health-live<br/>Explicit tool + skill names · No shell/writes"]
        TOOL["generate-service-health-report<br/>11 typed params (limit/offset = int)<br/>ManagedIdentityCredential(client_id=...)"]
    end
    subgraph AzureARM["3. Fixed Subscription Native GETs (2025-05-01)"]
        EVENTS["GET .../providers/Microsoft.ResourceHealth/events<br/>$filter excludes HealthAdvisory · 365d queryStartTime"]
        IMPACT["GET .../events/{id}/impactedResources<br/>Per-event potential resource associations"]
    end
    subgraph Processing["4. Local Selection & 3 Overlapping Views"]
        FILTER["Keep ServiceIssue & PlannedMaintenance<br/>Count & exclude other categories without bodies"]
        LANES["1. Requested updates (lastUpdateTime)<br/>2. Active observed at collection<br/>3. Future communicated maintenance"]
    end
    subgraph Outputs["5. Native 4-File Bundle (<= 4.8 MB each)"]
        FILES["1. Self-contained HTML workpaper<br/>2. Complete source JSON<br/>3. Events CSV · 4. Impacted-resources CSV"]
    end
    CHAT --> AGENT
    TASK --> AGENT
    AGENT --> TOOL
    TOOL --> EVENTS
    EVENTS --> FILTER
    FILTER --> IMPACT
    IMPACT --> LANES
    LANES --> FILES
```

```mermaid
flowchart LR
    S1["1. Scope & 3 permission layers<br/>(Author + Standard User + UAMI Reader)"] --> S2["2. Configure 6 private constants<br/>& create Python tool (11 params)"]
    S2 --> S3["3. Create runtime skill &<br/>restricted specialist (1 tool, 1 skill)"]
    S3 --> S4["4. Validate normal chat<br/>(single report call)"]
    S4 --> S5["5. Verify 4 native downloads<br/>(HTML, JSON, 2 CSVs)"]
    S5 --> S6["6. Optional monthly task<br/>(0 10 1 * * UTC)"]
```

| Source | Read contract and scope | Time and completeness |
|---|---|---|
| Native subscription events | HTTPS GET `https://management.azure.com/subscriptions/{configured-id}/providers/Microsoft.ResourceHealth/events`, API `2025-05-01`, with the fixed `$filter=properties/eventType ne 'HealthAdvisory'` (the unfiltered feed if the source rejects it); fixed local selection of `ServiceIssue` and `PlannedMaintenance` | Explicit ISO UTC `queryStartTime` uses **lastUpdateTime**, not impact start. A retention-qualified lookback also keeps returned older Active events and future maintenance visible. |
| Per-event impacted resources | GET the same subscription/event path plus `/impactedResources`, API `2025-05-01`; event identifiers come from validated source records | Published potential association, not workload outage. Missing, denied, partial and successful-empty receipts remain distinct. |
| Complete JSON | Every accepted in-scope response field, page, record, native ID and original timestamp, plus derived views and source request/status receipts. A value repeated inside one record (the feed repeats each update history for every impacted region) is written once; later copies are `{"$same_as": "<JSON Pointer>"}` and restore exactly | No auth headers/tokens. Declared other event categories are counted and excluded without retaining advisory bodies. Unexpected sensitive/invalid/cross-subscription business records cause explicit redaction and partial coverage. |

The REST reference does not guarantee a complete monthly history. Current
[Health history documentation](https://learn.microsoft.com/azure/service-health/health-history-overview)
describes 90 days in the portal and backend storage **up to a year**. Neither
that upper bound nor HTTP 200 proves every relevant event was returned.
The report does not reconstruct historical daily status or automatically call
an announcement new/changed. `lastUpdateTime` is not a reliable publication
timestamp, and this package does not collect a previous-run baseline.

`ServiceIssue` and `PlannedMaintenance` remain distinct. Security/tenant
advisories, sensitive-event detail endpoints, emerging issues, support-case
reads/writes, Jira, alerts, workload telemetry and remediation are excluded.
An event name/Tracking ID and `externalIncidentId` are **not** Microsoft support
case references. No support integration is included.

The source leaves out HealthAdvisory before sending the feed: the request
carries `$filter=properties/eventType ne 'HealthAdvisory'`. On 14 December
2026 the lab API accepted that exact form (also on API versions `2024-02-01`
and `2026-07-01`) and rejected every other eventType form tried with
`400 InvalidODataQueryOptions`: without the `properties/` prefix, other casing,
an unquoted value, and even the documented `service eq '…'` example. Two
filtered and unfiltered reads returned the same 24 in-scope records, same IDs
in the same order and byte-identical JSON after the local selection, and the
same SecurityAdvisory record, while the page shrank from 11,388,980 to
3,522,699 bytes. HealthAdvisory records are then neither received nor counted:
the events receipt (`upstream_filter`), `coverage.upstream_excluded_event_types`
and the page say so, and that count stays unknown, not zero. If the source
rejects the filter with HTTP 400, the tool reads the unfiltered feed as before,
keeps the rejected attempt in the receipt and counts every category locally;
a 400 is a query problem, not `403` or a reason to grant broader permissions.
If the source answers 200 but still returns HealthAdvisory records, the receipt
says `not_honoured_by_source`, no upstream exclusion is claimed, and the
received ones are counted locally.
Other categories can still arrive. The ledger records received, in-scope and
excluded-category counts separately; exclusion by declared business scope is
not hidden size truncation. No sensitive-event detail endpoint is called.

REST examples show provider-scoped IDs, and the source also returns
`Microsoft.ResourceHealth/events/<name>` IDs. Both those literal forms and
fixed-subscription ARM IDs are retained unchanged. Subscription scope comes
from the validated request and receipt, not a fabricated ID prefix.

## Package

| File | Purpose |
|---|---|
| [generate-service-health-report.py](generate-service-health-report.py) | Standalone, pasteable Python tool; no runtime import of local assets |
| [engine.py](engine.py), [report_template.html](report_template.html), [build_tool.py](build_tool.py) | Maintainable source and reproducible build; no additional runtime service |
| [tool-parameters.schema.json](tool-parameters.schema.json) | Matching Azure SRE parameter schema; numeric runtime type **int**, not `integer` |
| [requirements.txt](requirements.txt) | `azure-identity` and Pillow; remaining code uses the standard library |
| [Runtime skill](skills/service-health-live/SKILL.md) | Source/time/output interpretation and strict action boundaries |
| [Subagent setup and prompts](subagent-instructions-and-prompts.md) | Only `service-health-live` with only `generate-service-health-report` |
| [Monthly task prompt](monthly-task-prompt.md) | Copy-ready monthly fields/prompt; creates no actual task |
| [Tests](tests/test_contract.py), [browser check](tests/test_report_ui.py) | Permanently SIMULATED source-shaped checks and offline UI verification |
| [Private replay helper](tests/private_replay.py) | Explicit opt-in operator-receipt replay/budget check; no source call or bundled private input |
| [Sample report](sample-run/service-health-sample.html) | Open it in a browser: the offline demo (`tests/offline_demo.py`) rendered with the current code; **SIMULATED** data, no Azure read |
| [PRODUCT.md](PRODUCT.md), [SURFACE.md](SURFACE.md), [DESIGN.md](DESIGN.md) | Case-local product, surface and built design contracts |
| [iac/deploy.ps1](iac/deploy.ps1), [iac/case.json](iac/case.json) | [One-command deployment](#deploy-everything-with-one-command-iac) with the [shared engine](../shared/iac/README.md) |

No other case, root navigation, IAM or infrastructure is changed by this
package. The authorized rollout created only this case's new tool, skill,
restricted specialist and monthly task; existing task configurations were
preserved.

## Temporal and coverage rules

The normal report requests the previous complete UTC calendar month of
**lastUpdateTime** updates. Its native feed explicitly asks from
`reference_utc - 365 days` so returned Active records are not removed merely
because their impact started before the requested month. The backend's
"up to a year" is an upper retention description, not proof of full data or
of Active events older than the retained response.

The HTML makes the three views independent:

| View | Exact meaning | Does not establish |
|---|---|---|
| Requested updates | `requested_start <= lastUpdateTime < requested_end` | Impact-start history, first publication or new/changed since last run |
| Active observed | Native current `status == Active` when the page was read | Ongoing impact interval, historical as-of state or actual workload outage |
| Future maintenance | `PlannedMaintenance`, not reported Resolved, future source impact start and no contradictory start/mitigation ordering | Guaranteed execution, first announcement or newness |

An event can occupy multiple views. The recorded published-date context keeps
Active separate from source mitigation at/before the reference, unknown/open
dates, future starts and inconsistent dates. It never silently changes Active
to Resolved or calls a source interval measured workload downtime.

One run reference, actual per-page read times, requested interval, source query
lower bound and observed last-update extent travel with the JSON. An observed
extent is not complete coverage. Native timestamps remain untouched in source
records; comparisons support source fractions up to nanoseconds. Custom
requested bounds preserve microseconds and reject nonzero finer input rather
than round silently. Invalid/missing native dates remain Unknown.

| Outcome | Interpretation |
|---|---|
| `complete` | Accepted returned records and pagination finished; not full history or health proof |
| `successful_empty` | Valid completed native list with no accepted/received records |
| `successful_empty_in_scope` | Native list completed but contained only declared excluded categories |
| `not_collected` | No receipt supplied in an explicitly marked private replay; no invented fresh read |
| `denied` | First unavailable page returned 401/403; never healthy zero |
| `unavailable` | Failed/invalid first source page with no accepted records |
| `partial` | Accepted records retained alongside unfinished paging, failure, redaction, duplication or bounds |

The top-level `complete_returned_pages` means precisely that. HTTP 200, a
first-page count, one empty impacted-resource receipt or a successful-empty
event feed cannot prove historical completeness, no impacted workloads or
resilience.

## 1. Confirm scope and separate permissions

There are **three separate permission decisions**:

| Who / layer | Required access and scope |
|---|---|
| Human creating tools, skill and specialist | **SRE Agent Author** on the **SRE Agent resource > Access control (IAM)**. Author alone cannot chat or create scheduled tasks. |
| Human running chat and managing the reporting task | **SRE Agent Standard User** on that SRE resource. For one person doing the whole walkthrough use **Author + Standard User**; **SRE Agent Administrator** is the full-management alternative, not an automatic requirement. |
| Runtime UAMI reading Azure | Approved ARM read access at the subscription scope for `Microsoft.ResourceHealth/events/read` and `Microsoft.ResourceHealth/events/impactedResources/read`. Existing subscription **Reader** (`*/read`) covers these normal reads; an organization may approve a narrower custom read role. Resource-group-only scope does not cover this subscription feed. |
| Customer access administrator | Separate authority to assign roles at the intended scope, such as an appropriately scoped **Role Based Access Control Administrator** or **User Access Administrator**, subject to organizational conditions. SRE Author/Standard User does not itself grant IAM assignment authority. |

The first two rows are SRE **data-action** roles, not source permissions.
Azure Owner/Contributor alone does not replace them. Conversely, giving a
human a SRE role does not give the configured UAMI subscription access.
See [SRE user roles](https://learn.microsoft.com/azure/sre-agent/user-roles),
[Resource Health read operations](https://learn.microsoft.com/azure/role-based-access-control/permissions/management-and-governance#microsoftresourcehealth)
and [role-assignment prerequisites](https://learn.microsoft.com/azure/role-based-access-control/role-assignments-portal).
These operation names identify the reader's needs; they are not an untested
custom-role deployment template. Sensitive/advisory fetch permissions are
separate and are not required by this case.

Collect the values without putting them in chat or generic Git:

1. Find the user-assigned managed identity attached to the agent. In the
   [Azure portal](https://portal.azure.com) it is in the agent's resource
   group, named `id-…` or after the agent (`<agent-name>-<suffix>`). Open it
   and record **Overview > Client ID** (and **Object (principal) ID** where a
   role assignment needs it). Azure CLI returns both from the agent itself:

   ```powershell
   az resource show --resource-group <AGENT_RESOURCE_GROUP> --name <AGENT_NAME> --resource-type Microsoft.App/agents --api-version 2026-07-01 --query identity.userAssignedIdentities
   ```

   Use the **Client ID** for `MANAGED_IDENTITY_CLIENT_ID` and the **Object
   (principal) ID** for the administrator's IAM checks. These two GUIDs are
   not interchangeable.
2. Confirm this is the UAMI associated with and available to the intended
   SRE runtime, not an arbitrary identity that merely exists in the directory.
   Do not substitute the agent's internal system-assigned identity. If the
   association/runtime availability is missing, stop for the customer's SRE
   administrator; pasting a Client ID does not attach an identity.
3. In Azure portal **Subscriptions > the approved subscription > Overview**,
   copy its **Subscription ID**. Confirm its tenant in subscription
   **Properties** or **Microsoft Entra ID > Overview > Tenant ID**, using the
   correct directory. Do not copy the SRE agent's resource ID into either field.
4. Review the human's access at the SRE resource and the UAMI's assignments at
   the approved subscription, using IAM **Check access** / role assignments.
   If reads are missing, the customer's authorized access administrator owns
   approval and assignment outside this specialist. Do not use an auto-assign
   Administrator banner, mute a warning as a fix, or grant Owner/Contributor
   to make a read succeed.

If the SRE Agent and monitored resources are in different subscriptions,
retain the approved monitored subscription in the code and the actual SRE
resource for human role checks. Confirm compatible tenant/identity and
explicit approved cross-subscription read access; do not move/create resources
or assume the SRE subscription ID is the reporting scope.

Use the UAMI's **Client ID**, not Principal/Object ID, in the tool.
The code uses `ManagedIdentityCredential(client_id=...)` exclusively and checks
token tenant, client and ARM audience against fixed configuration. There is no
Azure CLI, human account, `DefaultAzureCredential`, secret, token-in-chat,
alternate tenant or fallback identity.

No Microsoft Graph grant, Entra Global Administrator, secret or extra connector
is needed for these subscription ARM reads. Verify the actual event and
per-event resource receipts in the authorized first report, not just inventory
visibility. A valid empty feed checks access/shape, not nonempty relationships
or resilience. Do not create events or start infrastructure for a demonstration.

### Customer-admin only: assign already-approved missing access

**Only the customer's authorized access administrator performs these portal
steps, outside the reporting specialist.** First check direct and inherited
assignments with **Check access** / **Role assignments**; do not duplicate
effective access. If **Add role assignment** is disabled, stop for the
authorized administrator rather than self-elevating.

1. Open the **approved scope > Access control (IAM) > Role assignments >
   Add > Add role assignment**. On **Role**, select the **preapproved role**,
   then **Next > Members**.
2. **For humans:** the scope is the **actual SRE Agent resource**. For the
   Author + Standard User setup, select **SRE Agent Author**, then on
   **Members** choose **User, group, or service principal > Select members**.
   Select the approved operator/group and **Select**. Complete the review in
   step 4 for each missing role; repeat the full flow separately for
   **SRE Agent Standard User** only if that access is missing.
3. **For source reads:** the scope is the **approved MONITORED subscription**,
   not automatically the SRE-host subscription or the UAMI resource. Select
   **Reader only if subscription-wide Reader was explicitly approved and is
   missing**. On **Members**, choose **Managed identity > Select members >
   User-assigned managed identity**. If a subscription filter appears, use
   the UAMI's **hosting subscription** to find it; this does not change the
   assignment's monitored scope. Select the **exact existing UAMI**, verify
   its **Object/Principal ID** against the identity details collected above
   (not its Client ID), then **Select**. Approved subscription Reader covers
   both cases05/06; do not add a redundant Backup Reader role.
4. Only the authorized customer administrator may finish **Review + assign**,
   after checking the exact **principal, role, scope, conditions and approved
   assignment type/duration**. Review the summary, then select
   **Review + assign** only when it matches the customer's approval.

For a customer-approved narrower design, use the customer's separate
custom-role approval process; this guide does not generate grants or widen
scope. Honor customer PIM and conditions: humans may need normal PIM
activation; **managed identities cannot activate eligible PIM roles**, so the
administrator must ensure the approved UAMI access is active. Do not change
PIM/Conditional Access policies, force permanent access or use auto-assign Admin.
See the [official portal and assignment-type instructions](https://learn.microsoft.com/azure/role-based-access-control/role-assignments-portal).

The customer handles propagation and any required access/session refresh under
normal policy. Confirm the saved assignments, then verify actual access through
the first authorized report's source receipts; a portal row or guessed status
does not prove the reads succeed.

**Checkpoint:** the customer has approved the exact subscription, identified
the runtime-available UAMI and recorded both ID types correctly; human SRE
access and UAMI source access have been reviewed independently.

## 2. Configure a private copy and install the actual tool

### Download and configure, without rebuilding

Open [generate-service-health-report.py](generate-service-health-report.py)
in the approved repository view and use **Download raw file**, or open **Raw**
and save the complete plain Python file into **private staging**. Do not save
the GitHub HTML page, a screenshot, a copied code viewport or a `.py.txt` file.
With an approved offline package, use the supplied complete `.py` directly.
Download the linked schema and runtime skill/instruction files as well.

You do **not** need to clone the repository, edit `engine.py`, rebuild the
template, install authoring dependencies or run local tests to deploy the
existing standalone file. Those optional maintainer steps are in step 7.
Keep the original generic download, then edit **only these six administrator
fields** in a separate private deployment copy:

```python
SUBSCRIPTION_ID = "<APPROVED_SUBSCRIPTION_ID>"
TENANT_ID = "<APPROVED_TENANT_ID>"
MANAGED_IDENTITY_CLIENT_ID = "<APPROVED_UAMI_CLIENT_ID>"
CLIENT_NAME = "Customer"
COMPANY_LOGO_DATA_URI = ""
COMPANY_LOGO_ALT_TEXT = "Customer logo"
```

| Fixed field | Value to use |
|---|---|
| `SUBSCRIPTION_ID` | Approved **monitored** subscription GUID from step 1, not its display name or automatically the SRE-host subscription |
| `TENANT_ID` | That subscription's tenant GUID |
| `MANAGED_IDENTITY_CLIENT_ID` | The existing SRE UAMI **Client ID**, not Object/Principal ID |
| `CLIENT_NAME` | `Customer` (the default) is valid; an authorized private customer label must be 1-120 plain characters |
| `COMPANY_LOGO_DATA_URI` | Leave `""` for the default Azure SRE Agent wordmark, or one authorized embedded PNG/JPEG data URI |
| `COMPANY_LOGO_ALT_TEXT` | Descriptive plain text, 1-120 characters; keep `Customer logo` when blank |

On an explicit `main()` call, placeholders fail **before authentication or
source collection**.
Never put actual identifiers, private configuration, source exports, customer
name/logo/Base64 or source URLs in the generic Git version.

The explicit configuration comment marks where the customer's logo goes.
An optional authorized embedded PNG/JPEG must decode as a real Pillow-validated
raster, matching its MIME, one frame, at most **100,000 bytes** and
**2048 x 2048 pixels**. Invalid branding fails before collection. No remote logo
fetch or SVG is accepted. Use adjacent short Base64 strings, **less than 10,000
characters per line**, for the target editor. With an empty logo the report's
top bar shows the Azure SRE Agent wordmark and the hero shows `Customer`; no
empty logo frame is drawn. A configured logo replaces the wordmark.

For an optional logo, prepare the data URI locally in approved private tooling:
`data:image/png;base64,` plus the Base64 of the **complete file bytes** (or
`data:image/jpeg;base64,` for JPEG). It is not a filename, URL, SVG or the Base64
of a PDF. Keep all preparation/output outside Git. If logo preparation is not
ready, leave the logo empty rather than blocking the source review or changing
the report design.

To generate a ready-to-paste `COMPANY_LOGO_DATA_URI = (...)` block with
88-character data chunks, roughly 94-character Python source lines (the runtime
editor requirement remains `< 10,000` characters per line), from a local PNG
file on Windows PowerShell (change `image/png` to `image/jpeg` if using a
`.jpg`/`.jpeg` file):

```powershell
python -c "import base64, sys, textwrap; from pathlib import Path; b = Path(r'C:\path\company-logo.png').read_bytes(); 0 < len(b) <= 100000 or sys.exit('Use a logo of 1 to 100000 bytes'); u = 'data:image/png;base64,' + base64.b64encode(b).decode('ascii'); print('COMPANY_LOGO_DATA_URI = (\n' + '\n'.join('    ' + repr(s) for s in textwrap.wrap(u, 88)) + '\n)')"
```

### Create the Python tool in the customer's SRE Agent

If a tool, skill or specialist with the exact case name already exists, verify
customer ownership and the complete saved contract before reusing it. Do not
overwrite an unrelated name collision or create duplicate case objects.

1. In the intended agent, open **Build + configure > Agent Canvas > Create ▾**
   (the arrow next to **Create**; the button itself opens the custom agent
   dialog) **> Tool › > Python tool**. Use the existing-code **Code** tab, not
   **Generate** or **Refine with AI**: the complete reviewed implementation already exists.

   ![Build + configure > Agent Canvas > Create ▾ > Tool > Python tool](images/newui-menu.png)

   **1** Build + configure · **2** Agent Canvas · **3** the ▾ arrow next to
   **Create** (not the button) · **4** Tool › · **5** **Python tool**.

2. Set the exact **Tool Name** (36 characters max.)
   **`generate-service-health-report`**. For its description
   use: `Read-only ServiceIssue and PlannedMaintenance review for the fixed
   approved subscription; complete HTML, JSON and two CSV files, or bounded
   source-qualified queries. No Azure writes.` Set **Timeout (seconds)** to
   `900` (default 120).
3. Paste the **entire privately configured standalone file** into the code
   editor (`Ctrl+A`, then paste), without Markdown fences. Do not paste just `main()` or import
   `engine.py`; the standalone file already embeds its HTML template.

   ![Create a Python tool, Code tab](images/newui-code.png)

   **1** *Tool Name* (the narrow field doesn't show the whole name) ·
   **2** *Timeout (seconds)* `900` · **3** *Description* · **4** the pasted
   standalone file (top shown; this read-only capture used the repository file,
   not a configured copy) · **5** *Create tool*, grey until **Test**.

4. Review the runtime settings below. There is no parameter editor and no
   *Requirements* field: the **11** inputs are read from the typed
   `def main(...)`, and must match the table below and
   [tool-parameters.schema.json](tool-parameters.schema.json). Do not let a
   generated rewrite rename or drop fields. On the **Identity** tab, leave
   **Enable Azure Identity** **Off**.
5. **Create tool** stays grey until you run **Test** on the **Test
   playground** tab (one empty box per input). That test is an additional
   customer-authorized live read, not a harmless syntax check: with approval,
   type `report` in **operation** and `previous_month` in **period**, leave the
   other boxes empty, run **Test** once, inspect the result, then select
   **Create tool** and reopen the saved tool. Do not repeatedly press **Test**
   or use tests to collect screenshots.
   The first normal-chat acceptance in step 4 is still a separate delivery gate.

   ![Test playground: operation and period typed, Test not run](images/newui-playground.png)

   ![Test playground: bottom of the 11 boxes, limit and offset take int values](images/newui-playground-b.png)

   **1** *Test playground* tab · **2** **Test** (not clicked in the capture) ·
   **3** `operation` = `report` · **4** `period` = `previous_month` · **5**
   (second image: **2**) *Create tool*, grey until **Test**. The other boxes
   stay empty so their defaults apply; `limit` and `offset` say *Enter int value*.

   ![Create a Python tool, Identity tab](images/newui-identity.png)

   **1** *Identity* tab · **2** *Enable Azure Identity*, left **Off**: the code
   acquires its own ARM token. In the portal (checked on 16 November 2026)
   turning it on inserts four
   `# Azure Identity Authentication` lines (`DefaultAzureCredential`) at the top
   of the code that stay after switching it off; delete them if that happens.

| Setting | Customer setup / accepted lab reference |
|---|---|
| Timeout (`timeoutSeconds`) | **900 seconds**, matching the saved lab setting, within the documented 5-900 second range. The code retains its own 180-second collection guard; the platform default 120 seconds is not the accepted setting. |
| Runtime packages | [requirements.txt](requirements.txt): `azure-identity>=1.19,<2` and `Pillow>=12.2,<13`. `azure-identity` supplies explicit UAMI auth; Pillow validates a nonempty logo. No extra runtime template/library is needed. |
| Dependencies/packages field, if exposed | The dialog has no *Requirements*/dependencies field (checked again on 9 December 2026). The accepted lab had `dependencies=[]`: the packages were already installed. Verify availability in the customer's runtime. Only if missing, have the runtime administrator use the supported dependency configuration and the manifest's compatible versions. Do not add `pip install` to the tool or give this specialist a shell. |
| Identity / platform authentication | Saved lab values: `authEnabled=false`, `authScopes=null`, `toolMode=Auto`: **Enable Azure Identity** is **Off**. Authentication is **disabled** at this platform layer because the code acquires its own ARM token through the fixed UAMI Client ID. Do not enable generic preset scopes or replace this flow with the product tutorial's separate Identity-tab example. |

These are saved configuration fields, **not additional `main()` parameters**.
If an advanced setting is not exposed in your portal, use the customer's
approved administrator configuration/readback route rather than inventing a
wizard field. Source code enforces enum/bound constraints; the portal only
shows the parameter names and types read from `main()`, so retain the
documented Python defaults.

This case's schema is an Azure SRE runtime schema, not standards-compliant JSON
Schema: the runtime numeric type is **`int`**, not `integer` or a quoted number.
Keep Python's typed signature and runtime rows aligned:

| Parameter | Runtime type | Default | Allowed values / constraint |
|---|---|---|---|
| `operation` | `string` | `report` | `report`, `query` |
| `period` | `string` | `auto` | `auto`, `previous_month`, `last_24h`, `last_7d`, `custom`; `auto` means previous UTC month for report, last 24 hours for query |
| `start_utc` | `string` | `""` (empty) | Only `custom`; ISO UTC `Z`/zero offset, at most 40 characters and microsecond precision |
| `end_utc` | `string` | `""` (empty) | Only `custom`; exclusive end after start, no later than the run reference; at most 40 characters |
| `view` | `string` | `summary` | `summary`, `events`, `resources`, `coverage`; query projection |
| `event_type` | `string` | `all` | `all`, `ServiceIssue`, `PlannedMaintenance` |
| `state` | `string` | `all` | `all`, `Active`, `Resolved`, `Unknown` |
| `time_scope` | `string` | `all` | `all`, `requested_updates`, `active_now`, `future_maintenance` |
| `search` | `string` | `""` (empty) | At most 160 plain characters; case-insensitive local substring, not KQL/URL |
| `limit` | `int` | `10` | 1-50; no float, boolean or numeric string |
| `offset` | `int` | `0` | 0-10,000; use returned `next_offset` for an explicitly requested query page |

Reports require the default `view`, filters, search, limit and offset.
Event filters apply only to `events`/`resources` queries, not `summary` or
`coverage`. Non-custom periods require empty start/end. Custom windows must be
ordered, past, at most 93 days and within the 365-day retained-source lookback.
Do not expose identity, branding, URL, path, subscription or token parameters.

The canonical tool is **definitions-only at load/exec time**, including when
the SRE loader sets `__name__="__main__"`. It has no CLI autorun block,
environment-guessing guard, load-time authentication, collection, printing or
artifact writes. The platform owns the single explicit `main(...)` invocation.
Running the canonical file directly does not collect a report; use the
explicitly SIMULATED offline helper below for a local demonstration. Preserve
this pure-load contract when editing or deploying the code: an autorun guard
can collect once during hydration and again during normal invocation.

**Checkpoint:** reopen the newly saved `generate-service-health-report`:
**Agent Canvas > Table view** > in the *Tools & skills* card, **Python
tools** > search for the name > click it (the pencil opens **Edit Python
tool**). Inspect **Python Code**,
**Query parameters** and runtime settings: complete source, only the six
private configuration edits, one `main`, all 11 types/defaults, timeout and
dependencies. Search for the tool itself; the specialist does not exist yet.
After step 3 you can also find it by filtering to `service-health-live`.

![Saved Python tool readback: code and parameters read from main()](images/newui-tool-readback.png)

![Saved Python tool readback: limit and offset typed int](images/newui-tool-readback-b.png)

Readback of the saved lab tool (9 December 2026, nothing edited):
**1** *Python tools* in the *Tools & skills* card · **2** search · **3** click
the name · **4** the saved **Python Code** (top of the standalone file) ·
**5** **Query parameters**, read from `main()`; the second image scrolls to the
end of that list (**1**): `limit` and `offset` are `int`. Private
configuration and logo Base64 are outside the captured code viewport and
are not included in this repository. Blank **Value** cells in this saved-detail
table are not instructions to delete defaults: use the schema/main defaults
listed above. The October readback that showed `main()` and all 11 rows is
[kept for reference](images/setup-01-saved-tool-main-parameters.png).

### Bounded native reads

- HTTPS GET only, fixed ARM origin/subscription and API `2025-05-01`.
- One native event feed with explicit ISO queryStartTime and the fixed
  HealthAdvisory exclusion filter (the unfiltered feed only if the source
  rejects it); local category selection; per-event impactedResources from
  validated source names. A continuation that omits queryStartTime or `$filter`
  gets the fixed value back, recorded in `continuation_restored_parameters`.
- No redirects, custom requests, user-supplied URL/path/token/KQL or source
  scope overrides. No tenant/sensitive detail APIs or writes.
- At most 25 pages per list, 500 accepted event records, 5,000 accepted
  impacted-resource records per list and 250 shared HTTP attempts. A
  180-second collection deadline is checked between bounded acquisition/read
  steps; it is not a claim of process preemption during a blocking I/O step.
- One bounded retry for 429/500/502/503/504; at most 20 seconds per HTTPS read;
  response body bound 20,000,000 bytes so an advisory-rich native page can be
  read and excluded honestly rather than clipped. On 14 December 2026 the lab
  feed was one page of 11,388,980 bytes for 45 records without the filter, 7.9
  MB of it HealthAdvisory bodies; with the filter it is 3,522,699 bytes for 25
  records, and the run's peak working set fell from 124 MB to 80 MB.
- Managed-identity transport uses 5-second connection / 10-second read timeouts
  and no SDK retries. Deadline expiry during token acquisition cannot start an
  ARM read. Native response streaming checks the deadline between buffered
  reads; an incomplete body never becomes a completed list.
- Loop/duplicate detection. Full accepted records in the received page remain
  in JSON when a bound or later page fails.
- Continuation origin/path/version and explicit scope cannot change. For the
  documented native continuation form omitting queryStartTime, the original
  fixed lower bound is restored and recorded; explicit changed bounds are
  rejected. Original returned nextLink and effective page request both remain.
- Ambiguous duplicate JSON keys, nonfinite values, invalid JSON and nesting
  beyond 50 levels fail explicitly rather than become plausible data.
- A shared accepted-evidence byte guard stops collection if its retained pages,
  with repeated values already written once, cannot fit the complete JSON
  limit. Unrelated excluded-category bodies do not consume that
  retained-evidence budget; no eligible fields are dropped.

No cloud infrastructure is needed by the adapter. Existing SRE/runtime/AI costs,
requests and operational review effort still exist; read-only does not mean
zero cost. No savings, cost forecast or extra-resource deployment is promised.

## 3. Install and restrict the runtime specialist

Create the **runtime skill first**, then its separate restricted specialist:

1. Open **Build + configure > Agent Canvas > Create ▾** (the arrow) **> Skill**
   (**Build + configure > Extensions > Skill builder > Create skill** opens the
   same dialog).
2. In the **SKILL.md** editor, select all (`Ctrl+A`) and paste the **entire
   case runtime file** [`skills/service-health-live/SKILL.md`](skills/service-health-live/SKILL.md)
   **first**. Its front matter fills **Name** (`service-health-live`) and
   **Description**. Do not paste this README or a knowledge document instead;
   verify the resulting name, description and instruction body.
3. **Then** select **Choose tools**, search for
   `generate-service-health-report`, expand **PythonFunctionTool (n)**, tick
   **only** that tool (never the group checkbox) and **Close panel**. Check
   the chip and the `tools:` line added to the front matter (pasting the file
   again after this step removes them), then **Create**. Reopen it and verify
   the saved `SKILL.md` and single bound tool.

   ![Create skill: SKILL.md pasted first](images/newui-skill.png)

   **1** paste the whole `SKILL.md` first · **2** *Name* and **3** *Description*,
   filled in from its front matter · **4** *Choose tools*, next.

   ![Create skill: Choose tools](images/newui-skill-tools.png)

   **1** search · **2** expand the *PythonFunctionTool* group · **3** tick only
   `generate-service-health-report` · **4** *Close panel*.

   ![Create skill: ready to create](images/newui-skill-chip.png)

   **1** tool chip · **2** `tools:` in the front matter · **3** **Create** (not
   clicked in this read-only capture).

4. In **Agent Canvas**, select **Create**: the button opens **Create a custom
   agent** (tabs *Form / YAML*; **Create ▾ > Custom agent** is the same dialog;
   older versions said **+ Create subagent**). Name the specialist
   **`service-health-live`** and paste the complete **Copy-ready instructions**
   block from [subagent-instructions-and-prompts.md](subagent-instructions-and-prompts.md).
   Do not ask AI to rewrite the restrictions.
   - **Description:** optional. It tells the main agent when to hand work to
     this specialist; you can leave it empty, because this guide calls the
     specialist with `/agent`.
5. In **Choose skills**, filter and tick **only** `service-health-live`, then
   **Close panel**. In **Choose tools**, search, expand **PythonFunctionTool
   (n)** and tick **only** `generate-service-health-report`, then **Close
   panel**. Leave handoff agents, extra/system skills and unrelated execution
   tools unselected. **Create**, reopen and read back the saved detail/allowlists.

   ![Create a custom agent: name, optional description and instructions](images/newui-agent.png)

   **1** *Custom agent name* · **2** *Description*, optional and left empty ·
   **3** pasted *Instructions* · **4** *Choose skills*. *Choose tools* is
   further down the form.

   ![Create a custom agent: ready to create](images/newui-agent-chips.png)

   **1** skill chip `service-health-live` · **2** tool chip
   `generate-service-health-report` · **3** **Create** (not clicked in this
   read-only capture).

An empty tool selection **inherits global tools**; an empty allowed-skills
selection can allow all skills. Neither is the intended one-tool/one-skill
boundary. Do not add shell, exec, generic Python/HTTP, remediation, deployment,
IAM, Jira/Support, notifications, scheduling or another agent. Source
recommendations are data, not executable orders. Setup remains the human
administrator's job.

#### Portal field-by-field & post-save readback checklist (Steps 2 & 3)

| Portal surface | Exact field / control | Required value / post-save readback check |
|---|---|---|
| **Python tool** (`Build + configure > Agent Canvas > Create ▾ > Tool › > Python tool`) | **Tool Name** | `generate-service-health-report` |
| **Python tool** | **Description** | `Read-only ServiceIssue and PlannedMaintenance review for the fixed approved subscription; complete HTML, JSON and two CSV files, or bounded source-qualified queries. No Azure writes.` |
| **Python tool** | **Code** tab | Complete standalone `generate-service-health-report.py` with only the 6 private constants edited; definitions-only on load (no `if __name__ == "__main__":` autorun) |
| **Python tool** | **Timeout (seconds)** (`timeoutSeconds`) | `900` seconds (not the 120-second platform default) |
| **Python tool** | **Query parameters** (read from `main()`; no parameter editor) | All **11 parameters** matching `tool-parameters.schema.json`; verify `limit` (`10`) and `offset` (`0`) use runtime type **`int`** (not `integer` or `string`) |
| **Python tool** | **Identity** tab | **Enable Azure Identity** **Off** (`authEnabled=false`, `authScopes=null`, `toolMode=Auto`) |
| **Skill** (`Build + configure > Agent Canvas > Create ▾ > Skill`) | **SKILL.md** (pasted first) / **Name** / **Choose tools** | Name `service-health-live` (from the front matter); complete `skills/service-health-live/SKILL.md` body; verify the exact selected tool **name** `generate-service-health-report` |
| **Custom agent** (`Agent Canvas > Create` → **Create a custom agent** > Form) | **Custom agent name** / **Description** / **Instructions** / **Choose skills** / **Choose tools** | Name `service-health-live`; Description optional (can stay empty); complete copy-ready instructions from `subagent-instructions-and-prompts.md`; verify the exact selected tool and skill **names** in the saved form and effective supported policy (`tools: ["generate-service-health-report"]`, `allowedSkills: ["service-health-live"]`, `addSystemSkills=false`, `disableDocumentRetrieval=true`); never leave allowlists empty or rely on the list summary badge |

> [!NOTE]
> **Dated SRE UI badge caveat:** In the live SRE Agent UI, Agent Canvas list/card summary badges can display inherited global rollups (for example, `131 tools` / `52 skills`) even when both native APIs, selected chips and the saved form policy enforce one explicit tool and skill (`tools`, `allowedSkills`, `addSystemSkills=false`, `disableDocumentRetrieval=true`). Verify the exact selected tool and skill **names** in the saved form and effective supported policy; the list summary badge is not authoritative restriction proof, and you must not modify globals to change it.

**Checkpoint:** the saved skill contains the correct complete `SKILL.md` and
one bound tool; the saved specialist has the exact name/instructions, **one
explicit selected tool and one selected skill**, with no inherited execution
tools. The pictures below are readbacks of the saved lab objects in the
portal on 9 December 2026, not new-object forms.

![Saved runtime skill and its single reporting tool](images/newui-skill-readback.png)

Skill readback (**Agent Canvas > Table view**): **1** *Skills* in the *Tools &
skills* card · **2** search · **3** click the name · **4** its single case05
tool · **5** its `SKILL.md` file. The reusable instruction content is linked in
the package table above. The October readback is
[kept for reference](images/setup-03-saved-runtime-skill.png).

![Restricted Service Health specialist with one selected tool and matching skill](images/newui-agent-readback.png)

Specialist readback: **1** *Custom agents* in the *Agents* card · **2** search ·
**3** click the name · **4** **Tools · 1** · **5** the selected
`generate-service-health-report` · **6** the attached `service-health-live`
skill. No global execution/remediation tools were added to this specialist.
The October readback is [kept for reference](images/setup-02-restricted-agent.png).

## 4. Generate a report and ask grounded questions

After customer approval for a source read, select **New chat** in the
customer's agent. Type `/agent`, type `service-health-live` and pick the
**`service-health-live`** specialist; the chip **Agent: service-health-live**
appears next to **+** (typing `@` no longer opens a picker). Skills are listed
as slash commands too, so typing `/service-health-live` straight away offers
the skill of the same name, not the specialist: type `/agent` first. Verify the selected
responder, not just a typed name in the message. Paste this **natural-language prompt**:

```text
Use service-health-live and only generate-service-health-report. Generate one
read-only Service Health review with operation="report", period="previous_month",
and every other parameter at its default. Do not run another query or report.
Deliver the four actual files: HTML, complete JSON, events CSV and
impacted-resources CSV, using the returned native links unchanged.
State the actual UTC lastUpdateTime interval, reference, retained query start
and partial/unknown coverage. Keep observed Active and future maintenance
separate from requested-month updates. Do not change Azure or create tickets.
```

The expected **single tool call** is
`{"operation":"report","period":"previous_month"}` with the remaining defaults.
This is the call to inspect in the thread, not JSON you must run manually.
No CLI, token, subscription or credential belongs in the chat.
Reports retain all collected in-scope evidence, including records outside the
requested-update view.

![New chat: /agent and the specialist name](images/newui-chat-pick.png)

![New chat: Agent chip and the report prompt](images/newui-chat-ready.png)

Portal of 16 November 2026, nothing sent: **1** `/agent` and the specialist name ·
**2** pick `service-health-live`; then (second image) **1** chip *Agent:
service-health-live* · **2** the prompt above · **3** send.

Optional **Spanish (ES)** equivalent natural-language prompt for the same single
`previous_month` report call:

```text
Usa service-health-live y únicamente generate-service-health-report. Genera una
única revisión de solo lectura de Service Health con operation="report",
period="previous_month" y todos los demás parámetros en su valor por defecto.
No ejecutes otra consulta ni otro informe. Entrega los cuatro archivos reales:
HTML, JSON completo, CSV de eventos y CSV de recursos impactados, usando sin
cambios los enlaces nativos devueltos. Indica el intervalo UTC real de
lastUpdateTime, la referencia, el queryStartTime retenido y cualquier cobertura
parcial o desconocida. Mantén separados los eventos Active observados y el
mantenimiento futuro respecto de las actualizaciones del mes solicitado. No
modifiques Azure ni crees tickets.
```

Wait for the tool result, then use step 5 to open/download **all four files**.
Read the actual UTC interval and source ledger before counts. `partial` files
are still usable with their blind spots; a successful-empty feed is not a
healthy-workload finding. On `status="error"`, keep the sanitized error and
stop: there are no valid report links to invent. Customer counts, dates and
empty/denied outcomes need not match the lab.

**Checkpoint:** exactly one explicit report invocation, the intended fixed
scope/window, a final result and four actual downloadable files, with each
source/coverage limitation retained. A chat summary or one HTML link alone
does not complete this gate.

### Historical normal-run reference

The accepted normal run used `operation="report", period="auto"` with the
other defaults. Here `auto` resolves to the same previous UTC month as the
explicit report example above. It collected once at **22:14:58 UTC**; opening
its downloaded report later did not recollect data.

![Actual normal execution thread and its four native file links (earlier run; today's portal labels may differ)](images/setup-04-normal-files.png)

Callouts **1-3** mark the actual HTML, complete JSON and ordinary CSV delivery
in that thread. The reporting assistant correctly left HTTP verification to
the operator; the four independent HTTP 200/file-byte receipts were obtained
afterward. No live artifact URL, thread UUID or private raw export is
published here.

### Optional, explicitly requested grounded questions

For questions about the downloaded snapshot, inspect its local HTML/JSON;
the tool does not reopen a prior report by path. For a **fresh source query**,
keep the same specialist selected and use a separate explicit prompt, for
example:

```text
Using service-health-live, make one fresh generate-service-health-report call
with operation="query", period="last_24h", view="events",
time_scope="requested_updates", limit=5, and all other defaults.
Show the returned totals and source coverage. These are last-updated records,
not necessarily new incidents or measured workload outages. Do not fetch
additional pages or create another report.
```

Copy-ready maintenance and coverage questions, with exact expected calls, are
in [the specialist prompt guide](subagent-instructions-and-prompts.md#report-and-grounded-question-prompts).

Optional **Spanish (ES)** equivalent natural-language prompt for the same fresh
`last_24h` query call:

```text
Usando service-health-live, realiza una única llamada nueva a
generate-service-health-report con operation="query", period="last_24h",
view="events", time_scope="requested_updates", limit=5 y el resto de valores
por defecto. Muestra los totales devueltos y la cobertura de las fuentes. Estos
son registros actualizados recientemente, no necesariamente incidentes nuevos ni
caídas medidas de cargas de trabajo. No consultes páginas adicionales ni generes
otro informe.
```

Queries disclose total, returned count, requested limit, next offset, has_more
and transport cap. **Each invocation is a fresh collection**, not a stable
cursor or a read of the previous report. Do not secretly enumerate pages just
to learn a total already returned. A single oversized projected row returns
an explicit error directing the operator to complete report JSON.

## 5. Inspect the actual files and native delivery

In the completed customer thread, open each of the four returned native file
links/widgets and **download** it to approved private storage. Open the saved
HTML in a browser; it is self-contained and makes no Azure reads. Check its
requested UTC last-update interval, temporal lanes, event/resource detail and
source ledger. Open the JSON in a text/JSON viewer and both ordinary CSVs in a
spreadsheet or CSV viewer. Keep the files from the **same run** together;
do not mix normal and monthly snapshots.

All four artifacts use unique names in the fixed **service-health-reports**
child of the actual guarded runtime cwd:

| File | Contract |
|---|---|
| HTML | Self-contained offline report: review status and counts, prioritised review steps, filters, sortable register, filtered exports of every selected record, event/resource detail with the update history, source ledger and A4 print; no network, CDN, fonts or live polling. It names the JSON file that holds the complete evidence |
| Complete JSON | All accepted in-scope fields/records, every update text, source envelopes, original timestamps/IDs, partial pages, source status/request/attempts and uncertainty; `record_encoding` explains repeated values written once and `report_html` lists what the HTML left out |
| Events CSV | One row per accepted event observation, ordinary columns and complete `details_json` (the source record as written in the JSON) |
| Impacted-resources CSV | One row per accepted association record, ordinary columns and complete `details_json`; absent target IDs remain explicit |

JSON/HTML are UTF-8; CSV is UTF-8 with BOM and CRLF. CSV formula-leading values
receive an apostrophe safety prefix; original values remain in `details_json`
and complete JSON. Each CSV also retains subscription, API version and the
event-feed lower bound so provider-relative IDs stay source-qualified.

The native feed repeats each event's update history for every impacted region,
and its description is the latest update again. Inside each accepted record,
a string, array or object of 256 bytes or more that repeats an earlier value of
the same record is written once; each later copy is
`{"$same_as": "<RFC 6901 JSON Pointer from that record's root>"}`. Replacing
every marker with the value it names restores the native record exactly
(`restore_record` in the tool); nothing is truncated. `record_encoding` in the
JSON gives the counts and the restored and written sizes. The normalized
`events[]` no longer repeat the full description; it stays in each source record
at `properties.description`. A record that already contains a `$same_as` or
`$not_in_html` key is written unchanged and listed in its page's
`verbatim_record_indices`.

The HTML no longer embeds the complete JSON; it names that file instead. It
embeds each record once, as the exact JSON text Python wrote, so neither JS
number conversion nor reserialization can change a numeric lexeme; the JSON
display formatter changes whitespace only. Source receipts appear without
their record bodies, which the JSON holds once. Filtered JSON and CSV exports
contain every selected record exactly as embedded, not only the visible page.

The HTML carries every update text when the page fits **2,500,000 bytes**.
Otherwise it carries the latest 20, 10, 5, 3, 2 or 1 updates of each event, the
largest number that fits. Each omitted text becomes
`{"$not_in_html": "<n> characters; the complete text is in the JSON file"}` in
the embedded record. The page says how many earlier update texts of how many
events are only in the JSON, each shortened event says how many of its own,
and `report_html` in the JSON records the same counts with a JSON Pointer to
each shortened event. With lab-like communications (about 6 updates of 2.2 KB
per event over 12 regions, measured on a synthetic feed) the HTML keeps every
update text up to about 90 events, carries the latest 2 at 150 events
(2.3 MB) and the latest 1 at 200 events (2.5 MB).

The tool prepares and checks every complete artifact **before writes**:
each plain file is at most **4,800,000 bytes**; complete normal tool-result
JSON is at most **3,500 UTF-8 bytes measured with default `json.dumps`**.
With the same lab-like communications the JSON and the events CSV reach about
4.1 MB at 200 events and still fit at 230; from about 235 events the tool stops
with `artifact_size_exceeded` rather than drop evidence. No record/window
dropping, ZIP/Blob/Storage substitute or malformed response is used to fit.
Unique atomic writes, readback and cleanup errors are explicit. These are
repository/runtime compatibility guards, not published Azure API quotas.
Filesystem roots, linked/junction cwd ancestors and output escapes are rejected.

Only an actual validated cwd matching either
`/root/sreagent/terminalRoot/tmp/ThreadFiles/<UUID>` or
`/usr/terminalRoot/tmp/ThreadFiles/<UUID>` yields native aliases. The actual
UUID and generated filenames are derived, never supplied as parameters or
static configuration. Immediately render returned `report_url`,
`snapshot_url`, `events_csv_url`, `resources_csv_url` unchanged. Do not invent
a host, thread prefix or sandbox URL.

For `local_files_only`, show unchanged real paths and disclose the unsupported
native root. `artifact_status=written` is not an HTTP/download receipt;
`http_verified=false` does not suppress provided native links. A partial
collection can still have valid files, which should be delivered with its
blind spots. The customer acceptance owner must verify all four real native
downloads, not just the existence of links.

**Checkpoint:** HTML opens, complete JSON parses, both CSVs open with their
headers/complete records, and all four downloads belong to the same reference
and scope. Retain real download failures separately from source blind spots.
Zero data rows with successful source receipts is a valid empty report, not
proof of no impact; denied/partial reads cannot be signed off as healthy zeroes.

### Read the actual report without changing its evidence

The following views come from one **SIMULATED** report in the current design,
rendered on 14 December 2026 from the offline demo fixtures
(`tests/offline_demo.py`, client name set to the fictitious `Contoso`) with no
customer, tenant or lab identifiers. Your downloaded HTML has the same layout
with your own dated evidence. Filters, expanded details and viewport changes are
report interactions, not new Azure reads.

<details>
<summary>Requested updates: in-window updates, not new incidents</summary>

![Simulated requested-updates lane showing 30 last-update records in the requested window](images/report-02-requested-updates.png)

Callout **1** selects the last-update lane for the requested UTC interval.
**2** shows the 30 matching records, that filtered downloads include every
match, not only the visible rows, and the name of the complete JSON file
delivered with the page. An in-window update does not establish an in-window
impact start or first publication.

</details>

<details>
<summary>Active maintenance: retain the source state and qualify its dates</summary>

![Simulated Active maintenance communication with source dates and explicit impact uncertainty](images/report-03-active-date-context.png)

Callout **1** preserves the native **Active** state. **2** preserves the source
dates and their interpretation: this maintenance's communicated start is after
the report reference and no mitigation time is published, so the record reads
**future published start**, communicated rather than guaranteed. The source
state is not silently changed, and no workload outage is inferred.

</details>

<details>
<summary>Potential resource associations: source evidence, not outage proof</summary>

![Simulated published resource association shown as name, resource group, type and portal link](images/report-04-potential-resource.png)

Callout **1** expands a returned association: resource name, resource group,
type, an Azure portal link, the full resource ID, region, observation time and
the original record. A second record without `targetResourceId` is retained,
not dropped. **2** preserves the missing-mitigation, workload, support-case,
ownership and newness limits. The sample has three association records across
the report, not three measured workload outages.

</details>

<details>
<summary>Source ledger: received, in-scope and excluded are different counts</summary>

![Simulated source ledger with declared category exclusions, upstream filter note and per-event resource receipts](images/report-05-source-ledger.png)

Callout **1** keeps the completeness qualification visible. **2** shows the
feed receipt: **34 received, 33 in scope, 1 other-category exclusion**, and
HealthAdvisory excluded upstream, not counted; the expanded receipt names the
`$filter` and its status. The status strip counts the receipts: one denied and
one unavailable resource read stay distinct from the complete and
successful-empty reads below. Zero incomplete sources would still not be a
complete-history or healthy-workload claim.

</details>

<details>
<summary>Mobile: retain UTC context and coverage</summary>

![Simulated narrow-screen report with the fictitious Contoso client name, dated UTC context and review status](images/report-06-mobile.png)

Callouts **1-2** preserve the dated snapshot, requested window, retained
lookback, coverage and review status on a 430-pixel viewport. Selecting an
event moves focus to its detail, and the page has no horizontal overflow.

</details>

In the 2026-10-14 lab acceptance, the accepted HTML's **Full source JSON**
download matched the original native
JSON bytes exactly. Full/filtered JSON and CSV checks preserved every selected
record/field; browser CSV quoting can differ from the standalone CSV while
parsed cells remain equal. The requested-updates print check included all
four matching rows and hid interactive controls. The report made **no HTTP
requests** during these offline interactions. That HTML still embedded the
complete JSON; since 14 December 2026 it names the JSON file instead and has no
**Full source JSON** download.

Ordinary `details_json` CSV cells can exceed Python's default 131,072-byte
parser field bound. A local verifier should explicitly set
`csv.field_size_limit(4_800_000)` before reading these complete files. This is
a verifier setting, not evidence of artifact/source truncation and not a
reason to shorten or discard details.

## 6. Configure and verify the monthly task

Do this **after the normal-chat/four-download gate**, only in the customer's
approved agent. This is a reporting schedule, not an incident/alert workflow.

1. Open **Automation** and search for the exact name
   **`Monthly Service Health events review`**. Inspect any match's owner,
   responder, prompt and UTC schedule. Reuse a matching customer-owned task;
   do not duplicate it, edit an unrelated task or operate the historical lab
   task shown below. A name match alone is not ownership/configuration proof.
2. If no matching owned task exists, open **Automation > Create ▾ > Scheduled
   task** (or **Build + configure > Agent Canvas > Create ▾ > Trigger › >
   Scheduled tasks**) and set **Response subagent** to `service-health-live`;
   verify it explicitly.
3. Set **Task name** to the exact name above. Paste the **entire Task details
   prompt** from [monthly-task-prompt.md](monthly-task-prompt.md), not just its
   opening lines. It calls `operation="report", period="previous_month"`
   exactly once with every other parameter at its default.
4. Set the schedule to **day 1, 10:00 UTC**, equivalent to **`0 10 1 * *`**:
   choose **Frequency > Custom cron** (the list starts at **Daily**) and enter
   `0 10 1 * *` in **Cron expression (UTC)**. The **Monthly > Day of month >
   Time of day** picker shows the **browser's zone**: the portal (checked on
   9 December 2026) labels it
   **Time of day (GMT+1)** in a UTC+1 browser and displays the saved 10:00 UTC
   as 11:00 (the October lab picture said **Time of day (UTC)**). Do not enter
   10:00 local and assume UTC. Stored UTC is fixed; local display time can
   shift with daylight saving.
5. Set **Agent autonomy level > Autonomous** and **Message grouping for
   updates > New chat thread for each run** (the default is *Use same chat
   thread*). Choose the customer's approved
   **Start on** date and any run limit/end date; do not copy the lab's dates.
   Review the customer-approved model tier/usage policy without changing
   global defaults. The one-tool/code boundary, not the autonomy label,
   restricts actions to reads.

   ![Create scheduled task: completed form](images/newui-task.png)

   The form on 9 December 2026, filled in without selecting **Create task**: **1** *Task name* ·
   **2** *Response subagent* · **3** *Task details* (the monthly prompt) ·
   **4** *Frequency* = *Custom cron* · **5** *Cron expression (UTC)*
   `0 10 1 * *` · **6** *New chat thread for each run* · **7** **Create task**.

6. Select **Create task**, reopen it (**Automation** > search > tick only this
   task > **Edit**; **Cancel** if nothing changes) and confirm name, responder, complete
   prompt, grouping, autonomy, **On/Active** status and the next execution
   converted to UTC. For a reused matching task, inspect it without saving
   unnecessary changes.
7. Only with separate customer authorization for a manual acceptance, select
   just this task's checkbox in **Automation > Run now**
   (the task's own page, opened by clicking its name, says **Run task now**).
   Open its history **Thread name**
   link, or find the matching thread in **Chats**. Verify one exact report
   call and all four downloads as in steps 4-5. Do not run it again merely to
   obtain a history badge or screenshot.

A **Success** row can mean work was handed to a thread, not that the tool
finished or files downloaded. If the history says **No thread found**, preserve
the limitation and inspect the actual matching thread if available; do not
guess a thread ID or automatically launch another report. Follow-up questions
are separate explicit chats, not hidden queries inside the scheduled run.

**Checkpoint:** the saved customer-owned task has the correct responder,
one-call prompt and next **UTC** slot. Record a separately authorized manual
run's actual thread/result/four downloads if performed. A future timer-fired
execution needs its own later receipt; manual acceptance does not prove it.

### Historical lab schedule and manual acceptance

In the October saved UI this equivalent schedule was displayed as **Monthly**, **day 1**,
**10:00**, with the time control explicitly labeled **UTC**. It replaces the
earlier proposed 09:00 example; the actual task is Active and its recorded next
execution is **2026-11-01T10:00:00Z**.

![Saved monthly task read back in the portal on 9 December 2026: Monthly, day 1, 11:00 in a GMT+1 browser (10:00 UTC)](images/newui-task-readback.png)

**Readback in the portal on 9 December 2026** of the same saved lab task,
opened with **Edit** and closed with **Cancel** (nothing saved): **1** *Task
name* · **2** *Response subagent* · **3** the one-report task prompt ·
**4** *Frequency* **Monthly**, day **1**, *Time of day (GMT+1)* **11:00**, the
browser-zone display of the saved 10:00 UTC · **5** *New chat thread for each
run* · **6** **Autonomous** · **7** *Save* (not clicked). The October readback,
whose time control was labelled UTC, is
[kept for reference](images/setup-06-monthly-configuration.png); its callouts
were **1** the prompt, **2** the monthly day/time controls and **3** Autonomous.
It was opened only for readback and closed with **Cancel**; neither Save nor
Run was clicked during documentation capture. These are the saved lab
configuration, not a customer task-creation screenshot.

The authorized operator started **one** manual execution at
**2026-10-14T22:21:05.2073321Z**. Its actual report reference is
**2026-10-14T22:21:09Z**, distinct from the normal run's 22:14:58Z reference.
The task execution count was **1**, and all four resulting native downloads
were independently verified as HTTP 200 with exact file hashes.

![Actual monthly task history with its single manual execution (earlier run; today's portal labels may differ)](images/setup-05-monthly-history.png)

The history readback showed a Success row at 22:21. One readback temporarily
displayed **No thread found**; task success or that missing link was not used
as completion proof. The actual execution thread and its files were checked
separately.

![Actual completed monthly execution thread and four file links (earlier run; today's portal labels may differ)](images/setup-07-monthly-files.png)

Callouts **1-3** show the real monthly execution's HTML, complete JSON and
ordinary CSV delivery. The thread's initial **Active** badge and the scheduler
metadata's early `completed=false` value were not treated as report-completion
receipts. The actual final tool result, one report generation and four
verified downloads establish this manual gate; future scheduled executions
have not yet been observed.

## 7. Optional maintainer checks, private replay and release gates

**Not a prerequisite for a customer pasting the complete tool.** These commands
are for maintainers changing generic source or explicitly replaying approved
offline evidence. They do not install or validate a customer's SRE deployment.
Develop generic changes in `engine.py` / `report_template.html`, then rebuild
with `python "05-service-health-events-review/build_tool.py"`. Do not rebuild
over your private configuration.

From the repository root, check the generated file and run offline tests:

```powershell
python "05-service-health-events-review/build_tool.py" --check
python -m unittest discover -s "05-service-health-events-review/tests" -v
```

The browser test is opt-in. Windows uses installed Edge by default; elsewhere
install Playwright's local Chromium if missing. The UI run reads only local
SIMULATED HTML:

```powershell
$env:CASE05_BROWSER_TESTS = "1"
$env:CASE05_UI_ARTIFACTS = "<PRIVATE_SCRATCH_DIRECTORY>"
python -m unittest discover -s "05-service-health-events-review/tests" -v
```

An explicitly supplied complete recorded default snapshot can opt into the
private 365-day byte/export regression; it is not auto-discovered, bundled or
collected by the test:

```powershell
$env:CASE05_BROWSER_TESTS = "1"
$env:CASE05_PRIVATE_SNAPSHOT = "<PRIVATE_COMPLETE_RECORDED_SNAPSHOT_JSON>"
python -m unittest discover -s "05-service-health-events-review/tests" -v
```

Tests cover source shapes, declared category exclusions, provider-relative
IDs, pagination/scope attacks, partial pages, exact UTC boundaries, missing/
empty/denied outcomes, source-date versus Active semantics, typed schema/main
parity, complete JSON/CSV rows/fields, integer precision, byte limits, branding,
atomic writes/cleanup, native aliases, safe DOM rendering and desktop/mobile
filters/print/exports. A physical symlink-creation test can skip on Windows
without symlink privilege; mocked symlink/junction guards still run.

The recorded authoring run completed **52 tests: 51 passed, one physical Windows
symlink-creation check skipped for missing host privilege**. The current test
suite has **62 tests**; on 14 December 2026 the offline run passed 55 with 7
skipped (the 5 browser tests, the symlink check and the private replay), and
with `CASE05_BROWSER_TESTS=1` 59 passed with 3 skipped (the symlink check and
the two private opt-in replays). With `CASE05_PRIVATE_SNAPSHOT` set to the
snapshot of that day's live run, the private opt-in checks passed as well. A
size regression renders 200 synthetic events with long update histories
repeated over up to 71 regions: every artifact stays within its limit, the
HTML within 2.5 MB, and each omitted update text is counted in the page and in
the JSON. Three tests cover the upstream HealthAdvisory filter: its receipts
and disclosures when applied, the unfiltered fallback when the source rejects
it (HTTP 400) but not on denied or unavailable reads, and no upstream claim
when the source still returns HealthAdvisory records. Desktop/mobile
checks include a late-register-row selection returning focus and visible
context to its dossier. The generated standalone build and schema/signature
parity were checked. Synthetic fixture renders remain SIMULATED; the opt-in
full-model check re-renders already recorded private evidence without changing
its source model or treating it as a fresh authenticated collection. Neither
path asserts deployment or a new live source/native-download receipt.

The hydration regression executes both configured engine and canonical source
as `__main__` with credential/network/artifact operations forbidden and stdout
captured. Loading must be inert; one subsequent explicit report invocation
must collect and write exactly once. The former CLI autorun behavior was
reproduced offline with that forbidden-operation test before removal.

The full 365-day default-model render originally exceeded the plain HTML
guard while its JSON and CSVs fitted. That failure is retained in private
rollout evidence; the earlier 90-day replay was not acceptance of the default
window. The lossless reference-based renderer was then checked against the
complete recorded default model and a valid maximum-size test logo, with
unchanged JSON/CSV bytes and all selected records/receipt fields. These are
offline rendering/export checks, not a new authenticated runtime execution
or native-download receipt. On 14 December 2026 a live default run exceeded the
guard again; see [the dated note](#14-december-2026-report-size-fix).

For a meaningful manually inspectable **SIMULATED** report, use an existing
private scratch directory; the helper never invokes NativeReader:

```powershell
python "05-service-health-events-review/tests/offline_demo.py" --output "<PRIVATE_SCRATCH_DIRECTORY>"
```

Private source receipts are never bundled or auto-discovered. An authorized
operator can explicitly opt into the replay/budget helper:

```powershell
python "05-service-health-events-review/tests/private_replay.py" --input "<PRIVATE_SOURCE_RECEIPTS_JSON>" --output "<PRIVATE_SCRATCH_DIRECTORY>"
```

It asserts all in-scope raw-record/field parity, checks all plain-file budgets
including a validated 100,000-byte test-logo overhead, and marks output
**PRIVATE_REPLAY**, not fresh live validation. Only recorded per-event resource
receipts are reused; missing ones stay Not collected. It authenticates nobody
and calls no source. Keep all inputs/outputs private and outside Git.

| Gate | Evidence required |
|---|---|
| DRAFT | Unknown access/source/runtime gates disclosed; no working-live claim |
| OFFLINE_VALIDATED | Actual mocked execution, asserted artifacts, meaningful UI/byte checks |
| LIVE_VALIDATED | Fresh approved UAMI collection with disclosed retention/coverage and actual four native downloads; no invented events |
| PUBLISHED | Privacy review, authorized publication target and remote publication receipt; local commit is not publication |

The normal and manual-monthly lab gates below were accepted, and their generic
package/masked captures were published to this repository. A customer
must establish their own approved scope, saved objects and actual downloads.
The source remains customer-neutral and frozen; this guide does not perform
deployment, role assignment, a collection or a task execution.

## Dated lab acceptance and evidence limits

| Evidence | Accepted observation |
|---|---|
| Generic source | Render-corrected definitions-only tool from commit `aa4d4a66e169c03b2bfe747339634e276525c7ef`; deployed private branding/configuration was separately read back |
| Canonical generic Python | LF SHA-256 `d65678b0c03f09088b2e3fc704e0d269d2d95088618219fde4f60afac3d6c7a7` at acceptance; private configuration changes have a different hash. The current file adds sidecar-token support (2026-11-06), the redesigned report (2026-11-12), the default name `Customer` (2026-11-17), the report size fix and the upstream HealthAdvisory filter (2026-12-14): LF SHA-256 `4467d6217f20f94ee66a934f7f9dfaae676abf612e0735b4467646957dd57ce5`, 165,103 bytes |
| Normal execution | One collection, **2026-10-14T22:14:58Z**; `report/auto`, all other defaults; no stdout from source hydration |
| Manual monthly execution | One collection, **2026-10-14T22:21:09Z**; previous-month request, execution count **1** |
| Requested last-update interval | Both runs: **2026-09-01T00:00:00Z <= lastUpdateTime < 2026-10-01T00:00:00Z** |
| Retained lower bound | Normal: **2025-10-14T22:14:58Z**; monthly: **2025-10-14T22:21:09Z**; neither was narrowed |
| Feed and business scope | Each run: **29 received, 15 retained, 14 declared other-category exclusions** |
| In-scope records | **13 ServiceIssue + 2 PlannedMaintenance**, **15 distinct events**, **2 impacted-resource records** |
| Separate temporal views | **4 requested updates**, **1 Active observed**, **0 future communicated maintenance**; views overlap |
| Source receipts | **0 incomplete sources**, returned pages/per-event reads completed; historical completeness remains **not proven** |
| Native files | Both runs: HTML **1,641,201 bytes**, complete JSON **1,010,342**, events CSV **1,009,927**, impacted-resources CSV **4,561**; all four downloads HTTP **200** |
| Export fidelity | Native ordinary CSV bytes reconciled to the complete model; accepted HTML full-JSON bytes and all selected JSON/CSV fields reconciled without recollection |
| Saved runtime boundary | One new tool, matching skill and restricted specialist; **11 typed parameters**, numeric fields `int`, **one selected tool** and **one matching skill**, no global extras |
| Existing assets | The original **7 tools / 10 skills / 13 agents / 10 tasks** remained unchanged when cases05/06 were added; these are historical baseline counts, not required customer totals |
| Recurrence | Active monthly task, **day 1, 10:00 UTC**, equivalent cron **`0 10 1 * *`**; next recorded time **2026-11-01T10:00:00Z** |
| Not established | Complete historical coverage, historical daily status, first publication/newness, actual workload outage, support case, root cause, SLA, savings or future scheduled-run completion |

The early oversized default HTML and the diagnostic-only model were rejected
as normal-report acceptance. Their private failure history was retained.
The six report pictures in this guide were re-rendered on 2026-12-14 as
**SIMULATED** renders of the current report from the offline demo fixtures
(`tests/offline_demo.py`); they are not lab evidence and do not relabel a
replay, diagnostic render or test-logo image as live evidence.

There are **six simulated report renders, seven actual October
saved-setup/chat/task captures** (`setup-*`) and the `newui-*` portal captures
of 16 November and 9 December 2026. Only the final PNGs and English captions are committed. The setup
captures mask opaque identifiers, profiles and private configuration or keep
them outside the crop. Facts, source text, dates, counts and uncertainty
remain intact. Sparse
red numbered boxes are annotations, not original UI controls. Raw captures,
privacy-mask rectangles, annotation rectangles, credentials, native URLs,
private code/configuration and full source/export receipts remain outside Git.
No synthetic or recreated setup screen is presented as actual evidence.

### 14 December 2026: report size fix

A read-only default run (`report/auto`) in the same lab failed with
`artifact_size_exceeded` and wrote no files. Fresh live collections of the
default window, before and after the fix:

| Measure | Before (commit `95430f1`) | After |
|---|---|---|
| In-scope events | 23 (20 ServiceIssue, 3 PlannedMaintenance) | 24 (21 + 3; one more event was published in between) |
| Complete JSON | 3,629,089 bytes | 482,539 bytes |
| HTML | 5,148,263 bytes, over the 4,800,000 limit | 651,203 bytes |
| Events CSV | 3,644,570 bytes | 476,308 bytes |
| Impacted-resources CSV | 4,754 bytes | 4,754 bytes |
| Tool result | `artifact_size_exceeded`, no files | `ok`, four files written in 38 s; peak working set 125 MB |

Cause: 87% of the JSON (3,160,232 bytes) was update text. The feed repeats each
event's update history for every impacted region: 1,529 update entries over 262
region entries carried only 134 distinct texts (288,274 bytes), and one event
alone repeated 11 updates over 71 regions (2.16 MB). Each description is the
latest update again. The HTML then embedded the whole JSON in Base64 (4,838,788
bytes) next to a display model that repeated descriptions and receipts. HTML
markup was about 10% of the text and there were no inline styles, so
converting communications to plain text was not needed.

Re-rendered from the same recorded 23-event snapshot, this version writes JSON
476,673, HTML 643,985 and events CSV 471,147 bytes, and every restored record
equals the native record. The rendered page dropped from 24.1 million to 2.0
million DOM characters. After the fix the live HTML carried every update text
(140 updates of 24 events); headless Edge showed no console errors and no
network requests. The default window was not shortened.

Later that day the events request gained the upstream HealthAdvisory filter
described in the source contract. The default live run then read one page of
3,522,699 bytes instead of 11,388,980, received 25 records (HealthAdvisory
excluded upstream and not counted, 1 SecurityAdvisory excluded locally) and
wrote HTML 652,663, JSON 483,038 and events CSV 476,071 bytes in 30 s, with a
peak working set of 80 MB instead of 124 MB. A private run that forced a filter
form the API rejects got HTTP 400, read the unfiltered feed, counted 20
HealthAdvisory and 1 SecurityAdvisory records locally and kept the same event
and resource records, byte for byte. The final build, re-run at 12:42 UTC
after the feed had changed slightly, read 3,528,872 bytes, recorded the filter
as `applied` and wrote HTML 656,883, JSON 486,409 and events CSV 479,447 bytes
in 29 s (peak working set 80 MB); headless Edge showed no console errors and no
network requests.

## Troubleshooting and boundaries

| Symptom | Check | Safe action |
|---|---|---|
| `configuration_required` | Placeholder GUIDs, monitored subscription versus SRE-host subscription, Client ID versus Principal ID | Correct only the fixed private block and read it back; never add scope/token inputs or change generic Git placeholders |
| `authentication_failed` / `identity_mismatch` | UAMI is available to this SRE runtime; configured tenant/client/ARM audience agree | Customer SRE administrator checks the identity association/configuration; no CLI/human-token/system-identity fallback |
| `invalid_company_logo` / `invalid_branding` | Complete PNG/JPEG data URI, MIME, real dimensions/bytes and plain name/alt text | Correct the authorized private raster or deliberately leave logo `""`; do not change the palette or fetch a remote image |
| `dependency_missing` | `azure-identity`; Pillow for a nonempty logo; compatible manifest versions | Runtime administrator checks preinstalled packages or the supported dependency field; no in-tool package installation |
| Paste/syntax/type/default error or `invalid_combination` | Complete standalone source, no Markdown fences/ellipsis; 11 rows; `int` limit/offset; report filters at defaults | Restore the complete approved file, reapply only fixed private config and match the table/schema; do not regenerate code with AI |
| Two collections / extra stdout | Appended `print(main())`, `main()` call or `if __name__ == "__main__"` guard | Restore definition-only code; loading is inert and the platform makes the one explicit call |
| Portal 403, expired sign-in or Conditional Access prompt | Human SRE roles and approved interactive session, not merely visible **Build + configure** buttons | Customer follows normal sign-in/access policy with their administrator; do not bypass authentication/security warnings or auto-assign Admin |
| ARM receipt 401/403 | Which source failed, UAMI identity, approved scope and read assignments | Preserve denied coverage and have the authorized access administrator investigate; do not prescribe Owner/Contributor or Graph grants |
| HTTP 400 `InvalidODataQueryOptions` | The events receipt's `upstream_filter`: `rejected_by_source` means the tool already fell back to the unfiltered feed; a 400 on that unfiltered read means copied code changed the query | No action for a recorded fallback (every category is then counted locally); otherwise restore the canonical source. This is a query problem, not a permission denial |
| 404 / malformed list / timeout / unfinished continuation | Exact source receipt, source API version, retained prior pages and bounds | Disclose unavailable/partial evidence; preserve accepted pages, never replace them with empty success |
| Only excluded categories / zero eligible events | Received/in-scope/excluded counts and completed pagination | Deliver honest empty files/receipts; successful source access does not establish resilience |
| Active with old mitigation / Unknown dates | Original source state and date context in the dossier | Keep both observations; do not infer ongoing impact, first publication or newness |
| Empty tool/skill allowlist or wrong responder | Saved detail, **Tools · 1**, selected `service-health-live` skill and chat picker | Correct only the owned specialist's explicit selections; empty inherits broader access, not zero tools |
| `artifact_size_exceeded`, `collected_evidence_too_large` or `response_size_exceeded` | Exact complete-file/result guard and sanitized error. Repeated values are already written once and the HTML already carries only the latest updates when needed, so `artifact_size_exceeded` now means the JSON or events CSV itself passes 4.8 MB (about 235 events with lab-like communications) | Stop and escalate a complete implementation fix to its maintainer; never shorten history, drop fields/records, split scope or substitute Storage/ZIP |
| `local_files_only` / missing native aliases | Actual returned cwd/paths, not a hardcoded thread route | Show actual paths and disclose native delivery is unaccepted; customer runtime administrator checks the supported ThreadFiles root |
| Four links missing / failed download / Task Success / No thread found | Actual final tool result, selected responder, execution thread and each file | Render existing returned links unchanged, check each download separately and retain failures; no invented URL/thread, hidden rerun or badge-only acceptance |

No workload telemetry, support cases, ticket writes, root-cause verification,
resource starts/stops, CPU exercises, cloud mutation, IAM or new infrastructure
is part of this case.

## Official references

- [Events - List by subscription ID](https://learn.microsoft.com/rest/api/resourcehealth/events/list-by-subscription-id)
- [Impacted resources - List by subscription and event](https://learn.microsoft.com/rest/api/resourcehealth/impacted-resources/list-by-subscription-id-and-event-id)
- [Service Health ARG samples](https://learn.microsoft.com/azure/service-health/resource-graph-samples) - comparison/reference only; this adapter does not issue arbitrary ARG queries
- [Service Health history and retention](https://learn.microsoft.com/azure/service-health/health-history-overview)
- [SRE user roles](https://learn.microsoft.com/azure/sre-agent/user-roles)
- [Agent identity and UAMI discovery](https://learn.microsoft.com/azure/sre-agent/agent-identity)
- [Resource Health ARM operations](https://learn.microsoft.com/azure/role-based-access-control/permissions/management-and-governance#microsoftresourcehealth)
- [Service Health access FAQ](https://learn.microsoft.com/azure/service-health/service-health-faq)
- [Azure role-assignment prerequisites](https://learn.microsoft.com/azure/role-based-access-control/role-assignments-portal)
- [Create a Python tool](https://learn.microsoft.com/azure/sre-agent/create-python-tool) and [runtime environment](https://learn.microsoft.com/azure/sre-agent/python-code-execution)
- [Create a skill](https://learn.microsoft.com/azure/sre-agent/create-skill) and [custom agent](https://learn.microsoft.com/azure/sre-agent/create-subagent)
- [Create automation and verify schedule time zones](https://learn.microsoft.com/azure/sre-agent/automate-workflows)
- [SRE scheduled tasks](https://learn.microsoft.com/azure/sre-agent/scheduled-tasks)
- [SRE run modes](https://learn.microsoft.com/azure/sre-agent/run-modes)

<!-- BILINGUAL_QA_PROMPT_PACK -->

---

## Copy-Ready Bilingual Q&A Prompt Pack (Castellano & English)

Select `/agent service-health-live` in **New chat** (the chip **Agent: service-health-live** appears) and use any of these prompts in **Spanish (Castellano)** or **English**. Each prompt asks for one fresh tool call with the arguments shown in brackets.

### 1. Full Service Health Report (Previous UTC Month + Active Now + Future Maintenance) / Informe Completo de Service Health (4 Archivos)
- **Castellano:**
  ```text
  Genera el informe completo de eventos de Azure Service Health (operation="report", period="previous_month" y el resto de parámetros por defecto) y entrégame los 4 archivos descargables (HTML, JSON, CSV de eventos y CSV de recursos impactados).
  ```
- **English:**
  ```text
  Generate the complete Azure Service Health events report (operation="report", period="previous_month", every other parameter at its default) and deliver all 4 downloadable files (HTML, JSON, events CSV and impacted-resources CSV).
  ```

### 2. Events in Active Status Right Now / Eventos en Estado Active Ahora Mismo
- **Castellano:**
  ```text
  Consulta los eventos con estado Active en el momento de la lectura (operation="query", view="events", state="Active") e indícame su tracking ID, tipo de evento (ServiceIssue o PlannedMaintenance), título y última actualización. Active es el estado publicado por la fuente, no una caída medida de mis cargas de trabajo.
  ```
- **English:**
  ```text
  Query the events in Active status when the source is read (operation="query", view="events", state="Active") and list their tracking ID, event type (ServiceIssue or PlannedMaintenance), title and last update. Active is the published source status, not a measured outage of my workloads.
  ```

### 3. Planned Maintenance Communications / Comunicaciones de Mantenimiento Planificado
- **Castellano:**
  ```text
  Filtra solo el mantenimiento planificado (operation="query", view="events", event_type="PlannedMaintenance") y resume, para cada comunicación, el inicio de impacto publicado, la última actualización y si está en la vista de mantenimiento futuro.
  ```
- **English:**
  ```text
  Filter only planned maintenance (operation="query", view="events", event_type="PlannedMaintenance") and summarize, for each communication, the published impact start, the last update and whether it is in the future-maintenance view.
  ```

### 4. Subscription Resources Associated with Each Event / Recursos de la Suscripción Asociados a Cada Evento
- **Castellano:**
  ```text
  Consulta la vista de recursos impactados (operation="query", view="resources") y explícame para qué eventos Microsoft publica recursos concretos de la suscripción. Son asociaciones potenciales publicadas, no caídas medidas.
  ```
- **English:**
  ```text
  Query the impacted-resources view (operation="query", view="resources") and explain for which events Microsoft lists specific resources of the subscription. These are published potential associations, not measured outages.
  ```

### 5. Source Coverage and Excluded Advisory Categories / Cobertura de Fuentes y Categorías de Aviso Excluidas
- **Castellano:**
  ```text
  Muestra la cobertura de las fuentes (operation="query", view="coverage"): registros recibidos, en alcance y excluidos por categoría. HealthAdvisory se excluye en origen y no se recibe ni se cuenta (salvo que la fuente rechace el filtro); SecurityAdvisory y las demás categorías recibidas se cuentan y se excluyen a propósito; este caso no revisa su contenido.
  ```
- **English:**
  ```text
  Show the source coverage (operation="query", view="coverage"): records received, in scope and excluded by category. HealthAdvisory is excluded upstream, so it is neither received nor counted (unless the source rejects the filter); SecurityAdvisory and the other received categories are counted and excluded on purpose; this case does not review their content.
  ```
