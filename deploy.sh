#!/usr/bin/env bash
# ==============================================================================
# CrossPanel VPS & Production Deployment Script (Linux / macOS)
# ==============================================================================
# Supports:
#   1. Automatic software checks & installation (Git, Python 3.10+, Node.js 18+, Docker, Nginx)
#   2. Standalone download/bootstrap from Git (https://github.com/novhun/crosspanel.git) & deploy
#   3. Remote VPS deployment over SSH (Docker Compose or Native Systemd + Nginx)
#   4. Direct on-VPS / local production deployment via Docker Compose
#   5. Direct on-VPS native Linux deployment via Systemd + Nginx + Certbot SSL
# ==============================================================================
set -euo pipefail

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
    ROOT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
else
    ROOT_DIR="$(pwd)"
fi
cd "$ROOT_DIR"

# Colors
if [ -t 1 ]; then
    RED="\033[0;31m"
    GREEN="\033[0;32m"
    YELLOW="\033[1;33m"
    BLUE="\033[0;34m"
    CYAN="\033[0;36m"
    BOLD="\033[1m"
    RESET="\033[0m"
else
    RED="" GREEN="" YELLOW="" BLUE="" CYAN="" BOLD="" RESET=""
fi

log_info()    { echo -e "${BLUE}[INFO]${RESET} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${RESET} $1"; }
log_warn()    { echo -e "${YELLOW}[WARN]${RESET} $1"; }
log_error()   { echo -e "${RED}[ERROR]${RESET} $1"; }

# Default options
ACTION=""
VPS_HOST="${VPS_HOST:-}"
SSH_PORT="${SSH_PORT:-22}"
SSH_KEY="${SSH_KEY:-}"
REMOTE_DIR="${REMOTE_DIR:-/opt/crosspanel}"
INSTALL_DIR_SET=false
DEPLOY_MODE="${DEPLOY_MODE:-docker}"
DEPLOY_MODE_SET=false
DOMAIN="${DOMAIN:-}"
ENABLE_SSL=false
CONFIGURE_FIREWALL=true
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
REPO_URL="${REPO_URL:-https://github.com/novhun/crosspanel.git}"
BRANCH="${BRANCH:-master}"
BRANCH_SET=false
RELEASE_VERSION="${RELEASE_VERSION:-}"
RESOLVED_REF=""
RESOLVED_REF_TYPE="branch"
FROM_GIT=false
AUTO_INSTALL=true
GIT_BIN=""
PYTHON_BIN=""
PYTHON_VERSION_FALLBACK="3.12.10"
NODE_BIN=""
NODE_VERSION_FALLBACK="22.16.0"

show_banner() {
    echo -e "${CYAN}${BOLD}"
    echo "===================================================="
    echo "        CrossPanel VPS Deployment Manager           "
    echo "===================================================="
    echo -e "${RESET}"
}

show_help() {
    show_banner
    cat <<EOF
Usage: ./deploy.sh <command> [options]

Commands:
  git, bootstrap  Check/install Git, select/download release or latest from Git, and deploy
  releases, versions
                  List available GitHub Releases and Git tags for deployment
  check, doctor   Check required software (Git, Python, Node, Docker, Nginx) & install missing tools
  vps, remote     Deploy CrossPanel from this machine to a remote Linux VPS via SSH
  docker          Deploy/update on current host/VPS using Docker Compose
  native          Deploy/update natively on Linux VPS (Systemd + optional Nginx/SSL)
  status          Check deployment status (local or remote with --host)
  logs            Stream deployment logs (local or remote with --host)
  update          Ensure Git, download latest or selected release from GitHub, and redeploy
  install-git     Ensure Git is installed on this host
  install-python  Ensure Python 3.10+ (with venv & pip) is installed on this host
  install-node    Ensure Node.js 18+ (with npm) is installed on this host
  help            Show this help message

Options:
  --version <ver>, --release <ver>
                        Release version/tag to download & deploy:
                        'latest' (or 'last'), 'select' (interactive menu),
                        a specific tag (e.g. v1.2.0), or a branch (e.g. master)
  --repo <url>          Git repository URL (default: https://github.com/novhun/crosspanel.git)
  --branch <branch>     Git branch to clone/pull (default: master)
  --from-git            Clone or pull latest from Git before deploying
  --dir <path>          Install directory (local Git clone or remote VPS dir, default: /opt/crosspanel)
  --mode <docker|native>
                        Deployment mode for git/vps commands (default: auto/docker)
  --host <user@ip>      Remote VPS SSH target (e.g. root@203.0.113.10)
  --port <port>         Remote SSH port (default: 22)
  --key <path>          Path to SSH private key (.pem / id_ed25519)
  --domain <domain>     Domain name for Nginx reverse proxy (native mode)
  --ssl                 Provision Let's Encrypt SSL via Certbot (requires --domain)
  --no-firewall         Skip UFW firewall rule configuration
  --no-install          For 'check'/'doctor': audit software only without auto-installing

Examples:
  # 1. List all available release versions & tags
  ./deploy.sh releases

  # 2. One-line fresh VPS install of the latest release from Git
  curl -fsSL https://raw.githubusercontent.com/novhun/crosspanel/master/deploy.sh | bash -s -- git --version latest --mode native

  # 3. Interactive release version selector + deploy
  ./deploy.sh git --version select --mode native

  # 4. Deploy a specific release tag (e.g. v1.2.0) or latest release
  ./deploy.sh git --version v1.2.0 --mode docker
  ./deploy.sh native --version latest --domain panel.example.com --ssl

  # 5. Update an existing deployment to latest release or specific version
  ./deploy.sh update --version latest
  ./deploy.sh update --version v1.2.0

  # 6. Check & auto-install required software (Git, Python 3.10+, Node.js 18+)
  ./deploy.sh check
EOF
}

parse_args() {
    if [ $# -eq 0 ]; then
        if ! is_crosspanel_repo "$ROOT_DIR"; then
            ACTION="git"
            return 0
        fi
        if [ -t 0 ]; then
            ACTION="menu"
            return 0
        fi
        show_help
        exit 0
    fi

    case "$1" in
        help|--help|-h)
            show_help
            exit 0
            ;;
        git|bootstrap|releases|versions|check|doctor|vps|remote|docker|native|systemd|status|logs|update|install-git|install-python|install-node)
            ACTION="$1"
            shift
            ;;
        *)
            log_error "Unknown command: $1"
            show_help
            exit 1
            ;;
    esac

    while [ $# -gt 0 ]; do
        case "$1" in
            --repo)
                REPO_URL="${2:-https://github.com/novhun/crosspanel.git}"
                shift 2
                ;;
            --branch)
                BRANCH="${2:-master}"
                BRANCH_SET=true
                shift 2
                ;;
            --version|--release)
                RELEASE_VERSION="${2:-latest}"
                FROM_GIT=true
                shift 2
                ;;
            --from-git)
                FROM_GIT=true
                shift
                ;;
            --host)
                VPS_HOST="${2:-}"
                shift 2
                ;;
            --port)
                SSH_PORT="${2:-22}"
                shift 2
                ;;
            --key|-i)
                SSH_KEY="${2:-}"
                shift 2
                ;;
            --dir)
                REMOTE_DIR="${2:-/opt/crosspanel}"
                INSTALL_DIR_SET=true
                shift 2
                ;;
            --mode)
                DEPLOY_MODE="${2:-docker}"
                DEPLOY_MODE_SET=true
                shift 2
                ;;
            --domain)
                DOMAIN="${2:-}"
                shift 2
                ;;
            --ssl)
                ENABLE_SSL=true
                shift
                ;;
            --no-firewall)
                CONFIGURE_FIREWALL=false
                shift
                ;;
            --no-install)
                AUTO_INSTALL=false
                shift
                ;;
            --help|-h)
                show_help
                exit 0
                ;;
            *)
                log_error "Unknown option: $1"
                exit 1
                ;;
        esac
    done
}

build_ssh_opts() {
    SSH_OPTS=(-p "$SSH_PORT" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
    if [ -n "$SSH_KEY" ]; then
        SSH_OPTS+=(-i "$SSH_KEY")
    fi
}

generate_secret_key() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32
    elif command -v python3 >/dev/null 2>&1; then
        python3 -c "import secrets; print(secrets.token_hex(32))"
    else
        date +%s%N | sha256sum 2>/dev/null | awk '{print $1}' || echo "crosspanel-prod-$(date +%s)"
    fi
}

