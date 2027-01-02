"""Macro View backtest: do daily breakouts that agree with an active macro theme beat the same breakouts without one?"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
sys.path.insert(0, ".")
from desk import config as C, macro_data, macro_map, macro_rules as R
from desk.sources import NSE

drv, problems, notes = macro_data.drivers("10y")
print("PROBLEMS", problems, notes)
for k, s in drv.items():
    print(f"DRV {k:9} n={len(s):5} {str(s.index[0])[:10]} -> {str(s.index[-1])[:10]} last={s.iloc[-1]:.3f}")
st = R.states(drv)
for k, d in st.items():
    r = d.iloc[-1]; sh = d.stage.value_counts(normalize=True).round(2).to_dict()
    print(f"STATE {k:9} dir={r.dir:+d} {r.stage} age={r.age} start={str(r.start)[:10]} z={r.z:.2f} | {sh} themes={(d.start.dropna().nunique())}")
try:
    fno = set(NSE().fno_lots()); print("FNO", len(fno))
except Exception as e:
    fno = None; print("FNO failed", e)
allm = {s for rows in macro_map.MAP.values() for r in rows for s in r[2].split()}
print("NOT IN FNO", sorted(allm - fno) if fno else "?")
links, _ = macro_map.links(fno or allm)
syms = sorted({s for m in links.values() for s in m})
with ThreadPoolExecutor(8) as ex:
    px = dict(zip(syms, ex.map(lambda s: macro_data.daily(s + ".NS", "10y"), syms)))
print("NO PRICES", [s for s in syms if len(px[s]) < 200])
rows = []
for s in syms:
    if len(px[s]) < 200: continue
    x = R.prep(px[s])
    V = {}
    for k, m in links.items():
        if s in m and k in st:
            d = st[k].copy(); d.index = d.index + pd.Timedelta(days=1 if k not in ("enso", "war") else 7)   # known only later
            a = d.reindex(x.index, method="ffill")
            V[k] = (a, m[s])
    for side, sg in (("Long", 1), ("Short", -1)):
        edge = x.High.rolling(C.MV_BASE_MIN).max().shift() if sg > 0 else x.Low.rolling(C.MV_BASE_MIN).min().shift()
        cand = np.where((x.Close - edge) * sg > 0)[0]
        free = 0
        for i in cand:
            if i < 200 or i < free: continue
            b = R.breakout(x, i, side)
            if not b: continue
            w = R.walk(x, i, side, b["stop"])
            if not w or not w.get("done"): continue
            free = i + 10
            if w["result"] in ("void", "unclear"): continue
            votes, act = [], []
            for k, (a, (sgn, wt, _)) in V.items():
                q = a.iloc[i]
                if q.stage in R.ACTIVE and q.dir:
                    votes.append((int(q.dir) * sgn, wt)); act.append((k, int(q.dir) * sgn, q.stage))
            n, mixed = R.net_side(votes)
            g = "none" if not votes else "mixed" if n == 0 else "with" if n == sg else "against"
            rows.append({"s": s, "day": str(x.index[i])[:10], "side": side, "g": g, "net": w["net_pct"], "r": w["r"], "res": w["result"],
                         "drv": [k for k, z, _ in act if z == sg], "early": any(t == "Early" and z == sg for _, z, t in act),
                         "w": sum(wt for z, wt in votes if z == sg)})
t = pd.DataFrame(rows); t["yr"] = t.day.str[:4]
def line(name, q):
    if len(q) < 5: return f"{name:38} n={len(q)}"
    d = q.groupby("day").net.mean(); rng = np.random.default_rng(1)
    bs = [q.net.values[np.isin(q.day.values, c)].mean() for c in []]
    days = q.groupby("day").net.agg(["sum", "count"]).values
    b = [(lambda z: z[:, 0].sum() / z[:, 1].sum())(days[rng.integers(0, len(days), len(days))]) for _ in range(1000)]
    return f"{name:38} n={len(q):5} win={100*(q.net>0).mean():4.0f}% net={q.net.mean():+.2f}% R={q.r.mean():+.3f} 90%=[{np.quantile(b,.05):+.2f},{np.quantile(b,.95):+.2f}]"
half = "2022-06-30"
print("TRADES", len(t), t.day.min(), t.day.max())
for per, q in (("ALL", t), ("A to mid-2022", t[t.day <= half]), ("B after", t[t.day > half])):
    print("==", per)
    for sd in ("Long", "Short"):
        for g in ("with", "against", "mixed", "none"):
            print(line(f"{sd} {g}", q[(q.side == sd) & (q.g == g)]))
print("== with, early vs running / strength")
W = t[t.g == "with"]
for sd in ("Long", "Short"):
    z = W[W.side == sd]
    print(line(f"{sd} early", z[z.early])); print(line(f"{sd} running only", z[~z.early]))
    print(line(f"{sd} strength>=3", z[z.w >= 3])); print(line(f"{sd} strength<3", z[z.w < 3]))
print("== by driver (with)")
for k in macro_map.DRIVERS:
    for sd in ("Long", "Short"):
        z = W[(W.side == sd) & W.drv.apply(lambda a: k in a)]
        if len(z): print(line(f"{k} {sd}", z), "| A", round(z[z.day <= half].net.mean(), 2), "B", round(z[z.day > half].net.mean(), 2))
