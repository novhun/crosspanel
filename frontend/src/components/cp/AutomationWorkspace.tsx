import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Box,
  Boxes,
  CheckCircle2,
  Clock3,
  Copy,
  Download,
  FileCode2,
  FileText,
  Layers,
  ListTodo,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCw,
  Search,
  Server,
  Settings2,
  Square,
  Terminal,
  Trash2,
  Workflow,
} from "lucide-react";
import { toast } from "sonner";
import {
  automationApi,
  type AutomationOverviewResponse,
  type K8sClusterOverview,
} from "@/api/automation.api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PageHeader, Panel, Pill, Table, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { confirmAction } from "./ConfirmActionDialog";
import {
  automationRuns,
  automationSchedule,
  automationTasks,
  automationTypes,
  newAutomationTask,
  validateAutomationTask,
  type AutomationRun,
  type AutomationTask,
  type AutomationType,
} from "./automation-data";

const taskBrandName = (type: AutomationType) =>
  type === "Jenkins Pipeline"
    ? "jenkins"
    : type === "Ansible Playbook"
      ? "ansible"
      : type === "Terraform Workspace"
        ? "terraform"
        : type === "Kubernetes Manifest"
          ? "kubernetes"
          : "bash";

const taskIcon = (type: AutomationType) =>
  type === "Jenkins Pipeline"
    ? Workflow
    : type === "Ansible Playbook"
      ? FileCode2
      : type === "Terraform Workspace"
        ? Layers
        : type === "Kubernetes Manifest"
          ? Boxes
          : Terminal;

const tone = (status: string) =>
  status === "Success" || status === "Ready" || status === "Running" && false
    ? ("success" as const)
    : status === "Failed" || status === "NotReady"
      ? ("danger" as const)
      : status === "Running" || status === "Pending"
        ? ("warning" as const)
        : ("muted" as const);

const isTestMode = import.meta.env.MODE === "test";
const notify = (message: string) => toast(message);

