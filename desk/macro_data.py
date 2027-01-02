"""Macro View: free daily data for each driver. Every fetch may fail on its own; problems are listed on the page."""

from __future__ import annotations

import io
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import requests

from .sources import UA, yahoo_chart

YAHOO = {"crude": "BZ=F", "usdinr": "INR=X", "us_rates": "2YY=F", "foodoil": "ZL=F", "grain": "ZW=F",
         "copper": "HG=F", "alum": "ALI=F", "iron": "TIO=F", "gold": "GC=F", "silver": "SI=F"}
BACKUP = {"us_rates": "^FVX"}
MFI = ["FUSION", "SPANDANA", "SATIN", "CREDITACC", "UJJIVANSFB", "SURYODAY"]
FREIGHT = ["BWET", "BDRY"]
GILT = "LTGILTBEES.NS"
# farm belt: lat, lon
RAIN_POINTS = [(30.9, 75.9), (26.8, 80.9), (25.6, 85.1), (23.3, 77.4), (26.9, 75.8), (22.3, 71.2),
               (20.9, 77.8), (18.5, 73.9), (17.4, 78.5), (15.3, 75.7), (16.3, 80.4), (21.3, 81.6)]


def daily(symbol: str, rng: str = "2y") -> pd.DataFrame:
    df = yahoo_chart(symbol, "1d", rng)
    if df.empty:
        return df
    df = df.copy()
    df.index = df.index.normalize()
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df.round(2) if symbol.endswith(".NS") else df


def _basket(frames: list[pd.DataFrame]) -> pd.Series:
    """Equal-weight index from daily returns (100 = start); needs at least 2 members on a day."""
    r = pd.concat([f.Close.pct_change(fill_method=None) for f in frames], axis=1)
    m = r.clip(-0.25, 0.25).mean(axis=1)[r.notna().sum(axis=1) >= min(2, len(frames))]
    return (1 + m).cumprod() * 100


def nino() -> pd.Series:
    """NOAA weekly Nino 3.4 anomaly. Columns are fixed width and may run together (26.5-0.2)."""
    r = requests.get("https://www.cpc.ncep.noaa.gov/data/indices/wksst9120.for", headers={"User-Agent": UA}, timeout=30)
    r.raise_for_status()
    out = {}
    for ln in r.text.splitlines():
        m = re.match(r"\s*(\d{2}[A-Z]{3}\d{4})(.*)", ln)
        if not m:
            continue
        v = re.findall(r"-?\d+\.\d", m.group(2))           # sst, anomaly for Nino1+2, 3, 3.4, 4
        if len(v) >= 8:
            out[pd.to_datetime(m.group(1), format="%d%b%Y")] = float(v[5])
    if not out:
        raise ValueError("no rows in the NOAA file")
    return pd.Series(out).sort_index()


def rain_departure(today: date) -> tuple[pd.Series, str | None]:
    """% departure of June-to-date rain from the same days of the 10 previous years. Empty outside 15 June - 10 October."""
    if not (date(today.year, 6, 15) <= today <= date(today.year, 10, 10)):
        return pd.Series(dtype=float), "Off season: measured from 15 June to 10 October"
    end = min(today - timedelta(days=6), date(today.year, 9, 30))
    r = requests.get("https://archive-api.open-meteo.com/v1/archive", timeout=90, params={
        "latitude": ",".join(str(a) for a, _ in RAIN_POINTS), "longitude": ",".join(str(b) for _, b in RAIN_POINTS),
        "start_date": f"{today.year - 10}-06-01", "end_date": end.isoformat(), "daily": "precipitation_sum", "timezone": "Asia/Kolkata"})
    r.raise_for_status()
    f = pd.concat([pd.Series(p["daily"]["precipitation_sum"], index=pd.to_datetime(p["daily"]["time"])) for p in r.json()], axis=1).mean(axis=1)
    f = f[(f.index.month >= 6) & (f.index.month <= 9)]
    cum = f.groupby(f.index.year).cumsum()
    past = cum[cum.index.year < today.year]
    normal = past.groupby([past.index.month, past.index.day]).mean()
    cur = cum[cum.index.year == today.year]
    dep = pd.Series({d: -(v / normal[(d.month, d.day)] - 1) * 100 for d, v in cur.items()})
    return dep[dep.index >= f"{today.year}-06-15"], None       # positive = deficit


def war_risk() -> pd.Series:
    """Caldara-Iacoviello daily Geopolitical Risk index: 10-day average as % above its one-year median."""
    r = requests.get("https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls", headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    x = pd.read_excel(io.BytesIO(r.content))
    col = {c.lower(): c for c in x.columns}
    day = pd.to_datetime(x[col["date"]] if "date" in col else x[col["day"]].astype(str))
    s = pd.Series(x[col["gprd"]].values, index=day).astype(float).dropna().sort_index()
    return ((s.rolling(10).mean() / s.rolling(250).median() - 1) * 100).dropna()


def drivers(rng: str = "2y", today: date | None = None) -> tuple[dict[str, pd.Series], list[str], dict[str, str]]:
    """{driver: series}, problems, notes. Rising always means the 'rising' label of macro_map.DRIVERS."""
    today = today or date.today()
    syms = list(YAHOO.values()) + list(BACKUP.values()) + [f"{m}.NS" for m in MFI] + FREIGHT + [GILT, "^NSEBANK"]
    with ThreadPoolExecutor(8) as ex:
        px = dict(zip(syms, ex.map(lambda s: daily(s, rng), syms)))
    out, problems, notes = {}, [], {}
    for k, s in YAHOO.items():
        f = px[s]
        if len(f) < 120 and k in BACKUP:
            f = px[BACKUP[k]]
            notes[k] = f"Backup series {BACKUP[k]}"
        if len(f) < 120:
            problems.append(f"{k}: too little data from {s} ({len(f)} days)")
            continue
        out[k] = f.Close
    if len(px[GILT]) >= 120:
        g = px[GILT].Close
        out["in_rates"] = 100 * g.iloc[0] / g
    else:
        problems.append("in_rates: no gilt ETF prices")
    mf = [px[f"{m}.NS"] for m in MFI if len(px[f"{m}.NS"]) >= 120]
    if len(mf) >= 3 and len(px["^NSEBANK"]) >= 120:
        rel = (_basket(mf) / px["^NSEBANK"].Close).dropna()
        out["credit"] = 100 * rel.iloc[0] / rel
        notes["credit"] = f"{len(mf)} lenders in the basket"
    else:
        problems.append("credit: too few microfinance lenders with prices")
    fr = [px[s] for s in FREIGHT if len(px[s]) >= 120]
    if fr:
        out["freight"] = _basket(fr)
    else:
        problems.append("freight: no fund prices")
    for k, fn in (("enso", nino), ("war", war_risk)):
        try:
            out[k] = fn()
        except Exception as e:  # noqa: BLE001
            problems.append(f"{k}: {type(e).__name__} {e}"[:160])
    try:
        dep, note = rain_departure(today)
        if note:
            notes["rain"] = note
        else:
            out["rain"] = dep
    except Exception as e:  # noqa: BLE001
        problems.append(f"rain: {type(e).__name__} {e}"[:160])
    return out, problems, notes
