#Requires -Version 7.0
<#
.SYNOPSIS
    Deploys case 10 (operations incidents, anomalies and recommended actions digest) with one command: the Azure SRE
    Agent, Reader for its identity on the subscription and Log Analytics Reader on the workspaces the tool reads, and
    the case's tool, skill, subagent and monthly task.

.DESCRIPTION
    Runs the shared engine in ../../shared/iac (see its README for every parameter). The case itself is described in
    iac/case.json. The tool reads up to ten Log Analytics workspaces (APPROVED_LOG_WORKSPACES): the ones in
    -WorkspaceIds, or the workspaces where the data collection rules of the subscription's virtual machines and Azure
    Arc-enabled servers send their data. Without a workspace, the digest reports its Log Analytics source as not
    configured. -WhatIf shows the plan and changes nothing.

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral -WhatIf

.EXAMPLE
    ./iac/deploy.ps1 -Location swedencentral

.EXAMPLE
    # Only these workspaces (full resource IDs, separated by commas).
    ./iac/deploy.ps1 -Location swedencentral -WorkspaceIds /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.OperationalInsights/workspaces/<name>

.EXAMPLE
    # Add the case to an agent you already have.
    ./iac/deploy.ps1 -Location swedencentral -ExistingAgentId /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.App/agents/<name>
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $Location,
    [string] $ResourceGroup,
    [string] $AgentName,
    [string[]] $SubscriptionIds,
    [string[]] $WorkspaceIds,
    [string] $ExistingAgentId,
    [string] $IdentityClientId,
    [string] $ModelProvider = 'OpenAI',
    [switch] $SkipGrant,
    [switch] $SkipScheduledTask,
    [switch] $WhatIf
)

Import-Module (Join-Path $PSScriptRoot '../../shared/iac/SreAgentCase.psm1') -Force

$arm = 'https://management.azure.com'
$workspacesBlock = '(?ms)^APPROVED_LOG_WORKSPACES[ \t]*=[ \t]*\[(?:[ \t]*\]|[ \t]*\r?$.*?^\])'
$logAnalyticsReader = '73c42c96-874c-492b-b04d-ab87d138a893'

