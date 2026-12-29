from datetime import datetime, timedelta, timezone

from business_logic.anti_abuse import AntiAbusePolicy, ChatSpamStrikeTracker, normalize_text
from business_logic.exceptions import (
    BusinessRuleError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from sqlalchemy import select
from models import ChatMessage, ChatRoom, Team, Tournament, UserProfile
from retry_fallback.event_log import utc_now_iso
from security import as_utc

MAX_LENGTH = 500
RATE_LIMIT = 5              # pesan
RATE_WINDOW_SECONDS = 10    # per jendela waktu


class ChatService:
    """Layanan chat multi-room: match, tournament, dan team."""

    def __init__(
        self,
        repo,
        chat_repo,
        publisher=None,
        policy: AntiAbusePolicy | None = None,
        strikes: ChatSpamStrikeTracker | None = None,
    ):
        self.repo = repo              # TournamentRepository (lookup match/turnamen/tim)
        self.chat_repo = chat_repo
        self.publisher = publisher
        self.policy = policy or AntiAbusePolicy()
        self.strikes = strikes or ChatSpamStrikeTracker()

    def _is_room_moderator(self, room: ChatRoom, user_id: int | None) -> bool:
        if user_id is None:
            return False
        if self._is_admin(user_id):
            return True
        if room.room_type == "team":
            team = self.repo.get_team(room.team_id)
            return team is not None and team.leader_id == user_id
        if room.room_type == "tournament":
            t = self.repo.get_tournament(room.tournament_id)
            return t is not None and (
                t.organizer_id == user_id or self._is_staff(t.id, user_id)
            )
        if room.room_type == "match":
            m = self.repo.get_match(room.match_id)
            if m is None:
                return False
            t = self.repo.get_tournament(m.tournament_id)
            return t is not None and (
                t.organizer_id == user_id or self._is_staff(t.id, user_id)
            )
        return False

    def _record_spam_strike_or_auto_mute(self, room: ChatRoom, user_id: int) -> bool:
        count = self.strikes.record_strike(
            room.id, user_id, self.policy.chat_strike_window_seconds
        )
        if count >= self.policy.chat_strike_threshold:
            muted_until = datetime.now(timezone.utc) + timedelta(
                seconds=self.policy.chat_auto_mute_seconds
            )
            self.chat_repo.upsert_mute(
                room.id,
                user_id,
                muted_until=muted_until,
                muted_by=None,
                reason="Auto-mute spam chat",
            )
            self.chat_repo.commit()
            self.strikes.clear(room.id, user_id)
            return True
        return False

    # ---------- participant & access helpers ----------
    def _is_admin(self, user_id: int) -> bool:
        actor = self.repo.get_user(user_id)
        return actor is not None and actor.role == "admin"

    def _is_staff(self, tournament_id: int, user_id: int) -> bool:
        return self.repo.get_staff(tournament_id, user_id) is not None

    def _match_participants(self, tournament, match) -> set[int]:
        game = self.repo.get_game(tournament.game_id)
        if game is not None and game.participant_type == "team":
            if tournament.format == "battle_royale_points":
                allowed: set[int] = set()
                for r in self.repo.list_registrations(tournament.id):
                    if (
                        r.team_id is not None
                        and getattr(r, "approval_status", "approved") == "approved"
                    ):
                        allowed |= self.repo.list_team_member_ids(r.team_id)
                return allowed
            allowed = set()
            for tid in (match.team1_id, match.team2_id):
                if tid is not None:
                    allowed |= self.repo.list_team_member_ids(tid)
            return allowed
        if tournament.format == "battle_royale_points":
            return {
                r.user_id
                for r in self.repo.list_registrations(tournament.id)
                if r.user_id is not None and getattr(r, "approval_status", "approved") == "approved"
            }
        return {pid for pid in (match.player1_id, match.player2_id) if pid is not None}

    def _tournament_participants(self, tournament) -> set[int]:
        allowed: set[int] = set()
        for r in self.repo.list_registrations(tournament.id):
            if getattr(r, "approval_status", "approved") != "approved":
                continue
            if r.user_id is not None:
                allowed.add(r.user_id)
            elif r.team_id is not None:
                allowed |= self.repo.list_team_member_ids(r.team_id)
        return allowed

    def _check_room_access(self, room: ChatRoom, user_id: int):
        if room.room_type == "match":
            match = self.repo.get_match(room.match_id)
            if match is None:
                raise NotFoundError(f"Match {room.match_id} tidak ditemukan")
            tournament = self.repo.get_tournament(match.tournament_id)
            if self._is_admin(user_id) or self._is_staff(tournament.id, user_id):
                return match
            allowed = self._match_participants(tournament, match) | {tournament.organizer_id}
            if user_id not in allowed:
                raise PermissionDeniedError(
                    "Hanya peserta pertandingan, staf, dan organizer yang boleh mengakses chat ini"
                )
            return match

        if room.room_type == "tournament":
            tournament = self.repo.get_tournament(room.tournament_id)
            if tournament is None:
                raise NotFoundError(f"Turnamen {room.tournament_id} tidak ditemukan")
            if (
                self._is_admin(user_id)
                or tournament.organizer_id == user_id
                or self._is_staff(tournament.id, user_id)
            ):
                return tournament
            if user_id not in self._tournament_participants(tournament):
                raise PermissionDeniedError(
                    "Hanya peserta terdaftar, staf, dan organizer yang boleh mengakses chat turnamen ini"
                )
            return tournament

        if room.room_type == "team":
            team = self.repo.get_team(room.team_id)
            if team is None:
                raise NotFoundError(f"Tim {room.team_id} tidak ditemukan")
            if user_id not in self.repo.list_team_member_ids(team.id):
                raise PermissionDeniedError("Hanya anggota tim yang boleh mengakses chat tim ini")
            return team

        raise InvalidInputError(f"Tipe room '{room.room_type}' tidak dikenal")

    # ---------- room helpers ----------
    def _ensure_match_room(self, match_id: int) -> tuple[ChatRoom, bool]:
        if self.repo.get_match(match_id) is None:
            raise NotFoundError(f"Match {match_id} tidak ditemukan")
        room = self.chat_repo.find_room_by_match(match_id)
        if room is not None:
            return room, False
        room = self.chat_repo.create_room(ChatRoom(room_type="match", match_id=match_id))
        return room, True

    def _ensure_tournament_room(self, tournament_id: int) -> tuple[ChatRoom, bool]:
        if self.repo.get_tournament(tournament_id) is None:
            raise NotFoundError(f"Turnamen {tournament_id} tidak ditemukan")
        room = self.chat_repo.find_room_by_tournament(tournament_id)
        if room is not None:
            return room, False
        room = self.chat_repo.create_room(
            ChatRoom(room_type="tournament", tournament_id=tournament_id)
        )
        return room, True

    def _ensure_team_room(self, team_id: int) -> tuple[ChatRoom, bool]:
        if self.repo.get_team(team_id) is None:
            raise NotFoundError(f"Tim {team_id} tidak ditemukan")
        room = self.chat_repo.find_room_by_team(team_id)
        if room is not None:
            return room, False
        room = self.chat_repo.create_room(ChatRoom(room_type="team", team_id=team_id))
        return room, True

    def _room_to_dict(self, room: ChatRoom, viewer_id: int | None = None) -> dict:
        label = ""
        avatar_url = None
        is_read_only = False
        if room.room_type == "match":
            match = self.repo.get_match(room.match_id)
            if match is not None:
                t = self.repo.get_tournament(match.tournament_id)
                label = f"Match #{match.id} (R{match.round_number}-M{match.match_number})"
                is_read_only = match.status == "verified" or (
                    t is not None and t.status in ("finished", "cancelled")
                )
        elif room.room_type == "tournament":
            t = self.repo.get_tournament(room.tournament_id)
            label = f"Lobby: {t.name}" if t is not None else f"Turnamen #{room.tournament_id}"
            is_read_only = t is not None and t.status in ("finished", "cancelled")
        elif room.room_type == "team":
            team = self.repo.get_team(room.team_id)
            label = f"Tim: {team.name}" if team is not None else f"Tim #{room.team_id}"
            avatar_url = team.logo_url if team is not None else None
        return {
            "id": room.id,
            "room_type": room.room_type,
            "match_id": room.match_id,
            "tournament_id": room.tournament_id,
            "team_id": room.team_id,
            "label": label,
            "avatar_url": avatar_url,
            "is_read_only": is_read_only,
            "can_moderate": self._is_room_moderator(room, viewer_id),
            "created_at": room.created_at,
        }

    @staticmethod
    def _ws_room_name(room: ChatRoom) -> str:
        if room.room_type == "match":
            return f"match:{room.match_id}"
        if room.room_type == "tournament":
            return f"chat_tournament:{room.tournament_id}"
        return f"team:{room.team_id}"

    def _avatar_map(self, user_ids: set[int]) -> dict[int, str | None]:
        if not user_ids:
            return {}
        return {
            uid: url
            for uid, url in self.chat_repo.db.execute(
                select(UserProfile.user_id, UserProfile.avatar_url).where(
                    UserProfile.user_id.in_(user_ids)
                )
            ).all()
        }

    @staticmethod
    def _message_to_dict(
        message: ChatMessage,
        room: ChatRoom,
        sender_avatar_url: str | None = None,
    ) -> dict:
        return {
            "id": message.id,
            "room_id": room.id,
            "room_type": room.room_type,
            "match_id": room.match_id,
            "tournament_id": room.tournament_id,
            "team_id": room.team_id,
            "sender_id": message.sender_id,
            "sender_username": message.sender.username,
            "sender_avatar_url": sender_avatar_url,
            "content": message.content,
            "created_at": message.created_at,
        }

    # ---------- multi-room API ----------
    def get_or_create_room(
        self,
        actor_id: int,
        room_type: str,
        match_id: int | None = None,
        tournament_id: int | None = None,
        team_id: int | None = None,
    ) -> dict:
        if room_type == "match" and match_id is not None:
            room, created = self._ensure_match_room(match_id)
        elif room_type == "tournament" and tournament_id is not None:
            room, created = self._ensure_tournament_room(tournament_id)
        elif room_type == "team" and team_id is not None:
            room, created = self._ensure_team_room(team_id)
        else:
            raise InvalidInputError("Target room harus sesuai dengan room_type")

        self._check_room_access(room, actor_id)
        if created:
            self.chat_repo.commit()
        return self._room_to_dict(room, viewer_id=actor_id)

    def list_rooms(self, user_id: int, room_type: str | None = None) -> list[dict]:
        db = self.chat_repo.db
        created_any = False
        rooms: list[ChatRoom] = []
        seen: set[int] = set()

        def collect(room: ChatRoom) -> None:
            if room.id not in seen:
                seen.add(room.id)
                rooms.append(room)

        is_admin = self._is_admin(user_id)
        team_ids = list(dict.fromkeys(self.repo.list_user_team_ids(user_id)))
        team_map: dict[int, Team] = {}
        tournament_map: dict[int, Tournament] = {}
        staff_tids: set[int] = set()

        if room_type in (None, "team") and team_ids:
            team_rows = db.scalars(select(Team).where(Team.id.in_(team_ids))).all()
            team_map = {tm.id: tm for tm in team_rows}
            existing_team_rooms = {
                r.team_id: r
                for r in db.scalars(
                    select(ChatRoom).where(
                        ChatRoom.room_type == "team",
                        ChatRoom.team_id.in_(list(team_map.keys())),
                    )
                ).all()
                if r.team_id is not None
            }
            for tid in team_ids:
                if tid not in team_map:
                    continue
                room = existing_team_rooms.get(tid)
                if room is None:
                    room = self.chat_repo.create_room(ChatRoom(room_type="team", team_id=tid))
                    created_any = True
                collect(room)

        if room_type in (None, "tournament"):
            org_list = self.repo.list_tournaments_by_organizer(user_id)
            staff_list = self.repo.list_tournaments_by_staff(user_id)
            staff_tids = {t.id for t in staff_list}
            t_ids: set[int] = {t.id for t in org_list} | staff_tids
            for t in org_list:
                tournament_map[t.id] = t
            for t in staff_list:
                tournament_map[t.id] = t
            for r in self.repo.list_user_registrations(user_id):
                if getattr(r, "approval_status", "approved") == "approved":
                    t_ids.add(r.tournament_id)
            for r in self.repo.list_team_registrations_for_teams(team_ids):
                if getattr(r, "approval_status", "approved") == "approved":
                    t_ids.add(r.tournament_id)

            missing_tids = [tid for tid in t_ids if tid not in tournament_map]
            if missing_tids:
                for t in db.scalars(select(Tournament).where(Tournament.id.in_(missing_tids))).all():
                    tournament_map[t.id] = t

            sorted_tids = sorted(tid for tid in t_ids if tid in tournament_map)
            existing_t_rooms = (
                {
                    r.tournament_id: r
                    for r in db.scalars(
                        select(ChatRoom).where(
                            ChatRoom.room_type == "tournament",
                            ChatRoom.tournament_id.in_(sorted_tids),
                        )
                    ).all()
                    if r.tournament_id is not None
                }
                if sorted_tids
                else {}
            )
            for tid in sorted_tids:
                room = existing_t_rooms.get(tid)
                if room is None:
                    room = self.chat_repo.create_room(
                        ChatRoom(room_type="tournament", tournament_id=tid)
                    )
                    created_any = True
                collect(room)

        if created_any:
            self.chat_repo.commit()

        result: list[dict] = []
        for room in rooms:
            label = ""
            avatar_url = None
            is_read_only = False
            can_moderate = is_admin
            if room.room_type == "tournament":
                t = tournament_map.get(room.tournament_id) if room.tournament_id is not None else None
                label = f"Lobby: {t.name}" if t is not None else f"Turnamen #{room.tournament_id}"
                is_read_only = t is not None and t.status in ("finished", "cancelled")
                if not can_moderate and t is not None:
                    can_moderate = t.organizer_id == user_id or t.id in staff_tids
            elif room.room_type == "team":
                team = team_map.get(room.team_id) if room.team_id is not None else None
                label = f"Tim: {team.name}" if team is not None else f"Tim #{room.team_id}"
                avatar_url = team.logo_url if team is not None else None
                if not can_moderate and team is not None:
                    can_moderate = team.leader_id == user_id
            result.append({
                "id": room.id,
                "room_type": room.room_type,
                "match_id": room.match_id,
                "tournament_id": room.tournament_id,
                "team_id": room.team_id,
                "label": label,
                "avatar_url": avatar_url,
                "is_read_only": is_read_only,
                "can_moderate": can_moderate,
                "created_at": room.created_at,
            })
        return result

    def search_messages(self, user_id: int, query: str, limit: int = 20) -> list[dict]:
        q = (query or "").strip()
        if not q:
            return []
        rooms = self.list_rooms(user_id)
        room_map = {r["id"]: r for r in rooms}
        if not room_map:
            return []
        rows = self.chat_repo.search_in_rooms(list(room_map.keys()), q, limit)
        results: list[dict] = []
        for m in rows:
            room_info = room_map.get(m.room_id)
            if room_info is None:
                continue
            results.append({
                "id": m.id,
                "room_id": m.room_id,
                "room_label": room_info["label"],
                "room_type": room_info["room_type"],
                "sender_id": m.sender_id,
                "sender_username": m.sender.username,
                "content": m.content,
                "created_at": m.created_at,
            })
        return results

    def list_room_members(self, room_id: int, user_id: int) -> list[dict]:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        target = self._check_room_access(room, user_id)

        member_ids: set[int] = set()
        if room.room_type == "team":
            member_ids = set(self.repo.list_team_member_ids(target.id))
        elif room.room_type == "tournament":
            member_ids = set(self._tournament_participants(target))
            member_ids.add(target.organizer_id)
            for s in self.repo.list_staff(target.id):
                member_ids.add(s.user_id)
        elif room.room_type == "match":
            tournament = self.repo.get_tournament(target.tournament_id)
            if tournament is not None:
                member_ids = set(self._match_participants(tournament, target))
                member_ids.add(tournament.organizer_id)
                for s in self.repo.list_staff(tournament.id):
                    member_ids.add(s.user_id)

        avatars = self._avatar_map(member_ids)
        user_map = self.repo.get_users_by_ids(member_ids)
        members: list[dict] = [
            {
                "user_id": u.id,
                "username": u.username,
                "avatar_url": avatars.get(u.id),
            }
            for u in user_map.values()
        ]
        members.sort(key=lambda m: m["username"].lower())
        return members

    def list_room_messages(self, room_id: int, user_id: int, limit: int = 50, offset: int = 0) -> list[dict]:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        self._check_room_access(room, user_id)
        rows = self.chat_repo.list_for_room(room.id, limit, offset)
        avatars = self._avatar_map({m.sender_id for m in rows})
        return [
            self._message_to_dict(m, room, avatars.get(m.sender_id))
            for m in rows
        ]

    def send_room_message(self, room_id: int, user_id: int, content: str) -> dict:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        target = self._check_room_access(room, user_id)
        if room.room_type == "match":
            if target.status == "verified":
                raise BusinessRuleError("Chat ditutup karena hasil pertandingan sudah diverifikasi")
            tournament = self.repo.get_tournament(target.tournament_id)
            if tournament is not None and tournament.status in ("finished", "cancelled"):
                raise BusinessRuleError(
                    f"Chat ditutup karena turnamen berstatus {tournament.status}"
                )
        if room.room_type == "tournament" and target.status in ("finished", "cancelled"):
            raise BusinessRuleError(f"Chat ditutup karena turnamen berstatus {target.status}")

        content = (content or "").strip()
        if not content:
            raise InvalidInputError("Pesan tidak boleh kosong")
        if len(content) > MAX_LENGTH:
            raise InvalidInputError(f"Pesan maksimal {MAX_LENGTH} karakter")

        now = datetime.now(timezone.utc)
        active_mute = self.chat_repo.get_active_mute(room.id, user_id, now)
        if active_mute is not None:
            until_label = as_utc(active_mute.muted_until).strftime("%H:%M UTC")
            reason_suffix = f" ({active_mute.reason})" if active_mute.reason else ""
            raise PermissionDeniedError(
                f"Kamu sedang di-mute di room ini hingga {until_label}{reason_suffix}"
            )

        if self.chat_repo.count_recent_by_sender(user_id, RATE_WINDOW_SECONDS) >= RATE_LIMIT:
            if self._record_spam_strike_or_auto_mute(room, user_id):
                mins = max(1, self.policy.chat_auto_mute_seconds // 60)
                raise RateLimitError(
                    f"Kamu di-mute otomatis selama {mins} menit karena spam chat berulang"
                )
            raise RateLimitError("Terlalu banyak pesan. Tunggu beberapa detik lalu coba lagi")

        # Anti-duplikat untuk pesan teks (non-gambar)
        if not content.startswith("[[img:"):
            norm = normalize_text(content)
            recent_msgs = self.chat_repo.list_recent_by_sender_in_room(
                room.id, user_id, self.policy.duplicate_window_seconds
            )
            if any(
                not m.content.startswith("[[img:") and normalize_text(m.content) == norm
                for m in recent_msgs
            ):
                if self._record_spam_strike_or_auto_mute(room, user_id):
                    mins = max(1, self.policy.chat_auto_mute_seconds // 60)
                    raise RateLimitError(
                        f"Kamu di-mute otomatis selama {mins} menit karena spam pesan duplikat"
                    )
                raise BusinessRuleError("Jangan kirim pesan yang sama berulang kali")

        message = self.chat_repo.add(
            ChatMessage(room_id=room.id, sender_id=user_id, content=content)
        )
        self.chat_repo.commit()
        sender_avatar = self._avatar_map({user_id}).get(user_id)
        data = self._message_to_dict(message, room, sender_avatar)
        if self.publisher is not None:
            payload = {
                **data,
                "created_at": data["created_at"].isoformat() if data["created_at"] else None,
                "timestamp": utc_now_iso(),
            }
            self.publisher.publish("chat_message", payload, rooms=[self._ws_room_name(room)])
        return data

    # ---------- moderasi room chat ----------
    def delete_room_message(self, room_id: int, message_id: int, actor_id: int) -> None:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        self._check_room_access(room, actor_id)
        message = self.chat_repo.get_message(message_id)
        if message is None or message.room_id != room.id:
            raise NotFoundError(f"Pesan {message_id} tidak ditemukan")
        if message.sender_id != actor_id and not self._is_room_moderator(room, actor_id):
            raise PermissionDeniedError("Hanya pengirim atau moderator room yang boleh menghapus pesan")
        self.chat_repo.delete(message)
        self.chat_repo.commit()
        if self.publisher is not None:
            self.publisher.publish(
                "chat_message_deleted",
                {"room_id": room.id, "message_id": message_id},
                rooms=[self._ws_room_name(room)],
            )

    def mute_user(
        self,
        room_id: int,
        target_user_id: int,
        actor_id: int,
        duration_minutes: int = 10,
        reason: str | None = None,
    ) -> dict:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        self._check_room_access(room, actor_id)
        if not self._is_room_moderator(room, actor_id):
            raise PermissionDeniedError("Hanya kapten tim, panitia turnamen, atau admin yang boleh memute pengguna")
        if target_user_id == actor_id:
            raise InvalidInputError("Tidak dapat memute diri sendiri")
        target = self.repo.get_user(target_user_id)
        if target is None:
            raise NotFoundError(f"Pengguna {target_user_id} tidak ditemukan")
        if target.role == "admin":
            raise PermissionDeniedError("Tidak dapat memute akun Admin")
        muted_until = datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)
        mute = self.chat_repo.upsert_mute(
            room.id,
            target_user_id,
            muted_until=muted_until,
            muted_by=actor_id,
            reason=(reason or "").strip() or None,
        )
        self.chat_repo.commit()
        return {
            "id": mute.id,
            "room_id": mute.room_id,
            "user_id": mute.user_id,
            "username": target.username,
            "muted_by": mute.muted_by,
            "reason": mute.reason,
            "muted_until": mute.muted_until,
        }

    def unmute_user(self, room_id: int, target_user_id: int, actor_id: int) -> None:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        self._check_room_access(room, actor_id)
        if not self._is_room_moderator(room, actor_id):
            raise PermissionDeniedError("Hanya kapten tim, panitia turnamen, atau admin yang boleh melepas mute")
        self.chat_repo.remove_mute(room.id, target_user_id)
        self.chat_repo.commit()
        self.strikes.clear(room.id, target_user_id)

    def list_active_mutes(self, room_id: int, actor_id: int) -> list[dict]:
        room = self.chat_repo.get_room(room_id)
        if room is None:
            raise NotFoundError(f"Chat room {room_id} tidak ditemukan")
        self._check_room_access(room, actor_id)
        if not self._is_room_moderator(room, actor_id):
            raise PermissionDeniedError("Hanya moderator room yang boleh melihat daftar mute")
        rows = self.chat_repo.list_active_mutes(room.id, datetime.now(timezone.utc))
        user_map = self.repo.get_users_by_ids({r.user_id for r in rows})
        return [
            {
                "id": r.id,
                "room_id": r.room_id,
                "user_id": r.user_id,
                "username": user_map[r.user_id].username if r.user_id in user_map else f"User #{r.user_id}",
                "muted_by": r.muted_by,
                "reason": r.reason,
                "muted_until": r.muted_until,
            }
            for r in rows
        ]

    # ---------- backwards-compatible match chat methods ----------
    def list_messages(self, match_id: int, user_id: int, limit: int = 50) -> list[dict]:
        room, created = self._ensure_match_room(match_id)
        self._check_room_access(room, user_id)
        if created:
            self.chat_repo.commit()
        return [self._message_to_dict(m, room) for m in self.chat_repo.list_for_room(room.id, limit)]

    def send_message(self, match_id: int, user_id: int, content: str) -> dict:
        room, created = self._ensure_match_room(match_id)
        self._check_room_access(room, user_id)
        if created:
            self.chat_repo.commit()
        return self.send_room_message(room.id, user_id, content)
