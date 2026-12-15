@echo off
setlocal enabledelayedexpansion

title CrossPanel VPS Deployment Manager
set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
cd /d "%SCRIPT_DIR%"

set "ACTION=%~1"
if "%ACTION%"=="" (
    if not exist "%SCRIPT_DIR%\backend\app\main.py" (
        set "ACTION=git"
        goto :init_defaults
    )
    set "ACTION=menu"
    goto :init_defaults
)
if /i "%ACTION%"=="help" goto :show_help
if /i "%ACTION%"=="--help" goto :show_help
if /i "%ACTION%"=="-h" goto :show_help
shift

:init_defaults
set "VPS_HOST=%VPS_HOST%"
set "SSH_PORT=22"
set "SSH_KEY="
set "REMOTE_DIR=/opt/crosspanel"
set "INSTALL_DIR_SET=false"
set "DEPLOY_MODE=docker"
set "DEPLOY_MODE_SET=false"
set "DOMAIN="
set "ENABLE_SSL=false"
set "REPO_URL=https://github.com/novhun/crosspanel.git"
set "BRANCH=master"
set "BRANCH_SET=false"
set "RELEASE_VERSION="
set "RESOLVED_REF="
set "RESOLVED_REF_TYPE=branch"
set "FROM_GIT=false"
set "AUTO_INSTALL=true"

