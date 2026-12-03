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
  vue: "vue",
  "vue.js": "vue",
  vuejs: "vue",
  golang: "go",
  go: "go",
  rust: "rust",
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
  cloudflare: "cloudflare",
  vercel: "vercel",
  netlify: "netlify",
  discord: "discord",
  aws: "aws",
  azure: "azure",
  gcp: "gcp",
  kubernetes: "kubernetes",
  linux: "linux",
  bash: "bash",
  apple: "apple",
  windows: "windows",
};

const LOCAL_ICON_MAP: Record<string, string> = {
  crosspanel: "/icon.png",
};

const CLOUD_BRAND_MAP: Record<string, { slug: string; color: string; domain: string }> = {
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
