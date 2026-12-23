# Case 00 — SRE use-case builder

**Describe an operations idea in one sentence. Get back a working, tested Azure SRE Agent use case.**

`/agent sre-usecase-builder` turns *"I need a weekly report of orphaned Azure resources"* into a Python tool whose code was
generated, linted, self-tested with the network blocked and checked against your real data. It also gives you
the Skill, Subagent and Scheduled task blocks to paste in Builder, the exact permissions the agent needs, a setup guide,
and the same use case as a case folder that deploys with one command (IaC), like every case of this field guide.
It asks no questions unless it cannot know where the data lives.

| | |
|---|---|
| **Audience** | Microsoft and partner engineers, customer platform / SRE teams building their own SRE Agent scenarios |
| **Time to install** | 5 minutes with the deploy script, about 15 minutes by hand in Builder |
| **Time per new use case** | 2–4 minutes of chat, then one command (`./iac/deploy.ps1`) or 10 minutes of copy-paste in Builder |
| **Permissions it needs** | None of its own. It reads only what the agent managed identity can already read, so it can live-check the generated tool |
| **Status** | Deployed and run live end to end: builder → generated tool → generated subagent → report → scheduled task (evidence below) |

### Watch it: from one sentence to a scheduled use case

[![Tutorial video: the SRE use-case builder from one sentence to a scheduled use case](docs/video/sre-usecase-builder-tutorial-poster.jpg)](docs/video/sre-usecase-builder-tutorial.mp4)

*Click the image to play the full montage C (MP4, 2:05, 35.2 MB, no audio). Every step is captioned on screen and every speed-up is labelled. The [field-guide walkthrough](https://marioaguileraaa.github.io/sre-agent-use-cases/#tutorial) has seven keyboard-accessible chapters and copyable steps; it waits for you to press Play.*

A real run with kit 3.2.1 on a lab Azure SRE Agent on 14 December 2026, in today's portal (names and identifiers
replaced). Montage C uses the blue PowerShell deployment view. Step 4 animates selected literal output of the two real deploy runs; the published 125-second montage is not cut down. This anonymized lab is separate from the fictional Contoso self-test sample below.

| Step | What you see |
|---|---|
| 1 | **Describe the idea.** New chat, `/agent sre-usecase-builder`, and one sentence: *"I need a weekly report of orphaned Azure resources, like unattached disks, unused public IPs and network cards, empty App Service plans and old snapshots, so each team can clean up what it no longer uses."* |
| 2 | **The builder writes and tests it.** No questions: it picks the `orphaned-resources` recipe, checks Reader access, generates the code (lint PASS), runs the self-test (19/19 rules) and a live read (25 rows). The full answer arrived in under 90 seconds |
| 3 | **Download the case.** The answer with its verification (`READY_LIVE_VERIFIED`) and **Deploy with one command**: `orphaned-resources-case.zip` with the tool, skill, subagent and deploy script. Keep the field-guide clone for its shared IaC engine |
| 4 | **Deploy it with one command.** From the root of that clone, extract the ZIP into `generated`, then enter `generated/orphaned-resources` (not `case_0_v3`, which installs the builder). `./iac/deploy.ps1 -Location swedencentral -WhatIf` shows the plan and deploys nothing in Azure. After approval, the same command without `-WhatIf`, in the same folder and session, creates a new agent with its identity, Log Analytics and Application Insights, gives the identity Reader on the subscription and adds the tool, skill, subagent and weekly task (`Done in 04:51`). Deployment requires Owner and may incur agent, model/runtime, monitoring and query costs |
| 5 | **Run your new subagent.** `/agent orphaned-resources` in the agent the deploy created: a live report from the lab's Azure data, 36 findings, including 16 of potentially billable resource types. These are not 16 charges or measured savings |
| 6 | **Open the report.** Counts that filter the register, where to start (a paid App Service plan with no apps), a record per resource with what to review, and review by owner |
| 7 | **Already scheduled.** Automation shows `orphaned-resources-weekly`, created by the deploy: Mondays 07:00 UTC (`0 7 * * 1`) |

Chapter starts: **0:06** Describe the idea · **0:18** The builder writes and tests it · **0:24** Download the case · **0:36** Deploy it with one command · **1:06** Run your new subagent · **1:30** Open the report · **1:48** Already scheduled.

### What's new in kit 3.2.2 (15 December 2026)

