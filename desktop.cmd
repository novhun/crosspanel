@echo off
setlocal enabledelayedexpansion

title CrossPanel Desktop Application
cd /d "%~dp0"

:: Locate valid backend virtual environment Python (3.10+ with pip)
set "VENV_PYTHON="
if exist "%~dp0backend\venv\Scripts\python.exe" (
    "%~dp0backend\venv\Scripts\python.exe" -c "import sys; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310)" >nul 2>&1
    if not errorlevel 1 (
        "%~dp0backend\venv\Scripts\python.exe" -m pip --version >nul 2>&1
        if not errorlevel 1 set "VENV_PYTHON=%~dp0backend\venv\Scripts\python.exe"
    )
)

if defined VENV_PYTHON (
    set "PYTHON=%VENV_PYTHON%"
    "%PYTHON%" -c "import fastapi, webview" >nul 2>&1
    if errorlevel 1 (
        echo [INFO] Installing missing backend ^& desktop dependencies from backend\requirements.txt...
        "%PYTHON%" -m pip install -r "%~dp0backend\requirements.txt"
    )
) else (
    call :ensure_python
    if errorlevel 1 (
        pause
        exit /b 1
    )
    set "PYTHON=!PYTHON_EXE!"
    "!PYTHON!" -c "import fastapi, webview" >nul 2>&1
    if errorlevel 1 (
        echo [INFO] Setting up backend virtual environment for CrossPanel Desktop...
        if exist "%~dp0backend\venv" rmdir /s /q "%~dp0backend\venv"
        "!PYTHON!" -m venv "%~dp0backend\venv"
        if not errorlevel 1 (
            if exist "%~dp0backend\venv\Scripts\python.exe" (
                set "PYTHON=%~dp0backend\venv\Scripts\python.exe"
                "!PYTHON!" -m pip install --upgrade pip
                "!PYTHON!" -m pip install -r "%~dp0backend\requirements.txt"
            )
        )
    )
)

:: Ensure Node.js 18+ (with npm) is available for frontend UI server
call :ensure_node
if errorlevel 1 (
    pause
    exit /b 1
)

:: Ensure pywebview is available
"%PYTHON%" -c "import webview" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing required pywebview package...
    "%PYTHON%" -m pip install pywebview
    if errorlevel 1 (
        echo [ERROR] Failed to install pywebview.
        pause
        exit /b 1
    )
)

"%PYTHON%" "%~dp0desktop.py" %*

if errorlevel 1 (
    echo.
    echo [ERROR] CrossPanel Desktop stopped unexpectedly.
    pause
    exit /b 1
)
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
