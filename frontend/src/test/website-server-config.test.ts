import { describe, expect, it } from "vitest";
import {
  analyzeServerConfig,
  detectProductionPreset,
  serverConfigPreview,
  validServerPort,
} from "@/components/cp/website-server-config";

describe("website server config previews", () => {
  it("generates reverse proxy rules for Apache proxy projects", () => {
    const preview = serverConfigPreview({
      domain: "api.example.com",
      root: "/var/www/api",
      index: "index.html",
      engine: "Apache",
      projectType: "Proxy Project",
      target: "http://127.0.0.1:3000",
      proxyPath: "/api",
      port: "8080",
    });
    expect(preview).toContain("http://127.0.0.1:3000");
    expect(preview).toContain("/api");
    expect(preview).toContain("api.example.com");
    expect(preview).toContain("8080");
    expect(preview).toContain("ProxyPreserveHost On");
    expect(preview).toContain("X-Forwarded-Proto");
    expect(preview).toContain("ws://127.0.0.1:3000");
    expect(preview).not.toContain("DocumentRoot");
  });

  it("generates production Nginx HTTPS + HTTP/2 + security + gzip + WebSocket proxy config", () => {
    const preview = serverConfigPreview({
      domain: "app.example.com",
      root: "/var/www/app",
      index: "index.html",
      engine: "Nginx",
      projectType: "Proxy Project",
      target: "http://127.0.0.1:5001",
      proxyPath: "/",
      port: "80",
      ssl: true,
      redirect: true,
      websocket: true,
      timeout: "120",
    });
    expect(preview).toContain("return 301 https://$host$request_uri;");
    expect(preview).toContain("listen 443 ssl http2;");
    expect(preview).toContain("ssl_protocols TLSv1.2 TLSv1.3;");
    expect(preview).toContain("Strict-Transport-Security");
    expect(preview).toContain("X-Content-Type-Options");
    expect(preview).toContain("server_tokens off;");
    expect(preview).toContain("gzip on;");
    expect(preview).toContain("proxy_pass http://127.0.0.1:5001;");
    expect(preview).toContain("proxy_set_header Upgrade $http_upgrade;");
    expect(preview).toContain("proxy_read_timeout 120s;");
    expect(preview).toContain("location ~ /\\.(?!well-known)");

    const audit = analyzeServerConfig(preview, "Nginx");
    expect(audit.score).toBe(audit.total);
    expect(audit.warnings).toHaveLength(0);
  });

  it("generates production Apache HTTPS + HTTP/2 + WordPress & Laravel presets", () => {
    const wp = serverConfigPreview(
      {
        domain: "blog.example.com",
        root: "/var/www/wordpress",
        index: "index.php",
        engine: "Apache",
        projectType: "Website",
        target: "",
        proxyPath: "/",
        port: "80",
        runtime: "PHP 8.3",
        ssl: true,
        redirect: true,
        isWordPress: true,
      },
      { preset: "wordpress" }
    );
    expect(wp).toContain("<VirtualHost *:80>");
    expect(wp).toContain("<VirtualHost *:443>");
    expect(wp).toContain("Protocols h2 h2c http/1.1");
    expect(wp).toContain("SSLProtocol all -SSLv3 -TLSv1 -TLSv1.1");
    expect(wp).toContain("Strict-Transport-Security");
    expect(wp).toContain("xmlrpc|wp-config");
    expect(wp).toContain("SetHandler \"proxy:fcgi://127.0.0.1:9000\"");
    expect(wp).toContain("Options -Indexes +FollowSymLinks");

    const audit = analyzeServerConfig(wp, "Apache");
    expect(audit.score).toBe(audit.total);
    expect(audit.warnings).toHaveLength(0);

    const laravelNginx = serverConfigPreview(
      {
        domain: "shop.example.com",
        root: "/var/www/laravel-shop",
        index: "index.php",
        engine: "Nginx",
        projectType: "Website",
        target: "",
        proxyPath: "/",
        port: "80",
        runtime: "PHP 8.3",
      },
      { preset: "laravel" }
    );
    expect(laravelNginx).toContain('root "/var/www/laravel-shop/public";');
    expect(laravelNginx).toContain("try_files $uri $uri/ /index.php?$query_string;");
    expect(laravelNginx).toContain("fastcgi_pass 127.0.0.1:9000;");
  });

  it("auto-detects presets accurately", () => {
    expect(
      detectProductionPreset({
        domain: "spa.example.com",
        root: "/var/www/react",
        index: "index.html",
        engine: "Nginx",
        projectType: "Website",
        target: "",
        proxyPath: "/",
        port: "80",
        runtime: "Static",
      })
    ).toBe("spa");
    expect(
      detectProductionPreset({
        domain: "wp.example.com",
        root: "/var/www/wp",
        index: "index.php",
        engine: "Apache",
        projectType: "Website",
        target: "",
        proxyPath: "/",
        port: "80",
        runtime: "PHP 8.3",
        isWordPress: true,
      })
    ).toBe("wordpress");
  });

  it("generates production Nginx & Apache Load Balancer configs with failover and sticky options", () => {
    const nginxLb = serverConfigPreview(
      {
        domain: "api.example.com",
        root: "/var/www/api",
        index: "index.html",
        engine: "Nginx",
        projectType: "Proxy Project",
        target: "http://127.0.0.1:3001",
        proxyPath: "/",
        port: "80",
        ssl: true,
        redirect: true,
        websocket: true,
      },
      {
        preset: "load_balancer",
        loadBalancerMethod: "least_conn",
        rateLimit: true,
        rateLimitRps: 50,
        cors: true,
        upstreams: [
          { address: "127.0.0.1:3001", weight: 2, maxFails: 3, failTimeout: "30s" },
          { address: "127.0.0.1:3002", weight: 1, maxFails: 3, failTimeout: "30s" },
          { address: "127.0.0.1:3003", backup: true },
        ],
      }
    );
    expect(nginxLb).toContain("limit_req_zone $binary_remote_addr");
    expect(nginxLb).toContain("rate=50r/s;");
    expect(nginxLb).toContain("upstream cp_api_example_com_pool {");
    expect(nginxLb).toContain("least_conn;");
    expect(nginxLb).toContain("server 127.0.0.1:3001 weight=2 max_fails=3 fail_timeout=30s;");
    expect(nginxLb).toContain("server 127.0.0.1:3003 max_fails=3 fail_timeout=30s backup;");
    expect(nginxLb).toContain("proxy_pass http://cp_api_example_com_pool;");
    expect(nginxLb).toContain("proxy_next_upstream error timeout invalid_header http_502 http_503 http_504;");
    expect(nginxLb).toContain("Access-Control-Allow-Origin");

    const nginxAudit = analyzeServerConfig(nginxLb, "Nginx");
    expect(nginxAudit.score).toBe(nginxAudit.total);
    expect(nginxAudit.warnings).toHaveLength(0);

    const apacheLb = serverConfigPreview(
      {
        domain: "api.example.com",
        root: "/var/www/api",
        index: "index.html",
        engine: "Apache",
        projectType: "Proxy Project",
        target: "http://127.0.0.1:3001",
        proxyPath: "/",
        port: "80",
        ssl: true,
        redirect: true,
      },
      {
        preset: "load_balancer",
        loadBalancerMethod: "ip_hash",
        upstreams: [
          { address: "127.0.0.1:3001", weight: 2 },
          { address: "127.0.0.1:3002", backup: true },
        ],
      }
    );
    expect(apacheLb).toContain('<Proxy "balancer://cp_api_example_com_pool">');
    expect(apacheLb).toContain('BalancerMember "http://127.0.0.1:3001" loadfactor=2 retry=30 route=node1');
    expect(apacheLb).toContain('BalancerMember "http://127.0.0.1:3002" retry=30 route=node2 status=+H');
    expect(apacheLb).toContain("ProxySet stickysession=ROUTEID");
    expect(apacheLb).not.toContain("DocumentRoot");

    const apacheAudit = analyzeServerConfig(apacheLb, "Apache");
    expect(apacheAudit.score).toBe(apacheAudit.total);
    expect(apacheAudit.warnings).toHaveLength(0);
  });

  it("generates Laravel Reverb WebSocket proxy configs for Nginx and Apache", () => {
    const nginxReverb = serverConfigPreview(
      {
        domain: "app.example.com",
        root: "/var/www/laravel",
        index: "index.php",
        engine: "Nginx",
        projectType: "Website",
        target: "",
        proxyPath: "/",
        port: "80",
        runtime: "PHP 8.3",
        ssl: true,
        redirect: true,
      },
      {
        preset: "reverb",
        reverbUpstream: "127.0.0.1:8080",
        reverbCoHostLaravel: true,
      }
    );
    expect(nginxReverb).toContain("upstream cp_app_example_com_reverb {");
    expect(nginxReverb).toContain("server 127.0.0.1:8080");
    expect(nginxReverb).toContain("location /app {");
    expect(nginxReverb).toContain("location /apps {");
    expect(nginxReverb).toContain("proxy_read_timeout 3600s;");
    expect(nginxReverb).toContain('root "/var/www/laravel/public";');

    const nginxAudit = analyzeServerConfig(nginxReverb, "Nginx");
    expect(nginxAudit.score).toBe(nginxAudit.total);

    const apacheReverb = serverConfigPreview(
      {
        domain: "ws.example.com",
        root: "/var/www/laravel",
        index: "index.php",
        engine: "Apache",
        projectType: "Proxy Project",
        target: "http://127.0.0.1:8080",
        proxyPath: "/",
        port: "80",
        ssl: true,
        redirect: true,
      },
      {
        preset: "reverb",
        reverbUpstream: "127.0.0.1:8080",
        reverbCoHostLaravel: false,
      }
    );
    expect(apacheReverb).toContain("ProxyTimeout 3600");
    expect(apacheReverb).toContain("ws://127.0.0.1:8080/$1 [P,L]");
    expect(apacheReverb).toContain('ProxyPass "/" "http://127.0.0.1:8080/" timeout=3600');
    expect(apacheReverb).not.toContain("DocumentRoot");

    const apacheAudit = analyzeServerConfig(apacheReverb, "Apache");
    expect(apacheAudit.score).toBe(apacheAudit.total);
  });

  it("validates TCP server port numbers", () => {
    expect(validServerPort("80")).toBe(true);
    expect(validServerPort("443")).toBe(true);
    expect(validServerPort("0")).toBe(false);
    expect(validServerPort("70000")).toBe(false);
  });
});
