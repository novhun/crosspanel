import asyncio
import datetime
import json
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.settings import CronExecutionLog, CronScript, CronTask
from app.services.cron_service import (
    CRON_SCRIPTS_DIR,
    CYCLES,
    NOTIFY_MODES,
    SHELL_OPTIONS,
    TASK_TYPES,
    CronService,
    build_cron_expressions,
    check_prohibited_command,
    compute_next_run_utc,
    compute_next_runs,
    describe_schedule,
    get_current_user,
    is_os_compatible,
    list_native_os_jobs,
    serialize_log,
    serialize_script,
    serialize_task,
)

router = APIRouter(prefix="/cron", tags=["Cron Jobs & Cross-OS Scheduler"])


class CronTaskPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: str = "Shell Script"
    cycle: str = "Daily"
    times: List[str] = Field(default_factory=lambda: ["01:30"])
    day: str = "1"
    cron_expression: str = ""
    user: str = ""
    timezone: str = "UTC"
    shell: str = "auto"
    working_dir: str = ""
    script: str = ""
    category: str = "maintenance"
    timeout_seconds: int = Field(default=300, ge=5, le=3600)
    max_retries: int = Field(default=0, ge=0, le=5)
    enabled: bool = True
    sync_os: bool = False
    notify_chatops: bool = False
    notify_on: str = "failure"
    notify_channels: List[str] = Field(default_factory=list)
    target_url: str = ""
    http_method: str = "GET"
    http_headers: Dict[str, str] = Field(default_factory=dict)
    http_body: str = ""
    target_path: str = ""
    backup_dest: str = ""
    backup_storage_id: Optional[int] = None
    backup_remote_path: str = ""
    retention_count: int = Field(default=7, ge=1, le=365)


class CronTogglePayload(BaseModel):
    enabled: bool


class CronSyncTogglePayload(BaseModel):
    sync_os: bool


class CronPreviewPayload(BaseModel):
    cycle: str = "Daily"
    times: List[str] = Field(default_factory=lambda: ["01:30"])
    day: str = "1"
    cron_expression: str = ""
    timezone: str = "UTC"
    count: int = Field(default=5, ge=1, le=12)


class CronImportPayload(BaseModel):
    tasks: List[Dict[str, Any]] = Field(default_factory=list)


class CronNativeImportPayload(BaseModel):
    name: str
    schedule: str
    command: str
    user: str = ""
    timezone: str = "UTC"
    shell: str = "auto"


class CronScriptPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    content: str = Field(..., min_length=1)
    shell: str = "auto"
    os_compat: str = "all"
    category: str = "maintenance"
    enabled: bool = True


class CronChatOpsSettingsPayload(BaseModel):
    enabled: bool = False
    default_notify_on: str = "failure"
    channels: List[str] = Field(default_factory=list)
    include_output: bool = True
    output_max_chars: int = Field(default=600, ge=100, le=2000)
    notify_manual_runs: bool = True
    message_prefix: str = "[CrossPanel Cron]"


class CronChatOpsTestPayload(BaseModel):
    channels: List[str] = Field(default_factory=list)
    message: str = ""


class CronTestRunPayload(BaseModel):
    name: str = "Test Execution"
    type: str = "Shell Script"
    cycle: str = "Daily"
    cron_expression: str = ""
    user: str = ""
    timezone: str = "UTC"
    shell: str = "auto"
    working_dir: str = ""
    script: str = ""
    timeout_seconds: int = Field(default=60, ge=5, le=300)
    target_url: str = ""
    http_method: str = "GET"
    http_headers: Dict[str, str] = Field(default_factory=dict)
    http_body: str = ""
    target_path: str = ""
    backup_dest: str = ""
    backup_storage_id: Optional[int] = None
    backup_remote_path: str = ""
    retention_count: int = Field(default=7, ge=1, le=365)
    dry_run: bool = False
    send_chatops: bool = False
    notify_channels: List[str] = Field(default_factory=list)


class CronScriptRunPayload(BaseModel):
    dry_run: bool = False
    working_dir: str = ""
    timeout_seconds: int = Field(default=60, ge=5, le=300)
    send_chatops: bool = False
    notify_channels: List[str] = Field(default_factory=list)


