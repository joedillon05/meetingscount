"""
The Court page: a county's participants, and the court paying for them.

No real call to Stripe is made. The fake from the signup tests stands in,
taught the few more calls a court's plan needs: a quantity on checkout, a
subscription billed by invoice, changing the quantity, and listing invoices.
"""
import secrets
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app import billing, court
from app.config import settings
from app.db import SessionLocal
from app.models import AuditLog, County, CourtAccount, Participant, Role, User

from .conftest import as_
from .test_signup import WEBHOOK, FakeStripe, event, post_webhook

PRICE = "price_court"


class CourtStripe(FakeStripe):
    def __init__(self):
        super().__init__()
        self.prices[PRICE] = 900
        self.invoices = []

    def _sub(self, customer, quantity, status="active", **extra):
        sub_id = "sub_" + secrets.token_hex(4)
        self.subscriptions[sub_id] = {
            "id": sub_id, "object": "subscription", "customer": customer, "status": status,
            "cancel_at_period_end": False, "created": int(time.time()),
            "items": {"data": [{"id": "si_" + secrets.token_hex(4), "price": {"id": PRICE},
                                "quantity": quantity,
                                "current_period_end": int(time.time()) + 30 * 86400}]}, **extra}
        return self.subscriptions[sub_id]

    def post(self, path, data, *, idempotency_key=None):
        if path == "/v1/checkout/sessions":
            s = super().post(path, data, idempotency_key=idempotency_key)
            s["quantity"] = int(data["line_items[0][quantity]"])
            s["metadata"] = data.get("subscription_data[metadata][county_id]")
            return s
        if path == "/v1/subscriptions":
            self.calls.append(("POST", path, data))
            sub = self._sub(data["customer"], int(data["items[0][quantity]"]),
                            collection_method=data.get("collection_method"),
                            days_until_due=data.get("days_until_due"))
            self.invoice(data["customer"], 900 * int(data["items[0][quantity]"]))
            return sub
        if path.startswith("/v1/subscriptions/") and "items[0][quantity]" in data:
            self.calls.append(("POST", path, data))
            sub = self.subscriptions[path.rsplit("/", 1)[1]]
            item = sub["items"]["data"][0]
            assert data["items[0][id]"] == item["id"]
            item["quantity"] = int(data["items[0][quantity]"])
            return sub
        return super().post(path, data, idempotency_key=idempotency_key)

    def get(self, path, params=None):
        if path == "/v1/invoices":
            self.calls.append(("GET", path, params))
            return {"data": [i for i in reversed(self.invoices) if i["customer"] == params["customer"]]}
        return super().get(path, params)

    def pay_court(self, session_id):
        """What happens on Stripe's checkout page: the court pays, the plan starts."""
        s = self.sessions[session_id]
        sub = self._sub(s["customer"], s["quantity"])
        s["subscription"], s["status"] = sub["id"], "complete"
        self.invoice(s["customer"], 900 * s["quantity"], status="paid")
        return sub["id"]

    def invoice(self, customer, amount, status="open"):
        iid = "in_" + secrets.token_hex(4)
        self.invoices.append({
            "id": iid, "customer": customer, "number": f"AC-{len(self.invoices) + 1:04d}",
            "status": status, "amount_due": amount, "amount_paid": amount if status == "paid" else 0,
            "amount_remaining": 0 if status == "paid" else amount, "currency": "usd",
            "created": int(time.time()), "due_date": int(time.time()) + 30 * 86400,
            "hosted_invoice_url": f"https://invoice.stripe.com/i/{iid}",
            "invoice_pdf": f"https://pay.stripe.com/invoice/{iid}/pdf"})


@pytest.fixture(autouse=True)
def no_court_accounts():
    def wipe():
        db = SessionLocal()
        db.execute(delete(CourtAccount))
        db.commit()
        db.close()
    wipe()
    court._price_cache.update(info=None, fetched=0.0)
    court._price_cache["for"] = None
    yield
    wipe()


