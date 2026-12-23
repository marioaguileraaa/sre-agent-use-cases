#Requires -Version 7.0
# The questions, the form that they fill in, and what to change when Azure says no. The answers are in $form.

# ------------------------------------------------------------------ the cases
function Get-Catalog {
    # By number. Each case says what it needs in iac/case.json; one that has only iac/deploy.ps1 has its own installer.
    $rows = foreach ($folder in Get-ChildItem $root -Directory) {
        $script = Join-Path $folder.FullName 'iac/deploy.ps1'
        if ($folder.Name -notmatch '^(?:case_)?(\d+)' -or -not (Test-Path $script)) { continue }
        $no = '{0:D2}' -f [int] $Matches[1]
        $file = Join-Path $folder.FullName 'iac/case.json'
        if (-not (Test-Path $file)) { [pscustomobject]@{ No = $no; Folder = $folder.Name; Own = $true }; continue }
        $case = Get-Content $file -Raw | ConvertFrom-Json -AsHashtable
        $extra = if ($case.installer) { $case.installer } else { @{} }
        $parameters = @((Get-Command $script).Parameters.Keys)
        [pscustomobject]@{
            No = $no; Folder = $folder.Name; Own = $false; Script = $script; Parameters = $parameters
            Title  = $(if ($texts.ContainsKey("case.$no")) { $texts["case.$no"] } else { $case.title })
            Reads  = 'SubscriptionIds' -in $parameters
            Most   = [int] $(if ($case.maxSubscriptions) { $case.maxSubscriptions } else { $extra.maxSubscriptions })
            App    = 'FunctionAppId' -in $parameters
            Roles  = @(@($case.roles) + @($extra.roles) | Where-Object { $_ } | Select-Object -Unique)
            Graph  = @(@($case.graphAppRoles) + @($extra.graphAppRoles) | Where-Object { $_ })
            Hosts  = @($case.extraAllowedHosts | Where-Object { $_ })
            Tasks  = @($case.tasks | Where-Object { $_ }); Tool = $case.tools[0].name; AtOnce = [bool] $case.answersAtOnce
        }
    }
    $rows | Sort-Object No
}

function Find-Case([string[]] $Numbers) {
    # "1,15", "01 15" and 1, 15 are the same.
    $found = foreach ($number in $Numbers -split '[,;\s]+' | Where-Object { $_ }) {
        $case = $catalog | Where-Object { $number -match '^\d{1,3}$' -and [int] $_.No -eq [int] $number }
        if (-not $case) { throw (Get-Text 'cases.unknown' $number) }
        if ($case.Own) { throw (Get-Text 'cases.own.one' $case.No, (Get-Guide $case)) }
        $case
    }
    $found | Sort-Object No -Unique
}

function Get-Guide($Case) { "https://github.com/marioaguileraaa/sre-agent-use-cases/tree/main/$($Case.Folder)" }

function Read-Cases {
    Show-Title 'cases'
    foreach ($case in $catalog | Where-Object { -not $_.Own }) {
        $note = if ($case.Graph) { 'cases.graph' } elseif ($case.App) { 'cases.app' }
        Write-Row $case.No 4 "$($case.Title)$(if ($note) { " ($(Get-Text $note))" })"
    }
    $own = @($catalog | Where-Object Own)
    if ($own.Count) { Show-Text 'cases.own' (($own | ForEach-Object No) -join ', '); foreach ($case in $own) { Write-Row $case.No 4 (Get-Guide $case) } }
    $usual = @(if ($form.Cases) { $form.Cases.No } else { $customer.cases }) -join ','
    $prompt = if ($usual) { Get-Text 'cases.prompt.usual' $usual } else { Get-Text 'cases.prompt' }
    while ($true) {
        $answer = Read-Answer $prompt
        if (-not $answer) { $answer = $usual }
        if (-not $answer) { continue }
        try { $form.Cases = @(Find-Case $answer); return } catch { Show-Note $_.Exception.Message }
    }
}

