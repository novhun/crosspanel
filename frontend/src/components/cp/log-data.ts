export type LogCategory =
  | "All"
  | "System"
  | "Service"
  | "Website"
  | "Database"
  | "Terminal"
  | "SSH"
  | "FTP"
  | "Panel";

export type LogLevel = "Info" | "Warning" | "Error";

export interface LogEntry {
  id: number;
  time: string;
  category: Exclude<LogCategory, "All">;
  source: string;
  level: LogLevel;
  message: string;
  detail: string;
}

export const LOG_CATEGORIES: readonly LogCategory[] = [
  "All",
  "System",
  "Service",
  "Website",
  "Database",
  "Terminal",
  "SSH",
  "FTP",
  "Panel",
] as const;

export const logSources: Record<LogCategory, string[]> = {
  All: ["All"],
  System: ["All", "journald", "kernel", "cron", "firewall", "system.log"],
  Service: ["All", "Nginx", "MariaDB", "PostgreSQL", "Docker", "Redis", "Tunnel"],
  Website: ["All", "api.crosspanel.dev", "blog.crosspanel.dev", "shop.example.com", "nginx/error", "nginx/access"],
  Database: ["All", "MariaDB", "PostgreSQL", "Redis", "MongoDB", "SQLite", "backup/sqlite"],
  Terminal: ["All", "web-terminal/session", "web-terminal/auth", "zsh_history", "bash_history"],
  SSH: ["All", "sshd", "auth.log", "secure", "last/login"],
  FTP: ["All", "vsftpd", "proftpd", "pure-ftpd", "ftp-server/account", "api/post"],
  Panel: ["All", "crosspanel/startup", "auth/session", "api/post", "cloud/cloudflare", "cloud/webhook"],
};

