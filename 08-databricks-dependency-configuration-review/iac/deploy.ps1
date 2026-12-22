#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 08 (Azure Databricks dependency mapping, configuration and FinOps review, same tenant) with one
    command.

.DESCRIPTION
    1. Checks the sign-in and the agent region, lists the Azure Databricks workspaces in the scope and, in each one,
       whether you are a Workspace Admin (needed to add the agent identity inside it).
    2. Deploys main.bicep: resource group, Log Analytics, Application Insights, the Azure SRE Agent and its
       user-assigned managed identity (outbound access allowed to *.azuredatabricks.net), and SRE Agent Administrator
       for you.
    3. Unless -SkipGrant: runs grant-databricks-permissions.ps1 for the identity: Reader (and, unless -SkipCost,
       Cost Management Reader) on the scope; inside each workspace, the identity as a service principal that is never
       admin, CAN_VIEW on jobs, pipelines and SQL warehouses, and Unity Catalog BROWSE, USE_CATALOG and USE_SCHEMA.
    4. Uploads the tool (with your tenant ID and the identity client ID), the skill and the subagent to the agent.
    It does not create or change any Databricks workspace, cluster or SQL warehouse. Safe to run again: each step
    creates what is missing and updates the rest. -WhatIf shows the plan and changes nothing in Azure. Works in Azure
    Cloud Shell (PowerShell) and in PowerShell 7 with Azure CLI 2.60+.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Workspaces in several subscriptions: read access at the management group, inherited by its subscriptions.
    ./iac/deploy.ps1 -Location swedencentral -ManagementGroupId <management-group-id>

.EXAMPLE
    # Azure and the agent only; a Workspace Admin runs the grant command printed at the end.
    ./iac/deploy.ps1 -Location swedencentral -SkipGrant
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup = 'rg-databricks-review-demo',
    [ValidatePattern('^[a-z][a-z0-9-]{2,39}$')] [string] $AgentName = 'sre-databricks-review',
    [string] $ManagementGroupId,
    [string[]] $SubscriptionIds,
    [string[]] $Workspaces,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipCost,
    [switch] $SkipGrant,
    [switch] $WhatIf
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$caseDir = Split-Path $PSScriptRoot -Parent
$toolName = 'databricks-dependency-report'
$specialist = 'databricks-dependency-live'
$databricksResource = '2ff814a6-3304-4ab8-85cb-cd0e6f879c1d'
$clock = [Diagnostics.Stopwatch]::StartNew()
Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force  # Connect-SreAgentApi

function Write-Step([string] $Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Write-Ok([string] $Text) { Write-Host "   OK  $Text" -ForegroundColor Green }
function Write-Note([string] $Text) { Write-Host "   !!  $Text" -ForegroundColor Yellow }
function Stop-Deploy([string] $Text) { Write-Host "   XX  $Text" -ForegroundColor Red; exit 1 }

function Invoke-Az([string[]] $Arguments) {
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

function Get-Token([string] $Resource) {
    $r = Invoke-Az @('account', 'get-access-token', '--resource', $Resource, '--query', 'accessToken', '-o', 'tsv')
    if ($r.Ok -and $r.Out) { $r.Out } else { $null }
}

# REST calls go through Invoke-WebRequest, not "az rest": on Windows az is a .cmd file and cmd.exe can cut a URL at '&'.
function Invoke-Rest([string] $Method, [string] $Uri, [string] $Token, $Body) {
    $request = @{
        Method = $Method; Uri = $Uri; Headers = @{ Authorization = "Bearer $Token" }
        SkipHttpErrorCheck = $true; TimeoutSec = 180
    }
    if ($null -ne $Body) {
        $request.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30 -Compress))
        $request.ContentType = 'application/json; charset=utf-8'
    }
    $response = Invoke-WebRequest @request
    $text = [string]$response.Content
    $data = $null
    if ($text) { try { $data = $text | ConvertFrom-Json -Depth 64 } catch { $data = $null } }
    [pscustomobject]@{ Status = [int]$response.StatusCode; Data = $data; Text = $text }
}

function Format-Region([string] $Name) { ($Name -replace '\s', '').ToLowerInvariant() }

