import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from intra_bt import *
f = lambda x: pd.Series(dict(n=len(x), win=round((x.net > 0).mean() * 100), net=round(x.net.sum()), avg=round(x.net.mean()), worst=round(x.net.min()), best=round(x.net.max())))
def go(**kw):
    R = pd.DataFrame([r for s in DAYS for d, D in DAYS[s].items() for r in run_day(s, d, D, **kw)]); R["mon"] = pd.to_datetime(R.day).dt.strftime("%b"); return R
pd.set_option("display.width", 220)
print("short premium: VIX-spike exit m=1.5, band k=1.0, 30% stop; box breakout before entry = skip")
for be in (True, False):
    for mode in ("strangle", "straddle", "ironfly", "auto"):
        R = go(k=1.0, m=1.5, stopx=0.3, mode=mode, flip_on=True, direct=None, box_on=False, box_entry=be)
        print(f"box-entry-filter={be} {mode:9s}", f(R).to_dict(), "| by month", R.groupby("mon").net.sum().round().to_dict(), "| by idx", R.groupby("sym").net.sum().round().to_dict())
R = go(k=1.0, m=1.5, stopx=0.3, mode="strangle", flip_on=True, direct=None, box_on=False, box_entry=True)
print("\nstrangle by premium bucket:\n", R.groupby("bucket").apply(f).to_string()); print("by exit:\n", R.groupby(R.why.str.split(":").str[0]).apply(f).to_string())
print("by dte:\n", R.groupby("dte").apply(f).to_string())
R2 = go(k=1.0, m=1.5, stopx=0.3, mode="straddle", flip_on=True, direct=None, box_on=False, box_entry=True)
print("\nstraddle by bucket:\n", R2.groupby("bucket").apply(f).to_string())
