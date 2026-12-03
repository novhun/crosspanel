import { createFileRoute } from "@tanstack/react-router";
import { DnsWorkspace } from "@/components/cp/DnsWorkspace";
import { meta } from "@/components/cp/meta";

export const Route = createFileRoute("/dns")({
  head: () =>
    meta(
      "DNS Manager",
      "Unified Cloud and Local DNS Manager for Cloudflare zones, panel domains, local records, and system hosts configuration."
    ),
  component: DnsWorkspace,
});
