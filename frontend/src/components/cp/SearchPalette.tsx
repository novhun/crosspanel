import { useEffect, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import { Search, Boxes, Database, Server, Zap, Globe, Moon, Sun, Palette, Rocket, FolderOpen, Users } from "lucide-react";
import { toast } from "sonner";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator, CommandShortcut } from "@/components/ui/command";
import { mainNav, mgmtNav } from "./nav";
import { deployApi } from "@/api/deploy.api";
import { websiteApi, type WebsiteItem } from "@/api/website.api";
import { databaseApi, type ManagedDatabaseRecord } from "@/api/database.api";
import type { DeployedApp } from "@/types/deploy.types";

const apps = ["WordPress", "FastAPI", "Node.js", "React", "Laravel", "Django", "Express", "PostgreSQL", "Redis", "MongoDB"];
const services = ["Nginx", "PHP-FPM", "MariaDB", "Docker", "Redis"];
const sampleDatabases = ["wp_production", "api_core", "analytics", "shop_db"];
const tunnels = ["app.crosspanel.dev", "api.crosspanel.dev"];
const isTestMode = import.meta.env.MODE === "test";

const SUB_ACCOUNT_ALLOWED_URLS = ["/deployments", "/website", "/databases", "/files", "/sub-accounts"];
const ADMIN_ONLY_PATHS = ["/users", "/settings", "/server", "/security", "/waf", "/sub-accounts"];

function getCurrentUserRole(): string {
  if (isTestMode || typeof window === "undefined") return "administrator";
  try {
    const raw = localStorage.getItem("cp_user");
    const u = raw ? JSON.parse(raw) : null;
    return String(u?.role || "").toLowerCase();
  } catch {
    return "";
  }
}

function setTheme(t: string) {
  localStorage.setItem("cp-theme", t);
  document.documentElement.dataset["theme"] = t;
  document.documentElement.classList.toggle("dark", t !== "light");
  window.dispatchEvent(new Event("cp-theme"));
}

