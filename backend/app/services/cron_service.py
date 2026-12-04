import asyncio
import csv
import datetime
import getpass
import io
import json
import os
import platform
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.models.settings import CloudConnection, CronExecutionLog, CronScript, CronTask, DatabaseBackup, ManagedDatabase, SystemSetting
from app.services.cloud_storage_service import CloudStorageService, STORAGE_PROVIDER_IDS, is_storage_provider
from app.services.log_service import append_panel_log

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore


_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CRON_DIR = _DATA_DIR / "cron"
CRON_SCRIPTS_DIR = CRON_DIR / "scripts"
CRON_LOGS_DIR = CRON_DIR / "logs"
CRON_BACKUPS_DIR = CRON_DIR / "backups"

CRONTAB_START_MARKER = "# >>> CrossPanel Managed Cron Start"
CRONTAB_END_MARKER = "# <<< CrossPanel Managed Cron End"

PROHIBITED_COMMANDS: Tuple[str, ...] = (
    "shutdown",
    "init 0",
    "mkfs",
    "passwd",
    "chpasswd",
    "--stdin",
    "mkfs.ext",
    "mke2fs",
    "rm -rf /",
    "format c:",
    "rd /s /q c:\\",
)

TASK_TYPES: Tuple[str, ...] = (
    "Shell Script",
    "URL Request",
    "Backup Directory",
    "Backup Database",
    "Log Cleanup",
    "Custom Cron",
)

CYCLES: Tuple[str, ...] = (
    "Every Minute",
    "Hourly",
    "Daily",
    "Weekly",
    "Monthly",
    "Custom",
)

SHELL_OPTIONS: Tuple[str, ...] = (
    "auto",
    "sh",
    "bash",
    "zsh",
    "powershell",
    "cmd",
    "python",
)

MONTH_ALIASES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

DOW_ALIASES = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
}

PRESET_EXPRESSIONS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
    "@every_minute": "* * * * *",
}

WEEKDAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

NOTIFY_MODES: Tuple[str, ...] = ("never", "failure", "success", "always")

CRON_CHATOPS_SETTINGS_KEY = "cron_chatops_settings"

DEFAULT_CHATOPS_SETTINGS: Dict[str, Any] = {
    "enabled": False,
    "default_notify_on": "failure",  # never, failure, success, always
    "channels": [],                  # [] = all enabled ChatOps channels, or ["telegram", "discord", ...]
    "include_output": True,
    "output_max_chars": 600,
    "notify_manual_runs": True,
    "message_prefix": "[CrossPanel Cron]",
}

DEFAULT_SCRIPTS: List[Dict[str, Any]] = [
    # --- Backup & Restore ---
    {
        "name": "CrossPanel SQLite Online Backup",
        "description": "Cross-OS safe online SQLite backup with timestamp and 7-day retention pruning.",
        "shell": "python",
        "os_compat": "all",
        "category": "backup",
        "content": (
            "import datetime, pathlib, sqlite3\n"
            "src = pathlib.Path('data/crosspanel.db')\n"
            "dst_dir = pathlib.Path('data/projects/backups')\n"
            "dst_dir.mkdir(parents=True, exist_ok=True)\n"
            "stamp = datetime.datetime.utcnow().strftime('%Y%m%d_%H%M%S')\n"
            "out = dst_dir / f'crosspanel_sqlite_{stamp}.sqlite3'\n"
            "with sqlite3.connect(str(src)) as s, sqlite3.connect(str(out)) as d:\n"
            "    s.backup(d)\n"
            "files = sorted(dst_dir.glob('crosspanel_sqlite_*.sqlite3'), key=lambda p: p.stat().st_mtime, reverse=True)\n"
            "for old in files[7:]:\n"
            "    old.unlink(missing_ok=True)\n"
            "print(f'Backup OK: {out} ({out.stat().st_size // 1024} KB), kept {min(len(files), 7)} snapshots')\n"
        ),
    },
    {
        "name": "Website & App Directory Archive Backup",
        "description": "Cross-OS Python script that archives a folder into .tar.gz with automatic retention.",
        "shell": "python",
        "os_compat": "all",
        "category": "backup",
        "content": (
            "import datetime, pathlib, tarfile\n"
            "SOURCE_DIR = pathlib.Path('./data/projects')\n"
            "BACKUP_DIR = pathlib.Path('./data/cron/backups')\n"
            "KEEP = 7\n"
            "BACKUP_DIR.mkdir(parents=True, exist_ok=True)\n"
            "stamp = datetime.datetime.utcnow().strftime('%Y%m%d_%H%M%S')\n"
            "archive = BACKUP_DIR / f'projects_{stamp}.tar.gz'\n"
            "with tarfile.open(archive, 'w:gz') as tf:\n"
            "    tf.add(SOURCE_DIR, arcname=SOURCE_DIR.name)\n"
            "old_files = sorted(BACKUP_DIR.glob('projects_*.tar.gz'), key=lambda p: p.stat().st_mtime, reverse=True)\n"
            "for f in old_files[KEEP:]:\n"
            "    f.unlink(missing_ok=True)\n"
            "print(f'Archive ready: {archive} ({archive.stat().st_size // 1024} KB)')\n"
        ),
    },
    {
        "name": "PostgreSQL Dump & Gzip Retention",
        "description": "Dumps a PostgreSQL database with pg_dump, gzips it, and prunes backups older than 7 days.",
        "shell": "bash",
        "os_compat": "unix",
        "category": "backup",
        "content": (
            "set -euo pipefail\n"
            "DB_NAME=\"${DB_NAME:-postgres}\"\n"
            "BACKUP_DIR=\"${BACKUP_DIR:-./data/cron/backups}\"\n"
            "mkdir -p \"$BACKUP_DIR\"\n"
            "OUT=\"$BACKUP_DIR/pg_${DB_NAME}_$(date -u +%Y%m%d_%H%M%S).sql.gz\"\n"
            "pg_dump \"$DB_NAME\" | gzip > \"$OUT\"\n"
            "find \"$BACKUP_DIR\" -name \"pg_${DB_NAME}_*.sql.gz\" -mtime +7 -delete\n"
            "echo \"PostgreSQL backup saved: $OUT ($(du -h \"$OUT\" | cut -f1))\""
        ),
    },
    {
        "name": "MariaDB / MySQL Dump & Retention",
        "description": "Creates a consistent single-transaction mysqldump gzip archive and rotates old dumps.",
        "shell": "bash",
        "os_compat": "unix",
        "category": "backup",
        "content": (
            "set -euo pipefail\n"
            "DB_NAME=\"${DB_NAME:-app_db}\"\n"
            "BACKUP_DIR=\"${BACKUP_DIR:-./data/cron/backups}\"\n"
            "mkdir -p \"$BACKUP_DIR\"\n"
            "OUT=\"$BACKUP_DIR/mysql_${DB_NAME}_$(date -u +%Y%m%d_%H%M%S).sql.gz\"\n"
            "mysqldump --single-transaction --routines --triggers \"$DB_NAME\" | gzip > \"$OUT\"\n"
            "find \"$BACKUP_DIR\" -name \"mysql_${DB_NAME}_*.sql.gz\" -mtime +7 -delete\n"
            "echo \"MariaDB/MySQL backup saved: $OUT ($(du -h \"$OUT\" | cut -f1))\""
        ),
    },
    {
        "name": "Windows Folder ZIP Backup with Retention",
        "description": "PowerShell script that compresses a target folder to ZIP and keeps the latest 7 archives.",
        "shell": "powershell",
        "os_compat": "windows",
        "category": "backup",
        "content": (
            "$Source = 'C:\\inetpub\\wwwroot'\n"
            "$Dest = '.\\data\\cron\\backups'\n"
            "New-Item -ItemType Directory -Force -Path $Dest | Out-Null\n"
            "$Stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMdd_HHmmss')\n"
            "$Zip = Join-Path $Dest \"site_backup_$Stamp.zip\"\n"
            "Compress-Archive -Path $Source -DestinationPath $Zip -Force\n"
            "Get-ChildItem $Dest -Filter 'site_backup_*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -Skip 7 | Remove-Item -Force\n"
            "Write-Output \"Windows backup complete: $Zip\""
        ),
    },
    {
        "name": "Off-site Rsync Incremental Sync",
        "description": "Incrementally mirrors a local directory to a remote server or backup mount via rsync.",
        "shell": "bash",
        "os_compat": "unix",
        "category": "backup",
        "content": (
            "set -euo pipefail\n"
            "SRC=\"${SRC:-./data/projects/}\"\n"
            "DEST=\"${DEST:-./data/cron/backups/mirror/}\"\n"
            "mkdir -p \"$DEST\"\n"
            "rsync -avz --delete --stats \"$SRC\" \"$DEST\""
        ),
    },
    # --- Monitoring & ChatOps Reports ---
    {
        "name": "Daily Ops Summary for ChatOps",
        "description": "Cross-OS Python status report (host, OS, disk, RAM, uptime) formatted cleanly for Telegram/Discord/Slack.",
        "shell": "python",
        "os_compat": "all",
        "category": "webhook",
        "content": (
            "import datetime, platform, shutil\n"
            "try:\n"
            "    import psutil\n"
            "    cpu = psutil.cpu_percent(interval=0.5)\n"
            "    vm = psutil.virtual_memory()\n"
            "    mem_line = f'RAM: {vm.percent:.1f}% ({vm.used // (1024**2)} MB / {vm.total // (1024**2)} MB)'\n"
            "except Exception:\n"
            "    cpu, mem_line = 0.0, 'RAM: n/a'\n"
            "total, used, free = shutil.disk_usage('.')\n"
            "disk_pct = (used / total * 100) if total else 0\n"
            "print(f'Ops Summary ({datetime.datetime.utcnow().strftime(\"%Y-%m-%d %H:%M UTC\")})')\n"
            "print(f'Host: {platform.node()} ({platform.system()} {platform.release()})')\n"
            "print(f'CPU: {cpu:.1f}% | {mem_line}')\n"
            "print(f'Disk: {disk_pct:.1f}% used ({free // (1024**3)} GB free of {total // (1024**3)} GB)')\n"
        ),
    },
    {
        "name": "Website & API Health Monitor",
        "description": "Cross-OS HTTP check that exits non-zero on outage/slow response so ChatOps Failure Alerts fire automatically.",
        "shell": "python",
        "os_compat": "all",
        "category": "webhook",
        "content": (
            "import sys, time, urllib.request\n"
            "URLS = ['http://127.0.0.1:8000/api/health']\n"
            "failed = []\n"
            "for url in URLS:\n"
            "    t0 = time.perf_counter()\n"
            "    try:\n"
            "        with urllib.request.urlopen(url, timeout=10) as r:\n"
            "            ms = int((time.perf_counter() - t0) * 1000)\n"
            "            print(f'[OK] {url} -> HTTP {r.status} ({ms}ms)')\n"
            "            if r.status >= 400:\n"
            "                failed.append(f'{url} HTTP {r.status}')\n"
            "    except Exception as exc:\n"
            "        print(f'[FAIL] {url} -> {exc}')\n"
            "        failed.append(f'{url}: {exc}')\n"
            "if failed:\n"
            "    sys.exit(1)\n"
        ),
    },
    {
        "name": "SSL Certificate Expiry Checker",
        "description": "Checks TLS certificate expiration days for domains and fails if < 14 days remain (triggers ChatOps alert).",
        "shell": "python",
        "os_compat": "all",
        "category": "maintenance",
        "content": (
            "import datetime, socket, ssl, sys\n"
            "DOMAINS = ['example.com']\n"
            "WARN_DAYS = 14\n"
            "alerts = []\n"
            "for host in DOMAINS:\n"
            "    ctx = ssl.create_default_context()\n"
            "    with ctx.wrap_socket(socket.socket(), server_hostname=host) as s:\n"
            "        s.settimeout(8)\n"
            "        s.connect((host, 443))\n"
            "        cert = s.getpeercert()\n"
            "    exp = datetime.datetime.strptime(cert['notAfter'], '%b %d %H:%M:%S %Y %Z')\n"
            "    days = (exp - datetime.datetime.utcnow()).days\n"
            "    print(f'{host}: expires in {days} day(s) ({exp.date()})')\n"
            "    if days < WARN_DAYS:\n"
            "        alerts.append(f'{host} ({days}d)')\n"
            "if alerts:\n"
            "    print('EXPIRING SOON:', ', '.join(alerts))\n"
            "    sys.exit(1)\n"
        ),
    },
    {
        "name": "System Disk & Memory Health Report",
        "description": "Cross-OS Python diagnostic printing disk usage, CPU, and memory summary.",
        "shell": "python",
        "os_compat": "all",
        "category": "maintenance",
        "content": (
            "import platform, shutil, datetime\n"
            "total, used, free = shutil.disk_usage('.')\n"
            "print(f'[{datetime.datetime.utcnow().isoformat()}Z] Host: {platform.node()} ({platform.system()} {platform.release()})')\n"
            "print(f'Disk: {used // (1024**3)} GB used / {total // (1024**3)} GB total ({free // (1024**3)} GB free)')\n"
        ),
    },
    {
        "name": "Unix Disk & Load Check",
        "description": "Prints filesystem usage and system uptime on Linux and macOS.",
        "shell": "sh",
        "os_compat": "unix",
        "category": "maintenance",
        "content": "echo \"=== Disk Usage ===\"\ndf -h\necho \"=== Uptime ===\"\nuptime",
    },
    {
        "name": "Windows System & Disk Check",
        "description": "PowerShell report of logical drives and memory on Windows hosts.",
        "shell": "powershell",
        "os_compat": "windows",
        "category": "maintenance",
        "content": "Get-PSDrive -PSProvider FileSystem | Format-Table Name, @{n='Used(GB)';e={[math]::Round($_.Used/1GB,2)}}, @{n='Free(GB)';e={[math]::Round($_.Free/1GB,2)}} -AutoSize",
    },
    # --- Docker, Web & Deploy ---
    {
        "name": "Docker Prune Unused Resources",
        "description": "Removes dangling Docker images and stopped containers safely.",
        "shell": "auto",
        "os_compat": "all",
        "category": "cleanup",
        "content": "docker container prune -f\ndocker image prune -f",
    },
    {
        "name": "Docker Container Health Watchdog",
        "description": "Checks all Docker containers and exits non-zero if any container is unhealthy or exited unexpectedly.",
        "shell": "python",
        "os_compat": "all",
        "category": "maintenance",
        "content": (
            "import subprocess, sys\n"
            "proc = subprocess.run(['docker', 'ps', '-a', '--format', '{{.Names}}|{{.Status}}'], capture_output=True, text=True)\n"
            "if proc.returncode != 0:\n"
            "    print(proc.stderr or 'Docker not available')\n"
            "    sys.exit(proc.returncode)\n"
            "bad = []\n"
            "for line in proc.stdout.splitlines():\n"
            "    if not line.strip(): continue\n"
            "    name, status = line.split('|', 1)\n"
            "    print(f'{name}: {status}')\n"
            "    if 'unhealthy' in status.lower() or 'exited' in status.lower():\n"
            "        bad.append(f'{name} ({status})')\n"
            "if bad:\n"
            "    print('ALERT:', ', '.join(bad))\n"
            "    sys.exit(1)\n"
        ),
    },
    {
        "name": "Nginx Config Test & Graceful Reload",
        "description": "Validates Nginx configuration with nginx -t before performing a zero-downtime reload.",
        "shell": "sh",
        "os_compat": "unix",
        "category": "maintenance",
        "content": "nginx -t && nginx -s reload && echo \"Nginx configuration valid and reloaded\"",
    },
    {
        "name": "Git Pull & Build Hook",
        "description": "Fetches latest git changes and prints short status in the working directory.",
        "shell": "auto",
        "os_compat": "all",
        "category": "maintenance",
        "content": "git status --short\ngit fetch --all --prune",
    },
    # --- Cleanup & Security ---
    {
        "name": "Log Rotation & Old Log Pruner",
        "description": "Cross-OS Python log pruner removing .log/.gz/.old files older than 14 days from target directory.",
        "shell": "python",
        "os_compat": "all",
        "category": "cleanup",
        "content": (
            "import pathlib, time\n"
            "LOG_DIR = pathlib.Path('./data/logs')\n"
            "DAYS = 14\n"
            "cutoff = time.time() - DAYS * 86400\n"
            "removed, freed = 0, 0\n"
            "if LOG_DIR.is_dir():\n"
            "    for p in LOG_DIR.iterdir():\n"
            "        if p.is_file() and p.suffix.lower() in ('.log', '.gz', '.old', '.tmp') and p.stat().st_mtime < cutoff:\n"
            "            freed += p.stat().st_size\n"
            "            p.unlink(missing_ok=True)\n"
            "            removed += 1\n"
            "print(f'Pruned {removed} log file(s) older than {DAYS}d, freed {freed // 1024} KB')\n"
        ),
    },
    {
        "name": "Clear Temporary Cache Files",
        "description": "Cross-OS Python script to inspect and report temporary cache size.",
        "shell": "python",
        "os_compat": "all",
        "category": "cleanup",
        "content": (
            "import os, tempfile\n"
            "tmp = tempfile.gettempdir()\n"
            "entries = os.listdir(tmp)\n"
            "print(f'Temp dir: {tmp} ({len(entries)} entries)')\n"
        ),
    },
    {
        "name": "Open Ports & Listening Services Audit",
        "description": "Cross-OS security snapshot listing local listening TCP ports using psutil.",
        "shell": "python",
        "os_compat": "all",
        "category": "maintenance",
        "content": (
            "import psutil\n"
            "conns = [c for c in psutil.net_connections(kind='tcp') if c.status == 'LISTEN']\n"
            "seen = sorted({(c.laddr.ip, c.laddr.port, c.pid) for c in conns if c.laddr})\n"
            "print(f'Listening TCP endpoints: {len(seen)}')\n"
            "for ip, port, pid in seen[:40]:\n"
            "    print(f'  {ip}:{port} (pid={pid})')\n"
        ),
    },
    {
        "name": "Windows Temp & Log Cleanup",
        "description": "PowerShell script that clears temporary files older than 7 days on Windows.",
        "shell": "powershell",
        "os_compat": "windows",
        "category": "cleanup",
        "content": (
            "$Cutoff = (Get-Date).AddDays(-7)\n"
            "$Items = Get-ChildItem -Path $env:TEMP -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -lt $Cutoff }\n"
            "$Count = ($Items | Measure-Object).Count\n"
            "$Items | Remove-Item -Force -ErrorAction SilentlyContinue\n"
            "Write-Output \"Removed $Count temporary file(s) older than 7 days from $env:TEMP\""
        ),
    },
]


