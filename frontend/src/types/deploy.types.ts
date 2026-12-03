export interface DeployTemplate {
  name: string;
  display_name: string;
  description: string;
  category: string;
  default_port: number;
  docker_image?: string;
  env_defaults?: Record<string, string>;
}

export interface CatalogAppStatus {
  name: string;
  slug: string;
  native_kind: string;
  native_installed: boolean;
  native_running: boolean;
  native_version: string;
  docker_installed: boolean;
  docker_running: boolean;
  docker_available: boolean;
  docker_supported: boolean;
  installed: boolean;
  running: boolean;
  install_command: string;
  uninstall_command: string;
  os_type: string;
}

export interface DeployVariableItem {
  id: string;
  name: string;
  value: string;
  environment: "Production" | "Preview";
}

export interface DeployProjectSettingsPayload {
  name: string;
  domain: string;
  repo: string;
  branch: string;
  runtime: string;
  version: string;
  rootDirectory: string;
  installCommand: string;
  buildCommand: string;
  startCommand: string;
  outputDirectory: string;
  autoDeploy: boolean;
  https: boolean;
  redirectHttps: boolean;
  port: string;
  cpu: string;
  memory: string;
  instances: string;
  healthPath: string;
  restart: string;
  variables: DeployVariableItem[];
}

export interface DeployedApp {
  id: number;
  name: string;
  template_name: string;
  status: "running" | "stopped" | "failed" | string;
  port: number;
  mode?: "native" | "docker";
  container_id?: string;
  env_vars?: string | Record<string, string>;
  source_url?: string;
  branch?: string;
  domain?: string;
  runtime?: string;
  runtime_version?: string;
  deploy_method?: string;
  builds_count?: number;
  last_commit?: string;
  webhook_token?: string;
  webhook_url?: string;
  auto_deploy?: boolean;
  settings?: DeployProjectSettingsPayload;
  compose_content?: string;
  created_at?: string;
  updated_at?: string;
}

export interface DeploymentHistoryRecord {
  id: number;
  app_id: number;
  project_name: string;
  commit_sha: string;
  message: string;
  branch: string;
  method: string;
  status: "Ready" | "Building" | "Failed" | string;
  duration_ms: number;
  logs: string;
  created_at: string | null;
}

export interface GitDeployPayload {
  name: string;
  repo_url: string;
  branch: string;
  port: number;
  mode?: "native" | "docker";
  runtime?: string;
  runtime_version?: string;
  deploy_method?: string;
  domain?: string;
  root_directory?: string;
  install_command?: string;
  build_command?: string;
  start_command?: string;
  output_directory?: string;
  env_vars?: Record<string, string>;
  auto_deploy?: boolean;
}
