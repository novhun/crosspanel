import { apiClient } from "./client";

export interface WebsiteItem {
  id: number;
  domain: string;
  projectType: string;
  root: string;
  runtime: string;
  engine: string;
  mode?: "Native" | "Docker";
  port: string;
  target: string;
  proxyPath: string;
  host: string;
  websocket: boolean;
  timeout: string;
  ssl: boolean;
  redirect: boolean;
  index: string;
  notes: string;
  active: boolean;
  envEnabled: boolean;
  envVars: string;
  database: string;
  serverConfigs: Record<string, string>;
  sourceApp?: string | null;
}

export type WebsitePayload = Omit<WebsiteItem, "id">;

export const websiteApi = {
  list: () => apiClient.get<WebsiteItem[]>("/websites"),
  create: (payload: WebsitePayload) => apiClient.post<WebsiteItem>("/websites", payload),
  update: (id: number, payload: WebsitePayload) => apiClient.put<WebsiteItem>(`/websites/${id}`, payload),
  toggle: (id: number) => apiClient.post<WebsiteItem>(`/websites/${id}/toggle`),
  remove: (id: number) => apiClient.delete<{ success: boolean; id: number }>(`/websites/${id}`),
};
