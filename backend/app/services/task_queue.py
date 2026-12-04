import asyncio
import inspect
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional


CATEGORY_QUEUE_MAP: Dict[str, str] = {
    "download": "downloads",
    "install": "installs",
    "update": "updates",
    "deploy": "deploys",
    "backup": "backups",
    "process": "default",
}


class TaskQueueManager:
    """
    Thread-safe multi-queue background task manager for CrossPanel.
    Supports multiple named queues (downloads, installs, updates, deploys, backups, default)
    and concurrent parallel execution via a worker pool with real-time log streaming.
    """

    _lock = threading.Lock()
    _tasks: Dict[str, Dict[str, Any]] = {}
    _executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="crosspanel-queue")
    _max_tasks = 150
    _max_logs_per_task = 3000

    @classmethod
    def resolve_queue(cls, category: str, queue: Optional[str] = None) -> str:
        if queue and queue.strip():
            return queue.strip().lower()
        return CATEGORY_QUEUE_MAP.get(category.lower(), "default")

    @classmethod
    def create_task(
        cls,
        title: str,
        category: str = "process",
        queue: Optional[str] = None,
        initial_status: str = "running",
    ) -> str:
        task_id = uuid.uuid4().hex[:10]
        now = datetime.utcnow().isoformat() + "Z"
        ts = datetime.now().strftime("%H:%M:%S")
        q_name = cls.resolve_queue(category, queue)
        with cls._lock:
            if len(cls._tasks) >= cls._max_tasks:
                finished_ids = [
                    tid for tid, t in cls._tasks.items()
                    if t["status"] in ("completed", "failed", "canceled")
                ]
                if finished_ids:
                    cls._tasks.pop(finished_ids[0], None)

            cls._tasks[task_id] = {
                "id": task_id,
                "title": title,
                "category": category,
                "queue": q_name,
                "status": initial_status,
                "progress": None,
                "started_at": now,
                "finished_at": None,
                "logs": [f"[{ts}] [{q_name}] {initial_status.capitalize()}: {title}"],
                "log_total": 1,
            }
        return task_id

    @classmethod
    def submit_task(
        cls,
        title: str,
        fn: Callable[..., Any],
        *args: Any,
        category: str = "process",
        queue: Optional[str] = None,
        **kwargs: Any,
    ) -> str:
        """
        Submits a sync or async callable to run concurrently in the multi-queue worker pool.
        Passes `task_id` if the callable accepts it or tracks completion automatically.
        """
        task_id = cls.create_task(title, category=category, queue=queue, initial_status="queued")

        def _runner() -> None:
            with cls._lock:
                t = cls._tasks.get(task_id)
                if not t or t["status"] == "canceled":
                    return
                t["status"] = "running"
            cls.append_log(task_id, f"Running in queue '{cls.resolve_queue(category, queue)}'...")
            try:
                sig = inspect.signature(fn)
                if "task_id" in sig.parameters:
                    result = fn(*args, task_id=task_id, **kwargs)
                else:
                    result = fn(*args, **kwargs)

                if inspect.iscoroutine(result):
                    result = asyncio.run(result)

                success = True
                msg = "Completed"
                if isinstance(result, dict):
                    success = bool(result.get("success", True))
                    msg = str(result.get("message") or ("Completed" if success else "Failed"))
                cls.complete_task(task_id, success=success, message=msg)
            except Exception as exc:
                cls.append_log(task_id, f"Exception: {exc}")
                cls.complete_task(task_id, success=False, message=str(exc))

        cls._executor.submit(_runner)
        return task_id

    @classmethod
    def cancel_task(cls, task_id: str) -> bool:
        now = datetime.utcnow().isoformat() + "Z"
        ts = datetime.now().strftime("%H:%M:%S")
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task or task["status"] != "queued":
                return False
            task["status"] = "canceled"
            task["finished_at"] = now
            task["logs"].append(f"[{ts}] [CANCELED] Task canceled before execution.")
            return True

    @classmethod
    def append_log(cls, task_id: str, line: str) -> None:
        if not task_id or not line:
            return
        ts = datetime.now().strftime("%H:%M:%S")
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task:
                return
            for part in str(line).splitlines():
                clean = part.rstrip()
                if clean:
                    task["logs"].append(f"[{ts}] {clean}")
                    task["log_total"] = int(task.get("log_total", len(task["logs"]) - 1)) + 1
            if len(task["logs"]) > cls._max_logs_per_task:
                task["logs"] = task["logs"][-cls._max_logs_per_task:]

    @classmethod
    def get_logs_since(cls, task_id: str, offset: int = 0) -> Optional[Dict[str, Any]]:
        """Return log lines appended after `offset` (monotonic line counter), for live streaming."""
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task:
                return None
            logs = task["logs"]
            total = int(task.get("log_total", len(logs)))
            base = total - len(logs)
            start = max(int(offset or 0) - base, 0)
            return {
                "id": task_id,
                "title": task.get("title", ""),
                "status": task.get("status", "running"),
                "started_at": task.get("started_at"),
                "finished_at": task.get("finished_at"),
                "lines": list(logs[start:]),
                "offset": total,
                "truncated": int(offset or 0) < base,
            }

    @classmethod
    def set_progress(cls, task_id: str, progress: Optional[int]) -> None:
        with cls._lock:
            task = cls._tasks.get(task_id)
            if task:
                task["progress"] = progress

    @classmethod
    def complete_task(cls, task_id: str, success: bool = True, message: str = "") -> None:
        now = datetime.utcnow().isoformat() + "Z"
        ts = datetime.now().strftime("%H:%M:%S")
        with cls._lock:
            task = cls._tasks.get(task_id)
            if not task:
                return
            task["status"] = "completed" if success else "failed"
            task["finished_at"] = now
            if success:
                task["progress"] = 100
            if message:
                task["logs"].append(f"[{ts}] {'[DONE]' if success else '[FAILED]'} {message}")
                task["log_total"] = int(task.get("log_total", len(task["logs"]) - 1)) + 1

    @classmethod
    def list_tasks(cls, queue: Optional[str] = None) -> Dict[str, Any]:
        with cls._lock:
            all_tasks = sorted(
                cls._tasks.values(),
                key=lambda t: t["started_at"],
                reverse=True,
            )
            queues_summary: Dict[str, Dict[str, int]] = {}
            for t in all_tasks:
                qn = t.get("queue", "default")
                if qn not in queues_summary:
                    queues_summary[qn] = {"running": 0, "queued": 0, "completed": 0, "failed": 0, "total": 0}
                queues_summary[qn]["total"] += 1
                st = t["status"]
                if st == "running":
                    queues_summary[qn]["running"] += 1
                elif st == "queued":
                    queues_summary[qn]["queued"] += 1
                elif st == "completed":
                    queues_summary[qn]["completed"] += 1
                else:
                    queues_summary[qn]["failed"] += 1

            filtered = (
                [t for t in all_tasks if t.get("queue") == queue.lower()]
                if queue and queue.strip() and queue.lower() != "all"
                else all_tasks
            )
            running_count = sum(1 for t in all_tasks if t["status"] in ("queued", "running"))
            queued_count = sum(1 for t in all_tasks if t["status"] == "queued")
            return {
                "running_count": running_count,
                "queued_count": queued_count,
                "total_count": len(all_tasks),
                "queues": queues_summary,
                "tasks": [
                    {
                        **t,
                        "logs": list(t["logs"][-200:]),
                    }
                    for t in filtered
                ],
            }

    @classmethod
    def get_task(cls, task_id: str) -> Optional[Dict[str, Any]]:
        with cls._lock:
            t = cls._tasks.get(task_id)
            if not t:
                return None
            return {**t, "logs": list(t["logs"])}

    @classmethod
    def clear_finished(cls, queue: Optional[str] = None) -> int:
        with cls._lock:
            to_delete = [
                tid for tid, t in cls._tasks.items()
                if t["status"] in ("completed", "failed", "canceled")
                and (not queue or queue.lower() == "all" or t.get("queue") == queue.lower())
            ]
            for tid in to_delete:
                cls._tasks.pop(tid, None)
            return len(to_delete)
