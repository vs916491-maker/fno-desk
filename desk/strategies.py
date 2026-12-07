"""Strategy picker for the F&O Index Screener's suggested trades: rule set v3 (7 Dec 2026).

Rule sets v1 and v2 (22 Nov / 30 Nov 2026) were removed on 7 Dec 2026 after the Index Track Record review
(project doc claude/fno-desk-index-record-review-2026-12-07.md): option buying lost Rs 2.93 lakh and futures-based
ideas Rs 2.67 lakh over 23 Nov - 7 Dec, the direction score was right about half the time, and only premium selling
made money. v3 offers two ideas, intraday only (swing views still show direction, volatility and gamma, but no idea):

    Iron fly      weekly NIFTY / SENSEX chain (V3_SELL_SYMBOLS, dte <= V3_SELL_MAX_DTE), entered V3_SELL_FROM-V3_SELL_TO,
                  no strong direction (|score| < V3_DIR_SCORE), no event today (EVENT_DATES). Sell the ATM call and
                  put, buy wings V3_FLY_WING_EM x the expected move from now to the 15:15 exit away. No stop before
                  the wings (the loss is capped by them); time exit 15:15.
    Debit spread  direction with |score| >= V3_DIR_SCORE (any index), from V3_IDEA_FROM to 14:00, no OI wall before
                  the target. Stop at ST_DEBIT_STOP of the debit, target ST_TARGET_R x that (capped by the width).

At most one idea per index per day is logged (idx_record.log_ideas). Every idea carries its legs (with Greeks), net
premium, position Greeks per unit, maximum profit / loss and breakevens at expiry, the checks it passes or fails and
its exit rules. The Index Track Record and My Index Trades use the same rules. Numbers: V3_*, ST_* in desk/config.py.
"""

from __future__ import annotations

import math
from datetime import datetime

import numpy as np
import pandas as pd

from . import config, greeks

GROUP = {"debit_spread": "Option spread", "iron_fly": "Option selling"}


def _sign(leg) -> int:
    return 1 if leg["action"] == "BUY" else -1


def _leg_from_row(r: pd.Series, kind: str, action: str, expiry: str) -> dict:
    k = kind.lower()
    return {"action": action, "type": kind, "strike": float(r.strike), "expiry": expiry,
            "ltp": float(r[f"{k}_ltp"]), "iv": float(r.iv) * 100 if math.isfinite(r.iv) else None,
            "delta": float(r[f"{k}_delta"]), "gamma": float(r.gamma), "theta": float(r[f"{k}_theta"]),
            "vega": float(r.vega)}


def opt_leg(g, kind, target, action, expiry):
    r = greeks.strike_for_delta(g, kind, target)
    return None if r is None else _leg_from_row(r, kind, action, expiry)


def leg_at(g, kind, strike, action, expiry):
    r = g[g.strike == strike]
    if r.empty or not float(r.iloc[0][f"{kind.lower()}_ltp"]) > 0:
        return None
    return _leg_from_row(r.iloc[0], kind, action, expiry)


# ---------------------------------------------------------------------- position maths
def pos_greeks(legs: list[dict]) -> dict:
    out = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
    for l in legs:
        q = _sign(l) * l.get("qty", 1)
        for k in out:
            out[k] += q * float(l.get(k) or 0)
    return {k: round(v, 5) for k, v in out.items()}


def net_premium(legs) -> float:
    """Positive = you pay (debit), negative = you receive (credit). Futures excluded."""
    return float(sum(_sign(l) * l.get("qty", 1) * l["ltp"] for l in legs if l["type"] != "FUT"))


def payoff(legs, S: np.ndarray) -> np.ndarray:
    out = np.zeros_like(S, dtype=float)
    for l in legs:
        q = _sign(l) * l.get("qty", 1)
        if l["type"] == "FUT":
            out += q * (S - l["ltp"])
        elif l["type"] == "CE":
            out += q * (np.maximum(S - l["strike"], 0) - l["ltp"])
        else:
            out += q * (np.maximum(l["strike"] - S, 0) - l["ltp"])
    return out


def risk_profile(legs, spot, em) -> dict:
    ks = [l["strike"] for l in legs if l.get("strike")] + [spot]
    span = max(em or spot * 0.03, spot * 0.01) * 4
    S = np.linspace(min(ks) - span, max(ks) + span, 801)
    p = payoff(legs, S)
    lo_slope, hi_slope = p[1] - p[0], p[-1] - p[-2]
    max_loss = None if (lo_slope > 1e-9 or hi_slope < -1e-9) else float(-p.min())
    max_profit = None if (lo_slope < -1e-9 or hi_slope > 1e-9) else float(p.max())
    be = []
    for i in range(len(S) - 1):
        if p[i] == 0 or (p[i] < 0) != (p[i + 1] < 0):
            x = S[i] if p[i] == 0 else S[i] - p[i] * (S[i + 1] - S[i]) / (p[i + 1] - p[i])
            if not be or abs(x - be[-1]) > 1:
                be.append(round(float(x), 1))
    return {"max_loss": max_loss if max_loss is None or max_loss > 0 else 0.0,
            "max_profit": max_profit, "breakeven": be[:2]}


