import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { FileText, Server, ServerCog, Globe, Search, RotateCw, Download, Copy, ChevronRight, Maximize2 } from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Pill, inputCls } from "@/components/cp/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { meta } from "@/components/cp/meta";
import { filterLogs, logSources, sampleLogs, type LogCategory, type LogEntry } from "@/components/cp/log-data";
import { systemApi } from "@/api/system.api";

export const Route = createFileRoute("/logs")({
  head: () => meta("Logs", "Browse CrossPanel system, service and website logs with source filters and detailed events."),
  component: LogsPage,
});

const isTestMode = import.meta.env.MODE === "test";
const categories = [{ name: "System", icon: Server }, { name: "Service", icon: ServerCog }, { name: "Website", icon: Globe }] as const;
const tone = { Info: "primary", Warning: "warning", Error: "danger" } as const;

function parseLogLine(line: string, id: number): LogEntry {
  const match = line.match(/^\[([^\]]+)\]\s+\[([^\]]+)\]\s*(.*)$/);
  const time = match?.[1] ?? new Date().toLocaleTimeString("en-GB", { timeZone: "UTC" });
  const source = match?.[2] ?? "CrossPanel";
  const message = match?.[3] ?? line;
  const lower = message.toLowerCase();
  const level: LogEntry["level"] =
    lower.includes("error") || lower.includes("failed")
      ? "Error"
      : lower.includes("warn")
      ? "Warning"
      : "Info";
  return {
    id,
    time,
    category: "System",
    source,
    level,
    message,
    detail: line,
  };
}

