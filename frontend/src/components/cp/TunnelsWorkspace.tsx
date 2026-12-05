import { useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  Cloud,
  Copy,
  Download,
  FileText,
  Globe,
  KeyRound,
  Loader2,
  Lock,
  Network,
  Play,
  PlugZap,
  Plus,
  RefreshCw,
  RotateCw,
  Search,
  Server,
  Settings2,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AppVersionActions } from "./AppVersionActions";
import { FrpManagerPanel, sampleFrpAdmins } from "./FrpManagerPanel";
import { SkillIcon } from "./SkillIcon";
import { PageHeader, Pill, inputCls } from "./ui";
import { confirmAction, isConfirmDialogMounted } from "./ConfirmActionDialog";
import {
  buildFrpcTomlPreview,
  initialTunnels,
  tunnelDefaults,
  validateTunnel,
  type ConnectMode,
  type ExecutionMode,
  type FrpProtocol,
  type Provider,
  type Tunnel,
  type TunnelDraft,
} from "./tunnel-data";
import { tunnelApi } from "@/api/tunnel.api";
import type {
  FrpAdminRecord,
  TunnelClientInfo,
  TunnelCloudProfile,
  TunnelCloudResourcesResponse,
  TunnelRecord,
  TunnelTargetOption,
} from "@/types/tunnel.types";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";

const isTestMode = import.meta.env.MODE === "test";
const providers: Provider[] = ["Cloudflare", "Ngrok", "FRP"];

type InstallClientKey = "Cloudflare" | "Ngrok" | "frps" | "frpc";
const installEntries: Array<{
  key: InstallClientKey;
  apiKey: "cloudflare" | "ngrok" | "frps" | "frpc";
  title: string;
  binary: string;
  icon: string;
  roleLabel: string;
  desc: string;
  versions: string[];
  onConfigureProvider: Provider;
  preferredRole?: "admin" | "client";
}> = [
  {
    key: "Cloudflare",
    apiKey: "cloudflare",
    title: "Cloudflare",
    binary: "cloudflared",
    icon: "cloudflared",
    roleLabel: "Zero Trust Tunnel",
    desc: "Supports Auto Cloud Connect (Named Tunnel + DNS CNAME) and Manual Token / Quick Tunnel.",
    versions: ["latest", "2024.10.0", "2024.9.1"],
    onConfigureProvider: "Cloudflare",
  },
  {
    key: "Ngrok",
    apiKey: "ngrok",
    title: "Ngrok",
    binary: "ngrok",
    icon: "ngrok",
    roleLabel: "Edge Ingress",
    desc: "Supports Auto Cloud Connect (Ngrok REST API + Reserved Domains) and Manual Authtoken / Quick HTTP.",
    versions: ["latest", "3.16.0", "3.15.0"],
    onConfigureProvider: "Ngrok",
  },
  {
    key: "frps",
    apiKey: "frps",
    title: "FRP Server (Admin)",
    binary: "frps",
    icon: "frps",
    roleLabel: "Server & Admin Dashboard",
    desc: "Host your own Fast Reverse Proxy server with built-in HTTP Admin Dashboard on port 7500.",
    versions: ["latest", "0.61.1", "0.60.0"],
    onConfigureProvider: "FRP",
    preferredRole: "admin",
  },
  {
    key: "frpc",
    apiKey: "frpc",
    title: "FRP Client",
    binary: "frpc",
    icon: "frpc",
    roleLabel: "Client Proxy Agent",
    desc: "Expose local TCP, UDP, HTTP, HTTPS, STCP, or XTCP ports to any FRP Server (Auto or Manual).",
    versions: ["latest", "0.61.1", "0.60.0"],
    onConfigureProvider: "FRP",
    preferredRole: "client",
  },
];

