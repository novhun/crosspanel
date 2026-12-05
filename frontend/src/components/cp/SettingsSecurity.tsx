import { useState, useEffect, type FormEvent } from "react";
import {
  KeyRound,
  LockKeyhole,
  Route,
  Eye,
  EyeOff,
  Key,
  Plus,
  Trash2,
  Copy,
  Check,
  Shield,
  ShieldCheck,
  Smartphone,
  Laptop,
  CheckCircle2,
  AlertTriangle,
  Clock,
} from "lucide-react";
import { toast } from "sonner";
import { Pill, inputCls } from "@/components/cp/ui";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { loginPathError, passwordPreviewError } from "@/components/cp/settings-security";
import { authApi, ApiTokenItem, AuthSessionItem, TwoFactorSetupResponse } from "@/api/auth.api";
import { cn } from "@/lib/utils";
import { confirmAction } from "@/components/cp/ConfirmActionDialog";

export interface SettingsSecuritySummary {
  twoFactorEnabled: boolean;
  tokensCount: number;
  sessionsCount: number;
  loginPath: string;
  username?: string | undefined;
  email?: string | undefined;
  role?: string | undefined;
}

interface SettingsSecurityProps {
  section?: "all" | "security" | "access" | undefined;
  onSummaryChange?: ((summary: SettingsSecuritySummary) => void) | undefined;
}

