import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState, useEffect } from "react";
import {
  Activity,
  Database,
  Rocket,
  Settings2,
  LayoutGrid,
  Play,
  Square,
  RotateCw,
  ArrowRight,
  ExternalLink,
  Link2,
  Wrench,
  Zap,
  Atom,
  Hexagon,
  Globe2,
  Github,
  Package,
  Cloud,
  Workflow,
  ShieldCheck,
  ChevronRight,
  Monitor,
  Apple,
  Terminal,
} from "lucide-react";
import { LineChart, Line, XAxis, YAxis, ResponsiveContainer, CartesianGrid } from "recharts";
import { toast } from "sonner";
import { Panel, Pill, Btn } from "@/components/cp/ui";
import { Gauge } from "@/components/cp/Gauge";
import { SystemReports } from "@/components/cp/SystemReports";
import { meta } from "@/components/cp/meta";
import { cn } from "@/lib/utils";
import { useSystemStats } from "@/hooks/useSystemStats";
import { serviceApi } from "@/api/service.api";
import { databaseApi } from "@/api/database.api";
import { systemApi } from "@/api/system.api";
import { SkillIcon } from "@/components/cp/SkillIcon";
import { CrossTechHomePromoBanner } from "@/components/cp/CrossTechPromo";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

export const Route = createFileRoute("/")({
  head: () =>
    meta(
      "Dashboard",
      "CrossPanel system dashboard with live telemetry, service monitoring, and multi-OS DevOps controls."
    ),
  component: Dashboard,
});

const apps = [
  { name: "WordPress", skill: "wordpress", sub: "CMS", cls: "bg-secondary/40 hover:border-cyan/50" },
  { name: "FastAPI", skill: "fastapi", sub: "Python", cls: "bg-secondary/40 hover:border-emerald-500/50" },
  { name: "Node.js", skill: "nodejs", sub: "Runtime", cls: "bg-secondary/40 hover:border-green-500/50" },
  { name: "React", skill: "react", sub: "Frontend", cls: "bg-secondary/40 hover:border-cyan/50" },
];
const eco = [
  { t: "Git Auto-Deploy", d: "Connect GitHub/GitLab, Auto Build & Deploy", icon: Github, to: "/deployments" },
  { t: "App Library", d: "Laravel, Django, PostgreSQL, etc.", icon: Package, to: "/applications" },
  { t: "Network Tunnels", d: "Cloudflare Tunnels, Ngrok, HTTPS", icon: Cloud, to: "/tunnels" },
  { t: "DevOps Automation", d: "Jenkins Pipelines, Ansible Playbooks", icon: Workflow, to: "/automation" },
  { t: "Security & Firewall", d: "Smart Firewall, File Manager", icon: ShieldCheck, to: "/security" },
] as const;

