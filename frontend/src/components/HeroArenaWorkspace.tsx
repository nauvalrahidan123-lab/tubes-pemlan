"use client";

import { useMemo, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { ArrowRight, ChevronDown, Gamepad2, MessageCircle, Search, Trophy, X } from "lucide-react";
import { formatDateOnly, formatTournamentFormat, getGameTheme } from "@/lib/format";
import type { GameOut, LeaderboardRow, PostOut, TournamentOut } from "@/lib/types";
import { GameBadge } from "./GameBadge";
import { StatusBadge } from "./StatusBadge";
import { UserAvatar } from "./UserAvatar";

interface HeroArenaWorkspaceProps {
  tournaments: TournamentOut[];
  games: GameOut[];
  leaderboard: LeaderboardRow[];
  featured: TournamentOut | null;
  posts: PostOut[];
}

type StatusTab = "all" | "ongoing" | "open" | "finished";

const STATUS_TABS: Array<{ key: StatusTab; label: string }> = [
  { key: "all", label: "Semua" },
  { key: "ongoing", label: "Berlangsung" },
  { key: "open", label: "Buka Daftar" },
  { key: "finished", label: "Selesai" },
];

const TAG_TOKEN_RE = /\[\[(user|team|tournament):\d+:([^\]]+)\]\]/g;

function cleanPostSnippet(raw: string): string {
  return raw.replace(TAG_TOKEN_RE, (_m, kind: string, label: string) =>
    kind === "user" ? `@${label}` : label
  ).trim();
}

function podiumRankColor(rank: number): string {
  if (rank === 1) return "text-[#FBBF24]";
  if (rank === 2) return "text-[#E2E8F0]";
  if (rank === 3) return "text-[#F59E0B]";
  return "text-[#9CA3AF]";
}

