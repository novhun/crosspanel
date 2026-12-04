import asyncio
import datetime
import glob
import json
import os
import platform
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import (
    CloudConnection,
    CloudWebhook,
    DatabaseBackup,
    DeploymentRecord,
    FtpAccount,
    FtpConnection,
    ManagedDatabase,
    MetricSample,
    SystemSetting,
    TunnelConfig,
)
from app.models.user import AuthSession

LOG_CATEGORIES: Tuple[str, ...] = (
    "All",
    "System",
    "Service",
    "Website",
    "Database",
    "Terminal",
    "SSH",
    "FTP",
    "Panel",
)

_CATEGORY_MAP: Dict[str, str] = {c.lower(): c for c in LOG_CATEGORIES}
_CATEGORY_MAP["data"] = "Database"
_CATEGORY_MAP["db"] = "Database"
_CATEGORY_MAP["web"] = "Website"
_CATEGORY_MAP["services"] = "Service"
_CATEGORY_MAP["sftp"] = "FTP"
_CATEGORY_MAP["shell"] = "Terminal"
_CATEGORY_MAP["app"] = "Panel"

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
MANAGED_LOGS_DIR = _DATA_DIR / "logs"
_MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB rotation cap

_MANAGED_LINE_RE = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\]\s+\[(?P<level>[A-Z]+)\]\s+\[(?P<source>[^\]]+)\]\s*(?P<msg>.*)$"
)
_TIME_PATTERNS = (
    re.compile(r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})"),
    re.compile(r"\b([A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\b"),
    re.compile(r"\b(\d{2}:\d{2}:\d{2})\b"),
)
_SECRET_PATTERNS = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\bcfat_[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"((?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)([^\s&,\"']+)", re.IGNORECASE), r"\1[REDACTED]"),
)


def normalize_category(category: str) -> str:
    return _CATEGORY_MAP.get((category or "System").strip().lower(), "System")


def redact_secrets(text: str) -> str:
    cleaned = text or ""
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def classify_level(line: str) -> str:
    low = (line or "").lower()
    if any(
        w in low
        for w in (
            "[error]",
            "error",
            "err ",
            "fail",
            "failed",
            "crit",
            "fatal",
            "panic",
            "exception",
            "traceback",
            "denied",
            "unauthorized",
            "invalid user",
            "authentication failure",
            " 500 ",
            " 502 ",
            " 503 ",
            " 504 ",
        )
    ):
        return "Error"
    if any(
        w in low
        for w in (
            "[warning]",
            "[warn]",
            "warn",
            "timeout",
            "retry",
            "deprecated",
            "slow",
            "refused",
            "closed by",
            " 401 ",
            " 403 ",
            " 404 ",
            " 429 ",
        )
    ):
        return "Warning"
    return "Info"


def extract_timestamp(line: str, fallback: str) -> str:
    for pattern in _TIME_PATTERNS:
        match = pattern.search(line)
        if match:
            val = match.group(1)
            # Keep compact HH:MM:SS if it's today's ISO timestamp, otherwise readable
            if len(val) >= 19 and val[10] in (" ", "T"):
                return val[11:19]
            return val
    return fallback


def _managed_log_path(category_key: str) -> Path:
    MANAGED_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-z0-9_-]", "", category_key.lower()) or "panel"
    return MANAGED_LOGS_DIR / f"{safe}.log"


