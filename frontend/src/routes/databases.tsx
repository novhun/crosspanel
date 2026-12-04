import { createFileRoute } from "@tanstack/react-router";
import { DatabasesWorkspace } from "@/components/cp/DatabasesWorkspace";
import { meta } from "@/components/cp/meta";
export const Route = createFileRoute("/databases")({
  head: () => meta("Databases", "Live database engines, host & container databases, web admin tools, SQL console, and backup snapshots."),
  component: DatabasesWorkspace,
});