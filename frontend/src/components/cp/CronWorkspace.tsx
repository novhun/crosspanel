import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import {
  Activity,
  Bell,
  CalendarClock,
  CheckCircle2,
  Clock,
  Code2,
  Copy,
  Cpu,
  Database,
  Download,
  ExternalLink,
  FileCode2,
  FlaskConical,
  FolderArchive,
  Globe,
  History,
  Loader2,
  Monitor,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Send,
  Server,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { confirmAction } from "./ConfirmActionDialog";
import {
  cronApi,
  type CronChatOpsChannel,
  type CronChatOpsSettings,
  type CronExecutionLogRecord,
  type CronNativeJob,
  type CronNativeResponse,
  type CronOsInfo,
  type CronOverviewResponse,
  type CronScriptRecord,
  type CronStorageDestination,
  type CronTaskPayload,
  type CronTaskRecord,
} from "@/api/cron.api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";
import { PageHeader, Panel, Pill, inputCls } from "./ui";
import {
  buildCronExpressionsLocal,
  cronPresets,
  cronTimezones,
  cycles,
  initialTasks,
  newTask,
  parseTaskImport,
  prohibitedCommands,
  scheduleLabel,
  shellOptions,
  taskTypes,
  validateTask,
  type CronTask,
  type CronTaskType,
  type Cycle,
  type NotifyMode,
  type ShellOption,
} from "./cron-data";

const isTestMode = import.meta.env.MODE === "test";

function formatOsLabel(hostOs?: string): string {
  if (hostOs === "mac") return "macOS";
  if (hostOs === "windows") return "Windows";
  if (hostOs === "linux") return "Linux";
  return hostOs || "Unknown OS";
}

function isScriptCompatibleWithOs(osCompat: string, hostOs?: string): boolean {
  const target = (osCompat || "all").toLowerCase();
  const host = (hostOs || "").toLowerCase();
  if (!host || target === "all") return true;
  if (target === "unix") return host === "linux" || host === "mac";
  return target === host;
}

function formatTimestamp(iso?: string | null): string {
  if (!iso) return "Never";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
  } catch {
    return iso;
  }
}

function statusTone(status?: string): "success" | "danger" | "warning" | "muted" | "primary" {
  const up = (status || "").toUpperCase();
  if (up === "SUCCESS") return "success";
  if (up === "FAILED" || up === "TIMEOUT" || up === "ERROR") return "danger";
  if (up === "RUNNING") return "primary";
  if (up === "READY") return "muted";
  return "warning";
}

function taskTypeIcon(type: string) {
  switch (type) {
    case "URL Request":
      return <Globe className="h-4 w-4 text-cyan" />;
    case "Backup Directory":
      return <FolderArchive className="h-4 w-4 text-cyan" />;
    case "Backup Database":
      return <Database className="h-4 w-4 text-cyan" />;
    case "Log Cleanup":
      return <Trash2 className="h-4 w-4 text-cyan" />;
    case "Custom Cron":
      return <CalendarClock className="h-4 w-4 text-cyan" />;
    default:
      return <Terminal className="h-4 w-4 text-cyan" />;
  }
}

function toRecordFromLocal(task: CronTask): CronTaskRecord {
  const exprs = buildCronExpressionsLocal(task);
  return {
    id: task.id,
    name: task.name,
    type: task.type,
    task_type: task.type,
    cycle: task.cycle,
    times: task.times,
    day: task.day,
    schedule: exprs[0] || "30 1 * * *",
    cron_expression: exprs.join("; "),
    cron_expressions: exprs,
    schedule_label: scheduleLabel(task),
    user: task.user,
    timezone: task.timezone,
    shell: task.shell || "auto",
    working_dir: task.working_dir || "",
    script: task.script,
    command: task.script,
    category: task.category || "maintenance",
    timeout_seconds: task.timeout_seconds ?? 300,
    max_retries: task.max_retries ?? 0,
    enabled: task.enabled,
    sync_os: Boolean(task.sync_os),
    os_sync_backend: "",
    os_sync_ref: "",
    os_sync_status: "panel_only",
    os_sync_error: "",
    notify_chatops: Boolean(task.notify_chatops),
    notify_on: task.notify_on || "failure",
    notify_channels: task.notify_channels || [],
    target_url: task.target_url || "",
    http_method: task.http_method || "GET",
    http_headers: task.http_headers || {},
    http_body: task.http_body || "",
    target_path: task.target_path || "",
    backup_dest: task.backup_dest || "",
    backup_storage_id: task.backup_storage_id ?? null,
    backup_remote_path: task.backup_remote_path || "",
    retention_count: task.retention_count ?? 7,
    run_count: 0,
    last_run: null,
    last_status: "READY",
    last_output: "",
    last_duration_ms: 0,
    last_exit_code: null,
    next_run: null,
    upcoming_runs: [],
    created_at: null,
    updated_at: null,
  };
}

const DEFAULT_SCRIPT_FORM = {
  id: 0,
  name: "",
  description: "",
  content: "",
  shell: "auto" as ShellOption,
  os_compat: "all",
  category: "maintenance",
  enabled: true,
};

const DEFAULT_CHATOPS_CFG: CronChatOpsSettings = {
  enabled: false,
  default_notify_on: "failure",
  channels: [],
  include_output: true,
  output_max_chars: 600,
  notify_manual_runs: true,
  message_prefix: "[CrossPanel Cron]",
};

