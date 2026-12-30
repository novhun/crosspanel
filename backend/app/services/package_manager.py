import asyncio
import ctypes
import datetime
import glob
import json
import os
import platform
import re
import shutil
import signal
import ssl
import subprocess
import tempfile
import time
import urllib.request
from urllib.parse import urljoin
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
        "portable_win": True,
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
        "portable_win": True,
        "service_names": ["apache2", "httpd", "Apache2.4"],
        "binaries": ["apache2", "httpd", "httpd.exe"],
        "binary_globs_win": [r"C:\laragon\bin\apache\*\bin\httpd.exe", r"C:\Apache24\bin\httpd.exe", r"C:\Apache*\bin\httpd.exe"],
        "default_port": 8081,
    },
    "php-fpm": {
        "display_name": "PHP-FPM",
        "kind": "service",
        "apt_pkg": "php-fpm",
        "dnf_pkg": "php-fpm",
        "pacman_pkg": "php-fpm",
        "brew_pkg": "php",
        "winget_id": "PHP.PHP.8.3",
        "choco_pkg": "php",
        "portable_win": True,
        "service_names": ["php8.4-fpm", "php8.3-fpm", "php8.2-fpm", "php8.1-fpm", "php-fpm", "php"],
        "binaries": ["php-fpm8.4", "php-fpm8.3", "php-fpm8.2", "php-fpm8.1", "php-fpm", "php", "php-cgi.exe", "php.exe"],
        "binary_globs_win": [r"C:\laragon\bin\php\*\php-cgi.exe", r"C:\php*\php-cgi.exe", r"C:\tools\php*\php-cgi.exe", r"C:\tools\php*\php.exe"],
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
        "portable_win": True,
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
        "portable_win": True,
        "service_names": ["mysql", "mysqld", "MySQL80"],
        "binaries": ["mysqld", "mysql", "mysqld.exe"],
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
        "winget_id": "PostgreSQL.PostgreSQL.17",
        "choco_pkg": "postgresql",
        "portable_win": True,
        "service_names": ["postgresql", "postgresql@16", "postgresql-x64-18", "postgresql-x64-17", "postgresql-x64-16", "postgresql-x64-15"],
        "binaries": ["postgres", "psql", "pg_ctl", "postgres.exe", "pg_ctl.exe", "psql.exe"],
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
        "portable_win": True,
        "service_names": ["redis-server", "redis", "Redis"],
        "binaries": ["redis-server", "redis-cli", "redis-server.exe", "redis-cli.exe"],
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
        "portable_win": True,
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
        "portable_win": True,
        "service_names": ["memcached"],
        "binaries": ["memcached", "memcached.exe"],
        "binary_globs_win": [r"C:\memcached\memcached.exe", r"C:\Program Files\memcached\memcached.exe"],
        "default_port": 11211,
    },
    "supervisor": {
        "display_name": "Supervisor",
        "kind": "service",
        "apt_pkg": "supervisor",
        "dnf_pkg": "supervisor",
        "pacman_pkg": "supervisor",
        "brew_pkg": "supervisor",
        "portable_win": True,
        "service_names": ["supervisor", "supervisord"],
        "binaries": ["supervisord", "supervisorctl", "supervisord.exe"],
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
        "portable_win": True,
        "service_names": [],
        "binaries": ["node", "node.exe"],
        "binary_globs_win": [
            r"C:\Program Files\nodejs\node.exe",
            r"C:\Users\*\AppData\Local\Programs\nodejs\node.exe",
        ],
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
        "portable_win": True,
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
        "linux_install_cmd": (
            "(if command -v apt-get >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y curl ca-certificates zlib1g libicu-dev >/dev/null 2>&1 || true; "
            "elif command -v dnf >/dev/null 2>&1; then dnf install -y curl ca-certificates libicu zlib >/dev/null 2>&1 || true; fi) && "
            "curl -fsSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh && "
            "chmod +x /tmp/dotnet-install.sh && "
            "bash /tmp/dotnet-install.sh --channel 8.0 --install-dir /usr/share/dotnet && "
            "ln -sf /usr/share/dotnet/dotnet /usr/local/bin/dotnet && "
            "printf 'export DOTNET_ROOT=/usr/share/dotnet\\nexport PATH=\"$PATH:/usr/share/dotnet\"\\n' > /etc/profile.d/dotnet.sh && "
            "rm -f /tmp/dotnet-install.sh && /usr/local/bin/dotnet --version"
        ),
        "linux_uninstall_cmd": "rm -rf /usr/share/dotnet /usr/local/bin/dotnet /etc/profile.d/dotnet.sh && (apt-get remove --purge -y 'dotnet-sdk-*' 2>/dev/null || true)",
        "brew_pkg": "dotnet",
        "winget_id": "Microsoft.DotNet.SDK.8",
        "choco_pkg": "dotnet-sdk",
        "service_names": [],
        "binaries": ["dotnet", "dotnet.exe"],
        "binary_globs_win": [r"C:\Program Files\dotnet\dotnet.exe"],
        "default_port": 5000,
        "serverless": True,
    },
    "flutter": {
        "display_name": "Flutter SDK",
        "kind": "runtime",
        "linux_install_cmd": (
            "(if command -v apt-get >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y git curl unzip xz-utils zip libglu1-mesa >/dev/null 2>&1 || true; "
            "elif command -v dnf >/dev/null 2>&1; then dnf install -y git curl unzip xz zip mesa-libGLU >/dev/null 2>&1 || true; fi) && "
            "rm -rf /opt/flutter && "
            "git clone --depth 1 -b stable https://github.com/flutter/flutter.git /opt/flutter && "
            "git config --global --add safe.directory /opt/flutter && "
            "ln -sf /opt/flutter/bin/flutter /usr/local/bin/flutter && "
            "ln -sf /opt/flutter/bin/dart /usr/local/bin/dart && "
            "printf 'export PATH=\"$PATH:/opt/flutter/bin\"\\n' > /etc/profile.d/flutter.sh && "
            "FLUTTER_SUPPRESS_ANALYTICS=true /opt/flutter/bin/flutter --version --suppress-analytics"
        ),
        "linux_uninstall_cmd": "rm -rf /opt/flutter /usr/local/bin/flutter /usr/local/bin/dart /etc/profile.d/flutter.sh",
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
        "portable_win": True,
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
        "portable_win": True,
        "service_names": [],
        "binaries": ["deno", "deno.exe"],
        "binary_globs_win": [r"C:\Users\*\.deno\bin\deno.exe"],
        "default_port": 8000,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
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
        "portable_win": True,
        "service_names": ["gitea"],
        "binaries": ["gitea", "gitea.exe"],
        "default_port": 3000,
    },
    "pm2": {
        "display_name": "PM2",
        "kind": "tool",
        "npm_global_pkg": "pm2",
        "service_names": [],
        "binaries": ["pm2.cmd", "pm2"],
        "binary_globs_win": [r"C:\Users\*\AppData\Roaming\npm\pm2.cmd"],
        "default_port": 9615,
        "serverless": True,
    },
    "n8n": {
        "display_name": "n8n",
        "kind": "app",
        "npm_global_pkg": "n8n",
        "service_names": [],
        "binaries": ["n8n.cmd", "n8n"],
        "binary_globs_win": [r"C:\Users\*\AppData\Roaming\npm\n8n.cmd"],
        "default_port": 5678,
        "serverless": True,
    },
    "kotlin": {
        "display_name": "Kotlin",
        "kind": "runtime",
        "linux_install_cmd": (
            "(if command -v apt-get >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y curl unzip zip >/dev/null 2>&1 || true; fi) && "
            "KVER=$(curl -fsSL https://api.github.com/repos/JetBrains/kotlin/releases/latest | grep -oE '\"tag_name\": \"v[^\"]+\"' | cut -d'\"' -f4 | sed 's/^v//') && "
            "KVER=${KVER:-2.1.0} && "
            "curl -fsSL \"https://github.com/JetBrains/kotlin/releases/download/v${KVER}/kotlin-compiler-${KVER}.zip\" -o /tmp/kotlin.zip && "
            "rm -rf /opt/kotlinc && unzip -q /tmp/kotlin.zip -d /opt && rm -f /tmp/kotlin.zip && "
            "ln -sf /opt/kotlinc/bin/kotlinc /usr/local/bin/kotlinc && ln -sf /opt/kotlinc/bin/kotlin /usr/local/bin/kotlin"
        ),
        "linux_uninstall_cmd": "rm -rf /opt/kotlinc /usr/local/bin/kotlinc /usr/local/bin/kotlin",
        "pacman_pkg": "kotlin",
        "brew_pkg": "kotlin",
        "choco_pkg": "kotlinc",
        "service_names": [],
        "binaries": ["kotlinc", "kotlin", "kotlinc.bat", "kotlin.bat"],
        "binary_globs_win": [r"C:\ProgramData\chocolatey\lib\kotlinc\tools\kotlinc\bin\kotlinc.bat"],
        "default_port": 8080,
        "serverless": True,
    },
    "dart": {
        "display_name": "Dart SDK",
        "kind": "runtime",
        "linux_install_cmd": (
            "ARCH=$(uname -m | sed 's/x86_64/x64/;s/aarch64/arm64/') && "
            "curl -fsSL \"https://storage.googleapis.com/dart-archive/channels/stable/release/latest/sdk/dartsdk-linux-${ARCH}-release.zip\" -o /tmp/dartsdk.zip && "
            "rm -rf /opt/dart-sdk && unzip -q /tmp/dartsdk.zip -d /opt && rm -f /tmp/dartsdk.zip && "
            "ln -sf /opt/dart-sdk/bin/dart /usr/local/bin/dart"
        ),
        "linux_uninstall_cmd": "rm -rf /opt/dart-sdk /usr/local/bin/dart",
        "pacman_pkg": "dart",
        "brew_tap": "dart-lang/dart",
        "brew_pkg": "dart",
        "choco_pkg": "dart-sdk",
        "service_names": [],
        "binaries": ["dart", "dart.exe"],
        "binary_globs_win": [
            r"C:\tools\dart-sdk\bin\dart.exe",
            r"C:\src\flutter\bin\dart.bat",
            r"C:\flutter\bin\dart.bat",
        ],
        "default_port": 8080,
        "serverless": True,
    },
    "elixir": {
        "display_name": "Elixir",
        "kind": "runtime",
        "apt_pkg": "elixir erlang",
        "apt_check_pkg": "elixir",
        "dnf_pkg": "elixir erlang",
        "dnf_check_pkg": "elixir",
        "pacman_pkg": "elixir",
        "brew_pkg": "elixir",
        "winget_id": "ElixirLang.Elixir",
        "choco_pkg": "elixir",
        "service_names": [],
        "binaries": ["elixir", "mix", "elixir.bat", "mix.bat"],
        "binary_globs_win": [r"C:\Program Files (x86)\Elixir\bin\elixir.bat", r"C:\ProgramData\chocolatey\bin\elixir.bat"],
        "default_port": 4000,
        "serverless": True,
    },
    "swift": {
        "display_name": "Swift",
        "kind": "runtime",
        "linux_install_cmd": "curl -fsSL https://download.swift.org/swiftly/linux/swiftly-install.sh | bash -s -- -y && ~/.local/share/swiftly/bin/swiftly install latest",
        "linux_uninstall_cmd": "rm -rf ~/.local/share/swiftly",
        "dnf_pkg": "swift-lang",
        "pacman_pkg": "swift-bin",
        "brew_pkg": "swift",
        "winget_id": "Swift.Toolchain",
        "service_names": [],
        "binaries": ["swift", "swift.exe"],
        "binary_globs_win": [r"C:\Library\Developer\Toolchains\*\usr\bin\swift.exe"],
        "default_port": 8080,
        "serverless": True,
    },
    "cpp": {
        "display_name": "C++ (CMake)",
        "kind": "runtime",
        "apt_pkg": "build-essential cmake",
        "apt_check_pkg": "cmake",
        "dnf_pkg": "gcc-c++ cmake make",
        "dnf_check_pkg": "cmake",
        "pacman_pkg": "base-devel cmake",
        "brew_pkg": "cmake",
        "winget_id": "Kitware.CMake",
        "choco_pkg": "cmake",
        "service_names": [],
        "binaries": ["cmake", "g++", "clang++", "cmake.exe"],
        "binary_globs_win": [r"C:\Program Files\CMake\bin\cmake.exe"],
        "default_port": 8080,
        "serverless": True,
    },
}

MULTI_VERSION_PROGRAMS = {
    "nodejs",
    "python",
    "php-fpm",
    "golang",
    "rust",
    "dotnet",
    "flutter",
    "java",
    "kotlin",
    "dart",
    "ruby",
    "elixir",
    "swift",
    "cpp",
    "bun",
    "deno",
    "postgresql",
    "mysql",
    "mariadb",
    "redis",
    "mongodb",
    "nginx",
    "apache",
    "caddy",
    "traefik",
    "rabbitmq",
    "memcached",
    "sqlite",
    "pm2",
}

_BREW_FORMULA_PREFIXES: Dict[str, Tuple[str, ...]] = {
    "nodejs": ("node",),
    "python": ("python",),
    "php-fpm": ("php",),
    "java": ("openjdk",),
    "postgresql": ("postgresql",),
    "mysql": ("mysql",),
    "mariadb": ("mariadb",),
    "golang": ("go",),
    "ruby": ("ruby",),
    "dotnet": ("dotnet",),
    "redis": ("redis",),
}


def normalize_version_slot(version: Optional[str]) -> str:
    """Normalize labels like '22 LTS', '8.4 LTS', 'v3.12.1' -> clean slot string."""
    raw = (version or "").strip()
    if not raw or raw.lower() == "latest":
        return ""
    raw = re.sub(r"\s*\bLTS\b", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"^v(?=\d)", "", raw, flags=re.IGNORECASE)
    return raw