:parse_loop
if "%~1"=="" goto :parse_done
if /i "%~1"=="--repo" (
    set "REPO_URL=%~2"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--branch" (
    set "BRANCH=%~2"
    set "BRANCH_SET=true"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--version" (
    set "RELEASE_VERSION=%~2"
    set "FROM_GIT=true"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--release" (
    set "RELEASE_VERSION=%~2"
    set "FROM_GIT=true"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--from-git" (
    set "FROM_GIT=true"
    shift & goto :parse_loop
)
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
    set "INSTALL_DIR_SET=true"
    shift & shift & goto :parse_loop
)
if /i "%~1"=="--mode" (
    set "DEPLOY_MODE=%~2"
    set "DEPLOY_MODE_SET=true"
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
if /i "%~1"=="--no-install" (
    set "AUTO_INSTALL=false"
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

if /i "%ACTION%"=="menu" goto :interactive_menu
if /i "%ACTION%"=="git" goto :bootstrap_from_git
if /i "%ACTION%"=="bootstrap" goto :bootstrap_from_git
if /i "%ACTION%"=="releases" goto :list_versions_cmd
if /i "%ACTION%"=="versions" goto :list_versions_cmd
if /i "%ACTION%"=="check" goto :check_software
if /i "%ACTION%"=="doctor" goto :check_software
if /i "%ACTION%"=="vps" goto :deploy_remote_vps
if /i "%ACTION%"=="remote" goto :deploy_remote_vps
if /i "%ACTION%"=="docker" goto :deploy_docker_local
if /i "%ACTION%"=="native" goto :deploy_native_local
if /i "%ACTION%"=="status" goto :check_status
if /i "%ACTION%"=="update" goto :update_deployment
if /i "%ACTION%"=="install-git" goto :install_git_cmd
if /i "%ACTION%"=="install-python" goto :install_python_cmd
if /i "%ACTION%"=="install-node" goto :install_node_cmd

echo [ERROR] Unknown command: %ACTION%
goto :show_help

:: ============================================================================
:: Interactive Quick Menu (when run with no arguments inside existing repo)
:: ============================================================================
:interactive_menu
echo Choose a deployment action:
echo   [1] Download / Update from Git ^(select release version or latest^) ^& Deploy
echo   [2] Deploy Locally ^(Native Windows Server / VPS^)
echo   [3] Deploy Locally ^(Docker Compose^)
echo   [4] Deploy to Remote Linux VPS via SSH
echo   [5] Check ^& Auto-Install Required Software ^(Git, Python, Node^)
echo   [6] List Available Releases ^& Tags
echo   [7] Show CLI Help
echo.
set "MENU_CHOICE="
set /p "MENU_CHOICE=Select option [1-7] [1]: "
if "!MENU_CHOICE!"=="" set "MENU_CHOICE=1"
if "!MENU_CHOICE!"=="1" goto :bootstrap_from_git
if "!MENU_CHOICE!"=="2" goto :deploy_native_local
if "!MENU_CHOICE!"=="3" goto :deploy_docker_local
if "!MENU_CHOICE!"=="4" goto :deploy_remote_vps
if "!MENU_CHOICE!"=="5" goto :check_software
if "!MENU_CHOICE!"=="6" goto :list_versions_cmd
if "!MENU_CHOICE!"=="7" goto :show_help
echo [ERROR] Invalid selection: !MENU_CHOICE!
exit /b 1

:: ============================================================================
:: Software Check & Auto-Install Command
:: ============================================================================
:check_software
echo [INFO] Checking CrossPanel software prerequisites on Windows...
echo.

call :find_git
if not errorlevel 1 (
    echo [OK] Git: !GIT_EXE!
    "!GIT_EXE!" --version
) else (
    echo [WARN] Git: NOT INSTALLED
    if /i "%AUTO_INSTALL%"=="true" (
        call :ensure_git
        if errorlevel 1 exit /b 1
    )
)

call :find_python
if not errorlevel 1 (
    echo [OK] Python 3.10+: !PYTHON_EXE!
    "!PYTHON_EXE!" --version
) else (
    echo [WARN] Python 3.10+: NOT INSTALLED
    if /i "%AUTO_INSTALL%"=="true" (
        call :ensure_python
        if errorlevel 1 exit /b 1
    )
)

call :find_node
if not errorlevel 1 (
    echo [OK] Node.js 18+: !NODE_EXE!
    "!NODE_EXE!" --version
) else (
    echo [WARN] Node.js 18+: NOT INSTALLED
    if /i "%AUTO_INSTALL%"=="true" (
        call :ensure_node
        if errorlevel 1 exit /b 1
    )
)

where docker >nul 2>&1
if not errorlevel 1 (
    echo [OK] Docker: installed
    docker --version
) else (
    echo [INFO] Docker: not installed ^(optional; required only for 'deploy.cmd docker'^)
)

where ssh >nul 2>&1
if not errorlevel 1 (
    echo [OK] OpenSSH ^(ssh^): installed
) else (
    echo [INFO] OpenSSH ^(ssh^): not installed ^(optional; required only for 'deploy.cmd vps'^)
)

echo.
echo [SUCCESS] Software check completed.
exit /b 0

:: ============================================================================
:: Download from Git and Run Deployment
:: ============================================================================
:bootstrap_from_git
echo [INFO] Bootstrapping CrossPanel from Git and deploying...
set "FROM_GIT=true"
if "%RELEASE_VERSION%"=="" (
    if /i "%BRANCH_SET%"=="false" set "RELEASE_VERSION=select"
)
call :ensure_repo_from_git
if errorlevel 1 exit /b 1
cd /d "!APP_DIR!"

set "TARGET_MODE=%DEPLOY_MODE%"
if /i "%DEPLOY_MODE_SET%"=="false" (
    where docker >nul 2>&1
    if errorlevel 1 (
        set "TARGET_MODE=native"
        echo [INFO] Docker not detected; defaulting deployment mode to 'native'.
    ) else (
        set "TARGET_MODE=docker"
    )
)

set "FROM_GIT=false"
if /i "%TARGET_MODE%"=="docker" goto :deploy_docker_local
if /i "%TARGET_MODE%"=="native" goto :deploy_native_local
if /i "%TARGET_MODE%"=="vps" goto :deploy_remote_vps
echo [ERROR] Unsupported --mode '%TARGET_MODE%'. Use 'docker' or 'native'.
exit /b 1

:: ============================================================================
:: List Available Releases / Versions
:: ============================================================================
:list_versions_cmd
call :ensure_git
if errorlevel 1 exit /b 1
call :fetch_remote_versions
echo [INFO] Available versions from %REPO_URL%:
echo.
if defined LATEST_TAG (
    echo [SUCCESS] Latest release: !LATEST_TAG!  ^(use '--version latest' or '--version !LATEST_TAG!'^)
) else (
    echo [INFO] No release tags published yet — '--version latest' uses branch '%BRANCH%'.
)
echo.
echo   * latest    -^> !LATEST_DESC!
echo   * %BRANCH%      -^> Latest development branch commit
if !VERSION_COUNT! gtr 0 (
    echo.
    echo Published release tags:
    for /l %%I in (1,1,!VERSION_COUNT!) do (
        set "VTAG=!VER_%%I!"
        if /i "!VTAG!"=="!LATEST_TAG!" (
            echo   [%%I] !VTAG!  ^(latest^)
        ) else (
            echo   [%%I] !VTAG!
        )
    )
)
echo.
echo Deploy a specific version:
echo   deploy.cmd git --version latest --mode native
echo   deploy.cmd git --version select --mode native
if defined LATEST_TAG echo   deploy.cmd git --version !LATEST_TAG! --mode native
exit /b 0

:: ============================================================================
:: Update from Git and Redeploy
:: ============================================================================
:update_deployment
if not "%VPS_HOST%"=="" (
    set "SSH_OPTS=-p %SSH_PORT% -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15"
    if not "%SSH_KEY%"=="" set "SSH_OPTS=!SSH_OPTS! -i "%SSH_KEY%""
    set "VER_FLAG="
    if not "%RELEASE_VERSION%"=="" set "VER_FLAG= --version '%RELEASE_VERSION%'"
    echo [INFO] Updating CrossPanel on remote VPS %VPS_HOST%...
    ssh -t !SSH_OPTS! %VPS_HOST% "cd '%REMOTE_DIR%' && ./deploy.sh update --mode '%DEPLOY_MODE%' --repo '%REPO_URL%' --branch '%BRANCH%'!VER_FLAG!"
    exit /b %errorlevel%
)

set "FROM_GIT=true"
if "%RELEASE_VERSION%"=="" (
    if /i "%BRANCH_SET%"=="false" set "RELEASE_VERSION=latest"
)
call :ensure_repo_from_git
if errorlevel 1 exit /b 1
cd /d "!APP_DIR!"

if /i "%DEPLOY_MODE_SET%"=="true" (
    set "FROM_GIT=false"
    if /i "%DEPLOY_MODE%"=="docker" goto :deploy_docker_local
    if /i "%DEPLOY_MODE%"=="native" goto :deploy_native_local
)
echo [SUCCESS] CrossPanel updated from %REPO_URL%. Run 'deploy.cmd native' or 'deploy.cmd docker' to deploy.
exit /b 0

:: ============================================================================
:: Remote Linux VPS Deployment from Windows via OpenSSH + tar
:: ============================================================================
:deploy_remote_vps
call :ensure_repo_from_git
if errorlevel 1 exit /b 1
cd /d "!APP_DIR!"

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
    -C "!APP_DIR!" . | ssh %SSH_OPTS% %VPS_HOST% "tar -xzf - -C '%REMOTE_DIR%'"
if errorlevel 1 (
    echo [ERROR] Failed to upload source files to VPS.
    exit /b 1
)

set "REMOTE_FLAGS="
if not "%DOMAIN%"=="" set "REMOTE_FLAGS=%REMOTE_FLAGS% --domain '%DOMAIN%'"
if /i "%ENABLE_SSL%"=="true" set "REMOTE_FLAGS=%REMOTE_FLAGS% --ssl"

echo [INFO] Running remote deployment ^(%DEPLOY_MODE%^) on %VPS_HOST%...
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
call :ensure_repo_from_git
if errorlevel 1 exit /b 1
cd /d "!APP_DIR!"

echo [INFO] Deploying CrossPanel via Docker Compose...
where docker >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker is not installed or not in PATH.
    echo Install Docker Desktop or run 'deploy.cmd native' instead.
    exit /b 1
)

if not exist "!APP_DIR!\.env" (
    if exist "!APP_DIR!\.env.example" (
        echo [INFO] Creating .env from .env.example...
        copy /y "!APP_DIR!\.env.example" "!APP_DIR!\.env" >nul
    )
)
powershell -NoProfile -Command "$p='!APP_DIR!\.env'; if (Test-Path $p) { $c=Get-Content $p -Raw; foreach ($kv in @(@('APP_ENV','\"production\"'),@('DEBUG','false'),@('SHOW_DEMO_ACCOUNTS','false'))) { if ($c -match ('(?m)^'+$kv[0]+'=')) { $c=[regex]::Replace($c,'(?m)^'+$kv[0]+'=.*',$kv[0]+'='+$kv[1]) } else { $c=$c.TrimEnd()+\"`r`n\"+$kv[0]+'='+$kv[1]+\"`r`n\" } }; Set-Content -Path $p -Value $c -NoNewline }" >nul 2>&1

if not exist "!APP_DIR!\data\projects" mkdir "!APP_DIR!\data\projects"
if not exist "!APP_DIR!\data\playbooks" mkdir "!APP_DIR!\data\playbooks"

docker compose up -d --build --remove-orphans
if errorlevel 1 (
    echo [ERROR] Docker Compose deployment failed.
    exit /b 1
)

echo.
docker compose ps
echo.
echo [SUCCESS] CrossPanel Docker deployment is live!
call :print_access_urls
exit /b 0

:: ============================================================================
:: Local Windows Server / VPS Native Production Deployment
:: ============================================================================
:deploy_native_local
call :ensure_repo_from_git
if errorlevel 1 exit /b 1
cd /d "!APP_DIR!"

echo [INFO] Deploying CrossPanel natively on Windows Server / VPS...

:: Ensure Git is available
call :ensure_git
if errorlevel 1 exit /b 1

:: Ensure Python 3.10+ (with venv & ensurepip) is available before building backend
if exist "!APP_DIR!\backend\venv\Scripts\python.exe" (
    "!APP_DIR!\backend\venv\Scripts\python.exe" -c "import sys; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310)" >nul 2>&1
    if errorlevel 1 (
        echo [WARN] Existing backend\venv uses an unsupported or broken Python. Rebuilding...
        rmdir /s /q "!APP_DIR!\backend\venv"
    )
)
if not exist "!APP_DIR!\backend\venv\Scripts\python.exe" (
    call :ensure_python
    if errorlevel 1 exit /b 1
)

:: Ensure Node.js 18+ (with npm) is available before building frontend
call :ensure_node
if errorlevel 1 exit /b 1

if not exist "!APP_DIR!\.env" (
    if exist "!APP_DIR!\.env.example" (
        echo [INFO] Creating .env from .env.example...
        copy /y "!APP_DIR!\.env.example" "!APP_DIR!\.env" >nul
    )
)
powershell -NoProfile -Command "$p='!APP_DIR!\.env'; if (Test-Path $p) { $c=Get-Content $p -Raw; foreach ($kv in @(@('APP_ENV','\"production\"'),@('DEBUG','false'),@('SHOW_DEMO_ACCOUNTS','false'))) { if ($c -match ('(?m)^'+$kv[0]+'=')) { $c=[regex]::Replace($c,'(?m)^'+$kv[0]+'=.*',$kv[0]+'='+$kv[1]) } else { $c=$c.TrimEnd()+\"`r`n\"+$kv[0]+'='+$kv[1]+\"`r`n\" } }; Set-Content -Path $p -Value $c -NoNewline }" >nul 2>&1

if not exist "!APP_DIR!\data\projects" mkdir "!APP_DIR!\data\projects"
if not exist "!APP_DIR!\data\playbooks" mkdir "!APP_DIR!\data\playbooks"

echo [INFO] Building backend and frontend production artifacts...
call "!APP_DIR!\build.cmd" all
if errorlevel 1 (
    echo [ERROR] Production build failed.
    exit /b 1
)

echo [INFO] Starting CrossPanel Backend ^(Production^) on port 8000...
start "CrossPanel Backend (Prod)" cmd /k "cd /d "!APP_DIR!\backend" && set APP_ENV=production && set DEBUG=false && set SHOW_DEMO_ACCOUNTS=false && venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2"

echo [INFO] Starting CrossPanel Frontend ^(Production^) on port 5173...
start "CrossPanel Frontend (Prod)" cmd /k "cd /d "!APP_DIR!\frontend" && set NODE_ENV=production&& set HOST=0.0.0.0&& set PORT=5173&& node .output\server\index.mjs"

echo.
echo [SUCCESS] Native Windows VPS deployment started!
call :print_access_urls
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
echo [INFO] Access URLs:
call :print_access_urls
exit /b 0

:: ============================================================================
:: Public / Network IP Detection & Access URL Summary
:: ============================================================================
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

:print_access_urls
call :detect_public_ip
if not "%DOMAIN%"=="" (
    if /i "%ENABLE_SSL%"=="true" (
        echo  * Domain Panel URL:              https://%DOMAIN%
    ) else (
        echo  * Domain Panel URL:              http://%DOMAIN%
    )
)
if defined PUBLIC_IP (
    echo  * Public IP:                     !PUBLIC_IP!
    echo  * Public Web UI ^(Single-Port^):   http://!PUBLIC_IP!:8000/
    echo  * Public Frontend SSR Web UI:    http://!PUBLIC_IP!:5173
    echo  * Public Backend API ^& Docs:     http://!PUBLIC_IP!:8000/docs
) else if defined LOCAL_IP (
    echo  * Network IP:                    !LOCAL_IP!
    echo  * Network Web UI ^(Single-Port^):  http://!LOCAL_IP!:8000/
    echo  * Network Frontend SSR Web UI:   http://!LOCAL_IP!:5173
    echo  * Network Backend API ^& Docs:    http://!LOCAL_IP!:8000/docs
)
echo  * Local Web UI ^(Single-Port^):    http://localhost:8000/
echo  * Local Frontend SSR Web UI:     http://localhost:5173
echo  * Local Backend API ^& Docs:      http://localhost:8000/docs
exit /b 0

:: ============================================================================
:: Standalone Software Install Commands
:: ============================================================================
:install_git_cmd
call :ensure_git
if errorlevel 1 exit /b 1
echo [SUCCESS] Git is ready: %GIT_EXE%
exit /b 0

:install_python_cmd
call :ensure_python
if errorlevel 1 exit /b 1
echo [SUCCESS] Python 3.10+ environment is ready: %PYTHON_EXE%
exit /b 0

:install_node_cmd
call :ensure_node
if errorlevel 1 exit /b 1
echo [SUCCESS] Node.js 18+ environment is ready: %NODE_EXE%
exit /b 0

:show_help
echo ====================================================
echo         CrossPanel VPS Deployment Manager           
echo ====================================================
echo.
echo Usage: deploy.cmd ^<command^> [options]
echo.
echo Commands:
echo   git, bootstrap    Check/install Git, select/download release or latest, and deploy
echo   releases, versions
echo                     List available GitHub Releases and Git tags for deployment
echo   check, doctor     Check required software ^(Git, Python, Node, Docker^) ^& install missing
echo   vps, remote       Deploy CrossPanel from Windows to a remote Linux VPS via SSH
echo   docker            Deploy/update on this Windows host/VPS using Docker Compose
echo   native            Build and launch production Backend + Frontend on Windows VPS
echo   status            Check deployment status ^(local or remote with --host^)
echo   update            Ensure Git, pull latest or selected release, and optionally redeploy
echo   install-git       Ensure Git is installed on Windows
echo   install-python    Ensure Python 3.10+ ^(with venv ^& pip^) is installed on Windows
echo   install-node      Ensure Node.js 18+ ^(with npm^) is installed on Windows
echo   help              Show this help message
echo.
echo Options:
echo   --version ^<ver^>, --release ^<ver^>
echo                          Release version/tag to download ^& deploy:
echo                          'latest' ^(or 'last'^), 'select' ^(interactive menu^),
echo                          a specific tag ^(e.g. v1.2.0^), or a branch ^(e.g. master^)
echo   --repo ^<url^>           Git repository URL ^(default: https://github.com/novhun/crosspanel.git^)
echo   --branch ^<branch^>      Git branch to clone/pull ^(default: master^)
echo   --from-git             Clone or pull latest from Git before deploying
echo   --host ^<user@ip^>       Remote VPS SSH target ^(e.g. root@203.0.113.10^)
echo   --port ^<port^>          Remote SSH port ^(default: 22^)
echo   --key ^<path^>           Path to SSH private key
echo   --dir ^<path^>           Install directory ^(local Git clone or remote VPS dir^)
echo   --mode ^<docker^|native^> Deployment mode ^(default: auto/docker^)
echo   --domain ^<domain^>      Domain name for Nginx reverse proxy ^(native mode^)
echo   --ssl                  Provision Let's Encrypt SSL via Certbot ^(requires --domain^)
echo   --no-install           For 'check'/'doctor': audit software only without auto-installing
echo.
echo Examples:
echo   deploy.cmd releases
echo   deploy.cmd git --version latest --mode native
echo   deploy.cmd git --version select --mode native
echo   deploy.cmd git --version v1.2.0 --mode docker
echo   deploy.cmd native --version latest
echo   deploy.cmd update --version latest
echo   deploy.cmd check
echo   deploy.cmd vps --host root@203.0.113.10 --mode native --domain panel.example.com --ssl
echo.
exit /b 0

:: ============================================================================
:: Release Version Discovery, Interactive Selection & Git Checkout
:: ============================================================================
:fetch_remote_versions
set "LATEST_TAG="
set "VERSION_COUNT=0"
set "VER_LIST_FILE=%TEMP%\crosspanel-versions.txt"
if exist "%VER_LIST_FILE%" del /f /q "%VER_LIST_FILE%" >nul 2>&1

:: Query GitHub Releases API (if GitHub repo)
for /f "usebackq delims=" %%T in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='%REPO_URL%'; if ($u -match 'github\.com[:/]([^/]+/[^/.]+)') { $slug=$matches[1]; try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $hdr=@{'User-Agent'='CrossPanel-Deploy';'Accept'='application/vnd.github+json'}; if ($env:GITHUB_TOKEN) { $hdr['Authorization']='Bearer ' + $env:GITHUB_TOKEN }; $rels=Invoke-RestMethod -Uri ('https://api.github.com/repos/' + $slug + '/releases?per_page=20') -Headers $hdr -TimeoutSec 10; foreach ($r in $rels) { if ($r.tag_name -and -not $r.draft) { Write-Output $r.tag_name } } } catch {} }" 2^>nul`) do (
    if not "%%T"=="" (
        if not defined LATEST_TAG set "LATEST_TAG=%%T"
        echo %%T>>"%VER_LIST_FILE%"
    )
)

