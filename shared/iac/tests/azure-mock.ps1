#Requires -Version 7.0
# A simulated Azure for the tests of this folder: az, the REST calls, the questions and the waits, all in memory. No sign-in,
# no network and nothing created. The scripts run from a copy in the temporary folder, so they leave nothing in the repository.
#
#   . "$PSScriptRoot/azure-mock.ps1"    # it gives $copy (the copy), Reset-Azure and $Azure, the state that each test changes
$ErrorActionPreference = 'Stop'
$repository = $PSScriptRoot | Split-Path | Split-Path | Split-Path
$copy = Join-Path ([IO.Path]::GetTempPath()) "sre-agent-tests-$PID"
$tenant = '22222222-2222-2222-2222-222222222222'
$prod, $dev, $data = '11111111-1111-1111-1111-111111111111', '11111111-1111-1111-1111-111111111112', '11111111-1111-1111-1111-111111111113'
$graphApp = '00000003-0000-0000-c000-000000000000'

function Assert-True($Condition, [string] $Message) {
    if ($Condition) { return }
    if ($global:Shown) { Write-Host "---------- the screen of the last run`n$global:Shown`n----------" }
    throw "FAILED: $Message"
}

# What the deployment needs of each case, without its images, samples and tests.
function New-Copy {
    foreach ($folder in Get-ChildItem $repository -Directory | Where-Object { $_.Name -eq 'shared' -or (Test-Path (Join-Path $_.FullName 'iac/deploy.ps1')) }) {
        foreach ($file in Get-ChildItem $folder.FullName -Recurse -File) {
            $path = [IO.Path]::GetRelativePath($repository, $file.FullName)
            if ($path -match '[\\/](images|sample-run|sample-report|tests|docs|examples|evidence|operator|example-functions|__pycache__|private)[\\/]' -or $file.Name -eq 'sqlmi-tool-config.txt') { continue }
            $null = New-Item -ItemType Directory -Force (Split-Path (Join-Path $copy $path))
            Copy-Item $file.FullName (Join-Path $copy $path)
        }
    }
    Get-ChildItem $repository -File -Filter Install.ps1 | Copy-Item -Destination $copy
}

function New-Agent([string] $Name, [string] $Group, [string] $Subscription = $prod, [hashtable] $Tags = @{}, [string] $Location = 'swedencentral', [string[]] $Identities = @("$Name-id"), [string[]] $Hosts = @()) {
    # An SRE agent as Azure Resource Manager returns it.
    $assigned = [ordered]@{}
    foreach ($identity in $Identities) {
        $n = '{0:D4}' -f ($Azure.Identities.Count + 1)
        $id = "/subscriptions/$Subscription/resourceGroups/$Group/providers/Microsoft.ManagedIdentity/userAssignedIdentities/$identity"
        if (-not $Azure.Identities.Contains($id)) { $Azure.Identities[$id] = @{ clientId = "33333333-3333-3333-3333-33333333$n"; principalId = "44444444-4444-4444-4444-44444444$n"; name = $identity } }
        $assigned[$id] = $Azure.Identities[$id]
    }
    $id = "/subscriptions/$Subscription/resourceGroups/$Group/providers/Microsoft.App/agents/$Name"
    $Azure.Agents[$id] = @{
        id = $id; name = $Name; type = 'Microsoft.App/agents'; location = $Location; resourceGroup = $Group; tags = $Tags; identity = @{ userAssignedIdentities = $assigned }
        properties = @{ provisioningState = 'Succeeded'; agentEndpoint = "https://$Name.azuresre.invalid"; sandboxConfiguration = @{ egress = @{ mode = 'Limited'; allowedHosts = @('management.azure.com') + $Hosts } } }
    }
    $Azure.Groups["$Subscription/$Group"] = $true
    $id
}

