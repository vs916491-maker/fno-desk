import sys, pickle; sys.path.insert(0, __import__("os").path.dirname(__file__))
from common import *
from swing import scan
HS = pickle.load(open("/home/claude/bt3/hs.pkl", "rb"))
def ivat(sym, row): return row.vix * IVM[sym] / 100
def walk_opt(H, t, legs, sym, exp, stop, side, last_j, tgt_mult=None, tp_credit=None, fut_tgt=None):
    """legs: list of (sign +1 long/-1 short, typ, K, qty). Exit on spot stop, value target, futures target, or time."""
    e = t.e_i; r0 = H.iloc[e]; F0 = r0.open; v0 = H.vix.iloc[t.i] * IVM[sym] / 100
    p0 = [black(F0, K, T_years(r0.ts, exp), v0, ty) for _, ty, K, _ in legs]
    net0 = sum(s * p * q for (s, _, _, q), p in zip(legs, p0))
    out = None
    for j in range(e, last_j + 1):
        r = H.iloc[j]; T = T_years(r.ts + pd.Timedelta(minutes=59), exp); v = r.vix * IVM[sym] / 100
        if (r.low - stop if side > 0 else stop - r.high) <= 0:
            Fx = min(r.open, stop) if side > 0 else max(r.open, stop)
            out = ("stop", Fx, T, v); break
        if fut_tgt is not None and (r.high - fut_tgt if side > 0 else fut_tgt - r.low) >= 0:
            out = ("target", fut_tgt, T, v); break
        best = r.high if side > 0 else r.low
        val = sum(s * black(best, K, T, v, ty) * q for s, ty, K, q in legs)
        if tgt_mult and net0 > 0 and val >= tgt_mult * net0:
            out = ("x2", best, T, v); break
        if tp_credit and net0 < 0:
            valc = sum(s * black(r.close, K, T, v, ty) * q for s, ty, K, q in legs)
            if valc - net0 >= tp_credit * (-net0): out = ("tp", r.close, T, v); break
    if out is None:
        r = H.iloc[last_j]; out = ("time", r.close, T_years(r.ts + pd.Timedelta(minutes=59), exp), r.vix * IVM[sym] / 100)
    why, Fx, T, v = out
    px = [black(Fx, K, T, v, ty) for _, ty, K, _ in legs]
    if why == "x2":                       # exit at exactly 2x the premium paid
        px = [p * (tgt_mult * net0 / max(sum(s * pp * q for (s, _, _, q), pp in zip(legs, px)), 1e-9)) for p in px]
    pnl = sum(s * (x - p) * q for (s, _, _, q), p, x in zip(legs, p0, px))
    return why, pnl, list(zip([("BUY" if s > 0 else "SELL") for s, _, _, _ in legs], [ty for _, ty, _, _ in legs], p0, px)), net0
