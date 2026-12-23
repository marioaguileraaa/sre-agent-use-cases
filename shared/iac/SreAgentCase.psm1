#Requires -Version 7.0
# Shared engine of the one-command deployments of the field guide cases. Each case has iac/case.json (what to deploy)
# and iac/deploy.ps1 (a few lines that call Invoke-SreCaseDeployment). See README.md in this folder.

$script:RoleIds = @{
    'Reader'                 = 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
    'Cost Management Reader' = '72fafb9e-0641-4937-9268-a91bfd8191a3'
    'Monitoring Reader'      = '43d0d8ad-25c7-4714-9337-8ba259a9fe05'
    'Log Analytics Reader'   = '73c42c96-874c-492b-b04d-ab87d138a893'
    'Security Reader'        = '39bc4728-0917-49c7-9d2c-d95423bc2eb4'
    'Billing Reader'         = 'fa23ad8b-c56e-40d8-ac0c-ce449e1d2c64'
}
$script:GraphAppId = '00000003-0000-0000-c000-000000000000'
$script:NoAgentToken = 'Could not get a token for the agent API. Run az login again.'
# In Cloud Shell, the progress bar of Invoke-WebRequest makes a large answer many times slower. This turns it off only
# inside this module: the session of the person who runs it does not change.
$ProgressPreference = 'SilentlyContinue'

function Write-SreStep([string] $Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Write-SreOk([string] $Text) { Write-Host "   OK  $Text" -ForegroundColor Green }
function Write-SreNote([string] $Text) { Write-Host "   !!  $Text" -ForegroundColor Yellow }
function Write-SreLine([string] $Text) { Write-Host "       $Text" }
function Stop-SreDeploy([string] $Text) { throw $Text }

function Invoke-SreAz([string[]] $Arguments) {
    $PSNativeCommandUseErrorActionPreference = $false
    $errorFile = [IO.Path]::GetTempFileName()
    try {
        $out = & az @Arguments --only-show-errors 2> $errorFile
        [pscustomobject]@{
            Ok  = ($LASTEXITCODE -eq 0)
            Out = ($out | Out-String).Trim()
            Err = ((Get-Content $errorFile -Raw) + '').Trim()
        }
    } finally {
        Remove-Item $errorFile -ErrorAction SilentlyContinue
    }
}

function Get-SreToken([string] $Resource) {
    $r = Invoke-SreAz @('account', 'get-access-token', '--resource', $Resource, '--query', 'accessToken', '-o', 'tsv')
    if ($r.Ok -and $r.Out) { $r.Out } else { $null }
}

# REST calls use Invoke-WebRequest, not "az rest": on Windows az is a .cmd file and cmd.exe can cut a URL at '&'.
function Invoke-SreRest([string] $Method, [string] $Uri, [string] $Token, $Body) {
    $request = @{
        Method = $Method; Uri = $Uri; Headers = @{ Authorization = "Bearer $Token" }
        SkipHttpErrorCheck = $true; TimeoutSec = 180
    }
    if ($null -ne $Body) {
        $request.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30 -Compress))
        $request.ContentType = 'application/json; charset=utf-8'
    }
    try {
        $response = Invoke-WebRequest @request
    } catch {
        return [pscustomobject]@{ Status = 0; Data = $null; Text = $_.Exception.Message }
    }
    $text = [string]$response.Content
    $data = $null
    if ($text) { try { $data = $text | ConvertFrom-Json -Depth 64 } catch { $data = $null } }
    [pscustomobject]@{ Status = [int]$response.StatusCode; Data = $data; Text = $text }
}

function Format-SreRegion([string] $Name) { ($Name -replace '\s', '').ToLowerInvariant() }

# The first text code block under a Markdown heading, or the whole file when no heading is given.
function Get-SreTextBlock([string] $Path, [string] $Heading) {
    if (-not (Test-Path $Path)) { Stop-SreDeploy "File not found: $Path" }
    $text = (Get-Content $Path -Raw) -replace "`r`n", "`n"
    if (-not $Heading) { return $text.Trim() }
    $lines = $text -split "`r?`n"
    $start = -1
    $level = 0
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^(#{1,6})\s+(.*?)\s*$' -and $Matches[2].Trim() -eq $Heading.Trim()) {
            $start = $i
            $level = $Matches[1].Length
            break
        }
    }
    if ($start -lt 0) { Stop-SreDeploy "Heading '$Heading' not found in $(Split-Path $Path -Leaf)." }
    $i = $start + 1
    while ($i -lt $lines.Count) {
        $line = $lines[$i]
        if ($line -match '^(#{1,6})\s' -and $Matches[1].Length -le $level) { break }
        if ($line -match '^(`{3,}|~{3,})\s*([\w+-]*)\s*$') {
            $fence = $Matches[1]
            $language = $Matches[2].ToLowerInvariant()
            $body = [System.Collections.Generic.List[string]]::new()
            $i++
            while ($i -lt $lines.Count -and $lines[$i] -notmatch ('^' + [regex]::Escape($fence) + '\s*$')) {
                $body.Add($lines[$i])
                $i++
            }
            if ($language -in '', 'text', 'txt', 'plaintext', 'markdown', 'md') { return ($body -join "`n") }
        }
        $i++
    }
    Stop-SreDeploy "No text code block under '$Heading' in $(Split-Path $Path -Leaf)."
}

function ConvertTo-SrePyString([string] $Value) { '"' + ($Value -replace '\\', '\\' -replace '"', '\"') + '"' }

# Sets NAME = <literal> where NAME is assigned once at the start of a line (indented inside a function too); $null
# when the file does not assign it.
function Set-SreConstant([string] $Code, [string] $Name, [string] $Literal) {
    $pattern = '(?m)^([ \t]*' + [regex]::Escape($Name) + '[ \t]*(?::[^=\r\n]+)?=[ \t]*)("(?:[^"\\\r\n]|\\.)*"|''(?:[^''\\\r\n]|\\.)*''|\[[^\]\r\n]*\]|None)'
    $found = [regex]::Matches($Code, $pattern)
    if ($found.Count -eq 0) { return $null }
    if ($found.Count -gt 1) { Stop-SreDeploy "$Name is assigned $($found.Count) times at the start of a line; it must be assigned once." }
    $m = $found[0]
    $Code.Substring(0, $m.Index) + $m.Groups[1].Value + $Literal + $Code.Substring($m.Index + $m.Length)
}

