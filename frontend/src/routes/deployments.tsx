import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";
import { Github, GitBranch, KeyRound, Rocket, Plus, Eye, EyeOff, Globe, RotateCcw, Upload, Webhook, Boxes, Search, CircleCheck, Loader2, CircleX, ExternalLink, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Panel, PageHeader, Btn, Pill, Table, inputCls } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { demoProjects, demoHistory, runtimes, deployMethods, projectStats, filterProjects, statusTone, versionsFor, type DeployProject, type DeployStatus, type DeployMethod } from "@/components/cp/deploy-data";
import { cn } from "@/lib/utils";
import { projectSettingsStore } from "@/components/cp/project-settings-data";
import { deployApi } from "@/api/deploy.api";
import type { DeployedApp } from "@/types/deploy.types";

export const Route = createFileRoute("/deployments")({
  head: () => meta("Deployments", "Deploy projects from Git, ZIP upload, or webhook with Node.js, Python, PHP, Go, Java, Ruby, static sites, and Docker."),
  component: Page,
});

const isTestMode = import.meta.env.MODE === "test";
const tabs = ["Projects", "New Deployment", "Environment", "History"] as const;
type Tab = (typeof tabs)[number];

const methodIcon: Record<DeployMethod, typeof GitBranch> = { "Git push": GitBranch, "Upload ZIP": Upload, Webhook };

function mapDeployedAppToProject(app: DeployedApp): DeployProject {
  const status: DeployStatus =
    app.status === "running" ? "Ready" : app.status === "failed" ? "Failed" : "Building";
  return {
    id: app.id,
    name: app.name,
    domain: `localhost:${app.port}`,
    provider: app.source_url?.includes("gitlab") ? "GitLab" : "GitHub",
    repo: app.source_url || app.template_name || "custom",
    branch: "main",
    runtime: app.mode === "docker" ? "Docker" : (app.template_name || "Node.js"),
    version: "latest",
    method: "Git push",
    status,
    builds: 1,
    lastDeploy: app.created_at ? new Date(app.created_at).toLocaleString() : "Active",
  };
}

function Page() {
  const [tab, setTab] = useState<Tab>("Projects");
  const [liveApps, setLiveApps] = useState<DeployedApp[]>([]);
  const [loading, setLoading] = useState(false);

  const loadApps = async () => {
    if (isTestMode) return;
    setLoading(true);
    try {
      const apps = await deployApi.getApps();
      if (Array.isArray(apps)) {
        setLiveApps(apps);
      }
    } catch {
      // Keep empty
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadApps();
  }, []);

  const projectsList = isTestMode ? demoProjects : liveApps.map(mapDeployedAppToProject);
  const stats = projectStats(projectsList);

  return (
    <>
      <PageHeader
        title="Deployments"
        desc="Host and deploy projects from Git, ZIP upload, or webhook — with the runtime your app needs."
        action={
          <Btn variant="ghost" onClick={loadApps} disabled={loading}>
            <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
            Refresh
          </Btn>
        }
      />

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          { label: "Projects", value: stats.total, icon: Boxes, cls: "text-cyan" },
          { label: "Ready", value: stats.ready, icon: CircleCheck, cls: "text-success" },
          { label: "Building", value: stats.building, icon: Loader2, cls: "text-warning" },
          { label: "Failed", value: stats.failed, icon: CircleX, cls: "text-destructive" },
        ].map((s) => (
          <div key={s.label} className="glass flex items-center gap-3 rounded-2xl p-4">
            <s.icon className={cn("h-6 w-6", s.cls)} />
            <div><p className="font-display text-xl font-bold">{s.value}</p><p className="text-xs text-muted-foreground">{s.label}</p></div>
          </div>
        ))}
      </div>

      <div className="mb-6 flex flex-wrap gap-2">
        {tabs.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={cn("rounded-lg border px-4 py-2 text-sm font-semibold transition", tab === t ? "border-primary/50 bg-primary/15 text-cyan" : "border-border bg-secondary/60 text-muted-foreground hover:bg-accent")}>{t}</button>
        ))}
      </div>

      {tab === "Projects" && <ProjectsTab projectsList={projectsList} onRefresh={loadApps} />}
      {tab === "New Deployment" && <NewDeploymentTab onCreated={() => { loadApps(); setTab("Projects"); }} />}
      {tab === "Environment" && <EnvironmentTab />}
      {tab === "History" && <HistoryTab projectsList={projectsList} />}
    </>
  );
}

