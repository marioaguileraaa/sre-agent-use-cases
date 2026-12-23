# Case 11 - Microsoft Fabric FinOps & Chargeback (real cost, why it changed, savings with an owner, per-workspace and per-group split)

> **Azure SRE Agent** · Read-only Python tool · Runtime skill · Restricted subagent · Monthly task (`0 7 2 * *`) & on-demand (`last_30d`, `last_14d`, `last_7d`) · **Same-tenant (default) or cross-tenant**, zero secrets in both · Offline HTML, full JSON and two CSVs, and the same report in the portal

**What do we really pay for Microsoft Fabric, why did it change, how much of it is used, who uses it, and what can we save?** A restricted SRE Agent subagent reads the Fabric tenant live from 19 read-only sources: the **real bill per meter** (Azure Cost Management), the **starts, pauses and changes of size** of the capacity (Azure Activity Log), **user activity, Spark sessions, inventory and tenant settings** (Fabric / Power BI admin APIs), and **who has access through which group** (admin scanner API and Microsoft Graph). It returns an interactive FinOps report in English with prioritized actions, **each one with its evidence and its owner**, a **chargeback split per workspace**, and the **use by group and by person**.

With live data, every figure comes from the tenant, and what cannot be read is shown as *not read*, never as zero. The pictures of this guide show the **built-in demo with simulated data**. Every report says which of the two it has.

![Summary of the report with simulated data: cost, hours on, how much was used, why the cost changed and the possible saving](images/01-summary.png)

*Demo with simulated data. The F64 capacity cost **5,559 USD** in 30 days and work used **24 %** of what was paid for while it was on. The cost went up **56 %** because somebody moved it from F32 to F64, and pausing it sooner could save about **965 USD a month**. [Open this report](https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/sample-report/fabric-finops-simulated.html).*

