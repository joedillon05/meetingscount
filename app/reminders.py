"""
A text near the end of a meeting, so a participant remembers to check out.

Checking out takes a second location reading, which makes a drive-by
check-in harder to pass off, and it records that they stayed. People forget.
So MC_CHECKOUT_REMINDER_MIN minutes before a meeting ends (15 by default),
everyone checked in to it and not yet checked out gets one text.

Who gets one:
  - checked in, not rejected, not checked out, in the last few hours
  - the meeting ends within the next MC_CHECKOUT_REMINDER_MIN minutes
  - no reminder has gone (or been tried) for this check-in yet. The text log
    is the record: one checkout_reminder row for this person since the
    check-in means done, whatever happened to it, so nobody gets two.

sms.send does the rest: opt-outs, US numbers only, the demo allow list, and
the log. With texting not set up, nothing runs and nothing is logged.

It runs every minute while the app is awake (app/main.py). A suspended
machine sends nothing; a reminder that would have gone while it slept is
skipped once the meeting has ended, never sent late. That is why fly.toml
keeps one machine running (min_machines_running = 1). See "Check-out
reminders" in DEPLOY.md.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import confirming, sms
from .config import settings
from .db import SessionLocal
from .models import CheckIn, CheckInStatus, County, Meeting, SmsLog, User

log = logging.getLogger("meetingscount.reminders")

PURPOSE = "checkout_reminder"
EVERY_SECONDS = 60
LOOKBACK = timedelta(hours=8)          # longer than any meeting a check-in could still be open for


def _tz(db: Session, county_id: int | None) -> str:
    c = db.get(County, county_id) if county_id else None
    return c.timezone if c else "America/Detroit"


def _already(db: Session, c: CheckIn) -> bool:
    return db.scalar(select(SmsLog.id).where(SmsLog.user_id == c.user_id,
                                             SmsLog.purpose == PURPOSE,
                                             SmsLog.created_at >= c.checked_in_at)) is not None


def due(db: Session, now: datetime) -> list[tuple[CheckIn, Meeting, User]]:
    """Check-ins that should get a reminder at `now`."""
    lead = timedelta(minutes=settings.CHECKOUT_REMINDER_MIN)
    rows = db.execute(
        select(CheckIn, Meeting, User)
        .join(Meeting, Meeting.id == CheckIn.meeting_id)
        .join(User, User.id == CheckIn.user_id)
        .where(CheckIn.checked_out_at.is_(None),
               CheckIn.status != CheckInStatus.rejected,
               CheckIn.checked_in_at >= now - LOOKBACK,
               User.active.is_(True))
    ).all()
    out = []
    for c, m, u in rows:
        if not u.phone or not (m.ends_at - lead <= now < m.ends_at):
            continue
        if c.checked_in_at >= m.ends_at or _already(db, c):
            continue
        out.append((c, m, u))
    return out


def run_once(now: datetime | None = None) -> int:
    """Send what is due. Returns how many texts were tried."""
    if settings.CHECKOUT_REMINDER_MIN <= 0 or not settings.sms_configured:
        return 0
    from .routers.checkins import EARLY_CHECKOUT_MIN     # the rule the text warns about

    now = now or datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        tried = 0
        for c, m, u in due(db, now):
            tz = _tz(db, m.county_id or c.county_id)
            link = f"{settings.PUBLIC_URL}/" if settings.PUBLIC_URL else None
            text = confirming.checkout_reminder_text(m.name, confirming.clock(m.ends_at, tz),
                                                     link, EARLY_CHECKOUT_MIN)
            sms.send(db, u.phone, text, purpose=PURPOSE, user_id=u.id, county_id=c.county_id)
            tried += 1
        return tried
    finally:
        db.close()


async def loop(every_seconds: int = EVERY_SECONDS) -> None:
    """Every minute for as long as the app is awake. A failure is logged, never fatal."""
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception:
            log.exception("check-out reminders failed this round")
        await asyncio.sleep(every_seconds)
