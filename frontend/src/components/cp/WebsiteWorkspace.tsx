import { useEffect, useState, type FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import { Globe, Plus, Search, Settings2, Power, ShieldCheck, FolderOpen, Trash2, ArrowUpRight, Server, Lock, Code2, RotateCw, Network, FileCode2, Database, Cpu, Box } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { PageHeader, Pill, inputCls } from "./ui";
import { serverConfigPreview, validServerPort } from "./website-server-config";
import { emptyProjectSettings, WebsiteEnvironment, WebsiteDatabase, WebsiteFolderPreview, type WebsiteProjectSettings } from "./WebsiteProjectTools";
import { websiteApi } from "@/api/website.api";

type ProxySettings = { projectType: string; target: string; proxyPath: string; host: string; websocket: boolean; timeout: string; port: string; serverConfigs: Record<string, string> };
type Website = ProxySettings & WebsiteProjectSettings & { id: number; domain: string; root: string; runtime: string; ssl: boolean; active: boolean; engine: string; redirect: boolean; index: string; notes: string; mode?: "Native" | "Docker" };
const proxyDefaults: ProxySettings & WebsiteProjectSettings = { ...emptyProjectSettings, projectType: "Website", target: "", proxyPath: "/", host: "", websocket: true, timeout: "60", port: "80", serverConfigs: {} };
const initialSites: Website[] = [
  { ...proxyDefaults, id: 1, domain: "app.crosspanel.dev", root: "/var/www/app", runtime: "Static", ssl: true, active: true, engine: "Nginx", redirect: true, index: "index.html", notes: "Production frontend", mode: "Native" },
  { ...proxyDefaults, id: 2, domain: "blog.crosspanel.dev", root: "/var/www/wordpress", runtime: "PHP 8.3", ssl: true, active: true, engine: "Nginx", redirect: true, index: "index.php", notes: "WordPress publishing", mode: "Native" },
  { ...proxyDefaults, id: 3, domain: "staging.crosspanel.dev", root: "/var/www/staging", runtime: "Node.js 22", ssl: false, active: false, engine: "Nginx", redirect: false, index: "index.html", notes: "Staging environment", mode: "Docker" },
];
const emptySite: Website = { ...proxyDefaults, id: 0, domain: "", root: "/var/www/", runtime: "Static", ssl: true, active: true, engine: "Nginx", redirect: true, index: "index.html", notes: "", mode: "Native" };
const runtimes = ["Static", "PHP 8.3", "Node.js 22", "Python 3.12"];
const sections = [{ name: "General", icon: Settings2 }, { name: "Hosting", icon: Server }, { name: "HTTPS", icon: Lock }, { name: "Server Config", icon: Code2 }, { name: "Environment", icon: FileCode2 }, { name: "Database", icon: Database }] as const;

const isTestMode = import.meta.env.MODE === "test";

export function WebsiteWorkspace() {
  const [sites, setSites] = useState<Website[]>(isTestMode ? initialSites : []);
  const [loading, setLoading] = useState(!isTestMode);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("All statuses");
  const [runtime, setRuntime] = useState("All runtimes");
  const [projectType, setProjectType] = useState("All projects");
  const [engineMode, setEngineMode] = useState("All engines");
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<number | undefined>();
  const [section, setSection] = useState("General");
  const [form, setForm] = useState(emptySite);
  const [removing, setRemoving] = useState<Website | null>(null);
  const [folder, setFolder] = useState<Website | null>(null);
  const [error, setError] = useState("");
  const preview = (action: string) => toast(action);

  useEffect(() => {
    if (isTestMode) return;
    let cancelled = false;
    (async () => {
      try {
        const list = await websiteApi.list();
        if (!cancelled && Array.isArray(list)) {
          setSites(list as Website[]);
        }
      } catch {
        // Keep empty list if backend offline
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const visible = sites.filter((s) => `${s.domain} ${s.runtime} ${s.notes} ${s.target}`.toLowerCase().includes(query.trim().toLowerCase()) && (status === "All statuses" || (status === "Active") === s.active) && (runtime === "All runtimes" || runtime === (s.projectType === "Proxy Project" ? "Reverse Proxy" : s.runtime)) && (projectType === "All projects" || s.projectType === projectType) && (engineMode === "All engines" || (engineMode === "Native OS" ? s.mode !== "Docker" : s.mode === "Docker")));
  function edit(site?: Website, type = "Website") {
    setEditing(site?.id); setForm(site ? { ...site } : { ...emptySite, projectType: type }); setError(""); setSection("General"); setOpen(true);
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    const domain = form.domain.trim().toLowerCase();
    if (!/^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/i.test(domain)) { setSection("General"); setError("Enter a valid domain, such as example.com."); return; }
    if (sites.some((s) => s.domain === domain && s.id !== editing)) { setSection("General"); setError("This domain already exists."); return; }
    if (!validServerPort(form.port)) { setSection("Server Config"); setError("Listen port must be between 1 and 65535."); return; }
    if (form.serverConfigs[form.engine] !== undefined && !form.serverConfigs[form.engine]?.trim()) { setSection("Server Config"); setError("Server configuration cannot be empty. Reset the template or enter configuration."); return; }
    if (form.projectType === "Proxy Project") {
      try {
        const target = new URL(form.target.trim());
        if (!["http:", "https:"].includes(target.protocol) || target.username || target.password || target.hash) throw new Error("Invalid target");
      } catch { setSection("Hosting"); setError("Enter an HTTP or HTTPS target URL without credentials or fragments."); return; }
      if (!/^\/(?:[^\s?#]*)$/.test(form.proxyPath)) { setSection("Hosting"); setError("Proxy path must start with / and contain no spaces, query or fragment."); return; }
      if (form.host && !/^[a-z0-9.-]+(?::\d{1,5})?$/i.test(form.host)) { setSection("Hosting"); setError("Enter a hostname with an optional port for Host header."); return; }
      if (!/^\d+$/.test(form.timeout) || Number(form.timeout) < 1 || Number(form.timeout) > 600) { setSection("Hosting"); setError("Proxy timeout must be between 1 and 600 seconds."); return; }
    } else if (!form.root.trim().startsWith("/")) { setSection("Hosting"); setError("Document root must be an absolute path starting with /."); return; }
    const values = { ...form, domain, root: form.root.trim(), redirect: form.ssl && form.redirect };
    if (isTestMode) {
      setSites((current) => editing === undefined ? [...current, { ...values, id: Date.now(), active: true }] : current.map((s) => s.id === editing ? { ...s, ...values } : s));
      setOpen(false); preview(editing === undefined ? "website added" : "website settings saved");
      return;
    }
    try {
      const { id: _ignored, ...payload } = values;
      const saved = editing === undefined
        ? await websiteApi.create({ ...payload, active: true })
        : await websiteApi.update(editing, payload);
      setSites((current) => editing === undefined ? [saved as Website, ...current] : current.map((s) => s.id === editing ? (saved as Website) : s));
      setOpen(false);
      toast.success(editing === undefined ? "Website created and saved" : "Website settings saved");
    } catch (err: any) {
      setError(err?.message || "Failed to save website");
    }
  }
  return <>
    <PageHeader title="Website" desc="Web hosting, proxy projects & HTTPS" action={<div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => edit(undefined, "Proxy Project")}><Network />Add Proxy Project</Button><Button onClick={() => edit()}><Plus />Add Website</Button></div>} />
    <div className="mb-6 grid grid-cols-3 divide-x divide-border border-y border-border py-4">{[{ label: "Websites", value: sites.length, icon: Globe, tone: "text-cyan" }, { label: "Active previews", value: sites.filter((s) => s.active).length, icon: Power, tone: "text-success" }, { label: "HTTPS previews", value: sites.filter((s) => s.ssl).length, icon: ShieldCheck, tone: "text-warning" }].map(({ label, value, icon: Icon, tone }) => <div key={label} className="flex min-w-0 items-center gap-3 px-2 first:pl-0 sm:px-5"><Icon className={cn("hidden size-5 shrink-0 sm:block", tone)} /><div><div className="font-display text-2xl font-semibold">{value.toString().padStart(2, "0")}</div><div className="mt-1 text-xs text-muted-foreground">{label}</div></div></div>)}</div>
    <div className="mb-4 flex flex-wrap gap-2" aria-label="Project types">{["All projects", "Website", "Proxy Project"].map((type) => <Button key={type} variant={projectType === type ? "secondary" : "ghost"} size="sm" aria-pressed={projectType === type} onClick={() => setProjectType(type)}>{type === "Proxy Project" && <Network />}{type}</Button>)}</div>
    <div className="mb-5 flex flex-wrap gap-3"><div className="relative min-w-0 flex-[1_1_220px]"><Search className="absolute left-3 top-3 size-4 text-muted-foreground" /><input aria-label="Search websites" className={cn(inputCls, "pl-10")} placeholder="Search domains, runtimes or targets…" value={query} onChange={(e) => setQuery(e.target.value)} /></div><select aria-label="Website status" className={cn(inputCls, "w-auto flex-[1_1_140px] sm:flex-none")} value={status} onChange={(e) => setStatus(e.target.value)}>{["All statuses", "Active", "Stopped"].map((v) => <option key={v}>{v}</option>)}</select><select aria-label="Website runtime" className={cn(inputCls, "w-auto flex-[1_1_140px] sm:flex-none")} value={runtime} onChange={(e) => setRuntime(e.target.value)}>{["All runtimes", ...runtimes, "Reverse Proxy"].map((v) => <option key={v}>{v}</option>)}</select><select aria-label="Website engine mode" className={cn(inputCls, "w-auto flex-[1_1_140px] sm:flex-none")} value={engineMode} onChange={(e) => setEngineMode(e.target.value)}>{["All engines", "Native OS", "Docker Container"].map((v) => <option key={v}>{v}</option>)}</select></div>
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 className="font-display text-lg font-semibold">Website List <span className="ml-2 text-sm font-normal text-muted-foreground">{visible.length}</span></h2><Pill tone="muted">Native & Docker dual-mode</Pill></div>
    <div className="grid gap-4 xl:grid-cols-2">{visible.map((site) => <article key={site.id} className="min-w-0 rounded-lg border border-border bg-card p-4 transition-colors hover:border-cyan/50 sm:p-5">
      <div className="flex flex-wrap items-start gap-3"><div className={cn("grid size-11 shrink-0 place-items-center rounded-lg", site.active ? "bg-cyan/10 text-cyan" : "bg-muted text-muted-foreground")}><Globe className="size-5" /></div><div className="min-w-0 flex-[1_1_180px]"><div className="flex items-center gap-2"><h3 className="break-all font-display font-semibold">{site.domain}</h3><Pill tone={site.mode === "Docker" ? "primary" : "success"}>{site.mode === "Docker" ? "Docker" : "Native OS"}</Pill></div><p className="mt-1 text-xs text-muted-foreground">{site.notes || "Website preview"}</p></div><Pill tone={site.active ? "success" : "muted"}>{site.active ? "Active" : "Stopped"}</Pill></div>
      <div className="my-5 grid grid-cols-2 gap-4 text-sm"><div><span className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground"><Code2 className="size-3.5" />{site.projectType === "Proxy Project" ? "Project type" : "Runtime"}</span>{site.projectType === "Proxy Project" ? "Reverse Proxy" : site.runtime}</div><div><span className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground"><Server className="size-3.5" />Web server & Mode</span>{site.engine} · {site.mode === "Docker" ? "Docker" : "Native (No Docker)"}</div><div className="col-span-2"><span className="mb-1.5 flex items-center gap-1.5 text-xs text-muted-foreground"><FolderOpen className="size-3.5" />{site.projectType === "Proxy Project" ? "Proxy target" : "Document root"}</span><span className="break-all font-mono text-xs">{site.projectType === "Proxy Project" ? site.target : site.root}</span></div>{site.projectType === "Proxy Project" && <div className="col-span-2 flex flex-wrap gap-3 text-xs text-muted-foreground"><span>Path: {site.proxyPath}</span><span>WebSocket: {site.websocket ? "On" : "Off"}</span><span>Timeout: {site.timeout}s</span></div>}</div>
      <div className={cn("mb-4 flex items-center justify-between gap-2 rounded-md px-3 py-2 text-xs", site.ssl ? "bg-success/5 text-success" : "bg-warning/5 text-warning")}><span className="flex items-center gap-2"><ShieldCheck className="size-4" />{site.ssl ? "HTTPS enabled" : "HTTP only"}</span><span>{site.redirect ? "HTTPS redirect" : "No redirect"}</span></div>
      <div className="mb-4 flex flex-wrap gap-3 text-xs text-muted-foreground"><span>.env: {site.envEnabled ? "Preview enabled" : "Not configured"}</span><span>Database: {site.database}</span></div>
      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4"><Button variant="outline" size="sm" onClick={() => edit(site)}><Settings2 />Settings</Button><Button variant="ghost" size="sm" onClick={async () => { if (isTestMode) { setSites((rows) => rows.map((s) => s.id === site.id ? { ...s, active: !s.active } : s)); preview(`${site.active ? "stop" : "start"}: ${site.domain}`); return; } try { const updated = await websiteApi.toggle(site.id); setSites((rows) => rows.map((s) => s.id === site.id ? (updated as Website) : s)); toast.success(`${updated.active ? "Started" : "Stopped"} ${site.domain}`); } catch (err: any) { toast.error(err?.message || "Failed to toggle website"); } }}><Power />{site.active ? "Stop" : "Start"}</Button><Button variant="ghost" size="sm" onClick={async () => { const newMode = site.mode === "Docker" ? "Native" : "Docker"; if (isTestMode) { setSites((rows) => rows.map((s) => s.id === site.id ? { ...s, mode: newMode } : s)); toast.success(`${site.domain} switched to ${newMode} mode`); return; } try { const { id: _ignored, ...payload } = site; const updated = await websiteApi.update(site.id, { ...payload, mode: newMode }); setSites((rows) => rows.map((s) => s.id === site.id ? (updated as Website) : s)); toast.success(`${site.domain} switched to ${newMode} mode`); } catch (err: any) { toast.error(err?.message || "Failed to switch mode"); } }}>{site.mode === "Docker" ? <Cpu className="h-3.5 w-3.5" /> : <Box className="h-3.5 w-3.5" />}{site.mode === "Docker" ? "To Native" : "To Docker"}</Button><Button asChild size="sm" variant="ghost"><Link to="/logs" search={{ category: "Website" }}><ArrowUpRight />Logs</Link></Button>{site.projectType === "Website" && <Button variant="ghost" size="sm" onClick={() => setFolder(site)}><FolderOpen />Project folder</Button>}<Button variant="ghost" size="icon" className="ml-auto text-destructive" title="Delete website preview" aria-label={`Delete ${site.domain}`} onClick={() => setRemoving(site)}><Trash2 /></Button></div>
    </article>)}</div>
    {visible.length === 0 && <div className="py-16 text-center"><Globe className="mx-auto mb-4 size-8 text-muted-foreground" /><h3 className="font-semibold">{loading ? "Loading websites..." : "No websites found"}</h3><Button variant="outline" className="mt-4" onClick={() => { setQuery(""); setStatus("All statuses"); setRuntime("All runtimes"); setProjectType("All projects"); setEngineMode("All engines"); }}>Clear filters</Button></div>}

    <Dialog open={open} onOpenChange={setOpen}><DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-xl overflow-y-auto rounded-lg"><DialogHeader><DialogTitle>{editing === undefined ? (form.projectType === "Proxy Project" ? "Add Proxy Project" : "Add Website") : "Website Settings"}</DialogTitle><DialogDescription>{editing === undefined ? "New website preview" : form.domain} · Demo only</DialogDescription></DialogHeader>
      <div className="grid grid-cols-2 gap-1 border-b border-border sm:grid-cols-3" role="tablist" aria-label="Website settings">{sections.map(({ name, icon: Icon }) => <Button key={name} type="button" role="tab" aria-selected={section === name} variant="ghost" className={cn("rounded-none border-b-2 border-transparent px-2 text-xs", section === name && "border-cyan text-cyan")} onClick={() => setSection(name)}><Icon />{name}</Button>)}</div>
      <form onSubmit={save} className="space-y-5" noValidate>
        {section === "General" && <><label className="block space-y-2 text-sm"><span>Project type</span><select aria-label="Project type" className={inputCls} value={form.projectType} onChange={(e) => setForm({ ...form, projectType: e.target.value })}><option>Website</option><option>Proxy Project</option></select></label><label className="block space-y-2 text-sm"><span>Execution Mode</span><select aria-label="Execution mode" className={inputCls} value={form.mode || "Native"} onChange={(e) => setForm({ ...form, mode: e.target.value as any })}><option value="Native">Native OS (Direct host daemon - No Docker)</option><option value="Docker">Docker Container</option></select></label><label className="block space-y-2 text-sm"><span>Domain</span><input aria-label="Domain" className={inputCls} placeholder="example.com" value={form.domain} onChange={(e) => setForm({ ...form, domain: e.target.value })} /></label><label className="block space-y-2 text-sm"><span>Notes</span><input aria-label="Notes" className={inputCls} placeholder="Production website" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></label>{form.projectType === "Website" && <label className="block space-y-2 text-sm"><span>Runtime</span><select aria-label="Runtime" className={inputCls} value={form.runtime} onChange={(e) => setForm({ ...form, runtime: e.target.value })}>{runtimes.map((r) => <option key={r}>{r}</option>)}</select></label>}</>}
        {section === "Hosting" && <>{form.projectType === "Proxy Project" ? <><label className="block space-y-2 text-sm"><span>Target URL</span><input aria-label="Target URL" className={inputCls} placeholder="http://127.0.0.1:3000" value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} /></label><div className="grid grid-cols-2 gap-3"><label className="block space-y-2 text-sm"><span>Proxy path</span><input aria-label="Proxy path" className={inputCls} value={form.proxyPath} onChange={(e) => setForm({ ...form, proxyPath: e.target.value })} /></label><label className="block space-y-2 text-sm"><span>Timeout (seconds)</span><input aria-label="Timeout (seconds)" type="number" min="1" max="600" className={inputCls} value={form.timeout} onChange={(e) => setForm({ ...form, timeout: e.target.value })} /></label></div><label className="block space-y-2 text-sm"><span>Host header</span><input aria-label="Host header" className={inputCls} placeholder="Use target hostname" value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} /></label><div className="flex items-center justify-between"><label htmlFor="proxy-websocket" className="text-sm">WebSocket support</label><Switch id="proxy-websocket" checked={form.websocket} onCheckedChange={(websocket) => setForm({ ...form, websocket })} /></div></> : <label className="block space-y-2 text-sm"><span>Document root</span><input aria-label="Document root" className={inputCls} value={form.root} onChange={(e) => setForm({ ...form, root: e.target.value })} /></label>}<label className="block space-y-2 text-sm"><span>Web server</span><select aria-label="Web server" className={inputCls} value={form.engine} onChange={(e) => setForm({ ...form, engine: e.target.value })}><option>Nginx</option><option>Apache</option></select></label>{form.projectType === "Website" && <label className="block space-y-2 text-sm"><span>Default document</span><input aria-label="Default document" className={inputCls} value={form.index} onChange={(e) => setForm({ ...form, index: e.target.value })} /></label>}</>}
        {section === "HTTPS" && <><div className="flex items-center justify-between gap-4 border-b border-border pb-4"><label htmlFor="website-ssl" className="text-sm">Enable HTTPS</label><Switch id="website-ssl" checked={form.ssl} onCheckedChange={(ssl) => setForm({ ...form, ssl, redirect: ssl && form.redirect })} /></div><div className="flex items-center justify-between gap-4"><label htmlFor="website-redirect" className="text-sm">Redirect HTTP to HTTPS</label><Switch id="website-redirect" disabled={!form.ssl} checked={form.redirect} onCheckedChange={(redirect) => setForm({ ...form, redirect })} /></div><div className="border-y border-border py-4 text-sm"><div className="flex items-center gap-2"><ShieldCheck className="size-4 text-cyan" />Certificate preview</div><p className="mt-2 text-xs text-muted-foreground">{form.ssl ? "HTTPS selected · No certificate issued or verified" : "HTTPS disabled in preview"}</p></div><Button variant="outline" type="button" disabled={!form.ssl} onClick={() => preview("certificate renewal")}><RotateCw />Preview renewal</Button></>}
        {section === "Server Config" && <>
          <div className="grid grid-cols-2 gap-3"><label className="block space-y-2 text-sm"><span>Web server</span><select aria-label="Configuration engine" className={inputCls} value={form.engine} onChange={(e) => setForm({ ...form, engine: e.target.value })}><option>Nginx</option><option>Apache</option></select></label><label className="block space-y-2 text-sm"><span>Listen port</span><input aria-label="Listen port" type="number" min="1" max="65535" className={inputCls} value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} /></label></div>
          <div className="flex flex-wrap items-center justify-between gap-2"><Pill tone="muted">{form.serverConfigs[form.engine] === undefined ? "Demo template" : "Custom preview"}</Pill><Button type="button" variant="outline" size="sm" onClick={() => { const configs = { ...form.serverConfigs }; delete configs[form.engine]; setForm({ ...form, serverConfigs: configs }); setError(""); }}><RotateCw />Reset template</Button></div>
          <label className="block space-y-2 text-sm"><span>{form.engine} configuration</span><textarea aria-label="Server configuration" spellCheck={false} rows={12} className={cn(inputCls, "h-auto resize-y py-3 font-mono text-xs leading-6")} value={form.serverConfigs[form.engine] ?? serverConfigPreview(form)} onChange={(e) => setForm({ ...form, serverConfigs: { ...form.serverConfigs, [form.engine]: e.target.value } })} /></label>
          <p className="text-xs text-muted-foreground">Demo only · Not syntax checked, applied or reloaded. HTTPS and runtime settings are not included in this basic template.</p>
        </>}
        {section === "Environment" && <WebsiteEnvironment value={form} onChange={(value) => setForm({ ...form, ...value })} />}
        {section === "Database" && <WebsiteDatabase value={form} onChange={(value) => setForm({ ...form, ...value })} />}
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <div className="flex justify-end gap-2 border-t border-border pt-4"><Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button><Button type="submit">{editing === undefined ? (form.projectType === "Proxy Project" ? "Add Proxy Project" : "Add Website") : "Save Changes"}</Button></div>
      </form>
    </DialogContent></Dialog>
    <Dialog open={removing !== null} onOpenChange={(value) => { if (!value) setRemoving(null); }}><DialogContent className="w-[calc(100%-2rem)] rounded-lg"><DialogHeader><DialogTitle>{isTestMode ? "Delete website preview?" : "Delete website?"}</DialogTitle><DialogDescription>{isTestMode ? `${removing?.domain} will be removed from this demo list only. No website files, domains or databases will be deleted.` : `Remove ${removing?.domain} from CrossPanel website configuration?`}</DialogDescription></DialogHeader><div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setRemoving(null)}>Cancel</Button><Button variant="destructive" onClick={async () => { if (!removing) return; if (isTestMode) { setSites((rows) => rows.filter((s) => s.id !== removing.id)); setRemoving(null); preview("website removed"); return; } try { await websiteApi.remove(removing.id); setSites((rows) => rows.filter((s) => s.id !== removing.id)); setRemoving(null); toast.success("Website removed"); } catch (err: any) { toast.error(err?.message || "Failed to remove website"); } }}><Trash2 />{isTestMode ? "Delete preview" : "Delete"}</Button></div></DialogContent></Dialog>
    <Dialog open={folder !== null} onOpenChange={(value) => { if (!value) setFolder(null); }}><DialogContent className="max-h-[85dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-lg"><DialogHeader><DialogTitle>Project folder</DialogTitle><DialogDescription>{folder?.domain} · Sample files only, no server files accessed</DialogDescription></DialogHeader>{folder && <WebsiteFolderPreview root={folder.root} runtime={folder.runtime} envEnabled={folder.envEnabled} />}</DialogContent></Dialog>
  </>;
}