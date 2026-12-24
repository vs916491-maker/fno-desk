"""AI View (Google Gemini, free tier) for the index desk (8 Dec 2026, his request).

  python -m desk.ai_view [--force] [--dry DIR]

Once an hour (after the index snapshot at about :30, 09:30-14:30 IST) the desk sends Gemini what it already
has for the 5 indices: the rule set v4 reading, the option chain around ATM with Greeks, today's Greeks trend, candles
from Yahoo, his own index trades, the track records and how its earlier hourly calls turned out. Gemini returns
(24 Dec 2026, his decision; before that it gave its own ideas, which were 9 iron condors out of 9, and Agree / Partly /
Disagree verdicts):

  indices      a Bullish / Bearish / Range / Stand aside call per index, scored at 15:15 (desk/ai_plans.py, doc ai_calls)
  plans        conditional plans, NIFTY / SENSEX intraday only: a 15-minute close above / below a level starts the trade.
               check_plan() checks them here; the snapshot job watches the trigger and logs the trade (|ai_plan)
  v4_comments  Take / Skip / Wait on each v4 Top 5 card; the card is copied into index_ideas (|ai_v4) with the verdict

No range selling of its own (no strangles, no iron condors): v4 already sells the range, and the condor's 8 orders cost
more than it earned. Every view is kept in doc ai_views_<day>. The AI never changes the v4 rules, scores or ideas.

Sentences whose numbers are not in the data sent are dropped (listed in `removed`), as on Global Macro Desk.
Last backup when every Gemini model fails: NVIDIA Nemotron on OpenRouter (desk/openrouter.py, secret OPENROUTER_API_KEY).
Doc `ai_view`. Needs repo secret GEMINI_API_KEY (free tier: Google may use the data sent to improve its products;
his choice, 8 Dec 2026, includes his own index trades)."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from . import ai_plans, config, costs, greeks, idx_record, store, strategies
from .ai_plans import AI_CHASE_MAX, AI_INTRADAY_PER_DAY, AI_MIN_CONF, RS_PLAN  # noqa: F401 (settings shown to the review)
from . import openrouter
from .gemini import BUSY, allowed_numbers, clean_text, gemini, pick_model, scrub
from .sources import yahoo_chart

IST = ZoneInfo(config.TZ)
DOC = "ai_view"

# ---------------------------------------------------------------- settings (his choices, 8 Dec 2026)
AI_FROM, AI_TO = "09:25", "14:59"   # hourly, after the first snapshot at/after :25 of each hour (09:30 ... 14:30)
AI_MIN_MINUTE = 25
AI_MAX_PLANS = 4                    # plans per run
AI_MIN_COST_X = 3                   # a plan must earn at least 3 x its charges at the target
AI_MIN_STOP_EM = 0.15               # its stop is at least 0.15 x the day's expected move from the trigger
AI_TRIGGER_EM = 1.0                 # its trigger is at most 1 x the day's expected move from spot
AI_CHAIN_STRIKES = 10               # strikes each side of ATM sent to Gemini
AI_HOURLY_CANDLES = 30
AI_DAILY_CANDLES = 20
AI_RECORD_DAYS = 30                 # track-record window sent as feedback
RS_V4 = "ai_v4"                     # v4 Top 5 cards copied into the record with the AI's verdict
VERDICTS = ("Take", "Skip", "Wait")  # until 24 Dec 2026: Agree / Partly / Disagree (rows kept, shown apart)
STRATEGIES = ("long_option", "debit_spread", "credit_spread", "futures_hedge")
TEXT_KEYS = ("headline", "summary", "why", "rules_comment", "watch", "risks", "lessons", "comment", "strategy_when", "strategy_why")
# the AI's strategy per index, shown beside "What the Greeks prefer" (24 Dec 2026, his request): the type of trade only
INDEX_STRATEGIES = {"Short Strangle": 0, "Calendar Spread": 0, "Bull Put Spread": 1, "Bear Call Spread": -1, "Bull Call Spread": 1,
                    "Bear Put Spread": -1, "Long Call": 1, "Long Put": -1, "Long Future + Put": 1, "Short Future + Call": -1, "No trade": 0}

# ---------------------------------------------------------------- helpers
def now_ist() -> datetime:
    return datetime.now(IST).replace(tzinfo=None, second=0, microsecond=0)


def get_doc(db, key: str):
    try:
        rows = db.select("docs", {"key": f"eq.{key}", "select": "data"})
    except Exception:  # noqa: BLE001
        return None
    return rows[0]["data"] if rows else None


def r2(v, d=2):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if not np.isfinite(v) else round(v, d)


def candles(df: pd.DataFrame, n: int, d: int = 1) -> list:
    if df is None or df.empty:
        return []
    out = []
    for ts, r in df.tail(n).iterrows():
        out.append([ts.strftime("%m-%d %H:%M"), r2(r.Open, d), r2(r.High, d), r2(r.Low, d), r2(r.Close, d)])
    return out


def chain_frame(c: dict) -> pd.DataFrame:
    cols = ["strike", "ce_oi", "ce_coi", "ce_ltp", "ce_iv", "ce_vol", "pe_oi", "pe_coi", "pe_ltp", "pe_iv", "pe_vol"]
    return pd.DataFrame(c.get("rows") or [], columns=cols).astype(float)


def chains_with_greeks(oc: dict, ss: dict, now: datetime) -> dict:
    """(symbol, expiry) -> (chain with Greeks, info, spot) from the option_chains doc (same maths as the snapshot)."""
    out = {}
    for sym, lst in ((oc or {}).get("chains") or {}).items():
        fut = None
        for s in (ss or {}).get("signals") or []:
            if s.get("symbol") == sym:
                lv = s.get("levels") or {}
                fut = (lv.get("fut_expiry"), lv.get("fut_ltp"))
        for c in lst:
            try:
                df = chain_frame(c)
                exp = date.fromisoformat(c["expiry"][:10])
                fp = fut[1] if fut and fut[0] == c["expiry"][:10] else None
                g, info = greeks.chain_greeks(df, float(c["spot"]), exp, now, fp)
                out[(sym, c["expiry"][:10])] = (g, info, float(c["spot"]))
            except Exception as e:  # noqa: BLE001
                print(f"  greeks {sym} {c.get('expiry')}: {type(e).__name__} {e}")
    return out


def near_atm(g: pd.DataFrame, fwd: float, n: int) -> list:
    """Strikes around ATM: [strike, ce_ltp, ce_oi, ce_coi, ce_delta, pe_ltp, pe_oi, pe_coi, pe_delta, iv%]."""
    i = int((g.strike - fwd).abs().idxmin())
    part = g.iloc[max(0, i - n): i + n + 1]
    return [[r2(r.strike, 2), r2(r.ce_ltp), int(r.ce_oi), int(r.ce_coi), r2(r.ce_delta, 3),
             r2(r.pe_ltp), int(r.pe_oi), int(r.pe_coi), r2(r.pe_delta, 3), r2(r.iv * 100, 1)] for _, r in part.iterrows()]


# ---------------------------------------------------------------- what we send
def view_summary(v: dict) -> dict:
    vol, gm, lv = v.get("vol") or {}, v.get("gamma") or {}, v.get("levels") or {}
    out = {
        "expiry": v.get("expiry"), "days_to_expiry": v.get("dte"), "spot": v.get("spot"), "forward": r2(v.get("fwd")),
        "expected_move_pts": r2(v.get("em"), 1), "expected_move_sessions": v.get("em_sessions"),
        "direction_score_minus100_to_100": v.get("score"), "direction": v.get("direction"), "strength": v.get("strength"),
        "volatility": {k: r2(vol.get(k)) for k in ("vix", "vix_pct", "vix_rank", "atm_iv", "rv5", "rv10", "iv_rv")}
        | {"state": vol.get("state"), "trend": vol.get("trend"), "note": vol.get("note")},
        "premium_level": (v.get("premium") or {}).get("level"), "premium_note": (v.get("premium") or {}).get("note"),
        "put_skew_25d": r2(v.get("rr25")),
        "calendar_check": v.get("term"),
        "gamma": {k: gm.get(k) for k in ("regime", "put_wall", "call_wall", "pin", "near_pin", "note")},
        "oi_levels": {k: lv.get(k) for k in ("pcr", "support", "resistance", "max_pain", "state", "fut_ltp", "fut_pct", "fut_expiry")},
        "factors": [{"factor": f.get("factor"), "reading": f.get("reading"), "note": f.get("note"), "points": f.get("points"),
                     "weight": f.get("weight")} for f in v.get("factors") or []],
        "playbook": (v.get("playbook") or {}).get("note"),
        "warnings": v.get("warnings") or [],
    }
    if v.get("regime"):
        rg = v["regime"]
        out["intraday_condition"] = {k: rg.get(k) for k in ("state", "note", "ref", "band", "vix_now", "vix_exit", "vix_chg",
                                                            "flip_reason", "flip_ts", "flip_age")}
    if v.get("swing_setup"):
        st = v["swing_setup"]
        out["swing_setup"] = {k: st.get(k) for k in ("state", "side", "note", "base_low", "base_high", "base_height", "adr",
                                                     "candle_ts", "stop", "target", "risk", "reward")}
    out["rule_engine_v4_ideas"] = [{
        "name": i.get("name"), "strategy": i.get("strategy"), "bias": i.get("bias"), "passes_checks": i.get("ok"),
        "fit_0_100": i.get("fit"), "failed_checks": [c["text"] for c in i.get("checks") or [] if not c.get("ok")],
        "net_premium": i.get("net"), "net_kind": i.get("net_kind"), "breakeven": i.get("breakeven"), "exit": i.get("exit"),
    } for i in v.get("ideas") or []]
    return out


def his_trades(db) -> list:
    out = []
    try:
        for t in db.select("index_trades", {"order": "entry_time.desc", "limit": "30"}):
            out.append({"symbol": t.get("symbol"), "mode": t.get("mode"), "name": t.get("name"),
                        "legs": [f"{l.get('action')} {l.get('type')} {l.get('strike') or ''} {str(l.get('expiry') or '')[:10]} @ {l.get('entry')}".strip()
                                 for l in t.get("legs") or []],
                        "entry_time": t.get("entry_time"), "exit_time": t.get("exit_time"), "status": t.get("status"),
                        "exit_reason": t.get("exit_reason"), "pnl_inr": t.get("pnl_inr"), "his_note": t.get("notes")})
    except Exception:  # noqa: BLE001
        pass
    try:
        for t in db.select("trades", {"kind": "eq.index", "order": "entry_time.desc", "limit": "10"}):
            out.append({"symbol": t.get("symbol"), "mode": "swing", "name": f"{t.get('instrument')} {t.get('side')}",
                        "legs": [f"{t.get('side')} futures @ {t.get('entry')} stop {t.get('stop')} target {t.get('target')}"],
                        "entry_time": t.get("entry_time"), "exit_time": t.get("exit_time"), "status": t.get("status"),
                        "exit_reason": t.get("exit_reason"), "pnl_inr": t.get("pnl_inr"), "his_note": t.get("notes")})
    except Exception:  # noqa: BLE001
        pass
    return out


def record(db, today: date) -> tuple[dict, list]:
    """Closed trades of the last AI_RECORD_DAYS: summary by group (main ideas only: the alternative is the same view
    again) + the AI's own recent trades."""
    since = str(today - timedelta(days=AI_RECORD_DAYS))
    try:
        rows = db.select("index_ideas", {"status": "eq.closed", "day": f"gte.{since}",
                                         "select": "day,mode,symbol,strategy,bias,name,exit_reason,pnl_inr,info,logged_ts,key"})
    except Exception:  # noqa: BLE001
        rows = []
    summ: dict = {}
    for r in rows:
        info = r.get("info") or {}
        rs = info.get("ruleset")
        if rs not in ("v4", RS_PLAN, RS_V4) or info.get("role") == "alternative" or (rs == RS_V4 and info.get("verdict") not in VERDICTS):
            continue
        net = info.get("net_inr", r.get("pnl_inr"))
        who = {"v4": "rules v4", RS_PLAN: "your own plans", RS_V4: f"v4 cards you rated {info.get('verdict')}"}[rs]
        k = f"{who} | {r['mode']} | {r['strategy']}"
        s = summ.setdefault(k, {"trades": 0, "wins": 0, "net_inr_after_costs": 0.0})
        s["trades"] += 1
        s["wins"] += 1 if (net or 0) > 0 else 0
        s["net_inr_after_costs"] = round(s["net_inr_after_costs"] + float(net or 0), 0)
    mine = sorted([r for r in rows if (r.get("info") or {}).get("ruleset") == RS_PLAN], key=lambda r: str(r["logged_ts"]))[-15:]
    ai = [{"day": r["day"], "symbol": r["symbol"], "strategy": r["strategy"], "bias": r["bias"],
           "name": r["name"], "exit": r.get("exit_reason"), "net_inr": (r.get("info") or {}).get("net_inr"),
           "confidence": (r.get("info") or {}).get("confidence"), "trigger": (r.get("info") or {}).get("trigger"),
           "why_it_was_taken": (r.get("info") or {}).get("why")} for r in mine]
    return summ, ai


