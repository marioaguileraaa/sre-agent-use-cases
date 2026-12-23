#Requires -Version 7.0
# Offline check: what each iac/deploy.ps1 does without the options of Install.ps1. The calls to Azure, the parameters of the
# deployment, what is sent to the agent and every line of the screen, compared with deploy-baseline.txt.
#
#   pwsh -NoProfile -File shared/iac/tests/test-deploy-unchanged.ps1            # stops at the first difference
#   pwsh -NoProfile -File shared/iac/tests/test-deploy-unchanged.ps1 -Update    # after a change on purpose: writes the file again
[CmdletBinding()]
param([switch] $Update)

. "$PSScriptRoot/azure-mock.ps1"
$baseline = Join-Path $PSScriptRoot 'deploy-baseline.txt'

function Get-Record([string] $Case, [hashtable] $With, [scriptblock] $Before = {}) {
    # The calls and the screen, in order and without what changes in each run or each computer. $Before prepares Azure; if it gives
    # back an agent, the case goes into it.
    Reset-Azure
    $agent = & $Before
    if ($agent) { $With = $With + @{ ExistingAgentId = $agent } }
    & (Join-Path $copy "$Case/iac/deploy.ps1") -Location swedencentral @With *>&1 | Out-String -Stream -Width 1000 | ForEach-Object { $Azure.Log.Add($_.TrimEnd()) }
    $places = @{
        $copy = '<repository>'; ([IO.Path]::GetTempPath().TrimEnd('\', '/')) = '<temp>'; $prod = '<Contoso-Prod>'; $tenant = '<tenant>'
        '33333333-3333-3333-3333-333333330001' = '<client ID>'; '44444444-4444-4444-4444-444444440001' = '<object ID>'; '55555555-5555-5555-5555-555555555555' = '<user>'
    }
    $lines = foreach ($line in $Azure.Log) {
        foreach ($place in $places.Keys | Sort-Object Length -Descending) { $line = $line.Replace($place, $places[$place]) }
        $line -replace 'roleAssignments/[0-9a-f-]{36}', 'roleAssignments/<new>' -replace '(?<=<(repository|temp)>\S*)\\', '/' -replace 'Done in \d+:\d+', 'Done in <time>' `
            -replace '\[\d+ inputs\]', '[inputs]' -replace '\(\d+ inputs,', '(inputs,' -replace ": \d+ characters, starting '.*", ': <text>' -replace 'approle-[0-9a-f-]{36}', 'approle-<new>'
    }
    "######## $Case$(-join ($With.Keys | Sort-Object | ForEach-Object { " -$_" }))$(if ("$Before") { "   Azure: $("$Before".Trim())" })"
    $lines | Where-Object { $_ }
}

try {
    $cases = (Get-ChildItem $copy -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'iac/case.json') } | Sort-Object Name).Name
    $health, $finops, $secrets = '05-service-health-events-review', '15-azure-finops-monthly-review', '01-entra-credential-expiration-audit'
    $record = @(
        foreach ($case in $cases) {
            $with = if ($case -like '16-*') { @{ AppInsightsId = "/subscriptions/$prod/resourceGroups/rg-shop/providers/Microsoft.Insights/components/appi-shop"; FunctionAppId = "/subscriptions/$prod/resourceGroups/rg-shop/providers/Microsoft.Web/sites/func-shop" } } else { @{} }
            Get-Record $case $with
            Get-Record $case ($with + @{ WhatIf = $true })
            Get-Record $case $with { New-Agent 'sre-platform' 'rg-platform' }
        }
        # What the parameters and the answers of Azure change.
        Get-Record $health @{ ResourceGroup = 'rg-platform'; AgentName = 'sre-platform' } { $null = New-Agent 'sre-platform' 'rg-platform' -Hosts 'other.contoso.example' }
        Get-Record $health @{ SkipGrant = $true; SkipScheduledTask = $true }
        Get-Record $finops @{ SubscriptionIds = $prod, $dev; ClientName = 'Contoso' }
        Get-Record $finops @{ ManagementGroupId = 'mg-contoso' }
        Get-Record $secrets @{} { $Azure.GraphAdmin = $false }
        Get-Record $health @{} { $Azure.NoRoleIn = @($prod) }
        Get-Record $health @{} { $Azure.Off = @('Microsoft.App') }
        Get-Record $health @{} { $Azure.Fail = '^deployment sub create' }
        Get-Record $health @{} { $Azure.AgentApi = $false }
    )
    if ($Update) { [IO.File]::WriteAllText($baseline, ($record -join "`n") + "`n"); Write-Output "deploy-baseline.txt has $($record.Count) lines."; return }

    $before = [IO.File]::ReadAllLines($baseline)
    $run = ''
    for ($i = 0; $i -lt [Math]::Max($before.Count, $record.Count); $i++) {
        if ($i -lt $record.Count -and $record[$i] -like '######## *') { $run = $record[$i].Substring(9) }
        Assert-True ($before[$i] -ceq $record[$i]) "$run does something else (line $($i + 1) of deploy-baseline.txt).`n   before: $($before[$i])`n   now:    $($record[$i])"
    }
    Write-Output "PASS: $(@($record -like '######## *').Count) runs of iac/deploy.ps1 make the same calls and write the same."
} finally { Remove-Azure }
