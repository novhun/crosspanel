import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DockerWorkspace } from "@/components/cp/DockerWorkspace";
import { dockerApi } from "@/api/docker.api";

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

function mockBaseDockerApis(statusOverride: Record<string, unknown>) {
  vi.spyOn(dockerApi, "getStatus").mockResolvedValue({
    is_installed: false,
    is_running: false,
    os_type: "darwin",
    install_command: "brew install --cask docker",
    version: "Not installed",
    api_version: "N/A",
    go_version: "N/A",
    storage_driver: "overlayfs",
    cgroup_driver: "cgroupfs",
    cgroup_version: "2",
    root_dir: "/var/lib/docker",
    containers_total: 0,
    containers_running: 0,
    containers_paused: 0,
    containers_stopped: 0,
    images_count: 0,
    volumes_count: 0,
    networks_count: 0,
    ...statusOverride,
  });
  vi.spyOn(dockerApi, "getContainers").mockResolvedValue([]);
  vi.spyOn(dockerApi, "getImages").mockResolvedValue([]);
  vi.spyOn(dockerApi, "getVolumes").mockResolvedValue([]);
  vi.spyOn(dockerApi, "getNetworks").mockResolvedValue([]);
  vi.spyOn(dockerApi, "getSettings").mockResolvedValue(null as any);
  vi.spyOn(dockerApi, "getComposeStacks").mockResolvedValue([]);
  vi.spyOn(dockerApi, "getRepositories").mockResolvedValue([]);
}

describe("DockerWorkspace install & offline controls", () => {
  it("shows Install Docker buttons and triggers install when Docker is not installed", async () => {
    mockBaseDockerApis({ is_installed: false, is_running: false });
    const installSpy = vi.spyOn(dockerApi, "installDocker").mockResolvedValue({
      success: true,
      installed: true,
      message: "Docker installed cleanly.",
    });

    render(<DockerWorkspace />);
    await waitFor(() => {
      expect(screen.getByText("Docker Engine is not installed on this host")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /Install Docker Now/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Install Docker Now/i }));
    await waitFor(() => {
      expect(installSpy).toHaveBeenCalledTimes(1);
    });
  });

  it("shows Start Docker, Update Docker, and Reinstall when Docker is installed but not running", async () => {
    mockBaseDockerApis({ is_installed: true, is_running: false, version: "27.3.1" });
    const upgradeSpy = vi.spyOn(dockerApi, "upgradeDocker").mockResolvedValue({
      success: true,
      message: "Docker Engine upgraded cleanly.",
    });

    render(<DockerWorkspace />);
    await waitFor(() => {
      expect(screen.getByText("Docker Engine is installed but not running")).toBeInTheDocument();
    });
    expect(screen.getAllByRole("button", { name: /Start Docker/i }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: /Update Docker/i }).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Reinstall/i })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: /Update Docker/i })[0]!);
    await waitFor(() => {
      expect(upgradeSpy).toHaveBeenCalledTimes(1);
    });
  });

  it("hides the offline banner and shows live status + Update button when Docker is running", async () => {
    mockBaseDockerApis({ is_installed: true, is_running: true, version: "27.3.1" });
    render(<DockerWorkspace />);
    await waitFor(() => {
      expect(screen.getByText(/Docker Live \(v27\.3\.1\)/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/Docker Engine is not installed/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Docker Engine is installed but not running/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Update$/i })).toBeInTheDocument();
  });
});
