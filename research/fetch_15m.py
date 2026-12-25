"""Research only: 15m + 60m stock candles (Yahoo) and 15-minute futures candles with OI (Upstox public historical candles)."""
import gzip, io, json, sys, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import pandas as pd, requests
from desk.sources import NSE, yahoo_chart
START, END = "2026-11-16", "2026-12-24"
S = requests.Session(); S.headers.update({"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
ins = json.loads(gzip.decompress(S.get("https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz", timeout=60).content))
fut = [x for x in ins if x.get("segment") == "NSE_FO" and x.get("instrument_type") == "FUT"]
print("futures instruments", len(fut), fut[0])
def und(x): return x.get("underlying_symbol") or x.get("asset_symbol") or x["trading_symbol"].split(" ")[0]
IDX = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}
fut = [x for x in fut if und(x) not in IDX or und(x) == "NIFTY"]
log = []
def one(x):
    k = quote(x["instrument_key"], safe="")
    urls = [f"https://api.upstox.com/v3/historical-candle/{k}/minutes/15/{b}/{a}" for a, b in ((START, "2026-12-05"), ("2026-12-06", END))]
    rows = []
    for u in urls:
        for t in range(4):
            r = S.get(u, timeout=30)
            if r.status_code == 200: rows += r.json()["data"]["candles"]; break
            if r.status_code in (429, 500, 502, 503): time.sleep(3 * (t + 1)); continue
            log.append((x["trading_symbol"], r.status_code, r.text[:160])); break
        time.sleep(.15)
    return [(und(x), pd.Timestamp(x["expiry"], unit="ms").date() if isinstance(x["expiry"], (int, float)) else x["expiry"], c[0][:16], c[4], c[5], c[6]) for c in rows]
probe = one(fut[0]); print("probe", len(probe), probe[:2], log[:2])
if probe:
    with ThreadPoolExecutor(3) as p: res = [r for l in p.map(one, fut) for r in l]
    d = pd.DataFrame(res, columns="sym expiry t close vol oi".split()); print("fut rows", len(d), d.sym.nunique(), d.t.min(), d.t.max())
    d.to_csv("research/fut_oi_15m.csv.gz", index=False)
print("errors", len(log), log[:5])
syms = sorted({und(x) for x in fut} - IDX)
def y(a):
    s, iv, rg = a
    for _ in range(3):
        df = yahoo_chart(s + ".NS", iv, rg)
        if len(df): return df.assign(sym=s)
        time.sleep(2)
for iv, rg in (("15m", "60d"), ("60m", "6mo")):
    with ThreadPoolExecutor(6) as p: r = [x for x in p.map(y, [(s, iv, rg) for s in syms]) if x is not None]
    a = pd.concat(r).round(2); a.index.name = "t"; a.to_csv(f"research/stocks_{iv}.csv.gz"); print(iv, len(a), a.sym.nunique(), a.index.min(), a.index.max(), set(syms) - set(a.sym))
yahoo_chart("^NSEI", "1d", "1y").to_csv("research/nifty_1d.csv")
