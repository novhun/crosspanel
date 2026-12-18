"""
Cross-OS RAID Management Service (Software RAID + Hardware RAID Controllers).

Software RAID engines (auto-selected by host OS):
  - Linux   : mdadm (md RAID 0 / 1 / 5 / 6 / 10) via sysfs + mdadm CLI
  - macOS   : AppleRAID via `diskutil appleRAID` (mirror / stripe / concat)
  - Windows : Storage Spaces via PowerShell (simple / mirror / parity)

Hardware RAID controllers (detected when the vendor CLI is installed):
  - Broadcom / LSI MegaRAID & Dell PERC : storcli / storcli64 / perccli / perccli64 (JSON output)
  - HPE Smart Array                     : ssacli / hpssacli
  - Microchip / Adaptec                 : arcconf

Read operations never need root where the OS allows it (sysfs, diskutil list, Get-*).
Destructive operations are validated against a fresh scan (devices must be free,
drives must be unconfigured) and require an explicit `confirm` token. When CrossPanel
is not running with root / Administrator rights, the exact command is returned with
`requires_terminal=True` instead of being executed.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple

import psutil

# ----------------------------------------------------------------------
# Shared helpers
# ----------------------------------------------------------------------

_LINUX_DEV_RE = re.compile(r"^/dev/[A-Za-z0-9][A-Za-z0-9/_.:-]{0,95}$")
_MAC_DEV_RE = re.compile(r"^disk\d+(s\d+)?$")
_WIN_ID_RE = re.compile(r"^[A-Za-z0-9{}:._\-\\]{1,160}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
_MD_NAME_RE = re.compile(r"^md\d{1,3}$")
_STORCLI_PD_RE = re.compile(r"^(\d{1,4}):(\d{1,4})$")
_SSACLI_PD_RE = re.compile(r"^[0-9A-Za-z]{1,4}:\d{1,3}:\d{1,3}$")
_ARCCONF_PD_RE = re.compile(r"^(\d{1,3}),(\d{1,4})$")
_VD_RE = re.compile(r"^\d{1,4}$")
_ARRAY_LETTER_RE = re.compile(r"^[A-Z]{1,3}$")

_IN_USE_FSTYPES = {"linux_raid_member", "LVM2_member", "crypto_LUKS", "swap", "zfs_member", "bcache"}
_SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/usr", "/var", "/home", "[SWAP]"}


def _format_bytes(num_bytes: Any) -> str:
    try:
        val = float(max(0, int(num_bytes or 0)))
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if val < 1024.0 or unit == "PB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return "0 B"


def _run(cmd: List[str], timeout: int = 30) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{cmd[0]} not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{os.path.basename(cmd[0])} timed out after {timeout}s"
    except Exception as exc:  # pragma: no cover - defensive
        return 1, "", str(exc)


def _read(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except Exception:
        return ""


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return default


def _parse_size_to_bytes(text: str) -> int:
    """Parse '930.390 GB', '600 GB', '952308 MB', '1.8 TB' into bytes."""
    m = re.search(r"([\d.]+)\s*(B|KB|MB|GB|TB|PB|KiB|MiB|GiB|TiB)\b", text or "", re.IGNORECASE)
    if not m:
        return 0
    num = float(m.group(1))
    unit = m.group(2).upper().replace("I", "")
    mult = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4, "PB": 1024**5}.get(unit, 1)
    return int(num * mult)


def _os_key() -> str:
    s = platform.system().lower()
    if s.startswith("win"):
        return "windows"
    if s == "darwin":
        return "mac"
    return "linux"


def _is_privileged() -> bool:
    if os.name == "nt":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        except Exception:
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:  # pragma: no cover
        return False


def _powershell() -> Optional[str]:
    return shutil.which("powershell.exe") or shutil.which("powershell") or shutil.which("pwsh")


def _ps_quote(val: str) -> str:
    return "'" + str(val).replace("'", "''") + "'"


def _shell_hint(cmds: List[List[str]]) -> str:
    return " && ".join("sudo " + shlex.join(c) for c in cmds)


def _execute(
    cmds: List[List[str]],
    success_message: str,
    hint: Optional[str] = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    """Run commands in order (POSIX / vendor CLIs). Returns requires_terminal when not privileged."""
    hint = hint or _shell_hint(cmds)
    if not _is_privileged():
        return {
            "success": False,
            "requires_terminal": True,
            "command": hint if os.name != "nt" else " ; ".join(shlex.join(c) for c in cmds),
            "message": "Root / Administrator privileges are required for RAID changes. Run the command below, then rescan.",
        }
    outputs: List[str] = []
    for cmd in cmds:
        code, out, err = _run(cmd, timeout=timeout)
        text = (out + ("\n" + err if err else "")).strip()
        if text:
            outputs.append(f"$ {shlex.join(cmd)}\n{text}")
        if code != 0:
            return {
                "success": False,
                "message": (err or out or f"Command failed: {shlex.join(cmd)}").strip()[:600],
                "output": "\n\n".join(outputs),
                "command": hint,
            }
    return {"success": True, "message": success_message, "output": "\n\n".join(outputs)}


def _execute_powershell(script: str, success_message: str, timeout: int = 300) -> Dict[str, Any]:
    ps = _powershell()
    if not ps:
        return {"success": False, "message": "PowerShell is required for Storage Spaces management."}
    if not _is_privileged():
        return {
            "success": False,
            "requires_terminal": True,
            "command": script,
            "message": "Administrator rights are required. Run this in an elevated PowerShell window, then rescan.",
        }
    code, out, err = _run([ps, "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script], timeout=timeout)
    text = (out + ("\n" + err if err else "")).strip()
    if code == 0:
        return {"success": True, "message": success_message, "output": text}
    return {"success": False, "message": (err or out or "PowerShell command failed.").strip()[:600], "output": text, "command": script}


# ----------------------------------------------------------------------
# Level catalogs
# ----------------------------------------------------------------------

_LEVELS: Dict[str, List[Dict[str, Any]]] = {
    "mdadm": [
        {"id": "raid0", "label": "RAID 0 (Stripe)", "min_devices": 2, "redundancy": 0, "description": "Maximum speed and capacity, no redundancy. One failed disk loses all data."},
        {"id": "raid1", "label": "RAID 1 (Mirror)", "min_devices": 2, "redundancy": 1, "description": "Every disk holds a full copy. Survives all but one disk failing."},
        {"id": "raid5", "label": "RAID 5 (Parity)", "min_devices": 3, "redundancy": 1, "description": "Striping with single parity. Survives one disk failure."},
        {"id": "raid6", "label": "RAID 6 (Dual Parity)", "min_devices": 4, "redundancy": 2, "description": "Striping with dual parity. Survives two disk failures."},
        {"id": "raid10", "label": "RAID 10 (Mirror + Stripe)", "min_devices": 4, "redundancy": 1, "description": "Striped mirrors. Fast with redundancy; survives one disk per mirror."},
    ],
    "appleraid": [
        {"id": "mirror", "label": "Mirror (RAID 1)", "min_devices": 2, "redundancy": 1, "description": "Every disk holds a full copy of the data."},
        {"id": "stripe", "label": "Stripe (RAID 0)", "min_devices": 2, "redundancy": 0, "description": "Faster and larger, no redundancy."},
        {"id": "concat", "label": "Concatenated (JBOD)", "min_devices": 2, "redundancy": 0, "description": "Disks are joined end-to-end into one large volume."},
    ],
    "storage_spaces": [
        {"id": "simple", "label": "Simple (RAID 0)", "min_devices": 1, "redundancy": 0, "description": "Striped across disks, no resiliency."},
        {"id": "mirror", "label": "Two-way Mirror (RAID 1)", "min_devices": 2, "redundancy": 1, "description": "Two copies of every block."},
        {"id": "parity", "label": "Parity (RAID 5)", "min_devices": 3, "redundancy": 1, "description": "Single parity, capacity-efficient."},
    ],
}

_HW_LEVELS = {
    "storcli": ["raid0", "raid1", "raid5", "raid6", "raid10", "raid50", "raid60"],
    "ssacli": ["raid0", "raid1", "raid5", "raid6", "raid10"],
    "arcconf": ["raid0", "raid1", "raid5", "raid6", "raid10"],
}

_HW_ACTIONS = {
    "storcli": ["create_vd", "delete_vd", "hotspare_add", "hotspare_remove", "locate_start", "locate_stop", "consistency_check"],
    "ssacli": ["create_vd", "delete_vd", "hotspare_add", "hotspare_remove", "locate_start", "locate_stop"],
    "arcconf": ["create_vd", "delete_vd", "hotspare_add", "hotspare_remove", "locate_start", "locate_stop", "consistency_check"],
}

_STORCLI_PD_STATES = {
    "Onln": "Online", "UGood": "Unconfigured Good", "UBad": "Unconfigured Bad", "Offln": "Offline",
    "Rbld": "Rebuilding", "GHS": "Global Hot Spare", "DHS": "Dedicated Hot Spare", "JBOD": "JBOD",
    "Msng": "Missing", "Cpybck": "Copyback", "UGUnsp": "Unsupported", "UGShld": "Shielded",
}
_STORCLI_VD_STATES = {
    "Optl": "Optimal", "Dgrd": "Degraded", "Pdgd": "Partially Degraded", "OfLn": "Offline",
    "Rec": "Recovery", "Cac": "CacheCade", "Rbld": "Rebuilding",
}


# ----------------------------------------------------------------------
# Parsers (pure functions, unit-tested)
# ----------------------------------------------------------------------


def parse_storcli_json(raw: str) -> List[Dict[str, Any]]:
    """Parse `storcli /call show all J` output into controller dicts."""
    try:
        data = json.loads(raw)
    except Exception:
        return []
    controllers: List[Dict[str, Any]] = []
    for entry in data.get("Controllers", []) or []:
        status = entry.get("Command Status", {}) or {}
        resp = entry.get("Response Data", {}) or {}
        if status.get("Status") != "Success" or not isinstance(resp, dict):
            continue
        basics = resp.get("Basics", {}) or {}
        version = resp.get("Version", {}) or {}
        cstat = resp.get("Status", {}) or {}
        if "Controller" not in basics and "Controller" not in status:
            continue
        idx = _to_int(basics.get("Controller", status.get("Controller", 0)))

        vds = []
        for vd in resp.get("VD LIST", []) or []:
            dg_vd = str(vd.get("DG/VD", ""))
            vd_no = dg_vd.split("/")[-1] if "/" in dg_vd else dg_vd
            raw_state = str(vd.get("State", ""))
            vds.append(
                {
                    "id": vd_no,
                    "group": dg_vd.split("/")[0] if "/" in dg_vd else "",
                    "name": str(vd.get("Name", "") or f"VD {vd_no}"),
                    "level": str(vd.get("TYPE", "")).lower(),
                    "state": _STORCLI_VD_STATES.get(raw_state, raw_state),
                    "healthy": raw_state == "Optl",
                    "size_formatted": str(vd.get("Size", "")),
                    "size_bytes": _parse_size_to_bytes(str(vd.get("Size", ""))),
                    "cache": str(vd.get("Cache", vd.get("Cac", ""))),
                    "access": str(vd.get("Access", "")),
                }
            )

        pds = []
        for pd in resp.get("PD LIST", []) or []:
            eid_slt = str(pd.get("EID:Slt", ""))
            raw_state = str(pd.get("State", "")).strip()
            pds.append(
                {
                    "id": eid_slt,
                    "slot": eid_slt,
                    "state": _STORCLI_PD_STATES.get(raw_state, raw_state),
                    "raw_state": raw_state,
                    "group": str(pd.get("DG", "")).strip("-") or "",
                    "size_formatted": str(pd.get("Size", "")),
                    "size_bytes": _parse_size_to_bytes(str(pd.get("Size", ""))),
                    "interface": str(pd.get("Intf", "")),
                    "media": str(pd.get("Med", "")),
                    "model": str(pd.get("Model", "")).strip(),
                    "unconfigured": raw_state == "UGood",
                    "hot_spare": raw_state in ("GHS", "DHS"),
                    "failed": raw_state in ("UBad", "Offln", "Msng"),
                    "rebuilding": raw_state == "Rbld",
                }
            )

        battery = None
        for key in ("BBU_Info", "Cachevault_Info"):
            info = resp.get(key)
            if isinstance(info, list) and info:
                battery = {"type": "CacheVault" if "Cache" in key else "BBU", "model": str(info[0].get("Model", "")), "state": str(info[0].get("State", ""))}
                break

        controllers.append(
            {
                "index": idx,
                "model": str(basics.get("Model", "MegaRAID Controller")),
                "serial": str(basics.get("Serial Number", "")),
                "firmware": str(version.get("Firmware Version", version.get("Firmware Package Build", ""))),
                "driver": str(version.get("Driver Name", "")),
                "status": str(cstat.get("Controller Status", "Unknown")),
                "battery": battery,
                "virtual_drives": vds,
                "physical_drives": pds,
            }
        )
    return controllers


_SSA_CTRL_RE = re.compile(r"^(?P<model>.+?)\s+in\s+Slot\s+(?P<slot>\d+)(?:\s*\((?P<tag>[^)]*)\))?(?:\s*\(sn:\s*(?P<sn>[^)]+)\))?", re.IGNORECASE)
_SSA_ARRAY_RE = re.compile(r"^Array\s+(?P<arr>[A-Z]+)\b")
_SSA_LD_RE = re.compile(r"^logicaldrive\s+(?P<id>\d+)\s+\((?P<body>[^)]*)\)", re.IGNORECASE)
_SSA_PD_RE = re.compile(r"^physicaldrive\s+(?P<id>\S+)\s+\((?P<body>[^)]*)\)", re.IGNORECASE)


def parse_ssacli_config(raw: str) -> List[Dict[str, Any]]:
    """Parse `ssacli ctrl all show config` text output."""
    controllers: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    array = ""
    for line in (raw or "").splitlines():
        s = line.strip()
        if not s:
            continue
        m = _SSA_CTRL_RE.match(s)
        if m and not s.lower().startswith(("logicaldrive", "physicaldrive", "array")):
            cur = {
                "index": int(m.group("slot")),
                "model": m.group("model").strip(),
                "serial": (m.group("sn") or "").strip(),
                "firmware": "",
                "driver": "",
                "status": "OK",
                "battery": None,
                "virtual_drives": [],
                "physical_drives": [],
                "arrays": [],
            }
            controllers.append(cur)
            array = ""
            continue
        if cur is None:
            continue
        m = _SSA_ARRAY_RE.match(s)
        if m:
            array = m.group("arr")
            if array not in cur["arrays"]:
                cur["arrays"].append(array)
            continue
        if s.lower().startswith("unassigned"):
            array = ""
            continue
        m = _SSA_LD_RE.match(s)
        if m:
            parts = [p.strip() for p in m.group("body").split(",")]
            size = parts[0] if parts else ""
            level = parts[1] if len(parts) > 1 else ""
            state = ", ".join(parts[2:]) if len(parts) > 2 else ""
            cur["virtual_drives"].append(
                {
                    "id": m.group("id"),
                    "group": array,
                    "name": f"Logical Drive {m.group('id')}",
                    "level": level.lower().replace(" ", "").replace("1+0", "10"),
                    "state": state or "Unknown",
                    "healthy": state.upper().startswith("OK"),
                    "size_formatted": size,
                    "size_bytes": _parse_size_to_bytes(size),
                    "cache": "",
                    "access": "",
                }
            )
            continue
        m = _SSA_PD_RE.match(s)
        if m:
            parts = [p.strip() for p in m.group("body").split(",")]
            # port 1I:box 1:bay 1, SAS HDD, 600 GB, OK[, spare]
            iface_media = parts[1] if len(parts) > 1 else ""
            size = parts[2] if len(parts) > 2 else ""
            state = parts[3] if len(parts) > 3 else ""
            is_spare = any(p.lower() == "spare" for p in parts[4:])
            iface, _, media = iface_media.partition(" ")
            cur["physical_drives"].append(
                {
                    "id": m.group("id"),
                    "slot": m.group("id"),
                    "state": "Hot Spare" if is_spare else (state if array else f"Unassigned ({state})" if state else "Unassigned"),
                    "raw_state": state,
                    "group": array,
                    "size_formatted": size,
                    "size_bytes": _parse_size_to_bytes(size),
                    "interface": iface,
                    "media": media,
                    "model": "",
                    "unconfigured": not array and not is_spare and state.upper().startswith("OK"),
                    "hot_spare": is_spare,
                    "failed": state.lower() in ("failed", "predictive failure"),
                    "rebuilding": "rebuild" in state.lower(),
                }
            )
    return controllers


def parse_ssacli_status(raw: str, controllers: List[Dict[str, Any]]) -> None:
    """Merge `ssacli ctrl all show status` (Controller Status / Battery) into parsed controllers."""
    by_slot = {c["index"]: c for c in controllers}
    cur = None
    for line in (raw or "").splitlines():
        s = line.strip()
        m = _SSA_CTRL_RE.match(s)
        if m:
            cur = by_slot.get(int(m.group("slot")))
            continue
        if cur is None or ":" not in s:
            continue
        key, _, val = s.partition(":")
        key, val = key.strip().lower(), val.strip()
        if key == "controller status":
            cur["status"] = val
        elif key in ("battery/capacitor status", "battery status"):
            cur["battery"] = {"type": "Battery/Capacitor", "model": "", "state": val}


def parse_arcconf_config(raw: str, index: int) -> Dict[str, Any]:
    """Parse `arcconf getconfig N al` text output for one controller."""
    ctrl: Dict[str, Any] = {
        "index": index,
        "model": "Adaptec RAID Controller",
        "serial": "",
        "firmware": "",
        "driver": "",
        "status": "Unknown",
        "battery": None,
        "virtual_drives": [],
        "physical_drives": [],
    }
    section = "controller"
    cur: Optional[Dict[str, Any]] = None
    for line in (raw or "").splitlines():
        s = line.strip()
        if not s or set(s) <= {"-", "="}:
            continue
        m = re.match(r"^Logical (?:Device|drive) number\s+(\d+)", s, re.IGNORECASE)
        if m:
            section = "ld"
            cur = {"id": m.group(1), "group": "", "name": f"Logical Device {m.group(1)}", "level": "", "state": "Unknown",
                   "healthy": False, "size_formatted": "", "size_bytes": 0, "cache": "", "access": ""}
            ctrl["virtual_drives"].append(cur)
            continue
        m = re.match(r"^Device #(\d+)", s)
        if m:
            section = "pd"
            cur = {"id": "", "slot": "", "state": "Unknown", "raw_state": "", "group": "", "size_formatted": "", "size_bytes": 0,
                   "interface": "", "media": "", "model": "", "unconfigured": False, "hot_spare": False, "failed": False,
                   "rebuilding": False, "_device_no": m.group(1), "_is_disk": True}
            ctrl["physical_drives"].append(cur)
            continue
        if re.match(r"^Device is (?:an? )?(.+)", s) and section == "pd" and cur is not None:
            cur["_is_disk"] = "hard drive" in s.lower() or "solid state" in s.lower() or "ssd" in s.lower()
            continue
        if ":" not in s:
            continue
        key, _, val = s.partition(":")
        key, val = key.strip().lower(), val.strip()
        if section == "controller":
            if key == "controller status":
                ctrl["status"] = val
            elif key == "controller model":
                ctrl["model"] = val
            elif key == "controller serial number":
                ctrl["serial"] = val
            elif key == "firmware":
                ctrl["firmware"] = val
            elif key == "driver":
                ctrl["driver"] = val
            elif key == "status" and "battery" in s.lower():
                ctrl["battery"] = {"type": "Battery", "model": "", "state": val}
        elif section == "ld" and cur is not None:
            if key in ("logical device name", "logical drive name"):
                cur["name"] = val or cur["name"]
            elif key == "raid level":
                cur["level"] = f"raid{val.replace(' ', '')}" if val and not val.lower().startswith("raid") else val.lower()
            elif key in ("status of logical device", "status of logical drive"):
                cur["state"] = val
                cur["healthy"] = val.lower() == "optimal"
            elif key == "size":
                cur["size_formatted"] = val
                cur["size_bytes"] = _parse_size_to_bytes(val)
        elif section == "pd" and cur is not None:
            if key == "state":
                cur["state"] = val
                cur["raw_state"] = val
                low = val.lower()
                cur["unconfigured"] = low == "ready"
                cur["hot_spare"] = "hot spare" in low
                cur["failed"] = low in ("failed", "offline", "missing")
                cur["rebuilding"] = "rebuild" in low
            elif key.startswith("reported channel,device"):
                mm = re.search(r":\s*(\d+),(\d+)", s)
                if mm:
                    cur["id"] = f"{mm.group(1)},{mm.group(2)}"
                    cur["slot"] = cur["id"]
            elif key == "model":
                cur["model"] = f"{cur.get('_vendor', '')} {val}".strip()
            elif key == "vendor" and val:
                cur["_vendor"] = val
                cur["model"] = f"{val} {cur['model']}".strip()
            elif key in ("total size", "size"):
                cur["size_formatted"] = val
                cur["size_bytes"] = _parse_size_to_bytes(val)
            elif key in ("transfer speed", "interface type"):
                cur["interface"] = val.split()[0] if val else ""
            elif key == "ssd":
                cur["media"] = "SSD" if val.lower().startswith("yes") else "HDD"
    ctrl["physical_drives"] = [
        {k: v for k, v in pd.items() if not k.startswith("_")}
        for pd in ctrl["physical_drives"]
        if pd.get("_is_disk", True) and pd.get("id")
    ]
    return ctrl


_MAC_MEMBER_RE = re.compile(
    r"^\s*(?P<idx>\d+|-)\s+(?P<dev>disk\d+(?:s\d+)?)\s+(?P<uuid>[0-9A-Fa-f-]{36})\s+(?P<status>[A-Za-z]+(?:\s+\d+%)?(?:\s+[A-Za-z]+)?)\s+(?P<size>.*)$"
)


def parse_mac_appleraid_list(raw: str) -> List[Dict[str, Any]]:
    """Parse `diskutil appleRAID list` text output."""
    sets: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    for line in (raw or "").splitlines():
        s = line.rstrip()
        m = re.match(r"^Name:\s+(.*)$", s.strip())
        if m:
            cur = {"name": m.group(1).strip(), "uuid": "", "level": "", "state": "", "size_bytes": 0, "device": "", "members": [], "rebuild": ""}
            sets.append(cur)
            continue
        if cur is None:
            continue
        stripped = s.strip()
        for key, field in (("Unique ID:", "uuid"), ("Type:", "level"), ("Status:", "state"), ("Device Node:", "device"), ("Rebuild:", "rebuild")):
            if stripped.startswith(key):
                cur[field] = stripped[len(key):].strip()
                break
        else:
            if stripped.startswith("Size:"):
                mm = re.search(r"\((\d+)\s+Bytes\)", stripped)
                cur["size_bytes"] = int(mm.group(1)) if mm else _parse_size_to_bytes(stripped)
                continue
            mm = _MAC_MEMBER_RE.match(s)
            if mm:
                status = mm.group("status").strip()
                size_txt = mm.group("size").strip()
                bm = re.search(r"\((\d+)\s+Bytes\)", size_txt)
                cur["members"].append(
                    {
                        "device": mm.group("dev"),
                        "uuid": mm.group("uuid"),
                        "state": status,
                        "role": "spare" if mm.group("idx") == "-" or "spare" in status.lower() else "active",
                        "size_bytes": int(bm.group(1)) if bm else _parse_size_to_bytes(size_txt),
                    }
                )
    return sets


# ----------------------------------------------------------------------
# Service
# ----------------------------------------------------------------------


class RaidService:
    """Unified software + hardware RAID manager for Linux, macOS and Windows."""

    # ------------------------------------------------------------------
    # Overview
    # ------------------------------------------------------------------

    @classmethod
    def overview(cls) -> Dict[str, Any]:
        os_key = _os_key()
        warnings: List[str] = []
        try:
            software = cls._software_overview(os_key)
        except Exception as exc:  # pragma: no cover - defensive
            software = cls._software_stub(os_key)
            warnings.append(f"Software RAID scan failed: {exc}")

        controllers: List[Dict[str, Any]] = []
        tools = cls._hw_tools()
        for tool, exe in tools.items():
            if not exe:
                continue
            try:
                controllers.extend(cls._scan_controllers(tool, exe))
            except Exception as exc:  # pragma: no cover - defensive
                warnings.append(f"{tool} scan failed: {exc}")

        detected = cls._pci_raid_controllers(os_key)
        managed_vendors = {c["vendor_key"] for c in controllers}
        unmanaged = [d for d in detected if d["vendor_key"] not in managed_vendors]

        arrays = software.get("arrays", [])
        degraded = sum(1 for a in arrays if a.get("degraded"))
        degraded += sum(1 for c in controllers for vd in c["virtual_drives"] if not vd.get("healthy"))
        return {
            "host_os": os_key,
            "privileged": _is_privileged(),
            "software": software,
            "controllers": controllers,
            "unmanaged_controllers": unmanaged,
            "tools": {k: bool(v) for k, v in tools.items()},
            "summary": {
                "software_arrays": len(arrays),
                "hardware_controllers": len(controllers),
                "virtual_drives": sum(len(c["virtual_drives"]) for c in controllers),
                "degraded": degraded,
                "available_disks": sum(1 for d in software.get("candidates", []) if d.get("available")),
            },
            "warnings": warnings,
        }

    @classmethod
    def _software_stub(cls, os_key: str) -> Dict[str, Any]:
        engine = {"linux": "mdadm", "mac": "appleraid", "windows": "storage_spaces"}[os_key]
        return {"engine": engine, "engine_label": engine, "available": False, "install_hint": "", "levels": _LEVELS[engine],
                "actions": [], "filesystems": [], "arrays": [], "candidates": []}

    @classmethod
    def _software_overview(cls, os_key: str) -> Dict[str, Any]:
        if os_key == "linux":
            return cls._linux_overview()
        if os_key == "mac":
            return cls._mac_overview()
        return cls._windows_overview()

    # ------------------------------------------------------------------
    # Linux mdadm
    # ------------------------------------------------------------------

    @classmethod
    def _linux_overview(cls) -> Dict[str, Any]:
        mdadm = shutil.which("mdadm")
        return {
            "engine": "mdadm",
            "engine_label": "Linux Software RAID (mdadm)",
            "available": bool(mdadm),
            "install_hint": "" if mdadm else "sudo apt install mdadm   # or: sudo dnf install mdadm",
            "levels": _LEVELS["mdadm"],
            "actions": ["stop", "delete", "add_member", "remove_member", "check", "assemble"],
            "filesystems": ["", "ext4", "xfs"],
            "arrays": cls._linux_md_arrays(),
            "candidates": cls._linux_candidates(),
        }

    @classmethod
    def _linux_mounts(cls) -> Dict[str, str]:
        mounts: Dict[str, str] = {}
        try:
            for p in psutil.disk_partitions(all=False):
                real = os.path.realpath(p.device)
                mounts[real] = p.mountpoint
                mounts[p.device] = p.mountpoint
        except Exception:
            pass
        return mounts

    @classmethod
    def _linux_md_arrays(cls) -> List[Dict[str, Any]]:
        arrays: List[Dict[str, Any]] = []
        sys_block = "/sys/block"
        if not os.path.isdir(sys_block):
            return arrays
        mounts = cls._linux_mounts()
        aliases: Dict[str, str] = {}
        if os.path.isdir("/dev/md"):
            for alias in os.listdir("/dev/md"):
                aliases[os.path.basename(os.path.realpath(os.path.join("/dev/md", alias)))] = alias

        for name in sorted(os.listdir(sys_block)):
            md_dir = os.path.join(sys_block, name, "md")
            if not name.startswith("md") or not os.path.isdir(md_dir):
                continue
            level = _read(os.path.join(md_dir, "level"))
            array_state = _read(os.path.join(md_dir, "array_state")) or "unknown"
            raid_disks = _to_int(_read(os.path.join(md_dir, "raid_disks")))
            degraded_n = _to_int(_read(os.path.join(md_dir, "degraded")))
            sync_action = _read(os.path.join(md_dir, "sync_action")) or "idle"
            sync_completed = _read(os.path.join(md_dir, "sync_completed"))
            sync_percent: Optional[float] = None
            m = re.match(r"(\d+)\s*/\s*(\d+)", sync_completed)
            if m and int(m.group(2)) > 0:
                sync_percent = round(100.0 * int(m.group(1)) / int(m.group(2)), 1)
            size_bytes = _to_int(_read(os.path.join(sys_block, name, "size"))) * 512

            members = []
            for entry in sorted(os.listdir(md_dir)):
                if not entry.startswith("dev-"):
                    continue
                state = _read(os.path.join(md_dir, entry, "state"))
                slot = _read(os.path.join(md_dir, entry, "slot"))
                dev_name = entry[4:]
                role = "spare" if "spare" in state or slot in ("none", "") else "active"
                if "faulty" in state:
                    role = "faulty"
                members.append(
                    {
                        "device": f"/dev/{dev_name}",
                        "state": state or "unknown",
                        "role": role,
                        "slot": slot,
                        "size_bytes": _to_int(_read(os.path.join(sys_block, dev_name, "size"))) * 512
                        or _to_int(_read(f"/sys/class/block/{dev_name}/size")) * 512,
                    }
                )

            device = f"/dev/{name}"
            inactive = array_state in ("inactive", "clear")
            arrays.append(
                {
                    "id": name,
                    "engine": "mdadm",
                    "name": aliases.get(name, name),
                    "device": device,
                    "level": level or "unknown",
                    "state": array_state,
                    "healthy": not inactive and degraded_n == 0 and not any(mm["role"] == "faulty" for mm in members),
                    "degraded": degraded_n > 0 or any(mm["role"] == "faulty" for mm in members),
                    "size_bytes": size_bytes,
                    "size_formatted": _format_bytes(size_bytes),
                    "raid_disks": raid_disks,
                    "members": members,
                    "sync_action": sync_action,
                    "sync_percent": sync_percent if sync_action not in ("idle", "frozen") else None,
                    "mountpoint": mounts.get(device, "") or mounts.get(os.path.realpath(device), ""),
                    "pool": "",
                }
            )
        return arrays

    @classmethod
    def _linux_candidates(cls) -> List[Dict[str, Any]]:
        lsblk = shutil.which("lsblk")
        if not lsblk:
            return []
        code, out, _ = _run([lsblk, "-J", "-b", "-o", "NAME,KNAME,SIZE,TYPE,MOUNTPOINT,FSTYPE,MODEL,TRAN,ROTA,RO"], timeout=15)
        if code != 0:
            return []
        try:
            tree = json.loads(out).get("blockdevices", [])
        except Exception:
            return []

        def walk(node: Dict[str, Any]) -> List[Dict[str, Any]]:
            res = [node]
            for ch in node.get("children", []) or []:
                res.extend(walk(ch))
            return res

        candidates: List[Dict[str, Any]] = []
        for disk in tree:
            dtype = disk.get("type", "")
            dname = disk.get("name", "")
            if dtype != "disk" or dname.startswith(("zram", "ram", "loop")):
                continue
            desc = walk(disk)
            system_disk = any((n.get("mountpoint") or "") in _SYSTEM_MOUNTS for n in desc)
            model = (disk.get("model") or "").strip()
            tran = (disk.get("tran") or "").strip()
            media = "HDD" if str(disk.get("rota")) in ("1", "True", "true") else "SSD"

            def entry(node: Dict[str, Any], kind: str) -> Dict[str, Any]:
                sub = walk(node)
                mounted = [n.get("mountpoint") for n in sub if n.get("mountpoint")]
                fstypes = {n.get("fstype") for n in sub if n.get("fstype")}
                types = {n.get("type") for n in sub[1:]}
                reason = ""
                warning = ""
                if system_disk:
                    reason = "Operating system disk"
                elif str(node.get("ro")) in ("1", "True", "true"):
                    reason = "Read-only device"
                elif mounted:
                    reason = f"Mounted at {mounted[0]} — unmount it first"
                elif fstypes & _IN_USE_FSTYPES:
                    reason = f"In use ({', '.join(sorted(fstypes & _IN_USE_FSTYPES))})"
                elif types & {"raid0", "raid1", "raid4", "raid5", "raid6", "raid10", "md", "lvm", "crypt"}:
                    reason = "Member of an existing array / LVM / LUKS"
                elif kind == "disk" and node.get("children"):
                    reason = "Has partitions — select a partition, or wipe the disk first"
                elif node.get("fstype"):
                    warning = f"Contains a {node.get('fstype')} filesystem — it will be erased"
                size = _to_int(node.get("size"))
                return {
                    "id": f"/dev/{node.get('kname') or node.get('name')}",
                    "device": f"/dev/{node.get('kname') or node.get('name')}",
                    "label": f"{model or dname} ({_format_bytes(size)})" if kind == "disk" else f"{node.get('name')} on {model or dname}",
                    "kind": kind,
                    "size_bytes": size,
                    "size_formatted": _format_bytes(size),
                    "model": model,
                    "transport": tran,
                    "media": media,
                    "available": not reason,
                    "reason": reason,
                    "warning": warning,
                }

            candidates.append(entry(disk, "disk"))
            for part in disk.get("children", []) or []:
                if part.get("type") == "part":
                    candidates.append(entry(part, "partition"))
        return candidates

    @classmethod
    def _next_md_name(cls) -> str:
        used = set(os.listdir("/sys/block")) if os.path.isdir("/sys/block") else set()
        for n in range(0, 128):
            if f"md{n}" not in used and not os.path.exists(f"/dev/md{n}"):
                return f"md{n}"
        raise ValueError("No free /dev/mdN device name available.")

    @classmethod
    def _mdadm_conf_path(cls) -> str:
        for p in ("/etc/mdadm/mdadm.conf", "/etc/mdadm.conf"):
            if os.path.exists(p):
                return p
        return "/etc/mdadm/mdadm.conf" if os.path.isdir("/etc/mdadm") else "/etc/mdadm.conf"

    # ------------------------------------------------------------------
    # macOS AppleRAID
    # ------------------------------------------------------------------

    @classmethod
    def _mac_overview(cls) -> Dict[str, Any]:
        diskutil = shutil.which("diskutil")
        arrays: List[Dict[str, Any]] = []
        if diskutil:
            code, out, _ = _run([diskutil, "appleRAID", "list"], timeout=20)
            if code == 0:
                for s in parse_mac_appleraid_list(out):
                    state = s.get("state", "")
                    level_map = {"mirror": "raid1", "stripe": "raid0", "concat": "jbod"}
                    members = s.get("members", [])
                    arrays.append(
                        {
                            "id": s.get("uuid") or s.get("device") or s.get("name"),
                            "engine": "appleraid",
                            "name": s.get("name", ""),
                            "device": f"/dev/{s['device']}" if s.get("device") else "",
                            "level": level_map.get(s.get("level", "").lower(), s.get("level", "").lower()),
                            "state": state or "Unknown",
                            "healthy": state.lower() == "online",
                            "degraded": state.lower() in ("degraded", "offline", "failed") or any(m["state"].lower() in ("failed", "offline") for m in members),
                            "size_bytes": s.get("size_bytes", 0),
                            "size_formatted": _format_bytes(s.get("size_bytes", 0)),
                            "raid_disks": sum(1 for m in members if m["role"] == "active"),
                            "members": [{**m, "device": f"/dev/{m['device']}", "slot": ""} for m in members],
                            "sync_action": "rebuild" if "rebuild" in state.lower() else "idle",
                            "sync_percent": None,
                            "mountpoint": "",
                            "pool": "",
                        }
                    )
        return {
            "engine": "appleraid",
            "engine_label": "macOS AppleRAID (diskutil)",
            "available": bool(diskutil),
            "install_hint": "",
            "levels": _LEVELS["appleraid"],
            "actions": ["delete", "add_member", "add_spare", "remove_member", "repair"],
            "filesystems": ["JHFS+"],
            "arrays": arrays,
            "candidates": cls._mac_candidates(diskutil) if diskutil else [],
        }

    @classmethod
    def _mac_candidates(cls, diskutil: str) -> List[Dict[str, Any]]:
        import plistlib

        code, out, _ = _run([diskutil, "list", "-plist", "physical"], timeout=20)
        if code != 0:
            return []
        try:
            data = plistlib.loads(out.encode("utf-8"))
        except Exception:
            return []
        candidates: List[Dict[str, Any]] = []
        for disk in data.get("AllDisksAndPartitions", []) or []:
            ident = disk.get("DeviceIdentifier", "")
            if not _MAC_DEV_RE.match(ident or ""):
                continue
            icode, iout, _ = _run([diskutil, "info", "-plist", ident], timeout=10)
            info: Dict[str, Any] = {}
            if icode == 0:
                try:
                    info = plistlib.loads(iout.encode("utf-8"))
                except Exception:
                    info = {}
            internal = bool(info.get("Internal", False))
            size = _to_int(disk.get("Size") or info.get("TotalSize"))
            mounted = [p.get("MountPoint") for p in (disk.get("Partitions") or []) + (disk.get("APFSVolumes") or []) if p.get("MountPoint")]
            raid_member = any("RAID" in str(p.get("Content", "")) for p in (disk.get("Partitions") or []))
            reason = ""
            if internal:
                reason = "Internal disk (macOS system storage is never used for RAID)"
            elif raid_member:
                reason = "Already an AppleRAID member"
            elif mounted:
                reason = f"Mounted at {mounted[0]} — unmount it first"
            model = str(info.get("MediaName", "") or info.get("IORegistryEntryName", "")).strip()
            candidates.append(
                {
                    "id": ident,
                    "device": ident,
                    "label": f"{model or ident} ({_format_bytes(size)})",
                    "kind": "disk",
                    "size_bytes": size,
                    "size_formatted": _format_bytes(size),
                    "model": model,
                    "transport": str(info.get("BusProtocol", "")),
                    "media": "SSD" if info.get("SolidState") else "HDD",
                    "available": not reason,
                    "reason": reason,
                    "warning": "The whole disk will be erased" if not reason else "",
                }
            )
        return candidates

    # ------------------------------------------------------------------
    # Windows Storage Spaces
    # ------------------------------------------------------------------

    _WIN_SCAN = r"""
