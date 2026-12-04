import { apiClient } from "./client";

export interface WafConfig {
  enabled: boolean;
  mode: "Block" | "Monitor only" | "Challenge";
  cc_limit: number;
  block_duration: number;
  features: Record<string, boolean>;
  blocked_regions: string[];
  site_states: Record<string, boolean>;
}

export interface WafNginxStatus {
  installed: boolean;
  running: boolean;
  version: string;
  binary: string;
  config_path: string;
  config_ok: boolean | null;
}

export interface WafSiteItem {
  name: string;
  server: string;
  source: string;
  status: string;
  requests: number;
  blocked: number;
  protected: boolean;
}

export interface WafEventItem {
  id: number;
  time: string;
  timestamp?: string;
  ip: string;
  site: string;
  type: string;
  region: string;
  path: string;
  action: string;
  rule?: string;
  user_agent?: string;
  source?: string;
}

export interface WafIpRule {
  id: number;
  address: string;
  list: "Blacklist" | "Whitelist";
  note: string;
  enabled: boolean;
  created_at?: string;
}

export interface WafCustomRule {
  id: number;
  name: string;
  field: "URL" | "User-Agent" | "Body" | "Header";
  operator: "Contains" | "Equals" | "Regex";
  value: string;
  action: "Block" | "Challenge" | "Log only";
  enabled: boolean;
}

export interface WafMapPoint {
  ip: string;
  count: number;
  region: string;
  lat: number;
  lon: number;
  type: string;
  action: string;
}

export interface WafOverviewResponse {
  config: WafConfig;
  nginx: WafNginxStatus;
  summary: {
    requests_today: number;
    allowed_today: number;
    blocked_today: number;
    block_rate: number;
    nginx_websites: number;
    total_websites: number;
    total_events: number;
    active_custom_rules: number;
    blacklisted_ips: number;
    whitelisted_ips: number;
    last_scan: string | null;
    lines_scanned: number;
    files_scanned_count: number;
  };
  sites: WafSiteItem[];
  traffic: Array<{ hour: string; allowed: number; blocked: number }>;
  events: WafEventItem[];
  ip_rules: WafIpRule[];
  custom_rules: WafCustomRule[];
  regions: Array<{ name: string; count: number }>;
  top_ips: Array<{ ip: string; count: number; region: string }>;
  map_points?: WafMapPoint[];
  server_location?: { label: string; lat: number; lon: number };
  attack_breakdown: Array<{ type: string; count: number; action: string }>;
}

export interface WafScanResult {
  success: boolean;
  lines_scanned: number;
  files_scanned: string[];
  new_threats: number;
  total_events: number;
  last_scan: string;
}

export interface WafTestResult {
  verdict: {
    matched: boolean;
    action: string;
    type: string;
    rule: string;
  };
  recorded_event: WafEventItem | null;
}

export const wafApi = {
  getOverview: () => apiClient.get<WafOverviewResponse>("/waf/overview"),

  updateConfig: (patch: Partial<WafConfig>) =>
    apiClient.put<{ success: boolean; config: WafConfig }>("/waf/config", patch),

  scanLogs: () => apiClient.post<WafScanResult>("/waf/scan"),

  clearEvents: () => apiClient.delete<{ success: boolean }>("/waf/events"),

  createIpRule: (payload: { address: string; list: "Blacklist" | "Whitelist"; note?: string; enabled?: boolean }) =>
    apiClient.post<{ success: boolean; rule: WafIpRule; ip_rules: WafIpRule[] }>("/waf/ip-rules", payload),

  updateIpRule: (ruleId: number, patch: Partial<Omit<WafIpRule, "id">>) =>
    apiClient.put<{ success: boolean; rule: WafIpRule; ip_rules: WafIpRule[] }>(`/waf/ip-rules/${ruleId}`, patch),

  deleteIpRule: (ruleId: number) =>
    apiClient.delete<{ success: boolean; ip_rules: WafIpRule[] }>(`/waf/ip-rules/${ruleId}`),

  createCustomRule: (payload: Omit<WafCustomRule, "id">) =>
    apiClient.post<{ success: boolean; rule: WafCustomRule; custom_rules: WafCustomRule[] }>("/waf/rules", payload),

  updateCustomRule: (ruleId: number, patch: Partial<Omit<WafCustomRule, "id">>) =>
    apiClient.put<{ success: boolean; rule: WafCustomRule; custom_rules: WafCustomRule[] }>(`/waf/rules/${ruleId}`, patch),

  deleteCustomRule: (ruleId: number) =>
    apiClient.delete<{ success: boolean; custom_rules: WafCustomRule[] }>(`/waf/rules/${ruleId}`),

  testPayload: (payload: {
    ip: string;
    site?: string;
    path: string;
    user_agent?: string;
    body?: string;
    record_event?: boolean;
  }) => apiClient.post<WafTestResult>("/waf/test", payload),

  getNginxConfig: () =>
    apiClient.get<{ path: string; content: string; nginx: WafNginxStatus }>("/waf/nginx-config"),
};
