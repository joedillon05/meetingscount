"""
The Court page: one county's participants at a glance, and what the court
pays for ActionsCount+.

For county admins and for court users: judges and clerks, who sign in to
this page and nothing else. Officers have the caseload; this is the view the
bench and the person who signs off the bill need: everyone enrolled, where
each stands, how many the court is paying for, and the invoices with a way to
pay them. Setting up how the court pays, the billing portal and the billed
count are the county admin's; a court user sees the bill and can pay an open
invoice from its Stripe link. Every money screen is Stripe's: this router hands out links
to Stripe's pages and records what Stripe says (see app/court.py).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import compliance, court, mail
from ..auth import audit, require
from ..config import settings
from ..db import get_db
from ..models import CheckIn, County, Participant, Program, Role, User
from ..schemas import CheckoutSyncIn, CourtPayIn

router = APIRouter(prefix="/api/court", tags=["court"])

ADMIN = (Role.admin,)                 # require() lets a superuser through as well
COURT_PAGE = (Role.admin, Role.court)


def _county(db: Session, user: User, county_id: int | None) -> County:
    """The admin's own county. A superuser names one, or gets their own if they have one."""
    if user.role == Role.superuser:
        cid = county_id or user.county_id
    else:
        if county_id and county_id != user.county_id:
            raise HTTPException(404, "county not found")
        cid = user.county_id
    county = db.get(County, cid) if cid else None
    if county is None:
        raise HTTPException(404, "county not found")
    if county.self_serve:
        raise HTTPException(404, "The self-pay county has no court.")
    return county


def _manages(user: User) -> bool:
    """Whether this person sets up and changes how the court pays."""
    return user.role in (Role.admin, Role.superuser)


def _base(request: Request) -> str:
    return settings.PUBLIC_URL or str(request.base_url).rstrip("/")


