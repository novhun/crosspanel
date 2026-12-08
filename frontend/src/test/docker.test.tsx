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
  vi.spyOn(dockerApi, "getMounts").mockResolvedValue([]);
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

  it("lists Docker storage volumes and container mounts in the Volume tab", async () => {
    mockBaseDockerApis({ is_installed: true, is_running: true, version: "27.3.1", volumes_count: 1 });
    vi.spyOn(dockerApi, "getVolumes").mockResolvedValue([
      {
        Name: "pg_data_vol",
        Driver: "local",
        Mountpoint: "/var/lib/docker/volumes/pg_data_vol/_data",
        Containers: ["postgres-db"],
      },
    ]);
    vi.spyOn(dockerApi, "getMounts").mockResolvedValue([
      {
        Container: "custom-stack-web-1",
        Type: "bind",
        Source: "/srv/site",
        Destination: "/usr/share/nginx/html",
        RW: true,
      },
    ]);

    render(<DockerWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /^Volume$/i }));
    await waitFor(() => {
      expect(screen.getByText("pg_data_vol")).toBeInTheDocument();
    });
    expect(screen.getByText("postgres-db")).toBeInTheDocument();
    expect(screen.getByText("/srv/site")).toBeInTheDocument();
  });

  it("opens interactive terminal modal for a running container", async () => {
    mockBaseDockerApis({ is_installed: true, is_running: true, version: "27.3.1", containers_total: 1, containers_running: 1 });
    vi.spyOn(dockerApi, "getContainers").mockResolvedValue([
      {
        ID: "e9063e4a0657",
        Names: "custom-stack-web-1",
        Image: "nginx:alpine",
        State: "running",
        Status: "Up 10 minutes",
        Ports: "0.0.0.0:8080->80/tcp",
      },
    ]);

    render(<DockerWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /^Container$/i }));
    await waitFor(() => {
      expect(screen.getByText("custom-stack-web-1")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTitle("Open Container Terminal"));
    await waitFor(() => {
      expect(screen.getByText(/Container Terminal · custom-stack-web-1/i)).toBeInTheDocument();
    });
    expect(screen.getByLabelText("Container shell")).toBeInTheDocument();
  });

  it("opens Configure (.env) modal for 1-Click Docker Templates and submits custom env & config", async () => {
    mockBaseDockerApis({ is_installed: true, is_running: true, version: "27.3.1" });
    const deploySpy = vi.spyOn(dockerApi, "deployTemplate").mockResolvedValue({
      success: true,
      message: "Container my_pg deployed successfully on port 5433.",
    });

    render(<DockerWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /^One-Click Install$/i }));
    await waitFor(() => {
      expect(screen.getByText("1-Click Docker Templates")).toBeInTheDocument();
    });

    const configureBtns = screen.getAllByRole("button", { name: /Configure \(\.env\)/i });
    fireEvent.click(configureBtns[3]!); // PostgreSQL card
    await waitFor(() => {
      expect(screen.getByText(/Configure & Deploy · PostgreSQL/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Template stack name"), { target: { value: "my_pg" } });
    fireEvent.change(screen.getByLabelText("Template host port"), { target: { value: "5433" } });
    fireEvent.click(screen.getByRole("button", { name: /Raw \.env/i }));
    fireEvent.change(screen.getByLabelText("Template raw .env"), {
      target: { value: "POSTGRES_USER=admin\nPOSTGRES_PASSWORD=supersecret\nPOSTGRES_DB=prod_db\nCUSTOM_FLAG=true" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Launch Container/i }));

    await waitFor(() => {
      expect(deploySpy).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "my_pg",
          template: "postgres",
          port: 5433,
          restart_policy: "always",
          env: expect.objectContaining({
            POSTGRES_USER: "admin",
            POSTGRES_PASSWORD: "supersecret",
            POSTGRES_DB: "prod_db",
            CUSTOM_FLAG: "true",
          }),
        })
      );
    });
  });
});