# ------------------------------------------------------------------ the agent
function Get-RegionText([string] $Name) {
    $known = $form.Regions | Where-Object { (Format-SreRegion $_) -eq (Format-SreRegion $Name) } | Select-Object -First 1
    if ($known) { $known } else { $Name }
}

function Get-AgentText($Agent) { "$($Agent.name) · $($Agent.group) · $($form.Names[$Agent.subscriptionId]) · $(Get-RegionText $Agent.location)" }

function Read-Agent {
    # Enter creates one. When there is one of this guide, Enter uses it.
    Show-Title 'agent'
    $own = @(for ($i = 0; $i -lt $form.Agents.Count; $i++) { if ($form.Agents[$i].own) { $i } })
    $new = Get-Text 'key.no'
    while ($true) {
        $ask = @{ Names = @($form.Agents | ForEach-Object name); Rows = @($form.Agents | ForEach-Object { Get-AgentText $_ }); Word = $new }
        if ($own.Count -eq 1) { $ask.Usual = $own; $ask.Prompt = Get-Text 'agent.prompt.own' $form.Agents[$own[0]].name }
        elseif ($own.Count) { $ask.Prompt = Get-Text 'agent.prompt.some' }
        else { $ask.Usual = -1; $ask.Prompt = Get-Text 'agent.prompt' }
        $picked = @(Select-Row @ask)
        if (-not $picked.Count) { continue }
        if ($picked[0] -eq -1) { Set-NewAgent; return }
        $reason = Use-Agent $form.Agents[$picked[0]]
        if (-not $reason) { return }
        Show-Note $reason
    }
}

function Use-Agent($Row) {
    # Takes an agent that exists. Returns why it cannot be used, or nothing.
    $detail = Read-Arm "$($Row.id)?api-version=2026-07-01"
    if (-not $detail) { return (Get-Text 'agent.unreadable' $Row.name) }
    if ($detail.properties.provisioningState -in 'Failed', 'Canceled') { return (Get-Text 'agent.state' $detail.properties.provisioningState) }
    $identities = @($detail.identity.userAssignedIdentities.PSObject.Properties | Where-Object { $_.Value.clientId })
    if (-not $identities.Count) { return (Get-Text 'agent.identity.none') }
    $names = @($identities | ForEach-Object { ($_.Name -split '/')[-1] })
    $picked = @(if ($names.Count -eq 1) { 0 } else { 0..($names.Count - 1) | Where-Object { $names[$_] -eq $form.identityName } })
    if (-not $picked.Count) {
        $used = @(0..($names.Count - 1) | Where-Object { $identities[$_].Name -eq $detail.properties.actionConfiguration.identity })
        Show-Text 'agent.identities' $names.Count
        while (-not $picked.Count) { $picked = @(Select-Row -Names $names -Usual $used -Prompt (Get-Text 'agent.identity.prompt' "$($names[$used])")) }
    }
    $identity = $identities[$picked[0]]
    Set-Target ($form.Available | Where-Object id -eq $Row.subscriptionId)
    $form.Agent = [pscustomobject]@{
        id = $detail.id; name = $detail.name; group = ($detail.id -split '/')[4]; subscriptionId = $Row.subscriptionId; location = $detail.location
        clientId = $identity.Value.clientId; identity = ($identity.Name -split '/')[-1]; severalIdentities = $names.Count -gt 1
        endpoint = "$($detail.properties.agentEndpoint)".TrimEnd('/'); isNew = $false
    }
    Read-AgentState
}

function Get-AgentInPlace([string] $Name) {
    # The agent that already has this name in the resource group of the form, if there is one.
    Read-Arm "/subscriptions/$($form.Target.id)/resourceGroups/$($form.resourceGroup)/providers/Microsoft.App/agents/${Name}?api-version=2026-07-01"
}

