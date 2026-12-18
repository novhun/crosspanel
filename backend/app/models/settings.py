from sqlalchemy import Column, Integer, Float, String, Boolean, Text, DateTime
from datetime import datetime
from app.db.database import Base

class SystemSetting(Base):
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, index=True, nullable=False)
    value = Column(Text, nullable=True)
    description = Column(String(255), nullable=True)

class ManagedService(Base):
    __tablename__ = "managed_services"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, index=True, nullable=False)
    display_name = Column(String(100), nullable=False)
    description = Column(String(255), nullable=True)
    default_port = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=False)
    status = Column(String(50), default="stopped") # running, stopped, error
    os_type = Column(String(50), default="all") # all, linux, windows, mac
    category = Column(String(50), default="web") # web, db, runtime, container
    run_mode = Column(String(20), default="native") # native or docker
    docker_image = Column(String(100), nullable=True)
    docker_container_name = Column(String(100), nullable=True)

class DeployedApp(Base):
    __tablename__ = "deployed_apps"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, index=True, nullable=False)
    template_name = Column(String(100), nullable=False) # wordpress, fastapi, nodejs, react, laravel, postgres, django, express, custom
    status = Column(String(50), default="created") # running, stopped, deploying, failed
    port = Column(Integer, nullable=True)
    container_id = Column(String(100), nullable=True)
    env_vars = Column(Text, default="{}") # JSON string
    source_url = Column(String(255), nullable=True)
    git_branch = Column(String(100), nullable=True, default="main")
    compose_content = Column(Text, nullable=True)
    domain = Column(String(150), default="")
    runtime = Column(String(50), default="Node.js")
    runtime_version = Column(String(30), default="20")
    deploy_method = Column(String(30), default="Git push")
    install_command = Column(String(255), default="")
    build_command = Column(String(255), default="")
    start_command = Column(String(255), default="")
    output_directory = Column(String(150), default="./")
    root_directory = Column(String(150), default="./")
    webhook_token = Column(String(100), default="")
    auto_deploy = Column(Boolean, default=True)
    builds_count = Column(Integer, default=1)
    last_commit = Column(String(100), default="")
    git_connection_id = Column(Integer, nullable=True)
    settings_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class DeploymentRecord(Base):
    __tablename__ = "deployment_records"

    id = Column(Integer, primary_key=True, index=True)
    app_id = Column(Integer, index=True, nullable=False)
    project_name = Column(String(100), nullable=False)
    commit_sha = Column(String(40), default="")
    message = Column(String(255), default="")
    branch = Column(String(100), default="main")
    method = Column(String(40), default="Git push")
    status = Column(String(30), default="Ready") # Ready, Building, Failed
    duration_ms = Column(Integer, default=0)
    logs = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