export function CronWorkspace() {
  const [tab, setTab] = useState("scheduling");
  const [loading, setLoading] = useState(!isTestMode);
  const [refreshing, setRefreshing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [syncingAll, setSyncingAll] = useState(false);
  const [runningTaskId, setRunningTaskId] = useState<number | null>(null);
  const [testingForm, setTestingForm] = useState<"run" | "dry" | null>(null);
  const [runningScriptId, setRunningScriptId] = useState<number | null>(null);
  const [testingScriptModal, setTestingScriptModal] = useState(false);

  const [osInfo, setOsInfo] = useState<CronOsInfo | null>(null);
  const [tasks, setTasks] = useState<CronTaskRecord[]>(() => (isTestMode ? initialTasks.map(toRecordFromLocal) : []));
  const [scripts, setScripts] = useState<CronScriptRecord[]>([]);
  const [logs, setLogs] = useState<CronExecutionLogRecord[]>([]);
  const [nativeData, setNativeData] = useState<CronNativeResponse | null>(null);
  const [loadingNative, setLoadingNative] = useState(false);

  // ChatOps settings & channels state
  const [chatopsSettings, setChatopsSettings] = useState<CronChatOpsSettings>(DEFAULT_CHATOPS_CFG);
  const [chatopsChannels, setChatopsChannels] = useState<CronChatOpsChannel[]>([]);
  const [storageDestinations, setStorageDestinations] = useState<CronStorageDestination[]>([]);
  const [savingChatops, setSavingChatops] = useState(false);
  const [testingChatops, setTestingChatops] = useState(false);
  const [chatopsTestMsg, setChatopsTestMsg] = useState("");
  const [syncingScripts, setSyncingScripts] = useState(false);

  // Task form state
  const [form, setForm] = useState<CronTask>(() => newTask());
  const [headersDraft, setHeadersDraft] = useState("");
  const [editing, setEditing] = useState<number | undefined>();
  const [error, setError] = useState("");
  const [upcomingPreview, setUpcomingPreview] = useState<string[]>([]);

  // Filters
  const [query, setQuery] = useState("");
  const [cycleFilter, setCycleFilter] = useState("All cycles");
  const [statusFilter, setStatusFilter] = useState("All");
  const [logTaskFilter, setLogTaskFilter] = useState<string>("all");
  const [logStatusFilter, setLogStatusFilter] = useState<string>("ALL");
  const [scriptShellFilter, setScriptShellFilter] = useState<string>("all");
  const [scriptCatFilter, setScriptCatFilter] = useState<string>("all");
  const [scriptQuery, setScriptQuery] = useState("");

  // Dialogs
  const [pickerOpen, setPickerOpen] = useState(false);
  const [removing, setRemoving] = useState<CronTaskRecord | undefined>();
  const [activeLog, setActiveLog] = useState<CronExecutionLogRecord | undefined>();
  const [scriptModalOpen, setScriptModalOpen] = useState(false);
  const [scriptForm, setScriptForm] = useState(DEFAULT_SCRIPT_FORM);
  const [savingScript, setSavingScript] = useState(false);

  const fileInput = useRef<HTMLInputElement>(null);
  const formSection = useRef<HTMLElement>(null);

  const loadOverview = useCallback(async (silent = false) => {
    if (isTestMode) return;
    if (!silent) setRefreshing(true);
    try {
      const data: CronOverviewResponse = await cronApi.getOverview();
      setOsInfo(data.os_info);
      setTasks(data.tasks || []);
      setScripts(data.scripts || []);
      setLogs(data.logs || []);
      if (data.chatops) {
        setChatopsSettings({ ...DEFAULT_CHATOPS_CFG, ...data.chatops.settings });
        setChatopsChannels(data.chatops.channels || []);
      }
      if (Array.isArray(data.storage_destinations)) {
        setStorageDestinations(data.storage_destinations);
      }
      setForm((prev) =>
        prev.id === 0 && !prev.name && prev.user === "root" && data.os_info?.current_user
          ? { ...prev, user: data.os_info.current_user }
          : prev,
      );
    } catch (cause) {
      if (!silent) {
        toast.error("Failed to load Cron workspace", {
          description: cause instanceof Error ? cause.message : "Backend API unreachable",
        });
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  const loadNativeJobs = useCallback(async () => {
    if (isTestMode) return;
    setLoadingNative(true);
    try {
      const res = await cronApi.getNativeJobs();
      setNativeData(res);
    } catch (cause) {
      toast.error("Failed to read host OS scheduler", {
        description: cause instanceof Error ? cause.message : "Unable to inspect native jobs",
      });
    } finally {
      setLoadingNative(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview(false);
  }, [loadOverview]);

  useEffect(() => {
    if (tab === "native" && !nativeData && !isTestMode) {
      void loadNativeJobs();
    }
  }, [tab, nativeData, loadNativeJobs]);

  useCrossPanelSync((sig) => {
    if (!sig || sig.entity === "cron" || sig.entity === "focus") {
      void loadOverview(true);
    }
  });

  // Debounced schedule preview from backend
  useEffect(() => {
    if (isTestMode) return;
    const timer = window.setTimeout(async () => {
      try {
        const res = await cronApi.previewSchedule({
          cycle: form.cycle,
          times: form.times,
          day: form.day,
          cron_expression: form.cron_expression || "",
          timezone: form.timezone,
          count: 4,
        });
        setUpcomingPreview(res.upcoming_runs || []);
      } catch {
        setUpcomingPreview([]);
      }
    }, 220);
    return () => window.clearTimeout(timer);
  }, [form.cycle, form.times, form.day, form.cron_expression, form.timezone]);

  const defaultUser = osInfo?.current_user || "root";

  const resetForm = useCallback(() => {
    setForm(newTask(defaultUser));
    setHeadersDraft("");
    setEditing(undefined);
    setError("");
  }, [defaultUser]);

  const stats = useMemo(() => {
    const enabled = tasks.filter((t) => t.enabled).length;
    const osSynced = tasks.filter((t) => t.sync_os && t.os_sync_status === "synced").length;
    const failed = tasks.filter((t) => ["FAILED", "TIMEOUT"].includes((t.last_status || "").toUpperCase())).length;
    const totalRuns = tasks.reduce((acc, t) => acc + (t.run_count || 0), 0);
    return { total: tasks.length, enabled, paused: tasks.length - enabled, osSynced, failed, totalRuns };
  }, [tasks]);

  const visibleTasks = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tasks.filter((task) => {
      const matchesQ =
        !q ||
        task.name.toLowerCase().includes(q) ||
        (task.script || "").toLowerCase().includes(q) ||
        (task.cron_expression || "").toLowerCase().includes(q) ||
        (task.type || "").toLowerCase().includes(q);
      const matchesCycle = cycleFilter === "All cycles" || task.cycle === cycleFilter;
      const matchesStatus =
        statusFilter === "All" ||
        (statusFilter === "Enabled" && task.enabled) ||
        (statusFilter === "Paused" && !task.enabled) ||
        (statusFilter === "OS Synced" && task.sync_os && task.os_sync_status === "synced") ||
        (statusFilter === "Failed" && ["FAILED", "TIMEOUT"].includes((task.last_status || "").toUpperCase()));
      return matchesQ && matchesCycle && matchesStatus;
    });
  }, [tasks, query, cycleFilter, statusFilter]);

  const visibleLogs = useMemo(() => {
    return logs.filter((log) => {
      const matchTask = logTaskFilter === "all" || String(log.task_id) === logTaskFilter;
      const matchStatus = logStatusFilter === "ALL" || log.status.toUpperCase() === logStatusFilter;
      return matchTask && matchStatus;
    });
  }, [logs, logTaskFilter, logStatusFilter]);

  const compatibleScripts = useMemo(() => {
    return scripts.filter(
      (s) => s.compatible_with_host !== false && isScriptCompatibleWithOs(s.os_compat, osInfo?.host_os),
    );
  }, [scripts, osInfo?.host_os]);

  const visibleScripts = useMemo(() => {
    const q = scriptQuery.trim().toLowerCase();
    return compatibleScripts.filter((s) => {
      const matchShell = scriptShellFilter === "all" || s.shell === scriptShellFilter;
      const matchCat = scriptCatFilter === "all" || (s.category || "maintenance") === scriptCatFilter;
      const matchQ =
        !q ||
        s.name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.content.toLowerCase().includes(q);
      return matchShell && matchCat && matchQ;
    });
  }, [compatibleScripts, scriptShellFilter, scriptCatFilter, scriptQuery]);

  async function handleSaveTask(event: FormEvent) {
    event.preventDefault();
    const invalid = validateTask(form);
    if (invalid) {
      setError(invalid);
      return;
    }

    let parsedHeaders: Record<string, string> = {};
    if (form.type === "URL Request" && headersDraft.trim()) {
      try {
        const obj = JSON.parse(headersDraft);
        if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
          setError("HTTP headers must be a valid JSON object (e.g. {\"Authorization\": \"Bearer ...\"}).");
          return;
        }
        parsedHeaders = obj as Record<string, string>;
      } catch {
        setError("HTTP headers must be valid JSON.");
        return;
      }
    }

    const payload: CronTaskPayload = {
      name: form.name.trim(),
      type: form.type,
      cycle: form.cycle,
      times: form.times,
      day: form.day,
      cron_expression: form.cycle === "Custom" ? form.cron_expression || "" : "",
      user: form.user.trim() || defaultUser,
      timezone: form.timezone,
      shell: form.shell || "auto",
      working_dir: form.working_dir || "",
      script: form.script,
      category: form.category || "maintenance",
      timeout_seconds: form.timeout_seconds ?? 300,
      max_retries: form.max_retries ?? 0,
      enabled: form.enabled,
      sync_os: Boolean(form.sync_os),
      notify_chatops: Boolean(form.notify_chatops),
      notify_on: form.notify_on || "failure",
      notify_channels: form.notify_channels || [],
      target_url: form.target_url || "",
      http_method: form.http_method || "GET",
      http_headers: parsedHeaders,
      http_body: form.http_body || "",
      target_path: form.target_path || "",
      backup_dest: form.backup_dest || "",
      backup_storage_id: form.backup_storage_id ?? null,
      backup_remote_path: form.backup_remote_path || "",
      retention_count: form.retention_count ?? 7,
    };

    if (isTestMode) {
      const localRec = toRecordFromLocal({ ...form, id: editing ?? Date.now() });
      setTasks((cur) => (editing === undefined ? [localRec, ...cur] : cur.map((t) => (t.id === editing ? localRec : t))));
      toast(editing === undefined ? "Task created" : "Task updated");
      resetForm();
      return;
    }

    setSaving(true);
    setError("");
    try {
      const res = editing === undefined ? await cronApi.createTask(payload) : await cronApi.updateTask(editing, payload);
      setTasks((cur) => (editing === undefined ? [res.task, ...cur] : cur.map((t) => (t.id === res.task.id ? res.task : t))));
      broadcastSync("cron", editing === undefined ? "create" : "update");
      const syncNote = res.os_sync?.message ? ` · ${res.os_sync.message}` : "";
      toast.success(editing === undefined ? `Created task "${res.task.name}"` : `Updated task "${res.task.name}"`, {
        description: `${res.task.schedule_label}${syncNote}`,
      });
      resetForm();
    } catch (cause) {
      const msg = cause instanceof Error ? cause.message : "Failed to save cron task.";
      setError(msg);
      toast.error(msg);
    } finally {
      setSaving(false);
    }
  }

  async function handleRunNow(task: CronTaskRecord) {
    const confirmed = await confirmAction({
      title: `Execute Scheduled Task "${task.name}" Now?`,
      description: `Confirm immediately running cron task "${task.name}" (${task.type}) outside its normal schedule.`,
      target: `${task.name} (${task.type})`,
      category: "Scheduled Job Execution",
      impact: "The configured command, script, backup, or HTTP webhook will execute live on this server immediately.",
      tone: "warning",
      confirmLabel: "Yes, Run Task Now",
    });
    if (!confirmed) return;
    if (isTestMode) {
      toast(`Executed ${task.name}`);
      return;
    }
    setRunningTaskId(task.id);
    try {
      const res = await cronApi.runTask(task.id);
      if (res.task) {
        setTasks((cur) => cur.map((t) => (t.id === res.task.id ? res.task : t)));
      }
      if (res.log) {
        setLogs((cur) => [res.log, ...cur]);
        setActiveLog(res.log);
      }
      broadcastSync("cron", "run");
      const chatNote = res.chatops?.message ? ` · ChatOps: ${res.chatops.message}` : "";
      if (res.success) {
        toast.success(`Task "${task.name}" succeeded`, {
          description: `Exit code ${res.log?.exit_code ?? 0} in ${res.log?.duration_ms ?? 0}ms${chatNote}`,
        });
      } else {
        toast.error(`Task "${task.name}" failed`, {
          description: `${res.message || `Exit code ${res.log?.exit_code ?? 1}`}${chatNote}`,
        });
      }
    } catch (cause) {
      toast.error(`Unable to run "${task.name}"`, {
        description: cause instanceof Error ? cause.message : "Execution error",
      });
    } finally {
      setRunningTaskId(null);
    }
  }

  async function handleToggleTask(task: CronTaskRecord, enabled: boolean) {
    if (isTestMode) {
      setTasks((cur) => cur.map((t) => (t.id === task.id ? { ...t, enabled } : t)));
      return;
    }
    try {
      const res = await cronApi.toggleTask(task.id, enabled);
      setTasks((cur) => cur.map((t) => (t.id === res.task.id ? res.task : t)));
      broadcastSync("cron", "toggle");
      toast(enabled ? `Enabled "${task.name}"` : `Paused "${task.name}"`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to update task state");
    }
  }

  async function handleToggleOsSync(task: CronTaskRecord, syncOs: boolean) {
    if (isTestMode) return;
    try {
      const res = await cronApi.syncTaskOs(task.id, syncOs);
      setTasks((cur) => cur.map((t) => (t.id === res.task.id ? res.task : t)));
      broadcastSync("cron", "sync");
      if (res.success) {
        toast.success(syncOs ? `Synced "${task.name}" to OS scheduler` : `Switched "${task.name}" to Panel Scheduler`, {
          description: res.os_sync?.message,
        });
      } else {
        toast.error("OS scheduler sync warning", { description: res.os_sync?.message });
      }
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to sync with OS scheduler");
    }
  }

  async function handleSyncAllOs() {
    if (isTestMode) return;
    const confirmed = await confirmAction({
      title: "Synchronize All Tasks to OS Scheduler?",
      description: "Confirm writing all OS-synced CrossPanel cron jobs to the host operating system's native scheduler (crontab / launchd / Task Scheduler).",
      target: "Host OS Cron Scheduler",
      category: "System Scheduler Sync",
      impact: "Existing CrossPanel-managed scheduler entries on the host will be refreshed to match your active task definitions.",
      tone: "warning",
      confirmLabel: "Yes, Sync OS Scheduler",
    });
    if (!confirmed) return;
    setSyncingAll(true);
    try {
      const res = await cronApi.syncAllOs();
      await loadOverview(true);
      if (tab === "native") await loadNativeJobs();
      if (res.success) {
        toast.success("OS scheduler synchronized", { description: res.message });
      } else {
        toast.error("OS scheduler sync reported issues", { description: res.message });
      }
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to sync OS scheduler");
    } finally {
      setSyncingAll(false);
    }
  }

  async function handleDeleteTask(task: CronTaskRecord) {
    if (isTestMode) {
      setTasks((cur) => cur.filter((t) => t.id !== task.id));
      setRemoving(undefined);
      return;
    }
    try {
      await cronApi.deleteTask(task.id);
      setTasks((cur) => cur.filter((t) => t.id !== task.id));
      if (editing === task.id) resetForm();
      setRemoving(undefined);
      broadcastSync("cron", "delete");
      toast.success(`Deleted task "${task.name}"`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to delete task");
    }
  }

  async function handleExportTasks() {
    try {
      const data = isTestMode ? { app: "CrossPanel", version: 2, tasks } : await cronApi.exportTasks();
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `crosspanel-cron-tasks-${new Date().toISOString().slice(0, 10)}.json`;
      link.click();
      URL.revokeObjectURL(url);
      toast.success(`Exported ${data.tasks.length} cron task(s)`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Export failed");
    }
  }

  async function handleImportFile(file: File) {
    try {
      if (file.size > 1_000_000) throw new Error("Choose a JSON file smaller than 1 MB.");
      const rawText = await file.text();
      const parsed = parseTaskImport(rawText);
      if (isTestMode) {
        setTasks((cur) => [...parsed.map(toRecordFromLocal), ...cur]);
        toast.success(`${parsed.length} task(s) imported`);
        return;
      }
      const res = await cronApi.importTasks(parsed);
      setTasks((cur) => [...res.tasks, ...cur]);
      broadcastSync("cron", "import");
      toast.success(`Imported ${res.imported_count} cron task(s)`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Unable to import tasks.");
    }
  }

  async function handleClearLogs() {
    const confirmed = await confirmAction({
      title: "Clear Cron Execution History?",
      description: "Confirm permanently deleting stored cron task run logs and console outputs.",
      target: logTaskFilter === "all" ? "All Cron Execution Logs" : `Task #${logTaskFilter} Logs`,
      category: "Log Deletion",
      impact: "Cleared execution logs and exit codes cannot be recovered for future debugging or auditing.",
      tone: "danger",
      confirmLabel: "Yes, Clear History",
    });
    if (!confirmed) return;
    if (isTestMode) {
      setLogs([]);
      return;
    }
    try {
      const tid = logTaskFilter === "all" ? undefined : Number(logTaskFilter);
      await cronApi.clearLogs(tid);
      setLogs((cur) => (tid === undefined ? [] : cur.filter((l) => l.task_id !== tid)));
      toast.success("Cron execution history cleared.");
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to clear logs.");
    }
  }

  async function handleSaveScript(e: FormEvent) {
    e.preventDefault();
    if (!scriptForm.name.trim() || !scriptForm.content.trim()) {
      toast.error("Script name and content are required.");
      return;
    }
    setSavingScript(true);
    try {
      const payload = {
        name: scriptForm.name.trim(),
        description: scriptForm.description.trim(),
        content: scriptForm.content,
        shell: scriptForm.shell,
        os_compat: scriptForm.os_compat,
        category: scriptForm.category,
        enabled: scriptForm.enabled,
      };
      const res =
        scriptForm.id === 0
          ? await cronApi.createScript(payload)
          : await cronApi.updateScript(scriptForm.id, payload);
      setScripts((cur) =>
        scriptForm.id === 0 ? [...cur, res.script] : cur.map((s) => (s.id === res.script.id ? res.script : s)),
      );
      setScriptModalOpen(false);
      setScriptForm(DEFAULT_SCRIPT_FORM);
      toast.success(scriptForm.id === 0 ? "Script saved to library" : "Script updated");
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to save script");
    } finally {
      setSavingScript(false);
    }
  }

  async function handleDeleteScript(script: CronScriptRecord) {
    const confirmed = await confirmAction({
      title: `Delete Script Template "${script.name}"?`,
      description: `Confirm permanently removing script "${script.name}" from your Cron Script Library.`,
      target: script.name,
      category: "Script Deletion",
      impact: "This saved script template will be deleted permanently. Already-created cron tasks keep their own copy of the script.",
      tone: "danger",
      confirmLabel: "Yes, Delete Script",
    });
    if (!confirmed) return;
    try {
      await cronApi.deleteScript(script.id);
      setScripts((cur) => cur.filter((s) => s.id !== script.id));
      toast.success(`Script "${script.name}" deleted.`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to delete script.");
    }
  }

  async function handleSyncDefaultScripts() {
    if (isTestMode) return;
    setSyncingScripts(true);
    try {
      const res = await cronApi.syncDefaultScripts();
      setScripts(res.scripts || []);
      toast.success(
        res.added > 0
          ? `Added ${res.added} built-in cross-OS script template(s)`
          : "All built-in script templates are already in your library",
      );
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to load built-in scripts");
    } finally {
      setSyncingScripts(false);
    }
  }

  async function handleSaveChatOps(e: FormEvent) {
    e.preventDefault();
    if (isTestMode) return;
    setSavingChatops(true);
    try {
      const res = await cronApi.saveChatOpsSettings(chatopsSettings);
      setChatopsSettings({ ...DEFAULT_CHATOPS_CFG, ...res.settings });
      setChatopsChannels(res.channels || []);
      broadcastSync("cron", "chatops_settings");
      toast.success("Cron ChatOps settings saved");
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to save ChatOps settings");
    } finally {
      setSavingChatops(false);
    }
  }

  async function handleTestChatOps() {
    if (isTestMode) return;
    setTestingChatops(true);
    try {
      const res = await cronApi.testChatOps({
        channels: chatopsSettings.channels,
        message: chatopsTestMsg,
      });
      if (res.success) {
        toast.success("ChatOps test alert sent", { description: res.message });
      } else {
        toast.error("ChatOps test alert failed", { description: res.message });
      }
      await loadOverview(true);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to send test alert");
    } finally {
      setTestingChatops(false);
    }
  }

  function toggleChannelInList(list: string[], channelId: string): string[] {
    return list.includes(channelId) ? list.filter((c) => c !== channelId) : [...list, channelId];
  }

  async function handleTestRunForm(dryRun: boolean) {
    let parsedHeaders: Record<string, string> = {};
    if (form.type === "URL Request" && headersDraft.trim()) {
      try {
        const obj = JSON.parse(headersDraft);
        if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
          setError("HTTP headers must be a valid JSON object.");
          return;
        }
        parsedHeaders = obj as Record<string, string>;
      } catch {
        setError("HTTP headers must be valid JSON.");
        return;
      }
    }
    if ((form.type === "Shell Script" || form.type === "Custom Cron") && !form.script.trim()) {
      setError("Enter script content before running a test execution.");
      return;
    }
    if (form.type === "URL Request" && !(form.target_url || form.script || "").trim()) {
      setError("Enter a target URL before running a test execution.");
      return;
    }
    if (form.type === "Backup Directory" && !(form.target_path || form.script || "").trim()) {
      setError("Enter a source directory path before running a test execution.");
      return;
    }
    if (isTestMode) {
      toast(dryRun ? "Dry run check passed" : "Test execution completed");
      return;
    }

    setError("");
    setTestingForm(dryRun ? "dry" : "run");
    try {
      const res = await cronApi.testRun({
        name: form.name.trim() || `${form.type} Draft`,
        type: form.type,
        cycle: form.cycle,
        cron_expression: form.cycle === "Custom" ? form.cron_expression || "" : localExpressions.join("; "),
        user: form.user.trim() || defaultUser,
        timezone: form.timezone,
        shell: form.shell || "auto",
        working_dir: form.working_dir || "",
        script: form.script,
        timeout_seconds: Math.min(300, form.timeout_seconds ?? 60),
        target_url: form.target_url || "",
        http_method: form.http_method || "GET",
        http_headers: parsedHeaders,
        http_body: form.http_body || "",
        target_path: form.target_path || "",
        backup_dest: form.backup_dest || "",
        retention_count: form.retention_count ?? 7,
        dry_run: dryRun,
        send_chatops: !dryRun && Boolean(form.notify_chatops),
        notify_channels: form.notify_channels || [],
      });
      if (res.log) {
        setLogs((cur) => [res.log, ...cur]);
        setActiveLog(res.log);
      }
      const chatNote = res.chatops?.message ? ` · ChatOps: ${res.chatops.message}` : "";
      if (res.success) {
        toast.success(dryRun ? "Dry run validation passed" : "Test execution succeeded", {
          description: `Exit code ${res.log?.exit_code ?? 0} in ${res.log?.duration_ms ?? 0}ms${chatNote}`,
        });
      } else {
        toast.error(dryRun ? "Dry run found issues" : "Test execution failed", {
          description: `Exit code ${res.log?.exit_code ?? 1} in ${res.log?.duration_ms ?? 0}ms${chatNote}`,
        });
      }
    } catch (cause) {
      const msg = cause instanceof Error ? cause.message : "Test execution failed.";
      setError(msg);
      toast.error(msg);
    } finally {
      setTestingForm(null);
    }
  }

  async function handleRunLibraryScript(script: CronScriptRecord, dryRun = false) {
    if (isTestMode) {
      toast(`Tested ${script.name}`);
      return;
    }
    setRunningScriptId(script.id);
    try {
      const res = await cronApi.runScript(script.id, { dry_run: dryRun });
      if (res.log) {
        setLogs((cur) => [res.log, ...cur]);
        setActiveLog(res.log);
      }
      if (res.success) {
        toast.success(dryRun ? `Syntax check OK: "${script.name}"` : `Script "${script.name}" succeeded`, {
          description: `Exit code ${res.log?.exit_code ?? 0} in ${res.log?.duration_ms ?? 0}ms (${res.log?.shell_used || script.shell})`,
        });
      } else {
        toast.error(dryRun ? `Syntax check failed: "${script.name}"` : `Script "${script.name}" failed`, {
          description: `Exit code ${res.log?.exit_code ?? 1} in ${res.log?.duration_ms ?? 0}ms`,
        });
      }
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to test script");
    } finally {
      setRunningScriptId(null);
    }
  }

  async function handleTestRunScriptModal() {
    if (!scriptForm.content.trim()) {
      toast.error("Enter script content to test.");
      return;
    }
    if (isTestMode) return;
    setTestingScriptModal(true);
    try {
      const res = await cronApi.testRun({
        name: scriptForm.name.trim() || "Script Template Test",
        type: "Shell Script",
        shell: scriptForm.shell,
        script: scriptForm.content,
        dry_run: false,
        send_chatops: false,
      });
      if (res.log) {
        setLogs((cur) => [res.log, ...cur]);
        setActiveLog(res.log);
      }
      if (res.success) {
        toast.success("Script test succeeded", { description: `Exit 0 in ${res.log?.duration_ms ?? 0}ms` });
      } else {
        toast.error("Script test failed", { description: `Exit ${res.log?.exit_code ?? 1}` });
      }
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Script test failed");
    } finally {
      setTestingScriptModal(false);
    }
  }

  async function handleImportNativeJob(job: CronNativeJob) {
    try {
      const res = await cronApi.importNativeJob({
        name: job.name,
        schedule: job.schedule,
        command: job.command,
        user: job.user,
        timezone: "UTC",
        shell: "auto",
      });
      setTasks((cur) => [res.task, ...cur]);
      setTab("scheduling");
      toast.success(`Imported "${res.task.name}" into CrossPanel`, {
        description: `Schedule: ${res.task.cron_expression}`,
      });
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : "Failed to import native OS job");
    }
  }

  function startEditTask(task: CronTaskRecord) {
    setForm({
      id: task.id,
      name: task.name,
      type: task.type || "Shell Script",
      cycle: task.cycle || "Daily",
      times: task.times?.length ? [...task.times] : ["01:30"],
      day: task.day || "1",
      cron_expression: task.cron_expression || task.schedule || "",
      user: task.user || defaultUser,
      timezone: task.timezone || "UTC",
      shell: task.shell || "auto",
      working_dir: task.working_dir || "",
      script: task.script || task.command || "",
      category: task.category || "maintenance",
      timeout_seconds: task.timeout_seconds ?? 300,
      max_retries: task.max_retries ?? 0,
      enabled: task.enabled,
      sync_os: task.sync_os,
      notify_chatops: Boolean(task.notify_chatops),
      notify_on: task.notify_on || "failure",
      notify_channels: task.notify_channels ? [...task.notify_channels] : [],
      target_url: task.target_url || "",
      http_method: task.http_method || "GET",
      http_headers: task.http_headers || {},
      http_body: task.http_body || "",
      target_path: task.target_path || "",
      backup_dest: task.backup_dest || "",
      backup_storage_id: task.backup_storage_id ?? null,
      backup_remote_path: task.backup_remote_path || "",
      retention_count: task.retention_count ?? 7,
    });
    setHeadersDraft(
      task.http_headers && Object.keys(task.http_headers).length > 0 ? JSON.stringify(task.http_headers, null, 2) : "",
    );
    setEditing(task.id);
    setError("");
    setTab("scheduling");
    formSection.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  const localExpressions = useMemo(() => buildCronExpressionsLocal(form), [form]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Cron Job"
        desc="Cross-OS scheduled tasks, native OS scheduler sync (Linux crontab · macOS launchd · Windows Task Scheduler) & execution logs"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" disabled={refreshing} onClick={() => void loadOverview(false)}>
              <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
              Refresh
            </Button>
            {osInfo?.native_available && (
              <Button variant="outline" size="sm" disabled={syncingAll} onClick={() => void handleSyncAllOs()}>
                {syncingAll ? <Loader2 className="h-4 w-4 animate-spin" /> : <Server className="h-4 w-4" />}
                Sync OS Scheduler
              </Button>
            )}
          </div>
        }
      />

      {/* Cross-OS Environment & KPI Strip */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="glass rounded-xl border border-border p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Host OS & Runtime</span>
            <Monitor className="h-4 w-4 text-cyan" />
          </div>
          <p className="mt-2 font-display text-lg font-semibold">
            {osInfo ? `${formatOsLabel(osInfo.host_os)} (${osInfo.architecture})` : "Detecting OS…"}
          </p>
          <p className="mt-1 truncate text-xs text-muted-foreground">
            {osInfo
              ? `User: ${osInfo.current_user} · Shell: ${osInfo.default_shell} · ${osInfo.available_shells.length} shells ready`
              : "Cross-platform Linux / macOS / Windows"}
          </p>
        </div>

        <div className="glass rounded-xl border border-border p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Native OS Scheduler</span>
            <Cpu className="h-4 w-4 text-cyan" />
          </div>
          <div className="mt-2 flex items-center gap-2">
            <p className="truncate font-display text-base font-semibold">{osInfo?.native_label || "Auto-detecting"}</p>
            <Pill tone={osInfo?.native_available ? "success" : "warning"}>
              {osInfo?.native_available ? "Ready" : "Panel Only"}
            </Pill>
          </div>
          <p className="mt-1 truncate text-xs text-muted-foreground" title={osInfo?.native_detail}>
            {osInfo?.native_detail || "Supports Linux crontab, macOS launchd, Windows schtasks"}
          </p>
        </div>

        <div className="glass rounded-xl border border-border p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Universal Scheduler</span>
            <Activity className="h-4 w-4 text-success" />
          </div>
          <div className="mt-2 flex items-center gap-2">
            <p className="font-display text-lg font-semibold">
              {osInfo?.builtin_scheduler?.running ? "Active" : "Standby"}
            </p>
            <Pill tone={osInfo?.builtin_scheduler?.running ? "success" : "muted"}>Any OS</Pill>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {osInfo?.builtin_scheduler
              ? `Ticks: ${osInfo.builtin_scheduler.tick_count} · ${stats.osSynced} OS-synced / ${stats.enabled} active`
              : "Built-in async cron engine"}
          </p>
        </div>

        <div className="glass rounded-xl border border-border p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Task Summary</span>
            <Clock className="h-4 w-4 text-cyan" />
          </div>
          <p className="mt-2 font-display text-lg font-semibold">
            {stats.enabled} <span className="text-sm font-normal text-muted-foreground">/ {stats.total} enabled</span>
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            {stats.totalRuns} total runs ·{" "}
            <span className={stats.failed > 0 ? "font-semibold text-destructive" : ""}>{stats.failed} failed</span>
          </p>
        </div>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-6 flex h-auto w-fit max-w-full flex-wrap">
          <TabsTrigger value="scheduling">
            <Clock className="mr-2 h-4 w-4" />
            Task Scheduling ({tasks.length})
          </TabsTrigger>
          <TabsTrigger value="logs">
            <History className="mr-2 h-4 w-4" />
            Execution Logs ({logs.length})
          </TabsTrigger>
          <TabsTrigger value="library">
            <Code2 className="mr-2 h-4 w-4" />
            Script Library ({compatibleScripts.length})
          </TabsTrigger>
          <TabsTrigger value="native">
            <Server className="mr-2 h-4 w-4" />
            Native OS Scheduler
          </TabsTrigger>
          <TabsTrigger value="chatops">
            <Bell className="mr-2 h-4 w-4" />
            ChatOps &amp; Settings
            {chatopsSettings.enabled && <span className="ml-2 h-2 w-2 rounded-full bg-success" />}
          </TabsTrigger>
        </TabsList>

        {/* TAB 1: TASK SCHEDULING */}
        <TabsContent value="scheduling" className="space-y-8">
          <section ref={formSection} className="glass min-w-0 rounded-2xl border border-border p-5">
            <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <CalendarClock className="h-5 w-5 text-cyan" />
                <h2 className="font-display text-lg font-semibold">
                  {editing === undefined ? "Add Scheduled Task" : `Edit Task #${editing}`}
                </h2>
              </div>
              {editing !== undefined && (
                <Button type="button" size="sm" variant="ghost" onClick={resetForm}>
                  Cancel editing
                </Button>
              )}
            </div>

            <form onSubmit={handleSaveTask} className="space-y-5">
              {/* Row 1: Type, Name, Category */}
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Task type</span>
                  <select
                    aria-label="Task type"
                    className={inputCls}
                    value={form.type}
                    onChange={(e) => {
                      const nextType = e.target.value as CronTaskType;
                      setForm((prev) => ({
                        ...prev,
                        type: nextType,
                        cycle: nextType === "Custom Cron" ? "Custom" : prev.cycle,
                      }));
                      setError("");
                    }}
                  >
                    {taskTypes.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1.5 text-sm xl:col-span-2">
                  <span className="block font-medium">Task name</span>
                  <input
                    required
                    className={inputCls}
                    placeholder="e.g. Nightly Database Backup"
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                  />
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Category</span>
                  <select
                    aria-label="Category"
                    className={inputCls}
                    value={form.category || "maintenance"}
                    onChange={(e) => setForm({ ...form, category: e.target.value })}
                  >
                    <option value="maintenance">Maintenance</option>
                    <option value="backup">Backup</option>
                    <option value="cleanup">Cleanup</option>
                    <option value="webhook">Webhook / Monitor</option>
                    <option value="custom">Custom</option>
                  </select>
                </label>
              </div>

              {/* Row 2: Cycle, User, Timezone, Shell */}
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Execute cycle</span>
                  <select
                    aria-label="Execute cycle"
                    className={inputCls}
                    value={form.cycle}
                    onChange={(e) => {
                      setForm({ ...form, cycle: e.target.value as Cycle, day: "1" });
                      setError("");
                    }}
                  >
                    {cycles.map((cycle) => (
                      <option key={cycle} value={cycle}>
                        {cycle}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Execute user</span>
                  <input
                    required
                    className={inputCls}
                    value={form.user}
                    onChange={(e) => setForm({ ...form, user: e.target.value })}
                  />
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Timezone</span>
                  <select
                    aria-label="Timezone"
                    className={inputCls}
                    value={form.timezone}
                    onChange={(e) => setForm({ ...form, timezone: e.target.value })}
                  >
                    {cronTimezones.map((zone) => (
                      <option key={zone} value={zone}>
                        {zone}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Shell / Interpreter</span>
                  <select
                    aria-label="Shell"
                    className={inputCls}
                    value={form.shell || "auto"}
                    onChange={(e) => setForm({ ...form, shell: e.target.value as ShellOption })}
                  >
                    {shellOptions.map((sh) => {
                      const detected = osInfo?.available_shells?.find((s) => s.id === sh);
                      const label =
                        sh === "auto"
                          ? `auto (${osInfo?.default_shell || "OS default"})`
                          : detected
                            ? `${sh} ✓`
                            : `${sh} (cross-OS)`;
                      return (
                        <option key={sh} value={sh}>
                          {label}
                        </option>
                      );
                    })}
                  </select>
                </label>
              </div>

              {/* Conditional Schedule Controls */}
              {form.cycle === "Weekly" && (
                <label className="block max-w-xs space-y-1.5 text-sm">
                  <span className="block font-medium">Weekday</span>
                  <select
                    className={inputCls}
                    value={form.day}
                    onChange={(e) => setForm({ ...form, day: e.target.value })}
                  >
                    {["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"].map((day, idx) => (
                      <option key={day} value={idx}>
                        {day}
                      </option>
                    ))}
                  </select>
                </label>
              )}

              {form.cycle === "Monthly" && (
                <label className="block max-w-xs space-y-1.5 text-sm">
                  <span className="block font-medium">Day of month</span>
                  <input
                    type="number"
                    min="1"
                    max="31"
                    required
                    className={inputCls}
                    value={form.day}
                    onChange={(e) => setForm({ ...form, day: e.target.value })}
                  />
                </label>
              )}

              {form.cycle === "Custom" ? (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label htmlFor="custom-cron-expr" className="text-sm font-medium">
                      Cron expression (5-field: minute hour day month weekday)
                    </label>
                    <div className="flex flex-wrap gap-1.5">
                      {cronPresets.map((preset) => (
                        <button
                          key={preset.expr}
                          type="button"
                          className="rounded-md border border-border bg-secondary/70 px-2 py-1 font-mono text-xs hover:bg-accent"
                          onClick={() => setForm({ ...form, cron_expression: preset.expr })}
                        >
                          {preset.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  <input
                    id="custom-cron-expr"
                    required
                    className={`${inputCls} font-mono`}
                    placeholder="*/5 * * * *"
                    value={form.cron_expression || ""}
                    onChange={(e) => setForm({ ...form, cron_expression: e.target.value })}
                  />
                </div>
              ) : form.cycle !== "Every Minute" ? (
                <div className="flex flex-wrap items-center gap-3">
                  {form.times.map((time, index) => (
                    <div key={index} className="flex items-center gap-1.5">
                      <label className="text-sm">
                        <span className="sr-only">Execution time {index + 1}</span>
                        <input
                          aria-label={`Execution time ${index + 1}`}
                          type="time"
                          required
                          className={`${inputCls} w-36`}
                          value={time}
                          onChange={(e) =>
                            setForm({
                              ...form,
                              times: form.times.map((t, i) => (i === index ? e.target.value : t)),
                            })
                          }
                        />
                      </label>
                      {index > 0 && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          aria-label={`Remove execution time ${index + 1}`}
                          title="Remove execution time"
                          onClick={() => setForm({ ...form, times: form.times.filter((_, i) => i !== index) })}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      )}
                    </div>
                  ))}
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setForm({ ...form, times: [...form.times, "13:30"] })}
                  >
                    <Plus className="h-4 w-4" />
                    Multiple executions
                  </Button>
                </div>
              ) : null}

              {/* Live Cron Expression & Upcoming Runs Preview */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border/70 bg-secondary/40 px-4 py-3 text-xs">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-cyan">{scheduleLabel(form)}</span>
                    <code className="rounded bg-background/80 px-2 py-0.5 font-mono text-[11px]">
                      {localExpressions.join(" ; ")}
                    </code>
                  </div>
                  {upcomingPreview.length > 0 && (
                    <p className="text-muted-foreground">
                      Next runs ({form.timezone}): <span className="font-mono text-foreground">{upcomingPreview.join("  ·  ")}</span>
                    </p>
                  )}
                </div>
              </div>

              {/* Type-Specific Configuration Fields */}
              {(form.type === "Shell Script" || form.type === "Custom Cron") && (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label htmlFor="cron-script" className="text-sm font-medium">
                      Script content
                    </label>
                    <Button type="button" size="sm" variant="outline" onClick={() => setPickerOpen(true)}>
                      <Code2 className="h-4 w-4" />
                      Select from Script Library
                    </Button>
                  </div>
                  <textarea
                    id="cron-script"
                    required
                    placeholder={
                      osInfo?.host_os === "windows"
                        ? "Enter PowerShell, CMD, or Python script..."
                        : "Enter shell, bash, or Python script..."
                    }
                    className={`${inputCls} h-36 resize-y py-3 font-mono`}
                    value={form.script}
                    onChange={(e) => setForm({ ...form, script: e.target.value })}
                  />
                </div>
              )}

              {form.type === "URL Request" && (
                <div className="space-y-4 rounded-xl border border-border bg-secondary/20 p-4">
                  <div className="grid gap-4 md:grid-cols-4">
                    <label className="space-y-1.5 text-sm">
                      <span className="block font-medium">HTTP Method</span>
                      <select
                        className={inputCls}
                        value={form.http_method || "GET"}
                        onChange={(e) => setForm({ ...form, http_method: e.target.value })}
                      >
                        {["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"].map((m) => (
                          <option key={m}>{m}</option>
                        ))}
                      </select>
                    </label>
                    <label className="space-y-1.5 text-sm md:col-span-3">
                      <span className="block font-medium">Target URL</span>
                      <input
                        required
                        type="url"
                        className={inputCls}
                        placeholder="https://example.com/api/health"
                        value={form.target_url || ""}
                        onChange={(e) => setForm({ ...form, target_url: e.target.value })}
                      />
                    </label>
                  </div>
                  <div className="grid gap-4 md:grid-cols-2">
                    <label className="space-y-1.5 text-sm">
                      <span className="block font-medium">Headers (optional JSON)</span>
                      <textarea
                        className={`${inputCls} h-24 resize-y py-2 font-mono text-xs`}
                        placeholder='{"Authorization": "Bearer ..."}'
                        value={headersDraft}
                        onChange={(e) => setHeadersDraft(e.target.value)}
                      />
                    </label>
                    <label className="space-y-1.5 text-sm">
                      <span className="block font-medium">Request Body (optional)</span>
                      <textarea
                        className={`${inputCls} h-24 resize-y py-2 font-mono text-xs`}
                        placeholder='{"trigger": "crosspanel-cron"}'
                        value={form.http_body || ""}
                        onChange={(e) => setForm({ ...form, http_body: e.target.value })}
                      />
                    </label>
                  </div>
                </div>
              )}

              {(form.type === "Backup Directory" || form.type === "Backup Database" || form.type === "Log Cleanup") && (
                <div className="space-y-4 rounded-xl border border-border bg-secondary/20 p-4">
                  <div className="grid gap-4 md:grid-cols-3">
                    <label className="space-y-1.5 text-sm">
                      <span className="block font-medium">
                        {form.type === "Backup Database"
                          ? "Database name or SQLite path"
                          : form.type === "Log Cleanup"
                            ? "Target log directory"
                            : "Source directory path"}
                      </span>
                      <input
                        required={form.type === "Backup Directory"}
                        className={`${inputCls} font-mono`}
                        placeholder={
                          form.type === "Backup Database"
                            ? "crosspanel (or managed DB name)"
                            : form.type === "Log Cleanup"
                              ? "./data/logs"
                              : "/var/www/app"
                        }
                        value={form.target_path || ""}
                        onChange={(e) => setForm({ ...form, target_path: e.target.value })}
                      />
                    </label>
                    {form.type !== "Log Cleanup" && (
                      <label className="space-y-1.5 text-sm">
                        <span className="block font-medium">Local backup destination (optional)</span>
                        <input
                          className={`${inputCls} font-mono`}
                          placeholder="Default: ./data/cron/backups"
                          value={form.backup_dest || ""}
                          onChange={(e) => setForm({ ...form, backup_dest: e.target.value })}
                        />
                      </label>
                    )}
                    <label className="space-y-1.5 text-sm">
                      <span className="block font-medium">
                        {form.type === "Log Cleanup" ? "Delete files older than (days)" : "Retention (keep latest N)"}
                      </span>
                      <input
                        type="number"
                        min="1"
                        max="365"
                        className={inputCls}
                        value={form.retention_count ?? 7}
                        onChange={(e) => setForm({ ...form, retention_count: Number(e.target.value) || 7 })}
                      />
                    </label>
                  </div>

                  {form.type !== "Log Cleanup" && (
                    <div className="grid gap-4 border-t border-border/60 pt-3 md:grid-cols-2">
                      <label className="space-y-1.5 text-sm">
                        <span className="flex items-center justify-between gap-2 font-medium">
                          <span>Upload to Cloud Storage (FTP / S3 / R2 / Drive / OneDrive / Nextcloud)</span>
                          <Link to="/cloud" className="text-xs font-normal text-cyan hover:underline">
                            + Connect in /cloud
                          </Link>
                        </span>
                        <select
                          aria-label="Remote cloud backup storage"
                          className={inputCls}
                          value={form.backup_storage_id ? String(form.backup_storage_id) : ""}
                          onChange={(e) =>
                            setForm({
                              ...form,
                              backup_storage_id: e.target.value ? Number(e.target.value) : null,
                            })
                          }
                        >
                          <option value="">Local Server Only</option>
                          {storageDestinations.map((d) => (
                            <option key={d.id} value={d.id}>
                              {d.name} ({d.provider.replace("_", " ").toUpperCase()})
                            </option>
                          ))}
                        </select>
                      </label>
                      {form.backup_storage_id && (
                        <label className="space-y-1.5 text-sm">
                          <span className="block font-medium">Remote folder / prefix (optional)</span>
                          <input
                            className={`${inputCls} font-mono`}
                            placeholder="nightly-backups"
                            value={form.backup_remote_path || ""}
                            onChange={(e) => setForm({ ...form, backup_remote_path: e.target.value })}
                          />
                        </label>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* Advanced Execution & OS Sync Row */}
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                <label className="space-y-1.5 text-sm xl:col-span-2">
                  <span className="block font-medium">Working directory (optional)</span>
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="Defaults to CrossPanel workspace"
                    value={form.working_dir || ""}
                    onChange={(e) => setForm({ ...form, working_dir: e.target.value })}
                  />
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Timeout (seconds)</span>
                  <input
                    type="number"
                    min="5"
                    max="3600"
                    className={inputCls}
                    value={form.timeout_seconds ?? 300}
                    onChange={(e) => setForm({ ...form, timeout_seconds: Number(e.target.value) || 300 })}
                  />
                </label>

                <label className="space-y-1.5 text-sm">
                  <span className="block font-medium">Max retries (0-5)</span>
                  <input
                    type="number"
                    min="0"
                    max="5"
                    className={inputCls}
                    value={form.max_retries ?? 0}
                    onChange={(e) => setForm({ ...form, max_retries: Number(e.target.value) || 0 })}
                  />
                </label>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border/80 bg-secondary/30 px-4 py-3">
                <div className="space-y-0.5">
                  <p className="text-sm font-medium">
                    Sync to Native OS Scheduler ({osInfo?.native_label || "crontab / launchd / schtasks"})
                  </p>
                  <p className="text-xs text-muted-foreground">
                    When disabled, CrossPanel&apos;s universal background scheduler executes this job automatically on any OS. When enabled, it also registers natively with the host OS.
                  </p>
                </div>
                <Switch
                  checked={Boolean(form.sync_os)}
                  disabled={osInfo ? !osInfo.native_available : false}
                  onCheckedChange={(checked) => setForm({ ...form, sync_os: checked })}
                />
              </div>

              {/* Per-Task ChatOps Notification Settings */}
              <div className="space-y-3 rounded-lg border border-border/80 bg-secondary/30 px-4 py-3.5">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <Bell className="h-4 w-4 text-cyan" />
                      <p className="text-sm font-medium">Send ChatOps Notification (Telegram, Discord, Slack, Teams, Lark, Webhook)</p>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Automatically send execution reports &amp; alerts to your ChatOps channels.
                      {chatopsSettings.enabled && !form.notify_chatops && (
                        <span className="ml-1 text-cyan">
                          (Global ChatOps is active: {chatopsSettings.default_notify_on})
                        </span>
                      )}
                    </p>
                  </div>
                  <Switch
                    aria-label="Enable ChatOps send for this task"
                    checked={Boolean(form.notify_chatops)}
                    onCheckedChange={(checked) => setForm({ ...form, notify_chatops: checked })}
                  />
                </div>

                {form.notify_chatops && (
                  <div className="grid gap-3 border-t border-border/60 pt-3 md:grid-cols-3">
                    <label className="space-y-1.5 text-sm">
                      <span className="block text-xs font-medium text-muted-foreground">Send alert when</span>
                      <select
                        aria-label="ChatOps trigger mode"
                        className={inputCls}
                        value={form.notify_on || "failure"}
                        onChange={(e) => setForm({ ...form, notify_on: e.target.value as NotifyMode })}
                      >
                        <option value="failure">On failure / timeout</option>
                        <option value="always">Always (success &amp; failure)</option>
                        <option value="success">On success only</option>
                        <option value="never">Never</option>
                      </select>
                    </label>
                    <div className="space-y-1.5 text-sm md:col-span-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium text-muted-foreground">
                          Target channels (leave none selected to broadcast to all enabled channels)
                        </span>
                        <button
                          type="button"
                          className="text-xs text-cyan hover:underline"
                          onClick={() => setTab("chatops")}
                        >
                          Manage settings
                        </button>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {chatopsChannels.length === 0 ? (
                          <span className="text-xs text-muted-foreground">
                            All enabled ChatOps channels (configure in AI Hub → ChatOps)
                          </span>
                        ) : (
                          chatopsChannels.map((ch) => {
                            const selected = (form.notify_channels || []).includes(ch.id);
                            return (
                              <button
                                key={ch.id}
                                type="button"
                                onClick={() =>
                                  setForm({
                                    ...form,
                                    notify_channels: toggleChannelInList(form.notify_channels || [], ch.id),
                                  })
                                }
                                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                                  selected
                                    ? "border-primary bg-primary/20 text-cyan"
                                    : "border-border bg-background/60 text-muted-foreground hover:text-foreground"
                                }`}
                              >
                                <span
                                  className={`h-1.5 w-1.5 rounded-full ${
                                    ch.configured && ch.enabled
                                      ? "bg-success"
                                      : ch.configured
                                        ? "bg-warning"
                                        : "bg-muted-foreground/40"
                                  }`}
                                />
                                {ch.name}
                              </button>
                            );
                          })
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {(form.type === "Shell Script" || form.type === "Custom Cron") && (
                <div className="flex items-start gap-3 rounded-lg border-l-2 border-warning bg-warning/10 p-3.5 text-xs text-warning">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                  <p className="min-w-0">
                    For server safety, dangerous commands are blocked automatically:{" "}
                    <span className="break-words font-mono">{prohibitedCommands.join(", ")}</span>
                  </p>
                </div>
              )}

              {error && (
                <p role="alert" className="text-sm font-medium text-destructive">
                  {error}
                </p>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <Button type="submit" disabled={saving || testingForm !== null}>
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
                  {editing === undefined ? "Add Task" : "Save Changes"}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  disabled={saving || testingForm !== null}
                  onClick={() => void handleTestRunForm(false)}
                >
                  {testingForm === "run" ? <Loader2 className="h-4 w-4 animate-spin" /> : <FlaskConical className="h-4 w-4" />}
                  Test Run
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  disabled={saving || testingForm !== null}
                  onClick={() => void handleTestRunForm(true)}
                >
                  {testingForm === "dry" ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                  Dry Run (Check)
                </Button>
                {editing !== undefined && (
                  <Button type="button" variant="outline" onClick={resetForm}>
                    Cancel
                  </Button>
                )}
              </div>
            </form>
          </section>

          {/* TASK LIST */}
          <section className="min-w-0 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-display text-lg font-semibold">
                Scheduled Tasks <span className="ml-2 text-sm text-muted-foreground">{visibleTasks.length}</span>
              </h2>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" onClick={() => fileInput.current?.click()}>
                  <Upload className="h-4 w-4" />
                  Import JSON
                </Button>
                <Button variant="outline" size="sm" onClick={() => void handleExportTasks()}>
                  <Download className="h-4 w-4" />
                  Export JSON
                </Button>
              </div>
            </div>

            <input
              ref={fileInput}
              type="file"
              accept=".json,application/json"
              aria-label="Import task file"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void handleImportFile(file);
              }}
            />

            <div className="flex flex-wrap gap-3">
              <input
                aria-label="Search tasks"
                placeholder="Search by task name, command, or cron expression..."
                className={`${inputCls} min-w-[220px] flex-1`}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <select
                aria-label="Task cycle filter"
                className={`${inputCls} w-full sm:w-44`}
                value={cycleFilter}
                onChange={(e) => setCycleFilter(e.target.value)}
              >
                {["All cycles", ...cycles].map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
              <select
                aria-label="Task status filter"
                className={`${inputCls} w-full sm:w-40`}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                {["All", "Enabled", "Paused", "OS Synced", "Failed"].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </div>

            {loading ? (
              <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading scheduled tasks…
              </div>
            ) : (
              <div className="space-y-3">
                {visibleTasks.map((task) => {
                  const isRunning = runningTaskId === task.id || task.last_status === "RUNNING";
                  return (
                    <article
                      key={task.id}
                      className="min-w-0 rounded-xl border border-border bg-card p-4 transition hover:border-border/90"
                    >
                      <div className="flex flex-wrap items-start gap-3">
                        <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-secondary">
                          {taskTypeIcon(task.type)}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="break-words font-semibold">{task.name}</h3>
                            <Pill tone={task.enabled ? "success" : "muted"}>{task.enabled ? "Enabled" : "Paused"}</Pill>
                            <Pill tone={statusTone(task.last_status)}>{task.last_status || "READY"}</Pill>
                            {task.sync_os ? (
                              <Pill tone={task.os_sync_status === "synced" ? "primary" : "danger"}>
                                {task.os_sync_status === "synced"
                                  ? `OS Synced (${task.os_sync_backend || osInfo?.native_backend})`
                                  : "OS Sync Error"}
                              </Pill>
                            ) : (
                              <Pill tone="muted">Panel Scheduler</Pill>
                            )}
                            {task.notify_chatops && (
                              <Pill tone="primary">ChatOps: {task.notify_on}</Pill>
                            )}
                            {task.backup_storage_id && (
                              <Pill tone="primary">
                                Cloud:{" "}
                                {storageDestinations.find((d) => d.id === task.backup_storage_id)?.name ||
                                  `Storage #${task.backup_storage_id}`}
                              </Pill>
                            )}
                          </div>
                          <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                            <span>{task.type}</span>
                            <span>·</span>
                            <span className="font-medium text-foreground">{task.schedule_label || scheduleLabel(task)}</span>
                            <code className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[11px] text-cyan">
                              {task.cron_expression || task.schedule}
                            </code>
                            <span>·</span>
                            <span>{task.user}</span>
                            <span>·</span>
                            <span>{task.timezone}</span>
                            {task.shell && (
                              <>
                                <span>·</span>
                                <span className="font-mono">{task.shell}</span>
                              </>
                            )}
                          </p>
                          <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                            <span>
                              Last run: <span className="text-foreground">{formatTimestamp(task.last_run)}</span>
                              {task.last_duration_ms > 0 ? ` (${task.last_duration_ms}ms)` : ""}
                            </span>
                            {task.enabled && task.upcoming_runs?.[0] && (
                              <span>
                                Next run: <span className="font-mono text-cyan">{task.upcoming_runs[0]}</span>
                              </span>
                            )}
                            <span>Runs: {task.run_count}</span>
                          </div>
                          {task.os_sync_error && (
                            <p className="mt-1 text-xs text-destructive">OS sync error: {task.os_sync_error}</p>
                          )}
                        </div>
                      </div>

                      <pre className="mt-3 max-h-32 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-secondary/80 p-3 font-mono text-xs">
                        {task.type === "URL Request"
                          ? `${task.http_method || "GET"} ${task.target_url || task.script}`
                          : task.script || task.command}
                      </pre>

                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          variant="default"
                          disabled={isRunning}
                          onClick={() => void handleRunNow(task)}
                        >
                          {isRunning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                          Run Now
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => startEditTask(task)}>
                          <Pencil className="h-3.5 w-3.5" />
                          Edit
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => {
                            setLogTaskFilter(String(task.id));
                            setTab("logs");
                          }}
                        >
                          <History className="h-3.5 w-3.5" />
                          Logs
                        </Button>
                        {task.last_output && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() =>
                              setActiveLog({
                                id: 0,
                                task_id: task.id,
                                task_name: task.name,
                                trigger: "latest",
                                status: task.last_status,
                                exit_code: task.last_exit_code,
                                duration_ms: task.last_duration_ms,
                                os_platform: osInfo?.host_os || "",
                                shell_used: task.shell,
                                command_preview: task.script,
                                output: task.last_output,
                                chatops_sent: false,
                                chatops_result: "",
                                started_at: task.last_run,
                                finished_at: task.last_run,
                              })
                            }
                          >
                            <Terminal className="h-3.5 w-3.5" />
                            Output
                          </Button>
                        )}
                        {osInfo?.native_available && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void handleToggleOsSync(task, !task.sync_os)}
                          >
                            <Server className="h-3.5 w-3.5" />
                            {task.sync_os ? "Unsync OS" : "Sync to OS"}
                          </Button>
                        )}
                        <label className="ml-1 flex items-center gap-2 text-xs">
                          <Switch
                            aria-label={`Enable ${task.name}`}
                            checked={task.enabled}
                            onCheckedChange={(checked) => void handleToggleTask(task, checked)}
                          />
                          <span>{task.enabled ? "Enabled" : "Paused"}</span>
                        </label>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="ml-auto text-destructive"
                          aria-label={`Delete ${task.name}`}
                          title="Delete task"
                          onClick={() => setRemoving(task)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}

            {!loading && visibleTasks.length === 0 && (
              <div className="rounded-xl border border-dashed border-border py-12 text-center text-sm text-muted-foreground">
                No scheduled tasks match your filter. Add a task above or import one from the Native OS Scheduler tab.
              </div>
            )}
          </section>
        </TabsContent>

        {/* TAB 2: EXECUTION LOGS */}
        <TabsContent value="logs" className="space-y-4">
          <Panel
            title="Execution History"
            icon={History}
            action={
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="outline" size="sm" onClick={() => void loadOverview(false)}>
                  <RefreshCw className="h-4 w-4" />
                  Refresh
                </Button>
                <Button variant="outline" size="sm" disabled={visibleLogs.length === 0} onClick={() => void handleClearLogs()}>
                  <Trash2 className="h-4 w-4" />
                  Clear Logs
                </Button>
              </div>
            }
          >
            <div className="mb-4 flex flex-wrap gap-3">
              <select
                aria-label="Filter logs by task"
                className={`${inputCls} w-full sm:w-56`}
                value={logTaskFilter}
                onChange={(e) => setLogTaskFilter(e.target.value)}
              >
                <option value="all">All tasks</option>
                {tasks.map((t) => (
                  <option key={t.id} value={String(t.id)}>
                    {t.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter logs by status"
                className={`${inputCls} w-full sm:w-40`}
                value={logStatusFilter}
                onChange={(e) => setLogStatusFilter(e.target.value)}
              >
                <option value="ALL">All statuses</option>
                <option value="SUCCESS">Success</option>
                <option value="FAILED">Failed</option>
                <option value="TIMEOUT">Timeout</option>
              </select>
            </div>

            {visibleLogs.length === 0 ? (
              <p className="py-10 text-center text-sm text-muted-foreground">
                No execution logs yet. Click &ldquo;Run Now&rdquo; on any task or wait for a scheduled trigger.
              </p>
            ) : (
              <div className="space-y-2.5">
                {visibleLogs.map((log) => (
                  <div
                    key={log.id}
                    className="rounded-xl border border-border bg-card/70 p-3.5 transition hover:border-cyan/40"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        {log.status === "SUCCESS" ? (
                          <CheckCircle2 className="h-4 w-4 text-success" />
                        ) : (
                          <XCircle className="h-4 w-4 text-destructive" />
                        )}
                        <span className="font-semibold">{log.task_name}</span>
                        <Pill tone={statusTone(log.status)}>{log.status}</Pill>
                        <Pill tone="muted">{log.trigger}</Pill>
                        {log.chatops_sent && <Pill tone="primary">ChatOps Sent</Pill>}
                        <span className="font-mono text-xs text-muted-foreground">
                          {formatOsLabel(log.os_platform)} · {log.shell_used || "auto"} · exit {log.exit_code ?? "-"} ·{" "}
                          {log.duration_ms}ms
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-muted-foreground">{formatTimestamp(log.started_at)}</span>
                        <Button size="sm" variant="outline" onClick={() => setActiveLog(log)}>
                          <Terminal className="h-3.5 w-3.5" />
                          View Output
                        </Button>
                      </div>
                    </div>
                    <pre className="mt-2 max-h-20 overflow-hidden whitespace-pre-wrap break-all rounded-md bg-secondary/70 p-2 font-mono text-xs text-muted-foreground">
                      {log.output}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </Panel>
        </TabsContent>

        {/* TAB 3: SCRIPT LIBRARY */}
        <TabsContent value="library" className="space-y-4">
          <Panel
            title={`Script Library (${formatOsLabel(osInfo?.host_os)} Supported)`}
            icon={FileCode2}
            action={
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone="success">Current OS: {formatOsLabel(osInfo?.host_os)}</Pill>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={syncingScripts}
                  onClick={() => void handleSyncDefaultScripts()}
                >
                  {syncingScripts ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                  Load Built-in Templates
                </Button>
                <Button
                  size="sm"
                  onClick={() => {
                    setScriptForm({
                      ...DEFAULT_SCRIPT_FORM,
                      os_compat: osInfo?.host_os || "all",
                    });
                    setScriptModalOpen(true);
                  }}
                >
                  <Plus className="h-4 w-4" />
                  New Script
                </Button>
              </div>
            }
          >
            <div className="mb-3 flex flex-wrap gap-1.5">
              {[
                { id: "all", label: "All Categories" },
                { id: "backup", label: "Backup & Restore" },
                { id: "maintenance", label: "Maintenance & Ops" },
                { id: "webhook", label: "Monitoring & ChatOps" },
                { id: "cleanup", label: "Cleanup" },
                { id: "custom", label: "Custom" },
              ].map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => setScriptCatFilter(cat.id)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                    scriptCatFilter === cat.id
                      ? "border-primary bg-primary/20 text-cyan"
                      : "border-border bg-secondary/50 text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {cat.label}
                </button>
              ))}
            </div>

            <div className="mb-4 flex flex-wrap gap-3">
              <input
                placeholder={`Search ${formatOsLabel(osInfo?.host_os)}-compatible script templates...`}
                className={`${inputCls} min-w-[200px] flex-1`}
                value={scriptQuery}
                onChange={(e) => setScriptQuery(e.target.value)}
              />
              <select
                aria-label="Filter scripts by shell"
                className={`${inputCls} w-full sm:w-44`}
                value={scriptShellFilter}
                onChange={(e) => setScriptShellFilter(e.target.value)}
              >
                <option value="all">All shells</option>
                {Array.from(new Set(compatibleScripts.map((s) => s.shell))).map((sh) => (
                  <option key={sh} value={sh}>
                    {sh}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid gap-3 md:grid-cols-2">
              {visibleScripts.map((script) => (
                <article key={script.id} className="flex flex-col rounded-xl border border-border bg-card p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h3 className="break-words font-semibold">{script.name}</h3>
                      {script.description && (
                        <p className="mt-0.5 text-xs text-muted-foreground">{script.description}</p>
                      )}
                    </div>
                    <div className="flex shrink-0 gap-1.5">
                      <Pill tone="primary">{script.os_compat.toUpperCase()}</Pill>
                      <Pill tone="muted">{script.shell}</Pill>
                    </div>
                  </div>
                  <pre className="mt-3 max-h-36 flex-1 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-secondary/80 p-3 font-mono text-xs">
                    {script.content}
                  </pre>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      disabled={runningScriptId === script.id}
                      onClick={() => void handleRunLibraryScript(script, false)}
                    >
                      {runningScriptId === script.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                      Test Run
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={runningScriptId === script.id}
                      onClick={() => void handleRunLibraryScript(script, true)}
                    >
                      <ShieldCheck className="h-3.5 w-3.5" />
                      Check
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setForm((cur) => ({
                          ...cur,
                          name: cur.name || script.name,
                          type: "Shell Script",
                          shell: script.shell || "auto",
                          script: script.content,
                          category: script.category || "maintenance",
                        }));
                        setTab("scheduling");
                        toast.success(`Loaded "${script.name}" into task editor`);
                      }}
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      Use in Task
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setScriptForm({
                          id: script.id,
                          name: script.name,
                          description: script.description,
                          content: script.content,
                          shell: script.shell,
                          os_compat: script.os_compat,
                          category: script.category,
                          enabled: script.enabled,
                        });
                        setScriptModalOpen(true);
                      }}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      Edit
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      className="ml-auto text-destructive"
                      aria-label={`Delete script ${script.name}`}
                      onClick={() => void handleDeleteScript(script)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </article>
              ))}
            </div>
            {visibleScripts.length === 0 && (
              <p className="py-10 text-center text-sm text-muted-foreground">No matching scripts found.</p>
            )}
          </Panel>
        </TabsContent>

        {/* TAB 4: NATIVE OS SCHEDULER */}
        <TabsContent value="native" className="space-y-4">
          <Panel
            title={`Native OS Scheduler (${osInfo?.native_label || formatOsLabel(osInfo?.host_os)})`}
            icon={Server}
            action={
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" disabled={loadingNative} onClick={() => void loadNativeJobs()}>
                  <RefreshCw className={`h-4 w-4 ${loadingNative ? "animate-spin" : ""}`} />
                  Scan Host OS
                </Button>
                {osInfo?.native_available && (
                  <Button size="sm" disabled={syncingAll} onClick={() => void handleSyncAllOs()}>
                    {syncingAll ? <Loader2 className="h-4 w-4 animate-spin" /> : <Server className="h-4 w-4" />}
                    Sync Managed Tasks
                  </Button>
                )}
              </div>
            }
          >
            {nativeData?.warnings && nativeData.warnings.length > 0 && (
              <div className="mb-4 rounded-lg border-l-2 border-warning bg-warning/10 p-3 text-xs text-warning">
                {nativeData.warnings.join(" · ")}
              </div>
            )}

            {loadingNative ? (
              <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                Scanning native OS scheduled jobs…
              </div>
            ) : !nativeData || nativeData.jobs.length === 0 ? (
              <p className="py-10 text-center text-sm text-muted-foreground">
                No native OS scheduled jobs detected on {formatOsLabel(osInfo?.host_os)}. Enable &ldquo;Sync to Native OS Scheduler&rdquo; on any task to register it natively.
              </p>
            ) : (
              <div className="space-y-2.5">
                {nativeData.jobs.map((job) => (
                  <div key={job.id} className="rounded-xl border border-border bg-card p-3.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="break-all font-semibold">{job.name}</span>
                          <Pill tone="primary">{job.source}</Pill>
                          <Pill tone={job.managed_by_crosspanel ? "success" : "muted"}>
                            {job.managed_by_crosspanel ? "CrossPanel Managed" : "External OS Job"}
                          </Pill>
                          {!job.enabled && <Pill tone="warning">Disabled</Pill>}
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">
                          Schedule: <code className="rounded bg-secondary px-1.5 py-0.5 font-mono text-cyan">{job.schedule}</code> · User:{" "}
                          {job.user}
                        </p>
                      </div>
                      {!job.managed_by_crosspanel && (
                        <Button size="sm" variant="outline" onClick={() => void handleImportNativeJob(job)}>
                          <Download className="h-3.5 w-3.5" />
                          Import to CrossPanel
                        </Button>
                      )}
                    </div>
                    <pre className="mt-2 max-h-24 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-secondary/70 p-2.5 font-mono text-xs">
                      {job.command}
                    </pre>
                  </div>
                ))}
              </div>
            )}

            {nativeData?.raw_crontab && (
              <div className="mt-5 space-y-2">
                <h3 className="text-sm font-semibold">Raw Host Schedule Snapshot</h3>
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-secondary/70 p-3 font-mono text-xs">
                  {nativeData.raw_crontab}
                </pre>
              </div>
            )}
          </Panel>
        </TabsContent>

        {/* TAB 5: CHATOPS & NOTIFICATION SETTINGS */}
        <TabsContent value="chatops" className="space-y-6">
          <div className="grid gap-6 xl:grid-cols-5">
            <Panel
              title="Cron ChatOps Send Settings"
              icon={Settings2}
              className="xl:col-span-3"
              action={
                <Link to="/ai">
                  <Button variant="outline" size="sm" type="button">
                    <ExternalLink className="h-3.5 w-3.5" />
                    Configure Channels in AI Hub
                  </Button>
                </Link>
              }
            >
              <form onSubmit={handleSaveChatOps} className="space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-secondary/40 p-4">
                  <div className="space-y-0.5">
                    <p className="text-sm font-semibold">Enable Global ChatOps Alerts for Cron Jobs</p>
                    <p className="text-xs text-muted-foreground">
                      When enabled, all cron jobs automatically send alerts to ChatOps based on the rule below (unless overridden per task).
                    </p>
                  </div>
                  <Switch
                    aria-label="Enable global Cron ChatOps"
                    checked={chatopsSettings.enabled}
                    onCheckedChange={(checked) => setChatopsSettings({ ...chatopsSettings, enabled: checked })}
                  />
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="space-y-1.5 text-sm">
                    <span className="block font-medium">Default notify condition</span>
                    <select
                      aria-label="Default ChatOps notify condition"
                      className={inputCls}
                      value={chatopsSettings.default_notify_on}
                      onChange={(e) =>
                        setChatopsSettings({ ...chatopsSettings, default_notify_on: e.target.value as NotifyMode })
                      }
                    >
                      <option value="failure">On failure / timeout (Recommended)</option>
                      <option value="always">Always (every success &amp; failure)</option>
                      <option value="success">On success only</option>
                      <option value="never">Never (task opt-in only)</option>
                    </select>
                  </label>

                  <label className="space-y-1.5 text-sm">
                    <span className="block font-medium">Message prefix</span>
                    <input
                      className={inputCls}
                      value={chatopsSettings.message_prefix}
                      onChange={(e) => setChatopsSettings({ ...chatopsSettings, message_prefix: e.target.value })}
                      placeholder="[CrossPanel Cron]"
                    />
                  </label>
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="flex items-center justify-between gap-3 rounded-lg border border-border/80 bg-secondary/20 px-3.5 py-3">
                    <div>
                      <p className="text-sm font-medium">Include output snippet</p>
                      <p className="text-xs text-muted-foreground">Attach tail of stdout/stderr in alert message</p>
                    </div>
                    <Switch
                      checked={chatopsSettings.include_output}
                      onCheckedChange={(checked) => setChatopsSettings({ ...chatopsSettings, include_output: checked })}
                    />
                  </div>

                  <div className="flex items-center justify-between gap-3 rounded-lg border border-border/80 bg-secondary/20 px-3.5 py-3">
                    <div>
                      <p className="text-sm font-medium">Notify manual &ldquo;Run Now&rdquo;</p>
                      <p className="text-xs text-muted-foreground">Also send alerts when triggered manually</p>
                    </div>
                    <Switch
                      checked={chatopsSettings.notify_manual_runs}
                      onCheckedChange={(checked) =>
                        setChatopsSettings({ ...chatopsSettings, notify_manual_runs: checked })
                      }
                    />
                  </div>
                </div>

                {chatopsSettings.include_output && (
                  <label className="block max-w-xs space-y-1.5 text-sm">
                    <span className="block font-medium">Max output characters (100 - 2000)</span>
                    <input
                      type="number"
                      min={100}
                      max={2000}
                      className={inputCls}
                      value={chatopsSettings.output_max_chars}
                      onChange={(e) =>
                        setChatopsSettings({
                          ...chatopsSettings,
                          output_max_chars: Number(e.target.value) || 600,
                        })
                      }
                    />
                  </label>
                )}

                <div className="space-y-2">
                  <span className="block text-sm font-medium">
                    Default target ChatOps channels{" "}
                    <span className="font-normal text-xs text-muted-foreground">
                      (none selected = broadcast to all enabled &amp; configured channels)
                    </span>
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {chatopsChannels.map((ch) => {
                      const active = chatopsSettings.channels.includes(ch.id);
                      return (
                        <button
                          key={ch.id}
                          type="button"
                          onClick={() =>
                            setChatopsSettings({
                              ...chatopsSettings,
                              channels: toggleChannelInList(chatopsSettings.channels, ch.id),
                            })
                          }
                          className={`inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                            active
                              ? "border-primary bg-primary/20 text-cyan"
                              : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                          }`}
                        >
                          <span
                            className={`h-2 w-2 rounded-full ${
                              ch.configured && ch.enabled
                                ? "bg-success"
                                : ch.configured
                                  ? "bg-warning"
                                  : "bg-muted-foreground/40"
                            }`}
                          />
                          <span>{ch.name}</span>
                          {!ch.configured && <span className="opacity-60">(unconfigured)</span>}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <Button type="submit" disabled={savingChatops}>
                  {savingChatops ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
                  Save ChatOps Settings
                </Button>
              </form>
            </Panel>

            <Panel title="Connected Channels & Test Send" icon={Send} className="xl:col-span-2">
              <div className="space-y-4">
                <div className="space-y-2">
                  {chatopsChannels.length === 0 ? (
                    <p className="text-xs text-muted-foreground">
                      No ChatOps channels loaded. Configure Telegram, Discord, Slack, Teams, Lark, or Webhook in AI Hub → ChatOps.
                    </p>
                  ) : (
                    chatopsChannels.map((ch) => (
                      <div
                        key={ch.id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-border bg-card/60 px-3 py-2.5 text-xs"
                      >
                        <div className="min-w-0">
                          <p className="font-semibold">{ch.display_name || ch.name}</p>
                          {ch.last_message && (
                            <p className="truncate text-[11px] text-muted-foreground">{ch.last_message}</p>
                          )}
                        </div>
                        <Pill tone={ch.configured && ch.enabled ? "success" : ch.configured ? "warning" : "muted"}>
                          {ch.configured && ch.enabled
                            ? "Ready"
                            : ch.configured
                              ? "Disabled"
                              : "Not Set"}
                        </Pill>
                      </div>
                    ))
                  )}
                </div>

                <div className="space-y-2 border-t border-border pt-4">
                  <label className="block space-y-1.5 text-sm">
                    <span className="text-xs font-medium text-muted-foreground">Custom test message (optional)</span>
                    <textarea
                      className={`${inputCls} h-24 resize-y py-2 text-xs`}
                      placeholder="Leave blank to send the default CrossPanel Cron test alert..."
                      value={chatopsTestMsg}
                      onChange={(e) => setChatopsTestMsg(e.target.value)}
                    />
                  </label>
                  <Button
                    type="button"
                    className="w-full"
                    variant="outline"
                    disabled={testingChatops}
                    onClick={() => void handleTestChatOps()}
                  >
                    {testingChatops ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                    Send Test Cron Alert
                  </Button>
                </div>
              </div>
            </Panel>
          </div>
        </TabsContent>
      </Tabs>

      {/* SCRIPT PICKER DIALOG */}
      <Dialog open={pickerOpen} onOpenChange={setPickerOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>Select Script from Library</DialogTitle>
            <DialogDescription>Choose a saved cross-OS script to load into the task editor.</DialogDescription>
          </DialogHeader>
          <div className="max-h-96 space-y-2 overflow-y-auto">
            {compatibleScripts
              .filter((s) => s.enabled)
              .map((script) => (
                <Button
                  key={script.id}
                  variant="outline"
                  className="h-auto w-full flex-col items-start gap-1 whitespace-normal py-3 text-left"
                  onClick={() => {
                    setForm((cur) => ({
                      ...cur,
                      name: cur.name || script.name,
                      shell: script.shell || "auto",
                      script: script.content,
                    }));
                    setPickerOpen(false);
                  }}
                >
                  <div className="flex w-full items-center justify-between gap-2">
                    <span className="font-semibold">{script.name}</span>
                    <span className="font-mono text-xs text-muted-foreground">
                      {script.os_compat} · {script.shell}
                    </span>
                  </div>
                  {script.description && <span className="text-xs text-muted-foreground">{script.description}</span>}
                </Button>
              ))}
            {compatibleScripts.filter((s) => s.enabled).length === 0 && (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No enabled scripts compatible with {formatOsLabel(osInfo?.host_os)}.
              </p>
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* EXECUTION OUTPUT DIALOG */}
      <Dialog open={activeLog !== undefined} onOpenChange={(open) => !open && setActiveLog(undefined)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle className="flex flex-wrap items-center gap-2">
              <span>{activeLog?.task_name}</span>
              {activeLog && <Pill tone={statusTone(activeLog.status)}>{activeLog.status}</Pill>}
              {activeLog?.trigger && <Pill tone="muted">{activeLog.trigger}</Pill>}
            </DialogTitle>
            <DialogDescription>
              {activeLog
                ? `${formatOsLabel(activeLog.os_platform)} · shell: ${activeLog.shell_used || "auto"} · exit code: ${activeLog.exit_code ?? "-"} · ${activeLog.duration_ms}ms · ${formatTimestamp(activeLog.started_at)}`
                : ""}
            </DialogDescription>
          </DialogHeader>
          {activeLog?.chatops_result && (
            <div className="flex items-center gap-2 rounded-lg border border-border bg-secondary/40 px-3 py-2 text-xs">
              <Bell className="h-3.5 w-3.5 text-cyan" />
              <span className="font-medium">ChatOps:</span>
              <span className="text-muted-foreground">{activeLog.chatops_result}</span>
            </div>
          )}
          <div className="flex justify-end">
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                if (activeLog?.output) {
                  void navigator.clipboard?.writeText(activeLog.output);
                  toast.success("Execution output copied");
                }
              }}
            >
              <Copy className="h-3.5 w-3.5" />
              Copy Output
            </Button>
          </div>
          <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-secondary p-4 font-mono text-xs">
            {activeLog?.output || "(No output)"}
          </pre>
        </DialogContent>
      </Dialog>

      {/* DELETE TASK CONFIRMATION */}
      <Dialog open={removing !== undefined} onOpenChange={(open) => !open && setRemoving(undefined)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete Scheduled Task?</DialogTitle>
            <DialogDescription className="break-words">
              Permanently remove &ldquo;{removing?.name}&rdquo;
              {removing?.sync_os ? " and unregister it from the native OS scheduler" : ""}.
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRemoving(undefined)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={() => removing && void handleDeleteTask(removing)}>
              Delete Task
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* CREATE / EDIT SCRIPT MODAL */}
      <Dialog open={scriptModalOpen} onOpenChange={setScriptModalOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>{scriptForm.id === 0 ? "Add Script Template" : "Edit Script Template"}</DialogTitle>
            <DialogDescription>Save a reusable script for Linux, macOS, Windows, or all operating systems.</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveScript} className="space-y-4">
            <label className="block space-y-1.5 text-sm">
              <span className="font-medium">Script name</span>
              <input
                required
                className={inputCls}
                value={scriptForm.name}
                onChange={(e) => setScriptForm({ ...scriptForm, name: e.target.value })}
              />
            </label>
            <label className="block space-y-1.5 text-sm">
              <span className="font-medium">Description</span>
              <input
                className={inputCls}
                value={scriptForm.description}
                onChange={(e) => setScriptForm({ ...scriptForm, description: e.target.value })}
              />
            </label>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="space-y-1.5 text-sm">
                <span className="font-medium">Shell</span>
                <select
                  className={inputCls}
                  value={scriptForm.shell}
                  onChange={(e) => setScriptForm({ ...scriptForm, shell: e.target.value as ShellOption })}
                >
                  {shellOptions.map((sh) => (
                    <option key={sh} value={sh}>
                      {sh}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1.5 text-sm">
                <span className="font-medium">OS Target</span>
                <select
                  className={inputCls}
                  value={scriptForm.os_compat}
                  onChange={(e) => setScriptForm({ ...scriptForm, os_compat: e.target.value })}
                >
                  <option value="all">All OS</option>
                  <option value="unix">Linux / macOS</option>
                  <option value="linux">Linux</option>
                  <option value="mac">macOS</option>
                  <option value="windows">Windows</option>
                </select>
              </label>
              <label className="space-y-1.5 text-sm">
                <span className="font-medium">Category</span>
                <select
                  className={inputCls}
                  value={scriptForm.category}
                  onChange={(e) => setScriptForm({ ...scriptForm, category: e.target.value })}
                >
                  <option value="maintenance">Maintenance</option>
                  <option value="backup">Backup</option>
                  <option value="cleanup">Cleanup</option>
                  <option value="custom">Custom</option>
                </select>
              </label>
            </div>
            <label className="block space-y-1.5 text-sm">
              <span className="font-medium">Script content</span>
              <textarea
                required
                className={`${inputCls} h-40 resize-y py-3 font-mono`}
                value={scriptForm.content}
                onChange={(e) => setScriptForm({ ...scriptForm, content: e.target.value })}
              />
            </label>
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={testingScriptModal || savingScript}
                onClick={() => void handleTestRunScriptModal()}
              >
                {testingScriptModal ? <Loader2 className="h-4 w-4 animate-spin" /> : <FlaskConical className="h-4 w-4" />}
                Test Run
              </Button>
              <Button type="button" variant="outline" onClick={() => setScriptModalOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={savingScript || testingScriptModal}>
                {savingScript && <Loader2 className="h-4 w-4 animate-spin" />}
                Save Script
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