def _ensure_dirs() -> None:
    CRON_DIR.mkdir(parents=True, exist_ok=True)
    CRON_SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    CRON_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    CRON_BACKUPS_DIR.mkdir(parents=True, exist_ok=True)


def get_host_os() -> str:
    sys_name = platform.system().lower()
    if sys_name == "windows":
        return "windows"
    if sys_name == "darwin":
        return "mac"
    return "linux"


def get_current_user() -> str:
    try:
        return getpass.getuser() or os.environ.get("USER") or os.environ.get("USERNAME") or "root"
    except Exception:
        return "root"


def is_privileged_user() -> bool:
    host = get_host_os()
    if host == "windows":
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        except Exception:
            return False
    try:
        return os.geteuid() == 0  # type: ignore[attr-defined]
    except Exception:
        return False


def _find_bin(names: Tuple[str, ...]) -> Optional[str]:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
        if get_host_os() != "windows":
            for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"):
                cand = os.path.join(prefix, name)
                if os.path.isfile(cand) and os.access(cand, os.X_OK):
                    return cand
    return None


def _get_tz(tz_name: str) -> datetime.tzinfo:
    name = (tz_name or "UTC").strip()
    if not name or name.upper() == "UTC":
        return datetime.timezone.utc
    if name.lower() == "local":
        return datetime.datetime.now().astimezone().tzinfo or datetime.timezone.utc
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    # Common fixed-offset fallback (useful on minimal Windows builds without tzdata)
    offsets = {
        "Asia/Phnom_Penh": 7,
        "Asia/Bangkok": 7,
        "Asia/Ho_Chi_Minh": 7,
        "Asia/Singapore": 8,
        "Asia/Tokyo": 9,
        "Asia/Shanghai": 8,
        "Asia/Seoul": 9,
        "Europe/London": 0,
        "Europe/Berlin": 1,
        "Europe/Paris": 1,
        "America/New_York": -5,
        "America/Chicago": -6,
        "America/Los_Angeles": -8,
        "Australia/Sydney": 10,
    }
    if name in offsets:
        return datetime.timezone(datetime.timedelta(hours=offsets[name]))
    return datetime.timezone.utc


def check_prohibited_command(script: str) -> Optional[str]:
    text = script or ""
    for command in sorted(PROHIBITED_COMMANDS, key=len, reverse=True):
        if command == "init 0":
            pattern = r"init\s+0"
        elif command == "rm -rf /":
            pattern = r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$|;|\||&)"
        else:
            pattern = re.escape(command)
        if re.search(rf"(^|[^a-zA-Z0-9_]){pattern}($|[^a-zA-Z0-9_])", text, re.IGNORECASE):
            return command
    return None


# ==============================================================================
# Cron Expression Parser, Validator & Next-Run Calculator
# ==============================================================================

def _parse_cron_token(token: str, min_val: int, max_val: int, aliases: Optional[Dict[str, int]] = None, is_dow: bool = False) -> Set[int]:
    token = token.strip().lower()
    if not token:
        raise ValueError("Empty cron field token.")

    if aliases:
        for k, v in aliases.items():
            token = re.sub(rf"\b{k}\b", str(v), token)

    step = 1
    if "/" in token:
        parts = token.split("/")
        if len(parts) != 2 or not parts[1].isdigit() or int(parts[1]) <= 0:
            raise ValueError(f"Invalid step value in '{token}'.")
        token, step = parts[0], int(parts[1])

    if token == "*":
        start, end = min_val, max_val
    elif "-" in token:
        bounds = token.split("-")
        if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
            raise ValueError(f"Invalid range '{token}'.")
        start, end = int(bounds[0]), int(bounds[1])
        if is_dow and end == 7:
            end = 7
        if start < min_val or end > (7 if is_dow else max_val) or start > end:
            raise ValueError(f"Range '{token}' out of bounds ({min_val}-{max_val}).")
    else:
        if not token.isdigit():
            raise ValueError(f"Invalid cron value '{token}'.")
        val = int(token)
        if is_dow and val == 7:
            val = 0
        if val < min_val or val > max_val:
            raise ValueError(f"Value '{val}' out of bounds ({min_val}-{max_val}).")
        if step > 1:
            start, end = val, max_val
        else:
            return {val}

    result: Set[int] = set()
    for v in range(start, end + 1, step):
        if is_dow and v == 7:
            result.add(0)
        else:
            result.add(v)
    return result


def parse_cron_expression(expression: str) -> Tuple[Set[int], Set[int], Set[int], Set[int], Set[int], bool, bool]:
    """
    Parse a 5-field cron expression (or @preset).
    Returns: (minutes, hours, doms, months, dows, dom_is_wildcard, dow_is_wildcard)
    Note: weekday follows cron standard where 0 = Sunday, 1 = Monday ... 6 = Saturday.
    """
    expr = (expression or "").strip()
    if not expr:
        raise ValueError("Cron expression cannot be empty.")
    low = expr.lower()
    if low in PRESET_EXPRESSIONS:
        expr = PRESET_EXPRESSIONS[low]

    fields = expr.split()
    if len(fields) != 5:
        raise ValueError(f"Expected 5 cron fields (min hour dom month dow), got {len(fields)}: '{expression}'.")

    f_min, f_hour, f_dom, f_mon, f_dow = fields

    def parse_field(raw: str, lo: int, hi: int, aliases: Optional[Dict[str, int]] = None, is_dow: bool = False) -> Set[int]:
        values: Set[int] = set()
        for piece in raw.split(","):
            values.update(_parse_cron_token(piece, lo, hi, aliases=aliases, is_dow=is_dow))
        if not values:
            raise ValueError(f"Empty field '{raw}'.")
        return values

    minutes = parse_field(f_min, 0, 59)
    hours = parse_field(f_hour, 0, 23)
    doms = parse_field(f_dom, 1, 31)
    months = parse_field(f_mon, 1, 12, aliases=MONTH_ALIASES)
    dows = parse_field(f_dow, 0, 6, aliases=DOW_ALIASES, is_dow=True)

    dom_wild = f_dom.strip() in ("*", "*/1")
    dow_wild = f_dow.strip() in ("*", "*/1")
    return minutes, hours, doms, months, dows, dom_wild, dow_wild


def _cron_dow(dt: datetime.datetime) -> int:
    # Python weekday(): Mon=0..Sun=6 -> Cron: Sun=0, Mon=1..Sat=6
    return (dt.weekday() + 1) % 7


def matches_cron_expression(expression: str, dt: datetime.datetime) -> bool:
    minutes, hours, doms, months, dows, dom_wild, dow_wild = parse_cron_expression(expression)
    if dt.month not in months:
        return False
    if dt.hour not in hours or dt.minute not in minutes:
        return False
    dom_match = dt.day in doms
    dow_match = _cron_dow(dt) in dows
    if not dom_wild and not dow_wild:
        return dom_match or dow_match
    return dom_match and dow_match


