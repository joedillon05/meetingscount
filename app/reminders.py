"""
"Remember to check out": a text 15 minutes before a meeting ends to anyone
checked in to it who has not checked out yet.

A check-in with no check-out shows on the officer's dashboard as a warning,
and most of the time it is someone who simply forgot. This text is the nudge.

Who gets one:

  - checked in (confirmed or flagged; a rejected attempt has nothing to
    check out of), and not checked out yet
  - the meeting ends in 15 minutes or less and has not ended yet: after the
    end the app no longer offers a check-out, so a late text would only nag
  - checked in before the reminder moment: someone who arrived in the last
    15 minutes is looking at the app, which already says to check out

Each check-in gets at most one. The check-in is claimed (checkout_reminded_at
set where it was empty, in one UPDATE) before the text goes out, so two
machines or two overlapping passes never both send. Opt-outs, the demo allow
list and the log are app/sms.py's, the same as every other text: a number
that replied STOP gets a "skipped" row in the log and no text.

It runs every minute while the app is awake (app/main.py). A machine that is
suspended runs nothing, so an outside scheduler can call
POST /api/reminders/run with MC_CRON_SECRET to wake it; see DEPLOY.md.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import confirming, sms
from .config import settings
from .db import SessionLocal
from .models import CheckIn, CheckInStatus, County, Meeting, User

log = logging.getLogger("meetingscount.reminders")

BEFORE_END = timedelta(minutes=15)
EVERY_SECONDS = 60
# Meetings longer than this are not looked at. Keeps the query to today.
LONGEST_MEETING = timedelta(hours=24)
DEFAULT_TZ = "America/Detroit"


def due(db: Session, now: datetime | None = None) -> list[tuple[CheckIn, Meeting, User]]:
    """Check-ins whose reminder should go out now."""
    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(CheckIn, Meeting, User)
        .join(Meeting, Meeting.id == CheckIn.meeting_id)
        .join(User, User.id == CheckIn.user_id)
        .where(CheckIn.checked_out_at.is_(None),
               CheckIn.checkout_reminded_at.is_(None),
               CheckIn.status != CheckInStatus.rejected,
               Meeting.starts_at > now - LONGEST_MEETING,
               Meeting.starts_at <= now)
    ).all()
    out = []
    for c, m, u in rows:
        remind_at = m.ends_at - BEFORE_END
        if remind_at <= now < m.ends_at and c.checked_in_at <= remind_at and u.active:
            out.append((c, m, u))
    return out


def claim(db: Session, checkin_id: int, now: datetime) -> bool:
    """Mark a check-in reminded. False if someone else already did."""
    r = db.execute(update(CheckIn)
                   .where(CheckIn.id == checkin_id, CheckIn.checkout_reminded_at.is_(None))
                   .values(checkout_reminded_at=now))
    db.commit()
    return r.rowcount == 1


def _tz(db: Session, county_id: int | None) -> str:
    county = db.get(County, county_id) if county_id else None
    return (county.timezone if county else None) or DEFAULT_TZ


def send_due(db: Session, now: datetime | None = None) -> dict:
    """Send every reminder due now. Returns how many were sent and skipped."""
    now = now or datetime.now(timezone.utc)
    sent = skipped = 0
    for c, m, u in due(db, now):
        if not claim(db, c.id, now):
            continue
        if not u.phone:
            skipped += 1
            continue
        url = f"{settings.PUBLIC_URL}/" if settings.PUBLIC_URL else None
        body = confirming.checkout_reminder_text(m.name, confirming.clock(m.ends_at, _tz(db, c.county_id)), url)
        row = sms.send(db, u.phone, body, purpose="checkout_reminder", user_id=u.id,
                       county_id=c.county_id)
        if row.status == "sent":
            sent += 1
        else:
            skipped += 1
    return {"sent": sent, "skipped": skipped}


def run_once() -> dict | None:
    """One pass with its own session. A failure is logged, never raised."""
    db = SessionLocal()
    try:
        out = send_due(db)
        if out["sent"] or out["skipped"]:
            log.info("reminders: %d check-out reminders sent, %d not sent",
                     out["sent"], out["skipped"])
        return out
    except Exception:                                        # noqa: BLE001
        log.exception("reminders: the pass failed; will try again next minute")
        db.rollback()
        return None
    finally:
        db.close()


async def loop(every_seconds: float = EVERY_SECONDS) -> None:
    """Every minute for as long as the app is awake."""
    while True:
        await asyncio.to_thread(run_once)
        await asyncio.sleep(every_seconds)
