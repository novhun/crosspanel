@echo off
setlocal enabledelayedexpansion

title CrossPanel Desktop ^& Bootstrapper
set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
cd /d "%SCRIPT_DIR%"

:: Default Git & runtime options
set "REPO_URL=https://github.com/novhun/crosspanel.git"
set "BRANCH=master"
set "BRANCH_SET=false"
set "RELEASE_VERSION="
set "RESOLVED_REF="
set "RESOLVED_REF_TYPE=branch"
set "TARGET_DIR="
set "FROM_GIT=false"
set "DEPLOY_AFTER="
set "CHECK_ONLY=false"
set "LIST_VERSIONS=false"
set "PASSTHROUGH_ARGS="

:parse_args
if "%~1"=="" goto :parse_args_done
if /i "%~1"=="--help" goto :show_help
if /i "%~1"=="-h" goto :show_help
if /i "%~1"=="--from-git" (
    set "FROM_GIT=true"
    shift
    goto :parse_args
)
if /i "%~1"=="--update" (
    set "FROM_GIT=true"
    shift
    goto :parse_args
)
if /i "%~1"=="--repo" (
    set "REPO_URL=%~2"
    shift
    shift
    goto :parse_args
)
if /i "%~1"=="--branch" (
    set "BRANCH=%~2"
    set "BRANCH_SET=true"
    shift
    shift
    goto :parse_args
)
if /i "%~1"=="--version" (
    set "RELEASE_VERSION=%~2"
    set "FROM_GIT=true"
    shift
    shift
    goto :parse_args
)
if /i "%~1"=="--release" (
    set "RELEASE_VERSION=%~2"
    set "FROM_GIT=true"
    shift
    shift
    goto :parse_args
)
if /i "%~1"=="--versions" (
    set "LIST_VERSIONS=true"
    shift
    goto :parse_args
)
if /i "%~1"=="--list-versions" (
    set "LIST_VERSIONS=true"
    shift
    goto :parse_args
)
if /i "%~1"=="--dir" (
    set "TARGET_DIR=%~2"
    shift
    shift
    goto :parse_args
)
if /i "%~1"=="--deploy" (
    set "DEPLOY_AFTER=native"
    shift
    goto :parse_args
)
if /i "%~1"=="--deploy-native" (
    set "DEPLOY_AFTER=native"
    shift
    goto :parse_args
)
if /i "%~1"=="--deploy-docker" (
    set "DEPLOY_AFTER=docker"
    shift
    goto :parse_args
)
if /i "%~1"=="--check" (
    set "CHECK_ONLY=true"
    shift
    goto :parse_args
)
set "PASSTHROUGH_ARGS=!PASSTHROUGH_ARGS! %1"
shift
goto :parse_args

:parse_args_done

echo ====================================================
echo       CrossPanel Desktop ^& Software Bootstrapper
echo ====================================================

:: 1. Ensure Git is installed (required for downloads/updates and Git deployments)
call :ensure_git
if errorlevel 1 (
    pause
    exit /b 1
)

:: 1b. If --versions / --list-versions was passed, list releases and exit
if /i "%LIST_VERSIONS%"=="true" (
    call :list_versions_cmd
    exit /b 0
)

:: 2. If --check was passed, also verify/install Python & Node and exit
if /i "%CHECK_ONLY%"=="true" (
    call :ensure_python
    if errorlevel 1 (
        pause
        exit /b 1
    )
    call :ensure_node
    if errorlevel 1 (
        pause
        exit /b 1
    )
    echo.
    echo [SUCCESS] All required software ^(Git, Python 3.10+, Node.js 18+^) is installed and ready!
    exit /b 0
)

:: 3. Locate or download CrossPanel repository from Git
call :ensure_repo_from_git
if errorlevel 1 (
    pause
    exit /b 1
)
cd /d "!APP_DIR!"

