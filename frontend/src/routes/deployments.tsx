import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Boxes,
  CircleCheck,
  CircleX,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  FileArchive,
  FileCode2,
  FolderGit2,
  GitBranch,
  Github,
  Globe,
  KeyRound,
  Loader2,
  Lock,
  LogIn,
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
import { GitProvidersPanel } from "@/components/cp/GitProvidersPanel";
import { LiveBuildLogDialog } from "@/components/cp/LiveBuildLogDialog";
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
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";
import { deployApi } from "@/api/deploy.api";
import { subAccountsApi } from "@/api/subAccounts.api";
import type {
  DeployedApp,
  DeploymentHistoryRecord,
  DeployRuntimesResponse,
  DeployVariableItem,
  GitBranchItem,
  GitConnectionItem,
  GitProvidersResponse,
  GitRepoInspectionResult,
  GitRepoItem,
  InstalledRuntimeItem,
  PortCheckResult,
} from "@/types/deploy.types";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

export const Route = createFileRoute("/deployments")({
  head: () =>
    meta(
      "Deployments",
      "Deploy projects from GitHub, GitLab, ZIP upload, or webhook with Node.js, Python, C# (.NET), Java, Kotlin, PHP, Go, Rust, Ruby, Dart, Flutter Web, Elixir, Swift, C++, static sites, and Docker."
    ),
  component: Page,
});

const isTestMode = import.meta.env.MODE === "test";
const tabs = ["Projects", "New Deployment", "Git Accounts", "Environment", "History"] as const;
type Tab = (typeof tabs)[number];

const emptyGitProviders: GitProvidersResponse = {
  connections: [],
  oauth: {
    github: {
      provider: "github",
      configured: false,
      client_id: "",
      has_client_secret: false,
      client_secret_masked: "",
      base_url: "https://github.com",
      api_url: "https://api.github.com",
    },
    gitlab: {
      provider: "gitlab",
      configured: false,
      client_id: "",
      has_client_secret: false,
      client_secret_masked: "",
      base_url: "https://gitlab.com",
      api_url: "https://gitlab.com/api/v4",
    },
  },
  cloud_importable: 0,
};

const methodIcon: Record<DeployMethod, typeof GitBranch> = {
  "Git push": GitBranch,
  "Upload ZIP": Upload,
  Webhook,
};

function runtimeFrameworkLogos(runtimeName: string): { key: string; label: string }[] {
  const r = runtimeName.toLowerCase();
  if (r.includes("node")) {
    return [
      { key: "nextjs", label: "Next.js" },
      { key: "nuxtjs", label: "Nuxt" },
      { key: "angular", label: "Angular / AngularJS" },
      { key: "react", label: "React" },
      { key: "vue", label: "Vue.js" },
      { key: "svelte", label: "SvelteKit" },
      { key: "solidjs", label: "SolidJS" },
      { key: "remix", label: "Remix / React Router" },
      { key: "astro", label: "Astro" },
      { key: "nestjs", label: "NestJS" },
      { key: "fastify", label: "Fastify" },
      { key: "hono", label: "Hono" },
      { key: "adonisjs", label: "AdonisJS" },
      { key: "express", label: "Express" },
    ];
  }
  if (r.includes("python")) {
    return [
      { key: "django", label: "Django" },
      { key: "fastapi", label: "FastAPI" },
      { key: "flask", label: "Flask" },
      { key: "streamlit", label: "Streamlit" },
      { key: "gradio", label: "Gradio" },
      { key: "dash", label: "Dash" },
      { key: "reflex", label: "Reflex" },
      { key: "sanic", label: "Sanic" },
    ];
  }
  if (r.includes("php")) {
    return [
      { key: "laravel", label: "Laravel" },
      { key: "symfony", label: "Symfony" },
      { key: "wordpress", label: "WordPress" },
      { key: "codeigniter", label: "CodeIgniter" },
      { key: "cakephp", label: "CakePHP" },
      { key: "yii", label: "Yii" },
    ];
  }
  if (r.includes("kotlin")) {
    return [
      { key: "ktor", label: "Ktor" },
      { key: "spring", label: "Spring Boot" },
      { key: "micronaut", label: "Micronaut" },
      { key: "gradle", label: "Gradle" },
    ];
  }
  if (r.includes("java") || r.includes("spring")) {
    return [
      { key: "spring", label: "Spring Boot" },
      { key: "quarkus", label: "Quarkus" },
      { key: "micronaut", label: "Micronaut" },
      { key: "vertx", label: "Vert.x" },
      { key: "vaadin", label: "Vaadin" },
      { key: "play", label: "Play Framework" },
      { key: "grails", label: "Grails" },
      { key: "jhipster", label: "JHipster" },
      { key: "maven", label: "Maven" },
      { key: "gradle", label: "Gradle" },
    ];
  }
  if (r.includes("c#") || r.includes(".net") || r.includes("dotnet")) {
    return [
      { key: "dotnet", label: "ASP.NET Core" },
      { key: "blazor", label: "Blazor" },
      { key: "cs", label: "C# Minimal APIs / MVC" },
    ];
  }
  if (r === "go" || r.includes("golang")) {
    return [
      { key: "go", label: "Go (Fiber / Echo / Chi)" },
      { key: "gin", label: "Gin" },
      { key: "htmx", label: "HTMX + Templ" },
    ];
  }
  if (r.includes("rust")) {
    return [
      { key: "rust", label: "Axum / Warp / Poem / Loco" },
      { key: "actix", label: "Actix Web" },
      { key: "rocket", label: "Rocket" },
      { key: "leptos", label: "Leptos" },
      { key: "yew", label: "Yew" },
    ];
  }
  if (r.includes("flutter")) {
    return [
      { key: "flutter", label: "Flutter Web" },
      { key: "dart", label: "Dart" },
    ];
  }
  if (r.includes("dart")) {
    return [
      { key: "dart", label: "Dart Frog / Shelf / Serverpod / Jaspr" },
    ];
  }
  if (r.includes("ruby")) {
    return [
      { key: "rails", label: "Ruby on Rails" },
      { key: "ruby", label: "Sinatra / Hanami / Grape / Roda" },
    ];
  }
  if (r.includes("elixir") || r.includes("phoenix")) {
    return [
      { key: "phoenix", label: "Phoenix & LiveView" },
      { key: "elixir", label: "Elixir / Plug / Absinthe" },
    ];
  }
  if (r.includes("swift") || r.includes("vapor")) {
    return [
      { key: "swift", label: "Vapor / Hummingbird / Kitura / Ignite" },
    ];
  }
  if (r.includes("c++") || r.includes("cpp")) {
    return [
      { key: "cpp", label: "Drogon / Crow / Oat++ / Wt" },
      { key: "cmake", label: "CMake" },
      { key: "qt", label: "Qt" },
    ];
  }
  if (r.includes("static")) {
    return [
      { key: "html", label: "HTML" },
      { key: "css", label: "CSS" },
      { key: "js", label: "JavaScript" },
      { key: "tailwindcss", label: "Tailwind CSS" },
    ];
  }
  return [];
}

function runtimeSkillKey(runtime: string): string {
  const r = runtime.toLowerCase();
  if (r.includes("spring")) return "spring";
  if (r.includes("node")) return "nodejs";
  if (r.includes("python")) return "python";
  if (r.includes("php")) return "php";
  if (r.includes("c#") || r.includes(".net") || r.includes("dotnet")) return "dotnet";
  if (r.includes("flutter")) return "flutter";
  if (r.includes("dart")) return "dart";
  if (r.includes("kotlin")) return "kotlin";
  if (r.includes("elixir") || r.includes("phoenix")) return "elixir";
  if (r.includes("swift") || r.includes("vapor")) return "swift";
  if (r.includes("c++") || r.includes("cpp")) return "cpp";
  if (r === "go" || r.includes("golang")) return "go";
  if (r.includes("docker")) return "docker";
  if (r.includes("static")) return "html";
  if (r.includes("ruby")) return "ruby";
  if (r.includes("rust")) return "rust";
  if (r.includes("java")) return "java";
  return "docker";
}

