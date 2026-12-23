#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 11 (Microsoft Fabric FinOps & chargeback, same tenant) with one command.

.DESCRIPTION
    1. Checks the sign-in, the agent region, the Fabric capacity quota and, unless -SkipFabric, that you are a
       Fabric administrator with a Fabric license.
    2. Deploys main.bicep: resource group, F-SKU capacity, Log Analytics, Application Insights, the Azure SRE Agent
       and its user-assigned managed identity, SRE Agent Administrator for you, and Reader + Cost Management Reader
       for the identity on this subscription.
    3. Unless -SkipFabric: creates a workspace on the capacity with a lakehouse and a notebook, runs the notebook
       once, and runs grant-fabric-finops-access.ps1 for the identity (security group, two tenant settings, Viewer).
    4. Uploads the tool (with the identity client ID in MANAGED_IDENTITY_CLIENT_ID), the skill, the subagent (with the
       built-in tools that keep the report in the portal) and the monthly scheduled task to the agent.
    Safe to run again: each step creates what is missing and updates the rest. -WhatIf shows the plan and changes
    nothing. Works in Azure Cloud Shell (PowerShell) and in PowerShell 7 with Azure CLI 2.60+.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Azure and the agent only; a Fabric administrator runs the grant command printed at the end.
    ./iac/deploy.ps1 -Location swedencentral -SkipFabric

.EXAMPLE
    # Customers who already have Fabric capacities: no new capacity and no demo workspace.
    ./iac/deploy.ps1 -Location swedencentral -SkipCapacity

.EXAMPLE
    # The same, with capacities in other subscriptions too.
    ./iac/deploy.ps1 -Location swedencentral -SkipCapacity -CapacitySubscriptionIds <subscription-1>,<subscription-2>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $CapacityLocation,
    [string] $ResourceGroup = 'rg-fabric-finops-demo',
    [ValidatePattern('^[a-z][a-z0-9-]{2,39}$')] [string] $AgentName = 'sre-fabric-finops',
    [ValidatePattern('^[a-z][a-z0-9]{2,62}$')] [string] $CapacityName,
    [ValidateSet('F2', 'F4', 'F8', 'F16', 'F32', 'F64')] [string] $CapacitySku = 'F2',
    [string] $WorkspaceName = 'finops-demo',
    [string] $ModelProvider = 'OpenAI',
    [string] $TimeZone = 'Europe/Madrid',
    [string[]] $CapacitySubscriptionIds,
    [switch] $SkipCapacity,
    [switch] $SkipFabric,
    [switch] $SkipScheduledTask,
    [switch] $IncludeGraphPermissions,
    [switch] $WhatIf
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$ProgressPreference = 'SilentlyContinue'  # the progress bar makes large answers many times slower in Cloud Shell
$caseDir = Split-Path $PSScriptRoot -Parent
$toolName = 'generate-fabric-chargeback-report'
$specialist = 'fabric-chargeback-live'
$taskName = 'Monthly Fabric FinOps and chargeback report'
$fabricApi = 'https://api.fabric.microsoft.com/v1'
$clock = [Diagnostics.Stopwatch]::StartNew()
if (-not $CapacityLocation) { $CapacityLocation = $Location }
Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force  # Connect-SreAgentApi and Get-SreSignedInUser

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
    [pscustomobject]@{ Status = [int]$response.StatusCode; Data = $data; Text = $text; Headers = $response.Headers }
}

function Get-Header($Response, [string] $Name) {
    $key = $Response.Headers.Keys | Where-Object { $_ -ieq $Name } | Select-Object -First 1
    if ($key) { [string]($Response.Headers[$key] | Select-Object -First 1) }
}

# Fabric answers some creations with 202 and an operation to poll.
function Invoke-Fabric([string] $Method, [string] $Path, $Body) {
    $token = Get-Token 'https://api.fabric.microsoft.com'
    $r = Invoke-Rest $Method "$fabricApi$Path" $token $Body
    $operation = Get-Header $r 'x-ms-operation-id'
    if ($r.Status -eq 202 -and $operation) {
        for ($i = 0; $i -lt 100; $i++) {
            Start-Sleep -Seconds 3
            $state = Invoke-Rest GET "$fabricApi/operations/$operation" $token
            if ($state.Data.status -eq 'Succeeded') { return Invoke-Rest GET "$fabricApi/operations/$operation/result" $token }
            if ($state.Data.status -eq 'Failed') { return $state }
        }
    }
    $r
}

