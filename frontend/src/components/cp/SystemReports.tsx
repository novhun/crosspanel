import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, HardDrive, Network, Pause, Play, Activity } from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Btn, inputCls, Panel, Pill } from "@/components/cp/ui";
import { demoDisks, reportPoint, type NetworkScope } from "@/components/cp/report-data";
import { useSystemStats } from "@/hooks/useSystemStats";
import { systemApi } from "@/api/system.api";

function ReportChart({ data, series, unit }: {
  data: ReturnType<typeof reportPoint>[];
  series: { key: "upstream" | "downstream" | "read" | "write"; name: string; color: string }[];
  unit: string;
}) {
  return (
    <div className="h-40 min-w-0" role="img" aria-label={`${series.map(s => s.name).join(" and ")} chart in ${unit}`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 10, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="tick" hide />
          <YAxis width={32} domain={[0, "auto"]} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} axisLine={false} tickLine={false} />
          <Tooltip content={({ active, payload }) => active && payload?.length ? (
            <div className="rounded-lg border border-border bg-popover p-3 text-xs text-popover-foreground shadow-glow">
              {payload.map(item => <div key={String(item.dataKey)}>{item.name}: {Number(item.value).toFixed(2)} {unit}</div>)}
            </div>
          ) : null} />
          {series.map(s => <Line key={s.key} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2} dot={false} isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function SystemReports() {
  const { stats, isLive } = useSystemStats(3000);
  const [scope, setScope] = useState<string>("All");
  const [tick, setTick] = useState(0);
  const [paused, setPaused] = useState(false);
  const isTestMode = import.meta.env.MODE === "test";

  const [liveHistory, setLiveHistory] = useState<ReturnType<typeof reportPoint>[]>([]);
  const [liveInterfaces, setLiveInterfaces] = useState<string[]>([]);
  const [liveDisks, setLiveDisks] = useState<Array<{ name: string; device: string; used: number; capacity: number }>>([]);
  const [liveTotals, setLiveTotals] = useState<{ sent: number; received: number }>({ sent: 0, received: 0 });

  useEffect(() => {
    if (paused) return;
    if (isTestMode) {
      const timer = setInterval(() => setTick(value => value + 1), 2000);
      return () => clearInterval(timer);
    }

    let cancelled = false;
    const pollIo = async () => {
      try {
        const res = await systemApi.getIoStats(scope);
        if (cancelled) return;
        setTick(prev => {
          const nextTick = prev + 1;
          setLiveHistory(hist => {
            const point = {
              tick: nextTick,
              upstream: res.upstream_kbps,
              downstream: res.downstream_kbps,
              read: res.read_mbps,
              write: res.write_mbps,
              sent: res.sent_gb,
              received: res.received_gb,
            };
            const updated = [...hist, point];
            return updated.length > 30 ? updated.slice(-30) : updated;
          });
          return nextTick;
        });
        if (Array.isArray(res.interfaces)) setLiveInterfaces(res.interfaces);
        if (Array.isArray(res.disks)) {
          setLiveDisks(res.disks.map(d => ({
            name: d.name,
            device: d.device,
            used: d.used_gb,
            capacity: d.capacity_gb,
          })));
        }
        setLiveTotals({ sent: res.sent_gb, received: res.received_gb });
      } catch {
        // Keep last observed values if transient network error occurs
      }
    };

    pollIo();
    const timer = setInterval(pollIo, 2000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [paused, scope, isTestMode]);

  const data = isTestMode
    ? Array.from({ length: 30 }, (_, index) => reportPoint(scope as NetworkScope, tick - 29 + index))
    : liveHistory;
  const current = isTestMode
    ? reportPoint(scope as NetworkScope, tick)
    : (liveHistory[liveHistory.length - 1] ?? { tick, upstream: 0, downstream: 0, read: 0, write: 0, sent: 0, received: 0 });

  const displayDisks = !isTestMode && liveDisks.length > 0
    ? liveDisks
    : (isLive && stats)
      ? [
          {
            name: stats.platform_system === "Windows" ? "System Drive (C:)" : "Root (/)",
            device: stats.platform_system === "Windows" ? "C:\\" : "/dev/root",
            used: stats.disk_used_gb,
            capacity: stats.disk_total_gb
          }
        ]
      : (isTestMode ? demoDisks : []);

  const used = displayDisks.reduce((sum, disk) => sum + disk.used, 0);
  const capacity = displayDisks.reduce((sum, disk) => sum + disk.capacity, 0);

  const totalSentGb = !isTestMode
    ? (liveTotals.sent || (stats?.net_bytes_sent_mb ? stats.net_bytes_sent_mb / 1024 : 0))
    : current.sent;
  const totalRecvGb = !isTestMode
    ? (liveTotals.received || (stats?.net_bytes_recv_mb ? stats.net_bytes_recv_mb / 1024 : 0))
    : current.received;
  const networkOptions = isTestMode ? ["All", "eth0", "lo"] : ["All", ...liveInterfaces];

  return (
    <div className="xl:col-span-12">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-lg font-semibold">Resource Reports</h2>
        <div className="flex items-center gap-2">
          <Pill tone={isLive ? "success" : "muted"}>
            {isLive ? "● Connected (Live Host)" : "● Connecting..."}
          </Pill>
          <a
            href="/logs?tab=monitor"
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-card/80 px-2.5 text-xs font-medium text-cyan hover:border-cyan/50 hover:bg-accent/50 transition-colors"
            title="Open historical CPU, RAM, Disk, Traffic & Disk I/O charts"
          >
            <Activity className="h-3.5 w-3.5" />
            History Charts
          </a>
          <Btn variant="ghost" className="h-8 w-8 p-0" aria-label={paused ? "Resume reports" : "Pause reports"} title={paused ? "Resume reports" : "Pause reports"} onClick={() => setPaused(value => !value)}>
            {paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
          </Btn>
        </div>
      </div>
      <div className="grid gap-5 lg:grid-cols-2 xl:grid-cols-12">
        <Panel title="Disk Usage" icon={HardDrive} className="xl:col-span-3">
          <div className="mb-5 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-semibold">{capacity > 0 ? Math.round(used / capacity * 100) : 0}%</span>
            <span className="text-xs text-muted-foreground">used</span>
          </div>
          <div className="max-h-56 space-y-5 overflow-y-auto pr-1">
            {displayDisks.map(disk => <div key={disk.name}>
              <div className="mb-1 flex justify-between gap-2 text-sm">
                <span className="truncate font-mono" title={disk.name}>{disk.name}</span>
                <span className="shrink-0 text-muted-foreground">{disk.capacity > 0 ? (disk.used / disk.capacity * 100).toFixed(1) : 0}%</span>
              </div>
              <progress className="h-2 w-full overflow-hidden rounded-full [&::-webkit-progress-bar]:bg-secondary [&::-webkit-progress-value]:bg-chart-3 [&::-moz-progress-bar]:bg-chart-3" value={disk.used} max={disk.capacity} aria-label={`${disk.name} disk usage`} />
              <div className="mt-1 flex flex-wrap justify-between gap-1 text-xs text-muted-foreground">
                <span className="truncate" title={disk.device}>{disk.device}</span>
                <span className="shrink-0">{disk.used.toFixed(1)} / {disk.capacity.toFixed(1)} GB</span>
              </div>
            </div>)}
          </div>
          <div className="mt-5 flex justify-between border-t border-border pt-3 text-xs text-muted-foreground">
            <span>Available</span>
            <span className="font-mono text-foreground">{Math.max(0, capacity - used).toFixed(1)} GB</span>
          </div>
        </Panel>
        <Panel title="Traffic" icon={Network} className="xl:col-span-5" action={
          <div className="flex items-center gap-1.5 text-xs">
            <label htmlFor="report-network" className="text-muted-foreground">Net:</label>
            <select id="report-network" className={`${inputCls} h-8 w-24 px-2`} value={scope} onChange={event => { setScope(event.target.value); setLiveHistory([]); }}>
              {networkOptions.map(opt => <option key={opt} value={opt}>{opt}</option>)}
            </select>
          </div>
        }>
          <div className="mb-2 grid grid-cols-2 gap-4">
            <div>
              <div className="flex items-center gap-1 text-xs text-chart-1"><ArrowUp className="h-3.5 w-3.5" />Upstream</div>
              <div className="mt-1 font-mono text-xl font-semibold">{current.upstream.toFixed(2)} <span className="text-xs text-muted-foreground">KB/s</span></div>
            </div>
            <div>
              <div className="flex items-center gap-1 text-xs text-chart-2"><ArrowDown className="h-3.5 w-3.5" />Downstream</div>
              <div className="mt-1 font-mono text-xl font-semibold">{current.downstream.toFixed(2)} <span className="text-xs text-muted-foreground">KB/s</span></div>
            </div>
          </div>
          <ReportChart data={data} unit="KB/s" series={[{ key: "upstream", name: "Upstream", color: "var(--chart-1)" }, { key: "downstream", name: "Downstream", color: "var(--chart-2)" }]} />
          <div className="mt-3 grid grid-cols-2 gap-4 border-t border-border pt-3">
            <div>
              <div className="text-xs text-muted-foreground">Total sent</div>
              <div className="mt-1 font-mono font-semibold">{totalSentGb.toFixed(2)} GB</div>
            </div>
            <div>
              <div className="text-xs text-muted-foreground">Total received</div>
              <div className="mt-1 font-mono font-semibold">{totalRecvGb.toFixed(2)} GB</div>
            </div>
          </div>
        </Panel>
        <Panel title="Disk IO" icon={Activity} className="lg:col-span-2 xl:col-span-4" action={<span className="whitespace-nowrap text-xs text-muted-foreground">{paused ? "Paused" : "Realtime · 2s"}</span>}>
          <div className="mb-2 grid grid-cols-2 gap-4">
            <div>
              <div className="text-xs text-chart-3">Read</div>
              <div className="mt-1 font-mono text-xl font-semibold">{current.read.toFixed(2)} <span className="text-xs text-muted-foreground">MB/s</span></div>
            </div>
            <div>
              <div className="text-xs text-chart-4">Write</div>
              <div className="mt-1 font-mono text-xl font-semibold">{current.write.toFixed(2)} <span className="text-xs text-muted-foreground">MB/s</span></div>
            </div>
          </div>
          <ReportChart data={data} unit="MB/s" series={[{ key: "read", name: "Read", color: "var(--chart-3)" }, { key: "write", name: "Write", color: "var(--chart-4)" }]} />
          <div className="mt-3 flex justify-between gap-2 border-t border-border pt-3 text-xs text-muted-foreground">
            <span>Disk: All</span>
            <span>Last 60 seconds</span>
          </div>
        </Panel>
      </div>
    </div>
  );
}