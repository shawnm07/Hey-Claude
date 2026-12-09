$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path   # the Hey Claude folder
& (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $root 'clock.py') 'show my timers'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