ensure_env_file() {
    local sed_in_place
    if [ "$(uname -s)" = "Darwin" ]; then
        sed_in_place="darwin"
    else
        sed_in_place="gnu"
    fi

    _set_env_kv() {
        local file="$1" key="$2" val="$3"
        if grep -q "^${key}=" "$file"; then
            if [ "$sed_in_place" = "darwin" ]; then
                sed -i '' "s|^${key}=.*|${key}=${val}|" "$file"
            else
                sed -i "s|^${key}=.*|${key}=${val}|" "$file"
            fi
        else
            echo "${key}=${val}" >> "$file"
        fi
    }

    if [ ! -f "$ROOT_DIR/.env" ]; then
        if [ -f "$ROOT_DIR/.env.example" ]; then
            log_info "Creating .env from .env.example..."
            cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
            local new_key
            new_key="$(generate_secret_key)"
            _set_env_kv "$ROOT_DIR/.env" "SECRET_KEY" "${new_key}"
            _set_env_kv "$ROOT_DIR/.env" "APP_ENV" "\"production\""
            _set_env_kv "$ROOT_DIR/.env" "DEBUG" "false"
            _set_env_kv "$ROOT_DIR/.env" "SHOW_DEMO_ACCOUNTS" "false"
            log_success "Generated production .env with unique SECRET_KEY (Quick Demo Accounts disabled)."
        else
            log_warn ".env.example not found; creating minimal production .env..."
            cat > "$ROOT_DIR/.env" <<EOF
APP_ENV="production"
DEBUG=false
SHOW_DEMO_ACCOUNTS=false
SECRET_KEY=$(generate_secret_key)
EOF
        fi
    else
        log_info "Existing .env detected; enforcing production mode flags..."
        _set_env_kv "$ROOT_DIR/.env" "APP_ENV" "\"production\""
        _set_env_kv "$ROOT_DIR/.env" "DEBUG" "false"
        _set_env_kv "$ROOT_DIR/.env" "SHOW_DEMO_ACCOUNTS" "false"
    fi
}

get_compose_cmd() {
    if docker compose version >/dev/null 2>&1; then
        echo "docker compose"
    elif command -v docker-compose >/dev/null 2>&1; then
        echo "docker-compose"
    else
        echo ""
    fi
}

