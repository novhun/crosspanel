import { useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  Copy,
  Download,
  FileCode2,
  FileText,
  KeyRound,
  LayoutDashboard,
  Loader2,
  Play,
  PlugZap,
  Plus,
  RefreshCw,
  RotateCw,
  Server,
  Settings2,
  Square,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { confirmAction } from "./ConfirmActionDialog";
import { tunnelApi } from "@/api/tunnel.api";
import type {
  FrpAdminCreatePayload,
  FrpAdminDashboardResponse,
  FrpAdminRecord,
  TunnelCloudProfile,
} from "@/types/tunnel.types";
import type { ConnectMode, ExecutionMode, Tunnel } from "./tunnel-data";
import { broadcastSync } from "@/lib/sync";

function formatBytes(bytes?: number): string {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export const sampleFrpAdmins: FrpAdminRecord[] = [
  {
    id: 101,
    name: "Primary Local frps",
    role: "local",
    connect_mode: "manual",
    cloud_connection_id: null,
    cloud_connection_name: null,
    server_addr: "0.0.0.0",
    bind_port: 7000,
    vhost_http_port: 8080,
    vhost_https_port: 8443,
    subdomain_host: "frp.crosspanel.dev",
    allow_ports: "2000-3000,6000-6100",
    has_auth_token: true,
    masked_auth_token: "frp••••9a2f",
    dashboard_url: "",
    dashboard_port: 7500,
    dashboard_user: "admin",
    has_dashboard_password: true,
    execution_mode: "native",
    custom_toml: "",
    generated_toml: 'bindAddr = "0.0.0.0"\nbindPort = 7000\nvhostHTTPPort = 8080\n',
    client_snippet: 'serverAddr = "YOUR_SERVER_IP"\nserverPort = 7000',
    status: "active",
    running: true,
    pid: null,
    last_error: "",
  },
];

interface AdminDraft {
  editingId?: number | undefined;
  name: string;
  role: "local" | "remote";
  connect_mode: ConnectMode;
  cloud_connection_id: number | null;
  server_addr: string;
  bind_port: string;
  vhost_http_port: string;
  vhost_https_port: string;
  subdomain_host: string;
  allow_ports: string;
  auth_token: string;
  dashboard_url: string;
  dashboard_port: string;
  dashboard_user: string;
  dashboard_password: string;
  execution_mode: ExecutionMode;
  custom_toml: string;
}

const emptyAdminDraft = (role: "local" | "remote" = "local"): AdminDraft => ({
  name: role === "local" ? "Local FRP Server" : "Remote FRP Admin",
  role,
  connect_mode: "manual",
  cloud_connection_id: null,
  server_addr: role === "local" ? "0.0.0.0" : "",
  bind_port: "7000",
  vhost_http_port: "8080",
  vhost_https_port: "8443",
  subdomain_host: "",
  allow_ports: "",
  auth_token: "",
  dashboard_url: role === "remote" ? "http://127.0.0.1:7500" : "",
  dashboard_port: "7500",
  dashboard_user: "admin",
  dashboard_password: "admin",
  execution_mode: "native",
  custom_toml: "",
});

export function FrpManagerPanel({
  frpAdmins,
  setTestAdmins,
  clientTunnels,
  cloudProfiles,
  frpsInstalled,
  frpcInstalled,
  dockerAvailable,
  isTestMode,
  onRefresh,
  onRecord,
  onNewClientTunnel,
  onEditClientTunnel,
  onActionClientTunnel,
  onOpenLogsClientTunnel,
  onDeleteClientTunnel,
  onSwitchToInstallTab,
}: {
  frpAdmins: FrpAdminRecord[];
  setTestAdmins?: React.Dispatch<React.SetStateAction<FrpAdminRecord[]>> | undefined;
  clientTunnels: Tunnel[];
  cloudProfiles: TunnelCloudProfile[];
  frpsInstalled: boolean;
  frpcInstalled: boolean;
  dockerAvailable: boolean;
  isTestMode: boolean;
  onRefresh: () => Promise<void>;
  onRecord: (domain: string, message: string) => void;
  onNewClientTunnel: (opts?: { connectMode?: ConnectMode; frpAdminId?: number | null }) => void;
  onEditClientTunnel: (tunnel: Tunnel) => void;
  onActionClientTunnel: (tunnel: Tunnel, act: "start" | "stop" | "restart") => void;
  onOpenLogsClientTunnel: (tunnel: Tunnel) => void;
  onDeleteClientTunnel: (tunnel: Tunnel) => void;
  onSwitchToInstallTab: () => void;
}) {
  const [adminForm, setAdminForm] = useState<AdminDraft | null>(null);
  const [adminSaving, setAdminSaving] = useState(false);
  const [adminError, setAdminError] = useState("");
  const [busyAdminId, setBusyAdminId] = useState<number | null>(null);

  const [dashboardModal, setDashboardModal] = useState<{
    admin: FrpAdminRecord;
    loading: boolean;
    data: FrpAdminDashboardResponse | null;
  } | null>(null);
  const [adminLogsModal, setAdminLogsModal] = useState<{
    admin: FrpAdminRecord;
    loading: boolean;
    text: string;
  } | null>(null);
  const [tomlPreviewModal, setTomlPreviewModal] = useState<{ title: string; content: string } | null>(null);

  const frpCloudProfiles = cloudProfiles.filter((p) => p.provider.toLowerCase() === "frp");

  const openAdminModal = (adm?: FrpAdminRecord, defaultRole: "local" | "remote" = "local") => {
    setAdminError("");
    if (adm) {
      setAdminForm({
        editingId: adm.id,
        name: adm.name,
        role: adm.role,
        connect_mode: adm.connect_mode === "auto_cloud" ? "auto_cloud" : "manual",
        cloud_connection_id: adm.cloud_connection_id ?? null,
        server_addr: adm.server_addr || "0.0.0.0",
        bind_port: String(adm.bind_port || 7000),
        vhost_http_port: String(adm.vhost_http_port || 0),
        vhost_https_port: String(adm.vhost_https_port || 0),
        subdomain_host: adm.subdomain_host || "",
        allow_ports: adm.allow_ports || "",
        auth_token: "",
        dashboard_url: adm.dashboard_url || "",
        dashboard_port: String(adm.dashboard_port || 7500),
        dashboard_user: adm.dashboard_user || "admin",
        dashboard_password: "",
        execution_mode: adm.execution_mode === "docker" ? "docker" : "native",
        custom_toml: adm.custom_toml || "",
      });
    } else {
      const firstCloud = frpCloudProfiles.find((p) => p.status === "connected") || frpCloudProfiles[0] || null;
      const draft = emptyAdminDraft(defaultRole);
      if (defaultRole === "remote" && !isTestMode && firstCloud) {
        draft.connect_mode = "auto_cloud";
        draft.cloud_connection_id = firstCloud.id;
      }
      setAdminForm(draft);
    }
  };

  const handleSaveAdmin = async () => {
    if (!adminForm) return;
    if (!adminForm.name.trim()) {
      setAdminError("Enter a name for this FRP Admin / Server.");
      return;
    }
    const bPort = Number(adminForm.bind_port || 7000);
    if (!Number.isInteger(bPort) || bPort < 1 || bPort > 65535) {
      setAdminError("Bind port must be between 1 and 65535.");
      return;
    }

    if (isTestMode) {
      setTestAdmins?.((prev) => {
        if (adminForm.editingId !== undefined) {
          return prev.map((a) =>
            a.id === adminForm.editingId
              ? {
                  ...a,
                  name: adminForm.name.trim(),
                  role: adminForm.role,
                  connect_mode: adminForm.connect_mode,
                  server_addr: adminForm.server_addr.trim() || "0.0.0.0",
                  bind_port: bPort,
                  vhost_http_port: Number(adminForm.vhost_http_port || 0),
                  vhost_https_port: Number(adminForm.vhost_https_port || 0),
                  subdomain_host: adminForm.subdomain_host.trim(),
                  allow_ports: adminForm.allow_ports.trim(),
                  dashboard_url: adminForm.dashboard_url.trim(),
                  dashboard_port: Number(adminForm.dashboard_port || 7500),
                  execution_mode: adminForm.execution_mode,
                  custom_toml: adminForm.custom_toml,
                }
              : a
          );
        }
        const nextId = Math.max(0, ...prev.map((a) => a.id)) + 1;
        return [
          {
            ...sampleFrpAdmins[0]!,
            id: nextId,
            name: adminForm.name.trim(),
            role: adminForm.role,
            connect_mode: adminForm.connect_mode,
            server_addr: adminForm.server_addr.trim() || "0.0.0.0",
            bind_port: bPort,
            vhost_http_port: Number(adminForm.vhost_http_port || 0),
            vhost_https_port: Number(adminForm.vhost_https_port || 0),
            subdomain_host: adminForm.subdomain_host.trim(),
            allow_ports: adminForm.allow_ports.trim(),
            dashboard_url: adminForm.dashboard_url.trim(),
            dashboard_port: Number(adminForm.dashboard_port || 7500),
            execution_mode: adminForm.execution_mode,
            custom_toml: adminForm.custom_toml,
            status: "inactive",
            running: false,
          },
          ...prev,
        ];
      });
      setAdminForm(null);
      onRecord(adminForm.name.trim(), adminForm.editingId ? "FRP Admin updated" : "FRP Admin created");
      return;
    }

    setAdminSaving(true);
    setAdminError("");
    try {
      const payload: FrpAdminCreatePayload = {
        name: adminForm.name.trim(),
        role: adminForm.role,
        connect_mode: adminForm.connect_mode,
        cloud_connection_id: adminForm.connect_mode === "auto_cloud" ? adminForm.cloud_connection_id : null,
        server_addr: adminForm.server_addr.trim() || (adminForm.role === "local" ? "0.0.0.0" : ""),
        bind_port: bPort,
        vhost_http_port: Number(adminForm.vhost_http_port || 0),
        vhost_https_port: Number(adminForm.vhost_https_port || 0),
        subdomain_host: adminForm.subdomain_host.trim(),
        allow_ports: adminForm.allow_ports.trim(),
        ...(adminForm.auth_token.trim() ? { auth_token: adminForm.auth_token.trim() } : {}),
        dashboard_url: adminForm.dashboard_url.trim(),
        dashboard_port: Number(adminForm.dashboard_port || 7500),
        dashboard_user: adminForm.dashboard_user.trim() || "admin",
        ...(adminForm.dashboard_password.trim() ? { dashboard_password: adminForm.dashboard_password.trim() } : {}),
        execution_mode: adminForm.execution_mode,
        custom_toml: adminForm.custom_toml,
        start_now: true,
      };
      if (adminForm.editingId !== undefined) {
        await tunnelApi.updateFrpAdmin(adminForm.editingId, payload);
        onRecord(adminForm.name.trim(), "FRP Admin settings saved");
      } else {
        await tunnelApi.createFrpAdmin(payload);
        onRecord(adminForm.name.trim(), "FRP Admin created and started");
      }
      broadcastSync("tunnel", "frp_admin_saved");
      await onRefresh();
      setAdminForm(null);
    } catch (err: any) {
      setAdminError(err?.message || "Failed to save FRP Admin server");
    } finally {
      setAdminSaving(false);
    }
  };

  const runAdminAction = async (adm: FrpAdminRecord, act: "start" | "stop" | "restart") => {
    const confirmed = await confirmAction({
      title:
        act === "stop"
          ? `Stop FRP Admin Server "${adm.name}"?`
          : act === "restart"
          ? `Restart FRP Admin Server "${adm.name}"?`
          : `Start FRP Admin Server "${adm.name}"?`,
      description: `Confirm ${act === "stop" ? "stopping" : act === "restart" ? "restarting" : "starting"} FRP server "${adm.name}" on port :${adm.bind_port}.`,
      target: `${adm.name} (:${adm.bind_port})`,
      category: "FRP Server Control",
      impact:
        act === "stop"
          ? "All connected frpc client tunnels routed through this frps server will immediately disconnect."
          : act === "restart"
          ? "Connected FRP clients will temporarily drop and reconnect once frps reloads."
          : "The frps server will begin listening for client proxy connections.",
      tone: act === "stop" ? "danger" : act === "restart" ? "warning" : "info",
      confirmLabel: act === "stop" ? "Yes, Stop Server" : act === "restart" ? "Yes, Restart Server" : "Yes, Start Server",
    });
    if (!confirmed) return;
    if (isTestMode) {
      setTestAdmins?.((prev) =>
        prev.map((a) => (a.id === adm.id ? { ...a, running: act !== "stop", status: act === "stop" ? "inactive" : "active" } : a))
      );
      onRecord(adm.name, `FRP Admin ${act}`);
      return;
    }
    setBusyAdminId(adm.id);
    try {
      if (act === "stop") await tunnelApi.stopFrpAdmin(adm.id);
      else if (act === "start") await tunnelApi.startFrpAdmin(adm.id);
      else await tunnelApi.restartFrpAdmin(adm.id);
      broadcastSync("tunnel", `frp_admin_${act}`);
      await onRefresh();
      onRecord(adm.name, `FRP Admin ${act}ed`);
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${act} FRP Admin`);
      await onRefresh();
    } finally {
      setBusyAdminId(null);
    }
  };

  const openDashboard = async (adm: FrpAdminRecord) => {
    if (isTestMode) {
      setDashboardModal({
        admin: adm,
        loading: false,
        data: {
          admin: adm,
          reachable: adm.running,
          error: adm.running ? "" : "FRP server is offline in demo preview.",
          server_info: {
            version: "0.61.1",
            bindPort: adm.bind_port,
            vhostHTTPPort: adm.vhost_http_port,
            vhostHTTPSPort: adm.vhost_https_port,
            subdomainHost: adm.subdomain_host,
            clientCounts: clientTunnels.length,
            curConns: 2,
            totalTrafficIn: 142800,
            totalTrafficOut: 589200,
          },
          proxies: clientTunnels.map((t) => ({
            name: t.name || t.domain,
            proxy_type: t.frpProtocol || "tcp",
            status: t.running ? "online" : "offline",
            curConns: t.running ? 1 : 0,
            todayTrafficIn: 12400,
            todayTrafficOut: 48200,
          })),
          client_toml_template: adm.client_snippet,
        },
      });
      return;
    }
    setDashboardModal({ admin: adm, loading: true, data: null });
    try {
      const res = await tunnelApi.getFrpAdminDashboard(adm.id);
      setDashboardModal({ admin: adm, loading: false, data: res });
    } catch (err: any) {
      setDashboardModal({
        admin: adm,
        loading: false,
        data: {
          admin: adm,
          reachable: false,
          error: err?.message || "Failed to inspect FRP Admin dashboard",
          server_info: null,
          proxies: [],
          client_toml_template: adm.client_snippet,
        },
      });
    }
  };

  const openAdminLogs = async (adm: FrpAdminRecord) => {
    if (isTestMode) {
      setAdminLogsModal({ admin: adm, loading: false, text: `[sample] frps ${adm.name} listening on :${adm.bind_port}` });
      return;
    }
    setAdminLogsModal({ admin: adm, loading: true, text: "" });
    try {
      const res = await tunnelApi.getFrpAdminLogs(adm.id, 250);
      setAdminLogsModal({ admin: adm, loading: false, text: res.text || "(No frps logs recorded yet)" });
    } catch (err: any) {
      setAdminLogsModal({ admin: adm, loading: false, text: err?.message || "Failed to load frps logs" });
    }
  };

  return (
    <div className="space-y-8">
      {/* FRP Status & Dual-Role Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border bg-card/60 p-4">
        <div className="flex items-center gap-3">
          <SkillIcon name="frp" size={30} fallbackIcon={Server} />
          <div>
            <h2 className="font-display text-base font-semibold">FRP Manager · Admin (frps) &amp; Client (frpc)</h2>
            <p className="text-xs text-muted-foreground">
              Host local frps servers, inspect remote frps Admin Dashboards, and run frpc reverse proxy clients via Auto Cloud Connect or Manual config.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone={frpsInstalled ? "success" : "muted"}>
            frps Server: {frpsInstalled ? "Installed" : "Not installed"}
          </Pill>
          <Pill tone={frpcInstalled ? "success" : "muted"}>
            frpc Client: {frpcInstalled ? "Installed" : "Not installed"}
          </Pill>
          {(!frpsInstalled || !frpcInstalled) && (
            <Button size="sm" variant="outline" className="h-7 text-xs" onClick={onSwitchToInstallTab}>
              <Download className="size-3.5" />
              Install Binaries
            </Button>
          )}
        </div>
      </div>

      {/* SECTION 1: FRP ADMIN (frps) */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold">
              <Server className="size-4 text-cyan" />
              FRP Admin &amp; Servers (frps)
              <span className="text-xs font-normal text-muted-foreground">({frpAdmins.length})</span>
            </h3>
            <p className="text-xs text-muted-foreground">
              Run local frps server nodes or monitor external frps Admin APIs (supports Auto Cloud Connect &amp; Manual credentials).
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => openAdminModal(undefined, "remote")}>
              <PlugZap className="size-4" />
              Connect Remote frps Admin
            </Button>
            <Button size="sm" onClick={() => openAdminModal(undefined, "local")}>
              <Plus className="size-4" />
              Host Local frps Server
            </Button>
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-2">
          {frpAdmins.map((adm) => {
            const isBusy = busyAdminId === adm.id;
            const execDocker = adm.execution_mode === "docker" && dockerAvailable;
            const localMissing = adm.role === "local" && !frpsInstalled && !execDocker;
            return (
              <article
                key={adm.id}
                aria-label={`${adm.name} frp admin`}
                className="min-w-0 rounded-lg border border-border bg-card p-4 sm:p-5"
              >
                <div className="flex items-start gap-3">
                  <div className="grid size-10 shrink-0 place-items-center rounded-lg bg-cyan/10 text-cyan">
                    <Server className="size-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h4 className="break-all text-sm font-semibold">{adm.name}</h4>
                      <Pill tone={adm.role === "local" ? "primary" : "muted"}>
                        {adm.role === "local" ? "Admin · Local frps" : "Admin · Remote frps"}
                      </Pill>
                      <Pill tone={adm.connect_mode === "auto_cloud" ? "success" : "muted"}>
                        {adm.connect_mode === "auto_cloud"
                          ? `Auto · ${adm.cloud_connection_name || "Cloud Connect"}`
                          : "Manual"}
                      </Pill>
                    </div>
                    <p className="mt-1 font-mono text-xs text-muted-foreground">
                      Bind {adm.server_addr || "0.0.0.0"}:{adm.bind_port} · Dashboard :{adm.dashboard_port}
                      {adm.subdomain_host ? ` · *.${adm.subdomain_host}` : ""}
                    </p>
                  </div>
                  <Pill tone={adm.running ? "success" : adm.status === "error" ? "warning" : "muted"}>
                    {adm.running ? "Online" : adm.status === "error" ? "Error" : "Offline"}
                  </Pill>
                </div>

                <div className="my-4 grid grid-cols-3 gap-2 border-y border-border py-3 text-xs">
                  <div>
                    <span className="text-muted-foreground">HTTP / HTTPS vhost</span>
                    <p className="mt-0.5 font-mono">
                      :{adm.vhost_http_port || "-"} / :{adm.vhost_https_port || "-"}
                    </p>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Allowed Ports</span>
                    <p className="mt-0.5 truncate font-mono">{adm.allow_ports || "All ports"}</p>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Auth Token</span>
                    <p className="mt-0.5 font-mono">{adm.masked_auth_token || "Open (no token)"}</p>
                  </div>
                </div>

                {adm.last_error && (
                  <div className="mb-3 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                    <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
                    <span className="break-words">{adm.last_error}</span>
                  </div>
                )}

                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant={adm.running ? "outline" : "default"}
                    disabled={localMissing || isBusy}
                    onClick={() => runAdminAction(adm, adm.running ? "stop" : "start")}
                  >
                    {isBusy ? <Loader2 className="animate-spin" /> : adm.running ? <Square /> : <Play />}
                    {adm.running ? (adm.role === "remote" ? "Disconnect" : "Stop") : adm.role === "remote" ? "Connect" : "Start"}
                  </Button>
                  {adm.role === "local" && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!adm.running || localMissing || isBusy}
                      onClick={() => runAdminAction(adm, "restart")}
                    >
                      <RotateCw />
                      Restart
                    </Button>
                  )}
                  <Button size="sm" variant="outline" onClick={() => openDashboard(adm)}>
                    <LayoutDashboard />
                    Dashboard
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => onNewClientTunnel({ connectMode: "auto_cloud", frpAdminId: adm.id })}
                  >
                    <Plus />
                    Add Client
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => openAdminModal(adm)}>
                    <Settings2 />
                    Configure
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      setTomlPreviewModal({ title: `${adm.name} · frps.toml`, content: adm.generated_toml })
                    }
                  >
                    <FileCode2 />
                    frps.toml
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => openAdminLogs(adm)}>
                    <FileText />
                    Logs
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="ml-auto text-destructive"
                    title="Delete FRP Admin"
                    onClick={async () => {
                      const confirmed = await confirmAction({
                        title: `Delete FRP Admin Server "${adm.name}"?`,
                        description: `Confirm permanently deleting the FRP server profile "${adm.name}" (${adm.server_addr}:${adm.bind_port}).`,
                        target: `${adm.name} (${adm.server_addr}:${adm.bind_port})`,
                        category: "FRP Server Deletion",
                        impact: "If running locally, the frps process will be stopped and all client tunnels linked to this server will lose routing.",
                        tone: "danger",
                        confirmLabel: "Yes, Delete FRP Admin",
                      });
                      if (!confirmed) return;
                      if (isTestMode) {
                        setTestAdmins?.((prev) => prev.filter((item) => item.id !== adm.id));
                        onRecord(adm.name, "FRP Admin removed");
                        return;
                      }
                      await tunnelApi.deleteFrpAdmin(adm.id);
                      broadcastSync("tunnel", "frp_admin_deleted");
                      await onRefresh();
                      onRecord(adm.name, "FRP Admin removed");
                    }}
                  >
                    <Trash2 />
                  </Button>
                </div>
              </article>
            );
          })}
        </div>

        {frpAdmins.length === 0 && (
          <div className="rounded-lg border border-dashed border-border py-10 text-center text-sm text-muted-foreground">
            No FRP Admin servers configured yet. Host a local <span className="font-mono">frps</span> server or link a remote frps Admin dashboard above.
          </div>
        )}
      </section>

      {/* SECTION 2: FRP CLIENT (frpc) */}
      <section className="space-y-4 border-t border-border pt-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="flex items-center gap-2 text-base font-semibold">
              <KeyRound className="size-4 text-warning" />
              FRP Client Proxies (frpc)
              <span className="text-xs font-normal text-muted-foreground">({clientTunnels.length})</span>
            </h3>
            <p className="text-xs text-muted-foreground">
              Expose local TCP, UDP, HTTP, HTTPS, STCP, or XTCP ports using Auto Link to an Admin node / Cloud Connect or Manual server settings.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => onNewClientTunnel({ connectMode: "manual" })}>
              <KeyRound className="size-4" />
              New Client (Manual)
            </Button>
            <Button size="sm" onClick={() => onNewClientTunnel({ connectMode: "auto_cloud" })}>
              <PlugZap className="size-4" />
              New Client (Auto Cloud / Admin)
            </Button>
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-2">
          {clientTunnels.map((tunnel) => {
            const clientMissing = !frpcInstalled && !(tunnel.executionMode === "docker" && dockerAvailable);
            return (
              <article
                key={tunnel.id}
                aria-label={`${tunnel.domain} frp client`}
                className="min-w-0 rounded-lg border border-border bg-card p-4 sm:p-5"
              >
                <div className="flex items-start gap-3">
                  <div className="grid size-10 shrink-0 place-items-center rounded-lg bg-warning/10 text-warning">
                    <SkillIcon name="frpc" size={24} fallbackIcon={Activity} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h4 className="break-all text-sm font-semibold">{tunnel.name || tunnel.domain}</h4>
                      <Pill tone="primary">{(tunnel.frpProtocol || "tcp").toUpperCase()}</Pill>
                      <Pill tone={tunnel.connectMode === "auto_cloud" ? "success" : "muted"}>
                        {tunnel.connectMode === "auto_cloud"
                          ? `Auto · ${tunnel.frpAdminName || tunnel.cloudConnectionName || "Admin / Cloud"}`
                          : "Manual"}
                      </Pill>
                    </div>
                    <p className="mt-1 font-mono text-xs text-muted-foreground">
                      Server: {tunnel.frpServerAddr || "127.0.0.1"}:{tunnel.frpServerPort || "7000"}
                      {tunnel.frpRemotePort ? ` · remotePort ${tunnel.frpRemotePort}` : ""}
                    </p>
                  </div>
                  <Pill tone={tunnel.running ? "success" : tunnel.status === "error" ? "warning" : "muted"}>
                    {tunnel.running ? "Online" : tunnel.status === "error" ? "Error" : "Offline"}
                  </Pill>
                </div>

                <div className="my-4 flex items-center gap-3 border-y border-border py-3 text-xs">
                  <span className="font-mono">
                    {tunnel.host}:{tunnel.port}
                  </span>
                  <ArrowRight className="size-3.5 text-muted-foreground" />
                  <span className="flex-1 truncate font-mono text-success">{tunnel.remoteUrl || tunnel.domain}</span>
                  {tunnel.remoteUrl && (
                    <Button
                      size="icon"
                      variant="ghost"
                      className="h-6 w-6"
                      onClick={() => {
                        navigator.clipboard?.writeText(tunnel.remoteUrl || "");
                        toast.success("Copied FRP endpoint");
                      }}
                    >
                      <Copy className="size-3" />
                    </Button>
                  )}
                </div>

                {tunnel.lastError && (
                  <div className="mb-3 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                    <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
                    <span className="break-words">{tunnel.lastError}</span>
                  </div>
                )}

                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    variant={tunnel.running ? "outline" : "default"}
                    disabled={clientMissing}
                    onClick={() => onActionClientTunnel(tunnel, tunnel.running ? "stop" : "start")}
                  >
                    {tunnel.running ? <Square /> : <Play />}
                    {tunnel.running ? "Stop" : "Start"}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!tunnel.running || clientMissing}
                    onClick={() => onActionClientTunnel(tunnel, "restart")}
                  >
                    <RotateCw />
                    Restart
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => onEditClientTunnel(tunnel)}>
                    <Settings2 />
                    Configure
                  </Button>
                  {tunnel.generatedToml && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        setTomlPreviewModal({
                          title: `${tunnel.name || tunnel.domain} · frpc.toml`,
                          content: tunnel.generatedToml || "",
                        })
                      }
                    >
                      <FileCode2 />
                      frpc.toml
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => onOpenLogsClientTunnel(tunnel)}>
                    <FileText />
                    Logs
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="ml-auto text-destructive"
                    onClick={() => onDeleteClientTunnel(tunnel)}
                  >
                    <Trash2 />
                  </Button>
                </div>
              </article>
            );
          })}
        </div>

        {clientTunnels.length === 0 && (
          <div className="rounded-lg border border-dashed border-border py-10 text-center text-sm text-muted-foreground">
            No FRP client proxies configured yet. Click <span className="font-medium text-foreground">New Client</span> above to expose a local port through FRP.
          </div>
        )}
      </section>

      {/* FRP Admin Create / Configure Dialog */}
      <Dialog open={adminForm !== null} onOpenChange={(o) => { if (!o) setAdminForm(null); }}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{adminForm?.editingId ? "Configure FRP Admin (frps)" : "New FRP Admin / Server (frps)"}</DialogTitle>
            <DialogDescription>
              Run a local frps server daemon or connect to a remote frps Admin Dashboard via Cloud Connect or Manual credentials.
            </DialogDescription>
          </DialogHeader>

          {adminForm && (
            <Tabs defaultValue="general">
              <TabsList className="mb-4">
                <TabsTrigger value="general">Server &amp; Connection</TabsTrigger>
                <TabsTrigger value="toml">frps.toml Config</TabsTrigger>
              </TabsList>

              <TabsContent value="general" className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>Name</span>
                    <input
                      aria-label="FRP Admin name"
                      className={inputCls}
                      value={adminForm.name}
                      onChange={(e) => setAdminForm({ ...adminForm, name: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Manager Role</span>
                    <select
                      aria-label="FRP Admin role"
                      className={inputCls}
                      value={adminForm.role}
                      onChange={(e) =>
                        setAdminForm({
                          ...adminForm,
                          role: e.target.value === "remote" ? "remote" : "local",
                        })
                      }
                    >
                      <option value="local">Host Local Server (frps daemon)</option>
                      <option value="remote">Remote frps Admin Dashboard</option>
                    </select>
                  </label>
                </div>

                {adminForm.role === "remote" && (
                  <div className="grid gap-2 sm:grid-cols-2">
                    <button
                      type="button"
                      onClick={() => {
                        const first = frpCloudProfiles.find((p) => p.status === "connected") || frpCloudProfiles[0] || null;
                        setAdminForm({
                          ...adminForm,
                          connect_mode: "auto_cloud",
                          cloud_connection_id: adminForm.cloud_connection_id || first?.id || null,
                        });
                      }}
                      className={`rounded-md border p-2.5 text-left text-xs ${
                        adminForm.connect_mode === "auto_cloud"
                          ? "border-cyan bg-cyan/10 text-foreground"
                          : "border-border text-muted-foreground"
                      }`}
                    >
                      <div className="font-semibold text-foreground">Auto (API Cloud Connect)</div>
                      <div>Pull Admin URL &amp; Basic credentials from /cloud FRP profile</div>
                    </button>
                    <button
                      type="button"
                      onClick={() => setAdminForm({ ...adminForm, connect_mode: "manual" })}
                      className={`rounded-md border p-2.5 text-left text-xs ${
                        adminForm.connect_mode === "manual"
                          ? "border-cyan bg-cyan/10 text-foreground"
                          : "border-border text-muted-foreground"
                      }`}
                    >
                      <div className="font-semibold text-foreground">Manual Connect</div>
                      <div>Enter remote frps Dashboard URL, user &amp; password manually</div>
                    </button>
                  </div>
                )}

                {adminForm.role === "remote" && adminForm.connect_mode === "auto_cloud" && (
                  <label className="block space-y-1.5 text-sm">
                    <span>Cloud Connect FRP Profile</span>
                    <select
                      aria-label="FRP Cloud profile"
                      className={inputCls}
                      value={adminForm.cloud_connection_id ?? ""}
                      onChange={(e) =>
                        setAdminForm({
                          ...adminForm,
                          cloud_connection_id: e.target.value ? Number(e.target.value) : null,
                        })
                      }
                    >
                      <option value="">Select FRP Admin API profile from /cloud...</option>
                      {frpCloudProfiles.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.base_url})
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                <div className="grid gap-3 sm:grid-cols-3">
                  <label className="block space-y-1.5 text-sm">
                    <span>{adminForm.role === "local" ? "Public / Bind Addr" : "Remote Server Addr"}</span>
                    <input
                      aria-label="FRP Server address"
                      className={inputCls}
                      placeholder={adminForm.role === "local" ? "0.0.0.0" : "frp.example.com"}
                      value={adminForm.server_addr}
                      onChange={(e) => setAdminForm({ ...adminForm, server_addr: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Bind Port (bindPort)</span>
                    <input
                      aria-label="FRP Bind port"
                      type="number"
                      className={inputCls}
                      value={adminForm.bind_port}
                      onChange={(e) => setAdminForm({ ...adminForm, bind_port: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Execution</span>
                    <select
                      className={inputCls}
                      value={adminForm.execution_mode}
                      disabled={adminForm.role === "remote"}
                      onChange={(e) =>
                        setAdminForm({ ...adminForm, execution_mode: e.target.value === "docker" ? "docker" : "native" })
                      }
                    >
                      <option value="native">Native frps</option>
                      <option value="docker" disabled={!dockerAvailable && !isTestMode}>
                        Docker frps
                      </option>
                    </select>
                  </label>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <label className="block space-y-1.5 text-sm">
                    <span>vhost HTTP Port</span>
                    <input
                      type="number"
                      className={inputCls}
                      value={adminForm.vhost_http_port}
                      onChange={(e) => setAdminForm({ ...adminForm, vhost_http_port: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>vhost HTTPS Port</span>
                    <input
                      type="number"
                      className={inputCls}
                      value={adminForm.vhost_https_port}
                      onChange={(e) => setAdminForm({ ...adminForm, vhost_https_port: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Subdomain Host</span>
                    <input
                      className={inputCls}
                      placeholder="tunnel.example.com"
                      value={adminForm.subdomain_host}
                      onChange={(e) => setAdminForm({ ...adminForm, subdomain_host: e.target.value })}
                    />
                  </label>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>Client Auth Token (auth.token)</span>
                    <input
                      type="password"
                      className={`${inputCls} font-mono`}
                      placeholder={adminForm.editingId ? "Leave blank to keep existing" : "Shared secret for frpc clients"}
                      value={adminForm.auth_token}
                      onChange={(e) => setAdminForm({ ...adminForm, auth_token: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Allowed Remote Ports</span>
                    <input
                      className={inputCls}
                      placeholder="2000-3000,6000-6100"
                      value={adminForm.allow_ports}
                      onChange={(e) => setAdminForm({ ...adminForm, allow_ports: e.target.value })}
                    />
                  </label>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  {adminForm.role === "remote" ? (
                    <label className="block space-y-1.5 text-sm sm:col-span-1">
                      <span>Admin Dashboard URL</span>
                      <input
                        className={inputCls}
                        placeholder="http://1.2.3.4:7500"
                        value={adminForm.dashboard_url}
                        onChange={(e) => setAdminForm({ ...adminForm, dashboard_url: e.target.value })}
                      />
                    </label>
                  ) : (
                    <label className="block space-y-1.5 text-sm">
                      <span>Admin Web Port</span>
                      <input
                        type="number"
                        className={inputCls}
                        value={adminForm.dashboard_port}
                        onChange={(e) => setAdminForm({ ...adminForm, dashboard_port: e.target.value })}
                      />
                    </label>
                  )}
                  <label className="block space-y-1.5 text-sm">
                    <span>Admin Username</span>
                    <input
                      className={inputCls}
                      value={adminForm.dashboard_user}
                      onChange={(e) => setAdminForm({ ...adminForm, dashboard_user: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Admin Password</span>
                    <input
                      type="password"
                      className={inputCls}
                      placeholder={adminForm.editingId ? "Leave blank to keep" : "admin"}
                      value={adminForm.dashboard_password}
                      onChange={(e) => setAdminForm({ ...adminForm, dashboard_password: e.target.value })}
                    />
                  </label>
                </div>
              </TabsContent>

              <TabsContent value="toml" className="space-y-3">
                <p className="text-xs text-muted-foreground">
                  Optional custom <span className="font-mono">frps.toml</span> override. Leave blank to auto-generate from fields above.
                </p>
                <textarea
                  rows={12}
                  spellCheck={false}
                  className={`${inputCls} h-auto font-mono text-xs leading-6`}
                  placeholder={'bindAddr = "0.0.0.0"\nbindPort = 7000\nwebServer.port = 7500'}
                  value={adminForm.custom_toml}
                  onChange={(e) => setAdminForm({ ...adminForm, custom_toml: e.target.value })}
                />
              </TabsContent>

              {adminError && (
                <p role="alert" className="mt-4 text-sm text-destructive">
                  {adminError}
                </p>
              )}

              <div className="mt-6 flex justify-end gap-2 border-t border-border pt-4">
                <Button variant="outline" onClick={() => setAdminForm(null)}>
                  Cancel
                </Button>
                <Button disabled={adminSaving} onClick={handleSaveAdmin}>
                  {adminSaving && <Loader2 className="size-4 animate-spin" />}
                  {adminForm.editingId ? "Save Admin Config" : adminForm.role === "local" ? "Create & Start frps" : "Connect Remote Admin"}
                </Button>
              </div>
            </Tabs>
          )}
        </DialogContent>
      </Dialog>

      {/* Live FRP Server Dashboard Inspector Modal */}
      <Dialog open={dashboardModal !== null} onOpenChange={(o) => { if (!o) setDashboardModal(null); }}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle>{dashboardModal?.admin.name} · Admin Dashboard</DialogTitle>
            <DialogDescription>
              Real-time frps Server Info, Registered Client Proxies &amp; Quick frpc Config Snippet
            </DialogDescription>
          </DialogHeader>

          {dashboardModal?.loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
              Querying frps Admin API...
            </div>
          ) : dashboardModal?.data ? (
            <div className="space-y-5">
              {dashboardModal.data.error && (
                <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
                  <AlertCircle className="mt-0.5 size-4 shrink-0" />
                  <span>{dashboardModal.data.error}</span>
                </div>
              )}

              {dashboardModal.data.server_info && (
                <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-secondary/30 p-3.5 text-xs sm:grid-cols-4">
                  <div>
                    <span className="text-muted-foreground">Version / Bind</span>
                    <p className="mt-1 font-mono font-semibold">
                      v{dashboardModal.data.server_info.version || "?"} · :{dashboardModal.data.server_info.bindPort || dashboardModal.admin.bind_port}
                    </p>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Clients / Conns</span>
                    <p className="mt-1 font-mono font-semibold">
                      {dashboardModal.data.server_info.clientCounts ?? 0} clients · {dashboardModal.data.server_info.curConns ?? 0} conns
                    </p>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Traffic In</span>
                    <p className="mt-1 font-mono font-semibold text-cyan">
                      {formatBytes(dashboardModal.data.server_info.totalTrafficIn)}
                    </p>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Traffic Out</span>
                    <p className="mt-1 font-mono font-semibold text-success">
                      {formatBytes(dashboardModal.data.server_info.totalTrafficOut)}
                    </p>
                  </div>
                </div>
              )}

              <div>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold">
                    Registered Proxies ({dashboardModal.data.proxies.length})
                  </h4>
                  {!isTestMode && (
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 text-xs"
                        onClick={async () => {
                          const r = await tunnelApi.clearFrpOfflineProxies(dashboardModal.admin.id);
                          toast(r.message);
                          openDashboard(dashboardModal.admin);
                        }}
                      >
                        Clear Offline
                      </Button>
                      <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => openDashboard(dashboardModal.admin)}>
                        <RefreshCw className="size-3.5" />
                        Refresh
                      </Button>
                    </div>
                  )}
                </div>
                {dashboardModal.data.proxies.length > 0 ? (
                  <div className="divide-y divide-border rounded-lg border border-border">
                    {dashboardModal.data.proxies.map((pr) => (
                      <div key={`${pr.proxy_type}-${pr.name}`} className="flex flex-wrap items-center justify-between gap-2 p-3 text-xs">
                        <div>
                          <div className="flex items-center gap-2 font-medium">
                            <span>{pr.name}</span>
                            <Pill tone="primary">{pr.proxy_type.toUpperCase()}</Pill>
                            <Pill tone={pr.status === "online" ? "success" : "muted"}>{pr.status}</Pill>
                          </div>
                        </div>
                        <div className="font-mono text-muted-foreground">
                          conns {pr.curConns ?? 0} · in {formatBytes(pr.todayTrafficIn)} · out {formatBytes(pr.todayTrafficOut)}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="rounded-lg border border-dashed border-border py-6 text-center text-xs text-muted-foreground">
                    No client proxies registered on this frps server yet.
                  </p>
                )}
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-semibold">Quick Client Connection Snippet (frpc.toml)</span>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-7 text-xs"
                    onClick={() => {
                      navigator.clipboard?.writeText(dashboardModal.data?.client_toml_template || "");
                      toast.success("Copied frpc.toml snippet");
                    }}
                  >
                    <Copy className="size-3.5" />
                    Copy
                  </Button>
                </div>
                <pre className="overflow-auto rounded-lg border border-border bg-secondary p-3 font-mono text-xs leading-5">
                  {dashboardModal.data.client_toml_template}
                </pre>
              </div>
            </div>
          ) : null}
        </DialogContent>
      </Dialog>

      {/* FRP Admin Logs Modal */}
      <Dialog open={adminLogsModal !== null} onOpenChange={(o) => { if (!o) setAdminLogsModal(null); }}>
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{adminLogsModal?.admin.name} · frps Logs</DialogTitle>
            <DialogDescription>FRP Server process &amp; dashboard connection output.</DialogDescription>
          </DialogHeader>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-6">
            {adminLogsModal?.loading ? "Loading frps logs..." : adminLogsModal?.text}
          </pre>
        </DialogContent>
      </Dialog>

      {/* TOML Viewer Modal */}
      <Dialog open={tomlPreviewModal !== null} onOpenChange={(o) => { if (!o) setTomlPreviewModal(null); }}>
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{tomlPreviewModal?.title}</DialogTitle>
            <DialogDescription>Generated FRP TOML configuration.</DialogDescription>
          </DialogHeader>
          <pre className="max-h-96 overflow-auto rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-6">
            {tomlPreviewModal?.content}
          </pre>
          <div className="flex justify-end">
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                navigator.clipboard?.writeText(tomlPreviewModal?.content || "");
                toast.success("Copied TOML configuration");
              }}
            >
              <Copy className="size-3.5" />
              Copy TOML
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
