import asyncio
import glob
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import psutil
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.ai import AiConversation, AiMessage, AiProvider, AiUsageLog
from app.models.settings import (
    CronTask,
    DatabaseBackup,
    FirewallRule,
    FtpAccount,
    LocalDnsRecord,
    ManagedDatabase,
    ManagedService,
    SSLCertificate,
    SystemSetting,
    TunnelConfig,
    Website,
)
from app.services.log_service import append_panel_log
from app.services.package_manager import PackageManagerService, get_os_type
from app.services.task_queue import TaskQueueManager

# ---------------------------------------------------------------------------
# Provider Presets & Defaults
# ---------------------------------------------------------------------------

AI_PROVIDER_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "ollama",
        "name": "Ollama",
        "category": "local",
        "protocol": "ollama",
        "description": "Run open-source LLMs locally (Llama 3.2, Qwen 2.5 Coder, DeepSeek R1, Gemma 3, Mistral) with zero API cost.",
        "default_base_url": "http://127.0.0.1:11434",
        "requires_api_key": False,
        "api_key_placeholder": "Optional (leave empty for local Ollama)",
        "default_model": "llama3.2",
        "suggested_models": [
            "llama3.2",
            "qwen2.5-coder:7b",
            "deepseek-r1:8b",
            "gemma3:4b",
            "mistral",
            "phi4",
        ],
        "docs_url": "https://ollama.com",
    },
    {
        "id": "agy",
        "name": "Antigravity",
        "category": "local",
        "protocol": "agy",
        "description": "Google Antigravity agentic CLI runtime installed on this host. Runs prompts via `agy --print`.",
        "default_base_url": "local://agy",
        "requires_api_key": False,
        "api_key_placeholder": "Authenticated via `agy` CLI keyring",
        "default_model": "auto",
        "suggested_models": [
            "auto",
            "gemini-2.5-pro",
            "gemini-2.5-flash",
            "claude-sonnet-4",
        ],
        "docs_url": "https://antigravity.google/docs/cli/reference",
    },
    {
        "id": "openai",
        "name": "ChatGPT",
        "category": "cloud",
        "protocol": "openai",
        "description": "Official OpenAI API supporting GPT-4o, GPT-4.1, o3-mini, and o4-mini models.",
        "default_base_url": "https://api.openai.com/v1",
        "requires_api_key": True,
        "api_key_placeholder": "sk-proj-...",
        "default_model": "gpt-4o-mini",
        "suggested_models": [
            "gpt-4o",
            "gpt-4o-mini",
            "gpt-4.1",
            "gpt-4.1-mini",
            "o4-mini",
            "o3-mini",
        ],
        "docs_url": "https://platform.openai.com/api-keys",
    },
    {
        "id": "anthropic",
        "name": "Claude AI",
        "category": "cloud",
        "protocol": "anthropic",
        "description": "Official Anthropic Messages API supporting Claude Sonnet 4, Claude Opus 4, and Claude 3.5 Haiku.",
        "default_base_url": "https://api.anthropic.com",
        "requires_api_key": True,
        "api_key_placeholder": "sk-ant-api03-...",
        "default_model": "claude-sonnet-4-20250514",
        "suggested_models": [
            "claude-sonnet-4-20250514",
            "claude-opus-4-20250514",
            "claude-3-7-sonnet-latest",
            "claude-3-5-sonnet-latest",
            "claude-3-5-haiku-latest",
        ],
        "docs_url": "https://console.anthropic.com/settings/keys",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "category": "cloud",
        "protocol": "openai",
        "description": "DeepSeek API supporting DeepSeek-V3 (deepseek-chat) and DeepSeek-R1 (deepseek-reasoner).",
        "default_base_url": "https://api.deepseek.com/v1",
        "requires_api_key": True,
        "api_key_placeholder": "sk-...",
        "default_model": "deepseek-chat",
        "suggested_models": [
            "deepseek-chat",
            "deepseek-reasoner",
        ],
        "docs_url": "https://platform.deepseek.com/api_keys",
    },
    {
        "id": "gemini",
        "name": "Google Gemini API",
        "category": "cloud",
        "protocol": "gemini",
        "description": "Google AI Studio Gemini API supporting Gemini 2.5 Pro, Gemini 2.5 Flash, and Gemini 2.0 Flash.",
        "default_base_url": "https://generativelanguage.googleapis.com/v1beta",
        "requires_api_key": True,
        "api_key_placeholder": "AIzaSy...",
        "default_model": "gemini-2.5-flash",
        "suggested_models": [
            "gemini-2.5-pro",
            "gemini-2.5-flash",
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
        ],
        "docs_url": "https://aistudio.google.com/apikey",
    },
    {
        "id": "groq",
        "name": "Groq Cloud",
        "category": "cloud",
        "protocol": "openai",
        "description": "Ultra-fast inference for Llama 3.3, DeepSeek R1 Distill, and Qwen via OpenAI-compatible API.",
        "default_base_url": "https://api.groq.com/openai/v1",
        "requires_api_key": True,
        "api_key_placeholder": "gsk_...",
        "default_model": "llama-3.3-70b-versatile",
        "suggested_models": [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "deepseek-r1-distill-llama-70b",
            "qwen-qwq-32b",
        ],
        "docs_url": "https://console.groq.com/keys",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "category": "cloud",
        "protocol": "openai",
        "description": "Unified gateway to 200+ models (OpenAI, Claude, DeepSeek, Gemini, Llama, Qwen) with one API key.",
        "default_base_url": "https://openrouter.ai/api/v1",
        "requires_api_key": True,
        "api_key_placeholder": "sk-or-v1-...",
        "default_model": "openai/gpt-4o-mini",
        "suggested_models": [
            "openai/gpt-4o-mini",
            "openai/gpt-4o",
            "anthropic/claude-sonnet-4",
            "deepseek/deepseek-chat-v3-0324",
            "google/gemini-2.5-flash",
        ],
        "docs_url": "https://openrouter.ai/keys",
    },
    {
        "id": "xai",
        "name": "xAI (Grok)",
        "category": "cloud",
        "protocol": "openai",
        "description": "xAI API for Grok 3 and Grok 3 Mini models.",
        "default_base_url": "https://api.x.ai/v1",
        "requires_api_key": True,
        "api_key_placeholder": "xai-...",
        "default_model": "grok-3-mini",
        "suggested_models": ["grok-3", "grok-3-mini", "grok-2-latest"],
        "docs_url": "https://console.x.ai",
    },
    {
        "id": "mistral",
        "name": "Mistral AI",
        "category": "cloud",
        "protocol": "openai",
        "description": "Mistral Large, Mistral Small, and Codestral API.",
        "default_base_url": "https://api.mistral.ai/v1",
        "requires_api_key": True,
        "api_key_placeholder": "Mistral API key",
        "default_model": "mistral-small-latest",
        "suggested_models": ["mistral-large-latest", "mistral-small-latest", "codestral-latest"],
        "docs_url": "https://console.mistral.ai/api-keys",
    },
    {
        "id": "custom",
        "name": "Custom OpenAI-Compatible API",
        "category": "custom",
        "protocol": "openai",
        "description": "Connect LM Studio, vLLM, LocalAI, Together AI, Fireworks, or any OpenAI-compatible gateway.",
        "default_base_url": "http://127.0.0.1:1234/v1",
        "requires_api_key": False,
        "api_key_placeholder": "Optional Bearer token",
        "default_model": "default",
        "suggested_models": [],
        "docs_url": "",
    },
]

PRESET_BY_ID: Dict[str, Dict[str, Any]] = {p["id"]: p for p in AI_PROVIDER_PRESETS}

POPULAR_OLLAMA_MODELS: List[Dict[str, str]] = [
    {"name": "llama3.2", "size": "2.0 GB", "desc": "Meta Llama 3.2 3B — fast general assistant"},
    {"name": "qwen2.5-coder:7b", "size": "4.7 GB", "desc": "Qwen 2.5 Coder 7B — DevOps, scripts & code"},
    {"name": "deepseek-r1:8b", "size": "4.9 GB", "desc": "DeepSeek R1 8B — step-by-step reasoning"},
    {"name": "gemma3:4b", "size": "3.3 GB", "desc": "Google Gemma 3 4B — balanced & concise"},
    {"name": "mistral", "size": "4.1 GB", "desc": "Mistral 7B — strong instruction following"},
    {"name": "phi4-mini", "size": "2.5 GB", "desc": "Microsoft Phi-4 Mini — lightweight diagnostics"},
]

DEFAULT_AI_SETTINGS: Dict[str, Any] = {
    "default_provider_id": None,
    "default_model": "",
    "language": "English",
    "temperature": 0.4,
    "max_tokens": 2048,
    "auto_context": True,
    "require_write_confirmation": True,
    "system_prompt": (
        "You are CrossPanel AI, a senior DevOps & server operations assistant integrated into CrossPanel. "
        "Always analyze live server evidence first, give concrete actionable diagnostics grounded in real data, "
        "and request explicit confirmation before executing any destructive or write-class operation."
    ),
    "enabled_tools": [
        "Get System Resources",
        "Get Top 10 Processes",
        "Get Public IP",
        "Security Baseline Scan",
        "List Websites",
        "Get Website Config",
        "List Databases",
        "List Database Backups",
        "Get Service Status",
        "List Docker Containers",
        "List Tunnels",
        "List SSL Certificates",
        "List DNS Records",
        "List FTP Accounts",
        "List Cron Jobs",
        "List Port Rules",
        "Recent Panel Logs",
        "List Directory",
        "Read File",
        "Glob Find",
        "Grep Search",
        "Read Only Command",
    ],
    "quota_daily_messages": 1000,
    "quota_monthly_tokens": 2000000,
    "quota_daily_tool_calls": 5000,
}

