#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 15 (Monthly Azure FinOps review) with one command: the Azure SRE Agent, Reader for its identity on
    the subscriptions it reviews (or on a management group), and the case's tool, skill, subagent and monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json; the read-only access is granted by grant-finops-review-permissions.ps1. -WhatIf shows the plan and
    changes nothing.

.PARAMETER SubscriptionIds
    Subscriptions to review. Default: the current az subscription.

.PARAMETER ManagementGroupId
    Review every subscription under this management group instead (up to 25), with Reader on the management group.

.PARAMETER ClientName
    Optional organization name shown in the report header.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -SubscriptionIds <subscription-1>,<subscription-2> -ClientName Contoso

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -ManagementGroupId <management-group-id>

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
    [ValidatePattern('^[^<>\p{Cc}]{1,80}$')] [string] $ClientName,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force
$null = $PSBoundParameters.Remove('ClientName')
$values = @{ clientName = [string]$ClientName }
# With a management group the tool reviews every subscription under it, so SUBSCRIPTION_IDS stays empty.
if ($ManagementGroupId) { $values.subscriptionIds = @() }
try {
    if ($ManagementGroupId -and $SubscriptionIds) { throw 'Use -SubscriptionIds or -ManagementGroupId, not both.' }
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @PSBoundParameters -Values $values
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