function Set-FreeName {
    # The next name that no agent of the group has: name-2, name-3 and so on.
    $base = $form.agentName -replace '-\d{1,2}$', ''
    for ($i = 2; ; $i++) { $name = "$($base.Substring(0, [Math]::Min($base.Length, 36)))-$i"; if (-not (Get-AgentInPlace $name)) { break } }
    $form.agentName = $name
}

function Set-NewAgent {
    # A new agent never takes the name of one that is there: with the same name, the installer would complete that one.
    $form.Agent, $form.Access = $null, $true
    if (Get-AgentInPlace $form.agentName) { Set-FreeName; Show-Text 'agent.next' $form.agentName }
}

function Resolve-Place {
    # What there is where the new agent goes. It asks only when that place does not work.
    if ($form.Agent) { return }
    if (-not $form.Regions.Count) { throw (New-Problem (Get-Text 'region.none') (Get-Text 'who.other')) }
    if ((Get-RegionText $form.location) -notin $form.Regions) {
        Show-Text 'region.not.offered' $form.location -Color Yellow
        while (-not (Edit-Region $form.Regions)) { }
    }
    $place = $form.Target.id, $form.resourceGroup, $form.agentName -join '|'
    if ($form.Place -eq $place) { return }
    $there = Get-AgentInPlace $form.agentName
    if ($there) {
        Show-Text 'agent.there' $form.agentName, $form.resourceGroup
        $reason = Use-Agent ([pscustomobject]@{ id = $there.id; name = $there.name; subscriptionId = $form.Target.id })
        if (-not $reason) { return }
        Show-Note $reason
        Set-FreeName
        Show-Text 'agent.next' $form.agentName
        $place = $form.Target.id, $form.resourceGroup, $form.agentName -join '|'
    }
    $form.GroupExists = (Invoke-SreAz @('group', 'exists', '--subscription', $form.Target.id, '-n', $form.resourceGroup)).Out -eq 'true'
    $form.Place = $place
}

# ------------------------------------------------------------------ what it reads
function Find-Subscription([string] $Name) {
    $found = @($form.Available | Where-Object { $_.id -eq $Name -or $_.name -eq $Name })
    if ($found.Count -ne 1) { throw (Get-Text 'subscription.unknown' $Name) }
    $found[0]
}

function Read-Subscriptions {
    # Only when a chosen case reads subscriptions and there is more than one.
    $readers = @($form.Cases | Where-Object Reads)
    if (-not $readers.Count -or $form.Available.Count -eq 1) { return }
    $many = [bool] ($readers | Where-Object { $_.Most -ne 1 })
    Show-Title $(if ($many) { 'read' } else { 'read.one' })
    $names = @($form.Available.name)
    $ask = @{ Names = $names; Many = $many; Rows = @($form.Available | ForEach-Object { "$($_.name)$(if ($_.id -eq $form.Target.id) { " ($(Get-Text 'read.here'))" })" }) }
    $ask.Usual = @($form.Read | Select-Object -First $(if ($many) { 1000 } else { 1 }) | ForEach-Object { [array]::IndexOf(@($form.Available.id), $_) })
    if ($many) { $ask.Word = Get-Text 'word.all' }
    $ask.Prompt = Get-Text $(if ($many) { 'read.prompt' } else { 'read.prompt.one' }) (Join-Some $names[$ask.Usual])
    $picked = @(Select-Row @ask)
    if (-not (Compare-Object $picked $ask.Usual)) { $form.Read = @($form.Available[$ask.Usual].id) }    # the same ones, in their order
    else { Set-Read $(if ($picked[0] -eq -1) { $form.Available.id } else { $form.Available[$picked].id }) }
}

function Set-Read([string[]] $Ids) {
    # The cases that can read only one read the first: the subscription of the agent, when it is one of them.
    $form.Read = @(@($Ids | Where-Object { $_ -eq $form.Target.id }) + $Ids | Select-Object -Unique)
}

