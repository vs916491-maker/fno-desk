"""Strategy picker for the F&O Index Screener's suggested trades: rule set v4 (7 Dec 2026, his design).

The market condition (desk/regime.py) decides what is offered; v3 (iron fly + debit spread) was replaced the same
evening before it ever ran, and v1 / v2 were removed earlier that day. Backtest: project doc
claude/fno-desk-regime-backtest-2026-12-07.md.

    Intraday, NIFTY / SENSEX (weekly chain)
      range, V4_SELL_FROM-V4_SELL_TO     short strangle: rich premium 2 strikes out, normal 4 strikes out, very low
                                         premium nothing. Naked (his choice): closed when the condition flips (VIX
                                         spike or a V4_BAND_EM x EM move from 09:30), at a loss of V4_SELL_STOP x
                                         the credit, or at 15:15.
      flip (up to V4_DIR_UNTIL, within V4_DIR_FRESH_MIN of it)
                                         buy the ATM weekly option in the flip's direction; when VIX / IV is spiking,
                                         futures + a V4_HEDGE_DELTA OTM option instead. Stop V4_DIR_STOP_EM x EM on
                                         spot, target ST_TARGET_R x that, square off 15:15.
    Swing, all 5 indices (monthly chain, 7+ days to expiry else next month; futures)
      hourly base breakout / breakdown   futures + V4_HEDGE_DELTA OTM option (best tested), and as the alternative
                                         ATM option buying (target: premium doubles) or, when premium is rich and
                                         India VIX is not rising, a credit spread on the other side (no naked buying
                                         on rich premium, his rule). Stop just beyond the breakout
                                         candle, target = base height, time exit at 15:15 of the 3rd session.

Every idea carries its legs (with Greeks), net premium, position Greeks per unit, maximum profit / loss and
breakevens at expiry, the checks it passes or fails and its exit rules. The Index Track Record and My Index Trades
use the same rules. Numbers: V4_*, ST_* in desk/config.py.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import config, greeks

GROUP = {"strangle": "Option selling", "long_option": "Option buying", "fut_hedge": "Futures with hedge",
         "credit_spread": "Option selling"}


def _sign(leg) -> int:
    return 1 if leg["action"] == "BUY" else -1


def _leg_from_row(r: pd.Series, kind: str, action: str, expiry: str) -> dict:
    k = kind.lower()
    return {"action": action, "type": kind, "strike": float(r.strike), "expiry": expiry,
            "ltp": float(r[f"{k}_ltp"]), "iv": float(r.iv) * 100 if math.isfinite(r.iv) else None,
            "delta": float(r[f"{k}_delta"]), "gamma": float(r.gamma), "theta": float(r[f"{k}_theta"]),
            "vega": float(r.vega)}


def opt_leg(g, kind, target, action, expiry, lo=None, hi=None):
    """Strike nearest `target` delta with good OI (V4_OI_MIN_FRAC of the band's top OI); band lo..hi, default
    target +/- V4_LEG_BAND."""
    lo = target - config.V4_LEG_BAND if lo is None else lo
    hi = target + config.V4_LEG_BAND if hi is None else hi
    r = greeks.liquid_strike_for_delta(g, kind, target, lo, hi, config.V4_OI_MIN_FRAC)
    if r is None:
        return None
    leg = _leg_from_row(r, kind, action, expiry)
    leg["oi"] = float(r[f"{kind.lower()}_oi"])
    return leg


def leg_at(g, kind, strike, action, expiry):
    r = g[g.strike == strike]
    if r.empty or not float(r.iloc[0][f"{kind.lower()}_ltp"]) > 0:
        return None
    return _leg_from_row(r.iloc[0], kind, action, expiry)


def fut_legs(action: str, fut: dict | None, g: pd.DataFrame, fwd: float, expiry: str) -> list[dict] | None:
    """Index futures leg; SENSEX (no futures feed) uses a synthetic future: ATM call and put."""
    if fut and fut.get("ltp"):
        return [{"action": action, "type": "FUT", "strike": None, "expiry": fut.get("expiry") or expiry,
                 "ltp": float(fut["ltp"]), "delta": 1.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "iv": None,
                 "basis": float(fut["ltp"]) - fwd}]
    atm = float(g.strike.values[int(np.argmin(np.abs(g.strike.values - fwd)))])
    other = "SELL" if action == "BUY" else "BUY"
    c, p = leg_at(g, "CE", atm, action, expiry), leg_at(g, "PE", atm, other, expiry)
    if not c or not p:
        return None
    c["synthetic"] = p["synthetic"] = True
    return [c, p]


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


def revalue(legs, F_new: float, T: float) -> float:
    """P&L per unit if the forward moved to F_new now (same IV, same time)."""
    pnl = 0.0
    for l in legs:
        q = _sign(l) * l.get("qty", 1)
        if l["type"] == "FUT":
            now = F_new + float(l.get("basis") or 0)
        else:
            now = greeks.price(F_new, l["strike"], T, (l.get("iv") or 15) / 100, l["type"])
        pnl += q * (now - l["ltp"])
    return pnl


def _check(text, ok):
    return {"text": text, "ok": bool(ok)}


def strike_beyond(g, kind, level, out: int):
    """First strike with a live price at or beyond `level` (out=+1 above, -1 below)."""
    px = "ce_ltp" if kind == "CE" else "pe_ltp"
    c = g[(g[px] > 0) & (((g.strike >= level - 1e-6) if out > 0 else (g.strike <= level + 1e-6)))]
    if c.empty:
        return None
    return float(c.strike.min() if out > 0 else c.strike.max())


# ---------------------------------------------------------------------- the picker (rule set v4)
def _atm(g: pd.DataFrame, fwd: float) -> float | None:
    live = g[(g.ce_ltp > 0) & (g.pe_ltp > 0)]
    if live.empty:
        return None
    return float(live.strike.values[int(np.argmin(np.abs(live.strike.values - fwd)))])


def build_ideas(view: dict, g: pd.DataFrame, info: dict, fut: dict | None, levels: dict, now) -> list[dict]:
    mode, spot, sym = view["mode"], view["spot"], view["symbol"]
    em, exp, dte = view["em"], view["expiry"], view["dte"]
    fwd, T = info.get("fwd") or spot, info.get("T")
    if g is None or g.empty or not g.iv.notna().any():
        return []
    hm = now.strftime("%H:%M")
    step = config.INDICES.get(sym, {}).get("strike_step") or 50
    ideas = []

    def add(key, name, bias, legs, checks, fit, why, rules, extra=None):
        if not legs or any(l is None for l in legs):
            return
        net = net_premium(legs)
        prof = risk_profile(legs, spot, em)
        ideas.append({"strategy": key, "group": GROUP[key], "name": name, "bias": bias, "legs": legs,
                      "net": round(abs(net), 2), "net_kind": "debit" if net >= 0 else "credit",
                      "greeks": pos_greeks(legs), **prof, "checks": checks,
                      "ok": all(c["ok"] for c in checks), "fit": fit, "why": why, "rules": rules, **(extra or {})})

    def spot_rules(legs, stop, tgt):
        return {"spot_stop": round(stop, 1), "spot_target": round(tgt, 1),
                "stop_pnl": revalue(legs, fwd + (stop - spot), T), "target_pnl": revalue(legs, fwd + (tgt - spot), T)}

    def directional(side, stop, tgt, spiking, mode_word, sessions_word, kind_tag):
        """Futures + OTM hedge and ATM option buying in the direction `side`; the preferred one gets the higher fit."""
        kind, okind = ("CE", "PE") if side > 0 else ("PE", "CE")
        bias = "LONG" if side > 0 else "SHORT"
        F_legs = fut_legs("BUY" if side > 0 else "SELL", fut, g, fwd, exp)
        H = opt_leg(g, okind, config.V4_HEDGE_DELTA, "BUY", exp, config.V4_HEDGE_DELTA, config.V4_HEDGE_DMAX)
        lvl = (view.get("premium") or {}).get("level")
        # his rule 5: no naked option buying as the preferred trade when premium is rich
        prefer_fut = kind_tag == "swing" or spiking or lvl == "rich"
        if F_legs and H:
            legs = F_legs + [H]
            add("fut_hedge", f"{'Long' if side > 0 else 'Short'} futures + buy {H['strike']:,.0f} {okind}", bias, legs, [],
                90 if prefer_fut else 70,
                f"{mode_word}: futures for the move, the {H['strike']:,.0f} {okind} (delta {abs(H['delta']):.2f}, OI {H.get('oi', 0):,.0f}) caps a gap against it. "
                f"Stop {stop:,.0f}, target {tgt:,.0f} on spot; {sessions_word}."
                + (" SENSEX has no futures feed: the future is a synthetic (ATM call and put)." if F_legs[0]["type"] != "FUT" else ""),
                spot_rules(legs, stop, tgt), {"role": "main" if prefer_fut else "alternative"})
        # swing on rich premium with VIX not rising (his rules 3 and 5, 7 Dec 2026): no naked buying; the alternative
        # is a credit spread on the other side (sell V4_CS_SHORT_DELTA, buy V4_CS_WING_DELTA), take 50% of the credit
        vix_pct = (view.get("vol") or {}).get("vix_pct")
        if kind_tag == "swing" and lvl == "rich" and (vix_pct is None or vix_pct <= 0):
            Sh = opt_leg(g, okind, config.V4_CS_SHORT_DELTA, "SELL", exp)
            Wg = opt_leg(g, okind, config.V4_CS_WING_DELTA, "BUY", exp)
            if Sh and Wg and (Sh["strike"] - Wg["strike"]) * side > 0:
                credit = Sh["ltp"] - Wg["ltp"]
                if credit > 0:
                    legs = [Sh, Wg]
                    r = spot_rules(legs, stop, tgt)
                    r.update({"target_pnl": round(config.V4_CS_TAKE * credit, 2), "pnl_target": True})
                    add("credit_spread", f"{'Bull put' if side > 0 else 'Bear call'} spread {Sh['strike']:,.0f}/{Wg['strike']:,.0f}", bias, legs, [], 70,
                        f"{mode_word}, rich premium and India VIX not rising: sell the {Sh['strike']:,.0f} {okind} (delta {abs(Sh['delta']):.2f}), "
                        f"buy the {Wg['strike']:,.0f} {okind} for {credit:,.1f} credit. Take {config.V4_CS_TAKE * 100:.0f}% of the credit; "
                        f"stop when spot reaches {stop:,.0f}; {sessions_word}.", r, {"role": "alternative"})
            return                                          # rich premium on a swing: no naked buying at all
        k = _atm(g, fwd)
        L = leg_at(g, kind, k, "BUY", exp) if k else None
        if L:
            r = spot_rules([L], stop, tgt)
            if kind_tag == "swing":
                r["target_pnl"] = round(L["ltp"], 2)          # premium doubles (or the spot target, whichever first)
                r["pnl_target"] = True
            add("long_option", f"Buy {k:,.0f} {kind}", bias, [L], [], 70 if prefer_fut else 90,
                f"{mode_word}: ATM {kind} for {L['ltp']:,.1f}."
                + (" Target: the premium doubles or spot reaches the target, whichever comes first;" if kind_tag == "swing" else "")
                + f" stop when spot reaches {stop:,.0f}; {sessions_word}.", r, {"role": "alternative" if prefer_fut else "main"})

    # ------------------------------------------------ swing: hourly base breakout (all indices, monthly chain)
    if mode == "swing":
        st = view.get("swing_setup") or {}
        if st.get("state") in ("breakout_up", "breakdown"):
            side = st["side"]
            directional(side, st["stop"], st["target"], False,
                        f"Hourly {'breakout above' if side > 0 else 'breakdown below'} a {config.V4_BASE_N}-candle base",
                        f"time exit at 15:15 of the {config.V4_SWING_SESSIONS}rd session", "swing")
            for i in ideas:
                i["checks"] = [_check(f"Monthly chain, {dte} days to expiry (needs {config.MONTHLY_MIN_DTE}+)", dte >= config.MONTHLY_MIN_DTE)]
                i["ok"] = all(c["ok"] for c in i["checks"])
    # ------------------------------------------------ intraday: NIFTY / SENSEX by the day's condition
    elif mode == "intraday" and sym in config.V4_SELL_SYMBOLS:
        rg = view.get("regime") or {}
        lvl = (view.get("premium") or {}).get("level", "normal")
        if rg.get("state") == "range" and em:
            n = config.V4_STRANGLE_OTM.get(lvl)
            k = _atm(g, fwd)
            if k:
                n_ = n or config.V4_STRANGLE_OTM["normal"]
                legs = [leg_at(g, "PE", k - n_ * step, "SELL", exp), leg_at(g, "CE", k + n_ * step, "SELL", exp)]
                if all(legs):
                    credit = legs[0]["ltp"] + legs[1]["ltp"]
                    ev = config.EVENT_DATES.get(str(now.date()))
                    in_win = config.V4_SELL_FROM <= hm <= config.V4_SELL_TO
                    add("strangle", f"Short strangle {legs[0]['strike']:,.0f} PE / {legs[1]['strike']:,.0f} CE", "NEUTRAL", legs,
                        [_check(f"Premium {lvl}" if n else "Premium very low: too little pay for the risk", bool(n)),
                         _check(f"Entry window {config.V4_SELL_FROM}–{config.V4_SELL_TO}" if in_win
                                else f"Outside the entry window {config.V4_SELL_FROM}–{config.V4_SELL_TO}", in_win),
                         _check(f"Event today: {ev}" if ev else "No scheduled event today", not ev),
                         _check(f"Weekly chain ({dte}d to expiry)", dte <= 7)],
                        90,
                        f"Range day, {lvl} premium: sell {n_} strikes out each side for {credit:,.1f}. Naked: closed when the day "
                        f"flips (VIX above {rg.get('vix_exit') or '–'} or spot outside {rg['band'][0]:,.0f}–{rg['band'][1]:,.0f}), at a loss of "
                        f"{config.V4_SELL_STOP * 100:.0f}% of the credit, or at {config.INTRADAY_EXIT_TIME}.",
                        {"stop_pnl": -config.V4_SELL_STOP * credit, "target_pnl": None,
                         "exit_band": rg.get("band"), "exit_vix": rg.get("vix_exit")})
        elif rg.get("state") == "flip" and rg.get("flip_side"):      # side 0 (VIX spike, direction unclear) = wait
            fresh = (rg.get("flip_age") or 0) <= config.V4_DIR_FRESH_MIN
            ok_time = rg.get("flip_ts", "")[11:16] <= config.V4_DIR_UNTIL
            side = rg["flip_side"]
            risk = config.V4_DIR_STOP_EM * rg["em"]
            spiking = "VIX" in rg.get("flip_reason", "") or (view.get("vol") or {}).get("trend") == "expanding"
            directional(side, spot - side * risk, spot + side * config.ST_TARGET_R * risk, spiking,
                        (f"VIX spike at {rg['flip_ts'][11:16]}, market {'up' if side > 0 else 'down'} on the day and the score agrees ({rg['flip_reason']})"
                         if rg.get("flip_kind") == "vix" else
                         f"Range broke {'up' if side > 0 else 'down'} at {rg['flip_ts'][11:16]} ({rg['flip_reason']})")
                        + ("; VIX/IV spiking, so futures + hedge first" if spiking else ""),
                        f"square off by {config.INTRADAY_EXIT_TIME}", "intraday")
            for i in ideas:
                i["checks"] = [_check(f"Flip at {rg['flip_ts'][11:16]}, before {config.V4_DIR_UNTIL}", ok_time),
                               _check(f"Within {config.V4_DIR_FRESH_MIN} min of the flip ({rg.get('flip_age')} min)" if fresh
                                      else f"Flip was {rg.get('flip_age')} min ago: too late to chase", fresh)]
                i["ok"] = all(c["ok"] for c in i["checks"])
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
        parts.append(f"Stop if spot reaches {r['spot_stop']:,.0f}, target {r['spot_target']:,.0f}"
                     + (f" or a gain of {r['target_pnl']:,.1f} pts per unit (premium doubles)" if idea.get("strategy") == "long_option" and mode == "swing" else "")
                + (f" or a gain of {r['target_pnl']:,.1f} pts per unit ({config.V4_CS_TAKE * 100:.0f}% of the credit)" if idea.get("strategy") == "credit_spread" else ""))
    elif r.get("exit_band"):
        parts.append(f"Close if spot leaves {r['exit_band'][0]:,.0f}–{r['exit_band'][1]:,.0f}"
                     + (f" or India VIX passes {r['exit_vix']:,.2f}" if r.get("exit_vix") else "")
                     + f", or at a loss of {abs(r['stop_pnl']):,.1f} pts per unit")
    else:
        parts.append(f"Stop at a loss of {abs(r['stop_pnl']):,.1f} pts, target a gain of {r['target_pnl']:,.1f} pts per unit")
    if r.get("delta_hedge"):
        parts.append(f"hedge with futures when |net delta| > {config.DH_BAND} per lot")
    parts.append(f"square off by {config.INTRADAY_EXIT_TIME}" if mode == "intraday"
                 else f"time exit at 15:15 of the {config.INDEX_IDEA_SESSIONS}rd session (or the day before expiry)")
    return "; ".join(parts) + "."
