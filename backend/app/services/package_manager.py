import asyncio
import glob
import json
import os
import platform
import shutil
import subprocess
import urllib.request
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings


def get_os_type() -> str:
    """Return normalized OS key: 'linux', 'darwin', or 'windows'."""
    if settings.TARGET_OS != "auto":
        t = settings.TARGET_OS.lower()
        if t == "mac":
            return "darwin"
        if t in ("linux", "darwin", "windows"):
            return t
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "darwin"
    if sys_name.startswith("win"):
        return "windows"
    return "linux"


# Unified catalog covering Services, Database Engines, and Application Library runtimes/tools.
PACKAGE_CATALOG: Dict[str, Dict[str, Any]] = {
    "nginx": {
        "display_name": "Nginx",
        "kind": "service",
        "apt_pkg": "nginx",
        "dnf_pkg": "nginx",
        "pacman_pkg": "nginx",
        "brew_pkg": "nginx",
        "winget_id": "nginxinc.nginx",
        "choco_pkg": "nginx",
        "service_names": ["nginx"],
        "binaries": ["nginx", "nginx.exe"],
        "binary_globs_win": [r"C:\laragon\bin\nginx\*\nginx.exe", r"C:\nginx*\nginx.exe"],
        "default_port": 80,
    },
    "apache": {
        "display_name": "Apache HTTP Server",
        "kind": "service",
        "apt_pkg": "apache2",
        "dnf_pkg": "httpd",
        "pacman_pkg": "apache",
        "brew_pkg": "httpd",
        "winget_id": "ApacheLounge.httpd",
        "choco_pkg": "apache-httpd",
        "service_names": ["apache2", "httpd", "Apache2.4"],
        "binaries": ["apache2", "httpd", "httpd.exe"],
        "binary_globs_win": [r"C:\laragon\bin\apache\*\bin\httpd.exe", r"C:\Apache24\bin\httpd.exe"],
        "default_port": 80,
    },
    "php-fpm": {
        "display_name": "PHP-FPM",
        "kind": "service",
        "apt_pkg": "php-fpm",
        "dnf_pkg": "php-fpm",
        "pacman_pkg": "php-fpm",
        "brew_pkg": "php",
        "winget_id": "PHP.PHP",
        "choco_pkg": "php",
        "service_names": ["php8.4-fpm", "php8.3-fpm", "php8.2-fpm", "php8.1-fpm", "php-fpm", "php"],
        "binaries": ["php-fpm8.4", "php-fpm8.3", "php-fpm8.2", "php-fpm8.1", "php-fpm", "php", "php-cgi.exe"],
        "binary_globs_win": [r"C:\laragon\bin\php\*\php-cgi.exe", r"C:\php\php-cgi.exe", r"C:\tools\php*\php.exe"],
        "default_port": 9000,
    },
    "mariadb": {
        "display_name": "MariaDB",
        "kind": "database",
        "apt_pkg": "mariadb-server",
        "dnf_pkg": "mariadb-server",
        "pacman_pkg": "mariadb",
        "brew_pkg": "mariadb",
        "winget_id": "MariaDB.Server",
        "choco_pkg": "mariadb",
        "service_names": ["mariadb", "mysql", "MySQL80", "MySQL57"],
        "binaries": ["mariadbd", "mysqld", "mariadb", "mariadbd.exe", "mysqld.exe"],
        "binary_globs_win": [
            r"C:\laragon\bin\mariadb\*\bin\mysqld.exe",
            r"C:\laragon\bin\mysql\*\bin\mysqld.exe",
            r"C:\Program Files\MariaDB*\bin\mariadbd.exe",
            r"C:\Program Files\MariaDB*\bin\mysqld.exe",
        ],
        "default_port": 3306,
    },
    "mysql": {
        "display_name": "MySQL",
        "kind": "database",
        "apt_pkg": "mysql-server",
        "dnf_pkg": "mysql-server",
        "pacman_pkg": "mysql",
        "brew_pkg": "mysql",
        "winget_id": "Oracle.MySQL",
        "choco_pkg": "mysql",
        "service_names": ["mysql", "mysqld", "MySQL80", "mariadb"],
        "binaries": ["mysqld", "mariadbd", "mysql", "mysqld.exe"],
        "binary_globs_win": [r"C:\Program Files\MySQL\MySQL Server *\bin\mysqld.exe", r"C:\laragon\bin\mysql\*\bin\mysqld.exe"],
        "default_port": 3306,
    },
    "postgresql": {
        "display_name": "PostgreSQL",
        "kind": "database",
        "apt_pkg": "postgresql",
        "dnf_pkg": "postgresql-server",
        "pacman_pkg": "postgresql",
        "brew_pkg": "postgresql@16",
        "winget_id": "PostgreSQL.PostgreSQL",
        "choco_pkg": "postgresql",
        "service_names": ["postgresql", "postgresql@16", "postgresql-x64-17", "postgresql-x64-16", "postgresql-x64-15"],
        "binaries": ["postgres", "psql", "pg_ctl", "postgres.exe"],
        "binary_globs_win": [r"C:\Program Files\PostgreSQL\*\bin\postgres.exe", r"C:\laragon\bin\postgresql\*\bin\postgres.exe"],
        "default_port": 5432,
    },
    "redis": {
        "display_name": "Redis",
        "kind": "database",
        "apt_pkg": "redis-server",
        "dnf_pkg": "redis",
        "pacman_pkg": "redis",
        "brew_pkg": "redis",
        "winget_id": "Redis.Redis",
        "choco_pkg": "redis-64",
        "service_names": ["redis-server", "redis", "Redis"],
        "binaries": ["redis-server", "redis-cli", "redis-server.exe"],
        "binary_globs_win": [r"C:\Program Files\Redis\redis-server.exe", r"C:\laragon\bin\redis\*\redis-server.exe"],
        "default_port": 6379,
    },
    "mongodb": {
        "display_name": "MongoDB",
        "kind": "database",
        "apt_pkg": "mongodb",
        "apt_alt_pkgs": ["mongodb-org", "mongodb-server-core"],
        "dnf_pkg": "mongodb-org",
        "pacman_pkg": "mongodb-bin",
        "brew_tap": "mongodb/brew",
        "brew_pkg": "mongodb-community",
        "winget_id": "MongoDB.Server",
        "choco_pkg": "mongodb",
        "service_names": ["mongod", "mongodb", "MongoDB"],
        "binaries": ["mongod", "mongod.exe"],
        "binary_globs_win": [r"C:\Program Files\MongoDB\Server\*\bin\mongod.exe"],
        "default_port": 27017,
    },
    "sqlite": {
        "display_name": "SQLite",
        "kind": "database",
        "apt_pkg": "sqlite3",
        "dnf_pkg": "sqlite",
        "pacman_pkg": "sqlite",
        "brew_pkg": "sqlite",
        "winget_id": "SQLite.SQLite",
        "choco_pkg": "sqlite",
        "service_names": [],
        "binaries": ["sqlite3", "sqlite3.exe"],
        "binary_globs_win": [r"C:\sqlite\sqlite3.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "memcached": {
        "display_name": "Memcached",
        "kind": "service",
        "apt_pkg": "memcached",
        "dnf_pkg": "memcached",
        "pacman_pkg": "memcached",
        "brew_pkg": "memcached",
        "choco_pkg": "memcached",
        "service_names": ["memcached"],
        "binaries": ["memcached", "memcached.exe"],
        "default_port": 11211,
    },
    "supervisor": {
        "display_name": "Supervisor",
        "kind": "service",
        "apt_pkg": "supervisor",
        "dnf_pkg": "supervisor",
        "pacman_pkg": "supervisor",
        "brew_pkg": "supervisor",
        "service_names": ["supervisor", "supervisord"],
        "binaries": ["supervisord", "supervisorctl"],
        "default_port": 9001,
    },
    "docker": {
        "display_name": "Docker",
        "kind": "service",
        "apt_pkg": "docker.io",
        "apt_alt_pkgs": ["docker-ce"],
        "dnf_pkg": "docker-ce",
        "pacman_pkg": "docker",
        "brew_pkg": "docker",
        "brew_cask": True,
        "winget_id": "Docker.DockerDesktop",
        "choco_pkg": "docker-desktop",
        "service_names": ["docker", "com.docker.service"],
        "binaries": ["docker", "docker.exe"],
        "binary_globs_win": [r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"],
        "default_port": 2375,
    },
    "nodejs": {
        "display_name": "Node.js",
        "kind": "runtime",
        "apt_pkg": "nodejs npm",
        "apt_check_pkg": "nodejs",
        "dnf_pkg": "nodejs npm",
        "dnf_check_pkg": "nodejs",
        "pacman_pkg": "nodejs npm",
        "brew_pkg": "node",
        "winget_id": "OpenJS.NodeJS.LTS",
        "choco_pkg": "nodejs-lts",
        "service_names": [],
        "binaries": ["node", "node.exe"],
        "binary_globs_win": [r"C:\Program Files\nodejs\node.exe"],
        "default_port": 3000,
        "serverless": True,
    },
    "golang": {
        "display_name": "Golang",
        "kind": "runtime",
        "apt_pkg": "golang-go",
        "dnf_pkg": "golang",
        "pacman_pkg": "go",
        "brew_pkg": "go",
        "winget_id": "GoLang.Go",
        "choco_pkg": "golang",
        "service_names": [],
        "binaries": ["go", "go.exe"],
        "binary_globs_win": [r"C:\Program Files\Go\bin\go.exe"],
        "default_port": 8080,
        "serverless": True,
    },
    "rust": {
        "display_name": "Rust",
        "kind": "runtime",
        "apt_pkg": "rustc cargo",
        "apt_check_pkg": "rustc",
        "dnf_pkg": "rust cargo",
        "dnf_check_pkg": "rust",
        "pacman_pkg": "rust",
        "brew_pkg": "rust",
        "winget_id": "Rustlang.Rustup",
        "choco_pkg": "rust",
        "service_names": [],
        "binaries": ["rustc", "cargo", "rustc.exe"],
        "binary_globs_win": [r"C:\Users\*\.cargo\bin\rustc.exe"],
        "default_port": 8080,
        "serverless": True,
    },
    "dotnet": {
        "display_name": ".NET Core SDK (C#)",
        "kind": "runtime",
        "apt_pkg": "dotnet-sdk-8.0",
        "dnf_pkg": "dotnet-sdk-8.0",
        "pacman_pkg": "dotnet-sdk",
        "brew_pkg": "dotnet",
        "winget_id": "Microsoft.DotNet.SDK.8",
        "choco_pkg": "dotnet-sdk",
        "service_names": [],
        "binaries": ["dotnet", "dotnet.exe"],
        "binary_globs_win": [r"C:\Program Files\dotnet\dotnet.exe"],
        "default_port": 5000,
        "serverless": True,
    },
    "python": {
        "display_name": "Python",
        "kind": "runtime",
        "apt_pkg": "python3 python3-pip python3-venv",
        "apt_check_pkg": "python3",
        "dnf_pkg": "python3 python3-pip",
        "dnf_check_pkg": "python3",
        "pacman_pkg": "python python-pip",
        "brew_pkg": "python@3.12",
        "winget_id": "Python.Python.3.12",
        "choco_pkg": "python",
        "service_names": [],
        "binaries": ["python3", "python", "python.exe"],
        "binary_globs_win": [r"C:\Program Files\Python*\python.exe", r"C:\Users\*\AppData\Local\Programs\Python\Python*\python.exe"],
        "default_port": 8000,
        "serverless": True,
    },
    "java": {
        "display_name": "Java (OpenJDK)",
        "kind": "runtime",
        "apt_pkg": "openjdk-21-jdk",
        "dnf_pkg": "java-21-openjdk-devel",
        "pacman_pkg": "jdk21-openjdk",
        "brew_pkg": "openjdk@21",
        "winget_id": "EclipseAdoptium.Temurin.21.JDK",
        "choco_pkg": "temurin21",
        "service_names": [],
        "binaries": ["java", "javac", "java.exe"],
        "binary_globs_win": [r"C:\Program Files\Eclipse Adoptium\jdk-*\bin\java.exe", r"C:\Program Files\Java\jdk-*\bin\java.exe"],
        "default_port": 8080,
        "serverless": True,
    },
    "ruby": {
        "display_name": "Ruby",
        "kind": "runtime",
        "apt_pkg": "ruby-full",
        "dnf_pkg": "ruby ruby-devel",
        "pacman_pkg": "ruby",
        "brew_pkg": "ruby",
        "winget_id": "RubyInstallerTeam.RubyWithDevKit.3.3",
        "choco_pkg": "ruby",
        "service_names": [],
        "binaries": ["ruby", "bundle", "ruby.exe"],
        "binary_globs_win": [r"C:\Ruby*\bin\ruby.exe"],
        "default_port": 3000,
        "serverless": True,
    },
    "bun": {
        "display_name": "Bun",
        "kind": "runtime",
        "linux_install_cmd": "curl -fsSL https://bun.sh/install | bash",
        "linux_uninstall_cmd": "rm -rf ~/.bun",
        "pacman_pkg": "bun-bin",
        "brew_tap": "oven-sh/bun",
        "brew_pkg": "bun",
        "winget_id": "Oven-sh.Bun",
        "choco_pkg": "bun",
        "service_names": [],
        "binaries": ["bun", "bun.exe"],
        "binary_globs_win": [r"C:\Users\*\.bun\bin\bun.exe"],
        "default_port": 3000,
        "serverless": True,
    },
    "deno": {
        "display_name": "Deno",
        "kind": "runtime",
        "linux_install_cmd": "curl -fsSL https://deno.land/install.sh | sh -s -- -y",
        "linux_uninstall_cmd": "rm -rf ~/.deno",
        "pacman_pkg": "deno",
        "brew_pkg": "deno",
        "winget_id": "DenoLand.Deno",
        "choco_pkg": "deno",
        "service_names": [],
        "binaries": ["deno", "deno.exe"],
        "binary_globs_win": [r"C:\Users\*\.deno\bin\deno.exe"],
        "default_port": 8000,
        "serverless": True,
    },
    "flutter": {
        "display_name": "Flutter SDK",
        "kind": "runtime",
        "linux_install_cmd": "git clone https://github.com/flutter/flutter.git -b stable --depth 1 ~/development/flutter && mkdir -p ~/.local/bin && ln -sf ~/development/flutter/bin/flutter ~/.local/bin/flutter && ln -sf ~/development/flutter/bin/dart ~/.local/bin/dart",
        "linux_uninstall_cmd": "rm -rf ~/development/flutter ~/.local/bin/flutter ~/.local/bin/dart",
        "brew_pkg": "flutter",
        "brew_cask": True,
        "winget_id": "Google.Flutter",
        "choco_pkg": "flutter",
        "service_names": [],
        "binaries": ["flutter", "flutter.bat", "flutter.exe"],
        "binary_globs_win": [
            r"C:\src\flutter\bin\flutter.bat",
            r"C:\flutter\bin\flutter.bat",
            r"C:\tools\flutter\bin\flutter.bat",
            r"C:\Users\*\development\flutter\bin\flutter.bat",
            r"C:\Users\*\flutter\bin\flutter.bat",
            r"C:\Users\*\fvm\default\bin\flutter.bat",
        ],
        "default_port": 8080,
        "serverless": True,
    },
    "caddy": {
        "display_name": "Caddy",
        "kind": "service",
        "apt_pkg": "caddy",
        "dnf_pkg": "caddy",
        "pacman_pkg": "caddy",
        "brew_pkg": "caddy",
        "winget_id": "CaddyServer.Caddy",
        "choco_pkg": "caddy",
        "service_names": ["caddy"],
        "binaries": ["caddy", "caddy.exe"],
        "default_port": 80,
    },
    "traefik": {
        "display_name": "Traefik",
        "kind": "service",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && VER=$(curl -fsSL https://api.github.com/repos/traefik/traefik/releases/latest | grep -oE "\\"tag_name\\": \\"v[^\\"]+\\"" | cut -d\\"" -f4) && curl -fsSL "https://github.com/traefik/traefik/releases/download/${VER}/traefik_${VER}_linux_${ARCH}.tar.gz" | tar -xz -C /usr/local/bin traefik',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/traefik",
        "pacman_pkg": "traefik",
        "brew_pkg": "traefik",
        "winget_id": "TraefikLabs.Traefik",
        "choco_pkg": "traefik",
        "service_names": ["traefik"],
        "binaries": ["traefik", "traefik.exe"],
        "default_port": 8080,
    },
    "git": {
        "display_name": "Git",
        "kind": "tool",
        "apt_pkg": "git",
        "dnf_pkg": "git",
        "pacman_pkg": "git",
        "brew_pkg": "git",
        "winget_id": "Git.Git",
        "choco_pkg": "git",
        "service_names": [],
        "binaries": ["git", "git.exe"],
        "binary_globs_win": [r"C:\Program Files\Git\cmd\git.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "cloudflared": {
        "display_name": "Cloudflared",
        "kind": "tool",
        "apt_pkg": "cloudflared",
        "pacman_pkg": "cloudflared",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARCH}" -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/cloudflared",
        "brew_pkg": "cloudflared",
        "winget_id": "Cloudflare.cloudflared",
        "choco_pkg": "cloudflared",
        "service_names": ["cloudflared"],
        "binaries": ["cloudflared", "cloudflared.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "terraform": {
        "display_name": "Terraform / OpenTofu",
        "kind": "tool",
        "apt_pkg": "terraform",
        "dnf_pkg": "terraform",
        "pacman_pkg": "terraform",
        "brew_pkg": "opentofu",
        "winget_id": "Hashicorp.Terraform",
        "choco_pkg": "terraform",
        "service_names": [],
        "binaries": ["terraform", "tofu", "terraform.exe", "tofu.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "kubectl": {
        "display_name": "Kubernetes CLI (kubectl)",
        "kind": "tool",
        "apt_pkg": "kubectl",
        "dnf_pkg": "kubectl",
        "pacman_pkg": "kubectl",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && VER=$(curl -fsSL https://dl.k8s.io/release/stable.txt) && curl -fsSL "https://dl.k8s.io/release/${VER}/bin/linux/${ARCH}/kubectl" -o /usr/local/bin/kubectl && chmod +x /usr/local/bin/kubectl',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/kubectl",
        "brew_pkg": "kubernetes-cli",
        "winget_id": "Kubernetes.kubectl",
        "choco_pkg": "kubernetes-cli",
        "service_names": [],
        "binaries": ["kubectl", "kubectl.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "helm": {
        "display_name": "Helm",
        "kind": "tool",
        "apt_pkg": "helm",
        "dnf_pkg": "helm",
        "pacman_pkg": "helm",
        "linux_install_cmd": "curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash",
        "linux_uninstall_cmd": "rm -f /usr/local/bin/helm",
        "brew_pkg": "helm",
        "winget_id": "Helm.Helm",
        "choco_pkg": "kubernetes-helm",
        "service_names": [],
        "binaries": ["helm", "helm.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "ansible": {
        "display_name": "Ansible",
        "kind": "tool",
        "apt_pkg": "ansible",
        "dnf_pkg": "ansible",
        "pacman_pkg": "ansible",
        "brew_pkg": "ansible",
        "winget_id": "Ansible.Ansible",
        "choco_pkg": "ansible",
        "service_names": [],
        "binaries": ["ansible-playbook", "ansible", "ansible-playbook.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "ngrok": {
        "display_name": "Ngrok",
        "kind": "tool",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && curl -fsSL "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-${ARCH}.tgz" | tar -xz -C /usr/local/bin && chmod +x /usr/local/bin/ngrok',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/ngrok",
        "brew_pkg": "ngrok",
        "brew_cask": True,
        "winget_id": "Ngrok.Ngrok",
        "choco_pkg": "ngrok",
        "service_names": [],
        "binaries": ["ngrok", "ngrok.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "frps": {
        "display_name": "FRP Server (frps)",
        "kind": "tool",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && VER=$(curl -fsSL https://api.github.com/repos/fatedier/frp/releases/latest | grep -oE \'"tag_name":\\s*"v[^"]+"\' | head -1 | cut -d\'"\' -f4 | sed \'s/^v//\') && VER=${VER:-0.61.1} && curl -fsSL "https://github.com/fatedier/frp/releases/download/v${VER}/frp_${VER}_linux_${ARCH}.tar.gz" -o /tmp/frp.tgz && tar -xzf /tmp/frp.tgz -C /tmp && cp "/tmp/frp_${VER}_linux_${ARCH}/frps" "/tmp/frp_${VER}_linux_${ARCH}/frpc" /usr/local/bin/ && chmod +x /usr/local/bin/frps /usr/local/bin/frpc && rm -rf /tmp/frp.tgz "/tmp/frp_${VER}_linux_${ARCH}"',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/frps",
        "brew_pkg": "frps",
        "choco_pkg": "frp",
        "service_names": ["frps"],
        "binaries": ["frps", "frps.exe"],
        "default_port": 7000,
        "serverless": True,
    },
    "frpc": {
        "display_name": "FRP Client (frpc)",
        "kind": "tool",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && VER=$(curl -fsSL https://api.github.com/repos/fatedier/frp/releases/latest | grep -oE \'"tag_name":\\s*"v[^"]+"\' | head -1 | cut -d\'"\' -f4 | sed \'s/^v//\') && VER=${VER:-0.61.1} && curl -fsSL "https://github.com/fatedier/frp/releases/download/v${VER}/frp_${VER}_linux_${ARCH}.tar.gz" -o /tmp/frp.tgz && tar -xzf /tmp/frp.tgz -C /tmp && cp "/tmp/frp_${VER}_linux_${ARCH}/frpc" /usr/local/bin/ && chmod +x /usr/local/bin/frpc && rm -rf /tmp/frp.tgz "/tmp/frp_${VER}_linux_${ARCH}"',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/frpc",
        "brew_pkg": "frpc",
        "choco_pkg": "frp",
        "service_names": ["frpc"],
        "binaries": ["frpc", "frpc.exe"],
        "default_port": 7400,
        "serverless": True,
    },
    "ffmpeg": {
        "display_name": "FFmpeg",
        "kind": "tool",
        "apt_pkg": "ffmpeg",
        "dnf_pkg": "ffmpeg",
        "pacman_pkg": "ffmpeg",
        "brew_pkg": "ffmpeg",
        "winget_id": "Gyan.FFmpeg",
        "choco_pkg": "ffmpeg",
        "service_names": [],
        "binaries": ["ffmpeg", "ffprobe", "ffmpeg.exe"],
        "default_port": 0,
        "serverless": True,
    },
    "rabbitmq": {
        "display_name": "RabbitMQ",
        "kind": "service",
        "apt_pkg": "rabbitmq-server",
        "dnf_pkg": "rabbitmq-server",
        "pacman_pkg": "rabbitmq",
        "brew_pkg": "rabbitmq",
        "winget_id": "RabbitMQ.RabbitMQServer",
        "choco_pkg": "rabbitmq",
        "service_names": ["rabbitmq-server", "rabbitmq", "RabbitMQ"],
        "binaries": ["rabbitmq-server", "rabbitmqctl", "rabbitmq-server.bat"],
        "default_port": 15672,
    },
    "grafana": {
        "display_name": "Grafana",
        "kind": "monitoring",
        "apt_pkg": "grafana",
        "dnf_pkg": "grafana",
        "pacman_pkg": "grafana",
        "brew_pkg": "grafana",
        "winget_id": "GrafanaLabs.Grafana.OSS",
        "choco_pkg": "grafana",
        "service_names": ["grafana-server", "grafana", "Grafana"],
        "binaries": ["grafana-server", "grafana", "grafana-server.exe"],
        "default_port": 3000,
    },
    "prometheus": {
        "display_name": "Prometheus",
        "kind": "monitoring",
        "apt_pkg": "prometheus",
        "dnf_pkg": "prometheus",
        "pacman_pkg": "prometheus",
        "brew_pkg": "prometheus",
        "winget_id": "Prometheus.Prometheus",
        "choco_pkg": "prometheus",
        "service_names": ["prometheus"],
        "binaries": ["prometheus", "prometheus.exe"],
        "default_port": 9090,
    },
    "minio": {
        "display_name": "MinIO",
        "kind": "storage",
        "pacman_pkg": "minio",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && curl -fsSL "https://dl.min.io/server/minio/release/linux-${ARCH}/minio" -o /usr/local/bin/minio && chmod +x /usr/local/bin/minio',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/minio",
        "brew_tap": "minio/stable",
        "brew_pkg": "minio",
        "choco_pkg": "minio",
        "service_names": ["minio"],
        "binaries": ["minio", "minio.exe"],
        "default_port": 9000,
    },
    "gitea": {
        "display_name": "Gitea",
        "kind": "app",
        "pacman_pkg": "gitea",
        "linux_install_cmd": 'ARCH=$(uname -m | sed "s/x86_64/amd64/;s/aarch64/arm64/") && curl -fsSL "https://dl.gitea.com/gitea/1.22.4/gitea-1.22.4-linux-${ARCH}" -o /usr/local/bin/gitea && chmod +x /usr/local/bin/gitea',
        "linux_uninstall_cmd": "rm -f /usr/local/bin/gitea",
        "brew_pkg": "gitea",
        "winget_id": "Gitea.Gitea",
        "choco_pkg": "gitea",
        "service_names": ["gitea"],
        "binaries": ["gitea", "gitea.exe"],
        "default_port": 3000,
    },
    "pm2": {
        "display_name": "PM2",
        "kind": "tool",
        "npm_global_pkg": "pm2",
        "service_names": [],
        "binaries": ["pm2", "pm2.cmd"],
        "default_port": 9615,
        "serverless": True,
    },
    "n8n": {
        "display_name": "n8n",
        "kind": "app",
        "npm_global_pkg": "n8n",
        "service_names": [],
        "binaries": ["n8n", "n8n.cmd"],
        "default_port": 5678,
        "serverless": True,
    },
}


class PackageManagerService:
    @staticmethod
    def find_binary(names: List[str], win_globs: Optional[List[str]] = None) -> Optional[str]:
        extra_dirs: List[str] = []
        if os.name != "nt":
            extra_dirs = [
                "/usr/sbin",
                "/sbin",
                "/usr/local/sbin",
                "/opt/homebrew/bin",
                "/opt/homebrew/sbin",
                "/opt/homebrew/opt/openjdk@21/bin",
                "/opt/homebrew/opt/ruby/bin",
                "/opt/homebrew/share/flutter/bin",
                "/usr/local/share/dotnet",
                "/usr/share/dotnet",
                "/opt/flutter/bin",
                "/usr/local/flutter/bin",
                os.path.expanduser("~/.dotnet"),
                os.path.expanduser("~/.bun/bin"),
                os.path.expanduser("~/.deno/bin"),
                os.path.expanduser("~/.cargo/bin"),
                os.path.expanduser("~/development/flutter/bin"),
                os.path.expanduser("~/flutter/bin"),
                os.path.expanduser("~/fvm/default/bin"),
                os.path.expanduser("~/snap/flutter/common/flutter/bin"),
            ]
        else:
            extra_dirs = [
                os.path.expanduser(r"~\development\flutter\bin"),
                os.path.expanduser(r"~\flutter\bin"),
                os.path.expanduser(r"~\fvm\default\bin"),
                r"C:\src\flutter\bin",
                r"C:\flutter\bin",
            ]
        for env_key in ("FLUTTER_HOME", "FLUTTER_ROOT"):
            val = (os.environ.get(env_key) or "").strip()
            if val:
                extra_dirs.append(os.path.join(val, "bin"))

        managed_bin = os.path.join(settings.DATA_DIR, "bin")
        local_bin = os.path.expanduser("~/.local/bin")
        parts = [managed_bin, local_bin, os.environ.get("PATH", ""), *extra_dirs]
        search_path = os.pathsep.join(p for p in parts if p)
        for name in names:
            hit = shutil.which(name, path=search_path)
            if hit:
                return hit
        if win_globs:
            for pattern in win_globs:
                matches = glob.glob(pattern)
                if matches:
                    return matches[0]
        return None

    @staticmethod
    async def run_shell(cmd: str, timeout: float = 180.0, cwd: Optional[str] = None) -> Tuple[int, str, str]:
        try:
            proc = await asyncio.create_subprocess_shell(
                cmd,
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return (
                proc.returncode or 0,
                stdout.decode("utf-8", errors="replace").strip(),
                stderr.decode("utf-8", errors="replace").strip(),
            )
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return -1, "", f"Command timed out after {int(timeout)}s"
        except Exception as e:
            return -1, "", str(e)

    @staticmethod
    async def run_exec(cmd_list: List[str], cwd: Optional[str] = None, timeout: float = 180.0, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd_list,
                cwd=cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return {
                "success": proc.returncode == 0,
                "stdout": stdout.decode("utf-8", errors="replace").strip(),
                "stderr": stderr.decode("utf-8", errors="replace").strip(),
                "exit_code": proc.returncode or 0,
            }
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return {"success": False, "stdout": "", "stderr": "Command timed out", "exit_code": -1}
        except FileNotFoundError:
            return {"success": False, "stdout": "", "stderr": f"Command not found: {cmd_list[0]}", "exit_code": -1}
        except Exception as e:
            return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}

    @classmethod
    async def run_privileged(cls, inner_cmd: str, display_cmd: Optional[str] = None, timeout: float = 240.0) -> Dict[str, Any]:
        os_name = get_os_type()
        if os_name == "darwin":
            rc, out, err = await cls.run_shell(inner_cmd, timeout=timeout)
            needs_term = rc != 0 and any(k in (err or "").lower() for k in ("permission denied", "sudo", "operation not permitted"))
            return {
                "success": rc == 0,
                "requires_terminal": needs_term,
                "command": display_cmd or inner_cmd,
                "output": out or err,
                "message": "Completed successfully." if rc == 0 else (err or out or "Command failed."),
            }

        if os_name == "windows":
            ps_res = await cls.run_exec(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", inner_cmd],
                timeout=timeout,
            )
            err = ps_res["stderr"] or ps_res["stdout"]
            needs_term = (not ps_res["success"]) and any(
                k in err.lower() for k in ("access is denied", "requires elevation", "administrator", "0x80070005")
            )
            return {
                "success": ps_res["success"],
                "requires_terminal": needs_term,
                "command": display_cmd or inner_cmd,
                "output": ps_res["stdout"] or ps_res["stderr"],
                "message": "Completed successfully." if ps_res["success"] else (err or "Command failed."),
            }

        # Linux elevation strategy: root -> sudo -n -> pkexec -> interactive XTermTerminal prompt
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        if is_root:
            rc, out, err = await cls.run_shell(inner_cmd, timeout=timeout)
            return {
                "success": rc == 0,
                "requires_terminal": False,
                "command": display_cmd or inner_cmd,
                "output": out or err,
                "message": "Completed successfully." if rc == 0 else (err or out or "Command failed."),
            }

        sudo_rc, _, _ = await cls.run_shell("sudo -n true 2>/dev/null", timeout=5.0)
        if sudo_rc == 0:
            res = await cls.run_exec(["sudo", "-n", "bash", "-c", inner_cmd], timeout=timeout)
            return {
                "success": res["success"],
                "requires_terminal": False,
                "command": display_cmd or f"sudo {inner_cmd}",
                "output": res["stdout"] or res["stderr"],
                "message": "Completed successfully." if res["success"] else (res["stderr"] or res["stdout"] or "Command failed."),
            }

        if shutil.which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            res = await cls.run_exec(["pkexec", "--disable-internal-agent", "bash", "-c", inner_cmd], timeout=timeout)
            if res["success"]:
                return {
                    "success": True,
                    "requires_terminal": False,
                    "command": display_cmd or inner_cmd,
                    "output": res["stdout"],
                    "message": "Completed successfully via system authorization.",
                }
            return {
                "success": False,
                "requires_terminal": True,
                "command": display_cmd or f"sudo bash -c {subprocess.list2cmdline([inner_cmd])}",
                "output": res["stderr"] or res["stdout"],
                "message": "Administrator authorization is required. Run it directly in the interactive terminal.",
            }

        return {
            "success": False,
            "requires_terminal": True,
            "command": display_cmd or f"sudo bash -c {subprocess.list2cmdline([inner_cmd])}",
            "output": "",
            "message": "Administrator privileges required. Run the command in the interactive terminal.",
        }

    @classmethod
    def _build_commands(cls, spec: Dict[str, Any], os_name: str, active_service: str, pkg_override: Optional[str] = None) -> Tuple[str, str, str]:
        """Return (display_install_cmd, display_uninstall_cmd, manager_name)."""
        if spec.get("npm_global_pkg"):
            npm_pkg = spec["npm_global_pkg"]
            return f"npm install -g {npm_pkg}", f"npm uninstall -g {npm_pkg}", "npm"

        if os_name == "linux":
            if shutil.which("apt-get") and (pkg_override or spec.get("apt_pkg")):
                pkg = pkg_override or spec.get("apt_pkg", "")
                install_cmd = f"sudo apt-get update && sudo apt-get install -y {pkg}" if pkg else ""
                uninstall_cmd = (
                    f"sudo systemctl stop {active_service} 2>/dev/null || true; "
                    f"sudo apt-get remove --purge -y {pkg} && sudo apt-get autoremove -y"
                    if pkg
                    else ""
                )
                return install_cmd, uninstall_cmd, "apt"
            if shutil.which("dnf") and (pkg_override or spec.get("dnf_pkg")):
                pkg = pkg_override or spec.get("dnf_pkg", "")
                install_cmd = f"sudo dnf install -y {pkg}" if pkg else ""
                uninstall_cmd = f"sudo systemctl stop {active_service} 2>/dev/null || true; sudo dnf remove -y {pkg}" if pkg else ""
                return install_cmd, uninstall_cmd, "dnf"
            if shutil.which("pacman") and (pkg_override or spec.get("pacman_pkg")):
                pkg = pkg_override or spec.get("pacman_pkg", "")
                install_cmd = f"sudo pacman -Sy --noconfirm {pkg}" if pkg else ""
                uninstall_cmd = f"sudo systemctl stop {active_service} 2>/dev/null || true; sudo pacman -Rns --noconfirm {pkg}" if pkg else ""
                return install_cmd, uninstall_cmd, "pacman"
            if spec.get("linux_install_cmd"):
                return spec["linux_install_cmd"], spec.get("linux_uninstall_cmd", ""), "curl-installer"
            pkg = pkg_override or spec.get("dnf_pkg", spec.get("apt_pkg", ""))
            return (f"sudo yum install -y {pkg}" if pkg else ""), (f"sudo yum remove -y {pkg}" if pkg else ""), "yum"

        if os_name == "darwin":
            brew_pkg = spec.get("brew_pkg", "")
            is_cask = spec.get("brew_cask", False)
            tap = f"brew tap {spec['brew_tap']} && " if spec.get("brew_tap") else ""
            if is_cask:
                install_cmd = f"{tap}brew install --cask {brew_pkg}" if brew_pkg else ""
                uninstall_cmd = f"brew uninstall --cask {brew_pkg}" if brew_pkg else ""
            else:
                install_cmd = f"{tap}brew install {brew_pkg}" if brew_pkg else ""
                uninstall_cmd = (
                    f"brew services stop {brew_pkg} 2>/dev/null || true; brew uninstall {brew_pkg}"
                    if brew_pkg
                    else ""
                )
            return install_cmd, uninstall_cmd, "homebrew"

        if os_name == "windows":
            if shutil.which("winget") and spec.get("winget_id"):
                wid = spec["winget_id"]
                return (
                    f"winget install --id {wid} -e --accept-package-agreements --accept-source-agreements --silent",
                    f"winget uninstall --id {wid} -e --silent",
                    "winget",
                )
            if shutil.which("choco") and spec.get("choco_pkg"):
                cpkg = spec["choco_pkg"]
                return (
                    f"choco install {cpkg} -y --no-progress",
                    f"choco uninstall {cpkg} -y",
                    "chocolatey",
                )
            if spec.get("winget_id"):
                wid = spec["winget_id"]
                return (
                    f"winget install --id {wid} -e --accept-package-agreements --accept-source-agreements",
                    f"winget uninstall --id {wid} -e",
                    "winget",
                )
            cpkg = spec.get("choco_pkg", spec.get("display_name", "").lower())
            return f"choco install {cpkg} -y", f"choco uninstall {cpkg} -y", "chocolatey"

        return "", "", "unsupported"

    @classmethod
    async def detect_package(cls, name: str) -> Dict[str, Any]:
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        os_name = get_os_type()
        if not spec:
            return {
                "name": name,
                "system_name": key,
                "installed": False,
                "running": False,
                "is_active": False,
                "status": "stopped",
                "version": "",
                "binary_path": None,
                "install_command": "",
                "uninstall_command": "",
                "manager": "unknown",
                "os_supported": False,
            }

        service_names = spec.get("service_names", [])
        active_service = service_names[0] if service_names else key
        binary_path = cls.find_binary(spec.get("binaries", []), spec.get("binary_globs_win"))
        installed = False
        version = ""
        running = False
        matched_pkg = None

        if os_name == "linux":
            check_pkgs: List[str] = []
            if spec.get("apt_check_pkg"):
                check_pkgs.append(spec["apt_check_pkg"])
            elif spec.get("apt_pkg"):
                check_pkgs.append(spec["apt_pkg"].split()[0])
            check_pkgs.extend(spec.get("apt_alt_pkgs", []))

            if shutil.which("dpkg-query"):
                for cp in check_pkgs:
                    rc, out, _ = await cls.run_shell(f"dpkg-query -W -f='${{Status}}\\t${{Version}}' {cp} 2>/dev/null", timeout=5.0)
                    if rc == 0 and "install ok installed" in out:
                        installed = True
                        matched_pkg = cp
                        parts = out.split("\t", 1)
                        version = parts[1].strip() if len(parts) > 1 else ""
                        break
            elif shutil.which("rpm"):
                rpm_candidates = [spec.get("dnf_check_pkg") or (spec.get("dnf_pkg", "").split()[0])] + spec.get("apt_alt_pkgs", [])
                for cp in [c for c in rpm_candidates if c]:
                    rc, out, _ = await cls.run_shell(f"rpm -q --qf '%{{VERSION}}-%{{RELEASE}}' {cp} 2>/dev/null", timeout=5.0)
                    if rc == 0 and out:
                        installed = True
                        matched_pkg = cp
                        version = out.splitlines()[0].strip()
                        break
            elif shutil.which("pacman"):
                pac_pkg = spec.get("pacman_pkg", key).split()[0]
                rc, out, _ = await cls.run_shell(f"pacman -Q {pac_pkg} 2>/dev/null", timeout=5.0)
                if rc == 0 and out:
                    installed = True
                    matched_pkg = pac_pkg
                    parts = out.split()
                    version = parts[1] if len(parts) > 1 else ""

            # Fallback to binary lookup (e.g., nvm node, rustup, manual tarballs, official php8.x-fpm)
            if not installed and binary_path:
                installed = True

            if installed and not version and binary_path:
                _, vout, verr = await cls.run_shell(f'"{binary_path}" --version 2>&1 || "{binary_path}" -v 2>&1', timeout=4.0)
                first_line = (vout or verr).splitlines()[0] if (vout or verr) else ""
                if first_line:
                    version = first_line[:48]

            # Check systemd service active state across candidates
            for cand in service_names:
                rc_act, out_act, _ = await cls.run_shell(f"systemctl is-active {cand} 2>/dev/null", timeout=4.0)
                if rc_act == 0 and out_act.strip() == "active":
                    running = True
                    active_service = cand
                    break
                rc_unit, _, _ = await cls.run_shell(f"systemctl status {cand} 2>/dev/null | head -n 1", timeout=4.0)
                if rc_unit in (0, 3) and active_service == service_names[0]:
                    active_service = cand

            if installed and not running and binary_path and not spec.get("serverless"):
                bin_base = os.path.basename(binary_path)
                rc_pg, _, _ = await cls.run_shell(f"pgrep -x {bin_base} >/dev/null 2>&1", timeout=3.0)
                if rc_pg == 0:
                    running = True

        elif os_name == "darwin":
            brew_pkg = spec.get("brew_pkg")
            brew_bin = shutil.which("brew") or (
                "/opt/homebrew/bin/brew" if os.path.isfile("/opt/homebrew/bin/brew")
                else ("/usr/local/bin/brew" if os.path.isfile("/usr/local/bin/brew") else None)
            )
            if brew_pkg and brew_bin:
                cask_flag = "--cask " if spec.get("brew_cask") else ""
                rc, out, _ = await cls.run_shell(f"brew list {cask_flag}--versions {brew_pkg} 2>/dev/null", timeout=8.0)
                if rc == 0 and out:
                    installed = True
                    parts = out.split()
                    version = parts[1] if len(parts) > 1 else ""
                if installed and not spec.get("serverless") and not spec.get("brew_cask"):
                    _, sout, _ = await cls.run_shell(f"brew services info {brew_pkg} --json 2>/dev/null", timeout=6.0)
                    if '"running": true' in sout or '"status": "started"' in sout:
                        running = True
            if not installed and binary_path:
                installed = True

        elif os_name == "windows":
            for svc in service_names:
                ps = await cls.run_exec(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     f"Get-Service -Name '{svc}' -ErrorAction SilentlyContinue | Select-Object -Property Name, Status | ConvertTo-Json"],
                    timeout=5.0,
                )
                if ps["success"] and ps["stdout"]:
                    try:
                        data = json.loads(ps["stdout"])
                        if isinstance(data, list):
                            data = data[0]
                        st_val = str(data.get("Status", "")).lower()
                        installed = True
                        active_service = svc
                        running = "running" in st_val or st_val == "4"
                        break
                    except Exception:
                        pass
            if not running and spec.get("binaries"):
                proc_names = ",".join(f"'{os.path.splitext(b)[0]}'" for b in spec["binaries"])
                ps_proc = await cls.run_exec(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     f"Get-Process -Name {proc_names} -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty ProcessName"],
                    timeout=4.0,
                )
                if ps_proc["success"] and ps_proc["stdout"]:
                    installed = True
                    running = True
            if not installed and binary_path:
                installed = True
            if not installed and shutil.which("winget") and spec.get("winget_id"):
                w_res = await cls.run_exec(["winget", "list", "--id", spec["winget_id"], "-e"], timeout=8.0)
                if w_res["success"] and spec["winget_id"].lower() in w_res["stdout"].lower():
                    installed = True

        # Special built-in check for sqlite3 (Python includes sqlite3 runtime, CLI may also be installed)
        if key == "sqlite" and not installed:
            installed = bool(binary_path)

        install_cmd, uninstall_cmd, manager = cls._build_commands(spec, os_name, active_service, matched_pkg)
        return {
            "name": name,
            "system_name": active_service,
            "installed": installed,
            "running": running,
            "is_active": running,
            "status": "running" if running else "stopped",
            "version": version,
            "binary_path": binary_path,
            "install_command": install_cmd,
            "uninstall_command": uninstall_cmd,
            "manager": manager,
            "os_supported": True,
        }

    @classmethod
    async def install_package(cls, name: str, version: Optional[str] = None) -> Dict[str, Any]:
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        if not spec:
            return {"success": False, "requires_terminal": False, "message": f"No native installer recipe defined for '{name}'."}

        os_name = get_os_type()
        info = await cls.detect_package(key)
        active_service = info["system_name"]
        install_cmd, _, manager = cls._build_commands(spec, os_name, active_service)
        if not install_cmd:
            return {"success": False, "requires_terminal": False, "message": f"Native installer not available for {name} on {os_name}."}

        if spec.get("npm_global_pkg"):
            npm_bin = cls.find_binary(["npm", "npm.cmd"])
            if not npm_bin:
                return {"success": False, "requires_terminal": False, "message": "Node.js / npm is required to install this package globally."}
            res = await cls.run_privileged(install_cmd, display_cmd=install_cmd)
            after = await cls.detect_package(key)
            res["installed"] = after["installed"] or res.get("success", False)
            res["version"] = after["version"]
            res["manager"] = "npm"
            return res

        if os_name == "linux":
            if shutil.which("apt-get") and spec.get("apt_pkg"):
                pkg = spec.get("apt_pkg", "")
                inner_cmd = f"DEBIAN_FRONTEND=noninteractive apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y {pkg}"
            elif shutil.which("dnf") and spec.get("dnf_pkg"):
                pkg = spec.get("dnf_pkg", "")
                inner_cmd = f"dnf install -y {pkg}"
            elif shutil.which("pacman") and spec.get("pacman_pkg"):
                pkg = spec.get("pacman_pkg", "")
                inner_cmd = f"pacman -Sy --noconfirm {pkg}"
            elif spec.get("linux_install_cmd"):
                inner_cmd = spec["linux_install_cmd"]
            else:
                inner_cmd = install_cmd.replace("sudo ", "")

            if not spec.get("serverless") and spec.get("service_names"):
                svc = spec["service_names"][0]
                inner_cmd += f" && (systemctl enable --now {svc} 2>/dev/null || true)"

            res = await cls.run_privileged(inner_cmd, display_cmd=install_cmd)
        elif os_name == "darwin":
            brew_bin = shutil.which("brew") or (
                "/opt/homebrew/bin/brew" if os.path.isfile("/opt/homebrew/bin/brew")
                else ("/usr/local/bin/brew" if os.path.isfile("/usr/local/bin/brew") else None)
            )
            if not brew_bin:
                return {
                    "success": False,
                    "requires_terminal": True,
                    "command": '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" && ' + install_cmd,
                    "message": "Homebrew is not installed on macOS. Install Homebrew and run the command in Terminal.",
                }
            brew_pkg = spec.get("brew_pkg", "")
            inner_cmd = install_cmd.replace("brew ", f'HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 "{brew_bin}" ')
            if not spec.get("serverless") and not spec.get("brew_cask") and brew_pkg:
                inner_cmd += f' && ("{brew_bin}" services start {brew_pkg} 2>/dev/null || true)'
            res = await cls.run_privileged(inner_cmd, display_cmd=install_cmd)
        else:
            res = await cls.run_privileged(install_cmd, display_cmd=install_cmd)

        after = await cls.detect_package(key)
        res["installed"] = after["installed"]
        res["version"] = after["version"]
        res["manager"] = manager
        if res["success"] and not after["installed"]:
            res["installed"] = True
        return res

    @classmethod
    async def uninstall_package(cls, name: str) -> Dict[str, Any]:
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        if not spec:
            return {"success": False, "requires_terminal": False, "message": f"No native uninstaller recipe defined for '{name}'."}

        os_name = get_os_type()
        info = await cls.detect_package(key)
        active_service = info["system_name"]

        # Find which apt/dnf package is actually installed if alternatives exist
        pkg_override = None
        if os_name == "linux" and shutil.which("dpkg-query"):
            candidates = []
            if spec.get("apt_pkg"):
                candidates.extend(spec["apt_pkg"].split())
            candidates.extend(spec.get("apt_alt_pkgs", []))
            installed_pkgs = []
            for cp in candidates:
                rc, out, _ = await cls.run_shell(f"dpkg-query -W -f='${{Status}}' {cp} 2>/dev/null", timeout=4.0)
                if rc == 0 and "install ok installed" in out:
                    installed_pkgs.append(cp)
            if installed_pkgs:
                pkg_override = " ".join(installed_pkgs)

        _, uninstall_cmd, manager = cls._build_commands(spec, os_name, active_service, pkg_override)
        if not uninstall_cmd:
            return {"success": False, "requires_terminal": False, "message": f"Native uninstaller not available for {name} on {os_name}."}

        if spec.get("npm_global_pkg"):
            res = await cls.run_privileged(uninstall_cmd, display_cmd=uninstall_cmd)
            after = await cls.detect_package(key)
            res["installed"] = after["installed"]
            res["manager"] = "npm"
            return res

        if os_name == "linux":
            if shutil.which("apt-get") and (pkg_override or spec.get("apt_pkg")):
                pkg = pkg_override or spec.get("apt_pkg", "")
                inner_cmd = (
                    f"systemctl stop {active_service} 2>/dev/null || true; "
                    f"systemctl disable {active_service} 2>/dev/null || true; "
                    f"DEBIAN_FRONTEND=noninteractive apt-get remove --purge -y {pkg} && "
                    f"DEBIAN_FRONTEND=noninteractive apt-get autoremove -y"
                )
            elif shutil.which("dnf") and (pkg_override or spec.get("dnf_pkg")):
                pkg = pkg_override or spec.get("dnf_pkg", "")
                inner_cmd = f"systemctl stop {active_service} 2>/dev/null || true; dnf remove -y {pkg}"
            elif shutil.which("pacman") and (pkg_override or spec.get("pacman_pkg")):
                pkg = pkg_override or spec.get("pacman_pkg", "")
                inner_cmd = f"systemctl stop {active_service} 2>/dev/null || true; pacman -Rns --noconfirm {pkg}"
            elif spec.get("linux_uninstall_cmd"):
                inner_cmd = spec["linux_uninstall_cmd"]
            else:
                inner_cmd = uninstall_cmd.replace("sudo ", "")
            res = await cls.run_privileged(inner_cmd, display_cmd=uninstall_cmd)
        elif os_name == "windows":
            inner_cmd = (
                f"Stop-Service -Name '{active_service}' -Force -ErrorAction SilentlyContinue; {uninstall_cmd}"
                if not spec.get("serverless")
                else uninstall_cmd
            )
            res = await cls.run_privileged(inner_cmd, display_cmd=uninstall_cmd)
        else:
            res = await cls.run_privileged(uninstall_cmd, display_cmd=uninstall_cmd)

        after = await cls.detect_package(key)
        res["installed"] = after["installed"]
        res["manager"] = manager
        return res

    @classmethod
    async def control_service(cls, name: str, action: str) -> Dict[str, Any]:
        if action not in ("start", "stop", "restart"):
            return {"success": False, "requires_terminal": False, "message": f"Unsupported action: {action}"}
        key = name.lower()
        os_name = get_os_type()
        info = await cls.detect_package(key)
        if not info.get("installed"):
            return {"success": False, "requires_terminal": False, "message": f"Native package {name} is not installed."}

        svc = info["system_name"]
        if os_name == "linux":
            inner_cmd = f"systemctl {action} {svc}"
            return await cls.run_privileged(inner_cmd, display_cmd=f"sudo systemctl {action} {svc}", timeout=30.0)
        if os_name == "darwin":
            spec = PACKAGE_CATALOG.get(key, {})
            brew_pkg = spec.get("brew_pkg", svc)
            inner_cmd = f"brew services {action} {brew_pkg}"
            return await cls.run_privileged(inner_cmd, display_cmd=inner_cmd, timeout=30.0)
        if os_name == "windows":
            ps_verb = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[action]
            inner_cmd = f"{ps_verb} -Name '{svc}'"
            return await cls.run_privileged(inner_cmd, display_cmd=f'powershell -Command "{inner_cmd}"', timeout=30.0)
        return {"success": False, "requires_terminal": False, "message": f"Unsupported OS: {os_name}"}

    @classmethod
    async def get_service_logs(cls, name: str, lines: int = 80) -> str:
        info = await cls.detect_package(name.lower())
        svc = info.get("system_name") or name.lower()
        os_name = get_os_type()
        if os_name == "linux":
            if shutil.which("journalctl"):
                rc, out, err = await cls.run_shell(f"journalctl -u {svc} -n {int(lines)} --no-pager 2>&1", timeout=6.0)
                if out:
                    return out
                if err:
                    return err
            return f"[system] No journalctl entries readable for {svc}."
        if os_name == "darwin":
            _, out, _ = await cls.run_shell(f"tail -n {int(lines)} /opt/homebrew/var/log/{svc}/*.log /usr/local/var/log/{svc}/*.log 2>/dev/null", timeout=5.0)
            return out or f"[macOS] No Homebrew logs found for {svc}."
        if os_name == "windows":
            res = await cls.run_exec(
                ["powershell", "-NoProfile", "-Command",
                 f"Get-EventLog -LogName Application -Source '*{svc}*' -Newest {int(lines)} -ErrorAction SilentlyContinue | Format-Table -AutoSize | Out-String"],
                timeout=6.0,
            )
            return res["stdout"] or f"[Windows] No Application EventLog entries for {svc}."
        return "Logs unavailable on this platform."
