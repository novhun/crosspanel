import os
import re
from typing import List, Optional, Tuple
from fastapi import APIRouter, Query, WebSocket, status
from app.db.database import AsyncSessionLocal
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.docker_service import DockerService
from app.services.log_service import append_panel_log
from sqlalchemy.future import select
from app.models.settings import SubAccount
from app.services import os_user_service
from app.services.sub_account_guard import is_sub_account
from app.services.terminal_service import TerminalSessionManager

router = APIRouter(prefix="/terminal", tags=["Web Terminal"])

_CONTAINER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_ALLOWED_CONTAINER_SHELLS = {"", "auto", "/bin/bash", "/bin/sh", "/bin/ash", "/bin/zsh", "bash", "sh", "ash", "zsh"}


_ADMIN_ROLES = ("superadmin", "administrator", "admin")


async def _terminal_identity(payload: Optional[dict], as_sub_account: int = 0) -> Tuple[Optional[User], Optional[SubAccount]]:
    """Who may open a shell, and as which customer.

    Staff get a host shell. A sub-account gets a login shell as its own OS account only (never
    the panel's user); an administrator may open that same customer shell with `as_sub_account`.
    Half-finished 2FA sign-ins get nothing.
    """
    if not payload or payload.get("purpose") == "2fa_login":
        return None, None
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return None, None
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if not user or user.status != "active":
            return None, None
        sub: Optional[SubAccount] = None
        if is_sub_account(user):
            sub = (await db.execute(select(SubAccount).where(SubAccount.email == (user.email or "").lower()))).scalar_one_or_none()
            if not sub:
                return None, None
        elif as_sub_account:
            if (user.role or "").lower() not in _ADMIN_ROLES:
                return None, None
            sub = await db.get(SubAccount, as_sub_account)
            if not sub:
                return None, None
    return user, sub


def _customer_shell_problem(sub: SubAccount) -> str:
    if not sub.enabled:
        return "This account is disabled."
    if sub.os_user_status != "created" or not sub.os_username:
        return "No server user account has been created for this account yet. Ask your administrator."
    if not sub.os_terminal:
        return "Terminal access is turned off for this account. Ask your administrator."
    if os.name == "nt":
        return "Customer terminals are available on Linux and macOS servers only."
    if not os_user_service.is_privileged():
        return "CrossPanel must run as root to open a terminal as another user."
    if not os_user_service.get_posix_user(sub.os_username):
        return f"The server user '{sub.os_username}' no longer exists."
    return ""


@router.websocket("/ws")
async def websocket_terminal_endpoint(
    websocket: WebSocket,
    cols: int = Query(80, ge=20, le=500),
    rows: int = Query(24, ge=5, le=200),
    cwd: str = Query("", description="Initial working directory"),
    container: str = Query("", description="Optional Docker container name or ID to exec into"),
    shell: str = Query("", description="Optional shell inside container (auto, /bin/bash, /bin/sh, /bin/ash)"),
    token: Optional[str] = Query(None, description="JWT auth token"),
    as_sub_account: int = Query(0, ge=0, description="Admins: open the shell as this sub-account's OS user"),
):
    client_ip = websocket.client.host if websocket.client else "127.0.0.1"
    payload = AuthService.decode_jwt_token(token) if token else None
    user, sub = await _terminal_identity(payload, as_sub_account)
    if not user:
        append_panel_log("Terminal", "web-terminal/auth", f"Rejected unauthorized terminal WebSocket from {client_ip}", "Warning")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    username = payload.get("sub", "user")

    if sub is not None:
        # Customer shell: always the customer's own OS account, never a container or the panel user.
        problem = _customer_shell_problem(sub)
        argv = None if problem else os_user_service.terminal_argv(sub.os_username)
        if not argv and not problem:
            problem = "No way to start a shell as that user on this server."
        home = (os_user_service.get_posix_user(sub.os_username or "") or {}).get("home", "")
        append_panel_log("Terminal", "web-terminal/session",
                         f"{'Refused' if problem else 'Opened'} customer shell as OS user '{sub.os_username}' for '{username}' from {client_ip}",
                         "Warning" if problem else "Info")
        try:
            await TerminalSessionManager.handle_websocket(
                websocket, cols=cols, rows=rows, cwd=home, exec_argv=argv,
                error_notice=f"[CrossPanel] {problem}" if problem else "", clean_env=True,
            )
        finally:
            if not problem:
                append_panel_log("Terminal", "web-terminal/session", f"Closed customer shell '{sub.os_username}' for '{username}'", "Info")
        return

    clean_container = (container or "").strip()
    clean_shell = (shell or "").strip()
    exec_argv: Optional[List[str]] = None
    error_notice = ""

    if clean_container:
        if not _CONTAINER_NAME_RE.match(clean_container):
            error_notice = "[CrossPanel Docker] Invalid container identifier."
        elif clean_shell not in _ALLOWED_CONTAINER_SHELLS:
            error_notice = f"[CrossPanel Docker] Unsupported container shell '{clean_shell}'."
        else:
            docker_bin = DockerService.resolve_docker_bin()
            if not docker_bin:
                error_notice = "[CrossPanel Docker] Docker CLI not found on this host."
            else:
                state_res = await DockerService.run_cmd(
                    ["docker", "inspect", "-f", "{{.State.Running}}", clean_container],
                    timeout=5.0,
                )
                if not state_res.get("success"):
                    error_notice = f"[CrossPanel Docker] Container '{clean_container}' not found ({state_res.get('stderr') or 'inspect failed'})."
                elif (state_res.get("stdout") or "").strip().lower() != "true":
                    error_notice = f"[CrossPanel Docker] Container '{clean_container}' is not running. Start the container first."
                else:
                    tty_flags = ["-i"] if os.name == "nt" else ["-it"]
                    if clean_shell and clean_shell != "auto":
                        exec_argv = [docker_bin, "exec", *tty_flags, clean_container, clean_shell]
                    else:
                        exec_argv = [
                            docker_bin,
                            "exec",
                            *tty_flags,
                            clean_container,
                            "sh",
                            "-c",
                            "if command -v bash >/dev/null 2>&1; then exec bash; "
                            "elif command -v ash >/dev/null 2>&1; then exec ash; "
                            "else exec sh; fi",
                        ]

    target_desc = f"container={clean_container}" if clean_container else f"cwd={cwd or '~'}"
    append_panel_log("Terminal", "web-terminal/session", f"Opened PTY session for '{username}' from {client_ip} ({cols}x{rows}, {target_desc})", "Info")
    try:
        await TerminalSessionManager.handle_websocket(
            websocket,
            cols=cols,
            rows=rows,
            cwd=cwd,
            exec_argv=exec_argv,
            error_notice=error_notice,
        )
    finally:
        append_panel_log("Terminal", "web-terminal/session", f"Closed PTY session for '{username}' from {client_ip}", "Info")
