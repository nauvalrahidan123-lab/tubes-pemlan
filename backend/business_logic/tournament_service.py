from datetime import datetime, timedelta, timezone
import hmac
import threading
import time

from business_logic.anti_abuse import AntiAbusePolicy
from business_logic.exceptions import (
    BusinessRuleError, DuplicateRegistrationError, InvalidInputError,
    InvalidStatusTransitionError, NotFoundError, PermissionDeniedError,
    RegistrationClosedError, ResultAlreadyVerifiedError, TournamentFullError,
)
from business_logic import progression
from business_logic.formats import get_format
from business_logic.notifier import INotifier, send_notification
from business_logic.scoring import get_scoring
from business_logic.scoring.base import ScoreEntry
from models import (
    Match, MatchResult, Registration, Tournament, TournamentAnnouncement, TournamentStaff,
    UserProfile,
)
from models.entities import _generate_invite_code

# start_tournament menangani open -> ongoing
ALLOWED_TRANSITIONS = {
    "draft": {"open", "cancelled"},
    "open": {"cancelled"},
    "ongoing": {"finished", "cancelled"},
    "finished": set(),
    "cancelled": set(),
}


_AUTO_CANCEL_LOCK = threading.Lock()
_AUTO_CANCEL_LAST_RUN: dict[int, float] = {}
_AUTO_CANCEL_THROTTLE_SECONDS = 60.0


