"use client";

import { useCallback, useEffect, useRef, useState, type ClipboardEvent, type FormEvent, type KeyboardEvent } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowRight, BadgeCheck, Camera, Copy, Eye, EyeOff, Flag, ImagePlus, Lock, MailCheck, Pencil, Trash2, Trophy, X } from "lucide-react";
import { apiFetch, apiFetchCached, ApiError, getPublicApiUrl, peekApiCache } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDateOnly, formatShortDate, formatTournamentFormat, getGameTheme } from "@/lib/format";
import type { GameOut, UserGameAccountOut, UserHistoryOut, UserProfileOut, UserSessionOut } from "@/lib/types";
import { GameBadge } from "@/components/GameBadge";
import { ModalPortal } from "@/components/ModalPortal";
import { StatusBadge } from "@/components/StatusBadge";
import { Toast } from "@/components/Toast";
import { UserAvatar } from "@/components/UserAvatar";

type ProfileTab = "overview" | "matches";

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

function LaurelWreathSvg({ className = "h-12 w-12" }: { className?: string }) {
  const leafAngles = [-52, -32, -12, 8, 28, 48];
  return (
    <svg viewBox="0 0 64 64" className={className} fill="none" aria-hidden="true">
      {/* Left stem */}
      <path
        d="M24 53C13 46 9 34 11 22c1-5 3-9 6-12"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        opacity="0.7"
      />
      {/* Right stem */}
      <path
        d="M40 53c11-7 15-19 13-31-1-5-3-9-6-12"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        opacity="0.7"
      />
      {/* Left paired leaves */}
      {leafAngles.map((deg, i) => {
        const t = i / (leafAngles.length - 1);
        const y = 46 - t * 30;
        const x = 18 - Math.sin(t * Math.PI) * 6;
        return (
          <g key={`l-${i}`} transform={`translate(${x} ${y}) rotate(${deg})`}>
            <path d="M0 0C-4 -2 -7 -6 -5 -9C-2 -7 0 -3 0 0Z" fill="currentColor" />
            <path d="M0 0C3 -3 4 -7 2 -10C-1 -7 -1 -3 0 0Z" fill="currentColor" opacity="0.82" />
          </g>
        );
      })}
      {/* Right paired leaves (mirrored) */}
      {leafAngles.map((deg, i) => {
        const t = i / (leafAngles.length - 1);
        const y = 46 - t * 30;
        const x = 46 + Math.sin(t * Math.PI) * 6;
        return (
          <g key={`r-${i}`} transform={`translate(${x} ${y}) rotate(${-deg}) scale(-1 1)`}>
            <path d="M0 0C-4 -2 -7 -6 -5 -9C-2 -7 0 -3 0 0Z" fill="currentColor" />
            <path d="M0 0C3 -3 4 -7 2 -10C-1 -7 -1 -3 0 0Z" fill="currentColor" opacity="0.82" />
          </g>
        );
      })}
      {/* Bottom tie */}
      <path
        d="M27 54.5c3 1.5 7 1.5 10 0"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        opacity="0.85"
      />
    </svg>
  );
}

