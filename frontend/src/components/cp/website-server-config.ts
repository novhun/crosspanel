export type ProductionPreset =
  | "auto"
  | "proxy"
  | "load_balancer"
  | "reverb"
  | "spa"
  | "php_fpm"
  | "laravel"
  | "wordpress"
  | "static";

export type LoadBalancerMethod = "least_conn" | "round_robin" | "ip_hash";

export type UpstreamBackend = {
  address: string;
  weight?: number | undefined;
  maxFails?: number | undefined;
  failTimeout?: string | undefined;
  backup?: boolean | undefined;
};

export type ProductionConfigOptions = {
  preset?: ProductionPreset | undefined;
  gzip?: boolean | undefined;
  securityHeaders?: boolean | undefined;
  staticCache?: boolean | undefined;
  blockSensitiveFiles?: boolean | undefined;
  http2?: boolean | undefined;
  clientMaxBodySize?: string | undefined;
  phpFpmUpstream?: string | undefined;
  sslCertPath?: string | null | undefined;
  sslKeyPath?: string | null | undefined;
  loadBalancerMethod?: LoadBalancerMethod | undefined;
  upstreams?: UpstreamBackend[] | undefined;
  reverbUpstream?: string | undefined;
  reverbCoHostLaravel?: boolean | undefined;
  rateLimit?: boolean | undefined;
  rateLimitRps?: number | undefined;
  cors?: boolean | undefined;
};

export type ServerConfigSite = {
  domain: string;
  root: string;
  index: string;
  engine: string;
  projectType: string;
  target: string;
  proxyPath: string;
  port: string;
  runtime?: string | undefined;
  ssl?: boolean | undefined;
  redirect?: boolean | undefined;
  websocket?: boolean | undefined;
  timeout?: string | undefined;
  host?: string | undefined;
  isWordPress?: boolean | undefined;
  notes?: string | undefined;
  sourceApp?: string | null | undefined;
  sslCertPath?: string | null | undefined;
  sslKeyPath?: string | null | undefined;
};

export type ConfigAuditCheck = {
  id: string;
  label: string;
  passed: boolean;
};

export type ConfigAuditReport = {
  score: number;
  total: number;
  checks: ConfigAuditCheck[];
  warnings: string[];
};

export const DEFAULT_UPSTREAMS: UpstreamBackend[] = [
  { address: "127.0.0.1:3001", weight: 1, maxFails: 3, failTimeout: "30s", backup: false },
  { address: "127.0.0.1:3002", weight: 1, maxFails: 3, failTimeout: "30s", backup: false },
];

export const PRODUCTION_PRESETS: Array<{
  id: ProductionPreset;
  label: string;
  description: string;
}> = [
  { id: "auto", label: "Production Auto", description: "Matches project type, runtime & SSL" },
  { id: "proxy", label: "Reverse Proxy + WS", description: "Node, Next/Nuxt, FastAPI, Django, ASP.NET" },
  { id: "load_balancer", label: "Load Balancer", description: "Multi-node upstream pool with failover & sticky/least-conn" },
  { id: "reverb", label: "Reverb / WS Proxy", description: "Laravel Reverb WebSocket server (/app & /apps) + long timeouts" },
  { id: "spa", label: "SPA (React/Vue/Flutter)", description: "Client-side routing + immutable asset cache" },
  { id: "php_fpm", label: "PHP-FPM", description: "FastCGI PHP runtime with hardened rules" },
  { id: "laravel", label: "Laravel", description: "Serves /public + PHP-FPM + .env protection" },
  { id: "wordpress", label: "WordPress", description: "Permalinks + XML-RPC & wp-config protection" },
  { id: "static", label: "Static Hardened", description: "High-speed static files with caching & gzip" },
];

function sanitizeDomainForLog(domain: string): string {
  const cleaned = domain.toLowerCase().replace(/[^a-z0-9.-]+/g, "_");
  return cleaned || "site";
}

function sanitizeIdentifier(domain: string): string {
  const cleaned = domain.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return cleaned ? `cp_${cleaned}` : "cp_site";
}