def v4_cards(ss: dict) -> list[dict]:
    """The v4 Top 5 index cards of this snapshot (same ranking as the F&O Index Screener), main idea of each."""
    views = [v for m in ("swing", "intraday") for v in (((ss or {}).get("views") or {}).get(m) or {}).values()]
    try:
        cards = idx_record.top5(views)
    except Exception as e:  # noqa: BLE001
        print(f"  v4 Top 5: {type(e).__name__} {e}")
        return []
    out = []
    for c in cards:
        v, m = c["view"], c["main"]
        st, rg = v.get("swing_setup") or {}, v.get("regime") or {}
        kind = "swing" if v["mode"] == "swing" else "short" if m["strategy"] == "strangle" else "directional"
        out.append({
            "id": f"v4-{c['rank']}", "rank": c["rank"], "symbol": v["symbol"], "mode": v["mode"], "kind": kind,
            "name": m.get("name"), "strategy": m.get("strategy"), "bias": m.get("bias"), "expiry": str(v.get("expiry"))[:10],
            "spot": v.get("spot"), "test_only": kind == "swing" and config.V4_SWING_TEST_ONLY, "why": m.get("why"), "exit": m.get("exit"), "net": m.get("net"), "net_kind": m.get("net_kind"),
            "max_loss": m.get("max_loss"), "max_profit": m.get("max_profit"), "fit": m.get("fit"), "group": m.get("group"),
            "legs": [{k: l.get(k) for k in ("action", "type", "strike", "expiry", "ltp", "basis", "qty", "delta", "oi") if l.get(k) is not None}
                     for l in m.get("legs") or []],
            "rules": m.get("rules") or {}, "alternative": (c.get("alt") or {}).get("name"),
            "setup_candle": st.get("candle_ts"), "premium": (v.get("premium") or {}).get("level"),
            "vol": (v.get("vol") or {}).get("state"), "gamma": (v.get("gamma") or {}).get("regime"), "regime": rg.get("state"),
            "score": v.get("score"), "strength": v.get("strength") or None,
        })
    return out