function projectFrameworkSkillKey(project: DeployProject): string {
  const explicit = (project.frameworkIcon || "").trim().toLowerCase();
  if (explicit && explicit !== "html") return explicit;
  const hint = `${project.frameworkName || ""} ${project.framework || ""}`.toLowerCase();
  if (hint.includes("spring")) return "spring";
  if (hint.includes("quarkus")) return "quarkus";
  if (hint.includes("micronaut")) return "micronaut";
  if (hint.includes("ktor")) return "ktor";
  if (hint.includes("vert.x") || hint.includes("vertx")) return "vertx";
  if (hint.includes("vaadin")) return "vaadin";
  if (hint.includes("grails")) return "grails";
  if (hint.includes("jhipster")) return "jhipster";
  if (hint.includes("play")) return "play";
  if (hint.includes("next")) return "nextjs";
  if (hint.includes("nuxt")) return "nuxtjs";
  if (hint.includes("astro")) return "astro";
  if (hint.includes("svelte")) return "svelte";
  if (hint.includes("solid")) return "solidjs";
  if (hint.includes("remix")) return "remix";
  if (hint.includes("adonis")) return "adonisjs";
  if (hint.includes("koa")) return "koa";
  if (hint.includes("sails")) return "sails";
  if (hint.includes("vite")) return "vite";
  if (hint.includes("react")) return "react";
  if (hint.includes("vue")) return "vue";
  if (hint.includes("nest")) return "nestjs";
  if (hint.includes("angular")) return "angular";
  if (hint.includes("fastify")) return "fastify";
  if (hint.includes("hono")) return "hono";
  if (hint.includes("express")) return "express";
  if (hint.includes("laravel")) return "laravel";
  if (hint.includes("symfony")) return "symfony";
  if (hint.includes("codeigniter")) return "codeigniter";
  if (hint.includes("cakephp")) return "cakephp";
  if (hint.includes("yii")) return "yii";
  if (hint.includes("wordpress")) return "wordpress";
  if (hint.includes("fastapi")) return "fastapi";
  if (hint.includes("django")) return "django";
  if (hint.includes("flask")) return "flask";
  if (hint.includes("streamlit")) return "streamlit";
  if (hint.includes("gradio")) return "gradio";
  if (hint.includes("dash")) return "dash";
  if (hint.includes("reflex")) return "reflex";
  if (hint.includes("sanic")) return "sanic";
  if (hint.includes("flutter")) return "flutter";
  if (hint.includes("dart")) return "dart";
  if (hint.includes("blazor")) return "blazor";
  if (hint.includes("rails")) return "rails";
  if (hint.includes("actix")) return "actix";
  if (hint.includes("rocket")) return "rocket";
  if (hint.includes("leptos")) return "leptos";
  if (hint.includes("yew")) return "yew";
  if (hint.includes("gin")) return "gin";
  if (hint.includes("phoenix")) return "phoenix";
  if (hint.includes("elixir")) return "elixir";
  if (hint.includes("vapor") || hint.includes("swift") || hint.includes("hummingbird")) return "swift";
  if (hint.includes("kotlin") || hint.includes("http4k") || hint.includes("kobweb")) return "kotlin";
  if (hint.includes("c++") || hint.includes("cpp") || hint.includes("drogon") || hint.includes("crow")) return "cpp";
  if (explicit) return explicit;
  return runtimeSkillKey(project.runtime);
}