function Get-FirstText([string] $Key) {
    # Which subscription is for the cases that can read only one, when there are several.
    $single = @($form.Cases | Where-Object { $_.Reads -and $_.Most -eq 1 } | ForEach-Object No)
    if ($single.Count -and $form.Read.Count -gt 1) { Get-Text "$Key.$(if ($single.Count -eq 1) { 'one' } else { 'many' })" $form.Names[$form.Read[0]], ($single -join ', ') }
}

function Get-ReadOf($Case) { @($form.Read | Select-Object -First $(if ($Case.Most) { $Case.Most } else { 1000 })) }

function Get-ReadText {
    $names = @($form.Read | ForEach-Object { $form.Names[$_] })
    if ($names.Count -eq 1) { return (Get-Text 'read.only' $names[0]) }
    Get-Text 'read.some' (Get-CountText 'subscriptions' $names.Count), (Join-Some $names)
}

function Get-NoRole {
    # Where the installation has to assign roles and this account cannot.
    $ids = @(if ($form.Cases | Where-Object Reads) { $form.Read }) + @(if (-not $form.Agent) { $form.Target.id }) | Select-Object -Unique
    $new = @($ids | Where-Object { $_ -and -not $form.Rights.ContainsKey($_) })
    if ($new.Count -gt 5) { Show-Text 'role.reading' $new.Count }
    if ($new.Count) { $without = @(Test-RoleRight $new); foreach ($id in $new) { $form.Rights[$id] = $id -notin $without } }
    $ids | Where-Object { $_ -and -not $form.Rights[$_] }
}

function Confirm-Roles {
    # A subscription where this account cannot assign roles can stay out.
    $without = @(Get-NoRole | Where-Object { $_ -in $form.Read })
    $rest = @($form.Read | Where-Object { $_ -notin $without })
    if (-not $without.Count -or -not $rest.Count) { return }
    Show-Note (Get-Text 'role.none' (Join-Some @($without | ForEach-Object { $form.Names[$_] })))
    if (Read-Yes 'role.leave') { $form.Read = $rest }
}

function Read-App {
    # The Function App of case 16 and the Application Insights that receives its data.
    if (-not ($form.Cases | Where-Object App)) { return }
    Show-Title 'app'
    $apps = @(Get-FunctionApps)
    if (-not $apps.Count) { throw (New-Problem (Get-Text 'app.none') (Get-Text 'who.app')) }
    $place = { param($Item) "$($Item.name) · $($Item.resourceGroup) · $($form.Names[$Item.subscriptionId])" }
    $ask = @{ Names = @($apps.name); Rows = @($apps | ForEach-Object { & $place $_ }); Prompt = Get-Text 'app.prompt' }
    $app = $null
    if ($apps.Count -eq 1) { $ask.Usual = 0; $ask.Prompt = Get-Text 'app.prompt.usual' $apps[0].name }
    if ($FunctionApp) { $found = @($apps | Where-Object { $FunctionApp[0] -in $_.name, $_.id }); if ($found.Count -eq 1) { $app = $found[0] } else { Show-Note (Get-Text 'list.none' $FunctionApp[0]) } }
    while (-not $app) { $picked = @(Select-Row @ask); if ($picked.Count) { $app = $apps[$picked[0]] } }
    $insights = $app.insights
    if (-not $insights) {
        $all = @(Search-Azure "resources | where type =~ 'microsoft.insights/components' | project id, name, subscriptionId, resourceGroup | order by name asc")
        if (-not $all.Count) { throw (New-Problem (Get-Text 'app.insights.none') (Get-Text 'who.app')) }
        Show-Text 'app.insights' $app.name
        $near = @(for ($i = 0; $i -lt $all.Count; $i++) { if ($all[$i].name -eq $app.name -or ($all[$i].resourceGroup -eq $app.resourceGroup -and $all[$i].subscriptionId -eq $app.subscriptionId)) { $i } })
        $ask = @{ Names = @($all.name); Rows = @($all | ForEach-Object { & $place $_ }); Prompt = Get-Text 'app.prompt' }
        if ($near.Count -eq 1) { $ask.Usual = $near; $ask.Prompt = Get-Text 'app.prompt.usual' $all[$near[0]].name }
        $given = @($FunctionApp)[1]
        $picked = @(for ($i = 0; $i -lt $all.Count; $i++) { if ($given -and $given -in $all[$i].name, $all[$i].id) { $i } })
        while ($picked.Count -ne 1) { $picked = @(Select-Row @ask) }
        $insights = $all[$picked[0]].id
    }
    $form.App = [pscustomobject]@{ id = $app.id; name = $app.name; insights = $insights; linked = [bool] $app.insights }
}