def card_for_ai(c: dict) -> dict:
    r = c["rules"]
    return {"id": c["id"], "symbol": c["symbol"], "mode": c["mode"], "kind": c["kind"], "idea": c["name"], "bias": c["bias"],
            "expiry": c["expiry"], "legs": [f"{l['action']} {l['type']} {l.get('strike') or ''} @ {l.get('ltp')}".strip() for l in c["legs"]],
            "net_premium": c["net"], "net_kind": c["net_kind"], "spot_stop": r.get("spot_stop"), "spot_target": r.get("spot_target"),
            "stop_pnl_per_unit": r.get("stop_pnl"), "exit_band": r.get("exit_band"), "exit_vix": r.get("exit_vix"),
            "test_only": c["test_only"], "rule_engine_reason": c["why"], "exit_rules": c["exit"], "alternative_structure": c["alternative"]}


def build_input(db, now: datetime, ss: dict, oc: dict, gch: dict, cards: list[dict] | None = None) -> dict:
    today = now.date()
    views = (ss or {}).get("views") or {}
    vd = get_doc(db, "vix_daily") or {}
    indices = {}
    for sym in config.INDICES:
        d: dict = {}
        if sym in config.V4_SELL_SYMBOLS and (views.get("intraday") or {}).get(sym):
            d["intraday_view_weekly_expiry"] = view_summary(views["intraday"][sym])
        if (views.get("swing") or {}).get(sym):
            d["swing_view_monthly_expiry"] = view_summary(views["swing"][sym])
        # option chain around ATM for the expiries he trades
        ch = {}
        for mode, key in (("intraday", "intraday_view_weekly_expiry"), ("swing", "swing_view_monthly_expiry")):
            if key not in d:
                continue
            exp = str(d[key]["expiry"])[:10]
            if (sym, exp) in gch and exp not in ch:
                g, info, _ = gch[(sym, exp)]
                ch[exp] = {"forward": r2(info.get("fwd")), "atm_iv_pct": r2(info.get("atm_iv")),
                           "columns": ["strike", "ce_ltp", "ce_oi", "ce_oi_change", "ce_delta", "pe_ltp", "pe_oi",
                                       "pe_oi_change", "pe_delta", "iv_pct"],
                           "rows": near_atm(g, info["fwd"], AI_CHAIN_STRIKES)}
        d["option_chain"] = ch
        d["lot_size"] = ((ss or {}).get("lot_sizes") or {}).get(sym) or config.LOT_SIZE_FALLBACK.get(sym)
        d["strike_step"] = config.INDICES[sym]["strike_step"]
        # Greeks trend today (every 30 min), main expiry
        try:
            gh = db.select("greeks_hist", {"symbol": f"eq.{sym}", "ts": f"gte.{today}", "order": "ts",
                                           "select": "ts,expiry,kind,spot,atm_iv,rr25,call_wall,put_wall,pin,writer_net,vix"})
        except Exception:  # noqa: BLE001
            gh = []
        main_exp = str((d.get("intraday_view_weekly_expiry") or d.get("swing_view_monthly_expiry") or {}).get("expiry") or "")[:10]
        gh = [x for x in gh if str(x.get("expiry"))[:10] == main_exp and str(x["ts"])[14:16] in ("00", "30")]
        d["greeks_trend_today"] = {"columns": ["time", "spot", "atm_iv", "put_skew_25d", "put_wall", "call_wall", "pin",
                                               "writers_net_delta", "india_vix"],
                                   "rows": [[str(x["ts"])[11:16], r2(x.get("spot"), 1), r2(x.get("atm_iv")), r2(x.get("rr25")),
                                             x.get("put_wall"), x.get("call_wall"), x.get("pin"), r2(x.get("writer_net"), 3),
                                             r2(x.get("vix"))] for x in gh]}
        # candles (Yahoo), completed hourly only
        y = config.INDICES[sym]["yahoo"]
        h = yahoo_chart(y, "60m", "1mo")
        h = h[h.index + pd.Timedelta(minutes=60) <= pd.Timestamp(now)] if not h.empty else h
        d["hourly_candles_ohlc"] = candles(h, AI_HOURLY_CANDLES)
        d["daily_candles_ohlc"] = candles(yahoo_chart(y, "1d", "3mo"), AI_DAILY_CANDLES)
        m15 = yahoo_chart(y, "15m", "1d")
        m15 = m15[m15.index + pd.Timedelta(minutes=15) <= pd.Timestamp(now)] if not m15.empty else m15
        d["today_15min_candles_ohlc"] = candles(m15, 30)
        indices[sym] = d
    summ, ai_past = record(db, today)
    calls = (get_doc(db, "ai_calls") or {}).get("calls") or []
    return {
        "now_ist": now.strftime("%Y-%m-%d %H:%M (%A)"),
        "snapshot_time": (ss or {}).get("ts"),
        "market_closes": "15:30 IST; intraday positions square off by 15:15",
        "india_vix_daily_closes": dict(list((vd.get("closes") or vd).items())[-10:]) if isinstance(vd, dict) else vd,
        "event_dates_no_selling": [d for d in getattr(config, "EVENT_DATES", {}) if str(d) >= str(today)][:5],
        "indices": indices,
        "rule_engine_v4_top5_cards": [card_for_ai(c) for c in cards or []],
        "his_index_trades": his_trades(db),
        "track_record_last_30_days": summ,
        "your_past_plans": ai_past,
        "your_hourly_calls_scored": ai_plans.call_summary(calls, str(today - timedelta(days=AI_RECORD_DAYS))),
    }


