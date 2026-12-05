import { createFileRoute } from "@tanstack/react-router";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Clock,
  Copy,
  Database,
  Download,
  FileText,
  FolderSync,
  Globe,
  HardDrive,
  KeyRound,
  Layers,
  Maximize2,
  Pause,
  Play,
  RefreshCw,
  Search,
  Server,
  Settings2,
  Shield,
  Terminal,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Panel, Pill, inputCls } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { MetricsMonitorPanel } from "@/components/cp/MetricsMonitorPanel";
import {
  filterLogs,
  LOG_CATEGORIES,
  logSources,
  type LogCategory,
  type LogEntry,
  type LogLevel,
} from "@/components/cp/log-data";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { systemApi, type LogStorageResponse } from "@/api/system.api";
import { useCrossPanelSync } from "@/lib/sync";
import { cn } from "@/lib/utils";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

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

function parseInitialView(): "logs" | "monitor" {
  if (typeof window === "undefined") return "logs";
  const tab = (new URLSearchParams(window.location.search).get("tab") || "").trim().toLowerCase();
  if (tab === "monitor" || tab === "metrics" || tab === "charts") return "monitor";
  return "logs";
}

function LogsPage() {
  const [viewMode, setViewMode] = useState<"logs" | "monitor">(parseInitialView);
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

  // Log Storage (MB/GB), Cleanup & Auto-Clean Retention State
  const [storage, setStorage] = useState<LogStorageResponse | null>(null);
  const [storageOpen, setStorageOpen] = useState(false);
  const [retentionEnabled, setRetentionEnabled] = useState(true);
  const [retentionDays, setRetentionDays] = useState("30");
  const [includeProjectLogs, setIncludeProjectLogs] = useState(true);
  const [savingPolicy, setSavingPolicy] = useState(false);
  const [cleaningTarget, setCleaningTarget] = useState<string | null>(null);

  const fetchStorage = useCallback(async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      const res = await systemApi.getLogStorage();
      setStorage(res);
      if (res.retention) {
        setRetentionEnabled(res.retention.enabled);
        setRetentionDays(String(res.retention.retention_days));
        setIncludeProjectLogs(res.retention.include_project_logs);
      }
    } catch {
      // Ignore if backend offline
    }
  }, []);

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
    void fetchStorage();
  }, [fetchStorage]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => {
      void fetchLogs(category, lineLimit, true);
      void fetchStorage();
    }, 5000);
    return () => window.clearInterval(id);
  }, [autoRefresh, category, lineLimit, fetchLogs, fetchStorage]);

  useCrossPanelSync(() => {
    void fetchLogs(category, lineLimit, true);
    void fetchStorage();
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
    const confirmed = await confirmAction({
      title: `Clear ${category} Managed Logs?`,
      description: `Confirm permanently truncating and clearing stored "${category}" log entries on this host.`,
      target: `${category} Logs`,
      category: "Audit & Log Cleanup",
      impact: "Cleared log records cannot be restored. Download a copy first if you need them for security auditing or troubleshooting.",
      tone: "danger",
      confirmLabel: "Yes, Clear Logs",
    });
    if (!confirmed) return;
    setClearing(true);
    try {
      const res = await systemApi.clearLogs(category);
      toast.success(res.message || `Cleared ${category} logs${res.freed_formatted ? ` (${res.freed_formatted} freed)` : ""}.`);
      await Promise.all([fetchLogs(category, lineLimit), fetchStorage()]);
    } catch {
      toast.error("Administrator privileges are required to clear managed logs.");
    } finally {
      setClearing(false);
    }
  };

  const handleSaveRetention = async () => {
    const days = Math.max(1, Math.min(365, Math.round(Number(retentionDays) || 30)));
    setRetentionDays(String(days));
    setSavingPolicy(true);
    try {
      const res = await systemApi.updateLogRetention({
        enabled: retentionEnabled,
        retention_days: days,
        metrics_retention_days: days,
        include_project_logs: includeProjectLogs,
      });
      toast.success(res.message);
      await fetchStorage();
    } catch (err: any) {
      toast.error(err?.detail || err?.message || "Failed to update retention policy (admin required)");
    } finally {
      setSavingPolicy(false);
    }
  };

  const handleCleanAction = async (opts: {
    targetKey: string;
    category: string;
    olderThanDays?: number | null;
    includeMetrics?: boolean;
  }) => {
    const scopeText =
      opts.olderThanDays != null
        ? `${opts.category} logs older than ${opts.olderThanDays} day(s)`
        : `all cleanable ${opts.category} logs`;
    const confirmed = await confirmAction({
      title: `Clean ${opts.category} Log Storage?`,
      description: `Confirm permanently purging ${scopeText} to reclaim disk space.`,
      target: scopeText,
      category: "Storage Cleanup",
      impact: "Deleted historical logs and telemetry records cannot be recovered.",
      tone: "danger",
      confirmLabel: "Yes, Purge Logs",
    });
    if (!confirmed) return;
    setCleaningTarget(opts.targetKey);
    try {
      const res = await systemApi.cleanLogs({
        category: opts.category,
        ...(opts.olderThanDays !== undefined ? { older_than_days: opts.olderThanDays } : {}),
        ...(opts.includeMetrics !== undefined ? { include_metrics: opts.includeMetrics } : {}),
      });
      toast.success(res.message || `Freed ${res.freed_formatted}`);
      await Promise.all([fetchStorage(), fetchLogs(category, lineLimit, true)]);
    } catch (err: any) {
      toast.error(err?.detail || err?.message || "Failed to clean logs (admin required)");
    } finally {
      setCleaningTarget(null);
    }
  };

  const categorySizeMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const item of storage?.by_category || []) {
      if (item.bytes > 0) map[item.category] = item.formatted;
    }
    return map;
  }, [storage]);

  const canClear = Boolean(CATEGORY_META[category].clearable) || category === "All" || Boolean(categorySizeMap[category]);

  return (
    <>
      <div className="space-y-6">
        <PageHeader
          title="Log Center & Monitor"
          desc={
            viewMode === "monitor"
              ? "Historical CPU, RAM, Disk, Network Traffic & Disk I/O charts with 5m, 15m, 1h, 1d, This Month, and Any Date filters"
              : CATEGORY_META[category].description
          }
          action={
            viewMode === "logs" ? (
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
            ) : undefined
          }
        />

        {/* Primary View Switcher + Log Storage (MB/GB) & Auto-Clean Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex flex-wrap items-center gap-1 rounded-xl border border-border bg-card/70 p-1">
            <Button
              type="button"
              size="sm"
              variant={viewMode === "logs" ? "default" : "ghost"}
              className="gap-1.5 text-xs sm:text-sm"
              onClick={() => setViewMode("logs")}
            >
              <FileText className="h-4 w-4" />
              Log Stream
            </Button>
            <Button
              type="button"
              size="sm"
              variant={viewMode === "monitor" ? "default" : "ghost"}
              className="gap-1.5 text-xs sm:text-sm"
              onClick={() => setViewMode("monitor")}
            >
              <BarChart3 className="h-4 w-4" />
              System &amp; Resource Monitor
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-card/80 px-3.5 py-2 text-xs">
            <div className="flex items-center gap-2">
              <HardDrive className="size-4 text-cyan" />
              <span className="text-muted-foreground">Log Storage:</span>
              <span className="font-mono text-sm font-semibold text-foreground">
                {storage?.total_formatted ?? "0 B"}
              </span>
              {storage && (
                <span className="hidden text-[11px] text-muted-foreground sm:inline">
                  ({storage.total_files} files · Cleanable {storage.cleanable_formatted})
                </span>
              )}
            </div>
            <span className="hidden h-4 w-px bg-border sm:inline-block" />
            <Pill tone={storage?.retention.enabled ? "success" : "muted"}>
              {storage?.retention.enabled
                ? `Auto-clean: ${storage.retention.retention_days}d`
                : "Auto-clean: Off"}
            </Pill>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-7 px-2.5 text-xs"
              onClick={() => {
                void fetchStorage();
                setStorageOpen(true);
              }}
            >
              <Settings2 className="mr-1 size-3.5" />
              Storage &amp; Auto-Clean
            </Button>
          </div>
        </div>

        {viewMode === "monitor" ? (
          <MetricsMonitorPanel onDataChanged={() => void fetchStorage()} />
        ) : (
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
                    {tab !== "All" && categorySizeMap[tab] && (
                      <span className="rounded bg-secondary/80 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                        {categorySizeMap[tab]}
                      </span>
                    )}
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
        )}
      </div>

      {/* Log Storage (MB/GB), Cleanup & Auto-Retention Modal */}
      <Dialog open={storageOpen} onOpenChange={setStorageOpen}>
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <HardDrive className="size-4 text-cyan" />
              Log Storage, Cleanup &amp; Auto-Clean Retention
            </DialogTitle>
            <DialogDescription>
              Inspect real log disk footprint (KB / MB / GB), clean individual categories, or configure automatic retention cleanup.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-5">
            {/* Summary Cards */}
            <div className="grid grid-cols-3 gap-3">
              <div className="rounded-xl border border-border bg-secondary/30 p-3">
                <div className="text-[11px] text-muted-foreground">Total Log Data</div>
                <div className="mt-1 font-mono text-lg font-bold text-foreground">
                  {storage?.total_formatted ?? "0 B"}
                </div>
                <div className="text-[11px] text-muted-foreground">
                  {storage?.total_files ?? 0} log files
                </div>
              </div>
              <div className="rounded-xl border border-border bg-secondary/30 p-3">
                <div className="text-[11px] text-muted-foreground">Cleanable Space</div>
                <div className="mt-1 font-mono text-lg font-bold text-cyan">
                  {storage?.cleanable_formatted ?? "0 B"}
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Writable logs + metrics
                </div>
              </div>
              <div className="rounded-xl border border-border bg-secondary/30 p-3">
                <div className="text-[11px] text-muted-foreground">Monitor History</div>
                <div className="mt-1 font-mono text-lg font-bold text-primary">
                  {storage?.metrics_formatted ?? "0 B"}
                </div>
                <div className="text-[11px] text-muted-foreground">
                  {storage?.metrics_samples_count ?? 0} entries
                </div>
              </div>
            </div>

            {/* Auto-Clean Retention Settings */}
            <div className="space-y-3 rounded-xl border border-border bg-card/60 p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                    <Clock className="size-4 text-cyan" />
                    Auto-Clean Retention Policy
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Automatically prune log entries and metric history older than your selected retention window.
                  </p>
                </div>
                <Switch checked={retentionEnabled} onCheckedChange={setRetentionEnabled} />
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {[7, 14, 30, 60, 90].map((days) => {
                  const active = Number(retentionDays) === days;
                  return (
                    <Button
                      key={days}
                      type="button"
                      size="sm"
                      variant={active ? "secondary" : "outline"}
                      className={cn("h-7 px-2.5 text-xs", active && "border-cyan/60 text-cyan")}
                      onClick={() => setRetentionDays(String(days))}
                    >
                      {days} Days{days === 30 ? " (Default)" : ""}
                    </Button>
                  );
                })}
                <label className="ml-auto inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                  <span>Custom:</span>
                  <input
                    aria-label="Custom retention days"
                    type="number"
                    min="1"
                    max="365"
                    className={cn(inputCls, "h-7 w-20 px-2 font-mono text-xs")}
                    value={retentionDays}
                    onChange={(e) => setRetentionDays(e.target.value)}
                  />
                  <span>days</span>
                </label>
              </div>

              <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  className="accent-cyan"
                  checked={includeProjectLogs}
                  onChange={(e) => setIncludeProjectLogs(e.target.checked)}
                />
                <span>Also clean deployed project logs inside backend/data/projects</span>
              </label>

              {storage?.retention.last_cleanup_at && (
                <div className="text-[11px] text-muted-foreground">
                  Last cleanup: <span className="font-mono text-foreground">{new Date(storage.retention.last_cleanup_at).toLocaleString()}</span> · Freed{" "}
                  <span className="font-mono text-cyan">{storage.retention.last_freed_formatted}</span>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button type="button" size="sm" onClick={handleSaveRetention} disabled={savingPolicy}>
                  {savingPolicy ? "Saving..." : "Save Auto-Clean Policy"}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={cleaningTarget !== null}
                  onClick={() =>
                    void handleCleanAction({
                      targetKey: "retention-now",
                      category: "All",
                      olderThanDays: Math.max(1, Math.min(365, Math.round(Number(retentionDays) || 30))),
                      includeMetrics: true,
                    })
                  }
                >
                  <Trash2 className="mr-1.5 size-3.5" />
                  {cleaningTarget === "retention-now"
                    ? "Cleaning..."
                    : `Run Clean Now (> ${Math.max(1, Math.round(Number(retentionDays) || 30))}d)`}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="destructive"
                  className="ml-auto"
                  disabled={cleaningTarget !== null}
                  onClick={() =>
                    void handleCleanAction({
                      targetKey: "all-now",
                      category: "All",
                      olderThanDays: null,
                      includeMetrics: true,
                    })
                  }
                >
                  <Trash2 className="mr-1.5 size-3.5" />
                  {cleaningTarget === "all-now" ? "Cleaning..." : "Clean All Logs Now"}
                </Button>
              </div>
            </div>

            {/* Category Breakdown Table */}
            <div className="overflow-hidden rounded-xl border border-border">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border bg-secondary/60 text-[11px] text-muted-foreground">
                  <tr>
                    <th className="px-3.5 py-2.5">Category</th>
                    <th className="px-3.5 py-2.5">Files / Entries</th>
                    <th className="px-3.5 py-2.5">Total Size</th>
                    <th className="px-3.5 py-2.5">Cleanable</th>
                    <th className="px-3.5 py-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {(storage?.by_category || []).map((row) => (
                    <tr key={row.category} className="hover:bg-secondary/25">
                      <td className="px-3.5 py-2.5 font-medium text-foreground">{row.category}</td>
                      <td className="px-3.5 py-2.5 font-mono text-muted-foreground">
                        {row.category === "Monitor" ? `${row.file_count} entries` : `${row.file_count} files`}
                      </td>
                      <td className="px-3.5 py-2.5 font-mono font-semibold text-foreground">{row.formatted}</td>
                      <td className="px-3.5 py-2.5 font-mono text-cyan">{row.cleanable_formatted}</td>
                      <td className="px-3.5 py-2.5 text-right">
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2 text-xs text-destructive hover:bg-destructive/10"
                          disabled={!row.clearable || row.cleanable_bytes === 0 || cleaningTarget !== null}
                          onClick={() =>
                            void handleCleanAction({
                              targetKey: row.category,
                              category: row.category,
                              olderThanDays: null,
                              includeMetrics: row.category === "Monitor",
                            })
                          }
                        >
                          <Trash2 className="mr-1 size-3" />
                          {cleaningTarget === row.category ? "Cleaning..." : "Clean"}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </DialogContent>
      </Dialog>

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