@pytest.fixture
def stripe(monkeypatch):
    fake = CourtStripe()
    monkeypatch.setattr(settings, "PAYMENTS", True)
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(settings, "STRIPE_COURT_PRICE_ID", PRICE)
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", WEBHOOK)
    monkeypatch.setattr(settings, "PUBLIC_URL", "https://app.example")
    monkeypatch.setattr(billing, "client", fake)
    yield fake
    monkeypatch.setattr(billing, "client", None)


def _county_of(uid):
    db = SessionLocal()
    try:
        return db.get(User, uid).county_id
    finally:
        db.close()


def _billable(county_id):
    db = SessionLocal()
    try:
        return court.billable_count(db, county_id)
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Seeing the participants
# --------------------------------------------------------------------------- #

def test_officers_do_not_get_the_court_page(client, ids):
    assert client.get("/api/court", headers=as_(ids["officer"])).status_code == 403
    assert client.post("/api/court/billing/checkout", headers=as_(ids["officer"])).status_code == 403


def test_an_admin_sees_every_participant_in_the_county_and_nobody_elses(client, ids):
    r = client.get("/api/court", headers=as_(ids["admin"]))
    assert r.status_code == 200, r.text
    d = r.json()
    cid = _county_of(ids["admin"])
    db = SessionLocal()
    mine = {p.id for p in db.scalars(select(Participant).where(Participant.county_id == cid))}
    db.close()
    assert {p["participant_id"] for p in d["participants"]} == mine
    t = d["totals"]
    assert t["enrolled"] == len(mine) and t["active"] + t["ended"] == t["enrolled"]
    assert t["met"] + t["short"] + t["pending"] + t["none"] == t["active"]
    assert t["active"] == _billable(cid)
    # Outcomes, never coordinates.
    assert "lat" not in r.text and "accuracy_m" not in r.text
    db = SessionLocal()
    assert db.scalar(select(AuditLog).where(AuditLog.action == "view_court",
                                            AuditLog.actor_id == ids["admin"]))
    db.close()


def test_an_admin_cannot_open_another_county(client, ids):
    db = SessionLocal()
    other = County(name="Elsewhere", state="MI")
    db.add(other)
    db.commit()
    oid = other.id
    db.close()
    assert client.get(f"/api/court?county_id={oid}", headers=as_(ids["admin"])).status_code == 404


def test_someone_whose_order_has_ended_is_listed_but_not_billed(client, ids):
    cid = _county_of(ids["admin"])
    before = _billable(cid)
    db = SessionLocal()
    p = db.scalars(select(Participant).where(Participant.county_id == cid)).first()
    pid, was = p.id, p.ends_on
    p.ends_on = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    db.close()
    try:
        d = client.get("/api/court", headers=as_(ids["admin"])).json()
        row = next(x for x in d["participants"] if x["participant_id"] == pid)
        assert row["billable"] is False and row["state"] == "ended"
        assert d["totals"]["active"] == before - 1 == d["billing"]["billable"]
    finally:
        db = SessionLocal()
        db.get(Participant, pid).ends_on = was
        db.commit()
        db.close()


def test_without_stripe_there_is_nothing_to_pay(client, ids, monkeypatch):
    monkeypatch.setattr(settings, "STRIPE_COURT_PRICE_ID", "")
    b = client.get("/api/court/billing", headers=as_(ids["admin"])).json()
    assert b["billing"]["status"] == "demo" and b["billing"]["payments"] is False
    assert b["billing"]["can_set_up"] is False and b["invoices"] == []
    r = client.post("/api/court/billing/checkout", json={}, headers=as_(ids["admin"]))
    assert r.status_code == 409


# --------------------------------------------------------------------------- #
# Paying
# --------------------------------------------------------------------------- #

