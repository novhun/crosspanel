import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  AppWindow,
  CheckCircle2,
  Copy,
  Download,
  EyeOff,
  FileCode2,
  Lock,
  Network,
  Plus,
  Power,
  RefreshCw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Trash2,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { Panel, PageHeader, Btn, Pill, Table, inputCls } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { systemApi } from "@/api/system.api";
import type { FirewallRule, FirewallStatus, ListeningPortItem } from "@/types/system.types";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

export const Route = createFileRoute("/security")({
  head: () => meta("Security", "Smart firewall for macOS Application Firewall + pf, UFW, and Windows Defender Firewall."),
  component: Page,
});

const isTestMode = import.meta.env.MODE === "test";

const QUICK_PRESETS = [
  { name: "SSH", port: "22", protocol: "TCP" as const, action: "ALLOW" as const },
  { name: "HTTP", port: "80", protocol: "TCP" as const, action: "ALLOW" as const },
  { name: "HTTPS", port: "443", protocol: "TCP" as const, action: "ALLOW" as const },
  { name: "CrossPanel API", port: "8000", protocol: "TCP" as const, action: "ALLOW" as const },
  { name: "MySQL / MariaDB", port: "3306", protocol: "TCP" as const, action: "DENY" as const },
  { name: "PostgreSQL", port: "5432", protocol: "TCP" as const, action: "DENY" as const },
  { name: "Redis", port: "6379", protocol: "TCP" as const, action: "DENY" as const },
];

type SecurityTab = "rules" | "ports" | "mac_apps";

