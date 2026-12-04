# Proactive resource health

Contributed by David Wahby

A VM degradation or predicted hardware failure can require attention before an outage. The useful decision is whether to observe a platform-managed recovery or ask the owner to prepare a change.

**Inputs.** Combine Azure Resource Health events, Azure Resource Graph inventory and Azure Monitor metrics for the approved VMs. Keep timestamps, the platform's stated action, current VM state and available workload signals together. A prediction is not a confirmed failure; an unreadable metric is not a healthy measurement.

**Expected output.** A short queue of VMs to **monitor**, **investigate** or **refer for a maintenance decision**, with evidence and the condition for changing that recommendation. For example, monitor live migration if the platform reports it is in progress; if degradation persists, ask the owner to assess a redeployment in an approved window. Record uncertainty when the platform event and workload signals disagree.

**Builder prompt**

> Design a read-only review of VM degradation and failure-prediction events. Match Resource Health events to inventory and workload signals, then explain which VMs to monitor and which need an owner to consider intervention.

**Start read-only.** Do not restart, redeploy or migrate a VM, change alerts or schedule maintenance. The owner checks workload dependencies and approves any change.

[Build this brief](../README.md#use-in-your-own-sre-agent-environment) · [Related: case 03 - infrastructure operations health](../../03-infrastructure-operations-health/README.md)
