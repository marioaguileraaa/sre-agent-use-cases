# Case 15 - Monthly Azure FinOps review

> **Azure SRE Agent** · Read-only Python tool · Runtime skill · Restricted subagent · Monthly task (`0 7 3 * *`) & on-demand chat questions · Cost Management Query API + budgets + cost alerts + Azure Policy + Azure Advisor + Azure Resource Graph + Activity Log (Reader only) · Zero secrets · No added Azure cost · Offline HTML with a project filter, JSON and three CSVs, and the same report in the portal

**"What did Azure cost us last month, why did it change and who changed it? Which budgets need action today, and who must act? What can we save, what stops the next surprise, how much of the bill can we charge back, and what should we do first?"** That is the classic monthly FinOps review. In most organizations someone builds it by hand, in Cost Management views and spreadsheets, a week after the month closes, and it covers half of those questions.

A restricted SRE Agent subagent builds the whole review every month, on the 3rd, when the previous month's costs have settled. It reads Cost Management, the budgets and their alerts, Azure Policy, Azure Advisor, Azure Resource Graph and the Activity Log for every configured subscription, and writes **one complete report**: verdict, a prioritised action list with the owner and the estimated monthly saving of each action, **budget control** (the threshold each budget crossed, who should act, what is expected and what drives the cost), trend, where the money goes, **cost per project**, **AI spend by model**, what changed and its **likely cause**, savings without double counting, **cost guardrails** in Azure Policy and allocation readiness. Between reviews, it answers *"which budgets need action today?"* in chat.

The agent **never changes anything**. It tells you where the money goes and what to do; a person decides and acts.

![Report overview with simulated data: verdict, headline numbers and findings by severity](images/20-report-overview.png)

