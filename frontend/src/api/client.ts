import { ApiError } from "@/types/api.types";
import { loadingBar } from "@/lib/loadingBar";

const BASE_URL = (import.meta.env["VITE_API_URL"] as string) || "/api";

interface RequestOptions extends RequestInit {
  timeoutMs?: number | undefined;
  silent?: boolean | undefined;
}

const SILENT_POLL_PATH_PREFIXES = [
  "/tasks",
  "/info",
  "/system/status",
  "/system/io-stats",
];

function isSilentBackgroundPoll(endpoint: string, method: string, explicitSilent?: boolean): boolean {
  if (explicitSilent !== undefined) return explicitSilent;
  if (method.toUpperCase() !== "GET") return false;
  const pathOnly = endpoint.split("?")[0] || endpoint;
  return SILENT_POLL_PATH_PREFIXES.some(
    (prefix) => pathOnly === prefix || pathOnly.startsWith(`${prefix}/`)
  );
}

function extractErrorMessage(errorDetail: unknown, fallback: string): string {
  if (typeof errorDetail === "string" && errorDetail.trim()) {
    return errorDetail.trim();
  }
  if (errorDetail && typeof errorDetail === "object") {
    const obj = errorDetail as Record<string, unknown>;
    const detail = obj["detail"];
    if (typeof detail === "string" && detail.trim()) {
      return detail.trim();
    }
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const inner = detail as Record<string, unknown>;
      if (typeof inner["message"] === "string" && inner["message"].trim()) {
        return inner["message"].trim();
      }
      if (typeof inner["detail"] === "string" && inner["detail"].trim()) {
        return inner["detail"].trim();
      }
    }
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((item: unknown) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as Record<string, unknown>)["msg"]);
          }
          return JSON.stringify(item);
        })
        .join("; ");
    }
    const msg = obj["message"];
    if (typeof msg === "string" && msg.trim()) {
      return msg.trim();
    }
  }
  return fallback;
}

async function request<T>(endpoint: string, options: RequestOptions = {}): Promise<T> {
  const { timeoutMs = 60000, silent, headers, ...customConfig } = options;

  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);

  const cleanEndpoint = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
  const url = `${BASE_URL}${cleanEndpoint}`;
  const method = String(customConfig.method || "GET").toUpperCase();
  const trackLoading =
    typeof window !== "undefined" &&
    import.meta.env.MODE !== "test" &&
    !isSilentBackgroundPoll(cleanEndpoint, method, silent);

  const token = typeof window !== "undefined" ? localStorage.getItem("cp_token") : null;

  const config: RequestInit = {
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    signal: controller.signal,
    ...customConfig,
  };

  if (trackLoading) loadingBar.requestStart();

  try {
    const response = await fetch(url, config);
    clearTimeout(id);

    if (!response.ok) {
      if (
        response.status === 401 &&
        import.meta.env.MODE !== "test" &&
        typeof window !== "undefined" &&
        !cleanEndpoint.startsWith("/auth/login")
      ) {
        localStorage.removeItem("cp_token");
        localStorage.removeItem("cp_user");
        if (window.location.pathname !== "/login") {
          window.location.href = "/login";
        }
      }

      let errorDetail: unknown;
      const rawText = await response.text().catch(() => "");
      if (rawText) {
        try {
          errorDetail = JSON.parse(rawText);
        } catch {
          errorDetail = rawText;
        }
      }

      const error: ApiError = {
        status: response.status,
        message: extractErrorMessage(
          errorDetail,
          response.statusText || `Request failed with status ${response.status}`
        ),
        detail: errorDetail,
      };
      throw error;
    }

    if (response.status === 204) {
      return {} as T;
    }

    return (await response.json()) as T;
  } catch (err: unknown) {
    clearTimeout(id);
    if ((err as Error)?.name === "AbortError") {
      throw {
        status: 408,
        message: "Request timed out",
      } as ApiError;
    }
    throw err;
  } finally {
    if (trackLoading) loadingBar.requestEnd();
  }
}

export const apiClient = {
  get: <T>(endpoint: string, options?: RequestOptions) =>
    request<T>(endpoint, { method: "GET", ...options }),

  post: <T>(endpoint: string, body?: unknown, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: "POST",
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      ...options,
    }),

  put: <T>(endpoint: string, body?: unknown, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: "PUT",
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      ...options,
    }),

  patch: <T>(endpoint: string, body?: unknown, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: "PATCH",
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      ...options,
    }),

  delete: <T>(endpoint: string, options?: RequestOptions) =>
    request<T>(endpoint, { method: "DELETE", ...options }),
};
