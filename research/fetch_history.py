"""Download index + India VIX history from Yahoo for offline backtests (research only, 7 Dec 2026).

Writes research/data/<NAME>_<interval>.csv. Yahoo limits: 60m about 730 days, 15m / 5m 60 days.
Run by .github/workflows/research-fetch.yml on the research-data branch; nothing here touches the live desk.
"""
import time
from pathlib import Path

import pandas as pd
import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
OUT = Path(__file__).parent / "data"
SYMS = {
    "NIFTY": ["^NSEI"], "BANKNIFTY": ["^NSEBANK"], "SENSEX": ["^BSESN"],
    "FINNIFTY": ["NIFTY_FIN_SERVICE.NS", "^CNXFIN"], "MIDCPNIFTY": ["NIFTY_MID_SELECT.NS", "^NSEMDCP50"],
    "VIX": ["^INDIAVIX"],
}
JOBS = [("60m", "730d"), ("15m", "60d"), ("5m", "60d"), ("1d", "10y")]


def chart(sym, interval, rng):
    for host in ("query1", "query2"):
        try:
            r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym)}",
                             params={"interval": interval, "range": rng, "includePrePost": "false"},
                             headers={"User-Agent": UA}, timeout=30)
            res = r.json()["chart"]["result"][0]
            if not res.get("timestamp"):
                continue
            q = res["indicators"]["quote"][0]
            idx = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert("Asia/Kolkata").tz_localize(None)
            df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"],
                               "volume": q.get("volume")}, index=idx).dropna(subset=["close"])
            return df[~df.index.duplicated(keep="last")]
        except Exception as exc:  # noqa: BLE001
            print("  fail", host, sym, interval, exc)
    return pd.DataFrame()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, cands in SYMS.items():
        for interval, rng in JOBS:
            got = False
            for sym in cands:
                df = chart(sym, interval, rng)
                time.sleep(1)
                if len(df):
                    df.index.name = "ts"
                    df.to_csv(OUT / f"{name}_{interval}.csv")
                    print(f"{name} {interval}: {sym} rows {len(df)} {df.index.min()} .. {df.index.max()}")
                    got = True
                    break
            if not got:
                print(f"{name} {interval}: NO DATA from {cands}")


if __name__ == "__main__":
    main()