function Reset-Azure {
    $global:Shown = ''
    $global:Azure = @{
        Log = [Collections.Generic.List[string]]::new()             # every call and every line of the screen, in order
        Deployments = [Collections.Generic.List[object]]::new()     # the parameters of each deployment of the agent
        Roles = [Collections.Generic.List[string]]::new()           # the roles and the Microsoft Graph permissions that were given
        Items = [ordered]@{}                                        # what is in the agents: address -> body
        Subscriptions = [ordered]@{ $prod = 'Contoso-Prod'; $dev = 'Contoso-Dev'; $data = 'Contoso-Data' }
        Current = $prod; SignedIn = $true; AgentApi = $true; CodeWorks = $true; CodeSees = @($prod, $dev, $data); FromCloudShell = $false; Coded = $false
        Agents = [ordered]@{}; Groups = [ordered]@{}; Identities = [ordered]@{}
        Unknown = @(); Off = @(); NoRoleIn = @(); GraphAdmin = $true; AgentStatus = 200; Bicep = $true; Fail = ''; Refusal = $null; Rule = $null
        Vaults = @('rsv-prod'); Workspace = $true; FunctionApps = @(); Components = @()
        Answers = [Collections.Generic.Queue[string]]::new(); Prompts = [Collections.Generic.List[string]]::new()
    }
}

