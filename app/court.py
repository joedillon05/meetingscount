"""
What a court pays for ActionsCount+, through Stripe.

Participants a county enrols never see a price: the court pays. The plan is
one recurring Stripe price per enrolled participant per month
(MC_STRIPE_COURT_PRICE_ID), so the court's bill is that price times the
participants it has on the system. A county admin sets it up on the Court
page in the staff dashboard, one of two ways:

- **Pay now**, on Stripe's hosted checkout: a card, or a bank account if the
  Stripe dashboard has ACH turned on. Charged automatically each month.
- **Send us invoices**, which most courts' finance offices need: a
  subscription billed by emailed invoice, net 30, which the court pays from
  Stripe's invoice page by card, bank transfer, or however Stripe offers.

Either way Stripe holds the card or bank details and the invoices; this file
keeps a copy of the status on `CourtAccount`, hands out links to Stripe's
pages, and keeps the participant count Stripe bills for in step with the
court's roster when an admin asks it to. The Stripe client, webhook signature
check and the self-serve subscription helpers are shared with app/billing.py.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import billing
from .billing import StripeError, _id, period_end
from .config import settings
from .models import County, CourtAccount, Participant, User

log = logging.getLogger("meetingscount.court")

INVOICE_DAYS = 30           # net terms for a court billed by invoice
LIVE = ("active", "trialing", "past_due")


def configured() -> bool:
    return settings.court_billing_configured


# --------------------------------------------------------------------------- #
# Who the court is paying for
# --------------------------------------------------------------------------- #

def billable_filter(county_id: int, now: datetime | None = None):
    """A participant the court pays for: enrolled here, account on, order not over."""
    now = now or datetime.now(timezone.utc)
    return (
        (Participant.county_id == county_id)
        & (User.active.is_(True))
        & ((Participant.ends_on.is_(None)) | (Participant.ends_on > now))
    )


def billable_count(db: Session, county_id: int, now: datetime | None = None) -> int:
    return db.scalar(
        select(func.count(Participant.id)).join(User, User.id == Participant.user_id)
        .where(billable_filter(county_id, now))) or 0


def is_billable(p: Participant, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return bool(p.user and p.user.active and (p.ends_on is None or p.ends_on > now))


# --------------------------------------------------------------------------- #
# The account
# --------------------------------------------------------------------------- #

def account_for(db: Session, county_id: int) -> CourtAccount:
    """This county's row, made on first use."""
    row = db.scalar(select(CourtAccount).where(CourtAccount.county_id == county_id))
    if row is None:
        row = CourtAccount(county_id=county_id,
                           status="not_set_up" if configured() else "demo",
                           price_id=settings.STRIPE_COURT_PRICE_ID or None)
        db.add(row)
        db.flush()
    elif not configured() and row.status == "not_set_up":
        row.status = "demo"
    elif configured() and row.status == "demo":
        row.status = "not_set_up"
    return row


def price_info() -> dict | None:
    """The per-participant price, in words, from Stripe. Cached for an hour."""
    if not configured():
        return None
    cache = _price_cache
    if cache["for"] == settings.STRIPE_COURT_PRICE_ID and time.time() - cache["fetched"] < 3600:
        return cache["info"]
    try:
        info = billing.price_words(billing.get_client().get(f"/v1/prices/{settings.STRIPE_COURT_PRICE_ID}"))
    except StripeError as exc:
        log.warning("could not read the court price from Stripe: %s", exc)
        info = None
    cache.update(info=info, fetched=time.time())
    cache["for"] = settings.STRIPE_COURT_PRICE_ID
    return info


_price_cache: dict = {"info": None, "fetched": 0.0, "for": None}


def status_words(row: CourtAccount) -> str:
    # No dates here: the page shows the next bill in the county's own time
    # zone beside this, and a date written on the server would be in UTC.
    return {
        "demo": "Payments are not switched on here. Nothing is owed.",
        "not_set_up": "Not set up yet. Choose how the court would like to pay.",
        "trialing": "Free trial.",
        "active": ("Paid up to the end of this period. It will not renew." if row.cancel_at_period_end
                   else "Active. Each bill is for the participants enrolled."),
        "past_due": "The last payment has not come in. Pay the open invoice below to keep things running.",
        "canceled": "Canceled. Set up payment again to resume.",
        "unpaid": "Payments stopped. Pay the open invoice, or set up payment again.",
        "incomplete": "The first payment did not finish.",
        "incomplete_expired": "The first payment did not finish. Set up payment again.",
        "paused": "Paused.",
    }.get(row.status, row.status)


