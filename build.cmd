@echo off
setlocal enabledelayedexpansion

title CrossPanel Full-Stack Build System
cd /d "%~dp0"

set "TARGET=%~1"
set "ARG2=%~2"
set "ARG3=%~3"
if "%TARGET%"=="" set "TARGET=all"

if /i "%TARGET%"=="help" goto :show_help
if /i "%TARGET%"=="--help" goto :show_help
if /i "%TARGET%"=="-h" goto :show_help

echo ====================================================
echo        CrossPanel Full-Stack Build System           
echo ====================================================

if /i "%TARGET%"=="all" goto :build_all
if /i "%TARGET%"=="frontend" goto :build_frontend
if /i "%TARGET%"=="backend" goto :build_backend
if /i "%TARGET%"=="docker" goto :build_docker
if /i "%TARGET%"=="desktop" goto :build_desktop
if /i "%TARGET%"=="release" goto :build_release
if /i "%TARGET%"=="windows" goto :build_release_windows
if /i "%TARGET%"=="linux" goto :build_release_linux
if /i "%TARGET%"=="macos" goto :build_release_macos
if /i "%TARGET%"=="mac" goto :build_release_macos
if /i "%TARGET%"=="native" goto :build_native_auto
if /i "%TARGET%"=="exe" goto :build_native_exe
if /i "%TARGET%"=="dmg" goto :build_native_dmg
if /i "%TARGET%"=="deb" goto :build_native_deb
if /i "%TARGET%"=="dpkg" goto :build_native_deb
if /i "%TARGET%"=="clean" goto :clean_artifacts

echo [ERROR] Unknown build target: %TARGET%
goto :show_help

:build_all
call :build_backend
if errorlevel 1 exit /b 1
call :build_frontend
if errorlevel 1 exit /b 1
echo.
echo ====================================================
echo [SUCCESS] Full stack build completed successfully!
call :print_host_urls
echo  * Run web panel:     run.cmd
echo  * Run desktop app:   desktop.cmd
echo  * Build OS releases: build.cmd release
echo  * Build native .exe: build.cmd exe
echo  * Docker compose:    docker compose up -d
echo ====================================================
exit /b 0

