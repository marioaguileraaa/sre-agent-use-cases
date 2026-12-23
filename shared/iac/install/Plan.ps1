#Requires -Version 7.0
# The plan, the line for another day, what is missing and the end.

function Get-WhenText([string] $Cron) {
    # "0 9 1 * *" in words. Anything that is not once a day, a week or a month stays as it is.
    if ($Cron -notmatch '^(\d+) (\d+) (\d+|\*) \* (\d|\*)$') { return "$Cron UTC" }
    $time = '{0:D2}:{1:D2}' -f [int] $Matches[2], [int] $Matches[1]
    if ($Matches[3] -ne '*') { Get-Text 'when.month' $Matches[3], $time }
    elseif ($Matches[4] -ne '*') { Get-Text 'when.week' ([Globalization.CultureInfo]::GetCultureInfo($customer.language).DateTimeFormat.GetDayName([DayOfWeek] [int] $Matches[4])), $time }
    else { Get-Text 'when.day' $time }
}

function Show-Plan {
    # What a person needs to decide. The rest is in Show-Details.
    $rows = [ordered]@{}
    if ($form.Agent) { $rows['plan.use'] = Get-Text 'plan.use.value' (Get-AgentText $form.Agent) }
    else { $rows['plan.create'] = Get-Text 'plan.create.value' $form.agentName, $form.resourceGroup, $form.Target.name, (Get-RegionText $form.location) }
    $rows['plan.cases'] = @($form.Cases | ForEach-Object { "$($_.No) $($_.Title)" })
    $read = @(
        if ($form.Cases | Where-Object Reads) { Get-ReadText }
        Get-FirstText 'plan.first'
        if ($form.Cases | Where-Object App) { Get-Text 'form.app.value' $form.App.name, ($form.App.insights -split '/')[-1] }
    )
    if ($read.Count) { $rows['plan.read'] = $read }
    $roles = @($form.Cases | ForEach-Object Roles | Select-Object -Unique)
    if ($roles.Count) { $rows['plan.roles'] = Get-Text 'plan.roles.value' ($roles -join ', ') }
    $graph = @($form.Cases | Where-Object Graph | ForEach-Object { Get-Text 'plan.graph.value' $_.No, ($_.Graph -join ', ') })
    if ($graph.Count) { $rows['plan.graph'] = $graph }
    $tasks = @(foreach ($case in $form.Cases) { foreach ($task in $case.Tasks) { "$($case.No): $(Get-WhenText $task.cronExpression)" } })
    if ($tasks.Count) { $rows['plan.tasks'] = if ($form.Schedule) { $tasks } else { Get-Text 'plan.tasks.none' } }
    $rows['plan.cost'] = Get-Text $(if ($form.Agent) { 'plan.cost.use' } else { 'plan.cost.new' })
    Show-Title 'plan'
    Write-Host ''
    Write-Table $rows
    foreach ($note in $form.Runs | ForEach-Object { foreach ($text in $_.Notes) { [pscustomobject]@{ No = $_.Case.No; Text = $text } } } | Group-Object Text) {
        Show-Note "$($note.Group.No -join ', '): $($note.Name)"
    }
    Write-Host ''
}

function Show-Details {
    if (-not $form.Agent) {
        Show-Title 'details.agent'
        Show-Text 'details.names' (Get-ResourceName 'identityName', 'workspaceName', 'appInsightsName')
        Show-Text 'details.tags' (Get-TagText)
        Write-Host $form.Preview
    }
    foreach ($run in $form.Runs) {
        Show-Title 'details.case' $run.Case.No, $run.Case.Title
        $run.Text | Where-Object { $_ } | ForEach-Object { Write-Host $_ }
    }
    Write-Host ''
}

function Read-Approval {
    # Only the whole word installs.
    $yes = Get-Text 'word.yes'
    while ($true) {
        $answer = Read-Answer (Get-Text 'plan.prompt' $yes)
        if ($answer -in $yes, 'YES', 'SÍ') { return }
        if ($answer -eq 'D') { Show-Details }
    }
}

