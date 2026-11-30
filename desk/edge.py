"""Index view from Greeks + price (22 Nov 2026): direction, volatility regime, gamma regime.

Replaces the old 5-factor OI/PCR score on Suggested index trades. The old score lagged
because every factor measured positioning, which follows price. Here price leads:

Direction score -100..+100 = sum of weight x factor (each factor -1..+1):
    momentum  25  intraday: spot move over the last 30 min in expected-move units
                  (1.5 sigma = full); swing: today's move + the 3-day move, same units
    structure 20  intraday: place in the day's range, vs the open, vs yesterday's close;
                  swing: vs the 5- and 20-day averages of daily closes and their slope
    flow      20  delta-weighted change in OI (writers' delta), last 30 min / the day
    futures   15  futures build-up (last 60 min intraday, the day for swing); SENSEX has none
    skew      10  change in the 25-delta risk reversal: put skew rising = bearish
    ivpx      10  ATM IV against the price move: falling price + rising IV = fear (bearish),
                  rising price + rising IV = buyers chasing calls, etc.
Missing factors (no futures feed, no history yet) are left out and the weights rescaled.
Moderate at |30|, Strong at |55|. A direction also needs price to agree (momentum or
structure at least 0.15 the same way); otherwise "positions lean X, price has not moved".

Volatility regime: cheap / normal / rich from three votes: India VIX level, ATM IV vs 10-day
realised volatility, VIX rank (once 20 sessions are stored). Expanding / contracting from the
change in ATM IV (window as above) or India VIX today.

Gamma regime: call and put gamma walls (largest gamma x OI above / below the forward).
Spot between them and walls within 2.5 expected moves = range (suits selling); spot beyond
the wall as it stood earlier (60 min ago intraday, previous session for swing) = breakout
(writers covering adds to the move); else open. Walls are picked around spot.
"""

from __future__ import annotations

import math
from datetime import datetime

import numpy as np
import pandas as pd

from . import config, engine, greeks


def _clip(x: float, lim: float = 1.0) -> float:
    return float(max(-lim, min(lim, x)))


def sigma_pts(spot: float, iv_pct: float, minutes: float) -> float:
    """Expected 1-sigma move in points over `minutes` of trading time."""
    return spot * iv_pct / 100.0 * math.sqrt(minutes / (config.TRADING_DAYS * config.SESSION_MIN))


def expected_move(spot: float, iv_pct: float | None, sessions: float) -> float | None:
    return spot * iv_pct / 100.0 * math.sqrt(sessions / config.TRADING_DAYS) if iv_pct else None


def _factor(key: str, name: str, reading: str, val: float | None, note: str = "") -> dict:
    return {"key": key, "factor": name, "reading": reading, "value": None if val is None else round(val, 3),
            "weight": config.EDGE_WEIGHTS[key], "note": note}


def _at_or_before(df: pd.DataFrame, t: pd.Timestamp, col: str):
    d = df[df.ts <= t]
    return None if d.empty else d.iloc[-1][col]


# ---------------------------------------------------------------------- factors
def f_momentum(mode, spot, iv, path, day_q, closes, now):
    if not iv:
        return _factor("momentum", "Price momentum", "–", None, "No IV")
    if mode == "intraday":
        t0 = pd.Timestamp(now) - pd.Timedelta(minutes=config.MOM_LOOKBACK_MIN)
        ref = _at_or_before(path, t0 + pd.Timedelta(minutes=5), "spot") if path is not None and not path.empty else None
        mins = config.MOM_LOOKBACK_MIN
        label = "last 30 min"
        if ref is None:
            ref = (day_q or {}).get("open") or (path.spot.iloc[0] if path is not None and not path.empty else None)
            open_t = datetime(now.year, now.month, now.day, 9, 15)
            mins = max(5.0, (now - open_t).total_seconds() / 60)
            label = "since the open"
        if not ref:
            return _factor("momentum", "Price momentum", "–", None, "No earlier price yet")
        move = spot - float(ref)
        z = move / sigma_pts(spot, iv, mins)
        return _factor("momentum", f"Price momentum ({label})", f"{move:+,.0f} pts ({z:+.1f}σ)", _clip(z / config.MOM_FULL_Z))
    pc = (day_q or {}).get("prev_close") or (float(closes.iloc[-1]) if closes is not None and len(closes) else None)
    if not pc:
        return _factor("momentum", "Price momentum", "–", None, "No previous close")
    z1 = (spot - pc) / sigma_pts(spot, iv, config.SESSION_MIN)
    parts, read = [z1], f"today {spot - pc:+,.0f} ({z1:+.1f}σ)"
    if closes is not None and len(closes) >= 3:
        c3 = float(closes.iloc[-3])
        z3 = (spot - c3) / sigma_pts(spot, iv, 3 * config.SESSION_MIN)
        parts.append(z3)
        read += f", 3 days {spot - c3:+,.0f} ({z3:+.1f}σ)"
    return _factor("momentum", "Price momentum (today, 3 days)", read, _clip(np.mean(parts) / config.MOM_FULL_Z))