function displayDomain(record: TunnelRecord): string {
  if (record.custom_domain) return record.custom_domain;
  if (record.tunnel_type.toLowerCase() === "frp") {
    return record.remote_url || record.name;
  }
  if (record.remote_url) {
    return record.remote_url.replace(/^https?:\/\//i, "").replace(/\/.*$/, "");
  }
  return record.name;
}

function providerFromType(t: string): Provider {
  const low = (t || "cloudflare").toLowerCase();
  if (low === "ngrok") return "Ngrok";
  if (low === "frp") return "FRP";
  return "Cloudflare";
}

function apiTypeFromProvider(p: Provider): "cloudflare" | "ngrok" | "frp" {
  if (p === "Ngrok") return "ngrok";
  if (p === "FRP") return "frp";
  return "cloudflare";
}

function mapApiTunnel(t: TunnelRecord, idx: number): Tunnel {
  const running = t.running !== undefined ? Boolean(t.running) : t.status === "running" || t.status === "active";
  return {
    id: Number(t.id) || idx + 1,
    name: t.name,
    domain: displayDomain(t),
    remoteUrl: t.remote_url || "",
    host: t.local_host || "127.0.0.1",
    port: String(t.local_port || 8000),
    provider: providerFromType(t.tunnel_type),
    running,
    status: t.status,
    protocol: (t.protocol || "HTTP").toUpperCase() === "HTTPS" ? "HTTPS" : "HTTP",
    https: t.https_enabled !== undefined ? Boolean(t.https_enabled) : true,
    websocket: t.websocket !== undefined ? Boolean(t.websocket) : true,
    auto: t.auto_start !== undefined ? Boolean(t.auto_start) : true,
    timeout: String(t.timeout || 30),
    connectMode: t.connect_mode === "auto_cloud" ? "auto_cloud" : "manual",
    manualMode: t.manual_mode === "token" ? "token" : "quick",
    cloudConnectionId: t.cloud_connection_id ?? null,
    cloudConnectionName: t.cloud_connection_name ?? null,
    cloudAccountId: t.cloud_account_id || "",
    cloudZoneId: t.cloud_zone_id || "",
    cloudTunnelId: t.cloud_tunnel_id || "",
    authToken: "",
    hasAuthToken: Boolean(t.has_auth_token),
    maskedAuthToken: t.masked_auth_token || "",
    frpAdminId: t.frp_admin_id ?? null,
    frpAdminName: t.frp_admin_name ?? null,
    frpServerAddr: t.frp_server_addr || "",
    frpServerPort: String(t.frp_server_port || 7000),
    frpProtocol: (t.frp_protocol || "tcp") as FrpProtocol,
    frpRemotePort: t.frp_remote_port ? String(t.frp_remote_port) : "",
    frpSubdomain: t.frp_subdomain || "",
    frpSecretKey: "",
    frpUseEncryption: t.frp_use_encryption !== undefined ? Boolean(t.frp_use_encryption) : true,
    frpUseCompression: t.frp_use_compression !== undefined ? Boolean(t.frp_use_compression) : true,
    frpCustomToml: t.frp_custom_toml || "",
    generatedToml: t.generated_toml || "",
    executionMode: t.execution_mode === "docker" ? "docker" : "native",
    lastError: t.last_error || "",
  };
}

export function TunnelsWorkspace() {
  const [tunnels, setTunnels] = useState<Tunnel[]>(isTestMode ? initialTunnels : []);
  const [frpAdmins, setFrpAdmins] = useState<FrpAdminRecord[]>(isTestMode ? sampleFrpAdmins : []);
  const [installed, setInstalled] = useState<Record<InstallClientKey, boolean>>({
    Cloudflare: true,
    Ngrok: false,
    frps: false,
    frpc: false,
  });
  const [versions, setVersions] = useState<Record<InstallClientKey, string>>({
    Cloudflare: "2024.10.0",
    Ngrok: "3.16.0",
    frps: "0.61.1",
    frpc: "0.61.1",
  });
  const [clientDetails, setClientDetails] = useState<Record<InstallClientKey, TunnelClientInfo | null>>({
    Cloudflare: null,
    Ngrok: null,
    frps: null,
    frpc: null,
  });
  const [dockerAvailable, setDockerAvailable] = useState(false);
  const [cloudProfiles, setCloudProfiles] = useState<TunnelCloudProfile[]>([]);
  const [localTargets, setLocalTargets] = useState<TunnelTargetOption[]>([]);

  const [tab, setTab] = useState("configuration");
  const [query, setQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState("All providers");
  const [status, setStatus] = useState("All statuses");
  const [connectFilter, setConnectFilter] = useState<"All" | ConnectMode>("All");
  const [os, setOs] = useState("Linux");
  const [architecture, setArchitecture] = useState("x64");

  const [form, setForm] = useState<TunnelDraft>();
  const [editing, setEditing] = useState<number>();
  const [saving, setSaving] = useState(false);
  const [installingClient, setInstallingClient] = useState(false);
  const [busyTunnelId, setBusyTunnelId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [removing, setRemoving] = useState<Tunnel>();
  const [deleteCloudAlso, setDeleteCloudAlso] = useState(true);
  const [deleting, setDeleting] = useState(false);
  const [logsModal, setLogsModal] = useState<{ tunnel: Tunnel; text: string; loading: boolean } | null>(null);
  const [events, setEvents] = useState<Array<{ id: number; domain: string; message: string; time: string }>>(
    isTestMode ? [{ id: 0, domain: "Panel", message: "Sample tunnel inventory loaded", time: "Sample" }] : []
  );
  const [isLive, setIsLive] = useState(false);

  // Cloud Connect discovery + inline quick-connect state inside modal
  const [cloudResources, setCloudResources] = useState<TunnelCloudResourcesResponse | null>(null);
  const [loadingCloudRes, setLoadingCloudRes] = useState(false);
  const [cloudResError, setCloudResError] = useState("");
  const [showQuickCloud, setShowQuickCloud] = useState(false);
  const [quickCloudName, setQuickCloudName] = useState("");
  const [quickCloudBaseUrl, setQuickCloudBaseUrl] = useState("");
  const [quickCloudToken, setQuickCloudToken] = useState("");
  const [quickCloudAccountId, setQuickCloudAccountId] = useState("");
  const [quickCloudAuthtoken, setQuickCloudAuthtoken] = useState("");
  const [quickCloudFrpAddr, setQuickCloudFrpAddr] = useState("");
  const [quickCloudFrpBindPort, setQuickCloudFrpBindPort] = useState("7000");
  const [quickCloudFrpToken, setQuickCloudFrpToken] = useState("");
  const [quickCloudSaving, setQuickCloudSaving] = useState(false);

  const loadAll = async (silent = false) => {
    if (isTestMode) return;
    try {
      const [listRes, clientsRes, profilesRes, targetsRes, frpAdminsRes] = await Promise.allSettled([
        tunnelApi.list(),
        tunnelApi.getClients(),
        tunnelApi.getCloudProfiles(),
        tunnelApi.getTargets(),
        tunnelApi.listFrpAdmins(),
      ]);

      if (listRes.status === "fulfilled" && Array.isArray(listRes.value)) {
        setIsLive(true);
        setTunnels(listRes.value.map(mapApiTunnel));
      } else if (!silent) {
        setIsLive(false);
      }

      if (clientsRes.status === "fulfilled" && clientsRes.value?.clients) {
        const c = clientsRes.value.clients;
        setInstalled({
          Cloudflare: Boolean(c.cloudflare?.installed),
          Ngrok: Boolean(c.ngrok?.installed),
          frps: Boolean(c.frps?.installed),
          frpc: Boolean(c.frpc?.installed),
        });
        setVersions({
          Cloudflare: c.cloudflare?.version || (c.cloudflare?.installed ? "installed" : "not installed"),
          Ngrok: c.ngrok?.version || (c.ngrok?.installed ? "installed" : "not installed"),
          frps: c.frps?.version || (c.frps?.installed ? "installed" : "not installed"),
          frpc: c.frpc?.version || (c.frpc?.installed ? "installed" : "not installed"),
        });
        setClientDetails({
          Cloudflare: c.cloudflare || null,
          Ngrok: c.ngrok || null,
          frps: c.frps || null,
          frpc: c.frpc || null,
        });
        setDockerAvailable(Boolean(clientsRes.value.docker_available));
        const osKey = clientsRes.value.os_type;
        if (osKey === "darwin") setOs("macOS");
        else if (osKey === "windows") setOs("Windows");
        else if (osKey === "linux") setOs("Linux");
      }

      if (profilesRes.status === "fulfilled" && Array.isArray(profilesRes.value?.profiles)) {
        setCloudProfiles(profilesRes.value.profiles);
      }

      if (targetsRes.status === "fulfilled" && Array.isArray(targetsRes.value?.targets)) {
        setLocalTargets(targetsRes.value.targets);
      }

      if (frpAdminsRes.status === "fulfilled" && Array.isArray(frpAdminsRes.value?.admins)) {
        setFrpAdmins(frpAdminsRes.value.admins);
      }
    } catch {
      if (!silent) setIsLive(false);
    }
  };

  useEffect(() => {
    loadAll(false);
  }, []);

  useCrossPanelSync(() => {
    loadAll(true);
  });

  function record(domain: string, message: string) {
    setEvents((current) => [{ id: (current[0]?.id ?? 0) + 1, domain, message, time: new Date().toLocaleTimeString() }, ...current]);
    toast(message);
  }

  const matchingCloudProfiles = (provider: Provider) => {
    const targetProv = apiTypeFromProvider(provider);
    return cloudProfiles.filter((p) => p.provider.toLowerCase() === targetProv);
  };

  const discoverResourcesFor = async (connId: number, accountId = "") => {
    if (isTestMode || !connId) return;
    setLoadingCloudRes(true);
    setCloudResError("");
    try {
      const res = await tunnelApi.getCloudResources(connId, accountId);
      setCloudResources(res);
      if (res.provider === "cloudflare") {
        setForm((cur) => {
          if (!cur) return cur;
          const nextAccountId = cur.cloudAccountId || res.selected_account_id || res.accounts?.[0]?.id || "";
          const nextZoneId = cur.cloudZoneId || res.zones?.[0]?.id || "";
          const nextTunnelId = cur.cloudTunnelId || res.recommended_tunnel_id || "";
          return {
            ...cur,
            cloudAccountId: nextAccountId,
            cloudZoneId: nextZoneId,
            cloudTunnelId: nextTunnelId,
          };
        });
      } else if (res.provider === "frp") {
        setForm((cur) => {
          if (!cur) return cur;
          return {
            ...cur,
            frpServerAddr: res.server_addr || cur.frpServerAddr || "127.0.0.1",
            frpServerPort: res.bind_port ? String(res.bind_port) : cur.frpServerPort,
          };
        });
      }
    } catch (err: any) {
      setCloudResources(null);
      setCloudResError(err?.message || "Failed to load Cloud API resources");
    } finally {
      setLoadingCloudRes(false);
    }
  };

  function openForm(
    tunnel?: Tunnel,
    provider: Provider = "Cloudflare",
    preferredConnectMode?: ConnectMode,
    presetFrpAdminId?: number | null
  ) {
    setEditing(tunnel?.id);
    setCloudResources(null);
    setCloudResError("");
    setShowQuickCloud(false);
    setQuickCloudName("");
    setQuickCloudBaseUrl("");
    setQuickCloudToken("");
    setQuickCloudAccountId("");
    setQuickCloudAuthtoken("");
    setQuickCloudFrpAddr("");
    setQuickCloudFrpBindPort("7000");
    setQuickCloudFrpToken("");

    if (tunnel) {
      setForm({ ...tunnel, authToken: "" });
      if (!isTestMode && tunnel.connectMode === "auto_cloud" && tunnel.cloudConnectionId) {
        discoverResourcesFor(tunnel.cloudConnectionId, tunnel.cloudAccountId || "");
      }
    } else {
      const matching = matchingCloudProfiles(provider);
      const preferredConn = matching.find((p) => p.status === "connected") || matching[0] || null;
      const savedAcctId = preferredConn?.meta?.["account_id"] ? String(preferredConn.meta["account_id"]) : "";
      const firstFrpAdmin =
        presetFrpAdminId ?? (provider === "FRP" ? frpAdmins[0]?.id ?? null : null);
      const initialConnect: ConnectMode =
        preferredConnectMode ??
        (!isTestMode && (preferredConn || (provider === "FRP" && firstFrpAdmin)) ? "auto_cloud" : "manual");
      const matchedAdm = firstFrpAdmin ? frpAdmins.find((a) => a.id === firstFrpAdmin) : undefined;
      setForm({
        ...tunnelDefaults,
        provider,
        connectMode: initialConnect,
        cloudConnectionId: initialConnect === "auto_cloud" ? (preferredConn?.id ?? null) : null,
        cloudAccountId: initialConnect === "auto_cloud" ? savedAcctId : "",
        frpAdminId: provider === "FRP" && initialConnect === "auto_cloud" ? firstFrpAdmin : null,
        frpServerAddr:
          matchedAdm && matchedAdm.server_addr !== "0.0.0.0"
            ? matchedAdm.server_addr
            : "127.0.0.1",
        frpServerPort: matchedAdm ? String(matchedAdm.bind_port || 7000) : "7000",
      });
      if (!isTestMode && initialConnect === "auto_cloud" && preferredConn?.id && !firstFrpAdmin) {
        discoverResourcesFor(preferredConn.id, savedAcctId);
      }
    }
    setError("");
  }

  async function handleQuickConnectCloud() {
    if (!form) return;
    const prov = apiTypeFromProvider(form.provider);
    if (!quickCloudToken.trim() && prov !== "frp") {
      setCloudResError(`Enter your ${form.provider} API Token first.`);
      return;
    }
    setQuickCloudSaving(true);
    setCloudResError("");
    try {
      const acctInput = quickCloudAccountId.trim();
      const res = await tunnelApi.quickConnectCloud({
        name:
          quickCloudName.trim() ||
          (prov === "cloudflare"
            ? "Cloudflare API v4"
            : prov === "ngrok"
            ? "Ngrok API"
            : "FRP Server Admin API (frps)"),
        provider: prov,
        api_token: quickCloudToken.trim(),
        ...(prov === "cloudflare" && acctInput ? { account_id: acctInput } : {}),
        ...(quickCloudBaseUrl.trim() ? { base_url: quickCloudBaseUrl.trim() } : {}),
        ...(quickCloudAuthtoken.trim() ? { authtoken: quickCloudAuthtoken.trim() } : {}),
        ...(prov === "frp" && quickCloudFrpAddr.trim() ? { frp_server_addr: quickCloudFrpAddr.trim() } : {}),
        ...(prov === "frp" && quickCloudFrpBindPort ? { frp_bind_port: Number(quickCloudFrpBindPort) } : {}),
        ...(prov === "frp" && quickCloudFrpToken.trim() ? { frp_token: quickCloudFrpToken.trim() } : {}),
      });
      await loadAll(true);
      broadcastSync("cloud", "quick_connect");
      if (res.connection?.id) {
        const nextAcct = acctInput || (res.connection.meta?.["account_id"] ? String(res.connection.meta["account_id"]) : "");
        setForm((cur) =>
          cur
            ? {
                ...cur,
                connectMode: "auto_cloud",
                cloudConnectionId: res.connection!.id,
                frpAdminId: null,
                cloudAccountId: nextAcct || cur.cloudAccountId || "",
              }
            : cur
        );
        if (res.success) {
          toast.success(`${res.connection.name} verified and linked!`);
          setShowQuickCloud(false);
          setQuickCloudToken("");
          setQuickCloudAccountId("");
          setQuickCloudAuthtoken("");
          await discoverResourcesFor(res.connection.id, nextAcct);
        } else {
          setCloudResError(res.error || "API profile saved, but verification failed. Check credentials/URL.");
        }
      }
    } catch (err: any) {
      setCloudResError(err?.message || "Failed to connect Cloud API profile");
    } finally {
      setQuickCloudSaving(false);
    }
  }

  async function action(tunnel: Tunnel, act: "start" | "stop" | "restart") {
    const targetName = tunnel.domain || tunnel.name || `Tunnel #${tunnel.id}`;
    if (!isTestMode || isConfirmDialogMounted()) {
      const confirmed = await confirmAction({
        title:
          act === "stop"
            ? `Stop Tunnel "${targetName}"?`
            : act === "restart"
            ? `Restart Tunnel "${targetName}"?`
            : `Start Public Tunnel "${targetName}"?`,
        description:
          act === "stop"
            ? `Confirm terminating the active ${tunnel.provider} tunnel for "${targetName}".`
            : act === "restart"
            ? `Confirm restarting the ${tunnel.provider} tunnel routing "${targetName}" -> ${tunnel.host}:${tunnel.port}.`
            : `Confirm starting the ${tunnel.provider} tunnel to expose ${tunnel.host}:${tunnel.port} via "${targetName}".`,
        target: `${targetName} -> ${tunnel.host}:${tunnel.port}`,
        category: "Network Tunnel Control",
        impact:
          act === "stop"
            ? "Public access through this tunnel endpoint will immediately disconnect until restarted."
            : act === "restart"
            ? "Active external HTTP/WebSocket/TCP sessions passing through this tunnel will briefly drop."
            : "Security notice: Your local service on this port will be reachable through the tunnel endpoint.",
        tone: act === "stop" ? "danger" : "warning",
        confirmLabel: act === "stop" ? "Yes, Stop Tunnel" : act === "restart" ? "Yes, Restart Tunnel" : "Yes, Start Tunnel",
      });
      if (!confirmed) return;
    }
    if (isTestMode) {
      setTunnels((current) => current.map((item) => (item.id === tunnel.id ? { ...item, running: act !== "stop" } : item)));
      record(tunnel.domain, `${act === "stop" ? "Stopped" : act === "start" ? "Started" : "Restarted"} tunnel`);
      return;
    }
    setBusyTunnelId(tunnel.id);
    try {
      const idStr = String(tunnel.id);
      if (act === "stop") {
        await tunnelApi.stop(idStr);
        record(tunnel.domain, "Tunnel stopped");
      } else if (act === "start") {
        await tunnelApi.start(idStr);
        record(tunnel.domain, "Tunnel started");
      } else {
        await tunnelApi.restart(idStr);
        record(tunnel.domain, "Tunnel restarted");
      }
      broadcastSync("tunnel", act);
      await loadAll(true);
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${act} tunnel`);
      await loadAll(true);
    } finally {
      setBusyTunnelId(null);
    }
  }

  async function openLogs(tunnel: Tunnel) {
    if (isTestMode) {
      setLogsModal({
        tunnel,
        loading: false,
        text: `Provider: ${tunnel.provider}\nStatus: ${tunnel.running ? "online" : "offline"}\n${events
          .filter((event) => event.domain === tunnel.domain)
          .map((event) => `[${event.time}] ${event.message}`)
          .reverse()
          .join("\n")}`,
      });
      return;
    }
    setLogsModal({ tunnel, text: "", loading: true });
    try {
      const res = await tunnelApi.getLogs(String(tunnel.id), 250);
      setLogsModal({ tunnel, text: res.text || "(No process logs recorded yet)", loading: false });
    } catch (err: any) {
      setLogsModal({ tunnel, text: err?.message || "Failed to load tunnel logs", loading: false });
    }
  }

  const isClientInstalled = (provider: Provider): boolean => {
    if (provider === "FRP") return installed.frpc;
    return installed[provider];
  };

  const clientBinaryName = (provider: Provider): "cloudflared" | "ngrok" | "frpc" => {
    if (provider === "FRP") return "frpc";
    if (provider === "Ngrok") return "ngrok";
    return "cloudflared";
  };

  async function handleInlineInstallClient(provider: Provider) {
    const apiKey = provider === "FRP" ? "frpc" : provider === "Ngrok" ? "ngrok" : "cloudflare";
    setInstallingClient(true);
    setError("");
    try {
      const res = await tunnelApi.installClient(apiKey);
      await loadAll(true);
      if (res.success) {
        toast.success(res.message || `${clientBinaryName(provider)} installed successfully`);
      } else {
        setError(res.message || `Failed to install ${clientBinaryName(provider)}`);
      }
    } catch (err: any) {
      setError(err?.message || `Failed to install ${clientBinaryName(provider)}`);
    } finally {
      setInstallingClient(false);
    }
  }

  async function submitTunnelForm(startNow: boolean) {
    if (!form) return;
    const issue = validateTunnel(form, tunnels, editing);
    if (issue) {
      setError(issue);
      return;
    }
    if (
      !isTestMode &&
      form.connectMode === "auto_cloud" &&
      !form.cloudConnectionId &&
      !(form.provider === "FRP" && form.frpAdminId)
    ) {
      setError(
        form.provider === "FRP"
          ? "Select an FRP Admin server or a Cloud Connect FRP profile."
          : `Select or Quick Connect a ${form.provider} API profile from Cloud Connect.`
      );
      return;
    }

    const cleanDomain = form.domain.trim().toLowerCase();
    const cleanHost = form.host.trim();
    const values = { ...form, domain: cleanDomain, host: cleanHost };

    if (!isTestMode) {
      setSaving(true);
      setError("");
      try {
        if (editing === undefined) {
          const tunnelName =
            values.name?.trim() ||
            cleanDomain ||
            `${apiTypeFromProvider(values.provider)}-${values.port}`;
          const created = await tunnelApi.create({
            name: tunnelName,
            tunnel_type: apiTypeFromProvider(values.provider),
            local_port: Number(values.port),
            local_host: cleanHost,
            protocol: values.protocol,
            connect_mode: values.connectMode || "manual",
            manual_mode: values.manualMode || "quick",
            cloud_connection_id: values.cloudConnectionId ?? null,
            cloud_account_id: values.cloudAccountId || "",
            cloud_zone_id: values.cloudZoneId || "",
            cloud_tunnel_id: values.cloudTunnelId || "",
            custom_domain: cleanDomain,
            ...(values.authToken?.trim() ? { auth_token: values.authToken.trim() } : {}),
            ...(values.provider === "FRP"
              ? {
                  frp_admin_id: values.frpAdminId ?? null,
                  frp_server_addr: values.frpServerAddr || "127.0.0.1",
                  frp_server_port: Number(values.frpServerPort || 7000),
                  frp_protocol: values.frpProtocol || "tcp",
                  frp_remote_port: values.frpRemotePort ? Number(values.frpRemotePort) : null,
                  frp_subdomain: values.frpSubdomain || "",
                  ...(values.frpSecretKey?.trim() ? { frp_secret_key: values.frpSecretKey.trim() } : {}),
                  frp_use_encryption: values.frpUseEncryption !== false,
                  frp_use_compression: values.frpUseCompression !== false,
                  frp_custom_toml: values.frpCustomToml || "",
                }
              : {}),
            execution_mode: values.executionMode || "native",
            https_enabled: values.https,
            websocket: values.websocket,
            auto_start: values.auto,
            timeout: Number(values.timeout),
            start_now: startNow,
          });
          await loadAll(true);
          broadcastSync("tunnel", "created");
          setForm(undefined);
          record(
            created.tunnel?.remote_url || tunnelName,
            startNow
              ? `Tunnel connected (${values.connectMode === "auto_cloud" ? "Auto Cloud" : "Manual"})`
              : "Tunnel saved offline (ready to start after client install)"
          );
        } else {
          const tokenToSend =
            values.connectMode === "manual" && values.manualMode === "quick" && values.provider !== "FRP"
              ? ""
              : values.authToken?.trim() || undefined;
          await tunnelApi.update(String(editing), {
            name:
              values.name?.trim() ||
              cleanDomain ||
              `${apiTypeFromProvider(values.provider)}-${values.port}`,
            tunnel_type: apiTypeFromProvider(values.provider),
            local_port: Number(values.port),
            local_host: cleanHost,
            protocol: values.protocol,
            connect_mode: values.connectMode || "manual",
            manual_mode: values.manualMode || "quick",
            cloud_connection_id: values.cloudConnectionId ?? null,
            cloud_account_id: values.cloudAccountId || "",
            cloud_zone_id: values.cloudZoneId || "",
            cloud_tunnel_id: values.cloudTunnelId || "",
            custom_domain: cleanDomain,
            ...(tokenToSend !== undefined ? { auth_token: tokenToSend } : {}),
            ...(values.provider === "FRP"
              ? {
                  frp_admin_id: values.frpAdminId ?? null,
                  frp_server_addr: values.frpServerAddr || "127.0.0.1",
                  frp_server_port: Number(values.frpServerPort || 7000),
                  frp_protocol: values.frpProtocol || "tcp",
                  frp_remote_port: values.frpRemotePort ? Number(values.frpRemotePort) : null,
                  frp_subdomain: values.frpSubdomain || "",
                  ...(values.frpSecretKey?.trim() ? { frp_secret_key: values.frpSecretKey.trim() } : {}),
                  frp_use_encryption: values.frpUseEncryption !== false,
                  frp_use_compression: values.frpUseCompression !== false,
                  frp_custom_toml: values.frpCustomToml || "",
                }
              : {}),
            execution_mode: values.executionMode || "native",
            https_enabled: values.https,
            websocket: values.websocket,
            auto_start: values.auto,
            timeout: Number(values.timeout),
          });
          await loadAll(true);
          broadcastSync("tunnel", "updated");
          setForm(undefined);
          record(cleanDomain || values.name || `tunnel-${editing}`, "Tunnel settings saved");
        }
      } catch (err: any) {
        const msg = (err?.detail as any)?.detail || err?.message || "Failed to save tunnel";
        setError(typeof msg === "string" ? msg : JSON.stringify(msg));
      } finally {
        setSaving(false);
      }
      return;
    }

    // Test mode: offline React state update
    setTunnels((current) =>
      editing === undefined
        ? [
            ...current,
            {
              ...values,
              domain:
                cleanDomain ||
                (values.provider === "FRP"
                  ? `${values.frpProtocol || "tcp"}://${values.frpServerAddr || "127.0.0.1"}:${values.frpRemotePort || values.port}`
                  : `${values.provider.toLowerCase()}-${values.port}.local`),
              id: Math.max(0, ...current.map((t) => t.id)) + 1,
              running: false,
            },
          ]
        : current.map((tunnel) =>
            tunnel.id === editing
              ? {
                  ...tunnel,
                  ...values,
                  running: tunnel.provider === values.provider ? tunnel.running : false,
                }
              : tunnel
          )
    );
    setForm(undefined);
    record(cleanDomain || values.host, editing === undefined ? "Tunnel created" : "Tunnel settings saved");
  }

  const visible = tunnels.filter(
    (tunnel) =>
      `${tunnel.domain} ${tunnel.name || ""} ${tunnel.host} ${tunnel.port} ${tunnel.cloudConnectionName || ""} ${tunnel.frpAdminName || ""}`
        .toLowerCase()
        .includes(query.trim().toLowerCase()) &&
      (providerFilter === "All providers" || tunnel.provider === providerFilter) &&
      (status === "All statuses" || (status === "Online" ? tunnel.running : !tunnel.running)) &&
      (connectFilter === "All" || (tunnel.connectMode ?? "manual") === connectFilter)
  );

  const frpTunnels = tunnels.filter((t) => t.provider === "FRP");
  const autoCloudCount = tunnels.filter((t) => t.connectMode === "auto_cloud").length;
  const manualCount = tunnels.length - autoCloudCount;
  const tunnelCloudProfiles = cloudProfiles.filter((p) => p.tunnel_supported);
  const installedCount = (["Cloudflare", "Ngrok", "frpc"] as InstallClientKey[]).filter((k) => installed[k]).length;

  return (
    <>
      <PageHeader
        title="Network Tunnels"
        desc="Cloudflare, Ngrok & FRP Manager (Admin frps + Client frpc) · Auto Cloud Connect or Manual Connect"
        action={
          <div className="flex flex-wrap items-center gap-2.5">
            {!isTestMode && <Pill tone="success">● Real-Time Sync</Pill>}
            <Pill tone={isLive ? "success" : "muted"}>{isLive ? "● Live API" : "● Offline"}</Pill>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                if (isTestMode) record("Panel", "Tunnel status refreshed");
                else loadAll(false).then(() => record("Panel", "Tunnel status refreshed"));
              }}
            >
              <RefreshCw />
              Refresh
            </Button>
          </div>
        }
      />

      <div className="mb-6 grid grid-cols-2 gap-x-4 gap-y-5 border-y border-border py-5 lg:grid-cols-4">
        {[
          { label: "Tunnels", value: tunnels.length, icon: Network, tone: "text-cyan", detail: "Configured endpoints" },
          {
            label: "Online",
            value: tunnels.filter((t) => t.running).length,
            icon: Activity,
            tone: "text-success",
            detail: `${tunnels.filter((t) => !t.running).length} offline`,
          },
          {
            label: "Connection Mode",
            value: `${autoCloudCount} / ${manualCount}`,
            icon: PlugZap,
            tone: "text-warning",
            detail: "Auto Cloud / Manual",
          },
          {
            label: "FRP Admins & Clients",
            value: `${frpAdmins.filter((a) => a.running).length}/${frpAdmins.length} · ${installedCount}/3`,
            icon: Server,
            tone: "text-cyan",
            detail: dockerAvailable ? "frps Admins · Docker ready" : "frps Admins · Clients",
          },
        ].map((stat) => (
          <div key={stat.label}>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <stat.icon className={`size-4 ${stat.tone}`} />
              {stat.label}
            </div>
            <p className="mt-2 font-display text-2xl font-semibold">{stat.value}</p>
            <p className="mt-1 text-xs text-muted-foreground">{stat.detail}</p>
          </div>
        ))}
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-5 h-auto w-full flex-wrap justify-start gap-1 rounded-none border-b border-border bg-transparent p-0 pb-2">
          <TabsTrigger value="configuration" className="gap-2">
            <Network className="size-4" />
            Tunnels
          </TabsTrigger>
          <TabsTrigger value="frp" className="gap-2">
            <Server className="size-4" />
            FRP Manager (Admin &amp; Client)
          </TabsTrigger>
          <TabsTrigger value="installation" className="gap-2">
            <Download className="size-4" />
            Installation
          </TabsTrigger>
          <TabsTrigger value="activity" className="gap-2">
            <Activity className="size-4" />
            Activity
          </TabsTrigger>
        </TabsList>

        <TabsContent value="configuration">
          {!isTestMode && (
            <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card/60 px-4 py-3">
              <div className="flex flex-wrap items-center gap-2.5 text-xs">
                <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                  <Sparkles className="size-3.5 text-cyan" />
                  API Cloud Connect Status:
                </span>
                {tunnelCloudProfiles.length > 0 ? (
                  tunnelCloudProfiles.map((p) => (
                    <span
                      key={p.id}
                      className="inline-flex items-center gap-1.5 rounded-full border border-border bg-secondary px-2.5 py-0.5 text-[11px]"
                    >
                      <SkillIcon
                        name={p.provider === "cloudflare" ? "cloudflared" : p.provider === "frp" ? "frp" : "ngrok"}
                        size={13}
                      />
                      <span className="font-medium">{p.name}</span>
                      <span className={p.status === "connected" ? "text-success" : "text-warning"}>({p.status})</span>
                    </span>
                  ))
                ) : (
                  <span className="text-muted-foreground">
                    No Cloudflare, Ngrok, or FRP API profile linked yet — add one in Cloud Hub or Quick Connect inside New Tunnel.
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button asChild size="sm" variant="ghost" className="h-7 text-xs">
                  <Link to="/cloud">
                    Cloud API Hub
                    <ArrowUpRight className="size-3.5" />
                  </Link>
                </Button>
                <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => openForm(undefined, "Cloudflare", "auto_cloud")}>
                  <PlugZap className="size-3.5" />
                  Auto Cloud Connect
                </Button>
                <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => openForm(undefined, "FRP", "manual")}>
                  <Server className="size-3.5" />
                  FRP Client
                </Button>
              </div>
            </div>
          )}

          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-semibold">
              Configured tunnels <span className="text-xs font-normal text-muted-foreground">({tunnels.length})</span>
            </h2>
            <Button size="sm" onClick={() => openForm()}>
              <Plus />
              New Tunnel
            </Button>
          </div>

          <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_auto_auto_auto]">
            <label className="relative sm:col-span-2 xl:col-span-1">
              <Search className="absolute left-3 top-3 size-4 text-muted-foreground" />
              <input
                aria-label="Search tunnels"
                className={`${inputCls} pl-9`}
                placeholder="Search domain, local service, FRP server or Cloud profile…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <select
              aria-label="Tunnel provider filter"
              className={inputCls}
              value={providerFilter}
              onChange={(e) => setProviderFilter(e.target.value)}
            >
              {["All providers", ...providers].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
            <select
              aria-label="Tunnel status filter"
              className={inputCls}
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              {["All statuses", "Online", "Offline"].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
            <select
              aria-label="Tunnel connection mode filter"
              className={inputCls}
              value={connectFilter}
              onChange={(e) => setConnectFilter(e.target.value as "All" | ConnectMode)}
            >
              <option value="All">All connect modes</option>
              <option value="auto_cloud">Auto (Cloud Connect)</option>
              <option value="manual">Manual Connect</option>
            </select>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            {visible.map((tunnel) => {
              const isBusy = busyTunnelId === tunnel.id;
              const canStartDocker = tunnel.executionMode === "docker" && dockerAvailable;
              const clientMissing = !isClientInstalled(tunnel.provider) && !canStartDocker;
              return (
                <article
                  key={tunnel.id}
                  aria-label={`${tunnel.domain} tunnel`}
                  className="min-w-0 rounded-lg border border-border bg-card p-4 sm:p-5"
                >
                  <div className="flex items-start gap-3">
                    <div
                      className={`grid size-10 shrink-0 place-items-center rounded-lg ${
                        tunnel.provider === "Cloudflare"
                          ? "bg-warning/10 text-warning"
                          : tunnel.provider === "FRP"
                          ? "bg-cyan/10 text-cyan"
                          : "bg-primary/15 text-cyan"
                      }`}
                    >
                      <SkillIcon
                        name={
                          tunnel.provider === "Cloudflare"
                            ? "cloudflared"
                            : tunnel.provider === "FRP"
                            ? "frpc"
                            : "ngrok"
                        }
                        size={24}
                        fallbackIcon={tunnel.provider === "Cloudflare" ? Cloud : tunnel.provider === "FRP" ? Server : Globe}
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="break-all text-sm font-semibold">{tunnel.domain}</h3>
                        {tunnel.provider === "FRP" && (
                          <Pill tone="primary">{(tunnel.frpProtocol || "tcp").toUpperCase()}</Pill>
                        )}
                        <Pill tone={tunnel.connectMode === "auto_cloud" ? "primary" : "muted"}>
                          {tunnel.connectMode === "auto_cloud"
                            ? `Auto · ${tunnel.frpAdminName || tunnel.cloudConnectionName || "Cloud Connect"}`
                            : tunnel.manualMode === "token"
                            ? "Manual · Token"
                            : tunnel.provider === "FRP"
                            ? "Manual · frpc"
                            : "Manual · Quick"}
                        </Pill>
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {tunnel.provider}
                        {tunnel.provider === "FRP" && tunnel.frpServerAddr
                          ? ` (${tunnel.frpServerAddr}:${tunnel.frpServerPort || 7000})`
                          : ""}{" "}
                        · {tunnel.executionMode === "docker" ? "Docker Container" : "Native OS"}
                      </p>
                    </div>
                    <Pill tone={tunnel.running ? "success" : tunnel.status === "error" ? "warning" : "muted"}>
                      {tunnel.running ? "Online" : tunnel.status === "error" ? "Error" : "Offline"}
                    </Pill>
                  </div>

                  <div className="my-5 flex items-center gap-3 border-y border-border py-4">
                    <Globe className="size-4 shrink-0 text-cyan" />
                    <div className="min-w-0 flex-1">
                      <p className="text-xs text-muted-foreground">Local target</p>
                      <p className="mt-1 break-all font-mono text-xs">
                        {tunnel.protocol.toLowerCase()}://{tunnel.host}:{tunnel.port}
                      </p>
                    </div>
                    <ArrowRight className="size-4 shrink-0 text-muted-foreground" />
                    {tunnel.remoteUrl ? (
                      <div className="flex items-center gap-1.5">
                        <a
                          href={tunnel.remoteUrl.startsWith("http") ? tunnel.remoteUrl : undefined}
                          target="_blank"
                          rel="noreferrer"
                          className="max-w-[180px] truncate font-mono text-xs text-success hover:underline"
                          title={tunnel.remoteUrl}
                        >
                          {tunnel.remoteUrl}
                        </a>
                        <Button
                          size="icon"
                          variant="ghost"
                          className="h-6 w-6"
                          title="Copy public URL"
                          onClick={() => {
                            navigator.clipboard?.writeText(tunnel.remoteUrl || "");
                            toast.success("Copied public URL");
                          }}
                        >
                          <Copy className="size-3" />
                        </Button>
                      </div>
                    ) : (
                      <span className="text-xs text-success">{tunnel.https ? "HTTPS" : "HTTP"}</span>
                    )}
                  </div>

                  {tunnel.lastError && (
                    <div
                      className={`mb-4 flex items-start gap-2 rounded-md border px-3 py-2 text-xs ${
                        tunnel.running
                          ? "border-warning/40 bg-warning/10 text-warning"
                          : "border-destructive/30 bg-destructive/10 text-destructive"
                      }`}
                    >
                      <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
                      <span className="break-words">{tunnel.lastError}</span>
                    </div>
                  )}

                  <div className="mb-4 flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted-foreground">
                    <span className="flex items-center gap-1.5">
                      <Lock className="size-3" />
                      {tunnel.https ? "Auto HTTPS" : "HTTP only"}
                    </span>
                    <span>WebSocket {tunnel.websocket ? "on" : "off"}</span>
                    <span>Auto-start {tunnel.auto ? "on" : "off"}</span>
                    <span>Timeout {tunnel.timeout}s</span>
                  </div>

                  <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                    <Button
                      size="sm"
                      variant={tunnel.running ? "outline" : "default"}
                      disabled={clientMissing || isBusy}
                      onClick={() => action(tunnel, tunnel.running ? "stop" : "start")}
                    >
                      {isBusy ? <Loader2 className="animate-spin" /> : tunnel.running ? <Square /> : <Play />}
                      {tunnel.running ? "Stop" : "Start"}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!tunnel.running || clientMissing || isBusy}
                      onClick={() => action(tunnel, "restart")}
                    >
                      <RotateCw />
                      Restart
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => openForm(tunnel)}>
                      <Settings2 />
                      Configure
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => openLogs(tunnel)}>
                      <FileText />
                      Logs
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      className="ml-auto text-destructive"
                      aria-label={`Delete ${tunnel.domain}`}
                      title="Delete tunnel"
                      onClick={() => setRemoving(tunnel)}
                    >
                      <Trash2 />
                    </Button>
                  </div>

                  {clientMissing && (
                    <Button size="sm" variant="ghost" className="mt-3" onClick={() => setTab("installation")}>
                      <Download />
                      Install {tunnel.provider === "FRP" ? "FRP Client (frpc)" : `${tunnel.provider} client`}
                    </Button>
                  )}
                </article>
              );
            })}
          </div>

          {visible.length === 0 && (
            <div className="py-12 text-center">
              <p className="text-muted-foreground">
                {tunnels.length === 0 ? "No active tunnels configured." : "No matching tunnels."}
              </p>
              {tunnels.length > 0 && (
                <Button
                  variant="ghost"
                  onClick={() => {
                    setQuery("");
                    setProviderFilter("All providers");
                    setStatus("All statuses");
                    setConnectFilter("All");
                  }}
                >
                  Reset filters
                </Button>
              )}
            </div>
          )}
        </TabsContent>

        <TabsContent value="frp">
          <FrpManagerPanel
            frpAdmins={frpAdmins}
            setTestAdmins={isTestMode ? setFrpAdmins : undefined}
            clientTunnels={frpTunnels}
            cloudProfiles={cloudProfiles}
            frpsInstalled={installed.frps}
            frpcInstalled={installed.frpc}
            dockerAvailable={dockerAvailable}
            isTestMode={isTestMode}
            onRefresh={() => loadAll(true)}
            onRecord={record}
            onNewClientTunnel={(opts) =>
              openForm(undefined, "FRP", opts?.connectMode, opts?.frpAdminId ?? null)
            }
            onEditClientTunnel={(tunnel) => openForm(tunnel)}
            onActionClientTunnel={action}
            onOpenLogsClientTunnel={openLogs}
            onDeleteClientTunnel={(tunnel) => setRemoving(tunnel)}
            onSwitchToInstallTab={() => setTab("installation")}
          />
        </TabsContent>

        <TabsContent value="installation">
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <h2 className="mr-auto font-semibold">Tunnel clients &amp; FRP binaries</h2>
            <select aria-label="Installation system" className={`${inputCls} w-auto`} value={os} onChange={(e) => setOs(e.target.value)}>
              {["Linux", "macOS", "Windows"].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
            <select
              aria-label="Client architecture"
              className={`${inputCls} w-auto`}
              value={architecture}
              onChange={(e) => setArchitecture(e.target.value)}
            >
              {["x64", "ARM64"].map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {installEntries.map((item) => {
              const info = clientDetails[item.key];
              return (
                <article key={item.key} className="min-w-0 rounded-lg border border-border bg-card p-5">
                  <div className="mb-4 flex flex-wrap items-center gap-3">
                    <SkillIcon name={item.icon} size={28} fallbackIcon={item.key === "frps" ? Server : Cloud} />
                    <div className="mr-auto">
                      <h3 className="font-semibold">{item.title}</h3>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {item.binary} · {item.roleLabel} · {os} · {architecture}
                      </p>
                    </div>
                    <Pill tone={installed[item.key] ? "success" : "muted"}>
                      {installed[item.key] ? "Installed" : "Not installed"}
                    </Pill>
                  </div>
                  <p className="mb-2 text-xs text-muted-foreground">{item.desc}</p>
                  <p className="mb-1 font-mono text-xs text-muted-foreground">Client version: {versions[item.key]}</p>
                  {info?.binary_path && (
                    <p className="mb-4 truncate font-mono text-[11px] text-muted-foreground">Path: {info.binary_path}</p>
                  )}
                  <AppVersionActions
                    name={`${item.title}`}
                    versions={item.versions}
                    installed={installed[item.key]}
                    nativeInstalled={installed[item.key]}
                    allowDocker={dockerAvailable}
                    dockerAvailable={dockerAvailable}
                    installCommand={info?.install_command}
                    uninstallCommand={info?.uninstall_command}
                    onInstallPreview={(version) => {
                      if (isTestMode) {
                        setInstalled((current) => ({ ...current, [item.key]: true }));
                        setVersions((current) => ({ ...current, [item.key]: version }));
                        record(item.title, `Client version selected: ${version} · ${os} · ${architecture}`);
                      }
                    }}
                    onDownload={
                      isTestMode
                        ? undefined
                        : async (_version, mode) => {
                            if (mode === "docker") {
                              toast.success(`${item.title} Docker image ready for Docker execution mode`);
                              return;
                            }
                            const res = await tunnelApi.installClient(item.apiKey);
                            await loadAll(true);
                            if (res.success) {
                              toast.success(res.message || `${item.title} downloaded`);
                            } else {
                              toast.error(res.message || `Failed to download ${item.title}`);
                            }
                          }
                    }
                    onInstall={
                      isTestMode
                        ? undefined
                        : async (_version, mode) => {
                            if (mode === "docker") {
                              toast.success(`${item.title} Docker image ready for Docker execution mode`);
                              return;
                            }
                            const res = await tunnelApi.installClient(item.apiKey);
                            await loadAll(true);
                            if (res.success) {
                              toast.success(res.message || `${item.title} installed`);
                            } else {
                              toast.error(
                                res.requires_terminal && res.command
                                  ? `${res.message || `Install failed`} — Run: ${res.command}`
                                  : res.message || `Failed to install ${item.title}`
                              );
                            }
                          }
                    }
                    onUninstall={
                      isTestMode
                        ? undefined
                        : async () => {
                            const res = await tunnelApi.uninstallClient(item.apiKey);
                            await loadAll(true);
                            if (res.success) {
                              toast.success(res.message || `${item.title} uninstalled`);
                            } else {
                              toast.error(res.message || `Failed to uninstall ${item.title}`);
                            }
                          }
                    }
                  />
                  <div className="mt-3 flex flex-wrap gap-2">
                    {item.preferredRole === "admin" ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={!installed[item.key] && !dockerAvailable}
                        onClick={() => setTab("frp")}
                      >
                        <Server />
                        Open FRP Admin Manager
                      </Button>
                    ) : (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={!installed[item.key] && !dockerAvailable}
                          onClick={() => openForm(undefined, item.onConfigureProvider, "auto_cloud")}
                        >
                          <PlugZap />
                          Auto Cloud Connect
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={!installed[item.key] && !dockerAvailable}
                          onClick={() => openForm(undefined, item.onConfigureProvider, "manual")}
                        >
                          <KeyRound />
                          Manual Connect
                        </Button>
                      </>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </TabsContent>

        <TabsContent value="activity">
          <div className="mb-4 flex flex-wrap justify-between gap-2">
            <h2 className="font-semibold">Tunnel activity</h2>
          </div>
          {events.length > 0 ? (
            <div className="divide-y divide-border">
              {events.map((event) => (
                <div key={event.id} className="flex items-start gap-3 py-4">
                  <Activity className="mt-1 size-4 shrink-0 text-cyan" />
                  <div className="min-w-0 flex-1">
                    <p className="break-all text-sm font-semibold">{event.domain}</p>
                    <p className="mt-1 text-sm text-muted-foreground">{event.message}</p>
                  </div>
                  <time className="shrink-0 font-mono text-xs text-muted-foreground">{event.time}</time>
                </div>
              ))}
            </div>
          ) : (
            <p className="py-12 text-center text-sm text-muted-foreground">No tunnel activity recorded yet.</p>
          )}
        </TabsContent>
      </Tabs>

      {/* New / Configure Tunnel Modal */}
      <Dialog
        open={form !== undefined}
        onOpenChange={(open) => {
          if (!open) setForm(undefined);
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{editing === undefined ? "New Network Tunnel" : "Configure Tunnel"}</DialogTitle>
            <DialogDescription>
              Choose Auto (API Cloud Connect) to provision via your Cloud Hub / FRP Admin profile, or Manual Connect.
            </DialogDescription>
          </DialogHeader>

          {form && (
            <Tabs defaultValue="general">
              <TabsList className="mb-4">
                <TabsTrigger value="general">Connection &amp; Target</TabsTrigger>
                <TabsTrigger value="routing">
                  {form.provider === "FRP" ? "Routing & frpc.toml" : "Routing & Runtime"}
                </TabsTrigger>
              </TabsList>

              <TabsContent value="general" className="space-y-4">
                {/* 2-Option Mode Switcher */}
                <div className="space-y-2">
                  <span className="text-xs font-medium text-muted-foreground">Connection Option (Choose 1 of 2)</span>
                  <div className="grid gap-2.5 sm:grid-cols-2" role="group" aria-label="Connection option">
                    <button
                      type="button"
                      aria-pressed={form.connectMode === "auto_cloud"}
                      onClick={() => {
                        const match = matchingCloudProfiles(form.provider);
                        const first = match.find((p) => p.status === "connected") || match[0] || null;
                        const firstFrpAdmin = form.provider === "FRP" ? form.frpAdminId ?? frpAdmins[0]?.id ?? null : null;
                        const nextConnId = firstFrpAdmin ? null : form.cloudConnectionId || first?.id || null;
                        setForm({
                          ...form,
                          connectMode: "auto_cloud",
                          cloudConnectionId: nextConnId,
                          frpAdminId: firstFrpAdmin,
                        });
                        setError("");
                        if (!isTestMode && nextConnId) {
                          discoverResourcesFor(nextConnId);
                        }
                      }}
                      className={`flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition ${
                        form.connectMode === "auto_cloud"
                          ? "border-cyan bg-cyan/10 text-foreground"
                          : "border-border bg-card/50 text-muted-foreground hover:border-border/80"
                      }`}
                    >
                      <span className="flex items-center gap-2 text-sm font-semibold text-foreground">
                        <PlugZap className="size-4 text-cyan" />
                        Auto (API Cloud Connect)
                      </span>
                      <span className="text-xs leading-relaxed">
                        {form.provider === "FRP"
                          ? "Auto-inherit serverAddr, port & token from an FRP Admin node or /cloud FRP profile."
                          : `Uses your /cloud ${form.provider} API key to auto-create tunnels, DNS CNAMEs, or fetch tokens.`}
                      </span>
                    </button>

                    <button
                      type="button"
                      aria-pressed={(form.connectMode ?? "manual") === "manual"}
                      onClick={() => {
                        setForm({ ...form, connectMode: "manual", frpAdminId: null });
                        setError("");
                      }}
                      className={`flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition ${
                        (form.connectMode ?? "manual") === "manual"
                          ? "border-cyan bg-cyan/10 text-foreground"
                          : "border-border bg-card/50 text-muted-foreground hover:border-border/80"
                      }`}
                    >
                      <span className="flex items-center gap-2 text-sm font-semibold text-foreground">
                        <KeyRound className="size-4 text-warning" />
                        Manual Connect
                      </span>
                      <span className="text-xs leading-relaxed">
                        {form.provider === "FRP"
                          ? "Enter FRP Server address, port & token manually (or custom frpc.toml)."
                          : "Paste a connector token / authtoken directly, or launch a zero-config quick URL."}
                      </span>
                    </button>
                  </div>
                </div>

                {/* Provider & Execution Mode */}
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-2 text-sm">
                    <span>Provider</span>
                    <select
                      aria-label="Provider"
                      className={inputCls}
                      value={form.provider}
                      onChange={(e) => {
                        const nextProv = (providers.includes(e.target.value as Provider)
                          ? e.target.value
                          : "Cloudflare") as Provider;
                        const match = matchingCloudProfiles(nextProv);
                        const first = match.find((p) => p.status === "connected") || match[0] || null;
                        const firstAcct = first?.meta?.["account_id"] ? String(first.meta["account_id"]) : "";
                        const firstFrpAdmin =
                          nextProv === "FRP" && form.connectMode === "auto_cloud" ? frpAdmins[0]?.id ?? null : null;
                        setCloudResources(null);
                        setCloudResError("");
                        setForm({
                          ...form,
                          provider: nextProv,
                          cloudConnectionId:
                            form.connectMode === "auto_cloud" && !firstFrpAdmin ? first?.id ?? null : null,
                          frpAdminId: firstFrpAdmin,
                          cloudAccountId: form.connectMode === "auto_cloud" && !firstFrpAdmin ? firstAcct : "",
                          cloudZoneId: "",
                          cloudTunnelId: "",
                        });
                        if (!isTestMode && form.connectMode === "auto_cloud" && first?.id && !firstFrpAdmin) {
                          discoverResourcesFor(first.id, firstAcct);
                        }
                      }}
                    >
                      {providers.map((provider) => (
                        <option key={provider}>{provider}</option>
                      ))}
                    </select>
                  </label>

                  <label className="block space-y-2 text-sm">
                    <span>Execution mode</span>
                    <select
                      aria-label="Execution mode"
                      className={inputCls}
                      value={form.executionMode || "native"}
                      onChange={(e) => setForm({ ...form, executionMode: e.target.value as ExecutionMode })}
                    >
                      <option value="native">
                        Native OS Client (
                        {form.provider === "Cloudflare" ? "cloudflared" : form.provider === "FRP" ? "frpc" : "ngrok"})
                      </option>
                      <option value="docker" disabled={!dockerAvailable && !isTestMode}>
                        Docker Container {!dockerAvailable && !isTestMode ? "(Docker unavailable)" : ""}
                      </option>
                    </select>
                  </label>
                </div>

                {/* Option 1 Details: Auto Cloud Connect */}
                {form.connectMode === "auto_cloud" && (
                  <div className="space-y-3 rounded-lg border border-cyan/30 bg-cyan/5 p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-foreground">
                        {form.provider === "FRP"
                          ? "FRP Admin Node or /cloud FRP Profile"
                          : `${form.provider} API Profile (Cloud Connect)`}
                      </span>
                      <div className="flex items-center gap-2">
                        {!isTestMode && (
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            className="h-7 text-xs"
                            onClick={() => setShowQuickCloud((v) => !v)}
                          >
                            <Plus className="size-3.5" />
                            {showQuickCloud ? "Close Quick Connect" : `Quick Connect ${form.provider} API`}
                          </Button>
                        )}
                        {!isTestMode && (
                          <Button asChild type="button" size="sm" variant="ghost" className="h-7 text-xs">
                            <Link to="/cloud">Manage in /cloud</Link>
                          </Button>
                        )}
                      </div>
                    </div>

                    {showQuickCloud && !isTestMode && (
                      <div className="space-y-2.5 rounded-md border border-border bg-background/80 p-3">
                        <p className="text-xs font-medium">
                          Save &amp; verify {form.provider} API directly into Cloud Connect
                        </p>
                        <div className="grid gap-2 sm:grid-cols-2">
                          <input
                            className={inputCls}
                            placeholder={
                              form.provider === "Cloudflare"
                                ? "Cloudflare API v4"
                                : form.provider === "FRP"
                                ? "FRP Server Admin API"
                                : "Ngrok API"
                            }
                            value={quickCloudName}
                            onChange={(e) => setQuickCloudName(e.target.value)}
                          />
                          <input
                            type="password"
                            className={`${inputCls} font-mono`}
                            placeholder={
                              form.provider === "Cloudflare"
                                ? "Cloudflare API Token (cfat_... or User Token)"
                                : form.provider === "FRP"
                                ? "Admin Dashboard user:password"
                                : "Ngrok API Key"
                            }
                            value={quickCloudToken}
                            onChange={(e) => setQuickCloudToken(e.target.value)}
                          />
                        </div>
                        {form.provider === "Cloudflare" && (
                          <input
                            aria-label="Quick Connect Cloudflare Account ID"
                            className={`${inputCls} font-mono`}
                            placeholder="Cloudflare Account ID (32-char hex — required for cfat_ Account Tokens)"
                            value={quickCloudAccountId}
                            onChange={(e) => setQuickCloudAccountId(e.target.value)}
                          />
                        )}
                        {form.provider === "FRP" && (
                          <div className="grid gap-2 sm:grid-cols-3">
                            <input
                              className={inputCls}
                              placeholder="Admin URL (http://127.0.0.1:7500)"
                              value={quickCloudBaseUrl}
                              onChange={(e) => setQuickCloudBaseUrl(e.target.value)}
                            />
                            <input
                              className={inputCls}
                              placeholder="frps serverAddr"
                              value={quickCloudFrpAddr}
                              onChange={(e) => setQuickCloudFrpAddr(e.target.value)}
                            />
                            <input
                              type="password"
                              className={`${inputCls} font-mono`}
                              placeholder="Client auth.token"
                              value={quickCloudFrpToken}
                              onChange={(e) => setQuickCloudFrpToken(e.target.value)}
                            />
                          </div>
                        )}
                        {form.provider === "Ngrok" && (
                          <input
                            type="password"
                            className={`${inputCls} font-mono`}
                            placeholder="Optional: Ngrok Tunnel Authtoken (auto-generated via /credentials if omitted)"
                            value={quickCloudAuthtoken}
                            onChange={(e) => setQuickCloudAuthtoken(e.target.value)}
                          />
                        )}
                        <div className="flex justify-end">
                          <Button type="button" size="sm" disabled={quickCloudSaving} onClick={handleQuickConnectCloud}>
                            {quickCloudSaving && <Loader2 className="size-3.5 animate-spin" />}
                            Save &amp; Verify Profile
                          </Button>
                        </div>
                      </div>
                    )}

                    {form.provider === "FRP" && frpAdmins.length > 0 && (
                      <label className="block space-y-1 text-xs">
                        <span className="text-muted-foreground">Link CrossPanel FRP Admin (frps) Server</span>
                        <select
                          aria-label="FRP Admin node"
                          className={inputCls}
                          value={form.frpAdminId ?? ""}
                          onChange={(e) => {
                            const idVal = e.target.value ? Number(e.target.value) : null;
                            const chosen = frpAdmins.find((a) => a.id === idVal);
                            setForm({
                              ...form,
                              frpAdminId: idVal,
                              cloudConnectionId: idVal ? null : form.cloudConnectionId,
                              frpServerAddr:
                                chosen && chosen.server_addr !== "0.0.0.0"
                                  ? chosen.server_addr
                                  : "127.0.0.1",
                              frpServerPort: chosen ? String(chosen.bind_port || 7000) : "7000",
                            });
                          }}
                        >
                          <option value="">Use /cloud FRP Admin profile below instead...</option>
                          {frpAdmins.map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.name} ({a.role === "local" ? "Local" : "Remote"} · :{a.bind_port} · {a.status})
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {!(form.provider === "FRP" && form.frpAdminId) && (
                      <div className="flex flex-wrap gap-2">
                        <select
                          aria-label="Cloud Connect profile"
                          className={`${inputCls} flex-1`}
                          value={form.cloudConnectionId ?? ""}
                          onChange={(e) => {
                            const idVal = e.target.value ? Number(e.target.value) : null;
                            const chosen = idVal
                              ? matchingCloudProfiles(form.provider).find((p) => p.id === idVal)
                              : undefined;
                            const savedAcct = chosen?.meta?.["account_id"] ? String(chosen.meta["account_id"]) : "";
                            setForm({
                              ...form,
                              cloudConnectionId: idVal,
                              frpAdminId: null,
                              cloudAccountId: savedAcct,
                              cloudZoneId: "",
                              cloudTunnelId: "",
                            });
                            if (!isTestMode && idVal) {
                              discoverResourcesFor(idVal, savedAcct);
                            } else {
                              setCloudResources(null);
                            }
                          }}
                        >
                          <option value="">Select {form.provider} API profile from /cloud...</option>
                          {matchingCloudProfiles(form.provider).map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name} · {p.status} ({p.masked_token || p.base_url})
                            </option>
                          ))}
                        </select>
                        {!isTestMode && form.cloudConnectionId && (
                          <Button
                            type="button"
                            variant="outline"
                            disabled={loadingCloudRes}
                            onClick={() => discoverResourcesFor(form.cloudConnectionId!, form.cloudAccountId || "")}
                          >
                            {loadingCloudRes ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
                            Load Cloud Resources
                          </Button>
                        )}
                      </div>
                    )}

                    {form.provider === "Cloudflare" &&
                      form.cloudConnectionId &&
                      (!cloudResources || cloudResources.provider !== "cloudflare") && (
                        <label className="block space-y-1 text-xs">
                          <span className="text-muted-foreground">
                            Cloudflare Account ID (optional — required if using a cfat_ Account Token without saved Account ID)
                          </span>
                          <input
                            aria-label="Cloudflare Account ID"
                            className={`${inputCls} font-mono`}
                            placeholder="32-char hex Account ID, then click Load Cloud Resources"
                            value={form.cloudAccountId || ""}
                            onChange={(e) => setForm({ ...form, cloudAccountId: e.target.value })}
                          />
                        </label>
                      )}

                    {cloudResError && (
                      <p className="rounded border border-destructive/30 bg-destructive/10 px-2.5 py-1.5 text-xs text-destructive">
                        {cloudResError}
                      </p>
                    )}

                    {cloudResources && cloudResources.provider === "cloudflare" && (
                      <div className="grid gap-2.5 sm:grid-cols-3">
                        <label className="block space-y-1 text-xs">
                          <span className="text-muted-foreground">Cloudflare Account</span>
                          {(cloudResources.accounts || []).length > 0 ? (
                            <select
                              className={inputCls}
                              value={form.cloudAccountId || ""}
                              onChange={(e) => {
                                const acct = e.target.value;
                                setForm({ ...form, cloudAccountId: acct, cloudTunnelId: "" });
                                if (form.cloudConnectionId) discoverResourcesFor(form.cloudConnectionId, acct);
                              }}
                            >
                              <option value="">Auto-detect Account</option>
                              {(cloudResources.accounts || []).map((acc) => (
                                <option key={acc.id} value={acc.id}>
                                  {acc.name || acc.id}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <input
                              aria-label="Cloudflare Account ID"
                              className={`${inputCls} font-mono`}
                              placeholder="Enter 32-char Account ID"
                              value={form.cloudAccountId || ""}
                              onChange={(e) => setForm({ ...form, cloudAccountId: e.target.value })}
                            />
                          )}
                        </label>

                        <label className="block space-y-1 text-xs">
                          <span className="text-muted-foreground">DNS Zone (Auto CNAME)</span>
                          <select
                            className={inputCls}
                            value={form.cloudZoneId || ""}
                            onChange={(e) => {
                              const zid = e.target.value;
                              const z = cloudResources.zones?.find((item) => item.id === zid);
                              setForm((cur) =>
                                cur
                                  ? {
                                      ...cur,
                                      cloudZoneId: zid,
                                      domain: !cur.domain && z ? `tunnel.${z.name}` : cur.domain,
                                    }
                                  : cur
                              );
                            }}
                          >
                            <option value="">Auto-match by domain</option>
                            {(cloudResources.zones || []).map((z) => (
                              <option key={z.id} value={z.id}>
                                {z.name}
                              </option>
                            ))}
                          </select>
                        </label>

                        <label className="block space-y-1 text-xs">
                          <span className="text-muted-foreground">Cloudflare Tunnel</span>
                          <select
                            className={inputCls}
                            value={form.cloudTunnelId || ""}
                            onChange={(e) => setForm({ ...form, cloudTunnelId: e.target.value })}
                          >
                            <option value="">Create New Named Tunnel (Auto)</option>
                            {(cloudResources.tunnels || []).map((ct) => (
                              <option key={ct.id} value={ct.id}>
                                Reuse: {ct.name} ({ct.status})
                                {cloudResources.recommended_tunnel_id === ct.id
                                  ? ` · This Host${cloudResources.host_device ? ` (${cloudResources.host_device})` : ""}`
                                  : ""}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    )}

                    {cloudResources && cloudResources.provider === "ngrok" && (
                      <div className="space-y-2 text-xs">
                        <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
                          <span>
                            Agent Authtoken:{" "}
                            <strong className="text-foreground">
                              {cloudResources.has_authtoken ? "Cached on profile" : "Auto-create via Ngrok /credentials"}
                            </strong>
                          </span>
                          <span>· Online Endpoints: {cloudResources.endpoints?.length ?? 0}</span>
                        </div>
                        {(cloudResources.reserved_domains?.length || 0) > 0 && (
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-muted-foreground">Reserved domains:</span>
                            {cloudResources.reserved_domains!.map((rd) => (
                              <Button
                                key={rd.id}
                                type="button"
                                size="sm"
                                variant={form.domain === rd.domain ? "secondary" : "outline"}
                                className="h-6 px-2 text-[11px]"
                                onClick={() => setForm({ ...form, domain: rd.domain })}
                              >
                                {rd.domain}
                              </Button>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {cloudResources && cloudResources.provider === "frp" && (
                      <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                        <span>
                          frps v{cloudResources.version || "?"} ·{" "}
                          <strong className="text-foreground">
                            {cloudResources.server_addr}:{cloudResources.bind_port}
                          </strong>
                        </span>
                        {cloudResources.subdomain_host && <span>Subdomain host: *.{cloudResources.subdomain_host}</span>}
                        <span>Active proxies: {cloudResources.proxies?.length ?? 0}</span>
                      </div>
                    )}
                  </div>
                )}

                {/* Option 2 Details: Manual Connect (Cloudflare/Ngrok vs FRP Client) */}
                {(form.connectMode ?? "manual") === "manual" && form.provider !== "FRP" && (
                  <div className="space-y-3 rounded-lg border border-border bg-secondary/25 p-3.5">
                    <div className="grid gap-2 sm:grid-cols-2">
                      <button
                        type="button"
                        onClick={() => setForm({ ...form, manualMode: "quick", authToken: "" })}
                        className={`rounded-md border px-3 py-2 text-left text-xs transition ${
                          (form.manualMode ?? "quick") === "quick"
                            ? "border-cyan bg-cyan/10 font-medium text-foreground"
                            : "border-border text-muted-foreground"
                        }`}
                      >
                        <div className="font-semibold text-foreground">Quick Public URL (Zero Config)</div>
                        <div className="mt-0.5">
                          Instant {form.provider === "Cloudflare" ? "*.trycloudflare.com" : "*.ngrok-free.app"} URL without API keys
                        </div>
                      </button>
                      <button
                        type="button"
                        onClick={() => setForm({ ...form, manualMode: "token" })}
                        className={`rounded-md border px-3 py-2 text-left text-xs transition ${
                          form.manualMode === "token"
                            ? "border-cyan bg-cyan/10 font-medium text-foreground"
                            : "border-border text-muted-foreground"
                        }`}
                      >
                        <div className="font-semibold text-foreground">Manual Connector Token / Authtoken</div>
                        <div className="mt-0.5">
                          Paste your {form.provider === "Cloudflare" ? "Cloudflare Tunnel token" : "Ngrok authtoken"}
                        </div>
                      </button>
                    </div>

                    {form.manualMode === "token" && (
                      <label className="block space-y-1.5 text-sm">
                        <span>
                          {form.provider === "Cloudflare" ? "Cloudflare Tunnel Connector Token" : "Ngrok Authtoken"}
                          {form.hasAuthToken && form.maskedAuthToken ? ` (saved: ${form.maskedAuthToken})` : ""}
                        </span>
                        <input
                          type="password"
                          aria-label="Manual connector token"
                          className={`${inputCls} font-mono`}
                          placeholder={
                            form.hasAuthToken
                              ? "Leave blank to keep existing saved token, or paste a new one"
                              : form.provider === "Cloudflare"
                              ? "eyJhIjoi... (from Cloudflare Zero Trust -> Tunnels)"
                              : "2x... (from dashboard.ngrok.com)"
                          }
                          value={form.authToken || ""}
                          onChange={(e) => setForm({ ...form, authToken: e.target.value })}
                        />
                      </label>
                    )}
                  </div>
                )}

                {form.provider === "FRP" && (form.connectMode ?? "manual") === "manual" && (
                  <div className="grid gap-3 rounded-lg border border-border bg-secondary/25 p-3.5 sm:grid-cols-3">
                    <label className="block space-y-1.5 text-sm">
                      <span>FRP Server Addr (serverAddr)</span>
                      <input
                        aria-label="FRP Server address"
                        className={inputCls}
                        placeholder="1.2.3.4 or frp.example.com"
                        value={form.frpServerAddr || ""}
                        onChange={(e) => setForm({ ...form, frpServerAddr: e.target.value })}
                      />
                    </label>
                    <label className="block space-y-1.5 text-sm">
                      <span>Server Port (serverPort)</span>
                      <input
                        aria-label="FRP Server port"
                        type="number"
                        className={inputCls}
                        value={form.frpServerPort || "7000"}
                        onChange={(e) => setForm({ ...form, frpServerPort: e.target.value })}
                      />
                    </label>
                    <label className="block space-y-1.5 text-sm">
                      <span>Client Token (auth.token)</span>
                      <input
                        type="password"
                        aria-label="FRP auth token"
                        className={`${inputCls} font-mono`}
                        placeholder={form.hasAuthToken ? "Leave blank to keep" : "Optional token"}
                        value={form.authToken || ""}
                        onChange={(e) => setForm({ ...form, authToken: e.target.value })}
                      />
                    </label>
                  </div>
                )}

                {/* FRP Proxy Settings */}
                {form.provider === "FRP" && (
                  <div className="grid gap-3 rounded-lg border border-border bg-card/50 p-3.5 sm:grid-cols-3">
                    <label className="block space-y-1.5 text-sm">
                      <span>FRP Proxy Protocol</span>
                      <select
                        aria-label="FRP Proxy protocol"
                        className={inputCls}
                        value={form.frpProtocol || "tcp"}
                        onChange={(e) => setForm({ ...form, frpProtocol: e.target.value as FrpProtocol })}
                      >
                        <option value="tcp">TCP</option>
                        <option value="udp">UDP</option>
                        <option value="http">HTTP (vhost)</option>
                        <option value="https">HTTPS (vhost)</option>
                        <option value="stcp">STCP (Secret TCP)</option>
                        <option value="xtcp">XTCP (P2P)</option>
                      </select>
                    </label>

                    {(form.frpProtocol === "tcp" || form.frpProtocol === "udp") && (
                      <label className="block space-y-1.5 text-sm">
                        <span>Remote Port (remotePort)</span>
                        <input
                          aria-label="FRP Remote port"
                          type="number"
                          className={inputCls}
                          placeholder="6000"
                          value={form.frpRemotePort || ""}
                          onChange={(e) => setForm({ ...form, frpRemotePort: e.target.value })}
                        />
                      </label>
                    )}

                    {(form.frpProtocol === "http" || form.frpProtocol === "https") && (
                      <label className="block space-y-1.5 text-sm">
                        <span>FRP Subdomain</span>
                        <input
                          aria-label="FRP Subdomain"
                          className={inputCls}
                          placeholder="my-app"
                          value={form.frpSubdomain || ""}
                          onChange={(e) => setForm({ ...form, frpSubdomain: e.target.value })}
                        />
                      </label>
                    )}

                    {(form.frpProtocol === "stcp" || form.frpProtocol === "xtcp") && (
                      <label className="block space-y-1.5 text-sm">
                        <span>Secret Key (secretKey)</span>
                        <input
                          type="password"
                          aria-label="FRP Secret key"
                          className={inputCls}
                          placeholder="secret-key"
                          value={form.frpSecretKey || ""}
                          onChange={(e) => setForm({ ...form, frpSecretKey: e.target.value })}
                        />
                      </label>
                    )}

                    <label className="block space-y-1.5 text-sm">
                      <span>Tunnel Proxy Name</span>
                      <input
                        aria-label="Tunnel name"
                        className={inputCls}
                        placeholder="e.g. web-app-8080"
                        value={form.name || ""}
                        onChange={(e) => setForm({ ...form, name: e.target.value })}
                      />
                    </label>
                  </div>
                )}

                {/* Quick Local Target Picker */}
                {!isTestMode && localTargets.length > 0 && (
                  <label className="block space-y-1.5 text-sm">
                    <span className="text-xs text-muted-foreground">Quick Local Target (Websites &amp; Deployments)</span>
                    <select
                      aria-label="Local service target"
                      className={inputCls}
                      value=""
                      onChange={(e) => {
                        const chosen = localTargets.find((t) => t.id === e.target.value);
                        if (!chosen) return;
                        setForm({
                          ...form,
                          host: chosen.host,
                          port: String(chosen.port),
                          protocol: chosen.protocol === "HTTPS" ? "HTTPS" : "HTTP",
                          domain:
                            form.domain ||
                            (chosen.domain && chosen.domain.includes(".") && !chosen.domain.endsWith(".localhost")
                              ? chosen.domain
                              : ""),
                        });
                      }}
                    >
                      <option value="">Pick an existing CrossPanel Website or App port...</option>
                      {localTargets.map((t) => (
                        <option key={t.id} value={t.id}>
                          [{t.kind}] {t.label}
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                <label className="block space-y-2 text-sm">
                  <span>
                    Public domain{" "}
                    <span className="text-xs font-normal text-muted-foreground">
                      {form.provider === "FRP" ||
                      (form.connectMode === "manual" && (form.manualMode ?? "quick") === "quick") ||
                      form.connectMode === "auto_cloud"
                        ? "(Optional — auto-assigned if blank)"
                        : ""}
                    </span>
                  </span>
                  <input
                    aria-label="Public domain"
                    className={inputCls}
                    placeholder={
                      form.provider === "FRP"
                        ? "custom.example.com (for HTTP/HTTPS vhost, optional for TCP/UDP)"
                        : form.provider === "Cloudflare"
                        ? "app.example.com"
                        : "app.ngrok-free.app (or leave blank for auto)"
                    }
                    value={form.domain}
                    onChange={(e) => setForm({ ...form, domain: e.target.value })}
                  />
                </label>

                <div className="grid grid-cols-[minmax(0,1fr)_110px] gap-3">
                  <label className="block space-y-2 text-sm">
                    <span>Local host</span>
                    <input
                      aria-label="Local host"
                      className={inputCls}
                      value={form.host}
                      onChange={(e) => setForm({ ...form, host: e.target.value })}
                    />
                  </label>
                  <label className="block space-y-2 text-sm">
                    <span>Local port</span>
                    <input
                      aria-label="Local port"
                      type="number"
                      min="1"
                      max="65535"
                      className={inputCls}
                      value={form.port}
                      onChange={(e) => setForm({ ...form, port: e.target.value })}
                    />
                  </label>
                </div>

                {[
                  { key: "https" as const, label: "Auto HTTPS" },
                  { key: "auto" as const, label: "Start on boot" },
                ].map((field) => (
                  <label key={field.key} className="flex items-center justify-between text-sm">
                    {field.label}
                    <Switch
                      aria-label={field.label}
                      checked={form[field.key]}
                      onCheckedChange={(value) => setForm({ ...form, [field.key]: value })}
                    />
                  </label>
                ))}
              </TabsContent>

              <TabsContent value="routing" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>Origin protocol</span>
                  <select
                    aria-label="Origin protocol"
                    className={inputCls}
                    value={form.protocol}
                    onChange={(e) => setForm({ ...form, protocol: e.target.value === "HTTPS" ? "HTTPS" : "HTTP" })}
                  >
                    <option>HTTP</option>
                    <option>HTTPS</option>
                  </select>
                </label>
                <label className="block space-y-2 text-sm">
                  <span>Timeout (seconds)</span>
                  <input
                    aria-label="Timeout (seconds)"
                    type="number"
                    min="1"
                    max="600"
                    className={inputCls}
                    value={form.timeout}
                    onChange={(e) => setForm({ ...form, timeout: e.target.value })}
                  />
                </label>
                <label className="flex items-center justify-between text-sm">
                  WebSocket support
                  <Switch
                    aria-label="WebSocket support"
                    checked={form.websocket}
                    onCheckedChange={(websocket) => setForm({ ...form, websocket })}
                  />
                </label>

                {form.provider === "FRP" && (
                  <>
                    <label className="flex items-center justify-between text-sm">
                      FRP transport encryption
                      <Switch
                        checked={form.frpUseEncryption !== false}
                        onCheckedChange={(v) => setForm({ ...form, frpUseEncryption: v })}
                      />
                    </label>
                    <label className="flex items-center justify-between text-sm">
                      FRP transport compression
                      <Switch
                        checked={form.frpUseCompression !== false}
                        onCheckedChange={(v) => setForm({ ...form, frpUseCompression: v })}
                      />
                    </label>
                    <label className="block space-y-1.5 text-sm">
                      <span>Custom frpc.toml Override (optional)</span>
                      <textarea
                        rows={8}
                        spellCheck={false}
                        className={`${inputCls} h-auto font-mono text-xs leading-5`}
                        placeholder={buildFrpcTomlPreview(form)}
                        value={form.frpCustomToml || ""}
                        onChange={(e) => setForm({ ...form, frpCustomToml: e.target.value })}
                      />
                    </label>
                  </>
                )}

                <p className="break-all border-t border-border pt-4 font-mono text-xs text-muted-foreground">
                  {form.protocol.toLowerCase()}://{form.host}:{form.port}
                </p>
              </TabsContent>

              {!isTestMode && (form.executionMode || "native") === "native" && !isClientInstalled(form.provider) && (
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs">
                  <div className="flex items-start gap-2 text-warning">
                    <AlertCircle className="mt-0.5 size-4 shrink-0" />
                    <div>
                      <p className="font-semibold text-foreground">
                        {clientBinaryName(form.provider)} client is not installed yet
                      </p>
                      <p className="text-muted-foreground">
                        Install <span className="font-mono">{clientBinaryName(form.provider)}</span> now to start immediately, or save offline and start later.
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      disabled={installingClient}
                      onClick={() => handleInlineInstallClient(form.provider)}
                    >
                      {installingClient ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />}
                      Install {clientBinaryName(form.provider)} Now
                    </Button>
                    {dockerAvailable && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => setForm({ ...form, executionMode: "docker" })}
                      >
                        Use Docker
                      </Button>
                    )}
                  </div>
                </div>
              )}

              {error && (
                <p role="alert" className="mt-4 text-sm text-destructive">
                  {error}
                </p>
              )}

              <div className="mt-6 flex flex-wrap justify-end gap-2 border-t border-border pt-4">
                <Button variant="outline" onClick={() => setForm(undefined)}>
                  Cancel
                </Button>
                {editing === undefined && !isTestMode && (
                  <Button
                    type="button"
                    variant="secondary"
                    disabled={saving}
                    onClick={() => submitTunnelForm(false)}
                  >
                    Save Offline
                  </Button>
                )}
                <Button disabled={saving} onClick={() => submitTunnelForm(true)}>
                  {saving && <Loader2 className="size-4 animate-spin" />}
                  {editing === undefined ? "Create & Connect" : "Save Changes"}
                </Button>
              </div>
            </Tabs>
          )}
        </DialogContent>
      </Dialog>

      {/* Logs Modal */}
      <Dialog
        open={logsModal !== null}
        onOpenChange={(open) => {
          if (!open) setLogsModal(null);
        }}
      >
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle className="break-all">{logsModal?.tunnel.domain} Logs</DialogTitle>
            <DialogDescription>
              {logsModal?.tunnel.provider} ·{" "}
              {logsModal?.tunnel.connectMode === "auto_cloud" ? "Auto Cloud Connect" : "Manual Connect"}
            </DialogDescription>
          </DialogHeader>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-6">
            {logsModal?.loading ? "Loading live tunnel process logs..." : logsModal?.text || "No logs recorded yet."}
          </pre>
          {!isTestMode && logsModal && (
            <div className="flex justify-end">
              <Button size="sm" variant="outline" onClick={() => openLogs(logsModal.tunnel)}>
                <RefreshCw className="size-3.5" />
                Refresh Logs
              </Button>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Modal */}
      <Dialog
        open={removing !== undefined}
        onOpenChange={(open) => {
          if (!open) {
            setRemoving(undefined);
            setDeleteCloudAlso(true);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete Tunnel?</DialogTitle>
            <DialogDescription className="break-all">{removing?.domain}</DialogDescription>
          </DialogHeader>
          {removing && removing.provider === "Cloudflare" && removing.connectMode === "auto_cloud" && (
            <label className="flex items-center justify-between gap-3 rounded-lg border border-border bg-secondary/40 px-3.5 py-3 text-xs">
              <span>
                <strong className="block text-foreground">Delete from Cloudflare Cloud API</strong>
                <span className="text-muted-foreground">
                  Also remove the remote Cloudflare Tunnel and its DNS CNAME record.
                </span>
              </span>
              <Switch
                aria-label="Delete remote Cloudflare tunnel and DNS"
                checked={deleteCloudAlso}
                onCheckedChange={setDeleteCloudAlso}
              />
            </label>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" disabled={deleting} onClick={() => setRemoving(undefined)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={deleting}
              onClick={async () => {
                if (!removing) return;
                if (!isTestMode) {
                  setDeleting(true);
                  try {
                    const res = await tunnelApi.remove(String(removing.id), deleteCloudAlso);
                    if (res?.cloud_cleanup?.warnings?.length) {
                      toast.warning(res.message);
                    } else if (res?.message) {
                      toast.success(res.message);
                    }
                  } catch {
                    toast.error(`Failed to delete tunnel ${removing.domain}`);
                  } finally {
                    setDeleting(false);
                  }
                  broadcastSync("tunnel", "deleted");
                  await loadAll(true);
                } else {
                  setTunnels((current) => current.filter((tunnel) => tunnel.id !== removing.id));
                }
                record(removing.domain, "Tunnel removed");
                setRemoving(undefined);
                setDeleteCloudAlso(true);
              }}
            >
              {deleting ? "Deleting..." : "Delete Tunnel"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
