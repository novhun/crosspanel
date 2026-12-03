export type Provider = "Cloudflare" | "Ngrok";
export type ConnectMode = "auto_cloud" | "manual";
export type ManualMethod = "quick" | "token";
export type ExecutionMode = "native" | "docker";

export type Tunnel = {
  id: number;
  name?: string | undefined;
  domain: string;
  remoteUrl?: string | undefined;
  host: string;
  port: string;
  provider: Provider;
  https: boolean;
  auto: boolean;
  running: boolean;
  status?: string | undefined;
  protocol: "HTTP" | "HTTPS";
  websocket: boolean;
  timeout: string;
  connectMode?: ConnectMode | undefined;
  manualMode?: ManualMethod | undefined;
  cloudConnectionId?: number | null | undefined;
  cloudConnectionName?: string | null | undefined;
  cloudAccountId?: string | undefined;
  cloudZoneId?: string | undefined;
  cloudTunnelId?: string | undefined;
  authToken?: string | undefined;
  hasAuthToken?: boolean | undefined;
  maskedAuthToken?: string | undefined;
  executionMode?: ExecutionMode | undefined;
  lastError?: string | undefined;
};

export type TunnelDraft = Omit<Tunnel, "id" | "running" | "status">;

export const tunnelDefaults: TunnelDraft = {
  name: "",
  domain: "",
  host: "localhost",
  port: "8000",
  provider: "Cloudflare",
  https: true,
  auto: true,
  protocol: "HTTP",
  websocket: true,
  timeout: "30",
  connectMode: "manual",
  manualMode: "quick",
  cloudConnectionId: null,
  cloudAccountId: "",
  cloudZoneId: "",
  cloudTunnelId: "",
  authToken: "",
  hasAuthToken: false,
  maskedAuthToken: "",
  executionMode: "native",
  lastError: "",
};

export const initialTunnels: Tunnel[] = [
  { ...tunnelDefaults, id: 1, domain: "app.crosspanel.dev", connectMode: "auto_cloud", cloudConnectionName: "Cloudflare API v4", running: true },
  { ...tunnelDefaults, id: 2, domain: "api.crosspanel.dev", port: "3000", connectMode: "manual", manualMode: "token", hasAuthToken: true, running: true },
  { ...tunnelDefaults, id: 3, domain: "c3f1-203-0-113.ngrok.app", port: "5173", provider: "Ngrok", connectMode: "manual", manualMode: "quick", auto: false, running: false },
];

export function validateTunnel(form: TunnelDraft, tunnels: Tunnel[], editing?: number) {
  const dom = form.domain.trim();
  const isQuickBlank = (form.connectMode ?? "manual") === "manual" && (form.manualMode ?? "quick") === "quick" && !dom;
  const isAutoCloudBlank = form.connectMode === "auto_cloud" && !dom;

  if (!isQuickBlank && !isAutoCloudBlank) {
    if (!/^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/i.test(dom)) {
      return "Enter a public hostname without a URL, path or spaces.";
    }
    if (tunnels.some((tunnel) => tunnel.domain.toLowerCase() === dom.toLowerCase() && tunnel.id !== editing)) {
      return "This domain already has a tunnel.";
    }
  }

  if (form.connectMode === "manual" && form.manualMode === "token" && !form.authToken?.trim() && !form.hasAuthToken) {
    return "Enter a tunnel connector token or switch Manual method to Quick Public URL.";
  }

  if (!/^(?:localhost|[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?|\[[a-f0-9:]+\])$/i.test(form.host.trim())) {
    return "Enter a hostname or IP address without a URL or path.";
  }
  if (!/^\d+$/.test(form.port) || Number(form.port) < 1 || Number(form.port) > 65535) {
    return "Local port must be between 1 and 65535.";
  }
  if (!/^\d+$/.test(form.timeout) || Number(form.timeout) < 1 || Number(form.timeout) > 600) {
    return "Timeout must be between 1 and 600 seconds.";
  }
  return undefined;
}
