"""Dedicated Sub-Account-only API group (/api/sub-account/*).

All routes in this router are grouped under the OpenAPI tag "Sub Account API"
in Swagger UI (/docs) and strictly restricted to active SubAccount users via
`require_sub_account`.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.auth_controller import require_sub_account
from app.controllers import (
    database_controller,
    deploy_controller,
    file_controller,
    sub_account_controller,
    website_controller,
)
from app.db.database import get_db
from app.models.user import User

router = APIRouter(
    prefix="/sub-account",
    tags=["Sub Account API"],
    dependencies=[Depends(require_sub_account)],
)


# ─────────────────────────────────────────────────────────────────────────────
# Profile, Quotas & Scoped Workspace Search
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/me", summary="Get my sub-account profile & allocated resources")
async def sub_get_me(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    return await sub_account_controller.get_my_sub_account(current_user=current_user, db=db)


@router.get("/quotas", summary="Get live quota usage & remaining limits")
async def sub_get_quotas(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    me = await sub_account_controller.get_my_sub_account(current_user=current_user, db=db)
    acc = me["account"]
    resources = me["allocated_resources"]
    used_deployments = int(acc.get("usedDeployments", 0))
    limit_deployments = int(acc.get("deployments", 2))
    used_sites = sum(1 for r in resources if r.get("type") == "Website")
    limit_sites = int(acc.get("sites", 0))
    used_dbs = sum(1 for r in resources if r.get("type") == "Database")
    limit_dbs = int(acc.get("databases", 0))
    used_disk = float(acc.get("usedDisk", 0))
    limit_disk = float(acc.get("disk", 0))
    used_traffic = float(acc.get("usedTraffic", 0))
    limit_traffic = float(acc.get("traffic", 0))

    return {
        "account": {"id": acc["id"], "name": acc["name"], "email": acc["email"], "enabled": acc["enabled"]},
        "deployments": {
            "used": used_deployments,
            "limit": limit_deployments,
            "remaining": max(0, limit_deployments - used_deployments),
        },
        "websites": {
            "used": used_sites,
            "limit": limit_sites,
            "remaining": max(0, limit_sites - used_sites),
        },
        "databases": {
            "used": used_dbs,
            "limit": limit_dbs,
            "remaining": max(0, limit_dbs - used_dbs),
        },
        "disk_gb": {
            "used": used_disk,
            "limit": limit_disk,
            "remaining": max(0.0, round(limit_disk - used_disk, 2)),
        },
        "traffic_gb": {
            "used": used_traffic,
            "limit": limit_traffic,
            "remaining": max(0.0, round(limit_traffic - used_traffic, 2)),
        },
    }


@router.get("/search", summary="Search only my deployments, websites, and databases")
async def sub_search_workspace(
    q: str = Query("", description="Case-insensitive search query"),
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    needle = (q or "").strip().lower()
    deployments = await deploy_controller.list_deployed_apps(current_user=current_user, db=db)
    websites = await website_controller.list_websites(current_user=current_user, db=db)
    databases = await database_controller.list_databases(include_system=False, current_user=current_user, db=db)

    if needle:
        deployments = [
            d for d in deployments
            if needle in f"{d.get('name', '')} {d.get('domain', '')} {d.get('runtime', '')}".lower()
        ]
        websites = [
            w for w in websites
            if needle in f"{w.get('domain', '')} {w.get('sourceApp', '')} {w.get('runtime', '')}".lower()
        ]
        databases = [
            d for d in databases
            if needle in f"{d.get('name', '')} {d.get('engine', '')} {d.get('user', '')}".lower()
        ]

    return {
        "query": q,
        "deployments": deployments,
        "websites": websites,
        "databases": databases,
        "total": len(deployments) + len(websites) + len(databases),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Deployments (Scoped & Quota-Enforced)
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/deployments", summary="List my deployed applications")
async def sub_list_deployments(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.list_deployed_apps(current_user=current_user, db=db)


@router.get("/deployments/history", summary="List build & deploy history for my projects")
async def sub_list_deployment_history(
    app_id: Optional[int] = None,
    limit: int = 50,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.list_deployment_history(
        app_id=app_id,
        limit=limit,
        current_user=current_user,
        db=db,
    )


@router.get("/deployments/{app_id}", summary="Get details for one of my deployments")
async def sub_get_deployment(
    app_id: int,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.get_deployed_app(app_id=app_id, current_user=current_user, db=db)


@router.post("/deployments/git", summary="Deploy a Git repository (enforces deployment quota)")
async def sub_deploy_git(
    req: deploy_controller.GitDeployRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.deploy_from_git(req=req, current_user=current_user, db=db)


@router.post("/deployments/upload-zip", summary="Deploy an uploaded ZIP archive (enforces deployment quota)")
async def sub_deploy_zip(
    name: str = Form(...),
    file: UploadFile = File(...),
    port: int = Form(3000),
    mode: str = Form("native"),
    runtime: str = Form("Static site"),
    runtime_version: str = Form("latest"),
    domain: str = Form(""),
    install_command: str = Form(""),
    build_command: str = Form(""),
    start_command: str = Form(""),
    output_directory: str = Form(""),
    env_vars: str = Form("{}"),
    async_mode: bool = Form(False),
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.deploy_from_zip(
        name=name,
        file=file,
        port=port,
        mode=mode,
        runtime=runtime,
        runtime_version=runtime_version,
        domain=domain,
        install_command=install_command,
        build_command=build_command,
        start_command=start_command,
        output_directory=output_directory,
        env_vars=env_vars,
        async_mode=async_mode,
        current_user=current_user,
        db=db,
    )


@router.post("/deployments/zip-url", summary="Deploy from a remote ZIP URL (enforces deployment quota)")
async def sub_deploy_zip_url(
    req: deploy_controller.ZipUrlDeployRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.deploy_from_zip_url(req=req, current_user=current_user, db=db)


@router.post("/deployments/{app_id}/redeploy", summary="Redeploy one of my projects")
async def sub_redeploy(
    app_id: int,
    async_mode: bool = Query(False),
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.redeploy_app(
        app_id=app_id,
        async_mode=async_mode,
        current_user=current_user,
        db=db,
    )


@router.post("/deployments/{app_id}/{action}", summary="Start, stop, or restart one of my deployments")
async def sub_control_deployment(
    app_id: int,
    action: str,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.control_app(
        app_id=app_id,
        action=action,
        current_user=current_user,
        db=db,
    )


@router.put("/deployments/{app_id}/settings", summary="Update settings for one of my deployments")
async def sub_update_deployment_settings(
    app_id: int,
    req: deploy_controller.ProjectSettingsUpdateRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.update_app_settings(
        app_id=app_id,
        req=req,
        current_user=current_user,
        db=db,
    )


@router.put("/deployments/{app_id}/env", summary="Update .env variables for one of my deployments")
async def sub_update_deployment_env(
    app_id: int,
    req: deploy_controller.ProjectEnvUpdateRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.update_app_env(
        app_id=app_id,
        req=req,
        current_user=current_user,
        db=db,
    )


@router.get("/deployments/{app_id}/logs", summary="Get build & runtime logs for one of my deployments")
async def sub_get_deployment_logs(
    app_id: int,
    lines: int = 120,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.get_app_logs(
        app_id=app_id,
        lines=lines,
        current_user=current_user,
        db=db,
    )


@router.delete("/deployments/{app_id}", summary="Delete one of my deployments & release quota slot")
async def sub_delete_deployment(
    app_id: int,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.delete_app(app_id=app_id, current_user=current_user, db=db)


@router.get("/git-providers", summary="List my isolated GitHub / GitLab connections")
async def sub_list_git_providers(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.list_git_providers(current_user=current_user, db=db)


@router.post("/git-providers/connect", summary="Connect my personal GitHub / GitLab PAT")
async def sub_connect_git_provider(
    req: deploy_controller.GitProviderConnectRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.connect_git_provider(req=req, current_user=current_user, db=db)


@router.delete("/git-providers/{conn_id}", summary="Disconnect one of my Git accounts")
async def sub_disconnect_git_provider(
    conn_id: int,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await deploy_controller.disconnect_git_provider(conn_id=conn_id, current_user=current_user, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# Websites & Custom Domain DNS (Scoped & Quota-Enforced)
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/websites", summary="List my websites & connected domains")
async def sub_list_websites(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.list_websites(current_user=current_user, db=db)


@router.get("/websites/dns-info", summary="Get copyable A & CNAME records + live DNS verification")
async def sub_get_dns_info(
    domain: str = Query("", description="Custom domain to inspect (e.g. example.com or app.example.com)"),
    current_user: User = Depends(require_sub_account),
):
    return await website_controller.get_domain_dns_setup_info(domain=domain, _user=current_user)


@router.post("/websites", summary="Create a website or connect a domain to my deployment (enforces site quota)")
async def sub_create_website(
    payload: website_controller.WebsitePayload,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.create_website(payload=payload, current_user=current_user, db=db)


@router.put("/websites/{site_id}", summary="Update settings for one of my websites")
async def sub_update_website(
    site_id: int,
    payload: website_controller.WebsitePayload,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.update_website(
        site_id=site_id,
        payload=payload,
        current_user=current_user,
        db=db,
    )


@router.post("/websites/{site_id}/connect-domain", summary="Bind & verify custom domain DNS on my website")
async def sub_connect_domain(
    site_id: int,
    payload: Dict[str, Any],
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.connect_domain(
        site_id=site_id,
        payload=payload,
        current_user=current_user,
        db=db,
    )


@router.post("/websites/{site_id}/issue-ssl", summary="Issue Free SSL certificate for my website")
async def sub_issue_ssl(
    site_id: int,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.issue_website_ssl(site_id=site_id, current_user=current_user, db=db)


@router.post("/websites/{site_id}/toggle", summary="Start or stop one of my websites")
async def sub_toggle_website(
    site_id: int,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.toggle_website(site_id=site_id, current_user=current_user, db=db)


@router.get("/websites/{site_id}/logs", summary="View logs for one of my websites")
async def sub_get_website_logs(
    site_id: int,
    lines: int = 150,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.get_website_logs(
        site_id=site_id,
        lines=lines,
        current_user=current_user,
        db=db,
    )


@router.delete("/websites/{site_id}", summary="Delete one of my websites & release quota slot")
async def sub_delete_website(
    site_id: int,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await website_controller.delete_website(site_id=site_id, current_user=current_user, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# Databases & Backups (Scoped & Quota-Enforced)
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/databases", summary="List my databases & connection URIs")
async def sub_list_databases(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.list_databases(include_system=False, current_user=current_user, db=db)


@router.get("/databases/engines", summary="List installed database engines available to create")
async def sub_list_installed_database_engines(
    _current_user: User = Depends(require_sub_account),
) -> List[Dict[str, Any]]:
    all_engines = await database_controller.list_database_engines()
    return [
        {
            "name": e["name"],
            "canonical_name": e["canonical_name"],
            "category": e["category"],
            "version": e.get("version", ""),
            "status": e.get("status", ""),
            "port": e.get("port", 0),
            "installed": True,
            "has_saved_admin_password": bool(e.get("has_saved_admin_password", False)),
        }
        for e in all_engines
        if e.get("installed") and e.get("canonical_name") != "redis"
    ]


@router.post("/databases", summary="Create a new database & user (enforces database quota)")
async def sub_create_database(
    req: database_controller.CreateDatabaseRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.create_database(req=req, current_user=current_user, db=db)


@router.delete("/databases/{db_name}", summary="Delete one of my databases & release quota slot")
async def sub_delete_database(
    db_name: str,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.delete_database(db_name=db_name, current_user=current_user, db=db)


@router.post("/databases/{db_name}/backup", summary="Create a backup snapshot of my database")
async def sub_backup_database(
    db_name: str,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.create_database_backup(
        db_name=db_name,
        storage_connection_id=None,
        remote_path="",
        current_user=current_user,
        db=db,
    )


@router.get("/databases/backups", summary="List backup snapshots for my databases")
async def sub_list_database_backups(
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.list_backups(current_user=current_user, db=db)


@router.get("/databases/backups/{filename}/download", summary="Download one of my database backup SQL files")
async def sub_download_database_backup(
    filename: str,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.download_backup(filename=filename, current_user=current_user, db=db)


@router.post("/databases/auto-login", summary="One-click phpMyAdmin / Adminer sign-in for my database")
async def sub_database_auto_login(
    req: database_controller.AutoLoginRequest,
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await database_controller.auto_login_database_panel(req=req, current_user=current_user, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# Sandboxed File Access
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/files/list", summary="List files within my allocated website directories")
async def sub_list_files(
    path: Optional[str] = Query("", description="Directory path inside your allocated website root"),
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await file_controller.list_directory(path=path, current_user=current_user, db=db)


@router.get("/files/read", summary="Read a file inside my allocated website directories")
async def sub_read_file(
    path: str = Query(..., description="File path inside your allocated website root"),
    current_user: User = Depends(require_sub_account),
    db: AsyncSession = Depends(get_db),
):
    return await file_controller.read_file(path=path, current_user=current_user, db=db)