def next_run_for_expression(expression: str, tz_name: str = "UTC", after: Optional[datetime.datetime] = None) -> Optional[datetime.datetime]:
    """Compute the next UTC datetime when `expression` matches in `tz_name`."""
    minutes, hours, doms, months, dows, dom_wild, dow_wild = parse_cron_expression(expression)
    tz = _get_tz(tz_name)
    base_utc = after or datetime.datetime.now(datetime.timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=datetime.timezone.utc)
    cur = base_utc.astimezone(tz).replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)

    max_year = cur.year + 5
    while cur.year <= max_year:
        if cur.month not in months:
            if cur.month == 12:
                cur = cur.replace(year=cur.year + 1, month=1, day=1, hour=0, minute=0)
            else:
                cur = cur.replace(month=cur.month + 1, day=1, hour=0, minute=0)
            continue

        dom_match = cur.day in doms
        dow_match = _cron_dow(cur) in dows
        day_ok = (dom_match or dow_match) if (not dom_wild and not dow_wild) else (dom_match and dow_match)
        if not day_ok:
            cur = (cur + datetime.timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if cur.hour not in hours:
            cur = (cur + datetime.timedelta(hours=1)).replace(minute=0)
            continue

        if cur.minute not in minutes:
            cur = cur + datetime.timedelta(minutes=1)
            continue

        return cur.astimezone(datetime.timezone.utc)
    return None


def compute_next_runs(expressions: List[str], tz_name: str = "UTC", count: int = 5, after: Optional[datetime.datetime] = None) -> List[str]:
    """Compute up to `count` upcoming ISO-8601 run timestamps across one or more cron expressions."""
    valid_exprs = [e.strip() for e in expressions if e and e.strip()]
    if not valid_exprs:
        return []
    tz = _get_tz(tz_name)
    cursor = after or datetime.datetime.now(datetime.timezone.utc)
    if cursor.tzinfo is None:
        cursor = cursor.replace(tzinfo=datetime.timezone.utc)

    results: List[str] = []
    for _ in range(count):
        candidates: List[datetime.datetime] = []
        for expr in valid_exprs:
            try:
                nxt = next_run_for_expression(expr, tz_name=tz_name, after=cursor)
                if nxt is not None:
                    candidates.append(nxt)
            except Exception:
                continue
        if not candidates:
            break
        earliest = min(candidates)
        results.append(earliest.astimezone(tz).strftime("%Y-%m-%d %H:%M %Z").strip())
        cursor = earliest
    return results


def compute_next_run_utc(expressions: List[str], tz_name: str = "UTC") -> Optional[datetime.datetime]:
    candidates: List[datetime.datetime] = []
    now = datetime.datetime.now(datetime.timezone.utc)
    for expr in expressions:
        if not expr.strip():
            continue
        try:
            nxt = next_run_for_expression(expr.strip(), tz_name=tz_name, after=now)
            if nxt is not None:
                candidates.append(nxt)
        except Exception:
            continue
    if not candidates:
        return None
    return min(candidates).replace(tzinfo=None)


def build_cron_expressions(cycle: str, times: List[str], day: str = "1", custom_expression: str = "") -> List[str]:
    """Convert UI cycle/times/day or custom cron expression into validated 5-field cron expressions."""
    c = (cycle or "Daily").strip()
    if c == "Custom":
        raw_lines = [ln.strip() for ln in re.split(r"[\n;]+", custom_expression or "") if ln.strip()]
        if not raw_lines:
            raise ValueError("Enter a valid 5-field cron expression (e.g. '*/5 * * * *').")
        for ln in raw_lines:
            parse_cron_expression(ln)
        return raw_lines

    if c == "Every Minute":
        return ["* * * * *"]

    clean_times = [t.strip() for t in (times or []) if t and t.strip()]
    if not clean_times:
        clean_times = ["01:30"]
    if len(set(clean_times)) != len(clean_times):
        raise ValueError("Execution times must be different.")

    exprs: List[str] = []
    for t in clean_times:
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
            raise ValueError(f"Invalid execution time '{t}'. Expected HH:MM (24-hour).")
        hh, mm = int(t[:2]), int(t[3:5])
        if c == "Hourly":
            exprs.append(f"{mm} * * * *")
        elif c == "Daily":
            exprs.append(f"{mm} {hh} * * *")
        elif c == "Weekly":
            if not re.match(r"^[0-6]$", str(day).strip()):
                raise ValueError("Weekday must be 0 (Sunday) through 6 (Saturday).")
            exprs.append(f"{mm} {hh} * * {int(day)}")
        elif c == "Monthly":
            if not re.match(r"^([1-9]|[12]\d|3[01])$", str(day).strip()):
                raise ValueError("Day of month must be between 1 and 31.")
            exprs.append(f"{mm} {hh} {int(day)} * *")
        else:
            raise ValueError(f"Unsupported execution cycle '{c}'.")

    # Deduplicate hourly minute expressions while preserving order
    deduped: List[str] = []
    for e in exprs:
        if e not in deduped:
            deduped.append(e)
    return deduped


def describe_schedule(cycle: str, times: List[str], day: str = "1", expressions: Optional[List[str]] = None) -> str:
    c = (cycle or "Daily").strip()
    if c == "Every Minute":
        return "Every minute (* * * * *)"
    if c == "Custom":
        joined = "; ".join(expressions or [])
        return f"Custom ({joined})" if joined else "Custom schedule"
    if c == "Hourly":
        mins = ", ".join(f":{t[3:5]}" for t in (times or ["00:00"]) if len(t) >= 5)
        return f"Hourly at {mins}"
    t_str = ", ".join(times or ["01:30"])
    if c == "Weekly":
        idx = int(day) if str(day).isdigit() and 0 <= int(day) <= 6 else 0
        return f"Weekly ({WEEKDAY_NAMES[idx]}) at {t_str}"
    if c == "Monthly":
        return f"Monthly (day {day}) at {t_str}"
    return f"Daily at {t_str}"


def task_expressions(task: CronTask) -> List[str]:
    raw = (task.cron_expression or task.schedule or "").strip()
    if raw:
        parts = [p.strip() for p in re.split(r"[\n;]+", raw) if p.strip()]
        valid = []
        for p in parts:
            try:
                parse_cron_expression(p)
                valid.append(p)
            except Exception:
                pass
        if valid:
            return valid
    try:
        times = json.loads(task.times_json or '["01:30"]')
        if not isinstance(times, list):
            times = ["01:30"]
    except Exception:
        times = ["01:30"]
    try:
        return build_cron_expressions(task.cycle or "Daily", times, task.day or "1")
    except Exception:
        return ["30 1 * * *"]


def serialize_task(task: CronTask) -> Dict[str, Any]:
    try:
        times = json.loads(task.times_json or '["01:30"]')
        if not isinstance(times, list) or not times:
            times = ["01:30"]
    except Exception:
        times = ["01:30"]

    try:
        headers = json.loads(task.http_headers_json or "{}")
        if not isinstance(headers, dict):
            headers = {}
    except Exception:
        headers = {}

    try:
        notify_channels = json.loads(task.notify_channels_json or "[]")
        if not isinstance(notify_channels, list):
            notify_channels = []
    except Exception:
        notify_channels = []

    exprs = task_expressions(task)
    tz_name = task.timezone or "UTC"
    upcoming = compute_next_runs(exprs, tz_name=tz_name, count=3) if task.enabled else []

    return {
        "id": task.id,
        "name": task.name,
        "type": task.task_type or "Shell Script",
        "task_type": task.task_type or "Shell Script",
        "cycle": task.cycle or "Daily",
        "times": times,
        "day": str(task.day or "1"),
        "schedule": task.schedule or (exprs[0] if exprs else "30 1 * * *"),
        "cron_expression": "; ".join(exprs),
        "cron_expressions": exprs,
        "schedule_label": describe_schedule(task.cycle or "Daily", times, str(task.day or "1"), exprs),
        "user": task.exec_user or get_current_user(),
        "timezone": tz_name,
        "shell": task.shell or "auto",
        "working_dir": task.working_dir or "",
        "script": task.command or "",
        "command": task.command or "",
        "category": task.category or "maintenance",
        "timeout_seconds": int(task.timeout_seconds or 300),
        "max_retries": int(task.max_retries or 0),
        "enabled": bool(task.enabled),
        "sync_os": bool(task.sync_os),
        "os_sync_backend": task.os_sync_backend or "",
        "os_sync_ref": task.os_sync_ref or "",
        "os_sync_status": task.os_sync_status or "panel_only",
        "os_sync_error": task.os_sync_error or "",
        "notify_chatops": bool(task.notify_chatops),
        "notify_on": task.notify_on or "failure",
        "notify_channels": [str(c) for c in notify_channels],
        "target_url": task.target_url or "",
        "http_method": task.http_method or "GET",
        "http_headers": headers,
        "http_body": task.http_body or "",
        "target_path": task.target_path or "",
        "backup_dest": task.backup_dest or "",
        "backup_storage_id": task.backup_storage_id,
        "backup_remote_path": task.backup_remote_path or "",
        "retention_count": int(task.retention_count or 7),
        "run_count": int(task.run_count or 0),
        "last_run": task.last_run.isoformat() + "Z" if task.last_run else None,
        "last_status": task.last_status or "READY",
        "last_output": task.last_output or "",
        "last_duration_ms": int(task.last_duration_ms or 0),
        "last_exit_code": task.last_exit_code,
        "next_run": task.next_run.isoformat() + "Z" if task.next_run else None,
        "upcoming_runs": upcoming,
        "created_at": task.created_at.isoformat() + "Z" if task.created_at else None,
        "updated_at": task.updated_at.isoformat() + "Z" if task.updated_at else None,
    }


def serialize_log(log: CronExecutionLog) -> Dict[str, Any]:
    return {
        "id": log.id,
        "task_id": log.task_id,
        "task_name": log.task_name,
        "trigger": log.trigger,
        "status": log.status,
        "exit_code": log.exit_code,
        "duration_ms": int(log.duration_ms or 0),
        "os_platform": log.os_platform or get_host_os(),
        "shell_used": log.shell_used or "",
        "command_preview": log.command_preview or "",
        "output": log.output or "",
        "chatops_sent": bool(log.chatops_sent),
        "chatops_result": log.chatops_result or "",
        "started_at": log.started_at.isoformat() + "Z" if log.started_at else None,
        "finished_at": log.finished_at.isoformat() + "Z" if log.finished_at else None,
    }


def is_os_compatible(os_compat: str, host_os: Optional[str] = None) -> bool:
    target = (os_compat or "all").strip().lower()
    host = (host_os or get_host_os()).strip().lower()
    if target == "all":
        return True
    if target == "unix":
        return host in ("linux", "mac")
    return target == host


def serialize_script(script: CronScript) -> Dict[str, Any]:
    compat = script.os_compat or "all"
    return {
        "id": script.id,
        "name": script.name,
        "description": script.description or "",
        "content": script.content,
        "shell": script.shell or "auto",
        "os_compat": compat,
        "compatible_with_host": is_os_compatible(compat),
        "category": script.category or "maintenance",
        "enabled": bool(script.enabled),
        "created_at": script.created_at.isoformat() + "Z" if script.created_at else None,
        "updated_at": script.updated_at.isoformat() + "Z" if script.updated_at else None,
    }


# ==============================================================================
# Cross-OS Environment Detection & Native OS Scheduler Adapter
# ==============================================================================

def _run_subprocess(cmd: List[str], input_text: Optional[str] = None, timeout: int = 15) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s"
    except FileNotFoundError:
        return 127, "", f"Command not found: {cmd[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def detect_available_shells() -> List[Dict[str, Any]]:
    host = get_host_os()
    candidates = [
        ("bash", ("bash",)),
        ("sh", ("sh",)),
        ("zsh", ("zsh",)),
        ("powershell", ("pwsh", "powershell", "powershell.exe")),
        ("cmd", ("cmd.exe", "cmd")),
        ("python", (sys.executable, "python3", "python")),
    ]
    found: List[Dict[str, Any]] = []
    for key, bins in candidates:
        path = None
        for b in bins:
            if b == sys.executable and os.path.isfile(b):
                path = b
                break
            hit = _find_bin((b,))
            if hit:
                path = hit
                break
        if path:
            found.append({"id": key, "path": path, "default": (host == "windows" and key == "powershell") or (host != "windows" and key == "bash")})
    if not any(s["default"] for s in found) and found:
        found[0]["default"] = True
    return found


def detect_os_scheduler_info() -> Dict[str, Any]:
    host = get_host_os()
    shells = detect_available_shells()
    default_shell = next((s["id"] for s in shells if s["default"]), "sh" if host != "windows" else "powershell")

    native_backend = ""
    native_available = False
    native_label = "Unavailable"
    native_detail = ""
    daemon_running = False

    if host == "linux":
        crontab_bin = _find_bin(("crontab",))
        native_backend = "crontab"
        native_available = bool(crontab_bin)
        native_label = "Linux Crontab"
        systemctl = _find_bin(("systemctl",))
        if systemctl:
            for svc in ("cron", "crond"):
                rc, out, _ = _run_subprocess([systemctl, "is-active", svc], timeout=5)
                if rc == 0 and "active" in out.lower():
                    daemon_running = True
                    native_detail = f"crontab ({crontab_bin}) · {svc} service active"
                    break
        if not native_detail:
            native_detail = f"crontab ({crontab_bin})" if crontab_bin else "crontab binary not found; built-in CrossPanel scheduler handles all jobs"
    elif host == "mac":
        launchctl = _find_bin(("launchctl",))
        crontab_bin = _find_bin(("crontab",))
        if launchctl:
            native_backend = "launchd"
            native_available = True
            daemon_running = True
            native_label = "macOS launchd (LaunchAgents)"
            native_detail = f"launchctl ({launchctl}) · ~/Library/LaunchAgents" + (f" + crontab ({crontab_bin})" if crontab_bin else "")
        elif crontab_bin:
            native_backend = "crontab"
            native_available = True
            daemon_running = True
            native_label = "macOS Crontab"
            native_detail = f"crontab ({crontab_bin})"
    else:  # windows
        schtasks = _find_bin(("schtasks.exe", "schtasks"))
        native_backend = "schtasks"
        native_available = bool(schtasks)
        daemon_running = bool(schtasks)
        native_label = "Windows Task Scheduler"
        native_detail = f"schtasks ({schtasks}) · \\CrossPanel\\ folder" if schtasks else "schtasks.exe not available; built-in scheduler active"

    return {
        "host_os": host,
        "platform": platform.platform(),
        "hostname": platform.node(),
        "architecture": platform.machine(),
        "current_user": get_current_user(),
        "is_privileged": is_privileged_user(),
        "default_shell": default_shell,
        "available_shells": shells,
        "native_backend": native_backend,
        "native_available": native_available,
        "native_label": native_label,
        "native_detail": native_detail,
        "native_daemon_running": daemon_running,
        "supported_os_targets": ["linux", "mac", "windows"],
        "builtin_scheduler": CronService.get_scheduler_status(),
    }


def _resolve_shell_command(shell: str, script_path: Path) -> Tuple[List[str], str]:
    host = get_host_os()
    req = (shell or "auto").strip().lower()

    if req == "python":
        py = sys.executable or _find_bin(("python3", "python")) or "python3"
        return [py, str(script_path)], "python"

    if req == "powershell" or (req == "auto" and host == "windows"):
        ps = _find_bin(("pwsh", "powershell.exe", "powershell"))
        if ps:
            return [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script_path)], "powershell"
        if host == "windows":
            cmd_bin = _find_bin(("cmd.exe", "cmd")) or "cmd.exe"
            return [cmd_bin, "/c", str(script_path)], "cmd"

    if req == "cmd":
        cmd_bin = _find_bin(("cmd.exe", "cmd")) or "cmd.exe"
        return [cmd_bin, "/c", str(script_path)], "cmd"

    if req in ("bash", "zsh", "sh"):
        found = _find_bin((req,))
        if found:
            return [found, str(script_path)], req

    # Default auto on Unix
    if host != "windows":
        for cand in ("bash", "sh", "zsh"):
            found = _find_bin((cand,))
            if found:
                return [found, str(script_path)], cand
        return ["/bin/sh", str(script_path)], "sh"

    cmd_bin = _find_bin(("cmd.exe", "cmd")) or "cmd.exe"
    return [cmd_bin, "/c", str(script_path)], "cmd"


