import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from intra_bt import *
f = lambda x: pd.Series(dict(n=len(x), win=round((x.net > 0).mean() * 100), net=round(x.net.sum()), avg=round(x.net.mean()), worst=round(x.net.min()), best=round(x.net.max())))
rows = []
for k in (0.5, 0.75, 1.0, 1.25, 9):
    for m in (1.0, 1.5, 2.0, 99):
        for mode in ("strangle", "straddle", "ironfly", "auto"):
            for stopx in (0.3, 0.5, None):
                R = pd.DataFrame([r for s in DAYS for d, D in DAYS[s].items() for r in run_day(s, d, D, k, m, stopx, mode, True, direct=None, box_on=False)])
                rows.append(dict(k=k, m=m, mode=mode, stop=stopx, **f(R).to_dict(), flips=int(R.why.str.startswith("flip").sum())))
G = pd.DataFrame(rows); G.to_pickle("/home/claude/bt3/intra_g3.pkl")
pd.set_option("display.width", 200)
for mode in ("strangle", "straddle", "ironfly", "auto"):
    x = G[G["mode"] == mode]
    print(mode); print(x.pivot_table(index=["k"], columns=["stop", "m"], values="net", dropna=False).round(-2).to_string()); print()
print(G.sort_values("net", ascending=False).head(12).to_string())