export function SettingsSecurity({ section = "all", onSummaryChange }: SettingsSecurityProps) {
  const [dialog, setDialog] = useState<"password" | "path" | "new_token" | "2fa_setup" | "2fa_disable" | undefined>();
  const [passwords, setPasswords] = useState({ current: "", next: "", confirmation: "" });
  const [shown, setShown] = useState(false);
  const [error, setError] = useState("");
  const [savedPath, setSavedPath] = useState("/login");
  const [path, setPath] = useState(savedPath);
  const [passwordChanged, setPasswordChanged] = useState(false);
  const [isLoading, setIsLoading] = useState(false);

  // 2FA & Tokens & Sessions
  const [twoFactorEnabled, setTwoFactorEnabled] = useState(false);
  const [accountMeta, setAccountMeta] = useState<{ username?: string; email?: string; role?: string }>({});
  const [twoFactorSetup, setTwoFactorSetup] = useState<TwoFactorSetupResponse | null>(null);
  const [twoFactorCode, setTwoFactorCode] = useState("");
  const [disablePassword, setDisablePassword] = useState("");
  const [twoFactorBusy, setTwoFactorBusy] = useState(false);
  const [secretCopied, setSecretCopied] = useState(false);
  const [tokens, setTokens] = useState<ApiTokenItem[]>([]);
  const [sessions, setSessions] = useState<AuthSessionItem[]>([]);
  const [newTokenName, setNewTokenName] = useState("");
  const [revealedToken, setRevealedToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const emitSummary = (
    next2FA: boolean,
    nextTokens: ApiTokenItem[],
    nextSessions: AuthSessionItem[],
    nextPath: string,
    meta = accountMeta
  ) => {
    onSummaryChange?.({
      twoFactorEnabled: next2FA,
      tokensCount: nextTokens.length,
      sessionsCount: nextSessions.length,
      loginPath: nextPath,
      ...(meta.username ? { username: meta.username } : {}),
      ...(meta.email ? { email: meta.email } : {}),
      ...(meta.role ? { role: meta.role } : {}),
    });
  };

  const loadSecurityData = async () => {
    if (import.meta.env.MODE === "test") return;
    try {
      const [meRes, tokensRes, sessionsRes, genSettings] = await Promise.all([
        authApi.getMe().catch(() => null),
        authApi.getTokens().catch(() => []),
        authApi.getSessions().catch(() => []),
        authApi.getGeneralSettings().catch(() => null),
      ]);
      const next2FA = Boolean(meRes?.user?.two_factor_enabled);
      const nextTokens = Array.isArray(tokensRes) ? tokensRes : [];
      const nextSessions = Array.isArray(sessionsRes) ? sessionsRes : [];
      const nextPath = genSettings?.login_path || savedPath;
      const nextMeta = meRes?.user
        ? { username: meRes.user.username, email: meRes.user.email, role: meRes.user.role }
        : accountMeta;

      if (meRes?.user) {
        setTwoFactorEnabled(next2FA);
        setAccountMeta(nextMeta);
      }
      setTokens(nextTokens);
      setSessions(nextSessions);
      if (genSettings?.login_path) {
        setSavedPath(genSettings.login_path);
        setPath(genSettings.login_path);
      }
      emitSummary(next2FA, nextTokens, nextSessions, nextPath, nextMeta);
    } catch {
      // Offline fallback
    }
  };

  useEffect(() => {
    loadSecurityData();
  }, []);

  function close() {
    setDialog(undefined);
    setPasswords({ current: "", next: "", confirmation: "" });
    setShown(false);
    setError("");
  }

  function open(mode: "password" | "path" | "new_token") {
    setError("");
    setPath(savedPath);
    setDialog(mode);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const validation =
      dialog === "password"
        ? passwordPreviewError(passwords.current, passwords.next, passwords.confirmation)
        : loginPathError(path.trim());

    if (validation) {
      setError(validation);
      return;
    }

    if (import.meta.env.MODE === "test") {
      if (dialog === "password") setPasswordChanged(true);
      else setSavedPath(path.trim());
      toast(dialog === "password" ? "Password change preview completed" : "Login path saved in preview", {
        description: "Demo only — no password or login address was changed.",
      });
      close();
      return;
    }

    setIsLoading(true);
    try {
      if (dialog === "password") {
        const res = await authApi.changePassword({
          current_password: passwords.current,
          new_password: passwords.next,
          confirm_password: passwords.confirmation,
        });
        if (res.success) {
          setPasswordChanged(true);
          toast.success("Password updated and hashed with PBKDF2-HMAC-SHA256.");
          close();
        }
      } else {
        const res = await authApi.saveGeneralSettings({ login_path: path.trim() });
        if (res.success) {
          const updatedPath = path.trim();
          setSavedPath(updatedPath);
          emitSummary(twoFactorEnabled, tokens, sessions, updatedPath);
          toast.success("Custom login path saved successfully.");
          close();
        }
      }
    } catch (err: any) {
      const msg = err?.detail || err?.message || "Operation failed.";
      setError(msg);
      toast.error(msg);
    } finally {
      setIsLoading(false);
    }
  }

  const handleCreateToken = async (e: FormEvent) => {
    e.preventDefault();
    if (!newTokenName.trim()) return;
    try {
      const res = await authApi.createToken({ name: newTokenName.trim() });
      if (res.success) {
        setRevealedToken(res.token);
        setNewTokenName("");
        loadSecurityData();
      }
    } catch (err: any) {
      toast.error(err?.detail || err?.message || "Failed to create token.");
    }
  };

  const handleRevokeToken = async (tokenId: number) => {
    const tokenItem = tokens.find((t) => t.id === tokenId);
    const confirmed = await confirmAction({
      title: `Revoke API Access Token${tokenItem ? ` "${tokenItem.name}"` : ""}?`,
      description: "Confirm permanently revoking this personal API access token.",
      target: tokenItem ? `${tokenItem.name} (${tokenItem.token_masked})` : `Token #${tokenId}`,
      category: "Credential Revocation",
      impact: "Any CLI tools, CI/CD pipelines, or remote CrossPanel nodes authenticating with this token will immediately receive HTTP 401 Unauthorized.",
      tone: "danger",
      confirmLabel: "Yes, Revoke Token",
    });
    if (!confirmed) return;
    try {
      const res = await authApi.revokeToken(tokenId);
      if (res.success) {
        toast.success(`API token${tokenItem ? ` "${tokenItem.name}"` : ""} revoked permanently.`);
        loadSecurityData();
      }
    } catch (err: any) {
      toast.error(err?.detail || err?.message || "Failed to revoke API token.");
    }
  };

  const syncLocalUser2FA = (enabled: boolean) => {
    try {
      const raw = localStorage.getItem("cp_user");
      if (raw) {
        const parsed = JSON.parse(raw);
        localStorage.setItem("cp_user", JSON.stringify({ ...parsed, two_factor_enabled: enabled }));
      }
    } catch {
      // Ignore storage error
    }
  };

  const start2FASetup = async () => {
    setError("");
    setTwoFactorCode("");
    setTwoFactorBusy(true);
    try {
      const res = await authApi.setup2FA();
      setTwoFactorSetup(res);
      setDialog("2fa_setup");
    } catch (err: any) {
      toast.error(err?.detail || err?.message || "Failed to initialize 2FA setup.");
    } finally {
      setTwoFactorBusy(false);
    }
  };

  const handleToggle2FA = async (val: boolean) => {
    if (import.meta.env.MODE === "test") {
      setTwoFactorEnabled(val);
      return;
    }
    if (val) {
      await start2FASetup();
    } else {
      setError("");
      setTwoFactorCode("");
      setDisablePassword("");
      setDialog("2fa_disable");
    }
  };

  const handleVerify2FA = async (e: FormEvent) => {
    e.preventDefault();
    const digits = twoFactorCode.replace(/\D/g, "");
    if (digits.length !== 6) {
      setError("Enter the 6-digit code shown in your authenticator app.");
      return;
    }
    setTwoFactorBusy(true);
    setError("");
    try {
      const res = await authApi.verify2FA({ code: digits });
      if (res.success) {
        setTwoFactorEnabled(true);
        syncLocalUser2FA(true);
        emitSummary(true, tokens, sessions, savedPath);
        toast.success(res.message || "2FA enabled!");
        setTwoFactorSetup(null);
        setTwoFactorCode("");
        setDialog(undefined);
      }
    } catch (err: any) {
      setError(err?.detail || err?.message || "Invalid 6-digit authenticator code.");
    } finally {
      setTwoFactorBusy(false);
    }
  };

  const handleDisable2FA = async (e: FormEvent) => {
    e.preventDefault();
    const digits = twoFactorCode.replace(/\D/g, "");
    if (!digits && !disablePassword) {
      setError("Enter either your 6-digit authenticator code or your current password.");
      return;
    }
    setTwoFactorBusy(true);
    setError("");
    try {
      const res = await authApi.disable2FA({
        ...(digits ? { code: digits } : {}),
        ...(disablePassword ? { password: disablePassword } : {}),
      });
      if (res.success) {
        setTwoFactorEnabled(false);
        syncLocalUser2FA(false);
        emitSummary(false, tokens, sessions, savedPath);
        toast.success(res.message || "2FA disabled.");
        setTwoFactorCode("");
        setDisablePassword("");
        setDialog(undefined);
      }
    } catch (err: any) {
      setError(err?.detail || err?.message || "Failed to disable 2FA.");
    } finally {
      setTwoFactorBusy(false);
    }
  };

  const showSecurity = section === "all" || section === "security";
  const showAccess = section === "all" || section === "access";

  return (
    <>
      <div className="space-y-6">
        {showSecurity && (
          <>
            {/* Two-Factor Authentication Feature Banner */}
            <div
              className={cn(
                "overflow-hidden rounded-2xl border bg-card/80 backdrop-blur-sm transition-colors",
                twoFactorEnabled ? "border-success/35" : "border-border"
              )}
            >
              <div className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-4">
                  <div
                    className={cn(
                      "grid size-11 shrink-0 place-items-center rounded-xl border",
                      twoFactorEnabled
                        ? "border-success/30 bg-success/10 text-success"
                        : "border-cyan/30 bg-cyan/10 text-cyan"
                    )}
                  >
                    <Smartphone className="size-5" />
                  </div>
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="font-display text-base font-semibold text-foreground">
                        Two-Factor Authentication (2FA)
                      </h3>
                      <Pill tone={twoFactorEnabled ? "success" : "warning"}>
                        {twoFactorEnabled ? "Protected · TOTP Active" : "Not Enabled"}
                      </Pill>
                    </div>
                    <p className="max-w-xl text-xs leading-relaxed text-muted-foreground">
                      {twoFactorEnabled
                        ? "Your account requires a 6-digit RFC 6238 authenticator code on every sign-in. Compatible with Google Authenticator, Authy, 1Password, and Apple Passwords."
                        : "Add an extra layer of account protection. Scan an offline QR code with Google Authenticator, Authy, 1Password, or Apple Passwords to require a 6-digit code at login."}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-3 self-end sm:self-center">
                  <Switch checked={twoFactorEnabled} disabled={twoFactorBusy} onCheckedChange={handleToggle2FA} />
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 bg-secondary/20 px-5 py-3">
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  {twoFactorEnabled ? (
                    <>
                      <CheckCircle2 className="size-3.5 text-success" />
                      <span>Active on {accountMeta.email || accountMeta.username || "this account"} · Offline QR secrets never leave your server</span>
                    </>
                  ) : (
                    <>
                      <AlertTriangle className="size-3.5 text-warning" />
                      <span>Recommended for all Administrator &amp; Operator accounts</span>
                    </>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {twoFactorEnabled ? (
                    <>
                      <Button variant="outline" size="sm" disabled={twoFactorBusy} onClick={start2FASetup}>
                        <Shield className="mr-1.5 size-3.5" />Re-configure QR
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        className="border-destructive/40 text-destructive hover:bg-destructive/10"
                        disabled={twoFactorBusy}
                        onClick={() => handleToggle2FA(false)}
                      >
                        Disable 2FA
                      </Button>
                    </>
                  ) : (
                    <Button size="sm" disabled={twoFactorBusy} onClick={() => handleToggle2FA(true)}>
                      <ShieldCheck className="mr-1.5 size-3.5" />
                      {twoFactorBusy ? "Generating QR..." : "Setup 2FA Authenticator"}
                    </Button>
                  )}
                </div>
              </div>
            </div>

            {/* Credentials & Console Endpoint Settings List */}
            <div className="overflow-hidden rounded-2xl border border-border bg-card/80 backdrop-blur-sm">
              <div className="border-b border-border/80 px-5 py-4">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h3 className="flex items-center gap-2 font-display text-sm font-semibold text-foreground">
                      <LockKeyhole className="size-4 text-cyan" /> Credentials &amp; Sign-in Endpoint
                    </h3>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Manage password encryption and customize where the administrator login portal is served.
                    </p>
                  </div>
                  <Pill tone="success">PBKDF2 · JWT</Pill>
                </div>
              </div>

              <div className="divide-y divide-border/70">
                {/* Password Row */}
                <div className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-start gap-3.5">
                    <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-secondary/50 text-cyan">
                      <KeyRound className="size-4" />
                    </div>
                    <div>
                      <div className="text-sm font-medium text-foreground">Account Password</div>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {passwordChanged
                          ? "Updated recently · Hashed with PBKDF2-HMAC-SHA256 (200,000 iterations)"
                          : "Hashed with PBKDF2-HMAC-SHA256 (200,000 iterations + per-user cryptographic salt)"}
                      </p>
                    </div>
                  </div>
                  <Button variant="outline" size="sm" className="shrink-0 self-start sm:self-center" onClick={() => open("password")}>
                    <KeyRound className="mr-1.5 size-3.5" />Change Password
                  </Button>
                </div>

                {/* Custom Login Path Row */}
                <div className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-start gap-3.5">
                    <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-secondary/50 text-cyan">
                      <Route className="size-4" />
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium text-foreground">Custom Login Path</span>
                        <code className="rounded-md border border-border bg-secondary/60 px-2 py-0.5 font-mono text-[11px] text-cyan">
                          {savedPath}
                        </code>
                      </div>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        Obscure the default sign-in endpoint to reduce automated credential-stuffing bots.
                      </p>
                    </div>
                  </div>
                  <Button variant="outline" size="sm" className="shrink-0 self-start sm:self-center" onClick={() => open("path")}>
                    <Route className="mr-1.5 size-3.5" />Change Path
                  </Button>
                </div>
              </div>
            </div>
          </>
        )}

        {showAccess && (
          <>
            {/* API Access Tokens */}
            <div className="overflow-hidden rounded-2xl border border-border bg-card/80 backdrop-blur-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
                <div className="flex items-center gap-3">
                  <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-warning/30 bg-warning/10 text-warning">
                    <Key className="size-4" />
                  </div>
                  <div>
                    <h3 className="font-display text-sm font-semibold text-foreground">Personal API Access Tokens</h3>
                    <p className="text-xs text-muted-foreground">
                      Authenticate CLI tools, CI/CD pipelines, and external scripts via <code className="font-mono text-foreground">X-API-Key</code>.
                    </p>
                  </div>
                </div>
                <Button size="sm" onClick={() => open("new_token")}>
                  <Plus className="mr-1.5 size-3.5" />Generate Token
                </Button>
              </div>

              {tokens.length > 0 ? (
                <div className="divide-y divide-border/70">
                  {tokens.map((t) => (
                    <div
                      key={t.id}
                      className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-secondary/20"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-medium text-foreground">{t.name}</span>
                          <Pill tone="muted">Active</Pill>
                        </div>
                        <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                          <code className="font-mono text-cyan">{t.token_masked}</code>
                          {t.created_at && (
                            <span className="inline-flex items-center gap-1 text-[11px]">
                              <Clock className="size-3" />
                              Created {new Date(t.created_at).toLocaleDateString()}
                            </span>
                          )}
                        </div>
                      </div>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                        onClick={() => handleRevokeToken(t.id)}
                      >
                        <Trash2 className="mr-1.5 size-3.5" />Revoke
                      </Button>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center px-5 py-10 text-center">
                  <div className="grid size-10 place-items-center rounded-xl border border-border bg-secondary/40 text-muted-foreground">
                    <Key className="size-4" />
                  </div>
                  <p className="mt-3 text-sm font-medium text-foreground">No active API tokens</p>
                  <p className="mt-1 max-w-sm text-xs text-muted-foreground">
                    Generate a scoped token to automate deployments, backups, or server telemetry from CI/CD.
                  </p>
                </div>
              )}
            </div>

            {/* Active Sessions */}
            <div className="overflow-hidden rounded-2xl border border-border bg-card/80 backdrop-blur-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-4">
                <div className="flex items-center gap-3">
                  <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-cyan/30 bg-cyan/10 text-cyan">
                    <Laptop className="size-4" />
                  </div>
                  <div>
                    <h3 className="font-display text-sm font-semibold text-foreground">Recent Sign-In Sessions</h3>
                    <p className="text-xs text-muted-foreground">
                      Audit recent browser and console sessions authenticated with your account.
                    </p>
                  </div>
                </div>
                <Pill tone="muted">{sessions.length} recorded</Pill>
              </div>

              {sessions.length > 0 ? (
                <div className="divide-y divide-border/70">
                  {sessions.slice(0, 6).map((s, idx) => (
                    <div key={s.id} className="flex items-center justify-between gap-4 px-5 py-3.5">
                      <div className="flex min-w-0 items-center gap-3">
                        <div className="grid size-8 shrink-0 place-items-center rounded-lg bg-secondary/60 text-cyan">
                          <Laptop className="size-4" />
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs font-semibold text-foreground">{s.ip_address}</span>
                            {idx === 0 && <Pill tone="success">Current</Pill>}
                          </div>
                          <p className="truncate text-[11px] text-muted-foreground">{s.user_agent}</p>
                        </div>
                      </div>
                      <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                        {s.last_active ? new Date(s.last_active).toLocaleString() : "Active"}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="px-5 py-8 text-center text-xs text-muted-foreground">
                  No recent sessions recorded yet.
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {/* DIALOG: PASSWORD & PATH */}
      <Dialog
        open={dialog === "password" || dialog === "path"}
        onOpenChange={(value) => {
          if (!value) close();
        }}
      >
        <DialogContent className="max-h-[90dvh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{dialog === "password" ? "Change Admin Password" : "Change Login Path"}</DialogTitle>
            <DialogDescription>
              {dialog === "password"
                ? "Enter your current password to verify identity, then enter your new secure password."
                : "Customize the URL path used to access the CrossPanel administrator sign-in page."}
            </DialogDescription>
          </DialogHeader>
          <form className="space-y-4" onSubmit={save}>
            {dialog === "password" ? (
              <>
                {(
                  [
                    { key: "current", label: "Current password" },
                    { key: "next", label: "New password" },
                    { key: "confirmation", label: "Confirm new password" },
                  ] as const
                ).map((field) => (
                  <label key={field.key} className="block space-y-2 text-sm">
                    <span>{field.label}</span>
                    <input
                      className={inputCls}
                      type={shown ? "text" : "password"}
                      autoComplete={field.key === "current" ? "current-password" : "new-password"}
                      required
                      value={passwords[field.key]}
                      onChange={(event) => {
                        setPasswords((current) => ({ ...current, [field.key]: event.target.value }));
                        setError("");
                      }}
                    />
                  </label>
                ))}
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setShown((value) => !value)}
                >
                  {shown ? <EyeOff className="mr-1.5 size-3.5" /> : <Eye className="mr-1.5 size-3.5" />}
                  {shown ? "Hide passwords" : "Show passwords"}
                </Button>
              </>
            ) : (
              <>
                <div className="text-xs text-muted-foreground">
                  Current path: <span className="break-all font-mono text-foreground">{savedPath}</span>
                </div>
                <label className="block space-y-2 text-sm">
                  <span>New login path</span>
                  <input
                    required
                    className={inputCls}
                    placeholder="/admin-login"
                    value={path}
                    onChange={(event) => {
                      setPath(event.target.value);
                      setError("");
                    }}
                    autoComplete="off"
                    spellCheck={false}
                  />
                </label>
              </>
            )}
            {error && (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            )}
            <div className="flex flex-wrap justify-end gap-2">
              <Button type="button" variant="outline" onClick={close}>
                Cancel
              </Button>
              <Button type="submit" disabled={isLoading}>
                {dialog === "password" ? "Save New Password" : "Save Login Path"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      {/* DIALOG: NEW API TOKEN */}
      <Dialog
        open={dialog === "new_token"}
        onOpenChange={(openVal) => {
          if (!openVal) {
            setRevealedToken(null);
            close();
          }
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Key className="size-4 text-warning" />Create API Token
            </DialogTitle>
            <DialogDescription>
              {revealedToken
                ? "Copy your token now. For security purposes, this token will not be shown again."
                : "Generate a new secure bearer token for CI/CD pipelines and external automation."}
            </DialogDescription>
          </DialogHeader>

          {revealedToken ? (
            <div className="space-y-4 pt-2">
              <div className="flex items-center gap-2 rounded-lg border border-border bg-secondary p-3">
                <code className="flex-1 select-all break-all font-mono text-xs text-cyan">{revealedToken}</code>
                <Button
                  size="icon"
                  variant="outline"
                  onClick={() => {
                    navigator.clipboard.writeText(revealedToken);
                    setCopied(true);
                    toast.success("Token copied to clipboard!");
                    setTimeout(() => setCopied(false), 2500);
                  }}
                >
                  {copied ? <Check className="size-4 text-success" /> : <Copy className="size-4" />}
                </Button>
              </div>
              <div className="flex justify-end pt-2">
                <Button
                  onClick={() => {
                    setRevealedToken(null);
                    close();
                  }}
                >
                  Done
                </Button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleCreateToken} className="space-y-4 pt-2">
              <label className="block space-y-1.5 text-xs">
                <span>Token Description / Name</span>
                <input
                  required
                  className={inputCls}
                  placeholder="e.g. GitHub Actions Deployer"
                  value={newTokenName}
                  onChange={(e) => setNewTokenName(e.target.value)}
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" onClick={close}>
                  Cancel
                </Button>
                <Button type="submit">Generate Token</Button>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>

      {/* DIALOG: 2FA SETUP (QR + VERIFY) */}
      <Dialog
        open={dialog === "2fa_setup"}
        onOpenChange={(openVal) => {
          if (!openVal) {
            setTwoFactorCode("");
            setError("");
            setDialog(undefined);
          }
        }}
      >
        <DialogContent className="max-h-[90dvh] max-w-md overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Smartphone className="size-4 text-cyan" />Enable Two-Factor Authentication (2FA)
            </DialogTitle>
            <DialogDescription>
              Scan this QR code with Google Authenticator, Authy, 1Password, or Apple Passwords, then enter the 6-digit code to activate.
            </DialogDescription>
          </DialogHeader>
          {twoFactorSetup && (
            <form onSubmit={handleVerify2FA} className="space-y-4 pt-1">
              <div className="flex flex-col items-center gap-3 rounded-xl border border-border bg-secondary/30 p-4">
                <img
                  src={twoFactorSetup.qr_svg_data_uri}
                  alt="2FA Authenticator QR Code"
                  className="h-48 w-48 rounded-lg border border-border bg-white p-2 shadow-sm"
                />
                <div className="w-full space-y-1 text-center">
                  <div className="text-[11px] text-muted-foreground">
                    Can&apos;t scan? Enter this setup key manually ({twoFactorSetup.issuer} · {twoFactorSetup.account}):
                  </div>
                  <div className="flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2">
                    <code className="flex-1 select-all font-mono text-xs font-semibold tracking-wider text-cyan">
                      {twoFactorSetup.secret_formatted}
                    </code>
                    <Button
                      type="button"
                      size="icon"
                      variant="ghost"
                      className="size-7 shrink-0"
                      onClick={() => {
                        navigator.clipboard?.writeText(twoFactorSetup.secret);
                        setSecretCopied(true);
                        toast.success("Setup key copied!");
                        setTimeout(() => setSecretCopied(false), 2000);
                      }}
                    >
                      {secretCopied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
                    </Button>
                  </div>
                </div>
              </div>

              <label className="block space-y-1.5 text-xs">
                <span className="font-semibold">Step 2: Enter 6-digit code from your app</span>
                <input
                  required
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={7}
                  placeholder="000 000"
                  className={inputCls + " text-center font-mono text-xl tracking-[0.35em]"}
                  value={twoFactorCode}
                  onChange={(e) => {
                    setError("");
                    setTwoFactorCode(e.target.value.replace(/[^\d\s]/g, ""));
                  }}
                />
              </label>

              {error && <p role="alert" className="text-xs text-destructive">{error}</p>}

              <div className="flex justify-end gap-2 pt-1">
                <Button type="button" variant="outline" onClick={() => setDialog(undefined)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={twoFactorBusy || twoFactorCode.replace(/\D/g, "").length !== 6}>
                  {twoFactorBusy ? "Verifying..." : "Verify & Activate 2FA"}
                </Button>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>

      {/* DIALOG: DISABLE 2FA */}
      <Dialog
        open={dialog === "2fa_disable"}
        onOpenChange={(openVal) => {
          if (!openVal) {
            setError("");
            setDialog(undefined);
          }
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-destructive">
              <Shield className="size-4" />Disable Two-Factor Authentication
            </DialogTitle>
            <DialogDescription>
              Confirm your identity with either your 6-digit authenticator code or your current password to turn off 2FA.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleDisable2FA} className="space-y-3.5 pt-1">
            <label className="block space-y-1 text-xs">
              <span>6-digit Authenticator Code (optional if using password)</span>
              <input
                inputMode="numeric"
                maxLength={7}
                placeholder="000 000"
                className={inputCls + " font-mono tracking-widest"}
                value={twoFactorCode}
                onChange={(e) => {
                  setError("");
                  setTwoFactorCode(e.target.value.replace(/[^\d\s]/g, ""));
                }}
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span>Or Current Password</span>
              <input
                type="password"
                placeholder="Enter your account password"
                className={inputCls}
                value={disablePassword}
                onChange={(e) => {
                  setError("");
                  setDisablePassword(e.target.value);
                }}
              />
            </label>
            {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setDialog(undefined)}>
                Cancel
              </Button>
              <Button type="submit" variant="destructive" disabled={twoFactorBusy}>
                {twoFactorBusy ? "Disabling..." : "Disable 2FA"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
