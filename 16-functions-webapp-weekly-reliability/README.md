# Case 16 - Weekly reliability review for Azure Functions and a Web App

**Did the timer run, how long did it take, and what actually failed?** Azure Monitor can count HTTP 5xx responses from a Web App. It cannot tell you that a particular background invocation was cancelled. This read-only specialist combines platform metrics with the application's own start and final receipts in Azure Table Storage and its action manifests in Blob Storage. **It does not query or require Application Insights or Log Analytics.**

[Open the weekly report](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/weekly-review.html) · [Compare the week without receipts](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/metrics-only.html) · [Inspect Flex execution counters](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/execution-metrics.html) · [Field guide entry](https://marioaguileraaa.github.io/sre-agent-use-cases/#plate-16)

![Weekly findings from the invented seed catalog, showing timer slots, recorded outcomes and source coverage](images/weekly-findings.png)

*All three reports and the screenshots were generated offline from invented data. They are not customer observations or evidence of an Azure deployment. Each report opens in English; Spanish and Catalan are available in the language selector.*

## Read the example

The fictional seed catalog has an intake function, a stock counter and a Web App. Only the intake job, `catalog-refresh`, writes execution receipts. The example covers **3 February 2025 00:00 UTC through 10 February 00:00 UTC**, excluding the end. Use the resource filter to inspect the job or `web-01`, then open a record under **Per-run evidence**.

| What the report shows | What an operator can say |
|---|---|
| Five expected weekday slots; four with a recorded start. Tuesday has an additional start for the same slot. A Saturday manual run is separate. | Friday has **no start receipt** in a sealed partition. This is not a confirmed missed firing. Ask the scheduler owner for independent evidence. |
| Tuesday's first run ended `cancelled` after **45 seconds**. Wednesday's run started **60 seconds** after its slot and ended `timeout` after **180 seconds**. | The final receipts establish the declared outcomes. Wednesday's verified manifest also records a **1,600 ms** timeout at `seed-index`, observed by the caller. It does not prove a dependency outage or root cause. |
| Thursday has a start but no final receipt. Saturday has an explicit `failure`, but its manifest has the right action count and the **wrong SHA-256**. | Thursday's outcome and duration are unknown. Saturday's failure stands, but its action totals and dependency details cannot be trusted. Re-reading a list of the expected length is not an integrity check. |
| The Web App returned **9 HTTP 5xx responses out of 1,180 requests** in both weekly reports. | These are HTTP responses, not nine function failures or nine affected users. In the weekly report without receipts, individual outcomes and durations are unavailable, not zero. |

![A simulated timed-out run with slot, observed start, elapsed time and final outcome](images/run-evidence.png)

**Offline copies:** download the raw [HTML with receipts](sample-run/weekly-review.html) and its [JSON snapshot](sample-run/weekly-review.json), or the [metrics-only HTML](sample-run/metrics-only.html) and [matching JSON](sample-run/metrics-only.json). Open the downloaded HTML in a browser with JavaScript enabled; it loads no external scripts, fonts or data. Filter the coverage matrix, download the visible rows as CSV, or print to A4. Exporting a CSV is optional; the tool itself returns two files.

![The synthetic Web App still shows nine HTTP errors with no execution ledger configured](images/metrics-without-receipts.png)

### Read the Flex counters

The [execution-counter example](sample-run/execution-metrics.html) and its [JSON snapshot](sample-run/execution-metrics.json) stop at **Thursday, 6 February, 12:00 UTC**. Select `fn-01`: its *on-demand* series has four observed daily points (`4, 0, 9, 3`), summing to **16**. Its *always-ready* series has three (`1, 0, —, 6`), summing to **7 observed**, not seven for a complete period. Tuesday's zero is measured; Wednesday's dash is missing; Friday through Sunday are outside this read. `fn-02` exposes the classic counter instead. No counts are added between series, and none identifies a unique, successful or failed invocation.

![Synthetic Flex coverage matrix: Tuesday has measured zeros, Wednesday has no always-ready point, and Friday through Sunday are outside the window](images/flex-counter-coverage.png)

The reader first requests the site's **metric definitions**. If either Flex counter is advertised it selects `OnDemandFunctionExecutionCount` and `AlwaysReadyFunctionExecutionCount` as separate rows and does not request the classic counter, even if it is also advertised. Without a Flex definition it uses `FunctionExecutionCount` only if offered. It never substitutes execution *units*. [Azure Monitor metric names and aggregations](https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-web-sites-metrics).

| What the execution row says | What it means |
|---|---|
| `not_offered` / `aggregation_unsupported` | The site did not advertise that counter, or its definition does not support `Total`. No series read was attempted. |
| `denied` (HTTP 403) | A read was refused. If the **definitions** read failed, no metric family is guessed. |
| `empty` / `partial` / `ok` | A series read returned zero daily points, one to six, or all seven. A numeric zero is a point; `null` is not. For a provisional read, future days are labelled outside the window. |

## What to prepare privately

| Source | Required evidence and access |
|---|---|
| Azure Monitor | Approved `Microsoft.Web/sites` or slots. The reporting managed identity needs `Microsoft.Insights/metricDefinitions/read` and `Microsoft.Insights/metrics/read`, for example **Monitoring Reader** at each approved site or slot. The weekly review requests available daily `Requests`, `Http5xx` and the [plan-appropriate execution counts](#read-the-flex-counters). The dedicated counter check skips Web Apps and HTTP metrics. |
| Execution ledger | An existing dedicated Azure Storage table following the receipt contract below. Scope **Storage Table Data Reader** to the approved table. Management-plane Reader alone does not grant data access. [Table authorization](https://learn.microsoft.com/azure/storage/tables/authorize-access-azure-active-directory) |
| Manifests | A dedicated private container in the same storage account. Scope **Storage Blob Data Reader** to that container. The specialist reads only manifest paths derived from a configured job, week and receipt ID. Do not give it account keys, SAS tokens or writer roles. [Blob authorization](https://learn.microsoft.com/azure/storage/blobs/assign-azure-role-data-access) |

Use an existing SRE Agent and its reporting UAMI. Have the authorized owner confirm resource scope, data retention, network reachability, job aliases, effective schedules and time zones. Azure Public Cloud endpoints are used. The tool does not discover apps, fetch app settings, probe dependencies, read arbitrary workspaces, enable instrumentation or grant roles. Azure and agent usage charges can apply.

### Receipt contract: what the application supplies

The ledger is **application-owned**, not a native Functions log. Existing Application Insights instrumentation does not populate it. If the owner cannot supply this contract, omit `ledger` from the configuration and run the metrics-only review.

| Record | Contract |
|---|---|
| Start | Table `PartitionKey` is `<job>_<YYYYMMDD>`, using the **Monday of the UTC week**, not the individual run day. `RowKey` is `start.<run-uuid>`. Record `AtUtc`, `Trigger` (`timer` or `manual`), `Mode` (`apply` or `dry_run`) and the scheduled `SlotUtc` for a timer. Anchor timer runs to the scheduled occurrence and manual runs to their start. |
| Final | `final.<same-run-uuid>` in the same partition records `AtUtc`, explicit `Outcome`, `ManifestSha256` and `ActionCount`. Supported outcomes are `success`, `partial`, `failure`, `timeout`, `interrupted`, `cancelled` and `unknown`. A client timeout or missing final is not a substitute. Duration is final minus start only when both form a valid pair. |
| Manifest | Private Blob at `v1/<job>/<YYYYMMDD>/<run-uuid>.json`. Version 1 binds the run to a complete ordered list of actions (`seq`, kind, opaque 64-hex reference, result), safe parameters, counts and allowlisted passive dependency observations (`name`, `state`, `ms`). The reader checks the bytes, SHA-256, sequence, count and schema; it exports summaries, not the action list. Verification establishes agreement with the producer, **not** that the producer recorded every real-world action. |
| Week seal | After close, the evidence owner writes one `seal` row with `Complete=true` and an independently reconciled `EventCount` (starts + finals, excluding the seal). Do not seal a partial partition just to turn gaps into zeros. An unsealed, denied or truncated read cannot establish that a slot had no receipt. |

The optional [application-side writer](producer.py) illustrates append-only starts and finals and refuses conflicting retries; it is **not part of the SRE tool**. It does not create stores, deploy code or seal a week. Integrating a writer, granting its separate identity data-write access and establishing a closure process are decisions for the workload owner. Use opaque references, not business object names or personal data. See [manifest validation](durable.py) and the [executable contract tests](test_durable.py) for exact fields.

## Build, test and configure

1. **Try the examples first.** From this case directory, run the commands below with Python 3.9+ and an IANA time-zone database (`tzdata` on Windows if needed). The demo does not need Azure credentials, Azure SDKs, a storage account or Internet access. The same collector and reconciler process the synthetic and private sources.

   ```text
   python -m unittest discover -p "test_*.py"
   python build_tool.py --sample sample-run/weekly-review.html --snapshot sample-run/weekly-review.json
   python build_tool.py --metrics-only --sample sample-run/metrics-only.html --snapshot sample-run/metrics-only.json
   python build_tool.py --execution-metrics --sample sample-run/execution-metrics.html --snapshot sample-run/execution-metrics.json
   ```

2. **Prepare the private scope.** Create a local `private` directory and copy [config.example.json](config.example.json) to `private/config.json`. Replace the placeholders with the UAMI **client ID**, approved site IDs and, if used, storage names. Use private aliases rather than customer or service names for `jobs[].key` and `dependencies`. Replace the illustrative six-field [Functions timer expression](https://learn.microsoft.com/azure/azure-functions/functions-bindings-timer), enablement and zone with the effective values. Supply `fold` only when the owner knows how repeated local times are handled. An unsupported or ambiguous calendar is **unknown**. Bounds: up to eight sites/slots and 24 jobs. Never commit the configured copy or generated private output.

3. **Build the standalone tool.** Run `python build_tool.py --config private/config.json --output private/weekly-app-reliability.py`. This embeds [the collector](weekly.py), [reconciliation logic](durable.py) and [report template](report.html) into one definition-only file. Paste the generated file, not just `weekly.py`. A build without `--config` can run `self_test` but refuses live collection. English is the default even when no language flag is supplied.

4. **Create the Builder components.** Use the [catalog's human-role prerequisites](../README.md#common-prerequisites). Create a Python tool named `weekly-app-reliability`, paste the generated file, and expose only the `operation` string from the [input schema](tool-parameters.schema.json). Live reads use `ManagedIdentityCredential(client_id=...)`; verify the [runtime dependency](requirements.txt) with the operator. Create `interpret-weekly-app-evidence` from the [skill](skills/interpret-weekly-app-evidence/SKILL.md) and `app-reliability-reviewer` from the [subagent instructions](subagent-instructions.txt). Allow only that skill and that tool. Do not attach the producer, a command runner or remediation tools.

5. **Accept a manual run.** Select the specialist explicitly. Start with `self_test`, then obtain approval for `preflight` and `report`. Preflight reads the source evidence needed to determine coverage; it writes no files. The report returns `report_path` and `snapshot_path`, and `report_url`/`snapshot_url` in a supported thread-files directory. Open both actual artifacts. Check the UTC boundaries, a known receipt pair, manifest integrity and blind spots. The HTML and JSON can contain operational timestamps, run IDs and relative private storage paths: keep real outputs private.

6. **Schedule after acceptance.** Configure one task, for example `weekly-app-reliability-review` at `0 8 * * 1` (Monday 08:00 UTC). Select the same restricted responder and ask: **“Review the last closed UTC week. Return the HTML and JSON, identify explicit failures, cancellations and timeouts, then tell me what the evidence cannot establish.”** Verify the next UTC run and reuse an existing matching task rather than duplicate it. This five-field *review* schedule is distinct from a workload timer's six-field expression.

## Operation and interpretation

| Operation | Scope and artifacts |
|---|---|
| `self_test` | Fresh offline synthetic demonstration; no Azure access. HTML and JSON. |
| `preflight` | Reads the allowlisted sources for the last closed week; returns coverage, not report files. |
| `report` | Last closed Monday-to-Monday UTC week, end exclusive. HTML and schema-v2 JSON. |
| `preview` | Manual only. Current Monday to read time, marked provisional; never use it to declare a missed firing or replace the scheduled close. |
| `execution_metrics` | Manual current-week check of **Function App definitions and execution counters only**. Returns provisional HTML and JSON. No Web App, `Requests`, `Http5xx`, Table, Blob, container properties or Application Insights reads. Use `report`, not this check, for the weekly close or a job-outcome question. |

The run baseline is the median of at least three verified successful runs for the same job, trigger, mode and limit, drawn from four prior closed weeks (thirteen for day-of-month schedules). Unsupported metrics, unreadable sources, absent schedules or insufficient baseline samples remain visible. A passive dependency timeout is what the caller recorded, not a downstream availability test. **Never add HTTP responses, timer slots and final outcomes into an incident total.**

Even a midweek preview uses **complete prior weeks** for comparison. An optional `warnings_max` compares a verified manifest's warning count to an owner-approved limit. A manifest that claims an effective write or deletion during a dry run is rejected, not reported as a successful simulation. Jobs marked `not_deployed` are excluded without reading their partitions or manifests. A run with no final still has a technical ID for private investigation.

For schedule changes an owner can set `effective_from` (inclusive) and `effective_until` (exclusive) as UTC timestamps, or `schedule_kind: "manual_only"` for a job without a timer. In a private ledger configuration an optional `reference` can pin **one** approved manifest using `job`, `week`, `run`, `sha256` and `count`. It applies only to its matching week and deployed job. A successful check of that blob does not repair missing or denied Table evidence. Never supply these private values in chat.

**Access, content and integrity are separate checks.** A live report records the Table read status and row count (including the seal), checks the configured container's properties with `HEAD` without listing it, and records manifest reads separately from successful verification. An HTTP 200 on an empty table or on container properties does not demonstrate a single run. HTTP 403, DNS resolution failure, TLS failure and source timeout are distinct from an empty result. In the offline fixture, 12 table rows and five manifest reads yield four verified manifests; no HTTP status or Azure network test is claimed.

If a table or container reports **access denied**, check the UAMI's data role on that exact source and its network path. If starts appear without finals, check the producer before attributing a timeout. If a manifest fails verification, reconcile the original bytes with the final receipt; do not truncate the list or use unverified action counts. If only metrics are available, report those observations and the questions left unanswered. No operation changes Azure resources.
