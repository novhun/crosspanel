export const prohibitedCommands = [
  "shutdown",
  "init 0",
  "mkfs",
  "passwd",
  "chpasswd",
  "--stdin",
  "mkfs.ext",
  "mke2fs",
];

export const taskTypes = [
  "Shell Script",
  "Custom Cron",
  "URL Request",
  "Backup Directory",
  "Backup Database",
  "Log Cleanup",
] as const;
export type CronTaskType = (typeof taskTypes)[number];

export const cycles = ["Every Minute", "Hourly", "Daily", "Weekly", "Monthly", "Custom"] as const;
export type Cycle = (typeof cycles)[number];

export const shellOptions = ["auto", "bash", "sh", "zsh", "powershell", "cmd", "python"] as const;
export type ShellOption = (typeof shellOptions)[number];

export const notifyModes = ["never", "failure", "success", "always"] as const;
export type NotifyMode = (typeof notifyModes)[number];

export const cronTimezones = [
  "UTC",
  "Local",
  "Asia/Phnom_Penh",
  "Asia/Bangkok",
  "Asia/Ho_Chi_Minh",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Asia/Shanghai",
  "Europe/London",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Australia/Sydney",
] as const;

export const cronPresets = [
  { label: "Every 5 minutes", expr: "*/5 * * * *" },
  { label: "Every 15 minutes", expr: "*/15 * * * *" },
  { label: "Every 30 minutes", expr: "*/30 * * * *" },
  { label: "Every 2 hours", expr: "0 */2 * * *" },
  { label: "Weekdays 09:00", expr: "0 9 * * 1-5" },
  { label: "Midnight daily", expr: "0 0 * * *" },
  { label: "1st of month 03:00", expr: "0 3 1 * *" },
] as const;

export type CronTask = {
  id: number;
  name: string;
  type: CronTaskType;
  cycle: Cycle;
  times: string[];
  day: string;
  cron_expression?: string;
  user: string;
  timezone: string;
  shell?: ShellOption;
  working_dir?: string;
  script: string;
  category?: string;
  timeout_seconds?: number;
  max_retries?: number;
  enabled: boolean;
  sync_os?: boolean;
  notify_chatops?: boolean;
  notify_on?: NotifyMode;
  notify_channels?: string[];
  target_url?: string;
  http_method?: string;
  http_headers?: Record<string, string>;
  http_body?: string;
  target_path?: string;
  backup_dest?: string;
  backup_storage_id?: number | null;
  backup_remote_path?: string;
  retention_count?: number;
};

export const newTask = (defaultUser = "root"): CronTask => ({
  id: 0,
  name: "",
  type: "Shell Script",
  cycle: "Daily",
  times: ["01:30"],
  day: "1",
  cron_expression: "30 1 * * *",
  user: defaultUser,
  timezone: "UTC",
  shell: "auto",
  working_dir: "",
  script: "",
  category: "maintenance",
  timeout_seconds: 300,
  max_retries: 0,
  enabled: true,
  sync_os: false,
  notify_chatops: false,
  notify_on: "failure",
  notify_channels: [],
  target_url: "",
  http_method: "GET",
  http_headers: {},
  http_body: "",
  target_path: "",
  backup_dest: "",
  backup_storage_id: null,
  backup_remote_path: "",
  retention_count: 7,
});

export const initialTasks: CronTask[] = [
  { ...newTask(), id: 1, name: "Daily backup", times: ["02:00"], timezone: "Asia/Phnom_Penh", script: "/usr/local/bin/backup.sh" },
  { ...newTask(), id: 2, name: "Clear cache", cycle: "Hourly", times: ["00:00", "00:30"], script: "php /var/www/app/artisan cache:clear" },
  { ...newTask(), id: 3, name: "Weekly cleanup", cycle: "Weekly", day: "0", times: ["00:00"], enabled: false, script: "/usr/local/bin/cleanup.sh" },
];

export function unsafeCommand(script: string) {
  return [...prohibitedCommands].sort((a, b) => b.length - a.length).find((command) => {
    const pattern = command === "init 0" ? "init\\s+0" : command.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`(^|[^a-zA-Z0-9_])${pattern}($|[^a-zA-Z0-9_])`, "i").test(script);
  });
}

