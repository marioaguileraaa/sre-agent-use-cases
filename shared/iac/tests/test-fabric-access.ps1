#Requires -Version 7.0
# Offline check of the script of case 11 that gives the agent its access to Microsoft Fabric. To an account without a Fabric
# license, Fabric answers 401 UserNotLicensed and the Power BI admin API answers 404: the script has to say it, because it
# looks like a missing role. The real script runs with az and the web calls replaced in memory: no sign-in, no network.
#
#   pwsh -NoProfile -File shared/iac/tests/test-fabric-access.ps1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$script = $PSScriptRoot | Split-Path | Split-Path | Split-Path | Join-Path -ChildPath '11-fabric-finops-chargeback/grant-fabric-finops-access.ps1'

function Assert-True([bool] $Condition, [string] $Message) { if (-not $Condition) { throw "FAILED: $Message" } }

function global:az {
    $line = $args -join ' '
    $global:LASTEXITCODE = 0
    switch -Regex ($line) {
        '^account show' { 'tenant'; break }
        '^account get-access-token' { 'token'; break }
        '^ad sp show|^ad group show' { 'object-id'; break }
        '^ad group member check' { 'true'; break }
        '^role assignment list' { '1'; break }
        '^resource list' { 'capacity'; break }
        default { throw "Unexpected call: az $line" }
    }
}

function global:Invoke-WebRequest {
    param($Method, $Uri, $Headers, $Body, $ContentType, [switch] $UseBasicParsing)
    $answer = if ($Uri -like '*/admin/tenantsettings') { $Fabric.Settings } elseif ($Uri -like '*/admin/groups[?]*') { $Fabric.Groups } else { throw "Unexpected call: $Method $Uri" }
    if ($answer.Status -eq 200) { return [pscustomobject]@{ Content = $answer.Body } }
    $record = [Management.Automation.ErrorRecord]::new([Exception]::new("Response status code does not indicate success: $($answer.Status)."), 'web', 'InvalidOperation', $null)
    if ($answer.Body) { $record.ErrorDetails = $answer.Body }
    throw $record
}

function Get-Screen([hashtable] $Settings, [hashtable] $Groups) {
    $global:Fabric = @{ Settings = $Settings; Groups = $Groups }
    & $script -FabricTenantId tenant -SubscriptionId one -PrincipalObjectId object-id -SkipLogin *>&1 | Out-String -Width 1000
}

try {
    $license, $readable = 'Your account has no Microsoft Fabric license\. It is not a missing role\.', @{ Status = 200; Body = '{"tenantSettings":[]}' }
    $unlicensed = @{ Status = 401; Body = '{"errorCode":"UserNotLicensed","message":"User is not licensed for Fabric"}' }
    foreach ($case in @(
            @{ Name = 'no license'; Settings = $unlicensed; Groups = @{ Status = 404 }; License = 2 },
            @{ Name = 'no license, and an answer without details'; Settings = @{ Status = 401 }; Groups = @{ Status = 404 }; License = 1; Says = 'Tenant settings: Could not read them' },
            @{ Name = 'no role'; Settings = @{ Status = 403 }; Groups = @{ Status = 401 }; License = 0; Says = 'Workspaces: Could not list them' },
            @{ Name = 'license and role'; Settings = $readable; Groups = @{ Status = 200; Body = '{"value":[]}' }; License = 0; Says = '0 of 0 workspaces' },
            @{ Name = 'license, and 404 for another reason'; Settings = $readable; Groups = @{ Status = 404 }; License = 0; Says = 'Workspaces: Could not list them' })) {
        $screen = Get-Screen $case.Settings $case.Groups
        $said = @($screen -split '\r?\n' | Select-String "^\[!!\] .*$license Sign in once at https://app\.fabric\.microsoft\.com").Count
        Assert-True ($said -eq $case.License) "$($case.Name): the license must be named $($case.License) times, and it was $said. $screen"
        Assert-True ($screen -match [regex]::Escape("$($case.Says)") -and $screen -match '\[OK\] Reader on one') "$($case.Name): the rest must go on. $screen"
    }
    Write-Output 'PASS: without a Fabric license, the script says that it is the license and not the role.'
} finally {
    Remove-Item function:az, function:Invoke-WebRequest -ErrorAction SilentlyContinue
    Remove-Variable Fabric -Scope Global -ErrorAction SilentlyContinue
}
