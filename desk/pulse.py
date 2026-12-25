"""NIFTY Options and NIFTY Futures boxes on the F&O stock screener (25 Dec 2026, his request).

Each box has two readings: the last 15 minutes (this snapshot vs the one before) and today so far
(since yesterday's close). Five states: Long build-up, Short build-up, Short covering, Long unwinding,
Indecisive. Display only: nothing here changes the stock rules, scores or records.

Futures: price x OI. The 15-min reading uses the two nearest contracts' OI; today's reading is
engine.futures_day(), so it always agrees with the F&O Index Screener.
Options (writers' view, his choice): change in OI at the strikes within PULSE_STRIKES of the ATM, on the
nearest expiry after today. net = (put change - call change) / OI at those strikes.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from . import config, engine

INDECISIVE = "Indecisive"
LEAN = {"Long build-up": "up", "Short covering": "up", "Short build-up": "down", "Long unwinding": "down"}


def _out(state: str, why: str, **kw) -> dict:
    return {"state": state, "lean": LEAN.get(state, "none"), "why": why, **kw}


def _waiting(why: str) -> dict:
    return {"state": None, "lean": "none", "why": why}


def option_state(d_call: float, d_put: float, base: float, min_net: float) -> tuple[str, float]:
    """Writers' view: the side that moved more decides; opening = build-up, closing = covering / unwinding."""
    net = (d_put - d_call) / base * 100 if base else 0.0
    if abs(net) < min_net:
        return INDECISIVE, net
    if net > 0:
        return ("Long build-up" if d_put >= -d_call else "Short covering"), net
    return ("Short build-up" if d_call >= -d_put else "Long unwinding"), net


OPTION_WHY = {"Long build-up": "Put writing leads", "Short build-up": "Call writing leads",
              "Short covering": "Call writers closing", "Long unwinding": "Put writers closing",
              INDECISIVE: "No side leads"}


def _near(chain: pd.DataFrame, spot: float) -> pd.DataFrame:
    c = chain.sort_values("strike").reset_index(drop=True)
    i = int(np.argmin(np.abs(c.strike.values - spot)))
    return c.iloc[max(0, i - config.PULSE_STRIKES): i + config.PULSE_STRIKES + 1]


def _option(d_call: float, d_put: float, base: float, min_net: float, **kw) -> dict:
    st, net = option_state(d_call, d_put, base, min_net)
    return _out(st, OPTION_WHY[st], d_call=d_call, d_put=d_put, net_pct=round(net, 2), **kw)


def earlier_ts(ts_list, now: pd.Timestamp):
    """The snapshot before this one today (at least PULSE_MIN_GAP minutes old, so a manual run does not count)."""
    past = [t for t in ts_list if t.date() == now.date() and (now - t).total_seconds() >= config.PULSE_MIN_GAP * 60]
    return max(past) if past else None


def options(snaps: pd.DataFrame) -> dict:
    """snaps: today's chain_snap rows of one expiry."""
    if snaps is None or snaps.empty:
        return {}
    s = snaps.assign(ts=pd.to_datetime(snaps.ts))
    now = s.ts.max()
    last = s[s.ts == now]
    near = _near(last, float(last.spot.iloc[0]))
    base = float(near.ce_oi.sum() + near.pe_oi.sum())
    out = {"expiry": str(pd.Timestamp(last.expiry.iloc[0]).date())}
    dc, dp = float(near.ce_coi.sum()), float(near.pe_coi.sum())
    out["day"] = _option(dc, dp, base, config.PULSE_OPT_DAY_NET) if (dc or dp) else _waiting("No OI change published yet")
    prev = earlier_ts(s.ts.unique(), now)
    if prev is None:
        out["m15"] = _waiting("Needs two snapshots today")
        return out
    m = near.merge(s[s.ts == prev][["strike", "ce_oi", "pe_oi"]], on="strike", suffixes=("", "_0"))
    b0 = float(m.ce_oi_0.sum() + m.pe_oi_0.sum())
    out["m15"] = _option(float((m.ce_oi - m.ce_oi_0).sum()), float((m.pe_oi - m.pe_oi_0).sum()), b0,
                         config.PULSE_OPT_15_NET, since=prev.strftime("%Y-%m-%dT%H:%M"))
    return out


def futures(futs: pd.DataFrame, today: date, day: dict | None) -> dict:
    """futs: fut_snap rows of one index; day: engine.futures_day() of the same rows."""
    if futs is None or futs.empty:
        return {}
    f = futs.assign(ts=pd.to_datetime(futs.ts))
    f = f[f.ts.dt.date == today]
    if f.empty:
        return {}
    out: dict = {}
    if day and not day["fut_ltp"]:
        out["day"] = _waiting("No futures price yet")         # NSE sends price 0 at 09:15 on some days
    elif day:
        before = day["oi_total"] - day["coi_total"]
        st = INDECISIVE if day["state"] == "Flat" else day["state"]
        out["day"] = _out(st, "", px_pct=round(day["fut_pct"], 2),
                          oi_pct=round(day["coi_total"] / before * 100, 2) if before > 0 else None)
    else:
        out["day"] = _waiting("No futures quote")
    now = f.ts.max()
    prev = earlier_ts(f.ts.unique(), now)
    if prev is None:
        out["m15"] = _waiting("Needs two snapshots today")
        return out
    b = engine._two_nearest(f[f.ts == now], today)
    m = b.merge(f[f.ts == prev][["expiry", "oi", "ltp"]], on="expiry", suffixes=("", "_0")).sort_values("expiry")
    priced = m[(m.ltp.fillna(0) > 0) & (m.ltp_0.fillna(0) > 0)]     # NSE sends price 0 at 09:15 on some days
    oi0 = float(m.oi_0.sum())
    if priced.empty or not oi0:
        out["m15"] = _waiting(f"No futures price at {prev:%H:%M}")
        return out
    px = float(priced.ltp.iloc[0] / priced.ltp_0.iloc[0] - 1) * 100
    oi = float(m.oi.sum() - oi0) / oi0 * 100
    flat = abs(px) < config.PULSE_FUT_15_PX or abs(oi) < config.PULSE_FUT_15_OI
    st = INDECISIVE if flat else (("Long build-up" if px > 0 else "Short build-up") if oi > 0
                                  else ("Short covering" if px > 0 else "Long unwinding"))
    out["m15"] = _out(st, "", px_pct=round(px, 2), oi_pct=round(oi, 2), since=prev.strftime("%Y-%m-%dT%H:%M"))
    return out


def build(ts: str, today: date, snaps: pd.DataFrame, futs: pd.DataFrame, day: dict | None) -> dict:
    """A feed that failed in this snapshot gives {} (shown as "no data"), never the previous reading under a new time."""
    def fresh(df):
        return df is not None and not df.empty and pd.to_datetime(df.ts).max() == pd.Timestamp(ts)
    return {"ts": ts, "symbol": "NIFTY", "options": options(snaps) if fresh(snaps) else {},
            "futures": futures(futs, today, day) if fresh(futs) else {}}
