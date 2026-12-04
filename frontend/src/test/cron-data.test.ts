import { describe, expect, it } from "vitest";
import {
  buildCronExpressionsLocal,
  newTask,
  parseTaskImport,
  scheduleLabel,
  unsafeCommand,
  validateTask,
} from "@/components/cp/cron-data";

describe("Cron scheduling preview", () => {
  it.each(["shutdown", "init 0", "mkfs", "passwd", "chpasswd", "--stdin", "mkfs.ext", "mke2fs"])(
    "rejects prohibited script command %s",
    (command) => {
      expect(validateTask({ ...newTask(), name: "Unsafe", script: command })).toContain(command);
    },
  );
  it("defaults to Daily at 01:30 with root", () => {
    expect(scheduleLabel(newTask())).toBe("Daily at 01:30");
    expect(newTask().user).toBe("root");
  });
  it("keeps multiple execution times", () => {
    expect(scheduleLabel({ ...newTask(), times: ["01:30", "13:30"] })).toBe("Daily at 01:30, 13:30");
    expect(buildCronExpressionsLocal({ cycle: "Daily", times: ["01:30", "13:30"], day: "1" })).toEqual([
      "30 1 * * *",
      "30 13 * * *",
    ]);
  });
  it("supports custom 5-field cron expressions and presets", () => {
    const task = {
      ...newTask(),
      name: "Every 5m ping",
      type: "Custom Cron" as const,
      cycle: "Custom" as const,
      cron_expression: "*/5 * * * *",
      script: "echo alive",
    };
    expect(validateTask(task)).toBeUndefined();
    expect(scheduleLabel(task)).toBe("Custom (*/5 * * * *)");
    expect(buildCronExpressionsLocal(task)).toEqual(["*/5 * * * *"]);
  });
  it("validates cross-OS URL Request and Backup Directory tasks", () => {
    expect(
      validateTask({ ...newTask(), name: "Healthcheck", type: "URL Request", target_url: "https://example.com/health" }),
    ).toBeUndefined();
    expect(
      validateTask({ ...newTask(), name: "Bad URL", type: "URL Request", target_url: "not-a-url" }),
    ).toContain("http://");
    expect(
      validateTask({ ...newTask(), name: "Backup Dir", type: "Backup Directory", target_path: "/var/www" }),
    ).toBeUndefined();
  });
  it("accepts safe shell content", () => {
    expect(unsafeCommand("echo 'backup ready'\n/usr/local/bin/backup.sh")).toBeUndefined();
  });
  it("round-trips task exports without executing anything", () => {
    const task = { ...newTask(), name: "Backup", script: "echo ready" };
    expect(parseTaskImport(JSON.stringify({ demo: true, tasks: [task] }))[0]).toMatchObject({
      name: "Backup",
      script: "echo ready",
      times: ["01:30"],
    });
  });
  it("rejects unsafe imports", () => {
    expect(() =>
      parseTaskImport(JSON.stringify({ tasks: [{ ...newTask(), name: "Bad", script: "shutdown -h now" }] })),
    ).toThrow("shutdown");
  });
});
