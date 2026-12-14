#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 03 (Infrastructure operations health) with one command: the Azure SRE Agent, read-only access for its
    identity on the subscriptions and Log Analytics workspaces the report reads, and the case's tool, skill, subagent
    and monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. -WhatIf shows the plan, with what discovery found, and changes nothing.

    Without -SubscriptionIds the script first discovers, with Azure Resource Graph and no subscription list, every
    subscription you can read that holds the resource types the report covers (Arc machines and connected clusters,
    VMs, scale sets, AKS, Container Apps, App Service, storage, Key Vault, registries and databases), or the ones under
    -ManagementGroupId. The identity gets Reader on them and on the subscriptions that hold the data collection rules
    (DCRs) of those machines. Without -LogWorkspaceIds it gets Log Analytics Reader on the workspaces those DCRs send
    data to, at most 10, ranked by machines. The tool is configured with SUBSCRIPTION_IDS = "auto" and
    LOG_WORKSPACE_IDS = "auto": each run discovers again what the identity can read, so new subscriptions and
    workspaces are picked up once the identity can see them. Nothing deployed changes the machines.

    -ManagementGroupId assigns Reader and Log Analytics Reader once at the management group, so subscriptions added
    to it later are covered without running the script again.

    -SubscriptionIds and -LogWorkspaceIds are overrides: the tool then reads only those (workspace IDs are the GUIDs on
    each workspace's Overview page, at most 10).

    The operator-only load generator controlled-cpu-load.py is not deployed: it is never an agent tool.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Roles once at a management group, also for the subscriptions added to it later.
    ./iac/deploy.ps1 -Location swedencentral -ManagementGroupId <management group ID>

.EXAMPLE
    # Add the case to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>

.EXAMPLE
    # Overrides: only these subscriptions and workspaces.
    ./iac/deploy.ps1 -Location swedencentral -SubscriptionIds <subscription ID>,<subscription ID> -LogWorkspaceIds <workspace ID>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string[]] $SubscriptionIds,
    [string] $ManagementGroupId,
    [string[]] $LogWorkspaceIds,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force
$caseDir = Split-Path $PSScriptRoot -Parent
$arm = 'https://management.azure.com'
$graphUri = "$arm/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01"
$maxWorkspaces = 10
$guidPattern = '^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$'

# The same resource types and DCR association join as the tool (one join each: a second join on resources fails
# with DisallowedMaxNumberOfRemoteTables).
$types = "'microsoft.hybridcompute/machines', 'microsoft.kubernetes/connectedclusters', 'microsoft.compute/virtualmachines', " +
    "'microsoft.compute/virtualmachinescalesets', 'microsoft.containerservice/managedclusters', 'microsoft.app/containerapps', " +
    "'microsoft.web/sites', 'microsoft.web/serverfarms', 'microsoft.storage/storageaccounts', 'microsoft.keyvault/vaults', " +
    "'microsoft.containerregistry/registries', 'microsoft.sql/servers/databases', 'microsoft.dbforpostgresql/flexibleservers', " +
    "'microsoft.dbformysql/flexibleservers', 'microsoft.cache/redis'"
$bySubscription = "resources | where type in~ ($types) | summarize resources = count(), arcMachines = countif(type =~ 'microsoft.hybridcompute/machines') by subscriptionId = tolower(subscriptionId) " +
    "| join kind=leftouter (resourcecontainers | where type =~ 'microsoft.resources/subscriptions' | project subscriptionId = tolower(subscriptionId), name) on subscriptionId " +
    "| project subscriptionId, name, resources, arcMachines | order by resources desc"
$associations = "insightsresources | where type =~ 'microsoft.insights/datacollectionruleassociations' {0}" +
    "| where id has '/providers/microsoft.hybridcompute/machines/' or id has '/providers/microsoft.compute/virtualmachines/' or id has '/providers/microsoft.compute/virtualmachinescalesets/' "
$ruleSubscriptions = $associations + "| extend rule = tolower(tostring(properties.dataCollectionRuleId)) | where isnotempty(rule) " +
    "| summarize machines = count() by ruleSubscription = tostring(split(rule, '/')[2])"
$workspaceQuery = $associations + "| extend rule = tolower(tostring(properties.dataCollectionRuleId)), " +
    "machine = tostring(split(tolower(id), '/providers/microsoft.insights/')[0]) | where isnotempty(rule) " +
    "| join kind=inner (resources | where type =~ 'microsoft.insights/datacollectionrules' | extend rule = tolower(id) " +
    "| mv-expand destination = properties.destinations.logAnalytics " +
    "| project rule, workspaceResourceId = tolower(tostring(destination.workspaceResourceId)), workspaceId = tolower(tostring(destination.workspaceId))) on rule " +
    "| where isnotempty(workspaceResourceId) | summarize machines = dcount(machine) by workspaceResourceId, workspaceId | order by machines desc"

