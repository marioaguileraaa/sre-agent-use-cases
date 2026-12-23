#Requires -Version 7.0
# Offline check of Install.ps1: the questions, the form, several cases, an agent that exists, what Azure Policy refuses, -WhatIf, Azure
# Cloud Shell and customer.json. The real installer and the real scripts of the cases run with a simulated Azure (azure-mock.ps1).
#
#   pwsh -NoProfile -File shared/iac/tests/test-install.ps1
[CmdletBinding()]
param()

. "$PSScriptRoot/azure-mock.ps1"
$writes = '^> (az (deployment sub create|provider register|role assignment create)|PUT |PATCH |DELETE |POST (?!\S+Microsoft[.]ResourceGraph))'

function Invoke-Installer([hashtable] $With = @{}, [string[]] $Answers = @()) {
    # Leaves in $Shown everything on the screen, with the questions and the answers.
    foreach ($list in 'Log', 'Prompts', 'Answers', 'Roles', 'Deployments') { $Azure[$list].Clear() }
    foreach ($answer in $Answers) { $Azure.Answers.Enqueue($answer) }
    $before = $Azure.Current
    $global:Shown = (& (Join-Path $copy 'Install.ps1') @With *>&1 | ForEach-Object { "$_" }) -join "`n"
    $script:Exit = $LASTEXITCODE
    Assert-True (-not $Azure.Answers.Count) "it did not ask everything: $($Azure.Answers.Count) answers left"
    Assert-True ($Azure.Current -eq $before -or $env:ACC_CLOUD) 'the subscription of Azure CLI must be the one of before'
}
function Assert-Shown([string[]] $Texts) {
    # A long line goes on in the next one, so the spaces do not count.
    $flat = $Shown -replace '\s+', ' '
    foreach ($text in $Texts) { Assert-True ($flat.Contains(($text -replace '\s+', ' '))) "missing on the screen: $text" }
}
function Assert-Hidden([string[]] $Texts) { foreach ($text in $Texts) { Assert-True (-not $Shown.Contains($text)) "it must not be on the screen: $text" } }
function Assert-ReadOnly { $wrote = @($Azure.Log -match $writes); Assert-True (-not $wrote) "it wrote in Azure: $($wrote[0])" }
function Get-Count([string] $Pattern) { @($Azure.Log -match $Pattern).Count }
function Get-Code([string] $Tool, [string] $Agent = 'sre-agent') { ($Azure.Items["https://$Agent.azuresre.invalid/api/v2/extendedAgent/tools/$Tool"] | ConvertFrom-Json).properties.functionCode }
function Get-Plan { [regex]::Match($Shown, '(?s)\n(The plan\n.+?)\n\s*\n(   Type YES|\nREADY|READY)').Groups[1].Value.Trim() }
function Invoke-Line([string] $Expected) {
    # Runs the line that -WhatIf gave, as a person would: only Enter and YES are left, and the plan is the same.
    Assert-True ($Exit -eq 0) 'READY must end with 0'
    $line = ($Shown.Trim() -split "`n")[-1].Trim()
    Assert-True ($line -ceq $Expected) "another line for the day: $line"
    $plan = Get-Plan
    Push-Location $copy
    try {
        foreach ($list in 'Log', 'Prompts', 'Roles', 'Deployments') { $Azure[$list].Clear() }
        foreach ($answer in '', 'YES') { $Azure.Answers.Enqueue($answer) }
        $global:Shown = (& ([scriptblock]::Create("$line *>&1")) | ForEach-Object { "$_" }) -join "`n"
    } finally { Pop-Location }
    Assert-True ($Azure.Prompts.Count -eq 2 -and -not $Azure.Answers.Count) "only Enter and YES must be left, and it asked $($Azure.Prompts.Count) times"
    Assert-True ((Get-Plan) -ceq $plan) "the line gives another plan than:`n$plan"
    Assert-Shown 'Done.'
}

