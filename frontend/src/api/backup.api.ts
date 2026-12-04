import { apiClient } from "./client";

export type BackupKind = "full" | "database" | "website" | "service" | "directory";

export interface BackupSnapshotItem {
  id: number;
  name: string;
  filename: string;
  backup_kind: BackupKind;
  target: string;
  database_name: string;
  engine: string;
  time: string;
  size: string;
  size_bytes: number;
  notes: string;
  can_restore: boolean;
}

export interface BackupDatabaseOption {
  name: string;
  engine: string;
  label: string;
}

export interface BackupWebsiteOption {
  id: number;
  domain: string;
  root: string;
  engine: string;
  runtime: string;
  active: boolean;
  root_exists: boolean;
}

export interface BackupServiceOption {
  name: string;
  display_name: string;
  category: string;
  detected_paths: string[];
  available: boolean;
}

export interface BackupStorageDestination {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  status: string;
  last_message: string;
}

export interface BackupOverviewResponse {
  host_os: string;
  backups: BackupSnapshotItem[];
  databases: BackupDatabaseOption[];
  websites: BackupWebsiteOption[];
  services: BackupServiceOption[];
  destinations: BackupStorageDestination[];
}

export interface BackupCreateResponse {
  success: boolean;
  message: string;
  backup: BackupSnapshotItem;
  cloud_upload?: { success: boolean; message: string; remote_path?: string } | null;
}

export interface BackupInspectResponse {
  filename: string;
  size: string;
  size_bytes: number;
  backup_kind: BackupKind;
  manifest: Record<string, unknown> | null;
  sample_entries: string[];
  total_entries: number;
}

export const backupApi = {
  getOverview: () => apiClient.get<BackupOverviewResponse>("/backups/overview"),

  createFull: (payload: {
    include_websites?: boolean;
    include_databases?: boolean;
    include_services?: boolean;
    exclude_node_modules?: boolean;
    storage_connection_id?: number | null;
    remote_path?: string;
  }) => apiClient.post<BackupCreateResponse>("/backups/full", payload, { timeoutMs: 300000 }),

  createDatabase: (payload: {
    db_name: string;
    storage_connection_id?: number | null;
    remote_path?: string;
  }) => apiClient.post<BackupCreateResponse>("/backups/database", payload, { timeoutMs: 180000 }),

  createWebsite: (payload: {
    domain: string;
    exclude_node_modules?: boolean;
    storage_connection_id?: number | null;
    remote_path?: string;
  }) => apiClient.post<BackupCreateResponse>("/backups/website", payload, { timeoutMs: 300000 }),

  createService: (payload: {
    service_name: string;
    custom_path?: string;
    storage_connection_id?: number | null;
    remote_path?: string;
  }) => apiClient.post<BackupCreateResponse>("/backups/service", payload, { timeoutMs: 180000 }),

  createDirectory: (payload: {
    target_path: string;
    label?: string;
    exclude_node_modules?: boolean;
    storage_connection_id?: number | null;
    remote_path?: string;
  }) => apiClient.post<BackupCreateResponse>("/backups/directory", payload, { timeoutMs: 300000 }),

  inspect: (filename: string) =>
    apiClient.get<BackupInspectResponse>(`/backups/${encodeURIComponent(filename)}/inspect`),

  restore: (filename: string, payload?: { restore_path?: string; restart_service?: boolean }) =>
    apiClient.post<{ success: boolean; message: string; details?: Record<string, unknown> }>(
      `/backups/${encodeURIComponent(filename)}/restore`,
      payload || {},
      { timeoutMs: 300000 },
    ),

  delete: (filename: string) =>
    apiClient.delete<{ success: boolean; deleted: string }>(`/backups/${encodeURIComponent(filename)}`),

  download: async (filename: string): Promise<void> => {
    const baseUrl = (import.meta.env["VITE_API_URL"] as string) || "/api";
    const token = typeof window !== "undefined" ? localStorage.getItem("cp_token") : null;
    const response = await fetch(`${baseUrl}/backups/${encodeURIComponent(filename)}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) throw new Error("Failed to download backup file");
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  uploadFile: async (file: File): Promise<{ success: boolean; message: string; backup: BackupSnapshotItem }> => {
    const baseUrl = (import.meta.env["VITE_API_URL"] as string) || "/api";
    const token = typeof window !== "undefined" ? localStorage.getItem("cp_token") : null;
    const fd = new FormData();
    fd.append("file", file);
    const response = await fetch(`${baseUrl}/backups/upload`, {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: fd,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error((data as { detail?: string; message?: string }).detail || "Upload failed");
    }
    return data as { success: boolean; message: string; backup: BackupSnapshotItem };
  },
};
