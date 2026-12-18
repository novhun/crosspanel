import { useEffect, useState } from "react";
import { Moon, Sun, Palette } from "lucide-react";
import { cn } from "@/lib/utils";

export const themes = [
  { id: "dark", label: "Dark", icon: Moon },
  { id: "light", label: "Light", icon: Sun },
  { id: "colorful", label: "Colorful", icon: Palette },
] as const;
export type ThemeId = (typeof themes)[number]["id"];

export function ThemeSwitcher() {
  // null until the saved choice is read, so a fresh mount never overwrites it with the default
  const [theme, setTheme] = useState<ThemeId | null>(null);
  useEffect(() => {
    const saved = localStorage.getItem("cp-theme") as ThemeId | null;
    setTheme(saved && themes.some((t) => t.id === saved) ? saved : "dark");
    const sync = () => setTheme((localStorage.getItem("cp-theme") as ThemeId) || "dark");
    window.addEventListener("cp-theme", sync);
    return () => window.removeEventListener("cp-theme", sync);
  }, []);
  useEffect(() => {
    if (!theme) return;
    document.documentElement.dataset["theme"] = theme;
    document.documentElement.classList.toggle("dark", theme !== "light");
    if (localStorage.getItem("cp-theme") !== theme) {
      localStorage.setItem("cp-theme", theme);
      window.dispatchEvent(new Event("cp-theme"));
    }
  }, [theme]);
  const active = theme ?? "dark";
  return (
    <div className="flex h-9 items-center rounded-md border border-border p-0.5" role="radiogroup" aria-label="Color mode">
      {themes.map((t) => (
        <button key={t.id} role="radio" aria-checked={active === t.id} title={t.label} onClick={() => setTheme(t.id)}
          className={cn("rounded-[5px] p-1.5 transition-colors", active === t.id ? "bg-accent text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
          <t.icon className="h-4 w-4" />
        </button>
      ))}
    </div>
  );
}