function Get-AgentToken {
    foreach ($audience in 'https://azuresre.ai', 'https://azuresre.dev') {
        $token = Get-Token $audience
        if ($token) { return $token }
    }
    Stop-Deploy 'Could not get a token for the agent API. Run az login again.'
}

# PUT /api/v2/extendedAgent/{kind}/{name}; the role assignment and a new agent can take a few minutes to answer.
function Set-AgentItem([string] $Kind, [string] $Name, [string] $Type, $Properties) {
    $uri = "$agentEndpoint/api/v2/extendedAgent/$Kind/$([uri]::EscapeDataString($Name))"
    $body = [ordered]@{ name = $Name; type = $Type; tags = @(); properties = $Properties }
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        $r = Invoke-Rest PUT $uri $script:agentToken $body
        if ($r.Status -ge 200 -and $r.Status -lt 300) { return $true }
        if ($r.Status -notin 401, 403, 404, 408, 429, 500, 502, 503, 504) { break }
        if ($attempt -eq 1) { Write-Note "$Kind/$Name answered HTTP $($r.Status); waiting for the agent and your role to be ready (up to 5 minutes)." }
        Start-Sleep -Seconds 10
        $script:agentToken = Get-AgentToken
    }
    Write-Note "$Kind/$Name failed: HTTP $($r.Status) $($r.Text)"
    $false
}

function Get-Section([string] $Text, [string] $Heading) {
    $fence = '```'
    $pattern = '(?ms)^#+ ' + [regex]::Escape($Heading) + '\s*$.*?^' + $fence + 'text\r?\n(.*?)\r?\n' + $fence
    $m = [regex]::Match($Text, $pattern)
    if (-not $m.Success) { Stop-Deploy "Section '$Heading' not found in subagent-instructions-and-prompts.md." }
    $m.Groups[1].Value
}

# Your role in one workspace, read with your own Azure Databricks token (the same call Launch Workspace makes).
function Get-WorkspaceRole([string] $WorkspaceHost, [string] $Token) {
    if (-not $WorkspaceHost) { return 'no URL yet (the workspace is still being deployed)' }
    if (-not $Token) { return 'unknown: no Azure Databricks token for your user' }
    try {
        $r = Invoke-WebRequest -Uri "https://$WorkspaceHost/api/2.0/preview/scim/v2/Me" -Headers @{ Authorization = "Bearer $Token" } -SkipHttpErrorCheck -TimeoutSec 30
    } catch {
        return 'not reachable (private network or DNS): it gets the Azure-side review only'
    }
    $text = [string]$r.Content
    if ($text -match 'Did not find workspace') { return 'not initialized: open it once with Launch Workspace in the Azure portal, then run this again' }
    if ($r.StatusCode -in 401, 403) { return 'you are not a Workspace Admin: a Workspace Admin must run the grant for it' }
    if ($r.StatusCode -ne 200) { return "HTTP $($r.StatusCode)" }
    $groups = @(($text | ConvertFrom-Json).groups | ForEach-Object { $_.display })
    if ($groups -contains 'admins') { 'Workspace Admin' } else { 'you are not a Workspace Admin: a Workspace Admin must run the grant for it' }
}

# ------------------------------------------------------------------ 1. Prerequisites
Write-Step 'Checking prerequisites'
$account = Invoke-Az @('account', 'show', '-o', 'json')
if (-not $account.Ok) { Stop-Deploy 'Sign in first with az login.' }
$account = $account.Out | ConvertFrom-Json
$tenantId = $account.tenantId
$subscriptionId = $account.id
if ($account.user.type -ne 'user') { Stop-Deploy "Signed in as a $($account.user.type). Run it as a user: adding the identity inside the workspaces needs a Workspace Admin." }
if (-not $WhatIf) {
    # Before anything is created. In Azure Cloud Shell it takes one more sign-in, with a code.
    try { $account = Connect-SreAgentApi $account } catch { Stop-Deploy $_.Exception.Message }
}
$me = Invoke-Az @('ad', 'signed-in-user', 'show', '--query', '{id:id, upn:userPrincipalName}', '-o', 'json')
if (-not $me.Ok -and $me.Err -match 'InteractionRequired|TokenCreatedWithOutdatedPolicies|Continuous access') {
    # Continuous access evaluation can revoke the cached Microsoft Graph token; asking for a new one usually renews it.
    $null = Get-Token 'https://graph.microsoft.com'
    $me = Invoke-Az @('ad', 'signed-in-user', 'show', '--query', '{id:id, upn:userPrincipalName}', '-o', 'json')
}
if (-not $me.Ok) { Stop-Deploy "Could not read your user in Microsoft Entra ID: $($me.Err) Run az login again, then this script." }
$me = $me.Out | ConvertFrom-Json
Write-Ok "Subscription '$($account.name)' ($subscriptionId), tenant $tenantId, user $($me.upn)"