:: Also query remote Git tags via git ls-remote (sorted newest semver first)
if defined GIT_EXE (
    for /f "usebackq tokens=2" %%R in (`"!GIT_EXE!" ls-remote --tags --refs --sort=-v:refname "%REPO_URL%" 2^>nul`) do (
        set "TAG_NAME=%%R"
        set "TAG_NAME=!TAG_NAME:refs/tags/=!"
        if not "!TAG_NAME!"=="" (
            if not defined LATEST_TAG set "LATEST_TAG=!TAG_NAME!"
            echo !TAG_NAME!>>"%VER_LIST_FILE%"
        )
    )
)

:: Deduplicate into VER_1..VER_20
if exist "%VER_LIST_FILE%" (
    for /f "usebackq delims=" %%V in (`powershell -NoProfile -Command "Get-Content '%VER_LIST_FILE%' | Where-Object { $_ -and $_.Trim() -ne '' } | Select-Object -Unique -First 20" 2^>nul`) do (
        set /a VERSION_COUNT+=1
        set "VER_!VERSION_COUNT!=%%V"
    )
    del /f /q "%VER_LIST_FILE%" >nul 2>&1
)

if defined LATEST_TAG (
    set "LATEST_DESC=!LATEST_TAG! (Latest stable release)"
) else (
    set "LATEST_DESC=%BRANCH% (Latest commit on %BRANCH%)"
)
exit /b 0