# The inputs the portal reads from def main(...), described from the JSON schema when the case has one.
function Get-SreMainParameters([string] $Code, [string] $SchemaPath) {
    $signature = [regex]::Match($Code, '(?ms)^def main\((.*?)\)\s*(?:->\s*[^:\r\n]+)?:')
    if (-not $signature.Success) { Stop-SreDeploy 'def main(...) was not found in the tool file.' }
    $schema = $null
    if ($SchemaPath) { $schema = Get-Content $SchemaPath -Raw | ConvertFrom-Json -AsHashtable }
    $list = [System.Collections.Generic.List[object]]::new()
    $pattern = '(\w+)\s*:\s*(\w+)\s*(?:=\s*("(?:[^"\\]|\\.)*"|''(?:[^''\\]|\\.)*''|[^,\r\n)]+))?'
    foreach ($m in [regex]::Matches($signature.Groups[1].Value, $pattern)) {
        $name = $m.Groups[1].Value
        $type = switch ($m.Groups[2].Value) { 'int' { 'int' } 'float' { 'float' } 'bool' { 'bool' } default { 'string' } }
        $hasDefault = $m.Groups[3].Success
        $default = $m.Groups[3].Value.Trim()
        $property = if ($schema -and $schema.properties) { $schema.properties[$name] } else { $null }
        $text = if ($property -and $property.description) { [string]$property.description } else { $name }
        if ($hasDefault) {
            $shown = $default.Trim('"').Trim("'")
            $text += if ($type -eq 'string') { " Default: '$shown'" } else { " Default: $shown" }
        }
        if ($property -and $property.enum) { $text += ' Allowed: [' + (($property.enum | ForEach-Object { "'$_'" }) -join ', ') + ']' }
        $list.Add([ordered]@{ name = $name; type = $type; description = $text; required = (-not $hasDefault) })
    }
    , $list.ToArray()
}

function Expand-SreValue($Value, [hashtable] $Vars) {
    if ($Value -isnot [string]) { return , $Value }
    $whole = [regex]::Match($Value, '^\{(\w+)\}$')
    if ($whole.Success) {
        if (-not $Vars.ContainsKey($whole.Groups[1].Value)) { Stop-SreDeploy "Unknown value {$($whole.Groups[1].Value)} in iac/case.json." }
        return , $Vars[$whole.Groups[1].Value]
    }
    [regex]::Replace($Value, '\{(\w+)\}', {
            param($m)
            if (-not $Vars.ContainsKey($m.Groups[1].Value)) { Stop-SreDeploy "Unknown value {$($m.Groups[1].Value)} in iac/case.json." }
            (@($Vars[$m.Groups[1].Value]) -join ',')
        })
}

function Get-SreRoleId([string] $Role, [string] $Scope, [string] $Token) {
    if ($Role -match '^[0-9a-fA-F-]{36}$') { return $Role.ToLowerInvariant() }
    if ($script:RoleIds.ContainsKey($Role)) { return $script:RoleIds[$Role] }
    $filter = [uri]::EscapeDataString("roleName eq '$Role'")
    $r = Invoke-SreRest GET "https://management.azure.com$Scope/providers/Microsoft.Authorization/roleDefinitions?api-version=2022-04-01&`$filter=$filter" $Token
    $id = @($r.Data.value)[0].name
    if (-not $id) { Stop-SreDeploy "Azure role '$Role' was not found." }
    $id
}

function Grant-SreRole([string] $PrincipalId, [string] $Role, [string] $Scope) {
    $token = Get-SreToken 'https://management.azure.com'
    $roleId = Get-SreRoleId $Role $Scope $token
    $filter = [uri]::EscapeDataString("principalId eq '$PrincipalId'")
    $list = Invoke-SreRest GET "https://management.azure.com$Scope/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&`$filter=$filter" $token
    if (@($list.Data.value | Where-Object { $_.properties.roleDefinitionId -like "*/$roleId" -and $Scope -like "$($_.properties.scope)*" }).Count) {
        Write-SreOk "$Role on $Scope (already assigned)"
        return $true
    }
    $body = @{ properties = @{
            roleDefinitionId = "$Scope/providers/Microsoft.Authorization/roleDefinitions/$roleId"
            principalId      = $PrincipalId
            principalType    = 'ServicePrincipal'
        }
    }
    $uri = "https://management.azure.com$Scope/providers/Microsoft.Authorization/roleAssignments/$([guid]::NewGuid())?api-version=2022-04-01"
    for ($attempt = 1; $attempt -le 12; $attempt++) {
        $r = Invoke-SreRest PUT $uri $token $body
        if ($r.Status -in 200, 201) { Write-SreOk "$Role on $Scope"; return $true }
        if ($r.Status -eq 409) { Write-SreOk "$Role on $Scope (already assigned)"; return $true }
        if ($r.Text -notmatch 'PrincipalNotFound') { break }
        Start-Sleep -Seconds 10
    }
    $reason = if ($r.Data.error.message) { $r.Data.error.message } else { "HTTP $($r.Status)" }
    Write-SreNote "Could not assign $Role on ${Scope}: $reason You need Owner, User Access Administrator or Role Based Access Control Administrator there."
    $false
}

function Grant-SreGraphAppRoles([string] $PrincipalId, [string[]] $Permissions) {
    $token = Get-SreToken 'https://graph.microsoft.com'
    $graph = Invoke-SreRest GET "https://graph.microsoft.com/v1.0/servicePrincipals(appId='$script:GraphAppId')?`$select=id,appRoles" $token
    if ($graph.Status -ne 200) { Write-SreNote "Could not read Microsoft Graph in this tenant (HTTP $($graph.Status))."; return $false }
    $assigned = $null
    for ($attempt = 1; $attempt -le 12; $attempt++) {
        $assigned = Invoke-SreRest GET "https://graph.microsoft.com/v1.0/servicePrincipals/$PrincipalId/appRoleAssignments" $token
        if ($assigned.Status -eq 200) { break }
        Start-Sleep -Seconds 10
    }
    $ok = $true
    foreach ($permission in $Permissions) {
        $role = $graph.Data.appRoles | Where-Object { $_.value -eq $permission -and $_.allowedMemberTypes -contains 'Application' } | Select-Object -First 1
        if (-not $role) { Write-SreNote "Microsoft Graph has no application permission $permission."; $ok = $false; continue }
        if (@($assigned.Data.value | Where-Object { $_.appRoleId -eq $role.id }).Count) { Write-SreOk "Microsoft Graph $permission (already granted)"; continue }
        $body = @{ principalId = $PrincipalId; resourceId = $graph.Data.id; appRoleId = $role.id }
        $r = Invoke-SreRest POST "https://graph.microsoft.com/v1.0/servicePrincipals/$PrincipalId/appRoleAssignments" $token $body
        if ($r.Status -eq 201) { Write-SreOk "Microsoft Graph $permission"; continue }
        $ok = $false
        if ($r.Status -eq 403) {
            Write-SreNote "Your account cannot grant Microsoft Graph ${permission}: the Global Administrator or Privileged Role Administrator role is missing or not active."
        } else {
            Write-SreNote "Microsoft Graph $permission failed: HTTP $($r.Status) $($r.Data.error.message)"
        }
    }
    $ok
}

