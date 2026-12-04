import { useState } from "react";
import { Ban, Layers, Maximize2, Minus, Plus, RotateCcw, Server, ShieldAlert } from "lucide-react";
import type { WafMapPoint } from "@/api/waf.api";
import { Button } from "@/components/ui/button";
import { Pill } from "@/components/cp/ui";

interface WafAttackMapProps {
  points: WafMapPoint[];
  serverLocation?: { label: string; lat: number; lon: number } | undefined;
  totalBlocked: number;
  onBlockIp?: (ip: string, reason: string) => void;
}

const VIEW_W = 960;
const VIEW_H = 480;

// Equirectangular projection for Vector Cyber Map (Natural Earth)
function projectEquirect(lat: number, lon: number): [number, number] {
  const x = ((lon + 180) / 360) * VIEW_W;
  const y = ((90 - lat) / 180) * VIEW_H;
  return [x, y];
}

// Web Mercator projection for OpenStreetMap / CARTO Dark Matter free tiles (2x2 or 4x4 z=2 grid)
function projectMercator(lat: number, lon: number): [number, number] {
  const clampedLat = Math.max(-80, Math.min(80, lat));
  const x = ((lon + 180) / 360) * VIEW_W;
  const latRad = (clampedLat * Math.PI) / 180;
  const mercN = Math.log(Math.tan(Math.PI / 4 + latRad / 2));
  const y = VIEW_H / 2 - (VIEW_H * mercN) / (2 * Math.PI);
  return [x, Math.max(12, Math.min(VIEW_H - 12, y))];
}

function threatColor(type: string): string {
  const low = type.toLowerCase();
  if (low.includes("sql")) return "#ef4444";
  if (low.includes("xss")) return "#f97316";
  if (low.includes("cc") || low.includes("rate")) return "#eab308";
  if (low.includes("blacklist")) return "#ec4899";
  if (low.includes("scan")) return "#f43f5e";
  return "#38bdf8";
}

// Simplified Natural Earth 110m continent outlines (public domain / open-source)
const CONTINENT_PATHS: Array<{ name: string; d: string }> = [
  {
    name: "North America",
    d: "M 55 82 L 95 62 L 155 55 L 228 62 L 265 95 L 245 130 L 215 152 L 190 175 L 175 198 L 152 212 L 138 195 L 122 170 L 98 145 L 82 115 Z",
  },
  {
    name: "Greenland",
    d: "M 272 34 L 328 28 L 352 54 L 330 84 L 296 86 L 274 62 Z",
  },
  {
    name: "South America",
    d: "M 218 228 L 258 225 L 306 258 L 328 292 L 308 338 L 282 378 L 262 412 L 246 410 L 238 365 L 226 318 L 210 272 Z",
  },
  {
    name: "Europe",
    d: "M 436 86 L 468 68 L 518 62 L 566 72 L 574 102 L 548 124 L 520 132 L 494 142 L 468 140 L 444 134 L 434 114 Z",
  },
  {
    name: "UK & Ireland",
    d: "M 432 96 L 446 92 L 450 112 L 434 114 Z",
  },
  {
    name: "Africa",
    d: "M 438 158 L 496 150 L 548 164 L 584 202 L 598 236 L 574 282 L 552 334 L 524 362 L 496 352 L 478 302 L 466 256 L 434 226 L 424 190 Z",
  },
  {
    name: "Asia",
    d: "M 566 70 L 648 56 L 748 58 L 832 76 L 866 108 L 842 146 L 802 178 L 768 214 L 732 224 L 696 206 L 664 218 L 626 196 L 584 186 L 560 156 L 556 118 Z",
  },
  {
    name: "Japan",
    d: "M 832 132 L 850 128 L 856 154 L 838 162 Z",
  },
  {
    name: "Indonesia",
    d: "M 734 248 L 784 246 L 826 256 L 818 268 L 764 264 L 730 258 Z",
  },
  {
    name: "Australia",
    d: "M 768 298 L 826 290 L 872 318 L 874 364 L 834 384 L 786 376 L 758 344 Z",
  },
  {
    name: "New Zealand",
    d: "M 898 372 L 916 368 L 912 402 L 892 406 Z",
  },
];

// Zoom-2 Official OpenStreetMap Standard free open-source tile grid (4x4 = 16 tiles, zero API key)
const OSM_Z2_TILES = Array.from({ length: 4 }, (_, y) =>
  Array.from({ length: 4 }, (_, x) => ({
    x,
    y,
    url: `https://tile.openstreetmap.org/2/${x}/${y}.png`,
  })),
).flat();

