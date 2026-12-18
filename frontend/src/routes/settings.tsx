import { createFileRoute } from "@tanstack/react-router";
import { useState, useEffect, useMemo } from "react";
import {
  SlidersHorizontal,
  ShieldCheck,
  Key,
  Server,
  Play,
  Square,
  RotateCw,
  Loader2,
  RefreshCw,
  Download,
  GitBranch,
  Globe,
  Terminal,
  CheckCircle2,
  XCircle,
  Search,
  Sparkles,
  Clock,
  Cpu,
  Save,
  Tag,
  Package,
  ExternalLink,
  Users,
  Rocket,
  HardDrive,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Pill, inputCls } from "@/components/cp/ui";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { meta } from "@/components/cp/meta";
import { SettingsSecurity, type SettingsSecuritySummary } from "@/components/cp/SettingsSecurity";
import { StorageManagerPanel } from "@/components/cp/StorageManagerPanel";
import { RaidManagerPanel } from "@/components/cp/RaidManagerPanel";
import { authApi, GeneralSettings } from "@/api/auth.api";
import { serviceApi } from "@/api/service.api";
import { systemApi, type UpdateCheckResponse } from "@/api/system.api";
import type { ManagedService } from "@/types/service.types";
import { cn } from "@/lib/utils";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

export const Route = createFileRoute("/settings")({
  head: () => meta("Settings", "CrossPanel preferences, 2FA security, API tokens, updates and managed services."),
  component: Page,
});

type SettingsTab = "security" | "general" | "storage" | "access" | "updates" | "services";

const defaultSettings: GeneralSettings = {
  panel_name: "CrossPanel",
  panel_port: "8000",
  target_os: "auto",
  detected_os: "Auto-detected Host OS",
  timezone: "UTC",
  terminal_enabled: true,
  two_factor_auth: false,
  auto_updates: true,
  login_path: "/login",
  sub_account_default_deployments: 2,
  sub_account_max_limit: 100,
};

const NAV_ITEMS: Array<{
  id: SettingsTab;
  label: string;
  desc: string;
  icon: typeof ShieldCheck;
}> = [
  { id: "security", label: "Security & 2FA", desc: "Authenticator, password & login URL", icon: ShieldCheck },
  { id: "access", label: "API & Sessions", desc: "Bearer tokens & sign-in audit", icon: Key },
  { id: "general", label: "General", desc: "Panel branding, OS & timezone", icon: SlidersHorizontal },
  { id: "storage", label: "Storage & Disks", desc: "Block storage, HDDs & RAID", icon: HardDrive },
  { id: "updates", label: "System Updates", desc: "GitHub releases & panel restart", icon: Download },
  { id: "services", label: "Managed Services", desc: "Start, stop & restart daemons", icon: Server },
];

const TIMEZONES = [
  "UTC",
  "Asia/Phnom_Penh",
  "Asia/Bangkok",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Europe/London",
  "Europe/Paris",
  "America/New_York",
  "America/Los_Angeles",
  "Australia/Sydney",
];

