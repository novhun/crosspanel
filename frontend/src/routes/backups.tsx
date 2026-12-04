import { createFileRoute, Link } from "@tanstack/react-router";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  Archive,
  Clock,
  Cloud,
  CloudDownload,
  CloudUpload,
  Database,
  Download,
  ExternalLink,
  Eye,
  FolderArchive,
  Globe,
  HardDrive,
  Layers,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Server,
  Trash2,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Panel, Pill, inputCls } from "@/components/cp/ui";
import { SkillIcon } from "@/components/cp/SkillIcon";
import { meta } from "@/components/cp/meta";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  backupApi,
  type BackupDatabaseOption,
  type BackupInspectResponse,
  type BackupKind,
  type BackupServiceOption,
  type BackupSnapshotItem,
  type BackupStorageDestination,
  type BackupWebsiteOption,
} from "@/api/backup.api";
import { cloudApi, type CloudStorageFileItem } from "@/api/cloud.api";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";

export const Route = createFileRoute("/backups")({
  head: () =>
    meta(
      "Backup & Restore",
      "Full system, database, website, service, and directory backup & restore with local and cloud storage (FTP/SFTP, S3/R2, Google Drive, OneDrive, Nextcloud).",
    ),
  component: Page,
});

const PROVIDER_LABELS: Record<string, string> = {
  ftp_storage: "FTP / SFTP",
  s3_r2: "S3 / R2",
  google_drive: "Google Drive",
  onedrive: "OneDrive",
  nextcloud: "Nextcloud",
};

function kindIcon(kind: BackupKind) {
  switch (kind) {
    case "full":
      return <Layers className="h-5 w-5 text-cyan" />;
    case "database":
      return <Database className="h-5 w-5 text-cyan" />;
    case "website":
      return <Globe className="h-5 w-5 text-cyan" />;
    case "service":
      return <Server className="h-5 w-5 text-cyan" />;
    case "directory":
      return <FolderArchive className="h-5 w-5 text-cyan" />;
    default:
      return <Archive className="h-5 w-5 text-cyan" />;
  }
}

function kindLabel(kind: BackupKind): string {
  switch (kind) {
    case "full":
      return "Full System";
    case "database":
      return "Database";
    case "website":
      return "Website";
    case "service":
      return "Service";
    case "directory":
      return "Directory";
    default:
      return kind;
  }
}

function kindTone(kind: BackupKind): "primary" | "success" | "warning" | "muted" {
  switch (kind) {
    case "full":
      return "success";
    case "website":
    case "service":
      return "primary";
    case "directory":
      return "warning";
    default:
      return "muted";
  }
}

