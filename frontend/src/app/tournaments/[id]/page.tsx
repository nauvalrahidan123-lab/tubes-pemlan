"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { ArrowLeft, Calendar, Copy, Download, Link2, Lock, Megaphone, Pencil, Save, Trash2, Upload, Users, X } from "lucide-react";
import { apiFetch, apiFetchCached, ApiError, getPublicApiUrl, getStoredToken, peekApiCache } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDateOnly, formatTournamentFormat } from "@/lib/format";
import { createBattleHubSocket } from "@/lib/ws";
import type {
  EvaluationResult,
  LeaderboardRow,
  MatchOut,
  RegistrationOut,
  TeamOut,
  TeamDetailOut,
  TournamentAnnouncementOut,
  TournamentDetailOut,
  TournamentStaffOut,
  UserGameAccountOut,
} from "@/lib/types";
import { BracketTree } from "@/components/BracketTree";
import { exportBracketToPng } from "@/lib/exportBracket";
import { GameBadge } from "@/components/GameBadge";
import { StatusBadge } from "@/components/StatusBadge";
import { ConfirmDialog, type Confirmation } from "@/components/ConfirmDialog";
import { ManagePanel } from "@/components/tournament/ManagePanel";
import { ModalPortal } from "@/components/ModalPortal";
import { TeamModal } from "@/components/TeamModal";
import { Toast } from "@/components/Toast";

type TabId = "info" | "peserta" | "bracket" | "klasemen" | "kelola";

interface BrFormRow {
  participant_id: number;
  name: string;
  placement: number;
  kills: number;
}

const isTeamTournamentForLineup = (value: TournamentDetailOut | null): boolean =>
  value?.game.participant_type === "team";

