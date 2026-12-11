#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 12 (SQL Managed Instance maintenance windows and application resilience) with one command: the
    Azure SRE Agent, read-only access for its identity (grant-sqlmi-permissions.ps1), and the case's tool, skill,
    subagent and weekly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. The tool keeps its settings inside main(), so this script writes them before the upload: the
    identity's client ID, the subscriptions, the Log Analytics workspace IDs that grant-sqlmi-permissions.ps1 writes
    to sqlmi-tool-config.txt, and the time zone. -WhatIf shows the plan and changes nothing.

.PARAMETER AppSubscriptionIds
    Subscriptions of the applications' Application Insights, when they are not in -SubscriptionIds (README, step 3.2).

.PARAMETER WorkspaceResourceIds
    Resource IDs of the Log Analytics workspaces to read, instead of discovering them from Application Insights.

.PARAMETER TimeZone
    IANA time zone used to read peak hours (LOCAL_TIMEZONE in the tool). Default Europe/Madrid.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -SubscriptionIds <sqlmi-subscription-1>,<sqlmi-subscription-2>

.EXAMPLE
    # Applications in another subscription, and another business time zone.
    ./iac/deploy.ps1 -Location swedencentral -AppSubscriptionIds <apps-subscription-id> -TimeZone Europe/Paris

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
    [string[]] $AppSubscriptionIds,
    [string[]] $WorkspaceResourceIds,
    [ValidatePattern('^[A-Za-z][A-Za-z0-9_+/-]*$')] [string] $TimeZone = 'Europe/Madrid',
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force

# The CONFIGURE block is inside main() (README, step 4). The engine only writes constants assigned at the start of a
# line, so the hooks below check and write these four placeholders.
$toolFile = 'generate-sqlmi-maintenance-report.py'
$placeholders = [ordered]@{
    MANAGED_IDENTITY_CLIENT_ID  = '"<SRE_AGENT_UAMI_CLIENT_ID>"'
    SUBSCRIPTION_IDS            = '"<SUBSCRIPTION_IDS_COMMA_SEPARATED>"'
    LOG_ANALYTICS_WORKSPACE_IDS = '"<LOG_ANALYTICS_WORKSPACE_IDS_COMMA_SEPARATED>"'
    LOCAL_TIMEZONE              = '"Europe/Madrid"'
}
$guid = '^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$'

$hooks = @{
    # Checks the tool file, and finds the identity that grant-sqlmi-permissions.ps1 receives by name.
    Validate      = {
        param($ctx)
        $code = Get-Content (Join-Path $ctx.CaseDir $toolFile) -Raw
        foreach ($name in $placeholders.Keys) {
            $line = "$name = $($placeholders[$name])"
            $count = ([regex]::Matches($code, [regex]::Escape($line))).Count
            if ($count -ne 1) { throw "$toolFile must contain '$line' once (found $count): use the file as published." }
        }
        $v = $ctx.Vars
        if ($v.existingAgentId) {
            $r = Invoke-SreAz @('resource', 'show', '--ids', $v.existingAgentId, '--api-version', '2026-07-01', '--query', 'identity.userAssignedIdentities', '-o', 'json')
            if (-not $r.Ok) { throw "Could not read the agent $($v.existingAgentId): $($r.Err)" }
            $all = if ($r.Out -and $r.Out -ne 'null') { @(($r.Out | ConvertFrom-Json -AsHashtable).GetEnumerator()) } else { @() }
            $match = @($all | Where-Object { -not $v.requestedIdentityClientId -or $_.Value.clientId -eq $v.requestedIdentityClientId })
            if ($match.Count -ne 1) { throw "The agent has $($all.Count) user-assigned identities; pass -IdentityClientId with the one the case should use." }
            $parts = $match[0].Key -split '/'
            $v.identitySubscriptionId = $parts[2]
            $v.identityResourceGroup = $parts[4]
            $v.identityName = $parts[-1]
        } else {
            $v.identitySubscriptionId = $v.agentSubscriptionId
            $v.identityResourceGroup = $v.resourceGroup
            $v.identityName = "$($v.agentName)-id"
        }
    }
    # Writes the identity, the subscriptions, the workspaces the grant script found and the time zone into main().
    ConfigureCode = {
        param($ctx, $toolName, $code)
        $v = $ctx.Vars
        $workspaces = ''
        $config = Join-Path $ctx.CaseDir 'sqlmi-tool-config.txt'
        if (Test-Path $config) {
            $text = Get-Content $config -Raw
            if ([regex]::Match($text, '(?m)^MANAGED_IDENTITY_CLIENT_ID = "([^"]*)"').Groups[1].Value -eq $v.identityClientId) {
                $found = [regex]::Match($text, '(?m)^LOG_ANALYTICS_WORKSPACE_IDS = "([^"]*)"').Groups[1].Value
                $workspaces = @($found -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ -match $guid }) -join ','
            }
        }
        $settings = @{
            MANAGED_IDENTITY_CLIENT_ID  = $v.identityClientId
            SUBSCRIPTION_IDS            = @($v.subscriptionIds) -join ','
            LOG_ANALYTICS_WORKSPACE_IDS = $workspaces
            LOCAL_TIMEZONE              = $v.timeZone
        }
        foreach ($name in $placeholders.Keys) {
            if ($settings[$name]) { $code = $code.Replace("$name = $($placeholders[$name])", "$name = `"$($settings[$name])`"") }
        }
        if ($workspaces) {
            Write-SreOk "Tool settings: $(@($v.subscriptionIds).Count) subscription(s), $(@($workspaces -split ',').Count) Log Analytics workspace(s), time zone $($v.timeZone)"
        } else {
            Write-SreNote 'No Log Analytics workspace of Application Insights was found: the report has no per-application impact until one is granted (README, step 3).'
        }
        $code
    }
}

try {
    $appSubscriptions = @($AppSubscriptionIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ } | Select-Object -Unique)
    foreach ($s in $appSubscriptions) { if ($s -notmatch $guid) { throw "-AppSubscriptionIds: '$s' is not a subscription ID." } }
    $workspaceIds = @($WorkspaceResourceIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Unique)
    foreach ($w in $workspaceIds) {
        if ($w -notmatch '^/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft\.OperationalInsights/workspaces/[^/]+$') {
            throw "-WorkspaceResourceIds: '$w' is not the resource ID of a Log Analytics workspace."
        }
    }
    foreach ($name in 'AppSubscriptionIds', 'WorkspaceResourceIds') { [void]$PSBoundParameters.Remove($name) }
    $values = @{
        appSubscriptionIds        = $appSubscriptions
        workspaceResourceIds      = $workspaceIds
        existingAgentId           = [string]$ExistingAgentId
        requestedIdentityClientId = [string]$IdentityClientId
    }
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @PSBoundParameters -Values $values -Hooks $hooks
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
