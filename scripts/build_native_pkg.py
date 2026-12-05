#!/usr/bin/env python3
"""
CrossPanel Native OS Installer & Executable Builder (.exe, Setup .exe, .dmg, .deb).

Builds true standalone native desktop + embedded FastAPI production packages
(no Python or Node.js required on the target machine):
  - Windows:
      * release_dist/CrossPanel-v<VERSION>-windows-<arch>.exe        (standalone portable .exe)
      * release_dist/CrossPanel-Setup-v<VERSION>-windows-<arch>.exe  (Inno Setup installer, if ISCC is available)
  - macOS:
      * release_dist/CrossPanel-v<VERSION>-macos-<arch>.dmg          (Apple Disk Image with CrossPanel.app)
  - Linux (Debian / Ubuntu / dpkg):
      * release_dist/crosspanel_<VERSION>_<amd64|arm64>.deb          (dpkg / apt installable package)
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional


def detect_repo_version(root: Path) -> str:
    cfg = root / "backend" / "app" / "core" / "config.py"
    if cfg.is_file():
        m = re.search(
            r'(?m)^\s*VERSION:\s*str\s*=\s*"([^"]+)"',
            cfg.read_text(encoding="utf-8", errors="replace"),
        )
        if m:
            return m.group(1).strip()
    return "1.0.0"


def detect_host_os() -> str:
    s = platform.system().lower()
    if s == "windows":
        return "windows"
    if s == "darwin":
        return "macos"
    return "linux"


def detect_host_arch() -> str:
    m = platform.machine().lower()
    if m in ("arm64", "aarch64"):
        return "arm64"
    return "x64"


def resolve_built_frontend_dir(root: Path) -> Optional[Path]:
    candidates = [
        root / "frontend" / ".output" / "public",
        root / "frontend" / "dist" / "client",
        root / "frontend" / "dist",
        root / "backend" / "static",
    ]
    for cand in candidates:
        if not cand.is_dir():
            continue
        if (cand / "index.html").is_file():
            return cand
        assets = cand / "assets"
        if assets.is_dir() and any(
            f.name.startswith("index-") and f.name.endswith(".js")
            for f in assets.iterdir()
            if f.is_file()
        ):
            return cand
    return None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_pyinstaller(auto_install: bool = True) -> None:
    if importlib.util.find_spec("PyInstaller") is not None:
        return
    if not auto_install:
        raise RuntimeError("PyInstaller is not installed. Run: pip install pyinstaller")
    print("[INFO] PyInstaller not found — installing pyinstaller into current Python environment...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])


def find_inno_setup() -> Optional[str]:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    for cand in (
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe",
    ):
        if os.path.isfile(cand):
            return cand
    return None


def create_macos_icns(png_path: Path, work_dir: Path) -> Optional[Path]:
    """Convert icon.png to Apple .icns using built-in macOS sips + iconutil."""
    if not png_path.is_file() or not shutil.which("sips") or not shutil.which("iconutil"):
        return None
    iconset = work_dir / "CrossPanel.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    sizes = [16, 32, 64, 128, 256, 512]
    try:
        for sz in sizes:
            subprocess.check_call(
                ["sips", "-z", str(sz), str(sz), str(png_path), "--out", str(iconset / f"icon_{sz}x{sz}.png")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            sz2 = sz * 2
            subprocess.check_call(
                ["sips", "-z", str(sz2), str(sz2), str(png_path), "--out", str(iconset / f"icon_{sz}x{sz}@2x.png")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        icns_path = work_dir / "CrossPanel.icns"
        subprocess.check_call(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return icns_path if icns_path.is_file() else None
    except Exception as exc:
        print(f"[WARN] Could not generate .icns icon ({exc}); using default icon.")
        return None


def build_pyinstaller_cmd(
    root: Path,
    frontend_dir: Path,
    dist_dir: Path,
    work_dir: Path,
    spec_dir: Path,
    name: str,
    onefile: bool,
    windowed: bool,
    icon_file: Optional[Path],
    host_os: str,
) -> List[str]:
    sep = os.pathsep
    cmd: List[str] = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name",
        name,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(root / "backend"),
        "--onefile" if onefile else "--onedir",
    ]
    if windowed:
        cmd.append("--windowed")
    if icon_file and icon_file.is_file():
        cmd.extend(["--icon", str(icon_file)])
    if host_os == "macos":
        cmd.extend(["--osx-bundle-identifier", "com.crosspanel.desktop"])

    # Bundle pre-built production frontend & app icons
    cmd.extend(["--add-data", f"{frontend_dir}{sep}backend/static"])
    for asset_name in ("icon.ico", "icon.png"):
        asset_path = root / asset_name
        if asset_path.is_file():
            cmd.extend(["--add-data", f"{asset_path}{sep}."])

    # Collect CrossPanel backend & dynamic runtime modules
    collect_submodules = [
        "app",
        "uvicorn",
        "fastapi",
        "starlette",
        "pydantic",
        "pydantic_settings",
        "sqlalchemy",
        "aiosqlite",
        "webview",
        "multipart",
        "websockets",
    ]
    for mod in collect_submodules:
        cmd.extend(["--collect-submodules", mod])

    collect_data = ["webview", "pydantic", "certifi"]
    for mod in collect_data:
        if importlib.util.find_spec(mod) is not None:
            cmd.extend(["--collect-data", mod])

    hidden_imports = [
        "sqlite3",
        "aiosqlite",
        "greenlet",
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
        "email.mime.text",
        "email.mime.multipart",
        "yaml",
        "jwt",
        "psutil",
        "httpx",
        "aiofiles",
        "paramiko",
        "pyftpdlib",
    ]
    if host_os == "windows":
        hidden_imports.extend(["clr", "pythonnet", "webview.platforms.edgechromium", "webview.platforms.winforms"])
    elif host_os == "macos":
        hidden_imports.extend(["webview.platforms.cocoa"])
    else:
        hidden_imports.extend(["webview.platforms.gtk", "webview.platforms.qt"])

    for hi in hidden_imports:
        cmd.extend(["--hidden-import", hi])

    cmd.append(str(root / "desktop.py"))
    return cmd


def build_windows_exe(
    root: Path,
    frontend_dir: Path,
    version: str,
    arch: str,
    out_dir: Path,
    skip_installer: bool = False,
) -> List[Path]:
    produced: List[Path] = []
    icon_ico = root / "icon.ico"
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="crosspanel-win-build-") as td:
        tmp = Path(td)
        # 1. Build standalone single-file CrossPanel.exe
        dist_onefile = tmp / "dist_onefile"
        cmd_onefile = build_pyinstaller_cmd(
            root=root,
            frontend_dir=frontend_dir,
            dist_dir=dist_onefile,
            work_dir=tmp / "work_onefile",
            spec_dir=tmp / "spec_onefile",
            name="CrossPanel",
            onefile=True,
            windowed=True,
            icon_file=icon_ico,
            host_os="windows",
        )
        print("[BUILD] Running PyInstaller (Windows standalone .exe)...")
        subprocess.check_call(cmd_onefile, cwd=str(root))

        built_exe = dist_onefile / "CrossPanel.exe"
        if not built_exe.is_file():
            raise RuntimeError("PyInstaller did not produce CrossPanel.exe")

        final_exe = out_dir / f"CrossPanel-v{version}-windows-{arch}.exe"
        shutil.copy2(built_exe, final_exe)
        produced.append(final_exe)
        print(f"[PACKAGED] {final_exe.name} ({final_exe.stat().st_size:,} bytes) sha256={sha256_file(final_exe)[:16]}...")

        # 2. Optional Windows Setup Wizard installer via Inno Setup (ISCC.exe)
        iscc = None if skip_installer else find_inno_setup()
        if iscc:
            dist_onedir = tmp / "dist_onedir"
            cmd_onedir = build_pyinstaller_cmd(
                root=root,
                frontend_dir=frontend_dir,
                dist_dir=dist_onedir,
                work_dir=tmp / "work_onedir",
                spec_dir=tmp / "spec_onedir",
                name="CrossPanel",
                onefile=False,
                windowed=True,
                icon_file=icon_ico,
                host_os="windows",
            )
            print("[BUILD] Running PyInstaller (Windows --onedir for Setup Installer)...")
            subprocess.check_call(cmd_onedir, cwd=str(root))

            app_dir = dist_onedir / "CrossPanel"
            setup_base = f"CrossPanel-Setup-v{version}-windows-{arch}"
            iss_path = tmp / "crosspanel.iss"
            iss_content = f"""[Setup]
