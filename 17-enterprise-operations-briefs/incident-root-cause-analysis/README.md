# Incident root cause analysis (RCA)

Contributed by David Wahby

A ServiceNow ticket describes a symptom; a deployment record describes a change. Neither, on its own, explains why a workload failed. This brief asks for a timestamped investigation that helps the incident owner decide what to check next.

**Inputs.** Start with an approved incident extract, its UTC window, affected service and resource scope. Correlate Azure Monitor signals with approved GitHub runbooks, Terraform definitions and GitHub Actions deployment records. If several domains are involved, route questions to read-only specialists for areas such as Kubernetes, AI, data or landing zones. Mark the incident or deployment source unavailable if it cannot be read.

**Expected output.** A timeline, affected scope, leading hypothesis and confidence with a reason; link the evidence that supports **and** contradicts it. Name the next diagnostic check, proposed remediation and responsible role. A nearby commit is not proof it was deployed or caused the incident. If no explanation fits, say that the cause is undetermined.

**Builder prompt**

> Design a read-only investigation for an approved ServiceNow incident. Compare the incident window with Azure telemetry and deployment evidence, rank the plausible explanations, and return the evidence and next check an incident owner needs to distinguish them.

**Start read-only.** Use an approved ticket export if a read-only integration is unavailable. Do not edit or close tickets, run remediation, roll back deployments or copy ticket contents into the public guide.

[Build this brief](../README.md#use-in-your-own-sre-agent-environment) · [Related: case 10 - operations incidents and anomalies digest](../../10-operations-incidents-anomalies-digest/README.md)