def _write_task_script_file(task: CronTask, for_native_wrapper: bool = False) -> Tuple[Path, str]:
    _ensure_dirs()
    host = get_host_os()
    shell = (task.shell or "auto").strip().lower()
    task_type = (task.task_type or "Shell Script").strip()

    if task_type != "Shell Script" and task_type != "Custom Cron":
        # Non-shell tasks run through python runner when invoked via native OS scheduler
        ext = ".py"
        script_path = CRON_SCRIPTS_DIR / f"task_{task.id}{ext}"
        payload = json.dumps({
            "task_id": task.id,
            "task_type": task_type,
            "target_url": task.target_url or "",
            "http_method": task.http_method or "GET",
            "target_path": task.target_path or "",
            "backup_dest": task.backup_dest or "",
            "retention_count": int(task.retention_count or 7),
        })
        code = (
            "#!/usr/bin/env python3\n"
            "import json, sys, urllib.request, datetime\n"
            f"CFG = {payload!r}\n"
            "cfg = json.loads(CFG)\n"
            "print(f'[{datetime.datetime.utcnow().isoformat()}Z] Running native CrossPanel task #{cfg[\"task_id\"]} ({cfg[\"task_type\"]})')\n"
            "if cfg['task_type'] == 'URL Request' and cfg['target_url']:\n"
            "    req = urllib.request.Request(cfg['target_url'], method=cfg['http_method'])\n"
            "    with urllib.request.urlopen(req, timeout=60) as resp:\n"
            "        print('HTTP', resp.status, resp.read(512).decode('utf-8', 'replace'))\n"
        )
        script_path.write_text(code, encoding="utf-8")
        if host != "windows":
            try:
                os.chmod(script_path, 0o750)
            except Exception:
                pass
        return script_path, "python"

    if shell == "python":
        ext = ".py"
    elif shell == "powershell" or (shell == "auto" and host == "windows"):
        ext = ".ps1"
    elif shell == "cmd":
        ext = ".bat"
    else:
        ext = ".sh"

    script_path = CRON_SCRIPTS_DIR / f"task_{task.id}{ext}"
    body = (task.command or "").replace("\r\n", "\n")
    if ext == ".bat":
        content = "@echo off\r\n" + body.replace("\n", "\r\n") + "\r\n"
    elif ext == ".ps1":
        content = "$ErrorActionPreference = 'Stop'\r\n" + body.replace("\n", "\r\n") + "\r\n"
    elif ext == ".py":
        content = "#!/usr/bin/env python3\n" + body + "\n"
    else:
        shebang = f"#!/usr/bin/env {shell}\n" if shell in ("bash", "zsh", "sh") else "#!/bin/sh\n"
        if body.startswith("#!"):
            content = body + "\n"
        else:
            content = shebang + body + "\n"

    script_path.write_text(content, encoding="utf-8")
    if host != "windows":
        try:
            os.chmod(script_path, 0o750)
        except Exception:
            pass

    if for_native_wrapper and host != "windows":
        wrapper_path = CRON_SCRIPTS_DIR / f"wrapper_{task.id}.sh"
        log_path = CRON_LOGS_DIR / f"task_{task.id}.log"
        cmd_list, used_shell = _resolve_shell_command(shell, script_path)
        quoted_cmd = " ".join(f'"{c}"' for c in cmd_list)
        cd_line = f'cd "{task.working_dir}" || exit 1\n' if (task.working_dir or "").strip() else ""
        wrapper = (
            "#!/bin/sh\n"
            f'echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] [OS-NATIVE] Starting task #{task.id} ({task.name})" >> "{log_path}"\n'
            f"{cd_line}"
            f'{quoted_cmd} >> "{log_path}" 2>&1\n'
            "RC=$?\n"
            f'echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] [OS-NATIVE] Finished task #{task.id} with exit code $RC" >> "{log_path}"\n'
            "exit $RC\n"
        )
        wrapper_path.write_text(wrapper, encoding="utf-8")
        try:
            os.chmod(wrapper_path, 0o750)
        except Exception:
            pass
        return wrapper_path, used_shell

    return script_path, shell


def _read_unix_crontab() -> Tuple[bool, str, str]:
    crontab_bin = _find_bin(("crontab",))
    if not crontab_bin:
        return False, "", "crontab binary not found"
    rc, out, err = _run_subprocess([crontab_bin, "-l"], timeout=10)
    if rc != 0:
        low = (err or out).lower()
        if "no crontab for" in low:
            return True, "", ""
        return False, out, err or "Unable to read crontab"
    return True, out, ""


def _write_unix_crontab(content: str) -> Tuple[bool, str]:
    crontab_bin = _find_bin(("crontab",))
    if not crontab_bin:
        return False, "crontab binary not found"
    rc, out, err = _run_subprocess([crontab_bin, "-"], input_text=content, timeout=10)
    if rc != 0:
        return False, (err or out or "Failed to install crontab").strip()
    return True, "Crontab updated successfully"


def _strip_crosspanel_crontab_block(raw: str) -> str:
    lines = (raw or "").splitlines()
    kept: List[str] = []
    inside = False
    for line in lines:
        if line.strip() == CRONTAB_START_MARKER:
            inside = True
            continue
        if line.strip() == CRONTAB_END_MARKER:
            inside = False
            continue
        if not inside:
            kept.append(line)
    # Trim trailing blank lines cleanly
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept)


def _plist_calendar_intervals(exprs: List[str]) -> Tuple[Optional[int], List[Dict[str, int]]]:
    """Convert cron expressions into macOS launchd StartInterval or StartCalendarInterval entries."""
    if len(exprs) == 1 and exprs[0].strip() == "* * * * *":
        return 60, []

    # Check single step minute expression like */5 * * * *
    if len(exprs) == 1:
        m = re.match(r"^\*/(\d+)\s+\*\s+\*\s+\*\s+\*$", exprs[0].strip())
        if m:
            return int(m.group(1)) * 60, []

    intervals: List[Dict[str, int]] = []
    for expr in exprs:
        try:
            mins, hours, doms, months, dows, dom_w, dow_w = parse_cron_expression(expr)
        except Exception:
            continue
        # Keep plist compact: cap combinations
        m_list = sorted(mins) if len(mins) < 60 else [None]
        h_list = sorted(hours) if len(hours) < 24 else [None]
        d_list = sorted(doms) if not dom_w else [None]
        mo_list = sorted(months) if len(months) < 12 else [None]
        w_list = sorted(dows) if not dow_w else [None]

        for mo in mo_list:
            for d in d_list:
                for w in w_list:
                    for h in h_list:
                        for mi in m_list:
                            entry: Dict[str, int] = {}
                            if mo is not None:
                                entry["Month"] = mo
                            if d is not None:
                                entry["Day"] = d
                            if w is not None:
                                entry["Weekday"] = w
                            if h is not None:
                                entry["Hour"] = h
                            if mi is not None:
                                entry["Minute"] = mi
                            intervals.append(entry)
                            if len(intervals) >= 64:
                                return None, intervals
    return None, intervals


def _sync_macos_launchd_task(task: CronTask) -> Tuple[bool, str, str]:
    launch_dir = Path.home() / "Library" / "LaunchAgents"
    try:
        launch_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return False, "", f"Cannot access ~/Library/LaunchAgents: {exc}"
    label = f"com.crosspanel.cron.task-{task.id}"
    plist_path = launch_dir / f"{label}.plist"
    launchctl = _find_bin(("launchctl",))

    if not task.enabled or not task.sync_os:
        if plist_path.exists():
            if launchctl:
                uid = os.getuid() if hasattr(os, "getuid") else 501
                _run_subprocess([launchctl, "bootout", f"gui/{uid}", str(plist_path)], timeout=10)
                _run_subprocess([launchctl, "unload", "-w", str(plist_path)], timeout=10)
            try:
                plist_path.unlink()
            except Exception:
                pass
        return True, "", "Removed launchd LaunchAgent"

    wrapper_path, _ = _write_task_script_file(task, for_native_wrapper=True)
    log_path = CRON_LOGS_DIR / f"task_{task.id}.log"
    exprs = task_expressions(task)
    start_interval, calendar_intervals = _plist_calendar_intervals(exprs)

    plist_obj: Dict[str, Any] = {
        "Label": label,
        "ProgramArguments": ["/bin/sh", str(wrapper_path)],
        "StandardOutPath": str(log_path),
        "StandardErrorPath": str(log_path),
        "RunAtLoad": False,
    }
    if (task.working_dir or "").strip():
        plist_obj["WorkingDirectory"] = task.working_dir.strip()
    if start_interval is not None:
        plist_obj["StartInterval"] = start_interval
    elif calendar_intervals:
        plist_obj["StartCalendarInterval"] = calendar_intervals[0] if len(calendar_intervals) == 1 else calendar_intervals
    else:
        plist_obj["StartInterval"] = 3600

    with open(plist_path, "wb") as fp:
        plistlib.dump(plist_obj, fp)

    if launchctl:
        uid = os.getuid() if hasattr(os, "getuid") else 501
        _run_subprocess([launchctl, "bootout", f"gui/{uid}", str(plist_path)], timeout=10)
        rc, out, err = _run_subprocess([launchctl, "bootstrap", f"gui/{uid}", str(plist_path)], timeout=10)
        if rc != 0:
            rc2, out2, err2 = _run_subprocess([launchctl, "load", "-w", str(plist_path)], timeout=10)
            if rc2 != 0:
                return False, str(plist_path), (err or err2 or out or out2 or "launchctl failed").strip()

    return True, str(plist_path), f"Synced launchd agent {label}"


