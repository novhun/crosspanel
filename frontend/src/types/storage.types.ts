export interface StorageSuggestedPaths {
  root?: string;
  software?: string;
  websites?: string;
  projects?: string;
  backups?: string;
}

export interface StorageDevice {
  id: string;
  device: string;
  whole_disk: string;
  mountpoint: string;
  native_mountpoint: string;
  label: string;
  filesystem: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  total_gb: number;
  used_gb: number;
  free_gb: number;
  total_formatted: string;
  used_formatted: string;
  free_formatted: string;
  percent: number;
  mounted: boolean;
  writable: boolean;
  read_only: boolean;
  is_external: boolean;
  is_system: boolean;
  removable: boolean;
  storage_kind: "external_hdd" | "block_storage" | "system";
  transport: string;
  model: string;
  vendor: string;
  uuid: string;
  disk_number?: number | null;
  partition_number?: number | null;
  can_mount: boolean;
  can_unmount: boolean;
  has_crosspanel_layout: boolean;
  suggested_paths: StorageSuggestedPaths;
  assigned_roles: string[];
}

export interface StorageEffectivePath {
  configured: string;
  effective: string;
  online: boolean;
  writable: boolean;
  free_formatted: string;
  total_formatted: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  percent: number;
}

export interface StorageConfig {
  host_os: "linux" | "mac" | "windows" | string;
  software_path: string;
  websites_path: string;
  projects_path: string;
  backups_path: string;
  defaults: {
    software_path: string;
    websites_path: string;
    projects_path: string;
    backups_path: string;
  };
  effective: {
    software_path: StorageEffectivePath;
    websites_path: StorageEffectivePath;
    projects_path: StorageEffectivePath;
    backups_path: StorageEffectivePath;
  };
}

export interface StorageDevicesResponse {
  host_os: "linux" | "mac" | "windows" | string;
  devices: StorageDevice[];
  summary: {
    total_devices: number;
    mounted_count: number;
    unmounted_count: number;
    external_count: number;
    total_capacity_bytes: number;
    total_capacity_formatted: string;
    total_free_bytes: number;
    total_free_formatted: string;
  };
  config: StorageConfig;
}

export interface StorageActionResponse {
  success: boolean;
  message: string;
  output?: string;
  mountpoint?: string;
  requires_terminal?: boolean;
  command?: string;
  paths?: Record<string, string>;
  config?: StorageConfig;
}

// ---------------------------------------------------------------------
// RAID Management (Software RAID + Hardware RAID Controllers)
// ---------------------------------------------------------------------

export type RaidEngine = "mdadm" | "appleraid" | "storage_spaces";

export interface RaidLevel {
  id: string;
  label: string;
  min_devices: number;
  redundancy: number;
  description: string;
}

export interface RaidMember {
  device: string;
  label?: string;
  state: string;
  role: "active" | "spare" | "faulty" | string;
  slot?: string;
  size_bytes: number;
}

export interface RaidArray {
  id: string;
  engine: RaidEngine;
  name: string;
  device: string;
  level: string;
  state: string;
  healthy: boolean;
  degraded: boolean;
  size_bytes: number;
  size_formatted: string;
  raid_disks: number;
  members: RaidMember[];
  sync_action: string;
  sync_percent: number | null;
  mountpoint: string;
  pool: string;
  virtual_disk?: string;
}

export interface RaidCandidate {
  id: string;
  device: string;
  label: string;
  kind: "disk" | "partition";
  size_bytes: number;
  size_formatted: string;
  model: string;
  transport: string;
  media: string;
  available: boolean;
  reason: string;
  warning: string;
}

export type RaidSoftwareAction =
  | "stop"
  | "delete"
  | "add_member"
  | "add_spare"
  | "remove_member"
  | "check"
  | "repair"
  | "assemble";

export interface RaidSoftwareInfo {
  engine: RaidEngine;
  engine_label: string;
  available: boolean;
  install_hint: string;
  levels: RaidLevel[];
  actions: RaidSoftwareAction[];
  filesystems: string[];
  arrays: RaidArray[];
  candidates: RaidCandidate[];
}

export interface RaidVirtualDrive {
  id: string;
  group: string;
  name: string;
  level: string;
  state: string;
  healthy: boolean;
  size_formatted: string;
  size_bytes: number;
  cache: string;
  access: string;
}

export interface RaidPhysicalDrive {
  id: string;
  slot: string;
  state: string;
  raw_state: string;
  group: string;
  size_formatted: string;
  size_bytes: number;
  interface: string;
  media: string;
  model: string;
  unconfigured: boolean;
  hot_spare: boolean;
  failed: boolean;
  rebuilding: boolean;
}

export type RaidControllerAction =
  | "create_vd"
  | "delete_vd"
  | "hotspare_add"
  | "hotspare_remove"
  | "locate_start"
  | "locate_stop"
  | "consistency_check";

export interface RaidController {
  id: string;
  index: number;
  tool: "storcli" | "ssacli" | "arcconf";
  tool_name: string;
  vendor: string;
  vendor_key: string;
  model: string;
  serial: string;
  firmware: string;
  driver: string;
  status: string;
  healthy: boolean;
  battery: { type: string; model: string; state: string } | null;
  virtual_drives: RaidVirtualDrive[];
  physical_drives: RaidPhysicalDrive[];
  supported_levels: string[];
  actions: RaidControllerAction[];
  arrays: string[];
}

export interface RaidUnmanagedController {
  description: string;
  vendor_key: string;
  vendor: string;
  tool: string;
  install_hint: string;
}

export interface RaidOverview {
  host_os: string;
  privileged: boolean;
  software: RaidSoftwareInfo;
  controllers: RaidController[];
  unmanaged_controllers: RaidUnmanagedController[];
  tools: Record<string, boolean>;
  summary: {
    software_arrays: number;
    hardware_controllers: number;
    virtual_drives: number;
    degraded: number;
    available_disks: number;
  };
  warnings: string[];
}
