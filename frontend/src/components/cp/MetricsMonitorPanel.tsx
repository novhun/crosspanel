import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowDown,
  ArrowUp,
  Calendar,
  Clock,
  Cpu,
  Database,
  Download,
  HardDrive,
  MemoryStick,
  Network,
  Pause,
  Play,
  RefreshCw,
  Server,
  Table as TableIcon,
  Trash2,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Panel, Pill, inputCls } from "@/components/cp/ui";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";
import {
  systemApi,
  type MetricPoint,
  type MetricsHistoryResponse,
} from "@/api/system.api";
import { cn } from "@/lib/utils";

type RangePreset =
  | "5m"
  | "15m"
  | "30m"
  | "1h"
  | "6h"
  | "1d"
  | "7d"
  | "this_month"
  | "30d"
  | "custom";

const RANGE_PRESETS: Array<{ id: Exclude<RangePreset, "custom">; label: string }> = [
  { id: "5m", label: "5m" },
  { id: "15m", label: "15m" },
  { id: "30m", label: "30m" },
  { id: "1h", label: "1h" },
  { id: "6h", label: "6h" },
  { id: "1d", label: "1 Day" },
  { id: "7d", label: "7 Days" },
  { id: "this_month", label: "This Month" },
  { id: "30d", label: "30 Days" },
];

function formatAxisTime(iso: string, range: RangePreset): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  if (range === "5m" || range === "15m" || range === "30m" || range === "1h") {
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }
  if (range === "6h" || range === "1d") {
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return (
    d.toLocaleDateString([], { month: "short", day: "numeric" }) +
    " " +
    d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
  );
}

function formatFullTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function formatNetRate(kbps: number): string {
  if (kbps >= 1024) return `${(kbps / 1024).toFixed(2)} MB/s`;
  return `${kbps.toFixed(1)} KB/s`;
}

function barTone(pct: number): string {
  if (pct >= 90) return "bg-destructive";
  if (pct >= 75) return "bg-warning";
  return "bg-cyan";
}