DEFAULT_AI_SKILLS: List[Dict[str, Any]] = [
    {
        "id": "server-troubleshoot",
        "name": "CrossPanel Server Diagnostics",
        "category": "Diagnostics",
        "description": "Diagnose high CPU/RAM load, slow services, disk saturation, and broken reverse proxies using live system telemetry.",
        "instructions": "Prioritize inspecting live CPU/RAM/disk usage, top processes, running services, and recent panel logs. Provide root-cause analysis and exact safe remediation commands.",
        "starter_prompt": "Run a full server health check (CPU, RAM, disk, top processes, and panel logs) and flag any bottlenecks.",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "website-ssl-ops",
        "name": "Website, Nginx & SSL Troubleshooter",
        "category": "Website",
        "description": "Resolve 403/404/500/502/503 errors, reverse proxy misconfigurations, DNS mismatches, and SSL certificate renewals.",
        "instructions": "Inspect active websites, upstream target ports, proxy headers, SSL certificate expiry, and DNS records before suggesting Nginx/Apache configuration changes.",
        "starter_prompt": "Audit my configured websites, reverse proxies, and SSL certificates for misconfigurations or upcoming expirations.",
        "enabled": True,
        "builtin": True,
    },
    {
        "id": "database-advisor",
        "name": "Database & Backup Advisor",
        "category": "Database",
        "description": "Review MariaDB/MySQL/PostgreSQL/Redis instances, backup schedules, slow queries, and safe schema changes.",
        "instructions": "Always recommend creating a fresh backup before any DDL or destructive SQL operation. Inspect existing databases and recent backups first.",
        "starter_prompt": "Inspect all managed databases and recent backups, and recommend a safe backup & maintenance checklist.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "docker-deploy-ops",
        "name": "Docker & Deployment Engineer",
        "category": "Containers",
        "description": "Debug crashing containers, Docker Compose stacks, port conflicts, tunnel exposure, and CI/CD rollouts.",
        "instructions": "Check running/exited containers, port bindings, tunnels, and deployment logs. Prefer non-destructive restarts and health checks.",
        "starter_prompt": "Inspect my Docker containers and port bindings, and identify any stopped, unhealthy, or conflicting containers.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "security-hardening",
        "name": "Security, Firewall & WAF Hardening",
        "category": "Security",
        "description": "Audit exposed ports, firewall rules, WAF policies, SSH hardening, and TLS posture without locking out admin access.",
        "instructions": "Never recommend firewall rules that could lock out SSH or panel access. Highlight high-risk findings first with concrete hardening steps.",
        "starter_prompt": "Perform a security baseline & firewall audit on this server and rank findings by severity.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "perf-tuner",
        "name": "Linux & macOS Performance Tuner",
        "category": "Diagnostics",
        "description": "Optimize kernel limits, file descriptors, memory pressure, swap usage, and worker concurrency for production workloads.",
        "instructions": "Analyze CPU core count, RAM utilization, load average, and active processes. Recommend conservative, reversible tuning parameters tailored to the detected OS.",
        "starter_prompt": "Analyze my host CPU/RAM profile and suggest optimal Nginx, database, and OS concurrency tuning.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "log-root-cause",
        "name": "Log & Incident Root-Cause Analyst",
        "category": "Diagnostics",
        "description": "Correlate panel logs, HTTP status spikes, stack traces, and service crashes into a concise incident timeline.",
        "instructions": "Inspect recent panel and service logs, group recurring error signatures, separate symptoms from root causes, and output a clear timeline with verification steps.",
        "starter_prompt": "Analyze recent CrossPanel logs and summarize any errors, warnings, or recurring failure patterns.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "wordpress-php-ops",
        "name": "WordPress & PHP-FPM Specialist",
        "category": "Website",
        "description": "Troubleshoot WordPress white screens, PHP-FPM pool exhaustion, WP-CLI automation, caching, and plugin conflicts.",
        "instructions": "Check PHP-FPM status, website root paths, memory_limit/max_execution_time, OPcache, and safe non-destructive WP-CLI diagnostic commands before suggesting edits.",
        "starter_prompt": "Review my web/PHP stack and give a checklist for hardening and speeding up WordPress & PHP-FPM sites.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "node-frontend-ops",
        "name": "Node.js, Bun & SSR App Ops",
        "category": "Website",
        "description": "Debug Next.js, Vite, Express, FastAPI, PM2, and reverse-proxied app deployments including WebSocket upgrades.",
        "instructions": "Verify upstream app ports, reverse proxy WebSocket headers (Upgrade/Connection), environment variables, and process manager stability.",
        "starter_prompt": "Check my proxy projects and explain how to fix WebSocket, CORS, or 502 upstream issues cleanly.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "sql-query-optimizer",
        "name": "SQL Query & Index Optimizer",
        "category": "Database",
        "description": "Rewrite slow SELECT/JOIN queries, design composite indexes, and size InnoDB/PostgreSQL connection pools safely.",
        "instructions": "Explain query execution plans (EXPLAIN), recommend covering/composite indexes with exact CREATE INDEX statements, and warn about table locks on large tables.",
        "starter_prompt": "Help me optimize a slow SQL query and design the right indexes without locking production tables.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "k8s-terraform-infra",
        "name": "Kubernetes & Terraform Architect",
        "category": "Containers",
        "description": "Author and review Kubernetes manifests, Helm values, rollout debugging, and safe Terraform plan/apply workflows.",
        "instructions": "Always validate manifests and run dry-run/plan before apply. Include readiness/liveness probes, resource requests/limits, and rollback strategies.",
        "starter_prompt": "Review my container workload and generate a production-ready Kubernetes Deployment or Terraform plan checklist.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "dns-ssl-architect",
        "name": "DNS & SSL/TLS Architecture Expert",
        "category": "Security",
        "description": "Configure A/AAAA/CNAME/MX/TXT/SPF/DKIM/DMARC records, Cloudflare proxy modes, and automated Let's Encrypt renewals.",
        "instructions": "Compare local DNS records, public IP, and SSL certificate expiry dates. Spot DNS propagation conflicts, proxied CNAME pitfalls, and HTTP-01 vs DNS-01 challenges.",
        "starter_prompt": "Check my DNS records, public IP, and SSL certificates for any mismatches or renewal risks.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "tunnel-proxy-architect",
        "name": "Tunnel & Remote Access Specialist",
        "category": "Networking",
        "description": "Configure and troubleshoot Cloudflare Named Tunnels, Ngrok endpoints, and FRP (frps/frpc) NAT traversal.",
        "instructions": "Inspect active CrossPanel tunnels, local target ports, and remote domains. Verify whether local services are listening before diagnosing tunnel errors.",
        "starter_prompt": "Inspect my configured Cloudflare, Ngrok, and FRP tunnels and check if all target ports are healthy.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "cron-backup-dr",
        "name": "Cron, Backup & Disaster Recovery Planner",
        "category": "Automation",
        "description": "Design automated cron backup schedules, retention policies, off-site sync, and tested restore procedures.",
        "instructions": "Audit existing cron tasks and database backups. Recommend clean cron expressions with lock files, logging, and automated retention cleanup.",
        "starter_prompt": "Audit my cron jobs and database backups and suggest a reliable 3-2-1 backup & recovery schedule.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "cicd-git-release",
        "name": "CI/CD, Git & Ansible Automation",
        "category": "Automation",
        "description": "Build idempotent Ansible playbooks, Jenkins pipelines, Git push-to-deploy webhooks, and zero-downtime rollbacks.",
        "instructions": "Ensure all automation scripts and Ansible tasks are idempotent, never hardcode secrets, and include pre-deploy health checks and rollback hooks.",
        "starter_prompt": "Help me design a zero-downtime Git deploy pipeline or idempotent Ansible playbook for my server.",
        "enabled": False,
        "builtin": True,
    },
    {
        "id": "chatops-incident-comms",
        "name": "ChatOps & Incident Alerting Strategist",
        "category": "Automation",
        "description": "Format concise, high-signal operational summaries and incident alerts for Telegram, Discord, Slack, and Teams.",
        "instructions": "Produce crisp, scannable incident or status updates with severity, affected services, key metrics, root cause, and next actions suitable for ChatOps channels.",
        "starter_prompt": "Generate a concise live server status report formatted cleanly for our ChatOps team channel.",
        "enabled": False,
        "builtin": True,
    },
]

DEFAULT_CHATOPS_CHANNELS: List[Dict[str, Any]] = [
    {
        "id": "telegram",
        "type": "telegram",
        "name": "Telegram",
        "description": "Send alerts & live server reports via Telegram Bot API.",
        "enabled": False,
        "display_name": "",
        "bot_token": "",
        "chat_id": "",
        "webhook_url": "",
        "secret": "",
        "read_only": True,
        "last_status": "not_configured",
        "last_message": "",
        "last_tested_at": None,
    },
    {
        "id": "discord",
        "type": "discord",
        "name": "Discord",
        "description": "Post rich operational messages to a Discord channel webhook.",
        "enabled": False,
        "display_name": "",
        "bot_token": "",
        "chat_id": "",
        "webhook_url": "",
        "secret": "",
        "read_only": True,
        "last_status": "not_configured",
        "last_message": "",
        "last_tested_at": None,
    },
    {
        "id": "slack",
        "type": "slack",
        "name": "Slack",
        "description": "Deliver server summaries and notifications via Slack Incoming Webhook.",
        "enabled": False,
        "display_name": "",
        "bot_token": "",
        "chat_id": "",
        "webhook_url": "",
        "secret": "",
        "read_only": True,
        "last_status": "not_configured",
        "last_message": "",
        "last_tested_at": None,
    },
    {
        "id": "teams",
        "type": "teams",
        "name": "Microsoft Teams",
        "description": "Send incident reports to Microsoft Teams Workflows / Incoming Webhook.",
        "enabled": False,
        "display_name": "",
        "bot_token": "",
        "chat_id": "",
        "webhook_url": "",
        "secret": "",
        "read_only": True,
        "last_status": "not_configured",
        "last_message": "",
        "last_tested_at": None,
    },
    {
        "id": "lark",
        "type": "lark",
        "name": "Lark / Feishu",
        "description": "Notify ops groups via Lark or Feishu Custom Bot Webhook.",
        "enabled": False,
        "display_name": "",
        "bot_token": "",
        "chat_id": "",
        "webhook_url": "",
        "secret": "",
        "read_only": True,
        "last_status": "not_configured",
        "last_message": "",
        "last_tested_at": None,
    },
    {
        "id": "webhook",
        "type": "webhook",
        "name": "Custom Webhook",
        "description": "POST structured JSON payloads with optional X-CrossPanel-Secret header.",
        "enabled": False,
        "display_name": "",
        "bot_token": "",
        "chat_id": "",
        "webhook_url": "",
        "secret": "",
        "read_only": True,
        "last_status": "not_configured",
        "last_message": "",
        "last_tested_at": None,
    },
]

LIVE_SERVER_TOOLS: List[Dict[str, Any]] = [
    {"name": "Get System Resources", "group": "System", "write": False, "executable": True, "description": "Live CPU usage, load average, RAM, disk space, hostname, OS, and uptime.", "args": "{}", "safety": "Read-only live server telemetry."},
    {"name": "Get Top 10 Processes", "group": "System", "write": False, "executable": True, "description": "Top 10 running processes sorted by CPU and memory usage with PID and user.", "args": "{}", "safety": "Read-only process inspection."},
    {"name": "Get Public IP", "group": "System", "write": False, "executable": True, "description": "Compare local network IP with public egress IP for DNS, SSL, and firewall checks.", "args": "{}", "safety": "Read-only network diagnostic."},
    {"name": "Security Baseline Scan", "group": "System", "write": False, "executable": True, "description": "Live audit of firewall rules, SSL expirations, active tunnels, and panel security state.", "args": "{}", "safety": "Read-only baseline check; never modifies rules."},
    {"name": "Recent Panel Logs", "group": "System", "write": False, "executable": True, "description": "Read recent CrossPanel audit and service log entries.", "args": '{"lines": 40}', "safety": "Read-only log tail."},
    {"name": "List Websites", "group": "Website", "write": False, "executable": True, "description": "List CrossPanel websites and proxy projects with domains, engines, ports, and SSL flags.", "args": '{"search": ""}', "safety": "Read-only database query."},
    {"name": "Get Website Config", "group": "Website", "write": False, "executable": True, "description": "Inspect website target, root path, runtime, and stored virtual host config.", "args": '{"domain": ""}', "safety": "Read-only configuration lookup."},
    {"name": "List Databases", "group": "Database", "write": False, "executable": True, "description": "List panel-managed databases (MariaDB, PostgreSQL, SQLite, Redis, MongoDB) and hosts.", "args": "{}", "safety": "Read-only metadata listing."},
    {"name": "List Database Backups", "group": "Database", "write": False, "executable": True, "description": "List recorded database backup archives, sizes, and timestamps.", "args": "{}", "safety": "Read-only backup listing."},
    {"name": "Get Service Status", "group": "Services", "write": False, "executable": True, "description": "Detect installation, version, and running status for system services (nginx, mysql, docker, ollama, etc.).", "args": '{"services": ["nginx", "mariadb", "postgresql", "redis", "docker"]}', "safety": "Read-only service probe."},
    {"name": "Restart Service", "group": "Services", "write": True, "executable": True, "description": "Restart a native panel-managed service via systemctl/brew/Windows SCM.", "args": '{"service": "nginx"}', "safety": "Write operation; may briefly interrupt traffic. Explicit confirmation required."},
    {"name": "Stop Service", "group": "Services", "write": True, "executable": True, "description": "Stop a running native panel-managed service.", "args": '{"service": "nginx"}', "safety": "Write operation; stops service availability. Explicit confirmation required."},
    {"name": "List Docker Containers", "group": "Containers", "write": False, "executable": True, "description": "List Docker containers with image, status, and port bindings.", "args": "{}", "safety": "Read-only Docker CLI query."},
    {"name": "List Tunnels", "group": "Network", "write": False, "executable": True, "description": "List Cloudflare, Ngrok, and FRP tunnels with local ports, status, and remote URLs.", "args": "{}", "safety": "Read-only tunnel listing."},
    {"name": "List SSL Certificates", "group": "DNS & SSL", "write": False, "executable": True, "description": "List SSL certificates with issuer, status, auto-renew, and expiration date.", "args": "{}", "safety": "Read-only SSL inspection."},
    {"name": "List DNS Records", "group": "DNS & SSL", "write": False, "executable": True, "description": "List local DNS zones and records managed by CrossPanel.", "args": "{}", "safety": "Read-only DNS listing."},
    {"name": "List FTP Accounts", "group": "FTP & Cron", "write": False, "executable": True, "description": "List configured FTP accounts, home directories, and enabled states.", "args": "{}", "safety": "Read-only FTP listing."},
    {"name": "List Cron Jobs", "group": "FTP & Cron", "write": False, "executable": True, "description": "List scheduled cron jobs, schedules, and last execution status.", "args": "{}", "safety": "Read-only cron listing."},
    {"name": "List Port Rules", "group": "Security", "write": False, "executable": True, "description": "List panel-managed firewall port rules (port, protocol, action, direction).", "args": "{}", "safety": "Read-only firewall inspection."},
    {"name": "List Directory", "group": "Files", "write": False, "executable": True, "description": "List files and folders inside a workspace/data directory.", "args": '{"path": "."}', "safety": "Read-only directory listing; sensitive system paths restricted."},
    {"name": "Glob Find", "group": "Files", "write": False, "executable": True, "description": "Find files matching a glob pattern within the workspace or data directory.", "args": '{"pattern": "**/*.conf", "path": "."}', "safety": "Read-only filename match."},
    {"name": "Grep Search", "group": "Files", "write": False, "executable": True, "description": "Search text or regex patterns across project/config files.", "args": '{"pattern": "error", "path": "."}', "safety": "Read-only content search."},
    {"name": "Read File", "group": "Files", "write": False, "executable": True, "description": "Read up to 200 lines of a text file safely.", "args": '{"path": "README.md", "offset": 1, "limit": 100}', "safety": "Read-only file view; blocks private keys and shadow files."},
    {"name": "Read Only Command", "group": "Commands", "write": False, "executable": True, "description": "Run a whitelisted read-only diagnostic command (uname, uptime, df, free, ps, ls, docker ps, nginx -v).", "args": '{"command": "uname -a"}', "safety": "Strictly whitelisted read-only diagnostics."},
    {"name": "Run Command", "group": "Commands", "write": True, "executable": True, "description": "Execute a shell command on the server with destructive-command guardrails.", "args": '{"command": "uptime"}', "safety": "Write-class command; dangerous commands blocked; explicit confirmation required."},
    {"name": "Send Notification", "group": "Notifications", "write": True, "executable": True, "description": "Send a message to enabled ChatOps channels (Telegram, Discord, Slack, Webhook).", "args": '{"title": "CrossPanel Alert", "message": "Server health check complete."}', "safety": "External delivery; explicit confirmation required."},
]

PROHIBITED_SHELL_PATTERNS = (
    "rm -rf /",
    "rm -fr /",
    "mkfs",
    "dd if=",
    "shutdown",
    "reboot",
    "init 0",
    "halt",
    "passwd",
    "chpasswd",
    ":(){",
)

READONLY_CMD_ALLOWLIST = {
    "uname",
    "uptime",
    "df",
    "free",
    "whoami",
    "hostname",
    "date",
    "ps",
    "ls",
    "pwd",
    "which",
    "id",
    "sw_vers",
    "sysctl",
    "lscpu",
    "ollama",
    "agy",
    "docker",
    "nginx",
    "python3",
    "node",
    "git",
}

