import type { ReactNode, ComponentType } from "react";
import { cn } from "@/lib/utils";

export function Panel({ title, icon: Icon, action, className, children }: { title?: string; icon?: ComponentType<{ className?: string }>; action?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section className={cn("glass min-w-0 rounded-xl p-4 sm:p-5", className)}>
      {title && (
        <div className="mb-4 flex items-center gap-2.5">
          {Icon && <Icon className="h-[18px] w-[18px] text-muted-foreground" />}
          <h2 className="font-display text-[15px] font-semibold tracking-tight">{title}</h2>
          <div className="ml-auto">{action}</div>
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, desc, action }: { title: string; desc: string; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-border pb-5">
      <div className="min-w-0">
        <h1 className="font-display text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{desc}</p>
      </div>
      {action}
    </div>
  );
}

export function Pill({ tone = "success", children }: { tone?: "success" | "danger" | "warning" | "muted" | "primary"; children: ReactNode }) {
  const t = {
    success: "border-success/25 bg-success/10 text-success",
    danger: "border-destructive/25 bg-destructive/10 text-destructive",
    warning: "border-warning/25 bg-warning/10 text-warning",
    muted: "border-border bg-muted/60 text-muted-foreground",
    primary: "border-primary/25 bg-primary/10 text-cyan",
  }[tone];
  return <span className={cn("inline-flex items-center whitespace-nowrap rounded-md border px-2 py-0.5 text-[11px] font-medium leading-4", t)}>{children}</span>;
}

export function Btn({ variant = "primary", className, children, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "success" | "danger" }) {
  const v = {
    primary: "bg-primary text-primary-foreground shadow-glow hover:bg-primary/90",
    ghost: "border border-border bg-secondary/60 hover:bg-accent",
    success: "bg-success text-success-foreground hover:bg-success/90",
    danger: "bg-destructive text-destructive-foreground hover:bg-destructive/90",
  }[variant];
  return <button {...p} className={cn("inline-flex h-9 items-center justify-center gap-2 rounded-md px-3.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50", v, className)}>{children}</button>;
}

export const inputCls = "h-9 w-full rounded-md border border-input bg-background/60 px-3 text-sm outline-none transition-colors placeholder:text-muted-foreground/70 focus:border-ring focus:ring-2 focus:ring-ring/30";

export function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead><tr className="border-b border-border bg-muted/30 text-left text-[11px] uppercase tracking-[0.06em] text-muted-foreground">{head.map((h) => <th key={h} className="px-3 py-2.5 font-medium">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-b border-border/60 transition-colors last:border-0 hover:bg-accent/40">{r.map((c, j) => <td key={j} className="px-3 py-2.5">{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
