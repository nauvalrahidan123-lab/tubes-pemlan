"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Eye, EyeOff, Flag, Pencil, Trophy, X } from "lucide-react";
import { apiFetch, ApiError, getPublicApiUrl } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatShortDate, formatTournamentFormat } from "@/lib/format";
import type { GameOut, UserGameAccountOut, UserHistoryOut, UserProfileOut } from "@/lib/types";
import { ModalPortal } from "@/components/ModalPortal";
import { StatusBadge } from "@/components/StatusBadge";
import { Toast } from "@/components/Toast";
import { UserAvatar } from "@/components/UserAvatar";

type ProfileTab = "overview" | "matches" | "settings";

const OUTCOME_LABEL: Record<string, string> = {
  win: "Menang",
  loss: "Kalah",
  draw: "Seri",
  played: "Selesai",
  pending: "Menunggu",
};

const OUTCOME_STYLE: Record<string, string> = {
  win: "border-[#34D399]/30 bg-[#34D399]/10 text-[#A7F3D0]",
  loss: "border-[#FF4655]/30 bg-[#FF4655]/10 text-[#FF858F]",
  draw: "border-[#FBBF24]/30 bg-[#FBBF24]/10 text-[#FDE68A]",
  played: "border-white/[0.14] bg-white/[0.06] text-[#CBD2DC]",
  pending: "border-[#60A5FA]/30 bg-[#60A5FA]/10 text-[#BFDBFE]",
};