detect_public_ip() {
    local ip="" url=""
    for url in "https://api.ipify.org" "https://ifconfig.me/ip" "https://icanhazip.com" "https://checkip.amazonaws.com"; do
        if command -v curl >/dev/null 2>&1; then
            ip="$(curl -4fsSL --connect-timeout 2 --max-time 3 "$url" 2>/dev/null | tr -d '[:space:]' || true)"
        elif command -v wget >/dev/null 2>&1; then
            ip="$(wget -4qO- --timeout=3 "$url" 2>/dev/null | tr -d '[:space:]' || true)"
        fi
        if [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
            echo "$ip"
            return 0
        fi
        ip=""
    done
    return 0
}

detect_local_ip() {
    local ip=""
    if command -v hostname >/dev/null 2>&1 && [ "$(uname -s)" = "Linux" ]; then
        ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
    elif [ "$(uname -s)" = "Darwin" ]; then
        ip="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
    fi
    if [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
        echo "$ip"
    fi
}

print_access_urls() {
    local public_ip local_ip
    public_ip="$(detect_public_ip)"
    local_ip="$(detect_local_ip)"

    if [ -n "$DOMAIN" ]; then
        if [ "$ENABLE_SSL" = true ]; then
            echo " * Domain Panel URL:              https://${DOMAIN}"
        else
            echo " * Domain Panel URL:              http://${DOMAIN}"
        fi
    fi

    if [ -n "$public_ip" ]; then
        echo " * Public IP:                     ${public_ip}"
        echo " * Public Web UI (Single-Port):   http://${public_ip}:${BACKEND_PORT}/"
        echo " * Public Frontend SSR Web UI:    http://${public_ip}:${FRONTEND_PORT}"
        echo " * Public Backend API & Docs:     http://${public_ip}:${BACKEND_PORT}/docs"
    elif [ -n "$local_ip" ]; then
        echo " * Network IP:                    ${local_ip}"
        echo " * Network Web UI (Single-Port):  http://${local_ip}:${BACKEND_PORT}/"
        echo " * Network Frontend SSR Web UI:   http://${local_ip}:${FRONTEND_PORT}"
        echo " * Network Backend API & Docs:    http://${local_ip}:${BACKEND_PORT}/docs"
    fi

    echo " * Local Web UI (Single-Port):    http://localhost:${BACKEND_PORT}/"
    echo " * Local Frontend SSR Web UI:     http://localhost:${FRONTEND_PORT}"
    echo " * Local Backend API & Docs:      http://localhost:${BACKEND_PORT}/docs"
}

deploy_docker_local() {
    show_banner
    ensure_repo_from_git "$FROM_GIT"
    log_info "Deploying CrossPanel via Docker Compose..."

    ensure_docker

    local compose_cmd
    compose_cmd="$(get_compose_cmd)"
    if [ -z "$compose_cmd" ]; then
        log_error "Docker Compose plugin or docker-compose binary not found."
        exit 1
    fi

    ensure_env_file
    mkdir -p "$ROOT_DIR/data/projects" "$ROOT_DIR/data/playbooks"

    log_info "Building and starting containers..."
    $compose_cmd up -d --build --remove-orphans

    log_info "Waiting for backend health check..."
    local attempts=0
    local healthy=false
    while [ $attempts -lt 20 ]; do
        if command -v curl >/dev/null 2>&1 && curl -fsS "http://127.0.0.1:${BACKEND_PORT}/healthz" >/dev/null 2>&1; then
            healthy=true
            break
        fi
        attempts=$((attempts + 1))
        sleep 2
    done

    echo ""
    $compose_cmd ps
    echo ""
    if [ "$healthy" = true ]; then
        log_success "CrossPanel Docker deployment is live and healthy!"
    else
        log_warn "Containers started, but backend health check did not respond within 40s. Check '$compose_cmd logs'."
    fi
    print_access_urls
}

run_privileged() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    else
        log_error "Root privileges required for: $*"
        exit 1
    fi
}

try_privileged() {
    if [ "$(id -u)" -eq 0 ]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    elif command -v doas >/dev/null 2>&1; then
        doas "$@"
    else
        return 1
    fi
}

# ==============================================================================
# Software Detection & Auto-Installation Helpers (Git, curl, Docker, Nginx)
# ==============================================================================
ensure_curl() {
    if command -v curl >/dev/null 2>&1; then
        return 0
    fi
    local os_name
    os_name="$(uname -s)"
    log_warn "curl was not found. Attempting automatic installation..."
    if [ "$os_name" = "Linux" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y curl ca-certificates || true
        elif command -v dnf >/dev/null 2>&1; then
            try_privileged dnf install -y curl ca-certificates || true
        elif command -v yum >/dev/null 2>&1; then
            try_privileged yum install -y curl ca-certificates || true
        elif command -v pacman >/dev/null 2>&1; then
            try_privileged pacman -Sy --noconfirm curl ca-certificates || true
        elif command -v zypper >/dev/null 2>&1; then
            try_privileged zypper --non-interactive install curl ca-certificates || true
        elif command -v apk >/dev/null 2>&1; then
            try_privileged apk add --no-cache curl ca-certificates || true
        fi
    elif [ "$os_name" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
        brew install curl || true
    fi
    command -v curl >/dev/null 2>&1
}

git_is_usable() {
    local cmd="$1"
    command -v "$cmd" >/dev/null 2>&1 || [ -x "$cmd" ] || return 1
    "$cmd" --version >/dev/null 2>&1
}

find_git() {
    local cmd resolved
    for cmd in git /opt/homebrew/bin/git /usr/local/bin/git /usr/bin/git "$HOME/.local/bin/git"; do
        if git_is_usable "$cmd"; then
            resolved="$(command -v "$cmd" 2>/dev/null || echo "$cmd")"
            echo "$resolved"
            return 0
        fi
    done
    return 1
}

install_git() {
    local os_name
    os_name="$(uname -s)"
    log_warn "Git was not found. Attempting automatic installation..."

    if [ "$os_name" = "Darwin" ]; then
        local brew_bin=""
        if command -v brew >/dev/null 2>&1; then
            brew_bin="brew"
        elif [ -x /opt/homebrew/bin/brew ]; then
            brew_bin="/opt/homebrew/bin/brew"
        elif [ -x /usr/local/bin/brew ]; then
            brew_bin="/usr/local/bin/brew"
        fi

        if [ -n "$brew_bin" ]; then
            log_info "Installing Git via Homebrew..."
            "$brew_bin" install git || true
            export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
        elif command -v xcode-select >/dev/null 2>&1; then
            log_info "Triggering Xcode Command Line Tools installation for Git..."
            xcode-select --install 2>/dev/null || true
            log_warn "Complete the Xcode Command Line Tools dialog if prompted, then re-run this script."
        fi
    elif [ "$os_name" = "Linux" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            log_info "Installing Git via apt-get..."
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y git ca-certificates curl || true
        elif command -v dnf >/dev/null 2>&1; then
            log_info "Installing Git via dnf..."
            try_privileged dnf install -y git ca-certificates curl || true
        elif command -v yum >/dev/null 2>&1; then
            log_info "Installing Git via yum..."
            try_privileged yum install -y git ca-certificates curl || true
        elif command -v pacman >/dev/null 2>&1; then
            log_info "Installing Git via pacman..."
            try_privileged pacman -Sy --noconfirm git ca-certificates curl || true
        elif command -v zypper >/dev/null 2>&1; then
            log_info "Installing Git via zypper..."
            try_privileged zypper --non-interactive install git ca-certificates curl || true
        elif command -v apk >/dev/null 2>&1; then
            log_info "Installing Git via apk..."
            try_privileged apk add --no-cache git ca-certificates curl || true
        fi
    fi
}

ensure_git() {
    GIT_BIN="$(find_git 2>/dev/null || true)"
    if [ -z "$GIT_BIN" ]; then
        install_git
        GIT_BIN="$(find_git 2>/dev/null || true)"
    fi

    if [ -z "$GIT_BIN" ]; then
        log_error "Unable to find or install Git."
        log_error "Install Git manually (https://git-scm.com/downloads) and retry."
        exit 1
    fi

    export PATH="$(dirname "$GIT_BIN"):$PATH"
    log_info "Using Git: ${GIT_BIN} ($("$GIT_BIN" --version 2>&1))"
}

ensure_docker() {
    local compose_cmd
    compose_cmd="$(get_compose_cmd)"
    if command -v docker >/dev/null 2>&1 && [ -n "$compose_cmd" ]; then
        return 0
    fi

    local os_name
    os_name="$(uname -s)"
    if [ "$os_name" = "Linux" ]; then
        log_warn "Docker (with Compose) was not found. Attempting automatic installation..."
        ensure_curl || true
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL https://get.docker.com | try_privileged sh || true
        elif command -v apt-get >/dev/null 2>&1; then
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y docker.io docker-compose-plugin || try_privileged apt-get install -y docker.io docker-compose || true
        elif command -v dnf >/dev/null 2>&1; then
            try_privileged dnf install -y docker docker-compose-plugin || true
        fi
        if command -v systemctl >/dev/null 2>&1; then
            try_privileged systemctl enable --now docker >/dev/null 2>&1 || true
        fi
        if [ "$(id -u)" -ne 0 ] && command -v usermod >/dev/null 2>&1; then
            try_privileged usermod -aG docker "$(whoami)" >/dev/null 2>&1 || true
        fi
    else
        log_error "Docker is not installed on ${os_name}."
        log_error "Install Docker Desktop (or Colima/OrbStack) or deploy with '--mode native'."
        exit 1
    fi

    compose_cmd="$(get_compose_cmd)"
    if ! command -v docker >/dev/null 2>&1 || [ -z "$compose_cmd" ]; then
        log_error "Docker (with Compose) is still unavailable. Install Docker manually or use '--mode native'."
        exit 1
    fi
    log_success "Docker is ready: $(docker --version 2>&1)"
}

ensure_nginx_and_certbot() {
    local os_name
    os_name="$(uname -s)"
    if [ "$os_name" != "Linux" ]; then
        return 0
    fi

    if [ -n "$DOMAIN" ] && ! command -v nginx >/dev/null 2>&1; then
        log_warn "Nginx was not found (requested --domain ${DOMAIN}). Attempting automatic installation..."
        if command -v apt-get >/dev/null 2>&1; then
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y nginx || true
        elif command -v dnf >/dev/null 2>&1; then
            try_privileged dnf install -y nginx || true
        elif command -v yum >/dev/null 2>&1; then
            try_privileged yum install -y nginx || true
        elif command -v pacman >/dev/null 2>&1; then
            try_privileged pacman -Sy --noconfirm nginx || true
        elif command -v zypper >/dev/null 2>&1; then
            try_privileged zypper --non-interactive install nginx || true
        elif command -v apk >/dev/null 2>&1; then
            try_privileged apk add --no-cache nginx || true
        fi
    fi

    if [ "$ENABLE_SSL" = true ] && [ -n "$DOMAIN" ] && ! command -v certbot >/dev/null 2>&1; then
        log_warn "Certbot was not found (requested --ssl). Attempting automatic installation..."
        if command -v apt-get >/dev/null 2>&1; then
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y certbot python3-certbot-nginx || true
        elif command -v dnf >/dev/null 2>&1; then
            try_privileged dnf install -y certbot python3-certbot-nginx || true
        elif command -v yum >/dev/null 2>&1; then
            try_privileged yum install -y certbot python3-certbot-nginx || true
        elif command -v pacman >/dev/null 2>&1; then
            try_privileged pacman -Sy --noconfirm certbot certbot-nginx || true
        fi
    fi
}

is_crosspanel_repo() {
    local dir="$1"
    [ -f "$dir/backend/app/main.py" ] && [ -f "$dir/frontend/package.json" ]
}

# ==============================================================================
# Release Version Discovery & Selection (GitHub Releases + Git Tags + Branches)
# ==============================================================================
get_github_repo_slug() {
    local url="$1"
    local slug=""
    if [[ "$url" =~ github\.com[:/]([^/]+/[^/.]+)(\.git)?$ ]]; then
        slug="${BASH_REMATCH[1]}"
    fi
    echo "$slug"
}

fetch_github_releases() {
    local slug
    slug="$(get_github_repo_slug "$REPO_URL")"
    [ -n "$slug" ] || return 0
    command -v curl >/dev/null 2>&1 || return 0

    local api_url="https://api.github.com/repos/${slug}/releases?per_page=25"
    local curl_args=(-fsSL --connect-timeout 8 --max-time 15 -H "Accept: application/vnd.github+json" -H "User-Agent: CrossPanel-Deploy")
    local token="${GITHUB_TOKEN:-${CROSSPANEL_GITHUB_TOKEN:-}}"
    if [ -n "$token" ]; then
        curl_args+=(-H "Authorization: Bearer ${token}")
    fi

    local json
    json="$(curl "${curl_args[@]}" "$api_url" 2>/dev/null || true)"
    [ -n "$json" ] || return 0

    if command -v python3 >/dev/null 2>&1; then
        python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    if isinstance(data, list):
        for rel in data:
            tag = (rel.get("tag_name") or "").strip()
            if tag and not rel.get("draft"):
                print(tag)
except Exception:
    pass
' <<< "$json" 2>/dev/null || true
    else
        echo "$json" | grep -oE '"tag_name"[[:space:]]*:[[:space:]]*"[^"]+"' | sed -E 's/.*"tag_name"[[:space:]]*:[[:space:]]*"([^"]+)"/\1/' || true
    fi
}

fetch_remote_tags() {
    local git_cmd="${GIT_BIN:-$(find_git 2>/dev/null || true)}"
    [ -n "$git_cmd" ] || return 0
    "$git_cmd" ls-remote --tags --refs --sort=-v:refname "$REPO_URL" 2>/dev/null \
        | awk '{print $2}' \
        | sed 's|^refs/tags/||' || true
}

fetch_remote_versions() {
    {
        fetch_github_releases
        fetch_remote_tags
    } | awk 'NF && !seen[$0]++'
}

get_latest_release_tag() {
    local slug
    slug="$(get_github_repo_slug "$REPO_URL")"
    if [ -n "$slug" ] && command -v curl >/dev/null 2>&1; then
        local curl_args=(-fsSL --connect-timeout 8 --max-time 15 -H "Accept: application/vnd.github+json" -H "User-Agent: CrossPanel-Deploy")
        local token="${GITHUB_TOKEN:-${CROSSPANEL_GITHUB_TOKEN:-}}"
        if [ -n "$token" ]; then
            curl_args+=(-H "Authorization: Bearer ${token}")
        fi
        local json
        json="$(curl "${curl_args[@]}" "https://api.github.com/repos/${slug}/releases/latest" 2>/dev/null || true)"
        if [ -n "$json" ]; then
            local tag=""
            if command -v python3 >/dev/null 2>&1; then
                tag="$(python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
    print((d.get("tag_name") or "").strip())
except Exception:
    pass
' <<< "$json" 2>/dev/null || true)"
            else
                tag="$(echo "$json" | grep -oE '"tag_name"[[:space:]]*:[[:space:]]*"[^"]+"' | head -n 1 | sed -E 's/.*"tag_name"[[:space:]]*:[[:space:]]*"([^"]+)"/\1/' || true)"
            fi
            if [ -n "$tag" ]; then
                echo "$tag"
                return 0
            fi
        fi
    fi

    # Fallback: highest semver Git tag from remote
    fetch_remote_tags | head -n 1
}

list_versions_cmd() {
    show_banner
    ensure_git
    log_info "Fetching available releases & tags from ${REPO_URL}..."
    echo ""

    local latest_tag
    latest_tag="$(get_latest_release_tag)"
    local versions=()
    while IFS= read -r line; do
        [ -n "$line" ] && versions+=("$line")
    done < <(fetch_remote_versions)

    if [ -n "$latest_tag" ]; then
        log_success "Latest release: ${latest_tag}  (use '--version latest' or '--version ${latest_tag}')"
    else
        log_info "Latest release: no release tags published yet — '--version latest' uses branch '${BRANCH}'."
    fi

    echo ""
    echo "Available versions:"
    if [ -n "$latest_tag" ]; then
        echo "  * latest    -> ${latest_tag} (Latest stable release)"
    else
        echo "  * latest    -> ${BRANCH} (Latest commit on ${BRANCH})"
    fi
    echo "  * ${BRANCH}      -> Latest development branch commit"

    if [ "${#versions[@]}" -gt 0 ]; then
        echo ""
        echo "Published release tags:"
        local count=0
        for v in "${versions[@]}"; do
            count=$((count + 1))
            if [ "$v" = "$latest_tag" ]; then
                echo "  [${count}] ${v}  (latest)"
            else
                echo "  [${count}] ${v}"
            fi
            [ "$count" -ge 20 ] && break
        done
    fi

    echo ""
    echo "Deploy a specific version:"
    echo "  ./deploy.sh git --version latest --mode native"
    echo "  ./deploy.sh git --version select --mode native"
    if [ -n "$latest_tag" ]; then
        echo "  ./deploy.sh git --version ${latest_tag} --mode native"
    fi
}

select_version_interactive() {
    local latest_tag
    latest_tag="$(get_latest_release_tag)"
    local versions=()
    while IFS= read -r line; do
        [ -n "$line" ] && versions+=("$line")
    done < <(fetch_remote_versions)

    echo ""
    echo -e "${CYAN}${BOLD}Select CrossPanel version to download & deploy:${RESET}"
    if [ -n "$latest_tag" ]; then
        echo "  [1] latest  -> ${latest_tag} (Latest Release — recommended)"
    else
        echo "  [1] latest  -> ${BRANCH} (Latest commit — no release tags found yet)"
    fi
    echo "  [2] ${BRANCH}   -> Latest development branch (${BRANCH})"

    local idx=2
    local menu_items=("latest" "$BRANCH")
    if [ "${#versions[@]}" -gt 0 ]; then
        for v in "${versions[@]}"; do
            idx=$((idx + 1))
            menu_items+=("$v")
            if [ "$v" = "$latest_tag" ]; then
                echo "  [${idx}] ${v}  (Latest Release)"
            else
                echo "  [${idx}] ${v}"
            fi
            [ "$idx" -ge 17 ] && break
        done
    fi

    echo ""
    local choice=""
    read -rp "Choose version [1-${idx}] or enter a tag/branch name [1]: " choice
    choice="${choice:-1}"

    if [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "${#menu_items[@]}" ]; then
        RELEASE_VERSION="${menu_items[$((choice - 1))]}"
    else
        RELEASE_VERSION="$choice"
    fi
    log_info "Selected version: ${RELEASE_VERSION}"
}

resolve_release_ref() {
    local requested="${RELEASE_VERSION:-}"
    local req_lower
    req_lower="$(echo "$requested" | tr '[:upper:]' '[:lower:]')"

    if [ "$req_lower" = "select" ] || [ "$req_lower" = "prompt" ] || [ "$req_lower" = "choose" ]; then
        if [ -t 0 ]; then
            select_version_interactive
            requested="${RELEASE_VERSION:-latest}"
            req_lower="$(echo "$requested" | tr '[:upper:]' '[:lower:]')"
        else
            log_warn "Non-interactive shell detected; using 'latest' instead of interactive selection."
            requested="latest"
            req_lower="latest"
        fi
    fi

    if [ -z "$requested" ]; then
        RESOLVED_REF="$BRANCH"
        RESOLVED_REF_TYPE="branch"
        return 0
    fi

    if [ "$req_lower" = "latest" ] || [ "$req_lower" = "last" ]; then
        log_info "Resolving latest release from ${REPO_URL}..."
        local latest_tag
        latest_tag="$(get_latest_release_tag)"
        if [ -n "$latest_tag" ]; then
            RESOLVED_REF="$latest_tag"
            RESOLVED_REF_TYPE="tag"
            log_success "Resolved 'latest' -> release tag '${RESOLVED_REF}'."
        else
            RESOLVED_REF="$BRANCH"
            RESOLVED_REF_TYPE="branch"
            log_info "No GitHub Releases or tags found yet; using latest commit on branch '${RESOLVED_REF}'."
        fi
        return 0
    fi

    # Check if requested matches a remote tag (exact or v-prefixed semver)
    local all_tags
    all_tags="$(fetch_remote_versions)"
    if echo "$all_tags" | grep -Fxq "$requested"; then
        RESOLVED_REF="$requested"
        RESOLVED_REF_TYPE="tag"
        log_info "Resolved release tag: ${RESOLVED_REF}"
        return 0
    fi
    if [[ "$requested" =~ ^[0-9]+\.[0-9]+\.[0-9]+ ]] && echo "$all_tags" | grep -Fxq "v${requested}"; then
        RESOLVED_REF="v${requested}"
        RESOLVED_REF_TYPE="tag"
        log_info "Resolved release tag: ${RESOLVED_REF}"
        return 0
    fi

    # Otherwise treat as branch / commit ref
    RESOLVED_REF="$requested"
    RESOLVED_REF_TYPE="branch"
    log_info "Using Git ref/branch: ${RESOLVED_REF}"
}

ensure_repo_from_git() {
    local force_sync="${1:-false}"
    local target_dir=""

    if [ "$INSTALL_DIR_SET" = true ] && [ "$ACTION" != "vps" ] && [ "$ACTION" != "remote" ]; then
        target_dir="$REMOTE_DIR"
    elif is_crosspanel_repo "$ROOT_DIR"; then
        target_dir="$ROOT_DIR"
    elif [ "$(id -u)" -eq 0 ]; then
        target_dir="$REMOTE_DIR"
    elif [ -w "$ROOT_DIR" ]; then
        target_dir="${ROOT_DIR}/crosspanel"
    else
        target_dir="${HOME}/crosspanel"
    fi

    if [ "$force_sync" != true ] && is_crosspanel_repo "$target_dir"; then
        ROOT_DIR="$target_dir"
        cd "$ROOT_DIR"
        return 0
    fi

    ensure_git
    resolve_release_ref
    log_info "Preparing CrossPanel source from Git (${REPO_URL}, ${RESOLVED_REF_TYPE}: ${RESOLVED_REF})..."

    if [ -d "$target_dir/.git" ]; then
        log_info "Existing Git repository found at ${target_dir}. Syncing ${RESOLVED_REF_TYPE} '${RESOLVED_REF}'..."
        "$GIT_BIN" -C "$target_dir" fetch --tags --force "$REPO_URL" || "$GIT_BIN" -C "$target_dir" fetch --tags --force origin || true
        if [ "$RESOLVED_REF_TYPE" = "tag" ]; then
            if ! "$GIT_BIN" -C "$target_dir" checkout -f "tags/${RESOLVED_REF}" 2>/dev/null; then
                "$GIT_BIN" -C "$target_dir" checkout -f "$RESOLVED_REF"
            fi
        else
            "$GIT_BIN" -C "$target_dir" fetch "$REPO_URL" "$RESOLVED_REF" || "$GIT_BIN" -C "$target_dir" fetch origin "$RESOLVED_REF" || true
            if "$GIT_BIN" -C "$target_dir" rev-parse --verify "$RESOLVED_REF" >/dev/null 2>&1; then
                "$GIT_BIN" -C "$target_dir" checkout "$RESOLVED_REF" >/dev/null 2>&1 || true
            elif "$GIT_BIN" -C "$target_dir" rev-parse --verify "origin/${RESOLVED_REF}" >/dev/null 2>&1; then
                "$GIT_BIN" -C "$target_dir" checkout -B "$RESOLVED_REF" "origin/${RESOLVED_REF}" >/dev/null 2>&1 || true
            fi
            if ! "$GIT_BIN" -C "$target_dir" pull --ff-only "$REPO_URL" "$RESOLVED_REF"; then
                log_warn "Fast-forward pull skipped (local modifications or branch mismatch); keeping existing checkout."
            fi
        fi
    elif [ -e "$target_dir" ] && [ -n "$(ls -A "$target_dir" 2>/dev/null || true)" ] && ! is_crosspanel_repo "$target_dir"; then
        log_error "Target directory '${target_dir}' exists and is not empty or a CrossPanel repo. Specify another path with --dir."
        exit 1
    else
        local parent_dir
        parent_dir="$(dirname "$target_dir")"
        if [ ! -d "$parent_dir" ]; then
            mkdir -p "$parent_dir" 2>/dev/null || run_privileged mkdir -p "$parent_dir"
        fi
        if [ ! -w "$parent_dir" ] && [ "$(id -u)" -ne 0 ]; then
            run_privileged mkdir -p "$target_dir"
            run_privileged chown -R "$(whoami)" "$target_dir"
        fi
        log_info "Cloning CrossPanel (${RESOLVED_REF_TYPE}: ${RESOLVED_REF}) from ${REPO_URL} into ${target_dir}..."
        if ! "$GIT_BIN" clone --branch "$RESOLVED_REF" "$REPO_URL" "$target_dir"; then
            log_warn "Ref '${RESOLVED_REF}' not directly cloneable; cloning default branch..."
            "$GIT_BIN" clone "$REPO_URL" "$target_dir"
            if [ "$RESOLVED_REF_TYPE" = "tag" ]; then
                "$GIT_BIN" -C "$target_dir" fetch --tags --force "$REPO_URL" || true
                "$GIT_BIN" -C "$target_dir" checkout -f "tags/${RESOLVED_REF}" 2>/dev/null || "$GIT_BIN" -C "$target_dir" checkout -f "$RESOLVED_REF"
            fi
        fi
    fi

    if ! is_crosspanel_repo "$target_dir"; then
        log_error "Downloaded directory '${target_dir}' does not contain CrossPanel (backend/app/main.py missing)."
        exit 1
    fi

    ROOT_DIR="$(cd "$target_dir" && pwd)"
    cd "$ROOT_DIR"
    chmod +x deploy.sh run.sh desktop.sh backend/run.sh frontend/run.sh 2>/dev/null || true
    local checked_out_commit
    checked_out_commit="$("$GIT_BIN" -C "$ROOT_DIR" describe --tags --always 2>/dev/null || echo "$RESOLVED_REF")"
    log_success "CrossPanel source is ready at: ${ROOT_DIR} (${checked_out_commit})"
}

check_software() {
    show_banner
    log_info "Checking CrossPanel software prerequisites (OS: $(uname -s) / $(uname -m))..."
    echo ""

    local found_git found_py found_node found_compose
    found_git="$(find_git 2>/dev/null || true)"
    found_py="$(find_python 2>/dev/null || true)"
    found_node="$(find_node 2>/dev/null || true)"
    found_compose="$(get_compose_cmd)"

    if [ -n "$found_git" ]; then
        log_success "Git:        $("$found_git" --version 2>&1) (${found_git})"
    else
        log_warn    "Git:        NOT INSTALLED"
        if [ "$AUTO_INSTALL" = true ]; then
            ensure_git
        fi
    fi

    if command -v curl >/dev/null 2>&1; then
        log_success "curl:       $(curl --version 2>&1 | head -n 1)"
    else
        log_warn    "curl:       NOT INSTALLED"
        if [ "$AUTO_INSTALL" = true ]; then
            ensure_curl || true
        fi
    fi

    if [ -n "$found_py" ]; then
        log_success "Python 3+:  $("$found_py" --version 2>&1) (${found_py})"
    else
        log_warn    "Python 3+:  NOT INSTALLED (requires 3.10+ with venv & pip)"
        if [ "$AUTO_INSTALL" = true ]; then
            ensure_python
        fi
    fi

    if [ -n "$found_node" ]; then
        log_success "Node.js:    $("$found_node" --version 2>&1) (${found_node})"
    else
        log_warn    "Node.js:    NOT INSTALLED (requires 18+ with npm)"
        if [ "$AUTO_INSTALL" = true ]; then
            ensure_node
        fi
    fi

    if command -v docker >/dev/null 2>&1; then
        log_success "Docker:     $(docker --version 2>&1) (Compose: ${found_compose:-missing})"
    else
        log_info    "Docker:     not installed (optional; required only for './deploy.sh docker')"
    fi

    if command -v nginx >/dev/null 2>&1; then
        log_success "Nginx:      $(nginx -v 2>&1)"
    else
        log_info    "Nginx:      not installed (optional; auto-installed when using --domain on Linux)"
    fi

    echo ""
    log_success "Software check completed."
}

bootstrap_from_git() {
    show_banner
    log_info "Bootstrapping CrossPanel from Git and deploying..."
    if [ -z "$RELEASE_VERSION" ] && [ "$BRANCH_SET" != true ]; then
        if [ -t 0 ]; then
            RELEASE_VERSION="select"
        else
            RELEASE_VERSION="latest"
        fi
    fi
    ensure_repo_from_git true

    local mode="$DEPLOY_MODE"
    if [ "$DEPLOY_MODE_SET" != true ]; then
        if [ "$(uname -s)" = "Linux" ] && ! command -v docker >/dev/null 2>&1; then
            mode="native"
            log_info "Docker not detected on Linux; defaulting deployment mode to 'native'. (Pass --mode docker to auto-install Docker.)"
        else
            mode="docker"
        fi
    fi

    FROM_GIT=false
    case "$mode" in
        docker)
            deploy_docker_local
            ;;
        native|systemd)
            deploy_native_local
            ;;
        vps|remote)
            deploy_remote_vps
            ;;
        *)
            log_error "Unsupported --mode '${mode}'. Use 'docker' or 'native'."
            exit 1
            ;;
    esac
}