def f_structure(mode, spot, iv, path, day_q, closes):
    if not iv:
        return _factor("structure", "Price structure", "–", None, "No IV")
    sd = sigma_pts(spot, iv, config.SESSION_MIN)
    if mode == "intraday":
        q = day_q or {}
        pts = list(path.spot) if path is not None and not path.empty else []
        hi = max([x for x in [q.get("high")] + pts if x] or [spot, spot])
        lo = min([x for x in [q.get("low")] + pts if x] or [spot, spot])
        op = q.get("open") or (pts[0] if pts else None)
        pc = q.get("prev_close")
        parts, read = [], []
        if hi - lo >= 0.3 * sd:
            loc = (spot - lo) / (hi - lo) * 2 - 1
            parts.append(loc)
            read.append(f"{(loc + 1) * 50:.0f}% up the day's range")
        if op:
            parts.append(_clip((spot - op) / (0.5 * sd)))
            read.append(f"{spot - op:+,.0f} vs open")
        if pc:
            parts.append(_clip((spot - pc) / (0.5 * sd)))
            read.append(f"{spot - pc:+,.0f} vs prev close")
        if not parts:
            return _factor("structure", "Price structure (day)", "–", None, "No day range yet")
        return _factor("structure", "Price structure (day)", ", ".join(read), _clip(float(np.mean(parts))))
    if closes is None or len(closes) < 5:
        return _factor("structure", "Price structure (5 / 20-day)", "–", None, "Needs 5+ sessions of closes")
    c = pd.concat([closes, pd.Series([spot])], ignore_index=True)
    s5, s20 = float(c.tail(5).mean()), float(c.tail(20).mean())
    parts = [_clip((spot - s20) / (2 * sd)), _clip((spot - s5) / sd), _clip((s5 - s20) / sd)]
    return _factor("structure", "Price structure (5 / 20-day)",
                   f"{spot - s5:+,.0f} vs 5-day, {spot - s20:+,.0f} vs {min(20, len(c))}-day avg", _clip(float(np.mean(parts))))


def f_flow(mode, g, past):
    use = past if mode == "intraday" else None
    v, parts = greeks.writer_flow(g, use)
    win = "last 30 min" if use is not None else "today"
    note = ("Writers adding bullish delta (puts written / calls covered)" if v > 0.1 else
            "Writers adding bearish delta (calls written / puts covered)" if v < -0.1 else "Balanced")
    return _factor("flow", f"Writer delta flow ({win})", f"calls {parts['calls']:+,.0f} · puts {parts['puts']:+,.0f} Δ-OI", _clip(v), note)


def f_futures(mode, futs, today, fut_expiry, now):
    name = "Futures build-up"
    if futs is None or futs.empty:
        return _factor("futures", name, "No futures feed", None)
    if mode == "swing":
        fd = engine.futures_day(futs, today, fut_expiry)
        if not fd:
            return _factor("futures", name, "–", None)
        return _factor("futures", f"{name} (today)", f"price {fd['fut_pct']:+.2f}%, OI {fd['coi_total']:+,.0f}",
                       engine.STATE_SCORE[fd["state"]], fd["state"])
    t1 = futs.ts.max()
    day = futs[pd.to_datetime(futs.ts).dt.date == pd.Timestamp(t1).date()]
    cands = day[day.ts <= pd.Timestamp(t1) - pd.Timedelta(minutes=config.FUT_LOOKBACK_MIN)].ts
    t0 = cands.max() if not cands.empty else (day.ts.min() if not day.empty else None)
    ch = engine.futures_change(futs, t0, t1) if t0 is not None and t0 != t1 else None
    if not ch:
        return _factor("futures", f"{name} (last 60 min)", "–", None, "Needs two snapshots today")
    st = engine.buildup_state(ch["price_pct"], ch["oi_change"])
    return _factor("futures", f"{name} (last 60 min)", f"price {ch['price_pct']:+.2f}%, OI {ch['oi_change']:+,.0f}",
                   engine.STATE_SCORE[st], st)


