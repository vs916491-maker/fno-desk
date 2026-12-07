import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from intra import *
# model vs actual: 2-OTM strangle, entry at 09:45 snapshot, exit 15:15, NIFTY/SENSEX 27 Nov - 7 Dec (actual from chain replay)
act = pd.read_pickle("/home/claude/bt2/data/strg.pkl"); act = act[(act.px == "LTP") & (act.n == 2) & (act.exit == "hold") & act.sym.isin(["NIFTY", "SENSEX"])]
for sym in ["NIFTY", "SENSEX"]:
    D = days(sym)
    for r in act[act.sym == sym].itertuples():
        d = date.fromisoformat(r.day); g = D[d]["bars"].set_index("snap")
        exp = weekly_exp(sym, d)
        t0, t1 = pd.Timestamp(f"{d} 09:45"), pd.Timestamp(f"{d} 15:15")
        s0, s1 = g.close.asof(t0), g.close.asof(t1); v0, v1 = wiv(sym, g.vix.asof(t0), t0), wiv(sym, g.vix.asof(t1), t1)
        st = STEP[sym]; atm = round(s0 / st) * st; legs = [(-1, "CE", atm + 2 * st), (-1, "PE", atm - 2 * st)]
        m = -(val(legs, s1, t1, exp, v1) - val(legs, s0, t0, exp, v0)) * -1
        pnl_model = (val(legs, s1, t1, exp, v1) - val(legs, s0, t0, exp, v0)) * LOT[sym]
        print(sym, r.day, "dte", (exp - d).days, f"actual gross {r.gross:+.0f}  model {pnl_model:+.0f}  credit act {r.credit:.0f} model {-val(legs, s0, t0, exp, v0) * LOT[sym]:.0f}")

