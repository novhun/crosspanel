import { apiClient } from "./client";
import type { AutomationRun, AutomationTask } from "@/components/cp/automation-data";

export interface AutomationToolStatus {
  installed: boolean;
  binary: string;
  version: string;
}

export interface AutomationPreferences {
  concurrency: string;
  retention: string;
  approval: boolean;
  notifications: boolean;
}

export interface AutomationOverviewResponse {
  tools: {
    terraform: AutomationToolStatus;
    kubectl: AutomationToolStatus;
    helm: AutomationToolStatus;
    ansible: AutomationToolStatus;
  };
  tasks: AutomationTask[];
  runs: AutomationRun[];
  preferences: AutomationPreferences;
}

export interface K8sClusterOverview {
  installed: boolean;
  connected: boolean;
  current_context: string;
  contexts: string[];
  namespaces: string[];
  nodes: Array<{ name: string; status: string; version: string; os: string }>;
  pods: Array<{ name: string; namespace: string; phase: string; ready: string; restarts: number; node: string }>;
  deployments: Array<{ name: string; namespace: string; desired: number; ready: number; available: number }>;
  services: Array<{ name: string; namespace: string; type: string; cluster_ip: string; ports: string }>;
  message: string;
}

export const automationApi = {
  getOverview: () => apiClient.get<AutomationOverviewResponse>("/automation/overview"),

  createTask: (payload: Omit<AutomationTask, "id" | "status">) =>
    apiClient.post<{ success: boolean; task: AutomationTask; tasks: AutomationTask[] }>("/automation/tasks", payload),

  updateTask: (taskId: number, payload: Omit<AutomationTask, "id" | "status">) =>
    apiClient.put<{ success: boolean; task: AutomationTask; tasks: AutomationTask[] }>(`/automation/tasks/${taskId}`, payload),

  deleteTask: (taskId: number) =>
    apiClient.delete<{ success: boolean; tasks: AutomationTask[] }>(`/automation/tasks/${taskId}`),

  runTask: (taskId: number, payload: { dry_run?: boolean; action?: string }) =>
    apiClient.post<{ success: boolean; run: AutomationRun }>(`/automation/tasks/${taskId}/run`, payload, { timeoutMs: 180000 }),

  runTerraform: (taskId: number, action: "init" | "validate" | "plan" | "apply" | "destroy" | "output" | "state") =>
    apiClient.post<{ success: boolean; run: AutomationRun; workspace_dir: string }>(
      `/automation/terraform/${taskId}/${action}`,
      undefined,
      { timeoutMs: 180000 },
    ),

  getK8sOverview: (namespace = "all") =>
    apiClient.get<K8sClusterOverview>(`/automation/k8s/overview?namespace=${encodeURIComponent(namespace)}`),

  switchK8sContext: (context: string) =>
    apiClient.post<{ success: boolean; message: string }>("/automation/k8s/context", { context }),

  getK8sPodLogs: (namespace: string, pod: string, tail = 120) =>
    apiClient.get<{ success: boolean; namespace: string; pod: string; logs: string }>(
      `/automation/k8s/pods/${encodeURIComponent(namespace)}/${encodeURIComponent(pod)}/logs?tail=${tail}`,
    ),

  restartK8sDeployment: (namespace: string, name: string) =>
    apiClient.post<{ success: boolean; message: string }>(
      `/automation/k8s/deployments/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/restart`,
    ),

  scaleK8sDeployment: (namespace: string, name: string, replicas: number) =>
    apiClient.post<{ success: boolean; message: string }>(
      `/automation/k8s/deployments/${encodeURIComponent(namespace)}/${encodeURIComponent(name)}/scale`,
      { replicas },
    ),

  runK8sManifest: (taskId: number, action: "apply" | "diff" | "delete") =>
    apiClient.post<{ success: boolean; run: AutomationRun; manifest_path: string }>(
      `/automation/k8s/manifests/${taskId}/${action}`,
      undefined,
      { timeoutMs: 120000 },
    ),

  savePreferences: (prefs: AutomationPreferences) =>
    apiClient.put<{ success: boolean; preferences: AutomationPreferences }>("/automation/preferences", prefs),

  installTool: (tool: "terraform" | "kubectl" | "helm" | "ansible") =>
    apiClient.post<{
      success: boolean;
      message?: string;
      installed?: boolean;
      tool: string;
      tools: AutomationOverviewResponse["tools"];
    }>(`/automation/tools/${tool}/install`, undefined, { timeoutMs: 300000 }),

  uninstallTool: (tool: "terraform" | "kubectl" | "helm" | "ansible") =>
    apiClient.post<{
      success: boolean;
      message?: string;
      installed?: boolean;
      tool: string;
      tools: AutomationOverviewResponse["tools"];
    }>(`/automation/tools/${tool}/uninstall`, undefined, { timeoutMs: 180000 }),
};
