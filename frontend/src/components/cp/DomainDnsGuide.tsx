import { useState } from "react";
import { Check, CheckCircle2, Copy, Globe, RefreshCw, ShieldCheck, AlertTriangle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Pill } from "./ui";
import { cn } from "@/lib/utils";
import type { DnsSetupRecord, DomainDnsInfo } from "@/api/website.api";

type DnsProvider = "cloudflare" | "namecheap" | "other";

const MULTI_PART_TLDS = new Set([
  "co.uk", "org.uk", "ac.uk", "gov.uk",
  "com.au", "net.au", "org.au",
  "com.kh", "org.kh", "edu.kh", "gov.kh",
  "com.sg", "com.my", "com.vn", "com.br", "com.mx", "com.cn", "com.tw", "com.hk",
  "co.jp", "co.kr", "co.in", "co.nz", "co.id", "co.za", "co.th",
]);

function splitDomainLocal(domain: string): { apex: string; host: string; isSub: boolean } {
  const clean = domain.trim().toLowerCase().replace(/\.+$/, "");
  if (!clean || !clean.includes(".")) return { apex: clean || "yourdomain.com", host: "@", isSub: false };
  const parts = clean.split(".").filter(Boolean);
  if (parts.length <= 2) return { apex: clean, host: "@", isSub: false };
  const lastTwo = parts.slice(-2).join(".");
  if (MULTI_PART_TLDS.has(lastTwo)) {
    if (parts.length === 3) return { apex: clean, host: "@", isSub: false };
    return { apex: parts.slice(-3).join("."), host: parts.slice(0, -3).join("."), isSub: true };
  }
  return { apex: parts.slice(-2).join("."), host: parts.slice(0, -2).join("."), isSub: true };
}

function buildFallbackRecords(domain: string, serverIp: string): DnsSetupRecord[] {
  const clean = domain.trim().toLowerCase().replace(/\.+$/, "");
  const ip = serverIp || "YOUR_SERVER_IP";
  const { apex, host, isSub } = splitDomainLocal(clean);
  if (isSub) {
    return [
      {
        type: "A",
        host,
        fqdn: clean,
        value: ip,
        ttl: "Auto",
        recommended: true,
        note: `Points ${clean} directly to this server's IPv4 address.`,
      },
      {
        type: "CNAME",
        host,
        fqdn: clean,
        value: apex,
        ttl: "Auto",
        recommended: false,
        note: `Alternative to A record: aliases ${host} to ${apex} (make sure ${apex} A record points to ${ip}).`,
      },
    ];
  }
  const targetDomain = clean || "yourdomain.com";
  return [
    {
      type: "A",
      host: "@",
      fqdn: targetDomain,
      value: ip,
      ttl: "Auto",
      recommended: true,
      note: `Points root domain ${targetDomain} directly to this server's IPv4 address.`,
    },
    {
      type: "CNAME",
      host: "www",
      fqdn: `www.${targetDomain}`,
      value: targetDomain,
      ttl: "Auto",
      recommended: true,
      note: `Points www.${targetDomain} to your root domain ${targetDomain}.`,
    },
  ];
}

