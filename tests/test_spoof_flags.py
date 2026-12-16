"""
Flags for a location that looks typed in or faked (location_pattern).

The rule only ever sends a check-in to the review queue: it never rejects
one and never changes its confidence. conftest turns it off for the rest of
the suite, because those tests check in with round, repeated pins; these
tests turn it on.
"""
import itertools
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.db import SessionLocal
from app.models import CheckIn, CheckInStatus
from app.verification import (CheckInContext, LocationPatternCriterion, MeetingSpec,
                              DEFAULT_CRITERIA, verify)

from .conftest import as_
from .test_texts import _meeting, _named

PIN = (42.2750, -83.7413)          # where _meeting puts every test meeting
_jitter = itertools.count(1)


def near_pin():
    """A believable phone fix: a few metres off the pin, many decimal places."""
    n = next(_jitter)
    return PIN[0] + 0.0000731 * n + 0.00000123457, PIN[1] - 0.0000517 * n - 0.00000098765


@pytest.fixture
def flags_on(monkeypatch):
    monkeypatch.setattr(settings, "SPOOF_FLAGS", True)


def _spec(**kw):
    return MeetingSpec(id=1, name="Test", lat=PIN[0], lng=PIN[1],
                       starts_at=datetime.now(timezone.utc), **kw)


def _judge(lat, lng, accuracy=8.0, history=None, at=None):
    ctx = CheckInContext(meeting=_spec(), lat=lat, lng=lng, at=at or datetime.now(timezone.utc),
                         accuracy_m=accuracy, extra={"history": history or []})
    return LocationPatternCriterion().evaluate(ctx)


# --------------------------------------------------------------------------- #
# The rule on its own
# --------------------------------------------------------------------------- #

def test_a_normal_fix_raises_nothing():
    r = _judge(*near_pin())
    assert r.passed and r.data["signals"] == [] and r.weight == 0 and not r.hard


def test_exactly_on_the_meeting_pin():
    r = _judge(42.27500000001, -83.74130000002)
    assert not r.passed and "on_meeting_pin" in r.data["signals"]


def test_round_numbers_look_typed_in():
    r = _judge(42.2761, -83.7402)
    assert r.data["signals"] == ["round_numbers"]
    assert "typed in" in r.reason


@pytest.mark.parametrize("accuracy,flagged", [(0, True), (0.4, True), (1.0, False), (8, False),
                                              (None, False)])
def test_accuracy_under_a_metre_is_too_precise(accuracy, flagged):
    r = _judge(*near_pin(), accuracy=accuracy)
    assert ("too_precise" in r.data["signals"]) is flagged


def test_the_same_spot_as_an_earlier_visit():
    lat, lng = near_pin()
    now = datetime.now(timezone.utc)
    earlier = [{"lat": lat, "lng": lng, "at": now - timedelta(days=3), "kind": "check-in"},
               {"lat": lat, "lng": lng, "at": now - timedelta(days=10), "kind": "check-out"}]
    r = _judge(lat, lng, history=earlier, at=now)
    assert r.data["signals"] == ["repeat_pin"]
    assert r.data["repeat_of"]["kind"] == "check-out" and r.data["repeat_of"]["times"] == 2


def test_a_retry_minutes_later_may_repeat_a_fix():
    lat, lng = near_pin()
    now = datetime.now(timezone.utc)
    r = _judge(lat, lng, history=[{"lat": lat, "lng": lng, "at": now - timedelta(minutes=5),
                                   "kind": "check-in"}], at=now)
    assert r.passed


def test_impossible_travel():
    now = datetime.now(timezone.utc)
    chicago = {"lat": 41.8781136, "lng": -87.6297982, "at": now - timedelta(minutes=40),
               "kind": "check-in"}
    r = _judge(*near_pin(), history=[chicago], at=now)
    assert r.data["signals"] == ["impossible_travel"]
    t = r.data["travel"]
    assert 200 < t["miles"] < 250 and t["mph"] > 300 and t["from"] == "check-in"
    assert "miles from their check-in 40 min earlier" in r.reason


def test_a_drive_is_not_impossible_travel():
    now = datetime.now(timezone.utc)
    detroit = {"lat": 42.3314270, "lng": -83.0457538, "at": now - timedelta(minutes=50),
               "kind": "check-out"}
    assert _judge(*near_pin(), history=[detroit], at=now).passed      # about 36 miles in 50 min


def test_only_the_latest_spot_counts_for_travel():
    now = datetime.now(timezone.utc)
    history = [{"lat": 41.8781136, "lng": -87.6297982, "at": now - timedelta(hours=5), "kind": "check-in"},
               {"lat": 42.2808123, "lng": -83.7430456, "at": now - timedelta(hours=1), "kind": "check-out"}]
    assert _judge(*near_pin(), history=history, at=now).passed


