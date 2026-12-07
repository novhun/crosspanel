import { useState, type ComponentType } from "react";
import { Package } from "lucide-react";
import { cn } from "@/lib/utils";

// Map common names and aliases to exact skillicons.dev identifiers
const SKILL_ICON_MAP: Record<string, string> = {
  wordpress: "wordpress",
  fastapi: "fastapi",
  "node.js": "nodejs",
  nodejs: "nodejs",
  node: "nodejs",
  react: "react",
  laravel: "laravel",
  django: "django",
  express: "express",
  postgresql: "postgres",
  postgres: "postgres",
  redis: "redis",
  mongodb: "mongodb",
  docker: "docker",
  nginx: "nginx",
  mariadb: "mysql",
  mysql: "mysql",
  php: "php",
  nextjs: "nextjs",
  "next.js": "nextjs",
  nuxt: "nuxtjs",
  nuxtjs: "nuxtjs",
  "nuxt.js": "nuxtjs",
  vue: "vue",
  "vue.js": "vue",
  vuejs: "vue",
  golang: "go",
  go: "go",
  "c# (.net)": "dotnet",
  "c#": "cs",
  csharp: "cs",
  ".net": "dotnet",
  ".net core": "dotnet",
  dotnet: "dotnet",
  "asp.net": "dotnet",
  "asp.net core": "dotnet",
  java: "java",
  kotlin: "kotlin",
  ruby: "ruby",
  rust: "rust",
  flutter: "flutter",
  "flutter sdk": "flutter",
  "flutter web": "flutter",
  "flutter-web": "flutter",
  dart: "dart",
  "dart sdk": "dart",
  elixir: "elixir",
  swift: "swift",
  cpp: "cpp",
  "c++": "cpp",
  "c++ (cmake)": "cpp",
  cmake: "cmake",
  qt: "qt",
  python: "python",
  javascript: "js",
  js: "js",
  typescript: "ts",
  ts: "ts",
  html: "html",
  css: "css",
  tailwind: "tailwindcss",
  tailwindcss: "tailwindcss",
  graphql: "graphql",
  prisma: "prisma",
  supabase: "supabase",
  firebase: "firebase",
  flask: "flask",
  git: "git",
  github: "github",
  gitlab: "gitlab",
  jenkins: "jenkins",
  ansible: "ansible",
  terraform: "terraform",
  opentofu: "terraform",
  tofu: "terraform",
  cloudflare: "cloudflare",
  cloudflared: "cloudflare",
  vercel: "vercel",
  netlify: "netlify",
  discord: "discord",
  aws: "aws",
  azure: "azure",
  gcp: "gcp",
  kubernetes: "kubernetes",
  kubectl: "kubernetes",
  k8s: "kubernetes",
  linux: "linux",
  bash: "bash",
  shell: "bash",
  apple: "apple",
  windows: "windows",
  bun: "bun",
  deno: "deno",
  grafana: "grafana",
  prometheus: "prometheus",
  nestjs: "nestjs",
  svelte: "svelte",
  sveltekit: "svelte",
  spring: "spring",
  springboot: "spring",
  "spring boot": "spring",
  astro: "astro",
  vite: "vite",
  rails: "rails",
  "ruby on rails": "rails",
  ktor: "ktor",
  remix: "remix",
  solid: "solidjs",
  solidjs: "solidjs",
  solidstart: "solidjs",
  symfony: "symfony",
  htmx: "htmx",
  angular: "angular",
  angularjs: "angular",
  "angular.js": "angular",
  "angular js": "angular",
  "angular ssr": "angular",
  gatsby: "gatsby",
  maven: "maven",
  gradle: "gradle",
  sqlite: "sqlite",
};

const LOCAL_ICON_MAP: Record<string, string> = {
  crosspanel: "/icon.png",
};

