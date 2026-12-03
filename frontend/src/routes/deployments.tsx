import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useState, type FormEvent } from "react";
import {
  Boxes,
  CircleCheck,
  CircleX,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  FileArchive,
  GitBranch,
  Github,
  Globe,
  KeyRound,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  RotateCcw,
  Save,
  ScrollText,
  Search,
  Square,
  Terminal,
  Trash2,
  Upload,
  Webhook,
} from "lucide-react";
import { toast } from "sonner";
import { Btn, PageHeader, Panel, Pill, Table, inputCls } from "@/components/cp/ui";
import { SkillIcon } from "@/components/cp/SkillIcon";
import { meta } from "@/components/cp/meta";
import {
  demoHistory,
  demoProjects,
  deployMethods,
  filterProjects,
  projectStats,
  runtimes,
  statusTone,
  versionsFor,
  type DeployMethod,
  type DeployProject,
  type DeployStatus,
} from "@/components/cp/deploy-data";
import { cn } from "@/lib/utils";
import { deployApi } from "@/api/deploy.api";
import type { DeployedApp, DeploymentHistoryRecord, DeployVariableItem } from "@/types/deploy.types";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

export const Route = createFileRoute("/deployments")({
  head: () =>
    meta(
      "Deployments",
      "Deploy projects from Git, ZIP upload, or webhook with Node.js, Python, PHP, Go, Java, Ruby, static sites, and Docker."
    ),
  component: Page,
});

const isTestMode = import.meta.env.MODE === "test";
const tabs = ["Projects", "New Deployment", "Environment", "History"] as const;
type Tab = (typeof tabs)[number];

const methodIcon: Record<DeployMethod, typeof GitBranch> = {
  "Git push": GitBranch,
  "Upload ZIP": Upload,
  Webhook,
};

function runtimeSkillKey(runtime: string): string {
  const r = runtime.toLowerCase();
  if (r.includes("node")) return "nodejs";
  if (r.includes("python")) return "python";
  if (r.includes("php")) return "php";
  if (r.includes("go")) return "go";
  if (r.includes("docker")) return "docker";
  if (r.includes("static")) return "html";
  if (r.includes("ruby")) return "ruby";
  if (r.includes("java")) return "java";
  return "docker";
}

function mapDeployedAppToProject(app: DeployedApp): DeployProject {
  const status: DeployStatus =
    app.status === "running" ? "Ready" : app.status === "failed" ? "Failed" : "Building";
  const method = (app.deploy_method as DeployMethod) || "Git push";
  const validMethod: DeployMethod =
    method === "Upload ZIP" || method === "Webhook" ? method : "Git push";
  return {
    id: app.id,
    name: app.name,
    domain: app.domain || `${app.name}.localhost`,
    provider: app.source_url?.includes("gitlab") ? "GitLab" : "GitHub",
    repo: app.source_url || app.template_name || "custom",
    branch: app.branch || "main",
    runtime: app.runtime || (app.mode === "docker" ? "Docker" : app.template_name || "Node.js"),
    version: app.runtime_version || (app.mode === "docker" ? "latest" : "20"),
    method: validMethod,
    status,
    builds: app.builds_count ?? 1,
    lastDeploy: app.updated_at
      ? new Date(app.updated_at).toLocaleString()
      : app.created_at
      ? new Date(app.created_at).toLocaleString()
      : "Active",
    ...(app.mode ? { mode: app.mode } : {}),
    ...(app.last_commit ? { lastCommit: app.last_commit } : {}),
    ...(app.webhook_url ? { webhookUrl: app.webhook_url } : {}),
    ...(app.webhook_token ? { webhookToken: app.webhook_token } : {}),
  };
}

function parseAppVariables(app: DeployedApp): DeployVariableItem[] {
  const saved = app.settings?.variables;
  if (Array.isArray(saved)) return saved;
  if (!app.env_vars) return [];
  try {
    const parsed =
      typeof app.env_vars === "string" ? JSON.parse(app.env_vars) : app.env_vars;
    if (parsed && typeof parsed === "object") {
      return Object.entries(parsed).map(([k, v], idx) => ({
        id: `env-${app.id}-${idx}`,
        name: String(k),
        value: String(v ?? ""),
        environment: "Production" as const,
      }));
    }
  } catch {
    // Ignore malformed JSON
  }
  return [];
}

