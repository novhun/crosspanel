import json
import os
import re
import shutil
import sys
from typing import Any, Dict, List, Optional, Tuple

from app.services.package_manager import PackageManagerService


def _read_text_safe(path: str, limit: int = 32768) -> str:
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="ignore") as fp:
                return fp.read(limit)
    except Exception:
        pass
    return ""


def _read_package_json(work_dir: str) -> Dict[str, Any]:
    raw = _read_text_safe(os.path.join(work_dir, "package.json"), limit=131072)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _all_node_deps(pkg: Dict[str, Any]) -> Dict[str, str]:
    merged: Dict[str, str] = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        sub = pkg.get(key)
        if isinstance(sub, dict):
            for k, v in sub.items():
                merged[str(k)] = str(v)
    return merged


def detect_node_package_manager(work_dir: str) -> Tuple[str, Optional[str]]:
    """Return (pm_name, binary_path) honoring lockfiles/packageManager when installed, falling back to npm."""
    candidates: List[Tuple[str, List[str]]] = []
    pkg_manager_hint = ""
    pkg_json_path = os.path.join(work_dir, "package.json")
    if os.path.isfile(pkg_json_path):
        try:
            with open(pkg_json_path, "r", encoding="utf-8", errors="ignore") as f:
                pm_val = str(json.load(f).get("packageManager") or "").strip().lower()
                if pm_val.startswith("pnpm"):
                    pkg_manager_hint = "pnpm"
                elif pm_val.startswith("yarn"):
                    pkg_manager_hint = "yarn"
                elif pm_val.startswith("bun"):
                    pkg_manager_hint = "bun"
        except Exception:
            pass

    if os.path.isfile(os.path.join(work_dir, "pnpm-lock.yaml")) or pkg_manager_hint == "pnpm":
        candidates.append(("pnpm", ["pnpm", "pnpm.cmd"]))
    elif os.path.isfile(os.path.join(work_dir, "yarn.lock")) or pkg_manager_hint == "yarn":
        candidates.append(("yarn", ["yarn", "yarn.cmd"]))
    elif os.path.isfile(os.path.join(work_dir, "bun.lockb")) or os.path.isfile(os.path.join(work_dir, "bun.lock")) or pkg_manager_hint == "bun":
        candidates.append(("bun", ["bun", "bun.exe"]))

    candidates.append(("npm", ["npm", "npm.cmd"]))

    for pm_name, bins in candidates:
        hit = PackageManagerService.find_binary(bins)
        if hit:
            return pm_name, hit
    return "npm", None


def node_install_command(pm_name: str, pm_bin: str) -> str:
    if pm_name == "pnpm":
        return f'"{pm_bin}" install --no-frozen-lockfile'
    if pm_name == "yarn":
        return f'"{pm_bin}" install'
    if pm_name == "bun":
        return f'"{pm_bin}" install'
    return f'"{pm_bin}" install --include=dev --no-audit --no-fund'


def node_run_command(pm_name: str, pm_bin: str, script: str) -> str:
    if pm_name == "yarn":
        return f'"{pm_bin}" {script}'
    return f'"{pm_bin}" run {script}'