const CLOUD_BRAND_MAP: Record<string, { slug: string; color: string; domain: string }> = {
  ngrok: { slug: "ngrok", color: "1F1E37", domain: "ngrok.com" },
  frp: { slug: "FastReverseProxy", color: "06B6D4", domain: "gofrp.org" },
  frps: { slug: "FastReverseProxy", color: "06B6D4", domain: "gofrp.org" },
  frpc: { slug: "FastReverseProxy", color: "06B6D4", domain: "gofrp.org" },
  digitalocean: { slug: "digitalocean", color: "0080FF", domain: "digitalocean.com" },
  hetzner: { slug: "hetzner", color: "D50C2D", domain: "hetzner.com" },
  vultr: { slug: "vultr", color: "007BFC", domain: "vultr.com" },
  linode: { slug: "akamai", color: "0096D6", domain: "linode.com" },
  upcloud: { slug: "upcloud", color: "7B00FF", domain: "upcloud.com" },
  render: { slug: "render", color: "46E3B7", domain: "render.com" },
  coolify: { slug: "coolify", color: "8B5CF6", domain: "coolify.io" },
  portainer: { slug: "portainer", color: "13BEF9", domain: "portainer.io" },
  dokploy: { slug: "dokploy", color: "38BDF8", domain: "dokploy.com" },
  railway: { slug: "railway", color: "A855F7", domain: "railway.app" },
  slack: { slug: "slack", color: "E01E5A", domain: "slack.com" },
  apache: { slug: "apache", color: "D22128", domain: "httpd.apache.org" },
  caddy: { slug: "caddy", color: "1F88C0", domain: "caddyserver.com" },
  traefik: { slug: "traefikproxy", color: "24A1C1", domain: "traefik.io" },
  mariadb: { slug: "mariadb", color: "003545", domain: "mariadb.org" },
  memcached: { slug: "memcached", color: "00A98F", domain: "memcached.org" },
  phpmyadmin: { slug: "phpmyadmin", color: "6C78AF", domain: "phpmyadmin.net" },
  rabbitmq: { slug: "rabbitmq", color: "FF6600", domain: "rabbitmq.com" },
  pm2: { slug: "pm2", color: "2B037A", domain: "pm2.keymetrics.io" },
  ffmpeg: { slug: "ffmpeg", color: "007808", domain: "ffmpeg.org" },
  n8n: { slug: "n8n", color: "EA4B71", domain: "n8n.io" },
  minio: { slug: "minio", color: "C72E49", domain: "min.io" },
  "uptime-kuma": { slug: "uptimekuma", color: "5CDD8B", domain: "uptime.kuma.pet" },
  gitea: { slug: "gitea", color: "609926", domain: "about.gitea.com" },
  ghost: { slug: "ghost", color: "15171A", domain: "ghost.org" },
  supervisor: { slug: "supervisord", color: "38BDF8", domain: "supervisord.org" },
  helm: { slug: "helm", color: "277A9F", domain: "helm.sh" },
  ftp_storage: { slug: "filezilla", color: "BF0000", domain: "filezilla-project.org" },
  s3_r2: { slug: "amazons3", color: "569A31", domain: "aws.amazon.com" },
  google_drive: { slug: "googledrive", color: "4285F4", domain: "drive.google.com" },
  onedrive: { slug: "microsoftonedrive", color: "0078D4", domain: "onedrive.live.com" },
  nextcloud: { slug: "nextcloud", color: "0082C9", domain: "nextcloud.com" },
  quarkus: { slug: "quarkus", color: "4695EB", domain: "quarkus.io" },
  micronaut: { slug: "micronaut", color: "38BDF8", domain: "micronaut.io" },
  blazor: { slug: "blazor", color: "512BD4", domain: "dotnet.microsoft.com" },
  fastify: { slug: "fastify", color: "FFFFFF", domain: "fastify.dev" },
  hono: { slug: "hono", color: "E36002", domain: "hono.dev" },
  vertx: { slug: "eclipsevertdotx", color: "782B90", domain: "vertx.io" },
  adonisjs: { slug: "adonisjs", color: "5A45FF", domain: "adonisjs.com" },
  adonis: { slug: "adonisjs", color: "5A45FF", domain: "adonisjs.com" },
  koa: { slug: "koa", color: "33333D", domain: "koajs.com" },
  sails: { slug: "sailsdotjs", color: "14ACC2", domain: "sailsjs.com" },
  streamlit: { slug: "streamlit", color: "FF4B4B", domain: "streamlit.io" },
  gradio: { slug: "gradio", color: "F97316", domain: "gradio.app" },
  dash: { slug: "plotly", color: "3F4F75", domain: "dash.plotly.com" },
  reflex: { slug: "reflex", color: "6E56CF", domain: "reflex.dev" },
  sanic: { slug: "sanic", color: "FF0D68", domain: "sanic.dev" },
  phoenix: { slug: "phoenixframework", color: "FD4F00", domain: "phoenixframework.org" },
  vapor: { slug: "swift", color: "F05138", domain: "vapor.codes" },
  codeigniter: { slug: "codeigniter", color: "EF4223", domain: "codeigniter.com" },
  cakephp: { slug: "cakephp", color: "D33C43", domain: "cakephp.org" },
  yii: { slug: "yii", color: "D8582B", domain: "yiiframework.com" },
  gin: { slug: "gin", color: "008ECF", domain: "gin-gonic.com" },
  actix: { slug: "actix", color: "DEA584", domain: "actix.rs" },
  rocket: { slug: "rocket", color: "D33847", domain: "rocket.rs" },
  leptos: { slug: "leptos", color: "EF3939", domain: "leptos.dev" },
  yew: { slug: "yew", color: "009A5B", domain: "yew.rs" },
  vaadin: { slug: "vaadin", color: "00B4F0", domain: "vaadin.com" },
  grails: { slug: "grails", color: "FEB672", domain: "grails.org" },
  play: { slug: "playframework", color: "92D13D", domain: "playframework.com" },
  jhipster: { slug: "jhipster", color: "3E8ACC", domain: "jhipster.tech" },
};

