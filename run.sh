#!/usr/bin/env bash
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

echo "===================================================="
echo "Starting CrossPanel All-in-One DevOps Control Panel"
echo "===================================================="

PYTHON_VERSION_FALLBACK="3.12.10"
NODE_VERSION_FALLBACK="22.16.0"

run_privileged() {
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

python_is_supported() {
    local cmd="$1"
    command -v "$cmd" >/dev/null 2>&1 || [ -x "$cmd" ] || return 1
    "$cmd" -c "import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1
}

resolve_venv_python() {
    local vdir="$1"
    for candidate in "$vdir/bin/python" "$vdir/Scripts/python.exe" "$vdir/Scripts/python"; do
        if [ -x "$candidate" ] && "$candidate" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then
            if [ -f "$vdir/bin/pip" ] || [ -f "$vdir/Scripts/pip.exe" ] || [ -f "$vdir/Scripts/pip" ] || "$candidate" -m pip --version >/dev/null 2>&1; then
                echo "$candidate"
                return 0
            fi
        fi
    done
    return 1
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
    echo "[INFO] Installing standalone Python 3.12 via uv (no root required)..."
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
    echo "[WARN] Python 3.10+ (with venv & ensurepip) was not found. Attempting automatic installation..."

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
            echo "[INFO] Installing Python 3.12 via Homebrew..."
            "$brew_bin" install python@3.12 || true
            export PATH="/opt/homebrew/opt/python@3.12/bin:/usr/local/opt/python@3.12/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
        elif command -v curl >/dev/null 2>&1; then
            echo "[INFO] Downloading official Python ${PYTHON_VERSION_FALLBACK} macOS installer..."
            local tmp_pkg="/tmp/crosspanel-python-${PYTHON_VERSION_FALLBACK}.pkg"
            if curl -fsSL "https://www.python.org/ftp/python/${PYTHON_VERSION_FALLBACK}/python-${PYTHON_VERSION_FALLBACK}-macos11.pkg" -o "$tmp_pkg"; then
                run_privileged installer -pkg "$tmp_pkg" -target / || true
                rm -f "$tmp_pkg"
                export PATH="/Library/Frameworks/Python.framework/Versions/3.12/bin:$PATH"
            fi
        fi
    elif [ "$os_name" = "Linux" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            echo "[INFO] Installing Python 3, venv, and pip via apt-get..."
            run_privileged apt-get update -y || true
            run_privileged apt-get install -y python3 python3-venv python3-pip || true
        elif command -v dnf >/dev/null 2>&1; then
            echo "[INFO] Installing Python 3 and pip via dnf..."
            run_privileged dnf install -y python3.12 python3.12-pip || run_privileged dnf install -y python3 python3-pip || true
        elif command -v yum >/dev/null 2>&1; then
            echo "[INFO] Installing Python 3 and pip via yum..."
            run_privileged yum install -y python3.12 python3.12-pip || run_privileged yum install -y python3 python3-pip || true
        elif command -v pacman >/dev/null 2>&1; then
            echo "[INFO] Installing Python and pip via pacman..."
            run_privileged pacman -Sy --noconfirm python python-pip || true
        elif command -v zypper >/dev/null 2>&1; then
            echo "[INFO] Installing Python 3 and pip via zypper..."
            run_privileged zypper --non-interactive install python312 python312-pip || run_privileged zypper --non-interactive install python3 python3-pip || true
        elif command -v apk >/dev/null 2>&1; then
            echo "[INFO] Installing Python 3 and pip via apk..."
            run_privileged apk add --no-cache python3 py3-pip || true
        fi
    fi

    # Fallback if OS package manager was unavailable, lacked privileges, or installed Python < 3.10
    if ! find_python >/dev/null 2>&1; then
        install_python_uv || true
    fi
}

ensure_python() {
    if resolve_venv_python "$ROOT_DIR/backend/venv" >/dev/null 2>&1; then
        return 0
    fi

    local py_bin
    py_bin="$(find_python 2>/dev/null || true)"
    if [ -z "$py_bin" ]; then
        install_python
        py_bin="$(find_python 2>/dev/null || true)"
    fi

    if [ -z "$py_bin" ]; then
        echo "[ERROR] Unable to find or install Python 3.10+ (with venv & ensurepip)."
        echo "Please install Python 3.10+ manually from https://www.python.org/downloads/ and re-run ./run.sh."
        exit 1
    fi

    local py_dir
    py_dir="$(dirname "$py_bin")"
    export PATH="${py_dir}:$HOME/.local/bin:$PATH"
    echo "[INFO] Using Python: $py_bin ($("$py_bin" --version 2>&1))"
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

    echo "[INFO] Downloading official Node.js v${NODE_VERSION_FALLBACK} (${node_os}-${node_arch})..."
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
    echo "[WARN] Node.js 18+ (with npm) was not found. Attempting automatic installation..."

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
            echo "[INFO] Installing Node.js 22 via Homebrew..."
            "$brew_bin" install node@22 || "$brew_bin" install node || true
            export PATH="/opt/homebrew/opt/node@22/bin:/usr/local/opt/node@22/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
        fi
    elif [ "$os_name" = "Linux" ]; then
        if command -v apt-get >/dev/null 2>&1; then
            echo "[INFO] Installing Node.js 22 via apt-get..."
            if command -v curl >/dev/null 2>&1; then
                curl -fsSL https://deb.nodesource.com/setup_22.x | run_privileged bash - || true
            fi
            run_privileged apt-get update -y || true
            run_privileged apt-get install -y nodejs || run_privileged apt-get install -y nodejs npm || true
        elif command -v dnf >/dev/null 2>&1; then
            echo "[INFO] Installing Node.js and npm via dnf..."
            run_privileged dnf install -y nodejs npm || true
        elif command -v yum >/dev/null 2>&1; then
            echo "[INFO] Installing Node.js and npm via yum..."
            run_privileged yum install -y nodejs npm || true
        elif command -v pacman >/dev/null 2>&1; then
            echo "[INFO] Installing Node.js and npm via pacman..."
            run_privileged pacman -Sy --noconfirm nodejs npm || true
        elif command -v zypper >/dev/null 2>&1; then
            echo "[INFO] Installing Node.js and npm via zypper..."
            run_privileged zypper --non-interactive install nodejs22 npm22 || run_privileged zypper --non-interactive install nodejs npm || true
        elif command -v apk >/dev/null 2>&1; then
            echo "[INFO] Installing Node.js and npm via apk..."
            run_privileged apk add --no-cache nodejs npm || true
        fi
    fi

    # Fallback if OS package manager was unavailable, lacked privileges, or installed Node.js < 18
    if ! find_node >/dev/null 2>&1; then
        install_node_tarball || true
    fi
}

ensure_node() {
    local node_bin
    node_bin="$(find_node 2>/dev/null || true)"
    if [ -z "$node_bin" ]; then
        install_node
        node_bin="$(find_node 2>/dev/null || true)"
    fi

    if [ -z "$node_bin" ]; then
        echo "[ERROR] Unable to find or install Node.js 18+ (with npm)."
        echo "Please install Node.js 18+ manually from https://nodejs.org/ and re-run ./run.sh."
        exit 1
    fi

    local node_dir
    node_dir="$(dirname "$node_bin")"
    export PATH="${node_dir}:$HOME/.local/bin:$PATH"
    echo "[INFO] Using Node.js: $node_bin ($("$node_bin" --version 2>&1))"
}

ensure_python
ensure_node

if command -v setsid >/dev/null 2>&1; then
    setsid "$ROOT_DIR/backend/run.sh" &
    BACKEND_PID=$!
    setsid "$ROOT_DIR/frontend/run.sh" &
    FRONTEND_PID=$!
else
    "$ROOT_DIR/backend/run.sh" &
    BACKEND_PID=$!
    "$ROOT_DIR/frontend/run.sh" &
    FRONTEND_PID=$!
fi

echo "CrossPanel is starting up!"
echo "Backend API Docs: http://localhost:8000/docs"
echo "Frontend Web UI:  http://localhost:5173"
echo "phpMyAdmin:       http://localhost:8888"

kill_tree() {
    local pid="$1"
    local sig="${2:-TERM}"
    [ -z "$pid" ] && return 0

    if command -v pgrep >/dev/null 2>&1; then
        local child
        for child in $(pgrep -P "$pid" 2>/dev/null || true); do
            kill_tree "$child" "$sig"
        done
    fi

    kill "-$sig" -- "-$pid" 2>/dev/null || true
    kill "-$sig" "$pid" 2>/dev/null || true
}

CLEANED_UP=0
cleanup() {
    [ "$CLEANED_UP" -eq 1 ] && return 0
    CLEANED_UP=1

    echo ""
    echo "[INFO] Stopping CrossPanel Backend & Frontend..."
    kill_tree "$BACKEND_PID" TERM
    kill_tree "$FRONTEND_PID" TERM
    sleep 0.5
    kill_tree "$BACKEND_PID" KILL
    kill_tree "$FRONTEND_PID" KILL
    wait "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
    echo "[SUCCESS] CrossPanel stopped."
}

trap 'cleanup; exit 130' INT TERM
trap 'cleanup' EXIT

wait "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
