import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from intra_bt import *
f = lambda x: pd.Series(dict(n=len(x), win=round((x.net > 0).mean() * 100), net=round(x.net.sum()), avg=round(x.net.mean()), worst=round(x.net.min()), best=round(x.net.max())))
def go(**kw):
    R = pd.DataFrame([r for s in DAYS for d, D in DAYS[s].items() for r in run_day(s, d, D, **kw)]); R["mon"] = pd.to_datetime(R.day).dt.strftime("%b"); return R
R = go(k=1.0, m=1.5, stopx=0.3, mode="strangle", flip_on=True, direct=None, box_on=False)
x = R[R.bucket == "rich"]
print("rich-only strangle by month", x.groupby("mon").apply(f).to_string(), "\nby idx", x.groupby("sym").apply(f).to_string())
print("\n--- directional trade after a flip (second trade of the day), by trigger and structure")
for k in (0.5, 0.75, 1.0):
    for box in (True, False):
        for how in ("buy ATM", "fut+hedge", "auto"):
            R = go(k=k, m=1.5, stopx=0.3, mode="strangle", flip_on=True, direct=how, box_on=box)
            d = R[R.leg.str.startswith("dir")]
            print(f"k={k} box={box} {how:9s}", f(d).to_dict(), "| by month", d.groupby("mon").net.sum().round().to_dict())
