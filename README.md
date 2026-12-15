# CrossPanel — Multi-OS DevOps Control Panel

> **All-in-One Multi-OS DevOps Workspace & Hosting Control Panel**
> *Open-Source & Free Forever — Zero Pro Paywalls · Single-Port Backend UI (`:8000`) · Native Linux, macOS & Windows Support*

---

## Overview

**CrossPanel** is an open-source, cross-platform server management and DevOps control panel built with **FastAPI** (Python, `400+` API routes, SQLite) and **React 19 + TanStack Start + TypeScript + Tailwind CSS v4**.

It runs natively across **Linux** (`systemd`, `ufw`, `apt`/`dnf`), **macOS** (`brew services`, `socketfilterfw` + `pf`, APFS telemetry, Docker Desktop / Colima), and **Windows** (Windows Services, Defender Firewall, portable native installers, `winget`/`choco` fallback, UAC elevation, Docker Desktop) with **100% live host telemetry and real system execution** — and serves the built production Web UI directly from FastAPI on `http://localhost:8000/` with no separate Node server required.

---

## Key Features

1. **Live System Monitor, Historical Resource Charts & Log Auto-Clean (`/`, `/logs`)**

   - Real-time CPU, RAM, APFS/Root Disk, Network Throughput (`KB/s` / `MB/s`, total Sent/Recv `GB`), and Disk I/O (`MB/s` Read/Write).
   - **Persistent SQLite Telemetry Collector** (10s sampling) with interactive Recharts area charts filtered by **`5m`, `15m`, `30m`, `1h`, `6h`, `1 Day`, `7 Days`, `This Month`, `30 Days`, or `Any Date`**, plus **Data Table**, **Export CSV**, and **Clear History**.
   - **Unified Log Center** across 9 categories (`All`, `System`, `Service`, `Website`, `Database`, `Terminal`, `SSH`, `FTP`, `Panel`) with live **Log Storage footprint** (auto-scaling `B` / `KB` / `MB` / `GB`), 1-click **Clean Logs**, and configurable **Auto-Clean Retention** (`30 days` default or custom `1–365 days`).
2. **Production Websites, Load Balancers & Laravel Reverb Proxy (`/website`)**

   - Production **Nginx & Apache** virtual host generator with 9 presets: `Production Auto`, `Reverse Proxy + WS`, **`Load Balancer`**, **`Laravel Reverb / WS Proxy`**, `SPA (React/Vue/Flutter)`, `PHP-FPM`, `Laravel` (`/public`), `WordPress`, and `Static Hardened`.
   - Built-in hardening: TLS 1.2/1.3, HTTP/2, HTTP→HTTPS `301` redirect, HSTS & security headers, Gzip/Deflate, immutable static caching, `.env`/dotfile blocking, **Rate Limiting**, and **CORS**.
   - **Load Balancer** upstream pools (`Least Connections`, `Round Robin`, `IP Hash / Sticky Sessions`, per-node weights, backup failover) and **Laravel Reverb** `/app` & `/apps` WebSocket proxying (`3600s` timeout).
   - Live syntax validation (`nginx -t` / `apachectl -t`), **automatic rollback** on syntax error, graceful reload, WordPress control, SSL issuance, and real-time `.env` sync with Deployments.
3. **Vercel-Style Auto-Deploy, Native App Catalog & Live Build Logs (`/deployments`, `/applications`)**

   - Automatic framework detection & deployment for **Next.js, Nuxt, React/Vite, Vue, Flutter Web, Node.js, FastAPI, Django, Flask, Laravel, C# ASP.NET Core / Blazor (.NET), Go, and Static ZIP** from GitHub/GitLab, Git URLs, or ZIP uploads.
   - **One-Click Application Catalog (`/applications`)** supporting native Linux, macOS, and Windows installs (portable ZIP/EXE installers, native PHP/phpMyAdmin, `winget`/`choco`/Homebrew/`apt`/`dnf`, and Docker mode) with live streaming logs and real-time progress in the Task Queue.
   - Real-time **SSE Build Log Streaming**, pre-flight port conflict checks (with 1-click free port suggestions), `.env.example` auto-loading, and automatic Swagger/OpenAPI launch URL detection.
