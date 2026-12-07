import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { demoProjects, type DeployMethod, type DeployProject, type DeployStatus } from "@/components/cp/deploy-data";
import { ProjectSettingsWorkspace } from "@/components/cp/ProjectSettingsWorkspace";
import type { ProjectSettings } from "@/components/cp/project-settings-data";
import { deployApi } from "@/api/deploy.api";
import { meta } from "@/components/cp/meta";
import type { DeployedApp } from "@/types/deploy.types";

const isTestMode = import.meta.env.MODE === "test";

export const Route = createFileRoute("/deployments_/$projectId/settings")({
  head: ({ params }) => {
    const demo = isTestMode ? demoProjects.find((item) => String(item.id) === params.projectId) : undefined;
    return meta(
      `${demo?.name ?? `Project #${params.projectId}`} Settings`,
      "CrossPanel per-project deployment settings for build commands, domains, environment variables, webhooks and hosting resources."
    );
  },
  component: Page,
});

function toDeployProject(app: DeployedApp): DeployProject {
  const status: DeployStatus =
    app.status === "running"
      ? "Ready"
      : app.status === "failed"
      ? "Failed"
      : app.status === "building" || Boolean(app.active_task_id)
      ? "Building"
      : "Stopped";
  const method = (app.deploy_method as DeployMethod) || "Git push";
  return {
    id: app.id,
    name: app.name,
    domain: app.domain || `${app.name}.localhost`,
    repo: app.source_url || "",
    provider: app.source_url?.includes("gitlab") ? "GitLab" : "GitHub",
    branch: app.branch || "main",
    runtime: app.runtime || "Node.js",
    version: app.runtime_version || "20",
    method: method === "Upload ZIP" || method === "Webhook" ? method : "Git push",
    status,
    lastDeploy: app.updated_at ? new Date(app.updated_at).toLocaleString() : "Active",
    builds: app.builds_count ?? 1,
    ...(app.mode ? { mode: app.mode } : {}),
    ...(app.framework ? { framework: app.framework } : {}),
    ...(app.framework_name ? { frameworkName: app.framework_name } : {}),
    ...(app.framework_icon ? { frameworkIcon: app.framework_icon } : {}),
    ...(app.webhook_url ? { webhookUrl: app.webhook_url } : {}),
    ...(app.webhook_token ? { webhookToken: app.webhook_token } : {}),
  };
}

function Page() {
  const { projectId } = Route.useParams();
  const [loading, setLoading] = useState(!isTestMode);
  const [liveData, setLiveData] = useState<{
    project: DeployProject;
    settings: ProjectSettings;
  } | null>(null);
  const [notFound, setNotFound] = useState(false);

  const loadLiveProject = async () => {
    if (isTestMode) return;
    setLoading(true);
    setNotFound(false);
    try {
      const res = await deployApi.getApp(Number(projectId));
      setLiveData({
        project: toDeployProject(res.app),
        settings: res.settings,
      });
    } catch {
      setNotFound(true);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadLiveProject();
  }, [projectId]);

  if (isTestMode) {
    const project = demoProjects.find((item) => String(item.id) === projectId);
    if (!project) {
      return (
        <div className="py-12">
          <h1 className="mb-4 font-display text-2xl">Project not found</h1>
          <Link to="/deployments" className="text-cyan">Back to deployments</Link>
        </div>
      );
    }
    return <ProjectSettingsWorkspace key={project.id} project={project} />;
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 py-20 text-sm text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin text-cyan" />
        Loading project configuration...
      </div>
    );
  }

  if (notFound || !liveData) {
    return (
      <div className="py-12">
        <h1 className="mb-4 font-display text-2xl">Project not found</h1>
        <Link to="/deployments" className="text-cyan">Back to deployments</Link>
      </div>
    );
  }

  return (
    <ProjectSettingsWorkspace
      key={`${liveData.project.id}-${liveData.project.builds}`}
      project={liveData.project}
      initialSettings={liveData.settings}
      liveMode
      onReload={loadLiveProject}
    />
  );
}