:select_version_interactive
call :fetch_remote_versions
echo.
echo Select CrossPanel version to download ^& deploy:
echo   [1] latest  -^> !LATEST_DESC! ^(recommended^)
echo   [2] %BRANCH%   -^> Latest development branch ^(%BRANCH%^)
set "MENU_COUNT=2"
set "MENU_1=latest"
set "MENU_2=%BRANCH%"
if !VERSION_COUNT! gtr 0 (
    for /l %%I in (1,1,!VERSION_COUNT!) do (
        if !MENU_COUNT! lss 17 (
            set /a MENU_COUNT+=1
            set "VTAG=!VER_%%I!"
            set "MENU_!MENU_COUNT!=!VTAG!"
            if /i "!VTAG!"=="!LATEST_TAG!" (
                echo   [!MENU_COUNT!] !VTAG!  ^(Latest Release^)
            ) else (
                echo   [!MENU_COUNT!] !VTAG!
            )
        )
    )
)
echo.
set "USER_CHOICE="
set /p "USER_CHOICE=Choose version [1-!MENU_COUNT!] or enter a tag/branch name [1]: "
if "!USER_CHOICE!"=="" set "USER_CHOICE=1"
set "SELECTED_ITEM="
for /l %%N in (1,1,!MENU_COUNT!) do (
    if "!USER_CHOICE!"=="%%N" set "SELECTED_ITEM=!MENU_%%N!"
)
if defined SELECTED_ITEM (
    set "RELEASE_VERSION=!SELECTED_ITEM!"
) else (
    set "RELEASE_VERSION=!USER_CHOICE!"
)
echo [INFO] Selected version: !RELEASE_VERSION!
exit /b 0

