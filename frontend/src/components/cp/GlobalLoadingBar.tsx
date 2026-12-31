import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useIsFetching, useIsMutating } from "@tanstack/react-query";
import { useRouter, useRouterState } from "@tanstack/react-router";
import { loadingBar } from "@/lib/loadingBar";

const isTestMode = import.meta.env.MODE === "test";

/**
 * Global top loading bar that responds smoothly to:
 * 1. Route navigations across all pages (TanStack Router)
 * 2. Any non-silent API request / query / mutation (apiClient)
 * 3. TanStack React Query fetches & mutations
 */
export function GlobalLoadingBar() {
  const router = useRouter();
  const isFetching = useIsFetching();
  const isMutating = useIsMutating();
  const routerState = useRouterState({
    select: (s) => ({
      isLoading: s.isLoading || s.status === "pending",
      href: s.location.href,
    }),
  });
  const snap = useSyncExternalStore(
    loadingBar.subscribe,
    loadingBar.getSnapshot,
    loadingBar.getSnapshot,
  );

  const [visible, setVisible] = useState(false);
  const [progress, setProgress] = useState(0);
  const [fading, setFading] = useState(false);

  const prevHrefRef = useRef<string>(routerState.href);
  const navPulseActiveRef = useRef(false);
  const navPulseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const trickleTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const finishTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [navPulseTick, setNavPulseTick] = useState(0);

  // Subscribe to TanStack Router navigation lifecycle
  useEffect(() => {
    if (isTestMode) return;
    const unsubBeforeNav = router.subscribe("onBeforeNavigate", ({ fromLocation, toLocation }) => {
      if (fromLocation?.href !== toLocation.href) {
        loadingBar.navigationStart();
      }
    });
    const unsubBeforeLoad = router.subscribe("onBeforeLoad", ({ pathChanged }) => {
      if (pathChanged) {
        loadingBar.navigationStart();
      }
    });
    const unsubResolved = router.subscribe("onResolved", () => {
      loadingBar.navigationEnd();
    });
    return () => {
      unsubBeforeNav();
      unsubBeforeLoad();
      unsubResolved();
    };
  }, [router]);

  // Ensure every page switch gives crisp minimum feedback even when the route resolves synchronously
  useEffect(() => {
    if (isTestMode) return;
    if (prevHrefRef.current !== routerState.href) {
      prevHrefRef.current = routerState.href;
      navPulseActiveRef.current = true;
      setNavPulseTick((t) => t + 1);
      if (navPulseTimerRef.current) clearTimeout(navPulseTimerRef.current);
      navPulseTimerRef.current = setTimeout(() => {
        navPulseActiveRef.current = false;
        setNavPulseTick((t) => t + 1);
      }, 280);
    }
  }, [routerState.href]);

  // Also clear nav pulse timer on unmount
  useEffect(() => {
    return () => {
      if (navPulseTimerRef.current) clearTimeout(navPulseTimerRef.current);
      if (trickleTimerRef.current) clearInterval(trickleTimerRef.current);
      if (finishTimerRef.current) clearTimeout(finishTimerRef.current);
      if (hideTimerRef.current) clearTimeout(hideTimerRef.current);
    };
  }, []);

  const isBusy =
    !isTestMode &&
    (snap.activeRequests > 0 ||
      snap.navigating ||
      navPulseActiveRef.current ||
      routerState.isLoading ||
      isFetching > 0 ||
      isMutating > 0);

  useEffect(() => {
    if (isTestMode) return;

    if (isBusy) {
      if (finishTimerRef.current) {
        clearTimeout(finishTimerRef.current);
        finishTimerRef.current = null;
      }
      if (hideTimerRef.current) {
        clearTimeout(hideTimerRef.current);
        hideTimerRef.current = null;
      }
      setFading(false);
      setVisible(true);
      setProgress((prev) => (prev < 18 || prev >= 100 ? 18 : prev));

      if (!trickleTimerRef.current) {
        trickleTimerRef.current = setInterval(() => {
          setProgress((prev) => {
            if (prev >= 92) return prev;
            const step =
              prev < 35 ? 11 : prev < 60 ? 6 : prev < 80 ? 3 : 1.2;
            return Math.min(92, Number((prev + step).toFixed(1)));
          });
        }, 160);
      }
    } else if (visible) {
      if (trickleTimerRef.current) {
        clearInterval(trickleTimerRef.current);
        trickleTimerRef.current = null;
      }
      // Small debounce so rapid sequential requests don't flicker
      finishTimerRef.current = setTimeout(() => {
        setProgress(100);
        hideTimerRef.current = setTimeout(() => {
          setFading(true);
          hideTimerRef.current = setTimeout(() => {
            setVisible(false);
            setFading(false);
            setProgress(0);
          }, 220);
        }, 150);
      }, 90);
    }
  }, [isBusy, visible, navPulseTick, snap.pulseCount]);

  if (!visible) return null;

  return (
    <div
      role="progressbar"
      aria-label="Loading page or query"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(progress)}
      className={`pointer-events-none fixed inset-x-0 top-0 z-[100] h-[3px] overflow-hidden transition-opacity duration-200 ${
        fading ? "opacity-0" : "opacity-100"
      }`}
    >
      <div className="h-full w-full bg-primary/15">
        <div
          className="relative h-full bg-gradient-to-r from-primary via-cyan to-primary transition-[width] duration-200 ease-out"
          style={{ width: `${progress}%` }}
        >
          <span className="absolute right-0 top-0 h-full w-20 bg-gradient-to-r from-transparent to-white/60 shadow-[0_0_12px_2px_var(--color-cyan)]" />
        </div>
      </div>
    </div>
  );
}
