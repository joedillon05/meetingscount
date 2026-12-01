"""
What kind of phone a number is, through Twilio Lookup, and whether it is a
US number at all.

A participant gives a number for someone to confirm their check-ins: a
sponsor, a chair. Before that number is saved or texted, Lookup says what
kind of line it is, once per number, and the answer is kept in
phone_lookups:

  - a landline cannot get a text, so it is refused with a word to use a cell
  - a virtual number (Twilio's "nonFixedVoip": Google Voice, TextNow and the
    like) is let through, and an officer sees it flagged on a check-in it
    confirmed, because anyone can make one in a minute
  - anything else, an answer Lookup could not give, Twilio being down, or
    Lookup not set up, is neutral: nobody is ever blocked by our plumbing

Nothing here texts anyone. us_number() needs no network at all; it is the
check the public /join page uses before it sends a code.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .models import PhoneLookup
from .security import normalize_phone

log = logging.getLogger("meetingscount.lookup")

LANDLINE = "landline"
VIRTUAL = "nonFixedVoip"

# Where a +1 number can be and still be the United States: the states, and
# the territories, which Lookup reports under their own country codes.
US_COUNTRIES = {"US", "PR", "VI", "GU", "MP", "AS"}


@dataclass
class Answer:
    line_type: str | None
    country: str | None = None
    carrier: str | None = None


class Client(Protocol):
    def fetch(self, phone: str) -> Answer | None: ...


class TwilioLookup:
    """Lookup v2, line type intelligence. None for anything but a clean answer."""

    def __init__(self, account_sid: str, auth_token: str):
        self.auth = (account_sid, auth_token)

    def fetch(self, phone: str) -> Answer | None:
        url = f"https://lookups.twilio.com/v2/PhoneNumbers/{quote(phone)}"
        try:
            r = httpx.get(url, params={"Fields": "line_type_intelligence"}, auth=self.auth,
                          timeout=5)
        except httpx.HTTPError as exc:
            log.warning("lookup: could not reach Twilio: %s", exc)
            return None
        if r.status_code >= 400:
            log.warning("lookup: Twilio said %s: %s", r.status_code, r.text[:200])
            return None
        try:
            data = r.json()
        except ValueError:
            return None
        lti = data.get("line_type_intelligence") or {}
        return Answer(line_type=lti.get("type") or None, country=data.get("country_code") or None,
                      carrier=(lti.get("carrier_name") or None))


# Tests put their own client here.
client: Client | None = None


def get_client() -> Client | None:
    if not settings.lookup_configured:
        return None
    return client if client is not None else TwilioLookup(settings.TWILIO_ACCOUNT_SID,
                                                          settings.TWILIO_AUTH_TOKEN)


def check(db: Session, phone: str | None) -> PhoneLookup | None:
    """
    What is known about this number, looking it up the first time it comes
    up. None means nothing is known, which every caller treats as fine.
    """
    phone = normalize_phone(phone)
    if not phone:
        return None
    row = db.scalar(select(PhoneLookup).where(PhoneLookup.phone == phone))
    if row is not None:
        return row
    c = get_client()
    if c is None:
        return None
    try:
        answer = c.fetch(phone)
    except Exception:                    # a lookup must never be why a request fails
        log.exception("lookup failed for a number")
        answer = None
    if answer is None:
        return None
    row = PhoneLookup(phone=phone, line_type=(answer.line_type or None) and answer.line_type[:24],
                      country=(answer.country or None) and answer.country[:2].upper(),
                      carrier=(answer.carrier or None) and answer.carrier[:120])
    db.add(row)
    try:
        db.commit()
    except IntegrityError:               # looked up twice at once: keep the first
        db.rollback()
        row = db.scalar(select(PhoneLookup).where(PhoneLookup.phone == phone))
    return row


def is_landline(row: PhoneLookup | None) -> bool:
    return row is not None and row.line_type == LANDLINE


def is_virtual(line_type: str | None) -> bool:
    return line_type == VIRTUAL


# --------------------------------------------------------------------------- #
# US numbers only
# --------------------------------------------------------------------------- #

# Area codes inside +1 that are not the United States: Canada, and the
# Caribbean and Atlantic countries that share the North American plan.
# Texting them is international, at international prices, and the join page
# signs people up for a US service.
NOT_US_AREA_CODES = frozenset("""
204 226 236 249 250 257 263 289 306 343 354 365 367 368 382 403 416 418 428 431 437 438
450 468 474 506 514 519 548 579 581 584 587 600 604 613 622 639 647 672 683 705 709 742
753 778 780 782 807 819 825 867 873 879 902 905 942
242 246 264 268 284 345 441 473 649 658 664 721 758 767 784 809 829 849 868 869 876
""".split())


def us_number(raw: str | None) -> bool:
    """
    A ten-digit number in the US part of +1: a real area code and exchange
    (neither starts with 0 or 1), and not Canada or the Caribbean.
    """
    phone = normalize_phone(raw)
    m = re.fullmatch(r"\+1([2-9]\d{2})([2-9]\d{2})(\d{4})", phone or "")
    return bool(m) and m.group(1) not in NOT_US_AREA_CODES and m.group(1)[1:] != "11"
