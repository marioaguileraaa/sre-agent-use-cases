# Proactive Resource Health

## Use Case

Service Health scenario toward proactive infrastructure operations by combining Azure Resource Health, Azure Resource Graph and Azure Monitor signals with SRE Agent.

## Key Scenario

A key scenario is identifying Azure infrastructure degradation and failure-prediction events affecting virtual machines before they result in an outage. The agent can analyze the affected resources, determine whether the notification requires action, and recommend the appropriate operational response.

## Operational Response

For example, depending on the characteristics of a VM degradation event, the response could be to monitor an Azure Live Migration or schedule a VM redeployment during an appropriate maintenance window.

## Long-Term Goal

The long-term goal is to move SRE Agent from reactive incident analysis toward proactive identification and mitigation of infrastructure risks.