$check = @{ WhatIf = $true }
try {
    # ---------- the usual way: three questions, the form and one YES
    Invoke-Installer @{} '1,15', '', '', '', 'YES'
    Assert-Shown 'Your account sees 3 subscriptions and 0 SRE agents.', 'Which use cases do you want?', '01 Microsoft Entra credential expiration audit (an administrator of Microsoft Entra ID has to approve it)', '15 Monthly Azure FinOps review',
        'Cases 08, 11 have their own installer.', 'tree/main/11-fabric-finops-chargeback', 'Do you already have an Azure SRE Agent?', 'Which subscriptions should it read?', '3 Contoso-Prod (the agent is here)', 'or all [Contoso-Prod]:',
        '1 Cases 01 Microsoft Entra', '2 Subscription Contoso-Prod', '3 It will read only Contoso-Prod', '4 Region Sweden Central', '5 Resource group rg-sre-agent (new)', '6 Agent name sre-agent (new)', '7 Tags installed-by=sre-agent-use-cases',
        '8 Scheduled tasks 2, on', '9 Other names automatic', '! Case 01 needs these permissions of Microsoft Graph: Application.Read.All. Only a Global Administrator or a Privileged Role Administrator can give them.',
        'Create The agent sre-agent in rg-sre-agent (Contoso-Prod, Sweden Central)', 'Roles Reader, for the identity of the agent', 'Approval Case 01: Microsoft Graph Application.Read.All', '01: day 1 of each month at 09:00 UTC', 'A fixed charge while the agent exists',
        'Done. 2 cases are in the agent sre-agent.', "https://sre.azure.com/agents/subscriptions/$prod/resourceGroups/rg-sre-agent/providers/Microsoft.App/agents/sre-agent", 'In about 15 minutes', '15 finops-reviewer: Run the monthly Azure FinOps review', 'az group delete -n rg-sre-agent --yes'
    Assert-True ($Exit -eq 0 -and $Azure.Deployments.Count -eq 1 -and (Get-Count '^> az deployment sub what-if') -eq 1) 'one YES must create the agent once, after one check'
    Assert-True ($Azure.Deployments[0].tags.value.'installed-by' -eq 'sre-agent-use-cases' -and $Azure.Deployments[0].deployerObjectId.value -eq '55555555-5555-5555-5555-555555555555' -and -not $Azure.Deployments[0].Contains('reuseResourceGroup')) 'wrong parameters for the new agent'
    Assert-True (@($Azure.Items.Keys -match '/tools/').Count -eq 2 -and @($Azure.Items.Keys -match '/scheduledtasks/').Count -eq 2 -and (Get-Code 'generate-azure-finops-review').Contains("SUBSCRIPTION_IDS = [`"$prod`"]")) 'both cases must be in the agent, with their settings'
    $first = $Azure.Log.FindIndex({ param($l) $l -match $writes })
    Assert-True ($first -gt $Azure.Log.FindIndex({ param($l) $l -like '*what-if*' }) -and $Azure.Log[$first] -like '> az deployment sub create*') 'nothing can be written before the YES'
    Assert-True (-not (Get-ChildItem ([IO.Path]::GetTempPath()) -Filter 'sre-case-sre-agent.parameters.json')) 'the parameters were left on the disk'

    # ---------- again on the same agent: another case goes in, and nothing is repeated
    $items = $Azure.Items.Count
    Invoke-Installer @{} '5', '', '', '', 'YES'
    Assert-Shown 'sre-agent · rg-sre-agent · Contoso-Prod · Sweden Central', 'N = create another one [sre-agent]:', 'The cases go into this agent.', '2 Agent sre-agent', '4 Scheduled tasks 1, on', 'Use sre-agent', 'Its settings do not change', 'In 5 to 10 minutes', 'keep it if another case of the agent uses it'
    Assert-Hidden 'Region', 'az group delete', 'Tags'
    Assert-True (-not $Azure.Deployments.Count -and $Azure.Agents.Count -eq 1 -and $Azure.Items.Count -eq $items + 4) 'only the four pieces of the new case must be added'
    $Azure.Log.Clear()
    Invoke-Installer @{} '5', '', '', '', 'YES'
    Assert-True ($Azure.Items.Count -eq $items + 4 -and $Azure.Agents.Count -eq 1) 'the same case again must not repeat anything'

    # ---------- an update keeps what the case reads now
    Invoke-Installer @{ Cases = 15 } '', '1,2', '', 'YES'
    Assert-True ((Get-Code 'generate-azure-finops-review').Contains("SUBSCRIPTION_IDS = [`"$data`", `"$dev`"]")) 'the case must read the two subscriptions'
    Invoke-Installer (@{ Cases = 15 } + $check) '', '', ''
    Assert-Shown 'or all [Contoso-Data, Contoso-Dev]:', '3 It will read 2 subscriptions: Contoso-Data, Contoso-Dev'
    Invoke-Line './Install.ps1 -Cases 15 -ExistingAgent sre-agent -ResourceGroup rg-sre-agent -ReadSubscriptions Contoso-Data,Contoso-Dev'

    Invoke-Installer (@{ Cases = 5 } + $check) '', '', '1', '5,15', 'Q'
    Assert-Shown '3 It will read 3 subscriptions: Contoso-Prod, Contoso-Data, Contoso-Dev', '4 Only one of them Contoso-Prod: case 05 can read only one'

    # ---------- N creates another one, with the next free name. The usual name completes the one that is there
    Invoke-Installer $check '15', 'N', '', ''
    Assert-Shown 'The new agent will be called sre-agent-2.', '6 Agent name sre-agent-2 (new)', '5 Resource group rg-sre-agent (it exists)', 'The resource group stays as it is.'
    Invoke-Line './Install.ps1 -Cases 15 -Subscription Contoso-Prod -Location swedencentral -ResourceGroup rg-sre-agent -AgentName sre-agent-2 -ReadSubscriptions Contoso-Prod'
    Assert-True ($Azure.Deployments[0].reuseResourceGroup.value -and $Azure.Agents.Count -eq 2) 'a resource group that exists must stay as it is'
    Assert-Hidden 'az group delete'
    Invoke-Installer (@{ Cases = 15; AgentName = 'sre-agent' } + $check) '', ''
    Assert-Shown 'The agent sre-agent already exists in rg-sre-agent, so the cases go into it.', 'The cases go into this agent.'

    # ---------- Q ends in every question, and nothing is created
    Reset-Azure
    foreach ($answers in @(, 'Q'), @('x', '1', 'q'), @('15', '', 'Q'), @('15', '', '', 'Q'), @('15', '', '', '4', 'Q'), @('15', '', '', '', 'no', '', 'Q')) {
        Invoke-Installer @{} $answers
        Assert-Shown 'Cancelled. Nothing was created.'
        Assert-True ($Exit -eq 0) 'to cancel is not an error'
        Assert-ReadOnly
    }
    Assert-Shown 'To come back to this plan, run this line: ./Install.ps1 -Cases 15 -Subscription Contoso-Prod'
    Invoke-Installer @{} '8', '7', '15 1', '', '', '', 'D', 'Q'
    Assert-Shown 'Case 08 has its own installer. Its guide: https://github.com/marioaguileraaa/sre-agent-use-cases/tree/main/08-', 'There is no case 7 in this list.', 'Managed identity sre-agent-id · Log Analytics law-sre-agent-* · Application Insights appi-sre-agent-*', 'Resource changes: 6 to create.', 'Azure roles for the agent identity'
    Assert-ReadOnly

    # ---------- -WhatIf: the same questions, and a line that repeats the answers
    Invoke-Installer $check '15', '', '', ''
    Assert-Shown 'This is only a check', 'READY. Azure accepts this plan.', 'run this line, press Enter and type YES:'
    Assert-ReadOnly
    Invoke-Line './Install.ps1 -Cases 15 -Subscription Contoso-Prod -Location swedencentral -ResourceGroup rg-sre-agent -AgentName sre-agent -ReadSubscriptions Contoso-Prod'

    # ---------- several subscriptions, and cases that can read only one
    Reset-Azure
    Invoke-Installer $check '02,5 14', '', '9', '2 4', 'all', '4', 'dev', ''
    Assert-Shown 'Nothing that your account sees is called 9.', 'Nothing that your account sees is called 2 4.', '3 It will read 3 subscriptions: Contoso-Prod, Contoso-Data, Contoso-Dev', '4 Only one of them Contoso-Prod: cases 02, 05 can read only one', '4 Only one of them Contoso-Dev: cases 02, 05', 'Cases 02, 05: only Contoso-Dev'
    Invoke-Line './Install.ps1 -Cases 2,5,14 -Subscription Contoso-Prod -Location swedencentral -ResourceGroup rg-sre-agent -AgentName sre-agent -ReadSubscriptions Contoso-Dev,Contoso-Prod,Contoso-Data'
    Assert-True ((Get-Code 'generate-defender-cloud-report').Contains("SUBSCRIPTION_ID = `"$dev`"") -and (Get-Code 'generate-azure-change-digest').Contains("SUBSCRIPTION_IDS = [`"$dev`", `"$prod`", `"$data`"]")) 'each case must read what the form says'
    Assert-True (@($Azure.Roles -eq "Reader on /subscriptions/$data").Count -eq 1) 'a subscription that only one case reads gets the role only for it'
    Reset-Azure
    Invoke-Installer $check '5,6', '', '2', ''
    Assert-Shown 'Which subscription should it read?', 'Its number or its name [Contoso-Prod]: 2', '3 It will read only Contoso-Dev'
    Assert-Hidden 'or all', 'Only one of them'
    Invoke-Installer ($check + @{ Cases = 5; AgentName = 'sre-agent'; ReadSubscriptions = 'Contoso-Dev,Contoso-Prod' }) ''
    Assert-Shown '3 It will read only Contoso-Dev'
    Invoke-Installer (@{ Cases = 1 } + $check) '', ''
    Assert-Hidden 'Which subscription', 'It will read'
    $Azure.Subscriptions = [ordered]@{ $prod = 'Contoso-Prod' }
    Invoke-Installer $check '15', '', ''
    Assert-Shown 'Your account sees 1 subscription and', '3 It will read only Contoso-Prod'
    Assert-Hidden 'Which subscriptions'
    # With many, only a text or a number finds them. Case 15 reads 25 at most.
    Reset-Azure
    1..30 | ForEach-Object { $Azure.Subscriptions['12121212-1212-1212-1212-{0:D12}' -f $_] = "Fabrikam $_" }
    $Azure.CodeSees = @($Azure.Subscriptions.Keys)
    Invoke-Installer $check '15', '', 'fabrikam', 'rikam 2', '1,14', '3', 'all', ''
    Assert-Shown 'There are 33. Type part of a name to see them, or a number.', '30 names have that text.', '15 Fabrikam 2', '16 Fabrikam 20', '3 It will read 2 subscriptions: Contoso-Data, Fabrikam 19', 'Reading your permissions in 30 subscriptions...', '! Case 15 reads 25 subscriptions at most: the first ones. The other 8 stay out of its report.'
    Assert-Hidden '     1  Contoso-Data'
    Assert-True (@($Azure.Log -match "permissions\?").Count -ge 33) 'every subscription must be checked for the right to assign roles'

    # ---------- each line of the form, with mistakes that are corrected in place
    Reset-Azure
    $Azure.Groups["$dev/rg-shared"] = $true
    Invoke-Installer $check '1', '', '1', '1,15', '99', 'x', '2', 'Contoso-Dev', '4', 'west', '5', 'bad.', 'rg-shared', '6', 'Bad', 'sre-finops', '7', 'CostCenter', 'a/b=x', "CostCenter=CC-1; Owner=Ana's team; Old=x", '7', 'Old=; owner=FinOps; installed-by=', '8', '9', '-x', 'id-finops', 'log_x', 'log-finops', '', ''
    Assert-Shown 'Type a number from 1 to 9, press Enter to continue or Q to quit.', '2 Subscription Contoso-Dev', '3 It will read only Contoso-Dev', '4 Region West Europe', 'It cannot end with a period', '5 Resource group rg-shared (it exists)', '3 to 40 lowercase letters', '6 Agent name sre-finops', 'Write each tag as Name=Value', 'Tag a/b: the name cannot have',
        "installed-by=sre-agent-use-cases; CostCenter=CC-1; Owner=Ana's team; Old=x", '7 Tags CostCenter=CC-1; Owner=FinOps', '8 Scheduled tasks none', 'It starts with a letter or a digit', 'Log Analytics: 4 to 63', '9 Other names id-finops, log-finops, appi-sre-finops-*', 'None. The ones that already exist are not turned off'
    Invoke-Line "./Install.ps1 -Cases 1,15 -Subscription Contoso-Dev -Location westeurope -ResourceGroup rg-shared -AgentName sre-finops -IdentityName id-finops -WorkspaceName log-finops -Tags @{ CostCenter='CC-1'; Owner='FinOps'; 'installed-by'='' } -ReadSubscriptions Contoso-Dev -SkipScheduledTask"
    $sent = $Azure.Deployments[0]
    Assert-True ($sent.location.value -eq 'westeurope' -and $sent.identityName.value -eq 'id-finops' -and $sent.workspaceName.value -eq 'log-finops' -and -not $sent.Contains('appInsightsName') -and $sent.tags.value.Owner -eq 'FinOps' -and $sent.tags.value.Count -eq 2) 'the agent does not have the values of the form'
    Assert-True ($Azure.Agents.Keys -match "^/subscriptions/$dev/" -and -not ($Azure.Items.Keys -match 'scheduledtasks') -and (Get-Count "^> az account set --subscription $prod") -eq 1) 'the other subscription must be used, and the one of before put back'

    # ---------- the parameters answer the questions and fill in the form
    Reset-Azure
    Invoke-Installer ($check + @{ Cases = 15, 1; Subscription = 'Contoso-Dev'; ReadSubscriptions = 'all'; Location = 'West Europe'; ResourceGroup = 'rg-x'; AgentName = 'sre-x'; IdentityName = 'id-x'; WorkspaceName = 'log-x'; AppInsightsName = 'ai-x'; Tags = @{ 'Cost owner' = "Ana's & Co" } }) ''
    Assert-True ($Azure.Prompts.Count -eq 1) 'the parameters must answer every question'
    Invoke-Line "./Install.ps1 -Cases 1,15 -Subscription Contoso-Dev -Location westeurope -ResourceGroup rg-x -AgentName sre-x -IdentityName id-x -WorkspaceName log-x -AppInsightsName ai-x -Tags @{ 'Cost owner'='Ana''s & Co' } -ReadSubscriptions all"
    foreach ($wrong in @(@{ Cases = 7 }, 'There is no case 7'), @(@{ Cases = 11 }, 'Case 11 has its own installer'), @(@{ AgentName = 'BAD' }, 'Agent name: 3 to 40'), @(@{ ResourceGroup = 'x.' }, 'Resource group: 1 to 90'), @(@{ IdentityName = '-x' }, 'Managed identity: 3'), @(@{ WorkspaceName = 'a_b' }, 'Log Analytics: 4'),
            @(@{ Tags = @{ 'a?' = 'x' } }, 'Tag a?:'), @(@{ Subscription = 'Other tenant' }, 'The subscription Other tenant is not one of yours'), @(@{ Cases = 15; AgentName = 'sre-x'; ReadSubscriptions = 'Contoso-Dev,nope' }, 'The subscription nope is not one of yours')) {
        Invoke-Installer $wrong[0]
        Assert-Shown $wrong[1]
        Assert-True ($Exit -eq 1 -and -not (Get-Count 'what-if')) 'a wrong value must stop before the check'
    }
    Invoke-Installer ($check + @{ AgentName = 'BAD' })
    Assert-Shown 'NOT READY YET', '1. Agent name: 3 to 40', 'Who: You. The message says what to change.'
    Invoke-Installer ($check + @{ Cases = 15; Location = 'mars' }) '', '2', ''
    Assert-Shown 'Azure SRE Agent is not offered in mars for this subscription.', '4 Region West Europe'

    # ---------- an agent that already exists, in any subscription
    Reset-Azure
    $null = New-Agent 'sre-platform' 'rg-ops'
    $null = New-Agent 'sre-remote' 'rg-lab' $dev -Location 'eastus2'
    $bare = New-Agent 'sre-bare' 'rg-ops'; $Azure.Agents[$bare].identity = @{ type = 'SystemAssigned' }
    $two = New-Agent 'sre-two' 'rg-ops' -Identities 'id-a', 'id-b'; $Azure.Agents[$two].properties.actionConfiguration = @{ identity = @($Azure.Agents[$two].identity.userAssignedIdentities.Keys)[1].ToLowerInvariant() }
    Invoke-Installer $check '15', 'nothing', 'sre-bare', 'sre-', 'SRE-remote', '', ''
    Assert-Shown 'and 4 SRE agents', 'Nothing that your account sees is called nothing.', 'This agent has no user-assigned managed identity', '2 Agent sre-remote · rg-lab · Contoso-Dev · East US 2', '3 It will read only Contoso-Dev', 'Its identity sre-remote-id gets access to read.'
    Invoke-Line './Install.ps1 -Cases 15 -ExistingAgent sre-remote -ResourceGroup rg-lab -ReadSubscriptions Contoso-Dev'
    Assert-True (-not $Azure.Deployments.Count -and $Azure.Items.Keys -match 'sre-remote' -and $Azure.Roles[0] -eq "Reader on /subscriptions/$dev") 'the case must go into the chosen agent, and nothing else changes'
    Invoke-Installer $check '15', '4', '', '', ''
    Assert-Shown 'This agent has 2 identities.', 'Its number or its name [id-b]:', 'Its identity id-b gets access'
    Assert-True (($Shown.Trim() -split "`n")[-1].Contains(' -IdentityName id-b ')) 'the line must say which identity'
    Invoke-Installer ($check + @{ Cases = 15; ExistingAgent = 'sre-two'; IdentityName = 'ID-A'; ReadSubscriptions = 'Contoso-Prod' }) ''
    Assert-Shown 'Its identity id-a gets access'
    Invoke-Installer ($check + @{ Cases = 15; ExistingAgent = 'other' }) 'sre-platform', '', ''
    Assert-Shown 'The 3 subscriptions that your account sees do not have an agent other', '2 Agent sre-platform'
    $Azure.AgentStatus = 403
    Invoke-Installer ($check + @{ Cases = 15; ExistingAgent = 'sre-platform' }) '', ''
    Assert-Shown '! Your account cannot change this agent', 'NOT READY YET', 'Who: The administrator of that agent.'
    Assert-True ($Exit -eq 1) 'NOT READY YET must end with 1'
    $Azure.AgentStatus = 200
    # The host that the builder needs is not in the agent: it is a manual step, and the plan says it.
    Invoke-Installer ($check + @{ Cases = 0; ExistingAgent = 'sre-platform' }) '', ''
    Assert-Shown "! 00: The agent's outbound access is Limited. Add these hosts", '*.kusto.windows.net'
    Assert-Hidden 'Scheduled tasks', 'nothing is deployed in Azure'
    # Azure Resource Graph does not answer: the agents of this subscription are still there.
    $Azure.Fail = 'ResourceGraph'
    Invoke-Installer $check '15', 'sre-platform', '', ''
    Assert-Shown 'and 3 SRE agents', 'READY.'

    # ---------- what Azure Policy refuses: it asks only for that, and checks again
    $short = "ERROR: InvalidTemplateDeployment - The template deployment failed because of policy violation.`nRequestDisallowedByPolicy - Resource 'rg-sre-agent' was disallowed by policy. Reasons: 'Nosesiguenlasreglas.'. See error details for policy resource IDs."
    $compared = { param($Path, $Operator, $Target, $Result = 'True') '{"result":"' + $Result + '","path":"' + $Path + '","targetValue":' + $Target + ',"operator":"' + $Operator + '"}' }
    $rule = { param($Resource, $Reason, $Conditions, $Title) '{"code":"RequestDisallowedByPolicy","target":"' + $Resource + '","message":"Resource ''' + $Resource + ''' was disallowed by policy.","additionalInfo":[{"type":"PolicyViolation","info":{"evaluationDetails":{"evaluatedExpressions":[' + (& $compared 'type' 'Equals' '"x"') + ',' + $Conditions + '],"reason":"' + $Reason + '"},"policyDefinitionDisplayName":"' + $Title + '"}}]}' }
    $tag = { param($Name, $Operator, $Target) & $rule 'rg-sre-agent' "Tag $Name." (& $compared "tags[$Name]" $Operator $Target) "Require $Name" }
    $area = & $rule 'rg-sre-agent' 'Only one.' (& $compared 'location' 'NotIn' '["westeurope","northeurope"]') 'Allowed locations'
    $cost = @{ Cases = 15; ReadSubscriptions = 'Contoso-Prod'; AgentName = 'sre-agent' }
    function Set-Refusal([string] $Details, [string] $Until, [string] $When = 'what-if') {
        Reset-Azure
        $Azure.Refusal = @{ When = $When; Until = $Until; Text = $short; Details = $(if ($Details) { 'ERROR: {"code":"InvalidTemplateDeployment","message":"Policy violation."} Inner Errors: ' + $Details } else { $short }) }
    }
    # The only region that the rule accepts and that offers the service is proposed.
    Set-Refusal $area 'westeurope'
    Invoke-Installer ($cost + $check) '', ''
    Assert-Shown 'Azure Policy does not allow this. Nothing was created.', '! Resource group rg-sre-agent: the region Sweden Central is not allowed.', 'Policy: Allowed locations', 'Reason: Only one.', 'It accepts: West Europe, northeurope', 'The only region that is possible is West Europe. Use it? Y/N [Y]:', '(Contoso-Prod, West Europe)', 'READY.'
    Assert-True ([regex]::Matches($Shown, 'This is what you will get').Count -eq 1 -and (Get-Count 'sub validate') -eq 1 -and (Get-Count 'sub what-if') -eq 2) 'after the answer, it checks again without the form'
    # A no goes back to the form. There, Q ends the check with what is missing.
    Set-Refusal $area 'westeurope'
    Invoke-Installer ($cost + $check) '', 'N', 'Q'
    Assert-Shown 'NOT READY YET', '1. Azure Policy: Resource group rg-sre-agent: the region Sweden Central is not allowed.', 'Who: You, with the right value. The team that manages Azure Policy'
    Assert-True ($Exit -eq 1 -and [regex]::Matches($Shown, 'This is what you will get').Count -eq 2) 'without an answer, the form comes back'
    Assert-ReadOnly
    # Regions that the rule forbids are never proposed. A condition that is false has a "not" around it.
    Set-Refusal (& $rule 'rg-sre-agent' 'x' (& $compared 'location' 'In' '["swedencentral","West Europe"]') 'Regions') 'eastus2'
    Invoke-Installer ($cost + $check) '', ''
    Assert-Shown 'It does not accept: Sweden Central, West Europe', 'The only region that is possible is East US 2.'
    Set-Refusal (& $rule 'rg-sre-agent' 'x' (& $compared 'location' 'In' '["westeurope","global"]' 'False') 'Regions') 'westeurope'
    Invoke-Installer ($cost + $check) '', ''
    Assert-Shown 'It accepts: West Europe', 'READY.'
    Set-Refusal (& $rule 'rg-sre-agent' 'x' (& $compared 'location' 'NotIn' '["northeurope"]') 'Regions') 'never'
    Invoke-Installer ($cost + $check) '', 'Q'
    Assert-Shown '! None of the regions that the policy accepts offers Azure SRE Agent.', 'NOT READY YET'
    # Tags: a free value, the only one of the rule, a list and a pattern. Several rules are asked before the next check.
    Set-Refusal ((& $tag 'CostCenter' 'Exists' '"false"') + (& $rule 'law-sre-agent-abc123' 'Tag CostCenter.' (& $compared 'tags[CostCenter]' 'Exists' '"false"') 'Require CostCenter') + (& $tag 'Tier' 'NotIn' '["gold","silver"]') + (& $tag 'Environment' 'NotEquals' '"prod"') + $area) '(?s)(?=.*westeurope)(?=.*CC-1)(?=.*silver)(?=.*"prod")'
    Invoke-Installer ($cost + $check + @{ Tags = @{ Environment = 'x' } }) '', '', 'CC-1', '', '2'
    Assert-Shown 'Log Analytics law-sre-agent-abc123: it needs the tag CostCenter.', 'Value of CostCenter: CC-1', '1 gold', 'Value of Tier: 2', 'the value of the tag Environment is not allowed', 'Add the tag Environment=prod? Y/N [Y]:', "-Tags @{ Environment='prod'; CostCenter='CC-1'; Tier='silver' }"
    Assert-True ((Get-Count 'sub what-if') -eq 2) 'every answer must go in one new check'
    # Names: the pattern of the rule is checked before Azure is asked again.
    Set-Refusal ((& $rule 'rg-sre-agent' 'x' (& $compared 'name' 'NotLike' '"rg-*-weu"') 'Group names') + (& $rule 'law-sre-agent-abc123' 'x' (& $compared 'name' 'NotLike' '"log-*"') 'Log names')) '(?s)(?=.*rg-ok-weu)(?=.*log-1234)'
    Invoke-Installer ($cost + $check) '', 'rg-bad', 'rg-ok-weu', 'log-1234'
    Assert-Shown 'its name does not follow the rule', 'Policy: Group names', 'It accepts: rg-*-weu', '! That name does not follow the rule: rg-*-weu', 'Log Analytics [law-sre-agent-*]: log-1234', '-ResourceGroup rg-ok-weu -AgentName sre-agent -WorkspaceName log-1234'
    # Nothing says what the rule checks: the reason as it is, and the person chooses.
    Set-Refusal '' 'rg-new'
    Invoke-Installer ($cost + $check) '', '1', 'rg-new'
    Assert-Shown 'it does not follow a policy of your organization', 'Reason: Nosesiguenlasreglas.', 'Azure does not say what this policy checks.', 'READY.'
    # The rule itself says it, when this account can read it.
    $policy = '/providers/Microsoft.Management/managementGroups/mg/providers/Microsoft.Authorization'
    Set-Refusal '' 'rg-new-weu'
    $Azure.Refusal.Text = $Azure.Refusal.Details = "ERROR: InvalidTemplateDeployment - x`nRequestDisallowedByPolicy - Resource 'rg-sre-agent' was disallowed by policy. Policy identifiers: '[{`"policyAssignment`":{`"name`":`"Group names`",`"id`":`"$policy/policyAssignments/names`"},`"policyDefinition`":{`"name`":`"Group names`",`"id`":`"$policy/policyDefinitions/names`",`"version`":`"1.0.0`"}}]'."
    $Azure.Rule = @{
        Definitions = '{"properties":{"parameters":{"pattern":{"type":"String"}},"policyRule":{"if":{"allOf":[{"field":"type","equals":"x"},{"not":{"field":"name","like":"[parameters(''pattern'')]"}}]},"then":{"effect":"deny"}}}}'
        Assignments = '{"properties":{"parameters":{"pattern":{"value":"rg-*-weu"}},"nonComplianceMessages":[{"message":"Groups are named rg-<area>-<region>."}]}}'
    }
    Invoke-Installer ($cost + $check) '', 'rg-new-weu'
    Assert-Shown 'Policy: Group names', 'Reason: Groups are named rg-<area>-<region>.', 'It accepts: rg-*-weu', 'READY.'
    # During the installation: the same question, another check and another YES.
    Set-Refusal $area 'westeurope' 'sub create'
    Invoke-Installer $cost '', 'YES', '', 'YES'
    Assert-Shown 'Azure Policy does not allow this. Nothing was created.', 'Done.'
    Assert-True ($Azure.Deployments.Count -eq 1) 'the agent must be created once'
    Set-Refusal $area.Replace('RequestDisallowedByPolicy","target', 'RequestDisallowedByPolicy","outer":"DeploymentFailed","target') 'westeurope' 'sub create'
    $Azure.Refusal.Text = $Azure.Refusal.Text.Replace('InvalidTemplateDeployment', 'DeploymentFailed')
    Invoke-Installer $cost '', 'YES', 'N', 'Q'
    Assert-Shown 'It stopped before the end.', 'Cancelled. What was already created stays.'
    Assert-Hidden 'Nothing was created'

    # ---------- a permission that is missing, and any other answer of Azure
    Reset-Azure
    $Azure.Refusal = @{ When = 'what-if'; Until = 'never'; Details = ''; Text = "ERROR: (AuthorizationFailed) The client 'x' with object id 'y' does not have authorization to perform action 'Microsoft.Resources/deployments/whatIf/action' over scope '/subscriptions/z' or the scope is invalid." }
    Invoke-Installer ($cost + $check) '', 'Q'
    Assert-Shown 'Your account does not have a permission', 'Your account needs the permission Microsoft.Resources/deployments/whatIf/action on /subscriptions/z.', 'NOT READY YET', 'Role Based Access Control Administrator'
    $Azure.Refusal.Text = 'ERROR: Something else'
    Invoke-Installer ($cost + $check) '', 'Q'
    Assert-Shown 'Azure did not accept the request. Nothing was created. ERROR: Something else', 'Who: You or the team that manages your Azure subscriptions'
    Reset-Azure
    $Azure.NoRoleIn = @($dev)
    Invoke-Installer ($check + @{ Cases = 15; ReadSubscriptions = 'all'; AgentName = 'sre-agent' }) '', ''
    Assert-Shown '! It seems that you cannot assign roles in Contoso-Dev.', 'Leave it out? Y/N [Y]:', '3 It will read 2 subscriptions: Contoso-Prod, Contoso-Data', 'READY.'
    Invoke-Installer ($check + @{ Cases = 15; ReadSubscriptions = 'all'; AgentName = 'sre-agent' }) 'N', ''
    Assert-Shown 'NOT READY YET', '1. It seems that you cannot assign roles in Contoso-Dev.', 'Who: The team that manages your Azure subscriptions'

    # ---------- a case that cannot be installed can stay out
    Reset-Azure
    $Azure.Vaults = @()
    Invoke-Installer $check '5,6', '', '', '', ''
    Assert-Shown '! Case 06: Subscription', 'has no Recovery Services vault', 'Leave out case 06 and go on? Y/N [Y]:', 'READY.', './Install.ps1 -Cases 5 '
    Invoke-Installer $check '5,6', '', '', '', 'N', 'Q'
    Assert-Shown 'NOT READY YET', '1. Case 06: Subscription', 'or see its guide: 06-azure-backup-operations-review/README.md'
    $Azure.Workspace = $false
    Invoke-Installer $check '10', '', '', ''
    Assert-Shown '! 10: No Log Analytics workspace receives data from the machines of the subscription', 'READY.'

    # ---------- the services of the subscription, and Bicep
    Reset-Azure
    $Azure.Off = 'Microsoft.App', 'Microsoft.Insights'
    Invoke-Installer ($cost + $check) ''
    Assert-Shown 'services that are turned off: Microsoft.App, Microsoft.Insights', "az provider register -n Microsoft.App --subscription $prod --wait", 'NOT READY YET', 'Who: You, or the team that manages your Azure subscriptions. It takes Contributor or Owner'
    Assert-ReadOnly
    Invoke-Installer $cost '', 'N', 'Q'
    Assert-ReadOnly
    Invoke-Installer $cost '', '', 'YES'
    Assert-Shown 'Turning on Microsoft.App', 'Done.'
    Reset-Azure
    $Azure.Bicep = $false
    Invoke-Installer ($cost + $check) ''
    Assert-Shown 'Azure CLI installs Bicep on this computer', 'READY.'
    $Azure.Bicep, $Azure.Fail = $false, '^bicep install'
    Invoke-Installer ($cost + $check) ''
    Assert-Shown 'NOT READY YET', '1. Bicep could not be installed.', 'Who: Your IT team.'

    # ---------- the sign-in. In Azure Cloud Shell, one more with a code, before the questions
    Reset-Azure
    Invoke-Installer ($cost + $check) ''
    Assert-True ((Get-Count '^> az account list') -eq 1 -and -not (Get-Count '--refresh')) 'the list of Azure CLI is enough when it is right'
    $Azure.Unknown = @($dev)
    Invoke-Installer ($cost + $check) ''
    Assert-Shown 'Your account sees 3 subscriptions'
    $Azure.SignedIn = $false
    Invoke-Installer ($cost + $check) ''
    Assert-Shown 'You are not signed in to Azure.', 'READY.'
    $Azure.AgentApi = $false
    Invoke-Installer $cost
    Assert-Shown 'This account cannot get access to the Azure SRE Agent service.', 'Who: You. If that page does not open'
    Assert-True ($Exit -eq 1 -and -not (Get-Count '^> az login')) 'outside Cloud Shell it must stop, and not sign in again'
    Reset-Azure
    $env:ACC_CLOUD, $Azure.AgentApi, $Azure.FromCloudShell = 'PROD', $false, $true
    Invoke-Installer @{} '15', '', '', '', 'YES'
    Assert-Shown 'Azure Cloud Shell needs one more sign-in', 'Approve it only because you typed the code yourself.', 'Done.'
    Assert-True ((Get-Count '^> az login') -eq 1 -and (Get-Count "^> az login --use-device-code --tenant $tenant ") -eq 1 -and $Shown.IndexOf('one more sign-in') -lt $Shown.IndexOf('Which use cases')) 'one sign-in with a code, before the questions'
    # The account of the code sees other subscriptions than the one of Cloud Shell.
    Reset-Azure
    $Azure.AgentApi, $Azure.FromCloudShell, $Azure.CodeSees = $false, $true, @($dev)
    Invoke-Installer @{ Cases = 15 } '', '', 'YES'
    Assert-Shown 'Your account sees 1 subscription', '2 Subscription Contoso-Dev', 'Done.'
    Assert-True ((Get-Count '^> az login') -eq 1 -and $Azure.Agents.Keys -match "^/subscriptions/$dev/") 'it must go on with a subscription of that account, and not ask for another code'
    # The organization blocks the code: the check finds everything that is missing in one run.
    Reset-Azure
    $Azure.AgentApi, $Azure.FromCloudShell, $Azure.CodeWorks, $Azure.NoRoleIn = $false, $true, $false, @($prod)
    Invoke-Installer ($cost + $check) ''
    Assert-Shown 'NOT READY YET', '1. The sign-in with a code did not work.', 'Who: The team that manages Microsoft Entra ID can allow it.', '2. It seems that you cannot assign roles in Contoso-Prod.'
    Invoke-Installer $cost
    Assert-True ($Exit -eq 1) 'without that access it must stop'
    Assert-ReadOnly
    $env:ACC_CLOUD = $null

    # ---------- case 16: its Function App, by name
    Reset-Azure
    $site = { param($Name, $Insights) @{ id = "/subscriptions/$prod/resourceGroups/rg-shop/providers/Microsoft.Web/sites/$Name"; name = $Name; subscriptionId = $prod; resourceGroup = 'rg-shop'; insights = $Insights } }
    $component = { param($Name, $Group) @{ id = "/subscriptions/$prod/resourceGroups/$Group/providers/Microsoft.Insights/components/$Name"; name = $Name; subscriptionId = $prod; resourceGroup = $Group } }
    Invoke-Installer ($check + @{ Cases = 16; AgentName = 'sre-agent' })
    Assert-Shown '1. Case 16 reviews a Function App, and your account does not see any.'
    $Azure.FunctionApps = @((& $site 'func-shop' (& $component 'appi-shop' 'rg-shop').id), (& $site 'func-old' ''))
    Invoke-Installer $check '16', '', 'func-shop', ''
    Assert-Shown 'Which Function App does case 16 review?', '1 func-shop · rg-shop · Contoso-Prod', '3 Function App func-shop, with the data of appi-shop', 'Roles Monitoring Reader'
    Assert-Hidden 'Which subscription'
    Invoke-Line './Install.ps1 -Cases 16 -Subscription Contoso-Prod -Location swedencentral -ResourceGroup rg-sre-agent -AgentName sre-agent -FunctionApp func-shop'
    Assert-True ($Azure.Roles -contains "Monitoring Reader on /subscriptions/$prod/resourceGroups/rg-shop/providers/Microsoft.Web/sites/func-shop" -and -not ($Azure.Roles -match '^Reader')) 'the identity must read only the app and its Application Insights'
    # Without the link of the portal, the one of the same resource group is proposed.
    $Azure.Components = @((& $component 'appi-other' 'rg-x'), (& $component 'appi-shop' 'rg-shop'))
    Invoke-Installer ($check + @{ Cases = 16; AgentName = 'sre-new' }) 'old', '', ''
    Assert-Shown 'Which Application Insights receives the data of func-old?', 'Its number or its name [appi-shop]:', '3 Function App func-old, with the data of appi-shop'
    Invoke-Line "./Install.ps1 -Cases 16 -Subscription Contoso-Prod -Location swedencentral -ResourceGroup rg-sre-agent -AgentName sre-new -FunctionApp func-old,$($Azure.Components[1].id)"

    # ---------- every case at once: the plan names every role and permission that the installation gives
    Reset-Azure
    $Azure.FunctionApps = @(& $site 'func-shop' (& $component 'appi-shop' 'rg-shop').id)
    $all = '0,1,2,3,4,5,6,9,10,12,13,14,15,16'
    Invoke-Installer @{ Cases = $all; AgentName = 'sre-agent'; ReadSubscriptions = 'all' } '', '', 'YES'
    Assert-Shown 'Done. 14 cases are in the agent sre-agent.'
    Assert-Hidden 'One thing is missing'
    $plan = (Get-Plan) -replace '\s+', ' '
    foreach ($role in $Azure.Roles | ForEach-Object { ($_ -split ' on ')[0] } | Select-Object -Unique) { Assert-True $plan.Contains($role) "the plan does not say $role" }
    $named = [regex]::Match($plan, 'Roles (.+?), for the identity').Groups[1].Value -split ', '
    foreach ($role in $named) { Assert-True ($Azure.Roles -match "^$([regex]::Escape($role)) on ") "the plan says $role, and nothing gives it" }
    Assert-True ($Azure.Deployments.Count -eq 1 -and @($Azure.Deployments[0].extraAllowedHosts.value) -contains '*.kusto.windows.net' -and @($Azure.Items.Keys -match '/agents/').Count -eq 15) 'every case must be in one agent, with the hosts of all'
    Assert-True (-not ($Azure.Roles -notmatch '^(Monitoring|Reader|Cost|Azure Kub|Log A|\w+\.Read\.All)')) 'only roles that read'

    # ---------- what somebody else has to give, and a case that does not end
    Reset-Azure
    $Azure.GraphAdmin = $false
    Invoke-Installer @{ Cases = 1, 13; AgentName = 'sre-agent'; ReadSubscriptions = 'Contoso-Prod' } '', 'YES'
    Assert-Shown '! Your account cannot grant Microsoft Graph Application.Read.All', 'Done. 2 cases are in the agent', 'One thing is missing: access to read. Send this to a person who can give it:', 'Case 01, from the folder 01-entra-credential-expiration-audit:', 'Microsoft Graph Application.Read.All for the identity 44444444-4444-4444-4444-444444440001', 'Case 13, from the folder 13-rbac-privileged-access-review:', './grant-rbac-review-permissions.ps1 -IdentityClientId "33333333-3333-3333-3333-333333330001"'
    Reset-Azure
    $null = New-Agent 'sre-platform' 'rg-ops'
    $Azure.Fail = 'skills/azure-finops-review'
    Invoke-Installer @{ Cases = 5, 15; ExistingAgent = 'sre-platform'; ReadSubscriptions = 'Contoso-Prod' } '', 'YES'
    Assert-Shown '1 of 2 cases are complete in the agent sre-platform. Run the same line again', '! Case 15: it is not complete.', '05 service-health-live:'
    Assert-True ($Exit -eq 1) 'an incomplete installation must end with 1'

    # ---------- customer.json: what it changes, and its mistakes
    Reset-Azure
    $file = Join-Path $copy 'customer.json'
    Set-Content $file (Get-Content (Join-Path $repository 'shared/iac/install/customer.example.json') -Raw)
    Invoke-Installer @{} '', '', '', '', 'SI'
    Assert-Shown 'Contoso | Instalar casos de uso', '¿Qué casos de uso quieres?', 'Números separados por comas [5,15]:', '15 Revisión mensual de costes de Azure (FinOps)', 'Región West Europe', 'Grupo de recursos rg-contoso-sre (nuevo)', 'Nombre del agente sre-contoso (nuevo)', 'installed-by=sre-agent-use-cases; CostCenter=CC-1234; Owner=platform@contoso.com', '05: el día 1 de cada mes a las 10:00 UTC', 'Hecho. 2 casos están en el agente sre-contoso.'
    Assert-True ($Azure.Deployments[0].tags.value.CostCenter -eq 'CC-1234' -and (Get-Code 'generate-azure-finops-review' 'sre-contoso').Contains('CLIENT_NAME = "Contoso"')) 'the tags and the name of the customer must be used'
    Invoke-Installer @{ Language = 'en'; Cases = 5; AgentName = 'sre-x'; Location = 'swedencentral'; ReadSubscriptions = 'Contoso-Prod'; Tags = @{ Owner = '' }; WhatIf = $true } ''
    Assert-Shown 'READY.', 'Agent name sre-x', "-Tags @{ CostCenter='CC-1234'; Owner='' }", '-Language en'
    Set-Content $file '{ "cases": "15", "tags": null }'
    Invoke-Installer ($check + @{ AgentName = 'sre-y'; ReadSubscriptions = 'Contoso-Prod' }) '', ''
    Assert-Shown 'Numbers with commas [15]:', 'READY.'
    foreach ($wrong in @('{ "lenguage": "es" }', "'lenguage' is not one of agentName,"), @('{ "language": "fr" }', "not 'fr'"), @('{ "language": null }', "not ''"), @('{ "name": ', 'customer.json is not valid JSON'), @('{ "agentName": "BAD" }', 'Agent name: 3 to 40')) {
        Set-Content $file $wrong[0]
        Invoke-Installer
        Assert-Shown $wrong[1]
        Assert-True ($Exit -eq 1) 'a wrong file must stop'
    }
    Remove-Item $file

    # ---------- the texts: the same in both languages, and none is missing
    $en, $es = 'en', 'es' | ForEach-Object { Get-Content (Join-Path $repository "shared/iac/install/texts/$_.json") -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable }
    $code = (@(Get-ChildItem (Join-Path $repository 'shared/iac/install') -Filter *.ps1) + (Get-Item (Join-Path $repository 'Install.ps1')) | Get-Content -Raw) -join "`n"
    foreach ($key in $en.Keys) {
        Assert-True $es.ContainsKey($key) "es.json does not have $key"
        $places = { param($Text) (@([regex]::Matches($Text, '\{\d\}').Value | Sort-Object -Unique) -join ',') }
        Assert-True ((& $places $en[$key]) -eq (& $places $es[$key])) "$key does not have the same values in both languages"
        $group = $key -replace '\.[^.]+$'
        Assert-True ($code.Contains("'$key'") -or $code.Contains("`"$group.`$") -or $code.Contains("'$group'") -or $key -like "*.first.*") "nothing uses the text $key"
    }
    # In Spanish, every case of the list has its name.
    $numbers = @(Get-ChildItem $repository -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'iac/case.json') } | ForEach-Object { '{0:D2}' -f [int] [regex]::Match($_.Name, '\d+').Value } | Sort-Object)
    $named = @($es.Keys | Where-Object { -not $en.ContainsKey($_) } | Sort-Object)
    Assert-True (-not (Compare-Object $named @($numbers | ForEach-Object { "case.$_" }))) "es.json must have the name of each case: $($named -join ', ')"

    Write-Output 'PASS: Install.ps1 asks, fills in the form, checks and installs one or several cases; -WhatIf and every refusal create nothing.'
} finally { Remove-Azure }