export function WafAttackMap({ points, serverLocation, totalBlocked, onBlockIp }: WafAttackMapProps) {
  const [mapMode, setMapMode] = useState<"vector" | "osm">("vector");
  const [zoom, setZoom] = useState(1);
  const [selected, setSelected] = useState<WafMapPoint | null>(null);
  const [hovered, setHovered] = useState<WafMapPoint | null>(null);

  const server = serverLocation ?? { label: "Protected Server", lat: 11.56, lon: 104.92 };
  const project = mapMode === "osm" ? projectMercator : projectEquirect;
  const [sx, sy] = project(server.lat, server.lon);

  const activePoint = hovered ?? selected;

  return (
    <div className="space-y-3">
      {/* Map Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            size="sm"
            variant={mapMode === "vector" ? "default" : "outline"}
            onClick={() => setMapMode("vector")}
          >
            <Layers className="h-3.5 w-3.5" />
            Vector Map (Offline)
          </Button>
          <Button
            size="sm"
            variant={mapMode === "osm" ? "default" : "outline"}
            onClick={() => setMapMode("osm")}
          >
            <Maximize2 className="h-3.5 w-3.5" />
            OpenStreetMap Dark (Free)
          </Button>
        </div>
        <div className="flex items-center gap-1">
          <Button size="sm" variant="outline" onClick={() => setZoom((z) => Math.min(2.4, Number((z + 0.25).toFixed(2))))} aria-label="Zoom in">
            <Plus className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" variant="outline" onClick={() => setZoom((z) => Math.max(1, Number((z - 0.25).toFixed(2))))} aria-label="Zoom out">
            <Minus className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" variant="outline" onClick={() => { setZoom(1); setSelected(null); }} aria-label="Reset map view">
            <RotateCcw className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Interactive Map Canvas */}
      <div className="relative overflow-hidden rounded-xl border border-border bg-[#090d16]">
        <div
          className="relative w-full overflow-auto"
          style={{ aspectRatio: "2 / 1", minHeight: "300px" }}
        >
          <svg
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            className="h-full w-full transition-transform duration-200"
            style={{ transform: `scale(${zoom})`, transformOrigin: "center center" }}
            role="img"
            aria-label="Live WAF Global Attack Map"
          >
            <defs>
              <radialGradient id="waf-ocean" cx="50%" cy="45%" r="65%">
                <stop offset="0%" stopColor="#111a2e" />
                <stop offset="100%" stopColor="#070b14" />
              </radialGradient>
              <filter id="waf-glow" x="-50%" y="-50%" width="200%" height="200%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {/* Ocean background */}
            <rect x="0" y="0" width={VIEW_W} height={VIEW_H} fill="url(#waf-ocean)" />

            {/* Official OpenStreetMap free tiles (zero API key, dark-themed via SVG/CSS filter) */}
            {mapMode === "osm" && (
              <g opacity="0.88" style={{ filter: "invert(92%) hue-rotate(185deg) brightness(86%) contrast(96%) saturate(75%)" }}>
                {OSM_Z2_TILES.map((tile) => (
                  <image
                    key={`${tile.x}-${tile.y}`}
                    href={tile.url}
                    x={(tile.x * VIEW_W) / 4}
                    y={(tile.y * VIEW_H) / 4}
                    width={VIEW_W / 4}
                    height={VIEW_H / 4}
                    preserveAspectRatio="none"
                  />
                ))}
              </g>
            )}

            {/* Vector Cyber Map Mode (Natural Earth open-source outlines + lat/lon grid) */}
            {mapMode === "vector" && (
              <>
                {/* Graticule grid */}
                <g stroke="#1e293b" strokeWidth="0.6" strokeDasharray="3 4" opacity="0.65">
                  {[80, 160, 240, 320, 400].map((y) => (
                    <line key={`lat-${y}`} x1="0" y1={y} x2={VIEW_W} y2={y} />
                  ))}
                  {[120, 240, 360, 480, 600, 720, 840].map((x) => (
                    <line key={`lon-${x}`} x1={x} y1="0" x2={x} y2={VIEW_H} />
                  ))}
                </g>

                {/* Continents */}
                <g fill="#162238" stroke="#2d4366" strokeWidth="1.2">
                  {CONTINENT_PATHS.map((c) => (
                    <path key={c.name} d={c.d} className="transition-colors hover:fill-[#1d2e4c]" />
                  ))}
                </g>
              </>
            )}

            {/* Animated Attack Trajectories */}
            <g>
              {points.map((pt) => {
                const [px, py] = project(pt.lat, pt.lon);
                const midX = (px + sx) / 2;
                const dist = Math.hypot(sx - px, sy - py);
                const midY = Math.max(16, (py + sy) / 2 - Math.min(110, dist * 0.25));
                const color = threatColor(pt.type);
                const isActive = activePoint?.ip === pt.ip;
                return (
                  <g key={`arc-${pt.ip}`}>
                    <path
                      d={`M ${px} ${py} Q ${midX} ${midY} ${sx} ${sy}`}
                      fill="none"
                      stroke={color}
                      strokeWidth={isActive ? 2.4 : 1.4}
                      strokeOpacity={isActive ? 0.95 : 0.55}
                      strokeDasharray="6 6"
                    >
                      <animate
                        attributeName="stroke-dashoffset"
                        from="24"
                        to="0"
                        dur="1.4s"
                        repeatCount="indefinite"
                      />
                    </path>
                  </g>
                );
              })}
            </g>

            {/* Protected Server Target Pin */}
            <g transform={`translate(${sx}, ${sy})`}>
              <circle r="14" fill="#22c55e" fillOpacity="0.16">
                <animate attributeName="r" values="8;20;8" dur="2.6s" repeatCount="indefinite" />
                <animate attributeName="fill-opacity" values="0.3;0;0.3" dur="2.6s" repeatCount="indefinite" />
              </circle>
              <circle r="5.5" fill="#22c55e" stroke="#052e16" strokeWidth="1.5" filter="url(#waf-glow)" />
              <text x="10" y="4" fill="#86efac" fontSize="10" fontFamily="monospace" fontWeight="600">
                {server.label}
              </text>
            </g>

            {/* Attacker Source Nodes */}
            {points.map((pt) => {
              const [px, py] = project(pt.lat, pt.lon);
              const color = threatColor(pt.type);
              const radius = Math.min(10, 4 + Math.log2(pt.count + 1) * 1.4);
              const isSelected = selected?.ip === pt.ip;
              return (
                <g
                  key={`node-${pt.ip}`}
                  transform={`translate(${px}, ${py})`}
                  className="cursor-pointer"
                  onMouseEnter={() => setHovered(pt)}
                  onMouseLeave={() => setHovered(null)}
                  onClick={() => setSelected(pt)}
                >
                  <circle r={radius + 6} fill={color} fillOpacity="0.2">
                    <animate attributeName="r" values={`${radius};${radius + 10};${radius}`} dur="2s" repeatCount="indefinite" />
                    <animate attributeName="fill-opacity" values="0.35;0;0.35" dur="2s" repeatCount="indefinite" />
                  </circle>
                  <circle
                    r={radius}
                    fill={color}
                    stroke={isSelected ? "#ffffff" : "#090d16"}
                    strokeWidth={isSelected ? 2 : 1.2}
                    filter="url(#waf-glow)"
                  />
                </g>
              );
            })}
          </svg>
        </div>

        {/* Floating HUD Summary */}
        <div className="pointer-events-none absolute left-3 top-3 flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-md border border-white/10 bg-black/70 px-2.5 py-1 text-[11px] font-medium text-slate-200 backdrop-blur">
            <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />
            {totalBlocked.toLocaleString()} blocked · {points.length} active origin(s)
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-md border border-white/10 bg-black/70 px-2.5 py-1 text-[11px] text-emerald-300 backdrop-blur">
            <Server className="h-3 w-3" />
            {server.label}
          </span>
        </div>

        {/* Interactive Node Inspector Card */}
        {activePoint && (
          <div className="absolute bottom-3 left-3 right-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-white/15 bg-black/85 px-3.5 py-2.5 text-xs text-slate-100 backdrop-blur sm:right-auto sm:min-w-[300px]">
            <div className="space-y-0.5">
              <div className="flex items-center gap-2">
                <span className="font-mono font-semibold">{activePoint.ip}</span>
                <Pill tone="danger">{activePoint.count} hits</Pill>
              </div>
              <div className="text-[11px] text-slate-300">
                {activePoint.region} · {activePoint.type} · {activePoint.action}
              </div>
              <div className="font-mono text-[10px] text-slate-400">
                lat {activePoint.lat.toFixed(2)}, lon {activePoint.lon.toFixed(2)}
              </div>
            </div>
            {onBlockIp && (
              <Button
                size="sm"
                variant="destructive"
                onClick={() => onBlockIp(activePoint.ip, `Blocked from Attack Map (${activePoint.type})`)}
              >
                <Ban className="h-3.5 w-3.5" />
                Block IP
              </Button>
            )}
          </div>
        )}

        {/* Attribution */}
        <div className="pointer-events-none absolute bottom-2 right-3 text-[10px] text-slate-400/80">
          {mapMode === "osm"
            ? "© OpenStreetMap contributors (ODbL · No API Key)"
            : "Natural Earth Vector Map (Open-Source · Offline Ready)"}
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-4 text-[11px] text-muted-foreground">
        {[
          { label: "SQL Injection", color: "#ef4444" },
          { label: "Malicious Scan", color: "#f43f5e" },
          { label: "XSS Attack", color: "#f97316" },
          { label: "CC / Rate Limit", color: "#eab308" },
          { label: "IP Blacklist", color: "#ec4899" },
          { label: "Protected Server", color: "#22c55e" },
        ].map((item) => (
          <span key={item.label} className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: item.color }} />
            {item.label}
          </span>
        ))}
      </div>
    </div>
  );
}