$agentRegions = (Invoke-Az @('provider', 'show', '-n', 'Microsoft.App', '--query', "resourceTypes[?resourceType=='agents'].locations | [0]", '-o', 'json')).Out | ConvertFrom-Json
if ($agentRegions -and -not ($agentRegions | Where-Object { (Format-Region $_) -eq (Format-Region $Location) })) {
    Stop-Deploy ("Azure SRE Agent is not available in '$Location'. Regions: " + (($agentRegions | ForEach-Object { Format-Region $_ }) -join ', '))
}
Write-Ok "Azure SRE Agent is available in $Location"

foreach ($namespace in 'Microsoft.App', 'Microsoft.OperationalInsights', 'Microsoft.Insights', 'Microsoft.ManagedIdentity') {
    $state = (Invoke-Az @('provider', 'show', '-n', $namespace, '--query', 'registrationState', '-o', 'tsv')).Out
    if ($state -eq 'Registered') { continue }
    if ($WhatIf) { Write-Note "$namespace is $state; the deployment registers it." ; continue }
    $registered = Invoke-Az @('provider', 'register', '-n', $namespace, '--wait')
    if (-not $registered.Ok) { Stop-Deploy "Could not register $namespace`: $($registered.Err)" }
    Write-Ok "$namespace registered"
}

$subscriptionList = @()
if ($SubscriptionIds) {
    $subscriptionList = @($SubscriptionIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ } | Select-Object -Unique)
}
if ($ManagementGroupId) {
    $scopeLabel = "management group $ManagementGroupId"
    $roleScopes = @("/providers/Microsoft.Management/managementGroups/$ManagementGroupId")
} else {
    if (-not $subscriptionList) { $subscriptionList = @($subscriptionId) }
    $scopeLabel = if ($subscriptionList.Count -eq 1 -and $subscriptionList[0] -eq $subscriptionId) { "subscription '$($account.name)'" } else { "$($subscriptionList.Count) subscription(s)" }
    $roleScopes = @($subscriptionList | ForEach-Object { "/subscriptions/$_" })
}

$graphBody = [ordered]@{
    query   = "resources | where type =~ 'microsoft.databricks/workspaces' | project name, subscriptionId, resourceGroup, workspaceUrl = tostring(properties.workspaceUrl), sku = tostring(sku.name) | order by subscriptionId asc, name asc"
    options = @{ '$top' = 1000; resultFormat = 'objectArray' }
}
if ($ManagementGroupId) { $graphBody.managementGroups = @($ManagementGroupId) } else { $graphBody.subscriptions = $subscriptionList }
$graph = Invoke-Rest POST 'https://management.azure.com/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01' (Get-Token 'https://management.azure.com') $graphBody
if ($graph.Status -ne 200) { Stop-Deploy "Azure Resource Graph answered HTTP $($graph.Status) for the $scopeLabel. Check that your user can read it." }
$found = @($graph.Data.data | Where-Object { $_ })
if ($Workspaces) {
    $wanted = @($Workspaces | ForEach-Object { $_.Trim().ToLowerInvariant() })
    $found = @($found | Where-Object { $wanted -contains "$($_.subscriptionId)/$($_.resourceGroup)/$($_.name)".ToLowerInvariant() -or $wanted -contains "$($_.resourceGroup)/$($_.name)".ToLowerInvariant() })
}
$notAdmin = 0
if (-not $found) {
    Write-Note "No Azure Databricks workspace in the $scopeLabel. The agent is deployed anyway; the report answers no_workspaces_visible until a workspace exists and you run this again."
} else {
    Write-Ok "$($found.Count) Azure Databricks workspace(s) in the $scopeLabel; your role in each:"
    $databricksToken = Get-Token $databricksResource
    foreach ($w in ($found | Select-Object -First 25)) {
        $role = Get-WorkspaceRole $w.workspaceUrl $databricksToken
        if ($role -ne 'Workspace Admin') { $notAdmin++ }
        Write-Host ("       {0,-32} {1,-9} {2}" -f $w.name, $w.sku, $role)
    }
    if ($found.Count -gt 25) { Write-Host "       ... and $($found.Count - 25) more; the grant step checks all of them." }
    if ($notAdmin) { Write-Note "$notAdmin workspace(s) will not get in-workspace access from your run; the report still gives them the Azure-side review." }
}