def _sync_windows_schtasks_task(task: CronTask) -> Tuple[bool, str, str]:
    schtasks = _find_bin(("schtasks.exe", "schtasks"))
    if not schtasks:
        return False, "", "schtasks.exe not available"

    base_tn = f"\\CrossPanel\\Task_{task.id}"
    # Remove any previous slots for this task first
    for slot in range(10):
        tn = base_tn if slot == 0 else f"{base_tn}_{slot}"
        _run_subprocess([schtasks, "/Delete", "/TN", tn, "/F"], timeout=10)

    if not task.enabled or not task.sync_os:
        return True, "", f"Removed Windows scheduled task {base_tn}"

    script_path, used_shell = _write_task_script_file(task, for_native_wrapper=False)
    cmd_parts, _ = _resolve_shell_command(used_shell, script_path)
    tr_cmd = " ".join(f'"{p}"' if " " in p else p for p in cmd_parts)

    cycle = (task.cycle or "Daily").strip()
    try:
        times = json.loads(task.times_json or '["01:30"]')
        if not isinstance(times, list) or not times:
            times = ["01:30"]
    except Exception:
        times = ["01:30"]

    created_names: List[str] = []
    if cycle == "Every Minute":
        rc, out, err = _run_subprocess([schtasks, "/Create", "/F", "/TN", base_tn, "/TR", tr_cmd, "/SC", "MINUTE", "/MO", "1"], timeout=15)
        if rc != 0:
            return False, base_tn, (err or out or "schtasks /Create failed").strip()
        created_names.append(base_tn)
    else:
        dow_map = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
        for idx, t in enumerate(times[:10]):
            tn = base_tn if idx == 0 else f"{base_tn}_{idx}"
            args = [schtasks, "/Create", "/F", "/TN", tn, "/TR", tr_cmd]
            if cycle == "Hourly":
                args += ["/SC", "HOURLY", "/ST", f"00:{t[3:5]}"]
            elif cycle == "Weekly":
                d_idx = int(task.day) if str(task.day).isdigit() and 0 <= int(task.day) <= 6 else 0
                args += ["/SC", "WEEKLY", "/D", dow_map[d_idx], "/ST", t]
            elif cycle == "Monthly":
                day_num = str(task.day or "1")
                args += ["/SC", "MONTHLY", "/D", day_num, "/ST", t]
            else:
                args += ["/SC", "DAILY", "/ST", t]
            rc, out, err = _run_subprocess(args, timeout=15)
            if rc != 0:
                return False, tn, (err or out or "schtasks /Create failed").strip()
            created_names.append(tn)

    return True, ", ".join(created_names), f"Synced Windows Task Scheduler ({len(created_names)} trigger(s))"


def list_native_os_jobs() -> Dict[str, Any]:
    """Inspect real scheduled jobs from the host OS scheduler (crontab, launchd, or Windows Task Scheduler)."""
    host = get_host_os()
    jobs: List[Dict[str, Any]] = []
    raw_preview = ""
    warnings: List[str] = []

    if host in ("linux", "mac"):
        ok, content, err = _read_unix_crontab()
        if ok:
            raw_preview = content
            in_cp_block = False
            for idx, line in enumerate(content.splitlines(), start=1):
                stripped = line.strip()
                if stripped == CRONTAB_START_MARKER:
                    in_cp_block = True
                    continue
                if stripped == CRONTAB_END_MARKER:
                    in_cp_block = False
                    continue
                if not stripped or stripped.startswith("#") or "=" in stripped.split()[0]:
                    continue
                parts = stripped.split(None, 5)
                if stripped.startswith("@") and len(stripped.split(None, 1)) == 2:
                    sched, cmd = stripped.split(None, 1)
                elif len(parts) >= 6:
                    sched = " ".join(parts[:5])
                    cmd = parts[5]
                else:
                    continue
                jobs.append({
                    "id": f"crontab:{idx}",
                    "source": "crontab",
                    "name": f"crontab line {idx}",
                    "schedule": sched,
                    "command": cmd,
                    "user": get_current_user(),
                    "enabled": True,
                    "managed_by_crosspanel": in_cp_block or "crosspanel" in cmd.lower(),
                })
        elif err:
            warnings.append(f"crontab: {err}")

        # Linux /etc/crontab & /etc/cron.d read-only discovery
        if host == "linux":
            cron_files: List[Path] = [Path("/etc/crontab")]
            try:
                if Path("/etc/cron.d").is_dir():
                    cron_files.extend(sorted(Path("/etc/cron.d").glob("*")))
            except Exception:
                pass
            for cron_file in cron_files:
                try:
                    if not cron_file.is_file():
                        continue
                    text = cron_file.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                for idx, line in enumerate(text.splitlines(), start=1):
                    s = line.strip()
                    if not s or s.startswith("#") or "=" in s.split()[0]:
                        continue
                    parts = s.split(None, 6)
                    if len(parts) >= 7:
                        jobs.append({
                            "id": f"{cron_file.name}:{idx}",
                            "source": str(cron_file),
                            "name": f"{cron_file.name}:{idx}",
                            "schedule": " ".join(parts[:5]),
                            "user": parts[5],
                            "command": parts[6],
                            "enabled": True,
                            "managed_by_crosspanel": "crosspanel" in parts[6].lower(),
                        })

        # macOS LaunchAgents discovery
        if host == "mac":
            launch_dir = Path.home() / "Library" / "LaunchAgents"
            plist_files: List[Path] = []
            try:
                if launch_dir.is_dir():
                    plist_files = sorted(launch_dir.glob("*.plist"))[:100]
            except Exception as exc:
                warnings.append(f"launchd ({launch_dir}): {exc}")
            for plist_file in plist_files:
                    try:
                        with open(plist_file, "rb") as fp:
                            data = plistlib.load(fp)
                        if not isinstance(data, dict):
                            continue
                        label = str(data.get("Label") or plist_file.stem)
                        prog_args = data.get("ProgramArguments") or ([data.get("Program")] if data.get("Program") else [])
                        cmd = " ".join(str(x) for x in prog_args if x)
                        sched_desc = "On Load"
                        if "StartInterval" in data:
                            sec = int(data["StartInterval"])
                            sched_desc = f"Every {sec // 60}m" if sec >= 60 and sec % 60 == 0 else f"Every {sec}s"
                        elif "StartCalendarInterval" in data:
                            cal = data["StartCalendarInterval"]
                            items = cal if isinstance(cal, list) else [cal]
                            formatted = []
                            for it in items[:4]:
                                if isinstance(it, dict):
                                    hh = it.get("Hour", "*")
                                    mm = it.get("Minute", "*")
                                    formatted.append(f"{mm} {hh} {it.get('Day', '*')} {it.get('Month', '*')} {it.get('Weekday', '*')}")
                            sched_desc = "; ".join(formatted) or "Calendar"
                        jobs.append({
                            "id": f"launchd:{label}",
                            "source": "launchd",
                            "name": label,
                            "schedule": sched_desc,
                            "command": cmd or str(plist_file),
                            "user": get_current_user(),
                            "enabled": not bool(data.get("Disabled", False)),
                            "managed_by_crosspanel": label.startswith("com.crosspanel.cron."),
                            "file_path": str(plist_file),
                        })
                    except Exception:
                        continue

    else:  # Windows Task Scheduler
        schtasks = _find_bin(("schtasks.exe", "schtasks"))
        if schtasks:
            rc, out, err = _run_subprocess([schtasks, "/Query", "/FO", "CSV", "/V"], timeout=15)
            if rc == 0 and out:
                raw_preview = "\n".join(out.splitlines()[:80])
                reader = csv.DictReader(io.StringIO(out))
                for idx, row in enumerate(reader):
                    tname = (row.get("TaskName") or "").strip()
                    if not tname or tname.startswith("\\Microsoft\\Windows\\"):
                        continue
                    cmd = (row.get("Task To Run") or "").strip()
                    status = (row.get("Status") or "").strip()
                    sched = (row.get("Schedule Type") or row.get("Next Run Time") or "Scheduled").strip()
                    jobs.append({
                        "id": f"schtasks:{idx}:{tname}",
                        "source": "schtasks",
                        "name": tname,
                        "schedule": sched,
                        "command": cmd,
                        "user": (row.get("Run As User") or get_current_user()).strip(),
                        "enabled": status.lower() != "disabled",
                        "managed_by_crosspanel": tname.startswith("\\CrossPanel\\"),
                    })
                    if len(jobs) >= 120:
                        break
            elif err:
                warnings.append(f"schtasks: {err}")
        else:
            warnings.append("schtasks.exe not found on host.")

    return {
        "host_os": host,
        "count": len(jobs),
        "jobs": jobs,
        "raw_crontab": raw_preview,
        "warnings": warnings,
    }


# ==============================================================================
# CronService: Core Management, Execution, Sync & Background Scheduler
# ==============================================================================

