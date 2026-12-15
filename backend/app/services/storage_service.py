"""
Cross-OS Real Block Storage & External HDD Service (Linux, macOS, Windows).

Discovers real physical disks, block partitions, and external USB/Thunderbolt/SATA/NVMe
drives across Linux, macOS, and Windows; supports mounting/unmounting, preparing
CrossPanel storage layouts, and configuring persistent storage targets for:
  - Software & Services installation
  - Website hosting document roots
  - App deployments & Docker volumes
  - File Manager quick-access drives & capacity indicators
"""

from __future__ import annotations

import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import psutil
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.settings import SystemSetting

STORAGE_SETTING_KEYS = {
    "software_path": "storage_software_path",
    "websites_path": "storage_websites_path",
    "projects_path": "storage_projects_path",
    "backups_path": "storage_backups_path",
}

_LINUX_SKIP_FSTYPES = {
    "squashfs",
    "tmpfs",
    "devtmpfs",
    "overlay",
    "proc",
    "sysfs",
    "cgroup",
    "cgroup2",
    "efivarfs",
    "autofs",
    "debugfs",
    "tracefs",
    "securityfs",
    "pstore",
    "hugetlbfs",
    "mqueue",
    "fusectl",
    "configfs",
    "swap",
    "linux_raid_member",
    "LVM2_member",
    "crypto_LUKS",
}

_MAC_SKIP_MOUNT_PREFIXES = (
    "/System/Volumes/VM",
    "/System/Volumes/Preboot",
    "/System/Volumes/Recovery",
    "/System/Volumes/Update",
    "/System/Volumes/xarts",
    "/System/Volumes/iSCPreboot",
    "/System/Volumes/Hardware",
    "/System/Volumes/BaseSystem",
    "/private/var/vm",
    "/dev",
)

_MAC_SKIP_VOLUME_NAMES = {
    "preboot",
    "recovery",
    "vm",
    "update",
    "xart",
    "iscpreboot",
    "hardware",
    "com.apple.timemachine.localsnapshots",
}


def _norm_path(path: str) -> str:
    if not path:
        return ""
    p = path.replace("\\", "/")
    # Keep Windows drive root as "D:/" instead of stripping trailing slash
    if re.match(r"^[A-Za-z]:/?$", p):
        return f"{p[0].upper()}:/"
    if p != "/":
        p = p.rstrip("/")
    return p


def _format_bytes(num_bytes: int) -> str:
    val = float(max(0, num_bytes or 0))
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if val < 1024.0 or unit == "PB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return "0 B"