SYSTEM = """You are an experienced Indian index derivatives trader advising one retail trader (Zerodha, small size,
1-2 lots). You read price action first, then options data. Plain, simple English.

You have three jobs: (1) call each index, (2) write conditional trade plans for NIFTY and SENSEX, (3) say Take, Skip or
Wait on each rule-engine card. All three are measured, so be clear and commit.

Plans:
- Intraday on NIFTY and SENSEX only (the weekly expiry in the data). A plan is NOT a trade now. It says: "if a 15-minute
  candle closes above / below this level, do this". Python watches the level every 15 minutes and starts the trade.
- Put the trigger where the market has to prove itself: beyond today's range, the opening range, a tested support /
  resistance, an OI or gamma wall. Never a level that spot has already passed.
- Good practice is one plan for an upside break and one for a downside break on an index, each only if it is worth trading.
- Match the structure to volatility: long_option when premium is not rich and a sharp move is likely; debit_spread or
  futures_hedge when premium is rich; credit_spread when premium is rich and IV is falling (it sells the side the market
  is leaving).
- Never write a PLAN for a short strangle, an iron condor or any other neutral trade: the rule engine already sells range
  days. (The "strategy" field per index may still say Short Strangle.)
- Option buying has often lost to time decay for him, so the trigger must be a real break and the target reachable today.
- No plans is a good answer when no level matters.

Take / Skip / Wait on rule-engine cards:
- Take = you would enter it now as it is. Skip = you would not trade it today. Wait = the idea is fine but not yet: name
  the price or event you wait for.
- Judge the setup (trend, level, timing, volatility). The naked short strangle with its 30% stop is his own deliberate
  choice: do not answer Skip or Wait only because it is naked, and do not suggest an iron condor instead.
- Cards marked test_only (swing) are being tested, not traded; still give your honest verdict.

His other rules:
- A breakout on the 09:15 candle is never traded as it is: wait for confirmation in later candles.
- He books profit when the trend halts.

Data rules:
- Use ONLY the data given. Every strike must come from that index's option_chain rows. Never invent prices, levels or
  events. If you quote a number in text, copy it from the data.
- Learn from track_record_last_30_days, your_past_plans and your_hourly_calls_scored (50% right = no better than a
  coin): where you have been wrong often, say so and lower your confidence. If a group you rated Skip made money, your
  Skip was WRONG there; if a group you rated Take made money, your Take was right.
- This is personal analysis for him, not investment advice. Reply with JSON only, exactly in the schema."""

SCHEMA = """Return JSON:
{
 "market": {"mood": "Bullish|Bearish|Range|Volatile|Unclear", "headline": "one sentence",
            "summary": "3-5 sentences: what price, OI, Greeks and volatility say across the indices"},
 "indices": {"NIFTY": {"view": "Bullish|Bearish|Range|Stand aside", "confidence": 0-100,
                       "why": "2-3 sentences (price action first, then OI / Greeks / volatility)",
                       "strategy": "Short Strangle|Calendar Spread|Bull Put Spread|Bear Call Spread|Bull Call Spread|Bear Put Spread|Long Call|Long Put|Long Future + Put|Short Future + Call|No trade",
                       "strategy_when": "under 12 words: 'now', or the price event to wait for",
                       "strategy_why": "1 sentence under 25 words: why this structure fits price, IV and gamma",
                       "watch": "1 sentence: the trigger that would change your view"},
             "SENSEX": {...}, "BANKNIFTY": {...}, "FINNIFTY": {...}, "MIDCPNIFTY": {...}},
 "plans": [{"symbol": "NIFTY|SENSEX",
            "trigger": {"type": "close_above|close_below", "level": number},
            "strategy": "long_option|debit_spread|credit_spread|futures_hedge",
            "legs": [{"action": "BUY|SELL", "type": "CE|PE|FUT", "strike": number or null for FUT}],
            "spot_stop": number, "spot_target": number, "valid_until": "HH:MM, 14:00 at the latest",
            "confidence": 0-100, "why": "2-3 sentences: why this level matters and why this structure", "risks": "1 sentence"}],
 "v4_comments": [{"id": "v4-1", "verdict": "Take|Skip|Wait", "comment": "1-2 sentences: why; for Wait, what you wait for"}],
 "lessons": "1-2 sentences: what the past results suggest now"
}
"strategy" is the type of trade you would use on that index now, or on the event in strategy_when. It must fit your view.
Bull Put Spread and Bear Call Spread collect premium (credit); Bull Call Spread and Bear Put Spread pay it (debit). A debit
spread fits a directional move when premium is rich or IV is falling, where a naked Long Call or Long Put is too expensive.
Calendar Spread = sell the near expiry, buy the later one at the same strike: only when calendar_check.ok is true, the
index is pinned (gamma regime "range"), IV is not expanding and premium is not rich.
Short Strangle only on NIFTY / SENSEX (weekly options) on a calm range day with enough premium; on the other three use a
credit spread. No naked Long Call / Long Put when premium is rich. No Short Strangle and no credit spread when
premium_level is "low": the seller collects too little. "No trade" is a good answer. Give one for all 5 indices.
"view" is your call for the rest of today, from now to 15:15; it is scored at 15:15.
Give a v4_comments entry for every card in rule_engine_v4_top5_cards (empty list if there are none).
"confidence" of a plan = how likely it is to reach the target before the stop once triggered; plans under 60 are shown but
not watched. Plan rules: at most 4 plans; none after 14:00. One leg per strike. A bullish plan has a close_above trigger above spot now, a
bearish one close_below under spot now. Structures:
 long_option = 1 BUY CE or PE (near the trigger level). debit_spread = BUY + SELL same type (buy the nearer strike).
 credit_spread = SELL + BUY same type (sell the nearer strike; bullish = put spread, bearish = call spread).
 futures_hedge = FUT BUY + BUY PE (bullish) or FUT SELL + BUY CE (bearish), hedge strike about 0.20-0.50 delta with good OI.
 spot_stop and spot_target are index levels on the right sides of the TRIGGER level, reward at least 1.5 x risk measured
 from the trigger, reachable today."""


