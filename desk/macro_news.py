"""Macro View news: free Google News searches per driver plus the Fundamentals Desk's news file, kept MV_NEWS_DAYS days.
News explains and confirms a theme; on its own it only gives a Watch tag (his choice, 2 Jan 2027)."""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from . import config as C
from .macro_map import NEWS, TONE
from .sources import UA

FUND_NEWS = "https://raw.githubusercontent.com/vs916491-maker/NSE-fundamentals-desk/main/site/data/news.json"
TRUSTED = re.compile(r"reuters|bloomberg|wsj|wall street journal|cnbc|financial times|economic times|mint|business standard|moneycontrol|"
                     r"times of india|business ?line|the hindu|financial express|ndtv|marketwatch|barron|associated press|ap news|bbc|"
                     r"new york times|business today|hindustan times|press trust|\bpti\b|indian express|nikkei|s&p global|down to earth|"
                     r"lloyd'?s list|splash247|freightwaves|hellenic shipping|al jazeera|the guardian|mining\.com|kitco|chinimandi|krishi jagran", re.I)
NOISE = re.compile(r"stocks? to (buy|watch|sell)|multibagger|price today|rate today|rates? today|prediction|horoscope|gold rate|silver rate|\blive\b|"
                   r"check (latest|city)|city-wise|should you (buy|sell)|technical view", re.I)


def tone(k: str, title: str) -> int:
    up, dn = (len(re.findall(rx, title, re.I)) for rx in TONE[k])
    return 1 if up > dn else -1 if dn > up else 0


def _search(k: str) -> list[dict]:
    url = f"https://news.google.com/rss/search?q={quote(f'({NEWS[k][0]}) when:7d')}&hl=en-IN&gl=IN&ceid=IN:en"
    r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
    r.raise_for_status()
    out = []
    for i in ET.fromstring(r.content).findall(".//item"):
        title, src = html.unescape(i.findtext("title") or ""), (i.findtext("source") or "").strip()
        if not TRUSTED.search(src):
            continue
        if src and title.endswith(f" - {src}"):
            title = title[:-len(src) - 3]
        out.append({"t": title.strip(), "u": i.findtext("link") or "", "src": src,
                    "ts": parsedate_to_datetime(i.findtext("pubDate")).astimezone(timezone.utc).isoformat(timespec="minutes")})
    return out


def collect(old: dict | None, now: datetime) -> tuple[dict, list[str]]:
    """{driver: [headline rows, newest first]}. `old` = what was kept from earlier runs."""
    problems, got = [], {k: [] for k in NEWS}

    def one(k):
        try:
            return k, _search(k), None
        except Exception as e:  # noqa: BLE001
            return k, [], f"news {k}: {type(e).__name__}"
    with ThreadPoolExecutor(5) as ex:
        for k, rows, err in ex.map(one, NEWS):
            got[k] += rows
            if err:
                problems.append(err)
    try:
        fund = requests.get(FUND_NEWS, timeout=30).json()
        for x in next((v for v in fund.values() if isinstance(v, list)), []):
            for k in NEWS:
                got[k].append({"t": x["t"], "u": x["u"], "src": x["src"], "ts": x["ts"]})
    except Exception as e:  # noqa: BLE001
        problems.append(f"Fundamentals Desk news: {type(e).__name__}")
    since = (now - timedelta(days=C.MV_NEWS_DAYS)).isoformat()
    out = {}
    for k in NEWS:
        seen, rows = set(), []
        for x in sorted(got[k] + ((old or {}).get(k) or []), key=lambda r: r["ts"], reverse=True):
            key = re.sub(r"[^a-z0-9]", "", x["t"].lower())[:60]
            if key in seen or x["ts"] < since or not re.search(NEWS[k][1], x["t"], re.I) or NOISE.search(x["t"]):
                continue
            seen.add(key)
            rows.append({**x, "tone": tone(k, x["t"])})
        out[k] = rows[:60]
    return out, problems


def verdict(rows: list[dict], now: datetime) -> dict:
    """Which way the last 5 days of headlines point: +1 / -1 / 0."""
    since = (now - timedelta(days=5)).isoformat()
    r = [x for x in rows if x["ts"] >= since]
    up, dn = [x for x in r if x["tone"] > 0], [x for x in r if x["tone"] < 0]
    big, small, sg = (up, dn, 1) if len(up) >= len(dn) else (dn, up, -1)
    ok = len(big) >= C.MV_NEWS_CONFIRM and len({x["src"] for x in big}) >= 2 and len(big) >= 1.5 * len(small)
    return {"dir": sg if ok else 0, "n": len(r), "up": len(up), "down": len(dn)}
