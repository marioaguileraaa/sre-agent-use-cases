# Case 13 - Azure RBAC privileged access review

> **Azure SRE Agent** · Read-only Python tool · Runtime skill · Restricted subagent · Monthly task (`0 8 1 * *`) & on-demand · Azure Resource Manager + Microsoft Graph (read only) · Zero secrets · Offline HTML, CSV and JSON

**"Who has Owner on our subscriptions, does each of them still need it, and which assignments can we remove today without anybody losing access?"** A restricted SRE Agent subagent answers that question every month with data. It reads every role assignment of the reviewed subscriptions (including the ones inherited from Management Groups), resolves each identity in Microsoft Entra ID (users, groups, service principals, managed identities and their last sign-in), and classifies every privileged assignment as **Remove · orphaned**, **Remove · redundant**, **Individual review** or **Compliant**, with the reason and the signals behind each decision.

The agent **never changes anything**. It proposes the cleanup; a person executes it through an approved change.

![Report overview: executive summary, Owner decisions and KPIs](images/20-report-overview.png)

*Overview of a real run in a Microsoft lab (sanitized [sample run](sample-run/), identifiers replaced with fictitious values): **175** role assignments read, **69 privileged** across **46 identities**, **30 Owner** assignments of which **14 can be removed without any loss of access** (10 orphaned + 4 redundant) and **16 need an individual review**.*

## Contents

