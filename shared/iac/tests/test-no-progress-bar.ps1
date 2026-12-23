#Requires -Version 7.0
# Offline check: in Azure Cloud Shell, the progress bar of Invoke-WebRequest makes a large answer many times slower. The
# scripts turn it off for themselves and leave the session of the person as it was. The only web server is in this process.
#
#   pwsh -NoProfile -File shared/iac/tests/test-no-progress-bar.ps1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot | Split-Path | Split-Path | Split-Path

function Assert-True([bool] $Condition, [string] $Message) { if (-not $Condition) { throw "FAILED: $Message" } }

$listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
$listener.Start()
$uri = "http://127.0.0.1:$($listener.LocalEndpoint.Port)/"
$server = Start-ThreadJob -ArgumentList $listener {
    param($listener)
    $body = [Text.Encoding]::ASCII.GetBytes('{"value":"' + 'x' * 300000 + '"}')
    $head = [Text.Encoding]::ASCII.GetBytes("HTTP/1.1 200 OK`r`nContent-Type: application/json`r`nContent-Length: $($body.Length)`r`nConnection: close`r`n`r`n")
    while ($true) {
        $client = $listener.AcceptTcpClient()
        $stream = $client.GetStream()
        $null = $stream.Read([byte[]]::new(8192), 0, 8192)
        $stream.Write($head, 0, $head.Length)
        $stream.Write($body, 0, $body.Length)
        $client.Close()
    }
}
$session = [PowerShell]::Create()
try {
    $run = {
        param([string] $Code)
        $session.Commands.Clear()
        $session.Streams.ClearStreams()
        $out = $session.AddScript($Code).Invoke()
        Assert-True (-not $session.HadErrors) "$Code $($session.Streams.Error)"
        [pscustomobject]@{ Out = $out[0]; Bars = $session.Streams.Progress.Count }
    }
    $engine = & $run "Import-Module '$(Join-Path $root 'shared/iac/SreAgentCase.psm1')' -Force; (Invoke-SreRest GET '$uri' 'token').Data.value.Length"
    Assert-True ($engine.Out -eq 300000 -and $engine.Bars -eq 0) "the engine drew $($engine.Bars) progress records for $($engine.Out) characters"
    $own = & $run "(Invoke-WebRequest '$uri').Content.Length; `$ProgressPreference"
    Assert-True ($own.Bars -gt 0) 'the session of the person must keep its progress bar'
} finally {
    $session.Dispose()
    $listener.Stop()
    Remove-Job $server -Force
}

# The scripts that call the web by themselves, outside the engine, and can bring large answers.
$scripts = @(Get-ChildItem $root -Recurse -Filter deploy.ps1 | Where-Object { $_.Directory.Name -eq 'iac' }) + @(Get-Item (Join-Path $root '11-fabric-finops-chargeback/grant-fabric-finops-access.ps1'))
$own = @($scripts | Where-Object { (Get-Content $_.FullName -Raw) -match 'Invoke-(WebRequest|RestMethod) ' })
Assert-True ($own.Count -ge 3) "only $($own.Count) scripts with their own web calls found"
foreach ($script in $own) {
    Assert-True ((Get-Content $script.FullName -Raw) -match "(?m)^\`$ProgressPreference = ['""]SilentlyContinue['""]") "$($script.FullName) must turn the progress bar off"
}

Write-Output "PASS: the engine and $($own.Count) scripts with their own web calls draw no progress bar; the session keeps it."
