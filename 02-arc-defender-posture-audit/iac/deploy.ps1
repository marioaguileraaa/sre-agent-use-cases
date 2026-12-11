#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 02 (Defender for Cloud posture review) with one command: the Azure SRE Agent, Reader for its identity
    on the subscription, the LIVE tool, skill and subagent, the offline SIMULATED Arc demo and the monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. -SkipSimulation leaves out the SIMULATED demo (tool simulate-arc-defender-retail, skill and subagent
    arc-defender-retail), for an agent that only reviews real evidence. -WhatIf shows the plan and changes nothing.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Add only the LIVE path to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -SkipSimulation -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string[]] $SubscriptionIds,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipSimulation,
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force
$caseDir = Split-Path $PSScriptRoot -Parent

# The engine takes a skill's description from the front matter of its SKILL.md. The SKILL.md files of this case have
# none (the portal writes it when you paste them), so the agent receives a temporary copy with the same front matter.
$skillCopies = Join-Path ([IO.Path]::GetTempPath()) "sre-case-skills-$PID"
if ([IO.Path]::IsPathRooted([IO.Path]::GetRelativePath($caseDir, $skillCopies))) { $skillCopies = Join-Path $PSScriptRoot '.skills' }

$validate = {
    param($context)
    if ($context.Vars.skipSimulation) {
        $context.Case.tools = @($context.Case.tools | Where-Object { $_.name -ne 'simulate-arc-defender-retail' })
        $context.Case.skills = @($context.Case.skills | Where-Object { $_.name -ne 'arc-defender-retail' })
        $context.Case.agents = @($context.Case.agents | Where-Object { $_.name -ne 'arc-defender-retail' })
        Write-SreOk 'LIVE path only: the SIMULATED Arc demo is left out (-SkipSimulation)'
    }
    $null = New-Item -ItemType Directory -Force $context.Vars.skillCopies
    foreach ($skill in @($context.Case.skills)) {
        $content = Get-Content (Join-Path $context.CaseDir $skill.file) -Raw
        if ($content -match '\A---\r?\n') { continue }
        $copy = Join-Path $context.Vars.skillCopies "$($skill.name).md"
        $tools = -join (@($skill.tools) | ForEach-Object { "  - $_`n" })
        [IO.File]::WriteAllText($copy, "---`nname: $($skill.name)`ndescription: $($skill.description)`ntools:`n$tools---`n`n$content")
        $skill.file = [IO.Path]::GetRelativePath($context.CaseDir, $copy)
    }
}

$arguments = @{}
foreach ($key in $PSBoundParameters.Keys) { if ($key -ne 'SkipSimulation') { $arguments[$key] = $PSBoundParameters[$key] } }
try {
    Invoke-SreCaseDeployment -CaseDir $caseDir @arguments -Values @{ skipSimulation = [bool]$SkipSimulation; skillCopies = $skillCopies } `
        -Hooks @{ Validate = $validate }
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    Remove-Item $skillCopies -Recurse -Force -ErrorAction SilentlyContinue
}
