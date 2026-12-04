# Azure Service Health triage

Contributed by David Wahby

An advisory that names a region is a reason to check exposure, not proof of an outage. Design two entry points: a daily or weekly summary of relevant events and updates, and an on-demand investigation of one Service Health tracking ID.

**Inputs.** Use approved Service Health incidents, planned maintenance and advisories, including their update times and published resource associations. Compare service, region and time with the in-scope inventory. Look for independent Resource Health or workload telemetry covering the same period.

**Expected output.** For each event, give the tracking ID, UTC window, affected scope, evidence and next action. Distinguish **confirmed impact** (corroborating workload evidence), **possible impact** (a matching degradation, attribution unresolved), **exposure only** (a scope match without observed degradation), and **no relevant exposure found** in the checked scope. If scope or telemetry cannot be checked, say **unknown**. A repeated update is not a new incident.

**Builder prompt**

> Design a read-only Service Health triage for scheduled summaries and lookup by tracking ID. Show which notifications need attention, why the resources might be exposed, and whether independent evidence confirms impact or leaves it unknown.

**Start read-only.** Draft a communication for human review if warranted. Do not send notifications, open tickets or make resource changes automatically.

[Build this brief](../README.md#use-in-your-own-sre-agent-environment) · [Related: case 05 - Service Health events review](../../05-service-health-events-review/README.md)