4. **RFC 6238 Two-Factor Authentication (2FA), RBAC & Sub-Accounts (`/login`, `/settings`, `/users`, `/sub-accounts`)**

   - Pure-Python **RFC 6238 TOTP** + **offline local QR code SVG** (secrets never leave your server), compatible with Google Authenticator, Authy, 1Password, Microsoft Authenticator, and Apple Passwords.
   - 2-step login verification with scoped 5-minute challenge tokens, self-service 2FA setup/disable in `/settings`, and admin 2FA enrollment/reset in `/users`.
   - PBKDF2-HMAC-SHA256 password hashing (200,000 iterations), JWT Bearer auth, Personal API Tokens (`X-API-Key`), session audit log, custom login URL, and scoped Sub-Accounts.
5. **Managed Services & Live Running Ports Inspector (`/service`)**

   - Cross-OS Native (`systemd`, `brew services`, Windows Services) & Docker dual-mode control (`Nginx`, `Apache`, `PHP-FPM`, `MariaDB`, `MySQL`, `PostgreSQL`, `Redis`, `MongoDB`, `Docker`).
   - Live **Running Ports** table showing listening TCP ports, PIDs, owning projects, and 1-click **End Port** for unassigned processes.
6. **Docker, Databases, Backups & Cloud Storage (`/docker`, `/databases`, `/backups`, `/cloud`)**

   - Full Docker lifecycle (Containers, Images, Volumes, Networks, Compose stacks, Daemon Start/Stop/Restart/Repair).
   - MySQL, MariaDB, PostgreSQL, Redis, MongoDB, and SQLite management with SQL query runner, backup/restore, auto-saved DB credentials, and **1-click password-free phpMyAdmin** (with automatic Windows PHP extension setup).
   - Cloud storage sync (**S3 / Cloudflare R2 / Google Drive OAuth**) and multi-panel control.
7. **Multi-OS Smart Firewall, WAF, Tunnels, DNS, Cron, Automation & AI Ops (`/security`, `/waf`, `/tunnels`, `/dns`, `/cron`, `/automation`, `/ai`)**

   - Smart Firewall (`ufw`, macOS `socketfilterfw` + `pf` with native admin prompt, Windows Defender Firewall) & WAF attack map.
   - **Cloudflare Tunnels**, **Ngrok**, **FRP** reverse tunnels, and Cloud/Local DNS zones.
   - Cross-OS **Cron Scheduler** with native OS sync & ChatOps alerts, **Jenkins / Ansible / Terraform** automation, **AI Ops Hub** (native Linux, macOS & Windows portable **Ollama** runtime + Local/Cloud LLM Hub + Telegram/Discord/Slack/Teams/Lark/Webhook ChatOps), **Web File Manager** (`/files`), **FTP/SFTP** (`/ftp`), and interactive `xterm.js` **Web Terminal** (`/terminal`).
8. **Release-Tag Self-Updater, Version History & Multi-OS Packaging (`/settings`, `/about`)**

   - 5-section vertical Settings UI (`/settings`) and `/about` with **GitHub Release Tag update checks**, version selector, release notes preview, SHA256-verified OS bundle installation (preserving `.env`, `data/`, DB, and `venv`), and safe panel restart.
   - Built-in version & feature history scripts (`version.sh` / `version.cmd`) with **Antigravity CLI (`agy`)** + zero-dependency Python fallback saving changelogs into `version_feature/`.
   - Local multi-OS release packaging (`build.cmd release` / `./build.sh release`) and automated **GitHub Actions** multi-OS releases (`.github/workflows/release.yml`), Native Desktop App (`pywebview`), and global `csp` CLI (`18` numbered commands).

---

## CrossPanel CLI (`csp`)

Run `csp` from any terminal to view host telemetry and all numbered shortcuts:

```bash
csp                  # Show banner, live host stats, and numbered command table
csp <number>         # Run a command by number (e.g. `csp 1`, `csp 4 ps`)
csp status           # [1]  Live CPU, RAM, Disk, Network & OS summary
csp system <cmd>     # [2]  hardware | processes | kill <pid> | logs
csp service <cmd>    # [3]  list | start | stop | restart | install | uninstall | logs | config
csp docker <cmd>     # [4]  status | ps | start | stop | restart | rm | logs | images | pull | volumes | networks | stacks
csp db <cmd>         # [5]  engines | list | create | delete | backup | backups | restore | query | phpmyadmin
csp deploy <cmd>     # [6]  apps | catalog | install | git | start | stop | restart | delete | logs
csp tunnel <cmd>     # [7]  list | create <name> <port> | stop <name>
csp firewall <cmd>   # [8]  list | add <port> | delete <name> | backup <file> | restore <file>
csp ftp <cmd>        # [9]  status | start | stop | accounts | connections
csp files <cmd>      # [10] ls [path] | read <path> | mkdir <path> | rm <path>
csp users <cmd>      # [11] list | create <user> <email> <pass> | delete <id>
csp automation <cmd> # [12] jenkins <url> <job> | ansible <playbook_path>
csp menu             # [13] Launch interactive terminal control menu
csp doctor           # [14] Verify OS tools, Python venv, Docker, and global `csp` PATH
csp restart          # [15] Restart CrossPanel backend/frontend services
csp update           # [16] Check & apply updates from GitHub (novhun/crosspanel)
csp fix              # [17] Diagnose and repair venv, DB, permissions, and PATH
csp createsuperadmin # [18] Create or promote a superadmin user
```