*The report with **simulated data** (`self_test`). **[Open the sample report](https://marioaguileraaa.github.io/sre-agent-use-cases/15-azure-finops-monthly-review/sample-report/finops-review-simulated.html)** in your browser: no Azure, no sign-in.*

A real run in a Microsoft lab with version 1.1 (names and identifiers pseudonymized, costs real) found: **October 5,051 USD, up 8.9 %** on September; November heading for **4,847 USD, 129 % of the 3,750 USD budget**; **26 savings opportunities**; the `Project` tag, **detected automatically**, allocates **98.4 % of the cost to 6 projects**. Verdict: **Action required**. [All its results](#2-what-it-solves-and-business-value).

> **New in version 2 (December 2026):** the sections **Budget control** and **Cost guardrails**, with two quick chat views, `alerts` and `guardrails`. Only Advisor's open recommendations count, with commitments at 1 year, and the agent answers on one screen. **Version 2.2** adds the [likely cause](#why-a-cost-rose) of each cost rise, the [owner](#who-answers-for-each-action) of each action, the [AI spend](#ai-spend-and-the-cost-of-this-agent) by model, what the agent itself costs and the [report in the portal](#the-report-in-the-portal). No new permission: Reader already covers everything. **Versions 2.2.1 and 2.2.3** correct the likely cause: when Azure does not let the review read the cost by resource of a day, or a rise is spread over several resources or services, it names no change and nobody, and the answer says what was not read. **Version 2.2.2** corrects the idle resources: a VM that was off when the review ran, such as one that stops every evening, counts only if it had [no compute cost](#idle-and-orphaned-resources). **Version 2.2.4** answers from the first minutes of a new agent, before its Python packages are ready. If you have an earlier version, run the [one-command deployment](#deploy-everything-with-one-command-iac) again, or paste the new tool, skill and instructions.

## Contents

- [Deploy everything with one command (IaC)](#deploy-everything-with-one-command-iac)

1. [The problem and the short answer](#1-the-problem-and-the-short-answer)
2. [What it solves and business value](#2-what-it-solves-and-business-value)
3. [How it works](#3-how-it-works) · [Budget control](#budget-control) · [Cost guardrails](#cost-guardrails) · [Why a cost rose](#why-a-cost-rose) · [Who answers for each action](#who-answers-for-each-action) · [AI spend](#ai-spend-and-the-cost-of-this-agent) · [The report in the portal](#the-report-in-the-portal) · [This case and the official azure-finops plugin](#this-case-and-the-official-azure-finops-plugin)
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

**The easiest way:** run [`./Install.ps1`](../Install.ps1) in the root of the repository. It asks a few questions and
installs this case, alone or with others, in a new agent or in the one you have ([details](../shared/iac/README.md)).
The script of this section asks no questions, for automation.

Same tenant. One PowerShell script creates the Azure SRE Agent and sets it up for this case, instead of steps 1 to 5
and step 7 below.

| What | Created by |
|---|---|
| Resource group, Log Analytics, Application Insights, the Azure SRE Agent and its user-assigned managed identity (outbound access in **Limited** mode), and SRE Agent Administrator for you | [`shared/iac/agent.bicep`](../shared/iac/agent.bicep) |
| **Reader** for the identity on the subscriptions it reviews, or on the management group | [`iac/deploy.ps1`](iac/deploy.ps1). To assign it by hand, see [step 3](#step-3---grant-the-read-only-permissions) |
| The tool `generate-azure-finops-review` with the identity's client ID and your subscriptions (or management group), the skill `azure-finops-review`, the subagent `finops-reviewer` (also with the built-in tools that save the report in the portal), and the monthly task `Azure FinOps - Monthly cost review` (`0 7 3 * *` UTC) | [`iac/case.json`](iac/case.json), through the agent API |

**You need:** Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI 2.60 or later; **Owner** or **User
Access Administrator** on the subscriptions to review (or on the management group); and a region where Azure SRE
Agent is available.

**In Cloud Shell**, the script asks you to sign in once more with a code. Some organizations block this; if yours does,
run the script from PowerShell 7 on your computer ([details](../shared/iac/README.md#azure-cloud-shell)).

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

When it finishes, open **New chat**, type `/agent`, pick `finops-reviewer` and ask *Run the monthly Azure FinOps review
and give me the report.* There is no need to wait for the Python packages of a new agent. In its first minutes, it can
cancel a long run once while it prepares them. If that happens, or if the answer says that something could not be read, ask
again in 5 minutes. It is safe to run the script again; it prints the commands that remove everything it created.

Checked on 22 December 2026 in a lab with version 2.0, on a new agent: deployed in **4 min 24 s**, with its Python
environment ready about 3 minutes later. In the chat, `finops-reviewer` delivered the report, its data files and the
answer with live data and coverage `ok`, for about 3 [AAU](https://learn.microsoft.com/azure/sre-agent/pricing-billing).
The report took 136 seconds, and the budget and guardrail views together 47 seconds. The month's cost matched Cost
Management to the cent. In Azure Cloud Shell, `-WhatIf` showed the whole plan. Updating an agent to version
2.1 took 2 min 53 s, and to version 2.2, 2 min 14 s, with the same role.

On the same day, version 2.2 answered the whole review with live data in 129 to 222 seconds. The first review created the
report in the portal, and the next two updated that same report. For an unusual day, it named the resource behind it, and the
cost by resource matched the cost of the service to the cent. **Not checked with live data yet:** the names of real AI models,
which that subscription does not use; and the exclusions of Azure Advisor's configuration, which it does not have.

On 23 December 2026, version 2.2.4 was deployed on a new agent in 4 min 22 s, with Microsoft Graph not available to Azure CLI.
The first review, sent at that moment, was cancelled once while the agent prepared Python. The agent repeated it by itself
and delivered the report 6 minutes after the deployment. With only the identity endpoint, without the package, the budget
view gave the same answer with live data.

---

## 1. The problem and the short answer

Azure Cost Management has every number you need, but a monthly review is not one view, it is a dozen:

- **Spread out.** Cost by service, by resource group, by subscription, the daily trend, the budgets, Advisor's cost recommendations and the idle resources live in different blades and APIs. Commitment coverage and tag coverage need their own analysis.
- **Late.** Costs settle 1-3 days after each day ends. A review prepared by hand usually lands in the second or third week of the month, when this month's overrun has already happened.
- **Alerts without an owner.** A budget email says that 80 % is spent. It does not say who must act, what is expected or which resources drive the cost. Many budgets have one alert, sent to one person, or none.
- **Nothing prevents the next surprise.** A GPU machine or a premium service appears on the bill weeks after somebody created it, because no policy asked first.
- **Hard to explain.** "Cost went up 9 %" starts the conversation; finance wants to know which services, which resource groups, which days and whether it was planned.
- **Savings counted twice.** Advisor's reservation and savings plan options are alternatives; an idle disk can appear both in Advisor and in a script. Adding everything inflates the number and erodes trust.
- **Chargeback blocked by tags.** If resources do not carry the cost-center and owner tags, showback and chargeback stop at the subscription level.
- **No project view.** Teams ask *"what does my project cost?"*, but a project is a tag, its name changes from one organization to the next (`Project`, `Proyecto`, `App`, `CostCenter`...) and it often sits on the resource group, not on the resource. The answer needs exports and pivot tables.

**The short answer:** the subagent produces the review on the 3rd of every month in one offline HTML file (plus a JSON snapshot and three CSV files), with the numbers already reconciled: last full month and its change, month to date, forecast against the budget, the budgets that need action and who should act, the drivers of every change, the cost of every project, savings without double counting, the policies that prevent new cost, allocation readiness and a short list of actions. Questions in the chat ("which budgets need action?", "why did it go up?", "where can we save?") are answered with the same rules.

## 2. What it solves and business value

| Without this use case | With this use case |
|---|---|
| A manual review, built in Cost Management views and spreadsheets, weeks after the month closes | The review on the 3rd of every month, in the same chat thread, with a one-line verdict |
| "Cost went up" without the why | The change by subscription, resource group, service, region and resource, plus unusual days and month-over-month jumps with the resource behind them and what changed just before: created, started, resized or scaled, when and by whom |
| Actions that nobody picks up | The owner of each action, from the tags you already have, and the tag it comes from |
| One line called *Foundry Models* on the bill | The AI spend by model and by resource, with its change on the month before |
| Overruns discovered on the invoice | Month to date and forecast against every budget, and the subscriptions with no monthly budget (with a suggested amount) |
| A budget email that nobody owns | The highest threshold each budget crossed, who should act, what is expected, the automation a person could approve and the resources that drive the cost |
| Budgets with one alert, or none | Which of the five recommended alerts each budget has, and who each one notifies |
| Expensive resources discovered on the bill | The state of eight Azure Policy guardrails and of the cost tag policies: where they apply, what does not comply and the next step |
| Savings scattered across Advisor, scripts and spreadsheets, sometimes counted twice | One savings figure per month: Advisor, idle and orphaned resources and commitments, each resource and each commitment option counted once |
| Commitments bought on intuition | The share of commitment-eligible compute that runs on reservations or savings plans, and Advisor's best option, presented as a finance decision |
| Chargeback blocked by missing tags | The share of the cost without the allocation tags, and the resource groups to tag first |
| Cost by subscription or resource group, while the teams think in projects | The cost of every project, from the project tag the tool detects (or the one you set), with a project filter that narrows the actions, the breakdown, the savings and the findings to one project |
| A list of 200 findings nobody reads | A prioritised list of up to 8 actions with the estimated monthly saving, and a searchable register for the rest |

**Business value**

- **Fewer surprises at month end.** The forecast against the budget is visible on the 3rd (and every working day with the [daily budget check](#choosing-the-cadence-monthly-weekly-or-daily)), not when the invoice arrives.
- **A budget alert becomes a decision.** Each threshold has an owner and a next step. A forecast alert informs, an actual-cost alert decides, and production is never stopped.
- **Savings you can act on.** Each saving has an owner, a place (resource group, subscription), a portal link and an action. In the lab run, the disks of 20 deallocated VMs, 2 unattached disks and an unused public IP added up to **96 USD a month**, before any commitment.
- **Explainable numbers.** Unusual days and jumps use simple statistics (median, same weekday a week before, minimum amounts), so finance and engineering can check them in Cost Management.
- **Showback per project.** Each project sees its cost, its change, this month so far, its savings and its actions, from the tags it already has. The report says which tag it used and why, so the customer can confirm it or name another one.
- **Chargeback readiness.** The allocation section measures the share of the cost that carries the tags you use to charge back (configurable) and lists the resource groups to fix first. It complements [case 11 - Fabric FinOps chargeback](../11-fabric-finops-chargeback/).
- **Governance.** Every subscription with no visible monthly budget is a finding with a suggested amount, and so are the missing alerts, the guardrails that are not assigned and the cost tags that no policy requires.
- **No new cost and no new risk.** The tool only reads, with **Reader**. It creates no exports, storage accounts or Log Analytics workspaces, and it cannot change budgets, alerts, policies, tags, resources or commitments, even if asked.
- **Audit trail.** A dated HTML report, JSON snapshot and three CSV files every month support cost governance reviews and FinOps maturity assessments.

**Suggested 90-day pilot KPIs**

| KPI | How to measure it |
|---|---|
| Savings identified vs. realized | `savings.total` in the snapshot each month, and the actions closed by the owners |
| Budget coverage | Subscriptions with a monthly budget for the whole subscription / reviewed subscriptions (target: 100 %) |
| Budgets with the five recommended alerts | `budget_control.incomplete` in the snapshot (target: 0) |
| Cost guardrails in place | `guardrails.summary.assigned` and `enforced` (target: every one that applies to you, first in Audit and then in Deny) |
| Forecast accuracy | Forecast on the 3rd vs. the real month-end cost (next month's report) |
| Allocation readiness | `allocation.untagged_pct` (target: below 10 %) |
| Cost allocated to a project | `projects.allocated_pct` (target: above 90 %) |
| Commitment coverage | `commitment.coverage_pct` of commitment-eligible compute |
| Time to prepare the monthly review | Hours before vs. minutes after |

**Real results of the lab run** (Microsoft lab, 1 subscription, version 1.1, run on 12 November 2026 for October; names pseudonymized, costs real). That version had no Budget control or Cost guardrails yet:

| Metric | Value |
|---|---|
| October cost | **5,051.32 USD**, +8.9 % on September (4,639.02 USD) |
| November to date (12 Nov) | 1,870.80 USD, the same pace as the first 10 days of October |
| November forecast | 4,846.51 USD, **129 % of the 3,750 USD budget** (Azure's own budget forecast: 4,784.60 USD) |
| Savings identified | **304.78 USD a month**: commitments 200.00 (170.00 at 1 year and 30.00 that Advisor only offers at 3 years; since version 2.1 the total leaves those out), Advisor 8.98, idle and orphaned resources 95.80 (20 deallocated VMs whose disks keep billing, 2 unattached disks, 1 unassociated public IP) |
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

To see everything version 2.2 writes, use [`sample-report/`](sample-report/): the same five files with **simulated data** for three invented subscriptions ([open the HTML](https://marioaguileraaa.github.io/sre-agent-use-cases/15-azure-finops-monthly-review/sample-report/finops-review-simulated.html)).

## 3. How it works

```mermaid
flowchart LR
    S[Scheduled task<br/>monthly, day 3, 07:00 UTC] --> A
    U[Cost owner in chat<br/>/agent finops-reviewer] --> A
    A[Subagent<br/>finops-reviewer] -->|skill rules| K[Skill<br/>azure-finops-review]
    A -->|"report or query"| T[Python tool<br/>generate-azure-finops-review]
    T -->|"Reader: 3 queries per subscription<br/>+ 1 for the project tag, + 1 for AI spend<br/>+ up to 2 per budget that needs action<br/>+ 1 per unusual day"| CM[Cost Management<br/>Query API]
    T -->|"Reader"| B[Budgets, cost alerts<br/>and tag keys]
    T -->|"Reader: 9 or 10 queries"| ARG[Azure Resource Graph<br/>resource groups and tags, idle resources,<br/>Azure Advisor cost recommendations,<br/>Azure Policy, changes of size]
    T -->|"Reader: only the days<br/>before a cost rise"| AL[Activity Log]
    T --> C[Analysis<br/>budgets and next step, trend, breakdown, projects,<br/>unusual days, jumps and their likely cause,<br/>owners, AI spend, savings, guardrails, allocation]
    C --> R[HTML report with a project filter<br/>+ JSON snapshot + findings CSV<br/>+ cost-by-resource CSV + cost-by-project CSV]
    R --> A
    A --> O[Answer on one screen: verdict,<br/>first budget and who acts,<br/>three actions and the links]
    A -->|SaveReport| P[The same report<br/>on the Live Reports page<br/>of the portal]
```

| Component | Name | What it does |
|---|---|---|
| Python tool | `generate-azure-finops-review` | Gets an Azure Resource Manager token with the agent managed identity, reads the sources below, analyses them and writes five files. 5 optional parameters |
| Skill | `azure-finops-review` | Tells the agent which tool call answers which question, how to present the result, and that it must stay read only |
| Subagent | `finops-reviewer` | Dedicated specialist with only that skill and that tool, plus the three built-in tools that keep the report in the portal. No parallel calls |
| Scheduled task | `Azure FinOps - Monthly cost review` | Runs the subagent on the 3rd of every month at 07:00 UTC, when the previous month's costs have settled |

**Sources (all read-only, all with Reader):**

| # | Source | API call | What it adds |
|---|---|---|---|
| 1 | Subscriptions and resource groups | `POST .../providers/Microsoft.ResourceGraph/resources` (`resourcecontainers`) | Names, resource group and subscription tags (tag inheritance, projects), and which groups are managed by another resource (AKS node resource groups) |
| 2 | Resource tags | Azure Resource Graph (`resources` with tags) | Allocation readiness and the project of each resource |
| 3 | Idle and orphaned resources | Azure Resource Graph, one query | Unattached disks and since when, unassociated public IPs, VMs stopped but not deallocated, deallocated VMs, empty App Service plans, orphaned NICs, old snapshots, load balancers without backends, NAT gateways without subnets |
| 4 | Azure Advisor cost recommendations | Azure Resource Graph (`advisorresources`) | Right-sizing, shutdown, reservations and savings plans, with Advisor's monthly estimate |
| 5 | Budgets | `GET .../providers/Microsoft.Consumption/budgets` (subscription and management group) | Amount, spend, Azure's forecast, filter, alert thresholds and who they notify. The list of a subscription includes the budgets of its resource groups |
| 6 | Cost alerts | `GET /subscriptions/{id}/providers/Microsoft.CostManagement/alerts` | The alerts Azure raised and nobody dismissed, with the day they were raised |
| 7 | Azure Policy | Azure Resource Graph (`policyresources`, 3 queries, and 1 on `resources`) | Assignments of the built-in cost and tag policies, also the ones inherited from a management group or inside an initiative; what does not comply; and whether the service a policy protects is in use |
| 8 | Tag keys in the cost records | `GET .../providers/Microsoft.Consumption/tags` | The tag keys that Cost Management records, to detect the project tag (only when `PROJECT_TAG_KEYS` is empty; optional) |
| 9 | Monthly cost | `POST /subscriptions/{id}/providers/Microsoft.CostManagement/query`, monthly, by resource group and service | 6 full months plus the month to date |
| 10 | Daily cost | Same API, daily, by service and pricing model | The last 60 days, unusual days and commitment coverage |
| 11 | Cost by resource | Same API, monthly, by resource, service and region | The month before, the review month and this month: top resources, idle savings, allocation and the cost of each project |
| 12 | Cost behind a budget | Same API, on the subscription or resource group of the budget and with its own filter, by resource and service | What drives the budgets that need action, this period and the same days of last month (the 8 most urgent; optional) |
| 13 | Cost by resource and project tag | Same API, monthly, by resource and the project tag (`TagKey`) | The project tag as the cost records carry it, for resources whose tag is no longer in Azure Resource Graph (optional) |
| 14 | AI cost | Same API, monthly, by resource, meter subcategory and meter, only for the AI services and resource types | The AI spend by model, in the subscriptions that have some (optional) |
| 15 | Cost of an unusual day | Same API, daily, by resource, only for the service that grew | The resource behind each unusual day (5 days at most; optional) |
| 16 | This agent | Azure Resource Graph (`resources` of type `microsoft.app/agents`) | Which agent has the identity of the tool, to show what it costs (optional) |
| 17 | Activity Log | `GET /subscriptions/{id}/providers/Microsoft.Insights/eventtypes/management/values`, for one resource group and a few days | What changed before a cost rose, for up to 5 rises and 45 seconds (optional) |
| 18 | Changes of size | Azure Resource Graph (`resourcechanges`) | The size before and after a change, for the last 14 days (optional) |

Each full review makes **9 Azure Resource Graph queries** (10 when a cost rose in the last 14 days) and, per subscription, **1 budget read, 1 alert read, 1 tag-key read and 4 Cost Management queries** (5 with AI spend), plus up to 2 more for each budget that needs action, 1 for each unusual day it explains (5 at most) and a few Activity Log reads for the causes. Cost Management queries run last and one at a time, because Cost Management has strict per-scope rate limits; the tool waits for `Retry-After` when it is throttled and states it in the coverage. The chat views `alerts`, `guardrails` and `ai` skip everything they do not need, so they answer sooner.

### Budget control

For every budget the review answers four questions: where is it, who must act, what is expected and what drives the cost.

**1. What it covers.** A budget belongs to a management group, a subscription or a resource group, and it can have a filter, for example the tag `CostCenter`. Only a **monthly budget without filter on the whole subscription (or management group)** counts as the budget of that scope. A budget of a resource group, or with a filter, is reviewed too, but it is not added to the total.

**2. The next step.** The highest threshold a budget crossed sets it. Forecast alerts inform, actual-cost alerts decide:

| Threshold crossed | Who acts | What is expected | Automation a person could approve |
|---|---|---|---|
| Actual 50 % | Budget owner | Compare the pace with the plan (it asks for action only when the spend runs more than 10 points ahead of the calendar) | None |
| Forecast 90 % | Budget owner | Check the trend and plan the correction while there is time | A short summary to the owner |
| Actual 80 % | Budget owner and FinOps lead | Review the main cost drivers and agree an action plan | A ticket, after a person reviews it |
| Forecast 110 % | Department head and FinOps | Decide: approve more budget or reduce the spend | A Teams message or an ITSM ticket, after a person reviews it |
| Actual 100 % | Department head and Finance | Escalate formally and agree how the period closes | Only outside production and with an approved runbook: the report names the non-production resources that could be stopped or scaled down. Production is never stopped |

The tool only writes these proposals. It has no code to send a message, open a ticket or stop a resource. The roles are this case's suggestion; to use your own, change the `pb_...` texts in the tool.

**3. The alerts.** The five thresholds of the table are the ones this case recommends for every budget. The report shows which ones are set, which are missing and who each budget notifies (email addresses, roles and action groups). If no crossed threshold had an alert, it says that nobody was told. Two details checked against the service in a lab:
- The [documentation](https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets) says *up to five thresholds* per budget; the service accepted **five actual and five forecast** alerts on the same budget. When there is no room for the missing ones, the report says how many to replace.
- Azure keeps a cost alert active until someone dismisses it, and it **updates the spend of the alert every day**. The report shows that figure as *latest reported spend*, not as the spend of the day the alert was raised, and it separates the alerts of earlier periods.

**4. The drivers.** For the budgets that need action, the tool asks Cost Management for the actual cost with the budget's own scope and filter, and lists the resources that cost most, with the change on the same days of last month. Budgets are measured on [actual cost, without amortization](https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets#costs-in-budget-evaluations), so these figures can differ from the amortized cost of the rest of the report.

A forecast that Azure has not calculated yet is **unknown, not zero**.

### Cost guardrails

Budgets tell you about the cost you already have. Azure Policy can prevent the next one. The review looks for these built-in policies and shows their state (*Deny*, *Audit*, *Not enforced*, *Disabled*, *Not assigned*), the subscriptions they cover, the resources that do not comply and the next step:

| Guardrail | What it prevents | Built-in definition |
|---|---|---|
| Allowed virtual machine size SKUs | Oversized or GPU machines created by mistake. It can only deny | `cccc23c7-8427-4f53-ad12-b6a63eb452b3` |
| Storage accounts should be limited by allowed SKUs | Redundancy or performance tiers nobody asked for | `7433c107-6db4-4ad1-b57a-a76dce0154a1` |
| Allowed locations, for resources and for resource groups | Regions without your prices and discounts | `e56962a6-4747-49cd-b67b-bf8b01975c4c`, `e765b5de-1225-4ba3-bd56-1ac6695af988` |
| Not allowed resource types | The expensive services you name | `6c112d4e-5bc7-47ae-a041-ea2d9dccd749` |
| Allowed resource types (the strict option) | Everything that is not on your list. One of the two lists is enough | `a08ec900-254a-4555-9bf5-e42af04b5c5c` |
| Azure Data Factory integration runtime: limit of cores | Data flows that grow without a limit | `85bb39b5-2f66-49f8-9306-77da3ac5130f` |
| Azure Machine Learning compute instances: idle shutdown | Instances that run when nobody uses them | `679ddf89-ab8f-48a5-9029-e76054077449` |
| Kubernetes containers: CPU and memory limits | Containers that ask for more than agreed | `e345eecc-fa47-480f-9e88-67dcc122b164` |

It also checks who requires and who inherits the cost tags `CostCenter`, `Department`, `Environment`, `Application`, `Project` and `Owner`, and how much of the cost carries each one:

| Tag policy | Built-in definition |
|---|---|
| Require a tag, on resource groups and on resources (they can only deny) | `96670d01-0a4d-4649-9c89-2d3abc0a5025`, `871b6d14-10aa-478d-b590-94f262ecfa99` |
| Inherit a tag from the resource group, always or if missing | `cd3aa116-8754-49c9-a813-ad46512ece54`, `ea3f2387-9b95-492a-a190-fcdc54f7b070` |
| Inherit a tag from the subscription, always or if missing | `b27a0cbd-a167-4dfa-ae64-4337be671140`, `40df99da-1232-49b1-a39a-6da8d878f469` |

- **Start in Audit** for about four weeks, review the exceptions and then move to Deny. A policy that can only deny starts with its [enforcement disabled](https://learn.microsoft.com/azure/governance/policy/concepts/assignment-structure#enforcement-mode).
- Policies are found by their definition ID. **A custom copy has another ID**, so it is not recognised and shows as *Not assigned*.
- A guardrail for a service you do not use shows as *Not needed now* and is not a finding.
- A policy prevents new cost. It is not a spending limit.

### Why a cost rose

A chart shows that the cost rose. The next question is always what changed. For the five rises with most money (unusual days, month-over-month jumps and new spend), the review looks for it:

1. **Which resource.** It names the resource behind at least half of the rise, for example *Mostly aks-nodepool1-vmss*. For an unusual day it reads the cost by resource of that day, because what grew most in the month may have grown on other days, and the resource has to explain half of the whole day, not only of its service. If something else went down at the same time, it has to be half of everything that went up, not of the difference. If the rise is spread over many resources, it looks at the group with at least half of it.
2. **Which days.** An unusual day has its date. For a jump, the tool finds in the daily costs the day the level changed; if the cost grew little by little, it takes the whole month. It reads the changes **from two days before**.
3. **What changed.** It reads the [Activity Log](https://learn.microsoft.com/azure/azure-monitor/fundamentals/activity-log) of the resource group (for the nodes of an AKS cluster, also the group of the cluster): resources created, started, scaled or changed, and deployments. For the last 14 days, Azure Resource Graph also keeps [the old and the new value](https://learn.microsoft.com/azure/governance/resource-graph/changes/resource-graph-changes), so the report can say from which size to which size. A smaller size is never a cause. Failed operations do not count, nor do changes that cannot raise a cost, such as roles, tags, locks or diagnostic settings.
4. **How sure it is**, always next to the cause:

| Confidence | When |
|---|---|
| High | The resource behind the rise was created, started, scaled or changed to a bigger size in those days; or something was created in the group of a new cost |
| Medium | That resource changed in another way, for example to a size that Azure's names do not let compare; or another resource of its group was created, started, resized or scaled |
| Low | A deployment or another change in its group; or a change that was requested, but the log does not say that it finished |

When the number of instances changes and it is the service that signs it, as in the nodes of an AKS cluster with autoscaling, the report says that it **scaled by itself**: it is nobody's decision, and the action is to check the usage and the limits of the autoscaling.

If nothing changed, the report says **No change found: probably usage** (traffic, data, requests or hours) and proposes to check the usage. If the log could not be read, it says so.

**Without a resource or a group behind the rise, the report names no change and nobody**, because any change of those days would be a coincidence. It says which of these it is:

- *The cost by resource of that day could not be read, so the cause is unknown.* Cost Management limited the requests for longer than the time that was left. Run the review again in some minutes.
- *The rise is spread over several resources. No single change explains it.* If no service reaches half of the rise of the day, the review does not even look for one.
- *Azure does not link that cost to a resource group, so the cause is unknown.* Some charges, such as a support plan, belong to the subscription.

A likely cause is a lead to check with the owner, **not a proof**.

The report says who made each change, as the Activity Log records it: an account, or *an application* with the start of its ID. To leave the authors out, set `SHOW_CHANGE_AUTHORS = False`.

### Who answers for each action

Each action that is about a place (a resource, a resource group, a subscription or a budget) names its owner when your tags say it, and **the tag it comes from**: *Owner: api-team (tag Owner of resource group rg-aks-prod)*.

- The review looks for a tag that names an **owner** (`Owner`, `BusinessOwner`, `Responsable`, `Propietario`...); without one, a **team**; without it, a **cost center**; and last, a **department**. Names are compared without accents, case or separators.
- It looks first on the resource, then on its resource group (or on the resource that manages the group, such as an AKS cluster) and last on the subscription.
- A budget with a filter such as `CostCenter = CC-2002` answers to that value.
- `TBD`, `none`, `unknown` and similar values do not count. Neither does `CreatedBy`: who created a resource is not always who answers for it.

If no tag says it, the report shows *No owner in the tags*. It never guesses.

### Idle and orphaned resources

The review runs at one moment, and a machine that is off at 07:00 can be in use every day. So being off or loose while the review runs is not enough to count as waste:

| What it finds | When it counts as a saving | Otherwise |
|---|---|---|
| **Deallocated VM** | Without compute cost this month. With fewer than 7 settled days in the month, without it in the month before either. The row shows the proof: *Deallocated and no compute cost since 1 Oct 2026*. The saving is only its disks, because its compute costs nothing while it is deallocated | With compute cost, the VM is in use: it is not listed, and a note says how many there are. If that cost could not be read, the row says *to check*, without an amount |
| **VM stopped, not deallocated** | Never. It pays for compute both on and stopped, so its cost does not say since when it has been stopped | It stays in the list, with *up to* what it cost last month and the advice to deallocate it |
| **Unattached disk** | Loose for 7 days or more. The row says since when, if Azure keeps the date | With fewer days, *to check*, with *up to* what it cost last month: a Kubernetes volume or a VM that is being rebuilt can leave a disk loose for some hours |

The other checks (empty App Service plans, load balancers without backends, NAT gateways without subnets, unassociated public IPs, old snapshots and orphaned network interfaces) depend on the configuration and not on the time of day. One case to look at: when somebody [stops an Azure Firewall](https://learn.microsoft.com/azure/virtual-network/ip-services/virtual-network-public-ip-address), its public IP stays unassociated until it starts again.

### AI spend and the cost of this agent

When a subscription has AI cost, one more query splits it by resource and meter. The section **AI spend** then shows it by **model or service**, with the input, output and cached tokens of a model together, and by resource, with its owner. Without AI cost, the section does not appear.

- The name of a model comes from the meter that Azure bills: `5.4 mini cd Inp Gl 1M Tokens` is shown as *gpt-5.4-mini*. A new meter can give a name that looks odd; its cost is right.
- It covers what Azure bills as Foundry Models, Foundry Tools, Azure OpenAI and Azure Machine Learning. Azure AI Search and GPU virtual machines stay in *Where the money goes*.
- **Azure SRE Agent is billed as Foundry Tools too**, so the report takes it out of the AI spend and shows what this agent costs under *Coverage*. The tool recognizes the agent by its managed identity; there is nothing to configure.

### The report in the portal

A [Live Report](https://learn.microsoft.com/azure/sre-agent/live-reports) (preview) keeps the last review one click away, on the **Live Reports** page of the portal. After each review with live data, the subagent saves the same report there with the name *Azure FinOps review (finops-reviewer)*. The next review updates it instead of adding another one. It recognises its own report by the name and a fixed description, so it never replaces one that somebody else made.

- **Who can open it:** people with the role **SRE Agent Standard User** or **SRE Agent Administrator** on the agent. *Copy link to report* gives you a link for them.
- **It looks like the file**, without the **Print / PDF** and **Export CSV** buttons, because the viewer of the portal blocks them. Use the HTML file for both.
- **Its data is the one of the last review.** *Reload* does not run a new one: ask for it in the chat, or wait for the scheduled task.
- **It is an extra.** The subagent uses the built-in tools `ListReports` and `SaveReport`. If one is missing or fails, you get the review as usual and the answer says that the report in the portal was not updated.
- **A demo does not replace it.** After a `self_test` the agent saves the report only if you ask, with another name.

The conversion is in [`shared/live-report`](../shared/live-report/README.md), so other cases can use it too.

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

To see the cost by **cost center**, department or application instead, ask for that tag: *"Run the review by cost center, with the tag CostCenter."*

### This case and the official azure-finops plugin

On 18 December 2026 Microsoft announced [**azure-finops**](https://techcommunity.microsoft.com/blog/appsonazureblog/ask-your-azure-sre-agent-where-the-money-goes-the-new-finops-plugin/4583731), a plugin of the Azure SRE Agent marketplace, in early preview (alpha). Both read costs and propose, and neither changes your resources. They serve different moments, and **they work side by side on the same agent**: we checked it in our lab.

| | This case | The azure-finops plugin |
|---|---|---|
| Made for | The monthly review: a closed month, explained, that Finance can keep | The daily look at the cost, inside the agent |
| What you get | One offline HTML file, a JSON snapshot and three CSV files per run, a short answer in the chat, and the last review in the portal (a Live Report) | A dashboard in the portal (a Live Report), refreshed every day, with 18 sections. Some of them need more data sources connected. Chat skills and slash commands |
| What it covers | Cost by your own project tag, the budgets that need action and who acts, the alerts that are missing, cost guardrails in Azure Policy, the likely cause of each rise, AI spend by model, savings and an action list with owners | Cost explorer, budgets and forecasts, rightsizing, commitments, containers, AI spend, unit economics, sustainability, governance scorecards and planning |
| Set-up | One PowerShell command creates everything | Install it from the portal, configure its connector by hand and ask *Set up FinOps for me* |
| If the agent's outbound access is limited | Nothing to add: the tool only calls `management.azure.com` | Allow GitHub and `mcp.management.azure.com` |
| Access | Reader | Cost Management Reader, plus Reader to see the resources |
| Who maintains it | A community example under the MIT licence, without official support | Microsoft. It is an alpha: expect changes between versions |

- **The plugin**, to follow the cost every day in the portal and explore it from many angles.
- **This case**, for the monthly close, for decisions on budgets and guardrails, to split the cost by project, and when Finance or an auditor needs a file.
- **Both**, for the two things. This case only adds its own tool, skill, subagent, task and report to the agent, and leaves the plugin's as they are.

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
| [`requirements.txt`](requirements.txt) | The only package the tool imports. The SRE Agent Python runtime has it some minutes after the agent is created; until then, the tool asks the identity endpoint of the agent by itself |
| [`tests/`](tests/) | 140 offline unit tests with mocked HTTP: `python -m unittest discover -s tests`. One of them checks that nothing private reaches this folder |
| [`sample-report/`](sample-report/) | The complete output of version 2.2 with **simulated data**, written by `python tests/render_sample.py` |
| [`sample-run/`](sample-run/) | Pseudonymized output of a real run (version 1.1) |
| [`images/`](images/) | Screenshots used in this guide |

## 5. Prerequisites

| Task | Role needed | Where |
|---|---|---|
| Create the tool, skill, subagent and task | **SRE Agent Administrator**, or **SRE Agent Author** + **SRE Agent Standard User** ([user roles](https://learn.microsoft.com/azure/sre-agent/user-roles)) | On the SRE Agent resource. Azure Owner/Contributor do **not** replace them |
| Assign **Reader** to the agent identity | Owner, User Access Administrator or Role Based Access Control Administrator | On each subscription to review, or on a Management Group |

| Permission the agent identity receives | Why |
|---|---|
| `Reader` on each subscription (or a Management Group) | Cost Management queries, budgets, cost alerts, Azure Policy, Azure Resource Graph, Azure Advisor and the Activity Log. Reader includes the Cost Management read actions at subscription scope, [also for the alerts](https://learn.microsoft.com/azure/cost-management-billing/costs/cost-mgt-alerts-monitor-usage-spending#required-permissions-for-alerts) |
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
| 42 | `ALLOCATION_TAGS` | `["CostCenter", "Owner", "Environment"]` | The tags every cost should carry (case-insensitive, up to 5). Use your own chargeback tags |
| 43 | `TAG_INHERITANCE` | `True` | A resource group or subscription tag also counts for the resources inside, like Cost Management tag inheritance |
| 44 | `PROJECT_TAG_KEYS` | `[]` | The tag (or up to 5 tags, in priority order) that names your projects, for example `["Proyecto"]`. Empty: the tool detects it (see [How projects are identified](#how-projects-are-identified)) |
| 45 | `PROJECT_RG_RULES` | `[]` | Optional `("regex on the resource group name", "Project")` pairs for resource groups without a project tag, for example `[("^rg-shop-", "E-commerce web")]` (up to 30) |
| 46 | `ANOMALY_MIN_DAILY_DELTA` | `20.0` | Minimum daily increase, in the billing currency, before a day can be unusual |
| 47 | `MOM_MIN_DELTA` | `100.0` | Minimum month-over-month increase for a service or resource group jump |
| 48 | `SNAPSHOT_MAX_AGE_DAYS` | `90` | Disk snapshots older than this are listed for review |
| 49 | `EXCLUDED_RESOURCE_GROUPS` | `[]` | Regexes: idle-resource and Advisor findings in these resource groups are not listed (sandboxes, disaster recovery) |
| 50 | `LOGO_DATA_URI` | `""` | Optional `data:image/svg+xml;base64,...` logo for the report header |
| 55 | `SHOW_CHANGE_AUTHORS` | `True` | `False` leaves out who made the changes found [behind a cost rise](#why-a-cost-rose) |

Scale the two thresholds of lines 46-47 to the size of the bill: 20 and 100 suit a few thousand a month; for 100,000 a month use, for example, 200 and 2,000.

If you paste the code without replacing the placeholders, the tool returns a clear `configuration_required` error. A Client ID or Subscription ID is not a secret, but keep your configured copy out of public repositories. `operation=self_test` needs no configuration at all: it writes the complete report from built-in simulated data or, with a `view`, returns that chat view.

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
Read-only Azure cost control and monthly FinOps review of the configured subscriptions (Cost Management, budgets and cost alerts, Azure Policy, Azure Advisor, Azure Resource Graph and the Activity Log, Reader only): the budgets that need action with who acts and the next step, cost guardrails and tag policies, last month's cost and change, month to date and forecast against the budget, where the money goes, cost per project (from a project tag it detects or you set), AI spend by model, unusual days and month-over-month jumps with their likely cause, idle and orphaned resources, Advisor savings, commitment coverage and allocation readiness, with a prioritised action list and the owner of each action. Writes an offline HTML report with a project filter, a JSON snapshot and three CSV files. Never changes anything.
```

![Create a Python tool, Code tab: name, timeout, description and code](images/newui-code.png)

**1** *Tool Name* (the field is narrow and does not show the whole name) · **2** *Timeout (seconds)* `600` · **3** *Description* · **4** code editor: `Ctrl+A` and paste the whole file · **5** *Create tool*, grey until you run **Test**.

**③** Scroll the editor to lines 36-37 and replace the two `<YOUR_...>` values with your Client ID and subscriptions (step 4).

![Code tab: CONFIGURE lines 36-37 in the editor](images/newui-config-lines.png)

**1** lines 36-37, shown with the `<YOUR_...>` placeholders of the repository file (your copy has your Client ID and subscriptions) · **2** *Create tool*, still grey.

**④** In the **Identity** tab, leave **Enable Azure Identity** **Off** (the default). The tool gets its own token with the agent managed identity (the Client ID of line 36).

![Identity tab: Enable Azure Identity Off](images/newui-identity.png)

**1** Identity tab · **2** *Enable Azure Identity* Off.

**⑤** Open **Test playground**. It shows one empty box for each of the 5 optional parameters, detected from the code. Type `operation` = `query` and `view` = `summary`, leave the other boxes empty, then select **Test**. It returns the key numbers, the headline and the coverage, without writing files. The whole review can take longer than the playground allows (about 100 seconds, see [Troubleshooting](#troubleshooting)); `view` = `alerts` reads less and answers sooner.

![Test playground with the 5 optional parameters](images/newui-playground.png)

**1** Test playground tab · **2** **Test** · **3** `operation` = `query` · **4** `view` = `summary` · **5** *Create tool*, grey until you run the test.

| Parameter | Values | Default | Meaning |
|---|---|---|---|
| `operation` | `report`, `query`, `self_test` | `report` | `report` writes the five files; `query` returns one bounded view for chat questions; `self_test` uses simulated data, with no network: the complete report or, with a view, that chat view |
| `view` | `summary`, `actions`, `alerts`, `guardrails`, `anomalies`, `budgets`, `savings`, `resources`, `projects`, `ai`, `allocation`, `coverage` | `summary` | With `query` or `self_test`. `alerts` (budgets that need action, who acts, active cost alerts), `guardrails` (cost and tag policies) and `ai` (AI spend by model, and what this agent costs) read only what they need; the others run the whole review |
| `limit` | 1-50 | 15 | With a view: maximum rows (answers are capped at 3,500 bytes) |
| `project` | A project name | empty | With a view: `summary`, `actions`, `savings`, `resources` and `projects` show that project only (`Unallocated` works too) |
| `project_tag` | A tag name, or up to 5 separated by commas | empty | The tag that names the projects for this run (for example `Proyecto` or `CostCenter`); it overrides `PROJECT_TAG_KEYS` and the detection |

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
Read-only Azure cost control and FinOps reviewer: the budgets that need action with who acts and the next step, cost guardrails in Azure Policy, and the monthly cost review of the whole environment with trend, where the money goes, cost per project, AI spend, unusual days and jumps with their likely cause, forecast, savings (Advisor, idle and orphaned resources, commitments), allocation readiness and prioritised actions with their owner.
```

![Create a custom agent: name, description and instructions](images/newui-agent.png)

**1** *Custom agent name* · **2** *Description*, optional, left empty · **3** *Instructions* · **4** *Choose skills* (*Choose tools* is just below it).

**⑬** In **Choose skills**, filter `azure-finops-review`, tick only that skill (it appears under the *User* group) and select **Close panel**.

![Choose skills: only azure-finops-review](images/newui-agent-skills.png)

**1** filter · **2** tick only `azure-finops-review` · **3** *Close panel*.

**⑭** In **Choose tools**, search `generate-azure-finops-review`, expand **PythonFunctionTool**, tick only that tool and select **Close panel**.

![Choose tools: only generate-azure-finops-review](images/newui-agent-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `generate-azure-finops-review` · **4** *Close panel*.

To keep the [report in the portal](#the-report-in-the-portal), also search and tick the built-in tools `ListReports` and `SaveReport`, if your portal lists them (they are not in the picture). Without them everything else works the same; the other two ways to deploy add them for you.

**⑮** Check the chips and select **Create**. Choosing a skill and a tool here replaces the global defaults that the subagent would otherwise inherit.

![Create a custom agent ready: skill and tool chips](images/newui-agent-chips.png)

**1** skill chip · **2** tool chip · **3** *Create*.

After saving, the three objects are listed in **Agent Canvas → Table view**: the subagent in the **Agents** card (**Custom agents**, formerly *Sub Agents*), the skill and the tool in the **Tools & skills** card (**Skills** and **Python tools**).

### Option B - By script (2 minutes)

This option needs `az login` (in Cloud Shell, `az login --use-device-code`) with a user that has **SRE Agent Administrator** (or **SRE Agent Author** + **SRE Agent Standard User**) on the agent. The script reads the files of this folder and writes your Client ID and subscriptions into the code, so step 4 is not needed. It creates or updates the components idempotently.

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

**⑰** When the run ends (a little over two minutes in the lab; longer with more subscriptions or more budgets that need action), the agent answers on one screen: the verdict, the budget to attend to first with who acts, the three actions that matter most with their owner, the links to the five files and where the report is in the portal. Click a link to download the file.

![Agent answer with the download links](images/17-chat-result-downloads.png)

Ask for the rest when you need it: *"Show me all the actions"*, *"Which cost policies are missing?"* or *"How much does each project cost?"*.

![The agent's top actions with their monthly saving](images/17b-chat-result-answer.png)

For the projects, it says which tag identified them and whether it was detected or configured, so you can confirm it.

![The agent's cost per project and the tag it detected](images/17c-chat-result-projects.png)

*These three pictures come from an earlier run with version 1.1, which gave all this detail in one long answer and did not have Budget control or Cost guardrails; today's portal labels may differ. Identifiers are redacted in these screenshots. The full pseudonymized answer is in [`sample-run/agent-answer.md`](sample-run/agent-answer.md).*

For follow-up questions the agent calls the tool with `operation=query` and the matching view, without generating files. For example: *"Which budgets need action today, and who must act?"*, *"Which cost policies are missing?"*, *"Why did the cost go up, and what changed?"*, *"How much do we spend on AI, by model?"*, *"Where can we save?"*, *"How much does each project cost?"*, *"What can the E-commerce web project save?"*. If your projects use a tag the tool did not pick, say so (*"our projects are in the tag Proyecto"*) and the agent runs the review again with that tag. See [Copy-ready prompts](#copy-ready-prompts).

### Reading the report

The HTML is a single offline file (inline CSS, no external requests, locked down by a Content Security Policy). It opens in any browser and can be attached to the monthly cost review. The **Print / PDF** button prints it on A4 with the report colours, every hidden row expanded and a footer with the title, date and page numbers.

**The pictures of this section show simulated data** (`self_test`, version 2.2). It is the report in [`sample-report/`](sample-report/); every section carries the label *Simulated data*, which a live report does not have.

**Overview.** The top of the report shows:
- the headline in one sentence: last month's cost and change, the forecast for this month against the budget (or how many budgets are over or forecast to go over), and the savings found;
- a verdict card: *Action required* (a budget is over or forecast over, or a high finding), *Review recommended* (medium findings), *On track*, or *Incomplete data* when no cost could be read, with the money-first reasons behind it;
- the scope, the cost metric and currency, the review month, when the report was generated and the coverage;
- the findings by severity;
- six KPIs: last month's cost, month to date, forecast against the budget, savings identified, cost not fully tagged and anomalies;
- the section bar with the **Project** filter on its left.

![Report overview with simulated data](images/20-report-overview.png)

**What to do this month.** Up to eight actions, biggest savings and risks first. Each one has its evidence, the likely cause when it is a cost rise, the action in one sentence, where it is (resource group, subscription), its owner with the tag that says it, a portal link and the estimated monthly saving. Budget and governance notices take two places each at most while there are other actions, so they never hide the savings.

![What to do this month](images/21-report-actions.png)

**Budget control.** First, **who must act now**: one card per budget that crossed a threshold, most urgent first, with actual and forecast against the recommended thresholds, who acts, its owner in the tags, what is expected, the automation a person could approve, the main cost drivers, the last alert and who was notified. A budget over 100 % in a non-production resource group names the resources that could be stopped.

![Budget control: who must act now](images/25-report-budgets.png)

Then **all the budgets** with their status, the recommended alerts that are set or missing and who is notified; the subscriptions with no visible monthly budget and a suggested amount (110 % of this month's forecast, rounded up); and the active cost alerts, with the ones of earlier periods marked.

![Budget control: all budgets, their alerts and who is notified](images/33-report-budget-alerts.png)

**Trend.** The monthly cost of the last 6 full months plus this month (with the forecast as an outlined bar), and the daily cost of the last 60 days with the typical day (dashed line), the unusual days in colour and the days that are still settling hatched.

![Trend: monthly and daily cost](images/22-report-trend.png)

**Where the money goes.** The review month by service, resource group, region and subscription, each with its share and its change on the month before, and the ten most expensive resources with a portal link.

![Where the money goes](images/23-report-breakdown.png)

**Cost by project.** Every project with the cost of the review month and the month before, the change, its share, this month so far, its estimated savings and its findings, plus a total row. Underneath: the share of the cost by project and **How projects are identified**, with the tag used, why it was chosen, the share of the cost allocated at each step (resource tag, resource group tag, managed group, cost records, rules, unallocated) and the other tags that could name the project, with their coverage.

![Cost by project and how projects are identified](images/31-report-projects.png)

**Project filter.** Choose a project in the **Project** menu of the section bar, or click its name in the table. The actions, *Where the money goes*, the savings and the findings register then show that project only, a banner says what is filtered, and the sections that stay whole-environment (budget control, trend, what changed, guardrails, allocation, coverage) are marked. **Print / PDF** prints the current selection with that banner. **Show all projects** goes back.

![The report filtered by one project](images/32-report-project-filter.png)

**AI spend.** The cost of the AI services in the review month and so far in this one, by model or service and by resource, each with its change on the month before. It appears only when there is AI cost.

![AI spend by model and by resource](images/35-report-ai.png)

**What changed.** Unusual days, month-over-month jumps of services and resource groups, and services or resource groups with cost for the first time. The five with most money name the resource behind them and their [likely cause](#why-a-cost-rose), with its confidence. It also shows the month-to-date pace against the same days of the previous month.

![What changed](images/24-report-what-changed.png)

**Savings.** The monthly total without double counting, split into commitments, Advisor recommendations and idle or orphaned resources. Then the commitment coverage of eligible compute and Advisor's commitment options (reservations and savings plans are alternatives, so only the best counts), the idle and orphaned resources with their proof and what they cost last month, and Advisor's other cost recommendations.

![Savings](images/26-report-savings.png)

**Cost guardrails.** The eight policies with their state, where they apply, how many resources do not comply (with examples) and the next step. Below, the cost tags: whether a policy requires or inherits each one, and the share of the cost that carries it.

![Cost guardrails and cost tags](images/34-report-guardrails.png)

**Allocation readiness.** The share of the review month's cost that carries each allocation tag, and the resource groups with the most untagged cost.

![Allocation readiness](images/27-report-allocation.png)

**Findings register.** Every finding of the review in one table with search, filters by severity and category, sortable columns (also with the keyboard), a visible row count and an **Export CSV** button that downloads exactly the rows you filtered.

![Findings register](images/28-report-register.png)

**Coverage, sources and method.** Per-source status, records and seconds, the number of requests and throttling waits, what this agent costs, the method behind every number, what is not covered, and links to the Microsoft Learn documentation. A source that could not be read is shown as a blind spot, never as a zero.

![Coverage, sources and method](images/29-report-coverage.png)

The report is responsive, so it can be read on a phone: the tables become cards and the section bar scrolls sideways.

<img src="images/30-report-mobile.png" alt="Report on a mobile phone" width="320">

The other four files:
- The **findings CSV** has one row per finding (severity, category, title, evidence, likely cause, action, scope, project, owner and the tag that names it, monthly saving, resource ID, portal link).
- The **cost-by-resource CSV** has one row per resource with the cost of the review month and the month before, the change, the type, the resource group, the subscription, the project and how it was allocated, and the region.
- The **cost-by-project CSV** has one row per project with the cost of the review month and the month before, the change, the share, this month so far, the savings, the findings, the number of resources and resource groups, the top services and resource groups, and the tag used.
- The **JSON snapshot** has the full result, for automation, Power BI or a comparison with the previous month. Version 2 added `budget_control`, `budgets`, `cost_alerts` and `guardrails`, and version 2.2 `ai`, `agent`, and `why`, `driver` and `owner` in each rise.

The budget, alert and guardrail findings are in the findings CSV too, in the categories `budget` and `governance`.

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
@finops-reviewer Run the monthly Azure FinOps review (operation=report) and answer on one screen: the verdict with last month's cost and this month's forecast, the budget to attend to first with who acts and what is expected, the three actions that matter most with their owner and estimated monthly saving, and the links to the five files once, at the end. Keep the report in the portal too. If the data is not complete, say what is missing.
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
| **Weekly** (recommended for customers) | `0 7 * * 1` (Mondays) | The same report every Monday: month to date, forecast against the budget, new idle resources and jumps while you can still act this month | 4-5 runs a month instead of 1: more agent runs and Cost Management queries (4 or 5 per subscription, up to 2 per budget that needs action and 1 per unusual day, each time) |
| **Working days** (budget check, recommended with the monthly review) | `0 7 * * 1-5` with the prompt `@finops-reviewer Run operation=query view=alerts. Tell me only which budgets need action, who acts, what is expected and which ones are new since the last working day. If none does, answer with one line.` | The budget that crossed a threshold yesterday, with its owner and next step. On Monday it covers the weekend | About 22 short runs a month. Azure evaluates budgets once a day, so more often adds nothing |
| **Daily** (anomaly alerts) | `0 7 * * *` with the prompt `@finops-reviewer Run operation=query view=anomalies and tell me only about unusual days of this month, with their likely cause.` | Early warning of a spike two days after it happens (the time Cost Management needs to settle the day) | About 30 runs a month; the daily answer is only as fresh as Cost Management's data; keep the full report weekly or monthly |

Each full review reads Cost Management with 4 queries per subscription (5 with AI spend), up to 2 per budget that needs action and 1 per unusual day (5 at most), plus 9 or 10 Azure Resource Graph queries, the budgets, their alerts, the tag keys and a few days of the Activity Log: the queries themselves are free, but every run is an agent conversation that consumes Azure SRE Agent usage, and Cost Management throttles frequent queries on the same scope. The monthly report plus the budget check on working days is a good balance to start with; add the weekly report when somebody will read it. Cost Management's own [anomaly alerts](https://learn.microsoft.com/azure/cost-management-billing/understand/analyze-unexpected-charges) are a free complement for subscription-level spikes.

## How the numbers are calculated

The analysis is deterministic and explainable; every rule is covered by unit tests.

| Topic | Rule |
|---|---|
| Cost metric | `AmortizedCost` by default: reservations and savings plans are spread over the days they cover. Months are calendar months in UTC, in the billing currency. Subscriptions billed in another currency are left out of the totals and listed in the coverage |
| Settled days | Cost Management needs up to 2 days to settle a day; the forecast and the unusual-day checks only use days up to *today − 2* |
| Forecast | Cost of the month so far + the average of the last 7 settled days × the days left. Budget status uses Azure's own budget forecast |
| Month to date | Every day of the month, also the ones that are still settling. If one of those is more than 60 % above the typical day (and at least `ANOMALY_MIN_DAILY_DELTA` higher), a note next to the figure says that it may go down. The forecast and the unusual days do not use it |
| Budget status | *Over budget* (spend ≥ 100 %, critical), *Forecast over* (Azure forecast ≥ 100 %, high), *At risk* (spend ≥ 80 % or forecast ≥ 90 %, medium). Without an Azure forecast, the forecast is *unknown*: the tool does not replace it with its own |
| Budget that needs action | It crossed forecast 90 %, actual 80 %, forecast 110 % or actual 100 %; or actual 50 % with the spend more than 10 points ahead of the share of the period that has passed. The operator of the configured alert (*greater than*, or *greater than or equal to*) decides at the exact threshold |
| Budget of a subscription | Only a live monthly budget without filter on the whole subscription, or on the configured management group. With several, the largest. The others are reviewed but not added to the total |
| Cost drivers of a budget | Actual cost with the budget's scope and filter, by resource, in its current period. The change compares with the same days of last month and shows from day 5, when it grew 25 % or more |
| Resources that could be stopped | Only for a budget over 100 % of actual cost: compute and databases whose `Environment` (or `env`) tag says development, test, staging, sandbox and similar. Without that tag, nothing is proposed |
| New alert | Raised since the last working day |
| Guardrail state | The strongest assignment wins: *Deny*, *Modify*, *Audit*, *Not enforced*, *Disabled*. Coverage counts the reviewed subscriptions under the assignment scope, without the excluded ones. Resources that do not comply come from the last Azure Policy evaluation; a resource that fails several policies counts once in the total |
| Unusual day | More than 25 % above the median of the previous 14 days, at least `ANOMALY_MIN_DAILY_DELTA` higher, and at least 20 % above the same weekday a week before. The drivers are the services that grew most against their own median |
| Month-over-month jump | A service or resource group that grew at least 20 % and `MOM_MIN_DELTA` from the previous month. *New*: cost this month and none in the three months before |
| Likely cause | For the 5 rises with most money. The resource behind it grew at least half of everything that went up, in the month or on that day for an unusual day. What went down is not subtracted, and rises under a tenth of the biggest one do not count. The changes come from the Activity Log, from 2 days before the rise began (for new spend, from the start of the month) and, for the last 14 days, from `resourcechanges`. The clearest one wins: first the confidence, then the kind of change (created, resized, scaled, started, deployed, changed), then the latest |
| Owner | The first tag found, in this order: owner, team, cost center, department; and for each one: the resource, its resource group, the resource that manages the group, the subscription |
| AI spend | The cost of the services Foundry Models, Foundry Tools, Azure OpenAI, Azure AI services and Azure Machine Learning, and of their resource types, without Azure SRE Agent. The total and the resources come from the cost by resource; the models, from the meters |
| Cost of this agent | The cost of the agent that has the identity of the tool. Its Log Analytics and Application Insights are not included |
| Idle and orphaned resources | Found in Azure Resource Graph; the saving is what the resource cost in the review month. A state that can change in hours is not enough proof: see [Idle and orphaned resources](#idle-and-orphaned-resources). Disaster-recovery replica disks are not listed as unattached |
| Advisor | Only open recommendations. The ones that are completed, postponed, dismissed or already tracked do not count, nor those that [Advisor's own configuration](https://learn.microsoft.com/azure/advisor/advisor-get-started#configure-recommendations) leaves out (excluded subscriptions and resource groups, CPU threshold); the report says how many. The amount is Advisor's monthly estimate; without one, its daily saving at your prices × 365 / 12 and, last, the one at list price, marked as such; without any, the resource's cost last month if it is idle. Microsoft says that Advisor's right-sizing and shutdown savings [use retail rates](https://learn.microsoft.com/azure/advisor/advisor-how-to-calculate-total-cost-savings#understand-cost-savings), so your discount can make them smaller. If Advisor and the idle checks flag the same resource, it counts once (the larger saving) and the row says *Advisor agrees* |
| Commitments | Advisor's reservation and savings plan options are alternatives: per subscription only the best 1-year option counts, estimated from the last 30 days of use when Advisor has it. What it only offers at 3 years is listed apart and never added. Coverage = cost on reservations or savings plans / commitment-eligible compute |
| Allocation | Cost of the review month by resource, joined with the resource's tags in Azure Resource Graph today; resource group and subscription tags count when `TAG_INHERITANCE = True`. Cost not linked to a resource counts as untagged |
| Projects | The tag from `PROJECT_TAG_KEYS`, or the best candidate by name, cost covered and number of values. Each resource takes the first match: resource tag, resource group tag (or the tag of the resource that manages a managed group), subscription tag, cost-record tag, `PROJECT_RG_RULES`, otherwise *Unallocated*. Today's tags apply to every month. Savings belong to the project of their resource; jumps of a resource group to the project with most of its cost; budgets, commitments and unusual days stay whole-environment |
| Actions | Findings of medium severity or higher, or with a saving, ranked by severity and saving; the first 8 (also per project). Budget and governance findings take 2 places each and allocation 1, unless there are free places |

## Validation checklist

- [ ] The agent identity has **Reader** on every subscription to review (or on the Management Group).
- [ ] Lines 36-37 of the tool code have the real Client ID and subscriptions.
- [ ] The tool test with `operation=query`, `view=summary` returns `status: ok` and complete coverage.
- [ ] `view=alerts` lists the same budgets you see in Cost Management > Budgets, and `view=guardrails` the cost policies you see in Azure Policy.
- [ ] The skill has only the `generate-azure-finops-review` tool.
- [ ] The subagent has only that skill and that tool, plus the built-in `ListReports` and `SaveReport`.
- [ ] The chat run returns the five links and the coverage is **ok** (or partial with a clear reason).
- [ ] *Cost by project* uses the tag your teams use for projects; if not, set `PROJECT_TAG_KEYS` (line 44) or `--project-tag`.
- [ ] The **Live Reports** page of the portal has *Azure FinOps review (finops-reviewer)*, and a second run updates it instead of adding another one.
- [ ] The monthly scheduled task exists (day 3, 07:00 UTC), uses the same chat thread and is enabled.
- [ ] `ALLOCATION_TAGS` lists your real chargeback tags, and the thresholds of lines 46-47 fit the size of your bill.
- [ ] After the first month, review the actions with the cost owners and add sandboxes or disaster-recovery resource groups to `EXCLUDED_RESOURCE_GROUPS`.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `configuration_required` | Placeholders not replaced | Step 4, or use Option B |
| *The agent is new and is still preparing Python* | In its first minutes, a new agent may have neither its identity nor its Python packages ready | Ask again in 5 minutes. There is nothing to install. On your computer, the tool needs `pip install -r requirements.txt` |
| A subscription shows `denied` | The identity has no Reader on it | Step 3. The report lists it as a blind spot, never as zero cost |
| Cost sources `error` with HTTP 429 | Cost Management throttling: a few queries per minute per scope, shared with other tools and users | The tool waits for `Retry-After` and retries; if the budget of 420 s runs out, it reports partial coverage. Run it again later, or schedule it at a quiet hour |
| The **Test playground** stops with HTTP 504 after about 100 seconds | The playground ends a test at about 100 seconds, and the review can take longer, for example while it waits for Cost Management throttling. In the lab, the first test after the [one-command deployment](#deploy-everything-with-one-command-iac) stopped there and the next one answered in 67 seconds | Select **Test** again. The chat and the scheduled task use the tool timeout (600 s) |
| No costs at all on an Enterprise Agreement | *AO view charges* is off in the enrollment | Ask the enterprise administrator to enable it |
| The forecast of a budget is *Unknown* | The budget is new or Azure has not calculated its forecast yet | Expected. It is not zero, and no forecast threshold counts as crossed. The forecast of the month at the top of the report is the tool's own |
| A subscription has a budget, but the report says it has no visible monthly budget | The budget is quarterly or annual, has ended, has a filter or belongs to a resource group | Expected: none of those covers the whole subscription every month |
| An alert of last month still shows as active | Azure keeps it active until someone dismisses it | Dismiss it in Cost Management > Cost alerts |
| A policy you assigned shows as *Not assigned* | It is a custom copy (another definition ID), or it is inside an initiative that Azure Policy has not evaluated yet | Assign the built-in one, or wait for the next evaluation |
| *Do not comply* says *Not evaluated yet* | Azure Policy has no results for that assignment | Wait for the next evaluation (it runs about once a day) |
| The month to date looks too high for a while | Azure is still processing the last day. In the lab it showed one day's cost twice for about half an hour and then corrected it | Wait and run it again. The report says so next to the figure when a day stands out |
| A subscription is missing from the totals | It is billed in another currency | Expected; it is listed in the coverage. Review it separately |
| Advisor shows nothing, or less than the portal | No recommendation is open: they are completed, postponed, dismissed, or excluded in Advisor's configuration. Or Advisor is refreshing them | Expected. Under the list, the report says how many were left out and why |
| 100 % untagged | `ALLOCATION_TAGS` does not match your tag names | Set your own tags in line 42 |
| Every project is *Unallocated*, or the finding *No project tag found* | No tag name looks like a project, application, cost center or team | Set `PROJECT_TAG_KEYS` (line 44) to your tag, or map resource groups with `PROJECT_RG_RULES` (line 45) |
| The wrong tag was picked for the projects | Another tag covers more cost or has a better name | Set `PROJECT_TAG_KEYS`, or ask the agent to use your tag (`project_tag`) for one run |
| A project's past months look low | Resources deleted before the review have no tag in Azure Resource Graph | Expected; the cost-record tag step catches them when Cost Management recorded the tag; tag inheritance in Cost Management helps |
| HTTP 401/403 in the deploy script | Your user lacks the SRE Agent roles | Assign **SRE Agent Administrator** (or **SRE Agent Author** + **SRE Agent Standard User**) on the agent; Azure Owner does not replace them |
| The agent rewrites the report or does not show links | Subagent without the skill, or other tools selected | Check steps ⑬-⑭: only that skill, that tool and the two built-in ones for the report in the portal |
| The answer says that the report in the portal was not updated | The subagent lacks `ListReports` or `SaveReport`, or there is already a report with that name and another description, or several | Run the one-command deployment again or add the tools in step ⑭. On **Live Reports**, delete the other report (SRE Agent Administrator); the next review creates its own |
| *The Activity Log could not be read* | The identity has a cost role but not Reader | Step 3 |
| *The cost by resource of that day could not be read*, or the answer says that something was not read | Cost Management limited the requests for longer than the time that was left. The status can still be `ok`, because it is an optional read | Run the review again in some minutes. The rest of the report does not depend on it |
| *No change found: probably usage*, but something did change | The change was in another resource group, more than two days before, or inside the resource (code, data, queries) | Start with the resource that the report names |
| *No owner in the tags* | Neither the resource, nor its group, nor its subscription has a tag that names an owner, a team, a cost center or a department | Add `Owner` to the resource group |

## Security and limits

- **Read only by design.** The code has a fixed allowlist:
  - `POST` only to the Azure Resource Graph query endpoint and to the Cost Management query endpoint of each configured subscription and its resource groups;
  - `GET` only to the Consumption budgets of the configured subscriptions and Management Group, and to the cost alerts, the Consumption tag keys and the Activity Log of the configured subscriptions.

  With Reader it cannot create, modify, stop or delete anything (budgets, alerts, policies, tags, resources, reservations, savings plans), and the instructions forbid it even if a user asks. The only thing the agent writes is its own report on the Live Reports page.
- **No added Azure cost.** No exports, storage accounts, Log Analytics workspaces or other resources. The API calls are free.
- **No secrets.** Tokens come from the agent managed identity at run time and are never printed or stored. The tool works with the Azure SRE Agent identity sidecar tokens.
- **Estimates, not commitments.** Savings are monthly estimates. Reservations and savings plans are financial decisions for the finance team; the report presents Advisor's options and never recommends buying both.
- **Scope.** The configured subscriptions or Management Group (up to 25 subscriptions). It does **not** cover:
  - reservation and savings plan utilization (tenant-level reader roles);
  - Marketplace invoices outside Cost Management, and credits or refunds at billing-account level;
  - custom copies of the built-in policies, and the exemptions of each policy;
  - the cost drivers and the alerts of a budget defined on a management group (its status and next step are reviewed);
  - usage inside resources (idle databases, oversized clusters) beyond what Azure Advisor reports.
- **Data handling.** The files and the report in the portal contain costs, resource names and IDs, the owners in your tags, who made the changes behind a cost rise (unless `SHOW_CHANGE_AUTHORS = False`) and the email addresses that your budgets notify. Treat them as internal confidential data. The chat answers count those addresses and do not list them.
- **Screenshots.** The report pictures show simulated data. The portal and chat screenshots come from a Microsoft lab tenant; subscriptions, resource names and identifiers are pseudonymized or redacted. The portal screenshots of steps 5-7 show the portal on 9 December 2026 (the CONFIGURE-lines view on 16 November 2026) and were taken without saving anything; the chat answers come from an earlier run.

## Copy-ready prompts

In the chat, select the subagent first (**New chat** → `/agent` → `finops-reviewer`) and paste the prompt without the leading `@finops-reviewer`. In a scheduled task, paste it as it is: the **Response subagent** field selects the subagent.

| Goal | Prompt |
|---|---|
| Monthly review | `@finops-reviewer Run the monthly Azure FinOps review and give me the report.` |
| What to do first | `@finops-reviewer What should we do first this month to reduce the Azure bill?` |
| Why it went up | `@finops-reviewer Why did our Azure cost go up last month, and what changed?` |
| AI spend | `@finops-reviewer How much do we spend on AI, by model and by resource?` |
| Cost of the agent | `@finops-reviewer How much does this agent cost?` |
| Unusual days | `@finops-reviewer Were there any unusual cost days this month?` |
| Budgets that need action | `@finops-reviewer Which budgets need action today? Tell me the threshold each one crossed, who must act, what is expected and what drives the cost.` |
| Alerts that are missing | `@finops-reviewer Which budgets lack the recommended alerts, and who is notified in each one?` |
| Cost guardrails | `@finops-reviewer Which cost guardrails do we have in Azure Policy, what does not comply and what is the next step?` |
| Budget amounts | `@finops-reviewer Are we within budget this month, and which subscriptions have no budget?` |
| Savings | `@finops-reviewer Where can we save, and how much a month?` |
| Idle resources | `@finops-reviewer List the idle and orphaned resources and what they cost.` |
| Top resources | `@finops-reviewer What are our most expensive resources and how did they change?` |
| Allocation | `@finops-reviewer How much of our cost is untagged, and which resource groups should we tag first?` |
| Projects | `@finops-reviewer How much does each project cost, and which tag did you use?` |
| One project | `@finops-reviewer What can the E-commerce web project save, and what should it do first?` |
| Our project tag | `@finops-reviewer Our projects are in the tag Proyecto. Run the review with that tag.` |
| By cost center | `@finops-reviewer How much does each cost center spend? Use the tag CostCenter.` |
| Coverage | `@finops-reviewer Is the cost data of this review complete?` |
| Demo | `@finops-reviewer Run a self-test of the FinOps review.` |
| Demo of one question | `@finops-reviewer Show me with simulated data which budgets need action. Use only self_test.` |
| Castellano | `@finops-reviewer ¿Cuánto costó Azure el mes pasado, por qué cambió y qué deberíamos hacer primero?` |
| Castellano, presupuestos | `@finops-reviewer ¿Qué presupuestos necesitan acción hoy, quién debe actuar y qué se espera?` |

## References

- [Cost Management Query API](https://learn.microsoft.com/rest/api/cost-management/query/usage)
- [Cost Management automation and rate limits](https://learn.microsoft.com/azure/cost-management-billing/costs/manage-automation)
- [Consumption Budgets API](https://learn.microsoft.com/rest/api/consumption/budgets/list)
- [Create and manage budgets](https://learn.microsoft.com/azure/cost-management-billing/costs/tutorial-acm-create-budgets) and [cost alerts](https://learn.microsoft.com/azure/cost-management-billing/costs/cost-mgt-alerts-monitor-usage-spending)
- [Azure Policy built-in definitions](https://learn.microsoft.com/azure/governance/policy/samples/built-in-policies) and [assignment structure](https://learn.microsoft.com/azure/governance/policy/concepts/assignment-structure)
- [Azure Advisor cost recommendations](https://learn.microsoft.com/azure/advisor/advisor-cost-recommendations)
- [Azure Resource Graph](https://learn.microsoft.com/azure/governance/resource-graph/overview) and its [resource changes](https://learn.microsoft.com/azure/governance/resource-graph/changes/resource-graph-changes)
- [Activity Log](https://learn.microsoft.com/azure/azure-monitor/fundamentals/activity-log)
- [Live Reports in Azure SRE Agent](https://learn.microsoft.com/azure/sre-agent/live-reports)
- [Tag inheritance in Cost Management](https://learn.microsoft.com/azure/cost-management-billing/costs/enable-tag-inheritance)
- [Use tags to organize your Azure resources](https://learn.microsoft.com/azure/azure-resource-manager/management/tag-resources)
- [Identify anomalies and unexpected changes in cost](https://learn.microsoft.com/azure/cost-management-billing/understand/analyze-unexpected-charges)
- [FinOps Framework](https://www.finops.org/framework/) (FinOps Foundation)
- [The new FinOps plugin for Azure SRE Agent](https://techcommunity.microsoft.com/blog/appsonazureblog/ask-your-azure-sre-agent-where-the-money-goes-the-new-finops-plugin/4583731) (Apps on Azure Blog) and its [marketplace repository](https://github.com/Azure/sre-agent-plugins)
- [FinOps SRE Agent pack](https://github.com/dmauser/finops-sre-agent-pack) (community): a broader set of FinOps skills and scheduled tasks for Azure SRE Agent; this case condenses its core ideas into one monthly review
- [Azure SRE Agent overview](https://learn.microsoft.com/azure/sre-agent/overview)
