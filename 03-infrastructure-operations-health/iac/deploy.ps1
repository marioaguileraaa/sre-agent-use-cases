#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 03 (Infrastructure operations health) with one command: the Azure SRE Agent, Reader for its identity
    on the subscription, and the case's tool, skill, subagent and monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. -WhatIf shows the plan and changes nothing.

    -LogWorkspaceIds sets LOG_WORKSPACE_IDS in the tool: up to five Log Analytics workspace IDs (the GUID on the
    workspace's Overview page) that receive the VM Insights, Perf and Heartbeat data of your machines. Without it the
    report has no guest telemetry. Reader on the subscription covers the queries to a workspace in that subscription;
    a workspace in another subscription gets Log Analytics Reader for the identity.

    The operator-only load generator controlled-cpu-load.py is not deployed: it is never an agent tool.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -LogWorkspaceIds <workspace ID> -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -LogWorkspaceIds <workspace ID>,<workspace ID>

.EXAMPLE
    # Add the case to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -LogWorkspaceIds <workspace ID> -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string[]] $SubscriptionIds,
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

    # Finds each workspace by its ID; Reader on the reviewed subscription does not reach a workspace in another one.
    $ids = @($context.Vars.logWorkspaceIds)
    $context.Vars.workspaceScopes = @()
    if (-not $ids) {
        Write-SreNote 'No -LogWorkspaceIds: the report has no guest telemetry (VM Insights, Perf, Heartbeat). Run again with -LogWorkspaceIds to add it.'
        return
    }
    $query = "resources | where type =~ 'microsoft.operationalinsights/workspaces' | extend workspaceId = tolower(tostring(properties.customerId)) | where workspaceId in ('$($ids -join "', '")') | project id, name, subscriptionId, workspaceId"
    $found = Invoke-SreRest POST 'https://management.azure.com/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01' (Get-SreToken 'https://management.azure.com') @{ query = $query }
    if ($found.Status -ne 200) { throw "Could not look up the Log Analytics workspaces: HTTP $($found.Status) $($found.Data.error.message)" }
    foreach ($id in $ids) {
        $workspace = @($found.Data.data) | Where-Object { $_.workspaceId -eq $id } | Select-Object -First 1
        if (-not $workspace) { throw "-LogWorkspaceIds: there is no Log Analytics workspace with ID $id in the subscriptions you can read. Use the Workspace ID on the workspace's Overview page." }
        if ($context.RoleScopes -contains "/subscriptions/$($workspace.subscriptionId)") {
            Write-SreOk "Workspace $($workspace.name) is in the reviewed subscription: Reader covers its queries"
        } else {
            $context.Vars.workspaceScopes += $workspace.id
            Write-SreOk "Workspace $($workspace.name) is in subscription $($workspace.subscriptionId): the identity gets Log Analytics Reader on it"
        }
    }
}

$grantWorkspaces = {
    param($context)
    $context.Vars.workspaceGrantsRun = $true
    foreach ($scope in @($context.Vars.workspaceScopes)) {
        $r = Invoke-SreAz @('role', 'assignment', 'create', '--assignee-object-id', $context.Vars.identityPrincipalId,
            '--assignee-principal-type', 'ServicePrincipal', '--role', 'Log Analytics Reader', '--scope', $scope, '-o', 'none')
        if ($r.Ok) { Write-SreOk "Log Analytics Reader on $scope" } else { Write-SreNote "Could not assign Log Analytics Reader on ${scope}: $($r.Err)" }
    }
}

$afterUpload = {
    param($context)
    $scopes = @($context.Vars.workspaceScopes)
    if (-not $scopes) { return }
    $principal = $context.Vars.identityPrincipalId
    if (-not $context.Vars.workspaceGrantsRun) {
        Write-SreNote 'Log Analytics Reader on the workspaces outside the subscription is not assigned (-SkipGrant). Someone with the rights runs:'
        foreach ($scope in $scopes) { Write-SreLine "az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal --role `"Log Analytics Reader`" --scope $scope" }
    }
    $context.Case.removeNotes = @($context.Case.removeNotes) + @($scopes | ForEach-Object { "az role assignment delete --assignee $principal --scope $_" })
}

try {
    $workspaceIds = @($LogWorkspaceIds | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ } | Select-Object -Unique)
    foreach ($id in $workspaceIds) {
        if ($id -notmatch '^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$') {
            throw "-LogWorkspaceIds: '$id' is not a workspace ID. Use the Workspace ID (a GUID) on the workspace's Overview page, not its name or resource ID."
        }
    }
    if ($workspaceIds.Count -gt 5) { throw "-LogWorkspaceIds: the tool reads at most five workspaces; got $($workspaceIds.Count)." }
    $arguments = @{}
    foreach ($key in $PSBoundParameters.Keys) { if ($key -ne 'LogWorkspaceIds') { $arguments[$key] = $PSBoundParameters[$key] } }
    Invoke-SreCaseDeployment -CaseDir $caseDir @arguments -Values @{ logWorkspaceIds = [string[]]$workspaceIds; skillCopies = $skillCopies } `
        -Hooks @{ Validate = $validate; BeforeGrantScript = $grantWorkspaces; AfterUpload = $afterUpload }
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    Remove-Item $skillCopies -Recurse -Force -ErrorAction SilentlyContinue
}
