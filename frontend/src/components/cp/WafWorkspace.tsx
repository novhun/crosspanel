import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Ban,
  Code2,
  Copy,
  Download,
  FlaskConical,
  Globe,
  Plus,
  RefreshCw,
  ScanSearch,
  Search,
  Server,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import {
  wafApi,
  type WafConfig,
  type WafCustomRule,
  type WafEventItem,
  type WafIpRule,
  type WafNginxStatus,
  type WafOverviewResponse,
  type WafTestResult,
} from "@/api/waf.api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { PageHeader, Panel, Pill, Table, inputCls } from "@/components/cp/ui";
import { WafAttackMap } from "@/components/cp/WafAttackMap";
import { supportsWaf, wafTabs } from "@/components/cp/waf-data";
import { useCrossPanelSync } from "@/lib/sync";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

const PROTECTIONS = [
  "Defend against CC attacks",
  "Keyword blocking",
  "Block malicious scans",
  "SQL injection protection",
  "XSS protection",
];

const REGION_OPTIONS = [
  "North America",
  "Europe",
  "Asia-Pacific",
  "Local Network",
  "Other",
];

const DEFAULT_CONFIG: WafConfig = {
  enabled: true,
  mode: "Block",
  cc_limit: 120,
  block_duration: 600,
  features: Object.fromEntries(PROTECTIONS.map((name) => [name, true])),
  blocked_regions: [],
  site_states: {},
};

