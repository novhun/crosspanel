import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TunnelsWorkspace } from "@/components/cp/TunnelsWorkspace";
import { initialTunnels, tunnelDefaults, validateTunnel } from "@/components/cp/tunnel-data";
vi.mock("sonner", () => ({ toast: vi.fn() }));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
describe("Tunnel previews", () => {
  it.each(["0", "65536", "1.5"])("rejects invalid port %s", (port) => expect(validateTunnel({ ...tunnelDefaults, domain: "test.example.com", port }, [])).toBe("Local port must be between 1 and 65535."));
  it.each(["0", "601"])("rejects invalid timeout %s", (timeout) => expect(validateTunnel({ ...tunnelDefaults, domain: "test.example.com", timeout }, [])).toBe("Timeout must be between 1 and 600 seconds."));
  it("rejects duplicate hostnames case-insensitively", () => expect(validateTunnel({ ...tunnelDefaults, domain: "APP.CROSSPANEL.DEV" }, initialTunnels)).toBe("This domain already has a tunnel."));
  it("rejects a URL as the local host", () => expect(validateTunnel({ ...tunnelDefaults, domain: "test.example.com", host: "https://user:pass@host/" }, [])).toBe("Enter a hostname or IP address without a URL or path."));
  it("keeps edits isolated and resets status on provider change without network calls", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<TunnelsWorkspace />);
    const card = within(screen.getByRole("article", { name: "app.crosspanel.dev tunnel" }));
    fireEvent.click(card.getByRole("button", { name: "Configure" }));
    fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "Ngrok" } });
    fireEvent.change(screen.getByLabelText("Local port"), { target: { value: "8080" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    expect(card.getByRole("button", { name: "Start" })).toBeDisabled();
    expect(screen.getByRole("article", { name: "app.crosspanel.dev tunnel" })).toHaveTextContent("localhost:8080");
    expect(screen.getByRole("article", { name: "api.crosspanel.dev tunnel" })).toHaveTextContent("localhost:3000");
    expect(fetchSpy).not.toHaveBeenCalled();
  });
  it("combines provider and status filters", () => {
    render(<TunnelsWorkspace />);
    fireEvent.change(screen.getByLabelText("Tunnel provider filter"), { target: { value: "Ngrok" } });
    fireEvent.change(screen.getByLabelText("Tunnel status filter"), { target: { value: "Offline" } });
    expect(screen.getAllByRole("article")).toHaveLength(1);
  });
  it("switches between Auto Cloud Connect and Manual Connect modes in modal", () => {
    render(<TunnelsWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "New Tunnel" }));

    const modeGroup = within(screen.getByRole("group", { name: "Connection option" }));
    const autoBtn = modeGroup.getByRole("button", { name: /Auto \(API Cloud Connect\)/i });
    const manualBtn = modeGroup.getByRole("button", { name: /Manual Connect/i });
    expect(manualBtn).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(autoBtn);
    expect(autoBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Cloud Connect profile")).toBeInTheDocument();

    fireEvent.click(manualBtn);
    expect(manualBtn).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: /Manual Connector Token/i }));
    fireEvent.change(screen.getByLabelText("Manual connector token"), { target: { value: "eyJ-test-token-123" } });
    fireEvent.change(screen.getByLabelText("Public domain"), { target: { value: "manual.crosspanel.dev" } });
    fireEvent.click(screen.getByRole("button", { name: "Create & Connect" }));

    expect(screen.getByRole("article", { name: "manual.crosspanel.dev tunnel" })).toHaveTextContent("Manual · Token");
  });
  it("filters tunnels by Auto Cloud vs Manual connection mode", () => {
    render(<TunnelsWorkspace />);
    fireEvent.change(screen.getByLabelText("Tunnel connection mode filter"), { target: { value: "auto_cloud" } });
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getByRole("article", { name: "app.crosspanel.dev tunnel" })).toBeInTheDocument();
  });
  it("creates an FRP Client tunnel cleanly in Manual mode", () => {
    render(<TunnelsWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "New Tunnel" }));
    fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "FRP" } });
    fireEvent.change(screen.getByLabelText("FRP Server address"), { target: { value: "frp.example.com" } });
    fireEvent.change(screen.getByLabelText("FRP Server port"), { target: { value: "7000" } });
    fireEvent.change(screen.getByLabelText("FRP Proxy protocol"), { target: { value: "tcp" } });
    fireEvent.change(screen.getByLabelText("FRP Remote port"), { target: { value: "6022" } });
    fireEvent.change(screen.getByLabelText("Tunnel name"), { target: { value: "ssh-frp" } });
    fireEvent.click(screen.getByRole("button", { name: "Create & Connect" }));
    expect(screen.getByRole("article", { name: "tcp://frp.example.com:6022 tunnel" })).toHaveTextContent("FRP");
  });
  it("switches to FRP Manager (Admin & Client) tab and adds an FRP Admin server", () => {
    render(<TunnelsWorkspace />);
    const frpTab = screen.getByRole("tab", { name: /FRP Manager/i });
    fireEvent.mouseDown(frpTab, { button: 0, ctrlKey: false });
    fireEvent.click(frpTab);
    expect(screen.getByText(/Primary Local frps/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Host Local frps Server/i }));
    fireEvent.change(screen.getByLabelText("FRP Admin name"), { target: { value: "Edge EU frps" } });
    fireEvent.change(screen.getByLabelText("FRP Bind port"), { target: { value: "7100" } });
    fireEvent.click(screen.getByRole("button", { name: /Create & Start frps/i }));
    expect(screen.getByRole("article", { name: "Edge EU frps frp admin" })).toHaveTextContent("Bind 0.0.0.0:7100");
  });
});