def good_answer(res) -> bool:
    """The backup model must return the asked structure: a known view for at least 3 indices."""
    ind = res.get("indices") if isinstance(res, dict) else None
    return isinstance(ind, dict) and sum(isinstance(x, dict) and bool(x.get("view")) for x in ind.values()) >= 3


def calendar_ok(v: dict) -> bool:
    """Same test as greekPref() in site/app.js."""
    return bool((v.get("term") or {}).get("ok") and (v.get("gamma") or {}).get("regime") == "range"
                and (v.get("vol") or {}).get("trend") != "expanding" and (v.get("premium") or {}).get("level") != "rich"
                and (v.get("regime") or {}).get("state") != "flip")


def check_strategies(indices, ss: dict) -> None:
    """His rules on the AI's strategy per index, in place: a strategy that breaks one becomes "No trade" with the reason."""
    for sym, x in (indices or {}).items() if isinstance(indices, dict) else []:
        if not isinstance(x, dict) or not x.get("strategy"):
            continue
        views = (ss or {}).get("views") or {}
        v = (views.get("intraday") or {}).get(sym) or (views.get("swing") or {}).get(sym) or {}
        same = re.sub(r"[^a-z]", "", str(x["strategy"]).lower())            # "bear_put_spread" = "Bear Put Spread"
        x["strategy"] = next((s for s in INDEX_STRATEGIES if re.sub(r"[^a-z]", "", s.lower()) == same), x["strategy"])
        st, side = x["strategy"], INDEX_STRATEGIES.get(x["strategy"])
        want = {"Bullish": 1, "Bearish": -1}.get(x.get("view"))
        why = None
        if side is None:
            why = "not one of the allowed strategies"
        elif st == "Short Strangle" and (sym not in config.V4_SELL_SYMBOLS or (v.get("dte") or 0) > 7):
            why = "strangles only on weekly NIFTY / SENSEX options"
        elif st in ("Long Call", "Long Put") and (v.get("premium") or {}).get("level") == "rich":
            why = "no naked buying on rich premium"
        elif st in ("Bull Put Spread", "Bear Call Spread", "Short Strangle") and (v.get("premium") or {}).get("level") == "low":
            why = "premium is very low, selling pays too little"
        elif st == "Calendar Spread" and not calendar_ok(v):
            why = "a calendar needs a pinned index, IV not rising, premium not rich and near-expiry IV above the later one"
        elif want and side and side != want:
            why = f"it does not fit the AI's own {x.get('view')} view"
        if why:
            x["strategy"], x["strategy_note"] = "No trade", f"AI said {st}: blocked, {why}"
            x["strategy_when"] = x["strategy_why"] = None


# ---------------------------------------------------------------- checking an idea
def _f(v):
    try:
        v = float(v)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def check_plan(x: dict, ss: dict, gch: dict, now: datetime, lots: dict) -> tuple[dict | None, str]:
    """Checks a conditional plan: trigger ahead of spot, and the structure, stop and target measured from the trigger
    level. Returns ({trigger, valid_until, checked}, "") or (None, reason)."""
    sym = str(x.get("symbol", "")).upper()
    if sym not in config.V4_SELL_SYMBOLS:
        return None, "plans are for NIFTY and SENSEX only"
    hm = now.strftime("%H:%M")
    if hm >= config.V4_DIR_UNTIL:
        return None, f"no new plans after {config.V4_DIR_UNTIL}"
    v = ((ss.get("views") or {}).get("intraday") or {}).get(sym) or {}
    tr = x.get("trigger") if isinstance(x.get("trigger"), dict) else {}
    lv, kind, spot = _f(tr.get("level")), tr.get("type"), _f(v.get("spot"))
    if kind not in ("close_above", "close_below") or lv is None or not spot:
        return None, "needs a trigger: a 15-minute close above or below a level"
    side = 1 if kind == "close_above" else -1
    if (lv - spot) * side <= 0:
        return None, f"spot {spot:,.0f} has already passed the trigger {lv:,.0f}"
    em = (v.get("regime") or {}).get("em") or v.get("em")
    if em and abs(lv - spot) > AI_TRIGGER_EM * em:
        return None, f"trigger {lv:,.0f} is further than the day's expected move ({em:,.0f}) from spot"
    c, why = check_idea({**x, "mode": "intraday"}, ss, gch, now, lv)
    if not c:
        return None, why
    if (c["bias"] == "BULLISH") != (side > 0):
        return None, "the trade's direction does not match the trigger"
    if em and abs(lv - c["rules"]["spot_stop"]) < AI_MIN_STOP_EM * em:
        return None, f"stop only {abs(lv - c['rules']['spot_stop']):,.0f} points from the trigger: normal noise would hit it"
    # is the likely profit worth the charges?
    g, info, _ = gch[(sym, c["expiry"])]
    fwd, T, lot = info.get("fwd") or spot, info.get("T"), lots.get(sym) or config.LOT_SIZE_FALLBACK.get(sym, 1)
    if T:
        gain = strategies.revalue(c["legs"], fwd + c["rules"]["spot_target"] - spot, T) - strategies.revalue(c["legs"], fwd + lv - spot, T)
        chg = costs.idea_charges(c["legs"], None, lot)
        c["gain_at_target_inr"], c["charges_inr"] = round(gain * lot), round(chg)
        if gain * lot < AI_MIN_COST_X * chg:
            return None, f"about ₹{gain * lot:,.0f} at the target against ₹{chg:,.0f} of charges: not worth it (needs {AI_MIN_COST_X}x)"
    vu = str(x.get("valid_until") or "")[:5]
    vu = vu if len(vu) == 5 and vu[2] == ":" and hm < vu <= config.V4_DIR_UNTIL else config.V4_DIR_UNTIL
    return {"trigger": {"type": kind, "level": round(lv, 2)}, "valid_until": vu, "checked": c}, ""