# Azure Resource Graph without a subscription list: everything you can read, or what is under the management group.
function Invoke-CaseGraph([string] $Query, [string] $Token) {
    $rows = @()
    $skip = $null
    do {
        $options = @{ resultFormat = 'objectArray'; '$top' = 1000 }
        if ($skip) { $options['$skipToken'] = $skip }
        $body = @{ query = $Query; options = $options }
        if ($ManagementGroupId) { $body.managementGroups = @($ManagementGroupId) }
        $r = Invoke-SreRest POST $graphUri $Token $body
        if ($r.Status -ne 200) { throw "Azure Resource Graph: HTTP $($r.Status) $($r.Data.error.message)" }
        $rows += @($r.Data.data)
        $skip = $r.Data.'$skipToken'
    } while ($skip)
    $rows
}

# The engine takes a skill's description from the front matter of its SKILL.md. The SKILL.md of this case has none
# (the portal writes it when you paste it), so the agent receives a temporary copy with the same front matter.
$skillCopies = Join-Path ([IO.Path]::GetTempPath()) "sre-case-skills-$PID"
if ([IO.Path]::IsPathRooted([IO.Path]::GetRelativePath($caseDir, $skillCopies))) { $skillCopies = Join-Path $PSScriptRoot '.skills' }

$validate = {
    param($context)
    $null = New-Item -ItemType Directory -Force $context.Vars.skillCopies
    foreach ($skill in @($context.Case.skills)) {
        $content = Get-Content (Join-Path $context.CaseDir $skill.file) -Raw
        if ($content -match '\A---\r?\n') { continue }
        $copy = Join-Path $context.Vars.skillCopies "$($skill.name).md"
        $tools = -join (@($skill.tools) | ForEach-Object { "  - $_`n" })
        [IO.File]::WriteAllText($copy, "---`nname: $($skill.name)`ndescription: $($skill.description)`ntools:`n$tools---`n`n$content")
        $skill.file = [IO.Path]::GetRelativePath($context.CaseDir, $copy)
    }

    $token = Get-SreToken $arm
    if (-not $token) { throw 'Could not get an Azure Resource Manager token. Run az login again.' }
    $requested = @($context.Vars.logWorkspaceIds)
    $workspaces = @()
    if ($requested) {
        # Overrides: find each workspace by its ID.
        $query = "resources | where type =~ 'microsoft.operationalinsights/workspaces' | extend workspaceId = tolower(tostring(properties.customerId)) | where workspaceId in ('$($requested -join "', '")') | project id = tolower(id), name, subscriptionId = tolower(subscriptionId), workspaceId"
        $found = Invoke-SreRest POST $graphUri $token @{ query = $query }
        if ($found.Status -ne 200) { throw "Could not look up the Log Analytics workspaces: HTTP $($found.Status) $($found.Data.error.message)" }
        foreach ($id in $requested) {
            $workspace = @($found.Data.data) | Where-Object { $_.workspaceId -eq $id } | Select-Object -First 1
            if (-not $workspace) { throw "-LogWorkspaceIds: there is no Log Analytics workspace with ID $id in the subscriptions you can read. Use the Workspace ID on the workspace's Overview page." }
            $workspaces += $workspace
        }
    } else {
        # Auto: the workspaces the DCRs of the in-scope machines send data to, ranked by machines.
        $filter = if ($context.Vars.autoSubscriptions) { '' } else { "| where subscriptionId in~ ('" + (@($context.Vars.toolSubscriptionIds) -join "', '") + "') " }
        try { $found = @(Invoke-CaseGraph ($workspaceQuery -f $filter) $token) }
        catch { throw "Could not read the data collection rule associations: $($_.Exception.Message). Use -LogWorkspaceIds." }
        $ranked = @($found | Group-Object workspaceId | ForEach-Object { $_.Group | Sort-Object { - [int]$_.machines } | Select-Object -First 1 } | Sort-Object { - [int]$_.machines })
        if ($ranked.Count -gt $maxWorkspaces) {
            Write-SreNote "$($ranked.Count) workspaces receive data from the machines' DCRs; the identity gets access to the $maxWorkspaces with most machines (the tool reads at most $maxWorkspaces)."
            $ranked = $ranked[0..($maxWorkspaces - 1)]
        }
        foreach ($w in $ranked) {
            $workspaces += [pscustomobject]@{ id = $w.workspaceResourceId; name = ($w.workspaceResourceId -split '/')[-1]; subscriptionId = ($w.workspaceResourceId -split '/')[2]; workspaceId = $w.workspaceId; machines = $w.machines }
        }
    }
    $context.Vars.workspaceScopes = @()
    foreach ($w in $workspaces) {
        $covered = if ($context.Vars.managementGroupId) { @($context.Vars.managementGroupSubscriptions) -contains $w.subscriptionId } else { $context.RoleScopes -contains "/subscriptions/$($w.subscriptionId)" }
        $machines = if ($w.machines) { " ($($w.machines) machines)" } else { '' }
        if ($covered -and $context.Vars.managementGroupId) {
            Write-SreOk "Workspace $($w.name)$machines is under the management group: the roles there cover its queries"
        } elseif ($covered) {
            Write-SreOk "Workspace $($w.name)$machines is in a subscription with Reader: that covers its queries"
        } else {
            $context.Vars.workspaceScopes += $w.id
            Write-SreOk "Workspace $($w.name)$machines`: the identity gets Log Analytics Reader on it"
        }
    }
    if (-not $workspaces) { Write-SreNote 'No workspace receives data from the machines in scope: the report will have no guest telemetry (VM Insights, Perf, Heartbeat). Use -LogWorkspaceIds to read one.' }
    if ($context.Vars.managementGroupId) {
        # One assignment at the management group also covers the subscriptions and workspaces added to it later.
        $context.Case.roles = @('Reader', 'Log Analytics Reader')
    }
    foreach ($s in @($context.Vars.extraReaders)) { Write-SreOk "Subscription $s holds DCRs of these machines outside the management group: the identity also gets Reader on it" }
    $subscriptionScope = if ($context.Vars.autoSubscriptions) { 'auto (each run discovers the subscriptions the identity can read)' } else { "$(@($context.Vars.subscriptionIds).Count) fixed subscription(s)" }
    $workspaceScope = if ($requested) { "$($requested.Count) fixed workspace(s)" } else { 'auto (from the DCR associations of the machines)' }
    Write-SreOk "Tool scope: subscriptions $subscriptionScope; workspaces $workspaceScope"
}

