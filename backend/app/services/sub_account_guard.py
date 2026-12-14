"""Rules that keep one hosting customer (SubAccount) away from the host and from other customers.

A sub-account's resources are stored as plain names, so a name must never mean
two things: every new domain, project or database has to be unused by anyone else.
"""
import getpass
import json
import os
import re
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.models.settings import DeployedApp, ManagedDatabase, SubAccount, Website
from app.models.user import User

WEB_ROOT = "/var/www"
_DOMAIN_RE = re.compile(r"(?=.{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
# Folders in PROJECTS_DIR that the panel shares between everyone.
_RESERVED_PROJECTS = {"backups", "sqlite_dbs"}
_SYSTEM_DATABASES = {
    "mysql", "information_schema", "performance_schema", "sys", "postgres", "template0", "template1",
    "admin", "config", "local", "phpmyadmin", "crosspanel", "default",
}
_ADMIN_DB_USERS = {"root", "postgres", "mysql", "mariadb", "admin", "sys", "debian_sys_maint"}


def is_sub_account(user: Optional[User]) -> bool:
    return (getattr(user, "role", "") or "").lower() == "subaccount"


def resources_of(sub: Optional[SubAccount]) -> List[str]:
    try:
        items = json.loads((sub.resources if sub else None) or "[]")
    except ValueError:
        return []
    return [str(x) for x in items if str(x).strip()] if isinstance(items, list) else []


async def ensure_names_available(db: AsyncSession, sub: SubAccount, *names: Optional[str]) -> None:
    """Refuse a name that belongs to someone else as any kind of resource."""
    own = {r.lower() for r in resources_of(sub)}
    for name in names:
        key = (name or "").strip().lower()
        if not key or key in own:
            continue
        taken = False
        for query in (
            select(Website.id).where(func.lower(Website.domain) == key),
            select(DeployedApp.id).where(or_(func.lower(DeployedApp.name) == key, func.lower(DeployedApp.domain) == key)),
            select(ManagedDatabase.id).where(func.lower(ManagedDatabase.name) == key),
        ):
            taken = taken or (await db.execute(query)).first() is not None
        if not taken:
            others = (await db.execute(select(SubAccount).where(SubAccount.id != sub.id))).scalars().all()
            taken = any(key == r.lower() for other in others for r in resources_of(other))
        if taken:
            raise HTTPException(status_code=403, detail=f"'{name}' is already in use. Choose a different name.")


async def check_domain(db: AsyncSession, sub: SubAccount, domain: Optional[str]) -> None:
    clean = (domain or "").strip().lower()
    if not clean:
        return
    if not _DOMAIN_RE.fullmatch(clean):
        raise HTTPException(status_code=400, detail="Enter a valid domain name, for example shop.example.com.")
    await ensure_names_available(db, sub, clean)


async def check_project_name(db: AsyncSession, sub: SubAccount, name: str) -> None:
    """For a new or renamed project. The folder must not exist, or the project would take over its files."""
    if name.lower() in _RESERVED_PROJECTS or os.path.lexists(os.path.join(settings.PROJECTS_DIR, name)):
        raise HTTPException(status_code=403, detail=f"Project name '{name}' is already in use. Choose a different name.")
    await ensure_names_available(db, sub, name)


def _inside(path: str, base: str) -> bool:
    return path == base or path.startswith(base + os.sep)


async def check_site_root(db: AsyncSession, sub: SubAccount, root: str, domain: str, current: Optional[str] = None) -> str:
    """Return the folder to use. Everything in it becomes readable and writable by the customer."""
    if current and root and os.path.realpath(root) == os.path.realpath(current):
        return current
    own_dir = os.path.join(WEB_ROOT, domain)
    if not root or root.rstrip("/\\") in ("", WEB_ROOT) and not root.strip() == "/":
        root = own_dir
    real = os.path.realpath(root)
    own_apps = (await db.execute(select(DeployedApp.name).where(DeployedApp.name.in_(resources_of(sub))))).scalars().all()
    if any(_inside(real, os.path.join(os.path.realpath(settings.PROJECTS_DIR), name)) for name in own_apps):
        return root
    real_own = os.path.join(os.path.realpath(WEB_ROOT), domain)
    if not _inside(real, real_own):
        raise HTTPException(status_code=403, detail=f"The website folder must be {own_dir} or inside one of your deployments.")
    if os.path.isdir(real_own) and os.listdir(real_own):
        raise HTTPException(status_code=403, detail=f"{own_dir} already has files in it. Ask your administrator to connect it.")
    return root


def is_admin_db_user(username: Optional[str]) -> bool:
    name = (username or "").strip().lower()
    try:
        os_user = getpass.getuser().lower()
    except Exception:
        os_user = ""
    return name in _ADMIN_DB_USERS or (bool(os_user) and name == os_user)


def check_new_database(name: str, username: str, password: str, needs_password: bool) -> None:
    if name.lower() in _SYSTEM_DATABASES:
        raise HTTPException(status_code=403, detail=f"Database name '{name}' is reserved. Choose a different name.")
    if is_admin_db_user(username):
        raise HTTPException(status_code=400, detail=f"Database username '{username}' is reserved. Choose a different one.")
    if needs_password and len(password) < 8:
        raise HTTPException(status_code=400, detail="Enter a database password with at least 8 characters.")
    # These would end the quoted string in the SQL that runs as the database administrator.
    if re.search(r"['\"\\`\x00-\x1f\x7f]|\$\$", password):
        raise HTTPException(status_code=400, detail="The database password can't contain quotes, backslashes, $$ or line breaks.")