function MetallicTrophySvg({ tier }: { tier: 1 | 2 | 3 }) {
  const palette =
    tier === 1
      ? { hi: "#FEF9C3", mid: "#FBBF24", lo: "#B45309", edge: "#FDE047" }
      : tier === 2
        ? { hi: "#FFFFFF", mid: "#CBD5E1", lo: "#475569", edge: "#E2E8F0" }
        : { hi: "#FDE68A", mid: "#D97706", lo: "#7C2D12", edge: "#F59E0B" };
  const gid = `bh-cup-${tier}`;
  return (
    <svg viewBox="0 0 48 48" className="h-8 w-8 drop-shadow-[0_2px_8px_rgba(0,0,0,0.45)]" aria-hidden="true">
      <defs>
        <linearGradient id={gid} x1="0.15" y1="0" x2="0.85" y2="1">
          <stop offset="0%" stopColor={palette.hi} />
          <stop offset="48%" stopColor={palette.mid} />
          <stop offset="100%" stopColor={palette.lo} />
        </linearGradient>
      </defs>
      {/* Left & right sculpted handles */}
      <path
        d="M14 13H9.5c-.8 0-1.5.7-1.5 1.5C8 20 11 23.5 15.5 24.5"
        fill="none"
        stroke={palette.mid}
        strokeWidth="2.6"
        strokeLinecap="round"
      />
      <path
        d="M34 13h4.5c.8 0 1.5.7 1.5 1.5 0 5.5-3 9-7.5 10"
        fill="none"
        stroke={palette.mid}
        strokeWidth="2.6"
        strokeLinecap="round"
      />
      {/* Main cup bowl */}
      <path
        d="M13 10h22v10.5C35 27.4 30.1 32 24 32s-11-4.6-11-11.5V10z"
        fill={`url(#${gid})`}
        stroke={palette.edge}
        strokeWidth="0.9"
      />
      {/* Cup specular highlight */}
      <path
        d="M17 12.5v7.5c0 4.2 1.8 7.5 4.2 9-2.4-.9-5.8-4-5.8-9v-7.5H17z"
        fill="#FFFFFF"
        opacity="0.45"
      />
      {/* Subtle rim */}
      <rect x="12" y="8.5" width="24" height="2.6" rx="1.3" fill={palette.hi} />
      {/* Stem */}
      <path d="M21.5 31.5h5v5.5h-5z" fill={`url(#${gid})`} />
      {/* Pedestal base */}
      <rect x="16.5" y="36.5" width="15" height="3.2" rx="1.2" fill={`url(#${gid})`} />
      <rect x="14" y="39.5" width="20" height="3.5" rx="1.2" fill={palette.lo} stroke={palette.mid} strokeWidth="0.8" />
      {/* Tiny emblem highlight on bowl */}
      <path d="M24 16l1.7 3.4 3.8.5-2.7 2.6.6 3.7L24 24.4l-3.4 1.8.6-3.7-2.7-2.6 3.8-.5L24 16z" fill="#FFFFFF" opacity="0.42" />
    </svg>
  );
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
  const [bannerBroken, setBannerBroken] = useState(false);

  const [ignGameId, setIgnGameId] = useState<string>("");
  const [ignValue, setIgnValue] = useState("");
  const [ignServerId, setIgnServerId] = useState("");

  const [showReportUser, setShowReportUser] = useState(false);
  const [showEditProfile, setShowEditProfile] = useState(false);
  const [editTab, setEditTab] = useState<"profil" | "games" | "privacy" | "security">("profil");
  const [savingPrivacyKey, setSavingPrivacyKey] = useState<string | null>(null);
  const [showAllTrophies, setShowAllTrophies] = useState(false);
  const [showAllGameAccounts, setShowAllGameAccounts] = useState(false);
  const [tournamentSubTab, setTournamentSubTab] = useState<"joined" | "hosted">("joined");
  const [matchFilter, setMatchFilter] = useState<"all" | "win" | "loss" | "pending">("all");
  const [reportReason, setReportReason] = useState("");

  const [displayName, setDisplayName] = useState("");
  const [bio, setBio] = useState("");
  const [favoriteGameId, setFavoriteGameId] = useState<string>("");
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [uploadingBanner, setUploadingBanner] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPasswords, setShowPasswords] = useState(false);

  const [sessions, setSessions] = useState<UserSessionOut[]>([]);
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [revokingSessionId, setRevokingSessionId] = useState<number | null>(null);
  const [loggingOutOthers, setLoggingOutOthers] = useState(false);

  const [showVerifyModal, setShowVerifyModal] = useState(false);
  const [otpDigits, setOtpDigits] = useState<string[]>(["", "", "", "", "", ""]);
  const otpRefs = useRef<Array<HTMLInputElement | null>>([]);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [verifyModalError, setVerifyModalError] = useState<string | null>(null);
  const [verifyDevCode, setVerifyDevCode] = useState<string | null>(null);
  const [verifyCodeSent, setVerifyCodeSent] = useState(false);
  const [requestingVerify, setRequestingVerify] = useState(false);
  const [submittingVerify, setSubmittingVerify] = useState(false);

  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const isMe = user?.id === userId;

  const loadProfile = useCallback(async () => {
    setError(null);
    setAvatarBroken(false);
    setBannerBroken(false);
    const profPath = `/api/users/${userId}`;
    const histPath = `/api/users/${userId}/history`;
    const accsPath = `/api/users/${userId}/game-accounts`;
    const cachedProf = peekApiCache<UserProfileOut>(profPath);
    const cachedHist = peekApiCache<UserHistoryOut>(histPath);
    const cachedGames = peekApiCache<GameOut[]>("/api/games", 300_000);
    const cachedAccs = peekApiCache<UserGameAccountOut[]>(accsPath);
    if (cachedProf) {
      setProfile(cachedProf);
      setDisplayName(cachedProf.display_name || "");
      setBio(cachedProf.bio || "");
      setFavoriteGameId(cachedProf.favorite_game_id ? String(cachedProf.favorite_game_id) : "");
    }
    if (cachedHist) {
      setHistory(cachedHist);
      if (cachedHist.tournaments_hidden && (cachedHist.hosted_tournaments?.length ?? 0) > 0) {
        setTournamentSubTab("hosted");
      }
    }
    if (cachedGames) setGames(cachedGames);
    if (cachedAccs) setGameAccounts(cachedAccs);
    try {
      const [p, h, gList, accs] = await Promise.all([
        apiFetchCached<UserProfileOut>(profPath, {}, 15_000),
        apiFetchCached<UserHistoryOut>(histPath, {}, 15_000),
        apiFetchCached<GameOut[]>("/api/games", { token: null }, 300_000),
        apiFetchCached<UserGameAccountOut[]>(accsPath, {}, 30_000),
      ]);
      setProfile(p);
      setHistory(h);
      if (h.tournaments_hidden && (h.hosted_tournaments?.length ?? 0) > 0) {
        setTournamentSubTab("hosted");
      }
      setGames(gList);
      setGameAccounts(accs);
      if (gList.length > 0 && !ignGameId) setIgnGameId(String(gList[0].id));
      setDisplayName(p.display_name || "");
      setBio(p.bio || "");
      setFavoriteGameId(p.favorite_game_id ? String(p.favorite_game_id) : "");
    } catch (err) {
      if (!cachedProf) {
        setError(err instanceof ApiError ? err.message : "Gagal memuat profil pengguna.");
      }
    }
  }, [userId]);

  useEffect(() => {
    if (!Number.isNaN(userId)) void loadProfile();
  }, [userId, loadProfile]);

  const loadSessions = useCallback(async () => {
    if (!isMe) return;
    setLoadingSessions(true);
    try {
      const list = await apiFetch<UserSessionOut[]>("/api/auth/sessions");
      setSessions(list);
    } catch {
      setSessions([]);
    } finally {
      setLoadingSessions(false);
    }
  }, [isMe]);

  useEffect(() => {
    if (showEditProfile && editTab === "security" && isMe) {
      void loadSessions();
    }
  }, [showEditProfile, editTab, isMe, loadSessions]);

  async function handleRevokeSession(sessionId: number) {
    setError(null);
    setMessage(null);
    setRevokingSessionId(sessionId);
    try {
      await apiFetch(`/api/auth/sessions/${sessionId}`, { method: "DELETE" });
      setMessage("Sesi perangkat berhasil diputuskan.");
      await loadSessions();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memutus sesi.");
    } finally {
      setRevokingSessionId(null);
    }
  }

  async function handleLogoutOtherSessions() {
    setError(null);
    setMessage(null);
    setLoggingOutOthers(true);
    try {
      const res = await apiFetch<{ message: string; revoked_count: number }>(
        "/api/auth/logout-all",
        { method: "POST" }
      );
      setMessage(
        res.revoked_count > 0
          ? `${res.revoked_count} sesi perangkat lain berhasil diputuskan.`
          : "Tidak ada sesi perangkat lain."
      );
      await loadSessions();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal memutus sesi lain.");
    } finally {
      setLoggingOutOthers(false);
    }
  }

  function formatSessionDevice(ua?: string | null): string {
    if (!ua) return "Browser / Klien API";
    const s = ua.toLowerCase();
    let browser = "Browser";
    if (s.includes("edg/")) browser = "Edge";
    else if (s.includes("opr/") || s.includes("opera")) browser = "Opera";
    else if (s.includes("chrome/") && !s.includes("chromium")) browser = "Chrome";
    else if (s.includes("firefox/")) browser = "Firefox";
    else if (s.includes("safari/") && !s.includes("chrome/")) browser = "Safari";
    else if (s.includes("curl") || s.includes("python") || s.includes("httpx") || s.includes("testclient")) {
      return "Klien API";
    }

    let os = "";
    if (s.includes("windows")) os = "Windows";
    else if (s.includes("iphone") || s.includes("ipad")) os = "iOS";
    else if (s.includes("android")) os = "Android";
    else if (s.includes("mac os") || s.includes("macintosh")) os = "macOS";
    else if (s.includes("linux")) os = "Linux";

    return os ? `${browser} · ${os}` : browser;
  }

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = window.setInterval(() => {
      setResendCooldown((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [resendCooldown]);

  function openVerifyModal() {
    setVerifyModalError(null);
    setShowVerifyModal(true);
    if (!verifyCodeSent && resendCooldown === 0) {
      void handleRequestEmailVerification();
    } else {
      window.setTimeout(() => {
        const firstEmpty = otpDigits.findIndex((d) => !d);
        otpRefs.current[firstEmpty >= 0 ? firstEmpty : 0]?.focus();
      }, 60);
    }
  }

  function handleOtpChange(index: number, raw: string) {
    const cleaned = raw.replace(/\D/g, "");
    setVerifyModalError(null);
    if (!cleaned) {
      setOtpDigits((prev) => {
        const next = [...prev];
        next[index] = "";
        return next;
      });
      return;
    }
    const chars = cleaned.slice(0, 6 - index).split("");
    setOtpDigits((prev) => {
      const next = [...prev];
      chars.forEach((ch, offset) => {
        next[index + offset] = ch;
      });
      return next;
    });
    const nextIdx = Math.min(5, index + chars.length);
    window.requestAnimationFrame(() => otpRefs.current[nextIdx]?.focus());
  }

  function handleOtpKeyDown(index: number, e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace" && !otpDigits[index] && index > 0) {
      e.preventDefault();
      otpRefs.current[index - 1]?.focus();
    } else if (e.key === "ArrowLeft" && index > 0) {
      e.preventDefault();
      otpRefs.current[index - 1]?.focus();
    } else if (e.key === "ArrowRight" && index < 5) {
      e.preventDefault();
      otpRefs.current[index + 1]?.focus();
    }
  }

  function handleOtpPaste(e: ClipboardEvent<HTMLInputElement>) {
    const pasted = e.clipboardData.getData("text").replace(/\D/g, "").slice(0, 6);
    if (!pasted) return;
    e.preventDefault();
    setVerifyModalError(null);
    const next = ["", "", "", "", "", ""];
    pasted.split("").forEach((ch, idx) => {
      next[idx] = ch;
    });
    setOtpDigits(next);
    const focusIdx = Math.min(5, pasted.length - 1);
    window.requestAnimationFrame(() => otpRefs.current[focusIdx]?.focus());
  }

  async function handleRequestEmailVerification() {
    setError(null);
    setVerifyModalError(null);
    setMessage(null);
    setRequestingVerify(true);
    try {
      const res = await apiFetch<{ message: string; already_verified: boolean; dev_code?: string | null }>(
        "/api/auth/email/request-verification",
        { method: "POST" }
      );
      if (res.already_verified) {
        setShowVerifyModal(false);
        setMessage("Email sudah terverifikasi.");
        await Promise.all([loadProfile(), refreshUser()]);
      } else {
        setVerifyCodeSent(true);
        setVerifyDevCode(res.dev_code ?? null);
        setResendCooldown(60);
        setOtpDigits(["", "", "", "", "", ""]);
        setMessage(res.message);
        window.setTimeout(() => otpRefs.current[0]?.focus(), 60);
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Gagal meminta kode verifikasi.";
      setVerifyModalError(msg);
      setError(msg);
    } finally {
      setRequestingVerify(false);
    }
  }

  async function handleVerifyEmail(e: FormEvent) {
    e.preventDefault();
    const code = otpDigits.join("");
    if (code.length !== 6) {
      setVerifyModalError("Masukkan lengkap 6 digit kode OTP.");
      return;
    }
    setError(null);
    setVerifyModalError(null);
    setMessage(null);
    setSubmittingVerify(true);
    try {
      await apiFetch("/api/auth/email/verify", {
        method: "POST",
        body: JSON.stringify({ code }),
      });
      setOtpDigits(["", "", "", "", "", ""]);
      setVerifyCodeSent(false);
      setVerifyDevCode(null);
      setResendCooldown(0);
      setShowVerifyModal(false);
      setMessage("Email berhasil diverifikasi!");
      await Promise.all([loadProfile(), refreshUser()]);
    } catch (err) {
      setVerifyModalError(err instanceof ApiError ? err.message : "Kode verifikasi tidak valid.");
    } finally {
      setSubmittingVerify(false);
    }
  }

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

  async function handleBannerUpload(file: File | null) {
    if (!file || uploadingBanner) return;
    if (!file.type.startsWith("image/")) {
      setError("File banner harus berupa gambar (PNG, JPG, WEBP, atau GIF).");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError("Ukuran banner maksimal 5 MB.");
      return;
    }
    setUploadingBanner(true);
    setError(null);
    setMessage(null);
    try {
      await apiFetch<{ banner_url: string }>("/api/users/me/banner", {
        method: "POST",
        headers: { "Content-Type": file.type },
        body: file,
      });
      setMessage("Banner profil berhasil diperbarui.");
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal mengunggah banner profil.");
    } finally {
      setUploadingBanner(false);
    }
  }

  async function handleRemoveBanner() {
    if (uploadingBanner) return;
    setUploadingBanner(true);
    setError(null);
    setMessage(null);
    try {
      await apiFetch("/api/users/me/banner", { method: "DELETE" });
      setMessage("Banner profil dikembalikan ke banner game favorit.");
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menghapus banner profil.");
    } finally {
      setUploadingBanner(false);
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
      await loadSessions();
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

  async function handleDeleteGameAccount(gameId: number, gameName: string) {
    setError(null);
    setMessage(null);
    try {
      await apiFetch(`/api/users/me/game-accounts/${gameId}`, { method: "DELETE" });
      setMessage(`Akun game ${gameName} dihapus.`);
      await loadProfile();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menghapus akun game.");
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

  async function handleTogglePrivacy(
    key:
      | "hide_match_history"
      | "hide_game_accounts"
      | "hide_tournament_history"
      | "hide_trophies"
  ) {
    if (!profile || savingPrivacyKey) return;
    const nextValue = !Boolean(profile[key]);
    const prevValue = Boolean(profile[key]);
    setSavingPrivacyKey(key);
    setError(null);
    setMessage(null);
    setProfile((prev) => (prev ? { ...prev, [key]: nextValue } : prev));
    try {
      const updated = await apiFetch<UserProfileOut>("/api/users/me/profile", {
        method: "PATCH",
        body: JSON.stringify({ [key]: nextValue }),
      });
      setProfile(updated);
    } catch (err) {
      setProfile((prev) => (prev ? { ...prev, [key]: prevValue } : prev));
      setError(err instanceof ApiError ? err.message : "Gagal menyimpan pengaturan privasi.");
    } finally {
      setSavingPrivacyKey(null);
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
      <div className="mx-auto w-full min-w-0 max-w-4xl space-y-5">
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

  const canViewPrivate = isMe || user?.role === "admin";
  const isMatchesHidden = Boolean(
    history?.matches_hidden || (profile.hide_match_history && !canViewPrivate)
  );
  const isGameAccountsHidden = Boolean(profile.hide_game_accounts && !canViewPrivate);
  const isTournamentsHidden = Boolean(
    history?.tournaments_hidden || (profile.hide_tournament_history && !canViewPrivate)
  );
  const isTrophiesHidden = Boolean(profile.hide_trophies && !canViewPrivate);

  const tabs: Array<{ key: ProfileTab; label: string; count?: number }> = [
    { key: "overview", label: "Ringkasan" },
    {
      key: "matches",
      label: "Pertandingan",
      ...(isMatchesHidden ? {} : { count: history?.matches.length ?? 0 }),
    },
  ];

  const favGameTheme = getGameTheme(profile.favorite_game_name);
  const gameMap = new Map(games.map((g) => [g.id, g.name]));
  const customBannerSrc = !bannerBroken ? resolveAvatarUrl(profile.banner_url) : null;
  const heroBannerSrc = customBannerSrc || favGameTheme.bannerSrc;

  return (
    <div className="mx-auto w-full min-w-0 max-w-4xl space-y-5">
      <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <Toast type="success" message={message} onClose={setMessage} />
        <Toast type="error" message={error} onClose={setError} />
      </div>

      {/* Hero Profile Header with Favorite Game Banner */}
      <section className="surface-panel relative overflow-hidden rounded-2xl">
        {/* Blended custom banner or official favorite game banner backdrop */}
        {heroBannerSrc ? (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 w-full overflow-hidden sm:w-[70%]"
            style={{
              maskImage:
                "linear-gradient(to right, transparent 0%, rgba(0,0,0,0.45) 30%, rgba(0,0,0,0.92) 72%, rgba(0,0,0,0.95) 100%)",
              WebkitMaskImage:
                "linear-gradient(to right, transparent 0%, rgba(0,0,0,0.45) 30%, rgba(0,0,0,0.92) 72%, rgba(0,0,0,0.95) 100%)",
            }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={heroBannerSrc}
              alt=""
              loading="lazy"
              onError={() => {
                if (customBannerSrc) setBannerBroken(true);
              }}
              className="profile-banner-art h-full w-full object-cover object-[center_22%]"
            />
          </div>
        ) : null}

        {/* Subtle ambient accent glow behind avatar */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background: `radial-gradient(380px circle at 10% 35%, ${favGameTheme.accentHex}22, transparent 70%)`,
          }}
        />

        <div className="relative z-10 p-4 sm:p-6">
          {/* Top-right action button (Edit Profil icon on mobile, pill on desktop) */}
          <div className="absolute right-3.5 top-3.5 z-20 flex items-center gap-1.5 sm:right-6 sm:top-6 sm:gap-2">
            {isMe ? (
              <button
                type="button"
                title="Edit Profil"
                aria-label="Edit Profil"
                onClick={() => {
                  setEditTab("profil");
                  setShowEditProfile(true);
                }}
                className="btn-secondary inline-flex h-8 w-8 items-center justify-center rounded-full p-0 backdrop-blur-md sm:w-auto sm:rounded-xl sm:px-3.5 sm:text-xs sm:font-medium"
              >
                <Pencil className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Edit Profil</span>
              </button>
            ) : user ? (
              <>
                <button
                  type="button"
                  onClick={() => void handleToggleFollow()}
                  className={
                    profile.is_following
                      ? "btn-secondary h-8 rounded-full px-3 text-[11px] backdrop-blur-md sm:rounded-xl sm:px-3.5 sm:text-xs"
                      : "btn-primary h-8 rounded-full px-3.5 text-[11px] sm:rounded-xl sm:px-4 sm:text-xs"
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
                    className="rounded-full border border-white/[0.12] bg-white/[0.05] p-2 text-[#9A9FA8] backdrop-blur-md transition-colors hover:border-[#FF4655]/40 hover:text-[#FF858F] sm:rounded-lg"
                  >
                    <Flag className="h-3.5 w-3.5" />
                  </button>
                ) : null}
              </>
            ) : null}
          </div>

          <div className="flex items-center gap-3.5 pr-10 sm:gap-4 sm:pr-32">
            <div className="relative shrink-0">
              {resolveAvatarUrl(profile.avatar_url) && !avatarBroken ? (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  src={resolveAvatarUrl(profile.avatar_url)!}
                  alt={profile.display_name || profile.username}
                  loading="lazy"
                  onError={() => setAvatarBroken(true)}
                  className="h-16 w-16 rounded-full bg-[#11141A] object-cover ring-2 ring-white/[0.2] sm:h-24 sm:w-24"
                />
              ) : (
                <div className="flex h-16 w-16 items-center justify-center rounded-full bg-white/[0.1] text-lg font-semibold uppercase text-[#F4F6F8] ring-2 ring-white/[0.2] sm:h-24 sm:w-24 sm:text-2xl">
                  {profile.username.slice(0, 2)}
                </div>
              )}
              {isMe ? (
                <label
                  title="Ganti foto profil"
                  aria-label="Ganti foto profil"
                  className={`absolute bottom-0 right-0 inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-full border border-white/[0.22] bg-[#161922] text-[#F4F6F8] shadow-md transition-colors hover:bg-[#232836] sm:h-7 sm:w-7 ${
                    uploadingAvatar ? "pointer-events-none opacity-60" : ""
                  }`}
                >
                  <Pencil className="h-3 w-3 sm:h-3.5 sm:w-3.5" />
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

            <div className="min-w-0 space-y-1 sm:space-y-1.5">
              {/* 1. Username / Display Name */}
              <div className="flex items-center gap-1.5 sm:gap-2">
                <h1 className="truncate text-lg font-bold tracking-tight text-[#F4F6F8] sm:text-2xl">
                  {profile.display_name || profile.username}
                </h1>
                {profile.email_verified ? (
                  <span title="Email terverifikasi" aria-label="Email terverifikasi" className="inline-flex shrink-0 items-center text-[#34D399]">
                    <BadgeCheck className="h-4 w-4 sm:h-5 sm:w-5" />
                  </span>
                ) : null}
              </div>

              {/* 2. Logo game favorit + nama game favorit */}
              {profile.favorite_game_name ? (
                <div className="flex min-w-0 items-center gap-1.5 text-[11px] font-medium text-[#E2E8F0] sm:gap-2 sm:text-xs">
                  {favGameTheme.logoSrc ? (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img
                      src={favGameTheme.logoSrc}
                      alt=""
                      loading="lazy"
                      className={`h-3.5 w-3.5 shrink-0 sm:h-4 sm:w-4 ${
                        favGameTheme.fullBleedLogo
                          ? "rounded-[4px] object-cover"
                          : "object-contain"
                      } ${favGameTheme.invertLogo ? "game-logo-invert" : ""}`}
                    />
                  ) : null}
                  <span className="truncate">{profile.favorite_game_name}</span>
                </div>
              ) : null}

              {/* 3. @tag + Discord-style role pills (single row) */}
              <div className="flex flex-nowrap items-center gap-1 overflow-hidden whitespace-nowrap text-[11px] text-[#9A9FA8] sm:gap-1.5 sm:text-xs">
                <span className="mr-0.5 truncate font-mono sm:mr-1">@{profile.username}</span>
                {profile.role === "admin" ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-white/[0.1] bg-white/[0.06] px-2 py-0.5 text-[10px] font-medium text-[#E2E8F0] sm:gap-1.5 sm:px-2.5 sm:text-[11px]">
                    <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[#FF4655] sm:h-2 sm:w-2" />
                    Admin
                  </span>
                ) : (
                  <>
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-white/[0.1] bg-white/[0.06] px-2 py-0.5 text-[10px] font-medium text-[#E2E8F0] sm:gap-1.5 sm:px-2.5 sm:text-[11px]">
                      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[#34D399] sm:h-2 sm:w-2" />
                      Player
                    </span>
                    {profile.is_organizer ? (
                      <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-white/[0.1] bg-white/[0.06] px-2 py-0.5 text-[10px] font-medium text-[#E2E8F0] sm:gap-1.5 sm:px-2.5 sm:text-[11px]">
                        <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[#818CF8] sm:h-2 sm:w-2" />
                        Organizer
                      </span>
                    ) : null}
                  </>
                )}
              </div>
            </div>
          </div>

          {/* 4. Bio compact below row on mobile, indented nicely on desktop */}
          {profile.bio ? (
            <p className="mt-2.5 max-w-xl text-xs leading-relaxed text-[#CBD2DC] sm:ml-[112px] sm:mt-1.5 sm:text-sm">
              {profile.bio}
            </p>
          ) : null}
        </div>

        {/* Clean Social-Style Inline Stats Bar (2 crisp rows on mobile, 1 row on sm+) */}
        <div className="profile-stats-bar relative z-10 flex flex-col gap-1.5 border-t border-white/[0.08] px-4 py-2.5 text-[11px] sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:px-6 sm:py-3 sm:text-xs">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[#9A9FA8] sm:gap-x-5">
            <span className="whitespace-nowrap">
              <strong className="mr-1 font-semibold tabular-nums text-[#F4F6F8]">
                {profile.followers_count}
              </strong>
              Pengikut
            </span>
            <span className="whitespace-nowrap">
              <strong className="mr-1 font-semibold tabular-nums text-[#F4F6F8]">
                {profile.following_count}
              </strong>
              Mengikuti
            </span>
            <span className="whitespace-nowrap">
              <strong className="mr-1 font-semibold tabular-nums text-[#F4F6F8]">
                {profile.posts_count}
              </strong>
              Postingan
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[#9A9FA8] sm:gap-x-5 sm:border-l sm:border-white/[0.1] sm:pl-5">
            <span>
              <strong className="mr-1 font-semibold tabular-nums text-[#F4F6F8]">
                {isTournamentsHidden ? "—" : profile.tournaments_played}
              </strong>
              Turnamen
            </span>
            <span>
              <strong className="mr-1 font-semibold tabular-nums text-[#FBBF24]">
                {isTrophiesHidden ? "—" : (profile.trophies?.filter((t) => t.rank === 1).length ?? 0)}
              </strong>
              Juara
            </span>
          </div>
        </div>
      </section>

      {isMe && !profile.email_verified ? (
        <section className="flex flex-col gap-2.5 rounded-xl border border-white/[0.1] bg-white/[0.03] px-4 py-2.5 backdrop-blur-md sm:flex-row sm:items-center sm:justify-between">
          <div className="flex min-w-0 items-center gap-2.5 text-xs">
            <MailCheck className="h-4 w-4 shrink-0 text-[#A5B4FC]" aria-hidden="true" />
            <p className="min-w-0 truncate text-[#9A9FA8]">
              <span className="font-semibold text-[#F4F6F8]">Verifikasi email</span>
              {user?.email ? (
                <>
                  <span className="mx-1.5 text-[#636A75]">·</span>
                  <span className="font-mono text-[11px] text-[#CBD2DC]">{user.email}</span>
                </>
              ) : null}
            </p>
          </div>
          <button
            type="button"
            disabled={requestingVerify && !showVerifyModal}
            onClick={openVerifyModal}
            className="btn-primary h-8 shrink-0 rounded-full px-4 text-xs font-semibold disabled:opacity-50"
          >
            {verifyCodeSent ? "Masukkan Kode" : "Verifikasi"}
          </button>
        </section>
      ) : null}

      {showVerifyModal && isMe && !profile.email_verified ? (
        <ModalPortal onClose={() => setShowVerifyModal(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Verifikasi Email"
            className="fixed inset-0 z-[95] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setShowVerifyModal(false);
            }}
          >
            <div className="card-elevated relative w-full max-w-md space-y-5 overflow-hidden rounded-2xl p-6">
              <button
                type="button"
                aria-label="Tutup verifikasi email"
                onClick={() => setShowVerifyModal(false)}
                className="absolute right-4 top-4 rounded-full p-1.5 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>

              <div className="flex flex-col items-center space-y-2.5 text-center">
                <span className="flex h-11 w-11 items-center justify-center rounded-xl border border-white/[0.12] bg-white/[0.05] text-[#F4F6F8]">
                  <MailCheck className="h-5 w-5" />
                </span>
                <div className="space-y-1">
                  <h2 className="text-lg font-semibold tracking-tight text-[#F4F6F8]">
                    Masukkan Kode Verifikasi
                  </h2>
                  <p className="text-xs leading-relaxed text-[#9A9FA8]">
                    {requestingVerify
                      ? "Sedang mengirim kode 6 digit ke "
                      : "Kami telah mengirim kode 6 digit ke "}
                    <span className="font-mono font-medium text-[#F4F6F8]">
                      {user?.email || "email kamu"}
                    </span>
                  </p>
                </div>
              </div>

              {verifyDevCode ? (
                <div className="rounded-xl border border-[#FBBF24]/25 bg-[#FBBF24]/[0.06] px-3.5 py-2 text-center font-mono text-[11px] text-[#FDE68A]">
                  Mode lokal (tanpa SMTP) · Kode: <strong>{verifyDevCode}</strong>
                </div>
              ) : null}

              <form onSubmit={handleVerifyEmail} className="space-y-5">
                <div className="flex items-center justify-center gap-2 sm:gap-2.5">
                  {otpDigits.map((digit, idx) => (
                    <input
                      key={idx}
                      ref={(el) => {
                        otpRefs.current[idx] = el;
                      }}
                      type="text"
                      inputMode="numeric"
                      autoComplete={idx === 0 ? "one-time-code" : "off"}
                      maxLength={6}
                      value={digit}
                      onChange={(e) => handleOtpChange(idx, e.target.value)}
                      onKeyDown={(e) => handleOtpKeyDown(idx, e)}
                      onPaste={handleOtpPaste}
                      aria-label={`Digit ${idx + 1} kode OTP`}
                      className={`h-12 w-11 rounded-xl border bg-white/[0.04] text-center font-mono text-lg font-bold tabular-nums text-[#F4F6F8] transition-all focus:border-[#A5B4FC] focus:bg-white/[0.07] focus:outline-none focus:ring-2 focus:ring-[#A5B4FC]/25 sm:w-12 ${
                        verifyModalError
                          ? "border-[#FF4655]/60"
                          : digit
                            ? "border-white/[0.24]"
                            : "border-white/[0.12]"
                      }`}
                    />
                  ))}
                </div>

                {verifyModalError ? (
                  <p role="alert" className="text-center text-xs text-[#FF858F]">
                    {verifyModalError}
                  </p>
                ) : null}

                <button
                  type="submit"
                  disabled={submittingVerify || otpDigits.join("").length !== 6}
                  className="btn-primary h-10 w-full rounded-xl text-xs font-semibold disabled:opacity-50"
                >
                  {submittingVerify ? "Memverifikasi..." : "Verifikasi Email"}
                </button>
              </form>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.08] pt-4 text-[11px] text-[#636A75]">
                <span>Cek folder Inbox atau Spam jika belum masuk.</span>
                {resendCooldown > 0 ? (
                  <span className="font-mono tabular-nums text-[#9A9FA8]">
                    Kirim ulang dalam {resendCooldown}d
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={requestingVerify}
                    onClick={() => void handleRequestEmailVerification()}
                    className="font-semibold text-[#A5B4FC] transition-colors hover:underline disabled:opacity-50"
                  >
                    {requestingVerify ? "Mengirim..." : "Kirim ulang kode"}
                  </button>
                )}
              </div>
            </div>
          </div>
        </ModalPortal>
      ) : null}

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
        <div className="min-w-0 space-y-5">
          <div className="grid min-w-0 gap-5 lg:grid-cols-2">
          {/* Trophy Case */}
          <section className="min-w-0 space-y-3 overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 sm:p-5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                  <Trophy className="h-3.5 w-3.5 text-[#FBBF24]" />
                  Trophy Case
                  {!isTrophiesHidden ? (
                    <span className="font-mono text-[11px] font-normal text-[#636A75]">
                      ({profile.trophies?.length ?? 0})
                    </span>
                  ) : null}
                </h2>
                {isMe && profile.hide_trophies ? (
                  <button
                    type="button"
                    onClick={() => {
                      setEditTab("privacy");
                      setShowEditProfile(true);
                    }}
                    title="Disembunyikan dari pengguna lain. Klik untuk mengubah privasi."
                    className="inline-flex items-center gap-1 text-[10px] font-medium text-[#636A75] transition-colors hover:text-[#CBD2DC]"
                  >
                    <Lock className="h-3 w-3" />
                    Privat
                  </button>
                ) : null}
              </div>
              {!isTrophiesHidden && profile.trophies && profile.trophies.length > 3 ? (
                <button
                  type="button"
                  onClick={() => setShowAllTrophies((v) => !v)}
                  className="text-[11px] font-medium text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
                >
                  {showAllTrophies ? "Tampilkan lebih sedikit" : `Lihat semua (${profile.trophies.length})`}
                </button>
              ) : null}
            </div>
            {isTrophiesHidden ? (
              <div className="flex items-center gap-2.5 py-2 text-xs text-[#636A75]">
                <Lock className="h-3.5 w-3.5 shrink-0 opacity-75" />
                <span>Etalase piala disembunyikan oleh pengguna.</span>
              </div>
            ) : !profile.trophies || profile.trophies.length === 0 ? (
              <p className="text-xs text-[#636A75]">Belum ada podium turnamen selesai.</p>
            ) : (
              <div className="space-y-2.5">
                {(showAllTrophies ? profile.trophies : profile.trophies.slice(0, 3)).map((tr) => {
                  const tier = tr.rank === 1 ? 1 : tr.rank === 2 ? 2 : 3;
                  return (
                    <Link
                      key={`${tr.tournament_id}-${tr.rank}-${tr.team_id ?? "solo"}`}
                      href={`/tournaments/${tr.tournament_id}`}
                      className={`trophy-card-${tier} group relative flex min-w-0 items-center justify-between gap-2 overflow-hidden rounded-xl border px-3 py-2.5 text-xs transition-all duration-200 hover:-translate-y-0.5 sm:gap-3 sm:px-4 sm:py-3.5`}
                    >
                      {/* Bottom metallic light wave & subtle diagonal gleam */}
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute -bottom-5 -left-4 right-0 h-10 bg-gradient-to-r from-transparent via-white/[0.14] to-transparent opacity-60 blur-md"
                      />
                      <span
                        aria-hidden="true"
                        className="pointer-events-none absolute -right-6 -top-10 h-28 w-28 rotate-12 bg-gradient-to-b from-white/[0.16] to-transparent opacity-55 blur-lg transition-opacity group-hover:opacity-90"
                      />
                      <div className="relative z-10 flex min-w-0 flex-1 items-center gap-2.5 sm:gap-3.5">
                        {/* Sculpted metallic cup framed by real leafed laurel wreath */}
                        <div className={`trophy-laurel-${tier} relative flex h-11 w-11 shrink-0 items-center justify-center sm:h-14 sm:w-14`}>
                          <LaurelWreathSvg className="h-11 w-11 drop-shadow-[0_0_10px_currentColor] sm:h-14 sm:w-14" />
                          <span className="absolute -translate-y-0.5 scale-75 sm:scale-100">
                            <MetallicTrophySvg tier={tier} />
                          </span>
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] font-bold tracking-tight sm:text-[15px]">
                            {tr.tournament_name}
                          </div>
                          <div className="mt-0.5 truncate text-[11px] opacity-80">
                            {tr.game_name || "Esports"}
                            {tr.team_name ? ` · ${tr.team_name}` : ""}
                          </div>
                        </div>
                      </div>

                      {/* Rank framed by real leafed laurel wreath */}
                      <div className={`trophy-laurel-${tier} relative z-10 flex h-10 w-10 shrink-0 items-center justify-center sm:h-12 sm:w-12`}>
                        <LaurelWreathSvg className="h-10 w-10 opacity-95 sm:h-12 sm:w-12" />
                        <span className="absolute -translate-y-0.5 font-mono text-xs font-black tracking-tight drop-shadow-[0_0_8px_currentColor] sm:text-sm">
                          #{tr.rank}
                        </span>
                      </div>
                    </Link>
                  );
                })}
              </div>
            )}
          </section>

          {/* Game Accounts (compact list with bare mini game logo & quick copy) */}
          <section className="min-w-0 space-y-3 overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 sm:p-5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                  Akun Game
                  {!isGameAccountsHidden ? (
                    <span className="ml-1.5 font-mono text-[11px] font-normal text-[#636A75]">
                      ({gameAccounts.length})
                    </span>
                  ) : null}
                </h2>
                {isMe && profile.hide_game_accounts ? (
                  <button
                    type="button"
                    onClick={() => {
                      setEditTab("privacy");
                      setShowEditProfile(true);
                    }}
                    title="Disembunyikan dari pengguna lain. Klik untuk mengubah privasi."
                    className="inline-flex items-center gap-1 text-[10px] font-medium text-[#636A75] transition-colors hover:text-[#CBD2DC]"
                  >
                    <Lock className="h-3 w-3" />
                    Privat
                  </button>
                ) : null}
              </div>
              <div className="flex items-center gap-3">
                {!isGameAccountsHidden && gameAccounts.length > 3 ? (
                  <button
                    type="button"
                    onClick={() => setShowAllGameAccounts((v) => !v)}
                    className="text-[11px] font-medium text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
                  >
                    {showAllGameAccounts
                      ? "Tampilkan lebih sedikit"
                      : `Lihat semua (${gameAccounts.length})`}
                  </button>
                ) : null}
                {isMe ? (
                  <button
                    type="button"
                    onClick={() => {
                      setEditTab("games");
                      setShowEditProfile(true);
                    }}
                    className="text-[11px] font-medium text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
                  >
                    Kelola
                  </button>
                ) : null}
              </div>
            </div>
            {isGameAccountsHidden ? (
              <div className="flex items-center gap-2.5 py-2 text-xs text-[#636A75]">
                <Lock className="h-3.5 w-3.5 shrink-0 opacity-75" />
                <span>Akun game disembunyikan oleh pengguna.</span>
              </div>
            ) : gameAccounts.length === 0 ? (
              <div className="space-y-2.5">
                <p className="text-xs text-[#636A75]">Belum ada akun game yang disimpan.</p>
                {isMe ? (
                  <button
                    type="button"
                    onClick={() => {
                      setEditTab("games");
                      setShowEditProfile(true);
                    }}
                    className="btn-secondary px-3 py-1 text-[11px]"
                  >
                    Tambah Akun Game
                  </button>
                ) : null}
              </div>
            ) : (
              <div className="space-y-2">
                {(showAllGameAccounts ? gameAccounts : gameAccounts.slice(0, 3)).map((acc) => {
                  const gName = acc.game_name || gameMap.get(acc.game_id) || `Game #${acc.game_id}`;
                  const gTheme = getGameTheme(gName);
                  const ignText = acc.server_id ? `${acc.in_game_id} (${acc.server_id})` : acc.in_game_id;
                  return (
                    <div
                      key={acc.id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2 transition-colors hover:border-white/[0.15]"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        {gTheme.logoSrc ? (
                          /* eslint-disable-next-line @next/next/no-img-element */
                          <img
                            src={gTheme.logoSrc}
                            alt=""
                            loading="lazy"
                            className={`h-5 w-5 shrink-0 ${
                              gTheme.fullBleedLogo
                                ? "rounded-[5px] object-cover"
                                : "object-contain"
                            } ${gTheme.invertLogo ? "game-logo-invert" : ""}`}
                          />
                        ) : (
                          <span className={`font-mono text-[10px] font-semibold ${gTheme.textClass}`}>
                            {gTheme.monogram.slice(0, 2)}
                          </span>
                        )}
                        <div className="min-w-0">
                          <div className="truncate text-xs font-medium text-[#F4F6F8]">
                            {gName}
                          </div>
                          <div className="truncate font-mono text-[11px] text-[#9A9FA8]">
                            {ignText}
                          </div>
                        </div>
                      </div>
                      <button
                        type="button"
                        title={`Salin IGN ${gName}`}
                        aria-label={`Salin IGN ${gName}`}
                        onClick={() => {
                          if (typeof navigator !== "undefined" && navigator.clipboard) {
                            void navigator.clipboard.writeText(ignText).then(() => {
                              setMessage(`IGN ${gName} disalin.`);
                            });
                          }
                        }}
                        className="shrink-0 rounded-md p-1.5 text-[#636A75] transition-colors hover:bg-white/[0.08] hover:text-[#F4F6F8]"
                      >
                        <Copy className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
          </div>

          {(() => {
            const hostedList = history?.hosted_tournaments ?? [];
            const joinedList = history?.tournaments ?? [];
            const hasHosted = hostedList.length > 0;
            const activeSub = hasHosted ? tournamentSubTab : "joined";
            return (
              <section className="min-w-0 space-y-3 overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 sm:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div className="flex items-center gap-2">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                      Riwayat Turnamen
                    </h2>
                    {isMe && profile.hide_tournament_history ? (
                      <button
                        type="button"
                        onClick={() => {
                          setEditTab("privacy");
                          setShowEditProfile(true);
                        }}
                        title="Riwayat turnamen yang diikuti disembunyikan dari pengguna lain."
                        className="inline-flex items-center gap-1 text-[10px] font-medium text-[#636A75] transition-colors hover:text-[#CBD2DC]"
                      >
                        <Lock className="h-3 w-3" />
                        Privat
                      </button>
                    ) : null}
                  </div>
                  {hasHosted ? (
                    <div className="flex items-center gap-1.5">
                      {(
                        [
                          {
                            key: "joined",
                            label: isTournamentsHidden ? "Diikuti" : `Diikuti (${joinedList.length})`,
                          },
                          { key: "hosted", label: `Diselenggarakan (${hostedList.length})` },
                        ] as const
                      ).map((item) => {
                        const active = activeSub === item.key;
                        return (
                          <button
                            key={item.key}
                            type="button"
                            aria-pressed={active}
                            onClick={() => setTournamentSubTab(item.key)}
                            className={`rounded-full border px-3 py-1 text-[11px] font-medium transition-colors ${
                              active
                                ? "border-white/[0.2] bg-white/[0.1] text-[#F4F6F8]"
                                : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:border-white/[0.14] hover:text-[#F4F6F8]"
                            }`}
                          >
                            {item.label}
                          </button>
                        );
                      })}
                    </div>
                  ) : !isTournamentsHidden ? (
                    <span className="font-mono text-[11px] text-[#636A75]">
                      ({joinedList.length})
                    </span>
                  ) : null}
                </div>

                {activeSub === "hosted" ? (
                  <div className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.06] bg-white/[0.02]">
                    {hostedList.map((t) => (
                      <Link
                        key={t.tournament_id}
                        href={`/tournaments/${t.tournament_id}`}
                        className="group flex flex-col gap-2 px-4 py-3 text-xs transition-colors hover:bg-white/[0.03] sm:flex-row sm:items-center sm:justify-between sm:gap-3"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <GameBadge
                            name={t.game_id != null ? gameMap.get(t.game_id) : undefined}
                            size="sm"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="truncate font-medium text-[#F4F6F8] group-hover:text-white">
                              {t.tournament_name}
                            </div>
                            <div className="mt-0.5 truncate text-[11px] text-[#636A75]">
                              {formatTournamentFormat(t.format)} · {t.participants} peserta
                              {t.start_at ? ` · mulai ${formatDateOnly(t.start_at)}` : ""}
                            </div>
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center justify-between gap-3 pl-10 sm:justify-end sm:pl-0">
                          <StatusBadge status={t.status} />
                          <ArrowRight className="h-4 w-4 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-[#F4F6F8]" />
                        </div>
                      </Link>
                    ))}
                  </div>
                ) : isTournamentsHidden ? (
                  <div className="flex items-center gap-2.5 py-2 text-xs text-[#636A75]">
                    <Lock className="h-3.5 w-3.5 shrink-0 opacity-75" />
                    <span>Riwayat turnamen yang diikuti disembunyikan oleh pengguna.</span>
                  </div>
                ) : joinedList.length === 0 ? (
                  <p className="text-xs text-[#636A75]">Belum ada riwayat turnamen yang diikuti.</p>
                ) : (
                  <div className="divide-y divide-white/[0.06] rounded-xl border border-white/[0.06] bg-white/[0.02]">
                    {joinedList.map((t, idx) => (
                      <Link
                        key={`${t.tournament_id}-${t.team_id ?? "solo"}-${idx}`}
                        href={`/tournaments/${t.tournament_id}`}
                        className="group flex flex-col gap-2 px-4 py-3 text-xs transition-colors hover:bg-white/[0.03] sm:flex-row sm:items-center sm:justify-between sm:gap-3"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <GameBadge name={gameMap.get(t.game_id)} size="sm" />
                          <div className="min-w-0 flex-1">
                            <div className="truncate font-medium text-[#F4F6F8] group-hover:text-white">
                              {t.tournament_name}
                            </div>
                            <div className="mt-0.5 truncate text-[11px] text-[#636A75]">
                              {formatTournamentFormat(t.format)} ·{" "}
                              {t.participation_type === "team" && t.team_name
                                ? `Tim ${t.team_name}`
                                : "Individu"}
                              {t.registered_at ? ` · ${formatShortDate(t.registered_at)}` : ""}
                            </div>
                          </div>
                        </div>
                        <div className="flex shrink-0 items-center justify-between gap-3 pl-10 sm:justify-end sm:pl-0">
                          <StatusBadge status={t.status} />
                          <ArrowRight className="h-4 w-4 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-[#F4F6F8]" />
                        </div>
                      </Link>
                    ))}
                  </div>
                )}
              </section>
            );
          })()}
        </div>
      ) : null}

      {/* TAB: PERTANDINGAN (Esports Match History Feed) */}
      {tab === "matches" ? (() => {
        if (isMatchesHidden) {
          return (
            <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] px-6 py-12 text-center">
              <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full border border-white/[0.08] bg-white/[0.03]">
                <Lock className="h-4 w-4 text-[#9A9FA8]" />
              </div>
              <h3 className="mt-3 text-sm font-medium text-[#F4F6F8]">
                Riwayat Pertandingan Privat
              </h3>
              <p className="mt-1 text-xs text-[#636A75]">
                Pengguna ini memilih untuk menyembunyikan riwayat pertandingannya.
              </p>
            </section>
          );
        }
        const allMatches = [...(history?.matches ?? [])].sort(
          (a, b) =>
            b.tournament_id - a.tournament_id ||
            b.round_number - a.round_number ||
            b.match_id - a.match_id
        );
        const tGameMap = new Map<number, string>();
        for (const t of history?.tournaments ?? []) {
          const gName = gameMap.get(t.game_id);
          if (gName) tGameMap.set(t.tournament_id, gName);
        }
        for (const t of history?.hosted_tournaments ?? []) {
          if (t.game_id != null) {
            const gName = gameMap.get(t.game_id);
            if (gName && !tGameMap.has(t.tournament_id)) tGameMap.set(t.tournament_id, gName);
          }
        }
        const winCount = allMatches.filter((m) => m.outcome === "win").length;
        const lossCount = allMatches.filter((m) => m.outcome === "loss").length;
        const drawCount = allMatches.filter((m) => m.outcome === "draw").length;
        const pendingCount = allMatches.filter((m) => m.outcome === "pending").length;
        const finishedCount = winCount + lossCount + drawCount;
        const winRate = finishedCount > 0 ? Math.round((winCount / finishedCount) * 100) : null;
        const visibleMatches =
          matchFilter === "all"
            ? allMatches
            : allMatches.filter((m) => m.outcome === matchFilter);

        return (
          <section className="space-y-3 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5">
            {isMe && profile.hide_match_history ? (
              <div className="flex items-center justify-between gap-2 border-b border-white/[0.06] pb-2.5 text-[11px] text-[#636A75]">
                <span className="inline-flex items-center gap-1.5">
                  <Lock className="h-3 w-3" />
                  Hanya terlihat oleh kamu — riwayat pertandingan sedang privat.
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setEditTab("privacy");
                    setShowEditProfile(true);
                  }}
                  className="font-medium text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
                >
                  Ubah
                </button>
              </div>
            ) : null}
            {allMatches.length > 0 ? (
              <div className="flex flex-wrap items-center justify-between gap-2.5 sm:flex-nowrap">
                <div className="flex min-w-0 flex-1 flex-nowrap items-center gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                  {(
                    [
                      { key: "all", label: "Semua", count: allMatches.length },
                      { key: "win", label: "Menang", count: winCount },
                      { key: "loss", label: "Kalah", count: lossCount },
                      { key: "pending", label: "Menunggu", count: pendingCount },
                    ] as const
                  ).map((item) => {
                    const active = matchFilter === item.key;
                    return (
                      <button
                        key={item.key}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setMatchFilter(item.key)}
                        className={`shrink-0 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors sm:px-3 ${
                          active
                            ? "border-white/[0.2] bg-white/[0.1] text-[#F4F6F8]"
                            : "border-white/[0.07] bg-white/[0.02] text-[#9A9FA8] hover:border-white/[0.14] hover:text-[#F4F6F8]"
                        }`}
                      >
                        {item.label} ({item.count})
                      </button>
                    );
                  })}
                </div>
                <div className="flex shrink-0 items-center gap-2 whitespace-nowrap font-mono text-[11px] tabular-nums text-[#9A9FA8]">
                  <span className="text-[#34D399]">{winCount}M</span>
                  <span className="text-[#636A75]">·</span>
                  <span className="text-[#FF858F]">{lossCount}K</span>
                  {winRate != null ? (
                    <>
                      <span className="text-[#636A75]">·</span>
                      <span className="text-[#F4F6F8]">{winRate}% WR</span>
                    </>
                  ) : null}
                </div>
              </div>
            ) : null}

            {allMatches.length === 0 ? (
              <p className="py-8 text-center text-xs text-[#636A75]">
                Belum ada riwayat pertandingan.
              </p>
            ) : visibleMatches.length === 0 ? (
              <p className="py-8 text-center text-xs text-[#636A75]">
                Tidak ada pertandingan dengan filter ini.
              </p>
            ) : (
              <div className="divide-y divide-white/[0.06] overflow-hidden rounded-xl border border-white/[0.06] bg-white/[0.02]">
                {visibleMatches.map((m, idx) => {
                  const accentBar =
                    m.outcome === "win"
                      ? "border-l-[#34D399]"
                      : m.outcome === "loss"
                        ? "border-l-[#FF4655]"
                        : m.outcome === "draw"
                          ? "border-l-[#FBBF24]"
                          : "border-l-transparent";
                  const scoreText =
                    m.placement != null
                      ? `#${m.placement} · ${m.kills ?? 0}K · ${m.points ?? 0}pt`
                      : m.score_p1 != null && m.score_p2 != null
                        ? `${m.score_p1} : ${m.score_p2}`
                        : null;
                  return (
                    <Link
                      key={`${m.match_id}-${m.participation_type}-${idx}`}
                      href={`/tournaments/${m.tournament_id}`}
                      className={`group flex flex-wrap items-center justify-between gap-3 border-l-2 px-4 py-3 text-xs transition-colors hover:bg-white/[0.03] ${accentBar}`}
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <GameBadge name={tGameMap.get(m.tournament_id)} size="sm" />
                        <div className="min-w-0">
                          <div className="truncate font-medium text-[#F4F6F8] group-hover:text-white">
                            {m.tournament_name || `Turnamen #${m.tournament_id}`}
                          </div>
                          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-[#636A75]">
                            <span className="font-mono">
                              Ronde {m.round_number} · Match {m.match_number}
                            </span>
                            <span>·</span>
                            <span>
                              {m.participation_type === "team" && m.team_name
                                ? `Tim ${m.team_name}`
                                : "Individu"}
                            </span>
                          </div>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-3">
                        {scoreText ? (
                          <span className="font-mono text-xs font-semibold tabular-nums text-[#F4F6F8]">
                            {scoreText}
                          </span>
                        ) : (
                          <span className="font-mono text-xs text-[#636A75]">—</span>
                        )}
                        <span
                          className={`inline-flex min-w-[68px] justify-center rounded-full border px-2.5 py-0.5 text-[10px] font-medium ${
                            OUTCOME_STYLE[m.outcome] || OUTCOME_STYLE.played
                          }`}
                        >
                          {OUTCOME_LABEL[m.outcome] ?? m.outcome}
                        </span>
                        <ArrowRight className="h-4 w-4 text-[#636A75] transition-transform group-hover:translate-x-0.5 group-hover:text-[#F4F6F8]" />
                      </div>
                    </Link>
                  );
                })}
              </div>
            )}
          </section>
        );
      })() : null}

      {/* EDIT PROFIL MODAL (Owner Only — Tabbed X/Discord-style) */}
      {showEditProfile && isMe ? (
        <ModalPortal onClose={() => setShowEditProfile(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Edit Profil"
            className="fixed inset-0 z-[90] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setShowEditProfile(false);
            }}
          >
            <div className="card-elevated relative flex max-h-[88vh] w-full max-w-xl flex-col overflow-hidden !p-0">
              {/* Header */}
              <div className="flex shrink-0 items-center justify-between px-5 pt-4 pb-3">
                <h2 className="text-base font-semibold tracking-tight text-[#F4F6F8]">
                  Edit Profil
                </h2>
                <button
                  type="button"
                  aria-label="Tutup edit profil"
                  onClick={() => setShowEditProfile(false)}
                  className="rounded-full p-1.5 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {/* Underline Mini-Tabs */}
              <nav className="flex shrink-0 gap-5 overflow-x-auto border-b border-white/[0.08] px-5">
                {(
                  [
                    { key: "profil", label: "Profil" },
                    { key: "games", label: `Akun Game (${gameAccounts.length})` },
                    { key: "privacy", label: "Privasi" },
                    { key: "security", label: "Keamanan" },
                  ] as const
                ).map((item) => {
                  const active = editTab === item.key;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => setEditTab(item.key)}
                      className={`shrink-0 whitespace-nowrap border-b-2 pb-2.5 text-xs font-medium transition-colors ${
                        active
                          ? "border-[#F4F6F8] text-[#F4F6F8]"
                          : "border-transparent text-[#636A75] hover:text-[#CBD2DC]"
                      }`}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </nav>

              {/* Tab Body */}
              <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">
                {editTab === "profil" ? (
                  <form onSubmit={handleUpdateProfile} className="space-y-5">
                    {/* Live Mini Banner + Avatar Preview */}
                    <div className="relative">
                      <div className="relative h-28 w-full overflow-hidden rounded-xl border border-white/[0.1] bg-[#0B0D14]">
                        {heroBannerSrc ? (
                          /* eslint-disable-next-line @next/next/no-img-element */
                          <img
                            src={heroBannerSrc}
                            alt=""
                            className="h-full w-full object-cover object-[center_24%] opacity-75"
                          />
                        ) : (
                          <div
                            className="h-full w-full"
                            style={{
                              background: `linear-gradient(135deg, ${favGameTheme.accentHex}33, #0B0D14 70%)`,
                            }}
                          />
                        )}
                        <div className="absolute inset-0 bg-gradient-to-t from-black/55 via-black/15 to-transparent" />

                        {/* Banner Action Buttons */}
                        <div className="absolute right-2.5 top-2.5 flex items-center gap-1.5">
                          <label
                            title="Ganti banner profil"
                            className={`inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-full border border-white/25 bg-black/60 px-2.5 text-[11px] font-medium text-white backdrop-blur-md transition-colors hover:bg-black/80 ${
                              uploadingBanner ? "pointer-events-none opacity-55" : ""
                            }`}
                          >
                            <ImagePlus className="h-3.5 w-3.5" />
                            <span>{uploadingBanner ? "Mengunggah..." : "Banner"}</span>
                            <input
                              type="file"
                              accept="image/*"
                              className="sr-only"
                              onChange={(e) => {
                                void handleBannerUpload(e.target.files?.[0] ?? null);
                                e.target.value = "";
                              }}
                            />
                          </label>
                          {profile.banner_url ? (
                            <button
                              type="button"
                              disabled={uploadingBanner}
                              onClick={() => void handleRemoveBanner()}
                              title="Kembalikan ke banner game favorit"
                              className="inline-flex h-7 items-center rounded-full border border-white/25 bg-black/60 px-2.5 text-[11px] font-medium text-white backdrop-blur-md transition-colors hover:bg-[#FF4655]/80 disabled:opacity-50"
                            >
                              Reset
                            </button>
                          ) : null}
                        </div>
                      </div>

                      {/* Overlapping Avatar Preview */}
                      <div className="relative -mt-9 ml-4 flex items-end justify-between pr-1">
                        <div className="relative shrink-0">
                          {resolveAvatarUrl(profile.avatar_url) && !avatarBroken ? (
                            /* eslint-disable-next-line @next/next/no-img-element */
                            <img
                              src={resolveAvatarUrl(profile.avatar_url)!}
                              alt={profile.display_name || profile.username}
                              className="h-[72px] w-[72px] rounded-full border-4 border-[#12151C] bg-[#11141A] object-cover ring-1 ring-white/[0.18]"
                            />
                          ) : (
                            <div className="flex h-[72px] w-[72px] items-center justify-center rounded-full border-4 border-[#12151C] bg-white/[0.1] text-lg font-semibold uppercase text-[#F4F6F8] ring-1 ring-white/[0.18]">
                              {profile.username.slice(0, 2)}
                            </div>
                          )}
                          <label
                            title="Ganti foto profil"
                            aria-label="Ganti foto profil"
                            className={`absolute bottom-0 right-0 inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-full border border-white/[0.25] bg-[#161922] text-[#F4F6F8] shadow-md transition-colors hover:bg-[#232836] ${
                              uploadingAvatar ? "pointer-events-none opacity-60" : ""
                            }`}
                          >
                            <Camera className="h-3 w-3" />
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
                        </div>
                        {profile.avatar_url ? (
                          <button
                            type="button"
                            disabled={uploadingAvatar}
                            onClick={() => void handleRemoveAvatar()}
                            className="mb-1 text-[11px] font-medium text-[#FF858F] transition-colors hover:text-[#FFB3BA] disabled:opacity-50"
                          >
                            Hapus foto
                          </button>
                        ) : null}
                      </div>
                    </div>

                    <div className="grid gap-3.5 sm:grid-cols-2">
                      <label className="block space-y-1.5">
                        <span className="text-xs font-medium text-[#CBD2DC]">Nama Tampilan</span>
                        <input
                          type="text"
                          maxLength={60}
                          value={displayName}
                          onChange={(e) => setDisplayName(e.target.value)}
                          placeholder="Nama tampilan"
                          className="input-field h-9 rounded-lg text-xs"
                        />
                      </label>
                      <label className="block space-y-1.5">
                        <span className="text-xs font-medium text-[#CBD2DC]">Game Favorit</span>
                        <select
                          value={favoriteGameId}
                          onChange={(e) => setFavoriteGameId(e.target.value)}
                          className="input-field h-9 rounded-lg text-xs"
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
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-[#CBD2DC]">Bio</span>
                        <span className="font-mono text-[10px] tabular-nums text-[#636A75]">
                          {bio.length}/300
                        </span>
                      </div>
                      <textarea
                        rows={3}
                        maxLength={300}
                        value={bio}
                        onChange={(e) => setBio(e.target.value)}
                        placeholder="Ceritakan singkat tentang kamu..."
                        className="input-field rounded-lg text-xs leading-relaxed"
                      />
                    </label>

                    <div className="flex items-center justify-end gap-2 border-t border-white/[0.08] pt-4">
                      <button
                        type="button"
                        onClick={() => setShowEditProfile(false)}
                        className="btn-secondary h-9 rounded-lg px-4 text-xs"
                      >
                        Batal
                      </button>
                      <button
                        type="submit"
                        className="btn-primary h-9 rounded-lg px-5 text-xs font-semibold"
                      >
                        Simpan Profil
                      </button>
                    </div>
                  </form>
                ) : null}

                {editTab === "games" ? (
                  <div className="space-y-4">
                    <form onSubmit={handleSaveGameAccount} className="space-y-3">
                      <label className="block space-y-1.5">
                        <span className="text-xs font-medium text-[#CBD2DC]">Game</span>
                        <select
                          value={ignGameId}
                          onChange={(e) => setIgnGameId(e.target.value)}
                          className="input-field h-9 rounded-lg text-xs"
                        >
                          {games.map((g) => (
                            <option key={g.id} value={String(g.id)}>
                              {g.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <div className="grid gap-3 sm:grid-cols-2">
                        <label className="block space-y-1.5">
                          <span className="text-xs font-medium text-[#CBD2DC]">IGN / ID Game</span>
                          <input
                            type="text"
                            required
                            minLength={2}
                            maxLength={60}
                            value={ignValue}
                            onChange={(e) => setIgnValue(e.target.value)}
                            placeholder="Contoh: 882899173"
                            className="input-field h-9 rounded-lg font-mono text-xs"
                          />
                        </label>
                        <label className="block space-y-1.5">
                          <span className="text-xs font-medium text-[#CBD2DC]">
                            Server <span className="text-[#636A75]">(opsional)</span>
                          </span>
                          <input
                            type="text"
                            maxLength={30}
                            value={ignServerId}
                            onChange={(e) => setIgnServerId(e.target.value)}
                            placeholder="Contoh: 2239"
                            className="input-field h-9 rounded-lg font-mono text-xs"
                          />
                        </label>
                      </div>
                      <div className="flex justify-end">
                        <button
                          type="submit"
                          className="btn-primary h-9 rounded-lg px-4 text-xs font-semibold"
                        >
                          Simpan IGN
                        </button>
                      </div>
                    </form>

                    <div className="space-y-2 border-t border-white/[0.08] pt-4">
                      <div className="text-[11px] font-medium text-[#9A9FA8]">
                        Akun Tersimpan ({gameAccounts.length})
                      </div>
                      {gameAccounts.length === 0 ? (
                        <p className="rounded-lg border border-dashed border-white/[0.1] py-6 text-center text-xs text-[#636A75]">
                          Belum ada akun game tersimpan.
                        </p>
                      ) : (
                        <div className="space-y-1.5">
                          {gameAccounts.map((acc) => {
                            const gName =
                              acc.game_name || gameMap.get(acc.game_id) || `Game #${acc.game_id}`;
                            const gTheme = getGameTheme(gName);
                            const ignText = acc.server_id
                              ? `${acc.in_game_id} (${acc.server_id})`
                              : acc.in_game_id;
                            return (
                              <div
                                key={acc.id}
                                className="flex items-center justify-between gap-2.5 rounded-lg border border-white/[0.07] bg-white/[0.025] px-3 py-2 text-xs"
                              >
                                <div className="flex min-w-0 items-center gap-2.5">
                                  {gTheme.logoSrc ? (
                                    /* eslint-disable-next-line @next/next/no-img-element */
                                    <img
                                      src={gTheme.logoSrc}
                                      alt=""
                                      className={`h-5 w-5 shrink-0 ${
                                        gTheme.fullBleedLogo
                                          ? "rounded-[4px] object-cover"
                                          : "object-contain"
                                      } ${gTheme.invertLogo ? "game-logo-invert" : ""}`}
                                    />
                                  ) : null}
                                  <div className="min-w-0">
                                    <div className="truncate font-medium text-[#F4F6F8]">
                                      {gName}
                                    </div>
                                    <div className="truncate font-mono text-[11px] text-[#9A9FA8]">
                                      {ignText}
                                    </div>
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  title={`Hapus akun ${gName}`}
                                  aria-label={`Hapus akun ${gName}`}
                                  onClick={() => void handleDeleteGameAccount(acc.game_id, gName)}
                                  className="shrink-0 rounded-md p-1.5 text-[#636A75] transition-colors hover:bg-[#FF4655]/10 hover:text-[#FF858F]"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  </div>
                ) : null}

                {editTab === "privacy" ? (
                  <div className="space-y-4">
                    <div className="divide-y divide-white/[0.06]">
                      {(
                        [
                          {
                            key: "hide_match_history",
                            title: "Riwayat Pertandingan",
                            description:
                              "Sembunyikan daftar menang/kalah, skor, dan statistik match dari pengguna lain.",
                          },
                          {
                            key: "hide_game_accounts",
                            title: "Akun Game (IGN)",
                            description:
                              "Sembunyikan ID dan Server game di halaman profil publik.",
                          },
                          {
                            key: "hide_tournament_history",
                            title: "Riwayat Turnamen Diikuti",
                            description:
                              "Sembunyikan daftar turnamen yang pernah diikuti. Turnamen yang kamu selenggarakan tetap publik.",
                          },
                          {
                            key: "hide_trophies",
                            title: "Trophy Case",
                            description:
                              "Sembunyikan etalase piala dan jumlah gelar juara dari profil publik.",
                          },
                        ] as const
                      ).map((item) => {
                        const checked = Boolean(profile[item.key]);
                        const saving = savingPrivacyKey === item.key;
                        return (
                          <div
                            key={item.key}
                            className="flex items-start justify-between gap-4 py-3.5 first:pt-0"
                          >
                            <div className="min-w-0 space-y-0.5">
                              <div className="text-xs font-medium text-[#F4F6F8]">
                                {item.title}
                              </div>
                              <p className="text-[11px] leading-relaxed text-[#636A75]">
                                {item.description}
                              </p>
                            </div>
                            <button
                              type="button"
                              role="switch"
                              aria-checked={checked}
                              aria-label={`Sembunyikan ${item.title}`}
                              disabled={saving}
                              onClick={() => void handleTogglePrivacy(item.key)}
                              className="privacy-switch mt-0.5"
                            >
                              <span className="privacy-switch-thumb" />
                            </button>
                          </div>
                        );
                      })}
                    </div>

                    <p className="border-t border-white/[0.08] pt-3.5 text-[11px] leading-relaxed text-[#636A75]">
                      Perubahan diterapkan langsung untuk pengunjung lain. Panitia turnamen tetap
                      dapat memverifikasi akun game saat kamu mendaftar.
                    </p>
                  </div>
                ) : null}

                {editTab === "security" ? (
                  <div className="space-y-6">
                    {/* Email Verification Status Row */}
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-white/[0.025] px-4 py-3">
                      <div className="min-w-0 space-y-0.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-[#9A9FA8]">
                          Email
                        </div>
                        <div className="truncate font-mono text-xs text-[#F4F6F8]">
                          {user?.email}
                        </div>
                      </div>
                      {profile.email_verified ? (
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[#34D399]">
                          <BadgeCheck className="h-4 w-4" />
                          Terverifikasi
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setShowEditProfile(false);
                            openVerifyModal();
                          }}
                          className="btn-secondary h-8 shrink-0 rounded-lg px-3.5 text-xs font-medium"
                        >
                          Verifikasi
                        </button>
                      )}
                    </div>

                    <form onSubmit={handleChangePassword} className="space-y-4 border-t border-white/[0.08] pt-5">
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-xs text-[#9A9FA8]">
                          Gunakan minimal 8 karakter dengan kombinasi huruf besar, kecil, dan angka.
                        </p>
                        <button
                          type="button"
                          onClick={() => setShowPasswords((v) => !v)}
                          className="inline-flex shrink-0 items-center gap-1.5 text-[11px] font-medium text-[#CBD2DC] transition-colors hover:text-[#F4F6F8]"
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
                      <label className="block space-y-1.5">
                        <span className="text-xs font-medium text-[#CBD2DC]">Password Saat Ini</span>
                        <input
                          type={showPasswords ? "text" : "password"}
                          required
                          value={currentPassword}
                          onChange={(e) => setCurrentPassword(e.target.value)}
                          className="input-field h-9 rounded-lg text-xs"
                        />
                      </label>
                      <div className="grid gap-3.5 sm:grid-cols-2">
                        <label className="block space-y-1.5">
                          <span className="text-xs font-medium text-[#CBD2DC]">Password Baru</span>
                          <input
                            type={showPasswords ? "text" : "password"}
                            required
                            minLength={8}
                            value={newPassword}
                            onChange={(e) => setNewPassword(e.target.value)}
                            placeholder="Min 8 karakter"
                            className="input-field h-9 rounded-lg text-xs"
                          />
                        </label>
                        <label className="block space-y-1.5">
                          <span className="text-xs font-medium text-[#CBD2DC]">
                            Konfirmasi Password
                          </span>
                          <input
                            type={showPasswords ? "text" : "password"}
                            required
                            minLength={8}
                            value={confirmPassword}
                            onChange={(e) => setConfirmPassword(e.target.value)}
                            className="input-field h-9 rounded-lg text-xs"
                          />
                        </label>
                      </div>
                      <div className="flex items-center justify-end gap-2 border-t border-white/[0.08] pt-4">
                        <button
                          type="button"
                          onClick={() => setShowEditProfile(false)}
                          className="btn-secondary h-9 rounded-lg px-4 text-xs"
                        >
                          Batal
                        </button>
                        <button
                          type="submit"
                          className="btn-primary h-9 rounded-lg px-5 text-xs font-semibold"
                        >
                          Perbarui Password
                        </button>
                      </div>
                    </form>

                    {/* Active Sessions */}
                    <div className="space-y-3 border-t border-white/[0.08] pt-5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
                            Sesi Aktif ({sessions.length})
                          </h3>
                          <p className="mt-0.5 text-[11px] text-[#636A75]">
                            Daftar perangkat yang sedang login menggunakan akunmu.
                          </p>
                        </div>
                        {sessions.length > 1 ? (
                          <button
                            type="button"
                            disabled={loggingOutOthers}
                            onClick={() => void handleLogoutOtherSessions()}
                            className="btn-secondary h-8 rounded-lg px-3 text-[11px] text-[#FF858F] hover:border-[#FF4655]/40 disabled:opacity-50"
                          >
                            {loggingOutOthers ? "Memproses..." : "Keluar Perangkat Lain"}
                          </button>
                        ) : null}
                      </div>

                      {loadingSessions ? (
                        <div className="space-y-2">
                          <div className="h-12 animate-pulse rounded-lg bg-white/[0.04]" />
                        </div>
                      ) : sessions.length === 0 ? (
                        <p className="text-xs text-[#636A75]">Tidak ada sesi aktif tercatat.</p>
                      ) : (
                        <div className="space-y-2">
                          {sessions.map((s) => (
                            <div
                              key={s.id}
                              className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-white/[0.07] bg-white/[0.025] px-3 py-2.5 text-xs"
                            >
                              <div className="min-w-0 space-y-0.5">
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="font-medium text-[#F4F6F8]">
                                    {formatSessionDevice(s.user_agent)}
                                  </span>
                                  {s.is_current ? (
                                    <span className="rounded-full border border-[#34D399]/35 bg-[#34D399]/10 px-2 py-0.5 text-[10px] font-medium text-[#A7F3D0]">
                                      Perangkat ini
                                    </span>
                                  ) : null}
                                </div>
                                <div className="truncate font-mono text-[11px] text-[#636A75]">
                                  {s.ip_address || "IP tidak diketahui"} · Aktif{" "}
                                  {formatShortDate(s.last_seen_at)}
                                </div>
                              </div>
                              {!s.is_current ? (
                                <button
                                  type="button"
                                  disabled={revokingSessionId === s.id}
                                  onClick={() => void handleRevokeSession(s.id)}
                                  className="shrink-0 rounded-md border border-white/[0.1] bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-[#FF858F] transition-colors hover:border-[#FF4655]/40 hover:bg-[#FF4655]/10 disabled:opacity-50"
                                >
                                  {revokingSessionId === s.id ? "..." : "Putuskan"}
                                </button>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </ModalPortal>
      ) : null}
    </div>
  );
}
