"""Data demo massal: ratusan user, puluhan tim, dan turnamen lengkap dengan bracket.

Turnamen dijalankan lewat TournamentService (daftar -> mulai -> lapor ->
verifikasi -> selesai), jadi bracket, klasemen, riwayat, dan trofi konsisten.
Jalankan: python seed_demo.py  (aman diulang; turnamen yang sudah ada dilewati)
"""
from datetime import datetime, timedelta, timezone
import random

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from business_logic.anti_abuse import AntiAbusePolicy
from business_logic.notifier import InMemoryNotifier
from business_logic.tournament_service import TournamentService
from data_access.repository import TournamentRepository
from database import SessionLocal
from models import (
    Game, Post, Registration, Team, TeamMember, Tournament, User, UserGameAccount, UserProfile,
)
from security import hash_password
from seed import (
    DEMO_PASSWORD, _ensure_profile, _get_or_create_team, _get_or_create_user, seed_database,
)

USER_COUNT = 500
TEAMS_PER_GAME = 32
TEAM_SIZE = 6  # 5 inti + 1 cadangan

NAMES = ("Joy Jaya Joko Jihan Andi Arif Bayu Bima Citra Cahya Dimas Dewi Eka Fajar Gilang Hana "
         "Indra Kevin Lestari Maya Nanda Putra Rizky Sari Tono Vina Wahyu Yoga Zahra Raka").split()
STYLES = ["", "Kun", "ZX", "_ID", "Slayer", "Nova", "Ghost", "Blaze", "Frost", "Venom",
          "Zen", "Reaper", "Storm", "Hunter", "Sky", "Wolf", "Ace", "Kage", "Pro", "Chan"]
# Nickname unik; urutannya diacak tapi selalu sama setiap kali dijalankan.
NICKNAMES = [name + style for style in STYLES for name in NAMES]
random.Random(7).shuffle(NICKNAMES)
FIRST = "Garuda Elang Naga Harimau Phoenix Titan Shadow Cyber Nusantara Rajawali Komodo Badai".split()
LAST = "Wolves Kings Squad Legion Force Rangers Hunters Knights".split()

# (nama, game, format, peserta, status akhir)
PLAN = [
    ("MLBB Nusantara Championship S1", "mobile legends", "single_elimination", 16, "finished"),
    ("MLBB Nusantara Championship S2", "mobile legends", "double_elimination", 8, "finished"),
    ("MLBB Liga Kampus", "mobile legends", "round_robin", 6, "finished"),
    ("MLBB Swiss Masters", "mobile legends", "swiss_system", 8, "finished"),
    ("MLBB Ramadan Cup", "mobile legends", "single_elimination", 8, "finished"),
    ("MLBB Akhir Tahun", "mobile legends", "single_elimination", 16, "ongoing"),
    ("MLBB Open Qualifier", "mobile legends", "single_elimination", 16, "open"),
    ("Valorant Champions Lokal", "valorant", "single_elimination", 16, "finished"),
    ("Valorant Double Trouble", "valorant", "double_elimination", 16, "finished"),
    ("Valorant Liga Pekanan", "valorant", "round_robin", 8, "finished"),
    ("Valorant Swiss Series", "valorant", "swiss_system", 8, "ongoing"),
    ("Valorant Night Cup", "valorant", "single_elimination", 8, "open"),
    ("Tekken Iron Fist Grand Prix", "tekken", "single_elimination", 32, "finished"),
    ("Tekken Warrior League", "tekken", "round_robin", 8, "finished"),
    ("Tekken Second Chance", "tekken", "double_elimination", 16, "ongoing"),
    ("EA FC Piala Presiden", "fc 26", "single_elimination", 32, "finished"),
    ("EA FC Liga Santai", "fc 26", "round_robin", 8, "finished"),
    ("EA FC Sunday Cup", "fc 26", "single_elimination", 16, "open"),
    ("PUBG Royale Season 1", "pubg", "battle_royale_points", 16, "finished"),
    ("PUBG Royale Season 2", "pubg", "battle_royale_points", 16, "finished"),
    ("PUBG Weekly Drop", "pubg", "battle_royale_points", 16, "ongoing"),
]


