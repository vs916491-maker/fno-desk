"""Friday review (Google Gemini, free tier; his request 8 Dec 2026).

  python -m desk.ai_review [--force] [--dry DIR] [--answer FILE] [--at 2026-12-11T16:15]

Every Friday at about 4:15 pm IST (Supabase pg_cron -> workflow ai-review.yml; GitHub schedule as a backup) Gemini
reviews the last weeks of results and suggests improvements to:
  - the index rules v4 (Index Track Record),
  - the AI View itself (its own plans and hourly calls, its verdicts on the v4 cards, its confidence cut-off and checks),
  - the stock screener rules v2 (Stock Track Records vs his own My Stock Trades).
Suggestions are shown on the AI View tab only. Nothing changes until he approves a change and asks for it.
Every suggestion carries its evidence (number of trades); config keys it names are checked against desk/config.py.
Doc `ai_review`: {"latest": {...}, "history": [the 8 previous reviews]}."""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import ai_plans, ai_view, config, store
from .gemini import BUSY, allowed_numbers, gemini, pick_model, scrub

DOC = "ai_review"
REVIEW_DAY = 4                      # Friday
REVIEW_FROM = "16:00"
WEEKS = 4                           # results window sent (this week flagged)
MIN_SAMPLE = 10                     # suggestions resting on fewer finished trades are marked "thin evidence"
TEXT_KEYS = ("summary", "verdict", "title", "change", "why", "evidence", "expected_effect", "risk", "text", "note")
CONFIG_PREFIXES = ("V4_", "BB_", "S2_", "WARN_", "INDEX_IDEA_SESSIONS", "EF_MAX_DAYS", "INTRADAY_EXIT_TIME")


def config_numbers() -> dict:
    out = {}
    for k in dir(config):
        if k.startswith(CONFIG_PREFIXES) and not k.startswith("__"):
            v = getattr(config, k)
            if isinstance(v, (int, float, str, bool, tuple, list, dict)) and len(json.dumps(v, default=str)) < 400:
                out[k] = v
    for k in ("AI_MIN_CONF", "AI_MAX_PLANS", "AI_INTRADAY_PER_DAY", "AI_CHAIN_STRIKES", "AI_MIN_COST_X", "AI_CHASE_MAX"):
        out[f"ai_view.{k}"] = getattr(ai_view, k)
    return out


def index_rows(db, since: str, week_start: str) -> list:
    try:
        rows = db.select("index_ideas", {"status": "eq.closed", "day": f"gte.{since}",
                                         "select": "day,mode,symbol,strategy,bias,name,exit_reason,pnl_inr,r_mult,mfe_inr,mae_inr,info,logged_ts,entry_ts,exit_ts"})
    except Exception:  # noqa: BLE001
        rows = []
    out = []
    for r in rows:
        i = r.get("info") or {}
        rs = i.get("ruleset")
        # verdicts before 24 Dec 2026 (Agree / Partly / Disagree) and the old iron condors ("ai") are a closed chapter
        if rs not in ("v4", ai_view.RS_PLAN, ai_view.RS_V4) or (rs == ai_view.RS_V4 and i.get("verdict") not in ai_view.VERDICTS):
            continue
        out.append({"set": {"v4": "rules_v4", ai_view.RS_PLAN: "ai_plan", ai_view.RS_V4: "v4_card_rated_by_ai"}[i["ruleset"]],
                    "this_week": str(r["day"]) >= week_start, "day": r["day"], "mode": r["mode"], "symbol": r["symbol"],
                    "strategy": r["strategy"], "bias": r["bias"], "kind": i.get("kind"), "role": i.get("role"),
                    "ai_verdict": i.get("verdict"), "ai_confidence": i.get("confidence"), "premium": i.get("premium"),
                    "vol": i.get("vol"), "gamma": i.get("gamma"), "regime": i.get("regime"),
                    "entry": str(r.get("entry_ts") or "")[11:16], "exit": r.get("exit_reason"), "exit_time": str(r.get("exit_ts") or "")[:16],
                    "net_inr_after_costs": i.get("net_inr", r.get("pnl_inr")), "r": r.get("r_mult"),
                    "best_inr": r.get("mfe_inr"), "worst_inr": r.get("mae_inr")})
    return out


def summarise(rows: list, keys: tuple, field: str = "net_inr_after_costs", label: str = "net_inr") -> dict:
    out: dict = {}
    for r in rows:
        k = " | ".join(str(r.get(x)) for x in keys)
        s = out.setdefault(k, {"trades": 0, "wins": 0, label: 0.0})
        v = float(r.get(field) or 0)
        s["trades"] += 1
        s["wins"] += 1 if v > 0 else 0
        s[label] = round(s[label] + v, 2)
    return out


