# CrossPanel — កាតាឡុកមុខងារពេញលេញ (Complete Feature Catalog)

**CrossPanel** គឺជាប្រព័ន្ធ **All-in-One Multi-OS DevOps Workspace & Hosting Control Panel** បើកទូលាយ (Open-Source & Free Forever) ដែលដំណើរការដោយផ្ទាល់លើ **Linux**, **macOS**, និង **Windows** ជាមួយនឹងទិន្នន័យពិត ១០០% (Real Host Telemetry & Execution) និងអាចដំណើរការ Web UI ផ្ទាល់លើ Backend Port `8000` (`http://localhost:8000/`) ដោយមិនចាំបាច់មាន Node Server ដាច់ដោយឡែកក្នុង Production។

---

## ១. ប្រព័ន្ធត្រួតពិនិត្យធនធាន និងក្រាហ្វិកប្រវត្តិ (Live System Monitor, Resource Charts & Log Storage)
- **Live System Monitor & Resource Reports (`/`)**: តាមដាន CPU, RAM, Disk (រួមទាំង APFS Container ពិតលើ macOS), Network Upstream/Downstream (`KB/s` / `MB/s` និង Total Sent/Received `GB`), និង Disk I/O (`MB/s` Read/Write) ក្នុងពេលជាក់ស្តែង។
- **Historical System & Resource Monitor (`/logs?tab=monitor`)**:
  - រក្សាទុកទិន្នន័យពិតរៀងរាល់ ១០ វិនាទីក្នុង SQLite (`metric_samples`)។
  - គាំទ្រការ Filter ក្រាហ្វិកតាមរយៈពេល៖ **`5m`, `15m`, `30m`, `1h`, `6h`, `1 Day`, `7 Days`, `This Month`, `30 Days`**, និង **ជ្រើសរើសថ្ងៃណាមួយ ឬចន្លោះកាលបរិច្ឆេទ (`Any Date`)**។
  - មាន **Data Table**, **Export CSV**, និងប៊ូតុង **Clear History** (លុបតាមចំនួនថ្ងៃ ឬលុបទាំងអស់)។
- **Unified Log Center, Storage Footprint (`MB`/`GB`) & Auto-Clean (`/logs`)**:
  - ប្រមូល Log ៩ ប្រភេទ (`All`, `System`, `Service`, `Website`, `Database`, `Terminal`, `SSH`, `FTP`, `Panel`) ជាមួយ Search, Level Filter, Live Auto-Refresh, និង Full Log Viewer។
  - បង្ហាញទំហំទិន្នន័យ Log ពិត (`B` / `KB` / `MB` / `GB` — បង្ហាញ `GB` ដោយស្វ័យប្រវត្តិពេលទិន្នន័យធំ) សរុប និងតាម Category នីមួយៗ។
  - **Auto-Clean Retention Policy**: កំណត់លុប Log និង Monitor History ចាស់ៗដោយស្វ័យប្រវត្តិ (លំនាំដើម **30 ថ្ងៃ** ឬកំណត់ចំនួនថ្ងៃផ្ទាល់ខ្លួន `1–365` ថ្ងៃ) រួមជាមួយប៊ូតុង **Clean Logs** ភ្លាមៗ។

---

## ២. ការគ្រប់គ្រង Website, Nginx & Apache Production Config, Load Balancer & Reverb Proxy (`/website`)
- **Production Nginx & Apache Config Generator**:
  - គាំទ្រ **9 Production Presets**: `Production Auto`, `Reverse Proxy + WS`, **`Load Balancer`**, **`Laravel Reverb / WS Proxy`**, `SPA (React/Vue/Flutter)`, `PHP-FPM`, `Laravel` (`/public`), `WordPress` (បិទ `xmlrpc.php` & `wp-config.php`), និង `Static Hardened`។
  - បង្កើត Config កម្រិត Production ដោយស្វ័យប្រវត្តិ៖ TLS 1.2/1.3, HTTP/2, HTTP→HTTPS `301` Redirect, Security Headers & HSTS, Gzip/Deflate, Immutable Static Cache, Block `.env`/Dotfiles, **Rate Limiting**, និង **CORS Headers**។