function Get-FabricList([string] $Path) {
    $items = @()
    $next = $Path
    while ($next) {
        $r = Invoke-Fabric GET $next
        if ($r.Status -ne 200) { return $null }
        $items += @($r.Data.value)
        $next = $null
        if ($r.Data.continuationToken) {
            $separator = if ($Path.Contains('?')) { '&' } else { '?' }
            $next = "$Path${separator}continuationToken=$([uri]::EscapeDataString($r.Data.continuationToken))"
        }
    }
    , $items
}

function Get-FreeFabricCu([string] $Region) {
    $url = "https://management.azure.com/subscriptions/$subscriptionId/providers/Microsoft.Fabric/locations/$Region/usages?api-version=2023-11-01"
    $r = Invoke-Az @('rest', '--method', 'get', '--url', $url, '-o', 'json')
    if (-not $r.Ok) { return $null }
    $quota = ($r.Out | ConvertFrom-Json).value | Where-Object { $_.name.value -eq 'CapacityQuota' } | Select-Object -First 1
    if ($quota) { [int]($quota.limit - $quota.currentValue) } else { $null }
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

# ------------------------------------------------------------------ 1. Prerequisites
Write-Step 'Checking prerequisites'
$account = Invoke-Az @('account', 'show', '-o', 'json')
if (-not $account.Ok) { Stop-Deploy 'Sign in first with az login.' }
$account = $account.Out | ConvertFrom-Json
$tenantId = $account.tenantId
$subscriptionId = $account.id
# The current subscription, and the others that have Fabric capacities.
$capacitySubscriptions = @(@($subscriptionId) + @($CapacitySubscriptionIds -split ',') | ForEach-Object { "$_".Trim() } | Where-Object { $_ } | Select-Object -Unique)
$notIds = @($capacitySubscriptions | Where-Object { $_ -notmatch '^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$' })
if ($notIds) { Stop-Deploy "-CapacitySubscriptionIds takes subscription IDs. Not one: $($notIds -join ', ')" }
if ($account.user.type -ne 'user') { Stop-Deploy "Signed in as a $($account.user.type). Run it as a user: the capacity administrator and the Fabric administrator APIs need one." }
if (-not $WhatIf) {
    # Before anything is created. In Azure Cloud Shell it takes one more sign-in, with a code.
    try { $account = Connect-SreAgentApi $account } catch { Stop-Deploy $_.Exception.Message }
}
try { $me = Get-SreSignedInUser $account } catch { Stop-Deploy $_.Exception.Message }
if ($me.guest) { Stop-Deploy "You are a guest in this tenant ($($me.upn)). Fabric capacity administrators must be members of the tenant." }
Write-Ok "Subscription '$($account.name)' ($subscriptionId), tenant $tenantId, user $($me.upn)"

$agentRegions = (Invoke-Az @('provider', 'show', '-n', 'Microsoft.App', '--query', "resourceTypes[?resourceType=='agents'].locations | [0]", '-o', 'json')).Out | ConvertFrom-Json
if ($agentRegions -and -not ($agentRegions | Where-Object { (Format-Region $_) -eq (Format-Region $Location) })) {
    Stop-Deploy ("Azure SRE Agent is not available in '$Location'. Regions: " + (($agentRegions | ForEach-Object { Format-Region $_ }) -join ', '))
}
Write-Ok "Azure SRE Agent is available in $Location"

foreach ($namespace in 'Microsoft.App', 'Microsoft.Fabric', 'Microsoft.OperationalInsights', 'Microsoft.Insights', 'Microsoft.ManagedIdentity') {
    $state = (Invoke-Az @('provider', 'show', '-n', $namespace, '--query', 'registrationState', '-o', 'tsv')).Out
    if ($state -eq 'Registered') { continue }
    if ($WhatIf) { Write-Note "$namespace is $state; the deployment registers it." ; continue }
    $registered = Invoke-Az @('provider', 'register', '-n', $namespace, '--wait')
    if (-not $registered.Ok) { Stop-Deploy "Could not register $namespace`: $($registered.Err)" }
    Write-Ok "$namespace registered"
}

if (-not $CapacityName) {
    $hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes("$subscriptionId/$ResourceGroup")))
    $CapacityName = 'fabricfinops' + $hash.Substring(0, 6).ToLowerInvariant()
}
$existing = Invoke-Az @('resource', 'show', '-g', $ResourceGroup, '-n', $CapacityName, '--resource-type', 'Microsoft.Fabric/capacities', '--query', 'id', '-o', 'tsv')
if ($SkipCapacity) {
    Write-Note 'No new capacity (-SkipCapacity): the report reads the capacities you already have.'
} elseif ($existing.Ok -and $existing.Out) {
    Write-Ok "Capacity $CapacityName already exists"
} else {
    $needed = [int]$CapacitySku.Substring(1)
    $free = Get-FreeFabricCu $CapacityLocation
    if ($null -eq $free) {
        Write-Note "Could not read the Fabric quota in $CapacityLocation; the deployment reports it if it is missing."
    } elseif ($free -lt $needed) {
        $candidates = 'northeurope', 'westeurope', 'swedencentral', 'francecentral', 'germanywestcentral', 'uksouth', 'eastus', 'eastus2', 'westus2', 'westus3', 'centralus', 'australiaeast'
        $withQuota = @($candidates | Where-Object { (Get-FreeFabricCu $_) -ge $needed })
        $hint = if ($withQuota) { "Regions with quota: $($withQuota -join ', '). Add -CapacityLocation <region>." } else { 'Request Fabric capacity quota for the subscription.' }
        Stop-Deploy "No Fabric quota for $CapacitySku in $CapacityLocation ($free CU free). $hint"
    } else {
        Write-Ok "Fabric quota in ${CapacityLocation}: $free CU free; $CapacitySku needs $needed"
    }
}

