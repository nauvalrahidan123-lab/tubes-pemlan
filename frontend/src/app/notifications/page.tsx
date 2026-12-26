"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Bell, CheckCheck, Flag, MessageCircle, Trophy, Users } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatShortDate } from "@/lib/format";
import { Toast } from "@/components/Toast";
import { createBattleHubSocket } from "@/lib/ws";
import type { NotificationOut } from "@/lib/types";

function getNotifMeta(type: string) {
  const t = type.toLowerCase();
  if (t.includes("report") || t.includes("laporan")) {
    return { label: "Laporan", Icon: Flag, tone: "bg-[#FF4655]/10 text-[#FF858F]", href: "/dashboard" };
  }
  if (t.includes("team") || t.includes("tim") || t.includes("invite")) {
    return { label: "Tim", Icon: Users, tone: "bg-[#60A5FA]/10 text-[#93C5FD]", href: "/teams" };
  }
  if (t.includes("tournament") || t.includes("match") || t.includes("bracket") || t.includes("score")) {
    return { label: "Turnamen", Icon: Trophy, tone: "bg-[#FBBF24]/10 text-[#FDE68A]", href: "/tournaments" };
  }
  if (t.includes("post") || t.includes("comment") || t.includes("like") || t.includes("follow") || t.includes("mention")) {
    return { label: "Sosial", Icon: MessageCircle, tone: "bg-[#34D399]/10 text-[#A7F3D0]", href: "/social" };
  }
  if (t.includes("chat")) {
    return { label: "Chat", Icon: MessageCircle, tone: "bg-[#34D399]/10 text-[#A7F3D0]", href: "/chat" };
  }
  return { label: "Info", Icon: Bell, tone: "bg-white/[0.06] text-[#CBD2DC]", href: null };
}

function formatRelativeTime(iso?: string | null): string {
  if (!iso) return "";
  const time = Date.parse(iso);
  if (Number.isNaN(time)) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - time) / 1000));
  if (diffSec < 60) return "Baru saja";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} menit lalu`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour} jam lalu`;
  return formatShortDate(iso);
}

export default function NotificationsPage() {
  const { user, token } = useAuth();
  const [items, setItems] = useState<NotificationOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<"all" | "unread">("all");
  const [error, setError] = useState<string | null>(null);

  const loadNotifications = useCallback(async () => {
    if (!user) return;
    try {
      const list = await apiFetch<NotificationOut[]>("/api/notifications");
      setItems(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat notifikasi.");
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications]);

  useEffect(() => {
    if (!user) return;
    const socket = createBattleHubSocket(token);
    socket.on("notification", () => {
      void loadNotifications();
    });
    return () => {
      socket.disconnect();
    };
  }, [user, token, loadNotifications]);

  async function markRead(id: number) {
    try {
      await apiFetch(`/api/notifications/${id}/read`, { method: "PATCH" });
      await loadNotifications();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("battlehub:notifications-updated"));
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menandai dibaca.");
    }
  }

  async function markAllRead() {
    try {
      await apiFetch("/api/notifications/read-all", { method: "PATCH" });
      await loadNotifications();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("battlehub:notifications-updated"));
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menandai semua dibaca.");
    }
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-3xl">
        <div className="surface-panel p-8 text-center text-sm text-[#9A9FA8]">
          Silakan masuk untuk melihat notifikasi.
        </div>
      </div>
    );
  }

  const unreadCount = items.filter((n) => !n.is_read).length;
  const visible = filter === "unread" ? items.filter((n) => !n.is_read) : items;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div className="pointer-events-none fixed right-4 top-20 z-[100] w-[min(22rem,calc(100vw-2rem))]">
        <Toast type="error" message={error} onClose={setError} />
      </div>

      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <h1 className="text-xl font-semibold tracking-tight text-[#F4F6F8]">Notifikasi</h1>
          {unreadCount > 0 ? (
            <span className="inline-flex min-w-[22px] items-center justify-center rounded-full bg-[#FF4655] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
              {unreadCount}
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-full border border-white/[0.08] bg-white/[0.025] p-0.5">
            {(
              [
                ["all", "Semua"],
                ["unread", "Belum dibaca"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setFilter(key)}
                className={`rounded-full px-3 py-1 text-xs font-medium transition-colors ${
                  filter === key
                    ? "bg-white/[0.12] text-[#F4F6F8]"
                    : "text-[#9A9FA8] hover:text-[#F4F6F8]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          {unreadCount > 0 ? (
            <button type="button" onClick={markAllRead} className="btn-secondary px-3 py-1.5 text-xs">
              <CheckCheck className="h-3.5 w-3.5" />
              Tandai Semua Dibaca
            </button>
          ) : null}
        </div>
      </div>

      <div className="surface-panel divide-y divide-white/[0.07] overflow-hidden">
        {loading ? (
          <div className="divide-y divide-white/[0.06]">
            {[1, 2, 3, 4].map((n) => (
              <div key={n} className="flex items-start gap-3.5 px-5 py-4">
                <div className="h-9 w-9 shrink-0 animate-pulse rounded-full bg-white/[0.06]" />
                <div className="flex-1 space-y-2 pt-1">
                  <div className="h-3.5 w-48 animate-pulse rounded bg-white/[0.08]" />
                  <div className="h-3 w-72 animate-pulse rounded bg-white/[0.05]" />
                </div>
              </div>
            ))}
          </div>
        ) : visible.length === 0 ? (
          <div className="flex flex-col items-center gap-2.5 p-10 text-center">
            <Bell className="h-8 w-8 text-[#636A75]" />
            <p className="text-sm text-[#9A9FA8]">
              {filter === "unread" ? "Semua notifikasi sudah dibaca." : "Belum ada notifikasi."}
            </p>
          </div>
        ) : (
          visible.map((n) => {
            const meta = getNotifMeta(n.type);
            const Icon = meta.Icon;
            const rel = formatRelativeTime(n.created_at);
            return (
              <div
                key={n.id}
                className={`flex items-start gap-3.5 px-5 py-4 transition-colors hover:bg-white/[0.02] ${
                  n.is_read ? "opacity-65" : "border-l-2 border-l-[#F4F6F8] bg-white/[0.02]"
                }`}
              >
                <span
                  className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${meta.tone}`}
                >
                  <Icon className="h-4 w-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-[#F4F6F8]">{n.title}</span>
                    <span className="badge text-[10px]">{meta.label}</span>
                    {rel ? (
                      <span className="font-mono text-[10px] text-[#636A75]">{rel}</span>
                    ) : null}
                  </div>
                  <p className="mt-1 text-sm text-[#9A9FA8]">{n.message}</p>
                  {meta.href ? (
                    <Link
                      href={meta.href}
                      onClick={() => {
                        if (!n.is_read) void markRead(n.id);
                      }}
                      className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-[#93C5FD] transition-colors hover:underline"
                    >
                      Lihat detail
                      <ArrowRight className="h-3 w-3" />
                    </Link>
                  ) : null}
                </div>
                {!n.is_read ? (
                  <button
                    type="button"
                    onClick={() => void markRead(n.id)}
                    className="btn-secondary shrink-0 px-3 py-1 text-xs"
                  >
                    Tandai Dibaca
                  </button>
                ) : (
                  <span className="shrink-0 font-mono text-[11px] text-[#636A75]">Dibaca</span>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