---

## Project Structure

See [structure.md](./structure.md) for the complete annotated file tree and [feature.md](./feature.md) for the full feature catalog.

```text
crosspanel/
├── .github/workflows/
│   └── release.yml                      # Auto-build Linux/macOS/Windows bundles & publish GitHub Releases on v* tags
├── backend/
│   ├── app/
│   │   ├── controllers/                 # 21 FastAPI controllers (400+ API routes)
│   │   ├── services/                    # 26 services + CLI (`csp`) + os_manager (linux/mac/windows)
│   │   ├── models/                      # SQLAlchemy ORM models (settings, user, ai)
│   │   ├── db/                          # Async SQLAlchemy + SQLite + auto-migration
│   │   └── main.py                      # FastAPI entrypoint + built-in Frontend UI server (:8000)
│   ├── run.sh / run.cmd                 # Safe reload launchers (`--reload-dir app --reload-exclude "data/*"`)
│   └── requirements.txt
├── frontend/
│   ├── .output/public/                  # Built production assets served directly by FastAPI (:8000)
│   ├── src/
│   │   ├── api/                         # 20 typed API clients
│   │   ├── routes/                      # 26 TanStack Router pages
│   │   ├── components/cp/               # Workspace panels, charts, Nginx/Apache generator, 2FA modals
│   │   └── test/                        # 23 Vitest test suites (147 tests)
│   └── package.json
├── scripts/
│   ├── build_native_pkg.py              # Native OS installer builder (.exe, Setup .exe, .dmg, .deb / dpkg)
│   ├── package_release.py               # Portable cross-OS production packager (linux-x64, macos-arm64, windows-x64)
│   └── version_notes.py                 # Release notes generator (agy CLI -> zero-dependency Python fallback)
├── version_feature/                     # Versioned release notes (`vX.Y.Z.md`) & cumulative `HISTORY.md`
├── desktop.py                           # PyWebView native desktop wrapper
├── desktop.sh / desktop.cmd             # Native desktop & bootstrapper (auto-installs Git/Python/Node & clones from Git)
├── run.sh / run.cmd                     # 1-click dev launcher (auto-installs Python/Node; Backend :8000 + Vite :5173)
├── build.sh / build.cmd                 # Full-stack & local multi-OS release build scripts (`release_dist/`)
├── deploy.sh / deploy.cmd               # Standalone Git bootstrapper, software auto-installer, release selector & VPS deploy
├── version.sh / version.cmd             # Semantic version bumper + feature/fix history generator
└── docker-compose.yml                   # Multi-container stack
```

---

## System Requirements

### Hardware Requirements

| Resource             | Minimum (Small VPS / Dev)                     | Recommended (Production)                 | AI Ops (Local Ollama LLM)               |
| :------------------- | :-------------------------------------------- | :--------------------------------------- | :-------------------------------------- |
| **CPU**        | 1 vCPU (`x86_64` / `arm64`)               | 2+ vCPU (`x86_64` / `arm64`)         | 4+ vCPU (or Apple Silicon / NVIDIA GPU) |
| **RAM**        | 1 GB *(+ 1–2 GB swap for frontend builds)* | 2–4 GB+                                 | 8–16 GB+                               |
| **Disk Space** | 2 GB free SSD *(panel, venv, build & logs)* | 10–20 GB+ SSD *(apps, DBs & backups)* | 20–50 GB+ SSD *(LLM model weights)*  |
| **Network**    | Outbound HTTPS (`443`) for Git & packages   | Static Public IPv4 / Domain for SSL      | Outbound HTTPS (`443`)                |

### Supported Operating Systems & Architectures