function Page() {
  const [activeTab, setActiveTab] = useState<SettingsTab>("security");
  const [form, setForm] = useState<GeneralSettings>(defaultSettings);
  const [savedForm, setSavedForm] = useState<GeneralSettings>(defaultSettings);
  const [isSaving, setIsSaving] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [services, setServices] = useState<ManagedService[]>([]);
  const [svcLoading, setSvcLoading] = useState(false);
  const [svcQuery, setSvcQuery] = useState("");
  const [operatingSvc, setOperatingSvc] = useState<string | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [applyingUpdate, setApplyingUpdate] = useState(false);
  const [installingTag, setInstallingTag] = useState<string | null>(null);
  const [selectedReleaseTag, setSelectedReleaseTag] = useState<string>("");
  const [restartingPanel, setRestartingPanel] = useState(false);
  const [updateSteps, setUpdateSteps] = useState<Array<{ step: string; success: boolean; output: string }>>([]);
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResponse | null>(null);
  const [securitySummary, setSecuritySummary] = useState<SettingsSecuritySummary>({
    twoFactorEnabled: false,
    tokensCount: 0,
    sessionsCount: 0,
    loginPath: "/login",
  });

  const isDirty = useMemo(
    () =>
      form.panel_name !== savedForm.panel_name ||
      form.panel_port !== savedForm.panel_port ||
      form.target_os !== savedForm.target_os ||
      form.timezone !== savedForm.timezone ||
      form.terminal_enabled !== savedForm.terminal_enabled ||
      form.two_factor_auth !== savedForm.two_factor_auth ||
      form.auto_updates !== savedForm.auto_updates ||
      (form.sub_account_default_deployments ?? 2) !== (savedForm.sub_account_default_deployments ?? 2) ||
      (form.sub_account_max_limit ?? 100) !== (savedForm.sub_account_max_limit ?? 100),
    [form, savedForm]
  );

  const runningServicesCount = useMemo(
    () => services.filter((s) => s.status === "running").length,
    [services]
  );

  const filteredServices = useMemo(() => {
    const q = svcQuery.trim().toLowerCase();
    if (!q) return services;
    return services.filter((s) =>
      `${s.name} ${s.display_name || ""} ${s.run_mode || ""} ${s.default_port || ""}`.toLowerCase().includes(q)
    );
  }, [services, svcQuery]);

  const releases = updateInfo?.releases ?? [];

  const selectedReleaseObj = useMemo(() => {
    if (!releases.length) return null;
    return releases.find((r) => r.tag === selectedReleaseTag) || updateInfo?.latest_release || releases[0];
  }, [releases, selectedReleaseTag, updateInfo?.latest_release]);

  const handleCheckUpdate = async (silent = false) => {
    setCheckingUpdate(true);
    try {
      const res = await systemApi.checkUpdates();
      setUpdateInfo(res);
      if (res.latest_tag && !selectedReleaseTag) {
        setSelectedReleaseTag(res.latest_tag);
      } else if (res.releases?.[0]?.tag && !selectedReleaseTag) {
        setSelectedReleaseTag(res.releases[0].tag);
      }
      if (!silent) {
        if (!res.success) {
          toast.error(res.error || "Could not check for updates");
        } else if (res.release_update_available && res.latest_tag) {
          toast.info(`New GitHub Release available: ${res.latest_tag} (current: ${res.current_tag || "v1.0.0"})`);
        } else if (res.update_available) {
          toast.info(`Update available (${res.commits_behind ?? 1} commit(s) behind): ${res.remote_commit}`);
        } else {
          toast.success(`CrossPanel is up to date (${res.current_tag || res.local_commit || "latest"})`);
        }
      }
    } catch (e: any) {
      if (!silent) toast.error(e?.message || "Failed to check for updates");
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleApplyUpdate = async (tag?: string, source: "auto" | "release" | "branch" = "auto") => {
    const label = tag || (source === "branch" ? "Branch HEAD" : "Latest Release");
    const confirmed = await confirmAction({
      title: `Install CrossPanel Update (${label})?`,
      description: `Confirm downloading and installing CrossPanel ${label} on this server.`,
      target: label,
      category: "System Update",
      impact: "Application files and compiled UI assets will be replaced. Restart CrossPanel after completion to activate the new version.",
      tone: "warning",
      confirmLabel: `Yes, Install ${label}`,
    });
    if (!confirmed) return;
    setApplyingUpdate(true);
    setInstallingTag(tag || (source === "branch" ? "branch" : "latest"));
    setUpdateSteps([]);
    try {
      const res = await systemApi.applyUpdate({
        ...(tag ? { tag } : {}),
        source,
      });
      if (Array.isArray(res.steps)) {
        setUpdateSteps(res.steps);
      }
      if (res.success) {
        toast.success(res.message || "Update downloaded and installed. Restart the panel to apply.");
        await handleCheckUpdate(true);
      } else {
        toast.error(res.message || "Update finished with warnings. Review the log output.");
      }
    } catch (e: any) {
      toast.error(e?.message || "Failed to download and install update.");
    } finally {
      setApplyingUpdate(false);
      setInstallingTag(null);
    }
  };

  const handleRestartPanel = async () => {
    const confirmed = await confirmAction({
      title: "Restart CrossPanel Server?",
      description: "Are you sure you want to restart the CrossPanel backend process right now?",
      target: `CrossPanel (Port ${savedForm.panel_port || "8000"})`,
      category: "System Control",
      impact: "All active dashboard sessions and API requests will briefly disconnect while CrossPanel reloads.",
      tone: "warning",
      confirmLabel: "Yes, Restart Panel",
    });
    if (!confirmed) return;
    setRestartingPanel(true);
    try {
      const res = await systemApi.restartPanel();
      toast.success(res.message || "CrossPanel restart initiated. Please allow a few seconds to reconnect.");
    } catch (e: any) {
      toast.error(e?.message || "Failed to restart panel.");
    } finally {
      setRestartingPanel(false);
    }
  };

  const loadSettings = async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      setIsLoading(true);
      const res = await authApi.getGeneralSettings();
      if (res) {
        const merged = { ...defaultSettings, ...res };
        setForm(merged);
        setSavedForm(merged);
      }
    } catch {
      // Keep defaults
    } finally {
      setIsLoading(false);
    }
  };

  const loadServices = async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      setSvcLoading(true);
      const res = await serviceApi.list();
      if (Array.isArray(res)) {
        setServices(res);
      }
    } catch {
      // Keep current list
    } finally {
      setSvcLoading(false);
    }
  };

  useEffect(() => {
    loadSettings();
    loadServices();
  }, []);

  useEffect(() => {
    if (import.meta.env.MODE === "test") return;
    if (activeTab === "updates" && !updateInfo && !checkingUpdate) {
      handleCheckUpdate(true);
    }
  }, [activeTab]);

  const handleSaveGeneral = async () => {
    setIsSaving(true);
    try {
      if (import.meta.env.MODE !== "test") {
        await authApi.saveGeneralSettings(form);
      }
      setSavedForm(form);
      toast.success("Panel preferences saved");
    } catch (err: any) {
      toast.error(err?.message || "Failed to save settings");
    } finally {
      setIsSaving(false);
    }
  };

  const handleServiceAction = async (serviceName: string, action: "start" | "stop" | "restart") => {
    const metaByAction =
      action === "stop"
        ? {
            title: `Stop Service "${serviceName}"?`,
            description: `Confirm stopping the system service "${serviceName}".`,
            impact: "Any websites, databases, or applications depending on this service will go offline until started again.",
            tone: "danger" as const,
            confirmLabel: "Yes, Stop Service",
          }
        : action === "restart"
        ? {
            title: `Restart Service "${serviceName}"?`,
            description: `Confirm restarting "${serviceName}" to reload its runtime configuration.`,
            impact: "Active network connections to this service will briefly drop during restart.",
            tone: "warning" as const,
            confirmLabel: "Yes, Restart Service",
          }
        : {
            title: `Start Service "${serviceName}"?`,
            description: `Confirm starting the "${serviceName}" service on this host.`,
            impact: "The daemon will launch and bind to its configured listening port.",
            tone: "info" as const,
            confirmLabel: "Yes, Start Service",
          };
    const confirmed = await confirmAction({
      ...metaByAction,
      category: "Managed Services",
      target: serviceName,
    });
    if (!confirmed) return;
    setOperatingSvc(`${serviceName}-${action}`);
    try {
      if (action === "start") await serviceApi.start(serviceName);
      else if (action === "stop") await serviceApi.stop(serviceName);
      else if (action === "restart") await serviceApi.restart(serviceName);
      toast.success(`Service "${serviceName}" ${action === "stop" ? "stopped" : `${action}ed`} successfully.`);
      await loadServices();
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${action} service "${serviceName}".`);
    } finally {
      setOperatingSvc(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        desc="Security, 2FA authentication, API access, panel preferences, updates & host services"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone="success">● Port {savedForm.panel_port || "8000"}</Pill>
            <Button variant="outline" size="sm" onClick={() => handleCheckUpdate(false)} disabled={checkingUpdate}>
              <RefreshCw className={cn("mr-1.5 size-3.5", checkingUpdate && "animate-spin")} />
              {checkingUpdate ? "Checking..." : "Check Updates"}
            </Button>
            <Button variant="outline" size="sm" onClick={handleRestartPanel} disabled={restartingPanel}>
              <RotateCw className={cn("mr-1.5 size-3.5", restartingPanel && "animate-spin")} />
              Restart Panel
            </Button>
          </div>
        }
      />

      {/* Executive Status Strip */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <button
          type="button"
          onClick={() => setActiveTab("security")}
          className="group flex items-center gap-3.5 rounded-2xl border border-border bg-card/80 p-4 text-left backdrop-blur-sm transition-all hover:border-cyan/40"
        >
          <div
            className={cn(
              "grid size-10 shrink-0 place-items-center rounded-xl border",
              securitySummary.twoFactorEnabled
                ? "border-success/30 bg-success/10 text-success"
                : "border-warning/30 bg-warning/10 text-warning"
            )}
          >
            <ShieldCheck className="size-5" />
          </div>
          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              Account Security
            </div>
            <div className="mt-0.5 flex items-center gap-2">
              <span className="font-display text-sm font-semibold text-foreground">
                {securitySummary.twoFactorEnabled ? "2FA Enabled" : "2FA Not Active"}
              </span>
            </div>
            <div className="truncate text-[11px] text-muted-foreground">
              Login path: <span className="font-mono text-cyan">{securitySummary.loginPath}</span>
            </div>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("access")}
          className="group flex items-center gap-3.5 rounded-2xl border border-border bg-card/80 p-4 text-left backdrop-blur-sm transition-all hover:border-cyan/40"
        >
          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-warning/30 bg-warning/10 text-warning">
            <Key className="size-5" />
          </div>
          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              API &amp; Sessions
            </div>
            <div className="mt-0.5 font-display text-sm font-semibold text-foreground">
              {securitySummary.tokensCount} {securitySummary.tokensCount === 1 ? "API Key" : "API Keys"}
            </div>
            <div className="truncate text-[11px] text-muted-foreground">
              {securitySummary.sessionsCount} recent login {securitySummary.sessionsCount === 1 ? "session" : "sessions"}
            </div>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("general")}
          className="group flex items-center gap-3.5 rounded-2xl border border-border bg-card/80 p-4 text-left backdrop-blur-sm transition-all hover:border-cyan/40"
        >
          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-cyan/30 bg-cyan/10 text-cyan">
            <Globe className="size-5" />
          </div>
          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              Panel Environment
            </div>
            <div className="mt-0.5 truncate font-display text-sm font-semibold text-foreground">
              {savedForm.panel_name || "CrossPanel"}
            </div>
            <div className="truncate text-[11px] text-muted-foreground">
              {savedForm.timezone} ·{" "}
              {savedForm.target_os === "auto"
                ? (savedForm.detected_os || "Auto").split(" ")[0]
                : savedForm.target_os.split(" ")[0]}
            </div>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab("services")}
          className="group flex items-center gap-3.5 rounded-2xl border border-border bg-card/80 p-4 text-left backdrop-blur-sm transition-all hover:border-cyan/40"
        >
          <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-primary/30 bg-primary/10 text-primary">
            <Server className="size-5" />
          </div>
          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
              Host Services
            </div>
            <div className="mt-0.5 font-display text-sm font-semibold text-foreground">
              {runningServicesCount} / {services.length} Running
            </div>
            <div className="truncate text-[11px] text-muted-foreground">
              {updateInfo?.release_update_available && updateInfo?.latest_tag
                ? `Release ${updateInfo.latest_tag} ready`
                : updateInfo?.update_available
                  ? `Update ready (${updateInfo.remote_commit})`
                  : updateInfo?.current_tag
                    ? `Version ${updateInfo.current_tag}`
                    : "System daemons & runtimes"}
            </div>
          </div>
        </button>
      </div>

      {/* Main Settings Layout: Vertical Rail + Content Workspace */}
      <div className="grid items-start gap-6 lg:grid-cols-[248px_1fr]">
        {/* Navigation Rail */}
        <nav
          aria-label="Settings sections"
          className="flex gap-1.5 overflow-x-auto rounded-2xl border border-border bg-card/70 p-2 backdrop-blur-sm lg:sticky lg:top-6 lg:flex-col lg:overflow-visible"
        >
          {NAV_ITEMS.map(({ id, label, desc, icon: Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={cn(
                  "flex shrink-0 items-center gap-3 rounded-xl px-3 py-2.5 text-left transition-all lg:w-full",
                  active
                    ? "bg-primary/12 text-foreground shadow-xs ring-1 ring-cyan/35"
                    : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground"
                )}
              >
                <div
                  className={cn(
                    "grid size-8 shrink-0 place-items-center rounded-lg transition-colors",
                    active ? "bg-cyan/15 text-cyan" : "bg-secondary/60 text-muted-foreground"
                  )}
                >
                  <Icon className="size-4" />
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-xs font-semibold">
                    <span>{label}</span>
                    {id === "security" && !securitySummary.twoFactorEnabled && (
                      <span className="h-1.5 w-1.5 rounded-full bg-warning" title="2FA not enabled" />
                    )}
                    {id === "updates" && updateInfo?.update_available && (
                      <span className="h-1.5 w-1.5 rounded-full bg-cyan" title="Update available" />
                    )}
                    {id === "general" && isDirty && (
                      <span className="h-1.5 w-1.5 rounded-full bg-warning" title="Unsaved changes" />
                    )}
                  </div>
                  <div className="hidden truncate text-[11px] text-muted-foreground lg:block">{desc}</div>
                </div>
              </button>
            );
          })}
        </nav>

        {/* Active Section Workspace */}
        <div className="min-w-0 space-y-6">
          {/* Keep SettingsSecurity mounted for Security & Access tabs */}
          {(activeTab === "security" || activeTab === "access") && (
            <SettingsSecurity
              section={activeTab === "security" ? "security" : "access"}
              onSummaryChange={setSecuritySummary}
            />
          )}

          {/* Hidden summary sync when opening directly on another tab is unnecessary since default is security */}

          {activeTab === "storage" && (
            <div className="space-y-6">
              <StorageManagerPanel />
              <RaidManagerPanel />
            </div>
          )}

          {activeTab === "general" && (
            <div className="overflow-hidden rounded-2xl border border-border bg-card/80 backdrop-blur-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
                <div className="flex items-center gap-3">
                  <div className="grid size-9 place-items-center rounded-lg border border-cyan/30 bg-cyan/10 text-cyan">
                    <SlidersHorizontal className="size-4" />
                  </div>
                  <div>
                    <h2 className="font-display text-sm font-semibold text-foreground">
                      General Panel Preferences
                    </h2>
                    <p className="text-xs text-muted-foreground">
                      Configure panel branding, listening port, OS service manager, and global feature toggles.
                    </p>
                  </div>
                </div>
                {isLoading ? (
                  <Loader2 className="size-4 animate-spin text-muted-foreground" />
                ) : isDirty ? (
                  <Pill tone="warning">Unsaved changes</Pill>
                ) : (
                  <Pill tone="success">Synced to DB</Pill>
                )}
              </div>

              <div className="space-y-6 p-5">
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                    <span className="text-foreground">Panel Display Name</span>
                    <input
                      className={inputCls}
                      placeholder="CrossPanel"
                      value={form.panel_name}
                      onChange={(e) => setForm({ ...form, panel_name: e.target.value })}
                    />
                  </label>

                  <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                    <span className="text-foreground">Listening Port</span>
                    <input
                      className={cn(inputCls, "font-mono")}
                      placeholder="8000"
                      value={form.panel_port}
                      onChange={(e) => setForm({ ...form, panel_port: e.target.value })}
                    />
                  </label>

                  <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                    <span className="flex items-center justify-between gap-2 text-foreground">
                      <span className="flex items-center gap-1.5">
                        <Cpu className="size-3.5 text-cyan" /> Target OS &amp; Service Manager
                      </span>
                      {form.detected_os && (
                        <span className="rounded bg-cyan/10 px-1.5 py-0.5 font-mono text-[10px] text-cyan">
                          Host: {form.detected_os.split(" ")[0]}
                        </span>
                      )}
                    </span>
                    <select
                      className={inputCls}
                      value={form.target_os}
                      onChange={(e) => setForm({ ...form, target_os: e.target.value })}
                    >
                      <option value="auto">
                        Auto-detect ({form.detected_os || "Real Host OS"})
                      </option>
                      <option value="Linux (systemd)">Linux (systemd)</option>
                      <option value="macOS (brew services)">macOS (brew services)</option>
                      <option value="Windows (Services)">Windows (Services)</option>
                    </select>
                    {form.host_platform && (
                      <span className="block font-mono text-[11px] text-muted-foreground">
                        Detected kernel: {form.host_platform}
                      </span>
                    )}
                  </label>

                  <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                    <span className="flex items-center gap-1.5 text-foreground">
                      <Clock className="size-3.5 text-cyan" /> System Timezone
                    </span>
                    <select
                      aria-label="Timezone"
                      className={inputCls}
                      value={form.timezone}
                      onChange={(e) => setForm({ ...form, timezone: e.target.value })}
                    >
                      {TIMEZONES.map((zone) => (
                        <option key={zone} value={zone}>
                          {zone}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                {/* Sub-Account Limits */}
                <div className="rounded-xl border border-border/80 bg-secondary/20 p-4 space-y-3">
                  <div className="flex items-center gap-2.5">
                    <div className="grid size-8 place-items-center rounded-lg border border-cyan/30 bg-cyan/10 text-cyan">
                      <Users className="size-4" />
                    </div>
                    <div>
                      <div className="text-sm font-medium text-foreground">Sub-Account Limits</div>
                      <p className="text-xs text-muted-foreground">
                        Configure the maximum number of sub-accounts and default deployment project quota assigned to each sub-account.
                      </p>
                    </div>
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                      <span className="flex items-center gap-1.5 text-foreground">
                        <Rocket className="size-3.5 text-cyan" /> Default Deployment Limit per Sub-Account
                      </span>
                      <input
                        type="number"
                        min={0}
                        max={1000}
                        step={1}
                        aria-label="Default Deployment Limit per Sub-Account"
                        className={cn(inputCls, "font-mono")}
                        value={form.sub_account_default_deployments ?? 2}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            sub_account_default_deployments: Math.max(0, Number(e.target.value) || 0),
                          })
                        }
                      />
                      <span className="block text-[11px] text-muted-foreground">
                        Applied automatically to newly created sub-accounts (and existing accounts without an explicit override).
                      </span>
                    </label>

                    <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                      <span className="flex items-center gap-1.5 text-foreground">
                        <Users className="size-3.5 text-cyan" /> Max Sub-Accounts Limit
                      </span>
                      <input
                        type="number"
                        min={1}
                        max={10000}
                        step={1}
                        aria-label="Max Sub-Accounts Limit"
                        className={cn(inputCls, "font-mono")}
                        value={form.sub_account_max_limit ?? 100}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            sub_account_max_limit: Math.max(1, Number(e.target.value) || 1),
                          })
                        }
                      />
                      <span className="block text-[11px] text-muted-foreground">
                        Maximum total number of sub-accounts that can be created on this CrossPanel instance.
                      </span>
                    </label>
                  </div>
                </div>

                {/* Feature Toggle Rows */}
                <div className="overflow-hidden rounded-xl border border-border/80 bg-secondary/20 divide-y divide-border/70">
                  <div className="flex items-center justify-between gap-4 px-4 py-3.5">
                    <div className="flex items-start gap-3">
                      <Terminal className="mt-0.5 size-4 shrink-0 text-cyan" />
                      <div>
                        <div className="text-sm font-medium text-foreground">Enable Built-in Web Terminal</div>
                        <p className="text-xs text-muted-foreground">
                          Allow authorized administrators to open an interactive shell session inside CrossPanel.
                        </p>
                      </div>
                    </div>
                    <Switch
                      checked={form.terminal_enabled}
                      onCheckedChange={(checked) => setForm({ ...form, terminal_enabled: checked })}
                    />
                  </div>

                  <div className="flex items-center justify-between gap-4 px-4 py-3.5">
                    <div className="flex items-start gap-3">
                      <Sparkles className="mt-0.5 size-4 shrink-0 text-cyan" />
                      <div>
                        <div className="text-sm font-medium text-foreground">Automatic Update Checks</div>
                        <p className="text-xs text-muted-foreground">
                          Periodically check <code className="font-mono text-foreground">github.com/novhun/crosspanel</code> for security patches and new releases.
                        </p>
                      </div>
                    </div>
                    <Switch
                      checked={form.auto_updates}
                      onCheckedChange={(checked) => setForm({ ...form, auto_updates: checked })}
                    />
                  </div>

                  <div className="flex items-center justify-between gap-4 px-4 py-3.5">
                    <div className="flex items-start gap-3">
                      <ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" />
                      <div>
                        <div className="text-sm font-medium text-foreground">Organization 2FA Policy</div>
                        <p className="text-xs text-muted-foreground">
                          Recommend TOTP two-factor authentication across all panel accounts. Manage your personal QR key in the Security &amp; 2FA tab.
                        </p>
                      </div>
                    </div>
                    <Switch
                      checked={form.two_factor_auth}
                      onCheckedChange={(checked) => setForm({ ...form, two_factor_auth: checked })}
                    />
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/80 bg-secondary/20 px-5 py-3.5">
                <span className="text-xs text-muted-foreground">
                  Active timezone: <span className="font-mono text-foreground">{savedForm.timezone}</span> · SQLite persisted
                </span>
                <div className="flex items-center gap-2">
                  {isDirty && (
                    <Button type="button" variant="ghost" size="sm" onClick={() => setForm(savedForm)}>
                      Reset
                    </Button>
                  )}
                  <Button type="button" size="sm" onClick={handleSaveGeneral} disabled={isSaving}>
                    {isSaving ? (
                      <>
                        <Loader2 className="mr-1.5 size-3.5 animate-spin" />Saving...
                      </>
                    ) : (
                      <>
                        <Save className="mr-1.5 size-3.5" />Save Changes
                      </>
                    )}
                  </Button>
                </div>
              </div>
            </div>
          )}

          {activeTab === "updates" && (
            <div className="overflow-hidden rounded-2xl border border-border bg-card/80 backdrop-blur-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
                <div className="flex items-center gap-3">
                  <div className="grid size-9 place-items-center rounded-lg border border-cyan/30 bg-cyan/10 text-cyan">
                    <Tag className="size-4" />
                  </div>
                  <div>
                    <h2 className="font-display text-sm font-semibold text-foreground">
                      System Updates &amp; GitHub Release Tags
                    </h2>
                    <p className="text-xs text-muted-foreground">
                      Check and install official versioned releases from{" "}
                      <code className="font-mono text-foreground">github.com/novhun/crosspanel/releases</code> or pull upstream commits.
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {updateInfo?.restart_required && (
                    <Pill tone="warning">Restart required</Pill>
                  )}
                  {updateInfo ? (
                    <Pill tone={updateInfo.update_available ? "warning" : "success"}>
                      {updateInfo.release_update_available && updateInfo.latest_tag
                        ? `Release ${updateInfo.latest_tag} available`
                        : updateInfo.update_available
                          ? `${updateInfo.commits_behind ?? 1} update(s) available`
                          : `Up to date (${updateInfo.current_tag || updateInfo.local_commit || "latest"})`}
                    </Pill>
                  ) : (
                    <Pill tone="muted">Not checked</Pill>
                  )}
                </div>
              </div>

              <div className="space-y-5 p-5">
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <div className="rounded-xl border border-border bg-secondary/30 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Installed Version</div>
                    <div className="mt-1 font-mono text-xs font-semibold text-cyan">
                      {updateInfo?.current_tag || "v1.0.0"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-secondary/30 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Latest Release Tag</div>
                    <div className="mt-1 font-mono text-xs font-semibold text-foreground">
                      {updateInfo?.latest_tag || (checkingUpdate ? "Checking..." : "No releases yet")}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-secondary/30 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Host Platform</div>
                    <div className="mt-1 font-mono text-xs font-semibold text-foreground">
                      {updateInfo?.host_os ? `${updateInfo.host_os}-${updateInfo.host_arch || "x64"}` : "Auto"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-secondary/30 p-3.5">
                    <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Git Commit</div>
                    <div className="mt-1 font-mono text-xs font-semibold text-foreground">
                      {updateInfo?.local_commit || "—"}
                      {updateInfo?.remote_commit && updateInfo.remote_commit !== updateInfo.local_commit
                        ? ` → ${updateInfo.remote_commit}`
                        : ""}
                    </div>
                  </div>
                </div>

                {/* Release Tag Selector & Action Bar */}
                <div className="rounded-xl border border-border bg-secondary/20 p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
                      <Package className="size-4 text-cyan" />
                      Install Specific Release Tag Version
                    </div>
                    <a
                      href={updateInfo?.releases_url || "https://github.com/novhun/crosspanel/releases"}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-cyan hover:underline"
                    >
                      View GitHub Releases <ExternalLink className="size-3" />
                    </a>
                  </div>

                  {releases.length > 0 ? (
                    <div className="space-y-3">
                      <div className="flex flex-wrap items-end gap-2.5">
                        <label className="min-w-[240px] flex-1 space-y-1 text-xs text-muted-foreground">
                          <span>Select Version Tag</span>
                          <select
                            aria-label="Select release version tag"
                            className={inputCls}
                            value={selectedReleaseTag || updateInfo?.latest_tag || ""}
                            onChange={(e) => setSelectedReleaseTag(e.target.value)}
                            disabled={applyingUpdate}
                          >
                            {releases.map((rel) => (
                              <option key={rel.tag} value={rel.tag}>
                                {rel.tag}
                                {rel.is_current ? " (Installed)" : rel.is_newer ? " (Update Available)" : ""}
                                {rel.has_os_bundle ? ` — Pre-built ${updateInfo?.host_os || "OS"} bundle` : " — Tag source archive"}
                                {rel.published_at ? ` · ${rel.published_at.slice(0, 10)}` : ""}
                              </option>
                            ))}
                          </select>
                        </label>
                        <Button
                          type="button"
                          onClick={() =>
                            handleApplyUpdate(selectedReleaseTag || updateInfo?.latest_tag || undefined, "release")
                          }
                          disabled={applyingUpdate || checkingUpdate || !(selectedReleaseTag || updateInfo?.latest_tag)}
                        >
                          {applyingUpdate && installingTag !== "branch" ? (
                            <>
                              <Loader2 className="mr-1.5 size-4 animate-spin" />Installing {installingTag}...
                            </>
                          ) : (
                            <>
                              <Download className="mr-1.5 size-4" />Install {selectedReleaseTag || updateInfo?.latest_tag}
                            </>
                          )}
                        </Button>
                      </div>

                      {selectedReleaseObj?.body && (
                        <div className="rounded-lg border border-border/70 bg-card/60 p-3 text-xs space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-foreground">
                            <span>Release Notes — {selectedReleaseObj.tag}</span>
                            {selectedReleaseObj.has_os_bundle && (
                              <Pill tone="success">{selectedReleaseObj.os_asset_name}</Pill>
                            )}
                          </div>
                          <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded bg-secondary/40 p-2.5 font-mono text-[11px] text-muted-foreground">
                            {selectedReleaseObj.body}
                          </pre>
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground">
                      No GitHub Release tags detected yet. Push a version tag (e.g.{" "}
                      <code className="font-mono text-foreground">./version.sh patch --commit --tag --push</code>) to publish multi-OS release bundles automatically, or click{" "}
                      <strong className="text-foreground">Pull Branch HEAD</strong> below.
                    </p>
                  )}
                </div>

                {updateInfo?.latest_message && (
                  <div className="rounded-xl border border-border bg-secondary/20 px-4 py-3 text-xs">
                    <span className="font-semibold text-muted-foreground">Latest upstream: </span>
                    <span className="font-mono text-foreground">{updateInfo.latest_message}</span>
                  </div>
                )}

                <div className="flex flex-wrap gap-2.5">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => handleCheckUpdate(false)}
                    disabled={checkingUpdate || applyingUpdate}
                  >
                    <RefreshCw className={cn("mr-1.5 size-4", checkingUpdate && "animate-spin")} />
                    {checkingUpdate ? "Checking..." : "Check for Updates"}
                  </Button>
                  <Button
                    type="button"
                    variant={releases.length > 0 ? "outline" : "default"}
                    onClick={() => handleApplyUpdate(undefined, releases.length > 0 ? "branch" : "auto")}
                    disabled={applyingUpdate || checkingUpdate}
                  >
                    {applyingUpdate && installingTag === "branch" ? (
                      <>
                        <Loader2 className="mr-1.5 size-4 animate-spin" />Pulling &amp; Building...
                      </>
                    ) : (
                      <>
                        <GitBranch className="mr-1.5 size-4" />
                        {releases.length > 0 ? "Pull Branch HEAD" : "Download & Install Update"}
                      </>
                    )}
                  </Button>
                  <Button
                    type="button"
                    variant={updateInfo?.restart_required ? "default" : "outline"}
                    onClick={handleRestartPanel}
                    disabled={applyingUpdate || restartingPanel}
                  >
                    <RotateCw className={cn("mr-1.5 size-4", restartingPanel && "animate-spin")} />
                    Restart Panel
                  </Button>
                </div>

                {/* Available Releases History List */}
                {releases.length > 0 && (
                  <div className="space-y-2 rounded-xl border border-border bg-secondary/25 p-4">
                    <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Available GitHub Release Versions ({releases.length})
                    </div>
                    <div className="divide-y divide-border/60">
                      {releases.slice(0, 8).map((rel) => (
                        <div key={rel.tag} className="flex flex-wrap items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                          <div className="min-w-0 space-y-0.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-xs font-semibold text-foreground">{rel.tag}</span>
                              {rel.is_current && <Pill tone="success">Installed</Pill>}
                              {rel.is_newer && <Pill tone="warning">Update</Pill>}
                              {rel.prerelease && <Pill tone="muted">Pre-release</Pill>}
                              {rel.has_os_bundle && <Pill tone="primary">OS Bundle</Pill>}
                            </div>
                            <div className="truncate text-[11px] text-muted-foreground">
                              {rel.name}
                              {rel.published_at ? ` · ${rel.published_at.slice(0, 10)}` : ""}
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            <a
                              href={rel.html_url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-xs text-muted-foreground hover:text-cyan"
                              title="Open release on GitHub"
                            >
                              <ExternalLink className="size-3.5" />
                            </a>
                            <Button
                              type="button"
                              size="sm"
                              variant={rel.is_newer ? "default" : "outline"}
                              className="h-7 px-2.5 text-xs"
                              disabled={applyingUpdate || checkingUpdate}
                              onClick={() => {
                                setSelectedReleaseTag(rel.tag);
                                handleApplyUpdate(rel.tag, "release");
                              }}
                            >
                              {applyingUpdate && installingTag === rel.tag ? (
                                <Loader2 className="mr-1 size-3 animate-spin" />
                              ) : (
                                <Download className="mr-1 size-3" />
                              )}
                              {rel.is_current ? "Reinstall" : "Install"}
                            </Button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {updateSteps.length > 0 && (
                  <div className="space-y-2 rounded-xl border border-border bg-secondary/35 p-4">
                    <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Update Execution Log
                    </div>
                    <div className="divide-y divide-border/60 font-mono text-xs">
                      {updateSteps.map((st, idx) => (
                        <div key={idx} className="py-2 first:pt-0 last:pb-0">
                          <div className="flex items-center justify-between gap-3">
                            <span className="flex min-w-0 items-center gap-2 truncate">
                              {st.success ? (
                                <CheckCircle2 className="size-3.5 shrink-0 text-success" />
                              ) : (
                                <XCircle className="size-3.5 shrink-0 text-destructive" />
                              )}
                              <span className="truncate text-foreground">{st.step}</span>
                            </span>
                            <Pill tone={st.success ? "success" : "danger"}>{st.success ? "OK" : "Failed"}</Pill>
                          </div>
                          {st.output && (
                            <div className="mt-1 truncate pl-5 text-[11px] text-muted-foreground">{st.output}</div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === "services" && (
            <div className="overflow-hidden rounded-2xl border border-border bg-card/80 backdrop-blur-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
                <div className="flex items-center gap-3">
                  <div className="grid size-9 place-items-center rounded-lg border border-primary/30 bg-primary/10 text-primary">
                    <Server className="size-4" />
                  </div>
                  <div>
                    <h2 className="font-display text-sm font-semibold text-foreground">
                      Managed System Services
                    </h2>
                    <p className="text-xs text-muted-foreground">
                      {runningServicesCount} of {services.length} services running across Native OS &amp; Docker.
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 size-3.5 text-muted-foreground" />
                    <input
                      type="text"
                      placeholder="Filter services..."
                      className={cn(inputCls, "h-8 w-44 pl-8 text-xs")}
                      value={svcQuery}
                      onChange={(e) => setSvcQuery(e.target.value)}
                    />
                  </div>
                  <Button variant="outline" size="sm" className="h-8" onClick={loadServices} disabled={svcLoading}>
                    <RefreshCw className={cn("size-3.5", svcLoading && "animate-spin")} />
                  </Button>
                </div>
              </div>

              {filteredServices.length > 0 ? (
                <div className="divide-y divide-border/70">
                  {filteredServices.map((s) => {
                    const isRunning = s.status === "running";
                    return (
                      <div
                        key={s.name}
                        className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-secondary/20"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <span
                            className={cn(
                              "h-2.5 w-2.5 shrink-0 rounded-full",
                              isRunning ? "bg-success shadow-[0_0_8px_rgba(34,197,94,0.65)]" : "bg-muted-foreground/40"
                            )}
                          />
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-sm font-semibold text-foreground">{s.display_name || s.name}</span>
                              {s.default_port && (
                                <code className="rounded bg-secondary/70 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                                  :{s.default_port}
                                </code>
                              )}
                              <Pill tone={s.run_mode === "docker" ? "primary" : "muted"}>
                                {s.run_mode || "native"}
                              </Pill>
                            </div>
                            <div className="font-mono text-[11px] text-muted-foreground">{s.name}</div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <Pill tone={isRunning ? "success" : "muted"}>
                            {isRunning ? "Running" : "Stopped"}
                          </Pill>
                          <div className="flex items-center gap-1 rounded-lg border border-border bg-secondary/30 p-0.5">
                            <Button
                              type="button"
                              size="icon"
                              variant="ghost"
                              className="size-7 text-success hover:bg-success/10"
                              title="Start Service"
                              disabled={operatingSvc === `${s.name}-start` || isRunning}
                              onClick={() => handleServiceAction(s.name, "start")}
                            >
                              {operatingSvc === `${s.name}-start` ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <Play className="size-3.5" />
                              )}
                            </Button>
                            <Button
                              type="button"
                              size="icon"
                              variant="ghost"
                              className="size-7 text-destructive hover:bg-destructive/10"
                              title="Stop Service"
                              disabled={operatingSvc === `${s.name}-stop` || !isRunning}
                              onClick={() => handleServiceAction(s.name, "stop")}
                            >
                              {operatingSvc === `${s.name}-stop` ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <Square className="size-3.5" />
                              )}
                            </Button>
                            <Button
                              type="button"
                              size="icon"
                              variant="ghost"
                              className="size-7 text-cyan hover:bg-cyan/10"
                              title="Restart Service"
                              disabled={operatingSvc === `${s.name}-restart`}
                              onClick={() => handleServiceAction(s.name, "restart")}
                            >
                              {operatingSvc === `${s.name}-restart` ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <RotateCw className="size-3.5" />
                              )}
                            </Button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="px-5 py-12 text-center text-xs text-muted-foreground">
                  {svcLoading ? "Loading system services..." : "No services match your filter."}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
