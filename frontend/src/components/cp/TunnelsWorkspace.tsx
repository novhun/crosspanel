import { useState, useEffect } from "react";
import { Activity, ArrowRight, Cloud, Download, FileText, Globe, Lock, Network, Play, Plus, RefreshCw, RotateCw, Search, Settings2, Square, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AppVersionActions } from "./AppVersionActions";
import { PageHeader, Pill, inputCls } from "./ui";
import { initialTunnels, tunnelDefaults, validateTunnel, type Provider, type Tunnel, type TunnelDraft } from "./tunnel-data";
import { tunnelApi } from "@/api/tunnel.api";

const isTestMode = import.meta.env.MODE === "test";
const providers: Provider[] = ["Cloudflare", "Ngrok"];

export function TunnelsWorkspace() {
  const [tunnels, setTunnels] = useState<Tunnel[]>(isTestMode ? initialTunnels : []);
  const [installed, setInstalled] = useState<Record<Provider, boolean>>({ Cloudflare: true, Ngrok: false });
  const [versions, setVersions] = useState<Record<Provider, string>>({ Cloudflare: "2024.10.0", Ngrok: "3.16.0" });
  const [tab, setTab] = useState("configuration");
  const [query, setQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState("All providers");
  const [status, setStatus] = useState("All statuses");
  const [os, setOs] = useState("Linux");
  const [architecture, setArchitecture] = useState("x64");
  const [form, setForm] = useState<TunnelDraft>();
  const [editing, setEditing] = useState<number>();
  const [error, setError] = useState("");
  const [removing, setRemoving] = useState<Tunnel>();
  const [logs, setLogs] = useState<Tunnel>();
  const [events, setEvents] = useState<Array<{ id: number; domain: string; message: string; time: string }>>(
    isTestMode ? [{ id: 0, domain: "Panel", message: "Sample tunnel inventory loaded", time: "Sample" }] : []
  );
  const [isLive, setIsLive] = useState(false);

  const loadTunnels = async () => {
    if (isTestMode) return;
    try {
      const list = await tunnelApi.list();
      setIsLive(true);
      if (Array.isArray(list)) {
        setTunnels(
          list.map((t, idx) => ({
            id: Number(t.id) || idx + 1,
            domain: t.remote_url || t.name,
            host: "127.0.0.1",
            port: t.local_port || 8000,
            provider: (t.tunnel_type.toLowerCase() === "ngrok" ? "Ngrok" : "Cloudflare") as Provider,
            running: t.status === "running",
            protocol: "HTTP",
            https: true,
            websocket: true,
            auto: true,
            timeout: 30,
          }))
        );
      }
    } catch {
      setIsLive(false);
    }
  };

  useEffect(() => {
    loadTunnels();
  }, []);

  function record(domain: string, message: string) {
    setEvents((current) => [{ id: (current[0]?.id ?? 0) + 1, domain, message, time: new Date().toLocaleTimeString() }, ...current]);
    toast(message);
  }

  function openForm(tunnel?: Tunnel, provider: Provider = "Cloudflare") {
    setEditing(tunnel?.id);
    setForm(tunnel ? { ...tunnel } : { ...tunnelDefaults, provider });
    setError("");
  }

  async function action(tunnel: Tunnel, act: "start" | "stop" | "restart") {
    if (isTestMode) {
      setTunnels((current) => current.map((item) => item.id === tunnel.id ? { ...item, running: act !== "stop" } : item));
      record(tunnel.domain, `${act === "stop" ? "Stopped" : act === "start" ? "Started" : "Restarted"} tunnel`);
      return;
    }
    try {
      if (act === "stop") {
        await tunnelApi.stop(tunnel.domain);
        setTunnels((current) => current.map((item) => item.id === tunnel.id ? { ...item, running: false } : item));
        record(tunnel.domain, "Tunnel stopped");
      } else {
        await tunnelApi.create({
          name: tunnel.domain,
          tunnel_type: tunnel.provider === "Ngrok" ? "ngrok" : "cloudflare",
          local_port: tunnel.port,
        });
        await loadTunnels();
        record(tunnel.domain, act === "start" ? "Tunnel started" : "Tunnel restarted");
      }
    } catch (err: any) {
      toast.error(err?.message || `Failed to ${act} tunnel`);
    }
  }

  const visible = tunnels.filter(
    (tunnel) =>
      `${tunnel.domain} ${tunnel.host} ${tunnel.port}`.toLowerCase().includes(query.trim().toLowerCase()) &&
      (providerFilter === "All providers" || tunnel.provider === providerFilter) &&
      (status === "All statuses" || (status === "Online" ? tunnel.running : !tunnel.running))
  );

  return (
    <>
      <PageHeader
        title="Network Tunnels"
        desc="Cloudflare & Ngrok · Public endpoints & local services"
        action={
          <div className="flex flex-wrap items-center gap-3">
            <Pill tone={isLive ? "success" : "muted"}>{isLive ? "● Connected (Live API)" : "● Offline"}</Pill>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                if (isTestMode) record("Panel", "Tunnel status refreshed");
                else loadTunnels().then(() => record("Panel", "Tunnel status refreshed"));
              }}
            >
              <RefreshCw />
              Refresh
            </Button>
          </div>
        }
      />
      <div className="mb-6 grid grid-cols-2 gap-x-4 gap-y-5 border-y border-border py-5 lg:grid-cols-4">
        {[
          { label: "Tunnels", value: tunnels.length, icon: Network, tone: "text-cyan", detail: "Configured endpoints" },
          { label: "Online", value: tunnels.filter((t) => t.running).length, icon: Activity, tone: "text-success", detail: `${tunnels.filter((t) => !t.running).length} offline` },
          { label: "HTTPS", value: tunnels.filter((t) => t.https).length, icon: Lock, tone: "text-warning", detail: "Secure endpoints" },
          { label: "Installed clients", value: `${providers.filter((p) => installed[p]).length} / 2`, icon: Cloud, tone: "text-cyan", detail: "Tunnel providers" },
        ].map((stat) => (
          <div key={stat.label}>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <stat.icon className={`size-4 ${stat.tone}`} />
              {stat.label}
            </div>
            <p className="mt-2 font-display text-2xl font-semibold">{stat.value}</p>
            <p className="mt-1 text-xs text-muted-foreground">{stat.detail}</p>
          </div>
        ))}
      </div>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-5 h-auto w-full justify-start gap-1 rounded-none border-b border-border bg-transparent p-0 pb-2">
          <TabsTrigger value="configuration" className="gap-2"><Network className="size-4" />Tunnels</TabsTrigger>
          <TabsTrigger value="installation" className="gap-2"><Download className="size-4" />Installation</TabsTrigger>
          <TabsTrigger value="activity" className="gap-2"><Activity className="size-4" />Activity</TabsTrigger>
        </TabsList>
        <TabsContent value="configuration">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-semibold">Configured tunnels <span className="text-xs font-normal text-muted-foreground">({tunnels.length})</span></h2>
            <Button size="sm" onClick={() => openForm()}><Plus />New Tunnel</Button>
          </div>
          <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_auto_auto]">
            <label className="relative sm:col-span-2 xl:col-span-1">
              <Search className="absolute left-3 top-3 size-4 text-muted-foreground" />
              <input aria-label="Search tunnels" className={`${inputCls} pl-9`} placeholder="Search domain or local service…" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
            <select aria-label="Tunnel provider filter" className={inputCls} value={providerFilter} onChange={(e) => setProviderFilter(e.target.value)}>
              {["All providers", ...providers].map((value) => <option key={value}>{value}</option>)}
            </select>
            <select aria-label="Tunnel status filter" className={inputCls} value={status} onChange={(e) => setStatus(e.target.value)}>
              {["All statuses", "Online", "Offline"].map((value) => <option key={value}>{value}</option>)}
            </select>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {visible.map((tunnel) => (
              <article key={tunnel.id} aria-label={`${tunnel.domain} tunnel`} className="min-w-0 rounded-lg border border-border bg-card p-4 sm:p-5">
                <div className="flex items-start gap-3">
                  <div className={`grid size-10 shrink-0 place-items-center rounded-lg ${tunnel.provider === "Cloudflare" ? "bg-warning/10 text-warning" : "bg-primary/15 text-cyan"}`}>
                    {tunnel.provider === "Cloudflare" ? <Cloud className="size-5" /> : <Globe className="size-5" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <h3 className="break-all text-sm font-semibold">{tunnel.domain}</h3>
                    <p className="mt-1 text-xs text-muted-foreground">{tunnel.provider}</p>
                  </div>
                  <Pill tone={tunnel.running ? "success" : "muted"}>{tunnel.running ? "Online" : "Offline"}</Pill>
                </div>
                <div className="my-5 flex items-center gap-3 border-y border-border py-4">
                  <Globe className="size-4 shrink-0 text-cyan" />
                  <div className="min-w-0 flex-1">
                    <p className="text-xs text-muted-foreground">Local target</p>
                    <p className="mt-1 break-all font-mono text-xs">{tunnel.protocol.toLowerCase()}://{tunnel.host}:{tunnel.port}</p>
                  </div>
                  <ArrowRight className="size-4 shrink-0 text-muted-foreground" />
                  <span className="text-xs text-success">{tunnel.https ? "HTTPS" : "HTTP"}</span>
                </div>
                <div className="mb-4 flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1.5"><Lock className="size-3" />{tunnel.https ? "Auto HTTPS" : "HTTP only"}</span>
                  <span>WebSocket {tunnel.websocket ? "on" : "off"}</span>
                  <span>Auto-start {tunnel.auto ? "on" : "off"}</span>
                  <span>Timeout {tunnel.timeout}s</span>
                </div>
                <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                  <Button size="sm" variant={tunnel.running ? "outline" : "default"} disabled={!installed[tunnel.provider]} onClick={() => action(tunnel, tunnel.running ? "stop" : "start")}>
                    {tunnel.running ? <Square /> : <Play />}
                    {tunnel.running ? "Stop" : "Start"}
                  </Button>
                  <Button size="sm" variant="outline" disabled={!tunnel.running || !installed[tunnel.provider]} onClick={() => action(tunnel, "restart")}>
                    <RotateCw />Restart
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => openForm(tunnel)}><Settings2 />Configure</Button>
                  <Button size="sm" variant="ghost" onClick={() => setLogs(tunnel)}><FileText />Logs</Button>
                  <Button size="icon" variant="ghost" className="ml-auto text-destructive" aria-label={`Delete ${tunnel.domain}`} title="Delete tunnel" onClick={() => setRemoving(tunnel)}><Trash2 /></Button>
                </div>
                {!installed[tunnel.provider] && (
                  <Button size="sm" variant="ghost" className="mt-3" onClick={() => setTab("installation")}>
                    <Download />Install {tunnel.provider} client
                  </Button>
                )}
              </article>
            ))}
          </div>
          {visible.length === 0 && (
            <div className="py-12 text-center">
              <p className="text-muted-foreground">{tunnels.length === 0 ? "No active tunnels configured." : "No matching tunnels."}</p>
              {tunnels.length > 0 && (
                <Button variant="ghost" onClick={() => { setQuery(""); setProviderFilter("All providers"); setStatus("All statuses"); }}>
                  Reset filters
                </Button>
              )}
            </div>
          )}
        </TabsContent>
        <TabsContent value="installation">
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <h2 className="mr-auto font-semibold">Tunnel clients</h2>
            <select aria-label="Installation system" className={`${inputCls} w-auto`} value={os} onChange={(e) => setOs(e.target.value)}>
              {["Linux", "macOS", "Windows"].map((value) => <option key={value}>{value}</option>)}
            </select>
            <select aria-label="Client architecture" className={`${inputCls} w-auto`} value={architecture} onChange={(e) => setArchitecture(e.target.value)}>
              {["x64", "ARM64"].map((value) => <option key={value}>{value}</option>)}
            </select>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {providers.map((provider) => (
              <article key={provider} className="min-w-0 rounded-lg border border-border bg-card p-5">
                <div className="mb-4 flex flex-wrap items-center gap-3">
                  <Cloud className={provider === "Cloudflare" ? "size-6 text-warning" : "size-6 text-cyan"} />
                  <div className="mr-auto">
                    <h3 className="font-semibold">{provider}</h3>
                    <p className="mt-1 text-xs text-muted-foreground">{provider === "Cloudflare" ? "cloudflared" : "ngrok"} · {os} · {architecture}</p>
                  </div>
                  <Pill tone={installed[provider] ? "success" : "muted"}>{installed[provider] ? "Installed" : "Not installed"}</Pill>
                </div>
                <p className="mb-4 text-xs text-muted-foreground">{provider === "Cloudflare" ? "Named tunnel & custom hostname" : "Public endpoint & development tunnel"}</p>
                <p className="mb-4 font-mono text-xs text-muted-foreground">Client version: {versions[provider]}</p>
                <AppVersionActions
                  name={`${provider} client`}
                  versions={provider === "Cloudflare" ? ["2024.10.0", "2024.9.1", "2024.8.3"] : ["3.16.0", "3.15.0", "3.14.0"]}
                  onInstallPreview={(version) => {
                    setInstalled((current) => ({ ...current, [provider]: true }));
                    setVersions((current) => ({ ...current, [provider]: version }));
                    record(provider, `Client version selected: ${version} · ${os} · ${architecture}`);
                  }}
                />
                <Button size="sm" variant="ghost" className="mt-3" disabled={!installed[provider]} onClick={() => openForm(undefined, provider)}>
                  <Settings2 />Configure tunnel
                </Button>
              </article>
            ))}
          </div>
        </TabsContent>
        <TabsContent value="activity">
          <div className="mb-4 flex flex-wrap justify-between gap-2">
            <h2 className="font-semibold">Tunnel activity</h2>
          </div>
          {events.length > 0 ? (
            <div className="divide-y divide-border">
              {events.map((event) => (
                <div key={event.id} className="flex items-start gap-3 py-4">
                  <Activity className="mt-1 size-4 shrink-0 text-cyan" />
                  <div className="min-w-0 flex-1">
                    <p className="break-all text-sm font-semibold">{event.domain}</p>
                    <p className="mt-1 text-sm text-muted-foreground">{event.message}</p>
                  </div>
                  <time className="shrink-0 font-mono text-xs text-muted-foreground">{event.time}</time>
                </div>
              ))}
            </div>
          ) : (
            <p className="py-12 text-center text-sm text-muted-foreground">No tunnel activity recorded yet.</p>
          )}
        </TabsContent>
      </Tabs>
      <Dialog open={form !== undefined} onOpenChange={(open) => { if (!open) setForm(undefined); }}>
        <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{editing === undefined ? "New Tunnel" : "Configure Tunnel"}</DialogTitle>
            <DialogDescription>Configure tunnel routing and local target port.</DialogDescription>
          </DialogHeader>
          {form && (
            <Tabs defaultValue="general">
              <TabsList className="mb-4">
                <TabsTrigger value="general">General</TabsTrigger>
                <TabsTrigger value="routing">Routing</TabsTrigger>
              </TabsList>
              <TabsContent value="general" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>Provider</span>
                  <select aria-label="Provider" className={inputCls} value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value === "Ngrok" ? "Ngrok" : "Cloudflare" })}>
                    {providers.map((provider) => <option key={provider}>{provider}</option>)}
                  </select>
                </label>
                <label className="block space-y-2 text-sm">
                  <span>Public domain</span>
                  <input aria-label="Public domain" className={inputCls} placeholder="app.example.com" value={form.domain} onChange={(e) => setForm({ ...form, domain: e.target.value })} />
                </label>
                <div className="grid grid-cols-[minmax(0,1fr)_100px] gap-3">
                  <label className="block space-y-2 text-sm">
                    <span>Local host</span>
                    <input aria-label="Local host" className={inputCls} value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} />
                  </label>
                  <label className="block space-y-2 text-sm">
                    <span>Local port</span>
                    <input aria-label="Local port" type="number" min="1" max="65535" className={inputCls} value={form.port} onChange={(e) => setForm({ ...form, port: e.target.value })} />
                  </label>
                </div>
                {[{ key: "https" as const, label: "Auto HTTPS" }, { key: "auto" as const, label: "Start on boot" }].map((field) => (
                  <label key={field.key} className="flex items-center justify-between text-sm">
                    {field.label}
                    <Switch aria-label={field.label} checked={form[field.key]} onCheckedChange={(value) => setForm({ ...form, [field.key]: value })} />
                  </label>
                ))}
              </TabsContent>
              <TabsContent value="routing" className="space-y-4">
                <label className="block space-y-2 text-sm">
                  <span>Origin protocol</span>
                  <select aria-label="Origin protocol" className={inputCls} value={form.protocol} onChange={(e) => setForm({ ...form, protocol: e.target.value === "HTTPS" ? "HTTPS" : "HTTP" })}>
                    <option>HTTP</option>
                    <option>HTTPS</option>
                  </select>
                </label>
                <label className="block space-y-2 text-sm">
                  <span>Timeout (seconds)</span>
                  <input aria-label="Timeout (seconds)" type="number" min="1" max="600" className={inputCls} value={form.timeout} onChange={(e) => setForm({ ...form, timeout: e.target.value })} />
                </label>
                <label className="flex items-center justify-between text-sm">
                  WebSocket support
                  <Switch aria-label="WebSocket support" checked={form.websocket} onCheckedChange={(websocket) => setForm({ ...form, websocket })} />
                </label>
                <p className="break-all border-t border-border pt-4 font-mono text-xs text-muted-foreground">{form.protocol.toLowerCase()}://{form.host}:{form.port}</p>
              </TabsContent>
              {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
              <div className="mt-6 flex justify-end gap-2 border-t border-border pt-4">
                <Button variant="outline" onClick={() => setForm(undefined)}>Cancel</Button>
                <Button
                  onClick={async () => {
                    const issue = validateTunnel(form, tunnels, editing);
                    if (issue) {
                      setError(issue);
                      return;
                    }
                    const values = { ...form, domain: form.domain.trim().toLowerCase(), host: form.host.trim() };
                    if (!isTestMode && editing === undefined) {
                      try {
                        await tunnelApi.create({
                          name: values.domain,
                          tunnel_type: values.provider === "Ngrok" ? "ngrok" : "cloudflare",
                          local_port: Number(values.port),
                        });
                        await loadTunnels();
                        setForm(undefined);
                        record(values.domain, "Tunnel created");
                      } catch (err: any) {
                        setError(err?.message || "Failed to create tunnel");
                      }
                      return;
                    }
                    setTunnels((current) =>
                      editing === undefined
                        ? [...current, { ...values, id: Math.max(0, ...current.map((t) => t.id)) + 1, running: false }]
                        : current.map((tunnel) => tunnel.id === editing ? { ...tunnel, ...values, running: tunnel.provider === values.provider ? tunnel.running : false } : tunnel)
                    );
                    setForm(undefined);
                    record(values.domain, editing === undefined ? "Tunnel created" : "Tunnel settings saved");
                  }}
                >
                  {editing === undefined ? "Create Tunnel" : "Save Changes"}
                </Button>
              </div>
            </Tabs>
          )}
        </DialogContent>
      </Dialog>
      <Dialog open={logs !== undefined} onOpenChange={(open) => { if (!open) setLogs(undefined); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="break-all">{logs?.domain} Logs</DialogTitle>
            <DialogDescription>Tunnel status and recent events.</DialogDescription>
          </DialogHeader>
          <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-6">
            {`Provider: ${logs?.provider}\nStatus: ${logs?.running ? "online" : "offline"}\n${events.filter((event) => event.domain === logs?.domain).map((event) => `[${event.time}] ${event.message}`).reverse().join("\n")}`}
          </pre>
        </DialogContent>
      </Dialog>
      <Dialog open={removing !== undefined} onOpenChange={(open) => { if (!open) setRemoving(undefined); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete Tunnel?</DialogTitle>
            <DialogDescription className="break-all">{removing?.domain}</DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRemoving(undefined)}>Cancel</Button>
            <Button
              variant="destructive"
              onClick={async () => {
                if (!removing) return;
                if (!isTestMode && removing.running) {
                  await tunnelApi.stop(removing.domain).catch(() => {});
                }
                setTunnels((current) => current.filter((tunnel) => tunnel.id !== removing.id));
                record(removing.domain, "Tunnel removed");
                setRemoving(undefined);
              }}
            >
              Delete Tunnel
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
