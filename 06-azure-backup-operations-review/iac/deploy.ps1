#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 06 (Azure Backup operations review) with one command: the Azure SRE Agent, Reader for its identity on
    the subscription, and the case's tool, skill, subagent and monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. The tool reads one to ten existing Recovery Services vaults of the subscription: the ones in
    -VaultIds, or every vault of the subscription when it has ten or fewer. -WhatIf shows the plan and changes nothing.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Only these vaults (full resource IDs, separated by commas).
    ./iac/deploy.ps1 -Location swedencentral -VaultIds /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.RecoveryServices/vaults/<name>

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
    [string[]] $VaultIds,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force

$hooks = @{
    # APPROVED_VAULT_IDS: one to ten full IDs of existing Recovery Services vaults in the reviewed subscription.
    Validate    = {
        param($context)
        $subscription = $context.Vars.subscriptionId
        $requested = @($context.Vars.requestedVaultIds | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        if ($requested) {
            $ids = foreach ($id in $requested) {
                if ($id -notmatch "^/subscriptions/$subscription/resourceGroups/[\w.()-]+/providers/Microsoft\.RecoveryServices/vaults/[A-Za-z0-9-]+$") {
                    throw "-VaultIds: '$id' is not the full ID of a Recovery Services vault in subscription $subscription."
                }
                $vault = Invoke-SreAz @('resource', 'show', '--ids', $id, '--query', 'id', '-o', 'tsv')
                if (-not $vault.Ok) { throw "-VaultIds: could not read $id. $($vault.Err)" }
                $vault.Out
            }
        } else {
            $list = Invoke-SreAz @('resource', 'list', '--subscription', $subscription, '--resource-type', 'Microsoft.RecoveryServices/vaults', '--query', '[].id', '-o', 'json')
            if (-not $list.Ok) { throw "Could not list the Recovery Services vaults of subscription $subscription`: $($list.Err)" }
            $ids = @($list.Out | ConvertFrom-Json)
            if (-not $ids) { throw "Subscription $subscription has no Recovery Services vault, and the tool reviews existing vaults. Pass -VaultIds, or create the vault first." }
        }
        $ids = @($ids | Sort-Object -Unique)
        if ($ids.Count -gt 10) { throw "$($ids.Count) Recovery Services vaults, and the tool reviews ten at most. Pass -VaultIds with the vaults to review." }
        $context.Vars.vaultIds = $ids
        Write-SreOk ("Recovery Services vaults the tool reviews: " + (($ids | ForEach-Object { ($_ -split '/')[-1] }) -join ', '))
    }
    # skills/azure-backup-live/SKILL.md has no front matter: in the portal it comes from the skill's Name and
    # Description (README step 4). Save the skill again with that description and front matter.
    AfterUpload = {
        param($context)
        $spec = @($context.Case.skills)[0]
        $body = (Get-Content (Join-Path $context.CaseDir $spec.file) -Raw) -replace "`r`n", "`n"
        $content = "---`nname: $($spec.name)`ndescription: $($spec.description)`n---`n`n$body"
        $agent = Invoke-SreAz @('resource', 'show', '-g', $context.Vars.resourceGroup, '-n', $context.Vars.agentName,
            '--resource-type', 'Microsoft.App/agents', '--api-version', '2026-07-01', '--query', 'properties.agentEndpoint', '-o', 'tsv')
        $token = Get-SreToken 'https://azuresre.ai'
        if (-not $agent.Ok -or -not $agent.Out -or -not $token) { Write-SreNote "Could not read the agent to save the description of skills/$($spec.name)."; return }
        $item = [ordered]@{
            name = $spec.name; type = 'Skill'; tags = @()
            properties = [ordered]@{ description = $spec.description; tools = @($spec.tools); skillContent = $content; additionalFiles = @() }
        }
        $r = Invoke-SreRest PUT "$($agent.Out.TrimEnd('/'))/api/v2/extendedAgent/skills/$($spec.name)" $token $item
        if ($r.Status -ge 200 -and $r.Status -lt 300) { Write-SreOk "skills/$($spec.name) description and front matter" }
        else { Write-SreNote "skills/$($spec.name) description failed: HTTP $($r.Status) $($r.Text)" }
    }
}

$engine = @{}
foreach ($key in $PSBoundParameters.Keys) { if ($key -ne 'VaultIds') { $engine[$key] = $PSBoundParameters[$key] } }
try {
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @engine -Values @{ requestedVaultIds = @($VaultIds | Where-Object { $_ }) } -Hooks $hooks
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