def _rename(db: Session, user: User, nickname: str) -> None:
    """Pasang nickname pada akun demo, tanpa bentrok dengan akun yang sudah ada."""
    name, n = nickname, 1
    while db.scalars(select(User).where(User.username == name, User.id != user.id)).first():
        n += 1
        name = f"{nickname}{n}"
    if user.username == name:
        return
    old, user.username = user.username, name
    profile = db.get(UserProfile, user.id)
    if profile is not None and profile.display_name == old:
        profile.display_name = name
    for account in db.scalars(select(UserGameAccount).where(UserGameAccount.user_id == user.id)):
        account.in_game_id = account.in_game_id.replace(old, name)
    db.flush()


def _refresh_snapshots(db: Session) -> None:
    """Lineup menyimpan salinan nama, jadi ikut diperbarui."""
    names = dict(db.execute(select(User.id, User.username)).all())
    for reg in db.scalars(select(Registration)):
        if reg.roster_snapshot:
            reg.roster_snapshot = [
                {**item, "username": names.get(item.get("user_id"), item.get("username"))}
                for item in reg.roster_snapshot
            ]


def _users(db: Session) -> list[User]:
    pw_hash = hash_password(DEMO_PASSWORD)
    users = []
    for i in range(USER_COUNT):
        email = f"demo{i + 1:03d}@battlehub.id"
        user = db.scalars(select(User).where(User.email == email)).first()
        if user is None:
            user = _get_or_create_user(db, f"tmp_demo{i + 1:03d}", email, "user", pw_hash)
        user.email_verified = True
        _rename(db, user, NICKNAMES[i])
        _ensure_profile(db, user, user.username, "Pemain demo BattleHub.", None, None)
        users.append(user)
    return users


def _accounts(db: Session, users: list[User], game: Game) -> None:
    have = set(db.scalars(select(UserGameAccount.user_id).where(UserGameAccount.game_id == game.id)))
    db.add_all(
        UserGameAccount(user_id=u.id, game_id=game.id, in_game_id=f"{u.username}#{game.id}{u.id:04d}")
        for u in users if u.id not in have
    )
    db.flush()


def _teams(db: Session, game: Game, users: list[User], offset: int) -> list[Team]:
    teams = []
    for i in range(TEAMS_PER_GAME):
        members = users[offset + i * TEAM_SIZE: offset + (i + 1) * TEAM_SIZE]
        name = f"{FIRST[i % len(FIRST)]} {LAST[(i + i // len(FIRST)) % len(LAST)]}"
        _accounts(db, members, game)
        teams.append(_get_or_create_team(
            db, name, f"{name[:2]}{i:02d}".upper(), game, members[0], members, f"Tim demo {name}."
        ))
    return teams


def _play(service: TournamentService, t: Tournament, organizer: User, rng, limit: int | None) -> None:
    """Mainkan match yang sudah punya dua peserta sampai habis (atau sampai limit)."""
    repo = service.repo
    game = repo.get_game(t.game_id)
    is_team = game.participant_type == "team"
    wins = game.default_best_of // 2 + 1
    played = 0
    while True:
        ready = [
            m for m in repo.list_matches(t.id)
            if m.status == "pending"
            and (m.team1_id and m.team2_id if is_team else m.player1_id and m.player2_id)
        ]
        if not ready:
            return
        match = min(ready, key=lambda m: (m.round_number, m.id))
        if match.scheduled_at is None:
            base = t.start_at or t.created_at or datetime.now(timezone.utc)
            if base.tzinfo is None:
                base = base.replace(tzinfo=timezone.utc)
            match.scheduled_at = base + timedelta(
                hours=(match.round_number - 1) * 3 + (match.match_number - 1)
            )
        reporter = repo.get_team(match.team1_id).leader_id if is_team else match.player1_id
        score = [wins, rng.randrange(wins)]
        rng.shuffle(score)
        service.report_result(match.id, reporter, *score, evidence_url="https://example.com/bukti.png")
        if limit is not None and played >= limit:
            return  # sisakan satu laporan menunggu verifikasi
        service.verify_result(match.id, organizer.id)
        played += 1


