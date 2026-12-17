"""
How often one participant can do the things that land on an officer's desk.

Every sign-in path already has a limit (app/security.too_many). Checking in,
checking out and adding a note did not, so a script with one
participant's session could fill the review queue with thousands of rows
in a minute. These limits are generous for a real phone,
where someone checks in a few times a day at most, and tight enough that a
loop gets stopped within seconds.

Staff are not limited here: they sign in with a password and an audit trail,
and an officer entering a week of meetings should never hit a wall.
"""
from __future__ import annotations

import logging

from fastapi import HTTPException

from .config import settings
from .models import Role, User
from .security import too_many

log = logging.getLogger("mc.limits")

# action: ((tries, per seconds), ...). Every window has to have room.
LIMITS: dict[str, tuple[tuple[int, int], ...]] = {
    "checkin": ((20, 15 * 60), (60, 24 * 3600)),
    "checkout": ((20, 15 * 60), (60, 24 * 3600)),
    "note": ((10, 15 * 60), (30, 24 * 3600)),
}

WORDS = {
    "checkin": "check-ins",
    "checkout": "check-outs",
    "note": "notes",
}


def slow_down(action: str, user: User) -> None:
    """Refuse with 429 when this participant has done `action` too often lately."""
    if not settings.ACTION_LIMITS or user.role != Role.participant:
        return
    for tries, seconds in LIMITS[action]:
        if too_many(f"act:{action}:{user.id}:{seconds}", tries, seconds):
            log.warning("rate limit: user %s hit %s/%ss on %s", user.id, tries, seconds, action)
            when = "Wait a few minutes and try again." if seconds <= 3600 else "Try again tomorrow."
            raise HTTPException(429, f"That is a lot of {WORDS[action]} in a short time. {when}",
                                headers={"Retry-After": str(min(seconds, 900))})