# ------------------------------------------------------------------ 2. Azure resources
# A second run on the same agent passes back the feature flags the service set on it (experimentalSettings), which a
# template without them would clear.
$experimental = @{}
$current = Invoke-Az @('resource', 'show', '-g', $ResourceGroup, '-n', $AgentName, '--resource-type', 'Microsoft.App/agents', '--api-version', '2026-07-01', '--query', 'properties.experimentalSettings', '-o', 'json')
if ($current.Ok -and $current.Out -and $current.Out -ne 'null') { $experimental = $current.Out | ConvertFrom-Json -AsHashtable }
$parametersFile = Join-Path ([IO.Path]::GetTempPath()) "databricks-review-$AgentName.parameters.json"
[ordered]@{
    '$schema'      = 'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#'
    contentVersion = '1.0.0.0'
    parameters     = [ordered]@{
        location          = @{ value = $Location }
        resourceGroupName = @{ value = $ResourceGroup }
        agentName         = @{ value = $AgentName }
        deployerObjectId  = @{ value = $me.id }
        modelProvider     = @{ value = $ModelProvider }
        experimentalSettings = @{ value = $experimental }
    }
} | ConvertTo-Json -Depth 6 | Set-Content $parametersFile -Encoding utf8
$deployment = @('deployment', 'sub', '--name', "databricks-review-$AgentName", '--location', $Location,
    '--template-file', (Join-Path $PSScriptRoot 'main.bicep'), '--parameters', "@$parametersFile")
$readRoles = if ($SkipCost) { 'Reader' } else { 'Reader + Cost Management Reader' }

if ($WhatIf) {
    Write-Step 'What the deployment would change (az deployment sub what-if)'
    & az deployment sub what-if @($deployment[2..($deployment.Count - 1)]) --only-show-errors
    Write-Step 'Then, without -WhatIf'
    if (-not $SkipGrant) {
        Write-Host "   - grant-databricks-permissions.ps1 for the agent identity: $readRoles on the $scopeLabel; in each"
        Write-Host '     workspace where you are Workspace Admin: the identity (never admin), CAN_VIEW on jobs, pipelines and'
        Write-Host '     SQL warehouses, Unity Catalog BROWSE + USE_CATALOG + USE_SCHEMA.'
    }
    Write-Host "   - Agent: tool $toolName, skill and subagent $specialist."
    Remove-Item $parametersFile -ErrorAction SilentlyContinue
    exit 0
}

Write-Step 'Deploying the Azure resources (main.bicep): about 5 minutes'
$result = Invoke-Az (@('deployment', 'sub', 'create') + $deployment[2..($deployment.Count - 1)] + @('--query', 'properties.outputs', '-o', 'json'))
Remove-Item $parametersFile -ErrorAction SilentlyContinue
if (-not $result.Ok) { Stop-Deploy "The deployment failed: $($result.Err)" }
$outputs = $result.Out | ConvertFrom-Json
$agentId = $outputs.agentId.value
$clientId = $outputs.identityClientId.value
$principalId = $outputs.identityPrincipalId.value
$agentEndpoint = $outputs.agentEndpoint.value
for ($i = 0; $i -lt 30 -and -not $agentEndpoint; $i++) {
    Start-Sleep -Seconds 10
    $agentEndpoint = (Invoke-Az @('resource', 'show', '--ids', $agentId, '--api-version', '2026-07-01', '--query', 'properties.agentEndpoint', '-o', 'tsv')).Out
}
if (-not $agentEndpoint) { Stop-Deploy 'The agent has no endpoint yet. Wait a few minutes and run this again.' }
$agentEndpoint = $agentEndpoint.TrimEnd('/')
Write-Ok "Agent $AgentName ($agentEndpoint)"
Write-Ok "Managed identity: client ID $clientId, object ID $principalId"

