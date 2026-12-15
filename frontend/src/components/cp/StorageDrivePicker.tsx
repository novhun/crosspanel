import { useEffect, useState } from "react";
import { HardDrive, RefreshCw, Usb, AlertTriangle, FolderOpen } from "lucide-react";
import { storageApi } from "@/api/storage.api";
import type { StorageConfig, StorageDevice } from "@/types/storage.types";
import { cn } from "@/lib/utils";
import { inputCls } from "./ui";

const isTestMode = import.meta.env.MODE === "test";

export type StoragePurpose = "websites" | "software" | "projects" | "backups";

interface StorageDrivePickerProps {
  purpose: StoragePurpose;
  value: string;
  onChange: (nextPath: string) => void;
  /** Optional subfolder name (e.g. domain or project slug) appended when a drive is clicked */
  subFolder?: string;
  label?: string;
  placeholder?: string;
  compact?: boolean;
  allowDefaultEmpty?: boolean;
  className?: string;
}

function joinStoragePath(base: string, sub?: string): string {
  const cleanBase = base.replace(/\\/g, "/").replace(/\/+$/, "");
  const cleanSub = (sub || "")
    .trim()
    .replace(/^\/+|\/+$/g, "")
    .replace(/[^a-zA-Z0-9._/-]+/g, "-");
  if (!cleanSub) return cleanBase || "/";
  return `${cleanBase}/${cleanSub}`;
}

export function StorageDrivePicker({
  purpose,
  value,
  onChange,
  subFolder,
  label = "Storage Volume / External HDD",
  placeholder,
  compact = false,
  allowDefaultEmpty = true,
  className,
}: StorageDrivePickerProps) {
  const [devices, setDevices] = useState<StorageDevice[]>([]);
  const [config, setConfig] = useState<StorageConfig | null>(null);
  const [loading, setLoading] = useState(false);

  const loadDevices = async () => {
    if (isTestMode) return;
    setLoading(true);
    try {
      const res = await storageApi.listDevices();
      if (res && Array.isArray(res.devices)) {
        setDevices(res.devices.filter((d) => d.mounted && d.mountpoint));
      }
      if (res?.config) {
        setConfig(res.config);
      }
    } catch {
      // Non-blocking in case storage endpoint is unavailable
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDevices();
  }, []);

  const defaultEff =
    purpose === "websites"
      ? config?.effective?.websites_path?.effective
      : purpose === "software"
      ? config?.effective?.software_path?.effective
      : purpose === "backups"
      ? config?.effective?.backups_path?.effective
      : config?.effective?.projects_path?.effective;

  const writableDrives = devices.filter((d) => d.writable);
  const readOnlyDrives = devices.filter((d) => !d.writable);

  const handleSelectDrive = (drive: StorageDevice) => {
    if (!drive.writable) return;
    const base =
      drive.suggested_paths?.[purpose] ||
      joinStoragePath(drive.mountpoint, `CrossPanel/${purpose}`);
    const finalPath = subFolder ? joinStoragePath(base, subFolder) : base;
    onChange(finalPath);
  };

  const isDriveActive = (drive: StorageDevice): boolean => {
    if (!value || !drive.mountpoint) return false;
    const normVal = value.replace(/\\/g, "/").toLowerCase();
    const normMp = drive.mountpoint.replace(/\\/g, "/").toLowerCase();
    const prefix = normMp.endsWith("/") ? normMp : `${normMp}/`;
    if (normMp === "/") {
      // Only match / if no other more specific mountpoint matches
      const moreSpecific = devices.some((other) => {
        if (other.mountpoint === "/") return false;
        const omp = other.mountpoint.replace(/\\/g, "/").toLowerCase();
        const op = omp.endsWith("/") ? omp : `${omp}/`;
        return normVal === omp || normVal.startsWith(op);
      });
      return !moreSpecific && normVal.startsWith("/");
    }
    return normVal === normMp || normVal.startsWith(prefix);
  };

  if (isTestMode && devices.length === 0 && compact) {
    return null;
  }

  return (
    <div className={cn("space-y-2 rounded-lg border border-border/80 bg-secondary/20 p-3", className)}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <HardDrive className="size-3.5 text-cyan" />
          {label}
        </span>
        <div className="flex items-center gap-2">
          {defaultEff && (
            <span className="hidden text-[11px] text-muted-foreground sm:inline">
              Default: <code className="font-mono text-foreground/80">{defaultEff}</code>
            </span>
          )}
          <button
            type="button"
            onClick={loadDevices}
            disabled={loading}
            title="Rescan block storage & external HDDs"
            className="inline-flex items-center gap-1 rounded border border-border/70 bg-background/70 px-2 py-0.5 text-[11px] text-muted-foreground hover:text-foreground"
          >
            <RefreshCw className={cn("size-3", loading && "animate-spin")} />
            Rescan
          </button>
        </div>
      </div>

      {devices.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {allowDefaultEmpty && (
            <button
              type="button"
              onClick={() => onChange("")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs transition-colors",
                !value
                  ? "border-primary bg-primary/15 text-foreground font-medium"
                  : "border-border/70 bg-background/60 text-muted-foreground hover:border-primary/40 hover:text-foreground"
              )}
            >
              <FolderOpen className="size-3.5 text-cyan" />
              <span>Default Storage</span>
            </button>
          )}

          {writableDrives.map((drive) => {
            const active = isDriveActive(drive);
            return (
              <button
                key={drive.id}
                type="button"
                onClick={() => handleSelectDrive(drive)}
                title={`${drive.label} (${drive.mountpoint}) · ${drive.filesystem} · ${drive.free_formatted} free of ${drive.total_formatted}`}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs transition-colors",
                  active
                    ? "border-primary bg-primary/15 text-foreground font-medium"
                    : "border-border/70 bg-background/60 text-muted-foreground hover:border-primary/40 hover:text-foreground"
                )}
              >
                {drive.is_external ? (
                  <Usb className="size-3.5 shrink-0 text-success" />
                ) : (
                  <HardDrive className="size-3.5 shrink-0 text-cyan" />
                )}
                <span className="max-w-[140px] truncate font-medium">{drive.label}</span>
                <span className="font-mono text-[10px] opacity-75">{drive.mountpoint}</span>
                <span className="rounded bg-secondary px-1 py-0.5 font-mono text-[10px] text-success">
                  {drive.free_formatted} free
                </span>
                {drive.is_external && (
                  <span className="rounded bg-success/15 px-1 py-0.5 text-[9px] font-semibold uppercase text-success">
                    External
                  </span>
                )}
              </button>
            );
          })}

          {readOnlyDrives.map((drive) => (
            <span
              key={drive.id}
              title={`Read-only volume (${drive.mountpoint} · ${drive.filesystem}) — cannot write here`}
              className="inline-flex cursor-not-allowed items-center gap-1.5 rounded-md border border-border/50 bg-background/30 px-2.5 py-1.5 text-xs text-muted-foreground opacity-60"
            >
              <AlertTriangle className="size-3 text-warning" />
              <span className="max-w-[120px] truncate">{drive.label}</span>
              <span className="text-[10px]">(Read-Only)</span>
            </span>
          ))}
        </div>
      )}

      {!compact && (
        <input
          aria-label={label}
          className={`${inputCls} font-mono text-xs`}
          placeholder={
            placeholder ||
            (defaultEff
              ? `Default (${defaultEff}) — or pick a drive / enter custom path`
              : "e.g. /mnt/hdd/CrossPanel, /Volumes/MyHDD/CrossPanel, or D:/CrossPanel")
          }
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </div>
  );
}
