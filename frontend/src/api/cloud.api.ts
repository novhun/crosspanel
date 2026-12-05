import { apiClient } from "./client";

export interface CloudSampleEndpoint {
  label: string;
  method: string;
  path: string;
  body?: unknown;
}

export interface CloudProviderPreset {
  id: string;
  name: string;
  category?: "panel" | "compute" | "dns" | "paas" | "git" | "notify" | "storage" | "custom" | string;
  description: string;
  default_base_url: string;
  auth_type: "bearer" | "api_key" | "header" | "basic" | "none";
  auth_header: string;
  token_hint: string;
  sample_endpoints?: CloudSampleEndpoint[];
}

export interface CloudConnectionItem {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  auth_type: string;
  auth_header: string;
  has_token: boolean;
  masked_token: string;
  region: string;
  status: "connected" | "error" | "pending";
  last_message: string;
  last_checked: string | null;
  meta: Record<string, unknown>;
  created_at: string | null;
}

export interface CloudConnectionPayload {
  name: string;
  provider: string;
  base_url: string;
  auth_type: string;
  auth_header: string;
  api_token?: string | undefined;
  region?: string | undefined;
  meta?: Record<string, unknown> | undefined;
}

export interface CloudResourceItem {
  id: string;
  name: string;
  kind: string;
  status: string;
  detail: string;
  actions: string[];
  clone_url?: string;
  branch?: string;
}

export interface CloudWebhookItem {
  id: number;
  name: string;
  hook_token: string;
  trigger_url: string;
  has_secret: boolean;
  feature: string;
  action: string;
  target: string;
  enabled: boolean;
  run_count: number;
  last_triggered: string | null;
  last_status: string;
  last_message: string;
}

export interface CloudCapabilityTarget {
  value: string;
  label: string;
}

export interface CloudCapabilityFeature {
  id: string;
  label: string;
  description: string;
  actions: string[];
  requires_target: boolean;
  target_label: string;
  targets: CloudCapabilityTarget[];
}

export interface CloudStorageFileItem {
  id: string;
  name: string;
  path: string;
  size: number;
  size_label: string;
  modified: string;
}

export interface GoogleDriveOAuthConfig {
  configured: boolean;
  client_id: string;
  has_secret: boolean;
  callback_path: string;
}

