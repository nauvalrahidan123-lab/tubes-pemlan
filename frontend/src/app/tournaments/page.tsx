"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Lock, Plus, Search, Trophy, X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatShortDate, formatTournamentFormat } from "@/lib/format";
import type { GameOut, TournamentOut, UserHistoryOut } from "@/lib/types";
import { GameBadge } from "@/components/GameBadge";
import { SpotlightCard } from "@/components/SpotlightCard";
import { StatusBadge } from "@/components/StatusBadge";

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: "all", label: "Semua" },
  { value: "ongoing", label: "Berlangsung" },
  { value: "open", label: "Buka Daftar" },
  { value: "draft", label: "Draft" },
  { value: "finished", label: "Selesai" },
  { value: "cancelled", label: "Dibatalkan" },
];

function sortByClosing(list: TournamentOut[]): TournamentOut[] {
  const key = (t: TournamentOut) =>
    t.status === "open" && t.registration_close_at
      ? Date.parse(t.registration_close_at)
      : t.status === "open"
        ? Number.MAX_SAFE_INTEGER - 1
        : Number.MAX_SAFE_INTEGER;
  return [...list].sort((a, b) => key(a) - key(b) || b.id - a.id);
}

export default function TournamentsPage() {
  const { user } = useAuth();
  const [tournaments, setTournaments] = useState<TournamentOut[]>([]);
  const [games, setGames] = useState<GameOut[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [gameFilter, setGameFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [debouncedQuery, setDebouncedQuery] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [joinedIds, setJoinedIds] = useState<Set<number>>(new Set());

  const canCreate = Boolean(user);
  const hasActiveFilter = statusFilter !== "all" || gameFilter !== "all" || searchQuery.trim() !== "";

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(searchQuery.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [searchQuery]);

  useEffect(() => {
    apiFetch<GameOut[]>("/api/games", { token: null })
      .then((gList) => {
        setGames(gList);
      })
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : "Gagal memuat daftar game.");
      });
  }, []);

  const loadTournaments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (statusFilter !== "all") qs.set("status", statusFilter);
      if (gameFilter !== "all") qs.set("game_id", gameFilter);
      if (debouncedQuery) qs.set("q", debouncedQuery);
      const query = qs.toString() ? `?${qs.toString()}` : "";
      const tList = await apiFetch<TournamentOut[]>(`/api/tournaments${query}`);
      setTournaments(tList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat daftar turnamen.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, gameFilter, debouncedQuery]);

  useEffect(() => {
    void loadTournaments();
  }, [loadTournaments]);

  useEffect(() => {
    if (!user?.id) {
      setJoinedIds(new Set());
      return;
    }
    let cancelled = false;
    apiFetch<UserHistoryOut>(`/api/users/${user.id}/history`)
      .then((hist) => {
        if (!cancelled) {
          setJoinedIds(new Set(hist.tournaments.map((t) => t.tournament_id)));
        }
      })
      .catch(() => {
        if (!cancelled) setJoinedIds(new Set());
      });
    return () => {
      cancelled = true;
    };
  }, [user?.id]);

  const gameMap = new Map(games.map((g) => [g.id, g.name]));

  return (
    <div className="space-y-4">
      {/* Filter & Search Bar */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {STATUS_FILTERS.map((f) => {
              const active = statusFilter === f.value;
              return (
                <button
                  key={f.value}
                  type="button"
                  onClick={() => setStatusFilter(f.value)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${active
                    ? "border-white/[0.2] bg-white/[0.1] text-[#F4F6F8]"
                    : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:border-white/[0.14] hover:text-[#F4F6F8]"
                    }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>
          {canCreate ? (
            <Link
              href="/tournaments/new"
              className="btn-primary rounded-full px-4 py-1.5 text-xs font-semibold"
            >
              <Plus className="h-3.5 w-3.5" />
              Buat Turnamen
            </Link>
          ) : null}
        </div>

        <div className="grid gap-2.5 sm:grid-cols-3">
          <div className="relative sm:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#636A75]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Cari nama atau deskripsi turnamen..."
              className="input-field pl-9 pr-8 text-xs"
            />
            {searchQuery ? (
              <button
                type="button"
                aria-label="Hapus pencarian"
                onClick={() => setSearchQuery("")}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
          <select
            value={gameFilter}
            onChange={(e) => setGameFilter(e.target.value)}
            className="input-field text-xs"
          >
            <option value="all">Semua Game</option>
            {games.map((g) => (
              <option key={g.id} value={String(g.id)}>
                {g.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error ? (
        <div
          role="alert"
          className="rounded-md border border-[#FF4655]/40 bg-[#FF4655]/10 px-4 py-3 text-sm text-[#FF858F]"
        >
          {error}
        </div>
      ) : null}


      {loading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((n) => (
            <div key={n} className="surface-panel h-20 animate-pulse" />
          ))}
        </div>
      ) : tournaments.length === 0 ? (
        <div className="surface-panel flex flex-col items-center gap-3 p-10 text-center">
          <Trophy className="h-8 w-8 text-[#636A75]" />
          <p className="text-sm text-[#9A9FA8]">Tidak ada turnamen pada filter ini.</p>
          {hasActiveFilter ? (
            <button
              type="button"
              onClick={() => {
                setStatusFilter("all");
                setGameFilter("all");
                setSearchQuery("");
                setDebouncedQuery("");
              }}
              className="btn-secondary text-xs"
            >
              Reset Filter
            </button>
          ) : null}
        </div>
      ) : (() => {
        const myTournaments = user
          ? tournaments.filter((t) => t.organizer_id === user.id || joinedIds.has(t.id))
          : [];
        const myIdSet = new Set(myTournaments.map((t) => t.id));
        const otherTournaments = myTournaments.length > 0
          ? tournaments.filter((t) => !myIdSet.has(t.id))
          : tournaments;
        return (
          <div className="space-y-6">
            {myTournaments.length > 0 ? (
              <section className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h2 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#FDE68A]">
                    Turnamen Saya ({myTournaments.length})
                  </h2>
                </div>
                <div className="space-y-2.5">
                  {sortByClosing(myTournaments).map((t) => {
                    const gameName = gameMap.get(t.game_id) || `Game #${t.game_id}`;
                    return (
                      <SpotlightCard key={`mine-${t.id}`}>
                        <Link
                          href={`/tournaments/${t.id}`}
                          className="group flex flex-wrap items-center justify-between gap-4 border-l-2 border-l-[#FBBF24] px-5 py-4"
                        >
                          <div className="flex min-w-0 items-center gap-4">
                            <GameBadge name={gameName} size="md" />
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 truncate text-sm font-semibold text-[#F4F6F8] group-hover:text-white">
                                <span className="truncate">{t.name}</span>
                                {t.is_private ? (
                                  <span className="inline-flex shrink-0 items-center gap-1 rounded border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase text-[#FDE68A]">
                                    <Lock className="h-2.5 w-2.5" />
                                    Privat
                                  </span>
                                ) : null}
                              </div>
                              <div className="mt-0.5 truncate text-xs text-[#636A75]">
                                {gameName}
                                {t.start_at ? ` · ${formatShortDate(t.start_at)}` : ""}
                                {t.description ? ` · ${t.description}` : ""}
                              </div>
                            </div>
                          </div>

                          <div className="flex items-center gap-3 sm:gap-5">
                            <span className="hidden rounded border border-white/[0.07] bg-white/[0.02] px-2 py-0.5 font-mono text-[11px] text-[#9A9FA8] sm:inline-block">
                              {formatTournamentFormat(t.format)}
                            </span>
                            <StatusBadge status={t.status} />
                            <span className="w-16 text-right font-mono text-xs tabular-nums text-[#636A75]">
                              {t.max_participants} slot
                            </span>
                            <ArrowRight className="h-4 w-4 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-[#F4F6F8]" />
                          </div>
                        </Link>
                      </SpotlightCard>
                    );
                  })}
                </div>
              </section>
            ) : null}

            {otherTournaments.length > 0 ? (
              <section className="space-y-2.5">
                {myTournaments.length > 0 ? (
                  <h2 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#9A9FA8]">
                    Turnamen Lainnya ({otherTournaments.length})
                  </h2>
                ) : null}
                <div className="space-y-2.5">
                  {sortByClosing(otherTournaments).map((t) => {
                    const gameName = gameMap.get(t.game_id) || `Game #${t.game_id}`;
                    return (
                      <SpotlightCard key={t.id}>
                        <Link
                          href={`/tournaments/${t.id}`}
                          className="group flex flex-wrap items-center justify-between gap-4 px-5 py-4"
                        >
                          <div className="flex min-w-0 items-center gap-4">
                            <GameBadge name={gameName} size="md" />
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 truncate text-sm font-semibold text-[#F4F6F8] group-hover:text-white">
                                <span className="truncate">{t.name}</span>
                                {t.is_private ? (
                                  <span className="inline-flex shrink-0 items-center gap-1 rounded border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase text-[#FDE68A]">
                                    <Lock className="h-2.5 w-2.5" />
                                    Privat
                                  </span>
                                ) : null}
                              </div>
                              <div className="mt-0.5 truncate text-xs text-[#636A75]">
                                {gameName}
                                {t.organizer_name ? ` · oleh ${t.organizer_name}` : ""}
                                {t.start_at ? ` · ${formatShortDate(t.start_at)}` : ""}
                                {t.description ? ` · ${t.description}` : ""}
                              </div>
                            </div>
                          </div>

                          <div className="flex items-center gap-3 sm:gap-5">
                            <span className="hidden rounded border border-white/[0.07] bg-white/[0.02] px-2 py-0.5 font-mono text-[11px] text-[#9A9FA8] sm:inline-block">
                              {formatTournamentFormat(t.format)}
                            </span>
                            <StatusBadge status={t.status} />
                            <span className="w-16 text-right font-mono text-xs tabular-nums text-[#636A75]">
                              {t.max_participants} slot
                            </span>
                            <ArrowRight className="h-4 w-4 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-[#F4F6F8]" />
                          </div>
                        </Link>
                      </SpotlightCard>
                    );
                  })}
                </div>
              </section>
            ) : null}
          </div>
        );
      })()}
    </div>
  );
}