function Start-Answers {
    # The parameters answer the questions. Without them, it asks.
    foreach ($setting in 'resourceGroup', 'agentName', 'identityName', 'workspaceName', 'appInsightsName') {
        $reason = if ($form[$setting]) { Get-NameError $setting $form[$setting] }
        if ($reason) { throw $reason }
    }
    foreach ($set in $ownTag, $customer.tags, $Tags) {
        foreach ($name in $set.Keys | Sort-Object) {
            $reason = Get-TagError $name $set[$name]
            if ($reason) { throw $reason }
            Set-Tag $name $set[$name]
        }
    }
    if ($Cases) { $form.Cases = @(Find-Case $Cases) } else { Read-Cases }
    if ($ExistingAgent) {
        $found = @($form.Agents | Where-Object { $ExistingAgent -in $_.name, $_.id -and (-not $ResourceGroup -or $_.group -eq $ResourceGroup) })
        $reason = if ($found.Count -eq 1) { Use-Agent $found[0] } else { Get-Text 'agent.not.found' $ExistingAgent, (Get-CountText 'subscriptions' $form.Available.Count) }
        if ($reason) { Show-Note $reason; Read-Agent }
        if (-not $form.Agent -and $ResourceGroup) { $form.resourceGroup = $customer.resourceGroup }    # it was the group of the agent
    } elseif (-not ($Subscription -or $Location -or $ResourceGroup -or $AgentName -or $IdentityName -or $WorkspaceName -or $AppInsightsName -or $Tags.Count)) { Read-Agent }
    if ("$ReadSubscriptions" -eq 'all') { Set-Read $form.Available.id }
    elseif ($ReadSubscriptions) { $form.Read = @($ReadSubscriptions | ForEach-Object { if ($_ -in $form.Available.name) { $_ } else { $_ -split ',' } } | ForEach-Object { (Find-Subscription $_.Trim()).id } | Select-Object -Unique) }
    else { Read-Subscriptions }
    Confirm-Roles
    Read-App
}

# ------------------------------------------------------------------ the form
function Get-FormLine {
    $line = { param($Id, $Value) [pscustomobject]@{ Id = $Id; Label = Get-Text "form.$Id"; Value = @($Value) } }
    $new = { param($Name, $Exists) Get-Text $(if ($Exists) { 'form.exists' } else { 'form.is.new' }) $Name }
    & $line 'cases' @($form.Cases | ForEach-Object { "$($_.No) $($_.Title)" })
    if ($form.Agent) { & $line 'agent' (Get-AgentText $form.Agent) } else { & $line 'subscription' $form.Target.name }
    if ($form.Cases | Where-Object Reads) { & $line 'read' (Get-ReadText) }
    $first = Get-FirstText 'form.first'
    if ($first) { & $line 'first' $first }
    if ($form.Cases | Where-Object App) { & $line 'app' (Get-Text 'form.app.value' $form.App.name, ($form.App.insights -split '/')[-1]) }
    if (-not $form.Agent) {
        & $line 'region' (Get-RegionText $form.location)
        & $line 'group' (& $new $form.resourceGroup $form.GroupExists)
        & $line 'name' (& $new $form.agentName)
        & $line 'tags' (Get-TagText)
    }
    $tasks = @($form.Cases | ForEach-Object Tasks).Count
    if ($tasks) { & $line 'tasks' $(if ($form.Schedule) { Get-Text 'form.tasks.on' $tasks } else { Get-Text 'form.tasks.off' }) }
    if (-not $form.Agent) { & $line 'names' $(if ($form.identityName -or $form.workspaceName -or $form.appInsightsName) { (Get-ResourceName 'identityName', 'workspaceName', 'appInsightsName') -join ', ' } else { Get-Text 'form.names.usual' }) }
}

