param([int]$code)
$ErrorActionPreference = 'Stop'
(New-Object -ComObject WScript.Shell).SendKeys([char]$code)