# PUT /api/v2/extendedAgent/{kind}/{name}; a new agent and your role on it can take a few minutes to answer.
function Set-SreAgentItem([string] $Endpoint, [string] $Kind, [string] $Name, [string] $Type, $Properties) {
    $uri = "$Endpoint/api/v2/extendedAgent/$Kind/$([uri]::EscapeDataString($Name))"
    $body = [ordered]@{ name = $Name; type = $Type; tags = @(); properties = $Properties }
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        $r = Invoke-SreRest PUT $uri $script:AgentToken $body
        if ($r.Status -ge 200 -and $r.Status -lt 300) { return $true }
        if ($r.Status -notin 0, 401, 403, 404, 408, 429, 500, 502, 503, 504) { break }
        if ($attempt -eq 1) { Write-SreNote "$Kind/$Name answered HTTP $($r.Status); waiting for the agent and your role to be ready (up to 5 minutes)." }
        Start-Sleep -Seconds 10
        $script:AgentToken = Get-SreAgentToken
    }
    Write-SreNote "$Kind/$Name failed: HTTP $($r.Status) $($r.Text)"
    $false
}

function Find-SreAgentToken {
    foreach ($audience in 'https://azuresre.ai', 'https://azuresre.dev') {
        $token = Get-SreToken $audience
        if ($token) { return $token }
    }
}

function Get-SreAgentToken {
    $token = Find-SreAgentToken
    if (-not $token) { Stop-SreDeploy $script:NoAgentToken }
    $token
}

# Call it before anything is created. Azure Cloud Shell signs you in by itself, but that sign-in only gets tokens for a
# fixed list of services and the agent API is not one of them (https://github.com/Azure/CloudShell/issues/655), so there
# the user signs in once more, with a code. Returns the account of "az account show" that the deployment has to use.
function Connect-SreAgentApi($Account) {
    if (Find-SreAgentToken) { return $Account }
    if (-not $env:ACC_CLOUD) { Stop-SreDeploy $script:NoAgentToken }
    $PSNativeCommandUseErrorActionPreference = $false
    Write-SreNote "Sign in once more, with the code below: the sign-in that comes with Cloud Shell has no access to the agent API."
    Write-SreLine 'Nothing has been created yet. If your organization blocks sign-in with a code, press Ctrl+C and run this from'
    Write-SreLine 'PowerShell 7 on your computer.'
    # az writes the code to the error stream, which stays on the screen; with a pipe it does not ask for a subscription.
    & az login --use-device-code --tenant $Account.tenantId --only-show-errors | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Stop-SreDeploy 'The sign-in did not finish, and nothing was created. If your organization blocks sign-in with a code, run this from PowerShell 7 on your computer, after az login.'
    }
    $null = Invoke-SreAz @('account', 'set', '--subscription', $Account.id)
    $current = Invoke-SreAz @('account', 'show', '-o', 'json')
    $new = if ($current.Ok) { $current.Out | ConvertFrom-Json }
    if ($new.id -ne $Account.id -or $new.user.cloudShellID) {
        # az keeps the Cloud Shell entry of a subscription that the new account cannot see.
        Stop-SreDeploy "The account you signed in with has no access to subscription '$($Account.name)' ($($Account.id)), and nothing was created. Run this again and sign in with one that has it."
    }
    $null = Get-SreAgentToken
    $new
}

# The claims of a token, or nothing. They only say who signed in; the token is never shown.
function Read-SreTokenClaims([string] $Token) {
    $part = ($Token -split '\.')[1]
    if (-not $part) { return }
    $part = $part.Replace('-', '+').Replace('_', '/')
    try { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($part + '=' * ((4 - $part.Length % 4) % 4))) | ConvertFrom-Json } catch { return }
}

# The user who deploys: id, upn and guest. It comes from Microsoft Graph or, when Graph does not answer, from the token of
# Azure Resource Manager: some organizations limit Graph in Azure CLI, and a continuous access policy can revoke only that token.
function Get-SreSignedInUser($Account) {
    $query = @('ad', 'signed-in-user', 'show', '--query', '{id:id, upn:userPrincipalName}', '-o', 'json')
    $me = Invoke-SreAz $query
    if (-not $me.Ok -and $me.Err -match 'InteractionRequired|TokenCreatedWithOutdatedPolicies|Continuous access') {
        # Continuous access evaluation can revoke the cached Microsoft Graph token; asking for a new one usually renews it.
        $null = Get-SreToken 'https://graph.microsoft.com'
        $me = Invoke-SreAz $query
    }
    if ($me.Ok) {
        $user = $me.Out | ConvertFrom-Json
        return [pscustomobject]@{ id = $user.id; upn = $user.upn; guest = $user.upn -match '#EXT#' }
    }
    $claims = Read-SreTokenClaims (Get-SreToken 'https://management.azure.com')
    $isUser = if ($claims.idtyp) { $claims.idtyp -eq 'user' } else { [bool]$claims.scp }  # an application has no delegated scope
    if (-not $isUser -or $claims.tid -ne $Account.tenantId -or -not ($claims.oid -as [guid])) {
        Stop-SreDeploy "Could not read your user in Microsoft Entra ID: $($me.Err) Run az login again, then this script."
    }
    Write-SreNote 'Microsoft Graph did not answer, so your user comes from your Azure sign-in.'
    [pscustomobject]@{
        id    = $claims.oid
        upn   = @($claims.upn, $claims.unique_name, $claims.oid | Where-Object { $_ })[0]
        guest = [bool]($claims.idp -and $claims.idp -ne $claims.iss)  # somebody whose account is in another organization
    }
}