- **Linux (`x86_64` & `arm64`)**: Ubuntu 20.04 / 22.04 / 24.04 LTS, Debian 11 / 12, RHEL / Rocky / AlmaLinux 8 / 9, Fedora, Arch Linux, Alpine Linux (`systemd`, `ufw`, `apt`/`dnf`/`pacman`/`zypper`/`apk`).
- **macOS (`arm64` Apple Silicon & `x86_64` Intel)**: macOS 12 (Monterey) or newer (`Homebrew`, `socketfilterfw`/`pf`, Docker Desktop / Colima).
- **Windows (`x64` & `arm64`)**: Windows 10, Windows 11, Windows Server 2019 / 2022 (`PowerShell 5.1+`, Windows Services, Defender Firewall, `winget`/`choco`).

### Software & Runtime Prerequisites

> **Zero-Manual-Setup Note:** [`deploy.sh`](./deploy.sh), [`deploy.cmd`](./deploy.cmd), and [`desktop.cmd`](./desktop.cmd) automatically detect and install **Git**, **Python 3.10+**, and **Node.js 18+** if missing. Standalone native installers (`.exe`, `.dmg`, `.deb`) bundle Python and the built UI with **zero runtime dependencies**.

| Component                | Requirement                                                                                         | Notes                                                                                                 |
| :----------------------- | :-------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------- |
| **Git**            | Any recent version                                                                                  | Auto-installed by `deploy.sh` / `deploy.cmd` / `desktop.cmd`                                    |
| **Python**         | `3.10+` (`3.12` recommended) with `venv` & `pip`                                            | Auto-installed if missing; powers FastAPI backend (`:8000`)                                         |
| **Node.js & npm**  | `18+` (`20` / `22 LTS` recommended)                                                           | Auto-installed if missing; needed to build UI (not required at runtime in Single-Port `:8000` mode) |
| **Privileges**     | `root` / `sudo` (Linux) or Administrator (Windows)                                              | Required for systemd services, Nginx, UFW/Defender firewall, and system package installs              |
| **Optional Stack** | Docker Engine + Compose v2, Nginx / Apache, Certbot, MySQL/MariaDB/PostgreSQL/Redis/MongoDB, Ollama | Auto-installed on demand via `deploy.sh` or `/applications`                                       |

### Required Network Ports & Browsers

