"""AI View (Google Gemini, free tier) for the index desk (8 Dec 2026, his request).

  python -m desk.ai_view [--force] [--dry DIR]

Once an hour (after the index snapshot at about :30, 09:30-14:30 IST) the desk sends Gemini what it already
has for the 5 indices: the rule set v4 reading (market condition, premium, gamma walls, swing base, factors and
the v4 ideas with their failed checks), the option chain around ATM with Greeks, today's Greeks trend, hourly /
daily / 15-min candles from Yahoo, his own index trades, the Index Track Record (v4) results and the AI's own
past results. Gemini returns a market view per index and at most 3 trade ideas.

Python checks every idea before it is shown as tradable: the strikes must exist in the chain with a price, the
structure must match its name, stop and target must sit on the right sides of spot with reward >= V4_MIN_RR x
risk, and his rules are enforced (intraday only on NIFTY / SENSEX, no strangles or condors on swing, no naked
option buying when premium is rich, intraday entries until V4_DIR_UNTIL). Ideas that pass are logged in
index_ideas with key ending |ai and info.ruleset "ai": the snapshot job fills them at the NEXT snapshot and
closes them by their own rules exactly like the v4 ideas (AI track record on the AI View tab; the Index Track
Record tab shows v4 only). The AI never changes the v4 rules, scores or ideas.

Sentences whose numbers are not in the data sent are dropped (listed in `removed`), as on Global Macro Desk.
Doc `ai_view`. Needs repo secret GEMINI_API_KEY (free tier: Google may use the data sent to improve its products;
his choice, 8 Dec 2026, includes his own index trades)."""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from . import config, greeks, idx_record, store
from .gemini import BUSY, allowed_numbers, clean_text, gemini, pick_model, scrub
from .sources import yahoo_chart

IST = ZoneInfo(config.TZ)
RS = "ai"
DOC = "ai_view"

# ---------------------------------------------------------------- settings (his choices, 8 Dec 2026)
AI_FROM, AI_TO = "09:25", "14:59"   # hourly, after the first snapshot at/after :25 of each hour (09:30 ... 14:30)
AI_MIN_MINUTE = 25
AI_MAX_IDEAS = 3                    # ideas per run
AI_INTRADAY_PER_DAY = 2             # AI intraday ideas logged per index per day
AI_CHAIN_STRIKES = 10               # strikes each side of ATM sent to Gemini
AI_HOURLY_CANDLES = 30
AI_DAILY_CANDLES = 20
AI_RECORD_DAYS = 30                 # track-record window sent as feedback
AI_MIN_CONF = 60                    # his choice (8 Dec 2026): the AI's own ideas are auto-logged from confidence 60
RS_V4 = "ai_v4"                     # v4 Top 5 cards copied into the record with the AI's verdict (Agree / Partly / Disagree)
VERDICTS = ("Agree", "Partly", "Disagree")
STRATEGIES = ("short_strangle", "iron_condor", "long_option", "debit_spread", "credit_spread", "futures_hedge")
PREMIUM_SELL = ("short_strangle", "iron_condor")
TEXT_KEYS = ("headline", "summary", "why", "rules_comment", "watch", "risks", "entry_note", "lessons", "comment")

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
    """Closed v4 and AI ideas of the last AI_RECORD_DAYS: summary by group + the AI's own recent ideas."""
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
        if rs not in ("v4", RS, RS_V4):
            continue
        net = info.get("net_inr", r.get("pnl_inr"))
        who = {"v4": "rules v4", RS: "AI own ideas", RS_V4: f"v4 cards the AI rated {info.get('verdict')}"}[rs]
        k = f"{who} | {r['mode']} | {r['strategy']}"
        s = summ.setdefault(k, {"trades": 0, "wins": 0, "net_inr_after_costs": 0.0})
        s["trades"] += 1
        s["wins"] += 1 if (net or 0) > 0 else 0
        s["net_inr_after_costs"] = round(s["net_inr_after_costs"] + float(net or 0), 0)
    mine = sorted([r for r in rows if (r.get("info") or {}).get("ruleset") == RS], key=lambda r: str(r["logged_ts"]))[-15:]
    ai = [{"day": r["day"], "symbol": r["symbol"], "mode": r["mode"], "strategy": r["strategy"], "bias": r["bias"],
           "name": r["name"], "exit": r.get("exit_reason"), "net_inr": (r.get("info") or {}).get("net_inr"),
           "confidence": (r.get("info") or {}).get("confidence"), "why_it_was_taken": (r.get("info") or {}).get("why")}
          for r in mine]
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
            "spot": v.get("spot"), "why": m.get("why"), "exit": m.get("exit"), "net": m.get("net"), "net_kind": m.get("net_kind"),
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
            "rule_engine_reason": c["why"], "exit_rules": c["exit"], "alternative_structure": c["alternative"]}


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
        "your_past_ai_ideas": ai_past,
    }