- **Load Balancer (Nginx `upstream` & Apache `mod_proxy_balancer`)**:
  - បន្ថែម/ដក Backend Nodes ច្រើនម៉ាស៊ីន/Port, កំណត់ Weight និង **Backup Failover Node**, និងជ្រើសរើស Algorithm (`Least Connections`, `Round Robin`, `IP Hash / Sticky Sessions`)។
- **Laravel Reverb / WebSocket Proxy**:
  - គាំទ្រទាំង **Co-host ជាមួយ Laravel** (PHP-FPM លើ `/` + Reverb WebSocket លើ `/app` & `/apps` ជាមួយ `3600s` timeout) និង **Dedicated Reverb Subdomain**។
- **Live Syntax Validation, Safe Rollback & Graceful Reload**:
  - សាកល្បង Syntax ពិត (`nginx -t` / `apachectl -t`) មុន Apply, ធ្វើ **Automatic Rollback** ភ្លាមៗប្រសិនបើមាន Syntax Error ដើម្បីការពារកុំឱ្យ Server ដាច់, និង Graceful Reload + បង្ហាញ `sudo` command ប្រសិនបើត្រូវការសិទ្ធិ Root។
- **WordPress Control, Free SSL & Real-Time `.env` Sync**: គ្រប់គ្រង `wp-config.php`, `WP_DEBUG`, Maintenance Mode, Plugin Installer, និង Sync `.env` ជាមួយ `/deployments`។

---

## ៣. ប្រព័ន្ធ Auto-Deploy កូដកម្រិត Vercel + Real-Time Build Logs (`/deployments`)
- **Framework Auto-Detection**: ស្គាល់ និង Deploy ដោយស្វ័យប្រវត្តិសម្រាប់ **Next.js, Nuxt, React/Vite, Vue, Flutter Web, Node.js/Express, FastAPI, Django, Flask, Laravel, C# ASP.NET Core / Blazor (.NET), Go, និង Static HTML/ZIP**។
- **Multi-Source Deployment**: ទាញកូដពី **GitHub / GitLab** (OAuth / PAT), Git URL, ឬ Upload `.zip` Archive។
- **Real-Time Build Log Streaming (SSE)**: មើល Log Build ផ្ទាល់ពេលកំពុង Install/Build/Start, ស្គាល់ Port Conflict មុន Run (ឧ. Port 5000 macOS AirPlay Receiver) ជាមួយ 1-click Free Port Suggestion, Auto-Load `.env.example`, និងបង្ហាញ Swagger/OpenAPI URL ដោយស្វ័យប្រវត្តិ។

---

## ៤. ប្រព័ន្ធសុវត្ថិភាព 2FA (TOTP), RBAC & Sub-Accounts (`/login`, `/settings`, `/users`, `/sub-accounts`)
- **RFC 6238 Two-Factor Authentication (2FA)**:
  - គាំទ្រ **Google Authenticator, Authy, 1Password, Microsoft Authenticator, Apple Passwords**។
  - បង្កើត **Offline QR Code SVG** ផ្ទាល់លើម៉ាស៊ីន (Secret មិនត្រូវបានបញ្ជូនទៅ Server ខាងក្រៅឡើយ)។
  - តម្រូវឱ្យបញ្ចូលកូដ ៦ ខ្ទង់ពេល Login (`/login`) ដោយប្រើ Scoped Challenge Token ៥ នាទី។
  - គ្រប់គ្រងដោយខ្លួនឯងនៅ `/settings` និងគ្រប់គ្រង/Reset 2FA ឱ្យសមាជិកក្រុម (ពេលបាត់ទូរស័ព្ទ) នៅ `/users`។
- **Security & Access Control**: PBKDF2-HMAC-SHA256 Password Hashing (200,000 iterations), JWT Bearer Auth, Personal API Access Tokens (`X-API-Key`), Sign-in Session Audit, Custom Login Path, និង Scoped Sub-Accounts។

---