def find_fastapi_target(work_dir: str) -> Optional[str]:
    """Locate ASGI module:var target for a FastAPI/Starlette project (e.g. 'app.main:app')."""
    candidates = [
        ("main.py", "main"),
        (os.path.join("app", "main.py"), "app.main"),
        (os.path.join("src", "main.py"), "src.main"),
        (os.path.join("api", "main.py"), "api.main"),
        (os.path.join("backend", "main.py"), "backend.main"),
        ("app.py", "app"),
        ("server.py", "server"),
        ("api.py", "api"),
        (os.path.join("app", "app.py"), "app.app"),
        (os.path.join("src", "app.py"), "src.app"),
    ]
    pattern = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]+)?=\s*(?:FastAPI|Starlette)\s*\(", re.MULTILINE)
    for rel_path, mod_name in candidates:
        full = os.path.join(work_dir, rel_path)
        if not os.path.isfile(full):
            continue
        txt = _read_text_safe(full, limit=65536)
        m = pattern.search(txt)
        if m:
            return f"{mod_name}:{m.group(1)}"
        if "fastapi" in txt.lower() and re.search(r"\bapp\s*=", txt):
            return f"{mod_name}:app"
    return None


def find_django_wsgi_module(work_dir: str) -> Optional[str]:
    """Locate Django WSGI module (e.g. 'myproject.wsgi') from manage.py or wsgi.py."""
    manage_txt = _read_text_safe(os.path.join(work_dir, "manage.py"))
    m = re.search(r"DJANGO_SETTINGS_MODULE['\"]\s*,\s*['\"]([A-Za-z0-9_.]+)\.settings['\"]", manage_txt)
    if m:
        pkg = m.group(1)
        wsgi_path = os.path.join(work_dir, *pkg.split("."), "wsgi.py")
        if os.path.isfile(wsgi_path):
            return f"{pkg}.wsgi"
    for entry in sorted(os.listdir(work_dir)) if os.path.isdir(work_dir) else []:
        if entry.startswith(".") or entry in ("venv", ".venv", "node_modules", "__pycache__"):
            continue
        cand = os.path.join(work_dir, entry, "wsgi.py")
        if os.path.isfile(cand):
            return f"{entry}.wsgi"
    return None


def find_flask_target(work_dir: str) -> Optional[str]:
    candidates = [
        ("app.py", "app"),
        ("wsgi.py", "wsgi"),
        ("main.py", "main"),
        ("run.py", "run"),
        (os.path.join("app", "__init__.py"), "app"),
    ]
    pattern = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*Flask\s*\(", re.MULTILINE)
    for rel_path, mod_name in candidates:
        full = os.path.join(work_dir, rel_path)
        if not os.path.isfile(full):
            continue
        txt = _read_text_safe(full, limit=65536)
        m = pattern.search(txt)
        if m:
            return f"{mod_name}:{m.group(1)}"
    return None


def find_dotnet_project(work_dir: str) -> Optional[Dict[str, Any]]:
    """Locate .csproj / pre-published .runtimeconfig.json for C# ASP.NET Core, Blazor, or Console apps."""
    skip = {".git", "bin", "obj", "node_modules", "out", ".crosspanel_dotnet_out", "publish", ".venv", "venv"}
    web_hit: Optional[Tuple[str, bool]] = None
    exe_hit: Optional[str] = None
    any_hit: Optional[str] = None

    for root, dirs, files in os.walk(work_dir):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
        for fname in sorted(files):
            if fname.endswith(".csproj"):
                full = os.path.join(root, fname)
                txt = _read_text_safe(full, limit=8192)
                if "Microsoft.NET.Sdk.BlazorWebAssembly" in txt:
                    web_hit = (full, True)
                    break
                if "Microsoft.NET.Sdk.Web" in txt:
                    web_hit = (full, False)
                    break
                if "<OutputType>Exe</OutputType>" in txt and exe_hit is None:
                    exe_hit = full
                if any_hit is None:
                    any_hit = full
        if web_hit is not None:
            break

    if web_hit:
        csproj_path, is_blazor_wasm = web_hit
        return {
            "csproj": csproj_path,
            "is_blazor_wasm": is_blazor_wasm,
            "display_name": "Blazor WebAssembly (C#)" if is_blazor_wasm else "ASP.NET Core (C#)",
        }
    chosen = exe_hit or any_hit
    if chosen:
        return {
            "csproj": chosen,
            "is_blazor_wasm": False,
            "display_name": "C# (.NET)",
        }

    # Check pre-published .NET bundle (ZIP containing *.runtimeconfig.json + *.dll)
    for cand_dir in (work_dir, os.path.join(work_dir, "out"), os.path.join(work_dir, "publish"), os.path.join(work_dir, ".crosspanel_dotnet_out")):
        if os.path.isdir(cand_dir):
            for fname in sorted(os.listdir(cand_dir)):
                if fname.endswith(".runtimeconfig.json"):
                    stem = fname[:-len(".runtimeconfig.json")]
                    if os.path.isfile(os.path.join(cand_dir, f"{stem}.dll")):
                        return {
                            "csproj": "",
                            "is_blazor_wasm": False,
                            "display_name": "ASP.NET Core (C#)",
                        }
    return None


def _has_python_dep(work_dir: str, dep_name: str) -> bool:
    needle = dep_name.lower()
    for fname in ("requirements.txt", "pyproject.toml", "Pipfile", "setup.py"):
        txt = _read_text_safe(os.path.join(work_dir, fname)).lower()
        if txt and re.search(rf"(?<![a-z0-9_-]){re.escape(needle)}(?![a-z0-9_-])", txt):
            return True
    return False


def _is_next_static_export(work_dir: str) -> bool:
    for cfg in ("next.config.js", "next.config.mjs", "next.config.ts", "next.config.cjs"):
        txt = _read_text_safe(os.path.join(work_dir, cfg))
        if re.search(r"output\s*:\s*['\"]export['\"]", txt):
            return True
    return False


def detect_project_framework(work_dir: str) -> Dict[str, Any]:
    """Inspect a project directory and auto-detect framework, runtime, package manager, and defaults."""
    if not os.path.isdir(work_dir):
        return {
            "framework": "static",
            "display_name": "Static site",
            "runtime": "Static site",
            "package_manager": "",
            "output_directory": "./",
            "is_static_spa": True,
            "entry_target": "",
            "scripts": {},
        }

    # 1. Flutter Web (source or prebuilt)
    pubspec = _read_text_safe(os.path.join(work_dir, "pubspec.yaml"))
    if pubspec and ("sdk: flutter" in pubspec or "\nflutter:" in pubspec or pubspec.lstrip().startswith("flutter:")):
        return {
            "framework": "flutter",
            "display_name": "Flutter Web",
            "runtime": "Flutter Web",
            "package_manager": "flutter",
            "output_directory": "build/web",
            "is_static_spa": True,
            "entry_target": "",
            "scripts": {},
        }
    for cand in (os.path.join(work_dir, "build", "web"), work_dir):
        if os.path.isfile(os.path.join(cand, "index.html")) and any(
            os.path.isfile(os.path.join(cand, m))
            for m in ("flutter_bootstrap.js", "flutter.js", "main.dart.js")
        ):
            return {
                "framework": "flutter",
                "display_name": "Flutter Web",
                "runtime": "Flutter Web",
                "package_manager": "flutter",
                "output_directory": "build/web" if cand != work_dir else "./",
                "is_static_spa": True,
                "entry_target": "",
                "scripts": {},
            }

    # 2. Laravel (artisan + composer.json / public/index.php)
    composer_txt = _read_text_safe(os.path.join(work_dir, "composer.json"))
    has_artisan = os.path.isfile(os.path.join(work_dir, "artisan"))
    if has_artisan and ("laravel/framework" in composer_txt.lower() or os.path.isfile(os.path.join(work_dir, "public", "index.php"))):
        return {
            "framework": "laravel",
            "display_name": "Laravel",
            "runtime": "PHP",
            "package_manager": "composer",
            "output_directory": "public",
            "is_static_spa": False,
            "entry_target": "artisan",
            "scripts": _read_package_json(work_dir).get("scripts") or {},
        }

    # 3. Django (manage.py)
    if os.path.isfile(os.path.join(work_dir, "manage.py")):
        wsgi_mod = find_django_wsgi_module(work_dir) or ""
        return {
            "framework": "django",
            "display_name": "Django",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": wsgi_mod,
            "scripts": {},
        }

    # 3b. C# / ASP.NET Core / Blazor (.csproj / pre-published .runtimeconfig.json)
    dotnet_info = find_dotnet_project(work_dir)
    if dotnet_info:
        is_blazor_wasm = bool(dotnet_info.get("is_blazor_wasm"))
        return {
            "framework": "dotnet",
            "display_name": str(dotnet_info.get("display_name") or "ASP.NET Core (C#)"),
            "runtime": "C# (.NET)",
            "package_manager": "dotnet",
            "output_directory": ".crosspanel_dotnet_out/wwwroot" if is_blazor_wasm else ".crosspanel_dotnet_out",
            "is_static_spa": is_blazor_wasm,
            "entry_target": str(dotnet_info.get("csproj") or ""),
            "scripts": {},
        }

    # 4. Node.js ecosystem (Next.js, Nuxt, React/Vite/CRA, Vue, SvelteKit, Astro, Express/NestJS)
    pkg = _read_package_json(work_dir)
    if pkg:
        deps = _all_node_deps(pkg)
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
        pm_name, _ = detect_node_package_manager(work_dir)

        # Next.js
        if "next" in deps or any(
            os.path.isfile(os.path.join(work_dir, c))
            for c in ("next.config.js", "next.config.mjs", "next.config.ts", "next.config.cjs")
        ):
            is_export = _is_next_static_export(work_dir)
            return {
                "framework": "nextjs",
                "display_name": "Next.js",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "out" if is_export else ".next",
                "is_static_spa": is_export,
                "entry_target": "out" if is_export else "next",
                "scripts": scripts,
            }

        # Nuxt (Nuxt 3/4/2)
        if "nuxt" in deps or "nuxt3" in deps or any(
            os.path.isfile(os.path.join(work_dir, c))
            for c in ("nuxt.config.ts", "nuxt.config.js", "nuxt.config.mjs")
        ):
            return {
                "framework": "nuxt",
                "display_name": "Nuxt",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": ".output/public",
                "is_static_spa": False,
                "entry_target": ".output/server/index.mjs",
                "scripts": scripts,
            }

        # Astro
        if "astro" in deps:
            return {
                "framework": "astro",
                "display_name": "Astro",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "dist",
                "is_static_spa": True,
                "entry_target": "dist/server/entry.mjs",
                "scripts": scripts,
            }

        # SvelteKit / Svelte
        if "@sveltejs/kit" in deps or "svelte" in deps:
            return {
                "framework": "svelte",
                "display_name": "SvelteKit" if "@sveltejs/kit" in deps else "Svelte",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "build" if "@sveltejs/kit" in deps else "dist",
                "is_static_spa": "@sveltejs/adapter-node" not in deps,
                "entry_target": "build/index.js",
                "scripts": scripts,
            }

        # React (Vite / CRA / Remix / TanStack)
        if "react" in deps or "react-dom" in deps or "react-scripts" in deps:
            is_cra = "react-scripts" in deps
            has_ssr_server = (
                "express" in deps
                or "fastify" in deps
                or "@tanstack/react-start" in deps
                or "@remix-run/node" in deps
            )
            return {
                "framework": "react",
                "display_name": "React",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "build" if is_cra else "dist",
                "is_static_spa": not has_ssr_server,
                "entry_target": "",
                "scripts": scripts,
            }

        # Vue (Vite / Vue CLI)
        if "vue" in deps or "@vitejs/plugin-vue" in deps:
            return {
                "framework": "vue",
                "display_name": "Vue.js",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "dist",
                "is_static_spa": True,
                "entry_target": "",
                "scripts": scripts,
            }

        # Vite static SPA
        if "vite" in deps and "express" not in deps and "fastify" not in deps and "@nestjs/core" not in deps:
            return {
                "framework": "react",
                "display_name": "Vite SPA",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "dist",
                "is_static_spa": True,
                "entry_target": "",
                "scripts": scripts,
            }

        # Generic Node.js / Express / NestJS / Fastify
        display = "NestJS" if "@nestjs/core" in deps else ("Express" if "express" in deps else "Node.js")
        return {
            "framework": "node",
            "display_name": display,
            "runtime": "Node.js",
            "package_manager": pm_name,
            "output_directory": "dist",
            "is_static_spa": False,
            "entry_target": str(pkg.get("main") or ""),
            "scripts": scripts,
        }

    # 5. FastAPI
    fastapi_target = find_fastapi_target(work_dir)
    if fastapi_target or _has_python_dep(work_dir, "fastapi"):
        return {
            "framework": "fastapi",
            "display_name": "FastAPI",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": fastapi_target or "main:app",
            "scripts": {},
        }

    # 6. Flask
    flask_target = find_flask_target(work_dir)
    if flask_target or _has_python_dep(work_dir, "flask"):
        return {
            "framework": "flask",
            "display_name": "Flask",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": flask_target or "app:app",
            "scripts": {},
        }

    # 7. Generic Python
    if any(os.path.isfile(os.path.join(work_dir, f)) for f in ("requirements.txt", "pyproject.toml", "main.py", "app.py")):
        return {
            "framework": "python",
            "display_name": "Python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "main.py" if os.path.isfile(os.path.join(work_dir, "main.py")) else "app.py",
            "scripts": {},
        }

    # 8. Generic PHP
    if composer_txt or os.path.isfile(os.path.join(work_dir, "index.php")) or os.path.isfile(os.path.join(work_dir, "public", "index.php")):
        return {
            "framework": "php",
            "display_name": "PHP",
            "runtime": "PHP",
            "package_manager": "composer" if composer_txt else "",
            "output_directory": "public" if os.path.isfile(os.path.join(work_dir, "public", "index.php")) else "./",
            "is_static_spa": False,
            "entry_target": "",
            "scripts": {},
        }

    # 9. Go
    if os.path.isfile(os.path.join(work_dir, "go.mod")):
        return {
            "framework": "go",
            "display_name": "Go",
            "runtime": "Go",
            "package_manager": "go",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "./app",
            "scripts": {},
        }

    # 10. Static site
    return {
        "framework": "static",
        "display_name": "Static site",
        "runtime": "Static site",
        "package_manager": "",
        "output_directory": "./",
        "is_static_spa": True,
        "entry_target": "",
        "scripts": {},
    }


def get_venv_bins(work_dir: str) -> Tuple[str, str, str, str]:
    """Return (venv_dir, python_bin, pip_bin, gunicorn_bin) cross-OS."""
    venv_dir = os.path.join(work_dir, ".venv")
    bin_dir = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin")
    py_bin = os.path.join(bin_dir, "python.exe" if os.name == "nt" else "python")
    pip_bin = os.path.join(bin_dir, "pip.exe" if os.name == "nt" else "pip")
    gunicorn_bin = os.path.join(bin_dir, "gunicorn.exe" if os.name == "nt" else "gunicorn")
    return venv_dir, py_bin, pip_bin, gunicorn_bin


def find_host_python() -> str:
    hit = PackageManagerService.find_binary(["python3", "python", "python.exe"])
    if hit:
        return hit
    return sys.executable


def detect_launch_path(work_dir: str, framework: str = "") -> str:
    """Detect the best landing URL path (e.g. '/swagger' from launchSettings.json or '/docs' for FastAPI)."""
    if not os.path.isdir(work_dir):
        return ""
    if framework == "dotnet" or os.path.isfile(os.path.join(work_dir, "Properties", "launchSettings.json")):
        ls_path = os.path.join(work_dir, "Properties", "launchSettings.json")
        if os.path.isfile(ls_path):
            try:
                raw_ls = _read_text_safe(ls_path, limit=32768).lstrip("\ufeff")
                data = json.loads(raw_ls)
                profiles = data.get("profiles") if isinstance(data, dict) else None
                if isinstance(profiles, dict):
                    # Prefer http profile first
                    ordered = [profiles[k] for k in ("http", "https") if k in profiles] + [
                        v for k, v in profiles.items() if k not in ("http", "https")
                    ]
                    for prof in ordered:
                        if isinstance(prof, dict):
                            lu = str(prof.get("launchUrl") or "").strip()
                            if lu and not lu.startswith("http"):
                                return "/" + lu.lstrip("/")
            except Exception:
                pass
    if framework == "fastapi":
        for rel in ("main.py", os.path.join("app", "main.py"), os.path.join("src", "main.py"), "app.py"):
            fp = os.path.join(work_dir, rel)
            if os.path.isfile(fp):
                txt = _read_text_safe(fp, limit=32768)
                if re.search(r'\.get\(\s*["\']\/["\']', txt):
                    return ""
                return "/docs"
    return ""


def merge_laravel_env(work_dir: str, env_map: Dict[str, str], port: int) -> None:
    """Create or merge .env for Laravel without clobbering APP_KEY or .env.example defaults."""
    env_path = os.path.join(work_dir, ".env")
    example_path = os.path.join(work_dir, ".env.example")

    if not os.path.isfile(env_path) and os.path.isfile(example_path):
        shutil.copyfile(example_path, env_path)

    existing_lines: List[str] = []
    existing_keys: Dict[str, int] = {}
    if os.path.isfile(env_path):
        with open(env_path, "r", encoding="utf-8", errors="replace") as fp:
            existing_lines = fp.read().splitlines()
        for idx, line in enumerate(existing_lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k = stripped.split("=", 1)[0].strip()
            existing_keys[k] = idx

    # Ensure sensible defaults if absent
    defaults = {
        "APP_ENV": "production",
        "APP_URL": f"http://localhost:{port}",
    }
    updates: Dict[str, str] = {}
    for k, v in defaults.items():
        if k not in existing_keys and k not in env_map:
            updates[k] = v
    for k, v in env_map.items():
        if k == "PORT":
            continue
        updates[k] = v

    for k, v in updates.items():
        rendered = f'{k}="{v}"' if (" " in str(v) or "#" in str(v)) else f"{k}={v}"
        if k in existing_keys:
            existing_lines[existing_keys[k]] = rendered
        else:
            existing_lines.append(rendered)

    with open(env_path, "w", encoding="utf-8") as fp:
        fp.write("\n".join(existing_lines) + "\n")


def generate_framework_dockerfile(
    fw_info: Dict[str, Any],
    work_dir: str,
    port: int,
) -> Optional[Tuple[str, str]]:
    """Return (dockerfile_content, log_summary) for auto-generated Docker builds when none exists."""
    fw = fw_info.get("framework") or ""
    if fw == "nextjs":
        return (
            "FROM node:20-alpine AS build\n"
            "WORKDIR /app\n"
            "COPY package*.json ./\n"
            "RUN npm install --legacy-peer-deps || npm install\n"
            "COPY . .\n"
            "ENV NEXT_TELEMETRY_DISABLED=1\n"
            "RUN npm run build\n"
            "FROM node:20-alpine\n"
            "WORKDIR /app\n"
            "COPY --from=build /app ./\n"
            f"ENV PORT={port} HOSTNAME=0.0.0.0 NODE_ENV=production\n"
            f"EXPOSE {port}\n"
            f'CMD ["npx", "next", "start", "-H", "0.0.0.0", "-p", "{port}"]\n',
            "Generated Next.js multi-stage Dockerfile",
        )
    if fw == "nuxt":
        return (
            "FROM node:20-alpine AS build\n"
            "WORKDIR /app\n"
            "COPY package*.json ./\n"
            "RUN npm install --legacy-peer-deps || npm install\n"
            "COPY . .\n"
            "ENV NUXT_TELEMETRY_DISABLED=1\n"
            "RUN npm run build\n"
            "FROM node:20-alpine\n"
            "WORKDIR /app\n"
            "COPY --from=build /app/.output ./.output\n"
            f"ENV HOST=0.0.0.0 NITRO_HOST=0.0.0.0 PORT={port} NITRO_PORT={port} NODE_ENV=production\n"
            f"EXPOSE {port}\n"
            'CMD ["node", ".output/server/index.mjs"]\n',
            "Generated Nuxt Nitro multi-stage Dockerfile",
        )
    if fw in ("react", "vue", "svelte", "astro") and fw_info.get("is_static_spa"):
        out_dir = fw_info.get("output_directory") or "dist"
        nginx_spa_conf = (
            f"server {{\n"
            f"    listen {port};\n"
            f"    server_name _;\n"
            f"    root /usr/share/nginx/html;\n"
            f"    index index.html;\n"
            f"    location / {{\n"
            f"        try_files $uri $uri/ /index.html;\n"
            f"    }}\n"
            f"}}\n"
        )
        with open(os.path.join(work_dir, ".crosspanel_nginx.conf"), "w", encoding="utf-8") as nf:
            nf.write(nginx_spa_conf)
        return (
            "FROM node:20-alpine AS build\n"
            "WORKDIR /app\n"
            "COPY package*.json ./\n"
            "RUN npm install --legacy-peer-deps || npm install\n"
            "COPY . .\n"
            "RUN npm run build\n"
            "FROM nginx:alpine\n"
            "COPY .crosspanel_nginx.conf /etc/nginx/conf.d/default.conf\n"
            f"COPY --from=build /app/{out_dir} /usr/share/nginx/html\n"
            f"EXPOSE {port}\n",
            f"Generated {fw_info.get('display_name', 'SPA')} multi-stage Dockerfile with Nginx SPA fallback",
        )
    if fw == "fastapi":
        target = fw_info.get("entry_target") or "main:app"
        return (
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            "RUN if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; fi && pip install --no-cache-dir uvicorn\n"
            f"EXPOSE {port}\n"
            f'CMD ["uvicorn", "{target}", "--host", "0.0.0.0", "--port", "{port}"]\n',
            f"Generated FastAPI Dockerfile ({target})",
        )
    if fw == "django":
        wsgi = fw_info.get("entry_target") or ""
        cmd_line = (
            f'CMD ["gunicorn", "{wsgi}:application", "--bind", "0.0.0.0:{port}"]\n'
            if wsgi
            else f'CMD ["python", "manage.py", "runserver", "0.0.0.0:{port}", "--noreload"]\n'
        )
        return (
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            "RUN if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; fi && pip install --no-cache-dir gunicorn\n"
            "RUN python manage.py collectstatic --noinput || true\n"
            f"EXPOSE {port}\n"
            f"{cmd_line}",
            "Generated Django Dockerfile",
        )
    if fw == "laravel":
        return (
            "FROM php:8.3-cli\n"
            "WORKDIR /app\n"
            "COPY --from=composer:2 /usr/bin/composer /usr/bin/composer\n"
            "COPY . .\n"
            "RUN composer install --no-interaction --prefer-dist --optimize-autoloader\n"
            "RUN [ -f .env ] || ([ -f .env.example ] && cp .env.example .env) || true\n"
            "RUN php artisan key:generate --force || true\n"
            f"EXPOSE {port}\n"
            f'CMD ["php", "artisan", "serve", "--host=0.0.0.0", "--port={port}"]\n',
            "Generated Laravel Dockerfile",
        )
    return None
