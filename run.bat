@echo off
setlocal enabledelayedexpansion

title Smart Hotel Monitoring System - Edge Vision Server
cd /d "%~dp0"

echo ========================================================================
echo   SMART HOTEL MONITORING SYSTEM (SHMS) - EDGE NODE LAUNCHER
echo ========================================================================
echo.

:: Locate uv if installed
set "UV_EXE="
for /f "tokens=*" %%u in ('where uv 2^>nul') do (
    set "UV_EXE=%%u"
    goto :UV_DONE
)
if exist "%LOCALAPPDATA%\Programs\Python\Python310\Scripts\uv.exe" (
    set "UV_EXE=%LOCALAPPDATA%\Programs\Python\Python310\Scripts\uv.exe"
)
:UV_DONE

:: Parse optional --install / --update flag before forwarding remaining args
set "FORCE_INSTALL=0"
set "FORWARD_ARGS="
:ARG_LOOP
if "%~1"=="" goto :ARGS_DONE
if /i "%~1"=="--install" (
    set "FORCE_INSTALL=1"
) else if /i "%~1"=="-Install" (
    set "FORCE_INSTALL=1"
) else (
    set "FORWARD_ARGS=!FORWARD_ARGS! %1"
)
shift
goto :ARG_LOOP
:ARGS_DONE

:: 1. Detect Python Executable
set "PYTHON_EXE="

:: Check local .venv first
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
    goto :PYTHON_FOUND
)

:: Check system python
for /f "tokens=*" %%i in ('where python 2^>nul') do (
    set "PYTHON_EXE=%%i"
    goto :PYTHON_FOUND
)

:: Check py launcher
for /f "tokens=*" %%i in ('where py 2^>nul') do (
    set "PYTHON_EXE=py -3"
    goto :PYTHON_FOUND
)

:: Check uv installed python path
if exist "%APPDATA%\uv\python\cpython-3.11.13-windows-x86_64-none\python.exe" (
    set "PYTHON_EXE=%APPDATA%\uv\python\cpython-3.11.13-windows-x86_64-none\python.exe"
    goto :PYTHON_FOUND
)

:: Check standard LocalAppData Python
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python*") do (
    if exist "%%D\python.exe" (
        set "PYTHON_EXE=%%D\python.exe"
        goto :PYTHON_FOUND
    )
)

:PYTHON_FOUND
if "%PYTHON_EXE%"=="" (
    echo [ERROR] Python was not found on your system!
    echo Please install Python 3.10+ or run 'uv python install 3.11'
    echo.
    pause
    exit /b 1
)

:: 2. Auto-create .venv if missing (with --seed so pip is also present)
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [i] Setting up local virtual environment ^(.venv^)...
    if not "%UV_EXE%"=="" (
        "%UV_EXE%" venv .venv --python "%PYTHON_EXE%" --seed
    ) else (
        "%PYTHON_EXE%" -m venv .venv
    )
    if exist "%~dp0.venv\Scripts\python.exe" (
        set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
        set "FORCE_INSTALL=1"
    )
)

:: Auto-trigger install if requirements.txt changed since last sync (e.g., after git pull)
set "CURR_REQ_HASH="
set "SAVED_REQ_HASH="
set "REQ_HASH_FILE=%~dp0.venv\.req_hash"
for /f "usebackq delims=" %%h in (`"%PYTHON_EXE%" run.py --req-hash 2^>nul`) do set "CURR_REQ_HASH=%%h"
if exist "%REQ_HASH_FILE%" (
    set /p SAVED_REQ_HASH=<"%REQ_HASH_FILE%"
)
if not "!CURR_REQ_HASH!"=="" (
    if not "!CURR_REQ_HASH!"=="!SAVED_REQ_HASH!" (
        if "%FORCE_INSTALL%"=="0" (
            echo [i] requirements.txt updated since last setup; syncing dependencies...
            set "FORCE_INSTALL=1"
        )
    )
)

:: 3. Adaptive GPU/CPU dependency install when creating .venv, on --install, or after requirements update
if "%FORCE_INSTALL%"=="1" (
    where nvidia-smi >nul 2>&1
    if !errorlevel! EQU 0 (
        nvidia-smi -L >nul 2>&1
        if !errorlevel! EQU 0 (
            set "CUDA_OK=0"
            for /f "usebackq delims=" %%c in (`"%PYTHON_EXE%" run.py --has-cuda 2^>nul`) do set "CUDA_OK=%%c"
            if not "!CUDA_OK!"=="1" (
                echo [GPU] NVIDIA GPU detected! Installing CUDA PyTorch ^(cu124^)...
                if not "%UV_EXE%"=="" (
                    "%UV_EXE%" pip install --python "%PYTHON_EXE%" --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu124
                ) else (
                    "%PYTHON_EXE%" -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu124
                )
            ) else (
                echo [GPU] CUDA-enabled PyTorch is already active.
            )
        )
    )
    echo [i] Installing dependencies from requirements.txt...
    if not "%UV_EXE%"=="" (
        "%UV_EXE%" pip install --python "%PYTHON_EXE%" -r requirements.txt
    ) else (
        "%PYTHON_EXE%" -m pip install -r requirements.txt
    )
    if !errorlevel! EQU 0 (
        if not "!CURR_REQ_HASH!"=="" (
            if exist "%~dp0.venv" (
                > "%REQ_HASH_FILE%" <nul set /p="!CURR_REQ_HASH!"
            )
        )
    ) else (
        echo [!] Warning: dependency install returned an error. Continuing startup...
    )
)

:: 4. Check and build frontend if missing
if not exist "%~dp0frontend\dist\index.html" (
    echo [!] Prebuilt dashboard not found in frontend\dist.
    where npm >nul 2>&1
    if !errorlevel! EQU 0 (
        echo [i] Node.js/npm detected. Auto-building React dashboard...
        pushd "%~dp0frontend"
        if not exist "node_modules" (
            echo [i] Installing npm packages...
            call npm install
        )
        echo [i] Compiling production bundle ^(npm run build^)...
        call npm run build
        popd
        echo [+] Frontend built successfully.
    ) else (
        echo [i] Note: Node.js/npm not found. Backend will serve setup page until built.
    )
)

:: 5. Launch via run.py
"%PYTHON_EXE%" run.py %FORWARD_ARGS%

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [!] Server process exited with code %ERRORLEVEL%.
    pause
)
