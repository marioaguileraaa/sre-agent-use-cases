#Requires -Version 7.0
# Offline check of the two scripts that grant Microsoft Graph permissions with az, of cases 11 and 13. The sign-in that comes
# with Azure Cloud Shell can read Microsoft Graph, but it cannot grant permissions. So there they ask for one more, with a
# code, and only when there is something to grant. The real scripts run with az replaced in memory: no sign-in, no network,
# nothing granted.
#
#   pwsh -NoProfile -File shared/iac/tests/test-graph-grants.ps1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot | Split-Path | Split-Path | Split-Path
$tenant = '22222222-2222-2222-2222-222222222222'
$code = "az login --use-device-code --allow-no-subscriptions --tenant $tenant --only-show-errors"

function Assert-True([bool] $Condition, [string] $Message) { if (-not $Condition) { throw "FAILED: $Message" } }

function global:az {
    $line = $args -join ' '
    $Sim.Calls.Add("az $line")
    $global:LASTEXITCODE = 0
    $id = if ($line -match '00000003-0000-0000-c000-000000000000') { 'graph' } else { 'identity' }
    switch -Regex ($line) {
        '^account show .*tenantId' { $Sim.Account.tenantId; break }
        '^account show' { $Sim.Account | ConvertTo-Json -Compress; break }
        '^account set' { $Sim.Account = $Sim.Before; break }
        '^login ' {
            if ($Sim.Blocked) { $global:LASTEXITCODE = 1; break }
            $Sim.Account = @{ id = 'of-the-administrator'; tenantId = $tenant; user = @{ name = 'admin@example.com' } }
            break
        }
        '^ad sp list' { $id; break }
        '^ad sp show .*appRoles\[\]' { ConvertTo-Json $Sim.Roles -Compress; break }
        '^ad sp show' { @{ id = $id; displayName = 'id-agent'; appRoles = $Sim.Roles } | ConvertTo-Json -Depth 4 -Compress; break }
        '^role assignment list' { '[{"roleDefinitionName":"Reader"}]'; break }
        '^rest --method post' {
            if ($Sim.Account.user.cloudShellID -or $Sim.NoRole) {
                $global:LASTEXITCODE = 1
                $text = 'ERROR: Forbidden({"error":{"code":"Authorization_RequestDenied","message":"Insufficient privileges to complete the operation."}})'
                # In Windows PowerShell, an error of az stops a script that has "Stop" and reads its error stream.
                if ($Sim.WindowsPowerShell) { Write-Error $text } else { Write-Error $text -ErrorAction Continue }
                break
            }
            $Sim.Granted.Add((Get-Content ($args | Where-Object { "$_".StartsWith('@') }).Substring(1) -Raw | ConvertFrom-Json).appRoleId)
            break
        }
        '^rest .*appRoleId' { ConvertTo-Json @($Sim.Granted) -Compress; break }
        '^rest' { @{ value = @($Sim.Granted | ForEach-Object { @{ resourceId = 'graph'; appRoleId = $_ } }) } | ConvertTo-Json -Depth 4 -Compress; break }
        default { throw "Unexpected call: az $line" }
    }
}

# Windows PowerShell gives a JSON list as one object, and PowerShell 7 gives its elements.
function global:ConvertFrom-Json { process { Microsoft.PowerShell.Utility\ConvertFrom-Json -InputObject $_ -NoEnumerate:$Sim.WindowsPowerShell } }

function Invoke-Grant($Case, [string[]] $Granted = @(), [hashtable] $With = @{}, [string] $In = $tenant, [switch] $CloudShell, [switch] $WithCode, [switch] $Blocked, [switch] $NoRole, [switch] $WindowsPowerShell) {
    $before = @{ id = 'of-the-user'; tenantId = $In; user = @{ name = 'user@example.com' } }
    if ($CloudShell -and -not $WithCode) { $before.user.cloudShellID = $true }
    $global:Sim = @{
        Calls = [Collections.Generic.List[string]]::new(); Granted = [Collections.Generic.List[string]]$Granted; Before = $before; Account = $before
        Blocked = [bool]$Blocked; NoRole = [bool]$NoRole; WindowsPowerShell = [bool]$WindowsPowerShell
        Roles = @($Case.Permissions | ForEach-Object { @{ id = $_; value = $_; allowedMemberTypes = @('Application') } })
    }
    $env:ACC_CLOUD = if ($CloudShell) { 'PROD' }
    $arguments = $Case.With + $With
    $failure = ''
    try { $output = & (Join-Path $root $Case.Script) @arguments *>&1 | Out-String -Width 400 } catch { $failure = "$_" }
    [pscustomobject]@{
        Output = $output; Error = $failure; Logins = @($Sim.Calls | Where-Object { $_ -like 'az login*' }); Posts = @($Sim.Calls | Where-Object { $_ -like 'az rest --method post*' }).Count
        SignIn = $Sim.Calls.FindIndex({ param($c) $c -like 'az login*' }); Post = $Sim.Calls.FindIndex({ param($c) $c -like 'az rest --method post*' })
        Complete = -not (Compare-Object $Sim.Granted $Case.Permissions); Back = $Sim.Account.id -eq 'of-the-user'
    }
}