:: 4. If user requested deployment after Git download, delegate to deploy.cmd
if not "%DEPLOY_AFTER%"=="" (
    echo [INFO] Running CrossPanel deployment ^(%DEPLOY_AFTER%^) from !APP_DIR!...
    if exist "!APP_DIR!\deploy.cmd" (
        call "!APP_DIR!\deploy.cmd" %DEPLOY_AFTER%
        exit /b !errorlevel!
    ) else (
        echo [ERROR] deploy.cmd was not found in !APP_DIR!.
        pause
        exit /b 1
    )
)

:: 5. Locate valid backend virtual environment Python (3.10+ with pip)
set "VENV_PYTHON="
if exist "!APP_DIR!\backend\venv\Scripts\python.exe" (
    "!APP_DIR!\backend\venv\Scripts\python.exe" -c "import sys; assert sys.version_info.major * 100 + sys.version_info.minor not in range(310)" >nul 2>&1
    if not errorlevel 1 (
        "!APP_DIR!\backend\venv\Scripts\python.exe" -m pip --version >nul 2>&1
        if not errorlevel 1 set "VENV_PYTHON=!APP_DIR!\backend\venv\Scripts\python.exe"
    )
)

if defined VENV_PYTHON (
    set "PYTHON=!VENV_PYTHON!"
    "!PYTHON!" -c "import fastapi, webview" >nul 2>&1
    if errorlevel 1 (
        echo [INFO] Installing missing backend ^& desktop dependencies from backend\requirements.txt...
        "!PYTHON!" -m pip install -r "!APP_DIR!\backend\requirements.txt"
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
        if exist "!APP_DIR!\backend\venv" rmdir /s /q "!APP_DIR!\backend\venv"
        "!PYTHON!" -m venv "!APP_DIR!\backend\venv"
        if not errorlevel 1 (
            if exist "!APP_DIR!\backend\venv\Scripts\python.exe" (
                set "PYTHON=!APP_DIR!\backend\venv\Scripts\python.exe"
                "!PYTHON!" -m pip install --upgrade pip
                "!PYTHON!" -m pip install -r "!APP_DIR!\backend\requirements.txt"
            )
        )
    )
)

:: 6. Ensure Node.js 18+ (with npm) is available for frontend UI build/server
call :ensure_node
if errorlevel 1 (
    pause
    exit /b 1
)

:: 7. Ensure pywebview is available
"!PYTHON!" -c "import webview" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing required pywebview package...
    "!PYTHON!" -m pip install pywebview
    if errorlevel 1 (
        echo [ERROR] Failed to install pywebview.
        pause
        exit /b 1
    )
)

"!PYTHON!" "!APP_DIR!\desktop.py" !PASSTHROUGH_ARGS!

if errorlevel 1 (
    echo.
    echo [ERROR] CrossPanel Desktop stopped unexpectedly.
    pause
    exit /b 1
)
exit /b 0

