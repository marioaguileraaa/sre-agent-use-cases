#Requires -Version 7.0
# What the installer reads from Azure, the check and the installation, with the functions of the engine (../SreAgentCase.psm1).
# Before the YES, everything here only reads.
$arm = 'https://management.azure.com'

function New-Problem([string] $What, [string] $Who) {
    # An error that also says who can solve it.
    $problem = [InvalidOperationException]::new($What)
    $problem.Data['who'] = $Who
    $problem
}

function Add-Problem([string] $What, [string] $Who) { $problems.Add([pscustomobject]@{ What = $What; Who = $Who }) }

# ------------------------------------------------------------------ the session
function Get-Account {
    $account = Invoke-SreAz @('account', 'show', '-o', 'json')
    if ($account.Ok) { $account.Out | ConvertFrom-Json }
}

function Connect-Azure {
    # Signs in when it is needed. The agent wants a token that the own sign-in of Cloud Shell cannot get; one more sign-in, with a
    # code, can. With -WhatIf it goes on without it, to find everything that is missing in one run. Returns the account of before.
    $PSNativeCommandUseErrorActionPreference = $false
    $account = Get-Account
    if (-not $account) {
        Show-Text 'signin.needed' -Color Yellow
        & az login --only-show-errors | Out-Null
        $account = Get-Account
        if (-not $account) { throw (Get-Text 'signin.failed') }
    }
    if ($account.user.type -ne 'user') { throw (Get-Text 'signin.user') }
    if ($account.environmentName -and $account.environmentName -ne 'AzureCloud') { throw (Get-Text 'signin.public') }
    if (Find-SreAgentToken) { return $account }
    $what, $who = 'signin.service', 'who.service'
    if ($env:ACC_CLOUD) {
        $what, $who = 'signin.code.failed', 'who.entra'
        Show-Text 'signin.code' -Color Yellow
        Show-Text 'signin.city'
        # az writes the code to the error stream, which stays on the screen; with a pipe it does not ask for a subscription.
        & az login --use-device-code --tenant $account.tenantId --only-show-errors | Out-Null
        if ($LASTEXITCODE -eq 0 -and (Find-SreAgentToken)) { return $account }
    }
    if (-not $WhatIf) { throw (New-Problem (Get-Text $what) (Get-Text $who)) }
    Add-Problem (Get-Text $what) (Get-Text $who)
    $account
}

function Get-Subscriptions($Account) {
    # The enabled ones of the tenant. The list of Azure CLI can be old, and reading it again takes long in an account with many
    # tenants, so it is read again only when it does not have one that Azure has now.
    $now = @((Read-Arm '/subscriptions?api-version=2022-12-01').value | Where-Object state -eq 'Enabled' | ForEach-Object subscriptionId)
    foreach ($more in @(), @('--refresh')) {
        $list = Invoke-SreAz (@('account', 'list', '--all') + $more + @('-o', 'json'))
        $rows = @($list.Out | ConvertFrom-Json | Where-Object { $_.state -eq 'Enabled' -and $_.tenantId -eq $Account.tenantId -and (-not $now.Count -or $_.id -in $now) })
        # After the sign-in with a code, Azure CLI keeps the entries of Cloud Shell that the new account cannot see: those do not count.
        $own = @($rows | Where-Object { -not $_.user.cloudShellID })
        if ($own.Count) { $rows = $own }
        if ($rows.Count -and -not ($now | Where-Object { $_ -notin $rows.id })) { break }
    }
    if (-not $rows.Count) { throw (Get-Text 'signin.nothing') }
    $rows | Sort-Object name, id
}

# ------------------------------------------------------------------ what there is
function Read-Arm([string] $Path) {
    $answer = Invoke-SreRest GET "$arm$Path" (Get-SreToken $arm)
    if ($answer.Status -eq 200) { $answer.Data }
}

