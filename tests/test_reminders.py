"""
"Remember to check out": one text, 15 minutes before the end, to someone
checked in and not checked out, never to a number that said STOP.

Every test works on its own day long ago and its own phone number, so the
check-ins the rest of the suite makes never come into it.
"""
import itertools
from datetime import datetime, timedelta, timezone

import pytest

from app import reminders, sms
from app.config import settings
from app.db import SessionLocal
from app.models import CheckIn, CheckInStatus, Meeting, SmsLog, User

from .test_texts import FakePhoneCompany, TOKEN  # noqa: F401

_day = itertools.count(1)
_num = itertools.count(300)


@pytest.fixture
def phones(monkeypatch):
    fake = FakePhoneCompany()
    monkeypatch.setattr(settings, "DEMO", False)
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", TOKEN)
    monkeypatch.setattr(settings, "TWILIO_FROM", "+17345550000")
    monkeypatch.setattr(settings, "PUBLIC_URL", "https://app.example")
    monkeypatch.setattr(sms, "transport", fake)
    yield fake
    monkeypatch.setattr(sms, "transport", None)


def _setup(*, checked_in_before_start=5, status=CheckInStatus.confirmed, phone=True,
           active=True, name="Tuesday Night Group"):
    """A one-hour meeting on a day of its own, and one person checked in to it.
    Returns (checkin_id, phone, starts_at)."""
    starts = datetime(2025, 1, 1, 23, 0, tzinfo=timezone.utc) + timedelta(days=next(_day))
    number = f"+1734555{next(_num):04d}"
    with SessionLocal() as db:
        u = User(name="Remi Tester", phone=number if phone else None, active=active)
        m = Meeting(name=name, lat=42.275, lng=-83.7413, starts_at=starts, duration_min=60)
        db.add_all([u, m])
        db.flush()
        c = CheckIn(meeting_id=m.id, user_id=u.id, lat=42.275, lng=-83.7413, accuracy_m=8,
                    checked_in_at=starts - timedelta(minutes=checked_in_before_start),
                    status=status, confidence=90, distance_ft=20, reasons=[])
        db.add(c)
        db.commit()
        return c.id, number, starts


def _run(at):
    with SessionLocal() as db:
        return reminders.send_due(db, now=at)


def _reminded_at(checkin_id):
    with SessionLocal() as db:
        return db.get(CheckIn, checkin_id).checkout_reminded_at


def test_a_reminder_goes_out_15_minutes_before_the_end(phones):
    cid, number, starts = _setup()
    assert _run(starts + timedelta(minutes=44)) == {"sent": 0, "skipped": 0}, "too early"
    assert phones.to(number) == []

    out = _run(starts + timedelta(minutes=45))
    assert out["sent"] == 1
    texts = phones.to(number)
    assert len(texts) == 1
    body = texts[0]
    assert body.startswith("ActionsCount+:")
    assert "Tuesday Night Group" in body and "check out" in body
    assert "7:00 PM" in body, "the end time in the county's own clock (Detroit, 23:00 UTC + 1h)"
    assert "https://app.example/" in body and "STOP" in body
    assert _reminded_at(cid) is not None
    with SessionLocal() as db:
        row = db.query(SmsLog).filter(SmsLog.to_phone == number).one()
        assert row.purpose == "checkout_reminder" and row.status == "sent"


def test_only_once_per_check_in(phones):
    cid, number, starts = _setup()
    _run(starts + timedelta(minutes=45))
    _run(starts + timedelta(minutes=46))
    _run(starts + timedelta(minutes=55))
    assert len(phones.to(number)) == 1


def test_two_passes_racing_send_once(phones):
    cid, number, starts = _setup()
    at = starts + timedelta(minutes=50)
    with SessionLocal() as a, SessionLocal() as b:
        # Both passes see the check-in as due before either sends.
        assert any(c.id == cid for c, _, _ in reminders.due(a, at))
        assert any(c.id == cid for c, _, _ in reminders.due(b, at))
        assert reminders.claim(a, cid, at) is True
        assert reminders.claim(b, cid, at) is False


def test_a_pass_that_wakes_late_still_sends_before_the_end(phones):
    cid, number, starts = _setup()
    assert _run(starts + timedelta(minutes=58))["sent"] == 1


def test_nothing_after_the_meeting_has_ended(phones):
    cid, number, starts = _setup()
    assert _run(starts + timedelta(minutes=60)) == {"sent": 0, "skipped": 0}
    assert _run(starts + timedelta(minutes=75)) == {"sent": 0, "skipped": 0}
    assert phones.to(number) == [] and _reminded_at(cid) is None


def test_nothing_for_someone_already_checked_out(phones):
    cid, number, starts = _setup()
    with SessionLocal() as db:
        db.get(CheckIn, cid).checked_out_at = starts + timedelta(minutes=40)
        db.commit()
    _run(starts + timedelta(minutes=45))
    assert phones.to(number) == []


def test_nothing_for_a_rejected_attempt(phones):
    cid, number, starts = _setup(status=CheckInStatus.rejected)
    _run(starts + timedelta(minutes=45))
    assert phones.to(number) == []


def test_a_flagged_check_in_still_gets_one(phones):
    cid, number, starts = _setup(status=CheckInStatus.flagged)
    _run(starts + timedelta(minutes=45))
    assert len(phones.to(number)) == 1


def test_nothing_for_someone_who_checked_in_after_the_reminder_moment(phones):
    # Arrived 10 minutes before the end: the app on their screen already says
    # to check out.
    cid, number, starts = _setup(checked_in_before_start=-50)
    _run(starts + timedelta(minutes=55))
    assert phones.to(number) == []


def test_a_number_that_said_stop_is_not_texted(phones):
    cid, number, starts = _setup()
    with SessionLocal() as db:
        sms.opt_out(db, number, "reply")
    out = _run(starts + timedelta(minutes=45))
    assert out == {"sent": 0, "skipped": 1}
    assert phones.to(number) == []
    with SessionLocal() as db:
        row = db.query(SmsLog).filter(SmsLog.to_phone == number).one()
        assert row.status == "skipped" and "asked not to be texted" in row.error
    # Claimed all the same, so it is not tried again every minute.
    assert _reminded_at(cid) is not None
    assert _run(starts + timedelta(minutes=46)) == {"sent": 0, "skipped": 0}


def test_no_phone_or_inactive_account_sends_nothing(phones):
    cid, _, starts = _setup(phone=False)
    assert _run(starts + timedelta(minutes=45)) == {"sent": 0, "skipped": 1}
    cid, number, starts = _setup(active=False)
    _run(starts + timedelta(minutes=45))
    assert phones.to(number) == []


def test_a_long_meeting_name_is_shortened():
    body = reminders.confirming.checkout_reminder_text("A" * 120, "7:00 PM")
    assert "A" * 57 + "..." in body and "A" * 58 not in body


def test_the_scheduler_endpoint_needs_the_secret(client, phones, monkeypatch):
    monkeypatch.setattr(settings, "CRON_SECRET", "")
    assert client.post("/api/reminders/run").status_code == 404, "off until a secret is set"

    monkeypatch.setattr(settings, "CRON_SECRET", "s3cret-value")
    assert client.post("/api/reminders/run").status_code == 401
    r = client.post("/api/reminders/run", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    r = client.post("/api/reminders/run", headers={"Authorization": "Bearer s3cret-value"})
    assert r.status_code == 200 and set(r.json()) == {"sent", "skipped"}