# What "az deployment sub what-if" and "create" need for agent.bicep: the arguments, with a file for the parameters, and whether
# the agent is already there. -Name and -Options are for Install.ps1: other names, and a resource group that stays as it is.
function New-SreAgentDeployment {
    param(
        [string] $Location, [string] $ResourceGroup, [string] $AgentName, [string] $DeployerObjectId, [string] $ModelProvider = 'OpenAI',
        [string[]] $ExtraAllowedHosts, [System.Collections.IDictionary] $Tags, [string] $Name = "sre-case-$AgentName", [System.Collections.IDictionary] $Options = @{}
    )
    # Deploying onto an agent that already exists keeps the hosts it allows (another case may need them) and the
    # feature flags the service set on it (experimentalSettings), which a template without them would clear.
    $extraHosts = @($ExtraAllowedHosts | Where-Object { $_ })
    $experimental = @{}
    $exists = $false
    $current = Invoke-SreAz @('resource', 'show', '-g', $ResourceGroup, '-n', $AgentName, '--resource-type', 'Microsoft.App/agents', '--api-version', '2026-07-01', '--query', '{hosts: properties.sandboxConfiguration.egress.allowedHosts, flags: properties.experimentalSettings}', '-o', 'json')
    if ($current.Ok -and $current.Out) {
        $exists = $true
        $now = $current.Out | ConvertFrom-Json -AsHashtable
        if ($now.hosts) { $extraHosts = @(@($extraHosts) + @($now.hosts) | Where-Object { $_ } | Select-Object -Unique) }
        if ($now.flags) { $experimental = $now.flags }
    }
    $parameters = [ordered]@{
        location          = @{ value = $Location }
        resourceGroupName = @{ value = $ResourceGroup }
        agentName         = @{ value = $AgentName }
        deployerObjectId  = @{ value = $DeployerObjectId }
        modelProvider     = @{ value = $ModelProvider }
        extraAllowedHosts = @{ value = $extraHosts }
        experimentalSettings = @{ value = $experimental }
        tags              = @{ value = $Tags }
    }
    foreach ($key in $Options.Keys) { $parameters[$key] = @{ value = $Options[$key] } }
    $parametersFile = Join-Path ([IO.Path]::GetTempPath()) "sre-case-$AgentName.parameters.json"
    [ordered]@{
        '$schema'      = 'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#'
        contentVersion = '1.0.0.0'
        parameters     = $parameters
    } | ConvertTo-Json -Depth 6 | Set-Content $parametersFile -Encoding utf8
    [pscustomobject]@{
        Arguments = @('--name', $Name, '--location', $Location, '--template-file', (Join-Path $PSScriptRoot 'agent.bicep'), '--parameters', "@$parametersFile")
        File      = $parametersFile
        Exists    = $exists
    }
}

# Creates or updates the agent of New-SreAgentDeployment and waits until it has an address.
function Install-SreAgent($Deployment) {
    $result = Invoke-SreAz (@('deployment', 'sub', 'create') + $Deployment.Arguments + @('--query', 'properties.outputs', '-o', 'json'))
    Remove-Item $Deployment.File -ErrorAction SilentlyContinue
    if (-not $result.Ok) { Stop-SreDeploy "The deployment failed: $($result.Err)" }
    $outputs = $result.Out | ConvertFrom-Json
    $agent = [pscustomobject]@{
        Id = $outputs.agentId.value; ClientId = $outputs.identityClientId.value; PrincipalId = $outputs.identityPrincipalId.value
        Endpoint = $outputs.agentEndpoint.value
    }
    for ($i = 0; $i -lt 30 -and -not $agent.Endpoint; $i++) {
        Start-Sleep -Seconds 10
        $agent.Endpoint = (Invoke-SreAz @('resource', 'show', '--ids', $agent.Id, '--api-version', '2026-07-01', '--query', 'properties.agentEndpoint', '-o', 'tsv')).Out
    }
    if (-not $agent.Endpoint) { Stop-SreDeploy 'The agent has no endpoint yet. Wait a few minutes and run this again.' }
    $agent
}

