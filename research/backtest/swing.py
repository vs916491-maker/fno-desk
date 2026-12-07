import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from common import *
import itertools
VIXH = load("VIX"); VIXD = pd.read_csv("/home/claude/bt3/data/VIX_1d.csv", parse_dates=["ts"]); VIXD["day"] = VIXD.ts.dt.date
VIXD = VIXD.set_index("day").close
def prep(sym):
    h = load(sym)
    h["vix"] = VIXH.close.reindex(h.index).ffill()
    dly = h.groupby("day").agg(hi=("high", "max"), lo=("low", "min"), cl=("close", "last"))
    dly["adr"] = (dly.hi - dly.lo).rolling(20).mean().shift(1)
    r = np.log(dly.cl).diff()
    dly["rv10"] = r.rolling(10).std().shift(1) * math.sqrt(252) * 100
    vr = VIXD.rolling(252, min_periods=120)
    vrank = ((VIXD - vr.min()) / (vr.max() - vr.min()) * 100).shift(1)
    dly["vrank"] = vrank.reindex(dly.index).ffill()
    dly["vix_prev"] = VIXD.shift(1).reindex(dly.index).ffill()
    h = h.join(dly[["adr", "rv10", "vrank", "vix_prev"]], on="day")
    h["sess"] = h.day.map({d: i for i, d in enumerate(sorted(h.day.unique()))})
    return h.dropna(subset=["adr", "vix"])
def scan(sym, h, N, r, drift, hold, rr_min, big_mode="mid"):
    H = h.reset_index(); out = []; i = N; busy_until = -1
    o, hi, lo, cl = H.open.values, H.high.values, H.low.values, H.close.values
    while i < len(H) - 1:
        if i <= busy_until: i += 1; continue
        w = slice(i - N, i); bh, bl = hi[w].max(), lo[w].min(); ht = bh - bl; adr = H.adr[i]
        side = 0
        if ht <= r * adr and (not drift or abs(cl[i - 1] - cl[i - N]) <= 0.5 * ht):
            rng = hi[i] - lo[i]; body = abs(cl[i] - o[i])
            if rng > 0 and body >= 0.5 * rng:
                if cl[i] > bh and cl[i] > o[i]: side = 1
                elif cl[i] < bl and cl[i] < o[i]: side = -1
        if not side: i += 1; continue
        e_i = i + 1; entry = o[e_i]
        if side > 0:
            stop = lo[i] * 0.999 if (hi[i] - lo[i]) <= adr else (hi[i] + lo[i]) / 2
            tgt = bh + ht
        else:
            stop = hi[i] * 1.001 if (hi[i] - lo[i]) <= adr else (hi[i] + lo[i]) / 2
            tgt = bl - ht
        risk = (entry - stop) * side
        if risk <= 0 or (tgt - entry) * side < rr_min * risk: i += 1; continue
        last_sess = H.sess[e_i] + hold - 1
        res = None
        for j in range(e_i, len(H)):
            if H.sess[j] > last_sess: j -= 1; res = ("time", cl[j], j); break
            if j > e_i and (o[j] - stop) * side <= 0: res = ("stop", o[j], j); break
            if (lo[j] - stop if side > 0 else stop - hi[j]) <= 0: res = ("stop", stop, j); break
            if j > e_i and (o[j] - tgt) * side >= 0: res = ("target", o[j], j); break
            if (hi[j] - tgt if side > 0 else tgt - lo[j]) >= 0: res = ("target", tgt, j); break
        if res is None: res = ("open", cl[-1], len(H) - 1)
        out.append(dict(sym=sym, i=i, e_i=e_i, x_i=res[2], ts=H.ts[e_i], side=side, entry=entry, stop=stop, tgt=tgt, risk=risk,
                        exit=res[1], why=res[0], R=(res[1] - entry) * side / risk, ht_adr=ht / adr, vrank=H.vrank[e_i],
                        ivrv=H.vix[e_i] * IVM[sym] / H.rv10[e_i] if H.rv10[e_i] else np.nan))
        busy_until = res[2]; i = res[2] + 1
    return pd.DataFrame(out)
if __name__ == "__main__":
    HS = {s: prep(s) for s in LOT}
    import pickle; pickle.dump(HS, open("/home/claude/bt3/hs.pkl", "wb"))
    rows = []
    for N, r, drift, hold, rr in itertools.product([10, 14, 20], [1.0, 1.5, 2.0], [True, False], [3, 5], [0.0, 1.2]):
        X = pd.concat([scan(s, HS[s], N, r, drift, hold, rr) for s in LOT])
        X = X[X.why != "open"]
        X["yr"] = X.ts.dt.year
        by = X.groupby("yr").R.mean().round(2).to_dict()
        rows.append(dict(N=N, r=r, drift=drift, hold=hold, rr=rr, n=len(X), win=round((X.R > 0).mean() * 100), avgR=round(X.R.mean(), 3),
                         y24=by.get(2024), y25=by.get(2025), y26=by.get(2026), idx_pos=int((X.groupby("sym").R.mean() > 0).sum())))
    T = pd.DataFrame(rows).sort_values("avgR", ascending=False)
    pd.set_option("display.width", 220)
    print(T.head(20).to_string()); print("...", T.tail(5).to_string())
    print("settings positive:", (T.avgR > 0).mean().round(2), "| median avgR", T.avgR.median())
    T.to_pickle("/home/claude/bt3/swing_grid.pkl")