def account_out(db: Session, row: CourtAccount, billable: int, *, manage: bool = True) -> dict:
    price = price_info()
    amount = price.get("amount") if price else None
    on = configured()
    return {
        "status": row.status,
        "words": (status_words(row) if manage or row.status != "not_set_up"
                  else "Not set up yet."),
        "payments": on,
        "live": row.live,
        "billing_email": row.billing_email,
        "seats": row.seats,
        "billable": billable,
        "seats_behind": on and row.live and row.seats != billable,
        "can_change": manage,
        "price": price,
        "estimate_cents": amount * billable if amount is not None else None,
        "current_period_end": row.current_period_end.isoformat() if row.current_period_end else None,
        "cancel_at_period_end": row.cancel_at_period_end,
        "can_set_up": manage and on and not row.live,
        "can_manage": manage and on and bool(row.stripe_customer_id),
    }


# --------------------------------------------------------------------------- #
# Stripe calls
# --------------------------------------------------------------------------- #

def customer_id(db: Session, row: CourtAccount, county: County, email: str | None) -> str:
    """The Stripe customer for this court, made the first time it is needed."""
    if email:
        row.billing_email = email
    if row.stripe_customer_id:
        if email:
            billing.get_client().post(f"/v1/customers/{row.stripe_customer_id}", {"email": email})
        return row.stripe_customer_id
    data = {"name": f"{county.name} court", "metadata[county_id]": str(county.id)}
    if row.billing_email:
        data["email"] = row.billing_email
    c = billing.get_client().post("/v1/customers", data, idempotency_key=f"court-customer-{county.id}")
    row.stripe_customer_id = c["id"]
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return c["id"]


def _require_new(row: CourtAccount) -> None:
    if not configured():
        raise HTTPException(409, "Payment is not set up on this server yet.")
    if row.live:
        raise HTTPException(409, "The court already pays for ActionsCount+. Use Manage billing to change it.")


def checkout_url(db: Session, row: CourtAccount, county: County, base_url: str,
                 email: str | None, seats: int) -> str:
    """Stripe's hosted page: the court pays by card or bank, charged each month."""
    _require_new(row)
    data = {
        "mode": "subscription",
        "customer": customer_id(db, row, county, email),
        "line_items[0][price]": settings.STRIPE_COURT_PRICE_ID,
        "line_items[0][quantity]": str(max(seats, 1)),
        "client_reference_id": f"county-{county.id}",
        "subscription_data[metadata][county_id]": str(county.id),
        "success_url": f"{base_url}/officer?court_session={{CHECKOUT_SESSION_ID}}&court_county={county.id}#court",
        "cancel_url": f"{base_url}/officer?court_county={county.id}#court",
    }
    s = billing.get_client().post("/v1/checkout/sessions", data)
    return s["url"]


def start_invoicing(db: Session, row: CourtAccount, county: County, email: str, seats: int) -> CourtAccount:
    """
    A subscription billed by emailed invoice, net 30: Stripe sends the first
    invoice to `email` now and one a month after. The court pays from the
    invoice's own page, which the Court page also links to.
    """
    _require_new(row)
    if not email:
        raise HTTPException(422, "Give the email address the invoices should go to.")
    sub = billing.get_client().post("/v1/subscriptions", {
        "customer": customer_id(db, row, county, email),
        "items[0][price]": settings.STRIPE_COURT_PRICE_ID,
        "items[0][quantity]": str(max(seats, 1)),
        "collection_method": "send_invoice",
        "days_until_due": str(INVOICE_DAYS),
        "metadata[county_id]": str(county.id),
    }, idempotency_key=f"court-invoicing-{county.id}-{row.stripe_subscription_id or 'first'}-{seats}")
    apply_subscription(db, row, sub)
    return row


def portal_url(row: CourtAccount, base_url: str) -> str:
    # Back to this court's page, also for a superuser who opened another county's.
    """Stripe's billing portal: the card or bank account, past invoices, cancelling."""
    if not configured():
        raise HTTPException(409, "Payment is not set up on this server yet.")
    if not row.stripe_customer_id:
        raise HTTPException(409, "There is no billing account for the court yet.")
    s = billing.get_client().post("/v1/billing_portal/sessions",
                                  {"customer": row.stripe_customer_id,
                                   "return_url": f"{base_url}/officer?court_county={row.county_id}#court"})
    return s["url"]


def sync_checkout(db: Session, row: CourtAccount, session_id: str) -> CourtAccount:
    """Back from checkout: record the subscription now, before the webhook arrives."""
    if not configured():
        raise HTTPException(409, "Payment is not set up on this server yet.")
    s = billing.get_client().get(f"/v1/checkout/sessions/{session_id}", {"expand[]": "subscription"})
    if not row.stripe_customer_id or _id(s.get("customer")) != row.stripe_customer_id:
        raise HTTPException(403, "That checkout does not belong to this court.")
    sub = s.get("subscription")
    if isinstance(sub, str):
        sub = billing.get_client().get(f"/v1/subscriptions/{sub}")
    if isinstance(sub, dict):
        apply_subscription(db, row, sub)
    return row


