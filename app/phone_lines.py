"""
What kind of line a phone number is, from Twilio Lookup.

A participant picks the people who confirm their check-ins. A sponsor whose
number is a landline cannot get the text at all, so that number is refused
when it is added, with a message that says why. A virtual number (Google
Voice, TextNow and the like) can get texts, but anyone can make one in a
minute, so it is allowed and flagged: the officer sees "virtual number" next
to whatever that person answered. Nothing here ever rejects a check-in.

When Lookup cannot say (Twilio is down, the account has no Lookup, the
answer is odd), the number counts as unknown and is treated as neutral:
allowed and not flagged. A participant is never blocked by our outage.

Each number is looked up once and the answer kept for
settings.PHONE_LOOKUP_DAYS, so a sponsor shared by a whole meeting costs one
lookup. An "unknown" is kept for a day only, so a passing outage is retried.

Off unless the Twilio account is set (MC_TWILIO_ACCOUNT_SID and
MC_TWILIO_AUTH_TOKEN), and MC_PHONE_LOOKUP=0 turns it off on its own.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Protocol
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import PhoneLine
from .security import normalize_phone

log = logging.getLogger("meetingscount.phone_lines")

MOBILE, LANDLINE, VIRTUAL, UNKNOWN = "mobile", "landline", "virtual", "unknown"

# Twilio's line_type_intelligence.type, to our four kinds. Anything not listed
# is unknown. Toll-free, premium and pagers cannot get a text either, so they
# go with landlines. A fixed VoIP line (a cable company's home phone, say) is
# flagged rather than refused: some of them do take texts.
TWILIO_TYPES = {
    "mobile": MOBILE, "personal": MOBILE,
    "landline": LANDLINE, "tollFree": LANDLINE, "premium": LANDLINE, "sharedCost": LANDLINE,
    "uan": LANDLINE, "voicemail": LANDLINE, "pager": LANDLINE,
    "nonFixedVoip": VIRTUAL, "fixedVoip": VIRTUAL,
}

UNKNOWN_RETRY = timedelta(days=1)

WORDS = {
    MOBILE: "a mobile number",
    LANDLINE: "a landline",
    VIRTUAL: "a virtual number (Google Voice, TextNow and the like)",
    UNKNOWN: "a number we could not check",
}


class LookupFailed(Exception):
    pass


class Lookup(Protocol):
    def line_type(self, phone: str) -> tuple[str | None, str | None]:
        """(Twilio's type word, carrier name). Raises LookupFailed."""


class TwilioLookup:
    """The real thing: one GET to Lookup v2, five seconds at most."""

    def __init__(self, account_sid: str, auth_token: str):
        self.auth = (account_sid, auth_token)

    def line_type(self, phone: str) -> tuple[str | None, str | None]:
        url = f"https://lookups.twilio.com/v2/PhoneNumbers/{quote(phone)}"
        try:
            r = httpx.get(url, params={"Fields": "line_type_intelligence"}, auth=self.auth,
                          timeout=5)
        except httpx.HTTPError as exc:
            raise LookupFailed(f"could not reach Twilio: {exc}") from exc
        try:
            payload = r.json()
        except ValueError:
            payload = {}
        if r.status_code >= 400:
            raise LookupFailed(f"{payload.get('code') or r.status_code}: "
                               f"{payload.get('message') or r.text}")
        info = payload.get("line_type_intelligence") or {}
        if info.get("error_code"):
            raise LookupFailed(f"line type: error {info['error_code']}")
        return info.get("type"), info.get("carrier_name")


# Tests put their own lookup here.
client: Lookup | None = None


def get_client() -> Lookup | None:
    if not settings.phone_lookup_configured:
        return None
    if client is not None:
        return client
    return TwilioLookup(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)


def _fresh(row: PhoneLine, now: datetime) -> bool:
    keep = UNKNOWN_RETRY if row.kind == UNKNOWN else timedelta(days=settings.PHONE_LOOKUP_DAYS)
    return row.checked_at > now - keep


def check(db: Session, phone: str | None) -> str:
    """
    The kind of line this number is, looking it up if we have no recent
    answer. Never raises: anything that goes wrong is UNKNOWN. With Lookup
    switched off, everything is UNKNOWN and nothing is stored.
    """
    phone = normalize_phone(phone)
    lookup = get_client()
    if not phone or lookup is None:
        return UNKNOWN
    now = datetime.now(timezone.utc)
    row = db.scalar(select(PhoneLine).where(PhoneLine.phone == phone))
    if row is not None and _fresh(row, now):
        return row.kind
    if row is None:
        row = PhoneLine(phone=phone, kind=UNKNOWN)
        db.add(row)
    try:
        line_type, carrier = lookup.line_type(phone)
        row.kind, row.line_type, row.error = TWILIO_TYPES.get(line_type or "", UNKNOWN), line_type, None
        row.carrier = (carrier or "")[:120] or None
    except LookupFailed as exc:
        log.warning("phone lookup failed for %s: %s", phone[-4:], exc)
        row.kind, row.error = UNKNOWN, str(exc)[:300]
    except Exception as exc:                       # never let a lookup break an ask
        log.exception("phone lookup broke")
        row.kind, row.error = UNKNOWN, f"unexpected: {exc}"[:300]
    row.checked_at = now
    db.commit()
    return row.kind


def words(kind: str | None) -> str | None:
    return WORDS.get(kind) if kind else None
