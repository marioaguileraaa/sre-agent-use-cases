#Requires -Version 7.0
# Offline check of the script of case 11 that gives the agent its access to Microsoft Fabric. The real script runs with az and
# the web calls replaced in memory: no sign-in, no network.
#   - To an account without a Fabric license, Fabric answers 401 UserNotLicensed and the Power BI admin API answers 404. The
#     script has to say it, because it looks like a missing role.
#   - A tenant setting changes only for the group of the agent, everything else in it stays as it was, and no answer that
#     leaves the agent without access, or opens the setting to everybody, can say OK.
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
        '^ad sp show' { 'identity'; break }
        '^ad group show' { 'group'; break }
        '^ad group member check' { if ($Fabric.CannotAdd) { 'false' } else { 'true' }; break }
        '^ad group member add' { $global:LASTEXITCODE = 1; Write-Error $Fabric.CannotAdd; break }
        '^role assignment list' { '1'; break }
        '^resource list' { 'capacity'; break }
        default { throw "Unexpected call: az $line" }
    }
}

function global:Invoke-WebRequest {
    param($Method, $Uri, $Headers, $Body, $ContentType, [switch] $UseBasicParsing)
    if ($Uri -match '/admin/tenantsettings/(\w+)/update$') {
        $name, $sent = $Matches[1], [Text.Encoding]::UTF8.GetString($Body)
        $Fabric.Sent[$name] = $sent
        $kept = if ($Fabric.Answers[$name]) { $Fabric.Answers[$name] } else { $sent }
        return [pscustomobject]@{ Content = '{"tenantSettings":[' + ($kept -replace '^\{', "{`"settingName`":`"$name`",") + ']}' }
    }
    $answer = if ($Uri -like '*/admin/tenantsettings') { $Fabric.Settings } elseif ($Uri -like '*/admin/groups[?]*') { $Fabric.Groups } else { throw "Unexpected call: $Method $Uri" }
    if ($answer.Status -eq 200) { return [pscustomobject]@{ Content = $answer.Body } }
    $record = [Management.Automation.ErrorRecord]::new([Exception]::new("Response status code does not indicate success: $($answer.Status)."), 'web', 'InvalidOperation', $null)
    if ($answer.Body) { $record.ErrorDetails = $answer.Body }
    throw $record
}

function Get-Screen([hashtable] $Settings, [hashtable] $Groups, [hashtable] $Answers = @{}, [string] $CannotAdd) {
    $global:Fabric = @{ Settings = $Settings; Groups = $Groups; Answers = $Answers; CannotAdd = $CannotAdd; Sent = @{} }
    & $script -FabricTenantId tenant -SubscriptionId one -PrincipalObjectId object-id -SkipLogin *>&1 | Out-String -Width 1000
}

# The fields of a tenant setting, as Fabric gives them.
function Get-Fields([string] $Enabled, [string[]] $Groups, [string] $More) {
    (@("`"enabled`":$Enabled") + @(if ($Groups) { '"enabledSecurityGroups":[' + ($Groups -join ',') + ']' }) + @(if ($More) { $More })) -join ','
}

# The same text for the same JSON, whatever the order of its fields is.
function Get-Sorted($Value) {
    if ($Value -is [Collections.IDictionary]) { '{' + (@($Value.Keys | Sort-Object | ForEach-Object { "$_=$(Get-Sorted $Value[$_])" }) -join ' ') + '}' }
    elseif ($Value -is [Collections.IList]) { '[' + (@($Value | ForEach-Object { Get-Sorted $_ }) -join ' ') + ']' }
    else { "$Value" }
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

    # The two settings, with what each one has before and what the request has to send. Fabric keeps the groups of a setting that is off.
    $public, $admin, $name = 'Service principals can call Fabric public APIs', 'Service principals can access read-only admin APIs', 'sg-sre-agent-fabric'
    $agent, $other, $third = '{"graphId":"group","name":"sg-sre-agent-fabric"}', '{"graphId":"other","name":"Other team"}', '{"graphId":"third","name":"Third team"}'
    $rest = '"delegateToCapacity":true,"delegateToDomain":false,"excludedSecurityGroups":[' + $third + '],"properties":[{"name":"Example","value":"true","type":"Boolean"}]'
    $denied = 'Insufficient privileges to complete the operation.'
    foreach ($case in @(
            @{ Name = 'off, with an old group'
                Before = (Get-Fields false $agent, $other), (Get-Fields true $other $rest); Sent = (Get-Fields true $agent), (Get-Fields true $other, $agent $rest)
                Says = "[OK] ${public}: Enabled for $name. The setting was off and kept other groups, which get no access: Other team", "[OK] ${admin}: Enabled for $name", "[OK] Group ${name}: Identity is a member" },
            @{ Name = 'nothing to change'
                Before = (Get-Fields true $other, $agent), (Get-Fields true)
                Says = "[OK] ${public}: Already enabled for $name", "[OK] ${admin}: Already enabled for the whole organization" },
            @{ Name = 'the setting leaves the group out'
                Before = (Get-Fields true $agent "`"excludedSecurityGroups`":[$agent]"), (Get-Fields false '' "`"excludedSecurityGroups`":[$third,$agent]")
                Says = "[!!] ${public}: $name is one of the groups that this setting leaves out", "[!!] ${admin}: $name is one of the groups that this setting leaves out" },
            @{ Name = 'Fabric answers something else, and nobody could add the identity'; List = 'value'; CannotAdd = $denied
                Before = (Get-Fields false), (Get-Fields false); Sent = (Get-Fields true $agent), (Get-Fields true $agent); After = (Get-Fields true), (Get-Fields true $other)
                Says = "[!!] ${public}: Fabric answers that this setting is now on for the WHOLE organization", "[!!] ${admin}: Fabric accepted the change, but its answer does not have $name", "[!!] Group ${name}: Could not add the identity to the group ($denied)" })) {
        $list = "{`"$($case.List ?? 'tenantSettings')`":[{`"settingName`":`"Public`",`"title`":`"$public`",$($case.Before[0])},{`"settingName`":`"Admin`",`"title`":`"$admin`",$($case.Before[1])}]}"
        $answers = if ($case.After) { @{ Public = "{$($case.After[0])}"; Admin = "{$($case.After[1])}" } } else { @{} }
        $screen = Get-Screen @{ Status = 200; Body = $list } @{ Status = 200; Body = '{"value":[]}' } $answers $case.CannotAdd
        foreach ($text in $case.Says) { Assert-True ($screen -match "(?m)^$([regex]::Escape($text))") "$($case.Name): it must say '$text'. $screen" }
        foreach ($n in 0, 1) {
            $sent = Get-Sorted ("$($global:Fabric.Sent[('Public', 'Admin')[$n]])" | ConvertFrom-Json -AsHashtable)
            $expected = if ($case.Sent) { Get-Sorted ("{$($case.Sent[$n])}" | ConvertFrom-Json -AsHashtable) } else { '' }
            Assert-True ($sent -ceq $expected) "$($case.Name): the request must be $expected, and it was $sent"
        }
    }
    Write-Output 'PASS: a tenant setting changes only for the group of the agent, and no false OK.'
} finally {
    Remove-Item function:az, function:Invoke-WebRequest -ErrorAction SilentlyContinue
    Remove-Variable Fabric -Scope Global -ErrorAction SilentlyContinue
}
