import { apiFetchCached } from "@/lib/api";

function safePrefetch(path: string, ttlMs: number, token?: string | null): void {
  if (typeof window === "undefined") return;
  void apiFetchCached(path, token === undefined ? {} : { token }, ttlMs).catch(() => {
    // Best-effort prefetch; swallow transient errors
  });
}

export function prefetchRouteData(href: string, userId?: number | null): void {
  if (typeof window === "undefined") return;
  if (href === "/tournaments") {
    safePrefetch("/api/games", 300_000, null);
    safePrefetch("/api/tournaments", 20_000);
    if (userId) safePrefetch("/api/tournaments/my-joined-ids", 60_000);
    return;
  }
  if (href === "/teams") {
    safePrefetch("/api/games", 300_000, null);
    if (userId) {
      safePrefetch("/api/teams?mine=true", 20_000);
      safePrefetch("/api/teams/invitations/mine", 20_000);
    } else {
      safePrefetch("/api/teams?", 20_000);
    }
    return;
  }
  if (href === "/social") {
    safePrefetch("/api/games", 300_000, null);
    safePrefetch("/api/posts?limit=20&offset=0", 20_000);
    return;
  }
  if (href === "/chat") {
    if (userId) safePrefetch("/api/chat/rooms", 20_000);
    return;
  }
  if (href === "/notifications") {
    if (userId) safePrefetch("/api/notifications", 20_000);
    return;
  }
  const profileMatch = href.match(/^\/profile\/(\d+)$/);
  if (profileMatch) {
    const id = profileMatch[1];
    safePrefetch("/api/games", 300_000, null);
    safePrefetch(`/api/users/${id}`, 20_000);
    safePrefetch(`/api/users/${id}/history`, 20_000);
    safePrefetch(`/api/users/${id}/game-accounts`, 30_000, null);
  }
}

export function prefetchTournamentDetail(tournamentId: number): void {
  if (typeof window === "undefined" || !Number.isFinite(tournamentId)) return;
  safePrefetch(`/api/tournaments/${tournamentId}`, 15_000);
  safePrefetch(`/api/tournaments/${tournamentId}/registrations`, 15_000);
  safePrefetch(`/api/tournaments/${tournamentId}/matches`, 15_000);
  safePrefetch(`/api/tournaments/${tournamentId}/leaderboard`, 15_000);
  safePrefetch(`/api/tournaments/${tournamentId}/staff`, 15_000, null);
  safePrefetch(`/api/tournaments/${tournamentId}/announcements`, 15_000, null);
}

export function scheduleIdleWarmup(userId?: number | null): () => void {
  if (typeof window === "undefined") return () => {};
  const timers: number[] = [];
  let cancelled = false;

  const tasks: Array<() => void> = [
    () => safePrefetch("/api/games", 300_000, null),
    () => safePrefetch("/api/tournaments", 20_000),
    () => safePrefetch(userId ? "/api/teams?mine=true" : "/api/teams?", 20_000),
    () => safePrefetch("/api/posts?limit=20&offset=0", 20_000),
  ];
  if (userId) {
    tasks.push(() => safePrefetch("/api/chat/rooms", 20_000));
  }

  const start = () => {
    if (cancelled) return;
    tasks.forEach((fn, index) => {
      const id = window.setTimeout(() => {
        if (!cancelled) fn();
      }, index * 350);
      timers.push(id);
    });
  };

  const initialTimer = window.setTimeout(start, 1200);
  timers.push(initialTimer);

  return () => {
    cancelled = true;
    for (const id of timers) {
      window.clearTimeout(id);
    }
  };
}
