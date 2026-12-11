# Case 15 - Monthly Azure FinOps review

> **Azure SRE Agent** · Read-only Python tool · Runtime skill · Restricted subagent · Monthly task (`0 7 3 * *`) & on-demand chat questions · Cost Management Query API + budgets + Azure Advisor + Azure Resource Graph (Reader only) · Zero secrets · No added Azure cost · Offline HTML with a project filter, JSON and three CSVs

**"What did Azure cost us last month and why did it change? Will we stay within budget this month? What can we save, how much of the bill can we charge back, and what should we do first?"** That is the classic monthly FinOps review. In most organizations someone builds it by hand, in Cost Management views and spreadsheets, a week after the month closes, and it covers half of those questions.

A restricted SRE Agent subagent builds the whole review every month, on the 3rd, when the previous month's costs have settled. It reads Cost Management, the budgets, Azure Advisor and Azure Resource Graph for every configured subscription, and writes **one complete report**: verdict, trend, where the money goes, **cost per project**, what changed (with simple statistics you can explain to finance), budgets and forecast, savings without double counting, allocation readiness and a prioritised action list with the estimated monthly saving of each action.

The agent **never changes anything**. It tells you where the money goes and what to do; a person decides and acts.

![Report overview: verdict, headline numbers and findings by severity](images/20-report-overview.png)

*A real run in a Microsoft lab (names and identifiers pseudonymized, costs real): **October 5,051 USD, up 8.9 %** on September; November is heading for **4,847 USD, 129 % of the 3,750 USD budget**; **26 savings opportunities worth about 305 USD a month**; **100 % of the cost misses at least one allocation tag**; the `Project` tag, **detected automatically**, allocates **98.4 % of the cost to 6 projects**. Verdict: **Action required**.*

## Contents

