import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useState, type FormEvent } from "react";
import { Users, Plus, Pencil, Trash2, LayoutDashboard, HardDrive, Globe, Database, Search, Rocket, SlidersHorizontal, BookOpen, Link2 } from "lucide-react";
import { toast } from "sonner";
import { PageHeader, Pill, inputCls } from "@/components/cp/ui";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { meta } from "@/components/cp/meta";
import { accountResources, availableResources, canAddSubAccount, DEFAULT_SUB_ACCOUNT_DEPLOYMENTS, initialSubAccounts, PRO_SUB_ACCOUNT_LIMIT, quotaError, type SubAccount, type SubAccountResource } from "@/components/cp/sub-account-data";
import { subAccountsApi } from "@/api/subAccounts.api";
import { websiteApi, type DomainDnsInfo } from "@/api/website.api";
import { DomainDnsGuide } from "@/components/cp/DomainDnsGuide";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";
import { OsUserLinks, reportOsUserResult, SubAccountOsUserRow } from "@/components/cp/SubAccountOsUser";

export const Route = createFileRoute("/sub-accounts")({
  head: () => meta("Sub Accounts", "CrossPanel Pro sub-account previews with up to 100 users, resource quotas and separate allocated-resource user areas."),
  component: SubAccountsPage,
});
const isTestMode = import.meta.env.MODE === "test";
const blank: SubAccount = { id: 0, name: "", email: "", enabled: true, disk: 10, traffic: 50, sites: 2, databases: 2, deployments: DEFAULT_SUB_ACCOUNT_DEPLOYMENTS, usedDisk: 0, usedTraffic: 0, usedDeployments: 0, resources: [], createOsUser: true, osUsername: "", osTerminal: true };
function resourceLink(type: SubAccountResource["type"]): "/website" | "/databases" | "/deployments" {
  if (type === "Website") return "/website";
  if (type === "Deployment") return "/deployments";
  return "/databases";
}
function ResourceIcon({ type }: { type: SubAccountResource["type"] }) {
  if (type === "Website") return <Globe className="h-4 w-4 shrink-0 text-cyan" />;
  if (type === "Deployment") return <Rocket className="h-4 w-4 shrink-0 text-primary" />;
  return <Database className="h-4 w-4 shrink-0 text-success" />;
}
function SubAccountsPage() {
  const [accounts, setAccounts] = useState<SubAccount[]>(isTestMode ? initialSubAccounts : []);
  const [liveResources, setLiveResources] = useState<SubAccountResource[]>(isTestMode ? [...availableResources] : []);
  const [maxSubAccounts, setMaxSubAccounts] = useState<number>(PRO_SUB_ACCOUNT_LIMIT);
  const [defaultDeployments, setDefaultDeployments] = useState<number>(DEFAULT_SUB_ACCOUNT_DEPLOYMENTS);
  const [loading, setLoading] = useState(!isTestMode);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("All");
  const [form, setForm] = useState<SubAccount>();
  const [formPassword, setFormPassword] = useState("");
  const [error, setError] = useState("");
  const [removing, setRemoving] = useState<SubAccount>();
  const [area, setArea] = useState<SubAccount>();
  const [deleteOsUser, setDeleteOsUser] = useState(true);
  const [removeHome, setRemoveHome] = useState(false);

  async function createOsUserFor(account: SubAccount, username: string) {
    try {
      const updated = await subAccountsApi.createOsUser(account.id, {
        ...(username ? { username } : {}),
        terminal: account.osUser?.terminal ?? true,
      });
      setAccounts((current) => current.map((a) => (a.id === account.id ? updated : a)));
      reportOsUserResult(updated.osUserResult);
    } catch (err: any) {
      toast.error(err?.message || "Failed to create the server user.");
    }
  }

  const isSubAccountUser = (() => {
    if (isTestMode || typeof window === "undefined") return false;
    try {
      const raw = localStorage.getItem("cp_user");
      const u = raw ? JSON.parse(raw) : null;
      return u?.role === "SubAccount";
    } catch {
      return false;
    }
  })();
  const [myAccount, setMyAccount] = useState<SubAccount | null>(null);
  const [myResources, setMyResources] = useState<SubAccountResource[]>([]);
  const [docDomain, setDocDomain] = useState("");
  const [docDnsInfo, setDocDnsInfo] = useState<DomainDnsInfo | null>(null);
  const [docServerIp, setDocServerIp] = useState("");
  const [docCheckingDns, setDocCheckingDns] = useState(false);

  const resourceCatalog = isTestMode ? availableResources : liveResources;
  const effectiveMaxAccounts = isTestMode ? PRO_SUB_ACCOUNT_LIMIT : maxSubAccounts;
  const resolveResources = (account: SubAccount) =>
    accountResources(account, resourceCatalog);

  useEffect(() => {
    if (isTestMode) return;
    let cancelled = false;
    (async () => {
      try {
        if (isSubAccountUser) {
          const [meRes, dnsRes] = await Promise.allSettled([
            subAccountsApi.me(),
            websiteApi.getDnsInfo(""),
          ]);
          if (!cancelled) {
            if (meRes.status === "fulfilled" && meRes.value) {
              setMyAccount(meRes.value.account);
              const alloc = Array.isArray(meRes.value.allocated_resources) ? meRes.value.allocated_resources : [];
              setMyResources(alloc);
              const firstSite = alloc.find((r) => r.type === "Website");
              if (firstSite && !firstSite.name.endsWith(".localhost")) {
                setDocDomain(firstSite.name);
              }
            }
            if (dnsRes.status === "fulfilled" && dnsRes.value) {
              setDocDnsInfo(dnsRes.value);
              if (dnsRes.value.server_ip) setDocServerIp(dnsRes.value.server_ip);
            }
          }
        } else {
          const res = await subAccountsApi.list();
          if (!cancelled) {
            setAccounts(Array.isArray(res.accounts) ? res.accounts : []);
            setLiveResources(Array.isArray(res.available_resources) ? res.available_resources : []);
            if (typeof res.max_sub_accounts === "number" && res.max_sub_accounts > 0) {
              setMaxSubAccounts(res.max_sub_accounts);
            }
            if (typeof res.default_deployments === "number" && res.default_deployments >= 0) {
              setDefaultDeployments(res.default_deployments);
            }
          }
        }
      } catch {
        // Keep empty if unauthorized/offline
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [isSubAccountUser]);

  const visible = accounts.filter(a => `${a.name} ${a.email}`.toLowerCase().includes(query.toLowerCase()) && (status === "All" || a.enabled === (status === "Active")));
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    if (!form.id && !canAddSubAccount(accounts.length, effectiveMaxAccounts)) { setError(`Maximum limit of ${effectiveMaxAccounts} sub-accounts reached (configured in Settings).`); return; }
    const validation = quotaError(form, resourceCatalog);
    if (validation) { setError(validation); return; }
    if (accounts.some(a => a.id !== form.id && a.email.toLowerCase() === form.email.trim().toLowerCase())) { setError("This email already has a sub-account."); return; }
    const saved = { ...form, name: form.name.trim(), email: form.email.trim() };
    if (isTestMode) {
      setAccounts(current => form.id ? current.map(a => a.id === form.id ? saved : a) : [...current, { ...saved, id: Date.now() }]);
      setForm(undefined);
      toast("Sub-account saved in preview", { description: "Demo only — no login, access permissions or real quotas were created." });
      return;
    }
    if (!isTestMode && !form.id && formPassword.trim().length < 6) {
      setError("Login password must be at least 6 characters.");
      return;
    }
    try {
      const { id: _ignored, osUser: _os, ...rest } = saved;
      const payload = {
        ...rest,
        osTerminal: saved.osTerminal ?? saved.osUser?.terminal ?? true,
        ...(form.id ? { createOsUser: false } : { osUsername: (saved.osUsername || "").trim() || undefined }),
      };
      const body = formPassword.trim() ? { ...payload, password: formPassword.trim() } : payload;
      const result = form.id
        ? await subAccountsApi.update(form.id, body)
        : await subAccountsApi.create(body);
      setAccounts(current => form.id ? current.map(a => a.id === form.id ? result : a) : [result, ...current]);
      setForm(undefined);
      setFormPassword("");
      toast.success(form.id ? "Sub-account quotas updated" : "Sub-account created (can sign in at /login)");
      reportOsUserResult(result.osUserResult);
    } catch (err: any) {
      setError(err?.message || "Failed to save sub-account");
    }
  }
  if (isSubAccountUser) {
    return <>
      <PageHeader
        title="My Sub Account"
        desc="Your allocated resources, quotas & workspace"
        action={
          <Pill tone={loading ? "muted" : myAccount?.enabled ? "success" : "muted"}>
            {loading ? "Loading..." : myAccount?.enabled ? "Active" : "Suspended"}
          </Pill>
        }
      />
      {loading ? (
        <p className="py-12 text-center text-muted-foreground">Loading your workspace...</p>
      ) : !myAccount ? (
        <p className="py-12 text-center text-muted-foreground">No sub-account profile linked to this login.</p>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-4 xl:grid-cols-5">
            <article className="rounded-lg border border-border bg-card p-4">
              <p className="text-xs text-muted-foreground">Deployments</p>
              <p className="mt-2 font-mono text-xl font-semibold text-cyan">
                {myAccount.usedDeployments ?? myResources.filter(r => r.type === "Deployment").length} / {myAccount.deployments ?? DEFAULT_SUB_ACCOUNT_DEPLOYMENTS}
              </p>
              <Link to="/deployments" className="mt-1 inline-flex items-center gap-1 text-[11px] text-cyan hover:underline">
                <Rocket className="h-3 w-3" /> Open Deployments
              </Link>
            </article>
            <article className="rounded-lg border border-border bg-card p-4">
              <p className="text-xs text-muted-foreground">Disk Usage</p>
              <p className="mt-2 font-mono text-xl font-semibold text-cyan">{myAccount.usedDisk} / {myAccount.disk} GB</p>
            </article>
            <article className="rounded-lg border border-border bg-card p-4">
              <p className="text-xs text-muted-foreground">Monthly Traffic</p>
              <p className="mt-2 font-mono text-xl font-semibold text-cyan">{myAccount.usedTraffic} / {myAccount.traffic} GB</p>
            </article>
            <article className="rounded-lg border border-border bg-card p-4">
              <p className="text-xs text-muted-foreground">Websites</p>
              <p className="mt-2 font-mono text-xl font-semibold text-cyan">{myResources.filter(r => r.type === "Website").length} / {myAccount.sites}</p>
              <Link to="/website" className="mt-1 inline-flex items-center gap-1 text-[11px] text-cyan hover:underline">
                <Globe className="h-3 w-3" /> Open Websites
              </Link>
            </article>
            <article className="rounded-lg border border-border bg-card p-4">
              <p className="text-xs text-muted-foreground">Databases</p>
              <p className="mt-2 font-mono text-xl font-semibold text-cyan">{myResources.filter(r => r.type === "Database").length} / {myAccount.databases}</p>
              <Link to="/databases" className="mt-1 inline-flex items-center gap-1 text-[11px] text-cyan hover:underline">
                <Database className="h-3 w-3" /> Open Databases
              </Link>
            </article>
          </div>
          <section className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card p-4">
            <div className="min-w-0 flex-1">
              <h2 className="text-sm font-semibold">Your server account</h2>
              {myAccount.osUser?.status === "created" ? (
                <p className="text-xs text-muted-foreground">
                  User <span className="font-mono text-foreground">{myAccount.osUser.username}</span> · home{" "}
                  <span className="font-mono text-foreground">{myAccount.osUser.home}</span>
                </p>
              ) : (
                <p className="text-xs text-muted-foreground">
                  Not set up yet. File Manager shows your website folders only; ask your administrator to create your server user for a home folder and terminal.
                </p>
              )}
            </div>
            <OsUserLinks account={myAccount} asAdmin={false} />
          </section>
          <section className="rounded-lg border border-border bg-card p-5">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold">{myAccount.name}</h2>
                <p className="text-xs text-muted-foreground">{myAccount.email}</p>
              </div>
              <Pill tone="primary">SubAccount Workspace</Pill>
            </div>
            <div className="divide-y divide-border">
              {myResources.map(resource => (
                <div key={`${resource.type}:${resource.name}`} className="flex items-center gap-3 py-3">
                  <ResourceIcon type={resource.type} />
                  <div className="min-w-0 flex-1">
                    <p className="break-all text-sm font-medium">{resource.name}</p>
                    <p className="text-xs text-muted-foreground">{resource.type}</p>
                  </div>
                  <Button asChild size="sm" variant="outline">
                    <Link to={resourceLink(resource.type)}>Manage</Link>
                  </Button>
                </div>
              ))}
              {!myResources.length && <p className="py-6 text-center text-sm text-muted-foreground">No deployments, websites, or databases allocated yet.</p>}
            </div>
          </section>

          <section className="rounded-lg border border-border bg-card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div className="grid size-9 place-items-center rounded-lg border border-cyan/30 bg-cyan/10 text-cyan">
                  <BookOpen className="h-4 w-4" />
                </div>
                <div>
                  <h2 className="text-base font-semibold">How to Connect a Custom Domain</h2>
                  <p className="text-xs text-muted-foreground">
                    Point your domain from Cloudflare, Namecheap, or any registrar to your website or deployment and copy your A / CNAME records.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button asChild size="sm" variant="outline">
                  <Link to="/deployments"><Rocket className="h-3.5 w-3.5 text-cyan" /> Deployments</Link>
                </Button>
                <Button asChild size="sm">
                  <Link to="/website"><Link2 className="h-3.5 w-3.5" /> Connect Domain in Website</Link>
                </Button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { step: "1", title: "Deploy or Add Website", desc: "Deploy your project in Deployments, or open Website and click Connect Deployment Domain." },
                { step: "2", title: "Enter Custom Domain", desc: "Type your root domain (example.com) or subdomain (app.example.com) and save." },
                { step: "3", title: "Add A or CNAME Record", desc: "Copy the A or CNAME record below into Cloudflare, Namecheap Advanced DNS, or your DNS host." },
                { step: "4", title: "Verify DNS & Free SSL", desc: "Click Connect Domain → Save & Verify DNS on your Website card, then click Issue Free SSL." },
              ].map((s) => (
                <div key={s.step} className="rounded-lg border border-border/80 bg-secondary/20 p-3">
                  <div className="flex items-center gap-2">
                    <span className="grid size-5 shrink-0 place-items-center rounded-full bg-cyan/15 font-mono text-[11px] font-bold text-cyan">
                      {s.step}
                    </span>
                    <span className="text-xs font-semibold text-foreground">{s.title}</span>
                  </div>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-muted-foreground">{s.desc}</p>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 flex-1 space-y-1 text-xs">
                <span className="text-muted-foreground">Preview &amp; test DNS records for your domain</span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="example.com or app.example.com"
                  value={docDomain}
                  onChange={(e) => setDocDomain(e.target.value)}
                />
              </label>
              <Button
                type="button"
                variant="outline"
                disabled={docCheckingDns || !docDomain.trim()}
                onClick={async () => {
                  setDocCheckingDns(true);
                  try {
                    const res = await websiteApi.getDnsInfo(docDomain.trim());
                    setDocDnsInfo(res);
                    if (res.server_ip) setDocServerIp(res.server_ip);
                    toast.success(res.dns_record_hint);
                  } catch (err: any) {
                    toast.error((err?.detail as any)?.detail || err?.message || "Failed to check DNS");
                  } finally {
                    setDocCheckingDns(false);
                  }
                }}
              >
                {docCheckingDns ? "Checking..." : "Check DNS"}
              </Button>
            </div>

            <DomainDnsGuide
              domain={docDomain}
              dnsInfo={docDnsInfo}
              fallbackServerIp={docServerIp}
              verifying={docCheckingDns}
              onVerify={async () => {
                if (!docDomain.trim()) return;
                setDocCheckingDns(true);
                try {
                  const res = await websiteApi.getDnsInfo(docDomain.trim());
                  setDocDnsInfo(res);
                  if (res.server_ip) setDocServerIp(res.server_ip);
                  toast.success(res.dns_record_hint);
                } catch (err: any) {
                  toast.error((err?.detail as any)?.detail || err?.message || "Failed to check DNS");
                } finally {
                  setDocCheckingDns(false);
                }
              }}
            />
          </section>
        </div>
      )}
    </>;
  }

  return <>
    <PageHeader
      title="Sub Accounts"
      desc="Multiple users · Deployment & resource quotas · Separate user areas"
      action={
        <div className="flex flex-wrap items-center gap-2">
          {!isTestMode && (
            <Button asChild variant="outline" size="sm">
              <Link to="/settings"><SlidersHorizontal className="h-3.5 w-3.5" /> Default Limits</Link>
            </Button>
          )}
          <Button disabled={!canAddSubAccount(accounts.length, effectiveMaxAccounts)} onClick={() => { setError(""); setFormPassword(""); setForm({ ...blank, deployments: defaultDeployments }); }}><Plus />Add Sub Account</Button>
        </div>
      }
    />
    <div className="mb-6 flex flex-wrap items-center gap-3 border-y border-border py-4">
      <span className="text-sm"><strong className="font-mono text-cyan">{accounts.length} / {effectiveMaxAccounts}</strong> sub-accounts</span>
      <span className="text-xs text-muted-foreground">Default deployment limit: <strong className="font-mono text-foreground">{defaultDeployments}</strong> per account · Each account manages its allocated deployments, websites &amp; databases independently.</span>
    </div>
    <div className="mb-6 grid grid-cols-2 gap-4 xl:grid-cols-4">{[{ label: "Available accounts", value: Math.max(0, effectiveMaxAccounts - accounts.length) }, { label: "Active accounts", value: accounts.filter(a => a.enabled).length }, { label: "Deployment quota total", value: accounts.reduce((sum, a) => sum + (a.deployments ?? defaultDeployments), 0) }, { label: "Allocated disk", value: `${accounts.reduce((sum, a) => sum + a.disk, 0)} GB` }].map(item => <article key={item.label} className="rounded-lg border border-border bg-card p-4"><p className="text-xs text-muted-foreground">{item.label}</p><p className="mt-2 font-mono text-xl font-semibold text-cyan">{item.value}</p></article>)}</div>
    <div className="mb-5 flex flex-wrap gap-3"><label className="relative w-full max-w-md"><Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" /><input className={`${inputCls} pl-9`} aria-label="Search sub accounts" placeholder="Search name or email..." value={query} onChange={e => setQuery(e.target.value)} /></label><select className={`${inputCls} w-auto`} aria-label="Sub account status" value={status} onChange={e => setStatus(e.target.value)}>{["All", "Active", "Suspended"].map(s => <option key={s}>{s}</option>)}</select></div>
    <div className="space-y-4">{visible.map(account => <article key={account.id} className="rounded-lg border border-border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-3"><Users className="h-5 w-5 text-cyan" /><div className="min-w-0 flex-1"><h2 className="break-words text-base font-semibold">{account.name}</h2><p className="break-all text-xs text-muted-foreground">{account.email}</p></div><Pill tone={account.enabled ? "success" : "muted"}>{account.enabled ? "Active" : "Suspended"}</Pill><Switch aria-label={`Enable ${account.name}`} checked={account.enabled} onCheckedChange={async value => { const confirmed = await confirmAction({ title: value ? `Activate Sub-Account "${account.name}"?` : `Suspend Sub-Account "${account.name}"?`, description: value ? `Confirm restoring CrossPanel login and workspace access for ${account.email}.` : `Confirm suspending ${account.email}. They will be unable to sign in or manage allocated resources while suspended.`, target: account.email, category: "Access Control", impact: value ? "The user will immediately regain access to their allocated deployments, websites, and databases." : "Active access for this sub-account will be blocked until re-enabled by an administrator.", tone: value ? "info" : "warning", confirmLabel: value ? "Yes, Activate" : "Yes, Suspend" }); if (!confirmed) return; if (isTestMode) { setAccounts(current => current.map(a => a.id === account.id ? { ...a, enabled: value } : a)); return; } try { const updated = await subAccountsApi.toggle(account.id); setAccounts(current => current.map(a => a.id === account.id ? updated : a)); toast.success(`Sub-account "${account.name}" ${updated.enabled ? "activated" : "suspended"}.`); } catch (err: any) { toast.error(err?.message || "Failed to update sub-account status."); } }} /></div>
      <div className="my-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        {[{ name: "Disk", used: account.usedDisk, quota: account.disk, icon: HardDrive }, { name: "Monthly traffic", used: account.usedTraffic, quota: account.traffic, icon: Globe }].map(metric => <div key={metric.name}><p className="mb-2 flex items-center gap-1.5 text-xs text-muted-foreground"><metric.icon className="h-3.5 w-3.5" />{metric.name}</p><p className="font-mono text-sm">{metric.used} / {metric.quota} GB</p><progress className="mt-2 h-1.5 w-full [&::-webkit-progress-bar]:bg-secondary [&::-webkit-progress-value]:bg-cyan [&::-moz-progress-bar]:bg-cyan" value={metric.used} max={metric.quota || 1} aria-label={`${account.name} ${metric.name} usage`} /></div>)}
        <div><p className="mb-2 flex items-center gap-1.5 text-xs text-muted-foreground"><Rocket className="h-3.5 w-3.5 text-cyan" />Deployments</p><p className="font-mono text-sm">{account.usedDeployments ?? resolveResources(account).filter(r => r.type === "Deployment").length} / {account.deployments ?? defaultDeployments}</p></div>
        <div><p className="mb-2 text-xs text-muted-foreground">Websites</p><p className="font-mono text-sm">{resolveResources(account).filter(r => r.type === "Website").length} / {account.sites}</p></div>
        <div><p className="mb-2 text-xs text-muted-foreground">Databases</p><p className="font-mono text-sm">{resolveResources(account).filter(r => r.type === "Database").length} / {account.databases}</p></div>
      </div>
      {!isTestMode && <SubAccountOsUserRow account={account} onCreate={createOsUserFor} />}
      <div className="flex flex-wrap gap-2 border-t border-border pt-3"><Button size="sm" variant="outline" onClick={() => { setError(""); setFormPassword(""); setForm({ ...account, deployments: account.deployments ?? defaultDeployments, osTerminal: account.osUser?.terminal ?? true }); }}><Pencil />Edit Quotas</Button><OsUserLinks account={account} asAdmin /><Button size="sm" variant="outline" disabled={!account.enabled} onClick={() => setArea(account)}><LayoutDashboard />{isTestMode ? "User Area Preview" : "User Area"}</Button><Button size="icon" variant="ghost" className="ml-auto text-destructive" aria-label={`Delete ${account.name}`} title="Delete sub-account" onClick={() => { setDeleteOsUser(true); setRemoveHome(false); setRemoving(account); }}><Trash2 /></Button></div>
    </article>)}</div>
    {!visible.length && <p className="py-12 text-center text-muted-foreground">{loading ? "Loading sub-accounts..." : "No matching sub-accounts."}</p>}
    <Dialog open={form !== undefined} onOpenChange={open => { if (!open) setForm(undefined); }}><DialogContent className="max-h-[90dvh] overflow-y-auto"><DialogHeader><DialogTitle>{form?.id ? "Edit Sub Account" : "Add Sub Account"}</DialogTitle><DialogDescription>{isTestMode ? "Demo account and quotas · No real access granted" : "Configure sub-account quotas and allocated resources"}</DialogDescription></DialogHeader>{form && <form className="space-y-4" onSubmit={save}>
      <label className="block space-y-2 text-sm"><span>Account name</span><input required className={inputCls} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} /></label><label className="block space-y-2 text-sm"><span>Email</span><input required type="email" className={inputCls} value={form.email} onChange={e => setForm({ ...form, email: e.target.value })} /></label>
      {!isTestMode && (
        <label className="block space-y-2 text-sm">
          <span>Login Password {form.id ? "(leave blank to keep current)" : "(min 6 chars)"}</span>
          <input
            type="password"
            minLength={form.id ? undefined : 6}
            required={!form.id}
            placeholder={form.id ? "••••••••" : "Password for /login"}
            className={inputCls}
            value={formPassword}
            onChange={e => { setError(""); setFormPassword(e.target.value); }}
          />
        </label>
      )}
      <div className="grid grid-cols-2 gap-3">{([{ key: "deployments", label: "Deployment quota" }, { key: "sites", label: "Website quota" }, { key: "databases", label: "Database quota" }, { key: "disk", label: "Disk quota (GB)" }, { key: "traffic", label: "Monthly traffic (GB)" }] as const).map(field => <label key={field.key} className="space-y-2 text-xs"><span>{field.label}</span><input className={inputCls} type="number" min="0" step="1" required value={form[field.key]} onChange={e => { setError(""); setForm({ ...form, [field.key]: Number(e.target.value) }); }} /></label>)}</div>
      {!isTestMode && (
        <fieldset className="space-y-2 rounded-lg border border-border p-3">
          <legend className="px-1 text-sm font-semibold">Server user account</legend>
          {!form.id ? (
            <>
              <label className="flex items-start gap-2 text-xs">
                <input type="checkbox" className="mt-0.5 accent-primary" checked={form.createOsUser ?? true} onChange={e => setForm({ ...form, createOsUser: e.target.checked })} />
                <span>Create a real OS user with its own home folder. File Manager works inside it as that user, and the Web Terminal logs in as that user.</span>
              </label>
              {(form.createOsUser ?? true) && (
                <label className="block space-y-1 text-xs">
                  <span>OS username <span className="text-muted-foreground">(leave blank to generate from the email)</span></span>
                  <input className={`${inputCls} font-mono`} placeholder={(form.email.split("@")[0] || "username").toLowerCase().replace(/[^a-z0-9_]/g, "")} value={form.osUsername ?? ""} onChange={e => { setError(""); setForm({ ...form, osUsername: e.target.value.toLowerCase() }); }} pattern="[a-z_][a-z0-9_-]{2,31}" title="3-32 characters: lowercase letters, digits, _ or -" />
                </label>
              )}
            </>
          ) : (
            <p className="text-xs text-muted-foreground">
              {form.osUser?.status === "created"
                ? <>OS user <span className="font-mono text-foreground">{form.osUser.username}</span> · home <span className="font-mono text-foreground">{form.osUser.home}</span></>
                : "No server user yet. Use “Create server user” on the account card."}
            </p>
          )}
          {(form.id ? form.osUser?.status === "created" : (form.createOsUser ?? true)) && (
            <label className="flex items-start gap-2 text-xs">
              <input type="checkbox" className="mt-0.5 accent-primary" checked={form.osTerminal ?? true} onChange={e => setForm({ ...form, osTerminal: e.target.checked })} />
              <span>Allow Web Terminal (a login shell as this user). When off, the account has no login shell at all.</span>
            </label>
          )}
        </fieldset>
      )}
      <fieldset className="space-y-2"><legend className="mb-2 text-sm font-semibold">Allocate Resources</legend>{resourceCatalog.map(resource => <label key={`${resource.type}:${resource.name}`} className="flex items-start gap-2 text-xs"><input type="checkbox" className="mt-0.5 accent-primary" checked={form.resources.includes(resource.name)} onChange={e => { setError(""); setForm({ ...form, resources: e.target.checked ? [...form.resources, resource.name] : form.resources.filter(name => name !== resource.name) }); }} /><span className="break-all">{resource.name} <span className="text-muted-foreground">· {resource.type}</span></span></label>)}{!resourceCatalog.length && <p className="text-xs text-muted-foreground">No deployments, websites, or databases created yet.</p>}</fieldset>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}<div className="flex flex-wrap justify-end gap-2"><Button type="button" variant="outline" onClick={() => setForm(undefined)}>Cancel</Button><Button type="submit">Save Sub Account</Button></div>
    </form>}</DialogContent></Dialog>
    <Dialog open={area !== undefined} onOpenChange={open => { if (!open) setArea(undefined); }}><DialogContent className="max-h-[90dvh] overflow-y-auto"><DialogHeader><DialogTitle>{area?.name} · User Area</DialogTitle><DialogDescription>{isTestMode ? "Separate user area preview · Not a signed-in session or enforced isolation" : `Sign in at /login using ${area?.email} and their sub-account password`}</DialogDescription></DialogHeader>{area && <><div className="flex flex-wrap gap-2"><Pill tone="muted">{isTestMode ? "Allocated resources only · Demo" : "Allocated resources"}</Pill></div><div className="grid grid-cols-3 gap-3 border-y border-border py-4 text-xs"><span>Deployments: {area.usedDeployments ?? resolveResources(area).filter(r => r.type === "Deployment").length} / {area.deployments ?? defaultDeployments}</span><span>Disk: {area.usedDisk} / {area.disk} GB</span><span>Traffic: {area.usedTraffic} / {area.traffic} GB</span></div>{resolveResources(area).map(resource => <div key={`${resource.type}:${resource.name}`} className="flex items-center gap-3 border-b border-border py-3"><ResourceIcon type={resource.type} /><div className="min-w-0 flex-1"><p className="break-all text-sm">{resource.name}</p><p className="text-xs text-muted-foreground">{resource.type}</p></div>{isTestMode ? <Button size="sm" variant="outline" onClick={() => toast("Resource management preview", { description: `${resource.name} · API not connected` })}>Manage</Button> : <Button asChild size="sm" variant="outline"><Link to={resourceLink(resource.type)}>Manage</Link></Button>}</div>)}{!area.resources.length && <p className="text-sm text-muted-foreground">No resources allocated.</p>}</>}</DialogContent></Dialog>
    <Dialog open={removing !== undefined} onOpenChange={open => { if (!open) setRemoving(undefined); }}><DialogContent><DialogHeader><DialogTitle>Delete Sub Account?</DialogTitle><DialogDescription>{isTestMode ? `Remove ${removing?.name} from the preview only. Real accounts and resources are unchanged.` : `Remove sub-account ${removing?.name}? Allocated websites and databases will remain intact.`}</DialogDescription></DialogHeader>{!isTestMode && removing?.osUser?.status === "created" && <div className="space-y-2 rounded-lg border border-border p-3 text-xs"><label className="flex items-start gap-2"><input type="checkbox" className="mt-0.5 accent-primary" checked={deleteOsUser} onChange={e => { setDeleteOsUser(e.target.checked); if (!e.target.checked) setRemoveHome(false); }} /><span>Also delete server user <span className="font-mono">{removing.osUser.username}</span> (its processes are stopped)</span></label><label className={`flex items-start gap-2 ${deleteOsUser ? "" : "opacity-50"}`}><input type="checkbox" className="mt-0.5 accent-primary" disabled={!deleteOsUser} checked={removeHome} onChange={e => setRemoveHome(e.target.checked)} /><span className="text-destructive">Also permanently delete its home folder <span className="font-mono">{removing.osUser.home}</span> and every file in it</span></label></div>}<div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setRemoving(undefined)}>Cancel</Button><Button variant="destructive" onClick={async () => { if (!removing) return; if (isTestMode) { setAccounts(current => current.filter(a => a.id !== removing.id)); setRemoving(undefined); return; } try { const res = await subAccountsApi.remove(removing.id, { deleteOsUser, removeHome }); setAccounts(current => current.filter(a => a.id !== removing.id)); setRemoving(undefined); toast.success("Sub-account removed"); reportOsUserResult(res.osUserResult); } catch (err: any) { toast.error(err?.message || "Failed to delete sub-account"); } }}>Delete Sub Account</Button></div></DialogContent></Dialog>
  </>;
}