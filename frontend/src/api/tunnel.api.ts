import { apiClient } from "./client";
import type {
  FrpAdminCreatePayload,
  FrpAdminDashboardResponse,
  FrpAdminRecord,
  FrpAdminUpdatePayload,
  TunnelClientsResponse,
  TunnelCloudProfile,
  TunnelCloudResourcesResponse,
  TunnelCreatePayload,
  TunnelRecord,
  TunnelTargetOption,
  TunnelUpdatePayload,
} from "@/types/tunnel.types";

export const tunnelApi = {
  list: () => apiClient.get<TunnelRecord[]>("/tunnel/list"),

  getClients: () => apiClient.get<TunnelClientsResponse>("/tunnel/clients"),

  installClient: (provider: "cloudflare" | "ngrok" | "frps" | "frpc") =>
    apiClient.post<{ success: boolean; message: string; command?: string; output?: string; requires_terminal?: boolean; clients: TunnelClientsResponse }>(
      `/tunnel/clients/${provider}/install`,
      undefined,
      { timeoutMs: 300000 }
    ),

  uninstallClient: (provider: "cloudflare" | "ngrok" | "frps" | "frpc") =>
    apiClient.post<{ success: boolean; message: string; command?: string; output?: string; clients: TunnelClientsResponse }>(
      `/tunnel/clients/${provider}/uninstall`,
      undefined,
      { timeoutMs: 180000 }
    ),

  getTargets: () => apiClient.get<{ targets: TunnelTargetOption[] }>("/tunnel/targets"),

  getCloudProfiles: () => apiClient.get<{ profiles: TunnelCloudProfile[] }>("/tunnel/cloud-profiles"),

  quickConnectCloud: (payload: {
    name: string;
    provider: "cloudflare" | "ngrok" | "frp";
    api_token: string;
    account_id?: string | undefined;
    authtoken?: string;
    base_url?: string;
    frp_server_addr?: string;
    frp_bind_port?: number;
    frp_token?: string;
  }) =>
    apiClient.post<{
      success: boolean;
      error?: string | null;
      status_code?: number;
      connection?: TunnelCloudProfile;
    }>("/tunnel/cloud-quick-connect", payload),

  getCloudResources: (connId: number, accountId = "") =>
    apiClient.get<TunnelCloudResourcesResponse>(
      `/tunnel/cloud-resources?conn_id=${connId}${accountId ? `&account_id=${encodeURIComponent(accountId)}` : ""}`
    ),

  create: (payload: TunnelCreatePayload) =>
    apiClient.post<{ success: boolean; tunnel: TunnelRecord; db_id: number }>("/tunnel/create", payload),

  update: (id: string, payload: TunnelUpdatePayload) =>
    apiClient.put<{ success: boolean; tunnel: TunnelRecord }>(`/tunnel/${encodeURIComponent(id)}`, payload),

  start: (id: string) =>
    apiClient.post<{ success: boolean; message: string; tunnel: TunnelRecord }>(`/tunnel/${encodeURIComponent(id)}/start`),

  stop: (id: string) =>
    apiClient.post<{ success: boolean; message: string; tunnel?: TunnelRecord }>(`/tunnel/${encodeURIComponent(id)}/stop`),

  restart: (id: string) =>
    apiClient.post<{ success: boolean; message: string; tunnel: TunnelRecord }>(`/tunnel/${encodeURIComponent(id)}/restart`),

  getLogs: (id: string, lines = 200) =>
    apiClient.get<{ id: string; name: string; status: string; last_error: string; remote_url: string; text: string }>(
      `/tunnel/${encodeURIComponent(id)}/logs?lines=${lines}`
    ),

  remove: (id: string, deleteCloud = true) =>
    apiClient.delete<{
      success: boolean;
      message: string;
      cloud_cleanup?: {
        attempted: boolean;
        provider: string;
        tunnel_deleted: boolean;
        dns_deleted: boolean;
        warnings: string[];
      } | null;
    }>(`/tunnel/${encodeURIComponent(id)}?delete_cloud=${deleteCloud ? "true" : "false"}`),

  // FRP Admin (frps) endpoints
  listFrpAdmins: () => apiClient.get<{ admins: FrpAdminRecord[] }>("/tunnel/frp/admins"),

  createFrpAdmin: (payload: FrpAdminCreatePayload) =>
    apiClient.post<{ success: boolean; admin: FrpAdminRecord }>("/tunnel/frp/admins", payload),

  updateFrpAdmin: (id: number, payload: FrpAdminUpdatePayload) =>
    apiClient.put<{ success: boolean; admin: FrpAdminRecord }>(`/tunnel/frp/admins/${id}`, payload),

  startFrpAdmin: (id: number) =>
    apiClient.post<{ success: boolean; message: string; admin: FrpAdminRecord }>(`/tunnel/frp/admins/${id}/start`),

  stopFrpAdmin: (id: number) =>
    apiClient.post<{ success: boolean; message: string; admin: FrpAdminRecord }>(`/tunnel/frp/admins/${id}/stop`),

  restartFrpAdmin: (id: number) =>
    apiClient.post<{ success: boolean; message: string; admin: FrpAdminRecord }>(`/tunnel/frp/admins/${id}/restart`),

  getFrpAdminDashboard: (id: number) =>
    apiClient.get<FrpAdminDashboardResponse>(`/tunnel/frp/admins/${id}/dashboard`),

  clearFrpOfflineProxies: (id: number) =>
    apiClient.delete<{ success: boolean; message: string }>(`/tunnel/frp/admins/${id}/offline-proxies`),

  getFrpAdminLogs: (id: number, lines = 200) =>
    apiClient.get<{ id: number; name: string; status: string; last_error: string; text: string }>(
      `/tunnel/frp/admins/${id}/logs?lines=${lines}`
    ),

  deleteFrpAdmin: (id: number) =>
    apiClient.delete<{ success: boolean; message: string }>(`/tunnel/frp/admins/${id}`),
};
