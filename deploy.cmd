@echo off
setlocal enabledelayedexpansion

title CrossPanel VPS Deployment Manager
cd /d "%~dp0"

set "ACTION=%~1"
if "%ACTION%"=="" goto :show_help
if /i "%ACTION%"=="help" goto :show_help
if /i "%ACTION%"=="--help" goto :show_help
if /i "%ACTION%"=="-h" goto :show_help
shift

set "VPS_HOST=%VPS_HOST%"
set "SSH_PORT=22"
set "SSH_KEY="
set "REMOTE_DIR=/opt/crosspanel"
set "DEPLOY_MODE=docker"
set "DOMAIN="
set "ENABLE_SSL=false"

:parse_loop
if "%~1"=="" goto :parse_done
if /i "%~1"=="--host" (
    set "VPS_HOST=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--port" (
    set "SSH_PORT=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--key" (
    set "SSH_KEY=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="-i" (
    set "SSH_KEY=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--dir" (
    set "REMOTE_DIR=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--mode" (
    set "DEPLOY_MODE=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--domain" (
    set "DOMAIN=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--ssl" (
    set "ENABLE_SSL=true"
    shift & goto :parse_loop
)
if /i "%~1"=="--help" goto :show_help
if /i "%~1"=="-h" goto :show_help
echo [ERROR] Unknown option: %~1
exit /b 1

:parse_done

echo ====================================================
echo         CrossPanel VPS Deployment Manager           
echo ====================================================

if /i "%ACTION%"=="vps" goto :deploy_remote_vps
if /i "%ACTION%"=="remote" goto :deploy_remote_vps
if /i "%ACTION%"=="docker" goto :deploy_docker_local
if /i "%ACTION%"=="native" goto :deploy_native_local
if /i "%ACTION%"=="status" goto :check_status

echo [ERROR] Unknown command: %ACTION%
goto :show_help

:: ============================================================================
:: Remote Linux VPS Deployment from Windows via OpenSSH + tar
:: ============================================================================
:deploy_remote_vps
where ssh >nul 2>&1
if errorlevel 1 (
    echo [ERROR] OpenSSH client ^(ssh^) not found in PATH.
    echo Enable Windows OpenSSH Client or install Git for Windows.
    exit /b 1
)
where tar >nul 2>&1
if errorlevel 1 (
    echo [ERROR] tar.exe not found in PATH.
    exit /b 1
)

if "%VPS_HOST%"=="" (
    set /p "VPS_HOST=Enter VPS SSH target (e.g. root@203.0.113.10): "
    if "!VPS_HOST!"=="" (
        echo [ERROR] VPS host is required.
        exit /b 1
    )
    set /p "INPUT_PORT=SSH port [%SSH_PORT%]: "
    if not "!INPUT_PORT!"=="" set "SSH_PORT=!INPUT_PORT!"
    set /p "INPUT_DIR=Remote directory [%REMOTE_DIR%]: "
    if not "!INPUT_DIR!"=="" set "REMOTE_DIR=!INPUT_DIR!"
    set /p "INPUT_MODE=Deploy mode (docker/native) [%DEPLOY_MODE%]: "
    if not "!INPUT_MODE!"=="" set "DEPLOY_MODE=!INPUT_MODE!"
)

set "SSH_OPTS=-p %SSH_PORT% -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15"
if not "%SSH_KEY%"=="" (
    set "SSH_OPTS=%SSH_OPTS% -i "%SSH_KEY%""
)

echo [INFO] Target VPS:   %VPS_HOST%:%SSH_PORT%
echo [INFO] Remote Path:  %REMOTE_DIR%
echo [INFO] Deploy Mode:  %DEPLOY_MODE%

echo [INFO] Verifying SSH connectivity and creating remote directory...
ssh %SSH_OPTS% %VPS_HOST% "mkdir -p '%REMOTE_DIR%'"
if errorlevel 1 (
    echo [ERROR] Failed to connect to %VPS_HOST%.
    exit /b 1
)

echo [INFO] Packaging and uploading CrossPanel to VPS...
tar -czf - ^
    --exclude=.git ^
    --exclude=node_modules ^
    --exclude=backend/venv ^
    --exclude=frontend/.output ^
    --exclude=frontend/dist ^
    --exclude=data ^
    --exclude=*.db ^
    --exclude=__pycache__ ^
    --exclude=*.pyc ^
    --exclude=.env ^
    --exclude=.DS_Store ^
    -C "%~dp0." . | ssh %SSH_OPTS% %VPS_HOST% "tar -xzf - -C '%REMOTE_DIR%'"
if errorlevel 1 (
    echo [ERROR] Failed to upload source files to VPS.
    exit /b 1
)

set "REMOTE_FLAGS="
if not "%DOMAIN%"=="" set "REMOTE_FLAGS=%REMOTE_FLAGS% --domain '%DOMAIN%'"
if /i "%ENABLE_SSL%"=="true" set "REMOTE_FLAGS=%REMOTE_FLAGS% --ssl"

echo [INFO] Running remote deployment (%DEPLOY_MODE%) on %VPS_HOST%...
ssh -t %SSH_OPTS% %VPS_HOST% "cd '%REMOTE_DIR%' && chmod +x deploy.sh run.sh backend/run.sh frontend/run.sh && ./deploy.sh %DEPLOY_MODE%%REMOTE_FLAGS%"
if errorlevel 1 (
    echo [ERROR] Remote deployment failed.
    exit /b 1
)

echo.
echo [SUCCESS] Remote VPS deployment completed!
exit /b 0

:: ============================================================================
:: Local / Windows VPS Docker Compose Deployment
:: ============================================================================
:deploy_docker_local
echo [INFO] Deploying CrossPanel via Docker Compose...
where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker is not installed or not in PATH.
    exit /b 1
)

if not exist "%~dp0.env" (
    if exist "%~dp0.env.example" (
        echo [INFO] Creating .env from .env.example...
        copy /y "%~dp0.env.example" "%~dp0.env" >nul
    )
)

if not exist "%~dp0data\projects" mkdir "%~dp0data\projects"
if not exist "%~dp0data\playbooks" mkdir "%~dp0data\playbooks"

docker compose up -d --build --remove-orphans
if errorlevel 1 (
    echo [ERROR] Docker Compose deployment failed.
    exit /b 1
)

echo.
docker compose ps
echo.
echo [SUCCESS] CrossPanel Docker deployment is live!
echo  * Web UI:       http://localhost:5173
echo  * Backend API:  http://localhost:8000
echo  * Swagger Docs: http://localhost:8000/docs
exit /b 0

:: ============================================================================
:: Local Windows Server / VPS Native Production Deployment
:: ============================================================================
:deploy_native_local
echo [INFO] Deploying CrossPanel natively on Windows Server / VPS...

if not exist "%~dp0.env" (
    if exist "%~dp0.env.example" (
        echo [INFO] Creating .env from .env.example...
        copy /y "%~dp0.env.example" "%~dp0.env" >nul
    )
)

if not exist "%~dp0data\projects" mkdir "%~dp0data\projects"
if not exist "%~dp0data\playbooks" mkdir "%~dp0data\playbooks"

echo [INFO] Building backend and frontend production artifacts...
call "%~dp0build.cmd" all
if errorlevel 1 (
    echo [ERROR] Production build failed.
    exit /b 1
)

echo [INFO] Starting CrossPanel Backend (Production) on port 8000...
start "CrossPanel Backend (Prod)" cmd /k "cd /d "%~dp0backend" && venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2"

echo [INFO] Starting CrossPanel Frontend (Production) on port 5173...
start "CrossPanel Frontend (Prod)" cmd /k "cd /d "%~dp0frontend" && set NODE_ENV=production&& set HOST=0.0.0.0&& set PORT=5173&& node .output\server\index.mjs"

echo.
echo [SUCCESS] Native Windows VPS deployment started!
echo  * Web UI:       http://localhost:5173
echo  * Backend API:  http://localhost:8000
echo  * Swagger Docs: http://localhost:8000/docs
exit /b 0

:: ============================================================================
:: Status Check
:: ============================================================================
:check_status
if not "%VPS_HOST%"=="" (
    set "SSH_OPTS=-p %SSH_PORT% -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15"
    if not "%SSH_KEY%"=="" set "SSH_OPTS=!SSH_OPTS! -i "%SSH_KEY%""
    echo [INFO] Checking status on remote VPS %VPS_HOST%...
    ssh !SSH_OPTS! %VPS_HOST% "cd '%REMOTE_DIR%' && ./deploy.sh status"
    exit /b %errorlevel%
)

where docker >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Docker Compose containers:
    docker compose ps 2>nul
)
echo [INFO] Checking local backend health endpoint...
curl -fsS http://127.0.0.1:8000/healthz 2>nul
echo.
exit /b 0

:show_help
echo ====================================================
echo         CrossPanel VPS Deployment Manager           
echo ====================================================
echo.
echo Usage: deploy.cmd ^<command^> [options]
echo.
echo Commands:
echo   vps, remote     Deploy CrossPanel from Windows to a remote Linux VPS via SSH
echo   docker          Deploy/update on this Windows host/VPS using Docker Compose
echo   native          Build and launch production Backend + Frontend on Windows VPS
echo   status          Check deployment status (local or remote with --host)
echo   help            Show this help message
echo.
echo Options:
echo   --host ^<user@ip^>       Remote VPS SSH target (e.g. root@203.0.113.10)
echo   --port ^<port^>          Remote SSH port (default: 22)
echo   --key ^<path^>           Path to SSH private key
echo   --dir ^<path^>           Remote install directory on VPS (default: /opt/crosspanel)
echo   --mode ^<docker^|native^> Deployment mode on VPS (default: docker)
echo   --domain ^<domain^>      Domain name for Nginx reverse proxy (native mode)
echo   --ssl                  Provision Let's Encrypt SSL via Certbot (requires --domain)
echo.
echo Examples:
echo   deploy.cmd vps
echo   deploy.cmd vps --host root@203.0.113.10 --mode docker
echo   deploy.cmd vps --host root@203.0.113.10 --mode native --domain panel.example.com --ssl
echo   deploy.cmd docker
echo   deploy.cmd native
echo   deploy.cmd status --host root@203.0.113.10
echo.
exit /b 0
