import { useState, useEffect } from "react";
import {
  Archive,
  Box,
  Cable,
  Clock3,
  Copy,
  Cpu,
  Database,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  Globe,
  KeyRound,
  LayoutGrid,
  Link2,
  List,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  RotateCw,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Square,
  SquareTerminal,
  Table2,
  Terminal,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AppVersionActions } from "./AppVersionActions";
import { XTermTerminal } from "./XTermTerminal";
import { confirmAction } from "./ConfirmActionDialog";
import { DemoEditor, type DemoRow } from "./DemoEditor";
import { PageHeader, Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { databaseEngineDefaults, databaseRows, validateDatabaseEngine, validateDatabaseRecord, type DatabaseEngine } from "./database-data";
import { serviceApi } from "@/api/service.api";
import {
  databaseApi,
  type DatabaseAdminTool,
  type EngineActionResponse,
  type LiveDatabaseEngine,
  type ManagedDatabaseRecord,
} from "@/api/database.api";
import { subAccountsApi } from "@/api/subAccounts.api";

type Snapshot = { id: number; name: string; database_name?: string | undefined; engine: string; time: string; size: string };
const isTestMode = import.meta.env.MODE === "test";
const sampleSizes: Record<string, number> = { wp_production: 248, api_core: 86, analytics: 412, shop_db: 124 };
const sampleCounts: Record<string, number> = { wp_production: 12, api_core: 24, analytics: 8, shop_db: 32 };
const preview = (message: string) => toast(message, { description: "Demo only — no database connection or server change." });

function engineSkillKey(name: string): string {
  const low = (name || "").toLowerCase();
  if (low.includes("postgres")) return "postgresql";
  if (low.includes("mongo")) return "mongodb";
  if (low.includes("redis")) return "redis";
  if (low.includes("sqlite")) return "sqlite";
  return "mariadb";
}

function maskConnStr(conn: string, pw?: string): string {
  if (!pw) return conn;
  const enc = encodeURIComponent(pw);
  return conn.replace(`:${enc}@`, ":••••••••@").replace(`:${pw}@`, ":••••••••@");
}

function openAutoLoginResult(
  res: { launch_method?: "get" | "post"; url: string; sso_token?: string },
  popup: Window | null
) {
  if (res.launch_method === "post" && res.sso_token) {
    // Submit sealed AES-256-GCM token via POST form body (never in URL/history) using DOM APIs
    if (popup && !popup.closed) {
      try {
        const doc = popup.document;
        doc.open();
        doc.write(
          '<!doctype html><html><head><meta charset="utf-8"><title>Connecting to CrossData SSO…</title></head>' +
            '<body style="background:#0b1120;color:#e2e8f0;font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0">' +
            '<p style="font-size:14px">Authenticating database session via CrossData SSO…</p></body></html>'
        );
        doc.close();
        const form = doc.createElement("form");
        form.method = "POST";
        form.action = res.url;
        const input = doc.createElement("input");
        input.type = "hidden";
        input.name = "token";
        input.value = res.sso_token;
        form.appendChild(input);
        doc.body.appendChild(form);
        form.submit();
        return;
      } catch {
        // Fall through to body hidden form if popup document is inaccessible
      }
    }
    const form = document.createElement("form");
    form.method = "POST";
    form.action = res.url;
    form.target = "_blank";
    form.style.display = "none";
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = "token";
    input.value = res.sso_token;
    form.appendChild(input);
    document.body.appendChild(form);
    form.submit();
    form.remove();
    return;
  }

  if (popup && !popup.closed) {
    popup.location.href = res.url;
  } else {
    window.open(res.url, "_blank");
  }
}

export function DatabasesWorkspace() {
  const [engines, setEngines] = useState<DatabaseEngine[]>(isTestMode ? databaseEngineDefaults : []);
  const [liveMeta, setLiveMeta] = useState<Record<string, LiveDatabaseEngine>>({});
  const [tools, setTools] = useState<DatabaseAdminTool[]>([]);
  const [toolModes, setToolModes] = useState<Record<string, "native" | "docker">>({});
  const [liveDbs, setLiveDbs] = useState<ManagedDatabaseRecord[]>([]);
  const [dbUsers, setDbUsers] = useState<Array<{ username: string; host: string; engine: string }>>([]);
  const [authWarnings, setAuthWarnings] = useState<Array<{ engine: string; port: number; message: string }>>([]);
  const [rows, setRows] = useState<DemoRow[]>(isTestMode ? databaseRows : []);
  const [tab, setTab] = useState("configuration");
  const [searchDb, setSearchDb] = useState("");
  const [engineFilter, setEngineFilter] = useState("All");
  const [dbViewMode, setDbViewMode] = useState<"card" | "list">(() => {
    if (typeof window === "undefined" || typeof localStorage === "undefined" || typeof localStorage.getItem !== "function") {
      return "card";
    }
    try {
      return localStorage.getItem("cp_databases_view_mode") === "list" ? "list" : "card";
    } catch {
      return "card";
    }
  });
  const [dbSortBy, setDbSortBy] = useState<"name" | "size" | "tables" | "engine">("name");
  const [draft, setDraft] = useState<DatabaseEngine>();
  const [draftConfigPath, setDraftConfigPath] = useState("");
  const [draftOriginalConfig, setDraftOriginalConfig] = useState("");
  const [error, setError] = useState("");
  const [details, setDetails] = useState<DemoRow>();
  const [liveDetails, setLiveDetails] = useState<ManagedDatabaseRecord | null>(null);
  const [revealedDbs, setRevealedDbs] = useState<Record<string, boolean>>({});
  const [deleteTarget, setDeleteTarget] = useState<ManagedDatabaseRecord | null>(null);
  const [snapshots, setSnapshots] = useState<Snapshot[]>(
    isTestMode
      ? [
          { id: 1, name: "wp_production", engine: "MariaDB", time: "Sample · Today 01:30", size: "248 MB" },
          { id: 2, name: "api_core", engine: "PostgreSQL", time: "Sample · Yesterday 01:30", size: "86 MB" }
        ]
      : []
  );
  const [restore, setRestore] = useState<Snapshot>();
  const [confirmed, setConfirmed] = useState(false);
  const [isLive, setIsLive] = useState(false);
  const [isTesting, setIsTesting] = useState(false);
  const [isBackingUp, setIsBackingUp] = useState(false);
  const [isRestoring, setIsRestoring] = useState(false);
  const [busyEngine, setBusyEngine] = useState<string | null>(null);
  const [busyTool, setBusyTool] = useState<string | null>(null);
  const [pkgTerminal, setPkgTerminal] = useState<{ title: string; command: string }>();

  // Real DB Login & Query Console State
  const [loginModalOpen, setLoginModalOpen] = useState(false);
  const [loginForm, setLoginForm] = useState({
    engine: "MariaDB",
    host: "127.0.0.1",
    port: "3306",
    username: "root",
    password: "",
    database: "",
  });
  const [sessionConnected, setSessionConnected] = useState(false);
  const [sessionDatabases, setSessionDatabases] = useState<string[]>([]);
  const [sessionTables, setSessionTables] = useState<string[]>([]);
  const [selectedTable, setSelectedTable] = useState("");
  const [isLoadingTables, setIsLoadingTables] = useState(false);
  const [sessionVersion, setSessionVersion] = useState("");
  const [sqlText, setSqlText] = useState("SHOW TABLES;");
  const [sqlResult, setSqlResult] = useState<{ columns: string[]; rows: string[][]; message: string } | null>(null);
  const [isRunningSql, setIsRunningSql] = useState(false);

  // Create Database + User + Password Modal
  const [createDbOpen, setCreateDbOpen] = useState(false);
  const [createDbForm, setCreateDbForm] = useState({
    name: "",
    engine: "MariaDB",
    user: "",
    password: "",
    adminPassword: "",
  });
  const [isCreatingDb, setIsCreatingDb] = useState(false);

  // Create DB User Modal
  const [createUserOpen, setCreateUserOpen] = useState(false);
  const [createUserForm, setCreateUserForm] = useState({
    engine: "MariaDB",
    username: "",
    password: "",
    grantDatabase: "",
  });
  const [isCreatingUser, setIsCreatingUser] = useState(false);

  // Change DB User Password Modal
  const [changePwTarget, setChangePwTarget] = useState<{ engine: string; username: string; dbName?: string | undefined } | null>(null);
  const [changePwForm, setChangePwForm] = useState({ newPassword: "" });
  const [isUpdatingPw, setIsUpdatingPw] = useState(false);

  const [subDbQuota, setSubDbQuota] = useState<{ used: number; limit: number; enabled: boolean } | null>(null);

  // CrossData (cross-db) SSO Configuration Modal
  const [ssoModalOpen, setSsoModalOpen] = useState(false);
  const [ssoLoading, setSsoLoading] = useState(false);
  const [ssoSaving, setSsoSaving] = useState(false);
  const [ssoSecretVisible, setSsoSecretVisible] = useState(false);
  const [ssoForm, setSsoForm] = useState({
    external_url: "",
    sso_secret: "",
    allowed_hosts: "",
    app_name: "CrossData",
    return_url: "",
    port: "4000",
  });

  const isSubAccountUser = (() => {
    if (import.meta.env.MODE === "test" || typeof window === "undefined") return false;
    try {
      const raw = localStorage.getItem("cp_user");
      const u = raw ? JSON.parse(raw) : null;
      return String(u?.role || "").toLowerCase() === "subaccount";
    } catch {
      return false;
    }
  })();

  const loadLiveDatabaseData = async () => {
    try {
      const [enginesRes, listRes, backupsRes, toolsRes, invRes, meRes] = await Promise.allSettled([
        databaseApi.getEngines(),
        databaseApi.list(),
        databaseApi.getBackups(),
        databaseApi.getTools(),
        isSubAccountUser ? Promise.resolve(null) : databaseApi.getLiveInventory(),
        isSubAccountUser ? subAccountsApi.me() : Promise.resolve(null),
      ]);
      if (isSubAccountUser && meRes.status === "fulfilled" && meRes.value?.account) {
        const dbListCount = listRes.status === "fulfilled" && Array.isArray(listRes.value) ? listRes.value.length : liveDbs.length;
        setSubDbQuota({
          used: dbListCount,
          limit: meRes.value.account.databases ?? 2,
          enabled: Boolean(meRes.value.account.enabled),
        });
      }

      if (enginesRes.status === "fulfilled" && Array.isArray(enginesRes.value)) {
        setIsLive(true);
        const liveEngines = enginesRes.value;
        const metaMap: Record<string, LiveDatabaseEngine> = {};
        for (const le of liveEngines) {
          metaMap[le.name.toLowerCase()] = le;
        }
        setLiveMeta(metaMap);

        setEngines(() =>
          liveEngines.map((le) => ({
            name: le.name,
            versions: le.available_versions && le.available_versions.length > 0
              ? le.available_versions
              : [le.version || "latest"],
            version: le.version || "",
            installed: le.installed,
            port: String(le.port ?? 0),
            bind: le.bind || "127.0.0.1",
            auto: le.status === "running",
            connections: "100",
            memory: "256",
            description: le.description || le.category,
            config: `# Loading ${le.name} configuration from host...`,
          }))
        );
      }

      if (toolsRes.status === "fulfilled" && Array.isArray(toolsRes.value)) {
        setTools(toolsRes.value);
        setToolModes((prev) => {
          const next = { ...prev };
          for (const t of toolsRes.value) {
            if (!next[t.id]) next[t.id] = t.active_mode;
          }
          return next;
        });
      }

      if (invRes.status === "fulfilled") {
        if (invRes.value?.users) {
          setDbUsers(invRes.value.users);
        }
        setAuthWarnings(invRes.value?.auth_warnings || []);
      }

      if (listRes.status === "fulfilled" && Array.isArray(listRes.value)) {
        setIsLive(true);
        setLiveDbs(listRes.value);
        setRows(
          listRes.value.map((db, idx) => ({
            id: db.id || idx + 1,
            enabled: true,
            values: {
              name: db.name,
              engine: db.engine,
              user: db.user || "root"
            }
          }))
        );
      }

      if (backupsRes.status === "fulfilled" && Array.isArray(backupsRes.value)) {
        setSnapshots(
          backupsRes.value.map((b) => ({
            id: b.id,
            name: b.name,
            database_name: b.database_name,
            engine: b.engine,
            time: b.time || "Recent",
            size: b.size || "0 KB"
          }))
        );
      }
    } catch {
      setIsLive(false);
    }
  };

  useEffect(() => {
    if (!isTestMode) {
      loadLiveDatabaseData();
    }
  }, []);

  function copyText(label: string, text: string) {
    navigator.clipboard?.writeText(text);
    toast.success(`${label} copied to clipboard`);
  }

  function handleEngineResponse(title: string, res: EngineActionResponse, successMsg: string) {
    if (res.requires_terminal && res.command) {
      setPkgTerminal({ title, command: res.command });
      return false;
    }
    if (res.success) {
      toast.success(res.message || successMsg);
      return true;
    }
    toast.error(res.message || `${title} failed`);
    return false;
  }

  async function installEngine(engineName: string, mode: "native" | "docker", version: string) {
    const confirmed = await confirmAction({
      title: `Install ${engineName} (${mode === "docker" ? "Docker" : "Native OS"})?`,
      description: `Confirm installing database engine "${engineName}"${version ? ` version ${version}` : ""} in ${mode === "docker" ? "Docker container" : "Native OS"} mode.`,
      target: `${engineName}${version ? ` ${version}` : ""} (${mode})`,
      category: "Database Installation",
      impact: "The database runtime will be downloaded and configured on this host.",
      tone: "info",
      confirmLabel: `Yes, Install ${engineName}`,
    });
    if (!confirmed) return;
    setBusyEngine(`${engineName}:install`);
    try {
      const res = await databaseApi.installEngine(engineName, mode, version);
      const ok = handleEngineResponse(
        `Install ${engineName} (${mode === "docker" ? "Docker" : "Native OS"})`,
        res,
        `${engineName} installed (${mode})`
      );
      if (ok) await loadLiveDatabaseData();
    } catch (e: any) {
      toast.error(e?.message || `Failed to install ${engineName}`);
    } finally {
      setBusyEngine(null);
    }
  }

  async function uninstallEngine(engineName: string, mode: "native" | "docker") {
    const confirmed = await confirmAction({
      title: `Uninstall Database Engine "${engineName}"?`,
      description: `Confirm uninstalling "${engineName}" (${mode === "docker" ? "Docker container" : "Native OS package"}) from this server.`,
      target: `${engineName} (${mode})`,
      category: "Destructive Database Action",
      impact: "Applications connected to this database engine will immediately lose connectivity. Ensure backups are completed before uninstalling.",
      tone: "danger",
      confirmLabel: "Yes, Uninstall Engine",
    });
    if (!confirmed) return;
    setBusyEngine(`${engineName}:uninstall`);
    try {
      const res = await databaseApi.uninstallEngine(engineName, mode);
      const ok = handleEngineResponse(
        `Uninstall ${engineName} (${mode === "docker" ? "Docker" : "Native OS"})`,
        res,
        `${engineName} uninstalled (${mode})`
      );
      if (ok) await loadLiveDatabaseData();
    } catch (e: any) {
      toast.error(e?.message || `Failed to uninstall ${engineName}`);
    } finally {
      setBusyEngine(null);
    }
  }

  async function controlEngine(engineName: string, action: "start" | "stop" | "restart", mode?: "native" | "docker") {
    const confirmed = await confirmAction({
      title:
        action === "stop"
          ? `Stop Database Engine "${engineName}"?`
          : action === "restart"
          ? `Restart Database Engine "${engineName}"?`
          : `Start Database Engine "${engineName}"?`,
      description: `Confirm executing "${action}" on the ${engineName} database server${mode ? ` (${mode})` : ""}.`,
      target: `${engineName}${mode ? ` (${mode})` : ""}`,
      category: "Database Service Control",
      impact:
        action === "stop"
          ? "All websites, APIs, and active transactions querying this database engine will fail immediately."
          : action === "restart"
          ? "Active database connections and in-flight queries will momentarily drop while the engine restarts."
          : "The database service will boot and begin listening for connections.",
      tone: action === "stop" ? "danger" : action === "restart" ? "warning" : "info",
      confirmLabel: action === "stop" ? "Yes, Stop Engine" : action === "restart" ? "Yes, Restart Engine" : "Yes, Start Engine",
    });
    if (!confirmed) return;
    setBusyEngine(`${engineName}:${action}`);
    try {
      const res = await databaseApi.controlEngine(engineName, action, mode);
      const ok = handleEngineResponse(
        `${action.toUpperCase()} ${engineName}`,
        res,
        `${engineName} ${action} completed`
      );
      if (ok) await loadLiveDatabaseData();
    } catch (e: any) {
      toast.error(e?.message || `Failed to ${action} ${engineName}`);
    } finally {
      setBusyEngine(null);
    }
  }

  async function handleToolInstall(tool: DatabaseAdminTool) {
    const mode = toolModes[tool.id] || tool.active_mode || "native";
    const confirmed = await confirmAction({
      title: `Install ${tool.name} (${mode === "docker" ? "Docker" : "Native"})?`,
      description: `Confirm installing the "${tool.name}" web database management tool on port ${tool.port}.`,
      target: `${tool.name} · :${tool.port} (${mode})`,
      category: "Admin Tool Installation",
      impact: "A web-based database administration interface will be provisioned and bound to this port.",
      tone: "info",
      confirmLabel: `Yes, Install ${tool.name}`,
    });
    if (!confirmed) return;
    setBusyTool(`${tool.id}:install`);
    try {
      const res = await databaseApi.installTool(tool.id, mode, tool.port);
      if (res.success) {
        toast.success(res.message);
        await loadLiveDatabaseData();
      } else {
        toast.error(res.message || `Failed to install ${tool.name}`);
      }
    } catch (e: any) {
      toast.error(e?.message || `Failed to install ${tool.name}`);
    } finally {
      setBusyTool(null);
    }
  }

  async function handleToolUninstall(tool: DatabaseAdminTool) {
    const mode = toolModes[tool.id] || (tool.docker_installed && !tool.native_installed ? "docker" : "native");
    const confirmed = await confirmAction({
      title: `Uninstall ${tool.name}?`,
      description: `Confirm removing "${tool.name}" (${mode}) from this host.`,
      target: `${tool.name} (${mode})`,
      category: "Tool Removal",
      impact: "The web administration tool will be removed. Your underlying databases and data will not be deleted.",
      tone: "danger",
      confirmLabel: "Yes, Uninstall Tool",
    });
    if (!confirmed) return;
    setBusyTool(`${tool.id}:uninstall`);
    try {
      const res = await databaseApi.uninstallTool(tool.id, mode);
      if (res.success) {
        toast.success(res.message);
        await loadLiveDatabaseData();
      } else {
        toast.error(res.message || `Failed to uninstall ${tool.name}`);
      }
    } catch (e: any) {
      toast.error(e?.message || `Failed to uninstall ${tool.name}`);
    } finally {
      setBusyTool(null);
    }
  }

  async function handleToolControl(tool: DatabaseAdminTool, action: "start" | "stop") {
    const mode = toolModes[tool.id] || (tool.docker_installed ? "docker" : "native");
    const confirmed = await confirmAction({
      title: `${action === "stop" ? "Stop" : "Start"} ${tool.name}?`,
      description: `Confirm ${action === "stop" ? "stopping" : "starting"} the "${tool.name}" web administration service on port ${tool.port}.`,
      target: `${tool.name} · :${tool.port}`,
      category: "Admin Tool Control",
      impact:
        action === "stop"
          ? "Active browser sessions connected to this database tool will be disconnected."
          : "This database admin portal will become accessible on its configured port.",
      tone: action === "stop" ? "warning" : "info",
      confirmLabel: action === "stop" ? "Yes, Stop Tool" : "Yes, Start Tool",
    });
    if (!confirmed) return;
    setBusyTool(`${tool.id}:${action}`);
    try {
      const res = await databaseApi.controlTool(tool.id, action, mode, tool.port);
      if (res.success) {
        toast.success(res.message);
        await loadLiveDatabaseData();
      } else {
        toast.error(res.message || `Failed to ${action} ${tool.name}`);
      }
    } catch (e: any) {
      toast.error(e?.message || `Failed to ${action} ${tool.name}`);
    } finally {
      setBusyTool(null);
    }
  }

  async function openCrossDataSsoModal() {
    setSsoModalOpen(true);
    setSsoLoading(true);
    setSsoSecretVisible(false);
    try {
      const cfg = await databaseApi.getCrossDataSsoConfig();
      setSsoForm({
        external_url: cfg.external_url || "",
        sso_secret: cfg.sso_secret || "",
        allowed_hosts: cfg.allowed_hosts || "",
        app_name: cfg.app_name || "CrossData",
        return_url: cfg.return_url || "",
        port: String(cfg.port || 4000),
      });
    } catch (e: any) {
      toast.error((e?.detail as any)?.detail || e?.message || "Failed to load CrossData SSO configuration");
    } finally {
      setSsoLoading(false);
    }
  }

  async function handleSaveCrossDataSso(regenerateSecret = false) {
    setSsoSaving(true);
    try {
      const parsedPort = Number(ssoForm.port);
      const res = await databaseApi.updateCrossDataSsoConfig({
        external_url: ssoForm.external_url.trim(),
        ...(regenerateSecret ? { regenerate_secret: true } : { sso_secret: ssoForm.sso_secret.trim() }),
        allowed_hosts: ssoForm.allowed_hosts.trim(),
        app_name: ssoForm.app_name.trim() || "CrossData",
        return_url: ssoForm.return_url.trim(),
        ...(Number.isFinite(parsedPort) && parsedPort > 0 ? { port: parsedPort } : {}),
      });
      setSsoForm({
        external_url: res.config.external_url || "",
        sso_secret: res.config.sso_secret || "",
        allowed_hosts: res.config.allowed_hosts || "",
        app_name: res.config.app_name || "CrossData",
        return_url: res.config.return_url || "",
        port: String(res.config.port || 4000),
      });
      toast.success(res.message || "CrossData SSO configuration saved");
      await loadLiveDatabaseData();
      if (!regenerateSecret) setSsoModalOpen(false);
    } catch (e: any) {
      toast.error((e?.detail as any)?.detail || e?.message || "Failed to save CrossData SSO settings");
    } finally {
      setSsoSaving(false);
    }
  }

  async function launchDatabaseWebAdmin(
    db: { engine: string; name: string; host?: string; port?: number; user?: string },
    preferredTool?: string
  ) {
    const popup = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null;
    try {
      const res = await databaseApi.autoLogin({
        engine: db.engine,
        database: db.name,
        host: db.host || "127.0.0.1",
        ...(db.port !== undefined ? { port: db.port } : {}),
        ...(db.user !== undefined ? { username: db.user } : {}),
        ...(preferredTool ? { tool: preferredTool } : {}),
        ...(typeof window !== "undefined" ? { return_url: window.location.href } : {}),
      });
      toast.success(res.message || `Opening ${res.tool}...`);
      openAutoLoginResult(res, popup);
    } catch (err: any) {
      popup?.close();
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to launch DB admin panel";
      toast.error(detail);
    }
  }

  function defaultQueryForEngine(engineName: string): string {
    const low = engineName.toLowerCase();
    if (low.includes("mongo")) return "db.getCollectionNames()";
    if (low.includes("redis")) return "KEYS *";
    if (low.includes("postgres")) {
      return "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;";
    }
    if (low.includes("sqlite")) return "SELECT name, type FROM sqlite_master WHERE type='table';";
    return "SHOW TABLES;";
  }

  function previewQueryForObject(engineName: string, objectName: string): string {
    const low = engineName.toLowerCase();
    if (low.includes("mongo")) {
      const safe = objectName.replace(/\\/g, "\\\\").replace(/'/g, "\\'");
      return `db.getCollection('${safe}').find().limit(50).toArray()`;
    }
    if (low.includes("redis")) {
      const safe = objectName.replace(/"/g, '\\"');
      return `GET "${safe}"`;
    }
    if (low.includes("postgres") || low.includes("sqlite")) {
      const safe = objectName.replace(/"/g, '""');
      return `SELECT * FROM "${safe}" LIMIT 50;`;
    }
    const safe = objectName.replace(/`/g, "``");
    return `SELECT * FROM \`${safe}\` LIMIT 50;`;
  }

  async function runQueryWithParams(
    form: typeof loginForm,
    queryText: string,
    silentToast = false
  ) {
    setIsRunningSql(true);
    try {
      const res = await databaseApi.runQuery({
        engine: form.engine,
        host: form.host,
        port: Number(form.port) || undefined,
        username: form.username,
        password: form.password,
        database: form.database,
        query: queryText,
      });
      setSqlResult({ columns: res.columns || [], rows: res.rows || [], message: res.message });
      if (!silentToast) toast.success(res.message);
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Query error";
      toast.error(detail);
    } finally {
      setIsRunningSql(false);
    }
  }

  async function refreshTablesForDb(form: typeof loginForm, dbName: string) {
    setIsLoadingTables(true);
    try {
      const res = await databaseApi.listTables({
        engine: form.engine,
        host: form.host,
        port: Number(form.port) || undefined,
        username: form.username,
        password: form.password,
        database: dbName,
      });
      setSessionTables(res.tables || []);
      setSelectedTable("");
    } catch {
      setSessionTables([]);
    } finally {
      setIsLoadingTables(false);
    }
  }

  async function connectAndExplore(form: typeof loginForm, autoPreviewFirst = false) {
    setLoginForm(form);
    setLoginModalOpen(true);
    setSqlResult(null);
    setSelectedTable("");
    try {
      const res = await databaseApi.loginSession({
        engine: form.engine,
        host: form.host,
        port: Number(form.port) || undefined,
        username: form.username,
        password: form.password,
        database: form.database,
      });
      setSessionConnected(true);
      setSessionDatabases(res.databases || []);
      const tables = res.tables || [];
      setSessionTables(tables);
      setSessionVersion(res.version || "");
      const initialQuery =
        autoPreviewFirst && tables[0]
          ? previewQueryForObject(form.engine, tables[0])
          : defaultQueryForEngine(form.engine);
      setSqlText(initialQuery);
      if (autoPreviewFirst && tables[0]) {
        setSelectedTable(tables[0]);
        await runQueryWithParams(form, initialQuery, true);
      }
      toast.success(res.message);
      await loadLiveDatabaseData();
    } catch (err: any) {
      setSessionConnected(false);
      setSessionTables([]);
      const detail = (err?.detail as any)?.detail || err?.message || "Login failed";
      toast.error(detail);
    }
  }

  async function handleLiveLogin(e?: React.FormEvent) {
    if (e) e.preventDefault();
    await connectAndExplore(loginForm, false);
  }

  async function handleRunSql() {
    await runQueryWithParams(loginForm, sqlText, false);
    await loadLiveDatabaseData();
  }

  const CREATABLE_DB_ENGINES = new Set(["MariaDB", "PostgreSQL", "SQLite", "MongoDB"]);
  const USER_CAPABLE_ENGINES = new Set(["MariaDB", "PostgreSQL"]);
  const SQL_CONSOLE_ENGINES = new Set(["MariaDB", "PostgreSQL", "SQLite", "MongoDB", "Redis"]);

  const installedCreatableEngines = engines.filter(
    (e) => e.installed && CREATABLE_DB_ENGINES.has(e.name)
  );
  const installedUserEngines = engines.filter(
    (e) => e.installed && USER_CAPABLE_ENGINES.has(e.name)
  );
  const installedSqlEngines = engines.filter(
    (e) => e.installed && SQL_CONSOLE_ENGINES.has(e.name)
  );

  useEffect(() => {
    const first = installedCreatableEngines[0];
    if (first && !installedCreatableEngines.some((e) => e.name === createDbForm.engine)) {
      setCreateDbForm((prev) => ({ ...prev, engine: first.name }));
    }
  }, [engines, createDbForm.engine]);

  useEffect(() => {
    const first = installedUserEngines[0];
    if (first && !installedUserEngines.some((e) => e.name === createUserForm.engine)) {
      setCreateUserForm((prev) => ({ ...prev, engine: first.name }));
    }
  }, [engines, createUserForm.engine]);

  useEffect(() => {
    const first = installedSqlEngines[0];
    if (first && !installedSqlEngines.some((e) => e.name === loginForm.engine)) {
      setLoginForm((prev) => ({
        ...prev,
        engine: first.name,
        port:
          first.name === "PostgreSQL"
            ? "5432"
            : first.name === "MongoDB"
            ? "27017"
            : first.name === "Redis"
            ? "6379"
            : first.name === "SQLite"
            ? "0"
            : "3306",
        username:
          first.name === "PostgreSQL"
            ? "postgres"
            : first.name === "MongoDB"
            ? "admin"
            : first.name === "Redis"
            ? "default"
            : first.name === "SQLite"
            ? "local"
            : "root",
      }));
    }
  }, [engines, loginForm.engine]);

  async function handleCreateDbSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!installedCreatableEngines.some((eng) => eng.name === createDbForm.engine)) {
      toast.error("Selected database engine is not installed on this host.");
      return;
    }
    const cleanName = createDbForm.name.trim();
    const fallbackUser = isSubAccountUser
      ? `${cleanName.replace(/[^A-Za-z0-9_]/g, "_").slice(0, 50) || "sub"}_user`
      : createDbForm.engine === "PostgreSQL"
      ? "postgres"
      : "root";
    setIsCreatingDb(true);
    try {
      const res = await databaseApi.createDatabase({
        name: cleanName,
        engine: createDbForm.engine,
        user: createDbForm.user.trim() || fallbackUser,
        password: createDbForm.password,
        ...(!isSubAccountUser && createDbForm.adminPassword
          ? { admin_password: createDbForm.adminPassword }
          : {}),
      });
      toast.success(res.message);
      setCreateDbOpen(false);
      setCreateDbForm({ ...createDbForm, name: "", user: "", password: "", adminPassword: "" });
      await loadLiveDatabaseData();
      if (res.database) setLiveDetails(res.database);
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to create database & user";
      toast.error(detail);
    } finally {
      setIsCreatingDb(false);
    }
  }

  async function handleCreateUserSubmit(e: React.FormEvent) {
    e.preventDefault();
    setIsCreatingUser(true);
    try {
      const res = await databaseApi.createUser({
        engine: createUserForm.engine,
        username: createUserForm.username.trim(),
        password: createUserForm.password,
        grant_database: createUserForm.grantDatabase.trim() || undefined,
      });
      toast.success(res.message);
      setCreateUserOpen(false);
      setCreateUserForm({ ...createUserForm, username: "", password: "" });
      await loadLiveDatabaseData();
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to create database user";
      toast.error(detail);
    } finally {
      setIsCreatingUser(false);
    }
  }

  async function handleUpdatePasswordSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!changePwTarget) return;
    setIsUpdatingPw(true);
    try {
      const res = await databaseApi.updateUserPassword({
        engine: changePwTarget.engine,
        username: changePwTarget.username,
        new_password: changePwForm.newPassword,
        database_name: changePwTarget.dbName,
      });
      toast.success(res.message);
      setChangePwTarget(null);
      setChangePwForm({ newPassword: "" });
      await loadLiveDatabaseData();
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to update password";
      toast.error(detail);
    } finally {
      setIsUpdatingPw(false);
    }
  }

  async function handleDeleteLiveDb(db: ManagedDatabaseRecord) {
    try {
      const res = await databaseApi.delete(db.name);
      toast.success(res.message);
      setDeleteTarget(null);
      if (liveDetails?.name === db.name) setLiveDetails(null);
      await loadLiveDatabaseData();
    } catch (err: any) {
      const detail = (err?.detail as any)?.detail || err?.message || "Failed to delete database";
      toast.error(detail);
    }
  }

  async function backupLive(dbName: string) {
    try {
      setIsBackingUp(true);
      const res = await databaseApi.backup(dbName);
      toast.success(res.message || `Snapshot created for ${dbName}`);
      await loadLiveDatabaseData();
    } catch (err: any) {
      toast.error(err?.message || `Backup failed for ${dbName}`);
    } finally {
      setIsBackingUp(false);
    }
  }

  async function backup(row: DemoRow) {
    const dbName = row.values['name'] ?? "";
    const engineName = row.values['engine'] ?? "";

    if (isTestMode) {
      setSnapshots((current) => [
        {
          id: (current[0]?.id ?? 0) + 1,
          name: dbName,
          engine: engineName,
          time: `Preview · ${new Date().toLocaleTimeString()}`,
          size: `${sampleSizes[dbName] ?? 0} MB`,
        },
        ...current,
      ]);
      preview("Backup added to preview — no snapshot created");
      return;
    }
    await backupLive(dbName);
  }

  const handleTestConnection = async (targetConn?: DatabaseEngine | { bind: string; port: string | number; name: string }) => {
    if (isTestMode) {
      preview("Connection test preview — no network request sent");
      return;
    }
    const host = targetConn?.bind && targetConn.bind !== "file://" ? targetConn.bind : "127.0.0.1";
    const port = targetConn ? Number(targetConn.port) : 5432;
    const engine = targetConn?.name || "PostgreSQL";

    setIsTesting(true);
    try {
      const res = await databaseApi.testConnection(host, port, engine);
      if (res.success) toast.success(res.message);
      else toast.warning(res.message);
    } catch (e: any) {
      const detail = (e?.detail as any)?.detail || e?.message || "Failed to test connection";
      toast.error(detail);
    } finally {
      setIsTesting(false);
    }
  };

  const connection = engines.find((engine) => engine.name === details?.values['engine']);
  async function configure(engine: DatabaseEngine) {
    setDraft({ ...engine });
    setDraftConfigPath("");
    setDraftOriginalConfig(engine.config);
    setError("");
    if (!isTestMode) {
      const canon = liveMeta[engine.name.toLowerCase()]?.canonical_name || engine.name.toLowerCase();
      try {
        const cfg = await serviceApi.getConfig(canon);
        const content = cfg.content || (cfg.exists ? "" : `# Config file not found at ${cfg.config_path}`);
        setDraftConfigPath(cfg.config_path || "");
        setDraftOriginalConfig(content);
        setDraft((prev) => (prev && prev.name === engine.name ? { ...prev, config: content } : prev));
      } catch {
        // Keep current draft on network error
      }
    }
  }
  const firstOs = Object.values(liveMeta)[0]?.os_type;
  const osBadge = firstOs ? ` · ${firstOs.toUpperCase()}` : "";

  const totalDbCount = isTestMode ? rows.length : liveDbs.length;
  const totalStorageMb = isTestMode
    ? rows.reduce((sum, row) => sum + (sampleSizes[row.values['name'] ?? ""] ?? 16), 0)
    : Number(liveDbs.reduce((sum, db) => sum + (db.size_mb || 0), 0).toFixed(2));

  const filteredLiveDbs = liveDbs
    .filter((d) => {
      const q = searchDb.trim().toLowerCase();
      const matchesQuery =
        !q ||
        `${d.name} ${d.engine} ${d.user} ${d.host || ""} ${d.port || ""}`.toLowerCase().includes(q);
      const matchesEngine = engineFilter === "All" || d.engine.toLowerCase() === engineFilter.toLowerCase();
      return matchesQuery && matchesEngine;
    })
    .sort((a, b) => {
      if (dbSortBy === "size") return (b.size_mb ?? 0) - (a.size_mb ?? 0);
      if (dbSortBy === "tables") return (b.tables_count ?? 0) - (a.tables_count ?? 0);
      if (dbSortBy === "engine") return a.engine.localeCompare(b.engine) || a.name.localeCompare(b.name);
      return a.name.localeCompare(b.name);
    });
  const liveEngineCounts = liveDbs.reduce<Record<string, number>>((acc, d) => {
    acc[d.engine] = (acc[d.engine] || 0) + 1;
    return acc;
  }, {});
  const liveEngineNames = Object.keys(liveEngineCounts).sort();
  const hasActiveDbFilter = Boolean(searchDb.trim() || engineFilter !== "All");

  function setPersistedDbViewMode(mode: "card" | "list") {
    setDbViewMode(mode);
    if (typeof window !== "undefined") {
      try {
        localStorage.setItem("cp_databases_view_mode", mode);
      } catch {
        // Ignore storage quota errors
      }
    }
  }

  function openDbExplorer(db: ManagedDatabaseRecord) {
    const engLow = db.engine.toLowerCase();
    const defaultPort = engLow.includes("postgres")
      ? "5432"
      : engLow.includes("mongo")
      ? "27017"
      : engLow.includes("redis")
      ? "6379"
      : engLow.includes("sqlite")
      ? "0"
      : "3306";
    void connectAndExplore(
      {
        engine: db.engine,
        host: db.host || "127.0.0.1",
        port: String(db.port || defaultPort),
        username:
          db.user ||
          (engLow.includes("postgres")
            ? "postgres"
            : engLow.includes("mongo")
            ? "admin"
            : engLow.includes("redis")
            ? "default"
            : "root"),
        password: db.password || "",
        database: db.name,
      },
      true
    );
  }
  const runningEngineCount = engines.filter((e) => e.installed && e.auto).length;
  const installedEngineCount = engines.filter((e) => e.installed).length;
  const crossdataTool = tools.find((t) => t.id === "crossdata");
  const crossdataReady = Boolean(crossdataTool?.sso_ready || crossdataTool?.running || crossdataTool?.external_url);
  const runningToolsCount = tools.filter((t) => t.running || t.external_url).length;

  return (
    <>
      <PageHeader
        title="Database Manager"
        desc={
          isSubAccountUser
            ? "Manage your allocated databases, credentials, SQL console, and backup snapshots"
            : "Manage database servers, accounts, web consoles, credentials, and automated backups"
        }
        action={
          <div className="flex flex-wrap items-center gap-2">
            {isSubAccountUser && subDbQuota && (
              <Pill tone={subDbQuota.used >= subDbQuota.limit ? "warning" : "primary"}>
                Quota: {subDbQuota.used} / {subDbQuota.limit}
              </Pill>
            )}
            <Pill tone={isLive ? "success" : "muted"}>
              {isLive ? `● Live Host${osBadge}` : isTestMode ? "Preview Mode" : "● Connecting..."}
            </Pill>
            {!isTestMode && (
              <>
                <Button
                  size="sm"
                  disabled={Boolean(isSubAccountUser && subDbQuota && (!subDbQuota.enabled || subDbQuota.used >= subDbQuota.limit))}
                  onClick={() => setCreateDbOpen(true)}
                >
                  <Plus />New Database
                </Button>
                {!isSubAccountUser && (
                  <Button size="sm" variant="outline" onClick={() => setCreateUserOpen(true)}>
                    <UserPlus />New User
                  </Button>
                )}
                <Button size="sm" variant="outline" onClick={() => setLoginModalOpen(true)}>
                  <Table2 />Table &amp; Query Explorer
                </Button>
              </>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={async () => {
                if (isSubAccountUser) {
                  await loadLiveDatabaseData();
                  toast.success("Databases refreshed");
                  return;
                }
                try {
                  const scan = await databaseApi.scanHostDatabases(true);
                  await loadLiveDatabaseData();
                  const activeEngines = (scan.engines || []).filter((e) => e.installed).length;
                  toast.success(
                    `Synced host (${scan.host_ip}): ${activeEngines} engine(s), ${scan.databases.length} database(s), ${scan.users.length} user(s)`
                  );
                } catch {
                  await loadLiveDatabaseData();
                  toast.success("Database inventory refreshed");
                }
              }}
            >
              <RefreshCw />{isSubAccountUser ? "Refresh" : "Sync Host"}
            </Button>
          </div>
        }
      />
      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          {
            label: isSubAccountUser ? "My Databases" : "Managed Databases",
            value: isSubAccountUser && subDbQuota ? `${totalDbCount} / ${subDbQuota.limit}` : totalDbCount,
            icon: Database,
            tone: "text-cyan",
            badgeBg: "border-cyan/30 bg-cyan/10",
            detail: isTestMode
              ? "Preview records"
              : isSubAccountUser
              ? "Allocated quota usage"
              : `${totalStorageMb} MB total footprint`,
          },
          {
            label: "Database Engines",
            value: `${installedEngineCount} / ${engines.length}`,
            icon: Box,
            tone: "text-success",
            badgeBg: "border-success/30 bg-success/10",
            detail: `${runningEngineCount} running · Click to control`,
            onClick: !isSubAccountUser
              ? () => {
                  setTab("configuration");
                  setTimeout(() => {
                    document.getElementById("database-engines")?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }, 50);
                }
              : undefined,
          },
          {
            label: "CrossData SSO",
            value: crossdataTool?.external_url
              ? "External"
              : crossdataTool?.running
              ? `:${crossdataTool.port}`
              : crossdataTool?.installed
              ? "Stopped"
              : "1-Click",
            icon: ShieldCheck,
            tone: crossdataReady ? "text-cyan" : "text-warning",
            badgeBg: crossdataReady ? "border-cyan/30 bg-cyan/10" : "border-warning/30 bg-warning/10",
            detail: crossdataTool?.external_url
              ? "Remote AES-256 SSO active"
              : crossdataTool?.running
              ? "Local SSO Studio running"
              : crossdataTool?.installed
              ? "Installed · click Start"
              : "Install or link SSO Studio",
            onClick: !isSubAccountUser ? () => setTab("consoles") : undefined,
          },
          {
            label: "Backup Snapshots",
            value: snapshots.length,
            icon: Archive,
            tone: "text-primary",
            badgeBg: "border-primary/30 bg-primary/10",
            detail: isTestMode ? "Preview archives" : `${totalStorageMb} MB · Restorable dumps`,
            onClick: !isSubAccountUser ? () => setTab("backups") : undefined,
          },
        ].map((stat) => (
          <div
            key={stat.label}
            onClick={stat.onClick}
            className={`flex items-start gap-3.5 rounded-2xl border border-border bg-card/85 p-4 backdrop-blur-sm transition-colors ${
              stat.onClick ? "cursor-pointer hover:border-cyan/40 hover:bg-card" : ""
            }`}
          >
            <div className={`grid size-10 shrink-0 place-items-center rounded-xl border ${stat.badgeBg} ${stat.tone}`}>
              <stat.icon className="size-5" />
            </div>
            <div className="min-w-0">
              <p className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{stat.label}</p>
              <p className="mt-0.5 font-display text-xl font-bold text-foreground">{stat.value}</p>
              <p className="mt-0.5 truncate text-[11px] text-muted-foreground">{stat.detail}</p>
            </div>
          </div>
        ))}
      </div>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-6 h-auto w-full justify-start gap-1 rounded-none border-b border-border bg-transparent p-0 pb-2">
          <TabsTrigger value="configuration" className="gap-2">
            <Database className="size-4" />{isSubAccountUser ? "My Databases" : "Databases"}
            {!isTestMode && (
              <span className="rounded-full bg-secondary px-1.5 py-0.2 text-[10px] font-mono text-muted-foreground">
                {totalDbCount}
              </span>
            )}
          </TabsTrigger>
          {!isSubAccountUser && (
            <>
              <TabsTrigger value="consoles" className="gap-2">
                <Globe className="size-4" />Web Consoles
                {runningToolsCount > 0 && (
                  <span className="rounded-full bg-success/15 px-1.5 py-0.2 text-[10px] font-mono text-success">
                    {runningToolsCount}
                  </span>
                )}
              </TabsTrigger>
              <TabsTrigger value="installation" className="gap-2">
                <Download className="size-4" />Installation
              </TabsTrigger>
              <TabsTrigger value="backups" className="gap-2">
                <Archive className="size-4" />Backups
                {!isTestMode && snapshots.length > 0 && (
                  <span className="rounded-full bg-secondary px-1.5 py-0.2 text-[10px] font-mono text-muted-foreground">
                    {snapshots.length}
                  </span>
                )}
              </TabsTrigger>
            </>
          )}
        </TabsList>
        <TabsContent value="configuration" className="space-y-8">
          {/* Featured CrossData (SSO) Studio Quick Strip */}
          {!isSubAccountUser && crossdataTool && (() => {
            const cdMode = toolModes["crossdata"] || crossdataTool.active_mode || "native";
            const cdModeInstalled = cdMode === "docker" ? crossdataTool.docker_installed : crossdataTool.native_installed;
            const cdModeRunning = cdMode === "docker" ? crossdataTool.docker_running : crossdataTool.native_running;
            return (
              <div className="relative overflow-hidden rounded-2xl border border-cyan/30 bg-gradient-to-r from-cyan/10 via-card/95 to-primary/10 p-4 shadow-sm sm:px-5">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex min-w-0 items-start gap-3.5">
                    <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-cyan/30 bg-cyan/15 text-cyan">
                      <ShieldCheck className="size-5" />
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="font-display text-sm font-semibold text-foreground">CrossData Studio · 1-Click SSO</h2>
                        <Pill tone={crossdataReady ? "success" : crossdataTool.installed ? "warning" : "muted"}>
                          {crossdataTool.external_url
                            ? "External SSO Connected"
                            : crossdataTool.running
                            ? `Running · :${crossdataTool.port}`
                            : crossdataTool.installed
                            ? "Stopped"
                            : "Not Installed"}
                        </Pill>
                        <Pill tone="primary">
                          <Sparkles className="mr-1 inline size-3" />AES-256-GCM
                        </Pill>
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        Zero-password single sign-on for PostgreSQL, MariaDB, MySQL, MongoDB &amp; Redis.
                        {crossdataTool.external_url && (
                          <span className="ml-1.5 font-mono text-cyan">{crossdataTool.external_url}</span>
                        )}
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {!cdModeInstalled && !crossdataTool.external_url ? (
                      <>
                        <div className="inline-flex rounded-lg border border-border bg-background/70 p-0.5 text-xs">
                          <button
                            type="button"
                            onClick={() => setToolModes((m) => ({ ...m, crossdata: "native" }))}
                            className={`rounded-md px-2.5 py-1 font-medium transition ${cdMode === "native" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"}`}
                          >
                            Native
                          </button>
                          <button
                            type="button"
                            onClick={() => setToolModes((m) => ({ ...m, crossdata: "docker" }))}
                            className={`rounded-md px-2.5 py-1 font-medium transition ${cdMode === "docker" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"}`}
                          >
                            Docker
                          </button>
                        </div>
                        <Button
                          size="sm"
                          disabled={busyTool === "crossdata:install"}
                          onClick={() => handleToolInstall(crossdataTool)}
                        >
                          {busyTool === "crossdata:install" ? (
                            <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                          ) : (
                            <Download className="mr-1.5 size-3.5" />
                          )}
                          Install CrossData ({cdMode === "docker" ? "Docker" : "Native"})
                        </Button>
                      </>
                    ) : (
                      <>
                        {!crossdataTool.external_url && (
                          <Button
                            size="sm"
                            variant={cdModeRunning ? "outline" : "default"}
                            disabled={busyTool === "crossdata:start" || busyTool === "crossdata:stop"}
                            onClick={() => handleToolControl(crossdataTool, cdModeRunning ? "stop" : "start")}
                          >
                            {cdModeRunning ? <Square className="mr-1.5 size-3.5" /> : <Play className="mr-1.5 size-3.5" />}
                            {cdModeRunning ? "Stop" : "Start"}
                          </Button>
                        )}
                        {crossdataReady && (
                          <Button
                            size="sm"
                            variant="default"
                            onClick={async () => {
                              const firstSsoDb = liveDbs.find((d) => !d.engine.toLowerCase().includes("sqlite"));
                              if (firstSsoDb) {
                                await launchDatabaseWebAdmin(firstSsoDb, "crossdata");
                              } else {
                                window.open(crossdataTool.url, "_blank");
                              }
                            }}
                          >
                            <ExternalLink className="mr-1.5 size-3.5" />Open Studio
                          </Button>
                        )}
                      </>
                    )}
                    <Button size="sm" variant="outline" onClick={openCrossDataSsoModal}>
                      <Settings2 className="mr-1.5 size-3.5" />SSO Settings
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setTab("consoles")}>
                      All Consoles
                    </Button>
                  </div>
                </div>
              </div>
            );
          })()}

          {/* Primary Section: Managed Databases */}
          {isTestMode ? (
            <DemoEditor
              title="All Databases"
              description="Database names & users"
              singular="Database"
              fields={[
                { key: "name", label: "Database name" },
                { key: "engine", label: "Engine", options: engines.filter((engine) => engine.installed).map((engine) => engine.name) },
                { key: "user", label: "Username" }
              ]}
              initialRows={rows}
              onRowsChange={setRows}
              validate={(values) => validateDatabaseRecord(values, engines)}
              details={(row) => (
                <>
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="grid size-10 place-items-center rounded-lg bg-primary/15 text-cyan">
                      <Database className="size-5" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <h3 className="break-all font-mono text-sm font-semibold">{row.values['name']}</h3>
                      <p className="mt-1 text-xs text-muted-foreground">User: <span className="font-mono">{row.values['user']}</span></p>
                    </div>
                    <Pill tone="primary">{row.values['engine']}</Pill>
                  </div>
                  <div className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-xs text-muted-foreground">
                    <span>Storage <span className="ml-2 font-mono text-foreground">{sampleSizes[row.values['name'] ?? ""] ?? 16} MB</span></span>
                    <span>Tables / collections <span className="ml-2 font-mono text-foreground">{sampleCounts[row.values['name'] ?? ""] ?? 6}</span></span>
                    <span>Host: <span className="font-mono text-foreground">127.0.0.1</span></span>
                  </div>
                </>
              )}
              extraAction={(row) => (
                <>
                  <Button size="sm" variant="ghost" onClick={() => setDetails(row)}>
                    <Cable />Open
                  </Button>
                  <Button size="sm" variant="ghost" disabled={isBackingUp} onClick={() => backup(row)}>
                    {isBackingUp ? <Loader2 className="size-3.5 animate-spin mr-1" /> : <Archive />}Backup
                  </Button>
                </>
              )}
            />
          ) : (
            <section>
              <div className="mb-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="font-display text-lg font-semibold text-foreground">
                      {isSubAccountUser ? "My Databases" : "Managed Databases"}{" "}
                      <span className="ml-1 text-sm font-normal text-muted-foreground">
                        ({filteredLiveDbs.length}{hasActiveDbFilter ? ` of ${liveDbs.length}` : ""})
                      </span>
                    </h2>
                    <p className="text-xs text-muted-foreground">One-click CrossData SSO sign-in, credentials, table/collection explorer, and copyable connection URIs.</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="inline-flex rounded-lg border border-border bg-secondary/40 p-0.5" role="group" aria-label="Database view mode">
                      <button
                        type="button"
                        onClick={() => setPersistedDbViewMode("card")}
                        className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                          dbViewMode === "card"
                            ? "bg-primary text-primary-foreground shadow-sm"
                            : "text-muted-foreground hover:text-foreground"
                        }`}
                        title="Card view"
                        aria-pressed={dbViewMode === "card"}
                      >
                        <LayoutGrid className="size-3.5" />Cards
                      </button>
                      <button
                        type="button"
                        onClick={() => setPersistedDbViewMode("list")}
                        className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                          dbViewMode === "list"
                            ? "bg-primary text-primary-foreground shadow-sm"
                            : "text-muted-foreground hover:text-foreground"
                        }`}
                        title="List view"
                        aria-pressed={dbViewMode === "list"}
                      >
                        <List className="size-3.5" />List
                      </button>
                    </div>
                    <Button
                      size="sm"
                      disabled={Boolean(isSubAccountUser && subDbQuota && (!subDbQuota.enabled || subDbQuota.used >= subDbQuota.limit))}
                      onClick={() => setCreateDbOpen(true)}
                    >
                      <Plus className="mr-1 size-3.5" />New Database
                    </Button>
                  </div>
                </div>

                {/* Search, Engine Filter Pills, and Sort Toolbar */}
                <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border/80 bg-card/60 p-2.5">
                  <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
                    <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                    <input
                      aria-label="Search databases"
                      placeholder="Search name, engine, user, host..."
                      className={`${inputCls} h-8 pl-8 pr-7 text-xs`}
                      value={searchDb}
                      onChange={(e) => setSearchDb(e.target.value)}
                    />
                    {searchDb && (
                      <button
                        type="button"
                        aria-label="Clear search"
                        onClick={() => setSearchDb("")}
                        className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                      >
                        <X className="size-3.5" />
                      </button>
                    )}
                  </div>

                  {liveEngineNames.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-secondary/30 p-0.5">
                      <button
                        type="button"
                        onClick={() => setEngineFilter("All")}
                        className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                          engineFilter === "All"
                            ? "bg-primary text-primary-foreground"
                            : "text-muted-foreground hover:text-foreground"
                        }`}
                      >
                        All <span className="ml-0.5 font-mono text-[10px] opacity-80">{liveDbs.length}</span>
                      </button>
                      {liveEngineNames.map((eng) => (
                        <button
                          key={eng}
                          type="button"
                          onClick={() => setEngineFilter(eng)}
                          className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                            engineFilter === eng
                              ? "bg-primary text-primary-foreground"
                              : "text-muted-foreground hover:text-foreground"
                          }`}
                        >
                          {eng} <span className="ml-0.5 font-mono text-[10px] opacity-80">{liveEngineCounts[eng]}</span>
                        </button>
                      ))}
                    </div>
                  )}

                  <div className="ml-auto flex items-center gap-2">
                    <select
                      aria-label="Sort databases"
                      className={`${inputCls} h-8 w-auto min-w-[130px] text-xs`}
                      value={dbSortBy}
                      onChange={(e) => setDbSortBy(e.target.value as "name" | "size" | "tables" | "engine")}
                    >
                      <option value="name">Sort: Name (A–Z)</option>
                      <option value="engine">Sort: Engine</option>
                      <option value="size">Sort: Largest Size</option>
                      <option value="tables">Sort: Most Tables</option>
                    </select>
                    {hasActiveDbFilter && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-8 px-2 text-xs text-muted-foreground hover:text-foreground"
                        onClick={() => {
                          setSearchDb("");
                          setEngineFilter("All");
                        }}
                      >
                        <X className="mr-1 size-3" />Reset
                      </Button>
                    )}
                  </div>
                </div>
              </div>

              {authWarnings.length > 0 && (
                <div className="mb-4 space-y-2">
                  {authWarnings.map((w) => (
                    <div
                      key={`${w.engine}:${w.port}`}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/30 bg-warning/5 px-4 py-3 text-xs"
                    >
                      <span className="text-muted-foreground">
                        <strong className="text-foreground">{w.engine}</strong> (:{w.port}): {w.message}
                      </span>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setLoginForm({
                            engine: w.engine,
                            host: "127.0.0.1",
                            port: String(w.port),
                            username: w.engine === "PostgreSQL" ? "postgres" : "root",
                            password: "",
                            database: "",
                          });
                          setLoginModalOpen(true);
                        }}
                      >
                        <KeyRound className="mr-1 size-3.5" />Authenticate
                      </Button>
                    </div>
                  ))}
                </div>
              )}

              {filteredLiveDbs.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-border bg-card/40 py-14 text-center">
                  <Database className="mx-auto mb-3 size-8 text-muted-foreground/50" />
                  <p className="text-sm font-medium text-foreground">
                    {hasActiveDbFilter ? "No matching databases" : "No databases found"}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {hasActiveDbFilter
                      ? "Try adjusting your search query or engine filter."
                      : "Click New Database to provision a database with credentials, URI, and 1-click CrossData SSO."}
                  </p>
                  {hasActiveDbFilter && (
                    <Button
                      size="sm"
                      variant="outline"
                      className="mt-4"
                      onClick={() => {
                        setSearchDb("");
                        setEngineFilter("All");
                      }}
                    >
                      Clear Filters
                    </Button>
                  )}
                </div>
              ) : dbViewMode === "list" ? (
                <div className="overflow-hidden rounded-2xl border border-border bg-card/90 shadow-sm">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-border bg-secondary/35 text-[11px] uppercase tracking-wider text-muted-foreground">
                          <th className="px-4 py-3 font-medium">Database</th>
                          <th className="px-3 py-3 font-medium">Engine</th>
                          <th className="px-3 py-3 font-medium">Credentials</th>
                          <th className="px-3 py-3 font-medium">Endpoint &amp; Size</th>
                          <th className="px-4 py-3 text-right font-medium">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/70">
                        {filteredLiveDbs.map((db) => {
                          const key = `${db.engine}:${db.name}`;
                          const revealed = Boolean(revealedDbs[key]);
                          const connStr = db.connection_string || "";
                          const isSqlite = db.engine.toLowerCase().includes("sqlite");
                          const canLaunchSso = Boolean(crossdataTool?.installed || crossdataTool?.external_url || isSubAccountUser);
                          return (
                            <tr key={key} className="transition-colors hover:bg-accent/35">
                              <td className="px-4 py-3">
                                <div className="flex items-center gap-2.5">
                                  <div className="grid size-8 shrink-0 place-items-center rounded-lg border border-border/80 bg-secondary/40">
                                    <SkillIcon name={engineSkillKey(db.engine)} size={18} />
                                  </div>
                                  <div className="min-w-0">
                                    <p className="max-w-[180px] truncate font-mono text-sm font-semibold text-foreground" title={db.name}>
                                      {db.name}
                                    </p>
                                    {connStr && (
                                      <button
                                        type="button"
                                        onClick={() => copyText("Connection string", connStr)}
                                        className="mt-0.5 inline-flex items-center gap-1 font-mono text-[10px] text-cyan hover:underline"
                                        title={revealed ? connStr : maskConnStr(connStr, db.password)}
                                      >
                                        <Copy className="size-2.5" />Copy URI
                                      </button>
                                    )}
                                  </div>
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <Pill tone="primary">{db.engine}</Pill>
                              </td>
                              <td className="px-3 py-3 font-mono">
                                <div className="text-foreground">{db.user}</div>
                                <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                                  <span>{db.password ? (revealed ? db.password : "••••••••") : "(none)"}</span>
                                  {db.password !== undefined && (
                                    <button
                                      type="button"
                                      onClick={() => setRevealedDbs((r) => ({ ...r, [key]: !r[key] }))}
                                      className="text-cyan hover:underline"
                                      title={revealed ? "Hide password" : "Show password"}
                                    >
                                      {revealed ? <EyeOff className="size-3" /> : <Eye className="size-3" />}
                                    </button>
                                  )}
                                </div>
                              </td>
                              <td className="px-3 py-3">
                                <div className="font-mono text-foreground/90">
                                  {db.port > 0 ? `${db.host}:${db.port}` : "local SQLite"}
                                </div>
                                <div className="mt-0.5 text-[11px] text-muted-foreground">
                                  <span className="font-mono text-foreground">{db.size_mb ?? 0}</span> MB ·{" "}
                                  <span className="font-mono text-foreground">{db.tables_count ?? 0}</span>{" "}
                                  {db.engine.toLowerCase().includes("mongo") ? "collections" : "tables"}
                                </div>
                              </td>
                              <td className="px-4 py-3">
                                <div className="flex flex-wrap items-center justify-end gap-1.5">
                                  {!isSqlite ? (
                                    <Button
                                      size="sm"
                                      variant="default"
                                      className="h-7 px-2.5 text-[11px]"
                                      disabled={busyTool === "crossdata:install"}
                                      onClick={async () => {
                                        if (canLaunchSso) {
                                          await launchDatabaseWebAdmin(db, "crossdata");
                                        } else if (crossdataTool) {
                                          await handleToolInstall(crossdataTool);
                                        } else {
                                          await launchDatabaseWebAdmin(db, "crossdata");
                                        }
                                      }}
                                    >
                                      <ShieldCheck className="mr-1 size-3" />
                                      {canLaunchSso ? "CrossData SSO" : "Install SSO"}
                                    </Button>
                                  ) : (
                                    <Button
                                      size="sm"
                                      variant="default"
                                      className="h-7 px-2.5 text-[11px]"
                                      onClick={() => launchDatabaseWebAdmin(db)}
                                    >
                                      <ExternalLink className="mr-1 size-3" />Adminer
                                    </Button>
                                  )}
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    className="h-7 px-2 text-[11px]"
                                    onClick={() => openDbExplorer(db)}
                                  >
                                    <Table2 className="mr-1 size-3" />
                                    {db.engine.toLowerCase().includes("mongo")
                                      ? "Collections"
                                      : db.engine.toLowerCase().includes("redis")
                                      ? "Keys"
                                      : "Tables"}
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    className="h-7 px-2 text-[11px]"
                                    onClick={() => setLiveDetails(db)}
                                    title="Credentials & .env"
                                  >
                                    <Cable className="size-3.5" />
                                  </Button>
                                  {!isSqlite && (
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      className="h-7 px-2 text-[11px]"
                                      onClick={() => {
                                        setChangePwTarget({ engine: db.engine, username: db.user, dbName: db.name });
                                        setChangePwForm({ newPassword: "" });
                                      }}
                                      title="Change password"
                                    >
                                      <KeyRound className="size-3.5" />
                                    </Button>
                                  )}
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    className="h-7 px-2 text-[11px]"
                                    disabled={isBackingUp}
                                    onClick={() => backupLive(db.name)}
                                    title="Create backup"
                                  >
                                    {isBackingUp ? <Loader2 className="size-3.5 animate-spin" /> : <Archive className="size-3.5" />}
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    className="h-7 w-7 p-0 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                                    title={`Delete ${db.name}`}
                                    onClick={() => setDeleteTarget(db)}
                                  >
                                    <Trash2 className="size-3.5" />
                                  </Button>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div className="grid gap-4 xl:grid-cols-2">
                  {filteredLiveDbs.map((db) => {
                    const key = `${db.engine}:${db.name}`;
                    const revealed = Boolean(revealedDbs[key]);
                    const connStr = db.connection_string || "";
                    const isSqlite = db.engine.toLowerCase().includes("sqlite");
                    const canLaunchSso = Boolean(crossdataTool?.installed || crossdataTool?.external_url || isSubAccountUser);
                    return (
                      <article
                        key={key}
                        className="flex min-w-0 flex-col justify-between rounded-2xl border border-border bg-card/90 p-4 shadow-sm transition-all hover:border-cyan/40 hover:shadow-md sm:p-5"
                      >
                        <div>
                          {/* Header row */}
                          <div className="flex items-start gap-3">
                            <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-border/80 bg-secondary/40">
                              <SkillIcon name={engineSkillKey(db.engine)} size={24} />
                            </div>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <h3 className="truncate font-mono text-sm font-semibold text-foreground" title={db.name}>
                                  {db.name}
                                </h3>
                                <Pill tone="primary">{db.engine}</Pill>
                              </div>
                              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                                <span className="font-mono text-foreground/85">
                                  {db.port > 0 ? `${db.host}:${db.port}` : "local SQLite"}
                                </span>
                                <span>·</span>
                                <span><strong className="font-mono text-foreground">{db.size_mb ?? 0}</strong> MB</span>
                                <span>·</span>
                                <span><strong className="font-mono text-foreground">{db.tables_count ?? 0}</strong> {db.engine.toLowerCase().includes("mongo") ? "collections" : "tables"}</span>
                              </div>
                            </div>
                            <Button
                              size="sm"
                              variant="ghost"
                              className="size-8 p-0 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                              title={`Delete ${db.name}`}
                              onClick={() => setDeleteTarget(db)}
                            >
                              <Trash2 className="size-3.5" />
                            </Button>
                          </div>

                          {/* Inline Credentials Row */}
                          <div className="mt-3.5 grid grid-cols-2 gap-2 rounded-xl border border-border/70 bg-secondary/25 px-3 py-2 text-xs">
                            <div className="min-w-0">
                              <span className="block text-[10px] uppercase tracking-wider text-muted-foreground">User</span>
                              <span className="block truncate font-mono text-foreground" title={db.user}>{db.user}</span>
                            </div>
                            <div className="min-w-0">
                              <div className="flex items-center justify-between">
                                <span className="text-[10px] uppercase tracking-wider text-muted-foreground">Password</span>
                                {db.password !== undefined && (
                                  <button
                                    type="button"
                                    onClick={() => setRevealedDbs((r) => ({ ...r, [key]: !r[key] }))}
                                    className="inline-flex items-center gap-1 text-[10px] font-medium text-cyan hover:underline"
                                  >
                                    {revealed ? <EyeOff className="size-2.5" /> : <Eye className="size-2.5" />}
                                    {revealed ? "Hide" : "Show"}
                                  </button>
                                )}
                              </div>
                              <span className="block truncate font-mono text-foreground">
                                {db.password ? (revealed ? db.password : "••••••••••") : "(none / socket)"}
                              </span>
                            </div>
                          </div>

                          {/* Copyable Connection URI */}
                          {connStr && (
                            <div className="mt-2.5 flex items-center gap-2 rounded-lg border border-border/70 bg-background/60 px-2.5 py-1.5 font-mono text-[11px]">
                              <Link2 className="size-3.5 shrink-0 text-cyan" />
                              <span
                                className="min-w-0 flex-1 truncate text-muted-foreground"
                                title={revealed ? connStr : maskConnStr(connStr, db.password)}
                              >
                                {revealed ? connStr : maskConnStr(connStr, db.password)}
                              </span>
                              <Button
                                size="sm"
                                variant="ghost"
                                className="h-6 px-2 text-[11px]"
                                onClick={() => copyText("Connection string", connStr)}
                              >
                                <Copy className="mr-1 size-3" />Copy URI
                              </Button>
                            </div>
                          )}
                        </div>

                        {/* Action Bar */}
                        <div className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-border/80 pt-3">
                          {!isSqlite ? (
                            <Button
                              size="sm"
                              variant="default"
                              className="h-8 text-xs"
                              disabled={busyTool === "crossdata:install"}
                              onClick={async () => {
                                if (canLaunchSso) {
                                  await launchDatabaseWebAdmin(db, "crossdata");
                                } else if (crossdataTool) {
                                  await handleToolInstall(crossdataTool);
                                } else {
                                  await launchDatabaseWebAdmin(db, "crossdata");
                                }
                              }}
                              title={
                                canLaunchSso
                                  ? `Connect ${db.name} directly into CrossData via 1-click AES-256-GCM SSO`
                                  : "1-click install CrossData (SSO) to connect this database via SSO"
                              }
                            >
                              {busyTool === "crossdata:install" ? (
                                <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                              ) : (
                                <ShieldCheck className="mr-1.5 size-3.5" />
                              )}
                              {canLaunchSso ? "Open CrossData SSO" : "Install CrossData SSO"}
                            </Button>
                          ) : (
                            <Button
                              size="sm"
                              variant="default"
                              className="h-8 text-xs"
                              onClick={() => launchDatabaseWebAdmin(db)}
                            >
                              <ExternalLink className="mr-1.5 size-3.5" />Open Adminer
                            </Button>
                          )}
                          {!isSqlite && (
                            <Button
                              size="sm"
                              variant="outline"
                              className="h-8 px-2.5 text-xs"
                              onClick={() =>
                                launchDatabaseWebAdmin(
                                  db,
                                  db.engine.toLowerCase().includes("maria") || db.engine.toLowerCase().includes("mysql")
                                    ? "phpmyadmin"
                                    : undefined
                                )
                              }
                              title="Open alternate web admin console"
                            >
                              <ExternalLink className="mr-1 size-3.5" />Web Admin
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-8 px-2.5 text-xs"
                            onClick={() => openDbExplorer(db)}
                          >
                            <Table2 className="mr-1 size-3.5" />
                            {db.engine.toLowerCase().includes("mongo")
                              ? "Collections"
                              : db.engine.toLowerCase().includes("redis")
                              ? "Keys"
                              : "Tables / SQL"}
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-8 px-2 text-xs"
                            onClick={() => setLiveDetails(db)}
                            title="View full credentials & .env snippet"
                          >
                            <Cable className="mr-1 size-3.5" />.env
                          </Button>
                          {!isSqlite && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-8 px-2 text-xs"
                              onClick={() => {
                                setChangePwTarget({ engine: db.engine, username: db.user, dbName: db.name });
                                setChangePwForm({ newPassword: "" });
                              }}
                              title="Change database user password"
                            >
                              <KeyRound className="mr-1 size-3.5" />Password
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-8 px-2 text-xs"
                            disabled={isBackingUp}
                            onClick={() => backupLive(db.name)}
                            title="Create backup snapshot"
                          >
                            {isBackingUp ? <Loader2 className="mr-1 size-3.5 animate-spin" /> : <Archive className="mr-1 size-3.5" />}
                            Backup
                          </Button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* Compact Database Engines & Users Sections */}
          {!isSubAccountUser && (
            <>
              <section id="database-engines" className="scroll-mt-20">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="font-display text-base font-semibold text-foreground">Database Engines &amp; Server Controls</h2>
                    <p className="text-xs text-muted-foreground">Start, stop, configure, or inspect MongoDB, MariaDB, PostgreSQL, Redis, and SQLite servers.</p>
                  </div>
                  <Button size="sm" variant="outline" onClick={() => setTab("installation")}>
                    <Plus className="mr-1 size-3.5" />Install Engine
                  </Button>
                </div>
                <div className="grid gap-3.5 md:grid-cols-2 xl:grid-cols-3">
                  {engines.map((engine) => {
                    const meta = liveMeta[engine.name.toLowerCase()];
                    const mode = meta?.active_mode || "native";
                    const isRunning = engine.installed && engine.auto;
                    const isEmbedded = meta?.canonical_name === "sqlite";

                    return (
                      <article
                        key={engine.name}
                        aria-label={`${engine.name} engine`}
                        className="flex min-w-0 flex-col justify-between rounded-xl border border-border bg-card/85 p-4 transition-colors hover:border-cyan/40"
                      >
                        <div>
                          <div className="flex items-start gap-3">
                            <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-border/80 bg-secondary/40">
                              <SkillIcon name={engineSkillKey(engine.name)} size={22} />
                            </div>
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-1.5">
                                <h3 className="text-sm font-semibold text-foreground">{engine.name}</h3>
                                {engine.version && (
                                  <span className="font-mono text-[11px] text-muted-foreground">v{engine.version.split("-")[0]}</span>
                                )}
                              </div>
                              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                                <Pill tone={mode === "docker" ? "primary" : "success"}>
                                  {mode === "docker" ? "Docker" : "Native"}
                                </Pill>
                                <Pill tone={isRunning ? "success" : "muted"}>
                                  {engine.installed ? (isRunning ? "Running" : "Stopped") : "Not Installed"}
                                </Pill>
                              </div>
                            </div>
                          </div>
                          <p className="mt-3 break-all rounded-lg border border-border/60 bg-secondary/25 px-2.5 py-1.5 font-mono text-[11px] text-muted-foreground">
                            {engine.installed
                              ? Number(engine.port) > 0
                                ? `${meta?.host || engine.bind}:${engine.port} · bind ${engine.bind}`
                                : "Embedded local engine · file-backed"
                              : "Not installed on host or Docker"}
                          </p>
                        </div>

                        <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-3">
                          {isLive && engine.installed && !isEmbedded && (
                            <Button
                              size="sm"
                              variant={isRunning ? "outline" : "default"}
                              className="h-7 px-2 text-xs"
                              disabled={busyEngine === `${engine.name}:start` || busyEngine === `${engine.name}:stop`}
                              onClick={() => controlEngine(engine.name, isRunning ? "stop" : "start", mode)}
                            >
                              {isRunning ? <Square className="mr-1 size-3" /> : <Play className="mr-1 size-3" />}
                              {isRunning ? "Stop" : "Start"}
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 px-2 text-xs"
                            onClick={() => (engine.installed ? configure(engine) : setTab("installation"))}
                          >
                            {engine.installed ? <Settings2 className="mr-1 size-3" /> : <Download className="mr-1 size-3" />}
                            {engine.installed ? "Configure" : "Install"}
                          </Button>
                          {isLive && engine.installed && !isEmbedded && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-7 px-2 text-xs"
                              onClick={() => {
                                const adminUser =
                                  engine.name === "PostgreSQL"
                                    ? "postgres"
                                    : engine.name === "Redis"
                                    ? "default"
                                    : engine.name === "MongoDB"
                                    ? "admin"
                                    : "root";
                                setChangePwTarget({ engine: engine.name, username: adminUser });
                                setChangePwForm({ newPassword: "" });
                              }}
                              title={`Change ${engine.name} admin password`}
                            >
                              <KeyRound className="mr-1 size-3" />Admin PW
                            </Button>
                          )}
                          {isLive && engine.installed && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-7 px-2 text-xs"
                              onClick={() => {
                                setLoginForm({
                                  engine: engine.name,
                                  host: engine.bind || "127.0.0.1",
                                  port: engine.port || "3306",
                                  username: engine.name === "PostgreSQL" ? "postgres" : engine.name === "SQLite" ? "local" : "root",
                                  password: "",
                                  database: "",
                                });
                                setLoginModalOpen(true);
                              }}
                              title="Login & run queries"
                            >
                              <Terminal className="mr-1 size-3" />Login
                            </Button>
                          )}
                          {engine.installed && Number(engine.port) > 0 && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-7 px-2 text-xs"
                              disabled={isTesting}
                              onClick={() => handleTestConnection(engine)}
                              title="Test TCP connection"
                            >
                              <Cable className="size-3" />
                            </Button>
                          )}
                          {isLive && engine.installed && !isEmbedded && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="ml-auto h-7 w-7 p-0 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                              disabled={busyEngine === `${engine.name}:uninstall`}
                              onClick={() => uninstallEngine(engine.name, mode)}
                              title={`Uninstall ${engine.name} (${mode})`}
                            >
                              <Trash2 className="size-3.5" />
                            </Button>
                          )}
                        </div>
                      </article>
                    );
                  })}
                </div>
              </section>

              {isLive && (
                <section className="rounded-2xl border border-border bg-card/85 p-4 sm:p-5">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Users className="size-4 text-cyan" />
                      <h3 className="font-display text-sm font-semibold text-foreground">Database Users &amp; Roles</h3>
                      <Pill tone="muted">{dbUsers.length}</Pill>
                    </div>
                    <Button size="sm" variant="outline" onClick={() => setCreateUserOpen(true)}>
                      <UserPlus className="mr-1 size-3.5" />New User
                    </Button>
                  </div>
                  {dbUsers.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No remote/server user accounts reported (install &amp; start MariaDB or PostgreSQL to list real users).</p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {dbUsers.map((u, i) => (
                        <div
                          key={`${u.engine}-${u.username}-${u.host}-${i}`}
                          className="inline-flex items-center gap-2 rounded-lg border border-border bg-secondary/40 px-2.5 py-1.5 font-mono text-xs"
                        >
                          <span>
                            <span className="text-cyan">{u.username}</span>@{u.host}
                            <span className="ml-1.5 text-[10px] text-muted-foreground">({u.engine})</span>
                          </span>
                          <button
                            type="button"
                            title="Change password"
                            onClick={() => {
                              setChangePwTarget({ engine: u.engine, username: u.username });
                              setChangePwForm({ newPassword: "" });
                            }}
                            className="text-muted-foreground hover:text-cyan"
                          >
                            <KeyRound className="size-3" />
                          </button>
                          {!["root", "postgres", "mariadb.sys"].includes(u.username) && (
                            <button
                              type="button"
                              title="Drop user"
                              onClick={async () => {
                                try {
                                  const res = await databaseApi.dropUser(u.engine, u.username);
                                  toast.success(res.message);
                                  loadLiveDatabaseData();
                                } catch (e: any) {
                                  toast.error((e?.detail as any)?.detail || e?.message || "Drop user failed");
                                }
                              }}
                              className="text-muted-foreground hover:text-destructive"
                            >
                              <Trash2 className="size-3" />
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )}
            </>
          )}
        </TabsContent>

        {/* Dedicated Web Administration Consoles Tab */}
        <TabsContent value="consoles">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-display text-base font-semibold text-foreground">Web Administration Consoles</h2>
              <p className="text-xs text-muted-foreground">
                One-click browser panels for CrossData (SSO), phpMyAdmin, pgAdmin 4, Adminer, and Mongo Express.
              </p>
            </div>
            {crossdataTool && (
              <Button size="sm" variant="outline" onClick={openCrossDataSsoModal}>
                <Settings2 className="mr-1.5 size-3.5" />Configure CrossData SSO
              </Button>
            )}
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {tools.map((tool) => {
              const selectedMode = toolModes[tool.id] || tool.active_mode || "native";
              const modeInstalled = selectedMode === "docker" ? tool.docker_installed : tool.native_installed;
              const modeRunning = selectedMode === "docker" ? tool.docker_running : tool.native_running;
              const isCrossData = tool.id === "crossdata";
              return (
                <article
                  key={tool.id}
                  className={`flex min-w-0 flex-col justify-between rounded-2xl border p-5 transition-colors hover:border-cyan/40 ${
                    isCrossData
                      ? "md:col-span-2 border-cyan/35 bg-gradient-to-br from-cyan/10 via-card/95 to-primary/10"
                      : "border-border bg-card/90"
                  }`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="font-display text-base font-semibold text-foreground">{tool.name}</h3>
                          {isCrossData && (
                            <Pill tone={tool.sso_ready || tool.running || tool.external_url ? "primary" : "muted"}>
                              <ShieldCheck className="mr-1 inline size-3" />
                              {tool.external_url ? "External SSO" : "AES-256-GCM SSO"}
                            </Pill>
                          )}
                        </div>
                        <p className="mt-0.5 text-xs text-muted-foreground">
                          {tool.engines} ·{" "}
                          {tool.external_url ? (
                            <span className="font-mono text-cyan">{tool.external_url}</span>
                          ) : (
                            <>
                              Port <span className="font-mono text-foreground">{tool.port}</span>
                            </>
                          )}
                        </p>
                      </div>
                      <Pill tone={tool.running || tool.external_url ? "success" : "muted"}>
                        {tool.external_url ? "Connected" : tool.running ? "Running" : tool.installed ? "Stopped" : "Not Installed"}
                      </Pill>
                    </div>
                    <p className="mt-2.5 text-xs leading-relaxed text-muted-foreground">{tool.description}</p>
                    <p className="mt-1.5 font-mono text-[11px] text-muted-foreground">{tool.default_credentials}</p>

                    <div className="mt-4 grid max-w-xs grid-cols-2 gap-1 rounded-lg border border-border bg-background/60 p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setToolModes((m) => ({ ...m, [tool.id]: "native" }))}
                        className={`flex items-center justify-center gap-1 rounded-md py-1.5 font-medium transition ${
                          selectedMode === "native" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                        }`}
                      >
                        <Cpu className="size-3" /> Native {tool.native_installed ? "✓" : ""}
                      </button>
                      <button
                        type="button"
                        onClick={() => setToolModes((m) => ({ ...m, [tool.id]: "docker" }))}
                        className={`flex items-center justify-center gap-1 rounded-md py-1.5 font-medium transition ${
                          selectedMode === "docker" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
                        }`}
                      >
                        <Box className="size-3" /> Docker {tool.docker_installed ? "✓" : ""}
                      </button>
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap gap-2 border-t border-border/80 pt-3.5">
                    {!modeInstalled ? (
                      <Button
                        size="sm"
                        disabled={busyTool === `${tool.id}:install`}
                        onClick={() => handleToolInstall(tool)}
                      >
                        {busyTool === `${tool.id}:install` ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <Download className="mr-1.5 size-3.5" />}
                        Install ({selectedMode === "docker" ? "Docker" : "Native"})
                      </Button>
                    ) : (
                      <>
                        <Button
                          size="sm"
                          variant={modeRunning ? "outline" : "default"}
                          disabled={busyTool === `${tool.id}:start` || busyTool === `${tool.id}:stop`}
                          onClick={() => handleToolControl(tool, modeRunning ? "stop" : "start")}
                        >
                          {modeRunning ? <Square className="mr-1.5 size-3.5" /> : <Play className="mr-1.5 size-3.5" />}
                          {modeRunning ? "Stop" : "Start"}
                        </Button>
                        {(tool.running || tool.external_url) && (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={async () => {
                              if (isCrossData) {
                                const firstSsoDb = liveDbs.find((d) => !d.engine.toLowerCase().includes("sqlite"));
                                if (firstSsoDb) {
                                  await launchDatabaseWebAdmin(firstSsoDb, "crossdata");
                                  return;
                                }
                                window.open(tool.url, "_blank");
                                return;
                              }
                              if (tool.id === "phpmyadmin" && !isSubAccountUser) {
                                const popup = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null;
                                try {
                                  const res = await databaseApi.autoLogin({ engine: "MariaDB", tool: "phpmyadmin" });
                                  openAutoLoginResult(res, popup);
                                  return;
                                } catch {
                                  if (popup) popup.location.href = tool.url;
                                  else window.open(tool.url, "_blank");
                                  return;
                                }
                              }
                              window.open(tool.url, "_blank");
                            }}
                          >
                            <ExternalLink className="mr-1.5 size-3.5" />{isCrossData ? "Open SSO Studio" : "Open UI"}
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="destructive"
                          disabled={busyTool === `${tool.id}:uninstall`}
                          onClick={() => handleToolUninstall(tool)}
                        >
                          <Trash2 className="mr-1.5 size-3.5" />Uninstall
                        </Button>
                      </>
                    )}
                    {isCrossData && !isSubAccountUser && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={openCrossDataSsoModal}
                        title="Configure local or remote CrossData SSO URL & shared secret"
                      >
                        <Settings2 className="mr-1.5 size-3.5" />SSO Settings
                      </Button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </TabsContent>
        <TabsContent value="installation">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-base font-semibold text-foreground">Engine Catalog</h2>
              <p className="text-xs text-muted-foreground">Install or manage SQL, NoSQL, and cache engines in Native OS or Docker mode.</p>
            </div>
            <Pill tone="muted">Native OS &amp; Docker releases</Pill>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {engines.map((engine) => {
              const meta = liveMeta[engine.name.toLowerCase()];
              return (
                <article key={engine.name} className="flex min-w-0 flex-col rounded-xl border border-border bg-card/90 p-5 transition-colors hover:border-cyan/40">
                  <div className="mb-4 flex items-center gap-3">
                    <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-border/80 bg-secondary/40">
                      <SkillIcon name={engineSkillKey(engine.name)} size={26} />
                    </div>
                    <h2 className="font-display text-base font-semibold text-foreground">{engine.name}</h2>
                  </div>
                  <p className="mb-4 mt-2 text-xs text-muted-foreground">{engine.description}</p>
                  <div className="mb-5 flex flex-wrap gap-1.5">
                    <Pill tone={engine.installed ? "success" : "muted"}>
                      {engine.installed ? `Installed${engine.version ? ` · ${engine.version.split("-")[0]}` : ""}` : "Not installed · Available"}
                    </Pill>
                    {isLive && meta?.native_installed && (
                      <Pill tone={meta.native_running ? "success" : "primary"}>
                        <Cpu className="size-3 mr-1 inline" />Native
                      </Pill>
                    )}
                    {isLive && meta?.docker_installed && (
                      <Pill tone={meta.docker_running ? "success" : "primary"}>
                        <Box className="size-3 mr-1 inline" />Docker
                      </Pill>
                    )}
                  </div>
                  <AppVersionActions
                    name={engine.name}
                    versions={engine.versions}
                    allowDocker={meta ? meta.docker_supported : true}
                    installed={engine.installed}
                    nativeInstalled={meta?.native_installed}
                    dockerInstalled={meta?.docker_installed}
                    dockerAvailable={meta?.docker_available ?? true}
                    defaultMode={meta?.active_mode || "native"}
                    installCommand={meta?.install_command}
                    uninstallCommand={meta?.uninstall_command}
                    onInstallPreview={(version, mode) => {
                      if (isTestMode) {
                        setEngines((current) =>
                          current.map((item) =>
                            item.name === engine.name ? { ...item, installed: true, version, mode: mode || "native" } : item
                          )
                        );
                      }
                    }}
                    onInstall={async (version, mode) => {
                      await installEngine(engine.name, mode, version);
                    }}
                    onUninstall={
                      meta?.canonical_name === "sqlite"
                        ? undefined
                        : async (mode) => {
                            await uninstallEngine(engine.name, mode);
                          }
                    }
                  />
                  <Button variant="ghost" size="sm" className="mt-3" disabled={!engine.installed} onClick={() => configure(engine)}>
                    <Settings2 />Configure
                  </Button>
                </article>
              );
            })}
          </div>
        </TabsContent>
        <TabsContent value="backups">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-semibold">Database snapshots</h2>
            <Pill tone={isLive ? "success" : "muted"}>
              {isLive ? `${snapshots.length} host snapshots` : isTestMode ? "No real backup files" : "0 snapshots"}
            </Pill>
          </div>
          <div className="space-y-3">
            {snapshots.map((snapshot) => (
              <article key={snapshot.id} className="flex min-w-0 flex-wrap items-center gap-4 rounded-lg border border-border bg-card p-4">
                <Archive className="size-5 shrink-0 text-warning" />
                <div className="min-w-0 flex-1 basis-40">
                  <h3 className="break-all font-mono text-sm font-semibold">{snapshot.name}</h3>
                  <p className="mt-1 text-xs text-muted-foreground">{snapshot.engine} · {snapshot.size}</p>
                  <p className="mt-2 flex items-center gap-1 text-xs text-muted-foreground">
                    <Clock3 className="size-3" />{snapshot.time}
                  </p>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => { setRestore(snapshot); setConfirmed(false); }}>
                    <RotateCw />Restore
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={async () => {
                      if (isTestMode) {
                        preview("Backup download ready");
                        return;
                      }
                      try {
                        await databaseApi.downloadBackup(snapshot.name);
                        toast.success(`Downloaded ${snapshot.name}`);
                      } catch (e: any) {
                        toast.error(e?.message || "Download failed");
                      }
                    }}
                  >
                    <Download />Download
                  </Button>
                </div>
              </article>
            ))}
            {snapshots.length === 0 && !isTestMode && (
              <div className="rounded-lg border border-dashed border-border py-12 text-center text-sm text-muted-foreground">
                No database backups created yet. Click <strong>Backup</strong> on any database to generate a dump.
              </div>
            )}
          </div>
        </TabsContent>
      </Tabs>

      {/* Engine Configure Dialog */}
      <Dialog open={draft !== undefined} onOpenChange={(open) => { if (!open) setDraft(undefined); }}>
        <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>Configure {draft?.name}</DialogTitle>
            <DialogDescription>Engine connection, memory limits and server config.</DialogDescription>
          </DialogHeader>
          {draft && (
            <Tabs defaultValue="connection">
              <TabsList className="mb-4">
                <TabsTrigger value="connection">Connection</TabsTrigger>
                <TabsTrigger value="performance">Performance</TabsTrigger>
                <TabsTrigger value="config">Config</TabsTrigger>
              </TabsList>
              <TabsContent value="connection" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>Bind address</span>
                  <input aria-label="Bind address" className={inputCls} value={draft.bind} onChange={(e) => setDraft({ ...draft, bind: e.target.value })} />
                </label>
                <label className="block space-y-2 text-sm">
                  <span>Port</span>
                  <input aria-label="Port" type="number" min="1" max="65535" className={inputCls} value={draft.port} onChange={(e) => setDraft({ ...draft, port: e.target.value })} />
                </label>
                <label className="flex items-center justify-between gap-3 text-sm">
                  Start on boot
                  <Switch aria-label="Start on boot" checked={draft.auto} onCheckedChange={(auto) => setDraft({ ...draft, auto })} />
                </label>
              </TabsContent>
              <TabsContent value="performance" className="space-y-4">
                {[
                  { key: "connections" as const, label: "Maximum connections" },
                  { key: "memory" as const, label: "Memory limit (MB)" }
                ].map((field) => (
                  <label key={field.key} className="block space-y-2 text-sm">
                    <span>{field.label}</span>
                    <input aria-label={field.label} type="number" min="1" className={inputCls} value={draft[field.key]} onChange={(e) => setDraft({ ...draft, [field.key]: e.target.value })} />
                  </label>
                ))}
              </TabsContent>
              <TabsContent value="config">
                {!isTestMode && draftConfigPath && (
                  <p className="mb-2 break-all font-mono text-xs text-muted-foreground">{draftConfigPath}</p>
                )}
                <label className="block space-y-2 text-sm">
                  <span>Configuration draft</span>
                  <textarea aria-label="Configuration draft" spellCheck={false} className="min-h-52 w-full rounded-lg border border-input bg-secondary/60 p-3 font-mono text-xs leading-6 outline-none focus:ring-2 focus:ring-ring" value={draft.config} onChange={(e) => setDraft({ ...draft, config: e.target.value })} />
                </label>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-3"
                  onClick={() => {
                    if (isTestMode) {
                      const original = databaseEngineDefaults.find((engine) => engine.name === draft.name);
                      if (original) setDraft({ ...draft, config: original.config });
                    } else {
                      setDraft({ ...draft, config: draftOriginalConfig });
                    }
                  }}
                >
                  <RotateCw />{isTestMode ? "Reset sample" : "Reset defaults"}
                </Button>
              </TabsContent>
              {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
              <div className="mt-6 flex justify-end gap-2 border-t border-border pt-4">
                <Button variant="outline" onClick={() => setDraft(undefined)}>Cancel</Button>
                <Button
                  onClick={async () => {
                    const issue = validateDatabaseEngine(draft);
                    if (issue) { setError(issue); return; }
                    if (isTestMode) {
                      setEngines((current) => current.map((engine) => engine.name === draft.name ? { ...draft } : engine));
                      setDraft(undefined);
                      preview("Engine settings saved");
                      return;
                    }
                    const canon = liveMeta[draft.name.toLowerCase()]?.canonical_name || draft.name.toLowerCase();
                    const parsedPort = Number(draft.port);
                    try {
                      const res = await serviceApi.saveConfig(canon, {
                        ...(Number.isFinite(parsedPort) && parsedPort > 0 ? { default_port: parsedPort } : {}),
                        content: draft.config,
                      });
                      toast.success(res.message || "Engine settings updated");
                      setEngines((current) => current.map((engine) => engine.name === draft.name ? { ...draft } : engine));
                      setDraft(undefined);
                      await loadLiveDatabaseData();
                    } catch (e: any) {
                      setError((e?.detail as any)?.detail || e?.message || "Failed to save engine settings");
                    }
                  }}
                >Save Configuration</Button>
              </div>
            </Tabs>
          )}
        </DialogContent>
      </Dialog>

      {/* Test-mode Details Dialog */}
      <Dialog open={details !== undefined} onOpenChange={(open) => { if (!open) setDetails(undefined); }}>
        <DialogContent className="max-h-[85dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="break-all">{details?.values['name']}</DialogTitle>
            <DialogDescription>Database connection credentials and host address.</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-5">
            {[
              { label: "Engine", value: details?.values['engine'] },
              { label: "Username", value: details?.values['user'] },
              { label: "Host", value: connection?.bind || "127.0.0.1" },
              { label: "Port", value: connection?.port || "5432" }
            ].map((field) => (
              <div key={field.label}>
                <p className="mb-1 text-xs text-muted-foreground">{field.label}</p>
                <p className="break-all font-mono text-sm">{field.value}</p>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap gap-2 border-t border-border pt-4">
            <Button variant="outline" disabled={isTesting} onClick={() => handleTestConnection(connection)}>
              {isTesting ? <Loader2 className="size-4 animate-spin mr-1" /> : <Cable />}
              Test connection
            </Button>
            <Button disabled={isBackingUp} onClick={() => { if (details) backup(details); }}>
              {isBackingUp ? <Loader2 className="size-4 animate-spin mr-1" /> : <Archive />}
              Backup now
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Live Per-DB Credentials & Connection String Modal */}
      <Dialog open={liveDetails !== null} onOpenChange={(open) => { if (!open) setLiveDetails(null); }}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle className="break-all">{liveDetails?.name} — Credentials &amp; Connection String</DialogTitle>
            <DialogDescription>Ready-to-use credentials and URI for your application `.env` config.</DialogDescription>
          </DialogHeader>
          {liveDetails && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <p className="text-xs text-muted-foreground">Engine</p>
                  <p className="font-mono font-semibold">{liveDetails.engine}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Host : Port</p>
                  <p className="font-mono">{liveDetails.port > 0 ? `${liveDetails.host}:${liveDetails.port}` : "Embedded SQLite"}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Username</p>
                  <p className="font-mono">{liveDetails.user}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Password</p>
                  <p className="font-mono">{liveDetails.password || "(none)"}</p>
                </div>
              </div>
              {liveDetails.connection_string && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>Connection String (`DATABASE_URL`)</span>
                    <Button size="sm" variant="ghost" className="h-6 px-2" onClick={() => copyText("Connection String", liveDetails.connection_string!)}>
                      <Copy className="size-3 mr-1" />Copy
                    </Button>
                  </div>
                  <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-md border border-border bg-secondary p-3 font-mono text-xs">
                    {liveDetails.connection_string}
                  </pre>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => copyText(".env snippet", `DATABASE_URL="${liveDetails.connection_string}"`)}
                  >
                    <Copy className="size-3.5 mr-1" />Copy `DATABASE_URL="..."`
                  </Button>
                </div>
              )}
              <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                {!liveDetails.engine.toLowerCase().includes("sqlite") && (
                  <Button
                    variant="default"
                    onClick={() => launchDatabaseWebAdmin(liveDetails, "crossdata")}
                  >
                    <ShieldCheck className="size-4 mr-1" />Connect via CrossData SSO
                  </Button>
                )}
                <Button
                  variant="outline"
                  disabled={isTesting}
                  onClick={() => handleTestConnection({ name: liveDetails.engine, bind: liveDetails.host, port: liveDetails.port })}
                >
                  {isTesting ? <Loader2 className="size-4 animate-spin mr-1" /> : <Cable />}
                  Test Connection
                </Button>
                <Button variant="secondary" disabled={isBackingUp} onClick={() => backupLive(liveDetails.name)}>
                  {isBackingUp ? <Loader2 className="size-4 animate-spin mr-1" /> : <Archive />}
                  Backup Now
                </Button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Create Database Modal */}
      <Dialog open={createDbOpen} onOpenChange={setCreateDbOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Create Database</DialogTitle>
            <DialogDescription>
              Provision a new database, dedicated user credentials, and a ready-to-use connection URI.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateDbSubmit} className="space-y-4">
            <label className="block space-y-1.5 text-sm">
              <span>Database Engine (installed on host)</span>
              <select
                aria-label="Database Engine"
                className={inputCls}
                value={installedCreatableEngines.some((e) => e.name === createDbForm.engine) ? createDbForm.engine : ""}
                disabled={installedCreatableEngines.length === 0}
                onChange={(e) => {
                  setCreateDbForm({
                    ...createDbForm,
                    engine: e.target.value,
                  });
                }}
              >
                {installedCreatableEngines.length === 0 ? (
                  <option value="">No installed database engine detected</option>
                ) : (
                  installedCreatableEngines.map((eng) => {
                    const meta = liveMeta[eng.name.toLowerCase()];
                    const statusLabel = meta?.status === "running" || eng.name === "SQLite" ? "Running" : "Stopped";
                    return (
                      <option key={eng.name} value={eng.name}>
                        {eng.name}{eng.version ? ` (${eng.version})` : ""} · {statusLabel}
                      </option>
                    );
                  })
                )}
              </select>
              {installedCreatableEngines.length === 0 && (
                <p className="text-xs text-warning">
                  {isSubAccountUser
                    ? "No database engine is installed on this host yet. Contact your administrator."
                    : "No database engine is installed yet. Install MariaDB, PostgreSQL, or MongoDB in the Engines tab first."}
                </p>
              )}
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1.5 text-sm">
                <span>New Database Name</span>
                <input
                  required
                  className={inputCls}
                  placeholder="my_app_db"
                  value={createDbForm.name}
                  onChange={(e) => setCreateDbForm({ ...createDbForm, name: e.target.value })}
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>New Username</span>
                <input
                  required
                  className={inputCls}
                  placeholder="app_user"
                  value={createDbForm.user}
                  onChange={(e) => setCreateDbForm({ ...createDbForm, user: e.target.value })}
                />
              </label>
            </div>
            <label className="block space-y-1.5 text-sm">
              <span>User Password</span>
              <input
                type="password"
                className={inputCls}
                placeholder="Password stored & embedded in DB connection string"
                value={createDbForm.password}
                onChange={(e) => setCreateDbForm({ ...createDbForm, password: e.target.value })}
              />
            </label>
            {(createDbForm.engine === "MariaDB" || createDbForm.engine === "PostgreSQL") &&
              !liveMeta[createDbForm.engine.toLowerCase()]?.has_saved_admin_password && (
                isSubAccountUser ? (
                  <p className="rounded-lg border border-warning/40 bg-warning/10 p-2.5 text-xs text-warning">
                    Note: If {createDbForm.engine} requires a root/admin password on this host, your administrator must connect it once via <strong>Databases → Login / SQL Console</strong> (or <strong>Create DB &amp; User</strong>). <strong>SQLite</strong> works immediately without root credentials.
                  </p>
                ) : (
                  <label className="block space-y-1.5 rounded-lg border border-warning/30 bg-warning/5 p-3 text-sm">
                    <span className="text-xs font-medium text-warning">
                      {createDbForm.engine} Server Root Password (optional — saved once for all accounts &amp; sub-accounts)
                    </span>
                    <input
                      type="password"
                      className={inputCls}
                      placeholder={createDbForm.engine === "PostgreSQL" ? "Enter postgres superuser password (if set)" : "Enter existing MariaDB root password (if set)"}
                      value={createDbForm.adminPassword}
                      onChange={(e) => setCreateDbForm({ ...createDbForm, adminPassword: e.target.value })}
                    />
                  </label>
                )
              )}
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setCreateDbOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={isCreatingDb || installedCreatableEngines.length === 0}>
                {isCreatingDb ? <Loader2 className="size-4 animate-spin mr-1" /> : <Plus className="size-4 mr-1" />}
                Create Database &amp; User
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Create Database User Modal */}
      <Dialog open={createUserOpen} onOpenChange={setCreateUserOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Create Database User</DialogTitle>
            <DialogDescription>Provision a database user account and optionally grant privileges to a specific database.</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateUserSubmit} className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1.5 text-sm">
                <span>Engine (installed)</span>
                <select
                  className={inputCls}
                  value={installedUserEngines.some((e) => e.name === createUserForm.engine) ? createUserForm.engine : ""}
                  disabled={installedUserEngines.length === 0}
                  onChange={(e) =>
                    setCreateUserForm({
                      ...createUserForm,
                      engine: e.target.value,
                    })
                  }
                >
                  {installedUserEngines.length === 0 ? (
                    <option value="">No SQL engine installed</option>
                  ) : (
                    installedUserEngines.map((eng) => (
                      <option key={eng.name} value={eng.name}>
                        {eng.name}{eng.version ? ` (${eng.version})` : ""}
                      </option>
                    ))
                  )}
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Grant on Database (optional)</span>
                <input
                  className={inputCls}
                  placeholder="All databases (*.*)"
                  value={createUserForm.grantDatabase}
                  onChange={(e) => setCreateUserForm({ ...createUserForm, grantDatabase: e.target.value })}
                />
              </label>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1.5 text-sm">
                <span>Username</span>
                <input
                  required
                  className={inputCls}
                  placeholder="dev_user"
                  value={createUserForm.username}
                  onChange={(e) => setCreateUserForm({ ...createUserForm, username: e.target.value })}
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Password</span>
                <input
                  required
                  type="password"
                  className={inputCls}
                  value={createUserForm.password}
                  onChange={(e) => setCreateUserForm({ ...createUserForm, password: e.target.value })}
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setCreateUserOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={isCreatingUser || installedUserEngines.length === 0}>
                {isCreatingUser ? <Loader2 className="size-4 animate-spin mr-1" /> : <UserPlus className="size-4 mr-1" />}
                Create User
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Change Password Modal */}
      <Dialog open={changePwTarget !== null} onOpenChange={(open) => { if (!open) setChangePwTarget(null); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Update Password — {changePwTarget?.username}</DialogTitle>
            <DialogDescription>Runs `ALTER USER` on {changePwTarget?.engine} and updates saved connection strings.</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleUpdatePasswordSubmit} className="space-y-4">
            <label className="block space-y-1.5 text-sm">
              <span>New Password</span>
              <input
                required
                type="password"
                className={inputCls}
                value={changePwForm.newPassword}
                onChange={(e) => setChangePwForm({ newPassword: e.target.value })}
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setChangePwTarget(null)}>Cancel</Button>
              <Button type="submit" disabled={isUpdatingPw}>
                {isUpdatingPw ? <Loader2 className="size-4 animate-spin mr-1" /> : <KeyRound className="size-4 mr-1" />}
                Save Password
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete Real Database Modal */}
      <Dialog open={deleteTarget !== null} onOpenChange={(open) => { if (!open) setDeleteTarget(null); }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Delete database {deleteTarget?.name}?</DialogTitle>
            <DialogDescription>
              This runs `DROP DATABASE` on {deleteTarget?.engine} and permanently deletes its data.
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="destructive" onClick={() => { if (deleteTarget) handleDeleteLiveDb(deleteTarget); }}>
              <Trash2 className="size-4 mr-1" />Delete Database
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Live Database Table / Collection Explorer & Query Console */}
      <Dialog open={loginModalOpen} onOpenChange={setLoginModalOpen}>
        <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Table2 className="size-5 text-cyan" />
              Database Table / Collection Explorer &amp; Query Console
            </DialogTitle>
            <DialogDescription>
              Inspect tables, MongoDB collections, and Redis keys — or run live SQL / MongoDB / Redis queries directly.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleLiveLogin} className="grid grid-cols-2 gap-3 sm:grid-cols-6">
            <select
              className={`${inputCls} col-span-2`}
              value={installedSqlEngines.some((e) => e.name === loginForm.engine) ? loginForm.engine : ""}
              disabled={installedSqlEngines.length === 0}
              onChange={(e) => {
                const eng = e.target.value;
                setLoginForm({
                  ...loginForm,
                  engine: eng,
                  port:
                    eng === "PostgreSQL"
                      ? "5432"
                      : eng === "MongoDB"
                      ? "27017"
                      : eng === "Redis"
                      ? "6379"
                      : eng === "SQLite"
                      ? "0"
                      : "3306",
                  username:
                    eng === "PostgreSQL"
                      ? "postgres"
                      : eng === "MongoDB"
                      ? "admin"
                      : eng === "Redis"
                      ? "default"
                      : eng === "SQLite"
                      ? "local"
                      : "root",
                });
                setSessionConnected(false);
                setSessionTables([]);
                setSelectedTable("");
                setSqlResult(null);
              }}
            >
              {installedSqlEngines.length === 0 ? (
                <option value="">No database engine installed</option>
              ) : (
                installedSqlEngines.map((eng) => (
                  <option key={eng.name} value={eng.name}>
                    {eng.name === "MariaDB" ? "MariaDB / MySQL" : eng.name}
                  </option>
                ))
              )}
            </select>
            <input
              className={`${inputCls} col-span-1 sm:col-span-2`}
              placeholder="Host (127.0.0.1)"
              value={loginForm.host}
              onChange={(e) => setLoginForm({ ...loginForm, host: e.target.value })}
            />
            <input
              className={`${inputCls} col-span-1 sm:col-span-2`}
              placeholder="Port"
              value={loginForm.port}
              onChange={(e) => setLoginForm({ ...loginForm, port: e.target.value })}
            />
            <input
              className={`${inputCls} col-span-1 sm:col-span-2`}
              placeholder="Username"
              value={loginForm.username}
              onChange={(e) => setLoginForm({ ...loginForm, username: e.target.value })}
            />
            <input
              type="password"
              className={`${inputCls} col-span-1 sm:col-span-2`}
              placeholder="Password"
              value={loginForm.password}
              onChange={(e) => setLoginForm({ ...loginForm, password: e.target.value })}
            />
            <input
              className={`${inputCls} col-span-1 sm:col-span-1`}
              placeholder="Database"
              value={loginForm.database}
              onChange={(e) => setLoginForm({ ...loginForm, database: e.target.value })}
            />
            <Button type="submit" className="col-span-1">
              <KeyRound className="size-4 mr-1" />Connect
            </Button>
          </form>

          {sessionConnected && (
            <div className="space-y-4 border-t border-border pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <Pill tone="success">Connected ({loginForm.engine} {sessionVersion})</Pill>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-muted-foreground">Database:</span>
                  {sessionDatabases.map((dbName) => (
                    <button
                      key={dbName}
                      type="button"
                      onClick={() => {
                        const nextForm = { ...loginForm, database: dbName };
                        setLoginForm(nextForm);
                        void refreshTablesForDb(nextForm, dbName);
                      }}
                      className={`rounded px-2 py-0.5 font-mono text-xs border ${
                        loginForm.database === dbName
                          ? "border-cyan bg-cyan/15 text-cyan"
                          : "border-border text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {dbName}
                    </button>
                  ))}
                </div>
              </div>

              {/* Tables / Collections / Keys Browser */}
              <div className="rounded-xl border border-border bg-secondary/20 p-3">
                <div className="mb-2 flex items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-foreground">
                    {loginForm.engine.toLowerCase().includes("mongo")
                      ? `Collections in "${loginForm.database || "default"}"`
                      : loginForm.engine.toLowerCase().includes("redis")
                      ? "Redis Keys"
                      : `Tables in "${loginForm.database || "default"}"`}{" "}
                    <span className="font-mono text-muted-foreground">({sessionTables.length})</span>
                  </span>
                  <div className="flex items-center gap-1.5">
                    {!loginForm.engine.toLowerCase().includes("sqlite") && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-6 px-2 text-[11px]"
                        onClick={() => {
                          const parsedPort = Number(loginForm.port);
                          void launchDatabaseWebAdmin(
                            {
                              engine: loginForm.engine,
                              name: loginForm.database,
                              host: loginForm.host,
                              ...(Number.isFinite(parsedPort) && parsedPort > 0 ? { port: parsedPort } : {}),
                              user: loginForm.username,
                            },
                            "crossdata"
                          );
                        }}
                      >
                        <ShieldCheck className="mr-1 size-3 text-cyan" />Open Full Editor in CrossData SSO
                      </Button>
                    )}
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-6 px-2 text-[11px]"
                      disabled={isLoadingTables}
                      onClick={() => void refreshTablesForDb(loginForm, loginForm.database)}
                    >
                      <RefreshCw className={`mr-1 size-3 ${isLoadingTables ? "animate-spin" : ""}`} />Refresh
                    </Button>
                  </div>
                </div>
                {sessionTables.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    No {loginForm.engine.toLowerCase().includes("mongo") ? "collections" : loginForm.engine.toLowerCase().includes("redis") ? "keys" : "tables"} found in this database yet.
                  </p>
                ) : (
                  <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto">
                    {sessionTables.map((tbl) => (
                      <button
                        key={tbl}
                        type="button"
                        onClick={() => {
                          setSelectedTable(tbl);
                          const q = previewQueryForObject(loginForm.engine, tbl);
                          setSqlText(q);
                          void runQueryWithParams(loginForm, q, true);
                        }}
                        className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-xs transition ${
                          selectedTable === tbl
                            ? "border-cyan bg-cyan/15 text-cyan"
                            : "border-border bg-card/70 text-foreground hover:border-cyan/40"
                        }`}
                      >
                        <Table2 className="size-3 opacity-70" />
                        {tbl}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <textarea
                rows={4}
                spellCheck={false}
                className="w-full rounded-lg border border-input bg-secondary/60 p-3 font-mono text-xs leading-6 outline-none focus:ring-2 focus:ring-ring"
                value={sqlText}
                onChange={(e) => setSqlText(e.target.value)}
                placeholder={
                  loginForm.engine.toLowerCase().includes("mongo")
                    ? "Enter MongoDB query (e.g. db.getCollection('_init').find().limit(50).toArray())"
                    : loginForm.engine.toLowerCase().includes("redis")
                    ? "Enter Redis command (e.g. KEYS * or GET my_key)"
                    : "Enter SQL query (e.g. SHOW TABLES; or SELECT * FROM users LIMIT 50;)"
                }
              />
              <div className="flex items-center justify-between">
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => setCreateDbOpen(true)}>
                    <Plus className="size-3.5 mr-1" />New DB &amp; User
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setCreateUserOpen(true)}>
                    <UserPlus className="size-3.5 mr-1" />New User
                  </Button>
                </div>
                <Button size="sm" disabled={isRunningSql || !sqlText.trim()} onClick={handleRunSql}>
                  {isRunningSql ? <Loader2 className="size-3.5 animate-spin mr-1" /> : <Play className="size-3.5 mr-1" />}
                  {loginForm.engine.toLowerCase().includes("mongo")
                    ? "Run Mongo Query"
                    : loginForm.engine.toLowerCase().includes("redis")
                    ? "Run Redis Cmd"
                    : "Run SQL"}
                </Button>
              </div>
              {sqlResult && (
                <div className="max-h-64 overflow-auto rounded-lg border border-border bg-secondary/30 p-3 text-xs font-mono">
                  {sqlResult.columns.length > 0 ? (
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-border text-cyan">
                          {sqlResult.columns.map((c, idx) => (
                            <th key={idx} className="px-2 py-1">{c}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {sqlResult.rows.map((r, rIdx) => (
                          <tr key={rIdx} className="border-b border-border/40">
                            {r.map((cell, cIdx) => (
                              <td key={cIdx} className="px-2 py-1">{cell}</td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <p className="text-success">{sqlResult.message}</p>
                  )}
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

      <Dialog open={restore !== undefined} onOpenChange={(open) => { if (!open) { setRestore(undefined); setConfirmed(false); } }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{isTestMode ? "Restore database preview?" : `Restore ${restore?.name}?`}</DialogTitle>
            <DialogDescription className="break-all">
              {isTestMode ? `${restore?.name} · Snapshot verification before rollback.` : `Executes SQL restore from ${restore?.name} into ${restore?.database_name || restore?.engine}.`}
            </DialogDescription>
          </DialogHeader>
          <label className="flex items-center gap-3 text-sm">
            <input aria-label="Confirm restore preview" type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            {isTestMode ? "I understand this is a preview only." : "I understand restoring overwrites current database state."}
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRestore(undefined)}>Cancel</Button>
            <Button
              disabled={!confirmed || isRestoring}
              onClick={async () => {
                if (!restore) return;
                if (isTestMode) {
                  preview(`Restore preview: ${restore.name}`);
                  setRestore(undefined);
                  setConfirmed(false);
                  return;
                }
                setIsRestoring(true);
                try {
                  const res = await databaseApi.restoreBackup(restore.name);
                  toast.success(res.message);
                  setRestore(undefined);
                  setConfirmed(false);
                  loadLiveDatabaseData();
                } catch (e: any) {
                  toast.error((e?.detail as any)?.detail || e?.message || "Restore failed");
                } finally {
                  setIsRestoring(false);
                }
              }}
            >
              {isRestoring ? <Loader2 className="size-4 animate-spin mr-1" /> : <RotateCw />}
              {isTestMode ? "Restore preview" : "Restore Snapshot"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
      {/* CrossData (cross-db) SSO Configuration Modal */}
      <Dialog open={ssoModalOpen} onOpenChange={setSsoModalOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <ShieldCheck className="size-5 text-cyan" />
              CrossData SSO Configuration
            </DialogTitle>
            <DialogDescription>
              Use your 1-click locally installed CrossData instance or connect an external CrossData server using a shared AES-256-GCM <span className="font-mono">SSO_SECRET</span>.
            </DialogDescription>
          </DialogHeader>
          {ssoLoading ? (
            <div className="flex items-center justify-center py-8 text-sm text-muted-foreground">
              <Loader2 className="mr-2 size-4 animate-spin" />Loading SSO settings…
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSaveCrossDataSso(false);
              }}
              className="space-y-4"
            >
              <label className="block space-y-1.5 text-sm">
                <span>External CrossData URL (optional)</span>
                <input
                  className={inputCls}
                  placeholder="Leave blank to use local 1-click CrossData (e.g. https://db.yourdomain.com)"
                  value={ssoForm.external_url}
                  onChange={(e) => setSsoForm({ ...ssoForm, external_url: e.target.value })}
                />
                <p className="text-xs text-muted-foreground">
                  When blank, CrossPanel launches SSO against your local CrossData installation on the configured port.
                </p>
              </label>

              <div className="space-y-1.5 text-sm">
                <div className="flex items-center justify-between">
                  <span>Shared <code className="font-mono text-xs">SSO_SECRET</code> (≥ 16 chars)</span>
                  <div className="flex items-center gap-1.5">
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-6 px-2 text-xs"
                      onClick={() => setSsoSecretVisible((v) => !v)}
                    >
                      {ssoSecretVisible ? <EyeOff className="size-3 mr-1" /> : <Eye className="size-3 mr-1" />}
                      {ssoSecretVisible ? "Hide" : "Reveal"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-6 px-2 text-xs"
                      onClick={() => copyText("CrossData SSO_SECRET", ssoForm.sso_secret)}
                    >
                      <Copy className="size-3 mr-1" />Copy
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="h-6 px-2 text-xs"
                      disabled={ssoSaving}
                      onClick={() => handleSaveCrossDataSso(true)}
                    >
                      <RotateCw className="size-3 mr-1" />Rotate
                    </Button>
                  </div>
                </div>
                <input
                  required
                  type={ssoSecretVisible ? "text" : "password"}
                  minLength={16}
                  className={`${inputCls} font-mono text-xs`}
                  value={ssoForm.sso_secret}
                  onChange={(e) => setSsoForm({ ...ssoForm, sso_secret: e.target.value })}
                />
                <p className="text-xs text-muted-foreground">
                  Must match <code className="font-mono">SSO_SECRET</code> on your CrossData server (<code className="font-mono">AUTH_MODE=sso</code>). Local installs sync this automatically.
                </p>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1.5 text-sm">
                  <span>Local Port</span>
                  <input
                    type="number"
                    min={1}
                    max={65535}
                    className={inputCls}
                    value={ssoForm.port}
                    onChange={(e) => setSsoForm({ ...ssoForm, port: e.target.value })}
                  />
                </label>
                <label className="block space-y-1.5 text-sm">
                  <span>Display Brand Name</span>
                  <input
                    className={inputCls}
                    placeholder="CrossData"
                    value={ssoForm.app_name}
                    onChange={(e) => setSsoForm({ ...ssoForm, app_name: e.target.value })}
                  />
                </label>
              </div>

              <label className="block space-y-1.5 text-sm">
                <span>Extra Allowed Hosts (comma-separated, optional)</span>
                <input
                  className={`${inputCls} font-mono text-xs`}
                  placeholder="db.example.com, *.example.com"
                  value={ssoForm.allowed_hosts}
                  onChange={(e) => setSsoForm({ ...ssoForm, allowed_hosts: e.target.value })}
                />
                <p className="text-xs text-muted-foreground">
                  Localhost, 127.0.0.1, and your server&apos;s LAN IP are included automatically.
                </p>
              </label>

              <label className="block space-y-1.5 text-sm">
                <span>Default Return URL (optional)</span>
                <input
                  className={inputCls}
                  placeholder="Defaults to current CrossPanel Databases page"
                  value={ssoForm.return_url}
                  onChange={(e) => setSsoForm({ ...ssoForm, return_url: e.target.value })}
                />
              </label>

              <div className="flex justify-end gap-2 border-t border-border pt-4">
                <Button type="button" variant="outline" onClick={() => setSsoModalOpen(false)}>Cancel</Button>
                <Button type="submit" disabled={ssoSaving}>
                  {ssoSaving ? <Loader2 className="size-4 animate-spin mr-1" /> : <ShieldCheck className="size-4 mr-1" />}
                  Save SSO Settings
                </Button>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>

      <Dialog
        open={pkgTerminal !== undefined}
        onOpenChange={(open) => {
          if (!open) {
            setPkgTerminal(undefined);
            loadLiveDatabaseData();
          }
        }}
      >
        <DialogContent className="max-h-[92dvh] sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <SquareTerminal className="size-5 text-cyan" />
              {pkgTerminal?.title}
            </DialogTitle>
            <DialogDescription className="break-all font-mono text-xs">
              {pkgTerminal?.command}
            </DialogDescription>
          </DialogHeader>
          <div className="h-[55vh] w-full overflow-hidden rounded-lg border border-border bg-[#0B0F19]">
            {pkgTerminal && <XTermTerminal active={true} initialCommand={pkgTerminal.command} />}
          </div>
          <div className="flex justify-end">
            <Button
              onClick={() => {
                setPkgTerminal(undefined);
                loadLiveDatabaseData();
              }}
            >
              Done &amp; Refresh Status
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
