import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CloudWorkspace } from "@/components/cp/CloudWorkspace";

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

describe("CloudWorkspace", () => {
  it("renders real logos for cloud providers like Applications", () => {
    render(<CloudWorkspace />);
    expect(screen.getByAltText("Remote CrossPanel Node logo")).toHaveAttribute("src", "/icon.png");
    expect(screen.getByAltText("Cloudflare API v4 logo")).toHaveAttribute(
      "src",
      "https://skillicons.dev/icons?i=cloudflare"
    );
    expect(screen.getByAltText("DigitalOcean API v2 logo")).toHaveAttribute(
      "src",
      "https://cdn.simpleicons.org/digitalocean/0080FF"
    );
  });

  it("filters provider presets by category and search", () => {
    render(<CloudWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "DNS & Edge" }));
    expect(screen.getByText("Cloudflare API v4")).toBeInTheDocument();
    expect(screen.queryByText("DigitalOcean API v2")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "All Providers" }));
    fireEvent.change(screen.getByPlaceholderText("Search providers..."), { target: { value: "hetzner" } });
    expect(screen.getByText("Hetzner Cloud API")).toBeInTheDocument();
    expect(screen.queryByText("Cloudflare API v4")).not.toBeInTheDocument();
  });

  it("bridges a Panel Control command into the Webhook builder", () => {
    render(<CloudWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "Panel Control" }));
    fireEvent.click(screen.getByRole("button", { name: /Databases & Backups/i }));
    fireEvent.click(screen.getByRole("button", { name: "backup" }));
    fireEvent.change(screen.getByPlaceholderText("Enter name, domain, or ID"), {
      target: { value: "app_prod" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save as Inbound Webhook/i }));

    expect(screen.getByPlaceholderText("Restart Nginx After Deploy")).toHaveValue(
      "Databases & Backups: backup app_prod"
    );
    expect(screen.getByPlaceholderText("nginx, wordpress-native.localhost, or db name")).toHaveValue("app_prod");
  });

  it("loads provider sample endpoint into the API Console", () => {
    render(<CloudWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: "API Console" }));
    fireEvent.click(screen.getByRole("button", { name: /Services List/i }));
    expect(screen.getByLabelText("Endpoint path")).toHaveValue("/service/list");
    expect(screen.getByLabelText("HTTP method")).toHaveValue("GET");
  });

  it("shows Cloudflare Account ID input and Bearer auth when adding Cloudflare API v4", () => {
    render(<CloudWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /Cloudflare API v4/i }));
    expect(screen.getByText("Cloudflare Account ID")).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/32-char hex Account ID/i)).toBeInTheDocument();
  });

  it("shows Remote CrossPanel Node sign-in form and warns when a URL is entered as API token", () => {
    render(<CloudWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /Remote CrossPanel Node/i }));
    expect(screen.getByText("Sign in to Remote CrossPanel Node")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign in & Fetch Token/i })).toBeInTheDocument();

    const tokenInput = screen.getByPlaceholderText(/JWT Bearer token or CrossPanel X-API-Key/i);
    fireEvent.change(tokenInput, { target: { value: "http://159.223.42.78:8000/" } });
    expect(screen.getByText(/This looks like a URL, not an API token/i)).toBeInTheDocument();
  });
});
