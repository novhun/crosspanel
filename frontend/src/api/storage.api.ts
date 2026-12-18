import { apiClient } from "./client";
import type {
  RaidControllerAction,
  RaidOverview,
  RaidSoftwareAction,
  StorageActionResponse,
  StorageConfig,
  StorageDevicesResponse,
} from "@/types/storage.types";

export const storageApi = {
  listDevices: () => apiClient.get<StorageDevicesResponse>("/storage/devices"),

  getConfig: () => apiClient.get<StorageConfig>("/storage/config"),

  updateConfig: (payload: {
    software_path?: string;
    websites_path?: string;
    projects_path?: string;
    backups_path?: string;
  }) => apiClient.put<StorageActionResponse>("/storage/config", payload),

  mount: (payload: {
    device: string;
    mountpoint?: string | undefined;
    disk_number?: number | null | undefined;
    partition_number?: number | null | undefined;
  }) => apiClient.post<StorageActionResponse>("/storage/mount", payload),

  unmount: (payload: { device: string; mountpoint?: string | undefined; eject?: boolean | undefined }) =>
    apiClient.post<StorageActionResponse>("/storage/unmount", payload),

  prepare: (payload: {
    mountpoint: string;
    folder_name?: string;
    set_as_default_for?: Array<"software" | "websites" | "projects" | "backups">;
  }) => apiClient.post<StorageActionResponse>("/storage/prepare", payload),

  raidOverview: () => apiClient.get<RaidOverview>("/storage/raid"),

  raidCreate: (payload: {
    name: string;
    level: string;
    devices: string[];
    spares?: string[];
    filesystem?: string;
    confirm: string;
  }) => apiClient.post<StorageActionResponse>("/storage/raid/software/create", payload),

  raidArrayAction: (payload: {
    array_id?: string;
    action: RaidSoftwareAction;
    device?: string;
    confirm?: string;
  }) => apiClient.post<StorageActionResponse>("/storage/raid/software/action", payload),

  raidControllerAction: (payload: {
    controller_id: string;
    action: RaidControllerAction;
    drives?: string[];
    level?: string;
    vd?: string;
    name?: string;
    confirm?: string;
  }) => apiClient.post<StorageActionResponse>("/storage/raid/controller/action", payload),
};