## ៥. Services & Live Running Ports Inspector (`/service`)
- **Native OS & Docker Dual-Mode Services**: គ្រប់គ្រង `Nginx`, `Apache`, `PHP-FPM`, `MariaDB`, `MySQL`, `PostgreSQL`, `Redis`, `MongoDB`, `Docker` ដោយស្វ័យប្រវត្តិតាម OS (`systemd`, `brew services`, Windows Services)។
- **Running Ports Viewer & End Port**: បង្ហាញគ្រប់ TCP Port ដែលកំពុង Listen លើម៉ាស៊ីន ភ្ជាប់ជាមួយឈ្មោះ Project/Service និងអនុញ្ញាតឱ្យ **End Port** ភ្លាមៗសម្រាប់ Port ដែលគ្មាន Project ប្រើប្រាស់។

---

## ៦. Smart Multi-OS Firewall & WAF (`/security`, `/waf`)
- **Multi-OS Smart Firewall**: គាំទ្រ `ufw` (Linux), `socketfilterfw` + `pf` ជាមួយ Native Admin Prompt (macOS), និង Windows Defender Firewall (Windows) រួមជាមួយបញ្ជី Listening Ports ផ្ទាល់។
- **Web Application Firewall (WAF)**: ការពារ SQLi, XSS, CC Attacks, Malicious Scans, Keyword/Region Blocking និងបង្ហាញ Live Attack Map។

---

## ៧. Docker, Databases, Backups & Cloud Storage (`/docker`, `/databases`, `/backups`, `/cloud`)
- **Docker Management**: Containers, Images, Volumes, Networks, Docker Compose Stacks, និង Daemon Start/Stop/Restart (`Docker Desktop`, `Colima`, `systemd`)។
- **Database Management & Password-Free phpMyAdmin**: គ្រប់គ្រង MySQL, MariaDB, PostgreSQL, Redis, MongoDB, SQLite, Query Runner, 1-Click Backup/Restore, និង **Password-Free phpMyAdmin** លើ Port `888`។
- **Cloud Storage & Multi-Panel Sync**: ភ្ជាប់ **S3 / Cloudflare R2 / Google Drive (OAuth)** សម្រាប់ Upload Backup និងគ្រប់គ្រង Panel ច្រើនម៉ាស៊ីន។

---

## ៨. Network Tunnels, DNS, Cron, Automation, AI Hub & Tools
- **Network Tunnels (`/tunnels`) & DNS (`/dns`)**: Cloudflare Tunnels, Ngrok, FRP Reverse Tunnels (NAT Bypass ដោយមិនបាច់បើក Port Router) + Cloud DNS & Local `/etc/hosts`។
- **Cron Scheduler (`/cron`)**: Cross-OS Cron Jobs ជាមួយ Native OS Sync (`crontab`/`launchd`/`schtasks`) និង ChatOps Alerts។
- **DevOps Automation (`/automation`)**: Jenkins Pipelines, Ansible Playbooks, និង Terraform Workspaces។
- **AI Ops Hub & ChatOps (`/ai`)**: ភ្ជាប់ AI Providers, Server Diagnostics Skills, Quota Control, និង ChatOps Notifications (Telegram, Discord, Slack, Microsoft Teams, Lark, Webhook)។
- **Web File Manager (`/files`), FTP/SFTP (`/ftp`), Web Terminal (`/terminal`), Settings (`/settings`) & CLI (`csp`)**: គ្រប់គ្រងឯកសារ/Code Editor/Trash, Interactive `xterm.js` Terminal, Auto-Detected Host OS Settings, Native Desktop App (`pywebview`), Single-Port Backend UI (`http://localhost:8000/`), និង `csp` CLI ១៨ Commands។

---

## សេចក្តីសន្និដ្ឋាន
**CrossPanel** ផ្តល់នូវបរិស្ថាន **All-in-One DevOps Workspace** ពេញលេញ សុវត្ថិភាពខ្ពស់ និងឥតគិតថ្លៃ ១០០% — ដំណើរការដូចគ្នាលើ Linux, macOS, និង Windows ដោយគ្មានការចាក់សោមុខងារ Pro។