class CronService:
    _scheduler_task: Optional[asyncio.Task] = None
    _scheduler_running: bool = False
    _scheduler_started_at: Optional[datetime.datetime] = None
    _scheduler_last_tick: Optional[datetime.datetime] = None
    _scheduler_tick_count: int = 0
    _last_fired_minute: Dict[int, str] = {}
    _running_task_ids: Set[int] = set()
    _scripts_seed_lock: Optional[asyncio.Lock] = None

    @classmethod
    def _get_seed_lock(cls) -> asyncio.Lock:
        if cls._scripts_seed_lock is None:
            cls._scripts_seed_lock = asyncio.Lock()
        return cls._scripts_seed_lock

    @classmethod
    def get_scheduler_status(cls) -> Dict[str, Any]:
        return {
            "running": cls._scheduler_running,
            "started_at": cls._scheduler_started_at.isoformat() + "Z" if cls._scheduler_started_at else None,
            "last_tick": cls._scheduler_last_tick.isoformat() + "Z" if cls._scheduler_last_tick else None,
            "tick_count": cls._scheduler_tick_count,
            "running_task_ids": sorted(cls._running_task_ids),
        }

    @classmethod
    def start_scheduler(cls) -> None:
        if cls._scheduler_task and not cls._scheduler_task.done():
            return
        cls._scheduler_running = True
        cls._scheduler_started_at = datetime.datetime.utcnow()
        cls._scheduler_task = asyncio.create_task(cls._scheduler_loop())

    @classmethod
    async def stop_scheduler(cls) -> None:
        cls._scheduler_running = False
        if cls._scheduler_task and not cls._scheduler_task.done():
            cls._scheduler_task.cancel()
            try:
                await cls._scheduler_task
            except asyncio.CancelledError:
                pass
        cls._scheduler_task = None

    @classmethod
    async def _scheduler_loop(cls) -> None:
        while cls._scheduler_running:
            try:
                await cls._scheduler_tick()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                append_panel_log("System", "cron/scheduler", f"Scheduler tick error: {exc}", "Error")
            await asyncio.sleep(15)

    @classmethod
    async def _scheduler_tick(cls) -> None:
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        cls._scheduler_last_tick = datetime.datetime.utcnow()
        cls._scheduler_tick_count += 1

        async with AsyncSessionLocal() as db:
            rows = (await db.execute(select(CronTask).where(CronTask.enabled == True))).scalars().all()
            due_ids: List[int] = []
            for task in rows:
                # Skip if synced and actively managed by native OS scheduler so it does not double-fire
                if task.sync_os and task.os_sync_status == "synced":
                    continue
                if task.id in cls._running_task_ids:
                    continue
                tz = _get_tz(task.timezone or "UTC")
                local_now = now_utc.astimezone(tz)
                minute_key = local_now.strftime("%Y-%m-%d %H:%M")
                if cls._last_fired_minute.get(task.id) == minute_key:
                    continue
                exprs = task_expressions(task)
                matched = False
                for expr in exprs:
                    try:
                        if matches_cron_expression(expr, local_now):
                            matched = True
                            break
                    except Exception:
                        continue
                if matched:
                    cls._last_fired_minute[task.id] = minute_key
                    due_ids.append(task.id)

        for tid in due_ids:
            asyncio.create_task(cls._run_scheduled_task_by_id(tid))

    @classmethod
    async def _run_scheduled_task_by_id(cls, task_id: int) -> None:
        async with AsyncSessionLocal() as db:
            task = (await db.execute(select(CronTask).where(CronTask.id == task_id))).scalar_one_or_none()
            if task and task.enabled:
                await cls.execute_task(db, task, trigger="scheduler")

    @classmethod
    async def ensure_default_scripts(cls, db: AsyncSession, sync_missing: bool = False) -> List[CronScript]:
        async with cls._get_seed_lock():
            rows = (await db.execute(select(CronScript).order_by(CronScript.id.asc()))).scalars().all()
            if not rows:
                for tpl in DEFAULT_SCRIPTS:
                    db.add(CronScript(**tpl, enabled=True))
                await db.commit()
                return (await db.execute(select(CronScript).order_by(CronScript.id.asc()))).scalars().all()

            # Deduplicate any identical built-in script names (e.g., from concurrent startup requests)
            seen: Set[str] = set()
            dup_ids: List[int] = []
            for r in rows:
                key = (r.name or "").strip().lower()
                if key in seen:
                    dup_ids.append(r.id)
                else:
                    seen.add(key)
            if dup_ids:
                await db.execute(delete(CronScript).where(CronScript.id.in_(dup_ids)))
                await db.commit()
                rows = [r for r in rows if r.id not in set(dup_ids)]

            # Top-up newly added built-in templates when requested OR if DB only had the older 6 defaults
            if sync_missing or len(rows) <= 6:
                existing_names = {r.name.strip().lower() for r in rows}
                added = 0
                for tpl in DEFAULT_SCRIPTS:
                    if tpl["name"].strip().lower() not in existing_names:
                        db.add(CronScript(**tpl, enabled=True))
                        existing_names.add(tpl["name"].strip().lower())
                        added += 1
                if added > 0:
                    await db.commit()
                    return (await db.execute(select(CronScript).order_by(CronScript.id.asc()))).scalars().all()
            return rows

    @classmethod
    async def get_chatops_settings(cls, db: AsyncSession) -> Dict[str, Any]:
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == CRON_CHATOPS_SETTINGS_KEY))
        row = res.scalar_one_or_none()
        merged = dict(DEFAULT_CHATOPS_SETTINGS)
        if row and row.value:
            try:
                parsed = json.loads(row.value)
                if isinstance(parsed, dict):
                    merged.update(parsed)
            except Exception:
                pass
        if merged.get("default_notify_on") not in NOTIFY_MODES:
            merged["default_notify_on"] = "failure"
        if not isinstance(merged.get("channels"), list):
            merged["channels"] = []
        return merged

    @classmethod
    async def save_chatops_settings(cls, db: AsyncSession, data: Dict[str, Any]) -> Dict[str, Any]:
        current = await cls.get_chatops_settings(db)
        current.update({
            "enabled": bool(data.get("enabled", current["enabled"])),
            "default_notify_on": data.get("default_notify_on", current["default_notify_on"])
            if data.get("default_notify_on") in NOTIFY_MODES
            else current["default_notify_on"],
            "channels": [str(c) for c in (data.get("channels") if isinstance(data.get("channels"), list) else current["channels"])],
            "include_output": bool(data.get("include_output", current["include_output"])),
            "output_max_chars": max(100, min(2000, int(data.get("output_max_chars", current["output_max_chars"])))),
            "notify_manual_runs": bool(data.get("notify_manual_runs", current["notify_manual_runs"])),
            "message_prefix": str(data.get("message_prefix", current["message_prefix"]) or "[CrossPanel Cron]")[:80],
        })
        payload = json.dumps(current)
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == CRON_CHATOPS_SETTINGS_KEY))
        row = res.scalar_one_or_none()
        if row:
            row.value = payload
        else:
            db.add(SystemSetting(key=CRON_CHATOPS_SETTINGS_KEY, value=payload, description="CrossPanel Cron ChatOps notification settings"))
        await db.commit()
        return current

    @classmethod
    async def get_chatops_state(cls, db: AsyncSession) -> Dict[str, Any]:
        from app.services.ai_service import AiChatOpsService
        cfg = await cls.get_chatops_settings(db)
        channels = await AiChatOpsService.list_channels(db, mask=True)
        return {
            "settings": cfg,
            "channels": [
                {
                    "id": c.get("id"),
                    "name": c.get("name"),
                    "display_name": c.get("display_name") or c.get("name"),
                    "enabled": bool(c.get("enabled")),
                    "configured": bool(c.get("configured")),
                    "last_status": c.get("last_status") or "untested",
                    "last_message": c.get("last_message") or "",
                }
                for c in channels
            ],
        }

    @classmethod
    async def send_test_chatops(cls, db: AsyncSession, channel_ids: Optional[List[str]] = None, message: str = "") -> Dict[str, Any]:
        from app.services.ai_service import AiChatOpsService
        cfg = await cls.get_chatops_settings(db)
        prefix = cfg.get("message_prefix") or "[CrossPanel Cron]"
        host = get_host_os()
        text = message.strip() or (
            f"✅ {prefix} Test Notification\n"
            f"Host: {platform.node()} ({host})\n"
            f"Time: {datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
            f"ChatOps cron alerting is connected and working."
        )
        targets = [str(c) for c in (channel_ids or cfg.get("channels") or []) if c]
        return await AiChatOpsService.broadcast(db, text, channel_ids=targets or None)

    @classmethod
    async def dispatch_task_chatops(cls, db: AsyncSession, task: CronTask, log_entry: CronExecutionLog) -> Dict[str, Any]:
        from app.services.ai_service import AiChatOpsService
        cfg = await cls.get_chatops_settings(db)
        status_up = (log_entry.status or "SUCCESS").upper()
        is_failure = status_up in ("FAILED", "TIMEOUT")

        task_enabled = bool(task.notify_chatops)
        task_mode = (task.notify_on or "failure").strip().lower()
        global_enabled = bool(cfg.get("enabled"))
        global_mode = (cfg.get("default_notify_on") or "failure").strip().lower()

        if task_enabled:
            effective_mode = task_mode
        elif global_enabled and task_mode != "never":
            if log_entry.trigger == "manual" and not cfg.get("notify_manual_runs", True):
                return {"sent": False, "message": "Skipped manual run (global setting)"}
            effective_mode = global_mode
        else:
            return {"sent": False, "message": ""}

        should_send = (
            effective_mode == "always"
            or (effective_mode == "failure" and is_failure)
            or (effective_mode == "success" and not is_failure)
        )
        if not should_send:
            return {"sent": False, "message": ""}

        try:
            task_channels = json.loads(task.notify_channels_json or "[]")
            if not isinstance(task_channels, list):
                task_channels = []
        except Exception:
            task_channels = []

        target_channels = [str(c) for c in (task_channels or cfg.get("channels") or []) if c]
        icon = "❌" if is_failure else "✅"
        prefix = cfg.get("message_prefix") or "[CrossPanel Cron]"
        lines = [
            f"{icon} {prefix} {task.name} — {status_up}",
            f"Host: {platform.node()} ({log_entry.os_platform or get_host_os()}) · Type: {task.task_type or 'Shell Script'} · Trigger: {log_entry.trigger}",
            f"Schedule: {task.cron_expression or task.schedule} ({task.timezone or 'UTC'}) · Exit: {log_entry.exit_code} · Duration: {log_entry.duration_ms}ms",
        ]
        if cfg.get("include_output", True) and log_entry.output:
            cap = max(100, min(2000, int(cfg.get("output_max_chars", 600))))
            snippet = log_entry.output.strip()[-cap:]
            lines.append(f"Output:\n{snippet}")

        res = await AiChatOpsService.broadcast(db, "\n".join(lines), channel_ids=target_channels or None)
        log_entry.chatops_sent = bool(res.get("success"))
        log_entry.chatops_result = str(res.get("message") or "")[:250]
        await db.commit()
        return {"sent": bool(res.get("success")), "message": res.get("message", ""), "results": res.get("results", [])}

    @classmethod
    async def get_overview(cls, db: AsyncSession) -> Dict[str, Any]:
        tasks = (await db.execute(select(CronTask).order_by(CronTask.id.desc()))).scalars().all()
        scripts = await cls.ensure_default_scripts(db)
        logs = (await db.execute(select(CronExecutionLog).order_by(desc(CronExecutionLog.id)).limit(80))).scalars().all()
        os_info = await asyncio.to_thread(detect_os_scheduler_info)
        chatops = await cls.get_chatops_state(db)
        storage_rows = (
            await db.execute(
                select(CloudConnection)
                .where(CloudConnection.provider.in_(STORAGE_PROVIDER_IDS))
                .order_by(CloudConnection.id.desc())
            )
        ).scalars().all()
        storage_destinations = [
            {
                "id": r.id,
                "name": r.name,
                "provider": r.provider,
                "base_url": r.base_url,
                "region": r.region or "",
                "status": r.status or "pending",
                "last_message": r.last_message or "",
            }
            for r in storage_rows
        ]

        serialized_tasks = [serialize_task(t) for t in tasks]
        enabled_count = sum(1 for t in tasks if t.enabled)
        synced_count = sum(1 for t in tasks if t.sync_os and t.os_sync_status == "synced")
        failed_count = sum(1 for t in tasks if (t.last_status or "").upper() in ("FAILED", "TIMEOUT"))

        return {
            "os_info": os_info,
            "chatops": chatops,
            "storage_destinations": storage_destinations,
            "stats": {
                "total": len(tasks),
                "enabled": enabled_count,
                "paused": len(tasks) - enabled_count,
                "os_synced": synced_count,
                "failed": failed_count,
                "total_runs": sum(int(t.run_count or 0) for t in tasks),
            },
            "tasks": serialized_tasks,
            "scripts": [serialize_script(s) for s in scripts if is_os_compatible(s.os_compat or "all")],
            "logs": [serialize_log(l) for l in logs],
        }

    @classmethod
    async def sync_task_to_os(cls, db: AsyncSession, task: CronTask) -> Dict[str, Any]:
        host = get_host_os()
        if not task.sync_os:
            # Ensure cleaned up from OS scheduler if previously synced
            if host == "mac" and task.os_sync_backend == "launchd":
                await asyncio.to_thread(_sync_macos_launchd_task, task)
            elif host == "windows" and task.os_sync_backend == "schtasks":
                await asyncio.to_thread(_sync_windows_schtasks_task, task)
            elif host in ("linux", "mac") and task.os_sync_backend == "crontab":
                await cls.sync_all_crontab_tasks(db)
            task.os_sync_backend = ""
            task.os_sync_ref = ""
            task.os_sync_status = "panel_only"
            task.os_sync_error = ""
            await db.commit()
            return {"success": True, "backend": "panel_only", "message": "Managed by CrossPanel built-in scheduler."}

        if host == "mac" and _find_bin(("launchctl",)):
            ok, ref, msg = await asyncio.to_thread(_sync_macos_launchd_task, task)
            task.os_sync_backend = "launchd"
            task.os_sync_ref = ref
            task.os_sync_status = "synced" if (ok and task.enabled) else ("panel_only" if ok else "error")
            task.os_sync_error = "" if ok else msg
            await db.commit()
            return {"success": ok, "backend": "launchd", "ref": ref, "message": msg}

        if host == "windows":
            ok, ref, msg = await asyncio.to_thread(_sync_windows_schtasks_task, task)
            task.os_sync_backend = "schtasks"
            task.os_sync_ref = ref
            task.os_sync_status = "synced" if (ok and task.enabled) else ("panel_only" if ok else "error")
            task.os_sync_error = "" if ok else msg
            await db.commit()
            return {"success": ok, "backend": "schtasks", "ref": ref, "message": msg}

        # Linux (or macOS without launchctl): sync managed crontab block
        res = await cls.sync_all_crontab_tasks(db)
        await db.refresh(task)
        return res

    @classmethod
    async def sync_all_crontab_tasks(cls, db: AsyncSession) -> Dict[str, Any]:
        tasks = (await db.execute(select(CronTask).order_by(CronTask.id.asc()))).scalars().all()
        synced_tasks = [t for t in tasks if t.sync_os and t.enabled]

        ok_read, existing, err_read = await asyncio.to_thread(_read_unix_crontab)
        if not ok_read:
            for t in synced_tasks:
                t.os_sync_backend = "crontab"
                t.os_sync_status = "error"
                t.os_sync_error = err_read
            await db.commit()
            return {"success": False, "backend": "crontab", "message": err_read}

        base = _strip_crosspanel_crontab_block(existing)
        managed_lines: List[str] = []
        if synced_tasks:
            managed_lines.append(CRONTAB_START_MARKER)
            for t in synced_tasks:
                wrapper_path, _ = _write_task_script_file(t, for_native_wrapper=True)
                tz_prefix = f"TZ={t.timezone} " if (t.timezone and t.timezone != "UTC") else ""
                for expr in task_expressions(t):
                    managed_lines.append(f"# CrossPanel Task #{t.id}: {t.name}")
                    managed_lines.append(f'{expr} {tz_prefix}/bin/sh "{wrapper_path}"')
            managed_lines.append(CRONTAB_END_MARKER)

        parts = [p for p in (base, "\n".join(managed_lines)) if p.strip()]
        final_crontab = ("\n\n".join(parts) + "\n") if parts else ""
        ok_write, msg = await asyncio.to_thread(_write_unix_crontab, final_crontab)

        for t in tasks:
            if t.sync_os and t.enabled:
                t.os_sync_backend = "crontab"
                t.os_sync_ref = f"crontab:task_{t.id}"
                t.os_sync_status = "synced" if ok_write else "error"
                t.os_sync_error = "" if ok_write else msg
            elif t.os_sync_backend == "crontab":
                t.os_sync_status = "panel_only"
                t.os_sync_error = ""
        await db.commit()
        return {"success": ok_write, "backend": "crontab", "synced_count": len(synced_tasks), "message": msg}

    @classmethod
    async def sync_all_os_tasks(cls, db: AsyncSession) -> Dict[str, Any]:
        host = get_host_os()
        tasks = (await db.execute(select(CronTask).order_by(CronTask.id.asc()))).scalars().all()
        if host == "linux":
            return await cls.sync_all_crontab_tasks(db)

        synced = 0
        errors: List[str] = []
        for t in tasks:
            if t.sync_os or t.os_sync_backend:
                r = await cls.sync_task_to_os(db, t)
                if r.get("success"):
                    if t.sync_os and t.enabled:
                        synced += 1
                else:
                    errors.append(f"{t.name}: {r.get('message')}")
        return {
            "success": len(errors) == 0,
            "backend": "launchd" if host == "mac" else "schtasks",
            "synced_count": synced,
            "message": f"Synced {synced} task(s) to OS scheduler." if not errors else "; ".join(errors),
        }

    @classmethod
    async def execute_task(cls, db: AsyncSession, task: CronTask, trigger: str = "manual") -> Dict[str, Any]:
        if task.id in cls._running_task_ids:
            return {"success": False, "message": f"Task '{task.name}' is already running."}

        task_type = (task.task_type or "Shell Script").strip()
        if task_type in ("Shell Script", "Custom Cron"):
            blocked = check_prohibited_command(task.command or "")
            if blocked:
                raise ValueError(f"Remove the prohibited command: {blocked}.")

        cls._running_task_ids.add(task.id)
        started_at = datetime.datetime.utcnow()
        t0 = time.perf_counter()
        host = get_host_os()
        shell_used = task.shell or "auto"
        command_preview = (task.command or task.target_url or task.target_path or task.name)[:500]

        log_entry = CronExecutionLog(
            task_id=task.id,
            task_name=task.name,
            trigger=trigger,
            status="RUNNING",
            os_platform=host,
            shell_used=shell_used,
            command_preview=command_preview,
            started_at=started_at,
        )
        db.add(log_entry)
        task.last_status = "RUNNING"
        await db.commit()
        await db.refresh(log_entry)

        exit_code = 0
        status = "SUCCESS"
        output_text = ""
        retries = max(0, min(5, int(task.max_retries or 0)))
        timeout_sec = max(5, min(3600, int(task.timeout_seconds or 300)))

        try:
            for attempt in range(retries + 1):
                if attempt > 0:
                    output_text += f"\n--- Retry attempt {attempt}/{retries} ---\n"

                if task_type == "URL Request":
                    exit_code, out, shell_used = await cls._exec_url_request(task, timeout_sec)
                elif task_type == "Backup Directory":
                    exit_code, out, shell_used = await cls._exec_backup_directory_async(db, task)
                elif task_type == "Backup Database":
                    exit_code, out, shell_used = await cls._exec_backup_database(db, task)
                elif task_type == "Log Cleanup":
                    exit_code, out, shell_used = await asyncio.to_thread(cls._exec_log_cleanup, task)
                else:
                    exit_code, out, shell_used = await cls._exec_shell_script(task, timeout_sec)

                output_text += out
                if exit_code == 0:
                    status = "SUCCESS"
                    break
                status = "TIMEOUT" if exit_code == 124 else "FAILED"
        except Exception as exc:
            exit_code = 1
            status = "FAILED"
            output_text += f"\nExecution error: {exc}"
        finally:
            cls._running_task_ids.discard(task.id)

        duration_ms = int((time.perf_counter() - t0) * 1000)
        finished_at = datetime.datetime.utcnow()
        trimmed_output = (output_text.strip() or "(No output)")[-65536:]

        # Persist to task log file as well
        try:
            _ensure_dirs()
            log_file = CRON_LOGS_DIR / f"task_{task.id}.log"
            with open(log_file, "a", encoding="utf-8") as fp:
                fp.write(f"[{finished_at.isoformat()}Z] [{trigger.upper()}] [{status}] exit={exit_code} duration={duration_ms}ms\n{trimmed_output}\n\n")
        except Exception:
            pass

        log_entry.status = status
        log_entry.exit_code = exit_code
        log_entry.duration_ms = duration_ms
        log_entry.shell_used = shell_used
        log_entry.output = trimmed_output
        log_entry.finished_at = finished_at

        task.last_run = finished_at
        task.last_status = status
        task.last_output = trimmed_output[:8000]
        task.last_duration_ms = duration_ms
        task.last_exit_code = exit_code
        task.run_count = int(task.run_count or 0) + 1
        task.next_run = compute_next_run_utc(task_expressions(task), task.timezone or "UTC") if task.enabled else None
        await db.commit()
        await db.refresh(task)
        await db.refresh(log_entry)

        append_panel_log(
            "System",
            "cron",
            f"Cron '{task.name}' ({trigger}) finished with {status} (exit={exit_code}, {duration_ms}ms)",
            "Info" if status == "SUCCESS" else "Error",
        )

        chatops_dispatch: Dict[str, Any] = {"sent": False, "message": ""}
        try:
            chatops_dispatch = await cls.dispatch_task_chatops(db, task, log_entry)
            await db.refresh(log_entry)
        except Exception as exc:
            chatops_dispatch = {"sent": False, "message": f"ChatOps notify error: {exc}"}

        return {
            "success": status == "SUCCESS",
            "task": serialize_task(task),
            "log": serialize_log(log_entry),
            "chatops": chatops_dispatch,
        }

    @classmethod
    async def test_run_draft(
        cls,
        db: AsyncSession,
        data: Dict[str, Any],
        dry_run: bool = False,
        send_chatops: bool = False,
        trigger: str = "test_run",
    ) -> Dict[str, Any]:
        """Execute or dry-run an unsaved cron task or script template across Linux, macOS, and Windows."""
        import uuid

        task_type = str(data.get("type") or "Shell Script").strip()
        name = str(data.get("name") or "Test Execution").strip() or "Test Execution"
        command = str(data.get("script") or data.get("command") or "").strip()
        shell = str(data.get("shell") or "auto").strip().lower()
        working_dir = str(data.get("working_dir") or "").strip()
        timezone = str(data.get("timezone") or "UTC").strip() or "UTC"
        exec_user = str(data.get("user") or "").strip() or get_current_user()
        timeout_sec = max(5, min(300, int(data.get("timeout_seconds") or 60)))
        target_url = str(data.get("target_url") or "").strip()
        http_method = str(data.get("http_method") or "GET").strip().upper()
        http_headers = data.get("http_headers") if isinstance(data.get("http_headers"), dict) else {}
        http_body = str(data.get("http_body") or "")
        target_path = str(data.get("target_path") or "").strip()
        backup_dest = str(data.get("backup_dest") or "").strip()
        retention_count = max(1, int(data.get("retention_count") or 7))
        notify_channels = [str(c).strip() for c in (data.get("notify_channels") or []) if str(c).strip()]

        if task_type in ("Shell Script", "Custom Cron"):
            if not command:
                raise ValueError("Script content is required for test execution.")
            blocked = check_prohibited_command(command)
            if blocked:
                raise ValueError(f"Remove the prohibited command: {blocked}.")

        started_at = datetime.datetime.utcnow()
        t0 = time.perf_counter()
        host = get_host_os()
        temp_id = int(uuid.uuid4().hex[:8], 16) % 9000000 + 1000000

        # Ephemeral in-memory CronTask instance (never added to DB)
        temp_task = CronTask(
            id=temp_id,
            name=name,
            task_type=task_type,
            cycle=str(data.get("cycle") or "Daily"),
            schedule=str(data.get("cron_expression") or "manual-test"),
            cron_expression=str(data.get("cron_expression") or "manual-test"),
            command=command,
            shell=shell,
            working_dir=working_dir,
            exec_user=exec_user,
            timezone=timezone,
            timeout_seconds=timeout_sec,
            target_url=target_url,
            http_method=http_method,
            http_headers_json=json.dumps(http_headers),
            http_body=http_body,
            target_path=target_path,
            backup_dest=backup_dest,
            backup_storage_id=int(data["backup_storage_id"]) if data.get("backup_storage_id") else None,
            backup_remote_path=str(data.get("backup_remote_path") or "").strip(),
            retention_count=retention_count,
            notify_chatops=send_chatops,
            notify_on="always" if send_chatops else "never",
            notify_channels_json=json.dumps(notify_channels),
        )

        exit_code = 0
        status = "SUCCESS"
        output_text = ""
        shell_used = shell
        effective_trigger = "dry_run" if dry_run else trigger

        try:
            if dry_run:
                checks: List[str] = [
                    f"[DRY RUN] Task: {name} ({task_type})",
                    f"Host OS: {host} ({platform.platform()}) · User: {get_current_user()}",
                ]
                if working_dir:
                    if os.path.isdir(working_dir):
                        checks.append(f"Working directory: OK ({working_dir})")
                    else:
                        checks.append(f"Working directory: MISSING ({working_dir})")
                        exit_code = 1

                if task_type in ("Shell Script", "Custom Cron"):
                    script_path, _ = _write_task_script_file(temp_task, for_native_wrapper=False)
                    cmd, shell_used = _resolve_shell_command(shell, script_path)
                    checks.append(f"Resolved interpreter: {shell_used} -> {cmd[0]}")
                    checks.append("Prohibited command check: PASSED")

                    # Run non-destructive syntax check when supported
                    if shell_used == "python":
                        try:
                            compile(command, "<cron-test>", "exec")
                            checks.append("Python syntax check: PASSED")
                        except SyntaxError as syn_err:
                            checks.append(f"Python syntax error (line {syn_err.lineno}): {syn_err.msg}")
                            exit_code = 1
                    elif shell_used in ("bash", "sh", "zsh") and host != "windows":
                        rc_syn, out_syn, err_syn = await asyncio.to_thread(_run_subprocess, [cmd[0], "-n", str(script_path)], None, 10)
                        if rc_syn == 0:
                            checks.append(f"{shell_used} syntax check (-n): PASSED")
                        else:
                            checks.append(f"{shell_used} syntax error:\n{(err_syn or out_syn).strip()}")
                            exit_code = 1
                    else:
                        checks.append(f"Script file prepared ({script_path.name}); ready for execution on {host}.")
                elif task_type == "URL Request":
                    shell_used = "http"
                    url = target_url or command
                    if re.match(r"^https?://.+", url, re.IGNORECASE):
                        checks.append(f"URL check: VALID ({http_method} {url})")
                    else:
                        checks.append(f"URL check: INVALID ({url})")
                        exit_code = 1
                elif task_type == "Backup Directory":
                    shell_used = "python-archive"
                    src = Path((target_path or command).strip()).expanduser()
                    if src.exists():
                        checks.append(f"Backup source: EXISTS ({src}) -> retention keep {retention_count}")
                    else:
                        checks.append(f"Backup source: NOT FOUND ({src})")
                        exit_code = 1
                elif task_type == "Backup Database":
                    shell_used = "sqlite3"
                    db_target = target_path or command or "crosspanel"
                    checks.append(f"Database backup target: {db_target} -> retention keep {retention_count}")
                elif task_type == "Log Cleanup":
                    shell_used = "python-cleanup"
                    raw_p = (target_path or command or "./data/logs").strip()
                    p = Path(raw_p).expanduser().resolve()
                    if p.is_dir():
                        checks.append(f"Log directory: EXISTS ({p}) -> would prune files older than {retention_count} day(s)")
                    else:
                        checks.append(f"Log directory: NOT FOUND ({p})")
                        exit_code = 1

                output_text = "\n".join(checks)
                status = "SUCCESS" if exit_code == 0 else "FAILED"
            else:
                if task_type == "URL Request":
                    exit_code, output_text, shell_used = await cls._exec_url_request(temp_task, timeout_sec)
                elif task_type == "Backup Directory":
                    exit_code, output_text, shell_used = await cls._exec_backup_directory_async(db, temp_task)
                elif task_type == "Backup Database":
                    exit_code, output_text, shell_used = await cls._exec_backup_database(db, temp_task)
                elif task_type == "Log Cleanup":
                    exit_code, output_text, shell_used = await asyncio.to_thread(cls._exec_log_cleanup, temp_task)
                else:
                    exit_code, output_text, shell_used = await cls._exec_shell_script(temp_task, timeout_sec)
                status = "SUCCESS" if exit_code == 0 else ("TIMEOUT" if exit_code == 124 else "FAILED")
        except Exception as exc:
            exit_code = 1
            status = "FAILED"
            output_text = f"Test execution error: {exc}"
        finally:
            # Clean up ephemeral script files
            for ext in (".sh", ".ps1", ".bat", ".py"):
                for prefix in (f"task_{temp_id}", f"wrapper_{temp_id}"):
                    p = CRON_SCRIPTS_DIR / f"{prefix}{ext}"
                    if p.exists():
                        try:
                            p.unlink()
                        except Exception:
                            pass

        duration_ms = int((time.perf_counter() - t0) * 1000)
        finished_at = datetime.datetime.utcnow()
        trimmed_output = (output_text.strip() or "(No output)")[-65536:]

        log_entry = CronExecutionLog(
            task_id=0,
            task_name=f"[Test] {name}",
            trigger=effective_trigger,
            status=status,
            exit_code=exit_code,
            duration_ms=duration_ms,
            os_platform=host,
            shell_used=shell_used,
            command_preview=(command or target_url or target_path or name)[:500],
            output=trimmed_output,
            started_at=started_at,
            finished_at=finished_at,
        )
        db.add(log_entry)
        await db.commit()
        await db.refresh(log_entry)

        chatops_dispatch: Dict[str, Any] = {"sent": False, "message": ""}
        if send_chatops:
            try:
                chatops_dispatch = await cls.dispatch_task_chatops(db, temp_task, log_entry)
                await db.refresh(log_entry)
            except Exception as exc:
                chatops_dispatch = {"sent": False, "message": f"ChatOps notify error: {exc}"}

        append_panel_log(
            "System",
            "cron/test",
            f"Cron test '{name}' ({effective_trigger}) finished with {status} (exit={exit_code}, {duration_ms}ms)",
            "Info" if status == "SUCCESS" else "Warning",
        )

        return {
            "success": status == "SUCCESS",
            "dry_run": dry_run,
            "log": serialize_log(log_entry),
            "chatops": chatops_dispatch,
        }

    @classmethod
    async def _exec_shell_script(cls, task: CronTask, timeout_sec: int) -> Tuple[int, str, str]:
        script_path, _ = _write_task_script_file(task, for_native_wrapper=False)
        cmd, used_shell = _resolve_shell_command(task.shell or "auto", script_path)

        host = get_host_os()
        req_user = (task.exec_user or "").strip()
        cur_user = get_current_user()
        note_prefix = ""

        if host != "windows" and req_user and req_user != cur_user:
            if is_privileged_user():
                su_bin = _find_bin(("su",))
                if su_bin:
                    quoted = " ".join(f'"{c}"' for c in cmd)
                    cmd = [su_bin, "-s", "/bin/sh", req_user, "-c", quoted]
            else:
                note_prefix = f"[Note: running as '{cur_user}' instead of '{req_user}' because panel is not root]\n"

        cwd = (task.working_dir or "").strip() or None
        if cwd and not os.path.isdir(cwd):
            return 1, f"Working directory does not exist: {cwd}", used_shell

        env = os.environ.copy()
        if task.timezone:
            env["TZ"] = task.timezone

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=cwd,
                env=env,
            )
            try:
                raw_out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return 124, note_prefix + f"Task timed out after {timeout_sec} seconds.", used_shell
            decoded = (raw_out or b"").decode("utf-8", errors="replace")
            return int(proc.returncode or 0), note_prefix + decoded, used_shell
        except Exception as exc:
            return 1, note_prefix + f"Failed to start process ({' '.join(cmd)}): {exc}", used_shell

    @classmethod
    async def _exec_url_request(cls, task: CronTask, timeout_sec: int) -> Tuple[int, str, str]:
        url = (task.target_url or task.command or "").strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            return 1, f"Invalid target URL '{url}'. Must start with http:// or https://", "http"

        method = (task.http_method or "GET").strip().upper()
        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
            method = "GET"

        headers: Dict[str, str] = {"User-Agent": f"CrossPanel-Cron/{settings.VERSION}"}
        try:
            parsed_h = json.loads(task.http_headers_json or "{}")
            if isinstance(parsed_h, dict):
                for k, v in parsed_h.items():
                    headers[str(k)] = str(v)
        except Exception:
            pass

        body = task.http_body or None
        try:
            async with httpx.AsyncClient(timeout=min(timeout_sec, 120), follow_redirects=True) as client:
                resp = await client.request(method, url, headers=headers, content=body.encode("utf-8") if body else None)
            snippet = resp.text[:4000]
            summary = f"{method} {url}\nHTTP {resp.status_code} ({len(resp.content)} bytes)\n\n{snippet}"
            return (0 if resp.status_code < 400 else 1), summary, "http"
        except Exception as exc:
            return 1, f"HTTP request failed for {method} {url}: {exc}", "http"

    @classmethod
    async def _maybe_upload_to_cloud_storage(cls, db: AsyncSession, task: CronTask, filepath: Path) -> Tuple[bool, str]:
        if not task.backup_storage_id:
            return True, ""
        conn = await db.get(CloudConnection, int(task.backup_storage_id))
        if not conn or not is_storage_provider(conn.provider):
            return False, f"Configured remote storage connection #{task.backup_storage_id} was not found."
        res = await CloudStorageService.upload_file(conn, filepath, remote_subpath=task.backup_remote_path or "")
        if res.get("success"):
            return True, f"Cloud upload OK ({conn.name}): {res.get('message', res.get('remote_path', ''))}"
        return False, f"Cloud upload FAILED ({conn.name}): {res.get('message', 'Unknown error')}"

    @classmethod
    async def _exec_backup_directory_async(cls, db: AsyncSession, task: CronTask) -> Tuple[int, str, str]:
        code, msg, shell_used, archive_path = await asyncio.to_thread(cls._exec_backup_directory_with_path, task)
        if code == 0 and archive_path and archive_path.is_file():
            await cls._register_db_backup(db, archive_path, "archive", Path(task.target_path or task.name).name or "directory", task.name)
            ok_up, up_msg = await cls._maybe_upload_to_cloud_storage(db, task, archive_path)
            if up_msg:
                msg = f"{msg}\n{up_msg}"
            if not ok_up:
                return 1, msg, shell_used
        return code, msg, shell_used

    @classmethod
    def _exec_backup_directory_with_path(cls, task: CronTask) -> Tuple[int, str, str, Optional[Path]]:
        _ensure_dirs()
        src = Path((task.target_path or task.command or "").strip()).expanduser()
        if not src.exists():
            return 1, f"Source path does not exist: {src}", "python-archive", None

        dest_dir = Path((task.backup_dest or "").strip()).expanduser() if (task.backup_dest or "").strip() else CRON_BACKUPS_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", task.name.strip()) or f"task_{task.id}"

        host = get_host_os()
        if host == "windows":
            archive_path = dest_dir / f"{safe_name}_{stamp}.zip"
            with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                if src.is_file():
                    zf.write(src, arcname=src.name)
                else:
                    for root, _, files in os.walk(src):
                        for fn in files:
                            full = Path(root) / fn
                            zf.write(full, arcname=str(full.relative_to(src.parent)))
            pattern = f"{safe_name}_*.zip"
        else:
            archive_path = dest_dir / f"{safe_name}_{stamp}.tar.gz"
            with tarfile.open(archive_path, "w:gz") as tf:
                tf.add(src, arcname=src.name)
            pattern = f"{safe_name}_*.tar.gz"

        # Prune old archives beyond retention_count
        keep = max(1, int(task.retention_count or 7))
        existing = sorted(dest_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        pruned = 0
        for old in existing[keep:]:
            try:
                old.unlink()
                pruned += 1
            except Exception:
                pass

        size_kb = round(archive_path.stat().st_size / 1024, 2)
        return 0, f"Created backup archive: {archive_path} ({size_kb} KB)\nRetention: keeping {keep}, pruned {pruned} old archive(s).", "python-archive", archive_path

    @classmethod
    def _exec_backup_directory(cls, task: CronTask) -> Tuple[int, str, str]:
        code, msg, shell_used, _ = cls._exec_backup_directory_with_path(task)
        return code, msg, shell_used

    @classmethod
    async def _register_db_backup(cls, db: AsyncSession, filepath: Path, db_type: str, db_name: str, task_name: str) -> None:
        try:
            if not filepath.is_file():
                return
            # Mirror into projects/backups if saved elsewhere so /api/databases/backups/{filename}/download finds it
            proj_bks = Path(settings.PROJECTS_DIR) / "backups"
            proj_bks.mkdir(parents=True, exist_ok=True)
            mirror_path = proj_bks / filepath.name
            if filepath.resolve() != mirror_path.resolve():
                shutil.copy2(filepath, mirror_path)
            existing = (await db.execute(select(DatabaseBackup).where(DatabaseBackup.filename == filepath.name))).scalar_one_or_none()
            if not existing:
                db.add(DatabaseBackup(
                    filename=filepath.name,
                    database_type=db_type,
                    database_name=db_name,
                    file_size=filepath.stat().st_size,
                    file_path=str(mirror_path),
                    notes=f"Scheduled by Cron: {task_name}",
                ))
                await db.commit()
        except Exception:
            pass

    @classmethod
    async def _exec_backup_database(cls, db: AsyncSession, task: CronTask) -> Tuple[int, str, str]:
        _ensure_dirs()
        target_name = (task.target_path or task.command or "crosspanel").strip()
        dest_dir = Path((task.backup_dest or "").strip()).expanduser() if (task.backup_dest or "").strip() else CRON_BACKUPS_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", target_name) or "crosspanel"

        # Check if it matches a ManagedDatabase (PostgreSQL / MariaDB)
        managed = (await db.execute(select(ManagedDatabase).where(ManagedDatabase.name == target_name))).scalar_one_or_none()
        if managed and managed.engine in ("PostgreSQL", "MariaDB"):
            out_sql = dest_dir / f"db_{safe_name}_{stamp}.sql"
            if managed.engine == "PostgreSQL":
                pg_dump = _find_bin(("pg_dump",))
                if not pg_dump:
                    return 1, "pg_dump binary not found on host.", "pg_dump"
                env = os.environ.copy()
                if managed.db_password:
                    env["PGPASSWORD"] = managed.db_password
                proc = await asyncio.create_subprocess_exec(
                    pg_dump, "-h", managed.host or "127.0.0.1", "-p", str(managed.port or 5432),
                    "-U", managed.user or "postgres", "-f", str(out_sql), managed.name,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env,
                )
                out_b, _ = await proc.communicate()
                if proc.returncode != 0:
                    return int(proc.returncode or 1), out_b.decode("utf-8", "replace"), "pg_dump"
                await cls._register_db_backup(db, out_sql, "postgres", managed.name, task.name)
                msg = f"PostgreSQL backup written to {out_sql} ({round(out_sql.stat().st_size / 1024, 2)} KB)"
                ok_up, up_msg = await cls._maybe_upload_to_cloud_storage(db, task, out_sql)
                if up_msg:
                    msg = f"{msg}\n{up_msg}"
                return (0 if ok_up else 1), msg, "pg_dump"

            if managed.engine == "MariaDB":
                mysqldump = _find_bin(("mysqldump", "mariadb-dump"))
                if not mysqldump:
                    return 1, "mysqldump / mariadb-dump binary not found on host.", "mysqldump"
                args = [mysqldump, "-h", managed.host or "127.0.0.1", "-P", str(managed.port or 3306), "-u", managed.user or "root"]
                if managed.db_password:
                    args.append(f"-p{managed.db_password}")
                args.append(managed.name)
                proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                out_b, err_b = await proc.communicate()
                if proc.returncode != 0:
                    return int(proc.returncode or 1), err_b.decode("utf-8", "replace"), "mysqldump"
                out_sql.write_bytes(out_b)
                await cls._register_db_backup(db, out_sql, "mariadb", managed.name, task.name)
                msg = f"MariaDB backup written to {out_sql} ({round(out_sql.stat().st_size / 1024, 2)} KB)"
                ok_up, up_msg = await cls._maybe_upload_to_cloud_storage(db, task, out_sql)
                if up_msg:
                    msg = f"{msg}\n{up_msg}"
                return (0 if ok_up else 1), msg, "mysqldump"

        # Default: safe online SQLite backup of CrossPanel DB (or provided .db path)
        src_db = Path(target_name).expanduser() if target_name.endswith(".db") and Path(target_name).expanduser().is_file() else (_DATA_DIR / "crosspanel.db")
        if not src_db.is_file():
            return 1, f"SQLite database file not found: {src_db}", "sqlite3"

        dest_file = dest_dir / f"db_{safe_name}_{stamp}.sqlite3"

        def _do_sqlite_backup() -> Tuple[int, str]:
            src_conn = sqlite3.connect(str(src_db))
            dst_conn = sqlite3.connect(str(dest_file))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
            keep = max(1, int(task.retention_count or 7))
            existing = sorted(dest_dir.glob(f"db_{safe_name}_*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
            pruned = 0
            for old in existing[keep:]:
                try:
                    old.unlink()
                    pruned += 1
                except Exception:
                    pass
            size_kb = round(dest_file.stat().st_size / 1024, 2)
            return 0, f"SQLite backup complete: {dest_file} ({size_kb} KB)\nSource: {src_db}\nRetention: keeping {keep}, pruned {pruned} old backup(s)."

        code, msg = await asyncio.to_thread(_do_sqlite_backup)
        if code == 0:
            await cls._register_db_backup(db, dest_file, "sqlite", safe_name, task.name)
            ok_up, up_msg = await cls._maybe_upload_to_cloud_storage(db, task, dest_file)
            if up_msg:
                msg = f"{msg}\n{up_msg}"
            if not ok_up:
                code = 1
        return code, msg, "sqlite3"

    @classmethod
    def _exec_log_cleanup(cls, task: CronTask) -> Tuple[int, str, str]:
        raw_path = (task.target_path or task.command or "").strip()
        target = Path(raw_path).expanduser().resolve() if raw_path else (_DATA_DIR / "logs").resolve()

        # Safety guard against root directory wipe
        if str(target) in ("/", "\\") or len(target.parts) <= 1:
            return 1, f"Refusing to run log cleanup on root path: {target}", "python-cleanup"
        if not target.is_dir():
            return 1, f"Log directory does not exist: {target}", "python-cleanup"

        days = max(1, int(task.retention_count or 7))
        cutoff = time.time() - (days * 86400)
        removed = 0
        freed_bytes = 0
        scanned = 0
        for p in target.iterdir():
            if not p.is_file():
                continue
            if p.suffix.lower() not in (".log", ".gz", ".old", ".tmp", ".txt"):
                continue
            scanned += 1
            st = p.stat()
            if st.st_mtime < cutoff:
                try:
                    freed_bytes += st.st_size
                    p.unlink()
                    removed += 1
                except Exception:
                    pass
        return (
            0,
            f"Log cleanup scanned {scanned} file(s) in {target} (older than {days} day(s)).\nRemoved {removed} file(s), freed {round(freed_bytes / 1024, 2)} KB.",
            "python-cleanup",
        )
