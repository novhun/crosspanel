"""
Operating-system user accounts for CrossPanel sub-accounts (Linux, macOS, Windows).

Each hosting customer can get a real, unprivileged OS account with its own home folder.
The File Manager works inside that home *as that user*, and the Web Terminal opens a login
shell as that user, so the kernel enforces what the customer can touch.

Safety rules:
  - Only names that do not exist yet are created; CrossPanel never adopts an existing account.
  - Delete / lock only touch the account recorded on the sub-account row, and on Linux / macOS
    only regular accounts (uid >= 1000 on Linux, >= 501 on macOS), never root or system users.
  - The password is random and never stored: the account cannot log in with a password.
  - Without root / Administrator rights nothing is run; the exact command is returned instead.
"""

from __future__ import annotations

import os
import platform
import re
import secrets
import shlex
import shutil
import subprocess
from typing import Any, Dict, List, Optional

try:
    import pwd  # POSIX only
except ImportError:  # pragma: no cover - Windows
    pwd = None  # type: ignore[assignment]

from app.core.config import settings

USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{2,31}$")
_RESERVED = {
    "root", "admin", "administrator", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail", "news",
    "uucp", "proxy", "www-data", "backup", "list", "irc", "gnats", "nobody", "nogroup", "systemd", "messagebus",
    "sshd", "syslog", "ubuntu", "debian", "ec2-user", "centos", "mysql", "postgres", "redis", "mongodb", "nginx",
    "apache", "httpd", "docker", "git", "ftp", "guest", "user", "test", "operator", "crosspanel", "wheel", "staff",
    "sudo", "adm", "defaultaccount", "wdagutilityaccount", "_www", "_mysql",
}


def os_key() -> str:
    s = platform.system().lower()
    if s.startswith("win"):
        return "windows"
    if s == "darwin":
        return "mac"
    return "linux"


def is_privileged() -> bool:
    if os.name == "nt":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def validate_username(name: str) -> str:
    name = (name or "").strip().lower()
    if not USERNAME_RE.match(name):
        raise ValueError("OS username must be 3-32 characters: lowercase letters, digits, '_' or '-', starting with a letter or '_'.")
    if name in _RESERVED or name.startswith(("_", "systemd")):
        raise ValueError(f"OS username '{name}' is reserved. Choose a different one.")
    return name


def suggest_username(email: str) -> str:
    base = re.sub(r"[^a-z0-9_]", "", (email or "").split("@")[0].lower())[:24]
    if len(base) < 3 or not (base[0].isalpha() or base[0] == "_") or base in _RESERVED:
        base = ("cp_" + base)[:24]
    name, n = base, 1
    while name in _RESERVED or user_exists(name):
        n += 1
        name = f"{base}{n}"
    return name


def _powershell() -> Optional[str]:
    return shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")


def _ps_quote(val: str) -> str:
    return "'" + str(val).replace("'", "''") + "'"


def _run(cmd: List[str], input_text: Optional[str] = None, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, input=input_text, capture_output=True, text=True, timeout=timeout)


def user_exists(name: str) -> bool:
    if os_key() == "windows":
        ps = _powershell()
        if not ps:
            return False
        proc = _run([ps, "-NoProfile", "-NonInteractive", "-Command",
                     f"if (Get-LocalUser -Name {_ps_quote(name)} -ErrorAction SilentlyContinue) {{ 'yes' }}"], timeout=30)
        return "yes" in (proc.stdout or "")
    try:
        pwd.getpwnam(name)  # type: ignore[union-attr]
        return True
    except KeyError:
        return False


def get_posix_user(name: str) -> Optional[Dict[str, Any]]:
    if pwd is None:
        return None
    try:
        pw = pwd.getpwnam(name)
    except KeyError:
        return None
    return {"uid": pw.pw_uid, "gid": pw.pw_gid, "home": pw.pw_dir, "shell": pw.pw_shell}


def _regular_uid_floor() -> int:
    return 501 if os_key() == "mac" else 1000


def _assert_managed(name: str) -> None:
    """Never lock or delete root / system accounts, whatever the database says."""
    validate_username(name)
    if os_key() != "windows":
        info = get_posix_user(name)
        if info and (info["uid"] < _regular_uid_floor() or info["uid"] >= 60000):
            raise ValueError(f"Refusing to modify system account '{name}' (uid {info['uid']}).")