$usesFabric = -not ($SkipCapacity -and $SkipFabric)
$fabricToken = if ($usesFabric) { Get-Token 'https://api.fabric.microsoft.com' }
# -WhatIf never asks you to sign in, and the sign-in that comes with Cloud Shell may have no access to Fabric.
$fabricUnknown = $usesFabric -and -not $fabricToken -and $WhatIf -and $env:ACC_CLOUD
if ($fabricUnknown) {
    Write-Note 'Your Fabric license and role are not checked in this preview: the sign-in that comes with Cloud Shell has no access to Fabric. The deployment asks you to sign in once more and checks them first.'
} elseif ($usesFabric) {
    # A new capacity needs a tenant that is signed up for Fabric; the Fabric steps also need a licensed user.
    $probe = Invoke-Rest GET "$fabricApi/workspaces" $fabricToken
    if ($probe.Status -ne 200) {
        Stop-Deploy "Fabric answered HTTP $($probe.Status) ($(if ($probe.Data.errorCode) { $probe.Data.errorCode } else { 'no detail' })). Sign in once at https://app.fabric.microsoft.com with this account: it signs the tenant up for Fabric and gives you the free license. Then run this again."
    }
    Write-Ok 'This tenant is signed up for Fabric and your account has a Fabric license'
}
if ($SkipFabric) {
    Write-Note 'Skipping the Fabric workspace and access steps (-SkipFabric).'
} elseif (-not $fabricUnknown) {
    $settings = Invoke-Rest GET "$fabricApi/admin/tenantsettings" $fabricToken
    if ($settings.Status -eq 200) {
        Write-Ok 'You are a Fabric administrator'
    } else {
        Stop-Deploy "The Fabric administrator APIs answered HTTP $($settings.Status). You need the Fabric Administrator (or Global Administrator) role. Without it, add -SkipFabric and give a Fabric administrator the command printed at the end."
    }
}

