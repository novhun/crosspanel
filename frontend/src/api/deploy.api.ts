import { apiClient } from "./client";
import type {
  CatalogAppStatus,
  DeployedApp,
  DeploymentHistoryRecord,
  DeployProjectSettingsPayload,
  DeployRuntimesResponse,
  DeployTaskLogSnapshot,
  DeployTemplate,
  DeployVariableItem,
  GitBranchItem,
  GitConnectionItem,
  GitDeployPayload,
  GitOAuthProviderConfig,
  GitProviderName,
  GitProvidersResponse,
  GitRepoInspectionResult,
  GitRepoItem,
  InstalledProgramVersion,
  PortCheckResult,
} from "@/types/deploy.types";

const BASE_URL = (import.meta.env["VITE_API_URL"] as string) || "/api";

export interface DeployInstallResponse {
  success: boolean;
  app_name?: string;
  app_type?: "program" | "web_app";
  instance_name?: string;
  version?: string;
  port?: number;
  mode: "native" | "docker" | string;
  requires_terminal?: boolean;
  command?: string;
  output?: string;
  website_created?: boolean;
  website_id?: number | null;
  website_domain?: string | null;
  installed_versions?: InstalledProgramVersion[];
  message: string;
  app?: DeployedApp;
}

export interface DeployExecutionResponse {
  success: boolean;
  building?: boolean;
  task_id?: string;
  message: string;
  log?: string;
  logs?: string;
  record?: DeploymentHistoryRecord;
  app?: DeployedApp;
}

