"use client";

import { useEffect, useRef, useState } from "react";
import type { Socket } from "socket.io-client";
import { Pause, Play, Trash2 } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { createBattleHubSocket } from "@/lib/ws";

interface EventItem {
  id: string;
  event: string;
  raw: unknown;
  summary: string;
  at: string;
}

interface ServerPushData {
  online?: number;
  unique_users?: number;
  users?: number;
  tournaments?: number;
  active_tournaments?: number;
  live_matches?: number;
  registrations?: number;
  registrations_today?: number;
  uptime_seconds?: number;
}

interface ServerPushStats {
  timestamp?: string;
  sequence?: number;
  simulated?: boolean;
  data?: ServerPushData;
}

type LogFilter = "all" | "system" | "tournament" | "chat";

const EVENT_TAG_STYLE: Record<string, string> = {
  connect: "text-[#34D399]",
  disconnect: "text-[#FF858F]",
  online_count: "text-[#93C5FD]",
  server_push: "text-[#FBBF24]",
  tournament_update: "text-[#FF858F]",
  chat_message: "text-[#A7F3D0]",
  notification: "text-[#C4B5FD]",
  public_message: "text-[#FDE68A]",
  error_event: "text-[#FF4655]",
};

function formatUptime(seconds?: number): string {
  if (!seconds || seconds < 0) return "-";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const parts: string[] = [];
  if (d > 0) parts.push(`${d}h`);
  if (h > 0 || d > 0) parts.push(`${h}j`);
  parts.push(`${m}m`);
  return parts.join(" ");
}

function summarizeEvent(event: string, data: unknown): string {
  if (typeof data === "string") return data;
  if (!data || typeof data !== "object") return String(data ?? "");
  const obj = data as Record<string, unknown>;
  if (event === "server_push" && obj.data && typeof obj.data === "object") {
    const d = obj.data as ServerPushData;
    return `Online ${d.online ?? "-"} · Match live ${d.live_matches ?? "-"} · Turnamen aktif ${d.active_tournaments ?? "-"} · #${obj.sequence ?? 0}`;
  }
  if (event === "online_count") {
    return `Koneksi aktif: ${obj.count ?? "-"} · Pengguna unik: ${obj.unique_users ?? "-"}`;
  }
  if (event === "connect") return `Tersambung ke server (${String(obj.id ?? "")})`;
  if (event === "disconnect") return `Koneksi terputus (${String(obj.reason ?? "-")})`;
  if (event === "chat_message") {
    return `${String(obj.sender_username ?? "User")}: ${String(obj.content ?? "").slice(0, 80)}`;
  }
  if (event === "notification") return String(obj.message ?? "Notifikasi baru");
  if (event === "error_event") return String(obj.error ?? "Terjadi error");
  return JSON.stringify(data);
}

function matchesFilter(event: string, filter: LogFilter): boolean {
  if (filter === "all") return true;
  if (filter === "system") {
    return ["connect", "disconnect", "online_count", "server_push", "error_event"].includes(event);
  }
  if (filter === "tournament") return ["tournament_update", "join_tournament"].includes(event);
  return ["chat_message", "public_message", "join_chat_room", "notification"].includes(event);
}