def _is_writable_dir(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    if os.access(path, os.W_OK | os.X_OK):
        # Double-check with a tiny temp probe for external/NTFS/APFS mounts where os.access can lie
        try:
            fd, probe = tempfile.mkstemp(prefix=".cp_probe_", dir=path)
            os.close(fd)
            os.unlink(probe)
            return True
        except Exception:
            return os.access(path, os.W_OK)
    return False


def is_absolute_cross_os_path(path: str) -> bool:
    raw = (path or "").strip()
    if not raw:
        return False
    if raw.startswith("/"):
        return True
    if re.match(r"^[A-Za-z]:[\\/]", raw):
        return True
    if raw.startswith("\\\\"):
        return True
    return False


def _default_websites_dir() -> str:
    if os.name == "nt":
        return _norm_path(os.path.join(settings.DATA_DIR, "websites"))
    if os.path.isdir("/var/www") and os.access("/var/www", os.W_OK):
        return "/var/www"
    return _norm_path(os.path.join(settings.DATA_DIR, "websites"))


def _default_backups_dir() -> str:
    return _norm_path(os.path.join(settings.DATA_DIR, "backups"))


class StorageService:
    """Real cross-OS block storage, external HDD, and storage target manager."""

    _original_data_dir: str = settings.DATA_DIR
    _original_projects_dir: str = settings.PROJECTS_DIR

    # In-memory cache of configured DB storage paths (empty string = use default)
    _configured: Dict[str, str] = {
        "software_path": "",
        "websites_path": "",
        "projects_path": "",
        "backups_path": "",
    }

    @classmethod
    def get_os_key(cls) -> str:
        s = platform.system().lower()
        if s.startswith("win"):
            return "windows"
        if s == "darwin":
            return "mac"
        return "linux"

    # ------------------------------------------------------------------
    # Configured Storage Paths (DB-persisted & Runtime-synced)
    # ------------------------------------------------------------------

    @classmethod
    def apply_runtime_paths(cls, config_map: Dict[str, str]) -> None:
        for key in STORAGE_SETTING_KEYS:
            if key in config_map:
                cls._configured[key] = _norm_path((config_map.get(key) or "").strip())

        # Sync PROJECTS_DIR dynamically if configured & currently accessible
        proj = cls._configured.get("projects_path") or ""
        if proj:
            try:
                os.makedirs(proj, exist_ok=True)
                settings.PROJECTS_DIR = os.path.abspath(proj)
            except Exception:
                settings.PROJECTS_DIR = cls._original_projects_dir
        else:
            settings.PROJECTS_DIR = cls._original_projects_dir

    @classmethod
    async def load_from_db(cls, db: AsyncSession) -> Dict[str, Any]:
        keys = list(STORAGE_SETTING_KEYS.values())
        res = await db.execute(select(SystemSetting).where(SystemSetting.key.in_(keys)))
        rows = {r.key: (r.value or "").strip() for r in res.scalars().all()}
        cfg = {
            logical: rows.get(db_key, "")
            for logical, db_key in STORAGE_SETTING_KEYS.items()
        }
        cls.apply_runtime_paths(cfg)
        return cls.get_storage_config()

    @classmethod
    async def save_to_db(cls, db: AsyncSession, updates: Dict[str, Optional[str]]) -> Dict[str, Any]:
        next_cfg = dict(cls._configured)
        for logical, db_key in STORAGE_SETTING_KEYS.items():
            if logical not in updates:
                continue
            raw_val = (updates.get(logical) or "").strip()
            if raw_val:
                if not is_absolute_cross_os_path(raw_val):
                    raise ValueError(
                        f"'{logical}' must be an absolute path (e.g. /mnt/hdd/CrossPanel, /Volumes/MyHDD/CrossPanel, or D:/CrossPanel)."
                    )
                norm_val = _norm_path(raw_val)
                cls.ensure_directory_writable(norm_val, create=True)
                next_cfg[logical] = norm_val
            else:
                next_cfg[logical] = ""

            existing = (
                await db.execute(select(SystemSetting).where(SystemSetting.key == db_key))
            ).scalar_one_or_none()
            if existing:
                existing.value = next_cfg[logical]
            else:
                db.add(
                    SystemSetting(
                        key=db_key,
                        value=next_cfg[logical],
                        description=f"CrossPanel storage target for {logical}",
                    )
                )
        await db.commit()
        cls.apply_runtime_paths(next_cfg)
        return cls.get_storage_config()

    @classmethod
    def get_software_root(cls, override_path: Optional[str] = None) -> str:
        """Return the effective root directory for installed software, services, versions, and tools."""
        cand = (override_path or "").strip() or cls._configured.get("software_path") or ""
        if cand:
            abs_p = os.path.abspath(cand)
            try:
                os.makedirs(abs_p, exist_ok=True)
                return abs_p
            except Exception:
                pass
        return os.path.abspath(settings.DATA_DIR)

    @classmethod
    def get_websites_root(cls, override_path: Optional[str] = None) -> str:
        """Return the effective default parent directory for hosted websites."""
        cand = (override_path or "").strip() or cls._configured.get("websites_path") or ""
        if cand:
            abs_p = os.path.abspath(cand)
            try:
                os.makedirs(abs_p, exist_ok=True)
                return _norm_path(abs_p)
            except Exception:
                pass
        return _default_websites_dir()

    @classmethod
    def get_projects_root(cls, override_path: Optional[str] = None) -> str:
        """Return the effective directory for deployed apps & web app instances."""
        cand = (override_path or "").strip() or cls._configured.get("projects_path") or ""
        if cand:
            abs_p = os.path.abspath(cand)
            try:
                os.makedirs(abs_p, exist_ok=True)
                return abs_p
            except Exception:
                pass
        return os.path.abspath(settings.PROJECTS_DIR)

    @classmethod
    def get_backups_root(cls, override_path: Optional[str] = None) -> str:
        cand = (override_path or "").strip() or cls._configured.get("backups_path") or ""
        if cand:
            abs_p = os.path.abspath(cand)
            try:
                os.makedirs(abs_p, exist_ok=True)
                return abs_p
            except Exception:
                pass
        return os.path.abspath(_default_backups_dir())

    @classmethod
    def get_storage_config(cls) -> Dict[str, Any]:
        def _status_for(configured: str, effective: str) -> Dict[str, Any]:
            eff_norm = _norm_path(effective)
            online = os.path.isdir(effective)
            probe_dir = effective
            if not online and not configured:
                # Default subdir under DATA_DIR may not be created yet; check nearest existing parent
                parent = os.path.dirname(effective)
                if parent and os.path.isdir(parent):
                    probe_dir = parent
                    online = True
            writable = _is_writable_dir(probe_dir) if online else False
            usage = {"total_bytes": 0, "used_bytes": 0, "free_bytes": 0, "percent": 0.0}
            if online:
                try:
                    u = psutil.disk_usage(probe_dir)
                    usage = {
                        "total_bytes": u.total,
                        "used_bytes": u.used,
                        "free_bytes": u.free,
                        "percent": round(u.percent, 1),
                    }
                except Exception:
                    pass
            return {
                "configured": configured,
                "effective": eff_norm,
                "online": online,
                "writable": writable,
                "free_formatted": _format_bytes(usage["free_bytes"]),
                "total_formatted": _format_bytes(usage["total_bytes"]),
                **usage,
            }

        return {
            "host_os": cls.get_os_key(),
            "software_path": cls._configured.get("software_path", ""),
            "websites_path": cls._configured.get("websites_path", ""),
            "projects_path": cls._configured.get("projects_path", ""),
            "backups_path": cls._configured.get("backups_path", ""),
            "defaults": {
                "software_path": _norm_path(cls._original_data_dir),
                "websites_path": _default_websites_dir(),
                "projects_path": _norm_path(cls._original_projects_dir),
                "backups_path": _default_backups_dir(),
            },
            "effective": {
                "software_path": _status_for(cls._configured.get("software_path", ""), cls.get_software_root()),
                "websites_path": _status_for(cls._configured.get("websites_path", ""), cls.get_websites_root()),
                "projects_path": _status_for(cls._configured.get("projects_path", ""), cls.get_projects_root()),
                "backups_path": _status_for(cls._configured.get("backups_path", ""), cls.get_backups_root()),
            },
        }

    @classmethod
    def ensure_directory_writable(cls, path: str, create: bool = True) -> str:
        if not is_absolute_cross_os_path(path):
            raise ValueError(f"Path must be absolute: {path}")
        abs_path = os.path.abspath(path)
        # On Windows, make sure the drive root exists before creating folders
        if os.name == "nt":
            drive, _ = os.path.splitdrive(abs_path)
            if drive and not os.path.exists(drive + "\\"):
                raise ValueError(f"Storage drive '{drive}' is not connected or not mounted.")
        # On macOS /Volumes/<name> or Linux /mnt/<name> or /media/... verify mount exists
        norm = _norm_path(abs_path)
        if cls.get_os_key() == "mac" and norm.startswith("/Volumes/"):
            parts = norm.split("/")
            if len(parts) >= 3:
                vol_root = f"/Volumes/{parts[2]}"
                if not os.path.isdir(vol_root):
                    raise ValueError(f"External volume '{vol_root}' is not mounted.")
        if create:
            os.makedirs(abs_path, exist_ok=True)
        elif not os.path.isdir(abs_path):
            raise FileNotFoundError(f"Directory not found: {norm}")
        if not _is_writable_dir(abs_path):
            raise PermissionError(f"Storage path is not writable: {norm}")
        return _norm_path(abs_path)

    # ------------------------------------------------------------------
    # Real Block Device & External HDD Discovery (Linux / macOS / Windows)
    # ------------------------------------------------------------------

    @classmethod
    def list_block_devices(cls) -> Dict[str, Any]:
        os_key = cls.get_os_key()
        if os_key == "windows":
            devices = cls._discover_windows()
        elif os_key == "mac":
            devices = cls._discover_macos()
        else:
            devices = cls._discover_linux()

        # Sort: mounted external drives first, then mounted secondary internal, then system root, then unmounted
        def _sort_key(d: Dict[str, Any]) -> Tuple[int, int, int, str]:
            mounted_rank = 0 if d.get("mounted") else 1
            ext_rank = 0 if d.get("is_external") else (2 if d.get("is_system") else 1)
            size_rank = -int(d.get("total_bytes") or 0)
            return (mounted_rank, ext_rank, size_rank, str(d.get("label") or d.get("mountpoint") or d.get("device") or ""))

        devices.sort(key=_sort_key)

        # Annotate whether each mounted volume already has a CrossPanel folder or is active for a role
        cfg = cls._configured
        for d in devices:
            mp = d.get("mountpoint") or ""
            roles: List[str] = []
            if mp:
                mp_cmp = mp.lower() if os_key == "windows" else mp
                for role_key, path_val in cfg.items():
                    if not path_val:
                        continue
                    p_cmp = path_val.lower() if os_key == "windows" else path_val
                    if p_cmp == mp_cmp or p_cmp.startswith(mp_cmp.rstrip("/") + "/"):
                        roles.append(role_key.replace("_path", ""))
                # For read-only macOS sealed root /, suggest user home CrossPanel dir instead of /CrossPanel
                if mp == "/" and (os_key == "mac" or not _is_writable_dir("/")):
                    cp_dir = os.path.join(os.path.expanduser("~"), "CrossPanel")
                else:
                    cp_dir = os.path.join(mp, "CrossPanel")
                d["has_crosspanel_layout"] = os.path.isdir(cp_dir)
                d["suggested_paths"] = {
                    "root": _norm_path(cp_dir),
                    "software": _norm_path(os.path.join(cp_dir, "software")),
                    "websites": _norm_path(os.path.join(cp_dir, "websites")),
                    "projects": _norm_path(os.path.join(cp_dir, "projects")),
                    "backups": _norm_path(os.path.join(cp_dir, "backups")),
                }
            else:
                d["has_crosspanel_layout"] = False
                d["suggested_paths"] = {}
            d["assigned_roles"] = roles

        mounted_list = [d for d in devices if d.get("mounted")]
        external_list = [d for d in devices if d.get("is_external")]
        total_capacity = sum(int(d.get("total_bytes") or 0) for d in mounted_list)
        total_free = sum(int(d.get("free_bytes") or 0) for d in mounted_list)

        return {
            "host_os": os_key,
            "devices": devices,
            "summary": {
                "total_devices": len(devices),
                "mounted_count": len(mounted_list),
                "unmounted_count": len(devices) - len(mounted_list),
                "external_count": len(external_list),
                "total_capacity_bytes": total_capacity,
                "total_capacity_formatted": _format_bytes(total_capacity),
                "total_free_bytes": total_free,
                "total_free_formatted": _format_bytes(total_free),
            },
            "config": cls.get_storage_config(),
        }

    @classmethod
    def list_mounted_volumes(cls) -> List[Dict[str, Any]]:
        """Fast list of mounted real block volumes & external drives for File Manager & pickers."""
        data = cls.list_block_devices()
        return [d for d in data["devices"] if d.get("mounted") and d.get("mountpoint")]

    @classmethod
    def find_volume_for_path(cls, path: str) -> Optional[Dict[str, Any]]:
        if not path:
            return None
        norm = _norm_path(os.path.abspath(path))
        is_win = cls.get_os_key() == "windows"
        target_cmp = norm.lower() if is_win else norm
        best: Optional[Dict[str, Any]] = None
        best_len = -1
        for vol in cls.list_mounted_volumes():
            mp = vol.get("mountpoint") or ""
            if not mp:
                continue
            mp_cmp = mp.lower() if is_win else mp
            mp_prefix = mp_cmp if mp_cmp.endswith("/") else mp_cmp + "/"
            if target_cmp == mp_cmp or target_cmp.startswith(mp_prefix):
                if len(mp_cmp) > best_len:
                    best_len = len(mp_cmp)
                    best = vol
        return best

    @classmethod
    def _build_entry(
        cls,
        *,
        device: str,
        mountpoint: str,
        label: str,
        filesystem: str,
        total_bytes: int,
        used_bytes: int,
        free_bytes: int,
        percent: float,
        mounted: bool,
        is_external: bool,
        is_system: bool,
        removable: bool,
        read_only: bool,
        transport: str,
        model: str,
        vendor: str = "",
        uuid: str = "",
        disk_number: Optional[int] = None,
        partition_number: Optional[int] = None,
        whole_disk: str = "",
    ) -> Dict[str, Any]:
        mp_norm = _norm_path(mountpoint) if mountpoint else ""
        if mounted and mountpoint:
            if cls.get_os_key() == "mac" and mp_norm == "/":
                # macOS root / is a sealed APFS snapshot; user data lives on the writable Data volume
                writable = (not read_only) or _is_writable_dir(os.path.expanduser("~"))
            else:
                writable = (not read_only) and _is_writable_dir(mountpoint)
        else:
            writable = False
        clean_label = (label or "").strip()
        if not clean_label:
            if mp_norm in ("/", "C:/"):
                clean_label = "System Disk"
            elif mp_norm:
                clean_label = os.path.basename(mp_norm.rstrip("/")) or mp_norm
            else:
                clean_label = os.path.basename(device) or device

        storage_kind = "external_hdd" if is_external else ("system" if is_system else "block_storage")
        can_unmount = bool(mounted and not is_system)
        can_mount = bool((not mounted) and device)

        return {
            "id": device or mp_norm,
            "device": device,
            "whole_disk": whole_disk or device,
            "mountpoint": mp_norm,
            "native_mountpoint": mountpoint,
            "label": clean_label,
            "filesystem": (filesystem or "unknown").upper() if filesystem else "UNFORMATTED",
            "total_bytes": int(total_bytes or 0),
            "used_bytes": int(used_bytes or 0),
            "free_bytes": int(free_bytes or 0),
            "total_gb": round((total_bytes or 0) / (1024 ** 3), 2),
            "used_gb": round((used_bytes or 0) / (1024 ** 3), 2),
            "free_gb": round((free_bytes or 0) / (1024 ** 3), 2),
            "total_formatted": _format_bytes(int(total_bytes or 0)),
            "used_formatted": _format_bytes(int(used_bytes or 0)),
            "free_formatted": _format_bytes(int(free_bytes or 0)),
            "percent": round(float(percent or 0.0), 1),
            "mounted": mounted,
            "writable": writable,
            "read_only": read_only,
            "is_external": is_external,
            "is_system": is_system,
            "removable": removable,
            "storage_kind": storage_kind,
            "transport": (transport or "Internal").upper() if len(transport or "") <= 5 else (transport or "Internal"),
            "model": (model or "").strip(),
            "vendor": (vendor or "").strip(),
            "uuid": (uuid or "").strip(),
            "disk_number": disk_number,
            "partition_number": partition_number,
            "can_mount": can_mount,
            "can_unmount": can_unmount,
        }

    # --- Linux Discovery ---
    @classmethod
    def _discover_linux(cls) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen_ids = set()

        lsblk = shutil.which("lsblk")
        if lsblk:
            try:
                proc = subprocess.run(
                    [
                        lsblk,
                        "-J",
                        "-b",
                        "-o",
                        "NAME,KNAME,PATH,TYPE,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINT,MOUNTPOINTS,RM,RO,TRAN,MODEL,VENDOR,HOTPLUG,PKNAME",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=6,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    parsed = json.loads(proc.stdout)
                    for disk in parsed.get("blockdevices") or []:
                        cls._walk_linux_lsblk(disk, None, results, seen_ids)
            except Exception:
                pass

        # Merge any mounted real partitions discovered by psutil not already present (e.g. NFS/CIFS/FUSE block mounts)
        try:
            for part in psutil.disk_partitions(all=False):
                fstype = (part.fstype or "").lower()
                if fstype in _LINUX_SKIP_FSTYPES:
                    continue
                if part.mountpoint.startswith(("/snap/", "/boot/efi", "/proc", "/sys", "/run/user")):
                    continue
                mp_norm = _norm_path(part.mountpoint)
                if part.device in seen_ids or any(r["mountpoint"] == mp_norm for r in results):
                    continue
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                except PermissionError:
                    continue
                is_sys = mp_norm in ("/", "/boot", "/home", "/var")
                is_ext = mp_norm.startswith(("/media/", "/run/media/", "/mnt/")) or fstype in ("ntfs", "fuseblk", "exfat", "vfat", "nfs", "nfs4", "cifs")
                results.append(
                    cls._build_entry(
                        device=part.device,
                        mountpoint=part.mountpoint,
                        label=os.path.basename(mp_norm) or mp_norm,
                        filesystem=part.fstype or "ext4",
                        total_bytes=usage.total,
                        used_bytes=usage.used,
                        free_bytes=usage.free,
                        percent=usage.percent,
                        mounted=True,
                        is_external=is_ext and not is_sys,
                        is_system=is_sys,
                        removable=is_ext,
                        read_only="ro" in (part.opts or "").split(","),
                        transport="Network" if fstype in ("nfs", "nfs4", "cifs", "smb3") else ("USB" if is_ext else "Block"),
                        model="",
                    )
                )
                seen_ids.add(part.device)
        except Exception:
            pass

        return results

    @classmethod
    def _walk_linux_lsblk(
        cls,
        node: Dict[str, Any],
        parent: Optional[Dict[str, Any]],
        results: List[Dict[str, Any]],
        seen_ids: set,
    ) -> None:
        dtype = str(node.get("type") or "").lower()
        if dtype in ("loop", "rom", "zram"):
            return

        # Inherit hardware metadata from parent physical disk
        tran = str(node.get("tran") or (parent.get("tran") if parent else "") or "").strip()
        model = str(node.get("model") or (parent.get("model") if parent else "") or "").strip()
        vendor = str(node.get("vendor") or (parent.get("vendor") if parent else "") or "").strip()
        rm = bool(node.get("rm")) or bool(parent.get("rm") if parent else False)
        hotplug = bool(node.get("hotplug")) or bool(parent.get("hotplug") if parent else False)
        whole_disk = str((parent.get("path") if parent else "") or node.get("path") or f"/dev/{node.get('name', '')}")

        children = node.get("children") or []
        fstype = str(node.get("fstype") or "").strip()
        mps_raw = node.get("mountpoints") or ([node.get("mountpoint")] if node.get("mountpoint") else [])
        mps = [str(m) for m in mps_raw if m and str(m) not in ("[SWAP]", "none")]
        mountpoint = mps[0] if mps else ""

        # Recurse into children (partitions / LVM / LUKS)
        if children:
            enriched_parent = {
                "tran": tran,
                "model": model,
                "vendor": vendor,
                "rm": rm,
                "hotplug": hotplug,
                "path": whole_disk,
            }
            for child in children:
                cls._walk_linux_lsblk(child, enriched_parent, results, seen_ids)
            # If the disk itself has no direct mountpoint/filesystem, skip the container disk node
            if not mountpoint and not fstype:
                return

        if fstype.lower() in _LINUX_SKIP_FSTYPES:
            return
        if mountpoint and mountpoint.startswith(("/boot/efi", "/snap/", "/proc", "/sys")):
            return
        # Skip tiny EFI / BIOS / MSR unmounted partitions (< 64 MB) without filesystem
        size_bytes = int(node.get("size") or 0)
        if not mountpoint and size_bytes < 64 * 1024 * 1024:
            return
        # Skip raw unpartitioned/unformatted partitions with no mountpoint and no fstype unless it's a whole external/data disk >= 1 GB
        if not mountpoint and not fstype and size_bytes < 1024 * 1024 * 1024:
            return

        dev_path = str(node.get("path") or f"/dev/{node.get('kname') or node.get('name')}")
        if dev_path in seen_ids:
            return

        used_bytes = 0
        free_bytes = 0
        percent = 0.0
        total_bytes = size_bytes
        if mountpoint and os.path.isdir(mountpoint):
            try:
                usage = psutil.disk_usage(mountpoint)
                total_bytes = usage.total or size_bytes
                used_bytes = usage.used
                free_bytes = usage.free
                percent = usage.percent
            except Exception:
                pass

        is_sys = mountpoint in ("/", "/boot", "/home", "/var", "/usr")
        is_ext = (
            rm
            or hotplug
            or tran.lower() in ("usb", "ieee1394", "mmc", "thunderbolt", "firewire")
            or mountpoint.startswith(("/media/", "/run/media/", "/mnt/"))
        ) and not is_sys

        results.append(
            cls._build_entry(
                device=dev_path,
                whole_disk=whole_disk,
                mountpoint=mountpoint,
                label=str(node.get("label") or "").strip(),
                filesystem=fstype,
                total_bytes=total_bytes,
                used_bytes=used_bytes,
                free_bytes=free_bytes,
                percent=percent,
                mounted=bool(mountpoint),
                is_external=is_ext,
                is_system=is_sys,
                removable=rm or hotplug,
                read_only=bool(node.get("ro")),
                transport=tran or ("USB" if is_ext else "Block"),
                model=model,
                vendor=vendor,
                uuid=str(node.get("uuid") or ""),
            )
        )
        seen_ids.add(dev_path)

    # --- macOS Discovery ---
    @classmethod
    def _discover_macos(cls) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen_mounts = set()
        seen_devs = set()

        diskutil = shutil.which("diskutil")
        if diskutil:
            try:
                proc = subprocess.run(
                    [diskutil, "list", "-plist"],
                    capture_output=True,
                    timeout=8,
                )
                if proc.returncode == 0 and proc.stdout:
                    plist = plistlib.loads(proc.stdout)
                    candidate_ids: List[str] = []
                    for disk in plist.get("AllDisksAndPartitions") or []:
                        for part in disk.get("Partitions") or []:
                            did = part.get("DeviceIdentifier")
                            if did:
                                candidate_ids.append(str(did))
                        for vol in disk.get("APFSVolumes") or []:
                            did = vol.get("DeviceIdentifier")
                            if did:
                                candidate_ids.append(str(did))
                        if not disk.get("Partitions") and not disk.get("APFSVolumes") and disk.get("DeviceIdentifier"):
                            candidate_ids.append(str(disk["DeviceIdentifier"]))

                    for did in candidate_ids:
                        dev_path = f"/dev/{did}"
                        if dev_path in seen_devs:
                            continue
                        try:
                            iproc = subprocess.run(
                                [diskutil, "info", "-plist", did],
                                capture_output=True,
                                timeout=4,
                            )
                            if iproc.returncode != 0 or not iproc.stdout:
                                continue
                            info = plistlib.loads(iproc.stdout)
                        except Exception:
                            continue

                        mp = str(info.get("MountPoint") or "").strip()
                        vol_name = str(info.get("VolumeName") or "").strip()
                        fs_type = str(info.get("FilesystemType") or info.get("FilesystemName") or info.get("Content") or "").strip()
                        total_size = int(info.get("TotalSize") or info.get("Size") or 0)
                        is_internal = bool(info.get("Internal", True))
                        is_removable_ext = bool(info.get("RemovableMediaOrExternalDevice", False)) or (not is_internal)
                        protocol = str(info.get("BusProtocol") or ("USB" if is_removable_ext else "Internal"))
                        media_name = str(info.get("MediaName") or info.get("IORegistryEntryName") or "")
                        whole_disk = f"/dev/{info.get('ParentWholeDisk') or did}"
                        uuid = str(info.get("VolumeUUID") or info.get("DiskUUID") or "")
                        writable_vol = bool(info.get("WritableVolume", True))
                        content = str(info.get("Content") or "")

                        # Skip macOS hidden system / recovery / EFI / container scheme entries
                        if content in ("EFI", "Apple_APFS_ISC", "Apple_APFS_Recovery", "GUID_partition_scheme", "Apple_APFS"):
                            continue
                        if vol_name.lower() in _MAC_SKIP_VOLUME_NAMES:
                            continue
                        if mp and any(mp == p or mp.startswith(p + "/") for p in _MAC_SKIP_MOUNT_PREFIXES):
                            continue
                        # Map /System/Volumes/Data to / when root is already represented
                        if mp == "/System/Volumes/Data":
                            mp = "/"
                        if mp and mp in seen_mounts:
                            continue
                        # Skip unmounted internal system partitions; keep unmounted external/data partitions with real filesystems
                        if not mp:
                            if not is_removable_ext:
                                continue
                            if not fs_type or total_size < 64 * 1024 * 1024:
                                continue

                        used_bytes = 0
                        free_bytes = 0
                        percent = 0.0
                        if mp and os.path.isdir(mp):
                            try:
                                u = psutil.disk_usage(mp)
                                total_size = u.total or total_size
                                used_bytes = u.used
                                free_bytes = u.free
                                percent = u.percent
                            except Exception:
                                pass

                        is_sys = mp == "/" or (is_internal and not mp.startswith("/Volumes/"))
                        is_ext = (is_removable_ext or mp.startswith("/Volumes/")) and not is_sys

                        results.append(
                            cls._build_entry(
                                device=dev_path,
                                whole_disk=whole_disk,
                                mountpoint=mp,
                                label=vol_name or ("Macintosh HD" if mp == "/" else did),
                                filesystem=fs_type,
                                total_bytes=total_size,
                                used_bytes=used_bytes,
                                free_bytes=free_bytes,
                                percent=percent,
                                mounted=bool(mp),
                                is_external=is_ext,
                                is_system=is_sys,
                                removable=is_removable_ext,
                                read_only=not writable_vol,
                                transport=protocol,
                                model=media_name,
                                uuid=uuid,
                            )
                        )
                        seen_devs.add(dev_path)
                        if mp:
                            seen_mounts.add(mp)
            except Exception:
                pass

        # Ensure / and any mounted /Volumes/* entries are always included (fallback if diskutil missed a mount)
        try:
            for part in psutil.disk_partitions(all=True):
                mp = part.mountpoint
                opts_list = [o.strip().lower() for o in (part.opts or "").split(",") if o.strip()]
                if "dontbrowse" in opts_list or "nobrowse" in opts_list:
                    continue
                if mp == "/System/Volumes/Data":
                    mp = "/"
                if mp in seen_mounts:
                    continue
                if any(mp == p or mp.startswith(p + "/") for p in _MAC_SKIP_MOUNT_PREFIXES):
                    continue
                if mp != "/" and not mp.startswith("/Volumes/"):
                    continue
                vol_base = os.path.basename(mp).lower()
                if vol_base in _MAC_SKIP_VOLUME_NAMES:
                    continue
                try:
                    u = psutil.disk_usage(mp)
                except Exception:
                    continue
                is_sys = mp == "/"
                is_ext = mp.startswith("/Volumes/")
                is_ro = ("ro" in opts_list) and not is_sys
                results.append(
                    cls._build_entry(
                        device=part.device,
                        mountpoint=mp,
                        label="Macintosh HD" if is_sys else os.path.basename(mp),
                        filesystem=part.fstype or "APFS",
                        total_bytes=u.total,
                        used_bytes=u.used,
                        free_bytes=u.free,
                        percent=u.percent,
                        mounted=True,
                        is_external=is_ext,
                        is_system=is_sys,
                        removable=is_ext,
                        read_only=is_ro,
                        transport="External" if is_ext else "Internal",
                        model="",
                    )
                )
                seen_mounts.add(mp)
        except Exception:
            pass

        return results

    # --- Windows Discovery ---
    @classmethod
    def _discover_windows(cls) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        seen_mounts = set()
        seen_devs = set()
        sys_drive = (os.environ.get("SystemDrive") or "C:").upper().rstrip("\\/")

        # 1. Query rich disk + partition + volume details via PowerShell CIM/Storage module
        ps_script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$disks = @{}
foreach ($d in (Get-Disk)) {
    $disks[[int]$d.Number] = @{
        Number = [int]$d.Number
        Model = [string]$d.FriendlyName
        BusType = [string]$d.BusType
        Size = [int64]$d.Size
        IsSystem = [bool]$d.IsSystem
        IsBoot = [bool]$d.IsBoot
        IsReadOnly = [bool]$d.IsReadOnly
        PartitionStyle = [string]$d.PartitionStyle
    }
}
$out = @()
foreach ($p in (Get-Partition)) {
    $d = $disks[[int]$p.DiskNumber]
    $vol = $null
    if ($p.DriveLetter) {
        $vol = Get-Volume -DriveLetter $p.DriveLetter -ErrorAction SilentlyContinue
    } else {
        $vol = $p | Get-Volume -ErrorAction SilentlyContinue
    }
    $letter = if ($p.DriveLetter) { "$($p.DriveLetter):\" } else { "" }
    $out += [PSCustomObject]@{
        DiskNumber = [int]$p.DiskNumber
        PartitionNumber = [int]$p.PartitionNumber
        DriveLetter = $letter
        Size = [int64]$p.Size
        Type = [string]$p.Type
        Guid = [string]$p.Guid
        IsSystem = [bool]($p.IsSystem -or $p.IsBoot)
        Model = if ($d) { $d.Model } else { "" }
        BusType = if ($d) { $d.BusType } else { "" }
        IsReadOnly = if ($d) { [bool]$d.IsReadOnly } else { $false }
        Label = if ($vol) { [string]$vol.FileSystemLabel } else { "" }
        FileSystem = if ($vol) { [string]$vol.FileSystem } else { "" }
        DriveType = if ($vol) { [string]$vol.DriveType } else { "" }
        VolSize = if ($vol -and $vol.Size) { [int64]$vol.Size } else { [int64]$p.Size }
        VolFree = if ($vol -and $null -ne $vol.SizeRemaining) { [int64]$vol.SizeRemaining } else { 0 }
    }
}
$out | ConvertTo-Json -Depth 4 -Compress
"""
        ps_exe = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
        if ps_exe:
            try:
                proc = subprocess.run(
                    [ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    raw = json.loads(proc.stdout.strip())
                    rows = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
                    for row in rows:
                        part_type = str(row.get("Type") or "")
                        if part_type.lower() in ("system", "reserved", "recovery"):
                            continue
                        letter = str(row.get("DriveLetter") or "").strip()
                        disk_no = int(row.get("DiskNumber") or 0)
                        part_no = int(row.get("PartitionNumber") or 0)
                        dev_id = f"\\\\.\\PhysicalDrive{disk_no}#p{part_no}"
                        bus = str(row.get("BusType") or "SATA")
                        drive_type = str(row.get("DriveType") or "")
                        fs = str(row.get("FileSystem") or "")
                        total_bytes = int(row.get("VolSize") or row.get("Size") or 0)
                        free_bytes = int(row.get("VolFree") or 0)

                        # Skip tiny hidden unmounted partitions (< 100 MB)
                        if not letter and total_bytes < 100 * 1024 * 1024:
                            continue

                        used_bytes = max(0, total_bytes - free_bytes) if letter else 0
                        percent = round((used_bytes / total_bytes) * 100.0, 1) if (letter and total_bytes > 0) else 0.0
                        if letter and os.path.isdir(letter):
                            try:
                                u = psutil.disk_usage(letter)
                                total_bytes = u.total
                                used_bytes = u.used
                                free_bytes = u.free
                                percent = u.percent
                            except Exception:
                                pass

                        letter_prefix = letter[:2].upper() if letter else ""
                        is_sys = bool(row.get("IsSystem")) or (letter_prefix == sys_drive)
                        is_ext = (
                            bus.upper() in ("USB", "SD", "MMC", "1394", "THUNDERBOLT")
                            or drive_type.lower() == "removable"
                        ) and not is_sys

                        label = str(row.get("Label") or "").strip()
                        if not label:
                            if is_sys:
                                label = f"Local Disk ({letter_prefix})" if letter_prefix else "System Disk"
                            elif letter_prefix:
                                label = f"{'External Drive' if is_ext else 'Volume'} ({letter_prefix})"
                            else:
                                label = f"Disk {disk_no} Partition {part_no}"

                        results.append(
                            cls._build_entry(
                                device=dev_id,
                                whole_disk=f"\\\\.\\PhysicalDrive{disk_no}",
                                mountpoint=letter,
                                label=label,
                                filesystem=fs,
                                total_bytes=total_bytes,
                                used_bytes=used_bytes,
                                free_bytes=free_bytes,
                                percent=percent,
                                mounted=bool(letter),
                                is_external=is_ext,
                                is_system=is_sys,
                                removable=is_ext or drive_type.lower() == "removable",
                                read_only=bool(row.get("IsReadOnly")),
                                transport=bus,
                                model=str(row.get("Model") or ""),
                                uuid=str(row.get("Guid") or ""),
                                disk_number=disk_no,
                                partition_number=part_no,
                            )
                        )
                        seen_devs.add(dev_id)
                        if letter:
                            seen_mounts.add(_norm_path(letter).lower())
            except Exception:
                pass

        # 2. Fallback / supplement with psutil.disk_partitions + Win32 GetDriveTypeW (catches mapped/USB drives even without PS)
        try:
            import ctypes

            kernel32 = getattr(ctypes, "windll", None)
            get_drive_type = kernel32.kernel32.GetDriveTypeW if kernel32 else None
        except Exception:
            get_drive_type = None

        try:
            for part in psutil.disk_partitions(all=False):
                mp = part.mountpoint
                mp_norm = _norm_path(mp).lower()
                if mp_norm in seen_mounts:
                    continue
                if "cdrom" in (part.opts or "").lower():
                    continue
                try:
                    u = psutil.disk_usage(mp)
                except Exception:
                    continue
                dtype_code = get_drive_type(mp) if get_drive_type else 3
                letter_prefix = mp[:2].upper()
                is_sys = letter_prefix == sys_drive
                is_rem = dtype_code == 2  # DRIVE_REMOVABLE
                is_net = dtype_code == 4  # DRIVE_REMOTE
                is_ext = (is_rem or is_net) and not is_sys
                transport = "Network" if is_net else ("USB" if is_rem else "Local")
                results.append(
                    cls._build_entry(
                        device=part.device,
                        mountpoint=mp,
                        label=f"Local Disk ({letter_prefix})" if is_sys else f"{'Removable' if is_rem else 'Drive'} ({letter_prefix})",
                        filesystem=part.fstype or "NTFS",
                        total_bytes=u.total,
                        used_bytes=u.used,
                        free_bytes=u.free,
                        percent=u.percent,
                        mounted=True,
                        is_external=is_ext,
                        is_system=is_sys,
                        removable=is_rem,
                        read_only="ro" in (part.opts or "").split(","),
                        transport=transport,
                        model="",
                    )
                )
                seen_mounts.add(mp_norm)
        except Exception:
            pass

        return results

    # ------------------------------------------------------------------
    # Mount / Unmount / Prepare CrossPanel Layout Operations
    # ------------------------------------------------------------------

    @classmethod
    def mount_device(
        cls,
        device: str,
        mountpoint: Optional[str] = None,
        disk_number: Optional[int] = None,
        partition_number: Optional[int] = None,
    ) -> Dict[str, Any]:
        os_key = cls.get_os_key()
        dev = (device or "").strip()
        if not dev and disk_number is None:
            return {"success": False, "message": "Block device path or disk number is required."}

        if os_key == "mac":
            diskutil = shutil.which("diskutil")
            if not diskutil:
                return {"success": False, "message": "diskutil is not available on this macOS host."}
            proc = subprocess.run([diskutil, "mount", dev], capture_output=True, text=True, timeout=20)
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"success": True, "message": out or f"Mounted {dev} successfully.", "output": out}
            return {"success": False, "message": out or f"Failed to mount {dev}.", "output": out}

        if os_key == "windows":
            # Parse PhysicalDriveX#pY if disk_number / partition_number not explicitly provided
            m = re.match(r"^\\\\\.\\PhysicalDrive(\d+)#p(\d+)$", dev, re.IGNORECASE)
            dno = disk_number if disk_number is not None else (int(m.group(1)) if m else None)
            pno = partition_number if partition_number is not None else (int(m.group(2)) if m else None)
            if dno is None or pno is None:
                return {"success": False, "message": "Specify disk_number and partition_number to assign a drive letter on Windows."}
            ps_exe = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
            if not ps_exe:
                return {"success": False, "message": "PowerShell is required to mount partitions on Windows."}
            if mountpoint and re.match(r"^[A-Za-z]:?$", mountpoint.strip()):
                letter = mountpoint.strip()[0].upper()
                cmd_str = f"Set-Partition -DiskNumber {dno} -PartitionNumber {pno} -NewDriveLetter '{letter}'"
            else:
                cmd_str = f"Add-PartitionAccessPath -DiskNumber {dno} -PartitionNumber {pno} -AssignDriveLetter"
            proc = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", cmd_str], capture_output=True, text=True, timeout=20)
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"success": True, "message": f"Mounted Disk {dno} Partition {pno}.", "output": out}
            return {
                "success": False,
                "requires_terminal": "Access" in out or "permission" in out.lower() or "denied" in out.lower(),
                "command": f'powershell -Command "{cmd_str}"',
                "message": out or "Failed to mount partition (may require Administrator privileges).",
                "output": out,
            }

        # Linux: prefer udisksctl (works without sudo for external/USB block devices!)
        udisksctl = shutil.which("udisksctl")
        if udisksctl and not mountpoint:
            proc = subprocess.run([udisksctl, "mount", "-b", dev], capture_output=True, text=True, timeout=20)
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"success": True, "message": out or f"Mounted {dev}.", "output": out}

        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", os.path.basename(dev)) or "volume"
        target_mp = (mountpoint or "").strip() or f"/mnt/crosspanel/{safe_name}"
        try:
            os.makedirs(target_mp, exist_ok=True)
        except PermissionError:
            cmd_hint = f"sudo mkdir -p {target_mp} && sudo mount {dev} {target_mp}"
            return {
                "success": False,
                "requires_terminal": True,
                "command": cmd_hint,
                "message": f"Root privileges are required to mount {dev} at {target_mp}.",
            }
        proc = subprocess.run(["mount", dev, target_mp], capture_output=True, text=True, timeout=20)
        out = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0:
            return {"success": True, "mountpoint": _norm_path(target_mp), "message": f"Mounted {dev} at {target_mp}.", "output": out}
        cmd_hint = f"sudo mkdir -p {target_mp} && sudo mount {dev} {target_mp}"
        return {
            "success": False,
            "requires_terminal": True,
            "command": cmd_hint,
            "message": out or f"Failed to mount {dev} at {target_mp}.",
            "output": out,
        }

    @classmethod
    def unmount_device(
        cls,
        device: str,
        mountpoint: Optional[str] = None,
        eject: bool = False,
    ) -> Dict[str, Any]:
        os_key = cls.get_os_key()
        dev = (device or "").strip()
        mp = (mountpoint or "").strip()

        # Safety guard: never unmount system root drive
        norm_mp = _norm_path(mp)
        sys_drive = (os.environ.get("SystemDrive") or "C:").upper().rstrip("\\/") + "/"
        if norm_mp in ("/", "/boot", "/home") or (os_key == "windows" and norm_mp.upper() == sys_drive):
            return {"success": False, "message": "Refusing to unmount the operating system root drive."}

        if os_key == "mac":
            diskutil = shutil.which("diskutil")
            if not diskutil:
                return {"success": False, "message": "diskutil is not available."}
            verb = "eject" if eject else "unmount"
            target = dev or mp
            proc = subprocess.run([diskutil, verb, target], capture_output=True, text=True, timeout=20)
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"success": True, "message": out or f"{verb.title()}ed {target}.", "output": out}
            return {"success": False, "message": out or f"Failed to {verb} {target}.", "output": out}

        if os_key == "windows":
            letter = norm_mp[:2].upper() if re.match(r"^[A-Za-z]:", norm_mp) else ""
            if not letter:
                return {"success": False, "message": "Drive letter mountpoint is required on Windows."}
            ps_exe = shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")
            if not ps_exe:
                return {"success": False, "message": "PowerShell is required to eject drives on Windows."}
            # Safe USB eject via Windows Shell.Application
            ps_cmd = (
                f"$driveEject = New-Object -comObject Shell.Application; "
                f"$item = $driveEject.Namespace(17).ParseName('{letter}'); "
                f"if ($item) {{ $item.InvokeVerb('Eject'); Write-Output 'Ejected {letter}' }} "
                f"else {{ throw 'Drive {letter} not found' }}"
            )
            proc = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_cmd], capture_output=True, text=True, timeout=20)
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"success": True, "message": f"Safely ejected {letter}.", "output": out}
            return {"success": False, "message": out or f"Could not eject {letter}.", "output": out}

        # Linux
        udisksctl = shutil.which("udisksctl")
        if udisksctl and dev:
            proc = subprocess.run([udisksctl, "unmount", "-b", dev], capture_output=True, text=True, timeout=20)
            out = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode == 0:
                return {"success": True, "message": out or f"Unmounted {dev}.", "output": out}
        target = mp or dev
        proc = subprocess.run(["umount", target], capture_output=True, text=True, timeout=20)
        out = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0:
            return {"success": True, "message": f"Unmounted {target}.", "output": out}
        return {
            "success": False,
            "requires_terminal": True,
            "command": f"sudo umount {target}",
            "message": out or f"Failed to unmount {target}.",
            "output": out,
        }

    @classmethod
    def prepare_drive_layout(
        cls,
        mountpoint: str,
        folder_name: str = "CrossPanel",
    ) -> Dict[str, Any]:
        """Initialize CrossPanel/{software,websites,projects,backups} on a real mounted drive."""
        mp = (mountpoint or "").strip()
        if not mp:
            raise ValueError("Mountpoint is required.")
        safe_folder = re.sub(r"[^a-zA-Z0-9._-]+", "", (folder_name or "CrossPanel").strip()) or "CrossPanel"
        base = cls.ensure_directory_writable(os.path.join(mp, safe_folder), create=True)
        created: Dict[str, str] = {"root": base}
        for sub in ("software", "websites", "projects", "backups"):
            created[sub] = cls.ensure_directory_writable(os.path.join(base, sub), create=True)
        return {
            "success": True,
            "mountpoint": _norm_path(mp),
            "paths": created,
            "message": f"Prepared CrossPanel storage folders at {base}.",
        }
