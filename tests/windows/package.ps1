# SPDX-License-Identifier: GPL-3.0-or-later
# What windows\build.ps1 made: everything is there, nothing that oncord doesn't use, and each program says what it is.
# powershell -File tests\windows\package.ps1 dist
param([Parameter(Mandatory)][string]$Dist)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$version = (Get-Content "$root\VERSION").Trim()

foreach ($f in "oncord.exe", "oncord-proxy.exe", "proxy\python314.dll", "proxy\VERSION", "proxy\core\oncord.py", "proxy\assets", "proxy\LICENSE.txt", "proxy\THIRD-PARTY.txt") {
    if (-not (Test-Path "$Dist\$f")) { throw "$f is missing" }
}
$all = Get-ChildItem -Recurse -File "$Dist\proxy"
$unused = $all | Where-Object { $_.Name -match "divert.*\.(dll|sys|lib)$" -or $_.Extension -in ".exe", ".sys" }
if ($unused) { throw "programs and drivers that oncord doesn't use: $($unused.FullName)" }
if (Get-ChildItem "$Dist\proxy\plugins\*\test*.py") { throw "the plugins' tests are in it" }

foreach ($f in "oncord.exe", "oncord-proxy.exe") {
    $says = (Get-Item "$Dist\$f").VersionInfo
    if ($says.ProductName -ne "oncord" -or $says.CompanyName -ne "orqz" -or $says.ProductVersion -ne $version -or
        $says.OriginalFilename -ne $f -or -not $says.FileDescription -or $says.Comments -notmatch "github.com/orqz/oncord") {
        throw "$f doesn't say what it is: $($says | Format-List | Out-String)"
    }
}
# Both start. The proxy gets folders of its own, loads every plugin and answers; it isn't asked for anything of Discord's.
$try = Join-Path ([IO.Path]::GetTempPath()) "oncord-package-test"
if (Test-Path $try) { Remove-Item -Recurse -Force $try }
New-Item -ItemType Directory "$try\log" | Out-Null
$ours = @{ LOCALAPPDATA = "$try\local"; XDG_CONFIG_HOME = "$try\config"; XDG_DATA_HOME = "$try\data"; XDG_CACHE_HOME = "$try\cache"
    ONCORD_DATA_DIR = "$try\log"; ONCORD_NO_DIALOG = "1"; ONCORD_NO_UPDATE = "1"; ONCORD_NO_NATIVE_BRIDGE = "1"
    ONCORD_PROXY_CHILD = "1" }   # the proxy itself, not the one that watches it
foreach ($name in $ours.Keys) { Set-Item "env:$name" $ours[$name] }
function Start-It($file, $with) {
    $p = Start-Process -PassThru -WindowStyle Hidden "$Dist\$file" $with -RedirectStandardOutput "$try\$file.txt" -RedirectStandardError "$try\$file.err.txt"
    $null = $p.Handle   # or ExitCode stays empty
    $p
}
function Said($file) { "$(Get-Content -Raw "$try\$file.txt", "$try\$file.err.txt")" }

$p = Start-It "oncord.exe" "status"
if (-not $p.WaitForExit(60000)) { $p.Kill(); throw "oncord.exe didn't end" }
if ($p.ExitCode -or (Said "oncord.exe") -notmatch "oncord: ") { throw "oncord.exe doesn't start ($($p.ExitCode)): $(Said "oncord.exe")" }

$free = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback, 0)
$free.Start(); $port = $free.LocalEndpoint.Port; $free.Stop()
$p = Start-It "oncord-proxy.exe" "--listen-host", "127.0.0.1", "--set", "confdir=$try\mitmproxy", "--mode", "reverse:https://discord.com@$port", "--set", "keep_host_header=true", "--set", "connection_strategy=lazy"
$code = "000"
for ($i = 0; $i -lt 60 -and $code -eq "000" -and -not $p.HasExited; $i++) {
    Start-Sleep 1
    $code = & curl.exe -s -m 5 -o NUL -w "%{http_code}" -H "Host: cdn.discordapp.com" "http://127.0.0.1:$port/oncord/ready"
}
if (-not $p.HasExited) { $p.Kill(); $p.WaitForExit() }
if ($code -eq "000") { throw "oncord-proxy.exe doesn't start: $(Said "oncord-proxy.exe")" }
$folders = @(Get-ChildItem "$Dist\proxy\plugins\*\plugin.py").Count
$loaded = @(Select-String "plugin loaded:|\(not on windows\)" "$try\log\oncord.log").Count
if ($loaded -ne $folders) { throw "$loaded of $folders plugins loaded: $(Get-Content -Raw "$try\log\oncord.log")" }
Remove-Item -Recurse -Force $try -ErrorAction SilentlyContinue

$size = (@(Get-Item "$Dist\oncord.exe", "$Dist\oncord-proxy.exe") + $all | Measure-Object Length -Sum).Sum
Write-Host "package ok, both programs start and $folders plugins load: $($all.Count + 2) files, $([math]::Round($size / 1MB, 1)) MB"