function Get-Line {
    # Every answer of this run in one line, so that the next time only Enter and YES are left.
    $quoted = { param($Value) "'$("$Value".Replace("'", "''"))'" }
    $text = { param($Value) if ("$Value" -match '^[A-Za-z0-9][\w.-]*\z') { "$Value" } else { & $quoted $Value } }
    # A name that is repeated gives way to its ID.
    $place = { param($Id) if (@($form.Available | Where-Object name -eq $form.Names[$Id]).Count -eq 1) { & $text $form.Names[$Id] } else { $Id } }
    $line = "./Install.ps1 -Cases $(@($form.Cases | ForEach-Object { [int] $_.No }) -join ',')"
    if ($form.Agent) {
        $same = @($form.Agents | Where-Object { $_.name -eq $form.Agent.name -and $_.group -eq $form.Agent.group })
        $line += if ($same.Count -gt 1) { " -ExistingAgent $($form.Agent.id)" } else { " -ExistingAgent $(& $text $form.Agent.name) -ResourceGroup $(& $text $form.Agent.group)" }
        if ($form.Agent.severalIdentities) { $line += " -IdentityName $(& $text $form.Agent.identity)" }
    } else {
        $line += " -Subscription $(& $place $form.Target.id) -Location $($form.location) -ResourceGroup $(& $text $form.resourceGroup) -AgentName $($form.agentName)"
        foreach ($name in 'IdentityName', 'WorkspaceName', 'AppInsightsName') { if ($form[$name]) { $line += " -$name $(& $text $form[$name])" } }
        $tags = [ordered]@{}
        foreach ($name in $form.tags.Keys) { if ($ownTag[$name] -ne $form.tags[$name]) { $tags[$name] = $form.tags[$name] } }
        foreach ($name in @($ownTag.Keys) + @($customer.tags.Keys)) { if ($name -and $name -notin $form.tags.Keys) { $tags[$name] = '' } }
        if ($tags.Count) { $line += " -Tags @{ $(@($tags.Keys | ForEach-Object { "$(if ($_ -match '^[A-Za-z_]\w*\z') { $_ } else { & $quoted $_ })=$(& $quoted $tags[$_])" }) -join '; ') }" }
    }
    if (($form.Cases | Where-Object Reads) -and $form.Available.Count -gt 1) {
        $all = $form.Read.Count -eq $form.Available.Count -and $form.Read[0] -eq $form.Target.id
        $line += " -ReadSubscriptions $(if ($all) { 'all' } else { @($form.Read | ForEach-Object { & $place $_ }) -join ',' })"
    }
    if ($form.Cases | Where-Object App) { $line += " -FunctionApp $(& $text $form.App.name)$(if (-not $form.App.linked) { ",$($form.App.insights)" })" }
    if (-not $form.Schedule) { $line += ' -SkipScheduledTask' }
    if ($Language) { $line += " -Language $Language" }
    $line
}

function Show-Check {
    # The end of -WhatIf. Returns whether everything is ready.
    $without = @(Get-NoRole)
    if ($without.Count) { Add-Problem (Get-Text 'role.none' (Join-Some @($without | ForEach-Object { $form.Names[$_] }))) (Get-Text 'who.platform') }
    if (-not $form.Access) { Add-Problem (Get-Text 'agent.no.access') (Get-Text 'who.agent') }
    if ($problems.Count) { Write-NotReady; return $false }
    Show-Title 'ready' -Color Green
    Show-Text 'ready.line' (Get-Text 'word.yes')
    Write-Host "`n$(Get-Line)`n" -ForegroundColor Cyan
    $true
}

function Write-NotReady {
    Show-Title 'not.ready' -Color Yellow
    for ($i = 0; $i -lt $problems.Count; $i++) {
        Write-Row "$($i + 1)." 4 $problems[$i].What Yellow
        Write-Row '' 4 (Get-Text 'not.ready.who' $problems[$i].Who)
    }
    Show-Text 'not.ready.end'
}

function Show-End {
    # Returns whether every case is complete.
    $done = @($form.Runs | Where-Object { $_.Done.Complete })
    $complete = $done.Count -eq $form.Runs.Count
    if ($complete) { Show-Title 'end' (Get-CountText 'cases' $done.Count), $form.Agent.name -Color Green }
    else { Show-Title 'end.some' $done.Count, $form.Runs.Count, $form.Agent.name -Color Yellow }
    foreach ($run in $form.Runs | Where-Object { -not $_.Done.Complete }) { Show-Note (Get-Text 'case.problem' $run.Case.No, $(if ($run.Reason) { $run.Reason } else { Get-Text 'case.incomplete' })) }
    Write-Host ''
    $wait = if (-not $form.Agent.isNew) { 'end.wait.old' } elseif ($done.Case | Where-Object { -not $_.AtOnce }) { 'end.wait.new' } else { 'end.wait.none' }
    Write-Table ([ordered]@{
            'end.open' = "https://sre.azure.com/agents$($form.Agent.id)"
            'end.wait' = Get-Text $wait
            'end.ask'  = @(Get-Text 'end.ask.how'; $done | ForEach-Object { "$($_.Case.No) $($_.Done.FirstAgent): $($_.Done.FirstPrompt)" })
        })
    $pending = @($done | Where-Object { $_.Done.Pending })
    if ($pending.Count) {
        Show-Title 'end.pending' -Color Yellow
        foreach ($run in $pending) { Show-Text 'end.pending.case' $run.Case.No, $run.Case.Folder; $run.Done.Pending | ForEach-Object { Write-Host "      $_" } }
    }
    $remove = @($done | ForEach-Object { $_.Done.Cleanup } | Select-Object -Unique) + @(if ($form.Agent.isNew -and -not $form.GroupExists) { "az group delete -n $($form.resourceGroup) --yes" })
    if ($remove.Count) { Show-Title $(if ($form.Agent.isNew -and -not $form.GroupExists) { 'end.remove.new' } else { 'end.remove.old' }) -Color Gray; $remove | ForEach-Object { Write-Host "      $_" } }
    $complete
}
