"""
Twilio Lookup on the numbers participants ask to confirm check-ins, and the
US-only rule on /join.

  - a landline is refused, with a word to use a cell number
  - a virtual number (nonFixedVoip) goes through, and an officer sees it
    flagged on a check-in it confirmed; the participant does not
  - an unknown answer, Twilio being down, or Lookup switched off blocks nobody
  - each number is looked up once, and the answer kept
  - /join refuses anything that is not a US number before texting it

No real lookup is made. A fake stands in for Twilio and counts its calls.
"""
import httpx
import pytest

from app import lookup
from app.config import settings
from app.db import SessionLocal
from app.models import Confirmation, Confirmer, PhoneLookup, Signup

from .conftest import as_
from .test_signup import fresh_phone, stripe  # noqa: F401  (a fixture)
from .test_texts import _ask, _checked_in, _link, _meeting, _named, fresh_limits, phones  # noqa: F401


class FakeLookup:
    """Stands in for Twilio Lookup: a line type per number, or an outage."""

    def __init__(self):
        self.types = {}               # +1... -> line type
        self.calls = []
        self.down = False

    def fetch(self, phone):
        self.calls.append(phone)
        if self.down:
            raise httpx.ConnectError("Twilio is down")
        if phone not in self.types:
            return lookup.Answer(line_type=None, country="US")       # Lookup could not tell
        return lookup.Answer(line_type=self.types[phone], country="US", carrier="Test Wireless")

    def times(self, phone):
        return self.calls.count(phone)


@pytest.fixture
def looks(phones, monkeypatch):
    """Texting and Lookup both on, both faked."""
    fake = FakeLookup()
    monkeypatch.setattr(settings, "LOOKUP", True)
    monkeypatch.setattr(lookup, "client", fake)
    yield fake


def _db_rows(model, **where):
    db = SessionLocal()
    try:
        return db.query(model).filter_by(**where).all()
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Landlines
# --------------------------------------------------------------------------- #

def test_a_landline_cannot_be_saved_as_someone_to_ask(client, looks):
    dana = _named(client, "Dana Ruiz")
    looks.types["+17345550301"] = "landline"

    r = client.post("/api/my/confirmers", json={"name": "Kim Alvarez", "phone": "(734) 555-0301",
                                                "relationship": "sponsor"}, headers=as_(dana))
    assert r.status_code == 422, r.text
    assert "landline" in r.json()["detail"] and "Kim for a cell number" in r.json()["detail"]
    assert not _db_rows(Confirmer, phone="+17345550301"), "nothing was saved"

    # Asked again, the kept answer is used; Twilio is not paid twice.
    r = client.post("/api/my/confirmers", json={"name": "Kim Alvarez", "phone": "734-555-0301",
                                                "relationship": "sponsor"}, headers=as_(dana))
    assert r.status_code == 422
    assert looks.times("+17345550301") == 1


def test_a_landline_is_never_texted_an_ask(client, ids, looks, phones):
    dana = _named(client, "Dana Ruiz")
    looks.types["+17345550302"] = "landline"
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="Landline ask")["id"])

    r = _ask(client, dana, c["id"], phone="7345550302", save=True)
    assert r.status_code == 422, r.text
    assert "cell number" in r.json()["detail"]
    assert phones.to("+17345550302") == []
    assert not _db_rows(Confirmation, phone="+17345550302")
    assert not _db_rows(Confirmer, phone="+17345550302"), "not saved either"


def test_a_person_saved_before_lookups_is_checked_when_asked(client, ids, looks, phones):
    """Saved before this existed (or while Twilio was down): looked up at the ask."""
    dana = _named(client, "Dana Ruiz")
    db = SessionLocal()
    try:
        k = Confirmer(user_id=dana, name="Old Landline", phone="+17345550303", relationship="chair")
        db.add(k)
        db.commit()
        kid = k.id
    finally:
        db.close()
    looks.types["+17345550303"] = "landline"
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="Old saved")["id"])

    r = client.post(f"/api/checkins/{c['id']}/confirmation", json={"confirmer_id": kid},
                    headers=as_(dana))
    assert r.status_code == 422 and "Old for a cell number" in r.json()["detail"]
    assert phones.to("+17345550303") == []


# --------------------------------------------------------------------------- #
# Once per number, kept
# --------------------------------------------------------------------------- #

def test_a_number_is_looked_up_once_and_the_answer_kept(client, ids, looks, phones):
    dana = _named(client, "Dana Ruiz")
    looks.types["+17345550304"] = "mobile"
    r = client.post("/api/my/confirmers", json={"name": "Sam Ortiz", "phone": "7345550304",
                                                "relationship": "sponsor"}, headers=as_(dana))
    assert r.status_code == 201, r.text
    kid = r.json()["id"]

    for name in ("Once A", "Once B"):
        c = _checked_in(client, dana, _meeting(client, ids["officer"], name=name)["id"])
        r = client.post(f"/api/checkins/{c['id']}/confirmation", json={"confirmer_id": kid},
                        headers=as_(dana))
        assert r.status_code == 201, r.text

    assert looks.times("+17345550304") == 1
    (row,) = _db_rows(PhoneLookup, phone="+17345550304")
    assert (row.line_type, row.country, row.carrier) == ("mobile", "US", "Test Wireless")
    asks = _db_rows(Confirmation, phone="+17345550304")
    assert len(asks) == 2 and {x.line_type for x in asks} == {"mobile"}
    assert len(phones.to("+17345550304")) == 2