class TunnelConfig(Base):
    __tablename__ = "tunnels"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    tunnel_type = Column(String(50), default="cloudflare") # cloudflare, ngrok, frp
    local_port = Column(Integer, nullable=False)
    local_host = Column(String(120), nullable=True, default="127.0.0.1")
    protocol = Column(String(20), nullable=True, default="HTTP") # HTTP, HTTPS
    connect_mode = Column(String(30), nullable=True, default="manual") # auto_cloud, manual
    manual_mode = Column(String(30), nullable=True, default="quick") # quick, token
    cloud_connection_id = Column(Integer, nullable=True)
    cloud_account_id = Column(String(120), nullable=True)
    cloud_zone_id = Column(String(120), nullable=True)
    cloud_tunnel_id = Column(String(120), nullable=True)
    cloud_dns_record_id = Column(String(120), nullable=True)
    auth_token = Column(Text, nullable=True)
    custom_domain = Column(String(255), nullable=True)
    frp_admin_id = Column(Integer, nullable=True)
    frp_server_addr = Column(String(255), nullable=True)
    frp_server_port = Column(Integer, nullable=True, default=7000)
    frp_protocol = Column(String(20), nullable=True, default="http") # http, https, tcp, udp, stcp, xtcp
    frp_remote_port = Column(Integer, nullable=True)
    frp_subdomain = Column(String(120), nullable=True)
    frp_secret_key = Column(String(120), nullable=True)
    frp_use_encryption = Column(Boolean, nullable=True, default=True)
    frp_use_compression = Column(Boolean, nullable=True, default=True)
    frp_web_port = Column(Integer, nullable=True)
    frp_custom_toml = Column(Text, nullable=True)
    execution_mode = Column(String(20), nullable=True, default="native") # native, docker
    https_enabled = Column(Boolean, nullable=True, default=True)
    websocket = Column(Boolean, nullable=True, default=True)
    auto_start = Column(Boolean, nullable=True, default=True)
    timeout = Column(Integer, nullable=True, default=30)
    last_error = Column(Text, nullable=True)
    remote_url = Column(String(255), nullable=True)
    status = Column(String(50), default="inactive") # active, inactive, error
    pid = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class FrpAdminConfig(Base):
    __tablename__ = "frp_admins"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    role = Column(String(20), nullable=True, default="local") # local (hosted frps daemon), remote (external frps Admin API)
    connect_mode = Column(String(30), nullable=True, default="manual") # auto_cloud, manual
    cloud_connection_id = Column(Integer, nullable=True)
    server_addr = Column(String(255), nullable=True, default="0.0.0.0")
    bind_port = Column(Integer, nullable=True, default=7000)
    vhost_http_port = Column(Integer, nullable=True, default=8080)
    vhost_https_port = Column(Integer, nullable=True, default=8443)
    subdomain_host = Column(String(255), nullable=True, default="")
    allow_ports = Column(String(255), nullable=True, default="")
    auth_token = Column(Text, nullable=True, default="")
    dashboard_url = Column(String(255), nullable=True, default="")
    dashboard_port = Column(Integer, nullable=True, default=7500)
    dashboard_user = Column(String(100), nullable=True, default="admin")
    dashboard_password = Column(String(255), nullable=True, default="admin")
    execution_mode = Column(String(20), nullable=True, default="native") # native, docker
    custom_toml = Column(Text, nullable=True, default="")
    status = Column(String(50), nullable=True, default="inactive") # active, inactive, error
    pid = Column(Integer, nullable=True)
    last_error = Column(Text, nullable=True, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

class FirewallRule(Base):
    __tablename__ = "firewall_rules"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    port = Column(String(50), nullable=False) # e.g. "80", "443", "8000-8080"
    protocol = Column(String(20), default="TCP") # TCP, UDP, ANY
    action = Column(String(20), default="ALLOW") # ALLOW, DENY
    direction = Column(String(20), default="IN") # IN, OUT
    os_type = Column(String(50), default="all")
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class JenkinsConfig(Base):
    __tablename__ = "jenkins_jobs"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    url = Column(String(255), nullable=False)
    username = Column(String(100), nullable=True)
    token = Column(String(255), nullable=True)
    job_name = Column(String(100), nullable=False)
    last_status = Column(String(50), default="IDLE") # SUCCESS, FAILURE, RUNNING, IDLE
    last_duration = Column(String(50), nullable=True)
    last_run = Column(DateTime, nullable=True)

class AnsiblePlaybook(Base):
    __tablename__ = "ansible_playbooks"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    description = Column(String(255), nullable=True)
    content = Column(Text, nullable=False)
    inventory = Column(Text, default="localhost ansible_connection=local")
    last_run = Column(DateTime, nullable=True)
    last_status = Column(String(50), default="READY")
    last_output = Column(Text, nullable=True)

class CronTask(Base):
    __tablename__ = "cron_tasks"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    schedule = Column(String(120), nullable=False) # e.g. "*/5 * * * *", "30 1 * * *"
    command = Column(Text, nullable=False)
    category = Column(String(50), default="maintenance") # backup, maintenance, cleanup, webhook, custom
    enabled = Column(Boolean, default=True)
    last_run = Column(DateTime, nullable=True)
    last_status = Column(String(50), default="READY") # READY, RUNNING, SUCCESS, FAILED, TIMEOUT
    last_output = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Extended cross-OS scheduling & execution metadata
    task_type = Column(String(50), default="Shell Script") # Shell Script, URL Request, Backup Directory, Backup Database, Log Cleanup, Custom Cron
    cycle = Column(String(30), default="Daily") # Every Minute, Hourly, Daily, Weekly, Monthly, Custom
    times_json = Column(Text, default='["01:30"]')
    day = Column(String(20), default="1")
    cron_expression = Column(String(255), default="")
    exec_user = Column(String(100), default="")
    timezone = Column(String(80), default="UTC")
    shell = Column(String(40), default="auto") # auto, sh, bash, zsh, powershell, cmd, python
    working_dir = Column(String(255), default="")
    timeout_seconds = Column(Integer, default=300)
    max_retries = Column(Integer, default=0)
    sync_os = Column(Boolean, default=False)
    os_sync_backend = Column(String(40), default="") # crontab, launchd, schtasks, ""
    os_sync_ref = Column(String(255), default="")
    os_sync_status = Column(String(40), default="panel_only") # panel_only, synced, error
    os_sync_error = Column(Text, default="")
    target_url = Column(String(500), default="")
    http_method = Column(String(16), default="GET")
    http_headers_json = Column(Text, default="{}")
    http_body = Column(Text, default="")
    target_path = Column(String(500), default="")
    backup_dest = Column(String(500), default="")
    backup_storage_id = Column(Integer, nullable=True)
    backup_remote_path = Column(String(255), default="")
    retention_count = Column(Integer, default=7)
    run_count = Column(Integer, default=0)
    last_duration_ms = Column(Integer, default=0)
    last_exit_code = Column(Integer, nullable=True)
    next_run = Column(DateTime, nullable=True)
    notify_chatops = Column(Boolean, default=False)
    notify_on = Column(String(30), default="failure") # never, failure, success, always
    notify_channels_json = Column(Text, default="[]") # JSON list of ChatOps channel IDs ([] = all enabled)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class CronExecutionLog(Base):
    __tablename__ = "cron_execution_logs"

    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, index=True, nullable=False)
    task_name = Column(String(120), nullable=False)
    trigger = Column(String(30), default="manual") # manual, scheduler, os_native
    status = Column(String(30), default="SUCCESS") # RUNNING, SUCCESS, FAILED, TIMEOUT
    exit_code = Column(Integer, nullable=True)
    duration_ms = Column(Integer, default=0)
    os_platform = Column(String(30), default="")
    shell_used = Column(String(40), default="")
    command_preview = Column(Text, default="")
    output = Column(Text, default="")
    chatops_sent = Column(Boolean, default=False)
    chatops_result = Column(String(255), default="")
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)


