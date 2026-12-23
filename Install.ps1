#Requires -Version 7.0
<#
.SYNOPSIS
    Installs one or several use cases of this repository in an Azure SRE Agent. It asks what it needs and creates nothing
    until you type YES.

.DESCRIPTION
    It asks which cases you want, whether you already have an Azure SRE Agent and which subscriptions it reads. Then it shows
    a form that is already filled in, where every line can change, checks it with Azure and shows the plan. The parameters
    answer the questions and fill in the form. If Azure Policy does not accept something, it asks only for that.

    -WhatIf does the same and creates nothing. It ends in READY, with the line that repeats your answers, or in NOT READY YET,
    with what is missing and who can solve it.

    Each case is installed by its own iac/deploy.ps1, so it is safe to run this again: it adds cases to the same agent and
    repeats nothing. An optional customer.json next to this file changes what the form proposes: see shared/iac/README.md.

.PARAMETER Cases
    The numbers of the cases, for example 1,15.

.PARAMETER ExistingAgent
    The name of an Azure SRE Agent that you already have. It is searched in every subscription that your account sees.

.PARAMETER Subscription
    The subscription where a new agent is created: its name or its ID.

.PARAMETER ReadSubscriptions
    The subscriptions that the cases read, or all. Some cases can read only one: they read the first.

.PARAMETER Tags
    Tags for a new agent and its resource group. They are added to the ones of the form; an empty value removes a tag.

.PARAMETER FunctionApp
    For case 16: the name of the Function App, and of its Application Insights when they are not linked.

.PARAMETER Language
    en (default) or es.

.EXAMPLE
    ./Install.ps1

.EXAMPLE
    ./Install.ps1 -WhatIf

.EXAMPLE
    ./Install.ps1 -Cases 1,15 -ExistingAgent sre-platform

.EXAMPLE
    ./Install.ps1 -Cases 15 -Location westeurope -ResourceGroup rg-sre-prod -Tags @{ CostCenter = 'CC-1234' }
