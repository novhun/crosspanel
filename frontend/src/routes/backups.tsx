import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState, type FormEvent } from "react";
import { Archive, Download, Plus, RefreshCw, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Pill, inputCls } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { databaseApi, type DatabaseBackupRecord } from "@/api/database.api";

export const Route = createFileRoute("/backups")({
  head: () => meta("Backup & Restore", "Manage CrossPanel backup snapshots and restore operations."),
  component: Page,
});

function Page() {
  const [backups, setBackups] = useState<DatabaseBackupRecord[]>([]);
  const [databases, setDatabases] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [dbName, setDbName] = useState("");
  const [selected, setSelected] = useState<DatabaseBackupRecord | undefined>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);

  const loadBackups = async () => {
    if (import.meta.env.MODE === "test") return;
    setLoading(true);
    try {
      const [bks, dbs] = await Promise.allSettled([
        databaseApi.getBackups(),
        databaseApi.list(),
      ]);
      if (bks.status === "fulfilled" && Array.isArray(bks.value)) {
        setBackups(bks.value);
      }
      if (dbs.status === "fulfilled" && Array.isArray(dbs.value)) {
        const names = dbs.value.map((d) => d.name);
        setDatabases(names);
        if (names.length > 0 && !dbName) setDbName(names[0]!);
      }
    } catch {
      // Keep empty
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadBackups();
  }, []);

  async function create(event: FormEvent) {
    event.preventDefault();
    if (!dbName.trim()) {
      toast.error("Please select or enter a database name");
      return;
    }
    setBusy(true);
    try {
      const res = await databaseApi.backup(dbName.trim());
      toast.success(res.message || `Backup created for ${dbName}`);
      setOpen(false);
      await loadBackups();
    } catch (err: any) {
      toast.error(err?.message || "Failed to create backup");
    } finally {
      setBusy(false);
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
    <>
      <PageHeader
        title="Backup & Restore"
        desc="Snapshots & recovery"
        action={
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={loadBackups} disabled={loading}>
              <RefreshCw className={loading ? "animate-spin" : ""} />
              Refresh
            </Button>
            <Button onClick={() => setOpen(true)}>
              <Plus />
              Create Backup
            </Button>
          </div>
        }
      />
      <div className="mb-6 flex flex-wrap gap-5 border-y border-border py-4 text-sm">
        <span><strong className="text-cyan">{backups.length}</strong> Snapshots</span>
        <span>Storage: Local server</span>
      </div>
      <div className="space-y-3">
        {backups.map((b) => (
          <article key={b.id || b.filename} className="min-w-0 rounded-lg border border-border bg-card p-5">
            <div className="flex flex-wrap items-start gap-3">
              <Archive className="h-5 w-5 shrink-0 text-cyan" />
              <div className="min-w-0 flex-1">
                <h2 className="break-words font-semibold">{b.name || b.filename}</h2>
                <p className="mt-1 text-xs text-muted-foreground">{b.time}</p>
              </div>
              <Pill tone="primary">{b.engine || "Database"}</Pill>
            </div>
            <p className="my-4 text-sm text-muted-foreground">{b.size}</p>
            <div className="flex gap-2 border-t border-border pt-3">
              <Button variant="outline" size="sm" onClick={() => { setSelected(b); setConfirmed(false); }}>
                <RotateCcw />
                Restore
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => databaseApi.downloadBackup(b.filename).catch((e) => toast.error(e?.message || "Download failed"))}
              >
                <Download />
                Download
              </Button>
            </div>
          </article>
        ))}
      </div>
      {backups.length === 0 && (
        <p className="py-12 text-center text-muted-foreground">
          {loading ? "Loading backup snapshots..." : "No backup snapshots found."}
        </p>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create Backup</DialogTitle>
            <DialogDescription>Create a real snapshot of a managed database.</DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={create}>
            <label className="block space-y-2 text-sm">
              <span>Database name</span>
              {databases.length > 0 ? (
                <select className={inputCls} value={dbName} onChange={(e) => setDbName(e.target.value)}>
                  {databases.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              ) : (
                <input
                  required
                  className={inputCls}
                  placeholder="Enter database name"
                  value={dbName}
                  onChange={(e) => setDbName(e.target.value)}
                />
              )}
            </label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={busy}>{busy ? "Creating..." : "Create Backup"}</Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
      <Dialog open={selected !== undefined} onOpenChange={(value) => { if (!value) setSelected(undefined); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Restore Backup?</DialogTitle>
            <DialogDescription>{selected?.filename} — this will restore data into {selected?.database_name || selected?.name}.</DialogDescription>
          </DialogHeader>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            Confirm restore operation
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setSelected(undefined)}>Cancel</Button>
            <Button disabled={!confirmed || busy} onClick={restore}>
              {busy ? "Restoring..." : "Restore Backup"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