# "auto" reads better than an empty list in the saved tool; the tool treats both the same.
$configureCode = {
    param($context, $toolName, $code)
    foreach ($name in 'SUBSCRIPTION_IDS', 'LOG_WORKSPACE_IDS') {
        if ($code -match "(?m)^$name = \[\]") { $code = Set-SreConstant $code $name '"auto"' }
    }
    $code
}

$grantWorkspaces = {
    param($context)
    $context.Vars.workspaceGrantsRun = $true
    # With -ManagementGroupId, Reader on the subscriptions outside it that hold the machines' DCRs (workspace discovery joins them).
    $grants = @(@($context.Vars.extraReaders | Where-Object { $_ } | ForEach-Object { [pscustomobject]@{ Role = 'Reader'; Scope = "/subscriptions/$_" } }) +
        @($context.Vars.workspaceScopes | Where-Object { $_ } | ForEach-Object { [pscustomobject]@{ Role = 'Log Analytics Reader'; Scope = $_ } }))
    foreach ($grant in $grants) {
        $role = $grant.Role
        $scope = $grant.Scope
        $r = Invoke-SreAz @('role', 'assignment', 'create', '--assignee-object-id', $context.Vars.identityPrincipalId,
            '--assignee-principal-type', 'ServicePrincipal', '--role', $role, '--scope', $scope, '-o', 'none')
        if ($r.Ok) { Write-SreOk "$role on $scope" } else { Write-SreNote "Could not assign $role on ${scope}: $($r.Err)" }
    }
}

