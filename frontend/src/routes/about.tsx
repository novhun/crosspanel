import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import {
  Github,
  Heart,
  Monitor,
  Apple,
  Terminal,
  RefreshCw,
  Download,
  RotateCw,
  Tag,
  ExternalLink,
  CheckCircle2,
  XCircle,
  Package,
  GitBranch,
  Cloud,
  Building2,
  BookOpen,
} from "lucide-react";
import { toast } from "sonner";
import { Panel, PageHeader, Btn, Pill, inputCls } from "@/components/cp/ui";
import { CROSSTECH_LINKS } from "@/components/cp/CrossTechPromo";
import { meta } from "@/components/cp/meta";
import { systemApi, type UpdateCheckResponse } from "@/api/system.api";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

export const Route = createFileRoute("/about")({
  head: () => meta("About", "CrossPanel is an open-source, free forever, cross-platform DevOps workspace."),
  component: Page,
});

function formatBytes(bytes?: number) {
  if (!bytes || bytes <= 0) return "";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function Page() {
  const [checking, setChecking] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [selectedTag, setSelectedTag] = useState<string>("");
  const [updateSteps, setUpdateSteps] = useState<Array<{ step: string; success: boolean; output: string }>>([]);
  const [updateInfo, setUpdateInfo] = useState<UpdateCheckResponse | null>(null);

  const releases = updateInfo?.releases ?? [];

  const activeRelease = useMemo(() => {
    if (!releases.length) return null;
    return releases.find((r) => r.tag === selectedTag) || updateInfo?.latest_release || releases[0];
  }, [releases, selectedTag, updateInfo?.latest_release]);

  const checkUpdates = async (silent = false) => {
    setChecking(true);
    try {
      const res = await systemApi.checkUpdates();
      setUpdateInfo(res);
      if (res.latest_tag && !selectedTag) {
        setSelectedTag(res.latest_tag);
      } else if (res.releases?.[0]?.tag && !selectedTag) {
        setSelectedTag(res.releases[0].tag);
      }
      if (!silent) {
        if (!res.success) toast.error(res.error || "Update check failed");
        else if (res.release_update_available && res.latest_tag) {
          toast.info(`New release available: ${res.latest_tag}`);
        } else if (res.update_available) {
          toast.info(`Update available (${res.remote_commit})`);
        } else {
          toast.success(`Up to date (${res.current_tag || res.local_commit || "latest"})`);
        }
      }
    } catch (e: any) {
      if (!silent) toast.error(e?.message || "Failed to check for updates");
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    if (import.meta.env.MODE === "test") return;
    checkUpdates(true);
  }, []);

  const installVersion = async (tag?: string, source: "auto" | "release" | "branch" = "auto") => {
    const label = tag || (source === "branch" ? "Branch HEAD" : "Latest Release");
    const confirmed = await confirmAction({
      title: `Install CrossPanel Update (${label})?`,
      description: `Confirm downloading and installing CrossPanel ${label} onto this server.`,
      target: label,
      category: "System Update",
      impact: "Core backend files and UI assets will be replaced. A panel restart will be required to activate the updated build.",
      tone: "warning",
      confirmLabel: `Yes, Install ${label}`,
    });
    if (!confirmed) return;
    setUpdating(true);
    setUpdateSteps([]);
    try {
      const res = await systemApi.applyUpdate({
        ...(tag ? { tag } : {}),
        source,
      });
      if (Array.isArray(res.steps)) {
        setUpdateSteps(res.steps);
      }
      if (res.success) {
        toast.success(res.message || "Update installed successfully. Restart the panel to apply changes.");
        await checkUpdates(true);
      } else {
        toast.error(res.message || "Update completed with warnings. Review the execution log below.");
      }
    } catch (e: any) {
      toast.error(e?.message || "Failed to download and install update.");
    } finally {
      setUpdating(false);
    }
  };

  const handleRestartPanel = async () => {
    const confirmed = await confirmAction({
      title: "Restart CrossPanel Service?",
      description: "Are you sure you want to restart the CrossPanel management server now?",
      target: "CrossPanel Backend",
      category: "System Control",
      impact: "Active API calls and browser dashboard connections will briefly disconnect for a few seconds during restart.",
      tone: "warning",
      confirmLabel: "Yes, Restart Panel",
    });
    if (!confirmed) return;
    try {
      const res = await systemApi.restartPanel();
      toast.success(res.message || "CrossPanel restart initiated. Reconnecting shortly...");
    } catch (e: any) {
      toast.error(e?.message || "Failed to restart CrossPanel service.");
    }
  };

  const targetTagToInstall = selectedTag || updateInfo?.latest_tag || "";

  return (
    <>
      <PageHeader title="About CrossPanel" desc="All-in-One DevOps Workspace — Open-Source & Free Forever." />
      <div className="grid gap-5 lg:grid-cols-3">
        <Panel className="lg:col-span-2">
          <h2 className="font-display text-xl font-semibold">Freedom to build anywhere</h2>
          <p className="mt-3 text-muted-foreground">
            CrossPanel is more than a hosting control panel. It's a complete DevOps workspace that runs on Linux, macOS and Windows — with no paid Pro tiers and no OS lock-in.
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            <Pill>Open-Source</Pill>
            <Pill tone="primary">MIT License</Pill>
            <Pill tone="muted">v1.0.4</Pill>
            {updateInfo?.host_os && (
              <Pill tone="muted">
                {updateInfo.host_os}-{updateInfo.host_arch || "x64"}
              </Pill>
            )}
            {updateInfo && (
              <Pill tone={updateInfo.update_available ? "warning" : "success"}>
                {updateInfo.release_update_available && updateInfo.latest_tag
                  ? `Release ${updateInfo.latest_tag} available`
                  : updateInfo.update_available
                    ? `Update available (${updateInfo.remote_commit})`
                    : `Up to date (${updateInfo.current_tag || updateInfo.local_commit || "latest"})`}
              </Pill>
            )}
            {updateInfo?.restart_required && (
              <Pill tone="warning">Restart required (installed v{updateInfo.current_version})</Pill>
            )}
          </div>

          {/* Release Tag Version Checker & Installer */}
          <div className="mt-6 rounded-xl border border-border bg-secondary/25 p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Tag className="h-4 w-4 text-cyan" />
                <span className="text-sm font-semibold">Release Tag Updates</span>
              </div>
              <a
                href={updateInfo?.releases_url || "https://github.com/novhun/crosspanel/releases"}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-xs text-cyan hover:underline"
              >
                All GitHub Releases <ExternalLink className="h-3 w-3" />
              </a>
            </div>

            <div className="grid gap-3 sm:grid-cols-3 text-xs">
              <div className="rounded-lg border border-border bg-card/60 p-3">
                <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Installed Version</div>
                <div className="mt-1 font-mono text-sm font-semibold text-cyan">
                  {updateInfo?.current_tag || "v1.0.0"}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-card/60 p-3">
                <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Latest Release Tag</div>
                <div className="mt-1 font-mono text-sm font-semibold text-foreground">
                  {updateInfo?.latest_tag || (checking ? "Checking..." : "No release tags yet")}
                </div>
              </div>
              <div className="rounded-lg border border-border bg-card/60 p-3">
                <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Git Commit</div>
                <div className="mt-1 font-mono text-sm font-semibold text-foreground">
                  {updateInfo?.local_commit || "—"}
                  {updateInfo?.remote_commit && updateInfo.remote_commit !== updateInfo.local_commit
                    ? ` → ${updateInfo.remote_commit}`
                    : ""}
                </div>
              </div>
            </div>

            {releases.length > 0 && (
              <div className="space-y-3">
                <div className="flex flex-wrap items-end gap-3">
                  <label className="min-w-[220px] flex-1 space-y-1 text-xs text-muted-foreground">
                    <span>Target Release Tag Version</span>
                    <select
                      aria-label="Target release version"
                      className={inputCls}
                      value={targetTagToInstall}
                      onChange={(e) => setSelectedTag(e.target.value)}
                      disabled={updating}
                    >
                      {releases.map((r) => (
                        <option key={r.tag} value={r.tag}>
                          {r.tag}
                          {r.is_current ? " (Installed)" : r.is_newer ? " (New)" : ""}
                          {r.has_os_bundle ? ` — ${updateInfo?.host_os || "OS"} bundle` : " — tag archive"}
                          {r.published_at ? ` · ${r.published_at.slice(0, 10)}` : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  <Btn
                    type="button"
                    onClick={() => installVersion(targetTagToInstall, "release")}
                    disabled={updating || checking || !targetTagToInstall}
                  >
                    <Download className="h-4 w-4" />
                    {updating ? "Installing..." : `Install ${targetTagToInstall}`}
                  </Btn>
                </div>

                {activeRelease && (
                  <div className="rounded-lg border border-border/80 bg-card/50 p-3 text-xs space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 font-semibold text-foreground">
                        <Package className="h-3.5 w-3.5 text-cyan" />
                        <span>{activeRelease.name || activeRelease.tag}</span>
                        {activeRelease.has_os_bundle && (
                          <Pill tone="success">
                            {activeRelease.os_asset_name}
                            {activeRelease.os_asset_size ? ` (${formatBytes(activeRelease.os_asset_size)})` : ""}
                          </Pill>
                        )}
                      </div>
                      <a
                        href={activeRelease.html_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-cyan hover:underline"
                      >
                        Release page <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                    {activeRelease.body && (
                      <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-md bg-secondary/40 p-2.5 font-mono text-[11px] text-muted-foreground">
                        {activeRelease.body}
                      </pre>
                    )}
                  </div>
                )}
              </div>
            )}

            {updateInfo?.latest_message && (
              <p className="font-mono text-xs text-muted-foreground">Latest upstream: {updateInfo.latest_message}</p>
            )}
          </div>

          <div className="mt-6 flex flex-wrap gap-3">
            <a href="https://github.com/novhun/crosspanel" target="_blank" rel="noreferrer">
              <Btn type="button"><Github className="h-4 w-4" />View on GitHub</Btn>
            </a>
            <Btn type="button" variant="ghost" onClick={() => checkUpdates(false)} disabled={checking || updating}>
              <RefreshCw className={`h-4 w-4 ${checking ? "animate-spin" : ""}`} />
              {checking ? "Checking..." : "Check for Updates"}
            </Btn>
            <Btn
              type="button"
              variant="ghost"
              onClick={() => installVersion(targetTagToInstall || undefined, targetTagToInstall ? "release" : "auto")}
              disabled={updating || checking}
            >
              <Download className="h-4 w-4" />
              {updating
                ? "Updating..."
                : targetTagToInstall
                  ? `Install ${targetTagToInstall}`
                  : "Download & Update"}
            </Btn>
            {releases.length > 0 && (
              <Btn
                type="button"
                variant="ghost"
                onClick={() => installVersion(undefined, "branch")}
                disabled={updating || checking}
              >
                <GitBranch className="h-4 w-4" />
                Pull Branch HEAD
              </Btn>
            )}
            <Btn
              type="button"
              variant="ghost"
              onClick={handleRestartPanel}
            >
              <RotateCw className="h-4 w-4" />
              Restart Panel
            </Btn>
            <a href="https://github.com/novhun/crosspanel" target="_blank" rel="noreferrer">
              <Btn type="button" variant="ghost"><Heart className="h-4 w-4" />Sponsor</Btn>
            </a>
          </div>

          {updateSteps.length > 0 && (
            <div className="mt-5 space-y-2 rounded-xl border border-border bg-secondary/35 p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                Update Execution Log
              </div>
              <div className="divide-y divide-border/60 font-mono text-xs">
                {updateSteps.map((st, idx) => (
                  <div key={idx} className="py-2 first:pt-0 last:pb-0">
                    <div className="flex items-center justify-between gap-3">
                      <span className="flex min-w-0 items-center gap-2 truncate">
                        {st.success ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-success" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 shrink-0 text-destructive" />
                        )}
                        <span className="truncate text-foreground">{st.step}</span>
                      </span>
                      <Pill tone={st.success ? "success" : "danger"}>{st.success ? "OK" : "Failed"}</Pill>
                    </div>
                    {st.output && (
                      <div className="mt-1 truncate pl-5 text-[11px] text-muted-foreground">{st.output}</div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </Panel>
        <div className="space-y-5">
          <Panel title="Supported Platforms">
            {[
              { n: "Linux", i: Terminal, m: "systemd · UFW · linux-x64 release" },
              { n: "macOS", i: Apple, m: "brew services · pf · macos-arm64 release" },
              { n: "Windows", i: Monitor, m: "Services · Defender · windows-x64 release" },
            ].map((o) => (
              <div key={o.n} className="flex items-center gap-3 py-2">
                <o.i className="h-6 w-6 text-cyan" />
                <div>
                  <div className="font-semibold">{o.n}</div>
                  <div className="text-xs text-muted-foreground">{o.m}</div>
                </div>
              </div>
            ))}
          </Panel>

          <Panel title="CrossTech Ecosystem">
            <div className="space-y-2.5">
              <a
                href={CROSSTECH_LINKS.cloud}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-between gap-3 rounded-xl border border-cyan/35 bg-cyan/10 p-3 transition hover:border-cyan"
              >
                <div className="flex items-center gap-3">
                  <Cloud className="h-5 w-5 shrink-0 text-cyan" />
                  <div>
                    <div className="text-sm font-semibold text-foreground">CrossTech Cloud</div>
                    <div className="font-mono text-[11px] text-cyan">cloud.crosstech.asia</div>
                  </div>
                </div>
                <ExternalLink className="h-4 w-4 shrink-0 text-cyan" />
              </a>

              <a
                href={CROSSTECH_LINKS.studio}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-between gap-3 rounded-xl border border-border bg-secondary/40 p-3 transition hover:border-cyan/50"
              >
                <div className="flex items-center gap-3">
                  <Building2 className="h-5 w-5 shrink-0 text-primary" />
                  <div>
                    <div className="text-sm font-semibold text-foreground">CrossTech Studio</div>
                    <div className="font-mono text-[11px] text-muted-foreground">crosstech.asia</div>
                  </div>
                </div>
                <ExternalLink className="h-4 w-4 shrink-0 text-muted-foreground" />
              </a>

              <a
                href={CROSSTECH_LINKS.docs}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-between gap-3 rounded-xl border border-border bg-secondary/40 p-3 transition hover:border-success/50"
              >
                <div className="flex items-center gap-3">
                  <BookOpen className="h-5 w-5 shrink-0 text-success" />
                  <div>
                    <div className="text-sm font-semibold text-foreground">Docs &amp; Guides</div>
                    <div className="font-mono text-[11px] text-muted-foreground">crosspanel.crosstech.asia/guides</div>
                  </div>
                </div>
                <ExternalLink className="h-4 w-4 shrink-0 text-muted-foreground" />
              </a>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}
