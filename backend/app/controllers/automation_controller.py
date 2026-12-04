import asyncio
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime
from typing import List, Dict, Any, Optional
from app.db.database import get_db
from app.models.settings import JenkinsConfig, AnsiblePlaybook
from app.schemas.deploy_schemas import JenkinsJobCreate, AnsiblePlaybookCreate
from app.services.jenkins_service import JenkinsService
from app.services.ansible_service import AnsibleService
from app.services.automation_service import (
    AutomationService,
    _find_bin,
    _run_cli,
    _set_json,
    check_prohibited,
    detect_automation_tools,
)
from app.services.package_manager import PackageManagerService

router = APIRouter(prefix="/automation", tags=["DevOps Automation (Jenkins, Ansible, Terraform & Kubernetes)"])

# Default seeded playbooks & jobs
DEFAULT_PLAYBOOK = """---
- name: CrossPanel Multi-Server Provisioning
  hosts: all
  become: yes
  tasks:
    - name: Ensure latest security patches
      package:
        name: "*"
        state: latest

    - name: Install Essential DevOps Tools
      package:
        name:
          - curl
          - git
          - htop
          - ufw
        state: present

    - name: Configure Nginx & Firewall Ports
      service:
        name: nginx
        state: started
        enabled: yes
"""

@router.get("/jenkins/jobs")
async def list_jenkins_jobs(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(JenkinsConfig).order_by(JenkinsConfig.id.desc()))
    jobs = res.scalars().all()
    if not jobs:
        # Seed an example job
        demo = JenkinsConfig(
            name="Deploy-Production-Pipeline",
            url="http://jenkins.local:8080",
            job_name="production-build-and-test",
            last_status="SUCCESS",
            last_duration="1m 32s",
            last_run=datetime.utcnow()
        )
        db.add(demo)
        await db.commit()
        await db.refresh(demo)
        jobs = [demo]
    return jobs

