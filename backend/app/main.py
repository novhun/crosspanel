from contextlib import asynccontextmanager
import time
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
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
    cloud_controller,
    dns_controller,
    waf_controller,
    ai_controller,
    cron_controller,
    backup_controller,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Initialize Database & Install `csp` CLI
    await init_db()
    async with AsyncSessionLocal() as session:
        await AuthService.ensure_default_admin(session)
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
    yield
    # Shutdown logic
    try:
        from app.services.cron_service import CronService
        await CronService.stop_scheduler()
    except Exception:
        pass

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="CrossPanel All-in-One DevOps Control Panel API (Multi-OS: Linux, macOS, Windows)",
    lifespan=lifespan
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
app.include_router(system_controller.router, prefix=settings.API_PREFIX, dependencies=_auth_deps)
app.include_router(service_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(deploy_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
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
app.include_router(cloud_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(cloud_controller.public_cloud_router, prefix=settings.API_PREFIX)
app.include_router(dns_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(waf_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(ai_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(cron_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)
app.include_router(backup_controller.router, prefix=settings.API_PREFIX, dependencies=_staff_deps)

@app.get("/")
async def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "os": settings.HOST_OS,
        "target_os": settings.TARGET_OS,
        "docs_url": "/docs",
        "open_source": "Free Forever & Open-Source"
    }

@app.get("/healthz", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "name": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "host_os": settings.HOST_OS
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
