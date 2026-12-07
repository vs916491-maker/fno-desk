"""Exit replay for Stock Track Records ideas (research only, writes one doc: research_exit_replay).

Replays every finished Price Action / Price+OI idea on Yahoo hourly candles with the record's own
entry (open after info.entry_after) and stop, under several exit rules:

  base        stop / 2R target / 5 sessions (must match the logged result)
  be06        base + stop moved to entry (+cost) from the candle after price first trades +0.6% in profit
  halt...     his "trend halting" exit (7 Dec 2026):
                stall  = N candles without a new extreme since the trade's best price
                         (or, with "+body", the previous candle is small-bodied / wicky)
                trigger = a candle closes beyond the previous candle's low (long) / high (short)
              exit at the trigger candle's close; "_nx" variants exit at the next candle's open.
              Arming: "any" = always active; "prof" = only when the trigger close is in profit after
              cost; "arm" = only after price has been +0.6% in profit at some point.
  Stop, 2R target and 5-session time exit stay in force under every rule.

Also records per idea: early follow-through (best move within the first 2 candles after entry).
Run: python -m research.exit_replay   (needs SUPABASE_URL / SUPABASE_SERVICE_KEY)
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime

import pandas as pd

from desk import config
from desk.journal import sessions_between
from desk.screener import completed
from desk.sources import yahoo_chart
from desk.store import connect

ARM_PCT = 0.6
BODY_MAX = 0.35      # small body: body <= 35% of the candle's range
WICK_MIN = 0.5       # or the wick against the trade >= 50% of the range


def rules():
    out = {"base": None, "be06": None}
    for n in (2, 3):
        for body in (False, True):
            for arm in ("any", "prof", "arm"):
                for nx in (False, True):
                    name = f"halt{n}{'+body' if body else ''}_{arm}{'_nx' if nx else ''}"
                    out[name] = {"n": n, "body": body, "arm": arm, "nx": nx, "be": False}
    for n in (2, 3):
        for body in (False, True):
            out[f"halt{n}{'+body' if body else ''}_arm+be06"] = {"n": n, "body": body, "arm": "arm", "nx": False, "be": True}
    return out


def replay(df: pd.DataFrame, k0: int, d: int, stop: float, rule: dict | None, be: bool):
    """Trade entered at the open of candle k0. Returns (reason, price, time, k_exit) or None."""
    o0 = float(df.Open.iloc[k0])
    risk = (o0 - stop) * d
    target = o0 + d * config.BB_TARGET_R * risk
    cur_stop = stop
    entry_day = df.index[k0].date()
    best, best_k = None, k0
    armed = False
    pending_be = False
    pending_exit = False
    for k in range(k0, len(df)):
        t = df.index[k]
        o, hi, lo, c = (float(df[x].iloc[k]) for x in ("Open", "High", "Low", "Close"))
        if pending_exit:                               # halt exit at this candle's open
            return "halt", o, t, k
        if pending_be:
            cur_stop = o0 * (1 + d * config.COST_PCT / 100)
            pending_be = False
        if d > 0:
            if lo <= cur_stop:
                return ("stop" if cur_stop == stop else "be"), min(cur_stop, o), t, k
            if hi >= target:
                return "target", max(target, o), t, k
        else:
            if hi >= cur_stop:
                return ("stop" if cur_stop == stop else "be"), max(cur_stop, o), t, k
            if lo <= target:
                return "target", min(target, o), t, k
        fav_px = hi if d > 0 else lo
        if (fav_px / o0 - 1) * 100 * d >= ARM_PCT:
            if not armed:
                armed = True
                if (be or (rule and rule.get("be"))) and cur_stop == stop:
                    pending_be = True                  # moved from the next candle on
        # his halt exit, judged on this candle's close
        if rule and k > k0:
            prev = df.iloc[k - 1]
            ph, pl, po, pc = float(prev.High), float(prev.Low), float(prev.Open), float(prev.Close)
            # best price and when it was made, up to the previous candle
            stall_n = (k - 1) - best_k if best is not None else 0
            stalled = stall_n >= rule["n"] - 1 and (hi if d > 0 else lo) * d <= best * d
            if rule["body"]:
                rng = ph - pl
                if rng > 0:
                    body = abs(pc - po) / rng
                    wick = ((ph - max(po, pc)) if d > 0 else (min(po, pc) - pl)) / rng
                    stalled = stalled or body <= BODY_MAX or wick >= WICK_MIN
            trig = (c < pl) if d > 0 else (c > ph)
            ok = {"any": True,
                  "prof": (c / o0 - 1) * 100 * d - config.COST_PCT > 0,
                  "arm": armed}[rule["arm"]]
            if stalled and trig and ok:
                if rule["nx"]:
                    pending_exit = True
                else:
                    return "halt", c, t, k
        if best is None or fav_px * d > best * d:
            best, best_k = fav_px, k
        if sessions_between(entry_day, t.date()) >= config.EF_MAX_DAYS and t.strftime("%H:%M") >= "15:15":
            return "time", c, t, k
    return None


def main():
    db = connect()
    ideas = db.select("signal_log", {"kind": "eq.idea", "done": "eq.true", "select": "*",
                                     "or": "(key.like.pa|*,key.like.po|*)"})
    ideas = [r for r in ideas if r.get("result") not in ("unclear", "no valid stop", "no data", None)]
    now = datetime.now()
    candles = {}
    for s in sorted({r["symbol"] for r in ideas}):
        df = yahoo_chart(f"{s}.NS", "60m", "6mo")
        candles[s] = completed(df, now) if not df.empty else df
    R = rules()
    rows, skipped = [], defaultdict(int)
    for r in ideas:
        df = candles.get(r["symbol"])
        if df is None or df.empty:
            skipped["no candles"] += 1
            continue
        info = r.get("info") or {}
        after = df[df.index > pd.Timestamp(str(info.get("entry_after") or r["signal_time"])[:16])]
        if after.empty:
            skipped["no entry candle"] += 1
            continue
        k0 = df.index.get_loc(after.index[0])
        d = 1 if r["side"] == "Long" else -1
        o0, stop = float(df.Open.iloc[k0]), float(r["stop"])
        if (o0 - stop) * d <= 0:
            skipped["bad stop"] += 1
            continue
        risk = (o0 - stop) * d
        early = df.iloc[k0:k0 + 3]
        ft = ((early.High.max() - o0) if d > 0 else (o0 - early.Low.min())) / o0 * 100
        ft_adv = ((o0 - early.Low.min()) if d > 0 else (early.High.max() - o0)) / o0 * 100
        row = {"id": r["id"], "key": r["key"], "sym": r["symbol"], "side": r["side"], "sig": str(r["signal_time"])[:16],
               "top": r.get("top_rank"), "view": "po" if r["key"].startswith("po|") else "pa",
               "logged_net": r.get("net_pct"), "logged_res": r.get("result"),
               "entry": round(o0, 2), "risk_pct": round(risk / o0 * 100, 3),
               "ft3_pct": round(float(ft), 3), "ft3_adv_pct": round(float(ft_adv), 3), "res": {}}
        for name, rule in R.items():
            out = replay(df, k0, d, stop, rule, be=(name == "be06"))
            if not out:
                continue
            reason, px, t, k = out
            row["res"][name] = [reason, round((px / o0 - 1) * 100 * d - config.COST_PCT, 3),
                                round((px - o0) * d / risk, 3), k - k0 + 1]
        rows.append(row)
    # check: base replay vs the logged result
    diffs = [abs(x["res"]["base"][1] - float(x["logged_net"])) for x in rows
             if "base" in x["res"] and x["logged_net"] is not None]
    check = {"n": len(diffs), "match_0.05": sum(v <= 0.05 for v in diffs), "max_diff": max(diffs) if diffs else None}
    db.put_doc("research_exit_replay", {"run": now.isoformat(timespec="minutes"), "rules": list(R),
                                        "check": check, "skipped": dict(skipped), "rows": rows})
    print(json.dumps({"ideas": len(ideas), "replayed": len(rows), "check": check, "skipped": skipped}, default=str))


if __name__ == "__main__":
    main()
