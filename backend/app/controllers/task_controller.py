from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from app.services.task_queue import TaskQueueManager

router = APIRouter(prefix="/tasks", tags=["Task Queue & Real-Time Logs"])


@router.get("")
async def list_tasks(queue: Optional[str] = Query(None, description="Filter by queue name")):
    """Return active and recent tasks across all queues (or a specific queue) with live logs."""
    return TaskQueueManager.list_tasks(queue=queue)


@router.get("/{task_id}")
async def get_task(task_id: str):
    """Return a single task and its real-time log stream."""
    task = TaskQueueManager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.post("/{task_id}/cancel")
async def cancel_task(task_id: str):
    """Cancel a queued task before it starts executing."""
    ok = TaskQueueManager.cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="Task cannot be canceled (not queued or not found)")
    return {"success": True, "task_id": task_id}


@router.post("/clear")
async def clear_finished_tasks(queue: Optional[str] = Query(None, description="Optional queue filter")):
    """Remove completed, failed, and canceled tasks from the queue."""
    removed = TaskQueueManager.clear_finished(queue=queue)
    return {"success": True, "removed": removed}