def _hist_ref(mode, hist, now):
    """The greeks_hist row to compare with: ~60 min earlier today (intraday) or the previous session's last (swing)."""
    if hist is None or hist.empty:
        return None
    h = hist.sort_values("ts")
    day = pd.Timestamp(now).normalize()
    if mode == "intraday":
        t0 = pd.Timestamp(now) - pd.Timedelta(minutes=config.SKEW_LOOKBACK_MIN)
        hh, mm = (int(x) for x in config.VOL_REF_FROM.split(":"))
        start = day + pd.Timedelta(hours=hh, minutes=mm)      # opening quotes are wide: never compare with 09:15
        d = h[(h.ts >= start) & (h.ts <= t0 + pd.Timedelta(minutes=5))]
        return None if d.empty else d.iloc[-1]
    d = h[h.ts < day]
    return None if d.empty else d.iloc[-1]


def f_skew(mode, rr, ref):
    name = "Put skew change (25Δ)"
    if rr is None:
        return _factor("skew", name, "–", None, "Skew not measurable")
    if ref is None or ref.get("rr25") is None or not math.isfinite(float(ref.get("rr25"))):
        return _factor("skew", name, f"{rr:+.2f} vol pts", None, "No earlier reading yet")
    d = rr - float(ref["rr25"])
    note = "Downside protection getting dearer" if d > 0.2 else "Downside protection getting cheaper" if d < -0.2 else "Steady"
    return _factor("skew", name, f"{rr:+.2f} ({d:+.2f} {'60 min' if mode == 'intraday' else 'vs yesterday'})",
                   _clip(-d / config.SKEW_FULL), note)


def f_ivpx(mode, atm_iv, ref, mom_val):
    name = "IV vs price"
    if atm_iv is None or ref is None or ref.get("atm_iv") is None or mom_val is None:
        return _factor("ivpx", name, "–", None, "No earlier IV reading yet")
    d = atm_iv - float(ref["atm_iv"])
    if abs(mom_val) < 0.2:
        return _factor("ivpx", name, f"IV {d:+.2f} pts, price flat", 0.0, "Price flat")
    up = mom_val > 0
    if d >= config.IV_MOVE:
        v, note = (0.8, "Price up with IV up: buyers chasing calls") if up else (-1.0, "Price down with IV up: fear, sellers in control")
    elif d <= -config.IV_MOVE:
        v, note = (0.5, "Price up with IV easing: steady advance") if up else (-0.3, "Price down without fear: weak selling")
    else:
        v, note = (0.3 if up else -0.3), "IV steady"
    return _factor("ivpx", name, f"ATM IV {atm_iv:.1f}% ({d:+.2f})", v, note)


# ---------------------------------------------------------------------- regimes
def realised_vol(closes: pd.Series | None, n: int) -> float | None:
    if closes is None or len(closes) < n + 1:
        if closes is None or len(closes) < 6:
            return None
        n = len(closes) - 1
    r = np.log(closes.tail(n + 1).astype(float)).diff().dropna()
    return float(r.std(ddof=1) * math.sqrt(config.TRADING_DAYS) * 100) if len(r) >= 5 else None


