# Hey Claude skill: today's or tomorrow's weather as one spoken sentence (wttr.in, no API key).
# Your city goes in config.json next to this script (see config.example.json; config.json is git-ignored):
#   {"location": "Denver, CO", "units": "F"}      units: F or C
# Without it, wttr.in guesses the location from your internet connection.
param([string]$Day)
$ErrorActionPreference = 'Stop'
$loc = ''; $units = 'F'
$cfg = Join-Path $PSScriptRoot 'config.json'
if (Test-Path $cfg) {
  $c = Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json
  if ($c.location) { $loc = [string]$c.location }
  if ($c.units -eq 'C') { $units = 'C' }
}
$i = 0; $label = 'Today'
if ($Day -match 'tomorrow') { $i = 1; $label = 'Tomorrow' }
$w = Invoke-RestMethod ("https://wttr.in/" + [uri]::EscapeDataString($loc) + "?format=j1") -TimeoutSec 10
$d = $w.weather[$i]
$place = if ($loc) { $loc -replace ',.*$', '' } else { $w.nearest_area[0].areaName[0].value }
$hi = $d."maxtemp$units"; $lo = $d."mintemp$units"; $now = $w.current_condition[0]."temp_$units"
$descs = $d.hourly | ForEach-Object { $_.weatherDesc[0].value.Trim().ToLower() } | Select-Object -Unique
$cond = ($descs | Select-Object -First 2) -join ' to '
$rain = ($d.hourly | Measure-Object -Property chanceofrain -Maximum).Maximum
$text = "$label in ${place}: high of $hi, low of $lo, $cond"
if ($i -eq 0) { $text = "It's $now degrees now. " + $text }
if ([int]$rain -ge 30) { $text += ", with up to a $rain percent chance of rain" }
"$text."
