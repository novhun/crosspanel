import asyncio
import datetime
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import AnsiblePlaybook, JenkinsConfig, SystemSetting
from app.services.ansible_service import AnsibleService
from app.services.jenkins_service import JenkinsService
from app.services.log_service import append_panel_log

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
AUTO_DIR = _DATA_DIR / "automation"
TF_DIR = AUTO_DIR / "terraform"
K8S_DIR = AUTO_DIR / "k8s"

PROHIBITED_PATTERNS = (
    "shutdown",
    "init 0",
    "mkfs",
    "passwd",
    "chpasswd",
    "--stdin",
    "mkfs.ext",
    "mke2fs",
    "rm -rf /",
)

DEFAULT_TERRAFORM_HCL = """terraform {
  required_version = ">= 1.0"
}

variable "environment" {
  type    = string
  default = "production"
}

output "crosspanel_workspace" {
  value = "CrossPanel Terraform workspace ready (${var.environment})"
}
"""

DEFAULT_K8S_MANIFEST = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: crosspanel-nginx
  namespace: default
  labels:
    app: crosspanel-nginx
spec:
  replicas: 2
  selector:
    matchLabels:
      app: crosspanel-nginx
  template:
    metadata:
      labels:
        app: crosspanel-nginx
    spec:
      containers:
        - name: nginx
          image: nginx:alpine
          ports:
            - containerPort: 80