function Page() {
  const [tab, setTab] = useState("local");
  const [backups, setBackups] = useState<BackupSnapshotItem[]>([]);
  const [databases, setDatabases] = useState<BackupDatabaseOption[]>([]);
  const [websites, setWebsites] = useState<BackupWebsiteOption[]>([]);
  const [services, setServices] = useState<BackupServiceOption[]>([]);
  const [destinations, setDestinations] = useState<BackupStorageDestination[]>([]);
  const [loading, setLoading] = useState(false);

  // Local filters
  const [kindFilter, setKindFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");

  // Create Backup modal state
  const [createOpen, setCreateOpen] = useState(false);
  const [createMode, setCreateMode] = useState<BackupKind>("full");
  const [busy, setBusy] = useState(false);

  // Mode-specific fields
  const [fullIncWebsites, setFullIncWebsites] = useState(true);
  const [fullIncDatabases, setFullIncDatabases] = useState(true);
  const [fullIncServices, setFullIncServices] = useState(true);
  const [excludeHeavy, setExcludeHeavy] = useState(true);

  const [dbName, setDbName] = useState("crosspanel");
  const [websiteDomain, setWebsiteDomain] = useState("");
  const [serviceName, setServiceName] = useState("nginx");
  const [serviceCustomPath, setServiceCustomPath] = useState("");
  const [dirPath, setDirPath] = useState("");
  const [dirLabel, setDirLabel] = useState("");

  // Optional cloud upload on create
  const [createStorageId, setCreateStorageId] = useState<string>("");
  const [createRemotePath, setCreateRemotePath] = useState("");

  // Upload existing snapshot to cloud dialog
  const [uploadTarget, setUploadTarget] = useState<BackupSnapshotItem | undefined>();
  const [uploadStorageId, setUploadStorageId] = useState<string>("");
  const [uploadRemotePath, setUploadRemotePath] = useState("");
  const [uploadingCloud, setUploadingCloud] = useState(false);

  // Inspect dialog
  const [inspectData, setInspectData] = useState<BackupInspectResponse | undefined>();
  const [inspecting, setInspecting] = useState(false);

  // Restore dialog
  const [restoreTarget, setRestoreTarget] = useState<BackupSnapshotItem | undefined>();
  const [restoreInspect, setRestoreInspect] = useState<BackupInspectResponse | null>(null);
  const [restorePath, setRestorePath] = useState("");
  const [restartService, setRestartService] = useState(false);
  const [confirmed, setConfirmed] = useState(false);

  // Delete confirmation
  const [deleteTarget, setDeleteTarget] = useState<BackupSnapshotItem | undefined>();

  // Remote Cloud Browser
  const [browseStorageId, setBrowseStorageId] = useState<string>("");
  const [remoteFiles, setRemoteFiles] = useState<CloudStorageFileItem[]>([]);
  const [loadingRemote, setLoadingRemote] = useState(false);
  const [pullingId, setPullingId] = useState<string | null>(null);

  // Local file upload ref
  const uploadInputRef = useRef<HTMLInputElement>(null);
  const [importingFile, setImportingFile] = useState(false);

  const loadOverview = useCallback(async () => {
    if (import.meta.env.MODE === "test") return;
    setLoading(true);
    try {
      const ov = await backupApi.getOverview();
      setBackups(ov.backups || []);
      setDatabases(ov.databases || []);
      setWebsites(ov.websites || []);
      setServices(ov.services || []);
      setDestinations(ov.destinations || []);
      if (ov.databases?.length && !dbName) setDbName(ov.databases[0]!.name);
      if (ov.websites?.length && !websiteDomain) setWebsiteDomain(ov.websites[0]!.domain);
      if (ov.services?.length) {
        const avail = ov.services.find((s) => s.available) || ov.services[0];
        if (avail) setServiceName((prev) => prev || avail.name);
      }
      if (ov.destinations?.length) {
        const firstId = String(ov.destinations[0]!.id);
        setBrowseStorageId((prev) => prev || firstId);
        setUploadStorageId((prev) => prev || firstId);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to load backup inventory");
    } finally {
      setLoading(false);
    }
  }, [dbName, websiteDomain]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useCrossPanelSync((sig) => {
    if (!sig || ["cloud", "cron", "database", "website", "backup", "focus"].includes(sig.entity)) {
      void loadOverview();
    }
  });

  const loadRemoteFiles = useCallback(async (connIdStr: string) => {
    if (!connIdStr || import.meta.env.MODE === "test") return;
    setLoadingRemote(true);
    try {
      const res = await cloudApi.listStorageFiles(Number(connIdStr));
      setRemoteFiles(res.files || []);
    } catch (err: any) {
      setRemoteFiles([]);
      toast.error(err?.message || "Failed to list remote backup files");
    } finally {
      setLoadingRemote(false);
    }
  }, []);

  useEffect(() => {
    if (tab === "remote" && browseStorageId) {
      void loadRemoteFiles(browseStorageId);
    }
  }, [tab, browseStorageId, loadRemoteFiles]);

  const visibleBackups = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return backups.filter((b) => {
      const matchKind = kindFilter === "all" || b.backup_kind === kindFilter;
      const matchQ =
        !q ||
        b.filename.toLowerCase().includes(q) ||
        (b.target || "").toLowerCase().includes(q) ||
        (b.notes || "").toLowerCase().includes(q);
      return matchKind && matchQ;
    });
  }, [backups, kindFilter, searchQuery]);

  function openCreateModal(mode: BackupKind) {
    setCreateMode(mode);
    setCreateOpen(true);
  }

  async function handleCreateBackup(event: FormEvent) {
    event.preventDefault();
    const storageIdNum = createStorageId ? Number(createStorageId) : null;
    const remote = createRemotePath.trim();

    setBusy(true);
    try {
      let res;
      if (createMode === "full") {
        res = await backupApi.createFull({
          include_websites: fullIncWebsites,
          include_databases: fullIncDatabases,
          include_services: fullIncServices,
          exclude_node_modules: excludeHeavy,
          storage_connection_id: storageIdNum,
          remote_path: remote,
        });
      } else if (createMode === "database") {
        if (!dbName.trim()) throw new Error("Select or enter a database name.");
        res = await backupApi.createDatabase({
          db_name: dbName.trim(),
          storage_connection_id: storageIdNum,
          remote_path: remote,
        });
      } else if (createMode === "website") {
        if (!websiteDomain.trim()) throw new Error("Select a website to back up.");
        res = await backupApi.createWebsite({
          domain: websiteDomain.trim(),
          exclude_node_modules: excludeHeavy,
          storage_connection_id: storageIdNum,
          remote_path: remote,
        });
      } else if (createMode === "service") {
        if (!serviceName.trim()) throw new Error("Select or enter a service name.");
        res = await backupApi.createService({
          service_name: serviceName.trim(),
          custom_path: serviceCustomPath.trim(),
          storage_connection_id: storageIdNum,
          remote_path: remote,
        });
      } else {
        if (!dirPath.trim()) throw new Error("Enter a directory path to archive.");
        res = await backupApi.createDirectory({
          target_path: dirPath.trim(),
          label: dirLabel.trim(),
          exclude_node_modules: excludeHeavy,
          storage_connection_id: storageIdNum,
          remote_path: remote,
        });
      }

      if (res.cloud_upload && !res.cloud_upload.success) {
        toast.warning(res.message);
      } else {
        toast.success(res.message);
      }
      setCreateOpen(false);
      setCreateRemotePath("");
      broadcastSync("backup", "create");
      await loadOverview();
    } catch (err: any) {
      toast.error(err?.message || "Failed to create backup");
    } finally {
      setBusy(false);
    }
  }

  async function openRestoreModal(b: BackupSnapshotItem) {
    setRestoreTarget(b);
    setRestorePath("");
    setRestartService(b.backup_kind === "service");
    setConfirmed(false);
    setRestoreInspect(null);
    try {
      const info = await backupApi.inspect(b.filename);
      setRestoreInspect(info);
    } catch {
      setRestoreInspect(null);
    }
  }

  async function handleInspect(b: BackupSnapshotItem) {
    setInspecting(true);
    try {
      const info = await backupApi.inspect(b.filename);
      setInspectData(info);
    } catch (err: any) {
      toast.error(err?.message || "Unable to inspect archive");
    } finally {
      setInspecting(false);
    }
  }

  async function handleRestore() {
    if (!restoreTarget) return;
    setBusy(true);
    try {
      const res = await backupApi.restore(restoreTarget.filename, {
        restore_path: restorePath.trim(),
        restart_service: restartService,
      });
      toast.success(res.message || `Restored ${restoreTarget.filename}`);
      setRestoreTarget(undefined);
      broadcastSync("backup", "restore");
      await loadOverview();
    } catch (err: any) {
      toast.error(err?.message || "Restore failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteBackup() {
    if (!deleteTarget) return;
    setBusy(true);
    try {
      await backupApi.delete(deleteTarget.filename);
      setBackups((cur) => cur.filter((x) => x.filename !== deleteTarget.filename));
      toast.success(`Deleted snapshot "${deleteTarget.filename}"`);
      setDeleteTarget(undefined);
      broadcastSync("backup", "delete");
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete backup");
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadSnapshotToCloud(event: FormEvent) {
    event.preventDefault();
    if (!uploadTarget || !uploadStorageId) {
      toast.error("Select a connected cloud storage destination");
      return;
    }
    setUploadingCloud(true);
    try {
      const res = await cloudApi.uploadBackupToStorage(Number(uploadStorageId), {
        filename: uploadTarget.filename,
        remote_subpath: uploadRemotePath.trim(),
      });
      toast.success(res.message || `Uploaded ${uploadTarget.filename} to cloud storage`);
      setUploadTarget(undefined);
      setUploadRemotePath("");
      await loadOverview();
    } catch (err: any) {
      toast.error(err?.message || "Cloud upload failed");
    } finally {
      setUploadingCloud(false);
    }
  }

  async function handlePullRemote(file: CloudStorageFileItem) {
    if (!browseStorageId) return;
    setPullingId(file.id);
    try {
      const res = await cloudApi.pullBackupFromStorage(Number(browseStorageId), {
        remote_id_or_path: file.id || file.path,
        filename: file.name,
      });
      toast.success(res.message || `Pulled ${file.name} into local backups`);
      await loadOverview();
      setTab("local");
    } catch (err: any) {
      toast.error(err?.message || "Failed to pull remote backup");
    } finally {
      setPullingId(null);
    }
  }

  async function handleImportLocalFile(file: File) {
    setImportingFile(true);
    try {
      const res = await backupApi.uploadFile(file);
      toast.success(res.message);
      await loadOverview();
    } catch (err: any) {
      toast.error(err?.message || "Failed to upload backup file");
    } finally {
      setImportingFile(false);
    }
  }

  const selectedServiceInfo = services.find((s) => s.name === serviceName);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Backup & Restore"
        desc="Full system, database, website, service & directory snapshots with one-click restore and cloud sync"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/cloud">
              <Button variant="outline" size="sm">
                <Cloud className="h-4 w-4" />
                Connect Storage
              </Button>
            </Link>
            <Link to="/cron">
              <Button variant="outline" size="sm">
                <Clock className="h-4 w-4" />
                Schedule in Cron
              </Button>
            </Link>
            <Button
              variant="outline"
              size="sm"
              disabled={importingFile}
              onClick={() => uploadInputRef.current?.click()}
            >
              {importingFile ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
              Import Backup
            </Button>
            <Button variant="outline" size="sm" onClick={() => void loadOverview()} disabled={loading}>
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </Button>
            <Button onClick={() => openCreateModal("full")}>
              <Plus className="h-4 w-4" />
              Create Backup
            </Button>
          </div>
        }
      />

      <input
        ref={uploadInputRef}
        type="file"
        accept=".tar.gz,.tgz,.zip,.sql,.sqlite3,.db"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) void handleImportLocalFile(f);
        }}
      />

      {/* Quick Create Backup Action Cards */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {(
          [
            {
              mode: "full" as BackupKind,
              title: "Full Backup",
              desc: "Panel DB, all DBs, websites & configs",
              icon: Layers,
            },
            {
              mode: "database" as BackupKind,
              title: "Backup Database",
              desc: `${databases.length} database(s) available`,
              icon: Database,
            },
            {
              mode: "website" as BackupKind,
              title: "Backup Website",
              desc: `${websites.length} website(s) configured`,
              icon: Globe,
            },
            {
              mode: "service" as BackupKind,
              title: "Backup Service",
              desc: `${services.filter((s) => s.available).length} host/panel services ready`,
              icon: Server,
            },
            {
              mode: "directory" as BackupKind,
              title: "Backup Directory",
              desc: "Any custom server folder",
              icon: FolderArchive,
            },
          ] as const
        ).map((card) => {
          const Icon = card.icon;
          return (
            <button
              key={card.mode}
              type="button"
              onClick={() => openCreateModal(card.mode)}
              className="glass group flex flex-col items-start rounded-xl border border-border p-4 text-left transition hover:border-cyan/60 hover:bg-secondary/40"
            >
              <div className="flex w-full items-center justify-between">
                <Icon className="h-5 w-5 text-cyan transition group-hover:scale-110" />
                <Plus className="h-4 w-4 text-muted-foreground group-hover:text-cyan" />
              </div>
              <p className="mt-3 font-display text-sm font-semibold">{card.title}</p>
              <p className="mt-0.5 text-xs text-muted-foreground">{card.desc}</p>
            </button>
          );
        })}
      </div>

      {/* Connected Storage Destinations Strip */}
      <div className="glass rounded-2xl border border-border p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cloud className="h-4 w-4 text-cyan" />
            <span className="text-sm font-semibold">Backup Storage Destinations</span>
            <span className="text-xs text-muted-foreground">
              (Local Server + {destinations.length} connected cloud target{destinations.length === 1 ? "" : "s"})
            </span>
          </div>
          <Link to="/cloud" className="inline-flex items-center gap-1 text-xs text-cyan hover:underline">
            Manage FTP / S3 / R2 / Google Drive / OneDrive / Nextcloud
            <ExternalLink className="h-3 w-3" />
          </Link>
        </div>
        <div className="flex flex-wrap gap-2">
          <div className="inline-flex items-center gap-2 rounded-lg border border-border bg-secondary/50 px-3 py-1.5 text-xs">
            <HardDrive className="h-3.5 w-3.5 text-cyan" />
            <span className="font-medium">Local Server</span>
            <Pill tone="success">{backups.length} snapshots</Pill>
          </div>
          {destinations.map((dest) => (
            <button
              key={dest.id}
              type="button"
              onClick={() => {
                setBrowseStorageId(String(dest.id));
                setTab("remote");
              }}
              className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs transition hover:border-cyan/60"
            >
              <SkillIcon name={dest.provider} size={18} />
              <span className="font-medium">{dest.name}</span>
              <span className="text-muted-foreground">{PROVIDER_LABELS[dest.provider] || dest.provider}</span>
              <Pill tone={dest.status === "connected" ? "success" : dest.status === "error" ? "danger" : "warning"}>
                {dest.status}
              </Pill>
            </button>
          ))}
        </div>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-4 flex h-auto w-fit flex-wrap">
          <TabsTrigger value="local">
            <HardDrive className="mr-2 h-4 w-4" />
            Local Snapshots ({backups.length})
          </TabsTrigger>
          <TabsTrigger value="remote">
            <Cloud className="mr-2 h-4 w-4" />
            Remote Cloud Backups ({destinations.length})
          </TabsTrigger>
        </TabsList>

        <TabsContent value="local" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-1.5">
              {[
                { id: "all", label: "All Types" },
                { id: "full", label: "Full System" },
                { id: "database", label: "Database" },
                { id: "website", label: "Website" },
                { id: "service", label: "Service" },
                { id: "directory", label: "Directory" },
              ].map((chip) => (
                <button
                  key={chip.id}
                  type="button"
                  onClick={() => setKindFilter(chip.id)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                    kindFilter === chip.id
                      ? "border-primary bg-primary/20 text-cyan"
                      : "border-border bg-secondary/50 text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {chip.label}
                </button>
              ))}
            </div>
            <input
              aria-label="Search backups"
              placeholder="Search snapshots by filename, domain, service, or DB..."
              className={`${inputCls} w-full sm:w-72`}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>

          <div className="space-y-3">
            {visibleBackups.map((b) => (
              <article key={b.id || b.filename} className="min-w-0 rounded-xl border border-border bg-card p-5">
                <div className="flex flex-wrap items-start gap-3">
                  <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-secondary">
                    {kindIcon(b.backup_kind)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="break-all font-semibold">{b.filename}</h2>
                      <Pill tone={kindTone(b.backup_kind)}>{kindLabel(b.backup_kind)}</Pill>
                      {b.backup_kind === "database" && <Pill tone="primary">{b.engine}</Pill>}
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Target: <span className="font-medium text-foreground">{b.target}</span> · {b.time} · {b.size}
                    </p>
                    {b.notes && <p className="mt-1 text-xs text-muted-foreground">{b.notes}</p>}
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3">
                  <Button size="sm" onClick={() => void openRestoreModal(b)}>
                    <RotateCcw className="h-3.5 w-3.5" />
                    Restore
                  </Button>
                  <Button variant="outline" size="sm" disabled={inspecting} onClick={() => void handleInspect(b)}>
                    <Eye className="h-3.5 w-3.5" />
                    Inspect
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      backupApi.download(b.filename).catch((e) => toast.error(e?.message || "Download failed"))
                    }
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={destinations.length === 0}
                    onClick={() => {
                      setUploadTarget(b);
                      if (!uploadStorageId && destinations[0]) setUploadStorageId(String(destinations[0].id));
                    }}
                  >
                    <CloudUpload className="h-3.5 w-3.5" />
                    Upload to Cloud
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="ml-auto text-destructive"
                    aria-label={`Delete ${b.filename}`}
                    onClick={() => setDeleteTarget(b)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </article>
            ))}
          </div>

          {visibleBackups.length === 0 && (
            <p className="py-12 text-center text-muted-foreground">
              {loading ? "Loading backup snapshots..." : "No matching backup snapshots found."}
            </p>
          )}
        </TabsContent>

        <TabsContent value="remote">
          <Panel
            title="Remote Cloud Storage Browser"
            icon={Cloud}
            action={
              <div className="flex flex-wrap items-center gap-2">
                {destinations.length > 0 && (
                  <select
                    aria-label="Select cloud storage destination"
                    className={`${inputCls} h-9 w-60`}
                    value={browseStorageId}
                    onChange={(e) => setBrowseStorageId(e.target.value)}
                  >
                    {destinations.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name} ({PROVIDER_LABELS[d.provider] || d.provider})
                      </option>
                    ))}
                  </select>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  disabled={!browseStorageId || loadingRemote}
                  onClick={() => void loadRemoteFiles(browseStorageId)}
                >
                  <RefreshCw className={`h-4 w-4 ${loadingRemote ? "animate-spin" : ""}`} />
                  Refresh Files
                </Button>
              </div>
            }
          >
            {destinations.length === 0 ? (
              <div className="py-10 text-center text-sm text-muted-foreground">
                <p>Connect FTP/SFTP, AWS S3 / Cloudflare R2, Google Drive, OneDrive, or Nextcloud first.</p>
                <Link to="/cloud" className="mt-3 inline-block">
                  <Button size="sm">
                    <Cloud className="h-4 w-4" />
                    Go to Cloud Hub
                  </Button>
                </Link>
              </div>
            ) : loadingRemote ? (
              <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading remote backup files…
              </div>
            ) : remoteFiles.length === 0 ? (
              <p className="py-10 text-center text-sm text-muted-foreground">
                No remote backup files found in this destination yet.
              </p>
            ) : (
              <div className="space-y-2.5">
                {remoteFiles.map((f) => (
                  <div
                    key={f.id || f.path}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card/80 p-3.5"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="break-all font-semibold">{f.name}</p>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {f.size_label} {f.modified ? `· ${f.modified}` : ""} · <span className="font-mono">{f.path}</span>
                      </p>
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={pullingId === f.id}
                      onClick={() => void handlePullRemote(f)}
                    >
                      {pullingId === f.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <CloudDownload className="h-3.5 w-3.5" />
                      )}
                      Pull to Local
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </Panel>
        </TabsContent>
      </Tabs>

      {/* CREATE BACKUP DIALOG (Full, Database, Website, Service, Directory) */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>Create Backup Snapshot</DialogTitle>
            <DialogDescription>
              Back up your entire CrossPanel server, a database, a website, any service, or a custom directory.
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-wrap gap-1.5 border-b border-border pb-3">
            {(
              [
                { id: "full", label: "Full Backup" },
                { id: "database", label: "Database" },
                { id: "website", label: "Website" },
                { id: "service", label: "Service" },
                { id: "directory", label: "Directory" },
              ] as const
            ).map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => setCreateMode(m.id)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  createMode === m.id
                    ? "border-primary bg-primary/20 text-cyan"
                    : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>

          <form className="space-y-4" onSubmit={handleCreateBackup}>
            {createMode === "full" && (
              <div className="space-y-3 rounded-xl border border-border bg-secondary/20 p-4">
                <p className="text-xs text-muted-foreground">
                  Creates a unified <code className="font-mono">.tar.gz</code> archive containing CrossPanel&apos;s system database (online SQLite snapshot) plus your selected components:
                </p>
                <div className="flex items-center justify-between text-sm">
                  <span>Include managed databases ({databases.length})</span>
                  <Switch checked={fullIncDatabases} onCheckedChange={setFullIncDatabases} />
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span>Include websites &amp; files ({websites.length})</span>
                  <Switch checked={fullIncWebsites} onCheckedChange={setFullIncWebsites} />
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span>Include service &amp; panel configs (WAF, DNS, Tunnels, Cron, Nginx, etc.)</span>
                  <Switch checked={fullIncServices} onCheckedChange={setFullIncServices} />
                </div>
                <div className="flex items-center justify-between border-t border-border/60 pt-2 text-xs text-muted-foreground">
                  <span>Exclude heavy build/vendor folders (node_modules, .git, venv)</span>
                  <Switch checked={excludeHeavy} onCheckedChange={setExcludeHeavy} />
                </div>
              </div>
            )}

            {createMode === "database" && (
              <label className="block space-y-2 text-sm">
                <span>Database</span>
                <select className={inputCls} value={dbName} onChange={(e) => setDbName(e.target.value)}>
                  {databases.map((d) => (
                    <option key={d.name} value={d.name}>
                      {d.label}
                    </option>
                  ))}
                  {databases.length === 0 && <option value="crosspanel">crosspanel (CrossPanel System DB)</option>}
                </select>
              </label>
            )}

            {createMode === "website" && (
              <div className="space-y-3">
                <label className="block space-y-2 text-sm">
                  <span>Website</span>
                  {websites.length > 0 ? (
                    <select className={inputCls} value={websiteDomain} onChange={(e) => setWebsiteDomain(e.target.value)}>
                      {websites.map((w) => (
                        <option key={w.id} value={w.domain}>
                          {w.domain} ({w.engine} · {w.root || "no root"})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <p className="rounded-lg border border-border bg-secondary/40 p-3 text-xs text-muted-foreground">
                      No websites configured yet. Create a website in <Link to="/website" className="text-cyan underline">/website</Link> or use the Directory backup mode.
                    </p>
                  )}
                </label>
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>Exclude node_modules, .git, venv, dist</span>
                  <Switch checked={excludeHeavy} onCheckedChange={setExcludeHeavy} />
                </div>
              </div>
            )}

            {createMode === "service" && (
              <div className="space-y-3">
                <label className="block space-y-2 text-sm">
                  <span>Service (Host or Panel Service)</span>
                  <select className={inputCls} value={serviceName} onChange={(e) => setServiceName(e.target.value)}>
                    {services.map((s) => (
                      <option key={s.name} value={s.name}>
                        {s.display_name} ({s.category}){s.available ? " ✓" : ""}
                      </option>
                    ))}
                  </select>
                </label>
                {selectedServiceInfo && (
                  <p className="rounded-lg border border-border bg-secondary/30 p-2.5 font-mono text-[11px] text-muted-foreground">
                    {selectedServiceInfo.detected_paths.length > 0
                      ? `Detected paths: ${selectedServiceInfo.detected_paths.join(", ")}`
                      : "No default config path detected on this host — you can add a custom path below."}
                  </p>
                )}
                <label className="block space-y-1.5 text-sm">
                  <span>Additional custom config/data path (optional)</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="/etc/nginx or ./data/custom-service"
                    value={serviceCustomPath}
                    onChange={(e) => setServiceCustomPath(e.target.value)}
                  />
                </label>
              </div>
            )}

            {createMode === "directory" && (
              <div className="space-y-3">
                <label className="block space-y-1.5 text-sm">
                  <span>Directory path</span>
                  <input
                    required
                    className={`${inputCls} font-mono`}
                    placeholder="/var/www/my-app or ./data/projects"
                    value={dirPath}
                    onChange={(e) => setDirPath(e.target.value)}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Archive label (optional)</span>
                  <input
                    className={inputCls}
                    placeholder="my-project"
                    value={dirLabel}
                    onChange={(e) => setDirLabel(e.target.value)}
                  />
                </label>
                <div className="flex items-center justify-between text-xs text-muted-foreground">
                  <span>Exclude node_modules, .git, venv, dist</span>
                  <Switch checked={excludeHeavy} onCheckedChange={setExcludeHeavy} />
                </div>
              </div>
            )}

            {/* Cloud Storage Selector (Shared Across ALL Modes) */}
            <div className="space-y-3 border-t border-border pt-3">
              <label className="block space-y-1.5 text-sm">
                <span className="flex items-center justify-between">
                  <span>Cloud Backup Storage (optional)</span>
                  <Link to="/cloud" className="text-xs text-cyan hover:underline">
                    + Connect Storage
                  </Link>
                </span>
                <select
                  aria-label="Backup storage destination"
                  className={inputCls}
                  value={createStorageId}
                  onChange={(e) => setCreateStorageId(e.target.value)}
                >
                  <option value="">Local Server Only</option>
                  {destinations.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} ({PROVIDER_LABELS[d.provider] || d.provider})
                    </option>
                  ))}
                </select>
              </label>

              {createStorageId && (
                <label className="block space-y-1.5 text-sm">
                  <span>Remote subfolder / prefix (optional)</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder={`${createMode}-backups`}
                    value={createRemotePath}
                    onChange={(e) => setCreateRemotePath(e.target.value)}
                  />
                </label>
              )}
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy || (createMode === "website" && websites.length === 0)}>
                {busy && <Loader2 className="h-4 w-4 animate-spin" />}
                {busy
                  ? "Creating Backup..."
                  : createStorageId
                    ? `Create ${kindLabel(createMode)} & Upload`
                    : `Create ${kindLabel(createMode)} Backup`}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* INSPECT ARCHIVE DIALOG */}
      <Dialog open={inspectData !== undefined} onOpenChange={(o) => !o && setInspectData(undefined)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle className="break-all">{inspectData?.filename}</DialogTitle>
            <DialogDescription>
              {inspectData
                ? `${kindLabel(inspectData.backup_kind)} · ${inspectData.size} · ${inspectData.total_entries} item(s)`
                : ""}
            </DialogDescription>
          </DialogHeader>
          {inspectData?.manifest && (
            <div className="space-y-1">
              <p className="text-xs font-semibold text-muted-foreground">Backup Manifest</p>
              <pre className="max-h-48 overflow-auto rounded-lg border border-border bg-secondary p-3 font-mono text-xs">
                {JSON.stringify(inspectData.manifest, null, 2)}
              </pre>
            </div>
          )}
          {inspectData && inspectData.sample_entries.length > 0 && (
            <div className="space-y-1">
              <p className="text-xs font-semibold text-muted-foreground">
                Archive Contents (showing {inspectData.sample_entries.length} of {inspectData.total_entries})
              </p>
              <pre className="max-h-48 overflow-auto rounded-lg border border-border bg-secondary p-3 font-mono text-xs">
                {inspectData.sample_entries.join("\n")}
              </pre>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* UNIVERSAL RESTORE DIALOG */}
      <Dialog open={restoreTarget !== undefined} onOpenChange={(o) => !o && setRestoreTarget(undefined)}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Restore {restoreTarget ? kindLabel(restoreTarget.backup_kind) : ""} Backup?</DialogTitle>
            <DialogDescription className="break-all">
              {restoreTarget?.filename} ({restoreTarget?.size}) — target: {restoreTarget?.target}
            </DialogDescription>
          </DialogHeader>

          {restoreInspect && (
            <div className="rounded-lg border border-border bg-secondary/40 p-3 text-xs text-muted-foreground">
              Archive verified: <span className="font-semibold text-foreground">{restoreInspect.total_entries}</span> file(s)
              {restoreTarget?.backup_kind === "full" && (
                <span> · An automatic pre-restore safety snapshot of your current CrossPanel DB will be saved first.</span>
              )}
            </div>
          )}

          {restoreTarget && ["full", "website", "service", "directory"].includes(restoreTarget.backup_kind) && (
            <label className="block space-y-1.5 text-sm">
              <span>Custom restore destination path (optional — leave blank to restore to original location)</span>
              <input
                className={`${inputCls} font-mono`}
                placeholder="Default: original backed-up path"
                value={restorePath}
                onChange={(e) => setRestorePath(e.target.value)}
              />
            </label>
          )}

          {restoreTarget?.backup_kind === "service" && (
            <label className="flex items-center justify-between rounded-lg border border-border bg-secondary/30 px-3 py-2.5 text-sm">
              <span>Restart &ldquo;{restoreTarget.target}&rdquo; service after restoring configs</span>
              <Switch checked={restartService} onCheckedChange={setRestartService} />
            </label>
          )}

          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            I confirm restoring this snapshot over existing data
          </label>

          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRestoreTarget(undefined)}>
              Cancel
            </Button>
            <Button disabled={!confirmed || busy} onClick={() => void handleRestore()}>
              {busy && <Loader2 className="h-4 w-4 animate-spin" />}
              {busy ? "Restoring..." : "Restore Now"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* UPLOAD EXISTING SNAPSHOT TO CLOUD */}
      <Dialog open={uploadTarget !== undefined} onOpenChange={(o) => !o && setUploadTarget(undefined)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Upload Snapshot to Cloud Storage</DialogTitle>
            <DialogDescription className="break-all">
              Push {uploadTarget?.filename} to FTP/SFTP, S3/R2, Google Drive, OneDrive, or Nextcloud.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={handleUploadSnapshotToCloud}>
            <label className="block space-y-2 text-sm">
              <span>Storage Destination</span>
              <select
                required
                className={inputCls}
                value={uploadStorageId}
                onChange={(e) => setUploadStorageId(e.target.value)}
              >
                {destinations.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({PROVIDER_LABELS[d.provider] || d.provider})
                  </option>
                ))}
              </select>
            </label>
            <label className="block space-y-2 text-sm">
              <span>Remote subfolder (optional)</span>
              <input
                className={`${inputCls} font-mono`}
                placeholder="manual-uploads"
                value={uploadRemotePath}
                onChange={(e) => setUploadRemotePath(e.target.value)}
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setUploadTarget(undefined)}>
                Cancel
              </Button>
              <Button type="submit" disabled={uploadingCloud}>
                {uploadingCloud ? <Loader2 className="h-4 w-4 animate-spin" /> : <CloudUpload className="h-4 w-4" />}
                Upload Now
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* DELETE SNAPSHOT CONFIRMATION */}
      <Dialog open={deleteTarget !== undefined} onOpenChange={(o) => !o && setDeleteTarget(undefined)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete Backup Snapshot?</DialogTitle>
            <DialogDescription className="break-all">
              Permanently remove local file &ldquo;{deleteTarget?.filename}&rdquo;? (Cloud copies will not be deleted.)
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setDeleteTarget(undefined)}>
              Cancel
            </Button>
            <Button variant="destructive" disabled={busy} onClick={() => void handleDeleteBackup()}>
              Delete Snapshot
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
