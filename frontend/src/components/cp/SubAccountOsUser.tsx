import { useState } from "react";
import { Link } from "@tanstack/react-router";
import { FolderOpen, Loader2, RotateCw, ServerCog, SquareTerminal, UserPlus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Pill } from "./ui";
import type { OsUserResult, SubAccount } from "./sub-account-data";

const STATUS_TONE = {
  created: "success",
  pending: "warning",
  failed: "danger",
  none: "muted",
} as const;
const STATUS_LABEL = {
  created: "Server user ready",
  pending: "Waiting for root command",
  failed: "Creation failed",
  none: "No server user",
};

/** Toast the outcome of an OS-account change returned by the sub-account API. */
export function reportOsUserResult(result: OsUserResult | undefined) {
  if (!result) return;
  if (result.success) toast.success(result.message || "Server user updated.");
  else if (result.requires_terminal)
    toast.info("Run the shown command on the server as root, then click Retry.", {
      description: result.message,
    });
  else toast.error(result.message || "Server user change failed.");
}

/** File Manager (in the server user's home) and a shell as that user. Shown on every account;
 *  disabled with the reason until the server user is ready. */
export function OsUserLinks({ account, asAdmin }: { account: SubAccount; asAdmin: boolean }) {
  const os = account.osUser;
  const ready = os?.status === "created" && account.enabled;
  const why = !account.enabled
    ? "Account is suspended"
    : os?.status === "pending"
      ? "Run the root command shown above, then click Retry"
      : "Create a server user first";
  if (!ready || !os) {
    return (
      <>
        {!asAdmin && account.enabled ? (
          <Button asChild size="sm" variant="outline">
            <Link to="/files" title="Your website folders">
              <FolderOpen /> File Manager
            </Link>
          </Button>
        ) : (
          <Button size="sm" variant="outline" disabled title={why}>
            <FolderOpen /> File Manager
          </Button>
        )}
        <Button size="sm" variant="outline" disabled title={why}>
          <SquareTerminal /> Terminal
        </Button>
      </>
    );
  }
  return (
    <>
      <Button asChild size="sm" variant="outline">
        <Link to="/files" search={{ path: os.home } as never} title={`Open ${os.home}`}>
          <FolderOpen /> File Manager
        </Link>
      </Button>
      {os.terminal ? (
        <Button asChild size="sm" variant="outline">
          <Link
            to="/terminal"
            search={
              (asAdmin
                ? { asSubAccount: account.id, user: os.username }
                : { user: os.username }) as never
            }
          >
            <SquareTerminal /> Terminal
          </Link>
        </Button>
      ) : (
        <Button
          size="sm"
          variant="outline"
          disabled
          title="Terminal access is turned off for this account"
        >
          <SquareTerminal /> Terminal
        </Button>
      )}
    </>
  );
}

export function SubAccountOsUserRow({
  account,
  onCreate,
}: {
  account: SubAccount;
  onCreate: (account: SubAccount, username: string) => Promise<void>;
}) {
  const os = account.osUser ?? {
    username: "",
    status: "none" as const,
    home: "",
    terminal: true,
    message: "",
  };
  const [username, setUsername] = useState(os.username);
  const [busy, setBusy] = useState(false);
  const lines = (os.message || "").split("\n");
  const command = os.status === "pending" ? lines.slice(1).join("\n").trim() : "";
  const note = os.status === "pending" ? lines[0] : os.message;

  return (
    <div className="mb-4 rounded-lg border border-border bg-secondary/20 p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <ServerCog className="h-4 w-4 text-muted-foreground" />
        <span className="font-medium">Server account</span>
        <Pill tone={STATUS_TONE[os.status]}>{STATUS_LABEL[os.status]}</Pill>
        {os.username && <span className="font-mono text-xs">{os.username}</span>}
        {os.home && os.status === "created" && (
          <span className="truncate font-mono text-xs text-muted-foreground">{os.home}</span>
        )}
        {os.status === "created" && (
          <Pill tone={os.terminal ? "primary" : "muted"}>
            {os.terminal ? "Terminal on" : "Terminal off"}
          </Pill>
        )}
        {os.status !== "created" && (
          <div className="ml-auto flex items-center gap-2">
            {os.status !== "pending" && (
              <input
                aria-label={`Server username for ${account.name}`}
                className="h-8 w-40 rounded-md border border-input bg-background/60 px-2 font-mono text-xs outline-none focus:border-ring"
                placeholder="username (auto)"
                value={username}
                onChange={(e) => setUsername(e.target.value.toLowerCase())}
              />
            )}
            <Button
              size="sm"
              variant={os.status === "pending" ? "outline" : "secondary"}
              disabled={busy || !account.enabled}
              title={account.enabled ? undefined : "Activate the sub-account first"}
              onClick={async () => {
                setBusy(true);
                try {
                  await onCreate(account, username.trim());
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? (
                <Loader2 className="animate-spin" />
              ) : os.status === "pending" ? (
                <RotateCw />
              ) : (
                <UserPlus />
              )}
              {os.status === "pending"
                ? "Retry"
                : os.status === "failed"
                  ? "Try again"
                  : "Create server user"}
            </Button>
          </div>
        )}
      </div>
      {note && os.status !== "created" && (
        <p className="mt-2 text-xs text-muted-foreground">{note}</p>
      )}
      {command && (
        <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-md bg-background/80 p-2.5 font-mono text-[11px]">
          {command}
        </pre>
      )}
    </div>
  );
}