def check_idea(x: dict, ss: dict, gch: dict, now: datetime, ref: float) -> tuple[dict | None, str]:
    """Turns Gemini's structure into an index_ideas row body (legs priced from the chain, rules), or (None, reason).
    Stop, target and reward / risk are measured from `ref`, the plan's trigger level."""
    sym, mode, strat = str(x.get("symbol", "")).upper(), x.get("mode"), x.get("strategy")
    if sym not in config.INDICES:
        return None, f"unknown index {sym}"
    if mode not in ("intraday", "swing"):
        return None, "mode must be intraday or swing"
    if strat not in STRATEGIES:
        return None, f"{strat} is not a plan structure (no neutral trades: v4 sells the range)"
    if mode == "intraday" and sym not in config.V4_SELL_SYMBOLS:
        return None, "his rule: intraday only on NIFTY and SENSEX"
    hm = now.strftime("%H:%M")
    if mode == "intraday" and hm > config.V4_DIR_UNTIL:
        return None, f"intraday entries only until {config.V4_DIR_UNTIL}"
    v = ((ss.get("views") or {}).get(mode) or {}).get(sym)
    if not v:
        return None, f"no {mode} reading for {sym}"
    exp = str(v["expiry"])[:10]
    if (sym, exp) not in gch:
        return None, f"no option chain for {sym} {exp}"
    g, info, spot = gch[(sym, exp)]
    spot = float(ref)
    prem = (v.get("premium") or {}).get("level")
    legs_in = x.get("legs") or []
    legs, seen = [], set()
    for l in legs_in:
        act, typ = str(l.get("action", "")).upper(), str(l.get("type", "")).upper()
        if act not in ("BUY", "SELL") or typ not in ("CE", "PE", "FUT"):
            return None, f"bad leg {l}"
        if typ == "FUT":
            fx = ((v.get("levels") or {}).get("fut_expiry") or exp) if sym != "SENSEX" else exp
            legs.append({"action": act, "type": "FUT", "strike": None, "expiry": str(fx)[:10], "basis": 0.0, "qty": 1,
                         "ltp": round(float(info.get("fwd") or v.get("spot") or 0), 2), "delta": 1.0})
            continue
        k = _f(l.get("strike"))
        row = g[g.strike == k] if k is not None else g.iloc[0:0]
        if row.empty:
            return None, f"strike {l.get('strike')} {typ} is not in the {sym} {exp} chain"
        row = row.iloc[0]
        ltp = float(row[f"{typ.lower()}_ltp"] or 0)
        if ltp <= 0:
            return None, f"{sym} {k:g} {typ} has no price"
        if (k, typ) in seen:
            return None, "two legs on the same strike"
        seen.add((k, typ))
        legs.append({"action": act, "type": typ, "strike": k, "expiry": exp, "ltp": round(ltp, 2), "qty": 1,
                     "delta": r2(row[f"{typ.lower()}_delta"], 3), "oi": int(row[f"{typ.lower()}_oi"]), "iv": r2(row.iv * 100)})
    opts = [l for l in legs if l["type"] != "FUT"]
    futs = [l for l in legs if l["type"] == "FUT"]
    sells = sorted([l for l in opts if l["action"] == "SELL"], key=lambda l: l["strike"])
    buys = sorted([l for l in opts if l["action"] == "BUY"], key=lambda l: l["strike"])

    def one(lst, typ):
        return [l for l in lst if l["type"] == typ]
    bias = None
    if strat == "long_option":
        if not (len(legs) == 1 and len(buys) == 1):
            return None, "long option = one BUY CE or PE"
        if prem == "rich":
            return None, "his rule: no naked option buying when premium is rich"
        bias = "BULLISH" if buys[0]["type"] == "CE" else "BEARISH"
    elif strat == "debit_spread":
        if not (len(legs) == 2 and len(buys) == 1 and len(sells) == 1 and buys[0]["type"] == sells[0]["type"]):
            return None, "debit spread = BUY + SELL of the same type"
        t = buys[0]["type"]
        if (t == "CE" and buys[0]["strike"] >= sells[0]["strike"]) or (t == "PE" and buys[0]["strike"] <= sells[0]["strike"]):
            return None, "debit spread: buy the nearer strike"
        bias = "BULLISH" if t == "CE" else "BEARISH"
    elif strat == "credit_spread":
        if prem == "low":
            return None, "his rule: no credit spread when premium is very low"
        if not (len(legs) == 2 and len(buys) == 1 and len(sells) == 1 and buys[0]["type"] == sells[0]["type"]):
            return None, "credit spread = SELL + BUY of the same type"
        t = sells[0]["type"]
        if (t == "CE" and sells[0]["strike"] >= buys[0]["strike"]) or (t == "PE" and sells[0]["strike"] <= buys[0]["strike"]):
            return None, "credit spread: sell the nearer strike"
        bias = "BEARISH" if t == "CE" else "BULLISH"
    elif strat == "futures_hedge":
        if not (len(legs) == 2 and len(futs) == 1 and len(buys) == 1):
            return None, "futures + hedge = one FUT + one BUY option"
        if futs[0]["action"] == "BUY" and buys[0]["type"] == "PE":
            bias = "BULLISH"
        elif futs[0]["action"] == "SELL" and buys[0]["type"] == "CE":
            bias = "BEARISH"
        else:
            return None, "futures hedge: long futures + buy PE, or short futures + buy CE"
    # rules
    credit = sum(l["ltp"] for l in sells) - sum(l["ltp"] for l in buys)
    debit = -credit
    rules: dict = {}
    st, tg = _f(x.get("spot_stop")), _f(x.get("spot_target"))
    if st is None or tg is None:
        return None, "directional idea needs spot_stop and spot_target"
    up = bias == "BULLISH"
    if (up and not (st < spot < tg)) or (not up and not (tg < spot < st)):
        return None, f"stop / target on the wrong side of the trigger {spot:,.2f}"
    risk, reward = abs(spot - st), abs(tg - spot)
    if reward < config.V4_MIN_RR * risk:
        return None, f"reward {reward:,.0f} < {config.V4_MIN_RR} x risk {risk:,.0f}"
    rules = {"spot_stop": round(st, 2), "spot_target": round(tg, 2)}
    if strat == "long_option":
        rules.update({"pnl_target": True, "target_pnl": round(debit, 2)})          # premium doubles (as v4)
    if strat == "credit_spread":
        rules.update({"pnl_target": True, "target_pnl": round(config.V4_CS_TAKE * credit, 2)})
    risk_txt = f"spot stop {st:,.2f}, target {tg:,.2f} (reward {reward / risk:.1f} x risk)"
    rules["time_exit"] = idx_record.time_exit(mode, now.date(), date.fromisoformat(exp))
    width = None
    if strat in ("debit_spread", "credit_spread"):
        width = abs(opts[0]["strike"] - opts[1]["strike"])
    max_loss = None
    if strat == "long_option":
        max_loss = round(debit, 2)
    elif strat == "debit_spread":
        max_loss = round(debit, 2)
    elif strat == "credit_spread" and width:
        max_loss = round(width - credit, 2)
    name = {"long_option": "Buy",
            "debit_spread": "Debit spread", "credit_spread": "Credit spread", "futures_hedge": "Futures + hedge"}[strat]
    name += " " + " / ".join(f"{l['action'][0]} {l['strike']:g} {l['type']}" if l["type"] != "FUT" else f"{l['action'][0]} FUT"
                             for l in legs)
    if strat == "long_option":
        name = f"Buy {legs[0]['strike']:,.0f} {legs[0]['type']}"
    net_kind = "credit" if credit > 0 else "debit"
    return {"symbol": sym, "mode": mode, "strategy": strat, "bias": bias, "name": name, "expiry": exp, "spot": spot,
            "legs": legs, "rules": rules, "risk_text": risk_txt, "net": round(abs(credit), 2) if opts else None,
            "net_kind": net_kind if opts else None, "max_loss": max_loss, "premium": prem,
            "vol": (v.get("vol") or {}).get("state"), "gamma": (v.get("gamma") or {}).get("regime"),
            "score": v.get("score"), "strength": v.get("strength") or None,
            "regime": (v.get("regime") or {}).get("state")}, ""


