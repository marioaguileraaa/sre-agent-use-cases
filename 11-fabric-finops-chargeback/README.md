# Case 11 - Microsoft Fabric FinOps & Chargeback (real cost, idle capacity, savings, per-workspace and per-group split)

> **Azure SRE Agent** · Read-only Python tool · Runtime skill · Restricted subagent · Monthly task (`0 7 2 * *`) & on-demand (`last_30d`, `last_14d`, `last_7d`) · **Same-tenant (default) or cross-tenant**, zero secrets in both · Offline HTML, full JSON and two CSVs

**What do we really pay for Microsoft Fabric, what is actually used, who uses it, and how much can we save?** A restricted SRE Agent subagent reads the Fabric tenant live from 17 read-only sources - the **real bill per meter** (Azure Cost Management), the **capacity on/off hours** (Azure Activity Log), **user activity, Spark sessions, inventory and tenant settings** (Fabric / Power BI admin APIs), and **who has access through which group** (admin scanner API and Microsoft Graph) - and returns an interactive FinOps report in English with prioritized, evidence-backed savings, a **chargeback split per workspace**, and **consumption by user group and by person**.

Every figure comes from the tenant. **Nothing is simulated.**

![Summary: real billed cost, on vs used, identified savings](images/01-summary-real-cost.png)

*Summary from the anonymized sample run: **876.15 USD** billed in 30 days, of which **90.2 % was capacity switched on with no workload**, and the actions that recover it.*

