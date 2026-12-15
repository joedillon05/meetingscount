"""Request and response shapes. Pydantic does the validation FastAPI documents."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from .models import (
    MeetingCategory, MeetingSource, RequirementPeriod, ReviewDecision, Role, TeamTaskStatus,
)


class MeetingIn(BaseModel):
    name: str
    category: MeetingCategory = MeetingCategory.public
    source: MeetingSource = MeetingSource.staff
    address: Optional[str] = None
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    starts_at: datetime
    duration_min: int = Field(default=60, ge=5, le=1440)
    radius_ft: float = Field(default=500, ge=50, le=5280)
    time_window_min: int = Field(default=60, ge=5, le=480)


class CheckInIn(BaseModel):
    meeting_id: int
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: Optional[float] = None
    # Demo/simulator only, ignored unless MC_DEMO is on. The server clock wins.
    at: Optional[datetime] = None
    # Simulator only: pretend the request came from this IP.
    sim_ip: Optional[str] = None


class CheckOutIn(BaseModel):
    lat: Optional[float] = None
    lng: Optional[float] = None


class RequirementIn(BaseModel):
    participant_id: int
    category: Optional[MeetingCategory] = None
    count_required: int = Field(default=3, ge=1, le=50)
    period: RequirementPeriod = RequirementPeriod.week
    starts_on: datetime
    ends_on: Optional[datetime] = None
    order_reference: Optional[str] = None


class ReviewIn(BaseModel):
    decision: ReviewDecision
    note: Optional[str] = Field(default=None, max_length=2000)


class BulkReviewIn(BaseModel):
    checkin_ids: list[int] = Field(min_length=1, max_length=200)
    decision: ReviewDecision
    note: Optional[str] = Field(default=None, max_length=2000)


class DisputeIn(BaseModel):
    message: str = Field(min_length=3, max_length=2000)


class ConfirmerIn(BaseModel):
    name: str = Field(max_length=120)
    phone: str = Field(max_length=32)
    relationship: str = Field(default="other", max_length=32)


class AskIn(BaseModel):
    """Ask a saved person by id, or a new one by name and number."""
    confirmer_id: Optional[int] = None
    name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    relationship: Optional[str] = Field(default=None, max_length=32)
    save: bool = True


class AreaIn(BaseModel):
    """A town from the directory, or a point to find the nearest town to."""
    label: Optional[str] = Field(default=None, max_length=80)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class ShareIn(BaseModel):
    """Who gets the log: a name, and a mobile number or an email address."""
    name: str = Field(max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)


class TestTextIn(BaseModel):
    to: str = Field(max_length=32)


class AnswerIn(BaseModel):
    answer: str = Field(pattern="^(yes|no)$")
    note: Optional[str] = Field(default=None, max_length=400)


class ParticipantIn(BaseModel):
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    program_id: Optional[int] = None
    officer_id: Optional[int] = None
    case_number: Optional[str] = None


class ParticipantPatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=32)
    case_number: Optional[str] = Field(default=None, max_length=64)
    program_id: Optional[int] = None
    officer_id: Optional[int] = None
    notes: Optional[str] = Field(default=None, max_length=4000)
    ends_on: Optional[datetime] = None
    active: Optional[bool] = None


class RequirementPatch(BaseModel):
    category: Optional[MeetingCategory] = None
    count_required: Optional[int] = Field(default=None, ge=1, le=50)
    period: Optional[RequirementPeriod] = None
    starts_on: Optional[datetime] = None
    ends_on: Optional[datetime] = None
    order_reference: Optional[str] = Field(default=None, max_length=120)


class StaffIn(BaseModel):
    name: str = Field(max_length=120)
    email: str = Field(max_length=200)
    role: Role = Role.officer


class StaffPatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    role: Optional[Role] = None
    active: Optional[bool] = None


class ConsentIn(BaseModel):
    version: str


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    code: Optional[str] = Field(default=None, max_length=10)      # authenticator app


class CodeRequestIn(BaseModel):
    phone: str = Field(max_length=32)


class CodeVerifyIn(BaseModel):
    phone: str = Field(max_length=32)
    code: str = Field(max_length=10)


class PasswordIn(BaseModel):
    current_password: Optional[str] = Field(default=None, max_length=200)
    new_password: str = Field(default="", max_length=200)


class TotpIn(BaseModel):
    code: str = Field(max_length=10)


class SignupStartIn(BaseModel):
    name: str = Field(max_length=120)
    phone: str = Field(max_length=32)
    email: Optional[str] = Field(default=None, max_length=200)
    per_week: int = Field(default=3, ge=1, le=14)       # what the order says
    starts_on: Optional[datetime] = None
    ends_on: Optional[datetime] = None                  # when probation ends, if they know


class SignupVerifyIn(BaseModel):
    phone: str = Field(max_length=32)
    code: str = Field(max_length=10)


class CheckoutIn(BaseModel):
    code: Optional[str] = Field(default=None, max_length=40)      # a Stripe promotion code


class CheckoutSyncIn(BaseModel):
    session_id: str = Field(max_length=120)


class CourtPayIn(BaseModel):
    """How a court starts paying: where its invoices and receipts go."""
    billing_email: Optional[str] = Field(default=None, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    role: Role
    county_id: Optional[int] = None
    email: Optional[str] = None


def checkin_out(c: Any, meeting: Any = None, *, include_pin: bool = False) -> dict:
    """
    Serialize a check-in. `include_pin` is False by default: coordinates are
    only sent to staff who are reviewing that specific check-in, and to the
    participant themselves. Principle 3 in the plan.
    """
    d = {
        "id": c.id, "meeting_id": c.meeting_id, "user_id": c.user_id,
        "checked_in_at": c.checked_in_at.isoformat(),
        "checked_out_at": c.checked_out_at.isoformat() if c.checked_out_at else None,
        "status": c.status.value, "confidence": c.confidence,
        "distance_ft": round(c.distance_ft, 1),
        "accuracy_m": c.accuracy_m,
        "reasons": c.reasons,
        "pin_purged": c.pin_purged_at is not None,
    }
    if include_pin:
        d |= {"lat": c.lat, "lng": c.lng, "ip": c.ip}
    if meeting is not None:
        d["meeting"] = {"id": meeting.id, "name": meeting.name,
                        "category": meeting.category.value, "source": meeting.source.value,
                        "address": meeting.address,
                        "lat": meeting.lat, "lng": meeting.lng, "radius_ft": meeting.radius_ft,
                        "starts_at": meeting.starts_at.isoformat(),
                        "ends_at": meeting.ends_at.isoformat(),
                        "duration_min": meeting.duration_min,
                        "time_window_min": meeting.time_window_min,
                        "counts": meeting.counts_toward_requirement,
                        "added": meeting.added_by_participant}
    return d


# --------------------------------------------------------------------------- #
# The founders' back office (routers/team.py). Money is whole cents, time is
# whole minutes, so nothing here is ever a float.
# --------------------------------------------------------------------------- #

class TeamTaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    details: Optional[str] = Field(default=None, max_length=5000)
    assignee_id: Optional[int] = None
    county_id: Optional[int] = None
    due_on: Optional[date] = None


class TeamTaskPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    details: Optional[str] = Field(default=None, max_length=5000)
    status: Optional[TeamTaskStatus] = None
    assignee_id: Optional[int] = None
    county_id: Optional[int] = None
    due_on: Optional[date] = None


class TeamNoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class TeamHoursIn(BaseModel):
    worked_on: date
    minutes: int = Field(ge=1, le=24 * 60)
    note: str = Field(min_length=1, max_length=300)
    task_id: Optional[int] = None


class TeamHoursPatch(BaseModel):
    worked_on: Optional[date] = None
    minutes: Optional[int] = Field(default=None, ge=1, le=24 * 60)
    note: Optional[str] = Field(default=None, min_length=1, max_length=300)
    task_id: Optional[int] = None


class TeamRateIn(BaseModel):
    user_id: int
    cents_per_hour: int = Field(ge=0, le=100_000_00)                 # cash
    equity_cents_per_hour: int = Field(default=0, ge=0, le=100_000_00)
    valuation_cents: Optional[int] = Field(default=None, ge=0, le=10_000_000_000_00)
    effective_on: date


class TeamTimesheetIn(BaseModel):
    starts_on: date
    ends_on: date
    note: Optional[str] = Field(default=None, max_length=400)


class TeamDecisionIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=400)


class TeamInvoiceIn(BaseModel):
    """The invoice sent for a timesheet. A number, a link, or both; both empty removes it."""
    invoice_ref: Optional[str] = Field(default=None, max_length=60)
    invoice_url: Optional[str] = Field(default=None, max_length=500)


class TeamPaymentIn(BaseModel):
    paid_on: Optional[date] = None
    paid_cents: Optional[int] = Field(default=None, ge=0)
    note: Optional[str] = Field(default=None, max_length=200)


class TeamExpenseIn(BaseModel):
    spent_on: date
    vendor: str = Field(min_length=1, max_length=120)
    amount_cents: int = Field(ge=1, le=1_000_000_00)
    note: Optional[str] = Field(default=None, max_length=300)
    paid_by_id: Optional[int] = None          # null: the business paid


class TeamExpensePatch(BaseModel):
    spent_on: Optional[date] = None
    vendor: Optional[str] = Field(default=None, min_length=1, max_length=120)
    amount_cents: Optional[int] = Field(default=None, ge=1, le=1_000_000_00)
    note: Optional[str] = Field(default=None, max_length=300)
    paid_by_id: Optional[int] = None