python_is_supported() {
    local cmd="$1"
    command -v "$cmd" >/dev/null 2>&1 || [ -x "$cmd" ] || return 1
    "$cmd" -c "import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1
}

find_python() {
    local cmd resolved
    for cmd in python3.13 python3.12 python3.11 python3.10 python3 python \
               /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3 \
               /usr/local/bin/python3.12 /usr/local/bin/python3 \
               /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
               "$HOME/.local/bin/python3.12" "$HOME/.local/bin/python3"; do
        if python_is_supported "$cmd"; then
            resolved="$(command -v "$cmd" 2>/dev/null || echo "$cmd")"
            echo "$resolved"
            return 0
        fi
    done
    if command -v uv >/dev/null 2>&1; then
        resolved="$(uv python find ">=3.10" 2>/dev/null || true)"
        if [ -n "$resolved" ] && python_is_supported "$resolved"; then
            echo "$resolved"
            return 0
        fi
    fi
    return 1
}

install_python_uv() {
    log_info "Installing standalone Python 3.12 via uv (no root required)..."
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    if ! command -v uv >/dev/null 2>&1; then
        if command -v curl >/dev/null 2>&1; then
            curl -LsSf https://astral.sh/uv/install.sh | sh || return 1
        elif command -v wget >/dev/null 2>&1; then
            wget -qO- https://astral.sh/uv/install.sh | sh || return 1
        else
            return 1
        fi
        export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    fi
    if command -v uv >/dev/null 2>&1; then
        uv python install 3.12 || return 1
        local uv_py
        uv_py="$(uv python find 3.12 2>/dev/null || true)"
        if [ -n "$uv_py" ] && python_is_supported "$uv_py"; then
            mkdir -p "$HOME/.local/bin"
            ln -sf "$uv_py" "$HOME/.local/bin/python3.12" 2>/dev/null || true
            export PATH="$(dirname "$uv_py"):$HOME/.local/bin:$PATH"
            return 0
        fi
    fi
    return 1
}

