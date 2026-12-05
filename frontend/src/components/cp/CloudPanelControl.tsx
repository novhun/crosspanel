import { useEffect, useState, type FormEvent } from "react";
import {
  Activity,
  AlertCircle,
  Archive,
  Bell,
  Box,
  CheckCircle2,
  Cpu,
  Database,
  Flame,
  Globe,
  HardDrive,
  Layers,
  Loader2,
  Network,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  RotateCw,
  ScrollText,
  Server,
  Shield,
  Skull,
  Square,
  Terminal,
  Trash2,
  Webhook,
  Workflow,
  Zap,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { Btn, Panel, Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { confirmAction } from "./ConfirmActionDialog";
import {
  cloudApi,
  type CloudCapabilityFeature,
  type CloudConnectionItem,
} from "@/api/cloud.api";

const isTestMode = import.meta.env.MODE === "test";

function featureIcon(id: string) {
  switch (id) {
    case "service":
      return Server;
    case "docker":
      return Box;
    case "website":
      return Globe;
    case "database":
      return Database;
    case "deploy":
      return Rocket;
    case "tunnel":
      return Network;
    case "firewall":
      return Shield;
    case "automation":
      return Workflow;
    case "ftp":
      return HardDrive;
    default:
      return Activity;
  }
}

interface CloudPanelControlProps {
  capabilities: CloudCapabilityFeature[];
  connections: CloudConnectionItem[];
  onRefreshParent: () => Promise<void>;
  onSaveWebhook: (preset: { name: string; feature: string; action: string; target: string }) => void;
}

export function CloudPanelControl({
  capabilities,
  connections,
  onRefreshParent,
  onSaveWebhook,
}: CloudPanelControlProps) {
  const [featureId, setFeatureId] = useState<string>("service");
  const [targetConnId, setTargetConnId] = useState<number | null>(null);
  const [liveData, setLiveData] = useState<any>(null);
  const [liveLoading, setLiveLoading] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [terminalCmd, setTerminalCmd] = useState<string>("");
  const [logsViewer, setLogsViewer] = useState<{ title: string; text: string } | null>(null);

  // Manual command bridge state
  const [bridgeAction, setBridgeAction] = useState<string>("restart");
  const [bridgeTarget, setBridgeTarget] = useState<string>("nginx");
  const [bridgeFwName, setBridgeFwName] = useState<string>("");
  const [bridgeFwPort, setBridgeFwPort] = useState<string>("8080");
  const [bridgeFwProto, setBridgeFwProto] = useState<string>("TCP");
  const [bridgeFwAction, setBridgeFwAction] = useState<string>("ALLOW");
  const [bridgeRunning, setBridgeRunning] = useState(false);
  const [bridgeOutput, setBridgeOutput] = useState<{ success: boolean; message: string; data?: unknown } | null>(null);

  // Inline Tunnel & FTP forms
  const [tunnelForm, setTunnelForm] = useState({ name: "", tunnel_type: "cloudflare", local_port: "80", auth_token: "" });
  const [ftpPort, setFtpPort] = useState("2121");

  const featureSpec = capabilities.find((f) => f.id === featureId) || capabilities[0]!;
  const crosspanelConns = connections.filter((c) => c.provider === "crosspanel");
  const discordConns = connections.filter((c) => c.provider === "discord");

  // Keep action & target defaults valid on feature switch
  useEffect(() => {
    if (!featureSpec) return;
    if (!featureSpec.actions.includes(bridgeAction)) {
      setBridgeAction(featureSpec.actions[0] || "status");
    }
    if (featureSpec.targets.length > 0 && !featureSpec.targets.some((t) => t.value === bridgeTarget)) {
      setBridgeTarget(featureSpec.targets[0]?.value || "");
    } else if (featureSpec.targets.length === 0 && !featureSpec.requires_target) {
      setBridgeTarget("");
    }
  }, [featureId, capabilities]);

  const loadSnapshot = async (feat = featureId, connId = targetConnId) => {
    if (isTestMode) return;
    setLiveLoading(true);
    try {
      const res = await cloudApi.controlLocalFeature({
        feature: feat,
        action: "list",
        target: "",
        ...(connId ? { conn_id: connId } : {}),
      });
      if (res.success) {
        setLiveData(res.data ?? null);
      } else {
        toast.error(res.message);
        setLiveData(null);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to load panel snapshot");
      setLiveData(null);
    } finally {
      setLiveLoading(false);
    }
  };

  useEffect(() => {
    loadSnapshot(featureId, targetConnId);
  }, [featureId, targetConnId]);

  const runLiveAction = async (
    feat: string,
    action: string,
    target: string,
    params?: Record<string, unknown>,
    options?: { skipRefresh?: boolean; logTitle?: string }
  ) => {
    const readOnly = new Set(["list", "status", "logs", "inspect"]);
    if (!readOnly.has(action)) {
      const hostLabel = targetConnId
        ? crosspanelConns.find((c) => c.id === targetConnId)?.name || `Remote Node #${targetConnId}`
        : "Local CrossPanel Host";
      const lower = action.toLowerCase();
      const isDanger = ["stop", "delete", "remove", "kill", "prune", "destroy", "uninstall", "down"].some((k) =>
        lower.includes(k)
      );
      const niceAction = action.replace(/_/g, " ");
      const confirmed = await confirmAction({
        title: `Execute "${feat}.${niceAction}" on ${hostLabel}?`,
        description: `Confirm running "${niceAction}" in the "${feat}" module${target ? ` for target "${target}"` : ""} on ${hostLabel}.`,
        target: `${hostLabel} · ${feat}.${action}${target ? `(${target})` : ""}`,
        category: targetConnId ? "Remote Panel Control" : "Panel Command Bridge",
        impact: isDanger
          ? "This administrative command can stop live services, terminate processes, prune data, or delete security/network resources immediately."
          : "This control action will execute immediately on the target CrossPanel server.",
        tone: isDanger ? "danger" : "warning",
        confirmLabel: `Yes, Execute ${niceAction}`,
      });
      if (!confirmed) return;
    }
    const key = `${feat}:${action}:${target}`;
    setBusyKey(key);
    setTerminalCmd("");
    try {
      const res = await cloudApi.controlLocalFeature({
        feature: feat,
        action,
        target,
        ...(params ? { params } : {}),
        ...(targetConnId ? { conn_id: targetConnId } : {}),
      });
      setBridgeOutput(res);
      const dataObj = res.data as
        | { requires_terminal?: boolean; command?: string; logs?: string; text?: string; output?: string }
        | undefined;
      if (dataObj?.requires_terminal && dataObj.command) {
        setTerminalCmd(String(dataObj.command));
      }
      if (action === "logs" || action === "run_playbook") {
        const logText =
          typeof dataObj?.logs === "string"
            ? dataObj.logs
            : typeof dataObj?.text === "string"
            ? dataObj.text
            : typeof dataObj?.output === "string"
            ? dataObj.output
            : JSON.stringify(res.data, null, 2);
        setLogsViewer({ title: options?.logTitle || `${feat}.${action} (${target})`, text: logText || "No logs available." });
      }
      if (res.success) {
        toast.success(res.message);
      } else {
        toast.error(res.message);
      }
      if (!options?.skipRefresh && action !== "logs") {
        await Promise.all([loadSnapshot(featureId, targetConnId), onRefreshParent()]);
      } else {
        await onRefreshParent();
      }
    } catch (err: any) {
      const msg = (err?.detail as any)?.detail || err?.message || "Execution failed";
      toast.error(msg);
      setBridgeOutput({ success: false, message: msg });
    } finally {
      setBusyKey(null);
    }
  };

  const handleRunCustomBridge = async () => {
    setBridgeRunning(true);
    try {
      const params: Record<string, unknown> | undefined =
        featureId === "firewall" && bridgeAction === "add"
          ? { name: bridgeFwName || `cloud-${bridgeFwPort}`, port: bridgeFwPort, protocol: bridgeFwProto, rule_action: bridgeFwAction }
          : undefined;
      await runLiveAction(
        featureId,
        bridgeAction,
        featureId === "firewall" && bridgeAction === "add" ? bridgeFwPort : bridgeTarget,
        params
      );
    } finally {
      setBridgeRunning(false);
    }
  };

  const handleCreateTunnel = async (e: FormEvent) => {
    e.preventDefault();
    await runLiveAction("tunnel", "create", tunnelForm.name, {
      name: tunnelForm.name.trim(),
      tunnel_type: tunnelForm.tunnel_type,
      local_port: Number(tunnelForm.local_port) || 80,
      auth_token: tunnelForm.auth_token.trim(),
    });
    setTunnelForm({ name: "", tunnel_type: "cloudflare", local_port: "80", auth_token: "" });
  };

  const handleAddFirewall = async (e: FormEvent) => {
    e.preventDefault();
    await runLiveAction("firewall", "add", bridgeFwPort, {
      name: bridgeFwName.trim() || `cloud-port-${bridgeFwPort}`,
      port: bridgeFwPort.trim(),
      protocol: bridgeFwProto,
      rule_action: bridgeFwAction,
    });
    setBridgeFwName("");
  };

  const sendCloudAlert = async (summary: string) => {
    const dc = discordConns[0];
    if (!dc) return;
    try {
      const res = await cloudApi.executeAction(dc.id, {
        action: "send_alert",
        target_id: "webhook-channel",
        params: { message: `[CrossPanel] ${summary}` },
      });
      if (res.success) toast.success(`Sent alert to ${dc.name}`);
      else toast.error(res.message);
    } catch (err: any) {
      toast.error(err?.message || "Failed to dispatch alert");
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[310px_1fr]">
      {/* Left Domain Rail */}
      <Panel title="Panel Domains" icon={Layers} className="h-fit">
        <div className="mb-3 space-y-1.5">
          <label className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Target Server</label>
          <select
            aria-label="Panel target host"
            className={`${inputCls} text-xs`}
            value={targetConnId ?? ""}
            onChange={(e) => setTargetConnId(e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">This CrossPanel Host (Local)</option>
            {crosspanelConns.map((c) => (
              <option key={c.id} value={c.id}>
                Remote: {c.name}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          {capabilities.map((feat) => {
            const Icon = featureIcon(feat.id);
            const selected = featureId === feat.id;
            const domainSkill =
              feat.id === "service"
                ? "nginx"
                : feat.id === "docker"
                ? "docker"
                : feat.id === "database"
                ? "postgres"
                : feat.id === "automation"
                ? "jenkins"
                : feat.id === "tunnel"
                ? "cloudflare"
                : null;
            return (
              <button
                key={feat.id}
                type="button"
                onClick={() => {
                  setFeatureId(feat.id);
                  setLogsViewer(null);
                }}
                className={cn(
                  "flex w-full items-center gap-3 rounded-xl border p-2.5 text-left transition",
                  selected ? "border-cyan bg-cyan/10 shadow-glow" : "border-border bg-secondary/35 hover:bg-secondary/65"
                )}
              >
                <span
                  className={cn(
                    "flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-border/60 p-1",
                    selected ? "bg-cyan/20 text-cyan" : "bg-card text-cyan"
                  )}
                >
                  {domainSkill ? <SkillIcon name={domainSkill} size={26} fallbackIcon={Icon} /> : <Icon className="h-4 w-4" />}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-display text-xs font-semibold">{feat.label}</span>
                    <span className="font-mono text-[10px] text-muted-foreground">{feat.actions.length}</span>
                  </div>
                  <p className="line-clamp-1 text-[11px] text-muted-foreground">{feat.description}</p>
                </div>
              </button>
            );
          })}
        </div>
      </Panel>

      {/* Right Interactive Domain Operations */}
      <div className="space-y-5 min-w-0">
        <Panel
          title={featureSpec.label}
          icon={featureIcon(featureSpec.id)}
          action={
            <div className="flex flex-wrap items-center gap-2">
              {discordConns.length > 0 && bridgeOutput?.message && (
                <Button size="sm" variant="outline" onClick={() => sendCloudAlert(bridgeOutput.message)}>
                  <Bell className="mr-1 h-3.5 w-3.5 text-cyan" />
                  Notify {discordConns[0]!.name}
                </Button>
              )}
              <Button size="sm" variant="outline" disabled={liveLoading} onClick={() => loadSnapshot(featureId, targetConnId)}>
                <RefreshCw className={cn("mr-1 h-3.5 w-3.5", liveLoading && "animate-spin")} />
                Refresh Live
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() =>
                  onSaveWebhook({
                    name: `${featureSpec.label}: ${bridgeAction} ${bridgeTarget || ""}`.trim(),
                    feature: featureId,
                    action: bridgeAction,
                    target: bridgeTarget,
                  })
                }
              >
                <Webhook className="mr-1 h-3.5 w-3.5 text-cyan" />
                Save as Inbound Webhook
              </Button>
            </div>
          }
        >
          {terminalCmd && (
            <div className="mb-4 rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs">
              <p className="font-semibold text-warning">Elevated terminal command required by OS:</p>
              <code className="mt-1 block break-all font-mono text-foreground">{terminalCmd}</code>
            </div>
          )}

          {liveLoading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin text-cyan" />
              Loading live {featureSpec.label} state...
            </div>
          ) : (
            <>
              {/* 1. SERVICES */}
              {featureId === "service" && Array.isArray(liveData) && (
                <div className="grid gap-3 md:grid-cols-2">
                  {liveData.map((s: any) => (
                    <div key={s.name} className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-secondary/35 p-4">
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-border/60 bg-card p-1">
                            <SkillIcon name={s.name} size={28} fallbackIcon={Server} />
                          </div>
                          <div className="min-w-0">
                            <h3 className="truncate font-display text-sm font-semibold">{s.display_name || s.name}</h3>
                            <p className="font-mono text-[11px] text-muted-foreground">
                              Port {s.default_port || "-"} · {s.run_mode || "native"} · CPU {s.cpu ?? 0}%
                            </p>
                          </div>
                        </div>
                        <Pill tone={s.is_active ? "success" : s.installed ? "warning" : "muted"}>
                          {s.is_active ? "running" : s.status || "stopped"}
                        </Pill>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 border-t border-border/60 pt-2.5">
                        <Button size="sm" variant="outline" disabled={busyKey === `service:start:${s.name}`} onClick={() => runLiveAction("service", "start", s.name, { mode: s.run_mode })}>
                          <Play className="h-3.5 w-3.5" /> Start
                        </Button>
                        <Button size="sm" variant="outline" disabled={busyKey === `service:stop:${s.name}`} onClick={() => runLiveAction("service", "stop", s.name, { mode: s.run_mode })}>
                          <Square className="h-3.5 w-3.5" /> Stop
                        </Button>
                        <Button size="sm" variant="outline" disabled={busyKey === `service:restart:${s.name}`} onClick={() => runLiveAction("service", "restart", s.name, { mode: s.run_mode })}>
                          <RotateCw className="h-3.5 w-3.5" /> Restart
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => runLiveAction("service", "logs", s.name, { mode: s.run_mode }, { skipRefresh: true, logTitle: `${s.name} logs` })}>
                          <ScrollText className="h-3.5 w-3.5" />
                        </Button>
                        <Button size="sm" variant="ghost" className="ml-auto text-cyan" title="Create Webhook for this service" onClick={() => onSaveWebhook({ name: `Restart ${s.name}`, feature: "service", action: "restart", target: s.name })}>
                          <Webhook className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* 2. DOCKER */}
              {featureId === "docker" && (
                <div className="space-y-3">
                  <div className="flex justify-end">
                    <Button size="sm" variant="outline" onClick={() => runLiveAction("docker", "prune_volumes", "")}>
                      <Trash2 className="mr-1 h-3.5 w-3.5 text-warning" /> Prune Unused Volumes
                    </Button>
                  </div>
                  {!Array.isArray(liveData) || liveData.length === 0 ? (
                    <p className="rounded-xl border border-dashed border-border py-8 text-center text-sm text-muted-foreground">No Docker containers detected on this host.</p>
                  ) : (
                    <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
                      {liveData.map((c: any) => {
                        const cname = c.Names || c.ID;
                        const up = String(c.State || c.Status || "").toLowerCase().includes("running") || String(c.Status || "").toLowerCase().startsWith("up");
                        return (
                          <div key={cname} className="flex flex-wrap items-center gap-3 p-3.5">
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-display text-sm font-semibold">{cname}</span>
                                <Pill tone={up ? "success" : "warning"}>{c.State || c.Status}</Pill>
                              </div>
                              <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground">{c.Image} · {c.Ports || "no mapped ports"}</p>
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              <Button size="sm" variant="outline" onClick={() => runLiveAction("docker", "start", cname)}><Play className="h-3.5 w-3.5" /> Start</Button>
                              <Button size="sm" variant="outline" onClick={() => runLiveAction("docker", "stop", cname)}><Square className="h-3.5 w-3.5" /> Stop</Button>
                              <Button size="sm" variant="outline" onClick={() => runLiveAction("docker", "restart", cname)}><RotateCw className="h-3.5 w-3.5" /> Restart</Button>
                              <Button size="sm" variant="ghost" onClick={() => runLiveAction("docker", "logs", cname, {}, { skipRefresh: true, logTitle: `${cname} logs` })}><ScrollText className="h-3.5 w-3.5" /></Button>
                              <Button size="sm" variant="ghost" className="text-cyan" onClick={() => onSaveWebhook({ name: `Restart ${cname}`, feature: "docker", action: "restart", target: cname })}><Webhook className="h-3.5 w-3.5" /></Button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* 3. WEBSITES & SSL */}
              {featureId === "website" && (
                !Array.isArray(liveData) || liveData.length === 0 ? (
                  <p className="rounded-xl border border-dashed border-border py-8 text-center text-sm text-muted-foreground">No websites configured yet.</p>
                ) : (
                  <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
                    {liveData.map((w: any) => (
                      <div key={w.id} className="flex flex-wrap items-center gap-3 p-4">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-display text-sm font-semibold">{w.domain}</span>
                            <Pill tone={w.active ? "success" : "muted"}>{w.active ? "Active" : "Stopped"}</Pill>
                            {w.ssl && <Pill tone="primary">HTTPS</Pill>}
                          </div>
                          <p className="mt-0.5 font-mono text-xs text-muted-foreground">
                            {w.engine} ({w.mode}) · Port {w.port} · {w.runtime}
                          </p>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("website", "toggle", w.domain)}>
                            {w.active ? <Square className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                            {w.active ? "Stop" : "Start"}
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("website", "issue_ssl", w.domain)}>
                            <Shield className="h-3.5 w-3.5 text-success" /> Issue SSL
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => runLiveAction("website", "logs", w.domain, {}, { skipRefresh: true, logTitle: `${w.domain} logs` })}>
                            <ScrollText className="h-3.5 w-3.5" />
                          </Button>
                          <Button size="sm" variant="ghost" className="text-cyan" onClick={() => onSaveWebhook({ name: `Toggle ${w.domain}`, feature: "website", action: "toggle", target: w.domain })}>
                            <Webhook className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )
              )}

              {/* 4. DATABASES & BACKUPS */}
              {featureId === "database" && (
                <div className="space-y-5">
                  <div>
                    <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Database Engines</h3>
                    <div className="grid gap-3 sm:grid-cols-2">
                      {(liveData?.engines || []).map((eng: any) => (
                        <div key={eng.canonical_name} className="flex items-center justify-between gap-2 rounded-xl border border-border bg-secondary/35 p-3">
                          <div className="flex items-center gap-2.5 min-w-0">
                            <SkillIcon name={eng.canonical_name} size={28} fallbackIcon={Database} />
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <span className="font-display text-xs font-semibold">{eng.name}</span>
                                <Pill tone={eng.status === "running" ? "success" : "muted"}>{eng.status}</Pill>
                              </div>
                              <span className="font-mono text-[11px] text-muted-foreground">Port {eng.port || "-"} · {eng.active_mode}</span>
                            </div>
                          </div>
                          {eng.canonical_name !== "sqlite" && (
                            <div className="flex gap-1">
                              <Button size="icon" variant="ghost" title={`Start ${eng.name}`} onClick={() => runLiveAction("database", "start", eng.canonical_name)}><Play className="h-3.5 w-3.5" /></Button>
                              <Button size="icon" variant="ghost" title={`Restart ${eng.name}`} onClick={() => runLiveAction("database", "restart", eng.canonical_name)}><RotateCw className="h-3.5 w-3.5" /></Button>
                              <Button size="icon" variant="ghost" title={`Stop ${eng.name}`} onClick={() => runLiveAction("database", "stop", eng.canonical_name)}><Square className="h-3.5 w-3.5" /></Button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Managed Databases & Instant Snapshot</h3>
                    {!liveData?.databases || liveData.databases.length === 0 ? (
                      <p className="rounded-xl border border-dashed border-border py-6 text-center text-xs text-muted-foreground">No databases detected yet.</p>
                    ) : (
                      <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
                        {liveData.databases.map((dbItem: any) => (
                          <div key={`${dbItem.engine}-${dbItem.name}`} className="flex flex-wrap items-center gap-3 p-3.5">
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-2">
                                <span className="font-display text-sm font-semibold">{dbItem.name}</span>
                                <Pill tone="primary">{dbItem.engine}</Pill>
                              </div>
                              <p className="font-mono text-xs text-muted-foreground">{dbItem.host}:{dbItem.port} · {dbItem.tables_count} tables · {dbItem.size_mb} MB</p>
                            </div>
                            <Button size="sm" variant="outline" onClick={() => runLiveAction("database", "backup", dbItem.name)}>
                              <Archive className="h-3.5 w-3.5 text-cyan" /> Backup Now
                            </Button>
                            <Button size="sm" variant="ghost" className="text-cyan" onClick={() => onSaveWebhook({ name: `Backup DB ${dbItem.name}`, feature: "database", action: "backup", target: dbItem.name })}>
                              <Webhook className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {Array.isArray(liveData?.backups) && liveData.backups.length > 0 && (
                    <div>
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Recent Snapshots ({liveData.backups.length})</h3>
                      <div className="max-h-44 overflow-auto divide-y divide-border rounded-xl border border-border bg-secondary/20">
                        {liveData.backups.slice(0, 8).map((b: any) => (
                          <div key={b.filename} className="flex items-center justify-between px-3.5 py-2 text-xs">
                            <span className="font-mono font-medium">{b.filename}</span>
                            <span className="font-mono text-muted-foreground">{b.size} · {b.time}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* 5. DEPLOYED APPS */}
              {featureId === "deploy" && (
                !Array.isArray(liveData) || liveData.length === 0 ? (
                  <p className="rounded-xl border border-dashed border-border py-8 text-center text-sm text-muted-foreground">No deployed applications yet.</p>
                ) : (
                  <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
                    {liveData.map((a: any) => (
                      <div key={a.id} className="flex flex-wrap items-center gap-3 p-4">
                        <div className="flex items-center gap-3 min-w-0 flex-1">
                          <SkillIcon name={a.template_name || "docker"} size={32} fallbackIcon={Rocket} />
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="font-display text-sm font-semibold">{a.name}</span>
                              <Pill tone={a.status === "running" ? "success" : "warning"}>{a.status}</Pill>
                            </div>
                            <p className="truncate font-mono text-xs text-muted-foreground">{a.template_name} · Port {a.port || "-"} · {a.mode}</p>
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("deploy", "start", a.name)}><Play className="h-3.5 w-3.5" /> Start</Button>
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("deploy", "stop", a.name)}><Square className="h-3.5 w-3.5" /> Stop</Button>
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("deploy", "restart", a.name)}><RotateCw className="h-3.5 w-3.5" /> Restart</Button>
                          <Button size="sm" variant="ghost" onClick={() => runLiveAction("deploy", "logs", a.name, {}, { skipRefresh: true, logTitle: `${a.name} app logs` })}><ScrollText className="h-3.5 w-3.5" /></Button>
                          <Button size="sm" variant="ghost" className="text-cyan" onClick={() => onSaveWebhook({ name: `Restart App ${a.name}`, feature: "deploy", action: "restart", target: a.name })}><Webhook className="h-3.5 w-3.5" /></Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )
              )}

              {/* 6. TUNNELS */}
              {featureId === "tunnel" && (
                <div className="space-y-4">
                  <form onSubmit={handleCreateTunnel} className="grid gap-3 rounded-xl border border-border bg-secondary/35 p-4 sm:grid-cols-4">
                    <input required placeholder="Tunnel name" className={inputCls} value={tunnelForm.name} onChange={(e) => setTunnelForm({ ...tunnelForm, name: e.target.value })} />
                    <select className={inputCls} value={tunnelForm.tunnel_type} onChange={(e) => setTunnelForm({ ...tunnelForm, tunnel_type: e.target.value })}>
                      <option value="cloudflare">Cloudflare Tunnel</option>
                      <option value="ngrok">Ngrok</option>
                    </select>
                    <input required type="number" placeholder="Local Port" className={`${inputCls} font-mono`} value={tunnelForm.local_port} onChange={(e) => setTunnelForm({ ...tunnelForm, local_port: e.target.value })} />
                    <Btn type="submit" className="h-10"><Plus className="h-4 w-4" /> Launch Tunnel</Btn>
                  </form>
                  {!Array.isArray(liveData) || liveData.length === 0 ? (
                    <p className="rounded-xl border border-dashed border-border py-6 text-center text-xs text-muted-foreground">No active or saved tunnels.</p>
                  ) : (
                    <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
                      {liveData.map((t: any) => (
                        <div key={`${t.id}-${t.name}`} className="flex flex-wrap items-center justify-between gap-3 p-3.5">
                          <div>
                            <div className="flex items-center gap-2">
                              <span className="font-display text-sm font-semibold">{t.name}</span>
                              <Pill tone={t.status === "active" || t.status === "running" ? "success" : "muted"}>{t.status}</Pill>
                            </div>
                            <p className="font-mono text-xs text-muted-foreground">:{t.local_port} → {t.remote_url || "pending"}</p>
                          </div>
                          <Button size="sm" variant="destructive" onClick={() => runLiveAction("tunnel", "stop", String(t.id))}>
                            <Square className="h-3.5 w-3.5" /> Stop
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* 7. FIREWALL */}
              {featureId === "firewall" && (
                <div className="space-y-4">
                  <form onSubmit={handleAddFirewall} className="grid gap-3 rounded-xl border border-border bg-secondary/35 p-4 sm:grid-cols-5">
                    <input placeholder="Rule name" className={inputCls} value={bridgeFwName} onChange={(e) => setBridgeFwName(e.target.value)} />
                    <input required placeholder="Port (e.g. 8080)" className={`${inputCls} font-mono`} value={bridgeFwPort} onChange={(e) => setBridgeFwPort(e.target.value)} />
                    <select className={inputCls} value={bridgeFwProto} onChange={(e) => setBridgeFwProto(e.target.value)}>
                      <option value="TCP">TCP</option>
                      <option value="UDP">UDP</option>
                      <option value="ANY">ANY</option>
                    </select>
                    <select className={inputCls} value={bridgeFwAction} onChange={(e) => setBridgeFwAction(e.target.value)}>
                      <option value="ALLOW">ALLOW</option>
                      <option value="DENY">DENY</option>
                    </select>
                    <Btn type="submit" className="h-10"><Shield className="h-4 w-4" /> Add Rule</Btn>
                  </form>
                  {!Array.isArray(liveData) || liveData.length === 0 ? (
                    <p className="rounded-xl border border-dashed border-border py-6 text-center text-xs text-muted-foreground">No custom host firewall rules recorded.</p>
                  ) : (
                    <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
                      {liveData.map((r: any, idx: number) => (
                        <div key={`${r.id ?? idx}-${r.name}`} className="flex flex-wrap items-center justify-between gap-3 p-3.5">
                          <div>
                            <div className="flex items-center gap-2">
                              <span className="font-display text-sm font-semibold">{r.name || `Port ${r.port}`}</span>
                              <Pill tone={r.action === "DENY" ? "danger" : "success"}>{r.action || "ALLOW"}</Pill>
                            </div>
                            <p className="font-mono text-xs text-muted-foreground">Port {r.port} / {r.protocol || "TCP"} · {r.direction || "IN"}</p>
                          </div>
                          <Button size="sm" variant="ghost" className="text-destructive" onClick={() => runLiveAction("firewall", "delete", String(r.id || r.name))}>
                            <Trash2 className="h-3.5 w-3.5" /> Remove
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* 8. AUTOMATION (JENKINS & ANSIBLE) */}
              {featureId === "automation" && (
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-2.5">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Jenkins CI Jobs</h3>
                    {(liveData?.jenkins || []).map((j: any) => (
                      <div key={j.id} className="rounded-xl border border-border bg-secondary/35 p-3.5 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <SkillIcon name="jenkins" size={24} />
                            <span className="truncate font-display text-sm font-semibold">{j.name}</span>
                          </div>
                          <Pill tone={j.last_status === "SUCCESS" ? "success" : j.last_status === "FAILURE" ? "danger" : "muted"}>{j.last_status}</Pill>
                        </div>
                        <p className="truncate font-mono text-xs text-muted-foreground">{j.job_name} · {j.url}</p>
                        <div className="flex gap-2">
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("automation", "trigger_jenkins", j.name)}>
                            <Play className="h-3.5 w-3.5" /> Build Now
                          </Button>
                          <Button size="sm" variant="ghost" className="ml-auto text-cyan" onClick={() => onSaveWebhook({ name: `Trigger ${j.name}`, feature: "automation", action: "trigger_jenkins", target: j.name })}>
                            <Webhook className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="space-y-2.5">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Ansible Playbooks</h3>
                    {(liveData?.ansible || []).map((pb: any) => (
                      <div key={pb.id} className="rounded-xl border border-border bg-secondary/35 p-3.5 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <SkillIcon name="ansible" size={24} />
                            <span className="truncate font-display text-sm font-semibold">{pb.name}</span>
                          </div>
                          <Pill tone={pb.last_status === "SUCCESS" ? "success" : pb.last_status === "FAILED" ? "danger" : "muted"}>{pb.last_status}</Pill>
                        </div>
                        <p className="line-clamp-1 text-xs text-muted-foreground">{pb.description || pb.inventory}</p>
                        <div className="flex gap-2">
                          <Button size="sm" variant="outline" onClick={() => runLiveAction("automation", "run_playbook", pb.name, {}, { logTitle: `${pb.name} Playbook Output` })}>
                            <Flame className="h-3.5 w-3.5 text-warning" /> Run Playbook
                          </Button>
                          <Button size="sm" variant="ghost" className="ml-auto text-cyan" onClick={() => onSaveWebhook({ name: `Run ${pb.name}`, feature: "automation", action: "run_playbook", target: pb.name })}>
                            <Webhook className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* 9. FTP SERVER */}
              {featureId === "ftp" && (
                <div className="rounded-xl border border-border bg-secondary/35 p-5 flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <HardDrive className="h-4 w-4 text-cyan" />
                      <h3 className="font-display font-semibold">Built-in CrossPanel FTP Daemon</h3>
                      <Pill tone={liveData?.running ? "success" : "muted"}>{liveData?.running ? "Running" : "Stopped"}</Pill>
                    </div>
                    <p className="mt-1 font-mono text-xs text-muted-foreground">
                      Port: {liveData?.port || ftpPort} · Active FTP accounts: {liveData?.accounts_count ?? 0}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      aria-label="FTP port"
                      className={`${inputCls} w-24 font-mono`}
                      value={ftpPort}
                      onChange={(e) => setFtpPort(e.target.value)}
                    />
                    {liveData?.running ? (
                      <Button size="sm" variant="destructive" onClick={() => runLiveAction("ftp", "stop", "")}><Square className="h-3.5 w-3.5" /> Stop FTP</Button>
                    ) : (
                      <Btn type="button" onClick={() => runLiveAction("ftp", "start", ftpPort, { port: Number(ftpPort) || 2121 })} className="h-9 px-3.5 text-xs"><Play className="h-3.5 w-3.5" /> Start FTP</Btn>
                    )}
                  </div>
                </div>
              )}

              {/* 10. SYSTEM TELEMETRY & PROCESSES */}
              {featureId === "system" && liveData?.stats && (
                <div className="space-y-5">
                  <div className="grid gap-3 sm:grid-cols-4">
                    <div className="rounded-xl border border-border bg-secondary/35 p-3.5">
                      <span className="text-xs text-muted-foreground">Host</span>
                      <p className="mt-1 truncate font-mono text-sm font-semibold">{liveData.stats.hostname}</p>
                      <p className="font-mono text-[11px] text-muted-foreground">{liveData.stats.os_name}</p>
                    </div>
                    {[
                      { label: "CPU", val: Math.round(liveData.stats.cpu_percent || 0), bar: "bg-cyan" },
                      { label: "Memory", val: Math.round(liveData.stats.ram_percent || 0), bar: "bg-success" },
                      { label: "Disk", val: Math.round(liveData.stats.disk_percent || 0), bar: "bg-warning" },
                    ].map((m) => (
                      <div key={m.label} className="rounded-xl border border-border bg-secondary/35 p-3.5">
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span>{m.label}</span>
                          <span className="font-mono font-bold text-foreground">{m.val}%</span>
                        </div>
                        <div className="mt-2 h-2 overflow-hidden rounded-full bg-card">
                          <div className={cn("h-full rounded-full", m.bar)} style={{ width: `${Math.min(100, m.val)}%` }} />
                        </div>
                      </div>
                    ))}
                  </div>

                  {Array.isArray(liveData.processes) && (
                    <div>
                      <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                        <Cpu className="h-3.5 w-3.5 text-cyan" /> Live Top Host Processes
                      </h3>
                      <div className="max-h-64 overflow-auto rounded-xl border border-border bg-secondary/20">
                        <table className="w-full text-xs">
                          <thead className="sticky top-0 bg-card/95 text-left uppercase text-muted-foreground">
                            <tr>
                              <th className="px-3 py-2">PID</th>
                              <th className="px-3 py-2">Process</th>
                              <th className="px-3 py-2">CPU</th>
                              <th className="px-3 py-2">Memory</th>
                              <th className="px-3 py-2 text-right">Action</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border/50">
                            {liveData.processes.map((proc: any) => (
                              <tr key={proc.pid} className="hover:bg-secondary/40">
                                <td className="px-3 py-2 font-mono">{proc.pid}</td>
                                <td className="px-3 py-2 font-medium">{proc.name}</td>
                                <td className="px-3 py-2 font-mono text-cyan">{proc.cpu_percent}%</td>
                                <td className="px-3 py-2 font-mono">{proc.memory_mb} MB</td>
                                <td className="px-3 py-2 text-right">
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    className="h-6 px-2 text-destructive"
                                    disabled={proc.pid <= 4}
                                    onClick={() => runLiveAction("system", "kill_process", String(proc.pid))}
                                  >
                                    <Skull className="h-3 w-3 mr-1" /> Kill
                                  </Button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </Panel>

        {/* Live Logs / Playbook Output Viewer */}
        {logsViewer && (
          <Panel
            title={logsViewer.title}
            icon={Terminal}
            action={<Button size="sm" variant="ghost" onClick={() => setLogsViewer(null)}>Close</Button>}
          >
            <pre className="max-h-72 overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs whitespace-pre-wrap">
              {logsViewer.text}
            </pre>
          </Panel>
        )}

        {/* Direct Action & Cloud Webhook Bridge */}
        <Panel title="Custom Command & Webhook Dispatcher" icon={Zap}>
          <div className="space-y-4">
            <div>
              <span className="mb-2 block text-xs font-semibold uppercase tracking-wide text-muted-foreground">1. Select Action</span>
              <div className="flex flex-wrap gap-2">
                {featureSpec.actions.map((act) => (
                  <button
                    key={act}
                    type="button"
                    onClick={() => setBridgeAction(act)}
                    className={cn(
                      "rounded-lg border px-3 py-1.5 font-mono text-xs font-semibold transition",
                      bridgeAction === act
                        ? "border-primary bg-gradient-primary text-primary-foreground shadow-glow"
                        : "border-border bg-secondary/50 text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {act}
                  </button>
                ))}
              </div>
            </div>

            {featureId === "firewall" && bridgeAction === "add" ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block space-y-1 text-xs">
                  <span>Port / Range</span>
                  <input className={`${inputCls} font-mono`} placeholder="8080" value={bridgeFwPort} onChange={(e) => setBridgeFwPort(e.target.value)} />
                </label>
                <label className="block space-y-1 text-xs">
                  <span>Protocol</span>
                  <select className={inputCls} value={bridgeFwProto} onChange={(e) => setBridgeFwProto(e.target.value)}>
                    <option value="TCP">TCP</option>
                    <option value="UDP">UDP</option>
                    <option value="ANY">ANY</option>
                  </select>
                </label>
              </div>
            ) : (
              bridgeAction !== "list" &&
              bridgeAction !== "prune_volumes" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  {featureSpec.targets.length > 0 && (
                    <label className="block space-y-1 text-xs">
                      <span>Pick Live Target from CrossPanel</span>
                      <select
                        className={inputCls}
                        value={featureSpec.targets.some((t) => t.value === bridgeTarget) ? bridgeTarget : ""}
                        onChange={(e) => setBridgeTarget(e.target.value)}
                      >
                        <option value="">Choose detected target...</option>
                        {featureSpec.targets.map((t) => (
                          <option key={t.value} value={t.value}>{t.label}</option>
                        ))}
                      </select>
                    </label>
                  )}
                  <label className="block space-y-1 text-xs">
                    <span>{featureSpec.target_label || "Target"}</span>
                    <input
                      className={`${inputCls} font-mono`}
                      placeholder="Enter name, domain, or ID"
                      value={bridgeTarget}
                      onChange={(e) => setBridgeTarget(e.target.value)}
                    />
                  </label>
                </div>
              )
            )}

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Btn type="button" disabled={bridgeRunning} onClick={handleRunCustomBridge}>
                {bridgeRunning ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                Execute {featureId}.{bridgeAction}
              </Btn>
              <span className="font-mono text-xs text-muted-foreground">POST /api/cloud/local-feature</span>
            </div>
          </div>
        </Panel>

        {bridgeOutput && (
          <Panel
            title="Execution Output"
            icon={bridgeOutput.success ? CheckCircle2 : AlertCircle}
            action={<Pill tone={bridgeOutput.success ? "success" : "danger"}>{bridgeOutput.success ? "Success" : "Failed"}</Pill>}
          >
            <p className="mb-3 text-sm font-medium">{bridgeOutput.message}</p>
            {bridgeOutput.data !== undefined && (
              <pre className="max-h-80 overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs">
                {JSON.stringify(bridgeOutput.data, null, 2)}
              </pre>
            )}
          </Panel>
        )}
      </div>
    </div>
  );
}
