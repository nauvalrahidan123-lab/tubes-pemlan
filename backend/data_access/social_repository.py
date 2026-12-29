from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, joinedload

from models import (
    ContentReport,
    Follow,
    Match,
    MatchResult,
    Post,
    PostComment,
    PostLike,
    Registration,
    TeamMember,
    Tournament,
    UserGameAccount,
    UserProfile,
)


class SocialRepository:
    """Satu-satunya layer akses DB untuk fitur sosial (profil, follow, feed)."""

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

    # ---------- profile ----------
    def get_profile(self, user_id: int) -> UserProfile | None:
        return self.db.get(UserProfile, user_id)

    def get_profiles_by_user_ids(self, user_ids: list[int]) -> dict[int, UserProfile]:
        ids = list(set(user_ids))
        if not ids:
            return {}
        rows = self.db.scalars(select(UserProfile).where(UserProfile.user_id.in_(ids))).all()
        return {p.user_id: p for p in rows}

    # ---------- follow ----------
    def get_follow(self, follower_id: int, following_id: int) -> Follow | None:
        stmt = select(Follow).where(
            Follow.follower_id == follower_id,
            Follow.following_id == following_id,
        )
        return self.db.scalars(stmt).first()

    def count_followers(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(Follow).where(Follow.following_id == user_id)
        return self.db.scalar(stmt) or 0

    def count_following(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(Follow).where(Follow.follower_id == user_id)
        return self.db.scalar(stmt) or 0

    def list_followers(self, user_id: int, limit: int = 20, offset: int = 0) -> list[Follow]:
        stmt = (
            select(Follow)
            .options(joinedload(Follow.follower))
            .where(Follow.following_id == user_id)
            .order_by(Follow.created_at.desc(), Follow.follower_id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.db.scalars(stmt).all())

    def list_following(self, user_id: int, limit: int = 20, offset: int = 0) -> list[Follow]:
        stmt = (
            select(Follow)
            .options(joinedload(Follow.following))
            .where(Follow.follower_id == user_id)
            .order_by(Follow.created_at.desc(), Follow.following_id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.db.scalars(stmt).all())

    # ---------- posts ----------
    def get_post(self, post_id: int) -> Post | None:
        return self.db.get(Post, post_id)

    def list_posts(
        self,
        game_id: int | None = None,
        author_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
        include_hidden: bool = False,
    ) -> list[Post]:
        stmt = select(Post).options(joinedload(Post.author), joinedload(Post.game))
        if not include_hidden:
            stmt = stmt.where(Post.is_hidden.is_(False))
        if game_id is not None:
            stmt = stmt.where(Post.game_id == game_id)
        if author_id is not None:
            stmt = stmt.where(Post.author_id == author_id)
        stmt = stmt.order_by(Post.id.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    def list_recent_posts_by_author(self, author_id: int, seconds: int) -> list[Post]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        stmt = (
            select(Post)
            .where(Post.author_id == author_id, Post.created_at >= cutoff)
            .order_by(Post.id.desc())
            .limit(10)
        )
        return list(self.db.scalars(stmt).all())

    def list_recent_comments_by_author(self, author_id: int, seconds: int) -> list[PostComment]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        stmt = (
            select(PostComment)
            .where(PostComment.author_id == author_id, PostComment.created_at >= cutoff)
            .order_by(PostComment.id.desc())
            .limit(20)
        )
        return list(self.db.scalars(stmt).all())

    def count_user_posts(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(Post).where(Post.author_id == user_id)
        return self.db.scalar(stmt) or 0

    # ---------- comments ----------
    def get_comment(self, comment_id: int) -> PostComment | None:
        return self.db.get(PostComment, comment_id)

    def list_comments(self, post_id: int, limit: int = 50, offset: int = 0) -> list[PostComment]:
        stmt = (
            select(PostComment)
            .options(joinedload(PostComment.author))
            .where(PostComment.post_id == post_id)
            .order_by(PostComment.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.db.scalars(stmt).all())

    def count_comments(self, post_id: int) -> int:
        stmt = select(func.count()).select_from(PostComment).where(PostComment.post_id == post_id)
        return self.db.scalar(stmt) or 0

    def count_comments_for_posts(self, post_ids: list[int]) -> dict[int, int]:
        ids = list(set(post_ids))
        if not ids:
            return {}
        stmt = (
            select(PostComment.post_id, func.count())
            .where(PostComment.post_id.in_(ids))
            .group_by(PostComment.post_id)
        )
        return {pid: cnt for pid, cnt in self.db.execute(stmt).all()}

    # ---------- likes ----------
    def get_like(self, post_id: int, user_id: int) -> PostLike | None:
        stmt = select(PostLike).where(
            PostLike.post_id == post_id,
            PostLike.user_id == user_id,
        )
        return self.db.scalars(stmt).first()

    def count_likes(self, post_id: int) -> int:
        stmt = select(func.count()).select_from(PostLike).where(PostLike.post_id == post_id)
        return self.db.scalar(stmt) or 0

    def count_likes_for_posts(self, post_ids: list[int]) -> dict[int, int]:
        ids = list(set(post_ids))
        if not ids:
            return {}
        stmt = (
            select(PostLike.post_id, func.count())
            .where(PostLike.post_id.in_(ids))
            .group_by(PostLike.post_id)
        )
        return {pid: cnt for pid, cnt in self.db.execute(stmt).all()}

    def list_liked_post_ids(self, post_ids: list[int], user_id: int) -> set[int]:
        ids = list(set(post_ids))
        if not ids:
            return set()
        stmt = select(PostLike.post_id).where(
            PostLike.post_id.in_(ids),
            PostLike.user_id == user_id,
        )
        return set(self.db.scalars(stmt).all())

    # ---------- gaming summary stats ----------
    def get_profile_counters(self, user_id: int) -> dict:
        followers_sq = (
            select(func.count())
            .select_from(Follow)
            .where(Follow.following_id == user_id)
            .scalar_subquery()
        )
        following_sq = (
            select(func.count())
            .select_from(Follow)
            .where(Follow.follower_id == user_id)
            .scalar_subquery()
        )
        posts_sq = (
            select(func.count())
            .select_from(Post)
            .where(Post.author_id == user_id)
            .scalar_subquery()
        )
        is_org_sq = exists(
            select(Tournament.id).where(Tournament.organizer_id == user_id)
        )
        row = self.db.execute(
            select(followers_sq, following_sq, posts_sq, is_org_sq)
        ).one()
        return {
            "followers_count": int(row[0] or 0),
            "following_count": int(row[1] or 0),
            "posts_count": int(row[2] or 0),
            "is_organizer": bool(row[3]),
        }

    def count_user_tournaments(self, user_id: int, team_ids: list[int] | None = None) -> int:
        if team_ids is None:
            team_ids = list(
                self.db.scalars(
                    select(TeamMember.team_id).where(TeamMember.user_id == user_id)
                ).all()
            )
        cond = Registration.user_id == user_id
        if team_ids:
            cond = or_(cond, Registration.team_id.in_(team_ids))
        return (
            self.db.scalar(select(func.count()).select_from(Registration).where(cond))
            or 0
        )

    def count_user_wins(self, user_id: int, team_ids: list[int] | None = None) -> int:
        if team_ids is None:
            team_ids = list(
                self.db.scalars(
                    select(TeamMember.team_id).where(TeamMember.user_id == user_id)
                ).all()
            )
        # Kemenangan individu & tim non-bye dalam satu query
        win_conds = [
            and_(
                Match.winner_id == user_id,
                Match.player1_id.is_not(None),
                Match.player2_id.is_not(None),
            )
        ]
        if team_ids:
            win_conds.append(
                and_(
                    Match.winner_team_id.in_(team_ids),
                    Match.team1_id.is_not(None),
                    Match.team2_id.is_not(None),
                )
            )
        base_wins = (
            self.db.scalar(
                select(func.count())
                .select_from(Match)
                .where(Match.status == "verified", or_(*win_conds))
            )
            or 0
        )

        # Kemenangan Battle Royale (placement == 1 berdasarkan result terbaru per match, batch query)
        br_wins = 0
        reg_cond = Registration.user_id == user_id
        if team_ids:
            reg_cond = or_(reg_cond, Registration.team_id.in_(team_ids))
        br_rows = self.db.execute(
            select(Match.id, Registration.user_id, Registration.team_id)
            .join(Tournament, Match.tournament_id == Tournament.id)
            .join(Registration, Registration.tournament_id == Tournament.id)
            .where(
                Match.status == "verified",
                Tournament.format == "battle_royale_points",
                reg_cond,
            )
        ).all()
        ind_br_match_ids: set[int] = set()
        team_br_match_ids: set[int] = set()
        for mid, reg_uid, reg_tid in br_rows:
            if reg_uid == user_id:
                ind_br_match_ids.add(mid)
            if reg_tid is not None:
                team_br_match_ids.add(mid)
        all_br_ids = list(ind_br_match_ids | team_br_match_ids)
        if all_br_ids:
            latest_by_match: dict[int, MatchResult] = {}
            for res in self.db.scalars(
                select(MatchResult)
                .where(MatchResult.match_id.in_(all_br_ids))
                .order_by(MatchResult.id.desc())
            ).all():
                if res.match_id not in latest_by_match:
                    latest_by_match[res.match_id] = res
            for mid in ind_br_match_ids:
                latest = latest_by_match.get(mid)
                entries = (latest.details or {}).get("entries", []) if latest else []
                if any(
                    e.get("participant_id") == user_id and e.get("placement") == 1 for e in entries
                ):
                    br_wins += 1
            team_id_set = set(team_ids)
            for mid in team_br_match_ids:
                latest = latest_by_match.get(mid)
                entries = (latest.details or {}).get("entries", []) if latest else []
                if any(
                    e.get("participant_id") in team_id_set and e.get("placement") == 1
                    for e in entries
                ):
                    br_wins += 1

        return base_wins + br_wins

    # ---------- user game accounts (E1) ----------
    def list_user_game_accounts(self, user_id: int) -> list[UserGameAccount]:
        stmt = (
            select(UserGameAccount)
            .options(joinedload(UserGameAccount.game))
            .where(UserGameAccount.user_id == user_id)
            .order_by(UserGameAccount.game_id.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get_user_game_account(self, user_id: int, game_id: int) -> UserGameAccount | None:
        stmt = select(UserGameAccount).where(
            UserGameAccount.user_id == user_id,
            UserGameAccount.game_id == game_id,
        )
        return self.db.scalars(stmt).first()

    # ---------- content reports (E5) ----------
    def get_report(self, report_id: int) -> ContentReport | None:
        stmt = (
            select(ContentReport)
            .options(joinedload(ContentReport.reporter), joinedload(ContentReport.resolver))
            .where(ContentReport.id == report_id)
        )
        return self.db.scalars(stmt).first()

    def list_reports(
        self, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[ContentReport]:
        stmt = select(ContentReport).options(
            joinedload(ContentReport.reporter), joinedload(ContentReport.resolver)
        )
        if status:
            stmt = stmt.where(ContentReport.status == status)
        stmt = stmt.order_by(ContentReport.id.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(stmt).all())

    def find_open_report_by_reporter(
        self, reporter_id: int, target_type: str, target_id: int
    ) -> ContentReport | None:
        stmt = select(ContentReport).where(
            ContentReport.reporter_id == reporter_id,
            ContentReport.target_type == target_type,
            ContentReport.target_id == target_id,
            ContentReport.status == "open",
        )
        return self.db.scalars(stmt).first()

    def count_unique_open_reporters(self, target_type: str, target_id: int) -> int:
        stmt = (
            select(func.count(func.distinct(ContentReport.reporter_id)))
            .where(
                ContentReport.target_type == target_type,
                ContentReport.target_id == target_id,
                ContentReport.status == "open",
            )
        )
        return self.db.scalar(stmt) or 0
