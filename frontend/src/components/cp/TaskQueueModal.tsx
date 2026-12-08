import { useEffect, useRef, useState } from "react";
import { Activity, CheckCircle2, Loader2, Trash2, XCircle, Terminal } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Pill } from "./ui";
import { tasksApi, type QueueTask } from "@/api/tasks.api";
import { cn } from "@/lib/utils";
import { confirmAction } from "./ConfirmActionDialog";

export function TaskQueueModal({
  open,
  onOpenChange,
  tasks,
  onRefresh,
  initialTaskId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tasks: QueueTask[];
  onRefresh: () => void;
  initialTaskId?: string | null;
}) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeQueue, setActiveQueue] = useState<string>("all");
  const logEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open && initialTaskId) {
      setActiveQueue("all");
      setSelectedId(initialTaskId);
    }
  }, [open, initialTaskId]);

  const queueNames = Array.from(new Set(tasks.map((t) => t.queue || "default")));
  const filteredTasks =
    activeQueue === "all" ? tasks : tasks.filter((t) => (t.queue || "default") === activeQueue);
  const selectedTask =
    filteredTasks.find((t) => t.id === selectedId) ?? filteredTasks[0] ?? null;

  useEffect(() => {
    if (open && filteredTasks.length > 0 && !filteredTasks.some((t) => t.id === selectedId)) {
      setSelectedId(filteredTasks[0]!.id);
    }
  }, [open, filteredTasks, selectedId]);

  useEffect(() => {
    if (open) {
      logEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [open, selectedTask?.logs.length]);

  const handleClear = async () => {
    const confirmed = await confirmAction({
      title: "Clear Finished Task Queue History?",
      description: `Confirm clearing all completed and failed background task records in the "${activeQueue}" queue.`,
      target: `Queue: ${activeQueue}`,
      category: "Task History Cleanup",
      impact: "Historical execution logs for finished tasks will be removed from the queue monitor. Currently running tasks will not be affected.",
      tone: "warning",
      confirmLabel: "Yes, Clear Finished",
    });
    if (!confirmed) return;
    try {
      await tasksApi.clear(activeQueue);
      onRefresh();
    } catch {
      // Ignore
    }
  };

  const toneForStatus = (status: string) =>
    status === "completed"
      ? "success"
      : status === "failed" || status === "canceled"
      ? "danger"
      : "primary";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[85dvh] w-[calc(100%-2rem)] max-w-4xl flex-col overflow-hidden">
        <DialogHeader>
          <div className="flex flex-wrap items-center justify-between gap-2 pr-6">
            <div>
              <DialogTitle className="flex items-center gap-2">
                <Activity className="h-5 w-5 text-cyan" />
                Multi-Queue Tasks &amp; Real-Time Logs
              </DialogTitle>
              <DialogDescription>
                Concurrent downloads, installs, updates, deployments, and backups.
              </DialogDescription>
            </div>
            <Button size="sm" variant="outline" onClick={handleClear} disabled={filteredTasks.length === 0}>
              <Trash2 className="h-4 w-4" />
              Clear Finished
            </Button>
          </div>
          {queueNames.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-2">
              {["all", ...queueNames].map((q) => {
                const count =
                  q === "all"
                    ? tasks.length
                    : tasks.filter((t) => (t.queue || "default") === q).length;
                return (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setActiveQueue(q)}
                    className={cn(
                      "rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors",
                      activeQueue === q
                        ? "border-cyan bg-cyan/15 text-cyan"
                        : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                    )}
                  >
                    {q} ({count})
                  </button>
                );
              })}
            </div>
          )}
        </DialogHeader>

        {filteredTasks.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-14 text-center text-muted-foreground">
            <Terminal className="mb-3 h-8 w-8 opacity-60" />
            <p className="text-sm font-medium">No active or recent tasks in this queue.</p>
            <p className="mt-1 text-xs">Downloads, service installs, updates, and deployments appear here in real time.</p>
          </div>
        ) : (
          <div className="grid min-h-0 flex-1 gap-4 md:grid-cols-[280px_minmax(0,1fr)]">
            <div className="space-y-2 overflow-y-auto pr-1">
              {filteredTasks.map((task) => {
                const isSelected = selectedTask?.id === task.id;
                return (
                  <button
                    key={task.id}
                    type="button"
                    onClick={() => setSelectedId(task.id)}
                    className={cn(
                      "w-full rounded-lg border p-3 text-left transition-colors",
                      isSelected
                        ? "border-cyan bg-cyan/10"
                        : "border-border bg-card hover:bg-accent/50"
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-2 text-xs font-semibold">{task.title}</span>
                      {task.status === "running" || task.status === "queued" ? (
                        <Loader2 className="h-4 w-4 shrink-0 animate-spin text-cyan" />
                      ) : task.status === "completed" ? (
                        <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
                      ) : (
                        <XCircle className="h-4 w-4 shrink-0 text-destructive" />
                      )}
                    </div>
                    <div className="mt-2 flex items-center justify-between gap-2">
                      <Pill tone={toneForStatus(task.status)}>{task.status}</Pill>
                      <span className="font-mono text-[10px] text-muted-foreground">
                        {typeof task.progress === "number"
                          ? `${task.progress}% · `
                          : ""}
                        {task.queue || "default"} · {task.category}
                      </span>
                    </div>
                    {typeof task.progress === "number" && (
                      <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-secondary">
                        <div
                          className={cn(
                            "h-full transition-all duration-300",
                            task.status === "failed" || task.status === "canceled"
                              ? "bg-destructive"
                              : task.status === "completed"
                              ? "bg-success"
                              : "bg-cyan"
                          )}
                          style={{ width: `${Math.max(0, Math.min(100, task.progress))}%` }}
                        />
                      </div>
                    )}
                  </button>
                );
              })}
            </div>

            <div className="flex min-h-[260px] flex-col overflow-hidden rounded-lg border border-border bg-secondary/70">
              <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2 text-xs">
                <span className="truncate font-semibold">{selectedTask?.title}</span>
                <span className="shrink-0 font-mono text-muted-foreground">
                  {typeof selectedTask?.progress === "number"
                    ? `${selectedTask.progress}% · `
                    : ""}
                  {selectedTask?.logs.length ?? 0} lines
                </span>
              </div>
              {typeof selectedTask?.progress === "number" && (
                <div className="h-1 w-full overflow-hidden bg-secondary">
                  <div
                    className={cn(
                      "h-full transition-all duration-300",
                      selectedTask.status === "failed" || selectedTask.status === "canceled"
                        ? "bg-destructive"
                        : selectedTask.status === "completed"
                        ? "bg-success"
                        : "bg-cyan"
                    )}
                    style={{ width: `${Math.max(0, Math.min(100, selectedTask.progress))}%` }}
                  />
                </div>
              )}
              <pre className="flex-1 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-xs leading-6">
                {selectedTask?.logs.join("\n") || "Waiting for log output..."}
                <div ref={logEndRef} />
              </pre>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
