---
name: interpret-weekly-app-evidence
description: Interpret weekly platform metrics and durable execution receipts for Azure Functions and a Web App without Application Insights.
tools:
  - weekly-app-reliability
---

# Interpret the weekly reliability review

Use only `weekly-app-reliability` and the operator's build-time scope. Use `{"operation":"report"}` for the last closed UTC week. `{"operation":"preflight"}` reads coverage without writing files. `{"operation":"preview"}` is for an explicitly requested provisional view of the open week, never the scheduled task. `{"operation":"self_test"}` is an offline demonstration; label it synthetic. Do not replace an unavailable live source with demo data.

Use `{"operation":"execution_metrics"}` when asked specifically for current-week Function App execution counters. It reads only metric definitions and count series for the configured Function Apps. It does not read the Web App, HTTP metrics, storage or application telemetry. Report the classic series or the Flex on-demand and always-ready series **separately**, with the observed window and gaps. Do not add them, infer unique invocations, or describe a missing, unsupported or denied series as zero. A platform count cannot establish a cancelled or timed-out run.

Start with the UTC window and the observed source. Distinguish an HTTP response from a job outcome, and a scheduled slot from a start receipt. Count cancellations and timeouts from explicit final receipts. State duration only for valid pairs. A missing final means unknown, not timed out. A sealed partition with a slot but no start receipt is not independent proof of a missed firing. Retries and manual runs are separate from distinct scheduled slots.

Use only verified manifests for action counts, parameters, input/output counts, versions and passive dependency timings. A failed digest or count check invalidates those details, not the existence of an explicit final receipt. Do not turn a caller-observed timeout into a dependency outage or actively probe the dependency. If the ledger is absent or unreadable, preserve the available platform evidence and explain what remains unknown.

For a segmented action list, a readable index is not evidence that the full list verified. Use the verified page count and index digest only after every page, hash, count and sequence was checked. On a missing, corrupt or over-budget page, give the status and the independently observed final outcome, not partial action totals or controls. Never export action references or pages, follow a caller-supplied path, or delete or shorten evidence.

For duration comparisons, use the tool's baseline and sample count. Do not form your own group by batch limit alone. All safe parameter keys and values must match within the same job, mode and trigger; fewer than three verified successful comparisons or a missing required key gives no baseline. For controls, quote the value, inclusive range and status. Separate proposed from applied deletions and failed actions from process-reported errors. `no_basis` is a measurement without an approved range; `not_reported` is not a measurement.

Return the actual HTML and JSON, using the tool's returned links when available. Start with the finding that most needs a human decision, its evidence, and one specific next check. Use English by default. Never grant access, change app settings, write receipts, replay a job, restart an app or enable monitoring.
