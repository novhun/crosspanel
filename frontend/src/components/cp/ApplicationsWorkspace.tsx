import { useState, useEffect, type FormEvent } from "react";
import {
  Box,
  Boxes,
  CheckCircle2,
  Cpu,
  ExternalLink,
  FileCode2,
  FileText,
  Globe,
  Info,
  Layers,
  Link2,
  Loader2,
  Lock,
  Package,
  Play,
  Plus,
  RefreshCw,
  RotateCw,
  Search,
  Server,
  Settings2,
  ShieldCheck,
  Square,
  SquareTerminal,
  Star,
  Trash2,
  AlertTriangle,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { AppVersionActions } from "./AppVersionActions";
import { LiveBuildLogDialog } from "./LiveBuildLogDialog";
import { XTermTerminal } from "./XTermTerminal";
import { confirmAction, isConfirmDialogMounted } from "./ConfirmActionDialog";
import { PageHeader, Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { StorageDrivePicker } from "./StorageDrivePicker";
import { deployApi } from "@/api/deploy.api";
import { websiteApi } from "@/api/website.api";
import type { CatalogAppStatus, InstalledProgramVersion, PortCheckResult } from "@/types/deploy.types";

type AppType = "program" | "web_app";

type App = {
  name: string;
  skill: string;
  category: string;
  description: string;
  versions: string[];
  runtime: string;
  port: string;
  featured: boolean;
  appType: AppType;
  multiVersion?: boolean;
  multiInstance?: boolean;
  dockerOnly?: boolean;
};

const apps: App[] = [
  {
    name: "WordPress",
    skill: "wordpress",
    category: "CMS",
    description: "The world's leading CMS for publishing websites, blogs, and WooCommerce stores.",
    versions: ["6.6", "6.5", "6.4"],
    runtime: "PHP · MariaDB",
    port: "8080",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "FastAPI",
    skill: "fastapi",
    category: "Python",
    description: "High-performance, async Python web framework with auto OpenAPI docs.",
    versions: ["0.115", "0.114", "0.113"],
    runtime: "Python 3.11 · Uvicorn",
    port: "8000",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Node.js",
    skill: "nodejs",
    category: "Runtime",
    description: "Asynchronous event-driven JavaScript runtime designed to build scalable network applications.",
    versions: ["22 LTS", "20 LTS", "18 LTS"],
    runtime: "JavaScript · npm",
    port: "3000",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "React",
    skill: "react",
    category: "Frontend",
    description: "The library for web and native user interfaces with component-driven architecture.",
    versions: ["19", "18.3", "18.2"],
    runtime: "Node.js · Vite",
    port: "5173",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Next.js",
    skill: "nextjs",
    category: "Frontend",
    description: "Full-stack React framework by Vercel for fast, SEO-ready web applications.",
    versions: ["15", "14.2", "13.5"],
    runtime: "Node.js · Next",
    port: "3001",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Vue.js",
    skill: "vue",
    category: "Frontend",
    description: "The progressive JavaScript framework for building modern web user interfaces.",
    versions: ["3.5", "3.4", "2.7"],
    runtime: "Node.js · Vite",
    port: "5174",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Laravel",
    skill: "laravel",
    category: "PHP",
    description: "Elegant PHP web framework featuring expressive syntax, Eloquent ORM, and Blade templates.",
    versions: ["11", "10", "9"],
    runtime: "PHP 8.3 · Composer",
    port: "8001",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Django",
    skill: "django",
    category: "Python",
    description: "Batteries-included Python web framework with built-in admin, ORM, and authentication.",
    versions: ["5.1", "5.0", "4.2 LTS"],
    runtime: "Python 3.11 · Gunicorn",
    port: "8002",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Express.js",
    skill: "express",
    category: "Node",
    description: "Fast, unopinionated, minimalist web framework for Node.js REST APIs and microservices.",
    versions: ["5.0", "4.21", "4.20"],
    runtime: "Node.js · npm",
    port: "4000",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "PostgreSQL",
    skill: "postgres",
    category: "Database",
    description: "Powerful, open source object-relational database system with strong reliability.",
    versions: ["17", "16", "15"],
    runtime: "Database engine",
    port: "5432",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "MySQL",
    skill: "mysql",
    category: "Database",
    description: "Most popular open-source relational database management system for web applications.",
    versions: ["8.4 LTS", "8.0", "5.7"],
    runtime: "SQL Server",
    port: "3306",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Redis",
    skill: "redis",
    category: "Cache",
    description: "Ultra-fast in-memory data store used as a database, cache, streaming engine, and message broker.",
    versions: ["7.4", "7.2", "6.2"],
    runtime: "In-memory store",
    port: "6379",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "MongoDB",
    skill: "mongodb",
    category: "Database",
    description: "Document-oriented NoSQL database designed for ease of development and scaling.",
    versions: ["8.0", "7.0", "6.0"],
    runtime: "NoSQL engine",
    port: "27017",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Docker",
    skill: "docker",
    category: "Containers",
    description: "Container runtime platform to build, share, and run applications anywhere seamlessly.",
    versions: ["27.3", "26.1", "24.0"],
    runtime: "Docker Engine",
    port: "2375",
    featured: true,
    appType: "program",
    multiVersion: false,
  },
  {
    name: "Nginx",
    skill: "nginx",
    category: "Web",
    description: "High-performance HTTP server, reverse proxy, and load balancer for modern web traffic.",
    versions: ["1.26", "1.24", "1.22"],
    runtime: "Web server",
    port: "80",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "PHP-FPM",
    skill: "php",
    category: "Runtime",
    description: "FastCGI Process Manager for PHP, optimized for heavily loaded web applications.",
    versions: ["8.4", "8.3", "8.2", "8.1"],
    runtime: "FastCGI daemon",
    port: "9000",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Tailwind CSS",
    skill: "tailwind",
    category: "Frontend",
    description: "Utility-first CSS framework packed with classes that can be composed to build any design.",
    versions: ["4.0", "3.4", "3.3"],
    runtime: "CSS / Vite",
    port: "5175",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Supabase",
    skill: "supabase",
    category: "Backend",
    description: "Open source Firebase alternative providing Postgres, Authentication, Edge Functions, and Realtime.",
    versions: ["2.45", "2.38"],
    runtime: "PostgreSQL · Docker",
    port: "54321",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Flask",
    skill: "flask",
    category: "Python",
    description: "Lightweight WSGI web application framework designed to make getting started quick and easy.",
    versions: ["3.0", "2.3", "2.2"],
    runtime: "Python 3.11 · Gunicorn",
    port: "5000",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Golang",
    skill: "go",
    category: "Runtime",
    description: "Open source programming language that makes it easy to build simple, fast, and reliable software.",
    versions: ["1.23", "1.22", "1.21"],
    runtime: "Go Binary",
    port: "8082",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Rust",
    skill: "rust",
    category: "Runtime",
    description: "A language empowering everyone to build reliable and efficient software with memory safety.",
    versions: ["1.82", "1.80", "1.78"],
    runtime: "Cargo · Native",
    port: "8083",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: ".NET SDK (C#)",
    skill: "dotnet",
    category: "Runtime",
    description: "Microsoft C# & .NET Core SDK for ASP.NET Core web APIs, Blazor apps, and Kestrel hosting.",
    versions: ["9.0", "8.0 LTS", "6.0"],
    runtime: "C# · dotnet CLI",
    port: "5000",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Flutter SDK",
    skill: "flutter",
    category: "Runtime",
    description: "Google's cross-platform Flutter & Dart SDK for compiling and hosting Flutter Web applications.",
    versions: ["stable", "beta", "3.29", "3.27"],
    runtime: "Dart · Flutter CLI",
    port: "8080",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Python",
    skill: "python",
    category: "Runtime",
    description: "Python 3 interpreter, pip, and venv toolchain for APIs, automation, and AI workloads.",
    versions: ["3.13", "3.12", "3.11", "3.10"],
    runtime: "Python · pip",
    port: "8000",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Java (OpenJDK)",
    skill: "java",
    category: "Runtime",
    description: "Open-source Eclipse Temurin / OpenJDK Java Development Kit for JVM & enterprise services.",
    versions: ["21 LTS", "17 LTS", "23"],
    runtime: "JVM · OpenJDK",
    port: "8080",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Kotlin",
    skill: "kotlin",
    category: "Runtime",
    description: "Modern concise JVM & multiplatform language powering Ktor, Spring Boot, Micronaut, and Http4k.",
    versions: ["2.1", "2.0", "1.9"],
    runtime: "Kotlin · JVM",
    port: "8080",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Dart SDK",
    skill: "dart",
    category: "Runtime",
    description: "Client- and server-optimized Dart SDK powering Dart Frog, Shelf, Serverpod, and Jaspr.",
    versions: ["3.7", "3.6", "3.5"],
    runtime: "Dart · AOT/JIT",
    port: "8080",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Elixir",
    skill: "elixir",
    category: "Runtime",
    description: "Dynamic, fault-tolerant BEAM language powering Phoenix, LiveView, Plug, and Absinthe APIs.",
    versions: ["1.18", "1.17", "1.16"],
    runtime: "BEAM · Mix",
    port: "4000",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Swift",
    skill: "swift",
    category: "Runtime",
    description: "Fast, safe compiled language for server-side Vapor, Hummingbird, Kitura, and Ignite apps.",
    versions: ["6.0", "5.10"],
    runtime: "SwiftPM · Native",
    port: "8080",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "C++ (CMake)",
    skill: "cpp",
    category: "Runtime",
    description: "High-performance C++ compiler & CMake build toolchain for Drogon, Crow, Oat++, Pistache, and Wt.",
    versions: ["3.31", "3.30"],
    runtime: "CMake · C++20",
    port: "8080",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Ruby",
    skill: "ruby",
    category: "Runtime",
    description: "Dynamic, expressive language powering Rails, Sinatra, Jekyll, and DevOps scripts.",
    versions: ["3.3", "3.2", "3.1"],
    runtime: "Ruby · Bundler",
    port: "3000",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Bun",
    skill: "bun",
    category: "Runtime",
    description: "Incredibly fast all-in-one JavaScript & TypeScript runtime, bundler, and package manager.",
    versions: ["1.2", "1.1"],
    runtime: "Bun · Zig/JSC",
    port: "3000",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Deno",
    skill: "deno",
    category: "Runtime",
    description: "Modern secure TypeScript & JavaScript runtime with built-in toolchain and Web APIs.",
    versions: ["2.1", "2.0", "1.46"],
    runtime: "Deno · TypeScript",
    port: "8000",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "NestJS",
    skill: "nestjs",
    category: "Node",
    description: "Progressive Node.js framework for building efficient, reliable, scalable server-side APIs.",
    versions: ["11", "10.4", "10.0"],
    runtime: "Node.js · TypeScript",
    port: "3000",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "SvelteKit",
    skill: "svelte",
    category: "Frontend",
    description: "Full-stack Svelte application framework with rapid Vite builds and SSR adapters.",
    versions: ["2.9", "2.5"],
    runtime: "Node.js · Vite",
    port: "5173",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Spring Boot",
    skill: "spring",
    category: "Backend",
    description: "Stand-alone, production-grade Java Spring web services and REST APIs.",
    versions: ["4.0", "3.4", "3.3"],
    runtime: "Java 21 · Native / Docker",
    port: "8080",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Apache HTTP",
    skill: "apache",
    category: "Web",
    description: "Trusted modular HTTP web server supporting PHP, SSL virtual hosts, and .htaccess.",
    versions: ["2.4.62", "2.4.58"],
    runtime: "Web server",
    port: "80",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Caddy",
    skill: "caddy",
    category: "Web",
    description: "Modern web server and reverse proxy with automatic Let's Encrypt HTTPS certificates.",
    versions: ["2.9", "2.8", "2.7"],
    runtime: "Auto-HTTPS proxy",
    port: "80",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Traefik",
    skill: "traefik",
    category: "Web",
    description: "Cloud-native edge router that discovers services and manages dynamic TLS routing.",
    versions: ["3.2", "3.1", "2.11"],
    runtime: "Edge Router",
    port: "8080",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "MariaDB",
    skill: "mariadb",
    category: "Database",
    description: "High-speed, drop-in open-source relational SQL server compatible with MySQL workloads.",
    versions: ["11.4", "10.11 LTS", "10.6"],
    runtime: "SQL Server",
    port: "3306",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "SQLite",
    skill: "sqlite",
    category: "Database",
    description: "Self-contained serverless transactional SQL engine ideal for edge and local apps.",
    versions: ["3.47", "3.46", "3.45"],
    runtime: "Embedded SQL",
    port: "0",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Memcached",
    skill: "memcached",
    category: "Cache",
    description: "Distributed in-memory key-value object store for speeding up dynamic database-driven sites.",
    versions: ["1.6.32", "1.6.28"],
    runtime: "Memory Cache",
    port: "11211",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "RabbitMQ",
    skill: "rabbitmq",
    category: "Queue",
    description: "Reliable AMQP message broker with built-in management console for async job queues.",
    versions: ["4.0", "3.13"],
    runtime: "AMQP Broker",
    port: "15672",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "phpMyAdmin",
    skill: "phpmyadmin",
    category: "Database",
    description: "Web-based administration tool for managing MySQL and MariaDB tables, queries, and exports.",
    versions: ["5.2.3", "5.2"],
    runtime: "PHP · MariaDB",
    port: "8888",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Git",
    skill: "git",
    category: "DevOps",
    description: "Distributed version control system required for repository cloning, branches, and webhooks.",
    versions: ["2.47", "2.46", "2.45"],
    runtime: "CLI · Cross-OS",
    port: "0",
    featured: false,
    appType: "program",
    multiVersion: false,
  },
  {
    name: "Cloudflared",
    skill: "cloudflared",
    category: "DevOps",
    description: "Cloudflare Tunnel daemon exposing local services securely without opening firewall ports.",
    versions: ["2024.11", "2024.10"],
    runtime: "Zero-Trust Tunnel",
    port: "0",
    featured: true,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "PM2",
    skill: "pm2",
    category: "DevOps",
    description: "Production process manager for Node.js, Bun, and Python scripts with zero-downtime reloads.",
    versions: ["5.4", "5.3"],
    runtime: "Node.js · Daemon",
    port: "9615",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "FFmpeg",
    skill: "ffmpeg",
    category: "Tools",
    description: "Complete cross-platform media processing suite to convert, stream, and transcode video/audio.",
    versions: ["7.1", "7.0", "6.1"],
    runtime: "Media CLI",
    port: "0",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Supervisor",
    skill: "supervisor",
    category: "DevOps",
    description: "Client/server process control system to monitor and auto-restart background worker processes.",
    versions: ["4.2", "4.1"],
    runtime: "Process Daemon",
    port: "9001",
    featured: false,
    appType: "program",
    multiVersion: true,
  },
  {
    name: "Grafana",
    skill: "grafana",
    category: "Monitoring",
    description: "Observability platform for system metrics, Prometheus queries, logs, and alerting.",
    versions: ["11.3", "11.2", "10.4"],
    runtime: "Observability UI",
    port: "3000",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Prometheus",
    skill: "prometheus",
    category: "Monitoring",
    description: "Open-source systems monitoring and alerting time-series database for scraping exporters.",
    versions: ["3.0", "2.55", "2.53"],
    runtime: "TSDB Scraper",
    port: "9090",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "MinIO",
    skill: "minio",
    category: "Storage",
    description: "High-performance S3-compatible private object storage server with web admin console.",
    versions: ["2024.11", "2024.10"],
    runtime: "S3 Object Store",
    port: "9000",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Gitea",
    skill: "gitea",
    category: "DevOps",
    description: "Fast, painless self-hosted Git service with pull requests, actions CI, and package registry.",
    versions: ["1.22", "1.21"],
    runtime: "Go · Self-Hosted",
    port: "3000",
    featured: false,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "n8n",
    skill: "n8n",
    category: "Automation",
    description: "Fair-code workflow automation tool connecting webhooks, APIs, databases, and AI agents.",
    versions: ["1.69", "1.66"],
    runtime: "Node.js · Workflows",
    port: "5678",
    featured: true,
    appType: "web_app",
    multiInstance: true,
  },
  {
    name: "Portainer",
    skill: "portainer",
    category: "Containers",
    description: "Visual Docker management dashboard to inspect stacks, containers, volumes, and networks.",
    versions: ["2.24 LTS", "2.21"],
    runtime: "Docker UI",
    port: "9443",
    featured: true,
    appType: "web_app",
    multiInstance: true,
    dockerOnly: true,
  },
  {
    name: "Uptime Kuma",
    skill: "uptime-kuma",
    category: "Monitoring",
    description: "Self-hosted status page & uptime monitor for HTTP(S), TCP, ping, and Discord/Slack alerts.",
    versions: ["1.23", "1.22"],
    runtime: "Node.js · Docker",
    port: "3001",
    featured: true,
    appType: "web_app",
    multiInstance: true,
    dockerOnly: true,
  },
  {
    name: "Ghost CMS",
    skill: "ghost",
    category: "CMS",
    description: "Modern independent publishing & membership newsletter CMS powered by Node.js.",
    versions: ["5.99", "5.95"],
    runtime: "Node.js · Docker",
    port: "2368",
    featured: false,
    appType: "web_app",
    multiInstance: true,
    dockerOnly: true,
  },
];

const webAppTemplates = apps.filter((a) => a.appType === "web_app");
const programApps = apps.filter((a) => a.appType === "program");

function findCatalogAppByTemplate(templateName: string): App | undefined {
  const low = (templateName || "").toLowerCase();
  return apps.find(
    (a) =>
      a.name.toLowerCase() === low ||
      a.skill.toLowerCase() === low ||
      a.name.toLowerCase().replace(/[^a-z0-9]+/g, "") === low.replace(/[^a-z0-9]+/g, "")
  );
}

function parseEnvTextToMap(text: string): Record<string, string> {
  const map: Record<string, string> = {};
  for (const raw of (text || "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const idx = line.indexOf("=");
    const k = line.slice(0, idx).trim();
    let v = line.slice(idx + 1).trim();
    if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) {
      v = v.slice(1, -1);
    }
    if (k) map[k] = v;
  }
  return map;
}

function formatEnvMapToText(raw: string | Record<string, string> | undefined): string {
  if (!raw) return "";
  let obj: Record<string, string> = {};
  if (typeof raw === "string") {
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") obj = parsed as Record<string, string>;
    } catch {
      return raw;
    }
  } else {
    obj = raw;
  }
  return Object.entries(obj)
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
}

type InstalledAppRow = {
  dbId?: number;
  id: string;
  app: string;
  skill: string;
  appType: AppType;
  version: string;
  port: string;
  domain: string;
  engine: string;
  ssl: boolean;
  redirect: boolean;
  websocket: boolean;
  websiteId?: number | null;
  running: boolean;
  mode: "native" | "docker";
  envText: string;
  rootDirectory: string;
  installCommand: string;
  buildCommand: string;
  startCommand: string;
  outputDirectory: string;
};

const initialInstalled: InstalledAppRow[] = [
  {
    id: "wordpress-site",
    app: "WordPress",
    skill: "wordpress",
    appType: "web_app",
    version: "6.6",
    port: "8080",
    domain: "wordpress-site.localhost",
    engine: "Nginx",
    ssl: false,
    redirect: false,
    websocket: true,
    running: true,
    mode: "native",
    envText: "",
    rootDirectory: "./",
    installCommand: "",
    buildCommand: "",
    startCommand: "",
    outputDirectory: "./",
  },
  {
    id: "fastapi-api",
    app: "FastAPI",
    skill: "fastapi",
    appType: "web_app",
    version: "0.115",
    port: "8000",
    domain: "fastapi-api.localhost",
    engine: "Nginx",
    ssl: false,
    redirect: false,
    websocket: true,
    running: true,
    mode: "native",
    envText: "",
    rootDirectory: "./",
    installCommand: "",
    buildCommand: "",
    startCommand: "",
    outputDirectory: "./",
  },
  {
    id: "postgres-main",
    app: "PostgreSQL",
    skill: "postgres",
    appType: "program",
    version: "16",
    port: "5432",
    domain: "",
    engine: "Nginx",
    ssl: false,
    redirect: false,
    websocket: true,
    running: true,
    mode: "docker",
    envText: "",
    rootDirectory: "./",
    installCommand: "",
    buildCommand: "",
    startCommand: "",
    outputDirectory: "./",
  },
];

const tabs = [
  { name: "App Library", icon: Package },
  { name: "Installed", icon: Boxes },
  { name: "Custom Sources", icon: FileCode2 },
] as const;

type Tab = (typeof tabs)[number]["name"];

const isTestMode = import.meta.env.MODE === "test";

export function ApplicationsWorkspace() {
  const [tab, setTab] = useState<Tab>("App Library");
  const [appTypeFilter, setAppTypeFilter] = useState<"all" | AppType>("all");
  const [category, setCategory] = useState("All categories");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("Featured");
  const [details, setDetails] = useState<App | null>(null);
  const [installed, setInstalled] = useState<InstalledAppRow[]>(isTestMode ? initialInstalled : []);
  const [installedFilter, setInstalledFilter] = useState<"all" | AppType>("all");
  const [installedSearch, setInstalledSearch] = useState("");
  const [catalogMap, setCatalogMap] = useState<Record<string, CatalogAppStatus>>({});
  const [remove, setRemove] = useState<InstalledAppRow | null>(null);
  const [logsModal, setLogsModal] = useState<{ name: string; content: string } | null>(null);
  const [pkgTerminal, setPkgTerminal] = useState<{ title: string; command: string } | null>(null);
  const [source, setSource] = useState("Docker Hub");
  const [sourceValue, setSourceValue] = useState("");
  const [sourceName, setSourceName] = useState("");
  const [sourceBranch, setSourceBranch] = useState("");
  const [sourcePort, setSourcePort] = useState("8080");
  const [sourceMode, setSourceMode] = useState<"native" | "docker">("native");
  const [sourceZipFile, setSourceZipFile] = useState<File | null>(null);
  const [sourceDeploying, setSourceDeploying] = useState(false);
  const [composeLaunching, setComposeLaunching] = useState(false);
  const [liveBuildTask, setLiveBuildTask] = useState<{ taskId: string; projectName: string } | null>(null);
  const [isLive, setIsLive] = useState(false);
  const [composeName, setComposeName] = useState("custom-stack");
  const [compose, setCompose] = useState(
    'services:\n  web:\n    image: nginx:alpine\n    ports:\n      - "8080:80"'
  );

  // Program Multi-Version Manager Modal state
  const [versionsModal, setVersionsModal] = useState<App | null>(null);
  const [verMode, setVerMode] = useState<"native" | "docker">("native");
  const [verSelected, setVerSelected] = useState("");
  const [verCustom, setVerCustom] = useState("");
  const [verPort, setVerPort] = useState("");
  const [verBusy, setVerBusy] = useState<string | null>(null);
  const [softwareStoragePath, setSoftwareStoragePath] = useState("");
  const [createStoragePath, setCreateStoragePath] = useState("");

  // Create / Deploy New Web App Instance Modal state
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [createTemplate, setCreateTemplate] = useState<App>(webAppTemplates[0]!);
  const [createName, setCreateName] = useState("");
  const [createMode, setCreateMode] = useState<"native" | "docker">("native");
  const [createVersion, setCreateVersion] = useState("");
  const [createCustomVersion, setCreateCustomVersion] = useState("");
  const [createPort, setCreatePort] = useState("8080");
  const [createDomain, setCreateDomain] = useState("");
  const [createDomainTouched, setCreateDomainTouched] = useState(false);
  const [createEngine, setCreateEngine] = useState("Nginx");
  const [createSsl, setCreateSsl] = useState(false);
  const [createRedirect, setCreateRedirect] = useState(false);
  const [createWebsite, setCreateWebsite] = useState(true);
  const [createEnvText, setCreateEnvText] = useState("");
  const [createBusy, setCreateBusy] = useState(false);
  const [createPortCheck, setCreatePortCheck] = useState<PortCheckResult | null>(null);

  // Full Web App & Website Manager Modal state
  const [manageApp, setManageApp] = useState<InstalledAppRow | null>(null);
  const [manageTab, setManageTab] = useState<"website" | "env" | "runtime">("website");
  const [mgrName, setMgrName] = useState("");
  const [mgrDomain, setMgrDomain] = useState("");
  const [mgrPort, setMgrPort] = useState("");
  const [mgrEngine, setMgrEngine] = useState("Nginx");
  const [mgrSsl, setMgrSsl] = useState(false);
  const [mgrRedirect, setMgrRedirect] = useState(false);
  const [mgrWebsocket, setMgrWebsocket] = useState(true);
  const [mgrRestartAfter, setMgrRestartAfter] = useState(true);
  const [mgrEnvText, setMgrEnvText] = useState("");
  const [mgrVersion, setMgrVersion] = useState("");
  const [mgrRootDir, setMgrRootDir] = useState("./");
  const [mgrInstallCmd, setMgrInstallCmd] = useState("");
  const [mgrBuildCmd, setMgrBuildCmd] = useState("");
  const [mgrStartCmd, setMgrStartCmd] = useState("");
  const [mgrOutputDir, setMgrOutputDir] = useState("./");
  const [mgrBusy, setMgrBusy] = useState(false);
  const [mgrPortCheck, setMgrPortCheck] = useState<PortCheckResult | null>(null);
  const [mgrDnsHint, setMgrDnsHint] = useState<string | null>(null);

  const loadLiveApps = async () => {
    try {
      const [catalogRes, appsRes] = await Promise.allSettled([
        deployApi.getCatalog(),
        deployApi.getApps(),
      ]);

      if (catalogRes.status === "fulfilled" && Array.isArray(catalogRes.value)) {
        setIsLive(true);
        const cmap: Record<string, CatalogAppStatus> = {};
        for (const entry of catalogRes.value) {
          cmap[entry.name] = entry;
        }
        setCatalogMap(cmap);
      }

      if (appsRes.status === "fulfilled" && Array.isArray(appsRes.value)) {
        setIsLive(true);
        setInstalled(
          appsRes.value.map((a) => {
            const matched = findCatalogAppByTemplate(a.template_name || a.name);
            const resolvedType: AppType = a.app_type || matched?.appType || "web_app";
            return {
              dbId: a.id,
              id: a.name,
              app: matched?.name || a.template_name || a.name,
              skill: matched?.skill || a.template_name?.toLowerCase() || "docker",
              appType: resolvedType,
              version: a.version || a.runtime_version || "latest",
              port: String(a.port || matched?.port || 80),
              domain: a.website_domain || a.domain || (resolvedType === "web_app" ? `${a.name}.localhost` : ""),
              engine: a.website_engine || "Nginx",
              ssl: Boolean(a.website_ssl ?? a.settings?.https),
              redirect: Boolean(a.website_redirect ?? a.settings?.redirectHttps),
              websocket: a.website_websocket ?? true,
              websiteId: a.website_id ?? null,
              running: a.status === "running",
              mode: a.mode === "native" || a.container_id?.startsWith("native:") ? "native" : "docker",
              envText: formatEnvMapToText(a.env_vars),
              rootDirectory: a.settings?.rootDirectory || "./",
              installCommand: a.settings?.installCommand || "",
              buildCommand: a.settings?.buildCommand || "",
              startCommand: a.settings?.startCommand || "",
              outputDirectory: a.settings?.outputDirectory || "./",
            };
          })
        );
      }
    } catch {
      setIsLive(false);
    }
  };

  useEffect(() => {
    if (import.meta.env.MODE !== "test") {
      loadLiveApps();
    }
  }, []);

  const preview = (action: string) =>
    toast(isTestMode ? `Demo ${action}` : action, {
      description: "CrossPanel Container Engine",
    });

  const suggestUniqueNameAndPort = (app: App) => {
    const baseSlug = app.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const existingIds = new Set(installed.map((i) => i.id.toLowerCase()));
    let candidate = `${baseSlug}-app`;
    if (existingIds.has(candidate) || existingIds.has(`${baseSlug}-native`) || existingIds.has(`${baseSlug}-docker`)) {
      let n = 2;
      while (existingIds.has(`${baseSlug}-${n}`)) n += 1;
      candidate = `${baseSlug}-${n}`;
    }
    const usedPorts = new Set(installed.map((i) => Number(i.port)).filter((p) => p > 0));
    let nextPort = Number(app.port) || 8080;
    while (usedPorts.has(nextPort)) nextPort += 1;
    return { candidate, nextPort };
  };

  const openVersionsManager = (app: App) => {
    const cat = catalogMap[app.name];
    const allowNative = cat ? cat.native_supported !== false : !app.dockerOnly;
    setVersionsModal(app);
    setVerMode(allowNative ? "native" : "docker");
    setVerSelected(app.versions[0] || "custom");
    setVerCustom("");
    setVerPort(app.port || "8080");
  };

  const openCreateWebAppModal = (app: App, version?: string, mode?: "native" | "docker") => {
    const cat = catalogMap[app.name];
    const allowNative = cat ? cat.native_supported !== false : !app.dockerOnly;
    const effectiveMode: "native" | "docker" = !allowNative ? "docker" : mode || "native";
    const { candidate, nextPort } = suggestUniqueNameAndPort(app);
    setCreateTemplate(app);
    setCreateName(candidate);
    setCreateMode(effectiveMode);
    setCreateVersion(version || app.versions[0] || "latest");
    setCreateCustomVersion("");
    setCreatePort(String(nextPort));
    setCreateDomain(`${candidate}.localhost`);
    setCreateDomainTouched(false);
    setCreateEngine("Nginx");
    setCreateSsl(false);
    setCreateRedirect(false);
    setCreateWebsite(true);
    setCreateEnvText("");
    setCreatePortCheck(null);
    setCreateModalOpen(true);
  };

  const openManageWebAppModal = (row: InstalledAppRow) => {
    setManageApp(row);
    setManageTab("website");
    setMgrName(row.id);
    setMgrDomain(row.domain || `${row.id}.localhost`);
    setMgrPort(row.port || "8080");
    setMgrEngine(row.engine || "Nginx");
    setMgrSsl(row.ssl);
    setMgrRedirect(row.redirect);
    setMgrWebsocket(row.websocket);
    setMgrRestartAfter(true);
    setMgrEnvText(row.envText || "");
    setMgrVersion(row.version || "latest");
    setMgrRootDir(row.rootDirectory || "./");
    setMgrInstallCmd(row.installCommand || "");
    setMgrBuildCmd(row.buildCommand || "");
    setMgrStartCmd(row.startCommand || "");
    setMgrOutputDir(row.outputDirectory || "./");
    setMgrPortCheck(null);
    setMgrDnsHint(null);
  };

  const handleCheckPort = async (portStr: string, target: "create" | "manage") => {
    const num = Number(portStr);
    if (!Number.isInteger(num) || num < 1 || num > 65535) {
      toast.error("Enter a valid port between 1 and 65535");
      return;
    }
    if (isTestMode) {
      const mockRes: PortCheckResult = {
        port: num,
        available: true,
        owner: "",
        pid: null,
        suggested_port: num,
        hint: `Port ${num} is available`,
      };
      if (target === "create") setCreatePortCheck(mockRes);
      else setMgrPortCheck(mockRes);
      return;
    }
    try {
      const res = await deployApi.checkPort(num);
      if (target === "create") setCreatePortCheck(res);
      else setMgrPortCheck(res);
    } catch (err: any) {
      toast.error(err?.message || "Failed to check port");
    }
  };

  const handleInstallCatalogApp = async (app: App, version: string, mode: "native" | "docker") => {
    const res = await deployApi.installApp({
      app_name: app.name,
      mode,
      version,
      port: Number(app.port) || 8080,
      create_website: app.appType === "web_app",
      ...(softwareStoragePath.trim() ? { storage_path: softwareStoragePath.trim() } : {}),
    });
    if (res.requires_terminal && res.command) {
      setPkgTerminal({ title: `Install ${app.name} ${version} (${mode === "docker" ? "Docker" : "Native OS"})`, command: res.command });
      return;
    }
    if (res.success) {
      const extra = res.website_created && res.website_domain
        ? ` — Website ready: ${res.website_domain} (port ${res.port || app.port})`
        : "";
      toast.success((res.message || `${app.name} ${version} installed (${mode})`) + extra);
      await loadLiveApps();
    } else {
      toast.error(res.message || `Failed to install ${app.name}`);
    }
  };

  const handleUninstallCatalogApp = async (app: App, mode: "native" | "docker", version?: string, instanceName?: string) => {
    const res = await deployApi.uninstallApp({
      app_name: app.name,
      mode,
      ...(version ? { version } : {}),
      ...(instanceName ? { instance_name: instanceName } : {}),
    });
    if (res.requires_terminal && res.command) {
      setPkgTerminal({ title: `Uninstall ${app.name}${version ? ` ${version}` : ""} (${mode === "docker" ? "Docker" : "Native OS"})`, command: res.command });
      return;
    }
    if (res.success) {
      toast.success(res.message || `${app.name}${version ? ` ${version}` : ""} uninstalled (${mode})`);
      await loadLiveApps();
    } else {
      toast.error(res.message || `Failed to uninstall ${app.name}`);
    }
  };

  const handleCreateWebAppSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleanName = createName.trim().replace(/[^a-zA-Z0-9._-]+/g, "-");
    const chosenVersion = createVersion === "custom" ? createCustomVersion.trim() || "latest" : createVersion;
    const portNum = Number(createPort) || Number(createTemplate.port) || 8080;
    const domainClean = createDomain.trim().toLowerCase() || `${cleanName.toLowerCase()}.localhost`;

    if (!cleanName) {
      toast.error("Instance name is required");
      return;
    }

    if (isTestMode) {
      const newRow: InstalledAppRow = {
        id: cleanName,
        app: createTemplate.name,
        skill: createTemplate.skill,
        appType: "web_app",
        version: chosenVersion,
        port: String(portNum),
        domain: domainClean,
        engine: createEngine,
        ssl: createSsl,
        redirect: createSsl && createRedirect,
        websocket: true,
        running: true,
        mode: createMode,
        envText: createEnvText,
        rootDirectory: "./",
        installCommand: "",
        buildCommand: "",
        startCommand: "",
        outputDirectory: "./",
      };
      setInstalled((prev) => [newRow, ...prev]);
      toast.success(`Demo created web app ${cleanName} (${domainClean}:${portNum})`);
      setCreateModalOpen(false);
      setTab("Installed");
      return;
    }

    setCreateBusy(true);
    try {
      const envVars = parseEnvTextToMap(createEnvText);
      const res = await deployApi.installApp({
        app_name: createTemplate.name,
        mode: createMode,
        version: chosenVersion,
        port: portNum,
        instance_name: cleanName,
        domain: domainClean,
        engine: createEngine,
        ssl: createSsl,
        redirect_https: createSsl && createRedirect,
        create_website: createWebsite,
        create_new: true,
        ...(createStoragePath.trim() ? { storage_path: createStoragePath.trim() } : {}),
        ...(Object.keys(envVars).length > 0 ? { env_vars: envVars } : {}),
      });
      if (res.requires_terminal && res.command) {
        setCreateModalOpen(false);
        setPkgTerminal({ title: `Deploy ${createTemplate.name} (${cleanName})`, command: res.command });
        return;
      }
      if (res.success) {
        const siteNote = res.website_domain ? ` · Website: ${res.website_domain}` : "";
        toast.success(`${res.message || `Created ${cleanName}`}${siteNote}`);
        setCreateModalOpen(false);
        await loadLiveApps();
        setTab("Installed");
      } else {
        toast.error(res.message || `Failed to deploy ${cleanName}`);
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || `Failed to create ${cleanName}`);
    } finally {
      setCreateBusy(false);
    }
  };

  const handleSaveManageWebApp = async (e?: FormEvent) => {
    if (e) e.preventDefault();
    if (!manageApp) return;
    const portNum = Number(mgrPort) || Number(manageApp.port) || 8080;
    const cleanDomain = mgrDomain.trim().toLowerCase();

    if (isTestMode || !manageApp.dbId) {
      setInstalled((rows) =>
        rows.map((r) =>
          r.id === manageApp.id
            ? {
                ...r,
                id: mgrName.trim() || r.id,
                domain: cleanDomain || r.domain,
                port: String(portNum),
                engine: mgrEngine,
                ssl: mgrSsl,
                redirect: mgrSsl && mgrRedirect,
                websocket: mgrWebsocket,
                envText: mgrEnvText,
                version: mgrVersion || r.version,
                rootDirectory: mgrRootDir,
                installCommand: mgrInstallCmd,
                buildCommand: mgrBuildCmd,
                startCommand: mgrStartCmd,
                outputDirectory: mgrOutputDir,
              }
            : r
        )
      );
      toast.success(`Updated website config for ${mgrName.trim() || manageApp.id} (${cleanDomain}:${portNum})`);
      setManageApp(null);
      return;
    }

    setMgrBusy(true);
    try {
      const res = await deployApi.updateSettings(manageApp.dbId, {
        name: mgrName.trim() || manageApp.id,
        domain: cleanDomain,
        port: portNum,
        engine: mgrEngine,
        https: mgrSsl,
        redirectHttps: mgrSsl && mgrRedirect,
        websocket: mgrWebsocket,
        restartNow: mgrRestartAfter,
        version: mgrVersion.trim() || manageApp.version,
        rootDirectory: mgrRootDir.trim() || "./",
        installCommand: mgrInstallCmd.trim(),
        buildCommand: mgrBuildCmd.trim(),
        startCommand: mgrStartCmd.trim(),
        outputDirectory: mgrOutputDir.trim() || "./",
      });
      toast.success(res.message || `Saved website settings for ${mgrName.trim() || manageApp.id}`);
      await loadLiveApps();
      setManageApp(null);
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to update settings");
    } finally {
      setMgrBusy(false);
    }
  };

  const handleSaveManageEnv = async (restart: boolean) => {
    if (!manageApp) return;
    if (isTestMode || !manageApp.dbId) {
      setInstalled((rows) => rows.map((r) => (r.id === manageApp.id ? { ...r, envText: mgrEnvText } : r)));
      toast.success(`Saved environment variables for ${manageApp.id}`);
      return;
    }
    setMgrBusy(true);
    try {
      const res = await deployApi.updateEnv(manageApp.dbId, { rawEnv: mgrEnvText, restart });
      toast.success(res.message || "Environment variables saved");
      await loadLiveApps();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to save environment variables");
    } finally {
      setMgrBusy(false);
    }
  };

  const handleControlInstalled = async (item: InstalledAppRow, action: "start" | "stop" | "restart") => {
    if (import.meta.env.MODE !== "test" || isConfirmDialogMounted()) {
      const confirmed = await confirmAction({
        title:
          action === "stop"
            ? `Stop Application "${item.id}"?`
            : action === "restart"
            ? `Restart Application "${item.id}"?`
            : `Start Application "${item.id}"?`,
        description: `Confirm ${action === "stop" ? "stopping" : action === "restart" ? "restarting" : "starting"} "${item.id}" (${item.app} ${item.version}, port :${item.port}).`,
        target: `${item.id}${item.domain ? ` · ${item.domain}` : ` · :${item.port}`}`,
        category: "Application Control",
        impact:
          action === "stop"
            ? "This application and any website domain routed to it will become unreachable until started again."
            : action === "restart"
            ? "Active connections to this application will briefly disconnect while the runtime restarts."
            : "The application will launch and bind to its configured port.",
        tone: action === "stop" ? "danger" : action === "restart" ? "warning" : "info",
        confirmLabel:
          action === "stop"
            ? "Yes, Stop App"
            : action === "restart"
            ? "Yes, Restart App"
            : "Yes, Start App",
      });
      if (!confirmed) return;
    }
    if (import.meta.env.MODE === "test" || !item.dbId) {
      setInstalled((rows) =>
        rows.map((row) =>
          row.id === item.id ? { ...row, running: action === "stop" ? false : true } : row
        )
      );
      preview(`${action}: ${item.id}`);
      return;
    }
    try {
      const res = await deployApi.controlApp(item.dbId, action);
      if (res.requires_terminal && res.command) {
        setPkgTerminal({ title: `${action.toUpperCase()} ${item.id}`, command: res.command });
        return;
      }
      if (res.success) {
        toast.success(res.message || `${item.id} ${action}ed`);
        await loadLiveApps();
      } else {
        toast.error(res.message || `Failed to ${action} ${item.id}`);
      }
    } catch (e: any) {
      toast.error(e?.message || `Failed to ${action} ${item.id}`);
    }
  };

  const handleDeleteInstalled = async (item: InstalledAppRow) => {
    if (import.meta.env.MODE === "test" || !item.dbId) {
      setInstalled((rows) => rows.filter((row) => row.id !== item.id));
      preview(`removed ${item.id}`);
      setRemove(null);
      return;
    }
    try {
      const res = await deployApi.deleteApp(item.dbId);
      toast.success(res.message || `Removed ${item.id}`);
      setRemove(null);
      await loadLiveApps();
    } catch (e: any) {
      toast.error(e?.message || `Failed to remove ${item.id}`);
    }
  };

  const matches = apps.filter(
    (app) =>
      (appTypeFilter === "all" || app.appType === appTypeFilter) &&
      (category === "All categories" || app.category === category) &&
      `${app.name} ${app.category} ${app.description} ${app.appType}`.toLowerCase().includes(search.toLowerCase().trim())
  );

  const visible = [...matches].sort((a, b) =>
    sort === "Name A–Z" ? a.name.localeCompare(b.name) : Number(b.featured) - Number(a.featured)
  );

  const filteredInstalled = installed.filter(
    (item) =>
      (installedFilter === "all" || item.appType === installedFilter) &&
      `${item.id} ${item.app} ${item.domain} ${item.port}`.toLowerCase().includes(installedSearch.toLowerCase().trim())
  );

  const reset = () => {
    setSearch("");
    setCategory("All categories");
    setAppTypeFilter("all");
  };

  const osType = Object.values(catalogMap)[0]?.os_type;
  const hostOsLabel =
    osType === "darwin"
      ? "macOS (Homebrew)"
      : osType === "windows"
      ? "Windows (Portable / winget / choco)"
      : osType === "linux"
      ? "Linux (apt / dnf / pacman)"
      : "Linux · macOS · Windows";

  const activeModalCat = versionsModal ? catalogMap[versionsModal.name] : undefined;
  const activeModalVersions: InstalledProgramVersion[] = activeModalCat?.installed_versions || [];
  const activeModalAllowNative = versionsModal
    ? activeModalCat
      ? activeModalCat.native_supported !== false
      : !versionsModal.dockerOnly
    : true;
  const activeModalAllowDocker = versionsModal
    ? activeModalCat
      ? activeModalCat.docker_supported
      : versionsModal.name !== "Docker"
    : true;

  return (
    <>
      <PageHeader
        title="Application Library"
        desc="Install multi-version OS programs & runtimes, or deploy multi-instance web apps & web tools with full website, port, domain, and SSL management."
        action={
          <div className="flex flex-wrap items-center gap-3">
            <Pill tone="muted">All OS: Linux · macOS · Windows</Pill>
            <Pill tone={isLive ? "success" : "muted"}>
              {isLive ? `● Connected (${hostOsLabel})` : "● Preset Templates"}
            </Pill>
            <Button size="sm" onClick={() => openCreateWebAppModal(webAppTemplates[0]!)}>
              <Plus className="size-4" />
              Create Web App
            </Button>
            {import.meta.env.MODE !== "test" && (
              <Button variant="outline" size="sm" onClick={() => { loadLiveApps(); toast.success("Application status refreshed"); }}>
                <RefreshCw />Refresh
              </Button>
            )}
          </div>
        }
      />

      <div className="mb-6 grid grid-cols-2 divide-x divide-border border-y border-border py-4 sm:grid-cols-4">
        {[
          { label: "Library apps", value: apps.length, icon: Package, tone: "text-cyan" },
          { label: "Multi-version programs", value: programApps.length, icon: Layers, tone: "text-violet" },
          { label: "Website-managed apps", value: webAppTemplates.length, icon: Globe, tone: "text-success" },
          { label: "Installed apps", value: installed.length, icon: Boxes, tone: "text-warning" },
        ].map(({ label, value, icon: Icon, tone }) => (
          <div key={label} className="flex min-w-0 items-center gap-3 px-2 first:pl-0 sm:px-5">
            <Icon className={cn("hidden size-5 shrink-0 sm:block", tone)} />
            <div>
              <div className="font-display text-2xl font-semibold">
                {value.toString().padStart(2, "0")}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">{label}</div>
            </div>
          </div>
        ))}
      </div>

      <div
        className="mb-6 grid grid-cols-3 gap-1 border-b border-border sm:flex"
        role="tablist"
        aria-label="Applications views"
      >
        {tabs.map(({ name, icon: Icon }) => (
          <Button
            key={name}
            role="tab"
            aria-selected={tab === name}
            variant="ghost"
            className={cn(
              "h-auto min-h-12 flex-col rounded-none border-b-2 border-transparent px-2 py-2 text-xs sm:flex-row sm:px-5 sm:text-sm",
              tab === name && "border-cyan bg-cyan/5 text-cyan"
            )}
            onClick={() => setTab(name)}
          >
            <Icon className="size-4" />
            {name}
            {name === "Installed" && (
              <span className="hidden text-muted-foreground sm:inline">({installed.length})</span>
            )}
          </Button>
        ))}
      </div>

      {tab === "App Library" && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            {(
              [
                { key: "all", label: `All Apps (${apps.length})` },
                { key: "program", label: `Programs · Multi-Version (${programApps.length})` },
                { key: "web_app", label: `Web Apps & Tools · Website Managed (${webAppTemplates.length})` },
              ] as const
            ).map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setAppTypeFilter(opt.key)}
                className={cn(
                  "rounded-full border px-3.5 py-1.5 text-xs font-semibold transition",
                  appTypeFilter === opt.key
                    ? "border-cyan/60 bg-cyan/15 text-cyan"
                    : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <StorageDrivePicker
            purpose="software"
            label="Target Block Storage / External HDD for Software Installs"
            value={softwareStoragePath}
            onChange={setSoftwareStoragePath}
            compact
            className="mb-4"
          />

          <div className="mb-5 flex flex-wrap items-center gap-3">
            <div className="relative min-w-0 flex-[1_1_220px]">
              <Search className="absolute left-3 top-3 size-4 text-muted-foreground" />
              <input
                aria-label="Search applications"
                className={cn(inputCls, "pl-10")}
                placeholder="Search WordPress, FastAPI, Node, PostgreSQL, n8n, Grafana…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              aria-label="Application category"
              className={cn(inputCls, "w-auto flex-[1_1_150px] sm:flex-none")}
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              {["All categories", ...new Set(apps.map((app) => app.category))].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
            <select
              aria-label="Sort applications"
              className={cn(inputCls, "w-auto flex-[1_1_130px] sm:flex-none")}
              value={sort}
              onChange={(e) => setSort(e.target.value)}
            >
              <option>Featured</option>
              <option>Name A–Z</option>
            </select>
          </div>

          <div className="mb-4 flex items-center justify-between">
            <h2 className="font-display text-lg font-semibold">1-Click Catalog</h2>
            <span className="text-xs text-muted-foreground">{visible.length} applications</span>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {visible.map((app) => {
              const cat = catalogMap[app.name];
              const allowNative = cat ? cat.native_supported !== false : !app.dockerOnly;
              const appInstances = installed.filter(
                (i) =>
                  i.app.toLowerCase() === app.name.toLowerCase() ||
                  i.skill.toLowerCase() === app.skill.toLowerCase()
              );
              const instancesCount = Math.max(cat?.instances_count || 0, appInstances.length);
              const isWebApp = app.appType === "web_app";
              const isMultiVer = app.appType === "program" && (cat?.multi_version ?? app.multiVersion !== false);

              return (
                <article
                  key={app.name}
                  className="group flex min-w-0 flex-col rounded-xl border border-border bg-card p-5 transition-all duration-200 hover:border-cyan/50 hover:shadow-lg hover:shadow-cyan/5"
                >
                  <div className="flex items-center gap-3">
                    <div className="grid size-12 shrink-0 place-items-center rounded-xl bg-secondary/50 p-1 border border-border/60 group-hover:border-primary/40 transition-colors">
                      <SkillIcon name={app.skill} size={40} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <h3 className="font-display font-semibold text-base leading-tight group-hover:text-cyan transition-colors">
                          {app.name}
                        </h3>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
                        <span className="text-muted-foreground">{app.category}</span>
                        <span className="text-border">·</span>
                        {isWebApp ? (
                          <span className="inline-flex items-center gap-1 rounded-full border border-success/35 bg-success/10 px-2 py-0.5 font-medium text-success">
                            <Globe className="size-2.5" />
                            Web App · Multi-Instance
                          </span>
                        ) : isMultiVer ? (
                          <button
                            type="button"
                            onClick={() => openVersionsManager(app)}
                            className="inline-flex items-center gap-1 rounded-full border border-cyan/35 bg-cyan/10 px-2 py-0.5 font-medium text-cyan transition hover:bg-cyan/20"
                            title={`Open ${app.name} multi-version manager`}
                          >
                            <Layers className="size-2.5" />
                            Program · Multi-Version
                          </button>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full border border-cyan/35 bg-cyan/10 px-2 py-0.5 font-medium text-cyan">
                            <Layers className="size-2.5" />
                            Program
                          </span>
                        )}
                      </div>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="shrink-0 text-muted-foreground hover:text-foreground"
                      title={`${app.name} details`}
                      aria-label={`${app.name} details`}
                      onClick={() => setDetails(app)}
                    >
                      <Info className="size-4" />
                    </Button>
                  </div>

                  <p className="mt-3.5 min-h-11 text-sm leading-relaxed text-muted-foreground">
                    {app.description}
                  </p>

                  <div className="mb-4 mt-3 flex flex-wrap items-center gap-2 border-b border-border pb-3.5 text-xs">
                    <span className="inline-flex items-center gap-1.5 text-muted-foreground font-mono">
                      <Server className="size-3 text-cyan" />
                      {app.runtime}
                    </span>
                    {Number(app.port) > 0 && (
                      <span className="rounded bg-secondary/70 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                        :{app.port}
                      </span>
                    )}
                    {!allowNative && <Pill tone="primary">Docker Only</Pill>}
                    {isLive && cat?.native_installed && (
                      <Pill tone="success">
                        <Cpu className="size-3 mr-1 inline" />Native
                      </Pill>
                    )}
                    {isLive && cat?.docker_installed && (
                      <Pill tone="primary">
                        <Box className="size-3 mr-1 inline" />Docker
                      </Pill>
                    )}
                    {isWebApp && instancesCount > 0 && (
                      <Pill tone="success">
                        {instancesCount} {instancesCount === 1 ? "site" : "sites"}
                      </Pill>
                    )}
                    {app.featured && !cat?.native_installed && !cat?.docker_installed && instancesCount === 0 && (
                      <span className="ml-auto rounded-full bg-warning/15 px-2 py-0.5 text-[10px] font-semibold text-warning">
                        Featured
                      </span>
                    )}
                  </div>

                  <AppVersionActions
                    name={app.name}
                    versions={app.versions}
                    appType={app.appType}
                    multiVersion={isMultiVer}
                    installedVersions={cat?.installed_versions}
                    instancesCount={instancesCount}
                    allowNative={allowNative}
                    allowDocker={cat ? cat.docker_supported : app.name !== "Docker"}
                    installed={cat?.installed}
                    nativeInstalled={cat?.native_installed}
                    dockerInstalled={cat?.docker_installed}
                    dockerAvailable={cat?.docker_available ?? true}
                    defaultMode={
                      !allowNative
                        ? "docker"
                        : cat?.docker_installed && !cat?.native_installed
                        ? "docker"
                        : "native"
                    }
                    installCommand={cat?.install_command}
                    uninstallCommand={cat?.uninstall_command}
                    onInstall={async (version, mode) => handleInstallCatalogApp(app, version, mode)}
                    onUninstall={async (mode, version) => handleUninstallCatalogApp(app, mode, version)}
                    onOpenCreateInstance={
                      isWebApp
                        ? (version, mode) => openCreateWebAppModal(app, version, mode)
                        : undefined
                    }
                    onManageVersions={
                      !isWebApp && isMultiVer
                        ? () => openVersionsManager(app)
                        : undefined
                    }
                    onManageInstances={
                      isWebApp && instancesCount > 0
                        ? () => {
                            if (appInstances.length === 1 && appInstances[0]) {
                              openManageWebAppModal(appInstances[0]);
                            } else {
                              setInstalledFilter("web_app");
                              setInstalledSearch(app.name);
                              setTab("Installed");
                            }
                          }
                        : undefined
                    }
                  />
                </article>
              );
            })}
          </div>

          {visible.length === 0 && (
            <div className="py-16 text-center">
              <Search className="mx-auto mb-4 size-8 text-muted-foreground" />
              <h3 className="font-semibold">No applications found</h3>
              <Button className="mt-4" variant="outline" onClick={reset}>
                Clear filters
              </Button>
            </div>
          )}
        </>
      )}

      {tab === "Installed" && (
        <section>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-display text-lg font-semibold">Deployed Applications & Websites</h2>
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    { key: "all", label: `All (${installed.length})` },
                    { key: "web_app", label: `Web Apps (${installed.filter((i) => i.appType === "web_app").length})` },
                    { key: "program", label: `Programs (${installed.filter((i) => i.appType === "program").length})` },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.key}
                    type="button"
                    onClick={() => setInstalledFilter(f.key)}
                    className={cn(
                      "rounded-full border px-3 py-0.5 text-xs font-medium transition",
                      installedFilter === f.key
                        ? "border-cyan/60 bg-cyan/15 text-cyan"
                        : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-48">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 size-3.5 text-muted-foreground" />
                <input
                  aria-label="Filter installed apps"
                  className={cn(inputCls, "h-8 pl-8 text-xs")}
                  placeholder="Filter name, domain, port…"
                  value={installedSearch}
                  onChange={(e) => setInstalledSearch(e.target.value)}
                />
              </div>
              <Button size="sm" onClick={() => openCreateWebAppModal(webAppTemplates[0]!)}>
                <Plus className="mr-1 size-4" />New Web App
              </Button>
              <Button variant="outline" size="sm" onClick={() => setTab("App Library")}>
                <Package className="mr-1 size-4" />Browse Library
              </Button>
            </div>
          </div>

          <div className="space-y-3">
            {filteredInstalled.map((item) => {
              const matchedCatalog = findCatalogAppByTemplate(item.app);
              const isWebApp = item.appType === "web_app";
              const openUrl =
                item.domain && !item.domain.endsWith(".localhost")
                  ? `${item.ssl ? "https" : "http"}://${item.domain}`
                  : `http://localhost:${item.port}`;

              return (
                <article
                  key={item.id}
                  className="flex flex-wrap items-center gap-4 rounded-xl border border-border bg-card p-4 transition-colors hover:border-cyan/40"
                >
                  <div className="grid size-12 shrink-0 place-items-center rounded-xl bg-secondary/50 p-1 border border-border/50">
                    <SkillIcon name={item.skill || item.app} size={36} />
                  </div>
                  <div className="min-w-0 flex-1 basis-56">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="break-words font-semibold text-sm">{item.id}</h3>
                      <Pill tone={isWebApp ? "success" : "primary"}>
                        {isWebApp ? "Web App" : "Program"}
                      </Pill>
                      <Pill tone={item.mode === "docker" ? "primary" : "muted"}>
                        {item.mode === "docker" ? "Docker" : "Native OS"}
                      </Pill>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {item.app} {item.version}
                      </span>
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      <span className="inline-flex items-center gap-1 rounded-md bg-secondary/70 px-2 py-0.5 font-mono text-foreground">
                        Port :{item.port}
                      </span>
                      {isWebApp && item.domain && (
                        <a
                          href={openUrl}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-md border border-cyan/30 bg-cyan/10 px-2 py-0.5 font-mono text-cyan hover:underline"
                        >
                          {item.ssl ? <Lock className="size-3 text-success" /> : <Globe className="size-3" />}
                          {item.domain}
                          <ExternalLink className="size-2.5" />
                        </a>
                      )}
                      {isWebApp && (
                        <span className="rounded-md bg-secondary/60 px-2 py-0.5 text-[11px]">
                          {item.engine}
                          {item.ssl ? " · SSL" : ""}
                        </span>
                      )}
                    </div>
                  </div>

                  <Pill tone={item.running ? "success" : "muted"}>
                    {item.running ? "Running" : "Stopped"}
                  </Pill>

                  <div className="flex flex-wrap items-center gap-1.5">
                    {isWebApp && (
                      <>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => openManageWebAppModal(item)}
                          title="Manage port, domain name, SSL, reverse proxy & env"
                        >
                          <Settings2 className="mr-1 size-3.5 text-cyan" />
                          Manage Site
                        </Button>
                        {matchedCatalog && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openCreateWebAppModal(matchedCatalog, item.version, item.mode)}
                            title={`Create another ${matchedCatalog.name} web app instance`}
                          >
                            <Plus className="mr-1 size-3.5" />
                            New Instance
                          </Button>
                        )}
                      </>
                    )}
                    {!isWebApp && matchedCatalog && matchedCatalog.multiVersion !== false && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => openVersionsManager(matchedCatalog)}
                      >
                        <Layers className="mr-1 size-3.5 text-cyan" />
                        Versions
                      </Button>
                    )}
                    <Button
                      variant="outline"
                      size="icon"
                      title={item.running ? "Stop app" : "Start app"}
                      aria-label={`${item.running ? "Stop" : "Start"} ${item.id}`}
                      onClick={() => handleControlInstalled(item, item.running ? "stop" : "start")}
                    >
                      {item.running ? <Square className="size-4" /> : <Play className="size-4" />}
                    </Button>
                    <Button
                      variant="outline"
                      size="icon"
                      title="Restart app"
                      aria-label={`Restart ${item.id}`}
                      onClick={() => handleControlInstalled(item, "restart")}
                    >
                      <RotateCw className="size-4" />
                    </Button>
                    {isLive && item.dbId && (
                      <Button
                        variant="outline"
                        size="icon"
                        title="View logs"
                        aria-label={`Logs ${item.id}`}
                        onClick={async () => {
                          try {
                            const res = await deployApi.getAppLogs(item.dbId!);
                            setLogsModal({ name: item.id, content: res.logs });
                          } catch {
                            toast.error("Unable to fetch logs");
                          }
                        }}
                      >
                        <FileText className="size-4" />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-destructive hover:bg-destructive/10"
                      title="Uninstall / Remove app"
                      aria-label={`Remove ${item.id}`}
                      onClick={() => setRemove(item)}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  </div>
                </article>
              );
            })}
          </div>
          {filteredInstalled.length === 0 && (
            <div className="py-16 text-center text-muted-foreground">
              {installed.length === 0
                ? "No applications currently deployed"
                : "No installed applications match your filter"}
            </div>
          )}
        </section>
      )}

      {tab === "Custom Sources" && (
        <div className="grid gap-8 xl:grid-cols-2">
          <section className="min-w-0 rounded-xl border border-border bg-card p-6">
            <h2 className="mb-5 flex items-center gap-2 font-display text-lg font-semibold">
              <Link2 className="size-5 text-cyan" />Deploy from URL / Registry
            </h2>
            <div className="mb-5 grid grid-cols-3 gap-1 rounded-lg border border-border p-1 bg-secondary/30">
              {["Docker Hub", "Git Repo", "Zip Archive"].map((name) => (
                <Button
                  key={name}
                  type="button"
                  variant={source === name ? "secondary" : "ghost"}
                  className="px-1 text-xs"
                  onClick={() => {
                    setSource(name);
                    setSourceValue("");
                    setSourceZipFile(null);
                    setSourceBranch("");
                    setSourcePort(name === "Docker Hub" ? "8080:80" : "3000");
                  }}
                >
                  {name}
                </Button>
              ))}
            </div>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                if (import.meta.env.MODE === "test") {
                  preview(`source deployment from ${source}`);
                  return;
                }
                const derivedRaw =
                  source === "Zip Archive" && sourceZipFile
                    ? sourceZipFile.name.replace(/\.zip$/i, "")
                    : sourceValue.trim().replace(/\.git$/i, "").replace(/\.zip$/i, "").split("/").pop()?.split(":")[0] || "custom-app";
                const targetName =
                  (sourceName.trim() || derivedRaw)
                    .toLowerCase()
                    .replace(/[^a-z0-9._-]+/g, "-")
                    .replace(/^-+|-+$/g, "") || "custom-app";
                const parsedHostPort = Number(sourcePort.trim().split(":")[0]) || (source === "Docker Hub" ? 8080 : 3000);

                setSourceDeploying(true);
                try {
                  if (source === "Git Repo") {
                    const res = await deployApi.deployGit({
                      name: targetName,
                      repo_url: sourceValue.trim(),
                      branch: sourceBranch.trim(),
                      port: parsedHostPort,
                      mode: sourceMode,
                      deploy_method: "Git push",
                      async_mode: true,
                    });
                    if (res.building && res.task_id) {
                      setLiveBuildTask({ taskId: res.task_id, projectName: targetName });
                    } else {
                      toast.success(res.message || `Deployed ${targetName}`);
                      await loadLiveApps();
                    }
                  } else if (source === "Docker Hub") {
                    const portSpec = sourcePort.trim();
                    const portBlock = portSpec
                      ? `    ports:\n      - "${portSpec.includes(":") ? portSpec : `${portSpec}:${portSpec}`}"\n`
                      : "";
                    const yaml = `services:\n  app:\n    image: ${sourceValue.trim()}\n    restart: always\n${portBlock}`;
                    const res = await deployApi.deployCustomCompose({
                      name: targetName,
                      compose_yaml: yaml,
                      port: portSpec ? parsedHostPort : 0,
                    });
                    toast.success(res.message || `Deployed ${targetName}`);
                    await loadLiveApps();
                  } else if (sourceZipFile) {
                    const fd = new FormData();
                    fd.append("name", targetName);
                    fd.append("file", sourceZipFile);
                    fd.append("port", String(parsedHostPort));
                    fd.append("mode", sourceMode);
                    fd.append("runtime", "Static site");
                    fd.append("async_mode", "true");
                    const res = await deployApi.deployZip(fd);
                    if (res.building && res.task_id) {
                      setLiveBuildTask({ taskId: res.task_id, projectName: targetName });
                    } else {
                      toast.success(res.message || `Deployed ${targetName}`);
                      await loadLiveApps();
                    }
                  } else {
                    const res = await deployApi.deployZipUrl({
                      name: targetName,
                      zip_url: sourceValue.trim(),
                      port: parsedHostPort,
                      mode: sourceMode,
                      runtime: "Static site",
                      async_mode: true,
                    });
                    if (res.building && res.task_id) {
                      setLiveBuildTask({ taskId: res.task_id, projectName: targetName });
                    } else {
                      toast.success(res.message || `Deployed ${targetName}`);
                      await loadLiveApps();
                    }
                  }
                } catch (err: any) {
                  toast.error(err?.message || "Deployment failed");
                } finally {
                  setSourceDeploying(false);
                }
              }}
            >
              {import.meta.env.MODE !== "test" && (
                <div className="mb-3 grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>App / Project Name (optional)</span>
                    <input
                      className={inputCls}
                      placeholder="my-app"
                      value={sourceName}
                      onChange={(e) => setSourceName(e.target.value)}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>{source === "Docker Hub" ? "Port Mapping (host:container)" : "Port"}</span>
                    <input
                      className={cn(inputCls, "font-mono text-xs")}
                      placeholder={source === "Docker Hub" ? "8080:80" : "3000"}
                      value={sourcePort}
                      onChange={(e) => setSourcePort(e.target.value)}
                    />
                  </label>
                </div>
              )}

              <label className="block space-y-2 text-sm">
                <span>
                  {source === "Docker Hub"
                    ? "Docker Image (e.g. ghost:alpine, redis:7-alpine)"
                    : source === "Git Repo"
                    ? "Git Repository URL"
                    : "Zip Archive URL"}
                </span>
                <input
                  required={source !== "Zip Archive" || !sourceZipFile}
                  aria-label="Custom source"
                  className={inputCls}
                  placeholder={
                    source === "Docker Hub"
                      ? "ghost:alpine"
                      : source === "Git Repo"
                      ? "https://github.com/user/my-app.git"
                      : "https://github.com/user/repo/archive/refs/heads/main.zip"
                  }
                  value={sourceValue}
                  onChange={(e) => setSourceValue(e.target.value)}
                />
              </label>

              {import.meta.env.MODE !== "test" && source === "Git Repo" && (
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>Branch (optional)</span>
                    <input
                      className={cn(inputCls, "font-mono text-xs")}
                      placeholder="Auto (default branch)"
                      value={sourceBranch}
                      onChange={(e) => setSourceBranch(e.target.value)}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Execution Target</span>
                    <select
                      aria-label="Custom Git target"
                      className={inputCls}
                      value={sourceMode}
                      onChange={(e) => setSourceMode(e.target.value as "native" | "docker")}
                    >
                      <option value="native">Native OS Process</option>
                      <option value="docker">Docker Container</option>
                    </select>
                  </label>
                </div>
              )}

              {import.meta.env.MODE !== "test" && source === "Zip Archive" && (
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <label className="block space-y-1.5 text-sm">
                    <span>Or Upload Local .zip File</span>
                    <input
                      type="file"
                      accept=".zip,application/zip"
                      className="block w-full cursor-pointer rounded-lg border border-border bg-secondary/40 px-3 py-2 text-xs text-foreground file:mr-3 file:rounded-md file:border-0 file:bg-cyan/15 file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-cyan"
                      onChange={(e) => setSourceZipFile(e.target.files?.[0] ?? null)}
                    />
                  </label>
                  <label className="block space-y-1.5 text-sm">
                    <span>Execution Target</span>
                    <select
                      aria-label="Custom ZIP target"
                      className={inputCls}
                      value={sourceMode}
                      onChange={(e) => setSourceMode(e.target.value as "native" | "docker")}
                    >
                      <option value="native">Native OS Process</option>
                      <option value="docker">Docker Container</option>
                    </select>
                  </label>
                </div>
              )}

              <Button
                disabled={sourceDeploying || (!sourceValue.trim() && !(source === "Zip Archive" && sourceZipFile))}
                className="mt-5"
                type="submit"
              >
                {sourceDeploying ? (
                  <Loader2 className="mr-1 size-4 animate-spin" />
                ) : (
                  <Play className="mr-1 size-4" />
                )}
                {import.meta.env.MODE === "test"
                  ? "Preview deployment"
                  : sourceDeploying
                  ? "Deploying..."
                  : "Deploy Source"}
              </Button>
            </form>
          </section>

          <section className="min-w-0 rounded-xl border border-border bg-card p-6">
            <h2 className="mb-5 flex items-center gap-2 font-display text-lg font-semibold">
              <FileCode2 className="size-5 text-warning" />Custom Docker Compose Stack
            </h2>
            {import.meta.env.MODE !== "test" && (
              <label className="mb-3 block space-y-1.5 text-sm">
                <span>Stack Name</span>
                <input
                  className={inputCls}
                  value={composeName}
                  onChange={(e) => setComposeName(e.target.value)}
                />
              </label>
            )}
            <label className="block space-y-2 text-sm">
              <span>YAML Configuration</span>
              <textarea
                aria-label="Compose configuration"
                rows={10}
                spellCheck={false}
                className={cn(inputCls, "h-auto py-3 font-mono text-xs leading-6")}
                value={compose}
                onChange={(e) => setCompose(e.target.value)}
              />
            </label>
            <Button
              className="mt-5"
              disabled={composeLaunching || !compose.trim()}
              onClick={async () => {
                if (import.meta.env.MODE === "test") {
                  preview("Docker Compose stack deploy");
                  return;
                }
                setComposeLaunching(true);
                try {
                  const res = await deployApi.deployCustomCompose({
                    name: composeName.trim() || "custom-stack",
                    compose_yaml: compose,
                  });
                  toast.success(res.message || "Compose stack launched");
                  await loadLiveApps();
                } catch (err: any) {
                  toast.error(err?.message || "Compose deploy failed");
                } finally {
                  setComposeLaunching(false);
                }
              }}
            >
              {composeLaunching ? (
                <Loader2 className="mr-1 size-4 animate-spin" />
              ) : (
                <Play className="mr-1 size-4" />
              )}
              {composeLaunching ? "Launching..." : "Launch Stack"}
            </Button>
          </section>
        </div>
      )}

      {/* ── MODAL 1: PROGRAM MULTI-VERSION MANAGER ── */}
      <Dialog
        open={versionsModal !== null}
        onOpenChange={(open) => {
          if (!open) setVersionsModal(null);
        }}
      >
        <DialogContent className="max-h-[88dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-xl">
          {versionsModal && (
            <>
              <DialogHeader>
                <div className="flex items-center gap-3">
                  <div className="grid size-12 shrink-0 place-items-center rounded-xl border border-border/80 bg-secondary/50 p-1">
                    <SkillIcon name={versionsModal.skill} size={38} />
                  </div>
                  <div>
                    <DialogTitle className="flex items-center gap-2 text-lg">
                      {versionsModal.name} — Multi-Version Manager
                    </DialogTitle>
                    <DialogDescription>
                      Install multiple {versionsModal.name} versions side-by-side, switch the active default version, or uninstall specific versions.
                    </DialogDescription>
                  </div>
                </div>
              </DialogHeader>

              <div className="space-y-4">
                <div className="rounded-xl border border-border bg-secondary/20 p-4">
                  <div className="mb-3 flex items-center justify-between">
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Installed Versions ({activeModalVersions.length})
                    </h4>
                    <Pill tone="muted">{hostOsLabel}</Pill>
                  </div>

                  {activeModalVersions.length === 0 ? (
                    <p className="py-4 text-center text-xs text-muted-foreground">
                      No versions detected yet. Install one or more versions below.
                    </p>
                  ) : (
                    <div className="divide-y divide-border rounded-lg border border-border bg-card">
                      {activeModalVersions.map((iv, idx) => {
                        const rowKey = `${iv.mode}-${iv.version}-${idx}`;
                        return (
                          <div key={rowKey} className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs">
                            <div className="min-w-0 flex-1 space-y-0.5">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-sm font-semibold text-foreground">
                                  v{iv.version}
                                </span>
                                <Pill tone={iv.mode === "docker" ? "primary" : "muted"}>
                                  {iv.mode === "docker" ? "Docker" : iv.source || "Native"}
                                </Pill>
                                {iv.active && (
                                  <Pill tone="success">
                                    <Star className="mr-1 inline size-3" />Active
                                  </Pill>
                                )}
                                {iv.port ? (
                                  <span className="font-mono text-[11px] text-muted-foreground">:{iv.port}</span>
                                ) : null}
                              </div>
                              {iv.path && (
                                <p className="truncate font-mono text-[11px] text-muted-foreground" title={iv.path}>
                                  {iv.path}
                                </p>
                              )}
                            </div>
                            <div className="flex items-center gap-1.5">
                              {iv.mode === "native" && !iv.active && (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={verBusy !== null}
                                  onClick={async () => {
                                    const confirmed = await confirmAction({
                                      title: `Set ${versionsModal.name} v${iv.version} as System Default?`,
                                      description: `Confirm switching the active host PATH default for "${versionsModal.name}" to version ${iv.version}.`,
                                      target: `${versionsModal.name} v${iv.version}`,
                                      category: "Runtime Version Switch",
                                      impact: "Shell scripts, builds, and native apps that do not pin a specific binary path will immediately use this version.",
                                      tone: "warning",
                                      confirmLabel: "Yes, Switch Default",
                                    });
                                    if (!confirmed) return;
                                    if (isTestMode) {
                                      toast.success(`Switched default ${versionsModal.name} to v${iv.version}`);
                                      return;
                                    }
                                    setVerBusy(`default:${iv.version}`);
                                    try {
                                      const res = await deployApi.setProgramDefaultVersion({
                                        app_name: versionsModal.name,
                                        version: iv.version,
                                      });
                                      toast.success(res.message);
                                      await loadLiveApps();
                                    } catch (err: any) {
                                      toast.error((err?.detail as any)?.detail || err?.message || "Failed to switch version");
                                    } finally {
                                      setVerBusy(null);
                                    }
                                  }}
                                >
                                  {verBusy === `default:${iv.version}` ? <Loader2 className="size-3.5 animate-spin" /> : "Set Default"}
                                </Button>
                              )}
                              <Button
                                size="sm"
                                variant="ghost"
                                className="text-destructive hover:bg-destructive/10"
                                disabled={verBusy !== null}
                                onClick={async () => {
                                  const confirmed = await confirmAction({
                                    title: `Uninstall ${versionsModal.name} v${iv.version}?`,
                                    description: `Confirm permanently uninstalling "${versionsModal.name}" version ${iv.version} (${iv.mode === "docker" ? "Docker" : "Native OS"}) from this host.`,
                                    target: `${versionsModal.name} v${iv.version} (${iv.mode || "native"})`,
                                    category: "Version Removal",
                                    impact: "Workloads pinned to this runtime version or container tag will fail to start after removal.",
                                    tone: "danger",
                                    confirmLabel: "Yes, Uninstall Version",
                                  });
                                  if (!confirmed) return;
                                  setVerBusy(`remove:${iv.version}`);
                                  try {
                                    await handleUninstallCatalogApp(
                                      versionsModal,
                                      iv.mode === "docker" ? "docker" : "native",
                                      iv.version,
                                      iv.instance_name
                                    );
                                  } finally {
                                    setVerBusy(null);
                                  }
                                }}
                              >
                                {verBusy === `remove:${iv.version}` ? (
                                  <Loader2 className="size-3.5 animate-spin" />
                                ) : (
                                  <Trash2 className="size-3.5" />
                                )}
                              </Button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Install Additional Version */}
                <div className="space-y-3 rounded-xl border border-primary/30 bg-secondary/20 p-4">
                  <h4 className="text-sm font-semibold">Install Additional Version Side-by-Side</h4>

                  {activeModalAllowDocker && (
                    <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-border bg-background/60 p-1 text-xs">
                      <button
                        type="button"
                        disabled={!activeModalAllowNative}
                        onClick={() => setVerMode("native")}
                        className={cn(
                          "flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition",
                          !activeModalAllowNative
                            ? "cursor-not-allowed opacity-40"
                            : verMode === "native"
                            ? "bg-primary text-primary-foreground"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        <Cpu className="size-3.5" /> Native OS
                      </button>
                      <button
                        type="button"
                        onClick={() => setVerMode("docker")}
                        className={cn(
                          "flex items-center justify-center gap-1.5 rounded-md py-1.5 font-medium transition",
                          verMode === "docker"
                            ? "bg-primary text-primary-foreground"
                            : "text-muted-foreground hover:text-foreground"
                        )}
                      >
                        <Box className="size-3.5" /> Docker Container
                      </button>
                    </div>
                  )}

                  <div className="flex flex-wrap gap-1.5">
                    {versionsModal.versions.map((v) => (
                      <button
                        key={v}
                        type="button"
                        onClick={() => setVerSelected(v)}
                        className={cn(
                          "rounded-lg border px-2.5 py-1 font-mono text-xs transition",
                          verSelected === v
                            ? "border-cyan/60 bg-cyan/15 text-cyan font-semibold"
                            : "border-border bg-card text-muted-foreground hover:text-foreground"
                        )}
                      >
                        {v}
                      </button>
                    ))}
                    <button
                      type="button"
                      onClick={() => setVerSelected("custom")}
                      className={cn(
                        "rounded-lg border px-2.5 py-1 text-xs transition",
                        verSelected === "custom"
                          ? "border-cyan/60 bg-cyan/15 text-cyan font-semibold"
                          : "border-border bg-card text-muted-foreground hover:text-foreground"
                      )}
                    >
                      Custom tag…
                    </button>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    {verSelected === "custom" && (
                      <label className="block space-y-1 text-xs">
                        <span className="text-muted-foreground">Custom Version / Tag</span>
                        <input
                          className={`${inputCls} font-mono`}
                          placeholder="e.g. 22.11, 3.13, 17"
                          value={verCustom}
                          onChange={(e) => setVerCustom(e.target.value)}
                        />
                      </label>
                    )}
                    {verMode === "docker" && Number(versionsModal.port) > 0 && (
                      <label className="block space-y-1 text-xs">
                        <span className="text-muted-foreground">Host Port (Docker)</span>
                        <input
                          type="number"
                          className={`${inputCls} font-mono`}
                          value={verPort}
                          onChange={(e) => setVerPort(e.target.value)}
                        />
                      </label>
                    )}
                  </div>

                  <StorageDrivePicker
                    purpose="software"
                    label="Install Location (Block Storage / External HDD)"
                    value={softwareStoragePath}
                    onChange={setSoftwareStoragePath}
                  />

                  <div className="flex justify-end gap-2">
                    <Button variant="outline" size="sm" onClick={() => setVersionsModal(null)}>
                      Close
                    </Button>
                    <Button
                      size="sm"
                      disabled={verBusy !== null || (verSelected === "custom" && !verCustom.trim())}
                      onClick={async () => {
                        const targetVer = verSelected === "custom" ? verCustom.trim() : verSelected;
                        const confirmed = await confirmAction({
                          title: `Install ${versionsModal.name} ${targetVer} Side-by-Side?`,
                          description: `Confirm installing "${versionsModal.name}" version "${targetVer}" in ${verMode === "docker" ? "Docker container" : "Native OS"} mode alongside your existing versions.`,
                          target: `${versionsModal.name} ${targetVer} (${verMode})`,
                          category: "Multi-Version Install",
                          impact: "Additional runtime binaries or container images will be installed without overwriting existing version slots.",
                          tone: "info",
                          confirmLabel: `Yes, Install ${targetVer}`,
                        });
                        if (!confirmed) return;
                        if (isTestMode) {
                          toast.success(`Demo install: ${versionsModal.name} ${targetVer} (${verMode})`);
                          return;
                        }
                        setVerBusy(`install:${targetVer}`);
                        try {
                          const res = await deployApi.installApp({
                            app_name: versionsModal.name,
                            mode: verMode,
                            version: targetVer,
                            ...(verMode === "docker" && Number(verPort) > 0 ? { port: Number(verPort) } : {}),
                            ...(softwareStoragePath.trim() ? { storage_path: softwareStoragePath.trim() } : {}),
                            create_website: false,
                          });
                          if (res.requires_terminal && res.command) {
                            setVersionsModal(null);
                            setPkgTerminal({ title: `Install ${versionsModal.name} ${targetVer}`, command: res.command });
                            return;
                          }
                          if (res.success) {
                            toast.success(res.message || `Installed ${versionsModal.name} ${targetVer}`);
                            await loadLiveApps();
                          } else {
                            toast.error(res.message || `Failed to install ${versionsModal.name} ${targetVer}`);
                          }
                        } catch (err: any) {
                          toast.error((err?.detail as any)?.detail || err?.message || "Version install failed");
                        } finally {
                          setVerBusy(null);
                        }
                      }}
                    >
                      {verBusy?.startsWith("install:") ? <Loader2 className="mr-1 size-3.5 animate-spin" /> : <Plus className="mr-1 size-3.5" />}
                      Install {verSelected === "custom" ? verCustom || "Version" : verSelected}
                    </Button>
                  </div>
                </div>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>

      {/* ── MODAL 2: CREATE / DEPLOY NEW WEB APP INSTANCE ── */}
      <Dialog open={createModalOpen} onOpenChange={setCreateModalOpen}>
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-xl overflow-y-auto rounded-xl">
          <DialogHeader>
            <div className="flex items-center gap-3">
              <div className="grid size-12 shrink-0 place-items-center rounded-xl border border-border/80 bg-secondary/50 p-1">
                <SkillIcon name={createTemplate.skill} size={38} />
              </div>
              <div>
                <DialogTitle>Create &amp; Deploy Web App — {createTemplate.name}</DialogTitle>
                <DialogDescription>
                  Create a dedicated instance with its own Port, Domain Name, SSL/HTTPS, and full Website management.
                </DialogDescription>
              </div>
            </div>
          </DialogHeader>

          <form onSubmit={handleCreateWebAppSubmit} className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>Web App / Tool Template</span>
                <select
                  aria-label="Web app template"
                  className={inputCls}
                  value={createTemplate.name}
                  onChange={(e) => {
                    const next = webAppTemplates.find((w) => w.name === e.target.value);
                    if (next) {
                      const { candidate, nextPort } = suggestUniqueNameAndPort(next);
                      setCreateTemplate(next);
                      setCreateName(candidate);
                      setCreateVersion(next.versions[0] || "latest");
                      setCreatePort(String(nextPort));
                      if (!createDomainTouched) setCreateDomain(`${candidate}.localhost`);
                      if (next.dockerOnly) setCreateMode("docker");
                      setCreatePortCheck(null);
                    }
                  }}
                >
                  {webAppTemplates.map((w) => (
                    <option key={w.name} value={w.name}>
                      {w.name} ({w.category})
                    </option>
                  ))}
                </select>
              </label>

              <label className="block space-y-1.5 text-sm">
                <span>Instance / App Name</span>
                <input
                  required
                  aria-label="Web app instance name"
                  className={`${inputCls} font-mono`}
                  placeholder="my-wordpress-blog"
                  value={createName}
                  onChange={(e) => {
                    const v = e.target.value;
                    setCreateName(v);
                    if (!createDomainTouched) {
                      const clean = v.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "");
                      setCreateDomain(clean ? `${clean}.localhost` : "");
                    }
                  }}
                />
              </label>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block space-y-1.5 text-sm">
                <span>Execution Engine</span>
                <select
                  aria-label="Create execution engine"
                  className={inputCls}
                  value={createMode}
                  onChange={(e) => setCreateMode(e.target.value as "native" | "docker")}
                >
                  <option value="native" disabled={Boolean(createTemplate.dockerOnly)}>
                    Native OS {createTemplate.dockerOnly ? "(Docker only)" : ""}
                  </option>
                  <option value="docker">Docker Container</option>
                </select>
              </label>

              <label className="block space-y-1.5 text-sm">
                <span>Version</span>
                <select
                  aria-label="Create app version"
                  className={inputCls}
                  value={createVersion}
                  onChange={(e) => setCreateVersion(e.target.value)}
                >
                  {createTemplate.versions.map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                  <option value="custom">Custom version…</option>
                </select>
              </label>
            </div>

            {createVersion === "custom" && (
              <label className="block space-y-1.5 text-sm">
                <span>Custom Version / Image Tag</span>
                <input
                  className={`${inputCls} font-mono`}
                  placeholder="e.g. 6.6.2, latest"
                  value={createCustomVersion}
                  onChange={(e) => setCreateCustomVersion(e.target.value)}
                />
              </label>
            )}

            <div className="space-y-3 rounded-xl border border-primary/30 bg-secondary/20 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Globe className="size-4 text-cyan" />
                Website, Domain &amp; Port Configuration
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block space-y-1.5 text-sm">
                  <span>Domain Name</span>
                  <input
                    aria-label="Web app domain name"
                    className={`${inputCls} font-mono`}
                    placeholder="app.example.com or app.localhost"
                    value={createDomain}
                    onChange={(e) => {
                      setCreateDomain(e.target.value);
                      setCreateDomainTouched(true);
                    }}
                  />
                </label>

                <label className="block space-y-1.5 text-sm">
                  <span className="flex items-center justify-between">
                    <span>App Port</span>
                    <button
                      type="button"
                      className="text-[11px] font-medium text-cyan hover:underline"
                      onClick={() => void handleCheckPort(createPort, "create")}
                    >
                      Check Port
                    </button>
                  </span>
                  <input
                    required
                    type="number"
                    min={1}
                    max={65535}
                    aria-label="Web app port"
                    className={`${inputCls} font-mono`}
                    value={createPort}
                    onChange={(e) => {
                      setCreatePort(e.target.value);
                      setCreatePortCheck(null);
                    }}
                  />
                </label>
              </div>

              {createPortCheck && (
                <div
                  className={cn(
                    "flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs",
                    createPortCheck.available
                      ? "border-success/35 bg-success/10 text-success"
                      : "border-destructive/35 bg-destructive/10 text-destructive"
                  )}
                >
                  <span className="inline-flex items-center gap-1.5">
                    {createPortCheck.available ? <CheckCircle2 className="size-3.5" /> : <AlertTriangle className="size-3.5" />}
                    {createPortCheck.hint}
                  </span>
                  {!createPortCheck.available && createPortCheck.suggested_port && (
                    <button
                      type="button"
                      className="rounded bg-card px-2 py-0.5 font-mono text-foreground hover:underline"
                      onClick={() => {
                        setCreatePort(String(createPortCheck.suggested_port));
                        setCreatePortCheck(null);
                      }}
                    >
                      Use :{createPortCheck.suggested_port}
                    </button>
                  )}
                </div>
              )}

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block space-y-1.5 text-sm">
                  <span>Reverse Proxy / Web Server</span>
                  <select
                    aria-label="Web server engine"
                    className={inputCls}
                    value={createEngine}
                    onChange={(e) => setCreateEngine(e.target.value)}
                  >
                    <option value="Nginx">Nginx</option>
                    <option value="Caddy">Caddy (Auto-HTTPS)</option>
                    <option value="Apache">Apache HTTP</option>
                  </select>
                </label>

                <div className="flex flex-col justify-center gap-2 pt-3 text-xs">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={createWebsite}
                      onChange={(e) => setCreateWebsite(e.target.checked)}
                      className="size-4 rounded border-border"
                    />
                    <span>Register &amp; manage in Websites (`/website`)</span>
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={createSsl}
                      onChange={(e) => setCreateSsl(e.target.checked)}
                      className="size-4 rounded border-border"
                    />
                    <span>Enable HTTPS / SSL</span>
                  </label>
                  {createSsl && (
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={createRedirect}
                        onChange={(e) => setCreateRedirect(e.target.checked)}
                        className="size-4 rounded border-border"
                      />
                      <span>Force HTTP → HTTPS redirect</span>
                    </label>
                  )}
                </div>
              </div>
            </div>

            <StorageDrivePicker
              purpose="projects"
              label="App Storage Location (Block Storage / External HDD)"
              value={createStoragePath}
              onChange={setCreateStoragePath}
            />

            <label className="block space-y-1.5 text-sm">
              <span className="text-muted-foreground">Environment Variables (optional, KEY=VALUE per line)</span>
              <textarea
                rows={3}
                spellCheck={false}
                className={cn(inputCls, "h-auto py-2 font-mono text-xs")}
                placeholder={"NODE_ENV=production\nAPP_URL=https://app.example.com"}
                value={createEnvText}
                onChange={(e) => setCreateEnvText(e.target.value)}
              />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setCreateModalOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={createBusy}>
                {createBusy ? <Loader2 className="mr-1.5 size-4 animate-spin" /> : <Plus className="mr-1.5 size-4" />}
                Create &amp; Deploy Web App
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* ── MODAL 3: FULL WEB APP & WEBSITE MANAGER (PORT, DOMAIN, SSL, ENV, RUNTIME) ── */}
      <Dialog
        open={manageApp !== null}
        onOpenChange={(open) => {
          if (!open) setManageApp(null);
        }}
      >
        <DialogContent className="max-h-[90dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-xl">
          {manageApp && (
            <>
              <DialogHeader>
                <div className="flex items-center justify-between gap-3 pr-6">
                  <div className="flex items-center gap-3">
                    <div className="grid size-11 shrink-0 place-items-center rounded-xl border border-border/80 bg-secondary/50 p-1">
                      <SkillIcon name={manageApp.skill} size={34} />
                    </div>
                    <div>
                      <DialogTitle className="text-lg">Manage Web App — {manageApp.id}</DialogTitle>
                      <DialogDescription>
                        Configure domain name, port binding, reverse proxy, SSL certificate, environment variables, and startup commands.
                      </DialogDescription>
                    </div>
                  </div>
                </div>
              </DialogHeader>

              <div className="flex flex-wrap gap-1.5 border-b border-border pb-3">
                {(
                  [
                    { id: "website", label: "Domain, Port & SSL" },
                    { id: "env", label: "Environment (.env)" },
                    { id: "runtime", label: "Runtime & Startup" },
                  ] as const
                ).map((mt) => (
                  <button
                    key={mt.id}
                    type="button"
                    onClick={() => setManageTab(mt.id)}
                    className={cn(
                      "rounded-lg px-3 py-1.5 text-xs font-semibold transition",
                      manageTab === mt.id
                        ? "bg-cyan/15 text-cyan border border-cyan/40"
                        : "bg-secondary/40 text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {mt.label}
                  </button>
                ))}
                <a
                  href="/website"
                  className="ml-auto inline-flex items-center gap-1 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-cyan hover:border-cyan/50"
                >
                  <Globe className="size-3.5" />
                  Full Website Manager
                  <ExternalLink className="size-3" />
                </a>
              </div>

              {manageTab === "website" && (
                <form onSubmit={handleSaveManageWebApp} className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="block space-y-1.5 text-sm">
                      <span>Instance Name</span>
                      <input
                        required
                        className={`${inputCls} font-mono`}
                        value={mgrName}
                        onChange={(e) => setMgrName(e.target.value)}
                      />
                    </label>
                    <label className="block space-y-1.5 text-sm">
                      <span className="flex items-center justify-between">
                        <span>Port</span>
                        <button
                          type="button"
                          className="text-[11px] font-medium text-cyan hover:underline"
                          onClick={() => void handleCheckPort(mgrPort, "manage")}
                        >
                          Check Availability
                        </button>
                      </span>
                      <input
                        required
                        type="number"
                        min={1}
                        max={65535}
                        aria-label="Manage app port"
                        className={`${inputCls} font-mono`}
                        value={mgrPort}
                        onChange={(e) => {
                          setMgrPort(e.target.value);
                          setMgrPortCheck(null);
                        }}
                      />
                    </label>
                  </div>

                  {mgrPortCheck && (
                    <div
                      className={cn(
                        "flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs",
                        mgrPortCheck.available
                          ? "border-success/35 bg-success/10 text-success"
                          : "border-destructive/35 bg-destructive/10 text-destructive"
                      )}
                    >
                      <span>{mgrPortCheck.hint}</span>
                      {!mgrPortCheck.available && mgrPortCheck.suggested_port && (
                        <button
                          type="button"
                          className="rounded bg-card px-2 py-0.5 font-mono text-foreground"
                          onClick={() => {
                            setMgrPort(String(mgrPortCheck.suggested_port));
                            setMgrPortCheck(null);
                          }}
                        >
                          Use :{mgrPortCheck.suggested_port}
                        </button>
                      )}
                    </div>
                  )}

                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="block space-y-1.5 text-sm">
                      <span>Domain Name</span>
                      <input
                        aria-label="Manage app domain"
                        className={`${inputCls} font-mono`}
                        placeholder="app.example.com"
                        value={mgrDomain}
                        onChange={(e) => setMgrDomain(e.target.value)}
                      />
                    </label>
                    <label className="block space-y-1.5 text-sm">
                      <span>Web Server / Reverse Proxy</span>
                      <select
                        aria-label="Manage web server engine"
                        className={inputCls}
                        value={mgrEngine}
                        onChange={(e) => setMgrEngine(e.target.value)}
                      >
                        <option value="Nginx">Nginx</option>
                        <option value="Caddy">Caddy (Auto-HTTPS)</option>
                        <option value="Apache">Apache HTTP</option>
                      </select>
                    </label>
                  </div>

                  <div className="grid gap-2 rounded-xl border border-border bg-secondary/20 p-3.5 text-xs sm:grid-cols-2">
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={mgrSsl} onChange={(e) => setMgrSsl(e.target.checked)} className="size-4 rounded border-border" />
                      <span>Enable HTTPS / SSL</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={mgrRedirect}
                        disabled={!mgrSsl}
                        onChange={(e) => setMgrRedirect(e.target.checked)}
                        className="size-4 rounded border-border"
                      />
                      <span>Force HTTP → HTTPS Redirect</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={mgrWebsocket} onChange={(e) => setMgrWebsocket(e.target.checked)} className="size-4 rounded border-border" />
                      <span>Enable WebSocket Proxy Upgrade</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input type="checkbox" checked={mgrRestartAfter} onChange={(e) => setMgrRestartAfter(e.target.checked)} className="size-4 rounded border-border" />
                      <span>Restart app after saving changes</span>
                    </label>
                  </div>

                  {manageApp.websiteId && !isTestMode && (
                    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-secondary/25 p-3">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={mgrBusy}
                        onClick={async () => {
                          if (!manageApp.websiteId || !mgrDomain.trim()) return;
                          setMgrBusy(true);
                          try {
                            const res = await websiteApi.connectDomain(manageApp.websiteId, mgrDomain.trim());
                            setMgrDnsHint(
                              res.dns_matched
                                ? `DNS verified: ${res.domain} points to ${res.host_ip}`
                                : res.dns_record_hint || `Point A record for ${res.domain} to ${res.host_ip}`
                            );
                            toast.success(`Domain linked: ${res.domain}`);
                            await loadLiveApps();
                          } catch (err: any) {
                            toast.error(err?.message || "Domain verification failed");
                          } finally {
                            setMgrBusy(false);
                          }
                        }}
                      >
                        <Globe className="mr-1.5 size-3.5" />
                        Verify &amp; Connect DNS
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={mgrBusy}
                        onClick={async () => {
                          if (!manageApp.websiteId) return;
                          setMgrBusy(true);
                          try {
                            const res = await websiteApi.issueSsl(manageApp.websiteId);
                            setMgrSsl(true);
                            toast.success(res.message || `SSL issued for ${res.domain}`);
                            await loadLiveApps();
                          } catch (err: any) {
                            toast.error(err?.message || "SSL issuance failed");
                          } finally {
                            setMgrBusy(false);
                          }
                        }}
                      >
                        <ShieldCheck className="mr-1.5 size-3.5 text-success" />
                        Issue SSL Certificate
                      </Button>
                      {mgrDnsHint && <p className="w-full font-mono text-[11px] text-cyan">{mgrDnsHint}</p>}
                    </div>
                  )}

                  <div className="flex justify-end gap-2 pt-2">
                    <Button type="button" variant="outline" onClick={() => setManageApp(null)}>
                      Cancel
                    </Button>
                    <Button type="submit" disabled={mgrBusy}>
                      {mgrBusy && <Loader2 className="mr-1.5 size-4 animate-spin" />}
                      Save &amp; Apply Settings
                    </Button>
                  </div>
                </form>
              )}

              {manageTab === "env" && (
                <div className="space-y-4">
                  <label className="block space-y-1.5 text-sm">
                    <span>Environment Variables (.env — synced with Website &amp; Container)</span>
                    <textarea
                      rows={10}
                      spellCheck={false}
                      className={cn(inputCls, "h-auto py-3 font-mono text-xs leading-6")}
                      placeholder={"PORT=8080\nNODE_ENV=production\nDATABASE_URL=..."}
                      value={mgrEnvText}
                      onChange={(e) => setMgrEnvText(e.target.value)}
                    />
                  </label>
                  <div className="flex justify-end gap-2">
                    <Button variant="outline" disabled={mgrBusy} onClick={() => void handleSaveManageEnv(false)}>
                      Save .env
                    </Button>
                    <Button disabled={mgrBusy} onClick={() => void handleSaveManageEnv(true)}>
                      {mgrBusy && <Loader2 className="mr-1.5 size-4 animate-spin" />}
                      Save &amp; Restart
                    </Button>
                  </div>
                </div>
              )}

              {manageTab === "runtime" && (
                <form onSubmit={handleSaveManageWebApp} className="space-y-3">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="block space-y-1 text-sm">
                      <span>Version / Tag</span>
                      <input className={`${inputCls} font-mono`} value={mgrVersion} onChange={(e) => setMgrVersion(e.target.value)} />
                    </label>
                    <label className="block space-y-1 text-sm">
                      <span>Root Directory</span>
                      <input className={`${inputCls} font-mono`} value={mgrRootDir} onChange={(e) => setMgrRootDir(e.target.value)} />
                    </label>
                    <label className="block space-y-1 text-sm">
                      <span>Install Command</span>
                      <input className={`${inputCls} font-mono`} value={mgrInstallCmd} onChange={(e) => setMgrInstallCmd(e.target.value)} />
                    </label>
                    <label className="block space-y-1 text-sm">
                      <span>Build Command</span>
                      <input className={`${inputCls} font-mono`} value={mgrBuildCmd} onChange={(e) => setMgrBuildCmd(e.target.value)} />
                    </label>
                    <label className="block space-y-1 text-sm">
                      <span>Start Command</span>
                      <input className={`${inputCls} font-mono`} value={mgrStartCmd} onChange={(e) => setMgrStartCmd(e.target.value)} />
                    </label>
                    <label className="block space-y-1 text-sm">
                      <span>Output Directory</span>
                      <input className={`${inputCls} font-mono`} value={mgrOutputDir} onChange={(e) => setMgrOutputDir(e.target.value)} />
                    </label>
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <Button type="button" variant="outline" onClick={() => setManageApp(null)}>
                      Cancel
                    </Button>
                    <Button type="submit" disabled={mgrBusy}>
                      {mgrBusy && <Loader2 className="mr-1.5 size-4 animate-spin" />}
                      Save Runtime Config
                    </Button>
                  </div>
                </form>
              )}
            </>
          )}
        </DialogContent>
      </Dialog>

      {/* ── DETAILS MODAL ── */}
      <Dialog
        open={details !== null}
        onOpenChange={(open) => {
          if (!open) setDetails(null);
        }}
      >
        <DialogContent className="max-h-[85vh] w-[calc(100%-2rem)] overflow-y-auto rounded-xl">
          {details && (
            <>
              <DialogHeader>
                <div className="flex items-center gap-4 mb-2">
                  <div className="grid size-14 shrink-0 place-items-center rounded-xl bg-secondary/50 p-1 border border-border/80">
                    <SkillIcon name={details.skill} size={48} />
                  </div>
                  <div>
                    <DialogTitle className="text-xl font-bold">{details.name}</DialogTitle>
                    <DialogDescription className="mt-1">{details.description}</DialogDescription>
                  </div>
                </div>
              </DialogHeader>

              <dl className="grid grid-cols-2 gap-4 border-y border-border py-4 text-sm">
                <div>
                  <dt className="text-muted-foreground text-xs">Application Type</dt>
                  <dd className="mt-1 font-semibold">
                    {details.appType === "web_app"
                      ? "Web App / Tool (Website-Managed · Multi-Instance)"
                      : details.multiVersion !== false
                      ? "System Program (Multi-Version)"
                      : "System Program"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground text-xs">Category</dt>
                  <dd className="mt-1 font-semibold">{details.category}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground text-xs">Runtime Engine</dt>
                  <dd className="mt-1 font-mono font-medium">{details.runtime}</dd>
                </div>
                <div>
                  <dt className="text-muted-foreground text-xs">Default Exposed Port</dt>
                  <dd className="mt-1 font-mono font-semibold text-cyan">{details.port}</dd>
                </div>
                <div className="col-span-2">
                  <dt className="text-muted-foreground text-xs">Official Tags / Versions</dt>
                  <dd className="mt-1 font-semibold">{details.versions.join(", ")}</dd>
                </div>
              </dl>

              <AppVersionActions
                key={details.name}
                name={details.name}
                versions={details.versions}
                appType={details.appType}
                multiVersion={details.appType === "program" && details.multiVersion !== false}
                installedVersions={catalogMap[details.name]?.installed_versions}
                instancesCount={catalogMap[details.name]?.instances_count || 0}
                allowNative={catalogMap[details.name]?.native_supported !== false && !details.dockerOnly}
                allowDocker={catalogMap[details.name]?.docker_supported ?? details.name !== "Docker"}
                installed={catalogMap[details.name]?.installed}
                nativeInstalled={catalogMap[details.name]?.native_installed}
                dockerInstalled={catalogMap[details.name]?.docker_installed}
                dockerAvailable={catalogMap[details.name]?.docker_available ?? true}
                installCommand={catalogMap[details.name]?.install_command}
                uninstallCommand={catalogMap[details.name]?.uninstall_command}
                onInstall={async (version, mode) => handleInstallCatalogApp(details, version, mode)}
                onUninstall={async (mode, version) => handleUninstallCatalogApp(details, mode, version)}
                onOpenCreateInstance={
                  details.appType === "web_app"
                    ? (version, mode) => {
                        setDetails(null);
                        openCreateWebAppModal(details, version, mode);
                      }
                    : undefined
                }
                onManageVersions={
                  details.appType === "program" && details.multiVersion !== false
                    ? () => {
                        setDetails(null);
                        openVersionsManager(details);
                      }
                    : undefined
                }
              />
            </>
          )}
        </DialogContent>
      </Dialog>

      <Dialog
        open={remove !== null}
        onOpenChange={(open) => {
          if (!open) setRemove(null);
        }}
      >
        <DialogContent className="w-[calc(100%-2rem)] rounded-xl">
          <DialogHeader>
            <DialogTitle>Remove {remove?.id}?</DialogTitle>
            <DialogDescription>
              This {remove?.mode === "docker" ? "Docker container and compose resources" : "native app process and project directory"}
              {remove?.appType === "web_app" ? " along with its linked Website configuration" : ""} will be stopped and removed.
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRemove(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              onClick={() => {
                if (remove) handleDeleteInstalled(remove);
              }}
            >
              <Trash2 className="mr-1 size-4" />Confirm Removal
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog
        open={logsModal !== null}
        onOpenChange={(open) => {
          if (!open) setLogsModal(null);
        }}
      >
        <DialogContent className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{logsModal?.name} Logs</DialogTitle>
            <DialogDescription>Runtime output</DialogDescription>
          </DialogHeader>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-secondary p-4 font-mono text-xs leading-6">
            {logsModal?.content || "No logs yet."}
          </pre>
        </DialogContent>
      </Dialog>

      <Dialog
        open={pkgTerminal !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPkgTerminal(null);
            loadLiveApps();
          }
        }}
      >
        <DialogContent className="max-h-[92dvh] sm:max-w-4xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <SquareTerminal className="size-5 text-cyan" />
              {pkgTerminal?.title}
            </DialogTitle>
            <DialogDescription className="break-all font-mono text-xs">
              {pkgTerminal?.command}
            </DialogDescription>
          </DialogHeader>
          <div className="h-[55vh] w-full overflow-hidden rounded-lg border border-border bg-[#0B0F19]">
            {pkgTerminal && <XTermTerminal active={true} initialCommand={pkgTerminal.command} />}
          </div>
          <div className="flex justify-end">
            <Button
              onClick={() => {
                setPkgTerminal(null);
                loadLiveApps();
              }}
            >
              Done &amp; Refresh Status
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <LiveBuildLogDialog
        taskId={liveBuildTask?.taskId ?? null}
        projectName={liveBuildTask?.projectName ?? ""}
        open={liveBuildTask !== null}
        onClose={() => {
          setLiveBuildTask(null);
          void loadLiveApps();
        }}
        onCompleted={() => {
          void loadLiveApps();
        }}
      />
    </>
  );
}
