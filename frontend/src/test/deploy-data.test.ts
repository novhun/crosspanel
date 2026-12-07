import { describe, expect, it } from "vitest";
import { demoProjects, runtimes, projectStats, filterProjects, statusTone, versionsFor } from "@/components/cp/deploy-data";

describe("deploy-data", () => {
  it("counts project statuses", () => {
    const stats = projectStats(demoProjects);
    expect(stats.total).toBe(4);
    expect(stats.ready).toBe(2);
    expect(stats.building).toBe(1);
    expect(stats.failed).toBe(1);
  });

  it("filters projects by status and query", () => {
    expect(filterProjects(demoProjects, "", "Failed").map((p) => p.name)).toEqual(["legacy-crm"]);
    expect(filterProjects(demoProjects, "api", "All").map((p) => p.name)).toEqual(["api-server"]);
    expect(filterProjects(demoProjects, "api", "Ready")).toEqual([]);
  });

  it("maps statuses to tones", () => {
    expect(statusTone("Ready")).toBe("success");
    expect(statusTone("Building")).toBe("warning");
    expect(statusTone("Stopped")).toBe("muted");
    expect(statusTone("Failed")).toBe("danger");
  });

  it("lists versions for each runtime and falls back to empty", () => {
    expect(versionsFor("Node.js")).toEqual(["18", "20", "22"]);
    expect(versionsFor("Docker")).toEqual(["latest"]);
    expect(versionsFor("Unknown")).toEqual([]);
  });

  it("offers hosting runtimes for common stacks", () => {
    const names = runtimes.map((r) => r.name);
    for (const expected of [
      "Node.js",
      "Python",
      "C# (.NET)",
      "Java",
      "Kotlin",
      "PHP",
      "Go",
      "Rust",
      "Ruby",
      "Dart",
      "Flutter Web",
      "Elixir",
      "Swift",
      "C++",
      "Static site",
      "Docker",
    ]) {
      expect(names).toContain(expected);
    }
    expect(versionsFor("C# (.NET)")).toEqual(["8.0", "9.0", "10.0"]);
    expect(versionsFor("Flutter Web")).toContain("stable");
    expect(versionsFor("Rust").length).toBeGreaterThan(0);
    expect(versionsFor("Elixir").length).toBeGreaterThan(0);
  });
});