function todayDateInput(): string {
  const d = new Date();
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

interface MetricsMonitorPanelProps {
  onDataChanged?: (() => void) | undefined;
}

export function MetricsMonitorPanel({ onDataChanged }: MetricsMonitorPanelProps) {
  const [range, setRange] = useState<RangePreset>("15m");
  const [singleDate, setSingleDate] = useState<string>("");
  const [startDate, setStartDate] = useState<string>(todayDateInput());
  const [endDate, setEndDate] = useState<string>(todayDateInput());
  const [showCustomPicker, setShowCustomPicker] = useState(false);

  const [data, setData] = useState<MetricsHistoryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [live, setLive] = useState(true);
  const [showTable, setShowTable] = useState(false);
  const [cleanModalOpen, setCleanModalOpen] = useState(false);
  const [cleanBusy, setCleanBusy] = useState<string | null>(null);
  const [pruneDays, setPruneDays] = useState("30");

  // Toggleable series on System Monitor chart
  const [seriesVis, setSeriesVis] = useState({ cpu: true, ram: true, disk: true });

  const fetchHistory = useCallback(
    async (
      targetRange: RangePreset,
      opts: { start?: string; end?: string; silent?: boolean; sampleFirst?: boolean } = {}
    ) => {
      if (import.meta.env.MODE === "test") return;
      if (!opts.silent) setLoading(true);
      try {
        if (opts.sampleFirst) {
          await systemApi.triggerMetricsSample().catch(() => null);
        }
        const queryParams: { range?: string; start_date?: string; end_date?: string } = {
          range: targetRange,
        };
        if (targetRange === "custom") {
          if (opts.start) queryParams.start_date = opts.start;
          if (opts.end) queryParams.end_date = opts.end;
        }
        const res = await systemApi.getMetricsHistory(
          queryParams,
          opts.silent ? { silent: true } : undefined
        );
        setData(res);
        if (res.retention_days && !opts.silent) {
          setPruneDays(String(res.retention_days));
        }
        if (opts.sampleFirst) {
          onDataChanged?.();
        }
      } catch (err: any) {
        if (!opts.silent) {
          toast.error(err?.message || "Failed to load system monitor history");
        }
      } finally {
        if (!opts.silent) setLoading(false);
      }
    },
    [onDataChanged]
  );

  useEffect(() => {
    void fetchHistory(range, {
      ...(range === "custom" ? { start: startDate, end: endDate } : {}),
    });
  }, [range, startDate, endDate, fetchHistory]);

  useEffect(() => {
    if (!live || range === "custom") return;
    const id = window.setInterval(() => {
      void fetchHistory(range, { silent: true });
    }, 10000);
    return () => window.clearInterval(id);
  }, [live, range, fetchHistory]);

  const chartData = useMemo(() => {
    return (data?.points || []).map((p: MetricPoint) => ({
      ...p,
      label: formatAxisTime(p.timestamp, range),
    }));
  }, [data, range]);

  const handlePickSingleDate = (day: string) => {
    setSingleDate(day);
    if (!day) return;
    setStartDate(day);
    setEndDate(day);
    setRange("custom");
    setShowCustomPicker(true);
    setLive(false);
  };

  const handleCleanMonitor = async (olderThanDays: number | null) => {
    const isAll = olderThanDays === null;
    const confirmed = await confirmAction({
      title: isAll ? "Clear All Telemetry Monitor History?" : `Prune Telemetry Older Than ${olderThanDays} Days?`,
      description: isAll
        ? "Confirm permanently deleting all stored historical CPU, RAM, Disk, and Network telemetry samples."
        : `Confirm permanently deleting resource monitor telemetry records older than ${olderThanDays} day(s).`,
      target: isAll ? "All Monitor History" : `Telemetry > ${olderThanDays}d`,
      category: "Telemetry Cleanup",
      impact: "Purged performance charts and historical metrics cannot be recovered. Export CSV first if needed.",
      tone: isAll ? "danger" : "warning",
      confirmLabel: isAll ? "Yes, Clear All History" : "Yes, Prune History",
    });
    if (!confirmed) return;
    const key = olderThanDays === null ? "all" : `prune-${olderThanDays}`;
    setCleanBusy(key);
    try {
      const res = await systemApi.cleanLogs({
        category: "Monitor",
        older_than_days: olderThanDays,
        include_metrics: true,
      });
      toast.success(res.message || `Cleaned monitor history (${res.freed_formatted})`);
      setCleanModalOpen(false);
      await fetchHistory(range, {
        ...(range === "custom" ? { start: startDate, end: endDate } : {}),
      });
      onDataChanged?.();
    } catch (err: any) {
      toast.error(err?.detail || err?.message || "Admin privileges required to clean monitor logs.");
    } finally {
      setCleanBusy(null);
    }
  };

  const handleExportCsv = () => {
    const pts = data?.points || [];
    if (!pts.length) {
      toast.info("No samples in this range to export.");
      return;
    }
    const header =
      "timestamp,cpu_percent,ram_percent,ram_used_gb,disk_percent,disk_used_gb,net_up_kbps,net_down_kbps,net_sent_gb,net_recv_gb,disk_read_mbps,disk_write_mbps,load_avg";
    const rows = pts.map((p) =>
      [
        p.timestamp,
        p.cpu,
        p.ram,
        p.ram_used_gb,
        p.disk,
        p.disk_used_gb,
        p.net_up_kbps,
        p.net_down_kbps,
        p.net_sent_gb,
        p.net_recv_gb,
        p.disk_read_mbps,
        p.disk_write_mbps,
        p.load_avg,
      ].join(",")
    );
    const blob = new Blob([[header, ...rows].join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `crosspanel-monitor-${range}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success(`Exported ${pts.length} resource history entries to CSV`);
  };

  const summary = data?.summary;
  const host = data?.host;
  const cpuPct = summary?.cpu.current ?? 0;
  const ramPct = summary?.ram.current ?? 0;
  const diskPct = host?.disk_percent ?? summary?.disk.current ?? 0;

  return (
    <div className="space-y-5">
      {/* Live Host Banner + Range & Clean Monitor Toolbar */}
      <div className="overflow-hidden rounded-2xl border border-border bg-card/85 backdrop-blur-sm">
        {/* Top Live Host Telemetry Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 bg-secondary/20 px-4 py-3">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
            <span className="inline-flex items-center gap-2 font-semibold text-foreground">
              <span className="h-2 w-2 rounded-full bg-emerald-400" />
              <Server className="size-3.5 text-cyan" />
              {host?.hostname || "Live Host"}
            </span>
            {host && (
              <>
                <span className="text-muted-foreground">{host.os}</span>
                <span className="font-mono text-muted-foreground">{host.cpu_cores} cores</span>
                <span className="font-mono text-muted-foreground">Uptime {host.uptime_hours}h</span>
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background/60 px-2.5 py-1 font-mono text-[11px] text-muted-foreground">
              <Database className="size-3 text-cyan" />
              <span>History Size:</span>
              <strong className="text-foreground">{data?.storage_formatted ?? "0 B"}</strong>
              <span>
                ({data?.total_stored_samples ?? data?.raw_samples ?? 0}{" "}
                {(data?.total_stored_samples ?? data?.raw_samples ?? 0) === 1 ? "entry" : "entries"})
              </span>
            </span>
            <Pill tone={data?.retention_enabled !== false ? "success" : "muted"}>
              Auto-clean {data?.retention_enabled !== false ? `${data?.retention_days ?? 30}d` : "Off"}
            </Pill>
          </div>
        </div>

        {/* Filter & Action Bar */}
        <div className="space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1 rounded-xl border border-border/80 bg-secondary/30 p-1">
              {RANGE_PRESETS.map((preset) => {
                const active = range === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => {
                      setRange(preset.id);
                      setSingleDate("");
                      setShowCustomPicker(false);
                    }}
                    className={cn(
                      "rounded-lg px-2.5 py-1 text-xs font-medium transition-all",
                      active
                        ? "bg-primary text-primary-foreground shadow-xs"
                        : "text-muted-foreground hover:bg-secondary/80 hover:text-foreground"
                    )}
                  >
                    {preset.label}
                  </button>
                );
              })}
              <button
                type="button"
                onClick={() => setShowCustomPicker((v) => !v)}
                className={cn(
                  "inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium transition-all",
                  range === "custom" || showCustomPicker
                    ? "bg-cyan/15 text-cyan ring-1 ring-cyan/40"
                    : "text-muted-foreground hover:bg-secondary/80 hover:text-foreground"
                )}
              >
                <Calendar className="size-3" />
                Any Date
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant={live && range !== "custom" ? "default" : "outline"}
                className={cn(
                  "h-8 text-xs",
                  live && range !== "custom" && "bg-emerald-600 text-white hover:bg-emerald-700"
                )}
                disabled={range === "custom"}
                onClick={() => setLive((v) => !v)}
              >
                {live && range !== "custom" ? <Pause className="mr-1.5 size-3.5" /> : <Play className="mr-1.5 size-3.5" />}
                {live && range !== "custom" ? "Live" : "Paused"}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 text-xs"
                disabled={loading}
                onClick={() =>
                  void fetchHistory(range, {
                    sampleFirst: true,
                    ...(range === "custom" ? { start: startDate, end: endDate } : {}),
                  })
                }
              >
                <RefreshCw className={cn("mr-1.5 size-3.5", loading && "animate-spin")} />
                Refresh
              </Button>
              <Button
                type="button"
                size="sm"
                variant={showTable ? "secondary" : "outline"}
                className="h-8 text-xs"
                onClick={() => setShowTable((v) => !v)}
              >
                <TableIcon className="mr-1.5 size-3.5" />
                Data Table
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 text-xs"
                disabled={!chartData.length}
                onClick={handleExportCsv}
              >
                <Download className="mr-1.5 size-3.5" />
                Export CSV
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 border-destructive/40 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
                onClick={() => setCleanModalOpen(true)}
              >
                <Trash2 className="mr-1.5 size-3.5" />
                Clear History
              </Button>
            </div>
          </div>

          {/* Custom Date / Single Day Picker Row */}
          {showCustomPicker && (
            <div className="flex flex-wrap items-end gap-3 rounded-xl border border-border/70 bg-secondary/20 p-3 text-xs">
              <label className="space-y-1">
                <span className="text-muted-foreground">Jump to Any Date</span>
                <input
                  type="date"
                  aria-label="Specific date"
                  className={cn(inputCls, "h-8 w-40 font-mono text-xs")}
                  value={singleDate}
                  onChange={(e) => handlePickSingleDate(e.target.value)}
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">From Date</span>
                <input
                  type="date"
                  aria-label="From date"
                  className={cn(inputCls, "h-8 w-40 font-mono text-xs")}
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">To Date</span>
                <input
                  type="date"
                  aria-label="To date"
                  className={cn(inputCls, "h-8 w-40 font-mono text-xs")}
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                />
              </label>
              <Button
                type="button"
                size="sm"
                className="h-8 text-xs"
                onClick={() => {
                  setRange("custom");
                  setLive(false);
                  void fetchHistory("custom", { start: startDate, end: endDate });
                }}
              >
                Apply Date Filter
              </Button>
            </div>
          )}
        </div>
      </div>

      {/* 5 Live Real-Data KPI Cards */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {/* CPU */}
        <div className="rounded-2xl border border-border bg-card/85 p-4 backdrop-blur-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className="font-medium">CPU Usage</span>
            <div className="grid size-7 place-items-center rounded-lg bg-cyan/10 text-cyan">
              <Cpu className="size-3.5" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline justify-between">
            <span className="font-display text-2xl font-bold text-foreground">{cpuPct.toFixed(1)}%</span>
            <span className="font-mono text-[11px] text-muted-foreground">Peak {summary?.cpu.max.toFixed(1) ?? "0"}%</span>
          </div>
          <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-secondary">
            <div className={cn("h-full rounded-full transition-all", barTone(cpuPct))} style={{ width: `${Math.min(100, cpuPct)}%` }} />
          </div>
          <div className="mt-1.5 flex justify-between font-mono text-[10px] text-muted-foreground">
            <span>Avg {summary?.cpu.avg.toFixed(1) ?? "0"}%</span>
            <span>Min {summary?.cpu.min.toFixed(1) ?? "0"}%</span>
          </div>
        </div>

        {/* RAM */}
        <div className="rounded-2xl border border-border bg-card/85 p-4 backdrop-blur-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className="font-medium">Memory (RAM)</span>
            <div className="grid size-7 place-items-center rounded-lg bg-primary/10 text-primary">
              <MemoryStick className="size-3.5" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline justify-between">
            <span className="font-display text-2xl font-bold text-foreground">{ramPct.toFixed(1)}%</span>
            <span className="font-mono text-[11px] text-muted-foreground">
              {host ? `${host.ram_used_gb}/${host.ram_total_gb}G` : "—"}
            </span>
          </div>
          <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-secondary">
            <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${Math.min(100, ramPct)}%` }} />
          </div>
          <div className="mt-1.5 flex justify-between font-mono text-[10px] text-muted-foreground">
            <span>Avg {summary?.ram.avg.toFixed(1) ?? "0"}%</span>
            <span>Peak {summary?.ram.max.toFixed(1) ?? "0"}%</span>
          </div>
        </div>

        {/* Disk */}
        <div className="rounded-2xl border border-border bg-card/85 p-4 backdrop-blur-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className="font-medium">Disk Storage</span>
            <div className="grid size-7 place-items-center rounded-lg bg-warning/10 text-warning">
              <HardDrive className="size-3.5" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline justify-between">
            <span className="font-display text-2xl font-bold text-foreground">{diskPct.toFixed(1)}%</span>
            <span className="font-mono text-[11px] text-muted-foreground">
              {host ? `${Math.max(0, host.disk_total_gb - host.disk_used_gb).toFixed(1)}G free` : "—"}
            </span>
          </div>
          <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-secondary">
            <div className={cn("h-full rounded-full transition-all", diskPct >= 85 ? "bg-warning" : "bg-emerald-500")} style={{ width: `${Math.min(100, diskPct)}%` }} />
          </div>
          <div className="mt-1.5 font-mono text-[10px] text-muted-foreground">
            {host ? `${host.disk_used_gb} / ${host.disk_total_gb} GB allocated` : "Root volume"}
          </div>
        </div>

        {/* Network */}
        <div className="rounded-2xl border border-border bg-card/85 p-4 backdrop-blur-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className="font-medium">Network Traffic</span>
            <div className="grid size-7 place-items-center rounded-lg bg-emerald-500/10 text-emerald-400">
              <Network className="size-3.5" />
            </div>
          </div>
          <div className="mt-2 space-y-1 font-mono text-xs">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1 text-cyan"><ArrowUp className="size-3" />Up</span>
              <span className="font-semibold text-foreground">{formatNetRate(summary?.net_up_kbps.current ?? 0)}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1 text-emerald-400"><ArrowDown className="size-3" />Down</span>
              <span className="font-semibold text-foreground">{formatNetRate(summary?.net_down_kbps.current ?? 0)}</span>
            </div>
          </div>
          <div className="mt-2 border-t border-border/60 pt-1.5 font-mono text-[10px] text-muted-foreground">
            Total ↑ {summary?.total_sent_gb.toFixed(2) ?? "0.00"}G · ↓ {summary?.total_recv_gb.toFixed(2) ?? "0.00"}G
          </div>
        </div>

        {/* Disk I/O */}
        <div className="rounded-2xl border border-border bg-card/85 p-4 backdrop-blur-sm">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span className="font-medium">Disk I/O</span>
            <div className="grid size-7 place-items-center rounded-lg bg-indigo-500/10 text-indigo-400">
              <Activity className="size-3.5" />
            </div>
          </div>
          <div className="mt-2 space-y-1 font-mono text-xs">
            <div className="flex items-center justify-between">
              <span className="text-primary">Read</span>
              <span className="font-semibold text-foreground">{(summary?.disk_read_mbps.current ?? 0).toFixed(2)} MB/s</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-warning">Write</span>
              <span className="font-semibold text-foreground">{(summary?.disk_write_mbps.current ?? 0).toFixed(2)} MB/s</span>
            </div>
          </div>
          <div className="mt-2 border-t border-border/60 pt-1.5 font-mono text-[10px] text-muted-foreground">
            Peak R {(summary?.disk_read_mbps.max ?? 0).toFixed(2)} · W {(summary?.disk_write_mbps.max ?? 0).toFixed(2)}
          </div>
        </div>
      </div>

      {/* Chart 1: System Monitor (CPU / RAM / Disk %) */}
      <Panel
        title="System Monitor (CPU · RAM · Disk %)"
        icon={Cpu}
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            {([
              ["cpu", "CPU", "border-cyan/40 text-cyan bg-cyan/10"],
              ["ram", "RAM", "border-primary/40 text-primary bg-primary/10"],
              ["disk", "Disk", "border-warning/40 text-warning bg-warning/10"],
            ] as const).map(([key, label, cls]) => (
              <button
                key={key}
                type="button"
                onClick={() => setSeriesVis((prev) => ({ ...prev, [key]: !prev[key] }))}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-opacity",
                  seriesVis[key] ? cls : "border-border text-muted-foreground opacity-50"
                )}
              >
                <span className={cn("h-1.5 w-1.5 rounded-full", key === "cpu" ? "bg-cyan" : key === "ram" ? "bg-primary" : "bg-warning")} />
                {label}
              </button>
            ))}
          </div>
        }
      >
        {chartData.length > 0 ? (
          <div className="h-64 min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 10, right: 12, bottom: 0, left: 0 }}>
                <defs>
                  <linearGradient id="gradCpu" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.32} />
                    <stop offset="95%" stopColor="#22d3ee" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gradRam" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#818cf8" stopOpacity={0.28} />
                    <stop offset="95%" stopColor="#818cf8" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gradDisk" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.22} />
                    <stop offset="95%" stopColor="#f59e0b" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="label" tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={28} />
                <YAxis width={36} domain={[0, 100]} tickFormatter={(v) => `${v}%`} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} />
                <Tooltip
                  content={({ active, payload }) =>
                    active && payload?.length ? (
                      <div className="space-y-1 rounded-xl border border-border bg-popover p-3 text-xs text-popover-foreground shadow-xl">
                        <div className="font-mono text-[11px] text-muted-foreground">
                          {formatFullTime(String(payload[0]?.payload?.timestamp || ""))}
                        </div>
                        {payload.map((item) => (
                          <div key={String(item.dataKey)} className="flex items-center justify-between gap-4 font-mono">
                            <span style={{ color: item.color }}>{item.name}</span>
                            <span className="font-semibold">{Number(item.value).toFixed(1)}%</span>
                          </div>
                        ))}
                      </div>
                    ) : null
                  }
                />
                {seriesVis.cpu && <Area type="monotone" dataKey="cpu" name="CPU" stroke="#22d3ee" fill="url(#gradCpu)" strokeWidth={2} dot={false} isAnimationActive={false} />}
                {seriesVis.ram && <Area type="monotone" dataKey="ram" name="RAM" stroke="#818cf8" fill="url(#gradRam)" strokeWidth={2} dot={false} isAnimationActive={false} />}
                {seriesVis.disk && <Area type="monotone" dataKey="disk" name="Disk" stroke="#f59e0b" fill="url(#gradDisk)" strokeWidth={2} dot={false} isAnimationActive={false} />}
              </AreaChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <div className="py-12 text-center text-xs text-muted-foreground">
            No data recorded in this range yet. Click <strong>Refresh</strong> or pick a wider date window.
          </div>
        )}
      </Panel>

      {/* Chart 2 & 3: Network Traffic & Disk I/O */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Panel
          title="Network Traffic (Upstream & Downstream)"
          icon={Network}
          action={
            <Pill tone="muted">
              Peak ↑ {formatNetRate(summary?.net_up_kbps.max ?? 0)} · ↓ {formatNetRate(summary?.net_down_kbps.max ?? 0)}
            </Pill>
          }
        >
          {chartData.length > 0 ? (
            <div className="h-52 min-w-0">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={{ top: 10, right: 8, bottom: 0, left: 0 }}>
                  <defs>
                    <linearGradient id="gradUp" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.28} />
                      <stop offset="95%" stopColor="#22d3ee" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="gradDown" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#34d399" stopOpacity={0.28} />
                      <stop offset="95%" stopColor="#34d399" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={32} />
                  <YAxis width={42} domain={[0, "auto"]} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} />
                  <Tooltip
                    content={({ active, payload }) =>
                      active && payload?.length ? (
                        <div className="space-y-1 rounded-xl border border-border bg-popover p-3 text-xs text-popover-foreground shadow-xl">
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {formatFullTime(String(payload[0]?.payload?.timestamp || ""))}
                          </div>
                          {payload.map((item) => (
                            <div key={String(item.dataKey)} className="flex items-center justify-between gap-4 font-mono">
                              <span style={{ color: item.color }}>{item.name}</span>
                              <span className="font-semibold">{formatNetRate(Number(item.value))}</span>
                            </div>
                          ))}
                        </div>
                      ) : null
                    }
                  />
                  <Area type="monotone" dataKey="net_up_kbps" name="Upstream" stroke="#22d3ee" fill="url(#gradUp)" strokeWidth={2} dot={false} isAnimationActive={false} />
                  <Area type="monotone" dataKey="net_down_kbps" name="Downstream" stroke="#34d399" fill="url(#gradDown)" strokeWidth={2} dot={false} isAnimationActive={false} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="py-12 text-center text-xs text-muted-foreground">No traffic records in this range.</div>
          )}
        </Panel>

        <Panel
          title="Disk I/O Throughput (Read & Write)"
          icon={HardDrive}
          action={
            <Pill tone="muted">
              Peak R {(summary?.disk_read_mbps.max ?? 0).toFixed(2)} · W {(summary?.disk_write_mbps.max ?? 0).toFixed(2)} MB/s
            </Pill>
          }
        >
          {chartData.length > 0 ? (
            <div className="h-52 min-w-0">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={{ top: 10, right: 8, bottom: 0, left: 0 }}>
                  <defs>
                    <linearGradient id="gradRead" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#818cf8" stopOpacity={0.28} />
                      <stop offset="95%" stopColor="#818cf8" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="gradWrite" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.28} />
                      <stop offset="95%" stopColor="#f59e0b" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="label" tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={32} />
                  <YAxis width={42} domain={[0, "auto"]} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} />
                  <Tooltip
                    content={({ active, payload }) =>
                      active && payload?.length ? (
                        <div className="space-y-1 rounded-xl border border-border bg-popover p-3 text-xs text-popover-foreground shadow-xl">
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {formatFullTime(String(payload[0]?.payload?.timestamp || ""))}
                          </div>
                          {payload.map((item) => (
                            <div key={String(item.dataKey)} className="flex items-center justify-between gap-4 font-mono">
                              <span style={{ color: item.color }}>{item.name}</span>
                              <span className="font-semibold">{Number(item.value).toFixed(3)} MB/s</span>
                            </div>
                          ))}
                        </div>
                      ) : null
                    }
                  />
                  <Area type="monotone" dataKey="disk_read_mbps" name="Read" stroke="#818cf8" fill="url(#gradRead)" strokeWidth={2} dot={false} isAnimationActive={false} />
                  <Area type="monotone" dataKey="disk_write_mbps" name="Write" stroke="#f59e0b" fill="url(#gradWrite)" strokeWidth={2} dot={false} isAnimationActive={false} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="py-12 text-center text-xs text-muted-foreground">No disk I/O records in this range.</div>
          )}
        </Panel>
      </div>

      {/* Timestamped Resource History Table */}
      {showTable && (
        <Panel
          title={`Resource History (${chartData.length} ${chartData.length === 1 ? "entry" : "entries"})`}
          icon={TableIcon}
          action={
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-7 border-destructive/40 text-xs text-destructive hover:bg-destructive/10"
              onClick={() => setCleanModalOpen(true)}
            >
              <Trash2 className="mr-1 size-3" />Clear History
            </Button>
          }
        >
          <div className="max-h-80 overflow-auto rounded-lg border border-border">
            <table className="w-full text-left font-mono text-xs">
              <thead className="sticky top-0 border-b border-border bg-secondary/95 text-[11px] text-muted-foreground">
                <tr>
                  <th className="px-3 py-2">Timestamp</th>
                  <th className="px-3 py-2">CPU</th>
                  <th className="px-3 py-2">RAM</th>
                  <th className="px-3 py-2">Disk</th>
                  <th className="px-3 py-2">Net Up</th>
                  <th className="px-3 py-2">Net Down</th>
                  <th className="px-3 py-2">Disk Read</th>
                  <th className="px-3 py-2">Disk Write</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {chartData
                  .slice()
                  .reverse()
                  .map((p) => (
                    <tr key={p.timestamp} className="hover:bg-secondary/30">
                      <td className="px-3 py-2 text-muted-foreground">{formatFullTime(p.timestamp)}</td>
                      <td className="px-3 py-2 text-cyan">{p.cpu.toFixed(1)}%</td>
                      <td className="px-3 py-2 text-primary">{p.ram.toFixed(1)}%</td>
                      <td className="px-3 py-2 text-warning">{p.disk.toFixed(1)}%</td>
                      <td className="px-3 py-2">{formatNetRate(p.net_up_kbps)}</td>
                      <td className="px-3 py-2">{formatNetRate(p.net_down_kbps)}</td>
                      <td className="px-3 py-2">{p.disk_read_mbps.toFixed(3)} MB/s</td>
                      <td className="px-3 py-2">{p.disk_write_mbps.toFixed(3)} MB/s</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {/* Clean Monitor Log Dialog */}
      <Dialog open={cleanModalOpen} onOpenChange={setCleanModalOpen}>
        <DialogContent className="max-w-md rounded-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Trash2 className="size-4 text-destructive" />
              Clear Monitor History
            </DialogTitle>
            <DialogDescription>
              Currently storing{" "}
              <strong className="font-mono text-foreground">{data?.total_stored_samples ?? 0}</strong> history{" "}
              {(data?.total_stored_samples ?? 0) === 1 ? "entry" : "entries"} (
              <strong className="font-mono text-cyan">{data?.storage_formatted ?? "0 B"}</strong>) in SQLite.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 pt-1">
            <div className="space-y-2.5 rounded-xl border border-border bg-secondary/25 p-3.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Clock className="size-3.5 text-cyan" />
                Option 1: Clean Old Records Only (Keep Recent)
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {[1, 7, 14, 30].map((d) => (
                  <Button
                    key={d}
                    type="button"
                    size="sm"
                    variant={Number(pruneDays) === d ? "secondary" : "outline"}
                    className="h-7 px-2.5 text-xs"
                    onClick={() => setPruneDays(String(d))}
                  >
                    &gt; {d}d
                  </Button>
                ))}
                <input
                  aria-label="Prune monitor days"
                  type="number"
                  min="1"
                  max="365"
                  className={cn(inputCls, "ml-auto h-7 w-18 px-2 font-mono text-xs")}
                  value={pruneDays}
                  onChange={(e) => setPruneDays(e.target.value)}
                />
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="w-full text-xs"
                disabled={cleanBusy !== null}
                onClick={() => void handleCleanMonitor(Math.max(1, Math.min(365, Math.round(Number(pruneDays) || 30))))}
              >
                {cleanBusy?.startsWith("prune-")
                  ? "Cleaning old records..."
                  : `Clean Records Older Than ${Math.max(1, Math.round(Number(pruneDays) || 30))} Day(s)`}
              </Button>
            </div>

            <div className="space-y-2 rounded-xl border border-destructive/30 bg-destructive/5 p-3.5">
              <div className="text-xs font-semibold text-destructive">
                Option 2: Clear All Monitor History
              </div>
              <p className="text-[11px] text-muted-foreground">
                Deletes all recorded CPU, RAM, Disk, Traffic, and Disk I/O history rows immediately. Live telemetry will continue recording every 10 seconds.
              </p>
              <Button
                type="button"
                size="sm"
                variant="destructive"
                className="w-full text-xs"
                disabled={cleanBusy !== null}
                onClick={() => void handleCleanMonitor(null)}
              >
                <Trash2 className="mr-1.5 size-3.5" />
                {cleanBusy === "all" ? "Clearing all history..." : "Clean All Monitor History Now"}
              </Button>
            </div>

            <div className="flex justify-end">
              <Button type="button" size="sm" variant="ghost" onClick={() => setCleanModalOpen(false)}>
                Cancel
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
