import json
import os
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.controllers.auth_controller import get_current_user, require_admin
from app.db.database import get_db
from app.models.settings import DeployedApp, ManagedDatabase, SubAccount, SystemSetting, Website
from app.models.user import User
from app.services.auth_service import AuthService

router = APIRouter(prefix="/sub-accounts", tags=["Sub-Account Management"])


class SubAccountPayload(BaseModel):
    name: str
    email: str
    password: Optional[str] = None
    enabled: bool = True
    disk: int = 10
    traffic: int = 50
    sites: int = 2
    databases: int = 2
    deployments: Optional[int] = None
    usedDisk: float = 0
    usedTraffic: float = 0
    resources: List[str] = []


async def _load_sub_account_limits(db: AsyncSession) -> Dict[str, int]:
    res = await db.execute(
        select(SystemSetting).where(
            SystemSetting.key.in_(["sub_account_default_deployments", "sub_account_max_limit"])
        )
    )
    kv = {r.key: r.value for r in res.scalars().all()}
    try:
        default_deployments = max(0, int(kv.get("sub_account_default_deployments", "2") or 2))
    except (TypeError, ValueError):
        default_deployments = 2
    try:
        max_sub_accounts = max(1, int(kv.get("sub_account_max_limit", "100") or 100))
    except (TypeError, ValueError):
        max_sub_accounts = 100
    return {
        "default_deployments": default_deployments,
        "max_sub_accounts": max_sub_accounts,
    }


def _is_deployment_app(app: DeployedApp) -> bool:
    tpl = (app.template_name or "").lower()
    if tpl in ("git-repo", "zip-upload", "custom", "custom-compose"):
        return True
    if app.source_url and ("://" in app.source_url or app.source_url.startswith("zip:")):
        return True
    return False


def _dir_size_gb(path: str) -> float:
    if not path or not os.path.isdir(path):
        return 0.0
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
    except Exception:
        pass
    return round(total / (1024 ** 3), 2)


def _serialize_sub_account(
    row: SubAccount,
    site_roots: Dict[str, str],
    deployment_names: Optional[set] = None,
    default_deployments: int = 2,
) -> Dict[str, Any]:
    try:
        resources = json.loads(row.resources or "[]")
        if not isinstance(resources, list):
            resources = []
    except Exception:
        resources = []

    calc_disk = sum(_dir_size_gb(site_roots[r]) for r in resources if r in site_roots)
    used_disk = round(calc_disk if calc_disk > 0 else float(row.used_disk or 0), 2)
    dep_limit = int(row.deployments) if row.deployments is not None else default_deployments
    used_deployments = len([r for r in resources if r in deployment_names]) if deployment_names is not None else 0

    return {
        "id": row.id,
        "name": row.name,
        "email": row.email,
        "enabled": bool(row.enabled),
        "disk": int(row.disk or 0),
        "traffic": int(row.traffic or 0),
        "sites": int(row.sites or 0),
        "databases": int(row.databases or 0),
        "deployments": max(0, dep_limit),
        "usedDeployments": used_deployments,
        "usedDisk": used_disk,
        "usedTraffic": float(row.used_traffic or 0),
        "resources": resources,
    }


@router.get("/me")
async def get_my_sub_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    acc_q = await db.execute(select(SubAccount).where(SubAccount.email == current_user.email.lower()))
    acc = acc_q.scalar_one_or_none()
    if not acc:
        raise HTTPException(status_code=404, detail="Sub-account profile not found for this user.")

    limits = await _load_sub_account_limits(db)
    websites_q = await db.execute(select(Website).order_by(Website.domain.asc()))
    websites = websites_q.scalars().all()
    dbs_q = await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.name.asc()))
    databases = dbs_q.scalars().all()
    apps_q = await db.execute(select(DeployedApp).order_by(DeployedApp.name.asc()))
    deploy_apps = [a for a in apps_q.scalars().all() if _is_deployment_app(a)]
    deploy_name_set = {a.name for a in deploy_apps}

    site_roots: Dict[str, str] = {w.domain: (w.root or "") for w in websites}
    serialized = _serialize_sub_account(
        acc,
        site_roots,
        deployment_names=deploy_name_set,
        default_deployments=limits["default_deployments"],
    )
    alloc_set = set(serialized["resources"])

    allocated_resources: List[Dict[str, str]] = []
    for w in websites:
        if w.domain in alloc_set:
            allocated_resources.append({"name": w.domain, "type": "Website"})
    for d in databases:
        if d.name in alloc_set:
            allocated_resources.append({"name": d.name, "type": "Database"})
    for a in deploy_apps:
        if a.name in alloc_set:
            allocated_resources.append({"name": a.name, "type": "Deployment"})

    return {
        "account": serialized,
        "allocated_resources": allocated_resources,
    }


