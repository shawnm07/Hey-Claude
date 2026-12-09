param([string]$state = 'on')
$ErrorActionPreference = 'Stop'
Add-Type -Namespace K -Name N -MemberDefinition '[DllImport("user32.dll")] public static extern short GetKeyState(int k); [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);'
$vk = 0x90
$want = ($state -notmatch 'off')
$is = ([K.N]::GetKeyState($vk) -band 1) -eq 1
if ($is -ne $want) {
  [K.N]::keybd_event($vk, 0, 0, [UIntPtr]::Zero)
  [K.N]::keybd_event($vk, 0, 2, [UIntPtr]::Zero)
  Start-Sleep -Milliseconds 150
}
$now = ([K.N]::GetKeyState($vk) -band 1) -eq 1
if ($now -ne $want) { exit 1 }
if ($now) { 'on' } else { 'off' }