export function SearchPalette() {
  const [open, setOpen] = useState(false);
  const [liveDeployments, setLiveDeployments] = useState<DeployedApp[]>([]);
  const [liveWebsites, setLiveWebsites] = useState<WebsiteItem[]>([]);
  const [liveDatabases, setLiveDatabases] = useState<ManagedDatabaseRecord[]>([]);
  const [loadingLive, setLoadingLive] = useState(false);
  const navigate = useNavigate();

  const userRole = getCurrentUserRole();
  const isSubAccountUser = userRole === "subaccount";
  const isAdminUser = ["superadmin", "administrator", "admin"].includes(userRole);

  const visiblePages = (() => {
    const all = [...mainNav, ...mgmtNav];
    if (isSubAccountUser) {
      return all
        .filter((p) => SUB_ACCOUNT_ALLOWED_URLS.includes(p.url))
        .map((p) => (p.url === "/sub-accounts" ? { ...p, title: "My Sub Account" } : p));
    }
    if (!isAdminUser) {
      return all.filter((p) => !ADMIN_ONLY_PATHS.includes(p.url));
    }
    return all;
  })();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      }
      if (e.key === "/" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!open || isTestMode) return;
    let cancelled = false;
    setLoadingLive(true);
    Promise.allSettled([
      deployApi.getApps(),
      websiteApi.list(),
      databaseApi.list(),
    ])
      .then(([depsRes, sitesRes, dbsRes]) => {
        if (cancelled) return;
        if (depsRes.status === "fulfilled" && Array.isArray(depsRes.value)) {
          setLiveDeployments(depsRes.value);
        }
        if (sitesRes.status === "fulfilled" && Array.isArray(sitesRes.value)) {
          setLiveWebsites(sitesRes.value);
        }
        if (dbsRes.status === "fulfilled" && Array.isArray(dbsRes.value)) {
          setLiveDatabases(dbsRes.value);
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingLive(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, userRole]);

  const go = (to: string) => {
    setOpen(false);
    navigate({ to });
  };
  const act = (msg: string) => {
    setOpen(false);
    toast(msg);
  };

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        className="relative flex h-10 max-w-md flex-1 items-center gap-2 rounded-full border border-input bg-secondary/60 px-3 text-sm text-muted-foreground hover:bg-accent sm:px-4"
      >
        <Search className="h-4 w-4 shrink-0" />
        <span className="hidden truncate sm:inline">
          {isSubAccountUser ? "Search my deployments, websites, databases..." : "Search anything..."}
        </span>
        <kbd className="ml-auto hidden rounded border border-border bg-background/60 px-1.5 py-0.5 font-mono text-[10px] sm:inline">
          Ctrl K
        </kbd>
      </button>
      <CommandDialog open={open} onOpenChange={setOpen}>
        <CommandInput
          placeholder={
            isSubAccountUser
              ? "Search your deployments, websites, databases, pages..."
              : "Search pages, deployments, websites, apps, services, databases..."
          }
        />
        <CommandList className="max-h-[420px]">
          <CommandEmpty>
            {loadingLive ? "Searching your workspace..." : "No results found."}
          </CommandEmpty>

          <CommandGroup heading={isSubAccountUser ? "My Workspace Pages" : "Pages"}>
            {visiblePages.map((p) => (
              <CommandItem key={p.url} value={`page ${p.title} ${p.url}`} onSelect={() => go(p.url)}>
                <p.icon className="h-4 w-4" />
                {p.title}
              </CommandItem>
            ))}
          </CommandGroup>

          {liveDeployments.length > 0 && (
            <>
              <CommandSeparator />
              <CommandGroup heading={isSubAccountUser ? "My Deployments" : "Deployments"}>
                {liveDeployments.map((app) => (
                  <CommandItem
                    key={`dep-${app.id}`}
                    value={`deployment ${app.name} ${app.domain || ""} ${app.runtime || ""}`}
                    onSelect={() => {
                      setOpen(false);
                      navigate({
                        to: "/deployments/$projectId/settings",
                        params: { projectId: String(app.id) },
                      });
                    }}
                  >
                    <Rocket className="h-4 w-4 text-cyan" />
                    <span className="font-mono">{app.name}</span>
                    {app.domain && (
                      <span className="ml-2 truncate text-xs text-muted-foreground">{app.domain}</span>
                    )}
                    <CommandShortcut>{app.status}</CommandShortcut>
                  </CommandItem>
                ))}
              </CommandGroup>
            </>
          )}

          {liveWebsites.length > 0 && (
            <>
              <CommandSeparator />
              <CommandGroup heading={isSubAccountUser ? "My Websites" : "Websites"}>
                {liveWebsites.map((site) => (
                  <CommandItem
                    key={`site-${site.id}`}
                    value={`website domain ${site.domain} ${site.sourceApp || ""} ${site.runtime || ""}`}
                    onSelect={() => go("/website")}
                  >
                    <Globe className="h-4 w-4 text-cyan" />
                    <span className="font-mono">{site.domain}</span>
                    {site.sourceApp && (
                      <span className="ml-2 truncate text-xs text-muted-foreground">→ {site.sourceApp}</span>
                    )}
                    <CommandShortcut>{site.active ? "Active" : "Stopped"}</CommandShortcut>
                  </CommandItem>
                ))}
              </CommandGroup>
            </>
          )}

          {(liveDatabases.length > 0 || (!isSubAccountUser && isTestMode)) && (
            <>
              <CommandSeparator />
              <CommandGroup heading={isSubAccountUser ? "My Databases" : "Databases"}>
                {isTestMode && !isSubAccountUser
                  ? sampleDatabases.map((d) => (
                      <CommandItem key={d} value={`database ${d}`} onSelect={() => go("/databases")}>
                        <Database className="h-4 w-4" />
                        <span className="font-mono">{d}</span>
                      </CommandItem>
                    ))
                  : liveDatabases.map((d) => (
                      <CommandItem
                        key={`db-${d.id}-${d.name}`}
                        value={`database ${d.name} ${d.engine} ${d.user || ""}`}
                        onSelect={() => go("/databases")}
                      >
                        <Database className="h-4 w-4 text-success" />
                        <span className="font-mono">{d.name}</span>
                        <CommandShortcut>{d.engine}</CommandShortcut>
                      </CommandItem>
                    ))}
              </CommandGroup>
            </>
          )}

          <CommandSeparator />
          <CommandGroup heading="Quick Actions">
            {isSubAccountUser ? (
              <>
                <CommandItem value="new deployment git zip" onSelect={() => go("/deployments")}>
                  <Rocket className="h-4 w-4 text-cyan" />
                  Manage Deployments
                </CommandItem>
                <CommandItem value="connect domain website ssl" onSelect={() => go("/website")}>
                  <Globe className="h-4 w-4 text-cyan" />
                  Connect Domain / Website
                </CommandItem>
                <CommandItem value="create database sql" onSelect={() => go("/databases")}>
                  <Database className="h-4 w-4 text-success" />
                  Manage Databases
                </CommandItem>
                <CommandItem value="open file manager" onSelect={() => go("/files")}>
                  <FolderOpen className="h-4 w-4" />
                  Open File Manager
                </CommandItem>
                <CommandItem value="my sub account quota" onSelect={() => go("/sub-accounts")}>
                  <Users className="h-4 w-4" />
                  View My Account Quotas
                </CommandItem>
              </>
            ) : (
              <>
                <CommandItem value="open phpmyadmin database" onSelect={() => go("/databases")}>
                  <Database className="h-4 w-4" />
                  Open Databases / phpMyAdmin
                  <CommandShortcut>DB</CommandShortcut>
                </CommandItem>
                <CommandItem value="new tunnel cloudflare ngrok" onSelect={() => go("/tunnels")}>
                  <Globe className="h-4 w-4" />
                  Create Network Tunnel
                </CommandItem>
                <CommandItem value="dns manager zones records hosts" onSelect={() => go("/dns")}>
                  <Globe className="h-4 w-4" />
                  Open DNS Manager
                </CommandItem>
                <CommandItem value="deploy now git" onSelect={() => go("/deployments")}>
                  <Zap className="h-4 w-4" />
                  Deploy Now
                </CommandItem>
              </>
            )}
            <CommandItem value="theme dark mode" onSelect={() => { setTheme("dark"); setOpen(false); }}>
              <Moon className="h-4 w-4" />
              Switch to Dark mode
            </CommandItem>
            <CommandItem value="theme light mode" onSelect={() => { setTheme("light"); setOpen(false); }}>
              <Sun className="h-4 w-4" />
              Switch to Light mode
            </CommandItem>
            <CommandItem value="theme colorful mode" onSelect={() => { setTheme("colorful"); setOpen(false); }}>
              <Palette className="h-4 w-4" />
              Switch to Colorful mode
            </CommandItem>
          </CommandGroup>

          {!isSubAccountUser && (
            <>
              <CommandSeparator />
              <CommandGroup heading="Services">
                {services.map((s) => (
                  <CommandItem key={s} value={`service restart ${s}`} onSelect={() => act(`Restarting ${s}`)}>
                    <Server className="h-4 w-4" />
                    Restart {s}
                  </CommandItem>
                ))}
              </CommandGroup>
              <CommandGroup heading="Install App">
                {apps.map((a) => (
                  <CommandItem key={a} value={`app install ${a}`} onSelect={() => act(`Installing ${a}`)}>
                    <Boxes className="h-4 w-4" />
                    Install {a}
                  </CommandItem>
                ))}
              </CommandGroup>
              <CommandGroup heading="Tunnels">
                {tunnels.map((t) => (
                  <CommandItem key={t} value={`tunnel ${t}`} onSelect={() => go("/tunnels")}>
                    <Globe className="h-4 w-4" />
                    <span className="font-mono">{t}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            </>
          )}
        </CommandList>
      </CommandDialog>
    </>
  );
}