function Search-Azure([string] $Query) {
    # Azure Resource Graph, in the subscriptions of the list. When it does not answer, the installer goes on with less information.
    $answer = Invoke-SreRest POST "$arm/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01" (Get-SreToken $arm) @{
        query = $Query; options = @{ resultFormat = 'objectArray'; '$top' = 1000 }
    }
    $answer.Data.data | Where-Object { $_ -and $form.Names.ContainsKey("$($_.subscriptionId)") }
}

function Get-Agents {
    $rows = @(Search-Azure "resources | where type =~ 'microsoft.app/agents' | project id, name, subscriptionId, resourceGroup, location, tags | order by name asc")
    # One that was created some minutes ago can be missing there, so the ones of this subscription count too.
    $here = Invoke-SreAz @('resource', 'list', '--subscription', $form.Target.id, '--resource-type', 'Microsoft.App/agents', '-o', 'json')
    $rows += @($here.Out | ConvertFrom-Json | Where-Object { $_.id -and $_.id -notin $rows.id })
    foreach ($row in $rows) {
        # The scripts of this repository leave one of these two tags.
        $own = [bool] $row.tags.'sre-agent-use-case' -or $row.tags.'installed-by' -eq $ownTag['installed-by']
        [pscustomobject]@{ id = $row.id; name = $row.name; group = $row.resourceGroup; subscriptionId = ($row.id -split '/')[2]; location = $row.location; own = $own }
    }
}

function Get-FunctionApps {
    # The portal links a Function App to its Application Insights with a tag. Other tools do not always do it.
    $link = 'hidden-link: /app-insights-resource-id'
    Search-Azure ("resources | where type =~ 'microsoft.web/sites' and kind contains 'functionapp' and kind !contains 'workflowapp' " +
        "| project id, name, subscriptionId, resourceGroup, insights = tostring(tags['$link']) | order by name asc")
}

function Read-AgentState {
    # Two hints about an agent that exists: whether this account can change it, which takes SRE Agent Administrator, and the
    # subscriptions that the chosen cases already read in it, to keep them in an update.
    $token = Find-SreAgentToken
    if (-not $token) { return }
    $form.Access = (Invoke-SreRest GET "$($form.Agent.endpoint)/api/v1/scheduledtasks" $token).Status -notin 401, 403
    $now = foreach ($case in $form.Cases | Where-Object Reads) {
        $tool = Invoke-SreRest GET "$($form.Agent.endpoint)/api/v2/extendedAgent/tools/$($case.Tool)" $token
        $line = [regex]::Match("$($tool.Data.properties.functionCode)", '(?m)^\s*SUBSCRIPTION_IDS?\s*(?::[^=\r\n]+)?=.*$').Value
        [regex]::Matches($line, '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}') | ForEach-Object Value
    }
    $now = @($now | Where-Object { $form.Names.ContainsKey($_) } | Select-Object -Unique)
    if ($now.Count) { $form.Read = $now }
}

function Test-RoleRight([string[]] $Ids) {
    # The subscriptions where this account cannot assign roles. It is a hint: without an answer, it is not one of them.
    $action = 'Microsoft.Authorization/roleAssignments/write'
    $token = Get-SreToken $arm
    foreach ($id in $Ids) {
        $rows = @((Invoke-SreRest GET "$arm/subscriptions/$id/providers/Microsoft.Authorization/permissions?api-version=2022-04-01" $token).Data.value | Where-Object { $_ })
        $allowed = $rows | Where-Object { ($_.actions | Where-Object { $action -like $_ }) -and -not ($_.notActions | Where-Object { $action -like $_ }) }
        if ($rows.Count -and -not $allowed) { $id }
    }
}