SYSTEM = """You are an experienced Indian index derivatives trader advising one retail trader (Zerodha, small size,
1-2 lots). You read price action first, then options data. Plain, simple English.

His rules (follow them; Python also enforces the hard ones):
- Intraday trades only on NIFTY and SENSEX (weekly expiry). Swing trades on any of the 5 indices with the monthly
  expiry (>= 7 days left); swing holds up to 3 sessions.
- Range day with good premium: sell premium intraday (short strangle, or an iron condor for defined risk) on NIFTY /
  SENSEX, strikes outside the walls and the day's expected move. When premium is very low or IV is rising, do not sell.
- Do NOT buy options (long_option / debit_spread) unless a sharp breakout or a volatility (IV / India VIX) spike is
  likely: option buying has mostly lost to time decay for him. Never naked option buying when premium is rich.
- Futures + OTM option hedge only on strong momentum out of a consolidation (hourly base breakout / breakdown).
- Credit spreads when premium is rich and IV / VIX is expected to fall.
- A breakout on the 09:15 candle is never traded as it is: wait for confirmation in later candles.
- No strangles or condors on swing.
- His past results: option buying and futures-based ideas lost money, premium selling on range days made money.
  He books profit when the trend halts (2-3 hourly candles without a new high, then a close below the previous
  candle's low; mirror for shorts).
- "No trade" is a good answer. Give an idea only when the setup is clearly good; quality over quantity.

Data rules:
- Use ONLY the data given. Every strike must come from that index's option_chain rows for the expiry you use.
  Never invent prices, levels or events. If you quote a number in text, copy it from the data.
- Learn from track_record_last_30_days, your_past_ai_ideas and his_index_trades: say what has worked and avoid
  repeating what lost.
- The rule engine (v4) is a second opinion: say where you agree or disagree and why.
- This is personal analysis for him, not investment advice. Reply with JSON only, exactly in the schema."""

SCHEMA = """Return JSON:
{
 "market": {"mood": "Bullish|Bearish|Range|Volatile|Unclear", "headline": "one sentence",
            "summary": "3-5 sentences: what price, OI, Greeks and volatility say across the indices"},
 "indices": {"NIFTY": {"view": "Bullish|Bearish|Range|Stand aside", "confidence": 0-100,
                       "why": "2-3 sentences (price action first, then OI / Greeks / volatility)",
                       "rules_v4": "Agree|Partly|Disagree", "rules_comment": "1 sentence",
                       "watch": "1 sentence: the trigger that would change your view or start a trade"},
             "SENSEX": {...}, "BANKNIFTY": {...}, "FINNIFTY": {...}, "MIDCPNIFTY": {...}},
 "ideas": [{"symbol": "NIFTY|SENSEX|BANKNIFTY|FINNIFTY|MIDCPNIFTY", "mode": "intraday|swing",
            "strategy": "short_strangle|iron_condor|long_option|debit_spread|credit_spread|futures_hedge",
            "legs": [{"action": "BUY|SELL", "type": "CE|PE|FUT", "strike": number or null for FUT}],
            "spot_stop": number or null, "spot_target": number or null,
            "range_low": number or null, "range_high": number or null,
            "confidence": 0-100, "why": "2-3 sentences", "risks": "1-2 sentences",
            "entry_note": "1 sentence: when / how to enter"}],
 "v4_comments": [{"id": "v4-1", "verdict": "Agree|Partly|Disagree", "comment": "1-2 sentences: would you take this rule-engine
                  trade now, and why / why not"}],
 "best": "symbol of the single best idea, or 'none'",
 "lessons": "1-2 sentences: what the past results (his trades, the track records, your past ideas) suggest now"
}
Give a v4_comments entry for every card in rule_engine_v4_top5_cards (empty list if there are none).
"confidence" is how likely the idea is to work as planned; ideas under 60 are shown but not traded.
Idea rules: at most 3 ideas (0 is fine); do not repeat a v4 card as your own idea (comment on it instead). One leg per strike. Structures:
 short_strangle = SELL CE above spot + SELL PE below spot (intraday only), give range_low / range_high: the spot
   band outside which the range view is wrong (it closes the trade); it must contain spot.
 iron_condor = short_strangle + BUY CE further up + BUY PE further down (intraday only), range as above.
 long_option = 1 BUY CE or PE. debit_spread = BUY + SELL same type (buy the nearer strike).
 credit_spread = SELL + BUY same type (sell the nearer strike; bullish = put spread, bearish = call spread).
 futures_hedge = FUT BUY + BUY PE (bullish) or FUT SELL + BUY CE (bearish), hedge strike about 0.20-0.50 delta with good OI.
 Directional ideas (all except short_strangle / iron_condor) need spot_stop and spot_target on the index spot,
 on the right sides of spot, with reward at least 1.2 x risk."""


