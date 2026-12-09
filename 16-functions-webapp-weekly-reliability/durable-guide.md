# Optional route: application-owned receipts and action manifests

Use this route only when a workload owner already records start/final receipts and action manifests and has approved their use. **The [main case](README.md) uses Application Insights and GitHub Code access.** The separate `report_durable` operation uses platform metrics and the application's own Azure Table/Blob evidence without querying Application Insights or GitHub.

[Open the durable report](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/durable-review.html) · [Compare the week without receipts](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/metrics-only.html) · [Inspect Flex execution counters](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/execution-metrics.html)

![Weekly findings for the invented catalog job, showing out-of-range deletion counts next to the number actually applied](images/weekly-findings.png)

*All four example reports and the screenshots were generated offline from invented data. They are not customer observations or evidence of an Azure deployment. Each report opens in English; Spanish and Catalan are available in the language selector.*

## Read the example

The fictional seed catalog has an intake function, a stock counter and a Web App. Only the intake job, `catalog-refresh`, writes execution receipts. The example covers **3 February 2025 00:00 UTC through 10 February 00:00 UTC**, excluding the end. Use the resource filter to inspect the job or `web-01`, then open a record under **Per-run evidence**.

| What the report shows | What an operator can say |
|---|---|
| Five expected weekday slots; four with a recorded start. Tuesday has an additional start for the same slot. A Saturday manual run is separate. | Friday has **no start receipt** in a sealed partition. This is not a confirmed missed firing. Ask the scheduler owner for independent evidence. |
| Tuesday's first run ended `cancelled` after **45 seconds**. Wednesday's run started **60 seconds** after its slot and ended `timeout` after **180 seconds**. | The final receipts establish the declared outcomes. Wednesday's verified manifest also records a **1,600 ms** timeout at `seed-index`, observed by the caller. It does not prove a dependency outage or root cause. |
| Thursday has a start but no final receipt. Saturday has an explicit `failure`, but its manifest has the right action count and the **wrong SHA-256**. | Thursday's outcome and duration are unknown. Saturday's failure stands, but its action totals and dependency details cannot be trusted. Re-reading a list of the expected length is not an integrity check. |
| The Web App returned **9 HTTP 5xx responses out of 1,180 requests** in both weekly reports. | These are HTTP responses, not nine function failures or nine affected users. In the weekly report without receipts, individual outcomes and durations are unavailable, not zero. |

**Proposed is not applied.** Wednesday's dry run returned one output item (the example range is 2–5), identified **three deletion candidates and applied none**. It recorded one failed action; the process did not report an error total. Tuesday's retry, by contrast, recorded two candidates and one applied deletion. These are invented manifest entries: the example did not delete anything. The weekly findings put the exceptions beside the observed effect; open the run for all seven controls.

**Was 180 seconds slow for this job?** Wednesday has ten verified successful runs with the same mode, trigger and complete parameters; their median is **85 seconds**. Its 180 seconds is **2.12×** that median. Tuesday's cancelled run also had a batch limit of 40, but a different lookback. Only two historical runs matched, so it shows **no comparable baseline**, rather than a misleading ratio.

![A simulated timed-out run with slot, observed start, elapsed time and final outcome](images/run-evidence.png)

**Offline copies:** download the raw [HTML with receipts](sample-run/durable-review.html) and its [JSON snapshot](sample-run/durable-review.json), or the [metrics-only HTML](sample-run/metrics-only.html) and [matching JSON](sample-run/metrics-only.json). Open the downloaded HTML in a browser with JavaScript enabled; it loads no external scripts, fonts or data. Filter the coverage matrix, download the visible rows as CSV, or print to A4. Exporting a CSV is optional; the tool itself returns two files.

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
| Manifest | Private root Blob at `v1/<job>/<YYYYMMDD>/<run-uuid>.json`. A v1 root contains the complete ordered action list. A v2 root is an index of all action pages; the root stays at the same path. Both bind the run to safe parameters, counts and passive dependency observations. The reader verifies the bytes, SHA-256, count, schema and action sequence before exporting summaries, never individual action references. Agreement with the producer does **not** prove that it recorded every real-world action. |
| Week seal | After close, the evidence owner writes one `seal` row with `Complete=true` and an independently reconciled `EventCount` (starts + finals, excluding the seal). Do not seal a partial partition just to turn gaps into zeros. An unsealed, denied or truncated read cannot establish that a slot had no receipt. |

