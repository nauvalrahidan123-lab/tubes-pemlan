from pathlib import Path
import re

from business_logic.anti_abuse import AntiAbusePolicy, normalize_text
from business_logic.exceptions import (
    BusinessRuleError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from business_logic.notifier import INotifier, send_notification
from sqlalchemy import select
from models import ContentReport, Follow, Post, PostComment, PostLike, UserGameAccount, UserProfile


_TAGGED_USER_RE = re.compile(r"\[\[user:(\d+):[^\]]+\]\]")


_POSTS_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads" / "posts"
_AVATARS_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads" / "avatars"
_BANNERS_UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads" / "banners"


def _delete_local_file(url: str | None, prefix: str, folder: Path) -> None:
    if not url or not url.startswith(prefix) or ".." in url:
        return
    clean_url = url.split("#", 1)[0].split("?", 1)[0]
    filename = clean_url.removeprefix(prefix)
    if not filename or "/" in filename or "\\" in filename:
        return
    (folder / filename).unlink(missing_ok=True)


def _delete_local_post_image(image_url: str | None) -> None:
    _delete_local_file(image_url, "/uploads/posts/", _POSTS_UPLOAD_DIR)


def _delete_local_avatar(avatar_url: str | None) -> None:
    _delete_local_file(avatar_url, "/uploads/avatars/", _AVATARS_UPLOAD_DIR)


def _delete_local_banner(banner_url: str | None) -> None:
    _delete_local_file(banner_url, "/uploads/banners/", _BANNERS_UPLOAD_DIR)


class SocialService:
    """Aturan bisnis fitur sosial: profil, follow, feed, komentar, dan like."""

    def __init__(
        self,
        social_repo,
        user_repo,
        tournament_repo,
        notifier: INotifier,
        policy: AntiAbusePolicy | None = None,
    ):
        self.social_repo = social_repo
        self.user_repo = user_repo
        self.tournament_repo = tournament_repo
        self.notifier = notifier
        self.policy = policy or AntiAbusePolicy()

    # ---------- helpers ----------
    def _require_user(self, user_id: int):
        user = self.user_repo.get_by_id(user_id)
        if user is None:
            raise NotFoundError(f"Pengguna {user_id} tidak ditemukan")
        return user

    def _require_post(self, post_id: int) -> Post:
        post = self.social_repo.get_post(post_id)
        if post is None:
            raise NotFoundError(f"Post {post_id} tidak ditemukan")
        return post

    def _avatar_map(self, user_ids: set[int]) -> dict[int, str | None]:
        if not user_ids:
            return {}
        return {
            uid: url
            for uid, url in self.social_repo.db.execute(
                select(UserProfile.user_id, UserProfile.avatar_url).where(
                    UserProfile.user_id.in_(user_ids)
                )
            ).all()
        }

    def _post_to_dict(
        self,
        post: Post,
        viewer_id: int | None = None,
        *,
        likes_count: int | None = None,
        comments_count: int | None = None,
        liked_by_me: bool | None = None,
        author_avatar_url: str | None = None,
        _avatar_fetched: bool = False,
    ) -> dict:
        if liked_by_me is None:
            liked_by_me = (
                self.social_repo.get_like(post.id, viewer_id) is not None
                if viewer_id is not None
                else False
            )
        if likes_count is None:
            likes_count = self.social_repo.count_likes(post.id)
        if comments_count is None:
            comments_count = self.social_repo.count_comments(post.id)
        if not _avatar_fetched:
            author_prof = self.social_repo.get_profile(post.author_id)
            author_avatar_url = author_prof.avatar_url if author_prof is not None else None
        return {
            "id": post.id,
            "author_id": post.author_id,
            "author_username": post.author.username,
            "author_avatar_url": author_avatar_url,
            "game_id": post.game_id,
            "game_name": post.game.name if post.game is not None else None,
            "content": post.content,
            "image_url": post.image_url,
            "is_hidden": bool(getattr(post, "is_hidden", False)),
            "hidden_reason": getattr(post, "hidden_reason", None),
            "likes_count": likes_count,
            "comments_count": comments_count,
            "liked_by_me": liked_by_me,
            "created_at": post.created_at,
        }

    def _comment_to_dict(
        self,
        comment: PostComment,
        *,
        author_avatar_url: str | None = None,
        _avatar_fetched: bool = False,
    ) -> dict:
        if not _avatar_fetched:
            author_prof = self.social_repo.get_profile(comment.author_id)
            author_avatar_url = author_prof.avatar_url if author_prof is not None else None
        return {
            "id": comment.id,
            "post_id": comment.post_id,
            "author_id": comment.author_id,
            "author_username": comment.author.username,
            "author_avatar_url": author_avatar_url,
            "content": comment.content,
            "created_at": comment.created_at,
        }

    # ---------- profile ----------
    def get_profile(
        self,
        user_id: int,
        viewer_id: int | None = None,
        viewer_role: str | None = None,
    ) -> dict:
        user = self._require_user(user_id)
        profile = self.social_repo.get_profile(user_id)
        fav_game_name = None
        if profile is not None and profile.favorite_game_id is not None:
            game = self.tournament_repo.get_game(profile.favorite_game_id)
            fav_game_name = game.name if game is not None else None
        is_following = (
            viewer_id is not None
            and viewer_id != user.id
            and self.social_repo.get_follow(viewer_id, user.id) is not None
        )
        can_view_private = viewer_id is not None and (
            viewer_id == user.id or viewer_role == "admin"
        )
        hide_match_history = bool(profile and getattr(profile, "hide_match_history", False))
        hide_game_accounts = bool(profile and getattr(profile, "hide_game_accounts", False))
        hide_tournament_history = bool(
            profile and getattr(profile, "hide_tournament_history", False)
        )
        hide_trophies = bool(profile and getattr(profile, "hide_trophies", False))

        from business_logic.tournament_service import TournamentService

        trophies = (
            []
            if (hide_trophies and not can_view_private)
            else TournamentService(self.tournament_repo, self.notifier).get_user_trophies(user.id)
        )
        tournaments_played = (
            0
            if (hide_tournament_history and not can_view_private)
            else self.social_repo.count_user_tournaments(user.id)
        )
        wins = (
            0
            if (hide_match_history and not can_view_private)
            else self.social_repo.count_user_wins(user.id)
        )
        return {
            "user_id": user.id,
            "username": user.username,
            "role": user.role,
            "email_verified": bool(getattr(user, "email_verified", False)),
            "is_organizer": self.tournament_repo.has_hosted_tournament(user.id),
            "display_name": profile.display_name if profile else None,
            "bio": profile.bio if profile else None,
            "avatar_url": profile.avatar_url if profile else None,
            "banner_url": profile.banner_url if profile else None,
            "favorite_game_id": profile.favorite_game_id if profile else None,
            "favorite_game_name": fav_game_name,
            "followers_count": self.social_repo.count_followers(user.id),
            "following_count": self.social_repo.count_following(user.id),
            "posts_count": self.social_repo.count_user_posts(user.id),
            "tournaments_played": tournaments_played,
            "wins": wins,
            "is_following": is_following,
            "hide_match_history": hide_match_history,
            "hide_game_accounts": hide_game_accounts,
            "hide_tournament_history": hide_tournament_history,
            "hide_trophies": hide_trophies,
            "trophies": trophies,
            "created_at": user.created_at,
        }

    def update_my_profile(self, user_id: int, changes: dict) -> dict:
        self._require_user(user_id)
        if "favorite_game_id" in changes and changes["favorite_game_id"] is not None:
            if self.tournament_repo.get_game(changes["favorite_game_id"]) is None:
                raise NotFoundError(f"Game {changes['favorite_game_id']} tidak ditemukan")

        profile = self.social_repo.get_profile(user_id)
        if profile is None:
            profile = self.social_repo.add(UserProfile(user_id=user_id))
        old_avatar_url = profile.avatar_url if "avatar_url" in changes else None
        old_banner_url = profile.banner_url if "banner_url" in changes else None
        for field in ("display_name", "bio", "avatar_url", "banner_url", "favorite_game_id"):
            if field in changes:
                setattr(profile, field, changes[field])
        for field in (
            "hide_match_history",
            "hide_game_accounts",
            "hide_tournament_history",
            "hide_trophies",
        ):
            if field in changes and changes[field] is not None:
                setattr(profile, field, bool(changes[field]))
        self.social_repo.commit()
        if "avatar_url" in changes and old_avatar_url and old_avatar_url != profile.avatar_url:
            _delete_local_avatar(old_avatar_url)
        if "banner_url" in changes and old_banner_url and old_banner_url != profile.banner_url:
            _delete_local_banner(old_banner_url)
        return self.get_profile(user_id, viewer_id=user_id)

    # ---------- follow ----------
    def follow(self, actor_id: int, target_user_id: int) -> dict:
        if actor_id == target_user_id:
            raise InvalidInputError("Tidak dapat mengikuti akun sendiri")
        actor = self._require_user(actor_id)
        self._require_user(target_user_id)
        if self.social_repo.get_follow(actor_id, target_user_id) is not None:
            raise BusinessRuleError("Kamu sudah mengikuti pengguna ini")
        row = self.social_repo.add(Follow(follower_id=actor_id, following_id=target_user_id))
        self.social_repo.commit()
        send_notification(
            self.notifier,
            target_user_id,
            f"{actor.username} mulai mengikuti kamu",
            target_url=f"/profile/{actor.id}",
        )
        return {
            "follower_id": row.follower_id,
            "following_id": row.following_id,
            "created_at": row.created_at,
        }

    def unfollow(self, actor_id: int, target_user_id: int) -> None:
        row = self.social_repo.get_follow(actor_id, target_user_id)
        if row is None:
            raise NotFoundError("Kamu belum mengikuti pengguna ini")
        self.social_repo.delete(row)
        self.social_repo.commit()

    def list_followers(self, user_id: int, limit: int = 20, offset: int = 0) -> list[dict]:
        self._require_user(user_id)
        rows = self.social_repo.list_followers(user_id, limit=limit, offset=offset)
        profiles = self.social_repo.get_profiles_by_user_ids([f.follower_id for f in rows])
        result = []
        for f in rows:
            u = f.follower
            prof = profiles.get(u.id)
            result.append(
                {
                    "user_id": u.id,
                    "username": u.username,
                    "display_name": prof.display_name if prof else None,
                    "avatar_url": prof.avatar_url if prof else None,
                    "followed_at": f.created_at,
                }
            )
        return result

    def list_following(self, user_id: int, limit: int = 20, offset: int = 0) -> list[dict]:
        self._require_user(user_id)
        rows = self.social_repo.list_following(user_id, limit=limit, offset=offset)
        profiles = self.social_repo.get_profiles_by_user_ids([f.following_id for f in rows])
        result = []
        for f in rows:
            u = f.following
            prof = profiles.get(u.id)
            result.append(
                {
                    "user_id": u.id,
                    "username": u.username,
                    "display_name": prof.display_name if prof else None,
                    "avatar_url": prof.avatar_url if prof else None,
                    "followed_at": f.created_at,
                }
            )
        return result

    # ---------- posts ----------
    def create_post(
        self,
        author_id: int,
        content: str,
        game_id: int | None = None,
        image_url: str | None = None,
    ) -> dict:
        author = self._require_user(author_id)
        content = (content or "").strip()
        if not content:
            raise InvalidInputError("Konten post tidak boleh kosong")
        if len(content) > 1000:
            raise InvalidInputError("Konten post maksimal 1000 karakter")
        if game_id is not None and self.tournament_repo.get_game(game_id) is None:
            raise NotFoundError(f"Game {game_id} tidak ditemukan")

        norm = normalize_text(content)
        recent_posts = self.social_repo.list_recent_posts_by_author(
            author_id, self.policy.duplicate_window_seconds
        )
        if any(normalize_text(p.content) == norm for p in recent_posts):
            raise BusinessRuleError(
                "Konten duplikat terdeteksi. Tunggu 2 menit sebelum mengirim postingan yang sama"
            )

        post = self.social_repo.add(
            Post(author_id=author_id, game_id=game_id, content=content, image_url=image_url)
        )
        self.social_repo.commit()
        tagged_ids = {int(uid) for uid in _TAGGED_USER_RE.findall(content)} - {author_id}
        for uid in tagged_ids:
            if self.user_repo.get_user(uid) is not None:
                send_notification(
                    self.notifier,
                    uid,
                    f"{author.username} menandai kamu di sebuah postingan",
                    target_url=f"/social#post-{post.id}",
                )
        return self._post_to_dict(post, viewer_id=author_id)

    def list_posts(
        self,
        game_id: int | None = None,
        author_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
        viewer_id: int | None = None,
    ) -> list[dict]:
        posts = self.social_repo.list_posts(
            game_id=game_id, author_id=author_id, limit=limit, offset=offset
        )
        post_ids = [p.id for p in posts]
        likes_map = self.social_repo.count_likes_for_posts(post_ids)
        comments_map = self.social_repo.count_comments_for_posts(post_ids)
        liked_ids = (
            self.social_repo.list_liked_post_ids(post_ids, viewer_id)
            if viewer_id is not None
            else set()
        )
        avatar_map = self._avatar_map({p.author_id for p in posts})
        return [
            self._post_to_dict(
                p,
                viewer_id=viewer_id,
                likes_count=likes_map.get(p.id, 0),
                comments_count=comments_map.get(p.id, 0),
                liked_by_me=p.id in liked_ids,
                author_avatar_url=avatar_map.get(p.author_id),
                _avatar_fetched=True,
            )
            for p in posts
        ]

    def update_post(
        self,
        post_id: int,
        actor_id: int,
        content: str,
        game_id: int | None = None,
        image_url: str | None = None,
    ) -> dict:
        actor = self._require_user(actor_id)
        post = self._require_post(post_id)
        if post.author_id != actor_id and actor.role != "admin":
            raise PermissionDeniedError("Hanya pemilik postingan atau admin yang boleh mengedit postingan")
        content = (content or "").strip()
        if not content:
            raise InvalidInputError("Konten post tidak boleh kosong")
        if len(content) > 1000:
            raise InvalidInputError("Konten post maksimal 1000 karakter")
        if game_id is not None and self.tournament_repo.get_game(game_id) is None:
            raise NotFoundError(f"Game {game_id} tidak ditemukan")
        post.content = content
        post.game_id = game_id
        if image_url is not None:
            post.image_url = image_url or None
        self.social_repo.commit()
        return self._post_to_dict(post, viewer_id=actor_id)

    def get_post_detail(self, post_id: int, viewer_id: int | None = None) -> dict:
        post = self._require_post(post_id)
        if getattr(post, "is_hidden", False):
            viewer = self.user_repo.get_by_id(viewer_id) if viewer_id is not None else None
            if viewer is None or viewer.role != "admin":
                raise NotFoundError("Postingan sedang disembunyikan sementara untuk ditinjau admin")
        comments = self.social_repo.list_comments(post.id)
        avatar_map = self._avatar_map({post.author_id} | {c.author_id for c in comments})
        data = self._post_to_dict(
            post,
            viewer_id=viewer_id,
            author_avatar_url=avatar_map.get(post.author_id),
            _avatar_fetched=True,
        )
        data["comments"] = [
            self._comment_to_dict(
                c,
                author_avatar_url=avatar_map.get(c.author_id),
                _avatar_fetched=True,
            )
            for c in comments
        ]
        return data

    def delete_post(self, post_id: int, actor_id: int) -> bool:
        post = self._require_post(post_id)
        actor = self._require_user(actor_id)
        is_admin = actor.role == "admin"
        if post.author_id != actor_id and not is_admin:
            raise PermissionDeniedError("Hanya pemilik post atau admin yang boleh menghapus post ini")
        image_url = post.image_url
        self.social_repo.delete(post)
        self.social_repo.commit()
        _delete_local_post_image(image_url)
        return is_admin and post.author_id != actor_id

    # ---------- comments ----------
    def add_comment(self, post_id: int, author_id: int, content: str) -> dict:
        post = self._require_post(post_id)
        author = self._require_user(author_id)
        content = (content or "").strip()
        if not content:
            raise InvalidInputError("Komentar tidak boleh kosong")
        if len(content) > 500:
            raise InvalidInputError("Komentar maksimal 500 karakter")

        norm = normalize_text(content)
        recent_comments = self.social_repo.list_recent_comments_by_author(
            author_id, self.policy.duplicate_window_seconds
        )
        if any(normalize_text(c.content) == norm for c in recent_comments):
            raise BusinessRuleError(
                "Komentar duplikat terdeteksi. Hindari mengirim komentar yang sama berulang kali"
            )

        comment = self.social_repo.add(
            PostComment(post_id=post.id, author_id=author_id, content=content)
        )
        self.social_repo.commit()
        if author_id != post.author_id:
            send_notification(
                self.notifier,
                post.author_id,
                f"{author.username} mengomentari post kamu",
                target_url=f"/social#post-{post.id}",
            )
        return self._comment_to_dict(comment)

    def update_comment(self, post_id: int, comment_id: int, actor_id: int, content: str) -> dict:
        self._require_post(post_id)
        comment = self.social_repo.get_comment(comment_id)
        if comment is None or comment.post_id != post_id:
            raise NotFoundError(f"Komentar {comment_id} tidak ditemukan")
        actor = self._require_user(actor_id)
        is_admin = actor.role == "admin"
        if comment.author_id != actor_id and not is_admin:
            raise PermissionDeniedError("Hanya pemilik komentar atau admin yang boleh mengedit komentar ini")
        cleaned = (content or "").strip()
        if not cleaned:
            raise InvalidInputError("Komentar tidak boleh kosong")
        if len(cleaned) > 500:
            raise InvalidInputError("Komentar maksimal 500 karakter")
        comment.content = cleaned
        self.social_repo.commit()
        return self._comment_to_dict(comment)

    def delete_comment(self, post_id: int, comment_id: int, actor_id: int) -> bool:
        self._require_post(post_id)
        comment = self.social_repo.get_comment(comment_id)
        if comment is None or comment.post_id != post_id:
            raise NotFoundError(f"Komentar {comment_id} tidak ditemukan")
        actor = self._require_user(actor_id)
        is_admin = actor.role == "admin"
        if comment.author_id != actor_id and not is_admin:
            raise PermissionDeniedError("Hanya pemilik komentar atau admin yang boleh menghapus komentar ini")
        self.social_repo.delete(comment)
        self.social_repo.commit()
        return is_admin and comment.author_id != actor_id

    # ---------- likes ----------
    def like_post(self, post_id: int, user_id: int) -> dict:
        post = self._require_post(post_id)
        actor = self._require_user(user_id)
        if self.social_repo.get_like(post.id, user_id) is not None:
            raise BusinessRuleError("Kamu sudah menyukai post ini")
        self.social_repo.add(PostLike(post_id=post.id, user_id=user_id))
        self.social_repo.commit()
        if user_id != post.author_id:
            send_notification(
                self.notifier,
                post.author_id,
                f"{actor.username} menyukai post kamu",
                target_url=f"/social#post-{post.id}",
            )
        return {
            "post_id": post.id,
            "likes_count": self.social_repo.count_likes(post.id),
            "liked": True,
        }

    def unlike_post(self, post_id: int, user_id: int) -> None:
        self._require_post(post_id)
        like = self.social_repo.get_like(post_id, user_id)
        if like is None:
            raise NotFoundError("Kamu belum menyukai post ini")
        self.social_repo.delete(like)
        self.social_repo.commit()

    # ---------- user game accounts (E1) ----------
    def list_game_accounts(
        self,
        user_id: int,
        viewer_id: int | None = None,
        viewer_role: str | None = None,
    ) -> list[dict]:
        self._require_user(user_id)
        profile = self.social_repo.get_profile(user_id)
        can_view_private = viewer_id is not None and (
            viewer_id == user_id or viewer_role == "admin"
        )
        if (
            profile is not None
            and getattr(profile, "hide_game_accounts", False)
            and not can_view_private
        ):
            return []
        accounts = self.social_repo.list_user_game_accounts(user_id)
        return [
            {
                "id": acc.id,
                "user_id": acc.user_id,
                "game_id": acc.game_id,
                "game_name": acc.game.name if acc.game is not None else None,
                "in_game_id": acc.in_game_id,
                "server_id": acc.server_id,
                "updated_at": acc.updated_at,
            }
            for acc in accounts
        ]

    def upsert_game_account(
        self, user_id: int, game_id: int, in_game_id: str, server_id: str | None = None
    ) -> dict:
        self._require_user(user_id)
        game = self.tournament_repo.get_game(game_id)
        if game is None:
            raise NotFoundError(f"Game {game_id} tidak ditemukan")
        ign = (in_game_id or "").strip()
        if len(ign) < 2 or len(ign) > 60:
            raise InvalidInputError("in_game_id wajib 2-60 karakter")
        srv = (server_id or "").strip() or None
        if srv is not None and len(srv) > 30:
            raise InvalidInputError("server_id maksimal 30 karakter")

        acc = self.social_repo.get_user_game_account(user_id, game_id)
        if acc is None:
            acc = self.social_repo.add(
                UserGameAccount(user_id=user_id, game_id=game_id, in_game_id=ign, server_id=srv)
            )
        else:
            acc.in_game_id = ign
            acc.server_id = srv
        self.social_repo.commit()
        return {
            "id": acc.id,
            "user_id": acc.user_id,
            "game_id": acc.game_id,
            "game_name": game.name,
            "in_game_id": acc.in_game_id,
            "server_id": acc.server_id,
            "updated_at": acc.updated_at,
        }

    def delete_game_account(self, user_id: int, game_id: int) -> None:
        self._require_user(user_id)
        acc = self.social_repo.get_user_game_account(user_id, game_id)
        if acc is None:
            raise NotFoundError("Akun game tidak ditemukan")
        self.social_repo.delete(acc)
        self.social_repo.commit()

    # ---------- content reports (E5) ----------
    @staticmethod
    def _report_to_dict(report: ContentReport, reporter_username: str | None = None) -> dict:
        return {
            "id": report.id,
            "reporter_id": report.reporter_id,
            "reporter_username": reporter_username
            or (report.reporter.username if report.reporter else f"User #{report.reporter_id}"),
            "target_type": report.target_type,
            "target_id": report.target_id,
            "reason": report.reason,
            "status": report.status,
            "resolved_by": report.resolved_by,
            "resolver_username": report.resolver.username if report.resolver else None,
            "resolution_note": report.resolution_note,
            "created_at": report.created_at,
        }

    def create_report(
        self, reporter_id: int, target_type: str, target_id: int, reason: str
    ) -> dict:
        reporter = self._require_user(reporter_id)
        reason_clean = (reason or "").strip()
        if len(reason_clean) < 5 or len(reason_clean) > 300:
            raise InvalidInputError("Alasan laporan wajib 5-300 karakter")

        if target_type == "post":
            if self.social_repo.get_post(target_id) is None:
                raise NotFoundError(f"Post {target_id} tidak ditemukan")
        elif target_type == "comment":
            if self.social_repo.get_comment(target_id) is None:
                raise NotFoundError(f"Komentar {target_id} tidak ditemukan")
        elif target_type == "user":
            if target_id == reporter_id:
                raise InvalidInputError("Tidak dapat melaporkan akun sendiri")
            self._require_user(target_id)
        elif target_type == "match":
            if self.tournament_repo.get_match(target_id) is None:
                raise NotFoundError(f"Match {target_id} tidak ditemukan")
        else:
            raise InvalidInputError(f"Tipe target '{target_type}' tidak valid")

        if (
            self.social_repo.find_open_report_by_reporter(reporter_id, target_type, target_id)
            is not None
        ):
            raise BusinessRuleError("Kamu sudah melaporkan konten ini sebelumnya")

        report = self.social_repo.add(
            ContentReport(
                reporter_id=reporter_id,
                target_type=target_type,
                target_id=target_id,
                reason=reason_clean,
                status="open",
            )
        )
        self.social_repo.commit()
        from models import User

        admin_ids = self.social_repo.db.scalars(
            select(User.id).where(User.role == "admin", User.is_active.is_(True))
        ).all()
        target_label = {
            "post": "postingan",
            "comment": "komentar",
            "user": "pengguna",
            "match": "match",
        }.get(target_type, target_type)
        for aid in admin_ids:
            if aid != reporter_id:
                send_notification(
                    self.notifier,
                    aid,
                    f"{reporter.username} melaporkan {target_label} #{target_id}: {reason_clean[:80]}",
                    target_url="/dashboard",
                )

        if target_type == "post":
            unique_reporters = self.social_repo.count_unique_open_reporters("post", target_id)
            if unique_reporters >= self.policy.auto_hide_unique_reports:
                target_post = self.social_repo.get_post(target_id)
                if target_post is not None and not getattr(target_post, "is_hidden", False):
                    target_post.is_hidden = True
                    target_post.hidden_reason = (
                        f"Disembunyikan otomatis karena dilaporkan oleh {unique_reporters} pengguna"
                    )
                    self.social_repo.commit()
                    send_notification(
                        self.notifier,
                        target_post.author_id,
                        "Postingan kamu disembunyikan sementara karena mendapat beberapa laporan dan sedang ditinjau Admin.",
                        target_url=f"/social#post-{target_post.id}",
                    )
        return self._report_to_dict(report, reporter_username=reporter.username)

    def list_reports(
        self, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[dict]:
        rows = self.social_repo.list_reports(status=status, limit=limit, offset=offset)
        return [self._report_to_dict(r) for r in rows]

    def resolve_report(
        self, report_id: int, admin_id: int, status: str, resolution_note: str | None = None
    ) -> tuple[dict, dict]:
        if status not in ("resolved", "dismissed"):
            raise InvalidInputError("Status laporan harus 'resolved' atau 'dismissed'")
        report = self.social_repo.get_report(report_id)
        if report is None:
            raise NotFoundError(f"Laporan {report_id} tidak ditemukan")
        old_status = report.status
        report.status = status
        report.resolved_by = admin_id
        note = (resolution_note or "").strip() or None
        report.resolution_note = note
        self.social_repo.commit()
        if report.target_type == "post" and status == "dismissed":
            remaining = self.social_repo.count_unique_open_reporters("post", report.target_id)
            if remaining < self.policy.auto_hide_unique_reports:
                post = self.social_repo.get_post(report.target_id)
                if post is not None and getattr(post, "is_hidden", False):
                    post.is_hidden = False
                    post.hidden_reason = None
                    self.social_repo.commit()
        refreshed = self.social_repo.get_report(report_id) or report
        details = {
            "old_value": {"status": old_status},
            "new_value": {"status": status, "resolution_note": note},
            "admin_override": True,
        }
        return self._report_to_dict(refreshed), details

    def set_post_visibility(
        self, post_id: int, is_hidden: bool, reason: str | None = None
    ) -> dict:
        post = self._require_post(post_id)
        post.is_hidden = is_hidden
        post.hidden_reason = ((reason or "").strip() or None) if is_hidden else None
        self.social_repo.commit()
        return self._post_to_dict(post)
