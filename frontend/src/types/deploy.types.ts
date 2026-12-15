export interface DeployTemplate {
  name: string;
  display_name: string;
  description: string;
  category: string;
  default_port: number;
  docker_image?: string;
  env_defaults?: Record<string, string>;
}

export interface InstalledProgramVersion {
  version: string;
  slot?: string;
  mode: "native" | "docker" | string;
  source?: string;
  path?: string;
  formula?: string;
  instance_name?: string;
  port?: number;
  active?: boolean;
}

export interface CatalogAppInstanceSummary {
  id: number;
  name: string;
  mode: "native" | "docker" | string;
  port: number;
  domain: string;
  version: string;
  status: string;
  website_id?: number | null;
  website_engine?: string;
  website_ssl?: boolean;
}

export interface CatalogAppStatus {
  name: string;
  slug: string;
  app_type?: "program" | "web_app";
  multi_version?: boolean;
  multi_instance?: boolean;
  website_managed?: boolean;
  default_port?: number;
  native_kind: string;
  native_supported?: boolean;
  native_installed: boolean;
  native_running: boolean;
  native_version: string;
  installed_versions?: InstalledProgramVersion[];
  instances_count?: number;
  instances?: CatalogAppInstanceSummary[];
  docker_installed: boolean;
  docker_running: boolean;
  docker_available: boolean;
  docker_supported: boolean;
  installed: boolean;
  running: boolean;
  install_command: string;
  uninstall_command: string;
  package_manager?: string;
  supported_os?: string[];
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
  app_type?: "program" | "web_app";
  status: "running" | "stopped" | "failed" | "building" | string;
  active_task_id?: string | null;
  port: number;
  mode?: "native" | "docker";
  container_id?: string;
  env_vars?: string | Record<string, string>;
  source_url?: string;
  branch?: string;
  domain?: string;
  launch_path?: string;
  runtime?: string;
  runtime_version?: string;
  framework?: string;
  framework_name?: string;
  framework_icon?: string;
  version?: string;
  deploy_method?: string;
  builds_count?: number;
  last_commit?: string;
  webhook_token?: string;
  webhook_url?: string;
  auto_deploy?: boolean;
  git_connection_id?: number | null;
  website_id?: number | null;
  website_domain?: string;
  website_engine?: string;
  website_ssl?: boolean;
  website_redirect?: boolean;
  website_websocket?: boolean;
  website_project_type?: string;
  website_active?: boolean;
  app_dir?: string;
  storage_path?: string;
  settings?: DeployProjectSettingsPayload;
  compose_content?: string;
  created_at?: string;
  updated_at?: string;
}

export type GitProviderName = "github" | "gitlab";

export interface GitConnectionItem {
  id: number;
  provider: GitProviderName;
  account_login: string;
  display_name: string;
  avatar_url: string;
  email: string;
  base_url: string;
  web_url: string;
  auth_method: "oauth" | "pat" | string;
  masked_token: string;
  scopes: string;
  status: "connected" | "error" | string;
  last_error: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface GitOAuthProviderConfig {
  provider: GitProviderName;
  configured: boolean;
  client_id: string;
  has_client_secret: boolean;
  client_secret_masked: string;
  base_url: string;
  api_url: string;
}

export interface GitProvidersResponse {
  connections: GitConnectionItem[];
  oauth: {
    github: GitOAuthProviderConfig;
    gitlab: GitOAuthProviderConfig;
  };
  cloud_importable: number;
}

export interface GitRepoItem {
  id: string;
  full_name: string;
  name: string;
  clone_url: string;
  html_url: string;
  default_branch: string;
  private: boolean;
  language: string | null;
  suggested_runtime: string;
  description: string;
  updated_at: string;
}

export interface GitBranchItem {
  name: string;
  protected: boolean;
  default: boolean;
}

export interface GitRepoInspectionResult {
  detected: boolean;
  framework: string;
  framework_name: string;
  framework_icon: string;
  runtime: string;
  package_manager: string;
  output_directory: string;
  is_static_spa: boolean;
  has_dockerfile: boolean;
  suggested_port: number;
  root_directory: string;
  root_files: string[];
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
  env_text?: string;
  auto_deploy?: boolean;
  git_connection_id?: number;
  async_mode?: boolean;
  storage_path?: string;
}

export interface DeployTaskLogSnapshot {
  id: string;
  title: string;
  status: "running" | "queued" | "completed" | "failed" | "canceled" | string;
  started_at: string | null;
  finished_at: string | null;
  lines: string[];
  offset: number;
  truncated: boolean;
}

export interface InstalledRuntimeItem {
  name: string;
  installed: boolean;
  running: boolean;
  detected_version: string;
  versions: string[];
  binary: string;
  note: string;
  default_port: number;
  install_command: string;
  build_command: string;
  start_command: string;
  output_directory: string;
}

export interface DeployRuntimesResponse {
  os: string;
  docker_installed: boolean;
  docker_running: boolean;
  installed_count: number;
  hidden_count: number;
  runtimes: InstalledRuntimeItem[];
}

export interface PortCheckResult {
  port: number;
  available: boolean;
  owner: string;
  pid: number | null;
  suggested_port: number;
  hint: string;
}
