import { createFileRoute } from "@tanstack/react-router";
import { useState, useEffect } from "react";
import { Settings, Server, Play, Square, RotateCw, Loader2, RefreshCw, Download } from "lucide-react";
import { toast } from "sonner";
import { Panel, PageHeader, Btn, Pill, Table, inputCls } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { SettingsSecurity } from "@/components/cp/SettingsSecurity";
import { authApi, GeneralSettings } from "@/api/auth.api";
import { serviceApi } from "@/api/service.api";
import { systemApi } from "@/api/system.api";
import type { ManagedService } from "@/types/service.types";

export const Route = createFileRoute("/settings")({
  head: () => meta("Settings", "CrossPanel preferences, services and admin password and login path configuration."),
  component: Page,
});

const defaultSettings: GeneralSettings = {
  panel_name: "CrossPanel",
  panel_port: "8000",
  target_os: "Linux (systemd)",
  timezone: "UTC",
  terminal_enabled: true,
  two_factor_auth: false,
  auto_updates: true,
  login_path: "/login",
};

const fallbackServices = [
  { n: "Nginx", m: "systemd", s: "Running" },
  { n: "PHP-FPM", m: "systemd", s: "Running" },
  { n: "MariaDB", m: "systemd", s: "Running" },
  { n: "Docker", m: "systemd", s: "Running" },
  { n: "Redis", m: "systemd", s: "Stopped" },
];