:resolve_release_ref
set "REQ_VER=%RELEASE_VERSION%"
if /i "%REQ_VER%"=="select" (
    call :select_version_interactive
    set "REQ_VER=!RELEASE_VERSION!"
)
if /i "!REQ_VER!"=="prompt" (
    call :select_version_interactive
    set "REQ_VER=!RELEASE_VERSION!"
)
if /i "!REQ_VER!"=="choose" (
    call :select_version_interactive
    set "REQ_VER=!RELEASE_VERSION!"
)

if "!REQ_VER!"=="" (
    set "RESOLVED_REF=%BRANCH%"
    set "RESOLVED_REF_TYPE=branch"
    exit /b 0
)

if /i "!REQ_VER!"=="latest" goto :resolve_latest_ver
if /i "!REQ_VER!"=="last" goto :resolve_latest_ver
goto :resolve_explicit_ver

:resolve_latest_ver
echo [INFO] Resolving latest release from %REPO_URL%...
call :fetch_remote_versions
if defined LATEST_TAG (
    set "RESOLVED_REF=!LATEST_TAG!"
    set "RESOLVED_REF_TYPE=tag"
    echo [SUCCESS] Resolved 'latest' -^> release tag '!RESOLVED_REF!'.
) else (
    set "RESOLVED_REF=%BRANCH%"
    set "RESOLVED_REF_TYPE=branch"
    echo [INFO] No GitHub Releases or tags found yet; using latest commit on branch '!RESOLVED_REF!'.
)
exit /b 0

:resolve_explicit_ver
call :fetch_remote_versions
set "MATCHED_TAG="
if !VERSION_COUNT! gtr 0 (
    for /l %%I in (1,1,!VERSION_COUNT!) do (
        if /i "!VER_%%I!"=="!REQ_VER!" set "MATCHED_TAG=!VER_%%I!"
        if /i "!VER_%%I!"=="v!REQ_VER!" set "MATCHED_TAG=!VER_%%I!"
    )
)
if defined MATCHED_TAG (
    set "RESOLVED_REF=!MATCHED_TAG!"
    set "RESOLVED_REF_TYPE=tag"
    echo [INFO] Resolved release tag: !RESOLVED_REF!
) else (
    set "RESOLVED_REF=!REQ_VER!"
    set "RESOLVED_REF_TYPE=branch"
    echo [INFO] Using Git ref/branch: !RESOLVED_REF!
)
exit /b 0