$hooks = @{
    # APPROVED_LOG_WORKSPACES: name, customer ID and resource group of up to ten Log Analytics workspaces.
    Validate          = {
        param($context)
        $file = Join-Path $context.CaseDir @($context.Case.tools)[0].file
        if ([regex]::Matches((Get-Content $file -Raw), $workspacesBlock).Count -ne 1) { throw "APPROVED_LOG_WORKSPACES must be assigned once in $(Split-Path $file -Leaf)." }
        $token = Get-SreToken $arm
        if (-not $token) { throw 'Could not get a token for Azure Resource Manager. Run az login again.' }
        $requested = @($context.Vars.requestedWorkspaceIds | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
        $explicit = [bool]$requested
        if (-not $explicit) {
            $query = "insightsresources | where type =~ 'microsoft.insights/datacollectionruleassociations' " +
                "| where id has '/providers/microsoft.compute/virtualmachines/' or id has '/providers/microsoft.hybridcompute/machines/' " +
                "| extend rule = tolower(tostring(properties.dataCollectionRuleId)) | where isnotempty(rule) | distinct rule"
            $rules = Invoke-SreRest POST "$arm/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01" $token @{
                subscriptions = @($context.Vars.subscriptionId); query = $query; options = @{ resultFormat = 'objectArray' }
            }
            if ($rules.Status -ne 200) { throw "Could not read the data collection rules of the subscription's machines (HTTP $($rules.Status)). Pass -WorkspaceIds." }
            $requested = foreach ($rule in @($rules.Data.data | ForEach-Object { $_.rule } | Where-Object { $_ })) {
                $dcr = Invoke-SreRest GET "$arm$($rule)?api-version=2022-06-01" $token
                if ($dcr.Status -eq 200) { @($dcr.Data.properties.destinations.logAnalytics | ForEach-Object { $_.workspaceResourceId }) }
                else { Write-SreNote "Could not read the data collection rule $rule (HTTP $($dcr.Status))." }
            }
        }
        $workspaces = @()
        foreach ($id in @($requested | Where-Object { $_ } | Sort-Object -Unique)) {
            $ws = Invoke-SreRest GET "$arm$($id)?api-version=2023-09-01" $token
            $group = ("$($ws.Data.id)" -split '/')[4]
            $problem = if ($ws.Status -ne 200) { "could not be read (HTTP $($ws.Status))" }
            elseif ($group -notmatch '^[A-Za-z0-9_.()-]{1,90}$' -or "$($ws.Data.name)" -notmatch '^[A-Za-z0-9_.-]{1,128}$') { 'has a name or resource group the tool does not accept' }
            elseif ("$($ws.Data.properties.customerId)" -notmatch '^[0-9a-fA-F-]{36}$') { 'has no workspace ID' }
            if ($problem) {
                if ($explicit) { throw "-WorkspaceIds: $id $problem." }
                Write-SreNote "Workspace $id $problem; skipped."
                continue
            }
            $workspaces += [pscustomobject]@{ Id = $ws.Data.id; Name = $ws.Data.name; ResourceGroup = $group; CustomerId = "$($ws.Data.properties.customerId)".ToLowerInvariant() }
        }
        if ($workspaces.Count -gt 10) { throw "$($workspaces.Count) Log Analytics workspaces, and the tool reads ten at most. Pass -WorkspaceIds with the workspaces to read." }
        $context.Vars.workspaces = $workspaces
        if ($workspaces) { Write-SreOk ('Log Analytics workspaces the tool reads, with Log Analytics Reader for the identity: ' + (($workspaces | ForEach-Object { $_.Name }) -join ', ')) }
        else { Write-SreNote 'No Log Analytics workspace receives data from the machines of the subscription; the digest reports that source as not configured. Pass -WorkspaceIds to read one.' }
    }
    ConfigureCode     = {
        param($context, $toolName, $code)
        $entries = foreach ($ws in @($context.Vars.workspaces)) {
            "    {`n        `"name`": `"$($ws.Name)`",`n        `"customer_id`": `"$($ws.CustomerId)`",`n        `"resource_group`": `"$($ws.ResourceGroup)`",`n    },"
        }
        $literal = if ($entries) { "APPROVED_LOG_WORKSPACES = [`n" + ($entries -join "`n") + "`n]" } else { 'APPROVED_LOG_WORKSPACES = []' }
        $block = [regex]::Match($code, $workspacesBlock)
        $code.Substring(0, $block.Index) + $literal + $code.Substring($block.Index + $block.Length)
    }
    # Log Analytics Reader on each workspace, as in the README's prerequisites.
    BeforeGrantScript = {
        param($context)
        $principal = $context.Vars.identityPrincipalId
        $token = Get-SreToken $arm
        $filter = [uri]::EscapeDataString("principalId eq '$principal'")
        foreach ($ws in @($context.Vars.workspaces)) {
            $list = Invoke-SreRest GET "$arm$($ws.Id)/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&`$filter=$filter" $token
            if (@($list.Data.value | Where-Object { $_.properties.roleDefinitionId -like "*/$logAnalyticsReader" }).Count) {
                Write-SreOk "Log Analytics Reader on workspace $($ws.Name) (already assigned)"
                continue
            }
            $body = @{ properties = @{
                    roleDefinitionId = "$($ws.Id)/providers/Microsoft.Authorization/roleDefinitions/$logAnalyticsReader"
                    principalId      = $principal
                    principalType    = 'ServicePrincipal'
                }
            }
            for ($attempt = 1; $attempt -le 12; $attempt++) {
                $r = Invoke-SreRest PUT "$arm$($ws.Id)/providers/Microsoft.Authorization/roleAssignments/$([guid]::NewGuid())?api-version=2022-04-01" $token $body
                if ($r.Status -in 200, 201, 409 -or $r.Text -notmatch 'PrincipalNotFound') { break }
                Start-Sleep -Seconds 10
            }
            if ($r.Status -in 200, 201, 409) { Write-SreOk "Log Analytics Reader on workspace $($ws.Name)" }
            else { Write-SreNote "Could not assign Log Analytics Reader on workspace $($ws.Name): HTTP $($r.Status) $($r.Data.error.message)" }
        }
    }
    AfterUpload       = {
        param($context)
        $principal = $context.Vars.identityPrincipalId
        $workspaces = @($context.Vars.workspaces)
        if ($workspaces -and $context.Vars.skipGrant) {
            Write-SreNote 'Log Analytics Reader on the workspaces is not assigned (-SkipGrant). Someone with the rights runs:'
            foreach ($ws in $workspaces) { Write-SreLine "az role assignment create --assignee-object-id $principal --assignee-principal-type ServicePrincipal --role `"Log Analytics Reader`" --scope $($ws.Id)" }
        }
        $context.Case.removeNotes = @($context.Case.removeNotes) + @($workspaces | ForEach-Object { "az role assignment delete --assignee $principal --role `"Log Analytics Reader`" --scope $($_.Id)" }) | Where-Object { $_ }
    }
}

$engine = @{}
foreach ($key in $PSBoundParameters.Keys) { if ($key -ne 'WorkspaceIds') { $engine[$key] = $PSBoundParameters[$key] } }
try {
    Invoke-SreCaseDeployment -CaseDir (Split-Path $PSScriptRoot -Parent) @engine -Hooks $hooks -Values @{
        requestedWorkspaceIds = @($WorkspaceIds | Where-Object { $_ }); skipGrant = [bool]$SkipGrant
    }
} catch {
    Write-Host "   XX  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
