import { useEffect, useRef, useState } from "react";
import { ArrowDownToLine, CircleCheck, CircleX, Copy, Loader2, Terminal } from "lucide-react";
import { toast } from "sonner";
import { deployApi } from "@/api/deploy.api";
import type { DeployTaskLogSnapshot } from "@/types/deploy.types";
import { Pill } from "./ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

interface LiveBuildLogDialogProps {
  taskId: string | null;
  projectName: string;
  open: boolean;
  onClose: () => void;
  onCompleted?: (status: "completed" | "failed") => void;
}

function classifyLine(line: string): string {
  const low = line.toLowerCase();
  if (
    line.includes("FAILED") ||
    line.includes("[FAILED]") ||
    low.includes("error:") ||
    low.includes("traceback") ||
    low.includes("exception:") ||
    low.includes("oserror:")
  ) {
    return "text-destructive";
  }
  if (
    line.includes("[DONE]") ||
    line.includes("✓") ||
    low.includes("process running pid") ||
    low.includes("built build/web")
  ) {
    return "text-success";
  }
  if (
    line.includes("] [install]") ||
    line.includes("] [build]") ||
    line.includes("] [git]") ||
    line.includes("] [flutter") ||
    line.includes("] [docker") ||
    line.includes("] [dotnet") ||
    line.includes("] [start]")
  ) {
    return "text-cyan";
  }
  return "text-foreground/90";
}

