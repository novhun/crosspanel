import { apiClient } from "./client";
import type {
  SystemStatus,
  FirewallRule,
  FirewallStatus,
  FirewallActionResult,
  ProcessInfo,
  HardwareDiagnostics,
} from "@/types/system.types";

export interface MetricPoint {
  timestamp: string;
  cpu: number;
  ram: number;
  ram_used_gb: number;
  disk: number;
  disk_used_gb: number;
  net_up_kbps: number;
  net_down_kbps: number;
  net_sent_gb: number;
  net_recv_gb: number;
  disk_read_mbps: number;
  disk_write_mbps: number;
  load_avg: number;
}

export interface MetricAggregate {
  current: number;
  avg: number;
  min: number;
  max: number;
}

export interface MetricsHistoryResponse {
  range: string;
  start: string;
  end: string;
  bucket_seconds: number;
  raw_samples: number;
  total_stored_samples?: number;
  storage_bytes?: number;
  storage_formatted?: string;
  retention_days?: number;
  retention_enabled?: boolean;
  point_count: number;
  host: {
    hostname: string;
    os: string;
    uptime_hours: number;
    cpu_cores: number;
    ram_used_gb: number;
    ram_total_gb: number;
    disk_used_gb: number;
    disk_total_gb: number;
    disk_percent: number;
  };
  summary: {
    cpu: MetricAggregate;
    ram: MetricAggregate;
    disk: MetricAggregate;
    net_up_kbps: MetricAggregate;
    net_down_kbps: MetricAggregate;
    disk_read_mbps: MetricAggregate;
    disk_write_mbps: MetricAggregate;
    total_sent_gb: number;
    total_recv_gb: number;
  };
  points: MetricPoint[];
}

export interface LogRetentionPolicy {
  enabled: boolean;
  retention_days: number;
  metrics_retention_days: number;
  include_project_logs: boolean;
  last_cleanup_at?: string | null;
  last_freed_bytes: number;
  last_freed_formatted: string;
}

export interface LogCategoryStorage {
  category: string;
  bytes: number;
  formatted: string;
  cleanable_bytes: number;
  cleanable_formatted: string;
  file_count: number;
  writable_files: number;
  clearable: boolean;
}

export interface LogStorageResponse {
  total_bytes: number;
  total_formatted: string;
  file_logs_bytes: number;
  file_logs_formatted: string;
  cleanable_bytes: number;
  cleanable_formatted: string;
  total_files: number;
  metrics_samples_count: number;
  metrics_bytes: number;
  metrics_formatted: string;
  by_category: LogCategoryStorage[];
  retention: LogRetentionPolicy;
}

export interface LogCleanResponse {
  success: boolean;
  category: string;
  older_than_days?: number | null;
  cleared_files: string[];
  deleted_metric_rows: number;
  freed_bytes: number;
  freed_formatted: string;
  message: string;
}

export interface ReleaseAsset {
  name: string;
  size: number;
  download_url: string;
}

export interface ReleaseInfo {
  tag: string;
  version: string;
  name: string;
  published_at?: string;
  prerelease?: boolean;
  html_url: string;
  body?: string;
  is_current?: boolean;
  is_newer?: boolean;
  has_os_bundle?: boolean;
  os_asset_name?: string | null;
  os_asset_url?: string | null;
  os_asset_size?: number;
  checksums_url?: string | null;
  zipball_url?: string;
  assets?: ReleaseAsset[];
  source?: "github-release" | "github-tag" | "git-tag";
}

export interface UpdateCheckResponse {
  success: boolean;
  method: string;
  repo_url: string;
  releases_url?: string;
  branch?: string;
  local_commit?: string;
  remote_commit?: string;
  commits_behind?: number;
  update_available: boolean;
  release_update_available?: boolean;
  current_version?: string;
  running_version?: string;
  current_tag?: string;
  restart_required?: boolean;
  host_os?: string;
  host_arch?: string;
  latest_version?: string | null;
  latest_tag?: string | null;
  latest_release?: ReleaseInfo | null;
  releases?: ReleaseInfo[];
  latest_message?: string;
  error?: string;
}

export interface UpdateApplyResponse {
  success: boolean;
  task_id?: string;
  repo_url: string;
  previous_version?: string;
  installed_version?: string;
  target_tag?: string | null;
  restart_required?: boolean;
  steps: Array<{ step: string; success: boolean; output: string }>;
  message: string;
}