$afterUpload = {
    param($context)
    $scopes = @($context.Vars.workspaceScopes)
    $readers = @($context.Vars.extraReaders | Where-Object { $_ } | ForEach-Object { "/subscriptions/$_" })
    if (-not $scopes -and -not $readers) { return }
    $principal = $context.Vars.identityPrincipalId
    if (-not $context.Vars.workspaceGrantsRun) {
        Write-SreNote 'The roles on the workspaces and DCR subscriptions are not assigned (-SkipGrant). Someone with the rights runs:'
        foreach ($scope in $readers) { Write-SreLine "az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal --role Reader --scope $scope" }
        foreach ($scope in $scopes) { Write-SreLine "az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal --role `"Log Analytics Reader`" --scope $scope" }
    }
    $context.Case.removeNotes = @($context.Case.removeNotes) + @(@($readers) + @($scopes) | ForEach-Object { "az role assignment delete --assignee $principal --scope $_" })
}

try {
    $workspaceIds = @($LogWorkspaceIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ } | Select-Object -Unique)
    foreach ($id in $workspaceIds) {
        if ($id -notmatch $guidPattern) {
            throw "-LogWorkspaceIds: '$id' is not a workspace ID. Use the Workspace ID (a GUID) on the workspace's Overview page, not its name or resource ID."
        }
    }
    if ($workspaceIds.Count -gt $maxWorkspaces) { throw "-LogWorkspaceIds: the tool reads at most $maxWorkspaces workspaces; got $($workspaceIds.Count)." }
    $explicitSubscriptions = @($SubscriptionIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ } | Select-Object -Unique)
    $arguments = @{}
    foreach ($key in $PSBoundParameters.Keys) { if ($key -ne 'LogWorkspaceIds') { $arguments[$key] = $PSBoundParameters[$key] } }
    $autoSubscriptions = -not $explicitSubscriptions
    $discovered = @()
    $managementGroupSubscriptions = @()
    $extraReaders = @()
    $token = $null
    if ($autoSubscriptions) {
        # Discovery before anything is created: subscriptions with resources in scope and those holding their DCRs.
        $where = if ($ManagementGroupId) { "management group $ManagementGroupId" } else { 'the subscriptions you can read' }
        Write-SreStep "Discovering the resources in scope in $where"
        $token = Get-SreToken $arm
        if (-not $token) { throw 'Could not get an Azure Resource Manager token. Sign in with az login (Azure Cloud Shell already is).' }
        $found = @(Invoke-CaseGraph $bySubscription $token)
        if (-not $found) { throw "No resources of the report's types are visible in $where. Check the account (az account show) or pass -SubscriptionIds." }
        foreach ($s in $found) { Write-SreOk "$(if ($s.name) { $s.name } else { $s.subscriptionId }) ($($s.subscriptionId)): $($s.resources) resources, $($s.arcMachines) Arc machines" }
        $discovered = @($found | ForEach-Object { $_.subscriptionId })
        if (-not $ManagementGroupId) { $arguments.SubscriptionIds = $discovered }
    }
    if ($ManagementGroupId) {
        if (-not $token) { $token = Get-SreToken $arm }
        if (-not $token) { throw 'Could not get an Azure Resource Manager token. Sign in with az login (Azure Cloud Shell already is).' }
        $managementGroupSubscriptions = @(Invoke-CaseGraph "resourcecontainers | where type =~ 'microsoft.resources/subscriptions' | project subscriptionId = tolower(subscriptionId)" $token | ForEach-Object { $_.subscriptionId })
    }
    if (-not $workspaceIds) {
        # Workspace discovery joins the DCRs: the identity also needs Reader where the DCRs of these machines live.
        if (-not $token) { $token = Get-SreToken $arm }
        if (-not $token) { throw 'Could not get an Azure Resource Manager token. Sign in with az login (Azure Cloud Shell already is).' }
        $readers = if ($ManagementGroupId) { $managementGroupSubscriptions } elseif ($autoSubscriptions) { $discovered } else { $explicitSubscriptions }
        $filter = if ($autoSubscriptions) { '' } else { "| where subscriptionId in~ ('" + ($explicitSubscriptions -join "', '") + "') " }
        $rules = @(Invoke-CaseGraph ($ruleSubscriptions -f $filter) $token | Where-Object { $_.ruleSubscription -and $readers -notcontains $_.ruleSubscription.ToLowerInvariant() })
        $ruleIds = @($rules | ForEach-Object { $_.ruleSubscription.ToLowerInvariant() })
        if ($ManagementGroupId) {
            $extraReaders = $ruleIds
        } else {
            foreach ($r in $rules) { Write-SreOk "Subscription $($r.ruleSubscription.ToLowerInvariant()) holds the DCRs of $($r.machines) machine association(s): it also gets Reader" }
            $arguments.SubscriptionIds = @($readers) + $ruleIds
        }
    }
    Invoke-SreCaseDeployment -CaseDir $caseDir @arguments -Values @{
        logWorkspaceIds = [string[]]$workspaceIds; skillCopies = $skillCopies
        autoSubscriptions = $autoSubscriptions; toolSubscriptionIds = [string[]]$explicitSubscriptions
        managementGroupSubscriptions = [string[]]$managementGroupSubscriptions; extraReaders = [string[]]$extraReaders
    } -Hooks @{ Validate = $validate; ConfigureCode = $configureCode; BeforeGrantScript = $grantWorkspaces; AfterUpload = $afterUpload }
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    Remove-Item $skillCopies -Recurse -Force -ErrorAction SilentlyContinue
}
