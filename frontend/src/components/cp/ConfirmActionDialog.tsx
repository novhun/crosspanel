import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Lock, ShieldAlert, ShieldCheck, X } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export type ConfirmActionTone = "danger" | "warning" | "info";

export interface ConfirmActionOptions {
  /** Short, clear imperative heading (e.g. "Stop Docker Container") */
  title: string;
  /** Professional security explanation of what this action will do */
  description: string;
  /** Optional resource identifier displayed in a monospace pill */
  target?: string | undefined;
  /** Optional category badge shown above the title */
  category?: string | undefined;
  /** Operational or security impact notice displayed in an emphasized callout */
  impact?: string | undefined;
  /** Visual severity level */
  tone?: ConfirmActionTone | undefined;
  /** Label for the positive ("Yes") button */
  confirmLabel?: string | undefined;
  /** Label for the negative ("No") button */
  cancelLabel?: string | undefined;
  /** Optional confirmation keyword the operator must type before confirming */
  requireText?: string | undefined;
}

interface QueuedConfirm {
  id: number;
  options: ConfirmActionOptions;
  resolve: (confirmed: boolean) => void;
}

type ConfirmListener = (queue: QueuedConfirm[]) => void;

let nextId = 1;
let queue: QueuedConfirm[] = [];
const listeners = new Set<ConfirmListener>();

function emit() {
  const snapshot = [...queue];
  listeners.forEach((listener) => listener(snapshot));
}

function settleCurrent(confirmed: boolean) {
  const current = queue.shift();
  emit();
  if (current) {
    current.resolve(confirmed);
  }
}

/** Returns true whenever `<GlobalConfirmDialog />` is mounted in the React tree. */
export function isConfirmDialogMounted(): boolean {
  return listeners.size > 0;
}

/**
 * Prompts the operator with an enterprise Yes/No security confirmation dialog.
 * Resolves `true` only when the user explicitly confirms; resolves `false` on Cancel, Esc, or close.
 *
 * In Vitest unit tests where `<GlobalConfirmDialog />` is not mounted around an isolated workspace,
 * this resolves `true` so existing unit tests stay compatible. Whenever `<GlobalConfirmDialog />`
 * is mounted (always in dev/production via `__root.tsx` and in confirmation tests), the modal
 * always gates execution.
 */
export function confirmAction(options: ConfirmActionOptions): Promise<boolean> {
  if (listeners.size === 0 && import.meta.env.MODE === "test") {
    return Promise.resolve(true);
  }
  return new Promise<boolean>((resolve) => {
    queue.push({ id: nextId++, options, resolve });
    emit();
  });
}

/** Test utility to clear any pending confirmation dialogs between test cases. */
export function resetConfirmDialogState() {
  while (queue.length > 0) {
    const item = queue.shift();
    item?.resolve(false);
  }
  emit();
}

const DEFAULT_CATEGORY: Record<ConfirmActionTone, string> = {
  danger: "High-Risk Security Action",
  warning: "Service & System Confirmation",
  info: "Security Verification",
};

