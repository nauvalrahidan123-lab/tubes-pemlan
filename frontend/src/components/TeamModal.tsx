"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import { Pencil, Search, X } from "lucide-react";
import { apiFetch, ApiError, getPublicApiUrl } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatTournamentFormat } from "@/lib/format";
import type { GameOut, TeamDetailOut, TeamHistoryOut } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";
import { Toast } from "@/components/Toast";
import { UserAvatar } from "@/components/UserAvatar";
import { ConfirmDialog, type Confirmation } from "@/components/ConfirmDialog";

const OUTCOME: Record<string, string> = { win: "Menang", loss: "Kalah", draw: "Seri", played: "Selesai", pending: "Belum selesai" };
const TABS = ["Statistik", "Member"] as const;

export function TeamModal({ id, invite, onClose }: { id: number; invite?: boolean; onClose: () => void }) {
  const { user } = useAuth();
  const [team, setTeam] = useState<TeamDetailOut | null>(null);
  const [history, setHistory] = useState<TeamHistoryOut | null>(null);
  const [games, setGames] = useState<GameOut[]>([]);
  const [tab, setTab] = useState<(typeof TABS)[number]>(invite ? "Member" : "Statistik");
  const [confirm, setConfirm] = useState<Confirmation | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploadingLogo, setUploadingLogo] = useState(false);
  const [username, setUsername] = useState("");
  const [suggestions, setSuggestions] = useState<{ user_id: number; username: string }[]>([]);
  const [guest, setGuest] = useState({ name: "", in_game_id: "" });
  const [edit, setEdit] = useState({ name: "", tag: "", description: "" });

  const fail = (e: unknown) => setError(e instanceof ApiError ? e.message : "Terjadi kesalahan. Coba lagi.");

  const load = useCallback(async () => {
    try {
      const [detail, hist] = await Promise.all([
        apiFetch<TeamDetailOut>(`/api/teams/${id}`),
        apiFetch<TeamHistoryOut>(`/api/teams/${id}/history`),
      ]);
      setTeam(detail);
      setHistory(hist);
      setEdit({ name: detail.name, tag: detail.tag, description: detail.description ?? "" });
    } catch (e) {
      fail(e);
    }
  }, [id]);

  useEffect(() => { void load(); }, [load, user]);
  useEffect(() => { apiFetch<GameOut[]>("/api/games", { token: null }).then(setGames).catch(fail); }, []);

  const isLeader = Boolean(user && team && user.id === team.leader_id);

  // Esc menutup popup, kecuali dialog konfirmasi sedang terbuka.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !confirm && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirm, onClose]);

  useEffect(() => {
    if (!isLeader || !username.trim()) { setSuggestions([]); return; }
    let stale = false;
    const timer = setTimeout(() => {
      apiFetch<{ user_id: number; username: string }[]>(`/api/teams/${id}/user-suggestions?q=${encodeURIComponent(username.trim())}`)
        .then((list) => { if (!stale) setSuggestions(list); })
        .catch(() => undefined);
    }, 250);
    return () => { stale = true; clearTimeout(timer); };
  }, [id, isLeader, username]);

  async function act(path: string, method: string, success: string, body?: object) {
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/api/teams/${id}${path}`, { method, body: body ? JSON.stringify(body) : undefined });
      setMessage(success);
      await load();
      return true;
    } catch (e) {
      fail(e);
      return false;
    }
  }

  async function disband() {
    try {
      await apiFetch(`/api/teams/${id}`, { method: "DELETE" });
      onClose();
    } catch (e) {
      fail(e);
    }
  }

  async function handleLogoUpload(file: File | null) {
    if (!file || uploadingLogo) return;
    if (!file.type.startsWith("image/")) {
      setError("Format logo harus PNG, JPG, WEBP, atau GIF.");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError("Ukuran logo maksimal 5 MB.");
      return;
    }
    setUploadingLogo(true);
    setError(null);
    setMessage(null);
    try {
      await apiFetch<{ logo_url: string }>(`/api/teams/${id}/logo`, {
        method: "POST",
        headers: { "Content-Type": file.type },
        body: file,
      });
      setMessage("Logo tim berhasil diperbarui.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengunggah logo tim.");
    } finally {
      setUploadingLogo(false);
    }
  }

  async function copy(text: string, success: string) {
    try {
      await navigator.clipboard.writeText(text);
      setMessage(success);
    } catch {
      setError("Tidak bisa menyalin. Salin manual dari layar.");
    }
  }

  const toasts = (
    <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
      <Toast type="success" message={message} onClose={setMessage} />
      <Toast type="error" message={error} onClose={setError} />
    </div>
  );
  const frame = (children: React.ReactNode) => {
    const dialog = (
      <div
        role="dialog"
        aria-modal="true"
        aria-label={team?.name ?? "Detail tim"}
        className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
        onMouseDown={(e) => e.target === e.currentTarget && onClose()}
      >
        {toasts}
        <ConfirmDialog value={confirm} onClose={() => setConfirm(null)} />
        <div className="card relative flex max-h-[82vh] w-full max-w-2xl flex-col overflow-hidden !p-0">
          <button
            type="button"
            onClick={onClose}
            aria-label="Tutup"
            className="absolute right-3 top-3 z-10 rounded-md p-1.5 text-[#9A9FA8] hover:bg-white/10 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
          {children}
        </div>
      </div>
    );
    return typeof document !== "undefined" ? createPortal(dialog, document.body) : dialog;
  };
  if (!team) {
    return frame(
      error ? (
        <p className="p-6 pr-12 text-sm text-[#FF858F]">Tim tidak bisa dimuat.</p>
      ) : (
        <div className="space-y-5 p-6">
          <div className="flex items-start gap-4">
            <div className="h-14 w-14 shrink-0 animate-pulse rounded-2xl bg-white/[0.06]" />
            <div className="flex-1 space-y-2 pt-1">
              <div className="h-5 w-48 animate-pulse rounded bg-white/[0.08]" />
              <div className="h-3.5 w-32 animate-pulse rounded bg-white/[0.05]" />
            </div>
          </div>
          <div className="flex gap-5 border-b border-white/[0.07] pb-3">
            <div className="h-3.5 w-16 animate-pulse rounded bg-white/[0.08]" />
            <div className="h-3.5 w-16 animate-pulse rounded bg-white/[0.05]" />
          </div>
          <div className="space-y-2.5">
            {[1, 2, 3].map((n) => (
              <div key={n} className="h-12 animate-pulse rounded-xl bg-white/[0.04]" />
            ))}
          </div>
        </div>
      )
    );
  }
  const isMember = team.members.some((m) => m.user_id === user?.id);
  const size = team.member_count;
  const full = size >= team.max_roster;
  const done = history?.matches.filter((m) => m.outcome !== "pending") ?? [];
  const wins = done.filter((m) => m.outcome === "win").length;
  const stats: [string, string | number][] = [
    ["Pertandingan", done.length],
    ["Menang", wins],
    ["Kalah", done.filter((m) => m.outcome === "loss").length],
    ["Win rate", done.length ? `${Math.round((wins / done.length) * 100)}%` : "-"],
    ["Turnamen", history?.tournaments.length ?? 0],
  ];

  return frame(
    <>
      <header className="flex shrink-0 flex-wrap items-start justify-between gap-4 border-b border-white/[0.07] px-6 pb-4 pr-14 pt-6">
        <div className="flex min-w-0 items-start gap-4">
          <div className="relative shrink-0">
            <div className="flex h-14 w-14 items-center justify-center overflow-hidden rounded-2xl border border-white/[0.12] bg-white/[0.06] font-mono text-xs font-bold uppercase text-[#F4F6F8]">
              {team.logo_url ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={team.logo_url.startsWith("/uploads/") ? `${getPublicApiUrl()}${team.logo_url}` : team.logo_url}
                  alt={team.name}
                  className="h-full w-full object-cover"
                />
              ) : (
                team.tag
              )}
            </div>
            {isLeader || user?.role === "admin" ? (
              <label
                title="Ganti logo tim"
                aria-label="Ganti logo tim"
                className={`absolute -bottom-1 -right-1 inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-full border border-white/[0.2] bg-[#161922] text-[#F4F6F8] shadow-md transition-colors hover:bg-[#232836] ${
                  uploadingLogo ? "pointer-events-none opacity-60" : ""
                }`}
              >
                <Pencil className="h-3 w-3" />
                <input
                  type="file"
                  accept="image/*"
                  className="sr-only"
                  onChange={(e) => {
                    void handleLogoUpload(e.target.files?.[0] ?? null);
                    e.target.value = "";
                  }}
                />
              </label>
            ) : null}
          </div>
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded border border-white/[0.12] bg-white/[0.05] px-2 py-0.5 font-mono text-[11px] font-semibold tracking-wider text-[#CBD2DC]">
                {team.tag}
              </span>
              <h1 className="text-xl font-semibold tracking-tight text-[#F4F6F8]">{team.name}</h1>
            </div>
            <p className="text-xs text-[#636A75]">
              {games.find((g) => g.id === team.game_id)?.name}
              <span className="mx-1.5">·</span>
              <span className="font-mono tabular-nums text-[#9A9FA8]">
                {size}/{team.max_roster} anggota{full ? " (penuh)" : ""}
              </span>
            </p>
            {team.description ? (
              <p className="pt-0.5 text-sm leading-relaxed text-[#9A9FA8]">{team.description}</p>
            ) : null}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!user || isMember ? null : team.my_invitation ? (
            <>
              <button type="button" disabled={full} onClick={() => void act("/invitation/accept", "POST", "Kamu bergabung ke tim.")} className="btn-primary text-xs disabled:opacity-50">{full ? "Tim penuh" : "Terima undangan"}</button>
              <button type="button" onClick={() => void act("/invitation", "DELETE", "Undangan ditolak.")} className="btn-secondary text-xs">Tolak</button>
            </>
          ) : team.my_request_status === "pending" ? (
            <button type="button" onClick={() => void act("/join-requests", "DELETE", "Permintaan dibatalkan.")} className="btn-secondary text-xs">Batalkan permintaan</button>
          ) : team.my_request_status === "rejected" ? (
            <span className="text-xs text-[#FF858F]">Permintaan ditolak. Bisa minta lagi setelah 24 jam.</span>
          ) : full ? (
            <span className="text-xs text-[#9A9FA8]">Tim penuh</span>
          ) : (
            <button type="button" onClick={() => void act("/join-requests", "POST", "Permintaan terkirim.")} className="btn-primary text-xs">Minta gabung</button>
          )}
          {isMember && !isLeader ? (
            <button type="button" className="btn-secondary text-xs text-[#FF858F]" onClick={() => setConfirm({ title: `Keluar dari ${team.name}?`, body: "Kamu juga dihapus dari lineup turnamen yang belum dimulai.", action: "Keluar tim", run: () => void act("/leave", "POST", "Kamu keluar dari tim.") })}>Keluar tim</button>
          ) : null}
        </div>
      </header>

      <nav className="flex shrink-0 gap-5 border-b border-white/[0.07] px-6">
        {TABS.map((t) => (
          <button
            key={t}
            type="button"
            aria-pressed={tab === t}
            onClick={() => setTab(t)}
            className={`relative border-b-2 py-3 text-xs font-medium transition-colors ${
              tab === t
                ? "border-[#F4F6F8] text-[#F4F6F8]"
                : "border-transparent text-[#636A75] hover:text-[#CBD2DC]"
            }`}
          >
            {t}
            {t === "Member" && team.join_requests.length ? (
              <span className="ml-1.5 rounded-full bg-[#FBBF24]/20 px-1.5 py-0.5 font-mono text-[10px] text-[#FDE68A]">
                {team.join_requests.length}
              </span>
            ) : null}
          </button>
        ))}
      </nav>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-5">

      {tab === "Member" ? (
        <div className="space-y-4">
          {team.join_requests.length ? (
            <section className="card space-y-2">
              <h2 className="text-sm font-semibold text-[#FDE68A]">Permintaan gabung</h2>
              {team.join_requests.map((r) => (
                <div key={r.user_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                  <Link href={`/profile/${r.user_id}`} className="hover:underline">{r.username}</Link>
                  <span className="flex gap-2">
                    <button type="button" onClick={() => void act(`/join-requests/${r.user_id}/approve`, "POST", `${r.username} diterima.`)} className="btn-primary text-xs">Terima</button>
                    <button type="button" onClick={() => void act(`/join-requests/${r.user_id}`, "DELETE", `Permintaan ${r.username} ditolak.`)} className="btn-secondary text-xs">Tolak</button>
                  </span>
                </div>
              ))}
            </section>
          ) : null}

          <div className="overflow-hidden rounded-xl border border-white/[0.08] bg-white/[0.02]">
            <ul className="divide-y divide-white/[0.06]">
              {team.members.map((m) => {
                const isCap = m.user_id === team.leader_id;
                return (
                  <li key={m.user_id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                    <div className="flex min-w-0 items-center gap-3">
                      <UserAvatar
                        username={m.username}
                        avatarUrl={m.avatar_url}
                        size="md"
                        fallbackClassName={
                          isCap
                            ? "bg-[#FBBF24]/15 text-[#FDE68A]"
                            : "bg-white/[0.07] text-[#F4F6F8]"
                        }
                      />
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <Link href={`/profile/${m.user_id}`} className="truncate font-semibold text-[#F4F6F8] hover:underline">
                            {m.username}
                          </Link>
                          {isCap ? (
                            <span className="shrink-0 rounded-full bg-[#FBBF24]/15 px-2 py-0.5 text-[10px] font-medium text-[#FDE68A]">
                              Kapten
                            </span>
                          ) : null}
                        </div>
                        <div className="mt-0.5 truncate text-[11px] text-[#636A75]">
                          {m.in_game_id ? `ID: ${m.in_game_id}` : "ID game belum diisi"}
                        </div>
                      </div>
                    </div>
                    {isLeader && !isCap ? (
                      <details className="relative text-right">
                        <summary aria-label={`Menu ${m.username}`} className="cursor-pointer list-none rounded-lg border border-white/[0.08] bg-white/[0.03] px-2 py-1 text-xs text-[#9A9FA8] hover:bg-white/[0.08] hover:text-white">⋯</summary>
                        <div className="absolute right-0 top-full z-20 mt-1 w-40 rounded-xl border border-white/[0.12] bg-[#161922]/98 p-1 text-xs shadow-2xl backdrop-blur-xl">
                          <button type="button" className="block w-full rounded-lg px-2.5 py-1.5 text-left text-[#E2E8F0] hover:bg-white/[0.08]" onClick={() => setConfirm({ title: `Jadikan ${m.username} kapten?`, body: "Kamu kehilangan hak kapten.", action: "Pindahkan jabatan", run: () => void act("/transfer-leader", "POST", `${m.username} sekarang kapten.`, { new_leader_id: m.user_id }) })}>Jadikan kapten</button>
                          <button type="button" className="block w-full rounded-lg px-2.5 py-1.5 text-left text-[#FF858F] hover:bg-[#FF4655]/15" onClick={() => setConfirm({ title: `Keluarkan ${m.username}?`, body: "Ia juga dihapus dari lineup turnamen yang belum dimulai.", action: "Keluarkan", run: () => void act(`/members/${m.user_id}`, "DELETE", `${m.username} dikeluarkan.`) })}>Keluarkan</button>
                        </div>
                      </details>
                    ) : null}
                  </li>
                );
              })}
              {team.guests.map((g) => (
                <li key={`g${g.id}`} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/[0.05] text-xs font-semibold uppercase text-[#9A9FA8]">
                      {g.name[0]}
                    </span>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate font-medium text-[#CBD2DC]">{g.name}</span>
                        <span className="shrink-0 rounded-full bg-white/[0.06] px-2 py-0.5 text-[10px] text-[#9A9FA8]">Tamu</span>
                      </div>
                      <div className="mt-0.5 truncate text-[11px] text-[#636A75]">
                        {g.in_game_id ? `ID: ${g.in_game_id}` : "Tanpa akun"}
                      </div>
                    </div>
                  </div>
                  {isLeader ? (
                    <button type="button" className="rounded-lg px-2 py-1 text-xs text-[#FF858F] transition-colors hover:bg-[#FF4655]/10" onClick={() => setConfirm({ title: `Hapus ${g.name}?`, body: "Anggota tanpa akun ini dihapus dari tim.", action: "Hapus", run: () => void act(`/guests/${g.id}`, "DELETE", `${g.name} dihapus.`) })}>Hapus</button>
                  ) : null}
                </li>
              ))}
            </ul>
            {!full ? (
              <div className="border-t border-white/[0.06] bg-white/[0.015] px-4 py-2.5 text-xs text-[#636A75]">
                {team.max_roster - size} slot tersisa
              </div>
            ) : null}
          </div>

          {isLeader ? (
            <section className="space-y-3 rounded-xl border border-white/[0.08] bg-white/[0.02] p-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">Undang anggota</h2>
                {!full && team.invite_code ? (
                  <button
                    type="button"
                    className="text-[11px] text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
                    onClick={() => void copy(`${window.location.origin}/teams?code=${team.invite_code}`, "Link disalin. Berlaku untuk satu orang.")}
                  >
                    Salin link undangan
                  </button>
                ) : null}
              </div>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#636A75]" />
                <input
                  disabled={full}
                  autoComplete="off"
                  autoFocus={invite}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder={full ? "Tim sudah penuh" : "Cari username pemain..."}
                  aria-label="Cari username pemain"
                  className="input-field pl-9 text-xs"
                />
              </div>
              {username.trim() && !full ? (
                <ul className="max-h-52 divide-y divide-white/[0.06] overflow-y-auto rounded-lg border border-white/[0.08] bg-[#0B0D14]/60">
                  {suggestions.map((p) => {
                    const invited = team.invitations.some((i) => i.user_id === p.user_id);
                    return (
                      <li key={p.user_id} className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                        <span className="flex min-w-0 items-center gap-2.5">
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white/[0.08] text-[11px] font-semibold uppercase text-[#F4F6F8]">{p.username[0]}</span>
                          <Link href={`/profile/${p.user_id}`} className="truncate font-medium text-[#F4F6F8] hover:underline">{p.username}</Link>
                        </span>
                        <button
                          type="button"
                          disabled={invited}
                          className="shrink-0 rounded-full border border-white/[0.2] bg-white/[0.08] px-3 py-1 text-[11px] font-medium text-[#F4F6F8] transition-colors hover:bg-white/[0.15] disabled:opacity-40"
                          onClick={() => void act("/invitations", "POST", `Undangan terkirim ke ${p.username}.`, { username: p.username })}
                        >
                          {invited ? "Diundang" : "Undang"}
                        </button>
                      </li>
                    );
                  })}
                  {suggestions.length === 0 ? <li className="px-3 py-2.5 text-xs text-[#636A75]">Tidak ada pemain yang cocok.</li> : null}
                </ul>
              ) : null}
              {team.invitations.length ? (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[#9A9FA8]">
                  <span>Menunggu:</span>
                  {team.invitations.map((p) => (
                    <button key={p.user_id} type="button" aria-label={`Batalkan undangan ${p.username}`} className="rounded-full border border-white/[0.1] bg-white/[0.04] px-2.5 py-0.5 text-[#CBD2DC] transition-colors hover:border-[#FF4655]/40 hover:text-[#FF858F]" onClick={() => void act(`/invitations/${p.user_id}`, "DELETE", "Undangan dibatalkan.")}>{p.username} ✕</button>
                  ))}
                </div>
              ) : null}
              {!full ? (
                <details className="text-xs">
                  <summary className="cursor-pointer list-none text-[11px] text-[#636A75] hover:text-[#9A9FA8]">
                    + Tambah pemain tanpa akun
                  </summary>
                  <form className="mt-2.5 flex gap-2" onSubmit={async (e: FormEvent) => { e.preventDefault(); if (await act("/guests", "POST", "Pemain tanpa akun ditambahkan.", { name: guest.name, in_game_id: null })) setGuest({ name: "", in_game_id: "" }); }}>
                    <input required minLength={2} maxLength={50} value={guest.name} onChange={(e) => setGuest({ ...guest, name: e.target.value })} placeholder="Nama pemain tanpa akun" aria-label="Nama pemain tanpa akun" className="input-field text-xs" />
                    <button type="submit" className="shrink-0 rounded-lg border border-white/[0.14] bg-white/[0.05] px-3 py-1.5 text-xs font-medium text-[#CBD2DC] hover:bg-white/[0.1]">Tambah</button>
                  </form>
                </details>
              ) : null}
            </section>
          ) : null}
        </div>
      ) : null}

      {tab === "Statistik" ? (
        <div className="space-y-6">
          <dl className="grid grid-cols-2 divide-x divide-y divide-white/[0.06] overflow-hidden rounded-lg border border-white/[0.08] bg-[#07080A] sm:grid-cols-5 sm:divide-y-0">
            {stats.map(([label, value], idx) => (
              <div
                key={label}
                className={`px-3 py-3 text-center ${
                  idx === 0 ? "col-span-2 sm:col-span-1" : ""
                }`}
              >
                <dd className="font-mono text-xl font-semibold tabular-nums text-[#F4F6F8]">{value}</dd>
                <dt className="mt-0.5 text-[11px] text-[#636A75]">{label}</dt>
              </div>
            ))}
          </dl>

          <section className="space-y-2.5">
            <h2 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Turnamen Terbaru
            </h2>
            {history?.tournaments.length ? (
              <div className="divide-y divide-white/[0.06] overflow-hidden rounded-lg border border-white/[0.08] bg-white/[0.02]">
                {history.tournaments.slice(0, 3).map((t) => (
                  <Link
                    key={t.tournament_id}
                    href={`/tournaments/${t.tournament_id}`}
                    className="flex items-center justify-between gap-3 px-4 py-3 text-sm transition-colors hover:bg-white/[0.04]"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-[#F4F6F8]">{t.tournament_name}</div>
                      <div className="mt-0.5 text-xs text-[#636A75]">{formatTournamentFormat(t.format)}</div>
                    </div>
                    <StatusBadge status={t.status} />
                  </Link>
                ))}
              </div>
            ) : (
              <p className="text-xs text-[#636A75]">Belum terdaftar di turnamen mana pun.</p>
            )}
          </section>

          <section className="space-y-2.5">
            <h2 className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Pertandingan Terakhir
            </h2>
            {done.length ? (
              <div className="divide-y divide-white/[0.06] overflow-hidden rounded-lg border border-white/[0.08] bg-white/[0.02]">
                {done.slice(0, 5).map((m) => {
                  const isTeam2 = m.team2_id === team.id;
                  const myScore = isTeam2 ? m.score_p2 : m.score_p1;
                  const oppScore = isTeam2 ? m.score_p1 : m.score_p2;
                  return (
                    <Link
                      key={m.match_id}
                      href={`/tournaments/${m.tournament_id}`}
                      className="flex items-center justify-between gap-3 px-4 py-3 text-sm transition-colors hover:bg-white/[0.04]"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-[#E2E8F0]">{m.tournament_name}</div>
                        <div className="mt-0.5 font-mono text-[11px] text-[#636A75]">
                          Ronde {m.round_number}
                        </div>
                      </div>
                      <span
                        className={`shrink-0 rounded-full border px-2.5 py-0.5 font-mono text-xs font-medium tabular-nums ${
                          m.outcome === "win"
                            ? "border-[#34D399]/30 bg-[#34D399]/10 text-[#34D399]"
                            : m.outcome === "loss"
                              ? "border-[#FF4655]/30 bg-[#FF4655]/10 text-[#FF858F]"
                              : "border-white/[0.1] bg-white/[0.03] text-[#9A9FA8]"
                        }`}
                      >
                        {OUTCOME[m.outcome] ?? m.outcome}
                        {m.placement != null
                          ? ` · #${m.placement}`
                          : myScore != null && oppScore != null
                            ? ` ${myScore} - ${oppScore}`
                            : ""}
                      </span>
                    </Link>
                  );
                })}
              </div>
            ) : (
              <p className="text-xs text-[#636A75]">Belum ada pertandingan selesai.</p>
            )}
          </section>
        </div>
      ) : null}

      {tab === "Member" && (isLeader || user?.role === "admin") ? (
        <details className="group rounded-xl border border-white/[0.08] bg-white/[0.02]">
          <summary className="flex cursor-pointer list-none items-center justify-between px-4 py-3 text-xs font-semibold text-[#CBD2DC] transition-colors hover:text-white">
            <span>Pengaturan tim</span>
            <span className="text-[10px] text-[#636A75] transition-transform group-open:rotate-180">▾</span>
          </summary>
          <div className="space-y-4 border-t border-white/[0.07] p-4">
            {isLeader ? (
              <form
                className="space-y-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act("", "PATCH", "Perubahan disimpan.", { ...edit, description: edit.description || null });
                }}
              >
                <div className="grid gap-3 sm:grid-cols-[1fr_110px]">
                  <label className="space-y-1">
                    <span className="block text-[11px] font-medium text-[#9A9FA8]">Nama tim</span>
                    <input
                      required
                      minLength={3}
                      maxLength={80}
                      value={edit.name}
                      onChange={(e) => setEdit({ ...edit, name: e.target.value })}
                      aria-label="Nama tim"
                      className="input-field text-xs"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="block text-[11px] font-medium text-[#9A9FA8]">Tag</span>
                    <input
                      required
                      minLength={2}
                      maxLength={10}
                      value={edit.tag}
                      onChange={(e) => setEdit({ ...edit, tag: e.target.value })}
                      aria-label="Tag tim"
                      className="input-field font-mono text-xs uppercase"
                    />
                  </label>
                </div>
                <label className="block space-y-1">
                  <span className="block text-[11px] font-medium text-[#9A9FA8]">Deskripsi</span>
                  <input
                    maxLength={500}
                    value={edit.description}
                    onChange={(e) => setEdit({ ...edit, description: e.target.value })}
                    placeholder="Opsional"
                    aria-label="Deskripsi"
                    className="input-field text-xs"
                  />
                </label>
                <div className="flex justify-end pt-1">
                  <button
                    type="submit"
                    className="rounded-lg border border-white/[0.2] bg-white/[0.1] px-4 py-1.5 text-xs font-medium text-[#F4F6F8] transition-colors hover:border-white/[0.3] hover:bg-white/[0.16]"
                  >
                    Simpan perubahan
                  </button>
                </div>
              </form>
            ) : null}
            <div className="flex items-center justify-between gap-3 border-t border-white/[0.06] pt-3">
              <div>
                <p className="text-xs font-medium text-[#CBD2DC]">Zona bahaya</p>
                <p className="text-[11px] text-[#636A75]">Menghapus tim dan seluruh rosternya secara permanen.</p>
              </div>
              <button
                type="button"
                className="shrink-0 rounded-lg border border-[#FF4655]/35 bg-transparent px-3 py-1.5 text-xs font-medium text-[#FF858F] transition-colors hover:border-[#FF4655]/60 hover:bg-[#FF4655]/10"
                onClick={() =>
                  setConfirm({
                    title: `Bubarkan ${team.name}?`,
                    body: "Tim dan rosternya dihapus permanen.",
                    action: "Bubarkan tim",
                    run: () => void disband(),
                  })
                }
              >
                Bubarkan tim
              </button>
            </div>
          </div>
        </details>
      ) : null}
      </div>
    </>,
  );
}