# --------------------------------------------------------------------------- #
# Virtual numbers: through, and flagged for the officer
# --------------------------------------------------------------------------- #

def test_a_virtual_number_confirms_and_the_officer_sees_it_flagged(client, ids, looks, phones):
    devon = _named(client, "Devon Hargrove")
    looks.types["+17345550305"] = "nonFixedVoip"
    m = _meeting(client, ids["officer"], name="Virtual yes")
    # Far enough to be flagged, so it is in the officer's queue.
    r = client.post("/api/checkins", json={"meeting_id": m["id"], "lat": 42.2762, "lng": -83.7413,
                                           "accuracy_m": 80}, headers=as_(devon))
    c = r.json()
    assert c["status"] == "flagged", c

    r = _ask(client, devon, c["id"], name="Robin Vale", phone="7345550305")
    assert r.status_code == 201, r.text
    assert "virtual_line" not in r.json(), "the participant is not told"
    token = _link(phones.to("+17345550305")[0]).group(1)
    assert client.post(f"/api/confirm/{token}", json={"answer": "yes"}).json()["state"] == "confirmed"

    officer = as_(ids["officer"])
    item = client.get(f"/api/reviews/{c['id']}", headers=officer).json()
    assert item["confirmed_by"]["state"] == "confirmed"
    assert item["confirmed_by"]["virtual_line"] is True
    queued = next(i for i in client.get("/api/reviews/queue", headers=officer).json()["items"]
                  if i["id"] == c["id"])
    assert queued["confirmed_by"]["virtual_line"] is True

    pid = client.get("/api/me", headers=as_(devon)).json()["participant_id"]
    case = client.get(f"/api/participants/{pid}", headers=officer).json()
    ev = next(e for e in case["timeline"] if e["id"] == c["id"])
    assert ev["confirmed_by"]["virtual_line"] is True
    report = client.get(f"/api/reports/participant/{pid}?days=7", headers=officer).json()
    line = next(x for x in report["check_ins"] if x["meeting"] == "Virtual yes")
    assert line["confirmation_words"].endswith(", from a virtual phone number")
    assert line["confirmation"]["virtual_line"] is True

    # The participant's own view carries no flag.
    mine = next(x for x in client.get("/api/checkins/mine", headers=as_(devon)).json()
                if x["id"] == c["id"])
    assert mine["confirmed_by"]["state"] == "confirmed"
    assert "virtual_line" not in mine["confirmed_by"]


def test_a_mobile_number_is_not_flagged(client, ids, looks, phones):
    dana = _named(client, "Dana Ruiz")
    looks.types["+17345550306"] = "mobile"
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="Mobile yes")["id"])
    assert _ask(client, dana, c["id"], phone="7345550306").status_code == 201
    token = _link(phones.to("+17345550306")[0]).group(1)
    client.post(f"/api/confirm/{token}", json={"answer": "yes"})

    pid = client.get("/api/me", headers=as_(dana)).json()["participant_id"]
    case = client.get(f"/api/participants/{pid}", headers=as_(ids["officer"])).json()
    ev = next(e for e in case["timeline"] if e["id"] == c["id"])
    assert ev["confirmed_by"]["virtual_line"] is False
    report = client.get(f"/api/reports/participant/{pid}?days=7", headers=as_(ids["officer"])).json()
    line = next(x for x in report["check_ins"] if x["meeting"] == "Mobile yes")
    assert "virtual" not in line["confirmation_words"]


# --------------------------------------------------------------------------- #
# Neutral: unknown, outage, switched off
# --------------------------------------------------------------------------- #

def test_an_unknown_answer_blocks_nobody(client, ids, looks, phones):
    dana = _named(client, "Dana Ruiz")
    looks.types["+17345550307"] = "unknown"
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="Unknown line")["id"])
    r = _ask(client, dana, c["id"], phone="7345550307")
    assert r.status_code == 201, r.text
    assert len(phones.to("+17345550307")) == 1
    (x,) = _db_rows(Confirmation, phone="+17345550307")
    assert not lookup.is_virtual(x.line_type)

    # No line type at all (Lookup could not say) is the same.
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="No line type")["id"])
    assert _ask(client, dana, c["id"], phone="7345550308").status_code == 201
    assert len(phones.to("+17345550308")) == 1