$before = $env:ACC_CLOUD
try {
    foreach ($case in @(
            @{ Script = '11-fabric-finops-chargeback/grant-graph-read-permissions.ps1'; With = @{ FabricTenantId = $tenant; PrincipalObjectId = 'identity' }; Look = @{ DryRun = $true }
                Permissions = 'GroupMember.Read.All', 'User.Read.All'; Login = "az login --tenant $tenant --allow-no-subscriptions" },
            @{ Script = '13-rbac-privileged-access-review/grant-rbac-review-permissions.ps1'; With = @{ IdentityClientId = 'client-id'; SubscriptionIds = 'one' }; Look = @{ SkipGraph = $true }
                Permissions = 'User.Read.All', 'Application.Read.All', 'GroupMember.Read.All', 'AuditLog.Read.All'; Login = '' })) {
        $name = Split-Path $case.Script -Leaf

        $run = Invoke-Grant $case -CloudShell
        Assert-True (($run.Logins -join '|') -eq $code -and $run.SignIn -lt $run.Post) "${name}: Cloud Shell must ask for one sign-in with a code before the first grant. $($Sim.Calls -join "`n")"
        Assert-True ($run.Output -match 'Sign in once more, with the code below' -and $run.Complete -and $run.Back) "${name}: it must explain it, grant everything and go back to the subscription. $($run.Output) $($run.Error)"
        foreach ($quiet in (Invoke-Grant $case -CloudShell -Granted $case.Permissions), (Invoke-Grant $case -CloudShell -With $case.Look)) {
            Assert-True (-not $quiet.Logins -and -not $quiet.Posts -and -not $quiet.Error) "${name}: with nothing to grant it must ask for nothing. $($quiet.Error)"
        }
        $run = Invoke-Grant $case -CloudShell -WithCode
        Assert-True (-not $run.Logins -and $run.Complete) "${name}: a session that is already signed in with a code must not ask again"
        $run = Invoke-Grant $case -CloudShell -Blocked
        Assert-True ($run.Error -match 'run this script from PowerShell on your computer' -and -not $run.Posts) "${name}: without the sign-in nothing must be granted. $($run.Error)"
        $run = Invoke-Grant $case -CloudShell -NoRole
        Assert-True ($run.Error -match 'role is missing or not active' -and $run.Error.Contains("sign in again (az login --use-device-code --allow-no-subscriptions --tenant $tenant)") -and $run.Posts -eq 1 -and $run.Back) "${name}: a 403 must say that the role is missing or not active. $($run.Error)"

        foreach ($windows in $false, $true) {
            $run = Invoke-Grant $case -Granted $case.Permissions[0] -WindowsPowerShell:$windows
            Assert-True (($run.Logins -join '|') -eq $case.Login -and $run.Posts -eq $case.Permissions.Count - 1 -and $run.Complete) "${name}: outside Cloud Shell it must sign in as always and grant only what is missing, Windows PowerShell=$windows. $($run.Error)"
            $run = Invoke-Grant $case -NoRole -WindowsPowerShell:$windows
            Assert-True ($run.Error -match 'role is missing or not active' -and $run.Error -notmatch 'use-device-code') "${name}: a 403 outside Cloud Shell, Windows PowerShell=$windows. $($run.Error)"
        }
    }
    $run = Invoke-Grant @{ Script = '11-fabric-finops-chargeback/grant-graph-read-permissions.ps1'; With = @{ FabricTenantId = $tenant; PrincipalObjectId = 'identity' }; Permissions = @('User.Read.All') } -CloudShell -In 'another-tenant'
    Assert-True ($run.Error -match "Run: az login --use-device-code --allow-no-subscriptions --tenant $tenant" -and -not $run.Posts) "case 11 in another tenant must give the command. $($run.Error)"

    Write-Output 'PASS: in Cloud Shell, both scripts ask for a sign-in with a code before the first grant, and only when something is missing.'
} finally {
    $env:ACC_CLOUD = $before
    Remove-Item function:az, function:ConvertFrom-Json -ErrorAction SilentlyContinue
    Remove-Variable Sim -Scope Global -ErrorAction SilentlyContinue
}
