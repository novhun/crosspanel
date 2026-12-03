export type Provider = "Cloudflare" | "Ngrok" | "FRP";
export type ConnectMode = "auto_cloud" | "manual";
export type ManualMethod = "quick" | "token";
export type ExecutionMode = "native" | "docker";
export type FrpProtocol = "http" | "https" | "tcp" | "udp" | "stcp" | "xtcp";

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
  frpAdminId?: number | null | undefined;
  frpAdminName?: string | null | undefined;
  frpServerAddr?: string | undefined;
  frpServerPort?: string | undefined;
  frpProtocol?: FrpProtocol | undefined;
  frpRemotePort?: string | undefined;
  frpSubdomain?: string | undefined;
  frpSecretKey?: string | undefined;
  frpUseEncryption?: boolean | undefined;
  frpUseCompression?: boolean | undefined;
  frpCustomToml?: string | undefined;
  generatedToml?: string | undefined;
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
  frpAdminId: null,
  frpAdminName: null,
  frpServerAddr: "127.0.0.1",
  frpServerPort: "7000",
  frpProtocol: "tcp",
  frpRemotePort: "6000",
  frpSubdomain: "",
  frpSecretKey: "",
  frpUseEncryption: true,
  frpUseCompression: true,
  frpCustomToml: "",
  generatedToml: "",
  executionMode: "native",
  lastError: "",
};

export const initialTunnels: Tunnel[] = [
  { ...tunnelDefaults, id: 1, domain: "app.crosspanel.dev", connectMode: "auto_cloud", cloudConnectionName: "Cloudflare API v4", running: true },
  { ...tunnelDefaults, id: 2, domain: "api.crosspanel.dev", port: "3000", connectMode: "manual", manualMode: "token", hasAuthToken: true, running: true },
  { ...tunnelDefaults, id: 3, domain: "c3f1-203-0-113.ngrok.app", port: "5173", provider: "Ngrok", connectMode: "manual", manualMode: "quick", auto: false, running: false },
];

export function buildFrpcTomlPreview(form: TunnelDraft): string {
  if (form.frpCustomToml?.trim()) return form.frpCustomToml;
  const proto = (form.frpProtocol || "tcp").toLowerCase();
  const proxyName = (form.name || form.domain || `proxy-${form.port || "8000"}`).replace(/[^a-zA-Z0-9_.-]+/g, "-");
  const lines = [
    `serverAddr = "${form.frpServerAddr || "127.0.0.1"}"`,
    `serverPort = ${form.frpServerPort || "7000"}`,
  ];
  if (form.authToken?.trim()) {
    lines.push("", 'auth.method = "token"', `auth.token = "${form.authToken.trim()}"`);
  }
  lines.push(
    "",
    "[[proxies]]",
    `name = "${proxyName}"`,
    `type = "${proto}"`,
    `localIP = "${form.host || "127.0.0.1"}"`,
    `localPort = ${form.port || "8000"}`,
    `transport.useEncryption = ${form.frpUseEncryption === false ? "false" : "true"}`,
    `transport.useCompression = ${form.frpUseCompression === false ? "false" : "true"}`
  );
  if (proto === "tcp" || proto === "udp") {
    lines.push(`remotePort = ${form.frpRemotePort || form.port || "6000"}`);
  } else if (proto === "http" || proto === "https") {
    if (form.domain.trim()) lines.push(`customDomains = ["${form.domain.trim().toLowerCase()}"]`);
    if (form.frpSubdomain?.trim()) lines.push(`subdomain = "${form.frpSubdomain.trim().toLowerCase()}"`);
  } else if (proto === "stcp" || proto === "xtcp") {
    lines.push(`secretKey = "${form.frpSecretKey?.trim() || "crosspanel-stcp"}"`);
  }
  return lines.join("\n");
}

export function validateTunnel(form: TunnelDraft, tunnels: Tunnel[], editing?: number) {
  const dom = form.domain.trim();

  if (form.provider === "FRP") {
    const fProto = (form.frpProtocol || "tcp").toLowerCase();
    if ((form.connectMode ?? "manual") === "manual" && !form.frpServerAddr?.trim() && !form.frpCustomToml?.trim()) {
      return "Enter the FRP Server address (IP or hostname).";
    }
    const srvPort = form.frpServerPort || "7000";
    if (!/^\d+$/.test(srvPort) || Number(srvPort) < 1 || Number(srvPort) > 65535) {
      return "FRP server port must be between 1 and 65535.";
    }
    if ((fProto === "tcp" || fProto === "udp") && form.frpRemotePort?.trim()) {
      if (!/^\d+$/.test(form.frpRemotePort.trim()) || Number(form.frpRemotePort) < 1 || Number(form.frpRemotePort) > 65535) {
        return "FRP remote port must be between 1 and 65535.";
      }
    }
    if (dom) {
      if (!/^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/i.test(dom)) {
        return "Enter a public hostname without a URL, path or spaces.";
      }
    }
  } else {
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
