# Spoolmill on Windows: install | uninstall | stop | open
#   install    start Spoolmill now and every time Windows starts (a scheduled task running as SYSTEM, no window),
#              and let devices on the home network reach it through Windows Firewall
#   stop       stop it (used before an update)
#   uninstall  stop it and remove the tasks and the firewall rule (your data in C:\ProgramData\Spoolmill stays)
#   open       open Spoolmill in the browser
param([Parameter(Mandatory = $true)][ValidateSet('install', 'uninstall', 'stop', 'open')][string]$Action)
$ErrorActionPreference = 'Continue'
$App = $PSScriptRoot
$Data = Join-Path $env:ProgramData 'Spoolmill'
$Task = 'Spoolmill'
$Python = Join-Path $App 'python\python.exe'
# Spoolmill was called PrintFarm before: on an update its task and firewall rule are removed and its data moves along
if ($Action -eq 'install') {
  $OldName = 'PrintFarm'  # legacy-name
  if (Get-ScheduledTask -TaskName $OldName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $OldName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $OldName -Confirm:$false -ErrorAction SilentlyContinue
  }
  Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($App, 'OrdinalIgnoreCase') } |
    Stop-Process -Force -ErrorAction SilentlyContinue
  Get-NetFirewallRule -DisplayName "$OldName*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  $OldData = Join-Path $env:ProgramData $OldName
  if ((Test-Path $OldData) -and -not (Test-Path $Data)) { Start-Sleep -Seconds 1; Move-Item $OldData $Data }
}
if ($Action -ne 'open') {
  New-Item -ItemType Directory -Force -Path $Data | Out-Null
  Start-Transcript -Append -Path (Join-Path $Data 'install.log') | Out-Null
}

function Stop-Spoolmill {
  Stop-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue
  Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($App, 'OrdinalIgnoreCase') } |
    Stop-Process -Force -ErrorAction SilentlyContinue
  Start-Sleep -Seconds 1
}

function Get-Port {
  $f = Join-Path $Data '.port'
  if (Test-Path $f) { return (Get-Content $f -Raw).Trim() }
  return '80'
}

switch ($Action) {
  'install' {
    New-Item -ItemType Directory -Force -Path $Data | Out-Null
    Stop-Spoolmill
    $taskAction = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$App\start.cmd`"" -WorkingDirectory $App
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
      -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $Task -Description 'Spoolmill: manages your 3D printers. Open http://spoolmill.local' `
      -Action $taskAction -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    # Devices on the home network may connect (any network profile, but only from the local subnet, never the internet)
    Get-NetFirewallRule -DisplayName 'Spoolmill*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName 'Spoolmill' -Direction Inbound -Program $Python -Action Allow -Profile Any `
      -RemoteAddress LocalSubnet | Out-Null
    Remove-Item (Join-Path $Data '.port') -ErrorAction SilentlyContinue
    Start-ScheduledTask -TaskName $Task
  }
  'stop' { Stop-Spoolmill }
  'uninstall' {
    Stop-Spoolmill
    Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName 'Spoolmill Update' -Confirm:$false -ErrorAction SilentlyContinue  # update.ps1
    Get-NetFirewallRule -DisplayName 'Spoolmill*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  }
  'open' {
    # wait until Spoolmill answers (right after installing it takes a few seconds), then open the browser
    for ($i = 0; $i -lt 40; $i++) {
      $port = Get-Port
      try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://localhost:$port/api/info" | Out-Null
        break
      } catch { Start-Sleep -Milliseconds 500 }
    }
    $port = Get-Port
    if ($port -eq '80') { Start-Process 'http://localhost/' } else { Start-Process "http://localhost:$port/" }
  }
}
if ($Action -ne 'open') { Stop-Transcript | Out-Null }
