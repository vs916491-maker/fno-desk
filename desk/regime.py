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
from datetime import date, datetime, timedelta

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


def swing_setup(df: pd.DataFrame, now: datetime, spot: float | None, m15: pd.DataFrame | None = None,
                fo: dict | None = None) -> dict:
    """Is the last completed hourly candle a breakout / breakdown of a qualifying base? A breakout on today's 09:15
    candle is never traded as it is (his rule, 8 Dec 2026): it needs the 15-minute confirmation in confirm_915()."""
    c = completed_hourly(df, now)
    out = _hourly_breakout(c, now, spot)
    today = pd.Timestamp(now).normalize()
    first = c[(c.index >= today) & (c.index.strftime("%H:%M") == "09:15")] if not c.empty else c
    if out.get("side") and out.get("candle_ts", "").endswith("09:15"):
        return confirm_915(out, m15, now, spot, fo)
    if out["state"] in ("breakout_up", "breakdown") or first.empty or len(c[c.index > first.index[0]]) == 0:
        return out
    # a later candle is not a breakout itself: is today's 09:15 candle still waiting for its confirmation?
    early = _hourly_breakout(c[c.index <= first.index[0]], now, spot)
    return confirm_915(early, m15, now, spot, fo) if early.get("side") else out


def confirm_915(s: dict, m15: pd.DataFrame | None, now: datetime, spot: float | None, fo: dict | None) -> dict:
    """His rule (8 Dec 2026) for a breakout on the 09:15 hourly candle. From 10:15, at least V4_915_MIN_CANDLES
    completed 15-minute candles must close beyond the middle of the 09:15 candle (above for a long) with a high-low
    range of at most V4_915_RANGE_ADR x the average daily range; then a 15-minute candle (closing by V4_915_UNTIL)
    must close beyond that consolidation, and the F&O data must agree at that point: monthly futures OI above the
    day's first snapshot with the futures price up (long build-up; short build-up for a short) AND the monthly PCR
    above the day's first reading (below for a short). SENSEX has no futures feed: PCR only. Stop just beyond the
    consolidation (V4_STOP_BUF), target unchanged (base height from the breakout level), reward >= V4_MIN_RR x risk."""
    side = s["side"]
    o, h, l, cl = s["candle"]
    mid = (h + l) / 2
    head = (f"{'Breakout above' if side > 0 else 'Breakdown below'} the base on today's 09:15 hourly candle "
            f"(base {s['base_low']:,.0f}–{s['base_high']:,.0f}). Opening-candle breakouts need confirmation: ")
    base = {k: s[k] for k in ("candle_ts", "candle_end", "base_high", "base_low", "base_height", "adr", "base_adr", "candle")
            if k in s}
    out = {**base, "checked": now.strftime("%Y-%m-%dT%H:%M"), "side915": side, "mid915": round(mid, 2)}
    lim = config.V4_915_RANGE_ADR * s["adr"]
    rule = (f"{config.V4_915_MIN_CANDLES}+ fifteen-minute candles closing {'above' if side > 0 else 'below'} the 09:15 "
            f"candle's middle {mid:,.0f} within a range of {lim:,.0f} (half the daily range), then a 15-min close beyond "
            f"that range with futures OI and PCR agreeing.")
    if m15 is None or m15.empty:
        out.update(state="wait_915", note=head + rule + " No 15-minute candles from Yahoo yet.")
        return out
    today = pd.Timestamp(now).normalize()
    m = m15[(m15.index >= today + timedelta(hours=10, minutes=15))].copy()
    m["end"] = m.index + timedelta(minutes=15)
    m = m[m.end + timedelta(minutes=3) <= pd.Timestamp(now)]
    trig = None
    for j in range(len(m)):
        row, cons = m.iloc[j], m.iloc[:j]
        if j >= config.V4_915_MIN_CANDLES:
            ch, clo = float(cons.High.max()), float(cons.Low.min())
            beyond = float(row.Close) > ch if side > 0 else float(row.Close) < clo
            if beyond and row.end.strftime("%H:%M") <= config.V4_915_UNTIL:
                trig = (row, ch, clo)
                break
        if (float(row.Close) - mid) * side < 0:
            out.update(state="failed_915", note=head + rule + f" The {m.index[j]:%H:%M} candle closed back past the middle: no trade today.")
            return out
        seen = m.iloc[:j + 1]
        if float(seen.High.max()) - float(seen.Low.min()) > lim:
            out.update(state="failed_915", note=head + rule + f" By {m.index[j]:%H:%M} the 15-min range was wider than {lim:,.0f}: no consolidation.")
            return out
    if trig is None:
        late = pd.Timestamp(now).strftime("%H:%M") > config.V4_915_UNTIL
        out.update(state="failed_915" if late else "wait_915",
                   note=head + rule + (" No confirmation by the cut-off: no trade today." if late else
                                       f" Waiting: {len(m)} candle(s) so far."))
        return out
    row, ch, clo = trig
    age = (pd.Timestamp(now) - row.end).total_seconds() / 60
    stop = clo * (1 - config.V4_STOP_BUF) if side > 0 else ch * (1 + config.V4_STOP_BUF)
    target = s["target"]
    px = float(spot) if spot else float(row.Close)
    risk, reward = (px - stop) * side, (target - px) * side
    out.update({"side": side, "stop": round(stop, 2), "target": round(target, 2), "age_min": round(age),
                "risk": round(risk, 2), "reward": round(reward, 2), "cons": [round(clo, 2), round(ch, 2)],
                "trigger_ts": row.name.strftime("%Y-%m-%dT%H:%M")})
    fo = fo or {}
    if fo.get("exempt"):                     # V4_915_FO_EXEMPT: price confirmation only
        fo = {"exempt": True}
    oi_ok = None if fo.get("oi_now") is None else (fo["oi_now"] > fo["oi_open"] and (fo["px_now"] - fo["px_open"]) * side > 0)
    pcr_ok = None if fo.get("pcr_now") is None else (fo["pcr_now"] - fo["pcr_open"]) * side > 0
    fo_txt = (f"futures OI {fo['oi_open']:,.0f}→{fo['oi_now']:,.0f}, price {fo['px_open']:,.0f}→{fo['px_now']:,.0f}" if oi_ok is not None
              else "no futures OI") + (f"; PCR {fo['pcr_open']:.2f}→{fo['pcr_now']:.2f}" if pcr_ok is not None else "; no PCR")
    if fo.get("exempt"):
        fo_txt = "F&O check not used for this index"
    note = (head + f"held above the middle {mid:,.0f}" if side > 0 else head + f"held below the middle {mid:,.0f}") + \
        (f", 15-min range {clo:,.0f}–{ch:,.0f}, broken at {row.name:%H:%M}; {fo_txt}. Stop {stop:,.0f}, target {target:,.0f}.")
    out["fo"] = {"oi_ok": oi_ok, "pcr_ok": pcr_ok}
    if age > config.V4_915_FRESH_MIN:
        out.update(state="stale", note=note + f" Signal is {age:.0f} min old: too late to enter.")
    elif not fo.get("exempt") and (oi_ok is False or pcr_ok is not True):
        out.update(state="fo_wait", note=note + " F&O data does not confirm (needs futures build-up and PCR in the trade's direction).")
    elif risk <= 0:
        out.update(state="failed", note=note + " Spot is already back beyond the stop.")
    elif risk < config.V4_SWING_MIN_RISK_ADR * out["adr"]:
        out.update(state="tight", note=note + f" The stop is only {risk:,.0f} points away (needs {config.V4_SWING_MIN_RISK_ADR * out['adr']:,.0f}): normal noise would hit it, skipped.")
    elif reward < config.V4_MIN_RR * risk:
        out.update(state="thin", note=note + f" Reward {reward:,.0f} is under {config.V4_MIN_RR:g}× the risk {risk:,.0f}: skipped.")
    else:
        out.update(state="breakout_up" if side > 0 else "breakdown", note=note + " Confirmed.")
    return out


