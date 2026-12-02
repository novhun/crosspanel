#!/usr/bin/env bash
# ==============================================================================
# CrossPanel VPS & Production Deployment Script (Linux / macOS)
# ==============================================================================
# Supports:
#   1. Remote VPS deployment over SSH (Docker Compose or Native Systemd + Nginx)
#   2. Direct on-VPS / local production deployment via Docker Compose
#   3. Direct on-VPS native Linux deployment via Systemd + Nginx + Certbot SSL
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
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
DEPLOY_MODE="${DEPLOY_MODE:-docker}"
DOMAIN="${DOMAIN:-}"
ENABLE_SSL=false
CONFIGURE_FIREWALL=true
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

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
  vps, remote     Deploy CrossPanel from this machine to a remote Linux VPS via SSH
  docker          Deploy/update on current host/VPS using Docker Compose
  native          Deploy/update natively on Linux VPS (Systemd + optional Nginx/SSL)
  status          Check deployment status (local or remote with --host)
  logs            Stream deployment logs (local or remote with --host)
  update          Check, download, and apply updates from GitHub (novhun/crosspanel.git)
  help            Show this help message

Options:
  --host <user@ip>      Remote VPS SSH target (e.g. root@203.0.113.10)
  --port <port>         Remote SSH port (default: 22)
  --key <path>          Path to SSH private key (.pem / id_ed25519)
  --dir <path>          Remote install directory on VPS (default: /opt/crosspanel)
  --mode <docker|native>
                        Deployment mode on VPS (default: docker)
  --domain <domain>     Domain name for Nginx reverse proxy (native mode)
  --ssl                 Provision Let's Encrypt SSL via Certbot (requires --domain)
  --no-firewall         Skip UFW firewall rule configuration

Examples:
  # 1. Interactive remote VPS deployment
  ./deploy.sh vps

  # 2. Deploy to remote VPS using Docker Compose
  ./deploy.sh vps --host root@203.0.113.10 --mode docker

  # 3. Deploy to remote VPS natively with Systemd, Nginx, and HTTPS SSL
  ./deploy.sh vps --host root@203.0.113.10 --mode native --domain panel.example.com --ssl

  # 4. Run directly on the VPS itself (Docker Compose)
  ./deploy.sh docker

  # 5. Run directly on a Linux VPS natively (Systemd + Nginx)
  sudo ./deploy.sh native --domain panel.example.com --ssl

  # 6. Check remote VPS status or logs
  ./deploy.sh status --host root@203.0.113.10
  ./deploy.sh logs --host root@203.0.113.10
EOF
}

parse_args() {
    if [ $# -eq 0 ]; then
        show_help
        exit 0
    fi

    case "$1" in
        help|--help|-h)
            show_help
            exit 0
            ;;
        vps|remote|docker|native|systemd|status|logs|update)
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
                shift 2
                ;;
            --mode)
                DEPLOY_MODE="${2:-docker}"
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
    if [ ! -f "$ROOT_DIR/.env" ]; then
        if [ -f "$ROOT_DIR/.env.example" ]; then
            log_info "Creating .env from .env.example..."
            cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
            local new_key
            new_key="$(generate_secret_key)"
            if grep -q "^SECRET_KEY=" "$ROOT_DIR/.env"; then
                if [ "$(uname -s)" = "Darwin" ]; then
                    sed -i '' "s|^SECRET_KEY=.*|SECRET_KEY=${new_key}|" "$ROOT_DIR/.env"
                else
                    sed -i "s|^SECRET_KEY=.*|SECRET_KEY=${new_key}|" "$ROOT_DIR/.env"
                fi
            else
                echo "SECRET_KEY=${new_key}" >> "$ROOT_DIR/.env"
            fi
            log_success "Generated production .env with unique SECRET_KEY."
        else
            log_warn ".env.example not found; skipping .env creation."
        fi
    else
        log_info "Existing .env detected; preserving configuration."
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

deploy_docker_local() {
    show_banner
    log_info "Deploying CrossPanel via Docker Compose..."

    if ! command -v docker >/dev/null 2>&1; then
        log_error "Docker is not installed. Install Docker first or run with --mode native."
        exit 1
    fi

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
    echo " * Web UI:       http://localhost:${FRONTEND_PORT}"
    echo " * Backend API:  http://localhost:${BACKEND_PORT}"
    echo " * Swagger Docs: http://localhost:${BACKEND_PORT}/docs"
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
    if [ "$(uname -s)" != "Linux" ]; then
        log_error "Native systemd VPS deployment is only supported on Linux. Use './deploy.sh vps' from macOS to deploy to a remote Linux VPS."
        exit 1
    fi

    log_info "Deploying CrossPanel natively on Linux VPS..."
    ensure_env_file
    mkdir -p "$ROOT_DIR/data/projects" "$ROOT_DIR/data/playbooks"

    # 1. Backend setup
    log_info "Setting up Python backend..."
    cd "$ROOT_DIR/backend"
    if [ ! -f "venv/bin/python" ]; then
        python3 -m venv venv
    fi
    ./venv/bin/python -m pip install --upgrade pip
    ./venv/bin/python -m pip install -r requirements.txt

    # 2. Frontend production build
    log_info "Building production frontend..."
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
        node_bin="$(command -v node)"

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
    if [ -n "$DOMAIN" ] || command -v nginx >/dev/null 2>&1; then
        configure_nginx
    fi
    configure_ufw

    echo ""
    log_success "Native VPS deployment completed!"
    if [ -n "$DOMAIN" ]; then
        echo " * Panel URL:    http://${DOMAIN}"
    else
        echo " * Web UI:       http://localhost:${FRONTEND_PORT}"
    fi
    echo " * Backend API:  http://localhost:${BACKEND_PORT}"
    echo " * Service Logs: sudo journalctl -u crosspanel-backend -u crosspanel-frontend -f"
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
    local repo_url="https://github.com/novhun/crosspanel.git"
    if [ -n "$VPS_HOST" ]; then
        build_ssh_opts
        log_info "Updating CrossPanel on remote VPS ${VPS_HOST} from ${repo_url}..."
        ssh -t "${SSH_OPTS[@]}" "$VPS_HOST" "cd '$REMOTE_DIR' && ./deploy.sh update --mode '${DEPLOY_MODE}'"
        return 0
    fi

    log_info "Checking & downloading updates from ${repo_url}..."
    if [ -d "$ROOT_DIR/.git" ] && command -v git >/dev/null 2>&1; then
        local branch
        branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo 'master')"
        [ "$branch" = "HEAD" ] && branch="master"
        git fetch "$repo_url" "$branch"
        git pull --ff-only "$repo_url" "$branch"
    elif command -v python3 >/dev/null 2>&1; then
        PYTHONPATH="$ROOT_DIR/backend" python3 -c "from app.services.update_service import UpdateService; print(UpdateService.apply_update())"
    else
        log_error "Neither git nor python3 available to download update."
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

parse_args "$@"

case "$ACTION" in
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
esac
