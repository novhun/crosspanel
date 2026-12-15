import { useState } from "react";
import { BookOpen, Cloud, ExternalLink, Sparkles, Building2, X, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export const CROSSTECH_LINKS = {
  cloud: "https://cloud.crosstech.asia",
  studio: "https://crosstech.asia",
  docs: "https://crosspanel.crosstech.asia/guides",
} as const;

const DISMISS_KEY = "cp_crosstech_promo_compact";

/**
 * High-visibility, non-intrusive promotional banner for the Home Dashboard (`/`).
 * Promotes CrossTech Cloud, CrossTech Studio, and CrossPanel Docs & Guides.
 */
export function CrossTechHomePromoBanner({ className }: { className?: string }) {
  const [compact, setCompact] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    try {
      return sessionStorage.getItem(DISMISS_KEY) === "1";
    } catch {
      return false;
    }
  });

  const toggleCompact = (next: boolean) => {
    setCompact(next);
    try {
      if (next) sessionStorage.setItem(DISMISS_KEY, "1");
      else sessionStorage.removeItem(DISMISS_KEY);
    } catch {
      // ignore storage errors
    }
  };

  if (compact) {
    return (
      <div
        className={cn(
          "flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyan/30 bg-gradient-to-r from-primary/10 via-cyan/5 to-card px-4 py-2 text-xs",
          className
        )}
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-cyan/15 px-2 py-0.5 font-semibold text-cyan">
            <Sparkles className="h-3 w-3" /> CrossTech Cloud
          </span>
          <span className="text-muted-foreground">
            Deploy faster with managed NVMe cloud servers &amp; infrastructure.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <a
            href={CROSSTECH_LINKS.cloud}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-md bg-gradient-primary px-2.5 py-1 font-semibold text-primary-foreground transition hover:opacity-90"
          >
            <Cloud className="h-3 w-3" /> Try Cloud <ExternalLink className="h-3 w-3" />
          </a>
          <a
            href={CROSSTECH_LINKS.studio}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-md border border-border bg-secondary/60 px-2.5 py-1 font-medium text-foreground hover:border-cyan/50"
          >
            <Building2 className="h-3 w-3 text-cyan" /> Studio
          </a>
          <a
            href={CROSSTECH_LINKS.docs}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-md border border-border bg-secondary/60 px-2.5 py-1 font-medium text-foreground hover:border-cyan/50"
          >
            <BookOpen className="h-3 w-3 text-success" /> Docs
          </a>
          <button
            type="button"
            onClick={() => toggleCompact(false)}
            aria-label="Expand CrossTech promotion banner"
            title="Expand banner"
            className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
          >
            <ChevronDown className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    );
  }

  return (
    <section
      aria-label="CrossTech Cloud & Ecosystem Promotion"
      className={cn(
        "relative overflow-hidden rounded-2xl border border-cyan/35 bg-gradient-to-r from-primary/15 via-card to-cyan/10 p-4 shadow-card sm:p-5",
        className
      )}
    >
      {/* Subtle decorative glow */}
      <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-cyan/15 blur-3xl" />
      <div className="pointer-events-none absolute -bottom-20 left-1/3 h-40 w-40 rounded-full bg-primary/15 blur-3xl" />

      <div className="relative flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan/40 bg-cyan/15 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider text-cyan">
              <Sparkles className="h-3 w-3" /> Official Cloud Partner
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-success/40 bg-success/10 px-2.5 py-0.5 text-[11px] font-semibold text-success">
              High-Speed NVMe · Asia Ready
            </span>
          </div>

          <h2 className="font-display text-lg font-bold tracking-tight text-foreground sm:text-xl">
            Power Your Panel with <span className="text-cyan">CrossTech Cloud</span>
          </h2>
          <p className="max-w-2xl text-xs text-muted-foreground sm:text-sm">
            Launch scalable cloud VPS, block storage, and production hosting in seconds at{" "}
            <a
              href={CROSSTECH_LINKS.cloud}
              target="_blank"
              rel="noopener noreferrer"
              className="font-mono font-medium text-cyan hover:underline"
            >
              cloud.crosstech.asia
            </a>
            — built by{" "}
            <a
              href={CROSSTECH_LINKS.studio}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-foreground hover:text-cyan hover:underline"
            >
              CrossTech Studio
            </a>
            .
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 lg:shrink-0">
          <a
            href={CROSSTECH_LINKS.cloud}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground shadow-glow transition hover:-translate-y-0.5 hover:opacity-95"
          >
            <Cloud className="h-4 w-4" />
            Launch CrossTech Cloud
            <ExternalLink className="h-3.5 w-3.5 opacity-85" />
          </a>

          <a
            href={CROSSTECH_LINKS.studio}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-background/70 px-3.5 py-2.5 text-xs font-semibold text-foreground backdrop-blur-sm transition hover:border-cyan/50 hover:bg-secondary/80"
          >
            <Building2 className="h-4 w-4 text-cyan" />
            CrossTech Studio
            <ExternalLink className="h-3 w-3 text-muted-foreground" />
          </a>

          <a
            href={CROSSTECH_LINKS.docs}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-background/70 px-3.5 py-2.5 text-xs font-semibold text-foreground backdrop-blur-sm transition hover:border-success/50 hover:bg-secondary/80"
          >
            <BookOpen className="h-4 w-4 text-success" />
            Docs &amp; Guides
            <ExternalLink className="h-3 w-3 text-muted-foreground" />
          </a>

          <button
            type="button"
            onClick={() => toggleCompact(true)}
            aria-label="Minimize CrossTech promotion banner"
            title="Minimize to compact badge"
            className="rounded-lg p-1.5 text-muted-foreground transition hover:bg-secondary hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>
    </section>
  );
}

/**
 * Compact promotional badge card for the AppShell Sidebar bottom.
 */
export function CrossTechSidebarPromo() {
  return (
    <div className="mx-3 mb-2 rounded-xl border border-cyan/35 bg-gradient-to-br from-primary/15 via-card to-cyan/10 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 font-display text-xs font-bold text-cyan">
          <Cloud className="h-3.5 w-3.5" /> CrossTech Cloud
        </span>
        <span className="rounded-full bg-cyan/15 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wider text-cyan">
          Cloud
        </span>
      </div>
      <p className="mt-1 text-[11px] leading-snug text-muted-foreground">
        Fast cloud VPS &amp; block storage ready for CrossPanel.
      </p>
      <a
        href={CROSSTECH_LINKS.cloud}
        target="_blank"
        rel="noopener noreferrer"
        className="mt-2.5 flex w-full items-center justify-center gap-1.5 rounded-lg bg-gradient-primary px-2.5 py-1.5 text-xs font-semibold text-primary-foreground shadow-glow transition hover:opacity-95"
      >
        Deploy on Cloud <ExternalLink className="h-3 w-3" />
      </a>
      <div className="mt-2 grid grid-cols-2 gap-1.5">
        <a
          href={CROSSTECH_LINKS.studio}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center justify-center gap-1 rounded-md border border-border/80 bg-background/60 px-2 py-1 text-[11px] font-medium text-muted-foreground transition hover:border-cyan/50 hover:text-foreground"
        >
          <Building2 className="h-3 w-3 text-cyan" />
          Studio
        </a>
        <a
          href={CROSSTECH_LINKS.docs}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center justify-center gap-1 rounded-md border border-border/80 bg-background/60 px-2 py-1 text-[11px] font-medium text-muted-foreground transition hover:border-success/50 hover:text-foreground"
        >
          <BookOpen className="h-3 w-3 text-success" />
          Docs
        </a>
      </div>
    </div>
  );
}
