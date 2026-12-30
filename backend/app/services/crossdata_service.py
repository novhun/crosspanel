"""
CrossData (cross-db) 1-Click Installer & Multi-Tenant AES-256-GCM SSO Service.

Supports:
  - 1-Click Native OS install (clones/copies cross-db-panel, builds backend + frontend, runs single Node.js server in AUTH_MODE=sso)
  - 1-Click Docker install (builds official Dockerfile & runs container in AUTH_MODE=sso with host.docker.internal)
  - Connecting an external/remote CrossData server URL + shared SSO_SECRET
  - Sealing one-time AES-256-GCM SSO launch tokens compatible byte-for-byte with CrossData's POST /api/sso/launch
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings
from app.services.docker_service import DockerService
from app.services.package_manager import PackageManagerService, get_os_type

CROSSDATA_REPO_URL = "https://github.com/novhun/cross-db-panel.git"
CROSSDATA_DEFAULT_PORT = 4000
CROSSDATA_CONTAINER_NAME = "crosspanel_crossdata"
CROSSDATA_DOCKER_IMAGE = "crosspanel/crossdata:latest"
DB_TOOLS_DIR = os.path.join(settings.DATA_DIR, "db_tools")
CROSSDATA_DIR = os.path.join(DB_TOOLS_DIR, "crossdata")
SSO_CONFIG_FILE = os.path.join(CROSSDATA_DIR, "sso_config.json")


def _detached_popen_kwargs() -> Dict[str, Any]:
    if os.name == "nt":
        flags = 0
        for flag_name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
            flags |= getattr(subprocess, flag_name, 0)
        return {"creationflags": flags, "stdin": subprocess.DEVNULL, "close_fds": True}
    return {"start_new_session": True, "stdin": subprocess.DEVNULL}


def _detect_local_hosts(extra_hosts: str = "") -> str:
    hosts = ["localhost", "127.0.0.1", "[::1]"]
    try:
        hn = socket.gethostname()
        if hn and hn not in hosts:
            hosts.append(hn)
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("8.8.8.8", 80))
        lan_ip = s.getsockname()[0]
        s.close()
        if lan_ip and lan_ip not in hosts:
            hosts.append(lan_ip)
    except Exception:
        pass
    for item in (extra_hosts or "").split(","):
        cleaned = item.strip()
        if cleaned and cleaned not in hosts:
            hosts.append(cleaned)
    return ",".join(hosts)


def _find_local_source_candidates() -> List[str]:
    candidates: List[str] = []
    env_dir = (os.environ.get("CROSSDATA_SOURCE_DIR") or "").strip()
    if env_dir:
        candidates.append(env_dir)
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    parent_dir = os.path.dirname(repo_root)
    candidates.extend([
        os.path.join(parent_dir, "cross-db"),
        os.path.join(parent_dir, "cross-db-panel"),
        os.path.join(os.path.expanduser("~"), "Desktop", "cross-db"),
        os.path.join(os.path.expanduser("~"), "Desktop", "cross-db-panel"),
    ])
    valid: List[str] = []
    seen = set()
    for c in candidates:
        ab = os.path.abspath(c)
        if ab in seen:
            continue
        seen.add(ab)
        if (
            os.path.isfile(os.path.join(ab, "package.json"))
            and os.path.isfile(os.path.join(ab, "backend", "package.json"))
            and os.path.isfile(os.path.join(ab, "frontend", "package.json"))
        ):
            valid.append(ab)
    return valid


def _check_http_health(url: str, timeout: float = 1.0) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "CrossPanel"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def _copy_crossdata_tree(src: str, dst: str) -> None:
    os.makedirs(dst, exist_ok=True)
    ignore = shutil.ignore_patterns(".git", "node_modules", ".DS_Store", "*.sqlite", "secret.key")
    for item in ("package.json", "package-lock.json", "Dockerfile", "docker-compose.yml", "README.md"):
        sp = os.path.join(src, item)
        if os.path.isfile(sp):
            shutil.copy2(sp, os.path.join(dst, item))
    for folder in ("backend", "frontend"):
        sf = os.path.join(src, folder)
        df = os.path.join(dst, folder)
        if os.path.isdir(sf):
            if os.path.isdir(df):
                shutil.rmtree(df, ignore_errors=True)
            shutil.copytree(sf, df, ignore=ignore)


def map_engine_to_crossdata_type(engine: str) -> Optional[str]:
    low = (engine or "").strip().lower()
    if "postgres" in low or low == "pg":
        return "postgres"
    if "maria" in low or "mysql" in low:
        return "mysql"
    if "mongo" in low:
        return "mongodb"
    if "redis" in low:
        return "redis"
    if "sqlite" in low:
        return "sqlite"
    return None


def default_port_for_engine(db_type: str) -> int:
    return {
        "mysql": 3306,
        "postgres": 5432,
        "mongodb": 27017,
        "redis": 6379,
        "sqlite": 0,
    }.get(db_type, 3306)


class CrossDataService:
    """Manages CrossData (cross-db) installation, lifecycle, SSO configuration, and token sealing."""

    @classmethod
    def get_sso_config(cls) -> Dict[str, Any]:
        os.makedirs(CROSSDATA_DIR, exist_ok=True)
        cfg: Dict[str, Any] = {}
        if os.path.isfile(SSO_CONFIG_FILE):
            try:
                loaded = json.loads(open(SSO_CONFIG_FILE, "r", encoding="utf-8").read())
                if isinstance(loaded, dict):
                    cfg = loaded
            except Exception:
                cfg = {}

        changed = False
        if not cfg.get("sso_secret") or len(str(cfg.get("sso_secret"))) < 16:
            cfg["sso_secret"] = secrets.token_hex(32)
            changed = True
        cfg.setdefault("external_url", "")
        cfg.setdefault("allowed_hosts", "")
        cfg.setdefault("app_name", "CrossData")
        cfg.setdefault("return_url", "")
        cfg.setdefault("port", CROSSDATA_DEFAULT_PORT)

        if changed:
            cls._write_sso_config(cfg)
        return cfg

    @classmethod
    def _write_sso_config(cls, cfg: Dict[str, Any]) -> None:
        os.makedirs(CROSSDATA_DIR, exist_ok=True)
        with open(SSO_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        try:
            if os.name != "nt":
                os.chmod(SSO_CONFIG_FILE, 0o600)
        except OSError:
            pass

    @classmethod
    def save_sso_config(
        cls,
        *,
        external_url: Optional[str] = None,
        sso_secret: Optional[str] = None,
        allowed_hosts: Optional[str] = None,
        app_name: Optional[str] = None,
        return_url: Optional[str] = None,
        port: Optional[int] = None,
        regenerate_secret: bool = False,
    ) -> Dict[str, Any]:
        cfg = cls.get_sso_config()
        if external_url is not None:
            clean_url = external_url.strip().rstrip("/")
            if clean_url and not (clean_url.startswith("http://") or clean_url.startswith("https://")):
                raise ValueError("External CrossData URL must start with http:// or https://")
            cfg["external_url"] = clean_url
        if regenerate_secret:
            cfg["sso_secret"] = secrets.token_hex(32)
        elif sso_secret is not None and sso_secret.strip():
            if len(sso_secret.strip()) < 16:
                raise ValueError("SSO_SECRET must be at least 16 characters long.")
            cfg["sso_secret"] = sso_secret.strip()
        if allowed_hosts is not None:
            cfg["allowed_hosts"] = allowed_hosts.strip()
        if app_name is not None and app_name.strip():
            cfg["app_name"] = app_name.strip()[:60]
        if return_url is not None:
            cfg["return_url"] = return_url.strip()
        if port is not None and 1 <= int(port) <= 65535:
            cfg["port"] = int(port)

        cls._write_sso_config(cfg)
        cls._sync_backend_env(cfg)
        return cfg

    @classmethod
    def get_public_sso_config(cls) -> Dict[str, Any]:
        cfg = cls.get_sso_config()
        secret = str(cfg.get("sso_secret") or "")
        masked = f"{secret[:6]}••••••{secret[-4:]}" if len(secret) >= 12 else "••••"
        return {
            "external_url": cfg.get("external_url", ""),
            "has_sso_secret": bool(secret),
            "sso_secret_masked": masked,
            "sso_secret": secret,
            "allowed_hosts": cfg.get("allowed_hosts", ""),
            "app_name": cfg.get("app_name", "CrossData"),
            "return_url": cfg.get("return_url", ""),
            "port": int(cfg.get("port") or CROSSDATA_DEFAULT_PORT),
        }

    @classmethod
    def _sync_backend_env(cls, cfg: Dict[str, Any]) -> None:
        backend_dir = os.path.join(CROSSDATA_DIR, "backend")
        if not os.path.isdir(backend_dir):
            return
        port = int(cfg.get("port") or CROSSDATA_DEFAULT_PORT)
        allowed = _detect_local_hosts(str(cfg.get("allowed_hosts") or ""))
        app_name = str(cfg.get("app_name") or "CrossData").strip() or "CrossData"
        return_url = str(cfg.get("return_url") or "").strip()
        lines = [
            "HOST=0.0.0.0",
            f"PORT={port}",
            "TRUST_PROXY=true",
            "AUTH_MODE=sso",
            f"SSO_SECRET={cfg['sso_secret']}",
            f"ALLOWED_HOSTS={allowed}",
            "CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:8000,http://127.0.0.1:8000",
            f"APP_NAME={app_name}",
            "SESSION_IDLE_MS=1800000",
        ]
        if return_url:
            lines.append(f"RETURN_URL={return_url}")
        env_path = os.path.join(backend_dir, ".env")
        with open(env_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    @classmethod
    def seal_sso_token(cls, payload: Dict[str, Any], secret: Optional[str] = None) -> str:
        """
        Seal an AES-256-GCM launch token matching CrossData's `openSsoToken()`:
        base64url(iv[12] + authTag[16] + ciphertext[...]), key = SHA-256(SSO_SECRET).
        """
        effective_secret = (secret or cls.get_sso_config()["sso_secret"]).strip()
        if len(effective_secret) < 16:
            raise ValueError("CrossData SSO_SECRET must be at least 16 characters.")

        raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            key = hashlib.sha256(effective_secret.encode("utf-8")).digest()
            iv = secrets.token_bytes(12)
            enc = AESGCM(key).encrypt(iv, raw_json, None)
            ciphertext, tag = enc[:-16], enc[-16:]
            packed = iv + tag + ciphertext
            return base64.urlsafe_b64encode(packed).rstrip(b"=").decode("ascii")
        except ImportError:
            # Fallback to Node.js built-in crypto if cryptography wheel isn't installed
            node_bin = PackageManagerService.find_binary(["node", "node.exe"])
            if not node_bin:
                raise RuntimeError("Either Python 'cryptography' or Node.js is required to seal CrossData SSO tokens.")
            script = (
                "const c=require('node:crypto');"
                "const d=JSON.parse(process.argv[1]);"
                "const k=c.createHash('sha256').update(process.argv[2]).digest();"
                "const iv=c.randomBytes(12);"
                "const ci=c.createCipheriv('aes-256-gcm',k,iv);"
                "const e=Buffer.concat([ci.update(JSON.stringify(d),'utf8'),ci.final()]);"
                "process.stdout.write(Buffer.concat([iv,ci.getAuthTag(),e]).toString('base64url'));"
            )
            res = subprocess.run(
                [node_bin, "-e", script, raw_json.decode("utf-8"), effective_secret],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0 or not res.stdout.strip():
                raise RuntimeError(res.stderr.strip() or "Failed to seal SSO token via Node.js crypto.")
            return res.stdout.strip()

    @classmethod
    def build_sso_launch_payload(
        cls,
        *,
        engine: str,
        database: str,
        host: str,
        port: int,
        username: str,
        password: str,
        auth_source: str = "",
        return_url: str = "",
        read_only: bool = False,
        target_is_docker: bool = False,
    ) -> Tuple[Dict[str, Any], str]:
        db_type = map_engine_to_crossdata_type(engine)
        if not db_type or db_type == "sqlite":
            raise ValueError(
                "CrossData SSO supports PostgreSQL, MariaDB, MySQL, MongoDB, and Redis (SQLite is disabled in SSO mode for security)."
            )

        effective_host = (host or "127.0.0.1").strip()
        if target_is_docker and effective_host in ("127.0.0.1", "localhost", "::1"):
            effective_host = "host.docker.internal"

        effective_port = int(port) if port and int(port) > 0 else default_port_for_engine(db_type)
        display_engine = (engine or db_type).strip()
        conn_name = f"{database} ({display_engine})" if database else f"{display_engine} ({effective_host})"

        effective_username = (username or "").strip()
        effective_password = password or ""

        # MongoDB & Redis without a password should connect unauthenticated instead of sending empty-password AUTH
        if db_type in ("mongodb", "redis") and not effective_password:
            effective_username = ""

        payload: Dict[str, Any] = {
            "jti": secrets.token_hex(16),
            "exp": int(time.time() * 1000) + 120_000,  # 2-minute one-time launch token (< 5m max)
            "name": conn_name[:120],
            "type": db_type,
            "host": effective_host,
            "port": effective_port,
            "username": effective_username,
            "password": effective_password,
            "database": database or "",
            "ssl": False,
            "readOnly": bool(read_only),
        }
        if db_type == "mongodb" and effective_username:
            resolved_auth_source = (auth_source or "").strip()
            if not resolved_auth_source:
                resolved_auth_source = database if (database and effective_username.lower() != "admin") else "admin"
            payload["authSource"] = resolved_auth_source
        if return_url:
            payload["returnUrl"] = return_url[:500]
        token = cls.seal_sso_token(payload)
        return payload, token

    @classmethod
    def is_native_installed(cls) -> bool:
        return (
            os.path.isfile(os.path.join(CROSSDATA_DIR, "backend", "dist", "server.js"))
            and os.path.isfile(os.path.join(CROSSDATA_DIR, "frontend", "dist", "index.html"))
        )

    @classmethod
    def is_native_running(cls, port: int, pid_running: bool = False) -> bool:
        if _check_http_health(f"http://127.0.0.1:{port}/api/health", timeout=0.6):
            return True
        return pid_running

    @classmethod
    async def prepare_source(cls) -> Tuple[bool, str]:
        """Ensure CrossData source exists in DB_TOOLS_DIR/crossdata via git clone or local copy."""
        os.makedirs(DB_TOOLS_DIR, exist_ok=True)
        has_pkg = (
            os.path.isfile(os.path.join(CROSSDATA_DIR, "package.json"))
            and os.path.isfile(os.path.join(CROSSDATA_DIR, "backend", "package.json"))
            and os.path.isfile(os.path.join(CROSSDATA_DIR, "frontend", "package.json"))
        )
        if has_pkg:
            return True, "Using existing CrossData source directory."

        # Prefer local sibling cross-db repo if present on this host (instant & works offline), else git clone
        local_hits = _find_local_source_candidates()
        if local_hits:
            try:
                await asyncio.to_thread(_copy_crossdata_tree, local_hits[0], CROSSDATA_DIR)
                return True, f"Copied CrossData source from {local_hits[0]}."
            except Exception as exc:
                # Fall through to git clone
                pass

        git_bin = PackageManagerService.find_binary(["git", "git.exe"])
        if not git_bin:
            return False, "Git is required to download CrossData from GitHub (or place cross-db next to CrossPanel)."

        # Clone into temporary subdir first if CROSSDATA_DIR already holds sso_config.json
        tmp_clone = f"{CROSSDATA_DIR}._clone"
        if os.path.isdir(tmp_clone):
            shutil.rmtree(tmp_clone, ignore_errors=True)
        res = await PackageManagerService.run_exec(
            [git_bin, "clone", "--depth", "1", CROSSDATA_REPO_URL, tmp_clone],
            timeout=180.0,
        )
        if not res.get("success"):
            shutil.rmtree(tmp_clone, ignore_errors=True)
            return False, res.get("stderr") or res.get("stdout") or f"Failed to clone {CROSSDATA_REPO_URL}"

        try:
            await asyncio.to_thread(_copy_crossdata_tree, tmp_clone, CROSSDATA_DIR)
        finally:
            shutil.rmtree(tmp_clone, ignore_errors=True)
        return True, f"Cloned CrossData from {CROSSDATA_REPO_URL}."

    @classmethod
    async def install_native(cls, port: int = CROSSDATA_DEFAULT_PORT) -> Dict[str, Any]:
        node_bin = PackageManagerService.find_binary(["node", "node.exe"], service_key="nodejs") or PackageManagerService.find_binary(["node", "node.exe"])
        npm_names = ["npm.cmd", "npm"] if os.name == "nt" else ["npm", "npm.cmd"]
        npm_bin = PackageManagerService.find_binary(npm_names, service_key="nodejs") or PackageManagerService.find_binary(npm_names)
        if not node_bin or not npm_bin:
            return {
                "success": False,
                "requires_terminal": False,
                "message": "Node.js 22+ and npm are required for native CrossData. Install Node.js from Applications or choose Docker mode.",
            }

        ok, msg = await cls.prepare_source()
        if not ok:
            return {"success": False, "requires_terminal": False, "message": msg}

        env = dict(os.environ)
        node_dir = os.path.dirname(node_bin)
        if node_dir and node_dir not in env.get("PATH", ""):
            env["PATH"] = f"{node_dir}{os.pathsep}{env.get('PATH', '')}"

        # Install dependencies & build if dist or node_modules missing
        if not os.path.isdir(os.path.join(CROSSDATA_DIR, "node_modules")):
            inst = await PackageManagerService.run_exec(
                [npm_bin, "install", "--no-audit", "--no-fund"],
                cwd=CROSSDATA_DIR,
                env=env,
                timeout=360.0,
            )
            if not inst.get("success"):
                return {
                    "success": False,
                    "requires_terminal": False,
                    "output": inst.get("stderr") or inst.get("stdout") or "",
                    "message": f"npm install failed for CrossData: {inst.get('stderr') or inst.get('stdout') or 'unknown error'}",
                }

        if not cls.is_native_installed():
            bld = await PackageManagerService.run_exec(
                [npm_bin, "run", "build"],
                cwd=CROSSDATA_DIR,
                env=env,
                timeout=300.0,
            )
            if not bld.get("success"):
                return {
                    "success": False,
                    "requires_terminal": False,
                    "output": bld.get("stderr") or bld.get("stdout") or "",
                    "message": f"CrossData build failed: {bld.get('stderr') or bld.get('stdout') or 'unknown error'}",
                }

        cfg = cls.save_sso_config(port=port)
        with open(os.path.join(CROSSDATA_DIR, "meta.json"), "w", encoding="utf-8") as f:
            json.dump({"port": port, "mode": "native", "auth_mode": "sso"}, f)

        return await cls.start_native(port, cfg=cfg)

    @classmethod
    async def start_native(cls, port: int = CROSSDATA_DEFAULT_PORT, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        node_bin = PackageManagerService.find_binary(["node", "node.exe"], service_key="nodejs") or PackageManagerService.find_binary(["node", "node.exe"])
        server_js = os.path.join(CROSSDATA_DIR, "backend", "dist", "server.js")
        if not node_bin or not os.path.isfile(server_js):
            return {
                "success": False,
                "message": "CrossData native build not found. Click Install (Native) first.",
            }

        active_cfg = cfg or cls.get_sso_config()
        if int(active_cfg.get("port") or 0) != int(port):
            active_cfg = cls.save_sso_config(port=port)
        else:
            cls._sync_backend_env(active_cfg)

        # Ensure any previous CrossData instance is stopped cleanly
        from app.controllers.database_controller import _kill_tool_pid
        _kill_tool_pid(CROSSDATA_DIR, port=port)

        env = dict(os.environ)
        env.update({
            "NODE_ENV": "production",
            "HOST": "0.0.0.0",
            "PORT": str(port),
            "TRUST_PROXY": "true",
            "AUTH_MODE": "sso",
            "SSO_SECRET": str(active_cfg["sso_secret"]),
            "ALLOWED_HOSTS": _detect_local_hosts(str(active_cfg.get("allowed_hosts") or "")),
            "APP_NAME": str(active_cfg.get("app_name") or "CrossData"),
        })
        if active_cfg.get("return_url"):
            env["RETURN_URL"] = str(active_cfg["return_url"])

        log_path = os.path.join(CROSSDATA_DIR, "tool.log")
        with open(log_path, "ab") as out_fp:
            proc = subprocess.Popen(
                [node_bin, server_js],
                cwd=CROSSDATA_DIR,
                env=env,
                stdout=out_fp,
                stderr=out_fp,
                **_detached_popen_kwargs(),
            )
        with open(os.path.join(CROSSDATA_DIR, ".tool.pid"), "w", encoding="utf-8") as pf:
            pf.write(str(proc.pid))

        # Wait up to 8 seconds for /api/health
        health_url = f"http://127.0.0.1:{port}/api/health"
        for _ in range(16):
            if proc.poll() is not None:
                break
            if await asyncio.to_thread(_check_http_health, health_url, 0.5):
                return {
                    "success": True,
                    "url": f"http://localhost:{port}",
                    "message": f"CrossData (SSO) started natively on http://localhost:{port}.",
                }
            await asyncio.sleep(0.5)

        tail = ""
        if os.path.isfile(log_path):
            try:
                tail = "\n".join(open(log_path, "r", encoding="utf-8", errors="replace").read().splitlines()[-10:]).strip()
            except Exception:
                pass
        if proc.poll() is None:
            return {
                "success": True,
                "url": f"http://localhost:{port}",
                "message": f"CrossData (SSO) launched on port {port} (starting up).",
            }
        return {
            "success": False,
            "message": f"CrossData exited after launch.{(' Logs: ' + tail) if tail else ''}",
        }

    @classmethod
    async def start_docker(cls, port: int = CROSSDATA_DEFAULT_PORT, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Start or recreate the CrossData Docker container with current SSO_SECRET & settings (without rebuilding image)."""
        is_docker = await DockerService.is_docker_running()
        if not is_docker:
            return {
                "success": False,
                "requires_terminal": False,
                "message": "Docker daemon is not running or not installed.",
            }
        active_cfg = cfg or cls.get_sso_config()
        if int(active_cfg.get("port") or 0) != int(port):
            active_cfg = cls.save_sso_config(port=port)
        allowed = _detect_local_hosts(str(active_cfg.get("allowed_hosts") or ""))
        await DockerService.run_cmd(["docker", "rm", "-f", CROSSDATA_CONTAINER_NAME], timeout=20.0)
        run_args = [
            "docker", "run", "-d",
            "--name", CROSSDATA_CONTAINER_NAME,
            "--restart", "always",
            "--add-host=host.docker.internal:host-gateway",
            "-p", f"{port}:4000",
            "-e", "HOST=0.0.0.0",
            "-e", "PORT=4000",
            "-e", "TRUST_PROXY=true",
            "-e", "AUTH_MODE=sso",
            "-e", f"SSO_SECRET={active_cfg['sso_secret']}",
            "-e", f"ALLOWED_HOSTS={allowed}",
            "-e", f"APP_NAME={active_cfg.get('app_name') or 'CrossData'}",
            "-e", "DISABLED_ENGINES=sqlite",
        ]
        if active_cfg.get("return_url"):
            run_args.extend(["-e", f"RETURN_URL={active_cfg['return_url']}"])
        run_args.append(CROSSDATA_DOCKER_IMAGE)

        run_res = await DockerService.run_cmd(run_args, timeout=60.0)
        if run_res.get("success"):
            with open(os.path.join(CROSSDATA_DIR, "meta.json"), "w", encoding="utf-8") as f:
                json.dump({"port": port, "mode": "docker", "auth_mode": "sso"}, f)
        return {
            "success": bool(run_res.get("success")),
            "requires_terminal": False,
            "url": f"http://localhost:{port}",
            "message": (
                f"CrossData (SSO) Docker container started on http://localhost:{port}."
                if run_res.get("success")
                else (run_res.get("stderr") or run_res.get("stdout") or "Failed to start CrossData container.")
            ),
        }

    @classmethod
    async def install_docker(cls, port: int = CROSSDATA_DEFAULT_PORT) -> Dict[str, Any]:
        is_docker = await DockerService.is_docker_running()
        if not is_docker:
            return {
                "success": False,
                "requires_terminal": False,
                "message": "Docker daemon is not running or not installed. Start Docker or choose Native OS mode.",
            }

        ok, msg = await cls.prepare_source()
        if not ok:
            return {"success": False, "requires_terminal": False, "message": msg}

        build_res = await DockerService.run_cmd(
            ["docker", "build", "-t", CROSSDATA_DOCKER_IMAGE, CROSSDATA_DIR],
            timeout=600.0,
        )
        if not build_res.get("success"):
            return {
                "success": False,
                "requires_terminal": False,
                "output": build_res.get("stderr") or build_res.get("stdout") or "",
                "message": f"Docker build failed for CrossData: {build_res.get('stderr') or build_res.get('stdout')}",
            }

        cfg = cls.save_sso_config(port=port)
        return await cls.start_docker(port=port, cfg=cfg)
