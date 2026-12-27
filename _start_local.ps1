# Local server start (Shadow Hosting) - hidden window, logs to server.log / server_err.log
$root = $PSScriptRoot
$logOut = Join-Path $root 'server.log'
$logErr = Join-Path $root 'server_err.log'

$p = Start-Process python -ArgumentList 'app.py' `
    -WorkingDirectory $root `
    -RedirectStandardOutput $logOut `
    -RedirectStandardError $logErr `
    -PassThru -WindowStyle Hidden

Start-Sleep -Seconds 4
Write-Host "PID: $($p.Id)"
if ($p.HasExited) {
    Write-Host 'EXITED early! err log:'
    Get-Content $logErr -ErrorAction SilentlyContinue | Select-Object -First 15
} else {
    Write-Host "SERVER RUNNING (PID $($p.Id))  ->  http://localhost:15029"
    Get-Content $logOut -ErrorAction SilentlyContinue | Select-Object -Last 6
}