| What you get | What it does not claim |
|---|---|
| Real billed cost **meter by meter** (Compute Pool, Spark, Copilot/AI, Real-Time, OneLake…), by day and by month, and Fabric's weight in the subscription | A forecast or an invoice. Azure can take up to 48 h to settle the cost of a day: the last two days are in the total, with a warning, and in no conclusion |
| **Why the cost changed** against the same weekdays just before (hours on, size, price), and what was different from the usual routine: a change of size, a night without pause, a start by somebody else, with who and when | Why a person took a decision, or what happened inside a workload |
| **CU-h paid vs CU-h used**, hours on, time on after the last activity, days with almost no use, fixed-time pause simulation | Real-time CU utilization from the *Capacity Metrics* app (a service principal cannot query it; see [limits](#security-and-limits)) |
| **FinOps actions with amount, evidence and owner**: pause sooner, days with almost no use, reservation yes/no, a smaller size, expensive notebooks, paused capacities, governance | Any automatic change. The tool never pauses, resumes, resizes, re-assigns or edits settings; a person applies the actions |
| **Chargeback per workspace**: the bill of each capacity goes only to the work that ran on it, each meter by its real usage + a proportional share of the unused capacity; what cannot be allocated is shown apart | A perfect split: storage, transactions and deleted workspaces stay **not allocated** on purpose |
| Who uses what: people (**masked by default**), top items, Spark notebooks, activity heat map, governance (failed refreshes, stale items, trial capacities, sensitive tenant settings) | Names of people unless explicitly requested for an authorized recipient |
| **Access and use by group**: which groups and people can open each workspace and item, what each group's members used there, detail per person, and people with access but without activity (*not known* for those who could have run Spark where it was not read) | Group members without the optional Microsoft Graph read permissions (the report then shows what each group can open) |

### What is new in version 6.0

- **Why the cost changed.** The settled days against the same weekdays just before, split into hours on, size of the capacity and price. And only what was different from the routine, with who and when.
- **An owner for each action**, from your own tags or from the group that administers the workspace. Never a guess.
- **Days that Azure has not settled yet** stay out of the conclusions, and a note next to the cost says that it can still change.
- **"Not read" instead of zero** when a permission is missing, and what to do about it. For example, when the capacity is in another subscription. If only some of them are there, the total says which ones it does not include. Before a Fabric administrator approves the agent, nobody knows whether there are more, and the report says that too.
- **A demo with simulated data**, without Fabric, permissions or cost ([see it first](#see-it-first-a-demo-with-simulated-data)).
- **Short answers.** A report is answered on one screen, and 12 views answer one question each. For one hour, the questions of a chat use the data of its last report, and the answer says what time it is from.
- **The report in the portal**, on its Live Reports page, updated by each run ([how](#the-report-in-the-portal)).
- **The price that you pay**, taken from your bill, and a warning when a reservation probably covers the capacity already.

**What was checked.** On 23 December 2026, this tool read a real tenant from the agent of another one, with the capacity paused, and changed nothing there. It read all the activity that Fabric keeps. The chargeback plus the cost that is not allocated added up to the bill, and the reasons of the change added up to the change. In a real chat, a second question used the data of the first one and said what time it was from, and asking for new data read the sources again. The one-command deployment put the case in a new agent in 4 min 28 s (with `-SkipCapacity -SkipFabric`: only Azure and the agent) and updated it in 3 minutes, and its reports were saved in the portal. Those runs used versions 6.1 and 6.2. Version 6.5 read the same tenant again: the total was the same, and the split added up to it. The tool passes 120 offline tests, which imitate the real shape of those answers. [`sample-run/`](sample-run/) is an earlier run, of version 5.2, with the names replaced. **Not checked with live data yet:** the sign-in with a certificate, the report in the portal with the data of a tenant that has Fabric, and a tenant with two paid capacities, or with one that the agent cannot read.

## Business value

| Who | Pain today | With this case |
|---|---|---|
| **FinOps / Finance** | One Fabric line on the invoice, no idea what drives it or why it went up | Bill per meter and per workload, monthly trend, the reason behind each change, and a CSV to reconcile against the invoice |
| **Platform owner** | F-SKU capacities left on overnight and at weekends, or resized without notice | Exact hours on after the last activity and their cost, who left the routine and when, a pause time backed by evidence, and the monthly saving |
| **Business units** | "Why am I being charged this?" | Defensible per-workspace chargeback, with the method written in the report |
| **Procurement** | "Should we buy a reservation?" | Break-even point vs actual uptime: buy only if it pays off |
| **Data platform / BI owners** | Access is granted to groups (semantic models, reports, data agents) but nobody knows which group drives the cost | Cost per group on the resources granted to it, which person uses what, and who has access but never uses it |
| **Governance / Security** | Tenant settings and stale content nobody reviews | Sensitive settings (Publish to web, guests, AI), failed refreshes, items untouched for 90+ days, untagged / trial capacities |

In a real, anonymized run of version 5.2 ([open it](https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/sample-run/fabric-finops-20261106T095840Z.html)), the report found **472 USD/month** of direct savings from pausing the capacity after the last job, avoided **19,570 USD/year** of reservation overspend, flagged an **8,294 USD/month** risk (a paused, empty F64), and showed that the members of one group (*Finance Analysts*) generated **239 USD** on the items shared with that group. It runs every month with no human effort.

**Contents:** [How it fits together](#how-the-pieces-fit-together) · [19 sources](#19-read-only-sources-and-the-permission-each-needs) · [Choose your option](#choose-your-option-same-tenant-or-cross-tenant) · [See it first (demo)](#see-it-first-a-demo-with-simulated-data) · [One command (IaC)](#deploy-everything-with-one-command-iac) · [Demo from scratch](#demo-from-scratch-sre-agent-and-fabric-in-one-tenant) · [Prerequisites](#prerequisites--files-to-download) · [Option A - same tenant](#option-a---same-tenant-recommended-for-customers) · [Option B - cross-tenant](#option-b---cross-tenant-sre-agent-in-tenant-a-fabric-in-tenant-b) · [Group members (optional)](#step-2b---optional-let-the-report-read-group-members-both-options) · [Build in SRE Agent](#step-3---configure-the-tool-the-constants) · [Report in the portal](#the-report-in-the-portal) · [Report tour](#step-9---read-the-report-section-by-section) · [Formulas](#how-each-figure-is-calculated) · [Troubleshooting](#troubleshooting) · [Prompts](#copy-ready-bilingual-qa-prompt-pack-castellano--english)

## How the pieces fit together

```mermaid
flowchart LR
    H["Monthly task (0 7 2 * *)<br/>or on-demand chat"] --> C["Restricted subagent<br/>fabric-chargeback-live"]
    C --> S["Runtime skill<br/>fabric-chargeback-live"]
    C --> T["Only selected tool<br/>generate-fabric-chargeback-report"]
    T --> U["SRE Agent UAMI<br/>ManagedIdentityCredential"]
    U -->|"Option A - same tenant"| B["Fabric tenant<br/>(read-only grants)"]
    U -->|"Option B - cross-tenant<br/>federated credential of an app"| F["Multi-tenant app SP<br/>in Fabric tenant"]
    F --> B
    B --> P1["Fabric / Power BI admin APIs<br/>capacities, workspaces, items,<br/>activity, refreshes, settings"]
    B --> P2["Fabric Spark (Livy) + OneLake"]
    B --> P3["ARM: capacities, tags + Activity Log<br/>Cost Management (3 queries)"]
    B --> P5["Access: workspace roles, item permissions<br/>+ group members (Microsoft Graph, optional)"]
    T --> P4["Azure Retail Prices<br/>(public)"]
    P1 --> R["FinOps model: cost, why it changed,<br/>on vs used, actions and owners,<br/>chargeback, groups, governance"]
    P2 --> R
    P3 --> R
    P4 --> R
    P5 --> R
    R --> O["4 files in the chat thread<br/>HTML + JSON + chargeback CSV + meters CSV"]
    C -->|SaveReport| L["The same report on the<br/>Live Reports page of the portal"]
```

- **One tool, no secrets.** The tool reads the sources in parallel (one or two minutes), builds the model and writes the 4 files. It reads for 180 s at most, inside a 300 s timeout: a source that does not answer in time is marked, and the rest of the report still renders. A very large tenant may need more time: see `READ_SECONDS` in [step 3](#step-3---configure-the-tool-the-constants).
- **It finds the scope by itself:** the capacities in every subscription that the identity can read, the metadata of the whole tenant, and Spark and OneLake in every workspace that the identity can open. You can narrow it in step 3.
- **Two auth modes in the same file.** If the two cross-tenant constants are left as placeholders, the tool uses the SRE Agent managed identity directly (Option A). If both are set, it signs in as the multi-tenant app in the Fabric tenant (Option B), with a federated credential or with a certificate of the app in Key Vault. `auth_mode`, in the answer and in the JSON file, says which mode ran, and the source *Credential of the other tenant* says which of the two signed in.

## 19 read-only sources and the permission each needs

The **identity** is the SRE Agent UAMI (Option A) or the multi-tenant app service principal (Option B). Both scripts grant exactly this.

| # | Source | API | What it adds | Permission for the identity |
|---|---|---|---|---|
| 1 | Capacities | Power BI `GET /admin/capacities` | SKU, state, region | Tenant setting *read-only admin APIs* (via group) |
| 2 | Workspaces | Fabric `GET /v1/admin/workspaces` | Inventory and capacity assignment | Same |
| 3 | Items | Fabric `GET /v1/admin/items` | Type, creator, last change | Same |
| 4 | Tenant settings | Fabric `GET /v1/admin/tenantsettings` | Copilot, Publish to web, guests… | Same |
| 5 | Activity log | Power BI `GET /admin/activityevents` (one day per call, up to 27 days) | Who did what, where, on which item | Same |
| 6 | Refreshes | Power BI `GET /admin/capacities/refreshables` | Failed or never-run refreshes | Same |
| 7 | Spark sessions | Fabric `GET /v1/workspaces/{id}/spark/livySessions` | Notebooks, duration, failures, who runs them | **Viewer** on the workspace + tenant setting *call Fabric public APIs* |
| 8 | OneLake size | `onelake.dfs.fabric.microsoft.com` (listing) | Lakehouse / warehouse size (names and sizes, never the content) | **Optional. Contributor** on the workspace (or Viewer + OneLake *ReadAll*). Without it the source shows *Optional, not granted* |
| 9 | Capacities (ARM) | `Microsoft.Fabric/capacities`, and `resourcegroups/{name}` for the tags of its resource group | Azure resource, SKU, tags and owner | **Reader** on the capacity subscription |
| 10 | Activity Log | `Microsoft.Insights/eventtypes/management/values` | Starts, pauses and changes of size: the hours on, and who did each one | **Reader** on the subscription |
| 11 | Daily cost per meter | `Microsoft.CostManagement/query` (ActualCost, daily, by `ResourceId` + `Meter`, filtered to `microsoft.fabric/capacities`) | The bill, meter by meter, of the period and of the weeks before | **Cost Management Reader** on the subscription |
| 12 | Monthly cost | Same, monthly (current + 11 previous) | Trend | **Cost Management Reader** |
| 13 | Subscription cost | Same, by `ServiceName` + `ResourceId` | Fabric's weight in the subscription | **Cost Management Reader** |
| 14 | Retail prices | `prices.azure.com/api/retail/prices` | Price per CU-h, 1-year and 3-year reservations | None (public API) |
| 15 | Workspace access | Power BI `GET /admin/groups?$expand=users` (active shared workspaces) | Users, groups and apps with a role on each workspace | Tenant setting *read-only admin APIs* (via group) |
| 16 | Item access | Power BI admin scanner `POST /admin/workspaces/getInfo?getArtifactUsers=true` (100 workspaces per call) | Who has a permission on each item (semantic models, reports, data agents, lakehouses…) | Same. *Detailed metadata* settings are **not** needed |
| 17 | Group members | Microsoft Graph `GET /groups/{id}/transitiveMembers/microsoft.graph.user` | Members of each group (nested included) and their creation date | **Optional.** Graph application permissions **GroupMember.Read.All** + **User.Read.All** ([step 2b](#step-2b---optional-let-the-report-read-group-members-both-options)). Without them the source shows *Optional, not granted* |
| 18 | Workspaces that the identity can open | Fabric `GET /v1/workspaces` | Where Spark (7) and OneLake (8) can be read | **Viewer** on the workspace |
| 19 | Subscriptions | `GET /subscriptions` | Finds the capacities without a list, and the tags of the subscription | **Reader** on the subscription |

> **No write permission anywhere.** The scripts never grant *Fabric Administrator*, *capacity admin*, workspace *Admin/Member*, *admin APIs used for updates*, or any Azure write role to the identity.

## Choose your option: same tenant or cross-tenant

| | **Option A - same tenant** (recommended for customers) | **Option B - cross-tenant** |
|---|---|---|
| When | The SRE Agent and Fabric live in the **same Entra ID tenant**. This is the normal customer deployment | The SRE Agent is in **tenant A** (e.g. a partner / Microsoft lab) and Fabric is in **tenant B** (e.g. a colleague's or a customer's tenant for a PoC) |
| Identity that reads Fabric | The SRE Agent **UAMI** itself | A **multi-tenant app** that trusts the UAMI with a **federated credential**: nothing to store and nothing to renew |
| Scripts | 1: `grant-fabric-finops-access.ps1 -PrincipalObjectId` | 2: `setup-cross-tenant-app.ps1` in tenant A, then `grant-fabric-finops-access.ps1 -AppClientId` in tenant B |
| Tool constants | Only `MANAGED_IDENTITY_CLIENT_ID` | Also the app and the tenant of Fabric ([step 3](#step-3---configure-the-tool-the-constants)) |
| People involved | 1 Fabric / Azure admin | Tenant A app registrant **and** tenant B Fabric / Azure admin |
| Time | 15-20 min + 15 min propagation | 30-45 min + 15 min propagation |

Steps 3 to 9 (configure the tool, Agent Canvas, first run, schedule, report) are **identical** for both options.

**No SRE Agent and no Fabric capacity yet?** Deploy everything with [one command](#deploy-everything-with-one-command-iac), or build it step by step with [Demo from scratch](#demo-from-scratch-sre-agent-and-fabric-in-one-tenant). Both put the agent and Fabric in one tenant and follow Option A.

## See it first: a demo with simulated data

The tool has the data of a fictional company inside. It shows the complete report without Fabric, permissions, network or cost. The demo always ends on the 18th of a month, so it looks the same on any day.

- **In your browser:** [open the sample report](https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/sample-report/fabric-finops-simulated.html). Its four files are in [`sample-report/`](sample-report/).
- **On your computer**, with Python 3.10 or later and no packages:

  ```powershell
  git clone https://github.com/marioaguileraaa/sre-agent-use-cases.git
  cd sre-agent-use-cases/11-fabric-finops-chargeback
  python -c "import runpy; print(runpy.run_path('generate-fabric-chargeback-report.py')['main'](operation='self_test')['report_url'])"
  ```

  It writes the four files in that folder and prints the path of the report.
- **In your agent**, as soon as it is deployed: *Show me a demo of the Fabric report with simulated data.* You do not need to wait for the Fabric permissions. In its first minutes, a new agent can cancel a run once while it prepares Python. If that happens, ask again in 5 minutes.

## Deploy everything with one command (IaC)

[`iac/deploy.ps1`](iac/deploy.ps1) builds the whole case in one tenant (Option A) in about 10 minutes, with no portal steps. It replaces D1-D3, A1-A2 and steps 3-6 and 8.

| What | Created by |
|---|---|
| Resource group, F2 capacity with you as capacity administrator, Log Analytics and Application Insights | [`iac/main.bicep`](iac/main.bicep) |
| The SRE Agent and its user-assigned managed identity, with **SRE Agent Administrator** for you | [`iac/main.bicep`](iac/main.bicep) |
| The agent's **Limited** outbound access, with `prices.azure.com` and `onelake.dfs.fabric.microsoft.com` added to the allowed hosts | [`iac/main.bicep`](iac/main.bicep) |
| **Reader** and **Cost Management Reader** for the identity on the subscription | [`iac/main.bicep`](iac/main.bicep) |
| Workspace `finops-demo` on the capacity, with `demo_lakehouse` and `demo_notebook`, run once | `deploy.ps1`, Fabric REST API |
| Security group, the two tenant settings and workspace **Viewer** ([step A2](#step-a2---run-the-grant-script-fabric-admin)) | [`grant-fabric-finops-access.ps1`](grant-fabric-finops-access.ps1), called by `deploy.ps1` |
| The tool with the identity Client ID, the skill, the subagent (with the built-in tools for the [report in the portal](#the-report-in-the-portal)) and the monthly task | `deploy.ps1`, agent API |

In that tenant you need:

- **Owner** on the subscription.
- The **Fabric Administrator** role, permission to create security groups in Microsoft Entra ID, and a Fabric license. The free license is enough: sign in once at [app.fabric.microsoft.com](https://app.fabric.microsoft.com). That first sign-in also signs the tenant up for Fabric, which a new capacity needs.
- Fabric capacity quota in the region.

Before it changes anything, the script checks the agent region, the Fabric quota, the Fabric license and the Fabric Administrator role, and says what is missing.

Run it in [Azure Cloud Shell](https://shell.azure.com) with PowerShell. It already has Azure CLI, PowerShell 7 and Git. The script asks you to sign in once more with a code. Some organizations block this; if yours does, run the script from PowerShell 7 on your computer ([details](../shared/iac/README.md#azure-cloud-shell)).

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases.git
cd sre-agent-use-cases/11-fabric-finops-chargeback
./iac/deploy.ps1 -Location swedencentral -WhatIf   # shows the plan and changes nothing
./iac/deploy.ps1 -Location swedencentral
```

| Parameter | Default | Use |
|---|---|---|
| `-Location` | Required | Region of the agent and, unless you set `-CapacityLocation`, of the capacity. The script lists the regions of the agent if yours is not one |
| `-CapacityLocation` | `-Location` | Another region for the capacity when yours has no Fabric quota. The script suggests regions that have it |
| `-ResourceGroup` | `rg-fabric-finops-demo` | Resource group for everything |
| `-AgentName` | `sre-fabric-finops` | Name of the agent |
| `-CapacitySku` | `F2` | `F2` to `F64` |
| `-TimeZone` | `Europe/Madrid` | IANA time zone of the pause recommendations |
| `-SkipCapacity` | Off | For a tenant that already has Fabric capacities: no new capacity and no demo workspace. The report reads the capacities you have |
| `-CapacitySubscriptionIds` | None | Other subscriptions with Fabric capacities, separated by commas. The identity also gets **Reader** and **Cost Management Reader** there |
| `-SkipFabric` | Off | Azure and the agent only. At the end it prints the grant command for a Fabric administrator. Until they run it, the report has at most the cost and the hours on of the subscriptions that it reads, and that approval is its first action. Without a cost either, its verdict is *Access needed* |
| `-IncludeGraphPermissions` | Off | Also runs [step 2b](#step-2b---optional-let-the-report-read-group-members-both-options). Needs Global Administrator or Privileged Role Administrator |
| `-SkipScheduledTask` | Off | No monthly task |

Run it again at any time: each step creates what is missing and updates the rest. That is also how you update an agent that has an earlier version: use the same parameters. When it finishes, wait 15 minutes for the tenant settings, then follow [D4](#d4---use-it-for-a-few-days) and [D5](#d5---rehearse-the-day-before). The script prints the commands to pause and resume the capacity, and to remove everything.

## Demo from scratch: SRE Agent and Fabric in one tenant

Use this path to prepare a demo with real data in a lab tenant that has neither an SRE Agent nor a Fabric capacity. For a demo today, use the [simulated data](#see-it-first-a-demo-with-simulated-data). Both live in the same tenant, so it ends in [Option A](#option-a---same-tenant-recommended-for-customers). **Start at least three days before the demo.** Cost Management publishes each day's cost 24-48 h after the day ends, and the report needs a few days in which the capacity was switched on, used and paused. The conclusions about the pause, the size and a reservation leave out the last two days, so with five days of use the demo has more to show.

| When | What | Where | How |
|---|---|---|---|
| Day 1 (three days before the demo, or earlier) | Create an F2 capacity | Azure portal | [D1](#d1---create-a-fabric-capacity) |
| Day 1 | Workspace, lakehouse and notebook on that capacity | Fabric portal | [D2](#d2---add-a-workspace-and-real-work) |
| Day 1 | Create the SRE Agent | sre.azure.com | [D3](#d3---create-the-sre-agent) |
| Day 1, after D2 and D3 | Read-only grants, then the tool, skill and subagent | PowerShell and sre.azure.com | [A1](#step-a1---get-the-uami-object-principal-id), [A2](#step-a2---run-the-grant-script-fabric-admin), [2b](#step-2b---optional-let-the-report-read-group-members-both-options) (optional), [steps 3-6](#step-3---configure-the-tool-the-constants) |
| Days 1-3 | Use the capacity during the day and pause it every evening | Fabric and Azure portals | [D4](#d4---use-it-for-a-few-days) |
| The day before the demo | Check every source and rehearse | Agent chat | [D5](#d5---rehearse-the-day-before) |

In that tenant you need **Owner** on the subscription (it covers the capacity, the agent and the Azure role assignments), the **Fabric Administrator** role (Global Administrator also works) and permission to create security groups. Step 2b also needs **Global Administrator** or **Privileged Role Administrator**.

### D1 - Create a Fabric capacity

1. Register the `Microsoft.Fabric` resource provider once per subscription. It must be registered before the first capacity:

   ```powershell
   az provider register --namespace Microsoft.Fabric
   az provider show --namespace Microsoft.Fabric --query registrationState -o tsv   # Registered
   ```

2. **Azure portal** > search **Microsoft Fabric** > **Create Fabric Capacity** ([Learn](https://learn.microsoft.com/fabric/enterprise/buy-capacity)):

   | Field | Demo value |
   |---|---|
   | Subscription and Resource group | The subscription you will pass to the grant script in step A2, and a new group such as `rg-fabric-demo` |
   | Capacity name | 3-63 characters: a lowercase letter, then lowercase letters or digits, e.g. `fabricdemo01` |
   | Region | One near you where Fabric is available and the subscription has CU quota ([region availability](https://learn.microsoft.com/fabric/admin/region-availability)) |
   | Size | **F2** (2 CU), the smallest |
   | Fabric capacity administrator | You. It must be a member of this tenant, not a guest |
   | Capacity overage | Turn it **off**, so the demo never costs more than the F2 price |

   **Review + create** > **Create**.

An F2 bills 2 CU for every hour it is switched on: **0.36 USD/h** in East US 2 and **0.44 USD/h** in West Europe (Azure retail prices, 10 December 2026), about 9-11 USD for a full day. A paused capacity bills nothing, apart from any smoothed usage still pending when you pause it ([Learn](https://learn.microsoft.com/fabric/enterprise/pause-resume)).

> Do not use a **Fabric trial** capacity for this case. It is not an Azure resource, so it has no bill in Cost Management and no Activity Log. The report lists it under governance and counts its work, without a cost.

### D2 - Add a workspace and real work

In the [Fabric portal](https://app.fabric.microsoft.com):

1. **Workspaces** > **+ New workspace** > a name such as `finops-demo` > expand **Advanced** > the **Fabric** workspace type (*License mode: Fabric capacity* in some tenants) > **Capacity**: your F2 > **Apply**.
2. In the workspace: **+ New item** > **Lakehouse** > `demo_lakehouse` > **Create**.
3. In the lakehouse: **Open notebook** > **New notebook**. The notebook opens with the lakehouse attached. Paste this cell and select **Run all**:

   ```python
   from pyspark.sql import functions as F
   df = spark.range(0, 5_000_000).withColumn("bucket", F.col("id") % 100)
   df.groupBy("bucket").count().write.mode("overwrite").saveAsTable("demo_counts")
   display(spark.table("demo_counts").orderBy("bucket").limit(10))
   ```

   Each run is a Spark session for the report and writes a Delta table to OneLake. Rename the notebook `demo_notebook`.
4. Optional, for **Access and use by group**: in **Entra ID**, create a security group such as `sg-finops-demo-readers` with one or two users. In the workspace, **Manage access** > **+ Add people or groups** > the group > **Viewer**. Ask one of those users to open and run the notebook, so the report shows a second person.

If **+ New item** offers only Power BI items, a Fabric administrator turns on **Users can create Fabric items** in the tenant settings ([Learn](https://learn.microsoft.com/fabric/admin/fabric-switch)).

### D3 - Create the SRE Agent

1. [sre.azure.com](https://sre.azure.com) > **Create agent** > subscription, resource group, agent name, region and model provider > **Next** > **Create** ([Learn](https://learn.microsoft.com/azure/sre-agent/create-and-set-up)). You need **Owner**, or **Contributor** plus **User Access Administrator**, on that resource group. Deployment takes 2-5 minutes and creates the agent's user-assigned managed identity (UAMI).
2. This case needs none of the **Set up your agent** cards: go straight to the agent with **Done and go to agent**. The tool reads Fabric with the grants of step A2. The **Azure resources** card would also give the identity **Monitoring Contributor**, which this read-only case does not use.

Then follow [step A1](#step-a1---get-the-uami-object-principal-id) and [step A2](#step-a2---run-the-grant-script-fabric-admin). Run A2 **after D2**: it gives the group Viewer only on the workspaces that already exist. Add [step 2b](#step-2b---optional-let-the-report-read-group-members-both-options) if you want group members, then [steps 3-6](#step-3---configure-the-tool-the-constants). Wait 15 minutes after A2 before the first **Test**.

### D4 - Use it for a few days

The report measures what really happened, so give it a few ordinary working days:

- **Morning:** **Azure portal** > the capacity > **Resume**. Run the notebook two or three times during the day.
- **Evening:** leave the capacity on for a while after the last run, then **Pause**. The Activity Log records every resume and pause. The report turns them into hours on, time on after the last activity and a suggested pause time.
- **One day:** keep it switched on without running anything, so the report has a day with almost no use.

### D5 - Rehearse the day before

1. **Resume** the capacity. Fabric only answers the Spark and OneLake sources while it runs.
2. In the tool's **Test playground**, type `summary` in **operation**, `last_7d` in **period** and `coverage` in **view**, then **Test**. Check that `auth_mode` is `same_tenant` and that the status of each source is `ok` (`optional` for the two optional ones).
3. In **New chat**, select `/agent fabric-chargeback-live` and ask: *Generate the Fabric FinOps report for the last 7 days.* Use 7 days with a new capacity. The report counts hours on from the moment the capacity was created, the monthly trend has only the current month, and there are no weeks before to explain the change of the cost.
4. In the HTML, open **Coverage**: every source should be **Read**. The cost of the last day or two may still be missing, which is expected. With a capacity created yesterday there is no cost at all yet, and the verdict is *Partial view*.

After the demo, pause the capacity, or delete its resource group if you no longer need it.

## Prerequisites & Files to Download

| You need | Where to find it |
|---|---|
| An **Azure SRE Agent** and, for the operator, **SRE Agent Author + SRE Agent Standard User** (or **SRE Agent Administrator**) | Azure portal > your SRE Agent > Access control (IAM) |
| The SRE Agent **user-assigned managed identity (UAMI)**: its **Client ID** and its **Object (principal) ID** | Azure portal > the agent's resource group > the managed identity named `id-…` or `<agent-name>-<suffix>` > **Overview** ([step A1](#step-a1---get-the-uami-object-principal-id)) |
| At least one **Fabric F-SKU capacity** and the **subscription** that contains it | Azure portal > **Microsoft Fabric capacities** |
| A person who is **Fabric Administrator** and has a **Fabric license** (the free one is enough: sign in once at [app.fabric.microsoft.com](https://app.fabric.microsoft.com)), can create **security groups** in Entra ID and is **Owner** or **User Access Administrator** on the capacity subscription(s) | Fabric tenant |
| **Azure CLI 2.60+** in PowerShell 5.1 / 7 or **Azure Cloud Shell** | `az version` |
| Option B only: permission to **register applications** in tenant A (Application Developer or higher). Only with a certificate, also **Owner** of the resource group that will hold the Key Vault (or Contributor plus User Access Administrator) | SRE Agent tenant |

> **Client ID vs Object ID.** Grants use the UAMI **Object (principal) ID**. The tool constant uses the UAMI **Client ID**. Mixing them is the most common setup error.

Download these files with **Raw > Download raw file** (an HTML page saved as `.py` is not the tool):

| File | Purpose |
|---|---|
| [`generate-fabric-chargeback-report.py`](generate-fabric-chargeback-report.py) | The Python tool (standalone, dual auth mode) |
| [`skills/fabric-chargeback-live/SKILL.md`](skills/fabric-chargeback-live/SKILL.md) | Runtime skill |
| [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md) | Tool settings, subagent instructions, scheduled task and chat prompts |
| [`tool-parameters.schema.json`](tool-parameters.schema.json) | Parameter contract (6 parameters, all optional) |
| [`grant-fabric-finops-access.ps1`](grant-fabric-finops-access.ps1) | Read-only grants in the Fabric tenant (both options) |
| [`setup-cross-tenant-app.ps1`](setup-cross-tenant-app.ps1) | Option B only: multi-tenant app that trusts the agent identity and, if you need it, its certificate in a Key Vault of the SRE Agent tenant |
| [`grant-graph-read-permissions.ps1`](grant-graph-read-permissions.ps1) | Optional, both options: Microsoft Graph read permissions to list group members |
| [`requirements.txt`](requirements.txt) | Packages the tool imports. The SRE Agent Python runtime has them some minutes after the agent is created |
| [`iac/`](iac/) | One-command deployment: [`deploy.ps1`](iac/deploy.ps1), [`main.bicep`](iac/main.bicep) and [`resources.bicep`](iac/resources.bicep). See [Deploy everything with one command](#deploy-everything-with-one-command-iac) |
| [`sample-report/`](sample-report/) | The report of this version with **simulated data**: HTML, snapshot JSON and both CSVs |
| [`sample-run/`](sample-run/) | A **real run of version 5.2**, anonymized: HTML, snapshot JSON and both CSVs. Its layout is the one of that version |
| [`tests/`](tests/) | Offline tests, and `render_sample.py`, which writes `sample-report/`. One test opens the page in a browser, if Playwright is installed |

---

## Option A - same tenant (recommended for customers)

Use this when the SRE Agent and Microsoft Fabric are in the same Entra ID tenant. The SRE Agent UAMI is the identity that reads Fabric.

### Step A1 - Get the UAMI Object (principal) ID

Find the user-assigned managed identity attached to the agent. In the Azure portal it is in the agent's resource group, named `id-…` or after the agent (`<agent-name>-<suffix>`). Open it and record **Overview > Client ID** (and **Object (principal) ID** where a role assignment needs it). Azure CLI returns both from the agent itself:

```powershell
az resource show --resource-group <AGENT_RESOURCE_GROUP> --name <AGENT_NAME> --resource-type Microsoft.App/agents --api-version 2026-07-01 --query identity.userAssignedIdentities
```

In this case the grant scripts (steps A2, B1 and 2b) take the **Object (principal) ID** (`principalId`) and the tool (step 3) takes the **Client ID** (`clientId`).

### Step A2 - Run the grant script (Fabric admin)

Run as the Fabric admin described in the prerequisites. Pass every subscription that contains a Fabric capacity (comma separated: `-SubscriptionId <SUB_1>,<SUB_2>`). The script signs in with `az login --tenant`; add `-SkipLogin` if you are already signed in to that tenant. Create the workspaces first: the script gives the group **Viewer** only on the workspaces that exist when it runs. If you add a workspace later, run it again.

```powershell
./grant-fabric-finops-access.ps1 `
    -FabricTenantId    <TENANT_ID> `
    -SubscriptionId    <CAPACITY_SUBSCRIPTION_ID> `
    -PrincipalObjectId <UAMI_OBJECT_PRINCIPAL_ID>
```

What it does (idempotent, safe to re-run; each step prints `OK` or `!!` and a summary table at the end):

| # | Action | Why |
|---|---|---|
| 1 | Creates security group `sg-sre-agent-fabric` (change with `-GroupName`) and adds the UAMI as member | Fabric tenant settings are scoped to a group, never to the whole tenant |
| 2 | Enables **Service principals can call Fabric public APIs** and **Service principals can access read-only admin APIs** for that group. A setting that is on keeps the groups that it has. One that is off is turned on **only** for this group: if it kept old ones, the script names them and leaves them out. The rest of the setting stays as it was | Admin APIs (sources 1-6, 15 and 16) and Fabric REST (sources 7 and 18) |
| 3 | Adds the group as **Viewer** on every active shared workspace (`-WorkspaceRole Contributor` to also read OneLake size; `-SkipWorkspaces` to do it by hand) | Spark sessions (source 7) and optionally OneLake (source 8) |
| 4 | Assigns **Reader** + **Cost Management Reader** on each `-SubscriptionId` | ARM, Activity Log and Cost Management (sources 9-13 and 19) |

Prefer the portal? Do the same by hand:

1. **Entra ID** > **Groups** > **New group**: Security, `sg-sre-agent-fabric`, member = the UAMI (search by name).
2. **Fabric** > ⚙️ **Settings** > **Admin portal** > **Tenant settings**:

   | Section | Setting | Value |
   |---|---|---|
   | **Developer settings** | *Service principals can call Fabric public APIs* (some tenants: *Service principals can use Fabric APIs*) | Enabled > **Specific security groups** > `sg-sre-agent-fabric` |
   | **Admin API settings** | *Service principals can access read-only admin APIs* | Enabled > **Specific security groups** > `sg-sre-agent-fabric` |

   Do **not** enable *Service principals can access admin APIs used for updates*: the tool only reads.
3. **Fabric** > each workspace on the capacity > **Manage access** > **+ Add people or groups** > `sg-sre-agent-fabric` > **Viewer**.
4. **Azure portal** > capacity subscription > **Access control (IAM)** > **Add role assignment** > **Reader**, then **Cost Management Reader** > Members: **Managed identity** > the UAMI.

> ⏱️ **Wait about 15 minutes** after changing tenant settings before the first run. Before that, admin APIs return 401/403.

Continue with [step 3](#step-3---configure-the-tool-the-constants).

---

## Option B - cross-tenant (SRE Agent in tenant A, Fabric in tenant B)

Use this when your SRE Agent lives in a different tenant from Fabric (for example, a demo against a colleague's tenant). A managed identity cannot be granted roles in another tenant, so the tool signs in as a **multi-tenant app** whose service principal holds the read-only grants in tenant B. The app trusts the SRE Agent managed identity with a **federated credential**, so there is no secret and no certificate to renew:

```text
 Tenant A (SRE Agent)                                     Tenant B (Fabric)
┌────────────────────────────────────┐                  ┌───────────────────────────────────────────────┐
│ SRE Agent UAMI                     │                  │ Service principal of the multi-tenant app     │
│   │ 1. gets its own token          │                  │  ├ member of sg-sre-agent-fabric              │
│   ▼                                │ 2. sign in as    │  │   └ tenant settings: read-only admin APIs, │
│ Multi-tenant app                   │   the app with   │  │     call Fabric public APIs                │
│   └ federated credential that      │   that token     │  ├ Viewer on the workspaces                   │
│     trusts the UAMI                │ ───────────────▶ │  └ Reader + Cost Management Reader            │
│                                    │ 3. token for     │      on the capacity subscription             │
│ Second way, if you need it: a      │   tenant B       │                                               │
│ certificate of the app in Key Vault│ ◀─────────────── │                                               │
└────────────────────────────────────┘                  └───────────────────────────────────────────────┘
```

> ℹ️ **Do you need the certificate?** Probably not. On 23 December 2026, an agent signed in to another tenant with the federated credential and read its data. In November, Microsoft Entra ID rejected it from the agent with **`AADSTS5002723`**, because Python tools got a placeholder token. If yours shows that code, add the second way: a certificate of the app in a Key Vault (`-KeyVaultName` in step B1). With both, the tool tries the certificate first and, if it cannot use it, the federated credential.

**Who does what, and where**

| Step | Who | Tenant | Script / action | Output |
|---|---|---|---|---|
| B1 | SRE Agent admin | **A** | `setup-cross-tenant-app.ps1` | `FEDERATED_APP_CLIENT_ID` |
| B2 | Fabric / Azure admin | **B** | `grant-fabric-finops-access.ps1 -AppClientId` | Service principal in B + all read-only grants |
| B3 | Either | - | Verify the chain | Token for tenant B works |

### Step B1 - Tenant A: create the multi-tenant app

You need the **SRE tenant ID** and the **UAMI Object (principal) ID** ([step A1](#step-a1---get-the-uami-object-principal-id)). Run it as a user who can register applications in tenant A (Application Developer or higher).

```powershell
./setup-cross-tenant-app.ps1 -SreTenantId <SRE_TENANT_ID> -UamiPrincipalId <UAMI_OBJECT_PRINCIPAL_ID>
```

**Only if Microsoft Entra ID rejects the federated credential**, run it again with a Key Vault. For that you also need to be **Owner** of its resource group, or **Contributor** plus **User Access Administrator** (the script creates the vault and assigns two roles on it):

```powershell
./setup-cross-tenant-app.ps1 -SreTenantId <SRE_TENANT_ID> -UamiPrincipalId <UAMI_OBJECT_PRINCIPAL_ID> `
    -KeyVaultName <NEW_OR_EXISTING_VAULT> -ResourceGroup <RESOURCE_GROUP> -SubscriptionId <SRE_SUBSCRIPTION_ID>
```

> ⚠️ The SRE Agent reaches the vault over the internet, so the Key Vault needs **public network access enabled** (access stays restricted by Entra ID and RBAC). If an Azure Policy of your organization forces it off, create the vault in a resource group your organization exempts from that policy; the script warns you if access is disabled.

It is idempotent and does exactly this:

1. Creates the app **`sre-agent-fabric-cross-tenant-bridge`** (`-AppName` to change) with *Accounts in any organizational directory* (`AzureADMultipleOrgs`), **no secret and no API permissions**.
2. Adds a **Federated Identity Credential** `sre-agent-uami-fic` to the app:

   | Field | Value |
   |---|---|
   | Issuer | `https://login.microsoftonline.com/<SRE_TENANT_ID>/v2.0` |
   | Subject | `<UAMI_OBJECT_PRINCIPAL_ID>` |
   | Audience | `api://AzureADTokenExchange` |

3. With `-KeyVaultName`, creates (or reuses) the Key Vault with RBAC authorization, gives **you** *Key Vault Certificates Officer* and the **UAMI** *Key Vault Secrets User* on that vault only.
4. With `-KeyVaultName`, creates a self-signed certificate `sre-agent-fabric-cross-tenant` in the vault (12 months by default, `-CertificateValidityMonths`; the private key stays in Key Vault and only the tool reads it, to sign in) and adds **only its public key** to the app.
5. Prints the values for step 3: `FEDERATED_APP_CLIENT_ID` and, with a vault, `CROSS_TENANT_CERT_KEYVAULT_URL` and `CROSS_TENANT_CERT_NAME`.

Every `az` call is checked: if your sign-in has expired or a role is missing, the script stops with the failing command instead of continuing. It is idempotent, so re-run it after fixing the cause. If you use a certificate, **renew it before it expires** (Key Vault can e-mail its contacts 30 days before): create a new version in the vault and re-run the script to add its public key to the app.

> ⚠️ **Never add Power BI or Fabric API permissions with admin consent to this app.** The Fabric admin APIs then reject the service principal with 401. The default (no permissions) is correct. One app serves any number of Fabric tenants.

Portal equivalent: **Entra ID** > **App registrations** > **New registration** > *Accounts in any organizational directory* > **Register**; then **Certificates & secrets** > **Federated credentials** > **Add credential** > scenario **Managed Identity** > the identity of the agent ([Learn](https://learn.microsoft.com/entra/workload-id/workload-identity-federation-config-app-trust-managed-identity)). For the certificate: **Key Vault** > **Certificates** > **Generate/Import** (self-signed, content type PEM) > **Download in CER format**; back in the app, **Certificates & secrets** > **Certificates** > **Upload certificate**; finally **Key Vault** > **Access control (IAM)** > *Key Vault Secrets User* for the SRE Agent managed identity.

### Step B2 - Tenant B: create the service principal and grant read-only access

Send the Fabric admin of tenant B the `FEDERATED_APP_CLIENT_ID` and the grant script. They run:

```powershell
./grant-fabric-finops-access.ps1 `
    -FabricTenantId <TARGET_FABRIC_TENANT_ID> `
    -SubscriptionId <CAPACITY_SUBSCRIPTION_ID> `
    -AppClientId    <FEDERATED_APP_CLIENT_ID>
```

With `-AppClientId` the script first creates the app's **service principal in tenant B** (`az ad sp create --id <appId>`, equivalent to admin consent with no permissions), then performs the same 4 steps as Option A (group, tenant settings, workspace Viewer, Reader + Cost Management Reader) for that service principal. Creating that service principal needs **Cloud Application Administrator** or **Application Administrator** in tenant B ([Learn](https://learn.microsoft.com/entra/identity/enterprise-apps/create-service-principal-cross-tenant)), in addition to the roles of Option A.

Alternative to create the service principal: a Global Administrator of tenant B opens `https://login.microsoftonline.com/<TARGET_FABRIC_TENANT_ID>/adminconsent?client_id=<FEDERATED_APP_CLIENT_ID>` and accepts.

> ⏱️ **Wait about 15 minutes** for tenant settings to propagate.

### Step B3 - Verify the chain

- **Tenant B > Entra ID > Enterprise applications** > `sre-agent-fabric-cross-tenant-bridge` exists; **Groups** > `sg-sre-agent-fabric` > Members contains it.
- **Tenant B > subscription > Access control (IAM) > Role assignments**: the app has *Reader* and *Cost Management Reader*.
- After step 3 and 4, the **Test playground** of the tool (step 4, screenshot `newui-playground.png`) with `operation=summary` and `view=coverage` returns `"auth_mode": "cross_tenant"`, the source *Credential of the other tenant* with status `ok` (*Signed in with the federated credential*) and the other sources with status `ok`.

---

## Step 2b - Optional: let the report read group members (both options)

The section **Access and use by group** always shows which groups and people have access to each workspace and item. To also know **who belongs to each group**, what **each member used** and which **accounts are new**, the identity needs two read-only Microsoft Graph application permissions in the Fabric tenant:

| Permission | Why |
|---|---|
| `GroupMember.Read.All` | Members of each group with access, including nested groups |
| `User.Read.All` | Creation date of each member, to say which accounts are new in the period |

A **Global Administrator** or **Privileged Role Administrator** of the Fabric tenant (activate it first if it is eligible in PIM) runs, in PowerShell or Azure Cloud Shell:

```powershell
# Option A - same tenant
./grant-graph-read-permissions.ps1 -FabricTenantId <TENANT_ID> -PrincipalObjectId <UAMI_OBJECT_PRINCIPAL_ID>

# Option B - cross-tenant (in tenant B, after step B2)
./grant-graph-read-permissions.ps1 -FabricTenantId <TARGET_FABRIC_TENANT_ID> -AppClientId <FEDERATED_APP_CLIENT_ID>
```

The script is idempotent (`-DryRun` shows what it would do) and assigns the two Graph app roles directly to the service principal. Nothing is added to the app registration and no write permission is granted. **Admin consent in the portal does not work here**: the app declares no API permissions on purpose, so there is nothing to consent; the script is the way to grant them. Wait 10-15 minutes before the next run.

**In Cloud Shell**, if a permission is missing, the script asks you to sign in once more with a code: the sign-in that comes with Cloud Shell can read Microsoft Graph, but it cannot grant permissions. Then Cloud Shell goes on with the subscription that you had. Some organizations block sign-in with a code; if yours does, run the script from PowerShell on your computer.

Portal equivalent for Option A (managed identity): not available in the portal UI; use the script or Microsoft Graph PowerShell `New-MgServicePrincipalAppRoleAssignment`.

## Step 3 - Configure the tool (the constants)

Open [`generate-fabric-chargeback-report.py`](generate-fabric-chargeback-report.py) and edit **only** the `CONFIGURE` block at the top of `main()`:

```python
MANAGED_IDENTITY_CLIENT_ID = "<SRE_AGENT_UAMI_CLIENT_ID>"   # both options: UAMI Client ID
FEDERATED_APP_CLIENT_ID    = "<FEDERATED_APP_CLIENT_ID>"    # Option B only: printed by setup-cross-tenant-app.ps1
TARGET_FABRIC_TENANT_ID    = "<TARGET_FABRIC_TENANT_ID>"    # Option B only: tenant where Fabric lives
CROSS_TENANT_CERT_KEYVAULT_URL = ""   # Option B with a certificate: printed by setup-cross-tenant-app.ps1
CROSS_TENANT_CERT_NAME = ""           # Option B with a certificate: printed by setup-cross-tenant-app.ps1
LOCAL_TIMEZONE = "Europe/Madrid"      # both options: time zone shown next to UTC in pause recommendations
# Optional. Without changes, the tool finds everything that its identity can read.
SUBSCRIPTION_IDS = []
WORKSPACE_IDS = []
READ_ONELAKE = True
READ_GROUP_MEMBERS = True
AGENT_ACCESS_GROUP = "sg-sre-agent-fabric"
READ_SECONDS = 180
```

| Constant | Option A - same tenant | Option B - cross-tenant |
|---|---|---|
| `MANAGED_IDENTITY_CLIENT_ID` | UAMI **Client ID** | UAMI **Client ID** |
| `FEDERATED_APP_CLIENT_ID` | Leave the placeholder (or `""`) | App client ID from step B1 |
| `TARGET_FABRIC_TENANT_ID` | Leave the placeholder (or `""`) | Tenant B ID |
| `CROSS_TENANT_CERT_KEYVAULT_URL` | Leave `""` | Leave `""`. Only with a certificate, the vault URL from step B1, e.g. `https://<vault>.vault.azure.net` |
| `CROSS_TENANT_CERT_NAME` | Leave `""` | Leave `""`. Only with a certificate, its name from step B1 (`sre-agent-fabric-cross-tenant`) |
| `LOCAL_TIMEZONE` | Your IANA time zone, e.g. `Europe/Berlin` | Same |

The rest are optional and the same in both options:

| Constant | Default | When to change it |
|---|---|---|
| `SUBSCRIPTION_IDS` | Every subscription that the identity can read | To read only some. With more than ten, the cost is read only where there is a capacity now, and the report says how many were left out. If a capacity was deleted in the period, list its subscription here. If Fabric has a paid capacity in a subscription that is not here, the report says that its cost is missing |
| `WORKSPACE_IDS` | Every workspace | To limit Spark, OneLake, access and group members to some workspaces. The inventory and the activity log always cover the whole tenant |
| `READ_ONELAKE` | `True` | `False` to never ask for OneLake sizes |
| `READ_GROUP_MEMBERS` | `True` | `False` to never ask Microsoft Graph for group members |
| `AGENT_ACCESS_GROUP` | `sg-sre-agent-fabric` | If you gave another name to the group of step A2. It is left out of the use by group |
| `READ_SECONDS` | `180` | In a very large tenant, when the report says that the time to read was not enough. Set the **Timeout** of the tool to this value plus 120. `deploy.ps1` does it for you |

**Your own brand (optional).** The `BRAND` block, right below, has the name, the logo, the fonts and the colors of the report. A version for your company changes only that block:

| Constant | What it is |
|---|---|
| `BRAND_NAME` | The name in the header or, with a logo, the text that a screen reader says |
| `BRAND_LOGO` | The code of an SVG, or an address that starts with `data:image`. It takes the place of the name |
| `BRAND_FONTS` | The font of the text and of the titles, and the `@font-face` rules if you embed them |
| `BRAND_COLORS` | Each color says where it goes. The background of the summary can be dark or light: the colors of its warnings follow it |

The footer always says that Azure SRE Agent made the report. The colors of the types of use do not change, because color-blind readers can tell them apart.

![The CONFIGURE block in the Code tab: the constants and which ones each option fills in](images/newui-code-config.png)

*The `CONFIGURE` block in today's **Code** tab (`newui-code-config.png`, the guide file with its placeholders; the optional constants are below these): **(1)** `MANAGED_IDENTITY_CLIENT_ID`, the UAMI Client ID, required in both options; **(2)** `FEDERATED_APP_CLIENT_ID` and `TARGET_FABRIC_TENANT_ID`, only for cross-tenant (Option B) - leave the placeholders for same tenant; **(3)** `CROSS_TENANT_CERT_KEYVAULT_URL` and `CROSS_TENANT_CERT_NAME`, only if Option B uses a certificate - leave them `""` in any other case. The comments of the picture are from an earlier version. Keep these values in your private deployment copy, never in a public repository.*

## Step 4 - Create the Python tool

**Build + configure → Agent Canvas → Create ▾** (the drop-down arrow next to **Create**; the button itself opens **Create a custom agent**) **→ Tool › → Python tool**.

![Build + configure > Agent Canvas > Create ▾ > Tool > Python tool](images/newui-menu.png)

*(1) **Build + configure** (left menu, formerly Builder); (2) **Agent Canvas**; (3) the arrow beside **Create**; (4) **Tool ›**; (5) **Python tool**.*

Fill in the **Code** tab with the values from [`subagent-instructions-and-prompts.md` > Python tool settings](subagent-instructions-and-prompts.md#python-tool-settings):

| Field | Value |
|---|---|
| Tool Name | `generate-fabric-chargeback-report` (33 characters; the field accepts 36 at most) |
| Description | Copy from the settings table |
| Timeout (seconds) | **300** (the default is 120) |
| Code | The whole `.py` file, with the constants from step 3: click in the editor, `Ctrl+A`, paste |

There is no *Requirements* field: the packages in [`requirements.txt`](requirements.txt) are already in the SRE Agent Python runtime. A new agent takes about 5 minutes to have them.

![Create a Python tool, Code tab: name, timeout, description and code](images/newui-code.png)

*(1) **Tool Name** (the narrow field cuts it on screen); (2) **Timeout (seconds)**: type 300 (the picture shows the value of version 5); (3) **Description**; (4) the complete file pasted in the **Code** tab (top shown); (5) **Create tool**, grey until a **Test** has run.*

Open the **Identity** tab and leave **Enable Azure Identity** **OFF**: the tool authenticates itself with the constant `MANAGED_IDENTITY_CLIENT_ID` (`ManagedIdentityCredential`), in both options. Do not switch it on to look: it inserts four lines at the top of the code, and they stay there.

![Identity tab: leave Enable Azure Identity off](images/newui-identity.png)

*(1) **Identity** tab; (2) **Enable Azure Identity** **Off**.*

The 6 parameters are detected from the `main()` signature; there is no parameter editor. All are optional ([`tool-parameters.schema.json`](tool-parameters.schema.json)):

| Parameter | Default | Allowed values | Meaning |
|---|---|---|---|
| `operation` | `report` | `report`, `summary`, `self_test` | `report` writes the 4 files (60-120 s); `summary` answers one question; `self_test` does the same with **simulated data** |
| `period` | `last_30d` | `last_30d`, `last_14d`, `last_7d` | Closed UTC days. Today is not included |
| `identities` | `masked` | `masked`, `visible` | `visible` only when the user explicitly asks and the recipient is authorized |
| `view` | `overview` | See the table below | With `summary` or `self_test`: the question to answer |
| `limit` | `15` | `1` to `50` (whole number) | Rows of a view |
| `data` | `recent` | `recent`, `now` | With `summary`, in a chat: `recent` uses the data of its last report or question, if the period is the same and it has less than one hour. `now` reads the sources again |

| `view` | It answers |
|---|---|
| `overview` | Verdict, summary, three actions and the main workspaces |
| `actions` | What to do, in order, with the value, the evidence and the owner |
| `changes` | Why the cost changed, and who started, paused or resized the capacity outside the routine |
| `capacity` | Hours on, pause times, reservation and size |
| `meters`, `daily` | Cost by meter; cost and hours on by day |
| `chargeback` | Cost by workspace, and what is not allocated |
| `people`, `groups` | Who uses Fabric; what each group used and can open |
| `items` | Most used items, and Spark notebooks |
| `governance` | Capacities, refreshes, unchanged items and tenant settings |
| `coverage` | Status of every source |

In **Test playground** the boxes start empty, and an empty box takes the default value. Type `summary` in **operation** and `coverage` in **view**, and click **Test**. The answer has `auth_mode` and the status of every source, so it confirms the permissions before you go further. To test without permissions, type `self_test` in **operation**. Then **Create tool**: it stays grey until a test has run.

![Test playground: the parameters typed and Test](images/newui-playground.png)

*(1) **Test playground**; (2) **Test**; (3) `operation`; (4) `period`; (5) `identities`; (6) **Create tool**, grey until the test has run. The pictures of the portal show version 5 of the tool: today there are three more boxes, **view**, **limit** and **data**.*

> **Outbound access.** New agents can start in **Limited** outbound mode, which allows only a list of hosts. The tool also calls `prices.azure.com` (price per CU and reservations) and `onelake.dfs.fabric.microsoft.com` (OneLake size), and neither is in the default list. In the Azure portal, open the agent, then **Settings** > **Workspace configuration** > **Networking**. If the mode is **Limited**, add both hosts ([Learn](https://learn.microsoft.com/azure/sre-agent/configure-network-controls)). The [one-command deployment](#deploy-everything-with-one-command-iac) adds them for you.

## Step 5 - Create the skill

**Build + configure → Agent Canvas → Create ▾ → Skill**. Paste [`SKILL.md`](skills/fabric-chargeback-live/SKILL.md) into the editor **first**: **Name** `fabric-chargeback-live` and **Description** are filled in from its front matter (the same values as [Skill settings](subagent-instructions-and-prompts.md#skill-settings)). This `SKILL.md` already lists the tool under `tools:`, so the tool chip appears as soon as you paste.

![Create skill: SKILL.md pasted, Name and Description filled in](images/newui-skill.png)

*(1) paste SKILL.md first; (2) **Name** and (3) **Description**, filled in from the front matter; (4) **Choose tools**, next to the tool chip.*

Then open **Choose tools** to check the selection: search `generate-fabric-chargeback-report`, expand the **PythonFunctionTool (n)** group and leave **only** this tool ticked; **Close panel**.

![Choose tools: search and select the Fabric tool](images/newui-skill-tools.png)

*(1) Search the tool; (2) expand the **PythonFunctionTool** group (do not tick the group); (3) **only** this tool ticked; (4) **Close panel**.*

![Create skill ready: tool chip and tools line](images/newui-skill-chip.png)

*(1) Tool chip; (2) `tools:` with `generate-fabric-chargeback-report` in the front matter; (3) **Create**.*

## Step 6 - Create the restricted subagent

**Build + configure → Agent Canvas →** the **Create** button (it opens **Create a custom agent**; **Create ▾ → Custom agent** opens the same form):

- **Custom agent name:** `fabric-chargeback-live`.
- **Description:** optional. It tells the main agent when to hand work to this specialist; you can leave it empty, because this guide calls the specialist with `/agent`.
- **Instructions:** paste the block from [Copy-ready subagent instructions](subagent-instructions-and-prompts.md#copy-ready-subagent-instructions).

![Create a custom agent: name, optional description and instructions](images/newui-agent.png)

*(1) **Custom agent name**; (2) **Description**, optional, left empty; (3) paste the instructions block; (4) **Choose skills**. **Choose tools** is further down the form.*

**Choose skills** > only `fabric-chargeback-live`; **Choose tools** (scroll down) > only `generate-fabric-chargeback-report` (search, expand **PythonFunctionTool**, tick the tool, **Close panel**). Selecting them overrides the global defaults, so the subagent cannot use anything else. **Create**.

To keep the [report in the portal](#the-report-in-the-portal), also search and tick the built-in tools `ListReports` and `SaveReport`, if your portal lists them (they are not in the picture). Without them everything else works the same. The one-command deployment adds them for you.

![Create a custom agent: only this skill, only this tool, Create](images/newui-agent-chips.png)

*(1) Only this skill; (2) only this tool; (3) **Create**.*

## Step 7 - First run in chat

**New chat** > type `/agent fabric` > pick **fabric-chargeback-live**: the composer shows the chip **Agent: fabric-chargeback-live** (shortened on screen; typing `@` no longer opens a picker). Skills are listed as slash commands too, so typing `/fabric-chargeback-live` straight away offers the skill of the same name, not the specialist: type `/agent` first.

![Chat: pick the subagent with /agent](images/newui-chat-pick.png)

*(1) `/agent` and the subagent name (`fabric` is enough to filter the list); (2) select **fabric-chargeback-live**.*

Ask (the agent answers in English unless you write in another language; the report is always in English):

```text
Genera el informe FinOps de Fabric de los últimos 30 días.
```

```text
Generate the Fabric FinOps report for the last 30 days.
```

For a capacity created in the last few days, such as the [demo from scratch](#demo-from-scratch-sre-agent-and-fabric-in-one-tenant), ask for the last 7 days instead.

![Chat: Agent chip, prompt and Send](images/newui-chat-ready.png)

*(1) Chip **Agent: fabric-chargeback-live**; (2) prompt; (3) **Send**.*

After 1-2 minutes the agent answers on one screen: the verdict, the summary, the three first actions with their owner, the main workspaces of the chargeback, what could not be read (if anything) and the links to **4 files**. If the cost is not known because an access is missing, the answer starts with that and with who has to approve it. Ask for the detail and it uses the matching view. For one hour it answers with the data of that report, and says what time it is from. To read the sources again, ask for new data.

| File | Content |
|---|---|
| `fabric-finops-<stamp>.html` | Single-file interactive report: inline SVG, no external dependencies, print and mobile ready |
| `fabric-finops-<stamp>-snapshot.json` | Every figure, action and source status - for automation and month-to-month comparison |
| `fabric-finops-<stamp>-chargeback-by-workspace.csv` | Chargeback per workspace (direct cost, share of unused capacity, total) for Excel |
| `fabric-finops-<stamp>-daily-cost-by-meter.csv` | Daily cost per meter, to reconcile with the invoice |

Open the HTML and go to the **Coverage** section: every source should be **Read** (or *Optional, not granted*). Any **Not read**, **Denied**, **Partial**, **Capacity paused** or **Permission pending** has its cause in [Troubleshooting](#troubleshooting).

![Coverage section with the status, records and time of each source, with simulated data](images/12-coverage.png)

*Coverage section: status, HTTP code, records and time of each source. With simulated data, the status says* Simulated*.*

### The report in the portal

A [Live Report](https://learn.microsoft.com/azure/sre-agent/live-reports) (preview) keeps the last report one click away, on the **Live Reports** page of the portal. After each report with live data, the subagent saves the same page there with the name *Fabric FinOps report, last 30 days (fabric-chargeback-live)*. The next run updates it instead of adding another one. It recognises its own report by the name and a fixed description, so it never replaces one that somebody else made. Each period has its own report, so a weekly one does not replace the monthly one.

- **Who can open it:** people with the role **SRE Agent Standard User** or **SRE Agent Administrator** on the agent. *Copy link to report* gives you a link for them.
- **People are always masked in it.** A report with `identities=visible` is never saved in the portal.
- **It looks like the file**, without the print, download and copy buttons, because the viewer of the portal blocks them. Use the HTML file for them.
- **Its data is the one of the last run.** *Reload* does not run a new one: ask for it in the chat, or wait for the scheduled task.
- **It is an extra.** The subagent uses the built-in tools `ListReports` and `SaveReport`. If one is missing or fails, you get the report as usual and the answer says that the report in the portal was not updated.
- **A demo does not replace it.** After a `self_test` the agent saves the report only if you ask, with another name.

The conversion is shared with other cases: [`shared/live-report`](../shared/live-report/README.md).

## Step 8 - Schedule the monthly report

**Automation → Create ▾ → Scheduled task** with the values from [Scheduled monthly automation](subagent-instructions-and-prompts.md#scheduled-monthly-automation-0-7-2---utc):

| Field | Value |
|---|---|
| Task name | `Monthly Fabric FinOps and chargeback report` |
| Response subagent | `fabric-chargeback-live` |
| Task details | The [scheduled task prompt](subagent-instructions-and-prompts.md#scheduled-task-prompt) |
| Frequency | **Monthly**, **Day of month** **2**, **Time of day** = 07:00 UTC in the portal's local zone (the label shows it, e.g. *Time of day (GMT+1)* → 8:00). Cron `0 7 2 * *`; to enter it exactly in UTC, choose **Custom cron** instead |
| Message grouping for updates | **New chat thread for each run** |
| Agent autonomy level | **Autonomous (Default)** (the tool is read-only) |

Day 2 gives Cost Management the 24-48 h it needs to publish the last days of the previous month. A weekly variant (`0 7 * * 1`) is in the same file. **Choose an hour when the capacity is usually on:** Fabric gives the Spark sessions only then, and without them the report has no pause saving.

![Create scheduled task: monthly, day 2, 8:00 local = 07:00 UTC](images/newui-task.png)

*(1) **Task name**; (2) **Response subagent** `fabric-chargeback-live`; (3) **Task details** with the scheduled task prompt; (4) **Monthly**, **Day of month** **2** and **Time of day** 8:00 in GMT+1, which equals 07:00 UTC; (5) **New chat thread for each run**; (6) **Create task**.*

## Step 9 - Read the report, section by section

> The report, the CSVs and the snapshot are in **English**. All these pictures come from the **demo with simulated data**: a fictional company with an F64 capacity. By default the report masks people: *Person 002* is the same person in the whole report, and nobody can tell who.

**View it yourself:** [open the sample report](https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/sample-report/fabric-finops-simulated.html) in your browser (GitHub Pages). GitHub itself shows HTML as source: to keep a copy, open [`sample-report/fabric-finops-simulated.html`](sample-report/fabric-finops-simulated.html), click **Download raw file**, and double-click it. One file, no dependencies. To see figures of a real tenant, open the [anonymized run of version 5.2](https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/sample-run/fabric-finops-20261106T095840Z.html).

### 9.1 Summary - the real cost

![Summary](images/01-summary.png)

The opening screen leads with the answer: the cost, the hours on, how much of what was paid for was used, why the cost changed and the possible saving. The verdict is *Action required* when half of the cost or more is capacity that no work used, *Review recommended* when it is 20 % or more, or when there is a saving or a risk to act on, and otherwise *On track*. If the cost is not known because the agent lacks an access, it is *Access needed*, with who has to approve it. If it is not known for another reason, such as a cost that Azure has not published yet, it is *Partial view*. When Fabric has a paid capacity that the agent cannot read, the total says which one it does not include, the first action says how to include it, and the verdict is never *On track*: it is *Partial view* if there is nothing else to act on. It is the same before a Fabric administrator approves the agent: the total is the one of the subscriptions that it reads, the report says that other capacities are not known, and the first action is that approval. Below, where the cost goes and five key figures. When the last days can still change, the cost says so. The top bar has a **Print / PDF** button (A4, colours kept, page footer with title and date).

### 9.2 FinOps actions - what to do, with amount, evidence and owner

![Actions](images/02-actions.png)

Actions in order, with one filter button per type: saving, avoidable cost, scenario, check, risk and governance. If the cost is not known because an access is missing, the approvals go first, each one with the role that can give it. Each one has its value, why, the evidence, the source and its **owner**. Savings overlap: an alternative replaces another action, so never add them up.

The owner comes from the tags that you already have, and the report says **which one**: *Owner: data-platform (tag owner of resource group rg-fabric-prod)*.

- It looks for a tag that names an **owner** (`Owner`, `BusinessOwner`, `Responsable`, `Propietario`...); without one, a **team**; without it, a **cost center**; and last, a **department**. Names are compared without accents, case or separators.
- It looks first on the capacity, then on its resource group and last on its subscription.
- For something inside a workspace, such as a notebook or a refresh, it is the group that administers that workspace.
- `TBD`, `none`, `unknown` and similar values do not count.
- **People stay hidden.** An owner tag can have any name, so it is shown only if all its words are usual ones for a team (*Data platform*, *equipo de datos*, *BI*) or if it is the name of a group with access. Somebody of the tenant appears with the alias of the rest of the report (*Person 002*), and any other value as *Owner 003*. The report says which tag it is, without the name that some tags have in their own name, so whoever has access can read it. A tag for a team, a cost center or a department is shown, without the addresses and the people in it.

If nothing names an owner, it says *No owner in the tags*. It never guesses.

### 9.3 Where the money goes - cost breakdown

![Cost breakdown](images/03-costs.png)

Daily cost per meter, cost per type of use with the workspaces that generate it, monthly trend (12 months), Fabric's share of the subscription, and the full meters table. The last two days are lighter, because Azure can still change them.

### 9.4 Why the cost changed

![Why the cost changed](images/04-why-it-changed.png)

The settled days of the period against the same weekdays just before. The difference is split in this order: **hours on**, **size** of the capacity and **price** per CU-hour, plus OneLake storage, overage and other capacities when they matter. The comparison is complete when the capacity is at least 14 days old with `last_7d`, 28 with `last_14d` and 58 with `last_30d`. With a newer one, the report says when it was created.

Below, only what was different from the usual routine, with who and when: a change of size, a capacity created in the period, a night without pause (at least 3 hours and 25 % more than usual) and a start by somebody who does not usually do it. The size is confirmed with the CU-hours of the bill. In the demo, one person moved the capacity from F32 to F64 on 9 November, and that explains 1,644 of the 1,833 USD.

### 9.5 Hours on and hours used

![Hours on and hours used](images/05-hours-on.png)

Each day hour by hour: when the capacity was on, when people and jobs used it, and how long it stayed on after the last activity. Then what a fixed pause would avoid (17:00 to 23:00 UTC), with the days on which it would have affected work. A day without activity data is never treated as idle.

### 9.6 Who uses it

![Who uses it](images/06-who-uses-it.png)

People and applications (masked by default), the most used items and a day × hour activity heat map. The operations of administrators and the agent's own reads do not count.

### 9.7 Chargeback by workspace

![Chargeback by workspace](images/07-chargeback-by-workspace.png)

Direct cost + proportional share of the unused capacity = total, plus what is not allocated. The workspaces and the part not allocated always add up to the cost of the period.

The bill of each capacity goes only to the work that ran on it. Fabric says where each Spark session and most of the operations ran. For the rest, it is the capacity where the workspace is now. So:

- A workspace that moved keeps the cost of what it did before.
- The work on a trial, on Pro or on Premium Per User takes no part of the bill. It is counted in *Who uses it*, and it says *not on a paid capacity* instead of a cost.
- The cost of a capacity that somebody deleted stays as not allocated, with its name.

Then the Spark notebooks, with their time, failures and cost. Also exported to the chargeback CSV.

### 9.8 Access and use by group

![Access and use by group](images/08-access-by-group.png)

Groups and people with a role on each active workspace or a permission on each item, read from the admin APIs. **Cost of its use** is the cost of what the group's members did on the workspaces and items that the group can open (same allocation as the chargeback). **Cost of what it can open** is the cost of everything that the group can reach: it is not use. A person in several groups counts in each one, so groups are never added together. *People with access* adds who has access but no recorded activity, and which accounts are new.

![Detail of a group: resources that its members used and the use of each member](images/08b-group-detail.png)

*Open a group to see which resources its members used and what each member used. The technical group that gives the SRE Agent its read access (`sg-sre-agent-fabric`) is never shown as a business group.*

### 9.9 Reservation and size

![Reservation and size](images/09-reservation-and-size.png)

Cost per year of pay-as-you-go against a 1-year and a 3-year reservation, the time on from which each one pays off, and the smaller sizes with their average load and the load of the busiest day. When the price in your bill is far below the public one, the report warns that a reservation probably covers the capacity: then it recommends no reservation and promises no saving from a pause.

### 9.10 Governance

![Governance](images/10-governance.png)

Capacities (state, tags, trial), items by type, OneLake sizes, failed / stale refreshes, items untouched for 90+ days and sensitive tenant settings.

### 9.11 Questions and coverage

![Questions to ask the agent](images/11-questions.png)

Ready-made questions for the agent, and the [coverage](#step-7---first-run-in-chat) of every source, with the method and the limits. The report is responsive:

<details>
<summary>Mobile view</summary>

![Mobile view](images/13-mobile.png)

</details>

## How each figure is calculated

| Figure | Formula | Source |
|---|---|---|
| Billed cost | Sum of ActualCost for meters of `Microsoft.Fabric/capacities` in the closed days of the period. If Azure gives no cost at all, it is 0 only when no capacity could have one: Fabric lists none in another subscription, and the one that the agent can read was not on. Otherwise it is *not known*, never 0. If only a part of the paid capacities is there, the total names the ones that are missing. If Fabric has not given its list, the total says that other capacities are not known | Cost Management + Fabric capacities + Activity Log |
| Settled days | All but the last two closed days. The use, the pause, the size, the reservation, the price, the days with almost no use and the change of the cost use only these, because the cost and the activity of the last days can still change. The total has every day, and a note when one of the last two costs far more or less than its hours on explain | Cost Management + Activity Log |
| On without use | The **Compute Pool** meter. Fabric bills the full capacity per hour; what no workload uses appears as Compute Pool | Cost Management |
| CU-h paid vs used | Paid = CU-h of all the capacity meters. Used = the same without Compute Pool | Cost Management |
| Hours on | Intervals between a start (`resume`) and a pause (`suspend`) in the Activity Log. A capacity created during the period counts from its creation. With no start or pause in the period, a running capacity counts the whole period, unless somebody started it today. Compared with the billed CU-h of each day | Activity Log + Cost Management |
| Change of the cost | Settled days against the same weekdays just before (28, 14 or 7 days). Hours on = difference in hours × size and price before. Size = difference in size × hours now × price before. Price = difference in price × CU-h now. The reasons always add up to the difference | Cost Management + Activity Log |
| Size of each day | Billed CU-h ÷ hours on, confirmed by three days in a row, without the overage. The Activity Log says who changed it and when, if the bill of those days agrees with that moment: a change of tags is recorded in the same way. If two people could have done it, the report names nobody. A change of size of the last two days appears without who and when, until its bill settles | Cost Management + Activity Log |
| Out of the routine | On at least 3 h and 25 % longer than the median interval, or started by somebody who does not usually do it (at least five starts, and 60 % of them by the same one) | Activity Log |
| Time on after the last activity | For each interval, from the last activity (activity log or Spark) to the pause | Activity Log + activity + Spark |
| Pause saving | (time on after the last activity − 1 h of margin) × price per hour, × 30 ÷ settled days. Only intervals that ended in a settled day and whose days have complete activity data count | Above |
| Fixed-time pause | Hours avoided, and days on which work would be affected, with a pause at 17, 18 … 23 h UTC | Same |
| Price per hour | What you paid per CU-h × size of the capacity. The public price is only used when there is no cost to read | Cost Management, then Retail Prices |
| Reservation | Break-even = annual price of the reservation ÷ (pay-as-you-go × 8,760 h). It pays off only if the time on of the settled days is above it | Retail Prices |
| A reservation probably covers it | The price in the bill is below 60 % of the public one, or the hours on have no cost | Cost Management + Retail Prices |
| Size scenarios | Average CU used per hour on, and of the busiest day, divided by the CU of each smaller size | Cost Management (CU-h) |
| Chargeback | The bill of each capacity, split among the work that ran on it: each meter by its own real usage - **Spark:** seconds of each session; **AI:** Copilot / Data Agent requests; **Real-Time, Warehouse, Power BI, Data Factory:** operations. The unused capacity, in proportion to the direct cost. Storage, transactions, deleted workspaces and deleted capacities stay **not allocated**. The work on a trial, on Pro or on Premium Per User takes no part of the bill. Neither does the work on a capacity whose bill was not read, and its own cost is *not known* | Cost Management + activity + Spark |
| Cost of the use of a group | Sum, over its members, of their allocated cost on the workspaces and items that the group can open (same allocation as the chargeback, share of unused capacity included). Not additive across groups | Activity + access + Graph members |
| Cost of what a group can open | Chargeback total of the workspaces where the group has a role + allocated cost of the items shared with it | Chargeback + access |
| Paused capacity to decide on | It has no workspaces and no cost in the period. To be paused when the report runs is not enough: it could be in use every day | Azure and Fabric capacities + Cost Management |
| Without activity | Access, and no operation and no Spark session in at least 14 days with complete data. *Not known* if the person can run Spark in a workspace where it was not read | Access + activity + Spark |
| Owner | The tag that names an owner or, without one, a team, a cost center or a department, on the capacity, its resource group or its subscription. Inside a workspace, the group that administers it | ARM tags + access |

## Troubleshooting

| Symptom in *Coverage* or in the answer | Cause | Fix |
|---|---|---|
| *The agent is new and is still preparing Python* | A new agent takes about 5 minutes to have the Python packages that the tool needs | Ask again in 5 minutes. There is nothing to install |
| The run is cancelled: *Call canceled by the client* | In its first minutes, a new agent can cancel a run while it prepares Python. Seen once, with [case 15](../15-azure-finops-monthly-review/README.md) | The agent can repeat it by itself, as it did then. If it does not, ask again in 5 minutes |
| Verdict *Access needed* | The agent cannot read Fabric, the subscription of the capacity, or both | The first actions of the report say which approval is missing, who can give it and how. 15 minutes after it, ask for new data |
| The total is *without* a capacity, such as “without prod (F64)” | Fabric lists that paid capacity, but the agent cannot read its subscription, or `SUBSCRIPTION_IDS` leaves it out | Run `grant-fabric-finops-access.ps1` with that subscription, as the first action says. If `SUBSCRIPTION_IDS` has a list, add it there too. Then ask for new data |
| *Other capacities are not known* | Fabric has not given the list of its capacities, so there can be more in other subscriptions | Approve the agent identity, as the first action says. If Fabric failed, ask for new data later |
| A group or a person has *not on a paid capacity* instead of a cost | Their work ran on a trial, on Pro or on Premium Per User, and no capacity bill pays for it | Nothing to fix. If a workspace should be on the paid capacity, a capacity administrator can move it in Fabric |
| Admin APIs **401/403** (capacities, workspaces, items, activity) | Tenant setting *read-only admin APIs* does not include the group, has not propagated yet, or (Option B) the app has Power BI / Fabric API permissions with admin consent | Re-check step A2 / B2 setting 2, wait 15 min, remove any Power BI / Fabric API permission from the app |
| Spark **403** | Tenant setting *call Fabric public APIs* missing for the group, or the identity is not on the workspace | Re-run the grant script, or add the group as Viewer in **Manage access** |
| Cost **429** - *The billed cost is not available* | Cost Management limits the requests per subscription | Temporary. The tool waits as long as Azure asks, if it has time. In a few minutes, ask for new data or for another report. Meanwhile hours, activity, pause saving (at the public price) and governance still show, and amounts are `null`, never an invented 0 |
| Cost **403** | Missing **Cost Management Reader** | Re-run the grant script with that `-SubscriptionId` |
| No cost for the last day or two, or *Azure has not given the cost of the hours that the capacity was on* | Cost Management publishes each day 24-48 h after it ends | Expected, for example with a capacity created yesterday. Hours on, activity and Spark already show; ask again the next day |
| *The capacity is not in the subscription that the agent can read*, or no capacity was found | The capacity is in a subscription that the identity cannot read, or it is a trial capacity, which has no bill | Run the grant script again with that subscription in `-SubscriptionId`, or `deploy.ps1` with `-CapacitySubscriptionIds` |
| Subscriptions **Permission pending** | The identity has no role on any subscription | Give it **Reader** and **Cost Management Reader** on the ones with capacities (grant script, step A2) |
| Hours on not known (*The Activity Log was not read completely*) | Missing **Reader** on the subscription | Re-run the grant script |
| *The time to read the data was not enough* | A very large tenant, or a slow source | Raise `READ_SECONDS` ([step 3](#step-3---configure-the-tool-the-constants)) and the timeout of the tool to that value plus 120 |
| *The last 2 days can still change*, or a day *shows 200% of what its hours on explain* | Azure is still processing the cost of those days, and can repeat or miss a part for some hours | Nothing. Those days are in the total and in no conclusion. Run the report again the next day |
| *A reservation probably covers this capacity* | The price in the bill is far below the public one | Expected with a reservation: it is billed apart, and a pause saves only what it does not cover |
| *No owner in the tags* | Neither the capacity, nor its resource group, nor its subscription has a tag that names an owner, a team, a cost center or a department | Add `Owner` to the resource group of the capacity |
| The answer says that the report in the portal was not updated | The subagent lacks `ListReports` or `SaveReport`, or there is already a report with that name and another description | Run the one-command deployment again or add the tools in [step 6](#step-6---create-the-restricted-subagent). On **Live Reports**, delete the other report (SRE Agent Administrator); the next run creates its own |
| *Spark was not read in N other workspaces of this capacity* | The identity is not Viewer there, usually because the workspace is newer than the grant | Run the grant script again. Until then, the cost of Spark there is not known, and the pause saving could affect a session that the report does not see |
| OneLake sizes **Optional, not granted** | They need Contributor (or Viewer + OneLake *ReadAll*) | Nothing, or `-WorkspaceRole Contributor` in the grant script if you want the sizes |
| Public prices or OneLake **Not read** while the other sources are fine | The agent's outbound access is **Limited** and `prices.azure.com` or `onelake.dfs.fabric.microsoft.com` is not allowed | Add both hosts in **Settings** > **Workspace configuration** > **Networking** ([step 4](#step-4---create-the-python-tool)) |
| Activity log **Partial**, *the limit of 200 requests an hour was reached* | The activity API accepts [200 requests an hour](https://learn.microsoft.com/rest/api/power-bi/admin/get-activity-events) and gives each day in pages. A small tenant with about 6,000 operations needed 117 for 27 days. The tool reads the newest days first, and the report says how many it has | Run it again in an hour if another run had used part of them, or ask with `last_7d`. The questions in the chat of a report spend none of them, because they use its data |
| An answer does not show what you have just changed (a role, a setting, a capacity that is on again) | For one hour, the questions of a chat use the data that it already has, and the answer says what time it is from | Ask for new data: *read the Fabric data again*. In the **Test playground**, every test reads the sources |
| Activity data of 27 of 30 days | Fabric keeps 28 days, today included | Expected with 30 days: it is complete coverage. The days without data add no saving |
| Capacity Metrics app *Found, not read* | The app's RLS/SSO model does not allow service principals | Expected. The use is calculated from the CU-h in the bill |
| Option B: every *Read credential* not read (`AADSTS5002723`) | Microsoft Entra ID rejected the federated credential of the agent. It happened in November 2026; in December it worked | Add the second way: run `setup-cross-tenant-app.ps1 -KeyVaultName ...` and fill `CROSS_TENANT_CERT_KEYVAULT_URL` / `CROSS_TENANT_CERT_NAME` |
| Option B: `AADSTS70021` / `AADSTS700213` | The federated credential of the app names another identity | Re-run `setup-cross-tenant-app.ps1` with the Object (principal) ID of the UAMI |
| Option B: *The certificate of Key Vault could not be read (HTTP 403)* | The UAMI lacks *Key Vault Secrets User*, or the vault's public network access is disabled (often by Azure Policy) | Nothing, if the same note says *Signed in with the federated credential*. To use the certificate, re-run the setup script, and enable public access or use an exempted resource group |
| Option B: `AADSTS700027` / `AADSTS7000222` | Certificate public key missing on the app, or certificate expired | Re-run `setup-cross-tenant-app.ps1 -KeyVaultName ...` (it adds the current certificate to the app) |
| Option B: `AADSTS7000229` / app not found in tenant B | Service principal not created in tenant B | Re-run the grant script with `-AppClientId`, or use the admin consent URL |
| Group members **Optional, not granted** | The identity has no Microsoft Graph `GroupMember.Read.All` / `User.Read.All` in the Fabric tenant | [Step 2b](#step-2b---optional-let-the-report-read-group-members-both-options). Until then the report shows what each group can open and its cost |
| `grant-graph-read-permissions.ps1`: *Your account cannot grant Microsoft Graph application permissions* (`Authorization_RequestDenied`) | The Global Administrator or Privileged Role Administrator role is missing or not active | Activate the role (Entra ID > Roles and administrators > My roles), sign in again and run the script again |
| `grant-fabric-finops-access.ps1`: *Your account has no Microsoft Fabric license* (`UserNotLicensed`, or 404 in the workspaces) | Fabric answers this to an account without a license, whatever its role is | Sign in once at [app.fabric.microsoft.com](https://app.fabric.microsoft.com) with that account (the free license is enough), or ask for a license, and run the script again |
| `grant-fabric-finops-access.ps1`: *Service principals can access read-only admin APIs: API update failed* (`Bad Request`) | The group was created in the same run and Fabric does not recognise it yet. The script retries for about 90 seconds | Run the grant script again a few minutes later, or enable the setting for the group in **Admin portal** > **Tenant settings** > **Admin API settings** |
| `grant-fabric-finops-access.ps1` on Windows: *Workspaces: Could not list them* with `'$filter' is not recognized as an internal or external command` | Older copy of the script: `az.cmd` cut the URL at `&` | `git pull` and run the grant script again. It now calls the REST APIs directly |
| A group the customer expects is missing from *Access and use by group* | The group has no role on any workspace and no permission on any item (it may be used elsewhere, e.g. in RLS or an app audience) | Expected: the report lists groups with a Fabric grant. Check the workspace **Manage access** and the item **Manage permissions** |
| Spark or OneLake **Capacity paused**, and *the capacity is paused now* in **Possible saving** | The capacity was paused when the report ran. Fabric gives the Spark sessions and the OneLake sizes only while it is on, and the pause saving needs the sessions: a notebook could have been running | Run the report with the capacity on, or move the monthly task to an hour when it is ([step 8](#step-8---schedule-the-monthly-report)). The cost, the hours, the activity and the access are there |
| 1-year and 3-year reservation cost the same | Some regions list the same per-CU/year price | Real data; the report says so |

## Security and limits

- **Read-only.** Never pauses, resumes or resizes capacities, never changes access, settings or billing. People apply the actions.
- **No secrets in the code** in either option: managed identity (A), or managed identity → federated credential → multi-tenant app (B). If you add a certificate, its private key never leaves Key Vault except into the tool process for the sign-in, and only the managed identity can read it. Tokens, keys and headers are never printed.
- **Least privilege:** tenant settings scoped to one security group; workspace **Viewer** by default; Reader + Cost Management Reader only on the capacity subscriptions. No Fabric Administrator, capacity admin or write role for the identity.
- **People masked by default** in the chat, HTML, JSON and CSV: *Person 001*, *App 001*, *Personal workspace 001*. This includes who changed the capacity and the [owner tags](#92-finops-actions---what-to-do-with-amount-evidence-and-owner). Names of groups, capacities, workspaces and items are shown, unless they are the name or the address of a person.
- **Microsoft Graph is optional and read-only**: `GroupMember.Read.All` and `User.Read.All` only list group members and user creation dates. No directory write permission is ever requested. `identities=visible` only on explicit request for an authorized recipient.
- **Stateless.** Nothing is stored between chats, apart from the last report in the portal; each report is built from the data of the moment. Inside a chat, a question leaves its data in the folder of that chat, with the people masked, for the next ones. Keep the JSON snapshots if you want to compare longer periods.
- **Capacity Metrics app:** detected, not queried (service principals cannot read its semantic model).
- **Time:** 180 s to read within a 300 s timeout; slow sources are marked and the report still renders.
- **Very large tenants.** The page shows the first 100 workspaces of the chargeback, 40 groups and 40 people. The CSV and the JSON have every workspace and every group.
- **Several questions in a row.** The activity API of Power BI accepts 200 requests an hour, and 30 days of a small tenant can need more than 100. That is why, for one hour, the questions of a chat use the data of its last report or question with the same period. A new report, a question with new data or another chat reads the sources again. The second reading of the hour can have fewer days of activity: the answer says how many. `last_7d` needs about a quarter.
- **Averages, not peaks.** The size scenarios use averages of an hour and of a day. Check the short peaks and the throttling in the Capacity Metrics app before you change the size.
- **Text limit of the chat.** An answer has 3,500 bytes at most, because the platform cuts longer ones. The files have everything.
- **Customer data:** never commit filled-in constants, real reports or tenant IDs to Git. The published sample run is pseudonymized.

<!-- BILINGUAL_QA_PROMPT_PACK -->

---

## Copy-Ready Bilingual Q&A Prompt Pack (Castellano & English)

Select `/agent fabric-chargeback-live` in **New chat**. The agent decides: a full report (`report`, 4 files) or an answer to one question (`summary` with a `view`). More prompts with explicit parameters are in [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md#copy-ready-chat-prompts-spanish-and-english).

| Topic | Castellano | English |
|---|---|---|
| Full report | Genera el informe FinOps de Fabric de los últimos 30 días. | Generate the Fabric FinOps report for the last 30 days. |
| Demo | Enséñame una demo del informe de Fabric con datos simulados. | Show me a demo of the Fabric report with simulated data. |
| First things to do | ¿Qué hacemos primero en Fabric y quién se encarga? | What should we do first in Fabric, and who does it? |
| Why it changed | ¿Por qué ha subido el coste de Fabric y quién cambió la capacidad? | Why did the cost of Fabric go up, and who changed the capacity? |
| Out of the routine | ¿Qué noches se quedó encendida la capacidad y quién la arrancó? | Which nights was the capacity left on, and who started it? |
| Cost by meter | ¿Cuánto me ha costado Fabric este mes y por qué piezas? | How much did Fabric cost this month and which meters drive it? |
| Idle capacity | ¿Cuántas horas ha estado la capacidad encendida sin trabajar y cuánto ha costado? | How many hours was the capacity on without work, and what did it cost? |
| Pause | ¿A qué hora debería pausar la capacidad y cuánto ahorraría? | When should I pause the capacity and how much would I save? |
| Reservation | ¿Me compensa una reserva de 1 o 3 años? | Is a 1- or 3-year reservation worth it? |
| Sizing | ¿Puedo bajar de SKU sin afectar a la carga? | Can I move to a smaller SKU without hurting the workload? |
| Chargeback | ¿Qué workspaces consumen más y cuánto les toca en el reparto? | Which workspaces consume most and what is their share? |
| Spark | ¿Qué notebooks Spark cuestan más y cuáles fallan? | Which Spark notebooks cost most and which fail? |
| AI | ¿Cuánto cuestan Copilot y los Data Agents, y en qué workspaces? | How much do Copilot and Data Agents cost, and in which workspaces? |
| Refreshes | ¿Qué refrescos fallan o llevan más de 60 días sin ejecutarse? | Which refreshes fail or have not run for 60+ days? |
| Risk | ¿Hay capacidades pausadas o vacías que supongan un riesgo de coste? | Are there paused or empty capacities that are a cost risk? |
| Trend | ¿Cómo ha evolucionado la factura de Fabric mes a mes? | How has the Fabric bill evolved month by month? |
| Governance | ¿Qué ajustes del tenant deberíamos revisar (Publish to web, invitados, IA)? | Which tenant settings should we review (Publish to web, guests, AI)? |
| Cleanup | ¿Cuántos items llevan más de 90 días sin cambios y de qué tipo son? | How many items have not changed in 90+ days, and of what type? |
| Groups | ¿Qué recursos consume cada grupo de usuarios y qué persona consume qué? | Which resources does each user group consume, and which person consumes what? |
| Access | ¿Quién tiene acceso pero no ha usado Fabric, y qué usuarios son nuevos? | Who has access but has not used Fabric, and which users are new? |

> To see real user names, ask explicitly: *"muéstrame las identidades sin enmascarar, el destinatario está autorizado"* / *"show unmasked identities, the recipient is authorized"* (`identities=visible`).
