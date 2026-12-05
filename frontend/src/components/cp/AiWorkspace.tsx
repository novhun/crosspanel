import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  Activity,
  Bot,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronRight,
  Cloud,
  Cpu,
  Download,
  Gauge,
  KeyRound,
  Loader2,
  MessageSquare,
  Pencil,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Star,
  Terminal,
  Trash2,
  Wrench,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import {
  aiApi,
  type AiChatMessage,
  type AiChatOpsChannel,
  type AiChatOpsHistoryEntry,
  type AiConversationSummary,
  type AiProviderItem,
  type AiProviderPreset,
  type AiRuntimesInfo,
  type AiServerToolSpec,
  type AiSkillItem,
  type AiUsageSummary,
  type AiWorkspaceSettings,
  type ProviderPayload,
} from "@/api/ai.api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Switch } from "@/components/ui/switch";
import { PageHeader, Pill, Table, inputCls } from "@/components/cp/ui";
import { aiTools as fallbackTools } from "@/components/cp/ai-data";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

const tabs = ["Chat", "Connect & Models", "Skills", "Quota", "ChatOps", "Settings"] as const;
type TabName = (typeof tabs)[number];
const tabIcons: Record<TabName, typeof MessageSquare> = {
  Chat: MessageSquare,
  "Connect & Models": Cpu,
  Skills: BookOpen,
  Quota: Gauge,
  ChatOps: Plug,
  Settings: Settings2,
};

const CONTEXT_OPTIONS = ["Panel", "Website", "Database", "Services", "Docker", "Security"] as const;

const QUICK_PROMPTS = [
  "Check live CPU, RAM, disk space and top resource processes on this server.",
  "Audit my websites, proxy targets, and SSL certificate status.",
  "Inspect managed databases and recent backup files.",
  "Run a security baseline scan and summarize any findings.",
];

const isTestMode = import.meta.env.MODE === "test";

function statusTone(status: string): "success" | "danger" | "warning" | "muted" | "primary" {
  const s = (status || "").toLowerCase();
  if (s === "connected" || s === "running" || s === "ok") return "success";
  if (s === "error" || s === "failed") return "danger";
  if (s === "offline" || s === "stopped") return "warning";
  if (s === "configured") return "primary";
  return "muted";
}

function getErrMsg(err: unknown, fallback: string): string {
  if (err && typeof err === "object" && "message" in err && typeof (err as { message?: unknown }).message === "string") {
    return (err as { message: string }).message;
  }
  return fallback;
}

const DEFAULT_SETTINGS_STATE: AiWorkspaceSettings = {
  default_provider_id: null,
  default_model: "",
  language: "English",
  temperature: 0.4,
  max_tokens: 2048,
  auto_context: true,
  require_write_confirmation: true,
  system_prompt:
    "You are CrossPanel AI, a senior DevOps & server operations assistant integrated into CrossPanel. Collect read-only evidence first and request confirmation before any write changes.",
  enabled_tools: [],
  quota_daily_messages: 1000,
  quota_monthly_tokens: 2000000,
  quota_daily_tool_calls: 5000,
};

const EMPTY_USAGE: AiUsageSummary = {
  limits: { daily_messages: 1000, monthly_tokens: 2000000, daily_tool_calls: 5000 },
  current: {
    today_messages: 0,
    month_tokens: 0,
    today_tool_calls: 0,
    total_messages: 0,
    total_prompt_tokens: 0,
    total_completion_tokens: 0,
    total_tokens: 0,
    total_tool_calls: 0,
    avg_latency_ms: 0,
    success_rate: 100,
  },
  history: [],
  by_provider: [],
};

