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

:: Parse optional --install / -Install flag before forwarding remaining args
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

:: 1. Detect Python (prefer existing .venv, then Python 3.11 / 3.12 over 3.14)
set "PYTHON_EXE="
set "NEEDS_CREATE=0"

if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
    goto :PYTHON_FOUND
)
set "NEEDS_CREATE=1"

if exist "%APPDATA%\uv\python\cpython-3.11.13-windows-x86_64-none\python.exe" (
    set "PYTHON_EXE=%APPDATA%\uv\python\cpython-3.11.13-windows-x86_64-none\python.exe"
    goto :PYTHON_FOUND
)
for %%V in (311 312 310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (
        set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
        goto :PYTHON_FOUND
    )
)
for /f "usebackq delims=" %%p in (`py -3.11 -c "import sys; print(sys.executable)" 2^>nul`) do (
    set "PYTHON_EXE=%%p"
    goto :PYTHON_FOUND
)
for /f "usebackq delims=" %%p in (`py -3.12 -c "import sys; print(sys.executable)" 2^>nul`) do (
    set "PYTHON_EXE=%%p"
    goto :PYTHON_FOUND
)
for /f "tokens=*" %%i in ('where python 2^>nul') do (
    set "PYTHON_EXE=%%i"
    goto :PYTHON_FOUND
)

:PYTHON_FOUND
if "%PYTHON_EXE%"=="" (
    echo [ERROR] Python 3.10+ was not found on your system!
    echo Please install Python 3.11 or 3.12 and try again.
    pause
    exit /b 1
)

:: 2. Create .venv if missing
if "%NEEDS_CREATE%"=="1" (
    echo [i] Setting up local virtual environment ^(.venv^) using %PYTHON_EXE%...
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

:: 3. Adaptive CUDA / OpenVINO / requirements sync via run.py
if "%FORCE_INSTALL%"=="1" (
    "%PYTHON_EXE%" run.py --force-sync-deps
) else (
    "%PYTHON_EXE%" run.py --sync-deps
)

:: 4. Check and build frontend if missing
if not exist "%~dp0frontend\dist\index.html" (
    echo [!] Prebuilt dashboard not found in frontend\dist.
    where npm >nul 2>&1
    if !errorlevel! EQU 0 (
        echo [i] Node.js/npm detected. Auto-building React dashboard...
        pushd "%~dp0frontend"
        if not exist "node_modules" (
            call npm install
        )
        call npm run build
        popd
    )
)

:: 5. Launch via run.py
"%PYTHON_EXE%" run.py %FORWARD_ARGS%

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [!] Server process exited with code %ERRORLEVEL%.
    pause
)
