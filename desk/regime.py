"""Market condition for the index ideas, rule set v4 (7 Dec 2026).

Two readings, both pure functions so they can be tested offline:

swing_setup()      hourly base breakout on the index's own hourly candles (Yahoo), all 5 indices.
                   Base = the last V4_BASE_N completed hourly candles, range <= V4_BASE_RANGE_ADR x the 20-day
                   average daily range, sideways (first-to-last close moves <= V4_BASE_DRIFT of the range). The
                   breakout candle has a body >= V4_BODY of its range and closes beyond the base. Stop just beyond
                   the breakout candle (its middle if the candle is wider than V4_BIG_CANDLE_ADR x ADR); target =
                   the base height from the breakout level. Counts for V4_SWING_FRESH_MIN after the candle closes.

intraday_regime()  NIFTY / SENSEX on the weekly chain. Reference = the 09:30 price and ATM IV. The day's expected
                   move EM = ref x IV x sqrt(345 / 375 / 252) (09:30 to 15:15). "Range" until either spot moves
                   V4_BAND_EM x EM from the reference or India VIX is up more than V4_VIX_SPIKE x its usual daily
                   change; from then on the day is a "flip" day (direction = side of the move from the reference).
                   Premium level from ATM IV / 10-day realised and VIX rank: rich / normal / low.

Backtest and reasons: project doc claude/fno-desk-regime-backtest-2026-12-07.md.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pandas as pd

from . import config


# ---------------------------------------------------------------------- swing: hourly base breakout
def completed_hourly(df: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Yahoo 60m candles (indexed by start time, IST naive) that have closed by `now`."""
    if df is None or df.empty:
        return pd.DataFrame()
    d = df[(df.index.strftime("%H:%M") >= "09:15") & (df.index.strftime("%H:%M") <= "15:15")].copy()
    end = [min(t + timedelta(minutes=60), t.normalize() + timedelta(hours=15, minutes=30)) for t in d.index]
    d["end"] = end
    return d[d.end + timedelta(minutes=3) <= pd.Timestamp(now)]       # 3 min for Yahoo to finalise the candle


def adr(df: pd.DataFrame, before_day, n: int = 20) -> float | None:
    """Average daily range of the n sessions before `before_day`, from hourly candles."""
    d = df[df.index.date < before_day]
    if d.empty:
        return None
    day = d.groupby(d.index.date).agg(hi=("High", "max"), lo=("Low", "min")).tail(n)
    return float((day.hi - day.lo).mean()) if len(day) >= min(n, 10) else None


def swing_setup(df: pd.DataFrame, now: datetime, spot: float | None) -> dict:
    """Is the last completed hourly candle a breakout / breakdown of a qualifying base?"""
    out = {"state": "none", "note": "", "checked": now.strftime("%Y-%m-%dT%H:%M")}
    c = completed_hourly(df, now)
    N = config.V4_BASE_N
    if len(c) < N + 1:
        out.update(state="no_data", note="Not enough hourly candles yet.")
        return out
    last = c.iloc[-1]
    t_last = c.index[-1]
    a = adr(c, t_last.date())
    if not a:
        out.update(state="no_data", note="Not enough daily history for the average daily range.")
        return out
    base = c.iloc[-N - 1:-1]
    bh, bl = float(base.High.max()), float(base.Low.min())
    ht = bh - bl
    drift = abs(float(base.Close.iloc[-1]) - float(base.Close.iloc[0]))
    o, h, l, cl = (float(last[k]) for k in ("Open", "High", "Low", "Close"))
    rng, body = h - l, abs(cl - o)
    out.update({"candle_ts": t_last.strftime("%Y-%m-%dT%H:%M"), "candle_end": pd.Timestamp(last.end).strftime("%Y-%m-%dT%H:%M"),
                "base_high": round(bh, 2), "base_low": round(bl, 2), "base_height": round(ht, 2), "adr": round(a, 2),
                "base_adr": round(ht / a, 2), "candle": [round(o, 2), round(h, 2), round(l, 2), round(cl, 2)]})
    tight = ht <= config.V4_BASE_RANGE_ADR * a
    sideways = drift <= config.V4_BASE_DRIFT * ht if ht > 0 else False
    solid = rng > 0 and body >= config.V4_BODY * rng
    side = 1 if (cl > bh and cl > o) else -1 if (cl < bl and cl < o) else 0
    where = (f"Base of the last {N} hourly candles {bl:,.0f}–{bh:,.0f} ({ht / a:.1f}× the average daily range "
             f"{a:,.0f}{'' if tight else f', wider than {config.V4_BASE_RANGE_ADR:g}×'}{'' if sideways else ', trending, not sideways'}).")
    if not (tight and sideways):
        out.update(state="none", note=where + " No consolidation to break.")
        return out
    if not side or not solid:
        out.update(state="none", note=where + f" Last hourly candle ({t_last:%d %b %H:%M}) closed inside or without a solid body.")
        return out
    stop = (l * (1 - config.V4_STOP_BUF) if side > 0 else h * (1 + config.V4_STOP_BUF)) if rng <= config.V4_BIG_CANDLE_ADR * a \
        else (h + l) / 2
    target = bh + ht if side > 0 else bl - ht
    end_t, now_t = pd.Timestamp(last.end), pd.Timestamp(now)
    if now_t.date() > end_t.date():          # closed yesterday (the 15:15 candle): count market minutes from today's open
        age = max((now_t - now_t.normalize() - timedelta(hours=9, minutes=15)).total_seconds() / 60, 0)
    else:
        age = (now_t - end_t).total_seconds() / 60
    px = float(spot) if spot else cl
    risk, reward = (px - stop) * side, (target - px) * side
    out.update({"side": side, "stop": round(stop, 2), "target": round(target, 2), "age_min": round(age),
                "risk": round(risk, 2), "reward": round(reward, 2)})
    word = "Breakout above" if side > 0 else "Breakdown below"
    note = (f"{where} {word} the base on the {t_last:%d %b %H:%M} hourly candle; stop {stop:,.0f}, target {target:,.0f} "
            f"(base height {ht:,.0f}).")
    if age > config.V4_SWING_FRESH_MIN:
        out.update(state="stale", note=note + f" Signal is {age:.0f} min old: too late to enter.")
    elif risk <= 0:
        out.update(state="failed", note=note + " Spot is already back beyond the stop.")
    elif reward < config.V4_MIN_RR * risk:
        out.update(state="thin", note=note + f" Reward {reward:,.0f} is under {config.V4_MIN_RR:g}× the risk {risk:,.0f} from here: skipped.")
    else:
        out.update(state="breakout_up" if side > 0 else "breakdown", note=note)
    return out


