import { describe, it, expect, beforeEach, vi } from "vitest";
import {
  apiFetch,
  ApiError,
  clearStoredToken,
  getStoredToken,
  setStoredToken,
  UNAUTHORIZED_EVENT,
} from "@/lib/api";

describe("API client & JWT storage", () => {
  beforeEach(() => {
    clearStoredToken();
    vi.restoreAllMocks();
  });

  it("menyimpan, membaca, dan menghapus JWT di localStorage", () => {
    expect(getStoredToken()).toBeNull();
    setStoredToken("jwt-demo-token");
    expect(getStoredToken()).toBe("jwt-demo-token");
    clearStoredToken();
    expect(getStoredToken()).toBeNull();
  });

  it("menyertakan Authorization Bearer header saat token tersedia", async () => {
    setStoredToken("abc.123.xyz");
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => [{ id: 1, name: "Cup" }],
    });
    vi.stubGlobal("fetch", fetchMock);

    const data = await apiFetch<Array<{ id: number; name: string }>>("/api/tournaments");
    expect(data).toHaveLength(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0];
    expect(init.credentials).toBe("include");
    expect((init.headers as Headers).get("Authorization")).toBe("Bearer abc.123.xyz");
  });

  it("melempar ApiError dengan pesan detail dari backend saat HTTP error", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 403,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ detail: "Akses ditolak" }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/api/dashboard", { token: null })).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      message: "Akses ditolak",
    } satisfies Partial<ApiError>);
  });

  it("mem-parsing format error backend FastAPI { error: { message, fields } }", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 422,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({
        error: {
          type: "validation_error",
          message: "Data yang dikirim tidak valid",
          fields: [{ field: "email", message: "Field required" }],
        },
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      apiFetch("/api/auth/login", { method: "POST", token: null, body: JSON.stringify({}) })
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      message: "Data yang dikirim tidak valid: email (Field required)",
    } satisfies Partial<ApiError>);
  });

  it("memicu event battlehub:unauthorized saat 401 pada request ber-token", async () => {
    const handler = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, handler);
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => ({ error: { type: "unauthorized", message: "Token expired" } }),
    });
    vi.stubGlobal("fetch", fetchMock);

    try {
      await expect(apiFetch("/api/auth/me", { token: "expired.jwt" })).rejects.toMatchObject({
        status: 401,
      });
      expect(handler).toHaveBeenCalledTimes(1);

      handler.mockClear();
      await expect(apiFetch("/api/auth/me", { token: null })).rejects.toMatchObject({
        status: 401,
      });
      expect(handler).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener(UNAUTHORIZED_EVENT, handler);
    }
  });
});