def test_a_court_pays_on_checkout_for_the_participants_it_has(client, ids, stripe):
    cid, admin = _county_of(ids["admin"]), as_(ids["admin"])
    b = client.get("/api/court/billing", headers=admin).json()["billing"]
    assert b["status"] == "not_set_up" and b["can_set_up"]
    assert b["estimate_cents"] == 900 * _billable(cid)

    r = client.post("/api/court/billing/checkout", json={"billing_email": "Finance@County.gov"},
                    headers=admin)
    assert r.status_code == 200, r.text
    sid = r.json()["url"].rsplit("/", 1)[1]
    s = stripe.sessions[sid]
    assert s["quantity"] == _billable(cid) and s["metadata"] == str(cid)
    assert s["success_url"].startswith("https://app.example/officer?court_session=")
    # Back from Stripe to this same court, also for a superuser who opened another county's.
    assert s["success_url"].endswith(f"&court_county={cid}#court")
    assert s["cancel_url"] == f"https://app.example/officer?court_county={cid}#court"
    cust = stripe.customers[s["customer"]]
    assert cust["email"] == "finance@county.gov" and cust["metadata[county_id]"] == str(cid)

    stripe.pay_court(sid)
    r = client.post("/api/court/billing/sync", json={"session_id": sid}, headers=admin)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["billing"]["status"] == "active" and d["billing"]["seats"] == _billable(cid)
    assert d["billing"]["can_set_up"] is False and d["billing"]["can_manage"] is True
    assert [i["status"] for i in d["invoices"]] == ["paid"] and d["invoices"][0]["pay_url"] is None

    # Paying twice is refused; the portal is where changes go.
    assert client.post("/api/court/billing/checkout", json={}, headers=admin).status_code == 409
    r = client.post("/api/court/billing/portal", headers=admin)
    assert r.status_code == 200 and r.json()["url"].startswith("https://billing.stripe.com/")
    assert stripe.calls[-1][2]["return_url"] == f"https://app.example/officer?court_county={cid}#court"


def test_a_court_can_be_billed_by_invoice_and_pay_it_from_the_page(client, ids, stripe):
    cid, admin = _county_of(ids["admin"]), as_(ids["admin"])
    r = client.post("/api/court/billing/invoice", json={}, headers=admin)
    assert r.status_code == 422
    r = client.post("/api/court/billing/invoice", json={"billing_email": "not an email"}, headers=admin)
    assert r.status_code == 422

    r = client.post("/api/court/billing/invoice", json={"billing_email": "ap@county.gov"}, headers=admin)
    assert r.status_code == 200, r.text
    _, _, sent = next(c for c in stripe.calls if c[:2] == ("POST", "/v1/subscriptions"))
    assert sent["collection_method"] == "send_invoice" and sent["days_until_due"] == "30"
    assert sent["items[0][quantity]"] == str(_billable(cid)) and sent["metadata[county_id]"] == str(cid)
    d = r.json()
    assert d["billing"]["status"] == "active" and d["billing"]["billing_email"] == "ap@county.gov"
    open_ = d["invoices"][0]
    assert open_["status"] == "open" and open_["amount_remaining"] == 900 * _billable(cid)
    assert open_["pay_url"].startswith("https://invoice.stripe.com/")


def test_the_bill_follows_the_roster_when_asked(client, ids, stripe):
    cid, admin = _county_of(ids["admin"]), as_(ids["admin"])
    client.post("/api/court/billing/invoice", json={"billing_email": "ap@county.gov"}, headers=admin)
    db = SessionLocal()
    p = db.scalars(select(Participant).where(Participant.county_id == cid)).first()
    pid, user_id = p.id, p.user_id
    db.get(User, user_id).active = False
    db.commit()
    db.close()
    try:
        b = client.get("/api/court/billing", headers=admin).json()["billing"]
        assert b["seats_behind"] and b["billable"] == b["seats"] - 1
        r = client.post("/api/court/billing/seats", headers=admin)
        assert r.status_code == 200, r.text
        b = r.json()["billing"]
        assert b["seats"] == b["billable"] and not b["seats_behind"]
        _, _, sent = [c for c in stripe.calls if c[0] == "POST" and c[1].startswith("/v1/subscriptions/")][-1]
        assert sent["proration_behavior"] == "create_prorations"
    finally:
        db = SessionLocal()
        db.get(User, user_id).active = True
        db.commit()
        db.close()


