import { createFileRoute } from "@tanstack/react-router";
import { meta } from "@/components/cp/meta";
import { CloudWorkspace } from "@/components/cp/CloudWorkspace";

export const Route = createFileRoute("/cloud")({
  head: () => meta("Cloud Connect", "Connect any Cloud Provider or Remote CrossPanel API to inspect and control infrastructure."),
  component: CloudWorkspace,
});
