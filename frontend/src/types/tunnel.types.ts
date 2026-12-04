export interface TunnelRecord {
  id: string;
  name: string;
  tunnel_type: "cloudflare" | "ngrok" | "frp" | string;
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
  frp_admin_id?: number | null;
  frp_admin_name?: string | null;
  frp_server_addr?: string;
  frp_server_port?: number;
  frp_protocol?: "http" | "https" | "tcp" | "udp" | "stcp" | "xtcp" | string;
  frp_remote_port?: number | null;
  frp_subdomain?: string;
  has_frp_secret_key?: boolean;
  frp_use_encryption?: boolean;
  frp_use_compression?: boolean;
  frp_web_port?: number | null;
  frp_custom_toml?: string;
  generated_toml?: string;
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
  tunnel_type: "cloudflare" | "ngrok" | "frp";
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
  frp_admin_id?: number | null;
  frp_server_addr?: string;
  frp_server_port?: number;
  frp_protocol?: string;
  frp_remote_port?: number | null;
  frp_subdomain?: string;
  frp_secret_key?: string;
  frp_use_encryption?: boolean;
  frp_use_compression?: boolean;
  frp_web_port?: number | null;
  frp_custom_toml?: string;
  execution_mode?: "native" | "docker";
  https_enabled?: boolean;
  websocket?: boolean;
  auto_start?: boolean;
  timeout?: number;
  start_now?: boolean;
}

export type TunnelUpdatePayload = Partial<TunnelCreatePayload>;

export interface FrpAdminRecord {
  id: number;
  name: string;
  role: "local" | "remote";
  connect_mode: "auto_cloud" | "manual";
  cloud_connection_id?: number | null;
  cloud_connection_name?: string | null;
  server_addr: string;
  bind_port: number;
  vhost_http_port: number;
  vhost_https_port: number;
  subdomain_host: string;
  allow_ports: string;
  has_auth_token: boolean;
  masked_auth_token: string;
  dashboard_url: string;
  dashboard_port: number;
  dashboard_user: string;
  has_dashboard_password: boolean;
  execution_mode: "native" | "docker" | string;
  custom_toml: string;
  generated_toml: string;
  client_snippet: string;
  status: "active" | "inactive" | "error" | string;
  running: boolean;
  pid?: number | null;
  last_error: string;
  created_at?: string | null;
}

export interface FrpAdminCreatePayload {
  name: string;
  role: "local" | "remote";
  connect_mode: "auto_cloud" | "manual";
  cloud_connection_id?: number | null;
  server_addr?: string;
  bind_port: number;
  vhost_http_port?: number;
  vhost_https_port?: number;
  subdomain_host?: string;
  allow_ports?: string;
  auth_token?: string;
  dashboard_url?: string;
  dashboard_port?: number;
  dashboard_user?: string;
  dashboard_password?: string;
  execution_mode?: "native" | "docker";
  custom_toml?: string;
  start_now?: boolean;
}

export type FrpAdminUpdatePayload = Partial<FrpAdminCreatePayload>;

export interface FrpProxyStatItem {
  name: string;
  proxy_type: string;
  status: string;
  curConns?: number;
  todayTrafficIn?: number;
  todayTrafficOut?: number;
  lastStartTime?: string;
  lastCloseTime?: string;
  conf?: Record<string, unknown>;
}

export interface FrpAdminDashboardResponse {
  admin: FrpAdminRecord;
  reachable: boolean;
  error: string;
  server_info: {
    version?: string;
    bindPort?: number;
    vhostHTTPPort?: number;
    vhostHTTPSPort?: number;
    subdomainHost?: string;
    totalTrafficIn?: number;
    totalTrafficOut?: number;
    curConns?: number;
    clientCounts?: number;
    proxyTypeCount?: Record<string, number>;
  } | null;
  proxies: FrpProxyStatItem[];
  client_toml_template: string;
}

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
    frps: TunnelClientInfo;
    frpc: TunnelClientInfo;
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
  meta?: Record<string, unknown>;
}

export interface TunnelCloudResourcesResponse {
  provider: "cloudflare" | "ngrok" | "frp" | string;
  connection_id: number;
  connection_name: string;
  accounts?: Array<{ id: string; name: string }>;
  selected_account_id?: string;
  zones?: Array<{ id: string; name: string; status: string; account_id?: string }>;
  tunnels?: Array<{ id: string; name: string; status: string; remote_config?: boolean }>;
  recommended_tunnel_id?: string;
  recommended_tunnel_name?: string;
  host_device?: string;
  reserved_domains?: Array<{ id: string; domain: string; region: string; cname_target?: string }>;
  endpoints?: Array<{ id: string; url: string; hostport: string; proto: string }>;
  credentials?: Array<{ id: string; description: string }>;
  has_authtoken?: boolean;
  server_addr?: string;
  bind_port?: number;
  vhost_http_port?: number;
  vhost_https_port?: number;
  subdomain_host?: string;
  version?: string;
  has_frp_token?: boolean;
  proxies?: FrpProxyStatItem[];
  warnings?: string[];
}
