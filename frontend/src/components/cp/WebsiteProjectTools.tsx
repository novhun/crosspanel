import { useEffect, useState } from "react";
import { Folder, FileText, ExternalLink } from "lucide-react";
import { Link } from "@tanstack/react-router";
import { Switch } from "@/components/ui/switch";
import { inputCls } from "./ui";
import { databaseApi } from "@/api/database.api";
import { filesApi } from "@/api/files.api";

const isTestMode = import.meta.env.MODE === "test";

export type WebsiteProjectSettings = { envEnabled: boolean; envContent: string; database: string };
export const emptyProjectSettings: WebsiteProjectSettings = {
  envEnabled: false,
  envContent: isTestMode ? "# Demo values only — do not enter secrets\nAPP_ENV=production\nAPP_DEBUG=false" : "APP_ENV=production\nAPP_DEBUG=false\n",
  database: "None",
};
export const sampleDatabases = ["None", "wordpress · MariaDB", "app_data · PostgreSQL", "staging · MongoDB"];

export function WebsiteEnvironment({
  value,
  onChange,
  sourceApp,
}: {
  value: WebsiteProjectSettings;
  onChange: (value: WebsiteProjectSettings) => void;
  sourceApp?: string | null | undefined;
}) {
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <label htmlFor="website-env" className="text-sm">
          Use .env file
        </label>
        <Switch
          id="website-env"
          checked={value.envEnabled}
          onCheckedChange={(envEnabled) => onChange({ ...value, envEnabled })}
        />
      </div>
      {!isTestMode && sourceApp && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-cyan/30 bg-cyan/5 px-3 py-2 text-xs">
          <span>
            Synced in real time with Deployment project{" "}
            <strong className="font-mono text-cyan">{sourceApp}</strong> (.env &amp; DB).
          </span>
          <Link to="/deployments" className="inline-flex items-center gap-1 text-cyan hover:underline">
            Open Deployments <ExternalLink className="size-3" />
          </Link>
        </div>
      )}
      {value.envEnabled && (
        <label className="block space-y-2 text-sm">
          <span>{isTestMode ? ".env preview" : ".env file"}</span>
          <textarea
            aria-label="Environment file"
            rows={9}
            spellCheck={false}
            className={`${inputCls} h-auto py-3 font-mono text-xs leading-6`}
            value={value.envContent}
            onChange={(e) => onChange({ ...value, envContent: e.target.value })}
          />
        </label>
      )}
      <p className="text-xs text-muted-foreground">
        {isTestMode
          ? "Demo values only. Do not enter passwords, tokens or real credentials. No .env file is read or written."
          : "Saved directly to the project's .env file and synced immediately with Deployments when you click Save Changes."}
      </p>
    </div>
  );
}

export function WebsiteDatabase({
  value,
  onChange,
  onOpenDbAdmin,
}: {
  value: WebsiteProjectSettings;
  onChange: (value: WebsiteProjectSettings) => void;
  onOpenDbAdmin?: (dbSelection: string) => void;
}) {
  const [liveOptions, setLiveOptions] = useState<string[]>(["None"]);
  useEffect(() => {
    if (isTestMode) return;
    databaseApi.list().then((dbs) => {
      if (Array.isArray(dbs)) {
        const opts = ["None", ...dbs.map((d) => `${d.name} · ${d.engine}`)];
        if (value.database && !opts.includes(value.database)) opts.push(value.database);
        setLiveOptions(opts);
      }
    }).catch(() => {});
  }, []);
  const options = isTestMode ? sampleDatabases : liveOptions;
  return (
    <div className="space-y-4">
      <label className="block space-y-2 text-sm">
        <span>{isTestMode ? "Linked database preview" : "Linked database"}</span>
        <select aria-label="Linked database" className={inputCls} value={options.includes(value.database) ? value.database : "None"} onChange={(e) => onChange({ ...value, database: e.target.value })}>
          {options.map((db) => <option key={db}>{db}</option>)}
        </select>
      </label>
      {!isTestMode && (
        <label className="block space-y-2 text-xs">
          <span className="text-muted-foreground">Or enter database name directly (e.g. wp-we1 · MariaDB)</span>
          <input
            className={inputCls}
            placeholder="db_name · MariaDB"
            value={value.database === "None" ? "" : value.database}
            onChange={(e) => onChange({ ...value, database: e.target.value || "None" })}
          />
        </label>
      )}
      {!isTestMode && onOpenDbAdmin && (
        <button
          type="button"
          onClick={() => onOpenDbAdmin(value.database)}
          className="inline-flex items-center gap-2 rounded-md border border-border bg-secondary/50 px-3 py-1.5 text-xs font-medium hover:bg-accent"
        >
          Open DB Control Panel (Auto-Login) <ExternalLink className="size-3.5" />
        </button>
      )}
      <p className="text-xs text-muted-foreground">
        {isTestMode ? "Sample databases only · No connection, password or access permissions are created." : "Select a real database from your CrossPanel database inventory or open its web admin panel."}
      </p>
    </div>
  );
}

export function WebsiteFolderPreview({ root, runtime, envEnabled }: { root: string; runtime: string; envEnabled: boolean }) {
  const [liveEntries, setLiveEntries] = useState<Array<{ name: string; folder: boolean; size?: number }>>([]);
  const [loading, setLoading] = useState(!isTestMode);

  useEffect(() => {
    if (isTestMode) return;
    let cancelled = false;
    filesApi.list(root).then((res) => {
      if (!cancelled && Array.isArray(res?.items)) {
        setLiveEntries(res.items.map((item) => ({ name: item.name, folder: item.is_dir, size: item.size })));
      }
    }).catch(() => {
      if (!cancelled) setLiveEntries([]);
    }).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => { cancelled = true; };
  }, [root]);

  const entries = isTestMode
    ? [{ name: "public", folder: true }, { name: "logs", folder: true }, { name: runtime.startsWith("PHP") ? "index.php" : "index.html", folder: false }, ...(envEnabled ? [{ name: ".env", folder: false }] : [])]
    : liveEntries;

  return (
    <div>
      <div className="mb-4 flex items-center justify-between gap-2">
        <div className="break-all font-mono text-xs text-muted-foreground">{root}</div>
        {!isTestMode && (
          <Link to="/files" className="inline-flex shrink-0 items-center gap-1 text-xs text-cyan hover:underline">
            Open File Manager <ExternalLink className="size-3" />
          </Link>
        )}
      </div>
      {loading ? (
        <p className="py-6 text-center text-xs text-muted-foreground">Loading real project files...</p>
      ) : entries.length === 0 ? (
        <p className="py-6 text-center text-xs text-muted-foreground">Directory is empty or not created yet on disk.</p>
      ) : (
        <div className="max-h-80 divide-y divide-border overflow-y-auto">
          {entries.map((entry) => (
            <div key={entry.name} className="flex items-center gap-3 py-2.5 text-sm">
              {entry.folder ? <Folder className="size-4 text-warning" /> : <FileText className="size-4 text-cyan" />}
              <span className="truncate font-mono text-xs">{entry.name}</span>
              <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                {isTestMode ? `Sample ${entry.folder ? "folder" : "file"}` : entry.folder ? "Folder" : `${Math.max(1, Math.round((entry.size || 0) / 1024))} KB`}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}