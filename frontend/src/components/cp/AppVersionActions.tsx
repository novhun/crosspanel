import { useState, useEffect } from "react";
import { Download, PackagePlus, Cpu, Box, Loader2, Trash2, Layers, Plus, Globe, Settings2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { inputCls } from "./ui";
import { serviceApi } from "@/api/service.api";
import type { InstalledProgramVersion } from "@/types/deploy.types";
import { confirmAction } from "./ConfirmActionDialog";

function normalizeSlot(v: string): string {
  return (v || "")
    .trim()
    .replace(/\s*\bLTS\b/gi, "")
    .replace(/^v(?=\d)/i, "")
    .trim()
    .toLowerCase();
}

export function AppVersionActions({
  name,
  versions,
  onInstallPreview,
  onInstall,
  onDownload,
  onUninstall,
  allowNative = true,
  allowDocker = true,
  installed = false,
  nativeInstalled,
  dockerInstalled,
  dockerAvailable = true,
  defaultMode = "native",
  installCommand,
  uninstallCommand,
  appType,
  multiVersion = false,
  installedVersions,
  instancesCount = 0,
  onOpenCreateInstance,
  onManageVersions,
  onManageInstances,
}: {
  name: string;
  versions: string[];
  onInstallPreview?: ((version: string, mode?: "native" | "docker") => void) | undefined;
  onInstall?: ((version: string, mode: "native" | "docker") => Promise<void> | void) | undefined;
  onDownload?: ((version: string, mode: "native" | "docker") => Promise<void> | void) | undefined;
  onUninstall?: ((mode: "native" | "docker", version?: string) => Promise<void> | void) | undefined;
  allowNative?: boolean | undefined;
  allowDocker?: boolean | undefined;
  installed?: boolean | undefined;
  nativeInstalled?: boolean | undefined;
  dockerInstalled?: boolean | undefined;
  dockerAvailable?: boolean | undefined;
  defaultMode?: "native" | "docker" | undefined;
  installCommand?: string | undefined;
  uninstallCommand?: string | undefined;
  appType?: "program" | "web_app" | undefined;
  multiVersion?: boolean | undefined;
  installedVersions?: InstalledProgramVersion[] | undefined;
  instancesCount?: number | undefined;
  onOpenCreateInstance?: ((version: string, mode: "native" | "docker") => void) | undefined;
  onManageVersions?: (() => void) | undefined;
  onManageInstances?: (() => void) | undefined;
}) {
  const [selected, setSelected] = useState(versions[0] ?? "custom");
  const [custom, setCustom] = useState("");
  const effectiveDefault = !allowNative && allowDocker ? "docker" : defaultMode;
  const [mode, setMode] = useState<"native" | "docker">(effectiveDefault);
  const [isInstalling, setIsInstalling] = useState(false);
  const [isUninstalling, setIsUninstalling] = useState(false);
  const version = selected === "custom" ? custom.trim() : selected;

  useEffect(() => {
    setMode(!allowNative && allowDocker ? "docker" : defaultMode);
  }, [allowNative, allowDocker, defaultMode]);

  const isModeInstalled =
    mode === "docker"
      ? Boolean(dockerInstalled)
      : Boolean(nativeInstalled !== undefined ? nativeInstalled : installed);

  const versionsInMode = (installedVersions || []).filter((iv) => (iv.mode || "native") === mode);
  const selectedSlot = normalizeSlot(version);
  const selectedVersionInstalled =
    multiVersion && versionsInMode.length > 0 && selectedSlot
      ? versionsInMode.some((iv) => {
          const ivSlot = normalizeSlot(iv.slot || iv.version);
          const ivVer = normalizeSlot(iv.version);
          return ivSlot === selectedSlot || ivVer === selectedSlot || ivVer.startsWith(`${selectedSlot}.`);
        })
      : isModeInstalled;

  const handleInstall = async () => {
    onInstallPreview?.(version, mode);
    if (import.meta.env.MODE === "test") {
      toast(`Demo install: ${name} ${version}`, {
        description: "No installation started — API not connected.",
      });
      return;
    }

    const confirmed = await confirmAction({
      title: `Install ${name} (${version || "latest"})?`,
      description: `Confirm installing "${name}" version "${version || "latest"}" in ${mode === "docker" ? "Docker container" : "Native OS"} mode.`,
      target: `${name} ${version || "latest"} (${mode})`,
      category: "Application Installation",
      impact: "Packages or container images will be downloaded and configured on this server.",
      tone: "info",
      confirmLabel: `Yes, Install ${name}`,
    });
    if (!confirmed) return;

    try {
      setIsInstalling(true);
      if (onInstall) {
        await onInstall(version, mode);
      } else {
        const res = await serviceApi.install(name, mode, version);
        if (res.success) {
          toast.success(res.message || `${name} installed in ${mode} mode`);
        } else {
          toast.error(res.message || `Failed to install ${name}`);
        }
      }
    } catch (err: any) {
      toast.error(`Install ${name}: ${err?.message || "Operation failed"}`);
    } finally {
      setIsInstalling(false);
    }
  };

  const handleUninstall = async () => {
    if (import.meta.env.MODE === "test") {
      toast(`Demo uninstall: ${name} (${mode})`);
      return;
    }
    if (!onUninstall) return;
    const versionToRemove = multiVersion && versionsInMode.length > 1 ? version : undefined;
    const confirmed = await confirmAction({
      title: `Uninstall ${name}${versionToRemove ? ` ${versionToRemove}` : ""}?`,
      description: `Confirm uninstalling "${name}"${versionToRemove ? ` version ${versionToRemove}` : ""} (${mode === "docker" ? "Docker" : "Native OS"}) from this host.`,
      target: `${name}${versionToRemove ? ` ${versionToRemove}` : ""} (${mode})`,
      category: "Package Removal",
      impact: "Any applications or scripts relying on this runtime or binary may stop working immediately.",
      tone: "danger",
      confirmLabel: "Yes, Uninstall",
    });
    if (!confirmed) return;
    try {
      setIsUninstalling(true);
      await onUninstall(mode, versionToRemove);
    } catch (err: any) {
      toast.error(`Uninstall ${name}: ${err?.message || "Operation failed"}`);
    } finally {
      setIsUninstalling(false);
    }
  };

  const handleDownload = async () => {
    if (import.meta.env.MODE === "test" || !onDownload) {
      toast(`Demo download: ${name} ${version}`, {
        description: "No package downloaded — API not connected.",
      });
      return;
    }
    try {
      setIsInstalling(true);
      await onDownload(version, mode);
    } catch (err: any) {
      toast.error(`Download ${name}: ${err?.message || "Operation failed"}`);
    } finally {
      setIsInstalling(false);
    }
  };

  const activeCmdHint =
    multiVersion && isModeInstalled && !selectedVersionInstalled
      ? installCommand
      : isModeInstalled
      ? uninstallCommand
      : installCommand;
  const totalInstalledVersions = (installedVersions || []).length;

  return (
    <div className="mt-auto space-y-3">
      {/* Mode selection: Native OS vs Docker */}
      {allowDocker && (
        <div className="space-y-1">
          <div className="flex items-center justify-between text-[11px] font-medium text-muted-foreground">
            <span>Execution Engine</span>
            {import.meta.env.MODE !== "test" && mode === "docker" && !dockerAvailable && (
              <span className="text-warning">Docker daemon offline</span>
            )}
          </div>
          <div className="grid grid-cols-2 gap-1 rounded-lg border border-border p-0.5 bg-background/50 text-xs">
            <button
              type="button"
              disabled={!allowNative}
              title={!allowNative ? `${name} runs in Docker container mode` : undefined}
              onClick={() => setMode("native")}
              className={`flex items-center justify-center gap-1.5 rounded-md py-1 font-medium transition-colors ${
                !allowNative
                  ? "cursor-not-allowed opacity-40 text-muted-foreground"
                  : mode === "native"
                  ? "bg-primary text-primary-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <Cpu className="h-3 w-3" /> Native{nativeInstalled ? " ✓" : ""}
            </button>
            <button
              type="button"
              onClick={() => setMode("docker")}
              className={`flex items-center justify-center gap-1.5 rounded-md py-1 font-medium transition-colors ${
                mode === "docker"
                  ? "bg-primary text-primary-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              <Box className="h-3 w-3" /> Docker{dockerInstalled ? " ✓" : ""}
            </button>
          </div>
        </div>
      )}

      {/* Program multi-version chips */}
      {appType === "program" && totalInstalledVersions > 0 && (
        <div className="rounded-lg border border-border/70 bg-secondary/35 px-2.5 py-2">
          <div className="mb-1.5 flex items-center justify-between text-[10px] font-medium text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <Layers className="h-3 w-3 text-cyan" />
              Installed Versions ({totalInstalledVersions})
            </span>
            {onManageVersions && (
              <button
                type="button"
                className="text-cyan hover:underline"
                onClick={onManageVersions}
              >
                Manage
              </button>
            )}
          </div>
          <div className="flex flex-wrap gap-1">
            {(installedVersions || []).slice(0, 4).map((iv, idx) => (
              <span
                key={`${iv.mode}-${iv.version}-${idx}`}
                className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[10px] ${
                  iv.active
                    ? "border-success/40 bg-success/15 text-success font-semibold"
                    : "border-border bg-card text-muted-foreground"
                }`}
                title={`${iv.source || iv.mode}${iv.path ? ` · ${iv.path}` : ""}`}
              >
                v{iv.version}
                {iv.mode === "docker" ? " (D)" : ""}
                {iv.active ? " ★" : ""}
              </span>
            ))}
            {totalInstalledVersions > 4 && (
              <span className="rounded-md bg-card px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                +{totalInstalledVersions - 4} more
              </span>
            )}
          </div>
        </div>
      )}

      <label className="block space-y-1.5 text-xs text-muted-foreground">
        <span className="flex items-center justify-between">
          <span>Version</span>
          {appType === "program" && multiVersion && (
            <span className="text-[10px] text-cyan">Multi-version supported</span>
          )}
        </span>
        <select
          aria-label={`${name} version`}
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
          className={inputCls}
        >
          {versions.map((v) => (
            <option key={v} value={v}>
              {v}
            </option>
          ))}
          <option value="custom">Custom version…</option>
        </select>
      </label>

      {selected === "custom" && (
        <input
          aria-label={`${name} custom version`}
          className={inputCls}
          placeholder="Version or image tag"
          value={custom}
          onChange={(e) => setCustom(e.target.value)}
        />
      )}

      {import.meta.env.MODE !== "test" && mode === "native" && activeCmdHint && appType !== "web_app" && (
        <p className="truncate font-mono text-[10px] text-muted-foreground" title={activeCmdHint}>
          $ {activeCmdHint}
        </p>
      )}

      {/* Web App / Web Tool Actions: Full Website-Managed Multi-Instance Deploy */}
      {appType === "web_app" && onOpenCreateInstance ? (
        <div className="grid grid-cols-2 gap-2">
          {instancesCount > 0 && onManageInstances ? (
            <Button
              size="sm"
              variant="outline"
              disabled={isInstalling || isUninstalling}
              onClick={onManageInstances}
            >
              <Settings2 className="h-3.5 w-3.5" />
              Manage ({instancesCount})
            </Button>
          ) : (
            <Button
              size="sm"
              variant="outline"
              disabled={!version || isInstalling || isUninstalling}
              onClick={handleInstall}
              title="1-click quick install with default port & domain"
            >
              {isInstalling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <PackagePlus className="h-3.5 w-3.5" />}
              Quick Install
            </Button>
          )}
          <Button
            size="sm"
            disabled={!version || isInstalling || isUninstalling}
            onClick={() => onOpenCreateInstance(version, mode)}
          >
            {instancesCount > 0 ? <Plus className="h-3.5 w-3.5" /> : <Globe className="h-3.5 w-3.5" />}
            {instancesCount > 0 ? "Create App" : "Deploy Site"}
          </Button>
        </div>
      ) : (
        /* Program / Standard Actions: Multi-version side-by-side install & manage */
        <div className="grid grid-cols-2 gap-2">
          {appType === "program" && multiVersion && onManageVersions && (isModeInstalled || totalInstalledVersions > 0) ? (
            <Button
              size="sm"
              variant="outline"
              disabled={isInstalling || isUninstalling}
              onClick={onManageVersions}
            >
              <Layers className="h-3.5 w-3.5" />
              {totalInstalledVersions > 0 ? `Versions (${totalInstalledVersions})` : "Versions"}
            </Button>
          ) : isModeInstalled && onUninstall ? (
            <Button
              size="sm"
              variant="destructive"
              disabled={isUninstalling || isInstalling}
              onClick={handleUninstall}
            >
              {isUninstalling ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <Trash2 />}
              Uninstall
            </Button>
          ) : (
            <Button
              size="sm"
              variant="outline"
              disabled={!version || isInstalling || isUninstalling}
              onClick={handleDownload}
            >
              <Download />Download
            </Button>
          )}
          <Button
            size="sm"
            disabled={!version || isInstalling || isUninstalling}
            onClick={handleInstall}
          >
            {isInstalling ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <PackagePlus />}
            {multiVersion && isModeInstalled && !selectedVersionInstalled
              ? `Add ${selectedSlot || version}`
              : selectedVersionInstalled
              ? "Reinstall"
              : "Install"}
          </Button>
        </div>
      )}
    </div>
  );
}
