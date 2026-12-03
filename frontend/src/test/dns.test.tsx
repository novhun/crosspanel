import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DnsWorkspace } from "@/components/cp/DnsWorkspace";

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

describe("DnsWorkspace", () => {
  it("renders Cloud DNS zones and allows creating a Cloud DNS record", () => {
    render(<DnsWorkspace />);
    expect(screen.getByText("DNS Manager")).toBeInTheDocument();
    expect(screen.getByText("crosspanel.dev")).toBeInTheDocument();
    expect(screen.getAllByText("api.crosspanel.dev").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: /Add Cloud Record/i }));
    fireEvent.change(screen.getByLabelText("Cloud DNS record name"), {
      target: { value: "blog.crosspanel.dev" },
    });
    fireEvent.change(screen.getByLabelText("Cloud DNS record content"), {
      target: { value: "198.51.100.42" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Record" }));

    expect(screen.getByText("blog.crosspanel.dev")).toBeInTheDocument();
    expect(screen.getByText("198.51.100.42")).toBeInTheDocument();
  });

  it("displays aggregated panel and local domains and allows adding local DNS records", () => {
    render(<DnsWorkspace />);

    fireEvent.click(screen.getByRole("tab", { name: /All Panel & Local Domains/i }));
    expect(screen.getByText("korktok-dashboard.localhost")).toBeInTheDocument();
    expect(screen.getAllByText("app.crosspanel.dev").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("tab", { name: /Local DNS & Hosts/i }));
    fireEvent.click(screen.getAllByRole("button", { name: "Add Local Record" })[0]!);
    fireEvent.change(screen.getByLabelText("Local DNS hostname"), {
      target: { value: "studio.localhost" },
    });
    fireEvent.change(screen.getByLabelText("Local DNS content"), {
      target: { value: "127.0.0.1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Local Record" }));

    expect(screen.getAllByText("studio.localhost").length).toBeGreaterThanOrEqual(2);
  });

  it("runs live DNS lookup preview", () => {
    render(<DnsWorkspace />);
    fireEvent.click(screen.getByRole("tab", { name: /DNS Lookup/i }));
    fireEvent.change(screen.getByLabelText("Lookup domain"), {
      target: { value: "api.crosspanel.dev" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run Lookup" }));

    expect(screen.getByText(/ANSWER SECTION/i)).toBeInTheDocument();
    expect(screen.getByText(/api\.crosspanel\.dev\./i)).toBeInTheDocument();
  });

  it("switches to Full Account DNS view showing zones, DNSSEC, records, tunnels, and BIND export", () => {
    render(<DnsWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /View Full Account DNS/i }));
    expect(screen.getByText(/Full Account DNS · Cloudflare API v4/i)).toBeInTheDocument();
    expect(screen.getByText("DNSSEC: active")).toBeInTheDocument();
    expect(screen.getByText(/All DNS Records Across Account/i)).toBeInTheDocument();
    expect(screen.getByText(/Cloudflare Tunnel Public Hostnames/i)).toBeInTheDocument();
    expect(screen.getByText("CNAME Linked")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Export BIND/i }));
    expect(screen.getByText(/\$ORIGIN crosspanel\.dev\./i)).toBeInTheDocument();
  });
});
