param([string]$state)
$ErrorActionPreference = 'Stop'
$path = Join-Path $PSScriptRoot '..\..\settings.json'
$path = (Resolve-Path $path).Path
$json = Get-Content -Raw -Encoding UTF8 $path | ConvertFrom-Json
if ($state -notin @('on','off')) { throw 'state must be on or off' }
$value = ($state -eq 'on')
if ($json.PSObject.Properties.Name -contains 'voice_match') {
    $json.voice_match = $value
} else {
    $json | Add-Member -NotePropertyName voice_match -NotePropertyValue $value
}
$text = $json | ConvertTo-Json -Depth 5
[System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
Write-Output $state