export function DomainDnsGuide({
  domain,
  dnsInfo,
  fallbackServerIp = "",
  verifying = false,
  issuingSsl = false,
  compact = false,
  onVerify,
  onIssueSsl,
}: {
  domain: string;
  dnsInfo: DomainDnsInfo | null;
  fallbackServerIp?: string;
  verifying?: boolean;
  issuingSsl?: boolean;
  compact?: boolean;
  onVerify?: () => void;
  onIssueSsl?: () => void;
}) {
  const [provider, setProvider] = useState<DnsProvider>("cloudflare");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const serverIp = dnsInfo?.server_ip || fallbackServerIp || "127.0.0.1";
  const cleanDomain = (domain || dnsInfo?.domain || "").trim().toLowerCase();
  const records: DnsSetupRecord[] =
    dnsInfo && dnsInfo.domain === cleanDomain && Array.isArray(dnsInfo.records) && dnsInfo.records.length > 0
      ? dnsInfo.records
      : buildFallbackRecords(cleanDomain, serverIp);

  const copyValue = async (key: string, label: string, value: string) => {
    try {
      await navigator.clipboard?.writeText(value);
      setCopiedKey(key);
      toast.success(`Copied ${label}: ${value}`);
      setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1800);
    } catch {
      toast.error("Failed to copy to clipboard");
    }
  };

  return (
    <div className={cn("space-y-3 rounded-xl border border-border bg-secondary/20", compact ? "p-3" : "p-4")}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Globe className="size-4 text-cyan" />
          <span className="text-xs font-semibold text-foreground">
            Point Domain DNS (Cloudflare · Namecheap · Other)
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {dnsInfo && (
            <Pill tone={dnsInfo.dns_matched ? "success" : "warning"}>
              {dnsInfo.is_local ? "Local Dev" : dnsInfo.dns_matched ? "✓ DNS Verified" : "Pending DNS"}
            </Pill>
          )}
          <button
            type="button"
            onClick={() => copyValue("server-ip", "Server IP", serverIp)}
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-2 py-1 font-mono text-[11px] text-cyan hover:border-cyan/60"
            title="Copy server IPv4 address"
          >
            <span>Server IP: {serverIp}</span>
            {copiedKey === "server-ip" ? <Check className="size-3 text-success" /> : <Copy className="size-3" />}
          </button>
        </div>
      </div>

      {/* DNS Provider Tabs */}
      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="DNS provider guide">
        {([
          { id: "cloudflare", label: "Cloudflare" },
          { id: "namecheap", label: "Namecheap" },
          { id: "other", label: "GoDaddy / Other DNS" },
        ] as const).map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={provider === item.id}
            onClick={() => setProvider(item.id)}
            className={cn(
              "rounded-lg border px-2.5 py-1 text-xs font-medium transition",
              provider === item.id
                ? "border-cyan/60 bg-cyan/15 text-cyan"
                : "border-border bg-background/60 text-muted-foreground hover:text-foreground"
            )}
          >
            {item.label}
          </button>
        ))}
      </div>

      {/* Copyable A & CNAME Records Table */}
      <div className="overflow-x-auto rounded-lg border border-border bg-background/80">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-border bg-secondary/40 text-[11px] uppercase tracking-wider text-muted-foreground">
              <th className="px-2.5 py-2">Type</th>
              <th className="px-2.5 py-2">Host / Name</th>
              <th className="px-2.5 py-2">Value / Target</th>
              <th className="px-2.5 py-2">TTL</th>
              <th className="px-2.5 py-2 text-right">Copy</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/70">
            {records.map((rec, idx) => {
              const hostKey = `host-${idx}`;
              const valKey = `val-${idx}`;
              const rowKey = `row-${idx}`;
              const fullLine = `${rec.type}\t${rec.host}\t${rec.value}\tTTL ${rec.ttl}`;
              return (
                <tr key={`${rec.type}-${rec.host}-${idx}`} className="align-top">
                  <td className="px-2.5 py-2">
                    <span
                      className={cn(
                        "inline-flex rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold",
                        rec.type === "A"
                          ? "bg-cyan/15 text-cyan"
                          : "bg-primary/15 text-primary"
                      )}
                    >
                      {rec.type}
                    </span>
                  </td>
                  <td className="px-2.5 py-2">
                    <button
                      type="button"
                      onClick={() => copyValue(hostKey, `${rec.type} Host`, rec.host)}
                      className="inline-flex items-center gap-1 rounded border border-transparent px-1 py-0.5 font-mono text-foreground hover:border-border hover:bg-secondary/60"
                      title={`Copy Host (${rec.host})`}
                    >
                      <span>{rec.host}</span>
                      {copiedKey === hostKey ? (
                        <Check className="size-3 text-success" />
                      ) : (
                        <Copy className="size-3 text-muted-foreground" />
                      )}
                    </button>
                  </td>
                  <td className="px-2.5 py-2">
                    <button
                      type="button"
                      onClick={() => copyValue(valKey, `${rec.type} Value`, rec.value)}
                      className="inline-flex items-center gap-1 break-all rounded border border-transparent px-1 py-0.5 font-mono text-cyan hover:border-border hover:bg-secondary/60"
                      title={`Copy Value (${rec.value})`}
                    >
                      <span>{rec.value}</span>
                      {copiedKey === valKey ? (
                        <Check className="size-3 text-success" />
                      ) : (
                        <Copy className="size-3 text-muted-foreground" />
                      )}
                    </button>
                    {!compact && (
                      <p className="mt-0.5 text-[11px] text-muted-foreground">{rec.note}</p>
                    )}
                  </td>
                  <td className="px-2.5 py-2 font-mono text-[11px] text-muted-foreground">
                    {provider === "namecheap" ? "Automatic" : rec.ttl}
                  </td>
                  <td className="px-2.5 py-2 text-right">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="h-7 px-2 text-[11px]"
                      onClick={() => copyValue(rowKey, `${rec.type} Record`, fullLine)}
                    >
                      {copiedKey === rowKey ? <Check className="size-3 text-success" /> : <Copy className="size-3" />}
                      Copy {rec.type}
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Provider-specific quick steps */}
      <div className="rounded-lg border border-border/70 bg-background/50 p-2.5 text-[11px] leading-relaxed text-muted-foreground">
        {provider === "cloudflare" && (
          <ol className="list-decimal space-y-1 pl-4">
            <li>Open <strong className="text-foreground">Cloudflare Dashboard</strong> → select your domain → go to <strong className="text-foreground">DNS → Records</strong>.</li>
            <li>Click <strong className="text-foreground">Add record</strong>, paste the <strong className="text-foreground">A</strong> (or <strong className="text-foreground">CNAME</strong>) Type, Name, and Target from the table above.</li>
            <li>Tip: Set Proxy status to <strong className="text-foreground">DNS only (Gray cloud)</strong> first while issuing Free SSL, then switch to <strong className="text-foreground">Proxied (Orange cloud)</strong> with SSL mode <strong className="text-foreground">Full (strict)</strong>.</li>
          </ol>
        )}
        {provider === "namecheap" && (
          <ol className="list-decimal space-y-1 pl-4">
            <li>Open <strong className="text-foreground">Namecheap → Domain List</strong> → click <strong className="text-foreground">Manage</strong> next to your domain → open <strong className="text-foreground">Advanced DNS</strong>.</li>
            <li>Under <strong className="text-foreground">Host Records</strong>, click <strong className="text-foreground">Add New Record</strong> → choose <strong className="text-foreground">A Record</strong> (or <strong className="text-foreground">CNAME Record</strong>).</li>
            <li>Paste the <strong className="text-foreground">Host</strong> (<code className="font-mono text-foreground">@</code> for root or subdomain name) and <strong className="text-foreground">Value</strong>, leave TTL on <strong className="text-foreground">Automatic</strong>, and click the green checkmark to save.</li>
          </ol>
        )}
        {provider === "other" && (
          <ol className="list-decimal space-y-1 pl-4">
            <li>Sign in to your DNS registrar (<strong className="text-foreground">GoDaddy, Porkbun, Route 53, DigitalOcean, Google Cloud DNS</strong>, etc.) and open the <strong className="text-foreground">DNS Zone Editor</strong>.</li>
            <li>Add the <strong className="text-foreground">A Record</strong> pointing to <code className="font-mono text-cyan">{serverIp}</code> (or use the <strong className="text-foreground">CNAME Record</strong> for subdomains / <code className="font-mono text-foreground">www</code>).</li>
            <li>Save your changes and wait 1–5 minutes for DNS propagation, then click <strong className="text-foreground">Verify DNS</strong> below.</li>
          </ol>
        )}
      </div>

      {/* Live DNS verification result banner */}
      {dnsInfo && dnsInfo.domain === cleanDomain && (
        <div
          className={cn(
            "flex items-start gap-2 rounded-lg border px-3 py-2 text-xs",
            dnsInfo.dns_matched
              ? "border-success/40 bg-success/10 text-success"
              : "border-warning/40 bg-warning/10 text-warning"
          )}
        >
          {dnsInfo.dns_matched ? (
            <CheckCircle2 className="mt-0.5 size-4 shrink-0" />
          ) : (
            <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          )}
          <div className="min-w-0 flex-1 space-y-0.5">
            <p className="font-medium">{dnsInfo.dns_record_hint}</p>
            {dnsInfo.resolved_ips.length > 0 && (
              <p className="font-mono text-[11px] opacity-90">
                Resolved A: {dnsInfo.resolved_ips.join(", ")}
                {dnsInfo.resolved_cnames.length > 0 ? ` · CNAME: ${dnsInfo.resolved_cnames.join(", ")}` : ""}
              </p>
            )}
          </div>
        </div>
      )}

      {(onVerify || onIssueSsl) && (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          {onVerify && (
            <Button type="button" size="sm" variant="outline" disabled={verifying || !cleanDomain} onClick={onVerify}>
              <RefreshCw className={cn("size-3.5", verifying && "animate-spin")} />
              {verifying ? "Checking DNS..." : "Verify DNS"}
            </Button>
          )}
          {onIssueSsl && (
            <Button type="button" size="sm" variant="outline" disabled={issuingSsl || !cleanDomain} onClick={onIssueSsl}>
              <ShieldCheck className="size-3.5 text-success" />
              {issuingSsl ? "Issuing SSL..." : "Issue Free SSL"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