function toLocalDateTimeInput(iso?: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  return new Date(dt.getTime() - dt.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

const GRADE_STYLE: Record<string, string> = {
  A: "border-[#34D399]/40 bg-[#34D399]/15 text-[#A7F3D0]",
  B: "border-[#60A5FA]/40 bg-[#60A5FA]/15 text-[#BFDBFE]",
  C: "border-[#FBBF24]/40 bg-[#FBBF24]/15 text-[#FDE68A]",
  D: "border-[#FF4655]/40 bg-[#FF4655]/15 text-[#FF858F]",
};

export default function TournamentDetailPage() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const tournamentId = Number(params.id);
  const { user } = useAuth();

  const [activeTab, setActiveTab] = useState<TabId>("info");

  useEffect(() => {
    const t = searchParams.get("tab");
    if (t === "info" || t === "peserta" || t === "bracket" || t === "klasemen" || t === "kelola") {
      setActiveTab(t);
    }
  }, [searchParams]);
  const [detail, setDetail] = useState<TournamentDetailOut | null>(null);
  const [registrations, setRegistrations] = useState<RegistrationOut[]>([]);
  const [matches, setMatches] = useState<MatchOut[]>([]);
  const [leaderboard, setLeaderboard] = useState<LeaderboardRow[]>([]);
  const [staff, setStaff] = useState<TournamentStaffOut[]>([]);
  const [announcements, setAnnouncements] = useState<TournamentAnnouncementOut[]>([]);
  const [myTeams, setMyTeams] = useState<TeamOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Confirmation | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Registration form
  const [inGameId, setInGameId] = useState("");
  const [selectedTeamId, setSelectedTeamId] = useState<number | "">("");
  const [selectedTeamDetail, setSelectedTeamDetail] = useState<TeamDetailOut | null>(null);
  const [lineupRoles, setLineupRoles] = useState<Record<string, "starter" | "substitute" | "">>({});
  const [joinCodeInput, setJoinCodeInput] = useState("");
  const [customAnswers, setCustomAnswers] = useState<Record<string, string>>({});

  // Reject registration form (E6)
  const [rejectRegId, setRejectRegId] = useState<number | null>(null);
  const [rejectRegReason, setRejectRegReason] = useState("");

  // Staff management form (E2)
  const [staffUsername, setStaffUsername] = useState("");
  const [staffRoleInput, setStaffRoleInput] = useState<"co_organizer" | "referee">("referee");

  // Announcement form (E3)
  const [showAnnForm, setShowAnnForm] = useState(false);
  const [annTitle, setAnnTitle] = useState("");
  const [annContent, setAnnContent] = useState("");
  const [annPinned, setAnnPinned] = useState(true);

  // Match meta (lobby_info & scheduled_at) form (E3)
  const [metaMatch, setMetaMatch] = useState<MatchOut | null>(null);
  const [metaScheduledAt, setMetaScheduledAt] = useState("");

  // Report / Correct score form
  const [reportMatchId, setReportMatchId] = useState<number | null>(null);
  const [scoreMode, setScoreMode] = useState<"report" | "correct">("report");
  const [scoreP1, setScoreP1] = useState(0);
  const [scoreP2, setScoreP2] = useState(0);
  const [evidenceImages, setEvidenceImages] = useState<
    { filename: string; content_type: string; data_base64: string }[]
  >([]);
  const [correctionReason, setCorrectionReason] = useState("");

  // Reject match report form
  const [rejectMatchId, setRejectMatchId] = useState<number | null>(null);
  const [rejectReason, setRejectReason] = useState("");

  // Battle Royale placements form
  const [brMatch, setBrMatch] = useState<MatchOut | null>(null);
  const [brRows, setBrRows] = useState<BrFormRow[]>([]);
  const [brReason, setBrReason] = useState("");

  // AI Evaluator structured result
  const [aiResult, setAiResult] = useState<EvaluationResult | null>(null);
  const [selectedTeamModalId, setSelectedTeamModalId] = useState<number | null>(null);
  const [showRegisterModal, setShowRegisterModal] = useState(false);
  const [evidenceModalMatch, setEvidenceModalMatch] = useState<MatchOut | null>(null);

  // Edit info & schedule modal (Ringkasan tab)
  const [showEditInfoModal, setShowEditInfoModal] = useState(false);
  const [editDescription, setEditDescription] = useState("");
  const [editStartAt, setEditStartAt] = useState("");
  const [editRegCloseAt, setEditRegCloseAt] = useState("");
  const [editInfoError, setEditInfoError] = useState<string | null>(null);
  const [savingEditInfo, setSavingEditInfo] = useState(false);

  const isPrimaryOrganizerOrAdmin = Boolean(
    user && (user.role === "admin" || (detail && user.id === detail.organizer_id))
  );
  const isCoOrganizerOrHigher = Boolean(
    isPrimaryOrganizerOrAdmin || detail?.my_staff_role === "co_organizer"
  );
  const isMatchOfficial = Boolean(
    isCoOrganizerOrHigher || detail?.my_staff_role === "referee"
  );
  const myTeamIds = useMemo(() => {
    if (!user) return [];
    const ids = new Set<number>(myTeams.map((t) => t.id));
    for (const r of registrations) {
      if (
        r.team_id != null &&
        r.roster_snapshot?.some((member) => member.user_id === user.id)
      ) {
        ids.add(r.team_id);
      }
    }
    return Array.from(ids);
  }, [user, myTeams, registrations]);


  const loadAll = useCallback(
    async (silent = false) => {
      const dPath = `/api/tournaments/${tournamentId}`;
      const rPath = `/api/tournaments/${tournamentId}/registrations`;
      const mPath = `/api/tournaments/${tournamentId}/matches`;
      const lbPath = `/api/tournaments/${tournamentId}/leaderboard`;
      const stPath = `/api/tournaments/${tournamentId}/staff`;
      const annPath = `/api/tournaments/${tournamentId}/announcements`;
      const cachedD = !silent ? peekApiCache<TournamentDetailOut>(dPath) : undefined;
      if (!silent) {
        if (cachedD) {
          setDetail(cachedD);
          const cachedR = peekApiCache<RegistrationOut[]>(rPath);
          const cachedM = peekApiCache<MatchOut[]>(mPath);
          const cachedLb = peekApiCache<LeaderboardRow[]>(lbPath);
          const cachedSt = peekApiCache<TournamentStaffOut[]>(stPath);
          const cachedAnn = peekApiCache<TournamentAnnouncementOut[]>(annPath);
          if (cachedR) setRegistrations(cachedR);
          if (cachedM) setMatches(cachedM);
          if (cachedLb) setLeaderboard(cachedLb);
          if (cachedSt) setStaff(cachedSt);
          if (cachedAnn) setAnnouncements(cachedAnn);
          setLoading(false);
        } else {
          setLoading(true);
        }
        setError(null);
      }
      const ttl = silent ? 0 : 15_000;
      try {
        const [d, regs, ms, lb, stList, annList, teams, accs] = await Promise.all([
          apiFetchCached<TournamentDetailOut>(dPath, {}, ttl),
          apiFetchCached<RegistrationOut[]>(rPath, {}, ttl),
          apiFetchCached<MatchOut[]>(mPath, {}, ttl),
          apiFetchCached<LeaderboardRow[]>(lbPath, {}, ttl),
          apiFetchCached<TournamentStaffOut[]>(stPath, { token: null }, ttl),
          apiFetchCached<TournamentAnnouncementOut[]>(annPath, { token: null }, ttl),
          user
            ? apiFetchCached<TeamOut[]>("/api/teams?mine=true", {}, ttl)
            : Promise.resolve([] as TeamOut[]),
          user
            ? apiFetchCached<UserGameAccountOut[]>(`/api/users/${user.id}/game-accounts`, { token: null }, silent ? 0 : 30_000)
            : Promise.resolve([] as UserGameAccountOut[]),
        ]);
        setDetail(d);
        setRegistrations(regs);
        setMatches(ms);
        setLeaderboard(lb);
        setStaff(stList);
        setAnnouncements(annList);
        if (user) {
          setMyTeams(teams.filter((t) => t.game_id === d.game_id && t.leader_id === user.id));
          const matchedAcc = accs.find((a) => a.game_id === d.game_id);
          if (matchedAcc) {
            setInGameId((prev) => prev || matchedAcc.in_game_id);
          }
        } else {
          setMyTeams([]);
        }
      } catch (err) {
        if (!silent && !cachedD) {
          setError(err instanceof ApiError ? err.message : "Gagal memuat detail turnamen.");
        }
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [tournamentId, user]
  );

  useEffect(() => {
    if (!Number.isNaN(tournamentId)) void loadAll();
  }, [tournamentId, loadAll]);

  useEffect(() => {
    if (!selectedTeamId || !isTeamTournamentForLineup(detail)) {
      setSelectedTeamDetail(null);
      setLineupRoles({});
      return;
    }
    let cancelled = false;
    apiFetch<TeamDetailOut>(`/api/teams/${selectedTeamId}`)
      .then((team) => {
        if (cancelled) return;
        setSelectedTeamDetail(team);
        setLineupRoles((current) => {
          const registered = registrations.find((registration) => registration.team_id === Number(selectedTeamId));
          const savedLineup = registered?.roster_snapshot?.filter((item) =>
            item.role === "starter" || item.role === "substitute"
          );
          if (savedLineup && savedLineup.length > 0) {
            const saved: Record<string, "starter" | "substitute" | ""> = {};
            for (const item of savedLineup) {
              if (item.user_id != null) saved[`user:${item.user_id}`] = item.role as "starter" | "substitute";
              else if (item.guest_id != null) saved[`guest:${item.guest_id}`] = item.role as "starter" | "substitute";
            }
            return saved;
          }
          if (Object.keys(current).length > 0) return current;
          const initial: Record<string, "starter" | "substitute" | ""> = {};
          let starterCount = 0;
          for (const member of team.members) {
            if (starterCount < (detail?.game.team_size ?? 0)) {
              initial[`user:${member.user_id}`] = "starter";
              starterCount += 1;
            } else {
              initial[`user:${member.user_id}`] = "substitute";
            }
          }
          for (const guest of team.guests) {
            if (starterCount < (detail?.game.team_size ?? 0)) {
              initial[`guest:${guest.id}`] = "starter";
              starterCount += 1;
            } else {
              initial[`guest:${guest.id}`] = "substitute";
            }
          }
          return initial;
        });
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "Gagal memuat anggota tim."));
    return () => { cancelled = true; };
  }, [selectedTeamId, detail?.game.team_size, registrations]);

  useEffect(() => {
    if (Number.isNaN(tournamentId)) return;
    const socket = createBattleHubSocket();
    const joinTournament = () => {
      socket.emit("join_tournament", tournamentId);
    };
    socket.on("connect", joinTournament);
    if (socket.connected) joinTournament();
    socket.on("tournament_update", (payload?: { tournament_id?: number }) => {
      if (payload?.tournament_id === tournamentId) {
        void loadAll(true);
      }
    });
    return () => {
      socket.emit("leave_tournament", tournamentId);
      socket.disconnect();
    };
  }, [tournamentId, loadAll]);

  async function runAction(fn: () => Promise<void>, successMsg: string) {
    setError(null);
    setMessage(null);
    try {
      await fn();
      setMessage(successMsg);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Aksi gagal dijalankan.");
    }
  }

  function getLineupPayload() {
    const starter_user_ids: number[] = [];
    const substitute_user_ids: number[] = [];
    const starter_guest_ids: number[] = [];
    const substitute_guest_ids: number[] = [];
    for (const [key, role] of Object.entries(lineupRoles)) {
      if (!role) continue;
      const [kind, rawId] = key.split(":");
      const id = Number(rawId);
      if (kind === "user") (role === "starter" ? starter_user_ids : substitute_user_ids).push(id);
      else (role === "starter" ? starter_guest_ids : substitute_guest_ids).push(id);
    }
    return { starter_user_ids, substitute_user_ids, starter_guest_ids, substitute_guest_ids };
  }

  const lineupPayload = getLineupPayload();
  const selectedStarterCount = lineupPayload.starter_user_ids.length + lineupPayload.starter_guest_ids.length;
  const teamSize = detail?.game.team_size ?? 1;
  const maxRosterSize = detail?.game.max_roster ?? teamSize + 2;
  const minAccounts = Math.floor(teamSize / 2) + 1;
  const accountStarters = lineupPayload.starter_user_ids.length;
  const missingIds = (selectedTeamDetail?.members ?? []).filter(
    (m) => lineupRoles[`user:${m.user_id}`] && !m.in_game_id,
  ).length;
  const selectedRosterCount = selectedStarterCount + lineupPayload.substitute_user_ids.length + lineupPayload.substitute_guest_ids.length;
  const lineupIsValid = !isTeamTournamentForLineup(detail) || (
    selectedStarterCount === (detail?.game.team_size ?? 0) && selectedRosterCount <= maxRosterSize && accountStarters >= minAccounts
  );

  async function handleRegister(e: FormEvent) {
    e.preventDefault();
    await runAction(async () => {
      const cleanedAnswers: Record<string, string> = {};
      for (const [k, v] of Object.entries(customAnswers)) {
        if (v.trim()) cleanedAnswers[k] = v.trim();
      }
      await apiFetch(`/api/tournaments/${tournamentId}/register`, {
        method: "POST",
        body: JSON.stringify({
          in_game_id: inGameId || null,
          team_id: selectedTeamId ? Number(selectedTeamId) : null,
          join_code: detail?.is_private ? joinCodeInput.trim() || null : null,
          custom_answers: Object.keys(cleanedAnswers).length > 0 ? cleanedAnswers : null,
          ...(isTeamTournamentForLineup(detail) ? lineupPayload : {}),
        }),
      });
      setJoinCodeInput("");
      setShowRegisterModal(false);
    }, "Berhasil mendaftar ke turnamen.");
  }

  async function handleAddStaff(e: FormEvent) {
    e.preventDefault();
    if (!staffUsername.trim()) return;
    await runAction(async () => {
      await apiFetch(`/api/tournaments/${tournamentId}/staff`, {
        method: "POST",
        body: JSON.stringify({
          username: staffUsername.trim(),
          staff_role: staffRoleInput,
        }),
      });
      setStaffUsername("");
    }, "Staf turnamen berhasil ditambahkan.");
  }

  async function handleCreateAnnouncement(e: FormEvent) {
    e.preventDefault();
    await runAction(async () => {
      await apiFetch(`/api/tournaments/${tournamentId}/announcements`, {
        method: "POST",
        body: JSON.stringify({
          title: annTitle.trim(),
          content: annContent.trim(),
          is_pinned: annPinned,
        }),
      });
      setAnnTitle("");
      setAnnContent("");
      setAnnPinned(true);
      setShowAnnForm(false);
    }, "Pengumuman turnamen dipublikasikan.");
  }

  async function handleRejectRegistration(e: FormEvent) {
    e.preventDefault();
    if (!rejectRegId) return;
    await runAction(async () => {
      await apiFetch(`/api/registrations/${rejectRegId}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason: rejectRegReason.trim() }),
      });
      setRejectRegId(null);
      setRejectRegReason("");
    }, "Pendaftaran ditolak.");
  }

  function openEditInfoModal() {
    if (!detail) return;
    setEditDescription(detail.description ?? "");
    setEditStartAt(toLocalDateTimeInput(detail.start_at));
    setEditRegCloseAt(toLocalDateTimeInput(detail.registration_close_at));
    setEditInfoError(null);
    setShowEditInfoModal(true);
  }

  async function handleSaveEditInfo(e: FormEvent) {
    e.preventDefault();
    if (!detail) return;
    setEditInfoError(null);
    const canEditSchedule = detail.status === "draft" || detail.status === "open";
    if (
      canEditSchedule &&
      editStartAt &&
      editRegCloseAt &&
      new Date(editRegCloseAt) > new Date(editStartAt)
    ) {
      setEditInfoError("Waktu tutup pendaftaran tidak boleh melewati jadwal mulai.");
      return;
    }
    const payload: Record<string, string | null> = {
      description: editDescription.trim() || null,
    };
    if (canEditSchedule) {
      payload.start_at = editStartAt ? new Date(editStartAt).toISOString() : null;
      payload.registration_close_at = editRegCloseAt
        ? new Date(editRegCloseAt).toISOString()
        : null;
    }
    setSavingEditInfo(true);
    try {
      await runAction(async () => {
        await apiFetch(`/api/tournaments/${tournamentId}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        setShowEditInfoModal(false);
      }, canEditSchedule ? "Info dan jadwal turnamen diperbarui." : "Deskripsi turnamen diperbarui.");
    } finally {
      setSavingEditInfo(false);
    }
  }

  function openMetaForm(m: MatchOut) {
    closeMatchForms();
    setMetaMatch(m);
    if (m.scheduled_at) {
      const dt = new Date(m.scheduled_at);
      const localIso = new Date(dt.getTime() - dt.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 16);
      setMetaScheduledAt(localIso);
    } else {
      setMetaScheduledAt("");
    }
  }

  async function handleSaveMeta(e: FormEvent) {
    e.preventDefault();
    if (!metaMatch) return;
    await runAction(async () => {
      await apiFetch(`/api/matches/${metaMatch.id}/meta`, {
        method: "PATCH",
        body: JSON.stringify({
          scheduled_at: metaScheduledAt ? new Date(metaScheduledAt).toISOString() : null,
          lobby_info: null,
        }),
      });
      setMetaMatch(null);
    }, `Jadwal Match #${metaMatch.id} diperbarui.`);
  }

  function handleCopyShareLink() {
    if (typeof window === "undefined" || !navigator.clipboard) return;
    void navigator.clipboard.writeText(window.location.href).then(() => {
      setMessage("Link turnamen berhasil disalin ke clipboard.");
    });
  }

  function closeMatchForms() {
    setReportMatchId(null);
    setRejectMatchId(null);
    setBrMatch(null);
    setMetaMatch(null);
  }

  function openReportForm(matchId: number) {
    closeMatchForms();
    setScoreMode("report");
    setScoreP1(0);
    setScoreP2(0);
    setEvidenceImages([]);
    setCorrectionReason("");
    setReportMatchId(matchId);
  }

  function openCorrectForm(m: MatchOut) {
    closeMatchForms();
    setScoreMode("correct");
    setScoreP1(m.score_p1 ?? 0);
    setScoreP2(m.score_p2 ?? 0);
    setEvidenceImages([]);
    setCorrectionReason("");
    setReportMatchId(m.id);
  }

  function handleEvidenceFilesChange(files: FileList | null) {
    if (!files || files.length === 0) return;
    const validFiles = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (validFiles.length === 0) {
      setError("Pilih file gambar (PNG, JPG, WEBP, atau GIF).");
      return;
    }
    const oversized = validFiles.find((f) => f.size > 5 * 1024 * 1024);
    if (oversized) {
      setError(`Ukuran gambar "${oversized.name}" melebihi batas 5 MB.`);
      return;
    }
    void Promise.all(
      validFiles.map(
        (file) =>
          new Promise<{ filename: string; content_type: string; data_base64: string }>(
            (resolve, reject) => {
              const reader = new FileReader();
              reader.onload = () =>
                resolve({
                  filename: file.name,
                  content_type: file.type || "image/png",
                  data_base64: String(reader.result || ""),
                });
              reader.onerror = () => reject(new Error(`Gagal membaca ${file.name}`));
              reader.readAsDataURL(file);
            }
          )
      )
    )
      .then((loaded) => {
        setEvidenceImages((prev) => [...prev, ...loaded].slice(0, 10));
      })
      .catch(() => setError("Gagal membaca file gambar bukti."));
  }

  function openRejectForm(matchId: number) {
    closeMatchForms();
    setRejectReason("");
    setRejectMatchId(matchId);
  }

  function openBattleRoyaleForm(m: MatchOut) {
    closeMatchForms();
    const isTeam = detail?.game.participant_type === "team";
    const activeRegs = registrations.filter((r) => r.is_active !== false);
    const existingMap = new Map(
      (m.br_standings ?? []).map((s) => [s.participant_id, s])
    );
    const rows: BrFormRow[] = activeRegs.map((r, idx) => {
      const pid = (isTeam ? r.team_id : r.user_id) ?? r.id;
      const existing = existingMap.get(pid);
      return {
        participant_id: pid,
        name: r.participant_name || `${isTeam ? "Team" : "Player"} #${pid}`,
        placement: existing ? existing.placement : idx + 1,
        kills: existing ? existing.kills : 0,
      };
    });
    setBrRows(rows);
    setBrReason("");
    setBrMatch(m);
  }

  async function handleReportOrCorrect(e: FormEvent) {
    e.preventDefault();
    if (!reportMatchId) return;
    const isCorrection = scoreMode === "correct";
    if (!isCorrection && !isMatchOfficial && evidenceImages.length === 0) {
      setError("Wajib unggah minimal 1 gambar bukti sebelum mengirim laporan skor.");
      return;
    }
    if (isMatchOfficial && !isCorrection && Number(scoreP1) === Number(scoreP2)) {
      setError("Pilih salah satu pemenang terlebih dahulu.");
      return;
    }
    await runAction(
      async () => {
        let uploadedUrls: string[] = [];
        if (evidenceImages.length > 0) {
          const uploadRes = await apiFetch<{ evidence_urls: string[] }>(
            `/api/matches/${reportMatchId}/evidence`,
            {
              method: "POST",
              body: JSON.stringify({ images: evidenceImages }),
            }
          );
          uploadedUrls = uploadRes.evidence_urls;
        }
        if (isCorrection) {
          await apiFetch(`/api/matches/${reportMatchId}/score`, {
            method: "PATCH",
            body: JSON.stringify({
              score_p1: Number(scoreP1),
              score_p2: Number(scoreP2),
              reason: correctionReason.trim(),
              evidence_url: uploadedUrls[0] ?? null,
              evidence_urls: uploadedUrls.length > 0 ? uploadedUrls : null,
            }),
          });
        } else {
          await apiFetch(`/api/matches/${reportMatchId}/result`, {
            method: "POST",
            body: JSON.stringify({
              score_p1: Number(scoreP1),
              score_p2: Number(scoreP2),
              evidence_url: uploadedUrls[0] ?? null,
              evidence_urls: uploadedUrls.length > 0 ? uploadedUrls : null,
            }),
          });
        }
        setReportMatchId(null);
        setEvidenceImages([]);
        setCorrectionReason("");
      },
      isCorrection
        ? "Skor berhasil dikoreksi & dicatat di audit log."
        : "Hasil pertandingan dilaporkan."
    );
  }

  async function handleRejectSubmit(e: FormEvent) {
    e.preventDefault();
    if (!rejectMatchId) return;
    await runAction(async () => {
      await apiFetch(`/api/matches/${rejectMatchId}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason: rejectReason.trim() }),
      });
      setRejectMatchId(null);
      setRejectReason("");
    }, `Laporan Match #${rejectMatchId} ditolak dan dikembalikan ke pending.`);
  }

  async function handleBattleRoyaleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!brMatch) return;
    const isCorrection = brMatch.status === "verified";
    await runAction(
      async () => {
        const entries = brRows.map((row) => ({
          participant_id: row.participant_id,
          placement: Number(row.placement),
          kills: Number(row.kills),
        }));
        await apiFetch(`/api/matches/${brMatch.id}/placements`, {
          method: isCorrection ? "PATCH" : "POST",
          body: JSON.stringify(
            isCorrection ? { entries, reason: brReason.trim() } : { entries }
          ),
        });
        setBrMatch(null);
        setBrReason("");
      },
      isCorrection
        ? `Placements Ronde ${brMatch.round_number} berhasil dikoreksi.`
        : `Placements Ronde ${brMatch.round_number} berhasil disimpan.`
    );
  }

  async function handleEvaluateRegistration(registrationId: number) {
    setError(null);
    setAiResult(null);
    try {
      const res = await apiFetch<EvaluationResult>(
        `/api/registrations/${registrationId}/evaluate`,
        { method: "POST" }
      );
      setAiResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "AI Evaluator gagal dijalankan.");
    }
  }

  function handleExport(fmt: "csv" | "json") {
    const token = getStoredToken();
    const url = `${getPublicApiUrl()}/api/tournaments/${tournamentId}/leaderboard/export?format=${fmt}`;
    fetch(url, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.blob();
      })
      .then((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `leaderboard-t${tournamentId}.${fmt}`;
        a.click();
      })
      .catch(() => setError("Gagal mengekspor leaderboard."));
  }

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="surface-panel h-32 animate-pulse" />
        <div className="surface-panel h-64 animate-pulse" />
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="surface-panel p-6 text-sm text-[#FF858F]">
        Turnamen tidak ditemukan.
      </div>
    );
  }

  const slotPercent = Math.min(
    100,
    Math.round((detail.participants / Math.max(detail.max_participants, 1)) * 100)
  );
  const isTeamTournament = detail.game.participant_type === "team";

  const isOfficial = isMatchOfficial;
  const myRegistration = user
    ? registrations.find(
        (r) => r.user_id === user.id || (r.team_id != null && myTeamIds.includes(r.team_id))
      )
    : undefined;
  const approval = myRegistration?.approval_status ?? "approved";
  const visibleRegistrations = isMatchOfficial
    ? registrations
    : registrations.filter((r) => (r.approval_status ?? "approved") === "approved");
  const tabs: Array<{ id: TabId; label: string; count?: number }> = [
    { id: "info", label: "Ringkasan" },
    { id: "peserta", label: "Peserta", count: visibleRegistrations.length },
    { id: "bracket", label: "Bracket", count: matches.length },
    { id: "klasemen", label: "Klasemen" },
    ...(isCoOrganizerOrHigher ? [{ id: "kelola" as const, label: "Kelola" }] : []),
  ];

  // satu tombol utama sesuai status peserta
  let primary: { label: string; tab?: TabId; openRegister?: boolean; cancelRegister?: boolean } | null = null;
  if (isOfficial) {
    primary = null;
  } else if (myRegistration?.team_id != null && !myTeams.some((t) => t.id === myRegistration.team_id)) {
    // anggota biasa: pendaftaran dilakukan kapten
    primary = detail.status === "ongoing" ? null : { label: "Tim sudah terdaftar" };
  } else if (myRegistration) {
    if (approval === "pending") primary = { label: "Menunggu persetujuan" };
    else if (approval === "waitlisted") primary = { label: "Masuk daftar tunggu" };
    else if (approval === "rejected")
      primary = detail.status === "open" ? { label: "Daftar ulang", openRegister: true } : { label: "Pendaftaran ditolak" };
    else if (detail.status === "ongoing") primary = null;
    else if (detail.status === "open") primary = { label: "Batal Daftar", cancelRegister: true };
  } else if (detail.status === "open") {
    primary = { label: "Daftar", openRegister: true };
  }

  return (
    <div className="space-y-6">
      <div>
        <Link
          href="/tournaments"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Kembali ke Turnamen
        </Link>
      </div>

      {/* Header Card */}
      <div className="surface-panel relative overflow-hidden p-6">
        {detail.status === "ongoing" ? (
          <div
            aria-hidden="true"
            className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-[#FF4655]/70 to-transparent"
          />
        ) : null}

        <div className="relative flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
          <div className="flex min-w-0 items-start gap-3 sm:gap-4">
            <span className="shrink-0 sm:hidden">
              <GameBadge name={detail.game.name} size="md" />
            </span>
            <span className="hidden shrink-0 sm:inline-flex">
              <GameBadge name={detail.game.name} size="lg" />
            </span>
            <div className="min-w-0 flex-1 space-y-1 sm:space-y-1.5">
              <div className="flex flex-wrap items-center gap-1.5 pr-10 sm:gap-2.5 sm:pr-0">
                <h1 className="text-base font-semibold leading-tight tracking-tight text-[#F4F6F8] sm:text-2xl sm:leading-snug">
                  {detail.name}
                </h1>
                <span className="hidden sm:inline-flex">
                  <StatusBadge status={detail.status} />
                </span>
                {detail.is_private ? (
                  <span className="inline-flex items-center gap-1 rounded border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-[#FDE68A]">
                    <Lock className="h-3 w-3" />
                    Privat
                  </span>
                ) : null}
                {detail.my_staff_role ? (
                  <span className="rounded border border-[#60A5FA]/30 bg-[#60A5FA]/10 px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#BFDBFE]">
                    Staf: {detail.my_staff_role}
                  </span>
                ) : null}
              </div>
              {detail.is_private && detail.join_code ? (
                <div className="inline-flex items-center gap-1.5 rounded border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-2 py-0.5 font-mono text-[11px] text-[#FDE68A]">
                  <span>Join Code:</span>
                  <strong className="tracking-wider">{detail.join_code}</strong>
                  <button
                    type="button"
                    aria-label="Salin join code"
                    onClick={() => {
                      if (typeof navigator !== "undefined" && navigator.clipboard) {
                        void navigator.clipboard.writeText(detail.join_code!).then(() => {
                          setMessage("Join code turnamen disalin.");
                        });
                      }
                    }}
                    className="ml-1 hover:text-white"
                  >
                    <Copy className="h-3 w-3" />
                  </button>
                </div>
              ) : null}
              <div className="flex flex-nowrap items-center gap-2 overflow-hidden whitespace-nowrap text-[11px] text-[#9A9FA8] sm:text-xs">
                <span className="shrink-0 sm:hidden">
                  <StatusBadge status={detail.status} />
                </span>
                {detail.organizer_name ? (
                  <span className="hidden truncate sm:inline">
                    Oleh{" "}
                    <Link
                      href={`/profile/${detail.organizer_id}`}
                      className="font-semibold text-[#F4F6F8] hover:underline"
                    >
                      {detail.organizer_name}
                    </Link>
                  </span>
                ) : null}
                {detail.organizer_name ? (
                  <span className="hidden text-[#636A75] sm:inline">·</span>
                ) : null}
                <span className="min-w-0 truncate">
                  {detail.game.name}
                  <span className="hidden sm:inline">
                    <span className="mx-1.5 text-[#636A75]">·</span>
                    <span className="font-mono">{formatTournamentFormat(detail.format)}</span>
                  </span>
                </span>
              </div>
              <div className="truncate font-mono text-[11px] text-[#9A9FA8] sm:hidden">
                {formatTournamentFormat(detail.format)}
              </div>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              title="Salin Link"
              aria-label="Salin Link"
              onClick={handleCopyShareLink}
              className="btn-secondary absolute right-0 top-0 inline-flex h-8 w-8 items-center justify-center rounded-full p-0 text-xs sm:static sm:w-auto sm:rounded-md sm:px-3"
            >
              <Link2 className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Salin Link</span>
            </button>
            {primary ? (
              <button
                type="button"
                disabled={!primary.tab && !primary.openRegister && !primary.cancelRegister}
                onClick={() => {
                  if (primary?.cancelRegister) {
                    setConfirm({
                      title: "Batalkan pendaftaran?",
                      body: "Slot dilepas dan bisa diambil peserta lain.",
                      action: "Batalkan pendaftaran",
                      run: () =>
                        void runAction(() => {
                          const qs = myRegistration?.team_id ? `?team_id=${myRegistration.team_id}` : "";
                          return apiFetch(`/api/tournaments/${tournamentId}/register${qs}`, {
                            method: "DELETE",
                          });
                        }, "Pendaftaran dibatalkan."),
                    });
                  } else if (primary?.openRegister) setShowRegisterModal(true);
                  else if (primary?.tab) setActiveTab(primary.tab);
                }}
                className={
                  primary.cancelRegister
                    ? "btn-secondary h-8 w-full px-4 text-xs text-[#FF858F] hover:border-[#FF4655]/40 sm:w-auto"
                    : "btn-primary h-8 w-full px-4 text-xs disabled:opacity-60 sm:w-auto"
                }
              >
                {primary.label}
              </button>
            ) : null}
          </div>
        </div>

        {/* Participant Slot Bar */}
        <div className="mt-3.5 space-y-1.5 sm:mt-5">
          <div className="flex items-center justify-between font-mono text-[11px] text-[#636A75]">
            <span>Peserta Terdaftar</span>
            <span className="tabular-nums text-[#9A9FA8]">
              {detail.participants} / {detail.max_participants} slot ({slotPercent}%)
            </span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                detail.status === "ongoing" ? "bg-[#FF4655]" : "bg-[#F4F6F8]"
              }`}
              style={{ width: `${slotPercent}%` }}
            />
          </div>
        </div>
      </div>

      {/* Toast notifications (pojok kanan, hilang otomatis 3 detik) */}
      <div className="pointer-events-none fixed right-4 top-20 z-[100] flex w-[min(22rem,calc(100vw-2rem))] flex-col gap-2">
        <Toast type="success" message={message} onClose={setMessage} />
        <Toast type="error" message={error} onClose={setError} />
      </div>

      {/* Pinned Announcements (E3) */}
      {(announcements.length > 0 || isCoOrganizerOrHigher) ? (
        <div className="surface-panel space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-wider text-[#FDE68A]">
              <Megaphone className="h-3.5 w-3.5" />
              Pengumuman Panitia ({announcements.length})
            </div>
            {isCoOrganizerOrHigher ? (
              <button
                type="button"
                onClick={() => setShowAnnForm((v) => !v)}
                className="btn-secondary px-2.5 py-1 text-[11px]"
              >
                {showAnnForm ? "Tutup Form" : "+ Buat Pengumuman"}
              </button>
            ) : null}
          </div>
          {showAnnForm && isCoOrganizerOrHigher ? (
            <form
              onSubmit={handleCreateAnnouncement}
              className="space-y-2 rounded-md border border-white/[0.08] bg-[#07080A] p-3"
            >
              <input
                type="text"
                required
                minLength={3}
                maxLength={120}
                value={annTitle}
                onChange={(e) => setAnnTitle(e.target.value)}
                placeholder="Judul pengumuman"
                className="input-field py-1.5 text-xs"
              />
              <textarea
                required
                rows={2}
                maxLength={2000}
                value={annContent}
                onChange={(e) => setAnnContent(e.target.value)}
                placeholder="Isi pengumuman penting untuk peserta..."
                className="input-field py-1.5 text-xs"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="flex items-center gap-1.5 text-xs text-[#9A9FA8]">
                  <input
                    type="checkbox"
                    checked={annPinned}
                    onChange={(e) => setAnnPinned(e.target.checked)}
                  />
                  Pin di atas
                </label>
                <button type="submit" className="btn-primary px-3 py-1 text-xs">
                  Publikasikan
                </button>
              </div>
            </form>
          ) : null}
          {announcements.length > 0 ? (
            <div className="space-y-2">
              {announcements.map((a) => (
                <div
                  key={a.id}
                  className={`flex items-start justify-between gap-3 rounded-md border px-3.5 py-2.5 text-xs ${
                    a.is_pinned
                      ? "border-[#FBBF24]/30 bg-[#FBBF24]/[0.06]"
                      : "border-white/[0.07] bg-white/[0.02]"
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 font-semibold text-[#F4F6F8]">
                      {a.is_pinned ? (
                        <span className="font-mono text-[9px] uppercase text-[#FDE68A]">
                          PIN
                        </span>
                      ) : null}
                      <span>{a.title}</span>
                    </div>
                    <p className="mt-0.5 whitespace-pre-line text-[#CBD2DC]">{a.content}</p>
                    <div className="mt-1 font-mono text-[10px] text-[#636A75]">
                      oleh @{a.author_username}
                    </div>
                  </div>
                  {isCoOrganizerOrHigher ? (
                    <button
                      type="button"
                      aria-label="Hapus pengumuman"
                      onClick={() =>
                        void runAction(
                          () =>
                            apiFetch(`/api/tournaments/${tournamentId}/announcements/${a.id}`, {
                              method: "DELETE",
                            }),
                          "Pengumuman dihapus."
                        )
                      }
                      className="shrink-0 text-[#636A75] hover:text-[#FF4655]"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Hairline Tab Bar */}
      <div className="flex gap-1 overflow-x-auto border-b border-white/[0.08]">
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`relative inline-flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm font-medium transition-colors ${
                active ? "text-[#F4F6F8]" : "text-[#636A75] hover:text-[#9A9FA8]"
              }`}
            >
              <span>{tab.label}</span>
              {typeof tab.count === "number" ? (
                <span className="rounded bg-white/[0.05] px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-[#9A9FA8]">
                  {tab.count}
                </span>
              ) : null}
              {active ? (
                <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[#F4F6F8]" />
              ) : null}
            </button>
          );
        })}
      </div>

      {/* Tab 1: Bracket & Match */}
      {activeTab === "bracket" ? (
        <div className="space-y-4">
          {matches.length > 0 ? (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() =>
                  exportBracketToPng({
                    tournamentName: detail.name,
                    format: detail.format,
                    matches,
                    isTeamTournament,
                  })
                }
                className="btn-secondary px-3.5 py-1.5 text-xs"
              >
                <Download className="h-3.5 w-3.5" />
                Download Bracket
              </button>
            </div>
          ) : null}
          <BracketTree
            matches={matches}
            format={detail.format}
            isTeamTournament={isTeamTournament}
            tournamentStatus={detail.status}
            canInteract={Boolean(user)}
            isOrganizerOrAdmin={isCoOrganizerOrHigher}
            isMatchOfficial={isMatchOfficial}
            canCorrectScore={isMatchOfficial}
            currentUserId={user?.id ?? null}
            myTeamIds={myTeamIds}
            onSelectReport={openReportForm}
            onSelectCorrect={openCorrectForm}
            onEditMeta={openMetaForm}
            onConfirm={(id) =>
              void runAction(
                () => apiFetch(`/api/matches/${id}/confirm`, { method: "POST" }),
                `Laporan Match #${id} dikonfirmasi.`
              )
            }
            onVerify={(id) =>
              void runAction(
                () => apiFetch(`/api/matches/${id}/verify`, { method: "POST" }),
                `Match #${id} diverifikasi.`
              )
            }
            onReject={openRejectForm}
            onSelectBattleRoyale={openBattleRoyaleForm}
            onSelectTeam={(teamId) => setSelectedTeamModalId(teamId)}
            onViewEvidence={(m) => setEvidenceModalMatch(m)}
          />

          {/* Match Meta (Schedule) Modal Popup */}
          {metaMatch ? (
            <ModalPortal onClose={() => setMetaMatch(null)}>
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Atur Jadwal & Lobby"
              className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
              onMouseDown={(e) => e.target === e.currentTarget && setMetaMatch(null)}
            >
              <form
                onSubmit={handleSaveMeta}
                className="card-elevated relative max-h-[85vh] w-full max-w-xl space-y-4 overflow-y-auto"
              >
                <div className="flex items-center justify-between border-b border-white/[0.07] pb-3">
                  <h3 className="text-sm font-semibold text-[#F4F6F8]">
                    Atur Jadwal Match{" "}
                    <span className="font-mono text-[#9A9FA8]">#{metaMatch.id}</span>
                  </h3>
                  <button
                    type="button"
                    onClick={() => setMetaMatch(null)}
                    aria-label="Tutup popup jadwal"
                    className="rounded-md p-1 text-[#9A9FA8] transition-colors hover:bg-white/10 hover:text-white"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[#9A9FA8]">Jadwal Pertandingan</label>
                  <input
                    type="datetime-local"
                    value={metaScheduledAt}
                    onChange={(e) => setMetaScheduledAt(e.target.value)}
                    className="input-field font-mono text-xs"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setMetaMatch(null)}
                    className="btn-secondary text-xs"
                  >
                    Batal
                  </button>
                  <button type="submit" className="btn-primary text-xs">
                    Simpan Jadwal
                  </button>
                </div>
              </form>
            </div>
            </ModalPortal>
          ) : null}

          {/* Report / Correct Score Modal Popup */}
          {reportMatchId ? (() => {
            const targetMatch = matches.find((m) => m.id === reportMatchId) ?? null;
            const label1 =
              targetMatch?.team1_name || targetMatch?.player1_name || "Tim 1";
            const label2 =
              targetMatch?.team2_name || targetMatch?.player2_name || "Tim 2";
            const isOfficialQuickVerify = isMatchOfficial && scoreMode === "report";
            const picked1 = scoreP1 > scoreP2;
            const picked2 = scoreP2 > scoreP1;
            return (
            <ModalPortal onClose={() => setReportMatchId(null)}>
            <div
              role="dialog"
              aria-modal="true"
              aria-label={
                scoreMode === "correct"
                  ? "Koreksi Skor Match"
                  : isOfficialQuickVerify
                    ? "Verifikasi Pemenang"
                    : "Laporkan Skor Match"
              }
              className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
              onMouseDown={(e) => e.target === e.currentTarget && setReportMatchId(null)}
            >
              <form
                onSubmit={handleReportOrCorrect}
                className="card-elevated relative max-h-[85vh] w-full max-w-md space-y-4 overflow-y-auto"
              >
                <div className="flex items-center justify-between border-b border-white/[0.07] pb-3">
                  <h3 className="text-sm font-semibold text-[#F4F6F8]">
                    {scoreMode === "correct"
                      ? "Koreksi Skor Match"
                      : isOfficialQuickVerify
                        ? "Pilih Pemenang Match"
                        : "Laporkan Skor Match"}{" "}
                    <span className="font-mono text-[#9A9FA8]">#{reportMatchId}</span>
                  </h3>
                  <button
                    type="button"
                    onClick={() => setReportMatchId(null)}
                    aria-label="Tutup popup skor"
                    className="rounded-md p-1 text-[#9A9FA8] transition-colors hover:bg-white/10 hover:text-white"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
                {isOfficialQuickVerify ? (
                  <div className="space-y-4">
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-xs text-[#9A9FA8]">Skor {label1}</label>
                        <input
                          type="number"
                          min={0}
                          max={999}
                          value={scoreP1}
                          onChange={(e) => setScoreP1(Number(e.target.value))}
                          className="input-field font-mono tabular-nums"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-xs text-[#9A9FA8]">Skor {label2}</label>
                        <input
                          type="number"
                          min={0}
                          max={999}
                          value={scoreP2}
                          onChange={(e) => setScoreP2(Number(e.target.value))}
                          className="input-field font-mono tabular-nums"
                        />
                      </div>
                    </div>
                    <div className="space-y-2 border-t border-white/[0.07] pt-3">
                      <p className="text-xs text-[#9A9FA8]">
                        Verifikasi Pemenang (pilih salah satu tim)
                      </p>
                      <div className="grid gap-2.5 sm:grid-cols-2">
                        <button
                          type="button"
                          onClick={() => {
                            if (scoreP1 <= scoreP2) {
                              setScoreP1(Math.max(scoreP1, scoreP2 + 1, 1));
                            }
                          }}
                          className={`rounded-lg border px-4 py-3 text-center text-sm font-semibold transition-colors ${
                            picked1
                              ? "border-[#F97316] bg-[#F97316]/20 text-white"
                              : "border-white/[0.12] bg-white/[0.03] text-[#E2E8F0] hover:border-white/[0.25] hover:bg-white/[0.06]"
                          }`}
                        >
                          {label1}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (scoreP2 <= scoreP1) {
                              setScoreP2(Math.max(scoreP2, scoreP1 + 1, 1));
                            }
                          }}
                          className={`rounded-lg border px-4 py-3 text-center text-sm font-semibold transition-colors ${
                            picked2
                              ? "border-[#F97316] bg-[#F97316]/20 text-white"
                              : "border-white/[0.12] bg-white/[0.03] text-[#E2E8F0] hover:border-white/[0.25] hover:bg-white/[0.06]"
                          }`}
                        >
                          {label2}
                        </button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-xs text-[#9A9FA8]">Skor {label1}</label>
                      <input
                        type="number"
                        min={0}
                        max={999}
                        value={scoreP1}
                        onChange={(e) => setScoreP1(Number(e.target.value))}
                        className="input-field font-mono tabular-nums"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs text-[#9A9FA8]">Skor {label2}</label>
                      <input
                        type="number"
                        min={0}
                        max={999}
                        value={scoreP2}
                        onChange={(e) => setScoreP2(Number(e.target.value))}
                        className="input-field font-mono tabular-nums"
                      />
                    </div>
                  </div>
                )}
              {scoreMode === "report" && !isOfficialQuickVerify ? (
                <div className="space-y-2">
                  <label className="block text-xs text-[#9A9FA8]">
                    Bukti (wajib minimal 1 gambar, bisa lebih dari 1)
                  </label>
                  <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-white/[0.18] bg-white/[0.025] px-4 py-3 text-xs text-[#CBD2DC] transition-colors hover:border-white/[0.35] hover:bg-white/[0.05]">
                    <Upload className="h-4 w-4 text-[#9A9FA8]" />
                    <span>
                      {evidenceImages.length > 0
                        ? `Tambah gambar bukti (${evidenceImages.length}/10 dipilih)`
                        : "Pilih gambar bukti (PNG, JPG, WEBP, GIF — maks. 5 MB/file)"}
                    </span>
                    <input
                      type="file"
                      accept="image/*"
                      multiple
                      className="sr-only"
                      onChange={(e) => {
                        handleEvidenceFilesChange(e.target.files);
                        e.target.value = "";
                      }}
                    />
                  </label>
                  {evidenceImages.length > 0 ? (
                    <div className="grid grid-cols-3 gap-2 sm:grid-cols-5">
                      {evidenceImages.map((img, idx) => (
                        <div
                          key={`${img.filename}-${idx}`}
                          className="group relative overflow-hidden rounded-md border border-white/[0.12] bg-black/40"
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={img.data_base64}
                            alt={`Bukti ${idx + 1}: ${img.filename}`}
                            className="h-20 w-full object-cover"
                          />
                          <button
                            type="button"
                            onClick={() =>
                              setEvidenceImages((prev) => prev.filter((_, i) => i !== idx))
                            }
                            aria-label={`Hapus bukti ${img.filename}`}
                            className="absolute right-1 top-1 rounded-full bg-black/75 p-1 text-white opacity-80 transition-opacity hover:opacity-100"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[11px] text-[#FF858F]">
                      Wajib unggah minimal 1 gambar bukti untuk mengirim laporan skor.
                    </p>
                  )}
                </div>
              ) : null}
              {scoreMode === "correct" ? (
                <div>
                  <label className="mb-1 block text-xs text-[#9A9FA8]">
                    Alasan Koreksi (wajib 5-300 karakter)
                  </label>
                  <input
                    type="text"
                    required
                    minLength={5}
                    maxLength={300}
                    value={correctionReason}
                    onChange={(e) => setCorrectionReason(e.target.value)}
                    className="input-field"
                    placeholder="Contoh: Revisi bukti screenshot ronde 3"
                  />
                </div>
              ) : null}
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setReportMatchId(null)}
                  className="btn-secondary text-xs"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  disabled={
                    isOfficialQuickVerify
                      ? scoreP1 === scoreP2
                      : scoreMode === "report" && evidenceImages.length === 0
                  }
                  className="btn-primary text-xs disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {scoreMode === "correct"
                    ? "Simpan Koreksi Skor"
                    : isOfficialQuickVerify
                      ? "Submit Score"
                      : "Kirim Laporan Skor"}
                </button>
              </div>
              </form>
            </div>
            </ModalPortal>
            );
          })() : null}

          {/* Reject Report Form */}
          {rejectMatchId ? (
            <form onSubmit={handleRejectSubmit} className="card-elevated space-y-4">
              <div className="flex items-center justify-between border-b border-white/[0.07] pb-3">
                <h3 className="text-sm font-semibold text-[#FF858F]">
                  Tolak Laporan Match <span className="font-mono">#{rejectMatchId}</span>
                </h3>
                <button
                  type="button"
                  onClick={() => setRejectMatchId(null)}
                  className="text-xs text-[#9A9FA8] hover:text-[#F4F6F8]"
                >
                  Tutup
                </button>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[#9A9FA8]">
                  Alasan Penolakan (wajib 5-300 karakter)
                </label>
                <input
                  type="text"
                  required
                  minLength={5}
                  maxLength={300}
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className="input-field"
                  placeholder="Contoh: Bukti screenshot tidak sesuai skor"
                />
              </div>
              <button type="submit" className="btn-crimson text-xs">
                Tolak &amp; Kembalikan ke Pending
              </button>
            </form>
          ) : null}

          {/* Battle Royale Placements Form */}
          {brMatch ? (
            <form onSubmit={handleBattleRoyaleSubmit} className="card-elevated space-y-4">
              <div className="flex items-center justify-between border-b border-white/[0.07] pb-3">
                <h3 className="text-sm font-semibold text-[#F4F6F8]">
                  {brMatch.status === "verified" ? "Koreksi Placements" : "Input Placements"}{" "}
                  <span className="font-mono text-[#9A9FA8]">Ronde {brMatch.round_number}</span>
                </h3>
                <button
                  type="button"
                  onClick={() => setBrMatch(null)}
                  className="text-xs text-[#9A9FA8] hover:text-[#F4F6F8]"
                >
                  Tutup
                </button>
              </div>
              {brRows.length === 0 ? (
                <p className="text-xs text-[#9A9FA8]">Tidak ada peserta aktif untuk ronde ini.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs tabular-nums">
                    <thead className="border-b border-white/[0.08] font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                      <tr>
                        <th className="py-2 pr-3">Peserta / Tim</th>
                        <th className="w-32 py-2 pr-3">Placement</th>
                        <th className="w-32 py-2">Kills</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.05]">
                      {brRows.map((row, idx) => (
                        <tr key={row.participant_id}>
                          <td className="py-2 pr-3 font-medium text-[#F4F6F8]">{row.name}</td>
                          <td className="py-2 pr-3">
                            <input
                              type="number"
                              required
                              min={1}
                              max={100}
                              value={row.placement}
                              onChange={(e) => {
                                const val = Number(e.target.value);
                                setBrRows((prev) =>
                                  prev.map((r, i) => (i === idx ? { ...r, placement: val } : r))
                                );
                              }}
                              className="input-field py-1 font-mono"
                            />
                          </td>
                          <td className="py-2">
                            <input
                              type="number"
                              required
                              min={0}
                              max={100}
                              value={row.kills}
                              onChange={(e) => {
                                const val = Number(e.target.value);
                                setBrRows((prev) =>
                                  prev.map((r, i) => (i === idx ? { ...r, kills: val } : r))
                                );
                              }}
                              className="input-field py-1 font-mono"
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {brMatch.status === "verified" ? (
                <div>
                  <label className="mb-1 block text-xs text-[#9A9FA8]">
                    Alasan Koreksi Placements (wajib 5-300 karakter)
                  </label>
                  <input
                    type="text"
                    required
                    minLength={5}
                    maxLength={300}
                    value={brReason}
                    onChange={(e) => setBrReason(e.target.value)}
                    className="input-field"
                    placeholder="Contoh: Koreksi jumlah eliminasi berdasarkan rekaman"
                  />
                </div>
              ) : null}
              <button type="submit" disabled={brRows.length < 2} className="btn-primary text-xs">
                {brMatch.status === "verified" ? "Simpan Koreksi Ronde" : "Simpan Hasil Ronde"}
              </button>
            </form>
          ) : null}
        </div>
      ) : null}

      {/* AI Evaluator Result Modal Popup */}
      {aiResult ? (
        <ModalPortal onClose={() => setAiResult(null)}>
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Hasil AI Evaluator"
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          onMouseDown={(e) => e.target === e.currentTarget && setAiResult(null)}
        >
          <div className="card-elevated relative w-full max-w-xl space-y-4">
            <div className="flex items-center justify-between border-b border-white/[0.07] pb-3">
              <div className="flex items-center gap-2.5">
                <h3 className="font-mono text-xs font-semibold uppercase tracking-wider text-[#F4F6F8]">
                  Hasil AI Evaluator
                </h3>
                <span className="badge font-mono text-[10px]">
                  {aiResult.kind} #{aiResult.subject_id}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setAiResult(null)}
                aria-label="Tutup hasil AI Evaluator"
                className="rounded-md p-1 text-[#9A9FA8] transition-colors hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="grid gap-4 sm:grid-cols-4">
              <div className="flex flex-col items-start justify-center rounded-md border border-white/[0.07] bg-[#07080A] px-4 py-3">
                <span className="font-mono text-[10px] uppercase text-[#636A75]">Grade</span>
                <span
                  className={`mt-1 inline-flex rounded border px-2.5 py-0.5 font-mono text-lg font-bold ${
                    GRADE_STYLE[aiResult.grade] || "border-white/[0.14] text-[#F4F6F8]"
                  }`}
                >
                  {aiResult.grade}
                </span>
              </div>
              <div className="rounded-md border border-white/[0.07] bg-[#07080A] px-4 py-3 sm:col-span-2">
                <div className="flex items-center justify-between font-mono text-[10px] uppercase text-[#636A75]">
                  <span>Similarity Score</span>
                  <span className="text-[#F4F6F8]">
                    {Math.round(aiResult.similarity_score * 100)}%
                  </span>
                </div>
                <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                  <div
                    className="h-full rounded-full bg-[#34D399]"
                    style={{
                      width: `${Math.min(100, Math.max(0, Math.round(aiResult.similarity_score * 100)))}%`,
                    }}
                  />
                </div>
              </div>
              <div className="rounded-md border border-white/[0.07] bg-[#07080A] px-4 py-3 font-mono text-xs">
                <div className="text-[10px] uppercase text-[#636A75]">Sumber</div>
                <div className="mt-1 font-semibold text-[#F4F6F8]">
                  {aiResult.source === "fallback" ? "Fallback Rule" : "AI Primary"}
                </div>
                <div className="mt-0.5 text-[10px] text-[#636A75]">
                  {aiResult.attempts} percobaan
                </div>
              </div>
            </div>
            <div className="rounded-md border border-white/[0.07] bg-[#07080A] px-4 py-3 text-xs leading-relaxed text-[#D4D8DF]">
              {aiResult.notes}
            </div>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setAiResult(null)}
                className="btn-secondary px-4 py-1.5 text-xs"
              >
                Tutup
              </button>
            </div>
          </div>
        </div>
        </ModalPortal>
      ) : null}

      {/* Tab 2: Standings */}
      {activeTab === "klasemen" ? (
        <div className="space-y-3">
          {leaderboard.length === 0 ? (
            <div className="surface-panel p-8 text-center text-sm text-[#636A75]">
              Belum ada skor terverifikasi untuk klasemen.
            </div>
          ) : (
            <div className="surface-panel overflow-hidden">
              <table className="w-full text-left text-sm tabular-nums">
                <thead className="border-b border-white/[0.07] bg-white/[0.015] font-mono text-[11px] uppercase tracking-wider text-[#636A75]">
                  <tr>
                    <th className="px-4 py-3">Rank</th>
                    <th className="px-4 py-3">Peserta</th>
                    <th className="px-4 py-3">Main</th>
                    <th className="px-4 py-3">W - D - L</th>
                    <th className="px-4 py-3 text-right">Points</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {leaderboard.map((row) => (
                    <tr key={row.participant_id} className="hover:bg-white/[0.025]">
                      <td
                        className={`px-4 py-3 font-mono font-semibold ${
                          row.rank === 1
                            ? "border-l-2 border-l-[#FBBF24] text-[#FBBF24]"
                            : row.rank === 2
                              ? "border-l-2 border-l-[#CBD5E1] text-[#E2E8F0]"
                              : row.rank === 3
                                ? "border-l-2 border-l-[#D97706] text-[#F59E0B]"
                                : "text-[#636A75]"
                        }`}
                      >
                        #{row.rank}
                      </td>
                      <td className="px-4 py-3 font-medium text-[#F4F6F8]">
                        {row.team_id != null ? (
                          <button
                            type="button"
                            onClick={() => setSelectedTeamModalId(row.team_id!)}
                            className="text-left transition-colors hover:text-white hover:underline focus:outline-none focus:underline"
                          >
                            {row.team_name || row.name}
                          </button>
                        ) : row.user_id != null ? (
                          <Link
                            href={`/profile/${row.user_id}`}
                            className="transition-colors hover:text-white hover:underline"
                          >
                            {row.username || row.name}
                          </Link>
                        ) : (
                          row.name
                        )}
                      </td>
                      <td className="px-4 py-3 font-mono text-[#9A9FA8]">{row.played}</td>
                      <td className="px-4 py-3 font-mono text-[#9A9FA8]">
                        {row.wins} - {row.draws} - {row.losses}
                      </td>
                      <td className="px-4 py-3 text-right font-mono font-semibold text-[#F4F6F8]">
                        {row.points}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      {/* Tab 3: Registration & Organizer Controls */}
      <ConfirmDialog value={confirm} onClose={() => setConfirm(null)} />

      {showRegisterModal && !isOfficial && detail.status === "open" ? (
        <ModalPortal onClose={() => setShowRegisterModal(false)}>
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Pendaftaran"
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-3 backdrop-blur-sm"
          onMouseDown={(e) => e.target === e.currentTarget && setShowRegisterModal(false)}
        >
          <div className="card relative max-h-[85vh] w-full max-w-2xl overflow-y-auto">
            <button
              type="button"
              onClick={() => setShowRegisterModal(false)}
              aria-label="Tutup popup pendaftaran"
              className="absolute right-3 top-3 rounded-md p-1.5 text-[#9A9FA8] hover:bg-white/10 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
            {user ? (
              <form onSubmit={handleRegister} className="space-y-4">
                <h2 className="pr-8 text-base font-semibold text-[#F4F6F8]">
                  Pendaftaran
                </h2>
                {isTeamTournament ? (
                  <div>
                    <label className="mb-1 block text-xs text-[#9A9FA8]">
                      Pilih Tim (khusus tim yang Anda pimpin)
                    </label>
                    <select
                      value={selectedTeamId}
                      onChange={(e) => {
                        setSelectedTeamId(e.target.value ? Number(e.target.value) : "");
                        setLineupRoles({});
                      }}
                      className="input-field"
                      required
                    >
                      <option value="">-- Pilih Tim --</option>
                      {myTeams.map((t) => (
                        <option key={t.id} value={t.id}>
                          [{t.tag}] {t.name}
                        </option>
                      ))}
                    </select>
                    {myTeams.length === 0 ? (
                      <p className="mt-1 text-[11px] text-[#636A75]">
                        Belum ada tim {detail.game.name} yang Anda pimpin.{" "}
                        <Link href="/teams" className="text-[#CBD2DC] underline">
                          Buat tim dulu
                        </Link>
                      </p>
                    ) : null}
                  </div>
                ) : null}
                {isTeamTournamentForLineup(detail) && selectedTeamId ? (
                  <div className="space-y-2 rounded-md border border-white/[0.08] bg-white/[0.02] p-3">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <div className="text-xs font-semibold text-[#F4F6F8]">Lineup Turnamen</div>
                        <p className="mt-0.5 text-[10px] text-[#9A9FA8]">Pilih {detail.game.team_size} pemain inti. Cadangan bersifat opsional.</p>
                      </div>
                      <span className="font-mono text-[10px] text-[#9A9FA8]">{selectedRosterCount}/{maxRosterSize}</span>
                    </div>
                    {selectedTeamDetail ? (
                      <div className="space-y-2">
                        {selectedTeamDetail.members.map((member) => {
                          const key = `user:${member.user_id}`;
                          return (
                            <div key={key} className="flex items-center justify-between gap-3 text-xs">
                              <span className="text-[#CBD2DC]">{member.username}{member.role === "leader" ? " (Kapten)" : ""}</span>
                              <select disabled={detail.status !== "open"} value={lineupRoles[key] || ""} onChange={(e) => setLineupRoles((prev) => ({ ...prev, [key]: e.target.value as "starter" | "substitute" | "" }))} className="input-field max-w-36 py-1 text-[11px] disabled:opacity-50">
                                <option value="">Tidak dipilih</option><option value="starter">Pemain inti</option><option value="substitute">Cadangan</option>
                              </select>
                            </div>
                          );
                        })}
                        {selectedTeamDetail.guests.map((guest) => {
                          const key = `guest:${guest.id}`;
                          return (
                            <div key={key} className="flex items-center justify-between gap-3 text-xs">
                              <span className="text-[#CBD2DC]">{guest.name} (anggota manual)</span>
                              <select disabled={detail.status !== "open"} value={lineupRoles[key] || ""} onChange={(e) => setLineupRoles((prev) => ({ ...prev, [key]: e.target.value as "starter" | "substitute" | "" }))} className="input-field max-w-36 py-1 text-[11px] disabled:opacity-50">
                                <option value="">Tidak dipilih</option><option value="starter">Pemain inti</option><option value="substitute">Cadangan</option>
                              </select>
                            </div>
                          );
                        })}
                      </div>
                    ) : <p className="text-[11px] text-[#9A9FA8]">Memuat anggota tim...</p>}
                  </div>
                ) : null}
                <div>
                  <label className="mb-1 block text-xs text-[#9A9FA8]">
                    In-Game ID (opsional — otomatis terisi dari profil akun game)
                  </label>
                  <input
                    type="text"
                    value={inGameId}
                    onChange={(e) => setInGameId(e.target.value)}
                    className="input-field"
                    placeholder="IGN#1234"
                  />
                </div>
                {detail.is_private ? (
                  <div>
                    <label className="mb-1 block text-xs text-[#FDE68A]">
                      Join Code Turnamen Privat (wajib)
                    </label>
                    <input
                      type="text"
                      required
                      value={joinCodeInput}
                      onChange={(e) => setJoinCodeInput(e.target.value)}
                      className="input-field font-mono text-xs"
                      placeholder="Masukkan kode undangan panitia"
                    />
                  </div>
                ) : null}
                {detail.registration_fields && detail.registration_fields.length > 0 ? (
                  <div className="space-y-2.5 rounded-md border border-white/[0.08] bg-white/[0.02] p-3">
                    <div className="font-mono text-[10px] uppercase text-[#9A9FA8]">
                      Informasi Tambahan Panitia
                    </div>
                    {detail.registration_fields.map((field) => (
                      <div key={field.key}>
                        <label className="mb-1 block text-xs text-[#CBD2DC]">
                          {field.label} {field.required ? "*" : ""}
                        </label>
                        <input
                          type="text"
                          required={field.required}
                          value={customAnswers[field.key] || ""}
                          onChange={(e) =>
                            setCustomAnswers((prev) => ({
                              ...prev,
                              [field.key]: e.target.value,
                            }))
                          }
                          className="input-field py-1.5 text-xs"
                        />
                      </div>
                    ))}
                  </div>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  {detail.status === "open" ? (
                  <button type="submit" disabled={!lineupIsValid || detail.status !== "open"} className="btn-primary text-xs disabled:cursor-not-allowed disabled:opacity-50">
                    {registrations.some((registration) => registration.team_id === selectedTeamId) ? "Simpan Lineup" : "Daftar Turnamen"}
                  </button>
                  ) : null}
                  {detail.status === "open" && myRegistration ? (
                  <button
                    type="button"
                    onClick={() =>
                      setConfirm({
                        title: "Batalkan pendaftaran?",
                        body: "Slot dilepas dan bisa diambil peserta lain.",
                        action: "Batalkan pendaftaran",
                        run: () =>
                          void runAction(() => {
                            const qs = selectedTeamId ? `?team_id=${selectedTeamId}` : "";
                            return apiFetch(`/api/tournaments/${tournamentId}/register${qs}`, {
                              method: "DELETE",
                            });
                          }, "Pendaftaran dibatalkan."),
                      })
                    }
                    className="btn-secondary text-xs text-[#FF858F] hover:border-[#FF4655]/40"
                  >
                    Batal Daftar
                  </button>
                  ) : null}
                </div>
              </form>
            ) : (
              <div className="space-y-3 pr-8 text-sm text-[#9A9FA8]">
                <h2 className="text-base font-semibold text-[#F4F6F8]">
                  Pendaftaran
                </h2>
                <p>Masuk ke akun Anda untuk mendaftar turnamen.</p>
                <Link href="/auth/login" className="btn-primary text-xs">
                  Masuk Sekarang
                </Link>
              </div>
            )}
          </div>
        </div>
        </ModalPortal>
      ) : null}

      {evidenceModalMatch ? (
        <ModalPortal onClose={() => setEvidenceModalMatch(null)}>
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Bukti laporan Match #${evidenceModalMatch.id}`}
          className="fixed inset-0 z-[85] flex items-center justify-center bg-black/80 p-3 backdrop-blur-sm"
          onMouseDown={(e) => e.target === e.currentTarget && setEvidenceModalMatch(null)}
        >
          <div className="card relative flex max-h-[88vh] w-full max-w-3xl flex-col gap-4 overflow-y-auto">
            <button
              type="button"
              onClick={() => setEvidenceModalMatch(null)}
              aria-label="Tutup bukti laporan"
              className="absolute right-3 top-3 rounded-md p-1.5 text-[#9A9FA8] hover:bg-white/10 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>

            <div className="flex flex-wrap items-center justify-between gap-2 pr-10">
              <div>
                <h2 className="text-base font-semibold text-[#F4F6F8]">
                  Bukti Laporan Match #{evidenceModalMatch.match_number}
                </h2>
                <p className="mt-0.5 text-xs text-[#9A9FA8]">
                  {(evidenceModalMatch.team1_name || evidenceModalMatch.player1_name || "TBD")}{" "}
                  <span className="font-mono font-semibold text-[#F4F6F8]">
                    {evidenceModalMatch.score_p1 ?? "-"} : {evidenceModalMatch.score_p2 ?? "-"}
                  </span>{" "}
                  {(evidenceModalMatch.team2_name || evidenceModalMatch.player2_name || "TBD")}
                </p>
              </div>
              <StatusBadge status={evidenceModalMatch.status} />
            </div>

            {(() => {
              const urls = evidenceModalMatch.evidence_urls?.length
                ? evidenceModalMatch.evidence_urls
                : evidenceModalMatch.evidence_url
                  ? [evidenceModalMatch.evidence_url]
                  : [];
              if (urls.length === 0) {
                return (
                  <p className="text-xs text-[#9A9FA8]">
                    Belum ada gambar bukti yang diunggah untuk match ini.
                  </p>
                );
              }
              return (
                <div className="grid gap-3 sm:grid-cols-2">
                  {urls.map((url, idx) => {
                    const fullUrl = url.startsWith("/")
                      ? `${getPublicApiUrl().replace(/\/$/, "")}${url}`
                      : url;
                    return (
                      <a
                        key={`${url}-${idx}`}
                        href={fullUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="group overflow-hidden rounded-lg border border-white/[0.12] bg-black/40 transition-colors hover:border-[#FBBF24]/60"
                      >
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={fullUrl}
                          alt={`Bukti ${idx + 1}`}
                          className="h-56 w-full object-contain bg-black/60"
                        />
                        <div className="flex items-center justify-between border-t border-white/[0.08] px-3 py-2 font-mono text-[11px] text-[#9A9FA8] group-hover:text-white">
                          <span>Bukti #{idx + 1}</span>
                          <span>Buka ukuran penuh ↗</span>
                        </div>
                      </a>
                    );
                  })}
                </div>
              );
            })()}

            {isMatchOfficial &&
            detail.status === "ongoing" &&
            (evidenceModalMatch.status === "reported" || evidenceModalMatch.status === "disputed") ? (
              <div className="flex flex-wrap justify-end gap-2 border-t border-white/[0.08] pt-3">
                <button
                  type="button"
                  onClick={() => {
                    const id = evidenceModalMatch.id;
                    setEvidenceModalMatch(null);
                    openRejectForm(id);
                  }}
                  className="rounded border border-[#FF4655]/35 bg-[#FF4655]/10 px-3 py-1.5 text-xs font-medium text-[#FF858F] hover:bg-[#FF4655]/20"
                >
                  Reject
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const id = evidenceModalMatch.id;
                    setEvidenceModalMatch(null);
                    void runAction(
                      () => apiFetch(`/api/matches/${id}/verify`, { method: "POST" }),
                      `Match #${id} diverifikasi.`
                    );
                  }}
                  className="btn-primary px-3 py-1.5 text-xs"
                >
                  Verify Skor
                </button>
              </div>
            ) : null}
          </div>
        </div>
        </ModalPortal>
      ) : null}

      {activeTab === "kelola" && isCoOrganizerOrHigher ? (
        <ManagePanel
          detail={detail}
          registrations={registrations}
          matches={matches}
          runAction={runAction}
          onExport={handleExport}
        />
      ) : null}

      {activeTab === "peserta" ? (
        <div className="space-y-4">
          {!isMatchOfficial && myRegistration && approval !== "approved" ? (
            <div className="surface-panel flex flex-wrap items-center justify-between gap-3 border-l-2 border-l-[#FBBF24] px-4 py-3 text-xs text-[#E2E8F0]">
              <span>
                {approval === "pending"
                  ? `Pendaftaran Anda${myRegistration.participant_name ? ` (${myRegistration.participant_name})` : ""} sedang menunggu persetujuan penyelenggara.`
                  : approval === "waitlisted"
                    ? `Pendaftaran Anda${myRegistration.participant_name ? ` (${myRegistration.participant_name})` : ""} masuk daftar tunggu (waitlist).`
                    : `Pendaftaran Anda${myRegistration.participant_name ? ` (${myRegistration.participant_name})` : ""} ditolak oleh penyelenggara.`}
              </span>
              {detail.status === "open" && (approval === "pending" || approval === "waitlisted") ? (
                <button
                  type="button"
                  onClick={() =>
                    setConfirm({
                      title: "Batalkan pendaftaran?",
                      body: "Slot dilepas dan bisa diambil peserta lain.",
                      action: "Batalkan pendaftaran",
                      run: () =>
                        void runAction(() => {
                          const qs = myRegistration.team_id ? `?team_id=${myRegistration.team_id}` : "";
                          return apiFetch(`/api/tournaments/${tournamentId}/register${qs}`, {
                            method: "DELETE",
                          });
                        }, "Pendaftaran dibatalkan."),
                    })
                  }
                  className="btn-secondary shrink-0 px-3 py-1 text-xs text-[#FF858F] hover:border-[#FF4655]/40"
                >
                  Batal Daftar
                </button>
              ) : null}
            </div>
          ) : null}
          {/* Registered Participants Table */}
          <div className="surface-panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-white/[0.08] px-5 py-3">
              <h3 className="text-sm font-semibold text-[#F4F6F8]">
                Daftar Peserta Terdaftar ({visibleRegistrations.length})
              </h3>
            </div>
            {visibleRegistrations.length === 0 ? (
              <div className="p-8 text-center text-sm text-[#636A75]">
                Belum ada peserta terdaftar.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="border-b border-white/[0.06] bg-white/[0.015] font-mono text-[10px] uppercase tracking-wider text-[#636A75]">
                    <tr>
                      <th className="w-12 px-4 py-2.5">#</th>
                      <th className="px-4 py-2.5">
                        {isTeamTournament ? "Tim & Roster" : "Peserta"}
                      </th>
                      {!isTeamTournament ? (
                        <th className="px-4 py-2.5">IGN</th>
                      ) : null}
                      {isMatchOfficial ? (
                        <th className="px-4 py-2.5">Status</th>
                      ) : null}
                      {isMatchOfficial ? (
                        <th className="px-4 py-2.5 text-right">Aksi</th>
                      ) : null}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05]">
                    {visibleRegistrations.map((r, idx) => (
                      <tr key={r.id} className="align-top hover:bg-white/[0.02]">
                        <td className="px-4 py-3 font-mono text-[#636A75]">{idx + 1}</td>
                        <td className="px-4 py-3">
                          <div className="text-sm font-semibold text-[#F4F6F8]">
                            {r.team_id != null ? (
                              <button
                                type="button"
                                onClick={() => setSelectedTeamModalId(r.team_id!)}
                                className="text-left transition-colors hover:text-white hover:underline focus:outline-none focus:underline"
                              >
                                {r.participant_name || `Team #${r.team_id}`}
                              </button>
                            ) : r.user_id != null ? (
                              <Link
                                href={`/profile/${r.user_id}`}
                                className="transition-colors hover:text-white hover:underline"
                              >
                                {r.participant_name || `User #${r.user_id}`}
                              </Link>
                            ) : (
                              r.participant_name || "-"
                            )}
                            {isOfficial && (r.no_show_warnings ?? 0) > 0 ? (
                              <span
                                title={r.warning_note || "Riwayat WO / pembatalan mendadak"}
                                className="ml-2 inline-flex items-center rounded-full border border-[#FBBF24]/35 bg-[#FBBF24]/10 px-2 py-0.5 font-mono text-[10px] font-medium text-[#FDE68A]"
                              >
                                ⚠ {r.warning_note || `${r.no_show_warnings}× WO`}
                              </span>
                            ) : null}
                          </div>
                          {r.roster_snapshot && r.roster_snapshot.length > 0 ? (
                            (() => {
                              const starters = r.roster_snapshot.filter((m) => m.role === "starter");
                              const subs = r.roster_snapshot.filter((m) => m.role === "substitute");
                              const others = r.roster_snapshot.filter(
                                (m) => m.role !== "starter" && m.role !== "substitute"
                              );
                              const renderNames = (list: typeof starters) =>
                                list.map((m, i) => (
                                  <span
                                    key={m.user_id ?? `guest-${m.username}`}
                                    title={m.in_game_id ? `IGN: ${m.in_game_id}` : undefined}
                                  >
                                    {m.username}
                                    {i < list.length - 1 ? ", " : ""}
                                  </span>
                                ));
                              return (
                                <div className="mt-1.5 space-y-1 text-[11px] text-[#9A9FA8]">
                                  {starters.length > 0 ? (
                                    <p>
                                      <span className="text-[#636A75]">Inti:</span>{" "}
                                      <span className="text-[#CBD2DC]">{renderNames(starters)}</span>
                                    </p>
                                  ) : null}
                                  {subs.length > 0 ? (
                                    <p>
                                      <span className="text-[#636A75]">Cadangan:</span>{" "}
                                      <span>{renderNames(subs)}</span>
                                    </p>
                                  ) : null}
                                  {others.length > 0 ? <p>{renderNames(others)}</p> : null}
                                </div>
                              );
                            })()
                          ) : null}
                          {r.custom_answers && Object.keys(r.custom_answers).length > 0 ? (
                            <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px] text-[#CBD2DC]">
                              {Object.entries(r.custom_answers).map(([k, v]) => (
                                <span key={k}>
                                  <span className="text-[#636A75]">{k}:</span> {v}
                                </span>
                              ))}
                            </div>
                          ) : null}
                        </td>
                        {!isTeamTournament ? (
                          <td className="px-4 py-2.5 font-mono text-[#9A9FA8]">
                            {r.in_game_id || "-"}
                          </td>
                        ) : null}
                        {isMatchOfficial ? (
                          <td className="px-4 py-2.5">
                            <StatusBadge status={r.approval_status || "approved"} />
                          </td>
                        ) : null}
                        {isMatchOfficial ? (
                          <td className="px-4 py-2.5 text-right">
                            <div className="inline-flex flex-wrap justify-end gap-1.5">
                              {isCoOrganizerOrHigher &&
                              (r.approval_status === "pending" ||
                                r.approval_status === "waitlisted") ? (
                                <>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      void runAction(
                                        () =>
                                          apiFetch(`/api/registrations/${r.id}/approve`, {
                                            method: "POST",
                                          }),
                                        "Pendaftaran disetujui."
                                      )
                                    }
                                    className="btn-primary px-2 py-1 text-[10px]"
                                  >
                                    Approve
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setRejectRegId(r.id);
                                      setRejectRegReason("");
                                    }}
                                    className="btn-secondary px-2 py-1 text-[10px] text-[#FF858F]"
                                  >
                                    Reject
                                  </button>
                                </>
                              ) : null}
                              <button
                                type="button"
                                onClick={() => void handleEvaluateRegistration(r.id)}
                                className="btn-secondary px-2 py-1 font-mono text-[10px]"
                              >
                                AI Eval
                              </button>
                            </div>
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {rejectRegId ? (
              <form
                onSubmit={handleRejectRegistration}
                className="flex flex-wrap items-center gap-2 border-t border-white/[0.08] bg-[#FF4655]/[0.05] px-5 py-3"
              >
                <span className="text-xs text-[#FF858F]">Tolak Reg #{rejectRegId}:</span>
                <input
                  type="text"
                  required
                  minLength={5}
                  maxLength={300}
                  value={rejectRegReason}
                  onChange={(e) => setRejectRegReason(e.target.value)}
                  placeholder="Alasan penolakan (5-300 karakter)..."
                  className="input-field flex-1 py-1 text-xs"
                />
                <button type="submit" className="btn-crimson px-3 py-1 text-xs">
                  Konfirmasi Tolak
                </button>
                <button
                  type="button"
                  onClick={() => setRejectRegId(null)}
                  className="btn-secondary px-2.5 py-1 text-xs"
                >
                  Batal
                </button>
              </form>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Tab 4: Rules & Info */}
      {activeTab === "info" ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="card space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-[#F4F6F8]">Deskripsi Turnamen</h2>
              {isCoOrganizerOrHigher &&
              detail.status !== "finished" &&
              detail.status !== "cancelled" ? (
                <button
                  type="button"
                  onClick={openEditInfoModal}
                  aria-label="Edit info dan jadwal turnamen"
                  title="Edit info & jadwal turnamen"
                  className="btn-secondary inline-flex h-7 w-7 items-center justify-center p-0"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
              ) : null}
            </div>
            <p className="whitespace-pre-line text-sm leading-relaxed text-[#9A9FA8]">
              {detail.description || "Turnamen esports kompetitif BattleHub."}
            </p>
            <div className="space-y-1 border-t border-white/[0.06] pt-3 font-mono text-xs text-[#9A9FA8]">
              {detail.organizer_name ? (
                <div>
                  Penyelenggara:{" "}
                  <Link
                    href={`/profile/${detail.organizer_id}`}
                    className="font-sans font-semibold text-[#F4F6F8] hover:underline"
                  >
                    {detail.organizer_name}
                  </Link>
                </div>
              ) : null}
              <div>Mulai: {detail.start_at ? formatDateOnly(detail.start_at) : "TBA"}</div>
              <div>
                Tutup Pendaftaran:{" "}
                {detail.registration_close_at
                  ? formatDateOnly(detail.registration_close_at)
                  : "TBA"}
              </div>
            </div>
          </div>
          <div className="card space-y-3">
            <h2 className="text-sm font-semibold text-[#F4F6F8]">Aturan Kompetisi</h2>
            <p className="whitespace-pre-line text-sm leading-relaxed text-[#9A9FA8]">
              {detail.rules || "Ikuti sportivitas dan verifikasi skor melalui organizer resmi."}
            </p>
          </div>
          <div className="card space-y-3 lg:col-span-2">
            <div className="flex items-center gap-2">
              <Users className="h-4 w-4 text-[#9A9FA8]" />
              <h2 className="text-sm font-semibold text-[#F4F6F8]">
                Staf Turnamen ({staff.length})
              </h2>
            </div>
            {staff.length === 0 ? (
              <p className="text-xs text-[#636A75]">
                Belum ada co-organizer atau wasit yang ditunjuk.
              </p>
            ) : (
              <div className="divide-y divide-white/[0.05] overflow-hidden rounded-md border border-white/[0.07] bg-[#07080A]">
                {staff.map((s) => (
                  <div
                    key={s.user_id}
                    className="flex items-center justify-between gap-2 px-4 py-2.5 text-xs"
                  >
                    <div className="flex items-center gap-2">
                      <Link
                        href={`/profile/${s.user_id}`}
                        className="font-medium text-[#F4F6F8] hover:underline"
                      >
                        @{s.username}
                      </Link>
                      <span className="badge">{s.staff_role}</span>
                    </div>
                    {isPrimaryOrganizerOrAdmin ? (
                      <button
                        type="button"
                        onClick={() =>
                          void runAction(
                            () =>
                              apiFetch(`/api/tournaments/${tournamentId}/staff/${s.user_id}`, {
                                method: "DELETE",
                              }),
                            `Staf @${s.username} dihapus.`
                          )
                        }
                        className="text-[#FF858F] hover:underline"
                      >
                        Hapus
                      </button>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
            {isPrimaryOrganizerOrAdmin ? (
              <form onSubmit={handleAddStaff} className="flex flex-wrap gap-2 pt-1">
                <input
                  type="text"
                  required
                  value={staffUsername}
                  onChange={(e) => setStaffUsername(e.target.value)}
                  placeholder="Username staf..."
                  className="input-field max-w-xs py-1.5 text-xs"
                />
                <select
                  value={staffRoleInput}
                  onChange={(e) =>
                    setStaffRoleInput(e.target.value as "co_organizer" | "referee")
                  }
                  className="input-field w-auto py-1.5 text-xs"
                >
                  <option value="referee">referee (wasit)</option>
                  <option value="co_organizer">co_organizer</option>
                </select>
                <button type="submit" className="btn-primary px-3 py-1.5 text-xs">
                  Tambah Staf
                </button>
              </form>
            ) : null}
          </div>
        </div>
      ) : null}
      {showEditInfoModal && isCoOrganizerOrHigher && detail.status !== "finished" && detail.status !== "cancelled" ? (
        <ModalPortal onClose={() => setShowEditInfoModal(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Edit Info dan Jadwal Turnamen"
            className="fixed inset-0 z-[80] flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
            onMouseDown={(e) => e.target === e.currentTarget && setShowEditInfoModal(false)}
          >
            <form
              onSubmit={handleSaveEditInfo}
              className="card-elevated relative w-full max-w-lg space-y-4"
            >
              <div className="flex items-center justify-between border-b border-white/[0.07] pb-3">
                <div className="flex flex-wrap items-center gap-2 pr-6">
                  <h2 className="text-sm font-semibold text-[#F4F6F8]">
                    Edit Info &amp; Jadwal Turnamen
                  </h2>
                  {detail.status === "ongoing" ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-[#FBBF24]/30 bg-[#FBBF24]/10 px-2 py-0.5 font-mono text-[10px] font-medium text-[#FDE68A]">
                      <Lock className="h-2.5 w-2.5" />
                      Jadwal terkunci
                    </span>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => setShowEditInfoModal(false)}
                  aria-label="Tutup popup edit turnamen"
                  className="rounded-md p-1 text-[#9A9FA8] transition-colors hover:bg-white/10 hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              {editInfoError ? (
                <div
                  role="alert"
                  className="rounded-lg border border-[#FF4655]/40 bg-[#FF4655]/10 px-3 py-2 text-xs text-[#FF858F]"
                >
                  {editInfoError}
                </div>
              ) : null}

              <label className="block space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-medium text-[#CBD2DC]">
                    Deskripsi Singkat Turnamen
                  </span>
                  <span className="font-mono text-[10px] tabular-nums text-[#636A75]">
                    {editDescription.length}/120
                  </span>
                </div>
                <textarea
                  rows={3}
                  maxLength={120}
                  value={editDescription}
                  onChange={(e) => setEditDescription(e.target.value)}
                  placeholder="Ringkasan singkat turnamen (maks. 120 karakter)..."
                  className="input-field text-xs leading-relaxed"
                />
              </label>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <label
                      htmlFor="edit-start-at"
                      className="text-xs font-medium text-[#CBD2DC]"
                    >
                      Jadwal Mulai
                    </label>
                    {detail.status !== "ongoing" && editStartAt ? (
                      <button
                        type="button"
                        onClick={() => setEditStartAt("")}
                        className="text-[11px] text-[#9A9FA8] hover:text-[#F4F6F8]"
                      >
                        Kosongkan
                      </button>
                    ) : null}
                  </div>
                  <input
                    id="edit-start-at"
                    type="datetime-local"
                    disabled={detail.status === "ongoing"}
                    value={editStartAt}
                    onChange={(e) => {
                      setEditStartAt(e.target.value);
                      setEditInfoError(null);
                    }}
                    className="input-field font-mono text-xs disabled:cursor-not-allowed disabled:opacity-55"
                  />
                </div>

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <label
                      htmlFor="edit-reg-close-at"
                      className="text-xs font-medium text-[#CBD2DC]"
                    >
                      Batas Tutup Pendaftaran
                    </label>
                    {detail.status !== "ongoing" && editRegCloseAt ? (
                      <button
                        type="button"
                        onClick={() => setEditRegCloseAt("")}
                        className="text-[11px] text-[#9A9FA8] hover:text-[#F4F6F8]"
                      >
                        Kosongkan
                      </button>
                    ) : null}
                  </div>
                  <input
                    id="edit-reg-close-at"
                    type="datetime-local"
                    disabled={detail.status === "ongoing"}
                    value={editRegCloseAt}
                    onChange={(e) => {
                      setEditRegCloseAt(e.target.value);
                      setEditInfoError(null);
                    }}
                    className="input-field font-mono text-xs disabled:cursor-not-allowed disabled:opacity-55"
                  />
                </div>
              </div>

              {detail.status === "ongoing" ? (
                <p className="text-[11px] text-[#9A9FA8]">
                  Jadwal mulai dan tutup pendaftaran tidak dapat diubah setelah turnamen
                  berlangsung (Live). Deskripsi turnamen tetap dapat diperbarui.
                </p>
              ) : null}

              <div className="flex items-center justify-end gap-2 border-t border-white/[0.07] pt-3">
                <button
                  type="button"
                  onClick={() => setShowEditInfoModal(false)}
                  className="btn-secondary h-9 px-4 text-xs"
                >
                  Batal
                </button>
                <button
                  type="submit"
                  disabled={savingEditInfo}
                  className="btn-primary h-9 px-4 text-xs disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  {savingEditInfo ? "Menyimpan..." : "Simpan"}
                </button>
              </div>
            </form>
          </div>
        </ModalPortal>
      ) : null}

      {selectedTeamModalId != null ? (
        <TeamModal
          id={selectedTeamModalId}
          onClose={() => setSelectedTeamModalId(null)}
        />
      ) : null}
    </div>
  );
}