# ------------------------------------------------------------------ 2. Azure resources
# A second run on the same agent passes back the feature flags the service set on it (experimentalSettings), which a
# template without them would clear.
$experimental = @{}
$current = Invoke-Az @('resource', 'show', '-g', $ResourceGroup, '-n', $AgentName, '--resource-type', 'Microsoft.App/agents', '--api-version', '2026-07-01', '--query', 'properties.experimentalSettings', '-o', 'json')
if ($current.Ok -and $current.Out -and $current.Out -ne 'null') { $experimental = $current.Out | ConvertFrom-Json -AsHashtable }
$parametersFile = Join-Path ([IO.Path]::GetTempPath()) "fabric-finops-$AgentName.parameters.json"
[ordered]@{
    '$schema'      = 'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#'
    contentVersion = '1.0.0.0'
    parameters     = [ordered]@{
        location          = @{ value = $Location }
        capacityLocation  = @{ value = $CapacityLocation }
        resourceGroupName = @{ value = $ResourceGroup }
        agentName         = @{ value = $AgentName }
        capacityName      = @{ value = $CapacityName }
        capacitySku       = @{ value = $CapacitySku }
        capacityAdmins    = @{ value = @($me.upn) }
        deployerObjectId  = @{ value = $me.id }
        modelProvider     = @{ value = $ModelProvider }
        experimentalSettings = @{ value = $experimental }
        deployCapacity    = @{ value = (-not $SkipCapacity.IsPresent) }
    }
} | ConvertTo-Json -Depth 6 | Set-Content $parametersFile -Encoding utf8
$deployment = @('deployment', 'sub', '--name', "fabric-finops-$AgentName", '--location', $Location,
    '--template-file', (Join-Path $PSScriptRoot 'main.bicep'), '--parameters', "@$parametersFile")

if ($WhatIf) {
    Write-Step 'What the deployment would change (az deployment sub what-if)'
    & az deployment sub what-if @($deployment[2..($deployment.Count - 1)]) --only-show-errors
    Write-Step 'Then, without -WhatIf'
    if (-not $SkipFabric) {
        if (-not $SkipCapacity) { Write-Host "   - Fabric: workspace '$WorkspaceName' on $CapacityName with demo_lakehouse and demo_notebook, run once." }
        Write-Host '   - grant-fabric-finops-access.ps1 for the agent identity: group sg-sre-agent-fabric, two tenant settings, Viewer.'
        if ($capacitySubscriptions.Count -gt 1) { Write-Host "   - Reader + Cost Management Reader also on: $(@($capacitySubscriptions | Select-Object -Skip 1) -join ', ')." }
    }
    if ($IncludeGraphPermissions) { Write-Host '   - grant-graph-read-permissions.ps1: GroupMember.Read.All and User.Read.All for the identity.' }
    Write-Host "   - Agent: tool $toolName, skill and subagent $specialist$(if (-not $SkipScheduledTask) { ", task '$taskName' (0 7 2 * *)" })."
    Remove-Item $parametersFile -ErrorAction SilentlyContinue
    exit 0
}

Write-Step "Deploying the Azure resources (main.bicep): about 5 minutes"
$result = Invoke-Az (@('deployment', 'sub', 'create') + $deployment[2..($deployment.Count - 1)] + @('--query', 'properties.outputs', '-o', 'json'))
Remove-Item $parametersFile -ErrorAction SilentlyContinue
if (-not $result.Ok) { Stop-Deploy "The deployment failed: $($result.Err)" }
$outputs = $result.Out | ConvertFrom-Json
$agentId = $outputs.agentId.value
$clientId = $outputs.identityClientId.value
$principalId = $outputs.identityPrincipalId.value
$capacityId = $outputs.capacityId.value
$agentEndpoint = $outputs.agentEndpoint.value
for ($i = 0; $i -lt 30 -and -not $agentEndpoint; $i++) {
    Start-Sleep -Seconds 10
    $agentEndpoint = (Invoke-Az @('resource', 'show', '--ids', $agentId, '--api-version', '2026-07-01', '--query', 'properties.agentEndpoint', '-o', 'tsv')).Out
}
if (-not $agentEndpoint) { Stop-Deploy 'The agent has no endpoint yet. Wait a few minutes and run this again.' }
$agentEndpoint = $agentEndpoint.TrimEnd('/')
Write-Ok "Agent $AgentName ($agentEndpoint)"
Write-Ok "Managed identity: client ID $clientId, object ID $principalId"
if ($SkipCapacity) {
    Write-Ok 'Reader + Cost Management Reader on the subscription'
} else {
    Write-Ok "Capacity $CapacityName ($CapacitySku, $CapacityLocation); Reader + Cost Management Reader on the subscription"
}