def test_no_coordinates_from_the_history_are_stored():
    now = datetime.now(timezone.utc)
    lat, lng = near_pin()
    history = [{"lat": lat, "lng": lng, "at": now - timedelta(days=2), "kind": "check-in"},
               {"lat": 41.8781136, "lng": -87.6297982, "at": now - timedelta(minutes=30), "kind": "check-in"}]
    stored = repr(_judge(lat, lng, history=history, at=now).as_dict())
    assert "41.87" not in stored and "-87.6" not in stored and f"{lat}"[:7] not in stored


def test_it_flags_but_never_rejects_or_lowers_confidence():
    lat, lng = 42.2750, -83.7413                    # on the pin and round
    ctx = CheckInContext(meeting=_spec(), lat=lat, lng=lng, at=datetime.now(timezone.utc),
                         accuracy_m=0)
    plain = verify(ctx)
    with_rule = verify(ctx, DEFAULT_CRITERIA + [LocationPatternCriterion()])
    assert with_rule.confidence == plain.confidence
    assert with_rule.status == "flagged"


# --------------------------------------------------------------------------- #
# Through the app
# --------------------------------------------------------------------------- #

def _check_in(client, who, meeting_id, lat, lng, accuracy=8.0, **extra):
    r = client.post("/api/checkins", json={"meeting_id": meeting_id, "lat": lat, "lng": lng,
                                           "accuracy_m": accuracy} | extra, headers=as_(who))
    assert r.status_code == 201, r.text
    return r.json()


def _rule(c):
    return next((r for r in c["reasons"] if r["name"] == "location_pattern"), None)


def _earlier_check_in(who, meeting_id, lat, lng, ago):
    db = SessionLocal()
    try:
        db.add(CheckIn(meeting_id=meeting_id, user_id=who, lat=lat, lng=lng, accuracy_m=9.0,
                       checked_in_at=datetime.now(timezone.utc) - ago, status=CheckInStatus.confirmed,
                       confidence=95, distance_ft=20.0, reasons=[]))
        db.commit()
    finally:
        db.close()


def test_a_normal_check_in_is_confirmed_and_says_so(client, ids, flags_on):
    who = _named(client, "Jenna Park")
    m = _meeting(client, ids["officer"], name="Spoof: normal")
    c = _check_in(client, who, m["id"], *near_pin())
    assert c["status"] == "confirmed"
    assert _rule(c)["passed"] and _rule(c)["data"]["signals"] == []


def test_a_typed_in_pin_goes_to_review_not_rejected(client, ids, flags_on):
    who = _named(client, "Devon Hargrove")
    m = _meeting(client, ids["officer"], name="Spoof: on the pin")
    c = _check_in(client, who, m["id"], *PIN, accuracy=0)
    assert c["status"] == "flagged"
    assert set(_rule(c)["data"]["signals"]) == {"on_meeting_pin", "round_numbers", "too_precise"}


def test_the_same_spot_as_last_week_is_flagged(client, ids, flags_on):
    who = _named(client, "Marcus Webb")
    lat, lng = near_pin()
    old = _meeting(client, ids["officer"], name="Spoof: last week")
    _earlier_check_in(who, old["id"], lat, lng, timedelta(days=7))
    m = _meeting(client, ids["officer"], name="Spoof: this week")
    c = _check_in(client, who, m["id"], lat, lng)
    assert c["status"] == "flagged" and _rule(c)["data"]["signals"] == ["repeat_pin"]


def test_impossible_travel_is_flagged(client, ids, flags_on):
    who = _named(client, "Dana Ruiz")
    far = _meeting(client, ids["officer"], name="Spoof: Chicago")
    # Seconds ago, so it is their latest spot whatever else the run checked them in to.
    _earlier_check_in(who, far["id"], 41.8781136, -87.6297982, timedelta(seconds=2))
    m = _meeting(client, ids["officer"], name="Spoof: Ann Arbor")
    c = _check_in(client, who, m["id"], *near_pin())
    assert c["status"] == "flagged" and _rule(c)["data"]["signals"] == ["impossible_travel"]


def test_the_demo_simulator_is_never_checked(client, ids, flags_on):
    who = _named(client, "Riley Chen")
    m = _meeting(client, ids["officer"], name="Spoof: simulator")
    c = _check_in(client, who, m["id"], *PIN, accuracy=0, sim_ip="76.120.44.9")
    assert _rule(c) is None and c["status"] == "confirmed"


def test_switched_off_adds_nothing(client, ids, monkeypatch):
    monkeypatch.setattr(settings, "SPOOF_FLAGS", False)
    who = _named(client, "Pat Moreau")
    m = _meeting(client, ids["officer"], name="Spoof: off")
    c = _check_in(client, who, m["id"], *PIN, accuracy=0)
    assert _rule(c) is None and c["status"] == "confirmed"
