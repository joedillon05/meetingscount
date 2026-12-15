"""
The text near the end of a meeting that reminds someone to check out.

No real text is sent: the fake phone company from test_texts collects them.
run_once is called with a chosen `now`, so nothing waits on the clock.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app import reminders, sms
from app.config import settings
from app.db import SessionLocal
from app.models import SmsLog, User

from .conftest import as_
from .test_texts import _checked_in, _meeting, _named, phones  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def fresh_limits():
    from app import security
    security._HITS.clear()
    yield
    security._HITS.clear()


def _phone_of(uid):
    db = SessionLocal()
    try:
        return db.get(User, uid).phone
    finally:
        db.close()


def _reminders_to(phones, uid, meeting):
    """Reminders this person got about this meeting. The seeded demo has a
    meeting on right now too, and a run with a later `now` can remind its
    people as well, so a test only counts texts about its own meeting."""
    return [b for b in phones.to(sms.normalize_phone(_phone_of(uid)))
            if "tap Check out" in b and f"{meeting} ends at" in b]


def _meeting_ending_in(client, officer, minutes, name, duration=60):
    start = datetime.now(timezone.utc) + timedelta(minutes=minutes - duration)
    return _meeting(client, officer, name=name, starts_at=start.isoformat(), duration_min=duration)


def test_someone_still_checked_in_gets_one_reminder_before_the_end(client, ids, phones):
    who = _named(client, "Dana Ruiz")
    m = _meeting_ending_in(client, ids["officer"], 40, "Reminder loop")
    _checked_in(client, who, m["id"], out=False)
    now = datetime.now(timezone.utc)

    reminders.run_once(now)
    assert _reminders_to(phones, who, "Reminder loop") == [], "too early at 40 minutes before the end"
    later = now + timedelta(minutes=27)                  # 13 minutes before the end
    reminders.run_once(later)
    texts = _reminders_to(phones, who, "Reminder loop")
    assert len(texts) == 1
    assert "Reminder loop ends at" in texts[0] and "https://app.example/" in texts[0]
    assert "more than 10 min early" in texts[0]

    reminders.run_once(later + timedelta(minutes=1))
    reminders.run_once(later + timedelta(minutes=5))
    assert len(_reminders_to(phones, who, "Reminder loop")) == 1, "never twice for one check-in"


def test_nobody_who_checked_out_or_whose_meeting_ended_gets_one(client, ids, phones):
    out = _named(client, "Marcus Webb")
    m = _meeting_ending_in(client, ids["officer"], 10, "Already out")
    _checked_in(client, out, m["id"], out=True)

    late = _named(client, "Jenna Park")
    m2 = _meeting_ending_in(client, ids["officer"], 50, "Ends later")
    _checked_in(client, late, m2["id"], out=False)

    now = datetime.now(timezone.utc)
    reminders.run_once(now)
    assert _reminders_to(phones, out, "Already out") == []
    reminders.run_once(now + timedelta(minutes=55))       # after the meeting ended: never late
    assert _reminders_to(phones, late, "Ends later") == []


def test_off_when_set_to_zero_or_texting_is_not_set_up(client, ids, phones, monkeypatch):
    who = _named(client, "Sam Okafor")
    m = _meeting_ending_in(client, ids["officer"], 10, "Switched off")
    _checked_in(client, who, m["id"], out=False)
    monkeypatch.setattr(settings, "CHECKOUT_REMINDER_MIN", 0)
    assert reminders.run_once() == 0
    monkeypatch.setattr(settings, "CHECKOUT_REMINDER_MIN", 15)
    monkeypatch.setattr(settings, "TWILIO_FROM", "")
    assert reminders.run_once() == 0
    assert _reminders_to(phones, who, "Switched off") == []


def test_a_number_that_said_stop_is_logged_and_not_tried_again(client, ids, phones):
    who = _named(client, "Tyler Nowak")
    number = sms.normalize_phone(_phone_of(who))
    db = SessionLocal()
    try:
        sms.opt_out(db, number, "test")
    finally:
        db.close()
    m = _meeting_ending_in(client, ids["officer"], 10, "Said stop")
    since = datetime.now(timezone.utc)
    _checked_in(client, who, m["id"], out=False)
    reminders.run_once()
    reminders.run_once()
    assert _reminders_to(phones, who, "Said stop") == []
    db = SessionLocal()
    try:
        rows = db.query(SmsLog).filter(SmsLog.user_id == who,
                                       SmsLog.purpose == reminders.PURPOSE,
                                       SmsLog.created_at >= since).all()
        assert len(rows) == 1 and rows[0].status == "skipped"
        sms.opt_in(db, number)
    finally:
        db.close()