export const deployApi = {
  getTemplates: () => apiClient.get<DeployTemplate[]>("/deploy/templates"),

  getCatalog: () => apiClient.get<CatalogAppStatus[]>("/deploy/catalog"),

  getApps: () => apiClient.get<DeployedApp[]>("/deploy/apps"),

  getRuntimes: (installedOnly = true) =>
    apiClient.get<DeployRuntimesResponse>(
      `/deploy/runtimes?installed_only=${installedOnly ? "true" : "false"}`
    ),

  checkPort: (port: number) =>
    apiClient.get<PortCheckResult>(`/deploy/check-port?port=${encodeURIComponent(String(port))}`),

  getApp: (appId: number) =>
    apiClient.get<{
      app: DeployedApp;
      settings: DeployProjectSettingsPayload;
      history: DeploymentHistoryRecord[];
    }>(`/deploy/apps/${appId}`),

  getHistory: (appId?: number, limit = 50) => {
    const qs = appId !== undefined ? `?app_id=${appId}&limit=${limit}` : `?limit=${limit}`;
    return apiClient.get<DeploymentHistoryRecord[]>(`/deploy/history${qs}`);
  },

  installApp: (payload: {
    app_name: string;
    mode: "native" | "docker";
    version?: string;
    port?: number;
    instance_name?: string;
    domain?: string;
    engine?: string;
    ssl?: boolean;
    redirect_https?: boolean;
    create_website?: boolean;
    create_new?: boolean;
    env_vars?: Record<string, string>;
    storage_path?: string;
  }) => apiClient.post<DeployInstallResponse>("/deploy/install", payload, { timeoutMs: 1800000 }),

  uninstallApp: (payload: {
    app_name: string;
    mode: "native" | "docker";
    version?: string;
    instance_name?: string;
  }) =>
    apiClient.post<DeployInstallResponse>("/deploy/uninstall", payload, { timeoutMs: 600000 }),

  setProgramDefaultVersion: (payload: { app_name: string; version: string }) =>
    apiClient.post<{
      success: boolean;
      active_version?: string;
      installed_versions?: InstalledProgramVersion[];
      message: string;
    }>("/deploy/programs/default-version", payload),

  deployOneClick: (payload: {
    name: string;
    template_name: string;
    port: number;
    mode?: "native" | "docker";
    env_vars?: Record<string, string>;
    storage_path?: string;
  }) =>
    apiClient.post<{ success: boolean; app: DeployedApp; mode?: string; message?: string }>(
      "/deploy/one-click",
      payload,
      { timeoutMs: 300000 }
    ),

  deployCustomCompose: (payload: {
    name: string;
    compose_yaml: string;
    port?: number;
    domain?: string;
  }) =>
    apiClient.post<{ success: boolean; message: string; app_id?: number }>(
      "/deploy/custom-compose",
      payload,
      { timeoutMs: 300000 }
    ),

  deployGit: (payload: GitDeployPayload) =>
    apiClient.post<DeployExecutionResponse>("/deploy/git", payload, { timeoutMs: 180000 }),

  deployZipUrl: (payload: {
    name: string;
    zip_url: string;
    port?: number;
    mode?: "native" | "docker";
    runtime?: string;
    domain?: string;
    async_mode?: boolean;
    storage_path?: string;
  }) =>
    apiClient.post<DeployExecutionResponse>("/deploy/zip-url", payload, { timeoutMs: 180000 }),

  deployZip: async (formData: FormData): Promise<DeployExecutionResponse> => {
    const token = typeof window !== "undefined" ? localStorage.getItem("cp_token") : null;
    const response = await fetch(`${BASE_URL}/deploy/upload-zip`, {
      method: "POST",
      ...(token ? { headers: { Authorization: `Bearer ${token}` } } : {}),
      body: formData,
    });
    if (!response.ok) {
      let detail = `Upload deploy failed (${response.status})`;
      try {
        const body = await response.json();
        detail = body?.detail || detail;
      } catch {
        // Keep HTTP fallback
      }
      throw new Error(detail);
    }
    return (await response.json()) as DeployExecutionResponse;
  },

  redeployApp: (appId: number, asyncMode = false) =>
    apiClient.post<DeployExecutionResponse>(
      `/deploy/apps/${appId}/redeploy${asyncMode ? "?async_mode=true" : ""}`,
      undefined,
      {
        timeoutMs: 300000,
      }
    ),

  getTaskLogs: (taskId: string, offset = 0) =>
    apiClient.get<DeployTaskLogSnapshot>(
      `/deploy/tasks/${encodeURIComponent(taskId)}/logs?offset=${offset}`
    ),

  getTaskStreamUrl: (taskId: string, offset = 0): string | null => {
    if (typeof window === "undefined") return null;
    const token = localStorage.getItem("cp_token");
    if (!token) return null;
    return `${BASE_URL}/deploy/tasks/${encodeURIComponent(taskId)}/stream?token=${encodeURIComponent(token)}&offset=${offset}`;
  },

  rotateWebhook: (appId: number) =>
    apiClient.post<{ success: boolean; webhook_token: string; webhook_url: string }>(
      `/deploy/apps/${appId}/rotate-webhook`
    ),

  updateSettings: (
    appId: number,
    payload: Partial<Omit<DeployProjectSettingsPayload, "port">> & {
      port?: number;
      engine?: string;
      websocket?: boolean;
      restartNow?: boolean;
    }
  ) =>
    apiClient.put<{
      success: boolean;
      message: string;
      app: DeployedApp;
      settings: DeployProjectSettingsPayload;
    }>(`/deploy/apps/${appId}/settings`, payload),

  updateEnv: (
    appId: number,
    input: DeployVariableItem[] | { variables?: DeployVariableItem[]; rawEnv?: string; restart?: boolean },
    opts?: { restart?: boolean }
  ) => {
    const body = Array.isArray(input)
      ? { variables: input, ...(opts?.restart ? { restart: true } : {}) }
      : input;
    return apiClient.put<{
      success: boolean;
      message: string;
      app?: DeployedApp;
      settings: DeployProjectSettingsPayload;
    }>(`/deploy/apps/${appId}/env`, body);
  },

  controlApp: (appId: number, action: "start" | "stop" | "restart") =>
    apiClient.post<{
      success: boolean;
      message?: string;
      requires_terminal?: boolean;
      command?: string;
    }>(`/deploy/apps/${appId}/${action}`, undefined, { timeoutMs: 120000 }),

  deleteApp: (appId: number) =>
    apiClient.delete<{ success: boolean; message: string }>(`/deploy/apps/${appId}`, {
      timeoutMs: 180000,
    }),

  getAppLogs: (appId: number, lines = 120) =>
    apiClient.get<{ logs: string }>(`/deploy/apps/${appId}/logs?lines=${lines}`),

  getGitProviders: () => apiClient.get<GitProvidersResponse>("/deploy/git-providers"),

  connectGitProvider: (payload: { provider: GitProviderName; token: string; base_url?: string }) =>
    apiClient.post<{ success: boolean; message: string; connection: GitConnectionItem }>(
      "/deploy/git-providers/connect",
      payload
    ),

  importGitFromCloud: () =>
    apiClient.post<{ success: boolean; message: string; connections: GitConnectionItem[]; errors: string[] }>(
      "/deploy/git-providers/import-cloud"
    ),

  verifyGitProvider: (connId: number) =>
    apiClient.post<{ success: boolean; connection: GitConnectionItem }>(
      `/deploy/git-providers/${connId}/verify`
    ),

  disconnectGitProvider: (connId: number) =>
    apiClient.delete<{ success: boolean; message: string }>(`/deploy/git-providers/${connId}`),

  getGitRepos: (connId: number, search = "") =>
    apiClient.get<GitRepoItem[]>(
      `/deploy/git-providers/${connId}/repos${search ? `?search=${encodeURIComponent(search)}` : ""}`
    ),

  getGitBranches: (connId: number, repo: string) =>
    apiClient.get<GitBranchItem[]>(
      `/deploy/git-providers/${connId}/branches?repo=${encodeURIComponent(repo)}`
    ),

  inspectGitRepo: (connId: number, repo: string, branch = "") =>
    apiClient.get<GitRepoInspectionResult>(
      `/deploy/git-providers/${connId}/inspect?repo=${encodeURIComponent(repo)}${branch ? `&branch=${encodeURIComponent(branch)}` : ""}`
    ),

  inspectRepoUrl: (repo: string, branch = "", gitConnectionId?: number | null) =>
    apiClient.get<GitRepoInspectionResult>(
      `/deploy/inspect-repo?repo=${encodeURIComponent(repo)}${branch ? `&branch=${encodeURIComponent(branch)}` : ""}${gitConnectionId ? `&git_connection_id=${gitConnectionId}` : ""}`
    ),

  updateGitOAuthConfig: (payload: {
    provider: GitProviderName;
    client_id: string;
    client_secret?: string;
    base_url?: string;
  }) =>
    apiClient.put<{ success: boolean; message: string; config: GitOAuthProviderConfig }>(
      "/deploy/git-providers/oauth/config",
      payload
    ),

  startGitOAuth: (payload: {
    provider: GitProviderName;
    redirect_origin: string;
    base_url?: string;
  }) =>
    apiClient.post<{ authorize_url: string; redirect_uri: string; state: string }>(
      "/deploy/git-providers/oauth/start",
      payload
    ),
};