$ErrorActionPreference='SilentlyContinue'
function D($d){ [pscustomobject]@{id=[string]$d.UniqueId; number=[string]$d.DeviceId; name=[string]$d.FriendlyName; serial=[string]$d.SerialNumber; size=[int64]$d.Size; canpool=[bool]$d.CanPool; reason=(($d.CannotPoolReason | ForEach-Object { [string]$_ }) -join ', '); media=[string]$d.MediaType; bus=[string]$d.BusType; health=[string]$d.HealthStatus; status=[string]($d.OperationalStatus -join ', '); usage=[string]$d.Usage } }
$pools = @(Get-StoragePool -IsPrimordial $false | ForEach-Object {
  $p=$_
  [pscustomobject]@{ name=[string]$p.FriendlyName; health=[string]$p.HealthStatus; status=[string]($p.OperationalStatus -join ', '); size=[int64]$p.Size; allocated=[int64]$p.AllocatedSize;
    disks=@($p | Get-PhysicalDisk | ForEach-Object { D $_ });
    vdisks=@($p | Get-VirtualDisk | ForEach-Object { [pscustomobject]@{name=[string]$_.FriendlyName; id=[string]$_.UniqueId; resiliency=[string]$_.ResiliencySettingName; copies=[int]$_.NumberOfDataCopies; redundancy=[int]$_.PhysicalDiskRedundancy; health=[string]$_.HealthStatus; status=[string]($_.OperationalStatus -join ', '); size=[int64]$_.Size} }) }
})
$disks = @(Get-PhysicalDisk | ForEach-Object { D $_ })
$jobs = @(Get-StorageJob | ForEach-Object { [pscustomobject]@{name=[string]$_.Name; percent=[int]$_.PercentComplete; state=[string]$_.JobState} })
[pscustomobject]@{pools=$pools; disks=$disks; jobs=$jobs} | ConvertTo-Json -Depth 6 -Compress
"""

    @classmethod
    def _windows_scan(cls) -> Dict[str, Any]:
        ps = _powershell()
        if not ps:
            return {}
        code, out, _ = _run([ps, "-NoProfile", "-NonInteractive", "-Command", cls._WIN_SCAN], timeout=60)
        if code != 0 or not out.strip():
            return {}
        try:
            return json.loads(out)
        except Exception:
            return {}

    @staticmethod
    def _as_list(val: Any) -> List[Any]:
        if val is None:
            return []
        return val if isinstance(val, list) else [val]

    @classmethod
    def _windows_overview(cls) -> Dict[str, Any]:
        data = cls._windows_scan()
        jobs = cls._as_list(data.get("jobs"))
        running_job = next((j for j in jobs if str(j.get("state", "")).lower() == "running"), None)
        arrays: List[Dict[str, Any]] = []
        for pool in cls._as_list(data.get("pools")):
            members = [
                {
                    "device": d.get("id", ""),
                    "label": d.get("name", ""),
                    "state": d.get("status", "") or d.get("health", ""),
                    "role": "spare" if str(d.get("usage", "")).lower() == "hotspare" else ("faulty" if str(d.get("health", "")).lower() not in ("healthy", "0", "") else "active"),
                    "slot": d.get("number", ""),
                    "size_bytes": _to_int(d.get("size")),
                }
                for d in cls._as_list(pool.get("disks"))
            ]
            vdisks = cls._as_list(pool.get("vdisks")) or [None]
            for vd in vdisks:
                res = str((vd or {}).get("resiliency", "")).lower()
                level = {"simple": "raid0", "mirror": "raid1", "parity": "raid5"}.get(res, "pool")
                if res == "parity" and _to_int((vd or {}).get("redundancy")) >= 2:
                    level = "raid6"
                health = str((vd or pool).get("health", ""))
                size = _to_int((vd or pool).get("size"))
                arrays.append(
                    {
                        "id": f"{pool.get('name')}::{(vd or {}).get('name', '')}",
                        "engine": "storage_spaces",
                        "name": (vd or {}).get("name") or pool.get("name", ""),
                        "device": (vd or {}).get("id", ""),
                        "level": level,
                        "state": (vd or pool).get("status", "") or health or "Unknown",
                        "healthy": health.lower() in ("healthy", "0"),
                        "degraded": health.lower() not in ("healthy", "0", ""),
                        "size_bytes": size,
                        "size_formatted": _format_bytes(size),
                        "raid_disks": len(members),
                        "members": members,
                        "sync_action": "repair" if running_job else "idle",
                        "sync_percent": running_job.get("percent") if running_job else None,
                        "mountpoint": "",
                        "pool": pool.get("name", ""),
                        "virtual_disk": (vd or {}).get("name", ""),
                    }
                )
        candidates = []
        for d in cls._as_list(data.get("disks")):
            if str(d.get("usage", "")).lower() in ("autoselect", "manualselect", "hotspare", "retired") and not d.get("canpool"):
                continue  # already in a pool — shown under that array
            size = _to_int(d.get("size"))
            reason = "" if d.get("canpool") else (d.get("reason") or "Cannot be pooled")
            candidates.append(
                {
                    "id": d.get("id", ""),
                    "device": d.get("id", ""),
                    "label": f"Disk {d.get('number')}: {d.get('name')} ({_format_bytes(size)})",
                    "kind": "disk",
                    "size_bytes": size,
                    "size_formatted": _format_bytes(size),
                    "model": d.get("name", ""),
                    "transport": d.get("bus", ""),
                    "media": d.get("media", ""),
                    "available": not reason,
                    "reason": reason,
                    "warning": "The whole disk will be added to a storage pool and erased" if not reason else "",
                }
            )
        return {
            "engine": "storage_spaces",
            "engine_label": "Windows Storage Spaces",
            "available": bool(_powershell()) and bool(data),
            "install_hint": "" if data else "Storage Spaces cmdlets are unavailable (requires Windows 8 / Server 2012 or later).",
            "levels": _LEVELS["storage_spaces"],
            "actions": ["delete", "add_member", "remove_member", "check"],
            "filesystems": ["", "NTFS", "ReFS"],
            "arrays": arrays,
            "candidates": candidates,
        }

    # ------------------------------------------------------------------
    # Hardware controllers
    # ------------------------------------------------------------------

    @classmethod
    def _hw_tools(cls) -> Dict[str, Optional[str]]:
        def first(*names: str) -> Optional[str]:
            extra_dirs = ["/opt/MegaRAID/storcli", "/opt/MegaRAID/perccli", "/opt/lsi/storcli", "/opt/dell/srvadmin/sbin",
                          "/usr/sbin", "/opt/smartstorageadmin/ssacli/bin", "/usr/StorMan", "/opt/StorMan",
                          r"C:\Program Files\Broadcom\StorCLI", r"C:\Program Files\Dell\PERCCLI", r"C:\Program Files\Smart Storage Administrator\ssacli\bin",
                          r"C:\Program Files\Adaptec\maxView Storage Manager\arcconf"]
            for n in names:
                found = shutil.which(n)
                if found:
                    return found
            for d in extra_dirs:
                for n in names:
                    for cand in (os.path.join(d, n), os.path.join(d, n + ".exe")):
                        if os.path.isfile(cand) and os.access(cand, os.X_OK):
                            return cand
            return None

        return {
            "storcli": first("storcli64", "storcli", "perccli64", "perccli"),
            "ssacli": first("ssacli", "hpssacli"),
            "arcconf": first("arcconf"),
        }

    @classmethod
    def _scan_controllers(cls, tool: str, exe: str) -> List[Dict[str, Any]]:
        parsed: List[Dict[str, Any]] = []
        vendor_key = tool
        vendor = ""
        if tool == "storcli":
            code, out, _ = _run([exe, "/call", "show", "all", "J"], timeout=90)
            if code in (0, 1) and out.strip():
                parsed = parse_storcli_json(out)
            vendor = "Dell PERC" if "perccli" in os.path.basename(exe).lower() else "Broadcom / LSI MegaRAID"
            vendor_key = "lsi"
        elif tool == "ssacli":
            code, out, _ = _run([exe, "ctrl", "all", "show", "config"], timeout=90)
            if code == 0:
                parsed = parse_ssacli_config(out)
                scode, sout, _ = _run([exe, "ctrl", "all", "show", "status"], timeout=60)
                if scode == 0:
                    parse_ssacli_status(sout, parsed)
            vendor = "HPE Smart Array"
            vendor_key = "hpe"
        elif tool == "arcconf":
            code, out, _ = _run([exe, "list"], timeout=60)
            m = re.search(r"Controllers found:\s*(\d+)", out or "")
            count = int(m.group(1)) if m else 0
            for n in range(1, count + 1):
                ccode, cout, _ = _run([exe, "getconfig", str(n), "al"], timeout=90)
                if ccode == 0:
                    parsed.append(parse_arcconf_config(cout, n))
            vendor = "Microchip / Adaptec"
            vendor_key = "adaptec"

        results = []
        for c in parsed:
            status = str(c.get("status", ""))
            results.append(
                {
                    **c,
                    "id": f"{tool}:{c['index']}",
                    "tool": tool,
                    "tool_name": os.path.basename(exe),
                    "vendor": vendor,
                    "vendor_key": vendor_key,
                    "healthy": status.lower() in ("optimal", "ok") and all(vd.get("healthy") for vd in c["virtual_drives"]),
                    "supported_levels": _HW_LEVELS[tool],
                    "actions": _HW_ACTIONS[tool],
                    "arrays": c.get("arrays", []),
                }
            )
        return results

    @classmethod
    def _pci_raid_controllers(cls, os_key: str) -> List[Dict[str, Any]]:
        """Detect RAID controllers on the bus even when no vendor CLI is installed."""
        found: List[Dict[str, Any]] = []
        lines: List[str] = []
        if os_key == "linux" and shutil.which("lspci"):
            code, out, _ = _run(["lspci"], timeout=10)
            if code == 0:
                lines = [ln for ln in out.splitlines() if re.search(r"RAID bus controller|Serial Attached SCSI|MegaRAID|Smart Array|Adaptec", ln, re.IGNORECASE)]
        elif os_key == "windows" and _powershell():
            code, out, _ = _run([_powershell() or "powershell", "-NoProfile", "-NonInteractive", "-Command",
                                 "Get-CimInstance Win32_SCSIController | ForEach-Object { $_.Name }"], timeout=30)
            if code == 0:
                lines = [ln.strip() for ln in out.splitlines() if re.search(r"RAID|MegaRAID|PERC|Smart Array|Adaptec|SmartRAID", ln, re.IGNORECASE)]
        for ln in lines:
            low = ln.lower()
            if any(k in low for k in ("megaraid", "lsi", "broadcom", "perc", "avago")):
                vk, vendor, tool, hint = "lsi", "Broadcom / LSI / Dell PERC", "storcli64 / perccli64", "Download StorCLI from broadcom.com (or PERCCLI from dell.com) and place it in PATH or /opt/MegaRAID/storcli."
            elif any(k in low for k in ("smart array", "hewlett", "hpe", "smartraid")) and "adaptec" not in low:
                vk, vendor, tool, hint = "hpe", "HPE Smart Array", "ssacli", "Install the HPE ssacli package from the HPE Software Delivery Repository."
            elif any(k in low for k in ("adaptec", "microchip", "pmc-sierra", "microsemi")):
                vk, vendor, tool, hint = "adaptec", "Microchip / Adaptec", "arcconf", "Install arcconf from microchip.com (Adaptec maxView Storage Manager)."
            else:
                vk, vendor, tool, hint = "other", "RAID / SAS Controller", "", "Install your controller vendor's CLI to manage it from CrossPanel."
            found.append({"description": re.sub(r"^\S+\s+", "", ln, count=1).strip() if os_key == "linux" else ln, "vendor_key": vk,
                          "vendor": vendor, "tool": tool, "install_hint": hint})
        return found

    # ------------------------------------------------------------------
    # Software RAID actions
    # ------------------------------------------------------------------

    @classmethod
    def _candidate_map(cls, os_key: str) -> Dict[str, Dict[str, Any]]:
        sw = cls._software_overview(os_key)
        return {c["device"]: c for c in sw.get("candidates", [])}

    @classmethod
    def _validate_device(cls, os_key: str, dev: str) -> str:
        dev = (dev or "").strip()
        ok = {"linux": _LINUX_DEV_RE, "mac": _MAC_DEV_RE, "windows": _WIN_ID_RE}[os_key].match(dev)
        if not ok:
            raise ValueError(f"Invalid device identifier: {dev!r}")
        return dev

    @classmethod
    def software_create(
        cls,
        name: str,
        level: str,
        devices: List[str],
        spares: Optional[List[str]] = None,
        filesystem: str = "",
        confirm: str = "",
    ) -> Dict[str, Any]:
        os_key = _os_key()
        engine = {"linux": "mdadm", "mac": "appleraid", "windows": "storage_spaces"}[os_key]
        name = (name or "").strip()
        if not _NAME_RE.match(name):
            raise ValueError("Array name must be 1-32 characters: letters, digits, '-' or '_'.")
        if confirm != name:
            raise ValueError("Confirmation text does not match the array name.")
        level_def = next((lv for lv in _LEVELS[engine] if lv["id"] == level), None)
        if not level_def:
            raise ValueError(f"Unsupported RAID level for {engine}: {level}")
        devices = [cls._validate_device(os_key, d) for d in devices or []]
        spares = [cls._validate_device(os_key, d) for d in spares or []]
        all_devs = devices + spares
        if len(set(all_devs)) != len(all_devs):
            raise ValueError("Each disk can only be selected once.")
        if len(devices) < level_def["min_devices"]:
            raise ValueError(f"{level_def['label']} needs at least {level_def['min_devices']} member disks.")
        if level == "raid10" and len(devices) % 2:
            raise ValueError("RAID 10 needs an even number of member disks.")

        # Fresh scan: every selected device must still be free
        cand = cls._candidate_map(os_key)
        for d in all_devs:
            c = cand.get(d)
            if not c:
                raise ValueError(f"{d} was not found in the latest disk scan. Rescan and try again.")
            if not c.get("available"):
                raise ValueError(f"{d} cannot be used: {c.get('reason')}")

        if os_key == "linux":
            mdadm = shutil.which("mdadm")
            if not mdadm:
                raise ValueError("mdadm is not installed. Install it with: sudo apt install mdadm")
            md = cls._next_md_name()
            md_dev = f"/dev/{md}"
            cmd = [mdadm, "--create", md_dev, "--run", "--metadata=1.2", f"--name={name}", f"--level={level.replace('raid', '')}",
                   f"--raid-devices={len(devices)}"]
            if spares:
                cmd.append(f"--spare-devices={len(spares)}")
            cmds = [cmd + devices + spares]
            fs = (filesystem or "").strip().lower()
            if fs == "ext4":
                cmds.append(["mkfs.ext4", "-F", "-L", name[:16], md_dev])
            elif fs == "xfs":
                cmds.append(["mkfs.xfs", "-f", "-L", name[:12], md_dev])
            elif fs:
                raise ValueError("Filesystem must be ext4, xfs, or empty.")
            conf = cls._mdadm_conf_path()
            hint = _shell_hint(cmds) + f" && sudo mdadm --detail --brief {md_dev} | sudo tee -a {conf}"
            res = _execute(cmds, f"Created {level.upper()} array {md_dev} ({name}). Initial sync runs in the background.", hint=hint, timeout=600)
            if res.get("success"):
                res["device"] = md_dev
                code, out, _ = _run([mdadm, "--detail", "--brief", md_dev], timeout=20)
                if code == 0 and out.strip():
                    try:
                        os.makedirs(os.path.dirname(conf), exist_ok=True)
                        with open(conf, "a", encoding="utf-8") as fh:
                            fh.write(out.strip() + "\n")
                        res["message"] += f" Saved to {conf} (run update-initramfs -u / dracut -f so it assembles at boot)."
                    except Exception as exc:
                        res["message"] += f" Could not update {conf}: {exc}"
            return res

        if os_key == "mac":
            diskutil = shutil.which("diskutil") or "diskutil"
            cmds = [[diskutil, "appleRAID", "create", level, name, "JHFS+", *devices]]
            res = _execute(cmds, f"Created AppleRAID {level} set '{name}'.", timeout=600)
            if res.get("success") and spares:
                for sp in spares:
                    _run([diskutil, "appleRAID", "add", "spare", sp, name], timeout=300)
                res["message"] += f" Added {len(spares)} spare disk(s)."
            elif not res.get("success") and res.get("requires_terminal") and spares:
                res["command"] += " && " + " && ".join(f"sudo diskutil appleRAID add spare {sp} {name}" for sp in spares)
            return res

        # Windows Storage Spaces
        resiliency = {"simple": "Simple", "mirror": "Mirror", "parity": "Parity"}[level]
        ids = ",".join(_ps_quote(d) for d in devices)
        script = (
            f"$disks = Get-PhysicalDisk | Where-Object {{ @({ids}) -contains $_.UniqueId }}; "
            f"New-StoragePool -FriendlyName {_ps_quote(name)} -StorageSubSystemFriendlyName 'Windows Storage*' -PhysicalDisks $disks | Out-Null; "
        )
        if spares:
            sp_ids = ",".join(_ps_quote(d) for d in spares)
            script += (
                f"$sp = Get-PhysicalDisk | Where-Object {{ @({sp_ids}) -contains $_.UniqueId }}; "
                f"Add-PhysicalDisk -StoragePoolFriendlyName {_ps_quote(name)} -PhysicalDisks $sp -Usage HotSpare; "
            )
        script += (
            f"$vd = New-VirtualDisk -StoragePoolFriendlyName {_ps_quote(name)} -FriendlyName {_ps_quote(name)} "
            f"-ResiliencySettingName {resiliency} -ProvisioningType Fixed -UseMaximumSize; "
        )
        fs = (filesystem or "").strip()
        if fs:
            if fs not in ("NTFS", "ReFS"):
                raise ValueError("Filesystem must be NTFS, ReFS, or empty.")
            script += (
                f"$vd | Get-Disk | Initialize-Disk -PartitionStyle GPT -PassThru | New-Partition -AssignDriveLetter -UseMaximumSize | "
                f"Format-Volume -FileSystem {fs} -NewFileSystemLabel {_ps_quote(name)} -Confirm:$false | Out-Null; "
            )
        script += "Write-Output 'done'"
        return _execute_powershell(script, f"Created Storage Spaces {resiliency} volume '{name}'.")

    @classmethod
    def _find_array(cls, os_key: str, array_id: str) -> Dict[str, Any]:
        sw = cls._software_overview(os_key)
        arr = next((a for a in sw.get("arrays", []) if a["id"] == array_id), None)
        if not arr:
            raise ValueError(f"RAID array {array_id!r} was not found. Rescan and try again.")
        return arr

    @classmethod
    def software_action(cls, array_id: str, action: str, device: str = "", confirm: str = "") -> Dict[str, Any]:
        os_key = _os_key()
        action = (action or "").strip()

        if os_key == "linux" and action == "assemble":
            mdadm = shutil.which("mdadm") or "mdadm"
            return _execute([[mdadm, "--assemble", "--scan"]], "Assembled all RAID arrays found in mdadm.conf / superblocks.")

        arr = cls._find_array(os_key, array_id)
        member_devs = {m["device"] for m in arr.get("members", [])}

        if action in ("delete", "stop") and arr.get("mountpoint"):
            raise ValueError(f"{arr['device']} is mounted at {arr['mountpoint']}. Unmount it first.")
        if action == "delete" and confirm != arr["name"]:
            raise ValueError("Confirmation text does not match the array name.")

        if action in ("add_member", "add_spare", "repair"):
            dev = cls._validate_device(os_key, device)
            c = cls._candidate_map(os_key).get(dev)
            if not c or not c.get("available"):
                raise ValueError(f"{dev} cannot be added: {(c or {}).get('reason') or 'not found in latest scan'}")
        elif action == "remove_member":
            dev = (device or "").strip()
            if dev not in member_devs:
                raise ValueError(f"{dev} is not a member of {arr['name']}.")
        else:
            dev = ""

        if os_key == "linux":
            mdadm = shutil.which("mdadm") or "mdadm"
            md_dev = arr["device"]
            if not _MD_NAME_RE.match(arr["id"]):
                raise ValueError("Invalid md array id.")
            if action == "stop":
                return _execute([[mdadm, "--stop", md_dev]], f"Stopped {md_dev}. Use 'Assemble' to bring it back.")
            if action == "delete":
                members = sorted(member_devs)
                cmds = [[mdadm, "--stop", md_dev]] + [[mdadm, "--zero-superblock", m] for m in members]
                res = _execute(cmds, f"Deleted array {md_dev}; RAID superblocks wiped from {len(members)} disk(s).")
                if res.get("success"):
                    res["message"] += f" Remove its ARRAY line from {cls._mdadm_conf_path()} if present."
                return res
            if action == "add_member":
                return _execute([[mdadm, "--manage", md_dev, "--add", dev]], f"Added {dev} to {md_dev}. It rebuilds automatically if the array is degraded, otherwise it becomes a hot spare.")
            if action == "remove_member":
                return _execute([[mdadm, "--manage", md_dev, "--fail", dev], [mdadm, "--manage", md_dev, "--remove", dev]], f"Failed and removed {dev} from {md_dev}.")
            if action == "check":
                path = f"/sys/block/{arr['id']}/md/sync_action"
                if not _is_privileged():
                    return {"success": False, "requires_terminal": True, "command": f"echo check | sudo tee {path}",
                            "message": "Root privileges are required to start a RAID consistency check."}
                try:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write("check\n")
                    return {"success": True, "message": f"Started consistency check (scrub) on {md_dev}."}
                except Exception as exc:
                    return {"success": False, "message": f"Could not start check: {exc}"}

        elif os_key == "mac":
            diskutil = shutil.which("diskutil") or "diskutil"
            target = arr["id"]
            if action == "delete":
                return _execute([[diskutil, "appleRAID", "delete", target]], f"Deleted AppleRAID set '{arr['name']}'.")
            if action == "add_member":
                return _execute([[diskutil, "appleRAID", "add", "member", dev, target]], f"Added {dev} to '{arr['name']}'.", timeout=600)
            if action == "add_spare":
                return _execute([[diskutil, "appleRAID", "add", "spare", dev, target]], f"Added {dev} as a spare to '{arr['name']}'.", timeout=600)
            if action == "repair":
                return _execute([[diskutil, "appleRAID", "repairMirror", target, dev]], f"Repairing mirror '{arr['name']}' with {dev}.", timeout=600)
            if action == "remove_member":
                return _execute([[diskutil, "appleRAID", "remove", dev.replace("/dev/", ""), target]], f"Removed {dev} from '{arr['name']}'.")

        else:
            pool = arr.get("pool", "")
            vd = arr.get("virtual_disk", "")
            if action == "delete":
                script = ""
                if vd:
                    script += f"Remove-VirtualDisk -FriendlyName {_ps_quote(vd)} -Confirm:$false; "
                script += (
                    f"if (-not (Get-StoragePool -FriendlyName {_ps_quote(pool)} | Get-VirtualDisk)) "
                    f"{{ Remove-StoragePool -FriendlyName {_ps_quote(pool)} -Confirm:$false }}"
                )
                return _execute_powershell(script, f"Deleted Storage Spaces volume '{arr['name']}'.")
            if action == "add_member":
                script = f"Add-PhysicalDisk -StoragePoolFriendlyName {_ps_quote(pool)} -PhysicalDisks (Get-PhysicalDisk -UniqueId {_ps_quote(dev)})"
                return _execute_powershell(script, f"Added disk to pool '{pool}'.")
            if action == "remove_member":
                script = (
                    f"$d = Get-PhysicalDisk -UniqueId {_ps_quote(dev)}; Set-PhysicalDisk -InputObject $d -Usage Retired; "
                    + (f"Repair-VirtualDisk -FriendlyName {_ps_quote(vd)}; " if vd else "")
                    + f"Remove-PhysicalDisk -StoragePoolFriendlyName {_ps_quote(pool)} -PhysicalDisks $d -Confirm:$false"
                )
                return _execute_powershell(script, f"Retired and removed disk from pool '{pool}'.", timeout=900)
            if action == "check" and vd:
                return _execute_powershell(f"Repair-VirtualDisk -FriendlyName {_ps_quote(vd)} -AsJob | Out-Null", f"Started repair / resync of '{vd}'.")

        raise ValueError(f"Action '{action}' is not supported for this RAID engine.")

    # ------------------------------------------------------------------
    # Hardware controller actions
    # ------------------------------------------------------------------

    @classmethod
    def controller_action(
        cls,
        controller_id: str,
        action: str,
        drives: Optional[List[str]] = None,
        level: str = "",
        vd: str = "",
        name: str = "",
        confirm: str = "",
    ) -> Dict[str, Any]:
        tool, _, idx_s = (controller_id or "").partition(":")
        if tool not in _HW_ACTIONS or not idx_s.isdigit():
            raise ValueError("Invalid controller id.")
        if action not in _HW_ACTIONS[tool]:
            raise ValueError(f"Action '{action}' is not supported by {tool}.")
        exe = cls._hw_tools().get(tool)
        if not exe:
            raise ValueError(f"{tool} is not installed on this host.")
        ctrl = next((c for c in cls._scan_controllers(tool, exe) if c["id"] == controller_id), None)
        if not ctrl:
            raise ValueError("Controller not found in the latest scan. Rescan and try again.")
        idx = int(idx_s)
        drives = [d.strip() for d in drives or [] if d.strip()]
        pd_map = {p["id"]: p for p in ctrl["physical_drives"]}
        vd_map = {v["id"]: v for v in ctrl["virtual_drives"]}
        pd_re = {"storcli": _STORCLI_PD_RE, "ssacli": _SSACLI_PD_RE, "arcconf": _ARCCONF_PD_RE}[tool]

        for d in drives:
            if not pd_re.match(d) or d not in pd_map:
                raise ValueError(f"Unknown physical drive {d!r} on this controller.")

        if action == "create_vd":
            if level not in _HW_LEVELS[tool]:
                raise ValueError(f"Unsupported RAID level {level!r} for {tool}.")
            min_n = {"raid0": 1, "raid1": 2, "raid5": 3, "raid6": 4, "raid10": 4, "raid50": 6, "raid60": 8}[level]
            if len(drives) < min_n:
                raise ValueError(f"{level.upper()} needs at least {min_n} drives.")
            if level in ("raid1", "raid10") and len(drives) % 2 and not (level == "raid1" and tool == "ssacli"):
                raise ValueError(f"{level.upper()} needs an even number of drives.")
            for d in drives:
                if not pd_map[d].get("unconfigured"):
                    raise ValueError(f"Drive {d} is not unconfigured (state: {pd_map[d].get('state')}).")
            if name and not _NAME_RE.match(name):
                raise ValueError("Virtual drive name must be 1-32 characters: letters, digits, '-' or '_'.")
            expected = name or "CREATE"
            if confirm != expected:
                raise ValueError(f"Type {expected} to confirm creating the virtual drive.")
        if action in ("delete_vd", "consistency_check"):
            if not _VD_RE.match(vd or "") or vd not in vd_map:
                raise ValueError(f"Unknown virtual drive {vd!r}.")
            if action == "delete_vd" and confirm != f"VD{vd}":
                raise ValueError(f"Type VD{vd} to confirm deleting the virtual drive.")
        if action in ("hotspare_add", "hotspare_remove", "locate_start", "locate_stop") and len(drives) != 1:
            raise ValueError("Select exactly one physical drive.")
        if action == "hotspare_add" and not pd_map[drives[0]].get("unconfigured"):
            raise ValueError("Only an unconfigured drive can become a hot spare.")
        if action == "hotspare_remove" and not pd_map[drives[0]].get("hot_spare"):
            raise ValueError("That drive is not a hot spare.")

        cmds: List[List[str]] = []
        label = ctrl["model"]
        if tool == "storcli":
            c = f"/c{idx}"
            if action == "create_vd":
                cmd = [exe, c, "add", "vd", f"type={level}", f"drives={','.join(drives)}"]
                if level in ("raid10", "raid50", "raid60"):
                    cmd.append(f"pdperarray={2 if level == 'raid10' else len(drives) // 2}")
                if name:
                    cmd.append(f"name={name}")
                cmds = [cmd]
            elif action == "delete_vd":
                cmds = [[exe, f"{c}/v{vd}", "del", "force"]]
            elif action == "consistency_check":
                cmds = [[exe, f"{c}/v{vd}", "start", "cc"]]
            else:
                e, s = drives[0].split(":")
                path = f"{c}/e{e}/s{s}"
                cmds = [{
                    "hotspare_add": [exe, path, "add", "hotsparedrive"],
                    "hotspare_remove": [exe, path, "delete", "hotsparedrive"],
                    "locate_start": [exe, path, "start", "locate"],
                    "locate_stop": [exe, path, "stop", "locate"],
                }[action]]
        elif tool == "ssacli":
            base = [exe, "ctrl", f"slot={idx}"]
            if action == "create_vd":
                raid = {"raid10": "1+0"}.get(level, level.replace("raid", ""))
                cmds = [base + ["create", "type=ld", f"drives={','.join(drives)}", f"raid={raid}"]]
            elif action == "delete_vd":
                cmds = [base + ["ld", vd, "delete", "forced"]]
            elif action == "hotspare_add":
                arrays = [a for a in ctrl.get("arrays", []) if _ARRAY_LETTER_RE.match(a)]
                if not arrays:
                    raise ValueError("Create a logical drive first; HPE hot spares are attached to an array.")
                cmds = [base + ["array", a, "add", f"spares={drives[0]}"] for a in arrays]
            elif action == "hotspare_remove":
                arr = pd_map[drives[0]].get("group", "")
                arrays = [arr] if arr else [a for a in ctrl.get("arrays", []) if _ARRAY_LETTER_RE.match(a)]
                cmds = [base + ["array", a, "remove", f"spares={drives[0]}"] for a in arrays if _ARRAY_LETTER_RE.match(a)]
            elif action in ("locate_start", "locate_stop"):
                cmds = [base + ["pd", drives[0], "modify", "led=on" if action == "locate_start" else "led=off"]]
        elif tool == "arcconf":
            n = str(idx)
            if action == "create_vd":
                pairs: List[str] = []
                for d in drives:
                    ch, dv = d.split(",")
                    pairs += [ch, dv]
                cmd = [exe, "create", n, "logicaldrive"]
                if name:
                    cmd += ["name", name]
                cmds = [cmd + ["max", level.replace("raid", ""), *pairs, "noprompt"]]
            elif action == "delete_vd":
                cmds = [[exe, "delete", n, "logicaldrive", vd, "noprompt"]]
            elif action == "consistency_check":
                cmds = [[exe, "task", "start", n, "logicaldrive", vd, "verify_fix", "noprompt"]]
            else:
                ch, dv = drives[0].split(",")
                cmds = [{
                    "hotspare_add": [exe, "setstate", n, "device", ch, dv, "hsp", "noprompt"],
                    "hotspare_remove": [exe, "setstate", n, "device", ch, dv, "rdy", "noprompt"],
                    "locate_start": [exe, "identify", n, "device", ch, dv, "start"],
                    "locate_stop": [exe, "identify", n, "device", ch, dv, "stop"],
                }[action]]

        messages = {
            "create_vd": f"Created {level.upper()} virtual drive on {label}. Background initialization may take a while.",
            "delete_vd": f"Deleted virtual drive {vd} on {label}.",
            "consistency_check": f"Started consistency check on virtual drive {vd}.",
            "hotspare_add": f"Drive {drives[0] if drives else ''} is now a hot spare.",
            "hotspare_remove": f"Drive {drives[0] if drives else ''} is no longer a hot spare.",
            "locate_start": f"Locate LED blinking on drive {drives[0] if drives else ''}.",
            "locate_stop": f"Locate LED stopped on drive {drives[0] if drives else ''}.",
        }
        return _execute(cmds, messages[action], timeout=300)
