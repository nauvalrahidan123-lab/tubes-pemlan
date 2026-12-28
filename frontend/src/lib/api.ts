const TOKEN_KEY = "battlehub_jwt_v1";
export const UNAUTHORIZED_EVENT = "battlehub:unauthorized";

export function getPublicApiUrl(): string {
  return process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
}

export function getInternalApiUrl(): string {
  return (
    process.env.API_URL_INTERNAL ||
    process.env.NEXT_PUBLIC_API_URL ||
    "http://localhost:8000"
  );
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // ignore storage quota / private mode errors
  }
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore
  }
}

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function extractErrorMessage(data: unknown, status: number): string {
  if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>;

    // Backend handlers.py format: { error: { type, message, fields?: [{ field, message }] } }
    if (obj.error && typeof obj.error === "object") {
      const errObj = obj.error as Record<string, unknown>;
      const baseMsg = typeof errObj.message === "string" ? errObj.message : "";
      if (Array.isArray(errObj.fields) && errObj.fields.length > 0) {
        const formatted = errObj.fields
          .map((f) => {
            if (f && typeof f === "object") {
              const item = f as Record<string, unknown>;
              const field = typeof item.field === "string" ? item.field : "field";
              const msg = typeof item.message === "string" ? item.message : "tidak valid";
              return `${field} (${msg})`;
            }
            return "";
          })
          .filter(Boolean)
          .join(", ");
        if (formatted) {
          return baseMsg ? `${baseMsg}: ${formatted}` : formatted;
        }
      }
      if (baseMsg) return baseMsg;
    }

    if (typeof obj.detail === "string") return obj.detail;
    if (Array.isArray(obj.detail) && obj.detail.length > 0) {
      const first = obj.detail[0] as Record<string, unknown>;
      if (typeof first?.msg === "string") return first.msg;
    }
    if (typeof obj.message === "string") return obj.message;
  }
  return `Permintaan gagal (HTTP ${status})`;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit & {
    token?: string | null;
    internal?: boolean;
    next?: { revalidate?: number | false; tags?: string[] };
  } = {}
): Promise<T> {
  const { token, internal, headers, ...rest } = options;
  const baseUrl = internal ? getInternalApiUrl() : getPublicApiUrl();
  const url = `${baseUrl}${path.startsWith("/") ? path : `/${path}`}`;

  const authToken = token !== undefined ? token : getStoredToken();
  const mergedHeaders = new Headers(headers);
  if (!mergedHeaders.has("Content-Type") && rest.body && typeof rest.body === "string") {
    mergedHeaders.set("Content-Type", "application/json");
  }
  if (authToken) {
    mergedHeaders.set("Authorization", `Bearer ${authToken}`);
  }

  const res = await fetch(url, {
    credentials: "include",
    ...rest,
    headers: mergedHeaders,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const contentType = res.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? await res.json().catch(() => null) : await res.text().catch(() => null);

  if (!res.ok) {
    const hasExplicitToken = Boolean(authToken);
    const isGuestBootstrap = path === "/api/auth/me" && !hasExplicitToken;
    if (
      res.status === 401 &&
      token !== null &&
      !isGuestBootstrap &&
      typeof window !== "undefined"
    ) {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    }
    throw new ApiError(res.status, extractErrorMessage(payload, res.status), payload);
  }

  return payload as T;
}
