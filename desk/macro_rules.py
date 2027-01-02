"""Macro View rules shared by the live job (macro_view.py) and the backtest: driver stages, daily base trigger, exits.
All numbers are MV_* in config.py. Every function uses only candles up to the day it judges."""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C

ACTIVE = ("Early", "Running")


def driver_states(s: pd.Series) -> pd.DataFrame:
    """Daily state of a driver: dir (+1 rising, -1 falling, 0 none), age in sessions, stage, start date."""
    s = s.dropna()
    lr = np.log(s).diff()
    sd = lr.rolling(C.MV_VOL_DAYS, min_periods=60).std()
    z20 = np.log(s / s.shift(20)) / (sd * np.sqrt(20))
    z5 = np.log(s / s.shift(5)) / (sd * np.sqrt(5))
    ma = s.rolling(50).mean()
    d, start, fade, rows = 0, None, None, []
    for i in range(len(s)):
        z, q, m, px = z20.iloc[i], z5.iloc[i], ma.iloc[i], s.iloc[i]
        if not (np.isfinite(z) and np.isfinite(m)):
            rows.append((0, 0, "None", None, None))
            continue
        want = 0
        for sg in (1, -1):
            if (px - m) * sg > 0 and (z * sg >= C.MV_Z20 or q * sg >= C.MV_Z5):
                want = sg
        if d and (want == -d or (px - m) * d <= 0 or z * d <= 0):
            fade = (d, i, start)
            d = 0
        if want and not d:
            d, start, fade = want, i, None
        if d:
            age = i - start
            stage = "Early" if age <= C.MV_EARLY else "Running" if age <= C.MV_RUNNING else "Mature"
            rows.append((d, age, stage, s.index[start], z))
        elif fade and i - fade[1] <= C.MV_FADE_SHOW:
            rows.append((fade[0], i - fade[2], "Fading", s.index[fade[2]], z))
        else:
            rows.append((0, 0, "None", None, z))
    return pd.DataFrame(rows, index=s.index, columns=["dir", "age", "stage", "start", "z"])


def level_states(s: pd.Series, limit: float, early: int, running: int) -> pd.DataFrame:
    """For slow readings with their own threshold (Niño 3.4 >= 0.5, rain -8%): a theme while beyond the threshold."""
    rows, d, start = [], 0, None
    for i, v in enumerate(s):
        nd = 1 if v >= limit else -1 if v <= -limit else 0
        if nd != d:
            d, start = nd, i
        age = i - start if d else 0
        # past its peak: back below 70% of the highest reading since the start
        peak = max(abs(x) for x in s.iloc[start:i + 1]) if d else 0
        stage = "None" if not d else "Fading" if abs(v) < 0.7 * peak else "Early" if age <= early else "Running" if age <= running else "Mature"
        rows.append((d, age, stage, s.index[start] if d else None, v))
    return pd.DataFrame(rows, index=s.index, columns=["dir", "age", "stage", "start", "z"])


def states(drv: dict[str, pd.Series]) -> dict[str, pd.DataFrame]:
    """Stage history of every driver, each by its own kind of rule."""
    out = {}
    for k, s in drv.items():
        if k == "enso":
            out[k] = level_states(s, C.MV_NINO, C.MV_NINO_EARLY, C.MV_NINO_RUNNING)
        elif k == "rain":
            out[k] = level_states(s, C.MV_RAIN, C.MV_EARLY, C.MV_RUNNING)
        elif k == "war":
            out[k] = level_states(s, C.MV_WAR, C.MV_EARLY, C.MV_RUNNING)
        else:
            out[k] = driver_states(s)
    return out