#>
[CmdletBinding()]
param(
    [string[]] $Cases,
    [string] $ExistingAgent,
    [string] $Subscription,
    [string[]] $ReadSubscriptions,
    [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string] $IdentityName,
    [string] $WorkspaceName,
    [string] $AppInsightsName,
    [hashtable] $Tags = @{},
    [string[]] $FunctionApp,
    [switch] $SkipScheduledTask,
    [ValidateSet('en', 'es')] [string] $Language,
    [switch] $WhatIf
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$installer = Join-Path $root 'shared/iac/install'
Import-Module (Join-Path $root 'shared/iac/SreAgentCase.psm1') -Force
foreach ($file in 'Screen', 'Azure', 'Refusal', 'Form', 'Plan') { . (Join-Path $installer "$file.ps1") }

# What the form proposes. customer.json, optional, changes it.
$customer = @{
    name = ''; language = 'en'; cases = @(); location = 'swedencentral'; resourceGroup = 'rg-sre-agent'; agentName = 'sre-agent'
    identityName = ''; workspaceName = ''; appInsightsName = ''; tags = [ordered]@{}
}
$ownTag = @{ 'installed-by' = 'sre-agent-use-cases' }    # it finds its agents with this tag
$file = Join-Path $root 'customer.json'
if (Test-Path $file) {
    try { $given = Get-Content $file -Raw | ConvertFrom-Json -AsHashtable } catch { Write-Host "customer.json is not valid JSON: $($_.Exception.Message)" -ForegroundColor Red; exit 1 }
    foreach ($key in $given.Keys) {
        if (-not $customer.ContainsKey($key)) { Write-Host "customer.json: '$key' is not one of $(($customer.Keys | Sort-Object) -join ', ')." -ForegroundColor Red; exit 1 }
        $customer[$key] = $given[$key]
    }
}
$customer.language = "$(if ($Language) { $Language } else { $customer.language })".ToLowerInvariant()
$textFile = Join-Path $installer "texts/$($customer.language).json"
if (-not (Test-Path $textFile)) { Write-Host "customer.json: the language can be en or es, not '$($customer.language)'." -ForegroundColor Red; exit 1 }
$texts = Get-Content $textFile -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable

$problems = [Collections.Generic.List[object]]::new()    # what is missing, for -WhatIf
$form = @{
    Cases = @(); Available = @(); Names = @{}; Agents = @(); User = $null
    Agent = $null; Target = $null; Regions = @(); Read = @(); App = $null; Schedule = -not $SkipScheduledTask
    tags = [ordered]@{}; Access = $true; GroupExists = $false; Place = ''; Rights = @{}
    Runs = @(); Checked = ''; Told = @(); Preview = ''; Planned = $false; Partial = $false
}
$given = @{ location = $Location; resourceGroup = $ResourceGroup; agentName = $AgentName; identityName = $IdentityName; workspaceName = $WorkspaceName; appInsightsName = $AppInsightsName }
foreach ($key in $given.Keys) { $form[$key] = if ($given[$key]) { $given[$key] } else { $customer[$key] } }
$form.location = Format-SreRegion $form.location    # "West Europe" and westeurope are the same

$account, $refusal, $code, $encoding = $null, $null, 0, [Console]::OutputEncoding
try {
    # On Windows, Azure CLI writes the names with the code page of the computer. Without this, an accent would be read wrong.
    if ($IsWindows) { [Console]::OutputEncoding = [Text.Encoding]::GetEncoding(0) }
    Write-Host "$(if ($customer.name) { "$($customer.name)  |  " })$(Get-Text 'title')" -ForegroundColor Cyan
    Show-Text $(if ($WhatIf) { 'intro.check' } else { 'intro' }) (Get-Text 'word.yes')
    $catalog = @(Get-Catalog)
    $account = Connect-Azure
    Show-Text 'reading'
    $form.Available = @(Get-Subscriptions $account)
    foreach ($item in $form.Available) { $form.Names[$item.id] = $item.name }
    $form.User = Get-SreSignedInUser $account 6>$null
    $current = $form.Available | Where-Object id -eq $account.id
    Set-Target $(if ($Subscription) { Find-Subscription $Subscription } elseif ($current) { $current } else { $form.Available[0] })
    $form.Agents = @(Get-Agents)
    Show-Text 'account' $form.User.upn, (Get-CountText 'subscriptions' $form.Available.Count), (Get-CountText 'agents' $form.Agents.Count)
    Start-Answers

    $ask = $true
    while ($true) {
        if ($ask) { Read-Form } else { Resolve-Place }
        $ask, $refusal = $true, $null
        Show-Title 'checking'
        if (-not $form.Agent) {
            if (-not (Confirm-Provider)) { continue }
            Confirm-Bicep
            $answer = Test-NewAgent
            if ($answer) { $refusal = Get-Refusal $answer; Write-Refusal $refusal; $ask = -not (Repair-Form $refusal); continue }
        }
        Test-Cases
        if (-not (Repair-Cases)) { continue }
        Show-Plan
        if ($WhatIf) { $code = if (Show-Check) { 0 } else { 1 }; break }
        $form.Planned = $true
        Read-Approval
        $form.Planned = $false
        Show-Title 'install'
        $answer = Install-Everything
        if (-not $answer) { $code = if (Show-End) { 0 } else { 1 }; break }
        $refusal = Get-Refusal $answer
        Write-Refusal $refusal
        $ask = -not (Repair-Form $refusal)
    }
} catch [OperationCanceledException] {
    # -WhatIf says what is missing. An installation says whether something was already created.
    if ($WhatIf -and $refusal) { Add-RefusalProblem $refusal }
    if ($WhatIf) { foreach ($run in $form.Runs | Where-Object { $_.Reason -and $_.Case.No -in $form.Cases.No }) { Add-Problem (Get-Text 'case.problem' $run.Case.No, $run.Reason) (Get-Text 'who.case' $run.Case.Folder) } }
    if ($problems.Count) { Write-NotReady; $code = 1 } else { Show-Title $(if ($form.Partial) { 'cancelled.partial' } else { 'cancelled' }) }
    if ($form.Planned) { Show-Text 'cancelled.line'; Write-Host "`n$(Get-Line)`n" -ForegroundColor Cyan }
} catch {
    $who = $_.Exception.Data['who']
    if ($WhatIf) { Add-Problem $_.Exception.Message $(if ($who) { $who } else { Get-Text 'who.you' }); Write-NotReady }
    else { Write-Host ''; Show-Note $_.Exception.Message; if ($who) { Show-Text 'not.ready.who' $who } }
    $code = 1
} finally {
    if ($IsWindows) { [Console]::OutputEncoding = $encoding }
    if ($account -and $form.Target -and $form.Target.id -ne $account.id) { $null = Invoke-SreAz @('account', 'set', '--subscription', $account.id) }
}
exit $code
