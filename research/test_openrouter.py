"""Read-only test of the backup models: real data in, nothing saved."""
import json, os, time
from desk import ai_view as a, openrouter as o, store
real = store.connect()
class RO:
    def select(self, *x, **k): return real.select(*x, **k)
db, now = RO(), a.now_ist()
key = os.environ.get("OPENROUTER_API_KEY", "").strip()
print("key set:", bool(key), "| looks like an OpenRouter key:", key.startswith("sk-or-"))
ss, oc = a.get_doc(db, "swing_signals") or {}, a.get_doc(db, "option_chains") or {}
inp = a.build_input(db, now, ss, oc, a.chains_with_greeks(oc, ss, now), a.v4_cards(ss))
inp = {k: v for k, v in inp.items() if k not in o.PRIVATE_KEYS}
p = a.SCHEMA + "\n\nDATA:\n" + json.dumps(inp, ensure_ascii=False, separators=(",", ":"), default=str)
print("prompt chars", len(p), "| his trades in it:", "his_note" in p.split("DATA:")[1])
models = list(o.MODELS)
for m in models:
    o.MODELS[:] = [m]; t = time.time()
    try:
        r, _ = o.ask(key, p, a.SYSTEM, time.time() + 170, a.good_answer)
        a.check_strategies(r.get("indices"), ss)
        rem = []; r = a.scrub(r, a.allowed_numbers(inp), rem, a.TEXT_KEYS)
        print(f"OK {m} {time.time()-t:.0f}s | plans {len(r.get('plans') or [])} | sentences dropped {len(rem)}")
        for s, x in r["indices"].items(): print("   ", s, {k: x.get(k) for k in ("view", "confidence", "strategy", "strategy_when", "strategy_why", "strategy_note", "why")})
    except Exception as e: print(f"FAIL {m} {time.time()-t:.0f}s", e)