class CronScript(Base):
    __tablename__ = "cron_scripts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    description = Column(String(255), default="")
    content = Column(Text, nullable=False)
    shell = Column(String(40), default="auto")
    os_compat = Column(String(40), default="all") # all, unix, linux, mac, windows
    category = Column(String(50), default="maintenance")
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class SSLCertificate(Base):
    __tablename__ = "ssl_certificates"

    id = Column(Integer, primary_key=True, index=True)
    domain = Column(String(150), unique=True, index=True, nullable=False)
    issuer = Column(String(100), default="Let's Encrypt")
    cert_type = Column(String(50), default="letsencrypt") # letsencrypt, self_signed, custom
    valid_until = Column(DateTime, nullable=True)
    status = Column(String(50), default="active") # active, expired, pending
    auto_renew = Column(Boolean, default=True)
    is_active = Column(Boolean, default=True)
    cert_path = Column(String(255), nullable=True)
    key_path = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class DatabaseBackup(Base):
    __tablename__ = "database_backups"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(255), unique=True, nullable=False)
    database_type = Column(String(50), default="sqlite") # sqlite, mariadb, postgres
    database_name = Column(String(100), default="crosspanel")
    file_size = Column(Integer, default=0) # bytes
    file_path = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    notes = Column(String(255), nullable=True)

