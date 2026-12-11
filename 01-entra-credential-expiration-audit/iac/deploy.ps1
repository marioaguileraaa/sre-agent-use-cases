#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 01 (Microsoft Entra credential expiration audit) with one command: the Azure SRE Agent, the Microsoft
    Graph application permission Application.Read.All for its identity, and the case's tool, skill, subagent and
    monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. -WhatIf shows the plan and changes nothing.

    The audit reads Microsoft Entra ID only, so the identity gets no Azure role. Application.Read.All takes a Global
    Administrator or Privileged Role Administrator: without one, the script deploys the rest and prints what is
    missing, and an administrator grants it later (Step 1 of the guide).

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Add the case to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force

# The tool sets its Client ID inside def main(), indented, where the engine's "constants" do not look.
$clientIdLine = 'MANAGED_IDENTITY_CLIENT_ID = "<YOUR_AGENT_CLIENT_ID>"'
# SKILL.md has no front matter: in the portal the skill form adds name, description and tools (Step 3). The upload
# uses a copy with that front matter, deleted when the script ends.
$skillCopy = Join-Path $PSScriptRoot '.skill-upload.md'
$hooks = @{
    Validate      = {
        param($context)
        $tool = $context.Case.tools[0].file
        if ([regex]::Matches((Get-Content (Join-Path $context.CaseDir $tool) -Raw), [regex]::Escape($clientIdLine)).Count -ne 1) {
            throw "$clientIdLine must appear once in $tool."
        }
        $skill = $context.Case.skills[0]
        $body = (Get-Content (Join-Path $context.CaseDir $skill.file) -Raw) -replace "`r`n", "`n"
        if ($body -notmatch '^---\n') {
            $front = @('---', "name: $($skill.name)", "description: $($skill.description)", 'tools:') + @($skill.tools | ForEach-Object { "  - $_" }) + '---'
            [IO.File]::WriteAllText($skillCopy, ($front -join "`n") + "`n`n" + $body, [Text.UTF8Encoding]::new($false))
            $skill.file = 'iac/.skill-upload.md'
        }
    }
    ConfigureCode = {
        param($context, $toolName, $code)
        $code.Replace($clientIdLine, "MANAGED_IDENTITY_CLIENT_ID = `"$($context.Vars.identityClientId)`"")
    }
}
try {
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @PSBoundParameters -Hooks $hooks
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    Remove-Item $skillCopy -ErrorAction SilentlyContinue
}
