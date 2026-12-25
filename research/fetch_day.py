"""Research only: daily futures candles with end-of-day OI (Upstox public historical candles)."""
import gzip, json, time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import pandas as pd, requests
S = requests.Session(); S.headers.update({"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
ins = json.loads(gzip.decompress(S.get("https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz", timeout=60).content))
fut = [x for x in ins if x.get("segment") == "NSE_FO" and x.get("instrument_type") == "FUT"]
bad = []
def one(x):
    k = quote(x["instrument_key"], safe="")
    for t in range(4):
        r = S.get(f"https://api.upstox.com/v3/historical-candle/{k}/days/1/2026-12-24/2026-11-02", timeout=30)
        if r.status_code == 200:
            time.sleep(.1); return [(x["underlying_symbol"], pd.Timestamp(x["expiry"], unit="ms").date(), x["lot_size"], c[0][:10], c[4], c[6]) for c in r.json()["data"]["candles"]]
        time.sleep(3 * (t + 1))
    bad.append((x["trading_symbol"], r.status_code)); return []
with ThreadPoolExecutor(3) as p: d = pd.DataFrame([r for l in p.map(one, fut) for r in l], columns="sym expiry lot day close oi".split())
d.to_csv("research/fut_oi_day.csv.gz", index=False); print(len(d), d.sym.nunique(), bad[:5])
