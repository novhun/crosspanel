# CrossPanel Project Structure (រចនាសម្ព័ន្ធគម្រោង CrossPanel)

```text
crosspanel/                                      # ថតគម្រោងគោល (Root Directory)
│
├── backend/                                     # ផ្នែក Backend API + Built-in Single-Port UI (Python FastAPI · 400+ Routes)
│   ├── app/
│   │   ├── controllers/                         # [21 API Controllers] ទទួល HTTP / SSE / WebSocket Requests
│   │   │   ├── auth_controller.py               # Login, JWT, PBKDF2, RFC 6238 2FA (Setup/Verify/Disable), API Tokens, Sessions
│   │   │   ├── user_controller.py               # Team Users RBAC, Password Reset, Admin 2FA Setup/Reset
│   │   │   ├── sub_account_controller.py        # Scoped Sub-Accounts (Website / Database permissions)
│   │   │   ├── system_controller.py             # Live Stats, I/O, Metrics History Charts, Logs Storage (MB/GB), Auto-Clean Retention, Firewall, Auto-OS Settings, Updates
│   │   │   ├── service_controller.py            # Native & Docker Services + Running Ports Viewer & End Port
│   │   │   ├── website_controller.py            # Websites, Reverse Proxy, Load Balancer, Reverb Proxy, Nginx/Apache Test/Apply/Rollback, SSL, WordPress
│   │   │   ├── deploy_controller.py             # Git & ZIP Auto-Deploy (Next/Nuxt/React/Flutter/FastAPI/Django/Laravel/C# .NET), Live Build Logs (SSE), Port Check
│   │   │   ├── docker_controller.py             # Containers, Images, Volumes, Networks, Compose Stacks, Daemon Control
│   │   │   ├── database_controller.py           # MySQL/MariaDB, PostgreSQL, Redis, MongoDB, SQLite, Backups, phpMyAdmin
│   │   │   ├── backup_controller.py             # Scheduled & Manual Database/Directory Backups
│   │   │   ├── cloud_controller.py              # Cloud Storage (S3/R2/Google Drive OAuth), Remote Panels, Webhooks
│   │   │   ├── dns_controller.py                # Cloud DNS & Local /etc/hosts Zone Records
│   │   │   ├── tunnel_controller.py             # Cloudflare Tunnels, Ngrok, FRP Reverse Tunnels
│   │   │   ├── waf_controller.py                # Web Application Firewall Rules, Scan Stats & Attack Map
│   │   │   ├── cron_controller.py               # Cross-OS Cron Jobs, Native Scheduler Sync & ChatOps Alerts
│   │   │   ├── automation_controller.py         # Jenkins Pipelines, Ansible Playbooks, Terraform Workspaces
│   │   │   ├── ai_controller.py                 # AI Ops Hub (Providers, Conversations, Skills, Quota, ChatOps)
│   │   │   ├── file_controller.py               # Web File Manager (Browse, Edit, Zip/Unzip, CHMOD/CHOWN, Trash)
│   │   │   ├── ftp_controller.py                # Local FTP/SFTP Server & Remote FTP Connections
│   │   │   ├── terminal_controller.py           # Interactive PTY WebSocket Terminal
│   │   │   └── task_controller.py               # Multi-Queue Background Task Manager & Live Log Streaming
│   │   │
│   │   ├── services/                            # [26 Business Logic Services + OS Layer + CLI]
│   │   │   ├── auth_service.py                  # PBKDF2-HMAC-SHA256 Password Hashing & JWT Tokens
│   │   │   ├── totp_service.py                  # Pure-Python RFC 6238 TOTP & Offline ISO/IEC 18004 QR SVG Generator
│   │   │   ├── metrics_service.py               # 10s Background SQLite Telemetry Sampler & Time-Bucket Chart Engine
│   │   │   ├── log_service.py                   # Unified Log Collector, MB/GB Storage Scanner, Cleanup & Auto-Retention
│   │   │   ├── framework_detector.py            # Auto-Detection for Next, Nuxt, React, Flutter, FastAPI, Django, Laravel, C# .NET
│   │   │   ├── env_sync_service.py              # Real-Time .env Sync between Deployments & Websites
│   │   │   ├── package_manager.py               # Cross-OS Binary Discovery & Runtime Version Detection
│   │   │   ├── task_queue.py                    # Multi-Queue Async Task Runner with Live Log Buffers
│   │   │   ├── docker_service.py                # Docker CLI & Compose Execution
│   │   │   ├── git_service.py                   # Git Clone / Pull / Branch Operations
│   │   │   ├── git_provider_service.py          # GitHub & GitLab Provider Connections
│   │   │   ├── tunnel_service.py                # Cloudflare / Ngrok Tunnel Lifecycle & Auto-Start
│   │   │   ├── frp_service.py                   # FRP Client/Server Management
│   │   │   ├── waf_service.py                   # WAF Rule Matching & Log Scanning
│   │   │   ├── cron_service.py                  # Cron Expression Scheduler & Native OS Sync
│   │   │   ├── backup_service.py                # Backup Archive & Restore Engine
│   │   │   ├── cloud_storage_service.py         # S3 / R2 / Google Drive Upload & Sync
│   │   │   ├── ai_service.py                    # Multi-Provider AI Chat & ChatOps Delivery (Telegram/Discord/Slack/Teams/Lark)
│   │   │   ├── automation_service.py            # Terraform / Ansible / Jenkins Orchestration
│   │   │   ├── jenkins_service.py               # Jenkins CI Job Triggers
│   │   │   ├── ansible_service.py               # Ansible Playbook Runner
│   │   │   ├── file_service.py                  # Filesystem Operations & Safe Path Handling
│   │   │   ├── ftp_service.py                   # Embedded pyftpdlib / SFTP Management
│   │   │   ├── terminal_service.py              # PTY Shell Session Manager
│   │   │   ├── update_service.py                # GitHub Self-Update Checker & Installer
│   │   │   │
│   │   │   ├── CLI/                             # CrossPanel CLI (`csp` 1..18 commands + global installer)
│   │   │   └── os_manager/                      # [Cross-OS Layer] Auto-Detect Host OS
│   │   │       ├── base_os.py                   # Abstract OS Interface
│   │   │       ├── factory.py                   # UnifiedOSManager (auto -> linux / mac / windows)
│   │   │       ├── linux/                       # systemd, ufw, apt/dnf, psutil
│   │   │       ├── mac/                         # brew services, socketfilterfw + pfctl, APFS disk stats
│   │   │       └── windows/                     # Windows Services, Defender Firewall, PowerShell
│   │   │
│   │   ├── core/
│   │   │   └── config.py                        # Environment Settings, Host OS Detection, Storage Paths
│   │   ├── db/
│   │   │   └── database.py                      # Async SQLAlchemy + SQLite + Auto-Column Schema Migration
│   │   ├── models/                              # [SQLAlchemy ORM Models]
│   │   │   ├── settings.py                      # Websites, DeployedApps, MetricSample, Cron, WAF, DNS, Backups, Tunnels, etc.
│   │   │   ├── user.py                          # User (with 2FA fields), ApiToken, AuthSession
│   │   │   └── ai.py                            # AI Providers, Conversations, Messages, Skills, ChatOps
│   │   ├── schemas/
│   │   │   └── server_stats.py                  # Pydantic Request/Response Schemas
│   │   └── main.py                              # FastAPI Entrypoint + Lifespan + Single-Port Frontend UI Server (Port 8000)
│   │
│   ├── data/                                    # Runtime Data (Excluded from uvicorn --reload)
│   │   ├── crosspanel.db                        # Persisted SQLite Database
│   │   ├── logs/                                # Managed Panel / Terminal / FTP / Database Logs
│   │   ├── projects/                            # Deployed Apps & Workspaces
│   │   └── cron/                                # Scheduled Scripts
│   ├── run.sh / run.cmd                         # Backend Dev Launchers (`--reload-dir app --reload-exclude "data/*"`)
│   ├── requirements.txt                         # Python Dependencies
│   └── Dockerfile                               # Backend Container Image
│
├── frontend/                                    # ផ្នែក Frontend UI (React 19 + TypeScript + TanStack Start + Vite + Tailwind CSS v4)
│   ├── public/                                  # Static Assets (favicon.ico, icon.png, robots.txt)
│   ├── .output/public/                          # Production Build Output (Served Directly by FastAPI on http://localhost:8000/)
│   ├── src/
│   │   ├── api/                                 # [20 Typed API Clients] Fetch Wrapper with JWT Bearer & Error Handling
│   │   │   ├── client.ts                        # Core HTTP Client (/api base URL, 401 redirect, timeouts)
│   │   │   ├── auth.api.ts                      # Login, 2FA Challenge/Setup/Verify/Disable, Tokens, Users, General Settings
│   │   │   ├── system.api.ts                    # Telemetry, Metrics History, Log Storage/Retention/Clean, Firewall, Updates
│   │   │   ├── website.api.ts                   # Websites, Test/Apply Nginx & Apache Configs, SSL, WordPress
│   │   │   ├── deploy.api.ts                    # Git/ZIP Deploy, Live Build Stream, Port Check, Runtime Detection
│   │   │   ├── service.api.ts                   # Native/Docker Services + Running Ports & End Port
│   │   │   └── ...                              # docker, database, backup, cloud, dns, tunnel, waf, cron, automation, ai, files, ftp, tasks, subAccounts
│   │   │
│   │   ├── routes/                              # [26 File-Based TanStack Router Pages]
│   │   │   ├── __root.tsx                       # Root Shell, QueryClientProvider, AppShell, Toaster
│   │   │   ├── index.tsx                        # Executive Dashboard (System Monitor, Resource Reports, Quick Actions)
│   │   │   ├── login.tsx                        # Sign In + 2-Step TOTP 2FA Verification Screen
│   │   │   ├── logs.tsx                         # Log Center + System & Resource Monitor Charts + Storage (MB/GB) & Auto-Clean
│   │   │   ├── website.tsx                      # Websites, Proxy Projects, Load Balancers & Reverb Proxies
│   │   │   ├── deployments.tsx                  # Vercel-Style Auto-Deploy + Live Build Logs
│   │   │   ├── deployments_.$projectId.settings.tsx # Per-Project Build, Domain, Env & Runtime Settings
│   │   │   ├── service.tsx                      # Managed Services + Live Running Ports Inspector
│   │   │   ├── settings.tsx                     # Redesigned 5-Section Settings (Security & 2FA, API & Sessions, General, Updates, Services)
│   │   │   ├── users.tsx                        # Team RBAC & Admin 2FA Management
│   │   │   ├── sub-accounts.tsx                 # Scoped Client/Team Sub-Accounts
│   │   │   ├── security.tsx                     # Multi-OS Smart Firewall (UFW / macOS pf+socketfilterfw / Defender)
│   │   │   ├── waf.tsx                          # WAF Rules & Live Attack Map
│   │   │   ├── docker.tsx                       # Docker Containers, Images, Volumes, Networks & Compose
│   │   │   ├── databases.tsx                    # DB Engines, Queries, Backups & phpMyAdmin
│   │   │   ├── backups.tsx                      # Backup Manager & Cloud Sync
│   │   │   ├── cloud.tsx                        # Cloud Storage & Remote Panel Control
│   │   │   ├── dns.tsx                          # DNS Zones & Local Hosts Records
│   │   │   ├── tunnels.tsx                      # Cloudflare, Ngrok & FRP Tunnels
│   │   │   ├── cron.tsx                         # Cron Scheduler
│   │   │   ├── automation.tsx                   # Jenkins, Ansible & Terraform
│   │   │   ├── ai.tsx                           # AI Ops Hub & ChatOps
│   │   │   ├── applications.tsx                 # 1-Click App Catalog
│   │   │   ├── files.tsx                        # Web File Manager & Code Editor
│   │   │   ├── ftp.tsx                          # FTP/SFTP Manager
│   │   │   ├── terminal.tsx                     # xterm.js WebSocket Terminal
│   │   │   └── about.tsx                        # Version, License & Self-Update Info
│   │   │
│   │   ├── components/
│   │   │   ├── ui/                              # Radix / shadcn Base Primitives (Button, Dialog, Switch, Tabs, Select, etc.)
│   │   │   └── cp/                              # [CrossPanel Domain Workspaces & Engines]
│   │   │       ├── AppShell.tsx                 # Sidebar, Header, API Status, Live Task Queue Pill, Search Palette
│   │   │       ├── MetricsMonitorPanel.tsx      # Historical CPU/RAM/Disk/Traffic/Disk I/O Charts (5m..30d/Any Date) & Clear History
│   │   │       ├── SystemReports.tsx            # Live Dashboard Resource Reports
│   │   │       ├── WebsiteWorkspace.tsx         # Website / Proxy / Load Balancer / Reverb UI + Nginx/Apache Test & Reload
│   │   │       ├── website-server-config.ts     # Production Nginx & Apache Config Generator + Live Security Auditor
│   │   │       ├── SettingsSecurity.tsx         # 2FA Offline QR Enrollment, Password, Login Path, API Keys & Sessions
│   │   │       ├── LiveBuildLogDialog.tsx       # Real-Time SSE Deployment Build Log Viewer
│   │   │       ├── ServiceWorkspace.tsx         # Services + Live Running Ports & End Port UI
│   │   │       ├── UsersWorkspace.tsx           # Users Table + Per-User 2FA QR Setup & Lockout Reset
│   │   │       └── ...                          # Docker, Databases, Files, WAF, Cloud, DNS, Tunnels, Cron, Automation, AI Workspaces
│   │   │
│   │   ├── hooks/                               # Custom React Hooks (`useSystemStats.ts`, etc.)
│   │   ├── lib/                                 # Utilities, Cross-Tab Sync (`sync.ts`), Error Reporting
│   │   ├── types/                               # TypeScript Interfaces (`system`, `service`, `deploy`, `docker`, `api`, etc.)
│   │   └── test/                                # [23 Vitest Test Suites · 147 Unit & Component Tests]
│   │
│   ├── package.json                             # Node Dependencies & Scripts
│   ├── vite.config.ts                           # Vite + TanStack Start + Nitro Config & `/api` Proxy
│   └── tsconfig.json                            # Strict TypeScript Config (`exactOptionalPropertyTypes: true`)
│
├── desktop.py                                   # Native Desktop App Wrapper (`pywebview`)
├── run.sh / run.cmd                             # 1-Click Dev Launcher (Backend :8000 + Frontend :5173)
├── build.sh / build.cmd                         # Production Build Scripts
├── desktop.sh / desktop.cmd                     # Desktop App Launchers
├── deploy.sh / deploy.cmd                       # VPS Production Deployment & Update Scripts
├── docker-compose.yml                           # Multi-Container Production Stack
├── feature.md                                   # កាតាឡុកមុខងារលម្អិត (Detailed Feature Catalog)
├── structure.md                                 # ឯកសាររចនាសម្ព័ន្ធគម្រោង (This File)
└── README.md                                    # Setup Guide, CLI Reference & Quick Start
```
