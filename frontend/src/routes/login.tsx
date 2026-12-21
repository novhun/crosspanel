import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { Lock, User, Eye, EyeOff, ArrowRight, ArrowLeft, ShieldCheck, CheckCircle2, AlertCircle, Loader2, Smartphone } from "lucide-react";
import { toast } from "sonner";
import { authApi } from "@/api/auth.api";
import { apiClient } from "@/api/client";
import { meta } from "@/components/cp/meta";

export const Route = createFileRoute("/login")({
  head: () => meta("Sign In", "Sign in to CrossPanel All-in-One DevOps Control Panel."),
  component: LoginPage,
});

function LoginPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showDemoAccounts, setShowDemoAccounts] = useState(false);

  useEffect(() => {
    if (import.meta.env.MODE === "test") return;
    if (String(import.meta.env["VITE_SHOW_DEMO_ACCOUNTS"] ?? "").toLowerCase() === "false") {
      setShowDemoAccounts(false);
      return;
    }
    let cancelled = false;
    apiClient
      .get<{ show_demo_accounts?: boolean; is_dev?: boolean; debug?: boolean }>("/info")
      .then((info) => {
        if (cancelled) return;
        const allowed = Boolean(info?.show_demo_accounts);
        setShowDemoAccounts(allowed);
      })
      .catch(() => {
        if (!cancelled) setShowDemoAccounts(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // 2FA Challenge State
  const [twoFactorStep, setTwoFactorStep] = useState<{
    tempToken: string;
    username: string;
    displayName: string;
  } | null>(null);
  const [otpCode, setOtpCode] = useState("");

  const fillAdmin = () => {
    setUsername("admin");
    setPassword("admin123");
    setError(null);
  };

  const fillOperator = () => {
    setUsername("operator");
    setPassword("operator123");
    setError(null);
  };

  const completeSignIn = (accessToken: string, user?: { display_name?: string; username?: string; role?: string }) => {
    localStorage.setItem("cp_token", accessToken);
    if (user) {
      localStorage.setItem("cp_user", JSON.stringify(user));
    }
    toast.success(`Welcome back, ${user?.display_name || user?.username || "Admin"}!`);
    navigate({ to: user?.role === "SubAccount" ? "/sub-accounts" : "/" });
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError("Please enter both username and password.");
      return;
    }

    try {
      setLoading(true);
      setError(null);

      const res = await authApi.login({
        username: username.trim(),
        password,
      });

      if (res?.requires_2fa && res.temp_token) {
        setTwoFactorStep({
          tempToken: res.temp_token,
          username: res.username || username.trim(),
          displayName: res.display_name || res.username || username.trim(),
        });
        setOtpCode("");
        toast.info("Two-factor authentication required. Enter your 6-digit authenticator code.");
        return;
      }

      if (res && res.access_token) {
        completeSignIn(res.access_token, res.user);
      } else {
        setError("Invalid response from authentication server.");
      }
    } catch (err: any) {
      const msg =
        (typeof err?.message === "string" && err.message) ||
        (typeof err?.detail === "string" && err.detail) ||
        (typeof err?.detail?.detail === "string" && err.detail.detail) ||
        "Invalid credentials. Please verify username and password.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  };

  const handleVerify2FA = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!twoFactorStep) return;
    const digits = otpCode.replace(/\D/g, "");
    if (digits.length !== 6) {
      setError("Please enter the 6-digit code from your authenticator app.");
      return;
    }

    try {
      setLoading(true);
      setError(null);
      const res = await authApi.verifyLogin2FA({
        temp_token: twoFactorStep.tempToken,
        code: digits,
      });
      if (res && res.access_token) {
        completeSignIn(res.access_token, res.user);
      } else {
        setError("Invalid response from authentication server.");
      }
    } catch (err: any) {
      const msg =
        (typeof err?.message === "string" && err.message) ||
        (typeof err?.detail === "string" && err.detail) ||
        (typeof err?.detail?.detail === "string" && err.detail.detail) ||
        "Invalid 6-digit authenticator code.";
      setError(msg);
      if (typeof msg === "string" && msg.toLowerCase().includes("expired")) {
        setTwoFactorStep(null);
        setOtpCode("");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col justify-center items-center px-4 py-12 bg-background relative overflow-hidden">
      {/* Background ambient lighting */}
      <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[500px] h-[300px] bg-primary/[0.06] rounded-full blur-3xl pointer-events-none" />
      <div className="absolute bottom-1/4 right-1/3 w-[350px] h-[250px] bg-cyan/[0.04] rounded-full blur-3xl pointer-events-none" />

      <div className="w-full max-w-md space-y-6 relative z-10">
        {/* Logo and Brand */}
        <div className="flex flex-col items-center text-center space-y-2">
          <img
            src="/icon.png"
            alt="CrossPanel Logo"
            className="h-14 w-14 rounded-xl object-contain mb-2"
          />
          <h1 className="font-display text-2xl font-bold tracking-tight text-foreground">
            Cross<span className="text-cyan">Panel</span>
          </h1>
          <p className="text-sm text-muted-foreground">
            {twoFactorStep
              ? "Two-Factor Authentication Verification"
              : "Sign in to access your server control panel"}
          </p>
        </div>

        {/* Login Card */}
        <div className="rounded-xl border border-border bg-card p-6 md:p-8 shadow-lg space-y-5">
          {error && (
            <div className="flex items-start gap-3 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
              <AlertCircle className="h-5 w-5 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {twoFactorStep ? (
            <form onSubmit={handleVerify2FA} className="space-y-4">
              <div className="flex items-center gap-3 rounded-xl border border-cyan/30 bg-cyan/5 p-3.5">
                <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-cyan/15 text-cyan">
                  <Smartphone className="h-5 w-5" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-foreground truncate">
                    {twoFactorStep.displayName}
                  </div>
                  <div className="text-xs text-muted-foreground">
                    Open Google Authenticator, Authy, or 1Password and enter the 6-digit code.
                  </div>
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">
                  6-Digit Authenticator Code
                </label>
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  autoFocus
                  maxLength={7}
                  required
                  value={otpCode}
                  onChange={(e) => {
                    setError(null);
                    setOtpCode(e.target.value.replace(/[^\d\s]/g, ""));
                  }}
                  placeholder="000 000"
                  className="w-full rounded-lg border border-border bg-background/50 px-4 py-3 text-center font-mono text-2xl tracking-[0.35em] text-foreground placeholder:text-muted-foreground/50 focus:border-cyan focus:outline-none focus:ring-1 focus:ring-cyan transition-colors"
                />
              </div>

              <button
                type="submit"
                disabled={loading || otpCode.replace(/\D/g, "").length !== 6}
                className="w-full flex items-center justify-center gap-2 rounded-md bg-primary py-2.5 px-4 font-medium text-sm text-primary-foreground shadow-glow hover:bg-primary/90 active:scale-[0.99] transition-all disabled:opacity-50"
              >
                {loading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" /> Verifying code...
                  </>
                ) : (
                  <>
                    <ShieldCheck className="h-4 w-4" /> Verify &amp; Sign In
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => {
                  setTwoFactorStep(null);
                  setOtpCode("");
                  setError(null);
                }}
                className="w-full flex items-center justify-center gap-1.5 rounded-lg border border-border py-2 px-3 text-xs font-medium text-muted-foreground hover:text-foreground hover:bg-accent/50 transition-colors"
              >
                <ArrowLeft className="h-3.5 w-3.5" /> Back to password login
              </button>
            </form>
          ) : (
            <>
              <form onSubmit={handleLogin} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">
                    Username or Email
                  </label>
                  <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-muted-foreground">
                      <User className="h-4 w-4" />
                    </div>
                    <input
                      type="text"
                      required
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      placeholder="admin or user@domain.com"
                      className="w-full rounded-lg border border-border bg-background/50 pl-10 pr-3 py-2.5 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary transition-colors"
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Password
                    </label>
                  </div>
                  <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-muted-foreground">
                      <Lock className="h-4 w-4" />
                    </div>
                    <input
                      type={showPassword ? "text" : "password"}
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="••••••••••••"
                      className="w-full rounded-lg border border-border bg-background/50 pl-10 pr-10 py-2.5 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary transition-colors font-mono"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute inset-y-0 right-0 pr-3 flex items-center text-muted-foreground hover:text-foreground transition-colors"
                      aria-label="Toggle password visibility"
                    >
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full flex items-center justify-center gap-2 rounded-md bg-primary py-2.5 px-4 font-medium text-sm text-primary-foreground shadow-glow hover:bg-primary/90 active:scale-[0.99] transition-all disabled:opacity-50"
                >
                  {loading ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" /> Signing in...
                    </>
                  ) : (
                    <>
                      Sign In <ArrowRight className="h-4 w-4" />
                    </>
                  )}
                </button>
              </form>

              {/* Quick Demo Credentials — strictly hidden in production; only shown when enabled via .env dev mode */}
              {showDemoAccounts && (
                <div className="pt-4 border-t border-border/60">
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground mb-2.5">
                    <ShieldCheck className="h-3.5 w-3.5 text-cyan" />
                    <span>Quick Demo Accounts (Dev Mode)</span>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={fillAdmin}
                      className="flex items-center justify-between text-left p-2 rounded-lg border border-border/80 bg-accent/40 hover:bg-accent hover:border-primary/50 transition-colors text-xs"
                    >
                      <div>
                        <span className="font-semibold block text-foreground">admin</span>
                        <span className="text-[10px] text-muted-foreground">admin123 (Full Admin)</span>
                      </div>
                      <CheckCircle2 className="h-3.5 w-3.5 text-success shrink-0" />
                    </button>
                    <button
                      type="button"
                      onClick={fillOperator}
                      className="flex items-center justify-between text-left p-2 rounded-lg border border-border/80 bg-accent/40 hover:bg-accent hover:border-cyan/50 transition-colors text-xs"
                    >
                      <div>
                        <span className="font-semibold block text-foreground">operator</span>
                        <span className="text-[10px] text-muted-foreground">operator123</span>
                      </div>
                      <CheckCircle2 className="h-3.5 w-3.5 text-cyan shrink-0" />
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
