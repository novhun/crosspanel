from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from datetime import datetime

class DeployOneClickRequest(BaseModel):
    name: str
    template_name: str # wordpress, fastapi, nodejs, react, laravel, postgres, django, express
    port: int
    mode: Optional[str] = "native" # native or docker
    env_vars: Optional[Dict[str, str]] = {}
    source_url: Optional[str] = None

class DeployCustomComposeRequest(BaseModel):
    name: str
    compose_yaml: str
    mode: Optional[str] = "docker"
    env_vars: Optional[Dict[str, str]] = {}

class GitDeployRequest(BaseModel):
    name: str
    repo_url: str
    branch: str = "main"
    mode: Optional[str] = "native" # native or docker
    env_type: str = "production" # production, preview
    build_command: Optional[str] = "npm install && npm run build"
    port: Optional[int] = 3000
    env_vars: Optional[Dict[str, str]] = {}

class TunnelCreateRequest(BaseModel):
    name: str
    tunnel_type: str = "cloudflare" # cloudflare, ngrok, frp
    local_port: int
    local_host: Optional[str] = "127.0.0.1"
    protocol: Optional[str] = "HTTP"
    connect_mode: Optional[str] = "manual" # auto_cloud, manual
    manual_mode: Optional[str] = "quick" # quick, token
    cloud_connection_id: Optional[int] = None
    cloud_account_id: Optional[str] = ""
    cloud_zone_id: Optional[str] = ""
    cloud_tunnel_id: Optional[str] = ""
    custom_domain: Optional[str] = ""
    auth_token: Optional[str] = None
    frp_admin_id: Optional[int] = None
    frp_server_addr: Optional[str] = ""
    frp_server_port: Optional[int] = 7000
    frp_protocol: Optional[str] = "http"
    frp_remote_port: Optional[int] = None
    frp_subdomain: Optional[str] = ""
    frp_secret_key: Optional[str] = ""
    frp_use_encryption: Optional[bool] = True
    frp_use_compression: Optional[bool] = True
    frp_web_port: Optional[int] = None
    frp_custom_toml: Optional[str] = ""
    execution_mode: Optional[str] = "native" # native, docker
    https_enabled: Optional[bool] = True
    websocket: Optional[bool] = True
    auto_start: Optional[bool] = True
    timeout: Optional[int] = 30
    start_now: Optional[bool] = True


class TunnelUpdateRequest(BaseModel):
    name: Optional[str] = None
    tunnel_type: Optional[str] = None
    local_port: Optional[int] = None
    local_host: Optional[str] = None
    protocol: Optional[str] = None
    connect_mode: Optional[str] = None
    manual_mode: Optional[str] = None
    cloud_connection_id: Optional[int] = None
    cloud_account_id: Optional[str] = None
    cloud_zone_id: Optional[str] = None
    cloud_tunnel_id: Optional[str] = None
    custom_domain: Optional[str] = None
    auth_token: Optional[str] = None
    frp_admin_id: Optional[int] = None
    frp_server_addr: Optional[str] = None
    frp_server_port: Optional[int] = None
    frp_protocol: Optional[str] = None
    frp_remote_port: Optional[int] = None
    frp_subdomain: Optional[str] = None
    frp_secret_key: Optional[str] = None
    frp_use_encryption: Optional[bool] = None
    frp_use_compression: Optional[bool] = None
    frp_web_port: Optional[int] = None
    frp_custom_toml: Optional[str] = None
    execution_mode: Optional[str] = None
    https_enabled: Optional[bool] = None
    websocket: Optional[bool] = None
    auto_start: Optional[bool] = None
    timeout: Optional[int] = None


class FrpAdminCreateRequest(BaseModel):
    name: str
    role: str = "local" # local, remote
    connect_mode: str = "manual" # auto_cloud, manual
    cloud_connection_id: Optional[int] = None
    server_addr: Optional[str] = "0.0.0.0"
    bind_port: int = 7000
    vhost_http_port: Optional[int] = 8080
    vhost_https_port: Optional[int] = 8443
    subdomain_host: Optional[str] = ""
    allow_ports: Optional[str] = ""
    auth_token: Optional[str] = ""
    dashboard_url: Optional[str] = ""
    dashboard_port: Optional[int] = 7500
    dashboard_user: Optional[str] = "admin"
    dashboard_password: Optional[str] = "admin"
    execution_mode: Optional[str] = "native"
    custom_toml: Optional[str] = ""
    start_now: Optional[bool] = True


class FrpAdminUpdateRequest(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    connect_mode: Optional[str] = None
    cloud_connection_id: Optional[int] = None
    server_addr: Optional[str] = None
    bind_port: Optional[int] = None
    vhost_http_port: Optional[int] = None
    vhost_https_port: Optional[int] = None
    subdomain_host: Optional[str] = None
    allow_ports: Optional[str] = None
    auth_token: Optional[str] = None
    dashboard_url: Optional[str] = None
    dashboard_port: Optional[int] = None
    dashboard_user: Optional[str] = None
    dashboard_password: Optional[str] = None
    execution_mode: Optional[str] = None
    custom_toml: Optional[str] = None

class AppResponse(BaseModel):
    id: int
    name: str
    template_name: str
    status: str
    port: Optional[int] = None
    container_id: Optional[str] = None
    env_vars: Optional[str] = None
    source_url: Optional[str] = None
    git_branch: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class JenkinsJobCreate(BaseModel):
    name: str
    url: str
    job_name: str
    username: Optional[str] = None
    token: Optional[str] = None

class AnsiblePlaybookCreate(BaseModel):
    name: str
    description: Optional[str] = None
    content: str
    inventory: Optional[str] = "localhost ansible_connection=local"

class FileItem(BaseModel):
    name: str
    path: str
    is_dir: bool
    size: int
    modified: str
    permissions: str
    owner: str = "user"
    is_symlink: bool = False

class FileWriteRequest(BaseModel):
    path: str
    content: str
    create_only: bool = False

class FileMkdirRequest(BaseModel):
    path: str

class FileDeleteRequest(BaseModel):
    path: Optional[str] = None
    paths: Optional[List[str]] = None
    permanent: bool = False

class FileTrashIdsRequest(BaseModel):
    trash_ids: List[str]

class FileRenameRequest(BaseModel):
    old_path: str
    new_path: str

class FileTransferRequest(BaseModel):
    source_paths: List[str]
    destination_dir: str

class FileZipRequest(BaseModel):
    source_path: str
    target_zip: str

class FileUnzipRequest(BaseModel):
    zip_path: str
    extract_to: str

class FileChmodRequest(BaseModel):
    path: str
    mode: str

class CronTaskCreate(BaseModel):
    name: str
    schedule: str
    command: str
    category: str = "maintenance"

class SSLCertificateCreate(BaseModel):
    domain: str
    issuer: str = "Let's Encrypt"
    cert_type: str = "letsencrypt" # letsencrypt, self_signed, custom

class DatabaseBackupCreate(BaseModel):
    database_type: str = "sqlite" # sqlite, mariadb, postgres
    database_name: str = "crosspanel"
    notes: Optional[str] = None
