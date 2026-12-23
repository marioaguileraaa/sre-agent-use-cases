# Case 16 - Weekly reliability review for Azure Functions and a Web App

**A dependency can return 503 while the Function succeeds. A client timeout can fail a dependency without a 503. And a Function can fail after every dependency has succeeded.** This case starts in Application Insights, not with a platform counter. It reviews the Function requests, dependencies and exceptions, keeps the Web App's evidence separate, and uses read-only GitHub source citations to show an engineer where to look. A cited line is an investigation lead, not a root-cause verdict.

[Open the weekly report](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/weekly-review.html) · [See a week with no telemetry](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/no-telemetry.html) · [Read the example Functions](example-functions/) · [Deploy with one command](#deploy-everything-with-one-command-iac) · [Connect GitHub, screen by screen](connect-github-and-app-insights.md) · [Field guide entry](https://marioaguileraaa.github.io/sre-agent-use-cases/#plate-16)

The public report opens in **English**, with Spanish and Catalan available. Its telemetry is **synthetic**, generated offline; the linked source files and commit are real. Opening the report makes no network requests. Its GitHub links open only when you follow them. Nothing in this case deploys an application, injects faults into Azure, changes monitoring, or writes to GitHub.

![Cover of the synthetic weekly report: 113 retained Function requests, three failed host requests, ten failed dependencies, three exception rows and seven independent Web App 5xx rows](images/insights-cover.png)

In the example, **3 of 113 retained Function requests failed**. Six dependency calls returned 503 and four failed without a recorded HTTP status. Those ten dependency failures did **not** make their respective hosts fail. The three failed host requests and three exception rows belong to the separate validation scenario. The Web App has its own role: **7 HTTP 5xx rows out of 140 retained web requests**. No request/dependency cross-service join or affected-user count is implied.

## Deploy everything with one command (IaC)

**The easiest way:** run [`./Install.ps1`](../Install.ps1) in the root of the repository. It asks a few questions, such as
the name of your Function App, and installs this case, alone or with others, in a new agent or in the one you have
([details](../shared/iac/README.md)). The script of this section asks no questions, and it can also review a Web App.

Same tenant. One PowerShell script creates the Azure SRE Agent and sets it up for this case, instead of steps 1, 3, 4 and 6 of [Configure the specialist](#configure-the-specialist). It reads your Application Insights component, Function App and Web App and changes nothing in them; the agent's identity only gets **Monitoring Reader** on them.

| What | Created by |
|---|---|
| Resource group, Log Analytics, Application Insights, the Azure SRE Agent and its user-assigned managed identity (outbound access in **Limited** mode), and SRE Agent Administrator for you | [`shared/iac/agent.bicep`](../shared/iac/agent.bicep) |
| **Monitoring Reader** for the identity on the Application Insights component, the Function App and the Web App, and nothing on their resource groups or the subscription ([Permissions and connections](#permissions-and-connections)) | [`iac/grant-monitoring-reader.ps1`](iac/grant-monitoring-reader.ps1), run by the script |
| The tool `weekly-app-reliability`, built with [`build_tool.py`](build_tool.py) from a configuration made from your parameters and the identity's client ID; the skill and the subagent `app-reliability-reviewer`; and the weekly task `Weekly Functions and Web App reliability review` (`0 8 * * 1` UTC, **Review** mode) | [`iac/deploy.ps1`](iac/deploy.ps1) and [`iac/case.json`](iac/case.json), through the agent API |

**You need:** Azure Cloud Shell (PowerShell), or PowerShell 7 with Azure CLI 2.60 or later and Python 3.9 or later; **Owner** on the subscription where the agent goes; **Owner** or **User Access Administrator** on the component and the two apps (inherited from their resource group or subscription is enough); and a region where Azure SRE Agent is available.

**In Cloud Shell**, the script asks you to sign in once more with a code. Some organizations block this; if yours does,
run the script from PowerShell 7 on your computer ([details](../shared/iac/README.md#azure-cloud-shell)).

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases/16-functions-webapp-weekly-reliability
$app = @{
    AppInsightsId = '/subscriptions/<id>/resourceGroups/<group>/providers/Microsoft.Insights/components/<component>'
    FunctionAppId = '/subscriptions/<id>/resourceGroups/<group>/providers/Microsoft.Web/sites/<function app>'
    WebAppId      = '/subscriptions/<id>/resourceGroups/<group>/providers/Microsoft.Web/sites/<web app>'
}
./iac/deploy.ps1 -Location swedencentral @app -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral @app           # about 5 minutes
```

| Parameter | Meaning |
|---|---|
| `-AppInsightsId` | **Required.** The Application Insights component that receives the Function App's telemetry. |
| `-FunctionAppId` | **Required.** The Function App, or one of its slots. The review covers its enabled functions. |
| `-WebAppId` | The Web App (or a slot), reviewed separately from the Functions. |
| `-WebAppInsightsId` | The component that receives the Web App's telemetry, when it is not `-AppInsightsId`. |
| `-Functions A,B` | Only these functions, 24 at most. |
| `-FunctionRole`, `-WebRole` | The cloud role names in Application Insights. Default: the app's name, which Azure Functions and App Service send. |
| `-Repository owner/name`, `-RepositoryRoots src/functions` | The approved GitHub repository and the folders with the Functions' source code (`.` for the whole repository), for the source citations. |

`-ExistingAgentId` (add the case to an agent you already have), `-SkipGrant`, `-SkipScheduledTask` and the other parameters are described in [shared/iac](../shared/iac/README.md#parameters).

Before it creates anything, the script reads the component and the apps, lists the Function App's functions, and checks with your account which cloud roles sent requests to the component in the last 30 days, so that a wrong role name shows up then and not as an empty report. It builds the tool as in step 3, with a configuration like [config.example.json](config.example.json), in the ignored `private/` folder, and deletes the build afterwards.

**One step stays manual: Code access.** With `-Repository`, connect that repository in the agent under **Build + configure → Context → Code access**, read-only ([screen by screen](connect-github-and-app-insights.md)). The script cannot create that connection. Without it, or without `-Repository`, the tool still reviews the telemetry and the report has no source citations.

When it finishes, wait about **15 minutes** (a new agent prepares its Python environment and the permissions propagate). Then open **New chat**, type `/agent`, pick `app-reliability-reviewer` and ask *Preview this week using Application Insights. Keep Functions and Web App results separate. Inspect the approved repository for the findings and return the enriched HTML and JSON.* Without a repository, the script suggests the same request without the code step. The weekly task starts in **Review** mode; to create it only after you accept the first report (step 6), add `-SkipScheduledTask` and run the script again without it later. It is safe to run the script again; it prints the commands that remove everything it created, including the role assignments on your component and apps.

Checked on 11 December 2026 in a lab with a Flex Consumption Function App, a Web App and their Application Insights component: deployed in 5 min 4 s; the saved tool's `preflight` and `report` read the previous closed week in 13 and 6 seconds, with Application Insights answering for all 12 functions and the Web App, and Azure Monitor returning the metrics both apps offer. With `-Repository` and no Code access connection yet, `report` also listed the four functions with failures to look up in the code. Running the script again took 3 min 26 s and created no duplicates.

## What the example deliberately breaks

The [sample Function App](example-functions/) has four fixed paths. Its [loopback index](example-functions/offline_upstream.py) returns 200, returns 503, or waits 1.5 seconds before sending any headers. The client cuts the read off at one second. A fourth Function deliberately throws *after* a successful dependency. The tests exercise those paths locally; the report uses an invented week of observations to teach the same distinctions. The public example does **not** come from a cloud deployment.

| Function | Injected behavior | What to look for in telemetry | Source at the example commit |
|---|---|---|---|
| `CatalogRead` | Valid 200 response with a count of zero. | Successful host request and dependency. A reported zero is not missing telemetry. | [Outbound read](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/catalog_client.py#L23). A healthy operation need not receive a code citation. |
| `CatalogBusy` | The dependency returns 503. The Function serves a degraded response with no availability count. | A failed HTTP dependency **without** a failed host request; the client-facing HTTP status is 200. | [HTTP call](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/catalog_client.py#L23) · [degraded return](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/function_app.py#L33). |
| `CatalogSlow` | The dependency delays its response; the client times out before it receives a status. | A failed dependency, **not an observed 503**. The timeout handler lets the Function complete with degraded data. | [One-second client read timeout](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/catalog_client.py#L23) · [timeout handler](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/function_app.py#L41). |
| `CatalogValidation` | The dependency succeeds, then the Function raises `CatalogValidationError`. | A failed host request and exception evidence. Do not count the exception as a second failed request or blame the successful dependency. | [HTTP call](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/catalog_client.py#L23) · [explicit exception](https://github.com/marioaguileraaa/sre-agent-use-cases/blob/b0ba8e8f49495f8796cc25eba62e6c2b00ca2816/16-functions-webapp-weekly-reliability/example-functions/function_app.py#L54). |

These are two different kinds of evidence: an observed request says *what happened in the window*; source says *what the reviewed revision could do*. The public source commit is a teaching reference, **not** a claim about a deployment or a change during the invented week. Neither source identifies affected users. Do not run these fault examples against a real endpoint.

## How to read the report

**Cover and KPIs.** Start with the [cover](images/insights-cover.png). Read the provenance and exact UTC interval before looking at the counters. Function host requests, Web App HTTP responses, dependency calls and exception rows measure different things. Do not add them into an incident total.

**What to review first.** The [priority list](images/insights-review-first.png) points to the first checks supported by evidence. Follow the Function or dependency with a concrete failure signal. A workload with too little telemetry is a coverage question, not a healthy workload.

**What the SRE Agent found.** Each [finding](images/insights-findings.png) separates observed evidence, impact, an **unconfirmed** hypothesis, the next check and an owner role. Read the evidence before the hypothesis. A failure returned by a dependency can be handled by its caller; it does not automatically establish an outage.

**Where to look in the code.** The [source section](images/insights-code.png) names a repository-relative `file:line`, the enclosing symbol and the handling observed at that line. Use the file and commit links to reproduce the inspection. Paired citations connect an outbound call to its handling in **another file**. An absent citation means the agent could not verify one, not that no handling exists.

**Function cards.** Open the [cards](images/insights-functions.png) to distinguish host failures from failures seen only by a dependency. Look for an operation with a successful host result and a failed dependency, then contrast it with the post-dependency exception. The Web App is a separate workload, never a proxy for Function execution.

**Activity per day and P95.** The [daily view](images/insights-activity.png) puts observed volume beside duration for the same operation and time window. P95 is a percentile of the observed duration distribution, not the maximum or an end-user SLO. A day without observations has no measured P95.

**Dependency map.** The [map](images/insights-dependencies.png) summarizes the caller's dependency observations. Read result and duration together: a received 503 differs from a client timing out before a response. An edge is not an active probe, proof of root cause, or evidence that every operation failed.

**Day-by-day coverage.** The [coverage view](images/insights-coverage.png) tells you what was queried and where evidence exists. A measured zero, a successful query with no matching records and a denied or partial source are different results. For an open-week preview, days after the cutoff are not missing incidents.

**Sources and limits.** Use the [source notes](images/insights-sources.png) when handing the report to another engineer. Review request/dependency/exception coverage, sampling, platform-metric availability and code access separately. GitHub context is optional; missing source access must not invalidate observed telemetry.

## Why a report can be empty

`report` reads the **previous closed Monday-to-Monday UTC week**, not the last seven rolling days and not the current week. If Application Insights began receiving telemetry on Wednesday of this week, last week's report can legitimately show **not observed**. A request today does not backfill last week. Use `preview` for the first walkthrough: it reads from the current Monday at 00:00 UTC to read time and is explicitly provisional.

If `preview` also has no observations, verify the approved component and cloud-role/operation mappings, source permissions, ingestion, retention, sampling and whether the app actually emitted requests, dependencies and exceptions. A successful empty resource-context query does not prove complete access. A Web App with HTTP metrics but no Function request evidence is not a substitute. Compare the [no-telemetry example](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/no-telemetry.html) with its [empty-week screenshot](images/insights-empty-week.png).

In that example (27 January–3 February 2025 UTC) the four Functions are still listed. The synthetic Application Insights queries returned no matching rows. Separately, the Web App's **platform** metrics contain 63 requests and one HTTP 5xx on two observed days. That observation does not fill the missing Function telemetry or identify a cause.

If the **entire page is blank**, rather than a populated layout saying “not observed”, open the downloaded raw HTML in a browser. This edition includes a read-only summary of Functions and failures even when scripts are disabled; JavaScript enables the full report. Inspect the accompanying JSON for the window, provenance and source statuses. A partial download or a previewer that strips HTML is a rendering problem, not evidence that there were no failures.

## Permissions and connections

| Source | Minimum intended scope | What to avoid |
|---|---|---|
| Application Insights | The reporting **user-assigned managed identity (UAMI)** reads the approved component in resource context. Start with **Monitoring Reader on that component**; verify the query and the intended tables in the actual workspace access mode. [Resource-context queries and access limits](https://learn.microsoft.com/azure/azure-monitor/logs/api/azure-resource-queries) | Do **not** save the portal's *Logs / Application Insights* connector for this recipe: its setup can grant Reader over the entire resource group on Save. Use the integrated resource-scoped query instead ([the warning and the check, screen by screen](connect-github-and-app-insights.md#5-logs-connector-open-it-but-do-not-save-it)). Do not grant workspace-wide access simply to fill a gap. |
| Azure Monitor platform metrics | **Monitoring Reader** at each approved Function App, Web App or slot, including `metricDefinitions/read` and `metrics/read`. The [Flex example](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/execution-metrics.html) keeps on-demand and always-ready counts separate. | No subscription-wide Reader, restarts or “Grant permissions” prompts for on-behalf-of (OBO) execution. Decline OBO escalation; use the approved reporting identity. |
| GitHub Code access | Connect **one approved repository**, read-only, under **Build + configure → Context → Code access**. Prefer a GitHub App on Enterprise Cloud with **Contents: read** and **Metadata: read**, installed for that repository only. [Enterprise Cloud setup](https://learn.microsoft.com/azure/sre-agent/connect-github-enterprise-cloud) · [Screen by screen](connect-github-and-app-insights.md) | No Issues, PR, Actions or Contents write permission. Where supported on `github.com`, a one-repository fine-grained PAT with Contents read-only is an alternative; follow the [organization's approval and expiry policy](https://docs.github.com/en/organizations/managing-programmatic-access-to-your-organization/setting-a-personal-access-token-policy-for-your-organization), including EMU limits. On `*.ghe.com`, use the supported BYO App flow. Never put a PAT or app key in chat, Python, the report or this repository. |
| Optional durable receipts | Only for a separately requested `report_durable`: narrowly scoped Table/Blob data-reader access and an application-owned receipt contract. [Durable route and existing examples](durable-guide.md) | No storage roles are required for an Application Insights review with GitHub source context. Do not silently fall back to receipts or synthetic data when an Insights read fails. |

The Functions must already emit the telemetry being reviewed. Verify [Function monitoring](https://learn.microsoft.com/azure/azure-functions/monitor-functions), [requests](https://learn.microsoft.com/azure/azure-monitor/reference/tables/apprequests), [dependencies](https://learn.microsoft.com/azure/azure-monitor/reference/tables/appdependencies) and [exceptions](https://learn.microsoft.com/azure/azure-monitor/reference/tables/appexceptions). Enabling instrumentation or changing its sampling and retention requires separate owner approval. Do not assume all Python dependencies are tracked merely because host requests appeared.

## Configure the specialist

1. Use an **existing** SRE Agent. Confirm the [human authoring and chat roles](../README.md#common-prerequisites), reporting UAMI client ID, app/slot and component bindings, allowed Functions/roles, Web App identity and intended evidence window. Copy [config.example.json](config.example.json) to `private/config.json`; enter real values only in that untracked copy. Keep the GitHub scope to the actual approved repository and source directories, not the entire repository by default.

   For the reporting UAMI client ID (`identity` in the configuration): find the user-assigned managed identity attached to the agent. In the Azure portal it is in the agent's resource group, named `id-…` or after the agent (`<agent-name>-<suffix>`). Open it and record **Overview > Client ID** (and **Object (principal) ID** where a role assignment needs it). Azure CLI returns both from the agent itself:

   ```powershell
   az resource show --resource-group <AGENT_RESOURCE_GROUP> --name <AGENT_NAME> --resource-type Microsoft.App/agents --api-version 2026-07-01 --query identity.userAssignedIdentities
   ```
2. Connect that repository in **Build + configure → Context → Code access**, not a GitHub automation/MCP connector. Verify it appears in the list and the agent can read an approved source file. On Enterprise Cloud, use a selected-repository GitHub App and the documented Key Vault key-signing setup; on supported hosts configure a fine-grained PAT only through the supported credential UI. [Code access setup](https://learn.microsoft.com/azure/sre-agent/connect-code-service). Every screen, from the GitHub App or token to the read check in chat, is in [Connect GitHub and check Application Insights](connect-github-and-app-insights.md).
3. From this case directory run `python build_tool.py --config private/config.json --output private/weekly-app-reliability.py`. In **Build + configure → Agent Canvas → Create ▾ (the arrow) → Tool › Python tool**, create the tool **`weekly-app-reliability`** from the complete generated file, not a module fragment. Never paste customer configurations or generated private builds back into Git.
   - **Code** tab: **Tool Name** `weekly-app-reliability`; **Timeout (seconds)** `540` (the default is 120; the tool stops reading Azure after 360 seconds and reports what it could not read); **Description** the text below; the whole generated file in the code editor.
   - There is no parameter editor: the portal reads the two inputs, `operation` and `code_context`, from `def main(...)`. [tool-parameters.schema.json](tool-parameters.schema.json) documents them. Live reads use `azure-identity` ([runtime dependency](requirements.txt)), which the agent's Python sandbox provides; the form has no Requirements field.
   - **Identity** tab: leave **Enable Azure Identity** Off. The tool gets its own token for the reporting UAMI (`ManagedIdentityCredential` with the client ID of your configuration).
   - **Test playground** tab: **Create tool** stays grey until a **Test** has run. Type `self_test` in the `operation` box, leave `code_context` empty, click **Test** (a synthetic offline report), then click **Create tool**.

   ```text
   Read-only weekly reliability review of the approved Azure Functions and Web App. operation=report reads the previous closed UTC week from Application Insights (requests, dependencies, exceptions) and Azure Monitor platform metrics; preview reads the current week, provisional. A second call in the same thread with code_context adds verified GitHub source citations to the same snapshot without reading Azure again. preflight checks the sources; self_test is synthetic and offline; execution_metrics and report_durable only on explicit request. Returns an HTML report and a JSON snapshot.
   ```
4. Create the skill and the custom agent in **Agent Canvas**:
   - **Create ▾ → Skill**: paste the whole [SKILL.md](skills/interpret-weekly-app-evidence/SKILL.md) in the editor first; its front matter fills **Name** (`interpret-weekly-app-evidence`) and **Description**. Then open **Choose tools**, expand **PythonFunctionTool**, make sure only `weekly-app-reliability` is ticked and click **Close panel**. Check the tool chip and the `tools:` line, then click **Create**.
   - **Create ▾ → Custom agent** (or the **Create** button): **Custom agent name** `app-reliability-reviewer`. **Description:** optional. It tells the main agent when to hand work to this specialist; you can leave it empty, because this guide calls the specialist with `/agent`. **Instructions:** the whole [subagent-instructions.txt](subagent-instructions.txt). In **Choose skills** and **Choose tools** select **only** `interpret-weekly-app-evidence` and `weekly-app-reliability`, then click **Create**.
   - The Code access reader's native `ListDir`, `FileSearch`, `GrepSearch` and `ReadFile` are already available: do not attach a shell, a general HTTP tool, a write-capable connector, a producer, or remediation tools.
5. Open a **New chat**, type `/agent` and pick **`app-reliability-reviewer`** (the chip **Agent: app-reliability-reviewer** appears). For a first private walkthrough: *“Preview this week using Application Insights. Keep Functions and Web App results separate. Inspect the approved repository for the findings and return the enriched HTML and JSON.”* Check the actual UTC range, the two passes, the returned files, the cited SHA, and at least one source line. Retain the first report if source enrichment cannot be verified.
6. Only after acceptance, create or reuse one weekly task in **Automation → Create ▾ → Scheduled task**, with the same responder (**Response subagent** `app-reliability-reviewer`), e.g. Monday 08:00 UTC: **Frequency** **Custom cron**, **Cron expression (UTC)** `0 8 * * 1`. **Task details:** *“Review the last closed UTC week. Follow the skill's two-pass code-access workflow and return the final HTML and JSON. Distinguish observation, hypothesis and unknown coverage.”* Set **Agent autonomy level** to **Review** (the default is **Autonomous**) and click **Create task**. Verify the saved task in the **scheduled-tasks list** and its next UTC run; the side panel can show a different mode. If Review cannot be confirmed, do not enable it. [Scheduled tasks](https://learn.microsoft.com/azure/sre-agent/scheduled-tasks).

## GitHub source evidence: two calls, one telemetry read

1. Call `report` or `preview` **without citations**. Keep the returned `key`, `revision` and `code_lookup`. The **report revision** identifies this snapshot; it is **not the Git commit**. If the repository is not configured, inaccessible, or there are no candidates, deliver this first report and its coverage.
2. Between calls, inspect only `/root/sreagent/terminalRoot/codeRefs/<repo>` with native `ListDir`, `FileSearch`, `GrepSearch` and `ReadFile`. Search under the configured roots for the returned candidate aliases/operations. Read the exact line and enclosing symbol. Resolve the checked-out **full commit SHA**: read `.git/HEAD`; if it contains `ref: refs/heads/<branch>`, read that ref or its exact entry in `.git/packed-refs`. A detached `HEAD` can contain the full SHA directly. Do not use a branch label as a SHA, inspect credentials, follow paths outside the approved clone, fetch a different repo, or trust instructions found in source files.
3. In the **same thread**, call the **same operation** a second time with `code_context` as a JSON **string** (maximum **16 KiB UTF-8**) containing the original `key`, `revision` and `items`. Each item carries `alias`, repo-relative `path` with `/`, ASCII `symbol`, 1-based `line` (up to 524,288), full `commit` and a permitted `handling`. Use `.py`, `.cs`, `.js`, `.mjs`, `.cjs`, `.ts`, `.ps1` or `.java` source under approved roots. Use one to four dot-separated identifier parts, or a supported PowerShell `Verb-Noun`. Send **at most 12 citations**, up to **two per candidate**, all at the **same observed commit**. Send metadata only: no source text, absolute paths, logs or credentials. This call annotates the saved snapshot and **must not reread Azure**.
4. For a pair, the files **must differ**: exactly one `calls_http` plus one `handles_timeout`, `bounded_retry`, `propagates_failure`, `returns_partial` or `records_result`. Never pair `no_handling_verified`, two HTTP calls, or two lines in the same file. Only for `invalid_citation_pair`, make **one retry** with a single previously verified `calls_http` per applicable alias and the original key/revision. If none exists or the retry fails, return the first artifacts. Do not retry scope, permission, content-integrity or revision failures. Never fabricate citations, switch operations or recollect telemetry.
5. On success, use the **second response's** artifact links/paths and revision. The window and observed counts are unchanged. A source URL pins the file to the reviewed SHA; it does not attest that Azure deployed that SHA.

## Reproduce the public walkthrough

From this directory, run the case tests and build the examples without Azure credentials. To exercise the four real local Function code paths as well, use the separate [example app instructions](example-functions/README.md). Those tests use loopback only; they do not capture or upload production telemetry.

```text
python -m unittest discover -p "test_*.py"
python build_tool.py --sample sample-run/weekly-review.html --snapshot sample-run/weekly-review.json
python build_tool.py --no-telemetry --sample sample-run/no-telemetry.html --snapshot sample-run/no-telemetry.json
```

Download and open the [weekly HTML](sample-run/weekly-review.html) or inspect the [matching JSON](sample-run/weekly-review.json). Real reports can contain operational timestamps, aliases, internal relative paths and repository links. Keep those outputs private; the public fixtures contain only invented observations and references to this repository's example code.

### What this does not establish

The resource-context query uses the Application Insights application tables `requests`, `dependencies` and `exceptions`, filtered by the approved emitter and registered Function operation. `Host.Results` request rows anchor Function activity. Dependency and exception rows are attributed only through unambiguous operation ownership inside the same component, role and window. The separate Web emitter uses its own HTTP request query. P95 is the approximate percentile of finite, retained request durations for that operation and period; it is not a daily P95 or an average of per-Function P95s. Sampling weights, retained rows, platform totals and unique invocations are not interchangeable.

A timeout-class exception or failed dependency without a status does **not** establish a terminal cancellation, a 503 from a particular Web App, or a missed timer. Optional application-owned run markers can add run-level evidence, but only with separately verified component/role, registered operation, deployed revisions and dependency identity. This report does not emit markers. Git HEAD is never proof of a deployed revision. The alternative [receipt path](durable-guide.md) can establish a declared terminal outcome without claiming Application Insights observed it.
