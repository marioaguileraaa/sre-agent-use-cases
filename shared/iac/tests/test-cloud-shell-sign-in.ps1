#Requires -Version 7.0
# Offline check of the sign-in that every iac/deploy.ps1 needs before it creates anything. The sign-in that comes with
# Azure Cloud Shell has no access to the agent API, so there the scripts ask for one more, with a code. The real scripts
# run with az and the REST calls replaced in memory: no sign-in, no network, nothing created.
#
#   pwsh -NoProfile -File shared/iac/tests/test-cloud-shell-sign-in.ps1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot | Split-Path | Split-Path | Split-Path
$subscription = '11111111-1111-1111-1111-111111111111'
$tenant = '22222222-2222-2222-2222-222222222222'
$group = "/subscriptions/$subscription/resourceGroups/rg-demo/providers"
$noToken = 'Could not get a token for the agent API. Run az login again.'

function Assert-True([bool] $Condition, [string] $Message) { if (-not $Condition) { throw "FAILED: $Message" } }

function global:az {
    $line = $args -join ' '
    $Sim.Calls.Add("az $line")
    $global:LASTEXITCODE = 0
    switch -Regex ($line) {
        '^account show' { $Sim.Account | ConvertTo-Json -Compress; break }
        '^account get-access-token .*azuresre' { if ($Sim.AgentApi) { 'agent-token' } else { $global:LASTEXITCODE = 1 }; break }
        '^account get-access-token .*fabric' { if ($Sim.AgentApi) { 'fabric-token' } else { $global:LASTEXITCODE = 1 }; break }
        '^account get-access-token .*management\.azure' { $Sim.ArmToken; break }
        '^account get-access-token' { 'token'; break }
        '^login ' {
            if ($Sim.Login -eq 'Blocked') { $global:LASTEXITCODE = 1; break }
            $Sim.CloudShellAccount = $Sim.Account
            $Sim.UserId = 'after-the-sign-in'
            $Sim.Account = @{ id = '99999999-9999-9999-9999-999999999999'; name = 'Another'; tenantId = $Sim.Account.tenantId; user = @{ name = 'user@example.com'; type = 'user' } }
            break
        }
        '^account set' {
            # az keeps the Cloud Shell entry of a subscription that the new account cannot see, and selects it.
            if ($Sim.Login -eq 'NoAccess') { $Sim.Account = $Sim.CloudShellAccount; break }
            $Sim.Account = @{ id = $args[3]; name = 'Contoso'; tenantId = $Sim.Account.tenantId; user = @{ name = 'user@example.com'; type = 'user' } }
            $Sim.AgentApi = $Sim.Login -eq 'Works'
            break
        }
        '^ad signed-in-user' {
            if (-not $Sim.GraphDown) { @{ id = $Sim.UserId; upn = 'user@example.com' } | ConvertTo-Json -Compress; break }
            Write-Error 'Continuous access evaluation resulted in challenge with result: InteractionRequired and code: TokenCreatedWithOutdatedPolicies' -ErrorAction Continue
            $global:LASTEXITCODE = 1
            break
        }
        '^provider show .*locations' { '["Sweden Central"]'; break }
        '^provider show' { 'NotRegistered'; break }
        '^provider register' { break }
        '^resource list .*vaults' { "[`"$($Sim.Group)/Microsoft.RecoveryServices/vaults/rsv-demo`"]"; break }
        '^resource show' { $global:LASTEXITCODE = 3; break }
        '^rest .*usages' { '{"value":[{"name":{"value":"CapacityQuota"},"limit":8,"currentValue":0}]}'; break }
        '^deployment sub what-if' { break }
        '^deployment sub create' {
            $file = ($args | Where-Object { "$_".StartsWith('@') }).Substring(1)
            $Sim.Deployer = (Get-Content $file -Raw | ConvertFrom-Json).parameters.deployerObjectId.value
            if (-not $Sim.Deploys) { $global:LASTEXITCODE = 1; break }
            @{
                agentId = @{ value = "$($Sim.Group)/Microsoft.App/agents/sre-demo" }; agentEndpoint = @{ value = 'https://agent.invalid' }
                identityClientId = @{ value = 'client-id' }; identityPrincipalId = @{ value = 'principal-id' }
            } | ConvertTo-Json -Compress
            break
        }
        default { throw "Unexpected call: az $line" }
    }
}

function global:Invoke-WebRequest {
    param($Uri, $Method = 'GET', $Headers, $Body, $ContentType, $TimeoutSec, [switch] $SkipHttpErrorCheck)
    $Sim.Calls.Add("$Method $Uri")
    $sent = if ($Body) { [Text.Encoding]::UTF8.GetString($Body) }
    $path = ([uri]$Uri).AbsolutePath
    $status = 200
    $content = switch -Regex ("$Method $Uri") {
        'Microsoft\.ResourceGraph' {
            # Case 03 discovers subscriptions; the other queries find nothing.
            if ($sent -match 'arcMachines') { "{`"data`":[{`"subscriptionId`":`"$($Sim.Account.id)`",`"name`":`"Contoso`",`"resources`":3,`"arcMachines`":1}]}" } else { '{"data":[]}' }
            break
        }
        'api\.fabric\.microsoft\.com' { if ($Headers.Authorization -ne 'Bearer fabric-token') { $status = 401 }; '{}'; break }
        'api\.loganalytics' { $status = 403; '{}'; break }
        '/sites/app/functions\?' { '{"value":[{"name":"app/Orders","properties":{"name":"Orders"}}]}'; break }
        '/sites/app\?' { "{`"id`":`"$path`",`"name`":`"app`",`"kind`":`"functionapp`",`"properties`":{`"state`":`"Running`"}}"; break }
        '/components/' { "{`"id`":`"$path`",`"name`":`"insights`",`"location`":`"swedencentral`"}"; break }
        '^GET .*roleAssignments' { '{"value":[]}'; break }
        '^PUT .*roleAssignments' { $status = 201; '{}'; break }
        '^PUT https://agent\.invalid' { if ($Sim.NoPlatformTools -and $sent -match 'SaveReport"') { $status = 400; '{}' } else { $Sim.Saved[$path] = $sent; $sent }; break }
        '^GET https://agent\.invalid/api/v1/scheduledtasks' { '[]'; break }
        '^GET https://agent\.invalid' { $Sim.Saved[$path]; break }
        default { throw "Unexpected call: $Method $Uri" }
    }
    [pscustomobject]@{ StatusCode = $status; Content = $content; Headers = @{} }
}