# ------------------------------------------------------------------ 3. Read-only access
$grantOk = $null
if ($SkipGrant) {
    Write-Note 'Skipping grant-databricks-permissions.ps1 (-SkipGrant).'
} else {
    Write-Step 'Granting read-only access to the agent identity (grant-databricks-permissions.ps1)'
    for ($i = 0; $i -lt 24; $i++) {
        $sp = Invoke-Az @('ad', 'sp', 'show', '--id', $clientId, '--query', 'id', '-o', 'tsv')
        if ($sp.Ok -and $sp.Out) { break }
        Start-Sleep -Seconds 5
    }
    $grant = @{ IdentityClientId = $clientId }
    if ($ManagementGroupId) { $grant.ManagementGroupId = $ManagementGroupId } else { $grant.SubscriptionIds = $subscriptionList }
    if ($Workspaces) { $grant.Workspaces = $Workspaces }
    if (-not $SkipCost) { $grant.IncludeCost = $true }
    # The grant script writes databricks-access-summary.csv in the current folder: keep it in the case folder.
    Push-Location $caseDir
    try {
        & (Join-Path $caseDir 'grant-databricks-permissions.ps1') @grant
        $grantOk = $true
    } catch {
        Write-Note "grant-databricks-permissions.ps1 stopped: $($_.Exception.Message)"
        $grantOk = $false
    } finally {
        Pop-Location
    }
}

# ------------------------------------------------------------------ 4. Tool, skill and subagent
Write-Step 'Uploading the tool, skill and subagent to the agent'
$prompts = Get-Content (Join-Path $caseDir 'subagent-instructions-and-prompts.md') -Raw
$readme = Get-Content (Join-Path $caseDir 'README.md') -Raw
$schema = Get-Content (Join-Path $caseDir 'tool-parameters.schema.json') -Raw | ConvertFrom-Json
$code = Get-Content (Join-Path $caseDir 'generate-databricks-dependency-report.py') -Raw
foreach ($setting in @(@('SRE_TENANT_ID', $tenantId), @('TARGET_TENANT_ID', $tenantId), @('MANAGED_IDENTITY_CLIENT_ID', $clientId))) {
    $line = '(?m)^(' + $setting[0] + '\s*=\s*)"[^"]*"'
    if ([regex]::Matches($code, $line).Count -ne 1) { Stop-Deploy "$($setting[0]) is not set once in generate-databricks-dependency-report.py." }
    $code = [regex]::Replace($code, $line, '${1}"' + $setting[1] + '"')
}
$description = [regex]::Match($readme, '(?s)paste this \*\*Description\*\*:\s*```text\s*\r?\n\s*(.+?)\r?\n\s*```').Groups[1].Value.Trim()
if (-not $description) { Stop-Deploy 'The tool description was not found in README.md (Step 2).' }

# The portal reads the inputs from def main(...); the same names, types and defaults, described from the schema.
$signature = [regex]::Match($code, '(?ms)^def main\((.*?)\)\s*->').Groups[1].Value
$parameters = @(foreach ($m in [regex]::Matches($signature, '(?m)^\s*(\w+):\s*(str|int)\s*=\s*(.+?),?\s*$')) {
        $name = $m.Groups[1].Value
        $isInt = $m.Groups[2].Value -eq 'int'
        $default = $m.Groups[3].Value.Trim().Trim('"')
        $property = $schema.properties.$name
        $text = if ($property.description) { [string]$property.description } else { $name }
        $text += if ($isInt) { " Default: $default" } else { " Default: '$default'" }
        if ($property.enum) { $text += ' Allowed: [' + (($property.enum | ForEach-Object { "'$_'" }) -join ', ') + ']' }
        [ordered]@{ name = $name; type = $(if ($isInt) { 'int' } else { 'string' }); description = $text; required = $false }
    })