# ---------------------------------------------------------------- checking an idea
def _f(v):
    try:
        v = float(v)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def check_idea(x: dict, ss: dict, gch: dict, now: datetime) -> tuple[dict | None, str]:
    """Turns Gemini's idea into an index_ideas row body (legs priced from the chain, rules), or (None, reason)."""
    sym, mode, strat = str(x.get("symbol", "")).upper(), x.get("mode"), x.get("strategy")
    if sym not in config.INDICES:
        return None, f"unknown index {sym}"
    if mode not in ("intraday", "swing"):
        return None, "mode must be intraday or swing"
    if strat not in STRATEGIES:
        return None, f"unknown strategy {strat}"
    if mode == "intraday" and sym not in config.V4_SELL_SYMBOLS:
        return None, "his rule: intraday only on NIFTY and SENSEX"
    if mode == "swing" and strat in PREMIUM_SELL:
        return None, "his rule: no strangles or condors on swing"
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
    spot = float(v.get("spot") or spot)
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
                         "delta": 1.0})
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
                     "delta": r2(row[f"{typ.lower()}_delta"], 3), "oi": int(row[f"{typ.lower()}_oi"])})
    opts = [l for l in legs if l["type"] != "FUT"]
    futs = [l for l in legs if l["type"] == "FUT"]
    sells = sorted([l for l in opts if l["action"] == "SELL"], key=lambda l: l["strike"])
    buys = sorted([l for l in opts if l["action"] == "BUY"], key=lambda l: l["strike"])

    def one(lst, typ):
        return [l for l in lst if l["type"] == typ]
    bias = None
    if strat == "short_strangle":
        if not (len(legs) == 2 and len(one(sells, "CE")) == 1 and len(one(sells, "PE")) == 1):
            return None, "short strangle = SELL one CE + SELL one PE"
        if not (one(sells, "CE")[0]["strike"] > spot > one(sells, "PE")[0]["strike"]):
            return None, "strangle strikes must be on both sides of spot"
        bias = "NEUTRAL"
    elif strat == "iron_condor":
        sc, sp_, bc, bp = one(sells, "CE"), one(sells, "PE"), one(buys, "CE"), one(buys, "PE")
        if not (len(legs) == 4 and len(sc) == len(sp_) == len(bc) == len(bp) == 1):
            return None, "iron condor = SELL CE + SELL PE + BUY CE + BUY PE"
        if not (bc[0]["strike"] > sc[0]["strike"] > spot > sp_[0]["strike"] > bp[0]["strike"]):
            return None, "iron condor strikes out of order"
        bias = "NEUTRAL"
    elif strat == "long_option":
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
    if strat in PREMIUM_SELL:
        if credit <= 0:
            return None, "no credit"
        lo, hi = _f(x.get("range_low")), _f(x.get("range_high"))
        band = (v.get("regime") or {}).get("band")
        if lo is None or hi is None:
            if not band:
                return None, "short premium needs range_low / range_high"
            lo, hi = band
        if not (lo < spot < hi):
            return None, "the range band must contain spot"
        rules = {"stop_pnl": round(-config.V4_SELL_STOP * credit, 2), "target_pnl": None, "exit_band": [round(lo, 2), round(hi, 2)],
                 "exit_vix": (v.get("regime") or {}).get("vix_exit")}
        risk_txt = f"stop at a loss of {config.V4_SELL_STOP:.0%} of the credit, or spot outside {lo:,.0f}–{hi:,.0f}"
    else:
        st, tg = _f(x.get("spot_stop")), _f(x.get("spot_target"))
        if st is None or tg is None:
            return None, "directional idea needs spot_stop and spot_target"
        up = bias == "BULLISH"
        if (up and not (st < spot < tg)) or (not up and not (tg < spot < st)):
            return None, f"stop / target on the wrong side of spot {spot:,.2f}"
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
    elif strat == "iron_condor":
        w = max(one(buys, "CE")[0]["strike"] - one(sells, "CE")[0]["strike"], one(sells, "PE")[0]["strike"] - one(buys, "PE")[0]["strike"])
        max_loss = round(w - credit, 2)
    name = {"short_strangle": "Short strangle", "iron_condor": "Iron condor", "long_option": "Buy",
            "debit_spread": "Debit spread", "credit_spread": "Credit spread", "futures_hedge": "Futures + hedge"}[strat]
    name += " " + " / ".join(f"{l['action'][0]} {l['strike']:g} {l['type']}" if l["type"] != "FUT" else f"{l['action'][0]} FUT"
                             for l in legs)
    net_kind = "credit" if credit > 0 else "debit"
    return {"symbol": sym, "mode": mode, "strategy": strat, "bias": bias, "name": name, "expiry": exp, "spot": spot,
            "legs": legs, "rules": rules, "risk_text": risk_txt, "net": round(abs(credit), 2) if opts else None,
            "net_kind": net_kind if opts else None, "max_loss": max_loss, "premium": prem,
            "vol": (v.get("vol") or {}).get("state"), "gamma": (v.get("gamma") or {}).get("regime"),
            "score": v.get("score"), "strength": v.get("strength") or None,
            "regime": (v.get("regime") or {}).get("state")}, ""


