"""Approximate round-trip charges for an Index Track Record idea or My Index Trades position (30 Nov 2026).

Discount-broker model, per lot of the structure: brokerage per executed order (entry and exit of every leg, and
each futures hedge), STT on the sell side, exchange transaction charges on turnover, stamp duty on the buy side,
GST on brokerage + exchange charges. Rates are CHG_* in desk/config.py. Good to about +/-20%; it exists so the
record shows net results, since multi-leg ideas carry several hundred rupees of costs.
"""

from __future__ import annotations

from . import config


def _leg_cost(action: str, fut: bool, qty: float, p_in: float, p_out: float, orders: int = 2) -> float:
    q = abs(qty)
    turnover = (p_in + p_out) * q
    sell_px = p_out if action == "BUY" else p_in
    buy_px = p_in if action == "BUY" else p_out
    stt = (config.CHG_STT_FUT if fut else config.CHG_STT_OPT) * sell_px * q
    exch = (config.CHG_EXCH_FUT if fut else config.CHG_EXCH_OPT) * turnover
    stamp = (config.CHG_STAMP_FUT if fut else config.CHG_STAMP_OPT) * buy_px * q
    brok = config.CHG_ORDER * orders
    return brok + stt + exch + stamp + config.CHG_GST * (brok + exch)


def idea_charges(legs: list[dict], hedges: list[dict] | None, lot: float, hedge_exit: float | None = None) -> float:
    """legs carry entry (fill) and now (last mark) prices; hedges are futures hedges {qty (lots), price}."""
    total = 0.0
    for l in legs or []:
        p_in = float(l.get("entry") or l.get("ltp") or 0)
        p_out = float(l.get("now") or p_in)
        total += _leg_cost(l.get("action", "BUY"), l.get("type") == "FUT", float(l.get("qty") or 1) * lot, p_in, p_out)
    hs = hedges or []
    for h in hs:                          # each hedge is one futures order
        px = float(h.get("price") or 0)
        total += _leg_cost("BUY" if float(h.get("qty") or 0) > 0 else "SELL", True, float(h.get("qty") or 0) * lot,
                           px, px, orders=1)
    net = sum(float(h.get("qty") or 0) for h in hs)
    if hs and abs(net) > 1e-9:            # the leftover hedge is closed with the idea
        px = float(hedge_exit or hs[-1].get("price") or 0)
        total += _leg_cost("BUY" if net < 0 else "SELL", True, net * lot, px, px, orders=1)
    return round(total, 2)