function global:Write-Failure([string] $Text) {
    # A real program writes the text and ends with 1, so that it arrives as the errors of az do.
    $file = [IO.Path]::GetTempFileName()
    [IO.File]::WriteAllText($file, "$Text`n")
    if ($IsWindows) { & cmd /c "type `"$file`" 1>&2 & exit 1" } else { & sh -c "cat '$file' >&2; exit 1" }
    [IO.File]::Delete($file)
}

function global:Read-Host($Prompt) {
    $Azure.Prompts.Add("$Prompt")
    if (-not $Azure.Answers.Count) { throw "Unexpected question: $Prompt" }
    $answer = $Azure.Answers.Dequeue()
    Write-Host "${Prompt}: $answer"
    $answer
}

function global:Start-Sleep { param($Seconds) }

function global:az {
    $line = $args -join ' '
    $list = @($args)
    $after = { param($Name) $list[[array]::IndexOf($list, $Name) + 1] }
    $Azure.Log.Add("> az $line")
    $global:LASTEXITCODE = 0
    if ($Azure.Fail -and $line -match $Azure.Fail) { Write-Failure "ERROR: simulated failure of az $($args[0]) $($args[1])"; return }
    # Azure CLI keeps the entries of Cloud Shell that the account of the code cannot see.
    $ofCloudShell = { param($Id) $Azure.FromCloudShell -or ($Azure.Coded -and $Azure.CodeSees -notcontains $Id) }
    $row = {
        param($Id)
        $user = @{ name = 'maria@contoso.example'; type = 'user' }
        if (& $ofCloudShell $Id) { $user.cloudShellID = $true }
        @{ id = $Id; name = $Azure.Subscriptions[$Id]; tenantId = '22222222-2222-2222-2222-222222222222'; state = 'Enabled'; user = $user }
    }
    switch -Regex ($line) {
        '^(account|ad|resource|group|deployment|provider|role|identity|rest|aks) ' { if (-not $Azure.SignedIn) { Write-Failure "ERROR: Please run 'az login' to setup account."; return } }
        '^account show .*--query tenantId' { '22222222-2222-2222-2222-222222222222'; return }
        '^account show .*--query id' { $Azure.Current; return }
        '^account show' { (& $row $Azure.Current) + @{ environmentName = 'AzureCloud' } | ConvertTo-Json -Depth 5; return }
        '^account set' { $Azure.Current = & $after '--subscription'; return }
        '^account list ' {
            # Its list does not have the ones in $Azure.Unknown until it is read again.
            $rows = @($Azure.Subscriptions.Keys | Where-Object { $line -match '--refresh' -or $_ -notin $Azure.Unknown } | ForEach-Object { & $row $_ })
            $rows += (& $row '99999999-9999-9999-9999-999999999991'), (& $row '99999999-9999-9999-9999-999999999992')
            $rows[-2].name, $rows[-2].state = 'Disabled', 'Disabled'
            $rows[-1].name, $rows[-1].tenantId = 'Other tenant', '99999999-9999-9999-9999-999999999999'
            ConvertTo-Json -InputObject $rows -Depth 5; return
        }
        '^account get-access-token .*azuresre' { if ($Azure.AgentApi -and -not (& $ofCloudShell $Azure.Current)) { 'agent-token' } else { Write-Failure 'ERROR: Audience https://azuresre.ai is not a supported MSI token audience.' }; return }
        '^account get-access-token .*management\.azure' {
            $claims = @{ tid = '22222222-2222-2222-2222-222222222222'; oid = '55555555-5555-5555-5555-555555555555'; upn = 'maria@contoso.example'; idtyp = 'user' } | ConvertTo-Json -Compress
            'header.' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($claims)).TrimEnd('=').Replace('+', '-').Replace('/', '_') + '.signature'; return
        }
        '^account get-access-token' { 'other-token'; return }
        '^login' {
            if ($line -match 'use-device-code') {
                if (-not $Azure.CodeWorks) { Write-Failure 'ERROR: AADSTS53003: Access has been blocked by Conditional Access policies.'; return }
                $Azure.AgentApi, $Azure.FromCloudShell, $Azure.Coded = $true, $false, $true
                if ($Azure.CodeSees -notcontains $Azure.Current) { $Azure.Current = $Azure.CodeSees[0] }
            }
            $Azure.SignedIn = $true; return
        }
        '^ad signed-in-user' { @{ id = '55555555-5555-5555-5555-555555555555'; upn = 'maria@contoso.example' } | ConvertTo-Json; return }
        '^ad sp show .*00000003-0000-0000-c000-000000000000' { @{ id = 'graph'; appRoles = @(Get-GraphRole) } | ConvertTo-Json -Depth 5; return }
        '^ad sp show' {
            $identity = $Azure.Identities.Values | Where-Object clientId -eq (& $after '--id')
            if ($line -match '--query id') { $identity.principalId } else { @{ id = $identity.principalId; displayName = $identity.name } | ConvertTo-Json }; return
        }
        '^provider show .*locations' { '["Sweden Central","West Europe","East US 2"]'; return }
        '^provider show' { if ((& $after '-n') -in $Azure.Off) { 'NotRegistered' } else { 'Registered' }; return }
        '^provider register' { $name = & $after '-n'; $Azure.Off = @($Azure.Off | Where-Object { $_ -ne $name }); return }
        '^resource list .*vaults' { $s = & $after '--subscription'; ConvertTo-Json -InputObject @($Azure.Vaults | ForEach-Object { "/subscriptions/$s/resourceGroups/rg-backup/providers/Microsoft.RecoveryServices/vaults/$_" }); return }
        '^resource list .*Microsoft\.App/agents' { $s = & $after '--subscription'; ConvertTo-Json -InputObject @($Azure.Agents.Values | Where-Object { $_.id -like "/subscriptions/$s/*" }) -Depth 9; return }
        '^resource show .*customerId' { 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'; return }
        '^resource show' {
            $id = if ($line -match '--ids') { & $after '--ids' } else { "/subscriptions/$($Azure.Current)/resourceGroups/$(& $after '-g')/providers/Microsoft.App/agents/$(& $after '-n')" }
            $agent = $Azure.Agents[$id]
            if (-not $agent) { Write-Failure "ERROR: (ResourceNotFound) The Resource '$id' was not found."; return }
            if ($line -match '--query properties\.agentEndpoint') { $agent.properties.agentEndpoint }
            elseif ($line -match '--query identity\.userAssigned') { $agent.identity.userAssignedIdentities | ConvertTo-Json -Depth 5 }
            elseif ($line -match '--query \{hosts') { @{ hosts = $agent.properties.sandboxConfiguration.egress.allowedHosts; flags = $null } | ConvertTo-Json -Depth 5 }
            else { $agent | ConvertTo-Json -Depth 9 }; return
        }
        '^group exists' { ConvertTo-Json $Azure.Groups.Contains("$(& $after '--subscription')/$(& $after '-n')"); return }
        '^bicep version' { if ($Azure.Bicep) { 'Bicep CLI version 0.40.2' } else { Write-Failure 'ERROR: Bicep CLI not found.' }; return }
        '^bicep install' { $Azure.Bicep = $true; 'Installing Bicep CLI...'; return }
        '^deployment sub (what-if|validate|create)' {
            $sent = Get-Content -Raw ($args | Where-Object { "$_".StartsWith('@') }).Substring(1)
            if ($line -notmatch ' validate ') { $Azure.Log.Add("  $(Get-Shape ($sent | ConvertFrom-Json -AsHashtable).parameters)") }
            # Azure Policy refuses a request until it has what the rule wants.
            if ($Azure.Refusal -and $line -match $Azure.Refusal.When -and $sent -notmatch $Azure.Refusal.Until) { Write-Failure $Azure.Refusal.Text; return }
            if ($line -match ' validate ') { if ($Azure.Refusal) { Write-Failure $Azure.Refusal.Details }; return }
            if ($line -match ' what-if ') { 'Resource changes: 6 to create.'; return }
            $value = ($sent | ConvertFrom-Json -AsHashtable).parameters
            $Azure.Deployments.Add($value)
            $identity = if ($value.identityName) { $value.identityName.value } else { "$($value.agentName.value)-id" }
            $id = New-Agent $value.agentName.value $value.resourceGroupName.value $Azure.Current $value.tags.value $value.location.value @($identity) @($value.extraAllowedHosts.value)
            $given = @($Azure.Agents[$id].identity.userAssignedIdentities.Values)[0]
            @{ agentId = @{ value = $id }; agentEndpoint = @{ value = $Azure.Agents[$id].properties.agentEndpoint }; identityClientId = @{ value = $given.clientId }; identityPrincipalId = @{ value = $given.principalId } } | ConvertTo-Json -Depth 4; return
        }
        '^identity show' { $id = $Azure.Identities.Keys | Where-Object { $_ -like "*/$(& $after '-n')" } | Select-Object -First 1; $Azure.Identities[$id] | ConvertTo-Json; return }
        '^role assignment list .*-o json' { '[]'; return }
        '^role assignment list' { return }
        '^role assignment create' { $Azure.Roles.Add((Get-RoleText (& $after '--role') (& $after '--scope'))); return }
        '^aks list' { '[]'; return }
        '^rest .*Microsoft\.Insights/components' { $s = ($line -split '/subscriptions/')[1].Substring(0, 36); @{ value = @(@{ name = 'appi-shop'; properties = @{ WorkspaceResourceId = "/subscriptions/$s/resourceGroups/rg-shop/providers/Microsoft.OperationalInsights/workspaces/log-shop" } }) } | ConvertTo-Json -Depth 5; return }
        '^rest --method get .*appRoleAssignments' { '{"value":[]}'; return }
        '^rest --method post .*appRoleAssignments' {
            if (-not $Azure.GraphAdmin) { Write-Failure 'ERROR: Forbidden({"error":{"code":"Authorization_RequestDenied"}})'; return }
            $body = Get-Content -Raw (& $after '--body').Substring(1) | ConvertFrom-Json
            $Azure.Roles.Add("$($body.appRoleId) on Microsoft Graph"); return
        }
        default { throw "Unexpected call: az $line" }
    }
}

function global:Get-GraphRole { foreach ($name in 'Application.Read.All', 'User.Read.All', 'GroupMember.Read.All', 'AuditLog.Read.All') { @{ id = $name; value = $name; allowedMemberTypes = @('Application') } } }

function global:Get-RoleText([string] $Role, [string] $Scope) {
    $names = @{
        'acdd72a7-3385-48ef-bd42-f606fba81ae7' = 'Reader'; '72fafb9e-0641-4937-9268-a91bfd8191a3' = 'Cost Management Reader'; '43d0d8ad-25c7-4714-9337-8ba259a9fe05' = 'Monitoring Reader'
        '73c42c96-874c-492b-b04d-ab87d138a893' = 'Log Analytics Reader'; '4abbcc35-e782-43d8-92c5-2d3f1bd2253f' = 'Azure Kubernetes Service Cluster User Role'; '7f6c6a51-bcf8-42ba-9220-52d62157d7db' = 'Azure Kubernetes Service RBAC Reader'
    }
    "$(if ($names[$Role]) { $names[$Role] } else { $Role }) on $Scope"
}

function global:Get-Shape($Value, [switch] $Names) {
    # What is sent, with its keys in order: PowerShell does not keep the order of a hashtable. -Names: only the keys, because the
    # tools, prompts and texts of the cases change with each version.
    if ($Value -is [Collections.IDictionary]) { return '{' + (@($Value.Keys | Sort-Object | ForEach-Object { "$_$(if ($Names) { Get-Shape $Value[$_] -Names } else { ':' + (Get-Shape $Value[$_]) })" }) -join ',') + '}' }
    if ($Names) { return }
    if ($Value -is [array]) { return '[' + (@($Value | ForEach-Object { Get-Shape $_ }) -join ',') + ']' }
    ConvertTo-Json $Value -Compress
}

function global:Invoke-WebRequest {
    param($Uri, $Method = 'GET', $Headers, $Body, $ContentType, $TimeoutSec, [switch] $SkipHttpErrorCheck)
    $sent = if ($Body) { [Text.Encoding]::UTF8.GetString($Body) }
    $toAgent = $Uri -like 'https://*.azuresre.invalid/*'
    $Azure.Log.Add("> $Method $Uri$(if ($sent) { ' ' + $(Get-Shape ($sent | ConvertFrom-Json -AsHashtable) -Names:$toAgent) })")
    if ($Azure.Fail -and "$Method $Uri" -match $Azure.Fail) { return [pscustomobject]@{ StatusCode = 400; Content = '{"error":{"message":"simulated failure"}}'; Headers = @{} } }
    $path = ([uri] $Uri).AbsolutePath
    $status = 200
    $rows = { param($Items) ConvertTo-Json -InputObject @{ data = @($Items) } -Depth 6 }
    $content = switch -Regex ("$Method $Uri") {
        'https://management\.azure\.com' { if ($Headers.Authorization -notmatch '^Bearer header\.') { throw "Wrong token for $Uri" } }
        'azuresre\.invalid' { if ($Headers.Authorization -ne 'Bearer agent-token') { throw "Wrong token for $Uri" }; if ($Azure.AgentStatus -ne 200) { $status = $Azure.AgentStatus; '{}'; break } }
        'Microsoft\.ResourceGraph' {
            $query = ($sent | ConvertFrom-Json).query
            if ($query -match 'arcMachines') { & $rows @($Azure.Subscriptions.Keys | ForEach-Object { @{ subscriptionId = $_; name = $Azure.Subscriptions[$_]; resources = 3; arcMachines = 1 } }) }
            elseif ($query -match "microsoft\.app/agents") { & $rows @($Azure.Agents.Values | ForEach-Object { @{ id = $_.id; name = $_.name; subscriptionId = ($_.id -split '/')[2]; resourceGroup = $_.resourceGroup; location = $_.location; tags = $_.tags } }) }
            elseif ($query -match 'functionapp') { & $rows $Azure.FunctionApps }
            elseif ($query -match 'microsoft\.insights/components') { & $rows $Azure.Components }
            elseif ($query -match 'distinct rule' -and $Azure.Workspace) { & $rows @(@{ rule = "/subscriptions/11111111-1111-1111-1111-111111111111/resourcegroups/rg-monitor/providers/microsoft.insights/datacollectionrules/dcr-vm" }) }
            elseif ($query -match 'workspaceResourceId' -and $Azure.Workspace) { & $rows @(@{ workspaceResourceId = '/subscriptions/99999999-9999-9999-9999-999999999993/resourcegroups/rg-monitor/providers/microsoft.operationalinsights/workspaces/log-vm'; workspaceId = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'; machines = 4 }) }
            else { & $rows @() }
            break
        }
        '/datacollectionrules/' { '{"properties":{"destinations":{"logAnalytics":[{"workspaceResourceId":"/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-monitor/providers/Microsoft.OperationalInsights/workspaces/log-vm"}]}}}'; break }
        '^GET .*Microsoft\.OperationalInsights/workspaces/[^/]+\?' { "{`"id`":`"$path`",`"name`":`"log-vm`",`"properties`":{`"customerId`":`"bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb`"}}"; break }
        'management\.azure\.com/subscriptions\?' {
            # The account that is signed in now: after a code, the one of the code.
            & { ConvertTo-Json -InputObject @{ value = @($Azure.Subscriptions.Keys | Where-Object { -not $Azure.Coded -or $Azure.CodeSees -contains $_ } | ForEach-Object { @{ subscriptionId = $_; displayName = $Azure.Subscriptions[$_]; state = 'Enabled' } }) } -Depth 4 }; break
        }
        '/subscriptions/([0-9a-f-]{36})/providers/Microsoft\.Authorization/permissions' {
            $actions = if ($Matches[1] -in $Azure.NoRoleIn) { @{ actions = @('*'); notActions = @('Microsoft.Authorization/*/Write') } } else { @{ actions = @('*'); notActions = @() } }
            @{ value = @($actions) } | ConvertTo-Json -Depth 5; break
        }
        '^GET .*/policy(Definitions|Assignments)/' { if ($Azure.Rule) { $Azure.Rule[$Matches[1]] } else { $status = 403; '{}' }; break }
        '^GET .*roleAssignments' { '{"value":[]}'; break }
        '^PUT .*management.*roleAssignments' {
            $scope = ($path -split '/providers/Microsoft.Authorization/')[0]
            if (($scope -split '/')[2] -in $Azure.NoRoleIn) { $status = 403; '{"error":{"message":"No permission."}}'; break }
            $Azure.Roles.Add((Get-RoleText ((($sent | ConvertFrom-Json).properties.roleDefinitionId -split '/')[-1]) $scope)); $status = 201; '{}'; break
        }
        'graph\.microsoft\.com.*appId=' { @{ id = 'graph'; appRoles = @(Get-GraphRole) } | ConvertTo-Json -Depth 5; break }
        '^GET .*graph\.microsoft\.com.*appRoleAssignments' { '{"value":[]}'; break }
        '^POST .*graph\.microsoft\.com.*appRoleAssignments' { if ($Azure.GraphAdmin) { $Azure.Roles.Add("$(($sent | ConvertFrom-Json).appRoleId) on Microsoft Graph"); $status = 201 } else { $status = 403 }; '{}'; break }
        '^GET .*graph\.microsoft\.com' { '{"id":"x"}'; break }
        'api\.loganalytics' { $status = 403; '{}'; break }
        '/sites/[^/]+/functions\?' { '{"value":[{"name":"app/Orders","properties":{"name":"Orders"}}]}'; break }
        '/sites/[^/]+\?' { "{`"id`":`"$path`",`"name`":`"$(($path -split '/')[-1])`",`"kind`":`"functionapp`",`"properties`":{`"state`":`"Running`"}}"; break }
        '^GET .*/components/[^/]+\?' { "{`"id`":`"$path`",`"name`":`"$(($path -split '/')[-1])`",`"location`":`"swedencentral`"}"; break }
        '^GET .*/subscriptions/.*/Microsoft\.App/agents/[^/]+\?' { if ($Azure.Agents[$path]) { $Azure.Agents[$path] | ConvertTo-Json -Depth 9 } else { $status = 404; '{}' }; break }
        '^PUT .*azuresre\.invalid' { $Azure.Items[$Uri] = $sent; $sent; break }
        '^GET .*/api/v1/scheduledtasks' { ConvertTo-Json -InputObject @($Azure.Items.Keys | Where-Object { $_ -like "$(($Uri -split '/api/')[0])/*/scheduledtasks/*" } | ForEach-Object { ($Azure.Items[$_] | ConvertFrom-Json).properties }) -Depth 6; break }
        '^GET .*azuresre\.invalid' { if ($Azure.Items.Contains($Uri)) { $Azure.Items[$Uri] } else { $status = 404; '{}' }; break }
        default { throw "Unexpected call: $Method $Uri" }
    }
    [pscustomobject]@{ StatusCode = $status; Content = "$content"; Headers = @{} }
}

function Remove-Azure {
    Remove-Item $copy -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item function:az, function:Invoke-WebRequest, function:Read-Host, function:Start-Sleep, function:Write-Failure, function:Get-GraphRole, function:Get-RoleText, function:Get-Shape -ErrorAction SilentlyContinue
    Remove-Variable Azure, Shown -Scope Global -ErrorAction SilentlyContinue
    $env:ACC_CLOUD = $cloudShellBefore
}

$cloudShellBefore = $env:ACC_CLOUD
$env:ACC_CLOUD = $null
New-Copy
Reset-Azure