def vol_regime(mode, atm_iv, ref, vix, rv10, vix_days: pd.Series | None, rv5: float | None = None) -> dict:
    """Volatility state from three votes (VIX level, ATM IV vs realised, VIX rank) and its trend.
    v1 judges IV against 10-day realised; v2 (30 Nov 2026) against the lower of 5- and 10-day, so a market that
    has gone quiet does not make options look cheap on last week's movement. Both are returned (v2 under "v2")."""
    v, vpct = (vix or {}).get("last"), (vix or {}).get("pchange")
    base, notes = 0, []
    if v is not None:
        if v <= config.VIX_LOW:
            base -= 1
            notes.append(f"India VIX {v:.1f} is low")
        elif v >= config.VIX_HIGH:
            base += 1
            notes.append(f"India VIX {v:.1f} is high")
        else:
            notes.append(f"India VIX {v:.1f} is normal")

    def ivrv_vote(rv, word):
        ivrv = atm_iv / rv if atm_iv and rv else None
        if ivrv is None:
            return 0, None, None
        if ivrv < config.IVRV_CHEAP:
            return -1, ivrv, f"IV {atm_iv:.1f}% is below {word} {rv:.1f}% (cheap)"
        if ivrv > config.IVRV_RICH:
            return 1, ivrv, f"IV {atm_iv:.1f}% is well above {word} {rv:.1f}% (rich)"
        return 0, ivrv, f"IV {atm_iv:.1f}% vs {word} {rv:.1f}% (fair)"

    rv_f = min(x for x in (rv5, rv10) if x is not None) if config.RV_FORECAST == "min" and (rv5 or rv10) else rv10
    word_f = ("5-day" if rv_f == rv5 and rv_f != rv10 else "10-day") + " realised"
    vote1, ivrv1, note1 = ivrv_vote(rv10, "10-day realised")
    vote2, ivrv2, note2 = ivrv_vote(rv_f, word_f)
    rank, rvote, rnote = None, 0, None
    if v is not None and vix_days is not None and len(vix_days) >= config.VIX_RANK_MIN_DAYS:
        lo, hi = float(vix_days.min()), float(vix_days.max())
        rank = (v - lo) / (hi - lo) * 100 if hi > lo else 50.0
        rvote = -1 if rank <= config.VIX_RANK_CHEAP else 1 if rank >= config.VIX_RANK_RICH else 0
        rnote = f"VIX rank {rank:.0f} of 100 over {len(vix_days)} sessions"
    d_iv = atm_iv - float(ref["atm_iv"]) if atm_iv and ref is not None and ref.get("atm_iv") else None
    trend = "steady"
    if (d_iv is not None and d_iv >= config.VOL_EXPAND_IV) or (vpct is not None and vpct >= config.VIX_RISE_PCT):
        trend = "expanding"
    elif (d_iv is not None and d_iv <= -config.VOL_EXPAND_IV) or (vpct is not None and vpct <= -config.VIX_RISE_PCT):
        trend = "contracting"

    def pack(vote, ivrv, note, rv):
        votes = base + vote + rvote
        n = notes + [x for x in (note, rnote) if x] + ([f"volatility {trend}"] if trend != "steady" else [])
        return {"state": "cheap" if votes <= -1 else "rich" if votes >= 1 else "normal", "votes": votes,
                "iv_rv": ivrv, "rv": rv, "note": "; ".join(n) + "."}

    out = {**pack(vote1, ivrv1, note1, rv10), "trend": trend, "vix": v, "vix_pct": vpct, "atm_iv": atm_iv,
           "rv10": rv10, "rv5": rv5, "vix_rank": rank, "d_iv": d_iv}
    out["v2"] = pack(vote2, ivrv2, note2, rv_f)
    return out


def view_v2(v: dict, now: datetime) -> dict:
    """Rule set v2 view (30 Nov 2026): v2 volatility state, a direction needs |score| >= V2_EDGE_MODERATE, and the
    volatility playbook. Everything else is the v1 view."""
    vol = {**v["vol"], **v["vol"]["v2"]}
    direction, strength = v["direction"], v["strength"]
    if direction != "NEUTRAL" and abs(v["score"]) < config.V2_EDGE_MODERATE:
        direction, strength = "NEUTRAL", ""
    return {**v, "vol": vol, "direction": direction, "strength": strength, "ruleset": "v2",
            "playbook": playbook(v["mode"], v["spot"], vol, v["gamma"], now)}