@router.get("")
async def list_sub_accounts(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    limits = await _load_sub_account_limits(db)
    websites_q = await db.execute(select(Website).order_by(Website.domain.asc()))
    websites = websites_q.scalars().all()
    dbs_q = await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.name.asc()))
    databases = dbs_q.scalars().all()
    apps_q = await db.execute(select(DeployedApp).order_by(DeployedApp.name.asc()))
    deploy_apps = [a for a in apps_q.scalars().all() if _is_deployment_app(a)]
    deploy_name_set = {a.name for a in deploy_apps}

    available_resources: List[Dict[str, str]] = []
    site_roots: Dict[str, str] = {}
    for w in websites:
        available_resources.append({"name": w.domain, "type": "Website"})
        site_roots[w.domain] = w.root or ""
    for d in databases:
        available_resources.append({"name": d.name, "type": "Database"})
    for a in deploy_apps:
        available_resources.append({"name": a.name, "type": "Deployment"})

    acc_q = await db.execute(select(SubAccount).order_by(SubAccount.id.desc()))
    accounts = [
        _serialize_sub_account(
            a,
            site_roots,
            deployment_names=deploy_name_set,
            default_deployments=limits["default_deployments"],
        )
        for a in acc_q.scalars().all()
    ]

    return {
        "accounts": accounts,
        "available_resources": available_resources,
        "max_sub_accounts": limits["max_sub_accounts"],
        "default_deployments": limits["default_deployments"],
    }


@router.post("")
async def create_sub_account(
    payload: SubAccountPayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    limits = await _load_sub_account_limits(db)
    existing_all = (await db.execute(select(SubAccount))).scalars().all()
    if len(existing_all) >= limits["max_sub_accounts"]:
        raise HTTPException(
            status_code=400,
            detail=f"Sub-account limit reached ({len(existing_all)} / {limits['max_sub_accounts']}). Adjust the limit in Settings.",
        )

    email = payload.email.strip().lower()
    dup = await db.execute(select(SubAccount).where(SubAccount.email == email))
    if dup.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This email already has a sub-account.")

    dep_quota = (
        max(0, int(payload.deployments))
        if payload.deployments is not None
        else limits["default_deployments"]
    )
    row = SubAccount(
        name=payload.name.strip(),
        email=email,
        enabled=payload.enabled,
        disk=payload.disk,
        traffic=payload.traffic,
        sites=payload.sites,
        databases=payload.databases,
        deployments=dep_quota,
        used_disk=int(payload.usedDisk),
        used_traffic=int(payload.usedTraffic),
        resources=json.dumps(payload.resources or []),
    )
    db.add(row)

    # Also create or sync a real User account so the sub-account can sign in at /login
    if payload.password and len(payload.password) >= 6:
        u_q = await db.execute(select(User).where((User.email == email) | (User.username == email)))
        u = u_q.scalar_one_or_none()
        if u:
            u.display_name = payload.name.strip()
            u.password_hash = AuthService.hash_password(payload.password)
            u.status = "active" if payload.enabled else "disabled"
        else:
            db.add(User(
                username=email,
                email=email,
                display_name=payload.name.strip(),
                password_hash=AuthService.hash_password(payload.password),
                role="SubAccount",
                status="active" if payload.enabled else "disabled",
            ))

    await db.commit()
    await db.refresh(row)
    return _serialize_sub_account(row, {}, default_deployments=limits["default_deployments"])


@router.put("/{account_id}")
async def update_sub_account(
    account_id: int,
    payload: SubAccountPayload,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(SubAccount, account_id)
    if not row:
        raise HTTPException(status_code=404, detail="Sub-account not found")

    email = payload.email.strip().lower()
    dup = await db.execute(select(SubAccount).where(SubAccount.email == email, SubAccount.id != account_id))
    if dup.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="This email already has a sub-account.")

    limits = await _load_sub_account_limits(db)
    old_email = row.email
    row.name = payload.name.strip()
    row.email = email
    row.enabled = payload.enabled
    row.disk = payload.disk
    row.traffic = payload.traffic
    row.sites = payload.sites
    row.databases = payload.databases
    if payload.deployments is not None:
        row.deployments = max(0, int(payload.deployments))
    row.resources = json.dumps(payload.resources or [])

    u_q = await db.execute(select(User).where((User.email == old_email) | (User.email == email)))
    u = u_q.scalar_one_or_none()
    if u:
        u.email = email
        u.display_name = payload.name.strip()
        u.status = "active" if payload.enabled else "disabled"
        if payload.password and len(payload.password) >= 6:
            u.password_hash = AuthService.hash_password(payload.password)
    elif payload.password and len(payload.password) >= 6:
        db.add(User(
            username=email,
            email=email,
            display_name=payload.name.strip(),
            password_hash=AuthService.hash_password(payload.password),
            role="SubAccount",
            status="active" if payload.enabled else "disabled",
        ))

    await db.commit()
    await db.refresh(row)
    return _serialize_sub_account(row, {}, default_deployments=limits["default_deployments"])


@router.post("/{account_id}/toggle")
async def toggle_sub_account(
    account_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(SubAccount, account_id)
    if not row:
        raise HTTPException(status_code=404, detail="Sub-account not found")
    row.enabled = not bool(row.enabled)
    u_q = await db.execute(select(User).where(User.email == row.email))
    u = u_q.scalar_one_or_none()
    if u:
        u.status = "active" if row.enabled else "disabled"
    await db.commit()
    await db.refresh(row)
    return _serialize_sub_account(row, {})


@router.delete("/{account_id}")
async def delete_sub_account(
    account_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(SubAccount, account_id)
    if not row:
        raise HTTPException(status_code=404, detail="Sub-account not found")
    await db.delete(row)
    await db.commit()
    return {"success": True, "id": account_id}
