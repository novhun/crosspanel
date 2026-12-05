#!/usr/bin/env bash
# ==============================================================================
# CrossPanel Full-Stack Build & Local Multi-OS Release Script (Linux / macOS)
# ==============================================================================
set -e

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

# Text Colors
RED="\033[0;31m"
GREEN="\033[0;32m"
YELLOW="\033[1;33m"
BLUE="\033[0;34m"
CYAN="\033[0;36m"
BOLD="\033[1m"
RESET="\033[0m"

log_info() { echo -e "${BLUE}[INFO]${RESET} $1"; }
log_success() { echo -e "${GREEN}[SUCCESS]${RESET} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${RESET} $1"; }
log_error() { echo -e "${RED}[ERROR]${RESET} $1"; }

show_banner() {
    echo -e "${CYAN}${BOLD}"
    echo "===================================================="
    echo "       CrossPanel Full-Stack Build System           "
    echo "===================================================="
    echo -e "${RESET}"
}

show_help() {
    show_banner
    echo "Usage: ./build.sh [target] [os] [arch]"
    echo ""
    echo "Targets:"
    echo "  all                     Build frontend and configure backend (Default)"
    echo "  frontend                Install dependencies and build production frontend (.output)"
    echo "  backend                 Set up Python virtualenv and install requirements"
    echo "  release [all|os] [arch] Package production app bundles into release_dist/"
    echo "                          (default: all = linux-x64, macos-arm64, windows-x64)"
    echo "  windows [arch]          Shortcut for: ./build.sh release windows [x64|arm64]"
    echo "  linux [arch]            Shortcut for: ./build.sh release linux [x64|arm64]"
    echo "  macos [arch]            Shortcut for: ./build.sh release macos [arm64|x64]"
    echo "  native                  Build native installer for current OS (.dmg on macOS, .deb on Linux)"
    echo "  dmg                     Build native macOS .dmg installer (requires macOS)"
    echo "  deb | dpkg              Build native Debian/Ubuntu .deb package (requires Linux)"
    echo "  exe                     Build native Windows .exe (requires Windows)"
    echo "  docker                  Build production Docker images with docker compose"
    echo "  desktop                 Install optional pywebview dependencies for desktop window"
    echo "  clean                   Remove build artifacts (.output, dist, release_dist, caches)"
    echo "  help                    Display this help message"
    echo ""
    echo "Examples:"
    echo "  ./build.sh native               # Build .dmg (macOS) or .deb (Linux) locally"
    echo "  ./build.sh dmg                  # Build macOS CrossPanel .dmg into release_dist/"
    echo "  ./build.sh deb                  # Build Linux crosspanel_*.deb (dpkg) into release_dist/"
    echo "  ./build.sh release              # Build portable Linux, macOS, and Windows bundles locally"
    echo ""
}

build_frontend() {
    log_info "Starting Frontend build..."
    if ! command -v node >/dev/null 2>&1; then
        log_error "Node.js is not installed or not found in PATH. Please install Node.js 18+."
        exit 1
    fi
    if ! command -v npm >/dev/null 2>&1; then
        log_error "npm is not installed or not found in PATH."
        exit 1
    fi

    cd "$ROOT_DIR/frontend"
    if [ ! -d "node_modules" ]; then
        log_info "Installing frontend dependencies (npm install --legacy-peer-deps)..."
        npm install --legacy-peer-deps
    fi

    log_info "Compiling production assets with Vite / TanStack Start..."
    npm run build
    log_success "Frontend build completed successfully."
    cd "$ROOT_DIR"
}

find_python() {
    local fallback=""
    for cmd in python3.13 python3.12 python3.11 python3.10 python3 python; do
        if command -v "$cmd" >/dev/null 2>&1; then
            [ -z "$fallback" ] && fallback="$cmd"
            if "$cmd" -c "import venv, ensurepip" >/dev/null 2>&1; then
                echo "$cmd"
                return 0
            fi
        fi
    done
    [ -n "$fallback" ] && echo "$fallback"
}

