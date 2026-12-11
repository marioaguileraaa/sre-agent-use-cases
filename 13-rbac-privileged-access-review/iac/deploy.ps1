#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 13 (Azure RBAC privileged access review) with one command: the Azure SRE Agent, the read-only access
    of grant-rbac-review-permissions.ps1 for its identity, and the case's tool, skill, subagent and monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. -WhatIf shows the plan and changes nothing.

    grant-rbac-review-permissions.ps1 gives the identity Reader on the reviewed subscriptions (or on -ManagementGroupId)
    and the Microsoft Graph application permissions User.Read.All, Application.Read.All, GroupMember.Read.All and
    AuditLog.Read.All. The Graph part takes a Global Administrator or Privileged Role Administrator: without one, the
    script deploys the rest and prints the grant command. The tool reviews the subscriptions of -SubscriptionIds
    (default: the current one), also when Reader is given on a management group.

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

# The tool sets these inside def main(), indented, where the engine's "constants" do not look.
$clientIdLine = 'MANAGED_IDENTITY_CLIENT_ID = "<YOUR_AGENT_CLIENT_ID>"'
$subscriptionsLine = 'SUBSCRIPTION_IDS = ["<YOUR_SUBSCRIPTION_ID>"]'
$hooks = @{
    Validate          = {
        param($context)
        $tool = $context.Case.tools[0].file
        $code = Get-Content (Join-Path $context.CaseDir $tool) -Raw
        foreach ($line in $clientIdLine, $subscriptionsLine) {
            if ([regex]::Matches($code, [regex]::Escape($line)).Count -ne 1) { throw "$line must appear once in $tool." }
        }
    }
    BeforeGrantScript = {
        param($context)
        # The grant script looks the identity up in Microsoft Entra ID, where a new identity can take a minute to appear.
        for ($i = 0; $i -lt 12; $i++) {
            if ((Invoke-SreAz @('ad', 'sp', 'show', '--id', $context.Vars.identityClientId, '--query', 'id', '-o', 'tsv')).Ok) { break }
            Start-Sleep -Seconds 10
        }
    }
    ConfigureCode     = {
        param($context, $toolName, $code)
        $subscriptions = (@($context.Vars.subscriptionIds) | ForEach-Object { "`"$_`"" }) -join ', '
        $code.Replace($clientIdLine, "MANAGED_IDENTITY_CLIENT_ID = `"$($context.Vars.identityClientId)`"").Replace(
            $subscriptionsLine, "SUBSCRIPTION_IDS = [$subscriptions]")
    }
}
try {
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @PSBoundParameters -Hooks $hooks
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
