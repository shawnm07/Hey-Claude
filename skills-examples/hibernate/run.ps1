# Hey Claude skill: hibernate the computer now.
$ErrorActionPreference = 'Stop'
& shutdown.exe /h
if ($LASTEXITCODE -ne 0) { throw "Hibernate failed (exit code $LASTEXITCODE)." }