def stock_rows(db, since: str, week_start: str) -> tuple[list, list]:
    try:
        sig = db.select("signal_log", {"kind": "eq.idea", "done": "eq.true", "signal_time": f"gte.{since}",
                                       "select": "symbol,side,signal_time,top_rank,score,result,net_pct,r_mult,mfe_r,mae_r,info"})
    except Exception:  # noqa: BLE001
        sig = []
    rec = []
    for r in sig:
        i = r.get("info") or {}
        if not r.get("top_rank") or (i.get("v2") or {}).get("pass") is False:
            continue
        rec.append({"this_week": str(r["signal_time"]) >= week_start, "symbol": r["symbol"], "side": r["side"],
                    "signal": str(r["signal_time"])[:16], "tab": {"pa": "Price Action", "po": "Price+OI"}.get(i.get("rules"), i.get("rules")),
                    "rank": r["top_rank"], "score": r.get("score"), "setup": i.get("setup"), "base_no": i.get("base_no"),
                    "ema_state": i.get("state"), "risk_pct": i.get("risk_pct"), "vol_ratio": i.get("vol_ratio"),
                    "size_ratio": i.get("size_ratio"), "daily_trend": i.get("daily_trend"), "sector": i.get("sector"),
                    "market_chop": (i.get("v2") or {}).get("market_chop"), "warnings": len(i.get("warnings") or []),
                    "result": r.get("result"), "net_pct": r.get("net_pct"), "r": r.get("r_mult"),
                    "best_r": r.get("mfe_r"), "worst_r": r.get("mae_r")})
    try:
        mine = db.select("trades", {"kind": "eq.stock", "entry_time": f"gte.{since}", "order": "entry_time",
                                    "select": "symbol,side,entry_time,entry,stop,target,exit_time,exit,exit_reason,status,net_pct_after_cost,source,method,notes"})
    except Exception:  # noqa: BLE001
        mine = []
    his = [{"this_week": str(t["entry_time"]) >= week_start, "symbol": t["symbol"], "side": t["side"],
            "entry_time": str(t["entry_time"])[:16], "exit_time": str(t.get("exit_time") or "")[:16], "entry": t.get("entry"),
            "stop": t.get("stop"), "target": t.get("target"), "exit": t.get("exit"), "exit_reason": t.get("exit_reason"),
            "status": t.get("status"), "net_pct_after_cost": t.get("net_pct_after_cost"), "from_tab": t.get("source"),
            "his_note": t.get("notes")} for t in mine]
    return rec, his


SYSTEM = """You are a careful trading-system reviewer for one Indian retail F&O trader. Every Friday you review the
week's results of his desk and suggest improvements to its rules. Plain, simple English.
Rules:
- Use ONLY the data given. Every number you quote must come from it. Small samples mislead: always say how many
  finished trades a suggestion rests on, and prefer "keep watching" when there are fewer than 10.
- A suggestion must be specific and testable: name the config key and the new value when it is a number,
  or describe the exact rule change. One change per suggestion. No more than 3 suggestions per area.
- Prefer removing what loses over adding complexity. Say what is working and should be left alone.
- Respect his known views: price action first, OI second; no option buying unless a sharp breakout or a volatility
  spike; premium selling on range days; no strangles on swing; he books profit when the trend halts.
- How to read the AI's verdicts: Take = it would trade the card, Skip = it would not, Wait = not yet. The card is tracked
  whatever the verdict. Cards rated Skip that LOST money = the AI was RIGHT; cards rated Skip that MADE money = the AI was
  WRONG. The verdicts add value only if Take does better than Skip.
- A v4 idea and its alternative are the same market view. The summary counts main ideas only; the alternatives are in
  their own summary. Never add the two together or count them as two trades.
- Swing ideas are marked test only on the site (not traded) and are still logged.
- ai_hourly_calls: share of its Bullish / Bearish / Range calls that were right by 15:15; 50% = a coin.
- Compare: Take vs Skip vs Wait, the AI's own plans vs rules v4, the stock Top 5 (record) vs his own stock trades (what does he do differently that works?).
- Personal analysis, not advice. Reply with JSON only, exactly in the schema."""

SCHEMA = """Return JSON:
{
 "summary": "3-5 sentences: how the week went across index rules v4, the AI and the stock screener",
 "scorecard": {"index_v4": "1 sentence", "ai_own_ideas": "1 sentence on its own plans and hourly calls", "ai_verdicts_on_v4": "1 sentence: did Take beat Skip?",
               "stock_v2": "1 sentence", "his_stock_trades": "1 sentence"},
 "suggestions": [{"area": "index_v4|ai_view|stock_v2", "title": "short", "change": "the exact change",
                  "config_key": "a key from config_numbers or null", "current": "current value or null", "proposed": "new value or null",
                  "evidence": "the numbers behind it (trades, wins, net)", "sample_trades": integer,
                  "expected_effect": "1 sentence", "risk": "1 sentence: what could go wrong", "priority": "High|Medium|Low"}],
 "keep": [{"area": "index_v4|ai_view|stock_v2", "text": "what is working; leave it"}],
 "watch_next_week": ["up to 4 short items"]
}"""


