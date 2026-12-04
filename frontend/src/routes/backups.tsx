import { createFileRoute, Link } from "@tanstack/react-router";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Archive,
  Clock,
  Cloud,
  CloudDownload,
  CloudUpload,
  Download,
  ExternalLink,
  HardDrive,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
} from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Panel, Pill, inputCls } from "@/components/cp/ui";
import { SkillIcon } from "@/components/cp/SkillIcon";
import { meta } from "@/components/cp/meta";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cloudApi, type CloudConnectionItem, type CloudStorageFileItem } from "@/api/cloud.api";
import { databaseApi, type DatabaseBackupRecord } from "@/api/database.api";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";

export const Route = createFileRoute("/backups")({
  head: () =>
    meta(
      "Backup & Restore",
      "Manage CrossPanel local & cloud backup snapshots across FTP/SFTP, S3/R2, Google Drive, OneDrive, and Nextcloud.",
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

function Page() {
  const [tab, setTab] = useState("local");
  const [backups, setBackups] = useState<DatabaseBackupRecord[]>([]);
  const [databases, setDatabases] = useState<string[]>([]);
  const [destinations, setDestinations] = useState<CloudConnectionItem[]>([]);
  const [loading, setLoading] = useState(false);

  // Create Backup dialog
  const [open, setOpen] = useState(false);
  const [dbName, setDbName] = useState("");
  const [createStorageId, setCreateStorageId] = useState<string>("");
  const [createRemotePath, setCreateRemotePath] = useState("");

  // Upload existing snapshot dialog
  const [uploadTarget, setUploadTarget] = useState<DatabaseBackupRecord | undefined>();
  const [uploadStorageId, setUploadStorageId] = useState<string>("");
  const [uploadRemotePath, setUploadRemotePath] = useState("");
  const [uploading, setUploading] = useState(false);

  // Restore dialog
  const [selected, setSelected] = useState<DatabaseBackupRecord | undefined>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);

  // Remote Cloud Browser
  const [browseStorageId, setBrowseStorageId] = useState<string>("");
  const [remoteFiles, setRemoteFiles] = useState<CloudStorageFileItem[]>([]);
  const [loadingRemote, setLoadingRemote] = useState(false);
  const [pullingId, setPullingId] = useState<string | null>(null);

  const loadBackups = useCallback(async () => {
    if (import.meta.env.MODE === "test") return;
    setLoading(true);
    try {
      const [bks, dbs, dests] = await Promise.allSettled([
        databaseApi.getBackups(),
        databaseApi.list(),
        cloudApi.listStorageDestinations(),
      ]);
      if (bks.status === "fulfilled" && Array.isArray(bks.value)) {
        setBackups(bks.value);
      }
      if (dbs.status === "fulfilled" && Array.isArray(dbs.value)) {
        const names = dbs.value.map((d) => d.name);
        setDatabases(names);
        if (names.length > 0 && !dbName) setDbName(names[0]!);
      }
      if (dests.status === "fulfilled" && Array.isArray(dests.value)) {
        setDestinations(dests.value);
        if (dests.value.length > 0) {
          const firstId = String(dests.value[0]!.id);
          setBrowseStorageId((prev) => prev || firstId);
          setUploadStorageId((prev) => prev || firstId);
        }
      }
    } catch {
      // Keep current state
    } finally {
      setLoading(false);
    }
  }, [dbName]);

  useEffect(() => {
    void loadBackups();
  }, [loadBackups]);

  useCrossPanelSync((sig) => {
    if (!sig || sig.entity === "cloud" || sig.entity === "cron" || sig.entity === "database" || sig.entity === "focus") {
      void loadBackups();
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

  async function create(event: FormEvent) {
    event.preventDefault();
    if (!dbName.trim()) {
      toast.error("Please select or enter a database name");
      return;
    }
    setBusy(true);
    try {
      const storageIdNum = createStorageId ? Number(createStorageId) : undefined;
      const res = await databaseApi.backup(dbName.trim(), {
        ...(storageIdNum ? { storage_connection_id: storageIdNum } : {}),
        ...(createRemotePath.trim() ? { remote_path: createRemotePath.trim() } : {}),
      });
      if (res.cloud_upload && !res.cloud_upload.success) {
        toast.warning(res.message || `Local snapshot created, but cloud upload failed: ${res.cloud_upload.message}`);
      } else {
        toast.success(res.message || `Backup created for ${dbName}`);
      }
      setOpen(false);
      setCreateRemotePath("");
      broadcastSync("database", "backup");
      await loadBackups();
    } catch (err: any) {
      toast.error(err?.message || "Failed to create backup");
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadSnapshot(event: FormEvent) {
    event.preventDefault();
    if (!uploadTarget || !uploadStorageId) {
      toast.error("Select a connected cloud storage destination");
      return;
    }
    setUploading(true);
    try {
      const res = await cloudApi.uploadBackupToStorage(Number(uploadStorageId), {
        filename: uploadTarget.filename,
        remote_subpath: uploadRemotePath.trim(),
      });
      toast.success(res.message || `Uploaded ${uploadTarget.filename} to cloud storage`);
      setUploadTarget(undefined);
      setUploadRemotePath("");
      await loadBackups();
    } catch (err: any) {
      toast.error(err?.message || "Cloud upload failed");
    } finally {
      setUploading(false);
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
      await loadBackups();
      setTab("local");
    } catch (err: any) {
      toast.error(err?.message || "Failed to pull remote backup");
    } finally {
      setPullingId(null);
    }
  }

  async function restore() {
    if (!selected) return;
    setBusy(true);
    try {
      const res = await databaseApi.restoreBackup(selected.filename);
      toast.success(res.message || `Restored ${selected.filename}`);
      setSelected(undefined);
    } catch (err: any) {
      toast.error(err?.message || "Failed to restore backup");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Backup & Restore"
        desc="Local snapshots & off-site cloud backups (FTP/SFTP · S3/R2 · Google Drive · OneDrive · Nextcloud)"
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
            <Button variant="outline" size="sm" onClick={() => void loadBackups()} disabled={loading}>
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </Button>
            <Button onClick={() => setOpen(true)}>
              <Plus className="h-4 w-4" />
              Create Backup
            </Button>
          </div>
        }
      />

      {/* Connected Storage Destinations Strip */}
      <div className="glass rounded-2xl border border-border p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cloud className="h-4 w-4 text-cyan" />
            <span className="text-sm font-semibold">Backup Storage Destinations</span>
            <span className="text-xs text-muted-foreground">
              (Local Server + {destinations.length} connected remote storage)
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
          {destinations.length === 0 && (
            <span className="self-center text-xs text-muted-foreground">
              No cloud backup storage connected yet — add FTP, S3/R2, Google Drive, OneDrive, or Nextcloud in{" "}
              <Link to="/cloud" className="text-cyan underline">
                /cloud
              </Link>
              .
            </span>
          )}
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

        <TabsContent value="local" className="space-y-3">
          {backups.map((b) => (
            <article key={b.id || b.filename} className="min-w-0 rounded-xl border border-border bg-card p-5">
              <div className="flex flex-wrap items-start gap-3">
                <Archive className="h-5 w-5 shrink-0 text-cyan" />
                <div className="min-w-0 flex-1">
                  <h2 className="break-words font-semibold">{b.name || b.filename}</h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {b.time}
                    {b.notes ? ` · ${b.notes}` : ""}
                  </p>
                </div>
                <Pill tone="primary">{b.engine || "Database"}</Pill>
              </div>
              <p className="my-3 text-sm text-muted-foreground">{b.size}</p>
              <div className="flex flex-wrap gap-2 border-t border-border pt-3">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSelected(b);
                    setConfirmed(false);
                  }}
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  Restore
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    databaseApi.downloadBackup(b.filename).catch((e) => toast.error(e?.message || "Download failed"))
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
              </div>
            </article>
          ))}

          {backups.length === 0 && (
            <p className="py-12 text-center text-muted-foreground">
              {loading ? "Loading backup snapshots..." : "No backup snapshots found."}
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

      {/* Create Backup Dialog */}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create Backup</DialogTitle>
            <DialogDescription>
              Create a real snapshot of a managed database locally and optionally upload it to cloud storage.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={create}>
            <label className="block space-y-2 text-sm">
              <span>Database name</span>
              {databases.length > 0 ? (
                <select className={inputCls} value={dbName} onChange={(e) => setDbName(e.target.value)}>
                  {databases.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  required
                  className={inputCls}
                  placeholder="Enter database name (e.g. crosspanel)"
                  value={dbName}
                  onChange={(e) => setDbName(e.target.value)}
                />
              )}
            </label>

            <label className="block space-y-2 text-sm">
              <span>Cloud Backup Storage (optional)</span>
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
              <label className="block space-y-2 text-sm">
                <span>Remote subfolder (optional)</span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="db-backups"
                  value={createRemotePath}
                  onChange={(e) => setCreateRemotePath(e.target.value)}
                />
              </label>
            )}

            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? "Creating..." : createStorageId ? "Create & Upload" : "Create Backup"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Upload Existing Snapshot to Cloud Dialog */}
      <Dialog open={uploadTarget !== undefined} onOpenChange={(o) => !o && setUploadTarget(undefined)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Upload Snapshot to Cloud Storage</DialogTitle>
            <DialogDescription className="break-all">
              Push {uploadTarget?.filename} to FTP/SFTP, S3/R2, Google Drive, OneDrive, or Nextcloud.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={handleUploadSnapshot}>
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
              <Button type="submit" disabled={uploading}>
                {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <CloudUpload className="h-4 w-4" />}
                Upload Now
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Restore Dialog */}
      <Dialog open={selected !== undefined} onOpenChange={(value) => !value && setSelected(undefined)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Restore Backup?</DialogTitle>
            <DialogDescription>
              {selected?.filename} — this will restore data into {selected?.database_name || selected?.name}.
            </DialogDescription>
          </DialogHeader>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            Confirm restore operation
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setSelected(undefined)}>
              Cancel
            </Button>
            <Button disabled={!confirmed || busy} onClick={restore}>
              {busy ? "Restoring..." : "Restore Backup"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
