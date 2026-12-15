from contextlib import asynccontextmanager
import functools
import os
import subprocess
import time
from typing import Optional


def _suppress_windows_console_windows() -> None:
    """Prevent console windows from flashing when spawning child processes on Windows."""
    if os.name != "nt":
        return
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not create_no_window:
        return
    orig_init = subprocess.Popen.__init__
    if getattr(orig_init, "_crosspanel_no_window_patched", False):
        return

    conflict_mask = (
        create_no_window
        | getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
    )

    @functools.wraps(orig_init)
    def _patched_popen_init(self, *args, **kwargs):
        if len(args) > 13:
            flags = args[13] or 0
            if (flags & conflict_mask) == 0:
                args = args[:13] + (flags | create_no_window,) + args[14:]
        else:
            flags = kwargs.get("creationflags", 0) or 0
            if (flags & conflict_mask) == 0:
                kwargs["creationflags"] = flags | create_no_window
        return orig_init(self, *args, **kwargs)

    _patched_popen_init._crosspanel_no_window_patched = True
    subprocess.Popen.__init__ = _patched_popen_init


_suppress_windows_console_windows()
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from app.core.config import settings
from app.db.database import init_db, AsyncSessionLocal
from app.services.auth_service import AuthService
from app.services.log_service import append_panel_log
from app.controllers import (
    system_controller,
    service_controller,
    deploy_controller,
    tunnel_controller,
    database_controller,
    automation_controller,
    file_controller,
    terminal_controller,
    docker_controller,
    auth_controller,
    user_controller,
    ftp_controller,
    task_controller,
    website_controller,
    sub_account_controller,
    sub_account_portal_controller,
    cloud_controller,
    dns_controller,
    waf_controller,
    ai_controller,
    cron_controller,
    backup_controller,
    storage_controller,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize Database & Install `csp` CLI
    await init_db()
    async with AsyncSessionLocal() as session:
        await AuthService.ensure_default_admin(session)
        try:
            from app.services.storage_service import StorageService
            await StorageService.load_from_db(session)
        except Exception:
            pass
    try:
        from app.services.CLI.installer import install_cli_global
        install_cli_global()
    except Exception:
        pass
    append_panel_log("Panel", "crosspanel/startup", f"{settings.PROJECT_NAME} v{settings.VERSION} started on {settings.HOST_OS}", "Info")
    try:
        import asyncio
        from app.services.tunnel_service import TunnelService
        asyncio.create_task(TunnelService.auto_start_tunnels())
    except Exception:
        pass
    try:
        from app.services.cron_service import CronService
        CronService.start_scheduler()
    except Exception:
        pass
    try:
        from app.services.metrics_service import MetricsService
        MetricsService.start_collector()
    except Exception:
        pass
    yield
    # Shutdown logic
    try:
        from app.services.metrics_service import MetricsService
        await MetricsService.stop_collector()
    except Exception:
        pass
    try:
        from app.services.cron_service import CronService
        await CronService.stop_scheduler()
    except Exception:
        pass

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="CrossPanel All-in-One DevOps Control Panel API (Multi-OS: Linux, macOS, Windows)",
    openapi_tags=[
        {
            "name": "Sub Account API",
            "description": "Dedicated Sub-Account-only endpoints (/api/sub-account/*) strictly scoped to active SubAccount users with per-account quota enforcement for Deployments, Websites & Domain DNS, Databases, Backups, and Sandboxed Files.",
        },
    ],
    lifespan=lifespan,
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def panel_audit_log_middleware(request: Request, call_next):
    started = time.perf_counter()
    path = request.url.path
    method = request.method.upper()
    try:
        response = await call_next(request)
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        append_panel_log(
            "Panel",
            "api/error",
            f"{method} {path} -> 500 ({elapsed_ms}ms) unhandled {type(exc).__name__}: {exc}",
            "Error",
        )
        raise

    status_code = response.status_code
    should_log = (
        path.startswith(settings.API_PREFIX)
        and not path.startswith(f"{settings.API_PREFIX}/system/logs")
        and (method in ("POST", "PUT", "PATCH", "DELETE") or status_code >= 400)
    )
    if should_log:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        client_ip = request.client.host if request.client else "127.0.0.1"
        level = "Error" if status_code >= 500 else ("Warning" if status_code >= 400 else "Info")
        target_cat = "Panel"
        if path.startswith(f"{settings.API_PREFIX}/ftp"):
            target_cat = "FTP"
        elif path.startswith(f"{settings.API_PREFIX}/databases"):
            target_cat = "Database"
        append_panel_log(
            target_cat,
            f"api/{method.lower()}",
            f"{method} {path} -> {status_code} ({elapsed_ms}ms) from {client_ip}",
            level,
        )
    return response

# Include Routers
_auth_deps = [Depends(auth_controller.get_current_user)]
_staff_deps = [Depends(auth_controller.require_staff)]

app.include_router(auth_controller.router, prefix=settings.API_PREFIX)
app.include_router(system_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(service_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(deploy_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(deploy_controller.public_deploy_router, prefix=settings.API_PREFIX)
app.include_router(tunnel_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(database_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(automation_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(file_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(terminal_controller.router, prefix=settings.API_PREFIX)
app.include_router(docker_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(user_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(ftp_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(task_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(website_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(sub_account_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(sub_account_portal_controller.router, prefix=settings.API_PREFIX)
app.include_router(cloud_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(cloud_controller.public_cloud_router, prefix=settings.API_PREFIX)
app.include_router(dns_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(waf_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(ai_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(cron_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(backup_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(storage_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)

@app.get("/api/info", tags=["Health"])
async def api_info():
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "os": settings.HOST_OS,
        "target_os": settings.TARGET_OS,
        "docs_url": "/docs",
        "ui_enabled": _resolve_frontend_ui_dir() is not None,
        "open_source": "Free Forever & Open-Source",
        "app_env": settings.APP_ENV,
        "debug": bool(settings.DEBUG),
        "is_dev": settings.is_dev_mode,
        "show_demo_accounts": settings.show_demo_accounts,
    }


@app.get("/healthz", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "host_os": settings.HOST_OS,
    }


# ---------------------------------------------------------------------------
# Built-in Frontend UI Serving (Single-Port Mode on http://localhost:8000/)
# ---------------------------------------------------------------------------
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_PROJECT_ROOT = os.path.abspath(os.path.join(_BACKEND_DIR, ".."))
_RESERVED_BACKEND_PREFIXES = ("api", "docs", "redoc", "openapi.json", "healthz")


def _resolve_frontend_ui_dir() -> Optional[str]:
    candidates = [
        os.environ.get("CROSSPANEL_UI_DIR") or "",
        os.path.join(_PROJECT_ROOT, "frontend", ".output", "public"),
        os.path.join(_PROJECT_ROOT, "frontend", "dist", "client"),
        os.path.join(_PROJECT_ROOT, "frontend", "dist"),
        os.path.join(_BACKEND_DIR, "static"),
    ]
    for directory in candidates:
        if not directory or not os.path.isdir(directory):
            continue
        if os.path.isfile(os.path.join(directory, "index.html")):
            return directory
        assets_dir = os.path.join(directory, "assets")
        if os.path.isdir(assets_dir):
            if any(
                name.startswith("index-") and name.endswith(".js")
                for name in os.listdir(assets_dir)
            ):
                return directory
    return None


def _build_spa_shell_html(ui_dir: str) -> Optional[str]:
    index_html = os.path.join(ui_dir, "index.html")
    if os.path.isfile(index_html):
        with open(index_html, "r", encoding="utf-8") as f:
            return f.read()

    assets_dir = os.path.join(ui_dir, "assets")
    if not os.path.isdir(assets_dir):
        return None

    files = sorted(os.listdir(assets_dir))
    entry_js = next((f for f in files if f.startswith("index-") and f.endswith(".js")), None)
    if not entry_js:
        return None
    styles_css = next((f for f in files if f.startswith("styles-") and f.endswith(".css")), None)
    style_tag = f'<link rel="stylesheet" href="/assets/{styles_css}"/>' if styles_css else ""

    tsr_bootstrap = (
        "<script>"
        "window.$_TSR={"
        "t:new Map(),"
        "buffer:[],"
        "initialized:false,"
        "h:function(){},"
        "router:{"
        "manifest:{routes:{__root__:{preloads:[],assets:[]}}},"
        "matches:[]"
        "}"
        "};"
        "</script>"
    )

    return (
        "<!DOCTYPE html>"
        '<html lang="en" class="dark">'
        "<head>"
        '<meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
        f"<title>{settings.PROJECT_NAME} — All-in-One DevOps Workspace</title>"
        '<meta name="description" content="Open-source, cross-platform control panel for Linux, macOS and Windows."/>'
        f"{style_tag}"
        '<link rel="icon" href="/favicon.ico" type="image/x-icon"/>'
        '<link rel="preconnect" href="https://fonts.googleapis.com"/>'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700&family=Sora:wght@500;600;700&family=JetBrains+Mono:wght@400;600&display=swap"/>'
        f"{tsr_bootstrap}"
        "</head>"
        "<body>"
        f'<script type="module" async src="/assets/{entry_js}"></script>'
        "</body>"
        "</html>"
    )


def _serve_frontend_response(full_path: str = ""):
    ui_dir = _resolve_frontend_ui_dir()
    if not ui_dir:
        return {
            "name": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "os": settings.HOST_OS,
            "target_os": settings.TARGET_OS,
            "docs_url": "/docs",
            "ui_status": "Frontend not built yet. Run `cd frontend && npm run build` to serve UI on port 8000.",
            "open_source": "Free Forever & Open-Source",
        }

    cleaned = full_path.lstrip("/")
    if cleaned:
        real_ui_dir = os.path.realpath(ui_dir)
        candidate = os.path.realpath(os.path.join(real_ui_dir, cleaned))
        if (
            os.path.commonpath([real_ui_dir, candidate]) == real_ui_dir
            and os.path.isfile(candidate)
        ):
            headers = (
                {"Cache-Control": "public, max-age=31536000, immutable"}
                if cleaned.startswith("assets/")
                else {"Cache-Control": "public, max-age=3600"}
            )
            return FileResponse(candidate, headers=headers)
        # Missing static asset (e.g., /assets/missing.js) should return 404, not HTML
        if cleaned.startswith("assets/") or "." in os.path.basename(cleaned):
            raise HTTPException(status_code=404, detail="Static asset not found")

    html = _build_spa_shell_html(ui_dir)
    if not html:
        raise HTTPException(status_code=404, detail="Frontend entry bundle not found")
    return HTMLResponse(content=html, headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
async def serve_frontend_root():
    return _serve_frontend_response("")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_frontend_spa(full_path: str):
    first_segment = full_path.lstrip("/").split("/", 1)[0]
    if first_segment in _RESERVED_BACKEND_PREFIXES:
        raise HTTPException(status_code=404, detail="Not Found")
    return _serve_frontend_response(full_path)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        reload_dirs=["app"],
        reload_excludes=["data/*"],
    )