export function AutomationWorkspace() {
  const [tasks, setTasks] = useState<AutomationTask[]>(isTestMode ? automationTasks : []);
  const [runs, setRuns] = useState<AutomationRun[]>(isTestMode ? automationRuns : []);
  const [tools, setTools] = useState<AutomationOverviewResponse["tools"] | null>(null);
  const [k8s, setK8s] = useState<K8sClusterOverview | null>(null);
  const [k8sNamespace, setK8sNamespace] = useState("all");
  const [k8sLoading, setK8sLoading] = useState(false);
  const [podLogsModal, setPodLogsModal] = useState<{ namespace: string; pod: string; logs: string } | null>(null);

  const [tab, setTab] = useState("tasks");
  const [loading, setLoading] = useState(false);
  const [installingTool, setInstallingTool] = useState<string | null>(null);
  const [runningTaskId, setRunningTaskId] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("All types");
  const [status, setStatus] = useState("All statuses");
  const [draft, setDraft] = useState<AutomationTask>();
  const [error, setError] = useState("");
  const [remove, setRemove] = useState<AutomationTask>();
  const [pending, setPending] = useState<AutomationTask>();
  const [dryRun, setDryRun] = useState(true);
  const [output, setOutput] = useState<AutomationRun>();
  const [preferences, setPreferences] = useState({ concurrency: "2", retention: "30", approval: true, notifications: true });
  const [savedPreferences, setSavedPreferences] = useState(preferences);

  const loadOverview = useCallback(async (silent = false) => {
    if (isTestMode) return;
    if (!silent) setLoading(true);
    try {
      const data = await automationApi.getOverview();
      setTasks(data.tasks ?? []);
      setRuns(data.runs ?? []);
      setTools(data.tools);
      if (data.preferences) {
        setPreferences(data.preferences);
        setSavedPreferences(data.preferences);
      }
    } catch {
      if (!silent) toast.error("Failed to load automation data from backend");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  const loadK8s = useCallback(async (ns: string) => {
    if (isTestMode) return;
    setK8sLoading(true);
    try {
      const data = await automationApi.getK8sOverview(ns);
      setK8s(data);
    } catch {
      toast.error("Failed to inspect Kubernetes cluster");
    } finally {
      setK8sLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isTestMode) return;
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    if (isTestMode || tab !== "kubernetes") return;
    void loadK8s(k8sNamespace);
  }, [tab, k8sNamespace, loadK8s]);

  function edit(task?: AutomationTask, type: AutomationType = "Jenkins Pipeline") {
    setDraft(task ? { ...task } : newAutomationTask(type));
    setError("");
  }

  function start(task: AutomationTask) {
    setPending(task);
    setDryRun(true);
  }

  function cancel(run: AutomationRun) {
    setRuns((current) =>
      current.map((item) =>
        item.id === run.id
          ? { ...item, status: "Canceled", output: `${item.output}\n[canceled] Run marked as canceled` }
          : item,
      ),
    );
    setTasks((current) => current.map((task) => (task.id === run.taskId ? { ...task, status: "Never run" } : task)));
    notify("Run canceled");
  }

  async function saveDraft() {
    if (!draft) return;
    const issue = validateAutomationTask(draft);
    if (issue) {
      setError(issue);
      return;
    }

    if (isTestMode) {
      setTasks((current) =>
        draft.id
          ? current.map((task) => (task.id === draft.id ? { ...draft, name: draft.name.trim() } : task))
          : [...current, { ...draft, name: draft.name.trim(), id: Math.max(0, ...current.map((task) => task.id)) + 1 }],
      );
      setDraft(undefined);
      notify("Task saved in preview");
      return;
    }

    try {
      const { id: _id, status: _st, ...payload } = draft;
      if (draft.id) {
        const res = await automationApi.updateTask(draft.id, { ...payload, name: draft.name.trim() });
        setTasks(res.tasks);
      } else {
        const res = await automationApi.createTask({ ...payload, name: draft.name.trim() });
        setTasks(res.tasks);
      }
      setDraft(undefined);
      toast.success("Automation task saved");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save task");
    }
  }

  async function toggleTaskEnabled(task: AutomationTask, enabled: boolean) {
    if (isTestMode) {
      setTasks((current) => current.map((item) => (item.id === task.id ? { ...item, enabled } : item)));
      notify("Task preference saved in preview");
      return;
    }
    try {
      const { id: _id, status: _st, ...rest } = task;
      const res = await automationApi.updateTask(task.id, { ...rest, enabled });
      setTasks(res.tasks);
      toast.success(`${task.name} ${enabled ? "enabled" : "disabled"}`);
    } catch {
      toast.error("Failed to update task state");
    }
  }

  async function duplicateTask(task: AutomationTask) {
    if (isTestMode) {
      const next = { ...task, id: Math.max(0, ...tasks.map((item) => item.id)) + 1, name: `${task.name} copy`, status: "Never run" as const };
      setTasks((current) => [...current, next]);
      notify("Task duplicated in preview");
      return;
    }
    try {
      const { id: _id, status: _st, ...rest } = task;
      const res = await automationApi.createTask({ ...rest, name: `${task.name} copy` });
      setTasks(res.tasks);
      toast.success("Task duplicated");
    } catch {
      toast.error("Failed to duplicate task");
    }
  }

  async function deleteTaskConfirmed() {
    if (!remove) return;
    if (isTestMode) {
      setTasks((current) => current.filter((task) => task.id !== remove.id));
      setRemove(undefined);
      notify("Task deleted from preview");
      return;
    }
    try {
      const res = await automationApi.deleteTask(remove.id);
      setTasks(res.tasks);
      setRemove(undefined);
      toast.success("Task deleted");
    } catch {
      toast.error("Failed to delete task");
    }
  }

  async function executePendingTask() {
    if (!pending) return;
    if (isTestMode) {
      const run: AutomationRun = {
        id: Math.max(0, ...runs.map((item) => item.id)) + 1,
        taskId: pending.id,
        name: pending.name,
        type: pending.type,
        status: "Success",
        trigger: dryRun ? "Dry-run preview" : "Manual preview",
        duration: "0s · simulated",
        time: `Preview · ${new Date().toLocaleTimeString()}`,
        output: `[preview] Task: ${pending.name}\n[preview] Target: ${pending.target}\n[preview] Mode: ${dryRun ? "dry run" : "manual"}\n[preview] Definition staged\n[preview] Simulated success — no commands, hosts or services contacted`,
      };
      setRuns((current) => [run, ...current]);
      setTasks((current) => current.map((task) => (task.id === pending.id ? { ...task, status: "Success" } : task)));
      setPending(undefined);
      setOutput(run);
      notify("Simulated run added to history");
      return;
    }

    const targetTask = pending;
    setPending(undefined);
    setRunningTaskId(targetTask.id);
    try {
      const res = await automationApi.runTask(targetTask.id, { dry_run: dryRun });
      setOutput(res.run);
      if (res.success) toast.success(`${targetTask.name} completed`);
      else toast.error(`${targetTask.name} failed — inspect output`);
      await loadOverview(true);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Execution failed");
    } finally {
      setRunningTaskId(null);
    }
  }

  async function handleTerraformAction(task: AutomationTask, action: "init" | "validate" | "plan" | "apply" | "destroy" | "state") {
    if (isTestMode) return;
    if (action === "apply" || action === "destroy") {
      const isDestroy = action === "destroy";
      const confirmed = await confirmAction({
        title: isDestroy
          ? `Destroy Terraform Infrastructure for "${task.name}"?`
          : `Apply Terraform Changes for "${task.name}"?`,
        description: isDestroy
          ? `Confirm executing "terraform destroy" in workspace "${task.name}" (${task.target}).`
          : `Confirm executing "terraform apply" to provision or modify real infrastructure defined by "${task.name}".`,
        target: `${task.name} · terraform ${action}`,
        category: isDestroy ? "Destructive Infrastructure Action" : "Infrastructure Provisioning",
        impact: isDestroy
          ? "CRITICAL: All cloud and server resources managed by this Terraform state will be permanently destroyed."
          : "Real cloud infrastructure and host configurations will be created, modified, or replaced immediately.",
        tone: isDestroy ? "danger" : "warning",
        confirmLabel: isDestroy ? "Yes, Destroy Infrastructure" : "Yes, Apply Terraform",
        ...(isDestroy ? { requireText: "DESTROY" } : {}),
      });
      if (!confirmed) return;
    }
    setRunningTaskId(task.id);
    try {
      const res = await automationApi.runTerraform(task.id, action);
      setOutput(res.run);
      if (res.success) toast.success(`terraform ${action} succeeded for ${task.name}`);
      else toast.error(`terraform ${action} failed — check output`);
      await loadOverview(true);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : `terraform ${action} failed`);
    } finally {
      setRunningTaskId(null);
    }
  }

  async function handleK8sManifestAction(task: AutomationTask, action: "apply" | "diff" | "delete") {
    if (isTestMode) return;
    if (action === "apply" || action === "delete") {
      const isDelete = action === "delete";
      const confirmed = await confirmAction({
        title: isDelete
          ? `Delete Kubernetes Resources for "${task.name}"?`
          : `Apply Kubernetes Manifest "${task.name}"?`,
        description: isDelete
          ? `Confirm running "kubectl delete" against cluster target "${task.target}" for manifest "${task.name}".`
          : `Confirm running "kubectl apply" to deploy or update Kubernetes resources for "${task.name}".`,
        target: `${task.name} · kubectl ${action}`,
        category: "Kubernetes Cluster Control",
        impact: isDelete
          ? "Kubernetes deployments, services, or pods declared in this manifest will be terminated immediately."
          : "Live cluster resources will be created or patched according to this manifest.",
        tone: isDelete ? "danger" : "warning",
        confirmLabel: isDelete ? "Yes, Delete Resources" : "Yes, Apply Manifest",
      });
      if (!confirmed) return;
    }
    setRunningTaskId(task.id);
    try {
      const res = await automationApi.runK8sManifest(task.id, action);
      setOutput(res.run);
      if (res.success) toast.success(`kubectl ${action} completed for ${task.name}`);
      else toast.error(`kubectl ${action} failed — check output`);
      await loadOverview(true);
      await loadK8s(k8sNamespace);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : `kubectl ${action} failed`);
    } finally {
      setRunningTaskId(null);
    }
  }

  async function handleViewPodLogs(namespace: string, pod: string) {
    try {
      const res = await automationApi.getK8sPodLogs(namespace, pod, 150);
      setPodLogsModal({ namespace, pod, logs: res.logs || "(no logs)" });
    } catch {
      toast.error("Failed to fetch pod logs");
    }
  }

  async function handleRestartDeployment(namespace: string, name: string) {
    const confirmed = await confirmAction({
      title: `Rollout Restart Deployment "${name}"?`,
      description: `Confirm triggering a Kubernetes rollout restart for deployment "${name}" in namespace "${namespace}".`,
      target: `${namespace}/${name}`,
      category: "Kubernetes Rollout",
      impact: "Pods in this deployment will be cycled and replaced according to its rollout strategy.",
      tone: "warning",
      confirmLabel: "Yes, Restart Deployment",
    });
    if (!confirmed) return;
    try {
      await automationApi.restartK8sDeployment(namespace, name);
      toast.success(`Rollout restart triggered for ${namespace}/${name}`);
      await loadK8s(k8sNamespace);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Restart failed");
    }
  }

  async function handleScaleDeployment(namespace: string, name: string, replicas: number) {
    const safeReplicas = Math.max(0, replicas);
    const confirmed = await confirmAction({
      title: `Scale Deployment "${name}" to ${safeReplicas} Replica(s)?`,
      description: `Confirm scaling Kubernetes deployment "${namespace}/${name}" to ${safeReplicas} pod replica(s).`,
      target: `${namespace}/${name} -> ${safeReplicas} replicas`,
      category: "Kubernetes Scaling",
      impact:
        safeReplicas === 0
          ? "Scaling to 0 replicas will take all pods for this workload offline immediately."
          : "Kubernetes will immediately schedule or terminate pods to match the requested replica count.",
      tone: safeReplicas === 0 ? "danger" : "warning",
      confirmLabel: `Yes, Scale to ${safeReplicas}`,
    });
    if (!confirmed) return;
    try {
      await automationApi.scaleK8sDeployment(namespace, name, safeReplicas);
      toast.success(`Scaled ${namespace}/${name} to ${safeReplicas} replicas`);
      await loadK8s(k8sNamespace);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Scale failed");
    }
  }

  async function savePreferences() {
    if (isTestMode) {
      setSavedPreferences({ ...preferences });
      notify("Automation preferences saved in preview");
      return;
    }
    try {
      await automationApi.savePreferences(preferences);
      setSavedPreferences({ ...preferences });
      toast.success("Automation preferences saved");
    } catch {
      toast.error("Failed to save preferences");
    }
  }

  async function handleToolInstall(tool: "terraform" | "kubectl" | "helm" | "ansible", action: "install" | "uninstall") {
    if (isTestMode) return;
    const isUninstall = action === "uninstall";
    const confirmed = await confirmAction({
      title: isUninstall ? `Uninstall ${tool} CLI?` : `Install ${tool} CLI?`,
      description: isUninstall
        ? `Confirm removing "${tool}" from this host's DevOps automation toolchain.`
        : `Confirm installing "${tool}" onto this host for DevOps automation workflows.`,
      target: tool,
      category: "DevOps Toolchain",
      impact: isUninstall
        ? "Existing automation tasks or playbooks requiring this CLI will fail until reinstalled."
        : "The package manager will download and install this CLI binary.",
      tone: isUninstall ? "danger" : "info",
      confirmLabel: isUninstall ? `Yes, Uninstall ${tool}` : `Yes, Install ${tool}`,
    });
    if (!confirmed) return;
    setInstallingTool(`${tool}:${action}`);
    try {
      const res =
        action === "install"
          ? await automationApi.installTool(tool)
          : await automationApi.uninstallTool(tool);
      if (res.tools) setTools(res.tools);
      if (res.success) {
        toast.success(res.message || `${tool} ${action === "install" ? "installed" : "uninstalled"}`);
      } else {
        toast.error(res.message || `Failed to ${action} ${tool}`);
      }
      if (tool === "kubectl" && tab === "kubernetes") {
        await loadK8s(k8sNamespace);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : `Failed to ${action} ${tool}`);
    } finally {
      setInstallingTool(null);
    }
  }

  const filtered = tasks.filter(
    (task) =>
      `${task.name} ${task.type} ${task.target}`.toLowerCase().includes(query.trim().toLowerCase()) &&
      (tab !== "pipelines" || task.type === "Jenkins Pipeline") &&
      (tab !== "playbooks" || task.type === "Ansible Playbook") &&
      (tab !== "terraform" || task.type === "Terraform Workspace") &&
      (tab !== "kubernetes" || task.type === "Kubernetes Manifest") &&
      (typeFilter === "All types" || task.type === typeFilter) &&
      (status === "All statuses" ||
        (status === "Enabled" && task.enabled) ||
        (status === "Disabled" && !task.enabled) ||
        task.status === status),
  );

  const history = runs.filter(
    (run) =>
      `${run.name} ${run.type} ${run.trigger}`.toLowerCase().includes(query.trim().toLowerCase()) &&
      (status === "All statuses" || run.status === status),
  );

  const terraformTasks = tasks.filter((t) => t.type === "Terraform Workspace");
  const k8sManifests = tasks.filter((t) => t.type === "Kubernetes Manifest");

  return (
    <>
      <PageHeader
        title="DevOps Automation"
        desc="Jenkins pipelines, Ansible playbooks, Terraform workspaces & Kubernetes cluster management"
        action={
          <Button
            size="sm"
            variant="outline"
            disabled={loading}
            onClick={() => {
              if (isTestMode) {
                notify("Automation status refreshed");
              } else {
                void loadOverview();
                if (tab === "kubernetes") void loadK8s(k8sNamespace);
              }
            }}
          >
            <RefreshCw className={loading ? "animate-spin" : ""} />
            Refresh
          </Button>
        }
      />

      {/* Live Tool Readiness & One-Click Install / Uninstall Panel (in live mode) */}
      {!isTestMode && tools && (
        <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {(
            [
              { key: "terraform" as const, iconKey: "terraform", fallback: Layers, label: "Terraform / OpenTofu", info: tools.terraform, desc: "HCL IaC engine" },
              { key: "kubectl" as const, iconKey: "kubernetes", fallback: Boxes, label: "Kubernetes (kubectl)", info: tools.kubectl, desc: "Cluster & YAML CLI" },
              { key: "helm" as const, iconKey: "helm", fallback: Box, label: "Helm", info: tools.helm, desc: "K8s chart manager" },
              { key: "ansible" as const, iconKey: "ansible", fallback: FileCode2, label: "Ansible", info: tools.ansible, desc: "Playbook automation" },
            ]
          ).map(({ key, iconKey, fallback, label, info, desc }) => {
            const isBusy = installingTool?.startsWith(`${key}:`) ?? false;
            return (
              <div key={key} className="flex items-center justify-between gap-3 rounded-lg border border-border bg-card px-3.5 py-3">
                <div className="flex min-w-0 items-center gap-3">
                  <SkillIcon name={iconKey} size={36} fallbackIcon={fallback} alt={`${label} logo`} />
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-xs font-semibold">{label}</span>
                      <Pill tone={info.installed ? "success" : "muted"}>{info.installed ? "Ready" : "Missing"}</Pill>
                    </div>
                    <p className="mt-1 truncate font-mono text-[11px] text-muted-foreground" title={info.version}>
                      {info.installed ? info.version : desc}
                    </p>
                  </div>
                </div>
                {info.installed ? (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={isBusy || installingTool !== null}
                    onClick={() => void handleToolInstall(key, "uninstall")}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-destructive" />
                    {isBusy ? "..." : "Uninstall"}
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    disabled={isBusy || installingTool !== null}
                    onClick={() => void handleToolInstall(key, "install")}
                  >
                    <Download className={`h-3.5 w-3.5 ${isBusy ? "animate-bounce" : ""}`} />
                    {isBusy ? "Installing..." : "Install"}
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="mb-6 grid grid-cols-2 gap-x-4 gap-y-5 border-y border-border py-5 lg:grid-cols-4">
        {[
          { label: "All tasks", value: tasks.length, icon: ListTodo, color: "text-cyan", detail: `${tasks.filter((task) => task.enabled).length} enabled` },
          { label: "Terraform & K8s", value: terraformTasks.length + k8sManifests.length, icon: Layers, color: "text-primary", detail: `${terraformTasks.length} Terraform · ${k8sManifests.length} K8s` },
          { label: "Running", value: runs.filter((run) => run.status === "Running").length + (runningTaskId ? 1 : 0), icon: Activity, color: "text-cyan", detail: isTestMode ? "Simulated runs" : "Active executions" },
          { label: "Successful runs", value: runs.filter((run) => run.status === "Success").length, icon: CheckCircle2, color: "text-success", detail: `${runs.length} total logged runs` },
        ].map((stat) => (
          <div key={stat.label}>
            <p className="flex items-center gap-2 text-xs text-muted-foreground">
              <stat.icon className={`size-4 ${stat.color}`} />
              {stat.label}
            </p>
            <p className="mt-2 font-display text-2xl font-semibold">{stat.value}</p>
            <p className="mt-1 text-xs text-muted-foreground">{stat.detail}</p>
          </div>
        ))}
      </div>

      <Tabs
        value={tab}
        onValueChange={(value) => {
          setTab(value);
          setTypeFilter("All types");
          setStatus("All statuses");
          setQuery("");
        }}
      >
        <TabsList className="mb-5 flex h-auto w-full flex-wrap justify-start gap-1 rounded-none border-b border-border bg-transparent p-0 pb-2">
          {[
            { value: "tasks", label: "All Tasks", icon: ListTodo },
            { value: "pipelines", label: "Pipelines", icon: Workflow },
            { value: "playbooks", label: "Playbooks", icon: FileCode2 },
            { value: "terraform", label: "Terraform", icon: Layers },
            { value: "kubernetes", label: "Kubernetes", icon: Boxes },
            { value: "history", label: "History", icon: Clock3 },
            { value: "settings", label: "Settings", icon: Settings2 },
          ].map((item) => (
            <TabsTrigger key={item.value} value={item.value} className="gap-2">
              <item.icon className="size-4" />
              {item.label}
            </TabsTrigger>
          ))}
        </TabsList>

        {tab !== "settings" && tab !== "kubernetes" && (
          <div className="mb-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-semibold">
                {tab === "tasks"
                  ? "Task library"
                  : tab === "pipelines"
                    ? "Jenkins pipelines"
                    : tab === "playbooks"
                      ? "Ansible playbooks"
                      : tab === "terraform"
                        ? "Terraform workspaces (HCL)"
                        : "Run history"}
              </h2>
              {tab !== "history" && (
                <Button
                  size="sm"
                  onClick={() =>
                    edit(
                      undefined,
                      tab === "playbooks"
                        ? "Ansible Playbook"
                        : tab === "terraform"
                          ? "Terraform Workspace"
                          : "Jenkins Pipeline",
                    )
                  }
                >
                  <Plus />
                  {tab === "playbooks"
                    ? "Add Playbook"
                    : tab === "pipelines"
                      ? "Add Pipeline"
                      : tab === "terraform"
                        ? "Add Workspace"
                        : "Add Task"}
                </Button>
              )}
            </div>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_auto_auto]">
              <label className="relative sm:col-span-2 xl:col-span-1">
                <Search className="absolute left-3 top-3 size-4 text-muted-foreground" />
                <input
                  aria-label="Search automation"
                  placeholder="Search tasks or targets…"
                  className={`${inputCls} pl-9`}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              {tab === "tasks" && (
                <select aria-label="Task type filter" className={inputCls} value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
                  {["All types", ...automationTypes].map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              )}
              <select aria-label="Automation status filter" className={inputCls} value={status} onChange={(e) => setStatus(e.target.value)}>
                {(tab === "history"
                  ? ["All statuses", "Success", "Running", "Failed", "Canceled"]
                  : ["All statuses", "Enabled", "Disabled", "Success", "Running", "Failed", "Never run"]
                ).map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </div>
          </div>
        )}

        {/* Tasks / Pipelines / Playbooks */}
        {["tasks", "pipelines", "playbooks"].map((view) => (
          <TabsContent key={view} value={view}>
            <div className="grid gap-4 xl:grid-cols-2">
              {filtered.map((task) => {
                const Icon = taskIcon(task.type);
                const lastRun = runs.find((run) => run.taskId === task.id);
                const isRunning = runningTaskId === task.id || runs.some((run) => run.taskId === task.id && run.status === "Running");
                return (
                  <article key={task.id} aria-label={`${task.name} task`} className="min-w-0 rounded-lg border border-border bg-card p-4 sm:p-5">
                    <div className="flex items-start gap-3">
                      <SkillIcon
                        name={taskBrandName(task.type)}
                        size={40}
                        fallbackIcon={Icon}
                        alt={`${task.type} icon`}
                      />
                      <div className="min-w-0 flex-1">
                        <h3 className="break-all text-sm font-semibold">{task.name}</h3>
                        <p className="mt-1 text-xs text-muted-foreground">{task.type}</p>
                      </div>
                      <Pill tone={tone(task.status)}>{isRunning ? "Running" : task.status}</Pill>
                    </div>
                    <div className="my-4 space-y-2 border-y border-border py-4 text-xs text-muted-foreground">
                      <p className="break-words">
                        Target <span className="ml-2 text-foreground">{task.target}</span>
                      </p>
                      {task.type === "Jenkins Pipeline" && (
                        <p>
                          Branch <span className="ml-2 font-mono text-foreground">{task.branch}</span>
                        </p>
                      )}
                      <p className="flex items-start gap-2">
                        <Clock3 className="size-3.5 shrink-0" />
                        <span>{automationSchedule(task)}</span>
                      </p>
                    </div>
                    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <span className="text-muted-foreground">
                        Timeout {task.timeout}m · {task.retries} retries
                      </span>
                      <label className="flex items-center gap-2 text-muted-foreground">
                        Enabled
                        <Switch
                          aria-label={`Enable ${task.name}`}
                          checked={task.enabled}
                          onCheckedChange={(enabled) => void toggleTaskEnabled(task, enabled)}
                        />
                      </label>
                    </div>
                    <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                      <Button size="sm" disabled={!task.enabled || isRunning} onClick={() => start(task)}>
                        <Play />
                        {task.type === "Jenkins Pipeline" ? "Build Now" : "Run"}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => edit(task)}>
                        <Pencil />
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={!lastRun}
                        onClick={() => {
                          if (lastRun) setOutput(lastRun);
                        }}
                      >
                        <FileText />
                        Logs
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={`Duplicate ${task.name}`}
                        title="Duplicate task"
                        onClick={() => void duplicateTask(task)}
                      >
                        <Copy />
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        className="ml-auto text-destructive"
                        aria-label={`Delete ${task.name}`}
                        title="Delete task"
                        onClick={() => setRemove(task)}
                      >
                        <Trash2 />
                      </Button>
                    </div>
                  </article>
                );
              })}
            </div>
            {filtered.length === 0 && <p className="py-12 text-center text-muted-foreground">No matching tasks.</p>}
          </TabsContent>
        ))}

        {/* Terraform Workspaces Tab */}
        <TabsContent value="terraform">
          <div className="grid gap-4 xl:grid-cols-2">
            {filtered.map((task) => {
              const lastRun = runs.find((run) => run.taskId === task.id);
              const busy = runningTaskId === task.id;
              return (
                <article key={task.id} className="min-w-0 rounded-lg border border-border bg-card p-5">
                  <div className="flex items-start gap-3">
                    <SkillIcon name="terraform" size={40} fallbackIcon={Layers} alt="Terraform logo" />
                    <div className="min-w-0 flex-1">
                      <h3 className="break-all text-sm font-semibold">{task.name}</h3>
                      <p className="mt-0.5 text-xs text-muted-foreground">Terraform HCL · State: {task.target}</p>
                    </div>
                    <Pill tone={tone(task.status)}>{busy ? "Running" : task.status}</Pill>
                  </div>

                  <pre className="my-4 max-h-36 overflow-auto rounded-md border border-border bg-secondary/50 p-3 font-mono text-[11px] leading-5 text-muted-foreground">
                    {task.content}
                  </pre>

                  <div className="flex flex-wrap gap-1.5 border-t border-border pt-4">
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void handleTerraformAction(task, "init")}>
                      Init
                    </Button>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void handleTerraformAction(task, "validate")}>
                      Validate
                    </Button>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void handleTerraformAction(task, "plan")}>
                      Plan
                    </Button>
                    <Button size="sm" disabled={busy || !task.enabled} onClick={() => void handleTerraformAction(task, "apply")}>
                      <Play className="h-3.5 w-3.5" />
                      Apply
                    </Button>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void handleTerraformAction(task, "state")}>
                      State
                    </Button>
                    <Button size="sm" variant="destructive" disabled={busy} onClick={() => void handleTerraformAction(task, "destroy")}>
                      Destroy
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => edit(task)}>
                      <Pencil className="h-3.5 w-3.5" />
                      Edit
                    </Button>
                    <Button size="sm" variant="ghost" disabled={!lastRun} onClick={() => lastRun && setOutput(lastRun)}>
                      <FileText className="h-3.5 w-3.5" />
                      Logs
                    </Button>
                  </div>
                </article>
              );
            })}
          </div>
          {filtered.length === 0 && (
            <Panel className="py-12 text-center text-sm text-muted-foreground">
              No Terraform workspaces configured yet. Click <strong>Add Workspace</strong> to create a `.tf` HCL workspace.
            </Panel>
          )}
        </TabsContent>

        {/* Kubernetes Cluster & Manifests Tab */}
        <TabsContent value="kubernetes" className="space-y-6">
          <Panel className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <SkillIcon name="kubernetes" size={28} fallbackIcon={Boxes} alt="Kubernetes logo" />
                <h2 className="text-base font-semibold">Live Kubernetes Cluster</h2>
                <Pill tone={k8s?.connected ? "success" : "warning"}>
                  {k8s?.connected ? `Connected · ${k8s.current_context}` : k8s?.installed ? "Cluster Unreachable" : "kubectl Not Installed"}
                </Pill>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {k8s && k8s.contexts.length > 0 && (
                  <select
                    aria-label="Kubernetes context"
                    className={`${inputCls} w-auto`}
                    value={k8s.current_context}
                    onChange={async (e) => {
                      try {
                        await automationApi.switchK8sContext(e.target.value);
                        toast.success(`Switched context to ${e.target.value}`);
                        await loadK8s(k8sNamespace);
                      } catch {
                        toast.error("Failed to switch kubeconfig context");
                      }
                    }}
                  >
                    {k8s.contexts.map((ctx) => (
                      <option key={ctx} value={ctx}>
                        {ctx}
                      </option>
                    ))}
                  </select>
                )}
                <select
                  aria-label="Kubernetes namespace"
                  className={`${inputCls} w-auto`}
                  value={k8sNamespace}
                  onChange={(e) => setK8sNamespace(e.target.value)}
                >
                  <option value="all">All namespaces</option>
                  {(k8s?.namespaces ?? ["default"]).map((ns) => (
                    <option key={ns} value={ns}>
                      {ns}
                    </option>
                  ))}
                </select>
                <Button size="sm" variant="outline" onClick={() => void loadK8s(k8sNamespace)} disabled={k8sLoading}>
                  <RefreshCw className={`h-3.5 w-3.5 ${k8sLoading ? "animate-spin" : ""}`} />
                  Refresh Cluster
                </Button>
                <Button size="sm" onClick={() => edit(undefined, "Kubernetes Manifest")}>
                  <Plus className="h-3.5 w-3.5" />
                  Add Manifest
                </Button>
              </div>
            </div>

            {k8s && !k8s.connected && (
              <p className="mt-3 rounded-md border border-border bg-secondary/40 p-3 font-mono text-xs text-muted-foreground">
                {k8s.message}
              </p>
            )}

            {k8s && k8s.connected && (
              <div className="mt-5 space-y-5">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {[
                    { label: "Nodes", value: k8s.nodes.length, icon: Server },
                    { label: "Pods", value: k8s.pods.length, icon: Box },
                    { label: "Deployments", value: k8s.deployments.length, icon: Layers },
                    { label: "Services", value: k8s.services.length, icon: Activity },
                  ].map((m) => (
                    <div key={m.label} className="rounded-lg border border-border bg-secondary/30 p-3">
                      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                        <m.icon className="h-3.5 w-3.5 text-sky-400" />
                        {m.label}
                      </p>
                      <p className="mt-1 font-mono text-xl font-semibold">{m.value}</p>
                    </div>
                  ))}
                </div>

                {k8s.deployments.length > 0 && (
                  <div>
                    <h3 className="mb-2 text-sm font-semibold">Deployments</h3>
                    <Table
                      head={["Name", "Namespace", "Ready / Desired", "Actions"]}
                      rows={k8s.deployments.map((d) => [
                        <span className="font-mono text-xs font-medium">{d.name}</span>,
                        <span className="text-xs text-muted-foreground">{d.namespace}</span>,
                        <Pill tone={d.ready >= d.desired && d.desired > 0 ? "success" : "warning"}>
                          {d.ready}/{d.desired}
                        </Pill>,
                        <div className="flex flex-wrap gap-1">
                          <Button size="sm" variant="outline" onClick={() => void handleScaleDeployment(d.namespace, d.name, d.desired + 1)}>
                            +1
                          </Button>
                          <Button size="sm" variant="outline" disabled={d.desired <= 0} onClick={() => void handleScaleDeployment(d.namespace, d.name, d.desired - 1)}>
                            -1
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => void handleRestartDeployment(d.namespace, d.name)}>
                            <RotateCw className="h-3.5 w-3.5" />
                            Restart
                          </Button>
                        </div>,
                      ])}
                    />
                  </div>
                )}

                {k8s.pods.length > 0 && (
                  <div>
                    <h3 className="mb-2 text-sm font-semibold">Pods</h3>
                    <Table
                      head={["Pod", "Namespace", "Phase", "Ready", "Restarts", ""]}
                      rows={k8s.pods.map((p) => [
                        <span className="font-mono text-xs font-medium">{p.name}</span>,
                        <span className="text-xs text-muted-foreground">{p.namespace}</span>,
                        <Pill tone={p.phase === "Running" || p.phase === "Succeeded" ? "success" : "warning"}>{p.phase}</Pill>,
                        <span className="font-mono text-xs">{p.ready}</span>,
                        <span className="font-mono text-xs">{p.restarts}</span>,
                        <Button size="sm" variant="ghost" onClick={() => void handleViewPodLogs(p.namespace, p.name)}>
                          <FileText className="h-3.5 w-3.5" />
                          Logs
                        </Button>,
                      ])}
                    />
                  </div>
                )}
              </div>
            )}
          </Panel>

          {/* Saved Kubernetes YAML Manifests */}
          <div>
            <h3 className="mb-3 text-base font-semibold">Saved Kubernetes Manifests ({k8sManifests.length})</h3>
            <div className="grid gap-4 xl:grid-cols-2">
              {k8sManifests.map((task) => {
                const lastRun = runs.find((run) => run.taskId === task.id);
                const busy = runningTaskId === task.id;
                return (
                  <article key={task.id} className="min-w-0 rounded-lg border border-border bg-card p-5">
                    <div className="flex items-start gap-3">
                      <SkillIcon name="kubernetes" size={40} fallbackIcon={Boxes} alt="Kubernetes logo" />
                      <div className="min-w-0 flex-1">
                        <h4 className="break-all text-sm font-semibold">{task.name}</h4>
                        <p className="mt-0.5 text-xs text-muted-foreground">Namespace: {task.target}</p>
                      </div>
                      <Pill tone={tone(task.status)}>{busy ? "Running" : task.status}</Pill>
                    </div>
                    <pre className="my-3 max-h-36 overflow-auto rounded-md border border-border bg-secondary/50 p-3 font-mono text-[11px] leading-5 text-muted-foreground">
                      {task.content}
                    </pre>
                    <div className="flex flex-wrap gap-1.5 border-t border-border pt-3">
                      <Button size="sm" disabled={busy || !task.enabled} onClick={() => void handleK8sManifestAction(task, "apply")}>
                        <Play className="h-3.5 w-3.5" />
                        Apply
                      </Button>
                      <Button size="sm" variant="outline" disabled={busy} onClick={() => void handleK8sManifestAction(task, "diff")}>
                        Diff
                      </Button>
                      <Button size="sm" variant="destructive" disabled={busy} onClick={() => void handleK8sManifestAction(task, "delete")}>
                        Delete Resource
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => edit(task)}>
                        <Pencil className="h-3.5 w-3.5" />
                        Edit
                      </Button>
                      <Button size="sm" variant="ghost" disabled={!lastRun} onClick={() => lastRun && setOutput(lastRun)}>
                        <FileText className="h-3.5 w-3.5" />
                        Logs
                      </Button>
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        </TabsContent>

        {/* History Tab */}
        <TabsContent value="history">
          <div className="space-y-3">
            {history.map((run) => (
              <article key={run.id} className="flex min-w-0 flex-wrap items-center gap-4 rounded-lg border border-border bg-card p-4">
                <div className="min-w-0 flex-1 basis-40">
                  <h3 className="break-all text-sm font-semibold">
                    {run.name} <span className="font-mono text-xs text-muted-foreground">#{run.id}</span>
                  </h3>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {run.type} · {run.trigger}
                  </p>
                  <p className="mt-2 text-xs text-muted-foreground">
                    {run.time} · {run.duration}
                  </p>
                </div>
                <Pill tone={tone(run.status)}>{run.status}</Pill>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="outline" onClick={() => setOutput(run)}>
                    <FileText />
                    Logs
                  </Button>
                  {run.status === "Running" ? (
                    <Button size="sm" variant="outline" onClick={() => cancel(run)}>
                      <Square />
                      Cancel run
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={!tasks.some((task) => task.id === run.taskId && task.enabled) || runs.some((item) => item.taskId === run.taskId && item.status === "Running")}
                      onClick={() => {
                        const task = tasks.find((item) => item.id === run.taskId);
                        if (task) start(task);
                      }}
                    >
                      <RefreshCw />
                      Rerun
                    </Button>
                  )}
                </div>
              </article>
            ))}
          </div>
          {history.length === 0 && <p className="py-12 text-center text-muted-foreground">No matching runs.</p>}
        </TabsContent>

        {/* Settings Tab */}
        <TabsContent value="settings">
          <div className="max-w-2xl space-y-5">
            <h2 className="font-semibold">Workspace preferences</h2>
            <div className="grid gap-4 sm:grid-cols-2">
              {[
                { key: "concurrency" as const, label: "Concurrent runs", min: 1, max: 10 },
                { key: "retention" as const, label: "History retention (days)", min: 1, max: 365 },
              ].map((field) => (
                <label key={field.key} className="block space-y-2 text-sm">
                  <span>{field.label}</span>
                  <input
                    aria-label={field.label}
                    type="number"
                    min={field.min}
                    max={field.max}
                    className={inputCls}
                    value={preferences[field.key]}
                    onChange={(e) => setPreferences({ ...preferences, [field.key]: e.target.value })}
                  />
                </label>
              ))}
            </div>
            {[
              { key: "approval" as const, label: "Approval preference" },
              { key: "notifications" as const, label: "Run notifications" },
            ].map((field) => (
              <label key={field.key} className="flex items-center justify-between border-b border-border py-4 text-sm">
                {field.label}
                <Switch
                  aria-label={field.label}
                  checked={preferences[field.key]}
                  onCheckedChange={(value) => setPreferences({ ...preferences, [field.key]: value })}
                />
              </label>
            ))}
            <div className="flex flex-wrap gap-2">
              <Button
                disabled={
                  !/^\d+$/.test(preferences.concurrency) ||
                  Number(preferences.concurrency) < 1 ||
                  Number(preferences.concurrency) > 10 ||
                  !/^\d+$/.test(preferences.retention) ||
                  Number(preferences.retention) < 1 ||
                  Number(preferences.retention) > 365
                }
                onClick={() => void savePreferences()}
              >
                Save Preferences
              </Button>
              <Button variant="outline" onClick={() => setPreferences({ ...savedPreferences })}>
                Discard Changes
              </Button>
            </div>
          </div>
        </TabsContent>
      </Tabs>

      {/* Edit / Add Task Dialog */}
      <Dialog open={draft !== undefined} onOpenChange={(open) => { if (!open) setDraft(undefined); }}>
        <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{draft?.id ? "Edit Task" : "Add Task"}</DialogTitle>
            <DialogDescription>Configure Jenkins, Ansible, Terraform HCL, Kubernetes YAML, or Shell Script automation.</DialogDescription>
          </DialogHeader>
          {draft && (
            <Tabs defaultValue="general">
              <TabsList className="mb-4">
                <TabsTrigger value="general">General</TabsTrigger>
                <TabsTrigger value="definition">Definition</TabsTrigger>
                <TabsTrigger value="schedule">Schedule</TabsTrigger>
              </TabsList>
              <TabsContent value="general" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>Task name</span>
                  <input aria-label="Task name" className={inputCls} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
                </label>
                <label className="block space-y-2 text-sm">
                  <span>Task type</span>
                  <select
                    aria-label="Task type"
                    className={inputCls}
                    value={draft.type}
                    onChange={(e) => {
                      const type = automationTypes.find((value) => value === e.target.value);
                      if (type) setDraft({ ...draft, type, content: newAutomationTask(type).content, target: newAutomationTask(type).target });
                    }}
                  >
                    {automationTypes.map((value) => (
                      <option key={value}>{value}</option>
                    ))}
                  </select>
                </label>
                <label className="block space-y-2 text-sm">
                  <span>
                    {draft.type === "Kubernetes Manifest"
                      ? "Target namespace"
                      : draft.type === "Terraform Workspace"
                        ? "State backend / workspace"
                        : "Target group / host"}
                  </span>
                  <input aria-label="Target group" className={inputCls} value={draft.target} onChange={(e) => setDraft({ ...draft, target: e.target.value })} />
                </label>
                {draft.type === "Jenkins Pipeline" && (
                  <label className="block space-y-2 text-sm">
                    <span>Branch</span>
                    <input aria-label="Branch" className={inputCls} value={draft.branch} onChange={(e) => setDraft({ ...draft, branch: e.target.value })} />
                  </label>
                )}
                <label className="flex items-center justify-between text-sm">
                  Enabled
                  <Switch aria-label="Task enabled" checked={draft.enabled} onCheckedChange={(enabled) => setDraft({ ...draft, enabled })} />
                </label>
              </TabsContent>
              <TabsContent value="definition" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>
                    {draft.type === "Jenkins Pipeline"
                      ? "Jenkinsfile"
                      : draft.type === "Ansible Playbook"
                        ? "Playbook YAML"
                        : draft.type === "Terraform Workspace"
                          ? "Terraform HCL (main.tf)"
                          : draft.type === "Kubernetes Manifest"
                            ? "Kubernetes Manifest YAML"
                            : "Script content"}
                  </span>
                  <textarea
                    aria-label="Task definition"
                    spellCheck={false}
                    className="min-h-56 w-full rounded-lg border border-input bg-secondary/60 p-3 font-mono text-xs leading-6 outline-none focus:ring-2 focus:ring-ring"
                    value={draft.content}
                    onChange={(e) => setDraft({ ...draft, content: e.target.value })}
                  />
                </label>
                <div className="grid grid-cols-2 gap-3">
                  {[
                    { key: "timeout" as const, label: "Timeout (minutes)" },
                    { key: "retries" as const, label: "Retries" },
                  ].map((field) => (
                    <label key={field.key} className="block space-y-2 text-sm">
                      <span>{field.label}</span>
                      <input
                        aria-label={field.label}
                        type="number"
                        className={inputCls}
                        value={draft[field.key]}
                        onChange={(e) => setDraft({ ...draft, [field.key]: e.target.value })}
                      />
                    </label>
                  ))}
                </div>
                <p className="text-xs text-warning">Prohibited: shutdown, init 0, mkfs, passwd, chpasswd, --stdin, mkfs.ext, mke2fs.</p>
              </TabsContent>
              <TabsContent value="schedule" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>Trigger</span>
                  <select
                    aria-label="Trigger"
                    className={inputCls}
                    value={draft.schedule}
                    onChange={(e) => setDraft({ ...draft, schedule: e.target.value === "Daily" ? "Daily" : e.target.value === "Weekly" ? "Weekly" : "Manual" })}
                  >
                    {["Manual", "Daily", "Weekly"].map((value) => (
                      <option key={value}>{value}</option>
                    ))}
                  </select>
                </label>
                {draft.schedule !== "Manual" && (
                  <>
                    <label className="block space-y-2 text-sm">
                      <span>Execution time</span>
                      <input aria-label="Execution time" type="time" className={inputCls} value={draft.time} onChange={(e) => setDraft({ ...draft, time: e.target.value })} />
                    </label>
                    {draft.schedule === "Weekly" && (
                      <label className="block space-y-2 text-sm">
                        <span>Weekday</span>
                        <select aria-label="Weekday" className={inputCls} value={draft.day} onChange={(e) => setDraft({ ...draft, day: e.target.value })}>
                          {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day) => (
                            <option key={day}>{day}</option>
                          ))}
                        </select>
                      </label>
                    )}
                    <label className="block space-y-2 text-sm">
                      <span>Timezone</span>
                      <select aria-label="Timezone" className={inputCls} value={draft.timezone} onChange={(e) => setDraft({ ...draft, timezone: e.target.value })}>
                        {["UTC", "Asia/Phnom_Penh", "Asia/Bangkok", "America/New_York"].map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    </label>
                  </>
                )}
                <label className="flex items-center justify-between text-sm">
                  Notify on completion
                  <Switch aria-label="Notify on completion" checked={draft.notify} onCheckedChange={(value) => setDraft({ ...draft, notify: value })} />
                </label>
              </TabsContent>
              {error && (
                <p role="alert" className="mt-4 text-sm text-destructive">
                  {error}
                </p>
              )}
              <div className="mt-6 flex justify-end gap-2 border-t border-border pt-4">
                <Button variant="outline" onClick={() => setDraft(undefined)}>
                  Cancel
                </Button>
                <Button onClick={() => void saveDraft()}>Save Task</Button>
              </div>
            </Tabs>
          )}
        </DialogContent>
      </Dialog>

      {/* Run Confirmation Dialog */}
      <Dialog open={pending !== undefined} onOpenChange={(open) => { if (!open) setPending(undefined); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{isTestMode ? "Run task preview?" : `Execute ${pending?.type}?`}</DialogTitle>
            <DialogDescription className="break-all">
              {pending?.name} · {pending?.target}
            </DialogDescription>
          </DialogHeader>
          <label className="flex items-center justify-between text-sm">
            {isTestMode ? "Dry-run preview" : "Dry-run / Plan / Diff mode"}
            <Switch aria-label="Dry-run preview" checked={dryRun} onCheckedChange={setDryRun} />
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setPending(undefined)}>
              Cancel
            </Button>
            <Button onClick={() => void executePendingTask()}>
              <Play />
              {isTestMode ? "Run Preview" : dryRun ? "Run Dry-Run" : "Execute Now"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Execution Output Dialog */}
      <Dialog open={output !== undefined} onOpenChange={(open) => { if (!open) setOutput(undefined); }}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle className="break-all">
              {output?.name} · #{output?.id}
            </DialogTitle>
            <DialogDescription>
              {output ? `${output.type} · ${output.trigger} · ${output.time} (${output.duration})` : ""}
            </DialogDescription>
          </DialogHeader>
          <Pill tone={tone(output?.status ?? "")}>{output?.status}</Pill>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-6">
            {output?.output}
          </pre>
        </DialogContent>
      </Dialog>

      {/* Kubernetes Pod Logs Dialog */}
      <Dialog open={podLogsModal !== null} onOpenChange={(open) => { if (!open) setPodLogsModal(null); }}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle className="font-mono text-sm">
              Pod Logs · {podLogsModal?.namespace}/{podLogsModal?.pod}
            </DialogTitle>
            <DialogDescription>Latest 150 lines from kubectl logs</DialogDescription>
          </DialogHeader>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-5">
            {podLogsModal?.logs}
          </pre>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Dialog */}
      <Dialog open={remove !== undefined} onOpenChange={(open) => { if (!open) setRemove(undefined); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete Task?</DialogTitle>
            <DialogDescription className="break-all">{remove?.name} · Run history remains preserved.</DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRemove(undefined)}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={() => void deleteTaskConfirmed()}>
              Delete Task
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