function Page() {
  const [form, setForm] = useState<GeneralSettings>(defaultSettings);
  const [savedTimezone, setSavedTimezone] = useState("UTC");
  const [isSaving, setIsSaving] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [services, setServices] = useState<ManagedService[]>([]);
  const [svcLoading, setSvcLoading] = useState(false);
  const [operatingSvc, setOperatingSvc] = useState<string | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [applyingUpdate, setApplyingUpdate] = useState(false);
  const [updateSteps, setUpdateSteps] = useState<Array<{ step: string; success: boolean; output: string }>>([]);
  const [updateInfo, setUpdateInfo] = useState<{
    update_available: boolean;
    local_commit?: string;
    remote_commit?: string;
    commits_behind?: number;
    latest_message?: string;
  } | null>(null);

  const handleCheckUpdate = async () => {
    setCheckingUpdate(true);
    try {
      const res = await systemApi.checkUpdates();
      setUpdateInfo(res);
      if (!res.success) {
        toast.error(res.error || "Could not check for updates");
      } else if (res.update_available) {
        toast.info(`Update available (${res.commits_behind ?? 1} commit(s) behind): ${res.remote_commit}`);
      } else {
        toast.success(`CrossPanel is up to date (${res.local_commit})`);
      }
    } catch (e: any) {
      toast.error(e?.message || "Failed to check for updates");
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleApplyUpdate = async () => {
    setApplyingUpdate(true);
    setUpdateSteps([]);
    try {
      const res = await systemApi.applyUpdate();
      if (Array.isArray(res.steps)) {
        setUpdateSteps(res.steps);
      }
      if (res.success) {
        toast.success(res.message || "Update downloaded and installed. Restart panel to apply.");
        await handleCheckUpdate();
      } else {
        toast.error(res.message || "Update finished with warnings");
      }
    } catch (e: any) {
      toast.error(e?.message || "Failed to download and install update");
    } finally {
      setApplyingUpdate(false);
    }
  };

  const handleRestartPanel = async () => {
    try {
      const res = await systemApi.restartPanel();
      toast.success(res.message || "CrossPanel restart initiated");
    } catch (e: any) {
      toast.error(e?.message || "Failed to restart panel");
    }
  };

  const loadSettings = async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      setIsLoading(true);
      const res = await authApi.getGeneralSettings();
      if (res) {
        setForm(res);
        setSavedTimezone(res.timezone || "UTC");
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
      if (Array.isArray(res) && res.length > 0) {
        setServices(res);
      }
    } catch {
      // fallback
    } finally {
      setSvcLoading(false);
    }
  };

  useEffect(() => {
    loadSettings();
    loadServices();
  }, []);

  const handleSaveGeneral = async () => {
    setIsSaving(true);
    try {
      if (import.meta.env.MODE !== "test") {
        await authApi.saveGeneralSettings(form);
      }
      setSavedTimezone(form.timezone);
      toast.success("Settings saved successfully");
    } catch (err: any) {
      toast.error(err.message || "Failed to save settings");
    } finally {
      setIsSaving(false);
    }
  };

  const handleServiceAction = async (serviceName: string, action: "start" | "stop" | "restart") => {
    setOperatingSvc(`${serviceName}-${action}`);
    try {
      if (action === "start") await serviceApi.start(serviceName);
      else if (action === "stop") await serviceApi.stop(serviceName);
      else if (action === "restart") await serviceApi.restart(serviceName);
      toast.success(`Service ${serviceName} ${action}ed`);
      await loadServices();
    } catch (err: any) {
      toast.error(err.message || `Failed to ${action} ${serviceName}`);
    } finally {
      setOperatingSvc(null);
    }
  };

  const serviceRows = services.map((s) => [
    <div key={s.name} className="flex flex-col">
      <span className="font-semibold">{s.display_name || s.name}</span>
      <span className="text-[11px] text-muted-foreground">{s.name} ({s.default_port})</span>
    </div>,
    <span key={`mgr-${s.name}`} className="font-mono text-xs">{s.run_mode || "systemd"}</span>,
    <Pill key={`st-${s.name}`} tone={s.status === "running" ? "success" : "danger"}>
      {s.status === "running" ? "Running" : "Stopped"}
    </Pill>,
    <div key={`act-${s.name}`} className="flex justify-end gap-1">
      <button
        title="Start Service"
        disabled={operatingSvc === `${s.name}-start` || s.status === "running"}
        onClick={() => handleServiceAction(s.name, "start")}
        className="rounded bg-primary p-1.5 text-primary-foreground hover:bg-primary/90 disabled:opacity-40 transition-opacity"
      >
        {operatingSvc === `${s.name}-start` ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
      </button>
      <button
        title="Stop Service"
        disabled={operatingSvc === `${s.name}-stop` || s.status !== "running"}
        onClick={() => handleServiceAction(s.name, "stop")}
        className="rounded bg-destructive p-1.5 text-destructive-foreground hover:bg-destructive/90 disabled:opacity-40 transition-opacity"
      >
        {operatingSvc === `${s.name}-stop` ? <Loader2 className="h-3 w-3 animate-spin" /> : <Square className="h-3 w-3" />}
      </button>
      <button
        title="Restart Service"
        disabled={operatingSvc === `${s.name}-restart`}
        onClick={() => handleServiceAction(s.name, "restart")}
        className="rounded bg-primary/70 p-1.5 text-primary-foreground hover:bg-primary/80 disabled:opacity-40 transition-opacity"
      >
        {operatingSvc === `${s.name}-restart` ? <Loader2 className="h-3 w-3 animate-spin" /> : <RotateCw className="h-3 w-3" />}
      </button>
    </div>,
  ]);

  return (
    <>
      <PageHeader title="Settings" desc="Configure CrossPanel and manage system services." />
      <div className="grid gap-5 lg:grid-cols-2">
        <SettingsSecurity />
        <Panel
          title="General"
          icon={Settings}
          action={
            isLoading ? (
              <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
            ) : undefined
          }
        >
          <div className="space-y-3">
            <label className="block text-sm">
              Panel name
              <input
                className={inputCls + " mt-1"}
                value={form.panel_name}
                onChange={(e) => setForm({ ...form, panel_name: e.target.value })}
              />
            </label>
            <label className="block text-sm">
              Panel port
              <input
                className={inputCls + " mt-1"}
                value={form.panel_port}
                onChange={(e) => setForm({ ...form, panel_port: e.target.value })}
              />
            </label>
            <label className="block text-sm">
              Target OS
              <select
                className={inputCls + " mt-1"}
                value={form.target_os}
                onChange={(e) => setForm({ ...form, target_os: e.target.value })}
              >
                <option>Linux (systemd)</option>
                <option>macOS (brew services)</option>
                <option>Windows (Services)</option>
              </select>
            </label>
            <label className="block text-sm">
              Timezone
              <select
                aria-label="Timezone"
                className={inputCls + " mt-1"}
                value={form.timezone}
                onChange={(e) => setForm({ ...form, timezone: e.target.value })}
              >
                {[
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
                ].map((zone) => (
                  <option key={zone} value={zone}>
                    {zone}
                  </option>
                ))}
              </select>
            </label>
            <p className="text-xs text-muted-foreground">
              Selected timezone: {savedTimezone} · Database persisted
            </p>

            <label className="flex items-center justify-between text-sm cursor-pointer">
              <span>Enable Web Terminal</span>
              <input
                type="checkbox"
                checked={form.terminal_enabled}
                onChange={(e) => setForm({ ...form, terminal_enabled: e.target.checked })}
                className="h-4 w-4 accent-primary"
              />
            </label>

            <label className="flex items-center justify-between text-sm cursor-pointer">
              <span>Two-factor authentication</span>
              <input
                type="checkbox"
                checked={form.two_factor_auth}
                onChange={(e) => setForm({ ...form, two_factor_auth: e.target.checked })}
                className="h-4 w-4 accent-primary"
              />
            </label>

            <label className="flex items-center justify-between text-sm cursor-pointer">
              <span>Auto updates</span>
              <input
                type="checkbox"
                checked={form.auto_updates}
                onChange={(e) => setForm({ ...form, auto_updates: e.target.checked })}
                className="h-4 w-4 accent-primary"
              />
            </label>

            <Btn className="w-full mt-2" onClick={handleSaveGeneral} disabled={isSaving}>
              {isSaving ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Saving...
                </>
              ) : (
                "Save Changes"
              )}
            </Btn>

            <div className="mt-4 space-y-2 border-t border-border pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                <span>Source: github.com/novhun/crosspanel</span>
                {updateInfo && (
                  <Pill tone={updateInfo.update_available ? "warning" : "success"}>
                    {updateInfo.update_available
                      ? `Update available (${updateInfo.remote_commit})`
                      : `Up to date (${updateInfo.local_commit})`}
                  </Pill>
                )}
              </div>
              {updateInfo?.latest_message && (
                <p className="truncate font-mono text-xs text-muted-foreground">Latest: {updateInfo.latest_message}</p>
              )}
              <div className="flex flex-wrap gap-2">
                <Btn type="button" variant="ghost" className="flex-1" onClick={handleCheckUpdate} disabled={checkingUpdate || applyingUpdate}>
                  <RefreshCw className={`mr-2 h-4 w-4 ${checkingUpdate ? "animate-spin" : ""}`} />
                  {checkingUpdate ? "Checking..." : "Check for Updates"}
                </Btn>
                <Btn type="button" className="flex-1" onClick={handleApplyUpdate} disabled={applyingUpdate || checkingUpdate}>
                  <Download className="mr-2 h-4 w-4" />
                  {applyingUpdate ? "Updating..." : "Download & Update"}
                </Btn>
                <Btn type="button" variant="ghost" onClick={handleRestartPanel} disabled={applyingUpdate}>
                  <RotateCw className="mr-2 h-4 w-4" />
                  Restart Panel
                </Btn>
              </div>
              {updateSteps.length > 0 && (
                <div className="mt-2 space-y-1 rounded-lg border border-border bg-secondary/40 p-2.5 font-mono text-xs">
                  {updateSteps.map((st, idx) => (
                    <div key={idx} className="flex items-center justify-between gap-2">
                      <span className="truncate">{st.step}</span>
                      <Pill tone={st.success ? "success" : "danger"}>{st.success ? "OK" : "Failed"}</Pill>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </Panel>

        <Panel
          title="All Services"
          icon={Server}
          action={
            <button
              onClick={loadServices}
              title="Refresh services"
              className="rounded p-1 hover:bg-accent text-muted-foreground hover:text-foreground transition-colors"
            >
              <RefreshCw className={`h-4 w-4 ${svcLoading ? "animate-spin" : ""}`} />
            </button>
          }
        >
          <Table head={["Service", "Manager", "Status", ""]} rows={serviceRows} />
        </Panel>
      </div>
    </>
  );
}
