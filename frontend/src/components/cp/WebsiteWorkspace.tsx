import { useEffect, useState, type FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import { Globe, Plus, Search, Settings2, Power, ShieldCheck, FolderOpen, Trash2, ArrowUpRight, Server, Lock, Code2, RotateCw, Network, FileCode2, Database, Cpu, Box, CheckCircle2, AlertTriangle, Copy, Download, Terminal, Sparkles, Scale, Radio, Rocket, Link2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { PageHeader, Pill, inputCls } from "./ui";
import {
  DEFAULT_UPSTREAMS,
  PRODUCTION_PRESETS,
  analyzeServerConfig,
  detectProductionPreset,
  serverConfigPreview,
  validServerPort,
  type LoadBalancerMethod,
  type ProductionConfigOptions,
  type ProductionPreset,
  type UpstreamBackend,
} from "./website-server-config";
import { emptyProjectSettings, WebsiteEnvironment, WebsiteDatabase, WebsiteFolderPreview, type WebsiteProjectSettings } from "./WebsiteProjectTools";
import { StorageDrivePicker } from "./StorageDrivePicker";
import { websiteApi, type DomainDnsInfo, type WordPressInfo } from "@/api/website.api";
import { DomainDnsGuide } from "./DomainDnsGuide";
import { databaseApi } from "@/api/database.api";
import { deployApi } from "@/api/deploy.api";
import { subAccountsApi } from "@/api/subAccounts.api";
import type { DeployedApp } from "@/types/deploy.types";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";
import { confirmAction } from "./ConfirmActionDialog";

type ProxySettings = { projectType: string; target: string; proxyPath: string; host: string; websocket: boolean; timeout: string; port: string; serverConfigs: Record<string, string> };
type WebsiteStorageVolume = { label: string; mountpoint: string; filesystem?: string; is_external?: boolean; transport?: string; free_formatted?: string; total_formatted?: string; online?: boolean };
type Website = ProxySettings & WebsiteProjectSettings & { id: number; domain: string; root: string; runtime: string; ssl: boolean; active: boolean; engine: string; redirect: boolean; index: string; notes: string; mode?: "Native" | "Docker" | undefined; isWordPress?: boolean | undefined; sourceApp?: string | null | undefined; envVars?: string | undefined; sslCertPath?: string | null | undefined; sslKeyPath?: string | null | undefined; storageVolume?: WebsiteStorageVolume | null | undefined };
type ConfigActionResult = { ok: boolean; title: string; output: string; warnings: string[]; writtenPaths: string[]; command?: string | undefined };
type ProductionUiOptions = {
  preset: ProductionPreset;
  gzip: boolean;
  securityHeaders: boolean;
  staticCache: boolean;
  blockSensitiveFiles: boolean;
  http2: boolean;
  clientMaxBodySize: string;
  phpFpmUpstream: string;
  loadBalancerMethod: LoadBalancerMethod;
  upstreams: UpstreamBackend[];
  reverbUpstream: string;
  reverbCoHostLaravel: boolean;
  rateLimit: boolean;
  rateLimitRps: number;
  cors: boolean;
};
const defaultProductionOptions: ProductionUiOptions = {
  preset: "auto",
  gzip: true,
  securityHeaders: true,
  staticCache: true,
  blockSensitiveFiles: true,
  http2: true,
  clientMaxBodySize: "64M",
  phpFpmUpstream: "127.0.0.1:9000",
  loadBalancerMethod: "least_conn",
  upstreams: DEFAULT_UPSTREAMS.map((u) => ({ ...u })),
  reverbUpstream: "127.0.0.1:8080",
  reverbCoHostLaravel: true,
  rateLimit: false,
  rateLimitRps: 30,
  cors: false,
};
const proxyDefaults: ProxySettings & WebsiteProjectSettings = { ...emptyProjectSettings, projectType: "Website", target: "", proxyPath: "/", host: "", websocket: true, timeout: "60", port: "80", serverConfigs: {} };
const initialSites: Website[] = [
  { ...proxyDefaults, id: 1, domain: "app.crosspanel.dev", root: "/var/www/app", runtime: "Static", ssl: true, active: true, engine: "Nginx", redirect: true, index: "index.html", notes: "Production frontend", mode: "Native" },
  { ...proxyDefaults, id: 2, domain: "blog.crosspanel.dev", root: "/var/www/wordpress", runtime: "PHP 8.3", ssl: true, active: true, engine: "Nginx", redirect: true, index: "index.php", notes: "WordPress publishing", mode: "Native" },
  { ...proxyDefaults, id: 3, domain: "staging.crosspanel.dev", root: "/var/www/staging", runtime: "Node.js 22", ssl: false, active: false, engine: "Nginx", redirect: false, index: "index.html", notes: "Staging environment", mode: "Docker" },
];
const emptySite: Website = { ...proxyDefaults, id: 0, domain: "", root: "/var/www/", runtime: "Static", ssl: true, active: true, engine: "Nginx", redirect: true, index: "index.html", notes: "", mode: "Native" };
const runtimes = ["Static", "PHP 8.3", "Node.js 22", "Python 3.12"];
const sections = [{ name: "General", icon: Settings2 }, { name: "Hosting", icon: Server }, { name: "HTTPS", icon: Lock }, { name: "Server Config", icon: Code2 }, { name: "Environment", icon: FileCode2 }, { name: "Database", icon: Database }] as const;

const isTestMode = import.meta.env.MODE === "test";

export function WebsiteWorkspace() {
  const [sites, setSites] = useState<Website[]>(isTestMode ? initialSites : []);
  const [loading, setLoading] = useState(!isTestMode);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("All statuses");
  const [runtime, setRuntime] = useState("All runtimes");
  const [projectType, setProjectType] = useState("All projects");
  const [engineMode, setEngineMode] = useState("All engines");
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<number | undefined>();
  const [section, setSection] = useState("General");
  const [form, setForm] = useState(emptySite);
  const [removing, setRemoving] = useState<Website | null>(null);
  const [folder, setFolder] = useState<Website | null>(null);
  const [wpModal, setWpModal] = useState<{ site: Website; info: WordPressInfo | null; loading: boolean } | null>(null);
  const [wpPluginSlug, setWpPluginSlug] = useState("");
  const [wpBusy, setWpBusy] = useState(false);
  const [logsModal, setLogsModal] = useState<{ site: Website; text: string; sources: string[]; loading: boolean } | null>(null);
  const [dnsInfo, setDnsInfo] = useState<DomainDnsInfo | null>(null);
  const [serverPublicIp, setServerPublicIp] = useState<string>("");
  const [dnsChecking, setDnsChecking] = useState(false);
  const [domainModal, setDomainModal] = useState<{ site: Website; domain: string; info: DomainDnsInfo | null; busy: boolean; sslBusy: boolean } | null>(null);
  const [prodOpts, setProdOpts] = useState(defaultProductionOptions);
  const [configBusy, setConfigBusy] = useState<"test" | "apply" | null>(null);
  const [configResult, setConfigResult] = useState<ConfigActionResult | null>(null);
  const [error, setError] = useState("");
  const [deploymentsList, setDeploymentsList] = useState<DeployedApp[]>([]);
  const [subSiteQuota, setSubSiteQuota] = useState<{ used: number; limit: number; enabled: boolean } | null>(null);
  const preview = (action: string) => toast(action);

  const isSubAccountUser = (() => {
    if (isTestMode || typeof window === "undefined") return false;
    try {
      const raw = localStorage.getItem("cp_user");
      const u = raw ? JSON.parse(raw) : null;
      return String(u?.role || "").toLowerCase() === "subaccount";
    } catch {
      return false;
    }
  })();

  const siteQuotaReached = Boolean(
    isSubAccountUser && subSiteQuota && (!subSiteQuota.enabled || subSiteQuota.used >= subSiteQuota.limit)
  );

  const buildSiteConfig = (siteForm: Website, opts: ProductionConfigOptions = prodOpts) =>
    serverConfigPreview(
      {
        ...siteForm,
        ...(siteForm.sslCertPath ? { sslCertPath: siteForm.sslCertPath } : {}),
        ...(siteForm.sslKeyPath ? { sslKeyPath: siteForm.sslKeyPath } : {}),
      },
      opts
    );

  const applyProductionOptions = (patch: Partial<ProductionUiOptions>, resetCustom = true) => {
    const nextOpts: ProductionUiOptions = { ...prodOpts, ...patch };
    setProdOpts(nextOpts);
    setConfigResult(null);
    if (resetCustom) {
      const generated = buildSiteConfig(form, nextOpts);
      setForm((prev) => ({
        ...prev,
        serverConfigs: { ...prev.serverConfigs, [prev.engine]: generated },
      }));
    }
  };

  const openQuickPreset = (preset: "load_balancer" | "reverb") => {
    const isReverb = preset === "reverb";
    const nextForm: Website = {
      ...emptySite,
      projectType: "Proxy Project",
      target: isReverb ? "http://127.0.0.1:8080" : "http://127.0.0.1:3001",
      proxyPath: "/",
      websocket: true,
      timeout: isReverb ? "600" : "60",
      notes: isReverb ? "Laravel Reverb WebSocket Proxy" : "Load Balancer Upstream Pool",
    };
    const nextOpts: ProductionUiOptions = {
      ...defaultProductionOptions,
      preset,
      upstreams: DEFAULT_UPSTREAMS.map((u) => ({ ...u })),
      reverbCoHostLaravel: false,
    };
    const generated = buildSiteConfig(nextForm, nextOpts);
    nextForm.serverConfigs = { [nextForm.engine]: generated };
    setEditing(undefined);
    setForm(nextForm);
    setProdOpts(nextOpts);
    setConfigResult(null);
    setError("");
    setSection("General");
    setOpen(true);
  };

  const handleDownloadConfig = (engine: string, domain: string, text: string) => {
    const safeDomain = (domain || "site").replace(/[^a-z0-9.-]+/gi, "_");
    const blob = new Blob([text + "\n"], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${safeDomain}.${engine.toLowerCase()}.conf`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success(`Downloaded ${safeDomain}.${engine.toLowerCase()}.conf`);
  };

  const openLogsModal = async (site: Website) => {
    setLogsModal({ site, text: "", sources: [], loading: true });
    try {
      const res = await websiteApi.getLogs(site.id, 200);
      setLogsModal({ site, text: res.text || "", sources: res.sources || [], loading: false });
    } catch (err: any) {
      toast.error(err?.message || "Failed to load website logs");
      setLogsModal(null);
    }
  };

  const handleDbAutoLogin = async (opts: { site_id?: number | undefined; engine?: string | undefined; database?: string | undefined; host?: string | undefined; username?: string | undefined }) => {
    const popup = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null;
    try {
      const cleanOpts = Object.fromEntries(Object.entries(opts).filter(([, v]) => v !== undefined)) as Parameters<typeof databaseApi.autoLogin>[0];
      const res = await databaseApi.autoLogin(cleanOpts);
      toast.success(res.message || `Opening ${res.tool}...`);
      if (popup) {
        popup.location.href = res.url;
      } else {
        window.open(res.url, "_blank");
      }
    } catch (err: any) {
      popup?.close();
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to launch database control panel";
      toast.error(detail);
    }
  };

  const openWordPressModal = async (site: Website) => {
    setWpModal({ site, info: null, loading: true });
    try {
      const info = await websiteApi.getWordPress(site.id);
      setWpModal({ site, info, loading: false });
    } catch (err: any) {
      toast.error(err?.message || "Failed to load WordPress info");
      setWpModal(null);
    }
  };

  const runWordPressAction = async (action: string, extra: Record<string, unknown> = {}) => {
    if (!wpModal) return;
    const isDeletePlugin = action === "delete_plugin";
    const isMaint = action === "toggle_maintenance";
    const isDebug = action === "toggle_debug";
    const slug = typeof extra["slug"] === "string" ? extra["slug"] : "";
    const confirmed = await confirmAction({
      title: isDeletePlugin
        ? `Delete WordPress Plugin "${slug}"?`
        : isMaint
        ? `${wpModal.info?.maintenance ? "Disable" : "Enable"} WordPress Maintenance Mode?`
        : isDebug
        ? `${wpModal.info?.wp_debug ? "Disable" : "Enable"} WP_DEBUG Mode?`
        : action === "install_plugin"
        ? `Install WordPress Plugin "${slug}"?`
        : `Execute WordPress Action (${action})?`,
      description: isDeletePlugin
        ? `Confirm permanently deleting plugin "${slug}" from WordPress site "${wpModal.site.domain}".`
        : isMaint
        ? `Confirm toggling WordPress maintenance mode for "${wpModal.site.domain}".`
        : isDebug
        ? `Confirm modifying WP_DEBUG inside wp-config.php for "${wpModal.site.domain}".`
        : `Confirm running "${action.replace(/_/g, " ")}" on WordPress site "${wpModal.site.domain}".`,
      target: slug ? `${wpModal.site.domain} · ${slug}` : wpModal.site.domain,
      category: "WordPress Site Control",
      impact: isDeletePlugin
        ? "Removing an active plugin can disable site features or shortcodes immediately."
        : isMaint
        ? wpModal.info?.maintenance
          ? "The website will return online for public visitors immediately."
          : "Visitors will see a maintenance notice until maintenance mode is disabled."
        : isDebug
        ? "Enabling WP_DEBUG on production sites may expose PHP notices or stack traces."
        : "This operation directly modifies your WordPress site files on disk.",
      tone: isDeletePlugin ? "danger" : isMaint || isDebug ? "warning" : "info",
      confirmLabel: isDeletePlugin ? "Yes, Delete Plugin" : "Yes, Proceed",
    });
    if (!confirmed) return;
    setWpBusy(true);
    try {
      const res = await websiteApi.wordPressAction(wpModal.site.id, { action, ...extra });
      toast.success(res.message);
      const info = await websiteApi.getWordPress(wpModal.site.id);
      setWpModal({ site: wpModal.site, info, loading: false });
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "WordPress action failed";
      toast.error(detail);
    } finally {
      setWpBusy(false);
    }
  };

  const openDomainModal = async (site: Website) => {
    setDomainModal({ site, domain: site.domain, info: null, busy: true, sslBusy: false });
    try {
      const info = await websiteApi.getDnsInfo(site.domain);
      if (info.server_ip) setServerPublicIp(info.server_ip);
      setDomainModal((cur) => (cur ? { ...cur, info, busy: false } : null));
    } catch {
      setDomainModal((cur) => (cur ? { ...cur, busy: false } : null));
    }
  };

  const handleDomainModalVerify = async () => {
    if (!domainModal) return;
    const cleanDom = domainModal.domain.trim().toLowerCase();
    if (!cleanDom) {
      toast.error("Enter a domain name first.");
      return;
    }
    setDomainModal((cur) => (cur ? { ...cur, busy: true } : null));
    try {
      const res = await websiteApi.connectDomain(domainModal.site.id, cleanDom);
      if (res.server_ip) setServerPublicIp(res.server_ip);
      setSites((cur) => cur.map((s) => (s.id === domainModal.site.id ? (res.website as Website) : s)));
      setDomainModal((cur) =>
        cur
          ? {
              ...cur,
              site: res.website as Website,
              domain: res.domain,
              info: res,
              busy: false,
            }
          : null
      );
      broadcastSync("website", "domain_connected");
      toast.success(res.dns_record_hint);
    } catch (err: any) {
      setDomainModal((cur) => (cur ? { ...cur, busy: false } : null));
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to verify domain");
    }
  };

  const handleDomainModalIssueSsl = async () => {
    if (!domainModal) return;
    setDomainModal((cur) => (cur ? { ...cur, sslBusy: true } : null));
    try {
      const res = await websiteApi.issueSsl(domainModal.site.id);
      setSites((cur) => cur.map((s) => (s.id === domainModal.site.id ? (res.website as Website) : s)));
      setDomainModal((cur) => (cur ? { ...cur, site: res.website as Website, sslBusy: false } : null));
      toast.success(res.message);
    } catch (err: any) {
      setDomainModal((cur) => (cur ? { ...cur, sslBusy: false } : null));
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to issue SSL");
    }
  };

  const loadSites = async (silent = false) => {
    if (isTestMode) return;
    if (!silent) setLoading(true);
    try {
      const [sitesRes, appsRes, meRes, dnsRes] = await Promise.allSettled([
        websiteApi.list(),
        deployApi.getApps(),
        isSubAccountUser ? subAccountsApi.me() : Promise.resolve(null),
        !serverPublicIp ? websiteApi.getDnsInfo("") : Promise.resolve(null),
      ]);
      let nextSiteCount = sites.length;
      if (sitesRes.status === "fulfilled" && Array.isArray(sitesRes.value)) {
        setSites(sitesRes.value as Website[]);
        nextSiteCount = sitesRes.value.length;
      }
      if (appsRes.status === "fulfilled" && Array.isArray(appsRes.value)) {
        setDeploymentsList(appsRes.value);
      }
      if (isSubAccountUser && meRes.status === "fulfilled" && meRes.value?.account) {
        setSubSiteQuota({
          used: nextSiteCount,
          limit: meRes.value.account.sites ?? 2,
          enabled: Boolean(meRes.value.account.enabled),
        });
      }
      if (dnsRes.status === "fulfilled" && dnsRes.value?.server_ip) {
        setServerPublicIp(dnsRes.value.server_ip);
      }
    } catch {
      // Keep current list if backend offline
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    if (isTestMode) return;
    loadSites(false);
  }, []);

  useCrossPanelSync(() => {
    loadSites(true);
  });

  const visible = sites.filter((s) => `${s.domain} ${s.runtime} ${s.notes} ${s.target}`.toLowerCase().includes(query.trim().toLowerCase()) && (status === "All statuses" || (status === "Active") === s.active) && (runtime === "All runtimes" || runtime === (s.projectType === "Proxy Project" ? "Reverse Proxy" : s.runtime)) && (projectType === "All projects" || s.projectType === projectType) && (engineMode === "All engines" || (engineMode === "Native OS" ? s.mode !== "Docker" : s.mode === "Docker")));
  function connectToDeployment(app?: DeployedApp) {
    const targetApp = app ?? deploymentsList[0];
    const nextForm: Website = {
      ...emptySite,
      projectType: "Proxy Project",
      domain: "",
      target: targetApp?.port ? `http://127.0.0.1:${targetApp.port}` : "http://127.0.0.1:3000",
      proxyPath: "/",
      websocket: true,
      mode: targetApp?.mode === "docker" ? "Docker" : "Native",
      runtime: targetApp?.runtime || "Node.js 22",
      sourceApp: targetApp?.name ?? null,
      notes: targetApp ? `Connected to deployment: ${targetApp.name}` : "Connected deployment domain",
    };
    setEditing(undefined);
    setForm(nextForm);
    setProdOpts(defaultProductionOptions);
    setConfigResult(null);
    setDnsInfo(null);
    setError("");
    setSection("General");
    setOpen(true);
  }
  function handleDeploymentSelect(appName: string) {
    if (!appName) {
      setForm((prev) => ({ ...prev, sourceApp: null }));
      return;
    }
    const app = deploymentsList.find((a) => a.name === appName);
    if (!app) {
      setForm((prev) => ({ ...prev, sourceApp: appName }));
      return;
    }
    setForm((prev) => ({
      ...prev,
      sourceApp: app.name,
      projectType: "Proxy Project",
      target: app.port ? `http://127.0.0.1:${app.port}` : (prev.target || "http://127.0.0.1:3000"),
      proxyPath: prev.proxyPath || "/",
      websocket: true,
      mode: app.mode === "docker" ? "Docker" : "Native",
      runtime: app.runtime || prev.runtime,
      notes: prev.notes && !prev.notes.startsWith("Connected to deployment:") ? prev.notes : `Connected to deployment: ${app.name}`,
    }));
  }
  function edit(site?: Website, type = "Website") {
    setEditing(site?.id);
    setForm(site ? { ...site } : { ...emptySite, projectType: type });
    setProdOpts(defaultProductionOptions);
    setConfigResult(null);
    setDnsInfo(null);
    setError("");
    setSection("General");
    setOpen(true);
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    const domain = form.domain.trim().toLowerCase();
    if (!/^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/i.test(domain)) { setSection("General"); setError("Enter a valid domain, such as example.com."); return; }
    if (sites.some((s) => s.domain === domain && s.id !== editing)) { setSection("General"); setError("This domain already exists."); return; }
    if (!validServerPort(form.port)) { setSection("Server Config"); setError("Listen port must be between 1 and 65535."); return; }
    if (form.serverConfigs[form.engine] !== undefined && !form.serverConfigs[form.engine]?.trim()) { setSection("Server Config"); setError("Server configuration cannot be empty. Reset the template or enter configuration."); return; }
    if (form.projectType === "Proxy Project") {
      try {
        const target = new URL(form.target.trim());
        if (!["http:", "https:"].includes(target.protocol) || target.username || target.password || target.hash) throw new Error("Invalid target");
      } catch { setSection("Hosting"); setError("Enter an HTTP or HTTPS target URL without credentials or fragments."); return; }
      if (!/^\/(?:[^\s?#]*)$/.test(form.proxyPath)) { setSection("Hosting"); setError("Proxy path must start with / and contain no spaces, query or fragment."); return; }
      if (form.host && !/^[a-z0-9.-]+(?::\d{1,5})?$/i.test(form.host)) { setSection("Hosting"); setError("Enter a hostname with an optional port for Host header."); return; }
      if (!/^\d+$/.test(form.timeout) || Number(form.timeout) < 1 || Number(form.timeout) > 600) { setSection("Hosting"); setError("Proxy timeout must be between 1 and 600 seconds."); return; }
    } else if (!/^(\/|[A-Za-z]:[\\/]|\\\\)/.test(form.root.trim())) { setSection("Hosting"); setError("Document root must be an absolute path (e.g. /var/www/site, /Volumes/HDD/websites/site, /mnt/data/site, or D:/websites/site)."); return; }
    const values = { ...form, domain, root: form.root.trim(), redirect: form.ssl && form.redirect };
    if (isTestMode) {
      setSites((current) => editing === undefined ? [...current, { ...values, id: Date.now(), active: true }] : current.map((s) => s.id === editing ? { ...s, ...values } : s));
      setOpen(false); preview(editing === undefined ? "website added" : "website settings saved");
      return;
    }
    try {
      const { id: _ignored, ...payload } = values;
      const syncPayload = { ...payload, envVars: values.envContent };
      const saved = editing === undefined
        ? await websiteApi.create({ ...syncPayload, active: true })
        : await websiteApi.update(editing, syncPayload);
      setSites((current) => editing === undefined ? [saved as Website, ...current] : current.map((s) => s.id === editing ? (saved as Website) : s));
      setOpen(false);
      if (isSubAccountUser) void loadSites(true);
      broadcastSync("website", editing === undefined ? "created" : "updated");
      toast.success(editing === undefined ? "Website created and saved" : "Website settings saved & synced");
    } catch (err: any) {
      setError((err?.detail as any)?.detail || err?.message || "Failed to save website");
    }
  }
  return <>
    <PageHeader
      title="Website"
      desc="Web hosting, proxy projects, HTTPS & real-time .env sync with Deployments"
      action={
        <div className="flex flex-wrap items-center gap-2">
          {!isTestMode && (
            <>
              {isSubAccountUser && subSiteQuota && (
                <Pill tone={subSiteQuota.used >= subSiteQuota.limit ? "warning" : "primary"}>
                  Sites Quota: {subSiteQuota.used} / {subSiteQuota.limit}
                </Pill>
              )}
              <Pill tone="success">● Real-Time Sync</Pill>
              <Button variant="ghost" size="sm" onClick={() => loadSites(false)}>
                <RotateCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
                Refresh
              </Button>
            </>
          )}
          {!isTestMode && deploymentsList.length > 0 && (
            <Button variant="outline" size="sm" disabled={siteQuotaReached} onClick={() => connectToDeployment()}>
              <Rocket className="h-3.5 w-3.5 text-cyan" />Connect Deployment Domain
            </Button>
          )}
          {!isSubAccountUser && (
            <>
              <Button variant="outline" size="sm" onClick={() => openQuickPreset("load_balancer")}><Scale className="h-3.5 w-3.5" />Load Balancer</Button>
              <Button variant="outline" size="sm" onClick={() => openQuickPreset("reverb")}><Radio className="h-3.5 w-3.5" />Reverb Proxy</Button>
            </>
          )}
          <Button variant="outline" disabled={siteQuotaReached} onClick={() => edit(undefined, "Proxy Project")}><Network />Add Proxy Project</Button>
          <Button disabled={siteQuotaReached} onClick={() => edit()}><Plus />Add Website</Button>
        </div>
      }
    />
    <div className="mb-6 grid grid-cols-3 divide-x divide-border border-y border-border py-4">{[{ label: "Websites", value: sites.length, icon: Globe, tone: "text-cyan" }, { label: "Active previews", value: sites.filter((s) => s.active).length, icon: Power, tone: "text-success" }, { label: "HTTPS previews", value: sites.filter((s) => s.ssl).length, icon: ShieldCheck, tone: "text-warning" }].map(({ label, value, icon: Icon, tone }) => <div key={label} className="flex min-w-0 items-center gap-3 px-2 first:pl-0 sm:px-5"><Icon className={cn("hidden size-5 shrink-0 sm:block", tone)} /><div><div className="font-display text-2xl font-semibold">{value.toString().padStart(2, "0")}</div><div className="mt-1 text-xs text-muted-foreground">{label}</div></div></div>)}</div>
    <div className="mb-4 flex flex-wrap gap-2" aria-label="Project types">{["All projects", "Website", "Proxy Project"].map((type) => <Button key={type} variant={projectType === type ? "secondary" : "ghost"} size="sm" aria-pressed={projectType === type} onClick={() => setProjectType(type)}>{type === "Proxy Project" && <Network />}{type}</Button>)}</div>
    <div className="mb-5 flex flex-wrap gap-3"><div className="relative min-w-0 flex-[1_1_220px]"><Search className="absolute left-3 top-3 size-4 text-muted-foreground" /><input aria-label="Search websites" className={cn(inputCls, "pl-10")} placeholder="Search domains, runtimes or targets…" value={query} onChange={(e) => setQuery(e.target.value)} /></div><select aria-label="Website status" className={cn(inputCls, "w-auto flex-[1_1_140px] sm:flex-none")} value={status} onChange={(e) => setStatus(e.target.value)}>{["All statuses", "Active", "Stopped"].map((v) => <option key={v}>{v}</option>)}</select><select aria-label="Website runtime" className={cn(inputCls, "w-auto flex-[1_1_140px] sm:flex-none")} value={runtime} onChange={(e) => setRuntime(e.target.value)}>{["All runtimes", ...runtimes, "Reverse Proxy"].map((v) => <option key={v}>{v}</option>)}</select><select aria-label="Website engine mode" className={cn(inputCls, "w-auto flex-[1_1_140px] sm:flex-none")} value={engineMode} onChange={(e) => setEngineMode(e.target.value)}>{["All engines", "Native OS", "Docker Container"].map((v) => <option key={v}>{v}</option>)}</select></div>
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 className="font-display text-lg font-semibold">Website List <span className="ml-2 text-sm font-normal text-muted-foreground">{visible.length}</span></h2><Pill tone="muted">Native & Docker dual-mode</Pill></div>
    <div className="grid gap-4 xl:grid-cols-2">{visible.map((site) => <article key={site.id} className="min-w-0 rounded-lg border border-border bg-card p-4 transition-colors hover:border-cyan/50 sm:p-5">
      <div className="flex flex-wrap items-start gap-3"><div className={cn("grid size-11 shrink-0 place-items-center rounded-lg", site.active ? "bg-cyan/10 text-cyan" : "bg-muted text-muted-foreground")}><Globe className="size-5" /></div><div className="min-w-0 flex-[1_1_180px]"><div className="flex items-center gap-2"><h3 className="break-all font-display font-semibold">{site.domain}</h3><Pill tone={site.mode === "Docker" ? "primary" : "success"}>{site.mode === "Docker" ? "Docker" : "Native OS"}</Pill></div><p className="mt-1 text-xs text-muted-foreground">{site.notes || "Website preview"}</p></div><Pill tone={site.active ? "success" : "muted"}>{site.active ? "Active" : "Stopped"}</Pill></div>
      <div className="my-5 grid grid-cols-2 gap-4 text-sm"><div><span className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground"><Code2 className="size-3.5" />{site.projectType === "Proxy Project" ? "Project type" : "Runtime"}</span>{site.projectType === "Proxy Project" ? "Reverse Proxy" : site.runtime}</div><div><span className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground"><Server className="size-3.5" />Web server & Mode</span>{site.engine} · {site.mode === "Docker" ? "Docker" : "Native"}</div><div className="col-span-2"><span className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground"><FolderOpen className="size-3.5" />{site.projectType === "Proxy Project" ? "Proxy target" : "Document root"}</span><span className="break-all font-mono text-xs">{site.projectType === "Proxy Project" ? site.target : site.root}</span></div>{site.projectType === "Proxy Project" && <div className="col-span-2 flex flex-wrap gap-3 text-xs text-muted-foreground"><span>Path: {site.proxyPath}</span><span>WebSocket: {site.websocket ? "On" : "Off"}</span><span>Timeout: {site.timeout}s</span></div>}</div>
      <div className={cn("mb-4 flex items-center justify-between gap-2 rounded-md px-3 py-2 text-xs", site.ssl ? "bg-success/5 text-success" : "bg-warning/5 text-warning")}><span className="flex items-center gap-2"><ShieldCheck className="size-4" />{site.ssl ? "HTTPS enabled" : "HTTP only"}</span><span>{site.redirect ? "HTTPS redirect" : "No redirect"}</span></div>
      <div className="mb-4 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
        <span>
          .env:{" "}
          {site.envEnabled
            ? isTestMode
              ? "Preview enabled"
              : `Synced (${(site.envContent || site.envVars || "").split(/\r?\n/).filter((l: string) => { const t = l.trim(); return t && !t.startsWith("#") && t.includes("="); }).length} vars)`
            : "Not configured"}
        </span>
        <span>Database: {site.database}</span>
        {!isTestMode && site.storageVolume && (site.storageVolume.is_external || (site.storageVolume.mountpoint && site.storageVolume.mountpoint !== "/")) && (
          <span
            title={`Hosted on ${site.storageVolume.label} (${site.storageVolume.mountpoint}) · ${site.storageVolume.free_formatted || ""} free`}
            className={cn(
              "inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-mono text-[11px] font-medium",
              site.storageVolume.is_external
                ? "bg-success/15 text-success"
                : "bg-secondary text-foreground/80"
            )}
          >
            {site.storageVolume.is_external ? "External HDD" : "Block Disk"}: {site.storageVolume.label} ({site.storageVolume.mountpoint})
          </span>
        )}
        {!isTestMode && site.sourceApp && (
          <Link to="/deployments" className="inline-flex items-center gap-1 rounded-full bg-cyan/10 px-2 py-0.5 text-[11px] font-medium text-cyan hover:underline">
            Deploy: {site.sourceApp} <ArrowUpRight className="h-3 w-3" />
          </Link>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4"><Button variant="outline" size="sm" onClick={() => edit(site)}><Settings2 />Settings</Button>{!isTestMode && <Button variant="outline" size="sm" className="border-cyan/40 text-cyan" onClick={() => openDomainModal(site)}><Link2 className="h-3.5 w-3.5" />Connect Domain</Button>}{site.isWordPress && !isTestMode && <Button variant="outline" size="sm" className="border-cyan/40 text-cyan" onClick={() => openWordPressModal(site)}><Globe className="h-3.5 w-3.5" />WordPress</Button>}{!isTestMode && (site.isWordPress || (site.database && site.database !== "None")) && <Button variant="outline" size="sm" onClick={() => { const parts = (site.database || "").split(" · "); handleDbAutoLogin({ site_id: site.id, database: parts[0] && parts[0] !== "None" ? parts[0] : undefined, engine: parts[1] }); }}><Database className="h-3.5 w-3.5" />DB Admin</Button>}<Button variant="ghost" size="sm" onClick={async () => { const confirmed = await confirmAction({ title: site.active ? `Stop Website "${site.domain}"?` : `Start Website "${site.domain}"?`, description: site.active ? `Confirm taking "${site.domain}" offline in ${site.engine}.` : `Confirm bringing "${site.domain}" online in ${site.engine}.`, target: `${site.domain} (${site.engine})`, category: "Website Control", impact: site.active ? "Incoming HTTP/HTTPS requests to this domain will stop being served until restarted." : "This domain's virtual host configuration will be enabled and served.", tone: site.active ? "danger" : "info", confirmLabel: site.active ? "Yes, Stop Website" : "Yes, Start Website" }); if (!confirmed) return; if (isTestMode) { setSites((rows) => rows.map((s) => s.id === site.id ? { ...s, active: !s.active } : s)); preview(`${site.active ? "stop" : "start"}: ${site.domain}`); return; } try { const updated = await websiteApi.toggle(site.id); setSites((rows) => rows.map((s) => s.id === site.id ? (updated as Website) : s)); broadcastSync("website", "toggled"); toast.success(`${updated.active ? "Started" : "Stopped"} ${site.domain}.`); } catch (err: any) { toast.error(err?.message || "Failed to toggle website."); } }}><Power />{site.active ? "Stop" : "Start"}</Button><Button variant="ghost" size="sm" onClick={async () => { const newMode = site.mode === "Docker" ? "Native" : "Docker"; const confirmed = await confirmAction({ title: `Switch "${site.domain}" to ${newMode} Mode?`, description: `Confirm switching execution mode for "${site.domain}" from ${site.mode || "Native"} to ${newMode}.`, target: `${site.domain} -> ${newMode}`, category: "Website Runtime Mode", impact: "Web server configuration and routing metadata will update to reflect the selected runtime mode.", tone: "warning", confirmLabel: `Yes, Switch to ${newMode}` }); if (!confirmed) return; if (isTestMode) { setSites((rows) => rows.map((s) => s.id === site.id ? { ...s, mode: newMode } : s)); toast.success(`${site.domain} switched to ${newMode} mode`); return; } try { const { id: _ignored, ...payload } = site; const updated = await websiteApi.update(site.id, { ...payload, envVars: payload.envVars ?? payload.envContent ?? "", mode: newMode }); setSites((rows) => rows.map((s) => s.id === site.id ? (updated as Website) : s)); broadcastSync("website", "mode_switched"); toast.success(`${site.domain} switched to ${newMode} mode.`); } catch (err: any) { toast.error(err?.message || "Failed to switch mode."); } }}>{site.mode === "Docker" ? <Cpu className="h-3.5 w-3.5" /> : <Box className="h-3.5 w-3.5" />}{site.mode === "Docker" ? "To Native" : "To Docker"}</Button>{isTestMode ? <Button asChild size="sm" variant="ghost"><Link to="/logs" search={{ category: "Website" }}><ArrowUpRight />Logs</Link></Button> : <Button size="sm" variant="ghost" onClick={() => openLogsModal(site)}><FileCode2 />Logs</Button>}{site.projectType === "Website" && <Button variant="ghost" size="sm" onClick={() => setFolder(site)}><FolderOpen />Project folder</Button>}<Button variant="ghost" size="icon" className="ml-auto text-destructive" title="Delete website preview" aria-label={`Delete ${site.domain}`} onClick={() => setRemoving(site)}><Trash2 /></Button></div>
    </article>)}</div>
    {visible.length === 0 && <div className="py-16 text-center"><Globe className="mx-auto mb-4 size-8 text-muted-foreground" /><h3 className="font-semibold">{loading ? "Loading websites..." : "No websites found"}</h3><Button variant="outline" className="mt-4" onClick={() => { setQuery(""); setStatus("All statuses"); setRuntime("All runtimes"); setProjectType("All projects"); setEngineMode("All engines"); }}>Clear filters</Button></div>}

    <Dialog open={open} onOpenChange={setOpen}><DialogContent className={cn("max-h-[90dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-lg transition-all", section === "Server Config" ? "max-w-3xl" : "max-w-xl")}><DialogHeader><DialogTitle>{editing === undefined ? (form.projectType === "Proxy Project" ? "Add Proxy Project" : "Add Website") : "Website Settings"}</DialogTitle><DialogDescription>{isTestMode ? `${editing === undefined ? "New website preview" : form.domain} · Demo only` : `${editing === undefined ? "New website" : form.domain} · Persisted host configuration`}</DialogDescription></DialogHeader>
      <div className="grid grid-cols-2 gap-1 border-b border-border sm:grid-cols-3" role="tablist" aria-label="Website settings">{sections.map(({ name, icon: Icon }) => <Button key={name} type="button" role="tab" aria-selected={section === name} variant="ghost" className={cn("rounded-none border-b-2 border-transparent px-2 text-xs", section === name && "border-cyan text-cyan")} onClick={() => setSection(name)}><Icon />{name}</Button>)}</div>
      <form onSubmit={save} className="space-y-5" noValidate>
        {section === "General" && <>
          {!isTestMode && deploymentsList.length > 0 && (
            <label className="block space-y-2 rounded-lg border border-cyan/30 bg-cyan/5 p-3 text-sm">
              <span className="flex items-center gap-1.5 font-medium text-foreground">
                <Link2 className="size-3.5 text-cyan" /> Link to Deployment (optional — auto-fills reverse proxy port)
              </span>
              <select
                aria-label="Linked deployment"
                className={inputCls}
                value={form.sourceApp || ""}
                onChange={(e) => handleDeploymentSelect(e.target.value)}
              >
                <option value="">Standalone Website / Custom Proxy</option>
                {deploymentsList.map((app) => (
                  <option key={app.id} value={app.name}>
                    {app.name} ({app.runtime || "App"}{app.port ? ` · :${app.port}` : ""}{app.domain ? ` · ${app.domain}` : ""})
                  </option>
                ))}
              </select>
              {form.sourceApp && (
                <p className="text-[11px] text-muted-foreground">
                  Traffic for your custom domain will proxy to <span className="font-mono text-cyan">{form.target || "http://127.0.0.1:3000"}</span> and stay synced with deployment <span className="font-mono text-foreground">{form.sourceApp}</span>.
                </p>
              )}
            </label>
          )}
          <label className="block space-y-2 text-sm"><span>Project type</span><select aria-label="Project type" className={inputCls} value={form.projectType} onChange={(e) => setForm({ ...form, projectType: e.target.value })}><option>Website</option><option>Proxy Project</option></select></label>
          <label className="block space-y-2 text-sm"><span>Execution Mode</span><select aria-label="Execution mode" className={inputCls} value={form.mode || "Native"} onChange={(e) => setForm({ ...form, mode: e.target.value as any })}><option value="Native">Native OS (Direct host daemon)</option><option value="Docker">Docker Container</option></select></label>
          <div className="space-y-2 text-sm">
            <span>Domain</span>
            <div className="flex gap-2">
              <input aria-label="Domain" className={inputCls} placeholder="example.com or app.example.com" value={form.domain} onChange={(e) => { setDnsInfo(null); setForm({ ...form, domain: e.target.value }); }} />
              {!isTestMode && (
                <Button
                  type="button"
                  variant="outline"
                  disabled={dnsChecking || !form.domain.trim()}
                  onClick={async () => {
                    setDnsChecking(true);
                    try {
                      if (editing !== undefined) {
                        const res = await websiteApi.connectDomain(editing, form.domain.trim());
                        if (res.server_ip) setServerPublicIp(res.server_ip);
                        setDnsInfo(res);
                        setSites((cur) => cur.map((s) => (s.id === editing ? (res.website as Website) : s)));
                        toast.success(res.dns_record_hint);
                      } else {
                        const res = await websiteApi.getDnsInfo(form.domain.trim());
                        if (res.server_ip) setServerPublicIp(res.server_ip);
                        setDnsInfo(res);
                        toast.success(res.dns_record_hint);
                      }
                    } catch (err: any) {
                      toast.error((err?.detail as any)?.detail || err?.message || "Domain check failed");
                    } finally {
                      setDnsChecking(false);
                    }
                  }}
                >
                  {dnsChecking ? "Checking..." : editing !== undefined ? "Connect" : "Check DNS"}
                </Button>
              )}
            </div>
            {!isTestMode && (
              <DomainDnsGuide
                domain={form.domain}
                dnsInfo={dnsInfo}
                fallbackServerIp={serverPublicIp}
                compact
              />
            )}
          </div>
          <label className="block space-y-2 text-sm"><span>Notes</span><input aria-label="Notes" className={inputCls} placeholder="Production website" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></label>
          {form.projectType === "Website" && <label className="block space-y-2 text-sm"><span>Runtime</span><select aria-label="Runtime" className={inputCls} value={form.runtime} onChange={(e) => setForm({ ...form, runtime: e.target.value })}>{runtimes.map((r) => <option key={r}>{r}</option>)}</select></label>}
        </>}
        {section === "Hosting" && <>{form.projectType === "Proxy Project" ? <><label className="block space-y-2 text-sm"><span>Target URL</span><input aria-label="Target URL" className={inputCls} placeholder="http://127.0.0.1:3000" value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} /></label><div className="grid grid-cols-2 gap-3"><label className="block space-y-2 text-sm"><span>Proxy path</span><input aria-label="Proxy path" className={inputCls} value={form.proxyPath} onChange={(e) => setForm({ ...form, proxyPath: e.target.value })} /></label><label className="block space-y-2 text-sm"><span>Timeout (seconds)</span><input aria-label="Timeout (seconds)" type="number" min="1" max="600" className={inputCls} value={form.timeout} onChange={(e) => setForm({ ...form, timeout: e.target.value })} /></label></div><label className="block space-y-2 text-sm"><span>Host header</span><input aria-label="Host header" className={inputCls} placeholder="Use target hostname" value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} /></label><div className="flex items-center justify-between"><label htmlFor="proxy-websocket" className="text-sm">WebSocket support</label><Switch id="proxy-websocket" checked={form.websocket} onCheckedChange={(websocket) => setForm({ ...form, websocket })} /></div></> : <>{!isSubAccountUser && <StorageDrivePicker purpose="websites" label="Host on Block Storage / External HDD" value={form.root} subFolder={form.domain.trim() || "mysite"} allowDefaultEmpty={false} compact onChange={(nextRoot) => setForm({ ...form, root: nextRoot })} />}<label className="block space-y-2 text-sm"><span>Document root</span><input aria-label="Document root" className={`${inputCls} font-mono`} placeholder="/var/www/site, /Volumes/MyHDD/CrossPanel/websites/site, or D:/CrossPanel/websites/site" value={form.root} onChange={(e) => setForm({ ...form, root: e.target.value })} /></label></>}<label className="block space-y-2 text-sm"><span>Web server</span><select aria-label="Web server" className={inputCls} value={form.engine} onChange={(e) => setForm({ ...form, engine: e.target.value })}><option>Nginx</option><option>Apache</option></select></label>{form.projectType === "Website" && <label className="block space-y-2 text-sm"><span>Default document</span><input aria-label="Default document" className={inputCls} value={form.index} onChange={(e) => setForm({ ...form, index: e.target.value })} /></label>}</>}
        {section === "HTTPS" && <><div className="flex items-center justify-between gap-4 border-b border-border pb-4"><label htmlFor="website-ssl" className="text-sm">Enable HTTPS</label><Switch id="website-ssl" checked={form.ssl} onCheckedChange={(ssl) => setForm({ ...form, ssl, redirect: ssl && form.redirect })} /></div><div className="flex items-center justify-between gap-4"><label htmlFor="website-redirect" className="text-sm">Redirect HTTP to HTTPS</label><Switch id="website-redirect" disabled={!form.ssl} checked={form.redirect} onCheckedChange={(redirect) => setForm({ ...form, redirect })} /></div><div className="border-y border-border py-4 text-sm"><div className="flex items-center gap-2"><ShieldCheck className="size-4 text-cyan" />{isTestMode ? "Certificate preview" : "Free SSL Certificate"}</div><p className="mt-2 text-xs text-muted-foreground">{isTestMode ? (form.ssl ? "HTTPS selected · No certificate issued or verified" : "HTTPS disabled in preview") : (form.ssl ? "HTTPS enabled · Click below to issue or renew Let's Encrypt / local TLS certificate." : "Enable HTTPS or click Issue Free SSL to generate a certificate automatically.")}</p></div>{isTestMode ? <Button variant="outline" type="button" disabled={!form.ssl} onClick={() => preview("certificate renewal")}><RotateCw />Preview renewal</Button> : <Button variant="outline" type="button" disabled={editing === undefined} onClick={async () => { if (editing === undefined) return; try { const res = await websiteApi.issueSsl(editing); setForm((f) => ({ ...f, ssl: true, redirect: true, sslCertPath: res.cert_path, sslKeyPath: res.key_path })); setSites((cur) => cur.map((s) => s.id === editing ? (res.website as Website) : s)); toast.success(res.message); } catch (err: any) { toast.error(err?.message || "Failed to issue SSL"); } }}><ShieldCheck />{form.ssl ? "Renew Free SSL" : "Issue Free SSL"}</Button>}</>}
        {section === "Server Config" && (() => {
          const activeConfig = form.serverConfigs[form.engine] ?? buildSiteConfig(form);
          const resolvedPreset = prodOpts.preset === "auto" ? detectProductionPreset(form) : prodOpts.preset;
          const isPhpPreset = resolvedPreset === "php_fpm" || resolvedPreset === "laravel" || resolvedPreset === "wordpress";
          const audit = analyzeServerConfig(activeConfig, form.engine);
          return <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <label className="block space-y-1.5 text-sm">
                <span>Web server</span>
                <select aria-label="Configuration engine" className={inputCls} value={form.engine} onChange={(e) => { setConfigResult(null); setForm({ ...form, engine: e.target.value }); }}>
                  <option>Nginx</option>
                  <option>Apache</option>
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Listen port</span>
                <input aria-label="Listen port" type="number" min="1" max="65535" className={inputCls} value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Max body size</span>
                <select aria-label="Max body size" className={inputCls} value={prodOpts.clientMaxBodySize} onChange={(e) => applyProductionOptions({ clientMaxBodySize: e.target.value })}>
                  {["16M", "64M", "128M", "256M", "512M"].map((sz) => <option key={sz} value={sz}>{sz}</option>)}
                </select>
              </label>
              {isPhpPreset ? (
                <label className="block space-y-1.5 text-sm">
                  <span>PHP-FPM</span>
                  <input aria-label="PHP-FPM upstream" className={inputCls} placeholder="127.0.0.1:9000" value={prodOpts.phpFpmUpstream} onChange={(e) => applyProductionOptions({ phpFpmUpstream: e.target.value })} />
                </label>
              ) : (
                <div className="flex flex-col justify-end pb-1">
                  <Pill tone={audit.score >= 5 ? "success" : "warning"}>
                    Production {audit.score}/{audit.total}
                  </Pill>
                </div>
              )}
            </div>

            <div className="space-y-2 rounded-lg border border-border bg-secondary/25 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                  <Sparkles className="size-3.5 text-cyan" /> Production Presets ({form.engine})
                </span>
                <span className="text-[11px] text-muted-foreground">
                  Active profile: <span className="font-mono text-foreground">{resolvedPreset}</span>
                </span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {PRODUCTION_PRESETS.map((p) => (
                  <Button
                    key={p.id}
                    type="button"
                    size="sm"
                    variant={prodOpts.preset === p.id ? "secondary" : "outline"}
                    className={cn("h-7 px-2.5 text-xs", prodOpts.preset === p.id && "border-cyan/60 text-cyan")}
                    title={p.description}
                    onClick={() => applyProductionOptions({ preset: p.id as ProductionPreset })}
                  >
                    {p.label}
                  </Button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-border/70 pt-2.5 text-xs">
                {([
                  ["gzip", form.engine === "Apache" ? "Deflate/Gzip" : "Gzip"],
                  ["securityHeaders", "Security Headers & HSTS"],
                  ["staticCache", "Static Asset Cache"],
                  ["blockSensitiveFiles", "Block .env / Dotfiles"],
                  ["http2", "HTTP/2"],
                  ["rateLimit", "Rate Limit"],
                  ["cors", "CORS Headers"],
                ] as const).map(([key, label]) => (
                  <label key={key} className="inline-flex cursor-pointer items-center gap-1.5 text-muted-foreground hover:text-foreground">
                    <input
                      type="checkbox"
                      className="accent-cyan"
                      checked={prodOpts[key]}
                      onChange={(e) => applyProductionOptions({ [key]: e.target.checked })}
                    />
                    <span>{label}</span>
                  </label>
                ))}
                {prodOpts.rateLimit && form.engine === "Nginx" && (
                  <label className="inline-flex items-center gap-1.5 text-muted-foreground">
                    <span>Limit:</span>
                    <input
                      aria-label="Rate limit requests per second"
                      type="number"
                      min="1"
                      max="1000"
                      className="h-6 w-16 rounded border border-border bg-background px-1.5 font-mono text-xs text-foreground"
                      value={prodOpts.rateLimitRps}
                      onChange={(e) => applyProductionOptions({ rateLimitRps: Math.max(1, Number(e.target.value) || 30) })}
                    />
                    <span>req/s</span>
                  </label>
                )}
              </div>

              {resolvedPreset === "load_balancer" && (
                <div className="space-y-2.5 border-t border-border/70 pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                      <Scale className="size-3.5 text-cyan" /> Load Balancer Upstream Pool
                    </span>
                    <div className="flex items-center gap-2">
                      <select
                        aria-label="Load balancer algorithm"
                        className="h-7 rounded-md border border-border bg-background px-2 text-xs text-foreground"
                        value={prodOpts.loadBalancerMethod}
                        onChange={(e) => applyProductionOptions({ loadBalancerMethod: e.target.value as LoadBalancerMethod })}
                      >
                        <option value="least_conn">Least Connections</option>
                        <option value="round_robin">Round Robin</option>
                        <option value="ip_hash">IP Hash / Sticky</option>
                      </select>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-7 px-2 text-xs"
                        onClick={() => {
                          const nextPort = 3001 + prodOpts.upstreams.length;
                          applyProductionOptions({
                            upstreams: [
                              ...prodOpts.upstreams,
                              { address: `127.0.0.1:${nextPort}`, weight: 1, maxFails: 3, failTimeout: "30s", backup: false },
                            ],
                          });
                        }}
                      >
                        <Plus className="size-3" />Add Node
                      </Button>
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    {prodOpts.upstreams.map((node, idx) => (
                      <div key={idx} className="grid grid-cols-[1fr_72px_auto_auto] items-center gap-2">
                        <input
                          aria-label={`Backend node ${idx + 1} address`}
                          className="h-8 rounded-md border border-border bg-background px-2.5 font-mono text-xs text-foreground"
                          placeholder="127.0.0.1:3001"
                          value={node.address}
                          onChange={(e) => {
                            const next = prodOpts.upstreams.map((u, i) => i === idx ? { ...u, address: e.target.value } : u);
                            applyProductionOptions({ upstreams: next });
                          }}
                        />
                        <input
                          aria-label={`Backend node ${idx + 1} weight`}
                          type="number"
                          min="1"
                          max="100"
                          title="Weight"
                          className="h-8 rounded-md border border-border bg-background px-2 font-mono text-xs text-foreground"
                          value={node.weight ?? 1}
                          onChange={(e) => {
                            const next = prodOpts.upstreams.map((u, i) => i === idx ? { ...u, weight: Math.max(1, Number(e.target.value) || 1) } : u);
                            applyProductionOptions({ upstreams: next });
                          }}
                        />
                        <label
                          className={cn(
                            "inline-flex items-center gap-1 text-[11px]",
                            prodOpts.loadBalancerMethod === "ip_hash" && form.engine === "Nginx"
                              ? "cursor-not-allowed text-muted-foreground/50"
                              : "cursor-pointer text-muted-foreground"
                          )}
                          title={prodOpts.loadBalancerMethod === "ip_hash" && form.engine === "Nginx" ? "Nginx ip_hash does not support backup servers" : "Standby failover node"}
                        >
                          <input
                            type="checkbox"
                            className="accent-cyan"
                            disabled={prodOpts.loadBalancerMethod === "ip_hash" && form.engine === "Nginx"}
                            checked={Boolean(node.backup)}
                            onChange={(e) => {
                              const next = prodOpts.upstreams.map((u, i) => i === idx ? { ...u, backup: e.target.checked } : u);
                              applyProductionOptions({ upstreams: next });
                            }}
                          />
                          Backup
                        </label>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          className="size-7 text-muted-foreground hover:text-destructive"
                          disabled={prodOpts.upstreams.length <= 1}
                          aria-label={`Remove node ${idx + 1}`}
                          onClick={() => {
                            const next = prodOpts.upstreams.filter((_, i) => i !== idx);
                            applyProductionOptions({ upstreams: next });
                          }}
                        >
                          <Trash2 className="size-3.5" />
                        </Button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {resolvedPreset === "reverb" && (
                <div className="space-y-2.5 border-t border-border/70 pt-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                      <Radio className="size-3.5 text-cyan" /> Laravel Reverb WebSocket Proxy
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      Routes <span className="font-mono text-foreground">/app</span> &amp; <span className="font-mono text-foreground">/apps</span> with 3600s WS timeout
                    </span>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="block space-y-1 text-xs">
                      <span className="text-muted-foreground">Reverb server upstream (host:port)</span>
                      <input
                        aria-label="Reverb upstream"
                        className="h-8 w-full rounded-md border border-border bg-background px-2.5 font-mono text-xs text-foreground"
                        placeholder="127.0.0.1:8080"
                        value={prodOpts.reverbUpstream}
                        onChange={(e) => applyProductionOptions({ reverbUpstream: e.target.value })}
                      />
                    </label>
                    <label className="block space-y-1 text-xs">
                      <span className="text-muted-foreground">Reverb hosting mode</span>
                      <select
                        aria-label="Reverb hosting mode"
                        className="h-8 w-full rounded-md border border-border bg-background px-2 text-xs text-foreground"
                        value={prodOpts.reverbCoHostLaravel ? "cohost" : "dedicated"}
                        onChange={(e) => applyProductionOptions({ reverbCoHostLaravel: e.target.value === "cohost" })}
                      >
                        <option value="cohost">Co-host with Laravel (PHP-FPM + /app &amp; /apps)</option>
                        <option value="dedicated">Dedicated Reverb Domain (proxy / → Reverb WS)</option>
                      </select>
                    </label>
                  </div>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {audit.checks.map((c) => (
                <span
                  key={c.id}
                  className={cn(
                    "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px]",
                    c.passed
                      ? "border-success/30 bg-success/10 text-success"
                      : "border-border bg-secondary/40 text-muted-foreground"
                  )}
                >
                  {c.passed ? <CheckCircle2 className="size-3" /> : <AlertTriangle className="size-3 text-warning" />}
                  {c.label}
                </span>
              ))}
            </div>
            {audit.warnings.length > 0 && (
              <div className="rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
                {audit.warnings.map((w) => <div key={w}>• {w}</div>)}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2">
              <Pill tone="muted">
                {form.serverConfigs[form.engine] === undefined
                  ? isTestMode ? "Demo template" : "Production template"
                  : isTestMode ? "Custom preview" : "Custom config"}
              </Pill>
              <div className="flex flex-wrap gap-2">
                {!isTestMode && editing !== undefined && (
                  <>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={configBusy !== null}
                      onClick={async () => {
                        setConfigBusy("test");
                        setConfigResult(null);
                        try {
                          const res = await websiteApi.testConfig(editing, form.engine, activeConfig);
                          setConfigResult({
                            ok: res.syntax_ok,
                            title: res.message,
                            output: res.output,
                            warnings: res.warnings || [],
                            writtenPaths: [],
                          });
                          if (res.syntax_ok) toast.success(res.message);
                          else toast.error(res.output || `${form.engine} syntax check failed`);
                        } catch (err: any) {
                          toast.error(err?.message || "Failed to test server config");
                        } finally {
                          setConfigBusy(null);
                        }
                      }}
                    >
                      <CheckCircle2 className="size-3.5" />
                      {configBusy === "test" ? "Testing..." : form.engine === "Apache" ? "Test (apachectl -t)" : "Test (nginx -t)"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      disabled={configBusy !== null}
                      onClick={async () => {
                        setConfigBusy("apply");
                        setConfigResult(null);
                        try {
                          const res = await websiteApi.applyConfig(editing, form.engine, activeConfig);
                          setConfigResult({
                            ok: res.success,
                            title: res.message,
                            output: res.output,
                            warnings: res.warnings || [],
                            writtenPaths: res.written_paths || [],
                            ...(res.command ? { command: res.command } : {}),
                          });
                          if (res.success) toast.success(res.message);
                          else toast.error(res.output || "Config check failed");
                        } catch (err: any) {
                          toast.error(err?.message || "Failed to apply server config");
                        } finally {
                          setConfigBusy(null);
                        }
                      }}
                    >
                      {configBusy === "apply" ? "Applying..." : "Apply & Reload"}
                    </Button>
                  </>
                )}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={async () => {
                    await navigator.clipboard?.writeText(activeConfig);
                    toast.success(`${form.engine} config copied`);
                  }}
                >
                  <Copy className="size-3.5" />Copy
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => handleDownloadConfig(form.engine, form.domain, activeConfig)}
                >
                  <Download className="size-3.5" />.conf
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    const configs = { ...form.serverConfigs };
                    delete configs[form.engine];
                    setForm({ ...form, serverConfigs: configs });
                    setConfigResult(null);
                    setError("");
                  }}
                >
                  <RotateCw />Reset template
                </Button>
              </div>
            </div>

            <label className="block space-y-2 text-sm">
              <span>{form.engine} configuration</span>
              <textarea
                aria-label="Server configuration"
                spellCheck={false}
                rows={16}
                className={cn(inputCls, "h-auto resize-y py-3 font-mono text-xs leading-5")}
                value={activeConfig}
                onChange={(e) => setForm({ ...form, serverConfigs: { ...form.serverConfigs, [form.engine]: e.target.value } })}
              />
            </label>

            {configResult && (
              <div className={cn("space-y-2 rounded-lg border p-3 text-xs", configResult.ok ? "border-success/40 bg-success/5" : "border-destructive/40 bg-destructive/5")}>
                <div className={cn("font-semibold", configResult.ok ? "text-success" : "text-destructive")}>
                  {configResult.title}
                </div>
                {configResult.output && (
                  <pre className="max-h-36 overflow-auto whitespace-pre-wrap break-all rounded bg-secondary/60 p-2 font-mono text-[11px] text-foreground">
                    {configResult.output}
                  </pre>
                )}
                {configResult.writtenPaths.length > 0 && (
                  <div className="text-muted-foreground">
                    Saved to: <span className="font-mono text-foreground">{configResult.writtenPaths.join(", ")}</span>
                  </div>
                )}
                {configResult.warnings.length > 0 && (
                  <div className="text-warning">
                    {configResult.warnings.map((w) => <div key={w}>⚠ {w}</div>)}
                  </div>
                )}
                {configResult.command && (
                  <div className="space-y-1.5 border-t border-border/60 pt-2">
                    <div className="flex items-center justify-between gap-2 text-muted-foreground">
                      <span className="flex items-center gap-1"><Terminal className="size-3.5" />System vhost directory requires sudo — run in Terminal:</span>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-6 px-2 text-[11px]"
                        onClick={async () => {
                          await navigator.clipboard?.writeText(configResult.command || "");
                          toast.success("Deploy command copied");
                        }}
                      >
                        <Copy className="size-3" />Copy command
                      </Button>
                    </div>
                    <pre className="overflow-x-auto rounded bg-secondary/80 p-2 font-mono text-[11px] text-foreground">
                      {configResult.command}
                    </pre>
                  </div>
                )}
              </div>
            )}

            <p className="text-xs text-muted-foreground">
              {isTestMode
                ? "Production Nginx & Apache vhost templates with TLS 1.2/1.3, HTTP/2, security headers, gzip, caching, and WebSocket proxy support."
                : "Test syntax before reloading. CrossPanel automatically rolls back live system vhosts if Nginx or Apache reports a syntax error."}
            </p>
          </>;
        })()}
        {section === "Environment" && <WebsiteEnvironment value={form} sourceApp={form.sourceApp} onChange={(value) => setForm({ ...form, ...value })} />}
        {section === "Database" && <WebsiteDatabase value={form} onChange={(value) => setForm({ ...form, ...value })} onOpenDbAdmin={(dbSel) => { const parts = (dbSel || "").split(" · "); handleDbAutoLogin({ site_id: editing, database: parts[0] && parts[0] !== "None" ? parts[0] : undefined, engine: parts[1] }); }} />}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <div className="flex justify-end gap-2 border-t border-border pt-4"><Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button><Button type="submit">{editing === undefined ? (form.projectType === "Proxy Project" ? "Add Proxy Project" : "Add Website") : "Save Changes"}</Button></div>
      </form>
    </DialogContent></Dialog>
    <Dialog open={removing !== null} onOpenChange={(value) => { if (!value) setRemoving(null); }}><DialogContent className="w-[calc(100%-2rem)] rounded-lg"><DialogHeader><DialogTitle>{isTestMode ? "Delete website preview?" : "Delete website?"}</DialogTitle><DialogDescription>{isTestMode ? `${removing?.domain} will be removed from this demo list only. No website files, domains or databases will be deleted.` : `Remove ${removing?.domain} from CrossPanel website configuration?`}</DialogDescription></DialogHeader><div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setRemoving(null)}>Cancel</Button><Button variant="destructive" onClick={async () => { if (!removing) return; if (isTestMode) { setSites((rows) => rows.filter((s) => s.id !== removing.id)); setRemoving(null); preview("website removed"); return; } try { await websiteApi.remove(removing.id); setSites((rows) => rows.filter((s) => s.id !== removing.id)); setRemoving(null); if (isSubAccountUser) void loadSites(true); broadcastSync("website", "deleted"); toast.success("Website removed"); } catch (err: any) { toast.error((err?.detail as any)?.detail || err?.message || "Failed to remove website"); } }}><Trash2 />{isTestMode ? "Delete preview" : "Delete"}</Button></div></DialogContent></Dialog>
    <Dialog open={folder !== null} onOpenChange={(value) => { if (!value) setFolder(null); }}><DialogContent className="max-h-[85dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-lg"><DialogHeader><DialogTitle>Project folder</DialogTitle><DialogDescription>{folder?.domain} · {isTestMode ? "Sample files only, no server files accessed" : "Real project directory"}</DialogDescription></DialogHeader>{folder && <WebsiteFolderPreview root={folder.root} runtime={folder.runtime} envEnabled={folder.envEnabled} />}</DialogContent></Dialog>

    <Dialog open={wpModal !== null} onOpenChange={(value) => { if (!value) setWpModal(null); }}>
      <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-lg">
        <DialogHeader>
          <DialogTitle>WordPress Control · {wpModal?.site.domain}</DialogTitle>
          <DialogDescription>Manage wp-config.php, debug mode, maintenance mode, and plugins</DialogDescription>
        </DialogHeader>
        {wpModal?.loading ? (
          <p className="py-8 text-center text-sm text-muted-foreground">Inspecting WordPress installation...</p>
        ) : wpModal?.info && (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-secondary/30 p-3 text-xs sm:grid-cols-4">
              <div><div className="text-muted-foreground">WordPress</div><div className="mt-1 font-mono font-semibold">v{wpModal.info.version}</div></div>
              <div><div className="text-muted-foreground">wp-config.php</div><div className="mt-1 font-semibold">{wpModal.info.has_config ? "Configured" : "Not created"}</div></div>
              <div><div className="text-muted-foreground">WP_DEBUG</div><div className="mt-1 font-semibold">{wpModal.info.wp_debug ? "Enabled" : "Disabled"}</div></div>
              <div><div className="text-muted-foreground">Maintenance</div><div className="mt-1 font-semibold">{wpModal.info.maintenance ? "Active" : "Normal"}</div></div>
            </div>
            {wpModal.info.has_config && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3 text-xs">
                <div>
                  <span className="font-semibold">Database:</span> <span className="font-mono">{wpModal.info.db_name}</span> ({wpModal.info.db_user}@{wpModal.info.db_host})
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleDbAutoLogin({
                    engine: "MariaDB",
                    database: wpModal.info!.db_name,
                    host: wpModal.info!.db_host,
                    username: wpModal.info!.db_user,
                  })}
                >
                  <Database className="h-3.5 w-3.5" />1-Click DB Admin
                </Button>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" onClick={() => window.open(wpModal.info!.site_url, "_blank")}><ArrowUpRight className="h-3.5 w-3.5" />Open Site</Button>
              <Button size="sm" variant="outline" onClick={() => window.open(wpModal.info!.admin_url, "_blank")}><ArrowUpRight className="h-3.5 w-3.5" />WP Admin</Button>
              {!wpModal.info.has_config && wpModal.info.has_sample && (
                <Button size="sm" disabled={wpBusy} onClick={() => runWordPressAction("create_config")}>Create wp-config.php</Button>
              )}
              {wpModal.info.has_config && (
                <Button size="sm" variant="outline" disabled={wpBusy} onClick={() => runWordPressAction("toggle_debug")}>
                  {wpModal.info.wp_debug ? "Disable WP_DEBUG" : "Enable WP_DEBUG"}
                </Button>
              )}
              <Button size="sm" variant={wpModal.info.maintenance ? "destructive" : "outline"} disabled={wpBusy} onClick={() => runWordPressAction("toggle_maintenance")}>
                {wpModal.info.maintenance ? "Disable Maintenance" : "Enable Maintenance"}
              </Button>
            </div>
            <div className="space-y-3 border-t border-border pt-4">
              <div className="flex gap-2">
                <input
                  className={inputCls}
                  placeholder="WordPress.org plugin slug (e.g. classic-editor, woocommerce)"
                  value={wpPluginSlug}
                  onChange={(e) => setWpPluginSlug(e.target.value)}
                />
                <Button
                  size="sm"
                  disabled={wpBusy || !wpPluginSlug.trim()}
                  onClick={async () => {
                    await runWordPressAction("install_plugin", { slug: wpPluginSlug.trim() });
                    setWpPluginSlug("");
                  }}
                >
                  Install Plugin
                </Button>
              </div>
              <div>
                <div className="mb-2 text-xs font-semibold text-muted-foreground">Installed Plugins ({wpModal.info.plugins.length})</div>
                <div className="flex flex-wrap gap-2">
                  {wpModal.info.plugins.map((p) => (
                    <span key={p} className="inline-flex items-center gap-1.5 rounded-md border border-border bg-secondary/50 px-2.5 py-1 font-mono text-xs">
                      {p}
                      <button type="button" disabled={wpBusy} onClick={() => runWordPressAction("delete_plugin", { slug: p })} className="text-destructive hover:opacity-80" title="Remove plugin">
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                  {!wpModal.info.plugins.length && <span className="text-xs text-muted-foreground">No plugins found.</span>}
                </div>
              </div>
              <div>
                <div className="mb-2 text-xs font-semibold text-muted-foreground">Installed Themes ({wpModal.info.themes.length})</div>
                <div className="flex flex-wrap gap-2">
                  {wpModal.info.themes.map((t) => (
                    <span key={t} className="rounded-md border border-border bg-secondary/50 px-2.5 py-1 font-mono text-xs">{t}</span>
                  ))}
                  {!wpModal.info.themes.length && <span className="text-xs text-muted-foreground">No themes found.</span>}
                </div>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>

    <Dialog open={domainModal !== null} onOpenChange={(value) => { if (!value) setDomainModal(null); }}>
      <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Link2 className="size-4 text-cyan" />
            Connect Domain &amp; DNS Records
          </DialogTitle>
          <DialogDescription>
            Point your custom domain from Cloudflare, Namecheap, GoDaddy, or any DNS provider using the A or CNAME record below.
          </DialogDescription>
        </DialogHeader>
        {domainModal && (
          <div className="space-y-4">
            <div className="space-y-1.5 text-sm">
              <label className="block text-xs font-medium text-muted-foreground" htmlFor="connect-domain-input">
                Custom Domain {domainModal.site.sourceApp ? `(linked to deployment: ${domainModal.site.sourceApp})` : ""}
              </label>
              <div className="flex flex-wrap gap-2">
                <input
                  id="connect-domain-input"
                  className={cn(inputCls, "min-w-0 flex-1 font-mono")}
                  placeholder="example.com or app.example.com"
                  value={domainModal.domain}
                  onChange={(e) =>
                    setDomainModal((cur) =>
                      cur ? { ...cur, domain: e.target.value } : null
                    )
                  }
                />
                <Button type="button" disabled={domainModal.busy || !domainModal.domain.trim()} onClick={handleDomainModalVerify}>
                  <Globe className="size-4" />
                  {domainModal.busy ? "Verifying..." : "Save & Verify DNS"}
                </Button>
              </div>
            </div>

            <DomainDnsGuide
              domain={domainModal.domain}
              dnsInfo={domainModal.info}
              fallbackServerIp={serverPublicIp}
              verifying={domainModal.busy}
              issuingSsl={domainModal.sslBusy}
              onVerify={handleDomainModalVerify}
              onIssueSsl={handleDomainModalIssueSsl}
            />
          </div>
        )}
      </DialogContent>
    </Dialog>

    <Dialog open={logsModal !== null} onOpenChange={(value) => { if (!value) setLogsModal(null); }}>
      <DialogContent className="flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-4xl flex-col rounded-lg">
        <DialogHeader>
          <DialogTitle>Logs · {logsModal?.site.domain}</DialogTitle>
          <DialogDescription>
            {logsModal?.sources.length ? `Sources: ${logsModal.sources.join(", ")}` : logsModal?.site.root}
          </DialogDescription>
        </DialogHeader>
        <div className="flex items-center justify-between gap-2">
          <Button size="sm" variant="outline" disabled={logsModal?.loading} onClick={() => logsModal && openLogsModal(logsModal.site)}>
            <RotateCw className={cn("h-3.5 w-3.5", logsModal?.loading && "animate-spin")} />Refresh
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={!logsModal?.text}
            onClick={async () => {
              if (!logsModal?.text) return;
              await navigator.clipboard?.writeText(logsModal.text);
              toast.success("Website logs copied");
            }}
          >
            Copy Logs
          </Button>
        </div>
        {logsModal?.loading ? (
          <p className="py-10 text-center text-sm text-muted-foreground">Loading website logs...</p>
        ) : (
          <pre className="min-h-[280px] flex-1 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-secondary/70 p-4 font-mono text-xs leading-6">
            {logsModal?.text || "No logs recorded yet for this website."}
          </pre>
        )}
      </DialogContent>
    </Dialog>
  </>;
}