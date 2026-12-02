import { apiClient } from "./client";

export interface QueueTask {
  id: string;
  title: string;
  category: "download" | "install" | "update" | "deploy" | "backup" | "process" | string;
  queue?: string;
  status: "queued" | "running" | "completed" | "failed" | "canceled" | string;
  progress?: number | null;
  started_at: string;
  finished_at?: string | null;
  logs: string[];
}

export interface QueueSummary {
  running: number;
  queued: number;
  completed: number;
  failed: number;
  total: number;
}

export interface TaskQueueResponse {
  running_count: number;
  queued_count?: number;
  total_count: number;
  queues?: Record<string, QueueSummary>;
  tasks: QueueTask[];
}

export const tasksApi = {
  list: (queue?: string) =>
    apiClient.get<TaskQueueResponse>(queue && queue !== "all" ? `/tasks?queue=${encodeURIComponent(queue)}` : "/tasks"),
  get: (taskId: string) => apiClient.get<QueueTask>(`/tasks/${encodeURIComponent(taskId)}`),
  cancel: (taskId: string) => apiClient.post<{ success: boolean }>(`/tasks/${encodeURIComponent(taskId)}/cancel`),
  clear: (queue?: string) =>
    apiClient.post<{ success: boolean; removed: number }>(
      queue && queue !== "all" ? `/tasks/clear?queue=${encodeURIComponent(queue)}` : "/tasks/clear"
    ),
};
