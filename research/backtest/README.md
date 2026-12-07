# Index regime backtests (7 Dec 2026, research only)

Offline scripts behind project doc `claude/fno-desk-regime-backtest-2026-12-07.md`. Data: `research/data` (Yahoo, fetched by
`.github/workflows/research-fetch.yml`). Options are priced with Black-76 from India VIX (monthly IV = VIX × IVM per index;
weekly NIFTY/SENSEX IV = VIX × 0.99 / 1.22 with a 5.5% intraday IV fall, calibrated on the live chains 23 Nov–7 Dec), so
option results are approximate; no volatility skew. Paths in the scripts point at a local working copy.

- `swing.py` – hourly base-breakout scan (grid of base length, width, drift, hold, minimum reward/risk)
- `swing_px.py`, `hedge_d.py` – the breakouts priced as futures, futures + hedge, option buying, credit / debit spreads
- `intra.py`, `intra_check.py`, `intra_bt.py`, `intra_b*.py` – intraday NIFTY / SENSEX short premium with range / VIX-spike exits, and the directional switch