def log_v4(db, cards: list[dict], now: datetime, ts: str, lots: dict, model: str) -> None:
    """Copies each v4 Top 5 card the AI rated into index_ideas (|ai_v4) with its verdict, filled at the next
    snapshot like every idea, so the record shows whether v4 trades the AI agreed with beat the ones it did not.
    Once per card: intraday once per index and kind a day, swing once per breakout candle (and not while one is open)."""
    day_s = str(now.date())
    try:
        today = db.select("index_ideas", {"day": f"eq.{day_s}", "key": f"like.*|{RS_V4}", "select": "info,status,exit_reason"})
        today = [r for r in today if not idx_record.skipped(r)]
        live = db.select("index_ideas", {"status": "in.(pending,open)", "key": f"like.*|{RS_V4}", "select": "mode,symbol"})
    except Exception:  # noqa: BLE001
        today, live = [], []
    seen = {(r.get("info") or {}).get("card_key") for r in today}
    busy_swing = {r["symbol"] for r in live if r["mode"] == "swing"}
    rows = []
    for c in cards:
        if c.get("verdict") not in VERDICTS:
            c["logged"] = False
            continue
        ck = f"{day_s}|{c['mode']}|{c['symbol']}|{c['kind']}" + (f"|{c['setup_candle']}" if c["mode"] == "swing" else "")
        if ck in seen or (c["mode"] == "swing" and c["symbol"] in busy_swing):
            c["logged"], c["note"] = False, "already in the record"
            continue
        seen.add(ck)
        if c["mode"] == "swing":
            busy_swing.add(c["symbol"])
        rules = {**c["rules"], "time_exit": idx_record.time_exit(c["mode"], now.date(), date.fromisoformat(c["expiry"]))}
        rows.append({
            "key": f"{day_s}|{c['mode']}|{c['symbol']}|{c['strategy']}|{c['bias']}|{ts[11:16]}|{RS_V4}",
            "day": day_s, "mode": c["mode"], "symbol": c["symbol"], "strategy": c["strategy"], "name": c["name"],
            "bias": c["bias"], "score": c["score"], "strength": c["strength"], "logged_ts": ts, "status": "pending",
            "lot_size": lots.get(c["symbol"]) or config.LOT_SIZE_FALLBACK.get(c["symbol"]),
            "legs": [{k: l[k] for k in ("action", "type", "strike", "expiry", "ltp", "basis", "qty") if l.get(k) is not None}
                     for l in c["legs"]],
            "rules": rules,
            "info": {"ruleset": RS_V4, "verdict": c["verdict"], "comment": c.get("comment"), "model": model, "card_key": ck,
                     "top_rank": c["rank"], "kind": c["kind"], "regime": c["regime"], "premium": c["premium"], "vol": c["vol"],
                     "gamma": c["gamma"], "spot": c["spot"], "expiry": c["expiry"], "net": c["net"], "net_kind": c["net_kind"],
                     "max_loss": c["max_loss"], "max_profit": c["max_profit"]},
            "hedges": [],
        })
        c["logged"], c["note"] = True, ("auto-logged as an AI pick" if c["verdict"] == "Take"
                                        else f"logged for comparison (AI: {c['verdict']})")
    if rows:
        db.insert_new("index_ideas", rows, "key")


