import { describe, expect, it } from "vitest";
import { filterLogs, LOG_CATEGORIES, sampleLogs } from "@/components/cp/log-data";

describe("log filtering", () => {
  it("filters by category, source, level, and query", () => {
    expect(filterLogs(sampleLogs, "System", "All", "All", "").map((entry) => entry.id)).toEqual([1, 4, 8]);
    expect(filterLogs(sampleLogs, "Service", "MariaDB", "All", "").map((entry) => entry.id)).toEqual([5]);
    expect(filterLogs(sampleLogs, "Website", "blog.crosspanel.dev", "Error", "502").map((entry) => entry.id)).toEqual([6]);
  });

  it("supports All, Database, Terminal, SSH, FTP, and Panel categories", () => {
    expect(LOG_CATEGORIES).toEqual([
      "All",
      "System",
      "Service",
      "Website",
      "Database",
      "Terminal",
      "SSH",
      "FTP",
      "Panel",
    ]);
    expect(filterLogs(sampleLogs, "All", "All", "All", "").length).toBe(sampleLogs.length);
    expect(filterLogs(sampleLogs, "Database", "All", "All", "").map((entry) => entry.id)).toEqual([12, 13]);
    expect(filterLogs(sampleLogs, "Terminal", "All", "All", "docker").map((entry) => entry.id)).toEqual([15]);
    expect(filterLogs(sampleLogs, "SSH", "All", "Error", "root").map((entry) => entry.id)).toEqual([17]);
    expect(filterLogs(sampleLogs, "FTP", "vsftpd", "Info", "UPLOAD").map((entry) => entry.id)).toEqual([18]);
    expect(filterLogs(sampleLogs, "Panel", "All", "All", "tunnels").map((entry) => entry.id)).toEqual([21]);
  });
});
