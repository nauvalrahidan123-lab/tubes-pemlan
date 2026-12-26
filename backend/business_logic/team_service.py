import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from business_logic.anti_abuse import AntiAbusePolicy
from business_logic.exceptions import (
    BusinessRuleError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from business_logic.notifier import INotifier, send_notification
from sqlalchemy import select
from models import Team, TeamGuestMember, TeamInvitation, TeamJoinRequest, TeamMember, UserProfile

ACTIVE_TOURNAMENT_STATUSES = ("open", "ongoing")
REJECT_COOLDOWN = timedelta(hours=24)
_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_TEAM_LOGOS_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads" / "teams"


def _delete_local_team_logo(logo_url: str | None) -> None:
    if not logo_url or not logo_url.startswith("/uploads/teams/") or ".." in logo_url:
        return
    clean = logo_url.split("#", 1)[0].split("?", 1)[0]
    filename = clean.removeprefix("/uploads/teams/")
    if not filename or "/" in filename or "\\" in filename:
        return
    (_TEAM_LOGOS_UPLOAD_DIR / filename).unlink(missing_ok=True)


class TeamService:
    """Aturan bisnis tim/squad. Bergantung pada abstraksi notifier (DIP)."""

    def __init__(
        self,
        team_repo,
        user_repo,
        tournament_repo,
        notifier: INotifier,
        policy: AntiAbusePolicy | None = None,
    ):
        self.team_repo = team_repo
        self.user_repo = user_repo
        self.tournament_repo = tournament_repo
        self.notifier = notifier
        self.policy = policy or AntiAbusePolicy()

    def _check_user_team_membership_limits(self, user_id: int, game_id: int) -> None:
        if not self.policy.strict_guards:
            return
        if self.team_repo.count_user_teams_in_game(user_id, game_id) >= self.policy.max_teams_per_game:
            raise BusinessRuleError(
                f"Kamu sudah tergabung di tim lain untuk game ini (maksimal {self.policy.max_teams_per_game} tim aktif per game)"
            )
        if self.team_repo.count_user_teams(user_id) >= self.policy.max_teams_total:
            raise BusinessRuleError(
                f"Kamu sudah mencapai batas maksimal {self.policy.max_teams_total} tim aktif"
            )

    def _require_game_ign(self, user_id: int, game_id: int) -> None:
        if not self.policy.strict_guards:
            return
        if not self.team_repo.has_game_account(user_id, game_id):
            raise BusinessRuleError(
                "Lengkapi akun game (IGN) untuk game ini di halaman Profil sebelum bergabung ke tim"
            )

    def _get_team(self, team_id: int) -> Team:
        team = self.team_repo.get_team(team_id)
        if team is None:
            raise NotFoundError(f"Tim {team_id} tidak ditemukan")
        return team

    @staticmethod
    def _member_to_dict(member: TeamMember) -> dict:
        return {
            "user_id": member.user_id,
            "username": member.user.username,
            "role": member.role,
            "joined_at": member.joined_at,
        }

    def _generate_unique_invite_code(self, length: int = 8) -> str:
        for _ in range(10):
            code = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(length))
            if self.team_repo.find_by_invite_code(code) is None:
                return code
        return "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(length + 4))

    def _team_to_summary(
        self,
        team: Team,
        member_count: int | None = None,
        include_invite_code: bool = False,
    ) -> dict:
        game = self.tournament_repo.get_game(team.game_id)
        return {
            "max_roster": game.roster_limit,
            "team_size": game.team_size,
            "min_accounts": game.min_accounts,
            "id": team.id,
            "name": team.name,
            "tag": team.tag,
            "game_id": team.game_id,
            "leader_id": team.leader_id,
            "description": team.description,
            "logo_url": team.logo_url,
            "invite_code": team.invite_code if include_invite_code else None,
            "member_count": (
                member_count if member_count is not None else self.team_repo.count_members(team.id)
            ),
            "created_at": team.created_at,
        }

    def create_team(
        self,
        actor_id: int,
        name: str,
        tag: str,
        game_id: int,
        description: str | None = None,
    ) -> dict:
        name = (name or "").strip()
        tag = (tag or "").strip()
        description = (description or "").strip() or None
        if len(name) < 3 or len(name) > 80:
            raise InvalidInputError("Nama tim harus 3-80 karakter")
        if len(tag) < 2 or len(tag) > 10:
            raise InvalidInputError("Tag tim harus 2-10 karakter")
        if description is not None and len(description) > 500:
            raise InvalidInputError("Deskripsi tim maksimal 500 karakter")

        if self.user_repo.get_by_id(actor_id) is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if self.tournament_repo.get_game(game_id) is None:
            raise NotFoundError(f"Game {game_id} tidak ditemukan")
        if self.team_repo.find_by_name_and_game(game_id, name) is not None:
            raise BusinessRuleError("Nama tim sudah digunakan pada game ini")
        self._check_user_team_membership_limits(actor_id, game_id)

        team = self.team_repo.add(
            Team(
                name=name,
                tag=tag,
                game_id=game_id,
                leader_id=actor_id,
                description=description,
                invite_code=self._generate_unique_invite_code(),
            )
        )
        self.team_repo.add(TeamMember(team_id=team.id, user_id=actor_id, role="leader"))
        self.team_repo.commit()
        return self.get_team_detail(team.id, viewer_id=actor_id)

    def list_teams(
        self,
        game_id: int | None = None,
        q: str | None = None,
        limit: int = 100,
        offset: int = 0,
        viewer_id: int | None = None,
        viewer_role: str | None = None,
        mine: bool | None = None,
    ) -> list[dict]:
        teams = self.team_repo.list_teams(
            game_id=game_id, q=q, limit=limit, offset=offset, viewer_id=viewer_id, mine=mine
        )
        counts = self.team_repo.count_members_by_team_ids([t.id for t in teams])
        if viewer_id is not None and viewer_role is None:
            viewer = self.user_repo.get_by_id(viewer_id)
            viewer_role = viewer.role if viewer else None
        is_admin = viewer_role == "admin"
        result = []
        for t in teams:
            is_leader = viewer_id is not None and t.leader_id == viewer_id
            summary = self._team_to_summary(
                t, member_count=counts.get(t.id, 0), include_invite_code=is_admin or is_leader
            )
            if is_leader:
                summary["pending_count"] = len(self.team_repo.list_pending_join_requests(t.id))
            result.append(summary)
        return result

    def get_team_detail(
        self,
        team_id: int,
        viewer_id: int | None = None,
        viewer_role: str | None = None,
    ) -> dict:
        team = self._get_team(team_id)
        if viewer_id is not None and viewer_role is None:
            viewer = self.user_repo.get_by_id(viewer_id)
            viewer_role = viewer.role if viewer else None
        member_rows = self.team_repo.list_members(team.id)
        # Kode sekali pakai hanya untuk kapten (dan admin) agar tidak tersebar sembarangan.
        can_see_invite_code = viewer_role == "admin" or (
            viewer_id is not None and team.leader_id == viewer_id
        )
        guest_rows = self.team_repo.list_guests(team.id)
        summary = self._team_to_summary(
            team,
            member_count=len(member_rows) + len(guest_rows),
            include_invite_code=can_see_invite_code,
        )
        in_game = self.team_repo.in_game_ids([m.user_id for m in member_rows], team.game_id)
        all_uids = {m.user_id for m in member_rows}
        join_req_rows = (
            self.team_repo.list_pending_join_requests(team.id)
            if viewer_id is not None and viewer_id == team.leader_id
            else []
        )
        inv_rows = (
            self.team_repo.list_invitations(team_id=team.id)
            if viewer_id is not None and viewer_id == team.leader_id
            else []
        )
        all_uids |= {r.user_id for r in join_req_rows} | {i.user_id for i in inv_rows}
        avatar_map: dict[int, str | None] = {}
        if all_uids:
            avatar_map = {
                uid: url
                for uid, url in self.team_repo.db.execute(
                    select(UserProfile.user_id, UserProfile.avatar_url).where(
                        UserProfile.user_id.in_(all_uids)
                    )
                ).all()
            }
        summary["members"] = [
            {
                **self._member_to_dict(m),
                "in_game_id": in_game.get(m.user_id),
                "avatar_url": avatar_map.get(m.user_id),
            }
            for m in member_rows
        ]
        summary["invitations"] = []
        summary["my_invitation"] = False
        summary["guests"] = [self._guest_to_dict(g) for g in guest_rows]
        summary["join_requests"] = []
        summary["my_request_status"] = None
        if viewer_id is not None:
            own = self.team_repo.get_join_request(team.id, viewer_id)
            summary["my_request_status"] = own.status if own else None
            if own is not None and own.status == "rejected":
                since = own.updated_at
                if since.tzinfo is None:
                    since = since.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - since >= REJECT_COOLDOWN:
                    summary["my_request_status"] = None
            invite = self.team_repo.get_invitation(team.id, viewer_id)
            summary["my_invitation"] = invite is not None and invite.status == "pending"
            if viewer_id == team.leader_id:
                summary["join_requests"] = [
                    {
                        "user_id": r.user_id,
                        "username": r.user.username,
                        "avatar_url": avatar_map.get(r.user_id),
                    }
                    for r in join_req_rows
                ]
                summary["invitations"] = [
                    {
                        "user_id": i.user_id,
                        "username": i.user.username,
                        "avatar_url": avatar_map.get(i.user_id),
                    }
                    for i in inv_rows
                ]
        return summary

    @staticmethod
    def _guest_to_dict(guest: TeamGuestMember) -> dict:
        return {
            "id": guest.id,
            "name": guest.name,
            "in_game_id": guest.in_game_id,
            "joined_at": guest.joined_at,
        }

    def assert_can_manage_logo(self, team_id: int, actor_id: int) -> Team:
        team = self._get_team(team_id)
        actor = self.user_repo.get_by_id(actor_id)
        is_admin = actor is not None and actor.role == "admin"
        if team.leader_id != actor_id and not is_admin:
            raise PermissionDeniedError("Hanya kapten tim atau admin yang boleh mengganti logo tim")
        return team

    def update_logo(self, team_id: int, actor_id: int, logo_url: str | None) -> dict:
        team = self.assert_can_manage_logo(team_id, actor_id)
        old_logo_url = team.logo_url
        team.logo_url = logo_url
        self.team_repo.commit()
        if old_logo_url and old_logo_url != logo_url:
            _delete_local_team_logo(old_logo_url)
        return self.get_team_detail(team.id, viewer_id=actor_id)

    def _check_active_roster_limit(self, team: Team) -> None:
        # Nama method dipertahankan agar seluruh jalur tambah anggota tetap kompatibel.
        active = self.team_repo.list_active_tournaments_for_team(
            team.id, ACTIVE_TOURNAMENT_STATUSES
        )
        if any(getattr(tournament, "status", None) == "ongoing" for tournament in active):
            raise BusinessRuleError("Roster tim terkunci karena turnamen sudah dimulai")
        game = self.tournament_repo.get_game(team.game_id)
        maximum = game.roster_limit if game is not None else None
        if game is not None and self.team_repo.count_members(team.id) + 1 > maximum:
            raise BusinessRuleError(
                f"Jumlah anggota tim sudah mencapai batas maksimum {maximum} orang untuk {game.name}"
            )

    def _check_active_roster_minimum(self, team: Team, removing_account: bool = False) -> None:
        active = self.team_repo.list_active_tournaments_for_team(
            team.id, ACTIVE_TOURNAMENT_STATUSES
        )
        if any(getattr(tournament, "status", None) == "ongoing" for tournament in active):
            raise BusinessRuleError("Roster tim terkunci karena turnamen sudah dimulai")
        if not active:
            return
        game = self.tournament_repo.get_game(team.game_id)
        if game is not None and self.team_repo.count_members(team.id) - 1 < game.team_size:
            raise BusinessRuleError(
                "Tidak dapat mengurangi anggota di bawah ukuran minimum saat tim sedang terdaftar di turnamen aktif"
            )
        if (
            removing_account
            and game is not None
            and len(self.team_repo.list_members(team.id)) - 1 < game.min_accounts
        ):
            raise BusinessRuleError(
                f"Tim yang terdaftar di turnamen butuh minimal {game.min_accounts} anggota berakun"
            )

    def _sync_lineups(self, team: Team, user_id: int | None = None, guest_id: int | None = None) -> None:
        """Buang pemain yang keluar dari lineup tersimpan, lalu isi slot inti yang kosong."""
        game = self.tournament_repo.get_game(team.game_id)
        active = {
            t.id for t in self.team_repo.list_active_tournaments_for_team(team.id, ("open",))
        }
        for reg in self.team_repo.list_team_registrations(team.id):
            if reg.tournament_id not in active or not reg.roster_snapshot:
                continue

            def gone(item):
                if user_id is not None:
                    return item.get("user_id") == user_id
                return item.get("guest_id") == guest_id

            snapshot = [dict(i) for i in reg.roster_snapshot if not gone(i)]
            if len(snapshot) == len(reg.roster_snapshot):
                continue
            starters = sum(i.get("role") == "starter" for i in snapshot)
            listed_users = {i.get("user_id") for i in snapshot}
            listed_guests = {i.get("guest_id") for i in snapshot}
            members = self.team_repo.list_members(team.id)
            in_game = self.team_repo.in_game_ids([m.user_id for m in members], team.game_id)
            spare = [
                {"user_id": m.user_id, "username": m.user.username, "team_role": m.role,
                 "in_game_id": in_game.get(m.user_id), "server_id": None}
                for m in members if m.user_id not in listed_users
            ] + [
                {"user_id": None, "guest_id": g.id, "username": g.name, "team_role": "guest",
                 "in_game_id": g.in_game_id, "server_id": None}
                for g in self.team_repo.list_guests(team.id) if g.id not in listed_guests
            ]
            # Cadangan berakun naik lebih dulu, baru tamu, baru anggota di luar lineup.
            bench = sorted(
                (i for i in snapshot if i.get("role") == "substitute"),
                key=lambda i: i.get("user_id") is None,
            )
            for item in (bench + spare)[: max(game.team_size - starters, 0)]:
                item["role"] = "starter"
                if item not in snapshot:
                    snapshot.append(item)
            reg.roster_snapshot = snapshot

    def _clear_join_request(self, team_id: int, user_id: int) -> None:
        request = self.team_repo.get_join_request(team_id, user_id)
        if request is not None:
            self.team_repo.delete(request)

    def request_join(self, team_id: int, actor_id: int) -> None:
        team = self._get_team(team_id)
        actor = self.user_repo.get_by_id(actor_id)
        if actor is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        if self.team_repo.get_member(team.id, actor_id) is not None:
            raise BusinessRuleError("Kamu sudah menjadi anggota tim ini")
        self._require_game_ign(actor_id, team.game_id)
        self._check_user_team_membership_limits(actor_id, team.game_id)
        now = datetime.now(timezone.utc)
        request = self.team_repo.get_join_request(team.id, actor_id)
        if (
            self.policy.strict_guards
            and (request is None or request.status != "pending")
            and self.team_repo.count_pending_join_requests_by_user(actor_id)
            >= self.policy.max_pending_join_requests
        ):
            raise BusinessRuleError(
                f"Maksimal {self.policy.max_pending_join_requests} permintaan gabung tim yang menunggu persetujuan secara bersamaan"
            )
        if request is None:
            self.team_repo.add(
                TeamJoinRequest(team_id=team.id, user_id=actor_id, status="pending", updated_at=now)
            )
        elif request.status == "pending":
            raise BusinessRuleError("Permintaan gabung kamu masih menunggu persetujuan")
        else:
            rejected_at = request.updated_at
            if rejected_at.tzinfo is None:
                rejected_at = rejected_at.replace(tzinfo=timezone.utc)
            if now - rejected_at < REJECT_COOLDOWN:
                raise BusinessRuleError(
                    "Permintaanmu ditolak. Coba lagi 24 jam setelah penolakan"
                )
            request.status = "pending"
            request.updated_at = now
        self.team_repo.commit()
        send_notification(
            self.notifier,
            team.leader_id,
            f"{actor.username} minta gabung ke tim '{team.name}'",
            target_url=f"/teams/{team.id}",
        )

    def _get_pending_request(self, team: Team, actor_id: int, user_id: int) -> TeamJoinRequest:
        if team.leader_id != actor_id:
            raise PermissionDeniedError("Hanya kapten tim yang boleh memproses permintaan gabung")
        request = self.team_repo.get_join_request(team.id, user_id)
        if request is None or request.status != "pending":
            raise NotFoundError("Permintaan gabung tidak ditemukan")
        return request

    def approve_join_request(self, team_id: int, actor_id: int, user_id: int) -> None:
        team = self._get_team(team_id)
        request = self._get_pending_request(team, actor_id, user_id)
        self._check_active_roster_limit(team)
        self._check_user_team_membership_limits(user_id, team.game_id)
        self.team_repo.delete(request)
        invite = self.team_repo.get_invitation(team.id, user_id)
        if invite is not None:
            self.team_repo.delete(invite)
        self.team_repo.add(TeamMember(team_id=team.id, user_id=user_id, role="member"))
        self.team_repo.commit()
        send_notification(
            self.notifier,
            user_id,
            f"Permintaan gabung ke tim '{team.name}' diterima",
            target_url=f"/teams/{team.id}",
        )

    def reject_join_request(self, team_id: int, actor_id: int, user_id: int) -> None:
        team = self._get_team(team_id)
        request = self._get_pending_request(team, actor_id, user_id)
        request.status = "rejected"
        request.updated_at = datetime.now(timezone.utc)
        self.team_repo.commit()
        send_notification(
            self.notifier,
            user_id,
            f"Permintaan gabung ke tim '{team.name}' ditolak",
            target_url=f"/teams/{team.id}",
        )

    def add_guest(
        self, team_id: int, actor_id: int, name: str, in_game_id: str | None = None
    ) -> dict:
        team = self._get_team(team_id)
        if team.leader_id != actor_id:
            raise PermissionDeniedError("Hanya kapten tim yang boleh menambahkan anggota")
        name = (name or "").strip()
        in_game_id = (in_game_id or "").strip() or None
        if len(name) < 2 or len(name) > 50:
            raise InvalidInputError("Nama anggota harus 2-50 karakter")
        if any(g.name.lower() == name.lower() for g in self.team_repo.list_guests(team.id)):
            raise BusinessRuleError("Nama anggota manual sudah ada di tim ini")
        self._check_active_roster_limit(team)
        game = self.tournament_repo.get_game(team.game_id)
        max_guests = game.roster_limit - game.min_accounts
        if len(self.team_repo.list_guests(team.id)) >= max_guests:
            raise BusinessRuleError(f"Maksimal {max_guests} anggota tanpa akun untuk {game.name}")
        guest = self.team_repo.add(
            TeamGuestMember(team_id=team.id, name=name, in_game_id=in_game_id)
        )
        self.team_repo.commit()
        return self._guest_to_dict(guest)

    def remove_guest(self, team_id: int, actor_id: int, guest_id: int) -> None:
        team = self._get_team(team_id)
        if team.leader_id != actor_id:
            raise PermissionDeniedError("Hanya kapten tim yang boleh mengeluarkan anggota")
        guest = self.team_repo.get_guest(team.id, guest_id)
        if guest is None:
            raise NotFoundError("Anggota tidak ditemukan di tim ini")
        self._check_active_roster_minimum(team)
        self.team_repo.delete(guest)
        self._sync_lineups(team, guest_id=guest_id)
        self.team_repo.commit()

    def _require_leader(self, team_id: int, actor_id: int) -> Team:
        team = self._get_team(team_id)
        if team.leader_id != actor_id:
            raise PermissionDeniedError("Hanya kapten tim yang boleh melakukan ini")
        return team

    def invite_member(self, team_id: int, actor_id: int, username: str) -> dict:
        team = self._require_leader(team_id, actor_id)
        username = (username or "").strip()
        if not username:
            raise InvalidInputError("Username wajib diisi")
        target = self.user_repo.get_by_username(username)
        # Harus sama persis, termasuk huruf besar/kecil.
        if target is None or target.username != username:
            raise NotFoundError(f"Pengguna '{username}' tidak ditemukan")
        if self.team_repo.get_member(team.id, target.id) is not None:
            raise BusinessRuleError("Pengguna sudah menjadi anggota tim ini")
        self._check_active_roster_limit(team)

        now = datetime.now(timezone.utc)
        invite = self.team_repo.get_invitation(team.id, target.id)
        if invite is None:
            self.team_repo.add(
                TeamInvitation(team_id=team.id, user_id=target.id, status="pending", updated_at=now)
            )
        elif invite.status == "pending":
            raise BusinessRuleError("Undangan untuk pengguna ini masih menunggu jawaban")
        else:
            rejected_at = invite.updated_at
            if rejected_at.tzinfo is None:
                rejected_at = rejected_at.replace(tzinfo=timezone.utc)
            if now - rejected_at < REJECT_COOLDOWN:
                raise BusinessRuleError("Undangan ditolak. Undang lagi setelah 24 jam")
            invite.status = "pending"
            invite.updated_at = now
        self.team_repo.commit()
        send_notification(
            self.notifier,
            target.id,
            f"Kamu diundang ke tim '{team.name}'. Buka menu Tim untuk menjawab",
            target_url=f"/teams/{team.id}",
        )
        return {"user_id": target.id, "username": target.username}

    def _pending_invitation(self, team_id: int, user_id: int) -> TeamInvitation:
        invite = self.team_repo.get_invitation(team_id, user_id)
        if invite is None or invite.status != "pending":
            raise NotFoundError("Undangan tidak ditemukan")
        return invite

    def accept_invitation(self, team_id: int, actor_id: int) -> dict:
        team = self._get_team(team_id)
        invite = self._pending_invitation(team.id, actor_id)
        self._check_active_roster_limit(team)
        self._require_game_ign(actor_id, team.game_id)
        self._check_user_team_membership_limits(actor_id, team.game_id)
        self.team_repo.delete(invite)
        self._clear_join_request(team.id, actor_id)
        self.team_repo.add(TeamMember(team_id=team.id, user_id=actor_id, role="member"))
        self.team_repo.commit()
        actor = self.user_repo.get_by_id(actor_id)
        send_notification(
            self.notifier,
            team.leader_id,
            f"{actor.username} menerima undangan tim '{team.name}'",
            target_url=f"/teams/{team.id}",
        )
        return self.get_team_detail(team.id, viewer_id=actor_id)

    def decline_invitation(self, team_id: int, actor_id: int) -> None:
        team = self._get_team(team_id)
        invite = self._pending_invitation(team.id, actor_id)
        invite.status = "rejected"
        invite.updated_at = datetime.now(timezone.utc)
        self.team_repo.commit()

    def cancel_invitation(self, team_id: int, actor_id: int, user_id: int) -> None:
        self._require_leader(team_id, actor_id)
        self.team_repo.delete(self._pending_invitation(team_id, user_id))
        self.team_repo.commit()

    def my_invitations(self, actor_id: int) -> list[dict]:
        return [self._team_to_summary(i.team) for i in self.team_repo.list_invitations(user_id=actor_id)]

    def suggest_users(self, team_id: int, actor_id: int, q: str) -> list[dict]:
        self._require_leader(team_id, actor_id)
        q = q.strip()
        if not q:
            return []
        return [{"user_id": u.id, "username": u.username} for u in self.team_repo.suggest_usernames(team_id, q)]

    def cancel_join_request(self, team_id: int, actor_id: int) -> None:
        request = self.team_repo.get_join_request(team_id, actor_id)
        if request is None or request.status != "pending":
            raise NotFoundError("Permintaan gabung tidak ditemukan")
        self.team_repo.delete(request)
        self.team_repo.commit()

    def update_team(self, team_id: int, actor_id: int, name: str, tag: str, description: str | None) -> dict:
        team = self._require_leader(team_id, actor_id)
        name, tag = name.strip(), tag.strip()
        if len(name) < 3 or len(tag) < 2:
            raise InvalidInputError("Nama minimal 3 karakter dan tag minimal 2 karakter")
        same = self.team_repo.find_by_name_and_game(team.game_id, name)
        if same is not None and same.id != team.id:
            raise BusinessRuleError("Nama tim sudah digunakan pada game ini")
        team.name, team.tag = name, tag
        team.description = (description or "").strip() or None
        self.team_repo.commit()
        return self.get_team_detail(team.id, viewer_id=actor_id)

    def remove_member(self, team_id: int, actor_id: int, target_user_id: int) -> None:
        team = self._get_team(team_id)
        if actor_id != team.leader_id and actor_id != target_user_id:
            raise PermissionDeniedError(
                "Hanya kapten tim atau anggota yang bersangkutan yang boleh mengeluarkan anggota"
            )
        if target_user_id == team.leader_id:
            raise BusinessRuleError("Kapten tim tidak dapat keluar atau dikeluarkan dari tim")

        member = self.team_repo.get_member(team.id, target_user_id)
        if member is None:
            raise NotFoundError("Anggota tidak ditemukan di tim ini")

        self._check_active_roster_minimum(team, removing_account=True)

        self.team_repo.delete(member)
        self._sync_lineups(team, user_id=target_user_id)
        self.team_repo.commit()
        if actor_id != target_user_id:
            send_notification(
                self.notifier,
                target_user_id,
                f"Kamu telah dikeluarkan dari tim '{team.name}'",
                target_url=f"/teams/{team.id}",
            )

    def leave_team(self, team_id: int, actor_id: int) -> None:
        self.remove_member(team_id, actor_id, actor_id)

    def transfer_leader(self, team_id: int, actor_id: int, new_leader_id: int) -> dict:
        team = self._get_team(team_id)
        if team.leader_id != actor_id:
            raise PermissionDeniedError("Hanya kapten tim yang boleh memindahkan kepemimpinan")
        if new_leader_id == actor_id:
            raise InvalidInputError("Pengguna tersebut sudah menjadi kapten tim")
        old_leader = self.team_repo.get_member(team.id, actor_id)
        new_leader = self.team_repo.get_member(team.id, new_leader_id)
        if new_leader is None:
            raise NotFoundError("Calon kapten bukan anggota tim ini")
        if old_leader is not None:
            old_leader.role = "member"
        new_leader.role = "leader"
        team.leader_id = new_leader_id
        self.team_repo.commit()
        send_notification(
            self.notifier,
            new_leader_id,
            f"Kamu kini menjadi kapten tim '{team.name}'",
            target_url=f"/teams/{team.id}",
        )
        return self.get_team_detail(team.id, viewer_id=actor_id)

    def delete_team(self, team_id: int, actor_id: int) -> bool:
        team = self._get_team(team_id)
        actor = self.user_repo.get_by_id(actor_id)
        is_admin = actor is not None and actor.role == "admin"
        if team.leader_id != actor_id and not is_admin:
            raise PermissionDeniedError("Hanya kapten tim atau admin yang boleh membubarkan tim")
        active = self.team_repo.list_active_tournaments_for_team(
            team.id, ACTIVE_TOURNAMENT_STATUSES
        )
        if active:
            raise BusinessRuleError(
                "Tim tidak dapat dibubarkan karena sedang terdaftar di turnamen aktif"
            )
        if self.team_repo.list_team_matches(team.id):
            raise BusinessRuleError(
                "Tim tidak dapat dibubarkan karena sudah memiliki riwayat pertandingan"
            )
        for reg in self.team_repo.list_team_registrations(team.id):
            self.team_repo.delete(reg)
        for invite in self.team_repo.list_invitations(team_id=team.id, pending_only=False):
            self.team_repo.delete(invite)
        self.team_repo.delete(team)
        self.team_repo.commit()
        return is_admin and team.leader_id != actor_id

    def join_by_invite_code(self, actor_id: int, invite_code: str) -> dict:
        code = (invite_code or "").strip().upper()
        if not code:
            raise InvalidInputError("Kode undangan wajib diisi")
        if self.user_repo.get_by_id(actor_id) is None:
            raise NotFoundError("Pengguna tidak ditemukan")
        team = self.team_repo.find_by_invite_code_for_update(code)
        if team is None:
            raise NotFoundError("Kode undangan tim tidak ditemukan")
        if self.team_repo.get_member(team.id, actor_id) is not None:
            raise BusinessRuleError("Kamu sudah menjadi anggota tim ini")

        self._check_active_roster_limit(team)
        self._require_game_ign(actor_id, team.game_id)
        self._check_user_team_membership_limits(actor_id, team.game_id)

        self.team_repo.add(TeamMember(team_id=team.id, user_id=actor_id, role="member"))
        self._clear_join_request(team.id, actor_id)
        invite = self.team_repo.get_invitation(team.id, actor_id)
        if invite is not None:
            self.team_repo.delete(invite)
        # Kode sekali pakai: langsung diganti setelah dipakai.
        team.invite_code = self._generate_unique_invite_code()
        self.team_repo.commit()
        actor = self.user_repo.get_by_id(actor_id)
        if actor is not None:
            send_notification(
                self.notifier,
                team.leader_id,
                f"{actor.username} bergabung ke tim '{team.name}' via kode undangan",
                target_url=f"/teams/{team.id}",
            )
        return self.get_team_detail(team.id, viewer_id=actor_id)

    def get_team_history(self, team_id: int) -> dict:
        team = self._get_team(team_id)

        tournaments = []
        for reg in self.team_repo.list_team_registrations(team.id):
            t = self.tournament_repo.get_tournament(reg.tournament_id)
            if t is None:
                continue
            tournaments.append(
                {
                    "tournament_id": t.id,
                    "tournament_name": t.name,
                    "game_id": t.game_id,
                    "format": t.format,
                    "status": t.status,
                    "registered_at": reg.created_at,
                }
            )

        matches = []
        for m in self.team_repo.list_team_matches(team.id):
            t = self.tournament_repo.get_tournament(m.tournament_id)
            result = self.team_repo.latest_result(m.id)
            score_p1 = result.score_p1 if result else None
            score_p2 = result.score_p2 if result else None
            placement = kills = points = None

            if t is not None and t.format == "battle_royale_points":
                score_p1 = score_p2 = None
                entries = (result.details or {}).get("entries", []) if result else []
                entry = next((e for e in entries if e.get("participant_id") == team.id), None)
                if entry is not None:
                    placement = entry.get("placement")
                    kills = entry.get("kills")
                    points = entry.get("points")
                outcome = "win" if placement == 1 else ("played" if m.status == "verified" else "pending")
            else:
                if m.status != "verified":
                    outcome = "pending"
                elif m.winner_team_id is None:
                    outcome = "draw"
                elif m.winner_team_id == team.id:
                    outcome = "win"
                else:
                    outcome = "loss"

            matches.append(
                {
                    "match_id": m.id,
                    "tournament_id": m.tournament_id,
                    "tournament_name": t.name if t else "",
                    "round_number": m.round_number,
                    "match_number": m.match_number,
                    "status": m.status,
                    "team1_id": m.team1_id,
                    "team2_id": m.team2_id,
                    "winner_team_id": m.winner_team_id,
                    "outcome": outcome,
                    "score_p1": score_p1,
                    "score_p2": score_p2,
                    "placement": placement,
                    "kills": kills,
                    "points": points,
                }
            )

        return {
            "team_id": team.id,
            "team_name": team.name,
            "tag": team.tag,
            "game_id": team.game_id,
            "tournaments": tournaments,
            "matches": matches,
        }
