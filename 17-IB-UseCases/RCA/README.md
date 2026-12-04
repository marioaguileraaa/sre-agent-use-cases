# Automated Root Cause Analysis (RCA)

## Use Case

The primary use case is the automated investigation of Azure incidents originating in ServiceNow. When an incident is identified for investigation, Azure SRE Agent analyzes the affected Azure resources and correlates the available telemetry with operational knowledge, infrastructure definitions, deployment information and documentation stored in GitHub.

## Architecture

The implementation has evolved toward a multi-agent architecture, with specialized subagents for different platform domains such as Open Platform, AI Platform, Kubernetes, Tailored platforms, Data Platform and Landing Zone. The agents use read-only access to Azure subscriptions together with GitHub repositories, Terraform Infrastructure as Code, GitHub Actions deployment information, Azure CLI and an RCA-specific knowledge base.

## Expected Output

The expected output is not simply an incident summary, but a structured diagnosis containing:

- A probable root cause with an appropriate level of confidence.
- The technical evidence supporting that conclusion.
- A recommended remediation or next action.

## Goal

The goal is to reduce the time engineers spend collecting and correlating evidence and progressively improve Mean Time to Resolution (MTTR), while maintaining human control over changes and incident lifecycle decisions.