def log_ai(db, ok: list[dict], now: datetime, ts: str, lots: dict, model: str) -> None:
    """Logs checked ideas in index_ideas (|ai). One AI idea per index and mode at a time; intraday at most
    AI_INTRADAY_PER_DAY per index per day."""
    day_s = str(now.date())
    try:
        live = db.select("index_ideas", {"status": "in.(pending,open)", "key": "like.*|ai", "select": "mode,symbol"})
        today = db.select("index_ideas", {"day": f"eq.{day_s}", "key": "like.*|ai", "select": "mode,symbol"})
    except Exception:  # noqa: BLE001
        live, today = [], []
    busy = {(r["mode"], r["symbol"]) for r in live}
    count: dict = {}
    for r in today:
        count[(r["mode"], r["symbol"])] = count.get((r["mode"], r["symbol"]), 0) + 1
    rows = []
    for it in ok:
        c = it["checked"]
        k = (c["mode"], c["symbol"])
        conf = it.get("confidence")
        if not isinstance(conf, (int, float)) or conf < AI_MIN_CONF:
            it["logged"], it["note"] = False, f"not logged: confidence {conf} is under {AI_MIN_CONF}"
            continue
        if k in busy:
            it["logged"], it["note"] = False, f"not logged: an AI {c['mode']} idea on {c['symbol']} is still open"
            continue
        if c["mode"] == "intraday" and count.get(k, 0) >= AI_INTRADAY_PER_DAY:
            it["logged"], it["note"] = False, f"not logged: {AI_INTRADAY_PER_DAY} AI intraday ideas on {c['symbol']} today already"
            continue
        busy.add(k)
        count[k] = count.get(k, 0) + 1
        rows.append({
            "key": f"{day_s}|{c['mode']}|{c['symbol']}|{c['strategy']}|{c['bias']}|{ts[11:16]}|{RS}",
            "day": day_s, "mode": c["mode"], "symbol": c["symbol"], "strategy": c["strategy"], "name": c["name"],
            "bias": c["bias"], "score": c["score"], "strength": c["strength"], "logged_ts": ts, "status": "pending",
            "lot_size": lots.get(c["symbol"]) or config.LOT_SIZE_FALLBACK.get(c["symbol"]),
            "legs": [{k2: l[k2] for k2 in ("action", "type", "strike", "expiry", "ltp", "basis", "qty") if l.get(k2) is not None}
                     for l in c["legs"]],
            "rules": c["rules"],
            "info": {"ruleset": RS, "model": model, "confidence": it.get("confidence"), "why": it.get("why"),
                     "risks": it.get("risks"), "rank": it.get("rank"), "kind": "short" if c["strategy"] in PREMIUM_SELL else
                     ("swing" if c["mode"] == "swing" else "directional"), "regime": c["regime"], "premium": c["premium"],
                     "vol": c["vol"], "gamma": c["gamma"], "spot": c["spot"], "expiry": c["expiry"], "net": c["net"],
                     "net_kind": c["net_kind"], "max_loss": c["max_loss"]},
            "hedges": [],
        })
        it["logged"], it["note"] = True, "logged in the AI track record (filled at the next 15-min snapshot)"
    if rows:
        db.insert_new("index_ideas", rows, "key")