- **Ports**:
  - `8000/tcp` — CrossPanel Backend API + Built-in Single-Port Web UI (`http://<PUBLIC_IP>:8000/`)
  - `5173/tcp` — Frontend SSR / Vite UI *(optional if serving on port `8000` or behind Nginx)*
  - `80/tcp` & `443/tcp` — HTTP / HTTPS reverse proxy (Nginx / Apache + Let's Encrypt SSL)
  - `22/tcp` — SSH *(for remote VPS deployment)*
- **Browsers**: Latest Chrome / Chromium, Edge, Firefox, or Safari (with WebSocket & SSE support for Live Terminal and Build Logs).

---

## Quick Start

### 1. Direct Download & Deploy (No Git Clone Needed)

Both [`deploy.sh`](./deploy.sh) and [`deploy.cmd`](./deploy.cmd) automatically check and install missing software (**Git**, **Python 3.10+**, **Node.js 18+**, and optional Docker/Nginx), let you **select a release version or `latest`**, download CrossPanel from GitHub, and run deployment immediately.

#### Download and Run `deploy.sh` Directly (Linux / macOS)

Download the raw script with `curl` or `wget`, inspect it if needed, and run it with `bash`:

```bash
RAW_URL="https://raw.githubusercontent.com/novhun/crosspanel/master/deploy.sh"
if [ -f /usr/bin/curl ]; then
  curl -fsSL "$RAW_URL" -o deploy.sh
else
  wget -qO deploy.sh "$RAW_URL"
fi
chmod +x deploy.sh
bash deploy.sh
```

> **Tip — Non-Interactive / Version-Pinned Deploy (Linux / macOS):**
>
> ```bash
> bash deploy.sh releases                                      # List published GitHub Releases & tags
> bash deploy.sh git --version latest --mode native            # Auto-install software, pull latest release & deploy natively
> bash deploy.sh git --version select --mode native            # Interactive release version picker + deploy
> bash deploy.sh git --version v1.2.0 --mode docker            # Deploy a specific release tag with Docker Compose
> bash deploy.sh check                                         # Check & auto-install Git, Python 3.10+, Node.js 18+
> ```

#### One-Line Download & Run in PowerShell (Windows)

1. **Open PowerShell as Administrator**Press the **Windows** key, type `PowerShell`, right-click **Windows PowerShell**, and select **Run as administrator**.*Verification*: The PowerShell window title bar reads `Administrator: Windows PowerShell`.
2. **Download and Execute `deploy.cmd`**
   Paste and run this single command:

   ```powershell
   $URL="https://raw.githubusercontent.com/novhun/crosspanel/master/deploy.cmd"; Invoke-WebRequest -Uri $URL -OutFile "deploy.cmd"; .\deploy.cmd
   ```

   *Verification*: PowerShell downloads `deploy.cmd` into your current folder and immediately starts executing the deployment steps (checking/installing Git, Python, Node.js, selecting a release version or `latest`, downloading from Git, and deploying) without HTML syntax errors.

> **Tip — Release Selection & Desktop Bootstrapper on Windows:**
>
> ```powershell
> .\deploy.cmd releases                                        # List available releases & tags
> .\deploy.cmd git --version latest --mode native              # Deploy latest release natively on Windows
> .\deploy.cmd git --version select --mode native              # Interactive release selector + deploy
> .\deploy.cmd git --version v1.2.0 --mode docker              # Deploy a specific release tag via Docker
> .\deploy.cmd check                                           # Check & auto-install Git, Python 3.10+, Node.js 18+
>
> # Standalone Windows Desktop App bootstrapper (auto-installs Git/Python/Node & downloads from Git)
> $URL="https://raw.githubusercontent.com/novhun/crosspanel/master/desktop.cmd"; Invoke-WebRequest -Uri $URL -OutFile "desktop.cmd"; .\desktop.cmd --version latest
> ```

---

### 2. 1-Click Local Dev Launcher (Inside Cloned Repo)

Automatically detects and installs **Python 3.10+** (with `venv` & `pip`) and **Node.js 18+** (with `npm`) if missing on your OS:

- **Linux / macOS**:
  ```bash
  chmod +x run.sh
  ./run.sh
  ```
- **Windows**:
  ```powershell
  .\run.cmd
  ```
- **Single-Port Control Panel (Backend Built-in UI)**: `http://localhost:8000/`
- **Vite Dev UI (Hot Reload)**: `http://localhost:5173/`
- **Swagger API Docs**: `http://localhost:8000/docs`

### 3. Single-Port Backend-Only Mode (No Node Runtime Needed)

```bash
# Build frontend once (outputs to frontend/.output/public)
cd frontend && npm install --legacy-peer-deps && npm run build && cd ..

# Run FastAPI backend (serves both UI and API on port 8000)
cd backend && ./run.sh
# Open http://localhost:8000/
```

### 4. Native Desktop App (`pywebview`)

- **Linux / macOS**: `./desktop.sh`
- **Windows**: `.\desktop.cmd` (supports `--version latest`, `--version select`, `--version vX.Y.Z`, `--deploy-native`, `--deploy-docker`, `--check`)

### 5. Local Native Installers (`.exe`, `.dmg`, `.deb`) & Multi-OS Bundles (`release_dist/`)

Build standalone native desktop + embedded FastAPI installers (no Python or Node.js required on the target PC) or portable archives directly into `release_dist/`:

- **Windows (`build.cmd`)**:

  ```powershell
  .\build.cmd exe                   # Build standalone CrossPanel-vX.Y.Z-windows-x64.exe (+ Setup .exe if Inno Setup installed)
  .\build.cmd native                # Auto-detect host OS (.exe on Windows)
  .\build.cmd release               # Build portable Linux, macOS, and Windows bundles into release_dist\
  .\build.cmd windows               # Build Windows x64 portable .zip
  .\build.cmd linux                 # Build Linux x64 portable .tar.gz
  .\build.cmd macos                 # Build macOS arm64 portable .tar.gz + .zip
  .\build.cmd clean                 # Remove .output, dist, and release_dist
  ```
- **macOS (`build.sh`)**:

  ```bash
  ./build.sh dmg                    # Build drag-and-drop CrossPanel-vX.Y.Z-macos-<arch>.dmg (with CrossPanel.app)
  ./build.sh native                 # Auto-detect host OS (.dmg on macOS)
  ./build.sh release                # Build portable Linux, macOS, and Windows bundles into release_dist/
  ```
- **Linux / Debian / Ubuntu (`build.sh`)**:

  ```bash
  ./build.sh deb                    # (or ./build.sh dpkg) Build crosspanel_<VERSION>_<amd64|arm64>.deb
  sudo dpkg -i release_dist/crosspanel_*.deb
  ./build.sh native                 # Auto-detect host OS (.deb on Linux)
  ./build.sh release                # Build portable Linux, macOS, and Windows bundles into release_dist/
  ```

  > Note: Native binary installers must be compiled on their matching OS (`.exe` on Windows, `.dmg` on macOS, `.deb` on Linux). To produce **all three native installers (`.exe` + Setup `.exe`, `.dmg`, and `.deb`) at once from any PC**, push a version tag (`.\version.cmd patch --commit --tag --push`) so GitHub Actions builds them in parallel across Windows, macOS, and Linux runners.
  >
- **VPS Deploy**: `./deploy.sh` (Linux/macOS) or `.\deploy.cmd` (Windows) — supports direct remote SSH deployment (`vps --host user@ip --mode native --domain panel.example.com --ssl`) and release updates (`update --version latest`).

---

## Version Management, Release History & Auto-Publishing

CrossPanel tracks its version in three synchronized files (`backend/app/core/config.py`, `frontend/src/routes/about.tsx`, and `desktop.py`) and saves structured feature & fix history into [`version_feature/`](./version_feature).

### Bump Version & Generate History (`version.sh` / `version.cmd`)

When bumping a version, CrossPanel automatically generates `version_feature/v<VERSION>.md` (new features, why updated, bug fixes, affected areas, and commits) and updates `version_feature/HISTORY.md`. It uses **Antigravity CLI (`agy`)** when available on the OS, and automatically falls back to the built-in zero-dependency Python analyzer (`scripts/version_notes.py`) when no AI CLI is present:

```powershell
# Windows (PowerShell / CMD)
.\version.cmd                                              # Interactive menu + optional update reason
.\version.cmd show                                         # Show current version across all files
.\version.cmd patch                                        # 1.0.0 -> 1.0.1 + save history to version_feature/
.\version.cmd minor -m "Add Windows installers & AI fixes" # Include explicit reason for the update
.\version.cmd patch --ai agy                               # Prefer Antigravity CLI (agy)
.\version.cmd patch --ai python                            # Use Python analyzer directly (offline / no AI)
.\version.cmd notes                                        # Generate/refresh history for current version only
.\version.cmd patch --dry-run                              # Preview bump & notes without modifying files
.\version.cmd patch --commit --tag --push                  # Bump, commit, create tag vX.Y.Z, and push
```

```bash
# Linux / macOS / Git Bash
./version.sh
./version.sh show
./version.sh patch --commit --tag --push
./version.sh minor -m "Add multi-OS release updater" --commit --tag
./version.sh notes
```

### Automated GitHub Actions Releases & In-Panel Updates

1. Pushing a tag matching `v*.*.*` (e.g. `.\version.cmd patch --commit --tag --push`) — or triggering **CrossPanel Multi-OS Production Release** via `workflow_dispatch` — automatically builds and publishes:
   - `crosspanel-v<VERSION>-linux-x64.tar.gz`
   - `crosspanel-v<VERSION>-macos-arm64.tar.gz` & `crosspanel-v<VERSION>-macos-arm64.zip`
   - `crosspanel-v<VERSION>-windows-x64.zip`
   - `SHA256SUMS.txt` & `release-manifest.json`
   - Release notes loaded directly from `version_feature/v<VERSION>.md`.
2. On any running CrossPanel instance, open **`/settings` → System Updates** or **`/about`**:
   - Click **Check for Updates** to inspect installed vs. latest GitHub Release tag and release notes.
   - Select any published release tag version and click **Install `vX.Y.Z`** (verifies SHA256, extracts the OS production bundle while preserving `.env`, `data/`, DB, and `venv`, and syncs dependencies), then click **Restart Panel**.

---

## Manual Development & Testing

```bash
# Backend (watches only `app/`, never reloads on `data/` writes)
cd backend
python -m venv venv
source venv/bin/activate        # Windows: .\venv\Scripts\activate
pip install -r requirements.txt
PYTHONPATH=. python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir app --reload-exclude "data/*"

# Frontend (new terminal)
cd frontend
npm install --legacy-peer-deps
npm run dev
```

```bash
# Frontend tests & production build
cd frontend
npm test        # Run all 23 Vitest test suites (147 tests)
npm run build   # Build production bundle served on http://localhost:8000/
```

---

## License

Distributed under the **[MIT License](./LICENSE)**. Free forever for personal, team, and commercial use.
