import { createFileRoute } from "@tanstack/react-router";
import { DatabasesWorkspace } from "@/components/cp/DatabasesWorkspace";
import { meta } from "@/components/cp/meta";
export const Route = createFileRoute("/databases")({
  head: () => meta("Database Manager", "Manage database engines, accounts, web consoles, SQL queries, and backup snapshots."),
  component: DatabasesWorkspace,
});