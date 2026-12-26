from tests.test_teams import env, make_game, make_tournament, signup  # noqa: F401


def test_draft_privat_dan_lobby_tidak_bocor(env):  # noqa: F811
    client, _, _ = env
    org, a, b, x = (signup(client, n) for n in ("org_v", "a_v", "b_v", "x_v"))
    game = make_game(client, org, name="Vis", participant_type="individual", team_size=1)
    t = make_tournament(client, org, game)
    url = f"/api/tournaments/{t['id']}"

    def listed(who=None):
        r = client.get("/api/tournaments", headers=who["headers"] if who else {})
        return [row["id"] for row in r.json()]

    assert t["id"] not in listed()
    assert t["id"] in listed(org)
    assert client.get(url).status_code == 404

    client.post(f"{url}/status", json={"status": "open"}, headers=org["headers"])
    for user in (a, b):
        assert client.post(f"{url}/register", json={}, headers=user["headers"]).status_code == 201
    client.post(f"{url}/start", headers=org["headers"])
    match_id = client.get(f"{url}/matches").json()[0]["id"]
    r = client.patch(f"/api/matches/{match_id}/meta", json={"lobby_info": {"password": "rahasia"}},
                     headers=org["headers"])
    assert r.status_code == 200, r.text

    def lobby(who=None):
        r = client.get(f"{url}/matches", headers=who["headers"] if who else {})
        return r.json()[0]["lobby_info"]

    assert lobby() is None and lobby(x) is None
    assert lobby(a) == lobby(org) == {"password": "rahasia"}


def test_cancelled_hanya_terlihat_oleh_organizer(env):  # noqa: F811
    client, _, _ = env
    org, p, other = (signup(client, n) for n in ("org_c", "p_c", "other_c"))
    game = make_game(client, org, name="VisCancel", participant_type="individual", team_size=1)
    t = make_tournament(client, org, game, name="Batal Rahasia")
    url = f"/api/tournaments/{t['id']}"

    client.post(f"{url}/status", json={"status": "open"}, headers=org["headers"])
    assert client.post(f"{url}/register", json={}, headers=p["headers"]).status_code == 201
    cancel = client.post(
        f"{url}/status",
        json={"status": "cancelled", "reason": "Peserta kurang memenuhi syarat"},
        headers=org["headers"],
    )
    assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"

    def ids(path, who=None):
        r = client.get(path, headers=who["headers"] if who else {})
        assert r.status_code == 200, r.text
        return [row["id"] for row in r.json()]

    # Publik, user lain, dan peserta tidak melihat turnamen cancelled
    for who in (None, other, p):
        assert t["id"] not in ids("/api/tournaments", who)
        assert t["id"] not in ids("/api/tournaments?status=cancelled", who)
        assert client.get(url, headers=who["headers"] if who else {}).status_code == 404

    search_ids = [row["id"] for row in client.get("/api/search?q=Batal%20Rahasia").json()["tournaments"]]
    assert t["id"] not in search_ids

    # Organizer pembuat tetap bisa melihat turnamen cancelled miliknya
    assert t["id"] in ids("/api/tournaments", org)
    assert t["id"] in ids("/api/tournaments?status=cancelled", org)
    assert client.get(url, headers=org["headers"]).status_code == 200
