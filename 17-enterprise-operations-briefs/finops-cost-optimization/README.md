# FinOps cost optimization

Contributed by David Wahby

A recurring cost review should not present the same reservation or rightsizing idea as a new saving every month. Design the review at two levels: portfolio-wide opportunities and the workloads that drive each change.

**Inputs.** Read approved Azure Cost Management data, Azure Advisor recommendations and existing FinOps datasets (for example, a Power BI semantic model). A Cost Management MCP connection is an option if approved; neither that connection nor semantic-model access is supplied here. Agree on the cost basis, currency, billing period and data settlement lag before comparing periods.

**Expected output.** Explain anomalies, reservation options and efficiency opportunities by workload. Use a stable key such as scope, resource and recommendation type to compare against the previous register. Mark an opportunity **new**, **changed** or **already tracked**; disappearance alone does not prove a saving was realized. Show estimated savings separately from billed results and identify mutually exclusive recommendations.

**Builder prompt**

> Design a recurring read-only FinOps review that explains portfolio cost changes and drills down to workload drivers. Compare opportunities with the prior approved register, preserve their identity between periods, and flag estimates or data gaps rather than counting them as realized savings.

**Start read-only.** Return a proposed register update; the owner decides where to retain it and how to approve changes. Without a prior register, label this run a baseline. Do not purchase commitments, resize resources or write to the source dataset.

[Build this brief](../README.md#use-in-your-own-sre-agent-environment) · [Related: case 15 - monthly Azure FinOps review](../../15-azure-finops-monthly-review/README.md) · [Case 11 - Fabric FinOps and chargeback](../../11-fabric-finops-chargeback/README.md)