def test_a_checkout_that_is_not_the_courts_is_refused(client, ids, stripe):
    admin = as_(ids["admin"])
    client.post("/api/court/billing/checkout", json={}, headers=admin)
    stranger = stripe.post("/v1/customers", {"name": "Someone else"})
    sid = stripe.post("/v1/checkout/sessions", {
        "mode": "subscription", "customer": stranger["id"], "line_items[0][quantity]": "1",
        "success_url": "x", "cancel_url": "x"})["id"]
    stripe.pay_court(sid)
    assert client.post("/api/court/billing/sync", json={"session_id": sid}, headers=admin).status_code == 403


def test_stripe_webhooks_keep_the_courts_standing_current(client, ids, stripe):
    cid, admin = _county_of(ids["admin"]), as_(ids["admin"])
    r = client.post("/api/court/billing/checkout", json={}, headers=admin)
    sid = r.json()["url"].rsplit("/", 1)[1]
    sub_id = stripe.pay_court(sid)
    ev = event("checkout.session.completed", dict(stripe.sessions[sid], subscription=sub_id))
    r = post_webhook(client, ev)
    assert r.status_code == 200 and r.json()["did"].startswith("court subscription active")

    stripe.move(sub_id, "past_due")
    r = post_webhook(client, event("customer.subscription.updated", stripe.subscriptions[sub_id]))
    assert r.json()["did"] == f"court subscription past_due for county {cid}"
    b = client.get("/api/court/billing", headers=admin).json()["billing"]
    assert b["status"] == "past_due" and "has not come in" in b["words"]

    stripe.move(sub_id, "canceled")
    post_webhook(client, event("customer.subscription.deleted", stripe.subscriptions[sub_id]))
    b = client.get("/api/court/billing", headers=admin).json()["billing"]
    assert b["status"] == "canceled" and b["can_set_up"] is True

    db = SessionLocal()
    row = db.scalars(select(AuditLog).where(AuditLog.action == "billing_event")
                     .order_by(AuditLog.id.desc())).first()
    assert row.county_id == cid
    db.close()


def test_a_superuser_names_the_county(client, ids):
    db = SessionLocal()
    su = db.scalar(select(User).where(User.role == Role.superuser))
    if su is None:
        su = User(name="Support", role=Role.superuser, county_id=None)
        db.add(su)
        db.commit()
    sid = su.id
    db.close()
    cid = _county_of(ids["admin"])
    if _county_of(sid) is None:
        assert client.get("/api/court", headers=as_(sid)).status_code == 404
    r = client.get(f"/api/court?county_id={cid}", headers=as_(sid))
    assert r.status_code == 200 and r.json()["county"]["id"] == cid


# --------------------------------------------------------------------------- #
# Judges and clerks
# --------------------------------------------------------------------------- #

def _judge(client):
    return next(u["id"] for u in client.get("/api/users").json() if u["role"] == "court")


def test_a_judge_sees_the_court_page_and_the_bill_but_not_the_files(client, ids, stripe):
    judge = as_(_judge(client))
    r = client.get("/api/court", headers=judge)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["participants"] and d["can_open_records"] is False
    b = client.get("/api/court/billing", headers=judge).json()["billing"]
    assert b["status"] == "not_set_up" and b["can_set_up"] is False and b["can_change"] is False
    for path in ("/api/caseload", "/api/stats", "/api/reviews/queue", "/api/staff", "/api/audit",
                 f"/api/participants/{d['participants'][0]['participant_id']}"):
        assert client.get(path, headers=judge).status_code == 403, path
    pid = d["participants"][0]["participant_id"]
    assert client.post(f"/api/auth/participants/{pid}/access-code", headers=judge).status_code == 403