export const cloudApi = {
  getProviders: () => apiClient.get<CloudProviderPreset[]>("/cloud/providers"),
  getCapabilities: () => apiClient.get<{ features: CloudCapabilityFeature[] }>("/cloud/capabilities"),
  listConnections: () => apiClient.get<CloudConnectionItem[]>("/cloud/connections"),
  createConnection: (payload: CloudConnectionPayload) =>
    apiClient.post<CloudConnectionItem>("/cloud/connections", payload),
  updateConnection: (id: number, payload: Partial<CloudConnectionPayload>) =>
    apiClient.put<CloudConnectionItem>(`/cloud/connections/${id}`, payload),
  deleteConnection: (id: number) =>
    apiClient.delete<{ success: boolean; id: number }>(`/cloud/connections/${id}`),
  loginRemoteCrossPanel: (payload: {
    base_url: string;
    username: string;
    password: string;
    otp_code?: string;
    conn_id?: number | null;
    name?: string;
    region?: string;
  }) =>
    apiClient.post<{
      success: boolean;
      requires_2fa?: boolean;
      access_token?: string;
      base_url?: string;
      user?: { username?: string; display_name?: string; role?: string };
      connection?: CloudConnectionItem | null;
      message?: string;
    }>("/cloud/crosspanel/login", payload),
  testConnection: (id: number) =>
    apiClient.post<{
      success: boolean;
      task_id: string;
      status_code: number;
      latency_ms: number;
      error?: string;
      preview?: unknown;
      connection: CloudConnectionItem;
    }>(`/cloud/connections/${id}/test`),
  getResources: (id: number) =>
    apiClient.get<{
      connection: CloudConnectionItem;
      items: CloudResourceItem[];
      extra: {
        system_status?: {
          cpu_percent?: number;
          ram_percent?: number;
          disk_percent?: number;
          hostname?: string;
          platform_system?: string;
        };
        raw_response?: unknown;
      };
    }>(`/cloud/connections/${id}/resources`),
  executeAction: (
    id: number,
    payload: { action: string; target_id?: string; params?: Record<string, unknown> }
  ) =>
    apiClient.post<{
      success: boolean;
      task_id: string;
      status_code: number;
      message: string;
      data: unknown;
    }>(`/cloud/connections/${id}/action`, payload),
  sendRequest: (
    id: number,
    payload: { method: string; path: string; headers?: Record<string, string>; body?: unknown }
  ) =>
    apiClient.post<{
      success: boolean;
      task_id: string;
      status_code: number;
      latency_ms: number;
      url: string;
      data: unknown;
      error?: string;
    }>(`/cloud/connections/${id}/request`, payload),
  controlLocalFeature: (payload: {
    feature: string;
    action: string;
    target?: string;
    params?: Record<string, unknown>;
    conn_id?: number;
  }) =>
    apiClient.post<{ success: boolean; task_id: string; message: string; data?: unknown }>(
      "/cloud/local-feature",
      payload
    ),
  listWebhooks: () => apiClient.get<CloudWebhookItem[]>("/cloud/webhooks"),
  createWebhook: (payload: {
    name: string;
    feature: string;
    action: string;
    target?: string;
    secret?: string;
    enabled?: boolean;
  }) => apiClient.post<CloudWebhookItem>("/cloud/webhooks", payload),
  updateWebhook: (
    id: number,
    payload: {
      name?: string;
      feature?: string;
      action?: string;
      target?: string;
      secret?: string;
      enabled?: boolean;
    }
  ) => apiClient.put<CloudWebhookItem>(`/cloud/webhooks/${id}`, payload),
  toggleWebhook: (id: number) => apiClient.post<CloudWebhookItem>(`/cloud/webhooks/${id}/toggle`),
  rotateWebhook: (id: number) => apiClient.post<CloudWebhookItem>(`/cloud/webhooks/${id}/rotate`),
  deleteWebhook: (id: number) => apiClient.delete<{ success: boolean; id: number }>(`/cloud/webhooks/${id}`),
  testWebhook: (id: number) =>
    apiClient.post<{
      success: boolean;
      task_id: string;
      message: string;
      data?: unknown;
      webhook: CloudWebhookItem;
    }>(`/cloud/webhooks/${id}/test`),
  listStorageDestinations: () => apiClient.get<CloudConnectionItem[]>("/cloud/storage/destinations"),
  listStorageFiles: (connId: number, remoteSubpath = "") =>
    apiClient.get<{ connection: CloudConnectionItem; files: CloudStorageFileItem[] }>(
      `/cloud/storage/${connId}/files${remoteSubpath ? `?remote_subpath=${encodeURIComponent(remoteSubpath)}` : ""}`
    ),
  uploadBackupToStorage: (connId: number, payload: { filename: string; remote_subpath?: string }) =>
    apiClient.post<{
      success: boolean;
      provider: string;
      connection_name: string;
      remote_path?: string;
      size_bytes?: number;
      latency_ms?: number;
      message: string;
    }>(`/cloud/storage/${connId}/upload-backup`, payload, { timeoutMs: 180000 }),
  pullBackupFromStorage: (connId: number, payload: { remote_id_or_path: string; filename?: string }) =>
    apiClient.post<{ success: boolean; filename: string; size_bytes: number; message: string }>(
      `/cloud/storage/${connId}/pull-backup`,
      payload,
      { timeoutMs: 180000 }
    ),
  getGoogleDriveOAuthConfig: () => apiClient.get<GoogleDriveOAuthConfig>("/cloud/storage/oauth/google_drive/config"),
  saveGoogleDriveOAuthConfig: (payload: { client_id: string; client_secret?: string }) =>
    apiClient.put<{ success: boolean; message: string; config: GoogleDriveOAuthConfig }>(
      "/cloud/storage/oauth/google_drive/config",
      payload
    ),
  startGoogleDriveOAuth: (payload: {
    redirect_origin: string;
    client_id?: string;
    client_secret?: string;
    connection_name?: string;
    folder_id?: string;
    folder_name?: string;
    conn_id?: number | null;
  }) =>
    apiClient.post<{ authorize_url: string; redirect_uri: string; state: string }>(
      "/cloud/storage/oauth/google_drive/start",
      payload
    ),
};
