#Requires -Version 7.0
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$guide = Get-Content (Join-Path $root 'examples/orphaned-resources/README.md') -Raw
$blocks = [regex]::Matches($guide, '(?s)```powershell\r?\n(.*?)```')
foreach ($block in $blocks) {
    $tokens = $null
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseInput($block.Groups[1].Value, [ref]$tokens, [ref]$errors) | Out-Null
    if ($errors.Count) { throw "Generated PowerShell does not parse: $errors" }
}
$execution = [regex]::Match($guide, '(?s)### 3B\..*?```powershell\r?\n(.*?)```').Groups[1].Value
if (-not $execution.Contains('throw')) { throw 'Existing-agent execution must validate its target' }
$fixture = Join-Path ([System.IO.Path]::GetTempPath()) ('builder-guard-' + [guid]::NewGuid().ToString())
$previous = Get-Location
try {
    New-Item -ItemType Directory -Path (Join-Path $fixture 'iac') -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $fixture 'iac/deploy.ps1') -Value 'param($Location, $ExistingAgentId) $global:DeploymentCalls++; $global:DeploymentTarget = $ExistingAgentId' -Encoding utf8
    Set-Location $fixture
    $script = [scriptblock]::Create($execution)
    foreach ($value in @($null, '', ' ', '/subscriptions/not-a-guid/resourceGroups/rg/providers/Microsoft.App/agents/agent')) {
        $existingAgentId = $value
        $global:DeploymentCalls = 0
        $blocked = $false
        try { & $script } catch {
            if ($_.Exception.Message -notlike '*resource ID*') { throw }
            $blocked = $true
        }
        if (-not $blocked -or $global:DeploymentCalls -ne 0) { throw 'An absent/invalid ID reached the deployment stub' }
    }
    $existingAgentId = '/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-example/providers/Microsoft.App/agents/sre-example'
    $global:DeploymentCalls = 0
    & $script
    if ($global:DeploymentCalls -ne 1) { throw 'A valid target did not reach the local stub exactly once' }
    if ($global:DeploymentTarget -ne $existingAgentId) { throw 'The target ID was not passed unchanged to the stub' }
    Write-Output "PASS: $($blocks.Count) PowerShell blocks parse; isolated existing-agent execution blocks missing/invalid IDs, valid ID reaches only local stub."
} finally {
    Set-Location $previous
    Remove-Item -LiteralPath $fixture -Recurse -Force
    Remove-Variable DeploymentCalls,DeploymentTarget -Scope Global -ErrorAction SilentlyContinue
}