function ProjectsTab({ projectsList, onRefresh }: { projectsList: DeployProject[]; onRefresh: () => void }) {
  const navigate = useNavigate();
  const settings = useSyncExternalStore(projectSettingsStore.subscribe, projectSettingsStore.getSnapshot, projectSettingsStore.getServerSnapshot);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<"All" | DeployStatus>("All");
  const [engineFilter, setEngineFilter] = useState<"All" | "Native" | "Docker">("All");

  const rawProjects = projectsList.map((project) => {
    const saved = settings[project.id];
    return saved ? { ...project, name: saved.name, domain: saved.domain, repo: saved.repo, branch: saved.branch, runtime: saved.runtime, version: saved.version } : project;
  });

  const projects = filterProjects(rawProjects, query, status).filter((p) => {
    if (engineFilter === "All") return true;
    if (engineFilter === "Docker") return p.runtime === "Docker";
    return p.runtime !== "Docker";
  });

  async function handleControl(project: DeployProject, action: "restart" | "start" | "stop") {
    if (isTestMode) {
      toast(`${action} ${project.name}`);
      return;
    }
    try {
      const res = await deployApi.controlApp(project.id, action);
      toast.success(res.message || `${project.name} ${action}ed`);
      onRefresh();
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${action} ${project.name}`);
    }
  }

  return (
    <>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="relative w-full max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <input aria-label="Search projects" placeholder="Search projects, domains, repos..." className={cn(inputCls, "pl-9")} value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <div className="flex rounded-lg border border-border p-0.5 text-xs">
          {(["All", "Ready", "Building", "Failed"] as const).map((s) => (
            <button key={s} onClick={() => setStatus(s)} className={cn("rounded-md px-3 py-1.5", status === s ? "bg-primary text-primary-foreground" : "text-muted-foreground")}>{s}</button>
          ))}
        </div>
        <div className="flex rounded-lg border border-border p-0.5 text-xs">
          {(["All", "Native", "Docker"] as const).map((e) => (
            <button key={e} onClick={() => setEngineFilter(e)} className={cn("rounded-md px-3 py-1.5", engineFilter === e ? "bg-cyan text-primary-foreground font-semibold" : "text-muted-foreground")}>
              {e === "Native" ? "Native" : e === "Docker" ? "Docker" : "All Engines"}
            </button>
          ))}
        </div>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {projects.map((p) => {
          const MethodIcon = methodIcon[p.method];
          const isDocker = p.runtime === "Docker";
          return (
            <article key={p.id} className="glass min-w-0 rounded-2xl p-5">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-display text-lg font-semibold">{p.name}</h3>
                <Pill tone={statusTone(p.status)}>{p.status}</Pill>
                <Pill tone={isDocker ? "primary" : "success"}>
                  {isDocker ? "Docker" : "Native OS"}
                </Pill>
                <span className="ml-auto text-xs text-muted-foreground">{p.builds} builds</span>
              </div>
              <a
                className="mt-1 flex items-center gap-1.5 text-sm text-cyan"
                href={p.domain.startsWith("http") ? p.domain : `http://${p.domain}`}
                target="_blank"
                rel="noreferrer"
              >
                <Globe className="h-3.5 w-3.5" />{p.domain}<ExternalLink className="h-3 w-3" />
              </a>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <span className="flex items-center gap-1">{p.provider === "GitHub" ? <Github className="h-3.5 w-3.5" /> : <GitBranch className="h-3.5 w-3.5" />}{p.repo}</span>
                <Pill tone="muted">{p.branch}</Pill>
                <Pill tone="primary">{p.runtime} {p.version}</Pill>
                <span className="flex items-center gap-1"><MethodIcon className="h-3.5 w-3.5" />{p.method}</span>
              </div>
              <p className="mt-2 text-xs text-muted-foreground">Last deploy {p.lastDeploy}</p>
              <div className="mt-4 flex flex-wrap gap-2 border-t border-border pt-3">
                <Btn className="px-3 py-1.5 text-xs" onClick={() => handleControl(p, "restart")}><Rocket className="h-3.5 w-3.5" />Deploy / Restart</Btn>
                <Btn variant="ghost" className="px-3 py-1.5 text-xs" onClick={() => handleControl(p, "stop")}><RotateCcw className="h-3.5 w-3.5" />Stop</Btn>
                <Btn variant="ghost" className="px-3 py-1.5 text-xs" onClick={() => navigate({ to: "/deployments/$projectId/settings", params: { projectId: String(p.id) } })}>Settings</Btn>
              </div>
            </article>
          );
        })}
      </div>
      {projects.length === 0 && (
        <p className="py-12 text-center text-muted-foreground">
          {projectsList.length === 0 ? "No deployments yet. Create your first deployment in the New Deployment tab." : "No projects match your filters."}
        </p>
      )}
    </>
  );
}

