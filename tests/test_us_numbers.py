"""
Only US numbers get texts.

/join texts a code to whatever number is typed into it, and anyone can open
it. Without a check, someone can point it at overseas or premium numbers and
run up the Twilio bill (SMS pumping). The form refuses those numbers before
anything is saved or sent, and sms.send refuses them too, so no other path
can text one either.
"""
import pytest

from app import security, sms
from app.db import SessionLocal
from app.models import Signup, SmsLog
from app.security import is_us_number

from .test_signup import _join, fresh_phone, stripe  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def fresh_limits():
    security._HITS.clear()
    yield
    security._HITS.clear()


@pytest.mark.parametrize("number", [
    "(734) 555-0101",           # Ann Arbor, as people type it
    "734-555-0101",
    "+1 313 555 0199",          # Detroit
    "17345550101",
    "+12125550101",             # New York
    "(787) 555-0101",           # Puerto Rico is the US
    "(671) 555-0101",           # Guam
])
def test_us_numbers_pass(number):
    assert is_us_number(number)


@pytest.mark.parametrize("number", [
    "+44 7911 123456",          # UK mobile
    "+52 55 1234 5678",         # Mexico
    "+234 803 123 4567",        # Nigeria
    "+91 98765 43210",          # India
    "(416) 555-0101",           # Toronto: +1, but Canada
    "(604) 555-0101",           # Vancouver
    "(876) 555-0101",           # Jamaica
    "(809) 555-0101",           # Dominican Republic
    "(242) 555-0101",           # Bahamas
    "(900) 555-0101",           # pay-per-call
    "(800) 555-0101",           # toll-free
    "(888) 555-0101",
    "(911) 555-0101",           # N11 is a service, not an area code
    "(134) 555-0101",           # an area code cannot start with 1
    "(034) 555-0101",           # or 0
    "(734) 155-0101",           # nor an exchange
    "555-0101",                 # too short
    "",
    None,
])
def test_everything_else_does_not(number):
    assert not is_us_number(number)


def _signups_for(phone):
    db = SessionLocal()
    try:
        return db.query(Signup).filter(Signup.phone == security.normalize_phone(phone)).count()
    finally:
        db.close()


@pytest.mark.parametrize("number", ["+44 7911 123456", "(416) 555-0102", "(876) 555-0103",
                                    "(900) 555-0104"])
def test_join_refuses_a_number_outside_the_us_before_texting_or_saving(client, stripe, number):
    fake, phones = stripe
    r = client.post("/api/signup/start", json={"name": "Lee Tran", "phone": number, "per_week": 2})
    assert r.status_code == 422
    assert "US mobile numbers" in r.json()["detail"]
    assert phones.sent == []
    assert _signups_for(number) == 0


def test_join_still_works_for_a_us_number(client, stripe):
    fake, phones = stripe
    out = _join(client, phones)
    assert out["created"] is True


def test_no_path_can_text_a_number_outside_the_us(client, stripe):
    fake, phones = stripe
    assert sms.can_text(fresh_phone()) is True
    assert sms.can_text("+447911123456") is False
    db = SessionLocal()
    try:
        row = sms.send(db, "+447911123456", "hello", purpose="test")
        assert row.status == "skipped" and row.error == "only US numbers are texted"
        assert db.get(SmsLog, row.id) is not None        # the refusal is on the record
    finally:
        db.close()
    assert phones.sent == []


def test_a_participant_cannot_save_or_share_with_a_number_outside_the_us(client):
    from .conftest import as_
    from .test_texts import _named
    pat = _named(client, "Pat Moreau")
    r = client.post("/api/my/confirmers", json={"name": "Rosa Nguyen", "phone": "+44 7911 123456",
                                                "relationship": "sponsor"}, headers=as_(pat))
    assert r.status_code == 422 and "US mobile numbers" in r.json()["detail"]
    r = client.post("/api/my/shares", json={"name": "Sam Ellis", "phone": "(416) 555-0161"},
                    headers=as_(pat))
    assert r.status_code == 422 and "US mobile numbers" in r.json()["detail"]
