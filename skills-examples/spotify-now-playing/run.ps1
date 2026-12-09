$ErrorActionPreference = 'Stop'
$p = Get-Process Spotify -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle } | Select-Object -First 1
if (-not $p) { Write-Output "Spotify isn't open."; exit 0 }
$t = $p.MainWindowTitle
if ($t -match '^Spotify') { Write-Output "Nothing is playing right now." } else { Write-Output "Playing $($t -replace ' - ', ' by ' -replace '^(.*) by (.*)$','$2 - $1' )" }
