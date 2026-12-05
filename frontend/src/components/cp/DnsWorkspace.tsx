import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "@tanstack/react-router";
import {
  AlertCircle,
  CheckCircle2,
  Cloud,
  Copy,
  Download,
  Globe,
  HardDrive,
  Loader2,
  Network,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Server,
  Shield,
  Terminal,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { Btn, PageHeader, Panel, Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { confirmAction } from "./ConfirmActionDialog";
import { dnsApi } from "@/api/dns.api";
import { broadcastSync, useCrossPanelSync } from "@/lib/sync";
import type {
  DnsCloudConnection,
  DnsCloudRecord,
  DnsCloudRecordPayload,
  DnsCloudZone,
  DnsFullAccountResponse,
  DnsLookupResponse,
  DnsOverviewResponse,
  DnsTokenDiagnostics,
  LocalDnsRecordItem,
  LocalDnsRecordPayload,
  PanelDomainItem,
} from "@/types/dns.types";

const isTestMode = import.meta.env.MODE === "test";

type DnsTab = "cloud" | "domains" | "local" | "lookup";
const RECORD_TYPES = ["A", "AAAA", "CNAME", "TXT", "MX", "SRV", "NS", "CAA"] as const;

const sampleOverview: DnsOverviewResponse = {
  host_info: {
    hostname: "crosspanel-host",
    local_ip: "192.168.1.25",
    os_type: "darwin",
    hosts_file: "/etc/hosts",
    hosts_writable: false,
    managed_hosts_file: "data/dns/crosspanel.hosts",
  },
  cloud_connections: [
    {
      id: 1,
      name: "Cloudflare API v4",
      provider: "cloudflare",
      base_url: "https://api.cloudflare.com/client/v4",
      status: "connected",
      masked_token: "cfat••••1247",
      last_message: "Token verified",
    },
  ],
  cloud_zones: [
    {
      zone_id: "zone_demo_1",
      name: "crosspanel.dev",
      status: "active",
      plan: "Free Website",
      name_servers: ["aria.ns.cloudflare.com", "noah.ns.cloudflare.com"],
      account_id: "acct_demo",
      account_name: "CrossPanel Team",
      connection_id: 1,
      connection_name: "Cloudflare API v4",
      provider: "cloudflare",
      paused: false,
      panel_domains: ["app.crosspanel.dev", "api.crosspanel.dev"],
    },
  ],
  cloud_warnings: [],
  panel_domains: [
    {
      domain: "app.crosspanel.dev",
      sources: ["Website", "Tunnel"],
      website: {
        id: 1,
        domain: "app.crosspanel.dev",
        project_type: "Proxy Project",
        engine: "Nginx",
        port: "3000",
        target: "127.0.0.1:3000",
        ssl: true,
        active: true,
      },
      deployment: null,
      tunnel: {
        id: "t1",
        name: "app-tunnel",
        tunnel_type: "cloudflare",
        remote_url: "https://app.crosspanel.dev",
        local_target: "127.0.0.1:3000",
        status: "active",
        cloud_tunnel_id: "tun_123",
        cloud_dns_record_id: "rec_123",
      },
      local_records: [],
      hosts_ips: [],
      cloud_zone: {
        zone_id: "zone_demo_1",
        name: "crosspanel.dev",
        status: "active",
        plan: "Free Website",
        name_servers: ["aria.ns.cloudflare.com", "noah.ns.cloudflare.com"],
        account_id: "acct_demo",
        account_name: "CrossPanel Team",
        connection_id: 1,
        connection_name: "Cloudflare API v4",
        provider: "cloudflare",
        paused: false,
      },
      is_local_only: false,
      recommended_ip: "192.168.1.25",
    },
    {
      domain: "korktok-dashboard.localhost",
      sources: ["Website", "Deployment", "Local DNS"],
      website: {
        id: 2,
        domain: "korktok-dashboard.localhost",
        project_type: "Website",
        engine: "Nginx",
        port: "3000",
        target: "",
        ssl: false,
        active: true,
      },
      deployment: {
        id: 1,
        name: "korktok-dashboard",
        domain: "korktok-dashboard.localhost",
        port: 3000,
        runtime: "Node.js",
        status: "running",
      },
      tunnel: null,
      local_records: [
        {
          id: 1,
          zone: "korktok-dashboard.localhost",
          name: "korktok-dashboard.localhost",
          record_type: "A",
          content: "127.0.0.1",
          ttl: 300,
          priority: null,
          sync_hosts: true,
          source: "website",
          notes: "Website (Nginx)",
        },
      ],
      hosts_ips: ["127.0.0.1"],
      cloud_zone: null,
      is_local_only: true,
      recommended_ip: "127.0.0.1",
    },
  ],
  local_records: [
    {
      id: 1,
      zone: "korktok-dashboard.localhost",
      name: "korktok-dashboard.localhost",
      record_type: "A",
      content: "127.0.0.1",
      ttl: 300,
      priority: null,
      sync_hosts: true,
      source: "website",
      notes: "Website (Nginx)",
    },
  ],
  hosts_entries: [
    {
      line: 1,
      ip: "127.0.0.1",
      hostnames: ["localhost", "korktok-dashboard.localhost"],
      comment: "Local loopback",
      managed_by_crosspanel: false,
    },
  ],
  managed_hosts_preview:
    "# BEGIN CROSSPANEL DNS\n127.0.0.1\tkorktok-dashboard.localhost\t# crosspanel:website\n# END CROSSPANEL DNS\n",
  apply_hosts_command: "sudo cp data/dns/crosspanel.hosts /etc/hosts",
};

const sampleCloudRecords: DnsCloudRecord[] = [
  {
    id: "rec_123",
    zone_id: "zone_demo_1",
    type: "CNAME",
    name: "app.crosspanel.dev",
    content: "tun_123.cfargotunnel.com",
    ttl: 1,
    proxied: true,
    priority: null,
    comment: "CrossPanel tunnel",
  },
  {
    id: "rec_456",
    zone_id: "zone_demo_1",
    type: "A",
    name: "api.crosspanel.dev",
    content: "203.0.113.10",
    ttl: 1,
    proxied: true,
    priority: null,
    comment: "",
  },
];

const sampleFullAccount: DnsFullAccountResponse = {
  connection: sampleOverview.cloud_connections[0]!,
  account_id: "acct_demo",
  accounts: [{ id: "acct_demo", name: "CrossPanel Team" }],
  zones: [
    {
      ...sampleOverview.cloud_zones[0]!,
      record_count: 2,
      dnssec: { status: "active", key_tag: 2371 },
    },
  ],
  records: sampleCloudRecords.map((r) => ({ ...r, zone_name: "crosspanel.dev" })),
  tunnel_hostnames: [
    {
      tunnel_id: "tun_123",
      tunnel_name: "app-tunnel",
      tunnel_status: "healthy",
      hostname: "app.crosspanel.dev",
      service: "http://127.0.0.1:3000",
      cname_target: "tun_123.cfargotunnel.com",
      has_dns_record: true,
      zone_id: "zone_demo_1",
      zone_name: "crosspanel.dev",
    },
  ],
  summary: {
    total_zones: 1,
    total_records: 2,
    proxied_count: 2,
    dns_only_count: 0,
    tunnel_count: 1,
    tunnel_hostname_count: 1,
    by_type: { CNAME: 1, A: 1 },
  },
  bind_export:
    "; Exported by CrossPanel DNS Manager\n$ORIGIN crosspanel.dev.\napp.crosspanel.dev\t300\tIN\tCNAME\ttun_123.cfargotunnel.com\napi.crosspanel.dev\t300\tIN\tA\t203.0.113.10\n",
  warnings: [],
};

export function DnsWorkspace() {
  const [tab, setTab] = useState<DnsTab>("cloud");
  const [overview, setOverview] = useState<DnsOverviewResponse>(
    isTestMode
      ? sampleOverview
      : {
          host_info: {
            hostname: "localhost",
            local_ip: "127.0.0.1",
            os_type: "linux",
            hosts_file: "/etc/hosts",
            hosts_writable: false,
            managed_hosts_file: "",
          },
          cloud_connections: [],
          cloud_zones: [],
          cloud_warnings: [],
          panel_domains: [],
          local_records: [],
          hosts_entries: [],
          managed_hosts_preview: "",
          apply_hosts_command: "",
        }
  );
  const [loading, setLoading] = useState(!isTestMode);

  // Cloud Account & Full Account DNS state
  const [selectedConnId, setSelectedConnId] = useState<number | null>(
    isTestMode ? 1 : null
  );
  const [accountIdOverride, setAccountIdOverride] = useState(
    isTestMode ? "acct_demo" : ""
  );
  const [cloudViewMode, setCloudViewMode] = useState<"zone" | "account">("zone");
  const [fullAccountData, setFullAccountData] = useState<DnsFullAccountResponse | null>(
    isTestMode ? sampleFullAccount : null
  );
  const [loadingFullAccount, setLoadingFullAccount] = useState(false);
  const [fullAccountError, setFullAccountError] = useState("");
  const [fullZoneFilter, setFullZoneFilter] = useState("ALL");
  const [showBindExport, setShowBindExport] = useState(false);

  // Selected Cloud Zone & its live records
  const [selectedZoneKey, setSelectedZoneKey] = useState<string>(
    isTestMode ? "1:zone_demo_1" : ""
  );
  const [cloudRecords, setCloudRecords] = useState<DnsCloudRecord[]>(
    isTestMode ? sampleCloudRecords : []
  );
  const [loadingRecords, setLoadingRecords] = useState(false);
  const [recordsError, setRecordsError] = useState("");
  const [zoneWarning, setZoneWarning] = useState("");
  const [zoneTokenDiag, setZoneTokenDiag] = useState<DnsTokenDiagnostics | null>(null);
  const [recordTypeFilter, setRecordTypeFilter] = useState("ALL");
  const [recordSearch, setRecordSearch] = useState("");

  // Panel / Local domain search
  const [domainSearch, setDomainSearch] = useState("");
  const [sourceFilter, setSourceFilter] = useState("ALL");

  // Cloud Record Create/Edit Modal
  const [cloudModalOpen, setCloudModalOpen] = useState(false);
  const [cloudModalTargetZone, setCloudModalTargetZone] = useState<DnsCloudZone | null>(null);
  const [editingCloudRecordId, setEditingCloudRecordId] = useState<string | null>(null);
  const [cloudForm, setCloudForm] = useState<DnsCloudRecordPayload>({
    type: "A",
    name: "",
    content: "",
    ttl: 1,
    proxied: true,
    priority: null,
    comment: "",
  });
  const [savingCloud, setSavingCloud] = useState(false);

  // Local Record Create/Edit Modal
  const [localModalOpen, setLocalModalOpen] = useState(false);
  const [editingLocalId, setEditingLocalId] = useState<number | null>(null);
  const [localForm, setLocalForm] = useState<LocalDnsRecordPayload>({
    zone: "",
    name: "",
    record_type: "A",
    content: "127.0.0.1",
    ttl: 300,
    priority: null,
    sync_hosts: true,
    source: "manual",
    notes: "",
  });
  const [savingLocal, setSavingLocal] = useState(false);
  const [syncingPanel, setSyncingPanel] = useState(false);
  const [applyingHosts, setApplyingHosts] = useState(false);
  const [hostsApplyResult, setHostsApplyResult] = useState<{
    message: string;
    command: string;
    applied: boolean;
  } | null>(null);

  // Lookup state
  const [lookupDomain, setLookupDomain] = useState(
    isTestMode ? "app.crosspanel.dev" : ""
  );
  const [lookupType, setLookupType] = useState("A");
  const [lookingUp, setLookingUp] = useState(false);
  const [lookupResult, setLookupResult] = useState<DnsLookupResponse | null>(null);

  const selectedConn: DnsCloudConnection | null = useMemo(() => {
    if (!overview.cloud_connections.length) return null;
    return (
      overview.cloud_connections.find((c) => c.id === selectedConnId) ||
      overview.cloud_connections.find((c) => c.status === "connected") ||
      overview.cloud_connections[0]!
    );
  }, [overview.cloud_connections, selectedConnId]);

  const selectedZone = useMemo(() => {
    if (!overview.cloud_zones.length) return null;
    return (
      overview.cloud_zones.find(
        (z) => `${z.connection_id}:${z.zone_id}` === selectedZoneKey
      ) || overview.cloud_zones[0]!
    );
  }, [overview.cloud_zones, selectedZoneKey]);

  const loadZoneRecords = async (zone: DnsCloudZone | null) => {
    if (isTestMode || !zone) return;
    setLoadingRecords(true);
    setRecordsError("");
    setZoneWarning("");
    setZoneTokenDiag(null);
    try {
      const res = await dnsApi.listCloudRecords(zone.connection_id, zone.zone_id);
      setCloudRecords(res.records || []);
      setZoneWarning(res.warning || "");
      setZoneTokenDiag(res.token_diagnostics ?? null);
    } catch (err: any) {
      setCloudRecords([]);
      setRecordsError(err?.message || `Failed to load DNS records for ${zone.name}`);
    } finally {
      setLoadingRecords(false);
    }
  };

  const loadFullAccountDns = async (connId: number, acctOverride?: string, switchMode = true) => {
    if (switchMode) setCloudViewMode("account");
    if (isTestMode) return;
    setLoadingFullAccount(true);
    setFullAccountError("");
    try {
      const res = await dnsApi.getCloudAccountFullDns(connId, acctOverride ?? accountIdOverride);
      setFullAccountData(res);
      if (res.account_id && !(acctOverride ?? accountIdOverride)) {
        setAccountIdOverride(res.account_id);
      }
      setFullZoneFilter("ALL");
    } catch (err: any) {
      setFullAccountData(null);
      setFullAccountError(err?.message || "Failed to load full Cloud account DNS");
    } finally {
      setLoadingFullAccount(false);
    }
  };

  const loadOverview = async (silent = false) => {
    if (isTestMode) return;
    if (!silent) setLoading(true);
    try {
      const data = await dnsApi.getOverview();
      setOverview(data);

      let jumpConnId: number | null = null;
      try {
        const stored = sessionStorage.getItem("cp_dns_target_conn");
        if (stored) {
          jumpConnId = Number(stored) || null;
          sessionStorage.removeItem("cp_dns_target_conn");
        }
      } catch {
        jumpConnId = null;
      }

      const targetConn =
        (jumpConnId ? data.cloud_connections.find((c) => c.id === jumpConnId) : undefined) ||
        (selectedConnId ? data.cloud_connections.find((c) => c.id === selectedConnId) : undefined) ||
        data.cloud_connections.find((c) => c.status === "connected") ||
        data.cloud_connections[0] ||
        null;

      if (targetConn) {
        setSelectedConnId(targetConn.id);
        const savedAcct = targetConn.meta?.["account_id"] ? String(targetConn.meta["account_id"]) : "";
        if (savedAcct && !accountIdOverride) {
          setAccountIdOverride(savedAcct);
        }
        if (jumpConnId) {
          await loadFullAccountDns(targetConn.id, savedAcct, true);
        }
      }

      const firstZone = data.cloud_zones[0] || null;
      const matchedZone =
        data.cloud_zones.find(
          (z) => `${z.connection_id}:${z.zone_id}` === selectedZoneKey
        ) || firstZone;
      if (matchedZone) {
        setSelectedZoneKey(`${matchedZone.connection_id}:${matchedZone.zone_id}`);
        await loadZoneRecords(matchedZone);
      } else {
        setCloudRecords([]);
      }
      if (!lookupDomain && data.panel_domains[0]) {
        setLookupDomain(data.panel_domains[0].domain);
      }
    } catch (err: any) {
      if (!silent) toast.error(err?.message || "Failed to load DNS overview");
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    loadOverview(false);
  }, []);

  useCrossPanelSync((signal) => {
    if (!signal?.entity || ["website", "deployment", "tunnel", "cloud", "dns"].includes(signal.entity)) {
      loadOverview(true);
    }
  });

  const filteredCloudRecords = useMemo(() => {
    const q = recordSearch.trim().toLowerCase();
    return cloudRecords.filter((r) => {
      const typeOk = recordTypeFilter === "ALL" || r.type === recordTypeFilter;
      const qOk =
        !q ||
        r.name.toLowerCase().includes(q) ||
        r.content.toLowerCase().includes(q) ||
        r.type.toLowerCase().includes(q);
      return typeOk && qOk;
    });
  }, [cloudRecords, recordTypeFilter, recordSearch]);

  const filteredFullAccountRecords = useMemo(() => {
    const list = fullAccountData?.records || [];
    const q = recordSearch.trim().toLowerCase();
    return list.filter((r) => {
      const zoneOk = fullZoneFilter === "ALL" || r.zone_id === fullZoneFilter;
      const typeOk = recordTypeFilter === "ALL" || r.type === recordTypeFilter;
      const qOk =
        !q ||
        r.name.toLowerCase().includes(q) ||
        r.content.toLowerCase().includes(q) ||
        r.type.toLowerCase().includes(q) ||
        (r.zone_name || "").toLowerCase().includes(q);
      return zoneOk && typeOk && qOk;
    });
  }, [fullAccountData, fullZoneFilter, recordTypeFilter, recordSearch]);

  const filteredDomains = useMemo(() => {
    const q = domainSearch.trim().toLowerCase();
    return overview.panel_domains.filter((d) => {
      const srcOk = sourceFilter === "ALL" || d.sources.includes(sourceFilter);
      const qOk =
        !q ||
        d.domain.toLowerCase().includes(q) ||
        (d.cloud_zone?.name || "").toLowerCase().includes(q) ||
        d.sources.some((s) => s.toLowerCase().includes(q));
      return srcOk && qOk;
    });
  }, [overview.panel_domains, domainSearch, sourceFilter]);

  function openAddCloudRecordModal(zone: DnsCloudZone, prefillName = "", prefillContent = "", prefillType = "A") {
    setCloudModalTargetZone(zone);
    setEditingCloudRecordId(null);
    setCloudForm({
      type: prefillType,
      name: prefillName || zone.name,
      content: prefillContent || overview.host_info.local_ip || "",
      ttl: zone.provider === "cloudflare" ? 1 : 1800,
      proxied: zone.provider === "cloudflare" && ["A", "AAAA", "CNAME"].includes(prefillType),
      priority: prefillType === "MX" ? 10 : null,
      comment: "",
    });
    setCloudModalOpen(true);
  }

  function openEditCloudRecordModal(zone: DnsCloudZone, rec: DnsCloudRecord) {
    setCloudModalTargetZone(zone);
    setEditingCloudRecordId(rec.id);
    setCloudForm({
      type: rec.type,
      name: rec.name,
      content: rec.content,
      ttl: rec.ttl,
      proxied: rec.proxied,
      priority: rec.priority ?? null,
      comment: rec.comment || "",
    });
    setCloudModalOpen(true);
  }

  async function handleSaveCloudRecord(e: FormEvent) {
    e.preventDefault();
    const zone = cloudModalTargetZone || selectedZone;
    if (!zone) return;
    if (!cloudForm.name.trim() || !cloudForm.content.trim()) {
      toast.error("Record name and content are required.");
      return;
    }

    if (isTestMode) {
      const mockRec: DnsCloudRecord = {
        id: editingCloudRecordId || `rec_${Date.now()}`,
        zone_id: zone.zone_id,
        zone_name: zone.name,
        type: cloudForm.type,
        name: cloudForm.name.trim(),
        content: cloudForm.content.trim(),
        ttl: Number(cloudForm.ttl || 1),
        proxied: Boolean(cloudForm.proxied),
        priority: cloudForm.priority ?? null,
        comment: cloudForm.comment || "",
      };
      setCloudRecords((prev) =>
        editingCloudRecordId
          ? prev.map((r) => (r.id === editingCloudRecordId ? mockRec : r))
          : [mockRec, ...prev]
      );
      setFullAccountData((cur) =>
        cur
          ? {
              ...cur,
              records: editingCloudRecordId
                ? cur.records.map((r) => (r.id === editingCloudRecordId ? mockRec : r))
                : [mockRec, ...cur.records],
            }
          : cur
      );
      setCloudModalOpen(false);
      toast.success(`Saved ${mockRec.type} record ${mockRec.name}`);
      return;
    }

    setSavingCloud(true);
    try {
      if (editingCloudRecordId) {
        await dnsApi.updateCloudRecord(zone.connection_id, zone.zone_id, editingCloudRecordId, cloudForm);
        toast.success(`Updated ${cloudForm.type} record ${cloudForm.name}`);
      } else {
        await dnsApi.createCloudRecord(zone.connection_id, zone.zone_id, cloudForm);
        toast.success(`Created ${cloudForm.type} record ${cloudForm.name}`);
      }
      setCloudModalOpen(false);
      broadcastSync("dns", "cloud_record_saved");
      await loadZoneRecords(zone);
      if (cloudViewMode === "account" || fullAccountData?.connection.id === zone.connection_id) {
        await loadFullAccountDns(zone.connection_id, accountIdOverride, false);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to save Cloud DNS record");
    } finally {
      setSavingCloud(false);
    }
  }

  async function handleDeleteCloudRecord(rec: DnsCloudRecord, zoneOverride?: DnsCloudZone) {
    const targetZone =
      zoneOverride ||
      fullAccountData?.zones.find((z) => z.zone_id === rec.zone_id) ||
      overview.cloud_zones.find((z) => z.zone_id === rec.zone_id) ||
      selectedZone;
    if (!targetZone) return;
    const confirmed = await confirmAction({
      title: `Delete Cloud DNS ${rec.type} Record?`,
      description: `Confirm permanently deleting the live ${rec.type} DNS record for "${rec.name}" pointing to "${rec.content}" in zone "${targetZone.name}".`,
      target: `${rec.type} ${rec.name} -> ${rec.content}`,
      category: "Live Cloud DNS Deletion",
      impact: "Deleting a live DNS record immediately affects public domain resolution, websites, email routing, or Cloudflare tunnels using this hostname.",
      tone: "danger",
      confirmLabel: "Yes, Delete DNS Record",
    });
    if (!confirmed) return;
    if (isTestMode) {
      setCloudRecords((prev) => prev.filter((r) => r.id !== rec.id));
      setFullAccountData((cur) =>
        cur ? { ...cur, records: cur.records.filter((r) => r.id !== rec.id) } : cur
      );
      toast.success(`Deleted ${rec.type} ${rec.name}`);
      return;
    }
    try {
      await dnsApi.deleteCloudRecord(targetZone.connection_id, targetZone.zone_id, rec.id);
      toast.success(`Deleted Cloud DNS ${rec.type} record "${rec.name}".`);
      broadcastSync("dns", "cloud_record_deleted");
      await loadZoneRecords(targetZone);
      if (cloudViewMode === "account" || fullAccountData?.connection.id === targetZone.connection_id) {
        await loadFullAccountDns(targetZone.connection_id, accountIdOverride, false);
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete Cloud DNS record.");
    }
  }

  function openAddLocalModal(prefillDomain = "", prefillContent = "") {
    setEditingLocalId(null);
    setLocalForm({
      zone: "",
      name: prefillDomain,
      record_type: "A",
      content: prefillContent || "127.0.0.1",
      ttl: 300,
      priority: null,
      sync_hosts: true,
      source: "manual",
      notes: "",
    });
    setLocalModalOpen(true);
  }

  function openEditLocalModal(rec: LocalDnsRecordItem) {
    setEditingLocalId(rec.id);
    setLocalForm({
      zone: rec.zone,
      name: rec.name,
      record_type: rec.record_type,
      content: rec.content,
      ttl: rec.ttl,
      priority: rec.priority ?? null,
      sync_hosts: rec.sync_hosts,
      source: rec.source,
      notes: rec.notes,
    });
    setLocalModalOpen(true);
  }

  async function handleSaveLocalRecord(e: FormEvent) {
    e.preventDefault();
    if (!localForm.name.trim() || !localForm.content.trim()) {
      toast.error("Domain name and target value are required.");
      return;
    }

    if (isTestMode) {
      const next: LocalDnsRecordItem = {
        id: editingLocalId ?? Date.now(),
        zone: localForm.zone?.trim() || localForm.name.trim().toLowerCase(),
        name: localForm.name.trim().toLowerCase(),
        record_type: localForm.record_type,
        content: localForm.content.trim(),
        ttl: Number(localForm.ttl || 300),
        priority: localForm.priority ?? null,
        sync_hosts: Boolean(localForm.sync_hosts),
        source: localForm.source || "manual",
        notes: localForm.notes || "",
      };
      setOverview((cur) => ({
        ...cur,
        local_records: editingLocalId
          ? cur.local_records.map((r) => (r.id === editingLocalId ? next : r))
          : [next, ...cur.local_records],
      }));
      setLocalModalOpen(false);
      toast.success(`Saved local DNS record ${next.name}`);
      return;
    }

    setSavingLocal(true);
    try {
      if (editingLocalId !== null) {
        await dnsApi.updateLocalRecord(editingLocalId, localForm);
        toast.success(`Updated local DNS record ${localForm.name}`);
      } else {
        await dnsApi.createLocalRecord(localForm);
        toast.success(`Created local DNS record ${localForm.name}`);
      }
      setLocalModalOpen(false);
      broadcastSync("dns", "local_record_saved");
      await loadOverview(true);
    } catch (err: any) {
      toast.error(err?.message || "Failed to save local DNS record");
    } finally {
      setSavingLocal(false);
    }
  }

  async function handleDeleteLocalRecord(rec: LocalDnsRecordItem) {
    const confirmed = await confirmAction({
      title: `Delete Local DNS Record "${rec.name}"?`,
      description: `Confirm permanently removing the local ${rec.record_type} record for "${rec.name}" (${rec.content}).`,
      target: `${rec.record_type} ${rec.name} -> ${rec.content}`,
      category: "Local DNS Deletion",
      impact: "Local hostname resolution for this domain in CrossPanel's managed hosts table will be removed.",
      tone: "danger",
      confirmLabel: "Yes, Delete Record",
    });
    if (!confirmed) return;
    if (isTestMode) {
      setOverview((cur) => ({
        ...cur,
        local_records: cur.local_records.filter((r) => r.id !== rec.id),
      }));
      toast.success(`Deleted local record ${rec.name}`);
      return;
    }
    try {
      await dnsApi.deleteLocalRecord(rec.id);
      toast.success(`Local DNS record "${rec.name}" deleted.`);
      broadcastSync("dns", "local_record_deleted");
      await loadOverview(true);
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete local record.");
    }
  }

  async function handleSyncPanelToLocal() {
    if (isTestMode) {
      toast.success("Synced local panel domains into Local DNS table");
      return;
    }
    setSyncingPanel(true);
    try {
      const res = await dnsApi.syncLocalFromPanel();
      toast.success(
        res.added_count > 0
          ? `Synced ${res.added_count} domain(s) from Websites, Deployments, and Tunnels`
          : "All panel domains are already synced"
      );
      await loadOverview(true);
    } catch (err: any) {
      toast.error(err?.message || "Sync failed");
    } finally {
      setSyncingPanel(false);
    }
  }

  async function handleApplyHosts() {
    const confirmed = await confirmAction({
      title: "Apply Managed DNS Block to System Hosts File?",
      description: `Confirm writing CrossPanel's managed local DNS records into ${overview.host_info.hosts_file || "/etc/hosts"}.`,
      target: overview.host_info.hosts_file || "/etc/hosts",
      category: "System Hosts Configuration",
      impact: "Local hostname resolution on this machine will update immediately for all CrossPanel-managed domains.",
      tone: "warning",
      confirmLabel: "Yes, Apply to Hosts",
    });
    if (!confirmed) return;
    if (isTestMode) {
      toast.success("Applied managed CrossPanel hosts block");
      return;
    }
    setApplyingHosts(true);
    setHostsApplyResult(null);
    try {
      const res = await dnsApi.applyHosts();
      setHostsApplyResult({
        message: res.message,
        command: res.apply_command,
        applied: res.applied_to_system,
      });
      if (res.applied_to_system) {
        toast.success(res.message);
        await loadOverview(true);
      } else {
        toast.info("Administrator privileges needed — copy the one-line sudo command shown below.");
      }
    } catch (err: any) {
      toast.error(err?.message || "Failed to apply hosts file");
    } finally {
      setApplyingHosts(false);
    }
  }

  async function handleLookup(targetDom?: string, targetType?: string) {
    const dom = (targetDom ?? lookupDomain).trim();
    const rtype = (targetType ?? lookupType).trim() || "A";
    if (!dom) {
      toast.error("Enter a domain to look up.");
      return;
    }
    if (targetDom) setLookupDomain(dom);
    if (targetType) setLookupType(rtype);
    setTab("lookup");

    if (isTestMode) {
      setLookupResult({
        domain: dom,
        record_type: rtype,
        resolved_ips: ["127.0.0.1"],
        tool_used: "dig",
        raw_output: `;; ANSWER SECTION:\n${dom}. 300 IN ${rtype} 127.0.0.1`,
        hosts_matches: [],
        local_records: overview.local_records.filter((r) => r.name === dom.toLowerCase()),
        panel_website_count: 1,
        panel_tunnel_count: 1,
      });
      return;
    }

    setLookingUp(true);
    try {
      const res = await dnsApi.lookup(dom, rtype);
      setLookupResult(res);
    } catch (err: any) {
      toast.error(err?.message || "DNS lookup failed");
    } finally {
      setLookingUp(false);
    }
  }

  function pushDomainToCloud(d: PanelDomainItem) {
    if (!d.cloud_zone) {
      toast.info(`No matching Cloud DNS zone found for ${d.domain}.`);
      return;
    }
    if (d.tunnel?.cloud_tunnel_id) {
      openAddCloudRecordModal(
        d.cloud_zone,
        d.domain,
        `${d.tunnel.cloud_tunnel_id}.cfargotunnel.com`,
        "CNAME"
      );
    } else {
      openAddCloudRecordModal(d.cloud_zone, d.domain, d.recommended_ip || overview.host_info.local_ip, "A");
    }
  }

  const isScopeAuthErr = (text: string) =>
    /403|authentication error|zone -> dns|account\.zone|lacks .*dns|0 zone policies/i.test(text);

  function renderScopeHelp(zoneName?: string, tokenDiag?: DnsTokenDiagnostics | null) {
    return (
      <div className="mt-2 space-y-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs text-foreground">
        <p className="font-semibold text-warning">
          Why HTTP 403 occurred — Cloudflare Account Token Policy Inspection
        </p>
        {tokenDiag?.summary ? (
          <p className="rounded border border-warning/30 bg-background/70 px-2.5 py-1.5 font-mono text-[11px] text-foreground">
            {tokenDiag.summary}
          </p>
        ) : (
          <p className="text-muted-foreground">
            Your token authenticated cleanly and listed{" "}
            <strong className="font-mono text-foreground">{zoneName || "your zone"}</strong>, which confirms Account-level /{" "}
            <code className="font-mono">Zone:Read</code> access. Cloudflare's <code className="font-mono">/dns_records</code>{" "}
            endpoint requires a separate Zone-scoped policy (<code className="font-mono">com.cloudflare.api.account.zone</code>).
          </p>
        )}
        <p className="text-muted-foreground">
          Even when an Account API Token grants all Account permissions, Cloudflare Dashboard keeps Zone DNS separate. In{" "}
          <strong>Manage Account → Account API Tokens → Edit</strong>, click <strong>+ Add more</strong> to add a second policy row:
        </p>
        <ul className="list-disc space-y-0.5 pl-4 font-mono text-[11px] text-muted-foreground">
          <li>Permissions: Zone → DNS → Edit (plus Zone → DNS → Read)</li>
          <li>Zone Resources: Include → All zones{zoneName ? ` (or ${zoneName})` : ""}</li>
        </ul>
        <div className="flex flex-wrap gap-2 pt-1">
          <Button asChild size="sm" variant="outline" className="h-7 text-xs">
            <Link to="/cloud">Update Token in /cloud</Link>
          </Button>
          {zoneName && (
            <>
              <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => handleLookup(zoneName, "A")}>
                <Search className="h-3 w-3" />
                Public Lookup (A)
              </Button>
              <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => handleLookup(zoneName, "NS")}>
                <Search className="h-3 w-3" />
                Public Lookup (NS)
              </Button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="DNS Manager"
        desc="Unified Cloud DNS zones & records (Cloudflare, DigitalOcean), local panel domains (Websites, Deployments, Tunnels), system hosts entries, and live DNS diagnostics."
        action={
          <div className="flex flex-wrap gap-2">
            <Btn variant="ghost" onClick={() => loadOverview(false)} disabled={loading}>
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
              Refresh
            </Btn>
            {selectedZone && tab === "cloud" ? (
              <Btn onClick={() => openAddCloudRecordModal(selectedZone)}>
                <Plus className="h-4 w-4" />
                Add Cloud Record
              </Btn>
            ) : (
              <Btn onClick={() => openAddLocalModal()}>
                <Plus className="h-4 w-4" />
                Add Local Record
              </Btn>
            )}
          </div>
        }
      />

      {/* Stats Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Panel className="flex items-center gap-3 p-4">
          <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-cyan/15 text-cyan">
            <Cloud className="h-5 w-5" />
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Cloud DNS Zones</p>
            <p className="font-display text-2xl font-bold">{overview.cloud_zones.length}</p>
            <p className="text-[11px] text-muted-foreground">
              {overview.cloud_connections.length} Cloud profile(s)
            </p>
          </div>
        </Panel>

        <Panel className="flex items-center gap-3 p-4">
          <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-primary/15 text-cyan">
            <Globe className="h-5 w-5" />
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Panel &amp; Local Domains</p>
            <p className="font-display text-2xl font-bold">{overview.panel_domains.length}</p>
            <p className="text-[11px] text-muted-foreground">Websites, Deployments &amp; Tunnels</p>
          </div>
        </Panel>

        <Panel className="flex items-center gap-3 p-4">
          <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-success/15 text-success">
            <Network className="h-5 w-5" />
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Local DNS &amp; Hosts</p>
            <p className="font-display text-2xl font-bold">
              {overview.local_records.length} / {overview.hosts_entries.length}
            </p>
            <p className="text-[11px] text-muted-foreground">Managed records / OS hosts lines</p>
          </div>
        </Panel>

        <Panel className="flex items-center gap-3 p-4">
          <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-warning/15 text-warning">
            <Server className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <p className="text-xs text-muted-foreground">Host Network IP</p>
            <p className="truncate font-mono text-lg font-bold">{overview.host_info.local_ip}</p>
            <p className="truncate text-[11px] text-muted-foreground">
              {overview.host_info.hostname} · {overview.host_info.os_type}
            </p>
          </div>
        </Panel>
      </div>

      {/* Non-fatal Cloud Warnings */}
      {overview.cloud_warnings.length > 0 && (
        <div className="space-y-2 rounded-xl border border-warning/40 bg-warning/10 p-3.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-semibold text-warning">
              <AlertCircle className="h-4 w-4" />
              Some Cloud DNS providers reported an issue
            </div>
            <Button asChild size="sm" variant="outline" className="h-7 text-xs">
              <Link to="/cloud">Manage Profiles in /cloud</Link>
            </Button>
          </div>
          {overview.cloud_warnings.map((w) => (
            <p key={w.connection_id} className="text-muted-foreground">
              <strong className="text-foreground">{w.connection_name}:</strong> {w.error}
            </p>
          ))}
        </div>
      )}

      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-border pb-3" role="tablist" aria-label="DNS Manager views">
        {(
          [
            { id: "cloud", label: `Cloud DNS Zones (${overview.cloud_zones.length})`, icon: Cloud },
            { id: "domains", label: `All Panel & Local Domains (${overview.panel_domains.length})`, icon: Globe },
            { id: "local", label: `Local DNS & Hosts (${overview.local_records.length})`, icon: HardDrive },
            { id: "lookup", label: "DNS Lookup", icon: Search },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(item.id)}
              className={cn(
                "flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition",
                active
                  ? "bg-primary text-primary-foreground shadow-sm"
                  : "border border-border bg-secondary/50 text-muted-foreground hover:text-foreground"
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {item.label}
            </button>
          );
        })}
      </div>

      {/* TAB 1: CLOUD DNS ZONES & FULL ACCOUNT DNS */}
      {tab === "cloud" && (
        <div className="space-y-5">
          {/* Cloud Account Selector & Full Account DNS Bar */}
          {overview.cloud_connections.length > 0 && (
            <Panel className="p-4">
              <div className="flex flex-wrap items-end gap-3">
                <label className="min-w-[220px] flex-1 space-y-1 text-xs">
                  <span className="text-muted-foreground">Cloud Account Profile</span>
                  <select
                    aria-label="Cloud Account profile"
                    className={inputCls}
                    value={selectedConn?.id ?? ""}
                    onChange={(e) => {
                      const nextId = Number(e.target.value) || null;
                      setSelectedConnId(nextId);
                      const nextConn = overview.cloud_connections.find((c) => c.id === nextId);
                      const savedAcct = nextConn?.meta?.["account_id"] ? String(nextConn.meta["account_id"]) : "";
                      setAccountIdOverride(savedAcct);
                      if (cloudViewMode === "account" && nextId) {
                        loadFullAccountDns(nextId, savedAcct, true);
                      }
                    }}
                  >
                    {overview.cloud_connections.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} · {c.status} ({c.masked_token || c.provider})
                      </option>
                    ))}
                  </select>
                </label>

                {selectedConn?.provider === "cloudflare" && (
                  <label className="min-w-[240px] flex-1 space-y-1 text-xs">
                    <span className="text-muted-foreground">Cloudflare Account ID (optional filter)</span>
                    <input
                      aria-label="Cloudflare Account ID filter"
                      className={`${inputCls} font-mono`}
                      placeholder="Auto / saved Account ID (32-char hex)"
                      value={accountIdOverride}
                      onChange={(e) => setAccountIdOverride(e.target.value)}
                    />
                  </label>
                )}

                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    variant={cloudViewMode === "zone" ? "default" : "outline"}
                    onClick={() => setCloudViewMode("zone")}
                  >
                    <Network className="h-4 w-4" />
                    Single-Zone View
                  </Button>
                  <Button
                    type="button"
                    variant={cloudViewMode === "account" ? "default" : "outline"}
                    disabled={!selectedConn || loadingFullAccount}
                    onClick={() => selectedConn && loadFullAccountDns(selectedConn.id, accountIdOverride, true)}
                  >
                    {loadingFullAccount ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Cloud className="h-4 w-4" />
                    )}
                    View Full Account DNS
                  </Button>
                </div>
              </div>
            </Panel>
          )}

          {/* FULL ACCOUNT DNS VIEW */}
          {cloudViewMode === "account" ? (
            <div className="space-y-5">
              {fullAccountError && (
                <div className="rounded-xl border border-destructive/40 bg-destructive/10 p-3.5 text-xs text-destructive">
                  {fullAccountError}
                </div>
              )}

              {loadingFullAccount ? (
                <Panel>
                  <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
                    <Loader2 className="h-5 w-5 animate-spin text-cyan" />
                    Loading all zones, DNS records, DNSSEC status, and tunnels for Cloud account...
                  </div>
                </Panel>
              ) : !fullAccountData ? (
                <Panel>
                  <p className="py-10 text-center text-sm text-muted-foreground">
                    Click "View Full Account DNS" above to load all zones and records for your Cloud account.
                  </p>
                </Panel>
              ) : (
                <>
                  {fullAccountData.warnings.length > 0 && (
                    <div className="space-y-2 rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs text-warning">
                      {fullAccountData.warnings.map((w, idx) => (
                        <p key={idx}>{w}</p>
                      ))}
                      {(fullAccountData.token_diagnostics?.missing_zone_dns_scope ||
                        fullAccountData.warnings.some(isScopeAuthErr)) &&
                        renderScopeHelp(fullAccountData.zones[0]?.name, fullAccountData.token_diagnostics)}
                    </div>
                  )}

                  {/* Account Summary + Actions */}
                  <Panel
                    title={`Full Account DNS · ${fullAccountData.connection.name}${fullAccountData.account_id ? ` (${fullAccountData.account_id})` : ""}`}
                    icon={Cloud}
                    action={
                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setShowBindExport((v) => !v)}
                        >
                          <Terminal className="h-3.5 w-3.5" />
                          {showBindExport ? "Hide BIND Export" : "Export BIND"}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            loadFullAccountDns(fullAccountData.connection.id, accountIdOverride, true)
                          }
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          Refresh Account
                        </Button>
                      </div>
                    }
                  >
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                      <div className="rounded-xl border border-border bg-secondary/40 p-3">
                        <div className="text-xs text-muted-foreground">Account Zones</div>
                        <div className="mt-1 font-display text-2xl font-bold">
                          {fullAccountData.summary.total_zones}
                        </div>
                      </div>
                      <div className="rounded-xl border border-border bg-secondary/40 p-3">
                        <div className="text-xs text-muted-foreground">Total DNS Records</div>
                        <div className="mt-1 font-display text-2xl font-bold">
                          {fullAccountData.summary.total_records}
                        </div>
                      </div>
                      <div className="rounded-xl border border-border bg-secondary/40 p-3">
                        <div className="text-xs text-muted-foreground">Proxied / DNS Only</div>
                        <div className="mt-1 font-mono text-lg font-bold text-cyan">
                          {fullAccountData.summary.proxied_count} / {fullAccountData.summary.dns_only_count}
                        </div>
                      </div>
                      <div className="rounded-xl border border-border bg-secondary/40 p-3">
                        <div className="text-xs text-muted-foreground">Account Tunnels</div>
                        <div className="mt-1 font-display text-2xl font-bold">
                          {fullAccountData.summary.tunnel_count}
                        </div>
                      </div>
                      <div className="rounded-xl border border-border bg-secondary/40 p-3">
                        <div className="text-xs text-muted-foreground">Tunnel Hostnames</div>
                        <div className="mt-1 font-display text-2xl font-bold">
                          {fullAccountData.summary.tunnel_hostname_count}
                        </div>
                      </div>
                    </div>

                    {Object.keys(fullAccountData.summary.by_type).length > 0 && (
                      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                        <span className="text-muted-foreground">By Record Type:</span>
                        {Object.entries(fullAccountData.summary.by_type).map(([rt, cnt]) => (
                          <Pill key={rt} tone="primary">
                            {rt}: {cnt}
                          </Pill>
                        ))}
                      </div>
                    )}

                    {showBindExport && (
                      <div className="mt-4 space-y-2 rounded-xl border border-border bg-secondary/40 p-3.5">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold text-muted-foreground">
                            Full Account BIND Zone Export
                          </span>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              navigator.clipboard.writeText(fullAccountData.bind_export);
                              toast.success("Copied full BIND export");
                            }}
                          >
                            <Copy className="h-3.5 w-3.5" />
                            Copy BIND
                          </Button>
                        </div>
                        <pre className="max-h-60 overflow-auto rounded-lg border border-border bg-background/80 p-3 font-mono text-xs">
                          {fullAccountData.bind_export}
                        </pre>
                      </div>
                    )}
                  </Panel>

                  {/* Zones & DNSSEC Overview */}
                  {fullAccountData.zones.length > 0 && (
                    <Panel title={`Zones in Account (${fullAccountData.zones.length})`} icon={Globe}>
                      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                        {fullAccountData.zones.map((z) => (
                          <div
                            key={z.zone_id}
                            className="flex flex-col justify-between rounded-xl border border-border bg-secondary/40 p-4"
                          >
                            <div>
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-display text-base font-semibold">{z.name}</span>
                                <div className="flex items-center gap-1.5">
                                  {z.dnssec && (
                                    <Pill tone={z.dnssec.status === "active" ? "success" : "muted"}>
                                      DNSSEC: {z.dnssec.status}
                                    </Pill>
                                  )}
                                  <Pill tone={z.status === "active" ? "success" : "warning"}>
                                    {z.status}
                                  </Pill>
                                </div>
                              </div>
                              <p className="mt-1 text-xs text-muted-foreground">
                                {z.plan} · {z.record_count ?? 0} record(s)
                              </p>
                              {z.name_servers.length > 0 && (
                                <p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">
                                  NS: {z.name_servers.join(", ")}
                                </p>
                              )}
                            </div>
                            <div className="mt-3 flex flex-wrap gap-2 border-t border-border/60 pt-2.5">
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => setFullZoneFilter(z.zone_id)}
                              >
                                Filter Records
                              </Button>
                              <Button
                                size="sm"
                                onClick={() => openAddCloudRecordModal(z)}
                              >
                                <Plus className="h-3.5 w-3.5" />
                                Add Record
                              </Button>
                            </div>
                          </div>
                        ))}
                      </div>
                    </Panel>
                  )}

                  {/* Unified All-Records Table Across Account */}
                  <Panel
                    title={`All DNS Records Across Account (${filteredFullAccountRecords.length})`}
                    icon={Network}
                    action={
                      <div className="flex flex-wrap gap-2">
                        <select
                          aria-label="Filter account records by zone"
                          className="h-8 rounded-lg border border-input bg-card px-2.5 text-xs"
                          value={fullZoneFilter}
                          onChange={(e) => setFullZoneFilter(e.target.value)}
                        >
                          <option value="ALL">All Zones ({fullAccountData.zones.length})</option>
                          {fullAccountData.zones.map((z) => (
                            <option key={z.zone_id} value={z.zone_id}>
                              {z.name}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="Filter account records by type"
                          className="h-8 rounded-lg border border-input bg-card px-2.5 text-xs"
                          value={recordTypeFilter}
                          onChange={(e) => setRecordTypeFilter(e.target.value)}
                        >
                          <option value="ALL">All Types</option>
                          {RECORD_TYPES.map((rt) => (
                            <option key={rt} value={rt}>
                              {rt}
                            </option>
                          ))}
                        </select>
                        <input
                          aria-label="Search full account DNS records"
                          className="h-8 rounded-lg border border-input bg-card px-2.5 text-xs outline-none focus:ring-2 focus:ring-ring"
                          placeholder="Search record, zone, or target..."
                          value={recordSearch}
                          onChange={(e) => setRecordSearch(e.target.value)}
                        />
                      </div>
                    }
                  >
                    {filteredFullAccountRecords.length === 0 ? (
                      <p className="py-8 text-center text-sm text-muted-foreground">
                        No DNS records matched for this filter in the Cloud account.
                      </p>
                    ) : (
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                              <th className="px-3 py-2 font-semibold">Zone</th>
                              <th className="px-3 py-2 font-semibold">Type</th>
                              <th className="px-3 py-2 font-semibold">Name</th>
                              <th className="px-3 py-2 font-semibold">Content / Target</th>
                              <th className="px-3 py-2 font-semibold">TTL</th>
                              <th className="px-3 py-2 font-semibold">Proxy</th>
                              <th className="px-3 py-2 text-right font-semibold">Actions</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredFullAccountRecords.map((rec) => {
                              const recZone = fullAccountData.zones.find((z) => z.zone_id === rec.zone_id);
                              return (
                                <tr key={`${rec.zone_id}-${rec.id}`} className="border-b border-border/50 last:border-0 hover:bg-accent/30">
                                  <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">
                                    {rec.zone_name || recZone?.name || rec.zone_id}
                                  </td>
                                  <td className="px-3 py-2.5">
                                    <Pill tone="primary">{rec.type}</Pill>
                                  </td>
                                  <td className="px-3 py-2.5 font-mono text-xs font-semibold">{rec.name}</td>
                                  <td className="max-w-[260px] truncate px-3 py-2.5 font-mono text-xs text-muted-foreground" title={rec.content}>
                                    {rec.priority !== null && rec.priority !== undefined ? `[${rec.priority}] ` : ""}
                                    {rec.content}
                                  </td>
                                  <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">
                                    {rec.ttl === 1 ? "Auto" : `${rec.ttl}s`}
                                  </td>
                                  <td className="px-3 py-2.5">
                                    <div className="flex flex-wrap gap-1">
                                      {fullAccountData.connection.provider === "cloudflare" &&
                                      ["A", "AAAA", "CNAME"].includes(rec.type) ? (
                                        <Pill tone={rec.proxied ? "warning" : "muted"}>
                                          {rec.proxied ? "Proxied" : "DNS Only"}
                                        </Pill>
                                      ) : (
                                        <span className="text-xs text-muted-foreground">-</span>
                                      )}
                                      {rec.read_only && <Pill tone="muted">Public NS</Pill>}
                                    </div>
                                  </td>
                                  <td className="px-3 py-2.5 text-right">
                                    <div className="flex justify-end gap-1.5">
                                      <Button
                                        size="sm"
                                        variant="ghost"
                                        title="Run DNS Lookup"
                                        onClick={() => handleLookup(rec.name, rec.type)}
                                      >
                                        <Search className="h-3.5 w-3.5" />
                                      </Button>
                                      {recZone && !rec.read_only && (
                                        <>
                                          <Button
                                            size="sm"
                                            variant="outline"
                                            title="Edit DNS Record"
                                            onClick={() => openEditCloudRecordModal(recZone, rec)}
                                          >
                                            <Pencil className="h-3.5 w-3.5" />
                                          </Button>
                                          <Button
                                            size="sm"
                                            variant="destructive"
                                            title="Delete DNS Record"
                                            onClick={() => handleDeleteCloudRecord(rec, recZone)}
                                          >
                                            <Trash2 className="h-3.5 w-3.5" />
                                          </Button>
                                        </>
                                      )}
                                    </div>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </Panel>

                  {/* Account Cloudflare Tunnels Summary */}
                  {fullAccountData.tunnels && fullAccountData.tunnels.length > 0 && (
                    <Panel
                      title={`Cloudflare Tunnels in Account (${fullAccountData.tunnels.length})`}
                      icon={Server}
                    >
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                              <th className="px-3 py-2 font-semibold">Tunnel Name</th>
                              <th className="px-3 py-2 font-semibold">Status</th>
                              <th className="px-3 py-2 font-semibold">Hostnames</th>
                              <th className="px-3 py-2 font-semibold">CNAME Target</th>
                            </tr>
                          </thead>
                          <tbody>
                            {fullAccountData.tunnels.map((tun) => (
                              <tr key={tun.id} className="border-b border-border/50 last:border-0 hover:bg-accent/30">
                                <td className="px-3 py-2.5 text-xs font-semibold">{tun.name}</td>
                                <td className="px-3 py-2.5">
                                  <Pill tone={tun.status === "healthy" ? "success" : "muted"}>
                                    {tun.status}
                                  </Pill>
                                </td>
                                <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">
                                  {tun.hostname_count}
                                </td>
                                <td className="px-3 py-2.5 font-mono text-xs text-cyan">{tun.cname_target}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </Panel>
                  )}

                  {/* Account Tunnel Ingress Hostnames */}
                  {fullAccountData.tunnel_hostnames.length > 0 && (
                    <Panel
                      title={`Cloudflare Tunnel Public Hostnames (${fullAccountData.tunnel_hostnames.length})`}
                      icon={Server}
                    >
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                              <th className="px-3 py-2 font-semibold">Tunnel</th>
                              <th className="px-3 py-2 font-semibold">Hostname</th>
                              <th className="px-3 py-2 font-semibold">Origin Service</th>
                              <th className="px-3 py-2 font-semibold">CNAME Target</th>
                              <th className="px-3 py-2 text-right font-semibold">DNS Status</th>
                            </tr>
                          </thead>
                          <tbody>
                            {fullAccountData.tunnel_hostnames.map((th, idx) => {
                              const matchedZone = fullAccountData.zones.find((z) => z.zone_id === th.zone_id);
                              return (
                                <tr key={`${th.tunnel_id}-${th.hostname}-${idx}`} className="border-b border-border/50 last:border-0 hover:bg-accent/30">
                                  <td className="px-3 py-2.5 text-xs">
                                    <span className="font-semibold">{th.tunnel_name}</span>
                                    <span className="ml-1.5 text-muted-foreground">({th.tunnel_status})</span>
                                  </td>
                                  <td className="px-3 py-2.5 font-mono text-xs font-semibold text-cyan">{th.hostname}</td>
                                  <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">{th.service}</td>
                                  <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">{th.cname_target}</td>
                                  <td className="px-3 py-2.5 text-right">
                                    {th.has_dns_record ? (
                                      <Pill tone="success">CNAME Linked</Pill>
                                    ) : matchedZone ? (
                                      <Button
                                        size="sm"
                                        onClick={() =>
                                          openAddCloudRecordModal(matchedZone, th.hostname, th.cname_target, "CNAME")
                                        }
                                      >
                                        <Plus className="h-3.5 w-3.5" />
                                        Create CNAME
                                      </Button>
                                    ) : (
                                      <Pill tone="warning">No Zone Match</Pill>
                                    )}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </Panel>
                  )}
                </>
              )}
            </div>
          ) : (
            <div className="grid gap-5 lg:grid-cols-[310px_1fr]">
              <Panel title="Cloud Zones" icon={Cloud} className="h-fit space-y-3">
                {overview.cloud_zones.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-border p-5 text-center text-xs text-muted-foreground">
                    <p className="mb-3">
                      No Cloud DNS zones detected yet. Connect Cloudflare or DigitalOcean in Cloud Connect to manage live DNS zones here.
                    </p>
                    <Button asChild size="sm" variant="outline">
                      <Link to="/cloud">Connect Cloud DNS Provider</Link>
                    </Button>
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {overview.cloud_zones.map((z) => {
                      const key = `${z.connection_id}:${z.zone_id}`;
                      const active = selectedZone && `${selectedZone.connection_id}:${selectedZone.zone_id}` === key;
                      return (
                        <button
                          key={key}
                          type="button"
                          onClick={() => {
                            setSelectedZoneKey(key);
                            loadZoneRecords(z);
                          }}
                          className={cn(
                            "w-full rounded-xl border p-3.5 text-left transition",
                            active
                              ? "border-cyan bg-cyan/10"
                              : "border-border bg-secondary/40 hover:border-cyan/50"
                          )}
                        >
                          <div className="flex items-center gap-2.5">
                            <SkillIcon name={z.provider} size={24} fallbackIcon={Cloud} />
                            <div className="min-w-0 flex-1">
                              <div className="truncate font-display text-sm font-semibold">{z.name}</div>
                              <div className="truncate text-[11px] text-muted-foreground">
                                {z.connection_name} · {z.plan}
                              </div>
                            </div>
                            <Pill tone={z.status === "active" ? "success" : "warning"}>{z.status}</Pill>
                          </div>
                          {(z.panel_domains || []).length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-1">
                              {z.panel_domains!.slice(0, 3).map((pd) => (
                                <span
                                  key={pd}
                                  className="rounded bg-card px-1.5 py-0.5 font-mono text-[10px] text-cyan"
                                >
                                  {pd}
                                </span>
                              ))}
                            </div>
                          )}
                        </button>
                      );
                    })}
                  </div>
                )}
              </Panel>

              <Panel
                title={selectedZone ? `DNS Records · ${selectedZone.name}` : "DNS Records"}
                icon={Network}
                action={
                  selectedZone && (
                    <div className="flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={loadingRecords}
                        onClick={() => loadZoneRecords(selectedZone)}
                      >
                        {loadingRecords ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                        Reload
                      </Button>
                      <Button size="sm" onClick={() => openAddCloudRecordModal(selectedZone)}>
                        <Plus className="h-3.5 w-3.5" />
                        Add Record
                      </Button>
                    </div>
                  )
                }
              >
                {!selectedZone ? (
                  <p className="py-10 text-center text-sm text-muted-foreground">
                    Select a Cloud DNS zone on the left to inspect and configure live DNS records.
                  </p>
                ) : (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-secondary/40 px-3.5 py-2.5 text-xs">
                      <div className="flex flex-wrap items-center gap-3 text-muted-foreground">
                        <span>
                          Zone ID: <strong className="font-mono text-foreground">{selectedZone.zone_id}</strong>
                        </span>
                        {selectedZone.name_servers.length > 0 && (
                          <span>
                            Nameservers:{" "}
                            <strong className="font-mono text-foreground">
                              {selectedZone.name_servers.join(", ")}
                            </strong>
                          </span>
                        )}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <select
                          aria-label="Filter Cloud DNS record type"
                          className="h-8 rounded-lg border border-input bg-card px-2.5 text-xs"
                          value={recordTypeFilter}
                          onChange={(e) => setRecordTypeFilter(e.target.value)}
                        >
                          <option value="ALL">All Types</option>
                          {RECORD_TYPES.map((rt) => (
                            <option key={rt} value={rt}>
                              {rt}
                            </option>
                          ))}
                        </select>
                        <input
                          aria-label="Search Cloud DNS records"
                          className="h-8 rounded-lg border border-input bg-card px-2.5 text-xs outline-none focus:ring-2 focus:ring-ring"
                          placeholder="Filter name or target..."
                          value={recordSearch}
                          onChange={(e) => setRecordSearch(e.target.value)}
                        />
                      </div>
                    </div>

                    {recordsError && (
                      <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                        <p>{recordsError}</p>
                        {isScopeAuthErr(recordsError) && renderScopeHelp(selectedZone.name, zoneTokenDiag)}
                      </div>
                    )}

                    {!recordsError && zoneWarning && (
                      <div className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">
                        <p className="font-semibold">
                          Showing live DNS resolved via Cloudflare Authoritative Nameservers &amp; Tunnel Ingress (Read-Only):
                        </p>
                        <p className="mt-1 text-muted-foreground">{zoneWarning}</p>
                        {(zoneTokenDiag?.missing_zone_dns_scope || isScopeAuthErr(zoneWarning)) &&
                          renderScopeHelp(selectedZone.name, zoneTokenDiag)}
                      </div>
                    )}

                    {loadingRecords ? (
                      <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
                        <Loader2 className="h-4 w-4 animate-spin text-cyan" />
                        Loading live Cloud DNS records...
                      </div>
                    ) : filteredCloudRecords.length === 0 ? (
                      <p className="py-10 text-center text-sm text-muted-foreground">
                        No DNS records matched in this zone. Click "Add Record" to create one.
                      </p>
                    ) : (
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                              <th className="px-3 py-2 font-semibold">Type</th>
                              <th className="px-3 py-2 font-semibold">Name</th>
                              <th className="px-3 py-2 font-semibold">Content / Target</th>
                              <th className="px-3 py-2 font-semibold">TTL</th>
                              <th className="px-3 py-2 font-semibold">Proxy</th>
                              <th className="px-3 py-2 text-right font-semibold">Actions</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredCloudRecords.map((rec) => (
                              <tr key={rec.id} className="border-b border-border/50 last:border-0 hover:bg-accent/30">
                                <td className="px-3 py-2.5">
                                  <Pill tone="primary">{rec.type}</Pill>
                                </td>
                                <td className="px-3 py-2.5 font-mono text-xs font-semibold">{rec.name}</td>
                                <td className="max-w-[260px] truncate px-3 py-2.5 font-mono text-xs text-muted-foreground" title={rec.content}>
                                  {rec.priority !== null && rec.priority !== undefined ? `[${rec.priority}] ` : ""}
                                  {rec.content}
                                </td>
                                <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">
                                  {rec.ttl === 1 ? "Auto" : `${rec.ttl}s`}
                                </td>
                                <td className="px-3 py-2.5">
                                  <div className="flex flex-wrap gap-1">
                                    {selectedZone.provider === "cloudflare" &&
                                    ["A", "AAAA", "CNAME"].includes(rec.type) ? (
                                      <Pill tone={rec.proxied ? "warning" : "muted"}>
                                        {rec.proxied ? "Proxied" : "DNS Only"}
                                      </Pill>
                                    ) : (
                                      <span className="text-xs text-muted-foreground">-</span>
                                    )}
                                    {rec.read_only && <Pill tone="muted">Public NS</Pill>}
                                  </div>
                                </td>
                                <td className="px-3 py-2.5 text-right">
                                  <div className="flex justify-end gap-1.5">
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      title="Run DNS Lookup"
                                      onClick={() => handleLookup(rec.name, rec.type)}
                                    >
                                      <Search className="h-3.5 w-3.5" />
                                    </Button>
                                    {!rec.read_only && (
                                      <>
                                        <Button
                                          size="sm"
                                          variant="outline"
                                          title="Edit DNS Record"
                                          onClick={() => openEditCloudRecordModal(selectedZone, rec)}
                                        >
                                          <Pencil className="h-3.5 w-3.5" />
                                        </Button>
                                        <Button
                                          size="sm"
                                          variant="destructive"
                                          title="Delete DNS Record"
                                          onClick={() => handleDeleteCloudRecord(rec)}
                                        >
                                          <Trash2 className="h-3.5 w-3.5" />
                                        </Button>
                                      </>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </Panel>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: ALL PANEL & LOCAL DOMAINS */}
      {tab === "domains" && (
        <Panel
          title="All Domains Used on This Panel (Cloud + Local)"
          icon={Globe}
          action={
            <div className="flex flex-wrap gap-2">
              <select
                aria-label="Filter domains by source"
                className="h-9 rounded-lg border border-input bg-secondary/60 px-3 text-xs"
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
              >
                <option value="ALL">All Sources</option>
                <option value="Website">Websites</option>
                <option value="Deployment">Deployments</option>
                <option value="Tunnel">Network Tunnels</option>
                <option value="Local DNS">Local DNS</option>
              </select>
              <input
                aria-label="Search panel domains"
                className="h-9 rounded-lg border border-input bg-secondary/60 px-3 text-xs outline-none focus:ring-2 focus:ring-ring"
                placeholder="Search domains..."
                value={domainSearch}
                onChange={(e) => setDomainSearch(e.target.value)}
              />
            </div>
          }
        >
          {filteredDomains.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground">
              No panel domains found yet. Create a Website, Deployment, Network Tunnel, or Local DNS record.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="px-3 py-2 font-semibold">Domain</th>
                    <th className="px-3 py-2 font-semibold">Panel Sources &amp; Bindings</th>
                    <th className="px-3 py-2 font-semibold">Local / Hosts</th>
                    <th className="px-3 py-2 font-semibold">Cloud Zone Match</th>
                    <th className="px-3 py-2 text-right font-semibold">Configure DNS</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredDomains.map((d) => (
                    <tr key={d.domain} className="border-b border-border/50 last:border-0 hover:bg-accent/30">
                      <td className="px-3 py-3">
                        <div className="font-mono text-xs font-semibold text-foreground">{d.domain}</div>
                        <div className="mt-1 flex flex-wrap gap-1">
                          {d.sources.map((s) => (
                            <Pill key={s} tone={s === "Tunnel" ? "primary" : s === "Local DNS" ? "success" : "muted"}>
                              {s}
                            </Pill>
                          ))}
                        </div>
                      </td>
                      <td className="space-y-1 px-3 py-3 text-xs text-muted-foreground">
                        {d.website && (
                          <div>
                            Website: <strong className="text-foreground">{d.website.engine}</strong> · :{d.website.port}
                            {d.website.ssl ? " · SSL" : ""}
                          </div>
                        )}
                        {d.deployment && (
                          <div>
                            App: <strong className="text-foreground">{d.deployment.name}</strong> ({d.deployment.runtime}
                            {d.deployment.port ? ` :${d.deployment.port}` : ""})
                          </div>
                        )}
                        {d.tunnel && (
                          <div>
                            Tunnel: <strong className="text-foreground">{d.tunnel.name}</strong> ({d.tunnel.tunnel_type} →{" "}
                            {d.tunnel.local_target})
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-3 text-xs">
                        {d.hosts_ips.length > 0 ? (
                          <span className="inline-flex items-center gap-1 rounded-md border border-success/40 bg-success/10 px-2 py-0.5 font-mono text-[11px] text-success">
                            <CheckCircle2 className="h-3 w-3" />
                            {d.hosts_ips.join(", ")}
                          </span>
                        ) : d.local_records.length > 0 ? (
                          <span className="font-mono text-[11px] text-cyan">
                            Local: {d.local_records.map((r) => `${r.record_type}→${r.content}`).join(", ")}
                          </span>
                        ) : (
                          <span className="text-muted-foreground">Not mapped locally</span>
                        )}
                      </td>
                      <td className="px-3 py-3 text-xs">
                        {d.cloud_zone ? (
                          <span className="inline-flex items-center gap-1.5 rounded-md border border-cyan/30 bg-cyan/10 px-2 py-0.5 font-mono text-[11px] text-cyan">
                            <Cloud className="h-3 w-3" />
                            {d.cloud_zone.name} ({d.cloud_zone.provider})
                          </span>
                        ) : (
                          <span className="text-muted-foreground">
                            {d.is_local_only ? "Local TLD" : "No matching Cloud zone"}
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3 text-right">
                        <div className="flex flex-wrap justify-end gap-1.5">
                          <Button
                            size="sm"
                            variant="ghost"
                            title="Lookup DNS"
                            onClick={() => handleLookup(d.domain)}
                          >
                            <Search className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => openAddLocalModal(d.domain, d.recommended_ip)}
                          >
                            <HardDrive className="h-3.5 w-3.5" />
                            Local DNS
                          </Button>
                          {d.cloud_zone && (
                            <Button size="sm" onClick={() => pushDomainToCloud(d)}>
                              <UploadCloud className="h-3.5 w-3.5" />
                              Push to Cloud
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}

      {/* TAB 3: LOCAL DNS RECORDS & /etc/hosts */}
      {tab === "local" && (
        <div className="space-y-5">
          <Panel
            title="Local DNS Records & System Hosts Configurator"
            icon={HardDrive}
            action={
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" onClick={handleSyncPanelToLocal} disabled={syncingPanel}>
                  {syncingPanel ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}
                  Sync Panel Domains
                </Button>
                <Button size="sm" variant="outline" onClick={handleApplyHosts} disabled={applyingHosts}>
                  {applyingHosts ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Shield className="h-3.5 w-3.5" />}
                  Apply to {overview.host_info.hosts_file}
                </Button>
                <Button size="sm" onClick={() => openAddLocalModal()}>
                  <Plus className="h-3.5 w-3.5" />
                  Add Local Record
                </Button>
              </div>
            }
          >
            {hostsApplyResult && !hostsApplyResult.applied && (
              <div className="mb-4 space-y-2 rounded-xl border border-warning/40 bg-warning/10 p-3.5 text-xs">
                <div className="flex items-center justify-between gap-2 font-semibold text-warning">
                  <span>{hostsApplyResult.message}</span>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 text-xs"
                    onClick={() => {
                      navigator.clipboard.writeText(hostsApplyResult.command);
                      toast.success("Copied sudo apply command");
                    }}
                  >
                    <Copy className="h-3 w-3" />
                    Copy Command
                  </Button>
                </div>
                <pre className="overflow-x-auto rounded bg-background/80 p-2 font-mono text-[11px] text-foreground">
                  {hostsApplyResult.command}
                </pre>
              </div>
            )}

            {overview.local_records.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">
                No custom Local DNS records yet. Click "Sync Panel Domains" to import Websites, Deployments, and Tunnels or click "Add Local Record".
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
                      <th className="px-3 py-2 font-semibold">Type</th>
                      <th className="px-3 py-2 font-semibold">Hostname</th>
                      <th className="px-3 py-2 font-semibold">Zone</th>
                      <th className="px-3 py-2 font-semibold">Target / IP</th>
                      <th className="px-3 py-2 font-semibold">Hosts Sync</th>
                      <th className="px-3 py-2 font-semibold">Source</th>
                      <th className="px-3 py-2 text-right font-semibold">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overview.local_records.map((rec) => (
                      <tr key={rec.id} className="border-b border-border/50 last:border-0 hover:bg-accent/30">
                        <td className="px-3 py-2.5">
                          <Pill tone="primary">{rec.record_type}</Pill>
                        </td>
                        <td className="px-3 py-2.5 font-mono text-xs font-semibold">{rec.name}</td>
                        <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">{rec.zone}</td>
                        <td className="px-3 py-2.5 font-mono text-xs text-muted-foreground">{rec.content}</td>
                        <td className="px-3 py-2.5">
                          <Pill tone={rec.sync_hosts ? "success" : "muted"}>
                            {rec.sync_hosts ? "Included" : "DB Only"}
                          </Pill>
                        </td>
                        <td className="px-3 py-2.5 text-xs text-muted-foreground">{rec.source}</td>
                        <td className="px-3 py-2.5 text-right">
                          <div className="flex justify-end gap-1.5">
                            <Button size="sm" variant="outline" onClick={() => openEditLocalModal(rec)}>
                              <Pencil className="h-3.5 w-3.5" />
                            </Button>
                            <Button size="sm" variant="destructive" onClick={() => handleDeleteLocalRecord(rec)}>
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <div className="grid gap-5 lg:grid-cols-2">
            <Panel title={`System Hosts File (${overview.host_info.hosts_file})`} icon={Terminal}>
              <div className="max-h-72 space-y-1.5 overflow-y-auto font-mono text-xs">
                {overview.hosts_entries.length === 0 ? (
                  <p className="text-muted-foreground">No entries parsed from {overview.host_info.hosts_file}.</p>
                ) : (
                  overview.hosts_entries.map((entry) => (
                    <div
                      key={`${entry.line}-${entry.ip}-${entry.hostnames.join(",")}`}
                      className="flex items-start justify-between gap-2 rounded-lg border border-border/60 bg-secondary/40 px-3 py-1.5"
                    >
                      <span className="text-cyan">{entry.ip}</span>
                      <span className="flex-1 break-all text-foreground">{entry.hostnames.join(" ")}</span>
                      {entry.managed_by_crosspanel && <Pill tone="success">CrossPanel</Pill>}
                    </div>
                  ))
                )}
              </div>
            </Panel>

            <Panel
              title="Managed CrossPanel Hosts Block Preview"
              icon={Terminal}
              action={
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    navigator.clipboard.writeText(overview.managed_hosts_preview || "");
                    toast.success("Copied managed hosts block");
                  }}
                >
                  <Copy className="h-3.5 w-3.5" />
                  Copy Block
                </Button>
              }
            >
              <pre className="max-h-72 overflow-auto rounded-xl border border-border bg-secondary/60 p-3.5 font-mono text-xs text-foreground">
                {overview.managed_hosts_preview || "# Empty"}
              </pre>
            </Panel>
          </div>
        </div>
      )}

      {/* TAB 4: LIVE DNS LOOKUP */}
      {tab === "lookup" && (
        <Panel title="Live DNS Resolution & Diagnostics" icon={Search}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleLookup();
            }}
            className="mb-5 grid gap-3 sm:grid-cols-[1fr_140px_auto]"
          >
            <input
              aria-label="Lookup domain"
              className={`${inputCls} font-mono`}
              placeholder="e.g. app.crosspanel.dev or korktok-dashboard.localhost"
              value={lookupDomain}
              onChange={(e) => setLookupDomain(e.target.value)}
            />
            <select
              aria-label="Lookup record type"
              className={inputCls}
              value={lookupType}
              onChange={(e) => setLookupType(e.target.value)}
            >
              {RECORD_TYPES.map((rt) => (
                <option key={rt} value={rt}>
                  {rt}
                </option>
              ))}
            </select>
            <Btn type="submit" disabled={lookingUp}>
              {lookingUp ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
              Run Lookup
            </Btn>
          </form>

          {lookupResult && (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-border bg-secondary/40 p-3">
                  <div className="text-xs text-muted-foreground">Resolved IPs</div>
                  <div className="mt-1 font-mono text-xs font-semibold text-cyan">
                    {lookupResult.resolved_ips.length > 0
                      ? lookupResult.resolved_ips.join(", ")
                      : "Unresolved"}
                  </div>
                </div>
                <div className="rounded-xl border border-border bg-secondary/40 p-3">
                  <div className="text-xs text-muted-foreground">Hosts Matches</div>
                  <div className="mt-1 font-mono text-lg font-bold">{lookupResult.hosts_matches.length}</div>
                </div>
                <div className="rounded-xl border border-border bg-secondary/40 p-3">
                  <div className="text-xs text-muted-foreground">Local DNS Rows</div>
                  <div className="mt-1 font-mono text-lg font-bold">{lookupResult.local_records.length}</div>
                </div>
                <div className="rounded-xl border border-border bg-secondary/40 p-3">
                  <div className="text-xs text-muted-foreground">Panel Websites / Tunnels</div>
                  <div className="mt-1 font-mono text-lg font-bold">
                    {lookupResult.panel_website_count} / {lookupResult.panel_tunnel_count}
                  </div>
                </div>
              </div>

              {lookupResult.raw_output && (
                <div>
                  <div className="mb-1.5 text-xs font-semibold text-muted-foreground">
                    Resolver Output ({lookupResult.tool_used})
                  </div>
                  <pre className="max-h-80 overflow-auto rounded-xl border border-border bg-secondary/60 p-4 font-mono text-xs">
                    {lookupResult.raw_output}
                  </pre>
                </div>
              )}
            </div>
          )}
        </Panel>
      )}

      {/* CLOUD DNS RECORD MODAL */}
      <Dialog open={cloudModalOpen} onOpenChange={setCloudModalOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>
              {editingCloudRecordId ? "Edit Cloud DNS Record" : "Add Cloud DNS Record"}
              {cloudModalTargetZone ? ` · ${cloudModalTargetZone.name}` : ""}
            </DialogTitle>
            <DialogDescription>
              Manage live DNS records directly on{" "}
              {cloudModalTargetZone?.connection_name || "your Cloud DNS provider"}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveCloudRecord} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>Record Type</span>
                <select
                  aria-label="Cloud DNS record type"
                  className={inputCls}
                  value={cloudForm.type}
                  onChange={(e) => {
                    const nextType = e.target.value;
                    setCloudForm({
                      ...cloudForm,
                      type: nextType,
                      proxied:
                        cloudModalTargetZone?.provider === "cloudflare" &&
                        ["A", "AAAA", "CNAME"].includes(nextType)
                          ? cloudForm.proxied
                          : false,
                    });
                  }}
                >
                  {RECORD_TYPES.map((rt) => (
                    <option key={rt} value={rt}>
                      {rt}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>TTL (1 = Auto)</span>
                <select
                  aria-label="Cloud DNS TTL"
                  className={inputCls}
                  value={String(cloudForm.ttl)}
                  onChange={(e) => setCloudForm({ ...cloudForm, ttl: Number(e.target.value) })}
                >
                  <option value="1">Auto (1)</option>
                  <option value="60">1 min (60s)</option>
                  <option value="300">5 min (300s)</option>
                  <option value="1800">30 min (1800s)</option>
                  <option value="3600">1 hour (3600s)</option>
                  <option value="86400">1 day (86400s)</option>
                </select>
              </label>
            </div>

            <label className="block space-y-1.5 text-sm">
              <span>Record Name (Hostname or @)</span>
              <input
                required
                aria-label="Cloud DNS record name"
                className={`${inputCls} font-mono`}
                placeholder={cloudModalTargetZone ? `sub.${cloudModalTargetZone.name}` : "app.example.com"}
                value={cloudForm.name}
                onChange={(e) => setCloudForm({ ...cloudForm, name: e.target.value })}
              />
            </label>

            <label className="block space-y-1.5 text-sm">
              <span>Content / IPv4 / Target</span>
              <input
                required
                aria-label="Cloud DNS record content"
                className={`${inputCls} font-mono`}
                placeholder="203.0.113.10 or target.cfargotunnel.com"
                value={cloudForm.content}
                onChange={(e) => setCloudForm({ ...cloudForm, content: e.target.value })}
              />
            </label>

            {["MX", "SRV"].includes(cloudForm.type) && (
              <label className="block space-y-1.5 text-sm">
                <span>Priority</span>
                <input
                  type="number"
                  className={inputCls}
                  value={cloudForm.priority ?? 10}
                  onChange={(e) => setCloudForm({ ...cloudForm, priority: Number(e.target.value) })}
                />
              </label>
            )}

            {cloudModalTargetZone?.provider === "cloudflare" &&
              ["A", "AAAA", "CNAME"].includes(cloudForm.type) && (
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={cloudForm.proxied}
                    onChange={(e) => setCloudForm({ ...cloudForm, proxied: e.target.checked })}
                  />
                  <span>Proxy through Cloudflare Edge (Orange Cloud)</span>
                </label>
              )}

            <label className="block space-y-1.5 text-sm">
              <span>Comment (optional)</span>
              <input
                className={inputCls}
                placeholder="CrossPanel website or tunnel record"
                value={cloudForm.comment || ""}
                onChange={(e) => setCloudForm({ ...cloudForm, comment: e.target.value })}
              />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setCloudModalOpen(false)}>
                Cancel
              </Button>
              <Btn type="submit" disabled={savingCloud}>
                {savingCloud && <Loader2 className="h-4 w-4 animate-spin" />}
                {editingCloudRecordId ? "Save Changes" : "Create Record"}
              </Btn>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* LOCAL DNS RECORD MODAL */}
      <Dialog open={localModalOpen} onOpenChange={setLocalModalOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>
              {editingLocalId !== null ? "Edit Local DNS Record" : "Add Local DNS Record"}
            </DialogTitle>
            <DialogDescription>
              Configure local domain mappings for Websites, Deployments, Tunnels, and system hosts
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSaveLocalRecord} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>Record Type</span>
                <select
                  aria-label="Local DNS record type"
                  className={inputCls}
                  value={localForm.record_type}
                  onChange={(e) => setLocalForm({ ...localForm, record_type: e.target.value })}
                >
                  {RECORD_TYPES.map((rt) => (
                    <option key={rt} value={rt}>
                      {rt}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>TTL (seconds)</span>
                <input
                  type="number"
                  className={inputCls}
                  value={localForm.ttl}
                  onChange={(e) => setLocalForm({ ...localForm, ttl: Number(e.target.value || 300) })}
                />
              </label>
            </div>

            <label className="block space-y-1.5 text-sm">
              <span>Domain / Hostname</span>
              <input
                required
                aria-label="Local DNS hostname"
                className={`${inputCls} font-mono`}
                placeholder="app.localhost or dev.example.com"
                value={localForm.name}
                onChange={(e) => setLocalForm({ ...localForm, name: e.target.value })}
              />
            </label>

            <label className="block space-y-1.5 text-sm">
              <span>Target IP / CNAME / Value</span>
              <input
                required
                aria-label="Local DNS content"
                className={`${inputCls} font-mono`}
                placeholder="127.0.0.1"
                value={localForm.content}
                onChange={(e) => setLocalForm({ ...localForm, content: e.target.value })}
              />
            </label>

            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={localForm.sync_hosts}
                onChange={(e) => setLocalForm({ ...localForm, sync_hosts: e.target.checked })}
              />
              <span>Include in managed {overview.host_info.hosts_file} block</span>
            </label>

            <label className="block space-y-1.5 text-sm">
              <span>Notes (optional)</span>
              <input
                className={inputCls}
                placeholder="Linked Website / Deployment note"
                value={localForm.notes || ""}
                onChange={(e) => setLocalForm({ ...localForm, notes: e.target.value })}
              />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setLocalModalOpen(false)}>
                Cancel
              </Button>
              <Btn type="submit" disabled={savingLocal}>
                {savingLocal && <Loader2 className="h-4 w-4 animate-spin" />}
                {editingLocalId !== null ? "Save Changes" : "Save Local Record"}
              </Btn>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
