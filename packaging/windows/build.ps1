# Build the Windows installer: dist\Spoolmill-Setup-<version>.exe
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Needs: Inno Setup 6 (iscc), internet. Bundles its own Python, so the PC needs nothing installed.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
$Version = ([regex]'__version__ = "(.+?)"').Match((Get-Content "$Root\app\__init__.py" -Raw)).Groups[1].Value
$Work = Join-Path $Root 'build\windows'
$Stage = Join-Path $Work 'stage'
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
New-Item -ItemType Directory -Force -Path $Stage, "$Root\dist" | Out-Null

# 1. A private Python (python-build-standalone, the same builds uv uses)
$headers = @{ 'User-Agent' = 'printfarm-build' }
if ($env:GITHUB_TOKEN) { $headers['Authorization'] = "Bearer $env:GITHUB_TOKEN" }
$rel = Invoke-RestMethod -Headers $headers 'https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest'
$asset = $rel.assets | Where-Object { $_.name -match '^cpython-3\.12\.\d+\+\d+-x86_64-pc-windows-msvc-install_only\.tar\.gz$' } | Select-Object -First 1
if (-not $asset) { throw 'No Windows Python found in the latest python-build-standalone release' }
Write-Host "Python: $($asset.name)"
Invoke-WebRequest -Headers @{ 'User-Agent' = 'printfarm-build' } $asset.browser_download_url -OutFile "$Work\python.tar.gz"
tar -xzf "$Work\python.tar.gz" -C $Stage     # -> stage\python
$Py = "$Stage\python\python.exe"
& $Py -m pip install --quiet --disable-pip-version-check --no-warn-script-location -r "$Root\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }

# 2. Spoolmill itself
New-Item -ItemType Directory -Force -Path "$Stage\printfarm" | Out-Null
Copy-Item -Recurse "$Root\app", "$Root\run.py", "$Root\requirements.txt" "$Stage\printfarm\"
Get-ChildItem -Recurse -Directory -Filter __pycache__ $Stage | Remove-Item -Recurse -Force
Copy-Item "$PSScriptRoot\start.cmd", "$PSScriptRoot\service.ps1", "$PSScriptRoot\update.ps1" $Stage
# icon from the app's own picture
& $Py -m pip install --quiet --disable-pip-version-check pillow --target "$Work\pil" | Out-Null
$env:PYTHONPATH = "$Work\pil"
& $Py -c "from PIL import Image; Image.open(r'$Root\app\static\pwa\icon-512.png').save(r'$Stage\spoolmill.ico', sizes=[(16,16),(32,32),(48,48),(256,256)])"
Remove-Item Env:\PYTHONPATH

# 3. The installer
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
& $iscc /Q "/DAppVersion=$Version" "/DSrc=$Stage" "/O$Root\dist" "$PSScriptRoot\spoolmill.iss"
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed' }
# its SHA-256 beside it, for "Update now" (GitHub also keeps a digest of every release file)
$Exe = "$Root\dist\Spoolmill-Setup-$Version.exe"
"$((Get-FileHash -Algorithm SHA256 $Exe).Hash.ToLower())  Spoolmill-Setup-$Version.exe" |
  Set-Content -Encoding ascii -NoNewline "$Exe.sha256"
Write-Host "Built dist\Spoolmill-Setup-$Version.exe"