def _run(service, db, spec, game, organizer, users, teams, rng) -> None:
    name, _, fmt, count, target = spec
    if db.scalars(select(Tournament).where(Tournament.name == name)).first():
        return
    is_team = game.participant_type == "team"
    t = service.create_tournament(
        organizer.id, game.id, name, fmt, count, total_rounds=4,
        description=f"Turnamen demo {game.name}.", rules="Ikuti arahan panitia dan unggah bukti hasil.",
        has_third_place_match=fmt == "single_elimination" and count == 8,
    )
    service.change_status(t.id, organizer.id, "open")
    if is_team:
        entrants = [(team.leader_id, team.id) for team in rng.sample(teams, count)]
    else:
        picked = rng.sample(users, count)
        _accounts(db, picked, game)
        entrants = [(u.id, None) for u in picked]
    if target == "open":
        entrants = entrants[: count // 2]
    for user_id, team_id in entrants:
        service.register(t.id, user_id, team_id=team_id)
    if target == "open":
        return
    service.start_tournament(t.id, organizer.id)

    if fmt == "battle_royale_points":
        rounds = sorted(service.repo.list_matches(t.id), key=lambda m: m.round_number)
        ids = [user_id for user_id, _ in entrants]
        for match in rounds[: 2 if target == "ongoing" else None]:
            order = rng.sample(ids, len(ids))
            service.record_battle_royale_round(match.id, organizer.id, [
                {"participant_id": pid, "placement": i + 1, "kills": rng.randrange(8)}
                for i, pid in enumerate(order)
            ])
    else:
        _play(service, t, organizer, rng, count // 2 if target == "ongoing" else None)
    if target == "finished":
        service.change_status(t.id, organizer.id, "finished")
    print(f"  {name}: {target}")


def seed_demo(db: Session) -> dict[str, int]:
    seed_database(db)
    rng = random.Random(2026)
    games = list(db.scalars(select(Game)))

    def find(key: str) -> Game:
        matches = [g for g in games if key in g.name.lower()]
        if key in ("mobile legends", "valorant"):
            team_matches = [g for g in matches if g.participant_type == "team"]
            if team_matches:
                return team_matches[0]
        return matches[0]

    users = _users(db)
    # Akun bawaan seed.py (user1..user11) juga diberi nickname.
    for n in range(1, 12):
        old = db.scalars(select(User).where(User.email == f"user{n}@battlehub.id")).first()
        if old is not None:
            _rename(db, old, NICKNAMES[USER_COUNT + n])
    organizer = _get_or_create_user(
        db, "panitia_demo", "panitia.demo@battlehub.id", "user", hash_password(DEMO_PASSWORD)
    )
    organizer.email_verified = True
    teams = {
        "mobile legends": _teams(db, find("mobile legends"), users, 0),
        "valorant": _teams(db, find("valorant"), users, TEAMS_PER_GAME * TEAM_SIZE),
    }
    db.commit()

    service = TournamentService(
        TournamentRepository(db),
        InMemoryNotifier(),
        policy=AntiAbusePolicy(strict_guards=False),
    )
    for spec in PLAN:
        _run(service, db, spec, find(spec[1]), organizer, users, teams.get(spec[1]), rng)

    if not db.scalars(select(Post).where(Post.author_id == organizer.id)).first():
        db.add_all(
            Post(author_id=organizer.id, content=f"{name} sudah selesai. Cek bracket dan juaranya!")
            for name, *_, target in PLAN if target == "finished"
        )
    _refresh_snapshots(db)
    db.commit()
    return {
        label: db.scalar(select(func.count()).select_from(model)) or 0
        for label, model in (("users", User), ("teams", Team), ("members", TeamMember),
                             ("tournaments", Tournament))
    }


def main() -> None:
    db = SessionLocal()
    try:
        print(f"Seed demo selesai: {seed_demo(db)}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
