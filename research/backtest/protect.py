import sys, pickle; sys.path.insert(0, "/home/claude/bt3/code")
from common import *
from swing import scan
HS = pickle.load(open("/home/claude/bt3/hs.pkl", "rb"))
def walk(H, t, rule):
    o, hi, lo, cl, ss = H.open.values, H.high.values, H.low.values, H.close.values, H.sess.values
    s, e, R1, tgt = t.side, t.entry, t.risk, t.tgt
    stop = t.stop; last = ss[t.e_i] + 2; best = 0.0; half = None   # half = R booked on 50% at +1R
    for j in range(t.e_i, len(H)):
        if ss[j] > last: return fin(cl[j-1], e, s, R1, half)
        if j > t.e_i and (o[j] - stop) * s <= 0: return fin(o[j], e, s, R1, half)
        if (lo[j] - stop if s > 0 else stop - hi[j]) <= 0: return fin(stop, e, s, R1, half)
        if j > t.e_i and (o[j] - tgt) * s >= 0: return fin(o[j], e, s, R1, half)
        if (hi[j] - tgt if s > 0 else tgt - lo[j]) >= 0: return fin(tgt, e, s, R1, half)
        fav = ((hi[j] if s > 0 else lo[j]) - e) * s / R1; best = max(best, fav)
        if rule == "partial" and half is None and best >= 1: half = 1.0
        # update the stop after the candle closes (no look-ahead)
        lock = None
        if rule == "be1" and best >= 1: lock = 0
        if rule == "be05" and best >= 0.5: lock = 0
        if rule == "lock05" and best >= 1: lock = 0.5
        if rule == "partial" and best >= 1: lock = 0
        if rule == "chand" and best >= 1: lock = best - 1.0
        if rule == "step":                       # +1R -> breakeven, +1.5R -> lock 0.5R, +2R -> lock 1R
            lock = 0 if best >= 1 else None
            if best >= 1.5: lock = 0.5
            if best >= 2: lock = 1.0
        if rule == "candle" and best >= 1:       # trail behind the last completed hourly candle
            ns = lo[j] if s > 0 else hi[j]
            if (ns - stop) * s > 0: stop = ns
        if rule == "eod" and j + 1 < len(H) and ss[j + 1] != ss[j] and (cl[j] - e) * s >= 0.5 * R1: lock = 0
        if lock is not None:
            ns = e + s * lock * R1
            if (ns - stop) * s > 0: stop = ns
    return None
def fin(px, e, s, R1, half):
    r = (px - e) * s / R1
    return r if half is None else 0.5 * half + 0.5 * r
rows = []
for sym in LOT:
    H = HS[sym].reset_index(); X = scan(sym, HS[sym], 20, 2.0, True, 3, 1.2); X = X[X.why != "open"]
    for t in X.itertuples():
        for rule in ["base", "be05", "be1", "lock05", "step", "chand", "candle", "partial", "eod"]:
            r = walk(H, t, rule)
            if r is None: continue
            rows.append(dict(sym=sym, ts=t.ts, rule=rule, R=r, inr=r * t.risk * LOT[sym] - 2 * 60))
P = pd.DataFrame(rows); P["yr"] = P.ts.dt.year
f = lambda x: pd.Series(dict(n=len(x), win=round((x.inr > 0).mean() * 100), avgR=round(x.R.mean(), 3), avg_inr=round(x.inr.mean()),
    pf=round(x.inr[x.inr > 0].sum() / -x.inr[x.inr < 0].sum(), 2), y24=round(x[x.yr == 2024].inr.mean()), y25=round(x[x.yr == 2025].inr.mean()), y26=round(x[x.yr == 2026].inr.mean())))
print(P.groupby("rule", sort=False).apply(f).to_string())