:detect_public_ip
set "PUBLIC_IP="
set "LOCAL_IP="
for /f "usebackq delims=" %%I in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; foreach ($u in @('https://api.ipify.org','https://ifconfig.me/ip','https://icanhazip.com','https://checkip.amazonaws.com')) { try { $ip=(Invoke-RestMethod -Uri $u -TimeoutSec 3).ToString().Trim(); if ($ip -match '^\d{1,3}(\.\d{1,3}){3}$') { Write-Output $ip; break } } catch {} }" 2^>nul`) do (
    if not "%%I"=="" set "PUBLIC_IP=%%I"
)
if not defined PUBLIC_IP (
    for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "$ip=(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1 -ExpandProperty IPAddress); if ($ip) { Write-Output $ip }" 2^>nul`) do (
        if not "%%I"=="" set "LOCAL_IP=%%I"
    )
)
exit /b 0

:print_host_urls
call :detect_public_ip
if defined PUBLIC_IP (
    echo  * Public IP:         !PUBLIC_IP!
    echo  * Public Web UI:     http://!PUBLIC_IP!:8000/  ^(or http://!PUBLIC_IP!:5173^)
) else if defined LOCAL_IP (
    echo  * Network IP:        !LOCAL_IP!
    echo  * Network Web UI:    http://!LOCAL_IP!:8000/  ^(or http://!LOCAL_IP!:5173^)
)
echo  * Local Web UI:      http://localhost:8000/  ^(or http://localhost:5173^)
exit /b 0

:build_native_auto
set "NATIVE_FMT=auto"
goto :do_build_native

:build_native_exe
set "NATIVE_FMT=exe"
goto :do_build_native

:build_native_dmg
set "NATIVE_FMT=dmg"
goto :do_build_native

:build_native_deb
set "NATIVE_FMT=deb"
goto :do_build_native

:do_build_native
echo.
echo [INFO] Building native OS production package (format: %NATIVE_FMT%)...
if not exist "%~dp0frontend\.output\public\assets" (
    if not exist "%~dp0frontend\dist\index.html" (
        echo [INFO] Pre-built frontend assets not found yet. Building frontend first...
        call :build_frontend
        if errorlevel 1 exit /b 1
    )
)

call :detect_python
if errorlevel 1 exit /b 1

%PY_EXEC% "%~dp0scripts\build_native_pkg.py" --root "%~dp0." --format "%NATIVE_FMT%" --out "%~dp0release_dist"
if errorlevel 1 (
    echo [ERROR] Native package build failed.
    exit /b 1
)

echo.
echo ====================================================
echo [SUCCESS] Native package build completed!
echo  Output folder: %~dp0release_dist
echo ====================================================
dir /b "%~dp0release_dist"
exit /b 0

:build_release_windows
set "REL_OS=windows"
set "REL_ARCH=%ARG2%"
goto :do_build_release

:build_release_linux
set "REL_OS=linux"
set "REL_ARCH=%ARG2%"
goto :do_build_release

:build_release_macos
set "REL_OS=macos"
set "REL_ARCH=%ARG2%"
goto :do_build_release

:build_release
set "REL_OS=%ARG2%"
if "%REL_OS%"=="" set "REL_OS=all"
if /i "%REL_OS%"=="mac" set "REL_OS=macos"
set "REL_ARCH=%ARG3%"

:do_build_release
echo.
echo [INFO] Building production release bundle(s) for OS: %REL_OS%
if not exist "%~dp0frontend\.output\public\assets" (
    if not exist "%~dp0frontend\dist\index.html" (
        echo [INFO] Pre-built frontend assets not found yet. Building frontend first...
        call :build_frontend
        if errorlevel 1 exit /b 1
    )
)

call :detect_python
if errorlevel 1 exit /b 1

echo [INFO] Packaging CrossPanel release archive(s) into release_dist\ ...
if "%REL_ARCH%"=="" (
    %PY_EXEC% "%~dp0scripts\package_release.py" --root "%~dp0." --os "%REL_OS%" --out "%~dp0release_dist" --manifest
) else (
    %PY_EXEC% "%~dp0scripts\package_release.py" --root "%~dp0." --os "%REL_OS%" --arch "%REL_ARCH%" --out "%~dp0release_dist" --manifest
)
if errorlevel 1 (
    echo [ERROR] Release packaging failed.
    exit /b 1
)

echo.
echo ====================================================
echo [SUCCESS] Local OS release build completed!
echo  Output folder: %~dp0release_dist
echo ====================================================
dir /b "%~dp0release_dist"
exit /b 0

:detect_python
set "PY_EXEC="
if exist "%~dp0backend\venv\Scripts\python.exe" (
    set "PY_EXEC="%~dp0backend\venv\Scripts\python.exe""
    exit /b 0
)
where python >nul 2>&1
if not errorlevel 1 (
    set "PY_EXEC=python"
    exit /b 0
)
where py >nul 2>&1
if not errorlevel 1 (
    set "PY_EXEC=py -3"
    exit /b 0
)
echo [ERROR] Python 3.10+ was not found in PATH. Please install Python or run build.cmd backend first.
exit /b 1

:build_frontend
echo.
echo [INFO] Building Frontend...
where node >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js was not found in PATH. Please install Node.js 18+.
    exit /b 1
)

cd /d "%~dp0frontend"
if not exist "node_modules\" (
    echo [INFO] Installing frontend dependencies ^(npm install --legacy-peer-deps^)...
    call npm install --legacy-peer-deps
)

echo [INFO] Compiling production assets with Vite / TanStack Start...
call npm run build
if errorlevel 1 (
    echo [ERROR] Frontend build failed.
    cd /d "%~dp0"
    exit /b 1
)
echo [SUCCESS] Frontend build completed.
cd /d "%~dp0"
exit /b 0

:build_backend
echo.
echo [INFO] Configuring Backend environment...
cd /d "%~dp0backend"

:: Detect Python
if exist "venv\Scripts\python.exe" (
    set "PY_CMD=venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=python"
    ) else (
        where py >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=py -3"
        ) else (
            echo [ERROR] Python was not found in PATH. Please install Python 3.10+.
            cd /d "%~dp0"
            exit /b 1
        )
    )
    echo [INFO] Creating Python virtual environment in .\venv...
    !PY_CMD! -m venv venv
    set "PY_CMD=venv\Scripts\python.exe"
)

echo [INFO] Upgrading pip and installing requirements...
"%PY_CMD%" -m pip install --upgrade pip
"%PY_CMD%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Backend dependencies installation failed.
    cd /d "%~dp0"
    exit /b 1
)
echo [SUCCESS] Backend configured successfully.
cd /d "%~dp0"
exit /b 0

:build_docker
echo.
echo [INFO] Building Docker containers...
where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker was not found in PATH.
    exit /b 1
)
call docker compose build
if errorlevel 1 (
    echo [ERROR] Docker build failed.
    exit /b 1
)
echo [SUCCESS] Docker images built successfully.
exit /b 0

:build_desktop
echo.
echo [INFO] Installing desktop window dependencies (pywebview)...
cd /d "%~dp0backend"
if exist "venv\Scripts\python.exe" (
    venv\Scripts\python.exe -m pip install pywebview
) else (
    call :build_backend
    venv\Scripts\python.exe -m pip install pywebview
)
echo [SUCCESS] Desktop pywebview package installed.
cd /d "%~dp0"
exit /b 0

:clean_artifacts
echo.
echo [INFO] Cleaning build artifacts...
if exist "%~dp0frontend\.output" rd /s /q "%~dp0frontend\.output"
if exist "%~dp0frontend\dist" rd /s /q "%~dp0frontend\dist"
if exist "%~dp0release_dist" rd /s /q "%~dp0release_dist"
echo [SUCCESS] Clean completed.
exit /b 0

:show_help
echo.
echo Usage: build.cmd [target] [os] [arch]
echo.
echo Targets:
echo   all                    Build frontend and configure backend (Default)
echo   frontend               Install dependencies and build production frontend (.output)
echo   backend                Set up Python virtualenv and install requirements
echo   release [all^|os] [arch] Package production app bundles into release_dist\
echo                          (default: all = linux-x64, macos-arm64, windows-x64)
echo   windows [arch]         Shortcut for: build.cmd release windows [x64^|arm64]
echo   linux [arch]           Shortcut for: build.cmd release linux [x64^|arm64]
echo   macos [arch]           Shortcut for: build.cmd release macos [arm64^|x64]
echo   exe                    Build standalone Windows .exe (+ Setup .exe if Inno Setup installed)
echo   dmg                    Build macOS .dmg installer (requires macOS host)
echo   deb ^| dpkg             Build Linux .deb package (requires Linux host)
echo   native                 Build native installer for current OS (.exe on Windows)
echo   docker                 Build production Docker images with docker compose
echo   desktop                Install optional pywebview dependencies for desktop window
echo   clean                  Remove build artifacts (.output, dist, release_dist)
echo   help                   Display this help message
echo.
echo Examples:
echo   build.cmd exe                    Build standalone Windows .exe into release_dist\
echo   build.cmd release                Build portable Linux, macOS, and Windows bundles locally
echo   build.cmd windows                Build Windows x64 portable .zip locally
echo   build.cmd linux                  Build Linux x64 portable .tar.gz locally
echo   build.cmd macos x64              Build macOS Intel x64 bundle locally
echo.
exit /b 0