def _validate_and_normalize_task(payload: CronTaskPayload) -> Dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Task name is required.")

    task_type = (payload.type or "Shell Script").strip()
    if task_type not in TASK_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported task type '{task_type}'.")

    cycle = (payload.cycle or "Daily").strip()
    if task_type == "Custom Cron" and cycle != "Custom" and (payload.cron_expression or "").strip():
        cycle = "Custom"
    if cycle not in CYCLES:
        raise HTTPException(status_code=400, detail=f"Unsupported execution cycle '{cycle}'.")

    shell = (payload.shell or "auto").strip().lower()
    if shell not in SHELL_OPTIONS:
        shell = "auto"

    try:
        exprs = build_cron_expressions(cycle, payload.times, payload.day, payload.cron_expression)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    command = (payload.script or "").strip()
    target_url = (payload.target_url or "").strip()
    target_path = (payload.target_path or "").strip()

    if task_type in ("Shell Script", "Custom Cron"):
        if not command:
            raise HTTPException(status_code=400, detail="Script content is required for shell tasks.")
        blocked = check_prohibited_command(command)
        if blocked:
            raise HTTPException(status_code=400, detail=f"Remove the prohibited command: {blocked}.")
    elif task_type == "URL Request":
        url = target_url or command
        if not re.match(r"^https?://", url, re.IGNORECASE):
            raise HTTPException(status_code=400, detail="Enter a valid http:// or https:// URL.")
        target_url = url
        if not command:
            command = f"{(payload.http_method or 'GET').upper()} {target_url}"
    elif task_type == "Backup Directory":
        path = target_path or command
        if not path:
            raise HTTPException(status_code=400, detail="Target directory path is required for Backup Directory tasks.")
        target_path = path
        if not command:
            command = f"backup-dir {target_path}"
    elif task_type == "Backup Database":
        db_name = target_path or command or "crosspanel"
        target_path = db_name
        if not command:
            command = f"backup-db {db_name}"
    elif task_type == "Log Cleanup":
        path = target_path or command or "./data/logs"
        target_path = path
        if not command:
            command = f"log-cleanup {target_path} (>{payload.retention_count}d)"

    exec_user = (payload.user or "").strip() or get_current_user()
    tz_name = (payload.timezone or "UTC").strip() or "UTC"
    next_run = compute_next_run_utc(exprs, tz_name) if payload.enabled else None
    notify_on = (payload.notify_on or "failure").strip().lower()
    if notify_on not in NOTIFY_MODES:
        notify_on = "failure"
    notify_channels = [str(c).strip() for c in (payload.notify_channels or []) if str(c).strip()]

    return {
        "name": name,
        "task_type": task_type,
        "cycle": cycle,
        "times_json": json.dumps(payload.times or ["01:30"]),
        "day": str(payload.day or "1"),
        "schedule": exprs[0],
        "cron_expression": "; ".join(exprs),
        "exec_user": exec_user,
        "timezone": tz_name,
        "shell": shell,
        "working_dir": (payload.working_dir or "").strip(),
        "command": command,
        "category": (payload.category or "maintenance").strip().lower(),
        "timeout_seconds": int(payload.timeout_seconds),
        "max_retries": int(payload.max_retries),
        "enabled": bool(payload.enabled),
        "sync_os": bool(payload.sync_os),
        "notify_chatops": bool(payload.notify_chatops),
        "notify_on": notify_on,
        "notify_channels_json": json.dumps(notify_channels),
        "target_url": target_url,
        "http_method": (payload.http_method or "GET").strip().upper(),
        "http_headers_json": json.dumps(payload.http_headers or {}),
        "http_body": payload.http_body or "",
        "target_path": target_path,
        "backup_dest": (payload.backup_dest or "").strip(),
        "backup_storage_id": payload.backup_storage_id,
        "backup_remote_path": (payload.backup_remote_path or "").strip(),
        "retention_count": int(payload.retention_count),
        "next_run": next_run,
    }


@router.get("/overview")
async def get_cron_overview(db: AsyncSession = Depends(get_db)):
    return await CronService.get_overview(db)


@router.get("/tasks")
async def list_cron_tasks(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(CronTask).order_by(CronTask.id.desc()))).scalars().all()
    return {"tasks": [serialize_task(r) for r in rows]}


@router.post("/tasks")
async def create_cron_task(payload: CronTaskPayload, db: AsyncSession = Depends(get_db)):
    fields = _validate_and_normalize_task(payload)
    task = CronTask(**fields, last_status="READY")
    db.add(task)
    await db.commit()
    await db.refresh(task)

    sync_result = await CronService.sync_task_to_os(db, task)
    await db.refresh(task)
    return {"success": True, "task": serialize_task(task), "os_sync": sync_result}


