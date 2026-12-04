import { apiClient } from "./client";
import type { CronTaskType, Cycle, NotifyMode, ShellOption } from "@/components/cp/cron-data";

export interface CronShellInfo {
  id: string;
  path: string;
  default: boolean;
}

export interface CronSchedulerStatus {
  running: boolean;
  started_at: string | null;
  last_tick: string | null;
  tick_count: number;
  running_task_ids: number[];
}

export interface CronOsInfo {
  host_os: "linux" | "mac" | "windows" | string;
  platform: string;
  hostname: string;
  architecture: string;
  current_user: string;
  is_privileged: boolean;
  default_shell: string;
  available_shells: CronShellInfo[];
  native_backend: string;
  native_available: boolean;
  native_label: string;
  native_detail: string;
  native_daemon_running: boolean;
  supported_os_targets: string[];
  builtin_scheduler: CronSchedulerStatus;
}

export interface CronTaskRecord {
  id: number;
  name: string;
  type: CronTaskType;
  task_type: CronTaskType;
  cycle: Cycle;
  times: string[];
  day: string;
  schedule: string;
  cron_expression: string;
  cron_expressions: string[];
  schedule_label: string;
  user: string;
  timezone: string;
  shell: ShellOption;
  working_dir: string;
  script: string;
  command: string;
  category: string;
  timeout_seconds: number;
  max_retries: number;
  enabled: boolean;
  sync_os: boolean;
  os_sync_backend: string;
  os_sync_ref: string;
  os_sync_status: "panel_only" | "synced" | "error" | string;
  os_sync_error: string;
  notify_chatops: boolean;
  notify_on: NotifyMode;
  notify_channels: string[];
  target_url: string;
  http_method: string;
  http_headers: Record<string, string>;
  http_body: string;
  target_path: string;
  backup_dest: string;
  backup_storage_id: number | null;
  backup_remote_path: string;
  retention_count: number;
  run_count: number;
  last_run: string | null;
  last_status: string;
  last_output: string;
  last_duration_ms: number;
  last_exit_code: number | null;
  next_run: string | null;
  upcoming_runs: string[];
  created_at: string | null;
  updated_at: string | null;
}

export interface CronTaskPayload {
  name: string;
  type: CronTaskType;
  cycle: Cycle;
  times: string[];
  day: string;
  cron_expression?: string;
  user: string;
  timezone: string;
  shell: ShellOption;
  working_dir?: string;
  script: string;
  category?: string;
  timeout_seconds?: number;
  max_retries?: number;
  enabled: boolean;
  sync_os?: boolean;
  notify_chatops?: boolean;
  notify_on?: NotifyMode;
  notify_channels?: string[];
  target_url?: string;
  http_method?: string;
  http_headers?: Record<string, string>;
  http_body?: string;
  target_path?: string;
  backup_dest?: string;
  backup_storage_id?: number | null;
  backup_remote_path?: string;
  retention_count?: number;
}

