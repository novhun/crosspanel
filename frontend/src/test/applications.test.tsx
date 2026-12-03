import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { toast } from "sonner";
import { ApplicationsWorkspace } from "@/components/cp/ApplicationsWorkspace";

const { toastMock } = vi.hoisted(() => ({
  toastMock: Object.assign(vi.fn(), { success: vi.fn(), info: vi.fn(), error: vi.fn(), warning: vi.fn() }),
}));
vi.mock("sonner", () => ({ toast: toastMock }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Applications previews", () => {
  it("intersects application search with category selection", () => {
    render(<ApplicationsWorkspace />);
    fireEvent.change(screen.getByLabelText("Application category"), { target: { value: "Python" } });
    fireEvent.change(screen.getByLabelText("Search applications"), { target: { value: "fast" } });
    expect(screen.getByRole("heading", { name: "FastAPI" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Django" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "WordPress" })).not.toBeInTheDocument();
  });
  it("retains stopped preview state across tab navigation", () => {
    render(<ApplicationsWorkspace />);
    fireEvent.click(screen.getByRole("tab", { name: /Installed/ }));
    fireEvent.click(screen.getByRole("button", { name: "Stop wordpress-site" }));
    fireEvent.click(screen.getByRole("tab", { name: "App Library" }));
    fireEvent.click(screen.getByRole("tab", { name: /Installed/ }));
    expect(screen.getByRole("button", { name: "Start wordpress-site" })).toBeInTheDocument();
    expect(toast).toHaveBeenCalledWith("Demo stop: wordpress-site", expect.any(Object));
  });
  it("submits a source as a preview without calling fetch", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<ApplicationsWorkspace />);
    fireEvent.click(screen.getByRole("tab", { name: "Custom Sources" }));
    fireEvent.change(screen.getByLabelText("Custom source"), { target: { value: "nginx:alpine" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview deployment" }));
    expect(toast).toHaveBeenCalledWith("Demo source deployment from Docker Hub", expect.any(Object));
    expect(fetchSpy).not.toHaveBeenCalled();
    fetchSpy.mockRestore();
  });
  it("lists All-OS badge and expanded cross-platform applications", () => {
    render(<ApplicationsWorkspace />);
    expect(screen.getByText(/All OS: Linux · macOS · Windows/i)).toBeInTheDocument();
    expect(screen.getByText("51 applications")).toBeInTheDocument();
    for (const name of [".NET SDK (C#)", "Caddy", "Grafana", "Portainer", "n8n"]) {
      expect(screen.getByText(name)).toBeInTheDocument();
    }
    fireEvent.change(screen.getByLabelText("Application category"), { target: { value: "Monitoring" } });
    expect(screen.getByRole("heading", { name: "Grafana" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Prometheus" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Uptime Kuma" })).toBeInTheDocument();
  });
});