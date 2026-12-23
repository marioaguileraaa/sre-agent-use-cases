#Requires -Version 7.0
# Why Azure did not accept the agent, in parts that the form can use. It only reads.

function New-Condition([string] $Field, [string] $Operator, $Value, [bool] $Turned) {
    # One condition of a policy. Accepts: its values are the ones that the policy allows, not the ones that it forbids.
    $values = @($Value | Where-Object { $_ -is [string] -and $_ -and -not $_.StartsWith('[') })
    [pscustomobject]@{ Field = $Field; Operator = $Operator; Values = $values; Accepts = (($Operator -like 'not*') -ne $Turned) }
}

function Get-RuleCondition($Node, [bool] $Turned) {
    # Every condition in the rule of a policy definition. A "not" around a condition turns its meaning.
    if ($Node -is [array]) { foreach ($item in $Node) { Get-RuleCondition $item $Turned }; return }
    if ($Node -isnot [pscustomobject]) { return }
    if ($Node.PSObject.Properties['field']) {
        foreach ($property in $Node.PSObject.Properties | Where-Object Name -ne 'field') { New-Condition "$($Node.field)" $property.Name $property.Value $Turned }
        return
    }
    foreach ($property in $Node.PSObject.Properties) { Get-RuleCondition $property.Value ($Turned -ne ($property.Name -eq 'not')) }
}

function Read-Violation($Node) {
    # The complete answer of Azure: each refused resource, and each policy that refused it with what it compared.
    if ($Node -is [array]) { foreach ($item in $Node) { Read-Violation $item }; return }
    if ($Node -isnot [pscustomobject]) { return }
    if ("$($Node.code)" -ne 'RequestDisallowedByPolicy') { foreach ($property in $Node.PSObject.Properties) { Read-Violation $property.Value }; return }
    $reason = [regex]::Match("$($Node.message)", "(?s)Reasons: '(.+?)'\. See error details").Groups[1].Value
    foreach ($info in $Node.additionalInfo.info | Where-Object { $_ }) {
        $details = $info.evaluationDetails
        [pscustomobject]@{
            Resource = "$($Node.target)"; Reason = $(if ($details.reason) { "$($details.reason)" } else { $reason })
            Policy = "$($info.policyAssignmentDisplayName, $info.policyDefinitionDisplayName, $info.policyAssignmentName | Where-Object { $_ } | Select-Object -First 1)"
            AssignmentId = "$($info.policyAssignmentId)"; DefinitionId = "$($info.policyDefinitionId)"
            Conditions = @(foreach ($item in $details.evaluatedExpressions | Where-Object { $_ }) {
                    New-Condition $(if ($item.path) { $item.path } else { $item.expression }) $item.operator $item.targetValue ("$($item.result)" -eq 'False')
                })
        }
    }
}

function Get-Violation([string] $Text) {
    # First the JSON objects of the text. Without them, its sentences: they have the resource, and the reason or the names of the policy.
    $object = [regex]::new('\{(?:[^{}"]|"(?:\\.|[^"\\])*"|(?<open>\{)|(?<-open>\}))*(?(open)(?!))\}', 'Singleline', [timespan]::FromSeconds(5))
    $rows = @(try {
            foreach ($match in $object.Matches($Text)) {
                if ($match.Value -match 'PolicyViolation') { try { Read-Violation ($match.Value | ConvertFrom-Json) } catch [ArgumentException] { } }
            }
        } catch [Text.RegularExpressions.RegexMatchTimeoutException] { })
    if (-not $rows.Count) {
        $plain = ($Text -replace '\\+(["''])', '$1') -replace '\s+', ' '
        $rows = @(foreach ($match in [regex]::Matches($plain, 'Resource [''"`]?(?<name>[^''"`\s]+)[''"`]? was disallowed by policy\.(?<rest>.*?)(?=Resource [''"`]?[^''"`\s]+[''"`]? was disallowed by policy|$)')) {
                $rest = $match.Groups['rest'].Value
                $first = { param($Pattern) [regex]::Match($rest, $Pattern).Groups[1].Value }
                [pscustomobject]@{
                    Resource = $match.Groups['name'].Value; Reason = (& $first "Reasons: '(.+?)'\. See error details"); Policy = (& $first '"policyAssignment" ?: ?\{ ?"name" ?: ?"([^"]+)"')
                    AssignmentId = (& $first '"policyAssignment" ?: ?\{[^}]*?"id" ?: ?"([^"]+)"'); DefinitionId = (& $first '"policyDefinition" ?: ?\{[^}]*?"id" ?: ?"([^"]+)"'); Conditions = @()
                }
            })
    }
    # The same refusal can come several times, with and without what it compared. One policy can also be assigned once for each tag.
    $rows | Group-Object { "$($_.Resource)|$($_.Policy)|$($_.Reason)" } | ForEach-Object {
        $known = @($_.Group | Where-Object { $_.Conditions.Count } | Group-Object { ($_.Conditions | ForEach-Object { "$($_.Field) $($_.Operator) $($_.Values)" }) -join '|' } | ForEach-Object { $_.Group[0] })
        if ($known.Count) { $known } else { $_.Group[0] }
    }
}

