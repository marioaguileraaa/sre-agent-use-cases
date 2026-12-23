# Install the use cases

[`Install.ps1`](../../Install.ps1) asks a few questions and installs one or several cases in the same Azure SRE Agent.
To automate one case, use [its own script](#deploy-a-case-with-one-command), which asks no questions.

## Install with a few questions

```powershell
git clone https://github.com/marioaguileraaa/sre-agent-use-cases
cd sre-agent-use-cases
./Install.ps1 -WhatIf   # only checks; creates nothing
./Install.ps1           # about 5 minutes, and 1 more for each extra case
```

It runs in Azure Cloud Shell (PowerShell), or in PowerShell 7 with Azure CLI 2.60 or later. If you downloaded the
repository as a ZIP on Windows, run `Get-ChildItem -Recurse | Unblock-File` in its folder first.

1. **Three questions.** Which cases, whether you already have an Azure SRE Agent, and which subscriptions the cases
   read. When there is a recommended answer, Enter accepts it. If you have an agent, write its name: the script looks
   for it in every subscription that your account sees.
2. **A form that is already filled in.** Cases, subscription, what it reads, region, resource group, agent name, tags,
   scheduled tasks and other names. Enter goes on, a number changes that line and `Q` quits.
3. **The check.** Azure checks the new agent with your permissions and its policies, and each case looks for what it
   needs. If Azure Policy refuses a name, a tag or a region, the script says which policy it is and asks only for that.
4. **The plan.** What it creates, what it reads, the roles, the scheduled tasks and the cost. Nothing is created until
   you type `YES`.

`-WhatIf` ends after the plan and creates nothing. **READY** gives you one line that repeats your answers on the day of
the installation. **NOT READY YET** says what is missing and who can solve it.

It is safe to run again: it adds cases to the agent, updates the ones that it already has and repeats nothing. An agent
that you already have keeps its settings. It gets only the cases, and its identity gets the access to read.

Before you start:

- **You need** Owner on the subscriptions, or Contributor and Role Based Access Control Administrator. On an agent that
  you already have, you need SRE Agent Administrator.
- **Cases 01 and 13 need permissions of Microsoft Graph.** Only a Global Administrator or a Privileged Role
  Administrator can give them. If that is not you, the cases are installed and, at the end, you get what to send them.
- **Cases 02, 05, 06, 09 and 10 read one subscription.** If you choose several, the form says which one they read, and
  you can change it.
- **To read a whole management group**, use the script of the case, with `-ManagementGroupId`.
- **Case 16 asks for your Function App by its name.** To review a Web App too, use its own script.
- **Cases 08 and 11 have their own installer**, in the guides of
  [Databricks](../../08-databricks-dependency-configuration-review/README.md#deploy-everything-with-one-command-iac) and
  [Fabric](../../11-fabric-finops-chargeback/README.md#deploy-everything-with-one-command-iac).
- It works in the tenant where you are signed in. For another one, run `az login --tenant <tenant ID>` first.

### Answer with parameters

The parameters answer the questions and fill in the form. The form, the plan and the `YES` stay.

```powershell
./Install.ps1 -Cases 1,15 -ExistingAgent sre-platform
./Install.ps1 -Cases 15 -Location westeurope -ResourceGroup rg-sre-prod -Tags @{ CostCenter = 'CC-1234' }
```

| Parameter | Meaning |
|---|---|
| `-Cases 1,15` | The numbers of the cases. |
| `-ExistingAgent` | The name of an agent that you already have. If two have the same name, add `-ResourceGroup`. |
| `-Subscription` | Where a new agent is created: a name or an ID. Default: the current `az` subscription. |
| `-ReadSubscriptions a,b` | The subscriptions that the cases read: names, IDs or `all`. The cases that read one take the first. |
| `-Location`, `-ResourceGroup`, `-AgentName` | For a new agent. Default: `swedencentral`, `rg-sre-agent` and `sre-agent`. |
| `-IdentityName`, `-WorkspaceName`, `-AppInsightsName` | Other names for the managed identity, Log Analytics and Application Insights. Default: they come from the agent name. With `-ExistingAgent`, `-IdentityName` says which identity reads the data when the agent has several. |
| `-Tags @{ Name = 'Value' }` | Tags for a new agent and its resource group. They are added to the ones of the form; an empty value removes a tag. |
| `-FunctionApp` | For case 16, the name of the Function App. If it is not linked to its Application Insights, add that name too: `func-shop,appi-shop`. |
| `-SkipScheduledTask` | No scheduled tasks. |
| `-Language es` | Everything that the installer writes, in Spanish. The messages of Azure and of each case stay in English. |
| `-WhatIf` | Only checks. |

A new agent gets the tag `installed-by=sre-agent-use-cases`. With it, the next run proposes that agent.

### Adapt it to your organization

`customer.json`, next to `Install.ps1`, changes what the form proposes. It is optional, every key is optional, and Git
ignores it. Start from the [example](install/customer.example.json):

```powershell
Copy-Item shared/iac/install/customer.example.json customer.json
```

| Key | Meaning |
|---|---|
| `name` | Your organization. It is shown at the top, and in the header of the report of case 15. |
| `language` | `en` or `es`. |
| `cases` | The cases that Enter accepts, for example `[5, 15]`. |
| `location`, `resourceGroup`, `agentName` | The region, the resource group and the name of a new agent. |
| `identityName`, `workspaceName`, `appInsightsName` | Other names for the managed identity, Log Analytics and Application Insights. |
| `tags` | Tags for a new agent and its resource group, for example `{ "CostCenter": "CC-1234" }`. |

## Deploy a case with one command

Every case folder with an `iac/` folder also has a script that asks no questions, for automation:

```powershell
cd sre-agent-use-cases/<case folder>
./iac/deploy.ps1 -Location swedencentral -WhatIf   # the plan; changes nothing
./iac/deploy.ps1 -Location swedencentral           # about 5 minutes
```

It runs in Azure Cloud Shell (PowerShell) or in PowerShell 7 with Azure CLI 2.60 or later, signed in with `az login`
as a user of the tenant. Cases 08 and 11 have their own `iac/` scripts and take only the sign-in checks from this folder;
the other cases use its engine. `Install.ps1` creates the agent once and then runs this script for each case.

### What it does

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
that can use the selected subscription. The deployment then goes on with that subscription and that account.

`Install.ps1` asks for it at the beginning, also with `-WhatIf`, because READY means that the installation can finish.
In the script of each case, `-WhatIf` does not need the agent API and never asks you to sign in.

Some organizations block sign-in with a code (device code flow) in Conditional Access, as
[Microsoft recommends](https://learn.microsoft.com/entra/identity/conditional-access/policy-block-authentication-flows).
If yours does, press Ctrl+C and run the script from PowerShell 7 on your computer, after `az login`.

The sign-in that comes with Cloud Shell can read Microsoft Graph, but it cannot grant permissions: Microsoft Entra ID
answers `Authorization_RequestDenied` (403). So the scripts that only grant permissions, in cases 11 and 13, ask for the
same sign-in with a code before the first one, and only when something is missing.

## Parameters

These are the parameters of `iac/deploy.ps1`. `Install.ps1` has [its own](#answer-with-parameters).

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
| `installer` | Optional. What the plan of `Install.ps1` has to say because only the case's own scripts know it: `roles` and `graphAppRoles` that they grant, and `maxSubscriptions`. It does not change the deployment. |

Values: `{tenantId}`, `{subscriptionId}` (the first reviewed subscription), `{subscriptionIds}`, `{managementGroupId}`,
`{agentSubscriptionId}`, `{identityClientId}`, `{identityPrincipalId}`, `{identityName}`, `{identityResourceGroup}`,
`{identityResourceId}`, `{timeZone}`, `{location}`, `{agentName}`, `{resourceGroup}`, `{userObjectId}`, `{userUpn}`, and any
key a case's `deploy.ps1` passes in `-Values`.

A case's `iac/deploy.ps1` imports [`SreAgentCase.psm1`](SreAgentCase.psm1) and calls `Invoke-SreCaseDeployment`. It can
add its own parameters and pass them in `-Values`, and it can pass `-Hooks` script blocks: `Validate` (before
anything is created, also with `-WhatIf`), `BeforeGrantScript`, `ConfigureCode` (receives the context, the tool name
and the code; returns the code) and `AfterUpload`. The context's `Case` is the loaded `case.json`: a hook can set
values there, such as `firstPrompt` or `removeNotes`, or `Vars` for its own `{values}`.

A new case appears in `Install.ps1` by itself when its folder starts with its number and has `iac/case.json` and
`iac/deploy.ps1`. Its name in Spanish goes in [`install/texts/es.json`](install/texts/es.json).

Several cases can share one agent: deploy the first one, then add the others with `-ExistingAgentId`. Running a
second case with the same `-ResourceGroup` and `-AgentName` also works; the agent keeps the outbound hosts it already
allows and the feature flags the service set on it (`experimentalSettings`).

The agent definition is adapted from [microsoft/sre-agent](https://github.com/microsoft/sre-agent)
(`sreagent-templates/bicep/agent-core.bicep`, MIT License). The tool, skill, subagent and task are uploaded through the
agent API rather than Bicep: the tools are 50 to 600 KB, more than Bicep can load from a file.

## Tests

Six offline checks, from the root of the repository. They need no sign-in and create nothing.

| Command | What it checks |
|---|---|
| `pwsh -NoProfile -File shared/iac/tests/test-install.ps1` | `Install.ps1` with a simulated Azure: the questions, the form, several cases, an agent that exists, what Azure Policy refuses and `-WhatIf`. |
| `pwsh -NoProfile -File shared/iac/tests/test-deploy-unchanged.ps1` | Every `iac/deploy.ps1` makes the same calls and writes the same as before. After a change on purpose, `-Update` writes the record again. |
| `pwsh -NoProfile -File shared/iac/tests/test-cloud-shell-sign-in.ps1` | The sign-in of every `iac/deploy.ps1`. |
| `pwsh -NoProfile -File shared/iac/tests/test-graph-grants.ps1` | In Cloud Shell, the scripts of cases 11 and 13 that grant Microsoft Graph permissions ask for a sign-in with a code, and only when something is missing. |
| `pwsh -NoProfile -File shared/iac/tests/test-fabric-access.ps1` | The script of case 11 that gives the agent its access to Fabric. It tells a missing Fabric license from a missing role, changes a tenant setting only for the group of the agent, and never says OK when the agent has no access or the setting is open to everybody. |
| `pwsh -NoProfile -File shared/iac/tests/test-no-progress-bar.ps1` | No script draws the progress bar that makes Cloud Shell slow. |