# ------------------------------------------------------------------ 3. Fabric workspace and access
if (-not $SkipFabric -and -not $SkipCapacity) {
    Write-Step "Creating the demo workspace '$WorkspaceName' in Fabric"
    $fabricCapacity = $null
    for ($i = 0; $i -lt 30 -and -not $fabricCapacity; $i++) {
        $fabricCapacity = Get-FabricList '/capacities' | Where-Object { $_.displayName -eq $CapacityName } | Select-Object -First 1
        if (-not $fabricCapacity) { Start-Sleep -Seconds 10 }
    }
    if (-not $fabricCapacity) {
        Write-Note "Fabric does not list $CapacityName yet. Create the workspace by hand (README, step D2) and run this again."
    } elseif ($fabricCapacity.state -ne 'Active') {
        Write-Note "The capacity is $($fabricCapacity.state). Resume it (az resource invoke-action --action resume --ids $capacityId) and run this again."
    } else {
        $workspace = Get-FabricList '/workspaces' | Where-Object { $_.displayName -eq $WorkspaceName } | Select-Object -First 1
        if (-not $workspace) {
            $workspace = (Invoke-Fabric POST '/workspaces' @{ displayName = $WorkspaceName; capacityId = $fabricCapacity.id }).Data
        } elseif ($workspace.capacityId -ne $fabricCapacity.id) {
            Invoke-Fabric POST "/workspaces/$($workspace.id)/assignToCapacity" @{ capacityId = $fabricCapacity.id } | Out-Null
        }
        if (-not $workspace.id) {
            Write-Note "Could not create the workspace '$WorkspaceName'. Create it by hand (README, step D2) and run this again."
        } else {
            Write-Ok "Workspace $WorkspaceName on $CapacityName"
            $lakehouse = Get-FabricList "/workspaces/$($workspace.id)/lakehouses" | Where-Object { $_.displayName -eq 'demo_lakehouse' } | Select-Object -First 1
            if (-not $lakehouse) { $lakehouse = (Invoke-Fabric POST "/workspaces/$($workspace.id)/lakehouses" @{ displayName = 'demo_lakehouse' }).Data }
            if ($lakehouse.id) { Write-Ok 'Lakehouse demo_lakehouse' } else { Write-Note 'Could not create demo_lakehouse.' }

            $notebook = Get-FabricList "/workspaces/$($workspace.id)/notebooks" | Where-Object { $_.displayName -eq 'demo_notebook' } | Select-Object -First 1
            if (-not $notebook -and $lakehouse.id) {
                $table = "abfss://$($workspace.id)@onelake.dfs.fabric.microsoft.com/$($lakehouse.id)/Tables/demo_counts"
                $source = @(
                    '# Fabric notebook source', '', '# METADATA ********************', '',
                    '# META {', '# META   "kernel_info": {', '# META     "name": "synapse_pyspark"', '# META   },',
                    '# META   "dependencies": {', '# META     "lakehouse": {',
                    "# META       `"default_lakehouse`": `"$($lakehouse.id)`",",
                    '# META       "default_lakehouse_name": "demo_lakehouse",',
                    "# META       `"default_lakehouse_workspace_id`": `"$($workspace.id)`"",
                    '# META     }', '# META   }', '# META }', '',
                    '# CELL ********************', '',
                    'from pyspark.sql import functions as F',
                    "path = `"$table`"",
                    'df = spark.range(0, 5_000_000).withColumn("bucket", F.col("id") % 100)',
                    'df.groupBy("bucket").count().write.format("delta").mode("overwrite").save(path)',
                    'print(spark.read.format("delta").load(path).count(), "rows in demo_counts")', '',
                    '# METADATA ********************', '',
                    '# META {', '# META   "language": "python",', '# META   "language_group": "synapse_pyspark"', '# META }', ''
                ) -join "`n"
                $definition = @{
                    format = 'fabricGitSource'
                    parts  = @(@{ path = 'notebook-content.py'; payloadType = 'InlineBase64'; payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($source)) })
                }
                $notebook = (Invoke-Fabric POST "/workspaces/$($workspace.id)/notebooks" @{ displayName = 'demo_notebook'; definition = $definition }).Data
            }
            if ($notebook.id) {
                Write-Ok 'Notebook demo_notebook'
                $run = Invoke-Rest POST "$fabricApi/workspaces/$($workspace.id)/items/$($notebook.id)/jobs/instances?jobType=RunNotebook" (Get-Token 'https://api.fabric.microsoft.com') $null
                if ($run.Status -eq 202) { Write-Ok 'Notebook run started: the first Spark session of the report' } else { Write-Note "Could not start the notebook (HTTP $($run.Status)). Run it from Fabric." }
            } else {
                Write-Note 'Could not create demo_notebook. Create it by hand (README, step D2).'
            }
        }
    }
}