function Add-Rule($Violation) {
    # With only the names of the policy, its own rule says what it checks, if this account can read it.
    $read = { param($Id) if ($Id -match '^/[^?#"]+$') { Read-Arm "$($Id.Replace(' ', '%20'))?api-version=2023-04-01" } }
    $definition = & $read $Violation.DefinitionId
    if (-not $definition) { return }
    $assignment = & $read $Violation.AssignmentId
    $values = @{}
    foreach ($item in $definition.properties.parameters.PSObject.Properties | Where-Object { $_ }) { $values[$item.Name] = $item.Value.defaultValue }
    foreach ($item in $assignment.properties.parameters.PSObject.Properties | Where-Object { $_ }) { $values[$item.Name] = $item.Value.value }
    # The parameters are written with their values before the conditions are read.
    $known = {
        param($Node)
        if ($Node -is [array]) { return , @($Node | ForEach-Object { & $known $_ }) }
        if ($Node -is [string] -and $Node -match "^\[parameters\('([^']+)'\)\]$") { return , $values[$Matches[1]] }
        if ($Node -is [string] -and $Node -match "tags\[.*parameters\('([^']+)'\)") { return "tags[$($values[$Matches[1]])]" }
        if ($Node -isnot [pscustomobject]) { return $Node }
        $copy = [ordered]@{}
        foreach ($property in $Node.PSObject.Properties) { $copy[$property.Name] = & $known $property.Value }
        [pscustomobject] $copy
    }
    $Violation.Conditions = @(Get-RuleCondition (& $known $definition.properties.policyRule.if) $false)
    if (-not $Violation.Reason) { $Violation.Reason = "$($assignment.properties.nonComplianceMessages.message | Where-Object { $_ } | Select-Object -First 1)" }
}

function Resolve-Violation($Violation) {
    # What has to change: a tag, the region, a name or something else. The fields of the rule say it, never the words of the reason,
    # which can be in any language.
    if (-not $Violation.Conditions.Count) { Add-Rule $Violation }
    $tag = '^tags[\[.][''"]?([^''"\]]+)'
    $values = { param($Pattern, $Accepts) $Violation.Conditions | Where-Object { $_.Field -match $Pattern -and $_.Accepts -eq $Accepts -and $_.Operator -ne 'exists' } | ForEach-Object Values | Select-Object -Unique }
    $fields = @($Violation.Conditions | ForEach-Object Field)
    $tags = @($fields | Where-Object { $_ -match $tag } | ForEach-Object { [regex]::Match($_, $tag).Groups[1].Value } | Select-Object -Unique)
    $settings = 'resourceGroup', 'agentName', 'identityName', 'workspaceName', 'appInsightsName'
    $names = @($form.resourceGroup, $form.agentName) + @(Get-ResourceName $settings[2..4])
    $which = @(0..4 | Where-Object { $Violation.Resource -like $names[$_] })
    [pscustomobject]@{
        Kind = $(if ($tags.Count) { 'tag' } elseif ($fields -contains 'location') { 'region' } elseif ($fields -contains 'name') { 'name' } elseif ($fields.Count) { 'other' } else { 'unknown' })
        Resource = $Violation.Resource; Policy = $Violation.Policy; Reason = $Violation.Reason
        Setting = $(if ($which.Count) { $settings[$which[0]] } else { 'resourceGroup' }); Label = $(if ($which.Count) { "label.$($settings[$which[0]])" } else { 'label.other' })
        Tags = $tags; Wrong = @($tags | Where-Object { $_ -in $form.tags.Keys }); Values = @(& $values $tag $true); Names = @(& $values '^name$' $true)
        Regions = @(& $values '^location$' $true | Where-Object { $_ -ne 'global' } | ForEach-Object { Format-SreRegion $_ })
        NotRegions = @(& $values '^location$' $false | ForEach-Object { Format-SreRegion $_ })
    }
}