def playbook(mode: str, spot: float, vol: dict, gam: dict, now: datetime) -> dict:
    """Which family of ideas the market supports (30 Nov 2026).

    long_vol      2+ long-volatility triggers: option buying, long straddle, debit spreads
    pinned_sell   spot inside the gamma walls, volatility not expanding, IV >= realised or VIX rank > 30:
                  iron condor at the walls, credit spreads
    pinned_cheap  pinned, but IV is too cheap to sell and there is no trigger to buy: no trade
    no_vol_edge   neither: directional ideas without long volatility (debit spread, futures + covered option / collar)
    """
    trig = []
    if str(gam.get("regime", "")).startswith("breakout"):
        trig.append("gamma breakout")
    rank, vix, rv5, rv10 = vol.get("vix_rank"), vol.get("vix"), vol.get("rv5"), vol.get("rv10")
    low = (rank <= config.LV_VIX_RANK_MAX) if rank is not None else (vix is not None and vix <= config.VIX_LOW)
    if low and rv5 is not None and rv10 is not None and rv5 > rv10:
        trig.append(f"{'VIX rank ' + format(rank, '.0f') if rank is not None else 'VIX ' + format(vix, '.1f')} low and 5-day realised {rv5:.1f}% > 10-day {rv10:.1f}%")
    d0 = now.date()
    days = config.LV_EVENT_DAYS[mode]
    ev = [f"{n} {k}" for k, n in sorted(config.EVENT_DATES.items())
          if 0 <= (datetime.strptime(k, "%Y-%m-%d").date() - d0).days <= days]
    if ev:
        trig.append("event: " + ", ".join(ev))
    cw, pw, cw0, pw0 = gam.get("call_wall"), gam.get("put_wall"), gam.get("call_wall_ref"), gam.get("put_wall_ref")
    for w, w0, nm in ((cw, cw0, "call"), (pw, pw0, "put")):
        if w and w0 and w != w0 and abs(spot - w) / spot * 100 <= config.LV_WALL_NEAR_PCT:
            trig.append(f"spot at the shifting {nm} wall {w:,.0f} (was {w0:,.0f})")
            break
    n = len(trig)
    pinned = gam.get("regime") == "range" and vol.get("trend") != "expanding"
    ivrv = vol.get("iv_rv")
    sell_ok = (ivrv is not None and ivrv >= config.PB_SELL_IVRV_MIN) or (rank is not None and rank > config.PB_SELL_VIX_RANK_MIN)
    if n >= config.LV_MIN_TRIGGERS:
        state, label = "long_vol", "Long volatility"
        note = "Enough triggers for a move: option buying and long straddles are allowed."
    elif pinned and sell_ok:
        state, label = "pinned_sell", "Pinned: sell premium"
        note = "Spot is pinned between the gamma walls and options are not cheap: defined-risk selling at the walls fits; option buying is blocked."
    elif pinned:
        state, label = "pinned_cheap", "No trade"
        parts = ([f"IV/realised {ivrv:.2f}"] if ivrv is not None else []) + ([f"VIX rank {rank:.0f}"] if rank is not None else [])
        note = ("Spot is pinned between the gamma walls, but options are too cheap to sell"
                + (f" ({', '.join(parts)})" if parts else "") + " and there is no trigger to buy: stand aside.")
    else:
        state, label = "no_vol_edge", "No volatility edge"
        note = "No long-volatility trigger: directional ideas only through spreads or futures; option buying and straddles are blocked."
    return {"state": state, "label": label, "triggers": trig, "n_triggers": n, "need": config.LV_MIN_TRIGGERS,
            "long_vol": state == "long_vol", "pinned": state.startswith("pinned"), "sell_ok": bool(sell_ok), "note": note}


