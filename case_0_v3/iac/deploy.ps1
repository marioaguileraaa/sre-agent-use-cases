#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 00 (SRE use-case builder) with one command: the Azure SRE Agent, Reader for its identity on the
    subscription, and the builder's tool, skill and subagent.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. The builder needs no role of its own: Reader lets it check the tools it generates against live data
    (-SkipGrant leaves it out). -WhatIf shows the plan and changes nothing.

.PARAMETER SubscriptionIds
    Subscriptions where the identity gets Reader. Default: the current az subscription.

.PARAMETER ManagementGroupId
    Reader on this management group instead, inherited by its subscriptions.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Add the builder to an agent you already have.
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
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force
try {
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @PSBoundParameters
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
