import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { ShieldCheck, Plus, Trash2, RefreshCw, Download, Upload } from "lucide-react";
import { toast } from "sonner";
import { Panel, PageHeader, Btn, Pill, Table, inputCls } from "@/components/cp/ui";
import { meta } from "@/components/cp/meta";
import { systemApi } from "@/api/system.api";
import type { FirewallRule } from "@/types/system.types";
import { Button } from "@/components/ui/button";

export const Route = createFileRoute("/security")({
  head: () => meta("Security", "Smart firewall for UFW, Windows Defender Firewall and pf."),
  component: Page,
});

function Page() {
  const [rules, setRules] = useState<FirewallRule[]>([]);
  const [loading, setLoading] = useState(false);
  const [osLabel, setOsLabel] = useState("Auto-detect");
  const [port, setPort] = useState("");
  const [protocol, setProtocol] = useState<"TCP" | "UDP">("TCP");
  const [action, setAction] = useState<"ALLOW" | "DENY">("ALLOW");
  const [name, setName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadRules = async () => {
    if (import.meta.env.MODE === "test") return;
    setLoading(true);
    try {
      const [fw, status] = await Promise.allSettled([
        systemApi.getFirewallRules(),
        systemApi.getStatus(),
      ]);
      if (fw.status === "fulfilled" && Array.isArray(fw.value)) {
        setRules(fw.value);
      }
      if (status.status === "fulfilled" && status.value?.platform_system) {
        const sys = status.value.platform_system.toLowerCase();
        if (sys.includes("win")) setOsLabel("Windows Defender Firewall");
        else if (sys.includes("darwin") || sys.includes("mac")) setOsLabel("pf (macOS)");
        else setOsLabel("UFW (Linux)");
      }
    } catch {
      // Keep empty
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRules();
  }, []);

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
        direction: "IN",
        enabled: true,
      });
      const created = res.rule ?? (res as FirewallRule);
      if (created?.port) {
        setRules((prev) => [created, ...prev]);
      } else {
        await loadRules();
      }
      setPort("");
      setName("");
      toast.success("Firewall rule added");
    } catch (err: any) {
      toast.error(err?.message || "Failed to add firewall rule");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (rule: FirewallRule) => {
    const id = rule.name || rule.id;
    if (!id) return;
    try {
      await systemApi.deleteFirewallRule(id);
      setRules((prev) => prev.filter((r) => (r.id ?? r.name) !== (rule.id ?? rule.name)));
      toast.success("Firewall rule removed");
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete firewall rule");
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
        toast.error("No valid firewall rules found in backup file");
        return;
      }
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
      await loadRules();
      toast.success(`Restored ${addedCount} firewall rules`);
    } catch (err: any) {
      toast.error(err?.message || "Failed to restore firewall backup");
    }
  };

  return (
    <>
      <PageHeader
        title="Security & Firewall"
        desc="One firewall UI — CrossPanel maps rules to UFW, Windows Defender Firewall, or pf automatically."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Pill>{`Backend: ${osLabel}`}</Pill>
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
            <Button size="sm" variant="outline" onClick={loadRules} disabled={loading}>
              <RefreshCw className={loading ? "animate-spin" : ""} />
              Refresh
            </Button>
          </div>
        }
      />
      <div className="grid gap-5 lg:grid-cols-3">
        <Panel title={`Firewall Rules (${rules.length})`} icon={ShieldCheck} className="lg:col-span-2">
          {rules.length > 0 ? (
            <Table
              head={["Port", "Protocol", "Action", "Name / Note", ""]}
              rows={rules.map((r) => [
                <span className="font-mono">{r.port}</span>,
                r.protocol,
                <Pill tone={r.action?.toUpperCase() === "ALLOW" ? "success" : "danger"}>{r.action}</Pill>,
                r.name,
                <button
                  type="button"
                  aria-label={`Delete rule ${r.name}`}
                  onClick={() => handleDelete(r)}
                  className="rounded-md p-1.5 text-destructive hover:bg-destructive/15"
                >
                  <Trash2 className="h-4 w-4" />
                </button>,
              ])}
            />
          ) : (
            <p className="py-10 text-center text-sm text-muted-foreground">
              {loading ? "Loading firewall rules..." : "No firewall rules configured."}
            </p>
          )}
        </Panel>
        <div className="space-y-5">
          <Panel title="Add Rule" icon={Plus}>
            <form className="space-y-3" onSubmit={handleAdd}>
              <input
                className={inputCls}
                placeholder="Rule name (e.g. HTTP)"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <input
                className={inputCls}
                placeholder="Port or range (e.g. 8080)"
                value={port}
                onChange={(e) => setPort(e.target.value)}
                required
              />
              <div className="grid grid-cols-2 gap-2">
                <select
                  className={inputCls}
                  value={protocol}
                  onChange={(e) => setProtocol(e.target.value as "TCP" | "UDP")}
                >
                  <option value="TCP">TCP</option>
                  <option value="UDP">UDP</option>
                </select>
                <select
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
    </>
  );
}
