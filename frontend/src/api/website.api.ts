import { apiClient } from "./client";

export interface WebsiteItem {
  id: number;
  domain: string;
  projectType: string;
  root: string;
  runtime: string;
  engine: string;
  mode?: "Native" | "Docker" | undefined;
  port: string;
  target: string;
  proxyPath: string;
  host: string;
  websocket: boolean;
  timeout: string;
  ssl: boolean;
  redirect: boolean;
  index: string;
  notes: string;
  active: boolean;
  envEnabled: boolean;
  envContent?: string | undefined;
  envVars: string;
  database: string;
  serverConfigs: Record<string, string>;
  sourceApp?: string | null | undefined;
  isWordPress?: boolean | undefined;
  sslCertPath?: string | null | undefined;
  sslKeyPath?: string | null | undefined;
}

export interface ServerConfigTestResponse {
  success: boolean;
  syntax_ok: boolean;
  engine: string;
  binary_found: boolean;
  binary_path?: string | null;
  output: string;
  warnings?: string[];
  message: string;
}

export interface ServerConfigApplyResponse {
  success: boolean;
  syntax_ok?: boolean;
  reloaded?: boolean;
  binary_found?: boolean;
  binary_path?: string | null;
  written_paths: string[];
  warnings?: string[];
  requires_terminal?: boolean;
  command?: string | null;
  output: string;
  message: string;
}

export interface WordPressInfo {
  is_wordpress: boolean;
  version: string;
  has_config: boolean;
  has_sample: boolean;
  maintenance: boolean;
  wp_debug: boolean;
  db_name: string;
  db_user: string;
  db_host: string;
  plugins: string[];
  themes: string[];
  site_url: string;
  admin_url: string;
}

export interface DnsSetupRecord {
  type: "A" | "CNAME" | "AAAA" | "TXT" | string;
  host: string;
  fqdn: string;
  value: string;
  ttl: string;
  recommended: boolean;
  note: string;
}

export interface DomainDnsInfo {
  domain: string;
  apex_domain: string;
  host_label: string;
  is_subdomain: boolean;
  is_local: boolean;
  public_ip: string;
  host_ip: string;
  server_ip: string;
  resolved_ips: string[];
  resolved_cnames: string[];
  dns_matched: boolean;
  dns_record_hint: string;
  records: DnsSetupRecord[];
}

export type WebsitePayload = Omit<WebsiteItem, "id">;

export const websiteApi = {
  list: () => apiClient.get<WebsiteItem[]>("/websites"),
  create: (payload: WebsitePayload) => apiClient.post<WebsiteItem>("/websites", payload),
  update: (id: number, payload: WebsitePayload) => apiClient.put<WebsiteItem>(`/websites/${id}`, payload),
  toggle: (id: number) => apiClient.post<WebsiteItem>(`/websites/${id}/toggle`),
  remove: (id: number) => apiClient.delete<{ success: boolean; id: number }>(`/websites/${id}`),
  testConfig: (id: number, engine: string, config: string) =>
    apiClient.post<ServerConfigTestResponse>(`/websites/${id}/test-config`, { engine, config }),
  applyConfig: (id: number, engine: string, config: string) =>
    apiClient.post<ServerConfigApplyResponse>(`/websites/${id}/apply-config`, { engine, config }),
  getWordPress: (id: number) => apiClient.get<WordPressInfo>(`/websites/${id}/wordpress`),
  wordPressAction: (id: number, payload: Record<string, unknown>) =>
    apiClient.post<{ success: boolean; message: string; maintenance?: boolean; wp_debug?: boolean }>(`/websites/${id}/wordpress/action`, payload),
  getDnsInfo: (domain = "") =>
    apiClient.get<DomainDnsInfo>(`/websites/dns-info?domain=${encodeURIComponent(domain)}`),
  connectDomain: (id: number, domain: string) =>
    apiClient.post<DomainDnsInfo & { success: boolean; website: WebsiteItem }>(`/websites/${id}/connect-domain`, { domain }),
  issueSsl: (id: number) =>
    apiClient.post<{ success: boolean; domain: string; issuer: string; cert_path: string; key_path: string; valid_until: string; message: string; website: WebsiteItem }>(`/websites/${id}/issue-ssl`),
  getLogs: (id: number, lines = 150) =>
    apiClient.get<{ domain: string; root: string; sources: string[]; logs: string[]; text: string }>(`/websites/${id}/logs?lines=${lines}`),
};
