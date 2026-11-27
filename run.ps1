<#
.SYNOPSIS
    Smart Hotel Monitoring System (SHMS) - Edge Server PowerShell Launcher

.DESCRIPTION
    Single-command launcher for SHMS Edge Node. Automatically detects Python,
    manages the .venv environment, installs CUDA PyTorch when an NVIDIA GPU
    is detected (or OpenVINO on Intel CPU/iGPU), and launches the server.

.PARAMETER HostAddress
    Host IP address to bind (default: 0.0.0.0).

.PARAMETER Port
    HTTP port to bind (default: 8000).

.PARAMETER Device
    Optional inference device override: auto, cpu, 0 (CUDA GPU), xpu (Intel iGPU), npu, or mps.

.PARAMETER NoBrowser
    Prevents automatically opening the dashboard in the default browser.

.PARAMETER Reload
    Enables uvicorn auto-reload on code change.

.PARAMETER Install
    Forces re-install/update of dependencies (including CUDA PyTorch check if NVIDIA GPU exists).

.EXAMPLE
    .\run.ps1
    .\run.ps1 -Install
    .\run.ps1 -Device cpu -Port 8080 -NoBrowser
#>

[CmdletBinding()]
param(
    [string]$HostAddress = "0.0.0.0",
    [int]$Port = 8000,
    [string]$Device = "auto",
    [switch]$NoBrowser,
    [switch]$Reload,
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $ScriptDir

Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host "   SMART HOTEL MONITORING SYSTEM (SHMS) - EDGE NODE LAUNCHER" -ForegroundColor Cyan
Write-Host "========================================================================" -ForegroundColor Cyan

# Locate uv if installed (PATH or standard Python Scripts dir)
$UvExe = $null
$uvCmd = Get-Command "uv" -ErrorAction SilentlyContinue
if ($uvCmd) {
    $UvExe = $uvCmd.Source
} elseif (Test-Path "$env:LOCALAPPDATA\Programs\Python\Python310\Scripts\uv.exe") {
    $UvExe = "$env:LOCALAPPDATA\Programs\Python\Python310\Scripts\uv.exe"
}

function Invoke-PackageInstall {
    param([string]$PythonPath, [string[]]$PipArgs)
    if ($UvExe) {
        & $UvExe pip install --python $PythonPath @PipArgs
    } else {
        & $PythonPath -m pip install @PipArgs
    }
}

function Install-AdaptiveDependencies {
    param([string]$PythonPath, [string]$ReqHashFile, [string]$ReqHash)
    $hasNvidiaGpu = $false
    if (Get-Command "nvidia-smi" -ErrorAction SilentlyContinue) {
        try {
            & nvidia-smi -L | Out-Null
            if ($LASTEXITCODE -eq 0) { $hasNvidiaGpu = $true }
        } catch {}
    }

    try {
        if ($hasNvidiaGpu) {
            $cudaActive = $false
            try {
                $probe = & $PythonPath -c "import torch; print('1' if torch.cuda.is_available() else '0')" 2>$null
                if ($probe -eq "1") { $cudaActive = $true }
            } catch {}

            if (-not $cudaActive) {
                Write-Host "[GPU] NVIDIA GPU detected! Installing CUDA-enabled PyTorch (cu124)..." -ForegroundColor Cyan
                Invoke-PackageInstall -PythonPath $PythonPath -PipArgs @("--upgrade", "torch", "torchvision", "--index-url", "https://download.pytorch.org/whl/cu124")
            } else {
                Write-Host "[GPU] CUDA-enabled PyTorch is already active." -ForegroundColor Green
            }
        } else {
            Write-Host "[i] No NVIDIA GPU detected; using requirements.txt (with Intel OpenVINO support on x86_64)..." -ForegroundColor Yellow
        }

        Write-Host "[i] Installing/updating dependencies from requirements.txt..." -ForegroundColor Yellow
        Invoke-PackageInstall -PythonPath $PythonPath -PipArgs @("-r", "requirements.txt")
        if ($LASTEXITCODE -eq 0 -and $ReqHash) {
            Set-Content -Path $ReqHashFile -Value $ReqHash -NoNewline
        }
    } catch {
        Write-Host "[!] Dependency sync skipped or failed ($_). Continuing with existing environment..." -ForegroundColor Yellow
    }
}

# 1. Resolve Python executable
$PythonExe = $null
if (Test-Path "$ScriptDir\.venv\Scripts\python.exe") {
    $PythonExe = "$ScriptDir\.venv\Scripts\python.exe"
} elseif (Get-Command "python" -ErrorAction SilentlyContinue) {
    $PythonExe = (Get-Command "python").Source
} elseif (Test-Path "$env:APPDATA\uv\python\cpython-3.11.13-windows-x86_64-none\python.exe") {
    $PythonExe = "$env:APPDATA\uv\python\cpython-3.11.13-windows-x86_64-none\python.exe"
} elseif (Test-Path "$env:LOCALAPPDATA\Programs\Python") {
    $found = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python" -Filter "python.exe" -Recurse -Depth 2 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { $PythonExe = $found.FullName }
}

if (-not $PythonExe) {
    Write-Host "[ERROR] Could not locate a working Python executable." -ForegroundColor Red
    Write-Host "Please ensure Python 3.10+ is installed or on PATH." -ForegroundColor Yellow
    exit 1
}

$ReqHashFile = "$ScriptDir\.venv\.req_hash"
$CurrentReqHash = if (Test-Path "$ScriptDir\requirements.txt") { (Get-FileHash "$ScriptDir\requirements.txt" -Algorithm SHA256).Hash } else { "" }
$SavedReqHash = if (Test-Path $ReqHashFile) { (Get-Content $ReqHashFile -Raw).Trim() } else { "" }

# 2. Check if .venv exists; if not, create it & install dependencies
if (-not (Test-Path "$ScriptDir\.venv\Scripts\python.exe")) {
    Write-Host "[i] Initializing local virtual environment in .venv..." -ForegroundColor Yellow
    if ($UvExe) {
        & $UvExe venv "$ScriptDir\.venv" --python $PythonExe --seed
    } else {
        & $PythonExe -m venv "$ScriptDir\.venv"
    }
    if (Test-Path "$ScriptDir\.venv\Scripts\python.exe") {
        $PythonExe = "$ScriptDir\.venv\Scripts\python.exe"
        Install-AdaptiveDependencies -PythonPath $PythonExe -ReqHashFile $ReqHashFile -ReqHash $CurrentReqHash
    }
} elseif ($Install -or ($CurrentReqHash -and $CurrentReqHash -ne $SavedReqHash)) {
    if (-not $Install) {
        Write-Host "[i] requirements.txt updated since last setup; syncing dependencies..." -ForegroundColor Cyan
    }
    Install-AdaptiveDependencies -PythonPath $PythonExe -ReqHashFile $ReqHashFile -ReqHash $CurrentReqHash
}

# 3. Check & Build Frontend Dashboard if missing
$DistIndex = "$ScriptDir\frontend\dist\index.html"
if (-not (Test-Path $DistIndex)) {
    Write-Host "[!] Prebuilt dashboard not found at frontend\dist\index.html." -ForegroundColor Yellow
    if (Get-Command "npm" -ErrorAction SilentlyContinue) {
        Write-Host "[i] Node.js/npm detected. Auto-building React dashboard..." -ForegroundColor Cyan
        Push-Location "$ScriptDir\frontend"
        if (-not (Test-Path "node_modules")) {
            Write-Host "[i] Installing frontend dependencies (npm install)..." -ForegroundColor Yellow
            & npm install
        }
        Write-Host "[i] Compiling production bundle (npm run build)..." -ForegroundColor Yellow
        & npm run build
        Pop-Location
        if (Test-Path $DistIndex) {
            Write-Host "[+] Frontend built successfully!" -ForegroundColor Green
        }
    } else {
        Write-Host "[i] Node.js/npm not found. Backend will serve diagnostic status page until built." -ForegroundColor Yellow
    }
}

# 4. Build argument list
$RunArgs = @("run.py", "--host", $HostAddress, "--port", $Port)
if ($Device -and $Device.ToLower() -ne "auto") { $RunArgs += @("--device", $Device) }
if ($NoBrowser) { $RunArgs += "--no-browser" }
if ($Reload) { $RunArgs += "--reload" }

# 5. Execute
Write-Host "[+] Launching Edge Server via $PythonExe..." -ForegroundColor Green
& $PythonExe @RunArgs
