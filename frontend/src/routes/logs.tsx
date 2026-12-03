import { createFileRoute } from "@tanstack/react-router";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Copy,
  Database,
  Download,
  FileText,
  FolderSync,
  Globe,
  KeyRound,
  Layers,
  Maximize2,
  Pause,
  Play,
  RefreshCw,
  Search,
  Server,
  Shield,
  Terminal,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Panel, Pill } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import {
  filterLogs,
  LOG_CATEGORIES,
  logSources,
  type LogCategory,
  type LogEntry,
  type LogLevel,
} from "@/components/cp/log-data";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { systemApi } from "@/api/system.api";
import { useCrossPanelSync } from "@/lib/sync";

export const Route = createFileRoute("/logs")({
  head: () => meta("Log Center", "Inspect live system, service, website, database, terminal, SSH, FTP, and panel logs."),
  component: LogsPage,
});

const CATEGORY_META: Record<
  LogCategory,
  { label: string; description: string; clearable?: boolean }
> = {
  All: { label: "All Logs", description: "Unified live stream across system, services, data, terminal, SSH, FTP, and panel" },
  System: { label: "System", description: "OS kernel, journald, syslog, cron, and firewall events" },
  Service: { label: "Service", description: "Managed services, systemd, Homebrew, and tunnel runtime logs" },
  Website: { label: "Website", description: "Nginx, Apache, Caddy, project runtime, and deployment logs" },
  Database: { label: "Data / DB", description: "MariaDB, PostgreSQL, Redis, MongoDB, SQLite backups, and DB API activity", clearable: true },
  Terminal: { label: "Terminal", description: "Web Terminal PTY sessions and redacted shell command history", clearable: true },
  SSH: { label: "SSH", description: "OpenSSH daemon auth attempts, accepted keys, and recent login sessions" },
  FTP: { label: "FTP / SFTP", description: "vsftpd, ProFTPD, Pure-FTPd transfers, local accounts, and FTP actions", clearable: true },
  Panel: { label: "Panel", description: "CrossPanel API audit trail, auth sessions, cloud connections, and webhooks", clearable: true },
};

function CategoryIcon({ category, className = "h-3.5 w-3.5" }: { category: LogCategory; className?: string }) {
  switch (category) {
    case "All":
      return <Layers className={className} />;
    case "System":
      return <Server className={className} />;
    case "Service":
      return <Activity className={className} />;
    case "Website":
      return <Globe className={className} />;
    case "Database":
      return <Database className={className} />;
    case "Terminal":
      return <Terminal className={className} />;
    case "SSH":
      return <KeyRound className={className} />;
    case "FTP":
      return <FolderSync className={className} />;
    case "Panel":
      return <Shield className={className} />;
  }
}

function parseInitialCategory(): LogCategory {
  if (typeof window === "undefined") return "All";
  const raw = new URLSearchParams(window.location.search).get("category") || "";
  const matched = LOG_CATEGORIES.find((c) => c.toLowerCase() === raw.trim().toLowerCase());
  if (matched) return matched;
  if (raw.trim().toLowerCase() === "data" || raw.trim().toLowerCase() === "db") return "Database";
  return "All";
}