if (-not $SkipFabric) {
    Write-Step 'Granting read-only Fabric access to the agent identity (grant-fabric-finops-access.ps1)'
    for ($i = 0; $i -lt 24; $i++) {
        $sp = Invoke-Az @('ad', 'sp', 'show', '--id', $principalId, '--query', 'id', '-o', 'tsv')
        if ($sp.Ok -and $sp.Out) { break }
        Start-Sleep -Seconds 5
    }
    & (Join-Path $caseDir 'grant-fabric-finops-access.ps1') -FabricTenantId $tenantId -SubscriptionId $capacitySubscriptions -PrincipalObjectId $principalId -SkipLogin

    if ($IncludeGraphPermissions) {
        Write-Step 'Granting Microsoft Graph read permissions for group members (grant-graph-read-permissions.ps1)'
        & (Join-Path $caseDir 'grant-graph-read-permissions.ps1') -FabricTenantId $tenantId -PrincipalObjectId $principalId -SkipLogin
    }
}

# ------------------------------------------------------------------ 4. Tool, skill, subagent and task
Write-Step 'Uploading the tool, skill, subagent and monthly task to the agent'
$prompts = Get-Content (Join-Path $caseDir 'subagent-instructions-and-prompts.md') -Raw
$code = Get-Content (Join-Path $caseDir "$toolName.py") -Raw
$identityLine = '(?m)^(\s*MANAGED_IDENTITY_CLIENT_ID\s*=\s*)"[^"]*"'
if ([regex]::Matches($code, $identityLine).Count -ne 1) { Stop-Deploy "MANAGED_IDENTITY_CLIENT_ID is not set once in $toolName.py." }
$code = $code -replace $identityLine, ('${1}"' + $clientId + '"')
$code = $code -replace '(?m)^(\s*LOCAL_TIMEZONE\s*=\s*)"[^"]*"', ('${1}"' + $TimeZone + '"')
$skill = Get-Content (Join-Path $caseDir "skills/$specialist/SKILL.md") -Raw
# After READ_SECONDS the tool stops reading; it needs some more time to write the report.
$readSeconds = [int][regex]::Match($code, '(?m)^\s*READ_SECONDS\s*=\s*(\d+)').Groups[1].Value
if (-not $readSeconds) { Stop-Deploy "READ_SECONDS is not set in $toolName.py." }

