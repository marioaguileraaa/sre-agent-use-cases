#Requires -Version 7.0
<#
.SYNOPSIS
    Gives an identity Monitoring Reader on the resources that case 16 reads: the Application Insights component(s), the
    Function App and the Web App. Nothing on their resource groups or the subscription.

.DESCRIPTION
    iac/deploy.ps1 runs it for the agent's managed identity. Someone with Owner, User Access Administrator or Role Based
    Access Control Administrator on those resources can also run it alone, for example after deploy.ps1 -SkipGrant.
    It is safe to run again: a Monitoring Reader assignment on the resource or above it is kept.

.EXAMPLE
    ./iac/grant-monitoring-reader.ps1 -PrincipalId <object ID of the identity> -Scope <component ID>,<Function App ID>,<Web App ID>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $PrincipalId,
    [Parameter(Mandatory)] [string[]] $Scope
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1')
$monitoringReader = '43d0d8ad-25c7-4714-9337-8ba259a9fe05'
$token = Get-SreToken 'https://management.azure.com'
if (-not $token) { Write-SreNote 'Sign in first with az login.'; exit 1 }

$failed = 0
foreach ($resource in @($Scope | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().TrimEnd('/') } | Where-Object { $_ } | Select-Object -Unique)) {
    $base = "https://management.azure.com$resource/providers/Microsoft.Authorization/roleAssignments"
    $filter = [uri]::EscapeDataString("principalId eq '$PrincipalId'")
    $list = Invoke-SreRest GET "${base}?api-version=2022-04-01&`$filter=$filter" $token
    if (@($list.Data.value | Where-Object { $_.properties.roleDefinitionId -like "*/$monitoringReader" -and $resource -like "$($_.properties.scope)*" }).Count) {
        Write-SreOk "Monitoring Reader on $resource (already assigned)"
        continue
    }
    $body = @{ properties = @{
            roleDefinitionId = "$resource/providers/Microsoft.Authorization/roleDefinitions/$monitoringReader"
            principalId      = $PrincipalId
            principalType    = 'ServicePrincipal'
        }
    }
    $uri = "$base/$([guid]::NewGuid())?api-version=2022-04-01"
    # A new managed identity can take a minute or two to reach Azure RBAC.
    for ($attempt = 1; $attempt -le 12; $attempt++) {
        $r = Invoke-SreRest PUT $uri $token $body
        if ($r.Status -in 200, 201, 409 -or $r.Text -notmatch 'PrincipalNotFound') { break }
        Start-Sleep -Seconds 10
    }
    if ($r.Status -in 200, 201, 409) {
        Write-SreOk "Monitoring Reader on $resource"
    } else {
        $failed++
        $reason = if ($r.Data.error.message) { $r.Data.error.message } else { "HTTP $($r.Status)" }
        Write-SreNote "Could not assign Monitoring Reader on ${resource}: $reason You need Owner, User Access Administrator or Role Based Access Control Administrator there."
    }
}
exit $(if ($failed) { 1 } else { 0 })