export const systemApi = {
  getStatus: () => apiClient.get<SystemStatus>("/system/status"),

  getMetricsHistory: (
    params: { range?: string; start_date?: string; end_date?: string } = {},
    options?: { silent?: boolean }
  ) => {
    const qs = new URLSearchParams();
    if (params.range) qs.set("range", params.range);
    if (params.start_date) qs.set("start_date", params.start_date);
    if (params.end_date) qs.set("end_date", params.end_date);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiClient.get<MetricsHistoryResponse>(`/system/metrics/history${suffix}`, options);
  },

  triggerMetricsSample: () =>
    apiClient.post<{ success: boolean; recorded_at: string; cpu_percent: number; ram_percent: number; disk_percent: number }>(
      "/system/metrics/sample"
    ),

  clearMetricsHistory: () =>
    apiClient.delete<{ success: boolean; message: string }>("/system/metrics/history"),

  getFirewallStatus: () => apiClient.get<FirewallStatus>("/system/firewall/status"),

  getFirewallRules: () => apiClient.get<FirewallRule[]>("/system/firewall"),

  addFirewallRule: (rule: Omit<FirewallRule, "id" | "created_at">) =>
    apiClient.post<
      { success?: boolean; rule?: FirewallRule; os_result?: FirewallActionResult } & Partial<FirewallRule>
    >("/system/firewall", rule),

  toggleFirewallRule: (ruleId: number) =>
    apiClient.patch<{ success: boolean; enabled: boolean; os_result?: FirewallActionResult }>(
      `/system/firewall/${ruleId}/toggle`
    ),

  applyFirewallRules: (useAdminPrompt = false) =>
    apiClient.post<{ success: boolean; os_result: FirewallActionResult; status: FirewallStatus }>(
      "/system/firewall/apply",
      { use_admin_prompt: useAdminPrompt },
      { timeoutMs: 60000 }
    ),

  toggleFirewallSetting: (
    setting: "firewall" | "stealth" | "block_all" | "allow_signed",
    enabled: boolean,
    useAdminPrompt = false
  ) =>
    apiClient.post<{ success: boolean; os_result: FirewallActionResult; status: FirewallStatus }>(
      "/system/firewall/toggle",
      { setting, enabled, use_admin_prompt: useAdminPrompt },
      { timeoutMs: 60000 }
    ),

  manageMacFirewallApp: (appPath: string, action: "allow" | "block" | "remove", useAdminPrompt = false) =>
    apiClient.post<{ success: boolean; os_result: FirewallActionResult; status: FirewallStatus }>(
      "/system/firewall/mac-app",
      { app_path: appPath, action, use_admin_prompt: useAdminPrompt },
      { timeoutMs: 60000 }
    ),

  deleteFirewallRule: (ruleId: number | string) =>
    apiClient.delete<{ success?: boolean; os_result?: FirewallActionResult }>(
      `/system/firewall/${encodeURIComponent(String(ruleId))}`
    ),

  getProcesses: () => apiClient.get<ProcessInfo[]>("/system/processes"),

  getDiagnostics: () => apiClient.get<HardwareDiagnostics>("/system/diagnostics"),

  getLogs: (lines = 100, category = "All") =>
    apiClient.get<{
      category?: string;
      available_categories?: string[];
      sources?: string[];
      summary?: {
        total: number;
        info: number;
        warning: number;
        error: number;
        by_category?: Record<string, number>;
      };
      logs: string[];
      entries?: Array<{
        id: number;
        time: string;
        category: "System" | "Service" | "Website" | "Database" | "Terminal" | "SSH" | "FTP" | "Panel";
        source: string;
        level: "Info" | "Warning" | "Error";
        message: string;
        detail: string;
      }>;
    }>(`/system/logs?lines=${lines}&category=${encodeURIComponent(category)}`),

  clearLogs: (category: string) =>
    apiClient.post<{ success: boolean; cleared: string[]; freed_bytes?: number; freed_formatted?: string; category: string; message?: string }>(
      `/system/logs/clear?category=${encodeURIComponent(category)}`,
    ),

  getLogStorage: () => apiClient.get<LogStorageResponse>("/system/logs/storage"),

  updateLogRetention: (payload: {
    enabled?: boolean;
    retention_days?: number;
    metrics_retention_days?: number;
    include_project_logs?: boolean;
  }) =>
    apiClient.put<{ success: boolean; retention: LogRetentionPolicy; message: string }>(
      "/system/logs/retention",
      payload,
    ),

  cleanLogs: (payload: { category?: string; older_than_days?: number | null; include_metrics?: boolean }) =>
    apiClient.post<LogCleanResponse>("/system/logs/clean", payload),

  checkUpdates: () =>
    apiClient.get<UpdateCheckResponse>("/system/updates/check"),

  listReleases: (limit = 15) =>
    apiClient.get<{
      success: boolean;
      current_version: string;
      running_version: string;
      current_tag: string;
      host_os: string;
      host_arch: string;
      repo_url: string;
      releases_url: string;
      latest_release: ReleaseInfo | null;
      latest_version: string | null;
      latest_tag: string | null;
      release_update_available: boolean;
      releases: ReleaseInfo[];
      error?: string | null;
    }>(`/system/updates/releases?limit=${limit}`),

  applyUpdate: (payload?: { tag?: string | undefined; source?: "auto" | "release" | "branch"; skip_build?: boolean }) =>
    apiClient.post<UpdateApplyResponse>("/system/updates/apply", payload, { timeoutMs: 300000 }),

  restartPanel: () =>
    apiClient.post<{ success: boolean; message: string }>("/system/restart"),

  setTargetOS: (target_os: "auto" | "windows" | "linux" | "mac") =>
    apiClient.post<{ success: boolean; target_os: string; message: string }>("/system/target-os", { target_os }),

  getIoStats: (nic = "All") =>
    apiClient.get<{
      upstream_kbps: number;
      downstream_kbps: number;
      sent_gb: number;
      received_gb: number;
      read_mbps: number;
      write_mbps: number;
      interfaces: string[];
      disks: Array<{
        name: string;
        device: string;
        used_gb: number;
        capacity_gb: number;
      }>;
    }>(`/system/io-stats?nic=${encodeURIComponent(nic)}`),
};