:ensure_repo_from_git
set "APP_DIR="
if /i "%INSTALL_DIR_SET%"=="true" (
    if /i not "%ACTION%"=="vps" (
        if /i not "%ACTION%"=="remote" set "APP_DIR=%REMOTE_DIR%"
    )
)
if not defined APP_DIR (
    if exist "%SCRIPT_DIR%\backend\app\main.py" (
        if exist "%SCRIPT_DIR%\frontend\package.json" set "APP_DIR=%SCRIPT_DIR%"
    )
)
if not defined APP_DIR (
    if exist "%SCRIPT_DIR%\crosspanel\backend\app\main.py" (
        if exist "%SCRIPT_DIR%\crosspanel\frontend\package.json" set "APP_DIR=%SCRIPT_DIR%\crosspanel"
    )
)
if not defined APP_DIR set "APP_DIR=%SCRIPT_DIR%\crosspanel"

set "NEED_GIT_SYNC=false"
if /i "%FROM_GIT%"=="true" set "NEED_GIT_SYNC=true"
if not exist "!APP_DIR!\backend\app\main.py" set "NEED_GIT_SYNC=true"
if not exist "!APP_DIR!\frontend\package.json" set "NEED_GIT_SYNC=true"

if /i "!NEED_GIT_SYNC!"=="false" (
    exit /b 0
)

call :ensure_git
if errorlevel 1 exit /b 1

call :resolve_release_ref

if exist "!APP_DIR!\.git" (
    echo [INFO] Syncing CrossPanel ^(!RESOLVED_REF_TYPE!: !RESOLVED_REF!^) from %REPO_URL% in !APP_DIR!...
    "!GIT_EXE!" -C "!APP_DIR!" fetch --tags --force "%REPO_URL%"
    if errorlevel 1 "!GIT_EXE!" -C "!APP_DIR!" fetch --tags --force origin
    if /i "!RESOLVED_REF_TYPE!"=="tag" (
        "!GIT_EXE!" -C "!APP_DIR!" checkout -f "tags/!RESOLVED_REF!"
        if errorlevel 1 "!GIT_EXE!" -C "!APP_DIR!" checkout -f "!RESOLVED_REF!"
    ) else (
        "!GIT_EXE!" -C "!APP_DIR!" fetch "%REPO_URL%" "!RESOLVED_REF!"
        if errorlevel 1 "!GIT_EXE!" -C "!APP_DIR!" fetch origin "!RESOLVED_REF!"
        "!GIT_EXE!" -C "!APP_DIR!" checkout "!RESOLVED_REF!" >nul 2>&1
        "!GIT_EXE!" -C "!APP_DIR!" pull --ff-only "%REPO_URL%" "!RESOLVED_REF!"
        if errorlevel 1 (
            echo [WARN] Fast-forward pull skipped ^(local modifications or branch mismatch^); keeping existing checkout.
        )
    )
) else (
    echo [INFO] Cloning CrossPanel ^(!RESOLVED_REF_TYPE!: !RESOLVED_REF!^) from %REPO_URL% into !APP_DIR!...
    "!GIT_EXE!" clone --branch "!RESOLVED_REF!" "%REPO_URL%" "!APP_DIR!"
    if errorlevel 1 (
        echo [WARN] Ref '!RESOLVED_REF!' not directly cloneable; cloning default branch...
        "!GIT_EXE!" clone "%REPO_URL%" "!APP_DIR!"
        if errorlevel 1 (
            echo [ERROR] Failed to clone CrossPanel from %REPO_URL%.
            exit /b 1
        )
        if /i "!RESOLVED_REF_TYPE!"=="tag" (
            "!GIT_EXE!" -C "!APP_DIR!" fetch --tags --force "%REPO_URL%"
            "!GIT_EXE!" -C "!APP_DIR!" checkout -f "tags/!RESOLVED_REF!"
            if errorlevel 1 "!GIT_EXE!" -C "!APP_DIR!" checkout -f "!RESOLVED_REF!"
        )
    )
)

if not exist "!APP_DIR!\backend\app\main.py" (
    echo [ERROR] Downloaded directory '!APP_DIR!' does not contain CrossPanel ^(backend\app\main.py missing^).
    exit /b 1
)
echo [SUCCESS] CrossPanel source is ready at: !APP_DIR! ^(!RESOLVED_REF!^)
exit /b 0

:: ============================================================================
:: Git Detection & Automatic Installation Helpers
:: ============================================================================
:ensure_git
call :find_git
if errorlevel 1 (
    call :install_git
)
if not defined GIT_EXE (
    echo [ERROR] Unable to find or install Git.
    echo Please install Git manually from https://git-scm.com/download/win and try again.
    exit /b 1
)
for %%F in ("%GIT_EXE%") do set "GIT_DIR=%%~dpF"
if "%GIT_DIR:~-1%"=="\" set "GIT_DIR=%GIT_DIR:~0,-1%"
set "PATH=%GIT_DIR%;%PATH%"
echo [INFO] Using Git: %GIT_EXE%
"%GIT_EXE%" --version
exit /b 0

:find_git
set "GIT_EXE="
for /f "usebackq delims=" %%I in (`where git.exe 2^>nul`) do (
    if exist "%%I" (
        "%%I" --version >nul 2>&1
        if not errorlevel 1 (
            set "GIT_EXE=%%I"
            exit /b 0
        )
    )
)
for %%G in (
    "%ProgramFiles%\Git\cmd\git.exe"
    "%ProgramFiles%\Git\bin\git.exe"
    "%ProgramFiles(x86)%\Git\cmd\git.exe"
    "%LOCALAPPDATA%\Programs\Git\cmd\git.exe"
    "C:\Git\cmd\git.exe"
) do (
    if exist %%G (
        %%G --version >nul 2>&1
        if not errorlevel 1 (
            set "GIT_EXE=%%~G"
            exit /b 0
        )
    )
)
exit /b 1