- [Deploy everything with one command (IaC)](#deploy-everything-with-one-command-iac)

1. [The problem and the short answer](#1-the-problem-and-the-short-answer)
2. [What it solves and business value](#2-what-it-solves-and-business-value)
3. [How it works](#3-how-it-works)
4. [Package contents](#4-package-contents)
5. [Prerequisites](#5-prerequisites)
6. [Step 1 - Get the SRE Agent identity](#step-1---get-the-sre-agent-identity)
7. [Step 2 - Download the package](#step-2---download-the-package)
8. [Step 3 - Grant the read-only permissions](#step-3---grant-the-read-only-permissions)
9. [Step 4 - Configure the tool code](#step-4---configure-the-tool-code)
10. [Step 5 - Create the tool, the skill and the subagent](#step-5---create-the-tool-the-skill-and-the-subagent)
11. [Step 6 - First run and the report](#step-6---first-run-and-the-report)
12. [Step 7 - Schedule the monthly review](#step-7---schedule-the-monthly-review)
13. [Choosing the cadence: monthly, weekly or daily](#choosing-the-cadence-monthly-weekly-or-daily)
14. [How the numbers are calculated](#how-the-numbers-are-calculated)
15. [Validation checklist](#validation-checklist) · [Troubleshooting](#troubleshooting) · [Security and limits](#security-and-limits) · [Copy-ready prompts](#copy-ready-prompts) · [References](#references)

## Deploy everything with one command (IaC)

Same tenant. One PowerShell script creates the Azure SRE Agent and sets it up for this case, instead of steps 1 to 5
and step 7 below.

| What | Created by |
|---|---|
| Resource group, Log Analytics, Application Insights, the Azure SRE Agent and its user-assigned managed identity (outbound access in **Limited** mode), and SRE Agent Administrator for you | [`shared/iac/agent.bicep`](../shared/iac/agent.bicep) |
| **Reader** for the identity on the subscriptions it reviews, or on the management group ([step 3](#step-3---grant-the-read-only-permissions)) | [`grant-finops-review-permissions.ps1`](grant-finops-review-permissions.ps1), run by [`iac/deploy.ps1`](iac/deploy.ps1) |
| The tool `generate-azure-finops-review` with the identity's client ID and your subscriptions (or management group), the skill `azure-finops-review`, the subagent `finops-reviewer`, and the monthly task `Azure FinOps - Monthly cost review` (`0 7 3 * *` UTC) | [`iac/case.json`](iac/case.json), through the agent API |

**You need:** Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI 2.60 or later; **Owner** or **User
Access Administrator** on the subscriptions to review (or on the management group); and a region where Azure SRE
Agent is available.

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases/15-azure-finops-monthly-review
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral           # about 5 minutes
```

| Parameter | Meaning |
|---|---|
| `-SubscriptionIds a,b` | Subscriptions to review. Default: the current `az` subscription. |
| `-ManagementGroupId` | Review every subscription under a management group instead (up to 25), with Reader on the management group. |
| `-ClientName` | Organization name shown in the report header (`CLIENT_NAME`). Optional. |

`-ExistingAgentId` (add the case to an agent you already have), `-SkipGrant`, `-SkipScheduledTask` and the other
parameters are described in [shared/iac](../shared/iac/README.md#parameters). The other settings of
[step 4](#step-4---configure-the-tool-code) keep their defaults (for example, the tool detects the project tag).

When it finishes, wait about **15 minutes** (a new agent prepares its Python environment and the permissions
propagate). Then open **New chat**, type `/agent`, pick `finops-reviewer` and ask *Run the monthly Azure FinOps
review and give me the report.* It is safe to run the script again; it prints the commands that remove everything it
created.

Checked on 11 December 2026 in a lab: deployed in 4 min 9 s; the saved tool answered a `query` / `summary` test with
live cost data in 67 seconds (coverage `ok`, the `Project` tag detected), and a second run of the script took
3 min 19 s and created no duplicates.

---

## 1. The problem and the short answer

Azure Cost Management has every number you need, but a monthly review is not one view, it is a dozen:

- **Spread out.** Cost by service, by resource group, by subscription, the daily trend, the budgets, Advisor's cost recommendations and the idle resources live in different blades and APIs. Commitment coverage and tag coverage need their own analysis.
- **Late.** Costs settle 1-3 days after each day ends. A review prepared by hand usually lands in the second or third week of the month, when this month's overrun has already happened.
- **Hard to explain.** "Cost went up 9 %" starts the conversation; finance wants to know which services, which resource groups, which days and whether it was planned.
- **Savings counted twice.** Advisor's reservation and savings plan options are alternatives; an idle disk can appear both in Advisor and in a script. Adding everything inflates the number and erodes trust.
- **Chargeback blocked by tags.** If resources do not carry the cost-center and owner tags, showback and chargeback stop at the subscription level.
- **No project view.** Teams ask *"what does my project cost?"*, but a project is a tag, its name changes from one organization to the next (`Project`, `Proyecto`, `App`, `CostCenter`...) and it often sits on the resource group, not on the resource. The answer needs exports and pivot tables.

**The short answer:** the subagent produces the review on the 3rd of every month in one offline HTML file (plus a JSON snapshot and three CSV files), with the numbers already reconciled: last full month and its change, month to date, forecast against the budget, the drivers of every change, the cost of every project, savings without double counting, allocation readiness and a short list of actions. Follow-up questions in the chat ("why did it go up?", "where can we save?") are answered from the same data.

## 2. What it solves and business value

| Without this use case | With this use case |
|---|---|
| A manual review, built in Cost Management views and spreadsheets, weeks after the month closes | The review on the 3rd of every month, in the same chat thread, with a one-line verdict |
| "Cost went up" without the why | The change by subscription, resource group, service, region and resource, plus unusual days and month-over-month jumps with their drivers |
| Overruns discovered on the invoice | Month to date and forecast against every budget, and the subscriptions that have no budget at all (with a suggested amount) |
| Savings scattered across Advisor, scripts and spreadsheets, sometimes counted twice | One savings figure per month: Advisor, idle and orphaned resources and commitments, each resource and each commitment option counted once |
| Commitments bought on intuition | The share of commitment-eligible compute that runs on reservations or savings plans, and Advisor's best option, presented as a finance decision |
| Chargeback blocked by missing tags | The share of the cost without the allocation tags, and the resource groups to tag first |
| Cost by subscription or resource group, while the teams think in projects | The cost of every project, from the project tag the tool detects (or the one you set), with a project filter that narrows the actions, the breakdown, the savings and the findings to one project |
| A list of 200 findings nobody reads | A prioritised list of up to 8 actions with the estimated monthly saving, and a searchable register for the rest |

**Business value**

- **Fewer surprises at month end.** The forecast against the budget is visible on the 3rd (and every week if you raise the cadence), not when the invoice arrives.
- **Savings you can act on.** Each saving has an owner location (resource group, subscription), a portal link and an action. In the lab run: **305 USD a month, about 6 % of the monthly bill**, without counting anything twice.
- **Explainable numbers.** Unusual days and jumps use simple statistics (median, same weekday a week before, minimum amounts), so finance and engineering can check them in Cost Management.
- **Showback per project.** Each project sees its cost, its change, this month so far, its savings and its actions, from the tags it already has. The report says which tag it used and why, so the customer can confirm it or name another one.
- **Chargeback readiness.** The allocation section measures the share of the cost that carries the tags you use to charge back (configurable) and lists the resource groups to fix first. It complements [case 11 - Fabric FinOps chargeback](../11-fabric-finops-chargeback/).
- **Governance.** Every subscription without a budget is a finding with a suggested amount, so budget coverage reaches 100 %.
- **No new cost and no new risk.** The tool only reads, with **Reader**. It creates no exports, storage accounts or Log Analytics workspaces, and it cannot change budgets, tags, resources or commitments, even if asked.
- **Audit trail.** A dated HTML report, JSON snapshot and three CSV files every month support cost governance reviews and FinOps maturity assessments.

**Suggested 90-day pilot KPIs**

| KPI | How to measure it |
|---|---|
| Savings identified vs. realized | `savings.total` in the snapshot each month, and the actions closed by the owners |
| Budget coverage | Subscriptions with a subscription-level budget / reviewed subscriptions (target: 100 %) |
| Forecast accuracy | Forecast on the 3rd vs. the real month-end cost (next month's report) |
| Allocation readiness | `allocation.untagged_pct` (target: below 10 %) |
| Cost allocated to a project | `projects.allocated_pct` (target: above 90 %) |
| Commitment coverage | `commitment.coverage_pct` of commitment-eligible compute |
| Time to prepare the monthly review | Hours before vs. minutes after |

**Real results of the lab run** (Microsoft lab, 1 subscription, run on 12 November 2026 for October; names pseudonymized, costs real):

| Metric | Value |
|---|---|
| October cost | **5,051.32 USD**, +8.9 % on September (4,639.02 USD) |
| November to date (12 Nov) | 1,870.80 USD, the same pace as the first 10 days of October |
| November forecast | 4,846.51 USD, **129 % of the 3,750 USD budget** (Azure's own budget forecast: 4,784.60 USD) |
| Savings identified | **304.78 USD a month**: commitments 200.00 (Advisor's best 1-year option), Advisor 8.98, idle and orphaned resources 95.80 (20 deallocated VMs whose disks keep billing, 2 unattached disks, 1 unassociated public IP) |
| Commitment coverage | 0 % of 908.09 USD of commitment-eligible compute |
| Allocation readiness | 100 % of the cost misses at least one of `costcenter`, `owner`, `environment` (`environment` is on every resource; `costcenter` on none) |
| Cost per project | `Project` tag **detected automatically** (98.4 % of the cost, 7 values): Shared infrastructure 1,953.66 USD (38.7 %), E-commerce web 1,494.95 USD (29.6 %, +48 % with its AKS cluster), Sandbox 771.02 USD (15.3 %), Observability, Data platform, Security and identity; 81.95 USD (1.6 %) unallocated |
| What changed | 1 unusual day (28 October, +26 %, Foundry Tools), 3 month-over-month jumps (the AKS node resource group and its parent doubled; Virtual Machines +45 %) |
| Findings | 35: 4 high, 3 medium, 25 low, 3 info; 8 prioritised actions |
| Coverage | 10 sources complete, 12 read-only requests, **68.6 s** (Cost Management throttled 2 requests; the tool waited 55 s and retried) |

The jumps are what a cost owner wants to see first: the AKS cluster doubled its cost in October, which is why the *E-commerce web* project grew 48 %. The budget finding explains why November will overrun, and the action list starts with the commitment decision and the tagging work.

The lab's resource groups carry invented `Project` tags (six project types) to show the feature; the tool found the tag by itself.

A pseudonymized copy of that run is in [`sample-run/`](sample-run/):
- the [HTML report](sample-run/finops-review-2026-10-20261112T161319Z-923eef2b.html) (download it and open it in a browser);
- the [JSON snapshot](sample-run/finops-review-2026-10-20261112T161319Z-923eef2b-snapshot.json);
- the [findings CSV](sample-run/finops-review-2026-10-20261112T161319Z-923eef2b-findings.csv), the [cost-by-resource CSV](sample-run/finops-review-2026-10-20261112T161319Z-923eef2b-cost-by-resource.csv) and the [cost-by-project CSV](sample-run/finops-review-2026-10-20261112T161319Z-923eef2b-cost-by-project.csv);
- the [agent answer](sample-run/agent-answer.md).

Subscriptions, resource groups, resource names and every GUID were replaced with fictitious values (`Contoso Production`, `rg-network-hubs-eus`, `aks-prod-swc`). The costs are the real ones.

## 3. How it works

```mermaid
flowchart LR
    S[Scheduled task<br/>monthly, day 3, 07:00 UTC] --> A
    U[Cost owner in chat<br/>/agent finops-reviewer] --> A
    A[Subagent<br/>finops-reviewer] -->|skill rules| K[Skill<br/>azure-finops-review]
    A -->|"report or query"| T[Python tool<br/>generate-azure-finops-review]
    T -->|"Reader: 3 queries per subscription<br/>+ 1 for the project tag"| CM[Cost Management<br/>Query API]
    T -->|"Reader"| B[Consumption<br/>budgets and tag keys]
    T -->|"Reader: 4 queries"| ARG[Azure Resource Graph<br/>resource groups and tags, idle resources,<br/>Azure Advisor cost recommendations]
    T --> C[Analysis<br/>trend, breakdown, projects, unusual days, jumps,<br/>forecast vs budget, savings, allocation]
    C --> R[HTML report with a project filter<br/>+ JSON snapshot + findings CSV<br/>+ cost-by-resource CSV + cost-by-project CSV]
    R --> A
    A --> O[Answer with links,<br/>verdict, key numbers, projects,<br/>top actions and coverage]
```

| Component | Name | What it does |
|---|---|---|
| Python tool | `generate-azure-finops-review` | Gets an Azure Resource Manager token with the agent managed identity, reads the sources below, analyses them and writes five files. 5 optional parameters |
| Skill | `azure-finops-review` | Tells the agent which tool call answers which question, how to present the result, and that it must stay read only |
| Subagent | `finops-reviewer` | Dedicated specialist with only that skill and that tool, no parallel calls |
| Scheduled task | `Azure FinOps - Monthly cost review` | Runs the subagent on the 3rd of every month at 07:00 UTC, when the previous month's costs have settled |

**Sources (all read-only, all with Reader):**

| # | Source | API call | What it adds |
|---|---|---|---|
| 1 | Subscriptions and resource groups | `POST .../providers/Microsoft.ResourceGraph/resources` (`resourcecontainers`) | Names, resource group and subscription tags (tag inheritance, projects), and which groups are managed by another resource (AKS node resource groups) |
| 2 | Resource tags | Azure Resource Graph (`resources` with tags) | Allocation readiness and the project of each resource |
| 3 | Idle and orphaned resources | Azure Resource Graph, one query | Unattached disks, unassociated public IPs, VMs stopped but not deallocated, deallocated VMs, empty App Service plans, orphaned NICs, old snapshots, load balancers without backends, NAT gateways without subnets |
| 4 | Azure Advisor cost recommendations | Azure Resource Graph (`advisorresources`) | Right-sizing, shutdown, reservations and savings plans, with Advisor's monthly estimate |
| 5 | Budgets | `GET .../providers/Microsoft.Consumption/budgets` (subscription and management group) | Amount, spend, Azure's forecast and alert thresholds |
| 6 | Tag keys in the cost records | `GET .../providers/Microsoft.Consumption/tags` | The tag keys that Cost Management records, to detect the project tag (only when `PROJECT_TAG_KEYS` is empty; optional) |
| 7 | Monthly cost | `POST /subscriptions/{id}/providers/Microsoft.CostManagement/query`, monthly, by resource group and service | 6 full months plus the month to date |
| 8 | Daily cost | Same API, daily, by service and pricing model | The last 60 days, unusual days and commitment coverage |
| 9 | Cost by resource | Same API, monthly, by resource, service and region | The month before, the review month and this month: top resources, idle savings, allocation and the cost of each project |
| 10 | Cost by resource and project tag | Same API, monthly, by resource and the project tag (`TagKey`) | The project tag as the cost records carry it, for resources whose tag is no longer in Azure Resource Graph (optional) |

That is **4 Azure Resource Graph queries, 1-2 budget reads, 1 tag-key read and 4 Cost Management queries per subscription** each month. Cost Management queries run last and one at a time, because Cost Management has strict per-scope rate limits; the tool waits for `Retry-After` when it is throttled and states it in the coverage.

### How projects are identified

A project is whatever your organization tags it as. The tool finds it in three steps:

1. **Which tag means "project".** If `PROJECT_TAG_KEYS` is set (for example `["Proyecto"]`, or `["Project", "CostCenter"]` in priority order) the tool uses it. Otherwise it lists every tag key on resources, resource groups, subscriptions and cost records and scores the candidates:
   - by **name**, without accents, case or separators, in English, Spanish and Catalan: *project, proyecto, projecte* count most; *application, aplicación, workload, service, servicio, product, producto* next; *cost center, centro de coste, CeCo, CC, business unit, BU, department, departamento, team, equipo* last;
   - by the **share of the review month's cost** the tag covers;
   - by a **sensible number of values** (2 to 60 distinct values).

   The best candidate is used. The report shows the tag, why it was chosen, its coverage and the other candidates with their coverage, so the customer can confirm it or name another one. The agent can also use another tag for one run (`project_tag`).
2. **The project of each resource** is the first match in this order: the tag on the resource; the tag on its resource group (for a managed group, such as an AKS node resource group, the tag of the resource that manages it, or of that resource's group); the tag on its subscription; the tag on its cost records; the resource group name rules of `PROJECT_RG_RULES`; otherwise **Unallocated**. Values are grouped without case (`ecommerce` and `Ecommerce` are one project).
3. **Every month with today's tags.** The tags are read today and applied to the previous month and the month to date too, so the comparison by project is like for like. The report states the share of the cost allocated by each step.

Cost Management can also copy resource group and subscription tags onto the cost records: enable [tag inheritance](https://learn.microsoft.com/azure/cost-management-billing/costs/enable-tag-inheritance) if you want chargeback by project in Azure itself.

## 4. Package contents

| File | Purpose |
|---|---|
| [`generate-azure-finops-review.py`](generate-azure-finops-review.py) | Python tool code (paste into the **Code** tab) |
| [`tool-parameters.schema.json`](tool-parameters.schema.json) | The 5 optional parameters |
| [`skills/azure-finops-review/SKILL.md`](skills/azure-finops-review/SKILL.md) | Skill content |
| [`subagent-instructions.txt`](subagent-instructions.txt) | Subagent instructions |
| [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md) | All the portal field values, copy-ready, plus the scheduled task and chat prompts |
| [`grant-finops-review-permissions.ps1`](grant-finops-review-permissions.ps1) | Grants Reader (and optionally Cost Management Reader) to the agent identity and prints the values for step 4 |
| [`deploy/deploy-sre-agent-components.py`](deploy/deploy-sre-agent-components.py) | Option B: creates the tool, skill, subagent and monthly task with one command |
| [`deploy/sre-agent-components.json`](deploy/sre-agent-components.json) | Component definitions used by the deploy script |
| [`iac/`](iac/) | One-command deployment: [`deploy.ps1`](iac/deploy.ps1) and [`case.json`](iac/case.json), run by the shared engine in [`shared/iac`](../shared/iac/README.md) ([Deploy everything with one command](#deploy-everything-with-one-command-iac)) |
| [`requirements.txt`](requirements.txt) | The only package the tool imports (already present in the SRE Agent Python runtime) |
| [`tests/`](tests/) | 47 offline unit tests with mocked HTTP: `python -m unittest discover -s tests` |
| [`sample-run/`](sample-run/) | Pseudonymized output of a real run |
| [`images/`](images/) | Screenshots used in this guide |

## 5. Prerequisites

| Task | Role needed | Where |
|---|---|---|
| Create the tool, skill, subagent and task | **SRE Agent Administrator**, or **SRE Agent Author** + **SRE Agent Standard User** ([user roles](https://learn.microsoft.com/azure/sre-agent/user-roles)) | On the SRE Agent resource. Azure Owner/Contributor do **not** replace them |
| Assign **Reader** to the agent identity | Owner, User Access Administrator or Role Based Access Control Administrator | On each subscription to review, or on a Management Group |

| Permission the agent identity receives | Why |
|---|---|
| `Reader` on each subscription (or a Management Group) | Cost Management queries, budgets, Azure Resource Graph and Azure Advisor. Reader includes the Cost Management read actions at subscription scope |
| Optional: `Cost Management Reader` on the same scopes | For organizations that want the cost role assigned explicitly (`-IncludeCostManagementReader`). It is not needed when the identity has Reader |

Most SRE Agent identities already have **Reader** on the subscriptions they manage; the grant script checks it before assigning anything.

Billing notes:
- **Enterprise Agreement:** the enrollment setting *AO view charges* must be on, or Cost Management returns no costs at subscription scope.
- **Microsoft Customer Agreement and pay-as-you-go:** Reader on the subscription is enough.
- Reservation and savings plan **utilization** needs tenant-level *Reservations Reader* and *Savings plan Reader*; this case does not use them and says so in the report.

Technical requirements:
- an existing **Azure SRE Agent** with its user-assigned managed identity (or let the [one-command deployment](#deploy-everything-with-one-command-iac) create it);
- **Azure CLI** (Azure Cloud Shell works) for the grant script;
- **Python 3.9+**, only for the Option B deploy script and the tests.

The report is in English. The agent answers in the user's language (English by default).

---

## Step 1 - Get the SRE Agent identity

You need the **Client ID** of the managed identity the SRE Agent uses (for the tool code, step 4).

Find the user-assigned managed identity attached to the agent. In the Azure portal it is in the agent's resource group, named `id-…` or after the agent (`<agent-name>-<suffix>`). Open it and record **Overview > Client ID** (and **Object (principal) ID** where a role assignment needs it). Azure CLI returns both from the agent itself:

```powershell
az resource show --resource-group <AGENT_RESOURCE_GROUP> --name <AGENT_NAME> --resource-type Microsoft.App/agents --api-version 2026-07-01 --query identity.userAssignedIdentities
```

The output lists the identity with its `clientId` and `principalId`.

> The grant script of step 3 only needs the Client ID (it looks up the principal itself), and its Form B finds the Client ID for you from the agent name.

## Step 2 - Download the package

Download this folder from the repository (or clone the repository) and open it in Azure Cloud Shell or on your machine. Keep the file names and relative folders.

## Step 3 - Grant the read-only permissions

Run the script with Azure CLI signed in (`az login`; Azure Cloud Shell works) as a user with **Owner**, **User Access Administrator** or **Role Based Access Control Administrator** on each scope where it has to assign a role. The Reader step skips scopes where the identity already has Reader, Contributor or Owner.

**Form A - you already have the Client ID:**

```powershell
./grant-finops-review-permissions.ps1 -IdentityClientId <client-id> `
   -SubscriptionIds <subscription-1>,<subscription-2>
```

**Form B - the script finds the identity from the agent:**

```powershell
./grant-finops-review-permissions.ps1 -SubscriptionId <agent-subscription> `
   -AgentResourceGroup <agent-resource-group> -AgentName <agent-name> `
   -SubscriptionIds <subscription-1>,<subscription-2>
```

Options:

- `-ManagementGroupId <mg-id>`: assigns **Reader** on a Management Group instead (inherited by all its subscriptions). Without `-SubscriptionIds`, the script then prints `SUBSCRIPTION_IDS = []` and `MANAGEMENT_GROUP_ID = "<mg-id>"` for step 4.
- `-IncludeCostManagementReader`: also assigns **Cost Management Reader** on the same scopes.
- Form B without `-SubscriptionIds` or `-ManagementGroupId`: Reader is granted on the agent's subscription (`-SubscriptionId`).
- Form B with `-IdentityClientId <client-id>`: picks that identity when the agent has more than one user-assigned identity.

The script runs 4 steps (`== 1/4` … `== 4/4`), is idempotent (`[assigned]` / `[already exists]`) and ends with:

```text
Paste these values into the tool code (Step 4 of the guide):
MANAGED_IDENTITY_CLIENT_ID = "<client-id>"
SUBSCRIPTION_IDS = ["<subscription-1>", "<subscription-2>"]
Role assignments can take a few minutes to propagate.
```

In the lab the script found Reader already assigned (`[already exists]`) and assigned Cost Management Reader with `-IncludeCostManagementReader`. It grants no write permission and creates no Azure resource.

## Step 4 - Configure the tool code

Open [`generate-azure-finops-review.py`](generate-azure-finops-review.py) and replace the two placeholders of the **CONFIGURE** block at the top of the file:

```python
MANAGED_IDENTITY_CLIENT_ID = "<YOUR_MANAGED_IDENTITY_CLIENT_ID>"   # line 36
SUBSCRIPTION_IDS = ["<YOUR_SUBSCRIPTION_ID>"]                      # line 37
```

For example:

```python
MANAGED_IDENTITY_CLIENT_ID = "11111111-2222-3333-4444-555555555555"
SUBSCRIPTION_IDS = ["aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "ffffffff-0000-1111-2222-333333333333"]
```

Optional settings (same block):

| Line | Setting | Default | Meaning |
|---|---|---|---|
| 38 | `MANAGEMENT_GROUP_ID` | `""` | Review every subscription under a Management Group instead (leave `SUBSCRIPTION_IDS = []`), up to `MAX_SUBSCRIPTIONS` (25) |
| 39 | `CLIENT_NAME` | `""` | Organization name shown in the report header |
| 40 | `COST_METRIC` | `"AmortizedCost"` | `AmortizedCost` spreads reservations and savings plans over the days they cover; `ActualCost` is the invoice view |
| 41 | `TREND_MONTHS` | `6` | Full months in the monthly trend, plus the month to date |
| 42 | `ALLOCATION_TAGS` | `["costcenter", "owner", "environment"]` | The tags every cost should carry (case-insensitive, up to 5). Use your own chargeback tags |
| 43 | `TAG_INHERITANCE` | `True` | A resource group or subscription tag also counts for the resources inside, like Cost Management tag inheritance |
| 44 | `PROJECT_TAG_KEYS` | `[]` | The tag (or up to 5 tags, in priority order) that names your projects, for example `["Proyecto"]`. Empty: the tool detects it (see [How projects are identified](#how-projects-are-identified)) |
| 45 | `PROJECT_RG_RULES` | `[]` | Optional `("regex on the resource group name", "Project")` pairs for resource groups without a project tag, for example `[("^rg-shop-", "E-commerce web")]` (up to 30) |
| 46 | `ANOMALY_MIN_DAILY_DELTA` | `20.0` | Minimum daily increase, in the billing currency, before a day can be unusual |
| 47 | `MOM_MIN_DELTA` | `100.0` | Minimum month-over-month increase for a service or resource group jump |
| 48 | `SNAPSHOT_MAX_AGE_DAYS` | `90` | Disk snapshots older than this are listed for review |
| 49 | `EXCLUDED_RESOURCE_GROUPS` | `[]` | Regexes: idle-resource and Advisor findings in these resource groups are not listed (sandboxes, disaster recovery) |
| 50 | `LOGO_DATA_URI` | `""` | Optional `data:image/svg+xml;base64,...` logo for the report header |

Scale the two thresholds of lines 46-47 to the size of the bill: 20 and 100 suit a few thousand a month; for 100,000 a month use, for example, 200 and 2,000.

If you paste the code without replacing the placeholders, the tool returns a clear `configuration_required` error. A Client ID or Subscription ID is not a secret, but keep your configured copy out of public repositories. `operation=self_test` needs no configuration at all: it writes the complete report from built-in simulated data.

## Step 5 - Create the tool, the skill and the subagent

There are two equivalent options. Use **Option A** the first time, to understand each block, and **Option B** to repeat it in other agents. All field values are also in [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md).

### Option A - From the portal (recommended the first time)

The screenshots show the portal on 9 December 2026 with the files of this folder (the CONFIGURE-lines view of ③ was captured on 16 November 2026; that dialog has not changed); nothing was saved, tested or sent while taking them. Red numbered boxes show where to click.

#### 5.1 Python tool

**①** In the SRE Agent portal, open **Build + configure → Agent Canvas** (its first option). Open the **▾ arrow** next to **Create** (the **Create** button itself opens *Create a custom agent*) and select **Tool › → Python tool**.

![Build + configure → Agent Canvas → Create ▾ → Tool › → Python tool](images/newui-menu.png)

**1** Build + configure · **2** Agent Canvas · **3** the ▾ arrow next to **Create** (not the button) · **4** Tool › · **5** **Python tool**.

**②** The dialog has three tabs: **Code**, **Test playground** and **Identity**. In the **Code** tab:
- set **Tool Name** to `generate-azure-finops-review` (36 characters at most);
- set **Timeout (seconds)** to `600` (the default is 120; 900 is the maximum);
- paste the **Description** below;
- click the code editor, press `Ctrl+A` and paste the full content of `generate-azure-finops-review.py`.

There is no *Requirements* field and no parameter editor: the parameters come from `def main(...)`. Do not use **Generate**.

```text
Read-only monthly Azure FinOps review of the configured subscriptions (Cost Management Query API, budgets, Azure Advisor and Azure Resource Graph, Reader only): last month's cost and change, month to date and forecast against the budget, where the money goes, cost per project (from a project tag it detects or you set), unusual days and month-over-month jumps, idle and orphaned resources, Advisor savings, commitment coverage and allocation readiness, with a prioritised action list. Writes an offline HTML report with a project filter, a JSON snapshot and three CSV files. Never changes anything.
```

![Create a Python tool, Code tab: name, timeout, description and code](images/newui-code.png)

**1** *Tool Name* (the field is narrow and does not show the whole name) · **2** *Timeout (seconds)* `600` · **3** *Description* · **4** code editor: `Ctrl+A` and paste the whole file · **5** *Create tool*, grey until you run **Test**.

**③** Scroll the editor to lines 36-37 and replace the two `<YOUR_...>` values with your Client ID and subscriptions (step 4).

![Code tab: CONFIGURE lines 36-37 in the editor](images/newui-config-lines.png)

**1** lines 36-37, shown with the `<YOUR_...>` placeholders of the repository file (your copy has your Client ID and subscriptions) · **2** *Create tool*, still grey.

**④** In the **Identity** tab, leave **Enable Azure Identity** **Off** (the default). The tool gets its own token with the agent managed identity (the Client ID of line 36).

![Identity tab: Enable Azure Identity Off](images/newui-identity.png)

**1** Identity tab · **2** *Enable Azure Identity* Off.

**⑤** Open **Test playground**. It shows one empty box for each of the 5 optional parameters, detected from the code. Type `operation` = `query` and `view` = `summary`, leave the other boxes empty, then select **Test**. In 10-40 seconds it returns the key numbers, the headline and the coverage, without writing files.

![Test playground with the 5 optional parameters](images/newui-playground.png)

**1** Test playground tab · **2** **Test** · **3** `operation` = `query` · **4** `view` = `summary` · **5** *Create tool*, grey until you run the test.

| Parameter | Values | Default | Meaning |
|---|---|---|---|
| `operation` | `report`, `query`, `self_test` | `report` | `report` writes the five files; `query` returns one bounded view for chat questions; `self_test` writes the complete report from simulated data, with no network |
| `view` | `summary`, `actions`, `anomalies`, `budgets`, `savings`, `resources`, `projects`, `allocation`, `coverage` | `summary` | Only with `query` |
| `limit` | 1-50 | 15 | Only with `query`: maximum rows (answers are capped at 3,500 bytes) |
| `project` | A project name | empty | Only with `query`: `summary`, `actions`, `savings`, `resources` and `projects` show that project only (`Unallocated` works too) |
| `project_tag` | A tag name, or up to 5 separated by commas | empty | The tag that names the projects for this run (for example `Proyecto`); it overrides `PROJECT_TAG_KEYS` and the detection |

**⑥** **Create tool** stays grey until you run **Test**. When the test has run, select **Create tool**.

*The screenshots never run **Test**, so **Create tool** is grey in all of them.*

#### 5.2 Skill

**⑦** Back in **Agent Canvas**, open the **▾ arrow** next to **Create** and select **Skill**.

![Agent Canvas → Create ▾ → Skill](images/newui-skill-menu.png)

**1** the ▾ arrow next to **Create** · **2** **Skill**.

**⑧** The order matters: **first** paste the full content of [`skills/azure-finops-review/SKILL.md`](skills/azure-finops-review/SKILL.md) in the **SKILL.md** editor on the right. The portal fills **Name** (`azure-finops-review`) and **Description** from the header of the file; its `tools:` line already names the tool, so the tool chip appears under **Tools**.

![Create skill: SKILL.md pasted first, name and description filled in](images/newui-skill.png)

**1** SKILL.md editor: paste the whole file first · **2** *Name* and **3** *Description*, filled in from the header · **4** *Choose tools* (next).

**⑨** Then select **Choose tools**, search `generate-azure-finops-review`, expand the **PythonFunctionTool (n)** group and make sure that only this tool is ticked (here the `tools:` line already ticked it; never tick the group checkbox), then **Close panel**. Choose the tool **after** pasting: pasting the whole file again replaces the header and can drop a tool chosen before.

![Choose tools: search, expand PythonFunctionTool, tick only the tool](images/newui-skill-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `generate-azure-finops-review` · **4** *Close panel*.

**⑩** Check the tool chip and the `tools:` line in the editor, then select **Create**.

![Create skill ready: tool chip and tools: line](images/newui-skill-chip.png)

**1** tool chip · **2** `tools:` line in the header · **3** *Create*.

#### 5.3 Subagent

**⑪** Select the **Create** button itself (or **Create ▾ → Custom agent**): both open **Create a custom agent**.

![Agent Canvas: the Create button opens Create a custom agent](images/newui-agent-menu.png)

**1** **Create** button (opens the form directly) · **2** the ▾ arrow · **3** *Custom agent* (same form).

**⑫** Set **Custom agent name** to `finops-reviewer` and paste [`subagent-instructions.txt`](subagent-instructions.txt) in **Instructions**. Do not use *Refine with AI* or *View AI suggestions*.

- **Description:** optional. It tells the main agent when to hand work to this specialist; you can leave it empty, because this guide calls the specialist with `/agent`. If you fill it in, use the handoff description that the deploy script of Option B sets through the API:

```text
Read-only Azure FinOps reviewer: monthly cost review of the whole environment with trend, where the money goes, cost per project, unusual days and jumps, budgets and forecast, savings (Advisor, idle and orphaned resources, commitments), allocation readiness and prioritised actions.
```

![Create a custom agent: name, description and instructions](images/newui-agent.png)

**1** *Custom agent name* · **2** *Description*, optional, left empty · **3** *Instructions* · **4** *Choose skills* (*Choose tools* is just below it).

**⑬** In **Choose skills**, filter `azure-finops-review`, tick only that skill (it appears under the *User* group) and select **Close panel**.

![Choose skills: only azure-finops-review](images/newui-agent-skills.png)

**1** filter · **2** tick only `azure-finops-review` · **3** *Close panel*.

**⑭** In **Choose tools**, search `generate-azure-finops-review`, expand **PythonFunctionTool**, tick only that tool and select **Close panel**.

![Choose tools: only generate-azure-finops-review](images/newui-agent-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `generate-azure-finops-review` · **4** *Close panel*.

**⑮** Check the two chips and select **Create**. Choosing a skill and a tool here replaces the global defaults that the subagent would otherwise inherit.

![Create a custom agent ready: skill and tool chips](images/newui-agent-chips.png)

**1** skill chip · **2** tool chip · **3** *Create*.

After saving, the three objects are listed in **Agent Canvas → Table view**: the subagent in the **Agents** card (**Custom agents**, formerly *Sub Agents*), the skill and the tool in the **Tools & skills** card (**Skills** and **Python tools**).

### Option B - By script (2 minutes)

This option needs `az login` with a user that has **SRE Agent Administrator** (or **SRE Agent Author** + **SRE Agent Standard User**) on the agent. The script reads the files of this folder and writes your Client ID and subscriptions into the code, so step 4 is not needed. It creates or updates the components idempotently.

```bash
# 1) Dry run: validates the configuration without touching anything
python deploy/deploy-sre-agent-components.py --endpoint https://<your-agent>.azuresre.ai \
    --agent-client-id <client-id> --subscription-id <subscription-1> --subscription-id <subscription-2> \
    --schedule --dry-run

# 2) Real deployment of tool + skill + subagent + monthly task
python deploy/deploy-sre-agent-components.py --endpoint https://<your-agent>.azuresre.ai \
    --agent-client-id <client-id> --subscription-id <subscription-1> --subscription-id <subscription-2> \
    --schedule
```

| Argument | Required | Meaning |
|---|---|---|
| `--endpoint` | Yes | Agent endpoint (`https://<your-agent>.azuresre.ai`, from the agent **Overview**) |
| `--agent-client-id` | Yes | Client ID of the agent managed identity |
| `--subscription-id` | This or `--management-group-id` | Subscriptions to review; repeat it or separate with commas |
| `--management-group-id` | This or `--subscription-id` | Review a Management Group instead |
| `--client-name` | No | Organization name shown in the report |
| `--project-tag` | No | The tag that names your projects (`PROJECT_TAG_KEYS`), for example `Project`; repeat it or separate with commas. Without it the tool detects the tag |
| `--schedule` | No | Also creates the monthly scheduled task (step 7) |
| `--dry-run` | No | Validates everything without calling the API |

The output shows `1/4 Python tool`, `2/4 Skill`, `3/4 Subagent` and `4/4 Scheduled task`.

## Step 6 - First run and the report

**⑯** Open **New chat**, type `/agent` and pick **finops-reviewer** (typing `@` no longer opens a picker). The chip **Agent: finops-reviewer** appears next to **+**. Then send:

```text
Run the monthly Azure FinOps review and give me the report.
```

![/agent: pick finops-reviewer](images/newui-chat-pick.png)

**1** `/agent` + the subagent name · **2** pick `finops-reviewer`.

![Agent: finops-reviewer chip and the prompt, ready to send](images/newui-chat-ready.png)

**1** the **Agent: finops-reviewer** chip · **2** the prompt · **3** send.

**⑰** About a minute later the agent answers with the five files first. Click to download them.

![Agent answer with the download links](images/17-chat-result-downloads.png)

Then come the verdict, the key numbers, the top actions with their estimated monthly saving, and the coverage.

![The agent's top actions with their monthly saving](images/17b-chat-result-answer.png)

It also gives the cost per project, says which tag identified the projects and whether it was detected or configured, and asks you to confirm it.

![The agent's cost per project and the tag it detected](images/17c-chat-result-projects.png)

*These three answers come from an earlier run; today's portal labels may differ. Identifiers are redacted in these screenshots. The full pseudonymized answer is in [`sample-run/agent-answer.md`](sample-run/agent-answer.md).*

For follow-up questions the agent calls the tool with `operation=query` and the matching view, without generating files. For example: *"Why did the cost go up?"*, *"Are we within budget?"*, *"Where can we save?"*, *"How much does each project cost?"*, *"What can the E-commerce web project save?"*. If your projects use a tag the tool did not pick, say so (*"our projects are in the tag Proyecto"*) and the agent runs the review again with that tag. See [Copy-ready prompts](#copy-ready-prompts).

### Reading the report

The HTML is a single offline file (inline CSS, no external requests, locked down by a Content Security Policy). It opens in any browser and can be attached to the monthly cost review. The **Print / PDF** button prints it on A4 with the report colours, every hidden row expanded and a footer with the title, date and page numbers.

**Overview.** The top of the report shows:
- the headline in one sentence: last month's cost and change, the forecast for this month against the budget, and the savings found;
- a verdict card: *Action required* (a budget is over or forecast over, or a high finding), *Review recommended* (medium findings), *On track*, or *Incomplete data* when no cost could be read, with the money-first reasons behind it;
- the scope, the cost metric and currency, the review month, when the report was generated and the coverage;
- the findings by severity;
- six KPIs: last month's cost, month to date, forecast against the budget, savings identified, cost not fully tagged and anomalies;
- the section bar with the **Project** filter on its left.

![Report overview](images/20-report-overview.png)

**What to do this month.** Up to eight actions, biggest savings and risks first. Each one has its evidence, the action in one sentence, where it is (resource group, subscription) with a portal link, and the estimated monthly saving.

![What to do this month](images/21-report-actions.png)

**Trend.** The monthly cost of the last 6 full months plus this month (with the forecast as an outlined bar), and the daily cost of the last 60 days with the typical day (dashed line), the unusual days in colour and the days that are still settling hatched. In the lab, June to August show *no cost* because the subscription had no cost records in those months.

![Trend: monthly and daily cost](images/22-report-trend.png)

**Where the money goes.** The review month by service, resource group, region and subscription, each with its share and its change on the month before, and the ten most expensive resources with a portal link.

![Where the money goes](images/23-report-breakdown.png)

**Cost by project.** Every project with the cost of the review month and the month before, the change, its share, this month so far, its estimated savings and its findings, plus a total row. Underneath: the share of the cost by project and **How projects are identified**, with the tag used, why it was chosen, the share of the cost allocated at each step (resource tag, resource group tag, managed group, cost records, rules, unallocated) and the other tags that could name the project, with their coverage.

![Cost by project and how projects are identified](images/31-report-projects.png)

**Project filter.** Choose a project in the **Project** menu of the section bar, or click its name in the table. The actions, *Where the money goes*, the savings and the findings register then show that project only, a banner says what is filtered, and the sections that stay whole-environment (trend, what changed, budgets, allocation, coverage) are marked. **Print / PDF** prints the current selection with that banner. **Show all projects** goes back.

![The report filtered by one project](images/32-report-project-filter.png)

**What changed.** Unusual days with their drivers, the month-to-date pace against the same days of the previous month, month-over-month jumps of services and resource groups, and services or resource groups with cost for the first time.

![What changed](images/24-report-what-changed.png)

**Budgets and forecast.** Every budget of the reviewed scopes with its amount, spend, Azure's forecast, status and alert thresholds, and the subscriptions that have no budget with a suggested amount (110 % of this month's forecast, rounded up).

![Budgets and forecast](images/25-report-budgets.png)

**Savings.** The monthly total without double counting, split into commitments, Advisor recommendations and idle or orphaned resources. Then the commitment coverage of eligible compute and Advisor's commitment options (reservations and savings plans are alternatives, so only the best counts), the idle and orphaned resources with what they cost last month, and Advisor's other cost recommendations.

![Savings](images/26-report-savings.png)

**Allocation readiness.** The share of the review month's cost that carries each allocation tag, and the resource groups with the most untagged cost.

![Allocation readiness](images/27-report-allocation.png)

**Findings register.** Every finding of the review in one table with search, filters by severity and category, sortable columns (also with the keyboard), a visible row count and an **Export CSV** button that downloads exactly the rows you filtered.

![Findings register](images/28-report-register.png)

**Coverage, sources and method.** Per-source status, records and seconds, the number of requests and throttling waits, the method behind every number, what is not covered, and links to the Microsoft Learn documentation. A source that could not be read is shown as a blind spot, never as a zero.

![Coverage, sources and method](images/29-report-coverage.png)

The report is responsive, so it can be read on a phone: the tables become cards and the section bar scrolls sideways.

<img src="images/30-report-mobile.png" alt="Report on a mobile phone" width="320">

The other four files:
- The **findings CSV** has one row per finding (severity, category, title, evidence, action, scope, project, monthly saving, resource ID, portal link).
- The **cost-by-resource CSV** has one row per resource with the cost of the review month and the month before, the change, the type, the resource group, the subscription, the project and how it was allocated, and the region.
- The **cost-by-project CSV** has one row per project with the cost of the review month and the month before, the change, the share, this month so far, the savings, the findings, the number of resources and resource groups, the top services and resource groups, and the tag used.
- The **JSON snapshot** has the full result, for automation, Power BI or a comparison with the previous month.

CSV cells are protected against formula injection.

## Step 7 - Schedule the monthly review

**⑱** Open **Automation** (left menu) → **Create ▾** → **Scheduled task** (the other options are *HTTP trigger* and *Connector trigger*).

![Automation → Create ▾ → Scheduled task](images/newui-task-menu.png)

**1** Automation · **2** Create ▾ · **3** **Scheduled task**.

**⑲** Fill in the form:

| Field | Value |
|---|---|
| Task name | `Azure FinOps - Monthly cost review` |
| Response subagent | `finops-reviewer` |
| Task details | The monthly prompt below |
| Frequency | **Monthly**, **Day of month** `3`, **Time of day** for **07:00 UTC**. The time list uses your browser time zone: 08:00 in Madrid in winter, 09:00 in summer. Or choose **Custom cron** and type `0 7 3 * *` in **Cron expression (UTC)** |
| Start on, Repeat until, Model tier, Set a run limit | Leave the defaults (today, no end date, *General Purpose*, no limit) |
| Message grouping for updates | **Use same chat thread** (the default; every month in one thread shows the history) |
| Agent autonomy level | **Autonomous (Default)**: the agent only reads, there is nothing to approve |

```text
@finops-reviewer Run the monthly Azure FinOps review (operation=report). Give me the links to the HTML report, the JSON snapshot and the three CSV files first, then the verdict, the headline numbers, the cost per project and which tag identifies the projects, the prioritised actions with their estimated monthly savings, the budgets at risk, the unusual days and jumps, the allocation readiness and the coverage.
```

![Create scheduled task filled in](images/newui-task.png)

**1** *Task name* · **2** *Response subagent* · **3** *Task details* · **4** *Frequency* = *Monthly* · **5** *Day of month* `3` · **6** *Time of day* `8:00` in the browser time zone (GMT+1) = 07:00 UTC · **7** *Message grouping for updates* = *Use same chat thread* · **8** *Create task*.

Select **Create task**. Why the 3rd: the cost of a day keeps changing in Cost Management for one to three days, so on the 1st the last days of the month are still incomplete.

---

## Choosing the cadence: monthly, weekly or daily

This guide schedules the review **monthly** because that is the classic FinOps cycle and it keeps the cost of the lab low. For customers we recommend a **higher cadence**:

| Cadence | Cron (UTC) | What it gives you | Trade-off |
|---|---|---|---|
| **Monthly** (this guide) | `0 7 3 * *` | The authoritative review of the closed month, for finance and the monthly cost meeting | An overrun that starts on the 5th is visible on the 3rd of the next month |
| **Weekly** (recommended for customers) | `0 7 * * 1` (Mondays) | The same report every Monday: month to date, forecast against the budget, new idle resources and jumps while you can still act this month | 4-5 runs a month instead of 1: more agent runs and Cost Management queries (4 per subscription each time) |
| **Daily** (anomaly alerts) | `0 7 * * *` with the prompt `@finops-reviewer Run operation=query view=anomalies and tell me only about unusual days of this month, with their drivers.` | Early warning of a spike two days after it happens (the time Cost Management needs to settle the day) | About 30 runs a month; the daily answer is only as fresh as Cost Management's data; keep the full report weekly or monthly |

Each run reads Cost Management with 4 queries per subscription, plus 4 Azure Resource Graph queries, the budgets and the tag keys: the queries themselves are free, but every run is an agent conversation that consumes Azure SRE Agent usage, and Cost Management throttles frequent queries on the same scope. A weekly report plus a daily `anomalies` query is a good balance for most customers. Cost Management's own [anomaly alerts](https://learn.microsoft.com/azure/cost-management-billing/understand/analyze-unexpected-charges) are a free complement for subscription-level spikes.

## How the numbers are calculated

The analysis is deterministic and explainable; every rule is covered by unit tests.

| Topic | Rule |
|---|---|
| Cost metric | `AmortizedCost` by default: reservations and savings plans are spread over the days they cover. Months are calendar months in UTC, in the billing currency. Subscriptions billed in another currency are left out of the totals and listed in the coverage |
| Settled days | Cost Management needs up to 2 days to settle a day; the forecast and the unusual-day checks only use days up to *today − 2* |
| Forecast | Cost of the month so far + the average of the last 7 settled days × the days left. Budget status uses Azure's own budget forecast |
| Budget status | *Over budget* (spend ≥ 100 %, critical), *Forecast over* (Azure forecast ≥ 100 %, high), *At risk* (spend ≥ 80 % or forecast ≥ 90 %, medium) |
| Unusual day | More than 25 % above the median of the previous 14 days, at least `ANOMALY_MIN_DAILY_DELTA` higher, and at least 20 % above the same weekday a week before. The drivers are the services that grew most against their own median |
| Month-over-month jump | A service or resource group that grew at least 20 % and `MOM_MIN_DELTA` from the previous month. *New*: cost this month and none in the three months before |
| Idle and orphaned resources | Found in Azure Resource Graph; the saving is what the resource cost in the review month (for a deallocated VM, its disks). Disaster-recovery replica disks are not listed as unattached |
| Advisor | Advisor's monthly estimate, or the resource's cost last month when Advisor gives none. If Advisor and the idle checks flag the same resource, it counts once (the larger saving) and the row says *Advisor agrees* |
| Commitments | Advisor's reservation and savings plan options are alternatives: per subscription only the best 1-year option counts. Coverage = cost on reservations or savings plans / commitment-eligible compute |
| Allocation | Cost of the review month by resource, joined with the resource's tags in Azure Resource Graph today; resource group and subscription tags count when `TAG_INHERITANCE = True`. Cost not linked to a resource counts as untagged |
| Projects | The tag from `PROJECT_TAG_KEYS`, or the best candidate by name, cost covered and number of values. Each resource takes the first match: resource tag, resource group tag (or the tag of the resource that manages a managed group), subscription tag, cost-record tag, `PROJECT_RG_RULES`, otherwise *Unallocated*. Today's tags apply to every month. Savings belong to the project of their resource; jumps of a resource group to the project with most of its cost; budgets, commitments and unusual days stay whole-environment |
| Actions | Findings of medium severity or higher, or with a saving, ranked by severity and saving; the first 8 (also per project) |

## Validation checklist

- [ ] The agent identity has **Reader** on every subscription to review (or on the Management Group).
- [ ] Lines 36-37 of the tool code have the real Client ID and subscriptions.
- [ ] The tool test with `operation=query`, `view=summary` returns `status: ok` and complete coverage.
- [ ] The skill has only the `generate-azure-finops-review` tool.
- [ ] The subagent has only that skill and that tool.
- [ ] The chat run returns the five links and the coverage is **ok** (or partial with a clear reason).
- [ ] *Cost by project* uses the tag your teams use for projects; if not, set `PROJECT_TAG_KEYS` (line 44) or `--project-tag`.
- [ ] The monthly scheduled task exists (day 3, 07:00 UTC), uses the same chat thread and is enabled.
- [ ] `ALLOCATION_TAGS` lists your real chargeback tags, and the thresholds of lines 46-47 fit the size of your bill.
- [ ] After the first month, review the actions with the cost owners and add sandboxes or disaster-recovery resource groups to `EXCLUDED_RESOURCE_GROUPS`.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `configuration_required` | Placeholders not replaced | Step 4, or use Option B |
| A subscription shows `denied` | The identity has no Reader on it | Step 3. The report lists it as a blind spot, never as zero cost |
| Cost sources `error` with HTTP 429 | Cost Management throttling: a few queries per minute per scope, shared with other tools and users | The tool waits for `Retry-After` and retries; if the budget of 420 s runs out, it reports partial coverage. Run it again later, or schedule it at a quiet hour |
| The **Test playground** stops with HTTP 504 after about 100 seconds | The playground ends a test at about 100 seconds, and the review can take longer, for example while it waits for Cost Management throttling. In the lab, the first test after the [one-command deployment](#deploy-everything-with-one-command-iac) stopped there and the next one answered in 67 seconds | Select **Test** again. The chat and the scheduled task use the tool timeout (600 s) |
| No costs at all on an Enterprise Agreement | *AO view charges* is off in the enrollment | Ask the enterprise administrator to enable it |
| Budget forecast empty | The budget is new or Azure has not computed the forecast yet | Expected; the report shows the tool's own forecast |
| A subscription is missing from the totals | It is billed in another currency | Expected; it is listed in the coverage. Review it separately |
| Advisor shows nothing | Advisor has no cost recommendations for these subscriptions, or they are being refreshed | Expected; Advisor refreshes its recommendations periodically |
| 100 % untagged | `ALLOCATION_TAGS` does not match your tag names | Set your own tags in line 42 |
| Every project is *Unallocated*, or the finding *No project tag found* | No tag name looks like a project, application, cost center or team | Set `PROJECT_TAG_KEYS` (line 44) to your tag, or map resource groups with `PROJECT_RG_RULES` (line 45) |
| The wrong tag was picked for the projects | Another tag covers more cost or has a better name | Set `PROJECT_TAG_KEYS`, or ask the agent to use your tag (`project_tag`) for one run |
| A project's past months look low | Resources deleted before the review have no tag in Azure Resource Graph | Expected; the cost-record tag step catches them when Cost Management recorded the tag; tag inheritance in Cost Management helps |
| HTTP 401/403 in the deploy script | Your user lacks the SRE Agent roles | Assign **SRE Agent Administrator** (or **SRE Agent Author** + **SRE Agent Standard User**) on the agent; Azure Owner does not replace them |
| The agent rewrites the report or does not show links | Subagent without the skill, or other tools selected | Check steps ⑬-⑭: only that skill and that tool |

## Security and limits

- **Read only by design.** The code has a fixed allowlist:
  - `POST` only to the Azure Resource Graph query endpoint and to the Cost Management query endpoint of each configured subscription;
  - `GET` only to the Consumption budgets of the configured subscriptions and Management Group, and to the Consumption tag keys of the configured subscriptions.

  With Reader it cannot create, modify or delete anything (budgets, tags, resources, reservations, savings plans), and the instructions forbid it even if a user asks.
- **No added Azure cost.** No exports, storage accounts, Log Analytics workspaces or other resources. The API calls are free.
- **No secrets.** Tokens come from the agent managed identity at run time and are never printed or stored. The tool works with the Azure SRE Agent identity sidecar tokens.
- **Estimates, not commitments.** Savings are monthly estimates. Reservations and savings plans are financial decisions for the finance team; the report presents Advisor's options and never recommends buying both.
- **Scope.** The configured subscriptions or Management Group (up to 25 subscriptions). It does **not** cover:
  - reservation and savings plan utilization (tenant-level reader roles);
  - Marketplace invoices outside Cost Management, and credits or refunds at billing-account level;
  - usage inside resources (idle databases, oversized clusters) beyond what Azure Advisor reports.
- **Data handling.** The files contain costs, resource names and IDs. Treat them as internal confidential data.
- **Screenshots** in this guide come from a Microsoft lab tenant; subscriptions, resource names and identifiers are pseudonymized or redacted. The portal screenshots of steps 5-7 show the portal on 9 December 2026 (the CONFIGURE-lines view on 16 November 2026) and were taken without saving anything; the chat answers come from an earlier run.

## Copy-ready prompts

In the chat, select the subagent first (**New chat** → `/agent` → `finops-reviewer`) and paste the prompt without the leading `@finops-reviewer`. In a scheduled task, paste it as it is: the **Response subagent** field selects the subagent.

| Goal | Prompt |
|---|---|
| Monthly review | `@finops-reviewer Run the monthly Azure FinOps review and give me the report.` |
| What to do first | `@finops-reviewer What should we do first this month to reduce the Azure bill?` |
| Why it went up | `@finops-reviewer Why did our Azure cost go up last month?` |
| Unusual days | `@finops-reviewer Were there any unusual cost days this month?` |
| Budgets | `@finops-reviewer Are we within budget this month, and which subscriptions have no budget?` |
| Savings | `@finops-reviewer Where can we save, and how much a month?` |
| Idle resources | `@finops-reviewer List the idle and orphaned resources and what they cost.` |
| Top resources | `@finops-reviewer What are our most expensive resources and how did they change?` |
| Allocation | `@finops-reviewer How much of our cost is untagged, and which resource groups should we tag first?` |
| Projects | `@finops-reviewer How much does each project cost, and which tag did you use?` |
| One project | `@finops-reviewer What can the E-commerce web project save, and what should it do first?` |
| Our project tag | `@finops-reviewer Our projects are in the tag Proyecto. Run the review with that tag.` |
| Coverage | `@finops-reviewer Is the cost data of this review complete?` |
| Demo | `@finops-reviewer Run a self-test of the FinOps review.` |
| Castellano | `@finops-reviewer ¿Cuánto costó Azure el mes pasado, por qué cambió y qué deberíamos hacer primero?` |

## References

- [Cost Management Query API](https://learn.microsoft.com/rest/api/cost-management/query/usage)
- [Cost Management automation and rate limits](https://learn.microsoft.com/azure/cost-management-billing/costs/manage-automation)
- [Consumption Budgets API](https://learn.microsoft.com/rest/api/consumption/budgets/list)
- [Azure Advisor cost recommendations](https://learn.microsoft.com/azure/advisor/advisor-cost-recommendations)
- [Azure Resource Graph](https://learn.microsoft.com/azure/governance/resource-graph/overview)
- [Tag inheritance in Cost Management](https://learn.microsoft.com/azure/cost-management-billing/costs/enable-tag-inheritance)
- [Use tags to organize your Azure resources](https://learn.microsoft.com/azure/azure-resource-manager/management/tag-resources)
- [Identify anomalies and unexpected changes in cost](https://learn.microsoft.com/azure/cost-management-billing/understand/analyze-unexpected-charges)
- [FinOps Framework](https://www.finops.org/framework/) (FinOps Foundation)
- [FinOps SRE Agent pack](https://github.com/dmauser/finops-sre-agent-pack) (community): a broader set of FinOps skills and scheduled tasks for Azure SRE Agent; this case condenses its core ideas into one monthly review
- [Azure SRE Agent overview](https://learn.microsoft.com/azure/sre-agent/overview)