function Get-ResourceName([string[]] $Settings) {
    # The names of the form. The usual ones come from the name of the agent; * is the end that agent-resources.bicep adds.
    $usual = @{ identityName = "$($form.agentName)-id"; workspaceName = "law-$($form.agentName)-*"; appInsightsName = "appi-$($form.agentName)-*" }
    foreach ($setting in $Settings) { if ($form[$setting]) { $form[$setting] } else { $usual[$setting] } }
}

function Get-TagText { if ($form.tags.Count) { @($form.tags.Keys | ForEach-Object { "$_=$($form.tags[$_])" }) -join '; ' } else { Get-Text 'form.tags.none' } }

function Read-Form {
    # Until the person continues.
    while ($true) {
        Resolve-Place
        if (-not ($form.Cases | Where-Object { $_.Reads -and $_.Most -ne 1 })) { $form.Read = @($form.Read[0]) }    # no case can read several
        $lines = @(Get-FormLine)
        $width = ($lines.Label | Measure-Object Length -Maximum).Maximum + 3
        Show-Title $(if ($form.Agent) { 'form.existing' } else { 'form.new' })
        Write-Host ''
        for ($i = 0; $i -lt $lines.Count; $i++) {
            $label = "$("$($i + 1)".PadLeft(2))  $($lines[$i].Label)"
            foreach ($value in $lines[$i].Value) { Write-Row $label ($width + 4) $value; $label = '' }
        }
        Write-Host ''
        Write-FormNote
        $answer = Read-Answer (Get-Text 'form.prompt')
        if (-not $answer) { return }
        if ($answer -match '^\d{1,2}$' -and [int] $answer -in 1..$lines.Count) { Edit-Line $lines[[int] $answer - 1].Id }
        else { Show-Note (Get-Text 'form.invalid' $lines.Count) }
    }
}

function Write-FormNote {
    foreach ($case in $form.Cases | Where-Object Graph) { Show-Note (Get-Text 'note.graph' $case.No, ($case.Graph -join ', ')) }
    foreach ($case in $form.Cases | Where-Object { $_.Most -gt 1 -and $form.Read.Count -gt $_.Most }) { Show-Note (Get-Text 'note.most' $case.No, $case.Most, ($form.Read.Count - $case.Most)) }
    if ($form.Agent) { Show-Text 'note.agent' $form.Agent.identity } elseif ($form.GroupExists) { Show-Text 'note.group' }
    if (-not $form.Access) { Show-Note (Get-Text 'agent.no.access') }
    $without = @(Get-NoRole)
    if ($without.Count) { Show-Note "$(Get-Text 'role.none' (Join-Some @($without | ForEach-Object { $form.Names[$_] }))) $(Get-Text 'who.platform')" }
}