The optional [application-side writer](producer.py) illustrates append-only starts and finals and refuses conflicting retries; it is **not part of the SRE tool**. It does not create stores, deploy code or seal a week. Integrating a writer, granting its separate identity data-write access and establishing a closure process are decisions for the workload owner. Use opaque references, not business object names or personal data. See [manifest validation](durable.py) and the [executable contract tests](test_durable.py) for exact fields.

### Verify a large action list without exporting it

[Open the separate segmented-manifest example](https://marioaguileraaa.github.io/sre-agent-use-cases/16-functions-webapp-weekly-reliability/sample-run/segmented-manifest.html) · [Offline HTML](sample-run/segmented-manifest.html) · [Summary JSON](sample-run/segmented-manifest.json)

In this **local, in-memory** fixture, `seed-shelf-audit` proposed **80,123** deletions and skipped every one. The writer produced **20** immutable pages. The reader verified every page and every sequence number before reporting **0 applied deletions**. Under **Per-run evidence**, open the run to see its index digest and verified page count. Neither the action references nor the pages are embedded in the HTML or JSON. The original weekly fixture still uses v1; this separate example does not claim that v2 was tested in Azure.

![Synthetic shelf audit with 20 verified action pages, 80,123 verified actions and no applied deletions](images/segmented-manifest.png)

| Stage | What the contract guarantees |
|---|---|
| Write | A valid v1 document of **8 MiB or less** keeps the original bytes and root path. For a larger list, the application writes pages first (at most **4,096 actions** and **1 MiB** per page), then the immutable v2 index, and the final Table receipt last. Its SHA-256 covers the entire root; `ActionCount` is the count across all pages. An identical retry can reuse existing objects; conflicting bytes are rejected, never overwritten. |
| Read | The reader derives `v2/<job>/<YYYYMMDD>/<run-uuid>/actions-<six-digit-page>.json` under the same approved container. It does not list the container or follow a URI from the index. It checks the ordered descriptors, contiguous global sequence, sizes, counts and hashes. The index is limited to 4,096 pages, with a default **64 MiB total page-byte budget per manifest**, in addition to the time budget. A successful root read or container `HEAD` alone proves none of this. |
| Incomplete evidence | A missing, denied, corrupt or over-budget page leaves the **entire manifest unverified**. No partial totals, controls or duration baseline are published for that run. An explicit final outcome and a valid start-to-finish duration remain separate Table evidence. Verification does not truncate, delete or rewrite the stored evidence. Retain the source journal under the owner's retention policy; do not manufacture a shorter list to pass a check. |

The [offline regression tests](test_large_manifest.py) interrupt a write after its first page, resume it and repeat the completed write without duplicating a page or final receipt. They also withhold or change the last page and reject a broken global sequence even if the altered page and index hashes agree.

## Build, test and configure

1. **Try the examples first.** From this case directory, run the commands below with Python 3.9+ and an IANA time-zone database (`tzdata` on Windows if needed). The demo does not need Azure credentials, Azure SDKs, a storage account or Internet access. The same collector and reconciler process the synthetic and private sources.

   ```text
   python -m unittest discover -p "test_*.py"
   python build_tool.py --durable --sample sample-run/durable-review.html --snapshot sample-run/durable-review.json
   python build_tool.py --metrics-only --sample sample-run/metrics-only.html --snapshot sample-run/metrics-only.json
   python build_tool.py --execution-metrics --sample sample-run/execution-metrics.html --snapshot sample-run/execution-metrics.json
   python build_tool.py --segmented-manifest --sample sample-run/segmented-manifest.html --snapshot sample-run/segmented-manifest.json
   ```

2. **Prepare the private scope.** Use the [durable-only configuration example](durable-config.example.json) for the approved UAMI client ID, sites and storage names. Keep the configured file under `private/`. Use safe job/dependency aliases, the effective six-field [Functions timer expression](https://learn.microsoft.com/azure/azure-functions/functions-bindings-timer) and the correct time zone. Set `fold` only if repeated times are understood; an ambiguous calendar is unknown. Bounds: eight sites/slots and 24 jobs. Do not copy storage values into chat.

3. **Build the standalone tool.** Run `python build_tool.py --config private/config.json --output private/weekly-app-reliability.py`. This embeds [the collector](weekly.py), [reconciliation logic](durable.py) and [report template](report.html) into one definition-only file. Paste the generated file, not just `weekly.py`. A build without `--config` can run `self_test` but refuses live collection. English is the default even when no language flag is supplied.

4. **Reuse the restricted specialist.** Follow [Configure the specialist](README.md#configure-the-specialist) in the main guide. Do not attach the producer, a command runner or a storage writer. The optional receipt operation has no source-code enrichment pass.

5. **Accept a manual run.** Select the specialist explicitly and request `{"operation":"report_durable"}`. Open both returned artifacts, verify the UTC boundaries, one known receipt pair, its manifest and any blind spots. The HTML and JSON can contain operational timestamps, run IDs and private relative storage paths. Keep real outputs private.

6. **Schedule only by explicit agreement.** The standard weekly task uses Application Insights. If an owner requires a separate durable review, name `report_durable` explicitly and verify the saved responder, scope, Review mode and next UTC run. Do not replace the main review or duplicate a matching task.

## Operation and interpretation

| Operation | Scope and artifacts |
|---|---|
| `report_durable` | Last closed Monday-to-Monday UTC week, end exclusive. Reads the configured platform/receipt sources; produces HTML and JSON. It never silently substitutes for unavailable Application Insights. |
| `execution_metrics` | Manual current-week check of **Function App definitions and execution counters only**. No Web App, HTTP metrics, Table, Blob or Application Insights reads. It cannot establish job outcomes. |

The duration baseline uses at least three verified successful historical runs from **the same job**, with matching trigger, mode and **all** safe parameter keys and values. Equal batch limits alone are not enough. The reporting run must have a valid start/final pair, a verified manifest and every key named in `baseline_keys` or `expected_parameters`. Those keys are *required*, not a subset to compare. Fewer than three matches or a missing key means no median or ratio; a zero median cannot yield a ratio. The lookback is four prior closed weeks (thirteen for day-of-month schedules), even for a midweek preview.

**Per-run controls.** For a verified manifest, each `run.controls` entry carries `value`, `bounds` and `status`. Bounds are optional per job: use an owner-approved inclusive `[minimum, maximum]`, not the sample thresholds. `below`, `within` and `above` compare a reported value with that range. `no_basis` means the value was reported but no range was approved; `not_reported` means the value is absent, not zero. A missing or unverified manifest supplies no controls.

| Control and optional configuration | What is measured |
|---|---|
| `input`, `output` → `input_range`, `output_range` | Counts reported in the manifest, not inferred from list length. |
| `warnings` → `warnings_max` | Reported warnings, compared with `[0, warnings_max]`. |
| `delete_candidates`, `applied_deletes` → corresponding `*_range` | All `delete` entries versus successful deletes in apply mode. Skipped and failed deletes are candidates, not applied effects. |
| `action_errors`, `process_errors` → corresponding `*_range` | Failed action entries versus optional explicit `counts.errors`. Never derive process errors from failed actions or add the two. |

A manifest that claims an effective write or deletion during a dry run is rejected. Jobs marked `not_deployed` are excluded without reading their partitions or manifests. A run with no final still has a technical ID for private investigation. **Do not add HTTP responses, timer slots and final outcomes into an incident total.**

For schedule changes an owner can set `effective_from` (inclusive) and `effective_until` (exclusive) as UTC timestamps, or `schedule_kind: "manual_only"` for a job without a timer. In a private ledger configuration an optional `reference` can pin **one** approved manifest using `job`, `week`, `run`, `sha256` and `count`. It applies only to its matching week and deployed job. A v2 reference also requires all the pages bound to that index. Successful manifest verification does not repair missing or denied Table evidence. Never supply these private values in chat.

**Access, content and integrity are separate checks.** A live report records the Table read status and row count (including the seal), checks the configured container's properties with `HEAD` without listing it, and records manifest reads separately from successful verification. An HTTP 200 on an empty table or on container properties does not demonstrate a single run. HTTP 403, DNS resolution failure, TLS failure and source timeout are distinct from an empty result. In the offline fixture, 12 table rows and five manifest reads yield four verified manifests; no HTTP status or Azure network test is claimed.

If a table or container reports **access denied**, check the UAMI's data role on that exact source and its network path. If starts appear without finals, check the producer before attributing a timeout. If a manifest fails verification, reconcile the original bytes with the final receipt; do not truncate the list or use unverified action counts. If only metrics are available, report those observations and the questions left unanswered. No operation changes Azure resources.
