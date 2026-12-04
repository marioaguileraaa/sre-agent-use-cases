# Azure Service Health Triage

## Use Case

Azure SRE Agent is also being used to automate the operational review of Azure Service Health notifications across Iberdrola's Azure estate.

The agent reviews Service Health events such as service incidents, planned maintenance and security advisories, correlates them with Iberdrola resources, and determines which notifications actually require operational attention.

## Operating Modes

The use case supports two complementary modes:

- Scheduled operational summary: review new and active events and generate daily and weekly summaries of the events that require attention or communication.
- On-demand impact investigation: given a Service Health Tracking ID, analyze the resources reported by Microsoft, identify Iberdrola resources potentially exposed to the event, and correlate this information with Resource Health signals.

## Desired Outcome

The desired outcome is to distinguish between confirmed impact, possible impact, exposure without evidence of impact, and no relevant exposure. This reduces notification noise and allows Operations teams to focus on events that could materially affect production.

## Workflow Evolution

The workflow is progressively moving toward automatic communication and tracking, while retaining human review where required.