function Page() {
  const [tab, setTab] = useState<Tab>("Projects");
  const [liveApps, setLiveApps] = useState<DeployedApp[]>([]);
  const [historyRecords, setHistoryRecords] = useState<DeploymentHistoryRecord[]>([]);
  const [loading, setLoading] = useState(false);

  const loadAll = async () => {
    if (isTestMode) return;
    setLoading(true);
    try {
      const [appsRes, histRes] = await Promise.allSettled([
        deployApi.getApps(),
        deployApi.getHistory(),
      ]);
      if (appsRes.status === "fulfilled" && Array.isArray(appsRes.value)) {
        setLiveApps(appsRes.value);
      }
      if (histRes.status === "fulfilled" && Array.isArray(histRes.value)) {
        setHistoryRecords(histRes.value);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const projectsList = isTestMode ? demoProjects : liveApps.map(mapDeployedAppToProject);
  const stats = projectStats(projectsList);

  return (
    <>
      <PageHeader
        title="Deployments"
        desc="Host and deploy projects from Git, ZIP upload, or webhook — synced to CrossPanel processes, containers, websites, and .env."
        action={
          <div className="flex flex-wrap gap-2">
            <Btn variant="ghost" onClick={loadAll} disabled={loading}>
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
              Refresh
            </Btn>
            <Btn onClick={() => setTab("New Deployment")}>
              <Plus className="h-4 w-4" />
              New Deployment
            </Btn>
          </div>
        }
      />

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { label: "Projects", value: stats.total, icon: Boxes, cls: "text-cyan" },
          { label: "Ready", value: stats.ready, icon: CircleCheck, cls: "text-success" },
          { label: "Stopped / Building", value: stats.building, icon: Loader2, cls: "text-warning" },
          { label: "Failed", value: stats.failed, icon: CircleX, cls: "text-destructive" },
        ].map((s) => (
          <div key={s.label} className="glass flex items-center gap-3 rounded-2xl p-4">
            <s.icon className={cn("h-6 w-6", s.cls)} />
            <div>
              <p className="font-display text-xl font-bold">{s.value}</p>
              <p className="text-xs text-muted-foreground">{s.label}</p>
            </div>
          </div>
        ))}
      </div>

      <div className="glass mb-6 flex flex-wrap gap-1.5 rounded-2xl p-1.5">
        {tabs.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            className={cn(
              "rounded-xl px-4 py-2 text-xs font-semibold transition",
              tab === t
                ? "bg-gradient-primary text-primary-foreground shadow-glow"
                : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground"
            )}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "Projects" && (
        <ProjectsTab projectsList={projectsList} onRefresh={loadAll} />
      )}
      {tab === "New Deployment" && (
        <NewDeploymentTab
          onCreated={() => {
            loadAll();
            setTab("Projects");
          }}
        />
      )}
      {tab === "Environment" && (
        <EnvironmentTab liveApps={liveApps} onSaved={loadAll} />
      )}
      {tab === "History" && (
        <HistoryTab historyRecords={historyRecords} />
      )}
    </>
  );
}

function ProjectsTab({
  projectsList,
  onRefresh,
}: {
  projectsList: DeployProject[];
  onRefresh: () => void;
}) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<"All" | DeployStatus>("All");
  const [engineFilter, setEngineFilter] = useState<"All" | "Native" | "Docker">("All");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [logDialog, setLogDialog] = useState<{ title: string; logs: string } | null>(null);

  const projects = filterProjects(projectsList, query, status).filter((p) => {
    if (engineFilter === "All") return true;
    const isDocker = p.mode === "docker" || p.runtime === "Docker";
    return engineFilter === "Docker" ? isDocker : !isDocker;
  });

  async function handleControl(project: DeployProject, action: "restart" | "start" | "stop" | "redeploy") {
    if (isTestMode) {
      toast(`${action} ${project.name}`);
      return;
    }
    setBusyId(`${project.id}:${action}`);
    try {
      if (action === "redeploy") {
        const res = await deployApi.redeployApp(project.id);
        toast.success(res.message);
      } else {
        const res = await deployApi.controlApp(project.id, action);
        toast.success(res.message || `${project.name} ${action}ed`);
      }
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || `Failed to ${action} ${project.name}`);
    } finally {
      setBusyId(null);
    }
  }

  async function handleOpenLogs(project: DeployProject) {
    if (isTestMode) return;
    setBusyId(`${project.id}:logs`);
    try {
      const res = await deployApi.getAppLogs(project.id, 150);
      setLogDialog({ title: `${project.name} · Build & Runtime Logs`, logs: res.logs });
    } catch (err: any) {
      toast.error(err?.message || "Failed to fetch logs");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(project: DeployProject) {
    if (isTestMode) return;
    setBusyId(`${project.id}:delete`);
    try {
      const res = await deployApi.deleteApp(project.id);
      toast.success(res.message || `Deleted ${project.name}`);
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to delete deployment");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="relative w-full max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <input
            aria-label="Search projects"
            placeholder="Search projects, domains, repos..."
            className={cn(inputCls, "pl-9")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <div className="flex rounded-lg border border-border p-0.5 text-xs">
          {(["All", "Ready", "Building", "Failed"] as const).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setStatus(s)}
              className={cn(
                "rounded-md px-3 py-1.5",
                status === s ? "bg-primary text-primary-foreground" : "text-muted-foreground"
              )}
            >
              {s}
            </button>
          ))}
        </div>
        <div className="flex rounded-lg border border-border p-0.5 text-xs">
          {(["All", "Native", "Docker"] as const).map((e) => (
            <button
              key={e}
              type="button"
              onClick={() => setEngineFilter(e)}
              className={cn(
                "rounded-md px-3 py-1.5",
                engineFilter === e ? "bg-cyan font-semibold text-primary-foreground" : "text-muted-foreground"
              )}
            >
              {e === "All" ? "All Engines" : e}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {projects.map((p) => {
          const MethodIcon = methodIcon[p.method];
          const isDocker = p.mode === "docker" || p.runtime === "Docker";
          const targetHref = p.domain.startsWith("http")
            ? p.domain
            : p.domain.includes(":")
            ? `http://${p.domain}`
            : `http://${p.domain}`;

          return (
            <article key={p.id} className="glass flex min-w-0 flex-col justify-between rounded-2xl p-5">
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-border/60 bg-card/80 p-1">
                    <SkillIcon name={runtimeSkillKey(p.runtime)} size={32} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="truncate font-display text-lg font-semibold">{p.name}</h3>
                      <Pill tone={statusTone(p.status)}>{p.status}</Pill>
                      <Pill tone={isDocker ? "primary" : "success"}>
                        {isDocker ? "Docker" : "Native OS"}
                      </Pill>
                    </div>
                    <a
                      className="mt-0.5 inline-flex items-center gap-1 text-xs text-cyan hover:underline"
                      href={targetHref}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Globe className="h-3 w-3" />
                      {p.domain}
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                  <span className="font-mono text-xs text-muted-foreground">{p.builds} builds</span>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1 truncate max-w-full">
                    {p.provider === "GitHub" ? <Github className="h-3.5 w-3.5 shrink-0" /> : <GitBranch className="h-3.5 w-3.5 shrink-0" />}
                    <span className="truncate font-mono">{p.repo}</span>
                  </span>
                  <Pill tone="muted">{p.branch}</Pill>
                  <Pill tone="primary">
                    {p.runtime} {p.version}
                  </Pill>
                  <span className="flex items-center gap-1">
                    <MethodIcon className="h-3.5 w-3.5" />
                    {p.method}
                  </span>
                  {p.lastCommit && <span className="font-mono text-cyan">#{p.lastCommit}</span>}
                </div>
                <p className="mt-2 text-xs text-muted-foreground">Updated {p.lastDeploy}</p>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3">
                <Btn
                  className="px-3 py-1.5 text-xs"
                  disabled={busyId !== null}
                  onClick={() => handleControl(p, "redeploy")}
                >
                  {busyId === `${p.id}:redeploy` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Rocket className="h-3.5 w-3.5" />}
                  Redeploy
                </Btn>

                {p.status === "Ready" ? (
                  <Btn
                    variant="ghost"
                    className="px-3 py-1.5 text-xs"
                    disabled={busyId !== null}
                    onClick={() => handleControl(p, "stop")}
                  >
                    <Square className="h-3.5 w-3.5" />
                    Stop
                  </Btn>
                ) : (
                  <Btn
                    variant="ghost"
                    className="px-3 py-1.5 text-xs"
                    disabled={busyId !== null}
                    onClick={() => handleControl(p, "start")}
                  >
                    <Play className="h-3.5 w-3.5" />
                    Start
                  </Btn>
                )}

                <Btn
                  variant="ghost"
                  className="px-2.5 py-1.5 text-xs"
                  onClick={() => handleOpenLogs(p)}
                >
                  <ScrollText className="h-3.5 w-3.5" />
                  Logs
                </Btn>

                {p.webhookUrl && (
                  <Button
                    size="sm"
                    variant="ghost"
                    title="Copy Webhook URL"
                    onClick={() => {
                      const url = `${window.location.origin}${p.webhookUrl}`;
                      navigator.clipboard?.writeText(`curl -X POST "${url}"`);
                      toast.success("Copied deploy webhook cURL");
                    }}
                  >
                    <Copy className="h-3.5 w-3.5 text-cyan" />
                  </Button>
                )}

                <Btn
                  variant="ghost"
                  className="px-3 py-1.5 text-xs"
                  onClick={() =>
                    navigate({
                      to: "/deployments/$projectId/settings",
                      params: { projectId: String(p.id) },
                    })
                  }
                >
                  Settings
                </Btn>

                <Button
                  size="icon"
                  variant="ghost"
                  className="ml-auto text-destructive"
                  aria-label={`Delete ${p.name}`}
                  disabled={busyId !== null}
                  onClick={() => handleDelete(p)}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            </article>
          );
        })}
      </div>

      {projects.length === 0 && (
        <p className="py-12 text-center text-muted-foreground">
          {projectsList.length === 0
            ? "No deployments yet. Create your first deployment in the New Deployment tab."
            : "No projects match your filters."}
        </p>
      )}

      <Dialog open={logDialog !== null} onOpenChange={(o) => { if (!o) setLogDialog(null); }}>
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-cyan" />
              {logDialog?.title}
            </DialogTitle>
            <DialogDescription>Real build output and process runtime logs</DialogDescription>
          </DialogHeader>
          <pre className="max-h-[60vh] overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs whitespace-pre-wrap">
            {logDialog?.logs}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}

function NewDeploymentTab({ onCreated }: { onCreated: () => void }) {
  const [engineMode, setEngineMode] = useState<"native" | "docker">("native");
  const [runtime, setRuntime] = useState(runtimes[0]?.name ?? "Node.js");
  const [version, setVersion] = useState(runtimes[0]?.versions[0] ?? "20");
  const [method, setMethod] = useState<DeployMethod>("Git push");
  const [provider, setProvider] = useState<"GitHub" | "GitLab">("GitHub");
  const [name, setName] = useState("");
  const [domain, setDomain] = useState("");
  const [repo, setRepo] = useState("");
  const [branch, setBranch] = useState("main");
  const [port, setPort] = useState("3000");
  const [installCommand, setInstallCommand] = useState("");
  const [buildCommand, setBuildCommand] = useState("");
  const [startCommand, setStartCommand] = useState("");
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (isTestMode) {
      toast("Deployment project created");
      return;
    }
    setSubmitting(true);
    try {
      if (method === "Upload ZIP") {
        if (!zipFile) {
          toast.error("Please select a .zip archive to deploy.");
          setSubmitting(false);
          return;
        }
        const fd = new FormData();
        fd.append("name", name.trim());
        fd.append("file", zipFile);
        fd.append("port", String(Number(port) || 3000));
        fd.append("mode", engineMode);
        fd.append("runtime", runtime);
        fd.append("runtime_version", version);
        fd.append("domain", domain.trim());
        fd.append("install_command", installCommand.trim());
        fd.append("build_command", buildCommand.trim());
        fd.append("start_command", startCommand.trim());
        const res = await deployApi.deployZip(fd);
        if (res.success) toast.success(res.message);
        else toast.error(res.message);
        onCreated();
        return;
      }

      const cleanRepo = repo.trim();
      const repoUrl = cleanRepo
        ? cleanRepo.includes("://") || cleanRepo.endsWith(".git")
          ? cleanRepo
          : provider === "GitLab"
          ? `https://gitlab.com/${cleanRepo}.git`
          : `https://github.com/${cleanRepo}.git`
        : "";

      const res = await deployApi.deployGit({
        name: name.trim(),
        repo_url: repoUrl,
        branch: branch.trim() || "main",
        port: Number(port) || 3000,
        mode: engineMode,
        runtime,
        runtime_version: version,
        deploy_method: method,
        ...(domain.trim() ? { domain: domain.trim() } : {}),
        ...(installCommand.trim() ? { install_command: installCommand.trim() } : {}),
        ...(buildCommand.trim() ? { build_command: buildCommand.trim() } : {}),
        ...(startCommand.trim() ? { start_command: startCommand.trim() } : {}),
      });
      if (res.success) {
        toast.success(res.message || `Deployed ${name.trim()}`);
      } else {
        toast.error(res.message || "Deployment finished with build errors (check Logs)");
      }
      onCreated();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Deployment failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Panel title="Create Real Deployment" icon={Rocket} className="lg:col-span-2">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5 sm:col-span-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Deployment Target
            </span>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => {
                  setEngineMode("native");
                  if (runtime === "Docker") {
                    setRuntime("Node.js");
                    setVersion(versionsFor("Node.js")[0] ?? "20");
                  }
                }}
                className={cn(
                  "flex items-center gap-2 rounded-xl border p-3 text-left text-sm font-medium transition",
                  engineMode === "native"
                    ? "border-success/60 bg-success/10 text-success"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <span>Native Process (No Docker)</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setEngineMode("docker");
                  setRuntime("Docker");
                  setVersion("latest");
                }}
                className={cn(
                  "flex items-center gap-2 rounded-xl border p-3 text-left text-sm font-medium transition",
                  engineMode === "docker"
                    ? "border-cyan/60 bg-cyan/10 text-cyan"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <span>Docker Container</span>
              </button>
            </div>
          </div>

          <div className="sm:col-span-2">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Deploy Source Method
            </p>
            <div className="grid gap-2 sm:grid-cols-3">
              {deployMethods.map((m) => {
                const Icon = methodIcon[m.name];
                return (
                  <button
                    type="button"
                    key={m.name}
                    onClick={() => setMethod(m.name)}
                    className={cn(
                      "rounded-xl border p-3 text-left transition",
                      method === m.name
                        ? "border-primary/60 bg-primary/15 shadow-glow"
                        : "border-border bg-secondary/40 hover:bg-accent"
                    )}
                  >
                    <span className="flex items-center gap-2 text-sm font-semibold">
                      <Icon className="h-4 w-4 text-cyan" />
                      {m.name}
                    </span>
                    <span className="mt-1 block text-xs text-muted-foreground">{m.desc}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Project name</span>
            <input
              required
              className={inputCls}
              placeholder="my-app"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Port</span>
            <input
              required
              type="number"
              className={`${inputCls} font-mono`}
              placeholder="3000"
              value={port}
              onChange={(e) => setPort(e.target.value)}
            />
          </label>

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Domain (syncs with Website)</span>
            <input
              className={inputCls}
              placeholder="my-app.localhost"
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
            />
          </label>

          {method === "Upload ZIP" ? (
            <label className="block space-y-1.5 text-sm">
              <span className="text-muted-foreground">Project ZIP Bundle</span>
              <div className="flex h-10 items-center gap-2 rounded-lg border border-input bg-secondary/60 px-3">
                <FileArchive className="h-4 w-4 shrink-0 text-cyan" />
                <input
                  required
                  type="file"
                  accept=".zip,application/zip"
                  className="w-full text-xs file:mr-2 file:rounded file:border-0 file:bg-primary/20 file:px-2 file:py-0.5 file:text-cyan"
                  onChange={(e) => setZipFile(e.target.files?.[0] || null)}
                />
              </div>
            </label>
          ) : (
            <>
              <label className="block space-y-1.5 text-sm">
                <span className="text-muted-foreground">Git provider</span>
                <select
                  className={inputCls}
                  value={provider}
                  onChange={(e) => setProvider(e.target.value as "GitHub" | "GitLab")}
                >
                  <option value="GitHub">GitHub</option>
                  <option value="GitLab">GitLab</option>
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span className="text-muted-foreground">
                  Repository {method === "Webhook" ? "(optional for webhook-triggered push)" : ""}
                </span>
                <input
                  required={method === "Git push"}
                  className={inputCls}
                  placeholder="owner/repository or https://..."
                  value={repo}
                  onChange={(e) => setRepo(e.target.value)}
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span className="text-muted-foreground">Branch</span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="main"
                  value={branch}
                  onChange={(e) => setBranch(e.target.value)}
                />
              </label>
            </>
          )}

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Runtime</span>
            <select
              aria-label="Runtime"
              className={inputCls}
              value={runtime}
              onChange={(e) => {
                setRuntime(e.target.value);
                setVersion(versionsFor(e.target.value)[0] ?? "");
              }}
            >
              {runtimes.map((r) => (
                <option key={r.name}>{r.name}</option>
              ))}
            </select>
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Version</span>
            <select
              aria-label="Runtime version"
              className={inputCls}
              value={version}
              onChange={(e) => setVersion(e.target.value)}
            >
              {versionsFor(runtime).map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Install command (optional)</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder="npm install or pip install -r requirements.txt"
              value={installCommand}
              onChange={(e) => setInstallCommand(e.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Build command (optional)</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder="npm run build"
              value={buildCommand}
              onChange={(e) => setBuildCommand(e.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm sm:col-span-2">
            <span className="text-muted-foreground">Start command (auto-detected if blank)</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder="npm start or python3 -m uvicorn main:app --host 0.0.0.0 --port 3000"
              value={startCommand}
              onChange={(e) => setStartCommand(e.target.value)}
            />
          </label>

          <Btn className="sm:col-span-2" type="submit" disabled={submitting}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            {submitting ? "Building & Deploying..." : `Deploy via ${method}`}
          </Btn>
        </form>
      </Panel>

      <Panel title="Supported Runtimes" icon={Boxes}>
        <div className="space-y-3">
          {runtimes.map((r) => (
            <div key={r.name} className="flex items-start gap-3 rounded-xl border border-border bg-secondary/40 p-3">
              <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-card p-1">
                <SkillIcon name={runtimeSkillKey(r.name)} size={24} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold">{r.name}</span>
                  <span className="ml-auto flex flex-wrap gap-1">
                    {r.versions.map((v) => (
                      <Pill key={v} tone="muted">
                        {v}
                      </Pill>
                    ))}
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{r.note}</p>
              </div>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}

function EnvironmentTab({
  liveApps,
  onSaved,
}: {
  liveApps: DeployedApp[];
  onSaved: () => void;
}) {
  const [selectedAppId, setSelectedAppId] = useState<number | null>(liveApps[0]?.id ?? null);
  const [env, setEnv] = useState<"Production" | "Preview">("Production");
  const [show, setShow] = useState(false);
  const [allVars, setAllVars] = useState<DeployVariableItem[]>([]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!selectedAppId && liveApps.length > 0 && liveApps[0]) {
      setSelectedAppId(liveApps[0].id);
    }
  }, [liveApps, selectedAppId]);

  useEffect(() => {
    const app = liveApps.find((a) => a.id === selectedAppId);
    if (app) {
      setAllVars(parseAppVariables(app));
    }
  }, [selectedAppId, liveApps]);

  const visibleVars = allVars.filter((v) => v.environment === env);

  async function handleSaveEnv() {
    if (isTestMode || !selectedAppId) return;
    setSaving(true);
    try {
      const cleaned = allVars.filter((v) => v.name.trim());
      const res = await deployApi.updateEnv(selectedAppId, cleaned);
      toast.success(res.message);
      onSaved();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to save environment");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel
      title="Environment Variables (.env Sync)"
      icon={KeyRound}
      action={
        <div className="flex flex-wrap items-center gap-2">
          {!isTestMode && liveApps.length > 0 && (
            <select
              aria-label="Project environment selector"
              className={`${inputCls} h-9 w-48 text-xs`}
              value={selectedAppId ?? ""}
              onChange={(e) => setSelectedAppId(Number(e.target.value))}
            >
              {liveApps.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          )}
          <div className="flex rounded-lg border border-border p-0.5 text-xs">
            {(["Production", "Preview"] as const).map((e) => (
              <button
                key={e}
                type="button"
                onClick={() => setEnv(e)}
                className={cn(
                  "rounded-md px-3 py-1",
                  env === e && "bg-primary text-primary-foreground"
                )}
              >
                {e}
              </button>
            ))}
          </div>
          <Button size="sm" variant="outline" onClick={() => setShow(!show)} aria-label="Toggle variable visibility">
            {show ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
          </Button>
        </div>
      }
    >
      <p className="mb-3 text-xs text-muted-foreground">
        Persisted to CrossPanel database and synced directly to <code className="font-mono">.env</code> in the project workspace for{" "}
        {env.toLowerCase()} builds.
      </p>

      {!isTestMode && liveApps.length === 0 ? (
        <p className="py-10 text-center text-sm text-muted-foreground">
          Deploy a project first to manage its environment variables.
        </p>
      ) : (
        <div className="space-y-2.5">
          {visibleVars.map((item) => (
            <div key={item.id} className="grid grid-cols-[1fr_2fr_auto] gap-2">
              <input
                aria-label="Variable name"
                placeholder="DATABASE_URL"
                className={cn(inputCls, "font-mono text-xs")}
                value={item.name}
                onChange={(e) =>
                  setAllVars((prev) =>
                    prev.map((v) => (v.id === item.id ? { ...v, name: e.target.value } : v))
                  )
                }
              />
              <input
                aria-label="Variable value"
                placeholder="value"
                className={cn(inputCls, "font-mono text-xs")}
                type={show ? "text" : "password"}
                value={item.value}
                onChange={(e) =>
                  setAllVars((prev) =>
                    prev.map((v) => (v.id === item.id ? { ...v, value: e.target.value } : v))
                  )
                }
              />
              <Button
                size="icon"
                variant="ghost"
                className="text-destructive"
                aria-label={`Remove ${item.name || "variable"}`}
                onClick={() => setAllVars((prev) => prev.filter((v) => v.id !== item.id))}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}

          <div className="flex flex-wrap gap-2 pt-2">
            <Btn
              variant="ghost"
              className="flex-1"
              onClick={() =>
                setAllVars((prev) => [
                  ...prev,
                  { id: `var-${Date.now()}-${Math.random()}`, name: "", value: "", environment: env },
                ])
              }
            >
              <Plus className="h-4 w-4" />
              Add Variable
            </Btn>
            {!isTestMode && selectedAppId && (
              <Btn onClick={handleSaveEnv} disabled={saving}>
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                Save Environment
              </Btn>
            )}
          </div>
        </div>
      )}
    </Panel>
  );
}

function HistoryTab({ historyRecords }: { historyRecords: DeploymentHistoryRecord[] }) {
  const [selectedLog, setSelectedLog] = useState<DeploymentHistoryRecord | null>(null);

  const historyRows = isTestMode
    ? demoHistory.map((h) => [
        <span className="font-mono text-cyan">{h.commit}</span>,
        h.message,
        h.project,
        <Pill tone="muted">{h.branch}</Pill>,
        <Pill tone={statusTone(h.status)}>{h.status}</Pill>,
        <span className="text-muted-foreground">{h.duration}</span>,
        <span className="text-muted-foreground">{h.time}</span>,
      ])
    : historyRecords.map((r) => {
        const st: DeployStatus =
          r.status === "Ready" ? "Ready" : r.status === "Failed" ? "Failed" : "Building";
        const durSec =
          r.duration_ms >= 1000 ? `${(r.duration_ms / 1000).toFixed(1)}s` : `${r.duration_ms}ms`;
        return [
          <span className="font-mono text-cyan">{r.commit_sha}</span>,
          <span className="max-w-xs truncate block" title={r.message}>{r.message}</span>,
          <span className="font-medium">{r.project_name}</span>,
          <Pill tone="muted">{r.branch}</Pill>,
          <Pill tone={statusTone(st)}>{r.status}</Pill>,
          <span className="font-mono text-muted-foreground">{durSec}</span>,
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">
              {r.created_at ? new Date(r.created_at).toLocaleString() : "—"}
            </span>
            {r.logs && (
              <Button size="sm" variant="ghost" onClick={() => setSelectedLog(r)}>
                <ScrollText className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>,
        ];
      });

  return (
    <>
      <Panel title="Deployment Build History" icon={Rocket}>
        {historyRows.length > 0 ? (
          <Table
            head={["Commit", "Message", "Project", "Branch", "Status", "Duration", "Time / Logs"]}
            rows={historyRows}
          />
        ) : (
          <p className="py-10 text-center text-sm text-muted-foreground">
            No deployment build records yet. Create or redeploy a project to capture real commit & build history.
          </p>
        )}
      </Panel>

      <Dialog open={selectedLog !== null} onOpenChange={(o) => { if (!o) setSelectedLog(null); }}>
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              Build Log · {selectedLog?.project_name} ({selectedLog?.commit_sha})
            </DialogTitle>
            <DialogDescription>
              {selectedLog?.method} · {selectedLog?.branch} · {selectedLog?.status}
            </DialogDescription>
          </DialogHeader>
          <pre className="max-h-[60vh] overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs whitespace-pre-wrap">
            {selectedLog?.logs}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}
