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
