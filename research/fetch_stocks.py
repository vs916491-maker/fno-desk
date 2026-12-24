"""Research only (24 Dec 2026): 2 years of Yahoo hourly candles of all F&O stocks + Nifty daily, for a backtest of the stock rules."""
from concurrent.futures import ThreadPoolExecutor
import time
import pandas as pd
from desk.sources import NSE, yahoo_chart
from desk.screener import INDEX_SYMBOLS

syms = sorted(s for s in NSE().fno_lots() if s not in INDEX_SYMBOLS)
def get(s):
    for k in range(3):
        d = yahoo_chart(f"{s}.NS", "60m", "2y")
        if not d.empty:
            return s, d
        time.sleep(2 + 3 * k)
    return s, d
with ThreadPoolExecutor(4) as ex:
    out = dict(ex.map(get, syms))
fr = []
for s, d in out.items():
    if not d.empty:
        d = d[["Open", "High", "Low", "Close", "Volume"]].astype("float32").round(2).copy()
        d.insert(0, "sym", s); fr.append(d)
a = pd.concat(fr); a.index.name = "t"
a.to_csv("research/stocks_60m.csv.gz", float_format="%.2f")
yahoo_chart("^NSEI", "1d", "5y").to_csv("research/nifty_1d.csv")
print(len(syms), "symbols,", len(fr), "with candles,", len(a), "rows", a.index.min(), a.index.max(), "missing", [s for s, d in out.items() if d.empty])
