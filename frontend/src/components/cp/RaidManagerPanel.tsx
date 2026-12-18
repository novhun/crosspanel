import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Cpu,
  Layers,
  Lightbulb,
  LightbulbOff,
  Loader2,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Square,
  Trash2,
  UserMinus,
  UserPlus,
  Wrench,
} from "lucide-react";
import { toast } from "sonner";
import { storageApi } from "@/api/storage.api";
import type {
  RaidArray,
  RaidController,
  RaidControllerAction,
  RaidOverview,
  RaidSoftwareAction,
  StorageActionResponse,
} from "@/types/storage.types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Pill, inputCls } from "./ui";
import { confirmAction } from "./ConfirmActionDialog";
import { cn } from "@/lib/utils";

const isTestMode = import.meta.env.MODE === "test";

const ROLE_TONE: Record<string, "success" | "warning" | "danger" | "muted"> = {
  active: "success",
  spare: "muted",
  faulty: "danger",
};

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : typeof e === "string" ? e : "";
}

function levelLabel(level: string) {
  if (!level) return "—";
  if (level === "jbod") return "JBOD";
  if (level === "pool") return "Pool";
  return level.toUpperCase().replace("RAID", "RAID ");
}

export function RaidManagerPanel() {
  const [data, setData] = useState<RaidOverview | null>(null);
  const [loading, setLoading] = useState(!isTestMode);
  const [busy, setBusy] = useState<string | null>(null);
  const [terminalHint, setTerminalHint] = useState<{ title: string; command: string } | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [addDevice, setAddDevice] = useState<Record<string, string>>({});
  const [selectedPds, setSelectedPds] = useState<Record<string, string[]>>({});
  const [vdForm, setVdForm] = useState<Record<string, { level: string; name: string }>>({});

  const load = async (silent = false) => {
    if (isTestMode) return;
    setLoading(true);
    try {
      setData(await storageApi.raidOverview());
    } catch (e) {
      if (!silent) toast.error(errMsg(e) || "Failed to scan RAID arrays and controllers.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(true);
  }, []);

  const handleResult = async (res: StorageActionResponse, title: string) => {
    if (res.success) {
      toast.success(res.message || `${title} completed.`);
      setTerminalHint(null);
      await load(true);
    } else if (res.requires_terminal && res.command) {
      setTerminalHint({ title, command: res.command });
      toast.info(res.message || "Elevated privileges are required.");
    } else {
      toast.error(res.message || `${title} failed.`);
    }
  };

  const run = async (key: string, title: string, fn: () => Promise<StorageActionResponse>) => {
    setBusy(key);
    try {
      await handleResult(await fn(), title);
    } catch (e) {
      toast.error(errMsg(e) || `${title} failed.`);
    } finally {
      setBusy(null);
    }
  };

  const sw = data?.software;
  const freeDisks = useMemo(() => (sw?.candidates || []).filter((c) => c.available), [sw]);

  // ------------------------------------------------------------------
  // Software RAID actions
  // ------------------------------------------------------------------

  const arrayAction = async (arr: RaidArray, action: RaidSoftwareAction, device = "") => {
    const labels: Record<string, string> = {
      stop: "Stop Array",
      delete: "Delete Array",
      add_member: "Add Disk",
      add_spare: "Add Spare",
      remove_member: "Remove Disk",
      check: "Consistency Check",
      repair: "Repair Mirror",
    };
    const title = `${labels[action] || action} — ${arr.name}`;
    let confirm = "";
    if (action === "delete") {
      const ok = await confirmAction({
        title: `Delete RAID array ${arr.name}?`,
        description:
          "The array is stopped and the RAID metadata is wiped from every member disk. All data on the array is lost.",
        target: `${arr.device || arr.name} · ${levelLabel(arr.level)} · ${arr.members.length} disks`,
        category: "RAID",
        impact: "This cannot be undone. Back up the data first.",
        tone: "danger",
        confirmLabel: "Yes, Delete Array",
        requireText: arr.name,
      });
      if (!ok) return;
      confirm = arr.name;
    } else if (
      action === "remove_member" ||
      action === "stop" ||
      action === "add_member" ||
      action === "add_spare" ||
      action === "repair"
    ) {
      const ok = await confirmAction({
        title: `${labels[action]}?`,
        description:
          action === "remove_member"
            ? `${device} is marked failed and removed from ${arr.name}. Redundancy drops until a replacement disk rebuilds.`
            : action === "stop"
              ? `${arr.device} goes offline until it is assembled again.`
              : `${device} is erased and added to ${arr.name}.`,
        target: device || arr.device,
        category: "RAID",
        tone: action === "stop" ? "warning" : "danger",
        confirmLabel: `Yes, ${labels[action]}`,
      });
      if (!ok) return;
    }
    await run(`arr:${arr.id}:${action}`, title, () =>
      storageApi.raidArrayAction({ array_id: arr.id, action, device, confirm }),
    );
  };

  // ------------------------------------------------------------------
  // Hardware controller actions
  // ------------------------------------------------------------------

  const ctrlAction = async (
    ctrl: RaidController,
    action: RaidControllerAction,
    opts: { drives?: string[]; vd?: string; level?: string; name?: string } = {},
  ) => {
    let confirm = "";
    if (action === "delete_vd") {
      confirm = `VD${opts.vd}`;
      const ok = await confirmAction({
        title: `Delete virtual drive ${opts.vd}?`,
        description: `All data on virtual drive ${opts.vd} of ${ctrl.model} is destroyed. Make sure the OS is not installed on it.`,
        target: `${ctrl.id} / VD ${opts.vd}`,
        category: "Hardware RAID",
        impact: "This cannot be undone.",
        tone: "danger",
        confirmLabel: "Yes, Delete Virtual Drive",
        requireText: confirm,
      });
      if (!ok) return;
    } else if (action === "create_vd") {
      confirm = opts.name || "CREATE";
      const ok = await confirmAction({
        title: `Create ${levelLabel(opts.level || "")} virtual drive?`,
        description: `The selected drives are initialized as a new ${levelLabel(opts.level || "")} virtual drive on ${ctrl.model}.`,
        target: (opts.drives || []).join(", "),
        category: "Hardware RAID",
        impact: "Any data left on the selected drives is erased.",
        tone: "danger",
        confirmLabel: "Yes, Create",
        requireText: confirm,
      });
      if (!ok) return;
    }
    const key = `ctrl:${ctrl.id}:${action}:${opts.vd || (opts.drives || []).join(",")}`;
    await run(key, `${action.replace(/_/g, " ")} — ${ctrl.model}`, () =>
      storageApi.raidControllerAction({ controller_id: ctrl.id, action, confirm, ...opts }),
    );
    if (action === "create_vd") setSelectedPds((p) => ({ ...p, [ctrl.id]: [] }));
  };

  const summary = data?.summary;

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-border bg-card p-5 shadow-card">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Layers className="size-5 text-cyan" />
              <h2 className="text-lg font-semibold">RAID Management</h2>
              {sw && <Pill tone="primary">{sw.engine_label}</Pill>}
              {data && !data.privileged && <Pill tone="warning">Read-only scan (not root)</Pill>}
            </div>
            <p className="text-sm text-muted-foreground">
              Build and maintain software RAID arrays and manage hardware RAID controllers
              (Broadcom/LSI MegaRAID, Dell PERC, HPE Smart Array, Adaptec): virtual drives, hot
              spares, rebuilds, locate LEDs and consistency checks.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => load(false)} disabled={loading}>
            <RefreshCw className={cn("size-4", loading && "animate-spin")} />
            Rescan RAID
          </Button>
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {[
            {
              label: "Software RAID Arrays",
              value: summary?.software_arrays ?? 0,
              sub: sw?.engine || "—",
            },
            {
              label: "Hardware Controllers",
              value: summary?.hardware_controllers ?? 0,
              sub: `${summary?.virtual_drives ?? 0} virtual drives`,
            },
            {
              label: "Degraded / Unhealthy",
              value: summary?.degraded ?? 0,
              sub: "Arrays & virtual drives",
              tone: (summary?.degraded ?? 0) > 0 ? "text-destructive" : "text-success",
            },
            {
              label: "Free Disks for RAID",
              value: summary?.available_disks ?? 0,
              sub: "Unmounted, not in use",
              tone: "text-cyan",
            },
          ].map((t) => (
            <div key={t.label} className="rounded-lg border border-border/70 bg-secondary/30 p-3">
              <div className="text-xs text-muted-foreground">{t.label}</div>
              <div className={cn("mt-1 font-mono text-xl font-bold", t.tone)}>{t.value}</div>
              <div className="text-[11px] text-muted-foreground">{t.sub}</div>
            </div>
          ))}
        </div>

        {(data?.warnings || []).map((w) => (
          <div key={w} className="mt-3 flex items-center gap-2 text-xs text-warning">
            <AlertTriangle className="size-3.5" /> {w}
          </div>
        ))}
      </div>

      {terminalHint && (
        <div className="rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm">
          <div className="flex items-center gap-2 font-semibold text-warning">
            <ShieldAlert className="size-4" />
            Elevated Privileges Required — {terminalHint.title}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Run this in your host terminal (or Web Terminal) as root / Administrator, then click
            Rescan RAID:
          </p>
          <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded bg-background/80 p-2.5 font-mono text-xs text-foreground">
            {terminalHint.command}
          </pre>
        </div>
      )}

      {/* Software RAID */}
      <div className="rounded-xl border border-border bg-card p-5 shadow-card">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold">Software RAID Arrays</h3>
            <p className="text-xs text-muted-foreground">
              {sw?.engine === "mdadm" && "Linux md RAID 0 / 1 / 5 / 6 / 10 managed with mdadm."}
              {sw?.engine === "appleraid" &&
                "macOS AppleRAID mirror, stripe and concatenated sets (external disks only)."}
              {sw?.engine === "storage_spaces" &&
                "Windows Storage Spaces pools with simple, mirror or parity resiliency."}
            </p>
          </div>
          <div className="flex gap-2">
            {sw?.actions.includes("assemble") && (
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() =>
                  run("assemble", "Assemble arrays", () =>
                    storageApi.raidArrayAction({ action: "assemble" }),
                  )
                }
              >
                <Activity className="size-3.5" /> Assemble All
              </Button>
            )}
            <Button
              size="sm"
              disabled={!sw?.available || freeDisks.length === 0}
              onClick={() => setCreateOpen(true)}
            >
              <Plus className="size-3.5" /> Create RAID Array
            </Button>
          </div>
        </div>

        {sw && !sw.available && sw.install_hint && (
          <div className="mb-4 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs">
            <div className="font-semibold text-warning">RAID tooling not available</div>
            <pre className="mt-1 font-mono text-foreground">{sw.install_hint}</pre>
          </div>
        )}

        {loading && !data ? (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Scanning RAID arrays and controllers...
          </div>
        ) : (sw?.arrays || []).length === 0 ? (
          <div className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
            No software RAID arrays yet.{" "}
            {freeDisks.length > 0
              ? "Click “Create RAID Array” to build one from free disks."
              : "Connect two or more free disks to build one."}
          </div>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {sw!.arrays.map((arr) => {
              const isBusy = busy?.startsWith(`arr:${arr.id}:`);
              const sel = addDevice[arr.id] || "";
              return (
                <div
                  key={arr.id}
                  className={cn(
                    "space-y-3 rounded-xl border p-4",
                    arr.degraded
                      ? "border-destructive/40 bg-destructive/[0.04]"
                      : "border-border bg-secondary/20",
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold">{arr.name}</span>
                        <Pill tone="primary">{levelLabel(arr.level)}</Pill>
                        <Pill tone={arr.degraded ? "danger" : arr.healthy ? "success" : "warning"}>
                          {arr.degraded ? "Degraded" : arr.state}
                        </Pill>
                      </div>
                      <div className="mt-0.5 truncate font-mono text-xs text-muted-foreground">
                        {arr.device}
                        {arr.pool && ` · pool ${arr.pool}`}
                        {arr.mountpoint && ` → ${arr.mountpoint}`}
                      </div>
                    </div>
                    <span className="shrink-0 font-mono text-sm font-semibold">
                      {arr.size_formatted}
                    </span>
                  </div>

                  {arr.sync_percent !== null && arr.sync_percent !== undefined && (
                    <div className="space-y-1">
                      <div className="flex justify-between text-xs">
                        <span className="capitalize text-muted-foreground">
                          {arr.sync_action} in progress
                        </span>
                        <span className="font-mono">{arr.sync_percent}%</span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-secondary">
                        <div
                          className="h-full rounded-full bg-cyan transition-all"
                          style={{ width: `${arr.sync_percent}%` }}
                        />
                      </div>
                    </div>
                  )}

                  <div className="space-y-1">
                    {arr.members.map((m) => (
                      <div
                        key={m.device}
                        className="flex items-center justify-between gap-2 rounded-md bg-background/50 px-2.5 py-1.5 text-xs"
                      >
                        <span className="truncate font-mono">{m.label || m.device}</span>
                        <div className="flex items-center gap-1.5">
                          <Pill tone={ROLE_TONE[m.role] || "muted"}>
                            {m.role === "active" ? m.state || "active" : m.role}
                          </Pill>
                          {sw!.actions.includes("remove_member") && (
                            <Button
                              size="icon"
                              variant="ghost"
                              className="size-6 text-warning hover:text-warning"
                              title="Fail & remove this disk"
                              disabled={Boolean(isBusy)}
                              onClick={() => arrayAction(arr, "remove_member", m.device)}
                            >
                              <UserMinus className="size-3.5" />
                            </Button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>

                  {(sw!.actions.includes("add_member") || sw!.actions.includes("add_spare")) &&
                    freeDisks.length > 0 && (
                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          aria-label={`Disk to add to ${arr.name}`}
                          className={cn(inputCls, "h-8 min-w-0 flex-1 text-xs")}
                          value={sel}
                          onChange={(e) =>
                            setAddDevice((p) => ({ ...p, [arr.id]: e.target.value }))
                          }
                        >
                          <option value="">Select a free disk…</option>
                          {freeDisks.map((d) => (
                            <option key={d.device} value={d.device}>
                              {d.device} — {d.label}
                            </option>
                          ))}
                        </select>
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={!sel || Boolean(isBusy)}
                          onClick={() => arrayAction(arr, "add_member", sel)}
                        >
                          <UserPlus className="size-3.5" /> Add / Replace
                        </Button>
                        {sw!.actions.includes("add_spare") && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={!sel || Boolean(isBusy)}
                            onClick={() => arrayAction(arr, "add_spare", sel)}
                          >
                            Spare
                          </Button>
                        )}
                        {sw!.actions.includes("repair") && arr.level === "raid1" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={!sel || Boolean(isBusy)}
                            onClick={() => arrayAction(arr, "repair", sel)}
                          >
                            <Wrench className="size-3.5" /> Repair
                          </Button>
                        )}
                      </div>
                    )}

                  <div className="flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
                    {sw!.actions.includes("check") && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={Boolean(isBusy)}
                        onClick={() => arrayAction(arr, "check")}
                      >
                        {isBusy ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <ShieldCheck className="size-3.5" />
                        )}
                        {sw!.engine === "storage_spaces" ? "Repair / Resync" : "Check (Scrub)"}
                      </Button>
                    )}
                    {sw!.actions.includes("stop") && (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={Boolean(isBusy) || Boolean(arr.mountpoint)}
                        onClick={() => arrayAction(arr, "stop")}
                      >
                        <Square className="size-3.5" /> Stop
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto text-destructive hover:text-destructive"
                      disabled={Boolean(isBusy) || Boolean(arr.mountpoint)}
                      title={arr.mountpoint ? "Unmount the array first" : "Delete array"}
                      onClick={() => arrayAction(arr, "delete")}
                    >
                      <Trash2 className="size-3.5" /> Delete
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {(sw?.candidates || []).length > 0 && (
          <details className="mt-4 rounded-lg border border-border/70 bg-secondary/10 p-3 text-sm">
            <summary className="cursor-pointer text-xs font-semibold text-muted-foreground">
              Disks seen by the RAID scanner ({freeDisks.length} free of {sw!.candidates.length})
            </summary>
            <div className="mt-2 space-y-1">
              {sw!.candidates.map((c) => (
                <div
                  key={c.device}
                  className="flex flex-wrap items-center justify-between gap-2 text-xs"
                >
                  <span className="font-mono">{c.device}</span>
                  <span className="flex-1 truncate text-muted-foreground">{c.label}</span>
                  {c.available ? (
                    <Pill tone="success">Free</Pill>
                  ) : (
                    <span className="text-muted-foreground">{c.reason}</span>
                  )}
                </div>
              ))}
            </div>
          </details>
        )}
      </div>

      {/* Hardware RAID controllers */}
      <div className="rounded-xl border border-border bg-card p-5 shadow-card">
        <div className="mb-4">
          <h3 className="text-base font-semibold">Hardware RAID Controllers</h3>
          <p className="text-xs text-muted-foreground">
            Detected through vendor CLIs: storcli / perccli (LSI, Broadcom, Dell PERC), ssacli (HPE
            Smart Array) and arcconf (Adaptec / Microchip).
          </p>
        </div>

        {(data?.unmanaged_controllers || []).map((u, i) => (
          <div
            key={i}
            className="mb-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs"
          >
            <div className="flex items-center gap-2 font-semibold text-warning">
              <Cpu className="size-3.5" /> {u.vendor} detected: {u.description}
            </div>
            <p className="mt-1 text-muted-foreground">
              {u.tool ? `Install ${u.tool} to manage it here. ` : ""}
              {u.install_hint}
            </p>
          </div>
        ))}

        {(data?.controllers || []).length === 0 ? (
          <div className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
            No managed hardware RAID controller found. Install your controller's CLI (storcli64,
            perccli64, ssacli or arcconf) and rescan.
          </div>
        ) : (
          <div className="space-y-5">
            {data!.controllers.map((ctrl) => {
              const sel = selectedPds[ctrl.id] || [];
              const form = vdForm[ctrl.id] || {
                level: ctrl.supported_levels[1] || ctrl.supported_levels[0] || "raid1",
                name: "",
              };
              const can = (a: RaidControllerAction) => ctrl.actions.includes(a);
              const togglePd = (id: string) =>
                setSelectedPds((p) => ({
                  ...p,
                  [ctrl.id]: sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id],
                }));
              return (
                <div
                  key={ctrl.id}
                  className="space-y-4 rounded-xl border border-border bg-secondary/20 p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Cpu className="size-4 text-cyan" />
                        <span className="font-semibold">{ctrl.model}</span>
                        <Pill tone={ctrl.healthy ? "success" : "danger"}>{ctrl.status}</Pill>
                        <Pill tone="muted">{ctrl.vendor}</Pill>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                        {ctrl.tool_name} · controller {ctrl.index}
                        {ctrl.serial && ` · S/N ${ctrl.serial}`}
                        {ctrl.firmware && ` · FW ${ctrl.firmware}`}
                      </div>
                    </div>
                    {ctrl.battery && (
                      <span className="rounded bg-secondary px-2 py-1 text-[11px]">
                        {ctrl.battery.type}:{" "}
                        <span className="font-semibold">{ctrl.battery.state || "—"}</span>
                      </span>
                    )}
                  </div>

                  {/* Virtual drives */}
                  <div>
                    <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Virtual / Logical Drives
                    </div>
                    {ctrl.virtual_drives.length === 0 ? (
                      <div className="text-xs text-muted-foreground">
                        No virtual drives configured.
                      </div>
                    ) : (
                      <div className="space-y-1">
                        {ctrl.virtual_drives.map((vd) => (
                          <div
                            key={vd.id}
                            className="flex flex-wrap items-center gap-2 rounded-md bg-background/50 px-2.5 py-1.5 text-xs"
                          >
                            <span className="font-mono font-semibold">VD {vd.id}</span>
                            <span className="truncate">{vd.name}</span>
                            <Pill tone="primary">{levelLabel(vd.level)}</Pill>
                            <Pill tone={vd.healthy ? "success" : "danger"}>{vd.state}</Pill>
                            <span className="font-mono text-muted-foreground">
                              {vd.size_formatted}
                            </span>
                            <div className="ml-auto flex gap-1">
                              {can("consistency_check") && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="h-7"
                                  disabled={busy !== null}
                                  onClick={() =>
                                    ctrlAction(ctrl, "consistency_check", { vd: vd.id })
                                  }
                                >
                                  <ShieldCheck className="size-3.5" /> Check
                                </Button>
                              )}
                              {can("delete_vd") && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="h-7 text-destructive hover:text-destructive"
                                  disabled={busy !== null}
                                  onClick={() => ctrlAction(ctrl, "delete_vd", { vd: vd.id })}
                                >
                                  <Trash2 className="size-3.5" />
                                </Button>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Physical drives */}
                  <div>
                    <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Physical Drives
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="border-b border-border text-left text-muted-foreground">
                            <th className="w-8 px-2 py-1.5" />
                            <th className="px-2 py-1.5">Slot</th>
                            <th className="px-2 py-1.5">State</th>
                            <th className="px-2 py-1.5">Size</th>
                            <th className="px-2 py-1.5">Type</th>
                            <th className="px-2 py-1.5">Model</th>
                            <th className="px-2 py-1.5 text-right">Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {ctrl.physical_drives.map((pd) => (
                            <tr key={pd.id} className="border-b border-border/40 last:border-0">
                              <td className="px-2 py-1.5">
                                {pd.unconfigured && (
                                  <input
                                    type="checkbox"
                                    aria-label={`Select drive ${pd.id}`}
                                    checked={sel.includes(pd.id)}
                                    onChange={() => togglePd(pd.id)}
                                  />
                                )}
                              </td>
                              <td className="px-2 py-1.5 font-mono">{pd.slot}</td>
                              <td className="px-2 py-1.5">
                                <Pill
                                  tone={
                                    pd.failed
                                      ? "danger"
                                      : pd.rebuilding
                                        ? "warning"
                                        : pd.hot_spare
                                          ? "primary"
                                          : pd.unconfigured
                                            ? "muted"
                                            : "success"
                                  }
                                >
                                  {pd.state}
                                </Pill>
                              </td>
                              <td className="px-2 py-1.5 font-mono">{pd.size_formatted}</td>
                              <td className="px-2 py-1.5">
                                {[pd.interface, pd.media].filter(Boolean).join(" ")}
                              </td>
                              <td className="max-w-[180px] truncate px-2 py-1.5">{pd.model}</td>
                              <td className="px-2 py-1.5">
                                <div className="flex justify-end gap-1">
                                  {can("hotspare_add") && pd.unconfigured && (
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      className="h-7"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        ctrlAction(ctrl, "hotspare_add", { drives: [pd.id] })
                                      }
                                    >
                                      Make Spare
                                    </Button>
                                  )}
                                  {can("hotspare_remove") && pd.hot_spare && (
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      className="h-7"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        ctrlAction(ctrl, "hotspare_remove", { drives: [pd.id] })
                                      }
                                    >
                                      Unset Spare
                                    </Button>
                                  )}
                                  {can("locate_start") && (
                                    <Button
                                      size="icon"
                                      variant="ghost"
                                      className="size-7"
                                      title="Blink locate LED"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        ctrlAction(ctrl, "locate_start", { drives: [pd.id] })
                                      }
                                    >
                                      <Lightbulb className="size-3.5 text-warning" />
                                    </Button>
                                  )}
                                  {can("locate_stop") && (
                                    <Button
                                      size="icon"
                                      variant="ghost"
                                      className="size-7"
                                      title="Stop locate LED"
                                      disabled={busy !== null}
                                      onClick={() =>
                                        ctrlAction(ctrl, "locate_stop", { drives: [pd.id] })
                                      }
                                    >
                                      <LightbulbOff className="size-3.5" />
                                    </Button>
                                  )}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {can("create_vd") && ctrl.physical_drives.some((p) => p.unconfigured) && (
                    <div className="flex flex-wrap items-end gap-2 rounded-lg border border-dashed border-border p-3">
                      <div className="text-xs text-muted-foreground">
                        <div className="font-semibold text-foreground">Create virtual drive</div>
                        {sel.length} unconfigured drive(s) selected
                      </div>
                      <select
                        aria-label="RAID level"
                        className={cn(inputCls, "h-8 w-32 text-xs")}
                        value={form.level}
                        onChange={(e) =>
                          setVdForm((p) => ({
                            ...p,
                            [ctrl.id]: { ...form, level: e.target.value },
                          }))
                        }
                      >
                        {ctrl.supported_levels.map((l) => (
                          <option key={l} value={l}>
                            {levelLabel(l)}
                          </option>
                        ))}
                      </select>
                      <input
                        aria-label="Virtual drive name"
                        className={cn(inputCls, "h-8 w-40 text-xs")}
                        placeholder="Name (optional)"
                        value={form.name}
                        onChange={(e) =>
                          setVdForm((p) => ({ ...p, [ctrl.id]: { ...form, name: e.target.value } }))
                        }
                      />
                      <Button
                        size="sm"
                        disabled={sel.length === 0 || busy !== null}
                        onClick={() =>
                          ctrlAction(ctrl, "create_vd", {
                            drives: sel,
                            level: form.level,
                            ...(form.name ? { name: form.name } : {}),
                          })
                        }
                      >
                        <Plus className="size-3.5" /> Create
                      </Button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {sw && (
        <CreateArrayDialog
          open={createOpen}
          onOpenChange={setCreateOpen}
          overview={data!}
          busy={busy === "create"}
          onCreate={async (payload) => {
            const ok = await confirmAction({
              title: `Create ${payload.level.toUpperCase()} array “${payload.name}”?`,
              description: `Every selected disk is erased and joined into a new array.`,
              target: [...payload.devices, ...payload.spares.map((s) => `${s} (spare)`)].join(", "),
              category: "RAID",
              impact: "All existing data on the selected disks is permanently destroyed.",
              tone: "danger",
              confirmLabel: "Yes, Create Array",
              requireText: payload.name,
            });
            if (!ok) return;
            setBusy("create");
            try {
              const res = await storageApi.raidCreate({ ...payload, confirm: payload.name });
              await handleResult(res, `Create array ${payload.name}`);
              if (res.success || res.requires_terminal) setCreateOpen(false);
            } catch (e) {
              toast.error(errMsg(e) || "Failed to create RAID array.");
            } finally {
              setBusy(null);
            }
          }}
        />
      )}
    </div>
  );
}

function CreateArrayDialog({
  open,
  onOpenChange,
  overview,
  busy,
  onCreate,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  overview: RaidOverview;
  busy: boolean;
  onCreate: (p: {
    name: string;
    level: string;
    devices: string[];
    spares: string[];
    filesystem: string;
  }) => void;
}) {
  const sw = overview.software;
  const free = sw.candidates.filter((c) => c.available);
  const [name, setName] = useState("data");
  const [level, setLevel] = useState(
    sw.levels.find((l) => l.redundancy > 0)?.id || sw.levels[0]?.id || "",
  );
  const [roles, setRoles] = useState<Record<string, "member" | "spare" | "">>({});
  const [filesystem, setFilesystem] = useState(sw.filesystems.find(Boolean) || "");

  const levelDef = sw.levels.find((l) => l.id === level);
  const devices = Object.keys(roles).filter((d) => roles[d] === "member");
  const spares = Object.keys(roles).filter((d) => roles[d] === "spare");
  const nameOk = /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(name);
  const enough =
    devices.length >= (levelDef?.min_devices || 1) && !(level === "raid10" && devices.length % 2);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88dvh] w-[calc(100%-2rem)] max-w-xl overflow-y-auto rounded-xl">
        <DialogHeader>
          <DialogTitle>Create RAID Array</DialogTitle>
          <DialogDescription>{sw.engine_label}. The selected disks are erased.</DialogDescription>
        </DialogHeader>

        <div className="space-y-4 text-sm">
          <label className="block space-y-1">
            <span className="text-xs font-semibold">Array name</span>
            <input
              className={cn(inputCls, "font-mono")}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            {!nameOk && (
              <span className="text-xs text-destructive">
                Letters, digits, “-” and “_” only (max 32).
              </span>
            )}
          </label>

          <div className="space-y-1.5">
            <span className="text-xs font-semibold">RAID level</span>
            <div className="grid gap-2 sm:grid-cols-2">
              {sw.levels.map((l) => (
                <button
                  type="button"
                  key={l.id}
                  onClick={() => setLevel(l.id)}
                  className={cn(
                    "rounded-lg border p-2.5 text-left transition-colors",
                    level === l.id
                      ? "border-primary bg-primary/10"
                      : "border-border hover:bg-accent/40",
                  )}
                >
                  <div className="text-xs font-semibold">{l.label}</div>
                  <div className="mt-0.5 text-[11px] text-muted-foreground">{l.description}</div>
                  <div className="mt-1 text-[10px] text-muted-foreground">
                    Min {l.min_devices} disks
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1.5">
            <span className="text-xs font-semibold">
              Disks ({devices.length} member{devices.length === 1 ? "" : "s"}
              {spares.length ? `, ${spares.length} spare` : ""})
            </span>
            {free.map((d) => (
              <div
                key={d.device}
                className="flex items-center justify-between gap-2 rounded-md border border-border/70 px-2.5 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="truncate font-mono">{d.device}</div>
                  <div className="truncate text-muted-foreground">
                    {d.label} {d.warning && <span className="text-warning">· {d.warning}</span>}
                  </div>
                </div>
                <select
                  aria-label={`Role for ${d.device}`}
                  className={cn(inputCls, "h-8 w-28 text-xs")}
                  value={roles[d.device] || ""}
                  onChange={(e) =>
                    setRoles((p) => ({
                      ...p,
                      [d.device]: e.target.value as "member" | "spare" | "",
                    }))
                  }
                >
                  <option value="">Not used</option>
                  <option value="member">Member</option>
                  <option value="spare">Hot spare</option>
                </select>
              </div>
            ))}
          </div>

          {sw.filesystems.length > 1 && (
            <label className="block space-y-1">
              <span className="text-xs font-semibold">Format after creation</span>
              <select
                className={inputCls}
                value={filesystem}
                onChange={(e) => setFilesystem(e.target.value)}
              >
                {sw.filesystems.map((f) => (
                  <option key={f || "none"} value={f}>
                    {f || "Don't format"}
                  </option>
                ))}
              </select>
            </label>
          )}

          {!enough && levelDef && (
            <div className="text-xs text-warning">
              {levelDef.label} needs at least {levelDef.min_devices} member disks
              {level === "raid10" ? " (even number)" : ""}.
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={!nameOk || !enough || busy}
              onClick={() => onCreate({ name, level, devices, spares, filesystem })}
            >
              {busy ? <Loader2 className="size-4 animate-spin" /> : <Layers className="size-4" />}
              Create Array
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