export const sampleLogs: LogEntry[] = [
  { id: 1, time: "14:22:18", category: "System", source: "journald", level: "Info", message: "Started CrossPanel metrics collector.", detail: "systemd[1]: Started CrossPanel metrics collector (pid=1842)." },
  { id: 2, time: "14:21:44", category: "Service", source: "Nginx", level: "Info", message: "Configuration reloaded gracefully with zero dropped requests.", detail: "nginx: signal process started, worker processes reloaded in 14ms." },
  { id: 3, time: "14:20:09", category: "Website", source: "api.crosspanel.dev", level: "Warning", message: "Upstream response time exceeded 400ms on /v1/reports.", detail: "upstream_response_time=0.482s status=200 request=\"GET /v1/reports HTTP/2.0\"." },
  { id: 4, time: "14:18:52", category: "System", source: "firewall", level: "Warning", message: "Blocked 42 repeated SSH attempts from 185.220.101.4.", detail: "ufw: [UFW BLOCK] IN=eth0 SRC=185.220.101.4 DPT=22 PROTO=TCP." },
  { id: 5, time: "14:15:30", category: "Service", source: "MariaDB", level: "Info", message: "InnoDB buffer pool checkpoint completed cleanly.", detail: "InnoDB: Buffer pool(s) flush completed at LSN 892014421." },
  { id: 6, time: "14:11:02", category: "Website", source: "blog.crosspanel.dev", level: "Error", message: "502 Bad Gateway while proxying to 127.0.0.1:4100.", detail: "connect() failed (111: Connection refused) while connecting to upstream http://127.0.0.1:4100/." },
  { id: 7, time: "14:04:19", category: "Service", source: "Docker", level: "Info", message: "Container redis-cache passed healthcheck.", detail: "health_status=healthy container=redis-cache image=redis:7-alpine." },
  { id: 8, time: "13:58:00", category: "System", source: "cron", level: "Info", message: "Completed scheduled SQLite backup.", detail: "CRON[9412]: /usr/local/bin/cp-backup.sh exited with code 0 (42 MB written)." },
  { id: 9, time: "13:45:11", category: "Service", source: "Redis", level: "Warning", message: "Memory usage reached 72% of configured maxmemory.", detail: "used_memory_human=368M maxmemory_human=512M policy=allkeys-lru." },
  { id: 10, time: "13:30:27", category: "Website", source: "shop.example.com", level: "Info", message: "TLS certificate verified for shop.example.com.", detail: "Let's Encrypt R3 certificate valid for 84 days." },
  { id: 11, time: "13:12:04", category: "Service", source: "PostgreSQL", level: "Error", message: "Connection pool reached max_connections=100.", detail: "FATAL: remaining connection slots are reserved for non-replication superuser connections." },
  { id: 12, time: "14:23:05", category: "Database", source: "MariaDB", level: "Info", message: "Managed DB 'crosspanel_prod' backup verified (18.4 MB).", detail: "mysqldump completed in 1.2s with --single-transaction." },
  { id: 13, time: "14:22:50", category: "Database", source: "PostgreSQL", level: "Warning", message: "Slow query detected (1240ms) on analytics_events.", detail: "duration: 1240.31 ms  statement: SELECT count(*) FROM analytics_events WHERE created_at > now() - interval '30 days';" },
  { id: 14, time: "14:22:31", category: "Terminal", source: "web-terminal/session", level: "Info", message: "Opened PTY session for 'admin' from 127.0.0.1 (120x32, cwd=/srv/app).", detail: "Web Terminal PTY allocated on /dev/pts/2 for user admin." },
  { id: 15, time: "14:21:12", category: "Terminal", source: "zsh_history", level: "Info", message: "$ docker ps --format 'table {{.Names}}\\t{{.Status}}'", detail: "$ docker ps --format 'table {{.Names}}\\t{{.Status}}'" },
  { id: 16, time: "14:20:44", category: "SSH", source: "sshd", level: "Info", message: "Accepted publickey for deploy from 10.0.0.14 port 54120 ssh2.", detail: "sshd[2910]: Accepted publickey for deploy from 10.0.0.14 port 54120 ssh2: ED25519 SHA256:..." },
  { id: 17, time: "14:19:03", category: "SSH", source: "auth.log", level: "Error", message: "Failed password for invalid user root from 185.220.101.4 port 44812 ssh2.", detail: "sshd[2874]: Failed password for invalid user root from 185.220.101.4 port 44812 ssh2" },
  { id: 18, time: "14:18:22", category: "FTP", source: "vsftpd", level: "Info", message: "OK UPLOAD: Client \"10.0.0.22\", \"/public_html/index.html\", 14820 bytes.", detail: "vsftpd: [deploy] OK UPLOAD: Client \"10.0.0.22\", \"/public_html/index.html\", 14820 bytes, 1.4Mbyte/sec" },
  { id: 19, time: "14:17:10", category: "FTP", source: "ftp-server/account", level: "Warning", message: "Local FTP account 'staging' disabled by administrator.", detail: "Local FTP account 'staging' (disabled, home=/srv/staging, perms=elradfmwMT)" },
  { id: 20, time: "14:23:10", category: "Panel", source: "crosspanel/startup", level: "Info", message: "CrossPanel v1.0.0 started on Darwin.", detail: "CrossPanel API ready on :8000 with SQLite backend." },
  { id: 21, time: "14:22:55", category: "Panel", source: "api/post", level: "Info", message: "POST /api/tunnels/1/start -> 200 (412ms) from 127.0.0.1", detail: "POST /api/tunnels/1/start -> 200 (412ms) from 127.0.0.1" },
];

export function filterLogs(
  logs: LogEntry[],
  category: LogCategory,
  source: string,
  level: LogLevel | "All",
  query: string,
) {
  const q = query.trim().toLowerCase();
  return logs.filter(
    (entry) =>
      (category === "All" || entry.category === category) &&
      (source === "All" || entry.source === source) &&
      (level === "All" || entry.level === level) &&
      (!q ||
        entry.message.toLowerCase().includes(q) ||
        entry.detail.toLowerCase().includes(q) ||
        entry.source.toLowerCase().includes(q) ||
        entry.category.toLowerCase().includes(q)),
  );
}
