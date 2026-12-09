$ErrorActionPreference = 'Stop'
Add-Type 'using System;using System.Runtime.InteropServices;public class MC{[DllImport("user32.dll")]public static extern bool ShowWindow(IntPtr h,int c);[DllImport("user32.dll")]public static extern bool SetForegroundWindow(IntPtr h);}'
function Get-Chat { Get-Process | Where-Object { $_.ProcessName -like 'pythonw*' -and $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -in @('Hey Claude','tk') } | Select-Object -First 1 }
$p = Get-Chat
if (-not $p) {
  $exe = Join-Path $PSScriptRoot '..\..\..\launcher\HeyClaude.exe'   # the taskbar app opens the chat
  if (-not (Test-Path $exe)) { Write-Error 'Open the chat first (the launcher app is not built).'; exit 1 }
  Start-Process $exe
  for ($i = 0; $i -lt 20 -and -not $p; $i++) { Start-Sleep -Milliseconds 500; $p = Get-Chat }
}
if (-not $p) { Write-Error 'chat window not found'; exit 1 }
[MC]::ShowWindow($p.MainWindowHandle, 9) | Out-Null
[MC]::ShowWindow($p.MainWindowHandle, 3) | Out-Null
[MC]::SetForegroundWindow($p.MainWindowHandle) | Out-Null
'ok'
