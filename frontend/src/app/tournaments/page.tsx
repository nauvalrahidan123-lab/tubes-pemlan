"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Calendar, ChevronDown, Gamepad2, Lock, Plus, Search, SlidersHorizontal, Trophy, X } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDateOnly, formatTournamentFormat, getGameTheme } from "@/lib/format";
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

type SortOption = "newest" | "schedule" | "slots" | "name";

function sortTournaments(list: TournamentOut[], sortBy: SortOption): TournamentOut[] {
  return [...list].sort((a, b) => {
    if (sortBy === "schedule") {
      const aTime = Date.parse(a.start_at || a.registration_close_at || "") || Number.MAX_SAFE_INTEGER;
      const bTime = Date.parse(b.start_at || b.registration_close_at || "") || Number.MAX_SAFE_INTEGER;
      return aTime - bTime || b.id - a.id;
    }
    if (sortBy === "slots") {
      return b.max_participants - a.max_participants || b.id - a.id;
    }
    if (sortBy === "name") {
      return a.name.localeCompare(b.name, "id");
    }
    return b.id - a.id;
  });
}

export default function TournamentsPage() {
  const { user } = useAuth();
  const [tournaments, setTournaments] = useState<TournamentOut[]>([]);
  const [games, setGames] = useState<GameOut[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [gameFilter, setGameFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<SortOption>("newest");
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

  function renderTournamentRow(t: TournamentOut, keyPrefix = "") {
    const gameName = gameMap.get(t.game_id) || `Game #${t.game_id}`;
    const gameTheme = getGameTheme(gameName);
    const isMine = keyPrefix === "mine-";
    return (
      <SpotlightCard key={`${keyPrefix}${t.id}`} className="group">
        <Link
          href={`/tournaments/${t.id}`}
          className={`relative flex flex-col gap-3 overflow-hidden px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:px-5 sm:py-4 ${isMine ? "mine-tournament-row border-l-2 border-l-[#FBBF24]" : ""
            }`}
        >
          {/* Blended compact middle-right per-game artwork */}
          {gameTheme.bannerSrc ? (
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 left-[38%] right-[25%] hidden overflow-hidden sm:block"
              style={{
                maskImage:
                  "linear-gradient(to right, transparent 0%, rgba(0,0,0,0.35) 16%, rgba(0,0,0,0.95) 36%, rgba(0,0,0,0.95) 64%, rgba(0,0,0,0.35) 84%, transparent 100%)",
                WebkitMaskImage:
                  "linear-gradient(to right, transparent 0%, rgba(0,0,0,0.35) 16%, rgba(0,0,0,0.95) 36%, rgba(0,0,0,0.95) 64%, rgba(0,0,0,0.35) 84%, transparent 100%)",
              }}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={gameTheme.bannerSrc}
                alt=""
                loading="lazy"
                className="tournament-row-banner h-full w-full object-cover object-[center_28%]"
              />
            </div>
          ) : null}

          {/* Foreground Left */}
          <div className="relative z-10 flex min-w-0 flex-1 items-start gap-3.5 sm:items-center sm:gap-4">
            <GameBadge name={gameName} size="lg" />
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex items-center gap-2 text-sm font-semibold leading-tight text-[#F4F6F8] group-hover:text-white">
                <span className="truncate">{t.name}</span>
                {t.is_private ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase text-[#FDE68A]">
                    <Lock className="h-2.5 w-2.5" />
                    Privat
                  </span>
                ) : null}
              </div>
              <div className="truncate text-xs font-medium text-[#9A9FA8]">
                {gameName}
                {!isMine && t.organizer_name ? (
                  <span className="font-normal text-[#636A75]"> · oleh {t.organizer_name}</span>
                ) : null}
                {t.description ? (
                  <span className="font-normal text-[#636A75]"> · {t.description}</span>
                ) : null}
              </div>
              <div className="inline-flex max-w-full flex-nowrap items-center gap-1.5 overflow-hidden whitespace-nowrap rounded-md border border-white/[0.06] bg-white/[0.025] px-2 py-0.5 text-[10px] text-[#9A9FA8] sm:text-[11px]">
                <Calendar className="h-3 w-3 shrink-0 text-[#818CF8]" aria-hidden="true" />
                {t.start_at || t.registration_close_at ? (
                  <span className="truncate whitespace-nowrap">
                    {t.start_at ? `Mulai ${formatDateOnly(t.start_at)}` : ""}
                    {t.start_at && t.registration_close_at ? " · " : ""}
                    {t.registration_close_at ? `Tutup ${formatDateOnly(t.registration_close_at)}` : ""}
                  </span>
                ) : (
                  <span className="truncate whitespace-nowrap">Jadwal menyusul (TBA)</span>
                )}
              </div>
            </div>
          </div>

          {/* Foreground Right */}
          <div className="relative z-10 flex w-full shrink-0 flex-nowrap items-center justify-between gap-2 border-t border-white/[0.06] pt-2.5 sm:w-auto sm:justify-end sm:gap-5 sm:border-t-0 sm:pt-0">
            <div className="flex min-w-0 flex-nowrap items-center gap-2">
              <StatusBadge status={t.status} />
              <span className="format-tag truncate whitespace-nowrap rounded border border-white/[0.07] bg-white/[0.02] px-2 py-0.5 font-mono text-[10px] text-[#9A9FA8] sm:text-[11px]">
                {formatTournamentFormat(t.format)}
              </span>
            </div>
            <div className="flex shrink-0 flex-nowrap items-center gap-2 sm:gap-3">
              <span className="whitespace-nowrap text-right font-mono text-xs tabular-nums text-[#636A75] sm:w-16">
                {t.max_participants} slot
              </span>
              <ArrowRight className="h-4 w-4 shrink-0 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-[#F4F6F8]" />
            </div>
          </div>
        </Link>
      </SpotlightCard>
    );
  }

  return (
    <div className="space-y-5">
      {/* Top Bar: Search + Icon-only filters on mobile (Full dropdowns on sm+) */}
      <div className="space-y-2.5">
        <div className="flex flex-nowrap items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#9A9FA8]"
              aria-hidden="true"
            />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Cari turnamen..."
              aria-label="Cari turnamen"
              className="input-field h-10 rounded-xl pl-9 pr-8 text-xs"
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

          {/* Mobile: Icon-only Game Filter with native select overlay */}
          <div
            title="Filter game"
            className={`relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition-colors sm:hidden ${
              gameFilter !== "all"
                ? "border-[#818CF8]/50 bg-[#818CF8]/15 text-[#C7D2FE]"
                : "border-white/[0.1] bg-white/[0.03] text-[#CBD2DC]"
            }`}
          >
            <Gamepad2 className="h-4 w-4" aria-hidden="true" />
            <select
              aria-label="Filter game"
              value={gameFilter}
              onChange={(e) => setGameFilter(e.target.value)}
              className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
            >
              <option value="all">Semua Game</option>
              {games.map((g) => (
                <option key={g.id} value={String(g.id)}>
                  {g.name}
                </option>
              ))}
            </select>
          </div>

          {/* Desktop: Full Game Filter dropdown */}
          <div className="relative hidden shrink-0 sm:block sm:w-44 md:w-48">
            <Gamepad2
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#CBD2DC]"
              aria-hidden="true"
            />
            <select
              aria-label="Filter game"
              value={gameFilter}
              onChange={(e) => setGameFilter(e.target.value)}
              className="input-field h-10 w-full cursor-pointer appearance-none rounded-xl pl-9 pr-8 text-xs font-medium"
            >
              <option value="all">Semua Game</option>
              {games.map((g) => (
                <option key={g.id} value={String(g.id)}>
                  {g.name}
                </option>
              ))}
            </select>
            <ChevronDown
              className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#9A9FA8]"
              aria-hidden="true"
            />
          </div>

          {/* Mobile: Icon-only Sort with native select overlay */}
          <div
            title="Urutkan turnamen"
            className={`relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition-colors sm:hidden ${
              sortBy !== "newest"
                ? "border-[#818CF8]/50 bg-[#818CF8]/15 text-[#C7D2FE]"
                : "border-white/[0.1] bg-white/[0.03] text-[#CBD2DC]"
            }`}
          >
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
            <select
              aria-label="Urutkan turnamen"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortOption)}
              className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
            >
              <option value="newest">Terbaru</option>
              <option value="schedule">Jadwal Terdekat</option>
              <option value="slots">Slot Terbanyak</option>
              <option value="name">Nama (A-Z)</option>
            </select>
          </div>

          {/* Desktop: Full Sort dropdown */}
          <div className="relative hidden shrink-0 sm:block sm:w-44 md:w-52">
            <SlidersHorizontal
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#CBD2DC]"
              aria-hidden="true"
            />
            <select
              aria-label="Urutkan turnamen"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortOption)}
              className="input-field h-10 w-full cursor-pointer appearance-none rounded-xl pl-9 pr-8 text-xs font-medium"
            >
              <option value="newest">Urutkan: Terbaru</option>
              <option value="schedule">Urutkan: Jadwal Terdekat</option>
              <option value="slots">Urutkan: Slot Terbanyak</option>
              <option value="name">Urutkan: Nama (A-Z)</option>
            </select>
            <ChevronDown
              className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#9A9FA8]"
              aria-hidden="true"
            />
          </div>
        </div>

        {/* Status Filter Pills (full width on mobile) + Desktop CTA */}
        <div className="flex flex-nowrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-1 flex-nowrap items-center gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {STATUS_FILTERS.map((f) => {
              const active = statusFilter === f.value;
              return (
                <button
                  key={f.value}
                  type="button"
                  onClick={() => setStatusFilter(f.value)}
                  className={`shrink-0 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors sm:px-3 sm:text-xs ${active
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
              className="btn-primary hidden shrink-0 whitespace-nowrap rounded-full px-4 py-1.5 text-xs font-semibold sm:inline-flex"
            >
              <Plus className="h-3.5 w-3.5" />
              Buat Turnamen
            </Link>
          ) : null}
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
        <div className="space-y-2.5">
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="surface-panel h-20 animate-pulse rounded-xl" />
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
        const isArchivedTab = statusFilter === "finished" || statusFilter === "cancelled";
        const isMineTournament = (t: TournamentOut) =>
          Boolean(user && (t.organizer_id === user.id || joinedIds.has(t.id)));
        const myTournaments =
          !isArchivedTab && user
            ? tournaments.filter(
              (t) =>
                isMineTournament(t) &&
                t.status !== "finished" &&
                t.status !== "cancelled"
            )
            : [];
        const otherTournaments = isArchivedTab
          ? tournaments
          : tournaments.filter((t) => !isMineTournament(t));

        if (myTournaments.length === 0 && otherTournaments.length === 0) {
          return (
            <div className="surface-panel flex flex-col items-center gap-3 p-10 text-center">
              <Trophy className="h-8 w-8 text-[#636A75]" />
              <p className="text-sm text-[#9A9FA8]">Tidak ada turnamen aktif pada filter ini.</p>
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
          );
        }

        return (
          <div className="space-y-6">
            {myTournaments.length > 0 ? (
              <section className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h2 className="mine-section-heading font-mono text-[11px] font-semibold uppercase tracking-wider text-[#FDE68A]">
                    Turnamen Saya ({myTournaments.length})
                  </h2>
                </div>
                <div className="space-y-2.5">
                  {sortTournaments(myTournaments, sortBy).map((t) =>
                    renderTournamentRow(t, "mine-")
                  )}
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
                  {sortTournaments(otherTournaments, sortBy).map((t) =>
                    renderTournamentRow(t)
                  )}
                </div>
              </section>
            ) : null}
          </div>
        );
      })()}

      {/* Mobile Floating Action Button (Buat Turnamen) */}
      {canCreate ? (
        <Link
          href="/tournaments/new"
          aria-label="Buat Turnamen"
          title="Buat Turnamen"
          className="btn-primary fixed bottom-5 right-5 z-40 flex h-12 w-12 items-center justify-center rounded-full p-0 shadow-[0_12px_28px_-6px_rgba(99,102,241,0.55)] sm:hidden"
        >
          <Plus className="h-5 w-5" />
        </Link>
      ) : null}
    </div>
  );
}
