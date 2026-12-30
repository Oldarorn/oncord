# SPDX-License-Identifier: GPL-3.0-or-later
# Builds dist\oncord.exe, dist\oncord-proxy.exe and the folder they share, dist\proxy, with PyInstaller. First: pip
# install -r requirements.txt -r requirements-windows.txt
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

# oncord.exe compares them at each start
New-Item -ItemType Directory -Force build | Out-Null
Remove-Item build\hooks.sha256 -ErrorAction SilentlyContinue
$hooks = @("oncord.dll", "oncord-inject.exe", "oncord-arm64.dll", "oncord-inject-arm64.exe" | Where-Object { Test-Path "windows\$_" })
if ($hooks) {
    $hooks | ForEach-Object { "$((Get-FileHash -Algorithm SHA256 "windows\$_").Hash.ToLower())  $_" } |
        Set-Content -Encoding ascii build\hooks.sha256
} else { Write-Warning "no hooks in windows\: this oncord.exe won't notice files of another version" }

pyinstaller --noconfirm windows\oncord.spec
if ($LASTEXITCODE) { exit $LASTEXITCODE }
foreach ($name in "proxy", "oncord.exe", "oncord-proxy.exe") {
    if (Test-Path "dist\$name") { Remove-Item -Recurse -Force "dist\$name" }
    Move-Item "dist\oncord\$name" "dist\$name"
}
Remove-Item dist\oncord
# in the shared folder: the setup installs it as it is
python tools\ci\licences.py dist\proxy
if ($LASTEXITCODE) { exit $LASTEXITCODE }
powershell -ExecutionPolicy Bypass -File tests\windows\package.ps1 dist
if ($LASTEXITCODE) { exit $LASTEXITCODE }
