import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import {
  Activity,
  AlertCircle,
  Bell,
  CheckCircle2,
  Cloud,
  Code2,
  Copy,
  Flame,
  FolderGit2,
  Globe,
  KeyRound,
  Layers,
  ListChecks,
  Loader2,
  Pencil,
  Play,
  PlugZap,
  Plus,
  Power,
  RefreshCw,
  Rocket,
  RotateCw,
  Search,
  Send,
  Server,
  Sliders,
  Sparkles,
  Square,
  Terminal,
  Trash2,
  Webhook,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { Btn, PageHeader, Panel, Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { CloudPanelControl } from "./CloudPanelControl";
import { confirmAction } from "./ConfirmActionDialog";
import {
  cloudApi,
  type CloudCapabilityFeature,
  type CloudConnectionItem,
  type CloudConnectionPayload,
  type CloudProviderPreset,
  type CloudResourceItem,
  type CloudWebhookItem,
  type GoogleDriveOAuthConfig,
} from "@/api/cloud.api";
import { tasksApi, type QueueTask } from "@/api/tasks.api";
import { websiteApi, type WebsiteItem } from "@/api/website.api";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";

const isTestMode = import.meta.env.MODE === "test";

const tabs = [
  "Connections",
  "Panel Control",
  "Remote Control",
  "Webhooks & Triggers",
  "API Console",
  "Task History",
] as const;
type Tab = (typeof tabs)[number];

const categoryMeta: Record<string, { label: string }> = {
  all: { label: "All Providers" },
  storage: { label: "Backup Storage" },
  panel: { label: "Panels & Self-Hosted" },
  compute: { label: "Compute & VMs" },
  dns: { label: "DNS & Edge" },
  paas: { label: "PaaS & Hosting" },
  git: { label: "Git & CI/CD" },
  notify: { label: "Alerts & Webhooks" },
  custom: { label: "Custom REST" },
};

const defaultPresets: CloudProviderPreset[] = [
  {
    id: "crosspanel",
    name: "Remote CrossPanel Node",
    category: "panel",
    description: "Connect another CrossPanel server API to monitor and control its services, Docker, websites, and databases.",
    default_base_url: "http://127.0.0.1:8000/api",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "JWT Bearer token or CrossPanel X-API-Key",
    sample_endpoints: [
      { label: "System Status", method: "GET", path: "/system/status" },
      { label: "Services List", method: "GET", path: "/service/list" },
      { label: "Websites List", method: "GET", path: "/websites" },
      { label: "Docker Containers", method: "GET", path: "/docker/containers" },
    ],
  },
  {
    id: "cloudflare",
    name: "Cloudflare API v4",
    category: "dns",
    description: "Manage DNS zones, auto-provision Zero Trust Named Tunnels + CNAME records, and purge edge cache.",
    default_base_url: "https://api.cloudflare.com/client/v4",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "Cloudflare API Token (Zone:Read/DNS:Edit + Account:Cloudflare Tunnel:Edit)",
    sample_endpoints: [
      { label: "Verify Token", method: "GET", path: "/user/tokens/verify" },
      { label: "List Accounts", method: "GET", path: "/accounts?per_page=20" },
      { label: "List DNS Zones", method: "GET", path: "/zones?per_page=50" },
    ],
  },
  {
    id: "ngrok",
    name: "Ngrok API",
    category: "dns",
    description: "Connect Ngrok REST API to auto-fetch tunnel authtokens, reserve custom domains, and launch managed Ngrok tunnels.",
    default_base_url: "https://api.ngrok.com",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "Ngrok API Key (from dashboard.ngrok.com/api)",
    sample_endpoints: [
      { label: "Reserved Domains", method: "GET", path: "/reserved_domains?limit=50" },
      { label: "Online Endpoints", method: "GET", path: "/endpoints?limit=50" },
      { label: "Tunnel Credentials", method: "GET", path: "/credentials?limit=25" },
    ],
  },
  {
    id: "frp",
    name: "FRP Server Admin API (frps)",
    category: "dns",
    description: "Connect any FRP Server (frps) Admin Dashboard API to monitor active proxies/traffic and auto-configure FRP Clients (frpc).",
    default_base_url: "http://127.0.0.1:7500",
    auth_type: "basic",
    auth_header: "Authorization",
    token_hint: "Dashboard Basic credentials as user:password (default admin:admin)",
    sample_endpoints: [
      { label: "Server Info", method: "GET", path: "/api/serverinfo" },
      { label: "TCP Proxies", method: "GET", path: "/api/proxy/tcp" },
      { label: "HTTP Proxies", method: "GET", path: "/api/proxy/http" },
    ],
  },
  {
    id: "digitalocean",
    name: "DigitalOcean API v2",
    category: "compute",
    description: "Monitor and control Droplets.",
    default_base_url: "https://api.digitalocean.com/v2",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "DigitalOcean Personal Access Token",
    sample_endpoints: [{ label: "List Droplets", method: "GET", path: "/droplets?per_page=50" }],
  },
  {
    id: "hetzner",
    name: "Hetzner Cloud API",
    category: "compute",
    description: "Monitor and control Hetzner servers.",
    default_base_url: "https://api.hetzner.cloud/v1",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "Hetzner Project API Token",
    sample_endpoints: [{ label: "List Servers", method: "GET", path: "/servers?per_page=50" }],
  },
  {
    id: "github",
    name: "GitHub REST API",
    category: "git",
    description: "Browse repositories and import repos into Git Auto-Deploy.",
    default_base_url: "https://api.github.com",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "GitHub Personal Access Token",
    sample_endpoints: [{ label: "My Repositories", method: "GET", path: "/user/repos?per_page=20" }],
  },
  {
    id: "ftp_storage",
    name: "FTP / FTPS / SFTP Backup",
    category: "storage",
    description: "Connect any remote FTP, FTPS (TLS), or SFTP server to store automated CrossPanel backups.",
    default_base_url: "ftp://backup.example.com:21",
    auth_type: "basic",
    auth_header: "Authorization",
    token_hint: "FTP / SFTP account password",
    sample_endpoints: [],
  },
  {
    id: "s3_r2",
    name: "AWS S3 / Cloudflare R2 / MinIO",
    category: "storage",
    description: "Connect AWS S3, Cloudflare R2, MinIO, Wasabi, or Backblaze B2 object storage for off-site backups.",
    default_base_url: "https://<account_id>.r2.cloudflarestorage.com",
    auth_type: "api_key",
    auth_header: "Authorization",
    token_hint: "S3 / R2 Secret Access Key",
    sample_endpoints: [],
  },
  {
    id: "google_drive",
    name: "Google Drive",
    category: "storage",
    description: "Connect Google Drive (OAuth Access Token or Refresh Token) to store and restore CrossPanel backups.",
    default_base_url: "https://www.googleapis.com/drive/v3",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "Google OAuth Access Token (or Refresh Token with Client ID & Secret)",
    sample_endpoints: [{ label: "Drive Quota & Account", method: "GET", path: "/about?fields=user,storageQuota" }],
  },
  {
    id: "onedrive",
    name: "Microsoft OneDrive",
    category: "storage",
    description: "Connect Microsoft OneDrive via Microsoft Graph API for automated off-site backups.",
    default_base_url: "https://graph.microsoft.com/v1.0",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "Microsoft Graph OAuth Access Token (or Refresh Token)",
    sample_endpoints: [{ label: "Drive Info", method: "GET", path: "/me/drive" }],
  },
  {
    id: "nextcloud",
    name: "Nextcloud (WebDAV)",
    category: "storage",
    description: "Connect self-hosted Nextcloud via WebDAV using your username and an App Password.",
    default_base_url: "https://cloud.example.com",
    auth_type: "basic",
    auth_header: "Authorization",
    token_hint: "Nextcloud App Password",
    sample_endpoints: [],
  },
  {
    id: "custom",
    name: "Custom Cloud / REST API",
    category: "custom",
    description: "Connect any external HTTP/HTTPS REST endpoint.",
    default_base_url: "https://",
    auth_type: "bearer",
    auth_header: "Authorization",
    token_hint: "Bearer token or API key",
    sample_endpoints: [{ label: "Root Check", method: "GET", path: "/" }],
  },
];

const defaultCapabilities: CloudCapabilityFeature[] = [
  {
    id: "service",
    label: "Services & Daemons",
    description: "Start, stop, restart, or inspect Nginx, Apache, PHP-FPM, MariaDB, Redis, and host services.",
    actions: ["restart", "start", "stop", "status", "list"],
    requires_target: true,
    target_label: "Service name (e.g. nginx, mariadb)",
    targets: [
      { value: "nginx", label: "Nginx Web Server" },
      { value: "mariadb", label: "MariaDB Server" },
      { value: "php-fpm", label: "PHP-FPM Runtime" },
      { value: "redis", label: "Redis Cache" },
    ],
  },
  {
    id: "docker",
    label: "Docker Containers",
    description: "Control containers, stream logs, inspect status, or prune unused Docker volumes.",
    actions: ["restart", "start", "stop", "logs", "status", "list", "prune_volumes"],
    requires_target: true,
    target_label: "Container name or ID",
    targets: [],
  },
  {
    id: "website",
    label: "Websites & SSL",
    description: "Toggle website status, issue SSL certificates, or inspect configured virtual hosts.",
    actions: ["toggle", "start", "stop", "issue_ssl", "status", "list"],
    requires_target: true,
    target_label: "Website domain",
    targets: [],
  },
  {
    id: "database",
    label: "Databases & Backups",
    description: "Trigger instant database snapshot backups or control SQL/NoSQL database engines.",
    actions: ["backup", "list", "start", "stop", "restart"],
    requires_target: true,
    target_label: "Database or engine name",
    targets: [],
  },
  {
    id: "deploy",
    label: "Deployed Apps",
    description: "Start, stop, or restart deployed native/Docker apps.",
    actions: ["restart", "start", "stop", "list"],
    requires_target: true,
    target_label: "App name or ID",
    targets: [],
  },
  {
    id: "tunnel",
    label: "Network Tunnels",
    description: "List or stop Cloudflare/ngrok ingress tunnels.",
    actions: ["list", "stop"],
    requires_target: false,
    target_label: "Tunnel ID or name",
    targets: [],
  },
  {
    id: "firewall",
    label: "Host Firewall",
    description: "Inspect firewall rules, open ports, or remove rules.",
    actions: ["list", "add", "delete"],
    requires_target: false,
    target_label: "Port or rule name",
    targets: [],
  },
  {
    id: "automation",
    label: "Jenkins & Ansible",
    description: "Trigger CI/CD Jenkins builds or execute Ansible provisioning playbooks.",
    actions: ["trigger_jenkins", "run_playbook", "list"],
    requires_target: true,
    target_label: "Jenkins job or Ansible playbook name",
    targets: [],
  },
  {
    id: "ftp",
    label: "Local FTP Server",
    description: "Check FTP daemon status, start, or stop the built-in FTP server.",
    actions: ["status", "start", "stop"],
    requires_target: false,
    target_label: "Optional host/port",
    targets: [],
  },
  {
    id: "system",
    label: "System Telemetry",
    description: "Capture host CPU/RAM/disk status, hardware diagnostics, or top active processes.",
    actions: ["status", "hardware", "processes"],
    requires_target: false,
    target_label: "No target required",
    targets: [],
  },
];

function providerIcon(category?: string, id?: string) {
  if (id === "crosspanel" || category === "panel") return Layers;
  if (category === "dns") return Globe;
  if (category === "git") return FolderGit2;
  if (category === "paas") return Rocket;
  if (category === "notify") return Bell;
  if (category === "compute") return Server;
  return Cloud;
}

interface ConsoleHistoryEntry {
  method: string;
  path: string;
  status_code: number;
  latency_ms: number;
  conn_id: number;
  at: string;
}

export function CloudWorkspace() {
  const [tab, setTab] = useState<Tab>("Connections");
  const [providers, setProviders] = useState<CloudProviderPreset[]>(defaultPresets);
  const [capabilities, setCapabilities] = useState<CloudCapabilityFeature[]>(defaultCapabilities);
  const [connections, setConnections] = useState<CloudConnectionItem[]>([]);
  const [loading, setLoading] = useState(!isTestMode);

  // Connections filter & search
  const [providerCategory, setProviderCategory] = useState<string>("all");
  const [providerSearch, setProviderSearch] = useState("");

  // Add / Edit connection modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState<CloudConnectionPayload>({
    name: "",
    provider: "crosspanel",
    base_url: "http://127.0.0.1:8000/api",
    auth_type: "bearer",
    auth_header: "Authorization",
    api_token: "",
    region: "",
    meta: {},
  });

  // Remote Resources & Actions
  const [selectedConnId, setSelectedConnId] = useState<number | null>(null);
  const [resources, setResources] = useState<CloudResourceItem[]>([]);
  const [resourceSearch, setResourceSearch] = useState("");
  const [resourceKindFilter, setResourceKindFilter] = useState("all");
  const [remoteExtra, setRemoteExtra] = useState<{
    system_status?: {
      cpu_percent?: number;
      ram_percent?: number;
      disk_percent?: number;
      hostname?: string;
      platform_system?: string;
    };
    raw_response?: unknown;
  }>({});
  const [loadingResources, setLoadingResources] = useState(false);
  const [testingId, setTestingId] = useState<number | null>(null);
  const [busyTarget, setBusyTarget] = useState<string | null>(null);

  // Cloudflare DNS dialog
  const [dnsTarget, setDnsTarget] = useState<{ connId: number; zoneId: string; zoneName: string } | null>(null);
  const [dnsRecordType, setDnsRecordType] = useState<"A" | "AAAA" | "CNAME" | "TXT">("A");
  const [dnsDomain, setDnsDomain] = useState("");
  const [dnsIp, setDnsIp] = useState("");
  const [dnsProxied, setDnsProxied] = useState(true);

  // Universal API Console
  const [reqMethod, setReqMethod] = useState("GET");
  const [reqPath, setReqPath] = useState("/system/status");
  const [reqHeadersJson, setReqHeadersJson] = useState("");
  const [reqBody, setReqBody] = useState("");
  const [reqRunning, setReqRunning] = useState(false);
  const [reqResult, setReqResult] = useState<{
    status_code: number;
    latency_ms: number;
    url: string;
    data: unknown;
    error?: string;
  } | null>(null);
  const [reqHistory, setReqHistory] = useState<ConsoleHistoryEntry[]>([]);

  // Webhooks & Task History
  const [cloudTasks, setCloudTasks] = useState<QueueTask[]>([]);
  const [taskStatusFilter, setTaskStatusFilter] = useState<string>("all");
  const [taskSearch, setTaskSearch] = useState<string>("");
  const [webhooks, setWebhooks] = useState<CloudWebhookItem[]>([]);
  const [localSites, setLocalSites] = useState<WebsiteItem[]>([]);
  const [editingHookId, setEditingHookId] = useState<number | null>(null);
  const [hookForm, setHookForm] = useState({
    name: "",
    feature: "service",
    action: "restart",
    target: "nginx",
    secret: "",
  });
  const [creatingHook, setCreatingHook] = useState(false);
  const [snippetLang, setSnippetLang] = useState<"curl" | "fetch" | "python">("curl");

  // Google Drive OAuth 2.0 state
  const [gdriveOAuth, setGdriveOAuth] = useState<GoogleDriveOAuthConfig>({
    configured: false,
    client_id: "",
    has_secret: false,
    callback_path: "/api/cloud/storage/oauth/callback/google_drive",
  });
  const [gdriveLoginBusy, setGdriveLoginBusy] = useState(false);

  // Remote CrossPanel Node direct sign-in state
  const [cpRemoteUser, setCpRemoteUser] = useState("admin");
  const [cpRemotePass, setCpRemotePass] = useState("");
  const [cpRemoteOtp, setCpRemoteOtp] = useState("");
  const [cpRemoteNeeds2fa, setCpRemoteNeeds2fa] = useState(false);
  const [cpLoginBusy, setCpLoginBusy] = useState(false);

  const loadAll = async () => {
    if (isTestMode) return;
    try {
      const [provRes, capRes, connRes, taskRes, hookRes, sitesRes, gdOAuthRes] = await Promise.allSettled([
        cloudApi.getProviders(),
        cloudApi.getCapabilities(),
        cloudApi.listConnections(),
        tasksApi.list(),
        cloudApi.listWebhooks(),
        websiteApi.list(),
        cloudApi.getGoogleDriveOAuthConfig(),
      ]);
      if (provRes.status === "fulfilled" && Array.isArray(provRes.value)) {
        setProviders(provRes.value);
      }
      if (capRes.status === "fulfilled" && Array.isArray(capRes.value?.features) && capRes.value.features.length > 0) {
        setCapabilities(capRes.value.features);
      }
      if (connRes.status === "fulfilled" && Array.isArray(connRes.value)) {
        setConnections(connRes.value);
        if (!selectedConnId && connRes.value.length > 0 && connRes.value[0]) {
          setSelectedConnId(connRes.value[0].id);
        }
      }
      if (taskRes.status === "fulfilled" && Array.isArray(taskRes.value?.tasks)) {
        setCloudTasks(
          taskRes.value.tasks.filter(
            (t) =>
              t.category === "cloud" ||
              String(t.title || "").toLowerCase().includes("cloud") ||
              String(t.title || "").toLowerCase().includes("webhook") ||
              String(t.title || "").toLowerCase().includes("panel feature")
          )
        );
      }
      if (hookRes.status === "fulfilled" && Array.isArray(hookRes.value)) {
        setWebhooks(hookRes.value);
      }
      if (sitesRes.status === "fulfilled" && Array.isArray(sitesRes.value)) {
        setLocalSites(sitesRes.value);
      }
      if (gdOAuthRes.status === "fulfilled" && gdOAuthRes.value) {
        setGdriveOAuth(gdOAuthRes.value);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || isTestMode) return;
    const onMessage = (event: MessageEvent) => {
      const data = event.data as {
        type?: string;
        provider?: string;
        success?: boolean;
        email?: string;
        display_name?: string;
        error?: string;
      } | null;
      if (!data || data.type !== "crosspanel-cloud-oauth") return;
      if (data.success) {
        toast.success(`Signed in to Google Drive${data.email ? ` as ${data.email}` : ""}`);
        setModalOpen(false);
        broadcastSync("cloud", "google_drive_oauth");
        void loadAll();
      } else {
        toast.error(data.error || "Google Drive sign-in failed");
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  const handleGoogleDriveSignIn = async (opts?: { connId?: number | null }) => {
    if (isTestMode) {
      toast.info("Google Drive OAuth login");
      return;
    }
    const clientId = String(form.meta?.["client_id"] || gdriveOAuth.client_id || "").trim();
    const clientSecret = String(form.meta?.["client_secret"] || "").trim();
    if (!clientId || (!clientSecret && !gdriveOAuth.has_secret)) {
      toast.error("Enter your Google OAuth Client ID and Client Secret first.");
      return;
    }
    setGdriveLoginBusy(true);
    try {
      const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:5173";
      const res = await cloudApi.startGoogleDriveOAuth({
        redirect_origin: origin,
        client_id: clientId,
        ...(clientSecret ? { client_secret: clientSecret } : {}),
        connection_name: form.name.trim(),
        folder_id: String(form.meta?.["folder_id"] || "").trim(),
        folder_name: String(form.meta?.["folder_name"] || "CrossPanelBackups").trim() || "CrossPanelBackups",
        conn_id: opts?.connId ?? editingId ?? null,
      });
      const popup = window.open(
        res.authorize_url,
        "crosspanel_google_drive_oauth",
        "width=560,height=720,menubar=no,toolbar=no"
      );
      if (!popup) {
        toast.error("Popup blocked by browser. Please allow popups for Google Drive sign-in.");
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to start Google Drive OAuth");
    } finally {
      setGdriveLoginBusy(false);
    }
  };

  useCrossPanelSync(() => {
    loadAll();
  });

  const selectedConn = connections.find((c) => c.id === selectedConnId) || connections[0] || null;
  const hookFeatureSpec = capabilities.find((f) => f.id === hookForm.feature) || capabilities[0]!;

  // Sync valid actions/targets in Webhook Builder when changing feature
  useEffect(() => {
    if (!hookFeatureSpec) return;
    if (!hookFeatureSpec.actions.includes(hookForm.action)) {
      setHookForm((f) => ({ ...f, action: hookFeatureSpec.actions[0] || "status" }));
    }
  }, [hookForm.feature, capabilities]);

  const loadResources = async (connId: number) => {
    setSelectedConnId(connId);
    setLoadingResources(true);
    setResourceKindFilter("all");
    try {
      const res = await cloudApi.getResources(connId);
      setResources(res.items || []);
      setRemoteExtra(res.extra || {});
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to fetch cloud resources";
      toast.error(detail);
      setResources([]);
      setRemoteExtra({});
    } finally {
      setLoadingResources(false);
    }
  };

  const openAddModal = (preset?: CloudProviderPreset) => {
    const p = preset || providers[0] || defaultPresets[0]!;
    setEditingId(null);
    setCpRemoteUser("admin");
    setCpRemotePass("");
    setCpRemoteOtp("");
    setCpRemoteNeeds2fa(false);
    setForm({
      name: p.name,
      provider: p.id,
      base_url: p.default_base_url,
      auth_type: p.auth_type,
      auth_header: p.auth_header,
      api_token: "",
      region: "",
      meta: {},
    });
    setModalOpen(true);
  };

  const openEditModal = (c: CloudConnectionItem) => {
    setEditingId(c.id);
    setCpRemoteUser(String(c.meta?.["remote_username"] || "admin"));
    setCpRemotePass("");
    setCpRemoteOtp("");
    setCpRemoteNeeds2fa(false);
    const normalizedAuthType =
      c.provider === "cloudflare" && c.auth_header.trim().toLowerCase() === "authorization" && c.auth_type === "api_key"
        ? "bearer"
        : c.auth_type;
    setForm({
      name: c.name,
      provider: c.provider,
      base_url: c.base_url,
      auth_type: normalizedAuthType,
      auth_header: c.auth_header,
      api_token: "",
      region: c.region,
      meta: c.meta ? { ...c.meta } : {},
    });
    setModalOpen(true);
  };

  const handleCrossPanelRemoteLogin = async () => {
    const baseUrl = form.base_url.trim();
    const username = cpRemoteUser.trim();
    const password = cpRemotePass;
    if (!baseUrl) {
      toast.error("Enter the Remote CrossPanel Base API URL first.");
      return;
    }
    if (!username || !password) {
      toast.error("Enter the remote CrossPanel username and password.");
      return;
    }
    setCpLoginBusy(true);
    try {
      const res = await cloudApi.loginRemoteCrossPanel({
        base_url: baseUrl,
        username,
        password,
        ...(cpRemoteOtp.trim() ? { otp_code: cpRemoteOtp.trim() } : {}),
        conn_id: editingId,
        ...(form.name.trim() ? { name: form.name.trim() } : {}),
        ...(form.region !== undefined ? { region: form.region } : {}),
      });
      if (res.requires_2fa) {
        setCpRemoteNeeds2fa(true);
        toast.info(res.message || "Enter the 6-digit 2FA code from your authenticator app.");
        return;
      }
      if (res.success && res.access_token) {
        setCpRemotePass("");
        setCpRemoteOtp("");
        setCpRemoteNeeds2fa(false);
        if (res.connection && editingId !== null) {
          setConnections((prev) => prev.map((c) => (c.id === editingId ? res.connection! : c)));
          broadcastSync("cloud", "updated");
          toast.success(res.message || "Signed in and saved remote CrossPanel token");
          setModalOpen(false);
        } else {
          setForm((f) => ({
            ...f,
            base_url: res.base_url || f.base_url,
            auth_type: "bearer",
            auth_header: "Authorization",
            api_token: res.access_token || "",
            meta: {
              ...(f.meta || {}),
              remote_username: res.user?.username || username,
            },
          }));
          toast.success(res.message ? `${res.message} Click Save Connection to finish.` : "Signed in! Click Save Connection to finish.");
        }
      } else {
        toast.error(res.message || "Remote CrossPanel sign-in failed");
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Remote CrossPanel sign-in failed");
    } finally {
      setCpLoginBusy(false);
    }
  };

  const handleSaveConnection = async (e: FormEvent) => {
    e.preventDefault();
    if (form.provider === "crosspanel" && /^https?:\/\//i.test((form.api_token || "").trim())) {
      toast.error("API Token looks like a URL instead of a credential. Sign in above or paste a valid JWT / cp_live_ API key.");
      return;
    }
    try {
      if (editingId !== null) {
        const updated = await cloudApi.updateConnection(editingId, form);
        setConnections((prev) => prev.map((c) => (c.id === editingId ? updated : c)));
        broadcastSync("cloud", "updated");
        toast.success(`Updated ${updated.name}`);
      } else {
        const created = await cloudApi.createConnection(form);
        setConnections((prev) => [created, ...prev]);
        setSelectedConnId(created.id);
        broadcastSync("cloud", "created");
        toast.success(`Connected profile ${created.name} saved`);
      }
      setModalOpen(false);
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to save connection";
      toast.error(detail);
    }
  };

  const handleTest = async (id: number) => {
    setTestingId(id);
    try {
      const res = await cloudApi.testConnection(id);
      setConnections((prev) => prev.map((c) => (c.id === id ? res.connection : c)));
      if (res.success) {
        toast.success(res.connection?.last_message || `Verified (${res.status_code} · ${res.latency_ms} ms)`);
      } else {
        toast.error(res.error || res.connection?.last_message || `Connection returned HTTP ${res.status_code}`);
      }
      await loadAll();
    } catch (err: any) {
      toast.error(err?.message || "Verification failed");
    } finally {
      setTestingId(null);
    }
  };

  const handleDelete = async (c: CloudConnectionItem) => {
    const confirmed = await confirmAction({
      title: `Remove Cloud Connection "${c.name}"?`,
      description: `Confirm permanently deleting the "${c.name}" (${c.provider}) connection profile and its stored credentials from CrossPanel.`,
      target: `${c.name} (${c.provider})`,
      category: "Cloud Profile Removal",
      impact: "Linked tunnels, DNS sync, backup destinations, and remote node controls relying on this connection will stop working.",
      tone: "danger",
      confirmLabel: "Yes, Remove Connection",
    });
    if (!confirmed) return;
    try {
      await cloudApi.deleteConnection(c.id);
      setConnections((prev) => prev.filter((item) => item.id !== c.id));
      broadcastSync("cloud", "deleted");
      toast.success(`Cloud connection "${c.name}" removed.`);
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete connection.");
    }
  };

  const handleAction = async (connId: number, item: CloudResourceItem, action: string) => {
    if (action === "point_website_dns") {
      setDnsTarget({ connId, zoneId: item.id, zoneName: item.name });
      setDnsRecordType("A");
      setDnsDomain(item.name);
      setDnsIp("");
      setDnsProxied(true);
      return;
    }
    const readOnlyActions = new Set(["inspect_dns", "inspect_actions", "status", "list", "inspect"]);
    if (!readOnlyActions.has(action)) {
      const lower = action.toLowerCase();
      const isDanger = ["shutdown", "power_off", "destroy", "delete", "stop", "purge_cache", "terminate"].some((k) =>
        lower.includes(k)
      );
      const actionLabel = action.replace(/_/g, " ");
      const confirmed = await confirmAction({
        title: `Execute "${actionLabel}" on "${item.name}"?`,
        description: `Confirm dispatching remote cloud action "${actionLabel}" against resource "${item.name}" (${item.kind}).`,
        target: `${item.name} (${item.kind})`,
        category: "Remote Cloud Action",
        impact: isDanger
          ? "This remote cloud operation can cause immediate service downtime, cache invalidation, or irreversible state changes on the provider."
          : "This operation will be executed immediately via the connected cloud provider API.",
        tone: isDanger ? "danger" : "warning",
        confirmLabel: `Yes, Execute ${actionLabel}`,
      });
      if (!confirmed) return;
    }
    setBusyTarget(`${item.id}:${action}`);
    try {
      const res = await cloudApi.executeAction(connId, {
        action,
        target_id: item.id,
        params: {
          kind: item.kind,
          clone_url: item.clone_url,
          branch: item.branch,
        },
      });
      if (res.success) {
        toast.success(res.message);
        if ((action === "inspect_dns" || action === "inspect_actions" || action === "send_alert") && res.data) {
          setRemoteExtra((prev) => ({ ...prev, raw_response: res.data }));
        } else {
          await loadResources(connId);
        }
      } else {
        toast.error(res.message);
      }
      await loadAll();
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Action failed";
      toast.error(detail);
    } finally {
      setBusyTarget(null);
    }
  };

  const handleSendDnsRecord = async (e: FormEvent) => {
    e.preventDefault();
    if (!dnsTarget) return;
    setBusyTarget(`${dnsTarget.zoneId}:dns`);
    try {
      const res = await cloudApi.executeAction(dnsTarget.connId, {
        action: "point_website_dns",
        target_id: dnsTarget.zoneId,
        params: {
          record_type: dnsRecordType,
          domain: dnsDomain.trim(),
          ip: dnsIp.trim(),
          content: dnsIp.trim(),
          proxied: dnsProxied,
        },
      });
      if (res.success) {
        toast.success(res.message);
        setDnsTarget(null);
      } else {
        toast.error(res.message);
      }
      await loadAll();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to create DNS record");
    } finally {
      setBusyTarget(null);
    }
  };

  const handleRunUniversalApi = async (e: FormEvent) => {
    e.preventDefault();
    if (!selectedConn) {
      toast.error("Select or create a Cloud Connection first.");
      return;
    }
    let parsedBody: unknown = undefined;
    if (reqBody.trim() && reqMethod !== "GET") {
      try {
        parsedBody = JSON.parse(reqBody);
      } catch {
        toast.error("Request JSON body is invalid.");
        return;
      }
    }
    let parsedHeaders: Record<string, string> | undefined = undefined;
    if (reqHeadersJson.trim()) {
      try {
        const obj = JSON.parse(reqHeadersJson);
        if (obj && typeof obj === "object" && !Array.isArray(obj)) {
          parsedHeaders = obj as Record<string, string>;
        } else {
          toast.error("Headers must be a JSON object.");
          return;
        }
      } catch {
        toast.error("Custom headers JSON is invalid.");
        return;
      }
    }
    if (["POST", "PUT", "PATCH", "DELETE"].includes(reqMethod.toUpperCase())) {
      const confirmed = await confirmAction({
        title: `Send ${reqMethod.toUpperCase()} Request to ${selectedConn.name}?`,
        description: `Confirm executing an authenticated ${reqMethod.toUpperCase()} API call to "${reqPath.trim() || "/"}" on "${selectedConn.name}".`,
        target: `${reqMethod.toUpperCase()} ${reqPath.trim() || "/"}`,
        category: "Cloud API Execution",
        impact:
          reqMethod.toUpperCase() === "DELETE"
            ? "DELETE requests can permanently remove remote resources on the target server or cloud provider."
            : "This API request may modify remote server state, trigger jobs, or alter cloud resources.",
        tone: reqMethod.toUpperCase() === "DELETE" ? "danger" : "warning",
        confirmLabel: `Yes, Send ${reqMethod.toUpperCase()}`,
      });
      if (!confirmed) return;
    }
    setReqRunning(true);
    try {
      const res = await cloudApi.sendRequest(selectedConn.id, {
        method: reqMethod,
        path: reqPath.trim(),
        ...(parsedHeaders ? { headers: parsedHeaders } : {}),
        ...(parsedBody !== undefined ? { body: parsedBody } : {}),
      });
      setReqResult(res);
      setReqHistory((prev) => [
        {
          method: reqMethod,
          path: reqPath.trim() || "/",
          status_code: res.status_code,
          latency_ms: res.latency_ms,
          conn_id: selectedConn.id,
          at: new Date().toLocaleTimeString(),
        },
        ...prev.slice(0, 7),
      ]);
      if (res.success) toast.success(`HTTP ${res.status_code} (${res.latency_ms} ms)`);
      else toast.error(res.error || `HTTP ${res.status_code}`);
      await loadAll();
    } catch (err: any) {
      toast.error(err?.message || "API request failed");
    } finally {
      setReqRunning(false);
    }
  };

  const handleSaveWebhook = async (e: FormEvent) => {
    e.preventDefault();
    setCreatingHook(true);
    try {
      if (editingHookId !== null) {
        const updated = await cloudApi.updateWebhook(editingHookId, hookForm);
        setWebhooks((prev) => prev.map((w) => (w.id === editingHookId ? updated : w)));
        setEditingHookId(null);
        setHookForm({ name: "", feature: "service", action: "restart", target: "nginx", secret: "" });
        toast.success(`Webhook updated: ${updated.name}`);
      } else {
        const created = await cloudApi.createWebhook(hookForm);
        setWebhooks((prev) => [created, ...prev]);
        setHookForm({ name: "", feature: "service", action: "restart", target: "nginx", secret: "" });
        toast.success(`Webhook created: ${created.name}`);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to save webhook");
    } finally {
      setCreatingHook(false);
    }
  };

  const buildWebhookSnippet = (h: CloudWebhookItem, lang: "curl" | "fetch" | "python") => {
    const fullUrl = typeof window !== "undefined" ? `${window.location.origin}${h.trigger_url}` : h.trigger_url;
    if (lang === "curl") {
      return h.has_secret
        ? `curl -X POST "${fullUrl}" -H "X-Webhook-Secret: YOUR_SECRET"`
        : `curl -X POST "${fullUrl}"`;
    }
    if (lang === "fetch") {
      return `await fetch("${fullUrl}", {\n  method: "POST",${
        h.has_secret ? `\n  headers: { "X-Webhook-Secret": "YOUR_SECRET" },` : ""
      }\n});`;
    }
    return `import requests\nrequests.post("${fullUrl}"${
      h.has_secret ? `, headers={"X-Webhook-Secret": "YOUR_SECRET"}` : ""
    })`;
  };

  const filteredProviders = useMemo(() => {
    const q = providerSearch.trim().toLowerCase();
    return providers.filter((p) => {
      const catOk = providerCategory === "all" || (p.category || "custom") === providerCategory;
      const searchOk = !q || p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q) || p.id.toLowerCase().includes(q);
      return catOk && searchOk;
    });
  }, [providers, providerCategory, providerSearch]);

  const resourceKinds = useMemo(() => ["all", ...Array.from(new Set(resources.map((r) => r.kind)))], [resources]);

  const filteredResources = useMemo(() => {
    const q = resourceSearch.trim().toLowerCase();
    return resources.filter((item) => {
      const kindOk = resourceKindFilter === "all" || item.kind === resourceKindFilter;
      const qOk = !q || item.name.toLowerCase().includes(q) || item.detail.toLowerCase().includes(q) || item.status.toLowerCase().includes(q);
      return kindOk && qOk;
    });
  }, [resources, resourceKindFilter, resourceSearch]);

  const filteredTasks = useMemo(() => {
    const q = taskSearch.trim().toLowerCase();
    return cloudTasks.filter((t) => {
      const stOk = taskStatusFilter === "all" || t.status === taskStatusFilter;
      const text = `${t.title || ""} ${(t.logs || []).join(" ")}`.toLowerCase();
      return stOk && (!q || text.includes(q));
    });
  }, [cloudTasks, taskStatusFilter, taskSearch]);

  const selectedConnPreset = useMemo(
    () => (selectedConn ? providers.find((p) => p.id === selectedConn.provider) : providers[0]),
    [selectedConn, providers]
  );

  const healthyCount = connections.filter((c) => c.status === "connected").length;
  const activeHooksCount = webhooks.filter((w) => w.enabled).length;
  const totalHookRuns = webhooks.reduce((acc, w) => acc + (w.run_count || 0), 0);

  return (
    <>
      <PageHeader
        title="Cloud Connect & Automation Hub"
        desc="Link external Cloud APIs, bridge remote CrossPanel servers, expose authenticated inbound webhooks, and orchestrate every panel feature."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={loadAll}>
              <RefreshCw className="mr-1 h-3.5 w-3.5" />
              Refresh
            </Button>
            <Btn type="button" onClick={() => openAddModal()} className="h-9 px-3.5 text-xs">
              <Plus className="h-4 w-4" />
              Connect Cloud / API
            </Btn>
          </div>
        }
      />

      {/* Interactive Telemetry KPI Bar */}
      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button
          type="button"
          onClick={() => setTab("Connections")}
          className="glass group rounded-2xl p-4 text-left transition hover:border-cyan/60"
        >
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Cloud Connections</span>
            <Cloud className="h-4 w-4 text-cyan transition group-hover:scale-110" />
          </div>
          <p className="mt-2 font-display text-2xl font-bold text-cyan">{connections.length}</p>
          <p className="mt-0.5 text-[11px] text-success">{healthyCount} verified healthy</p>
        </button>

        <button
          type="button"
          onClick={() => setTab("Panel Control")}
          className="glass group rounded-2xl p-4 text-left transition hover:border-cyan/60"
        >
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Panel Feature Bridge</span>
            <Sliders className="h-4 w-4 text-violet transition group-hover:scale-110" />
          </div>
          <p className="mt-2 font-display text-2xl font-bold">{capabilities.length}</p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">{providers.length} cloud provider presets</p>
        </button>

        <button
          type="button"
          onClick={() => setTab("Webhooks & Triggers")}
          className="glass group rounded-2xl p-4 text-left transition hover:border-cyan/60"
        >
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Inbound Webhooks</span>
            <Webhook className="h-4 w-4 text-success transition group-hover:scale-110" />
          </div>
          <p className="mt-2 font-display text-2xl font-bold text-success">
            {activeHooksCount}
            <span className="text-sm font-normal text-muted-foreground"> / {webhooks.length}</span>
          </p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">{totalHookRuns} total webhook runs</p>
        </button>

        <button
          type="button"
          onClick={() => setTab("Task History")}
          className="glass group rounded-2xl p-4 text-left transition hover:border-cyan/60"
        >
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>Cloud Task Queue</span>
            <ListChecks className="h-4 w-4 text-warning transition group-hover:scale-110" />
          </div>
          <p className="mt-2 font-display text-2xl font-bold">{cloudTasks.length}</p>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            {cloudTasks.filter((t) => t.status === "failed").length} failed · live queue
          </p>
        </button>
      </div>

      {/* Tab Navigation Bar */}
      <div className="glass mb-6 flex flex-wrap gap-1 rounded-2xl p-1.5">
        {tabs.map((t) => {
          const badge =
            t === "Connections"
              ? connections.length
              : t === "Webhooks & Triggers"
              ? webhooks.length
              : t === "Task History"
              ? cloudTasks.length
              : null;
          return (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              className={cn(
                "flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-all",
                tab === t
                  ? "bg-gradient-primary text-primary-foreground shadow-glow"
                  : "text-muted-foreground hover:bg-secondary/70 hover:text-foreground"
              )}
            >
              {t}
              {badge !== null && (
                <span
                  className={cn(
                    "rounded-full px-1.5 py-0.5 font-mono text-[10px]",
                    tab === t ? "bg-background/20 text-primary-foreground" : "bg-secondary text-muted-foreground"
                  )}
                >
                  {badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* ── TAB 1: CONNECTIONS & PRESETS ── */}
      {tab === "Connections" && (
        <div className="space-y-6">
          <Panel
            title="Provider Directory"
            icon={Sparkles}
            action={
              <div className="relative w-56">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  value={providerSearch}
                  onChange={(e) => setProviderSearch(e.target.value)}
                  placeholder="Search providers..."
                  className={`${inputCls} h-8 pl-8 text-xs`}
                />
              </div>
            }
          >
            <div className="mb-4 flex flex-wrap gap-1.5">
              {Object.entries(categoryMeta).map(([catKey, meta]) => (
                <button
                  key={catKey}
                  type="button"
                  onClick={() => setProviderCategory(catKey)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-xs font-medium transition",
                    providerCategory === catKey
                      ? "border-cyan/60 bg-cyan/15 text-cyan"
                      : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                  )}
                >
                  {meta.label}
                </button>
              ))}
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {filteredProviders.map((p) => {
                const Icon = providerIcon(p.category, p.id);
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => openAddModal(p)}
                    className="group flex flex-col items-start gap-2.5 rounded-xl border border-border bg-secondary/35 p-4 text-left transition hover:border-cyan/60 hover:bg-secondary/65"
                  >
                    <div className="flex w-full items-center gap-3">
                      <div className="grid size-12 shrink-0 place-items-center rounded-xl border border-border/60 bg-card/80 p-1 transition-colors group-hover:border-cyan/50">
                        <SkillIcon name={p.id} size={38} fallbackIcon={Icon} alt={`${p.name} logo`} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-display text-sm font-semibold transition-colors group-hover:text-cyan">
                            {p.name}
                          </span>
                          <Plus className="h-4 w-4 shrink-0 text-muted-foreground opacity-0 transition group-hover:text-cyan group-hover:opacity-100" />
                        </div>
                        <span className="text-[11px] font-medium text-muted-foreground">
                          {categoryMeta[p.category || "custom"]?.label || "Cloud API"}
                        </span>
                      </div>
                    </div>
                    <p className="line-clamp-2 text-xs text-muted-foreground">{p.description}</p>
                    <div className="mt-auto flex w-full items-center justify-between pt-1 text-[11px] font-mono text-muted-foreground">
                      <span className="truncate">{p.default_base_url.replace(/^https?:\/\//, "")}</span>
                      <span className="rounded bg-card px-1.5 py-0.5 uppercase">{p.auth_type}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </Panel>

          <Panel title="Configured Cloud Profiles" icon={PlugZap}>
            {loading ? (
              <p className="py-10 text-center text-sm text-muted-foreground">Loading cloud connections...</p>
            ) : connections.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border p-10 text-center">
                <PlugZap className="mx-auto mb-3 h-8 w-8 text-muted-foreground" />
                <p className="text-sm font-medium">No cloud or remote API connections yet</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Pick any provider card above or click "Connect Cloud / API" to add your first integration.
                </p>
              </div>
            ) : (
              <div className="grid gap-4 lg:grid-cols-2">
                {connections.map((c) => {
                  const preset = providers.find((p) => p.id === c.provider);
                  const Icon = providerIcon(preset?.category, c.provider);
                  return (
                    <article
                      key={c.id}
                      className="flex flex-col justify-between rounded-xl border border-border bg-secondary/35 p-5 transition hover:border-cyan/40"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-3">
                          <div className="flex min-w-0 items-start gap-3">
                            <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-border/60 bg-card/80 p-1">
                              <SkillIcon name={c.provider} size={34} fallbackIcon={Icon} alt={`${c.name} logo`} />
                            </div>
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <h3 className="truncate font-display font-semibold">{c.name}</h3>
                                <Pill tone="primary">{c.provider}</Pill>
                                {c.region && <Pill tone="muted">{c.region}</Pill>}
                              </div>
                              <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{c.base_url}</p>
                            </div>
                          </div>
                          <Pill tone={c.status === "connected" ? "success" : c.status === "error" ? "danger" : "warning"}>
                            {c.status === "connected" ? "Connected" : c.status === "error" ? "Error" : "Pending"}
                          </Pill>
                        </div>

                        <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                          <span className="rounded-md bg-card px-2 py-0.5 font-mono">
                            {c.auth_type} · {c.auth_header}
                          </span>
                          {c.masked_token && (
                            <span className="flex items-center gap-1 font-mono">
                              <KeyRound className="h-3 w-3 text-cyan" />
                              {c.masked_token}
                            </span>
                          )}
                          {Boolean(c.meta?.["account_id"]) && (
                            <span className="rounded-md border border-cyan/25 bg-cyan/10 px-2 py-0.5 font-mono text-[11px] text-cyan">
                              Account: {String(c.meta["account_id"])}
                            </span>
                          )}
                        </div>
                        {c.last_message && (
                          <p
                            className={cn(
                              "mt-2.5 rounded-lg px-2.5 py-1.5 text-xs",
                              c.status === "error"
                                ? "border border-destructive/30 bg-destructive/10 text-destructive"
                                : "bg-card/60 text-muted-foreground"
                            )}
                          >
                            {c.last_message}
                          </p>
                        )}
                      </div>

                      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3">
                        <Button size="sm" variant="outline" disabled={testingId === c.id} onClick={() => handleTest(c.id)}>
                          {testingId === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Activity className="h-3.5 w-3.5" />}
                          Verify
                        </Button>
                        <Button
                          size="sm"
                          onClick={() => {
                            setTab("Remote Control");
                            loadResources(c.id);
                          }}
                        >
                          <Server className="h-3.5 w-3.5" />
                          Resources
                        </Button>
                        {!isTestMode && (c.provider === "cloudflare" || c.provider === "digitalocean") && (
                          <Button asChild size="sm" variant="outline">
                            <Link
                              to="/dns"
                              onClick={() => {
                                try {
                                  sessionStorage.setItem("cp_dns_target_conn", String(c.id));
                                } catch {
                                  // ignore storage restriction
                                }
                              }}
                            >
                              <Globe className="h-3.5 w-3.5" />
                              Full DNS
                            </Link>
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setSelectedConnId(c.id);
                            const sample = preset?.sample_endpoints?.[0];
                            if (sample) {
                              setReqMethod(sample.method);
                              setReqPath(sample.path);
                              setReqBody(sample.body ? JSON.stringify(sample.body, null, 2) : "");
                            }
                            setTab("API Console");
                          }}
                        >
                          <Terminal className="h-3.5 w-3.5" />
                          Console
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => openEditModal(c)}>
                          <Pencil className="h-3.5 w-3.5" />
                          Edit
                        </Button>
                        <Button
                          size="icon"
                          variant="ghost"
                          className="ml-auto text-destructive"
                          onClick={() => handleDelete(c)}
                          aria-label={`Delete ${c.name}`}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </Panel>
        </div>
      )}

      {/* ── TAB 2: PANEL CONTROL BRIDGE ── */}
      {tab === "Panel Control" && (
        <CloudPanelControl
          capabilities={capabilities}
          connections={connections}
          onRefreshParent={loadAll}
          onSaveWebhook={(preset) => {
            setEditingHookId(null);
            setHookForm({ ...preset, secret: "" });
            setTab("Webhooks & Triggers");
            toast.info("Prefilled webhook builder with this panel command");
          }}
        />
      )}

      {/* ── TAB 3: REMOTE CONTROL ── */}
      {tab === "Remote Control" && (
        <div className="space-y-5">
          <Panel>
            <div className="flex flex-wrap items-center gap-3">
              {selectedConn && (
                <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-border/60 bg-card/80 p-1">
                  <SkillIcon name={selectedConn.provider} size={28} />
                </div>
              )}
              <select
                aria-label="Select cloud connection"
                className={`${inputCls} max-w-xs`}
                value={selectedConn?.id ?? ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  if (id) loadResources(id);
                }}
              >
                <option value="">Choose a connection...</option>
                {connections.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} ({c.provider})
                  </option>
                ))}
              </select>

              {selectedConn && (
                <Button size="sm" disabled={loadingResources} onClick={() => loadResources(selectedConn.id)}>
                  <RefreshCw className={cn("mr-1 h-3.5 w-3.5", loadingResources && "animate-spin")} />
                  Fetch Live Resources
                </Button>
              )}

              {resources.length > 0 && (
                <div className="relative ml-auto min-w-[220px]">
                  <Search className="pointer-events-none absolute left-3 top-3 h-3.5 w-3.5 text-muted-foreground" />
                  <input
                    className={`${inputCls} pl-8 text-xs`}
                    placeholder="Filter resources..."
                    value={resourceSearch}
                    onChange={(e) => setResourceSearch(e.target.value)}
                  />
                </div>
              )}
            </div>

            {resourceKinds.length > 2 && (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {resourceKinds.map((kind) => (
                  <button
                    key={kind}
                    type="button"
                    onClick={() => setResourceKindFilter(kind)}
                    className={cn(
                      "rounded-full border px-3 py-0.5 text-xs font-medium transition",
                      resourceKindFilter === kind
                        ? "border-cyan/60 bg-cyan/15 text-cyan"
                        : "border-border bg-secondary/40 text-muted-foreground"
                    )}
                  >
                    {kind === "all" ? `All (${resources.length})` : kind}
                  </button>
                ))}
              </div>
            )}
          </Panel>

          {remoteExtra.system_status && (
            <div className="grid gap-4 rounded-2xl border border-border bg-card p-5 sm:grid-cols-4 glass">
              <div>
                <div className="text-xs text-muted-foreground">Remote Host</div>
                <div className="mt-1 font-mono text-sm font-semibold">{remoteExtra.system_status.hostname || "Unknown"}</div>
                <div className="mt-0.5 text-[11px] text-muted-foreground">{remoteExtra.system_status.platform_system || "Linux"}</div>
              </div>
              {[
                { label: "CPU Usage", val: Math.round(remoteExtra.system_status.cpu_percent || 0), bar: "bg-cyan" },
                { label: "Memory", val: Math.round(remoteExtra.system_status.ram_percent || 0), bar: "bg-success" },
                { label: "Disk", val: Math.round(remoteExtra.system_status.disk_percent || 0), bar: "bg-warning" },
              ].map((m) => (
                <div key={m.label}>
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>{m.label}</span>
                    <span className="font-mono font-bold text-foreground">{m.val}%</span>
                  </div>
                  <div className="mt-2 h-2 overflow-hidden rounded-full bg-secondary">
                    <div className={cn("h-full rounded-full transition-all", m.bar)} style={{ width: `${Math.min(100, m.val)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          )}

          {loadingResources ? (
            <Panel>
              <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin text-cyan" />
                Querying live cloud API...
              </div>
            </Panel>
          ) : filteredResources.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-border p-12 text-center text-sm text-muted-foreground">
              Select a connection above and click "Fetch Live Resources" to inspect and control remote services, VMs, Cloudflare DNS zones, or repositories.
            </div>
          ) : (
            <Panel className="p-0 overflow-hidden">
              <div className="divide-y divide-border">
                {filteredResources.map((item) => (
                  <div key={`${item.kind}-${item.id}`} className="flex flex-wrap items-center gap-3 p-4 hover:bg-secondary/30 transition">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-display font-medium">{item.name}</span>
                        <Pill tone="muted">{item.kind}</Pill>
                        <Pill tone={item.status === "running" || item.status === "active" || item.status === "started" ? "success" : "warning"}>
                          {item.status}
                        </Pill>
                      </div>
                      {item.detail && <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{item.detail}</p>}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {item.actions.map((act) => (
                        <Button
                          key={act}
                          size="sm"
                          variant={act === "shutdown" || act === "stop" ? "destructive" : "outline"}
                          disabled={busyTarget === `${item.id}:${act}`}
                          onClick={() => selectedConn && handleAction(selectedConn.id, item, act)}
                        >
                          {act === "start" || act === "power_on" ? (
                            <Play className="h-3.5 w-3.5" />
                          ) : act === "stop" || act === "shutdown" ? (
                            <Square className="h-3.5 w-3.5" />
                          ) : act === "send_to_deploy" ? (
                            <Rocket className="h-3.5 w-3.5" />
                          ) : act === "point_website_dns" ? (
                            <Globe className="h-3.5 w-3.5" />
                          ) : act === "purge_cache" ? (
                            <Flame className="h-3.5 w-3.5 text-warning" />
                          ) : act === "send_alert" ? (
                            <Bell className="h-3.5 w-3.5 text-cyan" />
                          ) : (
                            <RotateCw className="h-3.5 w-3.5" />
                          )}
                          {act.replace(/_/g, " ")}
                        </Button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
          )}

          {remoteExtra.raw_response !== undefined && (
            <Panel
              title="Inspection Payload"
              icon={Code2}
              action={
                <Button size="sm" variant="ghost" onClick={() => setRemoteExtra((p) => ({ ...p, raw_response: undefined }))}>
                  Close
                </Button>
              }
            >
              <pre className="max-h-96 overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs">
                {JSON.stringify(remoteExtra.raw_response, null, 2)}
              </pre>
            </Panel>
          )}
        </div>
      )}

      {/* ── TAB 4: WEBHOOKS & TRIGGERS ── */}
      {tab === "Webhooks & Triggers" && (
        <div className="grid gap-6 lg:grid-cols-[400px_1fr]">
          <Panel title={editingHookId ? "Edit Webhook Rule" : "Inbound Cloud Webhook"} icon={Webhook} className="h-fit">
            <form onSubmit={handleSaveWebhook} className="space-y-4">
              <p className="text-xs text-muted-foreground">
                Expose a secret-guarded HTTPS POST URL so GitHub Actions, Cloudflare Workers, n8n, or external clouds can trigger any CrossPanel feature.
              </p>

              <label className="block space-y-1 text-xs">
                <span>Webhook Name</span>
                <input
                  required
                  className={inputCls}
                  placeholder="Restart Nginx After Deploy"
                  value={hookForm.name}
                  onChange={(e) => setHookForm({ ...hookForm, name: e.target.value })}
                />
              </label>

              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1 text-xs">
                  <span>Panel Feature</span>
                  <select
                    className={inputCls}
                    value={hookForm.feature}
                    onChange={(e) => setHookForm({ ...hookForm, feature: e.target.value })}
                  >
                    {capabilities.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block space-y-1 text-xs">
                  <span>Action</span>
                  <select
                    className={inputCls}
                    value={hookForm.action}
                    onChange={(e) => setHookForm({ ...hookForm, action: e.target.value })}
                  >
                    {hookFeatureSpec.actions.map((act) => (
                      <option key={act} value={act}>
                        {act}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              {hookFeatureSpec.targets.length > 0 && (
                <label className="block space-y-1 text-xs">
                  <span>Pick Live Target</span>
                  <select
                    className={inputCls}
                    value={hookFeatureSpec.targets.some((t) => t.value === hookForm.target) ? hookForm.target : ""}
                    onChange={(e) => setHookForm({ ...hookForm, target: e.target.value })}
                  >
                    <option value="">Select detected target...</option>
                    {hookFeatureSpec.targets.map((t) => (
                      <option key={t.value} value={t.value}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}

              <label className="block space-y-1 text-xs">
                <span>Target ({hookFeatureSpec.target_label})</span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="nginx, wordpress-native.localhost, or db name"
                  value={hookForm.target}
                  onChange={(e) => setHookForm({ ...hookForm, target: e.target.value })}
                />
              </label>

              <label className="block space-y-1 text-xs">
                <span className="flex items-center justify-between">
                  <span>X-Webhook-Secret {editingHookId ? "(optional update)" : "(optional)"}</span>
                  <button
                    type="button"
                    className="text-[11px] font-medium text-cyan hover:underline"
                    onClick={() => {
                      const rand = Math.random().toString(36).slice(2, 10) + Math.random().toString(36).slice(2, 10);
                      setHookForm({ ...hookForm, secret: rand });
                    }}
                  >
                    Generate Secret
                  </button>
                </span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="Shared secret header value"
                  value={hookForm.secret}
                  onChange={(e) => setHookForm({ ...hookForm, secret: e.target.value })}
                />
              </label>

              <div className="flex flex-wrap gap-2 pt-1">
                <Button type="submit" className="flex-1" disabled={creatingHook}>
                  {creatingHook ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Plus className="mr-1 h-4 w-4" />}
                  {editingHookId ? "Update Webhook" : "Create Webhook"}
                </Button>
                {editingHookId !== null && (
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => {
                      setEditingHookId(null);
                      setHookForm({ name: "", feature: "service", action: "restart", target: "nginx", secret: "" });
                    }}
                  >
                    Cancel
                  </Button>
                )}
              </div>
            </form>
          </Panel>

          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-sm font-semibold text-muted-foreground">
                Registered Webhook Endpoints ({webhooks.length})
              </h2>
              <div className="flex items-center gap-1 rounded-lg border border-border bg-card p-0.5 text-xs">
                {(["curl", "fetch", "python"] as const).map((lang) => (
                  <button
                    key={lang}
                    type="button"
                    onClick={() => setSnippetLang(lang)}
                    className={cn(
                      "rounded-md px-2.5 py-1 font-mono uppercase transition",
                      snippetLang === lang ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {lang}
                  </button>
                ))}
              </div>
            </div>

            {webhooks.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-border p-12 text-center text-sm text-muted-foreground">
                No webhooks created yet. Build one on the left or convert any Panel Control action into a webhook.
              </div>
            ) : (
              webhooks.map((h) => {
                const snippet = buildWebhookSnippet(h, snippetLang);
                return (
                  <Panel key={h.id} className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="font-display font-semibold">{h.name}</h3>
                          <Pill tone={h.enabled ? "success" : "muted"}>{h.enabled ? "Enabled" : "Paused"}</Pill>
                          {h.has_secret && <Pill tone="primary">Secret Guarded</Pill>}
                        </div>
                        <p className="mt-1 font-mono text-xs text-muted-foreground">
                          {h.feature}.{h.action}({h.target || "host"}) · Runs: {h.run_count}
                        </p>
                      </div>
                      <Pill tone={h.last_status === "failed" ? "danger" : "success"}>{h.last_status}</Pill>
                    </div>

                    <div className="flex items-start gap-2 rounded-xl border border-border bg-secondary/50 p-3 font-mono text-xs">
                      <pre className="flex-1 overflow-x-auto whitespace-pre-wrap break-all">{snippet}</pre>
                      <button
                        type="button"
                        className="shrink-0 text-cyan hover:opacity-80"
                        title={`Copy ${snippetLang} snippet`}
                        onClick={() => {
                          navigator.clipboard?.writeText(snippet);
                          toast.success(`Copied ${snippetLang} webhook snippet`);
                        }}
                      >
                        <Copy className="h-4 w-4" />
                      </button>
                    </div>

                    {h.last_message && <p className="text-xs text-muted-foreground">Last output: {h.last_message}</p>}

                    <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!h.enabled}
                        onClick={async () => {
                          const confirmed = await confirmAction({
                            title: `Trigger Webhook "${h.name}" Now?`,
                            description: `Confirm firing webhook "${h.name}" to execute ${h.feature}.${h.action}(${h.target || "host"}) immediately.`,
                            target: `${h.feature}.${h.action}(${h.target || "host"})`,
                            category: "Webhook Execution",
                            impact: "This executes the real configured panel control action on your server immediately.",
                            tone: "warning",
                            confirmLabel: "Yes, Trigger Webhook",
                          });
                          if (!confirmed) return;
                          try {
                            const res = await cloudApi.testWebhook(h.id);
                            if (res.success) toast.success(res.message);
                            else toast.error(res.message);
                            await loadAll();
                          } catch (err: any) {
                            toast.error(err?.message || "Trigger failed");
                          }
                        }}
                      >
                        <Play className="h-3.5 w-3.5" />
                        Test Trigger
                      </Button>

                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={async () => {
                          const confirmed = await confirmAction({
                            title: `${h.enabled ? "Pause" : "Enable"} Webhook "${h.name}"?`,
                            description: h.enabled
                              ? `Confirm pausing webhook "${h.name}". Incoming HTTP triggers to this endpoint will be rejected until re-enabled.`
                              : `Confirm enabling webhook "${h.name}" so external callers can invoke ${h.feature}.${h.action}.`,
                            target: h.name,
                            category: "Webhook Access Control",
                            impact: h.enabled
                              ? "External CI/CD pipelines or automation calls to this URL will fail while paused."
                              : "External services holding this URL and secret will be able to trigger panel operations.",
                            tone: "warning",
                            confirmLabel: h.enabled ? "Yes, Pause Webhook" : "Yes, Enable Webhook",
                          });
                          if (!confirmed) return;
                          const updated = await cloudApi.toggleWebhook(h.id);
                          setWebhooks((prev) => prev.map((item) => (item.id === h.id ? updated : item)));
                          toast.success(updated.enabled ? "Webhook enabled." : "Webhook paused.");
                        }}
                      >
                        <Power className="h-3.5 w-3.5" />
                        {h.enabled ? "Pause" : "Enable"}
                      </Button>

                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setEditingHookId(h.id);
                          setHookForm({
                            name: h.name,
                            feature: h.feature,
                            action: h.action,
                            target: h.target,
                            secret: "",
                          });
                        }}
                      >
                        <Pencil className="h-3.5 w-3.5" />
                        Edit
                      </Button>

                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={async () => {
                          const confirmed = await confirmAction({
                            title: `Rotate Token for Webhook "${h.name}"?`,
                            description: "Confirm generating a new secret URL token for this automation webhook.",
                            target: h.name,
                            category: "Credential Rotation",
                            impact: "The previous webhook URL will immediately stop working. Update external callers with the newly generated URL.",
                            tone: "warning",
                            confirmLabel: "Yes, Rotate Token",
                          });
                          if (!confirmed) return;
                          const updated = await cloudApi.rotateWebhook(h.id);
                          setWebhooks((prev) => prev.map((item) => (item.id === h.id ? updated : item)));
                          toast.success("Webhook URL token rotated securely.");
                        }}
                      >
                        <KeyRound className="h-3.5 w-3.5" />
                        Rotate Token
                      </Button>

                      <Button
                        size="icon"
                        variant="ghost"
                        className="ml-auto text-destructive"
                        aria-label={`Delete ${h.name}`}
                        onClick={async () => {
                          const confirmed = await confirmAction({
                            title: `Delete Webhook "${h.name}"?`,
                            description: `Confirm permanently deleting webhook "${h.name}" (${h.feature}.${h.action}).`,
                            target: h.name,
                            category: "Webhook Removal",
                            impact: "This endpoint will be permanently removed and any external services invoking it will receive HTTP 404.",
                            tone: "danger",
                            confirmLabel: "Yes, Delete Webhook",
                          });
                          if (!confirmed) return;
                          await cloudApi.deleteWebhook(h.id);
                          setWebhooks((prev) => prev.filter((item) => item.id !== h.id));
                          toast.success(`Webhook "${h.name}" deleted.`);
                        }}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  </Panel>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* ── TAB 5: UNIVERSAL API CONSOLE ── */}
      {tab === "API Console" && (
        <div className="space-y-4">
          {selectedConnPreset?.sample_endpoints && selectedConnPreset.sample_endpoints.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
                <SkillIcon name={selectedConnPreset.id} size={22} />
                {selectedConnPreset.name} Presets:
              </span>
              {selectedConnPreset.sample_endpoints.map((ep) => (
                <Button
                  key={`${ep.method}-${ep.path}-${ep.label}`}
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setReqMethod(ep.method);
                    setReqPath(ep.path);
                    setReqBody(ep.body ? JSON.stringify(ep.body, null, 2) : "");
                  }}
                >
                  <span className="mr-1 font-mono text-[10px] text-cyan">{ep.method}</span>
                  {ep.label}
                </Button>
              ))}
            </div>
          )}

          <Panel title="Universal REST / GraphQL Request Runner" icon={Terminal}>
            <form onSubmit={handleRunUniversalApi} className="space-y-4">
              <div className="grid gap-3 md:grid-cols-[220px_130px_1fr_auto]">
                <select
                  aria-label="Target connection"
                  className={inputCls}
                  value={selectedConn?.id ?? ""}
                  onChange={(e) => setSelectedConnId(Number(e.target.value))}
                >
                  <option value="">Select Connection...</option>
                  {connections.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <select aria-label="HTTP method" className={`${inputCls} font-mono`} value={reqMethod} onChange={(e) => setReqMethod(e.target.value)}>
                  {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
                <input
                  aria-label="Endpoint path"
                  className={`${inputCls} font-mono`}
                  placeholder="/system/status or /v2/droplets"
                  value={reqPath}
                  onChange={(e) => setReqPath(e.target.value)}
                />
                <Btn type="submit" disabled={reqRunning || !selectedConn} className="h-10">
                  {reqRunning ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                  Send
                </Btn>
              </div>

              <div className={cn("grid gap-4", reqMethod !== "GET" ? "md:grid-cols-2" : "grid-cols-1")}>
                <label className="block space-y-1.5 text-xs">
                  <span className="text-muted-foreground">Custom Headers JSON (optional)</span>
                  <textarea
                    rows={3}
                    spellCheck={false}
                    className={`${inputCls} h-auto py-2 font-mono text-xs`}
                    placeholder='{"X-Custom-Header": "value"}'
                    value={reqHeadersJson}
                    onChange={(e) => setReqHeadersJson(e.target.value)}
                  />
                </label>

                {reqMethod !== "GET" && (
                  <label className="block space-y-1.5 text-xs">
                    <span className="flex items-center justify-between text-muted-foreground">
                      <span>JSON Payload Body (optional)</span>
                      <button
                        type="button"
                        className="text-[11px] text-cyan hover:underline"
                        onClick={() => {
                          try {
                            setReqBody(JSON.stringify(JSON.parse(reqBody || "{}"), null, 2));
                          } catch {
                            toast.error("Body is not valid JSON yet");
                          }
                        }}
                      >
                        Format JSON
                      </button>
                    </span>
                    <textarea
                      rows={3}
                      spellCheck={false}
                      className={`${inputCls} h-auto py-2 font-mono text-xs`}
                      placeholder='{"action": "restart"}'
                      value={reqBody}
                      onChange={(e) => setReqBody(e.target.value)}
                    />
                  </label>
                )}
              </div>
            </form>
          </Panel>

          {reqHistory.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-muted-foreground">Recent:</span>
              {reqHistory.map((h, idx) => (
                <button
                  key={`${h.at}-${idx}`}
                  type="button"
                  onClick={() => {
                    setSelectedConnId(h.conn_id);
                    setReqMethod(h.method);
                    setReqPath(h.path);
                  }}
                  className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1 font-mono text-[11px] hover:border-cyan/60"
                >
                  <span className="text-cyan">{h.method}</span>
                  <span>{h.path}</span>
                  <span className={h.status_code >= 200 && h.status_code < 300 ? "text-success" : "text-destructive"}>
                    {h.status_code || "ERR"}
                  </span>
                </button>
              ))}
            </div>
          )}

          {reqResult && (
            <Panel
              title="Response"
              icon={Code2}
              action={
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    const txt = reqResult.error ? reqResult.error : JSON.stringify(reqResult.data, null, 2);
                    navigator.clipboard?.writeText(txt);
                    toast.success("Response copied");
                  }}
                >
                  <Copy className="mr-1 h-3.5 w-3.5" />
                  Copy JSON
                </Button>
              }
            >
              <div className="mb-3 flex flex-wrap items-center gap-3 text-xs">
                <Pill tone={reqResult.status_code >= 200 && reqResult.status_code < 300 ? "success" : "danger"}>
                  HTTP {reqResult.status_code || "ERR"}
                </Pill>
                <span className="font-mono text-muted-foreground">{reqResult.latency_ms} ms</span>
                <span className="break-all font-mono text-muted-foreground">{reqResult.url}</span>
              </div>
              {reqResult.status_code === 401 && selectedConn && (
                <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/35 bg-destructive/10 px-3.5 py-2.5 text-xs">
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <p className="font-semibold text-destructive">Authentication required on {selectedConn.name}</p>
                    <p className="text-muted-foreground">
                      {selectedConn.provider === "crosspanel"
                        ? !selectedConn.has_token || selectedConn.masked_token.toLowerCase().startsWith("http")
                          ? "The saved API token is missing or looks like a URL instead of a JWT / cp_live_ API key. Click Edit & Sign In to authenticate with the remote CrossPanel node."
                          : "The remote CrossPanel node rejected the saved token (invalid or expired). Click Edit & Sign In to fetch a fresh JWT token or update your API key."
                        : "The target API rejected the saved credentials. Click Edit Credentials to update the token or auth header."}
                    </p>
                  </div>
                  <Button type="button" size="sm" variant="outline" onClick={() => openEditModal(selectedConn)}>
                    <KeyRound className="mr-1.5 h-3.5 w-3.5" />
                    {selectedConn.provider === "crosspanel" ? "Edit & Sign In" : "Edit Credentials"}
                  </Button>
                </div>
              )}
              <pre className="max-h-96 overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs">
                {reqResult.error ? reqResult.error : JSON.stringify(reqResult.data, null, 2)}
              </pre>
            </Panel>
          )}
        </div>
      )}

      {/* ── TAB 6: TASK HISTORY ── */}
      {tab === "Task History" && (
        <Panel
          title="Cloud Orchestration Task Queue"
          icon={ListChecks}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-44">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  className={`${inputCls} h-8 pl-8 text-xs`}
                  placeholder="Search tasks..."
                  value={taskSearch}
                  onChange={(e) => setTaskSearch(e.target.value)}
                />
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  await tasksApi.clear();
                  await loadAll();
                  toast.success("Cleared finished tasks");
                }}
              >
                Clear Finished
              </Button>
            </div>
          }
        >
          <div className="mb-4 flex flex-wrap gap-1.5">
            {["all", "completed", "failed", "running"].map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setTaskStatusFilter(st)}
                className={cn(
                  "rounded-full border px-3 py-0.5 text-xs font-medium capitalize transition",
                  taskStatusFilter === st
                    ? "border-cyan/60 bg-cyan/15 text-cyan"
                    : "border-border bg-secondary/40 text-muted-foreground"
                )}
              >
                {st}
              </button>
            ))}
          </div>

          <div className="divide-y divide-border rounded-xl border border-border bg-secondary/20">
            {filteredTasks.length === 0 ? (
              <p className="py-10 text-center text-sm text-muted-foreground">No matching cloud tasks recorded yet.</p>
            ) : (
              filteredTasks.map((t) => (
                <div key={t.id} className="space-y-2 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2">
                      {t.status === "completed" ? (
                        <CheckCircle2 className="h-4 w-4 text-success" />
                      ) : t.status === "failed" ? (
                        <AlertCircle className="h-4 w-4 text-destructive" />
                      ) : (
                        <ListChecks className="h-4 w-4 text-cyan" />
                      )}
                      <span className="font-display text-sm font-medium">{t.title}</span>
                      {t.queue && <span className="font-mono text-[10px] text-muted-foreground">#{t.queue}</span>}
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {t.started_at ? new Date(t.started_at).toLocaleTimeString() : ""}
                      </span>
                      <Pill tone={t.status === "completed" ? "success" : t.status === "failed" ? "danger" : "primary"}>
                        {t.status}
                      </Pill>
                    </div>
                  </div>
                  {t.logs?.length > 0 && (
                    <pre className="max-h-36 overflow-auto rounded-lg bg-secondary/60 p-2.5 font-mono text-[11px]">
                      {t.logs.join("\n")}
                    </pre>
                  )}
                </div>
              ))
            )}
          </div>
        </Panel>
      )}

      {/* ── ADD / EDIT CONNECTION MODAL ── */}
      <Dialog open={modalOpen} onOpenChange={setModalOpen}>
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto">
          <DialogHeader>
            <div className="flex items-center gap-3">
              <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-border/60 bg-secondary/60 p-1">
                <SkillIcon name={form.provider} size={34} />
              </div>
              <div>
                <DialogTitle>{editingId ? "Edit Cloud Connection" : "Connect Cloud / Remote API"}</DialogTitle>
                <DialogDescription>Configure credentials to monitor & control remote servers, DNS zones, repos, or APIs</DialogDescription>
              </div>
            </div>
          </DialogHeader>
          <form onSubmit={handleSaveConnection} className="space-y-4">
            <label className="block space-y-1.5 text-sm">
              <span>Provider</span>
              <select
                className={inputCls}
                value={form.provider}
                onChange={(e) => {
                  const preset = providers.find((p) => p.id === e.target.value);
                  setForm((f) => ({
                    ...f,
                    provider: e.target.value,
                    name: editingId ? f.name : preset?.name || f.name,
                    base_url: editingId ? f.base_url : preset?.default_base_url || f.base_url,
                    auth_type: preset?.auth_type || f.auth_type,
                    auth_header: preset?.auth_header || f.auth_header,
                  }));
                }}
              >
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>Connection Name</span>
                <input required className={inputCls} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Region / Tag (optional)</span>
                <input className={inputCls} placeholder="sgp1, us-east, prod" value={form.region || ""} onChange={(e) => setForm({ ...form, region: e.target.value })} />
              </label>
            </div>

            <label className="block space-y-1.5 text-sm">
              <span>Base API URL</span>
              <input
                required
                className={`${inputCls} font-mono`}
                placeholder="https://api.example.com"
                value={form.base_url}
                onChange={(e) => setForm({ ...form, base_url: e.target.value })}
              />
            </label>

            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1.5 text-sm">
                <span>Auth Type</span>
                <select className={inputCls} value={form.auth_type} onChange={(e) => setForm({ ...form, auth_type: e.target.value })}>
                  <option value="bearer">Bearer Token</option>
                  <option value="api_key">Raw API Key Header</option>
                  <option value="basic">Basic Auth (user:password)</option>
                  <option value="none">None</option>
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Auth Header</span>
                <input className={inputCls} value={form.auth_header} onChange={(e) => setForm({ ...form, auth_header: e.target.value })} />
              </label>
            </div>

            {form.provider === "cloudflare" && (
              <label className="block space-y-1.5 text-sm">
                <span className="flex items-center justify-between gap-2">
                  <span>Cloudflare Account ID</span>
                  <span className="text-[11px] text-muted-foreground">Required for cfat_ Account API Tokens</span>
                </span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="32-char hex Account ID (e.g. a1b2c3d4e5f6...)"
                  value={String(form.meta?.["account_id"] || "")}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      meta: { ...(form.meta || {}), account_id: e.target.value },
                    })
                  }
                />
              </label>
            )}

            {form.provider === "ftp_storage" && (
              <div className="grid gap-3 rounded-xl border border-border bg-secondary/20 p-3.5 sm:grid-cols-2">
                <label className="block space-y-1.5 text-sm">
                  <span>Protocol</span>
                  <select
                    className={inputCls}
                    value={String(form.meta?.["protocol"] || "ftp")}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        meta: { ...(form.meta || {}), protocol: e.target.value, port: e.target.value === "sftp" ? 22 : 21 },
                      })
                    }
                  >
                    <option value="ftp">FTP (Port 21)</option>
                    <option value="ftps">FTPS / TLS (Port 21)</option>
                    <option value="sftp">SFTP / SSH (Port 22)</option>
                  </select>
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Port</span>
                  <input
                    type="number"
                    className={`${inputCls} font-mono`}
                    placeholder="21 or 22"
                    value={String(form.meta?.["port"] || (form.meta?.["protocol"] === "sftp" ? "22" : "21"))}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), port: Number(e.target.value) || 21 } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>FTP / SFTP Username</span>
                  <input
                    required
                    className={inputCls}
                    placeholder="backup_user"
                    value={String(form.meta?.["username"] || "")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), username: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Remote Backup Directory</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="/backups"
                    value={String(form.meta?.["remote_path"] || "/backups")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), remote_path: e.target.value } })}
                  />
                </label>
              </div>
            )}

            {form.provider === "s3_r2" && (
              <div className="grid gap-3 rounded-xl border border-border bg-secondary/20 p-3.5 sm:grid-cols-2">
                <label className="block space-y-1.5 text-sm">
                  <span>Bucket Name</span>
                  <input
                    required
                    className={`${inputCls} font-mono`}
                    placeholder="my-crosspanel-backups"
                    value={String(form.meta?.["bucket"] || "")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), bucket: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Access Key ID</span>
                  <input
                    required
                    className={`${inputCls} font-mono`}
                    placeholder="AKIA... or R2 Access Key ID"
                    value={String(form.meta?.["access_key_id"] || "")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), access_key_id: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm sm:col-span-2">
                  <span>Prefix / Folder Path (optional)</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="crosspanel-backups"
                    value={String(form.meta?.["remote_path"] || "crosspanel-backups")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), remote_path: e.target.value } })}
                  />
                </label>
                <p className="text-[11px] text-muted-foreground sm:col-span-2">
                  Tip: For Cloudflare R2 set Region to <code className="font-mono">auto</code> and Endpoint URL to{" "}
                  <code className="font-mono">https://&lt;account_id&gt;.r2.cloudflarestorage.com</code>. Put Secret Access Key in the Secret field below.
                </p>
              </div>
            )}

            {form.provider === "google_drive" && (
              <div className="space-y-3 rounded-xl border border-primary/30 bg-secondary/25 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold">Sign in with Google Account (OAuth 2.0)</p>
                    <p className="text-xs text-muted-foreground">
                      Recommended — automatically obtains a long-lived refresh token and creates your backup folder in Google Drive.
                    </p>
                  </div>
                  <a
                    href="https://console.cloud.google.com/apis/credentials"
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs text-cyan hover:underline"
                  >
                    Google Cloud Console →
                  </a>
                </div>

                <div className="rounded-lg border border-border bg-background/60 p-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted-foreground">Authorized Redirect URI (add in Google OAuth Client):</span>
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 font-medium text-cyan hover:underline"
                      onClick={() => {
                        const uri = `${typeof window !== "undefined" ? window.location.origin : "http://localhost:5173"}${gdriveOAuth.callback_path}`;
                        void navigator.clipboard?.writeText(uri);
                        toast.success("Redirect URI copied");
                      }}
                    >
                      <Copy className="h-3 w-3" />
                      Copy URI
                    </button>
                  </div>
                  <code className="mt-1 block break-all font-mono text-[11px] text-foreground">
                    {`${typeof window !== "undefined" ? window.location.origin : "http://localhost:5173"}${gdriveOAuth.callback_path}`}
                  </code>
                  <p className="mt-1.5 text-[11px] text-muted-foreground">
                    If Google shows <span className="font-mono">Error 403: access_denied</span>, add your Gmail under{" "}
                    <a
                      href="https://console.cloud.google.com/auth/audience"
                      target="_blank"
                      rel="noreferrer"
                      className="text-cyan hover:underline"
                    >
                      Google Auth Platform → Audience → Test users
                    </a>{" "}
                    (and enable the Google Drive API).
                  </p>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>Google OAuth Client ID</span>
                    <input
                      className={`${inputCls} font-mono text-xs`}
                      placeholder="xxxx.apps.googleusercontent.com"
                      value={String(form.meta?.["client_id"] ?? gdriveOAuth.client_id ?? "")}
                      onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), client_id: e.target.value } })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>
                      Google OAuth Client Secret{" "}
                      {gdriveOAuth.has_secret && <span className="text-xs text-success">(Saved ✓)</span>}
                    </span>
                    <input
                      type="password"
                      className={`${inputCls} font-mono text-xs`}
                      placeholder={gdriveOAuth.has_secret ? "Leave blank to keep saved secret" : "GOCSPX-..."}
                      value={String(form.meta?.["client_secret"] || "")}
                      onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), client_secret: e.target.value } })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Backup Folder Name (auto-created)</span>
                    <input
                      className={inputCls}
                      placeholder="CrossPanelBackups"
                      value={String(form.meta?.["folder_name"] || "CrossPanelBackups")}
                      onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), folder_name: e.target.value } })}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Existing Folder ID (optional)</span>
                    <input
                      className={`${inputCls} font-mono text-xs`}
                      placeholder="Leave blank to auto-create folder"
                      value={String(form.meta?.["folder_id"] || "")}
                      onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), folder_id: e.target.value } })}
                    />
                  </label>
                </div>

                {Boolean(form.meta?.["account_email"]) && (
                  <p className="text-xs text-success">
                    Signed in as <span className="font-semibold">{String(form.meta?.["account_email"])}</span>
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Btn
                    type="button"
                    disabled={gdriveLoginBusy}
                    onClick={() => void handleGoogleDriveSignIn()}
                    className="w-full sm:w-auto"
                  >
                    {gdriveLoginBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
                    {form.meta?.["account_email"] ? "Re-authenticate with Google" : "Sign in with Google"}
                  </Btn>
                  <span className="text-[11px] text-muted-foreground">
                    Or paste a manual OAuth Access Token in the Secret field below and click Save.
                  </span>
                </div>
              </div>
            )}

            {form.provider === "onedrive" && (
              <div className="grid gap-3 rounded-xl border border-border bg-secondary/20 p-3.5 sm:grid-cols-2">
                <label className="block space-y-1.5 text-sm">
                  <span>OneDrive Backup Folder</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="CrossPanelBackups"
                    value={String(form.meta?.["remote_path"] || "CrossPanelBackups")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), remote_path: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Tenant ID (optional)</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="common"
                    value={String(form.meta?.["tenant_id"] || "common")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), tenant_id: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Azure App Client ID (optional)</span>
                  <input
                    className={`${inputCls} font-mono text-xs`}
                    value={String(form.meta?.["client_id"] || "")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), client_id: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Azure App Client Secret (optional)</span>
                  <input
                    type="password"
                    className={`${inputCls} font-mono text-xs`}
                    value={String(form.meta?.["client_secret"] || "")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), client_secret: e.target.value } })}
                  />
                </label>
              </div>
            )}

            {form.provider === "nextcloud" && (
              <div className="grid gap-3 rounded-xl border border-border bg-secondary/20 p-3.5 sm:grid-cols-2">
                <label className="block space-y-1.5 text-sm">
                  <span>Nextcloud Username</span>
                  <input
                    required
                    className={inputCls}
                    placeholder="admin"
                    value={String(form.meta?.["username"] || "")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), username: e.target.value } })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Remote Backup Folder</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="CrossPanelBackups"
                    value={String(form.meta?.["remote_path"] || "CrossPanelBackups")}
                    onChange={(e) => setForm({ ...form, meta: { ...(form.meta || {}), remote_path: e.target.value } })}
                  />
                </label>
                <p className="text-[11px] text-muted-foreground sm:col-span-2">
                  Enter your Nextcloud App Password in the Secret field below (Nextcloud → Settings → Security → Create new app password).
                </p>
              </div>
            )}

            {form.provider === "crosspanel" && (
              <div className="space-y-3 rounded-xl border border-primary/30 bg-secondary/25 p-4">
                <div>
                  <p className="text-sm font-semibold">Sign in to Remote CrossPanel Node</p>
                  <p className="text-xs text-muted-foreground">
                    Authenticate with the remote node&apos;s username and password to automatically fetch a JWT Bearer token — or paste a JWT / <code className="font-mono text-foreground">cp_live_</code> API key manually below.
                  </p>
                </div>

                {editingId !== null && (() => {
                  const currentConn = connections.find((c) => c.id === editingId);
                  if (!currentConn) return null;
                  if (!currentConn.has_token || currentConn.masked_token.toLowerCase().startsWith("http")) {
                    return (
                      <p className="rounded-lg border border-destructive/35 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                        Current saved token is missing or looks like a URL (<span className="font-mono">{currentConn.masked_token || "empty"}</span>). Sign in below or paste a valid token to fix HTTP 401 errors.
                      </p>
                    );
                  }
                  return null;
                })()}

                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>Remote Username or Email</span>
                    <input
                      className={inputCls}
                      placeholder="admin"
                      autoComplete="username"
                      value={cpRemoteUser}
                      onChange={(e) => setCpRemoteUser(e.target.value)}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Remote Password</span>
                    <input
                      type="password"
                      className={inputCls}
                      placeholder="Remote panel password"
                      autoComplete="new-password"
                      value={cpRemotePass}
                      onChange={(e) => setCpRemotePass(e.target.value)}
                    />
                  </label>
                </div>

                {cpRemoteNeeds2fa && (
                  <label className="block space-y-1.5 text-sm">
                    <span>6-Digit 2FA Authenticator Code</span>
                    <input
                      className={`${inputCls} font-mono`}
                      placeholder="123456"
                      inputMode="numeric"
                      value={cpRemoteOtp}
                      onChange={(e) => setCpRemoteOtp(e.target.value)}
                    />
                  </label>
                )}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Btn
                    type="button"
                    disabled={cpLoginBusy}
                    onClick={() => void handleCrossPanelRemoteLogin()}
                    className="w-full sm:w-auto"
                  >
                    {cpLoginBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
                    {editingId !== null ? "Sign in & Save Token" : "Sign in & Fetch Token"}
                  </Btn>
                  {Boolean(form.meta?.["remote_username"]) && (
                    <span className="text-xs text-success">
                      Authenticated as <span className="font-semibold">{String(form.meta?.["remote_username"])}</span>
                    </span>
                  )}
                </div>
              </div>
            )}

            {form.auth_type !== "none" && (
              <label className="block space-y-1.5 text-sm">
                <span>API Token / Secret {editingId ? "(leave blank to keep existing)" : ""}</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  className={inputCls}
                  placeholder={providers.find((p) => p.id === form.provider)?.token_hint || "Paste API token"}
                  value={form.api_token || ""}
                  onChange={(e) => setForm({ ...form, api_token: e.target.value })}
                />
                {form.provider === "crosspanel" && /^https?:\/\//i.test((form.api_token || "").trim()) && (
                  <span className="block text-xs text-destructive">
                    This looks like a URL, not an API token. Use Sign in above or paste a CrossPanel JWT or cp_live_ key.
                  </span>
                )}
              </label>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>
                Cancel
              </Button>
              <Btn type="submit">{editingId ? "Save Changes" : "Save Connection"}</Btn>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* ── CLOUDFLARE DNS DIALOG ── */}
      <Dialog
        open={dnsTarget !== null}
        onOpenChange={(o) => {
          if (!o) setDnsTarget(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Point Cloudflare DNS · {dnsTarget?.zoneName}</DialogTitle>
            <DialogDescription>Create an A, AAAA, CNAME, or TXT record linked to your CrossPanel domain</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSendDnsRecord} className="space-y-4">
            {localSites.length > 0 && (
              <label className="block space-y-1.5 text-xs">
                <span className="text-muted-foreground">Pick from your CrossPanel Websites</span>
                <select
                  className={inputCls}
                  value=""
                  onChange={(e) => {
                    if (e.target.value) setDnsDomain(e.target.value);
                  }}
                >
                  <option value="">Select website domain...</option>
                  {localSites.map((s) => (
                    <option key={s.id} value={s.domain}>
                      {s.domain}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <div className="grid grid-cols-[110px_1fr] gap-3">
              <label className="block space-y-1.5 text-sm">
                <span>Type</span>
                <select
                  className={`${inputCls} font-mono`}
                  value={dnsRecordType}
                  onChange={(e) => setDnsRecordType(e.target.value as "A" | "AAAA" | "CNAME" | "TXT")}
                >
                  <option value="A">A</option>
                  <option value="AAAA">AAAA</option>
                  <option value="CNAME">CNAME</option>
                  <option value="TXT">TXT</option>
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Domain / Subdomain</span>
                <input required className={inputCls} value={dnsDomain} onChange={(e) => setDnsDomain(e.target.value)} />
              </label>
            </div>

            <label className="block space-y-1.5 text-sm">
              <span>{dnsRecordType === "CNAME" ? "Target Hostname" : dnsRecordType === "TXT" ? "TXT Content" : "Server IP Address"}</span>
              <input
                required
                className={inputCls}
                placeholder={dnsRecordType === "CNAME" ? "origin.example.com" : "203.0.113.10"}
                value={dnsIp}
                onChange={(e) => setDnsIp(e.target.value)}
              />
            </label>

            {dnsRecordType !== "TXT" && (
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  checked={dnsProxied}
                  onChange={(e) => setDnsProxied(e.target.checked)}
                  className="h-4 w-4 rounded border-border"
                />
                <span>Enable Cloudflare Orange Cloud Proxy</span>
              </label>
            )}

            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setDnsTarget(null)}>
                Cancel
              </Button>
              <Btn type="submit">Create {dnsRecordType} Record</Btn>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
