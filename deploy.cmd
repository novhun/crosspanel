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
if /i "%ACTION%"=="install-python" goto :install_python_cmd
if /i "%ACTION%"=="install-node" goto :install_node_cmd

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

:: Ensure Python 3.10+ (with venv & ensurepip) is available before building backend
if exist "%~dp0backend\venv\Scripts\python.exe" (
    "%~dp0backend\venv\Scripts\python.exe" -c "import sys; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310)" >nul 2>&1
    if errorlevel 1 (
        echo [WARN] Existing backend\venv uses an unsupported or broken Python. Rebuilding...
        rmdir /s /q "%~dp0backend\venv"
    )
)
if not exist "%~dp0backend\venv\Scripts\python.exe" (
    call :ensure_python
    if errorlevel 1 exit /b 1
)

:: Ensure Node.js 18+ (with npm) is available before building frontend
call :ensure_node
if errorlevel 1 exit /b 1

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

:: ============================================================================
:: Standalone Python 3.10+ Check / Install Command
:: ============================================================================
:install_python_cmd
call :ensure_python
if errorlevel 1 exit /b 1
echo [SUCCESS] Python 3.10+ environment is ready: %PYTHON_EXE%
exit /b 0

:: ============================================================================
:: Standalone Node.js 18+ Check / Install Command
:: ============================================================================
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
echo   vps, remote     Deploy CrossPanel from Windows to a remote Linux VPS via SSH
echo   docker          Deploy/update on this Windows host/VPS using Docker Compose
echo   native          Build and launch production Backend + Frontend on Windows VPS
echo   status          Check deployment status (local or remote with --host)
echo   install-python  Ensure Python 3.10+ (with venv ^& pip) is installed on Windows
echo   install-node    Ensure Node.js 18+ (with npm) is installed on Windows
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
echo   deploy.cmd install-python
echo   deploy.cmd install-node
echo.
exit /b 0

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
