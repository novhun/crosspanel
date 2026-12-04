# CrossPanel — Multi-OS DevOps Control Panel

> **All-in-One Multi-OS DevOps Workspace & Hosting Control Panel**  
> *Open-Source & Free Forever — Zero Pro Paywalls · Single-Port Backend UI (`:8000`) · Native Linux, macOS & Windows Support*

---

## Overview

**CrossPanel** is an open-source, cross-platform server management and DevOps control panel built with **FastAPI** (Python, `400` API routes, SQLite) and **React 19 + TanStack Start + TypeScript + Tailwind CSS v4**.

It runs natively across **Linux** (`systemd`, `ufw`, `apt`/`dnf`), **macOS** (`brew services`, `socketfilterfw` + `pf`, APFS telemetry, Docker Desktop / Colima), and **Windows** (Windows Services, Defender Firewall, Docker Desktop) with **100% live host telemetry and real system execution** — and serves the built production Web UI directly from FastAPI on `http://localhost:8000/` with no separate Node server required.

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

3. **Vercel-Style Auto-Deploy & Live Build Logs (`/deployments`)**
   - Automatic framework detection & deployment for **Next.js, Nuxt, React/Vite, Vue, Flutter Web, Node.js, FastAPI, Django, Flask, Laravel, C# ASP.NET Core / Blazor (.NET), Go, and Static ZIP** from GitHub/GitLab, Git URLs, or ZIP uploads.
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
   - MySQL, MariaDB, PostgreSQL, Redis, MongoDB, and SQLite management with SQL query runner, backup/restore, and **password-free phpMyAdmin** on Port `888`.
   - Cloud storage sync (**S3 / Cloudflare R2 / Google Drive OAuth**) and multi-panel control.

7. **Multi-OS Smart Firewall, WAF, Tunnels, DNS, Cron, Automation & AI Ops**
   - Smart Firewall (`ufw`, macOS `socketfilterfw` + `pf` with native admin prompt, Windows Defender Firewall) & WAF attack map (`/security`, `/waf`).
   - **Cloudflare Tunnels**, **Ngrok**, **FRP** reverse tunnels (`/tunnels`), and Cloud/Local DNS zones (`/dns`).
   - Cross-OS **Cron Scheduler** with native OS sync & ChatOps alerts (`/cron`), **Jenkins / Ansible / Terraform** automation (`/automation`), **AI Ops Hub** with Telegram/Discord/Slack/Teams/Lark/Webhook ChatOps (`/ai`), **Web File Manager** (`/files`), **FTP/SFTP** (`/ftp`), and interactive `xterm.js` **Web Terminal** (`/terminal`).

8. **Redesigned Settings, Auto-Detected Host OS, GitHub Self-Update & `csp` CLI**
   - 5-section vertical Settings UI (`/settings`) with automatic Host OS detection, one-click GitHub updates from `novhun/crosspanel`, multi-queue background Task Manager, Native Desktop App (`pywebview`), and global `csp` CLI (`18` numbered commands).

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
├── backend/
│   ├── app/
│   │   ├── controllers/                 # 21 FastAPI controllers (400 API routes)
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
├── desktop.py                           # PyWebView native desktop wrapper
├── run.sh / run.cmd                     # 1-click dev launcher (Backend :8000 + Vite :5173)
├── build.sh / build.cmd                 # Production build scripts
├── deploy.sh / deploy.cmd               # VPS deployment & update scripts
└── docker-compose.yml                   # Multi-container stack
```

---

## Quick Start

### 1. 1-Click Launcher (Recommended)
- **Linux / macOS**:
  ```bash
  chmod +x run.sh
  ./run.sh
  ```
- **Windows**:
  ```cmd
  .\run.cmd
  ```
- **Single-Port Control Panel (Backend Built-in UI)**: `http://localhost:8000/`
- **Vite Dev UI (Hot Reload)**: `http://localhost:5173/`
- **Swagger API Docs**: `http://localhost:8000/docs`

### 2. Single-Port Backend-Only Mode (No Node Runtime Needed)
```bash
# Build frontend once (outputs to frontend/.output/public)
cd frontend && npm install && npm run build && cd ..

# Run FastAPI backend (serves both UI and API on port 8000)
cd backend && ./run.sh
# Open http://localhost:8000/
```

### 3. Native Desktop App (`pywebview`)
- **Linux / macOS**: `./desktop.sh`
- **Windows**: `.\desktop.cmd`

### 4. Production Build & VPS Deploy
- **Build**: `./build.sh` (Linux/macOS) or `.\build.cmd` (Windows)
- **VPS Deploy**: `./deploy.sh` (Linux/macOS) or `.\deploy.cmd` (Windows)

### 5. Manual Development Mode
```bash
# Backend (watches only `app/`, never reloads on `data/` writes)
cd backend
python -m venv venv
source venv/bin/activate        # Windows: .\venv\Scripts\activate
pip install -r requirements.txt
PYTHONPATH=. python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir app --reload-exclude "data/*"

# Frontend (new terminal)
cd frontend
npm install
npm run dev
```

### 6. Testing & Verification
```bash
cd frontend
npm test        # Run all 23 Vitest test suites (147 tests)
npm run build   # Build production bundle served on http://localhost:8000/
```

---

## License
Distributed under the **MIT License**. Free forever for personal, team, and commercial use.