# Runs one iac/deploy.ps1. -Login says how the sign-in with a code ends: Works, Blocked, NoAccess (an account that cannot
# see the subscription) or NoToken. -Deploys lets the deployment finish; without it, it fails when it is reached.
# -GraphDown: Microsoft Graph refuses az, and -Claims are the ones of the token of Azure Resource Manager.
function Invoke-Deployment([string] $Script, [hashtable] $With = @{}, [string] $Login = 'Works', [switch] $CloudShell, [switch] $AgentApi, [switch] $Deploys, [switch] $NoPlatformTools, [switch] $GraphDown, [hashtable] $Claims) {
    $global:Sim = @{
        Calls = [Collections.Generic.List[string]]::new(); Saved = @{}; Group = $group; UserId = 'before-the-sign-in'
        Login = $Login; AgentApi = [bool]$AgentApi; Deploys = [bool]$Deploys; NoPlatformTools = [bool]$NoPlatformTools
        GraphDown = [bool]$GraphDown; ArmToken = 'token'
        Account = @{ id = $subscription; name = 'Contoso'; tenantId = $tenant; user = @{ name = 'user@example.com'; type = 'user' } }
    }
    if ($CloudShell -and -not $AgentApi) { $Sim.Account.user.cloudShellID = $true }
    if ($Claims) { $Sim.ArmToken = 'header.' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($Claims | ConvertTo-Json -Compress))).TrimEnd('=').Replace('+', '-').Replace('/', '_') + '.signature' }
    $env:ACC_CLOUD = if ($CloudShell) { 'PROD' }
    $output = & $Script -Location swedencentral @With *>&1 | Out-String -Width 300
    $calls = $Sim.Calls
    [pscustomobject]@{
        Exit = $LASTEXITCODE; Output = $output; Calls = $calls; Logins = @($calls | Where-Object { $_ -like 'az login*' })
        SignIn = $calls.FindIndex({ param($c) $c -like 'az login*' })
        # The first call that changes Azure, Microsoft Entra ID or the agent.
        Change = $calls.FindIndex({ param($c) $c -match '^(PUT|PATCH|DELETE) |^az (provider register|deployment sub create|role assignment create)' })
        Create = $calls.FindIndex({ param($c) $c -like 'az deployment sub create*' })
    }
}