:: ============================================================================
:: Help
:: ============================================================================
:show_help
echo ====================================================
echo       CrossPanel Desktop ^& Software Bootstrapper
echo ====================================================
echo.
echo Usage: desktop.cmd [options]
echo.
echo Automatic Behavior:
echo   - Checks and auto-installs missing Git, Python 3.10+, and Node.js 18+.
echo   - If CrossPanel source is missing in this folder, automatically clones it
echo     from GitHub ^(https://github.com/novhun/crosspanel.git^) and launches it.
echo.
echo Options:
echo   --version ^<ver^>, --release ^<ver^>
echo                         Release version/tag to download ^& run:
echo                         'latest' ^(or 'last'^), 'select' ^(interactive menu^),
echo                         a specific tag ^(e.g. v1.2.0^), or a branch ^(e.g. master^)
echo   --versions            List available GitHub Releases and Git tags
echo   --from-git, --update  Clone or pull latest CrossPanel from Git before running
echo   --repo ^<url^>          Custom Git repository URL ^(default: novhun/crosspanel.git^)
echo   --branch ^<branch^>     Git branch to clone/pull ^(default: master^)
echo   --dir ^<path^>          Target directory for Git clone/update
echo   --deploy              Download/update from Git and run 'deploy.cmd native'
echo   --deploy-native       Download/update from Git and run 'deploy.cmd native'
echo   --deploy-docker       Download/update from Git and run 'deploy.cmd docker'
echo   --check               Check and install Git, Python 3.10+, and Node.js 18+ only
echo   --help, -h            Show this help message
echo.
echo Examples:
echo   desktop.cmd
echo   desktop.cmd --versions
echo   desktop.cmd --version latest
echo   desktop.cmd --version select --deploy-native
echo   desktop.cmd --version v1.2.0 --deploy-docker
echo   desktop.cmd --check
echo.
exit /b 0

:: ============================================================================
:: Release Version Discovery, Selection & Automatic Git Download / Update
:: ============================================================================
:fetch_remote_versions
set "LATEST_TAG="
set "VERSION_COUNT=0"
set "VER_LIST_FILE=%TEMP%\crosspanel-desktop-versions.txt"
if exist "%VER_LIST_FILE%" del /f /q "%VER_LIST_FILE%" >nul 2>&1

for /f "usebackq delims=" %%T in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='%REPO_URL%'; if ($u -match 'github\.com[:/]([^/]+/[^/.]+)') { $slug=$matches[1]; try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $hdr=@{'User-Agent'='CrossPanel-Desktop';'Accept'='application/vnd.github+json'}; if ($env:GITHUB_TOKEN) { $hdr['Authorization']='Bearer ' + $env:GITHUB_TOKEN }; $rels=Invoke-RestMethod -Uri ('https://api.github.com/repos/' + $slug + '/releases?per_page=20') -Headers $hdr -TimeoutSec 10; foreach ($r in $rels) { if ($r.tag_name -and -not $r.draft) { Write-Output $r.tag_name } } } catch {} }" 2^>nul`) do (
    if not "%%T"=="" (
        if not defined LATEST_TAG set "LATEST_TAG=%%T"
        echo %%T>>"%VER_LIST_FILE%"
    )
)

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

:list_versions_cmd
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
exit /b 0

:select_version_interactive
call :fetch_remote_versions
echo.
echo Select CrossPanel version to download ^& launch:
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
if not "%TARGET_DIR%"=="" (
    set "APP_DIR=%TARGET_DIR%"
) else (
    if exist "%SCRIPT_DIR%\desktop.py" (
        if exist "%SCRIPT_DIR%\backend\requirements.txt" set "APP_DIR=%SCRIPT_DIR%"
    )
    if not defined APP_DIR (
        if exist "%SCRIPT_DIR%\crosspanel\desktop.py" (
            if exist "%SCRIPT_DIR%\crosspanel\backend\requirements.txt" set "APP_DIR=%SCRIPT_DIR%\crosspanel"
        )
    )
    if not defined APP_DIR set "APP_DIR=%SCRIPT_DIR%\crosspanel"
)

set "NEED_GIT_SYNC=false"
if /i "%FROM_GIT%"=="true" set "NEED_GIT_SYNC=true"
if not exist "!APP_DIR!\desktop.py" set "NEED_GIT_SYNC=true"
if not exist "!APP_DIR!\backend\requirements.txt" set "NEED_GIT_SYNC=true"

if /i "!NEED_GIT_SYNC!"=="false" (
    echo [INFO] Using CrossPanel workspace: !APP_DIR!
    exit /b 0
)

if "%RELEASE_VERSION%"=="" (
    if /i "%BRANCH_SET%"=="false" set "RELEASE_VERSION=latest"
)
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
            echo [WARN] Fast-forward pull skipped ^(local changes or branch mismatch^); continuing with existing checkout.
        )
    )
) else (
    echo [INFO] Downloading CrossPanel ^(!RESOLVED_REF_TYPE!: !RESOLVED_REF!^) from %REPO_URL% into !APP_DIR!...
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

if not exist "!APP_DIR!\desktop.py" (
    echo [ERROR] Downloaded directory '!APP_DIR!' does not contain desktop.py.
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
