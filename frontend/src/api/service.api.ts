import { apiClient } from "./client";
import type { ManagedService, RunningPortsResponse, ServiceActionResult } from "@/types/service.types";

export const serviceApi = {
  list: () => apiClient.get<ManagedService[]>("/service/list"),

  start: (serviceName: string, mode?: "native" | "docker") =>
    apiClient.post<ServiceActionResult>(`/service/${serviceName}/start`, { mode }, { timeoutMs: 120000 }),

  stop: (serviceName: string, mode?: "native" | "docker") =>
    apiClient.post<ServiceActionResult>(`/service/${serviceName}/stop`, { mode }, { timeoutMs: 120000 }),

  restart: (serviceName: string, mode?: "native" | "docker") =>
    apiClient.post<ServiceActionResult>(`/service/${serviceName}/restart`, { mode }, { timeoutMs: 120000 }),

  updateMode: (serviceName: string, mode: "native" | "docker") =>
    apiClient.post<ServiceActionResult>(`/service/${serviceName}/mode`, { mode }),

  install: (serviceName: string, mode?: "native" | "docker", version?: string, storagePath?: string) =>
    apiClient.post<ServiceActionResult>(
      `/service/${serviceName}/install`,
      {
        mode: mode || "native",
        version: version || "latest",
        ...(storagePath && storagePath.trim() ? { storage_path: storagePath.trim() } : {}),
      },
      { timeoutMs: 1800000 }
    ),

  download: (serviceName: string, mode?: "native" | "docker", version?: string) =>
    apiClient.post<ServiceActionResult & { path?: string }>(
      `/service/${serviceName}/download`,
      { mode: mode || "native", version: version || "latest" },
      { timeoutMs: 1800000 }
    ),

  uninstall: (serviceName: string, mode?: "native" | "docker") =>
    apiClient.post<ServiceActionResult>(
      `/service/${serviceName}/uninstall`,
      { mode: mode || "native" },
      { timeoutMs: 1800000 }
    ),

  logs: (serviceName: string, mode?: "native" | "docker", lines = 80) =>
    apiClient.get<{ name: string; mode: string; logs: string }>(
      `/service/${serviceName}/logs?lines=${lines}${mode ? `&mode=${mode}` : ""}`
    ),

  getConfig: (serviceName: string) =>
    apiClient.get<{ name: string; config_path: string; exists: boolean; content: string; default_port?: number }>(
      `/service/${serviceName}/config`
    ),

  saveConfig: (serviceName: string, payload: { default_port?: number; content?: string }) =>
    apiClient.put<{ success: boolean; name: string; config_path: string; file_written: boolean; message: string }>(
      `/service/${serviceName}/config`,
      payload
    ),

  listPorts: () => apiClient.get<RunningPortsResponse>("/service/ports"),

  endPort: (port: number, payload?: { pid?: number | null; force?: boolean }) =>
    apiClient.post<{
      success: boolean;
      port: number;
      terminated_pids: number[];
      warnings?: string[];
      message: string;
    }>(`/service/ports/${port}/end`, payload ?? {}),
};