export function HeroArenaWorkspace({
  tournaments,
  games,
  leaderboard,
  featured,
  posts,
}: HeroArenaWorkspaceProps) {
  const [query, setQuery] = useState("");
  const [statusTab, setStatusTab] = useState<StatusTab>("all");
  const [gameFilter, setGameFilter] = useState<string>("all");

  const gameMap = useMemo(() => new Map(games.map((g) => [g.id, g.name])), [games]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tournaments.filter((t) => {
      if (statusTab !== "all" && t.status !== statusTab) return false;
      if (gameFilter !== "all" && String(t.game_id) !== gameFilter) return false;
      if (!q) return true;
      const gName = (gameMap.get(t.game_id) || "").toLowerCase();
      return (
        t.name.toLowerCase().includes(q) ||
        gName.includes(q) ||
        formatTournamentFormat(t.format).toLowerCase().includes(q)
      );
    });
  }, [tournaments, statusTab, gameFilter, query, gameMap]);

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Left 8 Cols: Tournament Schedule */}
      <div className="space-y-4 lg:col-span-8">
        <div className="flex items-center justify-between gap-2 border-b border-white/[0.08] pb-3">
          <div className="flex min-w-0 flex-nowrap items-center gap-3 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:gap-4">
            {STATUS_TABS.map((item) => {
              const active = statusTab === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => setStatusTab(item.key)}
                  className={`relative shrink-0 whitespace-nowrap pb-1 text-xs font-medium transition-colors ${
                    active ? "text-white" : "text-[#636A75] hover:text-[#CBD2DC]"
                  }`}
                >
                  {item.label}
                  {active ? (
                    <span className="absolute inset-x-0 -bottom-[13px] h-[2px] rounded-full bg-white" />
                  ) : null}
                </button>
              );
            })}
          </div>
          <Link
            href="/tournaments"
            className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-xs text-[#9A9FA8] transition-colors hover:text-white"
          >
            Semua
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        {/* Inline Search & Game Filter (Single Row) */}
        <div className="flex flex-nowrap items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#636A75]"
              aria-hidden="true"
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Cari turnamen..."
              aria-label="Cari turnamen atau game"
              className="input-field h-9 pl-8 pr-7 text-xs sm:h-10 sm:pl-9 sm:pr-8"
            />
            {query ? (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="Hapus pencarian"
                className="absolute right-2 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
          <div className="relative w-[132px] shrink-0 sm:w-48">
            <Gamepad2
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#CBD2DC]"
              aria-hidden="true"
            />
            <select
              aria-label="Filter game"
              value={gameFilter}
              onChange={(e) => setGameFilter(e.target.value)}
              className="input-field h-9 w-full cursor-pointer appearance-none pl-7 pr-6 text-[11px] font-medium sm:h-10 sm:pl-9 sm:pr-8 sm:text-xs"
            >
              <option value="all">Semua Game</option>
              {games.map((g) => (
                <option key={g.id} value={String(g.id)}>
                  {g.name}
                </option>
              ))}
            </select>
            <ChevronDown
              className="pointer-events-none absolute right-2 top-1/2 h-3 w-3 -translate-y-1/2 text-[#9A9FA8]"
              aria-hidden="true"
            />
          </div>
        </div>

        {/* Tournament List */}
        {filtered.length === 0 ? (
          <div className="rounded-2xl border border-white/[0.08] bg-white/[0.02] p-10 text-center text-xs text-[#636A75]">
            Tidak ada turnamen yang cocok dengan filter ini.
          </div>
        ) : (
          <div className="divide-y divide-white/[0.06] overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.02]">
            {filtered.slice(0, 7).map((t) => {
              const gameName = gameMap.get(t.game_id) || `Game #${t.game_id}`;
              const gameTheme = getGameTheme(gameName);
              return (
                <Link
                  key={t.id}
                  href={`/tournaments/${t.id}`}
                  className="group relative flex flex-col gap-2.5 overflow-hidden px-4 py-3.5 transition-colors hover:bg-white/[0.035] sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:px-5"
                >
                  {gameTheme.bannerSrc ? (
                    <div
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-y-0 left-[36%] right-[19%] hidden overflow-hidden sm:block"
                      style={{
                        maskImage:
                          "linear-gradient(to right, transparent 0%, rgba(0,0,0,0.35) 16%, rgba(0,0,0,0.95) 36%, rgba(0,0,0,0.95) 64%, rgba(0,0,0,0.35) 84%, transparent 100%)",
                        WebkitMaskImage:
                          "linear-gradient(to right, transparent 0%, rgba(0,0,0,0.35) 16%, rgba(0,0,0,0.95) 36%, rgba(0,0,0,0.95) 64%, rgba(0,0,0,0.35) 84%, transparent 100%)",
                      }}
                    >
                      <Image
                        src={gameTheme.bannerSrc}
                        alt=""
                        fill
                        sizes="(max-width: 640px) 1px, 420px"
                        quality={65}
                        unoptimized={gameTheme.bannerSrc.endsWith(".svg")}
                        className="tournament-row-banner object-cover object-[center_28%]"
                      />
                    </div>
                  ) : null}

                  <div className="relative z-10 flex min-w-0 flex-1 items-center gap-3.5">
                    <GameBadge name={gameName} size="md" />
                    <div className="min-w-0">
                      <div className="truncate text-sm font-semibold text-[#F4F6F8] group-hover:text-white">
                        {t.name}
                      </div>
                      <div className="mt-0.5 truncate whitespace-nowrap text-[11px] text-[#636A75] sm:text-xs">
                        {gameName}
                        <span className="mx-1.5">·</span>
                        {formatTournamentFormat(t.format)}
                        {t.start_at ? (
                          <>
                            <span className="mx-1.5">·</span>
                            {formatDateOnly(t.start_at)}
                          </>
                        ) : null}
                      </div>
                    </div>
                  </div>

                  <div className="relative z-10 flex w-full shrink-0 flex-nowrap items-center justify-between gap-3 pl-[52px] sm:w-auto sm:justify-end sm:pl-0">
                    <StatusBadge status={t.status} />
                    <div className="flex shrink-0 flex-nowrap items-center gap-2 sm:gap-3">
                      <span className="whitespace-nowrap text-right font-mono text-xs tabular-nums text-[#9A9FA8] sm:w-14">
                        {t.max_participants} slot
                      </span>
                      <ArrowRight className="h-4 w-4 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-white" />
                    </div>
                  </div>
                </Link>
              );
            })}
          </div>
        )}
      </div>

      {/* Right 4 Cols: Featured Standings & Latest Community */}
      <aside className="space-y-5 lg:col-span-4">
        {featured ? (
          <section className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
            <div className="flex items-start justify-between gap-2">
              <div className="flex min-w-0 items-center gap-3">
                <GameBadge name={gameMap.get(featured.game_id)} size="sm" />
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#9A9FA8]">
                    <Trophy className="h-3 w-3 text-[#FBBF24]" />
                    <span>Sorotan Turnamen</span>
                  </div>
                  <h2 className="mt-0.5 truncate text-sm font-semibold text-white">
                    {featured.name}
                  </h2>
                </div>
              </div>
              <StatusBadge status={featured.status} />
            </div>

            {leaderboard.length > 0 ? (
              <div className="divide-y divide-white/[0.06] overflow-hidden rounded-xl border border-white/[0.06] bg-white/[0.02]">
                {leaderboard.slice(0, 3).map((row) => (
                  <div
                    key={row.participant_id}
                    className="flex items-center justify-between px-3.5 py-2.5 text-xs tabular-nums"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className={`font-mono text-[11px] font-semibold ${podiumRankColor(row.rank)}`}>
                        #{row.rank}
                      </span>
                      <span className="truncate font-medium text-[#F4F6F8]">{row.name}</span>
                    </div>
                    <span className="shrink-0 font-mono text-[#CBD2DC]">
                      {row.points} <span className="text-[#636A75]">pts</span>
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-[#636A75]">
                Klasemen akan tampil setelah pertandingan dimulai.
              </p>
            )}

            <Link
              href={`/tournaments/${featured.id}`}
              className="btn-primary w-full rounded-xl py-2 text-xs"
            >
              Lihat Bracket &amp; Detail
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </section>
        ) : null}

        {posts.length > 0 ? (
          <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                Komunitas Terbaru
              </h2>
              <Link
                href="/social"
                className="inline-flex items-center gap-1 text-xs text-[#9A9FA8] transition-colors hover:text-white"
              >
                Social
                <ArrowRight className="h-3 w-3" />
              </Link>
            </div>
            <div className="divide-y divide-white/[0.06]">
              {posts.map((p) => (
                <Link
                  key={p.id}
                  href={`/social#post-${p.id}`}
                  className="flex items-start gap-2.5 py-3 first:pt-1 last:pb-0 transition-opacity hover:opacity-85"
                >
                  <UserAvatar
                    username={p.author_username}
                    avatarUrl={p.author_avatar_url}
                    size="sm"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="truncate font-semibold text-[#F4F6F8]">
                        @{p.author_username}
                      </span>
                      <span className="inline-flex shrink-0 items-center gap-1 font-mono text-[11px] text-[#636A75]">
                        <MessageCircle className="h-3 w-3" />
                        {p.comments_count}
                      </span>
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-[#9A9FA8]">
                      {cleanPostSnippet(p.content)}
                    </p>
                  </div>
                </Link>
              ))}
            </div>
          </section>
        ) : null}
      </aside>
    </div>
  );
}