function mapDeployedAppToProject(app: DeployedApp): DeployProject {
  const status: DeployStatus =
    app.status === "running"
      ? "Ready"
      : app.status === "failed"
      ? "Failed"
      : app.status === "building" || Boolean(app.active_task_id)
      ? "Building"
      : "Stopped";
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
    ...(app.port ? { port: app.port } : {}),
    ...(app.launch_path ? { launchPath: app.launch_path } : {}),
    ...(app.framework ? { framework: app.framework } : {}),
    ...(app.framework_name ? { frameworkName: app.framework_name } : {}),
    ...(app.framework_icon ? { frameworkIcon: app.framework_icon } : {}),
    ...(app.active_task_id ? { activeTaskId: app.active_task_id } : {}),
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

function varsToEnvText(vars: DeployVariableItem[], env: "Production" | "Preview"): string {
  return vars
    .filter((v) => v.environment === env && v.name.trim())
    .map((v) => {
      const val = v.value ?? "";
      return /[\s#"'\n]/.test(val) ? `${v.name.trim()}="${val.replace(/"/g, '\\"')}"` : `${v.name.trim()}=${val}`;
    })
    .join("\n");
}

function envTextToVars(raw: string, env: "Production" | "Preview", prefix: string): DeployVariableItem[] {
  const out: DeployVariableItem[] = [];
  raw.split(/\r?\n/).forEach((line, idx) => {
    const t = line.trim();
    if (!t || t.startsWith("#")) return;
    const cleaned = t.startsWith("export ") ? t.slice(7).trim() : t;
    const eqIdx = cleaned.indexOf("=");
    if (eqIdx <= 0) return;
    const key = cleaned.slice(0, eqIdx).trim();
    let val = cleaned.slice(eqIdx + 1).trim();
    if (val.length >= 2 && ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'")))) {
      val = val.slice(1, -1).replace(/\\"/g, '"');
    }
    if (key) {
      out.push({ id: `${prefix}-${idx}-${key}`, name: key, value: val, environment: env });
    }
  });
  return out;
}

function Page() {
  const [tab, setTab] = useState<Tab>("Projects");
  const [liveApps, setLiveApps] = useState<DeployedApp[]>([]);
  const [historyRecords, setHistoryRecords] = useState<DeploymentHistoryRecord[]>([]);
  const [gitData, setGitData] = useState<GitProvidersResponse>(emptyGitProviders);
  const [hostRuntimes, setHostRuntimes] = useState<DeployRuntimesResponse | null>(null);
  const [preferredConnId, setPreferredConnId] = useState<number | null>(null);
  const [envTabAppId, setEnvTabAppId] = useState<number | null>(null);
  const [liveBuild, setLiveBuild] = useState<{ taskId: string; projectName: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [subQuota, setSubQuota] = useState<{ used: number; limit: number; enabled: boolean } | null>(null);

  const isSubAccountUser = (() => {
    if (isTestMode || typeof window === "undefined") return false;
    try {
      const raw = localStorage.getItem("cp_user");
      const u = raw ? JSON.parse(raw) : null;
      return String(u?.role || "").toLowerCase() === "subaccount";
    } catch {
      return false;
    }
  })();

  const loadAll = async () => {
    if (isTestMode) return;
    setLoading(true);
    try {
      const [appsRes, histRes, gitRes, runtimesRes, meRes] = await Promise.allSettled([
        deployApi.getApps(),
        deployApi.getHistory(),
        deployApi.getGitProviders(),
        deployApi.getRuntimes(true),
        isSubAccountUser ? subAccountsApi.me() : Promise.resolve(null),
      ]);
      let nextAppsCount = liveApps.length;
      if (appsRes.status === "fulfilled" && Array.isArray(appsRes.value)) {
        setLiveApps(appsRes.value);
        nextAppsCount = appsRes.value.length;
      }
      if (histRes.status === "fulfilled" && Array.isArray(histRes.value)) {
        setHistoryRecords(histRes.value);
      }
      if (gitRes.status === "fulfilled" && gitRes.value && Array.isArray(gitRes.value.connections)) {
        setGitData(gitRes.value);
        if (!preferredConnId && gitRes.value.connections[0]) {
          setPreferredConnId(gitRes.value.connections[0].id);
        }
      }
      if (runtimesRes.status === "fulfilled" && runtimesRes.value && Array.isArray(runtimesRes.value.runtimes)) {
        setHostRuntimes(runtimesRes.value);
      }
      if (isSubAccountUser && meRes.status === "fulfilled" && meRes.value?.account) {
        const acc = meRes.value.account;
        setSubQuota({
          used: Math.max(acc.usedDeployments ?? 0, nextAppsCount),
          limit: acc.deployments ?? 2,
          enabled: Boolean(acc.enabled),
        });
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  useCrossPanelSync(() => {
    loadAll();
  });

  const projectsList = isTestMode ? demoProjects : liveApps.map(mapDeployedAppToProject);
  const stats = projectStats(projectsList);

  return (
    <>
      <PageHeader
        title="Deployments"
        desc="Host and deploy projects from GitHub, GitLab, ZIP upload, or webhook — synced in real time to CrossPanel processes, .env files, and Website."
        action={
          <div className="flex flex-wrap items-center gap-2">
            {isSubAccountUser && subQuota && (
              <Pill tone={subQuota.used >= subQuota.limit ? "warning" : "primary"}>
                Quota: {subQuota.used} / {subQuota.limit}
              </Pill>
            )}
            {!isTestMode && <Pill tone="success">● Real-Time Sync</Pill>}
            <Btn variant="ghost" onClick={loadAll} disabled={loading}>
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
              Refresh
            </Btn>
            <Btn
              variant="ghost"
              className="border border-border"
              onClick={() => setTab("Git Accounts")}
            >
              <SkillIcon name="github" size={15} />
              <SkillIcon name="gitlab" size={15} />
              <span>
                {gitData.connections.length > 0
                  ? `Git Accounts (${gitData.connections.length})`
                  : "Login GitHub / GitLab"}
              </span>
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
          {
            label: isSubAccountUser && subQuota ? "Projects (Quota)" : "Projects",
            value: isSubAccountUser && subQuota ? `${stats.total} / ${subQuota.limit}` : stats.total,
            icon: Boxes,
            cls: "text-cyan",
          },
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
        <ProjectsTab
          projectsList={projectsList}
          liveApps={liveApps}
          dockerAvailable={isTestMode || Boolean(hostRuntimes?.docker_installed)}
          onRefresh={loadAll}
          onOpenLiveBuild={(taskId, projectName) => setLiveBuild({ taskId, projectName })}
          onOpenEnv={(appId) => {
            setEnvTabAppId(appId);
            setTab("Environment");
          }}
        />
      )}
      {tab === "New Deployment" && (
        <NewDeploymentTab
          gitData={gitData}
          hostRuntimes={hostRuntimes}
          preferredConnId={preferredConnId}
          isSubAccountUser={isSubAccountUser}
          subQuota={subQuota}
          existingProjectNames={liveApps.map((a) => a.name.toLowerCase())}
          onOpenGitAccounts={() => setTab("Git Accounts")}
          onRefreshGit={loadAll}
          onCreated={(liveTask) => {
            loadAll();
            setTab("Projects");
            if (liveTask) {
              setLiveBuild(liveTask);
            }
          }}
        />
      )}
      {tab === "Git Accounts" && (
        <GitProvidersPanel
          connections={gitData.connections}
          oauth={gitData.oauth}
          cloudImportable={gitData.cloud_importable}
          isTestMode={isTestMode}
          onRefresh={loadAll}
          onSelectAccount={(conn) => {
            setPreferredConnId(conn.id);
            setTab("New Deployment");
          }}
        />
      )}
      {tab === "Environment" && (
        <EnvironmentTab liveApps={liveApps} initialAppId={envTabAppId} onSaved={loadAll} />
      )}
      {tab === "History" && (
        <HistoryTab historyRecords={historyRecords} />
      )}

      <LiveBuildLogDialog
        taskId={liveBuild?.taskId ?? null}
        projectName={liveBuild?.projectName ?? ""}
        open={liveBuild !== null}
        onClose={() => setLiveBuild(null)}
        onCompleted={(status) => {
          broadcastSync("deployment", status === "completed" ? "deployed" : "failed");
          loadAll();
          if (status === "completed") {
            toast.success(`${liveBuild?.projectName || "Project"} deployed successfully`);
          } else {
            toast.error(`${liveBuild?.projectName || "Project"} build failed — review logs above`);
          }
        }}
      />
    </>
  );
}

function ProjectsTab({
  projectsList,
  liveApps,
  dockerAvailable,
  onRefresh,
  onOpenLiveBuild,
  onOpenEnv,
}: {
  projectsList: DeployProject[];
  liveApps: DeployedApp[];
  dockerAvailable: boolean;
  onRefresh: () => void;
  onOpenLiveBuild: (taskId: string, projectName: string) => void;
  onOpenEnv: (appId: number) => void;
}) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<"All" | DeployStatus>("All");
  const [engineFilter, setEngineFilter] = useState<"All" | "Native" | "Docker">("All");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [logDialog, setLogDialog] = useState<{ title: string; logs: string } | null>(null);

  const envCountByAppId: Record<number, number> = {};
  for (const a of liveApps) {
    envCountByAppId[a.id] = parseAppVariables(a).filter((v) => v.environment === "Production").length;
  }

  const projects = filterProjects(projectsList, query, status).filter((p) => {
    if (engineFilter === "All") return true;
    const isDocker = p.mode === "docker" || p.runtime === "Docker";
    return engineFilter === "Docker" ? isDocker : !isDocker;
  });

  async function handleControl(project: DeployProject, action: "restart" | "start" | "stop" | "redeploy") {
    const confirmed = await confirmAction({
      title:
        action === "stop"
          ? `Stop Deployed Project "${project.name}"?`
          : action === "redeploy"
          ? `Redeploy Project "${project.name}"?`
          : action === "restart"
          ? `Restart Project "${project.name}"?`
          : `Start Project "${project.name}"?`,
      description:
        action === "stop"
          ? `Confirm stopping the live deployment "${project.name}" (${project.domain}).`
          : action === "redeploy"
          ? `Confirm pulling fresh source code, rebuilding, and redeploying "${project.name}" from branch "${project.branch}".`
          : action === "restart"
          ? `Confirm restarting the running process for "${project.name}".`
          : `Confirm starting the deployment process for "${project.name}".`,
      target: `${project.name} (${project.domain})`,
      category: "Deployment Control",
      impact:
        action === "stop"
          ? "This project and its public domain endpoint will go offline until started again."
          : action === "redeploy"
          ? "A new build will execute and replace the live process once complete."
          : action === "restart"
          ? "Active user requests will briefly disconnect while the application restarts."
          : "The application process will launch and bind to its configured port.",
      tone: action === "stop" ? "danger" : action === "start" ? "info" : "warning",
      confirmLabel:
        action === "stop"
          ? "Yes, Stop Project"
          : action === "redeploy"
          ? "Yes, Redeploy Now"
          : action === "restart"
          ? "Yes, Restart Project"
          : "Yes, Start Project",
    });
    if (!confirmed) return;
    if (isTestMode) {
      toast(`${action} ${project.name}`);
      return;
    }
    setBusyId(`${project.id}:${action}`);
    try {
      if (action === "redeploy") {
        const res = await deployApi.redeployApp(project.id, true);
        if (res.building && res.task_id) {
          onOpenLiveBuild(res.task_id, project.name);
        } else {
          toast.success(res.message);
        }
      } else {
        const res = await deployApi.controlApp(project.id, action);
        toast.success(res.message || `${project.name} ${action}ed successfully.`);
      }
      broadcastSync("deployment", action);
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || `Failed to ${action} ${project.name}`);
    } finally {
      setBusyId(null);
    }
  }

  async function handleOpenLogs(project: DeployProject) {
    if (isTestMode) return;
    if (project.activeTaskId) {
      onOpenLiveBuild(project.activeTaskId, project.name);
      return;
    }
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
    const confirmed = await confirmAction({
      title: `Delete Deployment "${project.name}"?`,
      description: `Confirm permanently deleting project "${project.name}" (${project.domain}) from CrossPanel.`,
      target: `${project.name} · ${project.domain}`,
      category: "Destructive Deployment Action",
      impact: "The running process or container, build artifacts, and synced reverse proxy configuration for this project will be permanently removed.",
      tone: "danger",
      confirmLabel: "Yes, Delete Project",
    });
    if (!confirmed) return;
    if (isTestMode) return;
    setBusyId(`${project.id}:delete`);
    try {
      const res = await deployApi.deleteApp(project.id);
      toast.success(res.message || `Deployment "${project.name}" deleted permanently.`);
      broadcastSync("deployment", "deleted");
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to delete deployment.");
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
          {(["All", "Ready", "Building", "Stopped", "Failed"] as const).map((s) => (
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
        {(dockerAvailable || projectsList.some((p) => p.mode === "docker" || p.runtime === "Docker")) && (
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
        )}
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {projects.map((p) => {
          const MethodIcon = methodIcon[p.method];
          const isDocker = p.mode === "docker" || p.runtime === "Docker";
          const isLocalHostDomain =
            p.domain === "localhost" || p.domain.endsWith(".localhost") || p.domain.startsWith("127.0.0.1");
          const needsPortInUrl =
            Boolean(p.port) &&
            p.port !== 80 &&
            p.port !== 443 &&
            !p.domain.includes(":") &&
            isLocalHostDomain;
          const displayHost = needsPortInUrl ? `${p.domain}:${p.port}` : p.domain;
          const launchSuffix = p.launchPath ? (p.launchPath.startsWith("/") ? p.launchPath : `/${p.launchPath}`) : "";
          const targetHref = p.domain.startsWith("http")
            ? `${p.domain.replace(/\/$/, "")}${launchSuffix}`
            : `http://${displayHost}${launchSuffix}`;
          const displayLabel = `${displayHost}${launchSuffix}`;

          const fwSkill = projectFrameworkSkillKey(p);
          const rtSkill = runtimeSkillKey(p.runtime);
          const showRuntimeCorner = fwSkill !== rtSkill;
          const showFrameworkPill =
            Boolean(p.frameworkName) &&
            p.frameworkName!.toLowerCase() !== p.runtime.toLowerCase() &&
            p.frameworkName!.toLowerCase() !== "static site";

          return (
            <article key={p.id} className="glass flex min-w-0 flex-col justify-between rounded-2xl p-5">
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <div
                    className="relative grid size-11 shrink-0 place-items-center rounded-xl border border-border/60 bg-card/80 p-1"
                    title={p.frameworkName ? `${p.frameworkName} · ${p.runtime}` : p.runtime}
                  >
                    <SkillIcon name={fwSkill} size={32} alt={`${p.frameworkName || p.runtime} logo`} />
                    {showRuntimeCorner && (
                      <span
                        className="absolute -bottom-1 -right-1 grid size-5 place-items-center rounded-md border border-border bg-background/95 p-0.5 shadow-sm"
                        title={`Runtime: ${p.runtime}`}
                      >
                        <SkillIcon name={rtSkill} size={13} alt={`${p.runtime} logo`} />
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="truncate font-display text-lg font-semibold">{p.name}</h3>
                      <Pill tone={statusTone(p.status)}>{p.status}</Pill>
                      <Pill tone={isDocker ? "primary" : "success"}>
                        {isDocker ? "Docker" : "Native OS"}
                      </Pill>
                      {p.port ? <Pill tone="muted">:{p.port}</Pill> : null}
                    </div>
                    <a
                      className="mt-0.5 inline-flex items-center gap-1 text-xs text-cyan hover:underline"
                      href={targetHref}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Globe className="h-3 w-3" />
                      {displayLabel}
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
                  {showFrameworkPill && (
                    <Pill tone="muted">
                      <span className="inline-flex items-center gap-1.5">
                        <SkillIcon name={fwSkill} size={13} className="rounded-sm" alt={`${p.frameworkName} icon`} />
                        {p.frameworkName}
                      </span>
                    </Pill>
                  )}
                  <Pill tone="primary">
                    <span className="inline-flex items-center gap-1.5">
                      <SkillIcon name={rtSkill} size={13} className="rounded-sm" alt={`${p.runtime} icon`} />
                      {p.runtime} {p.version}
                    </span>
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

                {p.activeTaskId && (
                  <Btn
                    variant="ghost"
                    className="border border-warning/50 bg-warning/10 px-2.5 py-1.5 text-xs text-warning"
                    onClick={() => onOpenLiveBuild(p.activeTaskId!, p.name)}
                  >
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Live Build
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

                <Btn
                  variant="ghost"
                  className="px-2.5 py-1.5 text-xs"
                  title="Edit per-project .env file (syncs to Website)"
                  onClick={() => onOpenEnv(p.id)}
                >
                  <KeyRound className="h-3.5 w-3.5 text-cyan" />
                  .env{!isTestMode ? ` (${envCountByAppId[p.id] ?? 0})` : ""}
                </Btn>

                {!isTestMode && (
                  <Link
                    to="/website"
                    className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs text-muted-foreground hover:text-cyan"
                    title="View synced host in Website"
                  >
                    <Globe className="h-3.5 w-3.5" />
                    Website
                  </Link>
                )}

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

function NewDeploymentTab({
  gitData,
  hostRuntimes,
  preferredConnId,
  isSubAccountUser = false,
  subQuota = null,
  existingProjectNames = [],
  onOpenGitAccounts,
  onRefreshGit,
  onCreated,
}: {
  gitData: GitProvidersResponse;
  hostRuntimes: DeployRuntimesResponse | null;
  preferredConnId: number | null;
  isSubAccountUser?: boolean;
  subQuota?: { used: number; limit: number; enabled: boolean } | null;
  existingProjectNames?: string[];
  onOpenGitAccounts: () => void;
  onRefreshGit: () => void;
  onCreated: (liveTask?: { taskId: string; projectName: string }) => void;
}) {
  const [engineMode, setEngineMode] = useState<"native" | "docker">("native");

  const installedList: InstalledRuntimeItem[] = isTestMode
    ? runtimes.map((r) => ({
        name: r.name,
        installed: true,
        running: true,
        detected_version: r.versions[0] ?? "latest",
        versions: r.versions,
        binary: "",
        note: r.note,
        default_port: /c#|\.net|dotnet/i.test(r.name) ? 5000 : /flutter|static|go|java/i.test(r.name) ? 8080 : 3000,
        install_command: "",
        build_command: "",
        start_command: "",
        output_directory: /flutter/i.test(r.name) ? "build/web" : "./",
      }))
    : (hostRuntimes?.runtimes ?? []).filter((r) => r.installed);

  const dockerInstalled = isTestMode ? true : Boolean(hostRuntimes?.docker_installed);
  const selectableRuntimes = installedList.filter((r) =>
    engineMode === "docker" ? r.name === "Docker" : r.name !== "Docker"
  );
  const availableRuntimes = selectableRuntimes.length > 0 ? selectableRuntimes : installedList;

  const versionsForAvailable = (rtName: string): string[] => {
    const liveHit = installedList.find((r) => r.name === rtName);
    if (liveHit && liveHit.versions.length > 0) return liveHit.versions;
    return versionsFor(rtName);
  };

  const [runtime, setRuntime] = useState(availableRuntimes[0]?.name ?? "Static site");
  const [version, setVersion] = useState(availableRuntimes[0]?.versions[0] ?? "latest");
  const [method, setMethod] = useState<DeployMethod>("Git push");
  const [provider, setProvider] = useState<"GitHub" | "GitLab">("GitHub");
  const [name, setName] = useState("");
  const [nameDirty, setNameDirty] = useState(false);
  const [domain, setDomain] = useState("");
  const [domainDirty, setDomainDirty] = useState(false);
  const [repo, setRepo] = useState("");
  const [branch, setBranch] = useState("main");
  const [port, setPort] = useState("3000");
  const [installCommand, setInstallCommand] = useState("");
  const [buildCommand, setBuildCommand] = useState("");
  const [startCommand, setStartCommand] = useState("");
  const [outputDirectory, setOutputDirectory] = useState("./");
  const [rootDirectory, setRootDirectory] = useState("./");
  const [envText, setEnvText] = useState("");
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [portCheck, setPortCheck] = useState<PortCheckResult | null>(null);
  const [inspectingRepo, setInspectingRepo] = useState(false);
  const [detectedRepo, setDetectedRepo] = useState<GitRepoInspectionResult | null>(null);

  useEffect(() => {
    if (isTestMode) return;
    const pNum = Number(port);
    if (!Number.isInteger(pNum) || pNum < 1 || pNum > 65535) {
      setPortCheck(null);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(() => {
      deployApi
        .checkPort(pNum)
        .then((res) => {
          if (!cancelled) setPortCheck(res);
        })
        .catch(() => {
          if (!cancelled) setPortCheck(null);
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [port]);

  useEffect(() => {
    if (!dockerInstalled && engineMode === "docker") {
      setEngineMode("native");
    }
  }, [dockerInstalled, engineMode]);

  useEffect(() => {
    if (availableRuntimes.length === 0) return;
    if (!availableRuntimes.some((r) => r.name === runtime)) {
      const first = availableRuntimes[0]!;
      setRuntime(first.name);
      setVersion(first.versions[0] ?? "latest");
      setOutputDirectory(first.output_directory || "./");
    }
  }, [availableRuntimes, runtime]);

  const [selectedConnId, setSelectedConnId] = useState<number | null>(
    preferredConnId ?? gitData.connections[0]?.id ?? null
  );
  const [repos, setRepos] = useState<GitRepoItem[]>([]);
  const [reposLoading, setReposLoading] = useState(false);
  const [repoSearch, setRepoSearch] = useState("");
  const [selectedRepoSlug, setSelectedRepoSlug] = useState<string | null>(null);
  const [branches, setBranches] = useState<GitBranchItem[]>([]);
  const [branchesLoading, setBranchesLoading] = useState(false);
  const [importingCloud, setImportingCloud] = useState(false);

  useEffect(() => {
    if (preferredConnId && gitData.connections.some((c) => c.id === preferredConnId)) {
      setSelectedConnId(preferredConnId);
    } else if (!selectedConnId && gitData.connections[0]) {
      setSelectedConnId(gitData.connections[0].id);
    }
  }, [preferredConnId, gitData.connections, selectedConnId]);

  const loadRepos = async (connId: number) => {
    if (isTestMode) return;
    setReposLoading(true);
    try {
      const list = await deployApi.getGitRepos(connId);
      setRepos(Array.isArray(list) ? list : []);
    } catch (err: any) {
      setRepos([]);
      toast.error((err?.detail as any)?.detail || err?.message || "Could not load repositories");
    } finally {
      setReposLoading(false);
    }
  };

  useEffect(() => {
    if (selectedConnId && method !== "Upload ZIP") {
      loadRepos(selectedConnId);
    } else {
      setRepos([]);
    }
  }, [selectedConnId, method]);

  const activeConn: GitConnectionItem | undefined = gitData.connections.find(
    (c) => c.id === selectedConnId
  );

  async function inspectSelectedRepo(repoTarget: string, targetBranch: string, connId?: number | null) {
    if (isTestMode || !repoTarget.trim()) return;
    setInspectingRepo(true);
    try {
      const info = connId
        ? await deployApi.inspectGitRepo(connId, repoTarget.trim(), targetBranch.trim())
        : await deployApi.inspectRepoUrl(repoTarget.trim(), targetBranch.trim(), selectedConnId);
      setDetectedRepo(info);
      if (info.root_directory && info.root_directory !== "./") {
        setRootDirectory(info.root_directory);
      } else {
        setRootDirectory("./");
      }
      if (info.output_directory) {
        setOutputDirectory(info.output_directory);
      }
      if (engineMode === "native" && info.runtime) {
        const matched = availableRuntimes.find((r) => r.name === info.runtime);
        if (matched) {
          setRuntime(matched.name);
          setVersion(matched.versions[0] ?? "latest");
          if (/c#|\.net|dotnet/i.test(matched.name) && (port === "3000" || port === "8080")) {
            setPort("5001");
          } else if (/elixir|phoenix/i.test(matched.name) && (port === "3000" || port === "8080")) {
            setPort("4000");
          } else if (/flutter|java|kotlin|rust|dart|swift|c\+\+|go/i.test(matched.name) && port === "3000") {
            setPort("8080");
          }
        }
      }
    } catch {
      // Non-fatal: keep existing suggested runtime
    } finally {
      setInspectingRepo(false);
    }
  }

  async function pickRepository(item: GitRepoItem) {
    if (!activeConn) return;
    setSelectedRepoSlug(item.full_name);
    setProvider(activeConn.provider === "gitlab" ? "GitLab" : "GitHub");
    setRepo(item.clone_url || item.full_name);
    const defaultBr = item.default_branch || "main";
    setBranch(defaultBr);
    setDetectedRepo(null);
    setRootDirectory("./");

    const sanitizedName = item.name.toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^-|-$/g, "");
    if (!nameDirty && sanitizedName) {
      setName(sanitizedName);
      if (!domainDirty) {
        setDomain(`${sanitizedName}.localhost`);
      }
    }
    if (item.suggested_runtime && engineMode === "native") {
      const matched = availableRuntimes.find((r) => r.name === item.suggested_runtime);
      if (matched) {
        setRuntime(matched.name);
        setVersion(matched.versions[0] ?? "latest");
        if (matched.output_directory) setOutputDirectory(matched.output_directory);
        if (/flutter/i.test(matched.name) && port === "3000") setPort("8080");
        else if (/c#|\.net|dotnet/i.test(matched.name) && port === "3000") setPort("5000");
      }
    }

    if (!isTestMode) {
      setBranchesLoading(true);
      await Promise.all([
        (async () => {
          try {
            const branchList = await deployApi.getGitBranches(activeConn.id, item.full_name);
            setBranches(Array.isArray(branchList) ? branchList : []);
          } catch {
            setBranches([]);
          } finally {
            setBranchesLoading(false);
          }
        })(),
        inspectSelectedRepo(item.full_name, defaultBr, activeConn.id),
      ]);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (isTestMode) {
      toast("Deployment project created");
      return;
    }
    if (accountSuspended) {
      toast.error("This sub-account is currently suspended.");
      return;
    }
    if (quotaReached && subQuota) {
      toast.error(`Deployment quota limit reached (${subQuota.used} / ${subQuota.limit}).`);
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
        fd.append("output_directory", outputDirectory.trim());
        fd.append("async_mode", "true");
        if (envText.trim()) fd.append("env_vars", envText.trim());
        const res = await deployApi.deployZip(fd);
        if (res.building && res.task_id) {
          broadcastSync("deployment", "building");
          onCreated({ taskId: res.task_id, projectName: name.trim() });
          return;
        }
        if (res.success) toast.success(res.message);
        else toast.error(res.message);
        broadcastSync("deployment", "created");
        onCreated();
        return;
      }

      const cleanRepo = repo.trim();
      const repoUrl = cleanRepo
        ? cleanRepo.includes("://") || cleanRepo.endsWith(".git")
          ? cleanRepo
          : provider === "GitLab"
          ? `${activeConn?.provider === "gitlab" ? activeConn.web_url : "https://gitlab.com"}/${cleanRepo}.git`
          : `${activeConn?.provider === "github" ? activeConn.web_url : "https://github.com"}/${cleanRepo}.git`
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
        async_mode: true,
        ...(selectedConnId ? { git_connection_id: selectedConnId } : {}),
        ...(domain.trim() ? { domain: domain.trim() } : {}),
        ...(installCommand.trim() ? { install_command: installCommand.trim() } : {}),
        ...(buildCommand.trim() ? { build_command: buildCommand.trim() } : {}),
        ...(startCommand.trim() ? { start_command: startCommand.trim() } : {}),
        ...(outputDirectory.trim() ? { output_directory: outputDirectory.trim() } : {}),
        ...(rootDirectory.trim() && rootDirectory.trim() !== "./" ? { root_directory: rootDirectory.trim() } : {}),
        ...(envText.trim() ? { env_text: envText.trim() } : {}),
      });
      if (res.building && res.task_id) {
        broadcastSync("deployment", "building");
        onCreated({ taskId: res.task_id, projectName: name.trim() });
        return;
      }
      if (res.success) {
        toast.success(res.message || `Deployed ${name.trim()}`);
      } else {
        toast.error(res.message || "Deployment finished with build errors (check Logs)");
      }
      broadcastSync("deployment", "created");
      onCreated();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Deployment failed");
    } finally {
      setSubmitting(false);
    }
  }

  const sanitizedInputName = name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  const isUpdatingOwnedProject = Boolean(
    sanitizedInputName && existingProjectNames.includes(sanitizedInputName)
  );
  const quotaReached = Boolean(
    subQuota && subQuota.used >= subQuota.limit && !isUpdatingOwnedProject
  );
  const accountSuspended = Boolean(subQuota && !subQuota.enabled);

  const filteredRepos = repos.filter((r) => {
    const q = repoSearch.trim().toLowerCase();
    if (!q) return true;
    return r.full_name.toLowerCase().includes(q) || (r.description || "").toLowerCase().includes(q);
  });

  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Panel title="Create Real Deployment" icon={Rocket} className="lg:col-span-2">
        <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
          {subQuota && (
            <div
              className={cn(
                "sm:col-span-2 rounded-xl border p-3.5 text-xs",
                accountSuspended || quotaReached
                  ? "border-warning/50 bg-warning/10 text-warning"
                  : "border-cyan/30 bg-cyan/5 text-foreground"
              )}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 font-semibold">
                  {(accountSuspended || quotaReached) ? (
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                  ) : (
                    <Rocket className="h-4 w-4 shrink-0 text-cyan" />
                  )}
                  {accountSuspended
                    ? "Sub-Account Suspended"
                    : quotaReached
                    ? `Deployment Quota Reached (${subQuota.used} / ${subQuota.limit})`
                    : `Sub-Account Deployment Quota (${subQuota.used} / ${subQuota.limit} used)`}
                </span>
                <span className="font-mono text-[11px]">
                  {Math.max(0, subQuota.limit - subQuota.used)} remaining
                </span>
              </div>
              <progress
                className="mt-2 h-1.5 w-full [&::-webkit-progress-bar]:rounded-full [&::-webkit-progress-bar]:bg-secondary [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-cyan [&::-moz-progress-bar]:bg-cyan"
                value={Math.min(subQuota.used, Math.max(subQuota.limit, 1))}
                max={Math.max(subQuota.limit, 1)}
                aria-label="Sub-account deployment quota usage"
              />
              {accountSuspended ? (
                <p className="mt-1.5 text-[11px]">
                  Your sub-account is currently suspended. Contact your administrator to re-enable deployment access.
                </p>
              ) : quotaReached ? (
                <p className="mt-1.5 text-[11px]">
                  You have reached your maximum of {subQuota.limit} deployment(s). Delete an existing project, redeploy an existing project name, or ask your administrator to increase your limit.
                </p>
              ) : null}
            </div>
          )}
          <div className="space-y-1.5 sm:col-span-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Deployment Target
            </span>
            <div className={cn("grid gap-2", dockerInstalled ? "grid-cols-2" : "grid-cols-1")}>
              <button
                type="button"
                onClick={() => {
                  setEngineMode("native");
                  if (runtime === "Docker") {
                    const fallback = installedList.find((r) => r.name !== "Docker");
                    setRuntime(fallback?.name ?? "Static site");
                    setVersion(fallback?.versions[0] ?? "latest");
                  }
                }}
                className={cn(
                  "flex items-center gap-2 rounded-xl border p-3 text-left text-sm font-medium transition",
                  engineMode === "native"
                    ? "border-success/60 bg-success/10 text-success"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <span>Native Process</span>
              </button>
              {dockerInstalled && (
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
              )}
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
              onChange={(e) => {
                setName(e.target.value);
                setNameDirty(true);
              }}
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
            {portCheck && !portCheck.available && (
              <div className="rounded-lg border border-warning/40 bg-warning/10 p-2 text-xs text-warning">
                <p>{portCheck.hint}</p>
                <button
                  type="button"
                  onClick={() => setPort(String(portCheck.suggested_port))}
                  className="mt-1 inline-flex items-center rounded-md border border-warning/50 bg-warning/20 px-2 py-0.5 font-mono text-[11px] font-semibold text-foreground hover:bg-warning/30"
                >
                  Use free port {portCheck.suggested_port}
                </button>
              </div>
            )}
          </label>

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Domain (syncs with Website)</span>
            <input
              className={inputCls}
              placeholder="my-app.localhost"
              value={domain}
              onChange={(e) => {
                setDomain(e.target.value);
                setDomainDirty(true);
              }}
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
              <div className="space-y-3 rounded-xl border border-border bg-secondary/25 p-3.5 sm:col-span-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <FolderGit2 className="h-4 w-4 text-cyan" />
                    <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Import from GitHub / GitLab Account
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {gitData.connections.length === 0 && gitData.cloud_importable > 0 && (
                      <Btn
                        type="button"
                        variant="ghost"
                        className="border border-cyan/40 px-2.5 py-1 text-xs text-cyan"
                        disabled={importingCloud}
                        onClick={async () => {
                          setImportingCloud(true);
                          try {
                            const res = await deployApi.importGitFromCloud();
                            toast.success(res.message);
                            onRefreshGit();
                          } catch (err: any) {
                            toast.error((err?.detail as any)?.detail || err?.message || "Import failed");
                          } finally {
                            setImportingCloud(false);
                          }
                        }}
                      >
                        Import from Cloud ({gitData.cloud_importable})
                      </Btn>
                    )}
                    <Btn
                      type="button"
                      variant="ghost"
                      className="border border-border px-2.5 py-1 text-xs"
                      onClick={onOpenGitAccounts}
                    >
                      <LogIn className="h-3.5 w-3.5 text-cyan" />
                      {gitData.connections.length > 0 ? "Manage Git Accounts" : "Login to GitHub / GitLab"}
                    </Btn>
                  </div>
                </div>

                {gitData.connections.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    Sign in to your GitHub or GitLab account to browse private/public repositories & branches with 1 click, or enter a public repo URL manually below.
                  </p>
                ) : (
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {gitData.connections.map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => setSelectedConnId(c.id)}
                          className={cn(
                            "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition",
                            selectedConnId === c.id
                              ? "border-cyan/60 bg-cyan/15 text-foreground"
                              : "border-border bg-card/60 text-muted-foreground hover:text-foreground"
                          )}
                        >
                          <SkillIcon name={c.provider} size={14} />
                          <span>@{c.account_login}</span>
                        </button>
                      ))}
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedConnId(null);
                          setSelectedRepoSlug(null);
                          setBranches([]);
                        }}
                        className={cn(
                          "rounded-lg border px-2.5 py-1.5 text-xs transition",
                          selectedConnId === null
                            ? "border-primary/60 bg-primary/15 text-foreground"
                            : "border-border text-muted-foreground hover:text-foreground"
                        )}
                      >
                        Manual URL
                      </button>
                      {activeConn && (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          className="ml-auto h-7 px-2 text-xs"
                          onClick={() => loadRepos(activeConn.id)}
                          disabled={reposLoading}
                        >
                          <RefreshCw className={cn("mr-1 h-3 w-3", reposLoading && "animate-spin")} />
                          Refresh Repos
                        </Button>
                      )}
                    </div>

                    {activeConn && (
                      <div className="space-y-2">
                        <div className="relative">
                          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                          <input
                            className={cn(inputCls, "h-8 pl-8 text-xs")}
                            placeholder={`Filter @${activeConn.account_login} repositories...`}
                            value={repoSearch}
                            onChange={(e) => setRepoSearch(e.target.value)}
                          />
                        </div>

                        {reposLoading ? (
                          <div className="flex items-center gap-2 py-4 text-xs text-muted-foreground">
                            <Loader2 className="h-4 w-4 animate-spin text-cyan" />
                            Loading repositories from {activeConn.provider === "gitlab" ? "GitLab" : "GitHub"}...
                          </div>
                        ) : (
                          <div className="max-h-48 space-y-1.5 overflow-y-auto pr-1">
                            {filteredRepos.map((r) => (
                              <button
                                key={r.id}
                                type="button"
                                onClick={() => pickRepository(r)}
                                className={cn(
                                  "flex w-full items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left text-xs transition",
                                  selectedRepoSlug === r.full_name
                                    ? "border-cyan/60 bg-cyan/10"
                                    : "border-border/70 bg-card/50 hover:bg-accent"
                                )}
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-1.5">
                                    {r.private && <Lock className="h-3 w-3 shrink-0 text-warning" />}
                                    <span className="truncate font-mono font-semibold">{r.full_name}</span>
                                  </div>
                                  {r.description && (
                                    <p className="truncate text-[11px] text-muted-foreground">{r.description}</p>
                                  )}
                                </div>
                                <div className="flex shrink-0 items-center gap-1.5">
                                  {r.language && <Pill tone="primary">{r.language}</Pill>}
                                  <Pill tone="muted">{r.default_branch}</Pill>
                                </div>
                              </button>
                            ))}
                            {filteredRepos.length === 0 && (
                              <p className="py-3 text-center text-xs text-muted-foreground">
                                No repositories match your filter.
                              </p>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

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
                <span className="flex items-center justify-between text-muted-foreground">
                  <span>Repository {method === "Webhook" ? "(optional for webhook-triggered push)" : ""}</span>
                  {!isTestMode && repo.trim() && (
                    <button
                      type="button"
                      disabled={inspectingRepo}
                      onClick={() => inspectSelectedRepo(repo.trim(), branch.trim(), selectedConnId)}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-cyan hover:underline disabled:opacity-50"
                    >
                      {inspectingRepo ? <Loader2 className="h-3 w-3 animate-spin" /> : <Search className="h-3 w-3" />}
                      Detect framework
                    </button>
                  )}
                </span>
                <input
                  required={method === "Git push"}
                  className={inputCls}
                  placeholder="owner/repository or https://..."
                  value={repo}
                  onChange={(e) => {
                    setRepo(e.target.value);
                    setDetectedRepo(null);
                  }}
                  onBlur={() => {
                    const val = repo.trim();
                    if (!isTestMode && val && !detectedRepo && (val.includes("/") || val.includes("://"))) {
                      inspectSelectedRepo(val, branch.trim(), selectedConnId);
                    }
                  }}
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span className="flex items-center justify-between text-muted-foreground">
                  <span>Branch</span>
                  {branchesLoading && <Loader2 className="h-3 w-3 animate-spin text-cyan" />}
                </span>
                {branches.length > 0 ? (
                  <select
                    className={`${inputCls} font-mono`}
                    value={branch}
                    onChange={(e) => {
                      const nextBranch = e.target.value;
                      setBranch(nextBranch);
                      if (selectedRepoSlug || repo.trim()) {
                        inspectSelectedRepo(selectedRepoSlug || repo.trim(), nextBranch, selectedConnId);
                      }
                    }}
                  >
                    {branches.map((b) => (
                      <option key={b.name} value={b.name}>
                        {b.name}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    className={`${inputCls} font-mono`}
                    placeholder="main"
                    value={branch}
                    onChange={(e) => setBranch(e.target.value)}
                  />
                )}
              </label>
            </>
          )}

          {(inspectingRepo || detectedRepo) && (
            <div className="sm:col-span-2 rounded-xl border border-cyan/30 bg-cyan/5 px-3.5 py-2.5 text-xs">
              {inspectingRepo ? (
                <div className="flex items-center gap-2 text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin text-cyan" />
                  Inspecting repository manifests to detect framework & runtime...
                </div>
              ) : detectedRepo ? (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <SkillIcon
                      name={detectedRepo.framework_icon || runtimeSkillKey(detectedRepo.runtime)}
                      size={26}
                    />
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5 font-medium text-foreground">
                        <span>Detected: {detectedRepo.framework_name}</span>
                        <Pill tone="primary">{detectedRepo.runtime}</Pill>
                        {detectedRepo.package_manager && (
                          <Pill tone="muted">{detectedRepo.package_manager}</Pill>
                        )}
                        {detectedRepo.has_dockerfile && <Pill tone="success">Dockerfile</Pill>}
                        {detectedRepo.root_directory && detectedRepo.root_directory !== "./" && (
                          <Pill tone="muted">root: {detectedRepo.root_directory}</Pill>
                        )}
                      </div>
                      {engineMode === "native" &&
                        !availableRuntimes.some((r) => r.name === detectedRepo.runtime) && (
                          <p className="mt-0.5 text-[11px] text-warning">
                            {detectedRepo.runtime} is not installed on this host yet —{" "}
                            {isSubAccountUser ? (
                              "contact your administrator to install it"
                            ) : (
                              <>
                                install it in{" "}
                                <Link to="/applications" className="underline">
                                  Applications
                                </Link>
                              </>
                            )}{" "}
                            or switch to Docker Container.
                          </p>
                        )}
                    </div>
                  </div>
                </div>
              ) : null}
            </div>
          )}

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Runtime (installed on host)</span>
            <select
              aria-label="Runtime"
              className={inputCls}
              value={runtime}
              onChange={(e) => {
                const nextRuntime = e.target.value;
                setRuntime(nextRuntime);
                setVersion(versionsForAvailable(nextRuntime)[0] ?? "");
                const metaRt = installedList.find((r) => r.name === nextRuntime);
                if (metaRt?.output_directory) {
                  setOutputDirectory(metaRt.output_directory);
                }
                if (/c#|\.net|dotnet/i.test(nextRuntime) && (port === "3000" || port === "8080")) {
                  setPort("5001");
                } else if (/elixir|phoenix/i.test(nextRuntime) && (port === "3000" || port === "8080")) {
                  setPort("4000");
                } else if (/flutter|static|java|kotlin|rust|dart|swift|c\+\+|go/i.test(nextRuntime) && port === "3000") {
                  setPort("8080");
                }
              }}
            >
              {availableRuntimes.map((r) => (
                <option key={r.name} value={r.name}>
                  {r.name}
                  {!isTestMode && r.detected_version && r.detected_version !== "built-in"
                    ? ` (${r.detected_version})`
                    : ""}
                </option>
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
              {versionsForAvailable(runtime).map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>

          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Install command (auto-detected if blank)</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder={
                /flutter/i.test(runtime)
                  ? "Auto: flutter pub get"
                  : /^dart/i.test(runtime)
                  ? "Auto: dart pub get"
                  : /python/i.test(runtime)
                  ? "Auto: .venv + pip install -r requirements.txt"
                  : /php/i.test(runtime)
                  ? "Auto: composer install (Laravel / Symfony / PHP)"
                  : /c#|\.net|dotnet/i.test(runtime)
                  ? "Auto: dotnet restore"
                  : /ruby/i.test(runtime)
                  ? "Auto: bundle install"
                  : /elixir/i.test(runtime)
                  ? "Auto: mix deps.get"
                  : /go/i.test(runtime)
                  ? "Auto: go mod download"
                  : "Auto: npm / pnpm / yarn / bun install"
              }
              value={installCommand}
              onChange={(e) => setInstallCommand(e.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Build command (auto-detected if blank)</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder={
                /flutter/i.test(runtime)
                  ? "Auto: flutter build web --release"
                  : /python/i.test(runtime)
                  ? "Auto: Django migrate & collectstatic (if manage.py)"
                  : /php/i.test(runtime)
                  ? "Auto: Laravel / Symfony build"
                  : /c#|\.net|dotnet/i.test(runtime)
                  ? "Auto: dotnet publish -c Release -o ./out"
                  : /java|kotlin/i.test(runtime)
                  ? "Auto: Maven / Gradle package"
                  : /rust/i.test(runtime)
                  ? "Auto: cargo build --release"
                  : /swift/i.test(runtime)
                  ? "Auto: swift build -c release"
                  : /c\+\+|cpp/i.test(runtime)
                  ? "Auto: cmake -S . -B build && cmake --build build"
                  : "Auto: Angular / Next.js / Nuxt / React / Vite build"
              }
              value={buildCommand}
              onChange={(e) => setBuildCommand(e.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Start command (auto-detected if blank)</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder={
                /flutter|dart/i.test(runtime)
                  ? "Auto: SPA server from build/web (index.html fallback)"
                  : /python/i.test(runtime)
                  ? "Auto: uvicorn (FastAPI) or gunicorn/runserver (Django)"
                  : /php/i.test(runtime)
                  ? "Auto: php artisan serve (Laravel) or php -S public/"
                  : /c#|\.net|dotnet/i.test(runtime)
                  ? `Auto: dotnet ./out/App.dll --urls http://0.0.0.0:${port || "5001"}`
                  : "Auto: next start / Nuxt Nitro / React dist SPA / npm start"
              }
              value={startCommand}
              onChange={(e) => setStartCommand(e.target.value)}
            />
          </label>
          <label className="block space-y-1.5 text-sm">
            <span className="text-muted-foreground">Output directory</span>
            <input
              className={cn(inputCls, "font-mono text-xs")}
              placeholder={/flutter|dart/i.test(runtime) ? "build/web" : "./"}
              value={outputDirectory}
              onChange={(e) => setOutputDirectory(e.target.value)}
            />
          </label>

          <label className="block space-y-1.5 text-sm sm:col-span-2">
            <span className="flex items-center justify-between text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <KeyRound className="h-3.5 w-3.5 text-cyan" />
                Project <code className="font-mono">.env</code> Variables (optional — auto-written &amp; synced to Website)
              </span>
            </span>
            <textarea
              rows={4}
              spellCheck={false}
              className={cn(inputCls, "h-auto py-2.5 font-mono text-xs leading-5")}
              placeholder={"NODE_ENV=production\nDATABASE_URL=postgres://...\nAPI_KEY=your_key"}
              value={envText}
              onChange={(e) => setEnvText(e.target.value)}
            />
          </label>

          <Btn className="sm:col-span-2" type="submit" disabled={submitting || quotaReached || accountSuspended}>
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            {submitting
              ? "Building & Deploying..."
              : accountSuspended
              ? "Account Suspended"
              : quotaReached
              ? `Deployment Limit Reached (${subQuota?.used ?? 0} / ${subQuota?.limit ?? 0})`
              : `Deploy via ${method}`}
          </Btn>
        </form>
      </Panel>

      <Panel
        title={isTestMode ? "Supported Runtimes" : "Installed Runtimes"}
        icon={Boxes}
        action={
          !isTestMode && hostRuntimes ? (
            <Pill tone="success">{hostRuntimes.installed_count} detected</Pill>
          ) : undefined
        }
      >
        {!isTestMode && !hostRuntimes ? (
          <div className="flex items-center gap-2 py-8 text-xs text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin text-cyan" />
            Detecting installed runtimes on this host...
          </div>
        ) : (
          <div className="space-y-3">
            {installedList.map((r) => (
              <div
                key={r.name}
                title={r.binary || undefined}
                className="flex items-start gap-3 rounded-xl border border-border bg-secondary/40 p-3"
              >
                <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-card p-1">
                  <SkillIcon name={runtimeSkillKey(r.name)} size={24} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold">{r.name}</span>
                    <span className="ml-auto flex flex-wrap gap-1">
                      {!isTestMode && r.detected_version ? (
                        <Pill tone="success">{r.detected_version}</Pill>
                      ) : (
                        r.versions.map((v) => (
                          <Pill key={v} tone="muted">
                            {v}
                          </Pill>
                        ))
                      )}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">{r.note}</p>
                  {runtimeFrameworkLogos(r.name).length > 0 && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {runtimeFrameworkLogos(r.name).map((fw) => (
                        <span
                          key={fw.key}
                          title={fw.label}
                          className="inline-flex items-center gap-1 rounded-md border border-border/60 bg-card/80 px-1.5 py-0.5 text-[10px] text-muted-foreground"
                        >
                          <SkillIcon name={fw.key} size={13} className="rounded-sm" alt={`${fw.label} logo`} />
                          {fw.label}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {!isTestMode && (
              <p className="pt-1 text-xs text-muted-foreground">
                Uninstalled programs are hidden automatically.{" "}
                <Link to="/applications" className="font-medium text-cyan hover:underline">
                  Install more in Applications →
                </Link>
              </p>
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}

function EnvironmentTab({
  liveApps,
  initialAppId,
  onSaved,
}: {
  liveApps: DeployedApp[];
  initialAppId: number | null;
  onSaved: () => void;
}) {
  const [selectedAppId, setSelectedAppId] = useState<number | null>(
    initialAppId ?? liveApps[0]?.id ?? null
  );
  const [env, setEnv] = useState<"Production" | "Preview">("Production");
  const [editorMode, setEditorMode] = useState<"kv" | "raw">("kv");
  const [show, setShow] = useState(false);
  const [allVars, setAllVars] = useState<DeployVariableItem[]>([]);
  const [rawText, setRawText] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (initialAppId && liveApps.some((a) => a.id === initialAppId)) {
      setSelectedAppId(initialAppId);
    } else if (!selectedAppId && liveApps.length > 0 && liveApps[0]) {
      setSelectedAppId(liveApps[0].id);
    }
  }, [initialAppId, liveApps, selectedAppId]);

  useEffect(() => {
    const app = liveApps.find((a) => a.id === selectedAppId);
    if (app) {
      const parsed = parseAppVariables(app);
      setAllVars(parsed);
      setRawText(varsToEnvText(parsed, env));
    }
  }, [selectedAppId, liveApps, env]);

  const selectedApp = liveApps.find((a) => a.id === selectedAppId);
  const visibleVars = allVars.filter((v) => v.environment === env);

  function switchEditorMode(next: "kv" | "raw") {
    if (next === editorMode) return;
    if (next === "raw") {
      setRawText(varsToEnvText(allVars, env));
    } else {
      const parsedEnvVars = envTextToVars(rawText, env, `env-${selectedAppId || 0}-${env}`);
      setAllVars((prev) => [...prev.filter((v) => v.environment !== env), ...parsedEnvVars]);
    }
    setEditorMode(next);
  }

  async function handleSaveEnv(restart = false) {
    if (isTestMode || !selectedAppId) return;
    setSaving(true);
    try {
      let res;
      if (editorMode === "raw" && env === "Production") {
        res = await deployApi.updateEnv(selectedAppId, { rawEnv: rawText, restart });
      } else {
        const nextAll =
          editorMode === "raw"
            ? [
                ...allVars.filter((v) => v.environment !== env),
                ...envTextToVars(rawText, env, `env-${selectedAppId}-${env}`),
              ]
            : allVars;
        const cleaned = nextAll.filter((v) => v.name.trim());
        res = await deployApi.updateEnv(selectedAppId, cleaned, { restart });
      }
      broadcastSync("deployment", "env_updated");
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
      title="Per-Project .env Editor (Synced to Website & Disk)"
      icon={KeyRound}
      action={
        <div className="flex flex-wrap items-center gap-2">
          {!isTestMode && liveApps.length > 0 && (
            <select
              aria-label="Project environment selector"
              className={`${inputCls} h-9 w-52 text-xs`}
              value={selectedAppId ?? ""}
              onChange={(e) => setSelectedAppId(Number(e.target.value))}
            >
              {liveApps.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({parseAppVariables(a).filter((v) => v.environment === "Production").length} vars)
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
          <div className="flex rounded-lg border border-border p-0.5 text-xs">
            <button
              type="button"
              onClick={() => switchEditorMode("kv")}
              className={cn(
                "rounded-md px-2.5 py-1",
                editorMode === "kv" && "bg-cyan font-semibold text-primary-foreground"
              )}
            >
              Key / Value
            </button>
            <button
              type="button"
              onClick={() => switchEditorMode("raw")}
              className={cn(
                "inline-flex items-center gap-1 rounded-md px-2.5 py-1",
                editorMode === "raw" && "bg-cyan font-semibold text-primary-foreground"
              )}
            >
              <FileCode2 className="h-3 w-3" />
              Raw .env
            </button>
          </div>
          {editorMode === "kv" && (
            <Button size="sm" variant="outline" onClick={() => setShow(!show)} aria-label="Toggle variable visibility">
              {show ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            </Button>
          )}
        </div>
      }
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-cyan/25 bg-cyan/5 px-3 py-2 text-xs">
        <span className="text-muted-foreground">
          Each project maintains its own <code className="font-mono text-cyan">.env</code> file on disk, synced in real time with{" "}
          {selectedApp?.domain ? (
            <strong className="font-mono text-foreground">{selectedApp.domain}</strong>
          ) : (
            "its Website entry"
          )}
          .
        </span>
        {!isTestMode && (
          <Link to="/website" className="inline-flex items-center gap-1 font-medium text-cyan hover:underline">
            View on Website Page <ExternalLink className="h-3 w-3" />
          </Link>
        )}
      </div>

      {!isTestMode && liveApps.length === 0 ? (
        <p className="py-10 text-center text-sm text-muted-foreground">
          Deploy a project first to manage its environment variables.
        </p>
      ) : editorMode === "raw" ? (
        <div className="space-y-3">
          <textarea
            aria-label="Raw .env content"
            rows={10}
            spellCheck={false}
            placeholder={"NODE_ENV=production\nPORT=3000\nDATABASE_URL=postgres://..."}
            className={cn(inputCls, "h-auto py-3 font-mono text-xs leading-6")}
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
          />
          {!isTestMode && selectedAppId && (
            <div className="flex flex-wrap justify-end gap-2">
              <Btn variant="ghost" onClick={() => handleSaveEnv(false)} disabled={saving}>
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                Save .env &amp; Sync Website
              </Btn>
              <Btn onClick={() => handleSaveEnv(true)} disabled={saving}>
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCcw className="h-4 w-4" />}
                Save &amp; Restart Process
              </Btn>
            </div>
          )}
        </div>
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
              <>
                <Btn variant="ghost" onClick={() => handleSaveEnv(false)} disabled={saving}>
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                  Save .env &amp; Sync Website
                </Btn>
                <Btn onClick={() => handleSaveEnv(true)} disabled={saving}>
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCcw className="h-4 w-4" />}
                  Save &amp; Restart Process
                </Btn>
              </>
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