| What you get | What it does not claim |
|---|---|
| Real billed cost **meter by meter** (Compute Pool, Spark, Copilot/AI, Real-Time, OneLake…), monthly trend and Fabric's weight in the subscription | A forecast or an invoice. Cost Management publishes with a 24-48 h delay and the report says so |
| **CU-h paid vs CU-h used**, hours on, hours after the last job of the day, days on without load, fixed-time pause simulation | Real-time CU utilization from the *Capacity Metrics* app (a service principal cannot query it; see [limits](#security-and-limits)) |
| 10-12 **FinOps actions with amount and evidence**: pause schedule, no-load days, reservation yes/no, SKU right-size, expensive notebooks, risky paused capacities, AI cost, governance | Any automatic change. The tool never pauses, resumes, resizes, re-assigns or edits settings; a person applies the actions |
| **Chargeback per workspace**: direct consumption of each meter by its real usage + a proportional share of idle time; unassignable cost shown apart | A perfect split: storage, transactions and deleted workspaces stay **unassigned** on purpose |
| Who consumes what: identities (**masked by default**), top items, Spark notebooks, activity heat map, governance (failed refreshes, stale items, trial capacities, sensitive tenant settings) | User names in clear text unless explicitly requested for an authorized recipient |
| **Access and consumption by group**: which security groups and people can use each workspace and item, what each group's members consumed on the resources granted to that group, drill-down per person, people with access but no activity, and new users | Group members without the optional Microsoft Graph read permissions (the report then marks them *pending* and still shows each group's access) |

## Business value

| Who | Pain today | With this case |
|---|---|---|
| **FinOps / Finance** | One Fabric line on the invoice, no idea what drives it | Bill per meter and per workload, monthly trend, and a CSV to reconcile against the invoice |
| **Platform owner** | F-SKU capacities left on overnight and at weekends | Exact idle hours and cost, a pause time backed by evidence, and the monthly saving |
| **Business units** | "Why am I being charged this?" | Defensible per-workspace chargeback, with the method written in the report |
| **Procurement** | "Should we buy a reservation?" | Break-even point vs actual uptime: buy only if it pays off |
| **Data platform / BI owners** | Access is granted to groups (semantic models, reports, data agents) but nobody knows which group drives the cost | Cost per group on the resources granted to it, which person consumes what, and who has access but never uses it |
| **Governance / Security** | Tenant settings and stale content nobody reviews | Sensitive settings (Publish to web, guests, AI), failed refreshes, items untouched for 90+ days, untagged / trial capacities |

In the anonymized sample run below, the report found **472 USD/month** of direct savings from pausing the capacity after the last job, avoided **19,570 USD/year** of reservation overspend, flagged an **8,294 USD/month** risk (a paused, empty F64), and showed that the members of one group (*Finance Analysts*) generated **239 USD** on the items shared with that group. It runs every month with no human effort.

**Contents:** [How it fits together](#how-the-pieces-fit-together) · [17 sources](#17-read-only-sources-and-the-permission-each-needs) · [Choose your option](#choose-your-option-same-tenant-or-cross-tenant) · [One command (IaC)](#deploy-everything-with-one-command-iac) · [Demo from scratch](#demo-from-scratch-sre-agent-and-fabric-in-one-tenant) · [Prerequisites](#prerequisites--files-to-download) · [Option A - same tenant](#option-a---same-tenant-recommended-for-customers) · [Option B - cross-tenant](#option-b---cross-tenant-sre-agent-in-tenant-a-fabric-in-tenant-b) · [Group members (optional)](#step-2b---optional-let-the-report-read-group-members-both-options) · [Build in SRE Agent](#step-3---configure-the-tool-the-constants) · [Report tour](#step-9---read-the-report-section-by-section) · [Formulas](#how-each-figure-is-calculated) · [Troubleshooting](#troubleshooting) · [Prompts](#copy-ready-bilingual-qa-prompt-pack-castellano--english)

## How the pieces fit together

```mermaid
flowchart LR
    H["Monthly task (0 7 2 * *)<br/>or on-demand chat"] --> C["Restricted subagent<br/>fabric-chargeback-live"]
    C --> S["Runtime skill<br/>fabric-chargeback-live"]
    C --> T["Only selected tool<br/>generate-fabric-chargeback-report"]
    T --> U["SRE Agent UAMI<br/>ManagedIdentityCredential"]
    U -->|"Option A - same tenant"| B["Fabric tenant<br/>(read-only grants)"]
    U -->|"Option B - cross-tenant<br/>app certificate from Key Vault"| F["Multi-tenant app SP<br/>in Fabric tenant"]
    F --> B
    B --> P1["Fabric / Power BI admin APIs<br/>capacities, workspaces, items,<br/>activity, refreshes, settings"]
    B --> P2["Fabric Spark (Livy) + OneLake"]
    B --> P3["ARM: capacities + Activity Log<br/>Cost Management (3 queries)"]
    B --> P5["Access: workspace roles, item permissions<br/>+ group members (Microsoft Graph, optional)"]
    T --> P4["Azure Retail Prices<br/>(public)"]
    P1 --> R["FinOps model:<br/>cost, on vs used, actions,<br/>chargeback, groups, governance"]
    P2 --> R
    P3 --> R
    P4 --> R
    P5 --> R
    R --> O["4 files in the chat thread<br/>HTML + JSON + chargeback CSV + meters CSV"]
```

- **One tool, no secrets.** The tool reads the 17 sources in parallel (about 60-90 s), builds the model and writes the 4 files. Collection budget 105 s inside a 150 s timeout: a source that does not answer in time is marked, and the rest of the report still renders.
- **Two auth modes in the same file.** If the two cross-tenant constants are left as placeholders, the tool uses the SRE Agent managed identity directly (Option A). If both are set, it signs in as the multi-tenant app in the Fabric tenant (Option B) with the app certificate it reads from Key Vault with the managed identity. The report header shows which mode ran.

## 17 read-only sources and the permission each needs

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
| 8 | OneLake size | `onelake.dfs.fabric.microsoft.com` (listing) | Lakehouse / warehouse size | **Contributor** on the workspace (or Viewer + OneLake *ReadAll*). Optional: without it the report marks OneLake as *partial* |
| 9 | Capacities (ARM) | `Microsoft.Fabric/capacities` | Azure resource, SKU, tags | **Reader** on the capacity subscription |
| 10 | Activity Log | `Microsoft.Insights/eventtypes/management/values` | Resume / suspend = hours on | **Reader** on the subscription |
| 11 | Daily cost per meter | `Microsoft.CostManagement/query` (ActualCost, daily, by `ResourceId` + `Meter`, filtered to `microsoft.fabric/capacities`) | The bill, meter by meter | **Cost Management Reader** on the subscription |
| 12 | Monthly cost | Same, monthly (current + 11 previous) | Trend | **Cost Management Reader** |
| 13 | Subscription cost | Same, by `ServiceName` + `ResourceId` | Fabric's weight in the subscription | **Cost Management Reader** |
| 14 | Retail prices | `prices.azure.com/api/retail/prices` | Price per CU-h, 1-year and 3-year reservations | None (public API) |
| 15 | Workspace access | Power BI `GET /admin/groups?$expand=users` | Users, groups and apps with a role on each workspace | Tenant setting *read-only admin APIs* (via group) |
| 16 | Item access | Power BI admin scanner `POST /admin/workspaces/getInfo?getArtifactUsers=true` (100 workspaces per call) | Who has a permission on each item (semantic models, reports, data agents, lakehouses…) | Same. *Detailed metadata* settings are **not** needed |
| 17 | Group members | Microsoft Graph `GET /groups/{id}/transitiveMembers/microsoft.graph.user` | Members of each group (nested included) and their creation date | **Optional.** Graph application permissions **GroupMember.Read.All** + **User.Read.All** ([step 2b](#step-2b---optional-let-the-report-read-group-members-both-options)). Without them the source shows *Permission pending* |

> **No write permission anywhere.** The scripts never grant *Fabric Administrator*, *capacity admin*, workspace *Admin/Member*, *admin APIs used for updates*, or any Azure write role to the identity.

## Choose your option: same tenant or cross-tenant

| | **Option A - same tenant** (recommended for customers) | **Option B - cross-tenant** |
|---|---|---|
| When | The SRE Agent and Fabric live in the **same Entra ID tenant**. This is the normal customer deployment | The SRE Agent is in **tenant A** (e.g. a partner / Microsoft lab) and Fabric is in **tenant B** (e.g. a colleague's or a customer's tenant for a PoC) |
| Identity that reads Fabric | The SRE Agent **UAMI** itself | A **multi-tenant app** whose **certificate lives in a Key Vault of tenant A** that only the UAMI can read |
| Scripts | 1: `grant-fabric-finops-access.ps1 -PrincipalObjectId` | 2: `setup-cross-tenant-app.ps1` in tenant A, then `grant-fabric-finops-access.ps1 -AppClientId` in tenant B |
| Tool constants | Only `MANAGED_IDENTITY_CLIENT_ID` | All 5 constants |
| People involved | 1 Fabric / Azure admin | Tenant A app registrant **and** tenant B Fabric / Azure admin |
| Time | 15-20 min + 15 min propagation | 30-45 min + 15 min propagation |

Steps 3 to 9 (configure the tool, Agent Canvas, first run, schedule, report) are **identical** for both options.

**No SRE Agent and no Fabric capacity yet?** Deploy everything with [one command](#deploy-everything-with-one-command-iac), or build it step by step with [Demo from scratch](#demo-from-scratch-sre-agent-and-fabric-in-one-tenant). Both put the agent and Fabric in one tenant and follow Option A.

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
| The tool with the identity Client ID, the skill, the subagent and the monthly task | `deploy.ps1`, agent API |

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
| `-SkipFabric` | Off | Azure and the agent only. At the end it prints the grant command for a Fabric administrator |
| `-IncludeGraphPermissions` | Off | Also runs [step 2b](#step-2b---optional-let-the-report-read-group-members-both-options). Needs Global Administrator or Privileged Role Administrator |
| `-SkipScheduledTask` | Off | No monthly task |

Run it again at any time: each step creates what is missing and updates the rest. When it finishes, wait 15 minutes for the tenant settings, then follow [D4](#d4---use-it-for-a-few-days) and [D5](#d5---rehearse-the-day-before). The script prints the commands to pause and resume the capacity, and to remove everything.

## Demo from scratch: SRE Agent and Fabric in one tenant

Use this path to prepare a demo in a lab tenant that has neither an SRE Agent nor a Fabric capacity. Both live in the same tenant, so it ends in [Option A](#option-a---same-tenant-recommended-for-customers). **Start at least three days before the demo.** Cost Management publishes each day's cost 24-48 h after the day ends, and the report needs a few days in which the capacity was switched on, used and paused.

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

> Do not use a **Fabric trial** capacity for this case. It is not an Azure resource, so it has no bill in Cost Management and no Activity Log. The report only lists it under governance.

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
4. Optional, for **Access and groups**: in **Entra ID**, create a security group such as `sg-finops-demo-readers` with one or two users. In the workspace, **Manage access** > **+ Add people or groups** > the group > **Viewer**. Ask one of those users to open and run the notebook, so the report shows a second person.

If **+ New item** offers only Power BI items, a Fabric administrator turns on **Users can create Fabric items** in the tenant settings ([Learn](https://learn.microsoft.com/fabric/admin/fabric-switch)).

### D3 - Create the SRE Agent

1. [sre.azure.com](https://sre.azure.com) > **Create agent** > subscription, resource group, agent name, region and model provider > **Next** > **Create** ([Learn](https://learn.microsoft.com/azure/sre-agent/create-and-set-up)). You need **Owner**, or **Contributor** plus **User Access Administrator**, on that resource group. Deployment takes 2-5 minutes and creates the agent's user-assigned managed identity (UAMI).
2. This case needs none of the **Set up your agent** cards: go straight to the agent with **Done and go to agent**. The tool reads Fabric with the grants of step A2. The **Azure resources** card would also give the identity **Monitoring Contributor**, which this read-only case does not use.

Then follow [step A1](#step-a1---get-the-uami-object-principal-id) and [step A2](#step-a2---run-the-grant-script-fabric-admin). Run A2 **after D2**: it gives the group Viewer only on the workspaces that already exist. Add [step 2b](#step-2b---optional-let-the-report-read-group-members-both-options) if you want group members, then [steps 3-6](#step-3---configure-the-tool-the-constants). Wait 15 minutes after A2 before the first **Test**.

### D4 - Use it for a few days

The report measures what really happened, so give it a few ordinary working days:

- **Morning:** **Azure portal** > the capacity > **Resume**. Run the notebook two or three times during the day.
- **Evening:** leave the capacity on for a while after the last run, then **Pause**. The Activity Log records every resume and pause. The report turns them into hours on, idle time after the last job and a suggested pause time.
- **One day:** keep it switched on without running anything, so the report has a day on without load.

### D5 - Rehearse the day before

1. **Resume** the capacity. Fabric only answers the Spark and OneLake sources while it runs.
2. In the tool's **Test playground**, type `summary`, `last_7d` and `masked`, then **Test**. Check that `auth_mode` is `same_tenant` and that the sources are OK.
3. In **New chat**, select `/agent fabric-chargeback-live` and ask: *Generate the Fabric FinOps report for the last 7 days.* Use 7 days with a new capacity. The report counts hours on from the moment the capacity was created, and the monthly trend has only the current month.
4. In the HTML, open **Sources**: every source should be **OK**. The cost of the last day or two may still be missing, which is expected.

After the demo, pause the capacity, or delete its resource group if you no longer need it.

## Prerequisites & Files to Download

| You need | Where to find it |
|---|---|
| An **Azure SRE Agent** and, for the operator, **SRE Agent Author + SRE Agent Standard User** (or **SRE Agent Administrator**) | Azure portal > your SRE Agent > Access control (IAM) |
| The SRE Agent **user-assigned managed identity (UAMI)**: its **Client ID** and its **Object (principal) ID** | Azure portal > the agent's resource group > the managed identity named `id-…` or `<agent-name>-<suffix>` > **Overview** ([step A1](#step-a1---get-the-uami-object-principal-id)) |
| At least one **Fabric F-SKU capacity** and the **subscription** that contains it | Azure portal > **Microsoft Fabric capacities** |
| A person who is **Fabric Administrator**, can create **security groups** in Entra ID and is **Owner** or **User Access Administrator** on the capacity subscription(s) | Fabric tenant |
| **Azure CLI 2.60+** in PowerShell 5.1 / 7 or **Azure Cloud Shell** | `az version` |
| Option B only: permission to **register applications** in tenant A (Application Developer or higher), and **Owner** of the resource group that will hold the Key Vault (or Contributor plus User Access Administrator) | SRE Agent tenant |

> **Client ID vs Object ID.** Grants use the UAMI **Object (principal) ID**. The tool constant uses the UAMI **Client ID**. Mixing them is the most common setup error.

Download these files with **Raw > Download raw file** (an HTML page saved as `.py` is not the tool):

| File | Purpose |
|---|---|
| [`generate-fabric-chargeback-report.py`](generate-fabric-chargeback-report.py) | The Python tool (standalone, dual auth mode) |
| [`skills/fabric-chargeback-live/SKILL.md`](skills/fabric-chargeback-live/SKILL.md) | Runtime skill |
| [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md) | Tool settings, subagent instructions, scheduled task and chat prompts |
| [`tool-parameters.schema.json`](tool-parameters.schema.json) | Parameter contract (3 string parameters) |
| [`grant-fabric-finops-access.ps1`](grant-fabric-finops-access.ps1) | Read-only grants in the Fabric tenant (both options) |
| [`setup-cross-tenant-app.ps1`](setup-cross-tenant-app.ps1) | Option B only: multi-tenant app + certificate in Key Vault in the SRE Agent tenant |
| [`grant-graph-read-permissions.ps1`](grant-graph-read-permissions.ps1) | Optional, both options: Microsoft Graph read permissions to list group members |
| [`requirements.txt`](requirements.txt) | Packages the tool imports (already present in the SRE Agent Python runtime) |
| [`iac/`](iac/) | One-command deployment: [`deploy.ps1`](iac/deploy.ps1), [`main.bicep`](iac/main.bicep) and [`resources.bicep`](iac/resources.bicep). See [Deploy everything with one command](#deploy-everything-with-one-command-iac) |
| [`sample-run/`](sample-run/) | Anonymized real run (English): HTML, snapshot JSON and both CSVs |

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
| 2 | Enables **Service principals can call Fabric public APIs** and **Service principals can access read-only admin APIs**, scoped **only** to that group | Admin APIs (sources 1-6) and Fabric REST (source 7) |
| 3 | Adds the group as **Viewer** on every active shared workspace (`-WorkspaceRole Contributor` to also read OneLake size; `-SkipWorkspaces` to do it by hand) | Spark sessions (source 7) and optionally OneLake (source 8) |
| 4 | Assigns **Reader** + **Cost Management Reader** on each `-SubscriptionId` | ARM, Activity Log and Cost Management (sources 9-13) |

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

Use this when your SRE Agent lives in a different tenant from Fabric (for example, a demo against a colleague's tenant). A managed identity cannot be granted roles in another tenant, so the tool signs in as a **multi-tenant app** whose service principal holds the read-only grants in tenant B. The app's **certificate stays in a Key Vault of tenant A**, and only the SRE Agent managed identity can read it:

```text
 Tenant A (SRE Agent)                                     Tenant B (Fabric)
┌────────────────────────────────────┐                  ┌───────────────────────────────────────────────┐
│ SRE Agent UAMI                     │                  │ Service principal of the multi-tenant app     │
│   │ 1. reads the app certificate   │                  │  ├ member of sg-sre-agent-fabric              │
│   ▼    (Key Vault Secrets User)    │ 2. sign in as    │  │   └ tenant settings: read-only admin APIs, │
│ Key Vault ─ certificate (PEM)      │   the app with   │  │     call Fabric public APIs                │
│   │                                │   the cert       │  ├ Viewer on the workspaces                   │
│ Multi-tenant app                   │ ───────────────▶ │  └ Reader + Cost Management Reader            │
│   └ public key of the certificate  │ 3. token for     │      on the capacity subscription             │
│                                    │   tenant B       │                                               │
│                                    │ ◀─────────────── │                                               │
└────────────────────────────────────┘                  └───────────────────────────────────────────────┘
```

> ℹ️ **Why a certificate and not a federated credential (FIC).** Python tools in the Azure SRE Agent sandbox receive a placeholder managed identity token issued by the platform identity sidecar (`iss` = `adc-msi-sidecar`); the platform proxy swaps it for the real token only when it leaves in an `Authorization` header. A federated sign-in sends the managed identity token inside the request body, so Entra rejects it with **`AADSTS5002723`** (*No certificate thumbprint nor keyId specified in token header*). Reading the certificate from Key Vault is a normal `Authorization` call and works. The tool still falls back to the FIC when the two certificate constants are empty, and the setup script still creates the FIC, so nothing else changes if the platform allows it again.

**Who does what, and where**

| Step | Who | Tenant | Script / action | Output |
|---|---|---|---|---|
| B1 | SRE Agent admin | **A** | `setup-cross-tenant-app.ps1 -KeyVaultName ...` | `FEDERATED_APP_CLIENT_ID`, `CROSS_TENANT_CERT_KEYVAULT_URL`, `CROSS_TENANT_CERT_NAME` |
| B2 | Fabric / Azure admin | **B** | `grant-fabric-finops-access.ps1 -AppClientId` | Service principal in B + all read-only grants |
| B3 | Either | - | Verify the chain | Token for tenant B works |

### Step B1 - Tenant A: create the multi-tenant app and its certificate in Key Vault

You need the **SRE tenant ID**, the **UAMI Object (principal) ID** ([step A1](#step-a1---get-the-uami-object-principal-id)), and a resource group and subscription of tenant A for the Key Vault. Run it as a user who can register applications in tenant A (Application Developer or higher) and is **Owner** of that resource group, or **Contributor** plus **User Access Administrator** (the script creates the vault and assigns two roles on it).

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

3. Creates (or reuses) the Key Vault with RBAC authorization, gives **you** *Key Vault Certificates Officer* and the **UAMI** *Key Vault Secrets User* on that vault only.
4. Creates a self-signed certificate `sre-agent-fabric-cross-tenant` in the vault (12 months by default, `-CertificateValidityMonths`; the private key stays in Key Vault and only the tool reads it, to sign in) and adds **only its public key** to the app.
5. Prints the three values for step 3: `FEDERATED_APP_CLIENT_ID`, `CROSS_TENANT_CERT_KEYVAULT_URL` and `CROSS_TENANT_CERT_NAME`.

Every `az` call is checked: if your sign-in has expired or a role is missing, the script stops with the failing command instead of continuing. It is idempotent, so re-run it after fixing the cause. **Renew the certificate before it expires** (Key Vault can e-mail its contacts 30 days before): create a new version in the vault and re-run the script to add its public key to the app.

> ⚠️ **Never add Power BI or Fabric API permissions with admin consent to this app.** The Fabric admin APIs then reject the service principal with 401. The default (no permissions) is correct. One app serves any number of Fabric tenants.

Portal equivalent: **Entra ID** > **App registrations** > **New registration** > *Accounts in any organizational directory* > **Register**; **Key Vault** > **Certificates** > **Generate/Import** (self-signed, content type PEM) > **Download in CER format**; back in the app, **Certificates & secrets** > **Certificates** > **Upload certificate**; finally **Key Vault** > **Access control (IAM)** > *Key Vault Secrets User* for the SRE Agent managed identity.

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
- After step 3 and 4, the **Test playground** of the tool (step 4, screenshot `newui-playground.png`) with `operation=summary` returns `"auth_mode": "cross_tenant"`, a `cross_tenant_auth` source with status OK (*Multi-tenant app certificate read from Key Vault*) and the other sources with status OK.

---

## Step 2b - Optional: let the report read group members (both options)

The section **Access and groups** always shows which groups and people have access to each workspace and item. To also list **who belongs to each group**, compute **consumption per group member** and flag **new users**, the identity needs two read-only Microsoft Graph application permissions in the Fabric tenant:

| Permission | Why |
|---|---|
| `GroupMember.Read.All` | Members of each group with access, including nested groups |
| `User.Read.All` | Creation date of each member, to flag new users in the period |

A **Global Administrator** or **Privileged Role Administrator** of the Fabric tenant (activate it first if it is eligible in PIM) runs, in PowerShell or Azure Cloud Shell:

```powershell
# Option A - same tenant
./grant-graph-read-permissions.ps1 -FabricTenantId <TENANT_ID> -PrincipalObjectId <UAMI_OBJECT_PRINCIPAL_ID>

# Option B - cross-tenant (in tenant B, after step B2)
./grant-graph-read-permissions.ps1 -FabricTenantId <TARGET_FABRIC_TENANT_ID> -AppClientId <FEDERATED_APP_CLIENT_ID>
```

The script is idempotent (`-DryRun` shows what it would do) and assigns the two Graph app roles directly to the service principal. Nothing is added to the app registration and no write permission is granted. **Admin consent in the portal does not work here**: the app declares no API permissions on purpose, so there is nothing to consent; the script is the way to grant them. Wait 10-15 minutes before the next run.

Portal equivalent for Option A (managed identity): not available in the portal UI; use the script or Microsoft Graph PowerShell `New-MgServicePrincipalAppRoleAssignment`.

## Step 3 - Configure the tool (the constants)

Open [`generate-fabric-chargeback-report.py`](generate-fabric-chargeback-report.py) and edit **only** the `CONFIGURE` block at the top of `main()`:

```python
MANAGED_IDENTITY_CLIENT_ID = "<SRE_AGENT_UAMI_CLIENT_ID>"   # both options: UAMI Client ID
FEDERATED_APP_CLIENT_ID    = "<FEDERATED_APP_CLIENT_ID>"    # Option B only: printed by setup-cross-tenant-app.ps1
TARGET_FABRIC_TENANT_ID    = "<TARGET_FABRIC_TENANT_ID>"    # Option B only: tenant where Fabric lives
CROSS_TENANT_CERT_KEYVAULT_URL = ""   # Option B only: printed by setup-cross-tenant-app.ps1
CROSS_TENANT_CERT_NAME = ""           # Option B only: printed by setup-cross-tenant-app.ps1
LOCAL_TIMEZONE = "Europe/Madrid"      # both options: time zone shown next to UTC in pause recommendations
```

| Constant | Option A - same tenant | Option B - cross-tenant |
|---|---|---|
| `MANAGED_IDENTITY_CLIENT_ID` | UAMI **Client ID** | UAMI **Client ID** |
| `FEDERATED_APP_CLIENT_ID` | Leave the placeholder (or `""`) | App client ID from step B1 |
| `TARGET_FABRIC_TENANT_ID` | Leave the placeholder (or `""`) | Tenant B ID |
| `CROSS_TENANT_CERT_KEYVAULT_URL` | Leave `""` | Vault URL from step B1, e.g. `https://<vault>.vault.azure.net` |
| `CROSS_TENANT_CERT_NAME` | Leave `""` | Certificate name from step B1 (`sre-agent-fabric-cross-tenant`) |
| `LOCAL_TIMEZONE` | Your IANA time zone, e.g. `Europe/Berlin` | Same |

![The CONFIGURE block in the Code tab: the constants and which ones each option fills in](images/newui-code-config.png)

*The `CONFIGURE` block in today's **Code** tab (`newui-code-config.png`, the guide file with its placeholders): **(1)** `MANAGED_IDENTITY_CLIENT_ID`, the UAMI Client ID, required in both options; **(2)** `FEDERATED_APP_CLIENT_ID` and `TARGET_FABRIC_TENANT_ID`, only for cross-tenant (Option B) - leave the placeholders for same tenant; **(3)** `CROSS_TENANT_CERT_KEYVAULT_URL` and `CROSS_TENANT_CERT_NAME`, the Key Vault certificate of Option B - leave them `""` for same tenant. Keep these values in your private deployment copy, never in a public repository.*

## Step 4 - Create the Python tool

**Build + configure → Agent Canvas → Create ▾** (the drop-down arrow next to **Create**; the button itself opens **Create a custom agent**) **→ Tool › → Python tool**.

![Build + configure > Agent Canvas > Create ▾ > Tool > Python tool](images/newui-menu.png)

*(1) **Build + configure** (left menu, formerly Builder); (2) **Agent Canvas**; (3) the arrow beside **Create**; (4) **Tool ›**; (5) **Python tool**.*

Fill in the **Code** tab with the values from [`subagent-instructions-and-prompts.md` > Python tool settings](subagent-instructions-and-prompts.md#python-tool-settings):

| Field | Value |
|---|---|
| Tool Name | `generate-fabric-chargeback-report` (33 characters; the field accepts 36 at most) |
| Description | Copy from the settings table |
| Timeout (seconds) | **150** (the default is 120) |
| Code | The whole `.py` file, with the constants from step 3: click in the editor, `Ctrl+A`, paste |

There is no *Requirements* field: the packages in [`requirements.txt`](requirements.txt) are already in the SRE Agent Python runtime.

![Create a Python tool, Code tab: name, timeout, description and code](images/newui-code.png)

*(1) **Tool Name** (the narrow field cuts it on screen); (2) **Timeout (seconds)** 150; (3) **Description**; (4) the complete file pasted in the **Code** tab (top shown); (5) **Create tool**, grey until a **Test** has run.*

Open the **Identity** tab and leave **Enable Azure Identity** **OFF**: the tool authenticates itself with the constant `MANAGED_IDENTITY_CLIENT_ID` (`ManagedIdentityCredential`), in both options. Do not switch it on to look: it inserts four lines at the top of the code, and they stay there.

![Identity tab: leave Enable Azure Identity off](images/newui-identity.png)

*(1) **Identity** tab; (2) **Enable Azure Identity** **Off**.*

The 3 parameters are detected from the `main()` signature; there is no parameter editor. All are optional `string`s ([`tool-parameters.schema.json`](tool-parameters.schema.json)):

| Parameter | Default | Allowed values | Meaning |
|---|---|---|---|
| `operation` | `report` | `report`, `summary` | `report` writes the 4 files (60-120 s); `summary` returns a compact JSON only, for quick questions |
| `period` | `last_30d` | `last_30d`, `last_14d`, `last_7d` | Analysis window |
| `identities` | `masked` | `masked`, `visible` | `visible` only when the user explicitly asks and the recipient is authorized |

In **Test playground** the three boxes start empty: type `summary` in **operation**, `last_30d` in **period** and `masked` in **identities**, and click **Test**. A JSON with `auth_mode` and the source statuses confirms permissions before you go further. Then **Create tool**: it stays grey until a test has run.

![Test playground: the 3 parameters typed and Test](images/newui-playground.png)

*(1) **Test playground**; (2) **Test**; (3) `operation` = `summary`; (4) `period` = `last_30d`; (5) `identities` = `masked`; (6) **Create tool**, grey until the test has run. In the result, check `auth_mode` and that sources are OK; then **Create tool**.*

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

After 1-2 minutes the agent replies with an executive summary and **4 files** in the thread:

| File | Content |
|---|---|
| `fabric-finops-<stamp>.html` | Single-file interactive report: inline SVG, no external dependencies, print and mobile ready |
| `fabric-finops-<stamp>-snapshot.json` | Every figure, action and source status - for automation and month-to-month comparison |
| `fabric-finops-<stamp>-chargeback-by-workspace.csv` | Chargeback per workspace (direct, idle share, total) for Excel |
| `fabric-finops-<stamp>-daily-cost-by-meter.csv` | Daily cost per meter, to reconcile with the invoice |

Open the HTML and go to the **Sources** section: every source should be **OK**. Any **Error**, **Partial**, **Capacity paused** or **Permission pending** has its cause in [Troubleshooting](#troubleshooting).

![Data sources with status, HTTP code and records](images/10-data-sources.png)

*Sources section: status, HTTP code and record count per source. In the sample run (cross-tenant) 17 of 18 were read, the 18th being the cross-tenant credential check; OneLake is *partial* because the identity was Viewer.*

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

Day 2 gives Cost Management the 24-48 h it needs to publish the last days of the previous month. A weekly variant (`0 7 * * 1`) is in the same file.

![Create scheduled task: monthly, day 2, 8:00 local = 07:00 UTC](images/newui-task.png)

*(1) **Task name**; (2) **Response subagent** `fabric-chargeback-live`; (3) **Task details** with the scheduled task prompt; (4) **Monthly**, **Day of month** **2** and **Time of day** 8:00 in GMT+1, which equals 07:00 UTC; (5) **New chat thread for each run**; (6) **Create task**.*

## Step 9 - Read the report, section by section

> The report, the CSVs and the snapshot are in **English**. All screenshots come from the **anonymized** sample run: capacities, workspaces, items, groups, users and IDs are pseudonyms. The sample was generated with `identities=visible` because every identity in it is fictitious (`userNN@contoso.com`); by default the report masks people. On 14 December 2026 it was regenerated with the current tool (version 5.2) from the same anonymized data; the figures did not change.

**View it yourself:** [open the sample report](https://marioaguileraaa.github.io/sre-agent-use-cases/11-fabric-finops-chargeback/sample-run/fabric-finops-20261106T095840Z.html) in your browser (GitHub Pages). GitHub itself shows HTML as source: to keep a copy, open [`sample-run/fabric-finops-20261106T095840Z.html`](sample-run/fabric-finops-20261106T095840Z.html), click **Download raw file**, and double-click it. One file, no dependencies.

<details>
<summary><b>Full report (whole-page screenshot)</b></summary>

![Full Fabric FinOps report](images/00-report-full-page.png)

</details>

### 9.1 Summary - the real cost

![Summary](images/01-summary-real-cost.png)

The opening screen leads with the verdict: a headline sentence with the billed cost, a verdict card (*Action required* when more than half of the bill is idle capacity, *Needs attention* when idle reaches 20 % or there is a saving or risk to act on, otherwise *On track*) with the action breakdown, the consumed / idle / storage bar, and five key figures: billed cost, hours on, cost per hour, CU-h paid vs used and identified saving. The top bar has a **Print / PDF** button (A4, colours kept, page footer with title and date). **Sample run:** 876.15 USD in 30 days = **68.60 consumed (7.8 %)**, **790.00 idle (90.2 %)**, 17.55 storage. The F32 capacity was on **142.9 h of 729 (20 %)** and used **8 %** while on: **4,770 CU-h paid vs 381 CU-h used**, at 5.76 USD/h.

### 9.2 FinOps actions - what to do, with amount and evidence

![Recommended actions](images/02-recommended-actions.png)

10-12 actions sorted by type (saving, avoided spend, scenario, risk, governance), with one filter button per type. **Sample run (11 actions):** pause 1 h after the last job → **472.25 USD/month** (or, simpler, bring the automatic pause forward to 21:00 UTC → 168.45 USD/month with no work cut); do not switch the capacity on during the 8 days with no load → **576.61 USD** in the period; **do not buy a reservation** (break-even 59.5 % uptime vs 19.6 % actual) → avoids **19,569.68 USD/year**; F16 right-size scenario → **410.98 USD/month**; paused, empty, untagged F64 → **8,294.40 USD/month** risk if resumed by mistake; plus governance: dedicated Copilot capacity, cost-center tags, 2 failed refreshes, trial capacity end and 230 items unchanged for 90+ days.

### 9.3 Where the money goes - cost breakdown

![Cost breakdown](images/03-cost-breakdown.png)

Daily cost per meter, cost per workload type with the workspace that generates it, monthly trend (12 months), Fabric's share of the subscription, and the full meters table.

### 9.4 Running vs used

![Usage vs capacity](images/04-usage-vs-capacity.png)

Timeline of resume / suspend, hours after the last job of each day, and a fixed-time pause simulation (hours saved and days on which work would have been cut at 17:00 … 23:00 UTC).

### 9.5 Who consumes

![Who consumes](images/05-who-consumes.png)

Identities (masked by default, `u•••@c•••`), most used items, Spark notebooks (duration, failures, who runs them) and a day × hour activity heat map.

### 9.6 Chargeback by workspace

![Chargeback by workspace](images/06-chargeback-by-workspace.png)

Direct consumption + proportional idle share = total chargeable, plus the unassigned amount. **Sample run:** *Hotels Analytics* 746.20 USD (85.2 %), *Contact Center* 111.29 (12.7 %); storage and OneLake transactions (18.65 USD) stay unassigned. Also exported to the chargeback CSV.

### 9.7 Access and groups - who can use what, and what each group consumes

![Access and consumption by group](images/06b-access-by-group.png)

Groups and people with a role on each workspace or a permission on each item, read in read-only mode from the admin APIs. **Member consumption** is the cost of what the group's members did on the workspaces and items granted to that group (same per-meter allocation as the chargeback); **cost of what it can use** is the cost of everything the group can reach. A person in several groups counts in each group that grants the resource, so groups are never added together. The table *People with access* adds who has access but no activity in the window and who is a new user. **Sample run:** 2 groups and 6 people with access; *Finance Analysts* has 2 of 2 members active, who generated **239.31 USD** on the 8 items shared with the group; *Customer Service* has 1 of 2 active (0.05 USD); 3 people have access but no activity and 2 users are new.

![Drill-down per group: resources used and what each member consumes](images/06c-group-drilldown.png)

*Expand a group to see which of its granted resources its members used, and what each member consumed there, next to that person's total across Fabric. The technical group that gives the SRE Agent read access (`sg-sre-agent-fabric`) is never shown as a business group.*

### 9.8 Reservation and size

![Reservation and sizing](images/07-reservation-and-sizing.png)

Annual pay-as-you-go vs 1-year / 3-year reservation, break-even uptime, and F16 / F8 / F4 scenarios with average and peak CU.

### 9.9 Governance

![Governance](images/08-governance.png)

Capacities (state, tags, trial), failed / stale refreshes, items untouched for 90+ days, sensitive tenant settings and whether the Capacity Metrics app is installed.

### 9.10 Questions and sources

![Questions to ask the agent](images/09-answers-to-questions.png)

Ready-made questions for the agent, and the [sources](#step-7---first-run-in-chat) section with status, HTTP code and records. The report is responsive:

<details>
<summary>Mobile view</summary>

![Mobile view](images/11-mobile-view.png)

</details>

## How each figure is calculated

| Figure | Formula | Source |
|---|---|---|
| Billed cost | Sum of ActualCost for meters of `Microsoft.Fabric/capacities` in the window | Cost Management |
| On with no workload (idle) | The **Compute Pool** meter. Fabric bills the full capacity per hour; what no workload consumes appears as Compute Pool | Cost Management |
| CU-h paid vs used | Paid = hours on × SKU CUs. Used = sum of CU-h of the meters other than Compute Pool | Cost Management |
| Hours on | Intervals between `resume` and `suspend` in the Activity Log. A capacity created during the period counts from its creation (ARM `systemData.createdAt`). With no resume or suspend in the period, a running capacity counts the whole period. Cross-checked with billed hours (max. 0.8 % deviation) | Activity Log + Cost Management |
| Hours after last job | For each on-period, from the last activity (activity log or Spark) to the suspend | Activity Log + activity + Spark |
| Pause saving | (hours after last job − 1 h margin) × cost per hour, projected to 30 days | Above + retail price |
| Fixed-time pause | Hours saved and days on which work would be cut if paused at 17, 18 … 23 h UTC | Same |
| Reservation | Break-even = annual reservation price / (pay-as-you-go × 8,760 h). Pays off only if uptime exceeds it | Retail Prices |
| SKU scenarios | Average CU per hour on and CU of the busiest day, divided by the CUs of the target SKU | Cost Management (CU-h) |
| Group member consumption | Sum, over the members of the group, of their allocated cost on the workspaces and items granted to that group (same allocation as the chargeback, idle share included). Not additive across groups | Activity + access + Graph members |
| Cost of what a group can use | Chargeback total of the workspaces where the group has a role + allocated cost of the items shared with it | Chargeback + access |
| Chargeback | Each meter split by its own real usage - **Spark:** Livy seconds; **AI:** Copilot / Data Agent queries; **Real-Time, Warehouse, Power BI, IQ:** operations. Idle split in proportion to direct consumption. Storage, transactions and deleted workspaces stay **unassigned** | Cost Management + activity + Spark |

## Troubleshooting

| Symptom in *Sources* | Cause | Fix |
|---|---|---|
| Admin APIs **401/403** (capacities, workspaces, items, activity) | Tenant setting *read-only admin APIs* does not include the group, has not propagated yet, or (Option B) the app has Power BI / Fabric API permissions with admin consent | Re-check step A2 / B2 setting 2, wait 15 min, remove any Power BI / Fabric API permission from the app |
| Spark **403** | Tenant setting *call Fabric public APIs* missing for the group, or the identity is not on the workspace | Re-run the grant script, or add the group as Viewer in **Manage access** |
| Cost **429** - banner *"Billed cost not available in this run"* | Cost Management throttles per subscription | Temporary. The tool honours `Retry-After`; ask again in a few minutes. Meanwhile hours, activity, pause saving (at retail price) and governance still show, and amounts are `null`, never an invented 0 |
| Cost **403** | Missing **Cost Management Reader** | Re-run the grant script with that `-SubscriptionId` |
| No cost for the last day or two, or none yet for a capacity created yesterday | Cost Management publishes each day 24-48 h after it ends | Expected. Hours on, activity and Spark already show; ask again the next day |
| No hours on | Missing **Reader** on the subscription, or the capacity has had no state change for 90+ days | Re-run the grant script |
| Spark or OneLake **partial** | Identity missing on some workspaces; OneLake needs Contributor (or Viewer + OneLake *ReadAll*) | `-WorkspaceRole Contributor` only if you need OneLake size; the report lists which workspaces are missing |
| Retail prices or OneLake in **error** while the other sources are OK | The agent's outbound access is **Limited** and `prices.azure.com` or `onelake.dfs.fabric.microsoft.com` is not allowed | Add both hosts in **Settings** > **Workspace configuration** > **Networking** ([step 4](#step-4---create-the-python-tool)) |
| Activity **partial** | The activity API keeps about 30 days; the tool reads 27 | Expected with 30-day windows |
| Capacity Metrics *"not queryable"* | The app's RLS/SSO model does not allow service principals | Expected. Usage is computed from Cost Management CU-h, the same billing data at hourly grain |
| Option B: every `token_*` source in error with `AADSTS5002723` | The certificate constants are empty, so the tool tried the federated credential, which the SRE Agent sandbox cannot use | Run `setup-cross-tenant-app.ps1 -KeyVaultName ...` and fill `CROSS_TENANT_CERT_KEYVAULT_URL` / `CROSS_TENANT_CERT_NAME` |
| Option B: `cross_tenant_auth` error *Key Vault did not return the certificate* (403 / `ForbiddenByConnection`) | The UAMI lacks *Key Vault Secrets User*, or the vault's public network access is disabled (often by Azure Policy) | Re-run the setup script; enable public access or use an exempted resource group |
| Option B: `AADSTS700027` / `AADSTS7000222` | Certificate public key missing on the app, or certificate expired | Re-run `setup-cross-tenant-app.ps1 -KeyVaultName ...` (it adds the current certificate to the app) |
| Option B: `AADSTS7000229` / app not found in tenant B | Service principal not created in tenant B | Re-run the grant script with `-AppClientId`, or use the admin consent URL |
| Group members **Permission pending** | The identity has no Microsoft Graph `GroupMember.Read.All` / `User.Read.All` in the Fabric tenant | [Step 2b](#step-2b---optional-let-the-report-read-group-members-both-options). Until then the report shows each group's access and the cost of what it can use |
| `grant-graph-read-permissions.ps1`: *Your account cannot grant Microsoft Graph application permissions* (`Authorization_RequestDenied`) | The account is not Global Administrator or Privileged Role Administrator, or the PIM role is not active | Activate the role (Entra ID > Roles and administrators > My roles) and re-run |
| `grant-fabric-finops-access.ps1`: *Service principals can access read-only admin APIs: API update failed* (`Bad Request`) | The group was created in the same run and Fabric does not recognise it yet. The script retries for about 90 seconds | Run the grant script again a few minutes later, or enable the setting for the group in **Admin portal** > **Tenant settings** > **Admin API settings** |
| `grant-fabric-finops-access.ps1` on Windows: *Workspaces: Could not list them* with `'$filter' is not recognized as an internal or external command` | Older copy of the script: `az.cmd` cut the URL at `&` | `git pull` and run the grant script again. It now calls the REST APIs directly |
| A group the customer expects is missing from *Access and groups* | The group has no role on any workspace and no permission on any item (it may be used elsewhere, e.g. in RLS or an app audience) | Expected: the report lists groups with a Fabric grant. Check the workspace **Manage access** and the item **Manage permissions** |
| Spark or OneLake **Capacity paused** (`CapacityNotActive`) | The capacity was paused when the report ran; Fabric only answers Spark and OneLake while it is running | Expected. Cost, hours, activity and access still render; run again with the capacity on to list Spark sessions and OneLake size |
| 1-year and 3-year reservation cost the same | Some regions list the same per-CU/year price | Real data; the report says so |

## Security and limits

- **Read-only.** Never pauses, resumes or resizes capacities, never changes access, settings or billing. People apply the actions.
- **No secrets in the code** in either option: managed identity (A), or managed identity → certificate in Key Vault → multi-tenant app (B). The private key never leaves Key Vault except into the tool process for the sign-in; only the managed identity can read it. Tokens, keys and headers are never printed.
- **Least privilege:** tenant settings scoped to one security group; workspace **Viewer** by default; Reader + Cost Management Reader only on the capacity subscriptions. No Fabric Administrator, capacity admin or write role for the identity.
- **Identities masked by default** in HTML, JSON and CSV (including personal workspace names). Group names are shown; people inside groups follow the same masking.
- **Microsoft Graph is optional and read-only**: `GroupMember.Read.All` and `User.Read.All` only list group members and user creation dates. No directory write permission is ever requested. `identities=visible` only on explicit request for an authorized recipient.
- **Stateless.** Nothing is stored between runs; each report is built from the data of the moment. Keep the JSON snapshots if you want month-to-month comparison.
- **Capacity Metrics app:** detected, not queried (service principals cannot read its semantic model).
- **Budget:** 105 s collection within a 150 s timeout; slow sources are marked and the report still renders.
- **Customer data:** never commit filled-in constants, real reports or tenant IDs to Git. The published sample run is pseudonymized.

<!-- BILINGUAL_QA_PROMPT_PACK -->

---

## Copy-Ready Bilingual Q&A Prompt Pack (Castellano & English)

Select `/agent fabric-chargeback-live` in **New chat**. The agent decides: a full report (`report`, 4 files) or a quick answer from `summary` (seconds, no files). More prompts with explicit parameters are in [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md#copy-ready-chat-prompts-spanish-and-english).

| Topic | Castellano | English |
|---|---|---|
| Full report | Genera el informe FinOps de Fabric de los últimos 30 días. | Generate the Fabric FinOps report for the last 30 days. |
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
