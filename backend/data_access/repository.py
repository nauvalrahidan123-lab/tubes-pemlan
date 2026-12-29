from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from models import (
    Game, Match, MatchResult, Registration, Team, TeamGuestMember, TeamMember, Tournament,
    TournamentAnnouncement, TournamentStaff, User, UserGameAccount,
)


class TournamentRepository:
    """Satu-satunya tempat yang bicara langsung ke database (via ORM)."""

    def __init__(self, db: Session):
        self.db = db

    # generic
    def add(self, obj):
        self.db.add(obj)
        self.db.flush()
        return obj

    def commit(self) -> None:
        self.db.commit()

    # lookup
    def get_user(self, user_id: int):
        return self.db.get(User, user_id)

    def get_user_by_username(self, username: str):
        stmt = select(User).where(func.lower(User.username) == username.lower())
        return self.db.scalars(stmt).first()

    def get_users_by_ids(self, user_ids: set[int] | list[int]) -> dict[int, User]:
        ids = list(set(user_ids))
        if not ids:
            return {}
        rows = self.db.scalars(select(User).where(User.id.in_(ids))).all()
        return {u.id: u for u in rows}

    def get_game(self, game_id: int):
        return self.db.get(Game, game_id)

    def get_tournament(self, tournament_id: int):
        return self.db.get(Tournament, tournament_id)

    def get_tournaments_by_ids(self, tournament_ids: set[int] | list[int]) -> dict[int, Tournament]:
        ids = list(set(tournament_ids))
        if not ids:
            return {}
        rows = self.db.scalars(select(Tournament).where(Tournament.id.in_(ids))).all()
        return {t.id: t for t in rows}

    def get_tournament_for_update(self, tournament_id: int):
        bind = self.db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = select(Tournament).where(Tournament.id == tournament_id).with_for_update()
            return self.db.scalars(stmt).first()
        return self.db.get(Tournament, tournament_id)

    def list_tournaments(
        self,
        game_id: int | None = None,
        status: str | None = None,
        q: str | None = None,
        limit: int = 100,
        offset: int = 0,
        viewer_id: int | None = None,
        see_all: bool = True,
    ) -> list[Tournament]:
        stmt = select(Tournament).options(joinedload(Tournament.organizer))
        if not see_all:
            visible = [
                and_(Tournament.status.not_in(("draft", "cancelled")), Tournament.is_private.is_(False))
            ]
            if viewer_id is not None:
                my_teams = select(TeamMember.team_id).where(TeamMember.user_id == viewer_id)
                visible += [
                    Tournament.organizer_id == viewer_id,
                    and_(
                        Tournament.status != "cancelled",
                        Tournament.id.in_(
                            select(TournamentStaff.tournament_id).where(
                                TournamentStaff.user_id == viewer_id
                            )
                        ),
                    ),
                    and_(
                        Tournament.status != "cancelled",
                        Tournament.id.in_(
                            select(Registration.tournament_id).where(
                                or_(
                                    Registration.user_id == viewer_id,
                                    Registration.team_id.in_(my_teams),
                                )
                            )
                        ),
                    ),
                ]
            stmt = stmt.where(or_(*visible))
        if game_id is not None:
            stmt = stmt.where(Tournament.game_id == game_id)
        if status:
            stmt = stmt.where(Tournament.status == status)
        term = (q or "").strip().lower()
        if term:
            stmt = stmt.where(
                or_(
                    func.lower(Tournament.name).contains(term),
                    func.lower(func.coalesce(Tournament.description, "")).contains(term),
                )
            )
        stmt = stmt.order_by(Tournament.id.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    def list_tournaments_by_organizer(self, organizer_id: int) -> list[Tournament]:
        stmt = (
            select(Tournament)
            .where(Tournament.organizer_id == organizer_id)
            .order_by(Tournament.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    # registrations
    def count_registrations(self, tournament_id: int) -> int:
        stmt = select(func.count()).select_from(Registration).where(
            Registration.tournament_id == tournament_id)
        return self.db.scalar(stmt) or 0

    def count_approved_registrations(self, tournament_id: int) -> int:
        stmt = select(func.count()).select_from(Registration).where(
            Registration.tournament_id == tournament_id,
            Registration.approval_status == "approved",
        )
        return self.db.scalar(stmt) or 0

    def count_approved_registrations_for_tournaments(
        self, tournament_ids: set[int] | list[int]
    ) -> dict[int, int]:
        ids = list(set(tournament_ids))
        if not ids:
            return {}
        stmt = (
            select(Registration.tournament_id, func.count())
            .where(
                Registration.tournament_id.in_(ids),
                Registration.approval_status == "approved",
            )
            .group_by(Registration.tournament_id)
        )
        return {tid: cnt for tid, cnt in self.db.execute(stmt).all()}

    def list_user_joined_tournament_ids(self, user_id: int) -> list[int]:
        team_ids = self.list_user_team_ids(user_id)
        cond = Registration.user_id == user_id
        if team_ids:
            cond = or_(cond, Registration.team_id.in_(team_ids))
        stmt = select(Registration.tournament_id).where(cond).distinct()
        return list(self.db.scalars(stmt).all())

    def find_next_waitlisted_registration(self, tournament_id: int) -> Registration | None:
        stmt = (
            select(Registration)
            .where(
                Registration.tournament_id == tournament_id,
                Registration.approval_status == "waitlisted",
            )
            .order_by(Registration.created_at.asc(), Registration.id.asc())
            .limit(1)
        )
        return self.db.scalars(stmt).first()

    def find_registration(self, tournament_id: int, user_id: int):
        stmt = select(Registration).where(
            Registration.tournament_id == tournament_id, Registration.user_id == user_id)
        return self.db.scalars(stmt).first()

    def list_registrations(self, tournament_id: int) -> list[Registration]:
        stmt = select(Registration).where(
            Registration.tournament_id == tournament_id).order_by(Registration.id)
        return list(self.db.scalars(stmt).all())

    # matches
    def get_match(self, match_id: int):
        return self.db.get(Match, match_id)

    def find_match(self, tournament_id: int, round_number: int, match_number: int):
        stmt = select(Match).where(
            Match.tournament_id == tournament_id,
            Match.round_number == round_number,
            Match.match_number == match_number)
        return self.db.scalars(stmt).first()

    def list_matches(self, tournament_id: int) -> list[Match]:
        stmt = select(Match).where(Match.tournament_id == tournament_id).order_by(
            Match.round_number, Match.match_number)
        return list(self.db.scalars(stmt).all())

    def latest_result(self, match_id: int):
        stmt = select(MatchResult).where(MatchResult.match_id == match_id).order_by(
            MatchResult.id.desc()).limit(1)
        return self.db.scalars(stmt).first()

    def latest_results_by_match_ids(self, match_ids: list[int]) -> dict[int, MatchResult]:
        ids = list(set(match_ids))
        if not ids:
            return {}
        stmt = (
            select(MatchResult)
            .where(MatchResult.match_id.in_(ids))
            .order_by(MatchResult.id.desc())
        )
        latest: dict[int, MatchResult] = {}
        for res in self.db.scalars(stmt).all():
            if res.match_id not in latest:
                latest[res.match_id] = res
        return latest

    def list_results(self, match_id: int) -> list[MatchResult]:
        stmt = select(MatchResult).where(MatchResult.match_id == match_id).order_by(
            MatchResult.id.asc())
        return list(self.db.scalars(stmt).all())
    
    # generic delete
    def delete(self, obj) -> None:
        self.db.delete(obj)
        self.db.flush()

    # games
    def list_games(self) -> list[Game]:
        return list(self.db.scalars(select(Game).order_by(Game.name)).all())

    def find_game_by_name(self, name: str):
        stmt = select(Game).where(func.lower(Game.name) == name.lower())
        return self.db.scalars(stmt).first()
    
    def get_registration(self, registration_id: int):
        return self.db.get(Registration, registration_id)

    # teams
    def get_team(self, team_id: int):
        return self.db.get(Team, team_id)

    def get_teams_by_ids(self, team_ids: set[int] | list[int]) -> dict[int, Team]:
        ids = list(set(team_ids))
        if not ids:
            return {}
        rows = self.db.scalars(select(Team).where(Team.id.in_(ids))).all()
        return {t.id: t for t in rows}

    def find_team_registration(self, tournament_id: int, team_id: int):
        stmt = select(Registration).where(
            Registration.tournament_id == tournament_id,
            Registration.team_id == team_id,
        )
        return self.db.scalars(stmt).first()

    def list_team_guests(self, team_id: int) -> list[TeamGuestMember]:
        stmt = (
            select(TeamGuestMember)
            .where(TeamGuestMember.team_id == team_id)
            .order_by(TeamGuestMember.id)
        )
        return list(self.db.scalars(stmt).all())

    def has_hosted_tournament(self, user_id: int) -> bool:
        stmt = select(Tournament.id).where(Tournament.organizer_id == user_id).limit(1)
        return self.db.scalar(stmt) is not None

    def list_team_members(self, team_id: int) -> list[TeamMember]:
        stmt = (
            select(TeamMember)
            .where(TeamMember.team_id == team_id)
            .order_by(TeamMember.joined_at, TeamMember.user_id)
        )
        return list(self.db.scalars(stmt).all())

    def list_team_member_ids(self, team_id: int) -> set[int]:
        stmt = select(TeamMember.user_id).where(TeamMember.team_id == team_id)
        return set(self.db.scalars(stmt).all())

    def find_conflicting_team_member_ids(self, tournament_id: int, user_ids: set[int]) -> set[int]:
        if not user_ids:
            return set()
        stmt = (
            select(TeamMember.user_id)
            .join(Registration, Registration.team_id == TeamMember.team_id)
            .where(
                Registration.tournament_id == tournament_id,
                Registration.approval_status != "rejected",
                TeamMember.user_id.in_(user_ids),
            )
        )
        return set(self.db.scalars(stmt).all())

    def find_user_team_registrations_in_tournament(
        self, tournament_id: int, user_id: int
    ) -> list[Registration]:
        stmt = (
            select(Registration)
            .join(TeamMember, TeamMember.team_id == Registration.team_id)
            .where(
                Registration.tournament_id == tournament_id,
                TeamMember.user_id == user_id,
            )
        )
        return list(self.db.scalars(stmt).all())

    def list_user_registrations(self, user_id: int) -> list[Registration]:
        stmt = (
            select(Registration)
            .where(Registration.user_id == user_id)
            .order_by(Registration.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def list_user_team_ids(self, user_id: int) -> list[int]:
        stmt = select(TeamMember.team_id).where(TeamMember.user_id == user_id)
        return list(self.db.scalars(stmt).all())

    def list_team_registrations_for_teams(self, team_ids: list[int]) -> list[Registration]:
        if not team_ids:
            return []
        stmt = (
            select(Registration)
            .where(Registration.team_id.in_(team_ids))
            .order_by(Registration.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def list_user_individual_matches(self, user_id: int) -> list[Match]:
        direct_stmt = select(Match).where(
            or_(Match.player1_id == user_id, Match.player2_id == user_id)
        )
        br_stmt = (
            select(Match)
            .join(Tournament, Match.tournament_id == Tournament.id)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(
                Registration.user_id == user_id,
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

    def list_matches_for_teams(self, team_ids: list[int]) -> list[Match]:
        if not team_ids:
            return []
        direct_stmt = select(Match).where(
            or_(Match.team1_id.in_(team_ids), Match.team2_id.in_(team_ids))
        )
        br_stmt = (
            select(Match)
            .join(Tournament, Match.tournament_id == Tournament.id)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(
                Registration.team_id.in_(team_ids),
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

    # E1: user game accounts
    def get_user_game_account(self, user_id: int, game_id: int) -> UserGameAccount | None:
        stmt = select(UserGameAccount).where(
            UserGameAccount.user_id == user_id,
            UserGameAccount.game_id == game_id,
        )
        return self.db.scalars(stmt).first()

    def get_user_game_accounts_map(
        self, user_ids: set[int] | list[int], game_id: int
    ) -> dict[int, UserGameAccount]:
        ids = list(set(user_ids))
        if not ids:
            return {}
        stmt = select(UserGameAccount).where(
            UserGameAccount.game_id == game_id,
            UserGameAccount.user_id.in_(ids),
        )
        return {acc.user_id: acc for acc in self.db.scalars(stmt).all()}

    # E2: tournament staff
    def get_staff(self, tournament_id: int, user_id: int) -> TournamentStaff | None:
        stmt = select(TournamentStaff).where(
            TournamentStaff.tournament_id == tournament_id,
            TournamentStaff.user_id == user_id,
        )
        return self.db.scalars(stmt).first()

    def list_staff(self, tournament_id: int) -> list[TournamentStaff]:
        stmt = (
            select(TournamentStaff)
            .options(joinedload(TournamentStaff.user))
            .where(TournamentStaff.tournament_id == tournament_id)
            .order_by(TournamentStaff.created_at.asc(), TournamentStaff.user_id.asc())
        )
        return list(self.db.scalars(stmt).all())

    def list_staff_user_ids(
        self, tournament_id: int, roles: tuple[str, ...] | None = None
    ) -> set[int]:
        stmt = select(TournamentStaff.user_id).where(
            TournamentStaff.tournament_id == tournament_id
        )
        if roles is not None:
            stmt = stmt.where(TournamentStaff.staff_role.in_(roles))
        return set(self.db.scalars(stmt).all())

    def list_tournaments_by_staff(self, user_id: int) -> list[Tournament]:
        stmt = (
            select(Tournament)
            .join(TournamentStaff, TournamentStaff.tournament_id == Tournament.id)
            .where(TournamentStaff.user_id == user_id)
            .order_by(Tournament.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    # E3: tournament announcements
    def list_announcements(self, tournament_id: int) -> list[TournamentAnnouncement]:
        stmt = (
            select(TournamentAnnouncement)
            .options(joinedload(TournamentAnnouncement.author))
            .where(TournamentAnnouncement.tournament_id == tournament_id)
            .order_by(
                TournamentAnnouncement.is_pinned.desc(),
                TournamentAnnouncement.created_at.desc(),
                TournamentAnnouncement.id.desc(),
            )
        )
        return list(self.db.scalars(stmt).all())

    def get_announcement(self, announcement_id: int) -> TournamentAnnouncement | None:
        return self.db.get(TournamentAnnouncement, announcement_id)

    # E4: 3rd place match
    def find_third_place_match(self, tournament_id: int) -> Match | None:
        stmt = select(Match).where(
            Match.tournament_id == tournament_id,
            Match.is_third_place.is_(True),
        )
        return self.db.scalars(stmt).first()

    # E5: finished tournaments for Trophy Case
    def list_user_finished_tournaments(
        self, user_id: int, team_ids: list[int]
    ) -> list[Tournament]:
        conds = [
            (Registration.user_id == user_id) & (Registration.approval_status == "approved")
        ]
        if team_ids:
            conds.append(
                Registration.team_id.in_(team_ids) & (Registration.approval_status == "approved")
            )
        stmt = (
            select(Tournament)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(Tournament.status == "finished", or_(*conds))
            .order_by(Tournament.id.desc())
        )
        seen: set[int] = set()
        result: list[Tournament] = []
        for t in self.db.scalars(stmt).all():
            if t.id not in seen:
                seen.add(t.id)
                result.append(t)
        return result

    def list_user_snapshot_team_tournaments(
        self, user_id: int
    ) -> dict[int, tuple[Tournament, set[int]]]:
        stmt = (
            select(Tournament, Registration.team_id, Registration.roster_snapshot)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(
                Tournament.status == "finished",
                Registration.team_id.is_not(None),
                Registration.approval_status == "approved",
                Registration.roster_snapshot.is_not(None),
            )
            .order_by(Tournament.id.desc())
        )
        matched: dict[int, tuple[Tournament, set[int]]] = {}
        for t, team_id, snapshot in self.db.execute(stmt).all():
            if not snapshot or team_id is None:
                continue
            if any(isinstance(item, dict) and item.get("user_id") == user_id for item in snapshot):
                if t.id not in matched:
                    matched[t.id] = (t, {team_id})
                else:
                    matched[t.id][1].add(team_id)
        return matched

    # ---------- anti-abuse & competitive integrity helpers ----------
    def count_active_tournaments_by_organizer(self, organizer_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(Tournament)
            .where(
                Tournament.organizer_id == organizer_id,
                Tournament.status.in_(("draft", "open", "ongoing")),
            )
        )
        return self.db.scalar(stmt) or 0

    def has_game_account(self, user_id: int, game_id: int) -> bool:
        from models import UserGameAccount

        stmt = (
            select(UserGameAccount.id)
            .where(
                UserGameAccount.user_id == user_id,
                UserGameAccount.game_id == game_id,
            )
            .limit(1)
        )
        return self.db.scalars(stmt).first() is not None

    def has_any_game_account(self, user_id: int) -> bool:
        from models import UserGameAccount

        stmt = (
            select(UserGameAccount.id)
            .where(UserGameAccount.user_id == user_id)
            .limit(1)
        )
        return self.db.scalars(stmt).first() is not None

    def get_user_profile(self, user_id: int):
        from models import UserProfile

        return self.db.get(UserProfile, user_id)

    def count_user_wo_losses(self, user_id: int) -> int:
        team_ids = self.list_user_team_ids(user_id)
        conds = [
            (
                Match.player1_id.is_not(None)
                & Match.player2_id.is_not(None)
                & (
                    ((Match.player1_id == user_id) & (Match.winner_id != user_id))
                    | ((Match.player2_id == user_id) & (Match.winner_id != user_id))
                )
            )
        ]
        if team_ids:
            conds.append(
                Match.team1_id.is_not(None)
                & Match.team2_id.is_not(None)
                & (
                    (Match.team1_id.in_(team_ids) & Match.winner_team_id.not_in(team_ids))
                    | (Match.team2_id.in_(team_ids) & Match.winner_team_id.not_in(team_ids))
                )
            )
        matches = list(
            self.db.scalars(
                select(Match).where(Match.status == "verified", or_(*conds))
            ).all()
        )
        if not matches:
            return 0
        latest_map = self.latest_results_by_match_ids([m.id for m in matches])
        return sum(
            1
            for m in matches
            if latest_map.get(m.id) is not None
            and bool((latest_map[m.id].details or {}).get("walkover"))
        )

    def list_expired_open_tournaments(self, now) -> list[Tournament]:
        stmt = select(Tournament).where(
            Tournament.status == "open",
            Tournament.start_at.is_not(None),
            Tournament.start_at <= now,
        )
        return list(self.db.scalars(stmt).all())