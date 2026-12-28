import Image from "next/image";
import Link from "next/link";
import { ArrowRight, Plus } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { GameOut, LeaderboardRow, PostOut, TournamentOut } from "@/lib/types";
import { HeroArenaWorkspace } from "@/components/HeroArenaWorkspace";

export const revalidate = 30;

export default async function HomePage() {
  let tournaments: TournamentOut[] = [];
  let games: GameOut[] = [];
  let leaderboard: LeaderboardRow[] = [];
  let posts: PostOut[] = [];
  let featured: TournamentOut | null = null;

  try {
    const [tRes, gRes, pRes] = await Promise.all([
      apiFetch<TournamentOut[]>("/api/tournaments", {
        token: null,
        internal: true,
        next: { revalidate: 30 },
      }),
      apiFetch<GameOut[]>("/api/games", {
        token: null,
        internal: true,
        next: { revalidate: 30 },
      }),
      apiFetch<PostOut[]>("/api/posts?limit=3", {
        token: null,
        internal: true,
        next: { revalidate: 30 },
      }).catch(() => [] as PostOut[]),
    ]);
    tournaments = tRes;
    games = gRes;
    posts = pRes;
    featured =
      tournaments.find((t) => t.status === "ongoing") ||
      tournaments.find((t) => t.status === "open") ||
      tournaments[0] ||
      null;
    if (featured) {
      leaderboard = await apiFetch<LeaderboardRow[]>(
        `/api/tournaments/${featured.id}/leaderboard`,
        {
          token: null,
          internal: true,
          next: { revalidate: 30 },
        }
      );
    }
  } catch {
    // Graceful offline fallback when backend is not running during build/preview
  }

  const liveCount = tournaments.filter((t) => t.status === "ongoing").length;
  const openCount = tournaments.filter((t) => t.status === "open").length;

  return (
    <div className="space-y-10 pb-4">
      {/* Editorial Hero Banner */}
      <section className="relative overflow-hidden rounded-3xl border border-white/[0.08] bg-[#0B0D14]">
        {/* Subtle Arena Backdrop */}
        <div
          aria-hidden="true"
          className="hero-banner-backdrop pointer-events-none absolute inset-0"
          style={{
            maskImage:
              "linear-gradient(to left, rgba(0,0,0,0.85) 0%, rgba(0,0,0,0.3) 55%, transparent 90%)",
            WebkitMaskImage:
              "linear-gradient(to left, rgba(0,0,0,0.85) 0%, rgba(0,0,0,0.3) 55%, transparent 90%)",
          }}
        >
          <Image
            src="/images/arena-hero.jpg"
            alt=""
            fill
            priority
            sizes="100vw"
            quality={75}
            className="object-cover object-center"
          />
        </div>
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(600px circle at 15% 20%, rgba(255,70,85,0.12), transparent 65%)",
          }}
        />

        <div className="relative z-10 flex flex-col justify-between gap-8 px-6 py-10 sm:px-10 sm:py-14 lg:flex-row lg:items-end">
          <div className="max-w-2xl space-y-5">
            <h1 className="text-3xl font-semibold leading-[1.08] tracking-[-0.035em] text-white sm:text-5xl">
              Arena Kompetisi Esports.
              <span className="block text-[#8E95A2]">Tanding, Menang, Naik Peringkat.</span>
            </h1>

            <p className="max-w-lg text-sm leading-relaxed text-[#9A9FA8] sm:text-[15px]">
              Daftar turnamen, bangun squad, pantau bracket &amp; klasemen real-time, dan
              diskusi langsung dengan komunitas dalam satu platform.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Link
                href="/tournaments"
                className="btn-primary rounded-full px-5 py-2.5 text-xs font-semibold"
              >
                Jelajahi Turnamen
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
              <Link
                href="/tournaments/new"
                className="btn-secondary rounded-full px-5 py-2.5 text-xs font-medium"
              >
                <Plus className="h-3.5 w-3.5" />
                Buat Turnamen
              </Link>
            </div>
          </div>

          {/* Clean Numeric Summary */}
          <div className="flex flex-wrap items-center gap-6 border-t border-white/[0.08] pt-5 lg:border-l lg:border-t-0 lg:pl-8 lg:pt-0">
            <div>
              <div className="font-mono text-2xl font-semibold tabular-nums text-white">
                {tournaments.length}
              </div>
              <div className="mt-0.5 text-[11px] text-[#636A75]">Turnamen</div>
            </div>
            <div>
              <div className="font-mono text-2xl font-semibold tabular-nums text-[#FF858F]">
                {liveCount}
              </div>
              <div className="mt-0.5 text-[11px] text-[#636A75]">Berlangsung</div>
            </div>
            <div>
              <div className="font-mono text-2xl font-semibold tabular-nums text-[#34D399]">
                {openCount}
              </div>
              <div className="mt-0.5 text-[11px] text-[#636A75]">Buka Daftar</div>
            </div>
            <div>
              <div className="font-mono text-2xl font-semibold tabular-nums text-white">
                {games.length}
              </div>
              <div className="mt-0.5 text-[11px] text-[#636A75]">Game</div>
            </div>
          </div>
        </div>
      </section>

      {/* Main Live Hub */}
      <HeroArenaWorkspace
        tournaments={tournaments}
        games={games}
        leaderboard={leaderboard}
        featured={featured}
        posts={posts}
      />
    </div>
  );
}
