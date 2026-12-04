# Workload Resiliency and Reliability

## Use Case

A further evolution under evaluation is using SRE Agent to perform workload resiliency assessments using Iberdrola-specific operational knowledge and standards.

## Assessment Scope

Rather than limiting the analysis to whether individual Azure resources follow generic best practices, the objective is to reason about workload resiliency in the context of Iberdrola's architecture and operational requirements.

## Potential Scenarios

- Validating Availability Zone resilience.
- Identifying configuration gaps.
- Correlating resiliency recommendations with Infrastructure as Code.
- Eventually incorporating resiliency checks into Terraform and GitHub Actions workflows.

## Long-Term Goal

This would extend SRE Agent from incident management into continuous reliability engineering: detect risk, understand impact, recommend remediation and continuously verify that workloads remain compliant with Iberdrola's resiliency objectives.