SENSITIVE_PATH_PARTS = (".ssh", "id_rsa", "id_ed25519", "/etc/shadow", "/etc/master.passwd", ".env")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def mask_secret(value: str) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}••••{s[-4:]}"


async def get_setting_json(db: AsyncSession, key: str, default: Any) -> Any:
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    if not row or not row.value:
        return json.loads(json.dumps(default))
    try:
        return json.loads(row.value)
    except Exception:
        return json.loads(json.dumps(default))


async def set_setting_json(db: AsyncSession, key: str, value: Any, description: str = "") -> None:
    payload = json.dumps(value)
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    if row:
        row.value = payload
    else:
        db.add(SystemSetting(key=key, value=payload, description=description))
    await db.commit()


def _find_ai_binary(names: List[str]) -> Optional[str]:
    home = os.path.expanduser("~")
    extra_dirs = [
        os.path.join(settings.DATA_DIR, "services", "ollama"),
        os.path.join(settings.DATA_DIR, "bin"),
        os.path.join(home, ".local", "bin"),
        os.path.join(home, ".antigravity", "bin"),
        os.path.join(home, "AppData", "Local", "Programs", "Ollama"),
        os.path.join(home, "AppData", "Local", "Programs", "antigravity-cli"),
        os.path.join(home, "AppData", "Local", "antigravity-cli"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/Applications/Ollama.app/Contents/Resources",
    ]
    ordered_names = list(names)
    if os.name == "nt":
        ordered_names.sort(key=lambda n: 0 if n.lower().endswith((".exe", ".cmd", ".bat")) else 1)
    search_path = os.pathsep.join([d for d in extra_dirs if d] + [os.environ.get("PATH", "")])
    for name in ordered_names:
        for d in extra_dirs:
            cand = os.path.join(d, name)
            if os.path.isfile(cand) and (os.name == "nt" or os.access(cand, os.X_OK)):
                return cand
        hit = shutil.which(name, path=search_path)
        if hit:
            return hit
    return None


def _run_cmd_sync(cmd: List[str], timeout: int = 20, cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> Tuple[int, str, str]:
    merged_env = dict(os.environ)
    home = os.path.expanduser("~")
    extra_paths = [
        os.path.join(settings.DATA_DIR, "services", "ollama"),
        os.path.join(home, ".local", "bin"),
    ]
    if os.name != "nt":
        extra_paths.extend(["/opt/homebrew/bin", "/usr/local/bin"])
    else:
        extra_paths.extend([
            os.path.join(home, "AppData", "Local", "Programs", "Ollama"),
            os.path.join(home, "AppData", "Local", "antigravity-cli"),
        ])
    merged_env["PATH"] = os.pathsep.join(extra_paths + [merged_env.get("PATH", "")])
    merged_env["NO_COLOR"] = "1"
    if env:
        merged_env.update(env)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=merged_env,
            creationflags=creationflags,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s"
    except Exception as exc:
        return 1, "", str(exc)


async def _run_shell_streamed(cmd: str, task_id: Optional[str] = None, timeout: float = 300.0) -> Tuple[int, str]:
    from app.services.package_manager import PackageManagerService

    home = os.path.expanduser("~")
    env = dict(os.environ)
    extra_paths = [
        os.path.join(settings.DATA_DIR, "services", "ollama"),
        os.path.join(home, ".local", "bin"),
    ]
    if os.name != "nt":
        extra_paths.extend(["/opt/homebrew/bin", "/usr/local/bin"])
    else:
        extra_paths.extend([
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps"),
            os.path.join(home, "AppData", "Local", "Programs", "Ollama"),
            os.path.join(home, "AppData", "Local", "antigravity-cli"),
        ])
    env["PATH"] = os.pathsep.join(extra_paths + [env.get("PATH", "")])
    env["HOMEBREW_NO_AUTO_UPDATE"] = "1"
    env["HOMEBREW_NO_ENV_HINTS"] = "1"
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
    except NotImplementedError:
        rc, out, err = await asyncio.to_thread(
            PackageManagerService._run_subprocess_sync_stream,
            cmd,
            shell=True,
            env=env,
            timeout=timeout,
            task_id=task_id,
        )
        combined = "\n".join(p for p in (out, err) if p).strip()
        return rc, "\n".join(combined.splitlines()[-80:])

    lines: List[str] = []

    async def _reader() -> None:
        assert proc.stdout is not None
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            text = raw.decode("utf-8", errors="replace").rstrip()
            if text:
                lines.append(text)
                if task_id:
                    TaskQueueManager.append_log(task_id, text)

    try:
        await asyncio.wait_for(_reader(), timeout=timeout)
        rc = await asyncio.wait_for(proc.wait(), timeout=15.0)
        return rc or 0, "\n".join(lines[-80:])
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        msg = f"Command timed out after {int(timeout)}s"
        if task_id:
            TaskQueueManager.append_log(task_id, msg)
        return 124, ("\n".join(lines[-40:]) + "\n" + msg).strip()
    except Exception as exc:
        if task_id:
            TaskQueueManager.append_log(task_id, f"Error: {exc}")
        return 1, str(exc)


def serialize_provider(p: AiProvider) -> Dict[str, Any]:
    try:
        models = json.loads(p.models_json or "[]")
        if not isinstance(models, list):
            models = []
    except Exception:
        models = []
    try:
        headers = json.loads(p.headers_json or "{}")
        if not isinstance(headers, dict):
            headers = {}
    except Exception:
        headers = {}
    preset = PRESET_BY_ID.get(p.provider_type, {})
    return {
        "id": p.id,
        "name": p.name,
        "provider_type": p.provider_type,
        "category": preset.get("category", "custom"),
        "protocol": preset.get("protocol", "openai"),
        "base_url": p.base_url or preset.get("default_base_url", ""),
        "has_api_key": bool((p.api_key or "").strip()),
        "api_key_masked": mask_secret(p.api_key or ""),
        "default_model": p.default_model or preset.get("default_model", ""),
        "models": models if models else list(preset.get("suggested_models", [])),
        "discovered_models": models,
        "headers": headers,
        "enabled": bool(p.enabled),
        "is_default": bool(p.is_default),
        "status": p.status or "untested",
        "last_error": p.last_error or "",
        "last_latency_ms": p.last_latency_ms,
        "last_checked": p.last_checked.isoformat() + "Z" if p.last_checked else None,
        "created_at": p.created_at.isoformat() + "Z" if p.created_at else None,
        "updated_at": p.updated_at.isoformat() + "Z" if p.updated_at else None,
    }


def serialize_message(m: AiMessage) -> Dict[str, Any]:
    try:
        tool_calls = json.loads(m.tool_calls_json or "[]")
    except Exception:
        tool_calls = []
    try:
        pending_actions = json.loads(m.pending_actions_json or "[]")
    except Exception:
        pending_actions = []
    return {
        "id": m.id,
        "conversation_id": m.conversation_id,
        "role": m.role,
        "content": m.content,
        "provider_name": m.provider_name or "",
        "model": m.model or "",
        "prompt_tokens": m.prompt_tokens or 0,
        "completion_tokens": m.completion_tokens or 0,
        "total_tokens": m.total_tokens or 0,
        "latency_ms": m.latency_ms or 0,
        "tool_calls": tool_calls if isinstance(tool_calls, list) else [],
        "pending_actions": pending_actions if isinstance(pending_actions, list) else [],
        "created_at": m.created_at.isoformat() + "Z" if m.created_at else None,
    }


# ---------------------------------------------------------------------------
# Local Runtimes: Ollama & AGY
# ---------------------------------------------------------------------------

class AiRuntimeManager:
    @staticmethod
    async def detect_ollama(base_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
        binary = _find_ai_binary(["ollama", "ollama.exe"])
        version = ""
        if binary:
            rc, out, err = await asyncio.to_thread(_run_cmd_sync, [binary, "--version"], 5)
            version_raw = out or err
            if rc == 0 and version_raw:
                version = version_raw.splitlines()[0].strip()
            else:
                version = "Installed"

        running = False
        models: List[Dict[str, Any]] = []
        running_models: List[str] = []
        endpoint = (base_url or "http://127.0.0.1:11434").rstrip("/")
        probe_error = ""

        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                r = await client.get(f"{endpoint}/api/tags")
                if r.status_code == 200:
                    running = True
                    data = r.json()
                    for item in data.get("models", []) or []:
                        details = item.get("details") or {}
                        models.append({
                            "name": item.get("name", ""),
                            "size_bytes": item.get("size", 0),
                            "size_gb": round((item.get("size", 0) or 0) / (1024 ** 3), 2),
                            "family": details.get("family", ""),
                            "parameter_size": details.get("parameter_size", ""),
                            "quantization": details.get("quantization_level", ""),
                            "modified_at": item.get("modified_at", ""),
                        })
                try:
                    ps_r = await client.get(f"{endpoint}/api/ps")
                    if ps_r.status_code == 200:
                        for item in ps_r.json().get("models", []) or []:
                            if item.get("name"):
                                running_models.append(item["name"])
                except Exception:
                    pass
        except Exception as exc:
            probe_error = str(exc)

        os_name = get_os_type()
        install_hint = (
            "brew install ollama"
            if os_name == "darwin"
            else ("winget install Ollama.Ollama" if os_name == "windows" else "curl -fsSL https://ollama.com/install.sh | sh")
        )

        return {
            "id": "ollama",
            "name": "Ollama",
            "installed": bool(binary) or running,
            "running": running,
            "binary": binary or "",
            "version": version or ("Running (Remote/App)" if running else "Not installed"),
            "base_url": endpoint,
            "models": models,
            "running_models": running_models,
            "popular_models": POPULAR_OLLAMA_MODELS,
            "install_hint": install_hint,
            "error": "" if running or not binary else "Ollama binary installed, service not running.",
            "probe_error": probe_error if not running else "",
        }

    @staticmethod
    async def detect_agy() -> Dict[str, Any]:
        binary = _find_ai_binary(["agy", "agy.exe"])
        version = ""
        models: List[str] = []
        authenticated = False
        note = ""

        if binary:
            rc, out, err = await asyncio.to_thread(_run_cmd_sync, [binary, "--version"], 6)
            raw = (out or err).strip()
            if rc == 0 and raw:
                version = raw.splitlines()[0].strip()
            else:
                version = "Installed"

            cfg_dir = os.path.expanduser("~/.gemini/antigravity-cli")
            if os.path.isdir(cfg_dir):
                authenticated = True

            # Try listing models non-fatally
            rc_m, out_m, err_m = await asyncio.to_thread(_run_cmd_sync, [binary, "models"], 6)
            if rc_m == 0 and out_m:
                models.append("auto")
                for line in out_m.splitlines():
                    cleaned = line.strip().lstrip("-*• ").split()[0].strip() if line.strip() else ""
                    if (
                        cleaned
                        and cleaned.lower() not in ("auto", "model", "models", "name", "id", "alias")
                        and not cleaned.startswith(("I", "E", "W", "ERROR", "Available", "Usage", "---", "==="))
                        and len(cleaned) < 80
                        and cleaned not in models
                    ):
                        models.append(cleaned)
            elif "operation not permitted" in (err_m + out_m).lower():
                note = "Installed locally (run `agy` in Terminal to sign in / verify keyring access if restricted)."

        os_name = get_os_type()
        install_hint = (
            "curl -fsSL https://antigravity.google/cli/install.sh | bash"
            if os_name != "windows"
            else "irm https://antigravity.google/cli/install.ps1 | iex"
        )

        return {
            "id": "agy",
            "name": "Antigravity CLI (agy)",
            "installed": bool(binary),
            "running": bool(binary),
            "binary": binary or "",
            "version": version or "Not installed",
            "authenticated": authenticated,
            "models": models if models else ["auto", "gemini-2.5-pro", "gemini-2.5-flash", "claude-sonnet-4"],
            "install_hint": install_hint,
            "note": note,
        }

    @classmethod
    async def detect_all(cls, ollama_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
        ollama_info, agy_info = await asyncio.gather(
            cls.detect_ollama(ollama_url),
            cls.detect_agy(),
        )
        return {
            "host_os": get_os_type(),
            "ollama": ollama_info,
            "agy": agy_info,
        }

    @classmethod
    async def install_runtime(cls, runtime: str) -> Dict[str, Any]:
        key = runtime.strip().lower()
        os_name = get_os_type()
        if key not in ("ollama", "agy"):
            return {"success": False, "message": f"Unsupported runtime '{runtime}'. Supported: ollama, agy."}

        task_id = TaskQueueManager.create_task(f"Install AI Runtime: {key}", category="install")
        append_panel_log("Panel", "ai/runtime", f"Starting installation of {key} on {os_name}", "Info")

        if key == "ollama":
            if os_name == "windows":
                from app.services.package_manager import PackageManagerService

                cmd = "portable install ollama (Windows ZIP)"
                output = ""
                rc = 1
                ollama_dir = os.path.join(settings.DATA_DIR, "services", "ollama")
                dl_zip = os.path.join(settings.DATA_DIR, "downloads", "ollama", "ollama-windows-amd64.zip")
                zip_url = "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"

                def _install_ollama_portable() -> Tuple[int, str]:
                    TaskQueueManager.append_log(task_id, "Downloading portable Ollama for Windows (no admin/winget required)...")
                    PackageManagerService._download_url_to_file(
                        zip_url,
                        dl_zip,
                        timeout=30.0,
                        task_id=task_id,
                        progress_range=(0, 75),
                    )
                    if os.path.isdir(ollama_dir):
                        shutil.rmtree(ollama_dir, ignore_errors=True)
                    PackageManagerService._safe_extract_zip(
                        dl_zip,
                        ollama_dir,
                        task_id=task_id,
                        progress_range=(75, 95),
                    )
                    if os.path.isfile(os.path.join(ollama_dir, "ollama.exe")):
                        return 0, f"Installed portable Ollama -> {os.path.join(ollama_dir, 'ollama.exe')}"
                    return 1, "ollama.exe not found after extraction"

                try:
                    rc, output = await asyncio.to_thread(_install_ollama_portable)
                except Exception as exc:
                    TaskQueueManager.append_log(task_id, f"[WARN] Portable ZIP install failed ({exc}); falling back to winget...")
                    winget = PackageManagerService._find_winget()
                    if winget:
                        cmd = f'"{winget}" install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements --silent'
                        TaskQueueManager.append_log(task_id, f"$ {cmd}")
                        rc, output = await _run_shell_streamed(cmd, task_id=task_id, timeout=360.0)
                    else:
                        output = str(exc)

                if rc == 0 or _find_ai_binary(["ollama.exe", "ollama"]):
                    TaskQueueManager.append_log(task_id, "Starting Ollama daemon on port 11434...")
                    await cls.control_ollama("start")
            elif os_name == "darwin":
                brew = _find_ai_binary(["brew"])
                if brew:
                    cmd = f'"{brew}" install ollama && ("{brew}" services start ollama 2>/dev/null || true)'
                else:
                    cmd = "curl -fsSL https://ollama.com/install.sh | sh"
                TaskQueueManager.append_log(task_id, f"$ {cmd}")
                rc, output = await _run_shell_streamed(cmd, task_id=task_id, timeout=300.0)
            else:
                cmd = "curl -fsSL https://ollama.com/install.sh | sh"
                TaskQueueManager.append_log(task_id, f"$ {cmd}")
                rc, output = await _run_shell_streamed(cmd, task_id=task_id, timeout=300.0)
        else:
            # agy
            if os_name == "windows":
                cmd = 'powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://antigravity.google/cli/install.ps1 | iex"'
            elif os_name == "darwin":
                brew = _find_ai_binary(["brew"])
                cmd = (
                    "curl -fsSL https://antigravity.google/cli/install.sh | bash"
                    + (f' || "{brew}" install --cask antigravity-cli' if brew else "")
                )
            else:
                cmd = "curl -fsSL https://antigravity.google/cli/install.sh | bash"
            TaskQueueManager.append_log(task_id, f"$ {cmd}")
            rc, output = await _run_shell_streamed(cmd, task_id=task_id, timeout=300.0)

        runtimes = await cls.detect_all()
        installed = bool(runtimes[key]["installed"])
        success = rc == 0 or installed
        msg = (
            f"{key} installed successfully ({runtimes[key]['version']})."
            if success
            else f"Failed to install {key} (exit code {rc})."
        )
        TaskQueueManager.complete_task(task_id, success=success, message=msg)
        append_panel_log("Panel", "ai/runtime", msg, "Info" if success else "Error")
        return {
            "success": success,
            "runtime": key,
            "task_id": task_id,
            "command": cmd,
            "message": msg,
            "output": output,
            "runtimes": runtimes,
        }

    @classmethod
    async def uninstall_runtime(cls, runtime: str) -> Dict[str, Any]:
        key = runtime.strip().lower()
        os_name = get_os_type()
        if key not in ("ollama", "agy"):
            return {"success": False, "message": f"Unsupported runtime '{runtime}'. Supported: ollama, agy."}

        task_id = TaskQueueManager.create_task(f"Uninstall AI Runtime: {key}", category="install")
        append_panel_log("Panel", "ai/runtime", f"Uninstalling {key} on {os_name}", "Warning")

        if key == "ollama":
            if os_name == "darwin":
                brew = _find_ai_binary(["brew"])
                parts = ["pkill -f 'ollama serve' 2>/dev/null || true"]
                if brew:
                    parts.append(f'"{brew}" services stop ollama 2>/dev/null || true')
                    parts.append(f'("{brew}" uninstall --force ollama 2>/dev/null || "{brew}" uninstall --cask --force ollama 2>/dev/null || true)')
                parts.append("rm -rf /Applications/Ollama.app /usr/local/bin/ollama ~/.local/bin/ollama 2>/dev/null || true")
                cmd = " && ".join(parts)
            elif os_name == "linux":
                cmd = (
                    "systemctl stop ollama 2>/dev/null || true; "
                    "systemctl disable ollama 2>/dev/null || true; "
                    "pkill -f 'ollama serve' 2>/dev/null || true; "
                    "rm -f /etc/systemd/system/ollama.service /usr/local/bin/ollama ~/.local/bin/ollama 2>/dev/null || true"
                )
            else:
                await cls.control_ollama("stop")
                ollama_dir = os.path.join(settings.DATA_DIR, "services", "ollama")
                if os.path.isdir(ollama_dir):
                    shutil.rmtree(ollama_dir, ignore_errors=True)
                    TaskQueueManager.append_log(task_id, f"Removed portable Ollama directory: {ollama_dir}")
                from app.services.package_manager import PackageManagerService

                winget = PackageManagerService._find_winget()
                cmd = f'"{winget}" uninstall --id Ollama.Ollama -e --silent' if winget else "portable uninstall ollama"
        else:
            # agy
            if os_name == "windows":
                cmd = 'powershell -NoProfile -Command "Remove-Item -Force -Recurse -ErrorAction SilentlyContinue $env:USERPROFILE\\.local\\bin\\agy.exe, $env:USERPROFILE\\.antigravity\\bin\\agy.exe, $env:LOCALAPPDATA\\antigravity-cli, $env:LOCALAPPDATA\\Programs\\antigravity-cli"'
            else:
                brew = _find_ai_binary(["brew"])
                parts = []
                if os_name == "darwin" and brew:
                    parts.append(f'("{brew}" list --cask antigravity-cli >/dev/null 2>&1 && "{brew}" uninstall --cask antigravity-cli) || true')
                parts.append("rm -f ~/.local/bin/agy /usr/local/bin/agy /opt/homebrew/bin/agy 2>/dev/null || true")
                parts.append("rm -rf ~/.local/share/antigravity-cli 2>/dev/null || true")
                cmd = " ; ".join(parts)

        if cmd == "portable uninstall ollama":
            rc, output = 0, "Portable Ollama removed."
        else:
            TaskQueueManager.append_log(task_id, f"$ {cmd}")
            rc, output = await _run_shell_streamed(cmd, task_id=task_id, timeout=180.0)
        runtimes = await cls.detect_all()
        still_installed = bool(runtimes[key]["installed"])
        success = not still_installed
        msg = (
            f"{key} uninstalled successfully."
            if success
            else f"Uninstall finished (exit {rc}), but binary still detected at {runtimes[key]['binary']}. Try running `{cmd}` with elevated privileges."
        )
        TaskQueueManager.complete_task(task_id, success=success, message=msg)
        return {
            "success": success,
            "runtime": key,
            "task_id": task_id,
            "command": cmd,
            "message": msg,
            "output": output,
            "runtimes": runtimes,
        }

    @classmethod
    async def control_ollama(cls, action: str, base_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
        act = action.strip().lower()
        os_name = get_os_type()
        binary = _find_ai_binary(["ollama", "ollama.exe"])
        if not binary:
            return {"success": False, "message": "Ollama is not installed on this server."}

        if act == "start":
            if os_name == "darwin":
                brew = _find_ai_binary(["brew"])
                if brew:
                    rc, _, _ = await asyncio.to_thread(_run_cmd_sync, [brew, "services", "start", "ollama"], 15)
                    if rc != 0:
                        subprocess.Popen(
                            [binary, "serve"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            start_new_session=True,
                        )
                else:
                    subprocess.Popen(
                        [binary, "serve"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
            elif os_name == "linux":
                rc, _, _ = await asyncio.to_thread(_run_cmd_sync, ["systemctl", "start", "ollama"], 15)
                if rc != 0:
                    subprocess.Popen(
                        [binary, "serve"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
            else:
                flags = 0
                for flag_name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
                    flags |= getattr(subprocess, flag_name, 0)
                subprocess.Popen(
                    [binary, "serve"],
                    cwd=os.path.dirname(binary),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    close_fds=True,
                )

            # Wait briefly for API to listen
            for _ in range(10):
                await asyncio.sleep(0.5)
                info = await cls.detect_ollama(base_url)
                if info["running"]:
                    return {"success": True, "message": "Ollama daemon started.", "ollama": info}
            info = await cls.detect_ollama(base_url)
            return {
                "success": info["running"],
                "message": "Ollama started." if info["running"] else "Started `ollama serve`, waiting for port 11434.",
                "ollama": info,
            }

        if act == "stop":
            if os_name == "darwin":
                brew = _find_ai_binary(["brew"])
                if brew:
                    await asyncio.to_thread(_run_cmd_sync, [brew, "services", "stop", "ollama"], 15)
                await _run_shell_streamed("pkill -f 'ollama serve' 2>/dev/null || true", timeout=10.0)
            elif os_name == "linux":
                await _run_shell_streamed("systemctl stop ollama 2>/dev/null || pkill -f 'ollama serve' 2>/dev/null || true", timeout=10.0)
            else:
                try:
                    import psutil

                    for proc in psutil.process_iter(["name"]):
                        pname = (proc.info.get("name") or "").lower()
                        if pname in ("ollama.exe", "ollama app.exe"):
                            try:
                                proc.terminate()
                                proc.wait(timeout=2.0)
                            except Exception:
                                try:
                                    proc.kill()
                                except Exception:
                                    pass
                except Exception:
                    await asyncio.to_thread(_run_cmd_sync, ["taskkill", "/F", "/IM", "ollama.exe", "/T"], 10)
            await asyncio.sleep(0.6)
            info = await cls.detect_ollama(base_url)
            return {
                "success": not info["running"],
                "message": "Ollama daemon stopped." if not info["running"] else "Ollama appears to still be running.",
                "ollama": info,
            }

        return {"success": False, "message": f"Unsupported action '{action}'. Use start or stop."}

    @classmethod
    async def pull_ollama_model(cls, model_name: str, base_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
        model = (model_name or "").strip()
        if not model or not re.match(r"^[a-zA-Z0-9._:/-]+$", model):
            return {"success": False, "message": "Invalid Ollama model name."}
        endpoint = (base_url or "http://127.0.0.1:11434").rstrip("/")

        async def _pull_worker(task_id: str) -> Dict[str, Any]:
            TaskQueueManager.append_log(task_id, f"Pulling Ollama model '{model}' via {endpoint}/api/pull ...")
            try:
                async with httpx.AsyncClient(timeout=None) as client:
                    async with client.stream("POST", f"{endpoint}/api/pull", json={"name": model, "stream": True}) as resp:
                        if resp.status_code != 200:
                            body = await resp.aread()
                            msg = body.decode("utf-8", errors="replace")[:300]
                            return {"success": False, "message": f"Ollama pull failed ({resp.status_code}): {msg}"}
                        last_status = ""
                        last_pct_log_ts = 0.0
                        async for line in resp.aiter_lines():
                            if not line.strip():
                                continue
                            try:
                                evt = json.loads(line)
                            except Exception:
                                continue
                            if evt.get("error"):
                                return {"success": False, "message": str(evt["error"])}
                            status = str(evt.get("status") or "")
                            total = evt.get("total") or 0
                            completed = evt.get("completed") or 0
                            now_ts = time.monotonic()
                            if total > 0:
                                pct = min(99, int((completed / total) * 100))
                                TaskQueueManager.set_progress(task_id, pct)
                                if (now_ts - last_pct_log_ts) >= 1.5 or status != last_status:
                                    TaskQueueManager.append_log(
                                        task_id,
                                        f"{status}: {completed / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB ({pct}%)",
                                    )
                                    last_pct_log_ts = now_ts
                                    last_status = status
                            elif status and status != last_status:
                                TaskQueueManager.append_log(task_id, status)
                                last_status = status
                TaskQueueManager.set_progress(task_id, 100)
                return {"success": True, "message": f"Pulled Ollama model '{model}'."}
            except Exception as exc:
                # Fallback to CLI if installed
                binary = _find_ai_binary(["ollama", "ollama.exe"])
                if binary:
                    TaskQueueManager.append_log(task_id, f"HTTP pull unavailable ({exc}); falling back to `{binary} pull {model}`...")
                    rc, out = await _run_shell_streamed(f'"{binary}" pull {model}', task_id=task_id, timeout=1800.0)
                    return {
                        "success": rc == 0,
                        "message": f"Pulled '{model}' via CLI." if rc == 0 else f"CLI pull failed: {out[-200:]}",
                    }
                return {"success": False, "message": f"Failed to pull '{model}': {exc}"}

        task_id = TaskQueueManager.submit_task(
            f"Ollama Pull: {model}",
            _pull_worker,
            category="download",
            queue="downloads",
        )
        return {
            "success": True,
            "queued": True,
            "task_id": task_id,
            "model": model,
            "message": f"Started downloading Ollama model '{model}' in Task Queue ({task_id}).",
        }

    @classmethod
    async def delete_ollama_model(cls, model_name: str, base_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
        model = (model_name or "").strip()
        if not model:
            return {"success": False, "message": "Model name is required."}
        endpoint = (base_url or "http://127.0.0.1:11434").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.request("DELETE", f"{endpoint}/api/delete", json={"name": model})
                if resp.status_code in (200, 204):
                    ollama_info = await cls.detect_ollama(endpoint)
                    return {"success": True, "message": f"Removed Ollama model '{model}'.", "ollama": ollama_info}
                detail = resp.text[:250]
                return {"success": False, "message": f"Ollama delete failed ({resp.status_code}): {detail}"}
        except Exception as exc:
            binary = _find_ai_binary(["ollama", "ollama.exe"])
            if binary:
                rc, out, err = await asyncio.to_thread(_run_cmd_sync, [binary, "rm", model], 20)
                if rc == 0:
                    ollama_info = await cls.detect_ollama(endpoint)
                    return {"success": True, "message": f"Removed Ollama model '{model}'.", "ollama": ollama_info}
                return {"success": False, "message": err or out or str(exc)}
            return {"success": False, "message": str(exc)}

    @classmethod
    async def update_agy(cls) -> Dict[str, Any]:
        binary = _find_ai_binary(["agy", "agy.exe"])
        if not binary:
            return {"success": False, "message": "Antigravity CLI (agy) is not installed."}
        task_id = TaskQueueManager.create_task("Update Antigravity CLI (agy)", category="update")
        rc, output = await _run_shell_streamed(f'"{binary}" update', task_id=task_id, timeout=180.0)
        agy_info = await cls.detect_agy()
        success = rc == 0
        msg = f"AGY updated ({agy_info['version']})." if success else f"AGY update returned exit code {rc}."
        TaskQueueManager.complete_task(task_id, success=success, message=msg)
        return {"success": success, "task_id": task_id, "message": msg, "output": output, "agy": agy_info}


# ---------------------------------------------------------------------------
# Provider Connection Test & Inference Engine
# ---------------------------------------------------------------------------

class AiInferenceEngine:
    @staticmethod
    async def test_provider(provider: AiProvider) -> Dict[str, Any]:
        ptype = (provider.provider_type or "custom").lower()
        preset = PRESET_BY_ID.get(ptype, {})
        protocol = preset.get("protocol", "openai")
        base_url = (provider.base_url or preset.get("default_base_url") or "").rstrip("/")
        api_key = (provider.api_key or "").strip()
        started = time.perf_counter()

        try:
            if protocol == "agy":
                agy_info = await AiRuntimeManager.detect_agy()
                latency_ms = int((time.perf_counter() - started) * 1000)
                if not agy_info["installed"]:
                    return {
                        "connected": False,
                        "status": "offline",
                        "latency_ms": latency_ms,
                        "models": [],
                        "message": "Antigravity CLI (`agy`) is not installed. Click Install AGY in Local Runtimes.",
                    }
                return {
                    "connected": True,
                    "status": "connected",
                    "latency_ms": latency_ms,
                    "models": agy_info["models"],
                    "message": f"Connected to Antigravity CLI ({agy_info['version']}).",
                }

            if protocol == "ollama":
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.get(f"{base_url}/api/tags")
                latency_ms = int((time.perf_counter() - started) * 1000)
                if resp.status_code != 200:
                    return {
                        "connected": False,
                        "status": "error",
                        "latency_ms": latency_ms,
                        "models": [],
                        "message": f"Ollama returned HTTP {resp.status_code}: {resp.text[:180]}",
                    }
                models = [m.get("name") for m in (resp.json().get("models") or []) if m.get("name")]
                return {
                    "connected": True,
                    "status": "connected",
                    "latency_ms": latency_ms,
                    "models": models,
                    "message": (
                        f"Connected to Ollama ({len(models)} local model{'s' if len(models) != 1 else ''} ready)."
                        if models
                        else "Connected to Ollama daemon, but no models are pulled yet."
                    ),
                }

            if protocol == "anthropic":
                if not api_key:
                    return {"connected": False, "status": "error", "latency_ms": 0, "models": [], "message": "Anthropic API key is required."}
                headers = {
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                }
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(f"{base_url}/v1/models", headers=headers)
                latency_ms = int((time.perf_counter() - started) * 1000)
                if resp.status_code == 200:
                    data = resp.json()
                    models = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
                    return {
                        "connected": True,
                        "status": "connected",
                        "latency_ms": latency_ms,
                        "models": models or list(preset.get("suggested_models", [])),
                        "message": f"Connected to Anthropic Claude API ({len(models)} models discovered).",
                    }
                return {
                    "connected": False,
                    "status": "error",
                    "latency_ms": latency_ms,
                    "models": [],
                    "message": f"Anthropic API error ({resp.status_code}): {resp.text[:220]}",
                }

            if protocol == "gemini":
                if not api_key:
                    return {"connected": False, "status": "error", "latency_ms": 0, "models": [], "message": "Gemini API key is required."}
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(
                        f"{base_url}/models",
                        headers={"x-goog-api-key": api_key},
                    )
                latency_ms = int((time.perf_counter() - started) * 1000)
                if resp.status_code == 200:
                    data = resp.json()
                    models = []
                    for item in data.get("models") or []:
                        methods = item.get("supportedGenerationMethods") or []
                        if "generateContent" in methods:
                            name = str(item.get("name") or "").replace("models/", "")
                            if name and "gemini" in name.lower():
                                models.append(name)
                    return {
                        "connected": True,
                        "status": "connected",
                        "latency_ms": latency_ms,
                        "models": models[:30] or list(preset.get("suggested_models", [])),
                        "message": f"Connected to Google Gemini API ({len(models)} models discovered).",
                    }
                return {
                    "connected": False,
                    "status": "error",
                    "latency_ms": latency_ms,
                    "models": [],
                    "message": f"Gemini API error ({resp.status_code}): {resp.text[:220]}",
                }

            # OpenAI-compatible (OpenAI, DeepSeek, Groq, OpenRouter, xAI, Mistral, Custom)
            headers: Dict[str, str] = {"Accept": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            if ptype == "openrouter":
                headers["HTTP-Referer"] = "https://crosspanel.local"
                headers["X-Title"] = "CrossPanel AI"
            try:
                extra_headers = json.loads(provider.headers_json or "{}")
                if isinstance(extra_headers, dict):
                    for k, v in extra_headers.items():
                        if k and v is not None:
                            headers[str(k)] = str(v)
            except Exception:
                pass

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{base_url}/models", headers=headers)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if resp.status_code == 200:
                data = resp.json()
                raw_list = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
                models = [str(m.get("id") or m.get("name")) for m in (raw_list or []) if isinstance(m, dict) and (m.get("id") or m.get("name"))]
                if ptype == "openai":
                    chat_models = [
                        m for m in models
                        if any(m.startswith(pfx) for pfx in ("gpt-", "o1", "o3", "o4", "chatgpt-"))
                        and not any(bad in m for bad in ("audio", "realtime", "transcribe", "tts", "image", "moderation", "embedding"))
                    ]
                    if chat_models:
                        models = sorted(chat_models, reverse=True)
                return {
                    "connected": True,
                    "status": "connected",
                    "latency_ms": latency_ms,
                    "models": models[:60] or list(preset.get("suggested_models", [])),
                    "message": f"Connected to {provider.name} ({len(models)} models discovered).",
                }
            return {
                "connected": False,
                "status": "error",
                "latency_ms": latency_ms,
                "models": [],
                "message": f"HTTP {resp.status_code}: {resp.text[:220]}",
            }
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return {
                "connected": False,
                "status": "offline" if ptype == "ollama" else "error",
                "latency_ms": latency_ms,
                "models": [],
                "message": f"Connection failed: {exc}",
            }

    @staticmethod
    async def generate_reply(
        provider: AiProvider,
        model: str,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.4,
        max_tokens: int = 2048,
    ) -> Dict[str, Any]:
        ptype = (provider.provider_type or "custom").lower()
        preset = PRESET_BY_ID.get(ptype, {})
        protocol = preset.get("protocol", "openai")
        base_url = (provider.base_url or preset.get("default_base_url") or "").rstrip("/")
        api_key = (provider.api_key or "").strip()
        chosen_model = (model or provider.default_model or preset.get("default_model") or "").strip()
        started = time.perf_counter()

        # 1. Antigravity CLI (agy)
        if protocol == "agy":
            binary = _find_ai_binary(["agy", "agy.exe"])
            if not binary:
                raise RuntimeError("Antigravity CLI (`agy`) is not installed on this server.")
            transcript_lines = []
            if system_prompt:
                transcript_lines.append(f"[System Instructions]\n{system_prompt}\n")
            for m in messages[-12:]:
                role_label = "User" if m["role"] == "user" else "Assistant"
                transcript_lines.append(f"[{role_label}]\n{m['content']}")
            full_prompt = "\n\n".join(transcript_lines)

            cmd = [binary, "--output-format", "text", "--disable-slash-commands"]
            if chosen_model and chosen_model.lower() != "auto":
                cmd.extend(["--model", chosen_model])
            cmd.append(f"--print={full_prompt}")

            rc, out, err = await asyncio.to_thread(_run_cmd_sync, cmd, 180)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if rc != 0:
                err_msg = (err or out or f"agy exited with code {rc}").strip()
                raise RuntimeError(f"AGY CLI error: {err_msg[:400]}")
            text = out.strip() or "(Empty response from agy)"
            est_prompt = max(1, len(full_prompt) // 4)
            est_comp = max(1, len(text) // 4)
            return {
                "content": text,
                "model": chosen_model or "agy-default",
                "prompt_tokens": est_prompt,
                "completion_tokens": est_comp,
                "total_tokens": est_prompt + est_comp,
                "latency_ms": latency_ms,
            }

        # 2. Ollama native chat API
        if protocol == "ollama":
            if not chosen_model:
                raise RuntimeError("No Ollama model selected. Pull a model (e.g. llama3.2) first.")
            payload_msgs = []
            if system_prompt:
                payload_msgs.append({"role": "system", "content": system_prompt})
            for m in messages:
                payload_msgs.append({"role": m["role"], "content": m["content"]})
            body = {
                "model": chosen_model,
                "messages": payload_msgs,
                "stream": False,
                "options": {
                    "temperature": float(temperature),
                    "num_predict": int(max_tokens),
                },
            }
            async with httpx.AsyncClient(timeout=180.0) as client:
                resp = await client.post(f"{base_url}/api/chat", json=body)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if resp.status_code != 200:
                raise RuntimeError(f"Ollama error ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            msg_obj = data.get("message") or {}
            content = str(msg_obj.get("content") or "").strip()
            thinking = str(msg_obj.get("thinking") or "").strip()
            if thinking and not content.startswith("<think>"):
                content = f"Reasoning:\n{thinking}\n\n{content}".strip()
            pt = int(data.get("prompt_eval_count") or 0)
            ct = int(data.get("eval_count") or 0)
            return {
                "content": content or "(Empty response from Ollama)",
                "model": chosen_model,
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": pt + ct,
                "latency_ms": latency_ms,
            }

        # 3. Anthropic Claude Messages API
        if protocol == "anthropic":
            if not api_key:
                raise RuntimeError("Anthropic API key is missing.")
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            claude_msgs = [
                {"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]}
                for m in messages
            ]
            body = {
                "model": chosen_model or "claude-sonnet-4-20250514",
                "max_tokens": int(max_tokens),
                "temperature": float(temperature),
                "messages": claude_msgs,
            }
            if system_prompt:
                body["system"] = system_prompt
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(f"{base_url}/v1/messages", headers=headers, json=body)
            latency_ms = int((time.perf_counter() - started) * 1000)
            if resp.status_code != 200:
                raise RuntimeError(f"Anthropic API error ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            blocks = data.get("content") or []
            content = "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
            usage = data.get("usage") or {}
            pt = int(usage.get("input_tokens") or 0)
            ct = int(usage.get("output_tokens") or 0)
            return {
                "content": content or "(Empty response from Claude)",
                "model": data.get("model") or chosen_model,
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": pt + ct,
                "latency_ms": latency_ms,
            }

        # 4. Google Gemini REST API
        if protocol == "gemini":
            if not api_key:
                raise RuntimeError("Gemini API key is missing.")
            model_id = (chosen_model or "gemini-2.5-flash").replace("models/", "")
            contents = [
                {
                    "role": "user" if m["role"] == "user" else "model",
                    "parts": [{"text": m["content"]}],
                }
                for m in messages
            ]
            body: Dict[str, Any] = {
                "contents": contents,
                "generationConfig": {
                    "temperature": float(temperature),
                    "maxOutputTokens": int(max_tokens),
                },
            }
            if system_prompt:
                body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"{base_url}/models/{model_id}:generateContent",
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=body,
                )
            latency_ms = int((time.perf_counter() - started) * 1000)
            if resp.status_code != 200:
                raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")
            data = resp.json()
            candidates = data.get("candidates") or []
            parts = (((candidates[0] if candidates else {}) or {}).get("content") or {}).get("parts") or []
            content = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
            usage = data.get("usageMetadata") or {}
            pt = int(usage.get("promptTokenCount") or 0)
            ct = int(usage.get("candidatesTokenCount") or 0)
            tt = int(usage.get("totalTokenCount") or (pt + ct))
            return {
                "content": content or "(Empty response from Gemini)",
                "model": model_id,
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": tt,
                "latency_ms": latency_ms,
            }

        # 5. OpenAI-Compatible (ChatGPT, DeepSeek, Groq, OpenRouter, xAI, Mistral, Custom)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if ptype == "openrouter":
            headers["HTTP-Referer"] = "https://crosspanel.local"
            headers["X-Title"] = "CrossPanel AI"
        try:
            extra_headers = json.loads(provider.headers_json or "{}")
            if isinstance(extra_headers, dict):
                for k, v in extra_headers.items():
                    if k and v is not None:
                        headers[str(k)] = str(v)
        except Exception:
            pass

        payload_msgs = []
        if system_prompt:
            payload_msgs.append({"role": "system", "content": system_prompt})
        for m in messages:
            payload_msgs.append({"role": m["role"], "content": m["content"]})

        body = {
            "model": chosen_model,
            "messages": payload_msgs,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
        }
        # OpenAI o-series reasoning models reject temperature / max_tokens
        if ptype == "openai" and chosen_model.startswith(("o1", "o3", "o4")):
            body.pop("temperature", None)
            body.pop("max_tokens", None)
            body["max_completion_tokens"] = int(max_tokens)

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=body)
        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code != 200:
            raise RuntimeError(f"{provider.name} API error ({resp.status_code}): {resp.text[:320]}")
        data = resp.json()
        choices = data.get("choices") or []
        msg_obj = (choices[0] if choices else {}).get("message") or {}
        content = str(msg_obj.get("content") or "").strip()
        reasoning = str(msg_obj.get("reasoning_content") or "").strip()
        if reasoning:
            content = f"### Reasoning\n{reasoning}\n\n### Answer\n{content}".strip()
        usage = data.get("usage") or {}
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        tt = int(usage.get("total_tokens") or (pt + ct))
        return {
            "content": content or f"(Empty response from {provider.name})",
            "model": data.get("model") or chosen_model,
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "total_tokens": tt,
            "latency_ms": latency_ms,
        }


# ---------------------------------------------------------------------------
# Live Server Tool Execution Engine
# ---------------------------------------------------------------------------

class AiServerTools:
    @staticmethod
    def _is_safe_path(target_path: str) -> Tuple[bool, str]:
        p = os.path.abspath(os.path.expanduser(target_path or "."))
        low = p.lower()
        for bad in SENSITIVE_PATH_PARTS:
            if bad in low:
                return False, f"Access blocked for sensitive path matching '{bad}'."
        return True, p

    @classmethod
    async def execute_tool(
        cls,
        db: AsyncSession,
        tool_name: str,
        args: Optional[Dict[str, Any]] = None,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        args = args or {}
        spec = next((t for t in LIVE_SERVER_TOOLS if t["name"].lower() == tool_name.strip().lower()), None)
        if not spec:
            return {"success": False, "tool": tool_name, "error": f"Unknown tool '{tool_name}'."}

        if spec["write"] and not confirm:
            return {
                "success": False,
                "requires_confirmation": True,
                "tool": spec["name"],
                "args": args,
                "message": f"Tool '{spec['name']}' is a write-class operation and requires explicit user confirmation.",
            }

        started = time.perf_counter()
        try:
            name = spec["name"]
            result: Any = None

            if name == "Get System Resources":
                vm = psutil.virtual_memory()
                disk = psutil.disk_usage("/")
                boot = datetime.fromtimestamp(psutil.boot_time())
                uptime_s = int((datetime.now() - boot).total_seconds())
                load = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
                result = {
                    "hostname": socket.gethostname(),
                    "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
                    "cpu_cores": psutil.cpu_count(logical=True),
                    "cpu_percent": psutil.cpu_percent(interval=0.15),
                    "load_average": [round(x, 2) for x in load],
                    "memory_percent": vm.percent,
                    "memory_used_gb": round(vm.used / (1024 ** 3), 2),
                    "memory_total_gb": round(vm.total / (1024 ** 3), 2),
                    "disk_percent": disk.percent,
                    "disk_used_gb": round(disk.used / (1024 ** 3), 2),
                    "disk_total_gb": round(disk.total / (1024 ** 3), 2),
                    "uptime_hours": round(uptime_s / 3600, 1),
                }

            elif name == "Get Top 10 Processes":
                procs = []
                for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent"]):
                    try:
                        info = proc.info
                        procs.append({
                            "pid": info["pid"],
                            "name": info["name"],
                            "user": info.get("username") or "",
                            "cpu_percent": round(info.get("cpu_percent") or 0.0, 1),
                            "memory_percent": round(info.get("memory_percent") or 0.0, 2),
                        })
                    except Exception:
                        continue
                procs.sort(key=lambda x: (x["cpu_percent"], x["memory_percent"]), reverse=True)
                result = {"processes": procs[:10]}

            elif name == "Get Public IP":
                local_ip = "127.0.0.1"
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    s.connect(("8.8.8.8", 80))
                    local_ip = s.getsockname()[0]
                    s.close()
                except Exception:
                    pass
                public_ip = "Unavailable"
                try:
                    async with httpx.AsyncClient(timeout=4.0) as client:
                        r = await client.get("https://api.ipify.org?format=json")
                        if r.status_code == 200:
                            public_ip = r.json().get("ip", "Unavailable")
                except Exception:
                    pass
                result = {"hostname": socket.gethostname(), "local_ip": local_ip, "public_ip": public_ip}

            elif name == "Security Baseline Scan":
                fw_rows = (await db.execute(select(FirewallRule))).scalars().all()
                ssl_rows = (await db.execute(select(SSLCertificate))).scalars().all()
                tunnels = (await db.execute(select(TunnelConfig))).scalars().all()
                now = datetime.utcnow()
                expiring_ssl = [
                    {"domain": c.domain, "valid_until": c.valid_until.isoformat() if c.valid_until else None}
                    for c in ssl_rows
                    if c.valid_until and c.valid_until < now + timedelta(days=21)
                ]
                findings = []
                if not fw_rows:
                    findings.append("No CrossPanel firewall port rules configured yet.")
                if expiring_ssl:
                    findings.append(f"{len(expiring_ssl)} SSL certificate(s) expiring within 21 days.")
                if settings.SECRET_KEY == "crosspanel-secret-dev-key-change-in-prod":
                    findings.append("Default SECRET_KEY detected in config; rotate SECRET_KEY in .env for production.")
                result = {
                    "firewall_rules_count": len(fw_rows),
                    "ssl_certificates_count": len(ssl_rows),
                    "expiring_ssl": expiring_ssl,
                    "active_tunnels": sum(1 for t in tunnels if t.status == "active"),
                    "findings": findings or ["Baseline checks passed with no critical alerts."],
                }

            elif name == "Recent Panel Logs":
                lines_n = min(100, max(5, int(args.get("lines", 40))))
                log_file = Path(settings.DATA_DIR) / "logs" / "panel.log"
                if log_file.exists():
                    raw = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                    result = {"file": str(log_file), "lines": raw[-lines_n:]}
                else:
                    result = {"file": str(log_file), "lines": [], "note": "panel.log not created yet."}

            elif name == "List Websites":
                search = str(args.get("search") or "").strip().lower()
                rows = (await db.execute(select(Website).order_by(Website.id.desc()))).scalars().all()
                items = [
                    {
                        "id": w.id,
                        "domain": w.domain,
                        "type": w.project_type,
                        "engine": w.engine,
                        "runtime": w.runtime,
                        "port": w.port,
                        "target": w.target,
                        "ssl": w.ssl,
                        "active": w.active,
                        "root": w.root,
                    }
                    for w in rows
                    if not search or search in (w.domain or "").lower()
                ]
                result = {"count": len(items), "websites": items[:50]}

            elif name == "Get Website Config":
                domain = str(args.get("domain") or "").strip().lower()
                rows = (await db.execute(select(Website))).scalars().all()
                matched = [w for w in rows if not domain or domain in (w.domain or "").lower()]
                result = {
                    "configs": [
                        {
                            "domain": w.domain,
                            "engine": w.engine,
                            "root": w.root,
                            "port": w.port,
                            "target": w.target,
                            "proxy_path": w.proxy_path,
                            "ssl": w.ssl,
                            "server_configs": (w.server_configs or "")[:1200],
                        }
                        for w in matched[:10]
                    ]
                }

            elif name == "List Databases":
                rows = (await db.execute(select(ManagedDatabase).order_by(ManagedDatabase.id.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "databases": [
                        {
                            "id": d.id,
                            "name": d.name,
                            "engine": d.engine,
                            "user": d.user,
                            "host": d.host,
                            "port": d.port,
                            "size_mb": d.size_mb,
                            "tables_count": d.tables_count,
                            "run_mode": d.run_mode,
                        }
                        for d in rows
                    ],
                }

            elif name == "List Database Backups":
                rows = (await db.execute(select(DatabaseBackup).order_by(DatabaseBackup.created_at.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "backups": [
                        {
                            "id": b.id,
                            "filename": b.filename,
                            "database_type": b.database_type,
                            "database_name": b.database_name,
                            "file_size_kb": round((b.file_size or 0) / 1024, 1),
                            "created_at": b.created_at.isoformat() if b.created_at else None,
                        }
                        for b in rows[:30]
                    ],
                }

            elif name == "Get Service Status":
                svc_names = args.get("services") or ["nginx", "mariadb", "mysql", "postgresql", "redis", "docker"]
                if isinstance(svc_names, str):
                    svc_names = [s.strip() for s in svc_names.split(",") if s.strip()]
                statuses = []
                for s in svc_names[:12]:
                    try:
                        det = await PackageManagerService.detect_package(str(s).lower())
                        statuses.append({
                            "service": s,
                            "installed": det.get("installed", False),
                            "running": det.get("running", False),
                            "version": det.get("version", ""),
                        })
                    except Exception as exc:
                        statuses.append({"service": s, "installed": False, "running": False, "error": str(exc)})
                db_svcs = (await db.execute(select(ManagedService))).scalars().all()
                result = {
                    "probed_services": statuses,
                    "managed_services": [{"name": s.name, "status": s.status, "port": s.default_port} for s in db_svcs],
                }

            elif name in ("Restart Service", "Stop Service"):
                svc = str(args.get("service") or "").strip()
                if not svc:
                    return {"success": False, "tool": name, "error": "Missing required argument 'service'."}
                action = "restart" if name == "Restart Service" else "stop"
                res = await PackageManagerService.control_service(svc, action)
                append_panel_log("Service", "ai/tool", f"AI executed {action} on service '{svc}' -> {res.get('success')}", "Info")
                result = res

            elif name == "List Docker Containers":
                docker_bin = _find_ai_binary(["docker", "docker.exe"])
                if not docker_bin:
                    result = {"installed": False, "containers": [], "note": "Docker CLI not installed."}
                else:
                    rc, out, err = await asyncio.to_thread(
                        _run_cmd_sync,
                        [docker_bin, "ps", "-a", "--format", "{{.ID}}|{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}"],
                        10,
                    )
                    if rc != 0:
                        result = {"installed": True, "running": False, "containers": [], "error": err or out}
                    else:
                        containers = []
                        for line in out.splitlines():
                            parts = line.split("|")
                            if len(parts) >= 4:
                                containers.append({
                                    "id": parts[0],
                                    "name": parts[1],
                                    "image": parts[2],
                                    "status": parts[3],
                                    "ports": parts[4] if len(parts) > 4 else "",
                                })
                        result = {"installed": True, "running": True, "count": len(containers), "containers": containers}

            elif name == "List Tunnels":
                rows = (await db.execute(select(TunnelConfig).order_by(TunnelConfig.id.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "tunnels": [
                        {
                            "id": t.id,
                            "name": t.name,
                            "type": t.tunnel_type,
                            "local_port": t.local_port,
                            "status": t.status,
                            "remote_url": t.remote_url or t.custom_domain or "",
                        }
                        for t in rows
                    ],
                }

            elif name == "List SSL Certificates":
                rows = (await db.execute(select(SSLCertificate).order_by(SSLCertificate.id.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "certificates": [
                        {
                            "domain": c.domain,
                            "issuer": c.issuer,
                            "status": c.status,
                            "auto_renew": c.auto_renew,
                            "valid_until": c.valid_until.isoformat() if c.valid_until else None,
                        }
                        for c in rows
                    ],
                }

            elif name == "List DNS Records":
                rows = (await db.execute(select(LocalDnsRecord).order_by(LocalDnsRecord.id.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "records": [
                        {"zone": r.zone, "name": r.name, "type": r.record_type, "content": r.content, "ttl": r.ttl}
                        for r in rows[:50]
                    ],
                }

            elif name == "List FTP Accounts":
                rows = (await db.execute(select(FtpAccount))).scalars().all()
                result = {
                    "count": len(rows),
                    "accounts": [{"username": a.username, "home_dir": a.home_dir, "enabled": a.enabled} for a in rows],
                }

            elif name == "List Cron Jobs":
                rows = (await db.execute(select(CronTask).order_by(CronTask.id.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "jobs": [
                        {
                            "id": j.id,
                            "name": j.name,
                            "schedule": j.schedule,
                            "command": j.command,
                            "enabled": j.enabled,
                            "last_status": j.last_status,
                        }
                        for j in rows
                    ],
                }

            elif name == "List Port Rules":
                rows = (await db.execute(select(FirewallRule).order_by(FirewallRule.id.desc()))).scalars().all()
                result = {
                    "count": len(rows),
                    "rules": [
                        {
                            "id": r.id,
                            "name": r.name,
                            "port": r.port,
                            "protocol": r.protocol,
                            "action": r.action,
                            "direction": r.direction,
                            "enabled": r.enabled,
                        }
                        for r in rows
                    ],
                }

            elif name == "List Directory":
                ok, path = cls._is_safe_path(str(args.get("path") or settings.DATA_DIR))
                if not ok:
                    return {"success": False, "tool": name, "error": path}
                if not os.path.isdir(path):
                    return {"success": False, "tool": name, "error": f"Directory not found: {path}"}
                entries = []
                for entry in sorted(os.scandir(path), key=lambda e: (not e.is_dir(), e.name))[:80]:
                    if entry.name in ("node_modules", ".git", "__pycache__", "venv"):
                        continue
                    entries.append({
                        "name": entry.name,
                        "type": "dir" if entry.is_dir() else "file",
                        "size": entry.stat().st_size if entry.is_file() else 0,
                    })
                result = {"path": path, "entries": entries}

            elif name == "Glob Find":
                ok, base = cls._is_safe_path(str(args.get("path") or settings.DATA_DIR))
                if not ok:
                    return {"success": False, "tool": name, "error": base}
                pattern = str(args.get("pattern") or "*")
                matches = glob.glob(os.path.join(base, pattern), recursive=True)
                filtered = [m for m in matches if not any(skip in m for skip in ("node_modules", ".git", "__pycache__", "venv"))][:60]
                result = {"base": base, "pattern": pattern, "matches": filtered}

            elif name == "Grep Search":
                ok, base = cls._is_safe_path(str(args.get("path") or settings.DATA_DIR))
                if not ok:
                    return {"success": False, "tool": name, "error": base}
                pat = str(args.get("pattern") or "").strip()
                if not pat:
                    return {"success": False, "tool": name, "error": "Missing 'pattern' argument."}
                regex = re.compile(pat, re.IGNORECASE)
                hits = []
                for root, dirs, files in os.walk(base):
                    dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "__pycache__", "venv")]
                    for fn in files:
                        fp = os.path.join(root, fn)
                        if any(bad in fp.lower() for bad in SENSITIVE_PATH_PARTS):
                            continue
                        try:
                            if os.path.getsize(fp) > 512_000:
                                continue
                            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                                for idx, line in enumerate(f, 1):
                                    if regex.search(line):
                                        hits.append({"file": fp, "line": idx, "text": line.strip()[:180]})
                                        if len(hits) >= 40:
                                            break
                        except Exception:
                            continue
                        if len(hits) >= 40:
                            break
                    if len(hits) >= 40:
                        break
                result = {"pattern": pat, "matches": hits}

            elif name == "Read File":
                ok, fp = cls._is_safe_path(str(args.get("path") or ""))
                if not ok:
                    return {"success": False, "tool": name, "error": fp}
                if not os.path.isfile(fp):
                    return {"success": False, "tool": name, "error": f"File not found: {fp}"}
                offset = max(1, int(args.get("offset", 1)))
                limit = min(200, max(1, int(args.get("limit", 80))))
                lines = Path(fp).read_text(encoding="utf-8", errors="replace").splitlines()
                sliced = lines[offset - 1 : offset - 1 + limit]
                result = {"path": fp, "total_lines": len(lines), "offset": offset, "content": "\n".join(sliced)}

            elif name == "Read Only Command":
                cmd_str = str(args.get("command") or "").strip()
                if not cmd_str:
                    return {"success": False, "tool": name, "error": "Missing 'command' argument."}
                if any(ch in cmd_str for ch in (";", "&&", "||", "|", ">", "<", "`", "$(")):
                    return {"success": False, "tool": name, "error": "Chaining, pipes, and redirection are blocked in Read Only Command."}
                parts = cmd_str.split()
                if not parts or parts[0] not in READONLY_CMD_ALLOWLIST:
                    return {"success": False, "tool": name, "error": f"Command '{parts[0] if parts else ''}' is not in the read-only allowlist."}
                rc, out, err = await asyncio.to_thread(_run_cmd_sync, parts, 15)
                result = {"command": cmd_str, "exit_code": rc, "output": (out or err)[:4000]}

            elif name == "Run Command":
                cmd_str = str(args.get("command") or "").strip()
                if not cmd_str:
                    return {"success": False, "tool": name, "error": "Missing 'command' argument."}
                low = cmd_str.lower()
                for bad in PROHIBITED_SHELL_PATTERNS:
                    if bad in low:
                        return {"success": False, "tool": name, "error": f"Blocked prohibited command pattern: '{bad}'."}
                rc, out = await _run_shell_streamed(cmd_str, timeout=60.0)
                append_panel_log("Terminal", "ai/tool", f"AI Run Command (confirmed): {cmd_str} -> exit {rc}", "Warning")
                result = {"command": cmd_str, "exit_code": rc, "output": out[:4000]}

            elif name == "Send Notification":
                title = str(args.get("title") or "CrossPanel AI Notification")
                message = str(args.get("message") or "").strip()
                if not message:
                    return {"success": False, "tool": name, "error": "Missing 'message' argument."}
                sent = await AiChatOpsService.broadcast(db, f"**{title}**\n{message}")
                result = sent

            else:
                return {"success": False, "tool": name, "error": f"Tool '{name}' has no handler."}

            latency_ms = int((time.perf_counter() - started) * 1000)
            return {
                "success": True,
                "tool": name,
                "latency_ms": latency_ms,
                "result": result,
            }
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return {"success": False, "tool": spec["name"], "latency_ms": latency_ms, "error": str(exc)}

    @classmethod
    async def gather_chat_context(
        cls,
        db: AsyncSession,
        context_name: str,
        user_prompt: str,
        enabled_tools: List[str],
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Automatically collects live read-only server evidence relevant to the context and prompt."""
        enabled_set = set(enabled_tools or [])
        low = (user_prompt or "").lower()
        chosen: List[str] = []

        def _add(tname: str) -> None:
            if tname in enabled_set and tname not in chosen:
                chosen.append(tname)

        ctx = (context_name or "Panel").lower()
        if ctx == "panel":
            _add("Get System Resources")
        elif ctx == "website":
            _add("List Websites")
            _add("List SSL Certificates")
        elif ctx == "database":
            _add("List Databases")
            _add("List Database Backups")
        elif ctx == "services":
            _add("Get Service Status")
        elif ctx == "docker":
            _add("List Docker Containers")
        elif ctx == "security":
            _add("Security Baseline Scan")
            _add("List Port Rules")

        # Prompt-triggered live tool gathering
        if any(k in low for k in ("cpu", "ram", "memory", "disk", "slow", "load", "health", "status", "server", "resource", "uptime")):
            _add("Get System Resources")
            _add("Get Top 10 Processes")
        if any(k in low for k in ("site", "website", "nginx", "apache", "domain", "502", "500", "404", "proxy")):
            _add("List Websites")
        if any(k in low for k in ("db", "database", "mysql", "mariadb", "postgres", "redis", "backup", "sql")):
            _add("List Databases")
            _add("List Database Backups")
        if any(k in low for k in ("service", "daemon", "restart", "nginx", "php", "ollama")):
            _add("Get Service Status")
        if any(k in low for k in ("docker", "container", "compose", "image")):
            _add("List Docker Containers")
        if any(k in low for k in ("tunnel", "cloudflare", "ngrok", "frp")):
            _add("List Tunnels")
        if any(k in low for k in ("ssl", "cert", "https", "tls", "dns")):
            _add("List SSL Certificates")
            _add("List DNS Records")
        if any(k in low for k in ("firewall", "security", "port", "waf", "scan", "audit")):
            _add("Security Baseline Scan")
            _add("List Port Rules")
        if any(k in low for k in ("cron", "schedule", "ftp")):
            _add("List Cron Jobs")
            _add("List FTP Accounts")
        if any(k in low for k in ("log", "error", "crash", "fail")):
            _add("Recent Panel Logs")
        if any(k in low for k in ("ip", "network", "public ip")):
            _add("Get Public IP")

        tool_calls: List[Dict[str, Any]] = []
        evidence_blocks: List[str] = []

        for tname in chosen[:5]:
            out = await cls.execute_tool(db, tname, {}, confirm=False)
            if out.get("success"):
                serialized = json.dumps(out.get("result"), default=str)
                if len(serialized) > 2600:
                    serialized = serialized[:2600] + "... (truncated)"
                evidence_blocks.append(f"### Tool Output: {tname}\n```json\n{serialized}\n```")
                tool_calls.append({
                    "tool": tname,
                    "status": "ok",
                    "latency_ms": out.get("latency_ms", 0),
                    "summary": serialized[:280],
                })
            else:
                tool_calls.append({
                    "tool": tname,
                    "status": "error",
                    "latency_ms": out.get("latency_ms", 0),
                    "summary": str(out.get("error") or out.get("message") or "failed")[:200],
                })

        return "\n\n".join(evidence_blocks), tool_calls


# ---------------------------------------------------------------------------
# Real ChatOps Dispatch (Telegram, Discord, Slack, Custom Webhook)
# ---------------------------------------------------------------------------

class AiChatOpsService:
    SETTINGS_KEY = "ai_chatops_channels"
    HISTORY_KEY = "ai_chatops_history"

    @staticmethod
    def _clean_telegram_token(token: str) -> str:
        t = (token or "").strip()
        if t.lower().startswith("bot") and ":" in t and not t[:3].isdigit():
            t = t[3:].strip()
        return t

    @classmethod
    async def list_history(cls, db: AsyncSession) -> List[Dict[str, Any]]:
        rows = await get_setting_json(db, cls.HISTORY_KEY, [])
        return rows if isinstance(rows, list) else []

    @classmethod
    async def clear_history(cls, db: AsyncSession) -> None:
        await set_setting_json(db, cls.HISTORY_KEY, [], "CrossPanel AI ChatOps delivery history")

    @classmethod
    async def _append_history(
        cls,
        db: AsyncSession,
        channel_id: str,
        channel_name: str,
        ok: bool,
        message: str,
        detail: str,
        latency_ms: int,
    ) -> None:
        history = await cls.list_history(db)
        entry = {
            "id": f"{int(time.time() * 1000)}-{channel_id}",
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "channel_id": channel_id,
            "channel_name": channel_name,
            "status": "sent" if ok else "failed",
            "message_preview": (message or "").strip()[:160],
            "detail": (detail or "")[:240],
            "latency_ms": latency_ms,
        }
        history.insert(0, entry)
        await set_setting_json(db, cls.HISTORY_KEY, history[:40], "CrossPanel AI ChatOps delivery history")

    @classmethod
    async def list_channels(cls, db: AsyncSession, mask: bool = True) -> List[Dict[str, Any]]:
        stored = await get_setting_json(db, cls.SETTINGS_KEY, DEFAULT_CHATOPS_CHANNELS)
        by_id = {c["id"]: c for c in stored if isinstance(c, dict) and c.get("id")}
        merged = []
        for default_c in DEFAULT_CHATOPS_CHANNELS:
            row = {**default_c, **by_id.get(default_c["id"], {})}
            row["description"] = default_c.get("description", row.get("description", ""))
            configured = (
                bool((row.get("bot_token") or "").strip() and (row.get("chat_id") or "").strip())
                if row["id"] == "telegram"
                else bool((row.get("webhook_url") or "").strip())
            )
            if mask:
                row = {
                    **row,
                    "configured": configured,
                    "has_bot_token": bool((row.get("bot_token") or "").strip()),
                    "bot_token_masked": mask_secret(row.get("bot_token") or ""),
                    "bot_token": "",
                    "has_webhook_url": bool((row.get("webhook_url") or "").strip()),
                    "webhook_url_masked": mask_secret(row.get("webhook_url") or ""),
                    "webhook_url": row.get("webhook_url") or "",
                    "has_secret": bool((row.get("secret") or "").strip()),
                    "secret": "",
                }
            else:
                row["configured"] = configured
            merged.append(row)
        return merged

    @classmethod
    async def save_channel(cls, db: AsyncSession, channel_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        stored = await get_setting_json(db, cls.SETTINGS_KEY, DEFAULT_CHATOPS_CHANNELS)
        by_id = {c["id"]: {**c} for c in DEFAULT_CHATOPS_CHANNELS}
        for c in stored:
            if isinstance(c, dict) and c.get("id") in by_id:
                by_id[c["id"]].update(c)
        if channel_id not in by_id:
            raise ValueError(f"Unknown ChatOps channel '{channel_id}'.")

        target = by_id[channel_id]
        creds_changed = False

        if payload.get("clear_credentials"):
            target["bot_token"] = ""
            target["chat_id"] = ""
            target["webhook_url"] = ""
            target["secret"] = ""
            target["enabled"] = False
            target["last_status"] = "not_configured"
            target["last_message"] = "Credentials cleared."
            target["last_tested_at"] = None
            await set_setting_json(db, cls.SETTINGS_KEY, list(by_id.values()), "CrossPanel AI ChatOps integrations")
            channels = await cls.list_channels(db, mask=True)
            return next(c for c in channels if c["id"] == channel_id)

        for field in ("enabled", "display_name", "read_only"):
            if field in payload and payload[field] is not None:
                target[field] = payload[field]

        if "chat_id" in payload and isinstance(payload["chat_id"], str):
            new_cid = payload["chat_id"].strip()
            if new_cid != (target.get("chat_id") or ""):
                target["chat_id"] = new_cid
                creds_changed = True

        # Keep existing secrets if empty string was passed during edit
        for secret_field in ("bot_token", "webhook_url", "secret"):
            if secret_field in payload and isinstance(payload[secret_field], str) and payload[secret_field].strip():
                val = payload[secret_field].strip()
                if secret_field == "bot_token":
                    val = cls._clean_telegram_token(val)
                if val != (target.get(secret_field) or ""):
                    target[secret_field] = val
                    creds_changed = True

        configured = (
            bool((target.get("bot_token") or "").strip() and (target.get("chat_id") or "").strip())
            if channel_id == "telegram"
            else bool((target.get("webhook_url") or "").strip())
        )
        if not configured:
            target["last_status"] = "not_configured"
            target["enabled"] = False
        elif creds_changed or target.get("last_status") in ("not_configured", "error"):
            target["last_status"] = "configured"
            target["last_message"] = "Configuration saved. Click Test to verify delivery."

        await set_setting_json(db, cls.SETTINGS_KEY, list(by_id.values()), "CrossPanel AI ChatOps integrations")
        channels = await cls.list_channels(db, mask=True)
        return next(c for c in channels if c["id"] == channel_id)

    @classmethod
    async def verify_telegram_bot(cls, db: AsyncSession, bot_token: Optional[str] = None) -> Dict[str, Any]:
        token = cls._clean_telegram_token(bot_token or "")
        if not token:
            raw_channels = await cls.list_channels(db, mask=False)
            tg = next((c for c in raw_channels if c["id"] == "telegram"), None)
            token = cls._clean_telegram_token((tg or {}).get("bot_token") or "")
        if not token:
            return {"success": False, "message": "Enter a Telegram Bot Token first (from @BotFather).", "chats": []}

        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                me_r = await client.get(f"https://api.telegram.org/bot{token}/getMe")
                try:
                    me_data = me_r.json()
                except Exception:
                    return {"success": False, "message": f"Telegram returned HTTP {me_r.status_code}: {me_r.text[:160]}", "chats": []}
                if me_r.status_code != 200 or not me_data.get("ok"):
                    return {
                        "success": False,
                        "message": f"Invalid Telegram Bot Token: {me_data.get('description') or me_r.text[:160]}",
                        "chats": [],
                    }
                bot_info = me_data.get("result") or {}
                bot_username = bot_info.get("username", "")

                # Try fetching recent chats from getUpdates to auto-detect chat_id
                chats: List[Dict[str, str]] = []
                seen_ids = set()
                try:
                    upd_r = await client.get(f"https://api.telegram.org/bot{token}/getUpdates", params={"limit": 20})
                    if upd_r.status_code == 200:
                        upd_data = upd_r.json()
                        for item in upd_data.get("result") or []:
                            msg = (
                                item.get("message")
                                or item.get("channel_post")
                                or item.get("edited_message")
                                or (item.get("my_chat_member") or {})
                            )
                            chat = (msg or {}).get("chat") or {}
                            cid = str(chat.get("id") or "").strip()
                            if cid and cid not in seen_ids:
                                seen_ids.add(cid)
                                label = (
                                    chat.get("title")
                                    or f"{chat.get('first_name', '')} {chat.get('last_name', '')}".strip()
                                    or chat.get("username")
                                    or cid
                                )
                                chats.append({"chat_id": cid, "label": label, "type": str(chat.get("type") or "chat")})
                except Exception:
                    pass

                hint = (
                    f"Bot @{bot_username} verified! Found {len(chats)} recent chat(s)."
                    if chats
                    else f"Bot @{bot_username} verified! Send any message (e.g. /start) to @{bot_username} in Telegram, then click Detect Chat ID again."
                )
                return {
                    "success": True,
                    "bot_username": bot_username,
                    "bot_name": bot_info.get("first_name", ""),
                    "chats": chats,
                    "message": hint,
                }
        except Exception as exc:
            return {"success": False, "message": f"Telegram API unreachable: {exc}", "chats": []}

    @classmethod
    async def send_to_channel(cls, db: AsyncSession, channel_id: str, message: str) -> Dict[str, Any]:
        raw_channels = await cls.list_channels(db, mask=False)
        ch = next((c for c in raw_channels if c["id"] == channel_id), None)
        if not ch:
            return {"success": False, "message": f"Channel '{channel_id}' not found."}

        ok = False
        detail = ""
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if channel_id == "telegram":
                    token = cls._clean_telegram_token(ch.get("bot_token") or "")
                    chat_id = (ch.get("chat_id") or "").strip()
                    if not token or not chat_id:
                        return {"success": False, "message": "Telegram Bot Token and Chat ID are required."}
                    r = await client.post(
                        f"https://api.telegram.org/bot{token}/sendMessage",
                        json={"chat_id": chat_id, "text": message[:4000]},
                    )
                    try:
                        body = r.json()
                    except Exception:
                        body = {}
                    ok = r.status_code == 200 and bool(body.get("ok"))
                    desc = body.get("description") or r.text[:200]
                    detail = "Delivered to Telegram." if ok else f"Telegram error ({r.status_code}): {desc}"

                elif channel_id == "discord":
                    url = (ch.get("webhook_url") or "").strip()
                    if not url:
                        return {"success": False, "message": "Discord Webhook URL is required."}
                    r = await client.post(
                        url,
                        json={
                            "username": ch.get("display_name") or "CrossPanel AI",
                            "content": message[:1950],
                        },
                    )
                    ok = r.status_code in (200, 204)
                    detail = "Delivered to Discord." if ok else f"Discord error ({r.status_code}): {r.text[:200]}"

                elif channel_id == "slack":
                    url = (ch.get("webhook_url") or "").strip()
                    if not url:
                        return {"success": False, "message": "Slack Webhook URL is required."}
                    r = await client.post(url, json={"text": message[:3900]})
                    ok = r.status_code == 200 and (r.text.strip().lower() == "ok" or "ok" in r.text.lower())
                    detail = "Delivered to Slack." if ok else f"Slack error ({r.status_code}): {r.text[:200]}"

                elif channel_id == "teams":
                    url = (ch.get("webhook_url") or "").strip()
                    if not url:
                        return {"success": False, "message": "Microsoft Teams Webhook URL is required."}
                    payload_teams = {
                        "@type": "MessageCard",
                        "@context": "http://schema.org/extensions",
                        "summary": "CrossPanel AI Notification",
                        "themeColor": "00B8D9",
                        "title": ch.get("display_name") or "CrossPanel AI",
                        "text": message.replace("\n", "\n\n")[:3800],
                    }
                    r = await client.post(url, json=payload_teams)
                    ok = 200 <= r.status_code < 300
                    detail = "Delivered to Microsoft Teams." if ok else f"Teams error ({r.status_code}): {r.text[:200]}"

                elif channel_id == "lark":
                    url = (ch.get("webhook_url") or "").strip()
                    if not url:
                        return {"success": False, "message": "Lark / Feishu Webhook URL is required."}
                    r = await client.post(
                        url,
                        json={"msg_type": "text", "content": {"text": message[:3800]}},
                    )
                    try:
                        body = r.json()
                    except Exception:
                        body = {}
                    ok = r.status_code == 200 and (body.get("code") in (0, None) and body.get("StatusCode") in (0, None))
                    detail = "Delivered to Lark / Feishu." if ok else f"Lark error ({r.status_code}): {r.text[:200]}"

                else:
                    url = (ch.get("webhook_url") or "").strip()
                    if not url:
                        return {"success": False, "message": "Custom Webhook URL is required."}
                    headers = {"Content-Type": "application/json"}
                    if ch.get("secret"):
                        headers["X-CrossPanel-Secret"] = ch["secret"]
                    r = await client.post(
                        url,
                        headers=headers,
                        json={
                            "source": "CrossPanel AI",
                            "channel": ch.get("display_name") or "Custom Webhook",
                            "timestamp": datetime.utcnow().isoformat() + "Z",
                            "message": message,
                        },
                    )
                    ok = 200 <= r.status_code < 300
                    detail = f"Delivered to Custom Webhook (HTTP {r.status_code})." if ok else f"Webhook error ({r.status_code}): {r.text[:200]}"
        except Exception as exc:
            ok = False
            detail = f"Delivery failed: {exc}"

        latency_ms = int((time.perf_counter() - started) * 1000)

        # Persist test status & history
        ch["last_status"] = "connected" if ok else "error"
        ch["last_message"] = detail[:240]
        ch["last_tested_at"] = datetime.utcnow().isoformat() + "Z"
        await set_setting_json(db, cls.SETTINGS_KEY, raw_channels, "CrossPanel AI ChatOps integrations")
        await cls._append_history(db, channel_id, ch.get("name", channel_id), ok, message, detail, latency_ms)
        append_panel_log("Panel", "ai/chatops", f"ChatOps [{channel_id}] -> {'OK' if ok else 'ERR'} ({latency_ms}ms): {detail[:120]}", "Info" if ok else "Warning")
        return {"success": ok, "channel": channel_id, "latency_ms": latency_ms, "message": detail}

    @classmethod
    async def broadcast(cls, db: AsyncSession, message: str, channel_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        raw_channels = await cls.list_channels(db, mask=False)
        if channel_ids:
            wanted = set(channel_ids)
            targets = [c for c in raw_channels if c["id"] in wanted and c.get("configured")]
        else:
            targets = [c for c in raw_channels if c.get("enabled") and c.get("configured")]
        if not targets:
            return {"success": False, "sent": 0, "total": 0, "results": [], "message": "No enabled & configured ChatOps channels found."}
        results = []
        for ch in targets:
            res = await cls.send_to_channel(db, ch["id"], message)
            results.append(res)
        ok_count = sum(1 for r in results if r.get("success"))
        return {
            "success": ok_count > 0,
            "sent": ok_count,
            "total": len(results),
            "results": results,
            "message": f"Delivered to {ok_count}/{len(results)} channel(s).",
        }


# ---------------------------------------------------------------------------
# Usage / Quota Telemetry & Seeding
# ---------------------------------------------------------------------------

async def ensure_default_local_providers(db: AsyncSession) -> List[AiProvider]:
    rows = (await db.execute(select(AiProvider).order_by(AiProvider.is_default.desc(), AiProvider.id.asc()))).scalars().all()
    if rows:
        return list(rows)

    # Auto-seed local Ollama and AGY entries based on actual detection so users can connect/install right away
    runtimes = await AiRuntimeManager.detect_all()
    ollama_rt = runtimes["ollama"]
    agy_rt = runtimes["agy"]

    ollama_models = [m["name"] for m in ollama_rt.get("models", []) if m.get("name")]
    ollama_provider = AiProvider(
        name="Ollama (Local)",
        provider_type="ollama",
        base_url=ollama_rt["base_url"],
        api_key="",
        default_model=ollama_models[0] if ollama_models else "llama3.2",
        models_json=json.dumps(ollama_models),
        enabled=True,
        is_default=bool(ollama_rt["running"]),
        status="connected" if ollama_rt["running"] else ("offline" if ollama_rt["installed"] else "untested"),
        last_error=ollama_rt.get("error", ""),
        last_checked=datetime.utcnow(),
    )
    agy_provider = AiProvider(
        name="Antigravity CLI (agy)",
        provider_type="agy",
        base_url="local://agy",
        api_key="",
        default_model="auto",
        models_json=json.dumps(agy_rt.get("models", [])),
        enabled=True,
        is_default=(not ollama_rt["running"]) and bool(agy_rt["installed"]),
        status="connected" if agy_rt["installed"] else "offline",
        last_error="" if agy_rt["installed"] else "Not installed yet",
        last_checked=datetime.utcnow(),
    )
    db.add(ollama_provider)
    db.add(agy_provider)
    await db.commit()
    await db.refresh(ollama_provider)
    await db.refresh(agy_provider)
    return [ollama_provider, agy_provider]


async def get_usage_summary(db: AsyncSession, settings_obj: Dict[str, Any]) -> Dict[str, Any]:
    rows = (await db.execute(select(AiUsageLog).order_by(desc(AiUsageLog.created_at)))).scalars().all()
    today_key = datetime.utcnow().strftime("%Y-%m-%d")
    month_prefix = datetime.utcnow().strftime("%Y-%m")

    today_messages = 0
    today_tool_calls = 0
    month_tokens = 0
    total_messages = 0
    total_tokens = 0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_tool_calls = 0
    latencies: List[int] = []
    success_count = 0

    by_day: Dict[str, Dict[str, Any]] = {}
    by_provider: Dict[str, Dict[str, Any]] = {}

    for r in rows:
        total_messages += r.messages_count or 0
        total_tokens += r.total_tokens or 0
        total_prompt_tokens += r.prompt_tokens or 0
        total_completion_tokens += r.completion_tokens or 0
        total_tool_calls += r.tool_calls or 0
        if r.latency_ms:
            latencies.append(r.latency_ms)
        if r.status == "success":
            success_count += 1
        if r.date_key == today_key:
            today_messages += r.messages_count or 0
            today_tool_calls += r.tool_calls or 0
        if (r.date_key or "").startswith(month_prefix):
            month_tokens += r.total_tokens or 0

        d_entry = by_day.setdefault(
            r.date_key,
            {"date": r.date_key, "messages": 0, "prompt_tokens": 0, "completion_tokens": 0, "tokens": 0, "tool_calls": 0},
        )
        d_entry["messages"] += r.messages_count or 0
        d_entry["prompt_tokens"] += r.prompt_tokens or 0
        d_entry["completion_tokens"] += r.completion_tokens or 0
        d_entry["tokens"] += r.total_tokens or 0
        d_entry["tool_calls"] += r.tool_calls or 0

        pname = r.provider_name or "Unknown"
        p_entry = by_provider.setdefault(
            pname,
            {"provider": pname, "messages": 0, "tokens": 0, "tool_calls": 0, "errors": 0},
        )
        p_entry["messages"] += r.messages_count or 0
        p_entry["tokens"] += r.total_tokens or 0
        p_entry["tool_calls"] += r.tool_calls or 0
        if r.status != "success":
            p_entry["errors"] += 1

    history = sorted(by_day.values(), key=lambda x: x["date"], reverse=True)[:30]
    providers_breakdown = sorted(by_provider.values(), key=lambda x: x["tokens"], reverse=True)
    avg_latency_ms = int(sum(latencies) / len(latencies)) if latencies else 0
    success_rate = round((success_count / len(rows)) * 100, 1) if rows else 100.0

    return {
        "limits": {
            "daily_messages": int(settings_obj.get("quota_daily_messages", 1000)),
            "monthly_tokens": int(settings_obj.get("quota_monthly_tokens", 2000000)),
            "daily_tool_calls": int(settings_obj.get("quota_daily_tool_calls", 5000)),
        },
        "current": {
            "today_messages": today_messages,
            "month_tokens": month_tokens,
            "today_tool_calls": today_tool_calls,
            "total_messages": total_messages,
            "total_prompt_tokens": total_prompt_tokens,
            "total_completion_tokens": total_completion_tokens,
            "total_tokens": total_tokens,
            "total_tool_calls": total_tool_calls,
            "avg_latency_ms": avg_latency_ms,
            "success_rate": success_rate,
        },
        "history": history,
        "by_provider": providers_breakdown,
    }
