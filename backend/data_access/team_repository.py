from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from models import Match, MatchResult, Registration, Team, TeamGuestMember, TeamInvitation, TeamJoinRequest, TeamMember, Tournament, User, UserGameAccount


class TeamRepository:
    """Satu-satunya tempat akses database untuk entitas Team & TeamMember."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, obj):
        self.db.add(obj)
        self.db.flush()
        return obj

    def delete(self, obj) -> None:
        self.db.delete(obj)
        self.db.flush()

    def commit(self) -> None:
        self.db.commit()

    def get_team(self, team_id: int) -> Team | None:
        return self.db.get(Team, team_id)

    def find_by_name_and_game(self, game_id: int, name: str) -> Team | None:
        stmt = select(Team).where(
            Team.game_id == game_id,
            func.lower(Team.name) == name.lower(),
        )
        return self.db.scalars(stmt).first()

    def find_by_invite_code(self, invite_code: str) -> Team | None:
        stmt = select(Team).where(func.upper(Team.invite_code) == invite_code.upper())
        return self.db.scalars(stmt).first()

    def find_by_invite_code_for_update(self, invite_code: str) -> Team | None:
        """Kunci baris tim agar satu kode tidak bisa dipakai dua orang bersamaan."""
        stmt = (
            select(Team)
            .where(func.upper(Team.invite_code) == invite_code.upper())
            .with_for_update()
        )
        return self.db.scalars(stmt).first()

    def list_teams(
        self,
        game_id: int | None = None,
        q: str | None = None,
        limit: int = 100,
        offset: int = 0,
        viewer_id: int | None = None,
        mine: bool | None = None,
    ) -> list[Team]:
        stmt = select(Team)
        if mine is not None:
            my_ids = select(TeamMember.team_id).where(TeamMember.user_id == viewer_id)
            stmt = stmt.where(Team.id.in_(my_ids) if mine else Team.id.not_in(my_ids))
        if game_id is not None:
            stmt = stmt.where(Team.game_id == game_id)
        term = (q or "").strip().lower()
        if term:
            stmt = stmt.where(
                or_(
                    func.lower(Team.name).contains(term),
                    func.lower(Team.tag).contains(term),
                )
            )
        stmt = stmt.order_by(Team.id.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    def get_member(self, team_id: int, user_id: int) -> TeamMember | None:
        stmt = select(TeamMember).where(
            TeamMember.team_id == team_id,
            TeamMember.user_id == user_id,
        )
        return self.db.scalars(stmt).first()

    def list_members(self, team_id: int) -> list[TeamMember]:
        stmt = (
            select(TeamMember)
            .where(TeamMember.team_id == team_id)
            .order_by(TeamMember.joined_at, TeamMember.user_id)
        )
        return list(self.db.scalars(stmt).all())

    def member_user_ids(self, team_id: int) -> set[int]:
        stmt = select(TeamMember.user_id).where(TeamMember.team_id == team_id)
        return set(self.db.scalars(stmt).all())

    def count_members(self, team_id: int) -> int:
        """Total roster: anggota berakun + anggota manual."""
        return self.count_members_by_team_ids([team_id]).get(team_id, 0)

    def count_members_by_team_ids(self, team_ids: list[int]) -> dict[int, int]:
        ids = list(set(team_ids))
        counts: dict[int, int] = {}
        if not ids:
            return counts
        for model in (TeamMember, TeamGuestMember):
            stmt = (
                select(model.team_id, func.count())
                .where(model.team_id.in_(ids))
                .group_by(model.team_id)
            )
            for tid, cnt in self.db.execute(stmt).all():
                counts[tid] = counts.get(tid, 0) + cnt
        return counts

    def get_join_request(self, team_id: int, user_id: int) -> TeamJoinRequest | None:
        return self.db.get(TeamJoinRequest, (team_id, user_id))

    def list_pending_join_requests(self, team_id: int) -> list[TeamJoinRequest]:
        stmt = (
            select(TeamJoinRequest)
            .where(TeamJoinRequest.team_id == team_id, TeamJoinRequest.status == "pending")
            .order_by(TeamJoinRequest.updated_at, TeamJoinRequest.user_id)
        )
        return list(self.db.scalars(stmt).all())

    def list_guests(self, team_id: int) -> list[TeamGuestMember]:
        stmt = (
            select(TeamGuestMember)
            .where(TeamGuestMember.team_id == team_id)
            .order_by(TeamGuestMember.id)
        )
        return list(self.db.scalars(stmt).all())

    def get_guest(self, team_id: int, guest_id: int) -> TeamGuestMember | None:
        guest = self.db.get(TeamGuestMember, guest_id)
        return guest if guest is not None and guest.team_id == team_id else None

    def list_active_tournaments_for_team(
        self, team_id: int, statuses: tuple[str, ...]
    ) -> list[Tournament]:
        stmt = (
            select(Tournament)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(Registration.team_id == team_id, Tournament.status.in_(statuses))
        )
        return list(self.db.scalars(stmt).all())

    def list_team_registrations(self, team_id: int) -> list[Registration]:
        stmt = (
            select(Registration)
            .where(Registration.team_id == team_id)
            .order_by(Registration.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def list_team_matches(self, team_id: int) -> list[Match]:
        direct_stmt = select(Match).where(
            or_(Match.team1_id == team_id, Match.team2_id == team_id)
        )
        br_stmt = (
            select(Match)
            .join(Tournament, Match.tournament_id == Tournament.id)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(
                Registration.team_id == team_id,
                Tournament.format == "battle_royale_points",
            )
        )
        by_id: dict[int, Match] = {}
        for m in self.db.scalars(direct_stmt).all():
            by_id[m.id] = m
        for m in self.db.scalars(br_stmt).all():
            by_id[m.id] = m
        return sorted(
            by_id.values(),
            key=lambda m: (-m.tournament_id, m.round_number, m.match_number),
        )

    def latest_result(self, match_id: int) -> MatchResult | None:
        stmt = (
            select(MatchResult)
            .where(MatchResult.match_id == match_id)
            .order_by(MatchResult.id.desc())
            .limit(1)
        )
        return self.db.scalars(stmt).first()

    def get_invitation(self, team_id: int, user_id: int) -> TeamInvitation | None:
        return self.db.get(TeamInvitation, (team_id, user_id))

    def list_invitations(
        self, team_id: int | None = None, user_id: int | None = None, pending_only: bool = True
    ) -> list[TeamInvitation]:
        stmt = select(TeamInvitation).order_by(TeamInvitation.updated_at)
        if team_id is not None:
            stmt = stmt.where(TeamInvitation.team_id == team_id)
        if user_id is not None:
            stmt = stmt.where(TeamInvitation.user_id == user_id)
        if pending_only:
            stmt = stmt.where(TeamInvitation.status == "pending")
        return list(self.db.scalars(stmt).all())

    def in_game_ids(self, user_ids: list[int], game_id: int) -> dict[int, str]:
        stmt = select(UserGameAccount.user_id, UserGameAccount.in_game_id).where(
            UserGameAccount.user_id.in_(user_ids), UserGameAccount.game_id == game_id
        )
        return dict(self.db.execute(stmt).all())

    def suggest_usernames(self, team_id: int, q: str, limit: int = 10) -> list[User]:
        members = select(TeamMember.user_id).where(TeamMember.team_id == team_id)
        stmt = (
            select(User)
            .where(
                func.lower(User.username).startswith(q.lower(), autoescape=True),
                User.is_active.is_(True),
                User.id.not_in(members),
            )
            .order_by(User.username)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def count_user_teams(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(TeamMember).where(TeamMember.user_id == user_id)
        return self.db.scalar(stmt) or 0

    def count_user_teams_in_game(self, user_id: int, game_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(TeamMember)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.user_id == user_id, Team.game_id == game_id)
        )
        return self.db.scalar(stmt) or 0

    def count_pending_join_requests_by_user(self, user_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(TeamJoinRequest)
            .where(
                TeamJoinRequest.user_id == user_id,
                TeamJoinRequest.status == "pending",
            )
        )
        return self.db.scalar(stmt) or 0

    def has_game_account(self, user_id: int, game_id: int) -> bool:
        stmt = (
            select(UserGameAccount.id)
            .where(
                UserGameAccount.user_id == user_id,
                UserGameAccount.game_id == game_id,
            )
            .limit(1)
        )
        return self.db.scalars(stmt).first() is not None
