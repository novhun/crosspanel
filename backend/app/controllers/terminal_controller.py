from typing import Optional
from fastapi import APIRouter, Query, WebSocket, status
from app.services.auth_service import AuthService
from app.services.log_service import append_panel_log
from app.services.terminal_service import TerminalSessionManager

router = APIRouter(prefix="/terminal", tags=["Web Terminal"])


@router.websocket("/ws")
async def websocket_terminal_endpoint(
    websocket: WebSocket,
    cols: int = Query(80, ge=20, le=500),
    rows: int = Query(24, ge=5, le=200),
    cwd: str = Query("", description="Initial working directory"),
    token: Optional[str] = Query(None, description="JWT auth token"),
):
    client_ip = websocket.client.host if websocket.client else "127.0.0.1"
    payload = AuthService.decode_jwt_token(token) if token else None
    if not payload or "sub" not in payload:
        append_panel_log("Terminal", "web-terminal/auth", f"Rejected unauthorized terminal WebSocket from {client_ip}", "Warning")
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    username = payload.get("sub", "user")
    append_panel_log("Terminal", "web-terminal/session", f"Opened PTY session for '{username}' from {client_ip} ({cols}x{rows}, cwd={cwd or '~'})", "Info")
    try:
        await TerminalSessionManager.handle_websocket(websocket, cols=cols, rows=rows, cwd=cwd)
    finally:
        append_panel_log("Terminal", "web-terminal/session", f"Closed PTY session for '{username}' from {client_ip}", "Info")
