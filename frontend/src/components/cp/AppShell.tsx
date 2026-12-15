import { Link, useRouterState } from "@tanstack/react-router";
import { useEffect, useState, type ReactNode } from "react";
import { Menu, SquareTerminal, Sprout, Heart, WifiOff, Activity, Loader2, BookOpen, Cloud } from "lucide-react";
import { mainNav, mgmtNav } from "./nav";
import { cn } from "@/lib/utils";
import { ThemeSwitcher } from "./theme";
import { SearchPalette } from "./SearchPalette";
import { MobileNav } from "./MobileNav";
import { UserMenu } from "./UserMenu";
import { TaskQueueModal } from "./TaskQueueModal";
import { CrossTechSidebarPromo, CROSSTECH_LINKS } from "./CrossTechPromo";
import { tasksApi, type QueueTask } from "@/api/tasks.api";
import { apiClient } from "@/api/client";

function NavItem({
  item,
  collapsed,
  active,
  queueRunningCount,
  queueTotalCount,
  onOpenQueue,
}: {
  item: (typeof mainNav)[number] | (typeof mgmtNav)[number];
  collapsed: boolean;
  active: boolean;
  queueRunningCount?: number;
  queueTotalCount?: number;
  onOpenQueue?: () => void;
}) {
  const Icon = item.icon;
  const isLogsItem = item.url === "/logs";
  const badgeCount = (queueRunningCount ?? 0) > 0 ? queueRunningCount! : (queueTotalCount ?? 0);

  return (
    <div className="relative flex items-center">
      <Link
        to={item.url}
        title={item.title}
        className={cn(
          "flex flex-1 items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
          active ? "bg-gradient-primary text-primary-foreground shadow-glow" : "text-sidebar-foreground hover:bg-sidebar-accent",
          collapsed && "justify-center px-2",
        )}
      >
        <Icon className="h-5 w-5 shrink-0" />
        {!collapsed && <span className="flex-1 truncate">{item.title}</span>}
      </Link>
      {isLogsItem && onOpenQueue && (
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            onOpenQueue();
          }}
          title="View real-time task queue logs"
          aria-label={`Task queue (${badgeCount})`}
          className={cn(
            "shrink-0 rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold transition-colors",
            collapsed ? "absolute right-1 top-1 px-1.5 py-0 text-[10px]" : "mr-2",
            (queueRunningCount ?? 0) > 0
              ? "animate-pulse bg-cyan text-primary-foreground"
              : badgeCount > 0
              ? "bg-primary/20 text-cyan hover:bg-primary/30"
              : "bg-secondary text-muted-foreground hover:bg-accent"
          )}
        >
          {badgeCount}
        </button>
      )}
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const [queueOpen, setQueueOpen] = useState(false);
  const [queueFocusTaskId, setQueueFocusTaskId] = useState<string | null>(null);
  const [tasks, setTasks] = useState<QueueTask[]>([]);
  const [runningCount, setRunningCount] = useState(0);
  const [totalCount, setTotalCount] = useState(0);
  const [apiStatus, setApiStatus] = useState<"checking" | "online" | "offline">(
    import.meta.env.MODE === "test" ? "online" : "checking"
  );
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const path = useRouterState({ select: (r) => r.location.pathname });
  const userRole = (() => {
    if (import.meta.env.MODE === "test" || typeof window === "undefined") return "administrator";
    try {
      const raw = localStorage.getItem("cp_user");
      const u = raw ? JSON.parse(raw) : null;
      return String(u?.role || "").toLowerCase();
    } catch {
      return "";
    }
  })();
  const isSubAccountUser = userRole === "subaccount";
  const isAdminUser = ["superadmin", "administrator", "admin"].includes(userRole);
  const hasToken = import.meta.env.MODE === "test" || (typeof window !== "undefined" && Boolean(localStorage.getItem("cp_token")));

  const subAccountAllowedPaths = ["/sub-accounts", "/deployments", "/website", "/databases", "/files", "/account", "/login"];
  const adminOnlyPaths = ["/users", "/settings", "/server", "/security", "/waf", "/sub-accounts"];

  const isRouteAllowed = (() => {
    if (import.meta.env.MODE === "test" || path === "/login") return true;
    if (!hasToken) return false;
    if (isSubAccountUser) {
      return subAccountAllowedPaths.includes(path) || path.startsWith("/deployments/");
    }
    if (!isAdminUser && adminOnlyPaths.includes(path)) return false;
    return true;
  })();

  const visibleMainNav = isSubAccountUser
    ? mainNav.filter((i) => ["/deployments", "/website", "/databases", "/files"].includes(i.url))
    : isAdminUser
    ? mainNav
    : mainNav.filter((i) => !adminOnlyPaths.includes(i.url));
  const visibleMgmtNav = isSubAccountUser
    ? mgmtNav.filter((i) => i.url === "/sub-accounts")
    : isAdminUser
    ? mgmtNav
    : mgmtNav.filter((i) => !adminOnlyPaths.includes(i.url));

  useEffect(() => {
    const handleOnline = () => setIsOnline(true);
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

  const fetchTasks = async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      const res = await tasksApi.list();
      setApiStatus("online");
      if (res && Array.isArray(res.tasks)) {
        setTasks(res.tasks);
        setRunningCount(res.running_count ?? 0);
        setTotalCount(res.total_count ?? res.tasks.length);
      }
    } catch {
      setApiStatus("offline");
    }
  };

  const checkApiHealth = async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      await apiClient.get("/info");
      setApiStatus("online");
    } catch {
      setApiStatus("offline");
    }
  };

  useEffect(() => {
    if (import.meta.env.MODE === "test") return;
    if (path !== "/login" && !hasToken) {
      window.location.href = "/login";
      return;
    }
    if (!isRouteAllowed) {
      window.location.href = isSubAccountUser ? "/sub-accounts" : "/";
      return;
    }
    if (isSubAccountUser) {
      void checkApiHealth();
      const healthTimer = setInterval(() => {
        void checkApiHealth();
      }, 10000);
      return () => clearInterval(healthTimer);
    }
    fetchTasks();
    const intervalMs = queueOpen || runningCount > 0 ? 1200 : 3000;
    const timer = setInterval(fetchTasks, intervalMs);
    return () => clearInterval(timer);
  }, [path, userRole, isSubAccountUser, isRouteAllowed, hasToken, queueOpen, runningCount]);

  useEffect(() => {
    if (import.meta.env.MODE === "test") return;
    const handleOpenQueue = (ev: Event) => {
      const detail = (ev as CustomEvent<{ taskId?: string | null }>).detail;
      if (detail?.taskId) setQueueFocusTaskId(detail.taskId);
      else setQueueFocusTaskId(null);
      void fetchTasks();
      setQueueOpen(true);
    };
    const handleRefreshQueue = () => {
      void fetchTasks();
    };
    window.addEventListener("crosspanel:open-task-queue", handleOpenQueue);
    window.addEventListener("crosspanel:refresh-tasks", handleRefreshQueue);
    return () => {
      window.removeEventListener("crosspanel:open-task-queue", handleOpenQueue);
      window.removeEventListener("crosspanel:refresh-tasks", handleRefreshQueue);
    };
  }, []);

  if (path === "/login") {
    return <main className="min-h-screen w-full">{children}</main>;
  }

  if (!isRouteAllowed) {
    return (
      <div className="grid min-h-screen w-full place-items-center text-sm text-muted-foreground">
        Redirecting...
      </div>
    );
  }

  return (
    <div className="flex min-h-screen w-full">
      <aside className={cn("sticky top-0 hidden h-screen shrink-0 flex-col border-r border-sidebar-border bg-sidebar backdrop-blur-xl transition-all md:flex", collapsed ? "w-[76px]" : "w-60")}>
        <div className="flex flex-col items-center gap-1 px-4 py-5">
          <img
            src="/icon.png"
            alt="CrossPanel Logo"
            className="h-11 w-11 rounded-xl object-contain shadow-glow"
          />
          {!collapsed && (
            <>
              <div className="font-display text-xl font-bold">Cross<span className="text-cyan">Panel</span></div>
              <div className="text-[11px] text-muted-foreground">All-in-One DevOps Workspace</div>
            </>
          )}
        </div>
        <nav className="flex-1 space-y-1 overflow-y-auto px-3">
          {visibleMainNav.map((i) => <NavItem key={i.url} item={i} collapsed={collapsed} active={i.url === "/" ? path === "/" : path === i.url || path.startsWith(`${i.url}/`)} />)}
          <div className={cn("pt-5 pb-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground", collapsed ? "text-center" : "px-3")}>{collapsed ? "•" : (isSubAccountUser ? "Account" : "Management")}</div>
          {visibleMgmtNav.map((i) => (
            <NavItem
              key={i.url}
              item={i}
              collapsed={collapsed}
              active={path === i.url || path.startsWith(`${i.url}/`)}
              queueRunningCount={i.url === "/logs" ? runningCount : undefined}
              queueTotalCount={i.url === "/logs" ? totalCount : undefined}
              onOpenQueue={i.url === "/logs" ? () => { fetchTasks(); setQueueOpen(true); } : undefined}
            />
          ))}
        </nav>
        {!collapsed && (
          <div className="pt-2">
            <CrossTechSidebarPromo />
            <div className="mx-3 mb-3 rounded-xl border border-success/40 bg-success/10 p-3">
              <div className="flex items-center gap-2 font-display font-bold text-success"><Sprout className="h-4 w-4" /> Open-Source</div>
              <div className="text-sm">Free Forever</div>
              <div className="flex items-center justify-between text-[11px] text-muted-foreground">Build. Deploy. Grow. <Heart className="h-3.5 w-3.5 text-success" /></div>
            </div>
          </div>
        )}
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-border bg-background/60 px-3 md:h-16 md:gap-3 md:px-4 backdrop-blur-xl">
          <button onClick={() => setCollapsed((c) => !c)} className="hidden rounded-lg p-2 hover:bg-accent md:block" aria-label="Toggle sidebar" ><Menu className="h-5 w-5" /></button>
          <Link to="/" className="shrink-0 md:hidden" aria-label="CrossPanel home">
            <img src="/icon.png" alt="CrossPanel Logo" className="h-9 w-9 rounded-xl object-contain shadow-glow" />
          </Link>
          <SearchPalette />
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <div
              title={
                apiStatus === "online"
                  ? "Backend API Connected"
                  : apiStatus === "offline"
                  ? "Backend API Offline"
                  : "Checking Backend API..."
              }
              aria-label={`API status: ${apiStatus}`}
              className={cn(
                "flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
                apiStatus === "online"
                  ? "border-success/40 bg-success/10 text-success"
                  : apiStatus === "offline"
                  ? "border-destructive/40 bg-destructive/10 text-destructive"
                  : "border-border bg-secondary/50 text-muted-foreground"
              )}
            >
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  apiStatus === "online"
                    ? "bg-success"
                    : apiStatus === "offline"
                    ? "animate-pulse bg-destructive"
                    : "bg-muted-foreground"
                )}
              />
              <span className="hidden sm:inline">
                {apiStatus === "online" ? "API Online" : apiStatus === "offline" ? "API Offline" : "API..."}
              </span>
              <span className="sm:hidden">API</span>
            </div>
            {!isOnline && (
              <div
                title="No internet connection"
                aria-label="No internet connection"
                className="flex items-center gap-1.5 rounded-full border border-warning/40 bg-warning/10 px-2.5 py-1 text-xs font-medium text-warning"
              >
                <WifiOff className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">No Internet</span>
              </div>
            )}
            {!isSubAccountUser && (
              <>
                <a
                  href={CROSSTECH_LINKS.cloud}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Deploy on CrossTech Cloud (cloud.crosstech.asia)"
                  className="hidden items-center gap-1.5 rounded-full border border-cyan/40 bg-cyan/10 px-3 py-1.5 text-xs font-semibold text-cyan transition hover:bg-cyan/20 xl:inline-flex"
                >
                  <Cloud className="h-3.5 w-3.5" /> CrossTech Cloud
                </a>
                <a
                  href={CROSSTECH_LINKS.docs}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="CrossPanel Guides & Documentation"
                  className="hidden items-center gap-1.5 rounded-full border border-border bg-secondary/50 px-3 py-1.5 text-xs font-medium text-muted-foreground transition hover:border-cyan/40 hover:text-foreground 2xl:inline-flex"
                >
                  <BookOpen className="h-3.5 w-3.5 text-cyan" /> Docs
                </a>
                <Link to="/terminal" className="hidden items-center gap-2 rounded-full border border-success bg-success/10 px-4 py-2 text-sm font-semibold shadow-glow-success lg:flex">
                  <SquareTerminal className="h-4 w-4 text-success" /> Web Terminal
                </Link>
                <button
                  onClick={() => { fetchTasks(); setQueueOpen(true); }}
                  className={cn(
                    "relative inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-xs font-medium transition-colors hover:bg-accent",
                    runningCount > 0 ? "border-cyan/60 bg-cyan/10 text-cyan" : "border-border text-foreground"
                  )}
                  aria-label="Notifications & Task Queue"
                  title="Multi-Queue Tasks & Real-Time Logs"
                >
                  {runningCount > 0 ? (
                    <Loader2 className="h-4 w-4 animate-spin text-cyan" />
                  ) : (
                    <Activity className="h-4 w-4" />
                  )}
                  <span className="hidden sm:inline">Tasks</span>
                  {(runningCount > 0 || totalCount > 0) && (
                    <span
                      className={cn(
                        "grid min-w-[18px] place-items-center rounded-full px-1 text-[10px] font-bold",
                        runningCount > 0
                          ? "bg-cyan text-primary-foreground"
                          : "bg-secondary text-muted-foreground"
                      )}
                    >
                      {runningCount > 0 ? runningCount : totalCount}
                    </span>
                  )}
                </button>
              </>
            )}
            <div className="hidden sm:block"><ThemeSwitcher /></div>
            <UserMenu />
          </div>
        </header>
        {!isOnline && (
          <div
            role="alert"
            className="flex items-center justify-center gap-2 border-b border-warning/30 bg-warning/10 px-4 py-2 text-xs font-medium text-warning sm:text-sm"
          >
            <WifiOff className="h-4 w-4 shrink-0" />
            <span>
              No internet connection detected. Local panel controls remain available, but remote features (updates, Git deploy, tunnels, package installs) require internet.
            </span>
          </div>
        )}
        {apiStatus === "offline" && (
          <div
            role="alert"
            className="flex items-center justify-center gap-2 border-b border-destructive/30 bg-destructive/10 px-4 py-2 text-xs font-medium text-destructive sm:text-sm"
          >
            <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-destructive" />
            <span>Backend API is unreachable. Check that the CrossPanel server is running — retrying automatically.</span>
          </div>
        )}
        <main className="min-w-0 flex-1 p-3 pb-28 sm:p-4 md:p-6 md:pb-6">{children}</main>
        <MobileNav />
      </div>
      <TaskQueueModal
        open={queueOpen}
        onOpenChange={setQueueOpen}
        tasks={tasks}
        onRefresh={fetchTasks}
        initialTaskId={queueFocusTaskId}
      />
    </div>
  );
}