def log_v4(db, cards: list[dict], now: datetime, ts: str, lots: dict, model: str) -> None:
    """Copies each v4 Top 5 card the AI rated into index_ideas (|ai_v4) with its verdict, filled at the next
    snapshot like every idea, so the record shows whether v4 trades the AI agreed with beat the ones it did not.
    Once per card: intraday once per index and kind a day, swing once per breakout candle (and not while one is open)."""
    day_s = str(now.date())
    try:
        today = db.select("index_ideas", {"day": f"eq.{day_s}", "key": f"like.*|{RS_V4}", "select": "info"})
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
        c["logged"], c["note"] = True, ("auto-logged as an AI pick" if c["verdict"] == "Agree"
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
    if not key and not a.answer:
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
            res, model = gemini(key, pick_model(key), prompt, SYSTEM, time.time() + 9 * 60)
    except Exception as e:  # noqa: BLE001
        msg = f"Gemini did not answer: {e}"
        # keep the last good view; hour_key is not updated, so the next snapshot (:45) tries again
        db.put_doc(DOC, {**old, "error": msg[:900], "error_at": out["updated"], "stale": True})
        print(msg)
        errs = [x for x in str(e).split(" | ") if "HTTP 404" not in x]
        if errs and all(BUSY in x for x in errs):
            print("::warning::Gemini busy or out of quota on every model; last good AI View kept, next snapshot retries")
            return
        raise SystemExit(1)
    removed: list[str] = []
    allowed = allowed_numbers(inp)
    lots = ss.get("lot_sizes") or {}
    ideas = []
    for n, x in enumerate((res.get("ideas") or [])[:AI_MAX_IDEAS]):
        if not isinstance(x, dict):
            continue
        c, why = check_idea(x, ss, gch, now)
        it = {"rank": n + 1, "symbol": x.get("symbol"), "mode": x.get("mode"), "strategy": x.get("strategy"),
              "confidence": x.get("confidence"), "why": x.get("why"), "risks": x.get("risks"), "entry_note": x.get("entry_note"),
              "asked": {k: x.get(k) for k in ("legs", "spot_stop", "spot_target", "range_low", "range_high")}}
        if c:
            it["checked"] = c
            allowed |= allowed_numbers(c) | allowed_numbers(it["asked"])
        else:
            it["rejected"] = why
        ideas.append(it)
    res = scrub(res, allowed, removed, TEXT_KEYS)
    for it in ideas:
        for k in ("why", "risks", "entry_note"):
            it[k] = clean_text(it.get(k), allowed, removed)
    ok = [it for it in ideas if it.get("checked")]
    comments = {x.get("id"): x for x in res.get("v4_comments") or [] if isinstance(x, dict)}
    for c in cards:
        x = comments.get(c["id"]) or {}
        c["verdict"] = x.get("verdict") if x.get("verdict") in VERDICTS else None
        c["comment"] = x.get("comment")
    ts_log = snap[:16] if snap else now.strftime("%Y-%m-%dT%H:%M")
    if a.dry:
        for it in ok:
            it["logged"], it["note"] = False, "dry run: not logged"
        for c in cards:
            c["logged"], c["note"] = False, "dry run: not logged"
    else:
        log_ai(db, ok, now, ts_log, lots, model)
        log_v4(db, cards, now, ts_log, lots, model)
    removed = list(dict.fromkeys(removed))
    out.update({"hour_key": hour_key, "model": model, "market": res.get("market"), "indices": res.get("indices"),
                "ideas": ideas, "v4_cards": cards, "best": res.get("best"), "lessons": res.get("lessons"), "removed": removed,
                "inputs": {"prompt_chars": len(prompt), "his_trades": len(inp["his_index_trades"]),
                           "ai_past": len(inp["your_past_ai_ideas"])}})
    db.put_doc(DOC, out)
    print("v4 Top 5 verdicts: " + ", ".join(f"#{c['rank']} {c['symbol']} {c.get('verdict')}" for c in cards))
    print(f"AI View saved ({model}): {len(ideas)} idea(s), {len(ok)} passed the checks; "
          f"{len(removed)} sentence(s) dropped for numbers not in the data")
    for it in ideas:
        print(f"  #{it['rank']} {it.get('symbol')} {it.get('mode')} {it.get('strategy')}: "
              f"{(it.get('checked') or {}).get('name') or 'REJECTED: ' + str(it.get('rejected'))} {it.get('note', '')}")
    for s_ in removed:
        print("  dropped:", s_)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"## AI View\nModel {model}. {(out.get('market') or {}).get('headline', '')}\n\n"
                    + "".join(f"- #{it['rank']} {it.get('symbol')} {it.get('strategy')}: "
                              f"{(it.get('checked') or {}).get('name') or 'rejected: ' + str(it.get('rejected'))}\n" for it in ideas))


if __name__ == "__main__":
    main()