function Set-Target($Subscription) {
    # The scripts of the cases use the current subscription of Azure CLI. When it ends, the installer puts back the one of before.
    $before = $form.Target.id
    if ($Subscription.id -ne $before) {
        $set = Invoke-SreAz @('account', 'set', '--subscription', $Subscription.id)
        if (-not $set.Ok) { throw $set.Err }
    }
    $form.Target = $Subscription
    if (-not $form.Read -or "$($form.Read)" -eq $before) { $form.Read = @($Subscription.id) }
    $regions = Invoke-SreAz @('provider', 'show', '-n', 'Microsoft.App', '--query', "resourceTypes[?resourceType=='agents'].locations | [0]", '-o', 'json')
    $form.Regions = @($regions.Out | ConvertFrom-Json | Where-Object { $_ })
}

# ------------------------------------------------------------------ the check
function Confirm-Provider {
    # A new agent needs four services of Azure. Without them Azure cannot check it. Returns $false when the person says no.
    $off = @(foreach ($name in 'Microsoft.App', 'Microsoft.OperationalInsights', 'Microsoft.Insights', 'Microsoft.ManagedIdentity') {
            if ((Invoke-SreAz @('provider', 'show', '-n', $name, '--query', 'registrationState', '-o', 'tsv')).Out -ne 'Registered') { $name }
        })
    if (-not $off.Count) { return $true }
    Show-Text 'provider.off' ($off -join ', ') -Color Yellow
    if ($WhatIf) {
        foreach ($name in $off) { Write-Host "   az provider register -n $name --subscription $($form.Target.id) --wait" }
        throw (New-Problem (Get-Text 'provider.problem' ($off -join ', ')) (Get-Text 'who.lines'))
    }
    if (-not (Read-Yes 'provider.ask')) { return $false }
    foreach ($name in $off) {
        Show-Text 'provider.doing' $name
        $registered = Invoke-SreAz @('provider', 'register', '-n', $name, '--wait')
        if (-not $registered.Ok) { throw (New-Problem $registered.Err (Get-Text 'who.platform')) }
    }
    $true
}

function Confirm-Bicep {
    # Azure CLI installs it when it is missing, and some networks do not let it.
    if ($form.Agent -or (Invoke-SreAz @('bicep', 'version')).Ok) { return }
    Show-Text 'bicep.install'
    if (-not (Invoke-SreAz @('bicep', 'install')).Ok) { throw (New-Problem (Get-Text 'bicep.failed') (Get-Text 'who.bicep')) }
}