@router.post("/jenkins/create")
async def create_jenkins_job(req: JenkinsJobCreate, db: AsyncSession = Depends(get_db)):
    job = JenkinsConfig(
        name=req.name,
        url=req.url,
        job_name=req.job_name,
        username=req.username,
        token=req.token,
        last_status="IDLE"
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return {"success": True, "job": job}

@router.post("/jenkins/{job_id}/build")
async def trigger_jenkins_build(job_id: int, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(JenkinsConfig).where(JenkinsConfig.id == job_id))
    job = res.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Jenkins Job not found")

    result = await JenkinsService.trigger_build(
        jenkins_url=job.url,
        job_name=job.job_name,
        username=job.username,
        token=job.token
    )
    job.last_status = result.get("status", "SUCCESS")
    job.last_run = datetime.utcnow()
    job.last_duration = "45s"
    await db.commit()
    return {"success": True, "result": result, "job": job}

@router.get("/ansible/playbooks")
async def list_ansible_playbooks(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(AnsiblePlaybook).order_by(AnsiblePlaybook.id.desc()))
    playbooks = res.scalars().all()
    if not playbooks:
        # Seed a default playbook
        demo = AnsiblePlaybook(
            name="Server-Hardening-Nginx",
            description="Initializes baseline server security, updates packages and starts Nginx.",
            content=DEFAULT_PLAYBOOK,
            inventory="web-server-1 ansible_host=192.168.1.100\nweb-server-2 ansible_host=192.168.1.101",
            last_status="READY"
        )
        db.add(demo)
        await db.commit()
        await db.refresh(demo)
        playbooks = [demo]
    return playbooks

@router.post("/ansible/create")
async def create_ansible_playbook(req: AnsiblePlaybookCreate, db: AsyncSession = Depends(get_db)):
    val = AnsibleService.validate_playbook_syntax(req.content)
    if not val["valid"]:
        raise HTTPException(status_code=400, detail=f"Syntax Error in YAML: {val.get('error')}")

    pb = AnsiblePlaybook(
        name=req.name,
        description=req.description,
        content=req.content,
        inventory=req.inventory or "localhost ansible_connection=local",
        last_status="READY"
    )
    db.add(pb)
    await db.commit()
    await db.refresh(pb)
    return {"success": True, "playbook": pb}

@router.post("/ansible/{playbook_id}/run")
async def run_ansible_playbook(playbook_id: int, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(AnsiblePlaybook).where(AnsiblePlaybook.id == playbook_id))
    pb = res.scalar_one_or_none()
    if not pb:
        raise HTTPException(status_code=404, detail="Ansible Playbook not found")

    result = await AnsibleService.run_playbook(
        playbook_name=pb.name,
        content=pb.content,
        inventory=pb.inventory
    )

    pb.last_status = result["status"]
    pb.last_output = result["output"]
    pb.last_run = datetime.utcnow()
    await db.commit()

    return {"success": result["success"], "output": result["output"], "playbook": pb}


# ==============================================================================
# Unified Automation Tasks, Terraform Workspaces & Kubernetes Cluster Endpoints
# ==============================================================================

class AutomationTaskPayload(BaseModel):
    name: str
    type: str = "Jenkins Pipeline"
    enabled: bool = True
    schedule: str = "Manual"
    time: str = "01:30"
    day: str = "Monday"
    timezone: str = "UTC"
    target: str = "localhost"
    branch: str = "main"
    content: str
    timeout: str = "15"
    retries: str = "0"
    notify: bool = True


class AutomationRunPayload(BaseModel):
    dry_run: bool = False
    action: Optional[str] = None


class AutomationPreferencesPayload(BaseModel):
    concurrency: str = "2"
    retention: str = "30"
    approval: bool = True
    notifications: bool = True


class K8sScalePayload(BaseModel):
    replicas: int = Field(..., ge=0, le=100)


class K8sContextPayload(BaseModel):
    context: str


@router.get("/overview")
async def get_automation_overview(db: AsyncSession = Depends(get_db)):
    return await AutomationService.get_overview(db)


@router.post("/tasks")
async def create_automation_task(payload: AutomationTaskPayload, db: AsyncSession = Depends(get_db)):
    if not payload.name.strip() or not payload.content.strip():
        raise HTTPException(status_code=400, detail="Task name and definition are required.")
    if payload.type == "Shell Script":
        blocked = check_prohibited(payload.content)
        if blocked:
            raise HTTPException(status_code=400, detail=f"Remove prohibited command: {blocked}")

    tasks = await AutomationService.list_tasks(db)
    next_id = max((int(t.get("id", 0)) for t in tasks), default=0) + 1
    new_task = {
        "id": next_id,
        **payload.model_dump(),
        "name": payload.name.strip(),
        "status": "Never run",
    }
    tasks.append(new_task)
    await AutomationService.save_tasks(db, tasks)
    return {"success": True, "task": new_task, "tasks": tasks}


@router.put("/tasks/{task_id}")
async def update_automation_task(task_id: int, payload: AutomationTaskPayload, db: AsyncSession = Depends(get_db)):
    if payload.type == "Shell Script":
        blocked = check_prohibited(payload.content)
        if blocked:
            raise HTTPException(status_code=400, detail=f"Remove prohibited command: {blocked}")

    tasks = await AutomationService.list_tasks(db)
    target = next((t for t in tasks if int(t.get("id", 0)) == task_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Automation task not found.")
    target.update(payload.model_dump())
    target["name"] = payload.name.strip()
    await AutomationService.save_tasks(db, tasks)
    return {"success": True, "task": target, "tasks": tasks}


@router.delete("/tasks/{task_id}")
async def delete_automation_task(task_id: int, db: AsyncSession = Depends(get_db)):
    tasks = await AutomationService.list_tasks(db)
    remaining = [t for t in tasks if int(t.get("id", 0)) != task_id]
    if len(remaining) == len(tasks):
        raise HTTPException(status_code=404, detail="Automation task not found.")
    await AutomationService.save_tasks(db, remaining)
    return {"success": True, "tasks": remaining}


@router.post("/tasks/{task_id}/run")
async def run_automation_task(task_id: int, payload: AutomationRunPayload, db: AsyncSession = Depends(get_db)):
    tasks = await AutomationService.list_tasks(db)
    target = next((t for t in tasks if int(t.get("id", 0)) == task_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Automation task not found.")
    if not target.get("enabled", True):
        raise HTTPException(status_code=400, detail="Task is disabled. Enable it before running.")
    try:
        return await AutomationService.run_task(db, target, dry_run=payload.dry_run, action=payload.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/terraform/{task_id}/{action}")
async def run_terraform_workspace(task_id: int, action: str, db: AsyncSession = Depends(get_db)):
    tasks = await AutomationService.list_tasks(db)
    target = next((t for t in tasks if int(t.get("id", 0)) == task_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Terraform workspace not found.")
    try:
        return await AutomationService.run_terraform_action(db, target, action=action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/k8s/overview")
async def get_k8s_overview(namespace: str = Query("all")):
    return await asyncio.to_thread(AutomationService.inspect_k8s_cluster, namespace)


@router.post("/k8s/context")
async def switch_k8s_context(payload: K8sContextPayload):
    kubectl = _find_bin(("kubectl",))
    if not kubectl:
        raise HTTPException(status_code=400, detail="kubectl is not installed.")
    code, out, _ = await asyncio.to_thread(_run_cli, [kubectl, "config", "use-context", payload.context.strip()], None, 10)
    if code != 0:
        raise HTTPException(status_code=400, detail=out)
    return {"success": True, "message": out}


@router.get("/k8s/pods/{namespace}/{pod}/logs")
async def get_k8s_pod_logs(namespace: str, pod: str, tail: int = Query(120, ge=10, le=1000)):
    kubectl = _find_bin(("kubectl",))
    if not kubectl:
        raise HTTPException(status_code=400, detail="kubectl is not installed.")
    code, out, _ = await asyncio.to_thread(_run_cli, [kubectl, "logs", "-n", namespace, pod, f"--tail={tail}"], None, 15)
    return {"success": code == 0, "namespace": namespace, "pod": pod, "logs": out}


@router.post("/k8s/deployments/{namespace}/{name}/restart")
async def restart_k8s_deployment(namespace: str, name: str):
    kubectl = _find_bin(("kubectl",))
    if not kubectl:
        raise HTTPException(status_code=400, detail="kubectl is not installed.")
    code, out, _ = await asyncio.to_thread(_run_cli, [kubectl, "rollout", "restart", f"deployment/{name}", "-n", namespace], None, 20)
    if code != 0:
        raise HTTPException(status_code=400, detail=out)
    return {"success": True, "message": out}


@router.post("/k8s/deployments/{namespace}/{name}/scale")
async def scale_k8s_deployment(namespace: str, name: str, payload: K8sScalePayload):
    kubectl = _find_bin(("kubectl",))
    if not kubectl:
        raise HTTPException(status_code=400, detail="kubectl is not installed.")
    code, out, _ = await asyncio.to_thread(
        _run_cli,
        [kubectl, "scale", f"deployment/{name}", f"--replicas={payload.replicas}", "-n", namespace],
        None,
        20,
    )
    if code != 0:
        raise HTTPException(status_code=400, detail=out)
    return {"success": True, "message": out}


@router.post("/k8s/manifests/{task_id}/{action}")
async def run_k8s_manifest(task_id: int, action: str, db: AsyncSession = Depends(get_db)):
    tasks = await AutomationService.list_tasks(db)
    target = next((t for t in tasks if int(t.get("id", 0)) == task_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Kubernetes manifest not found.")
    try:
        return await AutomationService.run_k8s_manifest_action(db, target, action=action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/preferences")
async def save_automation_preferences(payload: AutomationPreferencesPayload, db: AsyncSession = Depends(get_db)):
    await _set_json(db, "automation_preferences", payload.model_dump(), "CrossPanel automation workspace preferences")
    return {"success": True, "preferences": payload.model_dump()}


_ALLOWED_TOOLS = {"terraform", "kubectl", "helm", "ansible"}


@router.post("/tools/{tool}/install")
async def install_automation_tool(tool: str):
    key = (tool or "").strip().lower()
    if key not in _ALLOWED_TOOLS:
        raise HTTPException(status_code=400, detail=f"Unsupported tool '{tool}'. Allowed: {', '.join(sorted(_ALLOWED_TOOLS))}.")
    res = await PackageManagerService.install_package(key)
    tools = await asyncio.to_thread(detect_automation_tools)
    return {**res, "tool": key, "tools": tools}


@router.post("/tools/{tool}/uninstall")
async def uninstall_automation_tool(tool: str):
    key = (tool or "").strip().lower()
    if key not in _ALLOWED_TOOLS:
        raise HTTPException(status_code=400, detail=f"Unsupported tool '{tool}'. Allowed: {', '.join(sorted(_ALLOWED_TOOLS))}.")
    res = await PackageManagerService.uninstall_package(key)
    tools = await asyncio.to_thread(detect_automation_tools)
    return {**res, "tool": key, "tools": tools}
