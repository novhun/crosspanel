import { apiClient } from "./client";

export interface OllamaModelInfo {
  name: string;
  size_bytes: number;
  size_gb: number;
  family: string;
  parameter_size: string;
  quantization: string;
  modified_at: string;
}

export interface PopularOllamaModel {
  name: string;
  size: string;
  desc: string;
}

export interface OllamaRuntimeInfo {
  id: "ollama";
  name: string;
  installed: boolean;
  running: boolean;
  binary: string;
  version: string;
  base_url: string;
  models: OllamaModelInfo[];
  running_models: string[];
  popular_models: PopularOllamaModel[];
  install_hint: string;
  error: string;
  probe_error: string;
}

export interface AgyRuntimeInfo {
  id: "agy";
  name: string;
  installed: boolean;
  running: boolean;
  binary: string;
  version: string;
  authenticated: boolean;
  models: string[];
  install_hint: string;
  note: string;
}

export interface AiRuntimesInfo {
  host_os: string;
  ollama: OllamaRuntimeInfo;
  agy: AgyRuntimeInfo;
}

export interface AiProviderPreset {
  id: string;
  name: string;
  category: "local" | "cloud" | "custom";
  protocol: string;
  description: string;
  default_base_url: string;
  requires_api_key: boolean;
  api_key_placeholder: string;
  default_model: string;
  suggested_models: string[];
  docs_url: string;
}

