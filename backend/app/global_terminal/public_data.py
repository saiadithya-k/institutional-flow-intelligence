"""Readers for the public sources: each turns one source's answer into plain rows."""

import csv
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import io
import re
from typing import Any

from app.global_terminal.analytics import number, parse_sdmx
from app.global_terminal.markets import day_seconds

MAX_PARSED_TEXT = 3_000_000
MONTHS = "january february march april may june july august september october november december".split()
TREASURY_TENORS = {
    "1 Mo": 1 / 12, "2 Mo": 2 / 12, "3 Mo": 0.25, "4 Mo": 4 / 12, "6 Mo": 0.5, "1 Yr": 1, "2 Yr": 2, "3 Yr": 3,
    "5 Yr": 5, "7 Yr": 7, "10 Yr": 10, "20 Yr": 20, "30 Yr": 30,
}
EURO_TENORS = {"3M": 0.25, "6M": 0.5, "1Y": 1, "2Y": 2, "3Y": 3, "5Y": 5, "7Y": 7, "10Y": 10, "20Y": 20, "30Y": 30}


def web_url(value: Any) -> str:
    """An outside link, or nothing when it is not a normal web address."""
    text = str(value or "").strip()
    return text if re.match(r"https?://[^\s<>\"']+$", text) and len(text) < 2000 else ""


def plain(value: Any, limit: int = 300) -> str:
    """Text without tags."""
    text = re.sub(r"<[^<>]*>", " ", str(value or "").replace("<![CDATA[", "").replace("]]>", ""))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()[:limit]


def inside(block: str, tag: str) -> str:
    found = re.search(rf"<{tag}(?:\s[^<>]*)?>", block)
    end = block.find(f"</{tag}>", found.end()) if found else -1
    return block[found.end() : end] if found and end >= 0 else ""


def read_feed(text: str, source: str, limit: int = 15) -> list[dict[str, Any]]:
    """News items of an RSS or Atom feed. Read as text, so a feed cannot trigger XML attacks."""
    text = text[:MAX_PARSED_TEXT]
    tag = "item" if "<item" in text else "entry"
    rows = []
    for block in re.split(rf"<{tag}[\s>]", text)[1 : limit + 1]:
        link = web_url(plain(inside(block, "link"), 2000))
        if not link:
            found = re.search(r'<link[^<>]*href="([^"]+)"', block)
            link = web_url(html.unescape(found[1])) if found else ""
        at = None
        for name in ("pubDate", "dc:date", "updated", "published"):
            at = at or read_time(plain(inside(block, name)))
        title = plain(inside(block, "title"))
        if title and link and at:
            rows.append({"title": title, "url": link, "at": at, "src": source})
    return rows


def read_time(text: str) -> float | None:
    for read in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            moment = read(text)
        except (ValueError, TypeError, IndexError):
            continue
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
    for form in ("%d %b, %Y %z", "%a, %d %b %Y %H:%M:%S", "%a, %d %b, %Y %H:%M:%S %z"):
        try:
            moment = datetime.strptime(text, form)
        except ValueError:
            continue
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
    return None


def read_treasury(text: str) -> list[tuple[str, dict[str, float]]]:
    """The US yield curve by day, oldest first."""
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            day = datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
        except (KeyError, ValueError, TypeError):
            continue
        rates = {t: v for t in TREASURY_TENORS if (v := number(row.get(t))) is not None}
        if rates:
            out.append((day, rates))
    return sorted(out, key=lambda r: r[0])