def default_home(name: str) -> str:
    k = os_key()
    if k == "mac":
        return f"/Users/{name}"
    if k == "windows":
        return os.path.join(settings.DATA_DIR, "homes", name)
    return f"/home/{name}"


def _hint(cmds: List[List[str]]) -> str:
    return " && ".join("sudo " + shlex.join(c) for c in cmds)


def _exec(cmds: List[List[str]], ok_message: str, extra: Optional[Dict[str, Any]] = None,
          hint: Optional[str] = None, stdin_for: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    extra = extra or {}
    if not is_privileged():
        return {"success": False, "requires_terminal": True, "command": hint or _hint(cmds),
                "message": "CrossPanel is not running as root, so the OS account was not changed. Run the command below on the server, then click Retry.", **extra}
    for i, cmd in enumerate(cmds):
        try:
            proc = _run(cmd, input_text=(stdin_for or {}).get(i))
        except Exception as exc:
            return {"success": False, "message": f"{os.path.basename(cmd[0])}: {exc}", **extra}
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout or f"{shlex.join(cmd)} failed").strip()
            return {"success": False, "message": msg[:500], **extra}
    return {"success": True, "message": ok_message, **extra}


def _exec_ps(script: str, ok_message: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    extra = extra or {}
    ps = _powershell()
    if not ps:
        return {"success": False, "message": "PowerShell is required to manage local Windows users.", **extra}
    if not is_privileged():
        return {"success": False, "requires_terminal": True, "command": script,
                "message": "Run this in an elevated PowerShell window, then click Retry.", **extra}
    proc = _run([ps, "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script], timeout=120)
    if proc.returncode != 0:
        return {"success": False, "message": (proc.stderr or proc.stdout or "PowerShell failed").strip()[:500], **extra}
    return {"success": True, "message": ok_message, **extra}


# ----------------------------------------------------------------------
# Public operations
# ----------------------------------------------------------------------


def create_user(name: str, full_name: str = "", shell_access: bool = True) -> Dict[str, Any]:
    name = validate_username(name)
    if user_exists(name):
        raise ValueError(f"An OS account named '{name}' already exists on this server. Choose a different username.")
    comment = re.sub(r"[^A-Za-z0-9 ._@-]", "", full_name or "")[:60] or "CrossPanel sub-account"
    home = default_home(name)
    extra = {"username": name, "home": home}
    k = os_key()

    if k == "linux":
        shell = "/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh"
        if not shell_access:
            shell = shutil.which("nologin") or "/usr/sbin/nologin"
        cmds = [
            ["useradd", "--create-home", "--home-dir", home, "--shell", shell, "--comment", f"{comment} (CrossPanel)", "--user-group", name],
            ["passwd", "--lock", name],
            ["chmod", "750", home],
        ]
        return _exec(cmds, f"Created OS user '{name}' with home {home}.", extra)

    if k == "mac":
        pw = secrets.token_urlsafe(24)
        shell = "/bin/zsh" if shell_access else "/usr/bin/false"
        cmds = [
            ["sysadminctl", "-addUser", name, "-fullName", comment, "-password", pw, "-home", home, "-shell", shell],
            ["createhomedir", "-c", "-u", name],
            ["chmod", "750", home],
        ]
        # Never show a placeholder password someone might paste literally: the copied command makes
        # its own random one on the server. Nobody needs it; the panel signs in as the user from root.
        hint = ("sudo " + shlex.join(cmds[0][:6]) + ' "$(openssl rand -base64 24)" ' + shlex.join(cmds[0][7:])
                + " && " + _hint(cmds[1:]))
        return _exec(cmds, f"Created macOS user '{name}' with home {home}.", extra, hint=hint)

    pw = secrets.token_urlsafe(24) + "aA1!"
    script = (
        f"$pw = ConvertTo-SecureString {_ps_quote(pw)} -AsPlainText -Force; "
        f"New-LocalUser -Name {_ps_quote(name)} -Password $pw -FullName {_ps_quote(comment)} "
        f"-Description 'CrossPanel sub-account' -PasswordNeverExpires -UserMayNotChangePassword | Out-Null; "
        f"New-Item -ItemType Directory -Force -Path {_ps_quote(home)} | Out-Null; "
        f"icacls {_ps_quote(home)} /inheritance:r /grant:r \"${{env:COMPUTERNAME}}\\{name}:(OI)(CI)F\" "
        f"/grant:r 'Administrators:(OI)(CI)F' /grant:r 'SYSTEM:(OI)(CI)F' | Out-Null"
    )
    res = _exec_ps(script, f"Created Windows user '{name}' with home {home}.", extra)
    if res.get("requires_terminal"):
        # The copied script generates its own random password; no placeholder to paste by mistake.
        gen = "([Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(24)) + 'aA1!')"
        res["command"] = script.replace(f"ConvertTo-SecureString {_ps_quote(pw)}", f"ConvertTo-SecureString {gen}")
    return res


def set_enabled(name: str, enabled: bool) -> Dict[str, Any]:
    _assert_managed(name)
    k = os_key()
    verb = "Unlocked" if enabled else "Locked"
    if k == "linux":
        # Expiring the account also blocks SSH keys and su; the password stays locked either way.
        return _exec([["usermod", "--expiredate", "" if enabled else "1", name]], f"{verb} OS user '{name}'.")
    if k == "mac":
        return _exec([["pwpolicy", "-u", name, "enableuser" if enabled else "disableuser"]], f"{verb} macOS user '{name}'.")
    cmd = "Enable-LocalUser" if enabled else "Disable-LocalUser"
    return _exec_ps(f"{cmd} -Name {_ps_quote(name)}", f"{verb} Windows user '{name}'.")


def delete_user(name: str, remove_home: bool = False, home: str = "") -> Dict[str, Any]:
    _assert_managed(name)
    if not user_exists(name):
        return {"success": True, "message": f"OS user '{name}' no longer exists."}
    k = os_key()
    if k == "linux":
        userdel = ["userdel"] + (["--remove"] if remove_home else []) + [name]
        if is_privileged():
            subprocess.run(["pkill", "-KILL", "-u", name], capture_output=True)  # end the user's processes first
        return _exec([userdel], f"Deleted OS user '{name}'" + (" and its home folder." if remove_home else "; home folder kept."),
                     hint=f"sudo pkill -KILL -u {name}; " + _hint([userdel]))
    if k == "mac":
        cmd = ["sysadminctl", "-deleteUser", name] + ([] if remove_home else ["-keepHome"])
        return _exec([cmd], f"Deleted macOS user '{name}'" + (" and its home folder." if remove_home else "; home folder kept."))
    script = f"Remove-LocalUser -Name {_ps_quote(name)}"
    if remove_home and home:
        script += f"; Remove-Item -Recurse -Force -LiteralPath {_ps_quote(home)} -ErrorAction SilentlyContinue"
    return _exec_ps(script, f"Deleted Windows user '{name}'.")


def set_shell(name: str, shell_access: bool) -> Dict[str, Any]:
    """Give or take away a login shell (also covers SSH keys the customer might add)."""
    _assert_managed(name)
    k = os_key()
    if k == "linux":
        shell = ("/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh") if shell_access else (shutil.which("nologin") or "/usr/sbin/nologin")
        return _exec([["usermod", "--shell", shell, name]], f"Shell for '{name}' set to {shell}.")
    if k == "mac":
        shell = "/bin/zsh" if shell_access else "/usr/bin/false"
        return _exec([["dscl", ".", "-create", f"/Users/{name}", "UserShell", shell]], f"Shell for '{name}' set to {shell}.")
    return {"success": True, "message": "Windows accounts have no login shell setting."}


def status(name: str) -> Dict[str, Any]:
    """Live state of a recorded account (exists / home / uid) for the admin UI."""
    if not name:
        return {"exists": False}
    if os_key() == "windows":
        return {"exists": user_exists(name), "home": default_home(name)}
    info = get_posix_user(name)
    if not info:
        return {"exists": False}
    return {"exists": True, "uid": info["uid"], "home": info["home"], "shell": info["shell"]}


def terminal_argv(name: str) -> Optional[List[str]]:
    """A login shell as the user. Root is never asked for a password by runuser / su."""
    if os_key() == "windows":
        return None
    runuser = shutil.which("runuser")
    if runuser:
        return [runuser, "-l", name]
    su = shutil.which("su") or "/usr/bin/su"
    return [su, "-l", name]
