import { useEffect, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import {
  CheckCircle2,
  FolderOpen,
  FolderPlus,
  Globe,
  HardDrive,
  Loader2,
  Package,
  Plug,
  RefreshCw,
  Rocket,
  Save,
  ShieldAlert,
  Unplug,
  Usb,
  Archive,
  RotateCcw,
} from "lucide-react";
import { toast } from "sonner";
import { storageApi } from "@/api/storage.api";
import type { StorageConfig, StorageDevice, StorageDevicesResponse } from "@/types/storage.types";
import { Button } from "@/components/ui/button";
import { Pill, inputCls } from "./ui";
import { confirmAction } from "./ConfirmActionDialog";
import { cn } from "@/lib/utils";

const isTestMode = import.meta.env.MODE === "test";

export function StorageManagerPanel() {
  const navigate = useNavigate();
  const [data, setData] = useState<StorageDevicesResponse | null>(null);
  const [loading, setLoading] = useState(!isTestMode);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [savingConfig, setSavingConfig] = useState(false);
  const [terminalHint, setTerminalHint] = useState<{ title: string; command: string } | null>(null);

  const [form, setForm] = useState({
    software_path: "",
    websites_path: "",
    projects_path: "",
    backups_path: "",
  });

  const syncFormFromConfig = (cfg?: StorageConfig) => {
    if (!cfg) return;
    setForm({
      software_path: cfg.software_path || "",
      websites_path: cfg.websites_path || "",
      projects_path: cfg.projects_path || "",
      backups_path: cfg.backups_path || "",
    });
  };

  const loadStorage = async (silent = false) => {
    if (isTestMode) return;
    setLoading(true);
    try {
      const res = await storageApi.listDevices();
      setData(res);
      syncFormFromConfig(res.config);
    } catch (e: any) {
      if (!silent) toast.error(e?.message || "Failed to scan block storage & external drives.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStorage(true);
  }, []);

  const handleSaveConfig = async () => {
    setSavingConfig(true);
    try {
      const res = await storageApi.updateConfig(form);
      toast.success(res.message || "Default storage locations saved.");
      await loadStorage(true);
    } catch (e: any) {
      toast.error(e?.message || "Could not save storage paths.");
    } finally {
      setSavingConfig(false);
    }
  };

  const handleMount = async (dev: StorageDevice) => {
    setBusyId(`mount:${dev.id}`);
    setTerminalHint(null);
    try {
      const res = await storageApi.mount({
        device: dev.device,
        disk_number: dev.disk_number ?? undefined,
        partition_number: dev.partition_number ?? undefined,
      });
      if (res.success) {
        toast.success(res.message || `Mounted ${dev.label}`);
        await loadStorage(true);
      } else if (res.requires_terminal && res.command) {
        setTerminalHint({ title: `Mount ${dev.device}`, command: res.command });
        toast.info(res.message || "Administrator / sudo command required to mount this block device.");
      } else {
        toast.error(res.message || `Failed to mount ${dev.device}`);
      }
    } catch (e: any) {
      toast.error(e?.message || "Mount operation failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleUnmount = async (dev: StorageDevice, eject = false) => {
    const confirmed = await confirmAction({
      title: `${eject ? "Safely Eject" : "Unmount"} ${dev.label}?`,
      description: `Confirm ${eject ? "ejecting" : "unmounting"} ${dev.label} (${dev.mountpoint}).`,
      target: `${dev.device} → ${dev.mountpoint}`,
      category: "Block Storage",
      impact: "Any websites, databases, or software running from this drive will become unavailable until remounted.",
      tone: "warning",
      confirmLabel: eject ? "Yes, Safely Eject" : "Yes, Unmount Drive",
    });
    if (!confirmed) return;

    setBusyId(`unmount:${dev.id}`);
    setTerminalHint(null);
    try {
      const res = await storageApi.unmount({
        device: eject ? dev.whole_disk || dev.device : dev.device,
        mountpoint: dev.mountpoint,
        eject,
      });
      if (res.success) {
        toast.success(res.message || `${eject ? "Ejected" : "Unmounted"} ${dev.label}`);
        await loadStorage(true);
      } else if (res.requires_terminal && res.command) {
        setTerminalHint({ title: `Unmount ${dev.device}`, command: res.command });
        toast.info(res.message || "Elevated privileges required.");
      } else {
        toast.error(res.message || "Unmount failed.");
      }
    } catch (e: any) {
      toast.error(e?.message || "Unmount failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handlePrepare = async (
    dev: StorageDevice,
    roles?: Array<"software" | "websites" | "projects" | "backups">
  ) => {
    if (!dev.mountpoint) return;
    setBusyId(`prepare:${dev.id}`);
    try {
      const res = await storageApi.prepare({
        mountpoint: dev.mountpoint,
        folder_name: "CrossPanel",
        ...(roles && roles.length ? { set_as_default_for: roles } : {}),
      });
      toast.success(
        roles?.length
          ? `${dev.label} prepared and assigned for ${roles.join(", ")}.`
          : res.message || `Prepared CrossPanel storage folders on ${dev.label}.`
      );
      await loadStorage(true);
    } catch (e: any) {
      toast.error(e?.message || "Failed to prepare storage drive.");
    } finally {
      setBusyId(null);
    }
  };

  const devices = data?.devices || [];
  const summary = data?.summary;
  const cfg = data?.config;

  return (
    <div className="space-y-6">
      {/* Header & Summary */}
      <div className="rounded-xl border border-border bg-card p-5 shadow-card">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <HardDrive className="size-5 text-cyan" />
              <h2 className="text-lg font-semibold">Block Storage &amp; External HDD Manager</h2>
              {data?.host_os && (
                <Pill tone="primary">{data.host_os.toUpperCase()}</Pill>
              )}
            </div>
            <p className="text-sm text-muted-foreground">
              Detect and mount real physical disks, block storage volumes, and USB / external HDDs on Linux, macOS, or Windows. Use them for installing software, hosting websites, deploying projects, and browsing in File Manager.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => loadStorage(false)} disabled={loading}>
            <RefreshCw className={cn("size-4", loading && "animate-spin")} />
            Rescan Drives
          </Button>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-border/70 bg-secondary/30 p-3">
            <div className="text-xs text-muted-foreground">Detected Block Volumes</div>
            <div className="mt-1 font-mono text-xl font-bold">{summary?.total_devices ?? 0}</div>
            <div className="text-[11px] text-muted-foreground">
              {summary?.mounted_count ?? 0} mounted · {summary?.unmounted_count ?? 0} unmounted
            </div>
          </div>
          <div className="rounded-lg border border-border/70 bg-secondary/30 p-3">
            <div className="text-xs text-muted-foreground">External HDDs / Removable</div>
            <div className="mt-1 font-mono text-xl font-bold text-success">
              {summary?.external_count ?? 0}
            </div>
            <div className="text-[11px] text-muted-foreground">USB / Thunderbolt / External</div>
          </div>
          <div className="rounded-lg border border-border/70 bg-secondary/30 p-3">
            <div className="text-xs text-muted-foreground">Total Mounted Capacity</div>
            <div className="mt-1 font-mono text-xl font-bold">
              {summary?.total_capacity_formatted || "0 B"}
            </div>
            <div className="text-[11px] text-muted-foreground">Across all mounted disks</div>
          </div>
          <div className="rounded-lg border border-border/70 bg-secondary/30 p-3">
            <div className="text-xs text-muted-foreground">Available Free Space</div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan">
              {summary?.total_free_formatted || "0 B"}
            </div>
            <div className="text-[11px] text-muted-foreground">Ready for websites &amp; software</div>
          </div>
        </div>
      </div>

      {terminalHint && (
        <div className="rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm">
          <div className="flex items-center gap-2 font-semibold text-warning">
            <ShieldAlert className="size-4" />
            Elevated Privileges Required — {terminalHint.title}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Run this command in your host terminal (or Web Terminal) with administrator/sudo access, then click Rescan Drives:
          </p>
          <pre className="mt-2 overflow-x-auto rounded bg-background/80 p-2.5 font-mono text-xs text-foreground">
            {terminalHint.command}
          </pre>
        </div>
      )}

      {/* Physical Disks & External Drives Grid */}
      <div className="rounded-xl border border-border bg-card p-5 shadow-card">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h3 className="text-base font-semibold">Connected Block Storage &amp; External Drives</h3>
            <p className="text-xs text-muted-foreground">
              Click “Use for All” on any mounted external HDD or block disk to store Software, Websites, Apps, and Backups on it automatically.
            </p>
          </div>
        </div>

        {loading && devices.length === 0 ? (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            Scanning physical disks and external drives...
          </div>
        ) : devices.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
            No block storage devices detected yet. Connect an external HDD / block volume and click Rescan Drives.
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {devices.map((dev) => {
              const isBusy = busyId?.endsWith(`:${dev.id}`);
              const barTone =
                dev.percent >= 90
                  ? "bg-destructive"
                  : dev.percent >= 75
                  ? "bg-warning"
                  : dev.is_external
                  ? "bg-success"
                  : "bg-cyan";
              return (
                <div
                  key={dev.id}
                  className={cn(
                    "flex flex-col justify-between rounded-xl border p-4 transition-colors",
                    dev.is_external
                      ? "border-success/35 bg-success/[0.03]"
                      : "border-border bg-secondary/20"
                  )}
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <div
                          className={cn(
                            "grid size-10 shrink-0 place-items-center rounded-lg",
                            dev.is_external
                              ? "bg-success/15 text-success"
                              : dev.is_system
                              ? "bg-primary/15 text-cyan"
                              : "bg-secondary text-foreground"
                          )}
                        >
                          {dev.is_external ? <Usb className="size-5" /> : <HardDrive className="size-5" />}
                        </div>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="truncate font-semibold">{dev.label}</span>
                            {dev.is_external && <Pill tone="success">External HDD</Pill>}
                            {dev.is_system && <Pill tone="muted">System</Pill>}
                            {!dev.mounted && <Pill tone="warning">Unmounted</Pill>}
                            {dev.mounted && !dev.writable && <Pill tone="warning">Read-Only</Pill>}
                          </div>
                          <div className="mt-0.5 truncate font-mono text-xs text-muted-foreground">
                            {dev.device}
                            {dev.mountpoint ? ` → ${dev.mountpoint}` : " (Not mounted)"}
                          </div>
                        </div>
                      </div>
                      <span className="shrink-0 rounded bg-secondary px-2 py-0.5 font-mono text-[11px] font-medium text-muted-foreground">
                        {dev.filesystem} · {dev.transport}
                      </span>
                    </div>

                    {dev.model && (
                      <div className="text-xs text-muted-foreground">
                        Hardware: <span className="text-foreground/85">{dev.vendor ? `${dev.vendor} ` : ""}{dev.model}</span>
                      </div>
                    )}

                    {/* Capacity Bar */}
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="text-muted-foreground">
                          {dev.mounted
                            ? `${dev.used_formatted} used / ${dev.total_formatted}`
                            : `Capacity: ${dev.total_formatted}`}
                        </span>
                        <span className="font-mono font-semibold text-foreground">
                          {dev.mounted ? `${dev.free_formatted} free (${dev.percent}%)` : "Not mounted"}
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-secondary">
                        <div
                          className={cn("h-full rounded-full transition-all", barTone)}
                          style={{ width: `${dev.mounted ? Math.min(100, Math.max(2, dev.percent)) : 0}%` }}
                        />
                      </div>
                    </div>

                    {dev.assigned_roles.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5 text-xs">
                        <span className="text-muted-foreground">Active for:</span>
                        {dev.assigned_roles.map((r) => (
                          <span
                            key={r}
                            className="inline-flex items-center gap-1 rounded-full bg-primary/15 px-2 py-0.5 text-[11px] font-medium text-cyan"
                          >
                            <CheckCircle2 className="size-3" />
                            {r}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Actions */}
                  <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
                    {dev.mounted ? (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => navigate({ to: "/files", search: { path: dev.mountpoint } as any })}
                        >
                          <FolderOpen className="size-3.5" />
                          Browse Files
                        </Button>
                        {dev.writable && (
                          <>
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={Boolean(isBusy)}
                              onClick={() => handlePrepare(dev, ["software", "websites", "projects", "backups"])}
                            >
                              {isBusy ? <Loader2 className="size-3.5 animate-spin" /> : <FolderPlus className="size-3.5" />}
                              Use for All
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={Boolean(isBusy)}
                              onClick={() => handlePrepare(dev, ["websites"])}
                              title="Host new websites on this drive"
                            >
                              <Globe className="size-3.5 text-cyan" />
                              Websites
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={Boolean(isBusy)}
                              onClick={() => handlePrepare(dev, ["software", "projects"])}
                              title="Install software & apps on this drive"
                            >
                              <Package className="size-3.5 text-success" />
                              Software
                            </Button>
                          </>
                        )}
                        {dev.can_unmount && (
                          <Button
                            size="sm"
                            variant="ghost"
                            className="ml-auto text-warning hover:text-warning"
                            disabled={Boolean(isBusy)}
                            onClick={() => handleUnmount(dev, dev.is_external)}
                          >
                            <Unplug className="size-3.5" />
                            {dev.is_external ? "Eject" : "Unmount"}
                          </Button>
                        )}
                      </>
                    ) : (
                      <Button
                        size="sm"
                        disabled={Boolean(isBusy)}
                        onClick={() => handleMount(dev)}
                      >
                        {isBusy ? <Loader2 className="size-3.5 animate-spin" /> : <Plug className="size-3.5" />}
                        Mount Block Storage
                      </Button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Default Storage Locations Form */}
      <div className="rounded-xl border border-border bg-card p-5 shadow-card">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold">Default CrossPanel Storage Locations</h3>
            <p className="text-xs text-muted-foreground">
              Assign any mounted block storage, external HDD, or local folder on Linux, macOS, or Windows. Leave blank to use the built-in default path.
            </p>
          </div>
          <Button onClick={handleSaveConfig} disabled={savingConfig}>
            {savingConfig ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
            Save Storage Paths
          </Button>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          {(
            [
              {
                key: "software_path" as const,
                title: "Software & Services Install Path",
                desc: "Used for portable packages, runtimes, multi-version tools, downloads, and Docker service data volumes.",
                icon: Package,
              },
              {
                key: "websites_path" as const,
                title: "Default Website Hosting Root",
                desc: "Parent folder automatically used when creating new websites in Website Manager.",
                icon: Globe,
              },
              {
                key: "projects_path" as const,
                title: "Apps & Deployments Directory",
                desc: "Where One-Click web apps, Git repos, ZIP uploads, and Docker Compose projects live.",
                icon: Rocket,
              },
              {
                key: "backups_path" as const,
                title: "Backups Storage Directory",
                desc: "Destination folder on block storage / external HDD for backups and snapshots.",
                icon: Archive,
              },
            ] as const
          ).map(({ key, title, desc, icon: Icon }) => {
            const eff = cfg?.effective?.[key];
            const defPath = cfg?.defaults?.[key] || "";
            return (
              <div key={key} className="space-y-2 rounded-lg border border-border/80 bg-secondary/20 p-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold">
                    <Icon className="size-4 text-cyan" />
                    {title}
                  </div>
                  {eff && (
                    <span
                      className={cn(
                        "rounded-full px-2 py-0.5 font-mono text-[10px] font-medium",
                        eff.online && eff.writable
                          ? "bg-success/15 text-success"
                          : "bg-warning/15 text-warning"
                      )}
                    >
                      {eff.online && eff.writable ? `${eff.free_formatted} free` : "Offline / Read-Only"}
                    </span>
                  )}
                </div>
                <p className="text-xs text-muted-foreground">{desc}</p>
                <div className="flex gap-2">
                  <input
                    aria-label={title}
                    className={`${inputCls} font-mono text-xs`}
                    placeholder={defPath || "/mnt/hdd/CrossPanel/... or D:/CrossPanel/..."}
                    value={form[key]}
                    onChange={(e) => setForm((prev) => ({ ...prev, [key]: e.target.value }))}
                  />
                  {form[key] && (
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      title="Reset to default"
                      onClick={() => setForm((prev) => ({ ...prev, [key]: "" }))}
                    >
                      <RotateCcw className="size-4" />
                    </Button>
                  )}
                </div>
                {eff && (
                  <div className="truncate font-mono text-[11px] text-muted-foreground">
                    Active: <span className="text-foreground/80">{eff.effective}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