def read_policy_rates(answer: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [
        {"code": s["key"]["REF_AREA"], "name": s["label"]["REF_AREA"], "rate": s["obs"][-1][1], "date": s["obs"][-1][0]}
        for s in parse_sdmx(answer)
        if s["obs"]
    ]
    return sorted(rows, key=lambda r: -r["rate"])


def read_euro_curve(answer: dict[str, Any]) -> tuple[str, dict[str, float]]:
    day, rates = "", {}
    for s in parse_sdmx(answer):
        if s["obs"]:
            day = s["obs"][-1][0]
            rates[s["key"]["DATA_TYPE_FM"].removeprefix("SR_")] = s["obs"][-1][1]
    return day, {t: rates[t] for t in EURO_TENORS if t in rates}


def read_eurostat(answer: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    areas = answer["dimension"]["geo"]["category"]
    period = next(iter(answer["dimension"]["time"]["category"]["index"]))
    rows = [
        {"name": areas["label"][code], "value": v}
        for code, place in areas["index"].items()
        if (v := number((answer.get("value") or {}).get(str(place)))) is not None
    ]
    return period, sorted(rows, key=lambda r: -r["value"])


def read_bls(answer: dict[str, Any]) -> dict[str, list[tuple[str, float]]]:
    out = {}
    for s in (answer.get("Results") or {}).get("series") or []:
        out[s["seriesID"]] = sorted(
            (f"{d['year']}-{d['period'][1:]}-01", v)
            for d in s.get("data") or []
            if re.fullmatch(r"M(0[1-9]|1[0-2])", d["period"]) and (v := number(d["value"])) is not None
        )
    return out


def change_over(series: list[tuple[str, float]], months: int, *, percent: bool) -> list[tuple[str, float]]:
    """Change from the same month `months` earlier. A missing month gives no value, never a longer gap."""
    values = dict(series)
    out = []
    for day, value in series:
        month = int(day[:4]) * 12 + int(day[5:7]) - 1 - months
        before = values.get(f"{month // 12}-{month % 12 + 1:02d}-01")
        if before:
            out.append((day, round((value / before - 1) * 100, 2) if percent else round(value - before, 1)))
    return out


def read_finra(text: str) -> dict[str, tuple[float, float]]:
    """Short volume and total volume by symbol."""
    out = {}
    for line in text.splitlines()[1:]:
        f = line.split("|")
        if len(f) >= 5 and f[1] and (total := number(f[4])):
            out[f[1]] = (number(f[2]) or 0.0, total)
    return out


OPTION_NAME = re.compile(r"([A-Z]+)(?:_USDC)?-(\d{1,2})([A-Z]{3})(\d{2})-([\dd.]+)-([CP])")


def read_option(name: str) -> dict[str, Any] | None:
    """BTC-29JAN27-100000-C"""
    m = OPTION_NAME.fullmatch(name)
    if not m:
        return None
    month = next((i for i, x in enumerate(MONTHS, 1) if x[:3].upper() == m[3]), None)
    strike = number(m[5].replace("d", "."))
    if month is None or strike is None:
        return None
    ends = datetime(2000 + int(m[4]), month, int(m[2]), 8, tzinfo=timezone.utc).timestamp()
    return {"base": m[1], "ends": ends, "label": m[2] + m[3] + m[4], "strike": strike, "call": m[6] == "C"}


# --- Economic calendar ---


def _event(day: date, when: str, area: str, title: str, source: str, url: str) -> dict[str, Any]:
    return {"date": day.isoformat(), "time": when, "area": area, "title": title, "src": source, "url": url}


def _day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def read_ics(text: str, source: str, area: str, url: str) -> list[dict[str, Any]]:
    out = []
    for block in re.sub(r"\r?\n[ \t]", "", text[:MAX_PARSED_TEXT]).split("BEGIN:VEVENT")[1:]:
        title = re.search(r"^SUMMARY[^:\n]*:(.*)$", block, re.MULTILINE)
        start = re.search(r"^DTSTART[^:\n]*:(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)\d*(Z?))?", block, re.MULTILINE)
        day = _day(*map(int, start.group(1, 2, 3))) if start else None
        if title and start and day:
            when = f"{start[4]}:{start[5]} {'UTC' if start[6] else 'ET'}" if start[4] else ""
            out.append(_event(day, when, area, plain(title[1].replace("\\,", ",")), source, url))
    return out


def read_fomc(text: str) -> list[dict[str, Any]]:
    url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
    parts = re.split(r"FOMC Meetings</a>", text[:MAX_PARSED_TEXT])
    out = []
    for before, part in zip(parts, parts[1:]):
        years = re.findall(r"\b(20\d\d)\b", before[-300:])
        for m in re.finditer(r"fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>\s*</div>\s*<div[^>]*fomc-meeting__date[^>]*>([^<]+)<", part):
            name = m[1].split("/")[-1].strip().lower()[:3]
            month = next((i for i, x in enumerate(MONTHS, 1) if x[:3] == name), None)
            days = re.findall(r"\d+", m[2])
            day = _day(int(years[-1]), month, int(days[-1])) if years and month and days else None
            if day:
                out.append(_event(day, "14:00 ET", "US", "Fed rate decision" + (" and projections" if "*" in m[2] else ""), "Federal Reserve", url))
    return out


def read_ecb_meetings(text: str) -> list[dict[str, Any]]:
    url = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
    found = re.finditer(
        r"(\d\d)/(\d\d)/(\d{4})\s+Governing Council of the ECB: monetary policy meeting[^0-9]{0,60}?Day 2",
        plain(text[:MAX_PARSED_TEXT], MAX_PARSED_TEXT),
    )
    days = [_day(int(m[3]), int(m[2]), int(m[1])) for m in found]
    return [_event(d, "14:15 Frankfurt", "Euro area", "ECB rate decision", "ECB", url) for d in days if d]


def read_boe_meetings(text: str) -> list[dict[str, Any]]:
    url = "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"
    blocks = re.split(r"(20\d\d) (?:confirmed|provisional) dates", plain(text[:MAX_PARSED_TEXT], MAX_PARSED_TEXT), flags=re.IGNORECASE)
    out = []
    for year, block in zip(blocks[1::2], blocks[2::2]):
        for m in re.finditer(r"(?:Mon|Tues|Wednes|Thurs|Fri)day (\d{1,2}) ([A-Z][a-z]+)", block):
            month = MONTHS.index(m[2].lower()) + 1 if m[2].lower() in MONTHS else None
            day = _day(int(year), month, int(m[1])) if month else None
            if day:
                out.append(_event(day, "12:00 London", "UK", "Bank of England rate decision", "Bank of England", url))
    return out


def upcoming(events: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Events from two days ago to five months ahead, each once."""
    first, last = (today - timedelta(days=2)).isoformat(), (today + timedelta(days=150)).isoformat()
    unique = {(e["date"], e["title"]): e for e in events if first <= e["date"] <= last}
    return sorted(unique.values(), key=lambda e: (e["date"], e["time"]))


def series_points(rows: list[tuple[str, float]]) -> list[list[float]]:
    return [[day_seconds(d), v] for d, v in rows]
