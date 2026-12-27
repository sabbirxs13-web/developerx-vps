# Shadow Hosting - Task Scheduler setup (HIDDEN launcher: wscript.exe + _run_srv_hidden.vbs)
# Usage: _create_task.ps1 -StartTime HH:mm   (optional one-time start)
param([string]$StartTime = '')
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbs = Join-Path $dir '_run_srv_hidden.vbs'
if (-not (Test-Path $vbs)) { Write-Host "missing: $vbs"; exit 1 }

$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('//B //Nologo "' + $vbs + '"')

if ($StartTime) {
    $at = [datetime]::ParseExact($StartTime, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)
    if ($at -lt (Get-Date)) { $at = $at.AddDays(1) }
    Register-ScheduledTask -TaskName 'ShadowHostingPanel' -Action $action `
        -Trigger (New-ScheduledTaskTrigger -Once -At $at) -Force | Out-Null
}

Register-ScheduledTask -TaskName 'ShadowHostingPanelAuto' -Action $action `
    -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Force | Out-Null

Write-Host '--- verify ---'
foreach ($n in @('ShadowHostingPanel', 'ShadowHostingPanelAuto')) {
    $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
    if ($t) { Write-Host ($n + ' : ' + $t.Actions[0].Execute + ' ' + $t.Actions[0].Arguments) }
}