# -ForInstaller: Install.ps1 checks and creates the agent once for all its cases. Then this function only takes care of the case
# and, instead of the summary, gives back what it did.
function Invoke-SreCaseDeployment {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)] [string] $CaseDir,
        [Parameter(Mandatory)] [string] $Location,
        [string] $ResourceGroup,
        [string] $AgentName,
        [string[]] $SubscriptionIds,
        [string] $ManagementGroupId,
        [string] $ExistingAgentId,
        [string] $IdentityClientId,
        [string] $ModelProvider = 'OpenAI',
        [string] $TimeZone = 'Europe/Madrid',
        [switch] $SkipGrant,
        [switch] $SkipScheduledTask,
        [switch] $WhatIf,
        [switch] $ForInstaller,
        [hashtable] $Values = @{},
        [hashtable] $Hooks = @{}
    )
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $false
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $caseName = Split-Path $CaseDir -Leaf
    $manifestPath = Join-Path $CaseDir 'iac/case.json'
    if (-not (Test-Path $manifestPath)) { Stop-SreDeploy "iac/case.json not found in $caseName." }
    $case = Get-Content $manifestPath -Raw | ConvertFrom-Json -AsHashtable
    if (-not $ResourceGroup) { $ResourceGroup = $case.resourceGroup }
    if (-not $AgentName) { $AgentName = $case.agentName }
    if ($AgentName -notmatch '^[a-z][a-z0-9-]{2,39}$') { Stop-SreDeploy "Agent name '$AgentName': 3 to 40 lowercase letters, digits or hyphens, starting with a letter." }

    # ------------------------------------------------------------------ 1. Prerequisites
    Write-SreStep 'Checking prerequisites'
    $account = Invoke-SreAz @('account', 'show', '-o', 'json')
    if (-not $account.Ok) { Stop-SreDeploy 'Sign in first with az login.' }
    $account = $account.Out | ConvertFrom-Json
    if ($account.user.type -ne 'user') { Stop-SreDeploy "Signed in as a $($account.user.type). Run it as a user." }
    if (-not $WhatIf) { $account = Connect-SreAgentApi $account }
    $me = Get-SreSignedInUser $account
    Write-SreOk "Subscription '$($account.name)' ($($account.id)), tenant $($account.tenantId), user $($me.upn)"

    $subscriptions = @()
    if ($SubscriptionIds) {
        $subscriptions = @($SubscriptionIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ } | Select-Object -Unique)
        foreach ($s in $subscriptions) { if ($s -notmatch '^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$') { Stop-SreDeploy "-SubscriptionIds: '$s' is not a subscription ID." } }
    } else {
        $subscriptions = @($account.id.ToLowerInvariant())
    }
    if ($case.maxSubscriptions -and $subscriptions.Count -gt [int]$case.maxSubscriptions) {
        Stop-SreDeploy "This case reviews $($case.maxSubscriptions) subscription(s) per agent; -SubscriptionIds has $($subscriptions.Count)."
    }
    if ($ManagementGroupId -and $case.maxSubscriptions) {
        Stop-SreDeploy 'This case reviews one subscription: use -SubscriptionIds instead of -ManagementGroupId.'
    }
    if ($ManagementGroupId) {
        $roleScopes = @("/providers/Microsoft.Management/managementGroups/$ManagementGroupId")
        $scopeLabel = "management group $ManagementGroupId"
    } else {
        $roleScopes = @($subscriptions | ForEach-Object { "/subscriptions/$_" })
        $scopeLabel = if ($subscriptions.Count -eq 1 -and $subscriptions[0] -eq $account.id.ToLowerInvariant()) { "subscription '$($account.name)'" } else { "$($subscriptions.Count) subscription(s)" }
    }

    $existing = $null
    if ($ExistingAgentId) {
        $agentResource = Invoke-SreAz @('resource', 'show', '--ids', $ExistingAgentId, '--api-version', '2026-07-01', '-o', 'json')
        if (-not $agentResource.Ok) { Stop-SreDeploy "Could not read the agent $ExistingAgentId`: $($agentResource.Err)" }
        $existing = $agentResource.Out | ConvertFrom-Json -AsHashtable
        $AgentName = $existing.name
        $ResourceGroup = $existing.resourceGroup
        Write-SreOk "Existing agent $AgentName in $ResourceGroup"
    } elseif (-not $ForInstaller) {
        $agentRegions = (Invoke-SreAz @('provider', 'show', '-n', 'Microsoft.App', '--query', "resourceTypes[?resourceType=='agents'].locations | [0]", '-o', 'json')).Out | ConvertFrom-Json
        if ($agentRegions -and -not ($agentRegions | Where-Object { (Format-SreRegion $_) -eq (Format-SreRegion $Location) })) {
            Stop-SreDeploy ("Azure SRE Agent is not available in '$Location'. Regions: " + (($agentRegions | ForEach-Object { Format-SreRegion $_ }) -join ', '))
        }
        Write-SreOk "Azure SRE Agent is available in $Location"
        foreach ($namespace in 'Microsoft.App', 'Microsoft.OperationalInsights', 'Microsoft.Insights', 'Microsoft.ManagedIdentity') {
            $state = (Invoke-SreAz @('provider', 'show', '-n', $namespace, '--query', 'registrationState', '-o', 'tsv')).Out
            if ($state -eq 'Registered') { continue }
            if ($WhatIf) { Write-SreNote "$namespace is $state; the deployment registers it."; continue }
            $registered = Invoke-SreAz @('provider', 'register', '-n', $namespace, '--wait')
            if (-not $registered.Ok) { Stop-SreDeploy "Could not register $namespace`: $($registered.Err)" }
            Write-SreOk "$namespace registered"
        }
    }

    $vars = @{
        tenantId            = $account.tenantId
        subscriptionId      = $subscriptions[0]
        subscriptionIds     = $subscriptions
        agentSubscriptionId = $account.id.ToLowerInvariant()
        managementGroupId = [string]$ManagementGroupId
        timeZone          = $TimeZone
        location          = $Location
        agentName         = $AgentName
        resourceGroup     = $ResourceGroup
        userObjectId      = $me.id
        userUpn           = $me.upn
        identityClientId  = '00000000-0000-0000-0000-000000000000'
        identityPrincipalId = '00000000-0000-0000-0000-000000000000'
    }
    foreach ($key in $Values.Keys) { $vars[$key] = $Values[$key] }
    $context = [pscustomobject]@{ CaseDir = $CaseDir; Case = $case; Vars = $vars; WhatIf = [bool]$WhatIf; ScopeLabel = $scopeLabel; RoleScopes = $roleScopes }
    if ($Hooks.Validate) { & $Hooks.Validate $context }

    # Everything the agent receives is read and checked before anything is created.
    $tools = foreach ($tool in @($case.tools)) {
        $path = Join-Path $CaseDir $tool.file
        if (-not (Test-Path $path)) { Stop-SreDeploy "Tool file not found: $($tool.file)" }
        if ($tool.name.Length -gt 36) { Stop-SreDeploy "Tool name '$($tool.name)' is longer than the portal's 36 characters." }
        $code = Get-Content $path -Raw
        $parameters = if ($tool.parameters -is [string] -and $tool.parameters -eq 'main') {
            Get-SreMainParameters $code $(if ($tool.schema) { Join-Path $CaseDir $tool.schema })
        } else {
            , @($tool.parameters | Where-Object { $_ } | ForEach-Object { [ordered]@{ name = $_.name; type = $_.type; description = $_.description; required = [bool]$_.required } })
        }
        [pscustomobject]@{ Spec = $tool; Code = $code; Parameters = $parameters }
    }
    foreach ($constant in @($case.constants)) {
        if (-not $constant) { continue }
        $inFiles = @($tools | Where-Object { $null -ne (Set-SreConstant $_.Code $constant.name 'None') })
        if (-not $inFiles -and -not $constant.optional) { Stop-SreDeploy "Constant $($constant.name) is not assigned in any tool file of $caseName." }
    }
    $skills = foreach ($skill in @($case.skills)) {
        if (-not $skill) { continue }
        $content = Get-Content (Join-Path $CaseDir $skill.file) -Raw
        $description = if ($skill.description) { [string]$skill.description } else { [regex]::Match($content, '(?m)^description:\s*(.+?)\s*$').Groups[1].Value }
        if (-not $description) { Stop-SreDeploy "Skill $($skill.name) has no description: add one to its SKILL.md front matter or to iac/case.json." }
        if ($content -notmatch '^\s*---\s*\r?\n') {
            # The portal fills Name and Description from this front matter; add it when the file has none.
            $content = "---`nname: $($skill.name)`ndescription: $description`n---`n`n" + $content.TrimStart()
        }
        [pscustomobject]@{ Spec = $skill; Content = $content; Description = $description }
    }
    $agents = foreach ($agent in @($case.agents)) {
        if (-not $agent) { continue }
        $instructions = Get-SreTextBlock (Join-Path $CaseDir $agent.instructions.file) $agent.instructions.heading
        [pscustomobject]@{ Spec = $agent; Instructions = $instructions }
    }
    $tasks = foreach ($task in @($case.tasks)) {
        if (-not $task) { continue }
        $prompt = if ($task.prompt -is [string]) { $task.prompt } else { Get-SreTextBlock (Join-Path $CaseDir $task.prompt.file) $task.prompt.heading }
        [pscustomobject]@{ Spec = $task; Prompt = $prompt }
    }
    $toolNames = @($tools | ForEach-Object { $_.Spec.name })
    foreach ($a in $agents) {
        foreach ($t in @($a.Spec.tools)) { if ($t -and $toolNames -notcontains $t) { Stop-SreDeploy "Subagent $($a.Spec.name) uses unknown tool $t." } }
    }
    Write-SreOk ("Case $caseName`: " + (@(
                "$(@($tools).Count) tool(s) " + (($tools | ForEach-Object { "$($_.Spec.name) [$(@($_.Parameters).Count) inputs]" }) -join ', ')
                "skill(s) " + (($skills | ForEach-Object { $_.Spec.name }) -join ', ')
                "subagent(s) " + (($agents | ForEach-Object { $_.Spec.name }) -join ', ')
            ) -join '; '))
    if ($WhatIf) {
        foreach ($a in $agents) { Write-SreLine "Instructions of $($a.Spec.name): $($a.Instructions.Length) characters, starting '$((($a.Instructions -split "`n")[0]).Substring(0, [Math]::Min(70, (($a.Instructions -split "`n")[0]).Length)))'" }
        foreach ($t in $tasks) { Write-SreLine "Prompt of task '$($t.Spec.name)': $($t.Prompt.Length) characters, starting '$((($t.Prompt -split "`n")[0]).Substring(0, [Math]::Min(70, (($t.Prompt -split "`n")[0]).Length)))'" }
    }

    # ------------------------------------------------------------------ 2. Azure resources
    $endpoint = $null
    $agentId = $null
    $clientId = $null
    $principalId = $null
    $redeployed = $false
    $extraHosts = @($case.extraAllowedHosts | Where-Object { $_ })
    if ($existing) {
        $agentId = $existing.id
        $endpoint = $existing.properties.agentEndpoint
        $identities = @($existing.identity.userAssignedIdentities.Values)
        if ($IdentityClientId) {
            $identities = @($identities | Where-Object { $_.clientId -eq $IdentityClientId })
        }
        if ($identities.Count -ne 1) {
            Stop-SreDeploy "The agent has $(@($existing.identity.userAssignedIdentities.Values).Count) user-assigned identities; pass -IdentityClientId with the one the case should use."
        }
        $clientId = $identities[0].clientId
        $principalId = $identities[0].principalId
        $identityResourceId = @($existing.identity.userAssignedIdentities.Keys | Where-Object { $existing.identity.userAssignedIdentities[$_].clientId -eq $clientId })[0]
        Write-SreOk "Agent identity: client ID $clientId, object ID $principalId"
        $egress = $existing.properties.sandboxConfiguration.egress
        if ($egress -and $egress.mode -eq 'Limited') {
            $missing = @($extraHosts | Where-Object { @($egress.allowedHosts) -notcontains $_ })
            if ($missing) { Write-SreNote ("The agent's outbound access is Limited. Add these hosts in Settings > Workspace configuration > Networking: " + ($missing -join ', ')) }
        }
        if ($WhatIf -and -not $ForInstaller) { Write-SreNote 'Existing agent: nothing is deployed in Azure; the plan follows.' }
    } elseif (-not $ForInstaller) {
        $deployment = New-SreAgentDeployment -Location $Location -ResourceGroup $ResourceGroup -AgentName $AgentName -DeployerObjectId $me.id `
            -ModelProvider $ModelProvider -ExtraAllowedHosts $extraHosts -Tags @{ 'sre-agent-use-case' = $caseName }
        $redeployed = $deployment.Exists
        if ($WhatIf) {
            Write-SreStep 'What the deployment would change (az deployment sub what-if)'
            $arguments = $deployment.Arguments
            & az deployment sub what-if @arguments --only-show-errors
            Remove-Item $deployment.File -ErrorAction SilentlyContinue
        } else {
            Write-SreStep 'Deploying the agent (agent.bicep): about 3 minutes'
            $created = Install-SreAgent $deployment
            $agentId = $created.Id
            $clientId = $created.ClientId
            $principalId = $created.PrincipalId
            $endpoint = $created.Endpoint
            Write-SreOk "Agent $AgentName ($($endpoint.TrimEnd('/')))"
            Write-SreOk "Managed identity: client ID $clientId, object ID $principalId"
        }
    }
    if ($endpoint) { $endpoint = $endpoint.TrimEnd('/') }
    if ($clientId) {
        $vars.identityClientId = $clientId
        $vars.identityPrincipalId = $principalId
        if (-not $identityResourceId) { $identityResourceId = "/subscriptions/$($account.id)/resourceGroups/$ResourceGroup/providers/Microsoft.ManagedIdentity/userAssignedIdentities/$AgentName-id" }
        $vars.identityResourceId = $identityResourceId
        $vars.identityName = ($identityResourceId -split '/')[-1]
        $vars.identityResourceGroup = ($identityResourceId -split '/')[4]
    }

    # ------------------------------------------------------------------ 3. Read-only access
    $roles = @($case.roles | Where-Object { $_ })
    $graphRoles = @($case.graphAppRoles | Where-Object { $_ })
    $grantScript = $case.grantScript
    $grantArgs = [ordered]@{}
    if ($grantScript) {
        foreach ($key in $grantScript.args.Keys) {
            $value = Expand-SreValue $grantScript.args[$key] $vars
            if ($value -is [string] -and -not $value) { continue }
            if ($value -is [array] -and -not $value.Count) { continue }
            $grantArgs[$key] = $value
        }
    }
    $grantCommand = if ($grantScript) {
        "./$($grantScript.file) " + (($grantArgs.Keys | ForEach-Object {
                    $v = $grantArgs[$_]
                    if ($v -is [bool]) { if ($v) { "-$_" } } else { "-$_ " + ((@($v) | ForEach-Object { "`"$_`"" }) -join ',') }
                }) -join ' ')
    }
    $grantFailed = $false
    if ($WhatIf) {
        Write-SreStep 'Then, without -WhatIf'
        if ($roles) { Write-SreLine "Azure roles for the agent identity on the $scopeLabel`: $($roles -join ', ')" }
        if ($graphRoles) { Write-SreLine "Microsoft Graph application permissions for the identity: $($graphRoles -join ', ') (Global Administrator or Privileged Role Administrator)" }
        if ($grantScript) { Write-SreLine "Read-only access with $($grantScript.file)" }
        Write-SreLine ('Agent: ' + (@(
                    "tool(s) $($toolNames -join ', ')"
                    "skill(s) $((@($skills) | ForEach-Object { $_.Spec.name }) -join ', ')"
                    "subagent(s) $((@($agents) | ForEach-Object { $_.Spec.name }) -join ', ')"
                    $(if ($tasks -and -not $SkipScheduledTask) { 'task(s) ' + ((@($tasks) | ForEach-Object { "'$($_.Spec.name)' ($($_.Spec.cronExpression) UTC)" }) -join ', ') })
                ) -join '; '))
        return
    }
    if ($SkipGrant) {
        Write-SreNote 'Skipping the read-only access (-SkipGrant).'
    } elseif ($roles -or $graphRoles -or $grantScript) {
        Write-SreStep "Granting read-only access to the agent identity on the $scopeLabel"
        if ($graphRoles -or $grantScript) {
            # A new identity can take a minute to appear in Microsoft Entra ID; Graph and most grant scripts need it there.
            $graphToken = Get-SreToken 'https://graph.microsoft.com'
            for ($i = 0; $i -lt 24; $i++) {
                if ((Invoke-SreRest GET "https://graph.microsoft.com/v1.0/servicePrincipals/$principalId`?`$select=id" $graphToken).Status -eq 200) { break }
                Start-Sleep -Seconds 5
            }
        }
        foreach ($scope in $roleScopes) {
            foreach ($role in $roles) { if (-not (Grant-SreRole $principalId $role $scope)) { $grantFailed = $true } }
        }
        if ($graphRoles) { if (-not (Grant-SreGraphAppRoles $principalId $graphRoles)) { $grantFailed = $true } }
        if ($Hooks.BeforeGrantScript) { & $Hooks.BeforeGrantScript $context }
        if ($grantScript) {
            Write-SreStep "Read-only access with $($grantScript.file)"
            Push-Location $CaseDir
            try {
                & (Join-Path $CaseDir $grantScript.file) @grantArgs
                if ($LASTEXITCODE) { $grantFailed = $true }
            } catch {
                Write-SreNote "$($grantScript.file) stopped: $($_.Exception.Message)"
                $grantFailed = $true
            } finally {
                Pop-Location
            }
        }
    }

    # ------------------------------------------------------------------ 4. Tool, skill, subagent and task
    Write-SreStep 'Uploading the case to the agent'
    $script:AgentToken = Get-SreAgentToken
    $uploaded = @()
    $configured = @{}
    foreach ($tool in $tools) {
        $code = $tool.Code
        foreach ($constant in @($case.constants)) {
            if (-not $constant) { continue }
            $value = Expand-SreValue $constant.value $vars
            if ($constant.optional -and ((@($value) -join '') -eq '')) { continue }
            $literal = if ($constant.type -eq 'list') { '[' + ((@($value) | Where-Object { $_ } | ForEach-Object { ConvertTo-SrePyString $_ }) -join ', ') + ']' } else { ConvertTo-SrePyString (@($value) -join ',') }
            $changed = Set-SreConstant $code $constant.name $literal
            if ($null -ne $changed) { $code = $changed }
        }
        if ($Hooks.ConfigureCode) { $code = & $Hooks.ConfigureCode $context $tool.Spec.name $code }
        $configured[$tool.Spec.name] = $code
        $uploaded += Set-SreAgentItem $endpoint 'tools' $tool.Spec.name 'ExtendedAgentTool' ([ordered]@{
                type           = 'PythonFunctionTool'
                functionCode   = $code
                timeoutSeconds = [int]$tool.Spec.timeoutSeconds
                description    = $tool.Spec.description
                parameters     = @($tool.Parameters)
                dependencies   = @()
                attributes     = @()
                authEnabled    = $false
                toolMode       = 'Auto'
            })
    }
    foreach ($skill in $skills) {
        $uploaded += Set-SreAgentItem $endpoint 'skills' $skill.Spec.name 'Skill' ([ordered]@{
                description     = $skill.Description
                tools           = @($skill.Spec.tools)
                skillContent    = $skill.Content
                additionalFiles = @()
            })
    }
    foreach ($agent in $agents) {
        $spec = $agent.Spec
        $properties = [ordered]@{
            instructions             = $agent.Instructions
            handoffDescription       = [string]$spec.handoffDescription
            handoffs                 = @()
            tools                    = @($spec.tools) + @($spec.platformTools | Where-Object { $_ })
            mcpTools                 = @()
            allowParallelToolCalls   = [bool]$spec.allowParallelToolCalls
            allowAsTopLevelAgent     = $true
            allowAsSubagent          = $true
            enableSkills             = $true
            addSystemSkills          = $false
            disableDocumentRetrieval = $(if ($spec.ContainsKey('disableDocumentRetrieval')) { [bool]$spec.disableDocumentRetrieval } else { $true })
            allowedSkills            = @($spec.skills)
        }
        $saved = Set-SreAgentItem $endpoint 'agents' $spec.name 'ExtendedAgent' $properties
        if (-not $saved -and $spec.platformTools) {
            # The case works without them: an agent that does not have these tools still gets everything else.
            $properties.tools = @($spec.tools)
            $saved = Set-SreAgentItem $endpoint 'agents' $spec.name 'ExtendedAgent' $properties
            if ($saved) { Write-SreNote "agents/$($spec.name) was saved without the platform tools $($spec.platformTools -join ', '): this agent does not have them." }
        }
        $uploaded += $saved
    }
    if (-not $SkipScheduledTask) {
        foreach ($task in $tasks) {
            $spec = $task.Spec
            $uploaded += Set-SreAgentItem $endpoint 'scheduledtasks' $spec.name 'ScheduledTask' ([ordered]@{
                    name           = $spec.name
                    description    = [string]$spec.description
                    cronExpression = $spec.cronExpression
                    agentPrompt    = $task.Prompt
                    agent          = $spec.agent
                    agentMode      = $(if ($spec.agentMode) { $spec.agentMode } else { 'Autonomous' })
                    isEnabled      = $true
                })
        }
    }
    foreach ($tool in $tools) {
        $check = Invoke-SreRest GET "$endpoint/api/v2/extendedAgent/tools/$($tool.Spec.name)" $script:AgentToken
        if ($check.Status -ne 200) { Write-SreNote "tools/$($tool.Spec.name) is not readable (HTTP $($check.Status))."; continue }
        $saved = $check.Data.properties
        $same = $saved.functionCode -eq $configured[$tool.Spec.name]
        Write-SreOk "tools/$($tool.Spec.name) ($(@($saved.parameters).Count) inputs, timeout $($saved.timeoutSeconds) s, code $(if ($same) { 'configured' } else { 'DIFFERENT from the configured file' }))"
    }
    foreach ($item in @(@($skills | ForEach-Object { , @('skills', $_.Spec.name) }) + @($agents | ForEach-Object { , @('agents', $_.Spec.name) }))) {
        $check = Invoke-SreRest GET "$endpoint/api/v2/extendedAgent/$($item[0])/$($item[1])" $script:AgentToken
        if ($check.Status -eq 200) { Write-SreOk "$($item[0])/$($item[1])" } else { Write-SreNote "$($item[0])/$($item[1]) is not readable (HTTP $($check.Status))." }
    }
    if ($tasks -and -not $SkipScheduledTask) {
        $listed = @((Invoke-SreRest GET "$endpoint/api/v1/scheduledtasks" $script:AgentToken).Data)
        foreach ($task in $tasks) {
            $found = $listed | Where-Object { $_.name -eq $task.Spec.name } | Select-Object -First 1
            if ($found) { Write-SreOk "Scheduled task '$($found.name)': $($found.cronExpression) UTC, $($found.agent), $($found.agentMode)" } else { Write-SreNote "The scheduled task '$($task.Spec.name)' is not listed." }
        }
    }
    if ($Hooks.AfterUpload) { & $Hooks.AfterUpload $context }

    $firstAgent = @($agents)[0].Spec.name
    $identityLabel = if ($ForInstaller) { $vars.identityName } else { "$AgentName-id" }
    $accessLines = @(
        foreach ($scope in $roleScopes) { foreach ($role in $roles) { "az role assignment create --assignee-object-id $principalId --assignee-principal-type ServicePrincipal --role `"$role`" --scope $scope" } }
        if ($graphRoles) { "Microsoft Graph $($graphRoles -join ', ') for the identity $principalId (Global Administrator or Privileged Role Administrator)." }
        if ($grantCommand) { $grantCommand }
    )
    $removeLines = @(
        if ($roles) { foreach ($scope in $roleScopes) { "az role assignment delete --assignee $principalId --scope $scope" } }
        if ($graphRoles) { "Microsoft Graph permissions: Entra ID > Enterprise applications > Managed identities > $identityLabel > Permissions" }
        $case.removeNotes | Where-Object { $_ }
    )
    if ($ForInstaller) {
        return [pscustomobject]@{
            PSTypeName = 'SreCaseResult'; Complete = $uploaded -notcontains $false; FirstAgent = $firstAgent; FirstPrompt = $case.firstPrompt
            Pending = @(if ($SkipGrant -or $grantFailed) { $accessLines }); Cleanup = $removeLines
        }
    }

    # ------------------------------------------------------------------ Summary
    Write-SreStep ('Done in {0:mm\:ss}' -f $clock.Elapsed)
    if ($uploaded -contains $false) { Write-SreNote 'Some agent items failed; run the same command again to retry them.' }
    Write-Host "   Agent:    https://sre.azure.com/agents$agentId"
    if ($SkipGrant -or $grantFailed) {
        Write-Host "`n   The read-only access is not complete. Someone with the rights named above runs, from the case folder:"
        foreach ($line in $accessLines) { Write-Host "   $line" }
    }
    if ($case.answersAtOnce) {
        Write-Host "`n   Next: in the agent open New chat, type /agent, pick $firstAgent and ask:"
    } elseif ($existing -or $redeployed) {
        Write-Host "`n   Next: wait 5 to 10 minutes for the permissions to propagate, then in the agent open New chat, type /agent,"
        Write-Host "   pick $firstAgent and ask:"
    } else {
        Write-Host "`n   Next: wait about 15 minutes (a new agent prepares its Python environment and the permissions propagate),"
        Write-Host "   then in the agent open New chat, type /agent, pick $firstAgent and ask:"
    }
    Write-Host "   $($case.firstPrompt)"
    if ($case.answersAtOnce) { Write-Host '   If it could not read something, or the run was cancelled, the new agent is still getting ready: ask again in 5 minutes.' }
    if ($existing) {
        Write-Host "`n   Remove this case (the agent stays; keep a role if another case on this agent still uses it):"
    } else {
        Write-Host "`n   Remove everything:"
    }
    foreach ($line in $removeLines) { Write-Host "      $line" }
    if (-not $existing) { Write-Host "      az group delete -n $ResourceGroup --yes" }
}

Export-ModuleMember -Function Invoke-SreCaseDeployment, New-SreAgentDeployment, Install-SreAgent, Find-SreAgentToken, Format-SreRegion, Get-SreTextBlock, Get-SreMainParameters, Set-SreConstant, Get-SreToken, Connect-SreAgentApi, Get-SreSignedInUser, Invoke-SreRest, Invoke-SreAz, Write-SreStep, Write-SreOk, Write-SreNote, Write-SreLine
