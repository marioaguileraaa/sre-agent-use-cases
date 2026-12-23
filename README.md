# Azure SRE Agent – Use cases

English, **step-by-step implementation guides for [Azure SRE Agent](https://learn.microsoft.com/azure/sre-agent/overview)**, with source code, restricted runtime instructions and dated evidence. Cases **01–03** include field-tested reference workflows; **04** retains explicit partial-live Kubernetes coverage. Read each guide's prerequisites and evidence limits before reproducing it in your own or a customer's environment. A published guide is not proof that the customer's sources or permissions are ready.

**Case 00** is the **SRE use-case builder**: describe a new operations idea in one sentence and the SRE Agent itself returns a tested use case (Python tool, skill, subagent and scheduled task) plus the exact permissions it needs. Start there to build scenarios beyond the cases listed below. Watch the [2-minute video tutorial](case_0_v3/README.md#watch-it-from-one-sentence-to-a-scheduled-use-case): from one sentence to a scheduled use case, in a real run.

The workload guides preserve **real annotated screenshots** where collected: red boxes and numbers identify the controls, and captions distinguish dated live evidence, historical replay and synthetic samples. Use the linked code, schemas, skills and prompts, not code transcribed from an image.

**Browse the use cases visually:** [A field guide to Azure SRE Agent use cases](https://marioaguileraaa.github.io/sre-agent-use-cases/), a plain-language page for less technical readers that links to every guide below and updates itself when a new case is added to this table.

**Quick navigation:** [Use cases](#use-cases) · [Install](#install-the-use-cases) · [Platform note](#platform-note-november-2026-update-tools-deployed-before-this-date) · [Before the workshop](#before-the-workshop) · [Inputs and outputs](#inputs-and-outputs-at-a-glance) · [Permissions](#common-prerequisites) · [Acceptance](#implementation-and-acceptance-checkpoints).

## Use cases

| # | Use case | What it does | Building blocks |
|:---:|---|---|---|
| 00 | [**SRE use-case builder** (start here to build new use cases)](case_0_v3/) | Describe an operations idea in one sentence and get a working use case: the subagent writes a JSON spec, and a tested engine generates the Python tool, lints it, self-tests it with the network blocked and live-checks it with the agent identity. Then it returns the 4 Builder blocks (tool, skill, subagent, scheduled task), exact permission commands and a setup guide, with no questions unless the data location is unknown. Every generated report has a polished, interactive HTML design and a PDF of the same design, optionally branded with a customer's logo, colours and font read from its website. Read-only by design. [Business value](case_0_v3/README.md#business-value) | Builder kit Python tool · Skill · Subagent · One-command deploy script · 8 source types · 6 recipes · Branded HTML + PDF report design · 28 step-by-step captures · Worked example |
| 01 | [**Microsoft Entra credential expiration audit**](01-entra-credential-expiration-audit/) | Helps reduce expiration-related disruption by identifying expired/expiring app secrets and certificates for owner review. Monthly, read-only audit of App Registrations and Service Principals that delivers an interactive HTML report with risk status, filters, CSV export and links to Microsoft Entra. [Business value](01-entra-credential-expiration-audit/README.md#business-value) | Python tool · Skill · Subagent · Scheduled task · Microsoft Graph |
| 02 | [**Defender for Cloud with SRE Agent**](02-arc-defender-posture-audit/) | Customer-neutral LIVE evidence across Azure services: native risks, recommendations, attack paths, resource details, posture controls and source CVEs. Separate branded offline Arc simulation, CSV/JSON exports and grounded questions. [Business value](02-arc-defender-posture-audit/README.md#business-value) | Two Python tools · Two skills · Restricted subagents · Monthly task · ARM / Resource Graph |
| 03 | [**Infrastructure operations with SRE Agent**](03-infrastructure-operations-health/) | Real Arc guest and Azure-native CPU, memory, utilization, capacity, platform-health and anomaly evidence. Interactive offline operations ledger, grounded questions, owner reviews and a separately approved real load → alert → restricted-subagent demonstration. [Business value](03-infrastructure-operations-health/README.md#business-value) | Read-only Python tool · Skill · Restricted subagent · Monthly task · Azure Monitor / Log Analytics |
| 04 | [**AKS Well-Architected configuration review**](04-aks-well-architected-review/) | Reviews every AKS cluster the agent can read, in any subscription, or one subscription or named clusters (auto-discovered, no list to maintain), across cluster, workload and associated-resource configuration for best practices, security, FinOps and optimization, in one report with subscription and cluster filters. A script grants read access once at the management group. **PARTIAL_LIVE**: deployed read-only specialist with automatic four-file delivery; unavailable current Kubernetes sources remain Not evaluated, separate from dated historical replay. | Standalone Python tool · Pinned rule catalog · Typed queries · Restricted skill/subagent · Permission script · ARM / Resource Graph / Kubernetes / ActualCost |
| 05 | [**Azure Service Health events review**](05-service-health-events-review/) | Gives operators one source-qualified workpaper for Microsoft-published service incidents and planned maintenance instead of repeated portal inspection. Keeps requested UTC updates, currently observed Active events, future maintenance and published potential resource associations separate; no measured workload-outage, announcement-newness or support-case claim. [Source and business limits](05-service-health-events-review/README.md#source-and-evidence-contract) | Read-only Python tool · Skill · Restricted subagent · Monthly task · Resource Health events / impacted resources · Offline HTML / JSON / CSV |
| 06 | [**Azure Backup operations review**](06-azure-backup-operations-review/) | Consolidates existing Backup jobs, native errors/warnings, job details and observed protected items into evidence for a human IT Operations incident decision. Distinguishes actual states and other operations, unknown expected protection and unverified history; monthly is cadence, not complete-month coverage or recovery proof. [Business value and limits](06-azure-backup-operations-review/README.md#problem-value-and-boundaries) | Read-only Python tool · Skill · Restricted subagent · Monthly task · Recovery Services jobs / protected items · Offline HTML / JSON / CSV |
| 08 | [**Azure Databricks dependency & configuration review**](08-databricks-dependency-configuration-review/) | Reviews every Azure Databricks workspace the agent can read, in any subscription, or one subscription or named workspaces (auto-discovered, no list to maintain), in one report with subscription and workspace filters. Maps **OBSERVED** native dependencies, explicit **INFERRED** URI references and **UNKNOWN** runtime-lineage blind spots across ARM workspaces, VNet/NSG/UDR/Private Link, Access Connector, clusters, jobs/tasks, Lakeflow pipelines, SQL warehouses, Unity Catalog and associated Storage/Key Vault resources, with 36 best-practice, security, FinOps and optimization checks and documented cross-tenant setup. Shows **where the Databricks cost comes from** (DBUs vs infrastructure; per cluster, job, SQL warehouse, pool, creator and tag; the share no tag explains) with savings signals estimated per object. A script grants read access once at the management group and inside each workspace. **Code `OFFLINE_VALIDATED` · Live runs: cross-tenant (2026-10-19) and same-tenant lab (2026-11-17)**. [Cross-tenant guide](08-databricks-dependency-configuration-review/README.md#cross-tenant-feasibility-tenant-a-sre-agent-to-tenant-b-azure-databricks) | Standalone Python tool · Pinned 36-rule catalog · Typed queries · Restricted skill/subagent · Permission script · ARM / Resource Graph / Databricks REST / Unity Catalog |
| 09 | [**Azure Update Manager post-patching & failure investigation**](09-update-manager-patching-failure-investigation/) | Automates post-patching cycle reporting and per-machine failure root-cause investigation across Azure VMs and Azure Arc servers (`patchassessmentresources`, `patchinstallationresources`, `maintenanceresources` and guest extensions) so operators never have to inspect failed hosts machine by machine. | Read-only Python tool · Skill · Restricted subagent · Monthly task (`0 8 1 * *`) · Update Manager / Resource Graph · Offline HTML / JSON / 2 CSVs |
| 10 | [**Periodic operations incidents, anomalies & actions digest**](10-operations-incidents-anomalies-digest/) | Consolidates native Azure Monitor alerts, Service Health communications, control-plane & guest extension failures, Log Analytics telemetry anomalies and Azure Advisor into one executive operations workpaper and prioritized action matrix (`previous_month`, `last_30d`, `last_7d`, `last_24h`). | Read-only Python tool · Skill · Restricted subagent · Monthly task (`30 8 1 * *`) · Alerts / Service Health / ARG / Log Analytics / Advisor · Offline HTML / JSON / 2 CSVs |
| 11 | [**Microsoft Fabric FinOps & chargeback**](11-fabric-finops-chargeback/) | Explains what Microsoft Fabric really costs and why: billed cost per meter, **why the cost changed** and who started, paused or resized the capacity, hours on without work, who uses what, per-workspace chargeback, use by user group and by person, and quantified savings (pause schedule, right-size, reservation break-even) with the **owner of each action**, all from live tenant data, in an English report. A [demo with simulated data](11-fabric-finops-chargeback/README.md#see-it-first-a-demo-with-simulated-data) needs no Fabric. Works **same-tenant** (customers) or **cross-tenant** (app certificate in Key Vault, no secrets in code). [Business value](11-fabric-finops-chargeback/README.md#business-value) | Read-only Python tool · Skill · Restricted subagent · Monthly task (`0 7 2 * *`) · Fabric / Power BI admin APIs / Cost Management / Activity Log / Microsoft Graph (optional) · Offline HTML / JSON / 2 CSVs, and the report in the portal |
| 12 | [**Azure SQL Managed Instance maintenance resilience**](12-sqlmi-maintenance-resilience/) | Answers "why do users see errors when Azure patches our SQL Managed Instances?" with data: maintenance window per instance, real reconfigurations (planned and unplanned) and their duration, upcoming maintenance with the applications at risk, per-application user errors from Application Insights (no retries vs resilient), the recommended window from real load and the exact commands. Includes retry samples (.NET, EF Core, Java, Python), a Service Health alert script and a failover drill. Demo mode needs no configuration. [Business value](12-sqlmi-maintenance-resilience/README.md#2-what-it-solves-and-business-value) | Read-only Python tool · Skill · Restricted subagent · Weekly task (`0 7 * * 1`) · Resource Graph / Resource Health / Activity Log / Service Health / Azure Monitor / Log Analytics · Offline HTML / JSON / 2 CSVs |
| 13 | [**Azure RBAC privileged access review**](13-rbac-privileged-access-review/) | Monthly, read-only review of privileged Azure role assignments (Owner, User Access Administrator, Contributor and administrative roles, including Management Group inheritance and PIM eligibilities). Resolves every identity in Microsoft Entra ID and classifies each assignment as **Remove · orphaned**, **Remove · redundant**, **Individual review** or **Compliant** with reasons and risk signals (non-human identities that can grant access, no sign-in > 90 days, other-tenant apps, standing tier 0 access). Delivers the safe cleanup list and a PIM roadmap; never changes anything. [Business value](13-rbac-privileged-access-review/README.md#2-what-it-solves-and-business-value) | Read-only Python tool · Skill · Restricted subagent · Monthly task (`0 8 1 * *`) · ARM / Microsoft Graph · One-command deploy script · Offline HTML / CSV / JSON |
| 14 | [**Daily relevant Azure changes digest**](14-azure-relevant-changes-digest/) | Every evening, turns Change Analysis in Azure Resource Graph (`resourcechanges`, `resourcecontainerchanges`) into a short, ranked list of the changes that matter: filters platform noise with explainable rules (57-69 % of the rows in the lab), scores deletes, Internet exposure and security settings, SKU changes and new role assignments as **high / medium / low**, adds what Change Analysis cannot see (locks, diagnostic settings, policy, role assignment deletes, the real caller of deletes) from the Activity Log, and shows who, when, how (portal, CLI, IaC, SDK, Azure service) and the old → new value of every property, with after-hours, first-time-actor and burst flags. On-demand `last_24h` / `last_7d` / `last_14d` and chat drill-downs; never changes anything. [Business value](14-azure-relevant-changes-digest/README.md#2-what-it-solves-and-business-value) | Read-only Python tool · Skill · Restricted subagent · Daily task (`0 18 * * *`) · Azure Resource Graph / Activity Log (Reader only) · One-command deploy script · Offline HTML / JSON / 2 CSVs |
| 15 | [**Monthly Azure FinOps review**](15-azure-finops-monthly-review/) | Azure cost control and the classic monthly FinOps review of the whole environment, built on the 3rd of every month. For every budget: the threshold it crossed, who should act, what is expected, what drives the cost and which alerts are missing. Cost guardrails: which Azure Policy controls prevent new cost, what does not comply and the next step. Then last month's cost and its change, month to date and forecast, where the money goes (subscription, resource group, service, region, top resources), unusual days and month-over-month jumps with their drivers (simple, explainable statistics), savings without double counting (Azure Advisor, idle and orphaned resources, commitment coverage), allocation readiness (share of the cost without the chargeback tags), the cost of every project (from the project tag it detects or that you set, with a project filter in the report) and up to eight prioritised actions with their estimated monthly saving. Between reviews, ask in chat which budgets need action today. Reader only and no added Azure cost; never changes anything. [Business value](15-azure-finops-monthly-review/README.md#2-what-it-solves-and-business-value) · [Open the sample report](https://marioaguileraaa.github.io/sre-agent-use-cases/15-azure-finops-monthly-review/sample-report/finops-review-simulated.html) (simulated data) | Read-only Python tool · Skill · Restricted subagent · Monthly task (`0 7 3 * *`) · Cost Management Query API / budgets and cost alerts / Azure Policy / Azure Advisor / Azure Resource Graph (Reader only) · One-command deploy script · Offline HTML with a project filter / JSON / 3 CSVs |
| 16 | [**Weekly Azure Functions and Web App reliability review**](16-functions-webapp-weekly-reliability/) | Uses Application Insights requests, dependencies and exceptions to distinguish a failed Function from a recovered dependency error. Reviews the Web App separately and cites the call and its handling in a read-only GitHub checkout. The report shows observed impact, unconfirmed hypotheses, next checks and coverage. [Open the synthetic weekly report](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/weekly-review.html) | Read-only Python tool · Skill · Restricted subagent · Weekly task · Application Insights / Azure Monitor / GitHub Code access · Offline HTML / JSON |
| 17 | [**Enterprise operations scenario briefs**](17-enterprise-operations-briefs/) | Contributed by David Wahby. Five starting points for incident RCA, Service Health triage, proactive VM health, FinOps and workload resilience. Choose a brief and adapt it to your approved environment with the [SRE use-case builder](case_0_v3/README.md). | Five scenario briefs and builder prompts · Read-only starting point · No prebuilt tools, reports or run evidence |

*More use cases coming soon.*

### Ready-to-deploy kit (Spanish)

[**`kit-aks-databricks-es/`**](kit-aks-databricks-es/) bundles cases 04 (AKS) and 08 (Databricks, single tenant) with the builder in one folder, using the same tools as those cases. It includes a Spanish step-by-step guide, Spanish chat prompts and one-command permission scripts (`grant-aks-permissions.ps1`, `grant-databricks-permissions.ps1`) that grant read access once at the management group; the tools then review every cluster and workspace the agent can read. Download it as a ZIP from the [Releases](https://github.com/marioaguileraaa/sre-agent-use-cases/releases/tag/kit-aks-databricks-es) page.

## Install the use cases

One script asks a few questions and installs one or several cases in the same Azure SRE Agent. Run it in Azure Cloud
Shell (PowerShell), or in PowerShell 7 with Azure CLI:

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases
./Install.ps1
```

1. **It asks** which cases you want, whether you already have an Azure SRE Agent and which subscriptions it should read.
2. **It shows a form that is already filled in**: region, resource group, names, tags and scheduled tasks. Press Enter
   to accept it, or a number to change that line.
3. **It checks everything with Azure and shows the plan.** Nothing is created until you type `YES`.

`./Install.ps1 -WhatIf` only checks. It ends in **READY**, with one line that repeats your answers, or in **NOT READY
YET**, with what is missing and who can solve it. Run the script again to add cases to the same agent. The
[installer guide](shared/iac/README.md) has the parameters, the option in Spanish, and a file with the names, the
region and the tags of your organization.

In Cloud Shell, the script asks you to sign in once more with a code, which some organizations block
([details](shared/iac/README.md#azure-cloud-shell)).

Cases 08 and 11 have their own installer, in the guides of
[Databricks](08-databricks-dependency-configuration-review/README.md#deploy-everything-with-one-command-iac) and
[Fabric](11-fabric-finops-chargeback/README.md#deploy-everything-with-one-command-iac). The case 17 briefs are prompts
for the builder: install case 00, then follow a brief.

### Deploy a case with one command

To automate the installation, every implementation guide (cases 00 to 16) also has a script that asks no questions. It
creates the Azure SRE Agent with its managed identity, grants the case's read-only access and uploads its Python tool,
skill, subagent and scheduled task; it takes about 5 minutes. Each guide's section **Deploy everything with one command
(IaC)** lists what the case needs.

```powershell
cd sre-agent-use-cases/<case folder>
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral
```

`-ExistingAgentId` adds a case to an agent you already have. The shared engine, its parameters and the `iac/case.json`
format are described in [shared/iac](shared/iac/README.md#deploy-a-case-with-one-command).

## Before the workshop

1. Choose the customer's pain point and open its **complete case guide** above. Agree the monitored scope, evidence window, output audience and whether this is a read-only implementation or a separately approved operator demonstration. Do not deploy every case merely because it is in the catalog.
2. Make sure every implementer can download the case files before the meeting: open each required file and select **Raw / Download raw file** in GitHub, or download the repository as a ZIP. An HTML page saved as `.py` is not the tool. If the customer network blocks GitHub, bring an **approved offline copy** of the complete case and its referenced assets, keeping file names and relative folders. Keep configured copies (with customer IDs) private; never push them to a public repository.
3. Have an **existing SRE Agent**, the correct human roles, its reporting UAMI, and an authorized source/access administrator available. The SRE-hosting subscription can differ from the monitored subscription: record both, the compatible tenant, source scopes and principals privately.
4. Prepare only the configuration the selected case supports. Obtain optional customer-logo approval before embedding a raster in a private deployment copy; a logo is not a runtime chat input. Never commit customer IDs, tokens, logos or raw reports.
5. Agree costs, activation date and cadence with the customer. Read-only collection can consume model/runtime and query usage. Source enablement, paid plans, IAM changes, resource starts and remediation are **separate approvals**, not prerequisites to conceal a failed read.

## Inputs and outputs at a glance

This routes to the contracts; it does not replace their exact parameters, role scopes or file-delivery checks.

| Guide | Prepare privately | Source-rights boundary | Output / important limit |
|---|---|---|---|
| [00 builder](case_0_v3/README.md) | A one-sentence operations idea; the agent endpoint for the deploy script | No rights of its own: it live-checks with what the agent managed identity can already read | Tested Python tool with a branded HTML + PDF report, 4 Builder blocks, exact `az` permission commands and `SETUP.md`; generated use cases are read-only |
| [01 credentials](01-entra-credential-expiration-audit/README.md) | Reporting UAMI **Client ID**; approved Entra tenant | Graph **application** `Application.Read.All`; separate authorized operator consent | **One HTML**, with CSV exported inside it; current credential snapshot, not month-long history or owner discovery |
| [02 Defender](02-arc-defender-posture-audit/README.md) | Approved live scope/identity; keep offline simulation separate | Source-specific ARM / Resource Graph reads in its guide | Native Defender evidence and the guide's HTML/CSV/JSON contract; plan/inventory presence is not sensor coverage |
| [03 infrastructure](03-infrastructure-operations-health/README.md) | Fixed tenant/subscription/UAMI; zero to five approved workspace GUIDs | ARM / ARG / metrics / health / alerts plus actual workspace-table reads | HTML, resource CSV, signal CSV, complete JSON; read UTC window, units and missing history before counts |
| [04 AKS](04-aks-well-architected-review/README.md) | Tenant and identity client ID; read access granted once at the management group (no cluster list; optional per-cluster overrides) | ARM / Resource Graph, clusterUser, Kubernetes data reads and billing are separate | One report for up to 100 clusters with subscription and cluster filters: HTML, full JSON, failed-findings CSV, inventory CSV; **PARTIAL_LIVE**, not complete Kubernetes health |
| [05 Service Health](05-service-health-events-review/README.md) | Approved subscription/identity and requested UTC review window | Resource Health event / published association reads in its guide | HTML / JSON / CSV; published potential impact is not measured workload downtime |
| [06 Backup](06-azure-backup-operations-review/README.md) | Approved vault/job/protection scope and review period | Existing Backup job / protected-item reads in its guide | HTML / JSON / CSV; cadence is not complete-month history, expected protection or restore proof |
| [08 Databricks](08-databricks-dependency-configuration-review/README.md) | `SRE_TENANT_ID`, `TARGET_TENANT_ID` and UAMI client ID; same tenant: no workspace list (optional per-workspace overrides); cross-tenant: the workspace list and auth mode | Separate ARM control-plane vs Databricks Workspace/Unity Catalog REST rights (the script grants both); no SQL Warehouse start | One report for up to 50 workspaces with subscription and workspace filters: HTML, full JSON, findings CSV, dependencies CSV; a workspace without in-workspace access keeps its Azure-side review; runtime table lineage (`system.access.table_lineage`) remains `UNKNOWN` without compute execution |
| [09 Patching & failure investigation](09-update-manager-patching-failure-investigation/README.md) | Fixed subscription ID and reporting UAMI Client ID | Azure RBAC `Reader` over target subscription (`resources`, `patchassessmentresources`, `patchinstallationresources`, `maintenanceresources`) | HTML, full JSON, per-machine root-cause CSV, cycles/patches CSV; read-only control-plane correlation without `runCommand` or `installPatches` |
| [10 Operations digest](10-operations-incidents-anomalies-digest/README.md) | Fixed subscription ID, UAMI Client ID and approved Log Analytics workspace GUIDs | Azure RBAC `Reader` + `Log Analytics Reader` on approved workspaces | HTML, full JSON, incidents/anomalies CSV, recommended actions CSV; monthly scheduled (`30 8 1 * *`) plus on-demand `last_7d`/`last_30d`/`last_24h` |
| [11 Fabric FinOps](11-fabric-finops-chargeback/README.md) | UAMI Client ID; cross-tenant only: multi-tenant app client ID and Fabric tenant ID | Fabric admin API + workspace **Viewer** via group-scoped tenant settings; `Reader` + `Cost Management Reader` on every subscription with a capacity | HTML, full JSON, chargeback CSV, daily meters CSV; Capacity Metrics app not queryable by a service principal; cost settles in 24–48 h, so the conclusions leave out the last two days |
| [12 SQL MI maintenance](12-sqlmi-maintenance-resilience/README.md) | UAMI Client ID; subscription IDs with SQL MI; Log Analytics Workspace IDs of the apps' Application Insights (all optional in demo mode) | `Reader` + `Monitoring Reader` per subscription; `Log Analytics Reader` per workspace | HTML, full JSON, instances CSV, impact CSV; per-app impact needs workspace-based Application Insights with SQL dependency tracking; up to 30 days of history |
| [13 RBAC access review](13-rbac-privileged-access-review/README.md) | UAMI Client ID; subscription IDs to review | `Reader` per subscription (or Management Group); Graph **application** `User.Read.All`, `Application.Read.All`, `GroupMember.Read.All`, `AuditLog.Read.All` | HTML, CSV, full JSON; point-in-time snapshot of Azure RBAC only (no Entra directory roles or data-plane permissions); partial coverage is declared when a Graph read fails |
| [14 Change digest](14-azure-relevant-changes-digest/README.md) | UAMI Client ID; subscription IDs (or a Management Group ID) to watch; optional business hours, time zone and production tags | `Reader` per subscription (or Management Group); optional Graph **application** `Application.Read.All` for app names | HTML, full JSON, changes CSV, property diffs CSV; 14-day Change Analysis retention; control-plane only (no data-plane or policy-blocked changes); partial coverage is declared when a source is skipped |
| [15 FinOps review](15-azure-finops-monthly-review/README.md) | UAMI Client ID; subscription IDs (or a Management Group ID) to review; optional allocation tags, project tag and thresholds | `Reader` per subscription (or Management Group), which includes the cost, budget, cost alert and policy reads; optional `Cost Management Reader`; Enterprise Agreement needs *AO view charges* | HTML with a project filter, full JSON, findings CSV, cost-by-resource CSV, cost-by-project CSV; costs settle in 1-3 days, so the forecast and unusual days use settled days only; custom copies of the built-in policies are not recognised; reservation and savings plan utilization is not evaluated; partial coverage is declared when Cost Management throttles or a subscription is denied |
| [16 Functions and Web App reliability](16-functions-webapp-weekly-reliability/README.md) | Reporting UAMI, approved sites and Application Insights component/operation bindings; optional read-only GitHub repository and source roots | Monitoring Reader at approved sites and component; Contents read-only for Code access. Optional durable route requires separately scoped Storage data-reader roles | Weekly HTML and JSON; a second pass adds pinned source citations without rereading Azure. A preview or Git commit is not proof of a closed week or a deployed revision. |
| [17 Enterprise operations briefs](17-enterprise-operations-briefs/README.md) | One brief, approved scope, sources, decision owner and cadence | Agree read access per source before generating the workflow; external integrations and tracking need separate approval | Design inputs for case 0 v3, not deployable artifacts or completed runs |

## How each use case is organized

```
NN-use-case-name/
├── README.md        # Step-by-step guide with annotated screenshots
├── images/          # Screenshots used by the guide
├── *.py / *.ps1     # Tools and scripts to copy into the agent or run once
├── SKILL.md         # Skill content (when the use case uses a skill)
└── *.md             # Subagent instructions and prompts
```

The workload guides follow the same pattern: **permissions → tool → skill → subagent → test in chat → automate**. You validate every step before you move to the next one. The [Case 00 builder](case_0_v3/) generates exactly this set for any new idea.

## Platform note (November 2026): update tools deployed before this date

Python tools in the Azure SRE Agent sandbox now receive **placeholder managed identity tokens** issued by the platform identity sidecar (`iss` = `adc-msi-sidecar`, with `tid`, `clientId` and `scp` instead of `aud` and `appid`). The platform proxy swaps them for the real token when they leave in an `Authorization` header. Two consequences:

- **Cases 04, 05, 06, 08, 09 and 10** verify token claims before reading. Copies deployed before this change return `identity_mismatch` on every source, with no HTTP status, or a `partial` report with zero records that looks clean. **Re-paste the current tool file** from the case folder: `normalize_sidecar_claims` maps the sandbox token onto the same tenant, client and audience checks.
- **Case 00 builder:** the token no longer carries the identity's object ID (`oid`), so the `environment` check couldn't list the agent's Azure roles (HTTP 400). The version of 16 November 2026 finds the object ID through Resource Graph (or the agent resource or Microsoft Graph): re-paste `sre-usecase-builder-kit.py`. Microsoft Graph app roles still appear as pending because the token no longer includes `roles`; check them in Microsoft Entra.
- **Cross-tenant access with a federated credential (cases 08 and 11)** stopped working from a Python tool: Entra rejected the placeholder token as a client assertion with `AADSTS5002723`. On 23 December 2026 it worked again with case 11; case 08 has not been checked again. If your agent shows that code, give the multi-tenant app a **certificate in a Key Vault** that only the agent identity can read; [`11-fabric-finops-chargeback/setup-cross-tenant-app.ps1`](11-fabric-finops-chargeback/setup-cross-tenant-app.ps1) `-KeyVaultName` does it in one run. Same-tenant deployments are not affected by this second point.

The portal also limits **Tool Name** to **36 characters** (checked on 16 November 2026): a longer name is cut as you type, and the skill and subagent then point to a tool that doesn't exist. Cases 03, 08 and 09 now name their tools `infrastructure-operations-report`, `databricks-dependency-report` and `patching-investigation-report` (the `generate-` prefix was dropped; the `.py` files keep their names). If you already created one with a cut name, use exactly the saved name in the skill, the subagent instructions and **Choose tools**.

## Common prerequisites

These prerequisites apply to every case, including the Case 00 builder.

- An Azure SRE Agent deployed in your subscription. See [Create an agent](https://learn.microsoft.com/azure/sre-agent/create-agent).
- Your **user account** needs **SRE Agent Author + SRE Agent Standard User** on the **SRE Agent resource**, configured through **Access control (IAM)**, for the full setup/chat/scheduling workflow. **SRE Agent Administrator** is the full-management alternative. See [User roles and permissions](https://learn.microsoft.com/azure/sre-agent/user-roles).
- The separate **agent managed-identity read permissions** listed in each use case: Microsoft Graph for case 01; the exact approved ARM, workspace, Kubernetes, billing or service reads for the other cases. Inventory visibility alone does not prove telemetry, data-plane access, network reachability or historical retention.
- An **authorized customer access administrator** for any missing assignments. Assignment authority is not a role the reporting UAMI needs. Reuse sufficient existing/inherited access before requesting a change.

**Builder** is a portal navigation label, not an Azure RBAC role. Author covers custom agents and response plans; Standard User covers chat, knowledge uploads and scheduled tasks. **SRE Agent Reader** is view-only. Azure Owner/Contributor do not replace the SRE Agent data-action roles: a visible portal button can still return 403.

Resource Graph and Log Analytics queries can use **HTTP POST for read-only
queries**; do not copy another case's GET-only contract globally. ARG results
are permission-filtered and eventually consistent. Completed paging/HTTP 200
does not prove all approved resources were visible, and an empty log query is
not access/sensor/history proof. Use the selected guide's actual source ledger
and independent approved scope/table/workspace checks.

For the customer question "How many Arc VMs per report?", see Case03's
[scale limits and supported Plan B](03-infrastructure-operations-health/README.md#scale-hard-limits-and-plan-b):
its **500 relevant inventory-resource** guard applies **before local filters**,
not just to Arc VMs. A larger same-subscription estate has no parameter-only
workaround in that package; this is not an Arc licensing maximum.

For the common human-role setup, an approved administrator opens the **actual SRE Agent Azure resource > Access control (IAM) > Check access / Role assignments**, checks existing direct/inherited assignments, then uses **Add > Add role assignment** only if needed. Select the approved role, **Members > User, group, or service principal > Select members**, and select the implementer or approved group. Check tenant, principal and resource scope before **Review + assign**; repeat for the second role if required. Do not select a managed identity for a human's Author/Standard User access or auto-assign Administrator from a portal warning.

For a source read assignment, use the **approved source scope**, select **Managed identity > User-assigned managed identity**, find the SRE identity in its **hosting subscription**, and verify its **Object (principal) ID**. Code uses its **Client ID**; RBAC targets its principal. These are not interchangeable. Managed identities cannot activate an eligible PIM assignment; the administrator must approve the appropriate active access and duration. The case guides describe their additional boundaries; **Graph app-role consent is not an Azure IAM assignment**.

Only an approved administrator with applicable `Microsoft.Authorization/roleAssignments/write` authority, such as **Role Based Access Control Administrator** or **User Access Administrator** at that scope, performs an assignment. This guide does not authorize any grant. See [Azure portal role-assignment steps](https://learn.microsoft.com/azure/role-based-access-control/role-assignments-portal) and [SRE identity discovery](https://learn.microsoft.com/azure/sre-agent/agent-identity).

## Implementation and acceptance checkpoints

```mermaid
flowchart LR
    P["0<br/>Scope, private files and access"] --> T["1<br/>Complete code + exact inputs"]
    T --> S["2<br/>Runtime skill"]
    S --> A["3<br/>Explicit tool/skill allowlist"]
    A --> C["4<br/>Selected-agent chat + actual files"]
    C --> M["5<br/>Optional approved cadence"]
```

Use each case's own numbered steps, not this overview's numbers, for the implementation. Paste complete reviewed code rather than **Generate / Refine**, and read back saved inputs, content and allowlists. In normal chat explicitly select the case specialist before using its copy-ready prompt. Read the run's UTC reference, source coverage/errors and complete/partial/empty meaning before interpreting totals; verify every **actual returned file**, not a guessed link or only a green status.

Before adding automation, search for a matching **customer-owned** task and inspect its scope, responder and prompt; reuse an approved match rather than create duplicates or alter another owner's task. Use the case's exact UTC cron and supported report call. A browser-local time picker does not imply a daylight-saving-aware local schedule. Verify the saved next UTC run, activation date, model/run-mode policy and independently authorized manual acceptance thread. **Success** may mean handoff to a thread, not completed collection or downloadable files. Keep unsupported/denied/partial evidence visible; never shorten the agreed window or add broader tools to manufacture success.

## Conventions

- Values you must change are marked as placeholders, for example `<YOUR_AGENT_CLIENT_ID>`.
- Screenshots come from a lab environment. Subscription IDs, client IDs, user names and other identifiers are blurred.
- Every use case is designed **read-only first**: the agent observes and reports; remediation stays a human decision.

## Disclaimer

These samples are provided **as-is**, without warranty, to illustrate how to use Azure SRE Agent. They are not official product documentation. Review the code, the permissions and the current [Azure SRE Agent documentation](https://learn.microsoft.com/azure/sre-agent/) before using them in production.

---

Maintained by **Mario Aguilera**, Solution Engineer, Microsoft.