def _email(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    if not mail.valid(raw):
        raise HTTPException(422, "That does not look like an email address.")
    return mail.normalize(raw)


@router.get("/counties")
def counties(db: Session = Depends(get_db), user: User = Depends(require(*COURT_PAGE))):
    """
    The courts this person can open on the Court page. A superuser picks any
    county with a court; everyone else has only their own.
    """
    q = select(County).where(County.self_serve.is_(False))
    if user.role != Role.superuser:
        q = q.where(County.id == user.county_id)
    rows = db.scalars(q.order_by(County.name)).all()
    return {"counties": [{"id": c.id, "name": c.name} for c in rows],
            "default": user.county_id if any(c.id == user.county_id for c in rows) else
            (rows[0].id if rows else None)}


@router.get("")
def overview(request: Request, county_id: int | None = None, db: Session = Depends(get_db),
             user: User = Depends(require(*COURT_PAGE))):
    """Everyone the court has enrolled, where each stands this period, and the bill."""
    county = _county(db, user, county_id)
    now = datetime.now(timezone.utc)

    participants = db.scalars(select(Participant).where(Participant.county_id == county.id)).all()
    programs = {p.id: p.name for p in db.scalars(select(Program).where(Program.county_id == county.id))}
    last_seen = dict(db.execute(
        select(CheckIn.user_id, func.max(CheckIn.checked_in_at))
        .where(CheckIn.county_id == county.id).group_by(CheckIn.user_id)).all())

    rows = []
    for p in participants:
        billable = court.is_billable(p, now)
        summary = (compliance.summarize(db, p, county.timezone, now) if billable
                   else {"overall": "none", "requirements": []})
        last = last_seen.get(p.user_id)
        rows.append({
            "participant_id": p.id, "name": p.user.name, "case_number": p.case_number,
            "program": programs.get(p.program_id), "officer": p.officer.name if p.officer else None,
            "enrolled_on": p.enrolled_on.isoformat() if p.enrolled_on else None,
            "ends_on": p.ends_on.isoformat() if p.ends_on else None,
            "billable": billable,
            "state": "active" if billable else ("ended" if p.user.active else "off"),
            "overall": summary["overall"], "requirements": summary["requirements"],
            "last_checkin_at": last.isoformat() if isinstance(last, datetime) else None,
        })
    rows.sort(key=lambda r: (not r["billable"], r["name"].lower()))

    active = [r for r in rows if r["billable"]]
    standing = Counter(r["overall"] for r in active)
    by_program = Counter(r["program"] or "No program" for r in active)

    account = court.account_for(db, county.id)
    db.commit()
    audit(db, user, "view_court", detail=f"{len(rows)} participants", request=request)
    return {
        "county": {"id": county.id, "name": county.name, "state": county.state},
        "totals": {
            "enrolled": len(rows), "active": len(active), "ended": len(rows) - len(active),
            "met": standing.get("met", 0), "short": standing.get("short", 0),
            "pending": standing.get("pending", 0), "none": standing.get("none", 0),
        },
        "programs": [{"name": k, "active": v} for k, v in sorted(by_program.items())],
        "participants": rows,
        "billing": court.account_out(db, account, len(active), manage=_manages(user)),
        # Officers' records are for staff; a court user sees the list, not the file.
        "can_open_records": user.role != Role.court,
    }


@router.get("/billing")
def billing_detail(county_id: int | None = None, db: Session = Depends(get_db),
                   user: User = Depends(require(*COURT_PAGE))):
    """The plan and the court's recent invoices, with a link to pay any that are open."""
    county = _county(db, user, county_id)
    row = court.account_for(db, county.id)
    db.commit()
    try:
        invoices = court.invoices(row)
        problem = None
    except court.StripeError as exc:
        invoices, problem = [], f"Stripe did not answer: {exc}"
    return {"billing": court.account_out(db, row, court.billable_count(db, county.id),
                                         manage=_manages(user)),
            "invoices": invoices, "problem": problem}


@router.post("/billing/checkout")
def checkout(request: Request, body: CourtPayIn | None = None, county_id: int | None = None,
             db: Session = Depends(get_db), user: User = Depends(require(*ADMIN))):
    """A link to Stripe's checkout: the court pays by card or bank account, each month."""
    county = _county(db, user, county_id)
    row = court.account_for(db, county.id)
    seats = court.billable_count(db, county.id)
    try:
        url = court.checkout_url(db, row, county, _base(request), _email(body.billing_email if body else None),
                                 seats)
    except court.StripeError as exc:
        raise HTTPException(502, f"Stripe did not open checkout: {exc}") from exc
    audit(db, user, "court_open_checkout", target_type="county", target_id=county.id,
          detail=f"{seats} participants", request=request)
    return {"url": url}


@router.post("/billing/invoice")
def invoice_me(body: CourtPayIn, request: Request, county_id: int | None = None,
               db: Session = Depends(get_db), user: User = Depends(require(*ADMIN))):
    """Bill the court by emailed invoice, net 30, instead of charging a card."""
    county = _county(db, user, county_id)
    row = court.account_for(db, county.id)
    seats = court.billable_count(db, county.id)
    email = _email(body.billing_email)
    if not email:
        raise HTTPException(422, "Give the email address the invoices should go to.")
    try:
        court.start_invoicing(db, row, county, email, seats)
    except court.StripeError as exc:
        raise HTTPException(502, f"Stripe did not set up invoicing: {exc}") from exc
    audit(db, user, "court_start_invoicing", target_type="county", target_id=county.id,
          detail=f"{seats} participants, invoices to {email}", request=request)
    return billing_detail(county.id, db, user)


@router.post("/billing/sync")
def sync(body: CheckoutSyncIn, request: Request, county_id: int | None = None,
         db: Session = Depends(get_db), user: User = Depends(require(*ADMIN))):
    """Back from checkout: record what Stripe says now rather than waiting for the webhook."""
    county = _county(db, user, county_id)
    row = court.account_for(db, county.id)
    try:
        court.sync_checkout(db, row, body.session_id.strip())
    except court.StripeError as exc:
        raise HTTPException(502, f"Could not confirm the payment with Stripe: {exc}") from exc
    audit(db, user, "court_checkout_returned", target_type="county", target_id=county.id,
          detail=row.status, request=request)
    return billing_detail(county.id, db, user)


@router.post("/billing/portal")
def portal(request: Request, county_id: int | None = None, db: Session = Depends(get_db),
           user: User = Depends(require(*ADMIN))):
    """Stripe's billing portal: change the card or bank account, download invoices, cancel."""
    county = _county(db, user, county_id)
    row = court.account_for(db, county.id)
    try:
        url = court.portal_url(row, _base(request))
    except court.StripeError as exc:
        raise HTTPException(502, f"Stripe did not open the billing portal: {exc}") from exc
    audit(db, user, "court_open_portal", target_type="county", target_id=county.id, request=request)
    return {"url": url}


@router.post("/billing/seats")
def seats(request: Request, county_id: int | None = None, db: Session = Depends(get_db),
          user: User = Depends(require(*ADMIN))):
    """Bill for the participants enrolled today. Stripe prorates the change onto the next bill."""
    county = _county(db, user, county_id)
    row = court.account_for(db, county.id)
    before, now = row.seats, court.billable_count(db, county.id)
    try:
        court.update_seats(db, row, now)
    except court.StripeError as exc:
        raise HTTPException(502, f"Stripe did not change the plan: {exc}") from exc
    audit(db, user, "court_update_seats", target_type="county", target_id=county.id,
          detail=f"{before} to {row.seats} participants", request=request)
    return billing_detail(county.id, db, user)