$script:agentToken = Get-AgentToken
$uploaded = @(
    Set-AgentItem 'tools' $toolName 'ExtendedAgentTool' ([ordered]@{
            type           = 'PythonFunctionTool'
            functionCode   = $code
            timeoutSeconds = $readSeconds + 120
            description    = [regex]::Match($prompts, '(?m)^\| Description \| `([^`]+)` \|').Groups[1].Value
            parameters     = Get-SreMainParameters $code (Join-Path $caseDir 'tool-parameters.schema.json')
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
)
# Built-in tools of the platform that keep the report in the portal. The case works without them.
$portalTools = 'ListReports', 'SaveReport'
$subagent = [ordered]@{
    instructions             = Get-Section $prompts 'Copy-ready subagent instructions'
    handoffDescription       = [regex]::Match($prompts, '(?m)^\| Handoff description [^|]*\| `([^`]+)` \|').Groups[1].Value
    handoffs                 = @()
    tools                    = @($toolName) + $portalTools
    mcpTools                 = @()
    allowParallelToolCalls   = $false
    allowAsTopLevelAgent     = $true
    allowAsSubagent          = $true
    enableSkills             = $true
    addSystemSkills          = $false
    disableDocumentRetrieval = $true
    allowedSkills            = @($specialist)
}
$saved = Set-AgentItem 'agents' $specialist 'ExtendedAgent' $subagent
if (-not $saved) {
    $subagent.tools = @($toolName)
    $saved = Set-AgentItem 'agents' $specialist 'ExtendedAgent' $subagent
    if ($saved) { Write-Note "agents/$specialist was saved without the platform tools $($portalTools -join ', '): this agent does not have them, so the report is not kept in the portal." }
}
$uploaded += $saved
if (-not $SkipScheduledTask) {
    $uploaded += Set-AgentItem 'scheduledtasks' $taskName 'ScheduledTask' ([ordered]@{
            name           = $taskName
            description    = [regex]::Match($prompts, '(?m)^\| Description \(not a field[^|]*\| `([^`]+)` \|').Groups[1].Value
            cronExpression = '0 7 2 * *'
            agentPrompt    = Get-Section $prompts 'Scheduled task prompt'
            agent          = $specialist
            agentMode      = 'Autonomous'
            isEnabled      = $true
        })
}
foreach ($item in @(@('tools', $toolName), @('skills', $specialist), @('agents', $specialist))) {
    $check = Invoke-Rest GET "$agentEndpoint/api/v2/extendedAgent/$($item[0])/$($item[1])" $script:agentToken
    if ($check.Status -eq 200) { Write-Ok "$($item[0])/$($item[1])" } else { Write-Note "$($item[0])/$($item[1]) is not readable (HTTP $($check.Status))." }
}
if (-not $SkipScheduledTask) {
    $task = (Invoke-Rest GET "$agentEndpoint/api/v1/scheduledtasks" $script:agentToken).Data | Where-Object { $_.name -eq $taskName } | Select-Object -First 1
    if ($task) { Write-Ok "Scheduled task '$taskName': $($task.cronExpression) UTC, $($task.agent), $($task.agentMode)" } else { Write-Note "The scheduled task '$taskName' is not listed." }
}

# ------------------------------------------------------------------ Summary
$elapsed = '{0:mm\:ss}' -f $clock.Elapsed
Write-Step "Done in $elapsed"
if ($uploaded -contains $false) { Write-Note 'Some agent items failed; run the same command again to retry them.' }
Write-Host "   Agent:    https://sre.azure.com/agents$agentId"
if (-not $SkipCapacity) {
    Write-Host "   Capacity: $CapacityName ($CapacitySku). Pause it when you stop:  az resource invoke-action --action suspend --ids $capacityId"
    Write-Host "             Resume it:                                        az resource invoke-action --action resume --ids $capacityId"
}
if ($SkipFabric) {
    Write-Host "`n   A Fabric administrator still has to run, from this folder:"
    Write-Host "   ./grant-fabric-finops-access.ps1 -FabricTenantId $tenantId -SubscriptionId $($capacitySubscriptions -join ',') -PrincipalObjectId $principalId"
}
Write-Host "`n   Next: wait about 15 minutes for the tenant settings, then in the agent open New chat, type /agent, pick"
Write-Host "   $specialist and ask: Generate the Fabric FinOps report for the last 7 days."
Write-Host "   To see the report before that: Show me a demo of the Fabric report with simulated data."
Write-Host "   If that run is cancelled, the new agent is still getting ready: ask again in 5 minutes."
Write-Host "   Cost Management publishes each day 24-48 h later: give a new capacity a few days of use (README, step D4)."
Write-Host "`n   Remove everything: az role assignment delete --assignee $principalId --scope /subscriptions/$subscriptionId"
foreach ($other in @($capacitySubscriptions | Select-Object -Skip 1)) { Write-Host "                      az role assignment delete --assignee $principalId --scope /subscriptions/$other" }
Write-Host "                      az group delete -n $ResourceGroup --yes"