- [Deploy everything with one command (IaC)](#deploy-everything-with-one-command-iac)

1. [The problem and the short answer](#1-the-problem-and-the-short-answer)
2. [What it solves and business value](#2-what-it-solves-and-business-value)
3. [How it works](#3-how-it-works)
4. [Package contents](#4-package-contents)
5. [Prerequisites](#5-prerequisites)
6. [Step 1 - Check the SRE Agent and get its identity](#step-1---check-the-sre-agent-and-get-its-identity)
7. [Step 2 - Download the package](#step-2---download-the-package)
8. [Step 3 - Grant the read-only permissions](#step-3---grant-the-read-only-permissions)
9. [Step 4 - Configure the tool code](#step-4---configure-the-tool-code)
10. [Step 5 - Create the tool, the skill and the subagent](#step-5---create-the-tool-the-skill-and-the-subagent)
11. [Step 6 - First run in the chat](#step-6---first-run-in-the-chat)
12. [Step 7 - Schedule the monthly review](#step-7---schedule-the-monthly-review)
13. [Customize: organization name and logo](#customize-organization-name-and-logo)
14. [Validation checklist](#validation-checklist) · [Troubleshooting](#troubleshooting) · [Security and limits](#security-and-limits) · [Copy-ready prompts](#copy-ready-prompts) · [References](#references)

---

## Deploy everything with one command (IaC)

**The easiest way:** run [`./Install.ps1`](../Install.ps1) in the root of the repository. It asks a few questions and
installs this case, alone or with others, in a new agent or in the one you have ([details](../shared/iac/README.md)).
The script of this section asks no questions, for automation.

Same tenant. One PowerShell script creates the Azure SRE Agent and sets it up for this case, instead of the manual
steps below.

| What | Created by |
|---|---|
| Resource group, Log Analytics, Application Insights, the Azure SRE Agent and its user-assigned managed identity (outbound access in **Limited** mode), and SRE Agent Administrator for you | [`shared/iac/agent.bicep`](../shared/iac/agent.bicep) |
| **Reader** for the identity on the reviewed subscriptions (or on the management group), and the Microsoft Graph application permissions `User.Read.All`, `Application.Read.All`, `GroupMember.Read.All` and `AuditLog.Read.All` | [`grant-rbac-review-permissions.ps1`](grant-rbac-review-permissions.ps1) ([Step 3](#step-3---grant-the-read-only-permissions)), run by the script |
| The tool `generate-rbac-privileged-review` with the identity's client ID and the reviewed subscriptions, the skill `rbac-privileged-access-review`, the subagent `rbac-access-reviewer` and the monthly task `Azure RBAC - Monthly privileged access review` (`0 8 1 * *` UTC) | [`iac/case.json`](iac/case.json), through the agent API |

**You need:** Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI 2.60 or later; **Owner** or **User
Access Administrator** on the subscription and on the reviewed subscriptions (or the management group);
**Privileged Role Administrator** or **Global Administrator** in Microsoft Entra ID for the Graph permissions; and a
region where Azure SRE Agent is available. Without the Entra role, the script assigns Reader, deploys the rest and
prints the grant command for an administrator; until it runs, the review reports partial coverage.

**In Cloud Shell**, the script asks you to sign in once more with a code. Some organizations block this; if yours does,
run the script from PowerShell 7 on your computer ([details](../shared/iac/README.md#azure-cloud-shell)).

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases/13-rbac-privileged-access-review
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral           # about 5 minutes
```

The tool reviews the current `az` subscription, or the subscriptions you pass with `-SubscriptionIds a,b`.
`-ManagementGroupId` assigns Reader on a management group instead; the tool still reviews the subscriptions of
`-SubscriptionIds`. `-ExistingAgentId` (add the case to an agent you already have), `-SkipGrant`,
`-SkipScheduledTask` and the other parameters are described in [shared/iac](../shared/iac/README.md#parameters).

When it finishes, wait about **15 minutes** (a new agent prepares its Python environment and the permissions
propagate). Then open **New chat**, type `/agent`, pick `rbac-access-reviewer` and ask *Run the Azure RBAC privileged
access review and give me the report.* It is safe to run the script again; it prints the commands that remove
everything it created.

Checked on 11 December 2026 in a lab where the account running the script could not grant Microsoft Graph
permissions: deployed in 3 min 15 s to a test agent that already existed, with Reader assigned and the Graph grant
reported as missing. The saved tool ran in 15 seconds: it read the 216 role assignments of the subscription and
returned the HTML, CSV and JSON files with partial coverage, the Microsoft Graph lookups denied as expected.

---

## 1. The problem and the short answer

Privileged access in Azure accumulates. Every project, migration, vendor engagement or incident adds an **Owner**, **User Access Administrator** or **Contributor** assignment, and almost nobody removes them afterwards. After a few years a typical estate has:

- **Hundreds of permanent Owner assignments**, many of them for people who changed role, left the company or never used them.
- **Orphaned assignments**: the identity was deleted in Microsoft Entra ID, but the assignment is still there ("Identity not found" in the portal).
- **Redundant assignments**: the same identity already has the same or a stronger role at a parent scope (Management Group or subscription), so the child assignment adds nothing.
- **Non-human identities that can grant access** (service principals and managed identities with Owner or User Access Administrator), some of them from other tenants and some without sign-ins for months.
- **Standing access** to tier 0 roles instead of just-in-time access with Privileged Identity Management (PIM).

Reviewing this manually means exporting role assignments subscription by subscription, looking up each object ID in Entra ID and comparing scopes by hand. It is slow, so it is done once a year for an audit, and the result is out of date the day after.

**The short answer:** the subagent does this review automatically every month, read only, and delivers a report that separates what can be removed **today with zero risk** (orphaned and redundant) from what needs an **owner decision** (individual review), with the reason for each line.

## 2. What it solves and business value

| Without this use case | With this use case |
|---|---|
| Annual, manual access review in spreadsheets | Monthly, automatic review delivered to a chat thread that shows the trend |
| "Identity not found" assignments nobody dares to delete | Orphaned assignments listed with scope, role and assignment ID, ready for an approved change |
| Redundant assignments hidden in child scopes | Each redundant assignment shows the parent assignment that already covers the access |
| No visibility of service principals or managed identities with Owner | Non-human identities that can grant access, other-tenant apps and last sign-in, in one table |
| PIM adoption without a starting point | Tier 0 / tier 1 standing access ranked, so the first PIM candidates are obvious |
| Audit evidence assembled by hand | Dated HTML, CSV and JSON files for every month, with coverage stated explicitly |

**Business value**

- **Reduce the attack surface**: every orphaned or redundant Owner assignment removed is one less path to full control of a subscription, with no impact on anybody's work.
- **Pass audits with evidence**: ISO 27001, SOC 2, ENS, NIS2 and DORA ask for periodic privileged access reviews. The monthly HTML/CSV/JSON is that evidence, dated and reproducible.
- **Save operator time**: a review that takes days per subscription becomes a report in minutes. People only spend time on the assignments that really need a decision.
- **Move to least privilege and PIM with data**: the tier classification and the "standing access" ratio give a measurable roadmap instead of a one-off project.
- **No new risk**: the identity only has **Reader** and Microsoft Graph **read** permissions. It cannot change any assignment, even if asked.

**Suggested 30-day pilot KPIs**

| KPI | How to measure it |
|---|---|
| Owner assignments removable without access loss | `Remove · orphaned` + `Remove · redundant` on the first run |
| Owner assignments removed after the first approved change | Difference between the first and second monthly runs |
| Non-human identities that can grant access | Signal "Non-human that can grant access" |
| Standing tier 0 / tier 1 access | "Standing T0/T1 access" KPI, and its trend month to month |
| Review effort | Hours spent before vs. minutes to read the report |

**Real results of the lab run** (Microsoft lab, 1 subscription, identifiers redacted):

| Metric | Value |
|---|---|
| Role assignments read | 175 |
| Privileged assignments / identities | 69 / 46 (tier 0: 35 · tier 1: 10 · tier 2: 24) |
| Owner assignments | 30: **14 removable** (10 orphaned + 4 redundant) · 16 individual review |
| Decisions across all privileged roles | Orphaned 10 · Redundant 7 · Individual review 30 · Compliant 22 |
| Removable without access loss | **17** |
| Standing tier 0 / tier 1 access | 100 % (0 PIM eligibilities) |
| Main signals | Non-human that can grant access 17 · No sign-in > 90 days 17 · Management Group or subscription scope 10 · Unresolved identity 5 · Delegation without condition 3 · Other-tenant app 2 · User with standing privilege 2 · Contributor + delegation = Owner equivalent 2 |
| Coverage | Partial: 3 groups could not be read (the lab identity lacks `GroupMember.Read.All`; see [Troubleshooting](#troubleshooting)) |

A sanitized copy of that run is in [`sample-run/`](sample-run/): [HTML report](sample-run/rbac-privileged-access-review-2026-11-03.html) (download it and open it in a browser, or [open it on GitHub Pages](https://marioaguileraaa.github.io/sre-agent-use-cases/13-rbac-privileged-access-review/sample-run/rbac-privileged-access-review-2026-11-03.html)), [CSV](sample-run/rbac-privileged-access-review-2026-11-03.csv), [JSON](sample-run/rbac-privileged-access-review-2026-11-03.json) and the [agent answer](sample-run/agent-answer.md). All GUIDs, names and domains in it were replaced with fictitious values (`contoso-production`, `contoso.onmicrosoft.com`, `Alex Admin`).

## 3. How it works

```mermaid
flowchart LR
    S[Scheduled task<br/>day 1, monthly] --> A
    U[Operator in chat<br/>/agent rbac-access-reviewer] --> A
    A[Subagent<br/>rbac-access-reviewer] -->|skill rules| K[Skill<br/>rbac-privileged-access-review]
    A -->|"call with {}"| T[Python tool<br/>generate-rbac-privileged-review]
    T -->|"Reader (read)"| ARM[Azure Resource Manager<br/>role assignments, role definitions,<br/>PIM eligibilities, Management Groups]
    T -->|"Graph application permissions (read)"| G[Microsoft Graph<br/>users, groups, service principals,<br/>sign-in activity]
    T --> R[HTML report + CSV + JSON]
    R --> A
    A --> O[Answer with links,<br/>executive summary and actions]
```

| Component | Name | What it does |
|---|---|---|
| Python tool | `generate-rbac-privileged-review` | Gets ARM and Graph tokens with the agent managed identity, reads assignments and identities, classifies every privileged assignment and writes the three files. No parameters |
| Skill | `rbac-privileged-access-review` | Tells the agent how to run the tool, how to present the result and that it must stay read only |
| Subagent | `rbac-access-reviewer` | Dedicated specialist with only that skill and that tool |
| Scheduled task | `Azure RBAC - Monthly privileged access review` | Runs the subagent on day 1 of each month in the same chat thread |

**Decision rules** (in order):

| Decision | When | Action |
|---|---|---|
| **Remove · orphaned** | The principal does not exist in Microsoft Entra ID anymore | Remove: nobody can use it |
| **Remove · redundant** | The same principal has the same or a higher role at a parent scope that already covers it | Remove: the access stays through the parent assignment |
| **Individual review** | Privileged access with risk signals (non-human that can grant access, no sign-in > 90 days, other-tenant app, broad scope, delegation without condition, large group, unresolved identity...) | The owner confirms or removes it; PIM candidate |
| **Compliant** | Privileged access without risk signals | No action |

Roles are grouped by tier, calculated from the role definition (so custom roles are classified too):

| Tier | Label in the report | Rule | Examples |
|---|---|---|---|
| 0 | Access control | The role can write role assignments (`Microsoft.Authorization/roleAssignments/write`) | Owner, User Access Administrator, Role Based Access Control Administrator |
| 1 | Full control | The role allows all actions (`*`) but cannot grant access | Contributor |
| 2 | Service admin | Other roles whose name contains *Admin* or *Owner* | Key Vault Administrator, Storage Blob Data Owner |

## 4. Package contents

| File | Purpose |
|---|---|
| [`generate-rbac-privileged-review.py`](generate-rbac-privileged-review.py) | Python tool code (paste into the **Code** tab) |
| [`grant-rbac-review-permissions.ps1`](grant-rbac-review-permissions.ps1) | Grants the read-only permissions to the agent identity and prints the values for step 4 |
| [`skills/rbac-privileged-access-review/SKILL.md`](skills/rbac-privileged-access-review/SKILL.md) | Skill content |
| [`subagent-instructions.txt`](subagent-instructions.txt) | Subagent instructions |
| [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md) | All the portal field values, copy-ready, plus prompts |
| [`tool-parameters.schema.json`](tool-parameters.schema.json) | Tool parameters (none: `{}`) |
| [`deploy/deploy-sre-agent-components.py`](deploy/deploy-sre-agent-components.py) | Option B: creates the tool, skill, subagent and task with one command |
| [`deploy/sre-agent-components.json`](deploy/sre-agent-components.json) | Component definitions used by the deploy script |
| [`iac/deploy.ps1`](iac/deploy.ps1), [`iac/case.json`](iac/case.json) | [One-command deployment](#deploy-everything-with-one-command-iac) with the [shared engine](../shared/iac/README.md): the agent, the read-only access, and the tool, skill, subagent and monthly task |
| [`sample-run/`](sample-run/) | Sanitized output of a real run |
| [`images/`](images/) | Screenshots used in this guide |

## 5. Prerequisites

### 5.1 Roles of the people who deploy

| Task | Role needed | Where |
|---|---|---|
| Create the tool, skill, subagent and task | **SRE Agent Author** + **SRE Agent Standard User**, or **SRE Agent Administrator** ([user roles](https://learn.microsoft.com/azure/sre-agent/user-roles)) | On the SRE Agent resource. Azure Owner/Contributor do **not** replace them |
| Assign **Reader** to the agent identity | Owner, User Access Administrator or Role Based Access Control Administrator | On each reviewed subscription or the Management Group |
| Grant the Microsoft Graph application permissions | Privileged Role Administrator or Global Administrator | Microsoft Entra ID |

If your organization uses PIM, activate those roles before step 3.

### 5.2 Permissions the SRE Agent identity receives (read-only)

| Permission | Type | Why |
|---|---|---|
| `Reader` | Azure RBAC, on each reviewed subscription (or on a Management Group) | Read role assignments, role definitions, PIM eligibility schedules and the Management Group hierarchy |
| `User.Read.All` | Microsoft Graph application | Resolve users (type, enabled, guest) |
| `Application.Read.All` | Microsoft Graph application | Resolve service principals and managed identities, and their owner tenant |
| `GroupMember.Read.All` | Microsoft Graph application | Resolve groups and count their members |
| `AuditLog.Read.All` | Microsoft Graph application | Last sign-in of users and service principals |

**No write permission** is granted in Azure or Microsoft Graph. Without the Graph permissions the review still runs, but declares **partial coverage** and leaves the affected identities as "Unresolved identity".

### 5.3 Technical requirements

- An existing **Azure SRE Agent** with its user-assigned managed identity.
- **Azure CLI** signed in (`az login`) for the grant script; Azure Cloud Shell works (PowerShell), with one more sign-in, with a code, for the Graph permissions.
- **Python 3.9+** only if you use the Option B deploy script (standard library only).
- Language of the report: English. The agent answers in the user's language.

---

## Step 1 - Check the SRE Agent and get its identity

You need the **Client ID** of the managed identity the SRE Agent uses. Find the user-assigned managed identity attached to the agent. In the Azure portal it is in the agent's resource group, named `id-…` or after the agent (`<agent-name>-<suffix>`). Open it and record **Overview > Client ID** (and **Object (principal) ID** where a role assignment needs it). Azure CLI returns both from the agent itself:

```powershell
az resource show --resource-group <AGENT_RESOURCE_GROUP> --name <AGENT_NAME> --resource-type Microsoft.App/agents --api-version 2026-07-01 --query identity.userAssignedIdentities
```

> If you prefer, the grant script in step 3 (Form B) finds the Client ID for you from the agent name.

## Step 2 - Download the package

```bash
git clone https://github.com/marioaguileraaa/sre-agent-use-cases.git
cd sre-agent-use-cases/13-rbac-privileged-access-review
```

Or download the folder as a ZIP from GitHub. Keep the file names and relative folders.

## Step 3 - Grant the read-only permissions

### 3.1 Activate your roles

If your administrative roles are eligible in PIM, activate them now (subscription Owner / User Access Administrator, and Privileged Role Administrator in Entra ID).

### 3.2 Run the script

**Form A - you already have the Client ID:**

```powershell
./grant-rbac-review-permissions.ps1 -IdentityClientId <client-id> `
   -SubscriptionIds <subscription-1>,<subscription-2>
```

**Form B - the script finds the identity from the agent:**

```powershell
./grant-rbac-review-permissions.ps1 -SubscriptionId <agent-subscription> `
   -AgentResourceGroup <agent-resource-group> -AgentName <agent-name> `
   -SubscriptionIds <subscription-1>,<subscription-2>
```

Options:

- `-ManagementGroupId <mg-id>`: assigns **Reader** on a Management Group instead (inherited by all its subscriptions). You still list the subscriptions to review in step 4.
- `-SkipGraph`: assigns only Reader (for example if the Entra ID administrator grants the Graph permissions separately). The review then reports partial coverage.
- `-IdentityClientId <client-id>` with Form B: selects the identity when the agent has more than one user-assigned identity (the script stops and asks for it).

**In Cloud Shell**, if a Graph permission is missing, the script asks you to sign in once more with a code: the sign-in that comes with Cloud Shell can read Microsoft Graph, but it cannot grant permissions. Then Cloud Shell goes on with the subscription that you had. Some organizations block sign-in with a code; if yours does, run the script from PowerShell on your computer, after `az login`.

If it answers *Your account cannot grant …*, the Global Administrator or Privileged Role Administrator role is missing or not active. Activate it, sign in again and run the script again.

Form B sets the Azure CLI default subscription to `-SubscriptionId` (`az account set`) and prints the agent endpoint. Without `-SubscriptionIds` or `-ManagementGroupId`, it assigns Reader on that subscription only.

The script runs 5 steps (`== 1/5` … `== 5/5`; with `-SkipGraph` steps 3 and 4 are skipped), is idempotent (`[assigned]` / `[already exists]`) and ends with:

```text
Paste these values into the tool code (Step 4 of the guide):
MANAGED_IDENTITY_CLIENT_ID = "<client-id>"
SUBSCRIPTION_IDS = ["<subscription-1>", "<subscription-2>"]
Permissions can take up to 30 minutes to be reflected in the identity token.
```

### 3.3 Verify

```bash
az role assignment list --assignee <client-id> --all --query "[].{role:roleDefinitionName, scope:scope}" -o table
```

In Microsoft Entra ID → **Enterprise applications** → (filter *Managed Identities*) → the agent identity → **Security > Permissions** → **Admin consent**: the four Microsoft Graph permissions must be listed with type **Application**.

## Step 4 - Configure the tool code

Open [`generate-rbac-privileged-review.py`](generate-rbac-privileged-review.py) and replace the two placeholders in the **CONFIGURE** block, inside `main()`:

```python
    MANAGED_IDENTITY_CLIENT_ID = "<YOUR_AGENT_CLIENT_ID>"     # line 34
    SUBSCRIPTION_IDS = ["<YOUR_SUBSCRIPTION_ID>"]            # line 35
```

with the values printed by the grant script, for example:

```python
    MANAGED_IDENTITY_CLIENT_ID = "11111111-2222-3333-4444-555555555555"
    SUBSCRIPTION_IDS = ["aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "ffffffff-0000-1111-2222-333333333333"]
```

Optional settings (lines 39-42):

| Line | Setting | Default | Meaning |
|---|---|---|---|
| 39 | `STALE_SIGNIN_DAYS` | `90` | No sign-in in N days = signal "No sign-in > N days" |
| 40 | `LARGE_GROUP_MEMBERS` | `25` | Groups with more members = signal "Large group" |
| 41 | `ORGANIZATION_NAME` | `""` | Shown in the report title, footer and JSON |
| 42 | `LOGO_DATA_URI` | `""` | Logo of your organization (see [Customize](#customize-organization-name-and-logo)) |

A Client ID or a Subscription ID is not a secret, but keep the configured copy out of public repositories.

## Step 5 - Create the tool, the skill and the subagent

Two equivalent options. Use **Option A** the first time to understand each block; use **Option B** to repeat it in other agents.

### Option A - From the portal (recommended the first time)

All the field values are also in [`subagent-instructions-and-prompts.md`](subagent-instructions-and-prompts.md). The screenshots were checked against the portal on 9 December 2026 (captured on 16 November or 9 December 2026) with the files of this folder; nothing was saved, tested or sent while taking them. Red numbered boxes show where to click.

#### 5.1 Python tool

**①** In the SRE Agent portal, open **Build + configure → Agent Canvas** (its first option). Open the **▾ arrow** next to **Create** (the **Create** button itself opens *Create a custom agent*) and select **Tool › → Python tool**.

![Build + configure → Agent Canvas → Create ▾ → Tool › → Python tool](images/newui-menu.png)

**1** Build + configure · **2** Agent Canvas · **3** the ▾ arrow next to **Create** (not the button) · **4** Tool › · **5** **Python tool**.

**②** The dialog has three tabs: **Code**, **Test playground** and **Identity**. In **Code**, set **Tool Name** `generate-rbac-privileged-review` (36 characters at most), **Timeout (seconds)** `300` (the default is 120; 900 is the maximum) and paste the **Description** below. Then click the code editor, press `Ctrl+A` and paste the full content of `generate-rbac-privileged-review.py`. There is no *Requirements* field and no parameter editor: parameters come from `def main(...)`, and this tool has none. Do not use **Generate**.

```text
Read-only Azure RBAC privileged access review (Reader + Microsoft Graph read) that classifies Owner, User Access Administrator, Contributor and administrative role assignments as orphaned, redundant, individual review or compliant, and writes an HTML report plus CSV and JSON. Never changes anything.
```

![Create a Python tool, Code tab: name, timeout, description and code](images/newui-code.png)

**1** *Tool Name* (the field is narrow and does not show the whole name) · **2** *Timeout (seconds)* `300` · **3** *Description* · **4** code editor: `Ctrl+A` and paste the whole file · **5** *Create tool*, grey until you run **Test**.

**③** Scroll the editor to lines 34-35 and check that the two placeholders are replaced with your Client ID and subscriptions (step 4). If you paste the code without changing them, the tool returns a clear configuration error.

![Code tab: CONFIGURE lines 34-35 in the editor](images/newui-config-lines.png)

**1** lines 34-35, shown with the `<YOUR_...>` placeholders of the repository file (your copy has your Client ID and subscriptions) · **2** *Create tool*, still grey.

**④** In the **Identity** tab, leave **Enable Azure Identity** **Off** (the default). The tool gets its own Azure Resource Manager and Microsoft Graph tokens with the agent managed identity (the Client ID of line 34).

![Identity tab: Enable Azure Identity Off](images/newui-identity.png)

**1** Identity tab · **2** *Enable Azure Identity* Off.

**⑤** Open **Test playground** and select **Test**. The tool has no parameters (it runs with `{}`), so the tab shows only the **Test** button, with no input boxes. A correct test returns `status`, the KPIs and the `report_url`, `csv_url` and `json_url` of the three files (it can take 1-3 minutes on large estates).

![Test playground: no parameters, only the Test button](images/newui-playground.png)

**1** Test playground tab · **2** **Test** · **3** *Create tool*, grey until you run the test.

**⑥** **Create tool** stays grey until you run **Test**. When the test has run, select **Create tool**.

*The screenshots never run **Test**, so **Create tool** is grey in all of them.*

#### 5.2 Skill

**⑦** Back in **Agent Canvas**, open the **▾ arrow** next to **Create** and select **Skill**.

![Agent Canvas → Create ▾ → Skill](images/newui-skill-menu.png)

**1** the ▾ arrow next to **Create** · **2** **Skill**.

**⑧** The order matters: **first** paste the full content of [`skills/rbac-privileged-access-review/SKILL.md`](skills/rbac-privileged-access-review/SKILL.md) in the **SKILL.md** editor on the right. The portal fills **Name** (`rbac-privileged-access-review`) and **Description** from the header of the file; its `tools:` line already names the tool, so the tool chip appears under **Tools**.

![Create skill: SKILL.md pasted first, name and description filled in](images/newui-skill.png)

**1** SKILL.md editor: paste the whole file first · **2** *Name* and **3** *Description*, filled in from the header · **4** *Choose tools* (next).

**⑨** Then select **Choose tools**, search `generate-rbac-privileged-review`, expand the **PythonFunctionTool (n)** group and make sure that only this tool is ticked (here the `tools:` line already ticked it; never tick the group checkbox), then **Close panel**. Choose the tool **after** pasting: pasting the whole file again replaces the header and can drop a tool chosen before.

![Choose tools: search, expand PythonFunctionTool, tick only the tool](images/newui-skill-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `generate-rbac-privileged-review` · **4** *Close panel*.

**⑩** Check the tool chip and the `tools:` line in the editor, then select **Create**.

![Create skill ready: tool chip and tools: line](images/newui-skill-chip.png)

**1** tool chip · **2** `tools:` line in the header · **3** *Create*.

#### 5.3 Subagent

**⑪** Select the **Create** button itself (or **Create ▾ → Custom agent**): both open **Create a custom agent**.

![Agent Canvas: the Create button opens Create a custom agent](images/newui-agent-menu.png)

**1** **Create** button (opens the form directly) · **2** the ▾ arrow · **3** *Custom agent* (same form).

**⑫** Set **Custom agent name** `rbac-access-reviewer` and paste [`subagent-instructions.txt`](subagent-instructions.txt) in **Instructions**. Do not use *Refine with AI* or *View AI suggestions*.

- **Description:** optional. It tells the main agent when to hand work to this specialist; you can leave it empty, because this guide calls the specialist with `/agent`. The deploy script of Option B fills it with this text:

```text
Read-only Azure RBAC privileged access reviewer (Owner, User Access Administrator, Contributor and administrative roles): orphaned, redundant and individual-review assignments.
```

![Create a custom agent: name, description and instructions](images/newui-agent.png)

**1** *Custom agent name* · **2** *Description* (optional, left empty) · **3** *Instructions* · **4** *Choose skills*. *Choose tools* is further down the form.

**⑬** **Choose skills** → filter `rbac-privileged-access-review` → tick only that skill (it appears under the *User* group) → **Close panel**.

![Choose skills: only rbac-privileged-access-review](images/newui-agent-skills.png)

**1** filter · **2** tick only `rbac-privileged-access-review` · **3** *Close panel*.

**⑭** Scroll down to **Tools**: **Choose tools** → search `generate-rbac-privileged-review` → expand **PythonFunctionTool** → tick only that tool → **Close panel**.

![Choose tools: only generate-rbac-privileged-review](images/newui-agent-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `generate-rbac-privileged-review` · **4** *Close panel*.

**⑮** Check the two chips and select **Create**. Choosing a skill and a tool here replaces the global defaults that the subagent would otherwise inherit.

![Create a custom agent ready: skill and tool chips](images/newui-agent-chips.png)

**1** skill chip · **2** tool chip · **3** *Create*.

After saving, the three objects are listed in **Agent Canvas → Table view**: the subagent in the **Agents** card (**Custom agents**, formerly *Sub Agents*), the skill and the tool in the **Tools & skills** card (**Skills** and **Python tools**).

### Option B - By script (2 minutes)

Requires `az login` (in Cloud Shell, `az login --use-device-code`) with a user that has **SRE Agent Administrator** (or **SRE Agent Author** + **SRE Agent Standard User**) on the agent. The script reads the same files of this folder, writes your Client ID and subscriptions into the code (step 4 is not needed), and creates or updates the components idempotently.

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
| `--endpoint` | Yes | Agent endpoint (`https://<your-agent>.azuresre.ai`, from the agent **Overview**; Form B of the grant script also prints it) |
| `--agent-client-id` | Yes | Client ID of the agent managed identity |
| `--subscription-id` | Yes (1+) | Subscriptions to review; repeat it or separate with commas |
| `--organization-name` | No | Name shown in the report |
| `--logo` | No | `.png`, `.jpg`, `.svg` or `.webp`, up to 200 KB, embedded in the report |
| `--schedule` | No | Also creates the monthly scheduled task (step 7) |
| `--dry-run` | No | Validates everything without calling the API |

The output shows `1/4 Python tool`, `2/4 Skill`, `3/4 Subagent` and `4/4 Scheduled task`.

## Step 6 - First run in the chat

**⑯** Open **New chat**, type `/agent` and pick **rbac-access-reviewer** (typing `@` no longer opens a picker). The chip **Agent: rbac-access-reviewer** appears next to **+**. Then send:

```text
Run the Azure RBAC privileged access review and give me the report.
```

![/agent: pick rbac-access-reviewer](images/newui-chat-pick.png)

**1** `/agent` + the subagent name · **2** pick `rbac-access-reviewer`.

![Agent: rbac-access-reviewer chip and the prompt, ready to send](images/newui-chat-ready.png)

**1** the **Agent: rbac-access-reviewer** chip · **2** the prompt · **3** send.

**⑰** The answer includes the executive summary, the Owner decisions, the main signals, the first assignments to review, the coverage with the **required actions**, and under **Artifacts & links** the three files. Click to download the HTML, CSV and JSON.

![Agent answer with coverage, required actions and download links](images/17-chat-result-downloads.png)

*Answer of an earlier run; today's portal labels may differ. In this lab run the identity did not have `GroupMember.Read.All`, so the agent declared partial coverage and told exactly which permission to add. That is the expected behavior: it never hides a failed read.*

### What the HTML report contains

The HTML is a single offline file (no external dependencies). It opens in any browser and can be attached to an audit or a change request. It starts with the verdict (**Action required** when something can be removed or needs a review), the decision bar and the Owner KPIs; the top bar links to each section and has a **Print / PDF** button.

**Scope and signals:** the decision per scope level (Management Group, subscription, resource group, resource) and the count of each review signal. Select a signal to list its assignments in the register.

![Scope and review signals](images/21-report-scope-and-signals.png)

**Top identities and next steps:** the identities with more privileged assignments and the recommended actions in order (safe cleanup first, then individual review, then PIM). Each step links to the matching assignments in the register.

![Top identities and next steps](images/22-report-top-identities-next-steps.png)

**Assignment register:** every privileged assignment with decision, reason, recommended action, role, tier, scope, principal type, last sign-in and signals. It can be searched (names, scopes or IDs), sorted, filtered by decision (here, *Remove · orphaned*), tier, identity type, scope level or review signal, and exported to CSV.

![Register filtered to Remove · orphaned](images/23-report-register-filtered.png)

**Coverage and method:** what was read correctly and what failed, so the reader knows whether the review is complete (a partial review is also flagged in the verdict), and how each decision is made.

![Coverage section](images/24-report-coverage.png)

The report is responsive, so it can be read on a phone (on narrow screens each register row becomes a labelled card). **Print / PDF** produces an A4 document with every assignment of the register, not only the rows shown on screen, and the report title, date and page numbers in the footer:

<img src="images/25-report-mobile.png" alt="Report on a mobile phone" width="320">

The **CSV** has one row per privileged assignment (for spreadsheets and change requests) and the **JSON** has the full result, including the counts, coverage and assignment IDs (for automation or Power BI).

## Step 7 - Schedule the monthly review

**⑱** Open **Automation** (left menu) → **Create ▾** → **Scheduled task** (the other options are *HTTP trigger* and *Connector trigger*).

![Automation → Create ▾ → Scheduled task](images/newui-task-menu.png)

**1** Automation · **2** Create ▾ · **3** **Scheduled task**.

**⑲** Fill in the form:

| Field | Value |
|---|---|
| Task name | `Azure RBAC - Monthly privileged access review` |
| Response subagent | `rbac-access-reviewer` |
| Task details | The monthly prompt below |
| Frequency | **Monthly**, **Day of month** `1`, **Time of day** the time you prefer. The time list uses your browser time zone: 09:00 in Madrid in winter is 08:00 UTC (`0 8 1 * *`). For an exact UTC time, choose **Custom cron** and type `0 8 1 * *` in **Cron expression (UTC)** |
| Start on, Repeat until, Model tier, Set a run limit | Leave the defaults (today, no end date, *General Purpose*, no limit) |
| Message grouping for updates | **Use same chat thread** (the default; every month in one thread shows the trend) |
| Agent autonomy level | **Autonomous (Default)**: the agent only reads, there is nothing to approve |

```text
@rbac-access-reviewer Run the monthly Azure RBAC privileged access review and give me the links to the HTML report, CSV and JSON with the executive summary, Owner decisions, coverage and required actions.
```

![Create scheduled task filled in](images/newui-task.png)

**1** *Task name* · **2** *Response subagent* · **3** *Task details* · **4** *Frequency* = *Monthly* · **5** *Day of month* `1` · **6** *Time of day* `9:00` in the browser time zone (GMT+1) = 08:00 UTC · **7** *Message grouping for updates* = *Use same chat thread* · **8** *Create task*.

Select **Create task**.

## Customize: organization name and logo

By default the report shows an **Azure SRE Agent** wordmark. To show your organization (or your customer's):

- **Option A (portal):** before pasting the code, set line 41 `ORGANIZATION_NAME = "Contoso"` and line 42 `LOGO_DATA_URI = "data:image/png;base64,<...>"`. To get the data URI in PowerShell:

  ```powershell
  "data:image/png;base64," + [Convert]::ToBase64String([IO.File]::ReadAllBytes("logo.png")) | Set-Clipboard
  ```

- **Option B (script):** add `--organization-name "Contoso" --logo logo.png`.

Keep the logo small (under 200 KB; a 300-600 px wide PNG or an SVG is ideal), because it is embedded in every report. Get approval before using a customer logo, and do not commit it to a public repository.

---

## Validation checklist

- [ ] The agent identity has **Reader** on every subscription to review (or on the Management Group).
- [ ] The four Graph application permissions are listed under **Security > Permissions > Admin consent** of the agent identity in Entra ID.
- [ ] Lines 34-35 of the tool code have the real Client ID and subscriptions.
- [ ] The tool test returns `report_url`, `csv_url` and `json_url`.
- [ ] The skill has only the `generate-rbac-privileged-review` tool.
- [ ] The subagent has only that skill and that tool.
- [ ] The chat run returns the three links and the coverage is **complete** (or partial with a clear reason).
- [ ] The monthly scheduled task exists, uses the same chat thread and is enabled.
- [ ] The first "Remove · orphaned / redundant" list has been reviewed by the subscription owner before any change.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Configuration required: MANAGED_IDENTITY_CLIENT_ID ...` or `... SUBSCRIPTION_IDS ...` | Placeholders not replaced | Step 4, or use Option B |
| `Could not get an Azure Resource Manager token` | Wrong Client ID, or the identity is not assigned to the agent | Step 1; use the Client ID, not the Object ID |
| `AuthorizationFailed` on a subscription, coverage partial | No Reader on that subscription, or not propagated yet | Run the grant script for it; wait up to 30 minutes |
| "N groups could not be read", "Unresolved identity" | Missing `GroupMember.Read.All` (or `Group.Read.All`) | Grant it (grant script without `-SkipGraph`) and run again |
| Last sign-in empty for all identities | Missing `AuditLog.Read.All`, or the tenant has no Entra ID P1/P2 | Grant it; sign-in activity requires Entra ID P1 or P2 |
| PIM eligibilities always 0 | No PIM for Azure resources in use, or not readable | Expected if PIM is not used; that is the roadmap item |
| Tool timeout | Very large estate | Increase **Timeout (seconds)** (900 is the portal maximum) or split the subscriptions between two tools |
| HTTP 401/403 in the deploy script | Your user lacks the SRE Agent roles | Assign **SRE Agent Administrator** (or **SRE Agent Author** + **SRE Agent Standard User**) on the agent; Azure Owner does not replace them |
| The agent rewrites the report or does not show links | Subagent without the skill, or other tools selected | Check steps ⑬-⑭: only that skill and that tool |

## Security and limits

- **Read only by design**: Reader + Graph read. The code only sends read requests (`GET` to ARM and Graph; Graph lookups are grouped in `$batch` calls that contain only `GET` requests), and with these permissions it cannot create, modify or delete assignments, groups, identities or PIM eligibilities. The instructions forbid it even if a user asks.
- **No secrets**: tokens come from the agent managed identity at run time; nothing is stored in the code.
- **Removals are human**: the report proposes; a person executes the change through the organization's change process. Review "Remove · redundant" items with the owner first if the parent assignment is due to expire or be removed.
- **Scope**: Azure RBAC on the configured subscriptions, including assignments inherited from Management Groups. It does **not** review Microsoft Entra ID directory roles, Microsoft 365 admin roles or data-plane permissions (Key Vault access policies, SQL users, storage SAS).
- **Point-in-time snapshot**: each run reflects the state at that moment; the monthly thread shows the trend.
- **Data handling**: the files contain names, UPNs and object IDs. Treat them as internal confidential data and share them only with the access reviewers.
- **Screenshots** in this guide come from a Microsoft lab tenant; tenant, subscription and personal identifiers are redacted. The portal screenshots of steps 5-7 were checked against the portal on 9 December 2026 (captured on 16 November or 9 December 2026) without saving anything; the chat answer comes from an earlier run.

## Copy-ready prompts

In the chat, select the subagent first (**New chat** → `/agent` → `rbac-access-reviewer`) and paste the prompt without the leading `@rbac-access-reviewer`. In a scheduled task, paste it as it is: the **Response subagent** field selects the subagent.

| Goal | Prompt |
|---|---|
| Monthly review (EN) | `@rbac-access-reviewer Run the monthly Azure RBAC privileged access review and give me the links to the HTML report, CSV and JSON with the executive summary, Owner decisions, coverage and required actions.` |
| Revisión mensual (ES) | `@rbac-access-reviewer Ejecuta la revisión mensual de accesos privilegiados de Azure RBAC y entrégame los enlaces al informe HTML, CSV y JSON con el resumen ejecutivo, decisiones Owner, cobertura y acciones requeridas.` |
| Safe cleanup list | `@rbac-access-reviewer From the latest review, list only the Owner assignments marked "Remove · orphaned" or "Remove · redundant", with the scope, the assignment that already covers the access for redundant ones and the ID of each, so I can prepare an approved change. Do not remove anything.` |
| PIM roadmap | `@rbac-access-reviewer Which tier 0 and tier 1 assignments are permanent, and which should be the first candidates to move to just-in-time access with Privileged Identity Management, starting with human identities at Management Group or subscription scope?` |
| Non-human identities | `@rbac-access-reviewer Show me the non-human identities (service principals and managed identities) that can write role assignments, with their scope, whether they come from another tenant and their last sign-in.` |
| Coverage check | `@rbac-access-reviewer Is the last review complete? If coverage is partial, tell me exactly which subscriptions or Microsoft Graph reads failed and which permission is missing.` |

## References

- [Azure SRE Agent overview](https://learn.microsoft.com/azure/sre-agent/overview)
- [Azure SRE Agent user roles and permissions](https://learn.microsoft.com/azure/sre-agent/user-roles)
- [Best practices for Azure RBAC](https://learn.microsoft.com/azure/role-based-access-control/best-practices)
- [Remove Azure role assignments (including "Identity not found")](https://learn.microsoft.com/azure/role-based-access-control/role-assignments-remove)
- [Eligible and time-bound role assignments in Azure RBAC (Privileged Identity Management)](https://learn.microsoft.com/azure/role-based-access-control/pim-integration)
- [Microsoft Graph permissions reference](https://learn.microsoft.com/graph/permissions-reference)
