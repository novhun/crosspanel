import { useEffect, useRef } from "react";

const CHANNEL_NAME = "crosspanel_realtime_sync";
const STORAGE_KEY = "cp_realtime_sync_ping";
const BASE_URL = (import.meta.env["VITE_API_URL"] as string) || "/api";

export interface SyncSignal {
  entity: "deployment" | "website" | "env" | string;
  action: string;
  ts: number;
}

export function broadcastSync(entity: SyncSignal["entity"], action: string): void {
  if (typeof window === "undefined" || import.meta.env.MODE === "test") return;
  const payload: SyncSignal = { entity, action, ts: Date.now() };
  try {
    if ("BroadcastChannel" in window) {
      const ch = new BroadcastChannel(CHANNEL_NAME);
      ch.postMessage(payload);
      ch.close();
    }
  } catch {
    // Ignore BroadcastChannel restriction
  }
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
  } catch {
    // Ignore storage quota error
  }
}

export function useCrossPanelSync(onSync: (signal?: SyncSignal) => void): void {
  const callbackRef = useRef(onSync);
  callbackRef.current = onSync;

  useEffect(() => {
    if (typeof window === "undefined" || import.meta.env.MODE === "test") return;

    let timer: number | null = null;
    const trigger = (signal?: SyncSignal) => {
      if (timer !== null) window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        callbackRef.current(signal);
      }, 60);
    };

    let bc: BroadcastChannel | null = null;
    if ("BroadcastChannel" in window) {
      try {
        bc = new BroadcastChannel(CHANNEL_NAME);
        bc.onmessage = (ev: MessageEvent) => {
          trigger(ev.data as SyncSignal);
        };
      } catch {
        bc = null;
      }
    }

    const onStorage = (ev: StorageEvent) => {
      if (ev.key === STORAGE_KEY && ev.newValue) {
        try {
          trigger(JSON.parse(ev.newValue) as SyncSignal);
        } catch {
          trigger();
        }
      }
    };

    const onFocus = () => {
      trigger({ entity: "focus", action: "refresh", ts: Date.now() });
    };

    window.addEventListener("storage", onStorage);
    window.addEventListener("focus", onFocus);

    let es: EventSource | null = null;
    const token = localStorage.getItem("cp_token");
    if (token && "EventSource" in window) {
      try {
        const sseUrl = `${BASE_URL}/deploy/sync/events?token=${encodeURIComponent(token)}`;
        es = new EventSource(sseUrl);
        let firstSeen = false;
        es.addEventListener("sync", (ev) => {
          // Skip initial snapshot event on connect
          if (!firstSeen) {
            firstSeen = true;
            return;
          }
          try {
            const parsed = JSON.parse((ev as MessageEvent).data || "{}") as SyncSignal;
            trigger(parsed);
          } catch {
            trigger();
          }
        });
      } catch {
        es = null;
      }
    }

    return () => {
      if (timer !== null) window.clearTimeout(timer);
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("focus", onFocus);
      try {
        bc?.close();
      } catch {
        // Ignore
      }
      try {
        es?.close();
      } catch {
        // Ignore
      }
    };
  }, []);
}
