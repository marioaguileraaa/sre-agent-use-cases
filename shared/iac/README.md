# Shared one-command deployment (IaC)

Every case folder with an `iac/` folder deploys with one command:

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases/<case folder>
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral           # about 5 minutes
```

It runs in Azure Cloud Shell (PowerShell) or in PowerShell 7 with Azure CLI 2.60 or later, signed in with `az login`
as a user of the tenant. Cases 08 and 11 have their own `iac/` scripts and take only the sign-in checks from this folder;
the other cases use its engine.

## What it does

1. **Checks** your sign-in and your access to the agent API, that Azure SRE Agent is available in `-Location`, and the
   case's files: every constant it fills, the subagent instructions and the task prompts are read before anything is
   created.
2. **Deploys [`agent.bicep`](agent.bicep)**: a resource group with Log Analytics, Application Insights, a
   user-assigned managed identity and the Azure SRE Agent (outbound access in **Limited** mode, with the hosts the
   case's tool needs added), and **SRE Agent Administrator** on the agent for you. With `-ExistingAgentId` it skips
   this step and uses the agent you already have.
3. **Grants the read-only access** the case needs to the agent identity: Azure roles on the subscriptions (or the
   management group), Microsoft Graph application permissions when the case reads Entra ID, and the case's own
   grant script when it has one.
4. **Uploads the case** through the agent API: the Python tool (with your tenant, subscription and the identity's
   client ID written into its constants), the skill, the subagent and the scheduled task. It reads each one back.
5. **Prints** the agent link, the first prompt to try and the commands that remove everything.

It is safe to run again: each step creates what is missing and updates the rest.

## Azure Cloud Shell

Cloud Shell already has PowerShell 7, Azure CLI, Python and Git, and Azure CLI installs Bicep by itself. You are signed
in when it opens, but that sign-in only gets tokens for a fixed list of services, and the agent API is not one of them:
`Audience https://azuresre.ai is not a supported MSI token audience`
([open issue](https://github.com/Azure/CloudShell/issues/655)). The script checks this before it creates anything and, if
access is missing, runs `az login --use-device-code`: open the page it shows, enter the code and sign in with an account
that can use the selected subscription. The deployment then goes on with that subscription and that account. `-WhatIf` does
not need the agent API and never asks you to sign in.

Some organizations block sign-in with a code (device code flow) in Conditional Access, as
[Microsoft recommends](https://learn.microsoft.com/entra/identity/conditional-access/policy-block-authentication-flows).
If yours does, press Ctrl+C and run the script from PowerShell 7 on your computer, after `az login`.

## Parameters

| Parameter | Meaning |
|---|---|
| `-Location` | **Required.** Region of the agent. The script stops with the list of regions if the agent is not available there. |
| `-ResourceGroup`, `-AgentName` | Defaults are in the case's `iac/case.json`. |
| `-SubscriptionIds a,b` | Subscriptions the case reviews: the identity gets its roles there and the tool is configured for them. Default: the current `az` subscription. Some cases review one subscription. |
| `-ManagementGroupId` | Roles at the management group, inherited by its subscriptions (cases that review several subscriptions). |
| `-ExistingAgentId` | Add the case to an agent you already have (its resource ID). Nothing is created in Azure; the case uses the agent's user-assigned identity. If the agent's outbound access is Limited, the script lists the hosts to add. |
| `-IdentityClientId` | With `-ExistingAgentId`, the client ID of the identity to use when the agent has more than one. |
| `-ModelProvider` | Default `OpenAI`. |
| `-SkipGrant` | Azure and the agent only. The script prints the grant commands for someone with the rights. |
| `-SkipScheduledTask` | Do not create the case's scheduled task. |
| `-WhatIf` | Shows the plan and the Azure changes (`az deployment sub what-if`) and changes nothing. |

**You need** Owner, User Access Administrator or Role Based Access Control Administrator where the roles are assigned.
Microsoft Graph application permissions need a Global Administrator or Privileged Role Administrator; without one, the
script deploys the rest and prints what is missing.

Some organizations limit Microsoft Graph in Azure CLI. If Graph does not answer, the script takes your user from your
Azure sign-in and goes on; the cases that need permissions in Microsoft Graph, or a grant script that uses it, say what
is missing.

After it finishes, wait about **15 minutes**: a new agent prepares its Python environment and the permissions
propagate. The cases that do not need that environment tell you to ask at once. Then open **New chat**, type `/agent`, pick the case's subagent and send the prompt the script prints.

## `iac/case.json`

| Key | Meaning |
|---|---|
| `title` | Name of the case, shown in the output. |
| `resourceGroup`, `agentName` | Defaults for `-ResourceGroup` and `-AgentName` (3 to 40 lowercase letters, digits or hyphens). |
| `maxSubscriptions` | Optional. `1` when the tool reviews one subscription. |
| `extraAllowedHosts` | Hosts the tool calls that are not in the agent's default outbound list ([`agent-resources.bicep`](agent-resources.bicep)). |
| `roles` | Azure roles for the identity on every scope (names or role definition IDs). |
| `graphAppRoles` | Microsoft Graph application permissions for the identity, for example `Application.Read.All`. |
| `grantScript` | Optional `{ "file": "grant-x.ps1", "args": { "Name": "{identityClientId}", "Switch": true } }`: the case's own grant script, run from the case folder. |
| `constants` | `{ "name": "SUBSCRIPTION_ID", "value": "{subscriptionId}" }` entries. The script writes the value into every tool file that assigns the constant once at the start of a line (indented inside a function too). `"type": "list"` writes a Python list; `"optional": true` skips it when the value is empty or the files do not assign it. |
| `tools` | `name` (36 characters at most), `file`, `timeoutSeconds`, `description`, and `parameters`: `"main"` reads the inputs from `def main(...)` (descriptions from `schema` when given), or an explicit list. |
| `skills` | `name`, `file` (the `SKILL.md`), the `tools` it may use and an optional `description` (otherwise the one in the file's front matter; a file without front matter gets one with its name and description). |
| `agents` | `name`, `instructions` (`{ "file": ..., "heading": ... }` takes the first text code block under that heading; without `heading`, the whole file), `tools`, `skills`, `handoffDescription`, `allowParallelToolCalls`, and an optional `platformTools`: built-in tools of Azure SRE Agent for that subagent, such as `SaveReport` ([reports in the portal](../live-report)). If the agent does not have them, the subagent is saved without them. |
| `tasks` | `name`, `agent`, `cronExpression` (UTC), `description`, `prompt` (text, or `{ "file", "heading" }`) and `agentMode` (`Autonomous` by default). Each run of a task created this way opens a new chat thread. |
| `firstPrompt` | The prompt the script suggests at the end. |
| `answersAtOnce` | Optional. `true` when the tools work without the Python packages that a new agent takes about 5 minutes to prepare: the script does not ask to wait for them. |
| `removeNotes` | Extra clean-up lines printed with the removal commands. |

Values: `{tenantId}`, `{subscriptionId}` (the first reviewed subscription), `{subscriptionIds}`, `{managementGroupId}`,
`{agentSubscriptionId}`, `{identityClientId}`, `{identityPrincipalId}`, `{identityName}`, `{identityResourceGroup}`,
`{identityResourceId}`, `{timeZone}`, `{location}`, `{agentName}`, `{resourceGroup}`, `{userObjectId}`, `{userUpn}`, and any
key a case's `deploy.ps1` passes in `-Values`.

A case's `iac/deploy.ps1` imports [`SreAgentCase.psm1`](SreAgentCase.psm1) and calls `Invoke-SreCaseDeployment`. It can
add its own parameters and pass them in `-Values`, and it can pass `-Hooks` script blocks: `Validate` (before
anything is created, also with `-WhatIf`), `BeforeGrantScript`, `ConfigureCode` (receives the context, the tool name
and the code; returns the code) and `AfterUpload`. The context's `Case` is the loaded `case.json`: a hook can set
values there, such as `firstPrompt` or `removeNotes`, or `Vars` for its own `{values}`.

Several cases can share one agent: deploy the first one, then add the others with `-ExistingAgentId`. Running a
second case with the same `-ResourceGroup` and `-AgentName` also works; the agent keeps the outbound hosts it already
allows and the feature flags the service set on it (`experimentalSettings`).

The agent definition is adapted from [microsoft/sre-agent](https://github.com/microsoft/sre-agent)
(`sreagent-templates/bicep/agent-core.bicep`, MIT License). The tool, skill, subagent and task are uploaded through the
agent API rather than Bicep: the tools are 50 to 600 KB, more than Bicep can load from a file.

Two offline checks, from the root of the repository. The sign-in of every `iac/deploy.ps1`:
`pwsh -NoProfile -File shared/iac/tests/test-cloud-shell-sign-in.ps1`. And that no script draws the progress bar that makes
Cloud Shell slow: `pwsh -NoProfile -File shared/iac/tests/test-no-progress-bar.ps1`.
