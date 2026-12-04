# Workload resilience and reliability

Contributed by David Wahby

A zone-redundant resource does not make an application zone-resilient if a critical dependency still runs in one zone. Start with one workload, its recovery objectives and the dependencies it needs to serve a request.

**Inputs.** Obtain the approved architecture and operating standards, recovery time and recovery point objectives, observed Azure configuration, and the Terraform or other infrastructure-as-code revision to compare. Include existing recovery-test evidence when available. A repository declaration shows intent; it does not prove that revision is deployed.

**Expected output.** Map each critical dependency to the objective it supports. Identify zone exposure, configuration gaps and differences between declared and observed state. For each gap give the evidence, likely effect on the workload, a suggested verification step and an owner. Distinguish a design risk from a recovery failure demonstrated by a test.

**Builder prompt**

> Design a read-only resilience assessment for one workload. Compare its recovery objectives and zone dependencies with the observed configuration and approved infrastructure code, then identify the gaps a platform owner should verify first.

**Start read-only.** Propose checks that an owner could later add to Terraform or GitHub Actions. Do not edit a pipeline, apply infrastructure changes or initiate a failover drill.

[Build this brief](../README.md#use-in-your-own-sre-agent-environment) · [Related: case 04 - AKS Well-Architected review](../../04-aks-well-architected-review/README.md) · [Case 12 - SQL Managed Instance maintenance resilience](../../12-sqlmi-maintenance-resilience/README.md)