# ---------------------------------------------------------------------- intraday: range or flip
def vix_usual(vix_daily: dict | None, today: str) -> tuple[float | None, float]:
    """(previous close, usual daily % change) from the vix_daily doc {date: close}."""
    vals = [(k, float(v)) for k, v in sorted((vix_daily or {}).items()) if k < today and v]
    prev = vals[-1][1] if vals else None
    ch = [abs(b / a - 1) * 100 for (_, a), (_, b) in zip(vals[:-1], vals[1:])][-20:]
    usual = sum(ch) / len(ch) if len(ch) >= 5 else config.V4_VIX_USUAL_FALLBACK
    return prev, usual


def premium_level(atm_iv: float | None, rv10: float | None, vix_rank: float | None) -> tuple[str, str]:
    ivrv = atm_iv / rv10 if atm_iv and rv10 else None
    bits = [f"IV {atm_iv:.1f}% = {ivrv:.2f}× 10-day realised {rv10:.1f}%" if ivrv else "IV vs realised: no data"]
    if vix_rank is not None:
        bits.append(f"VIX rank {vix_rank:.0f}")
    rich = (ivrv is not None and ivrv >= config.V4_RICH_IVRV) or (vix_rank is not None and vix_rank >= config.V4_RICH_RANK)
    low = (ivrv is not None and ivrv < config.V4_CHEAP_IVRV) or (vix_rank is not None and vix_rank < config.V4_CHEAP_RANK)
    level = "rich" if rich else "low" if low else "normal"
    return level, ", ".join(bits)


def intraday_regime(path: pd.DataFrame | None, vix_path: pd.Series | None, iv_ref: float | None, spot: float,
                    vix_now: float | None, vix_prev: float | None, usual: float, now: datetime) -> dict:
    """path: today's snapshots (ts, spot) incl. now; vix_path: today's India VIX by snapshot time.
    Returns state range / flip / early, with the flip time and side."""
    out = {"state": "early", "note": "Waiting for the 09:30 reference.", "spike_pct": round(config.V4_VIX_SPIKE * usual, 2)}
    if path is None or path.empty:
        return out
    p = path.copy()
    p["ts"] = pd.to_datetime(p.ts)
    p = p[p.ts.dt.strftime("%H:%M") >= config.V4_REF_TIME].sort_values("ts")
    if p.empty or not iv_ref:
        return out
    ref = float(p.spot.iloc[0])
    em = ref * iv_ref / 100 * math.sqrt((345 / 375) / config.TRADING_DAYS)
    band = config.V4_BAND_EM * em
    lim = config.V4_VIX_SPIKE * usual
    out.update({"ref": round(ref, 2), "ref_ts": p.ts.iloc[0].strftime("%H:%M"), "em": round(em, 2),
                "band": [round(ref - band, 2), round(ref + band, 2)], "vix_prev": vix_prev, "vix_now": vix_now,
                "vix_chg": round((vix_now / vix_prev - 1) * 100, 2) if vix_now and vix_prev else None,
                "vix_exit": round(vix_prev * (1 + lim / 100), 2) if vix_prev else None})
    vp = vix_path.copy() if vix_path is not None else pd.Series(dtype=float)
    if len(vp):
        vp.index = pd.to_datetime(vp.index)
    flip = None
    for r in p.itertuples():
        move = float(r.spot) - ref
        v = float(vp.asof(r.ts)) if len(vp) and not pd.isna(vp.asof(r.ts)) else None
        if abs(move) > band:
            flip = (r.ts, 1 if move > 0 else -1, f"spot moved {move:+,.0f} from the {out['ref_ts']} price {ref:,.0f} (band ±{band:,.0f})")
            break
        if v and vix_prev and (v / vix_prev - 1) * 100 > lim:
            flip = (r.ts, 1 if move >= 0 else -1, f"India VIX {v:.2f} is up {(v / vix_prev - 1) * 100:.1f}% on the day (spike = over {lim:.1f}%)")
            break
    if flip:
        ft, side, why = flip
        out.update(state="flip", flip_ts=ft.strftime("%Y-%m-%dT%H:%M"), flip_side=side, flip_reason=why,
                   flip_age=round((pd.Timestamp(now) - ft).total_seconds() / 60),
                   note=f"Range ended at {ft:%H:%M}: {why}. No new short options today; directional ideas instead.")
    else:
        out.update(state="range", note=f"Range: spot within ±{band:,.0f} ({config.V4_BAND_EM:g}× the day's expected move) of the "
                                       f"{out['ref_ts']} price {ref:,.0f}, and no VIX spike (exit if VIX passes "
                                       f"{out['vix_exit'] or '–'}).")
    return out