export interface CronExecutionLogRecord {
  id: number;
  task_id: number;
  task_name: string;
  trigger: string;
  status: string;
  exit_code: number | null;
  duration_ms: number;
  os_platform: string;
  shell_used: string;
  command_preview: string;
  output: string;
  chatops_sent: boolean;
  chatops_result: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface CronChatOpsSettings {
  enabled: boolean;
  default_notify_on: NotifyMode;
  channels: string[];
  include_output: boolean;
  output_max_chars: number;
  notify_manual_runs: boolean;
  message_prefix: string;
}

export interface CronChatOpsChannel {
  id: string;
  name: string;
  display_name: string;
  enabled: boolean;
  configured: boolean;
  last_status: string;
  last_message: string;
}

export interface CronChatOpsState {
  settings: CronChatOpsSettings;
  channels: CronChatOpsChannel[];
}

export interface CronScriptRecord {
  id: number;
  name: string;
  description: string;
  content: string;
  shell: ShellOption;
  os_compat: string;
  compatible_with_host?: boolean;
  category: string;
  enabled: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface CronNativeJob {
  id: string;
  source: string;
  name: string;
  schedule: string;
  command: string;
  user: string;
  enabled: boolean;
  managed_by_crosspanel: boolean;
  file_path?: string;
}

export interface CronStorageDestination {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  region: string;
  status: string;
  last_message: string;
}

export interface CronOverviewResponse {
  os_info: CronOsInfo;
  chatops: CronChatOpsState;
  storage_destinations?: CronStorageDestination[];
  stats: {
    total: number;
    enabled: number;
    paused: number;
    os_synced: number;
    failed: number;
    total_runs: number;
  };
  tasks: CronTaskRecord[];
  scripts: CronScriptRecord[];
  logs: CronExecutionLogRecord[];
}

export interface CronPreviewResponse {
  valid: boolean;
  expressions: string[];
  cron_expression: string;
  schedule_label: string;
  timezone: string;
  upcoming_runs: string[];
}

export interface CronNativeResponse {
  host_os: string;
  count: number;
  jobs: CronNativeJob[];
  raw_crontab: string;
  warnings: string[];
}

export interface CronTestRunPayload {
  name?: string;
  type?: CronTaskType;
  cycle?: Cycle;
  cron_expression?: string;
  user?: string;
  timezone?: string;
  shell?: ShellOption;
  working_dir?: string;
  script?: string;
  timeout_seconds?: number;
  target_url?: string;
  http_method?: string;
  http_headers?: Record<string, string>;
  http_body?: string;
  target_path?: string;
  backup_dest?: string;
  backup_storage_id?: number | null;
  backup_remote_path?: string;
  retention_count?: number;
  dry_run?: boolean;
  send_chatops?: boolean;
  notify_channels?: string[];
}

export interface CronTestRunResponse {
  success: boolean;
  dry_run: boolean;
  log: CronExecutionLogRecord;
  chatops?: { sent: boolean; message: string };
}

export const cronApi = {
  getOverview: () => apiClient.get<CronOverviewResponse>("/cron/overview"),

  listTasks: () => apiClient.get<{ tasks: CronTaskRecord[] }>("/cron/tasks"),

  createTask: (payload: CronTaskPayload) =>
    apiClient.post<{ success: boolean; task: CronTaskRecord; os_sync: { success: boolean; backend: string; message: string } }>(
      "/cron/tasks",
      payload,
    ),

  updateTask: (taskId: number, payload: CronTaskPayload) =>
    apiClient.put<{ success: boolean; task: CronTaskRecord; os_sync: { success: boolean; backend: string; message: string } }>(
      `/cron/tasks/${taskId}`,
      payload,
    ),

  toggleTask: (taskId: number, enabled: boolean) =>
    apiClient.patch<{ success: boolean; task: CronTaskRecord; os_sync: { success: boolean; backend: string; message: string } }>(
      `/cron/tasks/${taskId}/toggle`,
      { enabled },
    ),

  syncTaskOs: (taskId: number, sync_os: boolean) =>
    apiClient.post<{ success: boolean; task: CronTaskRecord; os_sync: { success: boolean; backend: string; message: string } }>(
      `/cron/tasks/${taskId}/sync-os`,
      { sync_os },
    ),

  syncAllOs: () =>
    apiClient.post<{ success: boolean; backend: string; synced_count?: number; message: string }>("/cron/sync-os"),

  deleteTask: (taskId: number) =>
    apiClient.delete<{ success: boolean; deleted_id: number }>(`/cron/tasks/${taskId}`),

  runTask: (taskId: number) =>
    apiClient.post<{
      success: boolean;
      task: CronTaskRecord;
      log: CronExecutionLogRecord;
      chatops?: { sent: boolean; message: string };
      message?: string;
    }>(`/cron/tasks/${taskId}/run`, undefined, { timeoutMs: 180000 }),

  testRun: (payload: CronTestRunPayload) =>
    apiClient.post<CronTestRunResponse>("/cron/test-run", payload, { timeoutMs: 180000 }),

  runScript: (
    scriptId: number,
    payload?: { dry_run?: boolean; working_dir?: string; timeout_seconds?: number; send_chatops?: boolean; notify_channels?: string[] },
  ) => apiClient.post<CronTestRunResponse>(`/cron/scripts/${scriptId}/run`, payload || {}, { timeoutMs: 180000 }),

  previewSchedule: (payload: {
    cycle: Cycle;
    times: string[];
    day: string;
    cron_expression?: string;
    timezone: string;
    count?: number;
  }) => apiClient.post<CronPreviewResponse>("/cron/preview", payload),

  exportTasks: () =>
    apiClient.get<{ app: string; version: number; exported_at: string; tasks: CronTaskRecord[] }>("/cron/tasks/export"),

  importTasks: (tasks: unknown[]) =>
    apiClient.post<{ success: boolean; imported_count: number; tasks: CronTaskRecord[] }>("/cron/tasks/import", { tasks }),

  listLogs: (params?: { task_id?: number; status?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.task_id !== undefined) qs.set("task_id", String(params.task_id));
    if (params?.status) qs.set("status", params.status);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiClient.get<{ logs: CronExecutionLogRecord[] }>(`/cron/logs${suffix}`);
  },

  clearLogs: (taskId?: number) => {
    const suffix = taskId !== undefined ? `?task_id=${taskId}` : "";
    return apiClient.delete<{ success: boolean }>(`/cron/logs${suffix}`);
  },

  listScripts: () => apiClient.get<{ scripts: CronScriptRecord[] }>("/cron/scripts"),

  syncDefaultScripts: () =>
    apiClient.post<{ success: boolean; added: number; scripts: CronScriptRecord[] }>("/cron/scripts/sync-defaults"),

  getChatOpsSettings: () => apiClient.get<CronChatOpsState>("/cron/chatops/settings"),

  saveChatOpsSettings: (payload: CronChatOpsSettings) =>
    apiClient.put<{ success: boolean } & CronChatOpsState>("/cron/chatops/settings", payload),

  testChatOps: (payload: { channels?: string[]; message?: string }) =>
    apiClient.post<{ success: boolean; sent: number; total: number; message: string; results?: unknown[] }>(
      "/cron/chatops/test",
      payload,
    ),

  createScript: (payload: {
    name: string;
    description: string;
    content: string;
    shell: ShellOption;
    os_compat: string;
    category: string;
    enabled: boolean;
  }) => apiClient.post<{ success: boolean; script: CronScriptRecord }>("/cron/scripts", payload),

  updateScript: (
    scriptId: number,
    payload: {
      name: string;
      description: string;
      content: string;
      shell: ShellOption;
      os_compat: string;
      category: string;
      enabled: boolean;
    },
  ) => apiClient.put<{ success: boolean; script: CronScriptRecord }>(`/cron/scripts/${scriptId}`, payload),

  deleteScript: (scriptId: number) =>
    apiClient.delete<{ success: boolean; deleted_id: number }>(`/cron/scripts/${scriptId}`),

  getNativeJobs: () => apiClient.get<CronNativeResponse>("/cron/native"),

  importNativeJob: (payload: { name: string; schedule: string; command: string; user?: string; timezone?: string; shell?: ShellOption }) =>
    apiClient.post<{ success: boolean; task: CronTaskRecord }>("/cron/native/import", payload),
};
