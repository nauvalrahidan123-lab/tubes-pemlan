"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Plus, Trash2 } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { TOURNAMENT_FORMATS } from "@/lib/format";
import type { GameOut, RegistrationFieldDef, TournamentOut } from "@/lib/types";

export default function NewTournamentPage() {
  const router = useRouter();
  const { user } = useAuth();
  const topAlertRef = useRef<HTMLDivElement | null>(null);

  const [games, setGames] = useState<GameOut[]>([]);
  const [name, setName] = useState("");
  const [gameId, setGameId] = useState<number>(1);
  const [format, setFormat] = useState("single_elimination");
  const [maxParticipants, setMaxParticipants] = useState(8);
  const [totalRounds, setTotalRounds] = useState(3);
  const [startAt, setStartAt] = useState("");
  const [registrationCloseAt, setRegistrationCloseAt] = useState("");
  const [description, setDescription] = useState("");
  const [rules, setRules] = useState("");
  const [hasThirdPlace, setHasThirdPlace] = useState(false);
  const [isPrivate, setIsPrivate] = useState(false);
  const [joinCode, setJoinCode] = useState("");
  const [requireApproval, setRequireApproval] = useState(false);
  const [allowWaitlist, setAllowWaitlist] = useState(false);
  const [regFields, setRegFields] = useState<RegistrationFieldDef[]>([]);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [showNewGame, setShowNewGame] = useState(false);
  const [newGameName, setNewGameName] = useState("");
  const [newGameType, setNewGameType] = useState<"individual" | "team">("team");
  const [newGameTeamSize, setNewGameTeamSize] = useState(5);
  const [newGameScoring, setNewGameScoring] = useState<
    "win_loss" | "round_score" | "battle_royale_points"
  >("round_score");
  const [savingGame, setSavingGame] = useState(false);

  const selectedGame = games.find((g) => g.id === gameId);
  const isBrGame = selectedGame?.scoring_type === "battle_royale_points";
  const needsEmailVerification = Boolean(
    user && user.role !== "admin" && user.email_verified === false && !isPrivate
  );

  function scrollToTopAlert() {
    window.requestAnimationFrame(() => {
      topAlertRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  useEffect(() => {
    apiFetch<GameOut[]>("/api/games", { token: null })
      .then((gList) => {
        setGames(gList);
        if (gList.length > 0) {
          setGameId(gList[0].id);
          if (gList[0].scoring_type === "battle_royale_points") {
            setFormat("battle_royale_points");
          }
        }
      })
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : "Gagal memuat daftar game.");
      });
  }, []);

  function handleGameChange(newGameId: number) {
    setGameId(newGameId);
    const target = games.find((g) => g.id === newGameId);
    if (target?.scoring_type === "battle_royale_points") {
      setFormat("battle_royale_points");
    } else if (format === "battle_royale_points") {
      setFormat("single_elimination");
    }
  }

  async function handleCreateGame() {
    if (!newGameName.trim()) return;
    setSavingGame(true);
    setError(null);
    try {
      const createdGame = await apiFetch<GameOut>("/api/games", {
        method: "POST",
        body: JSON.stringify({
          name: newGameName.trim(),
          participant_type: newGameType,
          team_size: newGameType === "individual" ? 1 : Number(newGameTeamSize),
          scoring_type: newGameScoring,
          default_best_of: newGameScoring === "battle_royale_points" ? 1 : 3,
          points_config:
            newGameScoring === "battle_royale_points"
              ? { placement: [15, 12, 10, 8, 6, 4, 2, 1], per_kill: 1 }
              : null,
        }),
      });
      setGames((current) =>
        [...current, createdGame].sort((a, b) => a.name.localeCompare(b.name))
      );
      setGameId(createdGame.id);
      setFormat(
        createdGame.scoring_type === "battle_royale_points"
          ? "battle_royale_points"
          : "single_elimination"
      );
      setNewGameName("");
      setShowNewGame(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal menambahkan game baru.");
    } finally {
      setSavingGame(false);
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (needsEmailVerification) {
      setError(
        "Verifikasi email kamu di halaman Profil terlebih dahulu sebelum membuat turnamen publik."
      );
      scrollToTopAlert();
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const validFields = regFields
        .filter((f) => f.key.trim() && f.label.trim())
        .map((f) => ({
          key: f.key.trim(),
          label: f.label.trim(),
          required: f.required,
        }));

      const payload: Record<string, unknown> = {
        name: name.trim(),
        game_id: Number(gameId),
        format: isBrGame ? "battle_royale_points" : format,
        max_participants: Number(maxParticipants),
        total_rounds: format === "battle_royale_points" ? Number(totalRounds) : 3,
        description: description.trim() || null,
        rules: rules.trim() || null,
        start_at: startAt ? new Date(startAt).toISOString() : null,
        registration_close_at: registrationCloseAt
          ? new Date(registrationCloseAt).toISOString()
          : null,
        has_third_place_match: format === "single_elimination" ? hasThirdPlace : false,
        is_private: isPrivate,
        join_code: isPrivate && joinCode.trim() ? joinCode.trim() : null,
        require_approval: requireApproval,
        allow_waitlist: allowWaitlist,
        registration_fields: validFields.length > 0 ? validFields : null,
      };

      const created = await apiFetch<TournamentOut>("/api/tournaments", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      router.push(`/tournaments/${created.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Gagal membuat turnamen.");
      setCreating(false);
      scrollToTopAlert();
    }
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-xl">
        <div className="surface-panel space-y-3 p-6 text-center">
          <p className="text-sm text-[#9A9FA8]">
            Silakan masuk terlebih dahulu untuk membuat turnamen baru.
          </p>
          <Link href="/auth/login" className="btn-primary inline-flex text-xs">
            Masuk
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div ref={topAlertRef} className="mx-auto max-w-3xl scroll-mt-20 space-y-5 pb-8">
      <div className="flex items-center justify-between gap-3">
        <div className="space-y-1">
          <Link
            href="/tournaments"
            className="inline-flex items-center gap-1.5 text-xs text-[#9A9FA8] transition-colors hover:text-[#F4F6F8]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Kembali ke Turnamen
          </Link>
          <h1 className="text-xl font-semibold tracking-tight text-[#F4F6F8]">
            Buat Turnamen Baru
          </h1>
        </div>
      </div>

      {error ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#FF4655]/40 bg-[#FF4655]/10 px-4 py-3 text-sm text-[#FF858F]"
        >
          <span>{error}</span>
          {(error.includes("Profil") || error.includes("Verifikasi")) ? (
            <Link
              href={`/profile/${user.id}`}
              className="shrink-0 rounded-lg border border-[#FF4655]/40 bg-black/20 px-3 py-1 text-xs font-semibold text-white transition-colors hover:bg-black/35"
            >
              Buka Profil
            </Link>
          ) : null}
        </div>
      ) : null}

      <form onSubmit={handleCreate} className="space-y-5">
        {/* 1. Informasi Dasar */}
        <section className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5 backdrop-blur-md">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
            Informasi Dasar
          </h2>

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#CBD2DC]">Nama Turnamen</span>
              <input
                type="text"
                required
                minLength={3}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Mis. Campus Cup Season 3"
                className="input-field text-sm"
              />
            </label>

            <div className="space-y-1.5">
              <label className="block text-xs font-medium text-[#CBD2DC]">Game</label>
              <select
                value={gameId}
                onChange={(e) => handleGameChange(Number(e.target.value))}
                className="input-field text-sm"
              >
                {games.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name} ({g.participant_type})
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => setShowNewGame((v) => !v)}
                className="text-[11px] font-medium text-[#93C5FD] transition-colors hover:text-white"
              >
                {showNewGame ? "− Tutup form game baru" : "+ Tambah game baru"}
              </button>
            </div>
          </div>

          {showNewGame ? (
            <div className="space-y-3 rounded-xl border border-white/[0.08] bg-[#0B0D14]/60 p-4">
              <p className="text-[11px] text-[#9A9FA8]">
                Game baru akan masuk ke katalog dan bisa dipakai oleh pengguna lain.
              </p>
              <div className="grid gap-2.5 sm:grid-cols-3">
                <input
                  value={newGameName}
                  onChange={(e) => setNewGameName(e.target.value)}
                  maxLength={80}
                  placeholder="Nama game"
                  className="input-field text-xs sm:col-span-2"
                />
                <select
                  value={newGameType}
                  onChange={(e) => setNewGameType(e.target.value as "individual" | "team")}
                  className="input-field text-xs"
                >
                  <option value="team">Tim</option>
                  <option value="individual">Individual</option>
                </select>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-3">
                {newGameType === "team" ? (
                  <input
                    type="number"
                    min={2}
                    max={10}
                    value={newGameTeamSize}
                    onChange={(e) => setNewGameTeamSize(Number(e.target.value))}
                    className="input-field text-xs"
                    aria-label="Jumlah pemain inti per tim"
                    placeholder="Pemain inti"
                  />
                ) : (
                  <div className="input-field text-xs text-[#636A75]">1 pemain per peserta</div>
                )}
                <select
                  value={newGameScoring}
                  onChange={(e) =>
                    setNewGameScoring(
                      e.target.value as "win_loss" | "round_score" | "battle_royale_points"
                    )
                  }
                  className="input-field text-xs"
                >
                  <option value="win_loss">Menang / Kalah</option>
                  <option value="round_score">Skor ronde (FPS / MOBA)</option>
                  <option value="battle_royale_points">Poin Battle Royale</option>
                </select>
                <button
                  type="button"
                  disabled={
                    savingGame ||
                    newGameName.trim().length < 2 ||
                    (newGameType === "team" && (newGameTeamSize < 2 || newGameTeamSize > 10))
                  }
                  onClick={() => void handleCreateGame()}
                  className="btn-secondary text-xs"
                >
                  {savingGame ? "Menambahkan..." : "Tambahkan Game"}
                </button>
              </div>
            </div>
          ) : null}

          <div className="space-y-2">
            <span className="block text-xs font-medium text-[#CBD2DC]">Format Turnamen</span>
            {isBrGame ? (
              <div className="rounded-xl border border-white/[0.1] bg-white/[0.03] px-4 py-3 text-sm text-[#F4F6F8]">
                Battle Royale Points
              </div>
            ) : (
              <div role="radiogroup" aria-label="Format turnamen" className="grid gap-2.5 sm:grid-cols-2">
                {TOURNAMENT_FORMATS.map((f) => {
                  const selected = format === f.value;
                  return (
                    <label
                      key={f.value}
                      className={`flex cursor-pointer items-start gap-2.5 rounded-xl border px-3.5 py-3 transition-colors ${
                        selected
                          ? "border-white/[0.28] bg-white/[0.09]"
                          : "border-white/[0.07] bg-white/[0.02] hover:border-white/[0.16]"
                      }`}
                    >
                      <input
                        type="radio"
                        name="format"
                        value={f.value}
                        checked={selected}
                        onChange={() => setFormat(f.value)}
                        className="mt-0.5 accent-[#FF4655]"
                      />
                      <span>
                        <span className="block text-xs font-semibold text-[#F4F6F8]">{f.label}</span>
                        <span className="mt-0.5 block text-[11px] text-[#9A9FA8]">{f.hint}</span>
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        {/* 2. Jadwal & Kapasitas */}
        <section className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5 backdrop-blur-md">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
            Jadwal & Kapasitas
          </h2>

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#CBD2DC]">Maks Peserta</span>
              <input
                type="number"
                min={2}
                max={128}
                value={maxParticipants}
                onChange={(e) => setMaxParticipants(Number(e.target.value))}
                className="input-field font-mono text-sm tabular-nums"
              />
            </label>

            {format === "battle_royale_points" ? (
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-[#CBD2DC]">
                  Jumlah Ronde Battle Royale (1-12)
                </span>
                <input
                  type="number"
                  min={1}
                  max={12}
                  value={totalRounds}
                  onChange={(e) => setTotalRounds(Number(e.target.value))}
                  className="input-field font-mono text-sm tabular-nums"
                />
              </label>
            ) : (
              <div className="hidden sm:block" />
            )}

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#CBD2DC]">
                Jadwal Mulai <span className="text-[#636A75]">(opsional)</span>
              </span>
              <input
                type="datetime-local"
                value={startAt}
                onChange={(e) => setStartAt(e.target.value)}
                className="input-field font-mono text-xs"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#CBD2DC]">
                Batas Tutup Pendaftaran <span className="text-[#636A75]">(opsional)</span>
              </span>
              <input
                type="datetime-local"
                value={registrationCloseAt}
                onChange={(e) => setRegistrationCloseAt(e.target.value)}
                className="input-field font-mono text-xs"
              />
            </label>
          </div>
        </section>

        {/* 3. Detail & Aturan */}
        <section className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5 backdrop-blur-md">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
            Detail & Aturan
          </h2>

          <label className="block space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-[#CBD2DC]">
                Deskripsi Singkat <span className="text-[#636A75]">(opsional · maks. 120 karakter)</span>
              </span>
              <span className="font-mono text-[10px] tabular-nums text-[#636A75]">
                {description.length}/120
              </span>
            </div>
            <input
              type="text"
              maxLength={120}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Ringkasan singkat turnamen..."
              className="input-field text-sm"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-[#CBD2DC]">
              Aturan Turnamen <span className="text-[#636A75]">(opsional)</span>
            </span>
            <textarea
              rows={4}
              value={rules}
              onChange={(e) => setRules(e.target.value)}
              placeholder="Tuliskan peraturan, format pertandingan, jadwal check-in, dll."
              className="input-field text-sm"
            />
          </label>
        </section>

        {/* 4. Pengaturan Pendaftaran & Privasi */}
        <section className="space-y-4 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-5 backdrop-blur-md">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#9A9FA8]">
            Pengaturan Pendaftaran
          </h2>

          <div className="grid gap-3 sm:grid-cols-2">
            {format === "single_elimination" ? (
              <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5 text-xs text-[#D4D8DF]">
                <input
                  type="checkbox"
                  checked={hasThirdPlace}
                  onChange={(e) => setHasThirdPlace(e.target.checked)}
                />
                Perebutan Juara 3 (3rd Place Match)
              </label>
            ) : null}
            <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5 text-xs text-[#D4D8DF]">
              <input
                type="checkbox"
                checked={requireApproval}
                onChange={(e) => setRequireApproval(e.target.checked)}
              />
              Wajib Approval Panitia
            </label>
            <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5 text-xs text-[#D4D8DF]">
              <input
                type="checkbox"
                checked={allowWaitlist}
                onChange={(e) => setAllowWaitlist(e.target.checked)}
              />
              Aktifkan Waitlist (auto-promote saat batal)
            </label>
            <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-2.5 text-xs text-[#D4D8DF]">
              <input
                type="checkbox"
                checked={isPrivate}
                onChange={(e) => setIsPrivate(e.target.checked)}
              />
              Turnamen Privat (wajib kode gabung)
            </label>
          </div>

          {isPrivate ? (
            <label className="block space-y-1.5 pt-1">
              <span className="text-xs font-medium text-[#CBD2DC]">
                Join Code{" "}
                <span className="text-[#636A75]">(opsional — otomatis dibuat jika kosong)</span>
              </span>
              <input
                type="text"
                minLength={4}
                maxLength={32}
                value={joinCode}
                onChange={(e) => setJoinCode(e.target.value)}
                placeholder="Mis. CAMPUS2026"
                className="input-field max-w-xs font-mono text-xs"
              />
            </label>
          ) : null}

          <div className="space-y-2.5 border-t border-white/[0.06] pt-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-[#CBD2DC]">
                Field Registrasi Tambahan ({regFields.length}/10)
              </span>
              {regFields.length < 10 ? (
                <button
                  type="button"
                  onClick={() =>
                    setRegFields((prev) => [
                      ...prev,
                      { key: `field_${prev.length + 1}`, label: "", required: false },
                    ])
                  }
                  className="inline-flex items-center gap-1 rounded-lg border border-white/[0.14] bg-white/[0.04] px-2.5 py-1 text-[11px] font-medium text-[#CBD2DC] hover:bg-white/[0.09]"
                >
                  <Plus className="h-3 w-3" />
                  Tambah Field
                </button>
              ) : null}
            </div>
            {regFields.length === 0 ? (
              <p className="text-[11px] text-[#636A75]">
                Opsional: tambahkan kolom ekstra seperti Discord Kapten, Nomor WA, dll.
              </p>
            ) : (
              regFields.map((f, idx) => (
                <div key={idx} className="grid items-center gap-2 sm:grid-cols-12">
                  <input
                    type="text"
                    value={f.key}
                    onChange={(e) =>
                      setRegFields((prev) =>
                        prev.map((item, i) => (i === idx ? { ...item, key: e.target.value } : item))
                      )
                    }
                    placeholder="key (mis. discord)"
                    className="input-field py-1.5 font-mono text-xs sm:col-span-3"
                  />
                  <input
                    type="text"
                    value={f.label}
                    onChange={(e) =>
                      setRegFields((prev) =>
                        prev.map((item, i) =>
                          i === idx ? { ...item, label: e.target.value } : item
                        )
                      )
                    }
                    placeholder="Label (mis. Discord Kapten)"
                    className="input-field py-1.5 text-xs sm:col-span-6"
                  />
                  <label className="flex items-center gap-1.5 text-[11px] text-[#9A9FA8] sm:col-span-2">
                    <input
                      type="checkbox"
                      checked={f.required}
                      onChange={(e) =>
                        setRegFields((prev) =>
                          prev.map((item, i) =>
                            i === idx ? { ...item, required: e.target.checked } : item
                          )
                        )
                      }
                    />
                    Wajib
                  </label>
                  <button
                    type="button"
                    aria-label="Hapus field"
                    onClick={() => setRegFields((prev) => prev.filter((_, i) => i !== idx))}
                    className="justify-self-end text-[#636A75] hover:text-[#FF4655] sm:col-span-1"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Submit Actions */}
        <div className="flex items-center justify-end gap-3 pt-1">
          <Link href="/tournaments" className="btn-secondary px-5 py-2 text-xs">
            Batal
          </Link>
          <button
            type="submit"
            disabled={creating}
            className="btn-primary px-6 py-2 text-xs font-semibold disabled:opacity-50"
          >
            {creating ? "Menyimpan..." : "Buat Turnamen"}
          </button>
        </div>
      </form>
    </div>
  );
}