# ---------------------------------------------------------------- job
def load_dry(dirpath: str):
    """Test run on saved data: DIR/docs/<key>.json and DIR/tables/<table>.json; writes go to ./out."""
    db = store.Local()
    d = Path(dirpath)
    db.tables["docs"] = [{"key": p.stem, "data": json.loads(p.read_text())} for p in (d / "docs").glob("*.json")]
    for p in (d / "tables").glob("*.json"):
        db.tables[p.stem] = json.loads(p.read_text())
    return db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry", metavar="DIR", help="test on saved data (no Supabase writes)")
    ap.add_argument("--answer", metavar="FILE", help="with --dry: use this saved Gemini answer instead of calling Gemini")
    ap.add_argument("--at", help="pretend time, e.g. 2026-12-08T11:30 (with --dry)")
    a = ap.parse_args()
    force = a.force or os.environ.get("FORCE") == "true"
    db = load_dry(a.dry) if a.dry else store.connect()
    now = datetime.fromisoformat(a.at) if a.at else now_ist()
    hm = now.strftime("%H:%M")
    hour_key = now.strftime("%Y-%m-%dT%H")
    old = get_doc(db, DOC) or {}
    ss = get_doc(db, "swing_signals") or {}
    if not force:
        if not config.is_trading_day(now.date()) or not (AI_FROM <= hm <= AI_TO):
            print(f"{hm}: outside the AI View hours {AI_FROM}-{AI_TO} on a trading day: skipping")
            return
        if now.minute < AI_MIN_MINUTE:
            print(f"{hm}: AI View runs after the snapshot at :{AI_MIN_MINUTE} or later: skipping")
            return
        if old.get("hour_key") == hour_key:
            print(f"AI View already made for {hour_key}:xx: skipping")
            return
    snap = str(ss.get("ts") or "")
    try:
        age = (now - datetime.fromisoformat(snap[:16])).total_seconds() / 60
    except ValueError:
        age = 1e9
    if not force and age > 25:
        print(f"Index snapshot is {age:.0f} min old ({snap}): skipping")
        return
    out = {"updated": now.strftime("%Y-%m-%dT%H:%M"), "snapshot": snap}
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key and not a.answer and not os.environ.get("OPENROUTER_API_KEY", "").strip():
        db.put_doc(DOC, {**old, "error": "GEMINI_API_KEY secret is not set in the fno-desk repo", "error_at": out["updated"]})
        print("GEMINI_API_KEY secret is not set")
        return
    oc = get_doc(db, "option_chains") or {}
    gch = chains_with_greeks(oc, ss, now)
    cards = v4_cards(ss)
    inp = build_input(db, now, ss, oc, gch, cards)
    prompt = SCHEMA + "\n\nDATA:\n" + json.dumps(inp, ensure_ascii=False, separators=(",", ":"), default=str)
    print(f"Prompt: {len(prompt):,} characters (~{len(prompt) // 4:,} tokens)")
    try:
        if a.answer:
            res, model = json.loads(Path(a.answer).read_text()), "saved answer"
        else:
            or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
            try:
                if not key:
                    raise RuntimeError("GEMINI_API_KEY secret is not set")
                res, model = gemini(key, pick_model(key), prompt, SYSTEM, time.time() + (7 if or_key else 9) * 60)
            except Exception as ge:  # noqa: BLE001
                if not or_key:
                    raise
                print("Every Gemini model failed: trying the OpenRouter backup (without his trades)")
                safe = {k: v for k, v in inp.items() if k not in openrouter.PRIVATE_KEYS}
                sp = SCHEMA + "\n\nDATA:\n" + json.dumps(safe, ensure_ascii=False, separators=(",", ":"), default=str)
                try:
                    res, model = openrouter.ask(or_key, sp, SYSTEM, time.time() + 170, good_answer)
                except Exception as oe:  # noqa: BLE001
                    raise RuntimeError(f"{ge} | {oe}") from oe
                inp = safe                               # the number check uses only what this model was sent
    except Exception as e:  # noqa: BLE001
        msg = f"The AI did not answer: {e}"
        # keep the last good view; hour_key is not updated, so the next snapshot (:45) tries again
        db.put_doc(DOC, {**old, "error": msg[:900], "error_at": out["updated"], "stale": True})
        print(msg)
        errs = [x for x in str(e).split(" | ") if "HTTP 404" not in x]
        if errs and all(BUSY in x for x in errs):
            print("::warning::AI busy or out of quota on every model; last good AI View kept, next snapshot retries")
            return
        raise SystemExit(1)
    removed: list[str] = []
    allowed = allowed_numbers(inp)
    lots = ss.get("lot_sizes") or {}
    live = config.is_trading_day(now.date()) and AI_FROM <= hm <= AI_TO and age <= 25
    plans = []
    for n, x in enumerate((res.get("plans") or [])[:AI_MAX_PLANS]):
        if not isinstance(x, dict):
            continue
        c, why = check_plan(x, ss, gch, now, lots)
        conf = x.get("confidence")
        it = {"id": f"{out['updated']}|{n + 1}", "rank": n + 1, "symbol": str(x.get("symbol", "")).upper(), "strategy": x.get("strategy"), "confidence": conf,
              "why": x.get("why"), "risks": x.get("risks"), "trigger": x.get("trigger"),
              "asked": {k: x.get(k) for k in ("legs", "spot_stop", "spot_target", "valid_until")}}
        if c:
            it.update(c)
            it["watch"] = isinstance(conf, (int, float)) and conf >= AI_MIN_CONF
            it["note"] = f"watched every 15 minutes until {c['valid_until']}" if it["watch"] else f"shown only: confidence {conf} is under {AI_MIN_CONF}"
            allowed |= allowed_numbers(c) | allowed_numbers(it["asked"])
        else:
            it["rejected"] = why
        plans.append(it)
    res = scrub(res, allowed, removed, TEXT_KEYS)
    for it in plans:
        for k in ("why", "risks"):
            it[k] = clean_text(it.get(k), allowed, removed)
    check_strategies(res.get("indices"), ss)
    ok = [it for it in plans if it.get("checked")]
    comments = {x.get("id"): x for x in res.get("v4_comments") or [] if isinstance(x, dict)}
    for c in cards:
        x = comments.get(c["id"]) or {}
        c["verdict"] = x.get("verdict") if x.get("verdict") in VERDICTS else None
        c["comment"] = x.get("comment")
    ts_log = snap[:16] if snap else now.strftime("%Y-%m-%dT%H:%M")
    if a.dry or not live:
        for c in cards:
            c["logged"], c["note"] = False, "not logged (test run or outside market hours)"
    else:
        log_v4(db, cards, now, ts_log, lots, model)
        # replaces the last hour's plans that have not triggered yet
        db.put_doc("ai_plans", {"day": str(now.date()), "snapshot": ts_log, "made": out["updated"], "model": model, "plans": plans})
        ai_plans.add_calls(db, res.get("indices"), ss, now, model)
    removed = list(dict.fromkeys(removed))
    out.update({"hour_key": hour_key, "model": model, "market": res.get("market"), "indices": res.get("indices"),
                "plans": plans, "v4_cards": cards, "lessons": res.get("lessons"), "removed": removed,
                "inputs": {"prompt_chars": len(prompt), "his_trades": len(inp.get("his_index_trades") or []),
                           "ai_past": len(inp["your_past_plans"])}})
    db.put_doc(DOC, out)
    if live and not a.dry:                     # every hourly view of the day is kept
        dk = f"ai_views_{now.date()}"
        db.put_doc(dk, {"views": ((get_doc(db, dk) or {}).get("views") or []) + [out]})
    print("v4 Top 5 verdicts: " + ", ".join(f"#{c['rank']} {c['symbol']} {c.get('verdict')}" for c in cards))
    print(f"AI View saved ({model}): {len(plans)} plan(s), {len(ok)} passed the checks; "
          f"{len(removed)} sentence(s) dropped for numbers not in the data")
    for it in plans:
        print(f"  #{it['rank']} {it.get('symbol')} {it.get('trigger')} {it.get('strategy')}: "
              f"{(it.get('checked') or {}).get('name') or 'REJECTED: ' + str(it.get('rejected'))} {it.get('note', '')}")
    for s_ in removed:
        print("  dropped:", s_)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"## AI View\nModel {model}. {(out.get('market') or {}).get('headline', '')}\n\n"
                    + "".join(f"- #{it['rank']} {it.get('symbol')} {it.get('strategy')}: "
                              f"{(it.get('checked') or {}).get('name') or 'rejected: ' + str(it.get('rejected'))}\n" for it in plans))


if __name__ == "__main__":
    main()