def test_twilio_being_down_blocks_nobody_and_is_tried_again_later(client, ids, looks, phones):
    dana = _named(client, "Dana Ruiz")
    looks.down = True
    r = client.post("/api/my/confirmers", json={"name": "Lou Park", "phone": "7345550309",
                                                "relationship": "friend"}, headers=as_(dana))
    assert r.status_code == 201, r.text
    kid = r.json()["id"]
    assert not _db_rows(PhoneLookup, phone="+17345550309"), "an outage is not an answer"

    # Twilio comes back, and the number turns out to be a landline.
    looks.down = False
    looks.types["+17345550309"] = "landline"
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="After outage")["id"])
    r = client.post(f"/api/checkins/{c['id']}/confirmation", json={"confirmer_id": kid},
                    headers=as_(dana))
    assert r.status_code == 422 and "landline" in r.json()["detail"]
    assert looks.times("+17345550309") == 2


def test_lookup_switched_off_is_never_called(client, ids, looks, phones, monkeypatch):
    monkeypatch.setattr(settings, "LOOKUP", False)
    dana = _named(client, "Dana Ruiz")
    looks.types["+17345550310"] = "landline"
    c = _checked_in(client, dana, _meeting(client, ids["officer"], name="Lookup off")["id"])
    assert _ask(client, dana, c["id"], phone="7345550310").status_code == 201
    assert looks.calls == []


def test_without_twilio_there_is_no_lookup(client, looks, monkeypatch):
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "")
    assert lookup.get_client() is None
    db = SessionLocal()
    try:
        assert lookup.check(db, "7345550311") is None
    finally:
        db.close()
    assert looks.calls == []


# --------------------------------------------------------------------------- #
# The real client, against a faked HTTP layer
# --------------------------------------------------------------------------- #

def test_the_twilio_client_reads_line_type_and_country(monkeypatch):
    seen = {}

    def fake_get(url, params=None, auth=None, timeout=None):
        seen.update(url=url, params=params, auth=auth)
        return httpx.Response(200, json={
            "phone_number": "+17345550312", "country_code": "US", "valid": True,
            "line_type_intelligence": {"type": "nonFixedVoip", "carrier_name": "Google (Grand Central)",
                                       "error_code": None}})
    monkeypatch.setattr(httpx, "get", fake_get)
    a = lookup.TwilioLookup("ACx", "tok").fetch("+17345550312")
    assert (a.line_type, a.country, a.carrier) == ("nonFixedVoip", "US", "Google (Grand Central)")
    assert seen["url"] == "https://lookups.twilio.com/v2/PhoneNumbers/%2B17345550312"
    assert seen["params"] == {"Fields": "line_type_intelligence"} and seen["auth"] == ("ACx", "tok")


@pytest.mark.parametrize("outcome", [
    httpx.Response(500, text="oops"),
    httpx.Response(401, json={"code": 20003, "message": "Authenticate"}),
    httpx.Response(200, text="not json"),
    httpx.ConnectError("no route"),
])
def test_the_twilio_client_gives_no_answer_on_any_failure(monkeypatch, outcome):
    def fake_get(*a, **kw):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    monkeypatch.setattr(httpx, "get", fake_get)
    assert lookup.TwilioLookup("ACx", "tok").fetch("+17345550313") is None


def test_a_lookup_with_no_line_type_is_unknown(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, json={
        "country_code": "US", "line_type_intelligence": {"type": None, "error_code": 60600}}))
    a = lookup.TwilioLookup("ACx", "tok").fetch("+17345550314")
    assert a.line_type is None and a.country == "US"


# --------------------------------------------------------------------------- #
# US numbers only on /join
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("number, ok", [
    ("(734) 555-0101", True),
    ("+1 212 555 0142", True),
    ("1-787-555-0142", True),           # Puerto Rico is the US
    ("(416) 555-0142", False),          # Toronto
    ("+1 604 555 0142", False),         # Vancouver
    ("876-555-0142", False),            # Jamaica
    ("+1 809 555 0142", False),         # Dominican Republic
    ("+44 20 7946 0958", False),        # London
    ("+52 55 1234 5678", False),        # Mexico City
    ("(134) 555-0142", False),          # no area code starts with 1
    ("(734) 155-0142", False),          # nor an exchange
    ("(911) 555-0142", False),
    ("555-0142", False),
    ("", False),
])
def test_us_number(number, ok):
    assert lookup.us_number(number) is ok


@pytest.mark.parametrize("number", ["+44 20 7946 0958", "(416) 555-0142", "876-555-0142"])
def test_join_refuses_a_number_outside_the_us_before_texting_it(client, stripe, number):  # noqa: F811
    _, phones = stripe
    db = SessionLocal()
    try:
        before = db.query(Signup).count()
    finally:
        db.close()
    r = client.post("/api/signup/start", json={"name": "Lee Tran", "phone": number, "per_week": 2})
    assert r.status_code == 422, r.text
    assert "US" in r.json()["detail"] and "cell" in r.json()["detail"]
    assert phones.sent == [], "nothing was texted"
    db = SessionLocal()
    try:
        assert db.query(Signup).count() == before, "nothing was stored"
    finally:
        db.close()


def test_join_still_texts_a_us_number(client, stripe):  # noqa: F811
    _, phones = stripe
    phone = fresh_phone()
    r = client.post("/api/signup/start", json={"name": "Lee Tran", "phone": phone, "per_week": 2})
    assert r.status_code == 200, r.text
    assert len(phones.sent) == 1