:install_git
echo [WARN] Git was not found. Attempting automatic installation...

where winget >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Installing Git for Windows via winget...
    winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements --silent
    call :refresh_path
    call :find_git
    if not errorlevel 1 exit /b 0
)

where choco >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Installing Git for Windows via Chocolatey...
    choco install git -y
    call :refresh_path
    call :find_git
    if not errorlevel 1 exit /b 0
)

set "GIT_ARCH_PATTERN=64-bit.exe"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "GIT_ARCH_PATTERN=arm64.exe"
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" (
    if "%PROCESSOR_ARCHITEW6432%"=="" set "GIT_ARCH_PATTERN=32-bit.exe"
)
set "GIT_INSTALLER=%TEMP%\crosspanel-git-setup.exe"
if exist "%GIT_INSTALLER%" del /f /q "%GIT_INSTALLER%" >nul 2>&1

echo [INFO] Downloading latest official Git for Windows installer from GitHub...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/git-for-windows/git/releases/latest' -Headers @{'User-Agent'='CrossPanel'}; $asset = $rel.assets | Where-Object { $_.name -like 'Git-*-!GIT_ARCH_PATTERN!' } | Select-Object -First 1; if (-not $asset) { $asset = $rel.assets | Where-Object { $_.name -like 'Git-*-64-bit.exe' } | Select-Object -First 1 }; if ($asset) { Invoke-WebRequest -Uri $asset.browser_download_url -OutFile '!GIT_INSTALLER!' }"

if not exist "%GIT_INSTALLER%" (
    echo [ERROR] Failed to download Git for Windows installer.
    exit /b 1
)

echo [INFO] Installing Git for Windows silently...
"%GIT_INSTALLER%" /VERYSILENT /NORESTART /NOCANCEL /SP- /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS
del /f /q "%GIT_INSTALLER%" >nul 2>&1

call :refresh_path
call :find_git
exit /b %errorlevel%

:: ============================================================================
:: Python 3.10+ Detection & Automatic Installation Helpers
:: ============================================================================
:ensure_python
call :find_python
if errorlevel 1 (
    call :install_python
)
if not defined PYTHON_EXE (
    echo [ERROR] Unable to find or install Python 3.10+ ^(with venv ^& ensurepip^).
    echo Please install Python 3.10+ manually from https://www.python.org/downloads/ and try again.
    exit /b 1
)
for %%F in ("%PYTHON_EXE%") do set "PYTHON_DIR=%%~dpF"
if "%PYTHON_DIR:~-1%"=="\" set "PYTHON_DIR=%PYTHON_DIR:~0,-1%"
set "PATH=%PYTHON_DIR%;%PYTHON_DIR%\Scripts;%PATH%"
echo [INFO] Using Python: %PYTHON_EXE%
"%PYTHON_EXE%" --version
exit /b 0

:find_python
set "PYTHON_EXE="
for /f "usebackq delims=" %%I in (`python -c "import sys, venv, ensurepip; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310); print(sys.executable)" 2^>nul`) do (
    if exist "%%I" (
        set "PYTHON_EXE=%%I"
        exit /b 0
    )
)
for /f "usebackq delims=" %%I in (`py -3 -c "import sys, venv, ensurepip; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310); print(sys.executable)" 2^>nul`) do (
    if exist "%%I" (
        set "PYTHON_EXE=%%I"
        exit /b 0
    )
)
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    "%ProgramFiles%\Python313\python.exe"
    "%ProgramFiles%\Python312\python.exe"
    "%ProgramFiles%\Python311\python.exe"
    "%ProgramFiles%\Python310\python.exe"
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
    "C:\Python310\python.exe"
) do (
    if exist %%P (
        %%P -c "import sys, venv, ensurepip; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310)" >nul 2>&1
        if not errorlevel 1 (
            set "PYTHON_EXE=%%~P"
            exit /b 0
        )
    )
)
exit /b 1

:refresh_path
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[System.Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [System.Environment]::GetEnvironmentVariable('Path','User')" 2^>nul`) do (
    if not "%%P"=="" set "PATH=%%P;%PATH%"
)
exit /b 0

:install_python
echo [WARN] Python 3.10+ ^(with venv ^& ensurepip^) was not found. Attempting automatic installation...

where winget >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Installing Python 3.12 via winget...
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements --silent
    call :refresh_path
    call :find_python
    if not errorlevel 1 exit /b 0
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements --silent
    call :refresh_path
    call :find_python
    if not errorlevel 1 exit /b 0
)

where choco >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Installing Python 3.12 via Chocolatey...
    choco install python312 -y
    call :refresh_path
    call :find_python
    if not errorlevel 1 exit /b 0
)

set "PY_VER=3.12.10"
set "PY_ARCH_SUFFIX=-amd64"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "PY_ARCH_SUFFIX=-arm64"
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" (
    if "%PROCESSOR_ARCHITEW6432%"=="" set "PY_ARCH_SUFFIX="
)
set "PY_URL=https://www.python.org/ftp/python/%PY_VER%/python-%PY_VER%%PY_ARCH_SUFFIX%.exe"
set "PY_INSTALLER=%TEMP%\crosspanel-python-%PY_VER%.exe"

