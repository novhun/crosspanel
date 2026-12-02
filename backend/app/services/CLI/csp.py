#!/usr/bin/env python3
"""
CrossPanel CLI (`csp`)
======================
Full-featured multi-OS command-line control tool for CrossPanel.
Supports Linux, macOS, and Windows.

Usage:
  csp                     Show live summary and all controllable features
  csp menu                Interactive terminal menu for all services
  csp status              Show live CPU, RAM, Disk, Network & OS telemetry
  csp system <subcmd>     System hardware, processes, logs, target-os
  csp service <subcmd>    Manage OS/Docker services (nginx, php-fpm, mariadb, redis, etc.)
  csp docker <subcmd>     Manage Docker containers, images, volumes, networks, stacks
  csp db <subcmd>         Manage databases, engines, backups, restore, SQL queries
  csp deploy <subcmd>     Deploy & control Git/App/Compose workloads
  csp tunnel <subcmd>     Manage Cloudflare & Ngrok network tunnels
  csp firewall <subcmd>   Manage OS firewall rules (UFW / pf / Windows Defender) + backup/restore
  csp ftp <subcmd>        Manage FTP/SFTP server, accounts, and connections
  csp files <subcmd>      Browse, read, create, and remove host files
  csp users <subcmd>      Manage CrossPanel users and roles
  csp automation <subcmd> Trigger Jenkins builds and Ansible playbooks
  csp doctor              Check environment, OS tools, and `csp` PATH setup
  csp install-cli         Install `csp` globally into OS PATH
"""

import argparse
import asyncio
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

# Ensure backend root is importable regardless of working directory
BACKEND_DIR = Path(__file__).resolve().parents[3]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.db.database import AsyncSessionLocal, init_db
from app.services.CLI.installer import install_cli_global


# ==============================================================================
# Terminal Formatting Helpers (Multi-OS Safe)
# ==============================================================================

def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def info(msg: str) -> None:
    print(f"{_c('94', '[INFO]')} {msg}")


def ok(msg: str) -> None:
    print(f"{_c('92', '[OK]')}   {msg}")


def warn(msg: str) -> None:
    print(f"{_c('93', '[WARN]')} {msg}")


def err(msg: str) -> None:
    print(f"{_c('91', '[ERR]')}  {msg}", file=sys.stderr)


def print_table(headers: List[str], rows: List[List[Any]]) -> None:
    if not rows:
        print("  (none)")
        return
    str_rows = [[str(cell if cell is not None else "") for cell in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in str_rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], len(cell))
    fmt = "  " + "  ".join(f"{{:<{w}}}" for w in widths)
    print(_c("1;36", fmt.format(*headers)))
    print("  " + "  ".join("-" * w for w in widths))
    for row in str_rows:
        padded = row + [""] * (len(headers) - len(row))
        print(fmt.format(*padded[: len(headers)]))


def out_json(data: Any) -> None:
    print(json.dumps(data, indent=2, default=str))


async def _ensure_db():
    await init_db()


# ==============================================================================
# Overview & Interactive Menu
# ==============================================================================

async def cmd_overview(as_json: bool = False) -> None:
    from app.services.os_manager.factory import os_manager_factory

    stats = await os_manager_factory.get_system_stats()
    if as_json:
        out_json({"stats": stats, "cli": "csp", "version": settings.VERSION})
        return

    print(_c("1;36", "================================================================"))
    print(_c("1;36", f"  CrossPanel CLI (csp) v{settings.VERSION} — All-in-One DevOps Control"))
    print(_c("1;36", "================================================================"))
    print(
        f"  Host: {stats.get('hostname')} | OS: {stats.get('os_name')} {stats.get('os_version')} | "
        f"CPU: {stats.get('cpu_percent')}% | RAM: {stats.get('ram_used_gb')}/{stats.get('ram_total_gb')} GB ({stats.get('ram_percent')}%) | "
        f"Disk: {stats.get('disk_percent')}%"
    )
    print("")
    print(_c("1", "Available Feature Commands:"))
    features = [
        ["csp status", "Live CPU, RAM, Disk, Network & OS summary"],
        ["csp system <cmd>", "hardware | processes | kill <pid> | logs [System|Service|Website]"],
        ["csp service <cmd>", "list | start | stop | restart | install | uninstall | logs | config"],
        ["csp docker <cmd>", "status | ps | start | stop | restart | rm | logs | images | pull | volumes | networks | stacks"],
        ["csp db <cmd>", "engines | list | create | delete | backup | backups | restore | query | phpmyadmin"],
        ["csp deploy <cmd>", "apps | catalog | install | git | start | stop | restart | delete | logs"],
        ["csp tunnel <cmd>", "list | create <name> <port> | stop <name>"],
        ["csp firewall <cmd>", "list | add <port> | delete <name> | backup <file> | restore <file>"],
        ["csp ftp <cmd>", "status | start | stop | accounts | connections"],
        ["csp files <cmd>", "ls [path] | read <path> | mkdir <path> | rm <path>"],
        ["csp users <cmd>", "list | create <user> <email> <pass> | delete <id>"],
        ["csp automation <cmd>", "jenkins <url> <job> | ansible <playbook_path>"],
        ["csp menu", "Launch interactive terminal control menu"],
        ["csp doctor", "Verify OS tools, Python venv, Docker, and global `csp` PATH"],
    ]
    print_table(["Command", "Description"], features)
    print("")
    print("  Tip: Run `csp <feature> --help` for detailed flags and examples.")


