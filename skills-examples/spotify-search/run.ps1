param([string]$q)
$ErrorActionPreference = 'Stop'
Start-Process ("spotify:search:" + [uri]::EscapeDataString($q))
Write-Output "ok"
