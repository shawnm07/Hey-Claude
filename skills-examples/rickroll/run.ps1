# Hey Claude skill: ad-free Rickroll on a local page where the video fills the screen, browser also F11 full screen.
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;using System.Runtime.InteropServices;
public static class W{
 [StructLayout(LayoutKind.Sequential)]public struct R{public int l,t,r,b;}
 [DllImport("user32.dll")]public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")]public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")]public static extern bool GetWindowRect(IntPtr h,out R r);
 [DllImport("user32.dll")]public static extern bool SetCursorPos(int x,int y);
 [DllImport("user32.dll")]public static extern void mouse_event(uint f,uint x,uint y,uint d,UIntPtr e);
}
'@
[W]::SetProcessDPIAware() | Out-Null
Start-Process msedge.exe ([uri](Join-Path $PSScriptRoot 'page.html')).AbsoluteUri
Start-Sleep -Seconds 4
(New-Object -ComObject WScript.Shell).SendKeys('{F11}')
Start-Sleep -Seconds 2
$r = New-Object W+R
[W]::GetWindowRect([W]::GetForegroundWindow(), [ref]$r) | Out-Null
$x = [int](($r.l + $r.r) / 2); $y = [int]($r.t + 0.9 * ($r.b - $r.t))
[W]::SetCursorPos($x, $y) | Out-Null
foreach ($i in 1..1) { [W]::mouse_event(2,0,0,0,[UIntPtr]::Zero); [W]::mouse_event(4,0,0,0,[UIntPtr]::Zero); Start-Sleep -Milliseconds 80 }
