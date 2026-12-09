$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public static class K{[DllImport("user32.dll")]public static extern void keybd_event(byte v,byte s,uint f,UIntPtr e);}'
function Get-Title { (Get-Process Spotify -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle } | Select-Object -First 1).MainWindowTitle }
if (-not (Get-Process Spotify -ErrorAction SilentlyContinue)) { Start-Process spotify:; Start-Sleep 6 }
$t = Get-Title
if ($t -and $t -notmatch '^Spotify') { Write-Output "already playing"; exit 0 }
[K]::keybd_event(0xB3,0,0,[UIntPtr]::Zero); [K]::keybd_event(0xB3,0,2,[UIntPtr]::Zero)
Start-Sleep 2
$t = Get-Title
if ($t -and $t -notmatch '^Spotify') { Write-Output "playing" } else { Write-Output "pressed play" }
