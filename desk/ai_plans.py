"""AI View, the parts the 15-minute snapshot runs (24 Dec 2026, his decision after the review of 24 Dec 2026).

Conditional plans: once an hour desk/ai_view.py asks Gemini for plans on NIFTY / SENSEX intraday ("if a 15-minute
close is below 25,300, buy the 25,300 PE, stop ..., target ..."), checks them and saves doc `ai_plans`. Every
snapshot check_triggers() compares spot (= the 15-minute close) with the trigger. A plan that triggers is logged in
index_ideas (key ending |ai_plan, info.ruleset "ai_plan"), filled at the NEXT snapshot after the same re-check as the
v4 ideas and closed by its own rules. What happened to each plan is in doc `ai_plan_status`. The two docs have one
writer each, so the hourly AI job and the snapshot never overwrite each other.

Hourly calls: ai_view.py adds its Bullish / Bearish / Range call per index to doc `ai_calls`; score_calls() marks them at
15:15. Bullish / Bearish is right when spot moved that way; Range is right when the move stayed within CALL_RANGE_EM
(0.67) x the expected move left in the day. Both are right about half the time by pure luck, so 50% = no skill."""

from __future__ import annotations

import math
from datetime import datetime

from . import config

RS_PLAN = "ai_plan"
AI_MIN_CONF = 60                    # plans under this are shown, not watched
AI_INTRADAY_PER_DAY = 2             # plans logged per index per day
AI_CHASE_MAX = 0.5                  # skip when spot is already beyond the trigger by more than half the planned risk
CALL_RANGE_EM = 0.67
CALLS_KEEP = 2000                   # ~ 65 sessions x 6 views x 5 indices
SCORE_FROM = "15:15"


def _doc(db, key: str) -> dict:
    """Read errors are raised on purpose: treating them as an empty doc would overwrite the history."""
    rows = db.select("docs", {"key": f"eq.{key}", "select": "data"})
    return (rows[0]["data"] if rows else {}) or {}


def triggered(plan: dict, spot: float) -> bool:
    lv = float(plan["trigger"]["level"])
    return spot > lv if plan["trigger"]["type"] == "close_above" else spot < lv


def check_triggers(db, spots: dict, views: dict, lots: dict, now: datetime, ts: str) -> int:
    """Logs the plans whose trigger was hit at this snapshot. Returns how many were logged."""
    doc = _doc(db, "ai_plans")
    day_s, hm = str(now.date()), now.strftime("%H:%M")
    if doc.get("day") != day_s:
        return 0
    old = _doc(db, "ai_plan_status")
    status = dict(old.get("plans") or {}) if old.get("day") == day_s else {}
    todo = [p for p in doc.get("plans") or [] if p.get("watch") and p["id"] not in status and ts[:16] > str(doc.get("snapshot"))[:16]]
    if not todo:
        return 0
    today = [r for r in db.select("index_ideas", {"day": f"eq.{day_s}", "key": f"like.*|{RS_PLAN}", "select": "symbol,status"}) if r["status"] != "void"]
    rows, changed = [], False
    for p in sorted(todo, key=lambda x: -(x.get("confidence") or 0)):
        sym, c = p["symbol"], p["checked"]
        sp = spots.get(sym)
        if not sp:
            continue

        def done(state, note):
            status[p["id"]] = {"state": state, "ts": ts[:16], "spot": round(sp, 2), "note": note, "symbol": sym, "name": c["name"],
                               "trigger": p["trigger"], "confidence": p.get("confidence")}
        if hm > p["valid_until"]:
            done("expired", f"not triggered by {p['valid_until']}")
            changed = True
            continue
        if not triggered(p, sp):
            continue
        changed = True
        r = c["rules"]
        side = 1 if r["spot_target"] > r["spot_stop"] else -1
        lv = float(p["trigger"]["level"])
        planned = abs(lv - r["spot_stop"])
        risk, reward = (sp - r["spot_stop"]) * side, (r["spot_target"] - sp) * side
        prem = ((((views or {}).get("intraday") or {}).get(sym) or {}).get("premium") or {}).get("level")
        mine = [x for x in today if x["symbol"] == sym]
        if (sp - lv) * side > AI_CHASE_MAX * planned:
            done("missed", f"spot {sp:,.0f} was already {abs(sp - lv):,.0f} points past the trigger: not chased")
        elif reward < config.V4_FILL_MIN_RR * risk:
            done("missed", f"reward {reward:,.0f} under {config.V4_FILL_MIN_RR:g}x the risk {risk:,.0f} at the trigger")
        elif c["strategy"] == "long_option" and prem == "rich":
            done("missed", "premium had turned rich: no naked option buying")
        elif any(x["status"] in ("pending", "open") for x in mine):
            done("missed", f"an AI trade on {sym} is already open")
        elif len(mine) >= AI_INTRADAY_PER_DAY:
            done("missed", f"{AI_INTRADAY_PER_DAY} AI trades on {sym} today already")
        else:
            done("triggered", f"15-min close {sp:,.2f}; logged, filled at the next snapshot")
            today.append({"symbol": sym, "status": "pending"})
            rows.append({
                "key": f"{day_s}|intraday|{sym}|{c['strategy']}|{c['bias']}|{ts[11:16]}|{RS_PLAN}",
                "day": day_s, "mode": "intraday", "symbol": sym, "strategy": c["strategy"], "name": c["name"], "bias": c["bias"],
                "score": c.get("score"), "strength": c.get("strength"), "logged_ts": ts, "status": "pending",
                "lot_size": lots.get(sym) or config.LOT_SIZE_FALLBACK.get(sym),
                "legs": [{k: l[k] for k in ("action", "type", "strike", "expiry", "ltp", "basis", "qty") if l.get(k) is not None}
                         for l in c["legs"]],
                "rules": r,
                "info": {"ruleset": RS_PLAN, "model": doc.get("model"), "confidence": p.get("confidence"), "why": p.get("why"),
                         "risks": p.get("risks"), "kind": "directional", "trigger": p["trigger"], "planned_at": doc.get("snapshot"),
                         "plan_id": p["id"], "premium": prem, "vol": c.get("vol"), "gamma": c.get("gamma"), "spot": sp,
                         "expiry": c["expiry"], "net": c["net"], "net_kind": c["net_kind"], "max_loss": c["max_loss"]},
                "hedges": [],
            })
    if rows:                                   # rows first: if this fails, the status is not saved and the plan is tried again
        db.insert_new("index_ideas", rows, "key")
    if changed:
        db.put_doc("ai_plan_status", {"day": day_s, "plans": status})
    return len(rows)


