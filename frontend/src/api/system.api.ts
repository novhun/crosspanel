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

  getLogs: (lines = 60, category = "System") =>
    apiClient.get<{
      logs: string[];
      entries?: Array<{
        id: number;
        time: string;
        category: "System" | "Service" | "Website";
        source: string;
        level: "Info" | "Warning" | "Error";
        message: string;
        detail: string;
      }>;
    }>(`/system/logs?lines=${lines}&category=${encodeURIComponent(category)}`),
};