def test_only_the_admin_sets_up_or_changes_how_the_court_pays(client, ids, stripe):
    judge = as_(_judge(client))
    for path in ("/api/court/billing/checkout", "/api/court/billing/portal", "/api/court/billing/seats"):
        assert client.post(path, json={}, headers=judge).status_code == 403, path
    assert client.post("/api/court/billing/invoice", json={"billing_email": "ap@county.gov"},
                       headers=judge).status_code == 403
    # Once the admin has set it up, the judge sees the open invoice and its Pay link.
    client.post("/api/court/billing/invoice", json={"billing_email": "ap@county.gov"},
                headers=as_(ids["admin"]))
    d = client.get("/api/court/billing", headers=judge).json()
    assert d["billing"]["live"] and d["billing"]["can_manage"] is False
    assert d["invoices"][0]["pay_url"].startswith("https://invoice.stripe.com/")


def test_an_admin_gives_a_clerk_a_login(client, ids):
    admin = as_(ids["admin"])
    r = client.post("/api/staff", json={"name": "Clerk Moss", "email": "moss@example.gov",
                                        "role": "court"}, headers=admin)
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["role"] == "court" and made["first_password"]
    staff = client.get("/api/staff", headers=admin).json()
    assert any(u["id"] == made["id"] and u["role"] == "court" for u in staff)
    # They sign in like other staff and choose their own password.
    r = client.post("/api/auth/login", json={"email": "moss@example.gov", "password": made["first_password"]})
    assert r.status_code == 200, r.text
    assert client.get("/api/me").json()["must_change_password"] is True
    client.cookies.clear()
    assert client.patch(f"/api/staff/{made['id']}", json={"active": False}, headers=admin).status_code == 200


def _superuser():
    db = SessionLocal()
    su = db.scalar(select(User).where(User.role == Role.superuser))
    if su is None:
        su = User(name="Support", role=Role.superuser, county_id=None)
        db.add(su)
        db.commit()
    sid = su.id
    db.close()
    return sid


def test_a_superuser_gets_every_court_to_pick_from_but_not_the_self_pay_county(client, ids):
    db = SessionLocal()
    extra = County(name="Zeta County Test Court", state="MI", timezone="America/Detroit")
    db.add(extra)
    db.commit()
    extra_id = extra.id
    self_pay = db.scalar(select(County).where(County.self_serve.is_(True)))
    self_pay_id = self_pay.id if self_pay else None
    db.close()
    try:
        r = client.get("/api/court/counties", headers=as_(_superuser()))
        assert r.status_code == 200
        got = [c["id"] for c in r.json()["counties"]]
        assert extra_id in got and _county_of(ids["admin"]) in got
        assert self_pay_id not in got
        assert r.json()["default"] in got
        # and each one opens
        assert client.get(f"/api/court?county_id={extra_id}",
                          headers=as_(_superuser())).json()["county"]["id"] == extra_id
    finally:
        db = SessionLocal()
        db.execute(delete(CourtAccount).where(CourtAccount.county_id == extra_id))
        db.execute(delete(County).where(County.id == extra_id))
        db.commit()
        db.close()


def test_an_admin_and_a_judge_only_ever_see_their_own_court(client, ids):
    cid = _county_of(ids["admin"])
    judge = next(u["id"] for u in client.get("/api/users").json()
                 if u["role"] == "court" and "Alvarez" in u["name"])
    for who in (ids["admin"], judge):
        r = client.get("/api/court/counties", headers=as_(who))
        assert r.status_code == 200, (who, r.text)
        r = r.json()
        assert [c["id"] for c in r["counties"]] == [cid] and r["default"] == cid


def test_officers_cannot_list_courts(client, ids):
    assert client.get("/api/court/counties", headers=as_(ids["officer"])).status_code == 403