def _hourly_breakout(c: pd.DataFrame, now: datetime, spot: float | None) -> dict:
    """The plain hourly rule on completed candles `c`: is the last one a breakout / breakdown of a qualifying base?"""
    out = {"state": "none", "note": "", "checked": now.strftime("%Y-%m-%dT%H:%M")}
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
    elif risk < config.V4_SWING_MIN_RISK_ADR * out["adr"]:
        out.update(state="tight", note=note + f" The stop is only {risk:,.0f} points away (needs {config.V4_SWING_MIN_RISK_ADR * out['adr']:,.0f}): normal noise would hit it, skipped.")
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


def trading_iv(iv: float, expiry: date, now: datetime) -> float:
    """ATM IV is annualised on calendar days, so an expiry a few sessions away looks dearer than one that spans
    weekends. This restates it on trading days (252 a year), which makes two expiries comparable."""
    left = max((datetime(expiry.year, expiry.month, expiry.day, 15, 30) - now).total_seconds() / 86400, 1 / 24)
    day_left = min(max((datetime(now.year, now.month, now.day, 15, 30) - now).total_seconds() / 60, 0), 375) / 375
    sessions = day_left if config.is_trading_day(now.date()) else 0.0
    d = now.date() + timedelta(days=1)
    while d <= expiry:
        sessions += 1 if config.is_trading_day(d) else 0
        d += timedelta(days=1)
    return iv * math.sqrt((left / 365) / (max(sessions, 0.05) / 252))