if ($parameters.Count -ne 13) { Stop-Deploy "Expected the 13 inputs of def main(...) in the tool file, found $($parameters.Count)." }
$skill = Get-Content (Join-Path $caseDir "skills/$specialist/SKILL.md") -Raw

$script:agentToken = Get-AgentToken
$uploaded = @(
    Set-AgentItem 'tools' $toolName 'ExtendedAgentTool' ([ordered]@{
            type           = 'PythonFunctionTool'
            functionCode   = $code
            timeoutSeconds = 900
            description    = $description
            parameters     = $parameters
            dependencies   = @()
            attributes     = @()
            authEnabled    = $false
            toolMode       = 'Auto'
        })
    Set-AgentItem 'skills' $specialist 'Skill' ([ordered]@{
            description     = [regex]::Match($skill, '(?m)^description:\s*(.+?)\s*$').Groups[1].Value
            tools           = @($toolName)
            skillContent    = $skill
            additionalFiles = @()
        })
    Set-AgentItem 'agents' $specialist 'ExtendedAgent' ([ordered]@{
            instructions             = Get-Section $prompts 'Copy-ready instructions'
            handoffDescription       = ''
            handoffs                 = @()
            tools                    = @($toolName)
            mcpTools                 = @()
            allowParallelToolCalls   = $false
            allowAsTopLevelAgent     = $true
            allowAsSubagent          = $true
            enableSkills             = $true
            addSystemSkills          = $false
            disableDocumentRetrieval = $true
            allowedSkills            = @($specialist)
        })
)
foreach ($item in @(@('tools', $toolName), @('skills', $specialist), @('agents', $specialist))) {
    $check = Invoke-Rest GET "$agentEndpoint/api/v2/extendedAgent/$($item[0])/$($item[1])" $script:agentToken
    if ($check.Status -ne 200) { Write-Note "$($item[0])/$($item[1]) is not readable (HTTP $($check.Status))."; continue }
    if ($item[0] -eq 'tools') {
        $saved = $check.Data.properties
        $configured = $saved.functionCode.Contains("MANAGED_IDENTITY_CLIENT_ID = `"$clientId`"")
        Write-Ok "tools/$toolName ($($saved.parameters.Count) inputs, timeout $($saved.timeoutSeconds) s, identity $(if ($configured) { 'configured' } else { 'NOT configured' }))"
    } else {
        Write-Ok "$($item[0])/$($item[1])"
    }
}

# ------------------------------------------------------------------ Summary
$elapsed = '{0:mm\:ss}' -f $clock.Elapsed
Write-Step "Done in $elapsed"
if ($uploaded -contains $false) { Write-Note 'Some agent items failed; run the same command again to retry them.' }
Write-Host "   Agent:    https://sre.azure.com/agents$agentId"
if ($SkipGrant -or $grantOk -eq $false) {
    $scopeArgs = if ($ManagementGroupId) { "-ManagementGroupId $ManagementGroupId" } else { '-SubscriptionIds ' + ($subscriptionList -join ',') }
    Write-Host "`n   A Workspace Admin still has to run, from the case folder:"
    Write-Host "   ./grant-databricks-permissions.ps1 -IdentityClientId $clientId $scopeArgs$(if (-not $SkipCost) { ' -IncludeCost' })"
}
Write-Host "`n   Next: wait about 15 minutes (a new agent prepares its Python environment and the permissions propagate),"
Write-Host "   then in the agent open New chat, type /agent, pick $specialist and ask:"
Write-Host '   List every Azure Databricks workspace you can see, grouped by subscription.'
Write-Host '   Then: Generate the Azure Databricks report for every workspace in every subscription.'
Write-Host '   Run this again after you create jobs, pipelines or SQL warehouses: they get CAN_VIEW then.'
Write-Host "`n   Remove everything:"
foreach ($scope in $roleScopes) { Write-Host "      az role assignment delete --assignee $principalId --scope $scope" }
Write-Host "      az group delete -n $ResourceGroup --yes"
Write-Host '   The identity stays listed inside each workspace until a Workspace Admin removes it (Settings > Identity and access).'
