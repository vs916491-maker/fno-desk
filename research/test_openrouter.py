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

import threading, requests
def go(tag, m, prompt, extra):
    t = time.time(); first = think = None; txt = ""; r_len = 0; usage = None; err = None
    try:
        r = requests.post(o.URL, headers={"Authorization": f"Bearer {key}"}, stream=True, timeout=(15, 240), json={"model": m, "temperature": .3, "max_tokens": 16384,
            "stream": True, "usage": {"include": True}, "messages": [{"role": "system", "content": a.SYSTEM}, {"role": "user", "content": prompt}], **extra})
        if r.status_code != 200: err = f"HTTP {r.status_code} {r.text[:200]}"
        else:
            for l in r.iter_lines():
                if time.time() - t > 400: err = "stopped at 400s"; break
                if not l.startswith(b"data: ") or l == b"data: [DONE]": continue
                j = json.loads(l[6:]); usage = j.get("usage") or usage
                if j.get("error"): err = str(j["error"])[:200]; break
                d = ((j.get("choices") or [{}])[0].get("delta") or {})
                if d.get("reasoning"): think = think or time.time() - t; r_len += len(d["reasoning"])
                if d.get("content"): first = first or time.time() - t; txt += d["content"]
    except Exception as e: err = f"{type(e).__name__} {str(e)[:120]}"
    good = None
    try: res = o._json(txt); good = a.good_answer(res)
    except Exception as e: res = None; good = f"no json: {e}"
    f = lambda x: None if x is None else round(x)
    print(f"[{tag}] {m} total {time.time()-t:.0f}s, thinking from {f(think)}s ({r_len} chars), answer from {f(first)}s ({len(txt)} chars), good={good}, err={err}, tokens={ {k:(usage or {}).get(k) for k in ('prompt_tokens','completion_tokens')} }", flush=True)
    if good is True:
        a.check_strategies(res.get("indices"), ss); rem = []; res = a.scrub(res, a.allowed_numbers(inp), rem, a.TEXT_KEYS)
        print(f"[{tag}] plans {len(res.get('plans') or [])}, dropped {len(rem)}; " + json.dumps({s: {k: x.get(k) for k in ("view", "confidence", "strategy", "strategy_when", "strategy_why", "strategy_note")} for s, x in res["indices"].items()}, ensure_ascii=False), flush=True)
off, low = {"reasoning": {"enabled": False}}, {"reasoning": {"effort": "low"}}
full = p + "\n\nAnswer with the JSON object only."
V, L, N = "nvidia/nemotron-3.5-super-vl:free", "nvidia/nemotron-3.5-lightning:free", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
jobs = [("tiny", V, "Reply with {\"a\":1}", off), ("full-off", V, full, off), ("full-low", V, full, low), ("tiny", L, "Reply with {\"a\":1}", off), ("full-off", L, full, off), ("full-low", L, full, low), ("full-off", N, full, off)]
T = [threading.Thread(target=go, args=j, daemon=True) for j in jobs]
for x in T: x.start(); time.sleep(4)
for x in T: x.join(430)