echo [INFO] Downloading official Python %PY_VER% installer from python.org...
where curl.exe >nul 2>&1
if not errorlevel 1 (
    curl.exe -fsSL "%PY_URL%" -o "%PY_INSTALLER%"
)
if not exist "%PY_INSTALLER%" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%PY_URL%' -OutFile '%PY_INSTALLER%'"
)
if not exist "%PY_INSTALLER%" (
    echo [ERROR] Failed to download Python installer from %PY_URL%
    exit /b 1
)

echo [INFO] Installing Python %PY_VER% silently ^(PrependPath=1, Include_pip=1^)...
"%PY_INSTALLER%" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_pip=1 SimpleInstall=1
del /f /q "%PY_INSTALLER%" >nul 2>&1

call :refresh_path
call :find_python
exit /b %errorlevel%

:: ============================================================================
:: Node.js 18+ Detection & Automatic Installation Helpers
:: ============================================================================
:ensure_node
call :find_node
if errorlevel 1 (
    call :install_node
)
if not defined NODE_EXE (
    echo [ERROR] Unable to find or install Node.js 18+ ^(with npm^).
    echo Please install Node.js 18+ manually from https://nodejs.org/ and try again.
    exit /b 1
)
for %%F in ("%NODE_EXE%") do set "NODE_DIR=%%~dpF"
if "%NODE_DIR:~-1%"=="\" set "NODE_DIR=%NODE_DIR:~0,-1%"
set "PATH=%NODE_DIR%;%PATH%"
echo [INFO] Using Node.js: %NODE_EXE%
"%NODE_EXE%" --version
exit /b 0

:find_node
set "NODE_EXE="
for /f "usebackq delims=" %%I in (`node -e "if(Math.floor(parseInt(process.versions.node,10)/18)===0)process.exit(1);console.log(process.execPath)" 2^>nul`) do (
    if exist "%%I" (
        for %%D in ("%%I") do (
            if exist "%%~dpDnpm.cmd" (
                set "NODE_EXE=%%I"
                exit /b 0
            )
        )
        where npm.cmd >nul 2>&1
        if not errorlevel 1 (
            set "NODE_EXE=%%I"
            exit /b 0
        )
    )
)
for %%N in (
    "%ProgramFiles%\nodejs\node.exe"
    "%LOCALAPPDATA%\Programs\nodejs\node.exe"
    "%APPDATA%\nvm\current\node.exe"
    "C:\nodejs\node.exe"
) do (
    if exist %%N (
        %%N -e "if(Math.floor(parseInt(process.versions.node,10)/18)===0)process.exit(1)" >nul 2>&1
        if not errorlevel 1 (
            if exist "%%~dpNnpm.cmd" (
                set "NODE_EXE=%%~N"
                exit /b 0
            )
        )
    )
)
exit /b 1

:install_node
echo [WARN] Node.js 18+ ^(with npm^) was not found. Attempting automatic installation...

where winget >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Installing Node.js LTS via winget...
    winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements --silent
    call :refresh_path
    call :find_node
    if not errorlevel 1 exit /b 0
)

where choco >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Installing Node.js LTS via Chocolatey...
    choco install nodejs-lts -y
    call :refresh_path
    call :find_node
    if not errorlevel 1 exit /b 0
)

set "NODE_VER=22.16.0"
set "NODE_ARCH=x64"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "NODE_ARCH=arm64"
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" (
    if "%PROCESSOR_ARCHITEW6432%"=="" set "NODE_ARCH=x86"
)
set "NODE_URL=https://nodejs.org/dist/v%NODE_VER%/node-v%NODE_VER%-win-%NODE_ARCH%.zip"
set "NODE_ZIP=%TEMP%\crosspanel-node-v%NODE_VER%.zip"
set "NODE_EXTRACT_TMP=%TEMP%\crosspanel-node-extract"
set "NODE_INSTALL_DIR=%LOCALAPPDATA%\Programs\nodejs"

echo [INFO] Downloading official Node.js v%NODE_VER% ^(%NODE_ARCH%^) from nodejs.org...
where curl.exe >nul 2>&1
if not errorlevel 1 (
    curl.exe -fsSL "%NODE_URL%" -o "%NODE_ZIP%"
)
if not exist "%NODE_ZIP%" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%NODE_URL%' -OutFile '%NODE_ZIP%'"
)
if not exist "%NODE_ZIP%" (
    echo [ERROR] Failed to download Node.js archive from %NODE_URL%
    exit /b 1
)

echo [INFO] Extracting Node.js v%NODE_VER% to %NODE_INSTALL_DIR%...
if exist "%NODE_EXTRACT_TMP%" rmdir /s /q "%NODE_EXTRACT_TMP%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Path '%NODE_ZIP%' -DestinationPath '%NODE_EXTRACT_TMP%' -Force"
del /f /q "%NODE_ZIP%" >nul 2>&1

if exist "%NODE_EXTRACT_TMP%\node-v%NODE_VER%-win-%NODE_ARCH%\node.exe" (
    if exist "%NODE_INSTALL_DIR%" rmdir /s /q "%NODE_INSTALL_DIR%"
    if not exist "%LOCALAPPDATA%\Programs" mkdir "%LOCALAPPDATA%\Programs"
    move "%NODE_EXTRACT_TMP%\node-v%NODE_VER%-win-%NODE_ARCH%" "%NODE_INSTALL_DIR%" >nul
    rmdir /s /q "%NODE_EXTRACT_TMP%" >nul 2>&1
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$d='%NODE_INSTALL_DIR%'; $p=[Environment]::GetEnvironmentVariable('Path','User'); if ($p -notlike \"*$d*\") { [Environment]::SetEnvironmentVariable('Path', ($d + ';' + $p).Trim(';'), 'User') }" >nul 2>&1
)

call :refresh_path
call :find_node
exit /b %errorlevel%