def evaluate(sym, N, r, drift, hold, rr):
    H = HS[sym].reset_index(); X = scan(sym, HS[sym], N, r, drift, hold, rr); X = X[X.why != "open"]
    lot, step = LOT[sym], STEP[sym]; rows = []
    for t in X.itertuples():
        r0 = H.iloc[t.e_i]; d = r0.ts.date(); exp = monthly_expiry(sym, d)
        F0 = r0.open; v0 = H.vix.iloc[t.i] * IVM[sym] / 100; T0 = T_years(r0.ts, exp)
        last_j = t.x_i if t.why == "time" else H.index[(H.sess >= H.sess[t.e_i]) & (H.sess <= H.sess[t.e_i] + hold - 1)].max()
        side = t.side; ty, oty = ("CE", "PE") if side > 0 else ("PE", "CE")
        base = dict(sym=sym, ts=r0.ts, side=side, R=t.R, vrank=t.vrank, ivrv=t.ivrv, vix=H.vix.iloc[t.i])
        # 1 futures only (spot path from the scan)
        fut = (t.exit - t.entry) * side * lot
        rows.append(dict(base, strat="futures", why=t.why, net=fut - opt_cost(sym, [("BUY", "FUT", t.entry, t.exit)], lot)))
        # 2 futures + 0.30 delta OTM hedge (exits on the futures rules)
        kh = strike_for_delta(F0, T0, v0, oty, 0.30, step)
        why, pnl, lg, _ = walk_opt(H, t, [(1, oty, kh, 1)], sym, exp, t.stop, side, t.x_i, fut_tgt=t.tgt)
        rows.append(dict(base, strat="fut+hedge", why=t.why, net=fut + pnl * lot - opt_cost(sym, [("BUY", "FUT", t.entry, t.exit)] + lg, lot)))
        # 3/4 option buying ATM and 2 strikes OTM: target 2x premium (or the futures target), stop on spot, time exit
        atm = round(F0 / step) * step
        for nm, K in (("buy ATM", atm), ("buy 2-OTM", atm + side * 2 * step)):
            why, pnl, lg, _ = walk_opt(H, t, [(1, ty, K, 1)], sym, exp, t.stop, side, last_j, tgt_mult=2.0, fut_tgt=t.tgt)
            rows.append(dict(base, strat=nm, why=why, net=pnl * lot - opt_cost(sym, lg, lot)))
        # 5 credit spread on the other side: sell 0.30 delta, buy 0.10 delta; take 50% of credit; spot stop; time
        ks, kw = strike_for_delta(F0, T0, v0, oty, 0.30, step), strike_for_delta(F0, T0, v0, oty, 0.10, step)
        why, pnl, lg, _ = walk_opt(H, t, [(-1, oty, ks, 1), (1, oty, kw, 1)], sym, exp, t.stop, side, last_j, tp_credit=0.5)
        rows.append(dict(base, strat="credit spread", why=why, net=pnl * lot - opt_cost(sym, lg, lot)))
        # 6 debit spread: buy ATM, sell 0.25 delta
        kd = strike_for_delta(F0, T0, v0, ty, 0.25, step)
        why, pnl, lg, _ = walk_opt(H, t, [(1, ty, atm, 1), (-1, ty, kd, 1)], sym, exp, t.stop, side, last_j, fut_tgt=t.tgt)
        rows.append(dict(base, strat="debit spread", why=why, net=pnl * lot - opt_cost(sym, lg, lot)))
    return pd.DataFrame(rows)
if __name__ == "__main__":
    pd.set_option("display.width", 230); pd.set_option("display.max_rows", 300)
    for cfg in [(20, 2.0, True, 3, 1.2), (20, 1.5, True, 3, 1.2), (14, 2.0, True, 3, 1.2), (20, 2.0, True, 5, 1.2)]:
        P = pd.concat([evaluate(s, *cfg) for s in LOT]); P["yr"] = P.ts.dt.year
        P["rich"] = (P.ivrv >= 1.25) | (P.vrank >= 70)
        P.to_pickle(f"/home/claude/bt3/px_{'_'.join(map(str, cfg))}.pkl")
        f = lambda x: pd.Series(dict(n=len(x), win=round((x.net > 0).mean() * 100), avg=round(x.net.mean()), total=round(x.net.sum()),
                                     pf=round(x.net[x.net > 0].sum() / max(1, -x.net[x.net < 0].sum()), 2),
                                     y24=round(x[x.yr == 2024].net.mean()), y25=round(x[x.yr == 2025].net.mean()), y26=round(x[x.yr == 2026].net.mean())))
        print("\n=== config N, r, drift, hold, rr =", cfg)
        print(P.groupby("strat").apply(f).to_string())
        print("-- by premium (rich = IV/RV >= 1.25 or VIX rank >= 70)"); print(P.groupby(["strat", "rich"]).apply(f)[["n", "win", "avg", "pf"]].unstack().to_string())
