import { apiClient } from "./client";
import { SystemStatus, FirewallRule, ProcessInfo, HardwareDiagnostics } from "@/types/system.types";

export const systemApi = {
  getStatus: () => apiClient.get<SystemStatus>("/system/status"),

  getFirewallRules: () => apiClient.get<FirewallRule[]>("/system/firewall"),

  addFirewallRule: (rule: Omit<FirewallRule, "id" | "created_at">) =>
    apiClient.post<{ success?: boolean; rule?: FirewallRule } & Partial<FirewallRule>>("/system/firewall", rule),

  deleteFirewallRule: (ruleId: number | string) =>
    apiClient.delete<void>(`/system/firewall/${ruleId}`),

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
    apiClient.post<{ success: boolean; cleared: string[]; category: string }>(
      `/system/logs/clear?category=${encodeURIComponent(category)}`,
    ),

  checkUpdates: () =>
    apiClient.get<{
      success: boolean;
      method: string;
      repo_url: string;
      branch?: string;
      local_commit?: string;
      remote_commit?: string;
      commits_behind?: number;
      update_available: boolean;
      latest_message?: string;
      error?: string;
    }>("/system/updates/check"),

  applyUpdate: () =>
    apiClient.post<{
      success: boolean;
      repo_url: string;
      steps: Array<{ step: string; success: boolean; output: string }>;
      message: string;
    }>("/system/updates/apply", undefined, { timeoutMs: 300000 }),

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