function TrafficChart({ data }: { data: Array<{ hour: string; allowed: number; blocked: number }> }) {
  return (
    <div className="h-64 min-w-0" role="img" aria-label="Allowed and blocked requests by hour">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="hour" tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} minTickGap={24} />
          <YAxis tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} width={44} />
          <Tooltip
            contentStyle={{
              backgroundColor: "var(--card)",
              borderColor: "var(--border)",
              borderRadius: "8px",
              fontSize: "12px",
            }}
          />
          <Line dataKey="allowed" name="Allowed" stroke="var(--chart-1)" dot={false} strokeWidth={2} isAnimationActive={false} />
          <Line dataKey="blocked" name="Blocked" stroke="var(--chart-5)" dot={false} strokeWidth={2} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function WafWorkspace() {
  const [tab, setTab] = useState<(typeof wafTabs)[number]>("Overview");
  const [overview, setOverview] = useState<WafOverviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [saving, setSaving] = useState(false);

  // Filters & modals
  const [eventType, setEventType] = useState("All");
  const [eventQuery, setEventQuery] = useState("");
  const [selectedEvent, setSelectedEvent] = useState<WafEventItem | undefined>();
  const [introOpen, setIntroOpen] = useState(false);
  const [testerOpen, setTesterOpen] = useState(false);
  const [nginxModalOpen, setNginxModalOpen] = useState(false);
  const [nginxConfigData, setNginxConfigData] = useState<{ path: string; content: string; nginx: WafNginxStatus } | null>(null);
  const [reportRange, setReportRange] = useState("Today");

  // Global form drafts
  const [modeDraft, setModeDraft] = useState<WafConfig["mode"]>("Block");
  const [limitDraft, setLimitDraft] = useState("120");
  const [durationDraft, setDurationDraft] = useState("600");

  // IP Rule form
  const [newIpAddr, setNewIpAddr] = useState("");
  const [newIpList, setNewIpList] = useState<"Blacklist" | "Whitelist">("Blacklist");
  const [newIpNote, setNewIpNote] = useState("");

  // Custom Rule form
  const [newRuleName, setNewRuleName] = useState("");
  const [newRuleField, setNewRuleField] = useState<WafCustomRule["field"]>("URL");
  const [newRuleOp, setNewRuleOp] = useState<WafCustomRule["operator"]>("Contains");
  const [newRuleValue, setNewRuleValue] = useState("");
  const [newRuleAction, setNewRuleAction] = useState<WafCustomRule["action"]>("Block");

  // Live Payload Tester state
  const [testIp, setTestIp] = useState("203.0.113.24");
  const [testSite, setTestSite] = useState("panel");
  const [testPath, setTestPath] = useState("/.env");
  const [testUa, setTestUa] = useState("sqlmap/1.7");
  const [testBody, setTestBody] = useState("");
  const [testRecord, setTestRecord] = useState(true);
  const [testResult, setTestResult] = useState<WafTestResult | null>(null);
  const [testing, setTesting] = useState(false);

  const loadOverview = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const res = await wafApi.getOverview();
      setOverview(res);
      setModeDraft(res.config.mode);
      setLimitDraft(String(res.config.cc_limit));
      setDurationDraft(String(res.config.block_duration));
    } catch {
      if (!silent) toast.error("Failed to load WAF data from backend");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useCrossPanelSync(() => {
    void loadOverview(true);
  });

  const config = overview?.config ?? DEFAULT_CONFIG;
  const summary = overview?.summary;
  const nginx = overview?.nginx;
  const sites = overview?.sites ?? [];
  const traffic = overview?.traffic ?? [];
  const events = overview?.events ?? [];
  const ipRules = overview?.ip_rules ?? [];
  const customRules = overview?.custom_rules ?? [];
  const regions = overview?.regions ?? [];
  const topIps = overview?.top_ips ?? [];
  const attackBreakdown = overview?.attack_breakdown ?? [];

  const updateConfig = async (patch: Partial<WafConfig>, successMsg = "WAF settings saved") => {
    setSaving(true);
    try {
      await wafApi.updateConfig(patch);
      toast.success(successMsg);
      await loadOverview(true);
    } catch {
      toast.error("Failed to update WAF settings");
    } finally {
      setSaving(false);
    }
  };

  const handleScanLogs = async () => {
    setScanning(true);
    try {
      const res = await wafApi.scanLogs();
      toast.success(
        `Scanned ${res.lines_scanned.toLocaleString()} lines across ${res.files_scanned.length} log files · ${res.new_threats} new threat(s) detected`,
      );
      await loadOverview(true);
    } catch {
      toast.error("Failed to scan server logs");
    } finally {
      setScanning(false);
    }
  };

  const handleClearEvents = async () => {
    const confirmed = await confirmAction({
      title: "Clear All WAF Security Events?",
      description: `Confirm permanently clearing all ${events.length} recorded WAF threat and blockade audit logs.`,
      target: `${events.length} Security Event(s)`,
      category: "Security Audit Log",
      impact: "Cleared threat telemetry cannot be recovered. Export a report first if you need records for compliance or incident review.",
      tone: "danger",
      confirmLabel: "Yes, Clear Events",
    });
    if (!confirmed) return;
    try {
      await wafApi.clearEvents();
      toast.success("WAF security event log cleared.");
      await loadOverview(true);
    } catch {
      toast.error("Failed to clear WAF events.");
    }
  };

  const handleQuickBlockIp = async (ip: string, reason = "Blocked from WAF event") => {
    const confirmed = await confirmAction({
      title: `Block IP Address ${ip}?`,
      description: `Confirm adding ${ip} to the WAF Blacklist and syncing the block rule to Nginx.`,
      target: ip,
      category: "WAF IP Enforcement",
      impact: "All future HTTP/HTTPS requests from this IP address will be immediately rejected by the Web Application Firewall.",
      tone: "danger",
      confirmLabel: "Yes, Block IP",
    });
    if (!confirmed) return;
    try {
      await wafApi.createIpRule({ address: ip, list: "Blacklist", note: reason, enabled: true });
      toast.success(`Added ${ip} to Blacklist and synced Nginx WAF configuration.`);
      await loadOverview(true);
    } catch {
      toast.error(`Could not block IP address ${ip}.`);
    }
  };

  const handleAddIpRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newIpAddr.trim()) {
      toast.error("Enter an IP address or CIDR");
      return;
    }
    try {
      await wafApi.createIpRule({
        address: newIpAddr.trim(),
        list: newIpList,
        note: newIpNote.trim(),
        enabled: true,
      });
      setNewIpAddr("");
      setNewIpNote("");
      toast.success(`Saved ${newIpList} entry`);
      await loadOverview(true);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Invalid IP / CIDR");
    }
  };

  const handleToggleIpRule = async (rule: WafIpRule, enabled: boolean) => {
    try {
      await wafApi.updateIpRule(rule.id, { enabled });
      await loadOverview(true);
    } catch {
      toast.error("Failed to update IP rule");
    }
  };

  const handleDeleteIpRule = async (ruleId: number) => {
    const targetRule = ipRules.find((r) => r.id === ruleId);
    const confirmed = await confirmAction({
      title: "Delete WAF IP Access Rule?",
      description: `Confirm permanently removing ${targetRule?.address ?? `rule #${ruleId}`} from the WAF ${targetRule?.list ?? "access"} list.`,
      target: targetRule ? `${targetRule.address} (${targetRule.list})` : `IP Rule #${ruleId}`,
      category: "WAF Rule Deletion",
      impact: "Nginx WAF configuration will be updated immediately. Previously blocked or whitelisted traffic from this IP/CIDR will follow default rules.",
      tone: "danger",
      confirmLabel: "Yes, Delete Rule",
    });
    if (!confirmed) return;
    try {
      await wafApi.deleteIpRule(ruleId);
      toast.success("WAF IP rule deleted and configuration synced.");
      await loadOverview(true);
    } catch {
      toast.error("Failed to delete IP rule.");
    }
  };

  const handleAddCustomRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRuleName.trim() || !newRuleValue.trim()) {
      toast.error("Rule name and match pattern are required");
      return;
    }
    try {
      await wafApi.createCustomRule({
        name: newRuleName.trim(),
        field: newRuleField,
        operator: newRuleOp,
        value: newRuleValue.trim(),
        action: newRuleAction,
        enabled: true,
      });
      setNewRuleName("");
      setNewRuleValue("");
      toast.success("Custom WAF rule created & synced to Nginx config");
      await loadOverview(true);
    } catch {
      toast.error("Failed to create custom rule");
    }
  };

  const handleToggleCustomRule = async (rule: WafCustomRule, enabled: boolean) => {
    try {
      await wafApi.updateCustomRule(rule.id, { enabled });
      await loadOverview(true);
    } catch {
      toast.error("Failed to toggle rule");
    }
  };

  const handleDeleteCustomRule = async (ruleId: number) => {
    const targetRule = customRules.find((r) => r.id === ruleId);
    const confirmed = await confirmAction({
      title: `Delete Custom WAF Rule${targetRule ? ` "${targetRule.name}"` : ""}?`,
      description: "Confirm permanently removing this custom WAF inspection rule from your security policy.",
      target: targetRule ? `${targetRule.name} (${targetRule.field} ${targetRule.operator})` : `Custom Rule #${ruleId}`,
      category: "WAF Rule Deletion",
      impact: "Traffic matching this rule will no longer be blocked, challenged, or logged by this custom policy.",
      tone: "danger",
      confirmLabel: "Yes, Delete Rule",
    });
    if (!confirmed) return;
    try {
      await wafApi.deleteCustomRule(ruleId);
      toast.success("Custom WAF rule removed and configuration synced.");
      await loadOverview(true);
    } catch {
      toast.error("Failed to delete custom rule.");
    }
  };

  const handleRunPayloadTest = async (e: React.FormEvent) => {
    e.preventDefault();
    setTesting(true);
    try {
      const res = await wafApi.testPayload({
        ip: testIp.trim() || "203.0.113.24",
        site: testSite.trim() || "panel",
        path: testPath.trim() || "/",
        user_agent: testUa,
        body: testBody,
        record_event: testRecord,
      });
      setTestResult(res);
      if (res.recorded_event) {
        await loadOverview(true);
      }
    } catch {
      toast.error("Failed to evaluate payload against WAF");
    } finally {
      setTesting(false);
    }
  };

  const openNginxConfig = async () => {
    setNginxModalOpen(true);
    try {
      const data = await wafApi.getNginxConfig();
      setNginxConfigData(data);
    } catch {
      toast.error("Failed to load Nginx WAF configuration");
    }
  };

  const availableEventTypes = useMemo(() => {
    const types = Array.from(new Set(events.map((e) => e.type))).sort();
    return ["All", ...types];
  }, [events]);

  const filteredEvents = useMemo(() => {
    const q = eventQuery.trim().toLowerCase();
    return events.filter(
      (item) =>
        (eventType === "All" || item.type === eventType) &&
        (!q ||
          item.ip.toLowerCase().includes(q) ||
          item.site.toLowerCase().includes(q) ||
          item.path.toLowerCase().includes(q) ||
          item.type.toLowerCase().includes(q) ||
          (item.rule ?? "").toLowerCase().includes(q)),
    );
  }, [events, eventType, eventQuery]);

  const eventRows = filteredEvents.map((item) => [
    <span className="font-mono text-xs text-muted-foreground">{item.time}</span>,
    <span className="font-mono text-xs">{item.ip}</span>,
    <span className="break-all text-xs">{item.site}</span>,
    <span className="text-xs font-medium">{item.type}</span>,
    <Pill tone={item.action === "Blocked" || item.action === "Rate limited" ? "danger" : item.action === "Challenged" ? "warning" : "primary"}>
      {item.action}
    </Pill>,
    <div className="flex items-center justify-end gap-1">
      <Button variant="ghost" size="sm" onClick={() => void handleQuickBlockIp(item.ip, `Auto-blocked: ${item.type}`)} title="Add IP to Blacklist">
        <Ban className="h-3.5 w-3.5 text-destructive" />
      </Button>
      <Button variant="ghost" size="sm" onClick={() => setSelectedEvent(item)}>
        Details
      </Button>
    </div>,
  ]);

  function exportReport(format: "txt" | "json") {
    const payload =
      format === "json"
        ? JSON.stringify({ generated_at: new Date().toISOString(), period: reportRange, summary, attack_breakdown: attackBreakdown, events }, null, 2)
        : [
            `CrossPanel WAF Security Report (${reportRange})`,
            `Generated: ${new Date().toLocaleString()}`,
            `Requests: ${summary?.requests_today ?? 0} | Blocked: ${summary?.blocked_today ?? 0} | Block Rate: ${summary?.block_rate ?? 0}%`,
            "",
            ...events.map((item) => `[${item.time}] ${item.ip} (${item.region}) ${item.site} ${item.path} -> ${item.type} [${item.action}]`),
          ].join("\n");
    const url = URL.createObjectURL(new Blob([payload], { type: format === "json" ? "application/json" : "text/plain" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `crosspanel-waf-report.${format}`;
    anchor.click();
    URL.revokeObjectURL(url);
    toast.success(`Exported crosspanel-waf-report.${format}`);
  }

  const maxRegionCount = Math.max(1, ...regions.map((r) => r.count));

  return (
    <>
      <PageHeader
        title="Web Application Firewall"
        desc="Live Nginx & Panel WAF · Real log scanning, IP blacklist/whitelist, custom rules & payload tester"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="default" size="sm" onClick={handleScanLogs} disabled={scanning}>
              <ScanSearch className={`h-4 w-4 ${scanning ? "animate-pulse" : ""}`} />
              {scanning ? "Scanning..." : "Scan Logs"}
            </Button>
            <Button variant="outline" size="sm" onClick={() => setTesterOpen(true)}>
              <FlaskConical className="h-4 w-4" />
              Test Payload
            </Button>
            <Button variant="outline" size="sm" onClick={openNginxConfig}>
              <Code2 className="h-4 w-4" />
              Nginx Config
            </Button>
            <Button variant="outline" size="sm" onClick={() => void loadOverview()} disabled={loading}>
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </Button>
            <Button variant="outline" size="sm" onClick={() => setIntroOpen(true)}>
              Guide
            </Button>
          </div>
        }
      />

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3.5">
        <div className="flex flex-wrap items-center gap-3">
          {config.enabled ? (
            <ShieldCheck className="h-5 w-5 text-success" />
          ) : (
            <ShieldAlert className="h-5 w-5 text-destructive" />
          )}
          <span className="text-sm font-semibold">Protection Status</span>
          <Pill tone={config.enabled ? "success" : "danger"}>{config.enabled ? "Enabled" : "Disabled"}</Pill>
          <Pill tone="primary">Mode: {config.mode}</Pill>
          {nginx && (
            <Pill tone={nginx.running ? "success" : nginx.installed ? "warning" : "muted"}>
              <Server className="mr-1 inline h-3 w-3" />
              {nginx.running ? `Nginx Running (${nginx.version})` : nginx.installed ? `Nginx Stopped (${nginx.version})` : "Nginx Not Installed"}
            </Pill>
          )}
          {summary?.last_scan && (
            <span className="text-xs text-muted-foreground">
              Last scan: {new Date(summary.last_scan).toLocaleTimeString()} ({summary.lines_scanned.toLocaleString()} lines / {summary.files_scanned_count} files)
            </span>
          )}
        </div>
        <Switch
          aria-label="Enable WAF"
          checked={config.enabled}
          disabled={saving}
          onCheckedChange={async (checked) => {
            const confirmed = await confirmAction({
              title: checked ? "Enable Web Application Firewall?" : "Disable Web Application Firewall?",
              description: checked
                ? "Confirm activating global WAF request filtering across all protected Nginx websites."
                : "Confirm disabling global Web Application Firewall protection across this server.",
              target: "Global WAF Engine",
              category: "WAF Security Policy",
              impact: checked
                ? "Malicious requests matching active SQLi, XSS, CC, and custom rules will be inspected and enforced."
                : "SECURITY WARNING: Disabling WAF leaves hosted websites unprotected against SQL injection, XSS, and automated attack probes.",
              tone: checked ? "info" : "danger",
              confirmLabel: checked ? "Yes, Enable WAF" : "Yes, Disable WAF",
            });
            if (!confirmed) return;
            void updateConfig({ enabled: checked }, checked ? "WAF protection enabled." : "WAF protection disabled.");
          }}
        />
      </div>

      <div className="mb-6 flex flex-wrap gap-2" role="tablist" aria-label="WAF views">
        {wafTabs.map((name) => (
          <Button
            key={name}
            role="tab"
            aria-selected={tab === name}
            variant={tab === name ? "default" : "outline"}
            size="sm"
            onClick={() => setTab(name)}
          >
            {name}
          </Button>
        ))}
      </div>

      {tab === "Overview" && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 xl:grid-cols-4">
            {[
              { label: "Requests Inspected", value: (summary?.requests_today ?? 0).toLocaleString(), sub: `${(summary?.allowed_today ?? 0).toLocaleString()} allowed`, color: "text-cyan" },
              { label: "Blocked / Flagged", value: (summary?.blocked_today ?? 0).toLocaleString(), sub: `${summary?.total_events ?? 0} stored events`, color: "text-destructive" },
              { label: "Protected Sites", value: String(summary?.nginx_websites ?? 0), sub: `${summary?.total_websites ?? 0} total domains`, color: "text-success" },
              { label: "Block Rate", value: `${summary?.block_rate ?? 0}%`, sub: `${summary?.active_custom_rules ?? 0} custom · ${summary?.blacklisted_ips ?? 0} blocked IPs`, color: "text-warning" },
            ].map((item) => (
              <article key={item.label} className="rounded-lg border border-border bg-card p-4">
                <p className="mb-1 text-xs text-muted-foreground">{item.label}</p>
                <p className={`font-mono text-2xl font-semibold ${item.color}`}>{item.value}</p>
                <p className="mt-1 text-[11px] text-muted-foreground">{item.sub}</p>
              </article>
            ))}
          </div>

          <div className="grid gap-6 xl:grid-cols-[2fr_1fr]">
            <Panel className="min-w-0 p-5">
              <div className="mb-4 flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-base font-semibold">
                  <Activity className="h-4 w-4 text-cyan" />
                  24h Request Traffic
                </h2>
                <div className="flex gap-4 text-xs">
                  <span className="text-chart-1">● Allowed</span>
                  <span className="text-chart-5">● Blocked</span>
                </div>
              </div>
              <TrafficChart data={traffic} />
            </Panel>

            <Panel className="p-5">
              <h2 className="mb-3 text-base font-semibold">Protection Modules</h2>
              <div className="divide-y divide-border">
                {PROTECTIONS.map((name) => (
                  <div key={name} className="flex items-center justify-between gap-3 py-3">
                    <span className="text-sm">{name}</span>
                    <Switch
                      aria-label={name}
                      checked={Boolean(config.features[name])}
                      disabled={saving}
                      onCheckedChange={async (value) => {
                        const confirmed = await confirmAction({
                          title: `${value ? "Enable" : "Disable"} "${name}"?`,
                          description: `Confirm ${value ? "activating" : "disabling"} the "${name}" WAF security protection module.`,
                          target: name,
                          category: "WAF Module Policy",
                          impact: value
                            ? "Requests violating this protection signature will be inspected by the WAF engine."
                            : "Disabling this module reduces automated protection against this class of web attack.",
                          tone: value ? "info" : "warning",
                          confirmLabel: value ? "Yes, Enable Module" : "Yes, Disable Module",
                        });
                        if (!confirmed) return;
                        void updateConfig(
                          { features: { ...config.features, [name]: value } },
                          `${name} ${value ? "enabled" : "disabled"}.`,
                        );
                      }}
                    />
                  </div>
                ))}
              </div>
            </Panel>
          </div>

          <div className="mt-7">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base font-semibold">Recent Security Events ({events.length})</h2>
              <Button variant="outline" size="sm" onClick={() => setTab("Blockade")}>
                View All Events
              </Button>
            </div>
            {eventRows.length > 0 ? (
              <Table head={["Time", "IP", "Website", "Type", "Action", ""]} rows={eventRows.slice(0, 15)} />
            ) : (
              <Panel className="py-10 text-center text-sm text-muted-foreground">
                No security events recorded yet. Click <strong>Scan Logs</strong> to inspect live server/panel logs or <strong>Test Payload</strong> to verify rules.
              </Panel>
            )}
          </div>
        </>
      )}

      {tab === "Website" && (
        <div className="space-y-3">
          {sites.map((site) => {
            const supported = supportsWaf(site.server);
            return (
              <article key={site.name} className="rounded-lg border border-border bg-card p-5">
                <div className="flex flex-wrap items-center gap-3">
                  <Globe className="h-5 w-5 text-cyan" />
                  <h2 className="min-w-0 flex-1 break-all text-sm font-semibold">{site.name}</h2>
                  <Pill tone="muted">{site.source}</Pill>
                  <Pill tone={supported ? "primary" : "warning"}>{site.server}</Pill>
                  <Switch
                    aria-label={`Protect ${site.name}`}
                    disabled={!supported || saving}
                    checked={supported && site.protected}
                    onCheckedChange={async (value) => {
                      const confirmed = await confirmAction({
                        title: `${value ? "Enable" : "Disable"} WAF for ${site.name}?`,
                        description: `Confirm ${value ? "enabling" : "disabling"} Web Application Firewall inspection for "${site.name}".`,
                        target: site.name,
                        category: "Site Security Policy",
                        impact: value
                          ? "Incoming HTTP/HTTPS traffic to this site will be protected by active WAF rules."
                          : "Disabling WAF for this website leaves it exposed to direct web exploits.",
                        tone: value ? "info" : "warning",
                        confirmLabel: value ? "Yes, Protect Site" : "Yes, Disable Protection",
                      });
                      if (!confirmed) return;
                      void updateConfig(
                        { site_states: { ...config.site_states, [site.name]: value } },
                        `WAF ${value ? "enabled" : "disabled"} for ${site.name}.`,
                      );
                    }}
                  />
                </div>
                <div className="mt-3 flex flex-wrap gap-5 text-xs text-muted-foreground">
                  <span>Status: {site.status}</span>
                  <span>{site.requests.toLocaleString()} requests</span>
                  <span>{site.blocked} blocks</span>
                  <span>{supported ? (site.protected ? "Protection active" : "Protection disabled") : "Unsupported · Nginx only"}</span>
                </div>
              </article>
            );
          })}
          {sites.length === 0 && (
            <Panel className="py-12 text-center text-sm text-muted-foreground">
              No websites, tunnels, or deployed apps found in CrossPanel yet. Add a website or tunnel to manage per-site WAF protection.
            </Panel>
          )}
        </div>
      )}

      {tab === "Blockade" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">Blocked & Flagged Requests ({filteredEvents.length})</h2>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <input
                  value={eventQuery}
                  onChange={(e) => setEventQuery(e.target.value)}
                  placeholder="Filter IP, path, rule..."
                  className={`${inputCls} w-52 pl-8`}
                />
              </div>
              <select
                aria-label="Attack type"
                className={`${inputCls} w-auto`}
                value={eventType}
                onChange={(e) => setEventType(e.target.value)}
              >
                {availableEventTypes.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
              <Button variant="outline" size="sm" onClick={handleClearEvents} disabled={events.length === 0}>
                <Trash2 className="h-3.5 w-3.5" />
                Clear Events
              </Button>
            </div>
          </div>
          {eventRows.length > 0 ? (
            <Table head={["Time", "IP", "Website", "Type", "Action", ""]} rows={eventRows} />
          ) : (
            <Panel className="py-12 text-center text-sm text-muted-foreground">
              No matching security events. Run <strong>Scan Logs</strong> or <strong>Test Payload</strong>.
            </Panel>
          )}
        </div>
      )}

      {tab === "Black/White List" && (
        <div className="space-y-5">
          <Panel className="p-5">
            <h2 className="mb-3 text-base font-semibold">Add IP or CIDR Rule</h2>
            <form onSubmit={handleAddIpRule} className="grid gap-3 md:grid-cols-[1.2fr_0.8fr_1.5fr_auto]">
              <input
                className={inputCls}
                placeholder="IP or CIDR (e.g. 203.0.113.0/24)"
                value={newIpAddr}
                onChange={(e) => setNewIpAddr(e.target.value)}
                required
              />
              <select
                className={inputCls}
                value={newIpList}
                onChange={(e) => setNewIpList(e.target.value as "Blacklist" | "Whitelist")}
              >
                <option value="Blacklist">Blacklist</option>
                <option value="Whitelist">Whitelist</option>
              </select>
              <input
                className={inputCls}
                placeholder="Note (e.g. Office VPN or brute-force scanner)"
                value={newIpNote}
                onChange={(e) => setNewIpNote(e.target.value)}
              />
              <Button type="submit">
                <Plus className="h-4 w-4" />
                Add Entry
              </Button>
            </form>
          </Panel>

          <Table
            head={["IP / CIDR", "List", "Note", "Status", ""]}
            rows={ipRules.map((rule) => [
              <span className="font-mono text-xs font-medium">{rule.address}</span>,
              <Pill tone={rule.list === "Whitelist" ? "success" : "danger"}>{rule.list}</Pill>,
              <span className="text-xs text-muted-foreground">{rule.note || "—"}</span>,
              <Switch
                aria-label={`Toggle ${rule.address}`}
                checked={rule.enabled}
                onCheckedChange={(v) => void handleToggleIpRule(rule, v)}
              />,
              <Button variant="ghost" size="sm" onClick={() => void handleDeleteIpRule(rule.id)}>
                <Trash2 className="h-3.5 w-3.5 text-destructive" />
              </Button>,
            ])}
          />
        </div>
      )}

      {tab === "Region" && (
        <Panel className="p-5">
          <div className="mb-4">
            <h2 className="text-base font-semibold">Geographic Access Policy</h2>
            <p className="text-xs text-muted-foreground">Block traffic from specific IP geographic regions (persisted & enforced by WAF evaluator).</p>
          </div>
          <div className="divide-y divide-border">
            {REGION_OPTIONS.map((region) => {
              const blocked = config.blocked_regions.includes(region);
              return (
                <div key={region} className="flex items-center justify-between py-3.5">
                  <span className="text-sm font-medium">{region}</span>
                  <label className="flex items-center gap-3 text-xs text-muted-foreground">
                    <span>{blocked ? "Blocked" : "Allowed"}</span>
                    <Switch
                      aria-label={`Block ${region}`}
                      checked={blocked}
                      disabled={saving}
                      onCheckedChange={async (checked) => {
                        const confirmed = await confirmAction({
                          title: `${checked ? "Block" : "Allow"} Traffic from ${region}?`,
                          description: `Confirm ${checked ? "blocking" : "allowing"} HTTP requests originating from "${region}".`,
                          target: region,
                          category: "Geo-IP Security Policy",
                          impact: checked
                            ? "Legitimate visitors and monitoring services from this geographic region will be denied access."
                            : "Requests originating from this geographic region will be permitted again.",
                          tone: checked ? "warning" : "info",
                          confirmLabel: checked ? "Yes, Block Region" : "Yes, Allow Region",
                        });
                        if (!confirmed) return;
                        const next = checked
                          ? Array.from(new Set([...config.blocked_regions, region]))
                          : config.blocked_regions.filter((r) => r !== region);
                        void updateConfig({ blocked_regions: next }, `${region} traffic ${checked ? "blocked" : "allowed"}.`);
                      }}
                    />
                  </label>
                </div>
              );
            })}
          </div>
        </Panel>
      )}

      {tab === "Traffic" && (
        <Panel className="p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">24-Hour Request Volume</h2>
              <p className="text-xs text-muted-foreground">Live hourly counts aggregated from scanned access logs and WAF events.</p>
            </div>
            <div className="flex flex-wrap gap-4 text-xs font-medium">
              <span className="text-cyan">Allowed: {(summary?.allowed_today ?? 0).toLocaleString()}</span>
              <span className="text-destructive">Blocked: {(summary?.blocked_today ?? 0).toLocaleString()}</span>
              <span className="text-muted-foreground">Total: {(summary?.requests_today ?? 0).toLocaleString()}</span>
            </div>
          </div>
          <TrafficChart data={traffic} />
        </Panel>
      )}

      {tab === "Custom Rules" && (
        <div className="space-y-5">
          <Panel className="p-5">
            <h2 className="mb-3 text-base font-semibold">Create Custom WAF Rule</h2>
            <form onSubmit={handleAddCustomRule} className="grid gap-3 md:grid-cols-2 lg:grid-cols-[1.2fr_0.8fr_0.8fr_1.4fr_0.8fr_auto]">
              <input
                className={inputCls}
                placeholder="Rule name"
                value={newRuleName}
                onChange={(e) => setNewRuleName(e.target.value)}
                required
              />
              <select
                className={inputCls}
                value={newRuleField}
                onChange={(e) => setNewRuleField(e.target.value as WafCustomRule["field"])}
              >
                <option value="URL">URL</option>
                <option value="User-Agent">User-Agent</option>
                <option value="Body">Body</option>
                <option value="Header">Header</option>
              </select>
              <select
                className={inputCls}
                value={newRuleOp}
                onChange={(e) => setNewRuleOp(e.target.value as WafCustomRule["operator"])}
              >
                <option value="Contains">Contains</option>
                <option value="Equals">Equals</option>
                <option value="Regex">Regex</option>
              </select>
              <input
                className={inputCls}
                placeholder="Keyword or regex pattern"
                value={newRuleValue}
                onChange={(e) => setNewRuleValue(e.target.value)}
                required
              />
              <select
                className={inputCls}
                value={newRuleAction}
                onChange={(e) => setNewRuleAction(e.target.value as WafCustomRule["action"])}
              >
                <option value="Block">Block</option>
                <option value="Challenge">Challenge</option>
                <option value="Log only">Log only</option>
              </select>
              <Button type="submit">
                <Plus className="h-4 w-4" />
                Add Rule
              </Button>
            </form>
          </Panel>

          <Table
            head={["Rule Name", "Condition", "Action", "Enabled", ""]}
            rows={customRules.map((rule) => [
              <span className="text-xs font-semibold">{rule.name}</span>,
              <span className="font-mono text-xs text-muted-foreground">
                {rule.field} {rule.operator} "{rule.value}"
              </span>,
              <Pill tone={rule.action === "Block" ? "danger" : rule.action === "Challenge" ? "warning" : "primary"}>
                {rule.action}
              </Pill>,
              <Switch
                aria-label={`Toggle ${rule.name}`}
                checked={rule.enabled}
                onCheckedChange={(v) => void handleToggleCustomRule(rule, v)}
              />,
              <Button variant="ghost" size="sm" onClick={() => void handleDeleteCustomRule(rule.id)}>
                <Trash2 className="h-3.5 w-3.5 text-destructive" />
              </Button>,
            ])}
          />
        </div>
      )}

      {tab === "Attack Map" && (
        <div className="space-y-6">
          <Panel className="p-5">
            <WafAttackMap
              points={overview?.map_points ?? []}
              serverLocation={overview?.server_location}
              totalBlocked={summary?.blocked_today ?? 0}
              onBlockIp={(ip, reason) => void handleQuickBlockIp(ip, reason)}
            />
          </Panel>

          <div className="grid gap-6 lg:grid-cols-2">
            <Panel className="p-5">
              <h2 className="mb-3 text-base font-semibold">Attack Origins</h2>
              {regions.length > 0 ? (
                regions.map((region) => (
                  <div key={region.name} className="border-b border-border py-3 last:border-b-0">
                    <div className="mb-1.5 flex justify-between text-xs">
                      <span className="font-medium">{region.name}</span>
                      <span className="font-mono text-destructive">{region.count}</span>
                    </div>
                    <progress
                      className="h-1.5 w-full [&::-moz-progress-bar]:bg-destructive [&::-webkit-progress-bar]:bg-secondary [&::-webkit-progress-value]:bg-destructive"
                      value={region.count}
                      max={maxRegionCount}
                      aria-label={`${region.name} attack share`}
                    />
                  </div>
                ))
              ) : (
                <p className="py-6 text-center text-xs text-muted-foreground">No origin events recorded yet. Click Scan Logs or Test Payload to populate the map.</p>
              )}
            </Panel>

            <Panel className="p-5">
              <h2 className="mb-3 text-base font-semibold">Top Offending IPs</h2>
              {topIps.length > 0 ? (
                <div className="divide-y divide-border">
                  {topIps.map((item) => (
                    <div key={item.ip} className="flex items-center justify-between gap-2 py-2.5 text-xs">
                      <div>
                        <span className="font-mono font-medium">{item.ip}</span>
                        <span className="ml-2 text-muted-foreground">({item.region})</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Pill tone="danger">{item.count} hits</Pill>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => void handleQuickBlockIp(item.ip, "Blocked from Top Offending IPs")}
                        >
                          Block IP
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="py-6 text-center text-xs text-muted-foreground">No offending IPs recorded yet.</p>
              )}
            </Panel>
          </div>
        </div>
      )}

      {tab === "Report" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">Period</span>
              <select className={`${inputCls} w-auto`} value={reportRange} onChange={(e) => setReportRange(e.target.value)}>
                {["Today", "Last 7 days", "Last 30 days"].map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" onClick={() => exportReport("txt")}>
                <Download className="h-4 w-4" />
                Export TXT
              </Button>
              <Button variant="outline" size="sm" onClick={() => exportReport("json")}>
                <Download className="h-4 w-4" />
                Export JSON
              </Button>
            </div>
          </div>

          {attackBreakdown.length > 0 ? (
            <Table
              head={["Attack Type", "Events", "Configured Action"]}
              rows={attackBreakdown.map((row) => [row.type, <span className="font-mono">{row.count}</span>, <Pill tone="danger">{row.action}</Pill>])}
            />
          ) : (
            <Panel className="py-10 text-center text-sm text-muted-foreground">
              No threats recorded for {reportRange}. Run <strong>Scan Logs</strong> to analyze live server traffic.
            </Panel>
          )}
        </div>
      )}

      {tab === "Global" && (
        <Panel className="max-w-2xl p-6">
          <h2 className="mb-1 text-base font-semibold">Global WAF Defaults</h2>
          <p className="mb-5 text-xs text-muted-foreground">Saved directly to CrossPanel database and synced to Nginx WAF config.</p>
          <form
            className="space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              void updateConfig(
                {
                  mode: modeDraft,
                  cc_limit: Math.max(1, Number(limitDraft) || 120),
                  block_duration: Math.max(1, Number(durationDraft) || 600),
                },
                "Global WAF configuration saved",
              );
            }}
          >
            <label className="block space-y-1.5 text-sm">
              <span>Protection mode</span>
              <select
                className={inputCls}
                value={modeDraft}
                onChange={(e) => setModeDraft(e.target.value as WafConfig["mode"])}
              >
                <option value="Block">Block</option>
                <option value="Monitor only">Monitor only</option>
                <option value="Challenge">Challenge</option>
              </select>
            </label>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>CC limit (req / min / IP)</span>
                <input
                  className={inputCls}
                  type="number"
                  min={1}
                  required
                  value={limitDraft}
                  onChange={(e) => setLimitDraft(e.target.value)}
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Block duration (seconds)</span>
                <input
                  className={inputCls}
                  type="number"
                  min={1}
                  required
                  value={durationDraft}
                  onChange={(e) => setDurationDraft(e.target.value)}
                />
              </label>
            </div>

            <div className="divide-y divide-border rounded-lg border border-border px-4">
              {PROTECTIONS.map((name) => (
                <label key={name} className="flex items-center justify-between gap-3 py-3 text-sm">
                  <span>{name}</span>
                  <Switch
                    checked={Boolean(config.features[name])}
                    onCheckedChange={(value) =>
                      void updateConfig({ features: { ...config.features, [name]: value } }, `${name} updated`)
                    }
                  />
                </label>
              ))}
            </div>

            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={saving}>
                <Settings2 className="h-4 w-4" />
                Save Global Settings
              </Button>
              <Button type="button" variant="outline" onClick={openNginxConfig}>
                <Code2 className="h-4 w-4" />
                Inspect Nginx Config
              </Button>
            </div>
          </form>
        </Panel>
      )}

      {/* Event Details Dialog */}
      <Dialog open={selectedEvent !== undefined} onOpenChange={(open) => !open && setSelectedEvent(undefined)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Security Event Details</DialogTitle>
            <DialogDescription>Real inspected WAF event metadata</DialogDescription>
          </DialogHeader>
          {selectedEvent && (
            <div className="space-y-4">
              <dl className="space-y-2.5 text-sm">
                {(
                  [
                    ["Time", selectedEvent.time],
                    ["Source IP", selectedEvent.ip],
                    ["Region", selectedEvent.region],
                    ["Website", selectedEvent.site],
                    ["Path", selectedEvent.path],
                    ["Threat Type", selectedEvent.type],
                    ["Action", selectedEvent.action],
                    ["Matched Rule", selectedEvent.rule || "—"],
                    ["User-Agent", selectedEvent.user_agent || "—"],
                    ["Log Source", selectedEvent.source || "live"],
                  ] as const
                ).map(([label, val]) => (
                  <div key={label} className="flex flex-wrap justify-between gap-2 border-b border-border/60 pb-1.5">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="break-all font-mono text-xs">{val}</dd>
                  </div>
                ))}
              </dl>
              <div className="flex justify-end gap-2">
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={() => {
                    void handleQuickBlockIp(selectedEvent.ip, `Blocked from event #${selectedEvent.id}`);
                    setSelectedEvent(undefined);
                  }}
                >
                  <Ban className="h-4 w-4" />
                  Blacklist {selectedEvent.ip}
                </Button>
                <Button variant="outline" size="sm" onClick={() => setSelectedEvent(undefined)}>
                  Close
                </Button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Live Payload Tester Dialog */}
      <Dialog open={testerOpen} onOpenChange={setTesterOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <FlaskConical className="h-4 w-4 text-cyan" />
              Live WAF Rule & Payload Tester
            </DialogTitle>
            <DialogDescription>
              Test any IP, URL, User-Agent, or body against your active WAF rules, IP lists, and built-in signatures.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleRunPayloadTest} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1 text-xs">
                <span className="text-muted-foreground">Source IP</span>
                <input className={inputCls} value={testIp} onChange={(e) => setTestIp(e.target.value)} />
              </label>
              <label className="block space-y-1 text-xs">
                <span className="text-muted-foreground">Target Site</span>
                <input className={inputCls} value={testSite} onChange={(e) => setTestSite(e.target.value)} />
              </label>
            </div>
            <label className="block space-y-1 text-xs">
              <span className="text-muted-foreground">Request Path / Query</span>
              <input className={inputCls} value={testPath} onChange={(e) => setTestPath(e.target.value)} placeholder="/?id=1 UNION SELECT 1,2,3" />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-muted-foreground">User-Agent</span>
              <input className={inputCls} value={testUa} onChange={(e) => setTestUa(e.target.value)} />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-muted-foreground">Request Body (optional)</span>
              <input className={inputCls} value={testBody} onChange={(e) => setTestBody(e.target.value)} placeholder="<script>alert(1)</script>" />
            </label>
            <label className="flex items-center justify-between rounded-md border border-border px-3 py-2 text-xs">
              <span>Record matched threat into WAF Events</span>
              <Switch checked={testRecord} onCheckedChange={setTestRecord} />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={testing}>
                {testing ? "Evaluating..." : "Run WAF Check"}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setTestPath("/search?q=' OR 1=1 UNION SELECT password FROM users--");
                  setTestUa("Mozilla/5.0");
                }}
              >
                SQLi Preset
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setTestPath("/comment");
                  setTestBody("<script>document.cookie</script>");
                  setTestUa("Mozilla/5.0");
                }}
              >
                XSS Preset
              </Button>
            </div>
          </form>

          {testResult && (
            <div className="mt-2 rounded-lg border border-border bg-secondary/40 p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold">Verdict</span>
                <Pill tone={testResult.verdict.matched ? "danger" : "success"}>{testResult.verdict.action}</Pill>
              </div>
              <p className="mt-2 text-muted-foreground">
                Type: <strong className="text-foreground">{testResult.verdict.type}</strong> · Rule:{" "}
                <span className="font-mono text-foreground">{testResult.verdict.rule}</span>
              </p>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Nginx WAF Config Viewer Dialog */}
      <Dialog open={nginxModalOpen} onOpenChange={setNginxModalOpen}>
        <DialogContent className="flex max-h-[88dvh] max-w-3xl flex-col">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Code2 className="h-4 w-4 text-cyan" />
              Generated Nginx WAF Configuration
            </DialogTitle>
            <DialogDescription>
              {nginxConfigData ? `Saved at ${nginxConfigData.path}` : "Loading Nginx include config..."}
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center justify-between gap-2">
            {nginxConfigData?.nginx && (
              <Pill tone={nginxConfigData.nginx.config_ok ? "success" : "muted"}>
                {nginxConfigData.nginx.config_ok === true
                  ? "nginx -t passed"
                  : nginxConfigData.nginx.installed
                    ? nginxConfigData.nginx.version
                    : "Nginx not installed locally"}
              </Pill>
            )}
            <Button
              size="sm"
              variant="outline"
              disabled={!nginxConfigData}
              onClick={async () => {
                if (!nginxConfigData) return;
                await navigator.clipboard.writeText(nginxConfigData.content);
                toast.success("Nginx WAF config copied");
              }}
            >
              <Copy className="h-3.5 w-3.5" />
              Copy Config
            </Button>
          </div>
          <pre className="min-h-[260px] flex-1 overflow-auto rounded-lg border border-border bg-secondary/70 p-4 font-mono text-xs leading-5">
            {nginxConfigData?.content ?? "Loading..."}
          </pre>
        </DialogContent>
      </Dialog>

      {/* Guide Dialog */}
      <Dialog open={introOpen} onOpenChange={setIntroOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>CrossPanel WAF Architecture</DialogTitle>
            <DialogDescription>Real-time log scanner, rule engine, and Nginx include generator</DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-2 text-sm font-medium">
            <Server className="h-4 w-4 text-cyan" />
            Nginx + Panel Security Protection
          </div>
          <ul className="space-y-2.5 text-sm">
            {[
              ...PROTECTIONS,
              "Persistent IP/CIDR Blacklist & Whitelist",
              "Custom URL / User-Agent / Body / Header Rules",
              "Live Server & Panel Log Threat Scanner",
              "Auto-generated Nginx crosspanel-waf.conf include",
            ].map((name) => (
              <li key={name} className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-success" />
                {name}
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
    </>
  );
}