def term_structure(near_iv, near_exp: date, far_iv, far_exp: date | None, far_oi: float, now: datetime) -> dict:
    """Calendar spread check: sell the near expiry, buy the later one. ok = near IV above the later one by
    CAL_MIN_GAP points on trading days. Pinned / IV-not-rising / premium are checked where the box is made."""
    out = {"ok": False, "near_iv": near_iv, "far_iv": far_iv, "far_expiry": str(far_exp) if far_exp else None, "gap": None}
    if not far_exp or not near_iv or not far_iv:
        return out | {"note": "no reading for the later expiry"}
    out["gap"] = gap = round(trading_iv(near_iv, near_exp, now) - trading_iv(far_iv, far_exp, now), 2)
    if (near_exp - now.date()).days < config.CAL_MIN_DTE:
        note = "the near expiry is too close"
    elif far_oi < config.CAL_MIN_FAR_OI:
        note = "the later expiry is too thinly traded"
    elif gap > config.CAL_MAX_GAP:
        note = "the gap is too large to be a real quote"
    elif gap < config.CAL_MIN_GAP:
        note = "near-expiry IV is not above the later one"
    else:
        return out | {"ok": True, "note": "near-expiry IV is above the later one"}
    return out | {"note": note}


def intraday_regime(path: pd.DataFrame | None, vix_path: pd.Series | None, iv_ref: float | None, spot: float,
                    vix_now: float | None, vix_prev: float | None, usual: float, now: datetime,
                    prev_close: float | None = None, score: float | None = None) -> dict:
    """path: today's snapshots (ts, spot) incl. now; vix_path: today's India VIX by snapshot time.
    Returns state range / flip / early, with the flip time and side. A band flip takes the side of the move. A VIX
    flip has no side of its own (24 Dec 2026; it used to default to long at 09:30): spot vs prev_close, and the
    direction score must agree, else flip_side 0 = wait (read again at every snapshot)."""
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
            flip = ("band", r.ts, 1 if move > 0 else -1, f"spot moved {move:+,.0f} from the {out['ref_ts']} price {ref:,.0f} (band ±{band:,.0f})")
            break
        if v and vix_prev and (v / vix_prev - 1) * 100 > lim:
            flip = ("vix", r.ts, 0, f"India VIX {v:.2f} is up {(v / vix_prev - 1) * 100:.1f}% on the day (spike = over {lim:.1f}%)")
            break
    if flip:
        kind, ft, side, why = flip
        tail = "No new short options today; directional ideas instead."
        if kind == "vix":
            gap = float(spot) - float(prev_close) if prev_close else 0.0
            by_px = (gap > 0) - (gap < 0)
            by_score = 0 if score is None or abs(score) < config.V4_FLIP_MIN_SCORE else (1 if score > 0 else -1)
            side = by_px if by_px and by_px == by_score else 0
            seen = (f"spot is {gap:+,.0f} from yesterday's close" if prev_close else "yesterday's close is missing") + \
                (f" and the direction score is {score:+.0f}" if score is not None else " and there is no direction score")
            tail = (f"Direction {'up' if side > 0 else 'down'}: {seen}. No new short options today." if side else
                    f"Direction not clear, so wait: {seen}. No new short options today.")
        out.update(state="flip", flip_kind=kind, flip_ts=ft.strftime("%Y-%m-%dT%H:%M"), flip_side=side, flip_reason=why,
                   flip_age=round((pd.Timestamp(now) - ft).total_seconds() / 60),
                   note=f"Range ended at {ft:%H:%M}: {why}. {tail}")
    else:
        out.update(state="range", note=f"Range: spot within ±{band:,.0f} ({config.V4_BAND_EM:g}× the day's expected move) of the "
                                       f"{out['ref_ts']} price {ref:,.0f}, and no VIX spike (exit if VIX passes "
                                       f"{out['vix_exit'] or '–'}).")
    return out