$before = $env:ACC_CLOUD
try {
    Assert-True ((Get-Command az).CommandType -eq 'Function') 'az must be the one of this test'
    $scripts = @(Get-ChildItem $root -Recurse -Filter deploy.ps1 | Where-Object { $_.Directory.Name -eq 'iac' } | Sort-Object FullName)
    Assert-True ($scripts.Count -ge 17) "only $($scripts.Count) iac/deploy.ps1 scripts found"
    foreach ($script in $scripts) {
        $case = $script.Directory.Parent.Name
        $with = if ($case -like '16-*') { @{ AppInsightsId = "$group/Microsoft.Insights/components/insights"; FunctionAppId = "$group/Microsoft.Web/sites/app" } } else { @{} }

        $run = Invoke-Deployment $script $with -CloudShell
        Assert-True (($run.Logins -join '|') -eq "az login --use-device-code --tenant $tenant --only-show-errors") "${case}: Cloud Shell must ask for one sign-in with a code. $($run.Output)"
        Assert-True ($run.Output -match 'Sign in once more') "${case}: the sign-in must be explained"
        Assert-True ($run.Create -ge 0) "${case}: it must go on after the sign-in. $($run.Output)"
        Assert-True ($run.Change -gt $run.SignIn) "${case}: '$($run.Calls[$run.Change])' came before the sign-in"
        Assert-True ($Sim.Account.id -eq $subscription) "${case}: it must go on with the subscription that was selected"
        Assert-True ($Sim.Deployer -eq 'after-the-sign-in') "${case}: the agent must be given to the account that signed in"

        $run = Invoke-Deployment $script $with
        Assert-True ($run.Exit -eq 1 -and $run.Output.Contains($noToken)) "${case}: without access to the agent API it must stop with the usual message. $($run.Output)"
        Assert-True ($run.Change -lt 0 -and -not $run.Logins) "${case}: outside Cloud Shell it must stop before it changes anything, and not sign in"

        $run = Invoke-Deployment $script ($with + @{ WhatIf = $true }) -CloudShell
        Assert-True ($run.Exit -eq 0 -and $run.Calls -match 'deployment sub what-if') "${case}: -WhatIf must show the plan in Cloud Shell. $($run.Output)"
        Assert-True ($run.Change -lt 0 -and -not ($run.Calls -match '^az login|azuresre')) "${case}: -WhatIf must not ask for anything"
    }

    # One case of the shared engine and one with its own script.
    foreach ($case in '05-service-health-events-review', '08-databricks-dependency-configuration-review') {
        $script = Join-Path $root "$case/iac/deploy.ps1"
        foreach ($end in @{ Login = 'Blocked'; Says = 'PowerShell 7 on your computer, after az login' }, @{ Login = 'NoAccess'; Says = "has no access to subscription 'Contoso'" }, @{ Login = 'NoToken'; Says = $noToken }) {
            $run = Invoke-Deployment $script -CloudShell -Login $end.Login
            Assert-True ($run.Exit -eq 1 -and $run.Output.Contains($end.Says) -and $run.Change -lt 0) "${case}: sign-in '$($end.Login)' must stop before it changes anything. $($run.Output)"
        }
        $run = Invoke-Deployment $script -CloudShell -AgentApi
        Assert-True (-not $run.Logins -and $run.Create -ge 0) "${case}: a Cloud Shell session that already has access must not sign in again"
    }

    # Without Microsoft Graph, the user comes from the Azure token: the engine and the two cases with their own script.
    $user = @{ iss = 'https://sts.windows.net/home/'; tid = $tenant; oid = '44444444-4444-4444-4444-444444444444'; unique_name = 'somebody@example.com'; scp = 'user_impersonation'; idtyp = 'user' }
    foreach ($case in '05-service-health-events-review', '08-databricks-dependency-configuration-review', '11-fabric-finops-chargeback') {
        $script = Join-Path $root "$case/iac/deploy.ps1"
        foreach ($claims in $user, (@{} + $user + @{ upn = 'somebody@example.com' })) {
            $run = Invoke-Deployment $script -AgentApi -GraphDown -Claims $claims
            Assert-True ($run.Create -ge 0 -and $Sim.Deployer -eq $user.oid -and $run.Output -match 'user somebody@example\.com') "${case}: without Microsoft Graph it must go on with the user of the Azure token. $($run.Output)"
            Assert-True ($run.Output -match 'Microsoft Graph did not answer' -and -not $run.Output.Contains($Sim.ArmToken.Split('.')[1])) "${case}: it must say where the user comes from, and never show the token"
        }
        foreach ($wrong in @{ idtyp = 'app'; scp = '' }, @{ idtyp = ''; scp = '' }, @{ tid = 'another' }, @{ oid = 'not-an-id' }, $null) {
            $claims = if ($wrong) { $copy = @{} + $user; $wrong.Keys | ForEach-Object { $copy[$_] = $wrong[$_] }; $copy }
            $run = Invoke-Deployment $script -AgentApi -GraphDown -Claims $claims
            Assert-True ($run.Exit -eq 1 -and $run.Change -lt 0 -and $run.Output -match 'Could not read your user in Microsoft Entra ID') "${case}: the token of an application, of another tenant or unreadable must stop it: $($wrong | ConvertTo-Json -Compress). $($run.Output)"
        }
    }
    $run = Invoke-Deployment $script -AgentApi -GraphDown -Claims (@{} + $user + @{ idp = 'https://sts.windows.net/another/' })
    Assert-True ($run.Exit -eq 1 -and $run.Change -lt 0 -and $run.Output -match 'You are a guest in this tenant') "case 11 must still refuse a guest. $($run.Output)"

    $run = Invoke-Deployment (Join-Path $root '05-service-health-events-review/iac/deploy.ps1') -CloudShell -Deploys
    Assert-True ($run.Logins.Count -eq 1 -and $run.Output -match 'Done in') "the whole deployment must finish with one sign-in. $($run.Output)"
    Assert-True (-not ($run.Output -match 'failed|not readable') -and @($Sim.Saved.Keys -match '/tools/|/skills/|/agents/|/scheduledtasks/').Count -ge 4) 'the tool, skill, subagent and task must reach the agent'

    # Cases 15 (shared engine) and 11 (its own script) ask for built-in tools of the platform. An agent that does not have
    # them still gets the rest of the case.
    foreach ($case in @(
            @{ Name = '15-azure-finops-monthly-review'; Tool = 'generate-azure-finops-review'; Seconds = 600; With = @{ SkipGrant = $true } },
            @{ Name = '11-fabric-finops-chargeback'; Tool = 'generate-fabric-chargeback-report'; Seconds = 300; With = @{ SkipFabric = $true; SkipCapacity = $true; CapacitySubscriptionIds = '33333333-3333-3333-3333-333333333333' } })) {
        foreach ($missing in $false, $true) {
            $run = Invoke-Deployment (Join-Path $root "$($case.Name)/iac/deploy.ps1") $case.With -AgentApi -Deploys -NoPlatformTools:$missing
            $saved = @{}
            foreach ($item in $Sim.Saved.GetEnumerator()) { $saved[($item.Key -split '/')[-2]] = ($item.Value | ConvertFrom-Json).properties }
            Assert-True ($run.Output -match 'Done in' -and $saved.agents.tools -contains $case.Tool -and ($saved.agents.tools -contains 'SaveReport') -ne $missing) "$($case.Name): platform tools, missing=${missing}: $($saved.agents.tools -join ', '). $($run.Output)"
            Assert-True (($run.Output -match 'saved without the platform tools') -eq $missing) "$($case.Name): it must say when the agent does not have them"
            Assert-True ($saved.tools.timeoutSeconds -eq $case.Seconds -and ($saved.tools.parameters | Where-Object name -EQ 'limit').type -eq 'int' -and $saved.tools.functionCode -match '(?m)^\s*MANAGED_IDENTITY_CLIENT_ID = "client-id"') "$($case.Name): the tool needs its inputs, its time and the client ID of the agent"
            foreach ($text in $saved.tools.description, $saved.skills.description, $saved.agents.handoffDescription, $saved.agents.instructions, $saved.scheduledtasks.description, $saved.scheduledtasks.agentPrompt) {
                Assert-True ("$text".Length -gt 80) "$($case.Name): a text is missing or too short: '$text'"
            }
        }
    }
    Assert-True ($run.Output -match '-SubscriptionId 11111111-1111-1111-1111-111111111111,33333333-3333-3333-3333-333333333333 ') "case 11 must print the grant command with every subscription. $($run.Output)"
    $run = Invoke-Deployment (Join-Path $root '11-fabric-finops-chargeback/iac/deploy.ps1') @{ CapacitySubscriptionIds = 'my-subscription' } -AgentApi
    Assert-True ($run.Exit -eq 1 -and $run.Change -lt 0 -and $run.Output -match 'takes subscription IDs') "case 11 must refuse a name instead of an ID. $($run.Output)"

    # Case 15 answers at once in a new agent and gets Reader without Microsoft Graph; the others say how long to wait.
    $run = Invoke-Deployment (Join-Path $root '15-azure-finops-monthly-review/iac/deploy.ps1') -AgentApi -Deploys -GraphDown -Claims $user
    Assert-True (($run.Calls -match "^PUT .*/subscriptions/$subscription/providers/Microsoft\.Authorization/roleAssignments/") -and -not ($run.Calls -match '^(GET|POST|PUT) https://graph|^az (ad sp|role) ')) "case 15 must assign Reader without Microsoft Graph. $($run.Calls -join ' | ')"
    Assert-True ($run.Output -notmatch 'not complete|wait about|wait 5' -and $run.Output -match 'pick finops-reviewer and ask') "case 15 must not ask to wait. $($run.Output)"
    $run = Invoke-Deployment (Join-Path $root '05-service-health-events-review/iac/deploy.ps1') -AgentApi -Deploys
    Assert-True ($run.Output -match 'wait about 15 minutes') "case 05 needs the Python packages of the agent. $($run.Output)"

    # What the guides and the site say about it.
    $pages = @($scripts | ForEach-Object { Join-Path $_.Directory.Parent.FullName 'README.md' }) + @('README.md', 'site/app.js' | ForEach-Object { Join-Path $root $_ })
    foreach ($page in $pages) {
        $text = (Get-Content $page -Raw) -replace '\s+', ' '
        Assert-True ($text.Contains('sign in once more with a code') -and $text -match 'block') "$page must say that Cloud Shell takes one more sign-in, which some organizations block"
    }

    # Cloud Shell is Linux: python, az and kubectl do not find a path written with backslashes.
    $files = Get-ChildItem $root -Recurse -File -Include *.ps1, *.psm1, *.md | Where-Object FullName -NotMatch '[\\/]kit-aks-databricks-es[\\/]'
    $paths = @($files | Select-String -Pattern '(^|[\s`(&])(python3?|py|az|kubectl) (?!-c )[^`#]*?[\w.]\\[\w.]', '\$\{?[\w:]+\}?\\[A-Za-z]')
    Assert-True (-not $paths) "paths with backslashes: $(($paths | Select-Object -First 5 | ForEach-Object { "$($_.Path):$($_.LineNumber)" }) -join ', ')"

    Write-Output "PASS: $($scripts.Count) deployment scripts sign in before they change anything; -WhatIf asks for nothing."
} finally {
    $env:ACC_CLOUD = $before
    Remove-Item function:az, function:Invoke-WebRequest -ErrorAction SilentlyContinue
    Remove-Variable Sim -Scope Global -ErrorAction SilentlyContinue
}
