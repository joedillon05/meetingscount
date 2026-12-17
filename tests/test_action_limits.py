"""
How often one participant can check in, check out and add a note.

A script with a participant's session could otherwise fill the review queue
in a minute. A real phone never comes near these numbers.
"""
from datetime import datetime, timezone

import pytest

from app import limits, security
from app.config import settings

from .conftest import as_

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def fresh_limits():
    security._HITS.clear()
    yield
    security._HITS.clear()


def _named(client, name):
    return next(u["id"] for u in client.get("/api/users").json() if u["name"] == name)


def _meeting(client, officer, name):
    r = client.post("/api/meetings", json={
        "name": name, "category": "public", "lat": 42.2750, "lng": -83.7413,
        "starts_at": NOW.isoformat(), "radius_ft": 500, "time_window_min": 60}, headers=as_(officer))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _tap(client, who, meeting_id):
    return client.post("/api/checkins", json={
        "meeting_id": meeting_id, "lat": 42.2750, "lng": -83.7413, "accuracy_m": 8}, headers=as_(who))


def test_a_flood_of_check_ins_is_stopped_and_says_when_to_try_again(client, ids):
    who = _named(client, "Marcus Webb")
    m = _meeting(client, ids["officer"], "Limit test")
    tries, _ = limits.LIMITS["checkin"][0]
    for _ in range(tries):
        assert _tap(client, who, m).status_code in (200, 201)
    r = _tap(client, who, m)
    assert r.status_code == 429
    assert "Wait a few minutes" in r.json()["detail"]
    assert int(r.headers["Retry-After"]) > 0


def test_one_persons_limit_never_touches_anyone_else(client, ids):
    m = _meeting(client, ids["officer"], "Limit test, two people")
    a, b = _named(client, "Dana Ruiz"), _named(client, "Jenna Park")
    tries, _ = limits.LIMITS["checkin"][0]
    for _ in range(tries + 1):
        _tap(client, a, m)
    assert _tap(client, a, m).status_code == 429
    assert _tap(client, b, m).status_code == 201


def test_notes_on_a_check_in_are_limited_too(client, ids):
    who = _named(client, "Tyler Nowak")
    c = _tap(client, who, _meeting(client, ids["officer"], "Limit test, notes")).json()
    tries, _ = limits.LIMITS["note"][0]
    for i in range(tries):
        r = client.post(f"/api/checkins/{c['id']}/dispute", json={"message": f"note {i}"}, headers=as_(who))
        assert r.status_code == 201, r.text
    r = client.post(f"/api/checkins/{c['id']}/dispute", json={"message": "one more"}, headers=as_(who))
    assert r.status_code == 429


def test_check_outs_are_limited(client, ids):
    who = _named(client, "Riley Chen")
    c = _tap(client, who, _meeting(client, ids["officer"], "Limit test, check-out")).json()
    tries, _ = limits.LIMITS["checkout"][0]
    for _ in range(tries):
        assert client.post(f"/api/checkins/{c['id']}/checkout", json={}, headers=as_(who)).status_code == 200
    assert client.post(f"/api/checkins/{c['id']}/checkout", json={}, headers=as_(who)).status_code == 429


def test_the_daily_limit_says_try_tomorrow(client, ids, monkeypatch):
    monkeypatch.setitem(limits.LIMITS, "checkin", ((100, 900), (3, 86400)))
    who = _named(client, "Marcus Webb")
    m = _meeting(client, ids["officer"], "Limit test, daily")
    for _ in range(3):
        _tap(client, who, m)
    r = _tap(client, who, m)
    assert r.status_code == 429 and "tomorrow" in r.json()["detail"]


def test_the_limits_can_be_switched_off(client, ids, monkeypatch):
    monkeypatch.setattr(settings, "ACTION_LIMITS", False)
    who = _named(client, "Marcus Webb")
    m = _meeting(client, ids["officer"], "Limit test, off")
    tries, _ = limits.LIMITS["checkin"][0]
    for _ in range(tries + 5):
        assert _tap(client, who, m).status_code in (200, 201)


def test_the_demo_simulator_is_not_limited(client, ids):
    who = _named(client, "Marcus Webb")
    m = _meeting(client, ids["officer"], "Limit test, simulator")
    tries, _ = limits.LIMITS["checkin"][0]
    for _ in range(tries + 5):
        r = client.post("/api/checkins", json={"meeting_id": m, "lat": 42.2750, "lng": -83.7413,
                                               "accuracy_m": 8, "at": NOW.isoformat()}, headers=as_(who))
        assert r.status_code in (200, 201), r.text
