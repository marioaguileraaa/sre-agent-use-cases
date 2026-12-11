# Case 17 - Enterprise operations scenario briefs

Contributed by David Wahby

These are **five briefs for the [SRE use-case builder (case 0 v3)](../case_0_v3/README.md)**. Choose the decision you need to make, then adapt the prompt in that brief. This collection contains no deployed agents, tools, reports or run evidence.

| Choose a brief | Decision it helps an operator make |
|---|---|
| [Incident root cause analysis (RCA)](incident-root-cause-analysis/README.md) | Which explanation best fits the incident, and what evidence would confirm or rule it out? |
| [Azure Service Health triage](service-health-triage/README.md) | Does a Microsoft notification describe confirmed impact, potential exposure or neither? |
| [Proactive resource health](proactive-resource-health/README.md) | Should the VM owner monitor a platform recovery or plan an intervention? |
| [FinOps cost optimization](finops-cost-optimization/README.md) | Which opportunities are new or changed since the last review, and who should evaluate them? |
| [Workload resilience and reliability](workload-resilience/README.md) | Which dependency could prevent the workload from meeting its recovery objective? |

## Use in Your Own SRE Agent Environment

No Azure SRE Agent yet? One PowerShell command creates one with the builder installed: see the builder's [one-command deployment](../case_0_v3/README.md#deploy-everything-with-one-command-iac).

1. Prepare an existing Azure SRE Agent and follow the [builder setup guide](../case_0_v3/README.md). Agree the resource scope, evidence window, audience and cadence with the workload owner.
2. Open a **New chat** in the SRE Agent portal, type `/agent` and pick **sre-usecase-builder**. Skills are listed as slash commands too, so typing `/sre-usecase-builder` straight away offers the skill of the same name, not the specialist: type `/agent` first. Paste the **Builder prompt** from one brief and identify the approved data sources privately. Generate the implementation artifacts with the builder; the Markdown alone does not configure or deploy anything.
3. Review the generated Python tool, skill, subagent instructions and scheduled-task definition. Check the [supported source types](../case_0_v3/README.md#what-it-can-build): an external connector, access to a semantic model or a persistent tracking register needs its own design and authorization. If a source is unavailable, name the gap instead of substituting a result.
4. Start read-only. Check the generated behavior with a known example **and** an unavailable source before enabling a schedule. Keep credentials, environment identifiers, incident contents and operational reports private. A person approves remediation, ticket changes, purchases and outbound communications.

[Back to the catalog](../README.md#use-cases)
