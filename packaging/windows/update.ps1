# Spoolmill on Windows: install a new version that Spoolmill downloaded and checked itself ("Update now").
#   update.ps1 -Launch -Installer <Setup.exe> -Data <data folder> -App <install folder>
#     Spoolmill calls this. It registers the scheduled task "Spoolmill Update" (SYSTEM, no window) that runs this
#     script again without -Launch, starts it and returns at once. A task of its own, because the installer stops the
#     Spoolmill process (and so anything started by it).
#   update.ps1 -Installer ... -Data ... -App ...
#     Runs the installer silently. It stops Spoolmill, replaces the files and starts the new version (its [Run]
#     section calls service.ps1 install). If it fails, the old Spoolmill is started again, and the result file tells
#     it why, so the page can say so.
param(
  [Parameter(Mandatory = $true)][string]$Installer,
  [Parameter(Mandatory = $true)][string]$Data,
  [Parameter(Mandatory = $true)][string]$App,
  [switch]$Launch
)
$ErrorActionPreference = 'Stop'
$Task = 'Spoolmill Update'
$Result = Join-Path $Data 'windows-update-result.json'

function Write-Result([bool]$Ok, $Code, [string]$Message) {
  @{ ok = $Ok; code = $Code; message = $Message; at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } |
    ConvertTo-Json | Set-Content -Encoding UTF8 -Path $Result
}

if ($Launch) {
  Remove-Item $Result -ErrorAction SilentlyContinue
  $arg = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Installer `"$Installer`" -Data `"$Data`" -App `"$App`""
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg -WorkingDirectory $Data
  $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
  Register-ScheduledTask -TaskName $Task -Description 'Spoolmill: installs a new version (started by "Update now").' `
    -Action $action -Principal $principal -Settings $settings -Force | Out-Null
  Start-ScheduledTask -TaskName $Task
  exit 0
}

Start-Transcript -Append -Path (Join-Path $Data 'update.log') | Out-Null
$code = -1
try {
  Start-Sleep -Seconds 3   # let Spoolmill tell the browser that the update starts
  $log = Join-Path (Split-Path $Installer) 'setup.log'
  $p = Start-Process -FilePath $Installer -Wait -PassThru `
    -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', "/LOG=`"$log`""
  $code = $p.ExitCode
  Write-Host "Installer exit code: $code"
} catch {
  Write-Host "Installer could not run: $_"
}
if ($code -eq 0) {
  Write-Result $true 0 ''
} else {
  Write-Result $false $code 'installer failed'
  # Start the old Spoolmill again (the installer may have stopped it), so it can tell what happened
  $svc = Join-Path $App 'service.ps1'
  if (Test-Path $svc) { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $svc stop }
  Start-ScheduledTask -TaskName 'Spoolmill' -ErrorAction SilentlyContinue
}
Stop-Transcript | Out-Null
