export type DnsRecordType = "A" | "AAAA" | "CNAME" | "TXT" | "MX" | "SRV" | "NS" | "CAA" | "PTR" | string;

export interface DnsHostInfo {
  hostname: string;
  local_ip: string;
  os_type: string;
  hosts_file: string;
  hosts_writable: boolean;
  managed_hosts_file: string;
}

export interface DnsCloudConnection {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  status: "connected" | "error" | "pending" | string;
  masked_token: string;
  last_message: string;
  meta?: Record<string, unknown>;
}

export interface DnsCloudZone {
  zone_id: string;
  name: string;
  status: string;
  plan: string;
  name_servers: string[];
  account_id: string;
  account_name: string;
  connection_id: number;
  connection_name: string;
  provider: string;
  paused: boolean;
  panel_domains?: string[];
  record_count?: number;
  dnssec?: {
    status: string;
    ds?: string;
    algorithm?: string;
    key_tag?: number | null;
  } | null;
}

export interface DnsCloudRecord {
  id: string;
  zone_id: string;
  zone_name?: string;
  type: DnsRecordType;
  name: string;
  content: string;
  ttl: number;
  proxied: boolean;
  priority?: number | null;
  comment?: string;
  modified_on?: string | null;
  read_only?: boolean;
  source?: string;
}

export interface DnsTokenDiagnostics {
  token_id: string;
  token_name: string;
  status: string;
  account_policies: number;
  zone_policies: number;
  has_zone_dns_perm: boolean;
  missing_zone_dns_scope: boolean;
  summary: string;
}

export interface DnsCloudTunnelSummary {
  id: string;
  name: string;
  status: string;
  tun_type: string;
  remote_config: boolean;
  cname_target: string;
  hostname_count: number;
}

export interface DnsTunnelHostnameItem {
  tunnel_id: string;
  tunnel_name: string;
  tunnel_status: string;
  hostname: string;
  service: string;
  cname_target: string;
  has_dns_record: boolean;
  zone_id: string;
  zone_name: string;
}

export interface DnsFullAccountResponse {
  connection: DnsCloudConnection;
  account_id: string;
  accounts: Array<{ id: string; name: string }>;
  zones: DnsCloudZone[];
  records: DnsCloudRecord[];
  tunnels?: DnsCloudTunnelSummary[];
  tunnel_hostnames: DnsTunnelHostnameItem[];
  source_mode?: string;
  token_diagnostics?: DnsTokenDiagnostics | null;
  summary: {
    total_zones: number;
    total_records: number;
    proxied_count: number;
    dns_only_count: number;
    tunnel_count: number;
    tunnel_hostname_count: number;
    by_type: Record<string, number>;
  };
  bind_export: string;
  warnings: string[];
}

export interface LocalDnsRecordItem {
  id: number;
  zone: string;
  name: string;
  record_type: DnsRecordType;
  content: string;
  ttl: number;
  priority?: number | null;
  sync_hosts: boolean;
  source: string;
  notes: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface PanelDomainItem {
  domain: string;
  sources: string[];
  website?: {
    id: number;
    domain: string;
    project_type: string;
    engine: string;
    port: string;
    target: string;
    ssl: boolean;
    active: boolean;
  } | null;
  deployment?: {
    id: number;
    name: string;
    domain: string;
    port: number | null;
    runtime: string;
    status: string;
  } | null;
  tunnel?: {
    id: string;
    name: string;
    tunnel_type: string;
    remote_url: string;
    local_target: string;
    status: string;
    cloud_tunnel_id: string;
    cloud_dns_record_id: string;
  } | null;
  local_records: LocalDnsRecordItem[];
  hosts_ips: string[];
  cloud_zone?: DnsCloudZone | null;
  is_local_only: boolean;
  recommended_ip: string;
}

export interface HostsFileEntry {
  line: number;
  ip: string;
  hostnames: string[];
  comment: string;
  managed_by_crosspanel: boolean;
}

export interface DnsOverviewResponse {
  host_info: DnsHostInfo;
  cloud_connections: DnsCloudConnection[];
  cloud_zones: DnsCloudZone[];
  cloud_warnings: Array<{ connection_id: number; connection_name: string; error: string }>;
  panel_domains: PanelDomainItem[];
  local_records: LocalDnsRecordItem[];
  hosts_entries: HostsFileEntry[];
  managed_hosts_preview: string;
  apply_hosts_command: string;
}

export interface DnsCloudRecordPayload {
  type: string;
  name: string;
  content: string;
  ttl: number;
  proxied: boolean;
  priority?: number | null | undefined;
  comment?: string | undefined;
}

export interface LocalDnsRecordPayload {
  zone?: string | undefined;
  name: string;
  record_type: string;
  content: string;
  ttl: number;
  priority?: number | null | undefined;
  sync_hosts: boolean;
  source?: string | undefined;
  notes?: string | undefined;
}

export interface DnsLookupResponse {
  domain: string;
  record_type: string;
  resolved_ips: string[];
  tool_used: string;
  raw_output: string;
  hosts_matches: HostsFileEntry[];
  local_records: LocalDnsRecordItem[];
  panel_website_count: number;
  panel_tunnel_count: number;
}
