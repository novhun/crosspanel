# CrossPanel (Multi-OS DevOps Control Panel)

> **All-in-One Multi-OS DevOps Workspace & Hosting Control Panel**  
> *Open-Source & Free Forever — Zero Pro Paywalls, Multi-OS Native Support (Linux, macOS, Windows)*

---

## Overview

**CrossPanel** is an open-source, multi-OS server and DevOps control panel built with **FastAPI** (Python) and **React + TanStack Router** (TypeScript). It works natively across **Linux** (`systemd`, `ufw`, `apt`/`dnf`), **macOS** (`brew services`, `pfctl`, Docker Desktop / Colima), and **Windows** (Windows Services, Defender Firewall, Docker Desktop) with **100% live host telemetry and real system execution**.

---

## Key Features

1. **Live System Monitor & Real-Time I/O Reports**
   - Live CPU, RAM, Disk, Network Throughput (`KB/s` upstream/downstream per NIC), and Disk I/O (`MB/s` read/write) via `/api/system/status` and `/api/system/io-stats`.
   - Native service control (`nginx`, `php-fpm`, `mariadb`, `mysql`, `redis`, `docker`, etc.) with Start / Stop / Restart / Config / Logs.
   - Header **API Status** indicator (`API Online` / `API Offline`) and automatic **No Internet** / **Backend Unreachable** UI alerts.

2. **Multi-Queue Background Task Manager & Live Logs**
   - Concurrent multi-queue task execution (`TaskQueueManager`) for installs, updates, deployments, and builds.
   - Live running-task badge next to **Logs** in the sidebar; click to open the real-time **Task Queue Modal** with live log streaming, cancel, and clear controls.

3. **One-Click GitHub Update & Panel Control**
   - Check for updates, pull the latest release from [`https://github.com/novhun/crosspanel.git`](https://github.com/novhun/crosspanel.git), rebuild dependencies, and restart the panel directly from **Settings**, **About**, or the `csp` CLI.

4. **Docker Management (Containers, Images, Volumes, Networks, Compose)**
   - Full lifecycle management for containers, images, volumes, networks, and Docker Compose stacks.
   - Cross-platform Docker daemon Start / Stop / Restart / Repair (`Docker Desktop` & `Colima` on macOS, `Docker Desktop` / Windows Service on Windows, `systemd` on Linux).
   - Built-in templates for **WordPress + MariaDB**, **FastAPI**, **Node.js**, **React**, **Laravel**, **Django**, **Express.js**, **Next.js**, **Vue.js**, **MySQL**, **PostgreSQL**, and **phpMyAdmin**.

5. **Database Management & Password-Free phpMyAdmin**
   - Manage MySQL, MariaDB, PostgreSQL, and SQLite databases, run queries, create backups, and restore snapshots.
   - 1-click **phpMyAdmin** launcher on Port `888`.

6. **Git Auto-Deploy & App Library**
   - Connect GitHub/GitLab/self-hosted Git repositories with branch deploys, build logs, and isolated environment variables.
   - Deploy from Docker Hub, Git URLs, or Zip archives.

7. **Network Tunnels (Cloudflare & Ngrok)**
   - Expose local ports over HTTPS using **Cloudflare Tunnels** or **Ngrok** without router port-forwarding.

8. **Security, WAF, Firewall & File Manager**
   - Multi-OS Smart Firewall (`ufw`, `pfctl`, Windows Defender Firewall), Web Application Firewall (WAF) rules, and Cron Job scheduler.
   - Web File Manager with directory browser, file editor, archive extract/compress, and permissions.

9. **DevOps Automation, Web Terminal & RBAC**
   - Jenkins CI job triggers and Ansible playbook runner.
   - Interactive WebSocket + `xterm.js` Web Terminal.
   - User & Sub-Account management with role-based permissions.

10. **CrossPanel CLI (`csp`)**
    - Full terminal control with numbered shortcuts (`csp 1` .. `csp 18`) and interactive menu (`csp menu`).

---

## CrossPanel CLI (`csp`)

Run `csp` from any terminal to view host telemetry and all numbered commands:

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

```text
crosspanel/
├── backend/
│   ├── app/
│   │   ├── controllers/                 # FastAPI route controllers
│   │   │   ├── system_controller.py     # Status, I/O stats, updates, firewall, logs, target OS
│   │   │   ├── service_controller.py    # Native OS service controls
│   │   │   ├── docker_controller.py     # Containers, images, compose, daemon actions
│   │   │   ├── deploy_controller.py     # App catalog, Git auto-deploy
│   │   │   ├── database_controller.py   # DB engines, backups, queries, phpMyAdmin
│   │   │   ├── tunnel_controller.py     # Cloudflare & Ngrok tunnels
│   │   │   ├── automation_controller.py # Jenkins & Ansible
│   │   │   ├── task_controller.py       # Multi-queue background tasks & live logs
│   │   │   ├── file_controller.py       # File manager operations
│   │   │   ├── user_controller.py       # Users & sub-accounts
│   │   │   └── terminal_controller.py   # WebSocket interactive terminal
│   │   ├── services/
│   │   │   ├── CLI/                     # `csp` CLI & global installer
│   │   │   ├── os_manager/              # linux/, mac/, windows/ native abstractions
│   │   │   ├── docker_service.py        # Docker CLI & Compose runner
│   │   │   ├── task_queue.py            # Multi-queue async task manager
│   │   │   ├── update_service.py        # GitHub update checker & applier
│   │   │   └── ...
│   │   ├── db/                          # Async SQLAlchemy + SQLite
│   │   └── main.py                      # FastAPI entrypoint
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/                         # Typed API clients
│   │   ├── components/cp/               # Dashboard, AppShell, TaskQueueModal, DockerWorkspace, etc.
│   │   ├── hooks/                       # useSystemStats polling hook
│   │   ├── routes/                      # TanStack Router pages
│   │   └── test/                        # Vitest unit test suites (19 files, 120 tests)
│   └── package.json
├── desktop.py                           # PyWebView native desktop app wrapper
├── run.sh / run.cmd                     # 1-click dev launcher (Linux/macOS & Windows)
├── build.sh / build.cmd                 # Production build scripts
├── desktop.sh / desktop.cmd             # Desktop app launcher
├── deploy.sh / deploy.cmd               # VPS deployment & update scripts
└── docker-compose.yml                   # Containerized stack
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
- **Web UI**: `http://localhost:5173`
- **Backend API**: `http://localhost:8000`
- **Swagger Docs**: `http://localhost:8000/docs`

### 2. Native Desktop App (`pywebview`)
- **Linux / macOS**: `./desktop.sh`
- **Windows**: `.\desktop.cmd`

### 3. Production Build & VPS Deploy
- **Build**: `./build.sh` (Linux/macOS) or `.\build.cmd` (Windows)
- **VPS Deploy**: `./deploy.sh` (Linux/macOS) or `.\deploy.cmd` (Windows)

### 4. Manual Development Mode
```bash
# Backend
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

### 5. Testing
```bash
cd frontend
npm test        # Run all 19 Vitest suites (120 tests)
npm run build   # Production Nitro/Vite build
```

---

## License
Distributed under the **MIT License**. Free forever for personal, team, and commercial use.
