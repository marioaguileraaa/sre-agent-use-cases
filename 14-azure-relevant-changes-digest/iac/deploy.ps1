#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 14 (Daily relevant Azure changes digest) with one command: the Azure SRE Agent, Reader for its
    identity on the watched subscriptions (or management group), and the case's tool, skill, subagent and daily task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. -WhatIf shows the plan and changes nothing.

    With -ManagementGroupId alone, the tool watches the whole management group (MANAGEMENT_GROUP_ID set and
    SUBSCRIPTION_IDS empty, as in step 3 of the guide).

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -SubscriptionIds <subscription-1>,<subscription-2>

.EXAMPLE
    # Add the case to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string[]] $SubscriptionIds,
    [string] $ManagementGroupId,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force

$hooks = @{
    Validate = {
        param($context)
        $context.Vars.toolSubscriptionIds = $context.Vars.subscriptionIds
        if ($ManagementGroupId -and -not $SubscriptionIds) { $context.Vars.toolSubscriptionIds = @() }
    }
}
try {
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @PSBoundParameters -Hooks $hooks
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