def update_seats(db: Session, row: CourtAccount, seats: int) -> CourtAccount:
    """
    Bill for `seats` participants from now on. Stripe prorates the difference
    onto the next bill, so adding someone mid-month costs part of a month.
    """
    if not configured():
        raise HTTPException(409, "Payment is not set up on this server yet.")
    if not row.live or not row.stripe_subscription_id:
        raise HTTPException(409, "The court is not paying yet. Set up payment first.")
    seats = max(seats, 1)
    sub = billing.get_client().get(f"/v1/subscriptions/{row.stripe_subscription_id}")
    items = (sub.get("items") or {}).get("data") or []
    if not items or not items[0].get("id"):
        raise HTTPException(502, "Stripe did not say what the court's plan is billing for.")
    sub = billing.get_client().post(f"/v1/subscriptions/{row.stripe_subscription_id}", {
        "items[0][id]": items[0]["id"],
        "items[0][quantity]": str(seats),
        "proration_behavior": "create_prorations",
    })
    apply_subscription(db, row, sub)
    return row


def invoices(row: CourtAccount, limit: int = 12) -> list[dict]:
    """The court's recent invoices from Stripe, newest first, with a link to pay any that are open."""
    if not configured() or not row.stripe_customer_id:
        return []
    found = billing.get_client().get("/v1/invoices", {"customer": row.stripe_customer_id,
                                                      "limit": str(limit)})
    out = []
    for inv in found.get("data") or []:
        if inv.get("status") == "draft":
            continue
        out.append({
            "id": inv.get("id"), "number": inv.get("number"), "status": inv.get("status"),
            "amount_due": inv.get("amount_due"), "amount_paid": inv.get("amount_paid"),
            "amount_remaining": inv.get("amount_remaining"),
            "currency": inv.get("currency") or "usd",
            "created": _when(inv.get("created")), "due_date": _when(inv.get("due_date")),
            "period_start": _when(inv.get("period_start")), "period_end": _when(inv.get("period_end")),
            "pay_url": inv.get("hosted_invoice_url") if inv.get("status") == "open" else None,
            "view_url": inv.get("hosted_invoice_url"),
            "pdf_url": inv.get("invoice_pdf"),
        })
    return out


def _when(ts) -> str | None:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat() if ts else None


def apply_subscription(db: Session, row: CourtAccount, sub: dict, *, event_id: str | None = None) -> None:
    """Copy what matters from a Stripe subscription onto the court's row, and commit."""
    row.stripe_subscription_id = sub.get("id") or row.stripe_subscription_id
    row.status = (sub.get("status") or row.status)[:24]
    row.cancel_at_period_end = bool(sub.get("cancel_at_period_end"))
    items = (sub.get("items") or {}).get("data") or []
    if items:
        row.price_id = _id(items[0].get("price")) or row.price_id
        if items[0].get("quantity") is not None:
            row.seats = int(items[0]["quantity"])
    row.current_period_end = period_end(sub) or row.current_period_end
    if event_id:
        row.last_event_id = event_id
    row.updated_at = datetime.now(timezone.utc)
    db.commit()


# --------------------------------------------------------------------------- #
# Webhooks: billing.handle_event passes on anything that is not a person's
# --------------------------------------------------------------------------- #

def row_by_customer(db: Session, customer: str | None) -> CourtAccount | None:
    if not customer:
        return None
    return db.scalar(select(CourtAccount).where(CourtAccount.stripe_customer_id == customer))


def handle_event(db: Session, event: dict) -> str | None:
    """A Stripe event for a court, or None if it is not one."""
    kind, event_id = event.get("type", ""), event.get("id")
    obj = (event.get("data") or {}).get("object") or {}
    row = row_by_customer(db, _id(obj.get("customer")))
    if row is None:
        return None
    if row.last_event_id == event_id:
        return "already handled"

    if kind == "checkout.session.completed":
        sub_id = _id(obj.get("subscription"))
        if obj.get("mode") != "subscription" or not sub_id:
            return "ignored: not a subscription checkout"
        apply_subscription(db, row, _latest(sub_id, {"id": sub_id, "status": "active"}), event_id=event_id)
        return f"court subscription {row.status} for county {row.county_id}"

    if kind in billing.SUBSCRIPTION_EVENTS:
        fallback = dict(obj)
        if kind == "customer.subscription.deleted":
            fallback["status"] = "canceled"
        apply_subscription(db, row, _latest(obj.get("id"), fallback), event_id=event_id)
        return f"court subscription {row.status} for county {row.county_id}"

    if kind.startswith("invoice."):
        return f"court invoice {kind[8:]} for county {row.county_id}"
    return "ignored"


def _latest(sub_id: str | None, fallback: dict) -> dict:
    if not sub_id:
        return fallback
    try:
        return billing.get_client().get(f"/v1/subscriptions/{sub_id}")
    except StripeError as exc:
        log.warning("could not read court subscription %s from Stripe, using the event: %s", sub_id, exc)
        return fallback