resolve_venv_python() {
    local vdir="${1:-venv}"
    if [ -f "$vdir/bin/python" ] && [ -f "$vdir/bin/pip" ]; then
        echo "$vdir/bin/python"
    elif [ -f "$vdir/Scripts/python.exe" ] && [ -f "$vdir/Scripts/pip.exe" ]; then
        echo "$vdir/Scripts/python.exe"
    elif [ -f "$vdir/Scripts/python" ] && [ -f "$vdir/Scripts/pip" ]; then
        echo "$vdir/Scripts/python"
    fi
}

build_backend() {
    log_info "Configuring Backend environment..."
    cd "$ROOT_DIR/backend"

    PY_CMD="$(find_python)"
    if [ -z "$PY_CMD" ]; then
        log_error "Python 3 is not installed or not found in PATH. Please install Python 3.10+."
        exit 1
    fi

    VENV_PY="$(resolve_venv_python "./venv")"
    if [ -z "$VENV_PY" ]; then
        rm -rf venv
        log_info "Creating Python virtual environment using $PY_CMD..."
        VENV_ARGS=""
        if [ "$(uname -s)" = "Linux" ] && [ -x /usr/bin/python3 ]; then
            SYS_VER="$(/usr/bin/python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
            PY_VER="$("$PY_CMD" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
            if [ -n "$SYS_VER" ] && [ "$SYS_VER" = "$PY_VER" ]; then
                VENV_ARGS="--system-site-packages"
            fi
        fi
        "$PY_CMD" -m venv $VENV_ARGS venv
        VENV_PY="$(resolve_venv_python "./venv")"
    fi

    log_info "Upgrading pip and installing requirements from requirements.txt..."
    "$VENV_PY" -m pip install --upgrade pip
    "$VENV_PY" -m pip install -r requirements.txt

    log_success "Backend environment configured successfully."
    cd "$ROOT_DIR"
}

build_release() {
    local rel_os="${1:-all}"
    local rel_arch="${2:-}"
    [ "$rel_os" = "mac" ] && rel_os="macos"

    log_info "Building production release bundle(s) for OS: $rel_os"

    if [ ! -d "$ROOT_DIR/frontend/.output/public/assets" ] && [ ! -f "$ROOT_DIR/frontend/dist/index.html" ]; then
        log_info "Pre-built frontend assets not found yet. Building frontend first..."
        build_frontend
    fi

    local py_cmd
    py_cmd="$(resolve_venv_python "$ROOT_DIR/backend/venv")"
    if [ -z "$py_cmd" ]; then
        py_cmd="$(find_python)"
    fi
    if [ -z "$py_cmd" ]; then
        log_error "Python 3.10+ is required to package release bundles."
        exit 1
    fi

    local pkg_args=(
        "$ROOT_DIR/scripts/package_release.py"
        --root "$ROOT_DIR"
        --os "$rel_os"
        --out "$ROOT_DIR/release_dist"
        --manifest
    )
    if [ -n "$rel_arch" ]; then
        pkg_args+=(--arch "$rel_arch")
    fi

    log_info "Packaging CrossPanel release archive(s) into release_dist/ ..."
    "$py_cmd" "${pkg_args[@]}"

    echo ""
    log_success "Local OS release build completed! Output folder: $ROOT_DIR/release_dist"
    ls -lh "$ROOT_DIR/release_dist"
}

build_native() {
    local fmt="${1:-auto}"
    [ "$fmt" = "dpkg" ] && fmt="deb"

    log_info "Building native OS production package (format: $fmt)..."

    if [ ! -d "$ROOT_DIR/frontend/.output/public/assets" ] && [ ! -f "$ROOT_DIR/frontend/dist/index.html" ]; then
        log_info "Pre-built frontend assets not found yet. Building frontend first..."
        build_frontend
    fi

    local py_cmd
    py_cmd="$(resolve_venv_python "$ROOT_DIR/backend/venv")"
    if [ -z "$py_cmd" ]; then
        py_cmd="$(find_python)"
    fi
    if [ -z "$py_cmd" ]; then
        log_error "Python 3.10+ is required to build native packages."
        exit 1
    fi

    "$py_cmd" "$ROOT_DIR/scripts/build_native_pkg.py" \
        --root "$ROOT_DIR" \
        --format "$fmt" \
        --out "$ROOT_DIR/release_dist"

    echo ""
    log_success "Native package build completed! Output folder: $ROOT_DIR/release_dist"
    ls -lh "$ROOT_DIR/release_dist"
}