def prep(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    pc = x.Close.shift()
    tr = pd.concat([x.High - x.Low, (x.High - pc).abs(), (x.Low - pc).abs()], axis=1).max(axis=1)
    x["atr"] = tr.rolling(14).mean()
    x["sma50"] = x.Close.rolling(50).mean()
    x["vol20"] = x.Volume.rolling(20).mean().shift()
    return x


def base_before(x: pd.DataFrame, i: int) -> dict | None:
    """Longest tight daily base ending the day before candle i."""
    atr = x.atr.iloc[i - 1] if i else np.nan
    if not np.isfinite(atr) or atr <= 0:
        return None
    hi, lo = x.High.values, x.Low.values
    best = None
    for n in range(C.MV_BASE_MIN, C.MV_BASE_MAX + 1):
        if i - n < 0:
            break
        h, l = hi[i - n:i].max(), lo[i - n:i].min()
        if h - l > C.MV_BASE_ATR * atr:
            break
        best = {"n": n, "hi": float(h), "lo": float(l)}
    return best


def breakout(x: pd.DataFrame, i: int, side: str) -> dict | None:
    """Fresh daily breakout (Long) / breakdown (Short) on candle i: entry idea with stop and 1:2 target."""
    b = base_before(x, i)
    if not b:
        return None
    c, sg = x.iloc[i], 1 if side == "Long" else -1
    edge = b["hi"] if sg > 0 else b["lo"]
    rng = c.High - c.Low
    if (c.Close - edge) * sg <= 0 or rng <= 0:
        return None
    if ((c.Close - c.Low) / rng if sg > 0 else (c.High - c.Close) / rng) < 0.5:
        return None
    vr = c.Volume / c.vol20 if c.vol20 and np.isfinite(c.vol20) else None
    if vr is not None and vr < C.MV_VOL_X:
        return None
    if np.isfinite(c.sma50) and (c.Close - c.sma50) * sg > C.MV_MAX_EXT * c.atr:
        return None                                       # the move has already run
    far = b["lo"] if sg > 0 else b["hi"]
    dist = min((c.Close - far) * sg, C.MV_STOP_ATR * c.atr)
    risk = dist / c.Close * 100
    if risk > C.MV_MAX_RISK or dist <= 0:
        return None
    return {"side": side, "close": float(c.Close), "stop": float(c.Close - sg * dist), "target": float(c.Close + sg * 2 * dist),
            "risk_pct": float(risk), "base": b, "vol_x": None if vr is None else float(vr)}


def walk(x: pd.DataFrame, i: int, side: str, stop: float) -> dict | None:
    """Trade from the open after candle i: stop, 2R target or MV_HOLD sessions. Same candle for both = unclear."""
    if i + 1 >= len(x):
        return None
    sg = 1 if side == "Long" else -1
    entry = float(x.Open.iloc[i + 1])
    risk = (entry - stop) * sg
    if risk <= 0:
        return {"result": "void", "entry": entry, "done": True}
    target = entry + sg * 2 * risk
    out = {"entry": entry, "entry_day": str(x.index[i + 1])[:10], "target": target}
    for j in range(i + 1, min(len(x), i + 1 + C.MV_HOLD)):
        o, h, l = x.Open.iloc[j], x.High.iloc[j], x.Low.iloc[j]
        hs, ht = (l <= stop, h >= target) if sg > 0 else (h >= stop, l <= target)
        px = res = None
        if j > i + 1 and (o - stop) * sg <= 0:
            px, res = o, "stop"
        elif j > i + 1 and (o - target) * sg >= 0:
            px, res = o, "target"
        elif hs and ht:
            return {**out, "result": "unclear", "done": True, "exit_day": str(x.index[j])[:10]}
        elif hs:
            px, res = stop, "stop"
        elif ht:
            px, res = target, "target"
        elif j == i + C.MV_HOLD:
            px, res = x.Close.iloc[j], "time"
        if res:
            g = (px / entry - 1) * 100 * sg
            return {**out, "result": res, "done": True, "exit": float(px), "exit_day": str(x.index[j])[:10],
                    "net_pct": float(g - C.COST_PCT), "r": float((px - entry) * sg / risk)}
    last = float(x.Close.iloc[-1])
    return {**out, "done": False, "last": last, "net_pct": float((last / entry - 1) * 100 * sg - C.COST_PCT), "r": float((last - entry) * sg / risk)}


def net_side(votes: list[tuple[int, int]]) -> tuple[int, bool]:
    """votes = (sign, strength) from active themes -> (+1 / -1 / 0, mixed?). Opposing themes must be clearly outweighed."""
    up = sum(w for s, w in votes if s > 0)
    dn = sum(w for s, w in votes if s < 0)
    if not up and not dn:
        return 0, False
    if up and dn and max(up, dn) < 2 * min(up, dn):
        return 0, True
    return (1 if up > dn else -1), False