export function buildCronExpressionsLocal(task: Pick<CronTask, "cycle" | "times" | "day" | "cron_expression">): string[] {
  if (task.cycle === "Every Minute") return ["* * * * *"];
  if (task.cycle === "Custom") {
    return (task.cron_expression || "")
      .split(/[\n;]+/)
      .map((s) => s.trim())
      .filter(Boolean);
  }
  const times = task.times.length > 0 ? task.times : ["01:30"];
  return times.map((time) => {
    const [hhRaw, mmRaw] = time.split(":");
    const hh = Number(hhRaw ?? 0);
    const mm = Number(mmRaw ?? 0);
    if (task.cycle === "Hourly") return `${mm} * * * *`;
    if (task.cycle === "Weekly") return `${mm} ${hh} * * ${Number(task.day || 0)}`;
    if (task.cycle === "Monthly") return `${mm} ${hh} ${Number(task.day || 1)} * *`;
    return `${mm} ${hh} * * *`;
  });
}

export function validateTask(task: CronTask): string | undefined {
  if (!task.name.trim() || !task.user.trim()) {
    return "Enter a task name and execute user.";
  }

  if (task.type === "Shell Script" || task.type === "Custom Cron") {
    if (!task.script.trim()) return "Enter a task name, execute user and script content.";
    const blocked = unsafeCommand(task.script);
    if (blocked) return `Remove the prohibited command: ${blocked}.`;
  } else if (task.type === "URL Request") {
    const url = (task.target_url || task.script || "").trim();
    if (!/^https?:\/\/.+/i.test(url)) return "Enter a valid http:// or https:// target URL.";
  } else if (task.type === "Backup Directory") {
    if (!(task.target_path || task.script || "").trim()) return "Enter a target directory path to back up.";
  }

  if (!cycles.includes(task.cycle)) return "Choose a valid execution cycle and time.";

  if (task.cycle === "Custom") {
    const exprs = (task.cron_expression || "")
      .split(/[\n;]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (exprs.length === 0) return "Enter a valid 5-field cron expression (e.g. */5 * * * *).";
    for (const expr of exprs) {
      if (!expr.startsWith("@") && expr.split(/\s+/).length !== 5) {
        return `Invalid cron expression '${expr}'. Expected 5 fields (min hour dom month dow).`;
      }
    }
  } else if (task.cycle !== "Every Minute") {
    if (task.times.length < 1 || task.times.some((time) => !/^([01]\d|2[0-3]):[0-5]\d$/.test(time))) {
      return "Choose a valid execution cycle and time.";
    }
    if (new Set(task.times).size !== task.times.length) return "Execution times must be different.";
    if (task.cycle === "Weekly" && !/^[0-6]$/.test(task.day)) return "Choose a valid weekday.";
    if (task.cycle === "Monthly" && !/^([1-9]|[12]\d|3[01])$/.test(task.day)) return "Choose a day from 1 to 31.";
  }
  return undefined;
}

export function scheduleLabel(task: Pick<CronTask, "cycle" | "times" | "day" | "cron_expression">) {
  if (task.cycle === "Every Minute") return "Every minute (* * * * *)";
  if (task.cycle === "Custom") return `Custom (${(task.cron_expression || "").trim() || "* * * * *"})`;
  const time = task.cycle === "Hourly" ? task.times.map((t) => `:${t.slice(3)}`).join(", ") : task.times.join(", ");
  const day =
    task.cycle === "Weekly"
      ? ` (${["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][Number(task.day)]})`
      : task.cycle === "Monthly"
        ? ` (day ${task.day})`
        : "";
  return `${task.cycle}${day} at ${time}`;
}

export function parseTaskImport(text: string): CronTask[] {
  const data: unknown = JSON.parse(text);
  if (!data || typeof data !== "object" || !("tasks" in data) || !Array.isArray(data.tasks)) {
    throw new Error("Choose a CrossPanel task export JSON file.");
  }
  return data.tasks.map((value: unknown, index: number) => {
    if (!value || typeof value !== "object") throw new Error("Invalid task record.");
    const row = value as Record<string, unknown>;
    const rowType = (typeof row["type"] === "string" ? row["type"] : "Shell Script") as CronTaskType;
    if (
      ["name", "cycle", "day", "user", "timezone"].some((key) => typeof row[key] !== "string") ||
      !taskTypes.includes(rowType) ||
      typeof row["enabled"] !== "boolean" ||
      !Array.isArray(row["times"]) ||
      row["times"].some((t) => typeof t !== "string")
    ) {
      throw new Error("Invalid task record.");
    }
    const scriptVal = typeof row["script"] === "string" ? row["script"] : typeof row["command"] === "string" ? row["command"] : "";
    const task: CronTask = {
      ...newTask(),
      ...(row as Partial<CronTask>),
      type: rowType,
      script: scriptVal,
      id: Date.now() + index,
    };
    const error = validateTask(task);
    if (error) throw new Error(error);
    return task;
  });
}
