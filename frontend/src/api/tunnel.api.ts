import { apiClient } from "./client";
import type {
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

  installClient: (provider: "cloudflare" | "ngrok") =>
    apiClient.post<{ success: boolean; message: string; command?: string; output?: string; requires_terminal?: boolean; clients: TunnelClientsResponse }>(
      `/tunnel/clients/${provider}/install`
    ),

  uninstallClient: (provider: "cloudflare" | "ngrok") =>
    apiClient.post<{ success: boolean; message: string; command?: string; output?: string; clients: TunnelClientsResponse }>(
      `/tunnel/clients/${provider}/uninstall`
    ),

  getTargets: () => apiClient.get<{ targets: TunnelTargetOption[] }>("/tunnel/targets"),

  getCloudProfiles: () => apiClient.get<{ profiles: TunnelCloudProfile[] }>("/tunnel/cloud-profiles"),

  quickConnectCloud: (payload: {
    name: string;
    provider: "cloudflare" | "ngrok";
    api_token: string;
    authtoken?: string;
    base_url?: string;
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

  remove: (id: string) =>
    apiClient.delete<{ success: boolean; message: string }>(`/tunnel/${encodeURIComponent(id)}`),
};
