<#
.SYNOPSIS
    Smart Hotel Monitoring System (SHMS) - Edge Server PowerShell Launcher

.DESCRIPTION
    Single-command launcher for SHMS Edge Node. Prefers Python 3.11/3.12 when
    creating .venv for widest CUDA PyTorch wheel compatibility, automatically
    syncs dependencies (CUDA PyTorch on NVIDIA GPUs, OpenVINO on Intel CPUs/iGPUs),
    and launches the server.
#>

[CmdletBinding(PositionalBinding=$false)]
param(
    [string]$HostAddress = "0.0.0.0",
    [int]$Port = 8000,
    [string]$Device = "auto",
    [switch]$NoBrowser,
    [switch]$Reload,
    [switch]$Install,
    [Parameter(ValueFromRemainingArguments=$true)]
    [string[]]$ExtraArgs = @()
)

# Accept UNIX-style double-dash flags (e.g. `.\run.ps1 --install --no-browser`)
$ForwardExtras = @()
for ($i = 0; $i -lt $ExtraArgs.Count; $i++) {
    $arg = $ExtraArgs[$i]
    switch ($arg.ToLower()) {
        "--install" { $Install = $true }
        "--force-sync-deps" { $Install = $true }
        "--no-browser" { $NoBrowser = $true }
        "--reload" { $Reload = $true }
        "--host" {
            if ($i + 1 -lt $ExtraArgs.Count) {
                $i++
                $HostAddress = $ExtraArgs[$i]
            }
        }
        "--port" {
            if ($i + 1 -lt $ExtraArgs.Count) {
                $i++
                $Port = [int]$ExtraArgs[$i]
            }
        }
        "--device" {
            if ($i + 1 -lt $ExtraArgs.Count) {
                $i++
                $Device = $ExtraArgs[$i]
            }
        }
        default { $ForwardExtras += $arg }
    }
}
if ([string]::IsNullOrWhiteSpace($HostAddress) -or $HostAddress.StartsWith("-")) {
    $HostAddress = "0.0.0.0"
}

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $ScriptDir

Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host "   SMART HOTEL MONITORING SYSTEM (SHMS) - EDGE NODE LAUNCHER" -ForegroundColor Cyan
Write-Host "========================================================================" -ForegroundColor Cyan

# Locate uv if installed
$UvExe = $null
$uvCmd = Get-Command "uv" -ErrorAction SilentlyContinue
if ($uvCmd) {
    $UvExe = $uvCmd.Source
} elseif (Test-Path "$env:LOCALAPPDATA\Programs\Python\Python310\Scripts\uv.exe") {
    $UvExe = "$env:LOCALAPPDATA\Programs\Python\Python310\Scripts\uv.exe"
}

# 1. Resolve Python executable (prefer existing .venv, then Python 3.11/3.12 over 3.14)
$PythonExe = $null
$NeedsCreate = $false
if (Test-Path "$ScriptDir\.venv\Scripts\python.exe") {
    $PythonExe = "$ScriptDir\.venv\Scripts\python.exe"
} else {
    $NeedsCreate = $true
    $uvPy311 = Get-ChildItem "$env:APPDATA\uv\python" -Filter "python.exe" -Recurse -Depth 2 -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match "cpython-3\.1[12]" } | Select-Object -First 1
    if ($uvPy311) {
        $PythonExe = $uvPy311.FullName
    } else {
        foreach ($ver in @("312", "311", "310")) {
            $stdPath = "$env:LOCALAPPDATA\Programs\Python\Python$ver\python.exe"
            if (Test-Path $stdPath) {
                $PythonExe = $stdPath
                break
            }
        }
    }
    if (-not $PythonExe -and (Get-Command "py" -ErrorAction SilentlyContinue)) {
        foreach ($tag in @("-3.11", "-3.12", "-3.10")) {
            try {
                $pyPath = & py $tag -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $pyPath) {
                    $PythonExe = $pyPath.Trim()
                    break
                }
            } catch {}
        }
    }
    if (-not $PythonExe -and (Get-Command "python" -ErrorAction SilentlyContinue)) {
        $PythonExe = (Get-Command "python").Source
    }
}

if (-not $PythonExe) {
    Write-Host "[ERROR] Could not locate a working Python 3.10+ executable." -ForegroundColor Red
    exit 1
}

# 2. Create .venv if missing
if ($NeedsCreate) {
    Write-Host "[i] Initializing local virtual environment (.venv) using $PythonExe..." -ForegroundColor Yellow
    if ($UvExe) {
        & $UvExe venv "$ScriptDir\.venv" --python $PythonExe --seed
    } else {
        & $PythonExe -m venv "$ScriptDir\.venv"
    }
    if (Test-Path "$ScriptDir\.venv\Scripts\python.exe") {
        $PythonExe = "$ScriptDir\.venv\Scripts\python.exe"
        $Install = $true
    }
}

# 3. Sync requirements + CUDA PyTorch / OpenVINO cleanly via run.py
$SyncFlag = if ($Install) { "--force-sync-deps" } else { "--sync-deps" }
& $PythonExe run.py $SyncFlag

# 4. Build Frontend Dashboard if missing
$DistIndex = "$ScriptDir\frontend\dist\index.html"
if (-not (Test-Path $DistIndex)) {
    Write-Host "[!] Prebuilt dashboard not found at frontend\dist\index.html." -ForegroundColor Yellow
    if (Get-Command "npm" -ErrorAction SilentlyContinue) {
        Write-Host "[i] Node.js/npm detected. Auto-building React dashboard..." -ForegroundColor Cyan
        Push-Location "$ScriptDir\frontend"
        if (-not (Test-Path "node_modules")) { & npm install }
        & npm run build
        Pop-Location
    }
}

# 5. Launch server
$RunArgs = @("run.py", "--host", $HostAddress, "--port", $Port)
if ($Device -and $Device.ToLower() -ne "auto") { $RunArgs += @("--device", $Device) }
if ($NoBrowser) { $RunArgs += "--no-browser" }
if ($Reload) { $RunArgs += "--reload" }
if ($ForwardExtras.Count -gt 0) { $RunArgs += $ForwardExtras }

Write-Host "[+] Launching Edge Server via $PythonExe..." -ForegroundColor Green
& $PythonExe @RunArgs