function stripProtocol(addr: string): string {
  return addr.trim().replace(/^https?:\/\//i, "").replace(/^wss?:\/\//i, "").replace(/\/+$/, "");
}

function normalizeHttpUrl(addr: string): string {
  const trimmed = addr.trim().replace(/\/+$/, "");
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  return `http://${stripProtocol(trimmed)}`;
}

function normalizeTimeout(raw?: string): number {
  const parsed = Number(raw);
  if (!Number.isFinite(parsed) || parsed < 1) return 60;
  return Math.min(Math.round(parsed), 600);
}

function parseSizeToBytes(size: string): number {
  const trimmed = size.trim().toUpperCase();
  const match = /^(\d+)\s*([KMG]?)(?:B)?$/.exec(trimmed);
  if (!match) return 64 * 1024 * 1024;
  const amount = Number(match[1]);
  const unit = match[2];
  if (unit === "G") return amount * 1024 * 1024 * 1024;
  if (unit === "M") return amount * 1024 * 1024;
  if (unit === "K") return amount * 1024;
  return amount;
}

function toWebSocketUrl(httpTarget: string): string {
  const clean = httpTarget.trim().replace(/\/+$/, "");
  if (clean.startsWith("https://")) return `wss://${clean.slice("https://".length)}`;
  if (clean.startsWith("http://")) return `ws://${clean.slice("http://".length)}`;
  if (clean.startsWith("ws://") || clean.startsWith("wss://")) return clean;
  return `ws://${clean}`;
}

function resolveUpstreams(site: ServerConfigSite, options: ProductionConfigOptions): UpstreamBackend[] {
  const list = (options.upstreams || []).filter((u) => u.address && u.address.trim());
  if (list.length > 0) return list;
  if (site.target?.trim()) {
    const primary = stripProtocol(site.target);
    const m = /^(.*):(\d+)$/.exec(primary);
    const secondary = m ? `${m[1]}:${Number(m[2]) + 1}` : "127.0.0.1:3002";
    return [
      { address: primary, weight: 1, maxFails: 3, failTimeout: "30s", backup: false },
      { address: secondary, weight: 1, maxFails: 3, failTimeout: "30s", backup: false },
    ];
  }
  return DEFAULT_UPSTREAMS;
}

export function detectProductionPreset(site: ServerConfigSite): Exclude<ProductionPreset, "auto"> {
  const haystack = `${site.root || ""} ${site.notes || ""} ${site.sourceApp || ""} ${site.domain || ""}`.toLowerCase();
  if (haystack.includes("reverb") || haystack.includes("websocket")) return "reverb";
  if (haystack.includes("load balancer") || haystack.includes("loadbalancer") || haystack.includes("cluster")) {
    return "load_balancer";
  }
  if (site.projectType === "Proxy Project") return "proxy";
  if (site.isWordPress || haystack.includes("wordpress") || haystack.includes("/wp")) return "wordpress";
  if (haystack.includes("laravel")) return "laravel";
  const runtime = (site.runtime || "").toLowerCase();
  if (runtime.includes("php") || (site.index || "").toLowerCase().endsWith(".php")) return "php_fpm";
  if (
    site.target &&
    /node|next|nuxt|python|fastapi|django|flask|dotnet|c#|asp\.net|go|rust|ruby|java/.test(runtime)
  ) {
    return "proxy";
  }
  if (/react|vue|flutter|vite|svelte|angular|spa|static/.test(`${runtime} ${haystack}`)) {
    return "spa";
  }
  return "static";
}

function resolveDocRoot(root: string, preset: Exclude<ProductionPreset, "auto">): string {
  const clean = (root || "/var/www/html").trim().replace(/\/+$/, "") || "/var/www/html";
  if (preset === "laravel" || preset === "reverb") {
    return clean.endsWith("/public") ? clean : `${clean}/public`;
  }
  return clean;
}

function resolveSslPaths(
  domain: string,
  site: ServerConfigSite,
  options: ProductionConfigOptions
): { cert: string; key: string } {
  const cert =
    options.sslCertPath?.trim() ||
    site.sslCertPath?.trim() ||
    `/etc/letsencrypt/live/${domain}/fullchain.pem`;
  const key =
    options.sslKeyPath?.trim() ||
    site.sslKeyPath?.trim() ||
    `/etc/letsencrypt/live/${domain}/privkey.pem`;
  return { cert, key };
}

function buildNginxProductionConfig(
  site: ServerConfigSite,
  preset: Exclude<ProductionPreset, "auto">,
  options: ProductionConfigOptions
): string {
  const domain = (site.domain || "example.com").trim();
  const safeLog = sanitizeDomainForLog(domain);
  const poolId = sanitizeIdentifier(domain);
  const rawPort = (site.port || "80").trim();
  const sslEnabled = Boolean(site.ssl);
  const redirectEnabled = sslEnabled && site.redirect !== false;
  const http2 = options.http2 !== false;
  const gzip = options.gzip !== false;
  const securityHeaders = options.securityHeaders !== false;
  const staticCache = options.staticCache !== false;
  const blockSensitive = options.blockSensitiveFiles !== false;
  const rateLimit = Boolean(options.rateLimit);
  const rateLimitRps = Math.max(1, Math.min(1000, Math.round(options.rateLimitRps || 30)));
  const cors = Boolean(options.cors);
  const clientMaxBodySize = (options.clientMaxBodySize || "64M").trim();
  const timeout = normalizeTimeout(site.timeout);
  const websocket = site.websocket !== false;
  const target = (site.target || "http://127.0.0.1:3000").trim();
  const proxyPath = (site.proxyPath || "/").trim() || "/";
  const hostHeader = site.host?.trim() ? site.host.trim() : "$host";
  const phpFpm = (options.phpFpmUpstream || "127.0.0.1:9000").trim();
  const lbMethod: LoadBalancerMethod = options.loadBalancerMethod ?? "least_conn";
  const upstreams = resolveUpstreams(site, options);
  const reverbUpstream = stripProtocol(options.reverbUpstream?.trim() || "127.0.0.1:8080");
  const reverbCoHost =
    options.reverbCoHostLaravel !== undefined
      ? options.reverbCoHostLaravel
      : site.projectType !== "Proxy Project";
  const { cert, key } = resolveSslPaths(domain, site, options);
  const useStandardHttpsPort = sslEnabled && (rawPort === "80" || rawPort === "443");
  const mainPort = useStandardHttpsPort ? "443" : rawPort;
  const isLoadBalancer = preset === "load_balancer";
  const isReverb = preset === "reverb";
  const isProxy = preset === "proxy" || (site.projectType === "Proxy Project" && !isLoadBalancer && !isReverb);
  const docRoot = resolveDocRoot(site.root, preset);
  const defaultIndex =
    preset === "php_fpm" || preset === "laravel" || preset === "wordpress" || (isReverb && reverbCoHost)
      ? "index.php index.html"
      : (site.index || "index.html").trim();

  const lines: string[] = [
    `# CrossPanel Production Nginx Config (${preset.toUpperCase()}) — ${domain}`,
    `# Apply via CrossPanel or test with: nginx -t && nginx -s reload`,
    "",
  ];

  if (rateLimit) {
    lines.push(
      `# Rate Limiting Zone (${rateLimitRps} req/s per client IP)`,
      `limit_req_zone $binary_remote_addr zone=${poolId}_rl:10m rate=${rateLimitRps}r/s;`,
      ""
    );
  }

  if (isLoadBalancer) {
    lines.push(`# Load Balancer Upstream Pool (${lbMethod})`, `upstream ${poolId}_pool {`);
    if (lbMethod === "least_conn") {
      lines.push("  least_conn;");
    } else if (lbMethod === "ip_hash") {
      lines.push("  ip_hash;");
    }
    for (const node of upstreams) {
      const addr = stripProtocol(node.address);
      const parts = [`server ${addr}`];
      if (node.weight && node.weight > 1) parts.push(`weight=${Math.round(node.weight)}`);
      parts.push(`max_fails=${node.maxFails ?? 3}`);
      parts.push(`fail_timeout=${node.failTimeout || "30s"}`);
      // Nginx disallows 'backup' with ip_hash
      if (node.backup && lbMethod !== "ip_hash") parts.push("backup");
      lines.push(`  ${parts.join(" ")};`);
    }
    lines.push("  keepalive 32;", "}", "");
  }

  if (isReverb) {
    lines.push(
      "# Laravel Reverb WebSocket Upstream",
      `upstream ${poolId}_reverb {`,
      `  server ${reverbUpstream} max_fails=3 fail_timeout=30s;`,
      "  keepalive 64;",
      "}",
      ""
    );
  }

  if (sslEnabled && redirectEnabled) {
    const redirectTarget =
      mainPort === "443" ? "https://$host$request_uri" : `https://$host:${mainPort}$request_uri`;
    lines.push(
      "server {",
      "  listen 80;",
      "  listen [::]:80;",
      `  server_name ${domain};`,
      "",
      "  # Allow Let's Encrypt ACME HTTP-01 challenges",
      "  location ^~ /.well-known/acme-challenge/ {",
      "    default_type \"text/plain\";",
      "    allow all;",
      "  }",
      "",
      "  location / {",
      `    return 301 ${redirectTarget};`,
      "  }",
      "}",
      ""
    );
  }

  const listenFlags = sslEnabled ? (http2 ? " ssl http2" : " ssl") : "";
  lines.push(
    "server {",
    `  listen ${mainPort}${listenFlags};`,
    `  listen [::]:${mainPort}${listenFlags};`,
    `  server_name ${domain};`,
    "",
    "  server_tokens off;",
    `  client_max_body_size ${clientMaxBodySize};`,
    "  keepalive_timeout 65;",
    ""
  );

  if (sslEnabled) {
    lines.push(
      "  # TLS 1.2 / 1.3 Production Hardening",
      `  ssl_certificate "${cert}";`,
      `  ssl_certificate_key "${key}";`,
      "  ssl_protocols TLSv1.2 TLSv1.3;",
      "  ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;",
      "  ssl_prefer_server_ciphers off;",
      "  ssl_session_timeout 1d;",
      "  ssl_session_cache shared:SSL:10m;",
      "  ssl_session_tickets off;",
      ""
    );
  }

  lines.push(
    `  access_log /var/log/nginx/${safeLog}.access.log;`,
    `  error_log /var/log/nginx/${safeLog}.error.log warn;`,
    ""
  );

  if (securityHeaders) {
    lines.push("  # Production Security Headers");
    if (sslEnabled) {
      lines.push(
        "  add_header Strict-Transport-Security \"max-age=31536000; includeSubDomains; preload\" always;"
      );
    }
    lines.push(
      "  add_header X-Frame-Options \"SAMEORIGIN\" always;",
      "  add_header X-Content-Type-Options \"nosniff\" always;",
      "  add_header Referrer-Policy \"strict-origin-when-cross-origin\" always;",
      "  add_header Permissions-Policy \"camera=(), microphone=(), geolocation=()\" always;",
      ""
    );
  }

  if (cors) {
    lines.push(
      "  # CORS Headers",
      "  add_header Access-Control-Allow-Origin \"*\" always;",
      "  add_header Access-Control-Allow-Methods \"GET, POST, PUT, PATCH, DELETE, OPTIONS\" always;",
      "  add_header Access-Control-Allow-Headers \"Authorization, Content-Type, X-Requested-With\" always;",
      ""
    );
  }

  if (gzip) {
    lines.push(
      "  # Gzip Compression",
      "  gzip on;",
      "  gzip_vary on;",
      "  gzip_proxied any;",
      "  gzip_comp_level 6;",
      "  gzip_min_length 1024;",
      "  gzip_types text/plain text/css text/xml text/javascript application/javascript application/x-javascript application/json application/xml application/rss+xml image/svg+xml application/wasm font/woff2;",
      ""
    );
  }

  const rateLimitDirectives = rateLimit
    ? [`    limit_req zone=${poolId}_rl burst=20 nodelay;`, "    limit_req_status 429;"]
    : [];

  if (isLoadBalancer) {
    lines.push(
      `  location ${proxyPath} {`,
      ...rateLimitDirectives,
      `    proxy_pass http://${poolId}_pool;`,
      "    proxy_http_version 1.1;",
      `    proxy_set_header Host ${hostHeader};`,
      "    proxy_set_header X-Real-IP $remote_addr;",
      "    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
      "    proxy_set_header X-Forwarded-Proto $scheme;",
      "    proxy_set_header X-Forwarded-Host $host;",
      "    proxy_set_header X-Forwarded-Port $server_port;"
    );
    if (websocket) {
      lines.push(
        "    proxy_set_header Upgrade $http_upgrade;",
        "    proxy_set_header Connection \"upgrade\";"
      );
    } else {
      lines.push("    proxy_set_header Connection \"\";");
    }
    lines.push(
      "    proxy_next_upstream error timeout invalid_header http_502 http_503 http_504;",
      "    proxy_next_upstream_tries 3;",
      `    proxy_connect_timeout ${timeout}s;`,
      `    proxy_send_timeout ${timeout}s;`,
      `    proxy_read_timeout ${timeout}s;`,
      `    send_timeout ${timeout}s;`,
      "    proxy_buffering off;",
      "  }"
    );
  } else if (isReverb) {
    const reverbLocationLines = (locPath: string, readTimeoutSec: number) => [
      `  location ${locPath} {`,
      ...rateLimitDirectives,
      "    proxy_http_version 1.1;",
      "    proxy_set_header Host $http_host;",
      "    proxy_set_header Scheme $scheme;",
      "    proxy_set_header SERVER_PORT $server_port;",
      "    proxy_set_header REMOTE_ADDR $remote_addr;",
      "    proxy_set_header X-Real-IP $remote_addr;",
      "    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
      "    proxy_set_header X-Forwarded-Proto $scheme;",
      "    proxy_set_header Upgrade $http_upgrade;",
      "    proxy_set_header Connection \"Upgrade\";",
      `    proxy_pass http://${poolId}_reverb;`,
      `    proxy_read_timeout ${readTimeoutSec}s;`,
      `    proxy_send_timeout ${readTimeoutSec}s;`,
      "    proxy_buffering off;",
      "  }",
    ];

    if (reverbCoHost) {
      lines.push(
        `  root "${docRoot}";`,
        `  index ${defaultIndex};`,
        "",
        "  # Laravel Reverb WebSocket Endpoints (/app & /apps)",
        ...reverbLocationLines("/app", 3600),
        "",
        ...reverbLocationLines("/apps", 60),
        "",
        "  # Laravel Application Routes",
        "  location / {",
        ...rateLimitDirectives,
        "    try_files $uri $uri/ /index.php?$query_string;",
        "  }",
        "",
        "  location ~ \\.php$ {",
        "    try_files $uri =404;",
        "    include fastcgi_params;",
        "    fastcgi_index index.php;",
        "    fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;",
        `    fastcgi_pass ${phpFpm};`,
        "    fastcgi_hide_header X-Powered-By;",
        `    fastcgi_read_timeout ${timeout}s;`,
        "  }"
      );
      if (staticCache) {
        lines.push(
          "",
          "  # Immutable Static Asset Caching",
          "  location ~* \\.(?:css|js|mjs|map|woff2?|ttf|otf|eot|svg|png|jpe?g|gif|ico|webp|avif|wasm)$ {",
          "    expires 30d;",
          "    add_header Cache-Control \"public, max-age=2592000, immutable\";",
          "    access_log off;",
          "    log_not_found off;",
          "  }"
        );
      }
    } else {
      lines.push(
        "  # Dedicated Laravel Reverb / WebSocket Proxy",
        ...reverbLocationLines("/", 3600)
      );
    }
  } else if (isProxy) {
    lines.push(
      `  location ${proxyPath} {`,
      ...rateLimitDirectives,
      `    proxy_pass ${target};`,
      "    proxy_http_version 1.1;",
      `    proxy_set_header Host ${hostHeader};`,
      "    proxy_set_header X-Real-IP $remote_addr;",
      "    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
      "    proxy_set_header X-Forwarded-Proto $scheme;",
      "    proxy_set_header X-Forwarded-Host $host;",
      "    proxy_set_header X-Forwarded-Port $server_port;"
    );
    if (websocket) {
      lines.push(
        "    proxy_set_header Upgrade $http_upgrade;",
        "    proxy_set_header Connection \"upgrade\";"
      );
    }
    lines.push(
      `    proxy_connect_timeout ${timeout}s;`,
      `    proxy_send_timeout ${timeout}s;`,
      `    proxy_read_timeout ${timeout}s;`,
      `    send_timeout ${timeout}s;`,
      "    proxy_buffering off;",
      "  }"
    );
  } else {
    lines.push(`  root "${docRoot}";`, `  index ${defaultIndex};`, "");

    if (preset === "spa") {
      lines.push(
        "  location / {",
        ...rateLimitDirectives,
        "    try_files $uri $uri/ /index.html;",
        "  }"
      );
    } else if (preset === "laravel") {
      lines.push(
        "  location / {",
        ...rateLimitDirectives,
        "    try_files $uri $uri/ /index.php?$query_string;",
        "  }"
      );
    } else if (preset === "wordpress") {
      lines.push(
        "  location / {",
        ...rateLimitDirectives,
        "    try_files $uri $uri/ /index.php?$args;",
        "  }",
        "",
        "  # WordPress Hardening",
        "  location = /xmlrpc.php {",
        "    deny all;",
        "    access_log off;",
        "    log_not_found off;",
        "  }",
        "  location ~* /(?:uploads|files)/.*\\.php$ {",
        "    deny all;",
        "  }",
        "  location ~* /wp-config\\.php$ {",
        "    deny all;",
        "  }"
      );
    } else if (preset === "php_fpm") {
      lines.push(
        "  location / {",
        ...rateLimitDirectives,
        "    try_files $uri $uri/ /index.php?$query_string;",
        "  }"
      );
    } else {
      lines.push(
        "  location / {",
        ...rateLimitDirectives,
        "    try_files $uri $uri/ =404;",
        "  }"
      );
    }

    if (preset === "php_fpm" || preset === "laravel" || preset === "wordpress") {
      lines.push(
        "",
        "  location ~ \\.php$ {",
        "    try_files $uri =404;",
        "    include fastcgi_params;",
        "    fastcgi_index index.php;",
        "    fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;",
        `    fastcgi_pass ${phpFpm};`,
        "    fastcgi_hide_header X-Powered-By;",
        `    fastcgi_read_timeout ${timeout}s;`,
        "  }"
      );
    }

    if (staticCache) {
      lines.push(
        "",
        "  # Immutable Static Asset Caching",
        "  location ~* \\.(?:css|js|mjs|map|woff2?|ttf|otf|eot|svg|png|jpe?g|gif|ico|webp|avif|wasm)$ {",
        "    expires 30d;",
        "    add_header Cache-Control \"public, max-age=2592000, immutable\";",
        "    access_log off;",
        "    log_not_found off;",
        "  }"
      );
    }
  }

  if (blockSensitive) {
    lines.push(
      "",
      "  # Protect Hidden & Sensitive Files",
      "  location ~ /\\.(?!well-known) {",
      "    deny all;",
      "    access_log off;",
      "    log_not_found off;",
      "  }",
      "  location ~* (?:\\.(?:env|git|hg|svn|bak|old|sql|sqlite|log|ini)|composer\\.(?:json|lock)|package(?:-lock)?\\.json)$ {",
      "    deny all;",
      "    access_log off;",
      "    log_not_found off;",
      "  }"
    );
  }

  lines.push("}");
  return lines.join("\n");
}

function buildApacheProductionConfig(
  site: ServerConfigSite,
  preset: Exclude<ProductionPreset, "auto">,
  options: ProductionConfigOptions
): string {
  const domain = (site.domain || "example.com").trim();
  const safeLog = sanitizeDomainForLog(domain);
  const poolId = sanitizeIdentifier(domain);
  const rawPort = (site.port || "80").trim();
  const sslEnabled = Boolean(site.ssl);
  const redirectEnabled = sslEnabled && site.redirect !== false;
  const http2 = options.http2 !== false;
  const gzip = options.gzip !== false;
  const securityHeaders = options.securityHeaders !== false;
  const staticCache = options.staticCache !== false;
  const blockSensitive = options.blockSensitiveFiles !== false;
  const rateLimit = Boolean(options.rateLimit);
  const cors = Boolean(options.cors);
  const maxBodyBytes = parseSizeToBytes(options.clientMaxBodySize || "64M");
  const timeout = normalizeTimeout(site.timeout);
  const websocket = site.websocket !== false;
  const target = (site.target || "http://127.0.0.1:3000").trim();
  const wsTarget = toWebSocketUrl(target);
  const proxyPath = (site.proxyPath || "/").trim() || "/";
  const phpFpm = (options.phpFpmUpstream || "127.0.0.1:9000").trim();
  const lbMethod: LoadBalancerMethod = options.loadBalancerMethod ?? "least_conn";
  const upstreams = resolveUpstreams(site, options);
  const reverbUpstream = stripProtocol(options.reverbUpstream?.trim() || "127.0.0.1:8080");
  const reverbCoHost =
    options.reverbCoHostLaravel !== undefined
      ? options.reverbCoHostLaravel
      : site.projectType !== "Proxy Project";
  const { cert, key } = resolveSslPaths(domain, site, options);
  const useStandardHttpsPort = sslEnabled && (rawPort === "80" || rawPort === "443");
  const mainPort = useStandardHttpsPort ? "443" : rawPort;
  const isLoadBalancer = preset === "load_balancer";
  const isReverb = preset === "reverb";
  const isProxy = preset === "proxy" || (site.projectType === "Proxy Project" && !isLoadBalancer && !isReverb);
  const docRoot = resolveDocRoot(site.root, preset);
  const defaultIndex =
    preset === "php_fpm" || preset === "laravel" || preset === "wordpress" || (isReverb && reverbCoHost)
      ? "index.php index.html"
      : (site.index || "index.html").trim();

  const lines: string[] = [
    `# CrossPanel Production Apache Config (${preset.toUpperCase()}) — ${domain}`,
    `# Apply via CrossPanel or test with: apachectl -t && apachectl -k graceful`,
    "",
  ];

  if (sslEnabled && redirectEnabled) {
    const redirectHost =
      mainPort === "443"
        ? "https://%{HTTP_HOST}%{REQUEST_URI}"
        : `https://%{HTTP_HOST}:${mainPort}%{REQUEST_URI}`;
    lines.push(
      "<VirtualHost *:80>",
      `  ServerName ${domain}`,
      "  <IfModule mod_rewrite.c>",
      "    RewriteEngine On",
      "    RewriteCond %{REQUEST_URI} !^/\\.well-known/acme-challenge/",
      `    RewriteRule ^ ${redirectHost} [END,NE,R=301]`,
      "  </IfModule>",
      "</VirtualHost>",
      ""
    );
  }

  lines.push(
    `<VirtualHost *:${mainPort}>`,
    `  ServerName ${domain}`,
    `  LimitRequestBody ${maxBodyBytes}`,
    ""
  );

  if (http2) {
    lines.push(
      "  <IfModule mod_http2.c>",
      sslEnabled ? "    Protocols h2 h2c http/1.1" : "    Protocols h2c http/1.1",
      "  </IfModule>",
      ""
    );
  }

  if (sslEnabled) {
    lines.push(
      "  # TLS 1.2 / 1.3 Production Hardening",
      "  <IfModule mod_ssl.c>",
      "    SSLEngine on",
      "    SSLProtocol all -SSLv3 -TLSv1 -TLSv1.1",
      "    SSLHonorCipherOrder off",
      "    SSLSessionTickets off",
      `    SSLCertificateFile "${cert}"`,
      `    SSLCertificateKeyFile "${key}"`,
      "  </IfModule>",
      ""
    );
  }

  lines.push(
    `  ErrorLog "logs/${safeLog}-error.log"`,
    `  CustomLog "logs/${safeLog}-access.log" combined`,
    ""
  );

  if (securityHeaders || cors) {
    lines.push("  # Production Security & CORS Headers", "  <IfModule mod_headers.c>");
    if (securityHeaders) {
      lines.push(
        "    Header always unset X-Powered-By",
        "    Header always set X-Frame-Options \"SAMEORIGIN\"",
        "    Header always set X-Content-Type-Options \"nosniff\"",
        "    Header always set Referrer-Policy \"strict-origin-when-cross-origin\"",
        "    Header always set Permissions-Policy \"camera=(), microphone=(), geolocation=()\""
      );
      if (sslEnabled) {
        lines.push(
          "    Header always set Strict-Transport-Security \"max-age=31536000; includeSubDomains; preload\""
        );
      }
    }
    if (cors) {
      lines.push(
        "    Header always set Access-Control-Allow-Origin \"*\"",
        "    Header always set Access-Control-Allow-Methods \"GET, POST, PUT, PATCH, DELETE, OPTIONS\"",
        "    Header always set Access-Control-Allow-Headers \"Authorization, Content-Type, X-Requested-With\""
      );
    }
    lines.push("  </IfModule>", "");
  }

  if (rateLimit) {
    lines.push(
      "  # Request Timeout & Slowloris Protection",
      "  <IfModule mod_reqtimeout.c>",
      "    RequestReadTimeout header=20-40,MinRate=500 body=20,MinRate=500",
      "  </IfModule>",
      ""
    );
  }

  if (gzip) {
    lines.push(
      "  # Gzip / Deflate Compression",
      "  <IfModule mod_deflate.c>",
      "    AddOutputFilterByType DEFLATE text/html text/plain text/xml text/css text/javascript application/javascript application/json application/xml image/svg+xml application/wasm",
      "  </IfModule>",
      ""
    );
  }

  if (isLoadBalancer) {
    const apacheLbMethod = lbMethod === "least_conn" ? "bybusyness" : "byrequests";
    lines.push(
      `  # Load Balancer Pool (${lbMethod} -> ${apacheLbMethod})`,
      "  ProxyRequests Off",
      "  ProxyPreserveHost On",
      `  ProxyTimeout ${timeout}`,
      "  <IfModule mod_headers.c>",
      `    RequestHeader set X-Forwarded-Proto "${sslEnabled ? "https" : "http"}"`,
      `    RequestHeader set X-Forwarded-Port "${mainPort}"`
    );
    if (lbMethod === "ip_hash") {
      lines.push(
        "    Header add Set-Cookie \"ROUTEID=.%{BALANCER_WORKER_ROUTE}e; path=/\" env=BALANCER_ROUTE_CHANGED"
      );
    }
    lines.push("  </IfModule>", `  <Proxy "balancer://${poolId}_pool">`);
    upstreams.forEach((node, idx) => {
      const url = normalizeHttpUrl(node.address);
      const attrs: string[] = [];
      if (node.weight && node.weight > 1) attrs.push(`loadfactor=${Math.round(node.weight)}`);
      attrs.push("retry=30");
      if (lbMethod === "ip_hash") attrs.push(`route=node${idx + 1}`);
      if (node.backup) attrs.push("status=+H");
      lines.push(`    BalancerMember "${url}" ${attrs.join(" ")}`);
    });
    lines.push(`    ProxySet lbmethod=${apacheLbMethod}`);
    if (lbMethod === "ip_hash") {
      lines.push("    ProxySet stickysession=ROUTEID");
    }
    lines.push("  </Proxy>");
    if (websocket && upstreams[0]) {
      const primaryWs = toWebSocketUrl(normalizeHttpUrl(upstreams[0].address));
      const wsRulePattern =
        proxyPath === "/" ? "^/(.*)" : `^${proxyPath.replace(/\/+$/, "")}(.*)`;
      lines.push(
        "  <IfModule mod_rewrite.c>",
        "    RewriteEngine On",
        "    RewriteCond %{HTTP:Upgrade} =websocket [NC]",
        `    RewriteRule ${wsRulePattern} ${primaryWs}/$1 [P,L]`,
        "  </IfModule>"
      );
    }
    const balancerPath = proxyPath === "/" ? "/" : proxyPath;
    lines.push(
      `  ProxyPass "${proxyPath}" "balancer://${poolId}_pool${balancerPath}"`,
      `  ProxyPassReverse "${proxyPath}" "balancer://${poolId}_pool${balancerPath}"`
    );
  } else if (isReverb) {
    lines.push(
      "  # Laravel Reverb WebSocket Proxy (/app & /apps)",
      "  ProxyRequests Off",
      "  ProxyPreserveHost On",
      "  ProxyTimeout 3600",
      "  <IfModule mod_headers.c>",
      `    RequestHeader set X-Forwarded-Proto "${sslEnabled ? "https" : "http"}"`,
      `    RequestHeader set X-Forwarded-Port "${mainPort}"`,
      "  </IfModule>",
      "  <IfModule mod_rewrite.c>",
      "    RewriteEngine On",
      "    RewriteCond %{HTTP:Upgrade} =websocket [NC]",
      reverbCoHost
        ? `    RewriteRule ^/(app|apps)(.*) ws://${reverbUpstream}/$1$2 [P,L]`
        : `    RewriteRule ^/(.*) ws://${reverbUpstream}/$1 [P,L]`,
      "  </IfModule>"
    );
    if (reverbCoHost) {
      const fcgiTarget = phpFpm.startsWith("unix:")
        ? `proxy:${phpFpm}|fcgi://localhost`
        : `proxy:fcgi://${phpFpm}`;
      lines.push(
        `  ProxyPass "/app" "http://${reverbUpstream}/app" timeout=3600`,
        `  ProxyPassReverse "/app" "http://${reverbUpstream}/app"`,
        `  ProxyPass "/apps" "http://${reverbUpstream}/apps" timeout=60`,
        `  ProxyPassReverse "/apps" "http://${reverbUpstream}/apps"`,
        "",
        `  DocumentRoot "${docRoot}"`,
        `  DirectoryIndex ${defaultIndex}`,
        "",
        `  <Directory "${docRoot}">`,
        "    Options -Indexes +FollowSymLinks",
        "    AllowOverride All",
        "    Require all granted",
        "    <IfModule mod_rewrite.c>",
        "      RewriteEngine On",
        "      RewriteCond %{REQUEST_FILENAME} !-f",
        "      RewriteCond %{REQUEST_FILENAME} !-d",
        "      RewriteRule ^ index.php [L]",
        "    </IfModule>",
        "  </Directory>",
        "",
        "  <FilesMatch \"\\.php$\">",
        `    SetHandler "${fcgiTarget}"`,
        "  </FilesMatch>"
      );
    } else {
      lines.push(
        `  ProxyPass "/" "http://${reverbUpstream}/" timeout=3600`,
        `  ProxyPassReverse "/" "http://${reverbUpstream}/"`
      );
    }
  } else if (isProxy) {
    lines.push(
      "  # Reverse Proxy Configuration",
      "  ProxyRequests Off",
      "  ProxyPreserveHost On",
      `  ProxyTimeout ${timeout}`,
      "  <IfModule mod_headers.c>",
      `    RequestHeader set X-Forwarded-Proto "${sslEnabled ? "https" : "http"}"`,
      `    RequestHeader set X-Forwarded-Port "${mainPort}"`,
      "  </IfModule>"
    );
    if (websocket) {
      const wsRulePattern =
        proxyPath === "/" ? "^/(.*)" : `^${proxyPath.replace(/\/+$/, "")}(.*)`;
      lines.push(
        "  <IfModule mod_rewrite.c>",
        "    RewriteEngine On",
        "    RewriteCond %{HTTP:Upgrade} =websocket [NC]",
        `    RewriteRule ${wsRulePattern} ${wsTarget}/$1 [P,L]`,
        "  </IfModule>"
      );
    }
    lines.push(
      `  ProxyPass "${proxyPath}" "${target}" retry=0 timeout=${timeout}`,
      `  ProxyPassReverse "${proxyPath}" "${target}"`
    );
  } else {
    lines.push(
      `  DocumentRoot "${docRoot}"`,
      `  DirectoryIndex ${defaultIndex}`,
      "",
      `  <Directory "${docRoot}">`,
      "    Options -Indexes +FollowSymLinks",
      "    AllowOverride All",
      "    Require all granted"
    );

    if (preset === "spa") {
      lines.push(
        "    <IfModule mod_rewrite.c>",
        "      RewriteEngine On",
        "      RewriteBase /",
        "      RewriteRule ^index\\.html$ - [L]",
        "      RewriteCond %{REQUEST_FILENAME} !-f",
        "      RewriteCond %{REQUEST_FILENAME} !-d",
        "      RewriteRule . /index.html [L]",
        "    </IfModule>"
      );
    } else if (preset === "laravel" || preset === "wordpress" || preset === "php_fpm") {
      lines.push(
        "    <IfModule mod_rewrite.c>",
        "      RewriteEngine On",
        "      RewriteCond %{REQUEST_FILENAME} !-f",
        "      RewriteCond %{REQUEST_FILENAME} !-d",
        "      RewriteRule ^ index.php [L]",
        "    </IfModule>"
      );
    }

    lines.push("  </Directory>");

    if (preset === "php_fpm" || preset === "laravel" || preset === "wordpress") {
      const fcgiTarget = phpFpm.startsWith("unix:")
        ? `proxy:${phpFpm}|fcgi://localhost`
        : `proxy:fcgi://${phpFpm}`;
      lines.push(
        "",
        "  # PHP-FPM FastCGI Handler",
        "  <FilesMatch \"\\.php$\">",
        `    SetHandler "${fcgiTarget}"`,
        "  </FilesMatch>"
      );
    }

    if (preset === "wordpress") {
      lines.push(
        "",
        "  # WordPress Hardening",
        "  <FilesMatch \"^(?:xmlrpc|wp-config)\\.php$\">",
        "    Require all denied",
        "  </FilesMatch>"
      );
    }

    if (staticCache) {
      lines.push(
        "",
        "  # Static Asset Caching",
        "  <IfModule mod_expires.c>",
        "    ExpiresActive On",
        "    ExpiresByType text/css \"access plus 30 days\"",
        "    ExpiresByType application/javascript \"access plus 30 days\"",
        "    ExpiresByType image/svg+xml \"access plus 30 days\"",
        "    ExpiresByType image/webp \"access plus 30 days\"",
        "    ExpiresByType image/png \"access plus 30 days\"",
        "    ExpiresByType image/jpeg \"access plus 30 days\"",
        "    ExpiresByType font/woff2 \"access plus 1 year\"",
        "  </IfModule>"
      );
    }
  }

  if (blockSensitive) {
    lines.push(
      "",
      "  # Protect Hidden & Sensitive Files",
      "  <FilesMatch \"^(?:\\.(?!well-known)|composer\\.(?:json|lock)|package(?:-lock)?\\.json|.*\\.env|.*\\.sql|.*\\.bak)$\">",
      "    Require all denied",
      "  </FilesMatch>"
    );
  }

  lines.push("</VirtualHost>");
  return lines.join("\n");
}

export function serverConfigPreview(
  site: ServerConfigSite,
  options: ProductionConfigOptions = {}
): string {
  const requested = options.preset ?? "auto";
  const resolvedPreset = requested === "auto" ? detectProductionPreset(site) : requested;
  if (site.engine === "Apache") {
    return buildApacheProductionConfig(site, resolvedPreset, options);
  }
  return buildNginxProductionConfig(site, resolvedPreset, options);
}

export function analyzeServerConfig(config: string, engine: string): ConfigAuditReport {
  const text = config || "";
  const isApache = engine.toLowerCase() === "apache";
  const isLoadBalancer = isApache
    ? /<Proxy\s+"?balancer:\/\//i.test(text)
    : /\bupstream\s+\S+\s*\{/i.test(text) && /proxy_next_upstream/i.test(text);
  const isReverb =
    /Reverb|location\s+\/app\b|ProxyPass\s+"\/app"/i.test(text) &&
    (isApache ? /ws:\/\//i.test(text) : /Upgrade\s+\$http_upgrade/i.test(text));
  const isProxy = isApache ? /\bProxyPass\b/i.test(text) : /\bproxy_pass\b/i.test(text);

  const checks: ConfigAuditCheck[] = [
    {
      id: "security",
      label: "Security headers",
      passed:
        /X-Frame-Options/i.test(text) && /X-Content-Type-Options/i.test(text),
    },
    {
      id: "compression",
      label: isApache ? "Deflate / Gzip" : "Gzip",
      passed: isApache ? /mod_deflate|DEFLATE/i.test(text) : /\bgzip\s+on\b/i.test(text),
    },
    {
      id: "hidden",
      label: "Block .env / dotfiles",
      passed: isApache
        ? /<FilesMatch[^>]*\.env|Require all denied/i.test(text)
        : /location\s+~\s+\/\\\.|deny all/i.test(text),
    },
    {
      id: "http2",
      label: "HTTP/2",
      passed: isApache ? /\bProtocols\s+[^\n]*\bh2\b/i.test(text) : /\bhttp2\b/i.test(text),
    },
    {
      id: "tls",
      label: "TLS 1.2/1.3",
      passed: isApache
        ? /SSLEngine\s+on/i.test(text) && /TLSv1\.2|-TLSv1\.1/i.test(text)
        : /ssl_protocols[^\n]*TLSv1\.2/i.test(text),
    },
    isLoadBalancer
      ? {
          id: "lb",
          label: "Load Balancer Pool",
          passed: isApache
            ? /BalancerMember/i.test(text) && /ProxySet\s+lbmethod=/i.test(text)
            : /\bupstream\b/i.test(text) && /proxy_next_upstream/i.test(text),
        }
      : isReverb
        ? {
            id: "reverb",
            label: "Reverb WebSocket",
            passed: isApache
              ? /ProxyTimeout\s+3600/i.test(text) && /ws:\/\//i.test(text)
              : /Upgrade\s+\$http_upgrade/i.test(text) && /proxy_read_timeout\s+3600s/i.test(text),
          }
        : isProxy
          ? {
              id: "proxy",
              label: "Proxy & WS headers",
              passed: isApache
                ? /ProxyPreserveHost\s+On/i.test(text) && /X-Forwarded-Proto/i.test(text)
                : /X-Forwarded-For/i.test(text) && /X-Forwarded-Proto/i.test(text),
            }
          : {
              id: "cache",
              label: "Static cache",
              passed: isApache
                ? /mod_expires|ExpiresActive\s+On|Cache-Control/i.test(text)
                : /\bexpires\s+\d+|Cache-Control/i.test(text),
            },
  ];

  const warnings: string[] = [];
  if (/\bSSLv3\b/i.test(text) && !/-SSLv3/i.test(text)) {
    warnings.push("Insecure SSLv3 protocol detected — use TLSv1.2 and TLSv1.3 only.");
  }
  if (!isApache && /server_tokens\s+on\b/i.test(text)) {
    warnings.push("server_tokens is enabled — set `server_tokens off;` in production.");
  }
  if (isApache && /Options\s+[^\n]*\+Indexes/i.test(text)) {
    warnings.push("Directory indexing (+Indexes) is enabled — use `-Indexes` in production.");
  }
  if (isProxy && !isApache && !/X-Forwarded-Proto/i.test(text)) {
    warnings.push("Missing X-Forwarded-Proto header — backend apps may generate http:// redirects.");
  }
  if (!isApache && /\bip_hash\s*;/.test(text) && /\bbackup\s*;/.test(text)) {
    warnings.push("Nginx does not allow `backup` servers inside an `ip_hash` upstream block.");
  }

  const score = checks.filter((c) => c.passed).length;
  return { score, total: checks.length, checks, warnings };
}

export function validServerPort(port: string) {
  return /^\d+$/.test(port) && Number(port) >= 1 && Number(port) <= 65535;
}
