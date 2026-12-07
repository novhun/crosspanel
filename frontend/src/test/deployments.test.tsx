import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectSettingsWorkspace } from "@/components/cp/ProjectSettingsWorkspace";
import { GitProvidersPanel } from "@/components/cp/GitProvidersPanel";
import { WebsiteEnvironment } from "@/components/cp/WebsiteProjectTools";
import { demoProjects } from "@/components/cp/deploy-data";
import type { GitConnectionItem, GitOAuthProviderConfig } from "@/types/deploy.types";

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

  it("renders detected framework logo and badge in ProjectSettingsWorkspace header", () => {
    const springProject = {
      ...demoProjects[0]!,
      id: 101,
      name: "test-spring-boot-api",
      runtime: "Java",
      version: "21.0.13",
      framework: "spring",
      frameworkName: "Spring Boot (Maven)",
      frameworkIcon: "spring",
    };
    render(<ProjectSettingsWorkspace project={springProject} liveMode />);
    expect(screen.getByText("Spring Boot (Maven)")).toBeInTheDocument();
    expect(screen.getByAltText("Spring Boot (Maven) logo")).toHaveAttribute(
      "src",
      "https://skillicons.dev/icons?i=spring"
    );
  });
});

describe("GitProvidersPanel GitHub & GitLab Login", () => {
  const githubCfg: GitOAuthProviderConfig = {
    provider: "github",
    configured: false,
    client_id: "",
    has_client_secret: false,
    client_secret_masked: "",
    base_url: "https://github.com",
    api_url: "https://api.github.com",
  };
  const gitlabCfg: GitOAuthProviderConfig = {
    provider: "gitlab",
    configured: true,
    client_id: "gl-cid-123",
    has_client_secret: true,
    client_secret_masked: "glcs••••9876",
    base_url: "https://gitlab.com",
    api_url: "https://gitlab.com/api/v4",
  };
  const sampleConn: GitConnectionItem = {
    id: 7,
    provider: "github",
    account_login: "octocat",
    display_name: "The Octocat",
    avatar_url: "",
    email: "octocat@github.com",
    base_url: "https://api.github.com",
    web_url: "https://github.com",
    auth_method: "pat",
    masked_token: "ghp_••••abcd",
    scopes: "repo, read:user",
    status: "connected",
    last_error: "",
    created_at: null,
    updated_at: null,
  };

  it("renders GitHub & GitLab login controls, OAuth callback URL, connected account, and Browse Repos action", () => {
    const onSelectAccount = vi.fn();
    render(
      <GitProvidersPanel
        connections={[sampleConn]}
        oauth={{ github: githubCfg, gitlab: gitlabCfg }}
        cloudImportable={1}
        isTestMode
        onRefresh={vi.fn()}
        onSelectAccount={onSelectAccount}
      />
    );

    expect(screen.getByText("GitHub Login & Hosting")).toBeInTheDocument();
    expect(screen.getByText("GitLab Login & Hosting")).toBeInTheDocument();
    expect(screen.getByText("@octocat")).toBeInTheDocument();
    expect(screen.getByText(/Import from Cloud Connect/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Login with GitHub/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Login with GitLab/i })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: /OAuth App Setup/i })[0]!);
    expect(screen.getByText(/\/api\/deploy\/git-providers\/oauth\/callback\/github/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Browse Repos/i }));
    expect(onSelectAccount).toHaveBeenCalledWith(sampleConn);
  });

  it("supports C# (.NET) defaults in ProjectSettingsWorkspace", () => {
    const dotnetProject = {
      ...demoProjects[0]!,
      id: 99,
      name: "dotnet-api",
      runtime: "C# (.NET)",
      version: "8.0",
    };
    render(<ProjectSettingsWorkspace project={dotnetProject} liveMode />);
    fireEvent.click(screen.getByRole("button", { name: /Build & Deploy/i }));
    expect(screen.getByDisplayValue("dotnet restore")).toBeInTheDocument();
    expect(screen.getByDisplayValue("dotnet publish -c Release -o ./out")).toBeInTheDocument();
  });

  it("supports Flutter Web defaults in ProjectSettingsWorkspace", () => {
    const flutterProject = {
      ...demoProjects[0]!,
      id: 100,
      name: "flutter-shop",
      runtime: "Flutter Web",
      version: "stable",
    };
    render(<ProjectSettingsWorkspace project={flutterProject} liveMode />);
    fireEvent.click(screen.getByRole("button", { name: /Build & Deploy/i }));
    expect(screen.getByDisplayValue("flutter pub get")).toBeInTheDocument();
    expect(screen.getByDisplayValue("flutter build web --release")).toBeInTheDocument();
    expect(screen.getByDisplayValue("build/web")).toBeInTheDocument();
  });

  it("toggles and edits per-project .env in WebsiteEnvironment", () => {
    const onChange = vi.fn();
    render(
      <WebsiteEnvironment
        sourceApp="shop-frontend"
        value={{ envEnabled: true, envContent: "APP_KEY=abc\nPORT=3000", database: "None" }}
        onChange={onChange}
      />
    );
    const box = screen.getByLabelText("Environment file");
    expect(box).toHaveValue("APP_KEY=abc\nPORT=3000");
    fireEvent.change(box, { target: { value: "APP_KEY=xyz\nPORT=3000" } });
    expect(onChange).toHaveBeenCalledWith({
      envEnabled: true,
      envContent: "APP_KEY=xyz\nPORT=3000",
      database: "None",
    });
  });
});