"""

DEFAULT_PREFERENCES: Dict[str, Any] = {
    "concurrency": "2",
    "retention": "30",
    "approval": True,
    "notifications": True,
}


async def _get_json(db: AsyncSession, key: str, default: Any) -> Any:
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    if not row or not row.value:
        return json.loads(json.dumps(default))
    try:
        return json.loads(row.value)
    except Exception:
        return json.loads(json.dumps(default))


async def _set_json(db: AsyncSession, key: str, value: Any, desc: str = "") -> None:
    payload = json.dumps(value)
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    if row:
        row.value = payload
    else:
        db.add(SystemSetting(key=key, value=payload, description=desc))
    await db.commit()


def _find_bin(names: Tuple[str, ...]) -> Optional[str]:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
        for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
            cand = os.path.join(prefix, name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
    return None


def _run_cli(cmd: List[str], cwd: Optional[str] = None, timeout: int = 90) -> Tuple[int, str, int]:
    started = time.perf_counter()
    try:
        res = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "TF_IN_AUTOMATION": "1", "NO_COLOR": "1"},
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        out = ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()
        return res.returncode, out or "(no output)", elapsed_ms
    except subprocess.TimeoutExpired:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return 124, f"Command timed out after {timeout}s.", elapsed_ms
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return 1, f"Execution error: {exc}", elapsed_ms


def detect_automation_tools() -> Dict[str, Any]:
    def _probe(names: Tuple[str, ...], version_args: List[str]) -> Dict[str, Any]:
        binary = _find_bin(names)
        if not binary:
            return {"installed": False, "binary": "", "version": "Not installed"}
        code, out, _ = _run_cli([binary, *version_args], timeout=5)
        first_line = out.splitlines()[0].strip() if out else os.path.basename(binary)
        return {
            "installed": True,
            "binary": binary,
            "version": first_line[:90] if code == 0 else os.path.basename(binary),
        }

    return {
        "terraform": _probe(("terraform", "tofu"), ["version"]),
        "kubectl": _probe(("kubectl",), ["version", "--client"]),
        "helm": _probe(("helm",), ["version", "--short"]),
        "ansible": _probe(("ansible-playbook",), ["--version"]),
    }


def check_prohibited(content: str) -> Optional[str]:
    low = (content or "").lower()
    for token in PROHIBITED_PATTERNS:
        if token in low:
            return token
    return None


class AutomationService:
    @classmethod
    async def append_run(
        cls,
        db: AsyncSession,
        *,
        task_id: int,
        name: str,
        task_type: str,
        status: str,
        trigger: str,
        duration_ms: int,
        output: str,
    ) -> Dict[str, Any]:
        runs: List[Dict[str, Any]] = await _get_json(db, "automation_runs", [])
        next_id = max((int(r.get("id", 0)) for r in runs), default=100) + 1
        secs = max(0, round(duration_ms / 1000, 1))
        entry = {
            "id": next_id,
            "taskId": task_id,
            "name": name,
            "type": task_type,
            "status": status,
            "trigger": trigger,
            "duration": f"{secs}s",
            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "output": (output or "")[-12000:],
        }
        runs.insert(0, entry)
        if len(runs) > 200:
            runs = runs[:200]
        await _set_json(db, "automation_runs", runs, "CrossPanel automation execution history")
        append_panel_log(
            "Panel",
            f"automation/{task_type.lower().split()[0]}",
            f"{task_type} '{name}' ({trigger}) -> {status} in {secs}s",
            "Error" if status == "Failed" else "Info",
        )
        return entry

    @classmethod
    async def list_tasks(cls, db: AsyncSession) -> List[Dict[str, Any]]:
        tasks: List[Dict[str, Any]] = await _get_json(db, "automation_tasks", [])
        # Also mirror any existing JenkinsConfig / AnsiblePlaybook rows if tasks list is empty
        if not tasks:
            seed: List[Dict[str, Any]] = []
            nid = 1
            res_j = await db.execute(select(JenkinsConfig).order_by(JenkinsConfig.id.asc()))
            for j in res_j.scalars().all():
                seed.append({
                    "id": nid,
                    "name": j.name,
                    "type": "Jenkins Pipeline",
                    "enabled": True,
                    "schedule": "Manual",
                    "time": "01:30",
                    "day": "Monday",
                    "timezone": "UTC",
                    "target": j.url or "http://localhost:8080",
                    "branch": "main",
                    "content": f"// Jenkins job: {j.job_name}\npipeline {{\n  agent any\n  stages {{\n    stage('Build') {{ steps {{ echo 'Running {j.job_name}' }} }}\n  }}\n}}",
                    "timeout": "15",
                    "retries": "0",
                    "notify": True,
                    "status": "Success" if (j.last_status or "").upper() == "SUCCESS" else "Never run",
                    "jenkins_job_name": j.job_name,
                })
                nid += 1

            res_a = await db.execute(select(AnsiblePlaybook).order_by(AnsiblePlaybook.id.asc()))
            for a in res_a.scalars().all():
                seed.append({
                    "id": nid,
                    "name": a.name,
                    "type": "Ansible Playbook",
                    "enabled": True,
                    "schedule": "Manual",
                    "time": "02:00",
                    "day": "Monday",
                    "timezone": "UTC",
                    "target": a.inventory or "localhost",
                    "branch": "main",
                    "content": a.content or "",
                    "timeout": "15",
                    "retries": "0",
                    "notify": True,
                    "status": "Success" if (a.last_status or "").upper() == "SUCCESS" else "Never run",
                })
                nid += 1

            # Seed starter Terraform & Kubernetes templates so both tabs are immediately actionable
            seed.append({
                "id": nid,
                "name": "infra-baseline",
                "type": "Terraform Workspace",
                "enabled": True,
                "schedule": "Manual",
                "time": "03:00",
                "day": "Monday",
                "timezone": "UTC",
                "target": "local-state",
                "branch": "main",
                "content": DEFAULT_TERRAFORM_HCL,
                "timeout": "20",
                "retries": "0",
                "notify": True,
                "status": "Never run",
            })
            nid += 1
            seed.append({
                "id": nid,
                "name": "nginx-deployment",
                "type": "Kubernetes Manifest",
                "enabled": True,
                "schedule": "Manual",
                "time": "03:30",
                "day": "Monday",
                "timezone": "UTC",
                "target": "default",
                "branch": "main",
                "content": DEFAULT_K8S_MANIFEST,
                "timeout": "10",
                "retries": "0",
                "notify": True,
                "status": "Never run",
            })
            tasks = seed
            await _set_json(db, "automation_tasks", tasks, "CrossPanel unified automation tasks")
        return tasks

    @classmethod
    async def save_tasks(cls, db: AsyncSession, tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        await _set_json(db, "automation_tasks", tasks, "CrossPanel unified automation tasks")
        return tasks

    @classmethod
    async def get_overview(cls, db: AsyncSession) -> Dict[str, Any]:
        tasks = await cls.list_tasks(db)
        runs: List[Dict[str, Any]] = await _get_json(db, "automation_runs", [])
        prefs: Dict[str, Any] = await _get_json(db, "automation_preferences", DEFAULT_PREFERENCES)
        tools = await asyncio.to_thread(detect_automation_tools)
        return {
            "tools": tools,
            "tasks": tasks,
            "runs": runs,
            "preferences": {**DEFAULT_PREFERENCES, **(prefs or {})},
        }

    # ------------------------------------------------------------------
    # Real Terraform Execution
    # ------------------------------------------------------------------
    @classmethod
    async def run_terraform_action(
        cls,
        db: AsyncSession,
        task: Dict[str, Any],
        action: str = "plan",
    ) -> Dict[str, Any]:
        allowed = {"init", "validate", "plan", "apply", "destroy", "output", "state"}
        act = (action or "plan").strip().lower()
        if act not in allowed:
            raise ValueError(f"Unsupported Terraform action '{act}'.")

        tf_bin = _find_bin(("terraform", "tofu"))
        work_dir = TF_DIR / f"ws_{task['id']}"
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "main.tf").write_text(task.get("content") or "", encoding="utf-8")

        if not tf_bin:
            msg = (
                f"Workspace staged at {work_dir / 'main.tf'}, but neither 'terraform' nor 'tofu' is installed on this host.\n"
                "Install via Homebrew (`brew install hashicorp/tap/terraform` or `brew install opentofu`) or apt/dnf, then retry."
            )
            run = await cls.append_run(
                db,
                task_id=int(task["id"]),
                name=task["name"],
                task_type="Terraform Workspace",
                status="Failed",
                trigger=f"terraform {act}",
                duration_ms=5,
                output=msg,
            )
            return {"success": False, "run": run, "workspace_dir": str(work_dir)}

        cmd_map = {
            "init": [tf_bin, "init", "-input=false"],
            "validate": [tf_bin, "validate"],
            "plan": [tf_bin, "plan", "-input=false"],
            "apply": [tf_bin, "apply", "-auto-approve", "-input=false"],
            "destroy": [tf_bin, "destroy", "-auto-approve", "-input=false"],
            "output": [tf_bin, "output"],
            "state": [tf_bin, "state", "list"],
        }

        # Auto-init if .terraform dir missing and action needs providers/modules
        logs_parts: List[str] = []
        total_ms = 0
        if act in ("validate", "plan", "apply", "destroy") and not (work_dir / ".terraform").exists():
            ic, iout, ims = await asyncio.to_thread(_run_cli, [tf_bin, "init", "-input=false"], str(work_dir), 120)
            total_ms += ims
            logs_parts.append(f"$ {os.path.basename(tf_bin)} init -input=false\n{iout}")
            if ic != 0:
                run = await cls.append_run(
                    db,
                    task_id=int(task["id"]),
                    name=task["name"],
                    task_type="Terraform Workspace",
                    status="Failed",
                    trigger=f"terraform {act}",
                    duration_ms=total_ms,
                    output="\n\n".join(logs_parts),
                )
                return {"success": False, "run": run, "workspace_dir": str(work_dir)}

        code, out, ms = await asyncio.to_thread(_run_cli, cmd_map[act], str(work_dir), 180)
        total_ms += ms
        logs_parts.append(f"$ {' '.join(cmd_map[act])}\n{out}")
        status_str = "Success" if code == 0 else "Failed"

        # Update task status in DB
        tasks = await cls.list_tasks(db)
        for t in tasks:
            if int(t["id"]) == int(task["id"]):
                t["status"] = status_str
                break
        await cls.save_tasks(db, tasks)

        run = await cls.append_run(
            db,
            task_id=int(task["id"]),
            name=task["name"],
            task_type="Terraform Workspace",
            status=status_str,
            trigger=f"terraform {act}",
            duration_ms=total_ms,
            output="\n\n".join(logs_parts),
        )
        return {"success": code == 0, "run": run, "workspace_dir": str(work_dir)}

    # ------------------------------------------------------------------
    # Real Kubernetes (`kubectl`) Cluster & Manifest Execution
    # ------------------------------------------------------------------
    @classmethod
    def inspect_k8s_cluster(cls, namespace: str = "all") -> Dict[str, Any]:
        kubectl = _find_bin(("kubectl",))
        if not kubectl:
            return {
                "installed": False,
                "connected": False,
                "current_context": "",
                "contexts": [],
                "namespaces": ["default"],
                "nodes": [],
                "pods": [],
                "deployments": [],
                "services": [],
                "message": "kubectl is not installed on this host. Install via `brew install kubectl` or package manager.",
            }

        c_code, c_out, _ = _run_cli([kubectl, "config", "current-context"], timeout=5)
        current_ctx = c_out.splitlines()[0].strip() if c_code == 0 and c_out else ""

        ctx_code, ctx_out, _ = _run_cli([kubectl, "config", "get-contexts", "-o", "name"], timeout=5)
        contexts = [line.strip() for line in ctx_out.splitlines() if line.strip()] if ctx_code == 0 else []

        ns_code, ns_out, _ = _run_cli([kubectl, "get", "namespaces", "-o", "json"], timeout=8)
        if ns_code != 0:
            return {
                "installed": True,
                "connected": False,
                "current_context": current_ctx,
                "contexts": contexts,
                "namespaces": ["default"],
                "nodes": [],
                "pods": [],
                "deployments": [],
                "services": [],
                "message": ns_out[:300] or "No active Kubernetes cluster reachable from current kubeconfig.",
            }

        namespaces = ["default"]
        try:
            ns_data = json.loads(ns_out)
            namespaces = [item["metadata"]["name"] for item in ns_data.get("items", []) if item.get("metadata", {}).get("name")]
        except Exception:
            pass

        ns_args = ["--all-namespaces"] if (not namespace or namespace == "all") else ["-n", namespace]

        def _get_json_items(resource: str, extra: List[str]) -> List[Dict[str, Any]]:
            rc, ro, _ = _run_cli([kubectl, "get", resource, *extra, "-o", "json"], timeout=10)
            if rc != 0:
                return []
            try:
                return json.loads(ro).get("items", [])
            except Exception:
                return []

        raw_nodes = _get_json_items("nodes", [])
        nodes = []
        for n in raw_nodes:
            meta = n.get("metadata", {})
            status_obj = n.get("status", {})
            conds = status_obj.get("conditions", [])
            ready = any(c.get("type") == "Ready" and c.get("status") == "True" for c in conds)
            info = status_obj.get("nodeInfo", {})
            nodes.append({
                "name": meta.get("name", ""),
                "status": "Ready" if ready else "NotReady",
                "version": info.get("kubeletVersion", ""),
                "os": info.get("osImage", ""),
            })

        raw_pods = _get_json_items("pods", ns_args)
        pods = []
        for p in raw_pods[:100]:
            meta = p.get("metadata", {})
            st = p.get("status", {})
            c_statuses = st.get("containerStatuses") or []
            restarts = sum(int(c.get("restartCount", 0)) for c in c_statuses)
            ready_cnt = sum(1 for c in c_statuses if c.get("ready"))
            pods.append({
                "name": meta.get("name", ""),
                "namespace": meta.get("namespace", "default"),
                "phase": st.get("phase", "Unknown"),
                "ready": f"{ready_cnt}/{max(1, len(c_statuses))}",
                "restarts": restarts,
                "node": p.get("spec", {}).get("nodeName", ""),
            })

        raw_deps = _get_json_items("deployments", ns_args)
        deployments = []
        for d in raw_deps[:100]:
            meta = d.get("metadata", {})
            spec = d.get("spec", {})
            st = d.get("status", {})
            deployments.append({
                "name": meta.get("name", ""),
                "namespace": meta.get("namespace", "default"),
                "desired": int(spec.get("replicas", 1)),
                "ready": int(st.get("readyReplicas", 0)),
                "available": int(st.get("availableReplicas", 0)),
            })

        raw_svcs = _get_json_items("services", ns_args)
        services = []
        for s in raw_svcs[:100]:
            meta = s.get("metadata", {})
            spec = s.get("spec", {})
            ports = ", ".join(
                f"{p.get('port')}/{p.get('protocol', 'TCP')}" for p in (spec.get("ports") or [])
            )
            services.append({
                "name": meta.get("name", ""),
                "namespace": meta.get("namespace", "default"),
                "type": spec.get("type", "ClusterIP"),
                "cluster_ip": spec.get("clusterIP", ""),
                "ports": ports,
            })

        return {
            "installed": True,
            "connected": True,
            "current_context": current_ctx,
            "contexts": contexts,
            "namespaces": namespaces,
            "nodes": nodes,
            "pods": pods,
            "deployments": deployments,
            "services": services,
            "message": f"Connected to context '{current_ctx}'",
        }

    @classmethod
    async def run_k8s_manifest_action(
        cls,
        db: AsyncSession,
        task: Dict[str, Any],
        action: str = "apply",
    ) -> Dict[str, Any]:
        allowed = {"apply", "diff", "delete"}
        act = (action or "apply").strip().lower()
        if act not in allowed:
            raise ValueError(f"Unsupported Kubernetes action '{act}'.")

        K8S_DIR.mkdir(parents=True, exist_ok=True)
        manifest_path = K8S_DIR / f"manifest_{task['id']}.yaml"
        manifest_path.write_text(task.get("content") or "", encoding="utf-8")

        kubectl = _find_bin(("kubectl",))
        if not kubectl:
            msg = f"Manifest staged at {manifest_path}, but 'kubectl' is not installed on this host."
            run = await cls.append_run(
                db,
                task_id=int(task["id"]),
                name=task["name"],
                task_type="Kubernetes Manifest",
                status="Failed",
                trigger=f"kubectl {act}",
                duration_ms=5,
                output=msg,
            )
            return {"success": False, "run": run, "manifest_path": str(manifest_path)}

        cmd = [kubectl, act, "-f", str(manifest_path)]
        ns = (task.get("target") or "").strip()
        if ns and ns not in ("all", "Local demo"):
            cmd.extend(["-n", ns])

        code, out, ms = await asyncio.to_thread(_run_cli, cmd, None, 90)
        # kubectl diff returns 1 when differences exist, which is non-fatal
        ok = code == 0 or (act == "diff" and code == 1)
        status_str = "Success" if ok else "Failed"

        tasks = await cls.list_tasks(db)
        for t in tasks:
            if int(t["id"]) == int(task["id"]):
                t["status"] = status_str
                break
        await cls.save_tasks(db, tasks)

        run = await cls.append_run(
            db,
            task_id=int(task["id"]),
            name=task["name"],
            task_type="Kubernetes Manifest",
            status=status_str,
            trigger=f"kubectl {act}",
            duration_ms=ms,
            output=f"$ {' '.join(cmd)}\n{out}",
        )
        return {"success": ok, "run": run, "manifest_path": str(manifest_path)}

    # ------------------------------------------------------------------
    # Unified Task Runner (Jenkins / Ansible / Shell / Terraform / K8s)
    # ------------------------------------------------------------------
    @classmethod
    async def run_task(
        cls,
        db: AsyncSession,
        task: Dict[str, Any],
        dry_run: bool = False,
        action: Optional[str] = None,
    ) -> Dict[str, Any]:
        t_type = task.get("type", "Shell Script")
        if t_type == "Terraform Workspace":
            return await cls.run_terraform_action(db, task, action=action or ("plan" if dry_run else "apply"))
        if t_type == "Kubernetes Manifest":
            return await cls.run_k8s_manifest_action(db, task, action=action or ("diff" if dry_run else "apply"))

        blocked = check_prohibited(task.get("content", ""))
        if blocked:
            raise ValueError(f"Remove prohibited command: {blocked}")

        started = time.perf_counter()
        status_str = "Success"
        output = ""

        if t_type == "Jenkins Pipeline":
            res = await JenkinsService.trigger_build(
                jenkins_url=task.get("target") or "http://localhost:8080",
                job_name=task.get("jenkins_job_name") or task.get("name") or "pipeline",
                username="",
                token="",
            )
            status_str = "Success" if res.get("success") or res.get("status") == "SUCCESS" else "Failed"
            output = json.dumps(res, indent=2)
        elif t_type == "Ansible Playbook":
            val = AnsibleService.validate_playbook_syntax(task.get("content") or "")
            if not val.get("valid"):
                status_str = "Failed"
                output = f"YAML Validation Error: {val.get('error')}"
            else:
                res = await AnsibleService.run_playbook(
                    playbook_name=task.get("name", "playbook"),
                    content=task.get("content") or "",
                    inventory=task.get("target") or "localhost",
                    check_mode=dry_run,
                )
                status_str = "Success" if res.get("success") or res.get("status") == "SUCCESS" else "Failed"
                output = res.get("output") or json.dumps(res, indent=2)
        else:
            # Shell Script
            if dry_run:
                output = f"[dry-run] Validated shell script ({len((task.get('content') or '').splitlines())} lines). No command executed."
                status_str = "Success"
            else:
                code, out, _ = await asyncio.to_thread(
                    _run_cli,
                    ["/bin/sh", "-c", task.get("content") or "echo ok"],
                    None,
                    min(300, max(10, int(task.get("timeout") or 15) * 60)),
                )
                status_str = "Success" if code == 0 else "Failed"
                output = out

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        tasks = await cls.list_tasks(db)
        for t in tasks:
            if int(t["id"]) == int(task["id"]):
                t["status"] = status_str
                break
        await cls.save_tasks(db, tasks)

        run = await cls.append_run(
            db,
            task_id=int(task["id"]),
            name=task["name"],
            task_type=t_type,
            status=status_str,
            trigger="Dry-run" if dry_run else "Manual run",
            duration_ms=elapsed_ms,
            output=output,
        )
        return {"success": status_str == "Success", "run": run}
