import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
from common import *
WIVM = {"NIFTY": 0.99, "SENSEX": 1.22}          # weekly ATM IV / India VIX (live snapshots, 23 Nov - 7 Dec)
WSLIP = 0.0025
V15 = load("VIX", "15m"); VD = pd.read_csv("/home/claude/bt3/data/VIX_1d.csv", parse_dates=["ts"]); VD["day"] = VD.ts.dt.date; VD = VD.set_index("day").close
def weekly_exp(sym, d):
    wd = 1 if sym == "NIFTY" else 3
    e = d + timedelta(days=1)
    while e.weekday() != wd: e += timedelta(days=1)
    return e
def days(sym):
    b = load(sym, "15m"); b["vix"] = V15.close.reindex(b.index).ffill()
    b["snap"] = b.index + pd.Timedelta(minutes=15)          # bar close = snapshot time
    dl = load(sym, "1d") if sym != "MIDCPNIFTY" else None
    cl = pd.read_csv(f"/home/claude/bt3/data/{sym}_1d.csv", parse_dates=["ts"]); cl["day"] = cl.ts.dt.date; cl = cl.set_index("day").close
    rv10 = (np.log(cl).diff().rolling(10).std() * math.sqrt(252) * 100).shift(1)
    vchg = (VD.pct_change().abs().rolling(20).mean()).shift(1)
    vr = VD.rolling(252, min_periods=120); vrank = ((VD - vr.min()) / (vr.max() - vr.min()) * 100).shift(1)
    out = {}
    for d, g in b.groupby("day"):
        out[d] = dict(bars=g, rv10=rv10.get(d), vavg=vchg.get(d), vprev=VD.shift(1).get(d), vrank=vrank.get(d))
    return out
IV_DRIFT = 0.055      # weekly ATM IV falls ~5.5% through the day beyond VIX moves (live snapshots, 23 Nov - 7 Dec)
def wiv(sym, vix, ts):
    frac = min(max(((ts.hour * 60 + ts.minute) - 555) / 375, 0), 1)
    return vix * WIVM[sym] / 100 * (1 - IV_DRIFT * frac)
def val(legs, F, ts, exp, v):
    T = T_years(ts, exp)
    return sum(s * black(F, K, T, v, ty) for s, ty, K in legs)     # s=+1 long, -1 short (per unit)
