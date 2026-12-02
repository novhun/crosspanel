import { useEffect, useState, useRef } from "react";
import { systemApi } from "@/api/system.api";
import { SystemStatus } from "@/types/system.types";

export interface SystemMetricPoint {
  t: number;
  cpu: number;
  ram: number;
  disk: number;
}

export function useSystemStats(pollingIntervalMs: number = 2500) {
  const [stats, setStats] = useState<SystemStatus | null>(null);
  const [history, setHistory] = useState<SystemMetricPoint[]>([]);
  const [isLive, setIsLive] = useState<boolean>(false);
  const [isError, setIsError] = useState<boolean>(false);
  const tickRef = useRef<number>(0);

  const fetchTelemetry = async () => {
    try {
      const data = await systemApi.getStatus();
      setStats(data);
      setIsLive(true);
      setIsError(false);

      tickRef.current += 1;
      setHistory((prev) => [
        ...prev.slice(-19),
        {
          t: tickRef.current,
          cpu: Math.round(data.cpu_percent),
          ram: Math.round(data.ram_percent),
          disk: Math.round(data.disk_percent),
        },
      ]);
    } catch {
      setIsLive(false);
      setIsError(true);
    }
  };

  useEffect(() => {
    if (import.meta.env.MODE === "test") return;
    fetchTelemetry();
    const interval = setInterval(fetchTelemetry, pollingIntervalMs);
    return () => clearInterval(interval);
  }, [pollingIntervalMs]);

  return {
    stats,
    history,
    isLive,
    isError,
    refetch: fetchTelemetry,
  };
}