export default function MonitoringPage() {
  const { token, user } = useAuth();
  const isAdmin = user?.role === "admin";
  const socketRef = useRef<Socket | null>(null);
  const [connected, setConnected] = useState(false);
  const [onlineCount, setOnlineCount] = useState(0);
  const [uniqueUsers, setUniqueUsers] = useState<number | null>(null);
  const [serverPush, setServerPush] = useState<ServerPushStats | null>(null);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [logFilter, setLogFilter] = useState<LogFilter>("all");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [paused, setPaused] = useState(false);
  const pausedRef = useRef(false);

  useEffect(() => {
    pausedRef.current = paused;
  }, [paused]);

  const appendEvent = (event: string, data: unknown) => {
    if (pausedRef.current) return;
    const item: EventItem = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      event,
      raw: data,
      summary: summarizeEvent(event, data),
      at: new Date().toLocaleTimeString("id-ID"),
    };
    setEvents((prev) => [item, ...prev].slice(0, 50));
  };

  useEffect(() => {
    if (!isAdmin) return;
    const socket = createBattleHubSocket(token);
    socketRef.current = socket;

    socket.on("connect", () => {
      setConnected(true);
      appendEvent("connect", { id: socket.id });
    });

    socket.on("disconnect", (reason) => {
      setConnected(false);
      appendEvent("disconnect", { reason });
    });

    socket.on("online_count", (data: { count?: number; unique_users?: number }) => {
      if (typeof data?.count === "number") setOnlineCount(data.count);
      if (typeof data?.unique_users === "number") setUniqueUsers(data.unique_users);
      appendEvent("online_count", data);
    });

    socket.on("server_push", (data: ServerPushStats) => {
      setServerPush(data);
      appendEvent("server_push", data);
    });

    socket.on("public_message", (data: unknown) => appendEvent("public_message", data));
    socket.on("chat_message", (data: unknown) => appendEvent("chat_message", data));
    socket.on("notification", (data: unknown) => appendEvent("notification", data));
    socket.on("tournament_update", (data: unknown) => appendEvent("tournament_update", data));
    socket.on("error_event", (data: unknown) => appendEvent("error_event", data));

    return () => {
      socket.disconnect();
      socketRef.current = null;
    };
  }, [token, isAdmin]);

  if (!isAdmin) {
    return (
      <div className="mx-auto max-w-lg">
        <div className="surface-panel p-8 text-center text-sm text-[#9A9FA8]">
          Halaman monitoring ini hanya dapat diakses oleh Admin.
        </div>
      </div>
    );
  }

  const filteredEvents = events.filter((ev) => matchesFilter(ev.event, logFilter));

  return (
    <div className="space-y-5">
      {/* Top 4-Col KPI Strip */}
      <div className="grid divide-y divide-white/[0.06] overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025] sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x">
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Status Koneksi</div>
          <div className="mt-1.5 flex items-center gap-2 text-sm font-semibold text-[#F4F6F8]">
            <span className={`h-2 w-2 rounded-full ${connected ? "bg-[#34D399]" : "bg-[#FF4655]"}`} />
            <span>{connected ? "Terhubung" : "Terputus"}</span>
          </div>
          <div className="mt-0.5 text-[11px] text-[#636A75]">
            {serverPush ? (serverPush.simulated ? "Fallback simulasi" : "Sumber Live DB") : "Menunggu sinkronisasi..."}
          </div>
        </div>
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Koneksi Aktif</div>
          <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F4F6F8]">
            {onlineCount}
          </div>
        </div>
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Pengguna Unik</div>
          <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F4F6F8]">
            {uniqueUsers !== null ? uniqueUsers : "-"}
          </div>
        </div>
        <div className="px-5 py-4">
          <div className="text-[11px] font-medium text-[#636A75]">Uptime Server</div>
          <div className="mt-1 font-mono text-2xl font-semibold tabular-nums text-[#F4F6F8]">
            {formatUptime(serverPush?.data?.uptime_seconds)}
          </div>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left: Metrics & Controls */}
        <div className="space-y-5 lg:col-span-4">
          <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Metrik Platform
            </h2>
            {serverPush?.data ? (
              <>
                <div className="grid grid-cols-2 gap-2.5">
                  <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5">
                    <div className="text-[11px] text-[#636A75]">Turnamen Aktif</div>
                    <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-[#F4F6F8]">
                      {serverPush.data.active_tournaments ?? "-"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5">
                    <div className="text-[11px] text-[#636A75]">Match Live</div>
                    <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-[#F4F6F8]">
                      {serverPush.data.live_matches ?? "-"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5">
                    <div className="text-[11px] text-[#636A75]">Pengguna</div>
                    <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-[#F4F6F8]">
                      {serverPush.data.users ?? "-"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5">
                    <div className="text-[11px] text-[#636A75]">Registrasi</div>
                    <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-[#F4F6F8]">
                      {serverPush.data.registrations ?? serverPush.data.registrations_today ?? "-"}
                    </div>
                  </div>
                </div>
                <div className="divide-y divide-white/[0.05] rounded-xl border border-white/[0.06] bg-white/[0.015] text-[11px] text-[#9A9FA8]">
                  <div className="flex justify-between px-3.5 py-2">
                    <span>Total turnamen</span>
                    <span className="font-mono text-[#F4F6F8]">{serverPush.data.tournaments ?? "-"}</span>
                  </div>
                  <div className="flex justify-between px-3.5 py-2">
                    <span>Update terakhir</span>
                    <span className="font-mono text-[#F4F6F8]">
                      {serverPush.timestamp
                        ? new Date(serverPush.timestamp).toLocaleTimeString("id-ID")
                        : "-"}
                    </span>
                  </div>
                  <div className="flex justify-between px-3.5 py-2">
                    <span>Urutan push</span>
                    <span className="font-mono text-[#F4F6F8]">#{serverPush.sequence ?? 0}</span>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-xs text-[#636A75]">Menunggu data dari server...</p>
            )}
          </section>
        </div>

        {/* Right: Clean Activity Stream */}
        <section className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025] lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.07] px-4 py-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  ["all", "Semua"],
                  ["system", "Sistem"],
                  ["tournament", "Turnamen"],
                  ["chat", "Chat"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setLogFilter(key)}
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                    logFilter === key
                      ? "border-white/[0.22] bg-white/[0.1] text-[#F4F6F8]"
                      : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:text-white"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-3 text-[11px] text-[#636A75]">
              <span className="font-mono">{filteredEvents.length} event</span>
              <button
                type="button"
                aria-pressed={paused}
                onClick={() => setPaused((v) => !v)}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-medium transition-colors ${
                  paused
                    ? "border-[#FBBF24]/35 bg-[#FBBF24]/15 text-[#FDE68A]"
                    : "border-white/[0.1] bg-white/[0.03] text-[#9A9FA8] hover:text-white"
                }`}
              >
                {paused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                {paused ? "Lanjutkan" : "Jeda"}
              </button>
              {events.length > 0 ? (
                <button
                  type="button"
                  onClick={() => setEvents([])}
                  title="Bersihkan log"
                  className="inline-flex items-center gap-1 text-[#9A9FA8] transition-colors hover:text-[#FF858F]"
                >
                  <Trash2 className="h-3 w-3" />
                  Bersihkan
                </button>
              ) : null}
            </div>
          </div>
          <div className="max-h-[460px] divide-y divide-white/[0.05] overflow-y-auto text-xs">
            {filteredEvents.length === 0 ? (
              <div className="p-8 text-center text-xs text-[#636A75]">
                Belum ada aktivitas pada filter ini.
              </div>
            ) : (
              filteredEvents.map((ev) => {
                const isExpanded = expandedId === ev.id;
                return (
                  <button
                    key={ev.id}
                    type="button"
                    onClick={() => setExpandedId((prev) => (prev === ev.id ? null : ev.id))}
                    className="block w-full px-4 py-2.5 text-left transition-colors hover:bg-white/[0.03]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className={`font-mono text-[11px] font-medium ${EVENT_TAG_STYLE[ev.event] || "text-[#9A9FA8]"}`}>
                        {ev.event}
                      </span>
                      <span className="font-mono text-[11px] tabular-nums text-[#636A75]">
                        {ev.at}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-[12px] text-[#CBD2DC]">{ev.summary}</div>
                    {isExpanded ? (
                      <pre className="mt-2 overflow-x-auto rounded-lg border border-white/[0.06] bg-[#07080A] p-2.5 font-mono text-[10px] text-[#9A9FA8]">
                        {typeof ev.raw === "string" ? ev.raw : JSON.stringify(ev.raw, null, 2)}
                      </pre>
                    ) : null}
                  </button>
                );
              })
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
