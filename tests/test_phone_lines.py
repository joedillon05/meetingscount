"""
What kind of line a confirmer's number is (Twilio Lookup).

No real lookup is ever made: a fake answers with whatever Twilio would say.
Landlines are refused when added, virtual numbers are allowed and flagged
for the officer, and anything Lookup cannot settle is neutral.
"""
import itertools

import pytest

from app import confirming, phone_lines
from app.config import settings
from app.db import SessionLocal
from app.models import Confirmation, PhoneLine

from .conftest import as_
from .test_texts import _ask, _checked_in, _meeting, _named, phones  # noqa: F401  (fixture)

_numbers = itertools.count(300)


def fresh_number() -> str:
    return f"(734) 555-0{next(_numbers):03d}"


@pytest.fixture(autouse=True)
def fresh_limits():
    from app import security
    security._HITS.clear()
    yield
    security._HITS.clear()


class FakeLookup:
    """Stands in for Lookup. Answers from a table; counts every call."""

    def __init__(self):
        self.answers, self.calls = {}, []
        self.down = False

    def line_type(self, phone):
        self.calls.append(phone)
        if self.down:
            raise phone_lines.LookupFailed("20003: Twilio is having a bad day")
        return self.answers.get(phone, ("mobile", "Verizon Wireless"))


@pytest.fixture
def lookup(phones, monkeypatch):
    fake = FakeLookup()
    monkeypatch.setattr(settings, "PHONE_LOOKUP", True)
    monkeypatch.setattr(phone_lines, "client", fake)
    yield fake
    monkeypatch.setattr(phone_lines, "client", None)


@pytest.fixture(autouse=True)
def pat_saves_nobody_for_later(client):
    """The database is shared by the whole run, and other tests expect Pat to
    start with no saved people, so take away the ones each test here saved."""
    yield
    pat = _named(client, "Pat Moreau")
    for k in client.get("/api/my/confirmers", headers=as_(pat)).json():
        client.delete(f"/api/my/confirmers/{k['id']}", headers=as_(pat))


def _e164(number):
    from app.security import normalize_phone
    return normalize_phone(number)


def _add(client, who, number, name="Rosa Nguyen"):
    return client.post("/api/my/confirmers", json={"name": name, "phone": number,
                                                   "relationship": "sponsor"}, headers=as_(who))


@pytest.mark.parametrize("twilio_type,kind", [
    ("mobile", "mobile"), ("personal", "mobile"),
    ("landline", "landline"), ("tollFree", "landline"), ("voicemail", "landline"),
    ("nonFixedVoip", "virtual"), ("fixedVoip", "virtual"),
    ("unknown", "unknown"), (None, "unknown"), ("somethingNew", "unknown"),
])
def test_twilio_words_map_to_four_kinds(lookup, twilio_type, kind):
    number = fresh_number()
    lookup.answers[_e164(number)] = (twilio_type, None)
    db = SessionLocal()
    try:
        assert phone_lines.check(db, number) == kind
    finally:
        db.close()


def test_a_landline_is_refused_when_added_and_nothing_is_saved(client, lookup):
    pat = _named(client, "Pat Moreau")
    number = fresh_number()
    lookup.answers[_e164(number)] = ("landline", "AT&T")
    r = _add(client, pat, number)
    assert r.status_code == 422
    assert "landline" in r.json()["detail"] and "Rosa" in r.json()["detail"]
    assert all(k["phone"] != confirming_mask(number)
               for k in client.get("/api/my/confirmers", headers=as_(pat)).json())


def confirming_mask(number):
    from app import sms
    return sms.mask(_e164(number))


def test_a_landline_cannot_be_asked_either(client, ids, lookup, phones):
    pat = _named(client, "Pat Moreau")
    number = fresh_number()
    lookup.answers[_e164(number)] = ("landline", None)
    c = _checked_in(client, pat, _meeting(client, ids["officer"], name="Landline ask")["id"])
    r = _ask(client, pat, c["id"], phone=number)
    assert r.status_code == 422 and "landline" in r.json()["detail"]
    assert phones.to(_e164(number)) == []


def test_a_virtual_number_is_allowed_and_flagged_for_the_officer(client, ids, lookup, phones):
    pat = _named(client, "Pat Moreau")
    number = fresh_number()
    lookup.answers[_e164(number)] = ("nonFixedVoip", "Google (Grand Central) - SVR")
    r = _add(client, pat, number)
    assert r.status_code == 201, r.text

    c = _checked_in(client, pat, _meeting(client, ids["officer"], name="Virtual ask")["id"])
    r = _ask(client, pat, c["id"], confirmer_id=r.json()["id"])
    assert r.status_code == 201, r.text
    assert r.json()["virtual_number"] is True and r.json()["line"] == "virtual"
    assert phones.to(_e164(number)), "a virtual number still gets the text"

    db = SessionLocal()
    try:
        x = db.get(Confirmation, r.json()["id"])
        assert x.line_kind == "virtual"
        assert "on a virtual number" in confirming.words(x, "America/Detroit")
    finally:
        db.close()


def test_each_number_is_looked_up_once(client, ids, lookup):
    pat = _named(client, "Pat Moreau")
    number = fresh_number()
    r = _add(client, pat, number)
    assert r.status_code == 201, r.text
    c = _checked_in(client, pat, _meeting(client, ids["officer"], name="Once")["id"])
    assert _ask(client, pat, c["id"], confirmer_id=r.json()["id"]).status_code == 201
    assert lookup.calls.count(_e164(number)) == 1


def test_an_outage_is_neutral_and_retried_later(client, ids, lookup):
    pat = _named(client, "Pat Moreau")
    number = fresh_number()
    lookup.down = True
    r = _add(client, pat, number)
    assert r.status_code == 201, "a Twilio outage never blocks the participant"

    db = SessionLocal()
    try:
        row = db.query(PhoneLine).filter(PhoneLine.phone == _e164(number)).one()
        assert row.kind == "unknown" and "bad day" in row.error
        # A day later it is tried again, and this time Twilio answers.
        row.checked_at = row.checked_at - phone_lines.UNKNOWN_RETRY * 2
        db.commit()
        lookup.down = False
        assert phone_lines.check(db, number) == "mobile"
    finally:
        db.close()
    assert lookup.calls.count(_e164(number)) == 2


def test_with_lookup_off_nothing_is_called_and_nothing_is_flagged(client, ids, phones, monkeypatch):
    fake = FakeLookup()
    monkeypatch.setattr(phone_lines, "client", fake)
    monkeypatch.setattr(settings, "PHONE_LOOKUP", False)
    pat = _named(client, "Pat Moreau")
    c = _checked_in(client, pat, _meeting(client, ids["officer"], name="Lookup off")["id"])
    r = _ask(client, pat, c["id"], phone=fresh_number())
    assert r.status_code == 201, r.text
    assert r.json()["virtual_number"] is False and r.json()["line"] == "unknown"
    assert fake.calls == []