install_python() {
    local os_name
    os_name="$(uname -s)"
    log_warn "Python 3.10+ (with venv & ensurepip) was not found. Attempting automatic installation..."

    if [ "$os_name" = "Darwin" ]; then
        local brew_bin=""
        if command -v brew >/dev/null 2>&1; then
            brew_bin="brew"
        elif [ -x /opt/homebrew/bin/brew ]; then
            brew_bin="/opt/homebrew/bin/brew"
        elif [ -x /usr/local/bin/brew ]; then
            brew_bin="/usr/local/bin/brew"
        fi

        if [ -n "$brew_bin" ]; then
            log_info "Installing Python 3.12 via Homebrew..."
            "$brew_bin" install python@3.12 || true
            export PATH="/opt/homebrew/opt/python@3.12/bin:/usr/local/opt/python@3.12/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
        elif command -v curl >/dev/null 2>&1; then
            log_info "Downloading official Python ${PYTHON_VERSION_FALLBACK} macOS installer..."
            local tmp_pkg="/tmp/crosspanel-python-${PYTHON_VERSION_FALLBACK}.pkg"
            if curl -fsSL "https://www.python.org/ftp/python/${PYTHON_VERSION_FALLBACK}/python-${PYTHON_VERSION_FALLBACK}-macos11.pkg" -o "$tmp_pkg"; then
                try_privileged installer -pkg "$tmp_pkg" -target / || true
                rm -f "$tmp_pkg"
                export PATH="/Library/Frameworks/Python.framework/Versions/3.12/bin:$PATH"
            fi
        fi
    elif [ "$os_name" = "Linux" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            log_info "Installing Python 3, venv, and pip via apt-get..."
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y python3 python3-venv python3-pip || true
        elif command -v dnf >/dev/null 2>&1; then
            log_info "Installing Python 3 and pip via dnf..."
            try_privileged dnf install -y python3.12 python3.12-pip || try_privileged dnf install -y python3 python3-pip || true
        elif command -v yum >/dev/null 2>&1; then
            log_info "Installing Python 3 and pip via yum..."
            try_privileged yum install -y python3.12 python3.12-pip || try_privileged yum install -y python3 python3-pip || true
        elif command -v pacman >/dev/null 2>&1; then
            log_info "Installing Python and pip via pacman..."
            try_privileged pacman -Sy --noconfirm python python-pip || true
        elif command -v zypper >/dev/null 2>&1; then
            log_info "Installing Python 3 and pip via zypper..."
            try_privileged zypper --non-interactive install python312 python312-pip || try_privileged zypper --non-interactive install python3 python3-pip || true
        elif command -v apk >/dev/null 2>&1; then
            log_info "Installing Python 3 and pip via apk..."
            try_privileged apk add --no-cache python3 py3-pip || true
        fi
    fi

    if ! find_python >/dev/null 2>&1; then
        install_python_uv || true
    fi
}

ensure_python() {
    PYTHON_BIN="$(find_python 2>/dev/null || true)"
    if [ -z "$PYTHON_BIN" ]; then
        install_python
        PYTHON_BIN="$(find_python 2>/dev/null || true)"
    fi

    if [ -z "$PYTHON_BIN" ]; then
        log_error "Unable to find or install Python 3.10+ (with venv & ensurepip)."
        log_error "Install Python 3.10+ manually (e.g. apt install python3 python3-venv python3-pip) and retry."
        exit 1
    fi

    export PATH="$(dirname "$PYTHON_BIN"):$HOME/.local/bin:$PATH"
    log_info "Using Python: ${PYTHON_BIN} ($("$PYTHON_BIN" --version 2>&1))"
}

node_is_supported() {
    local cmd="$1"
    command -v "$cmd" >/dev/null 2>&1 || [ -x "$cmd" ] || return 1
    local resolved node_dir
    resolved="$(command -v "$cmd" 2>/dev/null || echo "$cmd")"
    node_dir="$(dirname "$resolved")"
    "$resolved" -e "process.exit(parseInt(process.versions.node.split('.')[0], 10) >= 18 ? 0 : 1)" >/dev/null 2>&1 || return 1
    [ -x "${node_dir}/npm" ] || command -v npm >/dev/null 2>&1 || return 1
    return 0
}

find_node() {
    local cmd resolved
    for cmd in node \
               /opt/homebrew/opt/node@22/bin/node /opt/homebrew/bin/node \
               /usr/local/opt/node@22/bin/node /usr/local/bin/node \
               "$HOME/.local/node/bin/node" "$HOME/.local/bin/node"; do
        if node_is_supported "$cmd"; then
            resolved="$(command -v "$cmd" 2>/dev/null || echo "$cmd")"
            echo "$resolved"
            return 0
        fi
    done
    local candidate
    for candidate in "$HOME"/.nvm/versions/node/*/bin/node "$HOME"/.fnm/node-versions/*/installation/bin/node; do
        if [ -x "$candidate" ] && node_is_supported "$candidate"; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

install_node_tarball() {
    local os_name arch_name node_os node_arch url tmp_tar install_dir
    os_name="$(uname -s)"
    arch_name="$(uname -m)"

    case "$os_name" in
        Linux)  node_os="linux" ;;
        Darwin) node_os="darwin" ;;
        *)      return 1 ;;
    esac

    case "$arch_name" in
        x86_64|amd64)  node_arch="x64" ;;
        aarch64|arm64) node_arch="arm64" ;;
        armv7l)        node_arch="armv7l" ;;
        *)             return 1 ;;
    esac

    url="https://nodejs.org/dist/v${NODE_VERSION_FALLBACK}/node-v${NODE_VERSION_FALLBACK}-${node_os}-${node_arch}.tar.gz"
    tmp_tar="/tmp/crosspanel-node-v${NODE_VERSION_FALLBACK}.tar.gz"
    install_dir="$HOME/.local/node"

    log_info "Downloading official Node.js v${NODE_VERSION_FALLBACK} (${node_os}-${node_arch})..."
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" -o "$tmp_tar" || return 1
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "$tmp_tar" "$url" || return 1
    else
        return 1
    fi

    rm -rf "$install_dir"
    mkdir -p "$install_dir" "$HOME/.local/bin"
    tar -xzf "$tmp_tar" -C "$install_dir" --strip-components=1 || { rm -f "$tmp_tar"; return 1; }
    rm -f "$tmp_tar"

    ln -sf "$install_dir/bin/node" "$HOME/.local/bin/node" 2>/dev/null || true
    ln -sf "$install_dir/bin/npm" "$HOME/.local/bin/npm" 2>/dev/null || true
    ln -sf "$install_dir/bin/npx" "$HOME/.local/bin/npx" 2>/dev/null || true
    export PATH="$install_dir/bin:$HOME/.local/bin:$PATH"
    return 0
}

