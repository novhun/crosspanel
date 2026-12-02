from typing import Optional
from fastapi import APIRouter, Query, WebSocket, status
from app.services.auth_service import AuthService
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
    payload = AuthService.decode_jwt_token(token) if token else None
    if not payload or "sub" not in payload:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await TerminalSessionManager.handle_websocket(websocket, cols=cols, rows=rows, cwd=cwd)