function resolveAvatarUrl(url?: string | null): string | null {
  if (!url) return null;
  const cleaned = url.trim();
  if (/^https?:\/\//i.test(cleaned)) return cleaned;
  if (cleaned.startsWith("/uploads/")) return `${getPublicApiUrl()}${cleaned}`;
  return null;
}

export default function UserProfilePage() {
  const params = useParams<{ id: string }>();
  const userId = Number(params.id);
  const { user, refreshUser } = useAuth();

  const [tab, setTab] = useState<ProfileTab>("overview");
  const [profile, setProfile] = useState<UserProfileOut | null>(null);
  const [history, setHistory] = useState<UserHistoryOut | null>(null);
  const [games, setGames] = useState<GameOut[]>([]);
  const [gameAccounts, setGameAccounts] = useState<UserGameAccountOut[]>([]);
  const [avatarBroken, setAvatarBroken] = useState(false);

  const [ignGameId, setIgnGameId] = useState<string>("");
  const [ignValue, setIgnValue] = useState("");
  const [ignServerId, setIgnServerId] = useState("");

  const [showReportUser, setShowReportUser] = useState(false);
  const [reportReason, setReportReason] = useState("");

  const [displayName, setDisplayName] = useState("");
  const [bio, setBio] = useState("");
  const [favoriteGameId, setFavoriteGameId] = useState<string>("");
  const [uploadingAvatar, setUploadingAvatar] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPasswords, setShowPasswords] = useState(false);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const isMe = user?.id === userId;

  const loadProfile = useCallback(async () => {
    setError(null);
    setAvatarBroken(false);
    try {
      const [p, h, gList, accs] = await Promise.all([
        apiFetch<UserProfileOut>(`/api/users/${userId}`),
        apiFetch<UserHistoryOut>(`/api/users/${userId}/history`),
        apiFetch<GameOut[]>("/api/games", { token: null }),
        apiFetch<UserGameAccountOut[]>(`/api/users/${userId}/game-accounts`, { token: null }),
      ]);
      setProfile(p);
      setHistory(h);
      setGames(gList);
      setGameAccounts(accs);
      if (gList.length > 0 && !ignGameId) setIgnGameId(String(gList[0].id));
      setDisplayName(p.display_name || "");
      setBio(p.bio || "");
      setFavoriteGameId(p.favorite_game_id ? String(p.favorite_game_id) : "");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memuat profil pengguna.");
    }
  }, [userId]);

  useEffect(() => {
    if (!Number.isNaN(userId)) void loadProfile();
  }, [userId, loadProfile]);

  async function handleUpdateProfile(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await apiFetch("/api/users/me/profile", {
        method: "PATCH",
        body: JSON.stringify({
          display_name: displayName || null,
          bio: bio || null,
          favorite_game_id: favoriteGameId ? Number(favoriteGameId) : null,
        }),
      });
      setMessage("Profil berhasil diperbarui.");
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memperbarui profil.");
    }
  }

  async function handleAvatarUpload(file: File | null) {
    if (!file || uploadingAvatar) return;
    if (!file.type.startsWith("image/")) {
      setError("File harus berupa gambar (PNG, JPG, WEBP, atau GIF).");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError("Ukuran foto maksimal 5 MB.");
      return;
    }
    setUploadingAvatar(true);
    setError(null);
    setMessage(null);
    try {
      await apiFetch<{ avatar_url: string }>("/api/users/me/avatar", {
        method: "POST",
        headers: { "Content-Type": file.type },
        body: file,
      });
      setMessage("Foto profil berhasil diperbarui.");
      await Promise.all([loadProfile(), refreshUser()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengunggah foto profil.");
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleRemoveAvatar() {
    if (uploadingAvatar) return;
    setUploadingAvatar(true);
    setError(null);
    setMessage(null);
    try {
      await apiFetch("/api/users/me/avatar", { method: "DELETE" });
      setMessage("Foto profil dihapus.");
      await Promise.all([loadProfile(), refreshUser()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menghapus foto profil.");
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleChangePassword(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    if (newPassword !== confirmPassword) {
      setError("Konfirmasi password baru tidak cocok.");
      return;
    }
    try {
      await apiFetch("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setMessage("Password berhasil diperbarui.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengubah password.");
    }
  }

  async function handleSaveGameAccount(e: FormEvent) {
    e.preventDefault();
    if (!ignGameId || !ignValue.trim()) return;
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/api/users/me/game-accounts/${ignGameId}`, {
        method: "PUT",
        body: JSON.stringify({
          in_game_id: ignValue.trim(),
          server_id: ignServerId.trim() || null,
        }),
      });
      setIgnValue("");
      setIgnServerId("");
      setMessage("Akun game (IGN) berhasil disimpan.");
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menyimpan akun game.");
    }
  }

  async function handleReportUser(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await apiFetch("/api/reports", {
        method: "POST",
        body: JSON.stringify({
          target_type: "user",
          target_id: userId,
          reason: reportReason.trim(),
        }),
      });
      setReportReason("");
      setShowReportUser(false);
      setMessage("Laporan telah dikirim ke antrean moderasi Admin.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengirim laporan.");
    }
  }

  async function handleToggleFollow() {
    if (!profile) return;
    setError(null);
    setMessage(null);
    const currentlyFollowing = Boolean(profile.is_following);
    try {
      await apiFetch(`/api/users/${userId}/follow`, {
        method: currentlyFollowing ? "DELETE" : "POST",
      });
      setMessage(currentlyFollowing ? "Berhenti mengikuti." : "Berhasil mengikuti pengguna.");
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengubah status follow.");
    }
  }

  if (!profile) {
    return (
      <div className="mx-auto max-w-4xl space-y-5">
        {error ? (
          <div className="surface-panel p-8 text-center text-sm text-[#FF858F]">{error}</div>
        ) : (
          <>
            <div className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-6">
              <div className="flex items-start gap-4">
                <div className="h-20 w-20 shrink-0 animate-pulse rounded-full bg-white/[0.07]" />
                <div className="flex-1 space-y-2.5 pt-2">
                  <div className="h-5 w-48 animate-pulse rounded bg-white/[0.08]" />
                  <div className="h-3.5 w-28 animate-pulse rounded bg-white/[0.05]" />
                  <div className="h-3.5 w-72 animate-pulse rounded bg-white/[0.04]" />
                </div>
              </div>
              <div className="mt-5 flex gap-6 border-t border-white/[0.06] pt-4">
                {[1, 2, 3, 4].map((n) => (
                  <div key={n} className="h-3.5 w-20 animate-pulse rounded bg-white/[0.05]" />
                ))}
              </div>
            </div>
            <div className="flex gap-6 border-b border-white/[0.08] px-1 pb-3">
              <div className="h-3.5 w-20 animate-pulse rounded bg-white/[0.08]" />
              <div className="h-3.5 w-24 animate-pulse rounded bg-white/[0.05]" />
            </div>
            <div className="grid gap-5 lg:grid-cols-2">
              <div className="h-40 animate-pulse rounded-2xl border border-white/[0.08] bg-white/[0.025]" />
              <div className="h-40 animate-pulse rounded-2xl border border-white/[0.08] bg-white/[0.025]" />
            </div>
          </>
        )}
      </div>
    );
  }

  const tabs: Array<{ key: ProfileTab; label: string; count?: number }> = [
    { key: "overview", label: "Ringkasan" },
    { key: "matches", label: "Pertandingan", count: history?.matches.length ?? 0 },
    ...(isMe ? [{ key: "settings" as const, label: "Pengaturan" }] : []),
  ];

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <Toast type="success" message={message} onClose={setMessage} />
        <Toast type="error" message={error} onClose={setError} />
      </div>

      {/* Hero Profile Header */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-4">
            <div className="relative shrink-0">
              {resolveAvatarUrl(profile.avatar_url) && !avatarBroken ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={resolveAvatarUrl(profile.avatar_url)!}
                  alt={profile.display_name || profile.username}
                  loading="lazy"
                  onError={() => setAvatarBroken(true)}
                  className="h-20 w-20 rounded-full bg-[#11141A] object-cover ring-2 ring-white/[0.12]"
                />
              ) : (
                <div className="flex h-20 w-20 items-center justify-center rounded-full bg-white/[0.08] text-xl font-semibold uppercase text-[#F4F6F8] ring-2 ring-white/[0.12]">
                  {profile.username.slice(0, 2)}
                </div>
              )}
              {isMe ? (
                <label
                  title="Ganti foto profil"
                  aria-label="Ganti foto profil"
                  className={`absolute -bottom-0.5 -right-0.5 inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full border border-white/[0.2] bg-[#161922] text-[#F4F6F8] shadow-md transition-colors hover:bg-[#232836] ${
                    uploadingAvatar ? "pointer-events-none opacity-60" : ""
                  }`}
                >
                  <Pencil className="h-3.5 w-3.5" />
                  <input
                    type="file"
                    accept="image/*"
                    className="sr-only"
                    onChange={(e) => {
                      void handleAvatarUpload(e.target.files?.[0] ?? null);
                      e.target.value = "";
                    }}
                  />
                </label>
              ) : null}
            </div>
            <div className="min-w-0 pt-0.5">
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <h1 className="text-xl font-semibold tracking-tight text-[#F4F6F8]">
                  {profile.display_name || profile.username}
                </h1>
                {profile.role === "admin" ? (
                  <span className="rounded-full border border-[#FF4655]/35 bg-[#FF4655]/10 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#FF858F]">
                    Admin
                  </span>
                ) : null}
                {profile.favorite_game_name ? (
                  <span className="text-xs text-[#9A9FA8]">{profile.favorite_game_name}</span>
                ) : null}
              </div>
              <div className="mt-0.5 text-xs text-[#636A75]">
                @{profile.username}
                {profile.role !== "admin" && profile.is_organizer ? " · Organizer" : ""}
              </div>
              {profile.bio ? (
                <p className="mt-2.5 max-w-xl text-sm leading-relaxed text-[#CBD2DC]">
                  {profile.bio}
                </p>
              ) : null}
            </div>
          </div>

          <div className="flex items-center gap-2">
            {!isMe && user ? (
              <>
                <button
                  type="button"
                  onClick={() => void handleToggleFollow()}
                  className={
                    profile.is_following
                      ? "btn-secondary px-3.5 py-1.5 text-xs"
                      : "btn-primary px-4 py-1.5 text-xs"
                  }
                >
                  {profile.is_following ? "Mengikuti" : "Follow"}
                </button>
                {user.role !== "admin" ? (
                  <button
                    type="button"
                    title="Laporkan pengguna"
                    aria-label="Laporkan pengguna"
                    onClick={() => setShowReportUser((v) => !v)}
                    className="rounded-lg border border-white/[0.1] bg-white/[0.03] p-2 text-[#9A9FA8] transition-colors hover:border-[#FF4655]/40 hover:text-[#FF858F]"
                  >
                    <Flag className="h-3.5 w-3.5" />
                  </button>
                ) : null}
              </>
            ) : null}
          </div>
        </div>

        {/* Clean Horizontal Stats Row */}
        <div className="mt-5 flex flex-wrap gap-x-6 gap-y-2 border-t border-white/[0.06] pt-4 text-xs text-[#9A9FA8]">
          <span>
            <strong className="font-semibold tabular-nums text-[#F4F6F8]">
              {profile.followers_count}
            </strong>{" "}
            pengikut
          </span>
          <span>
            <strong className="font-semibold tabular-nums text-[#F4F6F8]">
              {profile.following_count}
            </strong>{" "}
            mengikuti
          </span>
          <span>
            <strong className="font-semibold tabular-nums text-[#F4F6F8]">
              {profile.posts_count}
            </strong>{" "}
            postingan
          </span>
          <span>
            <strong className="font-semibold tabular-nums text-[#F4F6F8]">
              {profile.tournaments_played}
            </strong>{" "}
            turnamen
          </span>
          <span>
            <strong className="font-semibold tabular-nums text-[#34D399]">{profile.wins}</strong>{" "}
            menang
          </span>
        </div>
      </section>

      {showReportUser ? (
        <ModalPortal onClose={() => setShowReportUser(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`Laporkan @${profile.username}`}
            className="fixed inset-0 z-[95] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setShowReportUser(false);
            }}
          >
            <form
              onSubmit={handleReportUser}
              className="w-full max-w-md space-y-4 rounded-2xl border border-white/[0.12] bg-[#12151C]/98 p-5 shadow-2xl"
            >
              <div className="flex items-center justify-between border-b border-white/[0.08] pb-3">
                <h2 className="text-sm font-semibold text-[#F4F6F8]">
                  Laporkan @{profile.username}
                </h2>
                <button
                  type="button"
                  aria-label="Tutup"
                  onClick={() => setShowReportUser(false)}
                  className="rounded-lg p-1 text-[#9A9FA8] hover:bg-white/[0.08] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Alasan laporan</span>
                <textarea
                  rows={3}
                  required
                  autoFocus
                  minLength={5}
                  maxLength={300}
                  value={reportReason}
                  onChange={(e) => setReportReason(e.target.value)}
                  placeholder="Jelaskan alasan pelanggaran (5-300 karakter)..."
                  className="input-field text-xs"
                />
              </label>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowReportUser(false)}
                  className="btn-secondary px-3.5 py-1.5 text-xs"
                >
                  Batal
                </button>
                <button type="submit" className="btn-crimson px-4 py-1.5 text-xs">
                  Kirim Laporan
                </button>
              </div>
            </form>
          </div>
        </ModalPortal>
      ) : null}

      {/* Underline Navigation Tabs */}
      <nav className="flex gap-6 border-b border-white/[0.08] px-1">
        {tabs.map((item) => {
          const active = tab === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => setTab(item.key)}
              className={`border-b-2 pb-3 text-xs font-medium transition-colors ${
                active
                  ? "border-[#F4F6F8] text-[#F4F6F8]"
                  : "border-transparent text-[#636A75] hover:text-[#CBD2DC]"
              }`}
            >
              {item.label}
              {typeof item.count === "number" ? (
                <span className="ml-1.5 font-mono text-[11px] text-[#636A75]">
                  {item.count}
                </span>
              ) : null}
            </button>
          );
        })}
      </nav>

      {/* TAB: RINGKASAN */}
      {tab === "overview" ? (
        <div className="space-y-5">
          <div className="grid gap-5 lg:grid-cols-2">
            {/* Trophy Case */}
            <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
              <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                  <Trophy className="h-3.5 w-3.5 text-[#FBBF24]" />
                  Trophy Case
                </h2>
                <span className="font-mono text-[11px] text-[#636A75]">
                  {profile.trophies?.length ?? 0}
                </span>
              </div>
              {!profile.trophies || profile.trophies.length === 0 ? (
                <p className="text-xs text-[#636A75]">Belum ada podium turnamen selesai.</p>
              ) : (
                <div className="space-y-2">
                  {profile.trophies.map((tr) => {
                    const rankStyle =
                      tr.rank === 1
                        ? "border-[#FBBF24]/35 bg-[#FBBF24]/[0.08] text-[#FDE68A]"
                        : tr.rank === 2
                          ? "border-[#CBD5E1]/30 bg-[#CBD5E1]/[0.06] text-[#E2E8F0]"
                          : "border-[#D97706]/35 bg-[#D97706]/[0.08] text-[#FCD34D]";
                    return (
                      <Link
                        key={`${tr.tournament_id}-${tr.rank}-${tr.team_id ?? "solo"}`}
                        href={`/tournaments/${tr.tournament_id}`}
                        className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs transition-opacity hover:opacity-90 ${rankStyle}`}
                      >
                        <div className="min-w-0">
                          <div className="truncate font-semibold">{tr.tournament_name}</div>
                          <div className="mt-0.5 truncate text-[11px] opacity-80">
                            {tr.game_name || "Esports"}
                            {tr.team_name ? ` · ${tr.team_name}` : ""}
                          </div>
                        </div>
                        <span className="shrink-0 font-mono text-sm font-bold">#{tr.rank}</span>
                      </Link>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Game Accounts */}
            <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                  Akun Game
                </h2>
                {isMe ? (
                  <button
                    type="button"
                    onClick={() => setTab("settings")}
                    className="text-[11px] text-[#9A9FA8] hover:text-white"
                  >
                    Kelola
                  </button>
                ) : null}
              </div>
              {gameAccounts.length === 0 ? (
                <div className="space-y-2.5">
                  <p className="text-xs text-[#636A75]">Belum ada akun game yang disimpan.</p>
                  {isMe ? (
                    <button
                      type="button"
                      onClick={() => setTab("settings")}
                      className="btn-secondary px-3 py-1 text-[11px]"
                    >
                      Tambah Akun Game
                    </button>
                  ) : null}
                </div>
              ) : (
                <div className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.06] bg-white/[0.02]">
                  {gameAccounts.map((acc) => (
                    <div
                      key={acc.id}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs"
                    >
                      <span className="font-medium text-[#F4F6F8]">
                        {acc.game_name || `Game #${acc.game_id}`}
                      </span>
                      <span className="font-mono text-[#CBD2DC]">
                        {acc.in_game_id}
                        {acc.server_id ? ` (${acc.server_id})` : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          {history?.hosted_tournaments?.length ? (
            <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                Turnamen yang Diselenggarakan ({history.hosted_tournaments.length})
              </h2>
              <div className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.06] bg-white/[0.02]">
                {history.hosted_tournaments.map((t) => (
                  <Link
                    key={t.tournament_id}
                    href={`/tournaments/${t.tournament_id}`}
                    className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs transition-colors hover:bg-white/[0.03]"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-[#F4F6F8]">{t.tournament_name}</div>
                      <div className="mt-0.5 text-[11px] text-[#636A75]">
                        {formatTournamentFormat(t.format)} · {t.participants} peserta
                        {t.start_at ? ` · mulai ${formatShortDate(t.start_at)}` : ""}
                      </div>
                    </div>
                    <StatusBadge status={t.status} />
                  </Link>
                ))}
              </div>
            </section>
          ) : null}

          <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Riwayat Turnamen ({history?.tournaments.length ?? 0})
            </h2>
            {!history || history.tournaments.length === 0 ? (
              <p className="text-xs text-[#636A75]">Belum ada riwayat turnamen.</p>
            ) : (
              <div className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.06] bg-white/[0.02]">
                {history.tournaments.map((t, idx) => (
                  <Link
                    key={`${t.tournament_id}-${t.team_id ?? "solo"}-${idx}`}
                    href={`/tournaments/${t.tournament_id}`}
                    className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs transition-colors hover:bg-white/[0.03]"
                  >
                    <div className="min-w-0">
                      <div className="truncate font-medium text-[#F4F6F8]">{t.tournament_name}</div>
                      <div className="mt-0.5 text-[11px] text-[#636A75]">
                        {formatTournamentFormat(t.format)} ·{" "}
                        {t.participation_type === "team" && t.team_name
                          ? `Tim ${t.team_name}`
                          : "Individu"}
                        {t.registered_at ? ` · ${formatShortDate(t.registered_at)}` : ""}
                      </div>
                    </div>
                    <StatusBadge status={t.status} />
                  </Link>
                ))}
              </div>
            )}
          </section>
        </div>
      ) : null}

      {/* TAB: PERTANDINGAN */}
      {tab === "matches" ? (
        <section className="overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025]">
          {!history || history.matches.length === 0 ? (
            <p className="p-8 text-center text-xs text-[#636A75]">Belum ada riwayat pertandingan.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="border-b border-white/[0.06] bg-white/[0.02] text-[11px] font-medium text-[#636A75]">
                  <tr>
                    <th className="px-5 py-3">Turnamen</th>
                    <th className="px-4 py-3">Ronde</th>
                    <th className="px-4 py-3">Hasil</th>
                    <th className="px-5 py-3 text-right">Skor / BR</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {history.matches.map((m, idx) => (
                    <tr
                      key={`${m.match_id}-${m.participation_type}-${idx}`}
                      className="transition-colors hover:bg-white/[0.025]"
                    >
                      <td className="px-5 py-3 font-medium text-[#F4F6F8]">
                        <Link href={`/tournaments/${m.tournament_id}`} className="hover:underline">
                          {m.tournament_name || `Turnamen #${m.tournament_id}`}
                        </Link>
                      </td>
                      <td className="px-4 py-3 font-mono text-[#9A9FA8]">
                        R{m.round_number} M{m.match_number}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                            OUTCOME_STYLE[m.outcome] || OUTCOME_STYLE.played
                          }`}
                        >
                          {OUTCOME_LABEL[m.outcome] ?? m.outcome}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right font-mono text-[#CBD2DC]">
                        {m.placement != null
                          ? `#${m.placement} · ${m.kills ?? 0}K · ${m.points ?? 0}pt`
                          : m.score_p1 != null && m.score_p2 != null
                            ? `${m.score_p1} - ${m.score_p2}`
                            : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {/* TAB: PENGATURAN (Owner Only) */}
      {tab === "settings" && isMe ? (
        <div className="space-y-5">
          <form
            onSubmit={handleUpdateProfile}
            className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                Informasi Profil
              </h2>
              {profile.avatar_url ? (
                <button
                  type="button"
                  disabled={uploadingAvatar}
                  onClick={() => void handleRemoveAvatar()}
                  className="text-[11px] text-[#FF858F] transition-colors hover:text-[#FFB3BA] disabled:opacity-50"
                >
                  Hapus foto profil
                </button>
              ) : null}
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Nama Tampilan</span>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Nama tampilan"
                  className="input-field text-xs"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Game Favorit</span>
                <select
                  value={favoriteGameId}
                  onChange={(e) => setFavoriteGameId(e.target.value)}
                  className="input-field text-xs"
                >
                  <option value="">Tidak dipilih</option>
                  {games.map((g) => (
                    <option key={g.id} value={String(g.id)}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label className="block space-y-1.5">
              <span className="text-[11px] font-medium text-[#9A9FA8]">Bio</span>
              <textarea
                rows={3}
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                placeholder="Ceritakan singkat tentang kamu..."
                className="input-field text-xs"
              />
            </label>
            <div className="flex justify-end">
              <button type="submit" className="btn-primary px-5 py-1.5 text-xs">
                Simpan Profil
              </button>
            </div>
          </form>

          <form
            onSubmit={handleSaveGameAccount}
            className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5"
          >
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
              Tambah / Perbarui Akun Game (IGN)
            </h2>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Game</span>
                <select
                  value={ignGameId}
                  onChange={(e) => setIgnGameId(e.target.value)}
                  className="input-field text-xs"
                >
                  {games.map((g) => (
                    <option key={g.id} value={String(g.id)}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">IGN / ID Game</span>
                <input
                  type="text"
                  required
                  minLength={2}
                  maxLength={60}
                  value={ignValue}
                  onChange={(e) => setIgnValue(e.target.value)}
                  placeholder="Contoh: 882899173"
                  className="input-field font-mono text-xs"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">
                  Server <span className="text-[#636A75]">(opsional)</span>
                </span>
                <input
                  type="text"
                  maxLength={30}
                  value={ignServerId}
                  onChange={(e) => setIgnServerId(e.target.value)}
                  placeholder="Contoh: 2239"
                  className="input-field font-mono text-xs"
                />
              </label>
            </div>
            <div className="flex justify-end">
              <button type="submit" className="btn-secondary px-4 py-1.5 text-xs">
                Simpan IGN
              </button>
            </div>
          </form>

          <form
            onSubmit={handleChangePassword}
            className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                Keamanan & Password
              </h2>
              <button
                type="button"
                onClick={() => setShowPasswords((v) => !v)}
                className="inline-flex items-center gap-1.5 text-[11px] text-[#9A9FA8] transition-colors hover:text-white"
              >
                {showPasswords ? (
                  <>
                    <EyeOff className="h-3.5 w-3.5" />
                    Sembunyikan
                  </>
                ) : (
                  <>
                    <Eye className="h-3.5 w-3.5" />
                    Tampilkan
                  </>
                )}
              </button>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Password Saat Ini</span>
                <input
                  type={showPasswords ? "text" : "password"}
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  className="input-field text-xs"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Password Baru</span>
                <input
                  type={showPasswords ? "text" : "password"}
                  required
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Min 8 karakter"
                  className="input-field text-xs"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[11px] font-medium text-[#9A9FA8]">Konfirmasi Password</span>
                <input
                  type={showPasswords ? "text" : "password"}
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="input-field text-xs"
                />
              </label>
            </div>
            <div className="flex justify-end">
              <button type="submit" className="btn-secondary px-4 py-1.5 text-xs">
                Perbarui Password
              </button>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  );
}