def gamma_regime(spot: float, info: dict, em: float | None, ref=None) -> dict:
    """Walls are re-picked around spot every snapshot, so spot is never beyond the CURRENT wall.
    A breakout is spot beyond the wall as it stood earlier (ref: ~60 min ago intraday, the previous
    session's last reading for swing)."""
    cw, pw, pin = info.get("call_wall"), info.get("put_wall"), info.get("pin")
    out = {"call_wall": cw, "put_wall": pw, "pin": pin, "regime": "open", "near_pin": False}
    if pin and em:
        out["near_pin"] = abs(spot - pin) <= 0.25 * em
    def _f(k):
        try:
            v = float(ref.get(k)) if ref is not None and ref.get(k) is not None else None
        except (TypeError, ValueError):
            v = None
        return v if v is not None and math.isfinite(v) else None
    cw0, pw0 = _f("call_wall"), _f("put_wall")
    out.update({"call_wall_ref": cw0, "put_wall_ref": pw0})
    if cw0 and spot > cw0:
        out["regime"], out["note"] = "breakout_up", f"Spot has broken above the earlier call gamma wall {cw0:,.0f}: call writers covering adds to rallies."
    elif pw0 and spot < pw0:
        out["regime"], out["note"] = "breakout_down", f"Spot has broken below the earlier put gamma wall {pw0:,.0f}: put writers covering adds to falls."
    elif cw and pw and em and (cw - pw) <= config.GAMMA_RANGE_EM * em:
        out["regime"], out["note"] = "range", f"Spot inside the gamma walls {pw:,.0f}–{cw:,.0f}: moves tend to stall at the walls."
    else:
        out["note"] = "Gamma walls are far apart: no pinning."
    if out["near_pin"]:
        out["note"] += f" Spot is close to the pin strike {pin:,.0f}."
    return out


# ---------------------------------------------------------------------- the view
def build_view(mode: str, symbol: str, g: pd.DataFrame, info: dict, expiry, now: datetime, spot: float,
               past: pd.DataFrame | None, path: pd.DataFrame | None, day_q: dict | None, closes: pd.Series | None,
               hist: pd.DataFrame | None, futs: pd.DataFrame | None, fut_expiry, vix: dict | None,
               vix_days: pd.Series | None) -> dict:
    iv = info.get("atm_iv")
    ref = _hist_ref(mode, hist, now)
    mom = f_momentum(mode, spot, iv, path, day_q, closes, now)
    factors = [mom, f_structure(mode, spot, iv, path, day_q, closes), f_flow(mode, g, past),
               f_futures(mode, futs, now.date(), fut_expiry, now), f_skew(mode, info.get("rr25"), ref),
               f_ivpx(mode, iv, ref, mom["value"])]
    live = [f for f in factors if f["value"] is not None]
    wsum = sum(f["weight"] for f in live)
    for f in factors:
        f["points"] = round(f["value"] * f["weight"] * 100 / wsum, 1) if f["value"] is not None and wsum else None
    score = round(sum(f["points"] for f in live), 1) if wsum else 0.0
    warnings = []
    direction = "LONG" if score >= config.EDGE_MODERATE else "SHORT" if score <= -config.EDGE_MODERATE else "NEUTRAL"
    if direction != "NEUTRAL":
        sgn = 1 if direction == "LONG" else -1
        price_ok = any((f["value"] or 0) * sgn >= config.EDGE_PRICE_GATE for f in factors[:2])
        if not price_ok:
            warnings.append(f"Positions lean {'bullish' if sgn > 0 else 'bearish'} ({score:+.0f}) but price has not moved that way yet: no direction until it does.")
            direction = "NEUTRAL"
    strength = ("Strong" if abs(score) >= config.EDGE_STRONG else "Moderate") if direction != "NEUTRAL" else ""
    sessions = 1 if mode == "intraday" else config.INDEX_IDEA_SESSIONS
    em = expected_move(spot, iv, sessions)
    rv = realised_vol(closes, config.RV_DAYS)
    rv5 = realised_vol(closes, config.RV_SHORT_DAYS) if closes is not None and len(closes) > config.RV_SHORT_DAYS else None
    vol = vol_regime(mode, iv, ref, vix, rv, vix_days, rv5)
    gam = gamma_regime(spot, info, em, ref)
    if wsum < 60:
        warnings.append("Few factors available yet (early in the day or no history): treat the score with care.")
    return {"symbol": symbol, "mode": mode, "ruleset": "v1", "ts": now.strftime("%Y-%m-%dT%H:%M:00"), "spot": spot,
            "fwd": info.get("fwd"), "fwd_src": info.get("fwd_src"), "expiry": str(expiry),
            "dte": (expiry - now.date()).days, "score": score, "direction": direction, "strength": strength,
            "factors": factors, "vol": vol, "gamma": gam, "em": em, "em_sessions": sessions,
            "rr25": info.get("rr25"), "iv_src": info.get("iv_src"), "warnings": warnings}
