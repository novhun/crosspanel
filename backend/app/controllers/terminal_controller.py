import os
import re
from typing import List, Optional
from fastapi import APIRouter, Query, WebSocket, status
from app.db.database import AsyncSessionLocal
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.docker_service import DockerService
from app.services.log_service import append_panel_log
from app.services.sub_account_guard import is_sub_account
from app.services.terminal_service import TerminalSessionManager

router = APIRouter(prefix="/terminal", tags=["Web Terminal"])

_CONTAINER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_ALLOWED_CONTAINER_SHELLS = {"", "auto", "/bin/bash", "/bin/sh", "/bin/ash", "/bin/zsh", "bash", "sh", "ash", "zsh"}


async def _may_open_terminal(payload: Optional[dict]) -> bool:
    """A terminal is a shell on the host: active staff only, and never a half-finished 2FA sign-in."""
    if not payload or payload.get("purpose") == "2fa_login":
        return False
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return False
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
    return bool(user and user.status == "active" and not is_sub_account(user))


@router.websocket("/ws")
async def websocket_terminal_endpoint(
    websocket: WebSocket,
    cols: int = Query(80, ge=20, le=500),
    rows: int = Query(24, ge=5, le=200),
    cwd: str = Query("", description="Initial working directory"),
    container: str = Query("", description="Optional Docker container name or ID to exec into"),
    shell: str = Query("", description="Optional shell inside container (auto, /bin/bash, /bin/sh, /bin/ash)"),
    token: Optional[str] = Query(None, description="JWT auth token"),
):
    client_ip = websocket.client.host if websocket.client else "127.0.0.1"
    payload = AuthService.decode_jwt_token(token) if token else None
    if not await _may_open_terminal(payload):
        append_panel_log("Terminal", "web-terminal/auth", f"Rejected unauthorized terminal WebSocket from {client_ip}", "Warning")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    username = payload.get("sub", "user")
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