function New-Deployment {
    $options = @{}
    foreach ($name in 'identityName', 'workspaceName', 'appInsightsName') { if ($form[$name]) { $options[$name] = $form[$name] } }
    if ($form.GroupExists) { $options.reuseResourceGroup = $true }
    New-SreAgentDeployment -Location $form.location -ResourceGroup $form.resourceGroup -AgentName $form.agentName -DeployerObjectId $form.User.id `
        -ExtraAllowedHosts @($form.Cases | ForEach-Object Hosts) -Tags $form.tags -Name "sre-$($form.agentName)-$($form.location)" -Options $options
}

function Test-NewAgent {
    # Azure checks the new agent, with its policies and permissions, and creates nothing. Returns what it says when it says no.
    $deployment = New-Deployment
    try {
        $answer = Invoke-SreAz (@('deployment', 'sub', 'what-if') + $deployment.Arguments)
        $form.Preview = $answer.Out
        if (-not $answer.Ok) { Get-Refused $answer.Err $deployment }
    } finally { Remove-Item $deployment.File -ErrorAction SilentlyContinue }
}

function Get-Refused([string] $Text, $Deployment) {
    # The short text of Azure CLI does not say what a policy checks. The same request as a validation does, and it creates nothing.
    if ($Text -match 'was disallowed by policy' -and $Text -notmatch 'PolicyViolation') {
        $details = (Invoke-SreAz (@('deployment', 'sub', 'validate') + $Deployment.Arguments)).Err
        if ($details -match 'PolicyViolation') { return $details }
    }
    if ($Text) { $Text } else { 'Azure CLI did not say why.' }
}

function Invoke-Case($Case, [switch] $Check) {
    # Runs the iac/deploy.ps1 of the case for the agent of the form. -Check: with -WhatIf. It gives back what the engine says it did, the
    # reason when it stopped, its warnings and everything it wrote.
    $ErrorActionPreference = 'Continue'    # as when a person runs it
    $PSDefaultParameterValues = @{ 'Invoke-SreCaseDeployment:ForInstaller' = $true }
    $with = @{ WhatIf = $Check }
    if ($form.Agent) { $with.Location, $with.ExistingAgentId, $with.IdentityClientId = $form.Agent.location, $form.Agent.id, $form.Agent.clientId }
    else { $with.Location, $with.ResourceGroup, $with.AgentName = $form.location, $form.resourceGroup, $form.agentName }
    if ($Case.Reads) { $with.SubscriptionIds = Get-ReadOf $Case }
    if ($Case.App) { $with.FunctionAppId, $with.AppInsightsId = $form.App.id, $form.App.insights }
    if (-not $form.Schedule -and 'SkipScheduledTask' -in $Case.Parameters) { $with.SkipScheduledTask = $true }
    if ($customer.name -and 'ClientName' -in $Case.Parameters) { $with.ClientName = $customer.name }
    $run = [pscustomobject]@{ Case = $Case; Done = $null; Reason = ''; Notes = @(); Text = [Collections.Generic.List[string]]::new() }
    try {
        & $Case.Script @with *>&1 | ForEach-Object {
            if ($_.PSObject.TypeNames -contains 'SreCaseResult') { $run.Done = $_; return }
            if ($_.GetType().FullName -like '*.Internal.Format.*') { return }    # tables of the grant scripts
            $line = "$_".TrimEnd()
            $run.Text.Add($line)
            if ($line -match '(?s)^\s+XX\s+(.+)') { $run.Reason = $Matches[1] }
            elseif ($line -match '(?s)^\s+!!\s+(.+)') {
                $run.Notes += $Matches[1]
                if (-not $Check -and $Matches[1] -notin $form.Told) { Show-Note $Matches[1] }
            }
        }
    } catch { $run.Reason = $_.Exception.Message }
    $run
}

function Test-Cases {
    # Every case reads its files and looks for what it needs. The answer is kept until something changes that matters to them.
    $key = @($form.Cases.No) + $form.Read + $form.App.id + $form.App.insights + $form.Agent.id + $form.agentName -join '|'
    if ($form.Checked -ne $key) { $form.Runs = @($form.Cases | ForEach-Object { Invoke-Case $_ -Check }); $form.Checked = $key }
    $form.Told = @($form.Runs | ForEach-Object Notes)
}

# ------------------------------------------------------------------ the installation
function Install-Everything {
    # First the agent, when it is new, and then every case in it. Returns what Azure says when it does not accept the agent.
    if (-not $form.Agent) {
        Show-Text 'install.agent' $form.agentName
        $deployment = New-Deployment
        try { $made = Install-SreAgent $deployment }
        catch {
            if ($_.Exception.Message -notmatch '(?s)^The deployment failed: (.*)') { throw }
            $said = $Matches[1]
            # Azure refuses most requests before it creates anything.
            $form.Partial = $form.Partial -or $said -notmatch 'InvalidTemplateDeployment|AuthorizationFailed' -or $said -match 'DeploymentFailed'
            $again = New-Deployment
            try { return (Get-Refused $said $again) } finally { Remove-Item $again.File -ErrorAction SilentlyContinue }
        }
        $form.Agent = [pscustomobject]@{
            id = $made.Id; name = $form.agentName; group = $form.resourceGroup; subscriptionId = $form.Target.id; location = $form.location
            clientId = $made.ClientId; endpoint = $made.Endpoint.TrimEnd('/'); isNew = $true
        }
    }
    $form.Runs = @(foreach ($case in $form.Cases) {
            Show-Text 'install.case' $case.No, $case.Title
            Invoke-Case $case
        })
}