class TournamentService:
    """Aturan bisnis turnamen. Bergantung pada abstraksi, bukan implementasi konkret (DIP)."""

    def __init__(self, repo, notifier: INotifier,
                 format_resolver=get_format, scoring_resolver=get_scoring,
                 policy: AntiAbusePolicy | None = None):
        self.repo = repo
        self.notifier = notifier
        self.format_resolver = format_resolver
        self.scoring_resolver = scoring_resolver
        self.policy = policy or AntiAbusePolicy()

    def _apply_no_show_penalty_if_needed(self, user_id: int, now: datetime) -> None:
        user = self.repo.get_user(user_id)
        if user is None:
            return
        wo_losses = self.repo.count_user_wo_losses(user_id)
        strikes = wo_losses + (getattr(user, "late_cancel_count", 0) or 0)
        if strikes >= self.policy.penalty_threshold:
            until = now + timedelta(hours=self.policy.penalty_cooldown_hours)
            current_until = getattr(user, "tournament_register_blocked_until", None)
            if current_until is None or self._as_utc(current_until) < until:
                user.tournament_register_blocked_until = until
                self.repo.commit()
                send_notification(
                    self.notifier,
                    user.id,
                    f"Peringatan sportivitas: kamu terkena jeda pendaftaran turnamen selama {self.policy.penalty_cooldown_hours} jam akibat riwayat WO/pembatalan mendadak ({strikes}×).",
                    target_url="/tournaments",
                )

    def auto_cancel_expired_empty_tournaments(self, force: bool = False) -> int:
        if not force:
            try:
                bind_key = id(self.repo.db.get_bind())
            except Exception:
                bind_key = 0
            now_mono = time.monotonic()
            with _AUTO_CANCEL_LOCK:
                last = _AUTO_CANCEL_LAST_RUN.get(bind_key)
                if last is not None and (now_mono - last) < _AUTO_CANCEL_THROTTLE_SECONDS:
                    return 0
                _AUTO_CANCEL_LAST_RUN[bind_key] = now_mono

        now = datetime.now(timezone.utc)
        expired = self.repo.list_expired_open_tournaments(now)
        cancelled_count = 0
        to_notify: list[tuple[Tournament, list[Registration]]] = []
        for t in expired:
            if self.repo.count_approved_registrations(t.id) < 2:
                regs = list(self.repo.list_registrations(t.id))
                t.status = "cancelled"
                cancelled_count += 1
                to_notify.append((t, regs))
        if cancelled_count > 0:
            self.repo.commit()
            for t, regs in to_notify:
                send_notification(
                    self.notifier,
                    t.organizer_id,
                    f"Turnamen '{t.name}' dibatalkan otomatis karena melewati jadwal mulai dengan peserta kurang dari 2.",
                    target_url=f"/tournaments/{t.id}",
                )
                for reg in regs:
                    self._notify_registration(
                        reg,
                        f"Turnamen '{t.name}' dibatalkan otomatis karena peserta tidak mencukupi saat jadwal mulai.",
                    )
        return cancelled_count

    def _auto_cancel_single_if_expired(self, t: Tournament) -> None:
        if t.status != "open" or t.start_at is None:
            return
        if self._as_utc(t.start_at) > datetime.now(timezone.utc):
            return
        if self.repo.count_approved_registrations(t.id) >= 2:
            return
        regs = list(self.repo.list_registrations(t.id))
        t.status = "cancelled"
        self.repo.commit()
        send_notification(
            self.notifier,
            t.organizer_id,
            f"Turnamen '{t.name}' dibatalkan otomatis karena melewati jadwal mulai dengan peserta kurang dari 2.",
            target_url=f"/tournaments/{t.id}",
        )
        for reg in regs:
            self._notify_registration(
                reg,
                f"Turnamen '{t.name}' dibatalkan otomatis karena peserta tidak mencukupi saat jadwal mulai.",
            )

    @staticmethod
    def _as_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    # ---------- helper ----------
    def _get_tournament(self, tournament_id: int) -> Tournament:
        t = self.repo.get_tournament(tournament_id)
        if t is None:
            raise NotFoundError(f"Turnamen {tournament_id} tidak ditemukan")
        return t

    def _get_match(self, match_id: int) -> Match:
        m = self.repo.get_match(match_id)
        if m is None:
            raise NotFoundError(f"Match {match_id} tidak ditemukan")
        return m

    def _require_organizer(self, tournament: Tournament, actor_id: int) -> None:
        if tournament.organizer_id == actor_id:
            return
        actor = self.repo.get_user(actor_id)
        if actor is not None and actor.role == "admin":
            return
        raise PermissionDeniedError("Hanya organizer turnamen ini yang boleh melakukan aksi tersebut")

    def get_staff_role(self, tournament_id: int, user_id: int | None) -> str | None:
        if user_id is None:
            return None
        staff = self.repo.get_staff(tournament_id, user_id)
        return staff.staff_role if staff is not None else None

    def _require_organizer_or_co(self, tournament: Tournament, actor_id: int) -> None:
        if tournament.organizer_id == actor_id:
            return
        staff = self.repo.get_staff(tournament.id, actor_id)
        if staff is not None and staff.staff_role == "co_organizer":
            return
        actor = self.repo.get_user(actor_id)
        if actor is not None and actor.role == "admin":
            return
        raise PermissionDeniedError(
            "Hanya organizer atau co-organizer turnamen ini yang boleh melakukan aksi tersebut"
        )

    def _is_match_official(self, tournament: Tournament, actor_id: int) -> bool:
        if tournament.organizer_id == actor_id:
            return True
        staff = self.repo.get_staff(tournament.id, actor_id)
        if staff is not None and staff.staff_role in ("co_organizer", "referee"):
            return True
        actor = self.repo.get_user(actor_id)
        return actor is not None and actor.role == "admin"

    def _require_match_official(self, tournament: Tournament, actor_id: int) -> None:
        if self._is_match_official(tournament, actor_id):
            return
        raise PermissionDeniedError(
            "Hanya organizer, co-organizer, atau wasit turnamen ini yang boleh melakukan aksi tersebut"
        )

    def _notify_officials(
        self,
        tournament: Tournament,
        message: str,
        roles: tuple[str, ...] = ("co_organizer", "referee"),
    ) -> None:
        lower = message.lower()
        if any(k in lower for k in ("match", "ronde", "skor", "hasil", "verifikasi", "walkover", "dispute", "koreksi")):
            target_url = f"/tournaments/{tournament.id}?tab=bracket"
        elif any(k in lower for k in ("pendaftaran", "menunggu persetujuan")):
            target_url = f"/tournaments/{tournament.id}?tab=peserta"
        else:
            target_url = f"/tournaments/{tournament.id}"
        recipients = {tournament.organizer_id} | self.repo.list_staff_user_ids(
            tournament.id, roles=roles
        )
        for uid in recipients:
            send_notification(self.notifier, uid, message, target_url=target_url)

    def _build_roster_snapshot(self, game_id: int, members: list, guests: list) -> list[dict]:
        user_ids = [m.user_id for m in members]
        user_map = self.repo.get_users_by_ids(user_ids)
        acc_map = self.repo.get_user_game_accounts_map(user_ids, game_id)
        snapshot: list[dict] = []
        for m in members:
            u = user_map.get(m.user_id)
            acc = acc_map.get(m.user_id)
            snapshot.append(
                {
                    "user_id": m.user_id,
                    "username": u.username if u is not None else f"User #{m.user_id}",
                    "role": m.role,
                    "in_game_id": acc.in_game_id if acc is not None else None,
                    "server_id": acc.server_id if acc is not None else None,
                }
            )
        for g in guests:
            snapshot.append(
                {
                    "user_id": None,
                    "username": g.name,
                    "role": "member",
                    "in_game_id": g.in_game_id,
                    "server_id": None,
                }
            )
        return snapshot

    @staticmethod
    def _validate_custom_answers(
        registration_fields: list | None, custom_answers: dict | None
    ) -> dict | None:
        raw_answers = custom_answers or {}
        if not registration_fields:
            if not raw_answers:
                return None
            return {
                str(k).strip(): str(v).strip()
                for k, v in raw_answers.items()
                if str(k).strip() and str(v).strip()
            } or None

        cleaned: dict[str, str] = {}
        for field in registration_fields:
            key = field.get("key")
            label = field.get("label") or key
            required = bool(field.get("required"))
            val = str(raw_answers.get(key, "") or "").strip()
            if required and not val:
                raise InvalidInputError(f"Field registrasi '{label}' wajib diisi")
            if len(val) > 200:
                raise InvalidInputError(f"Jawaban untuk '{label}' maksimal 200 karakter")
            if val:
                cleaned[key] = val
        return cleaned or None

    def _advance_third_place_loser(
        self, tournament: Tournament, match: Match, loser_id: int | None, is_team: bool = False
    ) -> None:
        if (
            tournament.format != "single_elimination"
            or not getattr(tournament, "has_third_place_match", False)
            or loser_id is None
            or match.next_match_id is None
            or getattr(match, "is_third_place", False)
        ):
            return
        nxt = self.repo.get_match(match.next_match_id)
        if nxt is None or nxt.next_match_id is not None or getattr(nxt, "is_third_place", False):
            return
        third = self.repo.find_third_place_match(tournament.id)
        if third is None:
            return
        if is_team:
            if match.match_number % 2 == 1:
                third.team1_id = loser_id
            else:
                third.team2_id = loser_id
        else:
            if match.match_number % 2 == 1:
                third.player1_id = loser_id
            else:
                third.player2_id = loser_id

    def _is_team_tournament(self, tournament: Tournament) -> bool:
        game = self.repo.get_game(tournament.game_id)
        return game is not None and game.participant_type == "team"

    def _notify_team_or_user(
        self,
        is_team: bool,
        participant_id: int | None,
        message: str,
        target_url: str | None = None,
    ) -> None:
        if participant_id is None:
            return
        if is_team:
            for uid in self.repo.list_team_member_ids(participant_id):
                send_notification(self.notifier, uid, message, target_url=target_url)
        else:
            send_notification(self.notifier, participant_id, message, target_url=target_url)

    def _notify_registration(self, reg: Registration, message: str) -> None:
        target_url = f"/tournaments/{reg.tournament_id}"
        if reg.team_id is not None:
            self._notify_team_or_user(True, reg.team_id, message, target_url=target_url)
        else:
            self._notify_team_or_user(False, reg.user_id, message, target_url=target_url)

    def _points_for(self, tournament: Tournament, match: Match, s1: int, s2: int) -> dict:
        game = self.repo.get_game(tournament.game_id)
        allow_draw = tournament.format == "round_robin" or match.bracket == "group"
        try:
            strategy = self.scoring_resolver(game.scoring_type, game, allow_draw=allow_draw)
        except TypeError:
            strategy = self.scoring_resolver(game.scoring_type, game)
        if game.participant_type == "team":
            return strategy.compute_points(
                [ScoreEntry(match.team1_id, s1), ScoreEntry(match.team2_id, s2)])
        return strategy.compute_points(
            [ScoreEntry(match.player1_id, s1), ScoreEntry(match.player2_id, s2)])

    def _active_registrations(self, tournament_id: int) -> list[Registration]:
        regs = self.repo.list_registrations(tournament_id)
        return [
            r
            for r in regs
            if getattr(r, "is_active", True) and getattr(r, "approval_status", "approved") == "approved"
        ]

    def _validate_team_roster_size(self, game, team_id: int) -> list:
        members = self.repo.list_team_members(team_id)
        guests = self.repo.list_team_guests(team_id)
        total = len(members) + len(guests)
        maximum = game.roster_limit
        if total < game.team_size or total > maximum:
            raise BusinessRuleError(
                f"Jumlah anggota tim harus antara {game.team_size} dan {maximum} orang"
            )
        return members

    def _selected_roster_snapshot(
        self, game, team_id: int, starter_user_ids=None, substitute_user_ids=None,
        starter_guest_ids=None, substitute_guest_ids=None,
    ) -> list[dict]:
        members = self.repo.list_team_members(team_id)
        guests = self.repo.list_team_guests(team_id)
        member_ids = {m.user_id for m in members}
        guest_ids = {g.id for g in guests}
        all_ids = (starter_user_ids or []) + (substitute_user_ids or [])
        all_guest_ids = (starter_guest_ids or []) + (substitute_guest_ids or [])
        if len(all_ids) != len(set(all_ids)) or len(all_guest_ids) != len(set(all_guest_ids)):
            raise BusinessRuleError("Pemain tidak boleh dipilih lebih dari satu kali")
        if set(all_ids) - member_ids or set(all_guest_ids) - guest_ids:
            raise BusinessRuleError("Lineup hanya boleh berisi anggota tim yang terdaftar")

        # Jika klien lama belum mengirim pilihan, bentuk lineup default secara deterministik.
        if not any((starter_user_ids, substitute_user_ids, starter_guest_ids, substitute_guest_ids)):
            ordered = [("user", m.user_id) for m in members] + [("guest", g.id) for g in guests]
            starters = ordered[:game.team_size]
            substitutes = ordered[game.team_size:]
            starter_user_ids = [value for kind, value in starters if kind == "user"]
            starter_guest_ids = [value for kind, value in starters if kind == "guest"]
            substitute_user_ids = [value for kind, value in substitutes if kind == "user"]
            substitute_guest_ids = [value for kind, value in substitutes if kind == "guest"]

        starters = len(starter_user_ids or []) + len(starter_guest_ids or [])
        substitutes = len(substitute_user_ids or []) + len(substitute_guest_ids or [])
        maximum = game.roster_limit
        if starters != game.team_size:
            raise BusinessRuleError(f"Pilih tepat {game.team_size} pemain inti")
        if starters + substitutes > maximum:
            raise BusinessRuleError(f"Maksimal roster {maximum} pemain, termasuk cadangan")

        if len(starter_user_ids or []) < game.min_accounts:
            raise BusinessRuleError(
                f"Minimal {game.min_accounts} pemain inti harus anggota berakun"
            )

        user_ids = list(starter_user_ids or []) + list(substitute_user_ids or [])
        user_map = self.repo.get_users_by_ids(user_ids)
        acc_map = self.repo.get_user_game_accounts_map(user_ids, game.id)
        roles = {uid: "starter" for uid in (starter_user_ids or [])}
        roles.update({uid: "substitute" for uid in (substitute_user_ids or [])})
        guest_roles = {gid: "starter" for gid in (starter_guest_ids or [])}
        guest_roles.update({gid: "substitute" for gid in (substitute_guest_ids or [])})
        snapshot = []
        for uid in user_ids:
            user = user_map.get(uid)
            account = acc_map.get(uid)
            member = next((m for m in members if m.user_id == uid), None)
            snapshot.append({
                "user_id": uid,
                "username": user.username if user is not None else f"User #{uid}",
                "role": roles[uid],
                "team_role": member.role if member is not None else "member",
                "in_game_id": account.in_game_id if account is not None else None,
                "server_id": account.server_id if account is not None else None,
            })
        for guest in guests:
            if guest.id in guest_roles:
                snapshot.append({
                    "user_id": None, "guest_id": guest.id, "username": guest.name,
                    "role": guest_roles[guest.id], "team_role": "guest",
                    "in_game_id": guest.in_game_id, "server_id": None,
                })
        return snapshot

    def _match_side(self, is_team: bool, match: Match, user_id: int) -> int | None:
        if is_team:
            if match.team1_id is not None and user_id in self.repo.list_team_member_ids(match.team1_id):
                return 1
            if match.team2_id is not None and user_id in self.repo.list_team_member_ids(match.team2_id):
                return 2
            return None
        if match.player1_id == user_id:
            return 1
        if match.player2_id == user_id:
            return 2
        return None

    def _resolve_participant_registration(
        self, tournament: Tournament, actor_id: int, team_id: int | None = None
    ) -> Registration:
        game = self.repo.get_game(tournament.game_id)
        if game.participant_type == "team":
            if team_id is not None:
                team = self.repo.get_team(team_id)
                if team is None:
                    raise NotFoundError(f"Tim {team_id} tidak ditemukan")
                if team.leader_id != actor_id:
                    raise PermissionDeniedError("Hanya kapten tim yang boleh melakukan aksi ini")
                reg = self.repo.find_team_registration(tournament.id, team_id)
                if reg is None:
                    raise NotFoundError("Tim belum terdaftar di turnamen ini")
                return reg
            team_regs = self.repo.find_user_team_registrations_in_tournament(tournament.id, actor_id)
            if not team_regs:
                raise NotFoundError("Kamu tidak memiliki tim terdaftar di turnamen ini")
            reg = team_regs[0]
            team = self.repo.get_team(reg.team_id)
            if team is None or team.leader_id != actor_id:
                raise PermissionDeniedError("Hanya kapten tim yang boleh melakukan aksi ini")
            return reg
        reg = self.repo.find_registration(tournament.id, actor_id)
        if reg is None:
            raise NotFoundError("Kamu belum terdaftar di turnamen ini")
        return reg

    def _advance_winner(self, match: Match, winner_id: int, is_team: bool = False) -> None:
        progression.push(self.repo, match, winner_id, is_team)

    # ---------- use case ----------
    def create_tournament(self, organizer_id: int, game_id: int, name: str, format_name: str,
                          max_participants: int, description: str | None = None,
                          rules: str | None = None, start_at=None,
                          registration_close_at=None, total_rounds: int = 3,
                          has_third_place_match: bool = False,
                          is_private: bool = False,
                          join_code: str | None = None,
                          require_approval: bool = False,
                          allow_waitlist: bool = False,
                          registration_fields: list | None = None) -> Tournament:
        name = (name or "").strip()
        if len(name) < 3:                                   # aturan bisnis 1
            raise InvalidInputError("Nama turnamen minimal 3 karakter")
        if max_participants < 2:
            raise InvalidInputError("Slot peserta minimal 2")
        if format_name == "battle_royale_points" and not (1 <= total_rounds <= 12):
            raise InvalidInputError("total_rounds Battle Royale harus antara 1 dan 12")
        if (
            registration_close_at is not None
            and start_at is not None
            and self._as_utc(registration_close_at) > self._as_utc(start_at)
        ):
            raise InvalidInputError("Waktu tutup pendaftaran tidak boleh melewati waktu mulai turnamen")
        organizer = self.repo.get_user(organizer_id)
        if organizer is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if self.policy.strict_guards and organizer.role != "admin":
            if (
                self.repo.count_active_tournaments_by_organizer(organizer_id)
                >= self.policy.max_active_tournaments_per_user
            ):
                raise BusinessRuleError(
                    f"Maksimal {self.policy.max_active_tournaments_per_user} turnamen aktif (draft/open/ongoing) secara bersamaan"
                )
            if not is_private:
                if not getattr(organizer, "email_verified", False):
                    raise BusinessRuleError(
                        "Verifikasi email kamu di halaman Profil terlebih dahulu sebelum membuat turnamen publik"
                    )
                prof = self.repo.get_user_profile(organizer_id)
                has_profile_name = bool(prof is not None and (prof.display_name or "").strip())
                if not has_profile_name and not self.repo.has_any_game_account(organizer_id):
                    raise BusinessRuleError(
                        "Lengkapi nama tampilan atau akun game (IGN) di halaman Profil sebelum membuat turnamen publik"
                    )
        game = self.repo.get_game(game_id)
        if game is None:
            raise NotFoundError(f"Game {game_id} tidak ditemukan")
        self.format_resolver(format_name)                   # validasi nama format
        if format_name == "battle_royale_points" and game.scoring_type != "battle_royale_points":
            raise InvalidInputError(
                "Format battle_royale_points hanya untuk game dengan scoring_type battle_royale_points"
            )
        if format_name in ("single_elimination", "round_robin", "double_elimination",
                           "swiss_system", "multistage") and game.scoring_type not in (
            "win_loss",
            "round_score",
        ):
            raise InvalidInputError(
                f"Format '{format_name}' hanya kompatibel dengan scoring_type win_loss atau round_score"
            )

        clean_join_code: str | None = None
        if is_private:
            clean_join_code = (join_code or "").strip() or _generate_invite_code(8)
            if len(clean_join_code) < 4 or len(clean_join_code) > 32:
                raise InvalidInputError("join_code turnamen privat wajib 4-32 karakter")

        fields_data = None
        if registration_fields:
            fields_data = [
                f.model_dump() if hasattr(f, "model_dump") else dict(f)
                for f in registration_fields
            ]

        t = Tournament(
            name=name,
            description=description,
            rules=rules,
            game_id=game_id,
            organizer_id=organizer_id,
            format=format_name,
            max_participants=max_participants,
            start_at=start_at,
            registration_close_at=registration_close_at,
            total_rounds=total_rounds if format_name == "battle_royale_points" else 3,
            has_third_place_match=bool(has_third_place_match)
            if format_name == "single_elimination"
            else False,
            is_private=bool(is_private),
            join_code=clean_join_code,
            require_approval=bool(require_approval),
            allow_waitlist=bool(allow_waitlist),
            registration_fields=fields_data,
        )
        self.repo.add(t)
        self.repo.commit()
        return t

    def change_status(
        self,
        tournament_id: int,
        actor_id: int,
        new_status: str,
        reason: str | None = None,
    ) -> Tournament:
        t = self._get_tournament(tournament_id)
        self._require_organizer_or_co(t, actor_id)
        if new_status not in ALLOWED_TRANSITIONS.get(t.status, set()):
            raise InvalidStatusTransitionError(
                f"Status tidak bisa berubah dari '{t.status}' ke '{new_status}'")
        if new_status == "cancelled":
            reason_clean = (reason or "").strip()
            if len(reason_clean) < 5 or len(reason_clean) > 300:
                raise InvalidInputError("Alasan pembatalan turnamen wajib 5-300 karakter")
        else:
            reason_clean = None
        if t.status == "ongoing" and new_status == "finished":
            matches = self.repo.list_matches(t.id)
            if not matches or not all(m.status == "verified" for m in matches):
                raise BusinessRuleError(
                    "Semua match harus berstatus verified sebelum turnamen diselesaikan"
                )
        t.status = new_status
        self.repo.commit()
        if new_status == "cancelled":
            for reg in self.repo.list_registrations(t.id):
                self._notify_registration(
                    reg,
                    f"Turnamen '{t.name}' dibatalkan. Alasan: {reason_clean}",
                )
        return t

    def register(self, tournament_id: int, user_id: int, in_game_id: str | None = None,
                 team_id: int | None = None, join_code: str | None = None,
                 custom_answers: dict | None = None, starter_user_ids=None,
                 substitute_user_ids=None, starter_guest_ids=None, substitute_guest_ids=None) -> Registration:
        t = self.repo.get_tournament_for_update(tournament_id)
        if t is None:
            raise NotFoundError(f"Turnamen {tournament_id} tidak ditemukan")
        if t.status != "open":                              # aturan bisnis 2
            raise RegistrationClosedError("Pendaftaran belum dibuka atau sudah ditutup")
        if t.registration_close_at is not None:
            if datetime.now(timezone.utc) >= self._as_utc(t.registration_close_at):
                raise RegistrationClosedError("Batas waktu pendaftaran turnamen telah berakhir")
        actor = self.repo.get_user(user_id)
        if actor is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if actor.role == "admin":
            raise PermissionDeniedError("Admin dilarang mendaftar sebagai peserta turnamen")
        blocked_until = getattr(actor, "tournament_register_blocked_until", None)
        if blocked_until is not None and self._as_utc(blocked_until) > datetime.now(timezone.utc):
            raise BusinessRuleError(
                "Akun kamu sedang dalam masa jeda pendaftaran turnamen karena riwayat WO/pembatalan mendadak"
            )
        if self.policy.strict_guards and not self.repo.has_game_account(user_id, t.game_id):
            raise BusinessRuleError(
                "Lengkapi akun game (IGN) untuk game ini di halaman Profil sebelum mendaftar turnamen"
            )
        if t.organizer_id == user_id:
            raise PermissionDeniedError("Organizer dilarang mendaftar di turnamen buatannya sendiri")
        if self.repo.get_staff(t.id, user_id) is not None:
            raise PermissionDeniedError("Staf turnamen dilarang mendaftar di turnamen yang dikelola")

        if getattr(t, "is_private", False):
            submitted_code = (join_code or "").strip()
            expected_code = getattr(t, "join_code", None) or ""
            if not submitted_code or not hmac.compare_digest(submitted_code, expected_code):
                raise PermissionDeniedError("Kode undangan (join_code) turnamen privat tidak valid")

        cleaned_answers = self._validate_custom_answers(
            getattr(t, "registration_fields", None), custom_answers
        )

        existing_team_registration = (
            self.repo.find_team_registration(t.id, team_id) if team_id is not None else None
        )
        if (
            existing_team_registration is not None
            and existing_team_registration.approval_status != "rejected"
        ):
            # Perubahan lineup tidak mengambil slot pendaftaran baru.
            approval_status = existing_team_registration.approval_status
        else:
            approved_count = self.repo.count_approved_registrations(t.id)
            if approved_count < t.max_participants:
                approval_status = "pending" if getattr(t, "require_approval", False) else "approved"
            elif getattr(t, "allow_waitlist", False):
                approval_status = "waitlisted"
            else:
                raise TournamentFullError("Slot turnamen sudah penuh")

        game = self.repo.get_game(t.game_id)
        in_game_id = (in_game_id or "").strip() or None

        if game.participant_type == "team":
            if team_id is None:
                raise BusinessRuleError("Turnamen tim membutuhkan team_id untuk pendaftaran")
            team = self.repo.get_team(team_id)
            if team is None:
                raise NotFoundError(f"Tim {team_id} tidak ditemukan")
            if team.leader_id != user_id:
                raise PermissionDeniedError("Hanya kapten tim yang boleh mendaftarkan tim ke turnamen")
            if team.game_id != t.game_id:
                raise BusinessRuleError("Game tim harus sama dengan game turnamen")
            members = self._validate_team_roster_size(game, team.id)
            for member in members:
                if member.user_id == t.organizer_id:
                    raise PermissionDeniedError(
                        "Organizer turnamen tidak boleh ikut bertanding di turnamen buatannya sendiri"
                    )
                if self.repo.get_staff(t.id, member.user_id) is not None:
                    raise PermissionDeniedError(
                        "Tim yang memiliki anggota staf turnamen tidak boleh mendaftar di turnamen ini"
                    )
                member_user = self.repo.get_user(member.user_id)
                if member_user is not None and member_user.role == "admin":
                    raise PermissionDeniedError("Tim yang memiliki anggota admin tidak boleh mendaftar turnamen")
            existing = self.repo.find_team_registration(t.id, team.id)
            if existing is not None and existing.approval_status != "rejected":
                lineup_supplied = any(value is not None for value in (
                    starter_user_ids, substitute_user_ids, starter_guest_ids, substitute_guest_ids
                ))
                if lineup_supplied:
                    existing.roster_snapshot = self._selected_roster_snapshot(
                        game, team.id, starter_user_ids, substitute_user_ids,
                        starter_guest_ids, substitute_guest_ids,
                    )
                    self.repo.commit()
                    return existing
                raise DuplicateRegistrationError("Tim ini sudah terdaftar di turnamen ini")
            conflicts = self.repo.find_conflicting_team_member_ids(
                t.id, {m.user_id for m in members}
            )
            if conflicts:
                raise BusinessRuleError(
                    "Salah satu anggota tim sudah terdaftar di tim lain pada turnamen ini"
                )
            roster_snapshot = self._selected_roster_snapshot(
                game, team.id, starter_user_ids, substitute_user_ids,
                starter_guest_ids, substitute_guest_ids,
            )
            if in_game_id is None:
                leader_acc = self.repo.get_user_game_account(user_id, t.game_id)
                if leader_acc is not None:
                    in_game_id = leader_acc.in_game_id
            if existing is not None:
                existing.in_game_id = in_game_id
                existing.approval_status = approval_status
                existing.is_active = True
                existing.custom_answers = cleaned_answers
                existing.roster_snapshot = roster_snapshot
                reg = existing
            else:
                reg = self.repo.add(
                    Registration(
                        tournament_id=t.id,
                        user_id=None,
                        team_id=team.id,
                        in_game_id=in_game_id,
                        approval_status=approval_status,
                        custom_answers=cleaned_answers,
                        roster_snapshot=roster_snapshot,
                    )
                )
            self.repo.commit()
            if approval_status == "pending":
                self._notify_registration(
                    reg, f"Pendaftaran tim '{team.name}' di '{t.name}' menunggu persetujuan panitia"
                )
                self._notify_officials(
                    t,
                    f"Pendaftaran tim '{team.name}' di '{t.name}' menunggu persetujuan",
                    roles=("co_organizer",),
                )
            elif approval_status == "waitlisted":
                self._notify_registration(
                    reg, f"Slot penuh. Tim '{team.name}' masuk daftar tunggu (waitlist) di '{t.name}'"
                )
            else:
                self._notify_registration(
                    reg, f"Tim '{team.name}' berhasil didaftarkan ke turnamen '{t.name}'"
                )
            return reg

        if team_id is not None:
            raise BusinessRuleError("Turnamen individu tidak menerima pendaftaran tim")
        existing = self.repo.find_registration(t.id, user_id)
        if existing is not None and existing.approval_status != "rejected":
            raise DuplicateRegistrationError("Kamu sudah terdaftar di turnamen ini")
        if in_game_id is None:
            acc = self.repo.get_user_game_account(user_id, t.game_id)
            if acc is not None:
                in_game_id = acc.in_game_id

        if existing is not None:
            existing.in_game_id = in_game_id
            existing.approval_status = approval_status
            existing.is_active = True
            existing.custom_answers = cleaned_answers
            existing.roster_snapshot = None
            reg = existing
        else:
            reg = self.repo.add(
                Registration(
                    tournament_id=t.id,
                    user_id=user_id,
                    in_game_id=in_game_id,
                    approval_status=approval_status,
                    custom_answers=cleaned_answers,
                )
            )
        self.repo.commit()
        if approval_status == "pending":
            self._notify_registration(
                reg, f"Pendaftaran ke turnamen '{t.name}' menunggu persetujuan panitia"
            )
            self._notify_officials(
                t,
                f"Pendaftaran '{actor.username}' di '{t.name}' menunggu persetujuan",
                roles=("co_organizer",),
            )
        elif approval_status == "waitlisted":
            self._notify_registration(
                reg, f"Slot penuh. Kamu masuk daftar tunggu (waitlist) turnamen '{t.name}'"
            )
        else:
            self._notify_registration(reg, f"Pendaftaran ke turnamen '{t.name}' berhasil")
        return reg

    def cancel_registration(
        self, tournament_id: int, actor_id: int, team_id: int | None = None
    ) -> Registration | None:
        t = self.repo.get_tournament_for_update(tournament_id)
        if t is None:
            raise NotFoundError(f"Turnamen {tournament_id} tidak ditemukan")
        if t.status != "open":
            raise BusinessRuleError("Pendaftaran hanya dapat dibatalkan saat status open")
        reg = self._resolve_participant_registration(t, actor_id, team_id=team_id)
        was_approved = getattr(reg, "approval_status", "approved") == "approved"
        now = datetime.now(timezone.utc)
        is_late_cancel = False
        if t.start_at is not None:
            secs_left = (self._as_utc(t.start_at) - now).total_seconds()
            if 0 < secs_left <= self.policy.late_cancel_window_hours * 3600:
                is_late_cancel = True
        self.repo.delete(reg)

        if is_late_cancel:
            actor = self.repo.get_user(actor_id)
            if actor is not None:
                actor.late_cancel_count = (getattr(actor, "late_cancel_count", 0) or 0) + 1

        promoted: Registration | None = None
        if (
            was_approved
            and getattr(t, "allow_waitlist", False)
            and not getattr(t, "require_approval", False)
        ):
            nxt = self.repo.find_next_waitlisted_registration(t.id)
            if nxt is not None:
                nxt.approval_status = "approved"
                promoted = nxt
        self.repo.commit()
        if is_late_cancel:
            self._apply_no_show_penalty_if_needed(actor_id, now)
        if promoted is not None:
            self._notify_registration(
                promoted,
                f"Selamat! Kamu dipromosikan dari waitlist ke peserta resmi turnamen '{t.name}'",
            )
        return promoted

    def approve_registration(self, registration_id: int, actor_id: int) -> tuple[Registration, dict]:
        reg = self.repo.get_registration(registration_id)
        if reg is None:
            raise NotFoundError(f"Pendaftaran {registration_id} tidak ditemukan")
        t = self.repo.get_tournament_for_update(reg.tournament_id)
        if t is None:
            raise NotFoundError(f"Turnamen {reg.tournament_id} tidak ditemukan")
        self._require_organizer_or_co(t, actor_id)
        if t.status != "open":
            raise BusinessRuleError("Persetujuan pendaftaran hanya saat status open")
        if reg.approval_status not in ("pending", "waitlisted"):
            raise BusinessRuleError(
                f"Pendaftaran berstatus '{reg.approval_status}' tidak dapat disetujui"
            )
        if self.repo.count_approved_registrations(t.id) >= t.max_participants:
            raise TournamentFullError("Slot peserta turnamen sudah penuh")
        old_status = reg.approval_status
        reg.approval_status = "approved"
        reg.is_active = True
        self.repo.commit()
        self._notify_registration(
            reg, f"Pendaftaran kamu di turnamen '{t.name}' telah disetujui panitia!"
        )
        return reg, {
            "old_value": {"approval_status": old_status},
            "new_value": {"approval_status": "approved"},
        }

    def reject_registration(
        self, registration_id: int, actor_id: int, reason: str
    ) -> tuple[Registration, dict]:
        reg = self.repo.get_registration(registration_id)
        if reg is None:
            raise NotFoundError(f"Pendaftaran {registration_id} tidak ditemukan")
        t = self._get_tournament(reg.tournament_id)
        self._require_organizer_or_co(t, actor_id)
        reason_clean = (reason or "").strip()
        if len(reason_clean) < 5 or len(reason_clean) > 300:
            raise InvalidInputError("Alasan penolakan wajib 5-300 karakter")
        if reg.approval_status not in ("pending", "waitlisted"):
            raise BusinessRuleError(
                f"Pendaftaran berstatus '{reg.approval_status}' tidak dapat ditolak"
            )
        old_status = reg.approval_status
        reg.approval_status = "rejected"
        reg.is_active = False
        self.repo.commit()
        self._notify_registration(
            reg, f"Pendaftaran kamu di turnamen '{t.name}' ditolak. Alasan: {reason_clean}"
        )
        return reg, {
            "old_value": {"approval_status": old_status},
            "new_value": {"approval_status": "rejected"},
            "reason": reason_clean,
        }

    def start_tournament(self, tournament_id: int, actor_id: int) -> Tournament:
        t = self._get_tournament(tournament_id)
        self._require_organizer_or_co(t, actor_id)
        if t.status != "open":
            raise InvalidStatusTransitionError("Turnamen hanya bisa dimulai dari status open")
        all_regs = self.repo.list_registrations(t.id)
        approved_regs = [r for r in all_regs if getattr(r, "approval_status", "approved") == "approved"]
        registrations = [r for r in approved_regs if getattr(r, "is_active", True)]
        if len(registrations) < 2:
            raise BusinessRuleError("Minimal 2 peserta untuk memulai turnamen")

        game = self.repo.get_game(t.game_id)
        is_team = game is not None and game.participant_type == "team"
        if is_team:
            for r in registrations:
                if r.team_id is not None:
                    self._validate_team_roster_size(game, r.team_id)

        active_ids = {r.id for r in registrations}
        for r in all_regs:
            if r.id not in active_ids:
                r.is_active = False

        participant_ids = [r.team_id if is_team else r.user_id for r in registrations]
        if t.format == "battle_royale_points":
            try:
                fmt = self.format_resolver(t.format, total_rounds=t.total_rounds)
            except TypeError:
                fmt = self.format_resolver(t.format)
        elif t.format == "single_elimination":
            try:
                fmt = self.format_resolver(
                    t.format, has_third_place_match=bool(getattr(t, "has_third_place_match", False))
                )
            except TypeError:
                fmt = self.format_resolver(t.format)
        else:
            fmt = self.format_resolver(t.format)
        plans = fmt.generate_matches(participant_ids)

        created = progression.add_plans(self.repo, t.id, plans, is_team)

        if t.format == "double_elimination":
            progression.settle_byes(self.repo, t.id, is_team)
        for match in created:                                # bye ronde 1: lolos otomatis
            if t.format == "double_elimination" or match.round_number != 1:
                continue
            if is_team:
                if (match.team1_id is None) != (match.team2_id is None):
                    winner = match.team1_id or match.team2_id
                    match.winner_team_id = winner
                    match.status = "verified"
                    self._advance_winner(match, winner, is_team=True)
            elif (match.player1_id is None) != (match.player2_id is None):
                winner = match.player1_id or match.player2_id
                match.winner_id = winner
                match.status = "verified"
                self._advance_winner(match, winner, is_team=False)

        t.status = "ongoing"
        self.repo.commit()
        for r in registrations:
            self._notify_registration(r, f"Turnamen '{t.name}' dimulai")
        return t

    def _merge_evidence(
        self, evidence_url: str | None = None, evidence_urls: list[str] | None = None
    ) -> tuple[str | None, list[str]]:
        urls: list[str] = []
        for item in [evidence_url, *(evidence_urls or [])]:
            if item and item not in urls:
                urls.append(item)
        return (urls[0] if urls else None), urls

    def require_match_evidence_uploader(self, match_id: int, actor_id: int) -> None:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        if t.status != "ongoing":
            raise BusinessRuleError("Upload bukti hanya diizinkan saat turnamen sedang berlangsung")
        is_team = self._is_team_tournament(t)
        if self._match_side(is_team, match, actor_id) is not None:
            return
        self._require_match_official(t, actor_id)

    def report_result(self, match_id: int, reporter_id: int, score_p1: int, score_p2: int,
                      evidence_url: str | None = None,
                      evidence_urls: list[str] | None = None) -> MatchResult:
        primary_evidence, merged_urls = self._merge_evidence(evidence_url, evidence_urls)
        match = self._get_match(match_id)
        if match.status == "verified":                       # aturan bisnis 4
            raise ResultAlreadyVerifiedError("Hasil sudah diverifikasi dan tidak bisa diubah")
        if match.status == "disputed":
            raise BusinessRuleError("Match sedang dalam status sengketa dan menunggu keputusan organizer")
        t = self._get_tournament(match.tournament_id)
        if t.status != "ongoing":
            raise BusinessRuleError("Turnamen belum berjalan")
        is_team = self._is_team_tournament(t)
        is_official = self._is_match_official(t, reporter_id)
        is_bye_slot = (
            (match.team1_id is None) != (match.team2_id is None)
            if is_team
            else (match.player1_id is None) != (match.player2_id is None)
        )
        if is_team:
            if match.team1_id is None or match.team2_id is None:
                if not (is_official and match.round_number == 1 and is_bye_slot):
                    raise BusinessRuleError("Lawan belum ditentukan")
            reporter_side = self._match_side(True, match, reporter_id)
            if reporter_side is None and not is_official:
                raise PermissionDeniedError("Hanya anggota tim yang bertanding yang boleh melaporkan hasil")
        else:
            if match.player1_id is None or match.player2_id is None:
                if not (is_official and match.round_number == 1 and is_bye_slot):
                    raise BusinessRuleError("Lawan belum ditentukan")
            reporter_side = self._match_side(False, match, reporter_id)
            if reporter_side is None and not is_official:
                raise PermissionDeniedError("Hanya peserta pertandingan yang boleh melaporkan hasil")

        if is_official and match.round_number == 1 and is_bye_slot:
            sole_winner = (match.team1_id or match.team2_id) if is_team else (match.player1_id or match.player2_id)
            result_details = {"evidence_urls": merged_urls} if merged_urls else None
            result = self.repo.add(MatchResult(match_id=match.id, reported_by=reporter_id,
                                               score_p1=score_p1, score_p2=score_p2,
                                               evidence_url=primary_evidence,
                                               details=result_details))
            if is_team:
                match.winner_team_id = sole_winner
            else:
                match.winner_id = sole_winner
            match.status = "verified"
            self._advance_winner(match, sole_winner, is_team=is_team)
            self.repo.commit()
            return result

        self._points_for(t, match, score_p1, score_p2)       # validasi skor lewat strategy

        if reporter_side is None and is_official:
            result_details = {"evidence_urls": merged_urls} if merged_urls else None
            result = self.repo.add(MatchResult(match_id=match.id, reported_by=reporter_id,
                                               score_p1=score_p1, score_p2=score_p2,
                                               evidence_url=primary_evidence,
                                               details=result_details))
            match.status = "reported"
            self.repo.commit()
            self.verify_result(match.id, reporter_id)
            return result

        if match.status == "reported":
            prev = self.repo.latest_result(match.id)
            if prev is not None:
                prev_side = self._match_side(is_team, match, prev.reported_by)
                if prev_side == reporter_side:
                    raise BusinessRuleError(
                        "Laporan hasil sudah dikirim dan sedang menunggu verifikasi"
                    )
                if prev.score_p1 == score_p1 and prev.score_p2 == score_p2:
                    prev.details = {
                        **(prev.details or {}),
                        "confirmed": True,
                        "confirmed_by": reporter_id,
                    }
                    self.repo.commit()
                    self._notify_officials(
                        t,
                        f"Kedua pihak sepakat pada hasil match #{match.id}, siap diverifikasi",
                    )
                    return prev
                dispute_details = {"dispute": True}
                if merged_urls:
                    dispute_details["evidence_urls"] = merged_urls
                dispute_result = self.repo.add(
                    MatchResult(
                        match_id=match.id,
                        reported_by=reporter_id,
                        score_p1=score_p1,
                        score_p2=score_p2,
                        evidence_url=primary_evidence,
                        details=dispute_details,
                    )
                )
                match.status = "disputed"
                self.repo.commit()
                self._notify_officials(
                    t,
                    f"[PRIORITAS] Sengketa skor pada match #{match.id}, mohon tinjau kedua bukti",
                )
                return dispute_result

        result_details = {"evidence_urls": merged_urls} if merged_urls else None
        result = self.repo.add(MatchResult(match_id=match.id, reported_by=reporter_id,
                                           score_p1=score_p1, score_p2=score_p2,
                                           evidence_url=primary_evidence,
                                           details=result_details))
        match.status = "reported"
        self.repo.commit()
        self._notify_officials(t, f"Hasil match #{match.id} menunggu verifikasi")
        return result

    def confirm_result(self, match_id: int, actor_id: int) -> MatchResult:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        if t.status != "ongoing":
            raise BusinessRuleError("Turnamen belum berjalan")
        if match.status != "reported":
            raise BusinessRuleError("Konfirmasi hanya bisa dilakukan saat match berstatus reported")
        is_team = self._is_team_tournament(t)
        actor_side = self._match_side(is_team, match, actor_id)
        if actor_side is None:
            raise PermissionDeniedError("Hanya lawan bertanding yang boleh mengonfirmasi hasil")
        prev = self.repo.latest_result(match.id)
        if prev is None:
            raise BusinessRuleError("Belum ada laporan hasil untuk dikonfirmasi")
        if self._match_side(is_team, match, prev.reported_by) == actor_side:
            raise BusinessRuleError("Tidak dapat mengonfirmasi laporan dari pihak sendiri")
        if (prev.details or {}).get("confirmed"):
            raise BusinessRuleError("Hasil pertandingan sudah dikonfirmasi lawan")
        prev.details = {**(prev.details or {}), "confirmed": True, "confirmed_by": actor_id}
        self.repo.commit()
        self._notify_officials(
            t,
            f"Hasil match #{match.id} telah dikonfirmasi kedua pihak dan siap diverifikasi",
        )
        return prev

    def verify_result(self, match_id: int, actor_id: int) -> Match:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_match_official(t, actor_id)
        if match.status == "verified":
            raise ResultAlreadyVerifiedError("Hasil sudah diverifikasi")
        if match.status == "disputed":
            raise BusinessRuleError(
                "Match sedang disputed; gunakan reject, walkover, atau koreksi skor untuk menyelesaikannya"
            )
        if match.status != "reported":
            raise BusinessRuleError("Belum ada laporan hasil untuk match ini")
        result = self.repo.latest_result(match.id)
        if result is None:
            raise BusinessRuleError("Belum ada laporan hasil untuk match ini")

        is_team = self._is_team_tournament(t)
        points = self._points_for(t, match, result.score_p1, result.score_p2)
        if result.score_p1 == result.score_p2:
            if t.format != "round_robin" and match.bracket != "group":
                raise InvalidInputError("Hasil seri hanya diperbolehkan pada format round_robin")
            winner = None
        else:
            winner = max(points, key=points.get)

        if is_team:
            match.winner_team_id = winner
        else:
            match.winner_id = winner
        match.status = "verified"
        result.verified = True
        result.verified_by = actor_id
        if winner is not None:
            self._advance_winner(match, winner, is_team=is_team)
            if is_team:
                loser = match.team2_id if winner == match.team1_id else match.team1_id
            else:
                loser = match.player2_id if winner == match.player1_id else match.player1_id
            self._advance_third_place_loser(t, match, loser, is_team=is_team)
        progression.after_verified(self.repo, t, match, is_team)
        self.repo.commit()
        participants = (match.team1_id, match.team2_id) if is_team else (match.player1_id, match.player2_id)
        for pid in participants:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Hasil match #{match.id} telah diverifikasi",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )
        return match

    def reject_result(self, match_id: int, actor_id: int, reason: str) -> tuple[Match, dict]:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_match_official(t, actor_id)
        if t.status != "ongoing":
            raise BusinessRuleError("Penolakan laporan hanya diizinkan saat turnamen berstatus ongoing")
        if match.status not in ("reported", "disputed"):
            raise BusinessRuleError("Hanya match berstatus reported atau disputed yang dapat ditolak")
        reason = (reason or "").strip()
        if len(reason) < 5 or len(reason) > 300:
            raise InvalidInputError("Alasan penolakan wajib 5-300 karakter")

        old_status = match.status
        match.status = "pending"
        self.repo.commit()

        is_team = self._is_team_tournament(t)
        participants = (match.team1_id, match.team2_id) if is_team else (match.player1_id, match.player2_id)
        for pid in participants:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Laporan hasil match #{match.id} ditolak organizer. Alasan: {reason}",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )
        details = {
            "old_value": {"status": old_status},
            "new_value": {"status": "pending"},
            "reason": reason,
        }
        return match, details

    def walkover_match(
        self,
        match_id: int,
        actor_id: int,
        winner_id: int | None,
        winner_team_id: int | None,
        reason: str,
    ) -> tuple[Match, dict]:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_match_official(t, actor_id)
        if t.format == "battle_royale_points":
            raise BusinessRuleError("Walkover hanya untuk match 1 lawan 1")
        if t.status != "ongoing":
            raise BusinessRuleError("Walkover hanya diizinkan saat turnamen berstatus ongoing")
        if match.status == "verified":
            raise ResultAlreadyVerifiedError("Match sudah berstatus verified")
        reason = (reason or "").strip()
        if len(reason) < 5 or len(reason) > 300:
            raise InvalidInputError("Alasan walkover wajib 5-300 karakter")

        is_team = self._is_team_tournament(t)
        if is_team:
            if match.team1_id is None or match.team2_id is None:
                raise BusinessRuleError("Peserta pertandingan belum lengkap")
            if winner_team_id not in (match.team1_id, match.team2_id):
                raise InvalidInputError("winner_team_id harus salah satu tim di match ini")
            chosen_winner = winner_team_id
        else:
            if match.player1_id is None or match.player2_id is None:
                raise BusinessRuleError("Peserta pertandingan belum lengkap")
            if winner_id not in (match.player1_id, match.player2_id):
                raise InvalidInputError("winner_id harus salah satu peserta di match ini")
            chosen_winner = winner_id

        old_status = match.status
        self.repo.add(
            MatchResult(
                match_id=match.id,
                reported_by=actor_id,
                score_p1=0,
                score_p2=0,
                details={"walkover": True, "reason": reason},
                verified=True,
                verified_by=actor_id,
            )
        )
        if is_team:
            match.winner_team_id = chosen_winner
        else:
            match.winner_id = chosen_winner
        match.status = "verified"
        if t.format != "round_robin":
            self._advance_winner(match, chosen_winner, is_team=is_team)
            if is_team:
                loser = match.team2_id if chosen_winner == match.team1_id else match.team1_id
            else:
                loser = match.player2_id if chosen_winner == match.player1_id else match.player1_id
            self._advance_third_place_loser(t, match, loser, is_team=is_team)
        progression.after_verified(self.repo, t, match, is_team)
        self.repo.commit()

        now = datetime.now(timezone.utc)
        if is_team:
            loser_team = match.team2_id if chosen_winner == match.team1_id else match.team1_id
            if loser_team is not None:
                for uid in self.repo.list_team_member_ids(loser_team):
                    self._apply_no_show_penalty_if_needed(uid, now)
        else:
            loser_user = match.player2_id if chosen_winner == match.player1_id else match.player1_id
            if loser_user is not None:
                self._apply_no_show_penalty_if_needed(loser_user, now)

        participants = (match.team1_id, match.team2_id) if is_team else (match.player1_id, match.player2_id)
        for pid in participants:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Match #{match.id} diputuskan Walkover (WO). Alasan: {reason}",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )
        details = {
            "old_value": {"status": old_status},
            "new_value": {
                "status": "verified",
                "winner_id": match.winner_id,
                "winner_team_id": match.winner_team_id,
                "walkover": True,
            },
            "reason": reason,
        }
        return match, details

    def correct_match_score(
        self,
        match_id: int,
        actor_id: int,
        score_p1: int,
        score_p2: int,
        reason: str,
        evidence_url: str | None = None,
        evidence_urls: list[str] | None = None,
    ) -> tuple[Match, dict]:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_match_official(t, actor_id)
        primary_evidence, merged_urls = self._merge_evidence(evidence_url, evidence_urls)
        if t.format == "battle_royale_points":
            raise BusinessRuleError("Gunakan PATCH /placements untuk koreksi Battle Royale")
        if t.status != "ongoing":
            raise BusinessRuleError("Koreksi skor hanya diizinkan saat turnamen berstatus ongoing")
        reason = (reason or "").strip()
        if len(reason) < 5 or len(reason) > 300:
            raise InvalidInputError("Alasan koreksi wajib 5-300 karakter")

        is_team = self._is_team_tournament(t)
        if is_team and (match.team1_id is None or match.team2_id is None):
            raise BusinessRuleError("Peserta pertandingan belum lengkap")
        if not is_team and (match.player1_id is None or match.player2_id is None):
            raise BusinessRuleError("Peserta pertandingan belum lengkap")

        points = self._points_for(t, match, score_p1, score_p2)
        new_winner = None if score_p1 == score_p2 else max(points, key=points.get)
        old_winner = match.winner_team_id if is_team else match.winner_id

        if (
            t.format == "single_elimination"
            and match.next_match_id is not None
            and old_winner is not None
            and new_winner != old_winner
        ):
            nxt = self.repo.get_match(match.next_match_id)
            if nxt is not None and nxt.status in ("reported", "disputed", "verified"):
                raise BusinessRuleError(
                    "Tidak dapat mengubah pemenang karena match berikutnya sudah reported, disputed, atau verified"
                )
            if getattr(t, "has_third_place_match", False):
                third = self.repo.find_third_place_match(t.id)
                if (
                    third is not None
                    and nxt is not None
                    and nxt.next_match_id is None
                    and third.status in ("reported", "disputed", "verified")
                ):
                    raise BusinessRuleError(
                        "Tidak dapat mengubah pemenang semifinal karena match perebutan juara 3 sudah berjalan atau selesai"
                    )

        if old_winner is not None and new_winner != old_winner:
            progression.ensure_correctable(self.repo, t, match)

        prev = self.repo.latest_result(match.id)
        old_value = {
            "score_p1": prev.score_p1 if prev else None,
            "score_p2": prev.score_p2 if prev else None,
            "winner_id": old_winner if not is_team else None,
            "winner_team_id": old_winner if is_team else None,
            "status": match.status,
        }
        self.repo.add(
            MatchResult(
                match_id=match.id,
                reported_by=actor_id,
                score_p1=score_p1,
                score_p2=score_p2,
                evidence_url=primary_evidence if primary_evidence is not None else (prev.evidence_url if prev else None),
                details=(
                    {"evidence_urls": merged_urls}
                    if merged_urls
                    else ((prev.details or None) if prev else None)
                ),
                verified=True,
                verified_by=actor_id,
            )
        )
        if is_team:
            match.winner_team_id = new_winner
        else:
            match.winner_id = new_winner
        match.status = "verified"
        if t.format != "round_robin" and new_winner is not None:
            self._advance_winner(match, new_winner, is_team=is_team)
            if is_team:
                loser = match.team2_id if new_winner == match.team1_id else match.team1_id
            else:
                loser = match.player2_id if new_winner == match.player1_id else match.player1_id
            self._advance_third_place_loser(t, match, loser, is_team=is_team)
        progression.after_verified(self.repo, t, match, is_team)
        self.repo.commit()

        participants = (match.team1_id, match.team2_id) if is_team else (match.player1_id, match.player2_id)
        for pid in participants:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Skor match #{match.id} telah dikoreksi organizer",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )

        winner_changed = old_winner is not None and new_winner != old_winner
        new_value = {
            "score_p1": score_p1,
            "score_p2": score_p2,
            "winner_id": new_winner if not is_team else None,
            "winner_team_id": new_winner if is_team else None,
            "status": match.status,
        }
        details = {
            "old_value": old_value,
            "new_value": new_value,
            "reason": reason,
            "winner_changed": winner_changed,
            "next_match_id": match.next_match_id if winner_changed else None,
            "evicted_participant_id": old_winner if winner_changed else None,
        }
        return match, details
    
    # ---------- query ----------
    def get_tournament(self, tournament_id: int) -> Tournament:
        t = self._get_tournament(tournament_id)
        self._auto_cancel_single_if_expired(t)
        return t

    def list_tournaments(
        self,
        game_id: int | None = None,
        status: str | None = None,
        q: str | None = None,
        limit: int = 100,
        offset: int = 0,
        viewer=None,
    ):
        self.auto_cancel_expired_empty_tournaments(force=False)
        return self.repo.list_tournaments(
            game_id=game_id, status=status, q=q, limit=limit, offset=offset,
            viewer_id=viewer.id if viewer else None,
            see_all=viewer is not None and viewer.role == "admin",
        )

    def is_official(self, t: Tournament, viewer) -> bool:
        return viewer is not None and (
            viewer.role == "admin" or viewer.id == t.organizer_id
            or self.repo.get_staff(t.id, viewer.id) is not None
        )

    def count_participants(self, tournament_id: int) -> int:
        return self.repo.count_approved_registrations(tournament_id)

    def list_registrations(self, tournament_id: int):
        self._get_tournament(tournament_id)
        return self.repo.list_registrations(tournament_id)

    def list_registrations_for_viewer(self, tournament_id: int, viewer=None) -> list[dict]:
        t = self._get_tournament(tournament_id)
        regs = self.repo.list_registrations(tournament_id)
        viewer_staff = self.repo.get_staff(t.id, viewer.id) if viewer is not None else None
        is_privileged = viewer is not None and (
            viewer.role == "admin"
            or viewer.id == t.organizer_id
            or viewer_staff is not None
        )
        user_map = self.repo.get_users_by_ids({r.user_id for r in regs if r.user_id is not None})
        team_map = self.repo.get_teams_by_ids({r.team_id for r in regs if r.team_id is not None})
        items = []
        for r in regs:
            participant_name = None
            can_see_private = is_privileged
            roster_snapshot = getattr(r, "roster_snapshot", None)
            if r.user_id is not None:
                u = user_map.get(r.user_id)
                participant_name = u.username if u is not None else f"User #{r.user_id}"
                if viewer is not None and viewer.id == r.user_id:
                    can_see_private = True
            elif r.team_id is not None:
                team = team_map.get(r.team_id)
                participant_name = team.name if team is not None else f"Team #{r.team_id}"
                if viewer is not None and team is not None and team.leader_id == viewer.id:
                    can_see_private = True
                if roster_snapshot is None:
                    members = self.repo.list_team_members(r.team_id)
                    roster_snapshot = self._build_roster_snapshot(
                        t.game_id, members, self.repo.list_team_guests(r.team_id)
                    )
            no_show_warnings = 0
            warning_note = None
            if is_privileged:
                if r.user_id is not None:
                    u = user_map.get(r.user_id)
                    wo = self.repo.count_user_wo_losses(r.user_id)
                    lc = (getattr(u, "late_cancel_count", 0) or 0) if u is not None else 0
                    no_show_warnings = wo + lc
                elif r.team_id is not None:
                    leader_id = team_map.get(r.team_id).leader_id if team_map.get(r.team_id) else None
                    if leader_id is not None:
                        u = self.repo.get_user(leader_id)
                        wo = self.repo.count_user_wo_losses(leader_id)
                        lc = (getattr(u, "late_cancel_count", 0) or 0) if u is not None else 0
                        no_show_warnings = wo + lc
                if no_show_warnings > 0:
                    warning_note = f"{no_show_warnings}× riwayat WO / batal mepet"
            items.append(
                {
                    "id": r.id,
                    "tournament_id": r.tournament_id,
                    "user_id": r.user_id,
                    "team_id": r.team_id,
                    "token": r.token if can_see_private else None,
                    "is_active": getattr(r, "is_active", True),
                    "in_game_id": r.in_game_id,
                    "participant_name": participant_name,
                    "approval_status": getattr(r, "approval_status", "approved"),
                    "custom_answers": getattr(r, "custom_answers", None) if can_see_private else None,
                    "roster_snapshot": roster_snapshot,
                    "no_show_warnings": no_show_warnings,
                    "warning_note": warning_note,
                }
            )
        return items

    def list_matches(self, tournament_id: int):
        self._get_tournament(tournament_id)
        return self.repo.list_matches(tournament_id)

    def enrich_matches(self, matches: list[Match], tournament: Tournament | None = None) -> list[dict]:
        if not matches:
            return []
        if tournament is None:
            tournament = self._get_tournament(matches[0].tournament_id)
        is_br = tournament.format == "battle_royale_points"
        is_team = self._is_team_tournament(tournament)

        latest_map = self.repo.latest_results_by_match_ids([m.id for m in matches])

        user_ids: set[int] = set()
        team_ids: set[int] = set()
        for m in matches:
            for uid in (m.player1_id, m.player2_id):
                if uid is not None:
                    user_ids.add(uid)
            for tid in (m.team1_id, m.team2_id):
                if tid is not None:
                    team_ids.add(tid)
            if is_br:
                res = latest_map.get(m.id)
                entries = (res.details or {}).get("entries", []) if res else []
                for e in entries:
                    pid = e.get("participant_id")
                    if pid is not None:
                        if is_team:
                            team_ids.add(pid)
                        else:
                            user_ids.add(pid)

        user_map = self.repo.get_users_by_ids(user_ids)
        team_map = self.repo.get_teams_by_ids(team_ids)

        enriched: list[dict] = []
        for m in matches:
            res = latest_map.get(m.id)
            details = (res.details or {}) if res else {}
            is_walkover = bool(details.get("walkover"))
            score_p1 = None
            score_p2 = None
            br_standings = None
            if is_br:
                entries = details.get("entries")
                if entries:
                    br_standings = []
                    for e in entries:
                        pid = e["participant_id"]
                        if is_team:
                            t_obj = team_map.get(pid)
                            pname = t_obj.name if t_obj is not None else f"Team #{pid}"
                        else:
                            u_obj = user_map.get(pid)
                            pname = u_obj.username if u_obj is not None else f"Player #{pid}"
                        br_standings.append(
                            {
                                "participant_id": pid,
                                "participant_name": pname,
                                "placement": e["placement"],
                                "kills": e.get("kills", 0),
                                "points": e.get("points", 0),
                            }
                        )
            elif res is not None and not is_walkover and m.status != "pending":  # laporan ditolak
                score_p1 = res.score_p1
                score_p2 = res.score_p2

            p1 = user_map.get(m.player1_id) if m.player1_id is not None else None
            p2 = user_map.get(m.player2_id) if m.player2_id is not None else None
            t1 = team_map.get(m.team1_id) if m.team1_id is not None else None
            t2 = team_map.get(m.team2_id) if m.team2_id is not None else None
            primary_ev, ev_urls = self._merge_evidence(
                res.evidence_url if res is not None else None,
                details.get("evidence_urls") if isinstance(details.get("evidence_urls"), list) else None,
            )

            enriched.append(
                {
                    "id": m.id,
                    "tournament_id": m.tournament_id,
                    "round_number": m.round_number,
                    "match_number": m.match_number,
                    "player1_id": m.player1_id,
                    "player2_id": m.player2_id,
                    "winner_id": m.winner_id,
                    "team1_id": m.team1_id,
                    "team2_id": m.team2_id,
                    "winner_team_id": m.winner_team_id,
                    "next_match_id": m.next_match_id,
                    "status": m.status,
                    "player1_name": p1.username if p1 is not None else None,
                    "player2_name": p2.username if p2 is not None else None,
                    "team1_name": t1.name if t1 is not None else None,
                    "team2_name": t2.name if t2 is not None else None,
                    "score_p1": score_p1,
                    "score_p2": score_p2,
                    "is_walkover": is_walkover,
                    "scheduled_at": getattr(m, "scheduled_at", None),
                    "lobby_info": getattr(m, "lobby_info", None),
                    "p1_ready": bool(getattr(m, "p1_ready", False)),
                    "p2_ready": bool(getattr(m, "p2_ready", False)),
                    "is_third_place": bool(getattr(m, "is_third_place", False)),
                    "br_standings": br_standings,
                    "bracket": m.bracket,
                    "next_slot": m.next_slot,
                    "loser_next_match_id": m.loser_next_match_id,
                    "loser_slot": m.loser_slot,
                    "group_no": m.group_no,
                    "evidence_url": primary_ev,
                    "evidence_urls": ev_urls or None,
                }
            )
        return enriched

    def list_matches_enriched(self, tournament_id: int, viewer=None) -> list[dict]:
        """Info lobby hanya untuk panitia dan peserta match itu sendiri."""
        t = self._get_tournament(tournament_id)
        matches = self.repo.list_matches(tournament_id)
        rows = self.enrich_matches(matches, tournament=t)
        if self.is_official(t, viewer):
            return rows
        is_team = self._is_team_tournament(t)
        for match, row in zip(matches, rows):
            if viewer is None or self._match_side(is_team, match, viewer.id) is None:
                row["lobby_info"] = None
        return rows

    # ---------- update / delete ----------
    def update_tournament(self, tournament_id: int, actor_id: int, changes: dict) -> Tournament:
        t = self._get_tournament(tournament_id)
        self._require_organizer_or_co(t, actor_id)
        if t.status in ("finished", "cancelled"):
            raise BusinessRuleError("Turnamen yang sudah selesai atau dibatalkan tidak bisa diubah")
        if t.status == "ongoing":
            if "start_at" in changes or "registration_close_at" in changes:
                raise BusinessRuleError(
                    "Jadwal mulai dan tutup pendaftaran tidak bisa diubah saat turnamen sudah berlangsung (Live)"
                )
            disallowed = set(changes.keys()) - {"description"}
            if disallowed:
                raise BusinessRuleError(
                    "Hanya deskripsi turnamen yang bisa diubah saat turnamen sudah berlangsung"
                )

        if "name" in changes:
            name = (changes["name"] or "").strip()
            if len(name) < 3:
                raise InvalidInputError("Nama turnamen minimal 3 karakter")
            t.name = name
        if "max_participants" in changes:
            new_max = changes["max_participants"]
            if new_max is None or new_max < max(2, self.repo.count_approved_registrations(t.id)):
                raise InvalidInputError("Slot tidak boleh kurang dari jumlah peserta terdaftar")
            t.max_participants = new_max
        if "total_rounds" in changes:
            tr = changes["total_rounds"]
            if t.format == "battle_royale_points":
                if tr is None or not (1 <= tr <= 12):
                    raise InvalidInputError("total_rounds Battle Royale harus antara 1 dan 12")
                t.total_rounds = tr
        if "has_third_place_match" in changes:
            t.has_third_place_match = (
                bool(changes["has_third_place_match"])
                if t.format == "single_elimination"
                else False
            )
        if "is_private" in changes:
            t.is_private = bool(changes["is_private"])
            if not t.is_private:
                t.join_code = None
            elif not t.join_code and not changes.get("join_code"):
                t.join_code = _generate_invite_code(8)
        if "join_code" in changes and changes["join_code"] is not None:
            jc = str(changes["join_code"]).strip()
            if t.is_private:
                if len(jc) < 4 or len(jc) > 32:
                    raise InvalidInputError("join_code turnamen privat wajib 4-32 karakter")
                t.join_code = jc
        if "require_approval" in changes and changes["require_approval"] is not None:
            t.require_approval = bool(changes["require_approval"])
        if "allow_waitlist" in changes and changes["allow_waitlist"] is not None:
            t.allow_waitlist = bool(changes["allow_waitlist"])
        if "registration_fields" in changes:
            rf = changes["registration_fields"]
            t.registration_fields = (
                [f.model_dump() if hasattr(f, "model_dump") else dict(f) for f in rf]
                if rf
                else None
            )
        if "description" in changes:
            t.description = (changes["description"] or "").strip() or None
        for field in ("rules", "start_at", "registration_close_at"):
            if field in changes:
                setattr(t, field, changes[field])
        if (
            t.registration_close_at is not None
            and t.start_at is not None
            and self._as_utc(t.registration_close_at) > self._as_utc(t.start_at)
        ):
            raise InvalidInputError("Waktu tutup pendaftaran tidak boleh melewati waktu mulai turnamen")
        self.repo.commit()
        return t

    def delete_tournament(self, tournament_id: int, actor_id: int) -> None:
        t = self._get_tournament(tournament_id)
        self._require_organizer(t, actor_id)
        if t.status != "draft":
            raise BusinessRuleError("Hanya turnamen berstatus draft yang bisa dihapus")
        self.repo.delete(t)
        self.repo.commit()

    # ---------- battle royale ----------
    def record_battle_royale_round(self, match_id: int, actor_id: int, entries: list[dict]) -> list[dict]:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_match_official(t, actor_id)
        if t.format != "battle_royale_points":
            raise BusinessRuleError("Endpoint ini hanya untuk format battle_royale_points")
        if t.status != "ongoing":
            raise BusinessRuleError("Turnamen belum berjalan")
        if match.status == "verified":
            raise ResultAlreadyVerifiedError("Hasil ronde ini sudah tercatat dan tidak bisa diubah")

        is_team = self._is_team_tournament(t)
        registered = {r.team_id if is_team else r.user_id for r in self._active_registrations(t.id)}
        ids = [e["participant_id"] for e in entries]
        if len(ids) != len(set(ids)) or set(ids) != registered:
            raise InvalidInputError("Semua peserta terdaftar harus muncul tepat satu kali")
        placements = [e["placement"] for e in entries]
        if len(placements) != len(set(placements)):
            raise InvalidInputError("Placement tidak boleh ada yang sama")
        if max(placements) > len(registered):
            raise InvalidInputError(f"Placement maksimal {len(registered)} (jumlah peserta)")

        game = self.repo.get_game(t.game_id)
        strategy = self.scoring_resolver("battle_royale_points", game)
        points = strategy.compute_points([
            ScoreEntry(e["participant_id"], placement=e["placement"], kills=e["kills"])
            for e in entries])

        standings = sorted(
            ({"participant_id": e["participant_id"], "placement": e["placement"],
              "kills": e["kills"], "points": points[e["participant_id"]]} for e in entries),
            key=lambda row: -row["points"])

        self.repo.add(MatchResult(match_id=match.id, reported_by=actor_id,
                                  details={"entries": standings},
                                  verified=True, verified_by=actor_id))
        match.status = "verified"
        self.repo.commit()
        for pid in ids:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Hasil ronde {match.round_number} turnamen '{t.name}' tersedia",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )
        return standings

    def correct_battle_royale_round(
        self, match_id: int, actor_id: int, entries: list[dict], reason: str
    ) -> tuple[list[dict], dict]:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_organizer_or_co(t, actor_id)
        if t.format != "battle_royale_points":
            raise BusinessRuleError("Endpoint ini hanya untuk format battle_royale_points")
        if t.status != "ongoing":
            raise BusinessRuleError("Koreksi skor hanya diizinkan saat turnamen berstatus ongoing")
        reason = (reason or "").strip()
        if len(reason) < 5 or len(reason) > 300:
            raise InvalidInputError("Alasan koreksi wajib 5-300 karakter")

        is_team = self._is_team_tournament(t)
        registered = {r.team_id if is_team else r.user_id for r in self._active_registrations(t.id)}
        ids = [e["participant_id"] for e in entries]
        if len(ids) != len(set(ids)) or set(ids) != registered:
            raise InvalidInputError("Semua peserta terdaftar harus muncul tepat satu kali")
        placements = [e["placement"] for e in entries]
        if len(placements) != len(set(placements)):
            raise InvalidInputError("Placement tidak boleh ada yang sama")
        if max(placements) > len(registered):
            raise InvalidInputError(f"Placement maksimal {len(registered)} (jumlah peserta)")

        game = self.repo.get_game(t.game_id)
        strategy = self.scoring_resolver("battle_royale_points", game)
        points = strategy.compute_points([
            ScoreEntry(e["participant_id"], placement=e["placement"], kills=e["kills"])
            for e in entries])

        standings = sorted(
            ({"participant_id": e["participant_id"], "placement": e["placement"],
              "kills": e["kills"], "points": points[e["participant_id"]]} for e in entries),
            key=lambda row: -row["points"])

        prev = self.repo.latest_result(match.id)
        old_value = prev.details if prev else None
        self.repo.add(MatchResult(match_id=match.id, reported_by=actor_id,
                                  details={"entries": standings},
                                  verified=True, verified_by=actor_id))
        match.status = "verified"
        self.repo.commit()
        for pid in ids:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Skor ronde {match.round_number} turnamen '{t.name}' telah dikoreksi",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )
        return standings, {"old_value": old_value, "new_value": {"entries": standings}, "reason": reason}

    # ---------- leaderboard & laporan ----------
    def leaderboard(self, tournament_id: int) -> list[dict]:
        t = self._get_tournament(tournament_id)
        is_team = self._is_team_tournament(t)
        stats: dict[int, dict] = {}
        tie_meta: dict[int, dict] = {}
        win_pts = 3 if t.format in ("round_robin", "multistage") else 1

        def row(pid: int) -> dict:
            tie_meta.setdefault(pid, {"score_diff": 0, "total_kills": 0, "best_placement": 9999})
            return stats.setdefault(
                pid,
                {"participant_id": pid, "played": 0, "wins": 0, "draws": 0, "losses": 0, "points": 0},
            )

        matches = self.repo.list_matches(t.id)
        verified_ids = [m.id for m in matches if m.status == "verified"]
        latest_map = self.repo.latest_results_by_match_ids(verified_ids)

        for m in matches:
            if m.status != "verified":
                continue
            if m.bracket == "swiss" and sum(p is not None for p in progression.sides(m, is_team)) == 1:
                r = row(progression.winner_of(m, is_team))  # bye Swiss = 1 poin
                r["played"] += 1
                r["wins"] += 1
                r["points"] += 1
                continue
            if t.format == "battle_royale_points":
                result = latest_map.get(m.id)
                entries = (result.details or {}).get("entries", []) if result else []
                for e in entries:
                    pid = e["participant_id"]
                    r = row(pid)
                    tm = tie_meta[pid]
                    r["played"] += 1
                    r["points"] += e["points"]
                    tm["total_kills"] += e.get("kills", 0)
                    tm["best_placement"] = min(tm["best_placement"], e.get("placement", 9999))
                    if e["placement"] == 1:
                        r["wins"] += 1
                    else:
                        r["losses"] += 1
            elif is_team and m.team1_id and m.team2_id:      # bye tidak dihitung
                for pid in (m.team1_id, m.team2_id):
                    row(pid)["played"] += 1
                result = latest_map.get(m.id)
                if result is not None and not (result.details or {}).get("walkover"):
                    diff = result.score_p1 - result.score_p2
                    tie_meta[m.team1_id]["score_diff"] += diff
                    tie_meta[m.team2_id]["score_diff"] -= diff
                if m.winner_team_id is None:
                    for pid in (m.team1_id, m.team2_id):
                        row(pid)["draws"] += 1
                        row(pid)["points"] += 1
                else:
                    loser_id = m.team2_id if m.winner_team_id == m.team1_id else m.team1_id
                    row(m.winner_team_id)["wins"] += 1
                    row(m.winner_team_id)["points"] += win_pts
                    row(loser_id)["losses"] += 1
            elif not is_team and m.player1_id and m.player2_id:
                for pid in (m.player1_id, m.player2_id):
                    row(pid)["played"] += 1
                result = latest_map.get(m.id)
                if result is not None and not (result.details or {}).get("walkover"):
                    diff = result.score_p1 - result.score_p2
                    tie_meta[m.player1_id]["score_diff"] += diff
                    tie_meta[m.player2_id]["score_diff"] -= diff
                if m.winner_id is None:
                    for pid in (m.player1_id, m.player2_id):
                        row(pid)["draws"] += 1
                        row(pid)["points"] += 1
                else:
                    loser_id = m.player2_id if m.winner_id == m.player1_id else m.player1_id
                    row(m.winner_id)["wins"] += 1
                    row(m.winner_id)["points"] += win_pts
                    row(loser_id)["losses"] += 1

        if t.format == "battle_royale_points":
            rows = sorted(
                stats.values(),
                key=lambda r: (
                    -r["points"],
                    -r["wins"],
                    -tie_meta[r["participant_id"]]["total_kills"],
                    tie_meta[r["participant_id"]]["best_placement"],
                    r["participant_id"],
                ),
            )
        elif t.format == "single_elimination":
            podium_priority: dict[int, int] = {}
            for m in matches:
                if m.status != "verified":
                    continue
                if is_team and m.team1_id and m.team2_id and m.winner_team_id:
                    loser_id = m.team2_id if m.winner_team_id == m.team1_id else m.team1_id
                    if getattr(m, "is_third_place", False):
                        podium_priority[m.winner_team_id] = 3
                        podium_priority[loser_id] = 4
                    elif m.next_match_id is None:
                        podium_priority[m.winner_team_id] = 1
                        podium_priority[loser_id] = 2
                elif not is_team and m.player1_id and m.player2_id and m.winner_id:
                    loser_id = m.player2_id if m.winner_id == m.player1_id else m.player1_id
                    if getattr(m, "is_third_place", False):
                        podium_priority[m.winner_id] = 3
                        podium_priority[loser_id] = 4
                    elif m.next_match_id is None:
                        podium_priority[m.winner_id] = 1
                        podium_priority[loser_id] = 2
            rows = sorted(
                stats.values(),
                key=lambda r: (
                    podium_priority.get(r["participant_id"], 99),
                    -r["points"],
                    -r["wins"],
                    -tie_meta[r["participant_id"]]["score_diff"],
                    -r["draws"],
                    r["played"],
                    r["participant_id"],
                ),
            )
        else:
            # urutan ditentukan seberapa jauh bertahan di bracket; Swiss memakai Buchholz
            podium = self._stage_placements(matches, is_team)
            buchholz: dict[int, int] = {}
            if t.format == "swiss_system":
                points, opponents, _ = progression.swiss_table(matches, is_team)
                buchholz = {p: sum(points[o] for o in opponents[p]) for p in points}
            # Multistage: urutan per grup sama persis dengan penentu kelolosan.
            group_order: dict[int, tuple[int, int]] = {}
            if t.format == "multistage":
                for group in progression.group_tables(self.repo, matches, is_team):
                    for position, (pid, group_no, group_points) in enumerate(group, start=1):
                        r = row(pid)
                        r["group_no"], r["group_rank"], r["group_points"] = group_no, position, group_points
                        group_order[pid] = (group_no, position)
            if t.format == "swiss_system":
                for pid, r in stats.items():
                    r["buchholz"] = buchholz.get(pid, 0)
            # Round Robin: poin sama diputuskan dari hasil pertemuan langsung.
            head_to_head: dict[int, int] = {}
            if t.format == "round_robin":
                for m in matches:
                    winner = progression.winner_of(m, is_team)
                    if m.status != "verified" or winner is None:
                        continue
                    pair = progression.sides(m, is_team)
                    if None not in pair and len({stats[p]["points"] for p in pair}) == 1:
                        head_to_head[winner] = head_to_head.get(winner, 0) + 1
            rows = sorted(
                stats.values(),
                key=lambda r: (
                    podium.get(r["participant_id"], 99),
                    group_order.get(r["participant_id"], (0, 0)),
                    -r["points"],
                    -head_to_head.get(r["participant_id"], 0),
                    -buchholz.get(r["participant_id"], 0),
                    -r["wins"],
                    -tie_meta[r["participant_id"]]["score_diff"],
                    -r["draws"],
                    r["played"],
                    r["participant_id"],
                ),
            )
        # Tanpa perebutan juara 3, kedua semifinalis yang kalah sama-sama peringkat 3.
        joint_third: set[int] = set()
        has_third = any(m.is_third_place for m in matches)
        if t.format in ("single_elimination", "multistage") and not has_third:
            knockout = [m for m in matches if t.format == "single_elimination" or m.bracket == "playoff"]
            final = next((m for m in knockout if m.next_match_id is None), None)
            if final is not None and final.status == "verified":
                for m in knockout:
                    pair = progression.sides(m, is_team)
                    if m.next_match_id == final.id and m.status == "verified" and None not in pair:
                        winner = progression.winner_of(m, is_team)
                        joint_third.update(p for p in pair if p != winner)
                rows.sort(key=lambda r: 2.5 if r["participant_id"] in joint_third else
                          {progression.winner_of(final, is_team): 1}.get(
                              r["participant_id"],
                              2 if r["participant_id"] in progression.sides(final, is_team) else 3))

        participant_ids = [r["participant_id"] for r in rows]
        if is_team:
            team_map = self.repo.get_teams_by_ids(participant_ids)
        else:
            user_map = self.repo.get_users_by_ids(participant_ids)
        for rank, r in enumerate(rows, start=1):
            r["rank"] = 3 if r["participant_id"] in joint_third else rank
            pid = r["participant_id"]
            if is_team:
                team = team_map.get(pid)
                name = team.name if team is not None else f"Team #{pid}"
                r["team_id"] = pid
                r["team_name"] = name
                r["user_id"] = None
                r["username"] = None
                r["name"] = name
            else:
                user = user_map.get(pid)
                name = user.username if user is not None else f"User #{pid}"
                r["user_id"] = pid
                r["username"] = name
                r["team_id"] = None
                r["team_name"] = None
                r["name"] = name
        return rows

    @staticmethod
    def _stage_placements(matches: list[Match], is_team: bool) -> dict[int, float]:
        """Peringkat dari tahap gugur (makin kecil makin baik); poin hanya pemecah seri."""
        place: dict[int, float] = {}
        losers = [m for m in matches if m.bracket == "losers"]
        playoff = [m for m in matches if m.bracket == "playoff"]
        if losers:
            depth = max(m.round_number for m in losers)
            for m in matches:                       # peserta yang belum gugur di atas
                for pid in progression.sides(m, is_team):
                    if pid is not None:
                        place[pid] = 2.5
            for m in losers:
                a, b = progression.sides(m, is_team)
                if m.status == "verified" and a is not None and b is not None:
                    loser = b if progression.winner_of(m, is_team) == a else a
                    place[loser] = 3 + depth - m.round_number
        elif playoff:
            last = max(m.round_number for m in playoff)
            for m in playoff:
                for pid in progression.sides(m, is_team):
                    if pid is not None:
                        place[pid] = min(place.get(pid, 99), 3 + last - m.round_number)

        finals = [m for m in matches if m.bracket in ("grand_final", "playoff")
                  and m.next_match_id is None]
        if finals and all(m.status == "verified" for m in matches):
            decider = max(finals, key=lambda m: m.round_number)
            champion = progression.winner_of(decider, is_team)
            if champion is not None:
                for pid in progression.sides(decider, is_team):
                    place[pid] = 1 if pid == champion else 2
        return place

    def list_user_joined_tournament_ids(self, user_id: int) -> list[int]:
        return self.repo.list_user_joined_tournament_ids(user_id)

    def get_user_history(self, user_id: int, viewer=None) -> dict:
        user = self.repo.get_user(user_id)
        if user is None:
            raise NotFoundError(f"Pengguna {user_id} tidak ditemukan")

        profile = self.repo.db.get(UserProfile, user_id)
        sees_all = viewer is not None and (viewer.id == user_id or viewer.role == "admin")
        tournaments_hidden = (
            bool(profile and getattr(profile, "hide_tournament_history", False))
            and not sees_all
        )
        matches_hidden = (
            bool(profile and getattr(profile, "hide_match_history", False))
            and not sees_all
        )

        team_ids = self.repo.list_user_team_ids(user_id)
        team_map = self.repo.get_teams_by_ids(team_ids)

        ind_regs = [] if tournaments_hidden else self.repo.list_user_registrations(user_id)
        team_regs = (
            []
            if tournaments_hidden
            else self.repo.list_team_registrations_for_teams(team_ids)
        )
        ind_matches = [] if matches_hidden else self.repo.list_user_individual_matches(user_id)
        team_matches = (
            [] if matches_hidden else self.repo.list_matches_for_teams(team_ids)
        )

        all_tournament_ids = (
            {r.tournament_id for r in ind_regs}
            | {r.tournament_id for r in team_regs}
            | {m.tournament_id for m in ind_matches}
            | {m.tournament_id for m in team_matches}
        )
        t_map = self.repo.get_tournaments_by_ids(all_tournament_ids)

        all_match_ids = [m.id for m in ind_matches] + [m.id for m in team_matches]
        result_map = self.repo.latest_results_by_match_ids(all_match_ids)

        tournaments = []
        if not tournaments_hidden:
            for reg in ind_regs:
                t = t_map.get(reg.tournament_id)
                if t is None:
                    continue
                tournaments.append(
                    {
                        "tournament_id": t.id,
                        "tournament_name": t.name,
                        "game_id": t.game_id,
                        "format": t.format,
                        "status": t.status,
                        "participation_type": "individual",
                        "team_id": None,
                        "team_name": None,
                        "registered_at": reg.created_at,
                    }
                )
            for reg in team_regs:
                t = t_map.get(reg.tournament_id)
                if t is None:
                    continue
                team = team_map.get(reg.team_id)
                tournaments.append(
                    {
                        "tournament_id": t.id,
                        "tournament_name": t.name,
                        "game_id": t.game_id,
                        "format": t.format,
                        "status": t.status,
                        "participation_type": "team",
                        "team_id": reg.team_id,
                        "team_name": team.name if team else None,
                        "registered_at": reg.created_at,
                    }
                )

        matches = []
        if not matches_hidden:
            for m in ind_matches:
                t = t_map.get(m.tournament_id)
                result = result_map.get(m.id)
                score_p1 = result.score_p1 if result else None
                score_p2 = result.score_p2 if result else None
                placement = kills = points = None
                if t is not None and t.format == "battle_royale_points":
                    score_p1 = score_p2 = None
                    entries = (result.details or {}).get("entries", []) if result else []
                    entry = next((e for e in entries if e.get("participant_id") == user_id), None)
                    if entry is not None:
                        placement = entry.get("placement")
                        kills = entry.get("kills")
                        points = entry.get("points")
                    outcome = "win" if placement == 1 else ("played" if m.status == "verified" else "pending")
                elif m.status != "verified":
                    outcome = "pending"
                elif m.winner_id is None:
                    outcome = "draw"
                elif m.winner_id == user_id:
                    outcome = "win"
                else:
                    outcome = "loss"
                if (t is None or t.format != "battle_royale_points") and m.player2_id == user_id:
                    score_p1, score_p2 = score_p2, score_p1
                matches.append(
                    {
                        "match_id": m.id,
                        "tournament_id": m.tournament_id,
                        "tournament_name": t.name if t else "",
                        "round_number": m.round_number,
                        "match_number": m.match_number,
                        "status": m.status,
                        "participation_type": "individual",
                        "team_id": None,
                        "team_name": None,
                        "outcome": outcome,
                        "score_p1": score_p1,
                        "score_p2": score_p2,
                        "placement": placement,
                        "kills": kills,
                        "points": points,
                    }
                )

            team_id_set = set(team_ids)
            for m in team_matches:
                t = t_map.get(m.tournament_id)
                result = result_map.get(m.id)
                score_p1 = result.score_p1 if result else None
                score_p2 = result.score_p2 if result else None
                placement = kills = points = None
                my_team_id = m.team1_id if m.team1_id in team_id_set else (
                    m.team2_id if m.team2_id in team_id_set else None
                )
                if t is not None and t.format == "battle_royale_points":
                    score_p1 = score_p2 = None
                    entries = (result.details or {}).get("entries", []) if result else []
                    entry = next((e for e in entries if e.get("participant_id") in team_id_set), None)
                    if entry is not None:
                        my_team_id = entry.get("participant_id")
                        placement = entry.get("placement")
                        kills = entry.get("kills")
                        points = entry.get("points")
                    outcome = "win" if placement == 1 else ("played" if m.status == "verified" else "pending")
                elif m.status != "verified":
                    outcome = "pending"
                elif m.winner_team_id is None:
                    outcome = "draw"
                elif m.winner_team_id in team_id_set:
                    outcome = "win"
                else:
                    outcome = "loss"
                if (t is None or t.format != "battle_royale_points") and my_team_id == m.team2_id:
                    score_p1, score_p2 = score_p2, score_p1
                team = team_map.get(my_team_id) if my_team_id is not None else None
                matches.append(
                    {
                        "match_id": m.id,
                        "tournament_id": m.tournament_id,
                        "tournament_name": t.name if t else "",
                        "round_number": m.round_number,
                        "match_number": m.match_number,
                        "status": m.status,
                        "participation_type": "team",
                        "team_id": my_team_id,
                        "team_name": team.name if team else None,
                        "outcome": outcome,
                        "score_p1": score_p1,
                        "score_p2": score_p2,
                        "placement": placement,
                        "kills": kills,
                        "points": points,
                    }
                )

        # draft dan turnamen privat hanya terlihat oleh pemiliknya atau admin
        hosted_list = [
            t
            for t in self.repo.list_tournaments_by_organizer(user_id)
            if sees_all or (t.status not in ("draft", "cancelled") and not t.is_private)
        ]
        part_counts = self.repo.count_approved_registrations_for_tournaments(
            [t.id for t in hosted_list]
        )
        hosted = [
            {
                "tournament_id": t.id,
                "tournament_name": t.name,
                "game_id": t.game_id,
                "format": t.format,
                "status": t.status,
                "participants": part_counts.get(t.id, 0),
                "start_at": t.start_at,
            }
            for t in hosted_list
        ]

        return {
            "user_id": user.id,
            "username": user.username,
            "hosted_tournaments": hosted,
            "tournaments": tournaments,
            "matches": matches,
            "tournaments_hidden": tournaments_hidden,
            "matches_hidden": matches_hidden,
        }

    def report_data(self, tournament_id: int) -> dict:
        t = self._get_tournament(tournament_id)
        matches = self.repo.list_matches(t.id)
        return {
            "name": t.name,
            "status": t.status,
            "participants": self.repo.count_registrations(t.id),
            "matches_verified": sum(1 for m in matches if m.status == "verified"),
            "matches_total": len(matches),
        }
        
    def get_match(self, match_id: int) -> Match:
        return self._get_match(match_id)

    # ---------- E2: tournament staff ----------
    def list_staff(self, tournament_id: int) -> list[dict]:
        self._get_tournament(tournament_id)
        rows = self.repo.list_staff(tournament_id)
        return [
            {
                "tournament_id": s.tournament_id,
                "user_id": s.user_id,
                "username": s.user.username if s.user else f"User #{s.user_id}",
                "staff_role": s.staff_role,
                "created_at": s.created_at,
            }
            for s in rows
        ]

    def add_staff(
        self, tournament_id: int, actor_id: int, username: str, staff_role: str
    ) -> dict:
        t = self._get_tournament(tournament_id)
        self._require_organizer(t, actor_id)
        if staff_role not in ("co_organizer", "referee"):
            raise InvalidInputError("staff_role harus 'co_organizer' atau 'referee'")
        target = self.repo.get_user_by_username(username.strip())
        if target is None:
            raise NotFoundError(f"Pengguna '{username}' tidak ditemukan")
        if target.id == t.organizer_id:
            raise BusinessRuleError("Organizer utama tidak perlu ditambahkan sebagai staf")
        existing = self.repo.get_staff(t.id, target.id)
        if existing is not None:
            raise BusinessRuleError(f"'{target.username}' sudah menjadi staf turnamen ini")
        ind_reg = self.repo.find_registration(t.id, target.id)
        if ind_reg is not None and ind_reg.approval_status != "rejected":
            raise BusinessRuleError(
                "Peserta yang terdaftar di turnamen ini tidak boleh ditunjuk sebagai staf"
            )
        team_regs = self.repo.find_user_team_registrations_in_tournament(t.id, target.id)
        if any(r.approval_status != "rejected" for r in team_regs):
            raise BusinessRuleError(
                "Anggota tim peserta turnamen ini tidak boleh ditunjuk sebagai staf"
            )
        staff = self.repo.add(
            TournamentStaff(tournament_id=t.id, user_id=target.id, staff_role=staff_role)
        )
        self.repo.commit()
        send_notification(
            self.notifier,
            target.id,
            f"Kamu ditunjuk sebagai {staff_role} di turnamen '{t.name}'",
            target_url=f"/tournaments/{t.id}",
        )
        return {
            "tournament_id": staff.tournament_id,
            "user_id": staff.user_id,
            "username": target.username,
            "staff_role": staff.staff_role,
            "created_at": staff.created_at,
        }

    def remove_staff(self, tournament_id: int, actor_id: int, target_user_id: int) -> None:
        t = self._get_tournament(tournament_id)
        self._require_organizer(t, actor_id)
        staff = self.repo.get_staff(t.id, target_user_id)
        if staff is None:
            raise NotFoundError("Staf tidak ditemukan di turnamen ini")
        self.repo.delete(staff)
        self.repo.commit()

    # ---------- E3: announcements, match meta & ready-up ----------
    def list_announcements(self, tournament_id: int) -> list[dict]:
        self._get_tournament(tournament_id)
        rows = self.repo.list_announcements(tournament_id)
        return [
            {
                "id": a.id,
                "tournament_id": a.tournament_id,
                "author_id": a.author_id,
                "author_username": a.author.username if a.author else f"User #{a.author_id}",
                "title": a.title,
                "content": a.content,
                "is_pinned": a.is_pinned,
                "created_at": a.created_at,
            }
            for a in rows
        ]

    def create_announcement(
        self, tournament_id: int, actor_id: int, title: str, content: str, is_pinned: bool = True
    ) -> dict:
        t = self._get_tournament(tournament_id)
        self._require_organizer_or_co(t, actor_id)
        title_clean = (title or "").strip()
        content_clean = (content or "").strip()
        if len(title_clean) < 3 or len(title_clean) > 120:
            raise InvalidInputError("Judul pengumuman wajib 3-120 karakter")
        if not content_clean or len(content_clean) > 2000:
            raise InvalidInputError("Isi pengumuman wajib 1-2000 karakter")
        ann = self.repo.add(
            TournamentAnnouncement(
                tournament_id=t.id,
                author_id=actor_id,
                title=title_clean,
                content=content_clean,
                is_pinned=bool(is_pinned),
            )
        )
        self.repo.commit()
        author = self.repo.get_user(actor_id)
        for reg in self.repo.list_registrations(t.id):
            if getattr(reg, "approval_status", "approved") == "approved":
                self._notify_registration(reg, f"[Pengumuman] {t.name}: {title_clean}")
        return {
            "id": ann.id,
            "tournament_id": ann.tournament_id,
            "author_id": ann.author_id,
            "author_username": author.username if author else f"User #{actor_id}",
            "title": ann.title,
            "content": ann.content,
            "is_pinned": ann.is_pinned,
            "created_at": ann.created_at,
        }

    def delete_announcement(self, tournament_id: int, announcement_id: int, actor_id: int) -> None:
        t = self._get_tournament(tournament_id)
        self._require_organizer_or_co(t, actor_id)
        ann = self.repo.get_announcement(announcement_id)
        if ann is None or ann.tournament_id != t.id:
            raise NotFoundError(f"Pengumuman {announcement_id} tidak ditemukan")
        self.repo.delete(ann)
        self.repo.commit()

    def update_match_meta(self, match_id: int, actor_id: int, changes: dict) -> Match:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        self._require_match_official(t, actor_id)
        if "scheduled_at" in changes:
            match.scheduled_at = changes["scheduled_at"]
        if "lobby_info" in changes:
            match.lobby_info = changes["lobby_info"]
        self.repo.commit()
        is_team = self._is_team_tournament(t)
        participants = (match.team1_id, match.team2_id) if is_team else (match.player1_id, match.player2_id)
        for pid in participants:
            self._notify_team_or_user(
                is_team,
                pid,
                f"Jadwal / info lobby Match #{match.id} telah diperbarui panitia",
                target_url=f"/tournaments/{t.id}?tab=bracket",
            )
        return match

    def ready_up_match(self, match_id: int, actor_id: int) -> Match:
        match = self._get_match(match_id)
        t = self._get_tournament(match.tournament_id)
        if t.format == "battle_royale_points":
            raise BusinessRuleError("Ready-up hanya tersedia untuk pertandingan 1 lawan 1")
        if t.status != "ongoing":
            raise BusinessRuleError("Ready-up hanya dapat dilakukan saat turnamen berstatus ongoing")
        if match.status != "pending":
            raise BusinessRuleError("Ready-up hanya dapat dilakukan saat match berstatus pending")
        is_team = self._is_team_tournament(t)
        if is_team:
            if match.team1_id is None or match.team2_id is None:
                raise BusinessRuleError("Peserta pertandingan belum lengkap")
            t1 = self.repo.get_team(match.team1_id)
            t2 = self.repo.get_team(match.team2_id)
            if t1 is not None and t1.leader_id == actor_id:
                side = 1
            elif t2 is not None and t2.leader_id == actor_id:
                side = 2
            else:
                raise PermissionDeniedError("Hanya kapten tim yang boleh melakukan ready-up")
        else:
            if match.player1_id is None or match.player2_id is None:
                raise BusinessRuleError("Peserta pertandingan belum lengkap")
            side = self._match_side(False, match, actor_id)
            if side is None:
                raise PermissionDeniedError("Hanya peserta pertandingan yang boleh melakukan ready-up")

        if side == 1:
            if match.p1_ready:
                raise BusinessRuleError("Kamu sudah menyatakan siap (ready) di match ini")
            match.p1_ready = True
        else:
            if match.p2_ready:
                raise BusinessRuleError("Kamu sudah menyatakan siap (ready) di match ini")
            match.p2_ready = True
        self.repo.commit()
        if match.p1_ready and match.p2_ready:
            self._notify_officials(
                t, f"Kedua pihak telah siap (READY) pada match #{match.id}!"
            )
        return match

    # ---------- E5: trophy case ----------
    def get_user_trophies(
        self,
        user_id: int,
        viewer=None,
        *,
        respect_privacy: bool = False,
    ) -> list[dict]:
        user = self.repo.get_user(user_id)
        if user is None:
            raise NotFoundError(f"Pengguna {user_id} tidak ditemukan")
        if respect_privacy:
            profile = self.repo.db.get(UserProfile, user_id)
            sees_all = viewer is not None and (viewer.id == user_id or viewer.role == "admin")
            if profile is not None and getattr(profile, "hide_trophies", False) and not sees_all:
                return []
        team_ids = self.repo.list_user_team_ids(user_id)
        team_id_set = set(team_ids)
        finished = self.repo.list_user_finished_tournaments(user_id, team_ids)
        snapshot_matches = self.repo.list_user_snapshot_team_tournaments(user_id)
        seen_ids = {t.id for t in finished}
        for tid, (t, _) in snapshot_matches.items():
            if tid not in seen_ids:
                finished.append(t)
                seen_ids.add(tid)
        trophies: list[dict] = []
        for t in finished:
            game = self.repo.get_game(t.game_id)
            is_team = game is not None and game.participant_type == "team"
            snapshot_team_ids = snapshot_matches[t.id][1] if t.id in snapshot_matches else set()
            board = self.leaderboard(t.id)
            for row in board:
                rank = row.get("rank", 999)
                if rank not in (1, 2, 3):
                    continue
                row_team_id = row.get("team_id")
                if is_team and (
                    row_team_id in team_id_set or row_team_id in snapshot_team_ids
                ):
                    trophies.append(
                        {
                            "tournament_id": t.id,
                            "tournament_name": t.name,
                            "game_id": t.game_id,
                            "game_name": game.name if game else None,
                            "format": t.format,
                            "rank": rank,
                            "participation_type": "team",
                            "team_id": row_team_id,
                            "team_name": row.get("team_name"),
                        }
                    )
                    break
                if not is_team and row.get("user_id") == user_id:
                    trophies.append(
                        {
                            "tournament_id": t.id,
                            "tournament_name": t.name,
                            "game_id": t.game_id,
                            "game_name": game.name if game else None,
                            "format": t.format,
                            "rank": rank,
                            "participation_type": "individual",
                            "team_id": None,
                            "team_name": None,
                        }
                    )
                    break
        trophies.sort(key=lambda x: (x["rank"], -x["tournament_id"]))
        return trophies