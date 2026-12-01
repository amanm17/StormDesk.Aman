"""Scrape official central-bank meeting calendars (all keyless, plain HTML).

Each scraper returns a list of decision dates (ISO strings). A scrape is accepted only if it
passes validation; otherwise the stored dates for that bank are kept and the failure is reported.
Accepted scrapes are cached in data/calendar_cache.json so a later outage does not lose them.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from datetime import date, datetime

from .common import CACHE_DIR, http_get, now_iso

CACHE = CACHE_DIR / "calendar_cache.json"
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], 1)}
MON3 = {k[:3]: v for k, v in MONTHS.items()}

BANKS = {
    "Federal Reserve": {"region": "US", "url": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
                        "event": "FOMC decision", "importance": 92},
    "European Central Bank": {"region": "Euro Area", "url": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
                              "event": "ECB policy decision", "importance": 90},
    "Bank of England": {"region": "UK", "url": "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates",
                        "event": "BoE Bank Rate announcement", "importance": 88},
    "Bank of Japan": {"region": "Japan", "url": "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm",
                      "event": "BoJ policy decision", "importance": 84},
    "Reserve Bank of India": {"region": "India", "url": "https://www.rbi.org.in/pressreleases_rss.xml",
                              "event": "RBI MPC policy decision", "importance": 85},
}


def _text(s: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ").split())


def _get(url: str) -> str:
    return http_get(url, timeout=40).decode("utf-8", "replace")


def fed(page: str) -> list[dict]:
    """One panel per year; rows hold month ('Apr/May' possible) and days ('8-9*', '22 (notation vote)')."""
    out = []
    heads = [(m.start(), int(m.group(1))) for m in re.finditer(r"(\d{4}) FOMC Meetings", page)]
    for i, (pos, year) in enumerate(heads):
        block = page[pos: heads[i + 1][0] if i + 1 < len(heads) else len(page)]
        rows = re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<',
                          block, re.S)
        for month_s, days_s in rows:
            if "notation" in days_s.lower() or "unscheduled" in days_s.lower():
                continue
            months = [MONTHS.get(m.strip().lower()) or MON3.get(m.strip().lower()[:3]) for m in month_s.split("/")]
            nums = re.findall(r"\d+", days_s)
            if not nums or not months[-1]:
                continue
            last = int(nums[-1])
            month = months[-1] if len(months) > 1 and last < int(nums[0]) else months[0] if len(nums) == 1 else months[-1]
            try:
                d = date(year, month, last)
            except ValueError:
                continue
            out.append({"date": d.isoformat(), "projections": "*" in days_s})
    return out


def ecb(page: str) -> list[dict]:
    out = []
    for d, txt in re.findall(r"<dt[^>]*>\s*(\d\d/\d\d/\d{4})\s*</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S):
        t = _text(txt).lower()
        if "monetary policy meeting" in t and "non-monetary" not in t and "press conference" in t:
            out.append({"date": datetime.strptime(d, "%d/%m/%Y").date().isoformat()})
    return out


def boe(page: str) -> list[dict]:
    out = []
    for year, tbl in re.findall(r"<h2[^>]*>\s*(\d{4})[^<]*</h2>(.*?)</table>", page, re.S):
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", tbl, re.S):
            m = re.fullmatch(r"(?:Monday|Tuesday|Wednesday|Thursday|Friday)\s+(\d{1,2})\s+([A-Za-z]+)", _text(cell))
            if m and m.group(2).lower() in MONTHS:
                out.append({"date": date(int(year), MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()})
    return out


def boj(page: str) -> list[dict]:
    out = []
    for cap, body in re.findall(r"<caption[^>]*>(.*?)</caption>(.*?)</table>", page, re.S):
        ym = re.search(r"(\d{4})", _text(cap))
        if not ym:
            continue
        year = int(ym.group(1))
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)
            if not cells:
                continue
            first = _text(cells[0])  # e.g. "Jan. 21 (Thurs.), 22 (Fri.)" or "Apr. 30 (Thurs.), May 1 (Fri.)"
            parts = re.findall(r"(?:([A-Z][a-z]{2})[a-z]*\.?\s+)?(\d{1,2})\s*\(", first)
            month = None
            last = None
            for mon, day in parts:
                if mon:
                    month = MON3.get(mon.lower())
                if month:
                    last = (month, int(day))
            if last:
                out.append({"date": date(year, last[0], last[1]).isoformat()})
    return out


def _rbi_dates(text: str) -> list[dict]:
    """'April 6, 7 and 8, 2026' -> 2026-04-08 (the decision is announced on the last day)."""
    out = []
    pat = r"([A-Z][a-z]+)\s+(\d{1,2}(?:\s*(?:,|and|-|–)\s*(?:[A-Z][a-z]+\s+)?\d{1,2})*)\s*,\s*(\d{4})"
    for mon, days, year in re.findall(pat, text):
        if mon.lower() not in MONTHS:
            continue
        month = MONTHS[mon.lower()]
        tail_month = re.findall(r"([A-Z][a-z]+)\s+\d{1,2}", days)
        if tail_month and tail_month[-1].lower() in MONTHS:
            month = MONTHS[tail_month[-1].lower()]
        last = int(re.findall(r"\d{1,2}", days)[-1])
        try:
            out.append({"date": date(int(year), month, last).isoformat()})
        except ValueError:
            pass
    return out


def rbi(feed: str) -> list[dict]:
    """RBI publishes one press release a year (March). Find it in the RSS feed and parse its dates."""
    out = []
    for item in re.findall(r"<item>(.*?)</item>", feed, re.S):
        title = _text(re.sub(r"<!\[CDATA\[|\]\]>", "", (re.search(r"<title>(.*?)</title>", item, re.S) or [None, ""])[1]))
        if "schedule" in title.lower() and "monetary policy committee" in title.lower():
            link = (re.search(r"<link>(.*?)</link>", item, re.S) or [None, ""])[1].strip()
            body = re.sub(r"<!\[CDATA\[|\]\]>", "", (re.search(r"<description>(.*?)</description>", item, re.S) or [None, ""])[1])
            text = _text(htmllib.unescape(body))
            found = _rbi_dates(text)
            if not found and link:
                found = _rbi_dates(_text(_get(link.replace("http://", "https://"))))
            out.extend(found)
    return out


PARSERS = {"Federal Reserve": fed, "European Central Bank": ecb, "Bank of England": boe,
           "Bank of Japan": boj, "Reserve Bank of India": rbi}


def validate(bank: str, dates: list[str], stored: list[str], today: date) -> str | None:
    """Return a reason to reject, or None if the scrape is acceptable."""
    if bank == "Reserve Bank of India" and not dates:
        return None  # the RSS only carries the schedule for a few weeks each March
    if not dates:
        return "no dates parsed"
    by_year: dict[int, int] = {}
    for d in dates:
        by_year[int(d[:4])] = by_year.get(int(d[:4]), 0) + 1
    last_year = max(by_year)
    for y, n in by_year.items():
        # Pages list the rest of the current year and may list part of the final year.
        if n > 12 or (today.year < y < last_year and n < 4):
            return f"{n} meetings parsed for {y}"
    if dates != sorted(dates):
        return "dates out of order"
    future = [d for d in dates if d >= today.isoformat()]
    if not future:
        return "no upcoming dates"
    horizon = max(dates)
    missing = [d for d in stored if today.isoformat() <= d <= horizon and d not in dates]
    if len(missing) > 1:
        return f"{len(missing)} known dates missing from scrape"
    return None


def scrape(stored: dict[str, list[str]], today: date | None = None) -> tuple[dict[str, list[dict]], list[str], dict]:
    """Return ({bank: [events]}, errors, per-bank report)."""
    today = today or date.today()
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {"banks": {}}
    result, errors, report = {}, [], {}
    for bank, meta in BANKS.items():
        try:
            parsed = PARSERS[bank](_get(meta["url"]))
            dates = sorted({p["date"] for p in parsed})
            proj = {p["date"] for p in parsed if p.get("projections")}
            reason = validate(bank, dates, stored.get(bank, []), today)
        except Exception as exc:  # network or layout change
            dates, proj, reason = [], set(), f"{type(exc).__name__}: {exc}"[:160]
        if reason is None and dates:
            cache["banks"][bank] = {"dates": dates, "projections": sorted(proj), "scraped_at": now_iso(), "url": meta["url"]}
            report[bank] = {"status": "scraped", "count": len(dates), "through": dates[-1]}
        elif reason is None:
            report[bank] = {"status": "no new schedule", "count": 0}
        else:
            errors.append(f"{bank}: {reason}")
            report[bank] = {"status": "kept stored dates", "reason": reason}
        entry = cache["banks"].get(bank)
        if entry:
            result[bank] = [{"date": d, "region": meta["region"], "source": bank,
                             "event": meta["event"] + (" + projections" if d in entry.get("projections", []) else ""),
                             "importance": meta["importance"] + (4 if d in entry.get("projections", []) else 0)}
                            for d in entry["dates"]]
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=1))
    return result, errors, report
