# IB SRE Agent Use Cases

## Purpose

This folder collects operational use-case descriptions to help SRE teams design Azure SRE Agent workflows for incident investigation, service health, proactive infrastructure operations and cost optimization.

The documents describe the intended scenarios, integrations and expected outcomes. They are starting points for implementation, not ready-to-deploy tools or completed artefacts.

## Use Cases

| Use case | Purpose |
|---|---|
| [Automated Root Cause Analysis (RCA)](./RCA/README.md) | Investigate incidents originating in ServiceNow by correlating Azure telemetry with GitHub operational knowledge, infrastructure definitions and deployment information. |
| [Azure Service Health Triage](./Service-Health-Triage/README.md) | Review Service Health notifications, assess potential resource exposure and distinguish confirmed impact from possible impact or no relevant exposure. |
| [Proactive Resource Health](./Proactive-Resource-Health/README.md) | Combine Resource Health, Resource Graph and Azure Monitor signals to identify infrastructure risks and recommend operational responses. |
| [FinOps Cost Optimization](./FINOPS-Cost-Optimization/README.md) | Support recurring tenant- and platform-level cost analysis, with recommendations tracked over time to avoid duplication. |

## Use in Your Own SRE Agent Environment

**You must use and adapt this content in your own Azure SRE Agent environment, with the [SRE use-case builder](../case_0_v3/README.md), to create the implementation artefacts.** Copying these descriptions alone does not configure integrations, grant permissions or deploy a working scenario.

1. **Prepare your environment.** Have an existing Azure SRE Agent and follow the builder guide to install and configure the SRE use-case builder.
2. **Choose a scenario.** Use the linked description as input, specifying your approved resource scope, data sources, expected outputs and execution cadence.
3. **Generate the artefacts.** Invoke `/agent sre-usecase-builder` in your SRE Agent chat. Use it to generate the supported Python tool, skill, subagent instructions and scheduled-task definition for your scenario.
4. **Adapt and review.** Configure environment-specific inputs and connections privately. Confirm the required permissions with an authorized administrator and use least-privilege access. External integrations and persistent recommendation tracking must be designed and validated explicitly; they are not provided by these descriptions.
5. **Create and validate in Builder.** Follow the generated setup instructions to create the artefacts in your own environment. Run the tests and verify access to the actual data sources, evidence quality and expected outputs before enabling recurring execution.

Start with read-only investigation and recommendations. Remediation, incident updates and automatic communications require separate review and approval. Keep credentials, tenant-specific configuration and operational reports out of this repository.