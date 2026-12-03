export interface TunnelRecord {
  id: string;
  name: string;
  tunnel_type: "cloudflare" | "ngrok" | string;
  local_host: string;
  local_port: number;
  protocol: "HTTP" | "HTTPS" | string;
  connect_mode: "auto_cloud" | "manual" | string;
  manual_mode: "quick" | "token" | string;
  cloud_connection_id?: number | null;
  cloud_connection_name?: string | null;
  cloud_account_id?: string;
  cloud_zone_id?: string;
  cloud_tunnel_id?: string;
  cloud_dns_record_id?: string;
  has_auth_token?: boolean;
  masked_auth_token?: string;
  custom_domain?: string;
  execution_mode?: "native" | "docker" | string;
  https_enabled?: boolean;
  websocket?: boolean;
  auto_start?: boolean;
  timeout?: number;
  last_error?: string;
  remote_url?: string;
  status: "active" | "inactive" | "running" | "stopped" | "error" | string;
  running?: boolean;
  pid?: number | null;
  created_at?: string | null;
}

export interface TunnelCreatePayload {
  name: string;
  tunnel_type: "cloudflare" | "ngrok";
  local_port: number;
  local_host?: string;
  protocol?: "HTTP" | "HTTPS";
  connect_mode?: "auto_cloud" | "manual";
  manual_mode?: "quick" | "token";
  cloud_connection_id?: number | null;
  cloud_account_id?: string;
  cloud_zone_id?: string;
  cloud_tunnel_id?: string;
  custom_domain?: string;
  auth_token?: string;
  execution_mode?: "native" | "docker";
  https_enabled?: boolean;
  websocket?: boolean;
  auto_start?: boolean;
  timeout?: number;
  start_now?: boolean;
}

export type TunnelUpdatePayload = Partial<TunnelCreatePayload>;

export interface TunnelClientInfo {
  provider: string;
  binary: string;
  installed: boolean;
  running?: boolean;
  version: string;
  binary_path: string | null;
  install_command: string;
  uninstall_command: string;
  manager: string;
}

export interface TunnelClientsResponse {
  os_type: string;
  docker_available: boolean;
  clients: {
    cloudflare: TunnelClientInfo;
    ngrok: TunnelClientInfo;
  };
}

export interface TunnelTargetOption {
  id: string;
  kind: "Website" | "Deployment" | string;
  label: string;
  domain: string;
  host: string;
  port: number;
  protocol: "HTTP" | "HTTPS" | string;
}

export interface TunnelCloudProfile {
  id: number;
  name: string;
  provider: string;
  base_url: string;
  status: "connected" | "error" | "pending" | string;
  masked_token: string;
  last_message: string;
  tunnel_supported: boolean;
  has_authtoken: boolean;
}

export interface TunnelCloudResourcesResponse {
  provider: "cloudflare" | "ngrok" | string;
  connection_id: number;
  connection_name: string;
  accounts?: Array<{ id: string; name: string }>;
  selected_account_id?: string;
  zones?: Array<{ id: string; name: string; status: string; account_id?: string }>;
  tunnels?: Array<{ id: string; name: string; status: string; remote_config?: boolean }>;
  reserved_domains?: Array<{ id: string; domain: string; region: string; cname_target?: string }>;
  endpoints?: Array<{ id: string; url: string; hostport: string; proto: string }>;
  credentials?: Array<{ id: string; description: string }>;
  has_authtoken?: boolean;
  warnings?: string[];
}
