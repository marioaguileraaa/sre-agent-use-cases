#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 16 (weekly reliability review of Azure Functions and a Web App) with one command: the Azure SRE Agent,
    Monitoring Reader for its identity on the Application Insights component and the apps, and the case's tool, skill,
    subagent and weekly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for the common parameters); the case itself is described
    in iac/case.json. Before it creates anything, the script reads the component and the apps with Azure Resource
    Manager, lists the Function App's functions, checks with your account which cloud roles sent requests to the
    component in the last 30 days, and builds the tool with build_tool.py and a configuration made from the parameters
    below (the tool's CONFIG). -WhatIf shows the plan and changes nothing.

    GitHub Code access is connected in the portal (Build + configure > Context > Code access); the script cannot do it.
    Without it the tool still reviews the telemetry and the report has no source citations.

.PARAMETER AppInsightsId
    Resource ID of the Application Insights component that receives the Function App's telemetry.

.PARAMETER FunctionAppId
    Resource ID of the Function App, or of one of its slots.

.PARAMETER WebAppId
    Optional. Resource ID of the Web App (or a slot), reviewed separately from the Functions.

.PARAMETER WebAppInsightsId
    Optional. The component that receives the Web App's telemetry, when it is not -AppInsightsId.

.PARAMETER Functions
    Optional. Names of the functions to review, 24 at most. Default: every enabled function of the Function App.

.PARAMETER FunctionRole
    Optional. Cloud role name of the Function App in Application Insights. Default: the Function App's name.

.PARAMETER WebRole
    Optional. Cloud role name of the Web App in Application Insights. Default: the Web App's name.

.PARAMETER Repository
    Optional. The approved GitHub repository for source citations: owner/name or its https URL (github.com or
    *.ghe.com).

.PARAMETER RepositoryRoots
    With -Repository: the folders with the Functions' source code, for example src/functions (. for the whole
    repository).

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -AppInsightsId <component ID> -FunctionAppId <Function App ID> -WebAppId <Web App ID> -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -AppInsightsId <component ID> -FunctionAppId <Function App ID> -WebAppId <Web App ID> -Repository contoso/catalog -RepositoryRoots src/functions

.EXAMPLE
    # Add the case to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -AppInsightsId <component ID> -FunctionAppId <Function App ID> -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [Parameter(Mandatory)] [string] $AppInsightsId,
    [Parameter(Mandatory)] [string] $FunctionAppId,
    [string] $WebAppId,
    [string] $WebAppInsightsId,
    [string[]] $Functions,
    [string] $FunctionRole,
    [string] $WebRole,
    [string] $Repository,
    [string[]] $RepositoryRoots,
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
$ErrorActionPreference = 'Stop'
$caseDir = Split-Path $PSScriptRoot -Parent
$state = @{}
$resourcePrefix = '^/subscriptions/[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}/resourceGroups/[^/]+/providers/'

