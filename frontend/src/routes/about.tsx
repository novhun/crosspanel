import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { Github, Heart, Monitor, Apple, Terminal, RefreshCw, Download, RotateCw } from "lucide-react";
import { toast } from "sonner";
import { Panel, PageHeader, Btn, Pill } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { systemApi } from "@/api/system.api";

export const Route = createFileRoute("/about")({
  head: () => meta("About", "CrossPanel is an open-source, free forever, cross-platform DevOps workspace."),
  component: Page,
});

function Page() {
  const [checking, setChecking] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<{
    update_available: boolean;
    local_commit?: string;
    remote_commit?: string;
    commits_behind?: number;
    latest_message?: string;
  } | null>(null);

  const checkUpdates = async () => {
    setChecking(true);
    try {
      const res = await systemApi.checkUpdates();
      setUpdateInfo(res);
      if (!res.success) toast.error(res.error || "Update check failed");
      else if (res.update_available) toast.info(`Update available (${res.remote_commit})`);
      else toast.success(`Up to date (${res.local_commit})`);
    } catch (e: any) {
      toast.error(e?.message || "Failed to check for updates");
    } finally {
      setChecking(false);
    }
  };

  const downloadUpdate = async () => {
    setUpdating(true);
    try {
      const res = await systemApi.applyUpdate();
      if (res.success) {
        toast.success(res.message || "Update installed! Restart panel to apply.");
        await checkUpdates();
      } else {
        toast.error(res.message || "Update completed with warnings");
      }
    } catch (e: any) {
      toast.error(e?.message || "Failed to download update");
    } finally {
      setUpdating(false);
    }
  };

  return (
    <>
      <PageHeader title="About CrossPanel" desc="All-in-One DevOps Workspace — Open-Source & Free Forever." />
      <div className="grid gap-5 lg:grid-cols-3">
        <Panel className="lg:col-span-2">
          <h2 className="font-display text-xl font-semibold">Freedom to build anywhere</h2>
          <p className="mt-3 text-muted-foreground">CrossPanel is more than a hosting control panel. It's a complete DevOps workspace that runs on Linux, macOS and Windows — with no paid Pro tiers and no OS lock-in.</p>
          <div className="mt-5 flex flex-wrap gap-2">
            <Pill>Open-Source</Pill>
            <Pill tone="primary">MIT License</Pill>
            <Pill tone="muted">v1.0.0</Pill>
            {updateInfo && (
              <Pill tone={updateInfo.update_available ? "warning" : "success"}>
                {updateInfo.update_available ? `Update available (${updateInfo.remote_commit})` : `Up to date (${updateInfo.local_commit})`}
              </Pill>
            )}
          </div>
          {updateInfo?.latest_message && (
            <p className="mt-3 font-mono text-xs text-muted-foreground">Latest commit: {updateInfo.latest_message}</p>
          )}
          <div className="mt-6 flex flex-wrap gap-3">
            <a href="https://github.com/novhun/crosspanel" target="_blank" rel="noreferrer">
              <Btn type="button"><Github className="h-4 w-4" />View on GitHub</Btn>
            </a>
            <Btn type="button" variant="ghost" onClick={checkUpdates} disabled={checking || updating}>
              <RefreshCw className={`h-4 w-4 ${checking ? "animate-spin" : ""}`} />
              {checking ? "Checking..." : "Check for Updates"}
            </Btn>
            <Btn type="button" variant="ghost" onClick={downloadUpdate} disabled={updating || checking}>
              <Download className="h-4 w-4" />
              {updating ? "Updating..." : "Download & Update"}
            </Btn>
            <Btn
              type="button"
              variant="ghost"
              onClick={() => systemApi.restartPanel().then((r) => toast.success(r.message)).catch(() => toast.error("Restart failed"))}
            >
              <RotateCw className="h-4 w-4" />
              Restart Panel
            </Btn>
            <a href="https://github.com/novhun/crosspanel" target="_blank" rel="noreferrer">
              <Btn type="button" variant="ghost"><Heart className="h-4 w-4" />Sponsor</Btn>
            </a>
          </div>
        </Panel>
        <Panel title="Supported Platforms">
          {[{ n: "Linux", i: Terminal, m: "systemd · UFW" }, { n: "macOS", i: Apple, m: "brew services · pf" }, { n: "Windows", i: Monitor, m: "Services · Defender Firewall" }].map((o) => (
            <div key={o.n} className="flex items-center gap-3 py-2"><o.i className="h-6 w-6 text-cyan" /><div><div className="font-semibold">{o.n}</div><div className="text-xs text-muted-foreground">{o.m}</div></div></div>
          ))}
        </Panel>
      </div>
    </>
  );
}