export interface AiProviderItem {
  id: number;
  name: string;
  provider_type: string;
  category: "local" | "cloud" | "custom";
  protocol: string;
  base_url: string;
  has_api_key: boolean;
  api_key_masked: string;
  default_model: string;
  models: string[];
  discovered_models: string[];
  headers: Record<string, string>;
  enabled: boolean;
  is_default: boolean;
  status: string;
  last_error: string;
  last_latency_ms: number | null;
  last_checked: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface AiToolCallRecord {
  tool: string;
  status: string;
  latency_ms: number;
  summary: string;
}

export interface AiChatMessage {
  id: number;
  conversation_id: number;
  role: "user" | "assistant" | "system";
  content: string;
  provider_name: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms: number;
  tool_calls: AiToolCallRecord[];
  pending_actions: Array<Record<string, unknown>>;
  created_at: string | null;
}

export interface AiConversationSummary {
  id: number;
  title: string;
  provider_id: number | null;
  model: string;
  context: string;
  message_count: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface AiConversationDetail extends AiConversationSummary {
  messages: AiChatMessage[];
}

export interface AiSkillItem {
  id: string;
  name: string;
  category: string;
  description: string;
  instructions: string;
  starter_prompt?: string;
  enabled: boolean;
  builtin: boolean;
}

export interface AiServerToolSpec {
  name: string;
  group: string;
  write: boolean;
  executable: boolean;
  description: string;
  args: string;
  safety: string;
}

export interface AiChatOpsChannel {
  id: string;
  type: string;
  name: string;
  description?: string;
  configured?: boolean;
  enabled: boolean;
  display_name: string;
  has_bot_token: boolean;
  bot_token_masked: string;
  chat_id: string;
  has_webhook_url: boolean;
  webhook_url_masked: string;
  webhook_url: string;
  has_secret: boolean;
  read_only: boolean;
  last_status: string;
  last_message: string;
  last_tested_at: string | null;
}

export interface AiChatOpsHistoryEntry {
  id: string;
  timestamp: string;
  channel_id: string;
  channel_name: string;
  status: "sent" | "failed";
  message_preview: string;
  detail: string;
  latency_ms: number;
}

export interface AiUsageSummary {
  limits: {
    daily_messages: number;
    monthly_tokens: number;
    daily_tool_calls: number;
  };
  current: {
    today_messages: number;
    month_tokens: number;
    today_tool_calls: number;
    total_messages: number;
    total_prompt_tokens: number;
    total_completion_tokens: number;
    total_tokens: number;
    total_tool_calls: number;
    avg_latency_ms: number;
    success_rate: number;
  };
  history: Array<{
    date: string;
    messages: number;
    prompt_tokens: number;
    completion_tokens: number;
    tokens: number;
    tool_calls: number;
  }>;
  by_provider: Array<{
    provider: string;
    messages: number;
    tokens: number;
    tool_calls: number;
    errors: number;
  }>;
}

export interface AiWorkspaceSettings {
  default_provider_id: number | null;
  default_model: string;
  language: string;
  temperature: number;
  max_tokens: number;
  auto_context: boolean;
  require_write_confirmation: boolean;
  system_prompt: string;
  enabled_tools: string[];
  quota_daily_messages: number;
  quota_monthly_tokens: number;
  quota_daily_tool_calls: number;
}

export interface AiOverviewResponse {
  runtimes: AiRuntimesInfo;
  presets: AiProviderPreset[];
  providers: AiProviderItem[];
  conversations: AiConversationSummary[];
  skills: AiSkillItem[];
  tools: AiServerToolSpec[];
  chatops: AiChatOpsChannel[];
  chatops_history?: AiChatOpsHistoryEntry[];
  usage: AiUsageSummary;
  settings: AiWorkspaceSettings;
}

export interface ProviderPayload {
  name: string;
  provider_type: string;
  base_url?: string;
  api_key?: string;
  default_model?: string;
  models?: string[];
  headers?: Record<string, string>;
  enabled?: boolean;
  is_default?: boolean;
  test_on_save?: boolean;
}

export const aiApi = {
  getOverview: () => apiClient.get<AiOverviewResponse>("/ai/overview"),

  // Local Runtimes (Ollama & AGY)
  getRuntimes: () => apiClient.get<{ runtimes: AiRuntimesInfo; providers: AiProviderItem[] }>("/ai/runtimes"),

  installRuntime: (runtime: "ollama" | "agy") =>
    apiClient.post<{
      success: boolean;
      runtime: string;
      task_id?: string;
      command?: string;
      message: string;
      output?: string;
      runtimes: AiRuntimesInfo;
      providers: AiProviderItem[];
    }>(`/ai/runtimes/${runtime}/install`, undefined, { timeoutMs: 1800000 }),

  uninstallRuntime: (runtime: "ollama" | "agy") =>
    apiClient.post<{
      success: boolean;
      runtime: string;
      task_id?: string;
      command?: string;
      message: string;
      output?: string;
      runtimes: AiRuntimesInfo;
      providers: AiProviderItem[];
    }>(`/ai/runtimes/${runtime}/uninstall`, undefined, { timeoutMs: 200000 }),

  controlOllama: (action: "start" | "stop") =>
    apiClient.post<{
      success: boolean;
      message: string;
      runtimes: AiRuntimesInfo;
      providers: AiProviderItem[];
    }>(`/ai/runtimes/ollama/service/${action}`, undefined, { timeoutMs: 30000 }),

  pullOllamaModel: (model: string, base_url?: string) =>
    apiClient.post<{
      success: boolean;
      queued?: boolean;
      task_id?: string;
      model: string;
      message: string;
    }>("/ai/runtimes/ollama/pull", { model, base_url }),

  deleteOllamaModel: (model: string) =>
    apiClient.delete<{
      success: boolean;
      message: string;
      runtimes: AiRuntimesInfo;
      providers: AiProviderItem[];
    }>(`/ai/runtimes/ollama/models/${encodeURIComponent(model)}`),

  updateAgy: () =>
    apiClient.post<{
      success: boolean;
      task_id?: string;
      message: string;
      output?: string;
      runtimes: AiRuntimesInfo;
      providers: AiProviderItem[];
    }>("/ai/runtimes/agy/update", undefined, { timeoutMs: 200000 }),

  // Providers (ChatGPT, Claude, DeepSeek, Gemini, Groq, OpenRouter, Ollama, AGY, Custom)
  createProvider: (payload: ProviderPayload) =>
    apiClient.post<{
      success: boolean;
      provider: AiProviderItem;
      test?: { connected: boolean; message: string; latency_ms: number; models: string[] } | null;
      providers: AiProviderItem[];
    }>("/ai/providers", payload),

  updateProvider: (providerId: number, payload: ProviderPayload) =>
    apiClient.put<{
      success: boolean;
      provider: AiProviderItem;
      test?: { connected: boolean; message: string; latency_ms: number; models: string[] } | null;
      providers: AiProviderItem[];
    }>(`/ai/providers/${providerId}`, payload),

  deleteProvider: (providerId: number) =>
    apiClient.delete<{ success: boolean; providers: AiProviderItem[] }>(`/ai/providers/${providerId}`),

  testProvider: (providerId: number) =>
    apiClient.post<{
      success: boolean;
      connected: boolean;
      status: string;
      latency_ms: number;
      models: string[];
      message: string;
      provider: AiProviderItem;
      providers: AiProviderItem[];
    }>(`/ai/providers/${providerId}/test`),

  setDefaultProvider: (providerId: number) =>
    apiClient.post<{ success: boolean; provider: AiProviderItem; providers: AiProviderItem[] }>(
      `/ai/providers/${providerId}/default`,
    ),

  // Conversations & Real Chat
  createConversation: (payload: { title?: string; provider_id?: number | null; model?: string; context?: string }) =>
    apiClient.post<{
      success: boolean;
      conversation: AiConversationDetail;
      conversations: AiConversationSummary[];
    }>("/ai/conversations", payload),

  getConversation: (conversationId: number) =>
    apiClient.get<{ conversation: AiConversationDetail }>(`/ai/conversations/${conversationId}`),

  deleteConversation: (conversationId: number) =>
    apiClient.delete<{ success: boolean; conversations: AiConversationSummary[] }>(
      `/ai/conversations/${conversationId}`,
    ),

  sendMessage: (
    conversationId: number,
    payload: {
      prompt: string;
      provider_id?: number | null;
      model?: string;
      context?: string;
      use_live_tools?: boolean;
      temperature?: number;
    },
  ) =>
    apiClient.post<{
      success: boolean;
      user_message: AiChatMessage;
      assistant_message: AiChatMessage;
      conversations: AiConversationSummary[];
      usage: AiUsageSummary;
    }>(`/ai/conversations/${conversationId}/messages`, payload, { timeoutMs: 180000 }),

  // Live Server Tools
  executeTool: (tool: string, args: Record<string, unknown> = {}, confirm = false) =>
    apiClient.post<{
      success: boolean;
      tool: string;
      requires_confirmation?: boolean;
      latency_ms?: number;
      result?: unknown;
      error?: string;
      message?: string;
    }>("/ai/tools/execute", { tool, args, confirm }, { timeoutMs: 90000 }),

  // Skills
  createSkill: (payload: {
    name: string;
    category: string;
    description: string;
    instructions: string;
    starter_prompt?: string;
    enabled?: boolean;
  }) => apiClient.post<{ success: boolean; skill: AiSkillItem; skills: AiSkillItem[] }>("/ai/skills", payload),

  updateSkill: (
    skillId: string,
    payload: Partial<{
      name: string;
      category: string;
      description: string;
      instructions: string;
      starter_prompt: string;
      enabled: boolean;
    }>,
  ) => apiClient.put<{ success: boolean; skill: AiSkillItem; skills: AiSkillItem[] }>(`/ai/skills/${skillId}`, payload),

  deleteSkill: (skillId: string) =>
    apiClient.delete<{ success: boolean; skills: AiSkillItem[] }>(`/ai/skills/${skillId}`),

  resetSkills: () => apiClient.post<{ success: boolean; skills: AiSkillItem[] }>("/ai/skills/reset"),

  // ChatOps
  saveChatOpsChannel: (
    channelId: string,
    payload: {
      enabled?: boolean;
      display_name?: string;
      bot_token?: string;
      chat_id?: string;
      webhook_url?: string;
      secret?: string;
      read_only?: boolean;
      clear_credentials?: boolean;
      test_on_save?: boolean;
    },
  ) =>
    apiClient.put<{
      success: boolean;
      channel: AiChatOpsChannel;
      test?: { success: boolean; message: string; latency_ms?: number } | null;
      channels: AiChatOpsChannel[];
      history?: AiChatOpsHistoryEntry[];
    }>(`/ai/chatops/${channelId}`, payload),

  verifyTelegramBot: (bot_token?: string) =>
    apiClient.post<{
      success: boolean;
      bot_username?: string;
      bot_name?: string;
      chats: Array<{ chat_id: string; label: string; type: string }>;
      message: string;
    }>("/ai/chatops/telegram/verify", { bot_token: bot_token ?? "" }),

  testChatOpsChannel: (channelId: string, message?: string) =>
    apiClient.post<{
      success: boolean;
      channel: string;
      latency_ms?: number;
      message: string;
      channels: AiChatOpsChannel[];
      history?: AiChatOpsHistoryEntry[];
    }>(`/ai/chatops/${channelId}/test`, { message }),

  sendChatOpsSummary: (channelId: string) =>
    apiClient.post<{
      success: boolean;
      channel: string;
      latency_ms?: number;
      message: string;
      summary?: string;
      channels: AiChatOpsChannel[];
      history?: AiChatOpsHistoryEntry[];
    }>(`/ai/chatops/${channelId}/summary`),

  broadcastChatOps: (message: string, channel_ids?: string[]) =>
    apiClient.post<{
      success: boolean;
      sent: number;
      total: number;
      message: string;
      channels: AiChatOpsChannel[];
      history?: AiChatOpsHistoryEntry[];
    }>("/ai/chatops/broadcast", { message, ...(channel_ids ? { channel_ids } : {}) }),

  clearChatOpsHistory: () => apiClient.delete<{ success: boolean; history: AiChatOpsHistoryEntry[] }>("/ai/chatops/history"),

  // Usage & Settings
  resetUsage: () => apiClient.delete<{ success: boolean; usage: AiUsageSummary }>("/ai/usage"),

  saveSettings: (settings: AiWorkspaceSettings) =>
    apiClient.put<{ success: boolean; settings: AiWorkspaceSettings; usage: AiUsageSummary }>("/ai/settings", settings),
};
