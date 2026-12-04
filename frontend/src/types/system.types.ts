export interface SystemStatus {
  cpu_percent: number;
  cpu_count: number;
  cpu_freq_current?: number;
  ram_total_gb: number;
  ram_used_gb: number;
  ram_percent: number;
  disk_total_gb: number;
  disk_used_gb: number;
  disk_percent: number;
  net_bytes_sent_mb: number;
  net_bytes_recv_mb: number;
  uptime_seconds: number;
  hostname: string;
  os_name: string;
  os_version: string;
  platform_system: string;
  target_os: string;
}

export interface FirewallRule {
  id?: number | string;
  name: string;
  port: string;
  protocol: "TCP" | "UDP" | "ANY" | string;
  action: "ALLOW" | "DENY" | string;
  direction: "IN" | "OUT" | string;
  enabled: boolean;
  os_type?: string;
  source?: string;
  applied_to_os?: boolean;
  created_at?: string;
}

export interface ListeningPortItem {
  port: string;
  protocol: string;
  address: string;
  scope: "Localhost" | "All Interfaces" | string;
  process: string;
  pid: number | null;
  user: string;
}

export interface MacAlfAppItem {
  path: string;
  name: string;
  action: "ALLOW" | "DENY" | string;
  detail?: string;
}

export interface FirewallActionResult {
  success: boolean;
  applied_to_os?: boolean;
  requires_terminal?: boolean;
  command?: string;
  output?: string;
  message?: string;
  pf_syntax_valid?: boolean;
}

export interface FirewallStatus {
  os_type: "mac" | "linux" | "windows" | string;
  backend_name: string;
  supported: boolean;
  firewall_enabled: boolean;
  alf_state: number;
  alf_state_text: string;
  stealth_mode: boolean;
  block_all: boolean;
  allow_signed_builtin: boolean;
  allow_signed_downloaded: boolean;
  alf_apps: MacAlfAppItem[];
  pf_enabled: boolean | null;
  pf_anchor_installed: boolean;
  pf_syntax_valid: boolean;
  pf_conf_path: string;
  pf_conf_preview: string;
  staged_rules_count: number;
  can_enforce_directly: boolean;
  supports_admin_prompt: boolean;
  apply_command: string;
  listening_ports: ListeningPortItem[];
  managed_rules_count?: number;
  enabled_rules_count?: number;
}

export interface ProcessInfo {
  pid: number;
  name: string;
  cpu_percent: number;
  memory_percent: number;
  status: string;
  username?: string;
}

export interface HardwareDiagnostics {
  hostname: string;
  os: string;
  os_version: string;
  kernel: string;
  architecture: string;
  cpu_count: number;
  cpu_freq_current: number;
  memory_total_gb: number;
  disks: Array<{
    device: string;
    mountpoint: string;
    fstype: string;
    total_gb: number;
    used_gb: number;
    free_gb: number;
    percent: number;
  }>;
  network_interfaces: Array<{
    name: string;
    ip: string;
    mac: string;
    is_up: boolean;
  }>;
}