install_node() {
    local os_name
    os_name="$(uname -s)"
    log_warn "Node.js 18+ (with npm) was not found. Attempting automatic installation..."

    if [ "$os_name" = "Darwin" ]; then
        local brew_bin=""
        if command -v brew >/dev/null 2>&1; then
            brew_bin="brew"
        elif [ -x /opt/homebrew/bin/brew ]; then
            brew_bin="/opt/homebrew/bin/brew"
        elif [ -x /usr/local/bin/brew ]; then
            brew_bin="/usr/local/bin/brew"
        fi

        if [ -n "$brew_bin" ]; then
            log_info "Installing Node.js 22 via Homebrew..."
            "$brew_bin" install node@22 || "$brew_bin" install node || true
            export PATH="/opt/homebrew/opt/node@22/bin:/usr/local/opt/node@22/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
        fi
    elif [ "$os_name" = "Linux" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            log_info "Installing Node.js 22 via apt-get..."
            if command -v curl >/dev/null 2>&1; then
                curl -fsSL https://deb.nodesource.com/setup_22.x | try_privileged bash - || true
            fi
            try_privileged apt-get update -y || true
            try_privileged apt-get install -y nodejs || try_privileged apt-get install -y nodejs npm || true
        elif command -v dnf >/dev/null 2>&1; then
            log_info "Installing Node.js and npm via dnf..."
            try_privileged dnf install -y nodejs npm || true
        elif command -v yum >/dev/null 2>&1; then
            log_info "Installing Node.js and npm via yum..."
            try_privileged yum install -y nodejs npm || true
        elif command -v pacman >/dev/null 2>&1; then
            log_info "Installing Node.js and npm via pacman..."
            try_privileged pacman -Sy --noconfirm nodejs npm || true
        elif command -v zypper >/dev/null 2>&1; then
            log_info "Installing Node.js and npm via zypper..."
            try_privileged zypper --non-interactive install nodejs22 npm22 || try_privileged zypper --non-interactive install nodejs npm || true
        elif command -v apk >/dev/null 2>&1; then
            log_info "Installing Node.js and npm via apk..."
            try_privileged apk add --no-cache nodejs npm || true
        fi
    fi

    if ! find_node >/dev/null 2>&1; then
        install_node_tarball || true
    fi
}

ensure_node() {
    NODE_BIN="$(find_node 2>/dev/null || true)"
    if [ -z "$NODE_BIN" ]; then
        install_node
        NODE_BIN="$(find_node 2>/dev/null || true)"
    fi

    if [ -z "$NODE_BIN" ]; then
        log_error "Unable to find or install Node.js 18+ (with npm)."
        log_error "Install Node.js 18+ manually from https://nodejs.org/ and retry."
        exit 1
    fi

    export PATH="$(dirname "$NODE_BIN"):$HOME/.local/bin:$PATH"
    log_info "Using Node.js: ${NODE_BIN} ($("$NODE_BIN" --version 2>&1))"
}

configure_ufw() {
    if [ "$CONFIGURE_FIREWALL" != true ]; then
        return 0
    fi
    if command -v ufw >/dev/null 2>&1; then
        log_info "Configuring UFW firewall rules..."
        run_privileged ufw allow "${SSH_PORT}/tcp" >/dev/null 2>&1 || true
        run_privileged ufw allow 80/tcp >/dev/null 2>&1 || true
        run_privileged ufw allow 443/tcp >/dev/null 2>&1 || true
        run_privileged ufw allow "${BACKEND_PORT}/tcp" >/dev/null 2>&1 || true
        run_privileged ufw allow "${FRONTEND_PORT}/tcp" >/dev/null 2>&1 || true
        log_success "UFW ports opened (SSH ${SSH_PORT}, 80, 443, ${BACKEND_PORT}, ${FRONTEND_PORT})."
    fi
}

configure_nginx() {
    local server_name="${DOMAIN:-_}"
    if ! command -v nginx >/dev/null 2>&1; then
        log_warn "Nginx is not installed. Skipping Nginx reverse proxy setup."
        return 0
    fi

    log_info "Configuring Nginx reverse proxy for '${server_name}'..."
    local conf_file="/etc/nginx/sites-available/crosspanel"
    local tmp_conf
    tmp_conf="$(mktemp)"

    cat > "$tmp_conf" <<EOF
server {
    listen 80;
    server_name ${server_name};

    client_max_body_size 100M;

    location /api/ {
        proxy_pass http://127.0.0.1:${BACKEND_PORT}/api/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 300s;
    }

    location /healthz {
        proxy_pass http://127.0.0.1:${BACKEND_PORT}/healthz;
        proxy_set_header Host \$host;
    }

    location / {
        proxy_pass http://127.0.0.1:${FRONTEND_PORT};
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF

    if [ -d /etc/nginx/sites-available ] && [ -d /etc/nginx/sites-enabled ]; then
        run_privileged mv "$tmp_conf" "$conf_file"
        run_privileged ln -sf "$conf_file" /etc/nginx/sites-enabled/crosspanel
        run_privileged rm -f /etc/nginx/sites-enabled/default
    else
        run_privileged mv "$tmp_conf" /etc/nginx/conf.d/crosspanel.conf
    fi

    run_privileged nginx -t
    run_privileged systemctl enable --now nginx
    run_privileged systemctl reload nginx
    log_success "Nginx reverse proxy configured."

    if [ "$ENABLE_SSL" = true ]; then
        if [ -z "$DOMAIN" ]; then
            log_warn "--ssl requested without --domain; skipping Certbot."
        elif command -v certbot >/dev/null 2>&1; then
            log_info "Provisioning Let's Encrypt SSL certificate for ${DOMAIN}..."
            run_privileged certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect || \
                log_warn "Certbot SSL setup failed. Verify DNS points to this VPS and port 80 is reachable."
        else
            log_warn "Certbot not installed. Install certbot & python3-certbot-nginx to enable automatic SSL."
        fi
    fi
}

deploy_native_local() {
    show_banner
    ensure_repo_from_git "$FROM_GIT"
    if [ "$(uname -s)" != "Linux" ]; then
        log_error "Native systemd VPS deployment is only supported on Linux. Use './deploy.sh vps' from macOS to deploy to a remote Linux VPS."
        exit 1
    fi

    log_info "Deploying CrossPanel natively on Linux VPS..."
    ensure_git
    ensure_env_file
    mkdir -p "$ROOT_DIR/data/projects" "$ROOT_DIR/data/playbooks"

    # 1. Backend setup
    log_info "Setting up Python backend..."
    ensure_python
    cd "$ROOT_DIR/backend"
    if [ ! -x "venv/bin/python" ] || ! ./venv/bin/python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1 || ! ./venv/bin/python -m pip --version >/dev/null 2>&1; then
        rm -rf venv
        log_info "Creating virtual environment using ${PYTHON_BIN}..."
        "$PYTHON_BIN" -m venv venv
    fi
    ./venv/bin/python -m pip install --upgrade pip
    ./venv/bin/python -m pip install -r requirements.txt

    # 2. Frontend production build
    log_info "Building production frontend..."
    ensure_node
    cd "$ROOT_DIR/frontend"
    if [ ! -d "node_modules" ]; then
        npm install --legacy-peer-deps
    fi
    npm run build

    cd "$ROOT_DIR"

    # 3. Systemd services
    if command -v systemctl >/dev/null 2>&1; then
        local run_user
        run_user="$(whoami)"
        local node_bin
        node_bin="${NODE_BIN:-$(command -v node)}"

        log_info "Creating systemd service units..."
        local tmp_be tmp_fe
        tmp_be="$(mktemp)"
        tmp_fe="$(mktemp)"

        cat > "$tmp_be" <<EOF
[Unit]
Description=CrossPanel FastAPI Backend Service
After=network.target

[Service]
Type=simple
User=${run_user}
WorkingDirectory=${ROOT_DIR}/backend
Environment="APP_ENV=production"
Environment="DEBUG=false"
Environment="SHOW_DEMO_ACCOUNTS=false"
EnvironmentFile=-${ROOT_DIR}/.env
Environment="PYTHONPATH=."
ExecStart=${ROOT_DIR}/backend/venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port ${BACKEND_PORT} --workers 2
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

        cat > "$tmp_fe" <<EOF
[Unit]
Description=CrossPanel Frontend Web UI (Nitro)
After=network.target crosspanel-backend.service

[Service]
Type=simple
User=${run_user}
WorkingDirectory=${ROOT_DIR}/frontend
Environment="NODE_ENV=production"
Environment="HOST=0.0.0.0"
Environment="PORT=${FRONTEND_PORT}"
ExecStart=${node_bin} ${ROOT_DIR}/frontend/.output/server/index.mjs
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

        run_privileged mv "$tmp_be" /etc/systemd/system/crosspanel-backend.service
        run_privileged mv "$tmp_fe" /etc/systemd/system/crosspanel-frontend.service
        run_privileged systemctl daemon-reload
        run_privileged systemctl enable --now crosspanel-backend
        run_privileged systemctl enable --now crosspanel-frontend
        run_privileged systemctl restart crosspanel-backend crosspanel-frontend
        log_success "Systemd services (crosspanel-backend, crosspanel-frontend) started."
    else
        log_warn "systemctl not found; skipping systemd unit creation."
    fi

    # 4. Optional Nginx & UFW
    ensure_nginx_and_certbot
    if [ -n "$DOMAIN" ] || command -v nginx >/dev/null 2>&1; then
        configure_nginx
    fi
    configure_ufw

    echo ""
    log_success "Native VPS deployment completed!"
    print_access_urls
    echo " * Service Logs:                  sudo journalctl -u crosspanel-backend -u crosspanel-frontend -f"
}

prompt_vps_details_if_needed() {
    if [ -z "$VPS_HOST" ]; then
        read -rp "Enter VPS SSH target (e.g. root@203.0.113.10): " VPS_HOST
        if [ -z "$VPS_HOST" ]; then
            log_error "VPS host is required."
            exit 1
        fi
    fi

    if [ -t 0 ] && [ "$DEPLOY_MODE" = "docker" ] && [ -z "${SKIP_PROMPT:-}" ]; then
        read -rp "SSH port [${SSH_PORT}]: " input_port
        SSH_PORT="${input_port:-$SSH_PORT}"
        read -rp "Remote directory [${REMOTE_DIR}]: " input_dir
        REMOTE_DIR="${input_dir:-$REMOTE_DIR}"
        read -rp "Deploy mode (docker/native) [${DEPLOY_MODE}]: " input_mode
        DEPLOY_MODE="${input_mode:-$DEPLOY_MODE}"
    fi
}

deploy_remote_vps() {
    show_banner
    ensure_repo_from_git "$FROM_GIT"
    prompt_vps_details_if_needed
    build_ssh_opts

    if [ "$DEPLOY_MODE" != "docker" ] && [ "$DEPLOY_MODE" != "native" ]; then
        log_error "Invalid --mode '$DEPLOY_MODE'. Must be 'docker' or 'native'."
        exit 1
    fi

    log_info "Target VPS:    ${VPS_HOST}:${SSH_PORT}"
    log_info "Remote Path:   ${REMOTE_DIR}"
    log_info "Deploy Mode:   ${DEPLOY_MODE}"

    log_info "Verifying SSH connectivity..."
    ssh "${SSH_OPTS[@]}" "$VPS_HOST" "mkdir -p '$REMOTE_DIR'"

    log_info "Syncing CrossPanel files to VPS..."
    if command -v rsync >/dev/null 2>&1 && ssh "${SSH_OPTS[@]}" "$VPS_HOST" "command -v rsync >/dev/null 2>&1"; then
        local rsh_cmd="ssh -p ${SSH_PORT} -o StrictHostKeyChecking=accept-new"
        if [ -n "$SSH_KEY" ]; then
            rsh_cmd="${rsh_cmd} -i ${SSH_KEY}"
        fi
        rsync -az --delete \
            --exclude '.git' \
            --exclude 'node_modules' \
            --exclude 'backend/venv' \
            --exclude 'frontend/.output' \
            --exclude 'frontend/dist' \
            --exclude 'data' \
            --exclude '*.db' \
            --exclude '__pycache__' \
            --exclude '*.pyc' \
            --exclude '.env' \
            --exclude '.DS_Store' \
            -e "$rsh_cmd" \
            "$ROOT_DIR/" "${VPS_HOST}:${REMOTE_DIR}/"
    else
        log_info "Using tar-over-SSH archive transfer..."
        tar -czf - \
            --exclude='.git' \
            --exclude='node_modules' \
            --exclude='backend/venv' \
            --exclude='frontend/.output' \
            --exclude='frontend/dist' \
            --exclude='data' \
            --exclude='*.db' \
            --exclude='__pycache__' \
            --exclude='*.pyc' \
            --exclude='.env' \
            --exclude='.DS_Store' \
            -C "$ROOT_DIR" . | ssh "${SSH_OPTS[@]}" "$VPS_HOST" "tar -xzf - -C '$REMOTE_DIR'"
    fi
    log_success "Source files synced to ${VPS_HOST}:${REMOTE_DIR}."

    local remote_flags=""
    if [ -n "$DOMAIN" ]; then
        remote_flags+=" --domain '$DOMAIN'"
    fi
    if [ "$ENABLE_SSL" = true ]; then
        remote_flags+=" --ssl"
    fi
    if [ "$CONFIGURE_FIREWALL" != true ]; then
        remote_flags+=" --no-firewall"
    fi

    log_info "Executing remote deployment (${DEPLOY_MODE}) on ${VPS_HOST}..."
    ssh -t "${SSH_OPTS[@]}" "$VPS_HOST" \
        "cd '$REMOTE_DIR' && chmod +x deploy.sh run.sh backend/run.sh frontend/run.sh && ./deploy.sh ${DEPLOY_MODE}${remote_flags}"

    log_success "Remote VPS deployment finished!"
}

check_status() {
    show_banner
    if [ -n "$VPS_HOST" ]; then
        build_ssh_opts
        log_info "Checking status on remote VPS ${VPS_HOST}..."
        ssh "${SSH_OPTS[@]}" "$VPS_HOST" "cd '$REMOTE_DIR' && ./deploy.sh status"
        return 0
    fi

    local compose_cmd
    compose_cmd="$(get_compose_cmd)"
    if [ -n "$compose_cmd" ] && [ -f "$ROOT_DIR/docker-compose.yml" ] && $compose_cmd ps -q 2>/dev/null | grep -q .; then
        log_info "Docker Compose services:"
        $compose_cmd ps
    fi

    if command -v systemctl >/dev/null 2>&1; then
        if systemctl list-unit-files | grep -q crosspanel-backend; then
            log_info "Systemd services:"
            systemctl status crosspanel-backend crosspanel-frontend --no-pager || true
        fi
    fi

    if command -v curl >/dev/null 2>&1; then
        echo ""
        log_info "Health check (http://127.0.0.1:${BACKEND_PORT}/healthz):"
        curl -fsS "http://127.0.0.1:${BACKEND_PORT}/healthz" && echo "" || log_warn "Backend not reachable on port ${BACKEND_PORT}."
    fi

    echo ""
    log_info "Access URLs:"
    print_access_urls
}

stream_logs() {
    if [ -n "$VPS_HOST" ]; then
        build_ssh_opts
        log_info "Streaming logs from remote VPS ${VPS_HOST}..."
        ssh -t "${SSH_OPTS[@]}" "$VPS_HOST" "cd '$REMOTE_DIR' && ./deploy.sh logs"
        return 0
    fi

    local compose_cmd
    compose_cmd="$(get_compose_cmd)"
    if [ -n "$compose_cmd" ] && $compose_cmd ps -q 2>/dev/null | grep -q .; then
        $compose_cmd logs -f --tail=100
    elif command -v journalctl >/dev/null 2>&1; then
        run_privileged journalctl -u crosspanel-backend -u crosspanel-frontend -f -n 100
    else
        log_error "No active Docker Compose or systemd CrossPanel services found."
        exit 1
    fi
}

update_deployment() {
    show_banner
    local repo_url="${REPO_URL:-https://github.com/novhun/crosspanel.git}"
    if [ -n "$VPS_HOST" ]; then
        build_ssh_opts
        local ver_flag=""
        if [ -n "$RELEASE_VERSION" ]; then
            ver_flag=" --version '${RELEASE_VERSION}'"
        fi
        log_info "Updating CrossPanel on remote VPS ${VPS_HOST} from ${repo_url}..."
        ssh -t "${SSH_OPTS[@]}" "$VPS_HOST" "cd '$REMOTE_DIR' && ./deploy.sh update --mode '${DEPLOY_MODE}' --repo '${repo_url}' --branch '${BRANCH}'${ver_flag}"
        return 0
    fi

    log_info "Checking & downloading updates from ${repo_url}..."
    ensure_git
    if [ -n "$RELEASE_VERSION" ] || [ -d "$ROOT_DIR/.git" ] || ! is_crosspanel_repo "$ROOT_DIR"; then
        if [ -z "$RELEASE_VERSION" ] && [ "$BRANCH_SET" != true ]; then
            RELEASE_VERSION="latest"
        fi
        ensure_repo_from_git true
    elif ensure_python; then
        PYTHONPATH="$ROOT_DIR/backend" "$PYTHON_BIN" -c "from app.services.update_service import UpdateService; print(UpdateService.apply_update())"
    else
        log_error "Unable to download update from ${repo_url}."
        exit 1
    fi

    local compose_cmd
    compose_cmd="$(get_compose_cmd)"
    if [ -n "$compose_cmd" ] && $compose_cmd ps -q 2>/dev/null | grep -q .; then
        deploy_docker_local
    elif command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q crosspanel-backend; then
        deploy_native_local
    else
        log_success "Source updated from ${repo_url}. Run './deploy.sh docker' or './deploy.sh native' to start."
    fi
}

interactive_deploy_menu() {
    show_banner
    echo -e "${CYAN}${BOLD}Choose a deployment action:${RESET}"
    echo "  [1] Download / Update from Git (select release version or latest) & Deploy"
    echo "  [2] Deploy Locally (Native)"
    echo "  [3] Deploy Locally (Docker Compose)"
    echo "  [4] Deploy to Remote Linux VPS via SSH"
    echo "  [5] Check & Auto-Install Required Software (Git, Python, Node)"
    echo "  [6] List Available Releases & Tags"
    echo "  [7] Show CLI Help"
    echo ""
    local choice=""
    read -rp "Select option [1-7] [1]: " choice
    choice="${choice:-1}"
    case "$choice" in
        1) bootstrap_from_git ;;
        2) deploy_native_local ;;
        3) deploy_docker_local ;;
        4) deploy_remote_vps ;;
        5) check_software ;;
        6) list_versions_cmd ;;
        7) show_help ;;
        *)
            log_error "Invalid selection: $choice"
            exit 1
            ;;
    esac
}

parse_args "$@"

case "$ACTION" in
    menu)
        interactive_deploy_menu
        ;;
    git|bootstrap)
        bootstrap_from_git
        ;;
    releases|versions)
        list_versions_cmd
        ;;
    check|doctor)
        check_software
        ;;
    vps|remote)
        deploy_remote_vps
        ;;
    docker)
        deploy_docker_local
        ;;
    native|systemd)
        deploy_native_local
        ;;
    status)
        check_status
        ;;
    logs)
        stream_logs
        ;;
    update)
        update_deployment
        ;;
    install-git)
        show_banner
        ensure_git
        log_success "Git is ready: ${GIT_BIN}"
        ;;
    install-python)
        show_banner
        ensure_python
        log_success "Python 3.10+ environment is ready: ${PYTHON_BIN}"
        ;;
    install-node)
        show_banner
        ensure_node
        log_success "Node.js 18+ environment is ready: ${NODE_BIN}"
        ;;
esac
