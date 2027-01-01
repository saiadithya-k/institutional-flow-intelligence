"""Indian company events from the NSE's public RSS feeds, sorted by fixed word rules."""

import csv
from datetime import datetime, timedelta, timezone
import io
import re
from typing import Any

from app.global_terminal.public_data import MAX_PARSED_TEXT, inside, plain, web_url

FEEDS = "https://nsearchives.nseindia.com/content/RSS/"
LISTED = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
IST = timezone(timedelta(hours=5, minutes=30))

# First match wins, so the more serious meanings come first.
RULES: tuple[tuple[str, str, str], ...] = (
    ("risk", "Auditor change", r"(resign|cessation|change)\w*.{0,40}auditor|auditor.{0,40}(resign|cessation|change)"),
    ("risk", "Fraud or default", r"\bfraud|\bdefault(s|ed)?\b(?! rules)|forensic|wilful"),
    ("risk", "Insolvency", r"insolvency|\bcirp\b|liquidat(ion|or)|nclt.{0,40}(admit|petition)"),
    ("risk", "Regulator or court", r"penalt|show cause|action(s|\(s\))? (taken|initiated)|orders? passed|search and seizure|\braid|litigation|dispute|adjudicat"),
    ("risk", "Shares pledged", r"pledg|encumbr"),
    ("risk", "Rating cut", r"(downgrad)\w*|rating.{0,40}(withdrawn|negative)"),
    ("risk", "Top person left", r"(resign|cessation)\w*.{0,60}(director|ceo|cfo|chief|managing|secretary|kmp)|(director|ceo|cfo|chief|managing|secretary).{0,60}(resign|cessation)"),
    ("risk", "Plant stopped", r"(shut ?down|suspension of (operation|production)|\bstrike\b|lock-?out|\bfire\b)"),
    ("results", "Results", r"financial results?|unaudited|audited.{0,30}results?|outcome of board meeting"),
    ("money", "Dividend", r"dividend"),
    ("money", "Bonus or split", r"\bbonus\b|stock split|sub-?division"),
    ("money", "Buyback", r"buy-?\s?back"),
    ("money", "New money raised", r"fund raising|rights issue|preferential|\bqip\b|qualified institution|debenture|allotment"),
    ("business", "Order won", r"(bag|award|receiv|secur)\w*.{0,40}(order|contract)|letter of (award|intent)|new orders?"),
    ("business", "Deal", r"acqui(re|sition)|merger|amalgamation|scheme of arrangement|joint venture|divest|slump sale|\bmou\b"),
    ("business", "Investor meeting", r"analyst|investor (meet|present)|earnings call|con(ference)? ?call|transcript"),
)
LEVELS = {"risk": "Possible risk", "results": "Results", "money": "Dividends and capital", "business": "Business", "other": "Other"}
_RULES = [(level, tag, re.compile(rule, re.IGNORECASE)) for level, tag, rule in RULES]


def sort_event(text: str) -> tuple[str, str]:
    """(level, tag) by words only. It can be wrong, so the page always shows the original text."""
    return next(((level, tag) for level, tag, rule in _RULES if rule.search(text)), ("other", "Other"))


def read_ist(text: str) -> float | None:
    for form in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y"):
        try:
            return datetime.strptime(text.strip(), form).replace(tzinfo=IST).timestamp()
        except ValueError:
            continue
    return None


def read_events(text: str, limit: int = 2000) -> list[dict[str, Any]]:
    """Items of an NSE feed, newest first. The ticker is the start of the file name."""
    out, seen = [], set()
    for block in text[:MAX_PARSED_TEXT].split("<item>")[1 : limit + 1]:
        company, link = plain(inside(block, "title")), web_url(plain(inside(block, "link"), 2000))
        what = plain(inside(block, "description"), 600)
        at = read_ist(plain(inside(block, "pubDate")))
        # The same news often comes twice, as a PDF and as a data file.
        key = (company, what[:80])
        if not company or not what or key in seen:
            continue
        seen.add(key)
        file = re.search(r"/corporate/([A-Za-z0-9&\-]+)_\d{8}", link)
        level, tag = sort_event(what)
        what = re.sub(rf"^{re.escape(company)} has (informed|intimated|submitted to) the Exchange\s*(about|regarding|that)?\s*", "", what, flags=re.IGNORECASE)
        out.append({"company": company, "sym": file[1].upper() if file else "", "title": what[:1].upper() + what[1:], "url": link, "at": at, "level": level, "tag": tag, "src": "NSE"})
    return sorted(out, key=lambda r: -(r["at"] or 0))


def read_listed(text: str) -> dict[str, str]:
    rows = csv.DictReader(io.StringIO(text))
    return {r["SYMBOL"].strip().upper(): r["NAME OF COMPANY"].strip() for r in rows if r.get("SYMBOL") and r.get("NAME OF COMPANY")}


def short_name(name: str) -> str:
    return re.sub(r"[,.]?\s+(limited|ltd|private|pvt|india ltd|inc|corp|corporation|co|plc)\.?$", "", name.strip(), flags=re.IGNORECASE).strip()


def same_company(event: dict[str, Any], symbol: str, name: str) -> bool:
    return event["sym"] == symbol or bool(name and short_name(event["company"]).lower() == short_name(name).lower())


def meeting_day(text: str) -> str | None:
    """The date in "Meeting Date: 14-Oct-2026" or "Ex-Date: 05-Jan-2027"."""
    found = re.search(r"(?:meeting|ex-?|record)[ -]?date\s*:?\s*(\d{1,2}-[A-Za-z]{3}-\d{4})", text, re.IGNORECASE)
    at = read_ist(found[1]) if found else None
    return datetime.fromtimestamp(at, IST).date().isoformat() if at else None