def append_panel_log(
    category: str,
    source: str,
    message: str,
    level: str = "Info",
) -> None:
    """Append a structured, secret-redacted line to CrossPanel's managed log file."""
    try:
        cat = normalize_category(category)
        file_key = cat.lower()
        path = _managed_log_path(file_key)
        if path.exists() and path.stat().st_size > _MAX_LOG_BYTES:
            # Keep last half of the file to cap disk growth
            try:
                with open(path, "rb") as f:
                    f.seek(-(_MAX_LOG_BYTES // 2), os.SEEK_END)
                    tail = f.read()
                with open(path, "wb") as f:
                    f.write(tail)
            except Exception:
                pass
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lvl = level.upper() if level.upper() in ("INFO", "WARNING", "ERROR") else "INFO"
        safe_src = (source or cat).replace("]", "").strip()[:48]
        safe_msg = redact_secrets((message or "").replace("\r", " ").replace("\n", " ").strip())[:1000]
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"[{ts}] [{lvl}] [{safe_src}] {safe_msg}\n")
    except Exception:
        pass


def clear_managed_logs(category: str = "All") -> List[str]:
    cat = normalize_category(category)
    cleared: List[str] = []
    if not MANAGED_LOGS_DIR.exists():
        return cleared
    targets = (
        list(MANAGED_LOGS_DIR.glob("*.log"))
        if cat == "All"
        else [_managed_log_path(cat.lower())]
    )
    for path in targets:
        try:
            if path.exists():
                path.write_text("", encoding="utf-8")
                cleared.append(path.name)
        except Exception:
            pass
    return cleared


def _tail_file(path: str, limit: int) -> List[str]:
    try:
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            return []
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return [l.rstrip("\r\n") for l in lines[-limit:] if l.strip()]
    except Exception:
        return []


def _tail_glob(pattern: str, limit_per_file: int, max_files: int = 4) -> List[Tuple[str, str]]:
    items: List[Tuple[str, str]] = []
    try:
        paths = sorted(glob.glob(pattern), key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
        for p in paths[:max_files]:
            src = os.path.basename(p)
            for line in _tail_file(p, limit_per_file):
                items.append((src, line))
    except Exception:
        pass
    return items


def _run_log_cmd(cmd: List[str], limit: int, timeout: int = 5) -> List[str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if res.returncode == 0 and res.stdout:
            return [line for line in res.stdout.splitlines() if line.strip()][-limit:]
    except Exception:
        pass
    return []


def _read_managed_file(category_key: str, limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    """Returns list of (source, message_or_raw, parsed_time, parsed_level)."""
    path = _managed_log_path(category_key)
    out: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    for raw in _tail_file(str(path), limit):
        m = _MANAGED_LINE_RE.match(raw)
        if m:
            lvl_raw = m.group("level").upper()
            lvl = "Error" if lvl_raw == "ERROR" else ("Warning" if lvl_raw in ("WARN", "WARNING") else "Info")
            ts = m.group("ts")[11:19]
            out.append((m.group("source"), m.group("msg"), ts, lvl))
        else:
            out.append((category_key, raw, None, None))
    return out


def _collect_system(sys_name: str, limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    if sys_name == "Linux":
        out = _run_log_cmd(["journalctl", "-n", str(limit), "--no-pager"], limit)
        if out:
            for line in out:
                items.append(("journald", line, None, None))
        else:
            for p in ("/var/log/syslog", "/var/log/messages"):
                for line in _tail_file(p, limit):
                    items.append((os.path.basename(p), line, None, None))
    elif sys_name == "Darwin":
        sys_log = _tail_file("/var/log/system.log", limit)
        if sys_log:
            for line in sys_log:
                items.append(("system.log", line, None, None))
        else:
            out = _run_log_cmd(["log", "show", "--last", "2m", "--style", "compact"], limit)
            for line in out:
                items.append(("os_log", line, None, None))
    elif sys_name == "Windows":
        out = _run_log_cmd(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Get-EventLog -LogName System -Newest {limit} | Format-Table -HideTableHeaders TimeGenerated,Source,Message",
            ],
            limit,
        )
        for line in out:
            items.append(("SystemEvent", line, None, None))

    try:
        from app.services.task_queue import TaskQueueManager

        for t in TaskQueueManager.list_tasks():
            for line in (t.get("logs") or [])[-10:]:
                items.append((t.get("name", "crosspanel")[:32], line, None, None))
    except Exception:
        pass
    return items[-limit:]


def _collect_service(sys_name: str, limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    if sys_name == "Linux":
        out = _run_log_cmd(
            [
                "journalctl",
                "-u", "nginx",
                "-u", "mariadb",
                "-u", "mysql",
                "-u", "postgresql",
                "-u", "docker",
                "-u", "redis",
                "-u", "cloudflared",
                "-n", str(limit),
                "--no-pager",
            ],
            limit,
        )
        for line in out:
            items.append(("systemd", line, None, None))
    elif sys_name == "Darwin":
        for log_dir in ("/opt/homebrew/var/log", "/usr/local/var/log"):
            if os.path.isdir(log_dir):
                for root, _dirs, files in os.walk(log_dir):
                    for fn in files:
                        if fn.endswith(".log"):
                            for line in _tail_file(os.path.join(root, fn), 20):
                                items.append((fn, line, None, None))
    elif sys_name == "Windows":
        out = _run_log_cmd(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Get-EventLog -LogName Application -Newest {limit} | Format-Table -HideTableHeaders TimeGenerated,Source,Message",
            ],
            limit,
        )
        for line in out:
            items.append(("EventLog", line, None, None))

    # Tunnel runtime logs (cloudflared / frpc / ngrok)
    tunnels_dir = _DATA_DIR / "tunnels"
    if tunnels_dir.is_dir():
        for src, line in _tail_glob(str(tunnels_dir / "*.log"), 20, max_files=6):
            items.append((f"tunnel/{src}", line, None, None))

    try:
        from app.services.task_queue import TaskQueueManager

        for t in TaskQueueManager.list_tasks():
            if t.get("category") in ("service", "install", "fix"):
                for line in (t.get("logs") or [])[-15:]:
                    items.append((t.get("name", "service")[:32], line, None, None))
    except Exception:
        pass
    return items[-limit:]


def _collect_website(limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    web_logs = [
        ("nginx/error", "/var/log/nginx/error.log"),
        ("nginx/access", "/var/log/nginx/access.log"),
        ("apache2/error", "/var/log/apache2/error.log"),
        ("apache2/access", "/var/log/apache2/access.log"),
        ("httpd/error", "/var/log/httpd/error_log"),
        ("nginx/error", "/opt/homebrew/var/log/nginx/error.log"),
        ("nginx/access", "/opt/homebrew/var/log/nginx/access.log"),
        ("nginx/error", "/usr/local/var/log/nginx/error.log"),
        ("caddy", "/var/log/caddy/access.log"),
    ]
    per_file = max(15, limit // 2)
    for src, p in web_logs:
        for line in _tail_file(p, per_file):
            items.append((src, line, None, None))

    if os.path.isdir(settings.PROJECTS_DIR):
        for proj in sorted(os.listdir(settings.PROJECTS_DIR)):
            proj_dir = os.path.join(settings.PROJECTS_DIR, proj)
            if not os.path.isdir(proj_dir):
                continue
            for fn in ("runtime.log", "access.log", "error.log", "app.log"):
                log_path = os.path.join(proj_dir, fn)
                for line in _tail_file(log_path, 25):
                    items.append((proj, line, None, None))

    try:
        from app.services.task_queue import TaskQueueManager

        for t in TaskQueueManager.list_tasks():
            if t.get("category") in ("install", "deploy", "update", "general"):
                for line in (t.get("logs") or [])[-15:]:
                    items.append((t.get("name", "deploy")[:32], line, None, None))
    except Exception:
        pass
    return items[-limit:]


def _collect_database(sys_name: str, limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    items.extend(_read_managed_file("database", limit))

    db_files = [
        ("mysql/error", "/var/log/mysql/error.log"),
        ("mariadb", "/var/log/mariadb/mariadb.log"),
        ("redis", "/var/log/redis/redis-server.log"),
        ("redis", "/var/log/redis.log"),
        ("mongodb", "/var/log/mongodb/mongod.log"),
        ("mongodb", "/var/log/mongodb/mongo.log"),
        ("redis", "/opt/homebrew/var/log/redis.log"),
        ("mongodb", "/opt/homebrew/var/log/mongodb/mongo.log"),
        ("postgres", "/opt/homebrew/var/log/postgresql@16.log"),
        ("postgres", "/opt/homebrew/var/log/postgresql@15.log"),
        ("postgres", "/opt/homebrew/var/log/postgresql@14.log"),
        ("postgres", "/opt/homebrew/var/log/postgres.log"),
    ]
    per_file = max(15, limit // 3)
    for src, p in db_files:
        for line in _tail_file(p, per_file):
            items.append((src, line, None, None))

    for pattern, label_prefix in (
        ("/var/log/postgresql/*.log", "postgres/"),
        ("/opt/homebrew/var/mysql/*.err", "mysql/"),
        ("/usr/local/var/mysql/*.err", "mysql/"),
        ("/opt/homebrew/var/log/mariadb*.log", "mariadb/"),
    ):
        for src, line in _tail_glob(pattern, 20, max_files=3):
            items.append((f"{label_prefix}{src}", line, None, None))

    if sys_name == "Linux" and len(items) < limit // 2:
        out = _run_log_cmd(
            ["journalctl", "-u", "mariadb", "-u", "mysql", "-u", "postgresql", "-u", "redis-server", "-u", "mongod", "-n", str(limit), "--no-pager"],
            limit,
        )
        for line in out:
            items.append(("db/systemd", line, None, None))

    return items[-limit:]


def _collect_terminal(limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    items.extend(_read_managed_file("terminal", limit))

    # Tail shell command history (redacted) so operators see recent terminal activity
    home = os.path.expanduser("~")
    history_candidates = [
        ("zsh_history", os.path.join(home, ".zsh_history")),
        ("bash_history", os.path.join(home, ".bash_history")),
    ]
    for src, path in history_candidates:
        lines = _tail_file(path, min(40, limit))
        for raw in lines:
            ts_str: Optional[str] = None
            cmd_text = raw
            # zsh extended_history format: ": 1712345678:0;command"
            if raw.startswith(": ") and ";" in raw:
                meta, cmd_part = raw[2:].split(";", 1)
                cmd_text = cmd_part.strip()
                try:
                    epoch = int(meta.split(":", 1)[0].strip())
                    ts_str = datetime.datetime.fromtimestamp(epoch).strftime("%H:%M:%S")
                except Exception:
                    pass
            cmd_text = redact_secrets(cmd_text.strip())
            if cmd_text:
                items.append((src, f"$ {cmd_text}", ts_str, "Info"))

    return items[-limit:]


def _collect_ssh(sys_name: str, limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    items.extend(_read_managed_file("ssh", limit))

    if sys_name == "Linux":
        out = _run_log_cmd(["journalctl", "-u", "ssh", "-u", "sshd", "-n", str(limit), "--no-pager"], limit)
        for line in out:
            items.append(("sshd", line, None, None))
        for src, p in (("auth.log", "/var/log/auth.log"), ("secure", "/var/log/secure")):
            for line in _tail_file(p, limit):
                low = line.lower()
                if any(k in low for k in ("ssh", "sshd", "pam_unix", "accepted ", "failed password", "invalid user")):
                    items.append((src, line, None, None))
    elif sys_name == "Darwin":
        # macOS unified log for sshd (quick 30m window)
        out = _run_log_cmd(
            ["log", "show", "--predicate", 'process == "sshd" OR subsystem == "com.openssh.sshd"', "--last", "30m", "--style", "compact"],
            limit,
            timeout=4,
        )
        for line in out:
            if not line.startswith("Filtering the log data") and not line.startswith("Timestamp"):
                items.append(("sshd", line, None, None))
        for line in _tail_file("/var/log/system.log", limit):
            if "ssh" in line.lower():
                items.append(("system.log/ssh", line, None, None))
    elif sys_name == "Windows":
        out = _run_log_cmd(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"Get-WinEvent -LogName 'OpenSSH/Operational' -MaxEvents {limit} | Format-Table -HideTableHeaders TimeCreated,LevelDisplayName,Message",
            ],
            limit,
        )
        for line in out:
            items.append(("OpenSSH", line, None, None))

    # Recent login / SSH session history via `last` on POSIX
    if sys_name in ("Linux", "Darwin"):
        last_out = _run_log_cmd(["last", "-n", str(min(25, limit))], 25, timeout=3)
        for line in last_out:
            low = line.lower()
            if line.strip() and not low.startswith("wtmp begins") and not low.startswith("reboot"):
                items.append(("last/login", line, None, "Info"))

    return items[-limit:]


def _collect_ftp(sys_name: str, limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    items.extend(_read_managed_file("ftp", limit))

    ftp_logs = [
        ("vsftpd", "/var/log/vsftpd.log"),
        ("proftpd", "/var/log/proftpd/proftpd.log"),
        ("pure-ftpd", "/var/log/pure-ftpd/transfer.log"),
        ("xferlog", "/var/log/xferlog"),
        ("ftp.log", "/var/log/ftp.log"),
        ("vsftpd", "/opt/homebrew/var/log/vsftpd.log"),
        ("pure-ftpd", "/opt/homebrew/var/log/pure-ftpd.log"),
    ]
    for src, p in ftp_logs:
        for line in _tail_file(p, max(20, limit // 2)):
            items.append((src, line, None, None))

    if sys_name == "Linux" and len(items) < limit // 2:
        out = _run_log_cmd(
            ["journalctl", "-u", "vsftpd", "-u", "proftpd", "-u", "pure-ftpd", "-n", str(limit), "--no-pager"],
            limit,
        )
        for line in out:
            items.append(("ftp/systemd", line, None, None))

    return items[-limit:]


def _collect_panel(limit: int) -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    items: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    items.extend(_read_managed_file("panel", limit))

    # Any top-level backend/data/*.log files (e.g. uvicorn, startup logs)
    if _DATA_DIR.is_dir():
        for src, line in _tail_glob(str(_DATA_DIR / "*.log"), 25, max_files=4):
            items.append((f"panel/{src}", line, None, None))

    # CrossPanel background task queue logs
    try:
        from app.services.task_queue import TaskQueueManager

        for t in TaskQueueManager.list_tasks():
            t_name = t.get("name", "task")[:32]
            status = t.get("status", "unknown")
            for line in (t.get("logs") or [])[-12:]:
                items.append((f"task/{t_name}", f"[{status}] {line}", None, None))
    except Exception:
        pass

    return items[-limit:]


async def _collect_db_events(
    db: Optional[AsyncSession],
    category: str,
    limit: int,
) -> List[Tuple[str, str, str, Optional[str], Optional[str]]]:
    """
    Query real CrossPanel SQLite records for categories that have persisted panel activity.
    Returns list of (category, source, message, time_str, level).
    """
    if db is None:
        return []
    events: List[Tuple[str, str, str, Optional[str], Optional[str]]] = []

    def _fmt_dt(dt: Optional[datetime.datetime]) -> Optional[str]:
        return dt.strftime("%H:%M:%S") if dt else None

    try:
        if category in ("All", "Website", "Panel"):
            res = await db.execute(
                select(DeploymentRecord).order_by(desc(DeploymentRecord.created_at)).limit(min(20, limit))
            )
            for row in res.scalars().all():
                lvl = "Error" if (row.status or "").lower() == "failed" else "Info"
                msg = f"Deploy {row.project_name} ({row.branch or 'main'}) [{row.status}] {row.message or ''}".strip()
                events.append(("Website", f"deploy/{row.project_name}", msg, _fmt_dt(row.created_at), lvl))

        if category in ("All", "Database"):
            res = await db.execute(
                select(DatabaseBackup).order_by(desc(DatabaseBackup.created_at)).limit(min(20, limit))
            )
            for b in res.scalars().all():
                size_kb = round((b.file_size or 0) / 1024, 1)
                msg = f"Backup {b.filename} ({b.database_type}/{b.database_name}, {size_kb} KB)"
                if b.notes:
                    msg += f" — {b.notes}"
                events.append(("Database", f"backup/{b.database_type}", msg, _fmt_dt(b.created_at), "Info"))

            res = await db.execute(
                select(ManagedDatabase).order_by(desc(ManagedDatabase.created_at)).limit(min(15, limit))
            )
            for mdb in res.scalars().all():
                msg = f"Managed DB '{mdb.name}' ({mdb.engine} @ {mdb.host}:{mdb.port}, mode={mdb.run_mode}, {mdb.tables_count} tables)"
                events.append(("Database", mdb.engine or "Database", msg, _fmt_dt(mdb.created_at), "Info"))

        if category in ("All", "FTP"):
            res = await db.execute(
                select(FtpConnection).order_by(desc(FtpConnection.created_at)).limit(min(15, limit))
            )
            for conn in res.scalars().all():
                msg = f"Saved {conn.protocol.upper()} profile '{conn.name}' -> {conn.username}@{conn.host}:{conn.port}{conn.remote_path or '/'}"
                events.append(("FTP", f"{conn.protocol.upper()}/{conn.name}", msg, _fmt_dt(conn.created_at), "Info"))

            res = await db.execute(
                select(FtpAccount).order_by(desc(FtpAccount.created_at)).limit(min(15, limit))
            )
            for acct in res.scalars().all():
                state = "enabled" if acct.enabled else "disabled"
                msg = f"Local FTP account '{acct.username}' ({state}, home={acct.home_dir}, perms={acct.permissions})"
                events.append(("FTP", "ftp-server/account", msg, _fmt_dt(acct.created_at), "Info" if acct.enabled else "Warning"))

        if category in ("All", "Panel"):
            res = await db.execute(
                select(AuthSession).order_by(desc(AuthSession.last_active)).limit(min(15, limit))
            )
            for sess in res.scalars().all():
                state = "active" if sess.is_active else "revoked"
                msg = f"Auth session #{sess.id} (user_id={sess.user_id}, {state}) from {sess.ip_address or '127.0.0.1'} — {(sess.user_agent or 'Web Console')[:80]}"
                events.append(("Panel", "auth/session", msg, _fmt_dt(sess.last_active or sess.created_at), "Info"))

            res = await db.execute(
                select(CloudConnection).order_by(desc(CloudConnection.updated_at)).limit(min(10, limit))
            )
            for cc in res.scalars().all():
                lvl = "Error" if (cc.status or "").lower() == "error" else ("Warning" if (cc.status or "").lower() == "pending" else "Info")
                msg = f"Cloud '{cc.name}' ({cc.provider}) status={cc.status}: {cc.last_message or 'ready'}"
                events.append(("Panel", f"cloud/{cc.provider}", msg, _fmt_dt(cc.last_checked or cc.updated_at), lvl))

            res = await db.execute(
                select(CloudWebhook).order_by(desc(CloudWebhook.last_triggered)).limit(min(10, limit))
            )
            for wh in res.scalars().all():
                if wh.last_triggered or wh.run_count:
                    lvl = "Error" if "error" in (wh.last_status or "").lower() or "fail" in (wh.last_status or "").lower() else "Info"
                    msg = f"Webhook '{wh.name}' ({wh.feature}:{wh.action}) runs={wh.run_count} status={wh.last_status} {wh.last_message or ''}".strip()
                    events.append(("Panel", "cloud/webhook", msg, _fmt_dt(wh.last_triggered or wh.created_at), lvl))

        if category in ("All", "Service", "Panel"):
            res = await db.execute(
                select(TunnelConfig).order_by(desc(TunnelConfig.id)).limit(min(10, limit))
            )
            for tun in res.scalars().all():
                lvl = "Warning" if (tun.status or "").lower() not in ("running", "online", "active") else "Info"
                target = f"{tun.local_host or '127.0.0.1'}:{tun.local_port}"
                host = tun.public_url or tun.custom_domain or "unassigned"
                msg = f"Tunnel '{tun.name}' ({tun.tunnel_type}) status={tun.status} {host} -> {target}"
                events.append(("Service", f"tunnel/{tun.name}", msg, None, lvl))
    except Exception:
        pass

    return events


async def collect_logs(
    category: str = "System",
    lines: int = 100,
    db: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    cat = normalize_category(category)
    sys_name = platform.system()
    now_str = datetime.datetime.now().strftime("%H:%M:%S")

    def _collect_sync() -> List[Tuple[str, str, str, Optional[str], Optional[str]]]:
        """Returns list of (category, source, raw_line, parsed_time, parsed_level)."""
        rows: List[Tuple[str, str, str, Optional[str], Optional[str]]] = []
        if cat == "All":
            per_cat = max(15, lines // 6)
            collectors = [
                ("Panel", _collect_panel(per_cat)),
                ("System", _collect_system(sys_name, per_cat)),
                ("Service", _collect_service(sys_name, per_cat)),
                ("Website", _collect_website(per_cat)),
                ("Database", _collect_database(sys_name, per_cat)),
                ("Terminal", _collect_terminal(per_cat)),
                ("SSH", _collect_ssh(sys_name, per_cat)),
                ("FTP", _collect_ftp(sys_name, per_cat)),
            ]
            for c_name, items in collectors:
                for src, line, ts, lvl in items:
                    rows.append((c_name, src, line, ts, lvl))
        elif cat == "System":
            for src, line, ts, lvl in _collect_system(sys_name, lines):
                rows.append(("System", src, line, ts, lvl))
        elif cat == "Service":
            for src, line, ts, lvl in _collect_service(sys_name, lines):
                rows.append(("Service", src, line, ts, lvl))
        elif cat == "Website":
            for src, line, ts, lvl in _collect_website(lines):
                rows.append(("Website", src, line, ts, lvl))
        elif cat == "Database":
            for src, line, ts, lvl in _collect_database(sys_name, lines):
                rows.append(("Database", src, line, ts, lvl))
        elif cat == "Terminal":
            for src, line, ts, lvl in _collect_terminal(lines):
                rows.append(("Terminal", src, line, ts, lvl))
        elif cat == "SSH":
            for src, line, ts, lvl in _collect_ssh(sys_name, lines):
                rows.append(("SSH", src, line, ts, lvl))
        elif cat == "FTP":
            for src, line, ts, lvl in _collect_ftp(sys_name, lines):
                rows.append(("FTP", src, line, ts, lvl))
        elif cat == "Panel":
            for src, line, ts, lvl in _collect_panel(lines):
                rows.append(("Panel", src, line, ts, lvl))
        return rows

    sync_rows, db_rows = await asyncio.gather(
        asyncio.to_thread(_collect_sync),
        _collect_db_events(db, cat, lines),
    )

    combined = db_rows + sync_rows
    if len(combined) > lines:
        combined = combined[-lines:]

    entries: List[Dict[str, Any]] = []
    sources_set = set()
    level_counts = {"Info": 0, "Warning": 0, "Error": 0}
    category_counts: Dict[str, int] = {}

    for idx, (entry_cat, src, raw_line, parsed_time, parsed_level) in enumerate(combined, start=1):
        safe_line = redact_secrets(raw_line)
        lvl = parsed_level or classify_level(safe_line)
        ts = parsed_time or extract_timestamp(safe_line, now_str)
        sources_set.add(src)
        level_counts[lvl] = level_counts.get(lvl, 0) + 1
        category_counts[entry_cat] = category_counts.get(entry_cat, 0) + 1
        entries.append(
            {
                "id": idx,
                "time": ts,
                "category": entry_cat,
                "source": src,
                "level": lvl,
                "message": safe_line[:220],
                "detail": safe_line,
            }
        )

    return {
        "category": cat,
        "available_categories": list(LOG_CATEGORIES),
        "sources": sorted(sources_set),
        "summary": {
            "total": len(entries),
            "info": level_counts["Info"],
            "warning": level_counts["Warning"],
            "error": level_counts["Error"],
            "by_category": category_counts,
        },
        "logs": [e["detail"] for e in entries],
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# Log Storage Footprint (B / KB / MB / GB), Cleanup & Auto-Retention Engine
# ---------------------------------------------------------------------------

_RETENTION_SETTING_KEY = "log_retention_policy"
DEFAULT_RETENTION_POLICY: Dict[str, Any] = {
    "enabled": True,
    "retention_days": 30,
    "metrics_retention_days": 30,
    "include_project_logs": True,
    "last_cleanup_at": None,
    "last_freed_bytes": 0,
}


def format_bytes_human(num_bytes: int) -> str:
    """Format byte sizes cleanly, automatically switching to MB or GB for larger logs."""
    size = max(0, int(num_bytes or 0))
    if size >= 1024 ** 3:
        return f"{size / (1024 ** 3):.2f} GB"
    if size >= 1024 ** 2:
        return f"{size / (1024 ** 2):.2f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _discover_category_log_files() -> Dict[str, List[Tuple[str, bool]]]:
    """
    Discover real log files per category as list of (abs_path, is_managed_or_writable).
    Managed CrossPanel logs and writable project/web logs can be cleaned directly.
    """
    sys_name = platform.system()
    buckets: Dict[str, List[Tuple[str, bool]]] = {
        c: [] for c in LOG_CATEGORIES if c != "All"
    }
    seen: set = set()

    def _add(cat: str, path_str: str, managed: bool = False) -> None:
        try:
            if not path_str or not os.path.isfile(path_str):
                return
            real = os.path.realpath(path_str)
            if real in seen:
                return
            seen.add(real)
            writable = managed or os.access(real, os.W_OK)
            buckets[cat].append((real, writable))
        except Exception:
            pass

    # 1. CrossPanel managed logs (backend/data/logs/*.log)
    if MANAGED_LOGS_DIR.is_dir():
        for p in MANAGED_LOGS_DIR.glob("*.log"):
            stem = p.stem.lower()
            cat = normalize_category(stem)
            if cat == "All":
                cat = "Panel"
            _add(cat, str(p), managed=True)

    # Top-level backend/data/*.log
    if _DATA_DIR.is_dir():
        for p in _DATA_DIR.glob("*.log"):
            _add("Panel", str(p), managed=True)

        # Deployed project logs (backend/data/projects/*/*.log and logs/*.log)
        projects_dir = _DATA_DIR / "projects"
        if projects_dir.is_dir():
            for pat in ("*/*.log", "*/logs/*.log", "*/*/*.log"):
                for p in projects_dir.glob(pat):
                    if p.is_file():
                        _add("Website", str(p), managed=True)

    # 2. Host web / DB / FTP / Service / System / SSH logs (read size; clean only if writable)
    web_globs = [
        "/var/log/nginx/*.log",
        "/opt/homebrew/var/log/nginx/*.log",
        "/usr/local/var/log/nginx/*.log",
        "/var/log/apache2/*.log",
        "/var/log/httpd/*.log",
        "/opt/homebrew/var/log/httpd/*.log",
        "/var/log/caddy/*.log",
    ]
    for g in web_globs:
        for p in glob.glob(g):
            _add("Website", p, managed=False)

    db_globs = [
        "/var/log/mysql/*.log",
        "/var/log/mariadb/*.log",
        "/opt/homebrew/var/log/mysql/*.log",
        "/opt/homebrew/var/log/mariadb/*.log",
        "/var/log/postgresql/*.log",
        "/opt/homebrew/var/log/postgres*.log",
        "/var/log/redis/*.log",
        "/opt/homebrew/var/log/redis*.log",
        "/var/log/mongodb/*.log",
        "/opt/homebrew/var/log/mongodb/*.log",
    ]
    for g in db_globs:
        for p in glob.glob(g):
            _add("Database", p, managed=False)

    ftp_paths = [
        "/var/log/vsftpd.log",
        "/var/log/proftpd/proftpd.log",
        "/var/log/pure-ftpd/transfer.log",
        "/var/log/xferlog",
        "/var/log/ftp.log",
        "/opt/homebrew/var/log/vsftpd.log",
        "/opt/homebrew/var/log/pure-ftpd.log",
    ]
    for p in ftp_paths:
        _add("FTP", p, managed=False)

    ssh_paths = ["/var/log/auth.log", "/var/log/secure"]
    for p in ssh_paths:
        _add("SSH", p, managed=False)

    if sys_name == "Darwin":
        _add("System", "/var/log/system.log", managed=False)
        for p in glob.glob("/opt/homebrew/var/log/*.log"):
            _add("Service", p, managed=False)
    elif sys_name == "Linux":
        for p in ("/var/log/syslog", "/var/log/messages", "/var/log/kern.log"):
            _add("System", p, managed=False)

    return buckets


async def get_log_retention_policy(db: AsyncSession) -> Dict[str, Any]:
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == _RETENTION_SETTING_KEY))
    row = res.scalars().first()
    policy = dict(DEFAULT_RETENTION_POLICY)
    if row and row.value:
        try:
            parsed = json.loads(row.value)
            if isinstance(parsed, dict):
                policy.update(parsed)
        except Exception:
            pass
    policy["retention_days"] = max(1, min(365, int(policy.get("retention_days") or 30)))
    policy["metrics_retention_days"] = max(
        1, min(365, int(policy.get("metrics_retention_days") or policy["retention_days"]))
    )
    policy["enabled"] = bool(policy.get("enabled", True))
    policy["include_project_logs"] = bool(policy.get("include_project_logs", True))
    policy["last_freed_bytes"] = int(policy.get("last_freed_bytes") or 0)
    policy["last_freed_formatted"] = format_bytes_human(policy["last_freed_bytes"])
    return policy


async def save_log_retention_policy(db: AsyncSession, patch: Dict[str, Any]) -> Dict[str, Any]:
    current = await get_log_retention_policy(db)
    if "enabled" in patch and patch["enabled"] is not None:
        current["enabled"] = bool(patch["enabled"])
    if "retention_days" in patch and patch["retention_days"] is not None:
        days = max(1, min(365, int(patch["retention_days"])))
        current["retention_days"] = days
        if "metrics_retention_days" not in patch or patch["metrics_retention_days"] is None:
            current["metrics_retention_days"] = days
    if "metrics_retention_days" in patch and patch["metrics_retention_days"] is not None:
        current["metrics_retention_days"] = max(1, min(365, int(patch["metrics_retention_days"])))
    if "include_project_logs" in patch and patch["include_project_logs"] is not None:
        current["include_project_logs"] = bool(patch["include_project_logs"])
    if "last_cleanup_at" in patch:
        current["last_cleanup_at"] = patch["last_cleanup_at"]
    if "last_freed_bytes" in patch:
        current["last_freed_bytes"] = int(patch["last_freed_bytes"] or 0)

    to_store = {
        "enabled": current["enabled"],
        "retention_days": current["retention_days"],
        "metrics_retention_days": current["metrics_retention_days"],
        "include_project_logs": current["include_project_logs"],
        "last_cleanup_at": current.get("last_cleanup_at"),
        "last_freed_bytes": current.get("last_freed_bytes", 0),
    }

    res = await db.execute(select(SystemSetting).where(SystemSetting.key == _RETENTION_SETTING_KEY))
    row = res.scalars().first()
    if row:
        row.value = json.dumps(to_store)
    else:
        db.add(SystemSetting(key=_RETENTION_SETTING_KEY, value=json.dumps(to_store)))
    await db.commit()

    current["last_freed_formatted"] = format_bytes_human(current.get("last_freed_bytes", 0))
    return current


async def get_log_storage_stats(db: AsyncSession) -> Dict[str, Any]:
    buckets = await asyncio.to_thread(_discover_category_log_files)
    retention = await get_log_retention_policy(db)

    # Count MetricSample rows in SQLite
    metrics_count = 0
    try:
        cnt_res = await db.execute(select(func.count(MetricSample.id)))
        metrics_count = int(cnt_res.scalar() or 0)
    except Exception:
        metrics_count = 0
    # Each metric_samples row + index occupies ~220 bytes in SQLite
    metrics_bytes = metrics_count * 220

    by_category: List[Dict[str, Any]] = []
    total_bytes = 0
    total_files = 0
    cleanable_bytes = 0

    for cat in LOG_CATEGORIES:
        if cat == "All":
            continue
        files = buckets.get(cat, [])
        cat_bytes = 0
        cat_cleanable = 0
        writable_count = 0
        for fpath, writable in files:
            try:
                sz = os.path.getsize(fpath)
            except Exception:
                sz = 0
            cat_bytes += sz
            if writable:
                writable_count += 1
                cat_cleanable += sz
        total_bytes += cat_bytes
        total_files += len(files)
        cleanable_bytes += cat_cleanable
        by_category.append({
            "category": cat,
            "bytes": cat_bytes,
            "formatted": format_bytes_human(cat_bytes),
            "cleanable_bytes": cat_cleanable,
            "cleanable_formatted": format_bytes_human(cat_cleanable),
            "file_count": len(files),
            "writable_files": writable_count,
            "clearable": writable_count > 0,
        })

    # Include Monitor (Metrics DB) in total storage
    grand_total_bytes = total_bytes + metrics_bytes
    grand_cleanable_bytes = cleanable_bytes + metrics_bytes

    by_category.append({
        "category": "Monitor",
        "bytes": metrics_bytes,
        "formatted": format_bytes_human(metrics_bytes),
        "cleanable_bytes": metrics_bytes,
        "cleanable_formatted": format_bytes_human(metrics_bytes),
        "file_count": metrics_count,
        "writable_files": 1 if metrics_count > 0 else 0,
        "clearable": metrics_count > 0,
    })

    return {
        "total_bytes": grand_total_bytes,
        "total_formatted": format_bytes_human(grand_total_bytes),
        "file_logs_bytes": total_bytes,
        "file_logs_formatted": format_bytes_human(total_bytes),
        "cleanable_bytes": grand_cleanable_bytes,
        "cleanable_formatted": format_bytes_human(grand_cleanable_bytes),
        "total_files": total_files,
        "metrics_samples_count": metrics_count,
        "metrics_bytes": metrics_bytes,
        "metrics_formatted": format_bytes_human(metrics_bytes),
        "by_category": by_category,
        "retention": retention,
    }


def _prune_managed_file_by_age(fpath: str, cutoff_dt: datetime.datetime) -> int:
    """Remove lines older than cutoff_dt from a CrossPanel managed log file. Returns bytes freed."""
    try:
        before_sz = os.path.getsize(fpath)
        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        kept: List[str] = []
        for line in lines:
            m = _MANAGED_LINE_RE.match(line)
            if m:
                try:
                    ts = datetime.datetime.strptime(m.group("ts"), "%Y-%m-%d %H:%M:%S")
                    if ts < cutoff_dt:
                        continue
                except Exception:
                    pass
            kept.append(line)
        if len(kept) != len(lines):
            with open(fpath, "w", encoding="utf-8", errors="replace") as f:
                f.writelines(kept)
            after_sz = os.path.getsize(fpath)
            return max(0, before_sz - after_sz)
    except Exception:
        pass
    return 0


def _clean_files_sync(
    category: str,
    older_than_days: Optional[int],
    include_project_logs: bool,
) -> Tuple[List[str], int]:
    buckets = _discover_category_log_files()
    raw_cat = (category or "All").strip()
    if raw_cat.lower() == "monitor":
        return [], 0

    norm_cat = "All" if raw_cat.lower() == "all" else normalize_category(raw_cat)
    target_cats = (
        [c for c in LOG_CATEGORIES if c != "All"] if norm_cat == "All" else [norm_cat]
    )

    cutoff_dt = (
        datetime.datetime.now() - datetime.timedelta(days=older_than_days)
        if older_than_days is not None
        else None
    )
    cutoff_ts = cutoff_dt.timestamp() if cutoff_dt is not None else None
    projects_prefix = os.path.realpath(str(_DATA_DIR / "projects"))
    managed_prefix = os.path.realpath(str(MANAGED_LOGS_DIR))

    cleared_files: List[str] = []
    freed_bytes = 0

    for c in target_cats:
        for fpath, writable in buckets.get(c, []):
            if not writable:
                continue
            if not include_project_logs and fpath.startswith(projects_prefix):
                continue
            try:
                before_sz = os.path.getsize(fpath)
                if before_sz == 0:
                    continue
                if cutoff_dt is not None and cutoff_ts is not None:
                    if fpath.startswith(managed_prefix):
                        freed = _prune_managed_file_by_age(fpath, cutoff_dt)
                        if freed > 0:
                            freed_bytes += freed
                            cleared_files.append(os.path.basename(fpath))
                    else:
                        mtime = os.path.getmtime(fpath)
                        if mtime < cutoff_ts:
                            with open(fpath, "w", encoding="utf-8") as f:
                                f.write("")
                            freed_bytes += before_sz
                            cleared_files.append(os.path.basename(fpath))
                else:
                    with open(fpath, "w", encoding="utf-8") as f:
                        f.write("")
                    freed_bytes += before_sz
                    cleared_files.append(os.path.basename(fpath))
            except Exception:
                continue

    return cleared_files, freed_bytes


async def clean_logs(
    db: AsyncSession,
    category: str = "All",
    older_than_days: Optional[int] = None,
    include_metrics: bool = False,
) -> Dict[str, Any]:
    policy = await get_log_retention_policy(db)
    include_project_logs = bool(policy.get("include_project_logs", True))

    cleared_files, freed_bytes = await asyncio.to_thread(
        _clean_files_sync,
        category,
        older_than_days,
        include_project_logs,
    )

    deleted_metric_rows = 0
    should_clean_metrics = include_metrics or (category or "").strip().lower() == "monitor"
    if should_clean_metrics:
        try:
            if older_than_days is not None:
                cutoff = datetime.datetime.utcnow() - datetime.timedelta(days=older_than_days)
                res = await db.execute(delete(MetricSample).where(MetricSample.recorded_at < cutoff))
            else:
                res = await db.execute(delete(MetricSample))
            deleted_metric_rows = int(res.rowcount or 0)
            freed_bytes += deleted_metric_rows * 220
            await db.commit()
        except Exception:
            await db.rollback()

    now_iso = datetime.datetime.utcnow().isoformat() + "Z"
    await save_log_retention_policy(
        db,
        {"last_cleanup_at": now_iso, "last_freed_bytes": freed_bytes},
    )

    freed_fmt = format_bytes_human(freed_bytes)
    mode_desc = f"older than {older_than_days} day(s)" if older_than_days is not None else "all writable entries"
    append_panel_log(
        "Panel",
        "system/logs",
        f"Log cleanup ({category}, {mode_desc}): freed {freed_fmt} ({len(cleared_files)} file(s), {deleted_metric_rows} metric rows)",
        "Info",
    )

    return {
        "success": True,
        "category": category,
        "older_than_days": older_than_days,
        "cleared_files": cleared_files,
        "deleted_metric_rows": deleted_metric_rows,
        "freed_bytes": freed_bytes,
        "freed_formatted": freed_fmt,
        "message": (
            f"Cleaned {freed_fmt} ({len(cleared_files)} log file(s)"
            + (f", {deleted_metric_rows} metric samples" if deleted_metric_rows else "")
            + ")."
        ),
    }

