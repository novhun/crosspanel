import { createFileRoute } from "@tanstack/react-router";
import { CronWorkspace } from "@/components/cp/CronWorkspace";
import { meta } from "@/components/cp/meta";

export const Route = createFileRoute("/cron")({
  head: () =>
    meta(
      "Cron Job",
      "Cross-OS task scheduling, Linux crontab, macOS launchd, Windows Task Scheduler sync, script library, and execution logs.",
    ),
  component: CronWorkspace,
});