function Get-Refusal([string] $Text) {
    $items = @(Get-Violation $Text | ForEach-Object { Resolve-Violation $_ })
    if ($items.Count) { return [pscustomobject]@{ Kind = 'policy'; Items = $items } }
    if ($Text -match "does not have (?:authorization|permission) to perform action '([^']+)' (?:over|at) (?:the )?scope '([^']+)'") { return [pscustomobject]@{ Kind = 'permission'; Items = @(); Action = $Matches[1]; Scope = $Matches[2] } }
    [pscustomobject]@{ Kind = 'other'; Items = @(); Text = $(if ($Text.Length -gt 2500) { $Text.Substring(0, 2500) + ' ...' } else { $Text }) }
}

function Get-RefusalText($Item) {
    # One refused resource, in a few words.
    $what = switch ($Item.Kind) {
        'tag' { if ($Item.Wrong.Count) { Get-Text 'refusal.tag.wrong' ($Item.Wrong -join ', ') } else { Get-Text 'refusal.tag' ($Item.Tags -join ', ') } }
        'region' { Get-Text 'refusal.region' (Get-RegionText $form.location) }
        'name' { Get-Text 'refusal.name' }
        default { Get-Text 'refusal.rule.other' }
    }
    "$(Get-Text $Item.Label) $($Item.Resource): $what"
}

function Write-Refusal($Refusal) {
    # What Azure did not accept, the rule and what the rule accepts.
    Show-Title "refusal.$($Refusal.Kind)" (Get-Text $(if ($form.Partial) { 'refusal.partial' } else { 'refusal.nothing' })) Yellow
    if ($Refusal.Kind -eq 'permission') { Show-Text 'refusal.permission.what' $Refusal.Action, $Refusal.Scope }
    elseif ($Refusal.Kind -eq 'other') { Write-Host $Refusal.Text }
    foreach ($item in $Refusal.Items) {
        Show-Note "$(Get-RefusalText $item)."
        if ($item.Policy) { Show-Text 'refusal.policy.name' $item.Policy }
        if ($item.Reason) { Show-Text 'refusal.reason' $item.Reason }
        if ($item.Values.Count) { Show-Text 'refusal.accepts' ($item.Values -join ', ') }
        if ($item.Names.Count) { Show-Text 'refusal.accepts' ($item.Names -join ', ') }
        if ($item.Regions.Count) { Show-Text 'refusal.accepts' (@($item.Regions | ForEach-Object { Get-RegionText $_ }) -join ', ') }
        elseif ($item.NotRegions.Count) { Show-Text 'refusal.forbids' (@($item.NotRegions | ForEach-Object { Get-RegionText $_ }) -join ', ') }
    }
}

function Add-RefusalProblem($Refusal) {
    # The same, for the list of what is missing.
    switch ($Refusal.Kind) {
        'policy' {
            $mine = $Refusal.Items | Where-Object Kind -in 'tag', 'region', 'name'
            Add-Problem (Get-Text 'refusal.problem' (@($Refusal.Items | ForEach-Object { Get-RefusalText $_ } | Select-Object -Unique) -join '; ')) (Get-Text $(if ($mine) { 'who.policy' } else { 'who.policy.team' }))
        }
        'permission' { Add-Problem (Get-Text 'refusal.permission.what' $Refusal.Action, $Refusal.Scope) (Get-Text 'who.platform') }
        default { Add-Problem (Get-Text 'refusal.other.problem') (Get-Text 'who.other') }
    }
}