interface SkillIconProps {
  name: string;
  size?: number | string;
  className?: string;
  fallbackIcon?: ComponentType<{ className?: string }>;
  alt?: string;
}

export function SkillIcon({
  name,
  size = 44,
  className,
  fallbackIcon: FallbackIcon = Package,
  alt,
}: SkillIconProps) {
  const [prevName, setPrevName] = useState(name);
  const [stage, setStage] = useState<0 | 1 | 2>(0);

  if (prevName !== name) {
    setPrevName(name);
    setStage(0);
  }

  const normalized = name.toLowerCase().trim();
  const localSrc = LOCAL_ICON_MAP[normalized];
  const brandMeta = CLOUD_BRAND_MAP[normalized];

  let iconUrl = "";
  let needsInnerPad = false;

  if (localSrc) {
    iconUrl = localSrc;
  } else if (brandMeta) {
    if (stage === 0) {
      iconUrl = `https://cdn.simpleicons.org/${brandMeta.slug}/${brandMeta.color}`;
      needsInnerPad = true;
    } else if (stage === 1) {
      iconUrl = `https://www.google.com/s2/favicons?domain=${brandMeta.domain}&sz=128`;
      needsInnerPad = true;
    }
  } else if (normalized !== "custom") {
    const iconKey = SKILL_ICON_MAP[normalized] || normalized.replace(/[^a-z0-9]/g, "");
    if (stage === 0) {
      iconUrl = `https://skillicons.dev/icons?i=${iconKey}`;
    }
  }

  if (!iconUrl || stage >= 2 || (normalized === "custom" && !localSrc)) {
    return <FallbackIcon className={cn("size-6", className)} />;
  }

  return (
    <img
      src={iconUrl}
      alt={alt || `${name} icon`}
      width={size}
      height={size}
      loading="lazy"
      onError={() => {
        if (brandMeta && stage === 0) {
          setStage(1);
        } else {
          setStage(2);
        }
      }}
      className={cn(
        "shrink-0 select-none rounded-xl object-contain transition-transform duration-200 hover:scale-105 drop-shadow-sm",
        needsInnerPad && "p-1",
        className
      )}
      style={{ width: size, height: size }}
    />
  );
}
