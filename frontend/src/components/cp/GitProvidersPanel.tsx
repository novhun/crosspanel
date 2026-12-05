import { useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  CloudDownload,
  Copy,
  ExternalLink,
  FolderGit2,
  KeyRound,
  Loader2,
  LogIn,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { deployApi } from "@/api/deploy.api";
import type {
  GitConnectionItem,
  GitOAuthProviderConfig,
  GitProviderName,
} from "@/types/deploy.types";
import { Btn, Panel, Pill, inputCls } from "./ui";
import { SkillIcon } from "./SkillIcon";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { confirmAction } from "./ConfirmActionDialog";

interface GitProvidersPanelProps {
  connections: GitConnectionItem[];
  oauth: {
    github: GitOAuthProviderConfig;
    gitlab: GitOAuthProviderConfig;
  };
  cloudImportable?: number;
  isTestMode?: boolean;
  onRefresh: () => void;
  onSelectAccount?: (conn: GitConnectionItem) => void;
}

const PROVIDER_META: Record<
  GitProviderName,
  {
    label: string;
    skillKey: string;
    tokenGenerateUrl: string;
    tokenPlaceholder: string;
    defaultHost: string;
    oauthHelpUrl: string;
    scopeNote: string;
  }
> = {
  github: {
    label: "GitHub",
    skillKey: "github",
    tokenGenerateUrl:
      "https://github.com/settings/tokens/new?scopes=repo,read:user,user:email&description=CrossPanel+Deploy",
    tokenPlaceholder: "ghp_... or github_pat_...",
    defaultHost: "https://github.com",
    oauthHelpUrl: "https://github.com/settings/developers",
    scopeNote: "Required scopes: repo, read:user, user:email (allows private repos & branch listing)",
  },
  gitlab: {
    label: "GitLab",
    skillKey: "gitlab",
    tokenGenerateUrl:
      "https://gitlab.com/-/user_settings/personal_access_tokens?name=CrossPanel+Deploy&scopes=api,read_user,read_repository",
    tokenPlaceholder: "glpat-...",
    defaultHost: "https://gitlab.com",
    oauthHelpUrl: "https://gitlab.com/-/user_settings/applications",
    scopeNote: "Required scopes: api, read_user, read_repository (supports gitlab.com or self-hosted GitLab)",
  },
};

export function GitProvidersPanel({
  connections,
  oauth,
  cloudImportable = 0,
  isTestMode = false,
  onRefresh,
  onSelectAccount,
}: GitProvidersPanelProps) {
  const [tokens, setTokens] = useState<Record<GitProviderName, string>>({ github: "", gitlab: "" });
  const [customHosts, setCustomHosts] = useState<Record<GitProviderName, string>>({
    github: oauth.github.base_url || "https://github.com",
    gitlab: oauth.gitlab.base_url || "https://gitlab.com",
  });
  const [showOAuthSetup, setShowOAuthSetup] = useState<Record<GitProviderName, boolean>>({
    github: false,
    gitlab: false,
  });
  const [oauthClientIds, setOauthClientIds] = useState<Record<GitProviderName, string>>({
    github: oauth.github.client_id || "",
    gitlab: oauth.gitlab.client_id || "",
  });
  const [oauthSecrets, setOauthSecrets] = useState<Record<GitProviderName, string>>({
    github: "",
    gitlab: "",
  });
  const [busyKey, setBusyKey] = useState<string | null>(null);

  useEffect(() => {
    setOauthClientIds({
      github: oauth.github.client_id || "",
      gitlab: oauth.gitlab.client_id || "",
    });
    setCustomHosts((prev) => ({
      github: prev.github || oauth.github.base_url || "https://github.com",
      gitlab: prev.gitlab || oauth.gitlab.base_url || "https://gitlab.com",
    }));
  }, [oauth]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data as {
        type?: string;
        success?: boolean;
        provider?: string;
        connection?: GitConnectionItem;
        error?: string;
      } | null;
      if (!data || data.type !== "crosspanel-git-oauth") return;
      if (data.success && data.connection) {
        toast.success(
          `Signed in to ${data.connection.provider === "gitlab" ? "GitLab" : "GitHub"} as @${data.connection.account_login}`
        );
        onRefresh();
      } else {
        toast.error(data.error || "Git OAuth login failed");
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [onRefresh]);

  const originUrl = typeof window !== "undefined" ? window.location.origin : "http://localhost:5173";

  async function handleOAuthLogin(provider: GitProviderName) {
    const cfg = oauth[provider];
    if (!cfg.configured) {
      setShowOAuthSetup((prev) => ({ ...prev, [provider]: true }));
      toast.info(`Add your ${PROVIDER_META[provider].label} OAuth Client ID & Secret below, or sign in instantly with an Access Token.`);
      return;
    }
    if (isTestMode) {
      toast.info(`OAuth login (${provider})`);
      return;
    }
    setBusyKey(`oauth:${provider}`);
    try {
      const hostVal = customHosts[provider].trim();
      const res = await deployApi.startGitOAuth({
        provider,
        redirect_origin: originUrl,
        ...(hostVal && hostVal !== PROVIDER_META[provider].defaultHost ? { base_url: hostVal } : {}),
      });
      const popup = window.open(
        res.authorize_url,
        `crosspanel_oauth_${provider}`,
        "width=620,height=740,menubar=no,toolbar=no"
      );
      if (!popup) {
        toast.error("Popup blocked by browser. Please allow popups for CrossPanel OAuth login.");
      }
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || `Failed to start ${provider} OAuth`);
    } finally {
      setBusyKey(null);
    }
  }

  async function handleSaveOAuthConfig(e: FormEvent, provider: GitProviderName) {
    e.preventDefault();
    const cid = oauthClientIds[provider].trim();
    const sec = oauthSecrets[provider].trim();
    const hostVal = customHosts[provider].trim();
    if (!cid) {
      toast.error("OAuth Client ID is required");
      return;
    }
    if (isTestMode) {
      toast.success(`Saved ${provider} OAuth settings`);
      return;
    }
    setBusyKey(`save-oauth:${provider}`);
    try {
      const res = await deployApi.updateGitOAuthConfig({
        provider,
        client_id: cid,
        ...(sec ? { client_secret: sec } : {}),
        ...(hostVal ? { base_url: hostVal } : {}),
      });
      toast.success(res.message);
      setOauthSecrets((prev) => ({ ...prev, [provider]: "" }));
      setShowOAuthSetup((prev) => ({ ...prev, [provider]: false }));
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to save OAuth configuration");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleTokenConnect(e: FormEvent, provider: GitProviderName) {
    e.preventDefault();
    const tok = tokens[provider].trim();
    const hostVal = customHosts[provider].trim();
    if (!tok) {
      toast.error(`Enter a ${PROVIDER_META[provider].label} Personal Access Token`);
      return;
    }
    if (isTestMode) {
      toast.success(`Connected ${provider}`);
      return;
    }
    setBusyKey(`connect:${provider}`);
    try {
      const res = await deployApi.connectGitProvider({
        provider,
        token: tok,
        ...(hostVal && hostVal !== PROVIDER_META[provider].defaultHost ? { base_url: hostVal } : {}),
      });
      toast.success(res.message);
      setTokens((prev) => ({ ...prev, [provider]: "" }));
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || `Failed to verify ${provider} token`);
    } finally {
      setBusyKey(null);
    }
  }

  async function handleImportCloud() {
    if (isTestMode) return;
    setBusyKey("import-cloud");
    try {
      const res = await deployApi.importGitFromCloud();
      toast.success(res.message);
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Import from Cloud Connect failed");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleVerify(conn: GitConnectionItem) {
    if (isTestMode) return;
    setBusyKey(`verify:${conn.id}`);
    try {
      const res = await deployApi.verifyGitProvider(conn.id);
      toast.success(`Verified @${res.connection.account_login}`);
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Verification failed");
      onRefresh();
    } finally {
      setBusyKey(null);
    }
  }

  async function handleDisconnect(conn: GitConnectionItem) {
    const providerLabel = conn.provider === "gitlab" ? "GitLab" : "GitHub";
    const confirmed = await confirmAction({
      title: `Disconnect ${providerLabel} Account @${conn.account_login}?`,
      description: `Confirm disconnecting ${providerLabel} account @${conn.account_login} from CrossPanel Deployments.`,
      target: `${providerLabel} · @${conn.account_login}`,
      category: "Credential Disconnection",
      impact: "Private repositories linked to this account will no longer be able to pull updates or auto-deploy until reconnected.",
      tone: "danger",
      confirmLabel: "Yes, Disconnect Account",
    });
    if (!confirmed) return;
    if (isTestMode) return;
    setBusyKey(`disconnect:${conn.id}`);
    try {
      const res = await deployApi.disconnectGitProvider(conn.id);
      toast.success(res.message || `Disconnected ${providerLabel} account @${conn.account_login}.`);
      onRefresh();
    } catch (err: any) {
      toast.error((err?.detail as any)?.detail || err?.message || "Failed to disconnect account.");
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <div className="space-y-5">
      {cloudImportable > 0 && (
        <div className="glass flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-cyan/30 bg-cyan/5 p-4">
          <div className="flex items-center gap-3">
            <CloudDownload className="h-5 w-5 text-cyan" />
            <div>
              <p className="text-sm font-semibold">
                {cloudImportable} GitHub/GitLab profile{cloudImportable > 1 ? "s" : ""} found in Cloud Connect
              </p>
              <p className="text-xs text-muted-foreground">
                Reuse your saved Cloud Hub GitHub/GitLab credentials right here for private repo hosting & branch browsing.
              </p>
            </div>
          </div>
          <Btn
            type="button"
            variant="ghost"
            className="border border-cyan/40 text-cyan"
            onClick={handleImportCloud}
            disabled={busyKey !== null}
          >
            {busyKey === "import-cloud" ? <Loader2 className="h-4 w-4 animate-spin" /> : <CloudDownload className="h-4 w-4" />}
            Import from Cloud Connect
          </Btn>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        {(["github", "gitlab"] as const).map((provider) => {
          const metaInfo = PROVIDER_META[provider];
          const oauthCfg = oauth[provider];
          const providerAccounts = connections.filter((c) => c.provider === provider);
          const callbackUrl = `${originUrl}/api/deploy/git-providers/oauth/callback/${provider}`;

          return (
            <Panel
              key={provider}
              title={`${metaInfo.label} Login & Hosting`}
              icon={FolderGit2}
              action={
                <div className="flex items-center gap-2">
                  <SkillIcon name={metaInfo.skillKey} size={22} />
                  <Pill tone={providerAccounts.length > 0 ? "success" : "muted"}>
                    {providerAccounts.length > 0
                      ? `${providerAccounts.length} Connected`
                      : "Not Signed In"}
                  </Pill>
                </div>
              }
            >
              {/* Connected Accounts List */}
              {providerAccounts.length > 0 && (
                <div className="mb-4 space-y-2">
                  <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Signed-In {metaInfo.label} Accounts
                  </p>
                  {providerAccounts.map((acc) => (
                    <div
                      key={acc.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-secondary/40 p-3"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        {acc.avatar_url ? (
                          <img
                            src={acc.avatar_url}
                            alt={acc.account_login}
                            className="h-9 w-9 shrink-0 rounded-full border border-border object-cover"
                          />
                        ) : (
                          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-full border border-border bg-card">
                            <SkillIcon name={metaInfo.skillKey} size={20} />
                          </div>
                        )}
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="truncate font-semibold text-sm">@{acc.account_login}</span>
                            <Pill tone={acc.status === "connected" ? "success" : "danger"}>
                              {acc.status === "connected" ? "Verified" : "Token Error"}
                            </Pill>
                            <Pill tone="muted">{acc.auth_method === "oauth" ? "OAuth 2.0" : "Access Token"}</Pill>
                          </div>
                          <p className="truncate font-mono text-[11px] text-muted-foreground">
                            {acc.web_url} · {acc.masked_token}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5">
                        {onSelectAccount && (
                          <Btn
                            type="button"
                            className="px-2.5 py-1 text-xs"
                            onClick={() => onSelectAccount(acc)}
                          >
                            <FolderGit2 className="h-3.5 w-3.5" />
                            Browse Repos
                          </Btn>
                        )}
                        <Button
                          size="sm"
                          variant="ghost"
                          title="Verify token"
                          disabled={busyKey !== null}
                          onClick={() => handleVerify(acc)}
                        >
                          {busyKey === `verify:${acc.id}` ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <RefreshCw className="h-3.5 w-3.5" />
                          )}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-destructive"
                          title={`Disconnect @${acc.account_login}`}
                          disabled={busyKey !== null}
                          onClick={() => handleDisconnect(acc)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                      {acc.last_error && (
                        <p className="flex w-full items-center gap-1.5 text-xs text-destructive">
                          <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                          {acc.last_error}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {/* OAuth 2.0 Login Section */}
              <div className="rounded-xl border border-border/80 bg-secondary/25 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-cyan" />
                    <span className="text-sm font-semibold">OAuth 2.0 Web Sign-In</span>
                    {oauthCfg.configured ? (
                      <Pill tone="success">
                        <CheckCircle2 className="mr-1 inline h-3 w-3" />
                        App Ready
                      </Pill>
                    ) : (
                      <Pill tone="muted">Needs Client ID</Pill>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="text-xs"
                      onClick={() =>
                        setShowOAuthSetup((prev) => ({ ...prev, [provider]: !prev[provider] }))
                      }
                    >
                      <Settings2 className="mr-1 h-3.5 w-3.5" />
                      {showOAuthSetup[provider] ? "Hide Setup" : "OAuth App Setup"}
                    </Button>
                    <Btn
                      type="button"
                      className="px-3 py-1.5 text-xs"
                      disabled={busyKey !== null}
                      onClick={() => handleOAuthLogin(provider)}
                    >
                      {busyKey === `oauth:${provider}` ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <LogIn className="h-3.5 w-3.5" />
                      )}
                      Login with {metaInfo.label}
                    </Btn>
                  </div>
                </div>

                {showOAuthSetup[provider] && (
                  <form
                    onSubmit={(e) => handleSaveOAuthConfig(e, provider)}
                    className="mt-3 space-y-2.5 border-t border-border/70 pt-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-card/80 px-2.5 py-2 text-[11px]">
                      <span className="text-muted-foreground">Callback URL:</span>
                      <code className="truncate font-mono text-cyan">{callbackUrl}</code>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        className="h-6 px-2 text-[11px]"
                        onClick={() => {
                          navigator.clipboard?.writeText(callbackUrl);
                          toast.success("Copied OAuth Callback URL");
                        }}
                      >
                        <Copy className="mr-1 h-3 w-3" />
                        Copy
                      </Button>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <input
                        className={cn(inputCls, "h-9 font-mono text-xs")}
                        placeholder={`${metaInfo.label} OAuth Client ID`}
                        value={oauthClientIds[provider]}
                        onChange={(e) =>
                          setOauthClientIds((prev) => ({ ...prev, [provider]: e.target.value }))
                        }
                      />
                      <input
                        type="password"
                        className={cn(inputCls, "h-9 font-mono text-xs")}
                        placeholder={
                          oauthCfg.has_client_secret
                            ? `Saved (${oauthCfg.client_secret_masked}) — paste to replace`
                            : `${metaInfo.label} OAuth Client Secret`
                        }
                        value={oauthSecrets[provider]}
                        onChange={(e) =>
                          setOauthSecrets((prev) => ({ ...prev, [provider]: e.target.value }))
                        }
                      />
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <a
                        href={metaInfo.oauthHelpUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-cyan hover:underline"
                      >
                        Register OAuth App on {metaInfo.label}
                        <ExternalLink className="h-3 w-3" />
                      </a>
                      <Btn
                        type="submit"
                        className="px-3 py-1.5 text-xs"
                        disabled={busyKey !== null}
                      >
                        {busyKey === `save-oauth:${provider}` ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Check className="h-3.5 w-3.5" />
                        )}
                        Save OAuth App
                      </Btn>
                    </div>
                  </form>
                )}
              </div>

              {/* Instant Personal Access Token Connect */}
              <form
                onSubmit={(e) => handleTokenConnect(e, provider)}
                className="mt-3.5 space-y-2.5 rounded-xl border border-border/80 bg-secondary/20 p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-xs font-semibold">
                    <KeyRound className="h-3.5 w-3.5 text-cyan" />
                    Instant Login with Personal Access Token
                  </span>
                  <a
                    href={metaInfo.tokenGenerateUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-cyan hover:underline"
                  >
                    Create {metaInfo.label} Token
                    <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
                <p className="text-[11px] text-muted-foreground">{metaInfo.scopeNote}</p>

                {provider === "gitlab" && (
                  <input
                    className={cn(inputCls, "h-9 font-mono text-xs")}
                    placeholder="GitLab Server URL (https://gitlab.com or self-hosted)"
                    value={customHosts.gitlab}
                    onChange={(e) =>
                      setCustomHosts((prev) => ({ ...prev, gitlab: e.target.value }))
                    }
                  />
                )}

                <div className="flex gap-2">
                  <input
                    type="password"
                    aria-label={`${metaInfo.label} Personal Access Token`}
                    className={cn(inputCls, "h-9 flex-1 font-mono text-xs")}
                    placeholder={metaInfo.tokenPlaceholder}
                    value={tokens[provider]}
                    onChange={(e) =>
                      setTokens((prev) => ({ ...prev, [provider]: e.target.value }))
                    }
                  />
                  <Btn type="submit" className="h-9 px-3 text-xs" disabled={busyKey !== null}>
                    {busyKey === `connect:${provider}` ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <LogIn className="h-3.5 w-3.5" />
                    )}
                    Connect {metaInfo.label}
                  </Btn>
                </div>
              </form>
            </Panel>
          );
        })}
      </div>
    </div>
  );
}
