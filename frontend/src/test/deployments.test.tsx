import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectSettingsWorkspace } from "@/components/cp/ProjectSettingsWorkspace";
import { demoProjects } from "@/components/cp/deploy-data";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children, to, ...rest }: any) => (
    <a href={to} {...rest}>
      {children}
    </a>
  ),
}));

vi.mock("sonner", () => ({
  toast: Object.assign(vi.fn(), {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
  }),
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Deployments ProjectSettingsWorkspace", () => {
  it("renders live mode webhook and save & redeploy controls", () => {
    const project = {
      ...demoProjects[0]!,
      webhookUrl: "/api/deploy/webhook/cpdep_abc123",
      webhookToken: "cpdep_abc123",
    };
    render(<ProjectSettingsWorkspace project={project} liveMode />);
    expect(screen.getByText("Live · Host & .env Synced")).toBeInTheDocument();
    expect(screen.getByText(/POST .*\/api\/deploy\/webhook\/cpdep_abc123/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save & Redeploy/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Environment/i }));
    expect(screen.getByText(/Saved directly to database and project \.env file/i)).toBeInTheDocument();
  });
});