function Page() {
  const [tab, setTab] = useState<SecurityTab>("rules");
  const [rules, setRules] = useState<FirewallRule[]>([]);
  const [fwStatus, setFwStatus] = useState<FirewallStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [osLabel, setOsLabel] = useState("Auto-detect");

  // Add Rule form state
  const [name, setName] = useState("");
  const [port, setPort] = useState("");
  const [protocol, setProtocol] = useState<"TCP" | "UDP" | "ANY">("TCP");
  const [direction, setDirection] = useState<"IN" | "OUT">("IN");
  const [action, setAction] = useState<"ALLOW" | "DENY">("ALLOW");
  const [submitting, setSubmitting] = useState(false);

  // macOS App Firewall form state
  const [macAppPath, setMacAppPath] = useState("");
  const [macAppAction, setMacAppAction] = useState<"allow" | "block">("allow");

  // Busy & sudo command fallback banner
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [pendingCmd, setPendingCmd] = useState<{ title: string; command: string } | null>(null);
  const [showPfPreview, setShowPfPreview] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadAll = async () => {
    if (isTestMode) return;
    setLoading(true);
    try {
      const [fwRes, statusRes, sysRes] = await Promise.allSettled([
        systemApi.getFirewallRules(),
        systemApi.getFirewallStatus(),
        systemApi.getStatus(),
      ]);
      if (fwRes.status === "fulfilled" && Array.isArray(fwRes.value)) {
        setRules(fwRes.value);
      }
      if (statusRes.status === "fulfilled" && statusRes.value) {
        setFwStatus(statusRes.value);
        setOsLabel(statusRes.value.backend_name || "Auto-detect");
      } else if (sysRes.status === "fulfilled" && sysRes.value?.platform_system) {
        const sys = sysRes.value.platform_system.toLowerCase();
        if (sys.includes("win")) setOsLabel("Windows Defender Firewall");
        else if (sys.includes("darwin") || sys.includes("mac")) setOsLabel("macOS Application Firewall + pf");
        else setOsLabel("UFW (Linux)");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const isMac = fwStatus?.os_type === "mac" || osLabel.toLowerCase().includes("mac");
  const listeningPorts: ListeningPortItem[] = fwStatus?.listening_ports ?? [];
  const alfApps = fwStatus?.alf_apps ?? [];

  const handleAdd = async (e: FormEvent) => {
    e.preventDefault();
    if (!port.trim()) {
      toast.error("Please enter a port or port range");
      return;
    }
    setSubmitting(true);
    try {
      const res = await systemApi.addFirewallRule({
        name: name.trim() || `Port ${port.trim()}`,
        port: port.trim(),
        protocol,
        action,
        direction,
        enabled: true,
      });
      setPort("");
      setName("");
      if (res.os_result?.applied_to_os) {
        toast.success(res.os_result.message || "Firewall rule added & applied");
        setPendingCmd(null);
      } else if (res.os_result?.requires_terminal && res.os_result.command) {
        toast.success("Rule saved & validated — click 'Apply to macOS pf' to enforce in kernel");
        setPendingCmd({
          title: "Enforce CrossPanel rules in macOS pf",
          command: res.os_result.command,
        });
      } else {
        toast.success("Firewall rule added");
      }
      await loadAll();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to add firewall rule");
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickPortRule = async (item: ListeningPortItem, nextAction: "ALLOW" | "DENY") => {
    const confirmed = await confirmAction({
      title: `${nextAction === "ALLOW" ? "Allow" : "Block"} Port ${item.port} (${item.process})?`,
      description:
        nextAction === "ALLOW"
          ? `Confirm adding an inbound ALLOW firewall rule for port ${item.port} (${item.protocol}).`
          : `Confirm adding an inbound DENY firewall rule to block incoming connections on port ${item.port} (${item.protocol}).`,
      target: `${item.process} · :${item.port}/${item.protocol}`,
      category: "Firewall Rule",
      impact:
        nextAction === "DENY"
          ? "Blocking an active port may terminate remote clients or panel access if this port serves your management session."
          : "Opening this port allows incoming network traffic to reach this listening process.",
      tone: nextAction === "DENY" ? "danger" : "warning",
      confirmLabel: nextAction === "ALLOW" ? "Yes, Allow Port" : "Yes, Block Port",
    });
    if (!confirmed) return;
    setBusyKey(`port:${item.port}:${nextAction}`);
    try {
      const res = await systemApi.addFirewallRule({
        name: `${item.process} (${item.port})`,
        port: item.port,
        protocol: item.protocol === "UDP" ? "UDP" : "TCP",
        action: nextAction,
        direction: "IN",
        enabled: true,
      });
      if (res.os_result?.applied_to_os) {
        toast.success(`${nextAction} firewall rule applied for port ${item.port}.`);
      } else {
        toast.success(`${nextAction} rule staged for port ${item.port} — apply to enforce in macOS pf.`);
      }
      await loadAll();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to create firewall rule.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleToggleRule = async (rule: FirewallRule) => {
    if (typeof rule.id !== "number") return;
    const nextEnabled = !rule.enabled;
    const confirmed = await confirmAction({
      title: `${nextEnabled ? "Enable" : "Pause"} Firewall Rule "${rule.name}"?`,
      description: `Confirm ${nextEnabled ? "activating" : "pausing"} this ${rule.action} rule for port ${rule.port} (${rule.protocol}).`,
      target: `${rule.name} (:${rule.port} ${rule.action})`,
      category: "Firewall Policy",
      impact: nextEnabled
        ? "This rule will take effect immediately in the firewall policy."
        : "Pausing an active security rule changes how inbound or outbound traffic on this port is filtered.",
      tone: "warning",
      confirmLabel: nextEnabled ? "Yes, Enable Rule" : "Yes, Pause Rule",
    });
    if (!confirmed) return;
    setBusyKey(`toggle:${rule.id}`);
    try {
      const res = await systemApi.toggleFirewallRule(rule.id);
      toast.success(`Firewall rule "${rule.name}" ${res.enabled ? "enabled" : "paused"}.`);
      await loadAll();
    } catch (err: any) {
      toast.error(err?.message || "Failed to toggle firewall rule.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDelete = async (rule: FirewallRule) => {
    const id = rule.id ?? rule.name;
    if (id === undefined || id === "") return;
    const confirmed = await confirmAction({
      title: `Delete Firewall Rule "${rule.name}"?`,
      description: `Confirm permanently removing the ${rule.action} rule for port ${rule.port} (${rule.protocol}).`,
      target: `${rule.name} · :${rule.port} (${rule.action})`,
      category: "Firewall Deletion",
      impact: "Removing this rule immediately modifies host network exposure. Ensure SSH and panel management ports remain accessible.",
      tone: "danger",
      confirmLabel: "Yes, Delete Rule",
    });
    if (!confirmed) return;
    setBusyKey(`del:${id}`);
    try {
      await systemApi.deleteFirewallRule(id);
      setRules((prev) => prev.filter((r) => (r.id ?? r.name) !== (rule.id ?? rule.name)));
      toast.success(`Firewall rule "${rule.name}" permanently removed.`);
      await loadAll();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to delete firewall rule.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleToggleOsSetting = async (
    setting: "firewall" | "stealth" | "block_all" | "allow_signed",
    nextEnabled: boolean
  ) => {
    const settingMeta: Record<
      "firewall" | "stealth" | "block_all" | "allow_signed",
      { label: string; impact: string; tone: "danger" | "warning" }
    > = {
      firewall: {
        label: isMac ? "macOS Application Firewall" : "OS Firewall",
        impact: nextEnabled
          ? "Enabling the OS firewall filters unsolicited incoming network connections according to your security rules."
          : "Disabling the host firewall exposes listening services to direct incoming connections on the network.",
        tone: nextEnabled ? "warning" : "danger",
      },
      stealth: {
        label: "macOS Stealth Mode",
        impact: nextEnabled
          ? "This host will stop responding to ICMP ping and network probe requests."
          : "This host will respond normally to ICMP ping and network discovery requests.",
        tone: "warning",
      },
      block_all: {
        label: "Block All Incoming Connections",
        impact: nextEnabled
          ? "CRITICAL: Strict lockdown blocks almost all non-essential incoming connections, which may immediately disconnect remote SSH or panel access."
          : "Relaxing lockdown restores incoming access for explicitly permitted services and applications.",
        tone: nextEnabled ? "danger" : "warning",
      },
      allow_signed: {
        label: "Allow Signed Software Automatically",
        impact: nextEnabled
          ? "Signed applications will automatically be allowed to accept incoming network connections."
          : "Signed applications will require explicit administrator approval before accepting connections.",
        tone: "warning",
      },
    };
    const metaInfo = settingMeta[setting];
    const confirmed = await confirmAction({
      title: `${nextEnabled ? "Enable" : "Disable"} ${metaInfo.label}?`,
      description: `Confirm modifying the host security policy to ${nextEnabled ? "enable" : "disable"} ${metaInfo.label}.`,
      target: metaInfo.label,
      category: "Host Firewall Security",
      impact: metaInfo.impact,
      tone: metaInfo.tone,
      confirmLabel: nextEnabled ? "Yes, Enable" : "Yes, Disable",
    });
    if (!confirmed) return;
    setBusyKey(`os:${setting}`);
    try {
      const res = await systemApi.toggleFirewallSetting(setting, nextEnabled, isMac);
      if (res.status) setFwStatus(res.status);
      if (res.success) {
        toast.success(res.os_result?.message || `${metaInfo.label} updated successfully.`);
        setPendingCmd(null);
      } else {
        toast.error(res.os_result?.message || "Administrator authorization required.");
        if (res.os_result?.command) {
          setPendingCmd({
            title: `Update macOS firewall (${setting})`,
            command: res.os_result.command,
          });
        }
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to update firewall setting.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleApplyPf = async (useAdminPrompt: boolean) => {
    const confirmed = await confirmAction({
      title: "Enforce CrossPanel Rules in macOS Kernel Packet Filter (pf)?",
      description: "Confirm loading the validated CrossPanel firewall anchor into /etc/pf.conf with administrator authorization.",
      target: "macOS pf (/etc/pf.conf)",
      category: "Kernel Firewall Enforcement",
      impact: "Kernel packet filter rules will immediately enforce all active ALLOW and DENY port rules on this host.",
      tone: "warning",
      confirmLabel: "Yes, Enforce in pf",
    });
    if (!confirmed) return;
    setBusyKey("apply-pf");
    try {
      const res = await systemApi.applyFirewallRules(useAdminPrompt);
      if (res.status) setFwStatus(res.status);
      if (res.success && res.os_result?.applied_to_os) {
        toast.success(res.os_result.message || "Firewall rules enforced in macOS pf.");
        setPendingCmd(null);
        await loadAll();
      } else {
        toast.error(res.os_result?.message || "Could not enforce automatically — run command in Terminal.");
        if (res.os_result?.command) {
          setPendingCmd({
            title: "Enforce CrossPanel rules in macOS pf",
            command: res.os_result.command,
          });
        }
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to apply firewall rules.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleMacApp = async (path: string, act: "allow" | "block" | "remove") => {
    if (!path.trim()) {
      toast.error("Enter an application or binary path (e.g. /Applications/Safari.app)");
      return;
    }
    const confirmed = await confirmAction({
      title:
        act === "remove"
          ? "Remove macOS Application Firewall Entry?"
          : `${act === "allow" ? "Allow" : "Block"} Application in macOS Firewall?`,
      description:
        act === "remove"
          ? `Confirm removing the firewall entry for "${path.trim()}" from socketfilterfw.`
          : `Confirm setting the incoming connection policy to ${act.toUpperCase()} for "${path.trim()}".`,
      target: path.trim(),
      category: "Application Firewall Policy",
      impact:
        act === "block"
          ? "Incoming network connections to this binary or app bundle will be rejected by macOS."
          : act === "remove"
          ? "This binary will revert to the system default firewall policy."
          : "Incoming network connections to this binary will be permitted by macOS Application Firewall.",
      tone: act === "remove" || act === "block" ? "danger" : "warning",
      confirmLabel: act === "remove" ? "Yes, Remove Entry" : act === "allow" ? "Yes, Allow App" : "Yes, Block App",
    });
    if (!confirmed) return;
    setBusyKey(`app:${path}:${act}`);
    try {
      const res = await systemApi.manageMacFirewallApp(path.trim(), act, true);
      if (res.status) setFwStatus(res.status);
      if (res.success) {
        toast.success(res.os_result?.message || `Application policy updated (${act}) in macOS Firewall.`);
        setMacAppPath("");
        setPendingCmd(null);
      } else {
        toast.error(res.os_result?.message || "Administrator authorization required.");
        if (res.os_result?.command) {
          setPendingCmd({ title: `macOS App Firewall (${act})`, command: res.os_result.command });
        }
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to update app firewall rule.");
    } finally {
      setBusyKey(null);
    }
  };

  const handleBackupExport = () => {
    const payload = {
      exported_at: new Date().toISOString(),
      backend: osLabel,
      rules,
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `crosspanel-firewall-backup-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success(`Exported ${rules.length} firewall rules`);
  };

  const handleRestoreImport = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const importedRules: FirewallRule[] = Array.isArray(parsed) ? parsed : parsed?.rules;
      if (!Array.isArray(importedRules) || importedRules.length === 0) {
        toast.error("No valid firewall rules found in backup file.");
        return;
      }
      const confirmed = await confirmAction({
        title: `Restore ${importedRules.length} Firewall Rules?`,
        description: `Confirm importing ${importedRules.length} firewall rule(s) from "${file.name}" into this host's firewall policy.`,
        target: file.name,
        category: "Firewall Restore",
        impact: "Imported rules will be added and staged or enforced immediately. Verify rules do not block SSH or panel management ports.",
        tone: "warning",
        confirmLabel: "Yes, Restore Rules",
      });
      if (!confirmed) return;
      let addedCount = 0;
      for (const r of importedRules) {
        if (!r.port) continue;
        await systemApi.addFirewallRule({
          name: r.name || `Port ${r.port}`,
          port: String(r.port),
          protocol: r.protocol || "TCP",
          action: r.action || "ALLOW",
          direction: r.direction || "IN",
          enabled: r.enabled ?? true,
        });
        addedCount += 1;
      }
      await loadAll();
      toast.success(`Restored ${addedCount} firewall rules`);
    } catch (err: any) {
      toast.error(err?.message || "Failed to restore firewall backup");
    }
  };

  return (
    <>
      <PageHeader
        title="Security & Firewall"
        desc="Full cross-OS firewall management — macOS Application Firewall + pf, Linux UFW, and Windows Defender Firewall."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Pill tone="primary">{osLabel}</Pill>
            <Button size="sm" variant="outline" onClick={handleBackupExport} disabled={rules.length === 0}>
              <Download className="h-4 w-4" />
              Backup Rules
            </Button>
            <Button size="sm" variant="outline" onClick={() => fileInputRef.current?.click()}>
              <Upload className="h-4 w-4" />
              Restore Rules
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={handleRestoreImport}
            />
            <Button size="sm" variant="outline" onClick={loadAll} disabled={loading}>
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
              Refresh
            </Button>
          </div>
        }
      />

      {/* Status Summary Strip */}
      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="glass flex items-center gap-3 rounded-2xl p-4">
          {fwStatus?.firewall_enabled ? (
            <ShieldCheck className="h-6 w-6 text-success" />
          ) : (
            <ShieldAlert className="h-6 w-6 text-warning" />
          )}
          <div className="min-w-0">
            <p className="font-display text-lg font-bold">
              {fwStatus ? (fwStatus.firewall_enabled ? "Protected" : "Disabled") : "Checking..."}
            </p>
            <p className="truncate text-xs text-muted-foreground">
              {isMac ? "macOS App Firewall" : "OS Firewall"}
            </p>
          </div>
        </div>

        <div className="glass flex items-center gap-3 rounded-2xl p-4">
          <EyeOff className={cn("h-6 w-6", fwStatus?.stealth_mode ? "text-cyan" : "text-muted-foreground")} />
          <div className="min-w-0">
            <p className="font-display text-lg font-bold">
              {isMac ? (fwStatus?.stealth_mode ? "Stealth ON" : "Stealth OFF") : `${rules.length} Rules`}
            </p>
            <p className="truncate text-xs text-muted-foreground">
              {isMac ? "Hide Mac from ICMP/Scans" : "Configured rules"}
            </p>
          </div>
        </div>

        <div className="glass flex items-center gap-3 rounded-2xl p-4">
          <Shield className={cn("h-6 w-6", fwStatus?.pf_anchor_installed ? "text-success" : "text-cyan")} />
          <div className="min-w-0">
            <p className="font-display text-lg font-bold">{rules.length}</p>
            <p className="truncate text-xs text-muted-foreground">
              {isMac
                ? fwStatus?.pf_anchor_installed
                  ? "pf Anchor Linked"
                  : "Port Rules (pf)"
                : "Firewall Rules"}
            </p>
          </div>
        </div>

        <div className="glass flex items-center gap-3 rounded-2xl p-4">
          <Network className="h-6 w-6 text-cyan" />
          <div className="min-w-0">
            <p className="font-display text-lg font-bold">{listeningPorts.length}</p>
            <p className="truncate text-xs text-muted-foreground">Live Listening Ports</p>
          </div>
        </div>
      </div>

      {/* macOS Native Controls + pf Enforcement Bar */}
      {isMac && fwStatus && (
        <div className="mb-5 grid gap-4 lg:grid-cols-2">
          <Panel
            title="macOS Application Firewall (socketfilterfw)"
            icon={ShieldCheck}
            action={
              <Pill tone={fwStatus.firewall_enabled ? "success" : "warning"}>
                {fwStatus.firewall_enabled ? "Enabled" : "Disabled"}
              </Pill>
            }
          >
            <div className="grid gap-2.5 sm:grid-cols-2">
              <button
                type="button"
                disabled={busyKey !== null}
                onClick={() => handleToggleOsSetting("firewall", !fwStatus.firewall_enabled)}
                className={cn(
                  "flex items-center justify-between rounded-xl border p-3 text-left text-xs transition",
                  fwStatus.firewall_enabled
                    ? "border-success/50 bg-success/10 text-foreground"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <div>
                  <p className="font-semibold text-foreground">Application Firewall</p>
                  <p className="text-[11px] text-muted-foreground">
                    {fwStatus.firewall_enabled ? "Click to disable" : "Click to enable"}
                  </p>
                </div>
                <Power className={cn("h-4 w-4", fwStatus.firewall_enabled ? "text-success" : "text-warning")} />
              </button>

              <button
                type="button"
                disabled={busyKey !== null}
                onClick={() => handleToggleOsSetting("stealth", !fwStatus.stealth_mode)}
                className={cn(
                  "flex items-center justify-between rounded-xl border p-3 text-left text-xs transition",
                  fwStatus.stealth_mode
                    ? "border-cyan/50 bg-cyan/10 text-foreground"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <div>
                  <p className="font-semibold text-foreground">Stealth Mode</p>
                  <p className="text-[11px] text-muted-foreground">
                    {fwStatus.stealth_mode ? "Ignoring ICMP/probes" : "Click to hide Mac"}
                  </p>
                </div>
                <EyeOff className={cn("h-4 w-4", fwStatus.stealth_mode ? "text-cyan" : "text-muted-foreground")} />
              </button>

              <button
                type="button"
                disabled={busyKey !== null}
                onClick={() => handleToggleOsSetting("block_all", !fwStatus.block_all)}
                className={cn(
                  "flex items-center justify-between rounded-xl border p-3 text-left text-xs transition",
                  fwStatus.block_all
                    ? "border-destructive/50 bg-destructive/10 text-foreground"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <div>
                  <p className="font-semibold text-foreground">Block All Incoming</p>
                  <p className="text-[11px] text-muted-foreground">
                    {fwStatus.block_all ? "Strict lockdown active" : "Allow configured services"}
                  </p>
                </div>
                <Lock className={cn("h-4 w-4", fwStatus.block_all ? "text-destructive" : "text-muted-foreground")} />
              </button>

              <button
                type="button"
                disabled={busyKey !== null}
                onClick={() => handleToggleOsSetting("allow_signed", !fwStatus.allow_signed_downloaded)}
                className={cn(
                  "flex items-center justify-between rounded-xl border p-3 text-left text-xs transition",
                  fwStatus.allow_signed_downloaded
                    ? "border-primary/40 bg-primary/10 text-foreground"
                    : "border-border bg-secondary/40 text-muted-foreground hover:bg-accent"
                )}
              >
                <div>
                  <p className="font-semibold text-foreground">Allow Signed Apps</p>
                  <p className="text-[11px] text-muted-foreground">
                    {fwStatus.allow_signed_downloaded ? "Signed software allowed" : "Manual approval"}
                  </p>
                </div>
                <CheckCircle2
                  className={cn("h-4 w-4", fwStatus.allow_signed_downloaded ? "text-primary" : "text-muted-foreground")}
                />
              </button>
            </div>
          </Panel>

          <Panel
            title="macOS Packet Filter (pf) Port Rules"
            icon={Terminal}
            action={
              <Pill tone={fwStatus.pf_syntax_valid ? "success" : "danger"}>
                {fwStatus.pf_syntax_valid ? "pfctl -nf Valid" : "Syntax Error"}
              </Pill>
            }
          >
            <p className="text-xs text-muted-foreground">
              CrossPanel writes validated <code className="font-mono text-cyan">pf</code> port rules to{" "}
              <code className="font-mono text-foreground">pf_crosspanel.conf</code> and links the{" "}
              <code className="font-mono text-cyan">crosspanel</code> anchor into{" "}
              <code className="font-mono">/etc/pf.conf</code>. macOS requires administrator authorization to apply kernel{" "}
              <code className="font-mono">pfctl</code> changes.
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Btn
                type="button"
                className="px-3 py-1.5 text-xs"
                disabled={busyKey !== null}
                onClick={() => handleApplyPf(true)}
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                {busyKey === "apply-pf" ? "Authorizing..." : "Apply & Enforce in macOS pf"}
              </Btn>
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  navigator.clipboard?.writeText(fwStatus.apply_command);
                  toast.success("Copied sudo pfctl command");
                }}
              >
                <Copy className="h-3.5 w-3.5" />
                Copy sudo Command
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setShowPfPreview((v) => !v)}
              >
                <FileCode2 className="h-3.5 w-3.5" />
                {showPfPreview ? "Hide pf.conf" : "View pf.conf"}
              </Button>
            </div>
            {showPfPreview && (
              <pre className="mt-3 max-h-36 overflow-auto rounded-xl border border-border bg-secondary/60 p-3 font-mono text-[11px] whitespace-pre-wrap">
                {fwStatus.pf_conf_preview || "# No active pf port rules staged yet — add a rule below."}
              </pre>
            )}
          </Panel>
        </div>
      )}

      {/* Non-macOS Firewall Enable/Disable Control */}
      {!isMac && fwStatus && (
        <div className="glass mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl p-4">
          <div className="flex items-center gap-3">
            <ShieldCheck className={cn("h-5 w-5", fwStatus.firewall_enabled ? "text-success" : "text-warning")} />
            <div>
              <p className="text-sm font-semibold">{fwStatus.backend_name}</p>
              <p className="text-xs text-muted-foreground">Status: {fwStatus.alf_state_text}</p>
            </div>
          </div>
          <Btn
            type="button"
            variant={fwStatus.firewall_enabled ? "ghost" : "primary"}
            disabled={busyKey !== null}
            onClick={() => handleToggleOsSetting("firewall", !fwStatus.firewall_enabled)}
          >
            <Power className="h-4 w-4" />
            {fwStatus.firewall_enabled ? "Disable Firewall" : "Enable Firewall"}
          </Btn>
        </div>
      )}

      {/* Administrator Sudo Command Fallback Banner */}
      {pendingCmd && (
        <div className="mb-5 rounded-2xl border border-warning/40 bg-warning/10 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-semibold text-warning">
              <Terminal className="h-4 w-4" />
              {pendingCmd.title} — Run with Administrator Privileges
            </span>
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  navigator.clipboard?.writeText(pendingCmd.command);
                  toast.success("Copied command to clipboard");
                }}
              >
                <Copy className="h-3.5 w-3.5" />
                Copy Command
              </Button>
              <Link
                to="/terminal"
                className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2.5 py-1.5 text-xs font-medium hover:text-cyan"
              >
                <Terminal className="h-3.5 w-3.5" />
                Open Terminal
              </Link>
              <Button size="sm" variant="ghost" onClick={() => setPendingCmd(null)}>
                Dismiss
              </Button>
            </div>
          </div>
          <pre className="mt-2 overflow-x-auto rounded-lg border border-border bg-card/80 p-2.5 font-mono text-[11px] text-foreground">
            {pendingCmd.command}
          </pre>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="glass mb-5 flex flex-wrap gap-1.5 rounded-2xl p-1.5">
        <button
          type="button"
          onClick={() => setTab("rules")}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition",
            tab === "rules"
              ? "bg-gradient-primary text-primary-foreground shadow-glow"
              : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground"
          )}
        >
          <ShieldCheck className="h-3.5 w-3.5" />
          Firewall Rules ({rules.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("ports")}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition",
            tab === "ports"
              ? "bg-gradient-primary text-primary-foreground shadow-glow"
              : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground"
          )}
        >
          <Network className="h-3.5 w-3.5" />
          Listening Ports ({listeningPorts.length})
        </button>
        {isMac && (
          <button
            type="button"
            onClick={() => setTab("mac_apps")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition",
              tab === "mac_apps"
                ? "bg-gradient-primary text-primary-foreground shadow-glow"
                : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground"
            )}
          >
            <AppWindow className="h-3.5 w-3.5" />
            macOS App Rules ({alfApps.length})
          </button>
        )}
      </div>

      {/* Tab 1: Firewall Rules */}
      {tab === "rules" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Panel title={`Firewall Rules (${rules.length})`} icon={ShieldCheck} className="lg:col-span-2">
            {rules.length > 0 ? (
              <Table
                head={["Port", "Proto / Dir", "Action", "Name / Note", "Status", ""]}
                rows={rules.map((r) => [
                  <span className="font-mono font-semibold">{r.port}</span>,
                  <span className="font-mono text-xs text-muted-foreground">
                    {r.protocol} · {r.direction || "IN"}
                  </span>,
                  <Pill tone={r.action?.toUpperCase() === "ALLOW" ? "success" : "danger"}>{r.action}</Pill>,
                  <div className="min-w-0">
                    <span className="block truncate">{r.name}</span>
                    {r.source === "managed" && isMac && (
                      <span className="text-[11px] text-muted-foreground">
                        {r.applied_to_os ? "Enforced in pf" : "Staged in pf_crosspanel.conf"}
                      </span>
                    )}
                  </div>,
                  typeof r.id === "number" ? (
                    <button
                      type="button"
                      disabled={busyKey === `toggle:${r.id}`}
                      onClick={() => handleToggleRule(r)}
                      className="cursor-pointer"
                    >
                      <Pill tone={r.enabled ? "success" : "muted"}>{r.enabled ? "Active" : "Paused"}</Pill>
                    </button>
                  ) : (
                    <Pill tone="muted">OS</Pill>
                  ),
                  <button
                    type="button"
                    aria-label={`Delete rule ${r.name}`}
                    disabled={busyKey === `del:${r.id ?? r.name}`}
                    onClick={() => handleDelete(r)}
                    className="rounded-md p-1.5 text-destructive hover:bg-destructive/15"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>,
                ])}
              />
            ) : (
              <p className="py-10 text-center text-sm text-muted-foreground">
                {loading
                  ? "Loading firewall rules..."
                  : "No firewall port rules configured yet. Use Add Rule or pick a live Listening Port."}
              </p>
            )}
          </Panel>

          <div className="space-y-5">
            <Panel title="Add Rule" icon={Plus}>
              <div className="mb-3">
                <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                  Quick Presets
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {QUICK_PRESETS.map((p) => (
                    <button
                      key={p.port}
                      type="button"
                      onClick={() => {
                        setName(p.name);
                        setPort(p.port);
                        setProtocol(p.protocol);
                        setAction(p.action);
                      }}
                      className="rounded-lg border border-border bg-secondary/50 px-2 py-1 font-mono text-[11px] text-muted-foreground transition hover:border-cyan/50 hover:text-foreground"
                    >
                      {p.name} :{p.port}
                    </button>
                  ))}
                </div>
              </div>

              <form className="space-y-3" onSubmit={handleAdd}>
                <input
                  className={inputCls}
                  placeholder="Rule name (e.g. HTTP)"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
                <input
                  className={cn(inputCls, "font-mono")}
                  placeholder="Port or range (e.g. 8080 or 8000-8010)"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                  required
                />
                <div className="grid grid-cols-3 gap-2">
                  <select
                    aria-label="Protocol"
                    className={inputCls}
                    value={protocol}
                    onChange={(e) => setProtocol(e.target.value as "TCP" | "UDP" | "ANY")}
                  >
                    <option value="TCP">TCP</option>
                    <option value="UDP">UDP</option>
                    <option value="ANY">TCP+UDP</option>
                  </select>
                  <select
                    aria-label="Direction"
                    className={inputCls}
                    value={direction}
                    onChange={(e) => setDirection(e.target.value as "IN" | "OUT")}
                  >
                    <option value="IN">Inbound</option>
                    <option value="OUT">Outbound</option>
                  </select>
                  <select
                    aria-label="Action"
                    className={inputCls}
                    value={action}
                    onChange={(e) => setAction(e.target.value as "ALLOW" | "DENY")}
                  >
                    <option value="ALLOW">Allow</option>
                    <option value="DENY">Deny</option>
                  </select>
                </div>
                <Btn type="submit" className="w-full" disabled={submitting}>
                  {submitting ? "Adding..." : "Add Rule"}
                </Btn>
              </form>
            </Panel>
          </div>
        </div>
      )}

      {/* Tab 2: Live Listening Ports */}
      {tab === "ports" && (
        <Panel title={`Live Listening Ports on This Host (${listeningPorts.length})`} icon={Network}>
          {listeningPorts.length > 0 ? (
            <Table
              head={["Port", "Process", "Bind Address", "Exposure", "Quick Firewall Action"]}
              rows={listeningPorts.map((item) => [
                <span className="font-mono font-semibold text-cyan">:{item.port}</span>,
                <span className="font-mono text-xs">
                  {item.process}
                  {item.pid ? <span className="ml-1.5 text-muted-foreground">PID {item.pid}</span> : null}
                </span>,
                <span className="font-mono text-xs text-muted-foreground">{item.address}</span>,
                <Pill tone={item.scope === "Localhost" ? "muted" : "warning"}>{item.scope}</Pill>,
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 px-2 text-xs text-success"
                    disabled={busyKey !== null}
                    onClick={() => handleQuickPortRule(item, "ALLOW")}
                  >
                    Allow
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 px-2 text-xs text-destructive"
                    disabled={busyKey !== null}
                    onClick={() => handleQuickPortRule(item, "DENY")}
                  >
                    Block
                  </Button>
                </div>,
              ])}
            />
          ) : (
            <p className="py-10 text-center text-sm text-muted-foreground">
              {loading ? "Scanning listening ports..." : "No listening TCP ports detected."}
            </p>
          )}
        </Panel>
      )}

      {/* Tab 3: macOS Application Firewall App Rules */}
      {tab === "mac_apps" && isMac && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Panel title={`macOS Application Firewall Apps (${alfApps.length})`} icon={AppWindow} className="lg:col-span-2">
            {alfApps.length > 0 ? (
              <Table
                head={["Application", "Path", "Policy", "Actions"]}
                rows={alfApps.map((app) => [
                  <span className="font-semibold">{app.name}</span>,
                  <span className="block max-w-xs truncate font-mono text-xs text-muted-foreground" title={app.path}>
                    {app.path}
                  </span>,
                  <Pill tone={app.action === "ALLOW" ? "success" : "danger"}>{app.action}</Pill>,
                  <div className="flex items-center gap-1.5">
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7 px-2 text-xs"
                      disabled={busyKey !== null}
                      onClick={() => handleMacApp(app.path, app.action === "ALLOW" ? "block" : "allow")}
                    >
                      {app.action === "ALLOW" ? "Block" : "Allow"}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 px-2 text-xs text-destructive"
                      disabled={busyKey !== null}
                      onClick={() => handleMacApp(app.path, "remove")}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>,
                ])}
              />
            ) : (
              <p className="py-10 text-center text-sm text-muted-foreground">
                No per-application rules registered in macOS Application Firewall yet. Add an app or binary on the right.
              </p>
            )}
          </Panel>

          <Panel title="Add macOS App Rule" icon={Plus}>
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                handleMacApp(macAppPath, macAppAction);
              }}
            >
              <p className="text-xs text-muted-foreground">
                Allow or block incoming connections for any macOS <code className="font-mono">.app</code> bundle or CLI binary via{" "}
                <code className="font-mono text-cyan">socketfilterfw</code>.
              </p>
              <input
                className={cn(inputCls, "font-mono text-xs")}
                placeholder="/opt/homebrew/bin/nginx or /Applications/..."
                value={macAppPath}
                onChange={(e) => setMacAppPath(e.target.value)}
                required
              />
              <select
                aria-label="App firewall action"
                className={inputCls}
                value={macAppAction}
                onChange={(e) => setMacAppAction(e.target.value as "allow" | "block")}
              >
                <option value="allow">Allow Incoming Connections</option>
                <option value="block">Block Incoming Connections</option>
              </select>
              <Btn type="submit" className="w-full" disabled={busyKey !== null}>
                Apply App Policy
              </Btn>
            </form>
          </Panel>
        </div>
      )}
    </>
  );
}
