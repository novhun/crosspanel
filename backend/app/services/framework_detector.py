import json
import os
import re
import shutil
import sys
import zipfile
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
        txt_low = _read_text_safe(csproj_path, limit=16384).lower()
        if is_blazor_wasm:
            disp = "Blazor WebAssembly (C#)"
            icon = "blazor"
        elif "fastendpoints" in txt_low:
            disp = "FastEndpoints (C#)"
            icon = "dotnet"
        elif "servicestack" in txt_low:
            disp = "ServiceStack (C#)"
            icon = "dotnet"
        elif "carter" in txt_low:
            disp = "Carter (C#)"
            icon = "dotnet"
        elif "nancy" in txt_low:
            disp = "Nancy (C#)"
            icon = "dotnet"
        elif "blazor" in txt_low or os.path.isdir(os.path.join(os.path.dirname(csproj_path), "Components")):
            disp = "Blazor Server (C#)"
            icon = "blazor"
        elif os.path.isdir(os.path.join(os.path.dirname(csproj_path), "Pages")):
            disp = "ASP.NET Core Razor Pages"
            icon = "dotnet"
        elif os.path.isdir(os.path.join(os.path.dirname(csproj_path), "Views")):
            disp = "ASP.NET Core MVC"
            icon = "dotnet"
        else:
            disp = "ASP.NET Core (C#)"
            icon = "dotnet"
        return {
            "csproj": csproj_path,
            "is_blazor_wasm": is_blazor_wasm,
            "display_name": disp,
            "icon": icon,
        }
    chosen = exe_hit or any_hit
    if chosen:
        return {
            "csproj": chosen,
            "is_blazor_wasm": False,
            "display_name": "C# (.NET)",
            "icon": "dotnet",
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


def _inspect_jar_manifest(jar_path: str) -> Dict[str, str]:
    """Read key headers from META-INF/MANIFEST.MF inside a .jar/.war archive."""
    headers: Dict[str, str] = {}
    try:
        with zipfile.ZipFile(jar_path, "r") as zf:
            if "META-INF/MANIFEST.MF" not in zf.namelist():
                return headers
            raw = zf.read("META-INF/MANIFEST.MF").decode("utf-8", errors="ignore")
        # Unfold RFC-style continuation lines (leading space)
        unfolded: List[str] = []
        for ln in raw.splitlines():
            if ln.startswith(" ") and unfolded:
                unfolded[-1] += ln[1:]
            else:
                unfolded.append(ln)
        for ln in unfolded:
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers[k.strip()] = v.strip()
    except Exception:
        pass
    return headers


def find_java_runnable_artifact(
    work_dir: str,
    output_dir: str = "./",
    java_framework: str = "",
) -> Optional[str]:
    """Locate the best runnable JAR or executable WAR for Spring Boot, Quarkus, Micronaut, or generic Java/Kotlin apps."""
    if not os.path.isdir(work_dir):
        return None

    # 1. Quarkus fast-jar layout (`target/quarkus-app/quarkus-run.jar` or `build/quarkus-app/quarkus-run.jar`)
    quarkus_cands = [
        os.path.join(work_dir, "target", "quarkus-app", "quarkus-run.jar"),
        os.path.join(work_dir, "build", "quarkus-app", "quarkus-run.jar"),
    ]
    try:
        for entry in sorted(os.listdir(work_dir)):
            sub = os.path.join(work_dir, entry)
            if os.path.isdir(sub) and not entry.startswith("."):
                quarkus_cands.append(os.path.join(sub, "target", "quarkus-app", "quarkus-run.jar"))
                quarkus_cands.append(os.path.join(sub, "build", "quarkus-app", "quarkus-run.jar"))
    except OSError:
        pass
    for qc in quarkus_cands:
        if os.path.isfile(qc):
            return qc

    # 2. Collect candidate directories (root, output_dir, target, build/libs, plus 1-level multi-module submodules)
    cand_dirs: List[str] = []
    out_clean = (output_dir or "").strip()
    if out_clean and out_clean not in ("./", "."):
        cand_dirs.append(os.path.join(work_dir, out_clean))
    cand_dirs.extend([
        os.path.join(work_dir, "target"),
        os.path.join(work_dir, "build", "libs"),
        os.path.join(work_dir, "dist"),
        os.path.join(work_dir, "out"),
        work_dir,
    ])
    skip_dirs = {".git", ".mvn", ".gradle", "node_modules", ".venv", "venv", "src", "classes", "test-classes"}
    try:
        for entry in sorted(os.listdir(work_dir)):
            if entry in skip_dirs or entry.startswith("."):
                continue
            sub = os.path.join(work_dir, entry)
            if os.path.isdir(sub):
                cand_dirs.append(os.path.join(sub, "target"))
                cand_dirs.append(os.path.join(sub, "build", "libs"))
    except OSError:
        pass

    ignored_suffixes = (
        "-plain.jar",
        "-plain.war",
        "-sources.jar",
        "-javadoc.jar",
        "-tests.jar",
        "-test.jar",
        ".jar.original",
        ".war.original",
    )
    ignored_names = {"maven-wrapper.jar", "gradle-wrapper.jar"}

    scored: List[Tuple[int, int, float, str]] = []
    seen_paths: set = set()
    for folder in cand_dirs:
        if not os.path.isdir(folder):
            continue
        try:
            entries = sorted(os.listdir(folder))
        except OSError:
            continue
        for fname in entries:
            low = fname.lower()
            if not (low.endswith(".jar") or low.endswith(".war")):
                continue
            if low in ignored_names or low.startswith("original-") or any(low.endswith(sfx) for sfx in ignored_suffixes):
                continue
            full = os.path.join(folder, fname)
            if not os.path.isfile(full):
                continue
            real_p = os.path.realpath(full)
            if real_p in seen_paths:
                continue
            seen_paths.add(real_p)
            manifest = _inspect_jar_manifest(full)
            has_spring_boot = bool(manifest.get("Spring-Boot-Version") or manifest.get("Start-Class"))
            has_main_class = bool(manifest.get("Main-Class"))
            is_fat_name = any(tag in low for tag in ("-runner.", "-all.", "-fat.", "-shaded.", "-uber.", "-boot."))
            # Skip non-executable plain library JARs if we have manifest info without Main-Class/Start-Class
            if has_spring_boot:
                priority = 400
            elif has_main_class and is_fat_name:
                priority = 300
            elif has_main_class:
                priority = 200
            elif low.endswith(".war"):
                # Non-boot standard WAR can't run via java -jar unless it has Main-Class
                continue
            else:
                priority = 50
            if java_framework == "spring" and has_spring_boot:
                priority += 50
            try:
                st = os.stat(full)
                size_b = int(st.st_size)
                mtime = float(st.st_mtime)
            except OSError:
                size_b = 0
                mtime = 0.0
            scored.append((priority, size_b, mtime, full))

    if not scored:
        return None
    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    return scored[0][3]


def _extract_java_version(build_text: str) -> str:
    for pat in (
        r"<java\.version>\s*(\d+)\s*</java\.version>",
        r"<maven\.compiler\.release>\s*(\d+)\s*</maven\.compiler\.release>",
        r"<maven\.compiler\.source>\s*(?:1\.)?(\d+)\s*</maven\.compiler\.source>",
        r"JavaLanguageVersion\.of\(\s*(\d+)\s*\)",
        r"sourceCompatibility\s*=\s*['\"]?(?:JavaVersion\.VERSION_)?(?:1\.)?(\d+)['\"]?",
        r"jvmToolchain\(\s*(\d+)\s*\)",
    ):
        m = re.search(pat, build_text)
        if m:
            return m.group(1)
    return "21"


def find_java_project(work_dir: str) -> Optional[Dict[str, Any]]:
    """Detect Spring Boot, Quarkus, Micronaut, Ktor, Vert.x, or generic Java/Kotlin Maven/Gradle/JAR projects."""
    if not os.path.isdir(work_dir):
        return None

    pom_path = os.path.join(work_dir, "pom.xml")
    gradle_path = os.path.join(work_dir, "build.gradle")
    gradle_kts_path = os.path.join(work_dir, "build.gradle.kts")
    has_pom = os.path.isfile(pom_path)
    has_gradle = os.path.isfile(gradle_path) or os.path.isfile(gradle_kts_path)
    sbt_path = os.path.join(work_dir, "build.sbt")
    has_sbt = os.path.isfile(sbt_path)

    build_texts: List[str] = []
    if has_pom:
        build_texts.append(_read_text_safe(pom_path, limit=131072))
    if os.path.isfile(gradle_path):
        build_texts.append(_read_text_safe(gradle_path, limit=131072))
    if os.path.isfile(gradle_kts_path):
        build_texts.append(_read_text_safe(gradle_kts_path, limit=131072))
    if has_sbt:
        build_texts.append(_read_text_safe(sbt_path, limit=131072))

    # For multi-module Maven/Gradle repos, also inspect 1-level child build files
    if has_pom or has_gradle:
        skip = {".git", ".mvn", ".gradle", "target", "build", "node_modules", ".venv", "venv", "src"}
        try:
            for entry in sorted(os.listdir(work_dir)):
                if entry in skip or entry.startswith("."):
                    continue
                sub = os.path.join(work_dir, entry)
                if not os.path.isdir(sub):
                    continue
                for bf in ("pom.xml", "build.gradle", "build.gradle.kts"):
                    p = os.path.join(sub, bf)
                    if os.path.isfile(p):
                        build_texts.append(_read_text_safe(p, limit=65536))
        except OSError:
            pass

    combined = "\n".join(build_texts)
    low = combined.lower()

    build_tool = ""
    if has_pom:
        has_mvnw = os.path.isfile(os.path.join(work_dir, "mvnw")) or os.path.isfile(os.path.join(work_dir, "mvnw.cmd"))
        build_tool = "mvnw" if has_mvnw else "mvn"
    elif has_gradle:
        has_gradlew = os.path.isfile(os.path.join(work_dir, "gradlew")) or os.path.isfile(os.path.join(work_dir, "gradlew.bat"))
        build_tool = "gradlew" if has_gradlew else "gradle"
    elif has_sbt:
        build_tool = "sbt"

    if build_tool:
        java_ver = _extract_java_version(combined)
        is_war = bool(
            re.search(r"<packaging>\s*war\s*</packaging>", low)
            or re.search(r"\b(?:bootwar|id\s*\(?\s*['\"]war['\"]|apply\s+plugin\s*:\s*['\"]war['\"])", low)
        )
        is_kotlin = bool(
            "org.jetbrains.kotlin" in low
            or 'kotlin("jvm")' in low
            or "kotlin('jvm')" in low
            or "kotlin-stdlib" in low
            or "io.ktor" in low
            or "org.http4k" in low
            or "com.varabyte.kobweb" in low
            or os.path.isdir(os.path.join(work_dir, "src", "main", "kotlin"))
        )
        if "org.springframework.boot" in low or "spring-boot-starter" in low or "spring-boot-maven-plugin" in low:
            jfw = "spring"
            if "com.vaadin" in low:
                base_label = "Spring Boot + Vaadin"
                jicon = "spring"
            elif "jhipster" in low:
                base_label = "JHipster"
                jicon = "spring"
            else:
                base_label = "Spring Boot (Kotlin)" if is_kotlin else "Spring Boot"
                jicon = "spring"
        elif "io.quarkus" in low or "quarkus-maven-plugin" in low:
            jfw = "quarkus"
            base_label = "Quarkus"
            jicon = "quarkus"
        elif "io.micronaut" in low or "micronaut-maven-plugin" in low:
            jfw = "micronaut"
            base_label = "Micronaut (Kotlin)" if is_kotlin else "Micronaut"
            jicon = "micronaut"
        elif "io.ktor" in low:
            jfw = "java"
            base_label = "Ktor"
            jicon = "ktor"
        elif "org.http4k" in low:
            jfw = "java"
            base_label = "Http4k"
            jicon = "kotlin"
        elif "com.varabyte.kobweb" in low:
            jfw = "java"
            base_label = "Kobweb"
            jicon = "kotlin"
        elif "io.helidon" in low:
            jfw = "java"
            base_label = "Helidon"
            jicon = "java"
        elif "com.vaadin" in low:
            jfw = "java"
            base_label = "Vaadin"
            jicon = "vaadin"
        elif "org.primefaces" in low:
            jfw = "java"
            base_label = "PrimeFaces"
            jicon = "java"
        elif "org.grails" in low:
            jfw = "java"
            base_label = "Grails"
            jicon = "grails"
        elif "org.playframework" in low or "com.typesafe.play" in low or "playjava" in low or "playscala" in low:
            jfw = "java"
            base_label = "Play Framework"
            jicon = "play"
        elif "jakarta.platform" in low or "jakarta.enterprise" in low or "jakarta.ws.rs" in low:
            jfw = "java"
            base_label = "Jakarta EE"
            jicon = "java"
        elif "io.vertx" in low:
            jfw = "java"
            base_label = "Vert.x"
            jicon = "vertx"
        elif "io.javalin" in low:
            jfw = "java"
            base_label = "Javalin"
            jicon = "java"
        elif "io.dropwizard" in low:
            jfw = "java"
            base_label = "Dropwizard"
            jicon = "java"
        else:
            jfw = "java"
            base_label = "Kotlin" if is_kotlin else "Java"
            jicon = "kotlin" if is_kotlin else "java"

        tool_label = "Maven" if build_tool in ("mvnw", "mvn") else ("sbt" if build_tool == "sbt" else "Gradle")
        out_dir = "target" if tool_label in ("Maven", "sbt") else "build/libs"
        return {
            "framework": jfw,
            "display_name": f"{base_label} ({tool_label})",
            "icon": jicon,
            "runtime": "Kotlin" if is_kotlin else "Java",
            "build_tool": build_tool,
            "package_manager": tool_label.lower(),
            "packaging": "war" if is_war else "jar",
            "java_version": java_ver,
            "output_directory": out_dir,
            "entry_target": "",
        }

    # Pre-built JAR / executable WAR upload (no pom.xml / build.gradle)
    prebuilt = find_java_runnable_artifact(work_dir)
    if prebuilt:
        manifest = _inspect_jar_manifest(prebuilt)
        is_spring = bool(manifest.get("Spring-Boot-Version") or manifest.get("Start-Class"))
        return {
            "framework": "spring" if is_spring else "java",
            "display_name": "Spring Boot (JAR)" if is_spring else "Java (JAR)",
            "build_tool": "jar",
            "package_manager": "jar",
            "packaging": "war" if prebuilt.lower().endswith(".war") else "jar",
            "java_version": "21",
            "output_directory": "./",
            "entry_target": os.path.relpath(prebuilt, work_dir).replace("\\", "/"),
        }

    return None


def find_rust_binary(work_dir: str) -> Optional[str]:
    """Locate the compiled Rust executable inside target/release."""
    rel_dir = os.path.join(work_dir, "target", "release")
    if not os.path.isdir(rel_dir):
        return None
    cargo_txt = _read_text_safe(os.path.join(work_dir, "Cargo.toml"), limit=65536)
    pkg_names: List[str] = []
    for m in re.finditer(r'^\s*name\s*=\s*"([^"]+)"', cargo_txt, re.MULTILINE):
        pkg_names.append(m.group(1).strip())
    ext = ".exe" if os.name == "nt" else ""
    for pname in pkg_names:
        cand = os.path.join(rel_dir, f"{pname}{ext}")
        if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
            return cand
    skip_ext = (".d", ".rlib", ".rmeta", ".so", ".dylib", ".dll", ".a", ".lib", ".pdb", ".wasm")
    for entry in sorted(os.listdir(rel_dir)):
        if entry.startswith(".") or entry.endswith(skip_ext):
            continue
        cand = os.path.join(rel_dir, entry)
        if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
            return cand
    return None


def find_swift_binary(work_dir: str) -> Optional[str]:
    """Locate compiled Swift executable inside .build/release."""
    rel_dir = os.path.join(work_dir, ".build", "release")
    if not os.path.isdir(rel_dir):
        return None
    pkg_txt = _read_text_safe(os.path.join(work_dir, "Package.swift"), limit=65536)
    names = re.findall(r'\.executableTarget\(\s*name\s*:\s*"([^"]+)"', pkg_txt)
    ext = ".exe" if os.name == "nt" else ""
    for nm in names + ["App", "Run", "Server"]:
        cand = os.path.join(rel_dir, f"{nm}{ext}")
        if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
            return cand
    skip_ext = (".d", ".swiftmodule", ".swiftdoc", ".swiftsourceinfo", ".o", ".a", ".dylib", ".so", ".product")
    for entry in sorted(os.listdir(rel_dir)):
        if entry.startswith(".") or entry.endswith(skip_ext) or "Tests" in entry:
            continue
        cand = os.path.join(rel_dir, entry)
        if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
            return cand
    return None


def find_cpp_binary(work_dir: str) -> Optional[str]:
    """Locate compiled C++ executable inside build/ (CMake/Make)."""
    cmake_txt = _read_text_safe(os.path.join(work_dir, "CMakeLists.txt"), limit=65536)
    targets = re.findall(r"add_executable\(\s*([A-Za-z0-9_.-]+)", cmake_txt)
    ext = ".exe" if os.name == "nt" else ""
    cand_dirs = [
        os.path.join(work_dir, "build"),
        os.path.join(work_dir, "build", "Release"),
        os.path.join(work_dir, "build", "bin"),
        work_dir,
    ]
    for d in cand_dirs:
        if not os.path.isdir(d):
            continue
        for t in targets:
            if "test" in t.lower():
                continue
            cand = os.path.join(d, f"{t}{ext}")
            if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
                return cand
    skip_ext = (".cmake", ".txt", ".make", ".ninja", ".json", ".o", ".a", ".so", ".dylib", ".h", ".hpp", ".cpp", ".c", ".md", ".sh", ".log")
    for d in cand_dirs[:3]:
        if not os.path.isdir(d):
            continue
        for entry in sorted(os.listdir(d)):
            low = entry.lower()
            if entry.startswith(".") or "test" in low or any(low.endswith(s) for s in skip_ext):
                continue
            cand = os.path.join(d, entry)
            if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
                return cand
    return None


def find_go_entry_package(work_dir: str) -> str:
    """Return Go build target package path ('.' if root has main.go, else './cmd/<app>')."""
    if os.path.isfile(os.path.join(work_dir, "main.go")):
        return "."
    cmd_dir = os.path.join(work_dir, "cmd")
    if os.path.isdir(cmd_dir):
        for entry in sorted(os.listdir(cmd_dir)):
            sub = os.path.join(cmd_dir, entry)
            if os.path.isdir(sub) and os.path.isfile(os.path.join(sub, "main.go")):
                return f"./cmd/{entry}"
    return "."


def _find_python_entry_file(work_dir: str, preferred: Tuple[str, ...] = ("app.py", "main.py", "server.py", "run.py", "streamlit_app.py")) -> str:
    for fname in preferred:
        if os.path.isfile(os.path.join(work_dir, fname)):
            return fname
    for sub in ("app", "src"):
        for fname in preferred:
            rel = os.path.join(sub, fname)
            if os.path.isfile(os.path.join(work_dir, rel)):
                return rel.replace("\\", "/")
    return "app.py"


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


def _read_angular_json_output_base(work_dir: str) -> Tuple[str, str]:
    """Return (base_output_rel, browser_sub_rel) from angular.json if present."""
    ang_path = os.path.join(work_dir, "angular.json")
    raw = _read_text_safe(ang_path, limit=131072)
    if not raw:
        return "", ""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return "", ""
        projects = data.get("projects")
        if not isinstance(projects, dict) or not projects:
            return "", ""
        default_proj = str(data.get("defaultProject") or "").strip()
        proj_cfg = projects.get(default_proj) if default_proj in projects else next(iter(projects.values()))
        if not isinstance(proj_cfg, dict):
            return "", ""
        architect = proj_cfg.get("architect") or proj_cfg.get("targets") or {}
        build_cfg = architect.get("build") if isinstance(architect, dict) else {}
        opts = build_cfg.get("options") if isinstance(build_cfg, dict) else {}
        out_path = opts.get("outputPath") if isinstance(opts, dict) else None
        if isinstance(out_path, str) and out_path.strip():
            return out_path.strip().replace("\\", "/").strip("/"), "browser"
        if isinstance(out_path, dict):
            base = str(out_path.get("base") or "").strip().replace("\\", "/").strip("/")
            browser = str(out_path.get("browser") or "browser").strip().replace("\\", "/").strip("/")
            return base, browser
    except Exception:
        pass
    return "", ""


def find_angular_output_dir(work_dir: str, output_dir: str = "./") -> Tuple[str, str]:
    """Return (browser_dir, ssr_entry_file) for Angular 12-19+ (CSR/SSR) and AngularJS 1.x apps."""
    if not os.path.isdir(work_dir):
        return "", ""

    base_rel, browser_sub = _read_angular_json_output_base(work_dir)
    ssr_candidates: List[str] = []
    browser_candidates: List[str] = []

    if base_rel:
        base_abs = os.path.join(work_dir, *base_rel.split("/"))
        ssr_candidates.extend([
            os.path.join(base_abs, "server", "server.mjs"),
            os.path.join(base_abs, "server", "main.js"),
        ])
        if browser_sub:
            browser_candidates.append(os.path.join(base_abs, *browser_sub.split("/")))
        browser_candidates.extend([
            os.path.join(base_abs, "browser"),
            base_abs,
        ])

    out_clean = (output_dir or "").strip()
    if out_clean and out_clean not in ("./", "."):
        out_abs = os.path.join(work_dir, out_clean)
        ssr_candidates.extend([
            os.path.join(out_abs, "server", "server.mjs"),
            os.path.join(out_abs, "server", "main.js"),
        ])
        browser_candidates.extend([
            os.path.join(out_abs, "browser"),
            out_abs,
        ])

    dist_root = os.path.join(work_dir, "dist")
    if os.path.isdir(dist_root):
        try:
            for entry in sorted(os.listdir(dist_root)):
                sub = os.path.join(dist_root, entry)
                if os.path.isdir(sub):
                    ssr_candidates.append(os.path.join(sub, "server", "server.mjs"))
                    ssr_candidates.append(os.path.join(sub, "server", "main.js"))
                    browser_candidates.append(os.path.join(sub, "browser"))
                    browser_candidates.append(sub)
        except OSError:
            pass
        browser_candidates.append(os.path.join(dist_root, "browser"))
        browser_candidates.append(dist_root)

    browser_candidates.extend([
        os.path.join(work_dir, "build"),
        os.path.join(work_dir, "www"),
        os.path.join(work_dir, "public"),
        os.path.join(work_dir, "app"),
        work_dir,
    ])

    ssr_entry = next((p for p in ssr_candidates if os.path.isfile(p)), "")
    browser_dir = next((d for d in browser_candidates if os.path.isfile(os.path.join(d, "index.html"))), "")
    return browser_dir, ssr_entry


def _is_static_angularjs_project(work_dir: str) -> bool:
    """Detect AngularJS 1.x projects using bower.json or ng-app/angular.js in index.html."""
    bower_txt = _read_text_safe(os.path.join(work_dir, "bower.json"), limit=32768).lower()
    if bower_txt and '"angular"' in bower_txt:
        return True
    for rel in ("index.html", os.path.join("app", "index.html"), os.path.join("public", "index.html"), os.path.join("www", "index.html")):
        html = _read_text_safe(os.path.join(work_dir, rel), limit=32768)
        if not html:
            continue
        low = html.lower()
        if re.search(r"\bng-app\b|\bdata-ng-app\b", low) or re.search(r"angular(?:\.min)?\.js\b", low):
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
            "icon": str(dotnet_info.get("icon") or ("blazor" if is_blazor_wasm else "dotnet")),
            "runtime": "C# (.NET)",
            "package_manager": "dotnet",
            "output_directory": ".crosspanel_dotnet_out/wwwroot" if is_blazor_wasm else ".crosspanel_dotnet_out",
            "is_static_spa": is_blazor_wasm,
            "entry_target": str(dotnet_info.get("csproj") or ""),
            "scripts": {},
        }

    # 3c. Java / Kotlin / Spring Boot / Quarkus / Micronaut / Ktor / Helidon / Vaadin
    java_info = find_java_project(work_dir)
    if java_info:
        return {
            "framework": str(java_info.get("framework") or "java"),
            "display_name": str(java_info.get("display_name") or "Java"),
            "icon": str(java_info.get("icon") or "java"),
            "runtime": str(java_info.get("runtime") or "Java"),
            "package_manager": str(java_info.get("package_manager") or "maven"),
            "build_tool": str(java_info.get("build_tool") or ""),
            "packaging": str(java_info.get("packaging") or "jar"),
            "java_version": str(java_info.get("java_version") or "21"),
            "output_directory": str(java_info.get("output_directory") or "target"),
            "is_static_spa": False,
            "entry_target": str(java_info.get("entry_target") or ""),
            "scripts": {},
        }

    # 3d. Dart server/web (non-Flutter pubspec.yaml: Dart Frog, Shelf, Serverpod, Conduit, Jaspr)
    if pubspec:
        pub_low = pubspec.lower()
        if "dart_frog" in pub_low:
            d_disp, d_sub = "Dart Frog", "dart_frog"
        elif "serverpod" in pub_low:
            d_disp, d_sub = "Serverpod", "serverpod"
        elif "jaspr" in pub_low:
            d_disp, d_sub = "Jaspr", "jaspr"
        elif "conduit" in pub_low:
            d_disp, d_sub = "Conduit", "conduit"
        elif "shelf" in pub_low:
            d_disp, d_sub = "Dart Shelf", "shelf"
        else:
            d_disp, d_sub = "Dart", "dart"
        entry_dart = "bin/server.dart" if os.path.isfile(os.path.join(work_dir, "bin", "server.dart")) else "bin/main.dart"
        return {
            "framework": "dart",
            "sub_framework": d_sub,
            "display_name": d_disp,
            "icon": "dart",
            "runtime": "Dart",
            "package_manager": "dart",
            "output_directory": "build",
            "is_static_spa": False,
            "entry_target": entry_dart,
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

        # Remix / React Router v7 Full-Stack
        if "@remix-run/node" in deps or "@remix-run/serve" in deps or "@react-router/serve" in deps or "@react-router/node" in deps:
            is_rr = "@react-router/serve" in deps or "@react-router/node" in deps
            return {
                "framework": "react",
                "display_name": "React Router" if is_rr else "Remix",
                "icon": "remix",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "build/client",
                "is_static_spa": False,
                "entry_target": "build/server/index.js",
                "scripts": scripts,
            }

        # SolidJS / SolidStart
        if "solid-js" in deps or "@solidjs/start" in deps:
            is_start = "@solidjs/start" in deps
            return {
                "framework": "react",
                "display_name": "SolidStart" if is_start else "SolidJS",
                "icon": "solidjs",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": ".output/public" if is_start else "dist",
                "is_static_spa": not is_start,
                "entry_target": ".output/server/index.mjs" if is_start else "",
                "scripts": scripts,
            }

        # React (Vite / CRA / TanStack)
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
                "icon": "vue",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "dist",
                "is_static_spa": True,
                "entry_target": "",
                "scripts": scripts,
            }

        # Modern Angular (Angular 12-19+ CLI, CSR SPA or SSR)
        if "@angular/core" in deps or "@angular/cli" in deps or os.path.isfile(os.path.join(work_dir, "angular.json")):
            has_ssr = (
                "@angular/ssr" in deps
                or "@nguniversal/express-engine" in deps
                or os.path.isfile(os.path.join(work_dir, "server.ts"))
                or os.path.isfile(os.path.join(work_dir, "src", "server.ts"))
            )
            base_rel, browser_sub = _read_angular_json_output_base(work_dir)
            default_out = f"{base_rel}/{browser_sub}".strip("/") if base_rel else "dist"
            return {
                "framework": "angular",
                "display_name": "Angular SSR" if has_ssr else "Angular",
                "icon": "angular",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": default_out,
                "is_static_spa": not has_ssr,
                "entry_target": f"{base_rel}/server/server.mjs" if (has_ssr and base_rel) else "",
                "scripts": scripts,
            }

        # Legacy AngularJS 1.x (package.json with 'angular')
        if "angular" in deps or _is_static_angularjs_project(work_dir):
            has_node_srv = (
                "express" in deps
                or "fastify" in deps
                or "koa" in deps
                or "@hapi/hapi" in deps
            )
            return {
                "framework": "angularjs",
                "display_name": "AngularJS",
                "icon": "angular",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "dist",
                "is_static_spa": not has_node_srv,
                "entry_target": str(pkg.get("main") or ""),
                "scripts": scripts,
            }

        # Vite static SPA
        if "vite" in deps and "express" not in deps and "fastify" not in deps and "@nestjs/core" not in deps:
            return {
                "framework": "react",
                "display_name": "Vite SPA",
                "icon": "vite",
                "runtime": "Node.js",
                "package_manager": pm_name,
                "output_directory": "dist",
                "is_static_spa": True,
                "entry_target": "",
                "scripts": scripts,
            }

        # Generic Node.js / Express / NestJS / Fastify / Hono / AdonisJS / Koa / Hapi / Sails
        if "@nestjs/core" in deps:
            display, icon = "NestJS", "nestjs"
        elif "@adonisjs/core" in deps:
            display, icon = "AdonisJS", "adonisjs"
        elif "fastify" in deps:
            display, icon = "Fastify", "fastify"
        elif "hono" in deps:
            display, icon = "Hono", "hono"
        elif "koa" in deps:
            display, icon = "Koa.js", "koa"
        elif "@hapi/hapi" in deps or "hapi" in deps:
            display, icon = "Hapi.js", "nodejs"
        elif "sails" in deps:
            display, icon = "Sails.js", "sails"
        elif "express" in deps:
            display, icon = "Express", "express"
        else:
            display, icon = "Node.js", "nodejs"
        return {
            "framework": "node",
            "display_name": display,
            "icon": icon,
            "runtime": "Node.js",
            "package_manager": pm_name,
            "output_directory": "dist",
            "is_static_spa": False,
            "entry_target": str(pkg.get("main") or ""),
            "scripts": scripts,
        }

    # 5. FastAPI / Litestar / Sanic / Tornado / Pyramid / Bottle / Streamlit / Gradio / Dash / Reflex / NiceGUI / Flet
    fastapi_target = find_fastapi_target(work_dir)
    if fastapi_target or _has_python_dep(work_dir, "fastapi"):
        return {
            "framework": "fastapi",
            "display_name": "FastAPI",
            "icon": "fastapi",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": fastapi_target or "main:app",
            "scripts": {},
        }

    if _has_python_dep(work_dir, "streamlit"):
        return {
            "framework": "python",
            "sub_framework": "streamlit",
            "display_name": "Streamlit",
            "icon": "streamlit",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("streamlit_app.py", "app.py", "main.py", "Home.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "gradio"):
        return {
            "framework": "python",
            "sub_framework": "gradio",
            "display_name": "Gradio",
            "icon": "gradio",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("app.py", "main.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "reflex") or os.path.isfile(os.path.join(work_dir, "rxconfig.py")):
        return {
            "framework": "python",
            "sub_framework": "reflex",
            "display_name": "Reflex",
            "icon": "reflex",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "rxconfig.py",
            "scripts": {},
        }

    if _has_python_dep(work_dir, "dash"):
        return {
            "framework": "python",
            "sub_framework": "dash",
            "display_name": "Dash",
            "icon": "dash",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("app.py", "main.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "nicegui"):
        return {
            "framework": "python",
            "sub_framework": "nicegui",
            "display_name": "NiceGUI",
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("main.py", "app.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "flet"):
        return {
            "framework": "python",
            "sub_framework": "flet",
            "display_name": "Flet",
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("main.py", "app.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "litestar"):
        return {
            "framework": "python",
            "sub_framework": "litestar",
            "display_name": "Litestar",
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "app:app" if os.path.isfile(os.path.join(work_dir, "app.py")) else "main:app",
            "scripts": {},
        }

    if _has_python_dep(work_dir, "sanic"):
        return {
            "framework": "python",
            "sub_framework": "sanic",
            "display_name": "Sanic",
            "icon": "sanic",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "server:app" if os.path.isfile(os.path.join(work_dir, "server.py")) else "main:app",
            "scripts": {},
        }

    if _has_python_dep(work_dir, "tornado"):
        return {
            "framework": "python",
            "sub_framework": "tornado",
            "display_name": "Tornado",
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("main.py", "app.py", "server.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "pyramid"):
        return {
            "framework": "python",
            "sub_framework": "pyramid",
            "display_name": "Pyramid",
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("app.py", "main.py")),
            "scripts": {},
        }

    if _has_python_dep(work_dir, "bottle"):
        return {
            "framework": "python",
            "sub_framework": "bottle",
            "display_name": "Bottle",
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": _find_python_entry_file(work_dir, ("app.py", "main.py")),
            "scripts": {},
        }

    # 6. Flask
    flask_target = find_flask_target(work_dir)
    if flask_target or _has_python_dep(work_dir, "flask"):
        return {
            "framework": "flask",
            "display_name": "Flask",
            "icon": "flask",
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
            "icon": "python",
            "runtime": "Python",
            "package_manager": "pip",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "main.py" if os.path.isfile(os.path.join(work_dir, "main.py")) else "app.py",
            "scripts": {},
        }

    # 8. PHP ecosystem (Symfony, Slim, Lumen, CodeIgniter, CakePHP, Yii, Phalcon, Laminas, WordPress, Generic PHP)
    is_wordpress = (
        os.path.isfile(os.path.join(work_dir, "wp-config.php"))
        or os.path.isfile(os.path.join(work_dir, "wp-config-sample.php"))
        or os.path.isdir(os.path.join(work_dir, "wp-includes"))
    )
    if is_wordpress or composer_txt or os.path.isfile(os.path.join(work_dir, "index.php")) or os.path.isfile(os.path.join(work_dir, "public", "index.php")):
        comp_low = composer_txt.lower()
        php_out = "public" if os.path.isfile(os.path.join(work_dir, "public", "index.php")) else "./"
        if is_wordpress:
            p_disp, p_icon = "WordPress", "wordpress"
        elif "symfony/framework-bundle" in comp_low or os.path.isfile(os.path.join(work_dir, "bin", "console")):
            p_disp, p_icon = "Symfony", "symfony"
        elif "laravel/lumen-framework" in comp_low:
            p_disp, p_icon = "Lumen", "laravel"
        elif "slim/slim" in comp_low:
            p_disp, p_icon = "Slim", "php"
        elif "codeigniter4/framework" in comp_low or os.path.isfile(os.path.join(work_dir, "spark")):
            p_disp, p_icon = "CodeIgniter", "codeigniter"
        elif "cakephp/cakephp" in comp_low:
            p_disp, p_icon = "CakePHP", "cakephp"
            if os.path.isfile(os.path.join(work_dir, "webroot", "index.php")):
                php_out = "webroot"
        elif "yiisoft/yii" in comp_low:
            p_disp, p_icon = "Yii", "yii"
            if os.path.isfile(os.path.join(work_dir, "web", "index.php")):
                php_out = "web"
        elif "laminas/" in comp_low:
            p_disp, p_icon = "Laminas", "php"
        elif "phalcon" in comp_low:
            p_disp, p_icon = "Phalcon", "php"
        else:
            p_disp, p_icon = "PHP", "php"
        return {
            "framework": "php",
            "display_name": p_disp,
            "icon": p_icon,
            "runtime": "PHP",
            "package_manager": "composer" if composer_txt else "",
            "output_directory": php_out,
            "is_static_spa": False,
            "entry_target": "",
            "scripts": {},
        }

    # 9. Go (Gin, Echo, Fiber, Chi, Gorilla Mux, Beego, Revel, Go-Zero, Kratos, Buffalo, Bud, Templ)
    gomod_txt = _read_text_safe(os.path.join(work_dir, "go.mod"))
    if gomod_txt or os.path.isfile(os.path.join(work_dir, "go.mod")):
        gl = gomod_txt.lower()
        go_label = "Go"
        for needle, lbl in (
            ("github.com/gin-gonic/gin", "Go (Gin)"),
            ("github.com/gofiber/fiber", "Go (Fiber)"),
            ("github.com/labstack/echo", "Go (Echo)"),
            ("github.com/go-chi/chi", "Go (Chi)"),
            ("github.com/gorilla/mux", "Go (Gorilla Mux)"),
            ("github.com/beego/beego", "Go (Beego)"),
            ("github.com/revel/revel", "Go (Revel)"),
            ("github.com/zeromicro/go-zero", "Go (Go-Zero)"),
            ("github.com/go-kratos/kratos", "Go (Kratos)"),
            ("github.com/gobuffalo/buffalo", "Go (Buffalo)"),
            ("github.com/livebud/bud", "Go (Bud)"),
            ("github.com/a-h/templ", "Go (Templ)"),
        ):
            if needle in gl:
                go_label = lbl
                break
        return {
            "framework": "go",
            "display_name": go_label,
            "icon": "gin" if "gin" in go_label.lower() else "go",
            "runtime": "Go",
            "package_manager": "go",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": find_go_entry_package(work_dir),
            "scripts": {},
        }

    # 9b. Ruby (Rails, Sinatra, Hanami, Grape, Roda, Bridgetown)
    gemfile_txt = _read_text_safe(os.path.join(work_dir, "Gemfile"))
    if gemfile_txt:
        gem_low = gemfile_txt.lower()
        if "rails" in gem_low or os.path.isfile(os.path.join(work_dir, "bin", "rails")):
            rb_sub, rb_disp, rb_icon = "rails", "Ruby on Rails", "rails"
        elif "hanami" in gem_low:
            rb_sub, rb_disp, rb_icon = "hanami", "Hanami", "ruby"
        elif "sinatra" in gem_low:
            rb_sub, rb_disp, rb_icon = "sinatra", "Sinatra", "ruby"
        elif "grape" in gem_low:
            rb_sub, rb_disp, rb_icon = "grape", "Grape", "ruby"
        elif "roda" in gem_low:
            rb_sub, rb_disp, rb_icon = "roda", "Roda", "ruby"
        elif "bridgetown" in gem_low:
            rb_sub, rb_disp, rb_icon = "bridgetown", "Bridgetown", "ruby"
        else:
            rb_sub, rb_disp, rb_icon = "ruby", "Ruby", "ruby"
        return {
            "framework": "ruby",
            "sub_framework": rb_sub,
            "display_name": rb_disp,
            "icon": rb_icon,
            "runtime": "Ruby",
            "package_manager": "bundler",
            "output_directory": "output" if rb_sub == "bridgetown" else "./",
            "is_static_spa": rb_sub == "bridgetown",
            "entry_target": "",
            "scripts": {},
        }

    # 9c. Rust (Actix Web, Axum, Rocket, Warp, Poem, Leptos, Yew, Dioxus, Sycamore, Loco)
    cargo_txt = _read_text_safe(os.path.join(work_dir, "Cargo.toml"))
    if cargo_txt or os.path.isfile(os.path.join(work_dir, "Cargo.toml")):
        cl = cargo_txt.lower()
        rust_sub = "rust"
        rust_disp = "Rust"
        is_wasm_spa = False
        for needle, sub, lbl, spa in (
            ("actix-web", "actix", "Actix Web", False),
            ("axum", "axum", "Axum", False),
            ("rocket", "rocket", "Rocket", False),
            ("warp", "warp", "Warp", False),
            ("poem", "poem", "Poem", False),
            ("loco-rs", "loco", "Loco (Rust)", False),
            ("leptos", "leptos", "Leptos", False),
            ("dioxus", "dioxus", "Dioxus", False),
            ("yew", "yew", "Yew (WASM)", True),
            ("sycamore", "sycamore", "Sycamore (WASM)", True),
        ):
            if needle in cl:
                rust_sub, rust_disp, is_wasm_spa = sub, lbl, spa
                break
        rust_icon = rust_sub if rust_sub in ("actix", "rocket", "leptos", "yew") else "rust"
        return {
            "framework": "rust",
            "sub_framework": rust_sub,
            "display_name": rust_disp,
            "icon": rust_icon,
            "runtime": "Rust",
            "package_manager": "cargo",
            "output_directory": "dist" if is_wasm_spa else "target/release",
            "is_static_spa": is_wasm_spa,
            "entry_target": "",
            "scripts": {},
        }

    # 9d. Elixir (Phoenix, LiveView, Surface, Absinthe, Plug)
    mix_txt = _read_text_safe(os.path.join(work_dir, "mix.exs"))
    if mix_txt or os.path.isfile(os.path.join(work_dir, "mix.exs")):
        ml = mix_txt.lower()
        if "phoenix_live_view" in ml:
            ex_sub, ex_disp, ex_icon = "phoenix", "Phoenix LiveView", "phoenix"
        elif ":phoenix" in ml or "phoenix" in ml:
            ex_sub, ex_disp, ex_icon = "phoenix", "Phoenix", "phoenix"
        elif ":surface" in ml:
            ex_sub, ex_disp, ex_icon = "phoenix", "Surface (Elixir)", "elixir"
        elif ":absinthe" in ml:
            ex_sub, ex_disp, ex_icon = "phoenix", "Absinthe (Elixir)", "elixir"
        elif ":plug" in ml:
            ex_sub, ex_disp, ex_icon = "plug", "Plug (Elixir)", "elixir"
        else:
            ex_sub, ex_disp, ex_icon = "elixir", "Elixir", "elixir"
        return {
            "framework": "elixir",
            "sub_framework": ex_sub,
            "display_name": ex_disp,
            "icon": ex_icon,
            "runtime": "Elixir",
            "package_manager": "mix",
            "output_directory": "./",
            "is_static_spa": False,
            "entry_target": "",
            "scripts": {},
        }

    # 9e. Swift (Vapor, Hummingbird, Kitura, Ignite)
    pkg_swift = _read_text_safe(os.path.join(work_dir, "Package.swift"))
    if pkg_swift or os.path.isfile(os.path.join(work_dir, "Package.swift")):
        sl = pkg_swift.lower()
        if "vapor" in sl:
            sw_sub, sw_disp, sw_spa = "vapor", "Vapor (Swift)", False
        elif "hummingbird" in sl:
            sw_sub, sw_disp, sw_spa = "hummingbird", "Hummingbird (Swift)", False
        elif "kitura" in sl:
            sw_sub, sw_disp, sw_spa = "kitura", "Kitura (Swift)", False
        elif "ignite" in sl:
            sw_sub, sw_disp, sw_spa = "ignite", "Ignite (Swift)", True
        else:
            sw_sub, sw_disp, sw_spa = "swift", "Swift", False
        return {
            "framework": "swift",
            "sub_framework": sw_sub,
            "display_name": sw_disp,
            "icon": "swift",
            "runtime": "Swift",
            "package_manager": "swift",
            "output_directory": "Build" if sw_spa else ".build/release",
            "is_static_spa": sw_spa,
            "entry_target": "",
            "scripts": {},
        }

    # 9f. C++ (Drogon, Crow, Pistache, Oat++, Cpp-httplib, Wt)
    cmake_txt = _read_text_safe(os.path.join(work_dir, "CMakeLists.txt"))
    if cmake_txt or os.path.isfile(os.path.join(work_dir, "CMakeLists.txt")):
        cppl = cmake_txt.lower()
        cpp_sub, cpp_disp = "cpp", "C++ (CMake)"
        for needle, sub, lbl in (
            ("drogon", "drogon", "Drogon (C++)"),
            ("crow", "crow", "Crow (C++)"),
            ("pistache", "pistache", "Pistache (C++)"),
            ("oatpp", "oatpp", "Oat++ (C++)"),
            ("httplib", "httplib", "Cpp-httplib (C++)"),
            ("wthttp", "wt", "Wt (C++)"),
            ("wt::http", "wt", "Wt (C++)"),
            ("wt::wt", "wt", "Wt (C++)"),
            ("find_package(wt", "wt", "Wt (C++)"),
        ):
            if needle in cppl:
                cpp_sub, cpp_disp = sub, lbl
                break
        return {
            "framework": "cpp",
            "sub_framework": cpp_sub,
            "display_name": cpp_disp,
            "icon": "cpp",
            "runtime": "C++",
            "package_manager": "cmake",
            "output_directory": "build",
            "is_static_spa": False,
            "entry_target": "",
            "scripts": {},
        }

    # 9g. Static / Bower AngularJS 1.x or PyScript (no package.json)
    if _is_static_angularjs_project(work_dir):
        return {
            "framework": "angularjs",
            "display_name": "AngularJS",
            "icon": "angular",
            "runtime": "Static site",
            "package_manager": "",
            "output_directory": "./",
            "is_static_spa": True,
            "entry_target": "",
            "scripts": {},
        }
    idx_html = _read_text_safe(os.path.join(work_dir, "index.html"), limit=16384).lower()
    if idx_html and ("pyscript" in idx_html or "<py-script" in idx_html or 'type="py"' in idx_html):
        return {
            "framework": "static",
            "display_name": "PyScript",
            "icon": "python",
            "runtime": "Static site",
            "package_manager": "",
            "output_directory": "./",
            "is_static_spa": True,
            "entry_target": "",
            "scripts": {},
        }

    # 10. Static site
    return {
        "framework": "static",
        "display_name": "Static site",
        "icon": "html",
        "runtime": "Static site",
        "package_manager": "",
        "output_directory": "./",
        "is_static_spa": True,
        "entry_target": "",
        "scripts": {},
    }


def resolve_framework_icon(
    fw_info: Optional[Dict[str, Any]] = None,
    template_name: str = "",
    runtime: str = "",
) -> str:
    """Resolve the best SkillIcon key for a project's detected framework (falling back to template/runtime)."""
    info = fw_info or {}
    explicit = str(info.get("icon") or "").strip().lower()
    if explicit and explicit != "html":
        return explicit

    disp = str(info.get("display_name") or "").lower()
    fw = str(info.get("framework") or "").lower()

    # Prefer specific detected framework icon over generic runtime
    for needle, icon in (
        ("spring", "spring"),
        ("quarkus", "quarkus"),
        ("micronaut", "micronaut"),
        ("ktor", "ktor"),
        ("vert.x", "vertx"),
        ("vaadin", "vaadin"),
        ("grails", "grails"),
        ("jhipster", "jhipster"),
        ("play framework", "play"),
        ("next", "nextjs"),
        ("nuxt", "nuxtjs"),
        ("astro", "astro"),
        ("svelte", "svelte"),
        ("vite", "vite"),
        ("react", "react"),
        ("vue", "vue"),
        ("nestjs", "nestjs"),
        ("angularjs", "angular"),
        ("angular", "angular"),
        ("fastify", "fastify"),
        ("hono", "hono"),
        ("adonis", "adonisjs"),
        ("koa", "koa"),
        ("sails", "sails"),
        ("express", "express"),
        ("laravel", "laravel"),
        ("symfony", "symfony"),
        ("codeigniter", "codeigniter"),
        ("cakephp", "cakephp"),
        ("yii", "yii"),
        ("wordpress", "wordpress"),
        ("fastapi", "fastapi"),
        ("django", "django"),
        ("flask", "flask"),
        ("streamlit", "streamlit"),
        ("gradio", "gradio"),
        ("dash", "dash"),
        ("reflex", "reflex"),
        ("sanic", "sanic"),
        ("solid", "solidjs"),
        ("remix", "remix"),
        ("flutter", "flutter"),
        ("dart", "dart"),
        ("kotlin", "kotlin"),
        ("phoenix", "phoenix"),
        ("elixir", "elixir"),
        ("swift", "swift"),
        ("vapor", "swift"),
        ("c++", "cpp"),
        ("drogon", "cpp"),
        ("blazor", "blazor"),
        ("asp.net", "dotnet"),
        (".net", "dotnet"),
        ("dotnet", "dotnet"),
        ("rails", "rails"),
        ("gin", "gin"),
        ("actix", "actix"),
        ("rocket", "rocket"),
        ("leptos", "leptos"),
        ("yew", "yew"),
        ("rust", "rust"),
    ):
        if needle in disp or needle == fw:
            return icon

    if fw in ("go", "ruby", "java", "kotlin", "python", "php", "rust", "dart", "elixir", "swift", "cpp"):
        return fw
    if fw == "node":
        return "nodejs"

    # Fall back to one-click catalog template slug if not a generic git/zip project
    tpl = (template_name or "").strip().lower()
    if tpl and tpl not in ("git-repo", "zip-upload", "custom", "custom-compose"):
        tpl_map = {
            "wordpress": "wordpress",
            "fastapi": "fastapi",
            "django": "django",
            "flask": "flask",
            "laravel": "laravel",
            "spring": "spring",
            "nextjs": "nextjs",
            "nuxt": "nuxtjs",
            "react": "react",
            "vuejs": "vue",
            "vue": "vue",
            "svelte": "svelte",
            "nestjs": "nestjs",
            "express": "express",
            "tailwind": "tailwindcss",
            "supabase": "supabase",
            "phpmyadmin": "phpmyadmin",
            "grafana": "grafana",
            "prometheus": "prometheus",
            "minio": "minio",
            "gitea": "gitea",
            "n8n": "n8n",
            "portainer": "portainer",
            "uptime-kuma": "uptime-kuma",
            "ghost": "ghost",
        }
        if tpl in tpl_map:
            return tpl_map[tpl]

    if explicit:
        return explicit

    rt = (runtime or "").strip().lower()
    if "node" in rt:
        return "nodejs"
    if "python" in rt:
        return "python"
    if "php" in rt:
        return "php"
    if "c#" in rt or ".net" in rt or "dotnet" in rt:
        return "dotnet"
    if "flutter" in rt or "dart" in rt:
        return "flutter"
    if "java" in rt or "spring" in rt:
        return "java"
    if "kotlin" in rt:
        return "kotlin"
    if "dart" in rt:
        return "dart"
    if "elixir" in rt or "phoenix" in rt:
        return "elixir"
    if "swift" in rt or "vapor" in rt:
        return "swift"
    if "c++" in rt or "cpp" in rt:
        return "cpp"
    if "go" in rt:
        return "go"
    if "ruby" in rt:
        return "ruby"
    if "rust" in rt:
        return "rust"
    if "static" in rt:
        return "html"
    if "docker" in rt:
        return "docker"
    return "docker"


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
    if framework in ("spring", "java", "quarkus", "micronaut") or any(
        os.path.isfile(os.path.join(work_dir, f)) for f in ("pom.xml", "build.gradle", "build.gradle.kts")
    ):
        res_dirs = [os.path.join(work_dir, "src", "main", "resources")]
        try:
            for entry in sorted(os.listdir(work_dir)):
                cand_res = os.path.join(work_dir, entry, "src", "main", "resources")
                if os.path.isdir(cand_res):
                    res_dirs.append(cand_res)
        except OSError:
            pass
        context_path = ""
        swagger_path = ""
        for rdir in res_dirs:
            for fname in ("application.properties", "application.yml", "application.yaml"):
                fp = os.path.join(rdir, fname)
                if not os.path.isfile(fp):
                    continue
                txt = _read_text_safe(fp, limit=32768)
                if fname.endswith(".properties"):
                    m_ctx = re.search(r"^\s*server\.servlet\.context-path\s*=\s*(\S+)", txt, re.MULTILINE)
                    if m_ctx and not context_path:
                        context_path = m_ctx.group(1).strip()
                    m_sw = re.search(r"^\s*springdoc\.swagger-ui\.path\s*=\s*(\S+)", txt, re.MULTILINE)
                    if m_sw and not swagger_path:
                        swagger_path = m_sw.group(1).strip()
                else:
                    m_ctx = re.search(r"context-path\s*:\s*['\"]?(\/\S*?)['\"]?(?:\s|$)", txt)
                    if m_ctx and not context_path:
                        context_path = m_ctx.group(1).strip()
                    m_sw = re.search(r"swagger-ui\s*:\s*(?:\n\s+[^\n]*)*?\n\s+path\s*:\s*['\"]?(\/\S*?)['\"]?(?:\s|$)", txt)
                    if m_sw and not swagger_path:
                        swagger_path = m_sw.group(1).strip()
        prefix = context_path.rstrip("/") if context_path and context_path != "/" else ""
        if swagger_path:
            clean_sw = "/" + swagger_path.lstrip("/")
            return f"{prefix}{clean_sw}"
        build_meta = "\n".join(
            _read_text_safe(os.path.join(work_dir, bf), limit=65536).lower()
            for bf in ("pom.xml", "build.gradle", "build.gradle.kts")
        )
        has_static_root = any(
            os.path.isfile(os.path.join(rdir, sub, "index.html"))
            for rdir in res_dirs
            for sub in ("static", "public", "templates", "META-INF/resources")
        )
        if not has_static_root:
            if "springdoc-openapi" in build_meta or "springfox-swagger-ui" in build_meta:
                return f"{prefix}/swagger-ui/index.html"
            if "quarkus-smallrye-openapi" in build_meta:
                return f"{prefix}/q/swagger-ui"
        if prefix:
            return prefix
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
            "ENV NUXT_TELEMETRY_DISABLED=1 NITRO_PRESET=node-server\n"
            "RUN npm run build\n"
            "FROM node:20-alpine\n"
            "WORKDIR /app\n"
            "COPY --from=build /app/.output ./.output\n"
            f"ENV HOST=0.0.0.0 NITRO_HOST=0.0.0.0 PORT={port} NITRO_PORT={port} NODE_ENV=production\n"
            f"EXPOSE {port}\n"
            'CMD ["node", ".output/server/index.mjs"]\n',
            "Generated Nuxt Nitro multi-stage Dockerfile",
        )
    if fw in ("angular", "angularjs"):
        has_pkg_json = os.path.isfile(os.path.join(work_dir, "package.json"))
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
        if fw == "angular" and not fw_info.get("is_static_spa"):
            return (
                "FROM node:20-alpine AS build\n"
                "WORKDIR /app\n"
                "COPY package*.json ./\n"
                "RUN npm install --legacy-peer-deps || npm install\n"
                "COPY . .\n"
                "ENV NG_CLI_ANALYTICS=false\n"
                "RUN npm run build || npx ng build --configuration production\n"
                "FROM node:20-alpine\n"
                "WORKDIR /app\n"
                "COPY --from=build /app/dist ./dist\n"
                "COPY --from=build /app/node_modules ./node_modules\n"
                f"ENV PORT={port} HOST=0.0.0.0 NODE_ENV=production\n"
                f"EXPOSE {port}\n"
                'CMD ["sh", "-c", "SRV=$(find dist -maxdepth 3 \\( -name server.mjs -o -name main.js \\) -path \'*/server/*\' | head -n 1); exec node \\"$SRV\\""]\n',
                "Generated Angular SSR multi-stage Dockerfile",
            )
        with open(os.path.join(work_dir, ".crosspanel_nginx.conf"), "w", encoding="utf-8") as nf:
            nf.write(nginx_spa_conf)
        if not has_pkg_json:
            return (
                "FROM nginx:alpine\n"
                "COPY .crosspanel_nginx.conf /etc/nginx/conf.d/default.conf\n"
                "COPY . /usr/share/nginx/html\n"
                f"EXPOSE {port}\n",
                "Generated AngularJS static SPA Dockerfile with Nginx fallback",
            )
        build_step = (
            "RUN npm run build || npx ng build --configuration production"
            if fw == "angular"
            else "RUN (npm run build 2>/dev/null || true)"
        )
        collect_cmd = (
            "mkdir -p /out && "
            "IDX=$(find dist build www public . -maxdepth 4 -name index.html ! -path './node_modules/*' | head -n 1) && "
            "SRC_DIR=$(dirname \"$IDX\") && cp -r \"$SRC_DIR\"/. /out/"
        )
        return (
            "FROM node:20-alpine AS build\n"
            "WORKDIR /app\n"
            "COPY package*.json ./\n"
            "RUN npm install --legacy-peer-deps || npm install\n"
            "COPY . .\n"
            "ENV NG_CLI_ANALYTICS=false\n"
            f"{build_step}\n"
            f"RUN {collect_cmd}\n"
            "FROM nginx:alpine\n"
            "COPY .crosspanel_nginx.conf /etc/nginx/conf.d/default.conf\n"
            "COPY --from=build /out /usr/share/nginx/html\n"
            f"EXPOSE {port}\n",
            f"Generated {fw_info.get('display_name', 'Angular')} multi-stage Dockerfile with Nginx SPA fallback",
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
    if fw in ("spring", "java", "quarkus", "micronaut"):
        java_ver = str(fw_info.get("java_version") or "21").strip()
        if not java_ver.isdigit():
            java_ver = "21"
        build_tool = str(fw_info.get("build_tool") or "")
        packaging = str(fw_info.get("packaging") or "jar")
        ext = "war" if packaging == "war" else "jar"
        if fw == "quarkus":
            run_args = f'["java", "-Dquarkus.http.host=0.0.0.0", "-Dquarkus.http.port={port}", "-jar", "/app/app.{ext}"]'
        elif fw == "micronaut":
            run_args = f'["java", "-Dmicronaut.server.host=0.0.0.0", "-Dmicronaut.server.port={port}", "-jar", "/app/app.{ext}"]'
        elif fw == "spring":
            run_args = f'["java", "-jar", "/app/app.{ext}", "--server.address=0.0.0.0", "--server.port={port}"]'
        else:
            run_args = f'["java", "-jar", "/app/app.{ext}"]'

        pick_jar_shell = (
            f'ARTIFACT=$(find . -maxdepth 3 \\( -path "*/target/*.{ext}" -o -path "*/build/libs/*.{ext}" \\) '
            f'! -name "*-plain.*" ! -name "*-sources.*" ! -name "*-javadoc.*" ! -name "original-*" | head -n 1) && '
            f'cp "$ARTIFACT" /app/app.{ext}'
        )
        if build_tool in ("mvnw", "mvn"):
            builder_img = f"maven:3.9-eclipse-temurin-{java_ver}"
            build_cmd = (
                "chmod +x mvnw && ./mvnw -B package -DskipTests"
                if build_tool == "mvnw" and os.path.isfile(os.path.join(work_dir, "mvnw"))
                else "mvn -B package -DskipTests"
            )
            return (
                f"FROM {builder_img} AS build\n"
                "WORKDIR /src\n"
                "COPY . .\n"
                f"RUN {build_cmd}\n"
                f"RUN mkdir -p /app && {pick_jar_shell}\n"
                f"FROM eclipse-temurin:{java_ver}-jre-alpine\n"
                "WORKDIR /app\n"
                f"COPY --from=build /app/app.{ext} /app/app.{ext}\n"
                f"ENV PORT={port} SERVER_PORT={port} SERVER_ADDRESS=0.0.0.0\n"
                f"EXPOSE {port}\n"
                f"ENTRYPOINT {run_args}\n",
                f"Generated {fw_info.get('display_name', 'Java')} (Java {java_ver} Maven) multi-stage Dockerfile",
            )
        if build_tool in ("gradlew", "gradle"):
            builder_img = f"gradle:8-jdk{java_ver}"
            gradle_task = ("bootWar" if packaging == "war" else "bootJar") if fw == "spring" else "build"
            build_cmd = (
                f"chmod +x gradlew && ./gradlew {gradle_task} -x test --no-daemon"
                if build_tool == "gradlew" and os.path.isfile(os.path.join(work_dir, "gradlew"))
                else f"gradle {gradle_task} -x test --no-daemon"
            )
            return (
                f"FROM {builder_img} AS build\n"
                "WORKDIR /src\n"
                "COPY . .\n"
                f"RUN {build_cmd}\n"
                f"RUN mkdir -p /app && {pick_jar_shell}\n"
                f"FROM eclipse-temurin:{java_ver}-jre-alpine\n"
                "WORKDIR /app\n"
                f"COPY --from=build /app/app.{ext} /app/app.{ext}\n"
                f"ENV PORT={port} SERVER_PORT={port} SERVER_ADDRESS=0.0.0.0\n"
                f"EXPOSE {port}\n"
                f"ENTRYPOINT {run_args}\n",
                f"Generated {fw_info.get('display_name', 'Java')} (Java {java_ver} Gradle) multi-stage Dockerfile",
            )
        entry_jar = str(fw_info.get("entry_target") or f"app.{ext}")
        return (
            f"FROM eclipse-temurin:{java_ver}-jre-alpine\n"
            "WORKDIR /app\n"
            f"COPY {entry_jar} /app/app.{ext}\n"
            f"ENV PORT={port} SERVER_PORT={port} SERVER_ADDRESS=0.0.0.0\n"
            f"EXPOSE {port}\n"
            f"ENTRYPOINT {run_args}\n",
            f"Generated {fw_info.get('display_name', 'Java')} (Java {java_ver} JAR) Dockerfile",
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
    if fw == "go":
        pkg_target = fw_info.get("entry_target") or "."
        return (
            "FROM golang:1.23-alpine AS build\n"
            "WORKDIR /src\n"
            "COPY go.mod go.sum* ./\n"
            "RUN go mod download\n"
            "COPY . .\n"
            f"RUN CGO_ENABLED=0 go build -o /app/server {pkg_target}\n"
            "FROM alpine:3.20\n"
            "WORKDIR /app\n"
            "COPY --from=build /app/server /app/server\n"
            f"ENV PORT={port} HOST=0.0.0.0\n"
            f"EXPOSE {port}\n"
            'ENTRYPOINT ["/app/server"]\n',
            f"Generated {fw_info.get('display_name', 'Go')} multi-stage Dockerfile",
        )
    if fw == "rust":
        return (
            "FROM rust:1.82-slim AS build\n"
            "WORKDIR /src\n"
            "COPY . .\n"
            "RUN cargo build --release && "
            "BIN=$(find target/release -maxdepth 1 -type f -executable ! -name '*.so' ! -name '*.d' | head -n 1) && "
            'cp "$BIN" /app-server\n'
            "FROM debian:bookworm-slim\n"
            "WORKDIR /app\n"
            "COPY --from=build /app-server /app/server\n"
            f"ENV PORT={port} HOST=0.0.0.0 ROCKET_ADDRESS=0.0.0.0 ROCKET_PORT={port}\n"
            f"EXPOSE {port}\n"
            'ENTRYPOINT ["/app/server"]\n',
            f"Generated {fw_info.get('display_name', 'Rust')} multi-stage Dockerfile",
        )
    if fw == "ruby":
        sub = fw_info.get("sub_framework") or "ruby"
        if sub == "rails":
            cmd_line = f'CMD ["bundle", "exec", "rails", "server", "-b", "0.0.0.0", "-p", "{port}"]\n'
        elif sub == "hanami":
            cmd_line = f'CMD ["bundle", "exec", "hanami", "server", "--host=0.0.0.0", "--port={port}"]\n'
        else:
            cmd_line = f'CMD ["bundle", "exec", "rackup", "-o", "0.0.0.0", "-p", "{port}"]\n'
        return (
            "FROM ruby:3.3-slim\n"
            "WORKDIR /app\n"
            "RUN apt-get update -qq && apt-get install -y --no-install-recommends build-essential libpq-dev libsqlite3-dev && rm -rf /var/lib/apt/lists/*\n"
            "COPY Gemfile* ./\n"
            "RUN bundle install\n"
            "COPY . .\n"
            f"ENV PORT={port} RAILS_ENV=production\n"
            f"EXPOSE {port}\n"
            f"{cmd_line}",
            f"Generated {fw_info.get('display_name', 'Ruby')} Dockerfile",
        )
    if fw == "dart":
        entry = fw_info.get("entry_target") or "bin/server.dart"
        return (
            "FROM dart:stable AS build\n"
            "WORKDIR /app\n"
            "COPY pubspec.* ./\n"
            "RUN dart pub get\n"
            "COPY . .\n"
            f"RUN dart compile exe {entry} -o /app/server\n"
            "FROM scratch\n"
            "COPY --from=build /runtime/ /\n"
            "COPY --from=build /app/server /app/server\n"
            f"ENV PORT={port} HOST=0.0.0.0\n"
            f"EXPOSE {port}\n"
            'ENTRYPOINT ["/app/server"]\n',
            f"Generated {fw_info.get('display_name', 'Dart')} multi-stage Dockerfile",
        )
    if fw == "elixir":
        sub = fw_info.get("sub_framework") or "phoenix"
        cmd_line = 'CMD ["mix", "phx.server"]\n' if sub == "phoenix" else 'CMD ["mix", "run", "--no-halt"]\n'
        return (
            "FROM elixir:1.17-alpine\n"
            "WORKDIR /app\n"
            "RUN mix local.hex --force && mix local.rebar --force\n"
            "COPY mix.exs mix.lock* ./\n"
            "ENV MIX_ENV=prod\n"
            "RUN mix deps.get --only prod && mix deps.compile\n"
            "COPY . .\n"
            "RUN mix compile\n"
            f"ENV PORT={port} PHX_SERVER=true\n"
            f"EXPOSE {port}\n"
            f"{cmd_line}",
            f"Generated {fw_info.get('display_name', 'Elixir')} Dockerfile",
        )
    if fw == "swift":
        sub = fw_info.get("sub_framework") or "vapor"
        cmd_line = (
            f'ENTRYPOINT ["/app/server", "serve", "--hostname", "0.0.0.0", "--port", "{port}"]\n'
            if sub == "vapor"
            else f'ENTRYPOINT ["/app/server", "--hostname", "0.0.0.0", "--port", "{port}"]\n'
        )
        return (
            "FROM swift:6.0-jammy AS build\n"
            "WORKDIR /src\n"
            "COPY . .\n"
            "RUN swift build -c release && "
            "BIN=$(find .build/release -maxdepth 1 -type f -executable ! -name '*.so' ! -name '*Tests*' | head -n 1) && "
            'cp "$BIN" /app-server\n'
            "FROM swift:6.0-jammy-slim\n"
            "WORKDIR /app\n"
            "COPY --from=build /app-server /app/server\n"
            f"ENV PORT={port}\n"
            f"EXPOSE {port}\n"
            f"{cmd_line}",
            f"Generated {fw_info.get('display_name', 'Swift')} multi-stage Dockerfile",
        )
    if fw == "cpp":
        return (
            "FROM gcc:14 AS build\n"
            "WORKDIR /src\n"
            "RUN apt-get update -qq && apt-get install -y --no-install-recommends cmake && rm -rf /var/lib/apt/lists/*\n"
            "COPY . .\n"
            "RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build --parallel && "
            "BIN=$(find build -maxdepth 2 -type f -executable ! -path '*/CMakeFiles/*' | head -n 1) && "
            'cp "$BIN" /app-server\n'
            "FROM debian:bookworm-slim\n"
            "WORKDIR /app\n"
            "COPY --from=build /app-server /app/server\n"
            f"ENV PORT={port} HOST=0.0.0.0\n"
            f"EXPOSE {port}\n"
            'ENTRYPOINT ["/app/server"]\n',
            f"Generated {fw_info.get('display_name', 'C++')} multi-stage Dockerfile",
        )
    if fw == "python":
        sub = fw_info.get("sub_framework") or ""
        entry = fw_info.get("entry_target") or "app.py"
        if sub == "streamlit":
            cmd_line = f'CMD ["streamlit", "run", "{entry}", "--server.port={port}", "--server.address=0.0.0.0", "--server.headless=true"]\n'
        elif sub == "litestar":
            cmd_line = f'CMD ["uvicorn", "{entry}", "--host", "0.0.0.0", "--port", "{port}"]\n'
        elif sub == "sanic":
            cmd_line = f'CMD ["sanic", "{entry}", "--host=0.0.0.0", "--port={port}"]\n'
        elif sub == "reflex":
            cmd_line = f'CMD ["reflex", "run", "--env", "prod", "--frontend-port", "{port}", "--backend-host", "0.0.0.0"]\n'
        else:
            cmd_line = f'CMD ["python", "{entry}"]\n'
        return (
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            "RUN if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; fi\n"
            f"ENV PORT={port} GRADIO_SERVER_NAME=0.0.0.0 GRADIO_SERVER_PORT={port} HOST=0.0.0.0\n"
            f"EXPOSE {port}\n"
            f"{cmd_line}",
            f"Generated {fw_info.get('display_name', 'Python')} Dockerfile",
        )
    return None
