# Hey Claude skill: lock the computer (same as Windows+L).
$ErrorActionPreference = 'Stop'
Add-Type -Namespace HeyClaude -Name Lock -MemberDefinition '[DllImport("user32.dll", SetLastError=true)] public static extern bool LockWorkStation();'
if (-not [HeyClaude.Lock]::LockWorkStation()) { throw "LockWorkStation failed." }
