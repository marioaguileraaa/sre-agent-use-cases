#Requires -Version 7.0
# What the installer writes and how it asks. Every text is in texts/<language>.json.

function Get-Text([string] $Key, [object[]] $Values) {
    if (-not $texts.ContainsKey($Key)) { throw "Missing text: $Key" }
    if ($null -eq $Values) { $texts[$Key] } else { $texts[$Key] -f $Values }
}

function Get-CountText([string] $Key, [int] $Count) { Get-Text "$Key.$(if ($Count -eq 1) { 'one' } else { 'many' })" $Count }

function Write-Row([string] $Label, [int] $Width, [string] $Value, [string] $Color) {
    # A label and its value. A long value goes on in the next line, under itself.
    $look = if ($Color) { @{ ForegroundColor = $Color } } else { @{} }
    $screen = try { $Host.UI.RawUI.WindowSize.Width } catch { 0 }
    $room = if ($screen -gt $Width + 40) { [Math]::Min($screen, 130) - $Width - 4 } else { [int]::MaxValue }
    $line = ''
    foreach ($word in $Value -split ' ') {
        if ($line -and $line.Length + 1 + $word.Length -gt $room) { Write-Host "   $($Label.PadRight($Width))$line" @look; $Label, $line = '', $word }
        elseif ($line) { $line += " $word" }
        else { $line = $word }
    }
    Write-Host "   $($Label.PadRight($Width))$line" @look
}

function Write-Table([System.Collections.IDictionary] $Rows) {
    $width = ($Rows.Keys | ForEach-Object { (Get-Text $_).Length } | Measure-Object -Maximum).Maximum + 3
    foreach ($key in $Rows.Keys) {
        $label = Get-Text $key
        foreach ($value in @($Rows[$key])) { Write-Row $label $width $value; $label = '' }
    }
}

function Show-Text([string] $Key, [object[]] $Values, [string] $Color) { Write-Row '' 0 (Get-Text $Key $Values) $Color }

function Show-Title([string] $Key, [object[]] $Values, [string] $Color = 'Cyan') { Write-Host "`n$(Get-Text $Key $Values)" -ForegroundColor $Color }

function Show-Note([string] $Text) { Write-Row '!' 2 $Text Yellow }

function Join-Some([string[]] $Names) {
    if ($Names.Count -le 4) { return $Names -join ', ' }
    "$(($Names | Select-Object -First 4) -join ', '), $(Get-Text 'list.more' ($Names.Count - 4))"
}

function Read-Answer([string] $Prompt) {
    # Q ends in every question. So does a window where nobody can type.
    $answer = Read-Host "   $Prompt"
    if ($null -eq $answer -or $answer.Trim() -eq 'Q') { throw [OperationCanceledException]::new() }
    $answer.Trim()
}

function Read-Yes([string] $Key, [object[]] $Values) {
    # Enter is yes.
    $yes, $no = (Get-Text 'key.yes'), (Get-Text 'key.no')
    while ($true) {
        $answer = Read-Answer "$(Get-Text $Key $Values) $yes/$no [$yes]"
        if (-not $answer -or $answer.StartsWith($yes, 'OrdinalIgnoreCase')) { return $true }
        if ($answer.StartsWith($no, 'OrdinalIgnoreCase')) { return $false }
    }
}

function Select-Row {
    # Asks for rows of a list, by number or by name, and gives their positions. Part of a name is enough when only one has it; if not,
    # it shows the ones that have it. Enter gives $Usual, and $Word, another answer that is valid, gives -1.
    param([string] $Prompt, [string[]] $Names, [string[]] $Rows = $Names, [int[]] $Usual, [string] $Word, [switch] $Many)
    $longest = 15    # a longer list would push the question off the screen
    $show = { param($Positions) foreach ($i in $Positions) { Write-Row "$("$($i + 1)".PadLeft(3))" 5 $Rows[$i] } }
    if ($Names.Count -gt $longest) { Show-Text 'list.long' $Names.Count } elseif ($Names.Count) { & $show (0..($Names.Count - 1)) }
    while ($true) {
        $answer = Read-Answer $Prompt
        if (-not $answer) { return $Usual }
        if ($Word -and $answer -eq $Word) { return -1 }
        $numbers = @(if ($Many) { $answer -split '[,;\s]+' | Where-Object { $_ } } else { $answer })
        if (-not ($numbers | Where-Object { $_ -notmatch '^\d{1,4}$' -or [int] $_ -lt 1 -or [int] $_ -gt $Names.Count })) {
            return $numbers | ForEach-Object { [int] $_ - 1 } | Select-Object -Unique
        }
        $same = @(for ($i = 0; $i -lt $Names.Count; $i++) { if ($Names[$i] -eq $answer) { $i } })
        if ($same.Count -eq 1) { return $same }
        $found = @(for ($i = 0; $i -lt $Names.Count; $i++) { if ($Names[$i].Contains($answer, 'OrdinalIgnoreCase')) { $i } })
        if ($found.Count -eq 1 -and -not $Many) { return $found }
        if (-not $found.Count) { Show-Note (Get-Text 'list.none' $answer) }
        elseif ($found.Count -gt $longest) { Show-Text 'list.many' $found.Count }
        else { & $show $found }
    }
}