function Dashboard() {
  const navigate = useNavigate();
  const { stats, history, isLive } = useSystemStats(2500);
  const [os, setOs] = useState<string>("Linux");
  const [configuringOs, setConfiguringOs] = useState(false);
  const [actingService, setActingService] = useState<string | null>(null);
  const [liveServices, setLiveServices] = useState<any[]>([]);
  const [loadingServices, setLoadingServices] = useState(import.meta.env.MODE !== "test");

  const fetchLiveServices = async () => {
    try {
      const data = await serviceApi.list();
      setLiveServices(Array.isArray(data) ? data : []);
    } catch {
      setLiveServices([]);
    } finally {
      setLoadingServices(false);
    }
  };

  useEffect(() => {
    if (import.meta.env.MODE !== "test") {
      fetchLiveServices();
    }
  }, []);

  useEffect(() => {
    if (stats?.platform_system) {
      const detected = stats.platform_system.toLowerCase();
      if (detected.includes("windows")) setOs("Windows");
      else if (detected.includes("darwin") || detected.includes("mac")) setOs("macOS");
      else setOs("Linux");
    }
  }, [stats?.platform_system]);

  const last = history[history.length - 1] ?? { t: 0, cpu: 0, ram: 0, disk: 0 };

  const handleServiceAction = async (serviceName: string, action: "start" | "stop" | "restart") => {
    const actionMeta =
      action === "stop"
        ? {
            title: `Stop Service "${serviceName}"?`,
            description: `Are you sure you want to stop the "${serviceName}" service on this host?`,
            impact: "Websites, APIs, or dependent workloads relying on this service will become unavailable until started again.",
            tone: "danger" as const,
            confirmLabel: "Yes, Stop Service",
          }
        : action === "restart"
        ? {
            title: `Restart Service "${serviceName}"?`,
            description: `Confirm restarting the "${serviceName}" daemon to reload its active runtime and configuration.`,
            impact: "Active connections to this service will briefly drop while the process restarts.",
            tone: "warning" as const,
            confirmLabel: "Yes, Restart Service",
          }
        : {
            title: `Start Service "${serviceName}"?`,
            description: `Confirm starting the "${serviceName}" service on this host.`,
            impact: "The service will bind to its configured network port and begin accepting connections.",
            tone: "info" as const,
            confirmLabel: "Yes, Start Service",
          };
    const confirmed = await confirmAction({
      ...actionMeta,
      category: "Service Control",
      target: serviceName,
    });
    if (!confirmed) return;
    setActingService(serviceName);
    try {
      if (action === "start") await serviceApi.start(serviceName);
      else if (action === "stop") await serviceApi.stop(serviceName);
      else await serviceApi.restart(serviceName);
      toast.success(`Service "${serviceName}" ${action === "stop" ? "stopped" : `${action}ed`} successfully.`);
      await fetchLiveServices();
    } catch (err: any) {
      toast.error(err?.message || `Unable to ${action} service "${serviceName}".`);
    } finally {
      setActingService(null);
    }
  };

  const handleSetTargetOS = async (osName: string) => {
    const confirmed = await confirmAction({
      title: `Switch Target OS Profile to ${osName}?`,
      description: `Confirm configuring CrossPanel's active service and firewall adapter profile for ${osName}.`,
      target: osName,
      category: "System Configuration",
      impact: "Service discovery, package installers, and firewall commands will immediately target this OS profile.",
      tone: "warning",
      confirmLabel: `Yes, Switch to ${osName}`,
    });
    if (!confirmed) return;
    setOs(osName);
    const targetMap: Record<string, "linux" | "mac" | "windows"> = {
      Linux: "linux",
      macOS: "mac",
      Windows: "windows",
    };
    const target = targetMap[osName] ?? "auto";
    setConfiguringOs(true);
    try {
      const res = await systemApi.setTargetOS(target);
      toast.success(res.message || `Target environment switched to ${osName}.`);
      await fetchLiveServices();
    } catch (err: any) {
      toast.error(err?.message || `Failed to switch target OS to ${osName}.`);
    } finally {
      setConfiguringOs(false);
    }
  };

  const handleLaunchPma = async () => {
    try {
      const res = await databaseApi.launchPhpMyAdmin();
      toast.success(res.message || "phpMyAdmin launched!");
      window.open(res.url, "_blank");
    } catch {
      window.open("http://localhost:888", "_blank");
      toast.info("Opening phpMyAdmin on port 888...");
    }
  };

  return (
    <div className="grid gap-5 xl:grid-cols-12">
      <CrossTechHomePromoBanner className="xl:col-span-12" />

      <Panel
        title="System Monitor"
        icon={Activity}
        className="xl:col-span-7"
        action={
          <div className="flex items-center gap-4 text-xs">
            <Pill tone={isLive ? "success" : "muted"}>
              {isLive ? "● Live Telemetry" : "● Connecting..."}
            </Pill>
            <span className="text-chart-1">● CPU</span>
            <span className="text-chart-2">● RAM</span>
            <span className="text-chart-3">● Disk</span>
          </div>
        }
      >
        <div className="grid items-center gap-4 lg:grid-cols-[auto_1fr]">
          <div className="flex justify-around gap-2">
            <Gauge value={Math.round(last.cpu)} label="CPU" color="var(--chart-1)" />
            <Gauge value={Math.round(last.ram)} label="RAM" color="var(--chart-2)" />
            <Gauge value={Math.round(last.disk)} label="Disk" color="var(--chart-3)" />
          </div>
          <div className="h-44">
            <ResponsiveContainer>
              <LineChart data={history}>
                <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" />
                <XAxis dataKey="t" hide />
                <YAxis domain={[0, 100]} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} width={30} />
                {(["cpu", "ram", "disk"] as const).map((k, i) => (
                  <Line
                    key={k}
                    dataKey={k}
                    stroke={`var(--chart-${i + 1})`}
                    strokeWidth={2}
                    dot={false}
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
        {stats && (
          <div className="mt-3 flex flex-wrap items-center justify-between border-t border-border pt-3 text-xs text-muted-foreground">
            <div>Host: <span className="font-semibold text-foreground">{stats.hostname}</span></div>
            <div>OS: <span className="font-semibold text-foreground">{stats.os_name} {stats.os_version}</span></div>
            <div>RAM: <span className="font-semibold text-foreground">{stats.ram_used_gb} / {stats.ram_total_gb} GB</span></div>
            <div>Uptime: <span className="font-semibold text-foreground">{Math.round(stats.uptime_seconds / 3600)}h</span></div>
          </div>
        )}
      </Panel>

      <Panel
        title="Services Status"
        icon={Database}
        className="xl:col-span-5"
        action={
          <Link to="/service" className="flex items-center gap-1 rounded-full border border-border px-3 py-1 text-xs">
            View All <ArrowRight className="h-3 w-3" />
          </Link>
        }
      >
        <div className="space-y-3">
          {liveServices.length > 0 ? (
            liveServices.slice(0, 5).map((s) => {
              const isRunning = s.is_active || s.status === "running";
              return (
                <div key={s.name} className="flex items-center gap-3">
                  <div className={`grid h-9 w-9 shrink-0 place-items-center rounded-lg font-bold uppercase ${
                    isRunning ? "bg-success/15 text-success" : "bg-secondary text-muted-foreground"
                  }`}>
                    {s.name[0]}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-medium capitalize text-sm">{s.display_name || s.name}</span>
                      {s.default_port && (
                        <span className="font-mono text-[11px] text-muted-foreground">:{s.default_port}</span>
                      )}
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5">
                      <Pill tone={s.run_mode === "docker" ? "primary" : "muted"}>
                        {s.run_mode === "docker" ? "Docker" : "Native"}
                      </Pill>
                    </div>
                  </div>
                  <Pill tone={isRunning ? "success" : "muted"}>
                    {isRunning ? "Running" : "Stopped"}
                  </Pill>
                  <div className="flex gap-1.5">
                    {isRunning ? (
                      <button
                        disabled={actingService === s.name}
                        onClick={() => handleServiceAction(s.name, "stop")}
                        className="rounded-md bg-destructive p-2 transition hover:opacity-90 disabled:opacity-50"
                        title="Stop service"
                      >
                        <Square className="h-3.5 w-3.5" />
                      </button>
                    ) : (
                      <button
                        disabled={actingService === s.name}
                        onClick={() => handleServiceAction(s.name, "start")}
                        className="rounded-md bg-primary p-2 transition hover:opacity-90 disabled:opacity-50"
                        title="Start service"
                      >
                        <Play className="h-3.5 w-3.5" />
                      </button>
                    )}
                    <button
                      disabled={actingService === s.name || !isRunning}
                      onClick={() => handleServiceAction(s.name, "restart")}
                      className="rounded-md bg-primary/70 p-2 transition hover:opacity-90 disabled:opacity-50"
                      title="Restart service"
                    >
                      <RotateCw className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })
          ) : loadingServices ? (
            <div className="py-6 text-center text-sm text-muted-foreground">Loading services...</div>
          ) : (
            <div className="flex flex-col items-center justify-center gap-2 py-6 text-center text-sm text-muted-foreground">
              <span>No managed services detected on this host.</span>
              <Link to="/service" className="text-xs font-medium text-primary hover:underline">
                Manage Services →
              </Link>
            </div>
          )}
        </div>
      </Panel>

      <SystemReports />

      <Panel
        title="One-Click Deployment"
        icon={Rocket}
        className="xl:col-span-5"
        action={
          <Link to="/applications" className="flex items-center gap-1 rounded-full border border-border px-3 py-1 text-xs">
            View All <ArrowRight className="h-3 w-3" />
          </Link>
        }
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {apps.map((a) => (
            <button
              key={a.name}
              onClick={() => navigate({ to: "/applications" })}
              className={cn(
                "group flex flex-col items-center gap-2 rounded-xl border border-border p-4 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md",
                a.cls
              )}
            >
              <div className="grid size-12 place-items-center rounded-xl bg-background/50 p-1">
                <SkillIcon name={a.skill} size={40} />
              </div>
              <div className="font-display font-semibold text-sm group-hover:text-cyan transition-colors">{a.name}</div>
              <div className="text-xs text-muted-foreground">{a.sub}</div>
            </button>
          ))}
        </div>
      </Panel>

      <Panel title="Quick Database Access" icon={Database} className="xl:col-span-4">
        <Btn className="h-20 w-full flex-col text-lg" onClick={handleLaunchPma}>
          phpMyAdmin<span className="text-xs font-normal opacity-80">(Password-free Port 888)</span>
        </Btn>
        <div className="mt-3 grid grid-cols-2 gap-3">
          <Btn variant="ghost" onClick={() => window.open("http://localhost:888", "_blank")}>
            <ExternalLink className="h-4 w-4" />Direct Access
          </Btn>
          <Btn variant="ghost" onClick={() => toast.info("phpMyAdmin is preconfigured on Port 888")}>
            <Link2 className="h-4 w-4" />Port : 888
          </Btn>
        </div>
      </Panel>

      <Panel title="Target OS Setup" icon={Settings2} className="xl:col-span-3">
        <div className="grid grid-cols-3 gap-2">
          {[
            { n: "Linux", i: Terminal },
            { n: "macOS", i: Apple },
            { n: "Windows", i: Monitor },
          ].map((o) => (
            <button
              key={o.n}
              disabled={configuringOs}
              onClick={() => handleSetTargetOS(o.n)}
              className={cn(
                "flex flex-col items-center gap-1 rounded-xl border p-3 text-sm font-semibold transition",
                os === o.n ? "border-primary bg-primary/25 shadow-glow" : "border-border bg-secondary/50"
              )}
            >
              <o.i className="h-7 w-7" />
              {o.n}
            </button>
          ))}
        </div>
        <Btn className="mt-3 w-full" disabled={configuringOs} onClick={() => handleSetTargetOS(os)}>
          <Wrench className="h-4 w-4" />{configuringOs ? "Configuring..." : "Configure Environment"}
        </Btn>
      </Panel>

      <Panel title="DevOps Ecosystem" icon={LayoutGrid} className="xl:col-span-12">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {eco.map((e) => (
            <Link
              key={e.t}
              to={e.to}
              className="group flex flex-col gap-3 rounded-xl border border-border bg-secondary/50 p-4 hover:border-primary"
            >
              <div className="flex items-center gap-3">
                <e.icon className="h-8 w-8 text-cyan" />
                <span className="font-display font-semibold">{e.t}</span>
              </div>
              <div className="flex items-end justify-between gap-2 text-sm text-muted-foreground">
                {e.d}
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground group-hover:shadow-glow">
                  <ChevronRight className="h-4 w-4" />
                </span>
              </div>
            </Link>
          ))}
        </div>
      </Panel>
    </div>
  );
}