def _check(text, ok):
    return {"text": text, "ok": bool(ok)}


def strike_beyond(g, kind, level, out: int):
    """First strike with a live price at or beyond `level` (out=+1 above, -1 below)."""
    px = "ce_ltp" if kind == "CE" else "pe_ltp"
    c = g[(g[px] > 0) & (((g.strike >= level - 1e-6) if out > 0 else (g.strike <= level + 1e-6)))]
    if c.empty:
        return None
    return float(c.strike.min() if out > 0 else c.strike.max())


# ---------------------------------------------------------------------- the picker (rule set v3)
def build_ideas(view: dict, g: pd.DataFrame, info: dict, fut: dict | None, levels: dict, now) -> list[dict]:
    mode, bias, strength = view["mode"], view["direction"], view["strength"]
    em, spot, sym = view["em"], view["spot"], view["symbol"]
    fwd, exp, dte = info.get("fwd") or spot, view["expiry"], view["dte"]
    if mode != "intraday" or not em or g is None or g.empty or not g.iv.notna().any():
        return []
    score = float(view.get("score") or 0)
    side = 1 if bias == "LONG" else -1 if bias == "SHORT" else 0
    hm = now.strftime("%H:%M")
    ideas = []
    start_chk = _check(f"After {config.V3_IDEA_FROM}" if hm >= config.V3_IDEA_FROM
                       else f"Before {config.V3_IDEA_FROM}: opening quotes are wide, no ideas yet", hm >= config.V3_IDEA_FROM)

    def add(key, name, legs, checks, fit, why, rules):
        if not legs or any(l is None for l in legs):
            return
        net = net_premium(legs)
        prof = risk_profile(legs, spot, em)
        ideas.append({"strategy": key, "group": GROUP[key], "name": name, "bias": bias, "legs": legs,
                      "net": round(abs(net), 2), "net_kind": "debit" if net >= 0 else "credit",
                      "greeks": pos_greeks(legs), **prof, "checks": checks,
                      "ok": all(c["ok"] for c in checks), "fit": fit, "why": why, "rules": rules})

    # ------------------------------------------------ 1. debit spread on a strong direction
    if side:
        kind = "CE" if side > 0 else "PE"
        stop_em = config.ST_STOP_EM[mode]
        # obstacle = the OI wall in the trade's way (max call OI above for longs, max put OI below for shorts)
        wall = (levels or {}).get("resistance") if side > 0 else (levels or {}).get("support")
        tgt_spot = spot + side * config.ST_TARGET_R * stop_em * em
        blocked = bool(wall and ((side > 0 and spot < wall < tgt_spot) or (side < 0 and tgt_spot < wall < spot)))
        B = opt_leg(g, kind, config.ST_BUY_DELTA, "BUY", exp)
        S_ = opt_leg(g, kind, config.ST_DEBIT_SHORT_DELTA, "SELL", exp)
        if B and S_ and S_["strike"] != B["strike"] and (S_["strike"] - B["strike"]) * side > 0:
            debit = B["ltp"] - S_["ltp"]
            width = abs(S_["strike"] - B["strike"])
            if debit > 0:
                stop = -config.ST_DEBIT_STOP * debit
                tgt = min(-stop * config.ST_TARGET_R, 0.9 * (width - debit))
                add("debit_spread", f"{'Bull call' if side > 0 else 'Bear put'} spread {B['strike']:,.0f}/{S_['strike']:,.0f}",
                    [B, S_],
                    [_check(f"Direction score {score:+.0f}: strong enough (|score| ≥ {config.V3_DIR_SCORE})" if abs(score) >= config.V3_DIR_SCORE
                            else f"Direction score {score:+.0f}: below {config.V3_DIR_SCORE}, the score is a coin toss there", abs(score) >= config.V3_DIR_SCORE),
                     _check(f"Reward {width - debit:,.0f} vs debit {debit:,.0f}", width - debit >= debit),
                     _check(f"{'Call' if side > 0 else 'Put'} OI wall {wall:,.0f} sits before the target {tgt_spot:,.0f}" if blocked
                            else f"No OI wall before the target {tgt_spot:,.0f}", not blocked),
                     start_chk,
                     _check("After 2 pm: little time left for an intraday move" if hm >= "14:00" else "Time left in the session", hm < "14:00")],
                    90 if abs(score) >= config.V3_DIR_SCORE else 40,
                    f"{strength} {'bullish' if side > 0 else 'bearish'} view (score {score:+.0f}). Stop at "
                    f"{config.ST_DEBIT_STOP * 100:.0f}% of the debit, target {config.ST_TARGET_R}x that.",
                    {"stop_pnl": stop, "target_pnl": tgt})
    # ------------------------------------------------ 2. iron fly on the weekly NIFTY / SENSEX chain
    if sym in config.V3_SELL_SYMBOLS:
        t_exit = datetime.combine(now.date(), datetime.strptime(config.INTRADAY_EXIT_TIME, "%H:%M").time())
        mins = max((t_exit - now.replace(tzinfo=None)).total_seconds() / 60, 15)
        em_rem = em * math.sqrt(min(mins, 375) / 375)
        live = g[(g.ce_ltp > 0) & (g.pe_ltp > 0)]
        if not live.empty:
            atm = float(live.strike.values[int(np.argmin(np.abs(live.strike.values - fwd)))])
            kwc = strike_beyond(g, "CE", atm + config.V3_FLY_WING_EM * em_rem, 1)
            kwp = strike_beyond(g, "PE", atm - config.V3_FLY_WING_EM * em_rem, -1)
            if kwc and kwp and kwc > atm > kwp:
                legs = [leg_at(g, "PE", atm, "SELL", exp), leg_at(g, "PE", kwp, "BUY", exp),
                        leg_at(g, "CE", atm, "SELL", exp), leg_at(g, "CE", kwc, "BUY", exp)]
                if all(legs):
                    credit = legs[0]["ltp"] + legs[2]["ltp"] - legs[1]["ltp"] - legs[3]["ltp"]
                    width = max(kwc - atm, atm - kwp)
                    ev = config.EVENT_DATES.get(str(now.date()))
                    in_win = config.V3_SELL_FROM <= hm <= config.V3_SELL_TO
                    if credit > 0:
                        add("iron_fly", f"Iron fly {kwp:,.0f}/{atm:,.0f}/{kwc:,.0f}", legs,
                            [_check(f"Weekly chain ({dte}d to expiry)" if dte <= config.V3_SELL_MAX_DTE
                                    else f"Monthly chain ({dte}d): too little decay in a day", dte <= config.V3_SELL_MAX_DTE),
                             _check(f"Entry window {config.V3_SELL_FROM}–{config.V3_SELL_TO}" if in_win
                                    else f"Outside the entry window {config.V3_SELL_FROM}–{config.V3_SELL_TO}", in_win),
                             _check(f"No strong direction (score {score:+.0f})" if abs(score) < config.V3_DIR_SCORE
                                    else f"Strong direction (score {score:+.0f}): a trend day hurts a short straddle", abs(score) < config.V3_DIR_SCORE),
                             _check(f"Event today: {ev}" if ev else "No scheduled event today", not ev),
                             _check(f"Credit {credit:,.1f} vs max loss {width - credit:,.1f}", width - credit > 0)],
                            85,
                            f"Sell the {atm:,.0f} straddle for the day's time decay; wings {config.V3_FLY_WING_EM:g}x the expected move "
                            f"to {config.INTRADAY_EXIT_TIME} ({em_rem:,.0f} pts) cap the loss. No stop before the wings; square off at "
                            f"{config.INTRADAY_EXIT_TIME}.",
                            {"stop_pnl": -(width - credit), "target_pnl": None})
    for i in ideas:
        r = i["rules"]
        for k in ("stop_pnl", "target_pnl"):
            if r.get(k) is not None:
                r[k] = round(float(r[k]), 2)
        i["exit"] = exit_text(mode, i)
    ideas.sort(key=lambda x: (not x["ok"], -x["fit"]))
    return ideas


def exit_text(mode: str, idea: dict) -> str:
    r = idea["rules"]
    parts = []
    if r.get("spot_stop"):
        parts.append(f"Stop if spot reaches {r['spot_stop']:,.0f}, target {r['spot_target']:,.0f}")
    else:
        if r.get("target_pnl") is None:
            parts.append(f"No stop before the wings (max loss {abs(r['stop_pnl']):,.1f} pts per unit)")
        else:
            parts.append(f"Stop at a loss of {abs(r['stop_pnl']):,.1f} pts, target a gain of {r['target_pnl']:,.1f} pts per unit")
    if r.get("delta_hedge"):
        parts.append(f"hedge with futures when |net delta| > {config.DH_BAND} per lot")
    parts.append(f"square off by {config.INTRADAY_EXIT_TIME}" if mode == "intraday"
                 else f"time exit after {config.INDEX_IDEA_SESSIONS} sessions or the day before expiry")
    return "; ".join(parts) + "."
