"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Gamepad2, Plus, Search, Users, X } from "lucide-react";
import { apiFetch, apiFetchCached, ApiError, getPublicApiUrl, peekApiCache } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { getGameTheme } from "@/lib/format";
import type { GameOut, TeamOut } from "@/lib/types";
import { FilterDropdown } from "@/components/FilterDropdown";
import { ModalPortal } from "@/components/ModalPortal";
import { Toast } from "@/components/Toast";
import { TeamModal } from "@/components/TeamModal";

const message = (err: unknown) => (err instanceof ApiError ? err.message : "Terjadi kesalahan. Coba lagi.");

export function TeamsView({ initialTeamId }: { initialTeamId?: number }) {
  const { user } = useAuth();
  const [open, setOpen] = useState<{ id: number; invite?: boolean } | null>(
    initialTeamId ? { id: initialTeamId } : null,
  );
  const [tab, setTab] = useState<"mine" | "others">("mine");
  const [teams, setTeams] = useState<TeamOut[]>([]);
  const [invites, setInvites] = useState<TeamOut[]>([]);
  const [games, setGames] = useState<GameOut[]>([]);
  const [gameFilter, setGameFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [code, setCode] = useState("");
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ name: "", tag: "", game_id: 0, description: "" });
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  const isAdmin = user?.role === "admin";
  const view = user && !isAdmin ? tab : "others";
  const hasFilter = gameFilter !== "all" || query.trim() !== "";

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const cachedGames = peekApiCache<GameOut[]>("/api/games", 300_000);
    if (cachedGames) setGames(cachedGames);
    apiFetchCached<GameOut[]>("/api/games", { token: null }, 300_000).then(setGames).catch((e) => setError(message(e)));
    // Link undangan: /teams?code=XXXX
    const fromLink = new URLSearchParams(window.location.search).get("code");
    if (fromLink) {
      setCode(fromLink.toUpperCase());
      setTab("others");
    }
  }, []);

  const load = useCallback(async () => {
    const id = ++latest.current;
    const qs = new URLSearchParams();
    if (gameFilter !== "all") qs.set("game_id", gameFilter);
    if (debouncedQuery) qs.set("q", debouncedQuery);
    if (user) qs.set("mine", String(view === "mine"));
    const teamsPath = `/api/teams?${qs}`;
    const cachedTeams = peekApiCache<TeamOut[]>(teamsPath);
    const cachedInvites = user ? peekApiCache<TeamOut[]>("/api/teams/invitations/mine") : undefined;
    if (cachedTeams) {
      setTeams(cachedTeams);
      if (cachedInvites) setInvites(cachedInvites);
      setLoading(false);
    } else {
      setLoading(true);
    }
    try {
      const [list, pending] = await Promise.all([
        apiFetchCached<TeamOut[]>(teamsPath, {}, 15_000),
        user ? apiFetchCached<TeamOut[]>("/api/teams/invitations/mine", {}, 15_000) : Promise.resolve([]),
      ]);
      if (id !== latest.current) return;
      setTeams(list);
      setInvites(pending);
    } catch (e) {
      if (id !== latest.current) return;
      if (!cachedTeams) setError(message(e));
    } finally {
      if (id === latest.current) setLoading(false);
    }
  }, [gameFilter, debouncedQuery, user, view]);

  useEffect(() => { void load(); }, [load]);

  async function submit(e: FormEvent, fn: () => Promise<{ id: number }>, invite = false) {
    e.preventDefault();
    setError(null);
    try {
      const team = await fn();
      setCreating(false);
      setOpen({ id: team.id, invite });
      await load();
    } catch (err) {
      setError(message(err));
    }
  }

  async function answer(id: number, accept: boolean) {
    try {
      await apiFetch(`/api/teams/${id}/invitation${accept ? "/accept" : ""}`, { method: accept ? "POST" : "DELETE" });
      if (accept) setOpen({ id });
      await load();
    } catch (err) {
      setError(message(err));
    }
  }

  const teamGames = games.filter((g) => g.participant_type === "team");
  const gameName = (id: number) => games.find((g) => g.id === id)?.name ?? "";

  return (
    <div className="space-y-4">
      <div className="pointer-events-none fixed right-4 top-20 z-[100] w-[min(22rem,calc(100vw-2rem))]">
        <Toast type="error" message={error} onClose={setError} />
      </div>

      {invites.length > 0 ? (
        <section className="card space-y-2">
          <h2 className="text-sm font-semibold text-[#FDE68A]">Undangan untukmu ({invites.length})</h2>
          {invites.map((t) => (
            <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <button type="button" onClick={() => setOpen({ id: t.id })} className="hover:underline">[{t.tag}] {t.name} <span className="text-[#9A9FA8]">{gameName(t.game_id)}</span></button>
              <span className="flex gap-2">
                <button type="button" onClick={() => void answer(t.id, true)} className="btn-primary text-xs">Terima</button>
                <button type="button" onClick={() => void answer(t.id, false)} className="btn-secondary text-xs">Tolak</button>
              </span>
            </div>
          ))}
        </section>
      ) : null}

      <div className="space-y-2.5">
        {user && !isAdmin ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {(["mine", "others"] as const).map((key) => {
                const active = tab === key;
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => { setTeams([]); setTab(key); }}
                    className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${active
                      ? "border-white/[0.2] bg-white/[0.1] text-[#F4F6F8]"
                      : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:border-white/[0.14] hover:text-[#F4F6F8]"
                      }`}
                  >
                    {key === "mine" ? "Tim saya" : "Cari tim"}
                  </button>
                );
              })}
            </div>
            <button
              type="button"
              onClick={() => setCreating(true)}
              className="btn-primary shrink-0 rounded-full px-4 py-1.5 text-xs font-semibold"
            >
              <Plus className="h-3.5 w-3.5" />
              Buat Tim
            </button>
          </div>
        ) : null}

        <div className="flex flex-nowrap items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#9A9FA8]"
              aria-hidden="true"
            />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Cari tim atau tag..."
              aria-label="Cari tim"
              className="input-field h-9 rounded-xl pl-8 pr-7 text-xs sm:h-10 sm:pl-9 sm:pr-8"
            />
            {query ? (
              <button
                type="button"
                aria-label="Hapus pencarian"
                onClick={() => setQuery("")}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-[#636A75] hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
          <FilterDropdown
            ariaLabel="Filter game"
            title="Filter Game"
            value={gameFilter}
            onChange={setGameFilter}
            icon={<Gamepad2 className="h-4 w-4" aria-hidden="true" />}
            iconOnlyMobile
            searchable
            isActive={gameFilter !== "all"}
            className="sm:w-48"
            options={[
              { value: "all", label: "Semua Game" },
              ...teamGames.map((g) => ({
                value: String(g.id),
                label: g.name,
                gameLogoName: g.name,
              })),
            ]}
          />
        </div>
      </div>

      {user && !isAdmin && view === "others" ? (
        <form
          className="flex flex-col gap-1.5 text-xs sm:flex-row sm:items-center sm:gap-2"
          onSubmit={(e) => void submit(e, () => apiFetch("/api/teams/join", { method: "POST", body: JSON.stringify({ invite_code: code.trim() }) }))}
        >
          <span className="text-[#636A75]">Punya kode undangan?</span>
          <div className="flex items-center gap-2">
            <input
              required
              minLength={4}
              maxLength={16}
              value={code}
              onChange={(e) => setCode(e.target.value.toUpperCase())}
              placeholder="Masukkan kode"
              aria-label="Kode undangan"
              className="min-w-0 flex-1 rounded-lg border border-white/[0.1] bg-white/[0.03] px-2.5 py-1.5 font-mono text-xs text-[#F4F6F8] placeholder-[#636A75] focus:border-white/[0.24] focus:outline-none sm:w-36 sm:flex-none sm:py-1"
            />
            <button
              type="submit"
              className="shrink-0 rounded-lg border border-white/[0.14] bg-white/[0.05] px-3.5 py-1.5 text-xs font-medium text-[#CBD2DC] transition-colors hover:border-white/[0.24] hover:bg-white/[0.1] hover:text-white sm:py-1"
            >
              Gabung
            </button>
          </div>
        </form>
      ) : null}

      {loading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3, 4, 5, 6].map((n) => (
            <div key={n} className="surface-panel h-20 animate-pulse rounded-xl" />
          ))}
        </div>
      ) : teams.length === 0 ? (
        <div className="surface-panel flex flex-col items-center gap-3 p-10 text-center">
          <Users className="h-8 w-8 text-[#636A75]" />
          <p className="text-sm text-[#9A9FA8]">
            {view === "mine" && !hasFilter
              ? "Kamu belum punya tim. Buat tim baru atau cari tim yang membuka rekrutmen."
              : "Tidak ada tim yang cocok."}
          </p>
          {hasFilter ? (
            <button
              type="button"
              onClick={() => {
                setGameFilter("all");
                setQuery("");
                setDebouncedQuery("");
              }}
              className="btn-secondary text-xs"
            >
              Reset Filter
            </button>
          ) : view === "mine" && user && !isAdmin ? (
            <button type="button" onClick={() => setCreating(true)} className="btn-primary text-xs">
              <Plus className="h-3.5 w-3.5" />
              Buat Tim
            </button>
          ) : null}
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {teams.map((t) => {
            const full = t.member_count >= t.max_roster;
            const gName = gameName(t.game_id);
            const gameTheme = getGameTheme(gName);
            return (
              <button
                type="button"
                key={t.id}
                onClick={() => setOpen({ id: t.id })}
                className="group flex items-center gap-3.5 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-3.5 text-left transition-colors hover:border-white/[0.18] hover:bg-white/[0.045]"
              >
                <span className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/[0.08] bg-white/[0.07] font-mono text-xs font-bold uppercase text-[#F4F6F8] transition-colors group-hover:bg-white/[0.11]">
                  {t.logo_url ? (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img
                      src={t.logo_url.startsWith("/uploads/") ? `${getPublicApiUrl()}${t.logo_url}` : t.logo_url}
                      alt={t.name}
                      loading="lazy"
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    t.tag
                  )}
                </span>
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="block truncate text-sm font-semibold leading-tight text-[#F4F6F8]">
                    {t.name}
                  </span>
                  <span className="flex items-center gap-1.5 text-xs text-[#9A9FA8]">
                    {gameTheme.logoSrc ? (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img
                        src={gameTheme.logoSrc}
                        alt=""
                        loading="lazy"
                        className={`h-4 w-4 shrink-0 ${
                          gameTheme.fullBleedLogo
                            ? "rounded-[4px] object-cover"
                            : "object-contain"
                        } ${gameTheme.invertLogo ? "game-logo-invert" : ""}`}
                      />
                    ) : null}
                    <span className="truncate">{gName}</span>
                  </span>
                  <span className="flex items-center gap-1.5 text-[11px] font-medium">
                    <Users className="h-3.5 w-3.5 shrink-0 text-[#9A9FA8]" aria-hidden="true" />
                    <span className="tabular-nums text-[#9A9FA8]">
                      {t.member_count}/{t.max_roster}
                    </span>
                    <span className="text-[#636A75]">·</span>
                    <span className={full ? "text-[#9A9FA8]" : "text-[#34D399]"}>
                      {full ? "Penuh" : "Buka rekrutmen"}
                    </span>
                  </span>
                </span>
                {t.pending_count > 0 ? (
                  <span className="badge" aria-label={`${t.pending_count} permintaan gabung`}>
                    {t.pending_count}
                  </span>
                ) : null}
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-white/[0.1] bg-white/[0.04] text-[#9A9FA8] transition-colors group-hover:border-white/[0.2] group-hover:bg-white/[0.09] group-hover:text-[#F4F6F8]">
                  <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                </span>
              </button>
            );
          })}
        </div>
      )}

      {creating ? (
        <ModalPortal onClose={() => setCreating(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Buat tim"
            className="fixed inset-0 z-[90] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setCreating(false);
            }}
          >
            <form
              className="w-full max-w-md overflow-hidden rounded-2xl border border-white/[0.12] bg-[#12151C]/98 shadow-2xl backdrop-blur-xl"
              onSubmit={(e) =>
                void submit(
                  e,
                  () =>
                    apiFetch("/api/teams", {
                      method: "POST",
                      body: JSON.stringify({
                        ...form,
                        game_id: form.game_id || teamGames[0]?.id,
                        description: form.description || null,
                      }),
                    }),
                  true
                )
              }
            >
              <div className="flex items-start justify-between gap-3 border-b border-white/[0.08] px-5 py-4">
                <div>
                  <h2 className="text-sm font-semibold text-[#F4F6F8]">Buat Tim</h2>
                  <p className="mt-0.5 text-[11px] text-[#636A75]">
                    Pilih game dan atur identitas tim kamu.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setCreating(false)}
                  aria-label="Tutup"
                  className="rounded-lg p-1 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="space-y-3.5 px-5 py-4">
                <label className="block space-y-1.5">
                  <span className="text-[11px] font-medium text-[#9A9FA8]">Game</span>
                  <select
                    autoFocus
                    aria-label="Game"
                    value={form.game_id || teamGames[0]?.id || ""}
                    onChange={(e) => setForm({ ...form, game_id: Number(e.target.value) })}
                    className="input-field text-xs"
                  >
                    {teamGames.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name} ({g.team_size} pemain inti)
                      </option>
                    ))}
                  </select>
                </label>

                <div className="grid gap-3 sm:grid-cols-[1fr_110px]">
                  <label className="block space-y-1.5">
                    <span className="text-[11px] font-medium text-[#9A9FA8]">Nama tim</span>
                    <input
                      required
                      minLength={3}
                      maxLength={80}
                      value={form.name}
                      onChange={(e) => setForm({ ...form, name: e.target.value })}
                      placeholder="Mis. Garuda Esports"
                      aria-label="Nama tim"
                      className="input-field text-xs"
                    />
                  </label>
                  <label className="block space-y-1.5">
                    <span className="text-[11px] font-medium text-[#9A9FA8]">Tag</span>
                    <input
                      required
                      minLength={2}
                      maxLength={10}
                      value={form.tag}
                      onChange={(e) => setForm({ ...form, tag: e.target.value })}
                      placeholder="GRD"
                      aria-label="Tag tim"
                      className="input-field font-mono text-xs uppercase"
                    />
                  </label>
                </div>

                <label className="block space-y-1.5">
                  <span className="text-[11px] font-medium text-[#9A9FA8]">
                    Deskripsi <span className="text-[#636A75]">(opsional)</span>
                  </span>
                  <input
                    maxLength={500}
                    value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })}
                    placeholder="Tentang tim kamu..."
                    aria-label="Deskripsi"
                    className="input-field text-xs"
                  />
                </label>
              </div>

              <div className="flex items-center justify-end gap-2 border-t border-white/[0.08] bg-white/[0.015] px-5 py-3">
                <button
                  type="button"
                  onClick={() => setCreating(false)}
                  className="rounded-lg border border-white/[0.1] bg-transparent px-3.5 py-1.5 text-xs font-medium text-[#9A9FA8] transition-colors hover:bg-white/[0.06] hover:text-white"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  className="rounded-lg border border-white/[0.22] bg-white/[0.12] px-4 py-1.5 text-xs font-semibold text-white transition-colors hover:border-white/[0.32] hover:bg-white/[0.18]"
                >
                  Buat Tim
                </button>
              </div>
            </form>
          </div>
        </ModalPortal>
      ) : null}

      {open ? <TeamModal key={open.id} id={open.id} invite={open.invite} onClose={() => { setOpen(null); void load(); }} /> : null}
    </div>
  );
}