function Edit-Line([string] $Id) {
    switch ($Id) {
        'cases' { Read-Cases; if ($form.Agent) { Read-AgentState }; if (-not $form.App) { Read-App } }
        'agent' { Read-Agent; Confirm-Roles }
        'subscription' {
            if ($form.Available.Count -eq 1) { Show-Text 'subscription.only'; return }
            $picked = @(Select-Row -Names @($form.Available.name) -Prompt (Get-Text 'edit.subscription' $form.Target.name))
            if ($picked.Count) { Set-Target $form.Available[$picked[0]] }
        }
        'read' { if ($form.Available.Count -eq 1) { Show-Text 'subscription.only' } else { Read-Subscriptions; Confirm-Roles } }
        'first' {
            $picked = @(Select-Row -Names @($form.Read | ForEach-Object { $form.Names[$_] }) -Prompt (Get-Text 'read.prompt.one' $form.Names[$form.Read[0]]))
            if ($picked.Count) { $form.Read = @($form.Read[$picked[0]]) + $form.Read | Select-Object -Unique }
        }
        'app' { $script:FunctionApp = @(); Read-App }
        'region' { $null = Edit-Region $form.Regions }
        'group' { $null = Edit-Name 'resourceGroup' }
        'name' { $null = Edit-Name 'agentName' }
        'tags' { $null = Edit-Tags }
        'tasks' { $form.Schedule = -not $form.Schedule }
        'names' { foreach ($name in 'identityName', 'workspaceName', 'appInsightsName') { $null = Edit-Name $name } }
    }
}

# ------------------------------------------------------------------ one value. Each function returns whether it changed
function Edit-Region([string[]] $Regions) {
    $picked = @(Select-Row -Names $Regions -Prompt (Get-Text 'edit.region' (Get-RegionText $form.location)))
    if (-not $picked.Count) { return $false }
    $form.location = Format-SreRegion $Regions[$picked[0]]
    $true
}

function Get-NameError([string] $Setting, [string] $Name, [string] $Rule) {
    # $Rule is the pattern of a policy. The ones with * are checked here; Azure checks the others.
    $pattern = @{
        resourceGroup = '^[\p{L}\p{N}_.()-]{0,89}[\p{L}\p{N}_()-]\z'; agentName = '^[a-z][a-z0-9-]{1,38}[a-z0-9]\z'
        identityName = '^[A-Za-z0-9][A-Za-z0-9_-]{2,127}\z'; workspaceName = '^[A-Za-z0-9][A-Za-z0-9-]{2,61}[A-Za-z0-9]\z'; appInsightsName = '^[\w.()-]{0,254}[\w()-]\z'
    }[$Setting]
    if ($Name -cnotmatch $pattern) { return (Get-Text "error.$Setting") }
    if ($Rule -match '\*' -and $Name -notlike $Rule) { Get-Text 'error.rule' $Rule }
}

function Edit-Name([string] $Setting, [string] $Rule) {
    while ($true) {
        $value = Read-Answer (Get-Text "edit.$Setting" (Get-ResourceName $Setting))
        if (-not $value) { return $false }
        $reason = Get-NameError $Setting $value $Rule
        if (-not $reason) { $form[$Setting] = $value; return $true }
        Show-Note $reason
    }
}

function Get-TagError([string] $Name, [string] $Value) {
    if (-not $Name -or $Name.Length -gt 512 -or $Name -match '[<>%&\\?/]' -or $Value.Length -gt 256) { Get-Text 'error.tag' $Name }
}

function Set-Tag([string] $Name, [string] $Value) {
    # Adds or changes a tag. An empty value removes it. Azure does not tell capital letters in the names.
    $known = @($form.tags.Keys | Where-Object { $_ -eq $Name })
    if ($Value) { $form.tags[$(if ($known) { $known[0] } else { $Name })] = $Value } elseif ($known) { $form.tags.Remove($known[0]) }
}

function Edit-Tags {
    Show-Text 'edit.tags' (Get-TagText)
    while ($true) {
        $answer = Read-Answer (Get-Text 'edit.tags.prompt')
        if (-not $answer) { return $false }
        $pairs = @($answer -split ';' | Where-Object { $_.Trim() } | ForEach-Object { , @(($_ -split '=', 2).Trim()) })
        $reason = if ($pairs | Where-Object { $_.Count -ne 2 }) { Get-Text 'edit.tags.format' } else { $pairs | ForEach-Object { Get-TagError $_[0] $_[1] } | Select-Object -First 1 }
        if (-not $reason) { foreach ($pair in $pairs) { Set-Tag $pair[0] $pair[1] }; return $true }
        Show-Note $reason
    }
}