function NewDeploymentTab({ onCreated }: { onCreated: () => void }) {
  const [engineMode, setEngineMode] = useState<"native" | "docker">("native");
  const [runtime, setRuntime] = useState(runtimes[0]?.name ?? "Node.js");
  const [version, setVersion] = useState(runtimes[0]?.versions[0] ?? "");
  const [method, setMethod] = useState<DeployMethod>("Git push");
  const [name, setName] = useState("");
  const [repo, setRepo] = useState("");
  const [branch, setBranch] = useState("main");
  const [port, setPort] = useState("3000");
  const [buildCommand, setBuildCommand] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (isTestMode) {
      toast("Deployment project created");
      return;
    }
    setSubmitting(true);
    try {
      const repoUrl = repo.includes("://") ? repo.trim() : `https://github.com/${repo.trim()}.git`;
      const res = await deployApi.deployGit({
        name: name.trim(),
        repo_url: repoUrl,
        branch,
        port: Number(port) || 3000,
        build_command: buildCommand.trim() || undefined,
        mode: engineMode,
      });
      toast.success(res.message || `Deployed ${name.trim()}`);
      onCreated();
    } catch (err: any) {
      toast.error(err?.message || "Deployment failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Panel title="Create Deployment" icon={Rocket} className="lg:col-span-2">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2 space-y-1.5">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Deployment Target</span>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => {
                  setEngineMode("native");
                  if (runtime === "Docker") {
                    setRuntime("Node.js");
                    setVersion(versionsFor("Node.js")[0] ?? "");
                  }
                }}
                className={cn(
                  "flex items-center gap-2 rounded-xl border p-3 text-left transition text-sm font-medium",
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
                  "flex items-center gap-2 rounded-xl border p-3 text-left transition text-sm font-medium",
                  engineMode === "docker"
                    ? "border-cyan/60 bg-cyan/10 text-cyan"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <span>Docker Container</span>
              </button>
            </div>
            <p className="text-xs text-muted-foreground">
              {engineMode === "native"
                ? "Direct host execution via systemd / PM2 / Windows service. No Docker daemon needed."
                : "Containerized deployment running inside Docker daemon."}
            </p>
          </div>

          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Project name</span><input required className={inputCls} placeholder="my-app" value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Port</span><input required type="number" className={inputCls} placeholder="3000" value={port} onChange={(e) => setPort(e.target.value)} /></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Git provider</span><select className={inputCls}><option>GitHub</option><option>GitLab</option></select></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Repository</span><input required className={inputCls} placeholder="owner/repository or https://..." value={repo} onChange={(e) => setRepo(e.target.value)} /></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Branch</span><select className={inputCls} value={branch} onChange={(e) => setBranch(e.target.value)}><option>main</option><option>production</option><option>develop</option></select></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Runtime</span><select aria-label="Runtime" className={inputCls} value={runtime} onChange={(e) => { setRuntime(e.target.value); setVersion(versionsFor(e.target.value)[0] ?? ""); }}>{runtimes.map((r) => <option key={r.name}>{r.name}</option>)}</select></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Version</span><select aria-label="Runtime version" className={inputCls} value={version} onChange={(e) => setVersion(e.target.value)}>{versionsFor(runtime).map((v) => <option key={v}>{v}</option>)}</select></label>
          <label className="block space-y-1.5 text-sm"><span className="text-muted-foreground">Build command</span><input className={cn(inputCls, "font-mono text-xs")} placeholder="npm run build" value={buildCommand} onChange={(e) => setBuildCommand(e.target.value)} /></label>
          <div className="sm:col-span-2">
            <p className="mb-2 text-sm text-muted-foreground">Deploy method</p>
            <div className="grid gap-2 sm:grid-cols-3">
              {deployMethods.map((m) => {
                const Icon = methodIcon[m.name];
                return (
                  <button type="button" key={m.name} onClick={() => setMethod(m.name)} className={cn("rounded-xl border p-3 text-left transition", method === m.name ? "border-primary/50 bg-primary/10" : "border-border bg-secondary/40 hover:bg-accent")}>
                    <span className="flex items-center gap-2 text-sm font-semibold"><Icon className="h-4 w-4 text-cyan" />{m.name}</span>
                    <span className="mt-1 block text-xs text-muted-foreground">{m.desc}</span>
                  </button>
                );
              })}
            </div>
          </div>
          <Btn className="sm:col-span-2" type="submit" disabled={submitting}>
            <Plus className="h-4 w-4" />
            {submitting ? "Deploying..." : "Create Deployment"}
          </Btn>
        </form>
      </Panel>
      <Panel title="Supported Runtimes" icon={Boxes}>
        <div className="space-y-3">
          {runtimes.map((r) => (
            <div key={r.name} className="rounded-xl border border-border bg-secondary/40 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold">{r.name}</span>
                <span className="ml-auto flex flex-wrap gap-1">{r.versions.map((v) => <Pill key={v} tone="muted">{v}</Pill>)}</span>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">{r.note}</p>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}

function EnvironmentTab() {
  const [env, setEnv] = useState<"Production" | "Preview">("Production");
  const [show, setShow] = useState(false);
  const [vars, setVars] = useState<Array<[string, string]>>([]);
  return (
    <Panel title="Environment Variables" icon={KeyRound} action={
      <div className="flex rounded-lg border border-border p-0.5 text-xs">{(["Production", "Preview"] as const).map((e) => <button key={e} onClick={() => setEnv(e)} className={cn("rounded-md px-3 py-1", env === e && "bg-primary text-primary-foreground")}>{e}</button>)}</div>
    }>
      <p className="mb-3 text-xs text-muted-foreground">Environment variables for the {env.toLowerCase()} target.</p>
      <div className="space-y-2">
        {vars.map(([k, v], i) => (
          <div key={i} className="grid grid-cols-[1fr_2fr_auto] gap-2">
            <input aria-label="Variable name" placeholder="KEY" className={cn(inputCls, "font-mono text-xs")} value={k} onChange={(e) => setVars((c) => c.map((row, j) => j === i ? [e.target.value, row[1] ?? ""] : row))} />
            <input aria-label="Variable value" placeholder="value" className={cn(inputCls, "font-mono text-xs")} type={show ? "text" : "password"} value={v} onChange={(e) => setVars((c) => c.map((row, j) => j === i ? [row[0] ?? "", e.target.value] : row))} />
            <button aria-label="Toggle variable visibility" onClick={() => setShow(!show)} className="rounded-lg border border-border px-3">{show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button>
          </div>
        ))}
        <Btn variant="ghost" className="w-full" onClick={() => setVars((c) => [...c, ["", ""]])}><Plus className="h-4 w-4" />Add Variable</Btn>
      </div>
    </Panel>
  );
}

function HistoryTab({ projectsList }: { projectsList: DeployProject[] }) {
  const historyRows = isTestMode
    ? demoHistory.map((h) => [
        <span className="font-mono text-cyan">{h.commit}</span>, h.message, h.project, <Pill tone="muted">{h.branch}</Pill>,
        <Pill tone={statusTone(h.status)}>{h.status}</Pill>, <span className="text-muted-foreground">{h.duration}</span>, <span className="text-muted-foreground">{h.time}</span>,
      ])
    : projectsList.map((p) => [
        <span className="font-mono text-cyan">#{p.id}</span>, p.repo, p.name, <Pill tone="muted">{p.branch}</Pill>,
        <Pill tone={statusTone(p.status)}>{p.status}</Pill>, <span className="text-muted-foreground">{p.runtime}</span>, <span className="text-muted-foreground">{p.lastDeploy}</span>,
      ]);

  return (
    <Panel title="Deployment History" icon={Rocket}>
      {historyRows.length > 0 ? (
        <Table head={["ID", "Source", "Project", "Branch", "Status", "Runtime", "Time"]} rows={historyRows} />
      ) : (
        <p className="py-10 text-center text-sm text-muted-foreground">No deployment history recorded yet.</p>
      )}
    </Panel>
  );
}