AppId={{{{6D9A5C2E-4A21-4E53-9F72-7C8A6D5B4E11}}}}
AppName=CrossPanel
AppVersion={version}
AppPublisher=CrossPanel Open-Source
AppPublisherURL=https://github.com/novhun/crosspanel
DefaultDirName={{autopf}}\\CrossPanel
DefaultGroupName=CrossPanel
UninstallDisplayIcon={{app}}\\CrossPanel.exe
OutputDir={out_dir}
OutputBaseFilename={setup_base}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
{"SetupIconFile=" + str(icon_ico) if icon_ico.is_file() else ""}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{{cm:CreateDesktopIcon}}"; GroupDescription: "{{cm:AdditionalIcons}}"

[Files]
Source: "{app_dir}\\*"; DestDir: "{{app}}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{{group}}\\CrossPanel"; Filename: "{{app}}\\CrossPanel.exe"
Name: "{{autodesktop}}\\CrossPanel"; Filename: "{{app}}\\CrossPanel.exe"; Tasks: desktopicon

[Run]
Filename: "{{app}}\\CrossPanel.exe"; Description: "Launch CrossPanel"; Flags: nowait postinstall skipifsilent
"""
            iss_path.write_text(iss_content, encoding="utf-8")
            print(f"[BUILD] Compiling Windows Setup Installer via Inno Setup ({iscc})...")
            subprocess.check_call([iscc, "/Q", str(iss_path)])
            setup_exe = out_dir / f"{setup_base}.exe"
            if setup_exe.is_file():
                produced.append(setup_exe)
                print(
                    f"[PACKAGED] {setup_exe.name} ({setup_exe.stat().st_size:,} bytes) "
                    f"sha256={sha256_file(setup_exe)[:16]}..."
                )
        else:
            print(
                "[INFO] Inno Setup (ISCC.exe) not installed locally — skipped Setup wizard .exe. "
                "Standalone portable .exe was built successfully (install Inno Setup 6 to also generate Setup .exe)."
            )

    return produced


def build_macos_dmg(
    root: Path,
    frontend_dir: Path,
    version: str,
    arch: str,
    out_dir: Path,
) -> List[Path]:
    produced: List[Path] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    if not shutil.which("hdiutil"):
        raise RuntimeError("'hdiutil' not found — .dmg creation requires macOS.")

    with tempfile.TemporaryDirectory(prefix="crosspanel-mac-build-") as td:
        tmp = Path(td)
        icns_file = create_macos_icns(root / "icon.png", tmp)
        dist_dir = tmp / "dist"

        cmd = build_pyinstaller_cmd(
            root=root,
            frontend_dir=frontend_dir,
            dist_dir=dist_dir,
            work_dir=tmp / "work",
            spec_dir=tmp / "spec",
            name="CrossPanel",
            onefile=False,
            windowed=True,
            icon_file=icns_file,
            host_os="macos",
        )
        print("[BUILD] Running PyInstaller (macOS CrossPanel.app)...")
        subprocess.check_call(cmd, cwd=str(root))

        app_bundle = dist_dir / "CrossPanel.app"
        if not app_bundle.is_dir():
            raise RuntimeError("PyInstaller did not produce CrossPanel.app")

        # Update Info.plist version metadata
        plist_path = app_bundle / "Contents" / "Info.plist"
        if plist_path.is_file() and shutil.which("plutil"):
            subprocess.call(["plutil", "-replace", "CFBundleShortVersionString", "-string", version, str(plist_path)])
            subprocess.call(["plutil", "-replace", "CFBundleVersion", "-string", version, str(plist_path)])

        dmg_stage = tmp / "dmg_stage"
        dmg_stage.mkdir(parents=True, exist_ok=True)
        shutil.copytree(app_bundle, dmg_stage / "CrossPanel.app", symlinks=True)
        os.symlink("/Applications", dmg_stage / "Applications")

        dmg_path = out_dir / f"CrossPanel-v{version}-macos-{arch}.dmg"
        if dmg_path.exists():
            dmg_path.unlink()

        print(f"[BUILD] Creating Apple Disk Image {dmg_path.name} via hdiutil...")
        subprocess.check_call(
            [
                "hdiutil",
                "create",
                "-volname",
                f"CrossPanel v{version}",
                "-srcfolder",
                str(dmg_stage),
                "-ov",
                "-format",
                "UDZO",
                str(dmg_path),
            ]
        )
        produced.append(dmg_path)
        print(f"[PACKAGED] {dmg_path.name} ({dmg_path.stat().st_size:,} bytes) sha256={sha256_file(dmg_path)[:16]}...")

    return produced


def build_linux_deb(
    root: Path,
    frontend_dir: Path,
    version: str,
    arch: str,
    out_dir: Path,
) -> List[Path]:
    produced: List[Path] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    if not shutil.which("dpkg-deb"):
        raise RuntimeError("'dpkg-deb' not found — .deb creation requires Linux with dpkg installed.")

    deb_arch = "arm64" if arch == "arm64" else "amd64"

    with tempfile.TemporaryDirectory(prefix="crosspanel-deb-build-") as td:
        tmp = Path(td)
        dist_dir = tmp / "dist"

        cmd = build_pyinstaller_cmd(
            root=root,
            frontend_dir=frontend_dir,
            dist_dir=dist_dir,
            work_dir=tmp / "work",
            spec_dir=tmp / "spec",
            name="CrossPanel",
            onefile=False,
            windowed=False,
            icon_file=root / "icon.png",
            host_os="linux",
        )
        print("[BUILD] Running PyInstaller (Linux standalone binary for .deb)...")
        subprocess.check_call(cmd, cwd=str(root))

        app_dir = dist_dir / "CrossPanel"
        if not app_dir.is_dir():
            raise RuntimeError("PyInstaller did not produce Linux CrossPanel directory")

        pkg_root = tmp / f"crosspanel_{version}_{deb_arch}"
        debian_dir = pkg_root / "DEBIAN"
        opt_dir = pkg_root / "opt" / "crosspanel"
        bin_dir = pkg_root / "usr" / "bin"
        apps_dir = pkg_root / "usr" / "share" / "applications"
        icons_dir = pkg_root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"

        for d in (debian_dir, bin_dir, apps_dir, icons_dir):
            d.mkdir(parents=True, exist_ok=True)

        shutil.copytree(app_dir, opt_dir, symlinks=True)

        # Launcher script in /usr/bin/crosspanel
        launcher = bin_dir / "crosspanel"
        launcher.write_text('#!/usr/bin/env bash\nexec /opt/crosspanel/CrossPanel "$@"\n', encoding="utf-8")
        launcher.chmod(0o755)

        # Icon & .desktop menu shortcut
        if (root / "icon.png").is_file():
            shutil.copy2(root / "icon.png", icons_dir / "crosspanel.png")

        desktop_entry = apps_dir / "crosspanel.desktop"
        desktop_entry.write_text(
            "[Desktop Entry]\n"
            "Name=CrossPanel\n"
            "Comment=All-in-One Multi-OS DevOps Control Panel\n"
            "Exec=/usr/bin/crosspanel\n"
            "Icon=crosspanel\n"
            "Terminal=false\n"
            "Type=Application\n"
            "Categories=Development;System;Network;\n",
            encoding="utf-8",
        )
        desktop_entry.chmod(0o644)

        # Installed size in KB
        total_bytes = sum(f.stat().st_size for f in opt_dir.rglob("*") if f.is_file())
        installed_kb = max(1, total_bytes // 1024)

        control_file = debian_dir / "control"
        control_file.write_text(
            f"Package: crosspanel\n"
            f"Version: {version}\n"
            f"Section: admin\n"
            f"Priority: optional\n"
            f"Architecture: {deb_arch}\n"
            f"Installed-Size: {installed_kb}\n"
            f"Maintainer: CrossPanel Open-Source <noreply@github.com>\n"
            f"Homepage: https://github.com/novhun/crosspanel\n"
            f"Description: CrossPanel Multi-OS DevOps Control Panel\n"
            f" All-in-One Open-Source DevOps Workspace and Hosting Control Panel\n"
            f" with embedded FastAPI backend, pre-built Web UI, and native desktop window.\n",
            encoding="utf-8",
        )
        control_file.chmod(0o644)

        postinst = debian_dir / "postinst"
        postinst.write_text(
            "#!/usr/bin/env bash\n"
            "set -e\n"
            "if command -v update-desktop-database >/dev/null 2>&1; then\n"
            "  update-desktop-database -q /usr/share/applications || true\n"
            "fi\n"
            "if command -v gtk-update-icon-cache >/dev/null 2>&1; then\n"
            "  gtk-update-icon-cache -q /usr/share/icons/hicolor || true\n"
            "fi\n",
            encoding="utf-8",
        )
        postinst.chmod(0o755)

        deb_path = out_dir / f"crosspanel_{version}_{deb_arch}.deb"
        print(f"[BUILD] Building Debian package {deb_path.name} via dpkg-deb...")
        try:
            subprocess.check_call(["dpkg-deb", "--build", "--root-owner-group", str(pkg_root), str(deb_path)])
        except subprocess.CalledProcessError:
            subprocess.check_call(["dpkg-deb", "--build", str(pkg_root), str(deb_path)])

        produced.append(deb_path)
        print(f"[PACKAGED] {deb_path.name} ({deb_path.stat().st_size:,} bytes) sha256={sha256_file(deb_path)[:16]}...")

    return produced


def main() -> int:
    parser = argparse.ArgumentParser(description="Build native OS CrossPanel package (.exe, .dmg, .deb).")
    parser.add_argument("--root", default=".", help="Repository root directory")
    parser.add_argument("--version", default="", help="Release version (defaults to backend/app/core/config.py)")
    parser.add_argument(
        "--format",
        dest="pkg_format",
        default="auto",
        choices=["auto", "exe", "dmg", "deb", "dpkg"],
        help="Target native package format (default: auto for host OS)",
    )
    parser.add_argument("--out", default="release_dist", help="Output directory")
    parser.add_argument("--skip-installer", action="store_true", help="Windows: skip Inno Setup wizard .exe")
    parser.add_argument("--no-install", action="store_true", help="Do not auto-install PyInstaller if missing")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    out_dir = Path(args.out).resolve()
    host_os = detect_host_os()
    arch = detect_host_arch()
    version = args.version.strip().lstrip("v") or detect_repo_version(root)

    fmt = args.pkg_format
    if fmt == "dpkg":
        fmt = "deb"
    if fmt == "auto":
        fmt = "exe" if host_os == "windows" else ("dmg" if host_os == "macos" else "deb")

    # Guard against cross-OS native binary compilation (PyInstaller requires matching host OS)
    required_os = {"exe": "windows", "dmg": "macos", "deb": "linux"}[fmt]
    if host_os != required_os:
        print(f"[ERROR] Building native '.{fmt}' packages requires running on {required_os} (current host OS: {host_os}).")
        print("  Options:")
        print(f"   1. Run this command on a {required_os} machine: "
              + ("build.cmd exe" if required_os == "windows" else f"./build.sh {fmt}"))
        print("   2. Build portable cross-OS bundles for ALL OSes from this PC: "
              + ("build.cmd release" if host_os == "windows" else "./build.sh release"))
        print("   3. Push a version tag (e.g. version.cmd patch --commit --tag --push) so GitHub Actions")
        print("      automatically builds .exe, Setup .exe, .dmg, AND .deb on native cloud runners.")
        return 1

    frontend_dir = resolve_built_frontend_dir(root)
    if not frontend_dir:
        print("[ERROR] Built frontend assets not found. Run 'build.cmd frontend' or './build.sh frontend' first.")
        return 1

    ensure_pyinstaller(auto_install=not args.no_install)

    if fmt == "exe":
        build_windows_exe(root, frontend_dir, version, arch, out_dir, skip_installer=args.skip_installer)
    elif fmt == "dmg":
        build_macos_dmg(root, frontend_dir, version, arch, out_dir)
    elif fmt == "deb":
        build_linux_deb(root, frontend_dir, version, arch, out_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