# ---------------------------------------------------------------- hourly calls
def expected_move(spot: float, iv: float | None, now: datetime) -> float | None:
    """1-sigma move from now to 15:15."""
    left = (15 * 60 + 15) - (now.hour * 60 + now.minute)
    return spot * iv / 100 * math.sqrt(left / 375 / config.TRADING_DAYS) if iv and left > 0 else None


def add_calls(db, res_indices: dict, ss: dict, now: datetime, model: str | None = None) -> int:
    doc = _doc(db, "ai_calls")
    calls = list(doc.get("calls") or [])
    ts = now.strftime("%Y-%m-%dT%H:%M")
    n = 0
    for sym in config.INDICES:
        x = (res_indices or {}).get(sym) or {}
        views = (ss or {}).get("views") or {}
        v = (views.get("intraday") or {}).get(sym) or (views.get("swing") or {}).get(sym)
        if x.get("view") not in ("Bullish", "Bearish", "Range", "Stand aside") or not v or not v.get("spot"):
            continue
        em = expected_move(float(v["spot"]), (v.get("vol") or {}).get("atm_iv"), now)
        calls.append({"ts": ts, "symbol": sym, "view": x["view"], "confidence": x.get("confidence"), "spot": round(float(v["spot"]), 2),
                      "em": round(em, 1) if em else None, "score": v.get("score"), "strategy": x.get("strategy"), "model": model})
        n += 1
    if n:
        db.put_doc("ai_calls", {"calls": calls[-CALLS_KEEP:]})
    return n


def score_calls(db, spots: dict, now: datetime) -> int:
    if now.strftime("%H:%M") < SCORE_FROM:
        return 0
    doc = _doc(db, "ai_calls")
    day_s, n = str(now.date()), 0
    for c in doc.get("calls") or []:
        if c["ts"][:10] != day_s or "right" in c or not spots.get(c["symbol"]):
            continue
        move = float(spots[c["symbol"]]) - c["spot"]
        c["move"] = round(move, 2)
        c["right"] = (move > 0 if c["view"] == "Bullish" else move < 0 if c["view"] == "Bearish"
                      else abs(move) <= CALL_RANGE_EM * c["em"] if c["view"] == "Range" and c.get("em") else None)
        n += 1
    if n:
        db.put_doc("ai_calls", doc)
    return n


def call_summary(calls: list, since: str = "") -> dict:
    out: dict = {}
    for c in calls or []:
        if c.get("right") is None or c["ts"] < since:
            continue
        for k in (f"all indices | {c['view']}", f"{c['symbol']} | all calls"):
            s = out.setdefault(k, {"scored": 0, "right": 0})
            s["scored"] += 1
            s["right"] += 1 if c["right"] else 0
    for s in out.values():
        s["right_pct"] = round(s["right"] / s["scored"] * 100)
    return out
