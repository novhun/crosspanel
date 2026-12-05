#!/usr/bin/env python3
"""
CrossPanel Release Notes & Version Feature History Generator.

Generates structured Markdown release history inside `version_feature/`:
  - version_feature/v<VERSION>.md  (detailed release notes: features, why updated, fixes, stats)
  - version_feature/HISTORY.md     (cumulative reverse-chronological release history)

AI / Fallback priority (--ai auto, default):
  1. Antigravity CLI (`agy -p ...`) when installed and authenticated
  2. Built-in zero-dependency Python git & diff analyzer (works offline / without any AI CLI)
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple


SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

CONVENTIONAL_RE = re.compile(
    r"^(?P<type>feat|fix|perf|refactor|docs|style|test|build|ci|chore|revert)"
    r"(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?:\s*(?P<desc>.+)$",
    re.IGNORECASE,
)

AREA_RULES: List[Tuple[str, str]] = [
    (r"^backend/app/controllers/", "Backend API"),
    (r"^backend/app/services/os_manager/", "Multi-OS Engine"),
    (r"^backend/app/services/CLI/", "CLI (`csp`)"),
    (r"^backend/app/services/", "Backend Services"),
    (r"^backend/app/core/", "Backend Core"),
    (r"^backend/", "Backend"),
    (r"^frontend/src/routes/", "Frontend Pages"),
    (r"^frontend/src/components/", "Frontend UI"),
    (r"^frontend/src/api/", "Frontend API Client"),
    (r"^frontend/", "Frontend"),
    (r"^desktop(\.py|\.sh|\.cmd)$", "Desktop App"),
    (r"^(run|build|deploy|version)\.(sh|cmd)$|^scripts/|^docker-compose\.yml$", "Scripts & Tooling"),
    (r"^version_feature/", "Release History"),
]

# Paths excluded from release-content analysis (meta/generated history files)
IGNORED_PREFIXES = ("version_feature/",)


def run_cmd(
    args: List[str],
    cwd: Path,
    stdin_text: Optional[str] = None,
    timeout: int = 30,
) -> Tuple[int, str, str]:
    """Run a subprocess safely across Windows, macOS, and Linux."""
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd),
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"Command not found: {args[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s: {args[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def git(cwd: Path, *args: str, timeout: int = 20) -> Tuple[int, str]:
    rc, out, _ = run_cmd(["git", *args], cwd=cwd, timeout=timeout)
    return rc, out


def detect_git_range(root: Path, old_version: str) -> Tuple[Optional[str], str]:
    """Determine the best git range covering changes since the previous version."""
    rc, inside = git(root, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or inside.strip().lower() != "true":
        return None, "no-git"

    # 1. Exact tag for previous version (vX.Y.Z)
    if old_version:
        rc, _ = git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/v{old_version}")
        if rc == 0:
            return f"v{old_version}..HEAD", f"v{old_version}..HEAD"

    # 2. Previous version bump commit message
    if old_version:
        rc, out = git(
            root,
            "log",
            "-n",
            "1",
            "--grep",
            f"bump version to v{old_version}",
            "--format=%H",
        )
        sha = out.strip()
        if rc == 0 and sha:
            return f"{sha}..HEAD", f"{sha[:7]}..HEAD"

    # 3. Most recent git tag
    rc, tag_out = git(root, "describe", "--tags", "--abbrev=0")
    last_tag = tag_out.strip()
    if rc == 0 and last_tag:
        return f"{last_tag}..HEAD", f"{last_tag}..HEAD"

    # 4. No tags yet — analyze recent commits (up to 25)
    return "RECENT", "recent commits (up to 25)"


def classify_area(filepath: str) -> str:
    norm = filepath.replace("\\", "/")
    for pattern, label in AREA_RULES:
        if re.search(pattern, norm):
            return label
    return "Project Root"


def is_ignored_path(filepath: str) -> bool:
    norm = filepath.replace("\\", "/")
    return any(norm.startswith(p) for p in IGNORED_PREFIXES)


def collect_git_context(root: Path, old_version: str) -> Dict:
    """Gather commits, diff statistics, working-tree changes, and added symbols."""
    ctx: Dict = {
        "has_git": False,
        "branch": "unknown",
        "head_short": "",
        "range_label": "workspace",
        "commits": [],          # list of {hash, date, subject, body}
        "file_stats": {},       # path -> {added, deleted, status}
        "working_files": [],    # list of (status, path)
        "added_symbols": [],    # list of (path, symbol_line)
        "diff_excerpt": "",
    }

    git_range, range_label = detect_git_range(root, old_version)
    if git_range is None:
        return ctx

    ctx["has_git"] = True
    ctx["range_label"] = range_label

    rc, br = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if rc == 0 and br.strip():
        ctx["branch"] = br.strip()

    rc, head = git(root, "rev-parse", "--short", "HEAD")
    if rc == 0 and head.strip():
        ctx["head_short"] = head.strip()

    # Commits
    log_args = ["log", "--date=short", "--pretty=format:%h%x1f%ad%x1f%s%x1f%b%x1e"]
    if git_range == "RECENT":
        log_args.extend(["-n", "25"])
    else:
        log_args.append(git_range)

    rc, raw_log = git(root, *log_args)
    if rc == 0 and raw_log.strip():
        for entry in raw_log.split("\x1e"):
            entry = entry.strip()
            if not entry:
                continue
            parts = entry.split("\x1f")
            if len(parts) < 3:
                continue
            h, d, subj = parts[0].strip(), parts[1].strip(), parts[2].strip()
            body = parts[3].strip() if len(parts) > 3 else ""
            if subj:
                ctx["commits"].append({"hash": h, "date": d, "subject": subj, "body": body})

    # File stats from commit range
    file_stats: Dict[str, Dict[str, object]] = {}
    if git_range != "RECENT":
        rc, numstat = git(root, "diff", "--numstat", git_range)
    elif ctx["commits"]:
        oldest = ctx["commits"][-1]["hash"]
        rc_p, _ = git(root, "rev-parse", "--verify", "--quiet", f"{oldest}^")
        if rc_p == 0:
            rc, numstat = git(root, "diff", "--numstat", f"{oldest}^..HEAD")
        else:
            rc, numstat = git(root, "show", "--numstat", "--format=", "HEAD")
    else:
        rc, numstat = 1, ""

    if rc == 0:
        for line in numstat.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            add_s, del_s, path = parts
            if is_ignored_path(path):
                continue
            added = int(add_s) if add_s.isdigit() else 0
            deleted = int(del_s) if del_s.isdigit() else 0
            entry = file_stats.setdefault(path, {"added": 0, "deleted": 0, "status": "committed"})
            entry["added"] = int(entry["added"]) + added
            entry["deleted"] = int(entry["deleted"]) + deleted

    # Working tree changes (staged + unstaged + untracked)
    rc, status_out = git(root, "status", "--porcelain")
    if rc == 0 and status_out.strip():
        for line in status_out.splitlines():
            if len(line) < 4:
                continue
            code = line[:2].strip() or "M"
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1].strip()
            path = path.strip('"')
            if is_ignored_path(path):
                continue
            ctx["working_files"].append((code, path))
            file_stats.setdefault(path, {"added": 0, "deleted": 0, "status": f"working ({code})"})

    for diff_cmd in (["diff", "--numstat"], ["diff", "--cached", "--numstat"]):
        rc, ns = git(root, *diff_cmd)
        if rc == 0:
            for line in ns.splitlines():
                parts = line.split("\t")
                if len(parts) != 3:
                    continue
                add_s, del_s, path = parts
                if is_ignored_path(path):
                    continue
                added = int(add_s) if add_s.isdigit() else 0
                deleted = int(del_s) if del_s.isdigit() else 0
                entry = file_stats.setdefault(path, {"added": 0, "deleted": 0, "status": "working"})
                entry["added"] = int(entry["added"]) + added
                entry["deleted"] = int(entry["deleted"]) + deleted

    ctx["file_stats"] = file_stats

    # Collect compact diff excerpt + newly added functions/routes/classes
    diff_chunks: List[str] = []
    symbol_re = re.compile(
        r"^\+\s*(?:async\s+def|def|class|export\s+(?:async\s+)?function|export\s+const|@router\.(?:get|post|put|delete|patch))\s+([^\n(]{2,80})"
    )
    diff_sources = []
    if git_range != "RECENT":
        diff_sources.append(["diff", "--unified=1", git_range, "--", ".", ":!version_feature"])
    diff_sources.append(["diff", "--unified=1", "HEAD", "--", ".", ":!version_feature"])

    seen_symbols = set()
    for dcmd in diff_sources:
        rc, dout = git(root, *dcmd, timeout=20)
        if rc != 0 or not dout.strip():
            continue
        cur_file = ""
        for line in dout.splitlines():
            if line.startswith("+++ b/"):
                cur_file = line[6:].strip()
            elif cur_file and not is_ignored_path(cur_file):
                m = symbol_re.match(line)
                if m:
                    sig = m.group(0)[1:].strip()
                    key = (cur_file, sig)
                    if key not in seen_symbols and len(ctx["added_symbols"]) < 30:
                        seen_symbols.add(key)
                        ctx["added_symbols"].append(key)
        diff_chunks.append(dout[:6000])

    ctx["diff_excerpt"] = "\n".join(diff_chunks)[:10000]
    return ctx


def build_ai_prompt_payload(
    old_version: str,
    new_version: str,
    bump_type: str,
    user_note: str,
    ctx: Dict,
) -> Tuple[str, str]:
    """Build concise instruction + stdin context for Antigravity CLI (`agy`)."""
    instruction = (
        f"Write concise, grounded release notes for CrossPanel v{new_version} "
        f"(updated from v{old_version}, bump type: {bump_type}) using ONLY the git commits, "
        "author note, changed files, and diff provided on stdin. "
        "Return ONLY clean Markdown (no outer code fences, no preamble, no H1 heading) with these exact H2 sections: "
        "'## Summary' (2-3 sentence overview), "
        "'## What's New & Features' (bulleted new features and capabilities), "
        "'## Why Updated & Fixes' (bulleted explanation of WHY this update was made and what bugs, errors, or OS compatibility issues were fixed), and "
        "'## Improvements & Maintenance' (bulleted refactors, scripts, performance, or docs improvements). "
        "Do not invent anything not present in the stdin context."
    )

    lines: List[str] = [
        f"Project: CrossPanel",
        f"Version transition: v{old_version} -> v{new_version} ({bump_type})",
        f"Git branch: {ctx.get('branch', 'unknown')}",
        f"Git range: {ctx.get('range_label', 'workspace')}",
    ]
    if user_note:
        lines.append(f"Release author note / reason: {user_note}")

    commits = ctx.get("commits", [])
    if commits:
        lines.append("\n=== COMMITS ===")
        for c in commits[:30]:
            lines.append(f"- {c['hash']} ({c['date']}): {c['subject']}")
            if c.get("body"):
                for bl in c["body"].splitlines()[:4]:
                    if bl.strip():
                        lines.append(f"    {bl.strip()}")

    working = ctx.get("working_files", [])
    if working:
        lines.append("\n=== UNCOMMITTED WORKING TREE CHANGES ===")
        for code, path in working[:40]:
            lines.append(f"- [{code}] {path}")

    fstats = ctx.get("file_stats", {})
    if fstats:
        lines.append("\n=== CHANGED FILES (+added / -deleted) ===")
        sorted_files = sorted(
            fstats.items(),
            key=lambda kv: (int(kv[1]["added"]) + int(kv[1]["deleted"]), kv[0]),
            reverse=True,
        )
        for path, st in sorted_files[:40]:
            lines.append(f"- {path} (+{st['added']} / -{st['deleted']})")

    symbols = ctx.get("added_symbols", [])
    if symbols:
        lines.append("\n=== NEW/UPDATED SYMBOLS & ROUTES ===")
        for path, sig in symbols[:25]:
            lines.append(f"- {path}: {sig}")

    if ctx.get("diff_excerpt"):
        lines.append("\n=== DIFF EXCERPT ===")
        lines.append(ctx["diff_excerpt"][:7000])

    return instruction, "\n".join(lines)


def _use_color() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _status(tag: str, message: str, color_code: str = "") -> None:
    if _use_color() and color_code:
        print(f"  \033[{color_code}m[{tag}]\033[0m {message}", flush=True)
    else:
        print(f"  [{tag}] {message}", flush=True)


def run_cmd_with_status(
    args: List[str],
    cwd: Path,
    label: str,
    stdin_text: Optional[str] = None,
    timeout: int = 90,
) -> Tuple[int, str, str, float]:
    """Run a subprocess while displaying live elapsed time / spinner in the terminal."""
    start = time.monotonic()
    is_tty = sys.stdout.isatty()
    frames = ("|", "/", "-", "\\")
    use_color = _use_color()

    try:
        proc = subprocess.Popen(
            args,
            cwd=str(cwd),
            stdin=subprocess.PIPE if stdin_text is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        return 127, "", f"Command not found: {args[0]}", 0.0
    except Exception as exc:
        return 1, "", str(exc), 0.0

    result: Dict[str, object] = {"out": "", "err": "", "timed_out": False}

    def _communicate() -> None:
        try:
            out, err = proc.communicate(input=stdin_text, timeout=timeout)
            result["out"] = out or ""
            result["err"] = err or ""
        except subprocess.TimeoutExpired:
            result["timed_out"] = True
            try:
                proc.kill()
            except Exception:
                pass
            try:
                out, err = proc.communicate(timeout=5)
                result["out"] = out or ""
                result["err"] = err or ""
            except Exception:
                pass
        except Exception as exc:
            result["err"] = str(exc)

    worker = threading.Thread(target=_communicate, daemon=True)
    worker.start()

    tick = 0
    last_heartbeat = 0.0
    while worker.is_alive():
        elapsed = time.monotonic() - start
        if is_tty:
            ch = frames[tick % len(frames)]
            if use_color:
                line = f"\r  \033[0;36m[ai]\033[0m {ch} {label}... ({elapsed:.1f}s)"
            else:
                line = f"\r  [ai] {ch} {label}... ({elapsed:.1f}s)"
            sys.stdout.write(line)
            sys.stdout.flush()
        elif elapsed - last_heartbeat >= 10.0:
            last_heartbeat = elapsed
            _status("ai", f"{label}... ({elapsed:.0f}s elapsed)", "0;36")
        tick += 1
        worker.join(timeout=0.15)

    elapsed = time.monotonic() - start
    if is_tty:
        # Clear live spinner line cleanly before printing final status
        sys.stdout.write("\r" + (" " * 78) + "\r")
        sys.stdout.flush()

    if result["timed_out"]:
        return 124, str(result["out"]), f"Command timed out after {timeout}s", elapsed

    return proc.returncode if proc.returncode is not None else 1, str(result["out"]), str(result["err"]), elapsed


def try_generate_with_agy(
    root: Path,
    old_version: str,
    new_version: str,
    bump_type: str,
    user_note: str,
    ctx: Dict,
    timeout: int = 90,
) -> Tuple[Optional[str], Optional[str]]:
    """Attempt to generate release notes via Antigravity CLI (`agy`) with live status."""
    _status("ai", "Checking Antigravity CLI (agy)...", "0;36")
    agy_bin = shutil.which("agy")
    if not agy_bin:
        return None, "agy CLI not found in PATH on this OS"

    instruction, stdin_payload = build_ai_prompt_payload(
        old_version, new_version, bump_type, user_note, ctx
    )
    payload_kb = max(0.1, len(stdin_payload.encode("utf-8", errors="ignore")) / 1024.0)
    _status(
        "ai",
        f"Found agy CLI ({agy_bin}) — sending {payload_kb:.1f} KB context (timeout: {timeout}s)",
        "0;36",
    )

    rc, out, err, elapsed = run_cmd_with_status(
        [agy_bin, "-p", instruction],
        cwd=root,
        label=f"Running agy CLI for v{new_version} release notes",
        stdin_text=stdin_payload,
        timeout=timeout,
    )
    if rc != 0:
        msg = (err or out).strip().splitlines()
        short_err = msg[0] if msg else f"exit code {rc}"
        return None, f"agy CLI failed after {elapsed:.1f}s ({short_err})"

    cleaned = out.strip()
    # Strip accidental wrapping markdown code fences
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\n", "", cleaned)
        cleaned = re.sub(r"\n```$", "", cleaned).strip()

    if len(cleaned) < 40 or "## " not in cleaned:
        return None, f"agy CLI returned incomplete output after {elapsed:.1f}s"

    line_count = len(cleaned.splitlines())
    _status(
        "ai",
        f"Completed via Antigravity CLI (agy) in {elapsed:.1f}s ({line_count} lines, {len(cleaned):,} chars)",
        "0;32",
    )
    return cleaned, None


def _clean_subject(subject: str) -> str:
    s = subject.strip()
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def generate_with_python(
    old_version: str,
    new_version: str,
    bump_type: str,
    user_note: str,
    ctx: Dict,
) -> str:
    """Zero-dependency Python analyzer that extracts features, fixes, and reasons."""
    features: List[str] = []
    fixes: List[str] = []
    improvements: List[str] = []
    why_reasons: List[str] = []

    if user_note:
        why_reasons.append(f"**Release note:** {user_note}")

    fix_keywords = re.compile(
        r"\b(fix|fixed|bug|error|crash|hang|timeout|broken|prevent|resolve|patch|fallback|permission|compat|windows|escape)\b",
        re.IGNORECASE,
    )
    feat_keywords = re.compile(
        r"\b(add|added|implement|support|create|introduce|enable|new|upgrade|allow)\b",
        re.IGNORECASE,
    )

    seen_items = set()

    for c in ctx.get("commits", []):
        subj = c["subject"].strip()
        body = c.get("body", "").strip()
        short_hash = c["hash"]

        m = CONVENTIONAL_RE.match(subj)
        if m:
            ctype = m.group("type").lower()
            scope = m.group("scope")
            desc = _clean_subject(m.group("desc"))
            prefix = f"**{scope}:** " if scope else ""
            item = f"{prefix}{desc} (`{short_hash}`)"
            key = desc.lower()
            if key in seen_items:
                continue
            seen_items.add(key)

            if ctype == "feat":
                features.append(item)
            elif ctype in ("fix", "revert"):
                fixes.append(item)
            else:
                improvements.append(item)

            if body:
                first_line = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
                if first_line and len(why_reasons) < 6:
                    why_reasons.append(f"{prefix}{first_line} (`{short_hash}`)")
        else:
            desc = _clean_subject(subj)
            key = desc.lower()
            if key in seen_items:
                continue
            seen_items.add(key)
            item = f"{desc} (`{short_hash}`)"
            if fix_keywords.search(subj):
                fixes.append(item)
            elif feat_keywords.search(subj):
                features.append(item)
            else:
                improvements.append(item)

    # Account for uncommitted new/modified files
    new_working_files = [p for code, p in ctx.get("working_files", []) if "?" in code or "A" in code]
    mod_working_files = [p for code, p in ctx.get("working_files", []) if "M" in code]

    if new_working_files:
        for p in new_working_files[:12]:
            area = classify_area(p)
            features.append(f"Added `{p}` ({area}, uncommitted working tree)")
    if mod_working_files:
        for p in mod_working_files[:12]:
            area = classify_area(p)
            improvements.append(f"Updated `{p}` ({area}, uncommitted working tree)")

    # Area breakdown
    area_counts: Dict[str, Dict[str, int]] = defaultdict(lambda: {"files": 0, "added": 0, "deleted": 0})
    total_added = 0
    total_deleted = 0
    for path, st in ctx.get("file_stats", {}).items():
        area = classify_area(path)
        area_counts[area]["files"] += 1
        area_counts[area]["added"] += int(st["added"])
        area_counts[area]["deleted"] += int(st["deleted"])
        total_added += int(st["added"])
        total_deleted += int(st["deleted"])

    top_areas = sorted(area_counts.items(), key=lambda kv: (kv[1]["files"], kv[1]["added"]), reverse=True)
    area_names = [a for a, _ in top_areas[:4]]

    # Synthesize "Why Updated" rationale if no explicit fix commits were present
    bump_rationale = {
        "major": "Major version release introducing breaking or milestone platform changes.",
        "minor": "Minor feature release expanding CrossPanel capabilities while maintaining compatibility.",
        "patch": "Patch release focused on bug fixes, stability, and incremental improvements.",
        "custom": f"Targeted release to version v{new_version}.",
        "notes": f"Snapshot of current features and updates for v{new_version}.",
    }
    if not why_reasons and not fixes:
        why_reasons.append(bump_rationale.get(bump_type, f"Version update from v{old_version} to v{new_version}."))
        if area_names:
            why_reasons.append(f"Primary areas updated: {', '.join(area_names)}.")

    # Summary paragraph
    commit_count = len(ctx.get("commits", []))
    file_count = len(ctx.get("file_stats", {}))
    summary_parts = [
        f"CrossPanel **v{new_version}**"
        + (f" (updated from `v{old_version}` via `{bump_type}`)" if old_version and old_version != new_version else "")
    ]
    if user_note:
        summary_parts.append(f"— {user_note.rstrip('.')}.")
    elif area_names:
        summary_parts.append(f"updates {', '.join(area_names)}.")
    else:
        summary_parts.append("records the latest workspace release milestone.")

    if commit_count or file_count:
        summary_parts.append(
            f"Includes **{commit_count}** commit(s) and **{file_count}** changed file(s) "
            f"(`+{total_added}` / `-{total_deleted}` lines)."
        )

    lines: List[str] = [
        "## Summary",
        " ".join(summary_parts),
        "",
        "## What's New & Features",
    ]
    if features:
        for f in features[:25]:
            lines.append(f"- {f}")
    else:
        lines.append("- No new feature commits detected in this range (maintenance / bugfix release).")

    lines.extend(["", "## Why Updated & Fixes"])
    if why_reasons:
        for r in why_reasons:
            lines.append(f"- {r}")
    if fixes:
        for fx in fixes[:25]:
            lines.append(f"- {fx}")
    if not why_reasons and not fixes:
        lines.append("- Routine version synchronization and stability maintenance.")

    if improvements:
        lines.extend(["", "## Improvements & Maintenance"])
        for imp in improvements[:20]:
            lines.append(f"- {imp}")

    if top_areas:
        lines.extend(
            [
                "",
                "## Affected Areas",
                "",
                "| Area | Files | Lines Added | Lines Removed |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for area, stats in top_areas:
            lines.append(f"| {area} | {stats['files']} | +{stats['added']} | -{stats['deleted']} |")

    return "\n".join(lines).strip()


def compose_release_document(
    old_version: str,
    new_version: str,
    bump_type: str,
    generator_label: str,
    ctx: Dict,
    body_markdown: str,
) -> str:
    """Wrap generated markdown with standardized metadata and reference change log."""
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    date_str = dt.datetime.now().strftime("%Y-%m-%d")

    header_lines = [
        f"# CrossPanel v{new_version}",
        "",
        f"> **Release Date:** {date_str} ({now_str})  ",
        f"> **Previous Version:** `v{old_version}` (`{bump_type}`)  ",
        f"> **Generator:** `{generator_label}`  ",
        f"> **Branch / Range:** `{ctx.get('branch', 'unknown')}` (`{ctx.get('range_label', 'workspace')}`)",
        "",
        body_markdown.strip(),
        "",
    ]

    # Reference section: commits & changed files
    commits = ctx.get("commits", [])
    fstats = ctx.get("file_stats", {})
    if commits or fstats:
        header_lines.append("## Change Reference")
        header_lines.append("")
        if commits:
            header_lines.append("### Commits")
            for c in commits[:30]:
                header_lines.append(f"- `{c['hash']}` ({c['date']}) — {c['subject']}")
            header_lines.append("")
        if fstats:
            header_lines.append("### Changed Files")
            sorted_files = sorted(fstats.items(), key=lambda kv: kv[0])
            for path, st in sorted_files[:50]:
                header_lines.append(f"- `{path}` (`+{st['added']}` / `-{st['deleted']}`)")
            if len(sorted_files) > 50:
                header_lines.append(f"- _...and {len(sorted_files) - 50} more file(s)_")
            header_lines.append("")

    return "\n".join(header_lines).rstrip() + "\n"


def extract_summary_line(body_markdown: str) -> str:
    """Extract the first concise summary sentence for HISTORY.md."""
    in_summary = False
    for line in body_markdown.splitlines():
        s = line.strip()
        if s.lower().startswith("## summary"):
            in_summary = True
            continue
        if in_summary:
            if s.startswith("## "):
                break
            if s:
                # Strip markdown emphasis/links minimally for table cleanliness
                clean = s.replace("|", "\\|")
                return clean[:180] + ("..." if len(clean) > 180 else "")
    return "Release notes recorded."


def update_history_index(
    feature_dir: Path,
    new_version: str,
    old_version: str,
    bump_type: str,
    generator_label: str,
    summary_line: str,
) -> Path:
    """Maintain `version_feature/HISTORY.md` with newest versions at the top."""
    history_path = feature_dir / "HISTORY.md"
    date_str = dt.datetime.now().strftime("%Y-%m-%d")

    marker_start = f"<!-- entry:v{new_version}:start -->"
    marker_end = f"<!-- entry:v{new_version}:end -->"

    entry_block = "\n".join(
        [
            marker_start,
            f"### [v{new_version}](./v{new_version}.md) — {date_str}",
            f"- **Change:** `v{old_version}` -> `v{new_version}` (`{bump_type}`) · **Generator:** `{generator_label}`",
            f"- **Overview:** {summary_line}",
            marker_end,
        ]
    )

    header = "\n".join(
        [
            "# CrossPanel Version & Feature History",
            "",
            "Automatically updated by `version.sh` / `version.cmd`. Each version links to its full feature, fix, and update rationale report.",
            "",
            "<!-- entries:top -->",
        ]
    )

    if history_path.exists():
        existing = history_path.read_text(encoding="utf-8", errors="replace")
        # Remove previous entry for the same version if regenerating
        pattern = re.compile(
            re.escape(marker_start) + r".*?" + re.escape(marker_end) + r"\n*",
            re.DOTALL,
        )
        existing = pattern.sub("", existing)

        if "<!-- entries:top -->" in existing:
            updated = existing.replace(
                "<!-- entries:top -->",
                "<!-- entries:top -->\n\n" + entry_block,
                1,
            )
        else:
            updated = header + "\n\n" + entry_block + "\n\n" + existing.lstrip()
    else:
        updated = header + "\n\n" + entry_block + "\n"

    # Normalize excessive blank lines
    updated = re.sub(r"\n{3,}", "\n\n", updated).rstrip() + "\n"
    history_path.write_text(updated, encoding="utf-8")
    return history_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate CrossPanel version feature & fix history.")
    parser.add_argument("--root", required=True, help="Repository root directory")
    parser.add_argument("--old-version", required=True, help="Previous semantic version (X.Y.Z)")
    parser.add_argument("--new-version", required=True, help="Target semantic version (X.Y.Z)")
    parser.add_argument("--bump-type", default="patch", help="patch | minor | major | custom | notes")
    parser.add_argument(
        "--ai",
        choices=["auto", "agy", "python", "none"],
        default="auto",
        help="Release notes generator mode (default: auto = agy CLI -> Python fallback)",
    )
    parser.add_argument("--note", default="", help="Optional author note explaining why this update was made")
    parser.add_argument("--dry-run", action="store_true", help="Preview generated notes without writing files")
    parser.add_argument("--timeout", type=int, default=90, help="Timeout in seconds for agy CLI")
    args = parser.parse_args(argv)

    if args.ai == "none":
        return 0

    root = Path(args.root).resolve()
    feature_dir = root / "version_feature"
    old_ver = args.old_version.lstrip("v")
    new_ver = args.new_version.lstrip("v")

    _status("notes", f"Scanning git history & workspace changes for v{new_ver} (mode: {args.ai})...", "0;36")
    t_scan = time.monotonic()
    ctx = collect_git_context(root, old_ver)
    scan_s = time.monotonic() - t_scan
    _status(
        "notes",
        f"Context ready in {scan_s:.1f}s: {len(ctx.get('commits', []))} commit(s), "
        f"{len(ctx.get('file_stats', {}))} file(s), "
        f"{len(ctx.get('working_files', []))} working change(s), "
        f"{len(ctx.get('added_symbols', []))} symbol(s) "
        f"[{ctx.get('branch', 'unknown')} · {ctx.get('range_label', 'workspace')}]",
        "0;36",
    )

    body_md: Optional[str] = None
    generator_label = "python-analyzer"

    if args.ai in ("auto", "agy"):
        if args.dry_run:
            agy_path = shutil.which("agy")
            if agy_path:
                _status("dry-run", f"AI engine ready: Antigravity CLI ({agy_path})", "0;33")
                _status("dry-run", "Fallback ready: Built-in Python release-notes analyzer", "0;33")
            else:
                _status("dry-run", "agy CLI not found on this OS — will fall back to built-in Python analyzer", "0;33")
            body_md = generate_with_python(old_ver, new_ver, args.bump_type, args.note, ctx)
            generator_label = "agy-cli (previewed via python-analyzer)" if agy_path else "python-analyzer"
        else:
            ai_md, ai_err = try_generate_with_agy(
                root, old_ver, new_ver, args.bump_type, args.note, ctx, timeout=args.timeout
            )
            if ai_md:
                body_md = ai_md
                generator_label = "agy-cli"
            else:
                _status("ai", f"{ai_err} — falling back to built-in Python analyzer", "0;33")

    if body_md is None:
        t_py = time.monotonic()
        _status("notes", "Running built-in Python analyzer (zero external AI dependencies)...", "0;36")
        body_md = generate_with_python(old_ver, new_ver, args.bump_type, args.note, ctx)
        py_s = time.monotonic() - t_py
        generator_label = "python-analyzer"
        if not args.dry_run:
            _status(
                "notes",
                f"Python analyzer finished in {py_s:.2f}s ({len(body_md.splitlines())} lines)",
                "0;32",
            )

    full_doc = compose_release_document(
        old_ver, new_ver, args.bump_type, generator_label, ctx, body_md
    )

    note_file = feature_dir / f"v{new_ver}.md"
    history_file = feature_dir / "HISTORY.md"

    if args.dry_run:
        _status("dry-run", f"Would write: version_feature/v{new_ver}.md", "0;33")
        _status("dry-run", "Would update: version_feature/HISTORY.md", "0;33")
        print("")
        print("--- Preview (version_feature/v" + new_ver + ".md) ---")
        preview_lines = full_doc.splitlines()[:35]
        print("\n".join(preview_lines))
        if len(full_doc.splitlines()) > 35:
            print("... (truncated in dry-run preview)")
        print("--- End Preview ---")
        return 0

    feature_dir.mkdir(parents=True, exist_ok=True)
    note_file.write_text(full_doc, encoding="utf-8")

    summary_line = extract_summary_line(body_md)
    update_history_index(
        feature_dir, new_ver, old_ver, args.bump_type, generator_label, summary_line
    )

    _status("saved", f"version_feature/v{new_ver}.md (generator: {generator_label})", "0;32")
    _status("saved", "version_feature/HISTORY.md", "0;32")
    _status("summary", summary_line, "0;36")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