class ManagedDatabase(Base):
    __tablename__ = "managed_databases"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, index=True, nullable=False)
    engine = Column(String(50), default="MariaDB") # MariaDB, PostgreSQL, SQLite, Redis, MongoDB
    user = Column(String(100), default="root")
    host = Column(String(100), default="127.0.0.1")
    port = Column(Integer, default=3306)
    size_mb = Column(Integer, default=0)
    tables_count = Column(Integer, default=0)
    run_mode = Column(String(20), default="native") # native or docker
    db_password = Column(String(255), nullable=True, default="")
    connection_string = Column(String(512), nullable=True, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class FtpConnection(Base):
    __tablename__ = "ftp_connections"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    protocol = Column(String(20), default="ftp") # ftp, ftps, sftp
    host = Column(String(255), nullable=False)
    port = Column(Integer, default=21)
    username = Column(String(100), nullable=False)
    password = Column(String(255), default="")
    remote_path = Column(String(255), default="/")
    passive = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class FtpAccount(Base):
    __tablename__ = "ftp_accounts"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, index=True, nullable=False)
    password = Column(String(255), nullable=False)
    home_dir = Column(String(255), nullable=False)
    permissions = Column(String(20), default="elradfmwMT")
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Website(Base):
    __tablename__ = "websites"

    id = Column(Integer, primary_key=True, index=True)
    domain = Column(String(150), unique=True, index=True, nullable=False)
    project_type = Column(String(50), default="Website")  # Website, Proxy Project
    root = Column(String(255), default="/var/www/")
    runtime = Column(String(50), default="Static")
    engine = Column(String(50), default="Nginx")
    mode = Column(String(20), default="Native")  # Native, Docker
    port = Column(String(10), default="80")
    target = Column(String(255), default="")
    proxy_path = Column(String(100), default="/")
    host = Column(String(150), default="")
    websocket = Column(Boolean, default=True)
    timeout = Column(String(10), default="60")
    ssl = Column(Boolean, default=False)
    redirect = Column(Boolean, default=False)
    index = Column(String(100), default="index.html")
    notes = Column(String(255), default="")
    active = Column(Boolean, default=True)
    env_enabled = Column(Boolean, default=False)
    env_vars = Column(Text, default="")
    database = Column(String(100), default="None")
    server_configs = Column(Text, default="{}")
    source_app = Column(String(100), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class SubAccount(Base):
    __tablename__ = "sub_accounts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(150), unique=True, index=True, nullable=False)
    enabled = Column(Boolean, default=True)
    disk = Column(Integer, default=10)
    traffic = Column(Integer, default=50)
    sites = Column(Integer, default=2)
    databases = Column(Integer, default=2)
    deployments = Column(Integer, default=2)
    used_disk = Column(Integer, default=0)
    used_traffic = Column(Integer, default=0)
    resources = Column(Text, default="[]")  # JSON list of resource names
    # Real OS account for this customer (File Manager runs as it, Web Terminal logs in as it)
    os_username = Column(String(32), nullable=True)
    os_user_status = Column(String(20), default="none")  # none | pending | created | failed
    os_home = Column(String(255), default="")
    os_terminal = Column(Boolean, default=True)
    os_message = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class CloudConnection(Base):
    __tablename__ = "cloud_connections"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    provider = Column(String(50), nullable=False, default="custom")  # crosspanel, cloudflare, digitalocean, hetzner, vultr, linode, github, custom
    base_url = Column(String(255), nullable=False)
    auth_type = Column(String(30), default="bearer")  # bearer, api_key, header, none
    auth_header = Column(String(80), default="Authorization")
    api_token = Column(Text, default="")
    region = Column(String(80), default="")
    status = Column(String(30), default="pending")  # connected, error, pending
    last_message = Column(String(255), default="")
    last_checked = Column(DateTime, nullable=True)
    meta_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class CloudWebhook(Base):
    __tablename__ = "cloud_webhooks"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    hook_token = Column(String(100), unique=True, index=True, nullable=False)
    secret = Column(String(120), default="")
    feature = Column(String(50), nullable=False)  # service, docker, website, database, deploy, system
    action = Column(String(50), nullable=False)   # restart, start, stop, toggle, ssl, backup, update
    target = Column(String(150), default="")      # service/container/domain/db name
    enabled = Column(Boolean, default=True)
    run_count = Column(Integer, default=0)
    last_triggered = Column(DateTime, nullable=True)
    last_status = Column(String(40), default="ready")
    last_message = Column(String(255), default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class GitConnection(Base):
    __tablename__ = "git_connections"

    id = Column(Integer, primary_key=True, index=True)
    owner_email = Column(String(150), default="", index=True)
    provider = Column(String(30), nullable=False, default="github")  # github, gitlab
    account_login = Column(String(120), nullable=False, default="")
    display_name = Column(String(150), default="")
    avatar_url = Column(String(500), default="")
    email = Column(String(150), default="")
    base_url = Column(String(255), default="https://api.github.com")
    auth_method = Column(String(20), default="pat")  # oauth, pat
    access_token = Column(Text, default="")
    scopes = Column(String(255), default="")
    status = Column(String(30), default="connected")  # connected, error
    last_error = Column(String(255), default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class LocalDnsRecord(Base):
    __tablename__ = "local_dns_records"

    id = Column(Integer, primary_key=True, index=True)
    zone = Column(String(150), index=True, nullable=False)
    name = Column(String(200), index=True, nullable=False)
    record_type = Column(String(16), nullable=False, default="A")
    content = Column(String(500), nullable=False)
    ttl = Column(Integer, default=300)
    priority = Column(Integer, nullable=True)
    sync_hosts = Column(Boolean, default=True)
    source = Column(String(50), default="manual")
    notes = Column(String(255), default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    id = Column(Integer, primary_key=True, index=True)
    recorded_at = Column(DateTime, index=True, default=datetime.utcnow, nullable=False)
    cpu_percent = Column(Float, default=0.0)
    ram_percent = Column(Float, default=0.0)
    ram_used_gb = Column(Float, default=0.0)
    ram_total_gb = Column(Float, default=0.0)
    disk_percent = Column(Float, default=0.0)
    disk_used_gb = Column(Float, default=0.0)
    disk_total_gb = Column(Float, default=0.0)
    net_up_kbps = Column(Float, default=0.0)
    net_down_kbps = Column(Float, default=0.0)
    net_sent_gb = Column(Float, default=0.0)
    net_recv_gb = Column(Float, default=0.0)
    disk_read_mbps = Column(Float, default=0.0)
    disk_write_mbps = Column(Float, default=0.0)
    load_avg_1m = Column(Float, default=0.0)


class MetricSample(Base):
    __tablename__ = "metric_samples"

    id = Column(Integer, primary_key=True, index=True)
    recorded_at = Column(DateTime, index=True, default=datetime.utcnow, nullable=False)
    cpu_percent = Column(Float, default=0.0)
    ram_percent = Column(Float, default=0.0)
    ram_used_gb = Column(Float, default=0.0)
    ram_total_gb = Column(Float, default=0.0)
    disk_percent = Column(Float, default=0.0)
    disk_used_gb = Column(Float, default=0.0)
    disk_total_gb = Column(Float, default=0.0)
    net_up_kbps = Column(Float, default=0.0)
    net_down_kbps = Column(Float, default=0.0)
    net_sent_gb = Column(Float, default=0.0)
    net_recv_gb = Column(Float, default=0.0)
    disk_read_mbps = Column(Float, default=0.0)
    disk_write_mbps = Column(Float, default=0.0)
    load_avg_1m = Column(Float, default=0.0)
