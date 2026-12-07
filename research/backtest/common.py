import sys, math, calendar
from datetime import date, timedelta
sys.path.insert(0, "..")
import numpy as np, pandas as pd
from scipy.stats import norm
from desk.costs import _leg_cost
LOT = {"NIFTY": 65, "SENSEX": 20, "BANKNIFTY": 30, "FINNIFTY": 60, "MIDCPNIFTY": 120}
STEP = {"NIFTY": 50, "SENSEX": 100, "BANKNIFTY": 100, "FINNIFTY": 50, "MIDCPNIFTY": 25}
IVM = {"NIFTY": 1.0, "SENSEX": 1.0, "BANKNIFTY": 1.05, "FINNIFTY": 1.14, "MIDCPNIFTY": 1.16}   # monthly ATM IV / India VIX
SLIP = {"NIFTY": .005, "SENSEX": .005, "BANKNIFTY": .005, "FINNIFTY": .01, "MIDCPNIFTY": .01}
def load(name, iv="60m"):
    d = pd.read_csv(f"/home/claude/bt3/data/{name}_{iv}.csv", parse_dates=["ts"]).set_index("ts")
    d = d[(d.index.strftime("%H:%M") <= "15:15") & (d.index.strftime("%H:%M") >= "09:15")]
    d["day"] = d.index.date
    return d
def black(F, K, T, v, ty):
    T = max(T, 1e-5); v = max(v, 0.01)
    d1 = (math.log(F / K) + v * v * T / 2) / (v * math.sqrt(T)); d2 = d1 - v * math.sqrt(T)
    return F * norm.cdf(d1) - K * norm.cdf(d2) if ty == "CE" else K * norm.cdf(-d2) - F * norm.cdf(-d1)
def bdelta(F, K, T, v, ty):
    T = max(T, 1e-5); v = max(v, 0.01)
    d1 = (math.log(F / K) + v * v * T / 2) / (v * math.sqrt(T))
    return norm.cdf(d1) if ty == "CE" else norm.cdf(d1) - 1
def last_wd(y, m, wd):
    d = date(y, m, calendar.monthrange(y, m)[1])
    while d.weekday() != wd: d -= timedelta(days=1)
    return d
def monthly_expiry(sym, d, min_days=7):
    """Approximate monthly expiry: NSE last Thursday until Aug 2025, last Tuesday from Sep 2025; SENSEX last Thursday."""
    y, m = d.year, d.month
    for _ in range(3):
        wd = 3 if (sym == "SENSEX" or (y, m) < (2025, 9)) else 1
        e = last_wd(y, m, wd)
        if (e - d).days >= min_days: return e
        m += 1
        if m > 12: y, m = y + 1, 1
    return e
def T_years(ts, exp):
    return max((pd.Timestamp(exp) + pd.Timedelta(hours=15, minutes=30) - ts).total_seconds() / 86400 / 365, 1e-5)
def strike_for_delta(F, T, v, ty, target, step):
    k0 = round(F / step) * step
    best = None
    for i in range(-60, 61):
        k = k0 + i * step
        if k <= 0: continue
        dd = abs(bdelta(F, k, T, v, ty))
        if best is None or abs(dd - target) < abs(best[1] - target): best = (k, dd)
    return best[0]
def opt_cost(sym, legs, lot):
    """legs: (action, typ, entry, exit) per unit; option charges + slippage both sides."""
    c = 0.0
    for a, ty, e, x in legs:
        if ty == "FUT":
            c += _leg_cost(a, True, lot, e, x) + 2 * e * 0.0001 * lot
        else:
            c += _leg_cost(a, False, lot, e, x) + (max(e * SLIP[sym], .5) + max(x * SLIP[sym], .5)) * lot
    return c