function LogsPage() {
  const [category, setCategory] = useState<LogCategory>(parseInitialCategory);
  const [source, setSource] = useState("All");
  const [level, setLevel] = useState<LogLevel | "All">("All");
  const [query, setQuery] = useState("");
  const [lineLimit, setLineLimit] = useState<number>(150);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [selected, setSelected] = useState<LogEntry | undefined>();
  const [fullLogOpen, setFullLogOpen] = useState(false);
  const [wrapLines, setWrapLines] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<string>("");

  const fetchLogs = useCallback(
    async (cat: LogCategory, limit: number, silent = false) => {
      if (!silent) setLoading(true);
      try {
        const res = await systemApi.getLogs(limit, cat);
        if (res.entries && res.entries.length > 0) {
          setLogs(res.entries.slice().reverse());
        } else {
          setLogs([]);
        }
        setLastUpdated(new Date().toLocaleTimeString());
      } catch {
        setLogs([]);
        if (!silent) toast.error(`Failed to load ${cat} logs from backend`);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    void fetchLogs(category, lineLimit);
  }, [category, lineLimit, fetchLogs]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      void fetchLogs(category, lineLimit, true);
    }, 5000);
    return () => window.clearInterval(id);
  }, [autoRefresh, category, lineLimit, fetchLogs]);

  useCrossPanelSync(() => {
    void fetchLogs(category, lineLimit, true);
  });

  const dynamicSources = useMemo(() => {
    const discovered = Array.from(new Set(logs.map((l) => l.source))).sort();
    const base = logSources[category] ?? ["All"];
    const merged = Array.from(new Set(["All", ...discovered, ...base.filter((s) => s !== "All")]));
    return merged;
  }, [logs, category]);

  const visible = useMemo(
    () => filterLogs(logs, category, source, level, query),
    [logs, category, source, level, query],
  );

  const stats = useMemo(() => {
    let errors = 0;
    let warnings = 0;
    for (const item of visible) {
      if (item.level === "Error") errors += 1;
      else if (item.level === "Warning") warnings += 1;
    }
    return { total: visible.length, warnings, errors };
  }, [visible]);

  const text = visible
    .map((entry) => `[${entry.time}] [${entry.category}] [${entry.level.toUpperCase()}] [${entry.source}] ${entry.detail || entry.message}`)
    .join("\n");

  const download = () => {
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${category.toLowerCase()}-logs.txt`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success(`Downloaded ${category.toLowerCase()}-logs.txt`);
  };

  const handleClearManaged = async () => {
    setClearing(true);
    try {
      await systemApi.clearLogs(category);
      toast.success(`Cleared managed ${category} logs`);
      await fetchLogs(category, lineLimit);
    } catch {
      toast.error("Only administrators can clear managed logs");
    } finally {
      setClearing(false);
    }
  };

  const canClear = Boolean(CATEGORY_META[category].clearable);

  return (
    <>
      <div className="space-y-6">
        <PageHeader
          title="Log Center"
          desc={CATEGORY_META[category].description}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant={autoRefresh ? "default" : "outline"}
                onClick={() => setAutoRefresh((v) => !v)}
                className={autoRefresh ? "bg-emerald-600 text-white hover:bg-emerald-700" : ""}
              >
                {autoRefresh ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                {autoRefresh ? "Live (5s)" : "Auto-Refresh"}
              </Button>
              <Button variant="outline" onClick={() => void fetchLogs(category, lineLimit)} disabled={loading}>
                <RefreshCw className={loading ? "animate-spin" : ""} />
                Refresh
              </Button>
              <Button variant="outline" onClick={() => setFullLogOpen(true)} disabled={visible.length === 0}>
                <Maximize2 />
                Full Log
              </Button>
              <Button variant="outline" onClick={download} disabled={visible.length === 0}>
                <Download />
                Download
              </Button>
              {canClear && (
                <Button variant="outline" onClick={handleClearManaged} disabled={clearing}>
                  <Trash2 className="h-4 w-4" />
                  Clear
                </Button>
              )}
            </div>
          }
        />

        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
            <div>
              <h2 className="text-sm font-semibold">Log Stream</h2>
              <p className="text-xs text-muted-foreground">
                {lastUpdated
                  ? `${stats.total} events · ${stats.warnings} warnings · ${stats.errors} errors · Updated ${lastUpdated}`
                  : `${stats.total} events · ${stats.warnings} warnings · ${stats.errors} errors`}
              </p>
            </div>
          </div>
          <div className="space-y-4 p-5">
            <Tabs
              value={category}
              onValueChange={(value) => {
                setCategory(value as LogCategory);
                setSource("All");
              }}
            >
              <TabsList className="flex h-auto w-full flex-wrap justify-start gap-1 p-1">
                {LOG_CATEGORIES.map((tab) => (
                  <TabsTrigger key={tab} value={tab} className="gap-1.5 text-xs sm:text-sm">
                    <CategoryIcon category={tab} />
                    <span>{CATEGORY_META[tab].label}</span>
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>

            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
              <Select value={source} onValueChange={setSource}>
                <SelectTrigger className="w-full" aria-label="Log source">
                  <SelectValue placeholder="Source" />
                </SelectTrigger>
                <SelectContent>
                  {dynamicSources.map((item) => (
                    <SelectItem key={item} value={item}>
                      {item === "All" ? "All sources" : item}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>

              <Select value={level} onValueChange={(value) => setLevel(value as LogLevel | "All")}>
                <SelectTrigger className="w-full" aria-label="Log level">
                  <SelectValue placeholder="Level" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="All">All levels</SelectItem>
                  <SelectItem value="Info">Info</SelectItem>
                  <SelectItem value="Warning">Warning</SelectItem>
                  <SelectItem value="Error">Error</SelectItem>
                </SelectContent>
              </Select>

              <Select value={String(lineLimit)} onValueChange={(value) => setLineLimit(Number(value))}>
                <SelectTrigger className="w-full" aria-label="Line limit">
                  <SelectValue placeholder="Limit" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="60">Last 60 lines</SelectItem>
                  <SelectItem value="150">Last 150 lines</SelectItem>
                  <SelectItem value="300">Last 300 lines</SelectItem>
                  <SelectItem value="500">Last 500 lines</SelectItem>
                </SelectContent>
              </Select>

              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search message, IP, command, source..."
                  className="pl-9"
                />
              </div>
            </div>

            <div className="rounded-lg border border-border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[92px]">Time</TableHead>
                    {category === "All" && <TableHead className="w-[105px]">Category</TableHead>}
                    <TableHead className="w-[170px]">Source</TableHead>
                    <TableHead className="w-[95px]">Level</TableHead>
                    <TableHead>Message</TableHead>
                    <TableHead className="w-[80px] text-right">Action</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {visible.length === 0 ? (
                    <TableRow>
                      <TableCell
                        colSpan={category === "All" ? 6 : 5}
                        className="py-12 text-center text-sm text-muted-foreground"
                      >
                        {loading
                          ? `Reading ${CATEGORY_META[category].label} logs...`
                          : `No ${CATEGORY_META[category].label} log entries found matching the current filters.`}
                      </TableCell>
                    </TableRow>
                  ) : (
                    visible.map((entry) => (
                      <TableRow key={`${entry.category}-${entry.id}`} className="cursor-pointer" onClick={() => setSelected(entry)}>
                        <TableCell className="font-mono text-xs text-muted-foreground">{entry.time}</TableCell>
                        {category === "All" && (
                          <TableCell>
                            <span className="inline-flex items-center gap-1 rounded-md border border-border bg-secondary/50 px-2 py-0.5 text-[11px] font-medium">
                              <CategoryIcon category={entry.category} className="h-3 w-3 text-muted-foreground" />
                              {entry.category}
                            </span>
                          </TableCell>
                        )}
                        <TableCell className="max-w-[180px] truncate font-mono text-xs font-medium" title={entry.source}>
                          {entry.source}
                        </TableCell>
                        <TableCell>
                          <Pill tone={entry.level === "Error" ? "danger" : entry.level === "Warning" ? "warning" : "primary"}>
                            {entry.level}
                          </Pill>
                        </TableCell>
                        <TableCell className="max-w-xl truncate font-mono text-xs text-muted-foreground">
                          {entry.message}
                        </TableCell>
                        <TableCell className="text-right">
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={(event) => {
                              event.stopPropagation();
                              setSelected(entry);
                            }}
                          >
                            View
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            </div>
          </div>
        </Panel>
      </div>

      <Dialog open={Boolean(selected)} onOpenChange={(open) => !open && setSelected(undefined)}>
        <DialogContent className="max-h-[85dvh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-cyan" />
              Log Event Details
            </DialogTitle>
            <DialogDescription>
              {selected ? `${selected.category} · ${selected.source} at ${selected.time}` : ""}
            </DialogDescription>
          </DialogHeader>
          {selected && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-secondary/40 p-3 text-xs sm:grid-cols-4">
                <div>
                  <span className="text-muted-foreground">Category</span>
                  <div className="mt-1 font-medium">{selected.category}</div>
                </div>
                <div>
                  <span className="text-muted-foreground">Source</span>
                  <div className="mt-1 truncate font-mono font-medium" title={selected.source}>
                    {selected.source}
                  </div>
                </div>
                <div>
                  <span className="text-muted-foreground">Level</span>
                  <div className="mt-1">
                    <Pill tone={selected.level === "Error" ? "danger" : selected.level === "Warning" ? "warning" : "primary"}>
                      {selected.level}
                    </Pill>
                  </div>
                </div>
                <div>
                  <span className="text-muted-foreground">Time</span>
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
              {CATEGORY_META[category].label} Full Log Viewer ({visible.length} events)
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
            {text}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}