build_docker() {
    log_info "Building CrossPanel Docker containers..."
    if ! command -v docker >/dev/null 2>&1; then
        log_error "Docker is not installed or not running."
        exit 1
    fi

    docker compose build
    log_success "Docker images built successfully."
}

build_desktop() {
    log_info "Configuring desktop dependencies (pywebview)..."
    cd "$ROOT_DIR/backend"
    VENV_PY="$(resolve_venv_python "./venv")"
    if [ -z "$VENV_PY" ]; then
        log_warn "Backend venv not found. Running backend setup first..."
        build_backend
        VENV_PY="$(resolve_venv_python "./venv")"
    fi
    "$VENV_PY" -m pip install pywebview
    if [ "$(uname -s)" = "Linux" ]; then
        if ! "$VENV_PY" -c "import gi; gi.require_version('WebKit2', '4.0')" >/dev/null 2>&1 \
           && ! "$VENV_PY" -c "import qtpy; from qtpy import QtWebEngineWidgets" >/dev/null 2>&1; then
            log_info "Installing Qt WebEngine backend for Linux desktop..."
            "$VENV_PY" -m pip install PyQt6 PyQt6-WebEngine qtpy
        fi
    fi
    log_success "Desktop pywebview package installed."
    cd "$ROOT_DIR"
}

clean_artifacts() {
    log_info "Cleaning build artifacts and temporary files..."
    rm -rf "$ROOT_DIR/frontend/.output" "$ROOT_DIR/frontend/dist" "$ROOT_DIR/release_dist"
    find "$ROOT_DIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find "$ROOT_DIR" -type f -name "*.pyc" -delete 2>/dev/null || true
    log_success "Clean completed."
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

print_host_urls() {
    local pub_ip lan_ip
    pub_ip="$(detect_public_ip)"
    lan_ip="$(detect_local_ip)"
    if [ -n "$pub_ip" ]; then
        echo " * Public IP:         ${pub_ip}"
        echo " * Public Web UI:     http://${pub_ip}:8000/  (or http://${pub_ip}:5173)"
    elif [ -n "$lan_ip" ]; then
        echo " * Network IP:        ${lan_ip}"
        echo " * Network Web UI:    http://${lan_ip}:8000/  (or http://${lan_ip}:5173)"
    fi
    echo " * Local Web UI:      http://localhost:8000/  (or http://localhost:5173)"
}

TARGET="${1:-all}"
ARG2="${2:-}"
ARG3="${3:-}"

case "$TARGET" in
    frontend)
        show_banner
        build_frontend
        ;;
    backend)
        show_banner
        build_backend
        ;;
    release)
        show_banner
        build_release "${ARG2:-all}" "$ARG3"
        ;;
    windows|linux|macos|mac)
        show_banner
        build_release "$TARGET" "$ARG2"
        ;;
    native)
        show_banner
        build_native "auto"
        ;;
    exe|dmg|deb|dpkg)
        show_banner
        build_native "$TARGET"
        ;;
    docker)
        show_banner
        build_docker
        ;;
    desktop)
        show_banner
        build_desktop
        ;;
    clean)
        show_banner
        clean_artifacts
        ;;
    help|--help|-h)
        show_help
        ;;
    all)
        show_banner
        build_backend
        build_frontend
        echo ""
        log_success "Full stack build completed successfully!"
        print_host_urls
        echo " * Run web panel:     ./run.sh"
        echo " * Run desktop app:   ./desktop.sh"
        echo " * Build OS releases: ./build.sh release"
        echo " * Docker compose:    docker compose up -d"
        echo ""
        ;;
    *)
        log_error "Unknown build target: $TARGET"
        show_help
        exit 1
        ;;
esac
