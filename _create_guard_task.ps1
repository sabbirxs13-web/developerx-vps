# Developer X - create the 1-minute self-healing guard task (HIDDEN)
# Runs wscript.exe + _guard_hidden.vbs, so Task Scheduler never flashes a console window.
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbs = Join-Path $dir '_guard_hidden.vbs'
if (-not (Test-Path $vbs)) { Write-Host "missing: $vbs"; exit 1 }

$action   = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('//B //Nologo "' + $vbs + '"')
$trigger  = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'DevXGuard' -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null

Write-Host '--- verify ---'
$t = Get-ScheduledTask -TaskName 'DevXGuard'
Write-Host ('Action : ' + $t.Actions[0].Execute + ' ' + $t.Actions[0].Arguments)
Write-Host ('State  : ' + $t.State)
