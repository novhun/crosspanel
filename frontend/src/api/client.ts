import { ApiError } from "@/types/api.types";

const BASE_URL = (import.meta.env.VITE_API_URL as string) || "/api";

interface RequestOptions extends RequestInit {
  timeoutMs?: number;
}

async function request<T>(endpoint: string, options: RequestOptions = {}): Promise<T> {
  const { timeoutMs = 60000, headers, ...customConfig } = options;

  const controller = new AbortController();
  const id = setTimeout(() => controller.abort(), timeoutMs);

  const cleanEndpoint = endpoint.startsWith("/") ? endpoint : `/${endpoint}`;
  const url = `${BASE_URL}${cleanEndpoint}`;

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
      try {
        errorDetail = await response.json();
      } catch {
        errorDetail = await response.text();
      }

      const error: ApiError = {
        status: response.status,
        message: response.statusText || `Request failed with status ${response.status}`,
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
  }
}

export const apiClient = {
  get: <T>(endpoint: string, options?: RequestOptions) =>
    request<T>(endpoint, { method: "GET", ...options }),

  post: <T>(endpoint: string, body?: unknown, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  put: <T>(endpoint: string, body?: unknown, options?: RequestOptions) =>
    request<T>(endpoint, {
      method: "PUT",
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  delete: <T>(endpoint: string, options?: RequestOptions) =>
    request<T>(endpoint, { method: "DELETE", ...options }),
};