async def cmd_menu() -> None:
    while True:
        print("\n" + _c("1;36", "=== CrossPanel Interactive Control Menu ==="))
        print("  [1] System Status & Hardware")
        print("  [2] Service Management (list / start / stop / restart)")
        print("  [3] Docker Containers & Images")
        print("  [4] Databases & Backups")
        print("  [5] Firewall & Security Rules")
        print("  [6] Network Tunnels")
        print("  [7] Deployed Apps")
        print("  [8] System Logs")
        print("  [0] Exit")
        try:
            choice = input("\nSelect option [0-8]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("")
            return

        if choice == "0" or choice.lower() in ("q", "exit"):
            return
        elif choice == "1":
            await cmd_system(argparse.Namespace(sub="stats", json=False))
        elif choice == "2":
            await cmd_service(argparse.Namespace(sub="list", name=None, mode=None, version="latest", port=None, lines=80, json=False))
            act = input("Action (start/stop/restart or Enter to skip): ").strip().lower()
            if act in ("start", "stop", "restart"):
                svc = input("Service name (e.g. nginx, mariadb, php-fpm, redis): ").strip()
                if svc:
                    await cmd_service(argparse.Namespace(sub=act, name=svc, mode=None, version="latest", port=None, lines=80, json=False))
        elif choice == "3":
            await cmd_docker(argparse.Namespace(sub="ps", target=None, tag="latest", lines=80, json=False))
        elif choice == "4":
            await cmd_db(argparse.Namespace(sub="list", name=None, engine="sqlite", user="root", password="", host="127.0.0.1", port=None, sql=None, filename=None, json=False))
        elif choice == "5":
            await cmd_firewall(argparse.Namespace(sub="list", target=None, protocol="TCP", action="ALLOW", direction="IN", name=None, file=None, json=False))
        elif choice == "6":
            await cmd_tunnel(argparse.Namespace(sub="list", name=None, port=8000, type="cloudflare", json=False))
        elif choice == "7":
            await cmd_deploy(argparse.Namespace(sub="apps", target=None, repo=None, branch="main", port=3000, mode="native", build_cmd=None, lines=80, json=False))
        elif choice == "8":
            await cmd_system(argparse.Namespace(sub="logs", category="System", lines=30, pid=None, json=False))
        else:
            warn("Invalid selection.")


# ==============================================================================
# System Commands
# ==============================================================================

async def cmd_system(args: argparse.Namespace) -> None:
    from app.controllers.system_controller import get_hardware_diagnostics, get_processes, get_system_logs, kill_process
    from app.services.os_manager.factory import os_manager_factory

    sub = getattr(args, "sub", "stats") or "stats"
    as_json = getattr(args, "json", False)

    if sub == "stats":
        stats = await os_manager_factory.get_system_stats()
        if as_json:
            out_json(stats)
            return
        rows = [[k, v] for k, v in stats.items()]
        print_table(["Metric", "Value"], rows)
    elif sub == "hardware":
        hw = await get_hardware_diagnostics()
        data = hw.model_dump() if hasattr(hw, "model_dump") else dict(hw)
        if as_json:
            out_json(data)
            return
        print(f"Hostname: {data['hostname']} | OS: {data['os']} ({data['architecture']}) | CPUs: {data['cpu_count']} | RAM: {data['memory_total_gb']} GB")
        print_table(
            ["Mount", "Device", "FS", "Used GB", "Total GB", "%"],
            [[d["mountpoint"], d["device"], d["fstype"], d["used_gb"], d["total_gb"], f"{d['percent']}%"] for d in data.get("disks", [])],
        )
    elif sub == "processes":
        procs = await get_processes(limit=getattr(args, "limit", 25))
        data = [p.model_dump() if hasattr(p, "model_dump") else dict(p) for p in procs]
        if as_json:
            out_json(data)
            return
        print_table(
            ["PID", "Name", "CPU %", "MEM %", "Status", "User"],
            [[p["pid"], p["name"], p["cpu_percent"], p["memory_percent"], p["status"], p.get("username", "")] for p in data],
        )
    elif sub == "kill":
        pid = getattr(args, "pid", None)
        if not pid:
            err("Provide a PID: csp system kill <pid>")
            return
        res = await kill_process(int(pid))
        if as_json:
            out_json(res)
        else:
            ok(res.get("message", f"Process {pid} terminated"))
    elif sub == "logs":
        cat = getattr(args, "category", "System") or "System"
        lines = getattr(args, "lines", 40) or 40
        res = await get_system_logs(lines=lines, category=cat)
        if as_json:
            out_json(res)
            return
        entries = res.get("entries", [])
        if not entries:
            info(f"No {cat} logs found on this host.")
            return
        for e in entries:
            print(f"[{e['time']}] [{e['level']}] [{e['source']}] {e['message']}")
    else:
        err(f"Unknown system subcommand: {sub}")


# ==============================================================================
# Service Commands
# ==============================================================================

async def cmd_service(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.controllers.service_controller import (
        ConfigSaveRequest,
        InstallRequest,
        ModeSwitchRequest,
        ServiceActionRequest,
        UninstallRequest,
        get_service_config,
        get_service_logs,
        install_service_endpoint,
        list_services,
        restart_service,
        save_service_config,
        start_service,
        stop_service,
        switch_service_mode,
        uninstall_service_endpoint,
    )

    sub = getattr(args, "sub", "list") or "list"
    name = getattr(args, "name", None)
    mode = getattr(args, "mode", None)
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "list":
            svcs = await list_services(db)
            if as_json:
                out_json(svcs)
                return
            print_table(
                ["Name", "Status", "Installed", "Mode", "Port", "CPU%", "Mem MB", "Version"],
                [
                    [
                        s["name"],
                        s["status"],
                        "yes" if s["installed"] else "no",
                        s["run_mode"],
                        s["default_port"],
                        s.get("cpu_percent", 0.0),
                        s.get("memory_mb", 0.0),
                        s.get("version", "") or "-",
                    ]
                    for s in svcs
                ],
            )
            return

        if not name:
            err(f"Service name required: csp service {sub} <name>")
            return

        if sub == "start":
            res = await start_service(name, ServiceActionRequest(mode=mode), db)
        elif sub == "stop":
            res = await stop_service(name, ServiceActionRequest(mode=mode), db)
        elif sub == "restart":
            res = await restart_service(name, ServiceActionRequest(mode=mode), db)
        elif sub == "install":
            res = await install_service_endpoint(name, InstallRequest(mode=mode or "native", version=getattr(args, "version", "latest")), db)
        elif sub == "uninstall":
            res = await uninstall_service_endpoint(name, UninstallRequest(mode=mode or "native"), db)
        elif sub == "mode":
            if not mode or mode not in ("native", "docker"):
                err("Provide mode: csp service mode <name> --mode native|docker")
                return
            res = await switch_service_mode(name, ModeSwitchRequest(mode=mode), db)
        elif sub == "logs":
            res = await get_service_logs(name, mode=mode, lines=getattr(args, "lines", 80), db=db)
            if as_json:
                out_json(res)
            else:
                print(res.get("logs", ""))
            return
        elif sub == "config":
            if getattr(args, "port", None) is not None:
                res = await save_service_config(name, ConfigSaveRequest(default_port=args.port), db)
            else:
                res = await get_service_config(name, db)
            if as_json:
                out_json(res)
            else:
                print(f"Config Path: {res.get('config_path')} (exists={res.get('exists')})")
                if res.get("content"):
                    print(res["content"][:2000])
                elif res.get("message"):
                    ok(res["message"])
            return
        else:
            err(f"Unknown service subcommand: {sub}")
            return

        if as_json:
            out_json(res)
        elif res.get("success"):
            ok(res.get("message") or f"{name} {sub} succeeded")
        else:
            warn(res.get("message") or f"{name} {sub} returned false")
            if res.get("command"):
                info(f"Run manually: {res['command']}")


# ==============================================================================
# Docker Commands
# ==============================================================================

async def cmd_docker(args: argparse.Namespace) -> None:
    from app.controllers.docker_controller import (
        DockerActionRequest,
        PullImageRequest,
        container_action,
        container_logs,
        get_docker_status,
        list_compose_stacks,
        list_containers,
        list_images,
        list_networks,
        list_volumes,
        pull_image,
    )

    sub = getattr(args, "sub", "ps") or "ps"
    target = getattr(args, "target", None)
    as_json = getattr(args, "json", False)

    if sub == "status":
        res = await get_docker_status()
        out_json(res) if as_json else print_table(["Key", "Value"], [[k, v] for k, v in res.items()])
    elif sub in ("ps", "containers"):
        items = await list_containers()
        if as_json:
            out_json(items)
            return
        print_table(
            ["ID", "Name", "Image", "Status", "Ports"],
            [[str(c.get("id", ""))[:12], c.get("name"), c.get("image"), c.get("status"), c.get("ports")] for c in items],
        )
    elif sub in ("start", "stop", "restart", "remove", "rm"):
        if not target:
            err(f"Container ID/name required: csp docker {sub} <container>")
            return
        act = "remove" if sub in ("remove", "rm") else sub
        res = await container_action(target, DockerActionRequest(action=act))
        out_json(res) if as_json else (ok(res.get("message", "Done")) if res.get("success") else err(res.get("message", "Failed")))
    elif sub == "logs":
        if not target:
            err("Container ID/name required: csp docker logs <container>")
            return
        res = await container_logs(target, lines=getattr(args, "lines", 100))
        out_json(res) if as_json else print(res.get("logs", ""))
    elif sub == "images":
        items = await list_images()
        out_json(items) if as_json else print_table(["ID", "Repository", "Tag", "Size"], [[str(i.get("id", ""))[:12], i.get("repository"), i.get("tag"), i.get("size")] for i in items])
    elif sub == "pull":
        if not target:
            err("Image name required: csp docker pull <image> [--tag latest]")
            return
        img_name, _, img_tag = target.partition(":")
        res = await pull_image(PullImageRequest(image=img_name, tag=img_tag or getattr(args, "tag", "latest")))
        out_json(res) if as_json else (ok(res.get("message", "Pulled")) if res.get("success") else err(res.get("message", "Pull failed")))
    elif sub == "volumes":
        items = await list_volumes()
        out_json(items) if as_json else print_table(["Name", "Driver", "Mountpoint"], [[v.get("name"), v.get("driver"), v.get("mountpoint")] for v in items])
    elif sub == "networks":
        items = await list_networks()
        out_json(items) if as_json else print_table(["ID", "Name", "Driver", "Scope"], [[str(n.get("id", ""))[:12], n.get("name"), n.get("driver"), n.get("scope")] for n in items])
    elif sub == "stacks":
        items = await list_compose_stacks()
        out_json(items) if as_json else print_table(["Name", "Status", "Config"], [[s.get("name"), s.get("status"), s.get("config_files")] for s in items])
    else:
        err(f"Unknown docker subcommand: {sub}")


# ==============================================================================
# Database Commands
# ==============================================================================

async def cmd_db(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.controllers.database_controller import (
        CreateDatabaseRequest,
        DbQueryRequest,
        create_database,
        create_database_backup,
        delete_database,
        execute_database_query,
        launch_phpmyadmin,
        list_backups,
        list_database_engines,
        list_databases,
        restore_backup,
    )

    sub = getattr(args, "sub", "list") or "list"
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "engines":
            items = await list_database_engines()
            out_json(items) if as_json else print_table(
                ["Engine", "Status", "Installed", "Mode", "Port", "Version"],
                [[e["name"], e["status"], "yes" if e["installed"] else "no", e["active_mode"], e["port"], e["native_version"] or "-"] for e in items],
            )
        elif sub == "list":
            items = await list_databases(db)
            out_json(items) if as_json else print_table(
                ["ID", "Name", "Engine", "User", "Host:Port", "Size MB", "Tables"],
                [[d["id"], d["name"], d["engine"], d["user"], f"{d['host']}:{d['port']}", d["size_mb"], d["tables_count"]] for d in items],
            )
        elif sub == "create":
            if not args.name:
                err("Database name required: csp db create <name> [--engine sqlite|mariadb|postgresql]")
                return
            req = CreateDatabaseRequest(
                name=args.name,
                engine=args.engine,
                user=args.user,
                password=args.password,
                host=args.host,
                port=args.port,
            )
            res = await create_database(req, db)
            out_json(res) if as_json else ok(f"Created database '{args.name}' ({args.engine})")
        elif sub == "delete":
            if not args.name:
                err("Database name required: csp db delete <name>")
                return
            res = await delete_database(args.name, db)
            out_json(res) if as_json else ok(res.get("message", f"Deleted {args.name}"))
        elif sub == "backup":
            if not args.name:
                err("Database name required: csp db backup <name>")
                return
            res = await create_database_backup(args.name, db)
            out_json(res) if as_json else ok(res.get("message", f"Backup created for {args.name}"))
        elif sub == "backups":
            items = await list_backups(db)
            out_json(items) if as_json else print_table(
                ["ID", "Filename", "Database", "Engine", "Size", "Time"],
                [[b["id"], b["filename"], b.get("database_name"), b["engine"], b["size"], b["time"]] for b in items],
            )
        elif sub == "restore":
            if not args.filename:
                err("Backup filename required: csp db restore <filename>")
                return
            res = await restore_backup(args.filename, db)
            out_json(res) if as_json else ok(res.get("message", f"Restored {args.filename}"))
        elif sub == "query":
            if not args.name or not args.sql:
                err("Usage: csp db query <db_name> --sql \"SELECT ...\"")
                return
            res = await execute_database_query(DbQueryRequest(database=args.name, engine=args.engine, query=args.sql))
            if as_json:
                out_json(res)
            else:
                cols = res.get("columns", [])
                rows = res.get("rows", [])
                if cols:
                    print_table(cols, rows)
                else:
                    ok(res.get("message", "Query executed"))
        elif sub == "phpmyadmin":
            res = await launch_phpmyadmin()
            out_json(res) if as_json else ok(f"phpMyAdmin: {res.get('url')} ({res.get('message')})")
        else:
            err(f"Unknown db subcommand: {sub}")


# ==============================================================================
# Deploy Commands
# ==============================================================================

async def cmd_deploy(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.controllers.deploy_controller import (
        CatalogInstallRequest,
        GitDeployRequest,
        control_app,
        delete_app,
        deploy_from_git,
        get_app_logs,
        get_catalog_status,
        install_catalog_app,
        list_deployed_apps,
    )

    sub = getattr(args, "sub", "apps") or "apps"
    target = getattr(args, "target", None)
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "apps":
            items = await list_deployed_apps(db)
            out_json(items) if as_json else print_table(
                ["ID", "Name", "Template", "Status", "Port", "Mode"],
                [[a.id, a.name, a.template_name, a.status, a.port, a.mode] for a in items],
            )
        elif sub == "catalog":
            items = await get_catalog_status()
            out_json(items) if as_json else print_table(
                ["App", "Installed", "Running", "Native", "Docker"],
                [[c["name"], "yes" if c["installed"] else "no", "yes" if c["running"] else "no", c["native_version"] or "-", "yes" if c["docker_installed"] else "no"] for c in items],
            )
        elif sub == "install":
            if not target:
                err("App name required: csp deploy install <app_name> [--mode native|docker] [--port 8080]")
                return
            res = await install_catalog_app(CatalogInstallRequest(app_name=target, mode=args.mode, port=args.port), db)
            out_json(res) if as_json else (ok(res.get("message", "Installed")) if res.get("success") else warn(res.get("message", "Check output")))
        elif sub == "git":
            if not target or not args.repo:
                err("Usage: csp deploy git <app_name> --repo <git_url> [--branch main] [--port 3000]")
                return
            res = await deploy_from_git(
                GitDeployRequest(
                    name=target,
                    repo_url=args.repo,
                    branch=args.branch,
                    port=args.port,
                    build_command=args.build_cmd,
                    mode=args.mode,
                ),
                db,
            )
            out_json(res) if as_json else (ok(res.get("message", "Deployed")) if res.get("success") else err(res.get("message", "Failed")))
        elif sub in ("start", "stop", "restart"):
            if not target or not str(target).isdigit():
                err(f"Numeric App ID required: csp deploy {sub} <app_id>")
                return
            res = await control_app(int(target), sub, db)
            out_json(res) if as_json else ok(res.get("message", f"App {target} {sub}ed"))
        elif sub == "delete":
            if not target or not str(target).isdigit():
                err("Numeric App ID required: csp deploy delete <app_id>")
                return
            res = await delete_app(int(target), db)
            out_json(res) if as_json else ok(res.get("message", f"App {target} deleted"))
        elif sub == "logs":
            if not target or not str(target).isdigit():
                err("Numeric App ID required: csp deploy logs <app_id>")
                return
            res = await get_app_logs(int(target), lines=args.lines, db=db)
            out_json(res) if as_json else print(res.get("logs", ""))
        else:
            err(f"Unknown deploy subcommand: {sub}")


# ==============================================================================
# Tunnel Commands
# ==============================================================================

async def cmd_tunnel(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.controllers.tunnel_controller import TunnelCreateRequest, create_tunnel, list_tunnels, stop_tunnel

    sub = getattr(args, "sub", "list") or "list"
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "list":
            items = await list_tunnels(db)
            out_json(items) if as_json else print_table(
                ["ID", "Name", "Provider", "Local Port", "Status", "Public URL"],
                [[t.id, t.name, t.tunnel_type, t.local_port, t.status, t.remote_url or "-"] for t in items],
            )
        elif sub == "create":
            if not args.name:
                err("Usage: csp tunnel create <name> [--port 8000] [--type cloudflare|ngrok]")
                return
            res = await create_tunnel(TunnelCreateRequest(name=args.name, tunnel_type=args.type, local_port=args.port), db)
            out_json(res) if as_json else ok(f"Tunnel '{args.name}' created -> {getattr(res, 'remote_url', '')}")
        elif sub == "stop":
            if not args.name:
                err("Tunnel ID/name required: csp tunnel stop <id>")
                return
            res = await stop_tunnel(args.name, db)
            out_json(res) if as_json else ok(f"Tunnel '{args.name}' stopped")
        else:
            err(f"Unknown tunnel subcommand: {sub}")


# ==============================================================================
# Firewall / Security Commands
# ==============================================================================

async def cmd_firewall(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.controllers.system_controller import add_firewall_rule, delete_firewall_rule, get_firewall_rules
    from app.schemas.server_stats import FirewallRuleCreate

    sub = getattr(args, "sub", "list") or "list"
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "list":
            rules = await get_firewall_rules(db)
            out_json(rules) if as_json else print_table(
                ["ID", "Name", "Port", "Protocol", "Action", "Dir", "OS"],
                [[r.get("id", "-"), r.get("name"), r.get("port"), r.get("protocol"), r.get("action"), r.get("direction", "IN"), r.get("os_type", "-")] for r in rules],
            )
        elif sub == "add":
            if not args.target:
                err("Port required: csp firewall add <port> [--protocol TCP|UDP] [--action ALLOW|DENY] [--name RuleName]")
                return
            rule_in = FirewallRuleCreate(
                name=args.name or f"Port {args.target}",
                port=str(args.target),
                protocol=args.protocol,
                action=args.action,
                direction=args.direction,
                enabled=True,
            )
            res = await add_firewall_rule(rule_in, db)
            out_json(res) if as_json else ok(res.get("os_result", {}).get("message", f"Rule added for port {args.target}"))
        elif sub == "delete":
            if not args.target:
                err("Rule ID or name required: csp firewall delete <id_or_name>")
                return
            res = await delete_firewall_rule(str(args.target), db)
            out_json(res) if as_json else ok(f"Firewall rule '{args.target}' deleted")
        elif sub == "backup":
            rules = await get_firewall_rules(db)
            out_file = args.file or "crosspanel-firewall-backup.json"
            Path(out_file).write_text(json.dumps({"rules": rules}, indent=2, default=str), encoding="utf-8")
            ok(f"Backed up {len(rules)} firewall rules to {out_file}")
        elif sub == "restore":
            in_file = args.file or args.target
            if not in_file or not os.path.isfile(in_file):
                err("Valid JSON backup file required: csp firewall restore <file.json>")
                return
            data = json.loads(Path(in_file).read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else data.get("rules", [])
            count = 0
            for r in items:
                if not r.get("port"):
                    continue
                await add_firewall_rule(
                    FirewallRuleCreate(
                        name=r.get("name") or f"Port {r['port']}",
                        port=str(r["port"]),
                        protocol=r.get("protocol") or "TCP",
                        action=r.get("action") or "ALLOW",
                        direction=r.get("direction") or "IN",
                        enabled=bool(r.get("enabled", True)),
                    ),
                    db,
                )
                count += 1
            ok(f"Restored {count} firewall rules from {in_file}")
        else:
            err(f"Unknown firewall subcommand: {sub}")


# ==============================================================================
# FTP Commands
# ==============================================================================

async def cmd_ftp(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.controllers.ftp_controller import list_accounts, list_connections
    from app.services.ftp_service import FtpServerManager

    sub = getattr(args, "sub", "status") or "status"
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "status":
            st = FtpServerManager.status()
            out_json(st) if as_json else print_table(["Key", "Value"], [[k, v] for k, v in st.items()])
        elif sub == "start":
            res = FtpServerManager.start(host=args.host, port=args.port)
            out_json(res) if as_json else ok(f"FTP server started on {args.host}:{args.port}")
        elif sub == "stop":
            res = FtpServerManager.stop()
            out_json(res) if as_json else ok("FTP server stopped")
        elif sub == "accounts":
            items = await list_accounts(db)
            out_json(items) if as_json else print_table(
                ["ID", "Username", "Home Dir", "Permissions", "Enabled"],
                [[a["id"], a["username"], a["home_dir"], a["permissions"], a["enabled"]] for a in items],
            )
        elif sub == "connections":
            items = await list_connections(db)
            out_json(items) if as_json else print_table(
                ["ID", "Name", "Protocol", "Host", "Port", "User"],
                [[c["id"], c["name"], c["protocol"], c["host"], c["port"], c["username"]] for c in items],
            )
        else:
            err(f"Unknown ftp subcommand: {sub}")


# ==============================================================================
# Files Commands
# ==============================================================================

async def cmd_files(args: argparse.Namespace) -> None:
    from app.services.file_service import FileService

    sub = getattr(args, "sub", "ls") or "ls"
    target = getattr(args, "target", None) or os.getcwd()
    as_json = getattr(args, "json", False)

    if sub == "ls":
        res = FileService.list_dir(target)
        items = res.get("items", []) if isinstance(res, dict) else res
        if as_json:
            out_json(items)
            return
        print_table(
            ["Type", "Size", "Perms", "Name"],
            [["DIR" if i.get("is_dir") else "FILE", i.get("size", 0), i.get("permissions", ""), i.get("name")] for i in items],
        )
    elif sub == "read":
        res = FileService.read_file(target)
        out_json(res) if as_json else print(res.get("content", ""))
    elif sub == "mkdir":
        res = FileService.create_directory(target)
        out_json(res) if as_json else ok(f"Directory created: {target}")
    elif sub == "rm":
        res = FileService.delete_paths([target])
        out_json(res) if as_json else ok(f"Removed: {target}")
    else:
        err(f"Unknown files subcommand: {sub}")


# ==============================================================================
# Users Commands
# ==============================================================================

async def cmd_users(args: argparse.Namespace) -> None:
    await _ensure_db()
    from app.models.user import User
    from app.services.auth_service import AuthService
    from sqlalchemy import select

    sub = getattr(args, "sub", "list") or "list"
    as_json = getattr(args, "json", False)

    async with AsyncSessionLocal() as db:
        if sub == "list":
            res = await db.execute(select(User))
            users = res.scalars().all()
            data = [{"id": u.id, "username": u.username, "email": u.email, "role": u.role, "is_active": u.is_active} for u in users]
            out_json(data) if as_json else print_table(
                ["ID", "Username", "Email", "Role", "Active"],
                [[u["id"], u["username"], u["email"], u["role"], u["is_active"]] for u in data],
            )
        elif sub == "create":
            if not args.username or not args.email or not args.password:
                err("Usage: csp users create --username <u> --email <e> --password <p> [--role admin|user]")
                return
            u = User(
                username=args.username,
                email=args.email,
                hashed_password=AuthService.hash_password(args.password),
                role=args.role,
                is_active=True,
            )
            db.add(u)
            await db.commit()
            ok(f"Created user '{args.username}' ({args.role})")
        elif sub == "delete":
            if not args.id:
                err("User ID required: csp users delete --id <user_id>")
                return
            res = await db.execute(select(User).where(User.id == int(args.id)))
            u = res.scalar_one_or_none()
            if not u:
                err(f"User {args.id} not found")
                return
            await db.delete(u)
            await db.commit()
            ok(f"Deleted user {args.id}")
        else:
            err(f"Unknown users subcommand: {sub}")


# ==============================================================================
# Automation Commands (Jenkins & Ansible)
# ==============================================================================

async def cmd_automation(args: argparse.Namespace) -> None:
    from app.services.ansible_service import AnsibleService
    from app.services.jenkins_service import JenkinsService

    sub = getattr(args, "sub", "")
    as_json = getattr(args, "json", False)

    if sub == "jenkins":
        if not args.url or not args.job:
            err("Usage: csp automation jenkins --url <jenkins_url> --job <job_name>")
            return
        res = await JenkinsService.trigger_build(args.url, args.job, args.username, args.token)
        out_json(res) if as_json else (ok(res.get("message", "Triggered")) if res.get("success") else err(res.get("message", "Failed")))
    elif sub == "ansible":
        if not args.playbook:
            err("Usage: csp automation ansible --playbook <path.yml>")
            return
        res = await AnsibleService.run_playbook(args.playbook)
        out_json(res) if as_json else print(res.get("output", res))
    else:
        err("Usage: csp automation <jenkins|ansible> ...")


# ==============================================================================
# Doctor & Installer
# ==============================================================================

async def cmd_doctor(as_json: bool = False) -> None:
    checks = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "csp_in_path": shutil.which("csp") or "not in PATH",
        "docker": shutil.which("docker") or "not installed",
        "brew": shutil.which("brew") or ("/opt/homebrew/bin/brew" if os.path.isfile("/opt/homebrew/bin/brew") else "not installed"),
        "systemctl": shutil.which("systemctl") or "not available",
        "ufw": shutil.which("ufw") or "not available",
        "pfctl": shutil.which("pfctl") or "not available",
        "git": shutil.which("git") or "not installed",
        "node": shutil.which("node") or "not installed",
    }
    if as_json:
        out_json(checks)
    else:
        print_table(["Component", "Status / Path"], [[k, v] for k, v in checks.items()])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csp",
        description="CrossPanel CLI (csp) — Control all DevOps services across Linux, macOS, and Windows",
    )
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    subparsers = parser.add_subparsers(dest="command")

    # status
    p_status = subparsers.add_parser("status", help="Show live system status summary")
    p_status.add_argument("--json", action="store_true")

    # menu
    subparsers.add_parser("menu", help="Interactive terminal control menu")

    # system
    p_sys = subparsers.add_parser("system", help="System telemetry, processes, hardware, logs")
    p_sys.add_argument("sub", nargs="?", default="stats", choices=["stats", "hardware", "processes", "kill", "logs"])
    p_sys.add_argument("pid", nargs="?", help="PID for kill")
    p_sys.add_argument("--category", default="System", help="Log category: System | Service | Website")
    p_sys.add_argument("--lines", type=int, default=40)
    p_sys.add_argument("--limit", type=int, default=25)
    p_sys.add_argument("--json", action="store_true")

    # service
    p_svc = subparsers.add_parser("service", help="Manage OS & Docker services")
    p_svc.add_argument("sub", nargs="?", default="list", choices=["list", "start", "stop", "restart", "install", "uninstall", "mode", "logs", "config"])
    p_svc.add_argument("name", nargs="?", help="Service name (nginx, php-fpm, mariadb, redis, etc.)")
    p_svc.add_argument("--mode", choices=["native", "docker"], help="Execution mode")
    p_svc.add_argument("--version", default="latest")
    p_svc.add_argument("--port", type=int, help="Update default port")
    p_svc.add_argument("--lines", type=int, default=80)
    p_svc.add_argument("--json", action="store_true")

    # docker
    p_doc = subparsers.add_parser("docker", help="Manage Docker containers, images, volumes, networks")
    p_doc.add_argument("sub", nargs="?", default="ps", choices=["status", "ps", "containers", "start", "stop", "restart", "rm", "remove", "logs", "images", "pull", "volumes", "networks", "stacks"])
    p_doc.add_argument("target", nargs="?", help="Container ID/name or image name")
    p_doc.add_argument("--tag", default="latest")
    p_doc.add_argument("--lines", type=int, default=100)
    p_doc.add_argument("--json", action="store_true")

    # db
    p_db = subparsers.add_parser("db", aliases=["database"], help="Manage databases, engines, backups, SQL")
    p_db.add_argument("sub", nargs="?", default="list", choices=["engines", "list", "create", "delete", "backup", "backups", "restore", "query", "phpmyadmin"])
    p_db.add_argument("name", nargs="?", help="Database name")
    p_db.add_argument("--engine", default="sqlite")
    p_db.add_argument("--user", default="root")
    p_db.add_argument("--password", default="")
    p_db.add_argument("--host", default="127.0.0.1")
    p_db.add_argument("--port", type=int, default=None)
    p_db.add_argument("--sql", default=None)
    p_db.add_argument("--filename", default=None)
    p_db.add_argument("--json", action="store_true")

    # deploy
    p_dep = subparsers.add_parser("deploy", help="Manage Git & catalog app deployments")
    p_dep.add_argument("sub", nargs="?", default="apps", choices=["apps", "catalog", "install", "git", "start", "stop", "restart", "delete", "logs"])
    p_dep.add_argument("target", nargs="?", help="App name or numeric ID")
    p_dep.add_argument("--repo", help="Git repository URL")
    p_dep.add_argument("--branch", default="main")
    p_dep.add_argument("--port", type=int, default=3000)
    p_dep.add_argument("--mode", default="native", choices=["native", "docker"])
    p_dep.add_argument("--build-cmd", default=None)
    p_dep.add_argument("--lines", type=int, default=80)
    p_dep.add_argument("--json", action="store_true")

    # tunnel
    p_tun = subparsers.add_parser("tunnel", help="Manage Cloudflare & Ngrok network tunnels")
    p_tun.add_argument("sub", nargs="?", default="list", choices=["list", "create", "stop"])
    p_tun.add_argument("name", nargs="?", help="Tunnel name or ID")
    p_tun.add_argument("--port", type=int, default=8000)
    p_tun.add_argument("--type", default="cloudflare", choices=["cloudflare", "ngrok"])
    p_tun.add_argument("--json", action="store_true")

    # firewall / security
    p_fw = subparsers.add_parser("firewall", aliases=["security"], help="Manage OS firewall rules & backups")
    p_fw.add_argument("sub", nargs="?", default="list", choices=["list", "add", "delete", "backup", "restore"])
    p_fw.add_argument("target", nargs="?", help="Port, rule ID/name, or backup file")
    p_fw.add_argument("--protocol", default="TCP", choices=["TCP", "UDP", "ANY"])
    p_fw.add_argument("--action", default="ALLOW", choices=["ALLOW", "DENY"])
    p_fw.add_argument("--direction", default="IN", choices=["IN", "OUT"])
    p_fw.add_argument("--name", default=None)
    p_fw.add_argument("--file", default=None)
    p_fw.add_argument("--json", action="store_true")

    # ftp
    p_ftp = subparsers.add_parser("ftp", help="Manage FTP/SFTP server, accounts, connections")
    p_ftp.add_argument("sub", nargs="?", default="status", choices=["status", "start", "stop", "accounts", "connections"])
    p_ftp.add_argument("--host", default="0.0.0.0")
    p_ftp.add_argument("--port", type=int, default=2121)
    p_ftp.add_argument("--json", action="store_true")

    # files
    p_files = subparsers.add_parser("files", help="Manage host files & directories")
    p_files.add_argument("sub", nargs="?", default="ls", choices=["ls", "read", "mkdir", "rm"])
    p_files.add_argument("target", nargs="?", help="File or directory path")
    p_files.add_argument("--json", action="store_true")

    # users
    p_usr = subparsers.add_parser("users", help="Manage CrossPanel users")
    p_usr.add_argument("sub", nargs="?", default="list", choices=["list", "create", "delete"])
    p_usr.add_argument("--id", type=int, default=None)
    p_usr.add_argument("--username", default=None)
    p_usr.add_argument("--email", default=None)
    p_usr.add_argument("--password", default=None)
    p_usr.add_argument("--role", default="user", choices=["admin", "user"])
    p_usr.add_argument("--json", action="store_true")

    # automation
    p_auto = subparsers.add_parser("automation", help="Run Jenkins pipelines & Ansible playbooks")
    p_auto.add_argument("sub", choices=["jenkins", "ansible"])
    p_auto.add_argument("--url", default=None)
    p_auto.add_argument("--job", default=None)
    p_auto.add_argument("--username", default=None)
    p_auto.add_argument("--token", default=None)
    p_auto.add_argument("--playbook", default=None)
    p_auto.add_argument("--json", action="store_true")

    # doctor & install-cli
    p_doc_cmd = subparsers.add_parser("doctor", help="Check system tools and `csp` PATH setup")
    p_doc_cmd.add_argument("--json", action="store_true")
    subparsers.add_parser("install-cli", help="Install `csp` launcher globally into OS PATH")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    cmd = args.command
    if not cmd:
        asyncio.run(cmd_overview(as_json=args.json))
        return
    if cmd == "status":
        asyncio.run(cmd_system(argparse.Namespace(sub="stats", json=args.json)))
    elif cmd == "menu":
        asyncio.run(cmd_menu())
    elif cmd == "system":
        asyncio.run(cmd_system(args))
    elif cmd == "service":
        asyncio.run(cmd_service(args))
    elif cmd == "docker":
        asyncio.run(cmd_docker(args))
    elif cmd in ("db", "database"):
        asyncio.run(cmd_db(args))
    elif cmd == "deploy":
        asyncio.run(cmd_deploy(args))
    elif cmd == "tunnel":
        asyncio.run(cmd_tunnel(args))
    elif cmd in ("firewall", "security"):
        asyncio.run(cmd_firewall(args))
    elif cmd == "ftp":
        asyncio.run(cmd_ftp(args))
    elif cmd == "files":
        asyncio.run(cmd_files(args))
    elif cmd == "users":
        asyncio.run(cmd_users(args))
    elif cmd == "automation":
        asyncio.run(cmd_automation(args))
    elif cmd == "doctor":
        asyncio.run(cmd_doctor(as_json=args.json))
    elif cmd == "install-cli":
        paths = install_cli_global()
        ok(f"Installed `csp` CLI launchers: {', '.join(paths)}")


if __name__ == "__main__":
    main()