def week_key(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry", metavar="DIR")
    ap.add_argument("--answer", metavar="FILE")
    ap.add_argument("--at")
    a = ap.parse_args()
    force = a.force or os.environ.get("FORCE") == "true"
    db = ai_view.load_dry(a.dry) if a.dry else store.connect()
    now = datetime.fromisoformat(a.at) if a.at else ai_view.now_ist()
    old = ai_view.get_doc(db, DOC) or {}
    wk = week_key(now.date())
    if not force:
        if now.weekday() != REVIEW_DAY or now.strftime("%H:%M") < REVIEW_FROM:
            print("The review runs on Friday from 16:00 IST: skipping")
            return
        if (old.get("latest") or {}).get("week") == wk:
            print(f"Review for {wk} already made: skipping")
            return
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key and not a.answer:
        print("GEMINI_API_KEY secret is not set")
        db.put_doc(DOC, {**old, "error": "GEMINI_API_KEY secret is not set", "error_at": now.strftime("%Y-%m-%dT%H:%M")})
        return
    week_start = str(now.date() - timedelta(days=now.weekday()))
    since = str(now.date() - timedelta(weeks=WEEKS))
    idx = index_rows(db, since, week_start)
    stk, his = stock_rows(db, since, week_start)
    inp = {
        "review_date": now.strftime("%Y-%m-%d (%A)"), "week_starts": week_start, "window_from": since,
        "index_summary_by_set_mode_strategy": summarise([r for r in idx if r["role"] != "alternative"], ("set", "mode", "strategy")),
        "index_summary_v4_alternatives_same_views": summarise([r for r in idx if r["role"] == "alternative"], ("mode", "strategy")),
        "index_summary_ai_verdicts": summarise([r for r in idx if r["set"] == "v4_card_rated_by_ai"], ("ai_verdict",)),
        "ai_hourly_calls": ai_plans.call_summary((ai_view.get_doc(db, "ai_calls") or {}).get("calls") or [], since),
        "index_trades_finished": idx,
        "stock_top5_summary_by_tab_rank": summarise(stk, ("tab", "rank"), "net_pct", "net_pct_sum"),
        "stock_top5_finished_net_pct": stk,
        "his_stock_trades": his,
        "his_index_trades": ai_view.his_trades(db),
        "config_numbers": config_numbers(),
        "previous_reviews": [{"week": h.get("week"), "suggestions": [s.get("title") for s in h.get("suggestions") or []]}
                             for h in ([old.get("latest")] if old.get("latest") else []) + (old.get("history") or [])[:2]],
    }
    prompt = SCHEMA + "\n\nDATA:\n" + json.dumps(inp, ensure_ascii=False, separators=(",", ":"), default=str)
    print(f"Prompt: {len(prompt):,} characters (~{len(prompt) // 4:,} tokens); index {len(idx)}, stock {len(stk)}, his {len(his)}")
    try:
        if a.answer:
            res, model = json.loads(Path(a.answer).read_text()), "saved answer"
        else:
            res, model = gemini(key, pick_model(key), prompt, SYSTEM, time.time() + 9 * 60)
    except Exception as e:  # noqa: BLE001
        msg = f"Gemini did not answer: {e}"
        db.put_doc(DOC, {**old, "error": msg[:900], "error_at": now.strftime("%Y-%m-%dT%H:%M")})
        print(msg)
        errs = [x for x in str(e).split(" | ") if "HTTP 404" not in x]
        if errs and all(BUSY in x for x in errs):
            print("::warning::Gemini busy or out of quota; run the review again later (workflow AI review, force)")
            return
        raise SystemExit(1)
    removed: list[str] = []
    allowed = allowed_numbers(inp)
    res = scrub(res, allowed, removed, TEXT_KEYS)
    cfg = config_numbers()
    sugg = []
    for s_ in (res.get("suggestions") or [])[:9]:
        if not isinstance(s_, dict):
            continue
        k = s_.get("config_key")
        if k and k not in cfg:
            s_["note"] = f"{k} is not a setting in the desk; read it as a rule idea"
            s_["config_key"] = None
        elif k:
            s_["current"] = cfg[k]
        n = s_.get("sample_trades")
        s_["thin_evidence"] = not isinstance(n, (int, float)) or n < MIN_SAMPLE
        sugg.append(s_)
    latest = {"week": wk, "made": now.strftime("%Y-%m-%dT%H:%M"), "model": model, "summary": res.get("summary"),
              "scorecard": res.get("scorecard"), "suggestions": sugg, "keep": res.get("keep") or [],
              "watch_next_week": res.get("watch_next_week") or [], "removed": list(dict.fromkeys(removed)),
              "inputs": {"index_trades": len(idx), "stock_top5": len(stk), "his_stock_trades": len(his)}}
    hist = ([old["latest"]] if old.get("latest") and old["latest"].get("week") != wk else []) + (old.get("history") or [])
    db.put_doc(DOC, {"latest": latest, "history": hist[:8]})
    print(f"Review {wk} saved ({model}): {len(sugg)} suggestion(s); {len(removed)} sentence(s) dropped")
    for s_ in sugg:
        print(f"  [{s_.get('area')}] {s_.get('title')} ({s_.get('sample_trades')} trades){' THIN' if s_['thin_evidence'] else ''}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(f"## AI Friday review {wk}\n{latest.get('summary') or ''}\n\n"
                    + "".join(f"- [{s_.get('area')}] {s_.get('title')}: {s_.get('change')}\n" for s_ in sugg))


if __name__ == "__main__":
    main()
