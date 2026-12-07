import sys, pickle; sys.path.insert(0, __import__("os").path.dirname(__file__))
from common import *
from swing import scan
import swing_px as sp
HS = sp.HS
rows = []
for sym in LOT:
    H = HS[sym].reset_index(); X = scan(sym, HS[sym], 20, 2.0, True, 3, 1.2); X = X[X.why != "open"]
    for t in X.itertuples():
        r0 = H.iloc[t.e_i]; exp = monthly_expiry(sym, r0.ts.date()); F0 = r0.open; v0 = H.vix.iloc[t.i] * IVM[sym] / 100
        oty = "PE" if t.side > 0 else "CE"; fut = (t.exit - t.entry) * t.side * LOT[sym]
        for dlt in (0.10, 0.15, 0.20, 0.30, 0.40):
            kh = strike_for_delta(F0, T_years(r0.ts, exp), v0, oty, dlt, STEP[sym])
            why, pnl, lg, _ = sp.walk_opt(H, t, [(1, oty, kh, 1)], sym, exp, t.stop, t.side, t.x_i, fut_tgt=t.tgt)
            rows.append(dict(sym=sym, ts=r0.ts, d=dlt, net=fut + pnl * LOT[sym] - opt_cost(sym, [("BUY", "FUT", t.entry, t.exit)] + lg, LOT[sym]),
                             worst_gap=pnl))
P = pd.DataFrame(rows); P["yr"] = P.ts.dt.year
f = lambda x: pd.Series(dict(n=len(x), win=round((x.net > 0).mean() * 100), avg=round(x.net.mean()), pf=round(x.net[x.net > 0].sum() / -x.net[x.net < 0].sum(), 2),
                             worst=round(x.net.min()), y24=round(x[x.yr == 2024].net.mean()), y25=round(x[x.yr == 2025].net.mean()), y26=round(x[x.yr == 2026].net.mean())))
print(P.groupby("d").apply(f).to_string())
F = pd.read_pickle("/home/claude/bt3/px_20_2.0_True_3_1.2.pkl"); F = F[F.strat == "futures"]
print("futures only worst", round(F.net.min()), "| 5 worst:", sorted(F.net.round())[:5])