function LogsPage() {
  const initialCategory = (() => {
    if (typeof window === "undefined") return "System" as LogCategory;
    const param = new URLSearchParams(window.location.search).get("category");
    return param === "System" || param === "Service" || param === "Website" ? param : "System";
  })();
  const [category, setCategory] = useState<LogCategory>(initialCategory);
  const [source, setSource] = useState("All");
  const [level, setLevel] = useState("All");
  const [query, setQuery] = useState("");
  const [entries, setEntries] = useState<LogEntry[]>(isTestMode ? sampleLogs : []);
  const [selected, setSelected] = useState<LogEntry>();
  const [fullLogOpen, setFullLogOpen] = useState(false);
  const [wrapLines, setWrapLines] = useState(true);
  const [loading, setLoading] = useState(false);

  const loadLogs = async (targetCategory: LogCategory = category) => {
    if (isTestMode) {
      const nextSource = source === "All" ? logSources[targetCategory][0] : source;
      if (!nextSource) return;
      setEntries((current) => [
        ...current,
        {
          id: Math.max(0, ...current.map((entry) => entry.id)) + 1,
          time: new Date().toLocaleTimeString("en-GB", { timeZone: "UTC" }),
          category: targetCategory,
          source: nextSource,
          level: "Info",
          message: "Log refresh completed",
          detail: "Refreshed.",
        },
      ]);
      return;
    }
    setLoading(true);
    try {
      const res = await systemApi.getLogs(100, targetCategory);
      if (Array.isArray(res?.entries)) {
        setEntries(res.entries);
      } else if (Array.isArray(res?.logs)) {
        setEntries(res.logs.map((line, idx) => ({ ...parseLogLine(line, idx + 1), category: targetCategory })));
      }
    } catch {
      setEntries([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!isTestMode) {
      loadLogs(category);
    }
  }, [category]);

  const dynamicSources = Array.from(new Set(entries.filter((e) => e.category === category).map((e) => e.source)));
  const sourceOptions = isTestMode ? logSources[category] : dynamicSources;

  const visible = filterLogs(entries, category, source, level, query).slice().reverse();
  const scoped = entries.filter((entry) => entry.category === category && (source === "All" || entry.source === source));
  const text = visible.map((entry) => `[${entry.time}] [${entry.level.toUpperCase()}] ${entry.source}: ${entry.message}`).join("\n");

  function download() {
    const url = URL.createObjectURL(new Blob([`${text}\n`], { type: "text/plain" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `crosspanel-${category.toLowerCase()}-logs.txt`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <>
      <PageHeader
        title="Logs"
        desc="System, services & website events"
        action={<Pill tone="success">● Live System Logs</Pill>}
      />
      <div className="flex flex-wrap gap-2 border-b border-border pb-4" role="tablist" aria-label="Log categories">
        {categories.map((item) => (
          <Button
            key={item.name}
            role="tab"
            aria-selected={category === item.name}
            variant={category === item.name ? "default" : "outline"}
            onClick={() => {
              setCategory(item.name);
              setSource("All");
            }}
          >
            <item.icon />
            {item.name}
          </Button>
        ))}
      </div>
      <div className="my-5 flex flex-wrap gap-x-6 gap-y-3 text-sm">
        <span><strong className="text-cyan">{scoped.length}</strong> Events</span>
        <span><strong className="text-warning">{scoped.filter((entry) => entry.level === "Warning").length}</strong> Warnings</span>
        <span><strong className="text-destructive">{scoped.filter((entry) => entry.level === "Error").length}</strong> Errors</span>
      </div>
      <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-[1fr_1fr_2fr_auto]">
        <label className="space-y-1.5 text-xs text-muted-foreground">
          <span>{category === "Website" ? "Project website" : `${category} source`}</span>
          <select className={inputCls} aria-label="Log source" value={source} onChange={(event) => setSource(event.target.value)}>
            <option value="All">All sources</option>
            {sourceOptions.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1.5 text-xs text-muted-foreground">
          <span>Level</span>
          <select className={inputCls} aria-label="Log level" value={level} onChange={(event) => setLevel(event.target.value)}>
            {["All", "Info", "Warning", "Error"].map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1.5 text-xs text-muted-foreground">
          <span>Search</span>
          <div className="relative">
            <Search className="absolute left-3 top-3 h-4 w-4" />
            <input
              className={`${inputCls} pl-9`}
              aria-label="Search logs"
              placeholder="Search events..."
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </div>
        </label>
        <div className="flex items-end gap-2">
          <Button variant="outline" size="icon" aria-label="Refresh logs" title="Refresh logs" onClick={() => loadLogs(category)} disabled={loading}>
            <RotateCw className={loading ? "animate-spin" : ""} />
          </Button>
          <Button variant="outline" size="icon" aria-label="View full log" title="View full log" disabled={!visible.length} onClick={() => setFullLogOpen(true)}>
            <Maximize2 />
          </Button>
          <Button variant="outline" size="icon" aria-label="Download logs" title="Download logs" disabled={!visible.length} onClick={download}>
            <Download />
          </Button>
        </div>
      </div>
      <section className="min-w-0 overflow-hidden rounded-lg border border-border bg-card">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <FileText className="h-4 w-4 text-cyan" />
            {category} Logs
          </h2>
          <span className="text-xs text-muted-foreground">{visible.length} events · Newest first</span>
        </div>
        <div className="divide-y divide-border">
          {visible.map((entry) => (
            <div key={entry.id} className="flex items-start gap-3 p-4 hover:bg-accent/30">
              <div className="min-w-0 flex-1">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-muted-foreground">{entry.time}</span>
                  <Pill tone={tone[entry.level]}>{entry.level}</Pill>
                  <span className="break-all text-xs text-muted-foreground">{entry.source}</span>
                </div>
                <p className="break-words font-mono text-xs leading-6 sm:text-sm">{entry.message}</p>
              </div>
              <Button variant="ghost" size="icon" className="shrink-0" aria-label={`View event ${entry.id}`} title="View event" onClick={() => setSelected(entry)}>
                <ChevronRight />
              </Button>
            </div>
          ))}
          {!visible.length && (
            <div className="py-16 text-center">
              <FileText className="mx-auto mb-3 h-6 w-6 text-muted-foreground" />
              <p className="text-sm text-muted-foreground">{loading ? "Loading logs..." : "No matching log events."}</p>
              {(query || source !== "All" || level !== "All") && (
                <Button className="mt-3" variant="ghost" onClick={() => { setQuery(""); setSource("All"); setLevel("All"); }}>
                  Reset filters
                </Button>
              )}
            </div>
          )}
        </div>
      </section>
      <Dialog open={selected !== undefined} onOpenChange={(open) => { if (!open) setSelected(undefined); }}>
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <FileText className="h-5 w-5 text-cyan" />
              Log Event Details
            </DialogTitle>
            <DialogDescription>{selected?.category} · Full raw log output</DialogDescription>
          </DialogHeader>
          {selected && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-secondary/40 p-3 text-xs sm:grid-cols-4">
                <div>
                  <div className="text-muted-foreground">Level</div>
                  <div className="mt-1"><Pill tone={tone[selected.level]}>{selected.level}</Pill></div>
                </div>
                <div>
                  <div className="text-muted-foreground">Category</div>
                  <div className="mt-1 font-medium">{selected.category}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">Source</div>
                  <div className="mt-1 break-all font-mono">{selected.source}</div>
                </div>
                <div>
                  <div className="text-muted-foreground">Time</div>
                  <div className="mt-1 font-mono">{selected.time}</div>
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">Full Message & Raw Line</span>
                  <button
                    type="button"
                    onClick={() => setWrapLines((w) => !w)}
                    className="text-xs text-cyan hover:underline"
                  >
                    {wrapLines ? "Disable Wrap" : "Wrap Lines"}
                  </button>
                </div>
                <pre
                  className={`max-h-[52vh] overflow-auto rounded-lg border border-border bg-secondary/70 p-4 font-mono text-xs leading-6 ${
                    wrapLines ? "whitespace-pre-wrap break-all" : "whitespace-pre"
                  }`}
                >
                  {selected.detail || selected.message}
                </pre>
              </div>
              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  variant="outline"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(selected.detail || selected.message);
                      toast.success("Event copied");
                    } catch {
                      toast.error("Could not copy this event");
                    }
                  }}
                >
                  <Copy />
                  Copy Event
                </Button>
                <Button onClick={() => setSelected(undefined)}>Close</Button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={fullLogOpen} onOpenChange={setFullLogOpen}>
        <DialogContent className="flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-5xl flex-col">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <FileText className="h-5 w-5 text-cyan" />
              {category} Full Log Viewer ({visible.length} events)
            </DialogTitle>
            <DialogDescription>Complete filtered log stream — newest first</DialogDescription>
          </DialogHeader>
          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => setWrapLines((w) => !w)}
              className="text-xs text-cyan hover:underline"
            >
              {wrapLines ? "Disable Wrap" : "Wrap Lines"}
            </button>
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(text);
                    toast.success("Full log copied");
                  } catch {
                    toast.error("Could not copy logs");
                  }
                }}
              >
                <Copy className="h-3.5 w-3.5" />
                Copy All
              </Button>
              <Button size="sm" variant="outline" onClick={download}>
                <Download className="h-3.5 w-3.5" />
                Download
              </Button>
            </div>
          </div>
          <pre
            className={`min-h-[300px] flex-1 overflow-auto rounded-lg border border-border bg-secondary/70 p-4 font-mono text-xs leading-6 ${
              wrapLines ? "whitespace-pre-wrap break-all" : "whitespace-pre"
            }`}
          >
            {visible.map((entry) => `[${entry.time}] [${entry.level.toUpperCase()}] [${entry.source}] ${entry.detail || entry.message}`).join("\n")}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}