# ------------------------------------------------------------------ when something does not work: only what has to change
function Repair-Form($Refusal) {
    # Asks for what Azure did not accept. Returns whether something changed; if not, the whole form comes back.
    $changed = @()
    $regions = @($Refusal.Items | Where-Object Kind -eq 'region')
    if ($regions.Count) { $changed += Repair-Region $regions }
    $tags = @()
    foreach ($item in $Refusal.Items | Where-Object Kind -eq 'tag') {
        foreach ($tag in $item.Tags | Where-Object { $_ -notin $tags }) { $tags += $tag; $changed += Repair-Tag $tag @(if ($item.Tags.Count -eq 1) { $item.Values }) }
    }
    foreach ($group in $Refusal.Items | Where-Object Kind -eq 'name' | Group-Object Setting) {
        $names = $group.Group[0].Names
        $changed += Edit-Name $group.Name $(if (@($names).Count -eq 1) { $names })
    }
    $unknown = $Refusal.Items | Where-Object Kind -eq 'unknown' | Select-Object -First 1
    if ($unknown -and $changed -notcontains $true) {
        Show-Text 'fix.unknown'
        $changed += switch (Read-Answer (Get-Text 'fix.unknown.prompt')) { '1' { Edit-Name $unknown.Setting } '2' { Edit-Tags } '3' { Edit-Region $form.Regions } }
    }
    if ($Refusal.Items | Where-Object Kind -eq 'other') { Show-Text 'fix.other' }
    $changed -contains $true
}

function Repair-Region($Items) {
    $offered = @($form.Regions | Where-Object { (Format-SreRegion $_) -ne $form.location })
    foreach ($item in $Items) {
        if ($item.Regions) { $offered = @($offered | Where-Object { (Format-SreRegion $_) -in $item.Regions }) }
        $offered = @($offered | Where-Object { (Format-SreRegion $_) -notin $item.NotRegions })
    }
    if (-not $offered.Count) { Show-Note (Get-Text 'fix.region.none'); return $false }
    if ($offered.Count -gt 1) { Show-Text 'fix.region'; return (Edit-Region $offered) }
    if (-not (Read-Yes 'fix.region.one' $offered[0])) { return $false }
    $form.location = Format-SreRegion $offered[0]
    $true
}

function Repair-Tag([string] $Name, [string[]] $Values) {
    $exact = @($Values | Where-Object { $_ -and $_ -notmatch '[*?#]' })
    if ($exact.Count -eq 1) {
        if (-not (Read-Yes 'fix.tag.one' $Name, $exact[0])) { return $false }
        $value = $exact[0]
    } elseif ($exact.Count) {
        $picked = @(Select-Row -Names $exact -Prompt (Get-Text 'fix.tag' $Name))
        if (-not $picked.Count) { return $false }
        $value = $exact[$picked[0]]
    } else {
        do {
            $value = Read-Answer (Get-Text 'fix.tag' $Name)
            if (-not $value) { return $false }
            $reason = Get-TagError $Name $value
            if ($reason) { Show-Note $reason }
        } while ($reason)
    }
    Set-Tag $Name $value
    $true
}

function Repair-Cases {
    # A case that cannot be installed can stay out. Returns whether every case that is left works.
    $wrong = @($form.Runs | Where-Object Reason)
    if (-not $wrong.Count) { return $true }
    foreach ($run in $wrong) { Show-Note (Get-Text 'case.problem' $run.Case.No, $run.Reason) }
    if ($wrong.Count -eq $form.Runs.Count -or -not (Read-Yes 'case.leave' (($wrong | ForEach-Object { $_.Case.No }) -join ', '))) { return $false }
    $form.Cases = @($form.Cases | Where-Object { $_.No -notin @($wrong | ForEach-Object { $_.Case.No }) })
    $form.Runs = @($form.Runs | Where-Object { -not $_.Reason })
    $true
}