- **Honest live readiness.** `READY_LIVE_VERIFIED` now requires real input rows from every expected source and validation of its required fields, including count-only sources. A successful empty read or missing evidence stays `READY`, with the source and next check explained; it is not a permission failure or proof of zero findings. Failed reads and field mismatches remain `READY_LIVE_ISSUES`; unknown configuration remains `READY_WITH_INPUTS`.
- **A shorter first answer.** Status and next step, one named case ZIP, a clearly **SIMULATED** sample and a `-WhatIf` preview come first. The ZIP name and URL survive the 3,800-character result budget. Full manual blocks, exact permissions, setup and code remain paged through `get <name>/<part>` on demand, not fetched in full for every first reply.
- **Separate deployment choices.** Generated guides separate prerequisites/customization, extraction, new-agent preview, approved execution, and the alternative existing-agent preview/execution. No copy block mixes both destinations or includes a real deployment alongside its preview. The kit itself deploys nothing.
- **Resume with the spec.** Use the builder to create/adapt a reusable workflow, not to run an existing report. Direct `/agent` selection stays in the current thread; `Agent`-tool delegation receives only the explicitly supplied task/context ([platform contract](https://sre.azure.com/docs/concepts/subagents)). In another thread provide the `*-spec.json`; the builder asks for it if absent and does not claim to recover an old ZIP. Both install routes retain `handoffDescription` for compatibility.

Validated locally with mocked live receipts and offline self-tests. **No 3.2.2 Azure deployment or live run is claimed.** The seven recipes, report design and historical 3.2.1 video/lab evidence below are unchanged. Existing deployed builders are not updated until their operator deliberately installs this patch.

### What's new in kit 3.2.1 (14 December 2026)

- **New recipe `orphaned-resources`: Azure waste, not only disks.** One read-only Azure Resource Graph scan (Reader is
  enough) finds 16 types of resources that nothing uses any more: unattached managed disks, snapshots older than 90
  days, empty App Service plans, empty SQL elastic pools, unassociated public IPs, load balancers without backends, NAT
  gateways without subnets, application gateways without backend targets, virtual network gateways without connections,
  private DNS zones without virtual network links, disconnected private endpoints, DDoS protection plans that protect
  nothing, and unattached network interfaces, network security groups, route tables and virtual networks without
  subnets. AKS-managed resources, Azure Site Recovery replica disks and backup disks are left out.
- **Waste versus hygiene.** Each type carries a *Costs money* flag (yes for the types Azure bills while idle). The report
  counts them in a KPI, filters them with a register chip, marks every paid item and ranks paid rules first in *Where to
  start*. No prices or amounts are estimated.
- **19 rules with a suggested check each**, by real waste: Premium or Ultra disks unattached for 30+ days, empty paid
  App Service plans, empty elastic pools and idle gateways are high; free leftovers (network interfaces, NSGs, route
  tables, empty virtual networks, free or consumption plans) are low. The report reviews by the `owner` tag and falls
  back to the resource group when a resource has none. The report stays read-only: a person decides.
- **The builder picks it from one plain sentence.** `catalog` now accepts the user's idea and returns the matching
  recipes; a large recipe is scaffolded by reference (`{"recipe": "orphaned-resources"}`, plus only what changes, for
  example the brand). New spec fields: `recipe`, `flag`, `review_by` as a fallback list, `only_findings` on a source and
  `credit`.
- **Report polish for many indicators**: past six KPIs, the first four stay as tiles and the rest become a compact board
  (zeros dimmed and listed last); the chat answer lists the non-zero KPIs and names the zero ones in one line;
  register columns share the width by their content; self-test data now keeps names, resource groups and
  subscriptions consistent, and gives each resource type its own names, SKUs and sizes.
- The example is now [`examples/orphaned-resources/`](examples/orphaned-resources/) (it replaces
  `examples/orphaned-managed-disks/`). Detection logic adapted from
  [dolevshor/azure-orphan-resources](https://github.com/dolevshor/azure-orphan-resources) (MIT); see [Credits](#credits).

### What's new in kit 3.2.0 (14 December 2026)

- **A report you can work from**, at the level of the field guide's current cases: a dated snapshot with a read-only
  chip; KPI tiles whose every count filters the register (with a ✕ chip to clear it); *Where to start* with the
  suggested check of each rule and **View N** buttons; one register row per item (not per finding) with a record panel
  that lists what to review, most urgent first; review by owner or resource group; optional time charts with a
  threshold and an interval inspector, and heartbeat strips; changes since the previous report as an event log;
  coverage receipts (unknown is never zero); CSV of exactly the filtered rows; and *How it's calculated*, closed.
- **Self-test data that looks real** (fictional names, groups, regions, SKUs, owners) and fires every rule, so the
  self-test report is a credible demo.
- **One-command deployment of each generated use case**: the builder also returns `<name>-case.zip` with
  `iac/case.json` and `iac/deploy.ps1` for the shared engine [`shared/iac`](../shared/iac/README.md), with `-WhatIf`
  and `-ExistingAgentId`. See [Deploy a generated use case with one command](#deploy-a-generated-use-case-with-one-command-iac).
- New spec fields: `action` on each rule, `review_by` and `series`. The generated tool's answer to the chat stays under
  about 3,000 characters.

---

## Contents

1. [Deploy everything with one command (IaC)](#deploy-everything-with-one-command-iac)
2. [Business value](#business-value)
3. [Why this design: lessons from the previous designer](#why-this-design-lessons-from-the-previous-designer)
4. [How it works](#how-it-works)
5. [Prerequisites](#prerequisites)
6. [Install — option A: deploy script (5 minutes)](#install--option-a-deploy-script-5-minutes)
7. [Install — option B: by hand in Builder, step by step](#install--option-b-by-hand-in-builder-step-by-step)
8. [Use it: create a new use case from chat](#use-it-create-a-new-use-case-from-chat)
9. [Deploy, run and schedule the generated use case](#deploy-run-and-schedule-the-generated-use-case)
   ([one command](#deploy-a-generated-use-case-with-one-command-iac) or by hand)
10. [Report design: branded HTML and PDF](#report-design-branded-html-and-pdf)
11. [Permissions for the generated use cases](#permissions-for-the-generated-use-cases)
12. [What it can build](#what-it-can-build)
13. [Live evidence](#live-evidence)
14. [Troubleshooting and Builder gotchas](#troubleshooting-and-builder-gotchas)
15. [For maintainers: build and test the kit](#for-maintainers-build-and-test-the-kit)
16. [Files in this folder](#files-in-this-folder)
17. [Credits](#credits)

---

## Deploy everything with one command (IaC)

**The easiest way:** run [`./Install.ps1`](../Install.ps1) in the root of the repository. It asks a few questions and
installs the builder, alone or with other cases, in a new agent or in the one you have
([details](../shared/iac/README.md)). The script of this section asks no questions, for automation.

Same tenant. One PowerShell script creates the Azure SRE Agent and installs the builder in it, instead of option A or
B below.

| What | Created by |
|---|---|
| Resource group, Log Analytics, Application Insights, the Azure SRE Agent and its user-assigned managed identity (outbound access in **Limited** mode, with `*.blob.core.windows.net`, `*.kusto.windows.net` and `*.sharepoint.com` added for the Blob, Azure Data Explorer and SharePoint sources), and SRE Agent Administrator for you | [`shared/iac/agent.bicep`](../shared/iac/agent.bicep) |
| **Reader** for the identity on the subscription, so the builder can check the tools it generates against live data. The builder itself needs no role | [`iac/deploy.ps1`](iac/deploy.ps1) |
| The tool `sre-usecase-builder-kit`, the skill and the subagent `sre-usecase-builder`. No scheduled task: each generated use case comes with its own | [`iac/case.json`](iac/case.json), through the agent API |

**You need:** Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI 2.60 or later; **Owner**, or **Contributor
plus User Access Administrator**, on the hosting subscription; and a region where Azure SRE Agent is available.
User Access Administrator alone cannot create resources. Installation creates resources, role assignments and agent objects;
SRE Agent, model/runtime, monitoring and queries may incur costs. Review the intended tenant/subscription and preview first.
If you already cloned the guide, skip cloning and enter `case_0_v3` in that clone.

**In Cloud Shell**, the script asks you to sign in once more with a code. Some organizations block this; if yours does,
run the script from PowerShell 7 on your computer ([details](../shared/iac/README.md#azure-cloud-shell)).

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases/case_0_v3
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
```

After reviewing and approving the plan, stay in the same folder and PowerShell session. Only this separate command deploys; do not clone or change directory again:

```powershell
./iac/deploy.ps1 -Location swedencentral
```

`-SubscriptionIds a,b` or `-ManagementGroupId` (where the identity gets Reader), `-SkipGrant` (no role at all),
`-ExistingAgentId` (add the builder to an agent you already have, like option A; if the agent's outbound access is
Limited, the script lists the hosts to add) and the other parameters are described in
[shared/iac](../shared/iac/README.md#parameters). The generated use cases need the roles in
[Permissions](#permissions-for-the-generated-use-cases); Microsoft Graph permissions need an administrator.

The agent's outbound access is **Limited**, so `brand` can only read websites in its allowed hosts. Before you ask for
a report in a company's design, add the company's website (for example `www.contoso.com`) in **Settings** >
**Workspace configuration** > **Networking**; otherwise the builder warns that the site is not readable and uses the
default design.

When it finishes, wait about **15 minutes** (a new agent prepares its Python environment and the permissions
propagate). Then open **New chat**, type `/agent`, pick `sre-usecase-builder` and describe an idea, for example *I need a weekly report of orphaned Azure resources, like unattached disks, unused public IPs and network cards, empty App Service plans and old snapshots, so each team can clean up what it no longer uses.* It is safe to run the script again; it prints the commands that remove everything it created.
Each use case the builder generates then deploys the same way, with its own `iac/deploy.ps1`
([details](#deploy-a-generated-use-case-with-one-command-iac)).

Checked on 11 December 2026 in a lab, on an agent that the case 15 script had just created: the script added the
builder in 2 min 48 s (26 seconds with `-ExistingAgentId`); the saved kit answered `catalog` (kit 3.1.2) in 2 seconds
and `environment` in 6 seconds, finding the subscription, its Reader role and the Log Analytics workspaces through the
agent identity, and `brand` reported a website outside the allowed hosts as not readable (HTTP 403).

---

## Business value

| Without the builder | With the builder |
|---|---|
| Each new scenario is a small software project: discovering the API, writing Python, guessing column names, debugging in the Builder playground, and writing a skill and subagent prompts | One sentence in chat. The kit writes the code from a declarative spec, so each use case starts from the same tested engine |
| Code is often handed over untested, with placeholders that fail on the first run | The code is linted, self-tested and, when the identity allows it, run against live data **before** it reaches the user |
| Every report looks different, and there is no "what changed since last time" | Every generated report has the same interactive design as the field guide's cases: verdict, KPI counts that filter the register, where to start, a record per item with what to review, review by owner, changes since the previous run, coverage receipts, and downloadable HTML, **PDF**, CSV and JSON files. Name a company and the report carries its logo, colours and font, read from its website |
| Each new scenario is deployed by hand, object by object | Each generated use case also comes as a case folder that deploys with one command (`./iac/deploy.ps1 -WhatIf`, then without it), on a new agent or on the one you have |
| Permissions are found by trial and error (`403` in production) | The exact `az` commands per data source come with the blocks, and the agent's existing roles are detected |
| Customers wait for an expert to build each scenario | Customer teams build their own scenarios safely: generated tools are **read-only by design** |

The result is less time from idea to a scheduled, trustworthy report, and a repeatable pattern that field teams
can show in a customer session and leave behind as a self-service capability.

---

## Why this design: lessons from the previous designer

The previous designer (`sre-scenario-designer`, now retired and replaced by this builder) was used by real customer teams. Their feedback was consistent: *"it keeps asking for
more parameters and we don't know how to continue."* Reviewing it against the live platform found 7 root causes:

| # | Previous designer | This builder |
|---|---|---|
| 1 | **Question-driven.** It interviewed the user, and any unknown value blocked delivery | Acts on the first message. It picks defaults, says which ones it chose, and turns unknown values into `<placeholders>` (status `READY_WITH_INPUTS`) instead of more questions. At most one message with 3 questions, and only when the data source itself is unknown |
| 2 | **Contradictory instructions** between the skill, the subagent and the blueprint | One short skill, one short subagent prompt and a single workflow table |
| 3 | **The LLM wrote the Python by hand.** The code was untested and had placeholders, so it broke on the first run | The LLM writes only a **JSON spec**. A fixed, tested engine generates the code, then lints it, self-tests it and live-checks it |
| 4 | **Closed catalog** of 6 hard-coded scenarios | 8 generic source types plus 7 recipes as templates. Any KQL, Resource Graph, Graph, ARM, Cost Management, ADX, SharePoint Excel/CSV or Blob file source works |
| 5 | **A 128 KB blueprint** returned to the model | Compact results, always under the platform's ~4,000-character tool-result limit, with paged `get` for long parts |
| 6 | **Tool results over 4 KB were silently truncated** by the platform, so the model invented the missing code | A budget and paging system (`get <name>/<part>/<page>`): nothing is ever cut |
| 7 | **The Builder Test playground did not detect `main()` parameters** in long files | `main()` sits at the top of every generated file; the build asserts it |

---

## How it works

```mermaid
flowchart LR
    U["User idea<br/>(one sentence, any language)"] --> A["Subagent<br/>sre-usecase-builder"]
    A -- "catalog / environment / brand" --> K["Python tool<br/>sre-usecase-builder-kit"]
    A -- "writes JSON spec" --> K
    K --> G["Generated tool<br/>run-&lt;name&gt;.py"]
    G --> L["lint"] --> S["self_test<br/>(network blocked)"] --> D["live discover<br/>(agent identity)"]
    D --> B["4 Builder blocks<br/>+ permissions + SETUP.md"]
    D --> Z["case ZIP<br/>iac/case.json + iac/deploy.ps1"]
    B --> U
    Z --> U
```

1. **catalog**: the subagent sends the user's idea and gets the matching recipes (or reads the compact list of recipes, source types and spec fields) and picks the closest one. A large recipe such as `orphaned-resources` is used by reference, as is.
2. **environment**: the kit discovers what the agent managed identity can see: subscriptions, Log Analytics workspaces (real `customerId`), storage accounts, and the Azure roles and Graph app roles already granted.
3. **brand** (only when the idea names a company or a website): the kit reads the public website once and returns the official logo (SVG when the site has one), the primary and accent colours and the closest font preset. The logo is cached and embedded by the kit; it never passes through the chat.
4. **spec**: the subagent writes a declarative JSON spec with sources, rules, KPIs, tables, charts, labels and schedule.
5. **scaffold**: the kit validates the spec, generates `run-<name>.py`, lints it, runs it in `self_test` mode with the network blocked, and then runs `discover` against live data when the identity can.
6. **First reply**: honest status and next step, a single named case ZIP, a clearly simulated sample and a preview with `-WhatIf`. Full setup, exact permissions or manual blocks come from `get <name>/iac`, `permissions`, `setup` or `answer` on demand; long parts are paged.

**The generated tool** is one Python file driven entirely by a `CONFIG = {...}` block:

`main(mode = report | discover | self_test, publish = no | yes, lookback_days = 0)`

| Mode | What it does |
|---|---|
| `self_test` | Synthetic data, no network. Proves the rules, KPIs, comparison, HTML and PDF |
| `discover` | Reads a few live rows per source and lists the real columns. Writes nothing |
| `report` | Live run that produces the HTML report, its PDF, CSV and JSON. `publish=yes` also uploads the report and its history snapshot to SharePoint or Blob for the next comparison |

To change a use case later, edit only `CONFIG` (queries, thresholds, rules, KPIs, tables, charts, brand, publishing). No other code changes are needed.

---

## Prerequisites

| Need | Detail |
|---|---|
| Azure SRE Agent | An existing agent and access to its portal (or let the [one-command deployment](#deploy-everything-with-one-command-iac) create one) |
| Your role on the SRE Agent resource | **SRE Agent Administrator**, or **SRE Agent Author** plus **SRE Agent Standard User** (Azure portal > the SRE Agent resource > Access control (IAM)) |
| Option A only | Python 3.9+, `pip install requests`, Azure CLI signed in (`az login`) |
| Agent managed identity | Nothing extra for the builder itself. For live checks, the generated use cases need read roles on their sources (see [Permissions](#permissions-for-the-generated-use-cases)) |

Find the user-assigned managed identity attached to the agent. In the Azure portal it is in the agent's resource
group, named `id-…` or after the agent (`<agent-name>-<suffix>`). Open it and record **Overview > Client ID**
(and **Object (principal) ID** where a role assignment needs it). Azure CLI returns both from the agent itself:

```powershell
az resource show --resource-group <AGENT_RESOURCE_GROUP> --name <AGENT_NAME> --resource-type Microsoft.App/agents --api-version 2026-07-01 --query identity.userAssignedIdentities
```

---

## Install — option A: deploy script (5 minutes)

Download this folder (or clone the repo) and run:

```powershell
az login
pip install requests
python deploy-to-sre-agent.py --endpoint https://<your-agent>.azuresre.ai --subscription <subscription id of the agent>
```

The agent URL is the address in your browser when the SRE Agent portal is open, up to `.azuresre.ai`.

The script:

1. Creates or updates the Python tool `sre-usecase-builder-kit` (timeout 300 s), the skill `sre-usecase-builder`, and the subagent `sre-usecase-builder` with the skill and tool linked.
2. Runs the kit once in the agent sandbox (`operation=catalog`) and prints `status: OK`, `kit_version: 3.2.2` and the 7 recipes. The output below is a historical 3.2.1 example, not a 3.2.2 live run.

```text
OK  tools/sre-usecase-builder-kit  (202)
OK  skills/sre-usecase-builder  (202)
OK  agents/sre-usecase-builder  (202)
Sandbox smoke test: {'status': 'OK', 'kit_version': '3.2.1', 'recipes': ['vm-heartbeat-gaps', ...]}
Done. In the agent chat run:  /agent sre-usecase-builder  and describe your use case.
```

Use `--dry-run` to see what would be sent without changing anything. Running it again updates the three objects in place.

Then go to [Use it](#use-it-create-a-new-use-case-from-chat).

---

## Install — option B: by hand in Builder, step by step

Three objects, created in this order: **Python tool → Skill → Subagent**. Red numbered boxes show where to click.

### B1. Python tool `sre-usecase-builder-kit`

**Build + configure > Agent Canvas > Create ▾ (arrow) > Tool › Python tool**

![Build + configure > Agent Canvas > Create ▾ > Tool > Python tool](docs/images/newui-menu.png)

**1** Build + configure · **2** Agent Canvas · **3** the ▾ arrow next to **Create** (not the button) ·
**4** Tool › · **5** **Python tool**.

The dialog has three tabs: **Code**, **Test playground** and **Identity**. On the **Code** tab:

| Field | Value |
|---|---|
| Tool Name | `sre-usecase-builder-kit` (36 characters at most) |
| Description | The text below: `TOOL_DESCRIPTION` of [`deploy-to-sre-agent.py`](deploy-to-sre-agent.py) (lines 28–35) without the Python quotes |
| Timeout (seconds) | `300` (the default is 120) |
| Code | Paste the whole [`sre-usecase-builder-kit.py`](sre-usecase-builder-kit.py). No edits needed |

```text
Builds working Azure SRE Agent use cases. operation=catalog returns a compact index of recipes, source types and spec fields (spec_json=<recipe or topic> returns its details); environment discovers what the agent identity can read (subscriptions, Log Analytics workspaces, storage, roles); brand reads a customer website and proposes the report identity (official logo, colours, font) with a sample branded report; probe reads a few live rows for a spec; scaffold generates, lints, self-tests and live-checks the Python tool, whose report is a branded interactive HTML plus a PDF of the same design, and packs a case folder that deploys with one command (IaC); get returns the generated Builder blocks, code, guides and IaC page by page; lint checks tool code. Every result fits the tool-result size limit.
```

There is no *Requirements* field and no parameter editor: the parameters come from `def main(...)`.

![Code tab: name, timeout, description, code](docs/images/newui-code.png)

**1** *Tool Name* `sre-usecase-builder-kit` · **2** *Timeout (seconds)* `300` · **3** *Description* ·
**4** code editor: Ctrl+A and paste the whole file · **5** *Create tool*, grey until you run a test.

On the **Identity** tab, leave **Enable Azure Identity OFF**. The kit uses the agent managed identity that the sandbox already provides.

![Identity tab: leave OFF](docs/images/newui-identity.png)

**1** Identity tab · **2** *Enable Azure Identity* Off.

**Create tool stays disabled until you run a test.** Open **Test playground**, type `catalog` in the empty `operation` box, and click **Test**:

![Test playground: operation=catalog, Test](docs/images/newui-playground.png)

**1** Test playground tab · **2** **Test** · **3** `operation` = `catalog` (the boxes start empty) ·
**4** *Create tool*, still grey.

Expected result: **Function test succeeded**, with `status: OK`, `kit_version: 3.2.2` and the recipe list (the capture below is from an earlier 3.0.0 run; today's portal labels may differ):

![Function test succeeded](docs/images/04b-python-tool-test-result.png)

Then **Create tool** turns active: click it.

### B2. Skill `sre-usecase-builder`

**Build + configure > Agent Canvas > Create ▾ > Skill**

![Create ▾ > Skill](docs/images/newui-skill-menu.png)

**1** the ▾ arrow next to **Create** · **2** **Skill**.

| Field | Value |
|---|---|
| Name | `sre-usecase-builder` |
| Description | First paragraph of the front matter in [`skills/sre-usecase-builder/SKILL.md`](skills/sre-usecase-builder/SKILL.md) (`description:`) |
| SKILL.md content | The whole [`SKILL.md`](skills/sre-usecase-builder/SKILL.md) |

The order matters: **first** paste the whole `SKILL.md` in the editor on the right. Its front matter fills
*Name* and *Description*. Choose the tool **after** pasting: pasting the full file replaces the front matter
and drops a tool chosen before.

![Skill form: paste SKILL.md first](docs/images/newui-skill.png)

**1** SKILL.md editor: paste the whole file first · **2** *Name* and **3** *Description* are filled in ·
**4** *Choose tools* (next).

In **Choose tools**, search `sre-usecase-builder-kit`, expand the **PythonFunctionTool** group, tick only
that tool (never the group checkbox) and click **Close panel**:

![Skill: choose tools](docs/images/newui-skill-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `sre-usecase-builder-kit` ·
**4** *Close panel*.

Check the tool chip and the `tools:` line in the editor, then click **Create**:

![Skill: create](docs/images/newui-skill-chip.png)

**1** tool chip · **2** `tools:` line in the front matter · **3** *Create*.

### B3. Subagent `sre-usecase-builder`

**Build + configure > Agent Canvas > Create ▾ > Custom agent** (or the **Create** button)

![Create button or Create ▾ > Custom agent](docs/images/newui-agent-menu.png)

**1** **Create** button (opens the form directly) · **2** the ▾ arrow · **3** *Custom agent* (same form).

| Field | Value |
|---|---|
| Custom agent name | `sre-usecase-builder` |
| Description | Create or adapt a reusable SRE Agent use case from an operations idea: tested tool, skill, subagent, schedule and deployable ZIP. Not for running an existing report. To resume in another thread, supply the spec. |
| Instructions | The whole [`skills/subagent-instructions.md`](skills/subagent-instructions.md) |

![Agent name, description and instructions](docs/images/newui-agent.png)

**1** *Custom agent name* · **2** *Description* (empty in this older capture; use the value above) · **3** *Instructions* · **4** *Choose skills*
(*Choose tools* is just below it).

**Choose skills** → `sre-usecase-builder`:

![Agent: choose skills](docs/images/newui-agent-skills.png)

**1** filter · **2** tick only `sre-usecase-builder` (not *Select all*) · **3** *Close panel*.

**Choose tools** → `sre-usecase-builder-kit`:

![Agent: choose tools](docs/images/newui-agent-tools.png)

**1** search · **2** expand the *PythonFunctionTool* group · **3** tick only `sre-usecase-builder-kit` ·
**4** *Close panel*.

Check the two chips and click **Create**:

![Agent: create](docs/images/newui-agent-chips.png)

**1** skill chip · **2** tool chip · **3** *Create*.

> Selecting skills or tools on a custom agent **replaces** the global defaults for that agent. This is intended: the builder only needs its own skill and tool.

After saving, the three objects are listed in **Agent Canvas > Table view**: the subagent in the **Agents** card
(**Custom agents**, formerly *Sub Agents*), the skill and the tool in the **Tools & skills** card (**Skills** and
**Python tools**).

---

## Use it: create a new use case from chat

Open a **New chat**, type `/` and pick the **/agent** command, then type and pick **sre-usecase-builder** (typing `@` no longer opens a picker).
Skills are listed as slash commands too, so typing `/sre-usecase-builder` straight away offers the skill of the same
name, not the specialist: type `/agent` first.

![Type / and pick /agent](docs/images/newui-chat-slash.png)

**1** New chat · **2** type `/` · **3** the **/agent** command.

![Pick sre-usecase-builder](docs/images/newui-chat-pick.png)

**1** `/agent` + the subagent name · **2** pick `sre-usecase-builder`.

Describe the idea in one or two sentences, in any language. Mention the data if you know where it is (workspace,
SharePoint site, storage account); if you don't, the builder discovers it or leaves a placeholder.

> I need a weekly report of orphaned Azure resources, like unattached disks, unused public IPs and network cards, empty App Service plans and old snapshots, so each team can clean up what it no longer uses.

This sentence matches the `orphaned-resources` recipe on the first `catalog` call, so the builder scaffolds it as is
(16 resource types, 19 rules) without questions.

![Describe the idea](docs/images/newui-chat-ready.png)

**1** the **Agent: sre-usecase-builder** chip · **2** the idea · **3** send.

To get a report in a customer's look, name the company or its website, for example *"… for Contoso (https://www.contoso.com), with its logo and colours"*.
The builder reads the logo, colours and font from the website (see [Report design](#report-design-branded-html-and-pdf)).

More ready-to-use prompts are in **[prompts.md](prompts.md)**.

The builder works on its own: catalog → recipe → environment → spec → scaffold → answer. It needed **no questions** in any of our test runs (the answer screenshots below come from an earlier run; today's portal labels may differ):

![Builder workflow in the thread](docs/images/18-builder-workflow.png)

In 3.2.2 the first answer is short; installation details remain available when needed:

| Section | What you get |
|---|---|
| First: status and next step | Use-case value and cadence, honest verification, what is missing or what to review next |
| First: download and sample | One `<name>-case.zip` link and a **SIMULATED**, not live, HTML/PDF sample |
| First: preview | Extract under `generated` in the existing clone, then preview with `-WhatIf`; review requirements, permissions and costs first |
| On demand: deployment | `get <name>/iac`: separate prerequisites, customization, preview and execution for one chosen target |
| On demand: manual/detail | `get <name>/answer` for all 4 blocks, or `permissions`, `setup`, `code`, `spec`; follow `next` until `complete` for that part |

The following captures show the earlier long-form response, still available in manual mode:

![Verification and permissions](docs/images/19-builder-verification.png)

![Builder blocks](docs/images/20-builder-blocks.png)

![Scheduled task block](docs/images/21-builder-blocks-task.png)

![Downloadable files](docs/images/22-builder-files.png)

### Status values

| Status | Meaning | Next step |
|---|---|---|
| `READY_LIVE_VERIFIED` | Lint + simulated self-test passed; every expected source returned real input rows and its required fields were checked | Review prerequisites and costs, then preview the generated case |
| `READY` | Lint + simulated self-test passed; live evidence absent, empty or incomplete | Check source scope/window and run `discover` with representative input rows; no permission failure is implied |
| `READY_WITH_INPUTS` | Code ready; some `<placeholders>` must be filled (listed in *Values to fill*) | Fill the values in `CONFIG`, then test |
| `READY_LIVE_ISSUES` | Code ready; a live read failed or required fields differ | Follow the actual error or field correction; grant access only if authorized and required by that error |
| `INVALID` / `FAILED` | Spec or generation error | The builder fixes it automatically (up to 3 retries) |

Follow-up messages work in the same thread, for example *"change the threshold to 60 days"*, *"also publish to my
SharePoint site"* or *"explain the permissions"*. The builder regenerates and re-tests.
To resume in another thread, supply the spec file; a previous thread's files or ZIP are not automatically recovered.

---

## Deploy, run and schedule the generated use case

Two ways to create the generated use case in your agent: one command (IaC), or by hand in the portal with the four blocks.

### Deploy a generated use case with one command (IaC)

The builder also writes the use case as a case folder in the layout of this field guide, and hands it back as
`<name>-case.zip`:

| File | Purpose |
|---|---|
| `iac/case.json` | What to deploy, for the shared engine [`shared/iac`](../shared/iac/README.md): the tool, skill, subagent and scheduled task, the Azure roles by source type (`Reader`, `Log Analytics Reader`, `Cost Management Reader`), Microsoft Graph permissions and the extra outbound hosts |
| `iac/deploy.ps1` | The one command. It finds `shared/iac/SreAgentCase.psm1` in the clone (or `-EnginePath`) and runs it |
| `iac/grant-data-access.ps1` | Only when a source reads a Blob container, an ADX database or a SharePoint site: the access the engine cannot give at subscription scope |
| `run-<name>.py`, `skills/<name>/SKILL.md`, `subagent-instructions.txt` | The tool (the engine writes the identity's client ID into `IDENTITY_CLIENT_ID`), the skill and the subagent instructions |
| `README.md`, `<name>-SETUP.md`, `<name>-BUILDER-BLOCKS.md`, `<name>-spec.json` | The guides, the blocks to paste by hand and the spec to regenerate it |

This deploys the **generated case**, not the builder installed from `case_0_v3`. Start at the root of your existing clone (if needed, clone the repository first and enter it). Copy or upload the downloaded ZIP there; in Cloud Shell, the ZIP must be uploaded to that session, not left on your local computer. Extract it once:

```powershell
Expand-Archive ./orphaned-resources-case.zip -DestinationPath ./generated
Set-Location ./generated/orphaned-resources
./iac/deploy.ps1 -Location swedencentral -WhatIf                                  # the plan; changes nothing
```

Review the plan, the generated `orphaned-resources-SETUP.md`, exact permission grants and possible agent, model/runtime, monitoring and query costs. You need Owner on the target subscription for this new-agent deployment. After approval, **stay in the same folder and PowerShell session**; do not clone, extract or change directory again:

```powershell
./iac/deploy.ps1 -Location swedencentral
```

To add it to an existing agent instead, use `-ExistingAgentId '<agent resource ID>'` on **both** the preview and deployment commands.

Without `-ExistingAgentId` it creates a new agent (`sre-<name>` in `rg-sre-<name>`); with it, the use case joins the
agent you already have (`-IdentityClientId` picks the identity when the agent has several). The other parameters
(`-SubscriptionIds`, `-ManagementGroupId`, `-SkipGrant`, `-SkipScheduledTask`) are those of every case. The example in
[`examples/orphaned-resources/`](examples/orphaned-resources/) is such a folder, so it deploys straight from the
clone: `cd case_0_v3/examples/orphaned-resources` and the same commands.

`-WhatIf` on an existing lab agent (identifiers replaced):

```text
== Checking prerequisites
   OK  Subscription '<subscription>' (<subscription id>), tenant <tenant id>, user <user>
   OK  Existing agent <agent> in <resource group>
   OK  Case orphaned-resources: 1 tool(s) run-orphaned-resources [3 inputs]; skill(s) orphaned-resources; subagent(s) orphaned-resources
       Instructions of orphaned-resources: 1136 characters, starting 'You are the Orphaned Azure resources assistant. Find Azure resources t'
       Prompt of task 'orphaned-resources-weekly': 402 characters, starting 'Run `run-orphaned-resources` with mode=report and publish=no. Then wri'
   OK  Agent identity: client ID <client id>, object ID <object id>
   !!  Existing agent: nothing is deployed in Azure; the plan follows.

== Then, without -WhatIf
       Azure roles for the agent identity on the subscription '<subscription>': Reader
       Agent: tool(s) run-orphaned-resources; skill(s) orphaned-resources; subagent(s) orphaned-resources; task(s) 'orphaned-resources-weekly' (0 7 * * 1 UTC)
```

Values the builder could not discover (`<placeholders>`) must be filled in `CONFIG` of the tool file first; the script
stops and names them. `<subscription id>` is filled with the first subscription of `-SubscriptionIds`.

### Deploy by hand in the portal

The answer and the downloadable `<name>-SETUP.md` contain the exact steps. In short:

| Step | Where | What |
|---|---|---|
| 1 | Azure Cloud Shell | Run the `az role assignment create ...` commands from *Permissions* (skip those marked already granted) |
| 2 | **Build + configure > Agent Canvas > Create ▾ > Tool › Python tool** | Block 1: name, description, timeout and code (the parameters come from `main()`). Identity tab OFF |
| 3 | Test playground of that tool | Test in order: `mode=self_test` → `mode=discover` → `mode=report, publish=no` → `publish=yes` (only if publishing). Then **Create tool** |
| 4 | **Create ▾ > Skill** | Block 2, with the new tool selected |
| 5 | **Create ▾ > Custom agent** (or the **Create** button) | Block 3, with the new skill and tool selected |
| 6 | Chat: `/agent <name>` | Run the report |
| 7 | **Automation > Create ▾ > Scheduled task** | Block 4: task name, response subagent, prompt, frequency |

The generated `SETUP.md` and `BUILDER-BLOCKS.md` use these same paths, and send you to the Azure portal for the Client ID
(see [Prerequisites](#prerequisites)).

A complete example of every generated file, including the IaC case folder, is in [`examples/orphaned-resources/`](examples/orphaned-resources/).

**Run the generated subagent.** In a new chat, type `/agent`, pick the generated subagent (`orphaned-resources` in this example) and ask for the report.
The generated skill has the same name, so here too type `/agent` first: `/orphaned-resources` on its own offers the skill, not the specialist.
The two captures below come from an earlier generated case, `orphaned-managed-disks`; the steps are the same.

![Pick the generated subagent](docs/images/newui-chat-pick-orphaned-managed-disks.png)

**1** `/agent` + the subagent name · **2** pick `orphaned-managed-disks`.

![The generated subagent chip and the prompt](docs/images/newui-chat-ready-orphaned-managed-disks.png)

**1** the **Agent: orphaned-managed-disks** chip · **2** the prompt · **3** send.

It runs the tool and answers with the verdict, KPIs, top findings and what changed (answer of an earlier run; today's
portal labels may differ):

![Generated subagent: live report](docs/images/24-generated-agent-run.png)

The downloads are attached in the thread: HTML report, PDF, one CSV per table, findings CSV and full JSON
(this capture is from a kit 3.0 run, before the PDF was added):

![Downloads](docs/images/25-generated-agent-downloads.png)

The report itself is described in [Report design](#report-design-branded-html-and-pdf).

**Schedule it.** Go to **Automation > Create ▾ > Scheduled task**. Use the task name, **Response subagent** and prompt from block 4.
Set **Frequency** to **Custom cron** and paste the generated cron (`0 7 * * 1` = Mondays 07:00 UTC) in
**Cron expression (UTC)**, or pick the equivalent Weekly option. The Daily/Weekly/Monthly time list is in
**your local time zone**, so 08:00 CET is 07:00 UTC. For one thread per run, set **Message grouping for
updates** to **New chat thread for each run**.

![Scheduled task](docs/images/newui-task.png)

**1** *Task name* · **2** *Response subagent* · **3** *Task details* (the prompt of block 4) ·
**4** *Frequency* = *Custom cron* · **5** *Cron expression (UTC)* · **6** *Message grouping for updates* =
*New chat thread for each run* · **7** *Create task*.

When publishing is enabled (`publish=yes` in the prompt), each run stores a history snapshot. The next run compares
against it: new findings, resolved findings, and added, removed and changed rows, with KPI trend arrows.

---

## Report design: branded HTML and PDF

Field teams show these reports to customers, so they must look as good as a hand-made demo. That is why **the agent never
writes report code**. Every generated tool embeds the same tested design engine, so a scheduled run on a Monday morning
looks exactly like the demo did. The LLM only chooses *what* to show (charts, column titles, brand), in the spec.

**Default design** (no company named), on synthetic `self_test` data:
[open the HTML](https://marioaguileraaa.github.io/sre-agent-use-cases/case_0_v3/examples/orphaned-resources/selftest-report.html) · [open the PDF](examples/orphaned-resources/selftest-report.pdf)

![Generated HTML report, default design (self-test data)](docs/images/27-generated-report-selftest.png)

**Branded design**, the same use case for a fictional company, Contoso (logo, colours and font preset):
[open the HTML](https://marioaguileraaa.github.io/sre-agent-use-cases/case_0_v3/examples/orphaned-resources/selftest-report-branded.html) · [open the PDF](examples/orphaned-resources/selftest-report-branded.pdf)

![Generated HTML report with a customer brand](docs/images/28-generated-report-branded.png)

**Work from it**: every count filters the register, and each row opens a record with what to review, most urgent
first, the suggested check of each rule and the item's data. Here *Of types that cost money* (37) filters the register,
the *Costs money* chip is on, and the first item, an application gateway with no backend targets, is open:

![KPI filter and item record](docs/images/31-generated-report-inspector.png)

**Over time** (optional `series`), when the idea is about behaviour over time: lines with a dashed threshold and an
interval inspector, and heartbeat-style strips, worst first (another fictional use case, self-test data):

![Time charts with a threshold, the interval inspector and heartbeat strips](docs/images/32-generated-report-time.png)

**The PDF** is the same HTML, printed by headless Chromium inside the agent sandbox, so both always match. The print
layout drops the buttons, adds the logo on top, and opens *How it's calculated*:

![PDF pages of the same report](docs/images/29-generated-report-pdf.png)

<img src="docs/images/30-generated-report-mobile.png" alt="The same report on a phone" width="260" align="right">

**What every report contains**

| Part | Detail |
|---|---|
| Report index | A sidebar with the logo (or a wordmark), the sections with their counts, the dated snapshot and **Print / PDF**. On a phone it becomes a bar |
| Hero | Title, purpose, a summary line, chips for the dated snapshot, the window, live or simulated data and read-only; the verdict (*Urgent action*, *Needs attention* or *No relevant issues*) and a severity bar whose segments filter the register |
| KPI tiles | Each indicator with its change versus the previous run. Every count is a button: it filters the register to the items behind it, with a ✕ chip to clear the filter. A KPI of a failed source reads *unknown*, never 0 |
| Where to start | One row per rule that fired, most urgent first: count, priority, the rule's suggested check (`action`), three example items and **View N** |
| Distribution charts | Bar charts declared in the spec (count, sum, average, distinct, or buckets such as *days to expiry*); each bar filters the register |
| Register | One row per item (an item that breaks three rules appears once, with *3 checks*), most urgent first, 10–12 rows visible on a laptop. Search, priority filter, sort, **CSV of exactly the filtered rows**. A row opens the item's record: what to review with suggested checks, the portal link, its changes since the previous report and its data |
| Over time (optional `series`) | Line charts with a dashed threshold and an interval inspector, or heartbeat-style strips, worst first |
| Review | By owner when the data has an owner column, else by resource group (or `review_by`): items by most urgent check; every count filters the register |
| Changes since the previous report | An event log (new, resolved, added, removed, changed) with filters; items open their record |
| Coverage and sources | Every source with its status and rows, and receipts: the snapshot, how many items the register embeds and which CSV has them all, rules not evaluated, *unknown is not zero* |
| How it's calculated | Closed by default: the verdict, each rule's condition and suggested check, each KPI's calculation and how runs are compared |

The report is fully responsive (no table overflows at 1280 or 1920 pixels; on a phone the register becomes cards) and
is a single, self-contained file. It makes no external requests, has a strict Content-Security-Policy
(`default-src 'none'`), and embeds its fonts and logo, so it opens offline from a Teams chat, an email or SharePoint.
With large inputs the register embeds the most urgent items up to about 3 MB and says so in the receipts, and the CSV
files keep every row: 50,000 rows give a 3.1 MB HTML. The PDF is A4, switches to landscape when a table has more than
6 columns, and has page numbers. If Chromium is not available in a sandbox, the run still succeeds (`pdf: skipped`)
and the HTML **Print / PDF** button does the same.

**Spec fields that control the design** (all optional):

| Field | What it does |
|---|---|
| `brand` | `{name, website, logo_url, primary, accent, dark, font, hero, logo_on_dark}`. `font` is `plex` (default, technical), `nunito` (rounded) or `fira` (humanist). `hero` is `auto`, `brand`, `dark` or `light` |
| `charts` | `[{title, dataset, by, agg, field, where, buckets, limit}]`, for example `{"title": "Capacity by resource group", "dataset": "disks", "by": "resourceGroup", "agg": "sum", "field": "SizeGB"}` |
| `rules[].action` | The first check for the owner, one sentence. Shown in *Where to start* and in each item's record |
| `review_by` | The column of the review table, for example `"Owner"`. Default: an owner-like column filled in most rows, else the resource group |
| `series` | Optional time charts: `[{title, dataset, time, value, by, agg, bin_hours, threshold, threshold_label, unit, style}]`; `style: "strip"` draws heartbeat-style presence. The source returns one row per entity and time bin |
| `labels` | Column titles: `{"SizeGB": "Size (GB)", "displayName": "Application"}` |
| `pdf` | `auto` (default) or `off` |

**Brand from a website.** With `operation=brand` (the builder calls it when the idea names a company or a URL), the kit
reads the public home page and its stylesheets once. It keeps the official logo (SVG when available, otherwise PNG), the
colours of the logo and the site, and the closest font preset. Text on brand colours is kept at WCAG AA contrast (4.5:1),
darkening a colour when needed. SVG logos are sanitised (no scripts, event handlers or external references). Discovery
only calls public HTTPS addresses, with a timeout and a size limit. If a site cannot be read, the builder says so and uses
the default design; you can always give the colours or a `logo_url` yourself.

Fonts: three subsets of SIL Open Font License fonts are embedded: *Report Sans* (IBM Plex Sans, renamed because "Plex"
is a Reserved Font Name), Nunito Sans and Fira Sans. The license texts are in [`src/fonts-OFL.txt`](src/fonts-OFL.txt).

---

## Permissions for the generated use cases

The generated tool authenticates with the **agent managed identity** (`AZURE_CLIENT_ID` in the sandbox). It never uses user
credentials. The builder detects roles already granted and only lists the missing ones.

| Source type | Role or permission on the agent managed identity |
|---|---|
| `log_analytics` | **Log Analytics Reader** on the workspace |
| `resource_graph`, `arm` | **Reader** on the subscription or management group |
| `cost_management` | **Cost Management Reader** on the subscription |
| `graph` | Microsoft Graph **application** role for the path, for example `Application.Read.All`, `User.Read.All`, `AuditLog.Read.All` + `Directory.Read.All` |
| `adx` | **Viewer** on the ADX database |
| `sharepoint_file` | Graph `Sites.Selected` plus a **read** grant on that one site |
| `blob_file` | **Storage Blob Data Reader** on the storage account or container |
| Publish to SharePoint | `Sites.Selected` plus a **write** grant on that one site |
| Publish to Blob | **Storage Blob Data Contributor** on the container |

Azure role assignments take 5–10 minutes to apply. Microsoft Graph app roles can take up to 30 minutes.
Graph app roles need a tenant admin (Privileged Role Administrator or Global Administrator) to grant them once.
The generated SETUP.md contains the exact commands.

---

## What it can build

**Source types** (any number per use case, combined in one report):

| Type | Reads |
|---|---|
| `log_analytics` | Any KQL on a Log Analytics workspace (Heartbeat, Perf, AzureDiagnostics, custom tables...) |
| `resource_graph` | Any Azure Resource Graph query across subscriptions |
| `arm` | Any ARM REST `GET` (Advisor, Service Health, Backup, Defender...) |
| `cost_management` | Cost Management query API (cost by resource group, service, tag...) |
| `graph` | Microsoft Graph `GET` with paging (apps, users, sign-ins, sites...) |
| `adx` | Azure Data Explorer KQL |
| `sharepoint_file` | Latest Excel or CSV in a SharePoint folder, read in memory |
| `blob_file` | Latest Excel or CSV in a Blob container |

**Recipes** (starting templates, never limits):

| Recipe | Example idea |
|---|---|
| `vm-heartbeat-gaps` | "Which VMs or Arc servers stopped sending heartbeat this week?" |
| `entra-app-secrets-expiry` | "Warn me about app secrets and certificates that expire in the next 30 days" |
| `advisor-high-impact` | "Monthly list of high-impact Advisor recommendations by subscription" |
| `sharepoint-excel-register` | "Read our server register Excel in SharePoint and flag rows without owner or past end of support" |
| `cost-by-resource-group` | "Weekly cost by resource group with the biggest increases" |
| `activity-deletes` | "Who deleted resources in the last 7 days?" |
| `orphaned-resources` | "Weekly report of orphaned Azure resources so each team can clean up what it no longer uses" (16 types, used as is by reference) |

**Rules and KPIs** are declarative: `eq`, `ne`, `gt/gte/lt/lte`, `in/not_in`, `contains`, `empty/not_empty`,
`expired`, `expires_within_days`, `older_than_days`, `newer_than_days`, combined with `all`, `any` and `not`.
KPIs are `count`, `sum`, `avg`, `min`, `max` or `distinct`, with a `where` filter and `good: up|down` for trend colour.

**By design, generated tools are read-only.** They read data and publish their own report. The builder refuses to generate
tools that delete, restart, change configuration or grant permissions.

---

## Live evidence

Verified on a lab Azure SRE Agent (identifiers removed). Kit 3.2.1 (14 December 2026) was checked locally and against
the lab, read-only:

| Check, kit 3.2.1 | Result |
|---|---|
| `catalog` with the sentence *I need a weekly report of orphaned Azure resources, like unattached disks, unused public IPs and network cards, empty App Service plans and old snapshots, so each team can clean up what it no longer uses.* | `orphaned-resources` suggested first (8 matching words); also from a Spanish sentence |
| `scaffold` of `{"recipe": "orphaned-resources"}` | lint PASS, self-test **19/19 rules fired** on 59 synthetic resources of 16 types, 20 KPIs, HTML and PDF |
| Every Resource Graph query of the recipe, live on the lab subscription | Runs read-only in one scan; 34 orphaned resources of 7 types (11 disks, 8 network interfaces, 6 NSGs, 3 public IPs, 3 route tables, 2 virtual networks, 1 free App Service plan); AKS-managed resources excluded; the private DNS zones, private endpoints, NAT gateway, application gateway and load balancers in use were not flagged |
| The generated tool, `mode=report` on the lab, with the signed-in user instead of the agent identity | `OK`: 34 items, 4 medium and 30 low, 14 of types that cost money; 2,909 characters to the chat; no overflow at 1920 and 1280 pixels, usable at 390; no script errors and no network requests from the report |
| `./iac/deploy.ps1 -WhatIf` of the generated case on an existing lab agent | Plan OK through the unchanged `shared/iac` engine: Reader, tool, skill, subagent and weekly task |
| Kit test suites | `tests/test_kit.py` (with the recipe, the idea match, recipe references, the flag and the review fallback) and `tests/test_report_mocked.py`: **0 failures** |

Snapshots, SQL elastic pools, virtual network gateways and DDoS protection plans had no instance in the lab: their
queries run, and the self-test covers their rules.

Kit 3.2.0 (14 December 2026), checked locally and against the lab, read-only:

| Check, kit 3.2.0 | Result |
|---|---|
| The video's idea (resources missing the mandatory tags `owner` and `environment`), spec as the builder writes it | `scaffold`: lint PASS, self-test 3/3 rules fired, case ZIP written |
| The generated tool, `mode=report` on a lab subscription, read-only, with the signed-in user instead of the agent identity | `OK` in 17 s: 537 resources in 38 resource groups; HTML 0.95 MB with PDF; 2,455 characters to the chat; no overflow at 1280 or 1920 pixels |
| The same tool with 50,000 synthetic rows | HTML 3.1 MB, the receipts name the CSV with every row; 2,502 characters to the chat |
| `./iac/deploy.ps1 -WhatIf` of a generated case, on an existing lab agent and for a new agent | Plan OK through the unchanged `shared/iac` engine: Reader, tool, skill, subagent and weekly task; `az deployment sub what-if` lists the new agent's resources |
| Kit test suites | `tests/test_kit.py` (now also the report parts, IaC, time series, size and coverage) and `tests/test_report_mocked.py`: **0 failures** |

Earlier runs used kit 3.1.1; 3.1.2 (9 December 2026) only reworded the generated setup guides.

| Step | Result |
|---|---|
| Install with `deploy-to-sre-agent.py` | Tool, skill and subagent created (`202`); sandbox smoke test `OK`, kit 3.1.1 |
| Builder test, idea: orphaned managed disks | **0 questions**. `READY_LIVE_VERIFIED`: lint PASS · self_test SIMULATED OK, 4/4 rules fired · live_discover OK (4 rows, 14 columns) · field_check OK |
| 4 different ideas, in Spanish and English | All 4 Builder blocks delivered in every thread, **0 questions**: Entra app secrets expiry (`READY_LIVE_VERIFIED`) · orphaned disks (`READY_LIVE_VERIFIED`) · VMs stopped but not deallocated (`READY_LIVE_VERIFIED`) · certificate inventory Excel in SharePoint, site not given (`READY_WITH_INPUTS`, placeholders listed instead of questions) |
| Generated use case deployed | Tool, skill and subagent created from the generated blocks |
| Generated subagent run | **4 orphaned disks, 196 GB, 0 Premium, 4 unattached 30+ days**, with verdict, KPIs, top findings and 4 downloads |
| Scheduled task | Weekly, Monday, cron `0 7 * * 1` UTC |
| Report design (kit 3.1), idea naming a company and its website, in Spanish | `brand` found the official SVG logo and the primary and accent colours on the public site. Spec with the brand, 3 charts and Spanish column titles. `READY_LIVE_VERIFIED`; self-test HTML and PDF written in the agent sandbox |
| Report design, idea with no company (weekly Advisor review, in Spanish) | Default design, 3 charts. `READY_LIVE_VERIFIED`, 3/3 rules fired, HTML and PDF |
| Generated branded tool (235 KB with logo and fonts), `mode=report` on live data in the agent sandbox | `status: OK`, `pdf: OK`, 5 servers read, 1 second |
| `operation=brand` on two public company websites from the agent sandbox | Both `OK`: SVG logo on one, PNG on the other, primary and accent colours, redirects validated hop by hop |
| Kit test suites | `tests/test_kit.py` and `tests/test_report_mocked.py`: **0 failures** |

---

## Troubleshooting and Builder gotchas

| Symptom | Cause and fix |
|---|---|
| **Create tool** is greyed out | Builder requires a test first. Open **Test playground** and click **Test** (`operation=catalog` for the kit, `mode=self_test` for a generated tool) |
| The Test playground shows no parameters | `main()` must be near the top of the file. The kit and every generated tool already do this; do not move code above it |
| `401` / `403` / `FORBIDDEN` in `discover` | A missing role on the agent managed identity. Run the command from *Permissions*, wait 5–10 minutes (Graph: up to 30) |
| The builder answer looks short | The first answer is intentionally compact. Ask for the manual blocks or a specific detail; `get <name>/answer` and the other parts remain paged through `next` |
| Builder asks for things | Tell it *"use defaults and placeholders"*. By design it asks at most one message, and only about the data location |
| `READY` instead of `READY_LIVE_VERIFIED` | Live evidence is absent, empty or incomplete. Check the named source's scope/window and run `mode=discover` with representative data. A successful empty read is not a permission failure; zero findings on real rows is different |
| The time in the scheduled task is wrong | The Daily/Weekly time list uses your local time zone; the generated cron is UTC. Use **Custom cron** to be exact |
| Enable Azure Identity | Leave it **OFF** for the kit and generated tools. They use the sandbox agent identity |
| A generated subagent uses other tools | Selecting tools and skills on a custom agent overrides the global defaults; select only the generated ones |
| The report has no PDF (`pdf: skipped: ...`) | Headless Chromium was not available in that sandbox. The run still succeeds; open the HTML and use **Print / PDF** |
| Wrong logo or colours | Say it in the same thread: *"use primary #0E5A5A and accent #FF7A59"* or *"use the logo at https://.../logo.svg"*. The builder regenerates and re-tests |
| `brand: website not readable: HTTP 403` and the default design | The agent's outbound access is **Limited** and the website's host is not allowed (agents created by the [one-command deployment](#deploy-everything-with-one-command-iac) start that way). Add the host in **Settings** > **Workspace configuration** > **Networking** and ask again, or give the colours yourself |
| You want no brand | Say *"use the default design"* |
| `shared/iac/SreAgentCase.psm1 not found` from a generated `iac/deploy.ps1` | Unzip the case inside a clone of this repository (for example in `generated/`), or pass `-EnginePath <clone>/shared/iac/SreAgentCase.psm1` |
| `Fill these values in CONFIG ... first` from `iac/deploy.ps1` | The builder could not discover a value (a SharePoint site, a workspace): edit `CONFIG` in `run-<name>.py` and run the script again |
| The tool code is large (150–250 KB) | Normal: the fonts and the logo are embedded so the report works offline. Paste the whole file; do not remove the constants at the end |

---

## For maintainers: build and test the kit

The kit is a single file built from modules:

```powershell
python src/build_kit.py            # writes sre-usecase-builder-kit.py and prints size + sha256
python tests/test_kit.py           # catalog, spec validation, scaffold, lint, self_test, paging, budget, report design, IaC, series, size
python tests/test_builder_delivery.py # live evidence, empty/mixed sources, compact delivery, ZIP/preview and manual paging (offline)
pwsh -File tests\test_deploy_preview.ps1 # parse generated PowerShell; isolated existing-agent guard tests with a local stub, no Azure
python tests/test_report_mocked.py # every source type with mocked HTTP, report, PDF, publish, comparison
python src/make_example.py         # regenerates examples/orphaned-resources (default and Contoso designs, IaC case folder)
```

| Module | Content |
|---|---|
| `src/kit_1_catalog.py` | Source types, operators, Graph roles and recipes |
| `src/kit_2_build.py` | Spec validation with fix hints (including brand, charts, labels and pdf), and code generation |
| `src/kit_3_blocks.py` | The 4 Builder blocks and the permission plan by source type |
| `src/kit_4_ops.py` | Operations (catalog, environment, probe, scaffold, get, lint, brand), budget and paging, SETUP and BUILDER-BLOCKS templates, and the IaC case folder (`case.json`, `deploy.ps1`, grant script, ZIP) |
| `src/kit_5_brand.py` | Brand discovery from a public website: logo (SVG sanitiser, trimming, PNG fallback), palette, font preset, cache |
| `src/kit_6_assets.py` | Embedded font presets, generated by `src/make_assets.py` (license texts in `src/fonts-OFL.txt`) |
| `src/usecase_tool_template.py` | The engine every generated tool is built from: sources, rules, KPIs, comparison, the HTML design engine (register, record panel, review, time charts, receipts) and PDF, CSV and JSON, publishing, self-test data |
| `src/make_example.py` | Regenerates the example folder |

Rules for contributions: keep every kit result under 3,800 characters (use `get` paging) and every generated tool answer under about 3,000, keep `main()` at the top, keep generated tools read-only,
and change the report look only in `usecase_tool_template.py` (the agent must never write report code).

---

## Files in this folder

| Path | Purpose |
|---|---|
| [`sre-usecase-builder-kit.py`](sre-usecase-builder-kit.py) | **The Python tool** to paste in Builder (built artifact) |
| [`skills/sre-usecase-builder/SKILL.md`](skills/sre-usecase-builder/SKILL.md) | **The skill** |
| [`skills/subagent-instructions.md`](skills/subagent-instructions.md) | **The subagent instructions** |
| [`deploy-to-sre-agent.py`](deploy-to-sre-agent.py) | Installs the three objects with one command and smoke-tests them |
| [`iac/`](iac/) | One-command deployment of a new agent with the builder: [`deploy.ps1`](iac/deploy.ps1) and [`case.json`](iac/case.json), run by the shared engine in [`shared/iac`](../shared/iac/README.md) |
| [`prompts.md`](prompts.md) | Ready-to-use prompts in English and Spanish |
| [`examples/orphaned-resources/`](examples/orphaned-resources/) | Full output for one idea (the `orphaned-resources` recipe): spec, generated tool, Builder blocks, setup guide, the IaC case folder (`iac/`, `skills/`, instructions, README) and the self-test report in HTML and PDF (default and branded design) |
| [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md) | License of the adapted orphaned-resources detection logic (MIT) |
| `src/`, `tests/` | Kit source and tests |
| `docs/images/` | Screenshots used in this guide |

---

## Credits

The detection logic of the `orphaned-resources` recipe is adapted from
[dolevshor/azure-orphan-resources](https://github.com/dolevshor/azure-orphan-resources) (Azure Orphaned Resources
Workbook, Copyright (c) 2023 Dolev Shor, MIT License; the license text is in [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md)).
Every adapted query was checked live, read-only, before it was kept. The workbook offers a delete action; this recipe
stays read-only and only suggests a check.