class PackageManagerService:
    _brew_list_cache: Tuple[float, Dict[str, str]] = (0.0, {})
    DEFAULT_INSTALL_TIMEOUT: float = 1200.0
    HEARTBEAT_INTERVAL: float = 30.0

    @classmethod
    def _software_roots_registry_path(cls) -> str:
        return os.path.join(settings.DATA_DIR, "software_roots.json")

    @classmethod
    def _load_software_roots(cls) -> Dict[str, str]:
        p = cls._software_roots_registry_path()
        if os.path.isfile(p):
            try:
                data = json.loads(open(p, "r", encoding="utf-8").read())
                if isinstance(data, dict):
                    return {str(k).lower(): str(v) for k, v in data.items() if v}
            except Exception:
                pass
        return {}

    @classmethod
    def _save_software_root(cls, key: str, root_path: str) -> None:
        if not key or not root_path:
            return
        data = cls._load_software_roots()
        data[key.lower()] = os.path.abspath(root_path)
        try:
            os.makedirs(settings.DATA_DIR, exist_ok=True)
            with open(cls._software_roots_registry_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    @classmethod
    def software_root(cls, override_path: Optional[str] = None, service_key: Optional[str] = None) -> str:
        from app.services.storage_service import StorageService
        if override_path and override_path.strip():
            return StorageService.get_software_root(override_path)
        if service_key:
            recorded = cls._load_software_roots().get(service_key.lower())
            if recorded and os.path.isdir(recorded):
                return recorded
        return StorageService.get_software_root()

    @classmethod
    def _all_software_roots(cls) -> List[str]:
        roots: List[str] = []
        seen = set()
        candidates = [cls.software_root(), os.path.abspath(settings.DATA_DIR), *cls._load_software_roots().values()]
        for c in candidates:
            if not c:
                continue
            ab = os.path.abspath(c)
            k = ab.lower() if os.name == "nt" else ab
            if k not in seen and os.path.isdir(ab):
                seen.add(k)
                roots.append(ab)
        return roots

    @classmethod
    def managed_services_dir(cls, storage_path: Optional[str] = None) -> str:
        path = os.path.join(cls.software_root(storage_path), "services")
        os.makedirs(path, exist_ok=True)
        return path

    @classmethod
    def managed_versions_dir(cls, key: Optional[str] = None, storage_path: Optional[str] = None) -> str:
        base = os.path.join(cls.software_root(storage_path, service_key=key), "versions")
        path = os.path.join(base, key.lower()) if key else base
        os.makedirs(path, exist_ok=True)
        return path

    @classmethod
    def _default_versions_path(cls) -> str:
        return os.path.join(cls.managed_versions_dir(), "defaults.json")

    @classmethod
    def _load_default_versions(cls) -> Dict[str, str]:
        p = cls._default_versions_path()
        if os.path.isfile(p):
            try:
                data = json.loads(open(p, "r", encoding="utf-8").read())
                if isinstance(data, dict):
                    return {str(k).lower(): str(v) for k, v in data.items() if v}
            except Exception:
                pass
        return {}

    @classmethod
    def _save_default_version(cls, key: str, version: str) -> None:
        data = cls._load_default_versions()
        data[key.lower()] = version
        try:
            with open(cls._default_versions_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    @classmethod
    def _find_brew_bin(cls) -> Optional[str]:
        return shutil.which("brew") or (
            "/opt/homebrew/bin/brew"
            if os.path.isfile("/opt/homebrew/bin/brew")
            else ("/usr/local/bin/brew" if os.path.isfile("/usr/local/bin/brew") else None)
        )

    @classmethod
    async def _get_brew_installed_map(cls, force: bool = False) -> Dict[str, str]:
        now = time.monotonic()
        ts, cached = cls._brew_list_cache
        if not force and cached and (now - ts) < 10.0:
            return cached
        brew_bin = cls._find_brew_bin()
        if not brew_bin:
            return {}
        rc, out, _ = await cls.run_shell(f'"{brew_bin}" list --versions 2>/dev/null', timeout=8.0)
        mapping: Dict[str, str] = {}
        if rc == 0 and out:
            for line in out.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    mapping[parts[0]] = parts[-1]
        cls._brew_list_cache = (now, mapping)
        return mapping

    @classmethod
    def _resolve_versioned_brew_formula(cls, key: str, version: Optional[str], default_pkg: str) -> str:
        slot = normalize_version_slot(version)
        if not slot or not default_pkg:
            return default_pkg
        m_maj = re.match(r"^(\d+)", slot)
        m_min = re.match(r"^(\d+\.\d+)", slot)
        if key == "nodejs" and m_maj:
            return f"node@{m_maj.group(1)}"
        if key == "python" and m_min:
            return f"python@{m_min.group(1)}"
        if key == "php-fpm" and m_min:
            return f"php@{m_min.group(1)}"
        if key == "java" and m_maj:
            return f"openjdk@{m_maj.group(1)}"
        if key == "postgresql" and m_maj:
            return f"postgresql@{m_maj.group(1)}"
        if key == "mysql" and m_min:
            return f"mysql@{m_min.group(1)}"
        if key == "mariadb" and m_min:
            return f"mariadb@{m_min.group(1)}"
        if key == "golang" and m_min:
            return f"go@{m_min.group(1)}"
        if key == "ruby" and m_min:
            return f"ruby@{m_min.group(1)}"
        if key == "dotnet" and m_maj:
            return "dotnet" if int(m_maj.group(1)) >= 9 else f"dotnet@{m_maj.group(1)}"
        if key == "redis" and m_min and m_min.group(1) == "6.2":
            return "redis@6.2"
        return default_pkg

    @classmethod
    def _resolve_versioned_apt_pkg(cls, key: str, version: Optional[str], default_pkg: str) -> str:
        slot = normalize_version_slot(version)
        if not slot or not default_pkg:
            return default_pkg
        m_maj = re.match(r"^(\d+)", slot)
        m_min = re.match(r"^(\d+\.\d+)", slot)
        if key == "php-fpm" and m_min:
            return f"php{m_min.group(1)}-fpm php{m_min.group(1)}-cli"
        if key == "python" and m_min:
            return f"python{m_min.group(1)} python{m_min.group(1)}-venv"
        if key == "java" and m_maj:
            return f"openjdk-{m_maj.group(1)}-jdk"
        if key == "postgresql" and m_maj:
            return f"postgresql-{m_maj.group(1)}"
        return default_pkg

    @classmethod
    def _resolve_versioned_winget_id(cls, key: str, version: Optional[str], default_wid: str) -> str:
        slot = normalize_version_slot(version)
        if not slot or not default_wid:
            return default_wid
        m_maj = re.match(r"^(\d+)", slot)
        m_min = re.match(r"^(\d+\.\d+)", slot)
        if key == "php-fpm" and m_min:
            return f"PHP.PHP.{m_min.group(1)}"
        if key == "python" and m_min:
            return f"Python.Python.{m_min.group(1)}"
        if key == "postgresql" and m_maj:
            return f"PostgreSQL.PostgreSQL.{m_maj.group(1)}"
        if key == "dotnet" and m_maj:
            return f"Microsoft.DotNet.SDK.{m_maj.group(1)}"
        if key == "java" and m_maj:
            return f"EclipseAdoptium.Temurin.{m_maj.group(1)}.JDK"
        if key == "ruby" and m_min:
            return f"RubyInstallerTeam.RubyWithDevKit.{m_min.group(1)}"
        return default_wid

    @classmethod
    async def detect_installed_versions(
        cls,
        key: str,
        primary_version: str = "",
        primary_binary: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Discover all side-by-side installed native versions for a program/runtime."""
        key = key.lower()
        spec = PACKAGE_CATALOG.get(key) or {}
        os_name = get_os_type()
        found: List[Dict[str, Any]] = []
        seen_keys: set = set()

        def _add(ver: str, path: str = "", source: str = "system", formula: str = "", slot: str = "") -> None:
            clean_v = (ver or "").strip()
            if not clean_v:
                return
            norm_slot = slot or normalize_version_slot(clean_v)
            base_v = re.sub(r"_\d+$", "", clean_v).lower()
            real_p = os.path.realpath(path) if path and os.path.exists(path) else ""
            dedup_id = f"{norm_slot or base_v}|{formula or source}"
            # Merge if same version (ignoring Homebrew _N revision), same real binary, or generic system slot duplicate
            for item in found:
                item_base = re.sub(r"_\d+$", "", item["version"]).lower()
                item_real = os.path.realpath(item["path"]) if item.get("path") and os.path.exists(item["path"]) else ""
                same_binary = bool(real_p and item_real and real_p == item_real)
                same_ver = item["version"].lower() == clean_v.lower() or item_base == base_v
                same_slot_merge = (
                    bool(norm_slot)
                    and item.get("slot") == norm_slot
                    and (
                        item.get("source") == source
                        or source == "system"
                        or item.get("source") == "system"
                    )
                    and (
                        same_binary
                        or item_base == base_v
                        or item_base.startswith(f"{base_v}.")
                        or base_v.startswith(f"{item_base}.")
                    )
                )
                if same_ver or same_binary or same_slot_merge:
                    if len(base_v) > len(item_base) and base_v.startswith(f"{item_base}."):
                        item["version"] = clean_v
                    if source != "system" and item.get("source") == "system":
                        item["source"] = source
                    if path and not item.get("path"):
                        item["path"] = path
                    if formula and not item.get("formula"):
                        item["formula"] = formula
                    return
            if dedup_id in seen_keys:
                return
            seen_keys.add(dedup_id)
            found.append(
                {
                    "version": clean_v,
                    "slot": norm_slot or clean_v,
                    "mode": "native",
                    "source": source,
                    "path": path,
                    "formula": formula,
                    "active": False,
                }
            )

        # 1. CrossPanel managed side-by-side versions directory (across active + custom external storage roots)
        for sw_root in cls._all_software_roots():
            ver_root = os.path.join(sw_root, "versions", key)
            if not os.path.isdir(ver_root):
                continue
            try:
                for entry in sorted(os.listdir(ver_root), reverse=True):
                    vdir = os.path.join(ver_root, entry)
                    if not os.path.isdir(vdir):
                        continue
                    bin_hit = ""
                    for bname in spec.get("binaries", []):
                        for sub in ("", "bin", os.path.join("pgsql", "bin")):
                            cand = os.path.join(vdir, sub, bname) if sub else os.path.join(vdir, bname)
                            if os.path.isfile(cand):
                                bin_hit = cand
                                break
                        if bin_hit:
                            break
                    _add(entry, path=bin_hit or vdir, source="managed", slot=normalize_version_slot(entry))
            except OSError:
                pass

        # 2. macOS Homebrew versioned formulas (e.g. python@3.11, python@3.12, node@20, php@8.2, postgresql@16)
        if os_name == "darwin":
            brew_map = await cls._get_brew_installed_map()
            prefixes = _BREW_FORMULA_PREFIXES.get(key)
            if not prefixes and spec.get("brew_pkg") and not spec.get("brew_cask"):
                base_f = str(spec["brew_pkg"]).split("@")[0]
                prefixes = (base_f,)
            if prefixes:
                brew_opt_base = "/opt/homebrew/opt" if os.path.isdir("/opt/homebrew/opt") else "/usr/local/opt"
                for formula, fver in brew_map.items():
                    if any(formula == p or formula.startswith(f"{p}@") for p in prefixes):
                        opt_bin = os.path.join(brew_opt_base, formula, "bin")
                        bin_path = ""
                        for bname in spec.get("binaries", []):
                            cand = os.path.join(opt_bin, bname)
                            if os.path.isfile(cand):
                                bin_path = cand
                                break
                        slot = formula.split("@", 1)[1] if "@" in formula else normalize_version_slot(fver)
                        _add(fver, path=bin_path or opt_bin, source="homebrew", formula=formula, slot=slot)

        # 3. Runtime / SDK multi-version directories (fast pure-filesystem scans across OSes)
        if key == "dotnet":
            for sdk_root in (
                "/usr/share/dotnet/sdk",
                "/usr/local/share/dotnet/sdk",
                os.path.expanduser("~/.dotnet/sdk"),
                r"C:\Program Files\dotnet\sdk",
            ):
                if os.path.isdir(sdk_root):
                    try:
                        for d in sorted(os.listdir(sdk_root), reverse=True):
                            if re.match(r"^\d+\.\d+", d) and os.path.isdir(os.path.join(sdk_root, d)):
                                dotnet_exe = os.path.join(os.path.dirname(sdk_root), "dotnet.exe" if os.name == "nt" else "dotnet")
                                _add(d, path=dotnet_exe if os.path.isfile(dotnet_exe) else os.path.join(sdk_root, d), source="dotnet-sdk", slot=".".join(d.split(".")[:2]))
                    except OSError:
                        pass

        elif key == "nodejs":
            for nvm_root, src_label in (
                (os.path.expanduser("~/.nvm/versions/node"), "nvm"),
                (os.path.expanduser("~/.fnm/node-versions"), "fnm"),
                (os.path.expanduser("~/.volta/tools/image/node"), "volta"),
            ):
                if os.path.isdir(nvm_root):
                    try:
                        for d in sorted(os.listdir(nvm_root), reverse=True):
                            if re.match(r"^v?\d+", d):
                                node_p = os.path.join(nvm_root, d, "bin", "node")
                                _add(d.lstrip("v"), path=node_p if os.path.isfile(node_p) else os.path.join(nvm_root, d), source=src_label, slot=d.lstrip("v").split(".")[0])
                    except OSError:
                        pass

        elif key == "python":
            pyenv_root = os.path.expanduser("~/.pyenv/versions")
            if os.path.isdir(pyenv_root):
                try:
                    for d in sorted(os.listdir(pyenv_root), reverse=True):
                        if re.match(r"^\d+\.\d+", d):
                            py_p = os.path.join(pyenv_root, d, "bin", "python")
                            _add(d, path=py_p if os.path.isfile(py_p) else os.path.join(pyenv_root, d), source="pyenv", slot=".".join(d.split(".")[:2]))
                except OSError:
                    pass
            if os_name != "windows":
                for bin_dir in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
                    if not os.path.isdir(bin_dir):
                        continue
                    for cand in sorted(glob.glob(os.path.join(bin_dir, "python3.[0-9]*")), reverse=True):
                        bn = os.path.basename(cand)
                        m = re.fullmatch(r"python(3\.\d+)", bn)
                        if m and os.path.isfile(cand):
                            _add(m.group(1), path=cand, source="system", slot=m.group(1))
            else:
                for pat in (r"C:\Program Files\Python*", r"C:\Users\*\AppData\Local\Programs\Python\Python*"):
                    for pdir in glob.glob(pat):
                        py_exe = os.path.join(pdir, "python.exe")
                        if os.path.isfile(py_exe):
                            m = re.search(r"Python(\d)(\d+)", os.path.basename(pdir), flags=re.IGNORECASE)
                            ver_lbl = f"{m.group(1)}.{m.group(2)}" if m else os.path.basename(pdir)
                            _add(ver_lbl, path=py_exe, source="system", slot=ver_lbl)

        elif key == "php-fpm":
            if os_name == "linux":
                for cand in sorted(glob.glob("/usr/sbin/php-fpm[0-9].*") + glob.glob("/usr/bin/php[0-9].*"), reverse=True):
                    m = re.search(r"(\d+\.\d+)", os.path.basename(cand))
                    if m and os.path.isfile(cand):
                        _add(m.group(1), path=cand, source="apt", formula=f"php{m.group(1)}-fpm", slot=m.group(1))
            elif os_name == "windows":
                for pat in (r"C:\laragon\bin\php\*", r"C:\php*", r"C:\tools\php*"):
                    for pdir in glob.glob(pat):
                        if os.path.isdir(pdir):
                            m = re.search(r"(\d+\.\d+(?:\.\d+)?)", os.path.basename(pdir))
                            if m:
                                exe = os.path.join(pdir, "php.exe")
                                _add(m.group(1), path=exe if os.path.isfile(exe) else pdir, source="system", slot=".".join(m.group(1).split(".")[:2]))

        elif key == "java":
            for jvm_root in (
                "/Library/Java/JavaVirtualMachines",
                os.path.expanduser("~/Library/Java/JavaVirtualMachines"),
                "/usr/lib/jvm",
                r"C:\Program Files\Eclipse Adoptium",
                r"C:\Program Files\Java",
            ):
                if os.path.isdir(jvm_root):
                    try:
                        for d in sorted(os.listdir(jvm_root), reverse=True):
                            m = re.search(r"(\d+(?:\.\d+)*)", d)
                            full_d = os.path.join(jvm_root, d)
                            if m and os.path.isdir(full_d):
                                java_bin_cand = ""
                                for sub in (
                                    os.path.join("Contents", "Home", "bin", "java"),
                                    os.path.join("bin", "java"),
                                    os.path.join("bin", "java.exe"),
                                ):
                                    cand = os.path.join(full_d, sub)
                                    if os.path.isfile(cand):
                                        java_bin_cand = cand
                                        break
                                _add(m.group(1), path=java_bin_cand or full_d, source="jvm", slot=m.group(1).split(".")[0])
                    except OSError:
                        pass

        elif key == "postgresql":
            if os_name == "linux" and os.path.isdir("/usr/lib/postgresql"):
                try:
                    for d in sorted(os.listdir("/usr/lib/postgresql"), reverse=True):
                        if re.match(r"^\d+", d):
                            _add(d, path=f"/usr/lib/postgresql/{d}/bin/postgres", source="apt", formula=f"postgresql-{d}", slot=d)
                except OSError:
                    pass
            elif os_name == "windows":
                for pdir in glob.glob(r"C:\Program Files\PostgreSQL\*"):
                    d = os.path.basename(pdir)
                    if re.match(r"^\d+", d):
                        _add(d, path=os.path.join(pdir, "bin", "postgres.exe"), source="system", slot=d)

        elif key == "rust":
            tc_root = os.path.expanduser("~/.rustup/toolchains")
            if os.path.isdir(tc_root):
                try:
                    for d in sorted(os.listdir(tc_root), reverse=True):
                        _add(d.split("-")[0], path=os.path.join(tc_root, d, "bin", "rustc"), source="rustup", slot=d.split("-")[0])
                except OSError:
                    pass

        elif key == "flutter":
            for fl_root, src_lbl in (("/opt/flutter-versions", "managed"), (os.path.expanduser("~/fvm/versions"), "fvm")):
                if os.path.isdir(fl_root):
                    try:
                        for d in sorted(os.listdir(fl_root), reverse=True):
                            if os.path.isdir(os.path.join(fl_root, d)):
                                _add(d, path=os.path.join(fl_root, d, "bin", "flutter"), source=src_lbl, slot=d)
                    except OSError:
                        pass

        elif key == "ruby":
            rb_root = os.path.expanduser("~/.rbenv/versions")
            if os.path.isdir(rb_root):
                try:
                    for d in sorted(os.listdir(rb_root), reverse=True):
                        if re.match(r"^\d+\.\d+", d):
                            _add(d, path=os.path.join(rb_root, d, "bin", "ruby"), source="rbenv", slot=".".join(d.split(".")[:2]))
                except OSError:
                    pass

        elif key == "golang":
            go_sdk = os.path.expanduser("~/sdk")
            if os.path.isdir(go_sdk):
                try:
                    for d in sorted(os.listdir(go_sdk), reverse=True):
                        m = re.match(r"^go(\d+\.\d+(?:\.\d+)?)", d)
                        if m:
                            _add(m.group(1), path=os.path.join(go_sdk, d, "bin", "go"), source="go-sdk", slot=".".join(m.group(1).split(".")[:2]))
                except OSError:
                    pass

        # 4. Always include detected primary version if not already captured
        if primary_version:
            clean_prim = re.search(r"(\d+\.\d+(?:\.\d+)?)", primary_version)
            lbl = clean_prim.group(1) if clean_prim else primary_version[:24]
            _add(lbl, path=primary_binary or "", source="system", slot=normalize_version_slot(lbl))

        # 5. Mark active/default version
        defaults = cls._load_default_versions()
        preferred = defaults.get(key, "")
        active_marked = False
        if preferred:
            for item in found:
                if item["version"] == preferred or item["slot"] == normalize_version_slot(preferred):
                    item["active"] = True
                    active_marked = True
                    break
        if not active_marked and primary_binary:
            real_prim = os.path.realpath(primary_binary)
            for item in found:
                if item.get("path") and os.path.realpath(item["path"]) == real_prim:
                    item["active"] = True
                    active_marked = True
                    break
        if not active_marked and found:
            found[0]["active"] = True

        return found

    @classmethod
    def get_service_dir(cls, service_key: str, storage_path: Optional[str] = None) -> str:
        if storage_path and storage_path.strip():
            return os.path.join(cls.managed_services_dir(storage_path), service_key.lower())
        key_low = service_key.lower()
        recorded = cls._load_software_roots().get(key_low)
        if recorded:
            cand = os.path.join(recorded, "services", key_low)
            if os.path.isdir(cand):
                return cand
        active_cand = os.path.join(cls.managed_services_dir(), key_low)
        if os.path.isdir(active_cand):
            return active_cand
        legacy_cand = os.path.join(settings.DATA_DIR, "services", key_low)
        if os.path.isdir(legacy_cand):
            return legacy_cand
        return active_cand

    @classmethod
    def get_service_log_path(cls, service_key: str) -> str:
        log_dir = os.path.join(cls.software_root(service_key=service_key), "logs", "services")
        os.makedirs(log_dir, exist_ok=True)
        return os.path.join(log_dir, f"{service_key.lower()}.log")

    @staticmethod
    def _is_windows_admin() -> bool:
        if os.name != "nt":
            return False
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    @staticmethod
    def _find_winget() -> Optional[str]:
        if os.name != "nt":
            return None
        hit = shutil.which("winget")
        if hit:
            return hit
        local_apps = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe")
        if os.path.isfile(local_apps):
            return local_apps
        for pattern in (r"C:\Program Files\WindowsApps\Microsoft.DesktopAppInstaller*\winget.exe",):
            matches = glob.glob(pattern)
            if matches:
                return matches[0]
        return None

    @staticmethod
    def _find_choco() -> Optional[str]:
        if os.name != "nt":
            return None
        hit = shutil.which("choco")
        if hit:
            return hit
        fallback = r"C:\ProgramData\chocolatey\bin\choco.exe"
        return fallback if os.path.isfile(fallback) else None

    @staticmethod
    def _find_scoop() -> Optional[str]:
        if os.name != "nt":
            return None
        hit = shutil.which("scoop")
        if hit:
            return hit
        fallback = os.path.expanduser(r"~\scoop\shims\scoop.cmd")
        return fallback if os.path.isfile(fallback) else None

    @classmethod
    def _find_managed_binary(cls, service_key: str, names: List[str]) -> Optional[str]:
        svc_dir = cls.get_service_dir(service_key)
        if not os.path.isdir(svc_dir):
            return None
        candidate_dirs = [
            svc_dir,
            os.path.join(svc_dir, "bin"),
            os.path.join(svc_dir, "pgsql", "bin"),
        ]
        try:
            for entry in os.listdir(svc_dir):
                sub = os.path.join(svc_dir, entry)
                if os.path.isdir(sub):
                    candidate_dirs.append(sub)
                    candidate_dirs.append(os.path.join(sub, "bin"))
        except OSError:
            pass
        for folder in candidate_dirs:
            if not os.path.isdir(folder):
                continue
            for name in names:
                cand = os.path.join(folder, name)
                if os.path.isfile(cand):
                    return cand
        return None

    @staticmethod
    def _is_macos_java_stub(binary_path: str) -> bool:
        """Return True if binary_path is the macOS /usr/bin/java(c) stub without a working Java Runtime."""
        if os.name == "nt" or not binary_path:
            return False
        norm = os.path.normpath(binary_path)
        if norm not in ("/usr/bin/java", "/usr/bin/javac"):
            return False
        if platform.system().lower() != "darwin" and not os.path.isfile("/usr/libexec/java_home"):
            return False
        try:
            res = subprocess.run(
                [norm, "-version"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            combined = f"{res.stdout or ''}\n{res.stderr or ''}".lower()
            if res.returncode != 0 or "unable to locate a java runtime" in combined:
                return True
        except Exception:
            return True
        return False

    @staticmethod
    def _binary_path_matches_service(service_key: Optional[str], binary_path: str) -> bool:
        """Disambiguate shared binary names (e.g. mysqld/mysql symlinks provided by MariaDB)."""
        if not service_key or not binary_path:
            return True
        key = service_key.lower()
        if key not in ("mysql", "mariadb"):
            return True
        try:
            real_low = os.path.realpath(binary_path).lower()
        except OSError:
            real_low = binary_path.lower()
        base_low = os.path.basename(real_low)
        if key == "mysql":
            if "mariadb" in real_low or base_low.startswith("mariadb"):
                return False
        elif key == "mariadb":
            if "mariadb" not in real_low and (
                "mysql server" in real_low
                or "/cellar/mysql" in real_low
                or "/opt/mysql" in real_low
            ):
                return False
        return True

    @staticmethod
    def find_binary(names: List[str], win_globs: Optional[List[str]] = None, service_key: Optional[str] = None) -> Optional[str]:
        if service_key:
            managed_hit = PackageManagerService._find_managed_binary(service_key, names)
            if managed_hit and PackageManagerService._binary_path_matches_service(service_key, managed_hit):
                return managed_hit

        extra_dirs: List[str] = []
        priority_dirs: List[str] = []
        for sw_root in PackageManagerService._all_software_roots():
            services_root = os.path.join(sw_root, "services")
            if os.path.isdir(services_root):
                try:
                    for entry in os.listdir(services_root):
                        sub = os.path.join(services_root, entry)
                        if os.path.isdir(sub):
                            extra_dirs.extend([sub, os.path.join(sub, "bin"), os.path.join(sub, "pgsql", "bin")])
                except OSError:
                    pass
            for npm_sub in (os.path.join(sw_root, "npm", "bin"), os.path.join(sw_root, "npm"), os.path.join(sw_root, "bin")):
                if os.path.isdir(npm_sub):
                    priority_dirs.append(npm_sub)

        wants_java = (service_key or "").lower() == "java" or any(
            n.lower() in ("java", "javac", "java.exe") for n in names
        )
        if os.name != "nt":
            if wants_java:
                java_home = (os.environ.get("JAVA_HOME") or "").strip()
                if java_home:
                    priority_dirs.append(os.path.join(java_home, "bin"))
                for opt_base in ("/opt/homebrew/opt", "/usr/local/opt"):
                    priority_dirs.extend(sorted(glob.glob(os.path.join(opt_base, "openjdk@*", "bin")), reverse=True))
                    priority_dirs.append(os.path.join(opt_base, "openjdk", "bin"))
                for jvm_glob in (
                    "/Library/Java/JavaVirtualMachines/*/Contents/Home/bin",
                    os.path.expanduser("~/Library/Java/JavaVirtualMachines/*/Contents/Home/bin"),
                ):
                    priority_dirs.extend(sorted(glob.glob(jvm_glob), reverse=True))

            extra_dirs.extend([
                "/usr/sbin",
                "/sbin",
                "/usr/local/sbin",
                "/opt/homebrew/bin",
                "/opt/homebrew/sbin",
                "/opt/homebrew/opt/openjdk/bin",
                *sorted(glob.glob("/opt/homebrew/opt/openjdk@*/bin"), reverse=True),
                "/usr/local/opt/openjdk/bin",
                *sorted(glob.glob("/usr/local/opt/openjdk@*/bin"), reverse=True),
                "/opt/homebrew/opt/ruby/bin",
                "/usr/local/opt/ruby/bin",
                "/opt/homebrew/share/flutter/bin",
                "/opt/kotlinc/bin",
                "/opt/dart-sdk/bin",
                "/usr/local/share/dotnet",
                "/usr/share/dotnet",
                "/opt/flutter/bin",
                "/usr/local/flutter/bin",
                os.path.expanduser("~/.dotnet"),
                os.path.expanduser("~/.bun/bin"),
                os.path.expanduser("~/.deno/bin"),
                os.path.expanduser("~/.cargo/bin"),
                os.path.expanduser("~/.rbenv/shims"),
                os.path.expanduser("~/.asdf/shims"),
                os.path.expanduser("~/.local/share/swiftly/bin"),
                os.path.expanduser("~/development/flutter/bin"),
                os.path.expanduser("~/flutter/bin"),
                os.path.expanduser("~/fvm/default/bin"),
                os.path.expanduser("~/snap/flutter/common/flutter/bin"),
            ])
        else:
            extra_dirs.extend([
                os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps"),
                os.path.expanduser(r"~\scoop\shims"),
                os.path.expanduser(r"~\.cargo\bin"),
                os.path.expanduser(r"~\development\flutter\bin"),
                os.path.expanduser(r"~\flutter\bin"),
                os.path.expanduser(r"~\fvm\default\bin"),
                r"C:\src\flutter\bin",
                r"C:\flutter\bin",
                r"C:\tools\dart-sdk\bin",
                r"C:\Program Files\CMake\bin",
            ])
        for env_key in ("FLUTTER_HOME", "FLUTTER_ROOT"):
            val = (os.environ.get(env_key) or "").strip()
            if val:
                extra_dirs.append(os.path.join(val, "bin"))

        managed_bin = os.path.join(settings.DATA_DIR, "bin")
        local_bin = os.path.expanduser("~/.local/bin")
        raw_parts = [managed_bin, local_bin, *priority_dirs, os.environ.get("PATH", ""), *extra_dirs]
        search_dirs: List[str] = []
        seen_dirs: set = set()
        for part in raw_parts:
            if not part:
                continue
            for seg in part.split(os.pathsep):
                seg_clean = seg.strip()
                if seg_clean and seg_clean not in seen_dirs:
                    seen_dirs.add(seg_clean)
                    search_dirs.append(seg_clean)

        for name in names:
            for folder in search_dirs:
                if not os.path.isdir(folder):
                    continue
                hit = shutil.which(name, path=folder)
                if not hit:
                    continue
                if PackageManagerService._is_macos_java_stub(hit):
                    continue
                if not PackageManagerService._binary_path_matches_service(service_key, hit):
                    continue
                return hit
        if os.name == "nt":
            wg_root = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
            if os.path.isdir(wg_root):
                for name in names:
                    for pattern in (
                        os.path.join(wg_root, "*", name),
                        os.path.join(wg_root, "*", "*", name),
                        os.path.join(wg_root, "*", "*", "bin", name),
                    ):
                        matches = glob.glob(pattern)
                        for cand in matches:
                            if PackageManagerService._binary_path_matches_service(service_key, cand):
                                return cand
        if win_globs:
            for pattern in win_globs:
                matches = glob.glob(pattern)
                for cand in matches:
                    if PackageManagerService._binary_path_matches_service(service_key, cand):
                        return cand
        return None

    @staticmethod
    def _emit_log(task_id: Optional[str], message: str) -> None:
        if not task_id or not message:
            return
        try:
            from app.services.task_queue import TaskQueueManager
            TaskQueueManager.append_log(task_id, message)
        except Exception:
            pass

    @staticmethod
    def _emit_progress(task_id: Optional[str], progress: Optional[int]) -> None:
        if not task_id or progress is None:
            return
        try:
            from app.services.task_queue import TaskQueueManager
            clamped = max(0, min(100, int(progress)))
            TaskQueueManager.set_progress(task_id, clamped)
        except Exception:
            pass

    @staticmethod
    def _kill_process_tree(proc: Any) -> None:
        """Terminate the subprocess and any child processes (e.g. brew/curl/apt) to avoid orphan locks."""
        pid = getattr(proc, "pid", None)
        if not pid:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5.0,
                )
            except Exception:
                pass
            try:
                proc.kill()
            except Exception:
                pass
            return
        try:
            os.killpg(pid, signal.SIGTERM)
        except Exception:
            pass
        try:
            os.killpg(pid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    @staticmethod
    async def _read_stream_lines(
        stream: Optional[asyncio.StreamReader],
        collector: List[str],
        task_id: Optional[str] = None,
        activity: Optional[List[float]] = None,
    ) -> None:
        if stream is None:
            return
        buf = b""
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                break
            if activity is not None:
                activity[0] = time.monotonic()
            buf += chunk
            # Handle both \n and \r progress updates (e.g., winget/curl/docker)
            parts = re.split(rb"[\r\n]+", buf)
            buf = parts.pop()
            for raw_line in parts:
                text = raw_line.decode("utf-8", errors="replace").strip()
                if text:
                    collector.append(text)
                    PackageManagerService._emit_log(task_id, text)
        if buf:
            text = buf.decode("utf-8", errors="replace").strip()
            if text:
                collector.append(text)
                PackageManagerService._emit_log(task_id, text)

    @staticmethod
    async def _stream_heartbeat(
        task_id: Optional[str],
        start_ts: float,
        activity: List[float],
        timeout: float,
    ) -> None:
        """Emit periodic liveness updates in task logs during silent downloads (e.g. large Homebrew bottles)."""
        interval = PackageManagerService.HEARTBEAT_INTERVAL
        if not task_id or timeout < 60.0 or interval <= 0:
            return
        while True:
            await asyncio.sleep(interval)
            now = time.monotonic()
            if (now - activity[0]) >= (interval * 0.8):
                elapsed = int(now - start_ts)
                PackageManagerService._emit_log(
                    task_id,
                    f"[INFO] Still downloading / installing... ({elapsed}s elapsed)",
                )

    @staticmethod
    def _run_subprocess_sync_stream(
        cmd: Any,
        *,
        shell: bool = False,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: float = 180.0,
        task_id: Optional[str] = None,
    ) -> Tuple[int, str, str]:
        """Thread-safe fallback when asyncio.create_subprocess_* raises NotImplementedError (e.g. Windows SelectorEventLoop)."""
        import threading

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        popen_kwargs: Dict[str, Any] = {
            "shell": shell,
            "cwd": cwd,
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "creationflags": creationflags,
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
        out_lines: List[str] = []
        err_lines: List[str] = []
        start_ts = time.monotonic()
        activity = [start_ts]
        stop_heartbeat = threading.Event()

        def _pump(pipe, collector: List[str]) -> None:
            if pipe is None:
                return
            buf = b""
            try:
                while True:
                    chunk = pipe.read(4096)
                    if not chunk:
                        break
                    activity[0] = time.monotonic()
                    buf += chunk
                    parts = re.split(rb"[\r\n]+", buf)
                    buf = parts.pop()
                    for raw_line in parts:
                        text = raw_line.decode("utf-8", errors="replace").strip()
                        if text:
                            collector.append(text)
                            PackageManagerService._emit_log(task_id, text)
                if buf:
                    text = buf.decode("utf-8", errors="replace").strip()
                    if text:
                        collector.append(text)
                        PackageManagerService._emit_log(task_id, text)
            finally:
                try:
                    pipe.close()
                except Exception:
                    pass

        def _hb() -> None:
            interval = PackageManagerService.HEARTBEAT_INTERVAL
            if not task_id or timeout < 60.0 or interval <= 0:
                return
            while not stop_heartbeat.wait(interval):
                now = time.monotonic()
                if (now - activity[0]) >= (interval * 0.8):
                    PackageManagerService._emit_log(
                        task_id,
                        f"[INFO] Still downloading / installing... ({int(now - start_ts)}s elapsed)",
                    )

        t_out = threading.Thread(target=_pump, args=(proc.stdout, out_lines), daemon=True)
        t_err = threading.Thread(target=_pump, args=(proc.stderr, err_lines), daemon=True)
        t_hb = threading.Thread(target=_hb, daemon=True)
        t_out.start()
        t_err.start()
        t_hb.start()
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stop_heartbeat.set()
            PackageManagerService._kill_process_tree(proc)
            try:
                proc.wait(timeout=3.0)
            except Exception:
                pass
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)
            PackageManagerService._emit_log(task_id, f"[ERROR] Command timed out after {int(timeout)}s")
            return -1, "\n".join(out_lines).strip(), f"Command timed out after {int(timeout)}s"
        finally:
            stop_heartbeat.set()

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        return rc, "\n".join(out_lines).strip(), "\n".join(err_lines).strip()

    @staticmethod
    async def run_shell(
        cmd: str,
        timeout: float = 180.0,
        cwd: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Tuple[int, str, str]:
        proc = None
        hb_task: Optional[asyncio.Task[None]] = None
        out_lines: List[str] = []
        err_lines: List[str] = []
        try:
            shell_kwargs: Dict[str, Any] = {
                "cwd": cwd,
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.PIPE,
            }
            if os.name != "nt":
                shell_kwargs["start_new_session"] = True
            proc = await asyncio.create_subprocess_shell(cmd, **shell_kwargs)
            if task_id:
                start_ts = time.monotonic()
                activity = [start_ts]
                hb_task = asyncio.create_task(
                    PackageManagerService._stream_heartbeat(task_id, start_ts, activity, timeout)
                )
                await asyncio.wait_for(
                    asyncio.gather(
                        PackageManagerService._read_stream_lines(proc.stdout, out_lines, task_id, activity),
                        PackageManagerService._read_stream_lines(proc.stderr, err_lines, task_id, activity),
                        proc.wait(),
                    ),
                    timeout=timeout,
                )
                return proc.returncode or 0, "\n".join(out_lines).strip(), "\n".join(err_lines).strip()
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return (
                proc.returncode or 0,
                stdout.decode("utf-8", errors="replace").strip(),
                stderr.decode("utf-8", errors="replace").strip(),
            )
        except NotImplementedError:
            return await asyncio.to_thread(
                PackageManagerService._run_subprocess_sync_stream,
                cmd,
                shell=True,
                cwd=cwd,
                timeout=timeout,
                task_id=task_id,
            )
        except asyncio.TimeoutError:
            if proc is not None:
                PackageManagerService._kill_process_tree(proc)
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except Exception:
                    pass
            PackageManagerService._emit_log(task_id, f"[ERROR] Command timed out after {int(timeout)}s")
            return -1, "\n".join(out_lines).strip(), f"Command timed out after {int(timeout)}s"
        except Exception as e:
            PackageManagerService._emit_log(task_id, f"[ERROR] {e}")
            return -1, "", str(e)
        finally:
            if hb_task is not None:
                hb_task.cancel()
                try:
                    await hb_task
                except BaseException:
                    pass

    @staticmethod
    async def run_exec(
        cmd_list: List[str],
        cwd: Optional[str] = None,
        timeout: float = 180.0,
        env: Optional[Dict[str, str]] = None,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        proc = None
        hb_task: Optional[asyncio.Task[None]] = None
        out_lines: List[str] = []
        err_lines: List[str] = []
        try:
            exec_kwargs: Dict[str, Any] = {
                "cwd": cwd,
                "env": env,
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.PIPE,
            }
            if os.name != "nt":
                exec_kwargs["start_new_session"] = True
            proc = await asyncio.create_subprocess_exec(*cmd_list, **exec_kwargs)
            if task_id:
                start_ts = time.monotonic()
                activity = [start_ts]
                hb_task = asyncio.create_task(
                    PackageManagerService._stream_heartbeat(task_id, start_ts, activity, timeout)
                )
                await asyncio.wait_for(
                    asyncio.gather(
                        PackageManagerService._read_stream_lines(proc.stdout, out_lines, task_id, activity),
                        PackageManagerService._read_stream_lines(proc.stderr, err_lines, task_id, activity),
                        proc.wait(),
                    ),
                    timeout=timeout,
                )
                return {
                    "success": proc.returncode == 0,
                    "stdout": "\n".join(out_lines).strip(),
                    "stderr": "\n".join(err_lines).strip(),
                    "exit_code": proc.returncode or 0,
                }
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            return {
                "success": proc.returncode == 0,
                "stdout": stdout.decode("utf-8", errors="replace").strip(),
                "stderr": stderr.decode("utf-8", errors="replace").strip(),
                "exit_code": proc.returncode or 0,
            }
        except NotImplementedError:
            try:
                rc, out, err = await asyncio.to_thread(
                    PackageManagerService._run_subprocess_sync_stream,
                    cmd_list,
                    shell=False,
                    cwd=cwd,
                    env=env,
                    timeout=timeout,
                    task_id=task_id,
                )
                return {"success": rc == 0, "stdout": out, "stderr": err, "exit_code": rc}
            except FileNotFoundError:
                return {"success": False, "stdout": "", "stderr": f"Command not found: {cmd_list[0]}", "exit_code": -1}
            except Exception as e:
                PackageManagerService._emit_log(task_id, f"[ERROR] {e}")
                return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}
        except asyncio.TimeoutError:
            if proc is not None:
                PackageManagerService._kill_process_tree(proc)
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except Exception:
                    pass
            PackageManagerService._emit_log(task_id, f"[ERROR] Command timed out after {int(timeout)}s")
            return {
                "success": False,
                "stdout": "\n".join(out_lines).strip(),
                "stderr": f"Command timed out after {int(timeout)}s",
                "exit_code": -1,
            }
        except FileNotFoundError:
            return {"success": False, "stdout": "", "stderr": f"Command not found: {cmd_list[0]}", "exit_code": -1}
        except Exception as e:
            PackageManagerService._emit_log(task_id, f"[ERROR] {e}")
            return {"success": False, "stdout": "", "stderr": str(e), "exit_code": -1}
        finally:
            if hb_task is not None:
                hb_task.cancel()
                try:
                    await hb_task
                except BaseException:
                    pass

    @classmethod
    def _windows_ps_env(cls) -> Dict[str, str]:
        env = os.environ.copy()
        extra = [
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps"),
            r"C:\ProgramData\chocolatey\bin",
            os.path.expanduser(r"~\scoop\shims"),
        ]
        env["PATH"] = os.pathsep.join([p for p in extra if p] + [env.get("PATH", "")])
        return env

    @classmethod
    def _prepare_windows_ps_cmd(cls, cmd: str) -> str:
        text = cmd.strip()
        winget_exe = cls._find_winget()
        choco_exe = cls._find_choco()
        if winget_exe and re.match(r"^winget(?:\.exe)?\b", text, flags=re.IGNORECASE):
            safe = winget_exe.replace("'", "''")
            text = re.sub(r"^winget(?:\.exe)?\b", lambda _: f"& '{safe}'", text, count=1, flags=re.IGNORECASE)
        elif choco_exe and re.match(r"^choco(?:\.exe)?\b", text, flags=re.IGNORECASE):
            safe = choco_exe.replace("'", "''")
            text = re.sub(r"^choco(?:\.exe)?\b", lambda _: f"& '{safe}'", text, count=1, flags=re.IGNORECASE)
        return text

    @classmethod
    async def _run_windows_elevated(cls, ps_cmd: str, timeout: float = 600.0) -> Dict[str, Any]:
        """Run a PowerShell command via UAC RunAs elevation and capture its log & exit code."""
        tmp_dir = tempfile.mkdtemp(prefix="cp_uac_")
        try:
            script_path = os.path.join(tmp_dir, "run.ps1")
            log_path = os.path.join(tmp_dir, "out.log")
            code_path = os.path.join(tmp_dir, "exit.txt")
            # Pre-create output files owned by the current user so the non-elevated backend
            # can always read them after the elevated Admin process writes to them.
            for pre_file in (log_path, code_path):
                with open(pre_file, "w", encoding="utf-8") as pf:
                    pf.write("")

            wrapped = (
                "$ErrorActionPreference = 'Continue'\n"
                f"$out = & {{ {ps_cmd} }} 2>&1 | Out-String\n"
                "$rc = if ($null -ne $LASTEXITCODE) { [int]$LASTEXITCODE } elseif ($?) { 0 } else { 1 }\n"
                f"try {{ [System.IO.File]::WriteAllText('{log_path.replace(chr(39), chr(39)*2)}', $out) }} catch {{}}\n"
                f"try {{ [System.IO.File]::WriteAllText('{code_path.replace(chr(39), chr(39)*2)}', [string]$rc) }} catch {{}}\n"
                "exit $rc\n"
            )
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(wrapped)

            arg_str = f"-NoProfile -ExecutionPolicy Bypass -File \"{script_path}\""
            launcher = (
                f"$p = Start-Process -FilePath 'powershell.exe' -ArgumentList '{arg_str.replace(chr(39), chr(39)*2)}' "
                "-Verb RunAs -Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode"
            )
            launch_res = await cls.run_exec(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", launcher],
                timeout=timeout,
                env=cls._windows_ps_env(),
            )
            out_text = ""
            try:
                if os.path.isfile(log_path):
                    with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
                        out_text = lf.read().strip()
            except OSError:
                pass
            rc = launch_res["exit_code"]
            try:
                if os.path.isfile(code_path):
                    with open(code_path, "r", encoding="utf-8", errors="replace") as cf:
                        raw_rc = cf.read().strip()
                        if raw_rc.lstrip("-").isdigit():
                            rc = int(raw_rc)
            except OSError:
                pass
            return {
                "success": rc == 0,
                "stdout": out_text,
                "stderr": launch_res["stderr"] if rc != 0 and not out_text else "",
                "exit_code": rc,
            }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @classmethod
    async def run_privileged(
        cls,
        inner_cmd: str,
        display_cmd: Optional[str] = None,
        timeout: float = 600.0,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        os_name = get_os_type()
        cls._emit_log(task_id, f"$ {display_cmd or inner_cmd}")
        if os_name == "darwin":
            rc, out, err = await cls.run_shell(inner_cmd, timeout=timeout, task_id=task_id)
            needs_term = rc != 0 and any(k in (err or "").lower() for k in ("permission denied", "sudo", "operation not permitted"))
            return {
                "success": rc == 0,
                "requires_terminal": needs_term,
                "command": display_cmd or inner_cmd,
                "output": out or err,
                "message": "Completed successfully." if rc == 0 else (err or out or "Command failed."),
            }

        if os_name == "windows":
            prepared_cmd = cls._prepare_windows_ps_cmd(inner_cmd)
            ps_res = await cls.run_exec(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", prepared_cmd],
                timeout=timeout,
                env=cls._windows_ps_env(),
                task_id=task_id,
            )
            combined = "\n".join(p for p in (ps_res["stdout"], ps_res["stderr"]) if p).strip()
            low_combined = combined.lower()
            elevation_markers = (
                "access is denied",
                "access to the path",
                "requires elevation",
                "elevated command shell",
                "administrator",
                "0x80070005",
                "0x800702e4",
                "0x80070643",
                "exit code: 1603",
                "exit code: 1925",
                "exit code: 1625",
                "error 1603",
                "must be run as",
                "permission denied",
            )
            msi_elevation_codes = (1603, 1925, 1625, 740, -1978335189)
            needs_elevation = (not ps_res["success"]) and (
                any(k in low_combined for k in elevation_markers)
                or ps_res.get("exit_code") in msi_elevation_codes
            )
            if needs_elevation and not cls._is_windows_admin() and os.environ.get("CROSSPANEL_NO_UAC") != "1":
                cls._emit_log(task_id, "Requesting Windows Administrator (UAC) elevation...")
                uac_res = await cls._run_windows_elevated(prepared_cmd, timeout=timeout)
                uac_out = uac_res["stdout"] or uac_res["stderr"] or combined
                if uac_out:
                    cls._emit_log(task_id, uac_out)
                return {
                    "success": uac_res["success"],
                    "requires_terminal": False,
                    "command": display_cmd or inner_cmd,
                    "output": uac_out,
                    "message": "Completed successfully with Administrator approval." if uac_res["success"] else (uac_out or "Administrator approval cancelled or command failed."),
                }
            return {
                "success": ps_res["success"],
                "requires_terminal": needs_elevation,
                "command": display_cmd or inner_cmd,
                "output": combined,
                "message": "Completed successfully." if ps_res["success"] else (ps_res["stderr"] or ps_res["stdout"] or "Command failed."),
            }

        # Linux elevation strategy: root -> sudo -n -> pkexec -> interactive XTermTerminal prompt
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        if is_root:
            rc, out, err = await cls.run_shell(inner_cmd, timeout=timeout, task_id=task_id)
            return {
                "success": rc == 0,
                "requires_terminal": False,
                "command": display_cmd or inner_cmd,
                "output": out or err,
                "message": "Completed successfully." if rc == 0 else (err or out or "Command failed."),
            }

        sudo_rc, _, _ = await cls.run_shell("sudo -n true 2>/dev/null", timeout=5.0)
        if sudo_rc == 0:
            res = await cls.run_exec(["sudo", "-n", "bash", "-c", inner_cmd], timeout=timeout, task_id=task_id)
            return {
                "success": res["success"],
                "requires_terminal": False,
                "command": display_cmd or f"sudo {inner_cmd}",
                "output": res["stdout"] or res["stderr"],
                "message": "Completed successfully." if res["success"] else (res["stderr"] or res["stdout"] or "Command failed."),
            }

        if shutil.which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            res = await cls.run_exec(["pkexec", "--disable-internal-agent", "bash", "-c", inner_cmd], timeout=timeout, task_id=task_id)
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
    def _build_commands(
        cls,
        spec: Dict[str, Any],
        os_name: str,
        active_service: str,
        pkg_override: Optional[str] = None,
        pkg_key: Optional[str] = None,
    ) -> Tuple[str, str, str]:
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
            uninstall_pkg = pkg_override or brew_pkg
            is_cask = spec.get("brew_cask", False) and not pkg_override
            tap = (
                f"brew tap {spec['brew_tap']} && (brew trust --tap {spec['brew_tap']} 2>/dev/null || true) && "
                if spec.get("brew_tap")
                else ""
            )
            if is_cask:
                install_cmd = f"{tap}brew install --cask {brew_pkg}" if brew_pkg else ""
                uninstall_cmd = f"brew uninstall --cask {uninstall_pkg}" if uninstall_pkg else ""
            else:
                install_cmd = f"{tap}brew install {brew_pkg}" if brew_pkg else ""
                if not uninstall_pkg:
                    uninstall_cmd = ""
                elif spec.get("serverless") and not spec.get("service_names"):
                    uninstall_cmd = f"brew uninstall {uninstall_pkg}"
                else:
                    uninstall_cmd = f"brew services stop {uninstall_pkg} 2>/dev/null || true; brew uninstall {uninstall_pkg}"
            return install_cmd, uninstall_cmd, "homebrew"

        if os_name == "windows":
            key = (pkg_key or "").lower()
            if spec.get("portable_win") and key:
                svc_dir = cls.get_service_dir(key)
                if os.path.isdir(svc_dir) and cls._find_managed_binary(key, spec.get("binaries", [])):
                    return (
                        f"portable install {key} -> {svc_dir}",
                        f"portable uninstall {key} ({svc_dir})",
                        "portable",
                    )
                return (
                    f"portable install {key} (native Windows ZIP)",
                    f"portable uninstall {key}",
                    "portable",
                )
            if cls._find_winget() and spec.get("winget_id"):
                wid = spec["winget_id"]
                return (
                    f"winget install --id {wid} -e --accept-package-agreements --accept-source-agreements --silent",
                    f"winget uninstall --id {wid} -e --silent",
                    "winget",
                )
            if cls._find_choco() and spec.get("choco_pkg"):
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
            if spec.get("choco_pkg"):
                cpkg = spec["choco_pkg"]
                return f"choco install {cpkg} -y", f"choco uninstall {cpkg} -y", "chocolatey"
            return "", "", "unsupported"

        return "", "", "unsupported"

    @staticmethod
    def _http_get_bytes(url: str, timeout: float = 30.0) -> bytes:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CrossPanel/1.0",
                "Accept": "*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return resp.read()

    @classmethod
    def _http_get_json(cls, url: str, timeout: float = 15.0) -> Any:
        raw = cls._http_get_bytes(url, timeout=timeout)
        return json.loads(raw.decode("utf-8", errors="replace"))

    @classmethod
    def _download_url_to_file(
        cls,
        url: str,
        dest_path: str,
        timeout: float = 20.0,
        task_id: Optional[str] = None,
        progress_range: Tuple[int, int] = (0, 70),
        min_speed_bps: Optional[int] = None,
    ) -> int:
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        part_path = f"{dest_path}.part"
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CrossPanel/1.0",
                "Accept": "*/*",
            },
        )
        total = 0
        filename = os.path.basename(dest_path)
        p_start, p_end = progress_range
        start_ts = time.monotonic()
        last_log_ts = start_ts
        last_log_pct = -1
        try:
            cls._emit_log(task_id, f"Connecting to {url} ...")
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp, open(part_path, "wb") as out_f:
                is_zip_target = dest_path.lower().endswith(".zip")
                content_type = (resp.headers.get("Content-Type") or "").lower()
                if is_zip_target and any(t in content_type for t in ("text/html", "text/plain", "application/json", "application/xml")):
                    raise ValueError(f"Mirror returned {content_type} instead of a ZIP archive")

                clen_raw = resp.headers.get("Content-Length")
                expected_bytes = int(clen_raw) if clen_raw and clen_raw.isdigit() else 0
                if expected_bytes > 0:
                    cls._emit_log(
                        task_id,
                        f"Downloading {filename} ({expected_bytes / (1024 * 1024):.1f} MB)...",
                    )
                else:
                    cls._emit_log(task_id, f"Downloading {filename} ...")

                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    if total == 0 and is_zip_target and not chunk.startswith(b"PK"):
                        raise ValueError("Mirror response is not a valid ZIP file (bad magic header)")
                    out_f.write(chunk)
                    total += len(chunk)

                    now = time.monotonic()
                    elapsed = max(now - start_ts, 0.001)
                    speed_bps = total / elapsed

                    # Bail out early on ultra-slow mirrors when faster fallback mirrors are queued
                    if min_speed_bps and elapsed >= 12.0 and speed_bps < min_speed_bps:
                        raise TimeoutError(
                            f"Mirror too slow ({speed_bps / 1024:.0f} KB/s < {min_speed_bps / 1024:.0f} KB/s threshold)"
                        )

                    if expected_bytes > 0:
                        pct = min(100, int((total * 100) / expected_bytes))
                        mapped_pct = p_start + int(((p_end - p_start) * pct) / 100)
                        cls._emit_progress(task_id, mapped_pct)
                        if (now - last_log_ts) >= 1.5 or (pct - last_log_pct) >= 10 or pct == 100:
                            rem_bytes = max(expected_bytes - total, 0)
                            eta_s = int(rem_bytes / speed_bps) if speed_bps > 0 else 0
                            eta_str = f"{eta_s // 60}m {eta_s % 60}s" if eta_s >= 60 else f"{eta_s}s"
                            speed_str = (
                                f"{speed_bps / (1024 * 1024):.2f} MB/s"
                                if speed_bps >= 1024 * 1024
                                else f"{speed_bps / 1024:.0f} KB/s"
                            )
                            cls._emit_log(
                                task_id,
                                f"Downloading {filename}: {total / (1024 * 1024):.1f} / {expected_bytes / (1024 * 1024):.1f} MB ({pct}%) · {speed_str} · ETA {eta_str}",
                            )
                            last_log_ts = now
                            last_log_pct = pct
                    elif (now - last_log_ts) >= 1.5:
                        speed_str = (
                            f"{speed_bps / (1024 * 1024):.2f} MB/s"
                            if speed_bps >= 1024 * 1024
                            else f"{speed_bps / 1024:.0f} KB/s"
                        )
                        cls._emit_log(
                            task_id,
                            f"Downloading {filename}: {total / (1024 * 1024):.1f} MB · {speed_str}",
                        )
                        last_log_ts = now

            if total <= 1024:
                raise ValueError(f"Downloaded archive too small ({total} bytes)")
            if dest_path.lower().endswith(".zip") and not zipfile.is_zipfile(part_path):
                raise ValueError("Downloaded file is not a valid ZIP archive")
            os.replace(part_path, dest_path)
            cls._emit_progress(task_id, p_end)
            cls._emit_log(
                task_id,
                f"Download complete: {filename} ({total / (1024 * 1024):.1f} MB in {time.monotonic() - start_ts:.1f}s)",
            )
            return total
        except Exception:
            try:
                if os.path.isfile(part_path):
                    os.remove(part_path)
            except OSError:
                pass
            raise

    @classmethod
    def _safe_extract_zip(
        cls,
        zip_path: str,
        dest_dir: str,
        task_id: Optional[str] = None,
        progress_range: Tuple[int, int] = (70, 90),
    ) -> None:
        """Extract a ZIP safely into dest_dir, stripping a redundant single root folder if present."""
        os.makedirs(dest_dir, exist_ok=True)
        p_start, p_end = progress_range
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = [n for n in zf.namelist() if n and not n.endswith("/")]
            top_roots = {n.replace("\\", "/").split("/", 1)[0] for n in names}
            has_nested = all("/" in n.replace("\\", "/") for n in names) if names else False
            strip_prefix = f"{next(iter(top_roots))}/" if len(top_roots) == 1 and has_nested else ""

            members = [m for m in zf.infolist() if m.filename and not m.filename.endswith("/")]
            total_files = len(members)
            cls._emit_log(task_id, f"Extracting {total_files} files to {dest_dir} ...")
            last_log_ts = time.monotonic()

            real_dest = os.path.realpath(dest_dir)
            for idx, member in enumerate(members, start=1):
                norm_name = member.filename.replace("\\", "/")
                if strip_prefix and norm_name.startswith(strip_prefix):
                    rel = norm_name[len(strip_prefix):]
                else:
                    rel = norm_name
                if not rel or rel.endswith("/"):
                    continue
                target_path = os.path.realpath(os.path.join(real_dest, rel))
                if os.path.commonpath([real_dest, target_path]) != real_dest:
                    raise ValueError(f"Unsafe ZIP entry path: {member.filename}")
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                with zf.open(member, "r") as src, open(target_path, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)

                now = time.monotonic()
                if total_files > 0 and ((now - last_log_ts) >= 1.5 or idx == total_files):
                    pct = int((idx * 100) / total_files)
                    mapped = p_start + int(((p_end - p_start) * pct) / 100)
                    cls._emit_progress(task_id, mapped)
                    cls._emit_log(task_id, f"Extracting archive: {idx}/{total_files} files ({pct}%)")
                    last_log_ts = now

    @classmethod
    def _resolve_win_portable_sources(cls, key: str, version: Optional[str] = None) -> Tuple[List[str], str]:
        """Return (candidate_urls, resolved_version) for native portable Windows ZIP installation."""
        req_ver = (version or "").strip()
        if req_ver.lower() in ("", "latest"):
            req_ver = ""

        if key == "nginx":
            urls: List[str] = []
            ver = req_ver or "1.26.2"
            if req_ver and re.match(r"^\d+\.\d+\.\d+$", req_ver):
                urls.append(f"https://nginx.org/download/nginx-{req_ver}.zip")
            try:
                html = cls._http_get_bytes("https://nginx.org/en/download.html", timeout=10.0).decode("utf-8", errors="replace")
                matches = re.findall(r'href="/download/nginx-(\d+\.\d+\.\d+)\.zip"', html)
                if not req_ver and matches:
                    ver = matches[0]
                for m in matches[:4]:
                    u = f"https://nginx.org/download/nginx-{m}.zip"
                    if u not in urls:
                        urls.append(u)
            except Exception:
                pass
            if not urls:
                urls.append(f"https://nginx.org/download/nginx-{ver}.zip")
            return urls, ver

        if key == "apache":
            fallback = "https://www.apachelounge.com/download/VS18/binaries/httpd-2.4.71-261112-Win64-VS18.zip"
            try:
                html = cls._http_get_bytes("https://www.apachelounge.com/download/", timeout=12.0).decode("utf-8", errors="replace")
                m = re.search(r'href="([^"]*?/binaries/httpd-(2\.4\.\d+)[^"]*?Win64[^"]*?\.zip)"', html, flags=re.IGNORECASE)
                if m:
                    return [urljoin("https://www.apachelounge.com", m.group(1)), fallback], m.group(2)
            except Exception:
                pass
            return [fallback], "2.4.71"

        if key == "php-fpm":
            minor = "8.3"
            m = re.match(r"^(\d+\.\d+)", req_ver)
            if m:
                minor = m.group(1)
            urls: List[str] = []
            resolved_ver = req_ver or minor
            try:
                rel = cls._http_get_json("https://windows.php.net/downloads/releases/releases.json", timeout=12.0)
                entry = rel.get(minor)
                if not entry:
                    for cand_minor in sorted(rel.keys(), reverse=True):
                        if cand_minor.startswith("8.") and isinstance(rel[cand_minor], dict):
                            entry = rel[cand_minor]
                            minor = cand_minor
                            break
                if isinstance(entry, dict):
                    resolved_ver = str(entry.get("version") or resolved_ver)
                    for k_var, v_var in entry.items():
                        if k_var.startswith("ts-") and "-x64" in k_var and isinstance(v_var, dict) and isinstance(v_var.get("zip"), dict):
                            zpath = v_var["zip"].get("path")
                            if zpath:
                                urls.append(f"https://windows.php.net/downloads/releases/{zpath}")
                                urls.append(f"https://downloads.php.net/~windows/releases/archives/{zpath}")
                                break
            except Exception:
                pass
            if not urls:
                resolved_ver = "8.3.37"
                urls = [
                    "https://windows.php.net/downloads/releases/php-8.3.37-Win32-vs16-x64.zip",
                    "https://downloads.php.net/~windows/releases/archives/php-8.3.37-Win32-vs16-x64.zip",
                ]
            return urls, resolved_ver

        if key == "mariadb":
            urls: List[str] = []
            target_major = ""
            m_ver = re.match(r"^(\d+\.\d+)", req_ver)
            if m_ver:
                target_major = m_ver.group(1)
            resolved_ver = req_ver or "11.8"
            fast_mirror_roots = (
                "https://mirrors.aliyun.com/mariadb",
                "https://mirrors.xtom.com/mariadb",
                "https://ftp.yz.yamagata-u.ac.jp/pub/dbms/mariadb",
                "https://mirror.rackspace.com/mariadb",
                "https://mirror.kumi.systems/mariadb",
            )

            def _add_mariadb_mirrors(ver_str: str, fname: str, api_dl_url: str = "") -> None:
                rel_path = f"mariadb-{ver_str}/winx64-packages/{fname}"
                for root in fast_mirror_roots:
                    u = f"{root}/{rel_path}"
                    if u not in urls:
                        urls.append(u)
                if api_dl_url:
                    clean_dl = "https://" + api_dl_url[len("http://"):] if api_dl_url.startswith("http://") else api_dl_url
                    if clean_dl not in urls:
                        urls.append(clean_dl)
                archive_url = f"https://archive.mariadb.org/{rel_path}"
                if archive_url not in urls:
                    urls.append(archive_url)

            if req_ver and re.match(r"^\d+\.\d+\.\d+$", req_ver):
                _add_mariadb_mirrors(req_ver, f"mariadb-{req_ver}-winx64.zip")
            try:
                idx = cls._http_get_json("https://downloads.mariadb.org/rest-api/mariadb/", timeout=10.0)
                majors = idx.get("major_releases") or []
                picked_id = None
                if target_major:
                    for mr in majors:
                        if str(mr.get("release_id", "")) == target_major:
                            picked_id = target_major
                            break
                if not picked_id:
                    for mr in majors:
                        if str(mr.get("release_status", "")).lower() == "stable":
                            picked_id = str(mr.get("release_id"))
                            break
                if target_major and not picked_id:
                    picked_id = target_major
                if picked_id:
                    rel_data = cls._http_get_json(f"https://downloads.mariadb.org/rest-api/mariadb/{picked_id}/", timeout=10.0)
                    for rel_ver, rel_obj in (rel_data.get("releases") or {}).items():
                        if not req_ver or not urls:
                            resolved_ver = rel_ver
                        for f in rel_obj.get("files") or []:
                            fname = str(f.get("file_name", ""))
                            if fname.endswith("winx64.zip"):
                                _add_mariadb_mirrors(rel_ver, fname, str(f.get("file_download_url") or ""))
                        if urls:
                            break
            except Exception:
                pass
            if not urls:
                for ver_fb in ("11.8.2", "11.4.7"):
                    _add_mariadb_mirrors(ver_fb, f"mariadb-{ver_fb}-winx64.zip")
                resolved_ver = "11.8.2"
            return urls, resolved_ver

        if key == "postgresql":
            if req_ver.startswith("16"):
                tag, resolved_ver = "16.8-1", "16.8"
            else:
                tag, resolved_ver = "17.4-1", "17.4"
            return [
                f"https://get.enterprisedb.com/postgresql/postgresql-{tag}-windows-x64-binaries.zip",
                "https://get.enterprisedb.com/postgresql/postgresql-16.8-1-windows-x64-binaries.zip",
            ], resolved_ver

        if key == "redis":
            fallback = "https://github.com/tporadowski/redis/releases/download/v5.0.14.1/Redis-x64-5.0.14.1.zip"
            return [fallback], "5.0.14.1"

        if key == "memcached":
            fallback = "https://github.com/jefyt/memcached-windows/releases/download/1.6.8_mingw_libressl/memcached-1.6.8-win64-mingw.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/jefyt/memcached-windows/releases/latest", timeout=10.0)
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if name.startswith("memcached-") and name.endswith("-win64-mingw.zip") and asset.get("browser_download_url"):
                        ver_m = re.search(r"memcached-(\d+\.\d+\.\d+)", name)
                        return [asset["browser_download_url"], fallback], (ver_m.group(1) if ver_m else "1.6.8")
            except Exception:
                pass
            return [fallback], "1.6.8"

        if key == "supervisor":
            fallback = "https://github.com/ochinchina/supervisord/releases/download/v0.7.3/supervisord_0.7.3_Windows_64-bit.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/ochinchina/supervisord/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v0.7.3")).lstrip("v")
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if "Windows_64-bit.zip" in name and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "0.7.3"

        if key == "nodejs":
            if req_ver.startswith("20"):
                ver = "20.19.2"
            elif req_ver.startswith("18"):
                ver = "18.20.8"
            else:
                ver = "22.16.0"
            return [
                f"https://nodejs.org/dist/v{ver}/node-v{ver}-win-x64.zip",
                "https://nodejs.org/dist/v22.16.0/node-v22.16.0-win-x64.zip",
            ], ver

        if key == "golang":
            fallback = "https://go.dev/dl/go1.24.2.windows-amd64.zip"
            try:
                rels = cls._http_get_json("https://go.dev/dl/?mode=json", timeout=10.0)
                for rel in rels or []:
                    if not rel.get("stable"):
                        continue
                    vstr = str(rel.get("version", "")).lstrip("go")
                    if req_ver and not vstr.startswith(req_ver):
                        continue
                    for f in rel.get("files") or []:
                        if f.get("os") == "windows" and f.get("arch") == "amd64" and f.get("kind") == "archive" and str(f.get("filename", "")).endswith(".zip"):
                            return [f"https://go.dev/dl/{f['filename']}", fallback], vstr
            except Exception:
                pass
            return [fallback], "1.24.2"

        if key == "bun":
            fallback = "https://github.com/oven-sh/bun/releases/latest/download/bun-windows-x64.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/oven-sh/bun/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "")).replace("bun-v", "").lstrip("v") or "latest"
                for asset in rel.get("assets") or []:
                    if str(asset.get("name", "")) == "bun-windows-x64.zip" and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "latest"

        if key == "deno":
            fallback = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/denoland/deno/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "")).lstrip("v") or "latest"
                for asset in rel.get("assets") or []:
                    if str(asset.get("name", "")) == "deno-x86_64-pc-windows-msvc.zip" and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "latest"

        if key == "mysql":
            if req_ver.startswith("8.0"):
                ver = "8.0.41"
                return [
                    f"https://cdn.mysql.com/Downloads/MySQL-8.0/mysql-{ver}-winx64.zip",
                    f"https://dev.mysql.com/get/Downloads/MySQL-8.0/mysql-{ver}-winx64.zip",
                ], ver
            ver = "8.4.4"
            return [
                f"https://cdn.mysql.com/Downloads/MySQL-8.4/mysql-{ver}-winx64.zip",
                f"https://dev.mysql.com/get/Downloads/MySQL-8.4/mysql-{ver}-winx64.zip",
            ], ver

        if key == "sqlite":
            fallback = "https://www.sqlite.org/2025/sqlite-tools-win-x64-3490100.zip"
            try:
                html = cls._http_get_bytes("https://www.sqlite.org/download.html", timeout=10.0).decode("utf-8", errors="replace")
                m = re.search(r"(\d{4}/sqlite-tools-win-x64-(\d+)\.zip)", html)
                if m:
                    return [f"https://www.sqlite.org/{m.group(1)}", fallback], m.group(2)
            except Exception:
                pass
            return [fallback], "3.49.1"

        if key == "caddy":
            fallback = "https://github.com/caddyserver/caddy/releases/download/v2.9.1/caddy_2.9.1_windows_amd64.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/caddyserver/caddy/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v2.9.1")).lstrip("v")
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if name.endswith("_windows_amd64.zip") and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "2.9.1"

        if key == "traefik":
            fallback = "https://github.com/traefik/traefik/releases/download/v3.3.4/traefik_v3.3.4_windows_amd64.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/traefik/traefik/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v3.3.4")).lstrip("v")
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if name.endswith("_windows_amd64.zip") and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "3.3.4"

        if key == "cloudflared":
            fallback = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/cloudflare/cloudflared/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "latest")).lstrip("v")
                for asset in rel.get("assets") or []:
                    if str(asset.get("name", "")) == "cloudflared-windows-amd64.exe" and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "latest"

        if key == "kubectl":
            ver = "v1.32.3"
            try:
                ver = cls._http_get_bytes("https://dl.k8s.io/release/stable.txt", timeout=8.0).decode("utf-8", errors="replace").strip() or ver
            except Exception:
                pass
            return [f"https://dl.k8s.io/release/{ver}/bin/windows/amd64/kubectl.exe"], ver.lstrip("v")

        if key == "helm":
            fallback = "https://get.helm.sh/helm-v3.17.2-windows-amd64.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/helm/helm/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v3.17.2"))
                return [f"https://get.helm.sh/helm-{tag}-windows-amd64.zip", fallback], tag.lstrip("v")
            except Exception:
                pass
            return [fallback], "3.17.2"

        if key == "ngrok":
            return ["https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip"], "3.x"

        if key in ("frps", "frpc"):
            fallback = "https://github.com/fatedier/frp/releases/download/v0.61.1/frp_0.61.1_windows_amd64.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/fatedier/frp/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v0.61.1")).lstrip("v")
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if name.endswith("_windows_amd64.zip") and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "0.61.1"

        if key == "ffmpeg":
            return [
                "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
                "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
            ], "7.1"

        if key == "grafana":
            ver = "11.5.2"
            return [f"https://dl.grafana.com/oss/release/grafana-{ver}.windows-amd64.zip"], ver

        if key == "prometheus":
            fallback = "https://github.com/prometheus/prometheus/releases/download/v3.2.1/prometheus-3.2.1.windows-amd64.zip"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/prometheus/prometheus/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v3.2.1")).lstrip("v")
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if name.endswith(".windows-amd64.zip") and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "3.2.1"

        if key == "minio":
            return ["https://dl.min.io/server/minio/release/windows-amd64/minio.exe"], "latest"

        if key == "gitea":
            fallback = "https://github.com/go-gitea/gitea/releases/download/v1.23.5/gitea-1.23.5-windows-4.0-amd64.exe"
            try:
                rel = cls._http_get_json("https://api.github.com/repos/go-gitea/gitea/releases/latest", timeout=10.0)
                tag = str(rel.get("tag_name", "v1.23.5")).lstrip("v")
                for asset in rel.get("assets") or []:
                    name = str(asset.get("name", ""))
                    if name.endswith("-windows-4.0-amd64.exe") and asset.get("browser_download_url"):
                        return [asset["browser_download_url"], fallback], tag
            except Exception:
                pass
            return [fallback], "1.23.5"

        return [], ""

    @classmethod
    def ensure_php_win_extensions(cls, php_path_or_dir: str) -> Optional[str]:
        """Ensure Windows php.ini exists with absolute extension_dir and core DB/web extensions enabled (mysqli, mbstring, openssl, etc.)."""
        if not php_path_or_dir:
            return None
        php_dir = os.path.dirname(php_path_or_dir) if os.path.isfile(php_path_or_dir) else php_path_or_dir
        if not os.path.isdir(php_dir):
            return None
        ext_dir = os.path.join(php_dir, "ext")
        ini_path = os.path.join(php_dir, "php.ini")
        dev_ini = os.path.join(php_dir, "php.ini-development")
        prod_ini = os.path.join(php_dir, "php.ini-production")

        if not os.path.isfile(ini_path):
            src_ini = dev_ini if os.path.isfile(dev_ini) else (prod_ini if os.path.isfile(prod_ini) else None)
            if src_ini:
                try:
                    shutil.copyfile(src_ini, ini_path)
                except Exception:
                    return None
            else:
                try:
                    with open(ini_path, "w", encoding="utf-8") as f:
                        f.write("[PHP]\n")
                except Exception:
                    return None

        try:
            with open(ini_path, "r", encoding="utf-8", errors="replace") as f:
                txt = f.read()
        except Exception:
            return ini_path

        changed = False
        if os.path.isdir(ext_dir):
            abs_ext = ext_dir.replace("\\", "/")
            ext_dir_line = f'extension_dir = "{abs_ext}"'
            if re.search(r'(?m)^extension_dir\s*=', txt):
                new_txt = re.sub(r'(?m)^extension_dir\s*=.*$', ext_dir_line, txt, count=1)
            elif re.search(r'(?m)^;\s*extension_dir\s*=\s*"ext"', txt):
                new_txt = re.sub(r'(?m)^;\s*extension_dir\s*=\s*"ext".*$', ext_dir_line, txt, count=1)
            else:
                new_txt = txt + f"\n{ext_dir_line}\n"
            if new_txt != txt:
                txt = new_txt
                changed = True

            core_exts = (
                "curl",
                "fileinfo",
                "gd",
                "intl",
                "mbstring",
                "mysqli",
                "openssl",
                "pdo_mysql",
                "pdo_pgsql",
                "pdo_sqlite",
                "pgsql",
                "sqlite3",
                "zip",
            )
            for ext in core_exts:
                dll_path = os.path.join(ext_dir, f"php_{ext}.dll")
                if not os.path.isfile(dll_path):
                    continue
                if re.search(rf"(?m)^\s*extension\s*=\s*(?:php_)?{re.escape(ext)}(?:\.dll)?\s*$", txt):
                    continue
                commented_pat = rf"(?m)^;\s*extension\s*=\s*(?:php_)?{re.escape(ext)}(?:\.dll)?\s*$"
                if re.search(commented_pat, txt):
                    txt = re.sub(commented_pat, f"extension={ext}", txt, count=1)
                else:
                    txt += f"\nextension={ext}\n"
                changed = True

        if changed:
            try:
                with open(ini_path, "w", encoding="utf-8") as f:
                    f.write(txt)
            except Exception:
                pass
        return ini_path

    @classmethod
    def _post_install_win_portable(
        cls,
        key: str,
        svc_dir: str,
        default_port: int,
        task_id: Optional[str] = None,
    ) -> None:
        """Prepare directories and clean non-conflicting defaults for a newly unpacked Windows portable service."""
        cls._emit_progress(task_id, 92)
        if key == "nginx":
            os.makedirs(os.path.join(svc_dir, "logs"), exist_ok=True)
            os.makedirs(os.path.join(svc_dir, "temp"), exist_ok=True)

        elif key == "apache":
            os.makedirs(os.path.join(svc_dir, "logs"), exist_ok=True)
            conf_path = os.path.join(svc_dir, "conf", "httpd.conf")
            if os.path.isfile(conf_path):
                with open(conf_path, "r", encoding="utf-8", errors="replace") as f:
                    txt = f.read()
                fwd_root = svc_dir.replace("\\", "/")
                txt = re.sub(r'(?m)^Define\s+SRVROOT\s+".*?"', f'Define SRVROOT "{fwd_root}"', txt)
                port_val = default_port or 8081
                txt = re.sub(r"(?m)^Listen\s+\d+", f"Listen {port_val}", txt)
                txt = re.sub(r"(?m)^#?\s*ServerName\s+www\.example\.com:\d+", f"ServerName localhost:{port_val}", txt)
                with open(conf_path, "w", encoding="utf-8") as f:
                    f.write(txt)

        elif key == "php-fpm":
            cls.ensure_php_win_extensions(svc_dir)

        elif key == "mariadb":
            data_dir = os.path.join(svc_dir, "data")
            os.makedirs(data_dir, exist_ok=True)
            ini_path = os.path.join(svc_dir, "my.ini")
            if not os.path.isfile(ini_path):
                cls._emit_log(task_id, f"Writing MariaDB config: {ini_path}")
                with open(ini_path, "w", encoding="utf-8") as f:
                    f.write(
                        "[mysqld]\n"
                        f"datadir={data_dir.replace(chr(92), '/')}\n"
                        f"port={default_port or 3306}\n"
                        "bind-address=127.0.0.1\n"
                    )
            if not os.path.isdir(os.path.join(data_dir, "mysql")):
                init_exe = cls._find_managed_binary(key, ["mariadb-install-db.exe", "mysql_install_db.exe"])
                if init_exe:
                    cls._emit_log(task_id, f"Initializing MariaDB data directory ({os.path.basename(init_exe)})...")
                    init_res = subprocess.run(
                        [init_exe, f"--datadir={data_dir}"],
                        cwd=os.path.dirname(init_exe),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=120,
                    )
                    if init_res.stdout and init_res.stdout.strip():
                        cls._emit_log(task_id, init_res.stdout.strip())
                    if init_res.stderr and init_res.stderr.strip():
                        cls._emit_log(task_id, init_res.stderr.strip())

        elif key == "postgresql":
            data_dir = os.path.join(svc_dir, "data")
            os.makedirs(data_dir, exist_ok=True)
            if not os.path.isfile(os.path.join(data_dir, "PG_VERSION")):
                initdb = cls._find_managed_binary(key, ["initdb.exe"])
                if initdb:
                    cls._emit_log(task_id, "Initializing PostgreSQL data cluster (initdb.exe)...")
                    init_res = subprocess.run(
                        [initdb, "-D", data_dir, "-U", "postgres", "-A", "trust", "-E", "UTF8"],
                        cwd=os.path.dirname(initdb),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=120,
                    )
                    if init_res.stdout and init_res.stdout.strip():
                        cls._emit_log(task_id, init_res.stdout.strip())
                    if init_res.stderr and init_res.stderr.strip():
                        cls._emit_log(task_id, init_res.stderr.strip())

        elif key == "supervisor":
            conf_path = os.path.join(svc_dir, "supervisord.conf")
            if not os.path.isfile(conf_path):
                port_val = default_port or 9001
                log_file = cls.get_service_log_path("supervisor").replace("\\", "/")
                with open(conf_path, "w", encoding="utf-8") as f:
                    f.write(
                        "[supervisord]\n"
                        f"logfile={log_file}\n"
                        "logfile_maxbytes=10MB\n"
                        "loglevel=info\n\n"
                        "[inet_http_server]\n"
                        f"port=127.0.0.1:{port_val}\n"
                    )
        cls._emit_progress(task_id, 98)

    @classmethod
    def _download_portable_archive(
        cls,
        key: str,
        spec: Dict[str, Any],
        version: Optional[str],
        task_id: Optional[str] = None,
        progress_range: Tuple[int, int] = (0, 70),
        storage_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolve and download a Windows portable ZIP into data/downloads/<key>, trying mirrors with fast timeout."""
        cls._emit_log(task_id, f"Resolving download mirrors for {spec['display_name']} (version={version or 'latest'})...")
        urls, resolved_ver = cls._resolve_win_portable_sources(key, version)
        if not urls:
            cls._emit_log(task_id, f"[ERROR] No Windows portable download URL found for {key}.")
            return {"success": False, "message": f"No Windows portable download URL found for {key}."}

        cls._emit_log(task_id, f"Resolved {spec['display_name']} {resolved_ver} ({len(urls)} mirror(s) available).")
        dl_dir = os.path.join(cls.software_root(storage_path), "downloads", key)
        os.makedirs(dl_dir, exist_ok=True)
        last_err = ""
        for idx, url in enumerate(urls, start=1):
            filename = os.path.basename(url.split("?")[0]) or f"{key}-{resolved_ver or 'latest'}.zip"
            dest = os.path.join(dl_dir, filename)
            # Reuse valid cached archive if size matches remote Content-Length (or zipfile integrity passes when HEAD unavailable)
            if os.path.isfile(dest) and zipfile.is_zipfile(dest):
                local_size = os.path.getsize(dest)
                if local_size > 1024 * 10:
                    try:
                        head_req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0 CrossPanel/1.0"})
                        with urllib.request.urlopen(head_req, timeout=6.0) as hresp:
                            clen = hresp.headers.get("Content-Length")
                            if not clen or int(clen) == local_size:
                                cls._emit_log(
                                    task_id,
                                    f"Reusing cached archive {filename} ({local_size / (1024 * 1024):.1f} MB).",
                                )
                                cls._emit_progress(task_id, progress_range[1])
                                return {
                                    "success": True,
                                    "path": dest,
                                    "used_url": url,
                                    "version": resolved_ver,
                                    "size_bytes": local_size,
                                }
                    except Exception:
                        pass
            has_more_mirrors = idx < len(urls)
            cls._emit_log(task_id, f"[Mirror {idx}/{len(urls)}] Trying {url}")
            try:
                size_bytes = cls._download_url_to_file(
                    url,
                    dest,
                    timeout=12.0 if has_more_mirrors else 30.0,
                    task_id=task_id,
                    progress_range=progress_range,
                    min_speed_bps=(180 * 1024) if has_more_mirrors else None,
                )
                return {
                    "success": True,
                    "path": dest,
                    "used_url": url,
                    "version": resolved_ver,
                    "size_bytes": size_bytes,
                }
            except Exception as exc:
                last_err = f"{url}: {exc}"
                cls._emit_log(
                    task_id,
                    f"[WARN] Mirror {idx}/{len(urls)} failed ({exc}).{' Trying next mirror...' if has_more_mirrors else ''}",
                )

        return {
            "success": False,
            "output": last_err,
            "message": f"Failed to download {spec['display_name']} archive: {last_err}",
        }

    @classmethod
    def _install_win_portable_sync(
        cls,
        key: str,
        spec: Dict[str, Any],
        version: Optional[str],
        task_id: Optional[str] = None,
        storage_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        dl_res = cls._download_portable_archive(key, spec, version, task_id=task_id, progress_range=(0, 70), storage_path=storage_path)
        if not dl_res.get("success"):
            return {
                "success": False,
                "requires_terminal": False,
                "command": f"portable install {key}",
                "output": dl_res.get("output") or "",
                "message": dl_res.get("message") or f"Failed to download {spec['display_name']}.",
            }

        target_root = cls.software_root(storage_path)
        svc_dir = cls.get_service_dir(key, storage_path=target_root)
        downloaded_zip = dl_res["path"]
        used_url = dl_res["used_url"]
        resolved_ver = dl_res["version"]

        try:
            # Preserve persistent databases when reinstalling/upgrading
            preserved_data = None
            data_sub = os.path.join(svc_dir, "data")
            if key in ("mariadb", "postgresql") and os.path.isdir(data_sub):
                cls._emit_log(task_id, f"Preserving existing {spec['display_name']} data directory...")
                preserved_data = os.path.join(target_root, "services", f".{key}_data_bak")
                if os.path.isdir(preserved_data):
                    shutil.rmtree(preserved_data, ignore_errors=True)
                shutil.move(data_sub, preserved_data)

            if os.path.isdir(svc_dir):
                shutil.rmtree(svc_dir, ignore_errors=True)

            if downloaded_zip.lower().endswith(".exe"):
                os.makedirs(svc_dir, exist_ok=True)
                exe_candidates = [b for b in spec.get("binaries", []) if b.lower().endswith(".exe")]
                target_exe_name = exe_candidates[0] if exe_candidates else f"{key}.exe"
                target_exe = os.path.join(svc_dir, target_exe_name)
                cls._emit_log(task_id, f"Installing portable binary {target_exe_name} -> {svc_dir}")
                shutil.copy2(downloaded_zip, target_exe)
                cls._emit_progress(task_id, 90)
            else:
                cls._safe_extract_zip(downloaded_zip, svc_dir, task_id=task_id, progress_range=(70, 90))

            if preserved_data and os.path.isdir(preserved_data):
                if os.path.isdir(data_sub):
                    shutil.rmtree(data_sub, ignore_errors=True)
                shutil.move(preserved_data, data_sub)

            cls._post_install_win_portable(key, svc_dir, int(spec.get("default_port") or 0), task_id=task_id)

            # Prepend newly installed portable runtime/tool dir to current process PATH so child tasks can immediately use it
            extra_dirs = [svc_dir, os.path.join(svc_dir, "bin")]
            cur_path = os.environ.get("PATH", "")
            for ed in extra_dirs:
                if os.path.isdir(ed) and ed not in cur_path:
                    cur_path = f"{ed}{os.pathsep}{cur_path}"
            os.environ["PATH"] = cur_path

            meta_path = os.path.join(svc_dir, ".crosspanel_meta.json")
            with open(meta_path, "w", encoding="utf-8") as mf:
                json.dump(
                    {
                        "name": key,
                        "version": resolved_ver,
                        "source_url": used_url,
                        "archive_path": downloaded_zip,
                        "storage_root": target_root,
                        "install_path": svc_dir,
                        "installed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    },
                    mf,
                    indent=2,
                )

            bin_path = cls._find_managed_binary(key, spec.get("binaries", []))
            cls._emit_progress(task_id, 100)
            cls._emit_log(task_id, f"Installed {spec['display_name']} {resolved_ver} -> {bin_path or svc_dir}")
            return {
                "success": True,
                "requires_terminal": False,
                "command": f"portable install {key} ({used_url})",
                "output": f"Downloaded {used_url} -> extracted to {svc_dir}\nBinary: {bin_path or svc_dir}",
                "version": resolved_ver,
                "message": f"{spec['display_name']} {resolved_ver} installed natively in Windows portable mode ({svc_dir}).",
            }
        except Exception as exc:
            cls._emit_log(task_id, f"[ERROR] Extraction/setup failed: {exc}")
            return {
                "success": False,
                "requires_terminal": False,
                "command": f"portable install {key}",
                "output": str(exc),
                "message": f"Extraction/setup failed for {spec['display_name']}: {exc}",
            }

    @classmethod
    async def download_package(
        cls,
        name: str,
        version: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Download installer/portable archive to local downloads cache without extracting/modifying host."""
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        if not spec:
            return {"success": False, "message": f"No package recipe defined for '{name}'."}
        os_name = get_os_type()
        if os_name == "windows" and spec.get("portable_win"):
            def _dl() -> Dict[str, Any]:
                dl_res = cls._download_portable_archive(key, spec, version, task_id=task_id, progress_range=(0, 100))
                if not dl_res.get("success"):
                    return {"success": False, "message": dl_res.get("message") or "Download failed"}
                size_mb = round(dl_res["size_bytes"] / (1024 * 1024), 2)
                return {
                    "success": True,
                    "name": key,
                    "version": dl_res["version"],
                    "path": dl_res["path"],
                    "size_mb": size_mb,
                    "message": f"Downloaded {spec['display_name']} {dl_res['version']} ({size_mb} MB) to {dl_res['path']}",
                }

            return await asyncio.to_thread(_dl)

        info = await cls.detect_package(key)
        return {
            "success": False,
            "requires_terminal": True,
            "command": info.get("install_command") or "",
            "message": f"Direct ZIP download is available for portable Windows packages; use Install to run `{info.get('install_command') or key}`.",
        }

    @classmethod
    def _detect_win_version(cls, key: str, binary_path: Optional[str]) -> str:
        svc_dir = cls.get_service_dir(key)
        meta_file = os.path.join(svc_dir, ".crosspanel_meta.json")
        if os.path.isfile(meta_file):
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                ver = str(meta.get("version") or "").strip()
                if ver:
                    return ver
            except Exception:
                pass

        if not binary_path or not os.path.isfile(binary_path):
            return ""

        flag_map = {
            "nginx": "-v",
            "apache": "-v",
            "php-fpm": "-v",
            "mariadb": "--version",
            "mysql": "--version",
            "postgresql": "--version",
            "redis": "--version",
            "memcached": "-h",
            "supervisor": "version",
            "docker": "--version",
        }
        flag = flag_map.get(key, "--version")
        try:
            res = subprocess.run(
                [binary_path, flag],
                cwd=os.path.dirname(binary_path),
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            text = (res.stdout or "") + "\n" + (res.stderr or "")
            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            m = re.search(r"(\d+\.\d+(?:\.\d+)*)", first_line)
            if m:
                return m.group(1)
        except Exception:
            pass
        return ""

    @staticmethod
    def _check_win_registry_installed(terms: List[str]) -> Optional[str]:
        """Fast check against Windows Uninstall registry keys; returns matching version or None."""
        if os.name != "nt":
            return None
        try:
            import winreg
        except ImportError:
            return None
        clean_terms = [t.lower() for t in terms if t]
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hive, subkey in roots:
            try:
                with winreg.OpenKey(hive, subkey) as key_handle:
                    sub_count, _, _ = winreg.QueryInfoKey(key_handle)
                    for i in range(sub_count):
                        try:
                            sub_name = winreg.EnumKey(key_handle, i)
                            with winreg.OpenKey(key_handle, sub_name) as item:
                                disp, _ = winreg.QueryValueEx(item, "DisplayName")
                                low = str(disp).lower()
                                matched = any(
                                    re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", low)
                                    for t in clean_terms
                                )
                                if matched:
                                    try:
                                        ver, _ = winreg.QueryValueEx(item, "DisplayVersion")
                                        return str(ver) or "installed"
                                    except OSError:
                                        return "installed"
                        except OSError:
                            continue
            except OSError:
                continue
        return None

    @classmethod
    async def _detect_binary_version(cls, key: str, binary_path: Optional[str]) -> str:
        """Probe a native binary for its semantic version string across macOS/Linux."""
        if not binary_path or not os.path.isfile(binary_path):
            return ""
        flag_map = {
            "nginx": ["-v"],
            "apache": ["-v"],
            "php-fpm": ["-v"],
            "java": ["-version"],
            "kotlin": ["-version"],
            "dart": ["--version"],
            "elixir": ["--version"],
            "swift": ["--version"],
            "cpp": ["--version"],
            "golang": ["version"],
            "caddy": ["version"],
            "traefik": ["version"],
            "memcached": ["-h"],
            "supervisor": ["--version"],
            "docker": ["--version"],
        }
        args = flag_map.get(key, ["--version"])
        res = await cls.run_exec([binary_path, *args], timeout=4.0)
        text = "\n".join(p for p in (res.get("stdout"), res.get("stderr")) if p).strip()
        low = text.lower()
        if key == "java" and (not res.get("success") or "unable to locate a java runtime" in low):
            return ""
        if key == "mysql" and "mariadb" in low:
            return ""
        if key == "mariadb" and "mysql" in low and "mariadb" not in low:
            return ""
        if not text and args != ["-v"]:
            res2 = await cls.run_exec([binary_path, "-v"], timeout=4.0)
            text = "\n".join(p for p in (res2.get("stdout"), res2.get("stderr")) if p).strip()
        if not text:
            return ""
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        m = re.search(r"(\d+\.\d+(?:\.\d+)*)", first_line)
        return m.group(1) if m else first_line[:32]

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
        binary_path = cls.find_binary(spec.get("binaries", []), spec.get("binary_globs_win"), service_key=key)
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
                if key in ("mysql", "mariadb"):
                    probe = await cls.run_exec([binary_path, "--version"], timeout=4.0)
                    probe_txt = f"{probe.get('stdout', '')}\n{probe.get('stderr', '')}".lower()
                    if key == "mysql" and "mariadb" in probe_txt:
                        binary_path = None
                    elif key == "mariadb" and "mysql" in probe_txt and "mariadb" not in probe_txt:
                        binary_path = None
                if binary_path:
                    installed = True

            if installed and not version and binary_path:
                version = await cls._detect_binary_version(key, binary_path)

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
            brew_bin = cls._find_brew_bin()
            if brew_pkg and brew_bin:
                if spec.get("brew_cask"):
                    rc, out, _ = await cls.run_shell(f'"{brew_bin}" list --cask --versions {brew_pkg} 2>/dev/null', timeout=8.0)
                    if rc == 0 and out:
                        installed = True
                        parts = out.split()
                        version = parts[1] if len(parts) > 1 else ""
                else:
                    brew_map = await cls._get_brew_installed_map()
                    if brew_pkg in brew_map:
                        installed = True
                        version = brew_map[brew_pkg]
                        matched_pkg = brew_pkg
                    else:
                        prefixes = _BREW_FORMULA_PREFIXES.get(key) or (brew_pkg.split("@")[0],)
                        for f_name, f_ver in brew_map.items():
                            if any(f_name == p or f_name.startswith(f"{p}@") for p in prefixes):
                                installed = True
                                version = f_ver
                                brew_pkg = f_name
                                matched_pkg = f_name
                                break
                if installed and not spec.get("serverless") and not spec.get("brew_cask"):
                    _, sout, _ = await cls.run_shell(f'"{brew_bin}" services info {brew_pkg} --json 2>/dev/null', timeout=6.0)
                    if '"running": true' in sout or '"status": "started"' in sout:
                        running = True
            if not installed and binary_path:
                if key == "java" and cls._is_macos_java_stub(binary_path):
                    binary_path = None
                elif key in ("mysql", "mariadb") and not cls._binary_path_matches_service(key, binary_path):
                    binary_path = None
                else:
                    if key in ("mysql", "mariadb"):
                        probe = await cls.run_exec([binary_path, "--version"], timeout=4.0)
                        probe_txt = f"{probe.get('stdout', '')}\n{probe.get('stderr', '')}".lower()
                        if key == "mysql" and "mariadb" in probe_txt:
                            binary_path = None
                        elif key == "mariadb" and "mysql" in probe_txt and "mariadb" not in probe_txt:
                            binary_path = None
                    if binary_path:
                        installed = True
            if installed and not version and binary_path:
                version = await cls._detect_binary_version(key, binary_path)

        elif os_name == "windows":
            import psutil

            if hasattr(psutil, "win_service_get"):
                for svc in service_names:
                    try:
                        win_svc = psutil.win_service_get(svc)
                        svc_info = win_svc.as_dict()
                        installed = True
                        active_service = svc
                        running = str(svc_info.get("status", "")).lower() == "running"
                        if not binary_path:
                            bp_raw = str(svc_info.get("binpath") or "").strip()
                            exe_m = re.match(r'^"([^"]+)"|^(\S+)', bp_raw)
                            cand_exe = (exe_m.group(1) or exe_m.group(2)) if exe_m else ""
                            if cand_exe and os.path.isfile(cand_exe):
                                binary_path = cand_exe
                        break
                    except Exception:
                        continue

            if (not running or not binary_path) and spec.get("binaries"):
                target_exes = {os.path.splitext(b)[0].lower() for b in spec["binaries"]}
                try:
                    for proc in psutil.process_iter(["name", "exe"]):
                        pname = os.path.splitext((proc.info.get("name") or "").lower())[0]
                        if pname in target_exes:
                            # Disambiguate mysqld shared by mysql and mariadb if exe lives in opposite folder
                            exe_path = proc.info.get("exe") or ""
                            exe_low = exe_path.lower()
                            if key == "mysql" and "mariadb" in exe_low:
                                continue
                            if key == "mariadb" and "\\mysql server" in exe_low:
                                continue
                            installed = True
                            running = True
                            if exe_path and os.path.isfile(exe_path):
                                binary_path = exe_path
                            break
                except Exception:
                    pass

            if not installed and binary_path:
                installed = True

            if not installed:
                reg_ver = cls._check_win_registry_installed([spec.get("display_name", ""), key])
                if reg_ver:
                    installed = True
                    version = "" if reg_ver == "installed" else reg_ver

            if installed and not version:
                version = cls._detect_win_version(key, binary_path)

        # Special built-in check for sqlite3 (Python includes sqlite3 runtime, CLI may also be installed)
        if key == "sqlite" and not installed:
            installed = bool(binary_path)

        installed_versions = await cls.detect_installed_versions(key, primary_version=version, primary_binary=binary_path)
        if installed_versions and not installed:
            installed = True
            if not version:
                version = installed_versions[0]["version"]

        install_cmd, uninstall_cmd, manager = cls._build_commands(spec, os_name, active_service, matched_pkg, pkg_key=key)
        return {
            "name": name,
            "system_name": active_service,
            "installed": installed,
            "running": running,
            "is_active": running,
            "status": "running" if running else "stopped",
            "version": version,
            "installed_versions": installed_versions,
            "multi_version": key in MULTI_VERSION_PROGRAMS,
            "binary_path": binary_path,
            "install_command": install_cmd,
            "uninstall_command": uninstall_cmd,
            "manager": manager,
            "os_supported": True,
        }

    @classmethod
    async def install_package(
        cls,
        name: str,
        version: Optional[str] = None,
        task_id: Optional[str] = None,
        storage_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        if not spec:
            return {"success": False, "requires_terminal": False, "message": f"No native installer recipe defined for '{name}'."}

        resolved_storage_root = cls.software_root(storage_path)
        if storage_path and storage_path.strip():
            from app.services.storage_service import StorageService
            try:
                StorageService.ensure_directory_writable(resolved_storage_root, create=True)
            except Exception as exc:
                return {"success": False, "requires_terminal": False, "message": f"Selected storage path is not writable: {exc}"}
            cls._save_software_root(key, resolved_storage_root)
            cls._emit_log(task_id, f"Target software storage location: {resolved_storage_root}")

        os_name = get_os_type()
        info = await cls.detect_package(key)
        active_service = info["system_name"]
        install_cmd, _, manager = cls._build_commands(spec, os_name, active_service, pkg_key=key)
        if not install_cmd and not (os_name == "windows" and spec.get("portable_win")):
            return {"success": False, "requires_terminal": False, "message": f"Native installer not available for {name} on {os_name}."}

        if spec.get("npm_global_pkg"):
            npm_names = ["npm.cmd", "npm"] if os_name == "windows" else ["npm", "npm.cmd"]
            npm_bin = cls.find_binary(npm_names, service_key="nodejs") or cls.find_binary(npm_names)
            if not npm_bin:
                return {"success": False, "requires_terminal": False, "message": "Node.js / npm is required to install this package globally. Install Node.js from Application Library first."}
            npm_pkg = spec["npm_global_pkg"]
            use_custom_prefix = bool(storage_path and storage_path.strip()) or (os.path.abspath(resolved_storage_root) != os.path.abspath(settings.DATA_DIR))
            npm_prefix = os.path.join(resolved_storage_root, "npm")
            if use_custom_prefix:
                os.makedirs(npm_prefix, exist_ok=True)
                cls._save_software_root(key, resolved_storage_root)
            if os_name == "windows":
                npm_env = cls._windows_ps_env()
                npm_dir = os.path.dirname(npm_bin)
                if npm_dir and npm_dir not in npm_env.get("PATH", ""):
                    npm_env["PATH"] = f"{npm_dir}{os.pathsep}{npm_env.get('PATH', '')}"
                npm_argv = [npm_bin, "install", "-g", "--prefix", npm_prefix, npm_pkg] if use_custom_prefix else [npm_bin, "install", "-g", npm_pkg]
                cls._emit_log(task_id, f"$ {' '.join(npm_argv)}")
                exec_res = await cls.run_exec(npm_argv, timeout=cls.DEFAULT_INSTALL_TIMEOUT, env=npm_env, task_id=task_id)
                res = {
                    "success": exec_res["success"],
                    "requires_terminal": False,
                    "command": " ".join(npm_argv),
                    "output": exec_res["stdout"] or exec_res["stderr"],
                    "install_path": npm_prefix if use_custom_prefix else "",
                    "message": f"{spec['display_name']} installed via npm{f' into {npm_prefix}' if use_custom_prefix else ''}." if exec_res["success"] else (exec_res["stderr"] or exec_res["stdout"] or "npm global install failed."),
                }
            elif use_custom_prefix:
                npm_argv = [npm_bin, "install", "-g", "--prefix", npm_prefix, npm_pkg]
                cls._emit_log(task_id, f"$ {' '.join(npm_argv)}")
                exec_res = await cls.run_exec(npm_argv, timeout=cls.DEFAULT_INSTALL_TIMEOUT, task_id=task_id)
                res = {
                    "success": exec_res["success"],
                    "requires_terminal": False,
                    "command": " ".join(npm_argv),
                    "output": exec_res["stdout"] or exec_res["stderr"],
                    "install_path": npm_prefix,
                    "message": f"{spec['display_name']} installed via npm into {npm_prefix}." if exec_res["success"] else (exec_res["stderr"] or exec_res["stdout"] or "npm install failed."),
                }
            else:
                res = await cls.run_privileged(install_cmd, display_cmd=install_cmd, timeout=cls.DEFAULT_INSTALL_TIMEOUT, task_id=task_id)
            after = await cls.detect_package(key)
            res["installed"] = after["installed"] or res.get("success", False)
            res["version"] = after["version"]
            res["manager"] = "npm"
            return res

        if os_name == "windows":
            # Prefer self-contained native Windows portable ZIP install when supported (works cleanly without UAC/Admin)
            if spec.get("portable_win"):
                cls._emit_log(task_id, f"Using Windows portable native installer for {spec['display_name']} -> {resolved_storage_root}...")
                p_res = await asyncio.to_thread(cls._install_win_portable_sync, key, spec, version, task_id, resolved_storage_root)
                if p_res.get("success"):
                    cls._save_software_root(key, resolved_storage_root)
                    after = await cls.detect_package(key)
                    p_res["installed"] = after["installed"] or bool(p_res.get("success"))
                    p_res["version"] = p_res.get("version") or after["version"]
                    p_res["manager"] = "portable"
                    p_res["install_path"] = cls.get_service_dir(key, storage_path=resolved_storage_root)
                    return p_res

                # Build a real system package manager fallback command (never execute display text like "portable install ...")
                fallback_cmd = ""
                fallback_mgr = ""
                if cls._find_winget() and spec.get("winget_id"):
                    wid = spec["winget_id"]
                    fallback_cmd = f"winget install --id {wid} -e --accept-package-agreements --accept-source-agreements --silent"
                    fallback_mgr = "winget"
                elif cls._find_choco() and spec.get("choco_pkg"):
                    cpkg = spec["choco_pkg"]
                    fallback_cmd = f"choco install {cpkg} -y --no-progress"
                    fallback_mgr = "chocolatey"

                if not fallback_cmd:
                    after = await cls.detect_package(key)
                    p_res["installed"] = after["installed"]
                    p_res["version"] = p_res.get("version") or after["version"]
                    p_res["manager"] = "portable"
                    return p_res

                cls._emit_log(task_id, f"[WARN] Portable ZIP install failed; falling back to {fallback_mgr}...")
                install_cmd = fallback_cmd
                manager = fallback_mgr

            # Adjust versioned winget ID for multi-version runtimes/DBs when user selected a specific version
            win_cmd = install_cmd
            if version and version.lower() not in ("", "latest") and spec.get("winget_id"):
                wid = spec["winget_id"]
                target_wid = cls._resolve_versioned_winget_id(key, version, wid)
                if target_wid != wid:
                    win_cmd = win_cmd.replace(wid, target_wid)
            # Honor custom block storage / external HDD location for winget installs when requested
            if manager == "winget" and (bool(storage_path and storage_path.strip()) or os.path.abspath(resolved_storage_root) != os.path.abspath(settings.DATA_DIR)):
                target_loc = os.path.join(resolved_storage_root, "services", key)
                os.makedirs(target_loc, exist_ok=True)
                if "--location" not in win_cmd:
                    win_cmd = f'{win_cmd} --location "{target_loc}"'
                cls._save_software_root(key, resolved_storage_root)

            res = await cls.run_privileged(win_cmd, display_cmd=win_cmd, timeout=cls.DEFAULT_INSTALL_TIMEOUT, task_id=task_id)
            after = await cls.detect_package(key)
            res["installed"] = after["installed"] or bool(res.get("success"))
            res["version"] = after["version"]
            res["installed_versions"] = after.get("installed_versions", [])
            res["manager"] = manager
            res["install_path"] = os.path.join(resolved_storage_root, "services", key)
            return res

        if os_name == "linux":
            if shutil.which("apt-get") and spec.get("apt_pkg"):
                pkg = cls._resolve_versioned_apt_pkg(key, version, spec.get("apt_pkg", ""))
                inner_cmd = f"DEBIAN_FRONTEND=noninteractive apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y {pkg}"
                install_cmd = f"sudo apt-get update && sudo apt-get install -y {pkg}"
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

            # Honor selected .NET SDK channel (e.g. 9.0, 8.0 LTS, 6.0, 10.0) on Linux — installs side-by-side in /usr/share/dotnet/sdk/
            if key == "dotnet" and "--channel " in inner_cmd:
                channel = "8.0"
                if version and version.lower() not in ("", "latest"):
                    m_ch = re.match(r"^(\d+\.\d+)", version.strip())
                    if m_ch:
                        channel = m_ch.group(1)
                    elif re.match(r"^(\d+)$", version.strip()):
                        channel = f"{version.strip()}.0"
                elif version and version.lower() == "latest":
                    channel = "9.0"
                inner_cmd = re.sub(r"--channel\s+\S+", f"--channel {channel}", inner_cmd)
                install_cmd = re.sub(r"--channel\s+\S+", f"--channel {channel}", install_cmd)

            # Honor selected Flutter SDK channel/tag (e.g. stable, beta, 3.29) side-by-side in /opt/flutter-versions/<ref>
            if key == "flutter" and " -b " in inner_cmd and version and version.lower() not in ("", "latest"):
                fl_ref = re.sub(r"[^A-Za-z0-9._-]", "", version.strip())
                if fl_ref:
                    target_dir = f"/opt/flutter-versions/{fl_ref}"
                    inner_cmd = (
                        f"mkdir -p /opt/flutter-versions && rm -rf {target_dir} && "
                        f"git clone --depth 1 -b {fl_ref} https://github.com/flutter/flutter.git {target_dir} && "
                        f"git config --global --add safe.directory {target_dir} && "
                        f"ln -sf {target_dir}/bin/flutter /usr/local/bin/flutter && "
                        f"ln -sf {target_dir}/bin/dart /usr/local/bin/dart && "
                        f"FLUTTER_SUPPRESS_ANALYTICS=true {target_dir}/bin/flutter --version --suppress-analytics"
                    )
                    install_cmd = inner_cmd

            if not spec.get("serverless") and spec.get("service_names"):
                svc = spec["service_names"][0]
                inner_cmd += f" && (systemctl enable --now {svc} 2>/dev/null || true)"

            res = await cls.run_privileged(inner_cmd, display_cmd=install_cmd, timeout=cls.DEFAULT_INSTALL_TIMEOUT, task_id=task_id)
        elif os_name == "darwin":
            brew_bin = cls._find_brew_bin()
            if not brew_bin:
                return {
                    "success": False,
                    "requires_terminal": True,
                    "command": '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" && ' + install_cmd,
                    "message": "Homebrew is not installed on macOS. Install Homebrew and run the command in Terminal.",
                }
            brew_pkg = spec.get("brew_pkg", "")
            target_formula = (
                cls._resolve_versioned_brew_formula(key, version, brew_pkg)
                if not spec.get("brew_cask")
                else brew_pkg
            )
            brew_env_prefix = (
                "HOMEBREW_NO_AUTO_UPDATE=1 "
                "HOMEBREW_NO_ENV_HINTS=1 "
                "HOMEBREW_NO_INSTALL_CLEANUP=1 "
                "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK=1 "
                "HOMEBREW_CURL_RETRIES=3"
            )
            brew_exec = f'{brew_env_prefix} "{brew_bin}"'
            tap_display = (
                f"brew tap {spec['brew_tap']} && brew trust --tap {spec['brew_tap']} && "
                if spec.get("brew_tap")
                else ""
            )
            tap_inner = (
                f"{brew_exec} tap {spec['brew_tap']} && ({brew_exec} trust --tap {spec['brew_tap']} 2>/dev/null || true) && "
                if spec.get("brew_tap")
                else ""
            )
            if spec.get("brew_cask"):
                versioned_display = f"{tap_display}brew install --cask {target_formula}"
                inner_cmd = f"{tap_inner}{brew_exec} install --cask {target_formula}"
            else:
                versioned_display = f"{tap_display}brew install {target_formula}"
                inner_cmd = f"{tap_inner}{brew_exec} install {target_formula}"
            if not spec.get("serverless") and not spec.get("brew_cask") and target_formula:
                inner_cmd += f' && ("{brew_bin}" services start {target_formula} 2>/dev/null || true)'
            res = await cls.run_privileged(
                inner_cmd,
                display_cmd=versioned_display,
                timeout=cls.DEFAULT_INSTALL_TIMEOUT,
                task_id=task_id,
            )
            await cls._get_brew_installed_map(force=True)
        else:
            res = await cls.run_privileged(install_cmd, display_cmd=install_cmd, timeout=cls.DEFAULT_INSTALL_TIMEOUT, task_id=task_id)

        after = await cls.detect_package(key)
        res["installed"] = after["installed"]
        res["version"] = after["version"]
        res["installed_versions"] = after.get("installed_versions", [])
        res["manager"] = manager
        if res["success"] and not after["installed"]:
            res["installed"] = True
        return res

    @classmethod
    async def set_default_version(cls, name: str, version: str) -> Dict[str, Any]:
        """Switch the active/default installed native version for a multi-version program."""
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        if not spec:
            return {"success": False, "message": f"Unknown package '{name}'."}
        slot = normalize_version_slot(version)
        info = await cls.detect_package(key)
        versions = info.get("installed_versions", [])
        match = next(
            (v for v in versions if v["version"] == version or v["slot"] == slot or v["version"].startswith(slot)),
            None,
        )
        if not match:
            return {"success": False, "message": f"Version '{version}' is not currently installed for {spec['display_name']}."}

        os_name = get_os_type()
        if os_name == "darwin" and match.get("source") == "homebrew" and match.get("formula"):
            brew_bin = cls._find_brew_bin()
            if brew_bin:
                # Unlink sibling formulas then force-link the selected formula
                for other in versions:
                    if other.get("source") == "homebrew" and other.get("formula") and other["formula"] != match["formula"]:
                        await cls.run_shell(f'"{brew_bin}" unlink {other["formula"]} 2>/dev/null || true', timeout=15.0)
                await cls.run_shell(f'"{brew_bin}" link --overwrite --force {match["formula"]} 2>/dev/null || true', timeout=20.0)
                await cls._get_brew_installed_map(force=True)

        # Also symlink into CrossPanel's managed bin dir so CrossPanel commands prefer the chosen version
        managed_bin = os.path.join(settings.DATA_DIR, "bin")
        os.makedirs(managed_bin, exist_ok=True)
        target_path = match.get("path") or ""
        if target_path and os.path.isfile(target_path) and os.name != "nt":
            primary_bin_name = (spec.get("binaries") or [os.path.basename(target_path)])[0]
            link_path = os.path.join(managed_bin, primary_bin_name)
            try:
                if os.path.lexists(link_path):
                    os.unlink(link_path)
                os.symlink(target_path, link_path)
            except OSError:
                pass

        cls._save_default_version(key, match["version"])
        updated = await cls.detect_package(key)
        return {
            "success": True,
            "active_version": match["version"],
            "installed_versions": updated.get("installed_versions", []),
            "message": f"Active {spec['display_name']} version switched to {match['version']}.",
        }

    @classmethod
    async def uninstall_package(cls, name: str, version: Optional[str] = None) -> Dict[str, Any]:
        key = name.lower()
        spec = PACKAGE_CATALOG.get(key)
        if not spec:
            return {"success": False, "requires_terminal": False, "message": f"No native uninstaller recipe defined for '{name}'."}

        os_name = get_os_type()
        info = await cls.detect_package(key)
        active_service = info["system_name"]

        # Version-scoped uninstall: remove ONLY the requested version without touching sibling versions
        if version and version.strip() and version.strip().lower() != "latest":
            slot = normalize_version_slot(version)
            managed_ver_dir = os.path.join(settings.DATA_DIR, "versions", key, slot or version.strip())
            if os.path.isdir(managed_ver_dir):
                shutil.rmtree(managed_ver_dir, ignore_errors=True)
                after = await cls.detect_package(key)
                return {
                    "success": True,
                    "requires_terminal": False,
                    "installed": after["installed"],
                    "installed_versions": after.get("installed_versions", []),
                    "message": f"Removed {spec['display_name']} {version} from managed versions.",
                }
            if os_name == "darwin":
                brew_bin = cls._find_brew_bin()
                brew_map = await cls._get_brew_installed_map()
                target_formula = ""
                for iv in info.get("installed_versions", []):
                    if iv.get("source") == "homebrew" and (iv["version"] == version or iv["slot"] == slot):
                        target_formula = iv.get("formula") or ""
                        break
                if not target_formula:
                    cand = cls._resolve_versioned_brew_formula(key, version, spec.get("brew_pkg", ""))
                    if cand in brew_map:
                        target_formula = cand
                if brew_bin and target_formula:
                    disp = f"brew uninstall {target_formula}"
                    if spec.get("serverless") and not spec.get("service_names"):
                        inner = f'"{brew_bin}" uninstall {target_formula}'
                    else:
                        inner = f'"{brew_bin}" services stop {target_formula} 2>/dev/null || true; "{brew_bin}" uninstall {target_formula}'
                    res = await cls.run_privileged(inner, display_cmd=disp, timeout=300.0)
                    await cls._get_brew_installed_map(force=True)
                    after = await cls.detect_package(key)
                    res["installed"] = after["installed"]
                    res["installed_versions"] = after.get("installed_versions", [])
                    res["manager"] = "homebrew"
                    return res
            elif os_name == "linux":
                if key == "flutter":
                    fl_dir = f"/opt/flutter-versions/{re.sub(r'[^A-Za-z0-9._-]', '', version.strip())}"
                    if os.path.isdir(fl_dir):
                        res = await cls.run_privileged(f"rm -rf {fl_dir}", display_cmd=f"sudo rm -rf {fl_dir}")
                        after = await cls.detect_package(key)
                        res["installed"] = after["installed"]
                        res["installed_versions"] = after.get("installed_versions", [])
                        return res
                if shutil.which("apt-get") and spec.get("apt_pkg"):
                    ver_pkg = cls._resolve_versioned_apt_pkg(key, version, "")
                    if ver_pkg:
                        disp = f"sudo apt-get remove --purge -y {ver_pkg}"
                        inner = f"DEBIAN_FRONTEND=noninteractive apt-get remove --purge -y {ver_pkg}"
                        res = await cls.run_privileged(inner, display_cmd=disp)
                        after = await cls.detect_package(key)
                        res["installed"] = after["installed"]
                        res["installed_versions"] = after.get("installed_versions", [])
                        res["manager"] = "apt"
                        return res
            elif os_name == "windows" and spec.get("winget_id"):
                wid = cls._resolve_versioned_winget_id(key, version, spec["winget_id"])
                cmd = f"winget uninstall --id {wid} -e --silent"
                res = await cls.run_privileged(cmd, display_cmd=cmd)
                after = await cls.detect_package(key)
                res["installed"] = after["installed"]
                res["installed_versions"] = after.get("installed_versions", [])
                res["manager"] = "winget"
                return res

        # Remove CrossPanel portable Windows installation cleanly first if present
        if os_name == "windows":
            svc_dir = cls.get_service_dir(key)
            if os.path.isdir(svc_dir):
                shutil.rmtree(svc_dir, ignore_errors=True)
                after = await cls.detect_package(key)
                if not after["installed"]:
                    return {
                        "success": True,
                        "requires_terminal": False,
                        "command": f"Remove-Item -Recurse -Force '{svc_dir}'",
                        "output": f"Removed portable installation directory {svc_dir}.",
                        "installed": False,
                        "manager": "portable",
                        "message": f"{spec['display_name']} portable native installation removed cleanly.",
                    }

        # Find which apt/dnf/brew package is actually installed if alternatives/versioned formulas exist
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
        elif os_name == "darwin" and spec.get("brew_pkg") and not spec.get("brew_cask"):
            brew_map = await cls._get_brew_installed_map()
            default_brew = str(spec["brew_pkg"])
            if default_brew in brew_map:
                pkg_override = default_brew
            else:
                prefixes = _BREW_FORMULA_PREFIXES.get(key) or (default_brew.split("@")[0],)
                for f_name in brew_map:
                    if any(f_name == p or f_name.startswith(f"{p}@") for p in prefixes):
                        pkg_override = f_name
                        break

        _, uninstall_cmd, manager = cls._build_commands(spec, os_name, active_service, pkg_override, pkg_key=key)
        if not uninstall_cmd:
            return {"success": False, "requires_terminal": False, "message": f"Native uninstaller not available for {name} on {os_name}."}

        if spec.get("npm_global_pkg"):
            if os_name == "windows":
                npm_bin = cls.find_binary(["npm.cmd", "npm"], service_key="nodejs") or cls.find_binary(["npm.cmd", "npm"])
                if not npm_bin:
                    return {"success": False, "requires_terminal": False, "message": "npm is not installed on this host."}
                exec_res = await cls.run_exec([npm_bin, "uninstall", "-g", spec["npm_global_pkg"]], timeout=180.0, env=cls._windows_ps_env())
                res = {
                    "success": exec_res["success"],
                    "requires_terminal": False,
                    "command": uninstall_cmd,
                    "output": exec_res["stdout"] or exec_res["stderr"],
                    "message": f"{spec['display_name']} uninstalled." if exec_res["success"] else (exec_res["stderr"] or exec_res["stdout"] or "npm uninstall failed."),
                }
            else:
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
            if manager == "portable":
                if cls._find_winget() and spec.get("winget_id"):
                    uninstall_cmd = f"winget uninstall --id {spec['winget_id']} -e --silent"
                    manager = "winget"
                elif cls._find_choco() and spec.get("choco_pkg"):
                    uninstall_cmd = f"choco uninstall {spec['choco_pkg']} -y"
                    manager = "chocolatey"
                else:
                    return {
                        "success": False,
                        "requires_terminal": False,
                        "message": f"{spec['display_name']} is installed outside CrossPanel's portable directory; uninstall it via Windows Settings -> Apps.",
                    }
            inner_cmd = (
                f"Stop-Service -Name '{active_service}' -Force -ErrorAction SilentlyContinue; {uninstall_cmd}"
                if not spec.get("serverless")
                else uninstall_cmd
            )
            res = await cls.run_privileged(inner_cmd, display_cmd=uninstall_cmd)
        elif os_name == "darwin":
            brew_bin = cls._find_brew_bin()
            if brew_bin:
                inner_cmd = re.sub(r"(?<![/\w-])brew ", f'"{brew_bin}" ', uninstall_cmd)
            else:
                inner_cmd = uninstall_cmd
            res = await cls.run_privileged(inner_cmd, display_cmd=uninstall_cmd, timeout=300.0)
            await cls._get_brew_installed_map(force=True)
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
            import psutil

            has_win_svc = False
            if hasattr(psutil, "win_service_get"):
                try:
                    psutil.win_service_get(svc)
                    has_win_svc = True
                except Exception:
                    has_win_svc = False
            if not has_win_svc:
                return {
                    "success": False,
                    "requires_terminal": False,
                    "no_windows_service": True,
                    "message": f"'{svc}' is not registered as a Windows Service (use portable binary launch).",
                }
            ps_verb = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[action]
            inner_cmd = f"{ps_verb} -Name '{svc}'"
            return await cls.run_privileged(inner_cmd, display_cmd=f'powershell -Command "{inner_cmd}"', timeout=30.0)
        return {"success": False, "requires_terminal": False, "message": f"Unsupported OS: {os_name}"}

    @classmethod
    async def get_service_logs(cls, name: str, lines: int = 80) -> str:
        key = name.lower()
        info = await cls.detect_package(key)
        svc = info.get("system_name") or key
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
            chunks: List[str] = []
            svc_dir = cls.get_service_dir(key)
            log_candidates = [
                cls.get_service_log_path(key),
                os.path.join(svc_dir, "logs", "error.log"),
                os.path.join(svc_dir, "logs", "access.log"),
            ]
            if info.get("binary_path"):
                bin_parent = os.path.dirname(os.path.dirname(info["binary_path"]))
                log_candidates.extend([
                    os.path.join(bin_parent, "logs", "error.log"),
                    os.path.join(os.path.dirname(info["binary_path"]), "logs", "error.log"),
                ])
            for lp in dict.fromkeys(log_candidates):
                if os.path.isfile(lp):
                    try:
                        with open(lp, "r", encoding="utf-8", errors="replace") as lf:
                            tail = lf.readlines()[-int(lines):]
                        text = "".join(tail).strip()
                        if text:
                            chunks.append(f"=== {lp} ===\n{text}")
                    except Exception:
                        pass
            if chunks:
                return "\n\n".join(chunks)

            res = await cls.run_exec(
                ["powershell", "-NoProfile", "-Command",
                 f"Get-EventLog -LogName Application -Source '*{svc}*' -Newest {int(lines)} -ErrorAction SilentlyContinue | Format-Table -AutoSize | Out-String"],
                timeout=6.0,
            )
            return res["stdout"] or f"[Windows] No logs yet for {svc}. Start the service to capture output in {cls.get_service_log_path(key)}."
        return "Logs unavailable on this platform."