export function LiveBuildLogDialog({
  taskId,
  projectName,
  open,
  onClose,
  onCompleted,
}: LiveBuildLogDialogProps) {
  const [lines, setLines] = useState<string[]>([]);
  const [status, setStatus] = useState<"running" | "queued" | "completed" | "failed" | "canceled">("running");
  const [elapsedSec, setElapsedSec] = useState(0);
  const [autoScroll, setAutoScroll] = useState(true);
  const [streamMode, setStreamMode] = useState<"sse" | "poll">("sse");

  const offsetRef = useRef(0);
  const completedNotifiedRef = useRef(false);
  const onCompletedRef = useRef(onCompleted);
  onCompletedRef.current = onCompleted;
  const scrollEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || !taskId) return;

    setLines([]);
    setStatus("running");
    setElapsedSec(0);
    offsetRef.current = 0;
    completedNotifiedRef.current = false;

    const startedAtMs = Date.now();
    const clock = setInterval(() => {
      setElapsedSec((Date.now() - startedAtMs) / 1000);
    }, 200);

    let disposed = false;
    let es: EventSource | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;

    const finish = (finalStatus: string) => {
      const normalized = finalStatus === "completed" ? "completed" : "failed";
      setStatus(normalized);
      clearInterval(clock);
      if (es) {
        es.close();
        es = null;
      }
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
      if (!completedNotifiedRef.current) {
        completedNotifiedRef.current = true;
        onCompletedRef.current?.(normalized);
      }
    };

    const applySnapshot = (snap: DeployTaskLogSnapshot) => {
      if (disposed) return;
      if (Array.isArray(snap.lines) && snap.lines.length > 0) {
        setLines((prev) => [...prev, ...snap.lines]);
      }
      if (typeof snap.offset === "number" && snap.offset > offsetRef.current) {
        offsetRef.current = snap.offset;
      }
      if (snap.status === "completed" || snap.status === "failed" || snap.status === "canceled") {
        finish(snap.status);
      } else {
        setStatus(snap.status === "queued" ? "queued" : "running");
      }
    };

    const startPolling = () => {
      if (disposed || pollTimer) return;
      setStreamMode("poll");
      const tick = async () => {
        if (disposed) return;
        try {
          const snap = await deployApi.getTaskLogs(taskId, offsetRef.current);
          applySnapshot(snap);
        } catch {
          // Wait for next tick
        }
      };
      void tick();
      pollTimer = setInterval(() => {
        void tick();
      }, 500);
    };

    const sseUrl = deployApi.getTaskStreamUrl(taskId, 0);
    if (sseUrl && typeof window !== "undefined" && "EventSource" in window) {
      setStreamMode("sse");
      try {
        es = new EventSource(sseUrl);
        es.addEventListener("log", (ev) => {
          try {
            const snap = JSON.parse((ev as MessageEvent).data) as DeployTaskLogSnapshot;
            applySnapshot(snap);
          } catch {
            // ignore malformed event
          }
        });
        es.addEventListener("done", (ev) => {
          try {
            const payload = JSON.parse((ev as MessageEvent).data) as { status?: string };
            finish(payload.status || "completed");
          } catch {
            finish("completed");
          }
        });
        es.onerror = () => {
          if (es) {
            es.close();
            es = null;
          }
          if (!disposed && !completedNotifiedRef.current) {
            startPolling();
          }
        };
      } catch {
        startPolling();
      }
    } else {
      startPolling();
    }

    return () => {
      disposed = true;
      clearInterval(clock);
      if (es) es.close();
      if (pollTimer) clearInterval(pollTimer);
    };
  }, [open, taskId]);

  useEffect(() => {
    if (autoScroll && scrollEndRef.current) {
      scrollEndRef.current.scrollIntoView({ behavior: "auto" });
    }
  }, [lines, autoScroll]);

  const isRunning = status === "running" || status === "queued";

  return (
    <Dialog open={open} onOpenChange={(isOpen) => { if (!isOpen) onClose(); }}>
      <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-4xl overflow-hidden flex flex-col">
        <DialogHeader>
          <div className="flex flex-wrap items-center justify-between gap-2 pr-6">
            <DialogTitle className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-cyan" />
              <span>{projectName || "Project"} · Live Build Logs</span>
            </DialogTitle>
            <div className="flex flex-wrap items-center gap-2">
              {isRunning ? (
                <Pill tone="warning">
                  <span className="inline-flex items-center gap-1">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Building ({streamMode === "sse" ? "SSE Live" : "Live"})
                  </span>
                </Pill>
              ) : status === "completed" ? (
                <Pill tone="success">
                  <span className="inline-flex items-center gap-1">
                    <CircleCheck className="h-3 w-3" />
                    Build Ready
                  </span>
                </Pill>
              ) : (
                <Pill tone="danger">
                  <span className="inline-flex items-center gap-1">
                    <CircleX className="h-3 w-3" />
                    Build Failed
                  </span>
                </Pill>
              )}
              <Pill tone="muted">{elapsedSec.toFixed(1)}s</Pill>
              <Pill tone="muted">{lines.length} lines</Pill>
            </div>
          </div>
          <DialogDescription>
            Real-time streaming stdout/stderr from git sync, dependency install, build, and process startup.
          </DialogDescription>
        </DialogHeader>

        <div className="flex items-center justify-end gap-2">
          <Button
            type="button"
            size="sm"
            variant={autoScroll ? "secondary" : "outline"}
            className="h-7 px-2.5 text-xs"
            onClick={() => setAutoScroll((v) => !v)}
          >
            <ArrowDownToLine className="h-3.5 w-3.5" />
            Auto-scroll: {autoScroll ? "ON" : "OFF"}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 px-2.5 text-xs"
            disabled={lines.length === 0}
            onClick={() => {
              navigator.clipboard?.writeText(lines.join("\n"));
              toast.success("Copied live build logs");
            }}
          >
            <Copy className="h-3.5 w-3.5" />
            Copy Logs
          </Button>
        </div>

        <div
          role="log"
          aria-live="polite"
          className="h-[56vh] overflow-auto rounded-xl border border-border bg-[#0b1020] p-4 font-mono text-xs leading-5"
        >
          {lines.length === 0 ? (
            <div className="flex items-center gap-2 text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan" />
              Connecting to live build stream...
            </div>
          ) : (
            lines.map((ln, idx) => (
              <div key={idx} className={cn("whitespace-pre-wrap break-words", classifyLine(ln))}>
                {ln}
              </div>
            ))
          )}
          <div ref={scrollEndRef} />
        </div>
      </DialogContent>
    </Dialog>
  );
}
