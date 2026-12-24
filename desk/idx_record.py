"""Index Track Record and My Index Trades (22 Nov 2026).

Index Track Record (table index_ideas): ideas that pass their checks on the F&O Index Screener (rule set v4,
7 Dec 2026; see log_ideas for the per-day limits). It is filled at the NEXT 15-minute snapshot's prices
(no look-ahead), then marked every 15 minutes with the chain's LTPs and closed by its own
rules: stop / target on P&L per unit (or on spot for the futures and option-buying ideas), the condition flip for
short strangles ("regime": spot leaves the range band or India VIX passes its spike level), time exit (intraday
15:15; swing 15:15 of the 3rd session or the day before expiry), or expiry. Delta-hedged ideas add a
futures hedge at the forward price whenever |net delta| > DH_BAND, and the hedge P&L counts.
Results are per 1 lot (points x lot size). Checked only at 15-minute marks, so a stop can be
filled worse than its level (the record shows the price actually seen).

My Index Trades (table index_trades): your own multi-leg index trades. Every snapshot marks
them (doc index_trade_marks: price of each leg, P&L in rupees, net Greeks, a delta-hedge
suggestion) and closes them at your stop / target in rupees or the time exit, if you set them.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from . import config, costs, regime, strategies


def _sign(l) -> int:
    return 1 if l["action"] == "BUY" else -1


def add_sessions(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if config.is_trading_day(d):
            n -= 1
    return d


def prev_session(d: date) -> date:
    d -= timedelta(days=1)
    while not config.is_trading_day(d):
        d -= timedelta(days=1)
    return d


def time_exit(mode: str, day: date, expiry: date) -> str:
    if mode == "intraday":
        return f"{day}T{config.INTRADAY_EXIT_TIME}"
    last = min(add_sessions(day, config.INDEX_IDEA_SESSIONS - 1), prev_session(expiry))
    return f"{max(last, day)}T15:15"


class Marker:
    """Live prices and Greeks of any leg, from this snapshot's chains."""

    def __init__(self, gchains: dict, fut_now: dict):
        self.g = gchains            # (symbol, expiry str) -> (chain with greeks, info)
        self.fut = fut_now          # symbol -> {expiry str: ltp}

    def fwd(self, sym: str, expiry: str) -> float | None:
        v = self.g.get((sym, str(expiry)))
        return v[1].get("fwd") if v else None

    def leg(self, sym: str, l: dict) -> dict | None:
        if l["type"] == "FUT":
            f = self.fut.get(sym) or {}
            px = f.get(str(l.get("expiry")))
            if px is None and f:
                px = f[sorted(f)[0]]
            if px is None:          # no futures feed (SENSEX): forward of the option expiry
                exps = sorted(e for (s, e) in self.g if s == sym)
                fw = self.fwd(sym, l.get("expiry")) or (self.fwd(sym, exps[0]) if exps else None)
                px = fw + float(l.get("basis") or 0) if fw else None
            return None if px is None else {"ltp": float(px), "delta": 1.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
        v = self.g.get((sym, str(l["expiry"])))
        if not v:
            return None
        g = v[0]
        r = g[g.strike == float(l["strike"])]
        if r.empty:
            return None
        r = r.iloc[0]
        k = l["type"].lower()
        px = float(r[f"{k}_ltp"] or 0)
        if px <= 0:
            return None
        ok = np.isfinite(r[f"{k}_delta"])
        return {"ltp": px, "delta": float(r[f"{k}_delta"]) if ok else None, "gamma": float(r.gamma) if ok else 0.0,
                "theta": float(r[f"{k}_theta"]) if ok else 0.0, "vega": float(r.vega) if ok else 0.0}


# ====================================================================== track record
def _value(sym, legs, hedges, mk: Marker, hedge_px: float | None):
    """P&L per unit now (legs + hedges) and net delta, or None if a leg has no price."""
    pnl, delta = 0.0, 0.0
    for l in legs:
        m = mk.leg(sym, l)
        if m is None:
            return None, None, None
        q = _sign(l) * float(l.get("qty") or 1)
        pnl += q * (m["ltp"] - float(l["entry"]))
        delta += q * (m["delta"] or 0.0)
        l["now"] = m["ltp"]
    for h in hedges or []:
        if hedge_px is None:
            return None, None, None
        pnl += float(h["qty"]) * (hedge_px - float(h["price"]))
        delta += float(h["qty"])
    return pnl, delta, hedge_px


V4_STRATS = {"strangle", "long_option", "fut_hedge", "credit_spread"}
TOP_GROUP = {"swing": 1, "rich": 2, "normal": 3, "directional": 4}


def top5(views: list[dict]) -> list[dict]:
    """The Top 5 index cards, same ranking as indexTop() in site/app.js: swing breakout > rich-premium strangle >
    normal-premium strangle > directional after a flip; ties by reward/risk (swing), the freshest flip (directional).
    Each card: view, main idea, alternative idea (or None), rank."""
    cards = []
    for v in views:
        ok = [i for i in (v.get("ideas") or []) if i["ok"] and i["strategy"] in V4_STRATS]
        st, rg = v.get("swing_setup") or {}, v.get("regime") or {}
        if not ok or (v["mode"] == "swing" and not st.get("side")) or (v["mode"] == "intraday" and not v.get("regime")):
            continue
        main = next((i for i in ok if i.get("role") == "main"), ok[0])
        alt = next((i for i in ok if i is not main), None)
        lvl = (v.get("premium") or {}).get("level")
        kind = "swing" if v["mode"] == "swing" else ("rich" if lvl == "rich" else "normal") if main["strategy"] == "strangle" else "directional"
        tie = ((st.get("reward") or 0) / st["risk"] if st.get("risk") else 0) if kind == "swing" \
            else -(rg.get("flip_age") or 0) if kind == "directional" else (1 if lvl == "rich" else 0)
        cards.append({"view": v, "main": main, "alt": alt, "grp": TOP_GROUP[kind], "tie": tie})
    cards.sort(key=lambda c: (c["grp"], -c["tie"]))
    for k, c in enumerate(cards[:5]):
        c["rank"] = k + 1
    return cards[:5]


SKIP = "skipped at entry: "


def skipped(r: dict) -> bool:
    return r.get("status") == "void" and str(r.get("exit_reason") or "").startswith(SKIP)


def recheck(r: dict, mk: Marker, spots: dict, vix: float | None) -> str | None:
    """Second look at the fill, 15 minutes after the idea was made (24 Dec 2026). A short strangle is moved to the
    same number of strikes around the ATM of now (the drift left the short put next to spot on 4 of 15 trades) and
    dropped when the day has already flipped. The v4 intraday directional stop is a distance from the entry, so stop and
    target move with the fill (skipped only when spot is already past the stop). Swing and AI-plan stops sit at chart
    levels: those ideas are skipped when spot is too near the stop or the reward is gone. Changes r (legs, rules, name, info) in place; returns the reason to skip, or None."""
    sym, rules, info = r["symbol"], r.get("rules") or {}, r.get("info") or {}
    sp = spots.get(sym)
    if not sp:
        return None
    if r["strategy"] == "strangle":
        band = rules.get("exit_band")
        if band and not (band[0] <= sp <= band[1]):
            return f"spot {sp:,.0f} left the range band before the fill"
        if rules.get("exit_vix") and vix and vix >= rules["exit_vix"]:
            return f"India VIX {vix:.2f} spiked before the fill"
        legs = r["legs"]
        pe, ce = next(l for l in legs if l["type"] == "PE"), next(l for l in legs if l["type"] == "CE")
        g, gi = mk.g.get((sym, str(pe["expiry"]))) or (None, None)
        if g is None:
            return None
        half = (float(ce["strike"]) - float(pe["strike"])) / 2
        k = strategies._atm(g, gi.get("fwd") or sp)
        if not k or k == (float(ce["strike"]) + float(pe["strike"])) / 2:
            return None
        new = [strategies.leg_at(g, "PE", k - half, "SELL", str(pe["expiry"])), strategies.leg_at(g, "CE", k + half, "SELL", str(pe["expiry"]))]
        if not all(new):
            return "no price at the re-centred strikes"
        info["recentred_from"] = f"{pe['strike']:,.0f} PE / {ce['strike']:,.0f} CE"
        for l, n in zip((pe, ce), new):
            l["strike"], l["ltp"] = n["strike"], n["ltp"]
        credit = new[0]["ltp"] + new[1]["ltp"]
        rules["stop_pnl"] = round(-config.V4_SELL_STOP * credit, 2)
        info["net"] = round(credit, 2)
        r["name"] = f"Short strangle {new[0]['strike']:,.0f} PE / {new[1]['strike']:,.0f} CE"
        r["rules"], r["info"] = rules, info
        return None
    st, tg, sp0 = rules.get("spot_stop"), rules.get("spot_target"), info.get("spot")
    if not st or not tg:
        return None
    side = 1 if tg > st else -1
    risk, reward = (sp - st) * side, (tg - sp) * side
    if risk <= 0:
        return f"spot {sp:,.0f} is already past the stop {st:,.0f}"
    if r.get("mode") == "intraday" and info.get("ruleset") in ("v4", "ai_v4") and sp0:
        d = sp - float(sp0)
        rules["spot_stop"], rules["spot_target"] = round(st + d, 1), round(tg + d, 1)
        info["levels_moved"] = round(d, 1)
        r["rules"], r["info"] = rules, info
        return None
    if sp0 and risk < config.V4_FILL_MIN_RISK * abs(float(sp0) - st):
        return f"spot {sp:,.0f} is only {risk:,.0f} points from the stop {st:,.0f} (planned {abs(float(sp0) - st):,.0f})"
    if reward < config.V4_FILL_MIN_RR * risk:
        return f"reward {reward:,.0f} is under {config.V4_FILL_MIN_RR:g}x the risk {risk:,.0f} from {sp:,.0f}"
    return None


def log_ideas(db, views: list[dict], lots: dict, ts: str, day_s: str) -> int:
    """Insert the Top 5 cards of this snapshot (main idea + the card's alternative; his rule, 8 Dec 2026), status
    pending, filled at the next snapshot. Rule set v4: intraday NIFTY / SENSEX at most one short strangle and one
    directional card per index a day; swing one breakout at a time per index, not again while one is open. Keys end
    in |v4; info.top_rank = the card's rank, info.role = main / alternative."""
    rs = config.RULESET
    try:
        today = db.select("index_ideas", {"day": f"eq.{day_s}", "key": f"like.*|{rs}", "select": "mode,symbol,strategy,info,status,exit_reason"})
        today = [r for r in today if not skipped(r)]        # skipped at the fill: may be offered again while still fresh
        live = db.select("index_ideas", {"status": "in.(pending,open)", "key": f"like.*|{rs}", "select": "mode,symbol"})
    except Exception:  # noqa: BLE001
        today, live = [], []
    done = {(r["mode"], r["symbol"], ((r.get("info") or {}).get("kind") or "")) for r in today}
    busy_swing = {r["symbol"] for r in live if r["mode"] == "swing"}
    rows = []
    # his rule (8 Dec 2026): only the Top 5 cards of this snapshot are tested, each with its main idea and the
    # alternative shown inside the card
    for c in top5(views):
        v = c["view"]
        picks = [c["main"]] + ([c["alt"]] if c["alt"] else [])
        if v["mode"] == "swing":
            if v["symbol"] in busy_swing:
                continue
            kind = "swing"
            busy_swing.add(v["symbol"])
        else:
            kind = "short" if c["main"]["strategy"] == "strangle" else "directional"
            if (v["mode"], v["symbol"], kind) in done:
                continue
            done.add((v["mode"], v["symbol"], kind))
        st = v.get("swing_setup") or {}
        for i in picks:
            rows.append({
                "key": f"{day_s}|{v['mode']}|{v['symbol']}|{i['strategy']}|{i['bias']}|{ts[11:16]}|{rs}",
                "day": day_s, "mode": v["mode"], "symbol": v["symbol"], "strategy": i["strategy"],
                "name": i["name"], "bias": i["bias"], "score": v["score"], "strength": v["strength"] or None,
                "logged_ts": ts, "status": "pending", "lot_size": lots.get(v["symbol"]),
                "legs": [{k2: l[k2] for k2 in ("action", "type", "strike", "expiry", "ltp", "basis", "qty") if l.get(k2) is not None}
                         for l in i["legs"]],
                "rules": {**i["rules"], "time_exit": time_exit(v["mode"], date.fromisoformat(day_s), date.fromisoformat(v["expiry"]))},
                "info": {"ruleset": rs, "kind": kind, "role": "main" if i is c["main"] else "alternative", "top_rank": c["rank"],
                         "regime": (v.get("regime") or {}).get("state"), "premium": (v.get("premium") or {}).get("level"),
                         "flip_reason": (v.get("regime") or {}).get("flip_reason"),
                         "setup": {k: st.get(k) for k in ("candle_ts", "base_high", "base_low", "base_height", "stop", "target")} if st.get("side") else None,
                         "fit": i["fit"], "group": i["group"], "vol": v["vol"]["state"],
                         "vol_trend": v["vol"]["trend"], "gamma": v["gamma"]["regime"], "spot": v["spot"],
                         "expiry": v["expiry"], "net": i["net"], "net_kind": i["net_kind"],
                         "max_loss": i["max_loss"], "max_profit": i["max_profit"]},
                "hedges": [],
            })
    if rows:
        db.insert_new("index_ideas", rows, "key")
    return len(rows)


def update_ideas(db, mk: Marker, spots: dict, now: datetime, vix: float | None = None, hourly: dict | None = None) -> dict:
    """Fill pending ideas, mark open ones, close by their rules (swing: trailing stop, see trail_stop). Returns counts."""
    out = {"filled": 0, "void": 0, "closed": 0, "open": 0, "errors": []}
    rows = db.select("index_ideas", {"status": "in.(pending,open)"})
    ts = now.strftime("%Y-%m-%dT%H:%M:00")
    hm = now.strftime("%H:%M")
    for r in rows:
        try:                    # 9 Dec 2026: one failing row (trail bug) used to stop every row after it
            _update_one(db, r, mk, spots, now, ts, hm, vix, hourly, out)
        except Exception as exc:  # noqa: BLE001
            out["errors"].append(f"idea {r.get('id')} {r.get('symbol')}: {type(exc).__name__}: {exc}"[:200])
    return out


def _update_one(db, r: dict, mk: Marker, spots: dict, now: datetime, ts: str, hm: str, vix, hourly, out: dict) -> None:
    """One pending / open idea: fill, mark, close by its rules."""
    sym, legs = r["symbol"], r["legs"] or []
    lot = float(r.get("lot_size") or config.LOT_SIZE_FALLBACK.get(sym, 1))
    exp0 = str(legs[0]["expiry"]) if legs else None
    hedge_px = mk.fwd(sym, exp0) if exp0 else None
    vals: dict = {}
    if r["status"] == "pending":
        if str(r["logged_ts"])[:16] >= ts[:16]:
            return                                     # logged in this very run
        te = (r.get("rules") or {}).get("time_exit")
        if te and ts[:16] >= str(te)[:16]:             # never fill an idea after its own time exit
            db.update("index_ideas", {"id": f"eq.{r['id']}"}, {"status": "void", "exit_reason": "not filled before its time exit", "exit_ts": ts})
            out["void"] += 1
            return
        why = recheck(r, mk, spots, vix)
        if why:
            db.update("index_ideas", {"id": f"eq.{r['id']}"}, {"status": "void", "exit_reason": (SKIP + why)[:200], "exit_ts": ts})
            out["void"] += 1
            return
        vals.update({"name": r.get("name"), "rules": r.get("rules") or {}, "info": r.get("info") or {}})
        fills = [mk.leg(sym, l) for l in legs]
        if any(f is None for f in fills):
            db.update("index_ideas", {"id": f"eq.{r['id']}"}, {"status": "void", "exit_reason": "no price to fill", "exit_ts": ts})
            out["void"] += 1
            return
        for l, f in zip(legs, fills):
            l["entry"] = f["ltp"]
        net = sum(_sign(l) * float(l.get("qty") or 1) * l["entry"] for l in legs if l["type"] != "FUT")
        rl = r.get("rules") or {}
        if (r.get("info") or {}).get("ruleset") == "ai_plan" and rl.get("pnl_target"):   # planned earlier: take profit from the real fill
            rl["target_pnl"] = round(net if r["strategy"] == "long_option" else config.V4_CS_TAKE * -net, 2)
            vals["rules"] = rl
        vals.update({"status": "open", "entry_ts": ts, "legs": legs, "entry_net": round(net, 2),
                     "entry_spot": spots.get(sym)})
        r.update(vals)
        out["filled"] += 1
    pnl, delta, _ = _value(sym, legs, r.get("hedges"), mk, hedge_px)
    if pnl is None:
        if vals:
            db.update("index_ideas", {"id": f"eq.{r['id']}"}, vals)
        return
    rules = r.get("rules") or {}
    hedges = r.get("hedges") or []
    if rules.get("delta_hedge") and hedge_px and delta is not None and abs(delta) > config.DH_BAND:
        hedges.append({"ts": ts, "qty": round(-delta, 3), "price": round(hedge_px, 2)})
        vals["hedges"] = hedges
    inr = pnl * lot
    mfe = max(float(r.get("mfe_inr") or 0), inr)
    mae = min(float(r.get("mae_inr") or 0), inr)
    vals.update({"last_pnl_inr": round(inr, 2), "last_ts": ts, "mfe_inr": round(mfe, 2), "mae_inr": round(mae, 2),
                 "legs": legs})
    reason = None
    sp = spots.get(sym)
    if rules.get("spot_stop") and sp:
        up = rules["spot_target"] > rules["spot_stop"]
        if (up and sp <= rules["spot_stop"]) or (not up and sp >= rules["spot_stop"]):
            reason = "trail" if rules.get("trail") else "stop"
        elif (up and sp >= rules["spot_target"]) or (not up and sp <= rules["spot_target"]):
            reason = "target"
        elif rules.get("pnl_target") and rules.get("target_pnl") is not None and pnl >= rules["target_pnl"]:
            reason = "target"                          # swing option buying: premium doubled
    else:
        if rules.get("stop_pnl") is not None and pnl <= rules["stop_pnl"]:
            reason = "stop"
        elif rules.get("target_pnl") is not None and pnl >= rules["target_pnl"]:
            reason = "target"
    # short strangle (v4): close when the day stops being a range day
    band = rules.get("exit_band")
    if not reason and band and sp and not (band[0] <= sp <= band[1]):
        reason = "regime"
    if not reason and rules.get("exit_vix") and vix and vix >= rules["exit_vix"]:
        reason = "regime"
    if not reason and rules.get("time_exit") and ts[:16] >= str(rules["time_exit"])[:16]:
        reason = "time"
    if not reason and exp0 and now.date() >= date.fromisoformat(exp0[:10]) and hm >= "15:15":
        reason = "expiry"
    if not reason and r["mode"] == "swing" and rules.get("spot_stop") and sp:
        if trail_stop(r, rules, sp, (hourly or {}).get(sym), now):
            vals["rules"] = rules
    if reason:
        risk = abs(float(rules.get("stop_pnl") or 0)) or None
        chg = costs.idea_charges(legs, vals.get("hedges", hedges), lot, hedge_px)
        vals.update({"status": "closed", "exit_ts": ts, "exit_reason": reason, "pnl_pts": round(pnl, 2),
                     "pnl_inr": round(inr, 2), "r_mult": round(pnl / risk, 2) if risk else None, "exit_spot": sp,
                     "info": {**(r.get("info") or {}), "cost_inr": chg, "net_inr": round(inr - chg, 2)}})
        out["closed"] += 1
    else:
        out["open"] += 1
    db.update("index_ideas", {"id": f"eq.{r['id']}"}, vals)


def trail_stop(r: dict, rules: dict, sp: float, candles, now: datetime) -> bool:
    """Swing profit protection (his choice, 8 Dec 2026; backtest PF 1.34 -> 1.44): once spot has gone V4_TRAIL_AT_R x
    the original risk in the trade's favour (best of the 15-min spots and the completed hourly candles since entry),
    the spot stop trails behind the last completed hourly candle's low (high for a short). Only ever tightens; the
    new stop applies from the next snapshot. Returns True when rules changed."""
    entry = r.get("entry_spot")
    if not entry or not r.get("entry_ts"):
        return False
    rules.setdefault("stop0", rules["spot_stop"])
    side = 1 if rules["spot_target"] > rules["spot_stop"] else -1
    risk = (float(entry) - float(rules["stop0"])) * side
    if risk <= 0:
        return False
    best = max(float(rules.get("best_spot") or entry) * side, sp * side)
    done = regime.completed_hourly(candles, now) if candles is not None else None
    after = done[done.index >= pd.Timestamp(str(r["entry_ts"])[:16])] if done is not None and not done.empty else None
    if after is not None and not after.empty:
        best = max(best, float(after.High.max() if side > 0 else -after.Low.min()))
    changed = rules.get("best_spot") != round(best * side, 2)
    rules["best_spot"] = round(best * side, 2)
    if best - float(entry) * side < config.V4_TRAIL_AT_R * risk or after is None or after.empty:
        return changed
    last = after.iloc[-1]
    new = float(last.Low if side > 0 else last.High)
    if (new - float(rules["spot_stop"])) * side > 0:
        rules["spot_stop"], rules["trail"] = round(new, 2), True
        return True
    return changed


# ====================================================================== my index trades
def mark_trades(db, mk: Marker, now: datetime) -> tuple[dict, int]:
    """Marks for every open index_trades row; closes at stop / target (rupees) or time exit."""
    trades = db.select("index_trades", {"status": "eq.open"})
    marks, closed = {}, 0
    ts = now.strftime("%Y-%m-%dT%H:%M")
    for t in trades:
        sym = t["symbol"]
        lot = float(t.get("lot_size") or config.LOT_SIZE_FALLBACK.get(sym, 1))
        legs = (t.get("legs") or []) + [{**h, "hedge": True} for h in (t.get("hedges") or [])]
        pnl, delta, gam, theta, vega, now_px, missing = 0.0, 0.0, 0.0, 0.0, 0.0, [], False
        for l in legs:
            m = mk.leg(sym, l)
            if m is None:
                missing = True
                now_px.append(None)
                continue
            q = _sign(l) * float(l.get("lots") or 1)
            pnl += q * (m["ltp"] - float(l["entry"])) * lot
            delta += q * (m["delta"] or 0.0)
            gam += q * m["gamma"] * lot
            theta += q * m["theta"] * lot
            vega += q * m["vega"] * lot
            now_px.append(round(m["ltp"], 2))
        pnl -= float(t.get("charges") or 0)
        size = max([float(l.get("lots") or 1) for l in (t.get("legs") or [])] or [1])
        band = config.DH_BAND * size
        hedge = None
        if abs(delta) > band:
            n = int(round(-delta))
            hedge = {"lots": abs(n), "action": "BUY" if n > 0 else "SELL",
                     "note": (f"Net delta {delta:+.2f} lots: {'buy' if n > 0 else 'sell'} {abs(n)} futures lot{'s' if abs(n) > 1 else ''} to hedge"
                              if n else f"Net delta {delta:+.2f} lots: under one futures lot; shift or add an option leg to trim it")}
        legs0 = t.get("legs") or []
        fm = mk.leg(sym, {"type": "FUT", "expiry": legs0[0].get("expiry") if legs0 else None})
        marks[str(t["id"])] = {"t": ts, "px": now_px, "fut_px": round(fm["ltp"], 2) if fm else None, "pnl_inr": None if missing else round(pnl, 2),
                               "delta_lots": round(delta, 3), "gamma_inr": round(gam, 4), "theta_inr": round(theta, 1),
                               "vega_inr": round(vega, 1), "hedge": hedge, "missing": missing}
        if missing:
            continue
        reason = None
        if t.get("stop_inr") and pnl <= -abs(float(t["stop_inr"])):
            reason = "stop hit (auto)"
        elif t.get("target_inr") and pnl >= abs(float(t["target_inr"])):
            reason = "target hit (auto)"
        elif t.get("time_exit") and ts >= str(t["time_exit"])[:16]:
            reason = "time exit (auto)"
        if reason:
            db.update("index_trades", {"id": f"eq.{t['id']}"},
                      {"status": "closed", "exit_time": ts, "exit_reason": reason, "pnl_inr": round(pnl, 2),
                       "exit_px": now_px})
            closed += 1
    return marks, closed


def needed_expiries(db) -> dict[str, set]:
    """Expiries that open ideas / trades still need priced (fetched even if not a standard pick)."""
    need: dict[str, set] = {}
    for table, status in (("index_ideas", "in.(pending,open)"), ("index_trades", "eq.open")):
        try:
            rows = db.select(table, {"status": status, "select": "symbol,legs,hedges" if table == "index_trades" else "symbol,legs"})
        except Exception:  # noqa: BLE001
            continue
        for r in rows:
            for l in r.get("legs") or []:
                if l.get("type") in ("CE", "PE") and l.get("expiry"):
                    need.setdefault(r["symbol"], set()).add(str(l["expiry"])[:10])
    return need


def greeks_rows(ts: str, gchains: dict, kinds: dict, vix: float | None) -> list[dict]:
    rows = []
    for (sym, exp), (g, info) in gchains.items():
        rows.append({"ts": ts, "symbol": sym, "expiry": exp, "kind": kinds.get((sym, exp)), "spot": info.get("spot"),
                     "fwd": info.get("fwd"), "atm_iv": info.get("atm_iv"), "rr25": info.get("rr25"),
                     "call_wall": info.get("call_wall"), "put_wall": info.get("put_wall"), "pin": info.get("pin"),
                     "writer_net": info.get("writer_net"), "vix": vix})
    return rows