function Split-CaseList([string[]] $Items) {
    @($Items | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}

# Reads one resource with Azure Resource Manager; stops when it does not exist or cannot be read.
function Get-CaseResource([string] $Id, [string] $Parameter) {
    $Id = $Id.Trim().TrimEnd('/')
    $component = $Parameter -like '*InsightsId'
    $type = if ($component) { 'Microsoft\.Insights/components/[^/]+' } else { 'Microsoft\.Web/sites/[^/]+(/slots/[^/]+)?' }
    if ($Id -notmatch ($resourcePrefix + $type + '$')) {
        $shape = if ($component) { 'Microsoft.Insights/components/<name>' } else { 'Microsoft.Web/sites/<name>' }
        throw "-$Parameter '$Id' is not a resource ID like /subscriptions/<id>/resourceGroups/<group>/providers/$shape."
    }
    $apiVersion = if ($component) { '2020-02-02' } else { '2024-04-01' }
    $r = Invoke-SreRest GET "https://management.azure.com${Id}?api-version=$apiVersion" $state.ArmToken
    if ($r.Status -ne 200) {
        $reason = if ($r.Data.error.message) { $r.Data.error.message } else { "HTTP $($r.Status)" }
        throw "-$Parameter could not be read: $reason"
    }
    $r.Data
}

function Get-CaseFunctionList([string] $SiteId) {
    $items = [System.Collections.Generic.List[object]]::new()
    $uri = "https://management.azure.com$SiteId/functions?api-version=2024-04-01"
    for ($page = 0; $uri -and $page -lt 10; $page++) {
        $r = Invoke-SreRest GET $uri $state.ArmToken
        if ($r.Status -ne 200) { return [pscustomobject]@{ Status = $r.Status; Items = @() } }
        foreach ($f in @($r.Data.value)) {
            if (-not $f) { continue }
            $name = if ($f.properties.name) { [string]$f.properties.name } else { ([string]$f.name -split '/')[-1] }
            $items.Add([pscustomobject]@{ Name = $name; Disabled = [bool]$f.properties.isDisabled })
        }
        $uri = $r.Data.nextLink
    }
    [pscustomobject]@{ Status = 200; Items = $items.ToArray() }
}

# CatalogRead -> catalog-read: the alias the tool uses for a function (lowercase letters, digits and hyphens).
function ConvertTo-CaseAlias([string] $Name, [hashtable] $Taken) {
    $alias = $Name -creplace '([a-z0-9])([A-Z])', '$1-$2' -creplace '([A-Z]+)([A-Z][a-z])', '$1-$2'
    $alias = ($alias.ToLowerInvariant() -replace '[^a-z0-9]+', '-').Trim('-')
    if ($alias -notmatch '^[a-z]') { $alias = "fn-$alias" }
    $alias = $alias.Substring(0, [Math]::Min(31, $alias.Length)).TrimEnd('-')
    $candidate = $alias
    for ($n = 2; $Taken.ContainsKey($candidate); $n++) {
        $candidate = $alias.Substring(0, [Math]::Min(31 - "-$n".Length, $alias.Length)).TrimEnd('-') + "-$n"
    }
    $Taken[$candidate] = $true
    $candidate
}

# Requests per cloud role in the last 30 days, read with your account; $null when it cannot be read.
function Get-CaseTelemetryRoles([string] $ComponentId) {
    $query = "requests | where timestamp > ago(30d) | summarize Rows = count(), Operations = make_set_if(operation_Name, tostring(customDimensions.Category) == 'Host.Results', 256) by cloud_RoleName | top 25 by Rows"
    $token = Get-SreToken 'https://api.loganalytics.io'
    $r = Invoke-SreRest POST "https://api.loganalytics.azure.com/v1$ComponentId/query" $token @{ query = $query; timespan = 'P30D' }
    if ($r.Status -ne 200 -or -not $r.Data.tables) { return [pscustomobject]@{ Status = $r.Status; Roles = $null } }
    $columns = @($r.Data.tables[0].columns.name)
    # Case-sensitive, like the tool's KQL filters on the role and the operation.
    $roles = [System.Collections.Generic.Dictionary[string, object]]::new()
    foreach ($row in @($r.Data.tables[0].rows)) {
        if ($null -eq $row) { continue }
        $role = [string]$row[$columns.IndexOf('cloud_RoleName')]
        $operations = $row[$columns.IndexOf('Operations')]
        if ($operations -is [string]) { $operations = $operations | ConvertFrom-Json }
        $roles[$role] = [pscustomobject]@{ Rows = [long]$row[$columns.IndexOf('Rows')]; Operations = @($operations | Where-Object { $_ }) }
    }
    [pscustomobject]@{ Status = 200; Roles = $roles }
}

function Find-CasePython {
    foreach ($candidate in @(@('python3'), @('python'), @('py', '-3'))) {
        if (-not (Get-Command $candidate[0] -CommandType Application -ErrorAction SilentlyContinue)) { continue }
        $ErrorActionPreference = 'Continue'
        $answer = & $candidate[0] @($candidate | Select-Object -Skip 1) -c 'import sys; print(sys.version_info >= (3, 9))' 2>$null
        if ($LASTEXITCODE -eq 0 -and "$answer".Trim() -eq 'True') { return , $candidate }
    }
    throw 'Python 3.9 or later is needed to build the tool with build_tool.py. Azure Cloud Shell has it.'
}

# The tool's CONFIG, in the format of config.example.json.
function New-CaseConfig([string] $Identity) {
    $config = [ordered]@{
        identity      = $Identity
        sites         = @($state.Sites)
        function_keys = @($state.Bindings.Keys)
        insights      = [ordered]@{
            sources = @([ordered]@{ component_id = $state.ComponentId; role = $state.FunctionRole; functions = $state.Bindings })
        }
    }
    if ($state.WebSource) { $config.insights.web_sources = @($state.WebSource) }
    if ($state.Repository) { $config.repository_access = $state.Repository }
    $config
}

# Builds the standalone tool exactly like the manual steps (build_tool.py --config --output), in the ignored private/ folder.
function Invoke-CaseBuild([System.Collections.IDictionary] $Config) {
    $ErrorActionPreference = 'Continue'
    $private = Join-Path $caseDir 'private'
    $newPrivate = -not (Test-Path $private)
    $work = Join-Path $private ('iac-build-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    $null = New-Item -ItemType Directory -Path $work -Force
    try {
        $configPath = Join-Path $work 'config.json'
        $toolPath = Join-Path $work 'weekly-app-reliability.py'
        [IO.File]::WriteAllText($configPath, ($Config | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
        $python = $state.Python
        $out = & $python[0] @($python | Select-Object -Skip 1) (Join-Path $caseDir 'build_tool.py') --config $configPath --output $toolPath 2>&1
        if ($LASTEXITCODE -or -not (Test-Path $toolPath)) {
            $last = @($out | ForEach-Object { "$_".Trim() } | Where-Object { $_ })[-1]
            $hint = switch -Regex ($last) {
                'invalid_repository' { ' Check -Repository.' }
                'invalid_code_roots' { ' Check -RepositoryRoots: relative folders, or . alone.' }
                'exact role' { ' Check -FunctionRole and -WebRole: letters, digits, dot, hyphen or underscore.' }
                'ambiguous or duplicate source' { ' The Function App and the Web App need different cloud roles in the same component (-FunctionRole, -WebRole).' }
                default { '' }
            }
            throw "build_tool.py rejected the configuration ($last).$hint"
        }
        [IO.File]::ReadAllText($toolPath, [Text.UTF8Encoding]::new($false))
    } finally {
        Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
        if ($newPrivate -and -not (Get-ChildItem $private -Force -ErrorAction SilentlyContinue)) { Remove-Item $private -Force -ErrorAction SilentlyContinue }
    }
}

$validate = {
    param($context)
    if ($WebAppInsightsId -and -not $WebAppId) { throw '-WebAppInsightsId needs -WebAppId.' }
    if ($WebRole -and -not $WebAppId) { throw '-WebRole needs -WebAppId.' }
    $state.Repository = $null
    $roots = Split-CaseList $RepositoryRoots
    if ($Repository) {
        $m = [regex]::Match($Repository.Trim(), '^(?:https://(?<host>github\.com|[A-Za-z0-9-]+\.ghe\.com)/)?(?<owner>[^/\s]+)/(?<name>[^/\s]+?)(?:\.git)?/?$')
        if (-not $m.Success) { throw "-Repository '$Repository': use owner/name or https://github.com/owner/name." }
        if (-not $roots) { throw '-Repository needs -RepositoryRoots: the folders with the Functions'' source code, for example src/functions (. for the whole repository).' }
        $state.Repository = [ordered]@{
            host  = $(if ($m.Groups['host'].Success) { $m.Groups['host'].Value.ToLowerInvariant() } else { 'github.com' })
            owner = $m.Groups['owner'].Value
            name  = $m.Groups['name'].Value
            roots = @($roots | ForEach-Object { ($_ -replace '\\', '/').Trim('/') } | ForEach-Object { if ($_) { $_ } else { '.' } })
        }
        $state.RepositoryUrl = "https://$($state.Repository.host)/$($state.Repository.owner)/$($state.Repository.name)"
    } elseif ($roots) {
        throw '-RepositoryRoots needs -Repository.'
    } else {
        # Without code access the first prompt does not ask for source citations.
        $context.Case['firstPrompt'] = 'Preview this week using Application Insights. Keep Functions and Web App results separate and return the HTML and JSON.'
    }
    $state.ArmToken = Get-SreToken 'https://management.azure.com'
    $state.Python = Find-CasePython

    $component = Get-CaseResource $AppInsightsId 'AppInsightsId'
    $state.ComponentId = $component.id
    Write-SreOk "Application Insights $($component.name) ($($component.location))"

    $functionApp = Get-CaseResource $FunctionAppId 'FunctionAppId'
    if ($functionApp.kind -notmatch 'functionapp') { throw "-FunctionAppId: $($functionApp.name) is not a Function App (kind '$($functionApp.kind)')." }
    $state.Sites = @([ordered]@{ kind = 'function'; resource_id = $functionApp.id })
    $state.FunctionRole = if ($FunctionRole) { $FunctionRole.Trim() } else { ($functionApp.name -split '/')[0] }
    $linked = $functionApp.tags.'hidden-link: /app-insights-resource-id'
    if ($linked -and $linked -ne $component.id) { Write-SreNote "The Function App's Application Insights link points to $(($linked -split '/')[-1]), not $($component.name). Check -AppInsightsId." }

    $listed = Get-CaseFunctionList $functionApp.id
    $requested = Split-CaseList $Functions
    $disabled = @()
    if ($requested) {
        $names = foreach ($name in $requested) {
            $match = @($listed.Items | Where-Object { $_.Name -eq $name })[0]
            if ($match) { $match.Name; continue }
            if ($listed.Status -eq 200) { throw "-Functions: $($functionApp.name) has no function '$name'. It has: $((@($listed.Items.Name) | Sort-Object) -join ', ')." }
            $name
        }
        if ($listed.Status -ne 200) { Write-SreNote "Could not list the functions of $($functionApp.name) (HTTP $($listed.Status)); using -Functions as given." }
    } else {
        if ($listed.Status -ne 200) { throw "Could not list the functions of $($functionApp.name) (HTTP $($listed.Status)). Pass their names with -Functions." }
        $names = @($listed.Items | Where-Object { -not $_.Disabled } | ForEach-Object Name)
        $disabled = @($listed.Items | Where-Object Disabled | ForEach-Object Name)
        if (-not $names) { throw "$($functionApp.name) has no enabled functions to review. Pass their names with -Functions." }
    }
    $names = @($names | Sort-Object -Unique)
    if ($names.Count -gt 24) { throw "$($names.Count) functions: the review takes 24 at most. Choose them with -Functions." }
    $taken = @{}
    $state.Bindings = [ordered]@{}
    foreach ($name in $names) { $state.Bindings[(ConvertTo-CaseAlias $name $taken)] = [ordered]@{ operation = $name } }
    Write-SreOk "Function App $($functionApp.name) ($($functionApp.kind), $($functionApp.properties.state)): $($names.Count) functions, role '$($state.FunctionRole)'"
    if ($disabled) { Write-SreNote "Disabled, so not reviewed: $($disabled -join ', '). Name them in -Functions to include them." }

    $scopes = [System.Collections.Generic.List[string]]::new()
    $scopes.Add($component.id)
    $state.WebSource = $null
    $webComponent = $component
    if ($WebAppId) {
        $webApp = Get-CaseResource $WebAppId 'WebAppId'
        if ($webApp.kind -match 'functionapp') { throw "-WebAppId: $($webApp.name) is a Function App, not a Web App." }
        if ($WebAppInsightsId) {
            $webComponent = Get-CaseResource $WebAppInsightsId 'WebAppInsightsId'
            if ($webComponent.id -ne $component.id) {
                $scopes.Add($webComponent.id)
                Write-SreOk "Application Insights $($webComponent.name) ($($webComponent.location)) for the Web App"
            }
        }
        $state.Sites += [ordered]@{ kind = 'web'; resource_id = $webApp.id }
        $state.WebSource = [ordered]@{ component_id = $webComponent.id; role = $(if ($WebRole) { $WebRole.Trim() } else { ($webApp.name -split '/')[0] }); site_alias = 'web-01' }
        $linked = $webApp.tags.'hidden-link: /app-insights-resource-id'
        if ($linked -and $linked -ne $webComponent.id) { Write-SreNote "The Web App's Application Insights link points to $(($linked -split '/')[-1]), not $($webComponent.name). Check -WebAppInsightsId." }
        Write-SreOk "Web App $($webApp.name) ($($webApp.kind), $($webApp.properties.state)): role '$($state.WebSource.role)'"
    }
    $scopes.Add($functionApp.id)
    if ($WebAppId) { $scopes.Add($webApp.id) }
    $state.Scopes = $scopes.ToArray()
    $context.Vars['monitoringScopes'] = $state.Scopes

    # Telemetry check with your account, so that a wrong role name shows up now rather than as an empty report.
    $checks = @(@{ Component = $component; Role = $state.FunctionRole; Functions = $names })
    if ($state.WebSource) { $checks += @{ Component = $webComponent; Role = $state.WebSource.role } }
    $seen = @{}
    foreach ($check in $checks) {
        $key = $check.Component.id
        if (-not $seen.ContainsKey($key)) { $seen[$key] = Get-CaseTelemetryRoles $key }
        $telemetry = $seen[$key]
        if ($null -eq $telemetry.Roles) {
            Write-SreNote "Could not read the telemetry of $($check.Component.name) with your account (HTTP $($telemetry.Status)); the agent reads it with its own identity."
            continue
        }
        $found = if ($telemetry.Roles.ContainsKey($check.Role)) { $telemetry.Roles[$check.Role] }
        $parameter = if ($check.Functions) { 'FunctionRole' } else { 'WebRole' }
        if (-not $found) {
            $sameName = @($telemetry.Roles.Keys | Where-Object { $_ -eq $check.Role })
            $others = (@($telemetry.Roles.Keys | Where-Object { $_ }) | Sort-Object | Select-Object -First 10) -join ', '
            if ($sameName) {
                Write-SreNote "The telemetry of $($check.Component.name) writes the cloud role as '$($sameName[0])', and the review matches it exactly. Run again with -$parameter $($sameName[0])."
            } else {
                Write-SreNote "No requests from the cloud role '$($check.Role)' in $($check.Component.name) in the last 30 days. Roles with requests: $(if ($others) { $others } else { 'none' }). If the app uses another role, pass it with -$parameter."
            }
        } elseif ($check.Functions) {
            $missing = @($check.Functions | Where-Object { $found.Operations -cnotcontains $_ })
            Write-SreOk ("Last 30 days: role '$($check.Role)' has Function requests for $($check.Functions.Count - $missing.Count) of $($check.Functions.Count) functions" + $(if ($missing) { " (none for $(($missing | Select-Object -First 8) -join ', '))" }))
        } else {
            Write-SreOk "Last 30 days: role '$($check.Role)' has $($found.Rows) requests"
        }
    }

    # A trial build checks the whole configuration (build_tool.py validates it) before anything is created.
    $null = Invoke-CaseBuild (New-CaseConfig '00000000-0000-0000-0000-000000000000')
    Write-SreOk ("Tool configuration checked with build_tool.py: $($state.Bindings.Count) functions" +
        $(if ($state.WebSource) { ', the Web App' } else { ', no Web App' }) +
        $(if ($state.Repository) { ", repository $($state.RepositoryUrl) ($($state.Repository.roots -join ', '))" } else { ', no repository' }))
    Write-SreLine ('Access for the agent identity: Monitoring Reader on ' + (($state.Scopes | ForEach-Object { ($_ -split '/')[-1] }) -join ', '))
    if ($state.Repository) {
        Write-SreLine "Code access: connect $($state.RepositoryUrl) in the portal after the deployment (the script cannot)."
    } else {
        Write-SreLine 'Code access: not configured (no -Repository). The review uses the telemetry only.'
    }
}

$configureCode = {
    param($context, $toolName, $code)
    Invoke-CaseBuild (New-CaseConfig $context.Vars.identityClientId)
}

$afterUpload = {
    param($context)
    $principal = $context.Vars.identityPrincipalId
    $context.Case['removeNotes'] = @($state.Scopes | ForEach-Object { "az role assignment delete --assignee $principal --role `"Monitoring Reader`" --scope $_" })
    if ($state.Repository) {
        Write-SreNote "One manual step: connect $($state.RepositoryUrl) in the agent, Build + configure > Context > Code access, with a read-only GitHub App or fine-grained token (connect-github-and-app-insights.md). Until then the report has no source citations."
    }
}

$engine = @{}
foreach ($key in 'Location', 'ResourceGroup', 'AgentName', 'ExistingAgentId', 'IdentityClientId', 'ModelProvider', 'SkipGrant', 'SkipScheduledTask', 'WhatIf') {
    if ($PSBoundParameters.ContainsKey($key)) { $engine[$key] = $PSBoundParameters[$key] }
}
try {
    Invoke-SreCaseDeployment -CaseDir $caseDir @engine -Hooks @{ Validate = $validate; ConfigureCode = $configureCode; AfterUpload = $afterUpload }
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
