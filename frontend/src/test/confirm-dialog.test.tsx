import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  confirmAction,
  GlobalConfirmDialog,
  resetConfirmDialogState,
} from "@/components/cp/ConfirmActionDialog";
import { ApplicationsWorkspace } from "@/components/cp/ApplicationsWorkspace";
import { ServiceWorkspace } from "@/components/cp/ServiceWorkspace";
import { TunnelsWorkspace } from "@/components/cp/TunnelsWorkspace";
import { WebsiteWorkspace } from "@/components/cp/WebsiteWorkspace";

const { toastMock } = vi.hoisted(() => ({
  toastMock: Object.assign(vi.fn(), {
    success: vi.fn(),
    info: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  }),
}));

vi.mock("sonner", () => ({ toast: toastMock }));
vi.mock("@tanstack/react-router", () => ({
  Link: ({ children, to, ...rest }: any) => (
    <a href={typeof to === "string" ? to : "#"} {...rest}>
      {children}
    </a>
  ),
}));

afterEach(() => {
  act(() => {
    resetConfirmDialogState();
  });
  cleanup();
  vi.clearAllMocks();
});

describe("GlobalConfirmDialog security modal", () => {
  it("renders security copy, target pill, impact notice and resolves false on Cancel", async () => {
    render(<GlobalConfirmDialog />);

    let result: boolean | undefined;
    act(() => {
      void confirmAction({
        title: "Delete Firewall Rule?",
        description: "Confirm permanently removing port 443 inbound rule.",
        target: "HTTPS · :443 (ALLOW)",
        category: "Firewall Deletion",
        impact: "Inbound HTTPS traffic will be impacted immediately.",
        tone: "danger",
        confirmLabel: "Yes, Delete Rule",
      }).then((v) => {
        result = v;
      });
    });

    expect(await screen.findByText("Delete Firewall Rule?")).toBeInTheDocument();
    expect(screen.getByText("Firewall Deletion")).toBeInTheDocument();
    expect(screen.getByText("HTTPS · :443 (ALLOW)")).toBeInTheDocument();
    expect(screen.getByText("Inbound HTTPS traffic will be impacted immediately.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /No, Cancel/i }));

    await waitFor(() => expect(result).toBe(false));
    expect(screen.queryByText("Delete Firewall Rule?")).not.toBeInTheDocument();
  });

  it("resolves true when operator clicks Confirm", async () => {
    render(<GlobalConfirmDialog />);

    let result: boolean | undefined;
    act(() => {
      void confirmAction({
        title: "Restart CrossPanel Server?",
        description: "Confirm restarting the CrossPanel backend process.",
        tone: "warning",
        confirmLabel: "Yes, Restart Panel",
      }).then((v) => {
        result = v;
      });
    });

    expect(await screen.findByText("Restart CrossPanel Server?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Yes, Restart Panel/i }));

    await waitFor(() => expect(result).toBe(true));
  });

  it("requires typed authorization keyword when requireText is specified", async () => {
    render(<GlobalConfirmDialog />);

    let result: boolean | undefined;
    act(() => {
      void confirmAction({
        title: "Destroy Terraform Infrastructure?",
        description: "Confirm executing terraform destroy.",
        tone: "danger",
        confirmLabel: "Yes, Destroy Infrastructure",
        requireText: "DESTROY",
      }).then((v) => {
        result = v;
      });
    });

    const confirmBtn = await screen.findByRole("button", { name: /Yes, Destroy Infrastructure/i });
    expect(confirmBtn).toBeDisabled();

    const input = screen.getByPlaceholderText("DESTROY");
    fireEvent.change(input, { target: { value: "destroy" } });
    expect(confirmBtn).toBeDisabled();

    fireEvent.change(input, { target: { value: "DESTROY" } });
    expect(confirmBtn).toBeEnabled();

    fireEvent.click(confirmBtn);
    await waitFor(() => expect(result).toBe(true));
  });

  it("gates ApplicationsWorkspace Stop action with Yes/No confirmation modal", async () => {
    render(
      <>
        <ApplicationsWorkspace />
        <GlobalConfirmDialog />
      </>
    );

    fireEvent.click(screen.getByRole("tab", { name: /Installed/ }));
    fireEvent.click(screen.getByRole("button", { name: "Stop wordpress-site" }));

    expect(await screen.findByText('Stop Application "wordpress-site"?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /No, Cancel/i }));

    await waitFor(() => {
      expect(screen.queryByText('Stop Application "wordpress-site"?')).not.toBeInTheDocument();
    });
    // Still running after Cancel
    expect(screen.getByRole("button", { name: "Stop wordpress-site" })).toBeInTheDocument();

    // Now confirm Yes
    fireEvent.click(screen.getByRole("button", { name: "Stop wordpress-site" }));
    expect(await screen.findByText('Stop Application "wordpress-site"?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Yes, Stop App/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Start wordpress-site" })).toBeInTheDocument();
    });
  });

  it("gates ServiceWorkspace Restart action with Yes/No confirmation modal", async () => {
    render(
      <>
        <ServiceWorkspace />
        <GlobalConfirmDialog />
      </>
    );

    const restartButtons = screen.getAllByRole("button", { name: "Restart" });
    fireEvent.click(restartButtons[0]!);

    expect(await screen.findByRole("heading", { name: /Restart Service/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /No, Cancel/i }));

    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: /Restart Service/i })).not.toBeInTheDocument();
    });
  });

  it("gates TunnelsWorkspace Stop action with Yes/No confirmation modal", async () => {
    render(
      <>
        <TunnelsWorkspace />
        <GlobalConfirmDialog />
      </>
    );

    const stopButtons = screen.getAllByRole("button", { name: /^Stop$/i });
    fireEvent.click(stopButtons[0]!);

    expect(await screen.findByRole("heading", { name: /Stop Tunnel/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Yes, Stop Tunnel/i }));

    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: /Stop Tunnel/i })).not.toBeInTheDocument();
    });
  });

  it("gates WebsiteWorkspace Stop action with Yes/No confirmation modal", async () => {
    render(
      <>
        <WebsiteWorkspace />
        <GlobalConfirmDialog />
      </>
    );

    const stopButtons = screen.getAllByRole("button", { name: /^Stop$/i });
    fireEvent.click(stopButtons[0]!);

    expect(await screen.findByRole("heading", { name: /Stop Website/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /No, Cancel/i }));

    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: /Stop Website/i })).not.toBeInTheDocument();
    });
  });
});