export function AiWorkspace() {
  const [tab, setTab] = useState<TabName>("Chat");
  const [loading, setLoading] = useState(false);

  // Core real backend state
  const [runtimes, setRuntimes] = useState<AiRuntimesInfo | null>(null);
  const [presets, setPresets] = useState<AiProviderPreset[]>([]);
  const [providers, setProviders] = useState<AiProviderItem[]>([]);
  const [conversations, setConversations] = useState<AiConversationSummary[]>([]);
  const [activeConvId, setActiveConvId] = useState<number | null>(null);
  const [messages, setMessages] = useState<AiChatMessage[]>([]);
  const [skills, setSkills] = useState<AiSkillItem[]>([]);
  const [tools, setTools] = useState<AiServerToolSpec[]>(isTestMode ? fallbackTools.map((t) => ({ ...t, executable: true })) : []);
  const [chatops, setChatops] = useState<AiChatOpsChannel[]>([]);
  const [chatopsHistory, setChatopsHistory] = useState<AiChatOpsHistoryEntry[]>([]);
  const [usage, setUsage] = useState<AiUsageSummary>(EMPTY_USAGE);
  const [settings, setSettings] = useState<AiWorkspaceSettings>(DEFAULT_SETTINGS_STATE);

  // Chat state
  const [selectedProviderId, setSelectedProviderId] = useState<number | null>(null);
  const [selectedModel, setSelectedModel] = useState("");
  const [context, setContext] = useState<string>("Panel");
  const [useLiveTools, setUseLiveTools] = useState(true);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState("");
  const chatEndRef = useRef<HTMLDivElement>(null);

  // Runtime actions state
  const [runtimeBusy, setRuntimeBusy] = useState<string | null>(null);
  const [runtimeOutput, setRuntimeOutput] = useState<{ title: string; command?: string | undefined; output: string } | null>(null);
  const [confirmUninstall, setConfirmUninstall] = useState<"ollama" | "agy" | null>(null);
  const [pullModelName, setPullModelName] = useState("");
  const [pullingModel, setPullingModel] = useState(false);
  const [deletingOllamaModel, setDeletingOllamaModel] = useState<string | null>(null);

  // Provider modal state
  const [providerModalOpen, setProviderModalOpen] = useState(false);
  const [editingProvider, setEditingProvider] = useState<AiProviderItem | null>(null);
  const [providerForm, setProviderForm] = useState<{
    name: string;
    provider_type: string;
    base_url: string;
    api_key: string;
    default_model: string;
    enabled: boolean;
    is_default: boolean;
    test_on_save: boolean;
  }>({
    name: "OpenAI (ChatGPT)",
    provider_type: "openai",
    base_url: "https://api.openai.com/v1",
    api_key: "",
    default_model: "gpt-4o-mini",
    enabled: true,
    is_default: false,
    test_on_save: true,
  });
  const [savingProvider, setSavingProvider] = useState(false);
  const [testingProviderId, setTestingProviderId] = useState<number | null>(null);

  // Tool drawer & runner state
  const [toolQuery, setToolQuery] = useState("");
  const [toolGroup, setToolGroup] = useState("All");
  const [toolDrawerOpen, setToolDrawerOpen] = useState(false);
  const [selectedTool, setSelectedTool] = useState<AiServerToolSpec | null>(null);
  const [toolArgsJson, setToolArgsJson] = useState("{}");
  const [toolConfirmWrite, setToolConfirmWrite] = useState(false);
  const [toolRunning, setToolRunning] = useState(false);
  const [toolRunOutput, setToolRunOutput] = useState<string>("");

  // Skill modal & filter state
  const [skillQuery, setSkillQuery] = useState("");
  const [skillCategory, setSkillCategory] = useState("All");
  const [skillModalOpen, setSkillModalOpen] = useState(false);
  const [editingSkill, setEditingSkill] = useState<AiSkillItem | null>(null);
  const [skillForm, setSkillForm] = useState({
    name: "",
    category: "Custom",
    description: "",
    instructions: "",
    starter_prompt: "",
    enabled: true,
  });
  const [savingSkill, setSavingSkill] = useState(false);

  // ChatOps modal, Telegram verify & broadcast state
  const [editingChannel, setEditingChannel] = useState<AiChatOpsChannel | null>(null);
  const [channelForm, setChannelForm] = useState({
    display_name: "",
    enabled: true,
    bot_token: "",
    chat_id: "",
    webhook_url: "",
    secret: "",
    read_only: true,
    test_on_save: true,
  });
  const [channelBusy, setChannelBusy] = useState<string | null>(null);
  const [tgVerifying, setTgVerifying] = useState(false);
  const [tgVerifyNote, setTgVerifyNote] = useState("");
  const [tgDetectedChats, setTgDetectedChats] = useState<Array<{ chat_id: string; label: string; type: string }>>([]);
  const [broadcastMsg, setBroadcastMsg] = useState("");
  const [broadcastTarget, setBroadcastTarget] = useState("all");
  const [broadcasting, setBroadcasting] = useState(false);

  // Settings saving state
  const [savingSettings, setSavingSettings] = useState(false);

  const selectedProvider = useMemo(
    () => providers.find((p) => p.id === selectedProviderId) ?? providers.find((p) => p.is_default) ?? providers[0] ?? null,
    [providers, selectedProviderId],
  );

  const availableModels = useMemo(() => {
    if (!selectedProvider) return [];
    const merged = new Set<string>();
    if (selectedProvider.default_model) merged.add(selectedProvider.default_model);
    for (const m of selectedProvider.models || []) {
      if (m) merged.add(m);
    }
    return Array.from(merged);
  }, [selectedProvider]);

  const loadConversationMessages = useCallback(async (convId: number) => {
    if (isTestMode) return;
    try {
      const res = await aiApi.getConversation(convId);
      setMessages(res.conversation.messages || []);
      if (res.conversation.context) setContext(res.conversation.context);
      if (res.conversation.provider_id) setSelectedProviderId(res.conversation.provider_id);
      if (res.conversation.model) setSelectedModel(res.conversation.model);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to load conversation messages"));
    }
  }, []);

  const loadOverview = useCallback(
    async (silent = false) => {
      if (isTestMode) return;
      if (!silent) setLoading(true);
      try {
        const data = await aiApi.getOverview();
        setRuntimes(data.runtimes);
        setPresets(data.presets || []);
        setProviders(data.providers || []);
        setConversations(data.conversations || []);
        setSkills(data.skills || []);
        setTools(data.tools || []);
        setChatops(data.chatops || []);
        setChatopsHistory(data.chatops_history || []);
        setUsage(data.usage || EMPTY_USAGE);
        if (data.settings) {
          setSettings(data.settings);
          setUseLiveTools(data.settings.auto_context);
        }

        // Initialize default provider & model selection if not set
        const provList = data.providers || [];
        const preferred =
          provList.find((p) => p.id === selectedProviderId) ||
          provList.find((p) => p.is_default && p.enabled) ||
          provList.find((p) => p.status === "connected" && p.enabled) ||
          provList[0] ||
          null;
        if (preferred) {
          setSelectedProviderId(preferred.id);
          setSelectedModel((prev) =>
            prev && (preferred.models || []).includes(prev) ? prev : preferred.default_model || preferred.models?.[0] || "",
          );
        }

        // Select first existing conversation if none selected
        if (!activeConvId && (data.conversations || []).length > 0) {
          const first = data.conversations[0];
          if (first) {
            setActiveConvId(first.id);
            await loadConversationMessages(first.id);
          }
        }
      } catch (err) {
        toast.error(getErrMsg(err, "Failed to load CrossPanel AI workspace"));
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [activeConvId, loadConversationMessages, selectedProviderId],
  );

  useEffect(() => {
    void loadOverview();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (typeof chatEndRef.current?.scrollIntoView === "function") {
      chatEndRef.current.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, sending]);

  // -------------------------------------------------------------------------
  // Chat Actions
  // -------------------------------------------------------------------------

  async function handleNewChat() {
    setChatError("");
    if (isTestMode) return;
    try {
      const res = await aiApi.createConversation({
        title: "New conversation",
        provider_id: selectedProvider?.id ?? null,
        model: selectedModel || selectedProvider?.default_model || "",
        context,
      });
      setConversations(res.conversations);
      setActiveConvId(res.conversation.id);
      setMessages([]);
      setDraft("");
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to create conversation"));
    }
  }

  async function handleSelectConversation(convId: number) {
    setActiveConvId(convId);
    setChatError("");
    await loadConversationMessages(convId);
  }

  async function handleDeleteConversation(convId: number) {
    const conv = conversations.find((c) => c.id === convId);
    const confirmed = await confirmAction({
      title: "Delete AI Conversation?",
      description: `Confirm permanently deleting conversation "${conv?.title || `#${convId}`}" and all of its messages.`,
      target: conv?.title || `Conversation #${convId}`,
      category: "Conversation Deletion",
      impact: "Deleted chat history and recorded AI tool outputs cannot be recovered.",
      tone: "danger",
      confirmLabel: "Yes, Delete Conversation",
    });
    if (!confirmed) return;
    try {
      const res = await aiApi.deleteConversation(convId);
      setConversations(res.conversations);
      if (activeConvId === convId) {
        const next = res.conversations[0];
        if (next) {
          setActiveConvId(next.id);
          await loadConversationMessages(next.id);
        } else {
          setActiveConvId(null);
          setMessages([]);
        }
      }
      toast.success("Conversation deleted.");
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to delete conversation"));
    }
  }

  async function handleSendPrompt(promptText?: string) {
    const text = (promptText ?? draft).trim();
    if (!text || sending) return;
    if (!selectedProvider) {
      setChatError("No AI provider configured yet. Connect OpenAI, Claude, DeepSeek, Gemini, Ollama, or AGY first.");
      toast.error("Please connect an AI provider first.");
      return;
    }

    setSending(true);
    setChatError("");
    try {
      let convId = activeConvId;
      if (!convId) {
        const created = await aiApi.createConversation({
          title: text.slice(0, 48),
          provider_id: selectedProvider.id,
          model: selectedModel || selectedProvider.default_model,
          context,
        });
        convId = created.conversation.id;
        setActiveConvId(convId);
        setConversations(created.conversations);
      }

      // Optimistic user bubble
      const tempUserMsg: AiChatMessage = {
        id: -Date.now(),
        conversation_id: convId,
        role: "user",
        content: text,
        provider_name: "",
        model: "",
        prompt_tokens: 0,
        completion_tokens: 0,
        total_tokens: 0,
        latency_ms: 0,
        tool_calls: [],
        pending_actions: [],
        created_at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, tempUserMsg]);
      setDraft("");

      const res = await aiApi.sendMessage(convId, {
        prompt: text,
        provider_id: selectedProvider.id,
        model: selectedModel || selectedProvider.default_model,
        context,
        use_live_tools: useLiveTools,
        temperature: settings.temperature,
      });

      setMessages((prev) => [...prev.filter((m) => m.id !== tempUserMsg.id), res.user_message, res.assistant_message]);
      setConversations(res.conversations);
      setUsage(res.usage);
    } catch (err) {
      const msg = getErrMsg(err, "AI provider request failed");
      setChatError(msg);
      toast.error(msg);
    } finally {
      setSending(false);
    }
  }

  function onChatSubmit(e: FormEvent) {
    e.preventDefault();
    void handleSendPrompt();
  }

  function onChatKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSendPrompt();
    }
  }

  // -------------------------------------------------------------------------
  // Runtime Actions (Ollama & AGY Install / Uninstall / Start / Stop / Pull)
  // -------------------------------------------------------------------------

  async function handleInstallRuntime(runtime: "ollama" | "agy") {
    const label = runtime.toUpperCase();
    const confirmed = await confirmAction({
      title: `Install ${label} AI Runtime?`,
      description: `Confirm downloading and installing the ${label} runtime on this host.`,
      target: label,
      category: "AI Runtime Installation",
      impact: "System packages or CLI binaries will be installed and configured for local AI execution.",
      tone: "info",
      confirmLabel: `Yes, Install ${label}`,
    });
    if (!confirmed) return;
    setRuntimeBusy(`install-${runtime}`);
    try {
      toast.info(`Installing ${runtime.toUpperCase()}... check Task Queue for live progress.`);
      const res = await aiApi.installRuntime(runtime);
      setRuntimes(res.runtimes);
      setProviders(res.providers);
      setRuntimeOutput({
        title: `Install ${runtime.toUpperCase()}`,
        command: res.command,
        output: res.output || res.message,
      });
      if (res.success) toast.success(res.message);
      else toast.error(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to install ${runtime}`));
    } finally {
      setRuntimeBusy(null);
    }
  }

  async function handleUninstallRuntime(runtime: "ollama" | "agy") {
    setConfirmUninstall(null);
    setRuntimeBusy(`uninstall-${runtime}`);
    try {
      const res = await aiApi.uninstallRuntime(runtime);
      setRuntimes(res.runtimes);
      setProviders(res.providers);
      setRuntimeOutput({
        title: `Uninstall ${runtime.toUpperCase()}`,
        command: res.command,
        output: res.output || res.message,
      });
      if (res.success) toast.success(res.message);
      else toast.error(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to uninstall ${runtime}`));
    } finally {
      setRuntimeBusy(null);
    }
  }

  async function handleOllamaService(action: "start" | "stop") {
    const confirmed = await confirmAction({
      title: action === "stop" ? "Stop Local Ollama Server?" : "Start Local Ollama Server?",
      description:
        action === "stop"
          ? "Confirm stopping the local Ollama inference daemon on this host."
          : "Confirm starting the local Ollama inference daemon to serve local LLM models.",
      target: "Ollama Local Runtime",
      category: "AI Service Control",
      impact:
        action === "stop"
          ? "Active local AI chat sessions and API calls routed to Ollama will fail until started again."
          : "Ollama will launch and load local models into memory when requested.",
      tone: action === "stop" ? "warning" : "info",
      confirmLabel: action === "stop" ? "Yes, Stop Ollama" : "Yes, Start Ollama",
    });
    if (!confirmed) return;
    setRuntimeBusy(`ollama-${action}`);
    try {
      const res = await aiApi.controlOllama(action);
      setRuntimes(res.runtimes);
      setProviders(res.providers);
      if (res.success) toast.success(res.message);
      else toast.warning(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to ${action} Ollama`));
    } finally {
      setRuntimeBusy(null);
    }
  }

  async function handlePullOllamaModel(modelToPull?: string) {
    const target = (modelToPull ?? pullModelName).trim();
    if (!target) return;
    setPullingModel(true);
    try {
      const res = await aiApi.pullOllamaModel(target, runtimes?.ollama.base_url);
      toast.success(res.message);
      setPullModelName("");
      // Refresh runtimes after a short delay to reflect newly pulled models
      setTimeout(() => void loadOverview(true), 4000);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to pull Ollama model '${target}'`));
    } finally {
      setPullingModel(false);
    }
  }

  async function handleDeleteOllamaModel(modelName: string) {
    const confirmed = await confirmAction({
      title: `Delete Local Ollama Model "${modelName}"?`,
      description: `Confirm permanently deleting model weights for "${modelName}" from local Ollama storage.`,
      target: modelName,
      category: "Model Deletion",
      impact: "This model will be deleted from disk. You will need to download it again if required later.",
      tone: "danger",
      confirmLabel: "Yes, Delete Model",
    });
    if (!confirmed) return;
    setDeletingOllamaModel(modelName);
    try {
      const res = await aiApi.deleteOllamaModel(modelName);
      setRuntimes(res.runtimes);
      setProviders(res.providers);
      toast.success(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to delete model '${modelName}'`));
    } finally {
      setDeletingOllamaModel(null);
    }
  }

  async function handleUpdateAgy() {
    const confirmed = await confirmAction({
      title: "Update AGY CLI Runtime?",
      description: "Confirm upgrading the installed AGY CLI binary to the latest release.",
      target: "AGY CLI",
      category: "AI Runtime Maintenance",
      impact: "The local AGY CLI package will be upgraded in place.",
      tone: "warning",
      confirmLabel: "Yes, Update AGY",
    });
    if (!confirmed) return;
    setRuntimeBusy("update-agy");
    try {
      const res = await aiApi.updateAgy();
      setRuntimes(res.runtimes);
      setProviders(res.providers);
      setRuntimeOutput({ title: "Update AGY CLI", output: res.output || res.message });
      if (res.success) toast.success(res.message);
      else toast.error(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to update AGY CLI"));
    } finally {
      setRuntimeBusy(null);
    }
  }

  // -------------------------------------------------------------------------
  // Provider CRUD Actions
  // -------------------------------------------------------------------------

  function openAddProviderModal(preset?: AiProviderPreset) {
    const p = preset ?? presets.find((x) => x.id === "openai") ?? presets[0];
    setEditingProvider(null);
    setProviderForm({
      name: p?.name ?? "Custom AI API",
      provider_type: p?.id ?? "custom",
      base_url: p?.default_base_url ?? "",
      api_key: "",
      default_model: p?.default_model ?? "",
      enabled: true,
      is_default: providers.length === 0,
      test_on_save: true,
    });
    setProviderModalOpen(true);
  }

  function openEditProviderModal(item: AiProviderItem) {
    setEditingProvider(item);
    setProviderForm({
      name: item.name,
      provider_type: item.provider_type,
      base_url: item.base_url,
      api_key: "",
      default_model: item.default_model,
      enabled: item.enabled,
      is_default: item.is_default,
      test_on_save: true,
    });
    setProviderModalOpen(true);
  }

  async function handleSaveProvider(e: FormEvent) {
    e.preventDefault();
    setSavingProvider(true);
    try {
      const payload: ProviderPayload = {
        name: providerForm.name.trim(),
        provider_type: providerForm.provider_type,
        base_url: providerForm.base_url.trim(),
        ...(providerForm.api_key.trim() ? { api_key: providerForm.api_key.trim() } : {}),
        default_model: providerForm.default_model.trim(),
        enabled: providerForm.enabled,
        is_default: providerForm.is_default,
        test_on_save: providerForm.test_on_save,
      };
      const res = editingProvider
        ? await aiApi.updateProvider(editingProvider.id, payload)
        : await aiApi.createProvider(payload);
      setProviders(res.providers);
      setProviderModalOpen(false);
      if (res.test) {
        if (res.test.connected) {
          toast.success(`${res.provider.name} connected (${res.test.latency_ms}ms)`);
        } else {
          toast.warning(`Saved ${res.provider.name}, but connection check failed: ${res.test.message}`);
        }
      } else {
        toast.success(`Saved provider ${res.provider.name}`);
      }
      if (res.provider.is_default || !selectedProviderId) {
        setSelectedProviderId(res.provider.id);
        setSelectedModel(res.provider.default_model || res.provider.models?.[0] || "");
      }
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to save AI provider"));
    } finally {
      setSavingProvider(false);
    }
  }

  async function handleTestProvider(providerId: number) {
    setTestingProviderId(providerId);
    try {
      const res = await aiApi.testProvider(providerId);
      setProviders(res.providers);
      if (res.connected) {
        toast.success(`${res.message} (${res.latency_ms}ms)`);
      } else {
        toast.error(res.message);
      }
    } catch (err) {
      toast.error(getErrMsg(err, "Connection test failed"));
    } finally {
      setTestingProviderId(null);
    }
  }

  async function handleSetDefaultProvider(provider: AiProviderItem) {
    try {
      const res = await aiApi.setDefaultProvider(provider.id);
      setProviders(res.providers);
      setSelectedProviderId(provider.id);
      setSelectedModel(provider.default_model || provider.models?.[0] || "");
      toast.success(`Default AI provider set to ${provider.name}`);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to set default provider"));
    }
  }

  async function handleDeleteProvider(provider: AiProviderItem) {
    const confirmed = await confirmAction({
      title: `Remove AI Provider "${provider.name}"?`,
      description: `Confirm permanently deleting AI provider profile "${provider.name}" (${provider.provider_type}) and its stored credentials.`,
      target: `${provider.name} (${provider.provider_type})`,
      category: "AI Provider Removal",
      impact: "Any conversations or ChatOps integrations using this provider will need to select another configured provider.",
      tone: "danger",
      confirmLabel: "Yes, Remove Provider",
    });
    if (!confirmed) return;
    try {
      const res = await aiApi.deleteProvider(provider.id);
      setProviders(res.providers);
      if (selectedProviderId === provider.id) {
        const next = res.providers[0] ?? null;
        setSelectedProviderId(next?.id ?? null);
        setSelectedModel(next?.default_model ?? "");
      }
      toast.success(`Removed ${provider.name}`);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to delete provider"));
    }
  }

  function handleUseProviderInChat(provider: AiProviderItem, modelOverride?: string) {
    setSelectedProviderId(provider.id);
    setSelectedModel(modelOverride || provider.default_model || provider.models?.[0] || "");
    setTab("Chat");
  }

  // -------------------------------------------------------------------------
  // Live Server Tools Toggle & Direct Execution
  // -------------------------------------------------------------------------

  async function handleToggleTool(toolName: string, enabled: boolean) {
    const nextEnabled = enabled
      ? Array.from(new Set([...settings.enabled_tools, toolName]))
      : settings.enabled_tools.filter((n) => n !== toolName);
    const nextSettings = { ...settings, enabled_tools: nextEnabled };
    setSettings(nextSettings);
    if (isTestMode) return;
    try {
      await aiApi.saveSettings(nextSettings);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to update tool setting"));
    }
  }

  function openToolRunner(t: AiServerToolSpec) {
    setSelectedTool(t);
    setToolArgsJson(t.args && t.args.trim().startsWith("{") ? t.args : "{}");
    setToolConfirmWrite(false);
    setToolRunOutput("");
  }

  async function handleExecuteSelectedTool() {
    if (!selectedTool) return;
    let parsedArgs: Record<string, unknown> = {};
    try {
      parsedArgs = toolArgsJson.trim() ? JSON.parse(toolArgsJson) : {};
    } catch {
      toast.error("Arguments must be valid JSON (e.g. {})");
      return;
    }
    setToolRunning(true);
    setToolRunOutput("");
    try {
      const res = await aiApi.executeTool(selectedTool.name, parsedArgs, toolConfirmWrite);
      if (res.requires_confirmation) {
        toast.warning(res.message || "Please check confirmation before running this write tool.");
        setToolRunOutput(JSON.stringify(res, null, 2));
      } else if (res.success) {
        toast.success(`Executed ${selectedTool.name} (${res.latency_ms ?? 0}ms)`);
        setToolRunOutput(JSON.stringify(res.result, null, 2));
        void loadOverview(true);
      } else {
        toast.error(res.error || "Tool execution failed");
        setToolRunOutput(JSON.stringify(res, null, 2));
      }
    } catch (err) {
      const msg = getErrMsg(err, "Tool execution error");
      toast.error(msg);
      setToolRunOutput(msg);
    } finally {
      setToolRunning(false);
    }
  }

  // -------------------------------------------------------------------------
  // Skills CRUD & Helpers
  // -------------------------------------------------------------------------

  const skillCategories = useMemo(
    () => ["All", ...Array.from(new Set(skills.map((s) => s.category || "Custom")))],
    [skills],
  );

  const filteredSkills = useMemo(
    () =>
      skills.filter(
        (s) =>
          (skillCategory === "All" || s.category === skillCategory) &&
          `${s.name} ${s.category} ${s.description} ${s.instructions}`
            .toLowerCase()
            .includes(skillQuery.toLowerCase()),
      ),
    [skills, skillCategory, skillQuery],
  );

  function openNewSkill() {
    setEditingSkill(null);
    setSkillForm({ name: "", category: "Operations", description: "", instructions: "", starter_prompt: "", enabled: true });
    setSkillModalOpen(true);
  }

  function openEditSkill(s: AiSkillItem) {
    setEditingSkill(s);
    setSkillForm({
      name: s.name,
      category: s.category,
      description: s.description,
      instructions: s.instructions,
      starter_prompt: s.starter_prompt || "",
      enabled: s.enabled,
    });
    setSkillModalOpen(true);
  }

  async function handleSaveSkill(e: FormEvent) {
    e.preventDefault();
    if (!skillForm.name.trim()) return;
    setSavingSkill(true);
    try {
      const res = editingSkill
        ? await aiApi.updateSkill(editingSkill.id, skillForm)
        : await aiApi.createSkill(skillForm);
      setSkills(res.skills);
      setSkillModalOpen(false);
      toast.success(editingSkill ? "Skill updated" : "Skill created");
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to save skill"));
    } finally {
      setSavingSkill(false);
    }
  }

  async function handleToggleSkill(s: AiSkillItem, enabled: boolean) {
    setSkills((prev) => prev.map((item) => (item.id === s.id ? { ...item, enabled } : item)));
    try {
      const res = await aiApi.updateSkill(s.id, { enabled });
      setSkills(res.skills);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to toggle skill"));
    }
  }

  async function handleDeleteSkill(s: AiSkillItem) {
    const confirmed = await confirmAction({
      title: `Delete AI Skill "${s.name}"?`,
      description: `Confirm permanently deleting skill "${s.name}" from your AI Skills library.`,
      target: s.name,
      category: "Skill Removal",
      impact: "Custom instructions and starter prompts stored in this skill will be permanently removed.",
      tone: "danger",
      confirmLabel: "Yes, Delete Skill",
    });
    if (!confirmed) return;
    try {
      const res = await aiApi.deleteSkill(s.id);
      setSkills(res.skills);
      toast.success(`Deleted skill "${s.name}".`);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to delete skill"));
    }
  }

  async function handleResetBuiltinSkills() {
    const confirmed = await confirmAction({
      title: "Restore Built-in AI Skills?",
      description: "Confirm resetting all built-in CrossPanel AI skills back to their default instructions.",
      target: "Built-in AI Skills",
      category: "Configuration Reset",
      impact: "Any manual edits made to built-in skills will be overwritten with CrossPanel defaults.",
      tone: "warning",
      confirmLabel: "Yes, Restore Defaults",
    });
    if (!confirmed) return;
    try {
      const res = await aiApi.resetSkills();
      setSkills(res.skills);
      toast.success(`Restored ${res.skills.length} skills`);
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to restore built-in skills"));
    }
  }

  async function handleRunSkillInChat(s: AiSkillItem) {
    if (!s.enabled && !isTestMode) {
      await handleToggleSkill(s, true);
    }
    const prompt =
      s.starter_prompt?.trim() || `Using the "${s.name}" skill, inspect my server and help with: ${s.description}`;
    setDraft(prompt);
    setTab("Chat");
    toast.success(`Loaded "${s.name}" into Chat`);
  }

  // -------------------------------------------------------------------------
  // ChatOps Actions
  // -------------------------------------------------------------------------

  function isChannelConfigured(ch: AiChatOpsChannel): boolean {
    if (typeof ch.configured === "boolean") return ch.configured;
    return ch.id === "telegram" ? ch.has_bot_token && Boolean(ch.chat_id) : ch.has_webhook_url;
  }

  function openChannelConfig(ch: AiChatOpsChannel) {
    const configured = isChannelConfigured(ch);
    setEditingChannel(ch);
    setTgVerifyNote("");
    setTgDetectedChats([]);
    setChannelForm({
      display_name: ch.display_name || `${ch.name} Ops`,
      enabled: configured ? ch.enabled : true,
      bot_token: "",
      chat_id: ch.chat_id || "",
      webhook_url: ch.webhook_url || "",
      secret: "",
      read_only: ch.read_only,
      test_on_save: true,
    });
  }

  async function handleVerifyTelegramBot() {
    setTgVerifying(true);
    setTgVerifyNote("");
    setTgDetectedChats([]);
    try {
      const res = await aiApi.verifyTelegramBot(channelForm.bot_token.trim() || undefined);
      setTgVerifyNote(res.message);
      setTgDetectedChats(res.chats || []);
      if (res.success) {
        toast.success(res.message);
        if (!channelForm.chat_id.trim() && res.chats && res.chats.length > 0 && res.chats[0]) {
          setChannelForm((f) => ({ ...f, chat_id: res.chats[0]?.chat_id ?? f.chat_id }));
        }
      } else {
        toast.error(res.message);
      }
    } catch (err) {
      const msg = getErrMsg(err, "Failed to verify Telegram bot");
      setTgVerifyNote(msg);
      toast.error(msg);
    } finally {
      setTgVerifying(false);
    }
  }

  async function handleSaveChannel(e: FormEvent) {
    e.preventDefault();
    if (!editingChannel) return;
    setChannelBusy(editingChannel.id);
    try {
      const res = await aiApi.saveChatOpsChannel(editingChannel.id, {
        display_name: channelForm.display_name.trim(),
        enabled: channelForm.enabled,
        ...(channelForm.bot_token.trim() ? { bot_token: channelForm.bot_token.trim() } : {}),
        ...(editingChannel.id === "telegram" ? { chat_id: channelForm.chat_id.trim() } : {}),
        ...(channelForm.webhook_url.trim() ? { webhook_url: channelForm.webhook_url.trim() } : {}),
        ...(channelForm.secret.trim() ? { secret: channelForm.secret.trim() } : {}),
        read_only: channelForm.read_only,
        test_on_save: channelForm.test_on_save,
      });
      setChatops(res.channels);
      if (res.history) setChatopsHistory(res.history);
      setEditingChannel(null);
      if (res.test) {
        if (res.test.success) {
          toast.success(`${editingChannel.name} saved & verified (${res.test.latency_ms ?? 0}ms)`);
        } else {
          toast.warning(`Saved ${editingChannel.name}, but live test failed: ${res.test.message}`);
        }
      } else {
        toast.success(`Saved ${editingChannel.name} ChatOps configuration`);
      }
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to save ChatOps channel"));
    } finally {
      setChannelBusy(null);
    }
  }

  async function handleToggleChannelEnabled(ch: AiChatOpsChannel, enabled: boolean) {
    if (!isChannelConfigured(ch)) {
      openChannelConfig(ch);
      toast.info(`Configure ${ch.name} credentials first`);
      return;
    }
    setChatops((prev) => prev.map((c) => (c.id === ch.id ? { ...c, enabled } : c)));
    try {
      const res = await aiApi.saveChatOpsChannel(ch.id, { enabled });
      setChatops(res.channels);
      toast.success(`${ch.name} ${enabled ? "enabled" : "disabled"}`);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to update ${ch.name}`));
    }
  }

  async function handleDisconnectChannel(ch: AiChatOpsChannel) {
    setChannelBusy(`clear-${ch.id}`);
    try {
      const res = await aiApi.saveChatOpsChannel(ch.id, { clear_credentials: true });
      setChatops(res.channels);
      if (editingChannel?.id === ch.id) setEditingChannel(null);
      toast.success(`Cleared ${ch.name} credentials`);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to clear ${ch.name}`));
    } finally {
      setChannelBusy(null);
    }
  }

  async function handleTestChannel(ch: AiChatOpsChannel) {
    setChannelBusy(`test-${ch.id}`);
    try {
      const res = await aiApi.testChatOpsChannel(ch.id);
      setChatops(res.channels);
      if (res.history) setChatopsHistory(res.history);
      if (res.success) toast.success(`${res.message} (${res.latency_ms ?? 0}ms)`);
      else toast.error(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to test ${ch.name}`));
    } finally {
      setChannelBusy(null);
    }
  }

  async function handleSendChannelSummary(ch: AiChatOpsChannel) {
    setChannelBusy(`summary-${ch.id}`);
    try {
      const res = await aiApi.sendChatOpsSummary(ch.id);
      setChatops(res.channels);
      if (res.history) setChatopsHistory(res.history);
      if (res.success) toast.success(`Live server summary delivered to ${ch.name}`);
      else toast.error(res.message);
    } catch (err) {
      toast.error(getErrMsg(err, `Failed to send summary to ${ch.name}`));
    } finally {
      setChannelBusy(null);
    }
  }

  async function handleBroadcastMessage(e: FormEvent) {
    e.preventDefault();
    const text = broadcastMsg.trim();
    if (!text) return;
    setBroadcasting(true);
    try {
      const targets = broadcastTarget === "all" ? undefined : [broadcastTarget];
      const res = await aiApi.broadcastChatOps(text, targets);
      setChatops(res.channels);
      if (res.history) setChatopsHistory(res.history);
      if (res.success) {
        toast.success(res.message);
        setBroadcastMsg("");
      } else {
        toast.error(res.message);
      }
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to send ChatOps message"));
    } finally {
      setBroadcasting(false);
    }
  }

  async function handleClearChatOpsHistory() {
    try {
      const res = await aiApi.clearChatOpsHistory();
      setChatopsHistory(res.history);
      toast.success("ChatOps delivery history cleared");
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to clear delivery history"));
    }
  }

  // -------------------------------------------------------------------------
  // Settings & Usage Actions
  // -------------------------------------------------------------------------

  async function handleSaveSettings(e: FormEvent) {
    e.preventDefault();
    setSavingSettings(true);
    try {
      const res = await aiApi.saveSettings(settings);
      setSettings(res.settings);
      setUsage(res.usage);
      setUseLiveTools(res.settings.auto_context);
      toast.success("AI settings saved to CrossPanel database");
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to save AI settings"));
    } finally {
      setSavingSettings(false);
    }
  }

  async function handleResetUsage() {
    try {
      const res = await aiApi.resetUsage();
      setUsage(res.usage);
      toast.success("Usage statistics reset");
    } catch (err) {
      toast.error(getErrMsg(err, "Failed to reset usage"));
    }
  }

  // Filtered tools for sidebar & Settings
  const filteredTools = useMemo(
    () =>
      tools.filter(
        (t) =>
          (toolGroup === "All" || t.group === toolGroup) &&
          `${t.name} ${t.description} ${t.group}`.toLowerCase().includes(toolQuery.toLowerCase()),
      ),
    [tools, toolGroup, toolQuery],
  );

  const toolGroups = useMemo(() => ["All", ...Array.from(new Set(tools.map((t) => t.group)))], [tools]);

  const toolCatalog = (
    <>
      <div className="mb-4 grid grid-cols-[minmax(0,1fr)_auto] gap-2">
        <input
          className={`${inputCls} min-w-0`}
          aria-label="Search available tools"
          placeholder="Search live tools..."
          value={toolQuery}
          onChange={(e) => setToolQuery(e.target.value)}
        />
        <select
          className={`${inputCls} w-28 px-2`}
          aria-label="Tool category"
          value={toolGroup}
          onChange={(e) => setToolGroup(e.target.value)}
        >
          {toolGroups.map((g) => (
            <option key={g}>{g}</option>
          ))}
        </select>
      </div>
      <div className="divide-y divide-border">
        {filteredTools.map((t) => (
          <article key={t.name} className="py-3">
            <div className="flex items-center gap-3">
              <div className="min-w-0 flex-1">
                <Button
                  className="h-auto min-w-0 max-w-full justify-start whitespace-normal p-0 text-left text-foreground"
                  variant="link"
                  onClick={() => openToolRunner(t)}
                >
                  {t.name}
                  <ChevronRight className="text-muted-foreground" />
                </Button>
                <div className="mt-1.5 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
                  <span>{t.group}</span>
                  <span className={t.write ? "text-warning" : "text-success"}>
                    {t.write ? "Confirm write" : "Read-only live"}
                  </span>
                </div>
              </div>
              <Switch
                className="shrink-0"
                aria-label={`Enable ${t.name}`}
                checked={settings.enabled_tools.includes(t.name)}
                onCheckedChange={(value) => void handleToggleTool(t.name, value)}
              />
            </div>
          </article>
        ))}
      </div>
      {!filteredTools.length && <p className="py-8 text-center text-sm text-muted-foreground">No matching tools.</p>}
    </>
  );

  const selectedPreset = useMemo(
    () => presets.find((p) => p.id === providerForm.provider_type),
    [presets, providerForm.provider_type],
  );

  const connectedProvidersCount = providers.filter((p) => p.status === "connected").length;
  const ollamaProvider = providers.find((p) => p.provider_type === "ollama") ?? null;
  const agyProvider = providers.find((p) => p.provider_type === "agy") ?? null;

  return (
    <>
      <PageHeader
        title="AI Hub"
        desc="Local AI runtimes (Ollama & AGY), cloud LLM APIs (ChatGPT, Claude, DeepSeek, Gemini), and live CrossPanel server tools."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => void loadOverview()} disabled={loading}>
              <RefreshCw className={loading ? "animate-spin" : ""} />
              Refresh
            </Button>
            <Button size="sm" onClick={() => openAddProviderModal()}>
              <Plus />
              Connect API
            </Button>
          </div>
        }
      />

      {/* Live status strip */}
      <div className="mb-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="flex items-center justify-between rounded-xl border border-border bg-card/70 px-4 py-3">
          <div>
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Ollama Runtime</p>
            <p className="mt-1 text-sm font-semibold">
              {runtimes?.ollama.running
                ? `Running · ${runtimes.ollama.models.length} model(s)`
                : runtimes?.ollama.installed
                  ? "Installed · Stopped"
                  : "Not installed"}
            </p>
          </div>
          <Pill tone={runtimes?.ollama.running ? "success" : runtimes?.ollama.installed ? "warning" : "muted"}>
            {runtimes?.ollama.running ? "Online" : runtimes?.ollama.installed ? "Stopped" : "Installable"}
          </Pill>
        </div>

        <div className="flex items-center justify-between rounded-xl border border-border bg-card/70 px-4 py-3">
          <div>
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Antigravity CLI (agy)</p>
            <p className="mt-1 truncate text-sm font-semibold">
              {runtimes?.agy.installed ? `v${runtimes.agy.version.replace(/^v/i, "")}` : "Not installed"}
            </p>
          </div>
          <Pill tone={runtimes?.agy.installed ? "success" : "muted"}>
            {runtimes?.agy.installed ? "Ready" : "Installable"}
          </Pill>
        </div>

        <div className="flex items-center justify-between rounded-xl border border-border bg-card/70 px-4 py-3">
          <div>
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Connected Providers</p>
            <p className="mt-1 text-sm font-semibold">
              {connectedProvidersCount} / {providers.length} active
            </p>
          </div>
          <Pill tone={connectedProvidersCount > 0 ? "primary" : "muted"}>
            {selectedProvider ? selectedProvider.name.split(" ")[0] : "None"}
          </Pill>
        </div>

        <div className="flex items-center justify-between rounded-xl border border-border bg-card/70 px-4 py-3">
          <div>
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Live Usage (Month)</p>
            <p className="mt-1 font-mono text-sm font-semibold text-cyan">
              {usage.current.month_tokens.toLocaleString()} tok · {usage.current.today_messages} today
            </p>
          </div>
          <Activity className="h-4 w-4 text-cyan" />
        </div>
      </div>

      {/* Section Tabs */}
      <div
        className="mb-6 grid grid-cols-3 gap-1 border-b border-border min-[1100px]:flex"
        role="tablist"
        aria-label="AI sections"
      >
        {tabs.map((name) => {
          const Icon = tabIcons[name];
          return (
            <Button
              key={name}
              role="tab"
              aria-selected={tab === name}
              variant="ghost"
              className={`h-11 shrink-0 rounded-none border-b-2 px-2 min-[1100px]:px-4 ${
                tab === name ? "border-cyan bg-cyan/5 text-cyan" : "border-transparent text-muted-foreground"
              }`}
              onClick={() => setTab(name)}
            >
              <Icon />
              {name}
            </Button>
          );
        })}
      </div>

      {/* =================================================================== */}
      {/* TAB 1: LIVE AI CHAT                                                 */}
      {/* =================================================================== */}
      {tab === "Chat" && (
        <div className="grid min-w-0 gap-6 xl:grid-cols-[200px_minmax(0,1fr)] 2xl:grid-cols-[210px_minmax(0,1fr)_300px]">
          {/* Conversations Sidebar */}
          <aside className="min-w-0 xl:border-r xl:border-border xl:pr-4">
            <div className="flex items-center gap-2 xl:block">
              <Button className="shrink-0 xl:mb-5 xl:w-full" variant="outline" onClick={() => void handleNewChat()}>
                <Plus />
                New Chat
              </Button>
              <select
                aria-label="Conversation"
                className={`${inputCls} min-w-0 xl:hidden`}
                value={activeConvId ?? ""}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  if (id) void handleSelectConversation(id);
                }}
              >
                {!conversations.length && <option value="">New conversation</option>}
                {conversations.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.title}
                  </option>
                ))}
              </select>
            </div>
            <h2 className="mb-3 hidden text-xs font-semibold uppercase tracking-wider text-muted-foreground xl:block">
              Conversations ({conversations.length})
            </h2>
            <div className="hidden max-h-[600px] space-y-1 overflow-y-auto pr-1 xl:block">
              {conversations.map((c) => (
                <div key={c.id} className="group flex items-center gap-1">
                  <Button
                    className="h-auto min-h-10 min-w-0 flex-1 justify-start px-2.5 py-2.5 text-left"
                    variant={c.id === activeConvId ? "secondary" : "ghost"}
                    onClick={() => void handleSelectConversation(c.id)}
                  >
                    <MessageSquare className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-medium">{c.title}</p>
                      <p className="text-[10px] text-muted-foreground">
                        {c.message_count} msg · {c.context}
                      </p>
                    </div>
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="h-7 w-7 shrink-0 opacity-0 transition group-hover:opacity-100"
                    aria-label={`Delete ${c.title}`}
                    onClick={() => void handleDeleteConversation(c.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-muted-foreground hover:text-destructive" />
                  </Button>
                </div>
              ))}
              {!conversations.length && (
                <p className="px-2 py-6 text-xs text-muted-foreground">No saved chats yet. Start typing to create one.</p>
              )}
            </div>
          </aside>

          {/* Main Chat Column */}
          <section className="flex min-w-0 flex-col">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex min-w-0 items-center gap-3">
                <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg border border-cyan/25 bg-cyan/10">
                  <Bot className="h-5 w-5 text-cyan" />
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-semibold">CrossPanel AI</h2>
                    {selectedProvider && (
                      <Pill tone={statusTone(selectedProvider.status)}>{selectedProvider.status}</Pill>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {selectedProvider ? `${selectedProvider.name} · ${selectedModel || selectedProvider.default_model}` : "No provider selected"}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <Button variant="outline" size="sm" onClick={() => setTab("Connect & Models")}>
                  <Cpu className="h-3.5 w-3.5" />
                  Providers
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Live Server Tools"
                  title="Live Server Tools"
                  className="2xl:hidden"
                  onClick={() => setToolDrawerOpen(true)}
                >
                  <Wrench />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="AI Settings"
                  title="AI Settings"
                  onClick={() => setTab("Settings")}
                >
                  <Settings2 />
                </Button>
                {activeConvId && (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Delete conversation"
                    title="Delete conversation"
                    onClick={() => void handleDeleteConversation(activeConvId)}
                  >
                    <Trash2 />
                  </Button>
                )}
              </div>
            </div>

            {/* Provider / Model / Context Selector Bar */}
            <div className="mb-4 grid gap-3 border-y border-border py-3 sm:grid-cols-3">
              <label className="min-w-0 space-y-1 text-xs text-muted-foreground">
                <span>AI Provider</span>
                <select
                  aria-label="AI provider"
                  className={`${inputCls} text-foreground`}
                  value={selectedProvider?.id ?? ""}
                  onChange={(e) => {
                    const id = Number(e.target.value);
                    const p = providers.find((item) => item.id === id) ?? null;
                    setSelectedProviderId(p?.id ?? null);
                    setSelectedModel(p?.default_model || p?.models?.[0] || "");
                    setChatError("");
                  }}
                >
                  {!providers.length && <option value="">No provider configured</option>}
                  {providers.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.status})
                    </option>
                  ))}
                </select>
              </label>

              <label className="min-w-0 space-y-1 text-xs text-muted-foreground">
                <span>Model</span>
                <select
                  aria-label="Chat model"
                  className={`${inputCls} text-foreground`}
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                >
                  {!availableModels.length && <option value="">Default model</option>}
                  {availableModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </label>

              <label className="min-w-0 space-y-1 text-xs text-muted-foreground">
                <span>Live Server Context</span>
                <select
                  aria-label="Chat context"
                  className={`${inputCls} text-foreground`}
                  value={context}
                  onChange={(e) => setContext(e.target.value)}
                >
                  {CONTEXT_OPTIONS.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
              </label>
            </div>

            {/* Error Banner */}
            {chatError && (
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-xs text-destructive">
                <div className="flex items-start gap-2">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span className="break-words">{chatError}</span>
                </div>
                <Button size="sm" variant="outline" onClick={() => setTab("Connect & Models")}>
                  Check Connection
                </Button>
              </div>
            )}

            {/* Message Feed */}
            <div
              className="h-80 space-y-5 overflow-y-auto py-4 pr-1 sm:h-96 2xl:h-[470px]"
              role="log"
              aria-label="Chat messages"
              aria-live="polite"
            >
              {messages.map((m) => (
                <div key={m.id} className="flex gap-3">
                  <div
                    className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg ${
                      m.role === "user" ? "bg-primary/15 text-cyan" : "bg-success/10 text-success"
                    }`}
                  >
                    {m.role === "user" ? <span className="text-[10px] font-bold">YOU</span> : <Bot className="h-4 w-4" />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      <span className="font-semibold text-foreground">
                        {m.role === "user" ? "You" : m.provider_name || "CrossPanel AI"}
                      </span>
                      {m.model && <span className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px]">{m.model}</span>}
                      {m.latency_ms > 0 && <span className="font-mono text-[10px]">{m.latency_ms}ms</span>}
                      {m.total_tokens > 0 && <span className="font-mono text-[10px]">{m.total_tokens} tok</span>}
                    </div>

                    {/* Live Tool Evidence Chips */}
                    {m.tool_calls && m.tool_calls.length > 0 && (
                      <div className="mb-2 flex flex-wrap gap-1.5">
                        {m.tool_calls.map((tc, idx) => (
                          <span
                            key={`${tc.tool}-${idx}`}
                            title={tc.summary}
                            className="inline-flex items-center gap-1 rounded-md border border-cyan/30 bg-cyan/5 px-2 py-0.5 text-[11px] text-cyan"
                          >
                            <Wrench className="h-3 w-3" />
                            {tc.tool}
                            <span className="text-muted-foreground">({tc.latency_ms}ms)</span>
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="whitespace-pre-wrap break-words rounded-xl border border-border/60 bg-card/60 px-4 py-3 text-sm leading-7">
                      {m.content}
                    </div>
                  </div>
                </div>
              ))}

              {sending && (
                <div className="flex items-center gap-3 text-sm text-muted-foreground">
                  <div className="grid h-8 w-8 place-items-center rounded-lg bg-cyan/10 text-cyan">
                    <Loader2 className="h-4 w-4 animate-spin" />
                  </div>
                  <span>
                    {useLiveTools ? "Collecting live server telemetry & querying " : "Querying "}
                    <strong className="text-foreground">{selectedProvider?.name}</strong>...
                  </span>
                </div>
              )}

              {!messages.length && !sending && (
                <div className="flex h-full flex-col items-center justify-center gap-4 text-center">
                  <div className="grid h-14 w-14 place-items-center rounded-xl border border-cyan/25 bg-cyan/10">
                    <Sparkles className="h-7 w-7 text-cyan" />
                  </div>
                  <div>
                    <h3 className="font-display text-base font-semibold">Ask CrossPanel AI with live server data</h3>
                    <p className="mt-1 max-w-md text-xs text-muted-foreground">
                      Connected to real local runtimes (Ollama, AGY) and cloud LLM APIs (ChatGPT, Claude, DeepSeek, Gemini).
                    </p>
                  </div>
                  <div className="grid max-w-xl gap-2 sm:grid-cols-2">
                    {QUICK_PROMPTS.map((qp) => (
                      <button
                        key={qp}
                        type="button"
                        onClick={() => void handleSendPrompt(qp)}
                        className="rounded-lg border border-border bg-secondary/40 px-3 py-2 text-left text-xs text-muted-foreground transition hover:border-cyan/40 hover:bg-secondary hover:text-foreground"
                      >
                        {qp}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            {/* Composer */}
            <form
              onSubmit={onChatSubmit}
              className="mt-3 overflow-hidden rounded-xl border border-input bg-secondary/30 focus-within:ring-1 focus-within:ring-ring"
            >
              <textarea
                aria-label="Message AI"
                className="block min-h-24 w-full resize-y bg-transparent p-4 text-sm outline-none placeholder:text-muted-foreground"
                placeholder="Ask about your server, websites, databases, Docker containers, SSL, or logs... (Enter to send)"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={onChatKeyDown}
                disabled={sending}
              />
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/50 px-4 py-2.5">
                <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
                  <Switch checked={useLiveTools} onCheckedChange={setUseLiveTools} aria-label="Attach live server tools" />
                  <ShieldCheck className="h-3.5 w-3.5 text-success" />
                  <span>
                    {useLiveTools
                      ? `Live read-only server tools active (${settings.enabled_tools.length} enabled)`
                      : "Direct LLM chat (server telemetry off)"}
                  </span>
                </label>
                <Button type="submit" size="sm" disabled={!draft.trim() || sending}>
                  {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
                  Send
                </Button>
              </div>
            </form>
          </section>

          {/* Right Live Tools Sidebar */}
          <aside className="hidden min-w-0 border-l border-border pl-6 2xl:block">
            <div className="mb-1 flex items-center gap-2">
              <Wrench className="h-4 w-4 text-cyan" />
              <h2 className="text-sm font-semibold">Live Server Tools</h2>
              <span className="ml-auto text-xs text-muted-foreground">{tools.length}</span>
            </div>
            <p className="mb-4 text-xs text-muted-foreground">Click any tool to inspect or execute live</p>
            <div className="max-h-[690px] overflow-y-auto pr-2">{toolCatalog}</div>
          </aside>
        </div>
      )}

      {/* =================================================================== */}
      {/* TAB 2: CONNECT & MODELS (OLLAMA, AGY, CHATGPT, CLAUDE, DEEPSEEK...) */}
      {/* =================================================================== */}
      {tab === "Connect & Models" && (
        <div className="space-y-8">
          {/* Local AI Runtimes */}
          <section>
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-lg font-semibold">Local AI Runtimes</h2>
                <p className="text-xs text-muted-foreground">
                  Install, uninstall, and manage local AI engines directly on this host ({runtimes?.host_os || "detecting..."}).
                </p>
              </div>
              <Button variant="outline" size="sm" onClick={() => void loadOverview()}>
                <RefreshCw className={loading ? "animate-spin" : ""} />
                Re-detect Runtimes
              </Button>
            </div>

            <div className="grid gap-5 xl:grid-cols-2">
              {/* OLLAMA CARD */}
              <article className="flex flex-col rounded-xl border border-border bg-card p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="grid h-11 w-11 place-items-center rounded-xl border border-cyan/30 bg-cyan/10 text-cyan">
                      <Cpu className="h-5 w-5" />
                    </div>
                    <div>
                      <h3 className="text-base font-semibold">Ollama Local LLM Engine</h3>
                      <p className="text-xs text-muted-foreground">
                        {runtimes?.ollama.version || "Checking..."} · {runtimes?.ollama.base_url || "http://127.0.0.1:11434"}
                      </p>
                    </div>
                  </div>
                  <Pill tone={runtimes?.ollama.running ? "success" : runtimes?.ollama.installed ? "warning" : "muted"}>
                    {runtimes?.ollama.running ? "Running" : runtimes?.ollama.installed ? "Stopped" : "Not Installed"}
                  </Pill>
                </div>

                {runtimes?.ollama.binary && (
                  <p className="mt-3 truncate font-mono text-[11px] text-muted-foreground">Binary: {runtimes.ollama.binary}</p>
                )}

                <div className="mt-4 flex flex-wrap gap-2">
                  {!runtimes?.ollama.installed ? (
                    <Button
                      size="sm"
                      disabled={runtimeBusy !== null}
                      onClick={() => void handleInstallRuntime("ollama")}
                    >
                      {runtimeBusy === "install-ollama" ? <Loader2 className="animate-spin" /> : <Download />}
                      Install Ollama
                    </Button>
                  ) : (
                    <>
                      {runtimes.ollama.running ? (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={runtimeBusy !== null}
                          onClick={() => void handleOllamaService("stop")}
                        >
                          {runtimeBusy === "ollama-stop" ? <Loader2 className="animate-spin" /> : <Square />}
                          Stop Daemon
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          disabled={runtimeBusy !== null}
                          onClick={() => void handleOllamaService("start")}
                        >
                          {runtimeBusy === "ollama-start" ? <Loader2 className="animate-spin" /> : <Play />}
                          Start Daemon
                        </Button>
                      )}
                      {ollamaProvider && runtimes.ollama.running && (
                        <Button size="sm" variant="secondary" onClick={() => handleUseProviderInChat(ollamaProvider)}>
                          <MessageSquare />
                          Use in Chat
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={runtimeBusy !== null}
                        onClick={() => setConfirmUninstall("ollama")}
                      >
                        {runtimeBusy === "uninstall-ollama" ? <Loader2 className="animate-spin" /> : <Trash2 />}
                        Uninstall
                      </Button>
                    </>
                  )}
                </div>

                {/* Ollama Model Pull & Installed Models */}
                <div className="mt-5 border-t border-border pt-4">
                  <div className="mb-2 flex items-center justify-between">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Pulled Local Models ({runtimes?.ollama.models.length ?? 0})
                    </h4>
                  </div>

                  {runtimes?.ollama.installed && (
                    <>
                      <form
                        className="mb-3 flex gap-2"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void handlePullOllamaModel();
                        }}
                      >
                        <input
                          className={`${inputCls} h-9 text-xs`}
                          placeholder="Model tag (e.g. llama3.2, qwen2.5-coder:7b, deepseek-r1:8b)"
                          value={pullModelName}
                          onChange={(e) => setPullModelName(e.target.value)}
                        />
                        <Button type="submit" size="sm" disabled={!pullModelName.trim() || pullingModel}>
                          {pullingModel ? <Loader2 className="animate-spin" /> : <Download />}
                          Pull
                        </Button>
                      </form>

                      <div className="mb-3 flex flex-wrap gap-1.5">
                        {(runtimes.ollama.popular_models || []).map((pm) => (
                          <button
                            key={pm.name}
                            type="button"
                            title={`${pm.desc} (${pm.size})`}
                            disabled={pullingModel}
                            onClick={() => void handlePullOllamaModel(pm.name)}
                            className="rounded-md border border-border bg-secondary/50 px-2 py-1 font-mono text-[11px] text-muted-foreground transition hover:border-cyan/40 hover:text-foreground"
                          >
                            + {pm.name} ({pm.size})
                          </button>
                        ))}
                      </div>
                    </>
                  )}

                  {runtimes?.ollama.models && runtimes.ollama.models.length > 0 ? (
                    <div className="max-h-52 space-y-2 overflow-y-auto pr-1">
                      {runtimes.ollama.models.map((m) => (
                        <div
                          key={m.name}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-secondary/30 px-3 py-2 text-xs"
                        >
                          <div className="min-w-0">
                            <p className="truncate font-mono font-semibold text-foreground">{m.name}</p>
                            <p className="text-[11px] text-muted-foreground">
                              {m.size_gb} GB
                              {m.parameter_size ? ` · ${m.parameter_size}` : ""}
                              {m.quantization ? ` · ${m.quantization}` : ""}
                            </p>
                          </div>
                          <div className="flex items-center gap-1.5">
                            {ollamaProvider && (
                              <Button
                                size="sm"
                                variant="outline"
                                className="h-7 px-2 text-xs"
                                onClick={() => handleUseProviderInChat(ollamaProvider, m.name)}
                              >
                                Chat
                              </Button>
                            )}
                            <Button
                              size="icon"
                              variant="ghost"
                              className="h-7 w-7 text-muted-foreground hover:text-destructive"
                              disabled={deletingOllamaModel === m.name}
                              onClick={() => void handleDeleteOllamaModel(m.name)}
                              aria-label={`Remove ${m.name}`}
                            >
                              {deletingOllamaModel === m.name ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Trash2 className="h-3.5 w-3.5" />
                              )}
                            </Button>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground">
                      {runtimes?.ollama.installed
                        ? "No local Ollama models pulled yet. Click any quick-pull tag above or enter a model name."
                        : `Install command: ${runtimes?.ollama.install_hint || "brew install ollama"}`}
                    </p>
                  )}
                </div>
              </article>

              {/* AGY CLI CARD */}
              <article className="flex flex-col rounded-xl border border-border bg-card p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="grid h-11 w-11 place-items-center rounded-xl border border-primary/30 bg-primary/10 text-cyan">
                      <Terminal className="h-5 w-5" />
                    </div>
                    <div>
                      <h3 className="text-base font-semibold">Antigravity CLI (agy)</h3>
                      <p className="text-xs text-muted-foreground">
                        Google Antigravity agentic CLI · {runtimes?.agy.version || "Checking..."}
                      </p>
                    </div>
                  </div>
                  <Pill tone={runtimes?.agy.installed ? "success" : "muted"}>
                    {runtimes?.agy.installed ? "Installed" : "Not Installed"}
                  </Pill>
                </div>

                {runtimes?.agy.binary && (
                  <p className="mt-3 truncate font-mono text-[11px] text-muted-foreground">Binary: {runtimes.agy.binary}</p>
                )}
                {runtimes?.agy.note && (
                  <p className="mt-2 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
                    {runtimes.agy.note}
                  </p>
                )}

                <div className="mt-4 flex flex-wrap gap-2">
                  {!runtimes?.agy.installed ? (
                    <Button
                      size="sm"
                      disabled={runtimeBusy !== null}
                      onClick={() => void handleInstallRuntime("agy")}
                    >
                      {runtimeBusy === "install-agy" ? <Loader2 className="animate-spin" /> : <Download />}
                      Install AGY
                    </Button>
                  ) : (
                    <>
                      {agyProvider && (
                        <Button size="sm" onClick={() => handleUseProviderInChat(agyProvider)}>
                          <MessageSquare />
                          Use AGY in Chat
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={runtimeBusy !== null}
                        onClick={() => void handleUpdateAgy()}
                      >
                        {runtimeBusy === "update-agy" ? <Loader2 className="animate-spin" /> : <RefreshCw />}
                        Update AGY
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={runtimeBusy !== null}
                        onClick={() => setConfirmUninstall("agy")}
                      >
                        {runtimeBusy === "uninstall-agy" ? <Loader2 className="animate-spin" /> : <Trash2 />}
                        Uninstall
                      </Button>
                    </>
                  )}
                </div>

                <div className="mt-5 border-t border-border pt-4">
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Available AGY Models & Profiles
                  </h4>
                  <div className="flex flex-wrap gap-2">
                    {(runtimes?.agy.models || ["auto", "gemini-2.5-pro", "gemini-2.5-flash", "claude-sonnet-4"]).map(
                      (m) => (
                        <button
                          key={m}
                          type="button"
                          disabled={!agyProvider || !runtimes?.agy.installed}
                          onClick={() => agyProvider && handleUseProviderInChat(agyProvider, m)}
                          className="rounded-lg border border-border bg-secondary/40 px-2.5 py-1.5 font-mono text-xs text-foreground transition hover:border-cyan/40 disabled:opacity-50"
                        >
                          {m}
                        </button>
                      ),
                    )}
                  </div>
                  <p className="mt-3 text-xs text-muted-foreground">
                    {runtimes?.agy.installed
                      ? "CrossPanel invokes `agy --output-format text --print=...` using your local Antigravity CLI session."
                      : `Install script: ${runtimes?.agy.install_hint || "curl -fsSL https://antigravity.google/cli/install.sh | bash"}`}
                  </p>
                </div>
              </article>
            </div>

            {/* Runtime Action Output Log */}
            {runtimeOutput && (
              <div className="mt-4 rounded-xl border border-border bg-secondary/40 p-4">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-semibold text-cyan">{runtimeOutput.title} — Output</span>
                  <Button size="sm" variant="ghost" onClick={() => setRuntimeOutput(null)}>
                    Close
                  </Button>
                </div>
                {runtimeOutput.command && (
                  <p className="mb-2 font-mono text-[11px] text-muted-foreground">$ {runtimeOutput.command}</p>
                )}
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-background/80 p-3 font-mono text-xs">
                  {runtimeOutput.output}
                </pre>
              </div>
            )}
          </section>

          {/* Quick Connect Cloud & Custom AI APIs */}
          <section>
            <div className="mb-4">
              <h2 className="font-display text-lg font-semibold">Connect Cloud & Custom AI APIs</h2>
              <p className="text-xs text-muted-foreground">
                One-click templates for OpenAI (ChatGPT), Anthropic (Claude), DeepSeek, Google Gemini, Groq, OpenRouter, xAI, Mistral, or any OpenAI-compatible server.
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {presets
                .filter((p) => p.category !== "local")
                .map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => openAddProviderModal(preset)}
                    className="group flex flex-col items-start rounded-xl border border-border bg-card p-4 text-left transition hover:border-cyan/50 hover:bg-card/80"
                  >
                    <div className="mb-2 flex w-full items-center justify-between">
                      <span className="inline-flex items-center gap-2 font-semibold text-sm text-foreground">
                        <Cloud className="h-4 w-4 text-cyan" />
                        {preset.name}
                      </span>
                      <Plus className="h-4 w-4 text-muted-foreground transition group-hover:text-cyan" />
                    </div>
                    <p className="line-clamp-2 text-xs leading-5 text-muted-foreground">{preset.description}</p>
                    <span className="mt-3 font-mono text-[10px] text-muted-foreground">{preset.default_model || preset.default_base_url}</span>
                  </button>
                ))}
            </div>
          </section>

          {/* Configured Providers List */}
          <section>
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="font-display text-lg font-semibold">Configured Providers ({providers.length})</h2>
                <p className="text-xs text-muted-foreground">
                  Persisted in CrossPanel database. Test live connectivity to discover models and measure latency.
                </p>
              </div>
              <Button size="sm" variant="outline" onClick={() => openAddProviderModal()}>
                <Plus />
                Add Provider
              </Button>
            </div>

            <div className="space-y-3">
              {providers.map((p) => (
                <article
                  key={p.id}
                  className="flex flex-wrap items-center gap-4 rounded-xl border border-border bg-card p-4"
                >
                  <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg border border-cyan/25 bg-cyan/10 text-cyan">
                    {p.category === "local" ? <Cpu className="h-5 w-5" /> : <KeyRound className="h-5 w-5" />}
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold">{p.name}</h3>
                      <Pill tone={statusTone(p.status)}>{p.status}</Pill>
                      {p.is_default && <Pill tone="primary">Default</Pill>}
                      {p.last_latency_ms !== null && p.last_latency_ms !== undefined && (
                        <span className="font-mono text-[11px] text-muted-foreground">{p.last_latency_ms}ms</span>
                      )}
                    </div>
                    <p className="mt-1 truncate text-xs text-muted-foreground">
                      <span className="font-mono">{p.base_url}</span>
                      {p.default_model ? ` · Model: ${p.default_model}` : ""}
                      {p.has_api_key ? ` · Key: ${p.api_key_masked}` : ""}
                      {` · ${(p.models || []).length} model(s)`}
                    </p>
                    {p.last_error && (
                      <p className="mt-1 truncate text-xs text-destructive">{p.last_error}</p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={testingProviderId === p.id}
                      onClick={() => void handleTestProvider(p.id)}
                    >
                      {testingProviderId === p.id ? <Loader2 className="animate-spin" /> : <CheckCircle2 />}
                      Test
                    </Button>
                    <Button size="sm" variant="secondary" onClick={() => handleUseProviderInChat(p)}>
                      <MessageSquare />
                      Chat
                    </Button>
                    {!p.is_default && (
                      <Button size="sm" variant="ghost" onClick={() => void handleSetDefaultProvider(p)} title="Set as default">
                        <Star className="h-4 w-4" />
                      </Button>
                    )}
                    <Button size="icon" variant="ghost" onClick={() => openEditProviderModal(p)} aria-label={`Edit ${p.name}`}>
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      className="text-muted-foreground hover:text-destructive"
                      onClick={() => void handleDeleteProvider(p)}
                      aria-label={`Delete ${p.name}`}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </article>
              ))}
            </div>
          </section>
        </div>
      )}

      {/* =================================================================== */}
      {/* TAB 3: SKILLS (PERSISTED CRUD + ACTIVE PROMPT INJECTION)            */}
      {/* =================================================================== */}
      {tab === "Skills" && (
        <>
          <PageHeader
            title="Skills"
            desc={`Specialized DevOps instruction modules injected into CrossPanel AI (${skills.filter((s) => s.enabled).length} of ${skills.length} active).`}
            action={
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="outline" size="sm" onClick={() => void handleResetBuiltinSkills()}>
                  <RefreshCw />
                  Restore Built-in
                </Button>
                <Button size="sm" onClick={openNewSkill}>
                  <Plus />
                  New Skill
                </Button>
              </div>
            }
          />

          {/* Search & Category Filter */}
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <input
              className={`${inputCls} max-w-xs`}
              aria-label="Search skills"
              placeholder="Search skills..."
              value={skillQuery}
              onChange={(e) => setSkillQuery(e.target.value)}
            />
            <div className="flex flex-wrap gap-1.5">
              {skillCategories.map((cat) => (
                <Button
                  key={cat}
                  size="sm"
                  variant={skillCategory === cat ? "secondary" : "outline"}
                  className="h-8 px-3 text-xs"
                  onClick={() => setSkillCategory(cat)}
                >
                  {cat}
                </Button>
              ))}
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {filteredSkills.map((s) => (
              <article key={s.id} className="flex flex-col rounded-xl border border-border bg-card p-5">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <BookOpen className="h-5 w-5 text-cyan" />
                    {!s.builtin && <Pill tone="primary">Custom</Pill>}
                  </div>
                  <Pill tone={s.enabled ? "success" : "muted"}>{s.category}</Pill>
                </div>
                <h2 className="break-words text-base font-semibold">{s.name}</h2>
                <p className="my-2 text-xs leading-6 text-muted-foreground">{s.description}</p>
                <p className="mb-3 line-clamp-2 rounded-lg bg-secondary/40 px-2.5 py-2 font-mono text-[11px] text-muted-foreground">
                  {s.instructions}
                </p>
                <div className="mt-auto flex items-center justify-between gap-2 border-t border-border/60 pt-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button variant="secondary" size="sm" onClick={() => void handleRunSkillInChat(s)}>
                      <Sparkles className="h-3.5 w-3.5" />
                      Use
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => openEditSkill(s)}>
                      <Pencil className="h-3.5 w-3.5" />
                      Edit
                    </Button>
                    {!s.builtin && (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-muted-foreground hover:text-destructive"
                        onClick={() => void handleDeleteSkill(s)}
                        aria-label={`Delete ${s.name}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    )}
                  </div>
                  <Switch
                    aria-label={`Enable ${s.name}`}
                    checked={s.enabled}
                    onCheckedChange={(value) => void handleToggleSkill(s, value)}
                  />
                </div>
              </article>
            ))}
          </div>
          {!filteredSkills.length && (
            <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">
              No skills match your search filter.
            </p>
          )}
        </>
      )}

      {/* =================================================================== */}
      {/* TAB 4: REAL QUOTA & TELEMETRY USAGE                                 */}
      {/* =================================================================== */}
      {tab === "Quota" && (
        <>
          <PageHeader
            title="Quota & Usage"
            desc="Real token consumption, message counts, live tool calls, and latency tracked from CrossPanel AI sessions."
            action={
              <Button variant="outline" size="sm" onClick={() => void handleResetUsage()}>
                <Trash2 />
                Reset Counters
              </Button>
            }
          />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {[
              {
                label: "Messages Today",
                used: usage.current.today_messages,
                max: usage.limits.daily_messages,
                sub: `${usage.current.total_messages.toLocaleString()} all-time`,
              },
              {
                label: "Monthly Tokens",
                used: usage.current.month_tokens,
                max: usage.limits.monthly_tokens,
                sub: `${usage.current.total_prompt_tokens.toLocaleString()} in · ${usage.current.total_completion_tokens.toLocaleString()} out`,
              },
              {
                label: "Tool Calls Today",
                used: usage.current.today_tool_calls,
                max: usage.limits.daily_tool_calls,
                sub: `${usage.current.total_tool_calls.toLocaleString()} all-time`,
              },
            ].map((q) => (
              <article key={q.label} className="rounded-xl border border-border bg-card p-5">
                <h2 className="text-sm text-muted-foreground">{q.label}</h2>
                <p className="my-3 font-mono text-xl text-cyan">
                  {q.used.toLocaleString()}{" "}
                  <span className="text-xs text-muted-foreground">/ {q.max.toLocaleString()}</span>
                </p>
                <progress
                  className="h-2 w-full [&::-moz-progress-bar]:bg-cyan [&::-webkit-progress-bar]:bg-secondary [&::-webkit-progress-value]:bg-cyan"
                  value={Math.min(q.used, q.max)}
                  max={Math.max(1, q.max)}
                  aria-label={q.label}
                />
                <p className="mt-3 text-xs text-muted-foreground">{q.sub}</p>
              </article>
            ))}

            <article className="rounded-xl border border-border bg-card p-5">
              <h2 className="text-sm text-muted-foreground">Avg Latency & Health</h2>
              <p className="my-3 font-mono text-xl text-cyan">
                {usage.current.avg_latency_ms}ms
              </p>
              <Pill tone={usage.current.success_rate >= 95 ? "success" : "warning"}>
                {usage.current.success_rate}% success rate
              </Pill>
              <p className="mt-3 text-xs text-muted-foreground">Measured across live requests</p>
            </article>
          </div>

          {usage.by_provider.length > 0 && (
            <>
              <h2 className="mb-3 mt-7 text-base font-semibold">Usage by AI Provider</h2>
              <Table
                head={["Provider", "Messages", "Tokens", "Tool Calls", "Errors"]}
                rows={usage.by_provider.map((p) => [
                  p.provider,
                  p.messages.toLocaleString(),
                  p.tokens.toLocaleString(),
                  p.tool_calls.toLocaleString(),
                  <Pill key={p.provider} tone={p.errors > 0 ? "danger" : "success"}>
                    {p.errors}
                  </Pill>,
                ])}
              />
            </>
          )}

          <h2 className="mb-3 mt-7 text-base font-semibold">Daily Usage History</h2>
          {usage.history.length > 0 ? (
            <Table
              head={["Date", "Messages", "Prompt Tokens", "Completion Tokens", "Total Tokens", "Tool Calls"]}
              rows={usage.history.map((h) => [
                h.date,
                h.messages.toLocaleString(),
                h.prompt_tokens.toLocaleString(),
                h.completion_tokens.toLocaleString(),
                h.tokens.toLocaleString(),
                h.tool_calls.toLocaleString(),
              ])}
            />
          ) : (
            <p className="rounded-xl border border-border bg-card p-6 text-center text-sm text-muted-foreground">
              No AI usage recorded yet. Send a message in Chat or run a live server tool to start collecting real metrics.
            </p>
          )}
        </>
      )}

      {/* =================================================================== */}
      {/* TAB 5: REAL CHATOPS (TELEGRAM, DISCORD, SLACK, TEAMS, LARK, WEBHOOK) */}
      {/* =================================================================== */}
      {tab === "ChatOps" && (
        <div className="space-y-6">
          <PageHeader
            title="ChatOps Integrations"
            desc="Connect Telegram, Discord, Slack, Microsoft Teams, Lark/Feishu, or custom webhooks for live alerts & server health reports."
            action={
              <Button variant="outline" size="sm" onClick={() => void loadOverview()}>
                <RefreshCw className={loading ? "animate-spin" : ""} />
                Refresh
              </Button>
            }
          />
          <div className="flex flex-wrap items-center justify-between gap-2 border-y border-border py-3 text-xs text-muted-foreground">
            <span className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-success" />
              Credentials stored securely in CrossPanel DB and masked on read · Supports Telegram Bot Auto-Detect & Live Delivery Testing
            </span>
            <span className="font-mono text-foreground">
              {chatops.filter((c) => isChannelConfigured(c) && c.enabled).length} / {chatops.length} enabled
            </span>
          </div>

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {chatops.map((ch) => {
              const configured = isChannelConfigured(ch);
              return (
                <article key={ch.id} className="flex flex-col rounded-xl border border-border bg-card p-5">
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Plug className="h-5 w-5 text-cyan" />
                      <Pill tone={statusTone(ch.last_status)}>
                        {ch.last_status === "not_configured" ? "Not configured" : ch.last_status}
                      </Pill>
                    </div>
                    <Switch
                      aria-label={`Toggle ${ch.name}`}
                      checked={configured && ch.enabled}
                      onCheckedChange={(v) => void handleToggleChannelEnabled(ch, v)}
                    />
                  </div>
                  <h2 className="text-base font-semibold">{ch.name}</h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {ch.display_name || ch.description || (configured ? "Configured" : "Add credentials to connect")}
                  </p>
                  {configured && (
                    <p className="mt-2 truncate font-mono text-[11px] text-muted-foreground">
                      {ch.id === "telegram"
                        ? `Chat ID: ${ch.chat_id} · Token: ${ch.bot_token_masked}`
                        : `Webhook: ${ch.webhook_url_masked || "saved"}`}
                    </p>
                  )}
                  {ch.last_message && (
                    <p
                      className={`mt-2 line-clamp-2 text-[11px] ${
                        ch.last_status === "error" ? "text-destructive" : "text-muted-foreground"
                      }`}
                    >
                      {ch.last_message}
                    </p>
                  )}
                  <div className="mt-auto flex flex-wrap gap-2 border-t border-border/60 pt-4">
                    <Button variant="outline" size="sm" onClick={() => openChannelConfig(ch)}>
                      <Settings2 className="h-3.5 w-3.5" />
                      Configure
                    </Button>
                    {configured && (
                      <>
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={channelBusy !== null}
                          onClick={() => void handleTestChannel(ch)}
                        >
                          {channelBusy === `test-${ch.id}` ? <Loader2 className="animate-spin" /> : <Check />}
                          Test
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={channelBusy !== null}
                          onClick={() => void handleSendChannelSummary(ch)}
                        >
                          {channelBusy === `summary-${ch.id}` ? <Loader2 className="animate-spin" /> : <Send />}
                          Report
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          className="ml-auto h-8 w-8 text-muted-foreground hover:text-destructive"
                          disabled={channelBusy !== null}
                          onClick={() => void handleDisconnectChannel(ch)}
                          title={`Clear ${ch.name} credentials`}
                          aria-label={`Disconnect ${ch.name}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </>
                    )}
                  </div>
                </article>
              );
            })}
          </div>

          {/* Broadcast / Send Custom Notification Panel */}
          <section className="rounded-xl border border-border bg-card p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold">Send Alert or Broadcast Message</h2>
                <p className="text-xs text-muted-foreground">
                  Dispatch an immediate operational message to one channel or all enabled ChatOps channels.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {[
                  { label: "Deploy Notice", text: "[CrossPanel] Production deployment completed successfully. All services healthy." },
                  { label: "Maintenance", text: "[CrossPanel] Scheduled maintenance starting in 10 minutes. Brief restart expected." },
                  { label: "Security Alert", text: "[CrossPanel Security] Review firewall & WAF logs — anomalous traffic spike detected." },
                ].map((tpl) => (
                  <Button
                    key={tpl.label}
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 px-2.5 text-[11px]"
                    onClick={() => setBroadcastMsg(tpl.text)}
                  >
                    {tpl.label}
                  </Button>
                ))}
              </div>
            </div>
            <form className="grid gap-3 md:grid-cols-[220px_minmax(0,1fr)_auto]" onSubmit={(e) => void handleBroadcastMessage(e)}>
              <select
                aria-label="ChatOps target channel"
                className={inputCls}
                value={broadcastTarget}
                onChange={(e) => setBroadcastTarget(e.target.value)}
              >
                <option value="all">All enabled channels</option>
                {chatops
                  .filter((c) => isChannelConfigured(c))
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.display_name || "Configured"})
                    </option>
                  ))}
              </select>
              <input
                className={inputCls}
                placeholder="Type an operational alert or status message to deliver now..."
                value={broadcastMsg}
                onChange={(e) => setBroadcastMsg(e.target.value)}
              />
              <Button type="submit" disabled={!broadcastMsg.trim() || broadcasting}>
                {broadcasting ? <Loader2 className="animate-spin" /> : <Send />}
                Send Now
              </Button>
            </form>
          </section>

          {/* Delivery History Log */}
          <section>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-base font-semibold">Recent Delivery History ({chatopsHistory.length})</h2>
              {chatopsHistory.length > 0 && (
                <Button variant="ghost" size="sm" onClick={() => void handleClearChatOpsHistory()}>
                  <Trash2 className="h-3.5 w-3.5" />
                  Clear Log
                </Button>
              )}
            </div>
            {chatopsHistory.length > 0 ? (
              <Table
                head={["Time (UTC)", "Channel", "Status", "Latency", "Message", "Result"]}
                rows={chatopsHistory.map((h) => [
                  <span key={h.id} className="font-mono text-xs text-muted-foreground">
                    {h.timestamp.replace("T", " ").slice(0, 19)}
                  </span>,
                  h.channel_name,
                  <Pill key={`${h.id}-st`} tone={h.status === "sent" ? "success" : "danger"}>
                    {h.status}
                  </Pill>,
                  <span key={`${h.id}-ms`} className="font-mono text-xs">
                    {h.latency_ms}ms
                  </span>,
                  <span key={`${h.id}-msg`} className="block max-w-xs truncate text-xs">
                    {h.message_preview}
                  </span>,
                  <span key={`${h.id}-det`} className="block max-w-xs truncate text-xs text-muted-foreground">
                    {h.detail}
                  </span>,
                ])}
              />
            ) : (
              <p className="rounded-xl border border-border bg-card p-6 text-center text-sm text-muted-foreground">
                No ChatOps deliveries yet. Configure a channel above and click Test or Report to verify delivery.
              </p>
            )}
          </section>
        </div>
      )}

      {/* =================================================================== */}
      {/* TAB 6: PERSISTED AI SETTINGS & TOOL PERMISSIONS                     */}
      {/* =================================================================== */}
      {tab === "Settings" && (
        <>
          <PageHeader title="AI Settings" desc="Persisted CrossPanel AI behavior, safety guardrails, quota limits, and live tool access." />
          <div className="grid gap-7 xl:grid-cols-2">
            <form className="space-y-5" onSubmit={(e) => void handleSaveSettings(e)}>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block space-y-2 text-sm">
                  <span>Default Provider</span>
                  <select
                    className={inputCls}
                    value={settings.default_provider_id ?? ""}
                    onChange={(e) =>
                      setSettings((s) => ({ ...s, default_provider_id: e.target.value ? Number(e.target.value) : null }))
                    }
                  >
                    <option value="">Auto-select active provider</option>
                    {providers.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block space-y-2 text-sm">
                  <span>Response Language</span>
                  <select
                    className={inputCls}
                    value={settings.language}
                    onChange={(e) => setSettings((s) => ({ ...s, language: e.target.value }))}
                  >
                    {["English", "Khmer", "Auto", "Chinese", "Japanese", "Vietnamese", "French", "Spanish"].map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block space-y-2 text-sm">
                  <span>Temperature · {settings.temperature}</span>
                  <input
                    type="range"
                    className="w-full accent-primary"
                    min="0"
                    max="1"
                    step="0.1"
                    value={settings.temperature}
                    onChange={(e) => setSettings((s) => ({ ...s, temperature: Number(e.target.value) }))}
                  />
                </label>

                <label className="block space-y-2 text-sm">
                  <span>Max Output Tokens</span>
                  <input
                    type="number"
                    min={256}
                    max={16384}
                    step={256}
                    className={inputCls}
                    value={settings.max_tokens}
                    onChange={(e) => setSettings((s) => ({ ...s, max_tokens: Number(e.target.value) || 2048 }))}
                  />
                </label>
              </div>

              <label className="block space-y-2 text-sm">
                <span>System Instructions</span>
                <textarea
                  className="min-h-32 w-full rounded-lg border border-input bg-secondary/60 p-3 text-sm outline-none focus:ring-2 focus:ring-ring"
                  value={settings.system_prompt}
                  onChange={(e) => setSettings((s) => ({ ...s, system_prompt: e.target.value }))}
                />
              </label>

              <div className="grid gap-4 sm:grid-cols-3">
                <label className="block space-y-1.5 text-xs text-muted-foreground">
                  <span>Daily Message Quota</span>
                  <input
                    type="number"
                    min={10}
                    className={inputCls}
                    value={settings.quota_daily_messages}
                    onChange={(e) =>
                      setSettings((s) => ({ ...s, quota_daily_messages: Number(e.target.value) || 1000 }))
                    }
                  />
                </label>
                <label className="block space-y-1.5 text-xs text-muted-foreground">
                  <span>Monthly Token Quota</span>
                  <input
                    type="number"
                    min={10000}
                    step={50000}
                    className={inputCls}
                    value={settings.quota_monthly_tokens}
                    onChange={(e) =>
                      setSettings((s) => ({ ...s, quota_monthly_tokens: Number(e.target.value) || 2000000 }))
                    }
                  />
                </label>
                <label className="block space-y-1.5 text-xs text-muted-foreground">
                  <span>Daily Tool Call Quota</span>
                  <input
                    type="number"
                    min={10}
                    className={inputCls}
                    value={settings.quota_daily_tool_calls}
                    onChange={(e) =>
                      setSettings((s) => ({ ...s, quota_daily_tool_calls: Number(e.target.value) || 5000 }))
                    }
                  />
                </label>
              </div>

              <div className="space-y-3 border-y border-border py-4 text-xs">
                <label className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-foreground">
                    <ShieldCheck className="h-4 w-4 text-success" />
                    Auto-attach live read-only server telemetry in chat
                  </span>
                  <Switch
                    checked={settings.auto_context}
                    onCheckedChange={(v) => setSettings((s) => ({ ...s, auto_context: v }))}
                  />
                </label>
                <label className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-foreground">
                    <ShieldAlert className="h-4 w-4 text-warning" />
                    Require explicit confirmation for write-class server tools
                  </span>
                  <Switch
                    checked={settings.require_write_confirmation}
                    onCheckedChange={(v) => setSettings((s) => ({ ...s, require_write_confirmation: v }))}
                  />
                </label>
              </div>

              <Button type="submit" disabled={savingSettings}>
                {savingSettings ? <Loader2 className="animate-spin" /> : <Settings2 />}
                Save AI Settings
              </Button>
            </form>

            <section className="min-w-0">
              <h2 className="mb-4 text-base font-semibold">Live Server Tools ({settings.enabled_tools.length} enabled)</h2>
              <div className="max-h-[650px] overflow-y-auto pr-1">{toolCatalog}</div>
            </section>
          </div>
        </>
      )}

      {/* =================================================================== */}
      {/* DIALOGS & MODALS                                                    */}
      {/* =================================================================== */}

      {/* Add / Edit AI Provider Modal */}
      <Dialog open={providerModalOpen} onOpenChange={setProviderModalOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{editingProvider ? `Edit ${editingProvider.name}` : "Connect AI Provider"}</DialogTitle>
            <DialogDescription>
              Connect OpenAI (ChatGPT), Anthropic (Claude), DeepSeek, Google Gemini, Groq, OpenRouter, Ollama, AGY, or any OpenAI-compatible API.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={(e) => void handleSaveProvider(e)}>
            <label className="block space-y-1.5 text-sm">
              <span>Provider Type</span>
              <select
                className={inputCls}
                value={providerForm.provider_type}
                onChange={(e) => {
                  const nextType = e.target.value;
                  const preset = presets.find((p) => p.id === nextType);
                  setProviderForm((f) => ({
                    ...f,
                    provider_type: nextType,
                    name: editingProvider ? f.name : preset?.name || f.name,
                    base_url: preset?.default_base_url ?? f.base_url,
                    default_model: preset?.default_model ?? f.default_model,
                  }));
                }}
              >
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1.5 text-sm">
              <span>Display Name</span>
              <input
                required
                className={inputCls}
                value={providerForm.name}
                onChange={(e) => setProviderForm((f) => ({ ...f, name: e.target.value }))}
                placeholder="e.g. Production OpenAI"
              />
            </label>

            {providerForm.provider_type !== "agy" && (
              <label className="block space-y-1.5 text-sm">
                <span>API Base URL</span>
                <input
                  required
                  className={`${inputCls} font-mono text-xs`}
                  value={providerForm.base_url}
                  onChange={(e) => setProviderForm((f) => ({ ...f, base_url: e.target.value }))}
                  placeholder="https://api.openai.com/v1"
                />
              </label>
            )}

            {providerForm.provider_type !== "agy" && (
              <label className="block space-y-1.5 text-sm">
                <span>
                  API Key{" "}
                  {editingProvider?.has_api_key && (
                    <span className="text-xs text-muted-foreground">
                      (saved: {editingProvider.api_key_masked} — leave blank to keep)
                    </span>
                  )}
                </span>
                <input
                  type="password"
                  className={`${inputCls} font-mono text-xs`}
                  required={!editingProvider && Boolean(selectedPreset?.requires_api_key)}
                  value={providerForm.api_key}
                  onChange={(e) => setProviderForm((f) => ({ ...f, api_key: e.target.value }))}
                  placeholder={selectedPreset?.api_key_placeholder || "sk-..."}
                />
              </label>
            )}

            <label className="block space-y-1.5 text-sm">
              <span>Default Model ID</span>
              <input
                className={`${inputCls} font-mono text-xs`}
                value={providerForm.default_model}
                onChange={(e) => setProviderForm((f) => ({ ...f, default_model: e.target.value }))}
                placeholder="gpt-4o-mini / claude-sonnet-4-20250514 / deepseek-chat"
              />
              {selectedPreset && selectedPreset.suggested_models.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {selectedPreset.suggested_models.map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setProviderForm((f) => ({ ...f, default_model: m }))}
                      className="rounded border border-border bg-secondary/50 px-2 py-0.5 font-mono text-[11px] text-muted-foreground hover:border-cyan/50 hover:text-foreground"
                    >
                      {m}
                    </button>
                  ))}
                </div>
              )}
            </label>

            <div className="space-y-2.5 border-y border-border py-3 text-xs">
              <label className="flex items-center justify-between">
                <span>Set as default provider for Chat</span>
                <Switch
                  checked={providerForm.is_default}
                  onCheckedChange={(v) => setProviderForm((f) => ({ ...f, is_default: v }))}
                />
              </label>
              <label className="flex items-center justify-between">
                <span>Test live connection & discover models on save</span>
                <Switch
                  checked={providerForm.test_on_save}
                  onCheckedChange={(v) => setProviderForm((f) => ({ ...f, test_on_save: v }))}
                />
              </label>
            </div>

            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setProviderModalOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={savingProvider}>
                {savingProvider ? <Loader2 className="animate-spin" /> : <Check />}
                {editingProvider ? "Update Provider" : "Connect Provider"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* Confirm Uninstall Runtime Dialog */}
      <Dialog open={confirmUninstall !== null} onOpenChange={(open) => { if (!open) setConfirmUninstall(null); }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Uninstall {confirmUninstall?.toUpperCase()}?</DialogTitle>
            <DialogDescription>
              This will stop the runtime and remove the {confirmUninstall} binary from this server. You can reinstall it anytime from CrossPanel AI.
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" onClick={() => setConfirmUninstall(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              onClick={() => confirmUninstall && void handleUninstallRuntime(confirmUninstall)}
            >
              <Trash2 />
              Confirm Uninstall
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Mobile Tools Drawer */}
      <Dialog open={toolDrawerOpen} onOpenChange={setToolDrawerOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Live Server Tools</DialogTitle>
            <DialogDescription>Enable tools for AI Chat or click any tool to execute it live.</DialogDescription>
          </DialogHeader>
          {toolCatalog}
        </DialogContent>
      </Dialog>

      {/* Live Tool Runner Dialog */}
      <Dialog open={selectedTool !== null} onOpenChange={(open) => { if (!open) setSelectedTool(null); }}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{selectedTool?.name}</DialogTitle>
            <DialogDescription>{selectedTool?.group} · Live CrossPanel Server Tool</DialogDescription>
          </DialogHeader>
          {selectedTool && (
            <div className="space-y-4">
              <p className="text-sm leading-6">{selectedTool.description}</p>
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={selectedTool.write ? "warning" : "success"}>
                  {selectedTool.write ? "Write · Confirmation required" : "Read-only live tool"}
                </Pill>
                <span className="text-xs text-muted-foreground">{selectedTool.safety}</span>
              </div>
              <label className="block space-y-1.5 text-xs font-semibold">
                <span>Arguments (JSON)</span>
                <textarea
                  className="min-h-20 w-full rounded-lg border border-input bg-secondary/60 p-3 font-mono text-xs outline-none focus:ring-2 focus:ring-ring"
                  value={toolArgsJson}
                  onChange={(e) => setToolArgsJson(e.target.value)}
                />
              </label>

              {selectedTool.write && (
                <label className="flex items-center gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs text-warning">
                  <Switch checked={toolConfirmWrite} onCheckedChange={setToolConfirmWrite} />
                  <span>I confirm executing this write-class server operation on the live host.</span>
                </label>
              )}

              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={() => setSelectedTool(null)}>
                  Close
                </Button>
                <Button
                  disabled={toolRunning || (selectedTool.write && !toolConfirmWrite)}
                  onClick={() => void handleExecuteSelectedTool()}
                >
                  {toolRunning ? <Loader2 className="animate-spin" /> : <Play />}
                  Execute Live Tool
                </Button>
              </div>

              {toolRunOutput && (
                <div>
                  <h4 className="mb-1.5 text-xs font-semibold text-cyan">Live Server Response</h4>
                  <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-background/80 p-3 font-mono text-xs leading-5">
                    {toolRunOutput}
                  </pre>
                </div>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* Skill Create / Edit Modal */}
      <Dialog open={skillModalOpen} onOpenChange={setSkillModalOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{editingSkill ? `Edit Skill: ${editingSkill.name}` : "Create AI Skill"}</DialogTitle>
            <DialogDescription>
              Enabled skills are automatically injected into the AI system prompt for specialized workflows.
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={(e) => void handleSaveSkill(e)}>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>Skill Name</span>
                <input
                  required
                  className={inputCls}
                  value={skillForm.name}
                  onChange={(e) => setSkillForm((f) => ({ ...f, name: e.target.value }))}
                  placeholder="Nginx Performance Auditor"
                />
              </label>
              <label className="block space-y-1.5 text-sm">
                <span>Category</span>
                <input
                  required
                  className={inputCls}
                  value={skillForm.category}
                  onChange={(e) => setSkillForm((f) => ({ ...f, category: e.target.value }))}
                  placeholder="Diagnostics / Security / DevOps"
                />
              </label>
            </div>
            <label className="block space-y-1.5 text-sm">
              <span>Description</span>
              <input
                required
                className={inputCls}
                value={skillForm.description}
                onChange={(e) => setSkillForm((f) => ({ ...f, description: e.target.value }))}
                placeholder="Short summary of when this skill applies"
              />
            </label>
            <label className="block space-y-1.5 text-sm">
              <span>System Prompt Instructions</span>
              <textarea
                required
                className="min-h-28 w-full rounded-lg border border-input bg-secondary/60 p-3 text-sm outline-none focus:ring-2 focus:ring-ring"
                value={skillForm.instructions}
                onChange={(e) => setSkillForm((f) => ({ ...f, instructions: e.target.value }))}
                placeholder="Detailed rules and workflow steps for the AI..."
              />
            </label>
            <label className="block space-y-1.5 text-sm">
              <span>Quick Starter Prompt (optional)</span>
              <input
                className={inputCls}
                value={skillForm.starter_prompt}
                onChange={(e) => setSkillForm((f) => ({ ...f, starter_prompt: e.target.value }))}
                placeholder="Default prompt prefilled when clicking Use on this skill"
              />
            </label>
            <label className="flex items-center justify-between text-xs">
              <span>Enable immediately</span>
              <Switch checked={skillForm.enabled} onCheckedChange={(v) => setSkillForm((f) => ({ ...f, enabled: v }))} />
            </label>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setSkillModalOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={savingSkill}>
                {savingSkill ? <Loader2 className="animate-spin" /> : <Check />}
                Save Skill
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* ChatOps Channel Config Modal */}
      <Dialog open={editingChannel !== null} onOpenChange={(open) => { if (!open) setEditingChannel(null); }}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{editingChannel?.name} ChatOps</DialogTitle>
            <DialogDescription>
              Configure real credentials to send test alerts, broadcasts, and live server reports to {editingChannel?.name}.
            </DialogDescription>
          </DialogHeader>
          {editingChannel && (
            <form className="space-y-4" onSubmit={(e) => void handleSaveChannel(e)}>
              <label className="block space-y-1.5 text-sm">
                <span>Channel Display Name</span>
                <input
                  required
                  className={inputCls}
                  value={channelForm.display_name}
                  onChange={(e) => setChannelForm((f) => ({ ...f, display_name: e.target.value }))}
                  placeholder="Operations Team"
                />
              </label>

              {editingChannel.id === "telegram" ? (
                <>
                  <label className="block space-y-1.5 text-sm">
                    <span>
                      Telegram Bot Token{" "}
                      {editingChannel.has_bot_token && (
                        <span className="text-xs text-muted-foreground">(saved: {editingChannel.bot_token_masked} — leave blank to keep)</span>
                      )}
                    </span>
                    <div className="flex gap-2">
                      <input
                        type="password"
                        className={`${inputCls} font-mono text-xs`}
                        required={!editingChannel.has_bot_token}
                        value={channelForm.bot_token}
                        onChange={(e) => setChannelForm((f) => ({ ...f, bot_token: e.target.value }))}
                        placeholder="123456:ABC-DEF..."
                      />
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        className="shrink-0"
                        disabled={tgVerifying || (!channelForm.bot_token.trim() && !editingChannel.has_bot_token)}
                        onClick={() => void handleVerifyTelegramBot()}
                      >
                        {tgVerifying ? <Loader2 className="animate-spin" /> : <CheckCircle2 />}
                        Verify & Detect
                      </Button>
                    </div>
                  </label>

                  {tgVerifyNote && (
                    <div className="rounded-lg border border-border bg-secondary/40 p-3 text-xs">
                      <p className="text-foreground">{tgVerifyNote}</p>
                      {tgDetectedChats.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {tgDetectedChats.map((c) => (
                            <button
                              key={c.chat_id}
                              type="button"
                              onClick={() => setChannelForm((f) => ({ ...f, chat_id: c.chat_id }))}
                              className="rounded-md border border-cyan/40 bg-cyan/10 px-2 py-1 font-mono text-[11px] text-cyan hover:bg-cyan/20"
                            >
                              {c.label} ({c.chat_id})
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  <label className="block space-y-1.5 text-sm">
                    <span>Telegram Chat ID</span>
                    <input
                      required
                      className={`${inputCls} font-mono text-xs`}
                      value={channelForm.chat_id}
                      onChange={(e) => setChannelForm((f) => ({ ...f, chat_id: e.target.value }))}
                      placeholder="-1001234567890 or personal chat ID"
                    />
                  </label>
                </>
              ) : (
                <label className="block space-y-1.5 text-sm">
                  <span>
                    Webhook URL{" "}
                    {editingChannel.has_webhook_url && (
                      <span className="text-xs text-muted-foreground">(saved — edit or keep current URL)</span>
                    )}
                  </span>
                  <input
                    required={!editingChannel.has_webhook_url}
                    type="url"
                    className={`${inputCls} font-mono text-xs`}
                    value={channelForm.webhook_url}
                    onChange={(e) => setChannelForm((f) => ({ ...f, webhook_url: e.target.value }))}
                    placeholder={
                      editingChannel.id === "discord"
                        ? "https://discord.com/api/webhooks/..."
                        : editingChannel.id === "slack"
                          ? "https://hooks.slack.com/services/..."
                          : editingChannel.id === "teams"
                            ? "https://outlook.office.com/webhook/..."
                            : editingChannel.id === "lark"
                              ? "https://open.feishu.cn/open-apis/bot/v2/hook/..."
                              : "https://your-endpoint.example.com/webhook"
                    }
                  />
                </label>
              )}

              {editingChannel.id === "webhook" && (
                <label className="block space-y-1.5 text-sm">
                  <span>
                    Optional Secret Header (`X-CrossPanel-Secret`){" "}
                    {editingChannel.has_secret && (
                      <span className="text-xs text-muted-foreground">(saved — leave blank to keep)</span>
                    )}
                  </span>
                  <input
                    type="password"
                    className={`${inputCls} font-mono text-xs`}
                    value={channelForm.secret}
                    onChange={(e) => setChannelForm((f) => ({ ...f, secret: e.target.value }))}
                    placeholder="Optional signing secret"
                  />
                </label>
              )}

              <div className="space-y-2.5 border-y border-border py-3 text-xs">
                <label className="flex items-center justify-between">
                  <span>Enable channel for notifications & broadcasts</span>
                  <Switch checked={channelForm.enabled} onCheckedChange={(v) => setChannelForm((f) => ({ ...f, enabled: v }))} />
                </label>
                <label className="flex items-center justify-between">
                  <span>Send live verification test message on save</span>
                  <Switch
                    checked={channelForm.test_on_save}
                    onCheckedChange={(v) => setChannelForm((f) => ({ ...f, test_on_save: v }))}
                  />
                </label>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                {isChannelConfigured(editingChannel) ? (
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    disabled={channelBusy !== null}
                    onClick={() => void handleDisconnectChannel(editingChannel)}
                  >
                    <Trash2 />
                    Disconnect
                  </Button>
                ) : (
                  <span />
                )}
                <div className="flex gap-2">
                  <Button type="button" variant="outline" onClick={() => setEditingChannel(null)}>
                    Cancel
                  </Button>
                  <Button type="submit" disabled={channelBusy !== null}>
                    {channelBusy === editingChannel.id ? <Loader2 className="animate-spin" /> : <Check />}
                    Save Channel
                  </Button>
                </div>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