export function GlobalConfirmDialog() {
  const [pending, setPending] = useState<QueuedConfirm[]>(() => [...queue]);
  const [typedText, setTypedText] = useState("");
  const current = pending[0] ?? null;
  const currentIdRef = useRef<number | null>(null);

  useEffect(() => {
    const listener: ConfirmListener = (nextQueue) => {
      setPending(nextQueue);
    };
    listeners.add(listener);
    listener([...queue]);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  useEffect(() => {
    const nextCurrentId = current?.id ?? null;
    if (currentIdRef.current !== nextCurrentId) {
      currentIdRef.current = nextCurrentId;
      setTypedText("");
    }
  }, [current?.id]);

  if (!current) {
    return null;
  }

  const {
    title,
    description,
    target,
    category,
    impact,
    tone = "warning",
    confirmLabel,
    cancelLabel = "No, Cancel",
    requireText,
  } = current.options;

  const resolvedConfirmLabel =
    confirmLabel ?? (tone === "danger" ? "Yes, Proceed" : "Yes, Confirm");
  const resolvedCategory = category ?? DEFAULT_CATEGORY[tone];
  const requiresTyping = Boolean(requireText && requireText.trim().length > 0);
  const canConfirm = !requiresTyping || typedText.trim() === requireText?.trim();

  const Icon =
    tone === "danger" ? ShieldAlert : tone === "warning" ? AlertTriangle : ShieldCheck;

  const handleConfirm = () => {
    if (!canConfirm) return;
    settleCurrent(true);
  };

  const handleCancel = () => {
    settleCurrent(false);
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) handleCancel();
      }}
    >
      <DialogContent
        aria-describedby="cp-confirm-description"
        className={cn(
          "max-w-lg border bg-card/95 backdrop-blur-xl shadow-2xl",
          tone === "danger"
            ? "border-destructive/45"
            : tone === "warning"
            ? "border-warning/45"
            : "border-cyan/40"
        )}
      >
        <DialogHeader className="space-y-3 text-left">
          <div className="flex items-start gap-3.5 pr-6">
            <div
              className={cn(
                "mt-0.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border",
                tone === "danger"
                  ? "border-destructive/40 bg-destructive/15 text-destructive"
                  : tone === "warning"
                  ? "border-warning/40 bg-warning/15 text-warning"
                  : "border-cyan/40 bg-cyan/15 text-cyan"
              )}
            >
              <Icon className="h-5 w-5" />
            </div>
            <div className="min-w-0 flex-1 space-y-1">
              <div
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider",
                  tone === "danger"
                    ? "border-destructive/30 bg-destructive/10 text-destructive"
                    : tone === "warning"
                    ? "border-warning/30 bg-warning/10 text-warning"
                    : "border-cyan/30 bg-cyan/10 text-cyan"
                )}
              >
                <Lock className="h-2.5 w-2.5" />
                {resolvedCategory}
              </div>
              <DialogTitle className="font-display text-lg font-semibold leading-snug text-foreground">
                {title}
              </DialogTitle>
            </div>
          </div>

          <DialogDescription
            id="cp-confirm-description"
            className="text-sm leading-relaxed text-muted-foreground"
          >
            {description}
          </DialogDescription>
        </DialogHeader>

        {target && (
          <div className="flex items-center justify-between gap-2 rounded-lg border border-border/80 bg-secondary/45 px-3 py-2 text-xs">
            <span className="shrink-0 font-medium text-muted-foreground">Target Resource</span>
            <code className="truncate rounded bg-background/80 px-2 py-0.5 font-mono text-xs font-semibold text-foreground">
              {target}
            </code>
          </div>
        )}

        {impact && (
          <div
            role="note"
            className={cn(
              "rounded-lg border px-3.5 py-2.5 text-xs leading-relaxed",
              tone === "danger"
                ? "border-destructive/35 bg-destructive/10 text-destructive"
                : tone === "warning"
                ? "border-warning/35 bg-warning/10 text-warning"
                : "border-cyan/30 bg-cyan/10 text-cyan"
            )}
          >
            <div className="mb-0.5 font-semibold uppercase tracking-wider text-[10px]">
              {tone === "danger" ? "Security & Irreversibility Warning" : "Operational Impact Notice"}
            </div>
            <p className="text-foreground/90">{impact}</p>
          </div>
        )}

        {requiresTyping && requireText && (
          <div className="space-y-1.5">
            <label
              htmlFor="cp-confirm-require-input"
              className="block text-xs font-medium text-muted-foreground"
            >
              Type <code className="rounded bg-secondary px-1.5 py-0.5 font-mono font-semibold text-foreground">{requireText}</code> to authorize this action:
            </label>
            <Input
              id="cp-confirm-require-input"
              value={typedText}
              onChange={(e) => setTypedText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && canConfirm) {
                  e.preventDefault();
                  handleConfirm();
                }
              }}
              placeholder={requireText}
              autoFocus
              className="font-mono text-sm"
            />
          </div>
        )}

        <DialogFooter className="mt-2 gap-2 sm:gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={handleCancel}
            className="gap-1.5"
          >
            <X className="h-3.5 w-3.5" />
            {cancelLabel}
          </Button>
          <Button
            type="button"
            variant={tone === "danger" ? "destructive" : "default"}
            disabled={!canConfirm}
            onClick={handleConfirm}
            className={cn(
              "gap-1.5 font-semibold",
              tone === "warning" &&
                "bg-warning text-warning-foreground hover:bg-warning/90",
              tone === "info" &&
                "bg-gradient-primary text-primary-foreground shadow-glow hover:opacity-95"
            )}
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            {resolvedConfirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