@router.put("/tasks/{task_id}")
async def update_cron_task(task_id: int, payload: CronTaskPayload, db: AsyncSession = Depends(get_db)):
    task = (await db.execute(select(CronTask).where(CronTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Cron task not found.")

    fields = _validate_and_normalize_task(payload)
    for k, v in fields.items():
        setattr(task, k, v)
    task.updated_at = datetime.datetime.utcnow()
    await db.commit()
    await db.refresh(task)

    sync_result = await CronService.sync_task_to_os(db, task)
    await db.refresh(task)
    return {"success": True, "task": serialize_task(task), "os_sync": sync_result}


@router.patch("/tasks/{task_id}/toggle")
async def toggle_cron_task(task_id: int, payload: CronTogglePayload, db: AsyncSession = Depends(get_db)):
    task = (await db.execute(select(CronTask).where(CronTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Cron task not found.")

    task.enabled = bool(payload.enabled)
    task.updated_at = datetime.datetime.utcnow()
    if task.enabled:
        from app.services.cron_service import task_expressions
        task.next_run = compute_next_run_utc(task_expressions(task), task.timezone or "UTC")
    else:
        task.next_run = None
    await db.commit()
    await db.refresh(task)

    sync_result = await CronService.sync_task_to_os(db, task)
    await db.refresh(task)
    return {"success": True, "task": serialize_task(task), "os_sync": sync_result}


@router.post("/tasks/{task_id}/sync-os")
async def sync_single_cron_task(task_id: int, payload: CronSyncTogglePayload, db: AsyncSession = Depends(get_db)):
    task = (await db.execute(select(CronTask).where(CronTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Cron task not found.")

    task.sync_os = bool(payload.sync_os)
    await db.commit()
    await db.refresh(task)

    sync_result = await CronService.sync_task_to_os(db, task)
    await db.refresh(task)
    return {"success": sync_result.get("success", False), "task": serialize_task(task), "os_sync": sync_result}


@router.post("/sync-os")
async def sync_all_cron_tasks(db: AsyncSession = Depends(get_db)):
    return await CronService.sync_all_os_tasks(db)


@router.delete("/tasks/{task_id}")
async def delete_cron_task(task_id: int, db: AsyncSession = Depends(get_db)):
    task = (await db.execute(select(CronTask).where(CronTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Cron task not found.")

    # Remove from OS scheduler first if synced
    if task.sync_os or task.os_sync_backend:
        task.sync_os = False
        task.enabled = False
        await db.commit()
        await CronService.sync_task_to_os(db, task)

    # Clean up generated script files
    for ext in (".sh", ".ps1", ".bat", ".py"):
        for prefix in (f"task_{task.id}", f"wrapper_{task.id}"):
            p = CRON_SCRIPTS_DIR / f"{prefix}{ext}"
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

    await db.delete(task)
    await db.commit()
    return {"success": True, "deleted_id": task_id}


@router.post("/tasks/{task_id}/run")
async def run_cron_task_now(task_id: int, db: AsyncSession = Depends(get_db)):
    task = (await db.execute(select(CronTask).where(CronTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Cron task not found.")
    try:
        return await CronService.execute_task(db, task, trigger="manual")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/test-run")
async def test_run_cron_draft(payload: CronTestRunPayload, db: AsyncSession = Depends(get_db)):
    try:
        return await CronService.test_run_draft(
            db,
            payload.model_dump(),
            dry_run=payload.dry_run,
            send_chatops=payload.send_chatops,
            trigger="test_run",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/preview")
async def preview_cron_schedule(payload: CronPreviewPayload):
    try:
        exprs = build_cron_expressions(payload.cycle, payload.times, payload.day, payload.cron_expression)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    upcoming = compute_next_runs(exprs, tz_name=payload.timezone or "UTC", count=payload.count)
    label = describe_schedule(payload.cycle, payload.times, payload.day, exprs)
    return {
        "valid": True,
        "expressions": exprs,
        "cron_expression": "; ".join(exprs),
        "schedule_label": label,
        "timezone": payload.timezone or "UTC",
        "upcoming_runs": upcoming,
    }


@router.get("/tasks/export")
async def export_cron_tasks(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(CronTask).order_by(CronTask.id.asc()))).scalars().all()
    return {
        "app": "CrossPanel",
        "version": 2,
        "exported_at": datetime.datetime.utcnow().isoformat() + "Z",
        "tasks": [serialize_task(r) for r in rows],
    }


@router.post("/tasks/import")
async def import_cron_tasks(payload: CronImportPayload, db: AsyncSession = Depends(get_db)):
    if not payload.tasks:
        raise HTTPException(status_code=400, detail="No tasks provided in import payload.")

    created: List[Dict[str, Any]] = []
    for idx, row in enumerate(payload.tasks):
        if not isinstance(row, dict):
            raise HTTPException(status_code=400, detail=f"Invalid task record at index {idx}.")
        try:
            task_payload = CronTaskPayload(
                name=str(row.get("name") or f"Imported Task {idx + 1}"),
                type=str(row.get("type") or row.get("task_type") or "Shell Script"),
                cycle=str(row.get("cycle") or "Daily"),
                times=row.get("times") if isinstance(row.get("times"), list) else ["01:30"],
                day=str(row.get("day") or "1"),
                cron_expression=str(row.get("cron_expression") or row.get("schedule") or ""),
                user=str(row.get("user") or get_current_user()),
                timezone=str(row.get("timezone") or "UTC"),
                shell=str(row.get("shell") or "auto"),
                working_dir=str(row.get("working_dir") or ""),
                script=str(row.get("script") or row.get("command") or ""),
                category=str(row.get("category") or "maintenance"),
                timeout_seconds=int(row.get("timeout_seconds") or 300),
                max_retries=int(row.get("max_retries") or 0),
                enabled=bool(row.get("enabled", True)),
                sync_os=False,  # Safe default on import; user can enable OS sync explicitly
                notify_chatops=bool(row.get("notify_chatops", False)),
                notify_on=str(row.get("notify_on") or "failure"),
                notify_channels=row.get("notify_channels") if isinstance(row.get("notify_channels"), list) else [],
                target_url=str(row.get("target_url") or ""),
                http_method=str(row.get("http_method") or "GET"),
                http_headers=row.get("http_headers") if isinstance(row.get("http_headers"), dict) else {},
                http_body=str(row.get("http_body") or ""),
                target_path=str(row.get("target_path") or ""),
                backup_dest=str(row.get("backup_dest") or ""),
                retention_count=int(row.get("retention_count") or 7),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid task at index {idx}: {exc}")

        fields = _validate_and_normalize_task(task_payload)
        task = CronTask(**fields, last_status="READY")
        db.add(task)
        await db.commit()
        await db.refresh(task)
        created.append(serialize_task(task))

    return {"success": True, "imported_count": len(created), "tasks": created}


@router.get("/logs")
async def list_cron_logs(
    task_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    limit: int = Query(80, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(CronExecutionLog).order_by(desc(CronExecutionLog.id)).limit(limit)
    if task_id is not None:
        stmt = stmt.where(CronExecutionLog.task_id == task_id)
    if status and status.upper() != "ALL":
        stmt = stmt.where(CronExecutionLog.status == status.upper())
    rows = (await db.execute(stmt)).scalars().all()
    return {"logs": [serialize_log(r) for r in rows]}


@router.delete("/logs")
async def clear_cron_logs(task_id: Optional[int] = Query(None), db: AsyncSession = Depends(get_db)):
    if task_id is not None:
        await db.execute(delete(CronExecutionLog).where(CronExecutionLog.task_id == task_id))
    else:
        await db.execute(delete(CronExecutionLog))
    await db.commit()
    return {"success": True}


@router.get("/scripts")
async def list_cron_scripts(include_all_os: bool = Query(False), db: AsyncSession = Depends(get_db)):
    rows = await CronService.ensure_default_scripts(db)
    if not include_all_os:
        rows = [r for r in rows if is_os_compatible(r.os_compat or "all")]
    return {"scripts": [serialize_script(r) for r in rows]}


@router.post("/scripts/sync-defaults")
async def sync_default_cron_scripts(include_all_os: bool = Query(False), db: AsyncSession = Depends(get_db)):
    before = len((await db.execute(select(CronScript))).scalars().all())
    rows = await CronService.ensure_default_scripts(db, sync_missing=True)
    added = max(0, len(rows) - before)
    visible = rows if include_all_os else [r for r in rows if is_os_compatible(r.os_compat or "all")]
    return {"success": True, "added": added, "scripts": [serialize_script(r) for r in visible]}


@router.get("/chatops/settings")
async def get_cron_chatops_settings(db: AsyncSession = Depends(get_db)):
    return await CronService.get_chatops_state(db)


@router.put("/chatops/settings")
async def update_cron_chatops_settings(payload: CronChatOpsSettingsPayload, db: AsyncSession = Depends(get_db)):
    saved = await CronService.save_chatops_settings(db, payload.model_dump())
    state = await CronService.get_chatops_state(db)
    return {"success": True, **state, "settings": saved}


@router.post("/chatops/test")
async def test_cron_chatops(payload: CronChatOpsTestPayload, db: AsyncSession = Depends(get_db)):
    return await CronService.send_test_chatops(db, channel_ids=payload.channels or None, message=payload.message)


@router.post("/scripts")
async def create_cron_script(payload: CronScriptPayload, db: AsyncSession = Depends(get_db)):
    blocked = check_prohibited_command(payload.content)
    if blocked:
        raise HTTPException(status_code=400, detail=f"Remove the prohibited command: {blocked}.")

    script = CronScript(
        name=payload.name.strip(),
        description=payload.description.strip(),
        content=payload.content,
        shell=payload.shell if payload.shell in SHELL_OPTIONS else "auto",
        os_compat=payload.os_compat or "all",
        category=payload.category or "maintenance",
        enabled=bool(payload.enabled),
    )
    db.add(script)
    await db.commit()
    await db.refresh(script)
    return {"success": True, "script": serialize_script(script)}


@router.put("/scripts/{script_id}")
async def update_cron_script(script_id: int, payload: CronScriptPayload, db: AsyncSession = Depends(get_db)):
    script = (await db.execute(select(CronScript).where(CronScript.id == script_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=404, detail="Script not found.")

    blocked = check_prohibited_command(payload.content)
    if blocked:
        raise HTTPException(status_code=400, detail=f"Remove the prohibited command: {blocked}.")

    script.name = payload.name.strip()
    script.description = payload.description.strip()
    script.content = payload.content
    script.shell = payload.shell if payload.shell in SHELL_OPTIONS else "auto"
    script.os_compat = payload.os_compat or "all"
    script.category = payload.category or "maintenance"
    script.enabled = bool(payload.enabled)
    script.updated_at = datetime.datetime.utcnow()
    await db.commit()
    await db.refresh(script)
    return {"success": True, "script": serialize_script(script)}


@router.delete("/scripts/{script_id}")
async def delete_cron_script(script_id: int, db: AsyncSession = Depends(get_db)):
    script = (await db.execute(select(CronScript).where(CronScript.id == script_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=404, detail="Script not found.")
    await db.delete(script)
    await db.commit()
    return {"success": True, "deleted_id": script_id}


@router.post("/scripts/{script_id}/run")
async def run_cron_script_template(
    script_id: int,
    payload: Optional[CronScriptRunPayload] = None,
    db: AsyncSession = Depends(get_db),
):
    script = (await db.execute(select(CronScript).where(CronScript.id == script_id))).scalar_one_or_none()
    if not script:
        raise HTTPException(status_code=404, detail="Script not found.")
    opts = payload or CronScriptRunPayload()
    try:
        return await CronService.test_run_draft(
            db,
            {
                "name": script.name,
                "type": "Shell Script",
                "shell": script.shell or "auto",
                "script": script.content,
                "working_dir": opts.working_dir,
                "timeout_seconds": opts.timeout_seconds,
                "notify_channels": opts.notify_channels,
            },
            dry_run=opts.dry_run,
            send_chatops=opts.send_chatops,
            trigger="script_test",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/native")
async def get_native_os_cron_jobs():
    return await asyncio.to_thread(list_native_os_jobs)


@router.post("/native/import")
async def import_native_os_job(payload: CronNativeImportPayload, db: AsyncSession = Depends(get_db)):
    blocked = check_prohibited_command(payload.command)
    if blocked:
        raise HTTPException(status_code=400, detail=f"Remove the prohibited command: {blocked}.")

    sched = (payload.schedule or "").strip()
    cycle = "Custom"
    try:
        exprs = build_cron_expressions("Custom", ["01:30"], "1", sched)
    except ValueError:
        cycle = "Daily"
        exprs = ["30 1 * * *"]

    task = CronTask(
        name=payload.name.strip() or "Imported OS Task",
        task_type="Custom Cron" if cycle == "Custom" else "Shell Script",
        cycle=cycle,
        times_json=json.dumps(["01:30"]),
        day="1",
        schedule=exprs[0],
        cron_expression="; ".join(exprs),
        exec_user=(payload.user or "").strip() or get_current_user(),
        timezone=payload.timezone or "UTC",
        shell=payload.shell if payload.shell in SHELL_OPTIONS else "auto",
        command=payload.command.strip(),
        category="imported",
        enabled=True,
        sync_os=False,
        os_sync_status="panel_only",
        last_status="READY",
        next_run=compute_next_run_utc(exprs, payload.timezone or "UTC"),
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return {"success": True, "task": serialize_task(task)}
