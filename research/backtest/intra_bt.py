import sys, itertools; sys.path.insert(0, __import__("os").path.dirname(__file__))
from intra import *
from desk.costs import _leg_cost
pd.set_option("display.width", 230); pd.set_option("display.max_rows", 400)
DAYS = {s: days(s) for s in ("NIFTY", "SENSEX")}
def ocost(legs_px, lot):            # (action, entry, exit) per option leg
    return sum(_leg_cost(a, False, lot, e, x) + (max(e * WSLIP, .2) + max(x * WSLIP, .2)) * lot for a, e, x in legs_px)
def structure(kind, S, st, em_rem):
    atm = round(S / st) * st
    if kind == "straddle": return [(-1, "CE", atm), (-1, "PE", atm)]
    if kind == "strangle": return [(-1, "CE", atm + 2 * st), (-1, "PE", atm - 2 * st)]
    w = 2.0 * em_rem
    return [(-1, "CE", atm), (-1, "PE", atm), (1, "CE", math.ceil((atm + w) / st) * st), (1, "PE", math.floor((atm - w) / st) * st)]
def run_day(sym, d, D, k, m, stopx, mode, flip_on=True, direct="auto", last_entry="10:30", box_on=True, box_entry=True):
    g = D["bars"].set_index("snap"); g = g[(g.index.strftime("%H:%M") >= "09:30") & (g.index.strftime("%H:%M") <= "15:15")]
    if len(g) < 20 or not D["vprev"] or not D["vavg"] or not D["rv10"]: return []
    ts = list(g.index); S = g.close.values; V = g.vix.values
    exp = weekly_exp(sym, d); dte = (exp - d).days; st = STEP[sym]; lot = LOT[sym]
    S0, iv0 = S[0], wiv(sym, V[0], ts[0]); EMd = S0 * iv0 * math.sqrt((345 / 375) / 252)
    ivrv = iv0 * 100 / D["rv10"]; vrank = D["vrank"] if D["vrank"] == D["vrank"] else 50
    bucket = "rich" if (ivrv >= 1.2 or vrank >= 60) else "cheap" if (ivrv < 0.9 or vrank < 25) else "normal"
    def flipped(i):
        if abs(S[i] - S0) > k * EMd: return "band"
        if V[i] / D["vprev"] - 1 > m * D["vavg"]: return "vix"
        if (box_on or (box_entry and ent_phase[0])) and i >= 5:
            box = S[i - 4:i]; 
            if box.max() - box.min() <= 0.3 * EMd and (S[i] > box.max() or S[i] < box.min()) and abs(S[i] - S0) > 0.25 * EMd: return "box"
        return None
    out = []; i = 0; first_flip = None; ent_phase = [True]
    # ---------------- short premium
    kind = {"auto": {"rich": "strangle", "normal": "ironfly", "cheap": None}[bucket], "ironfly": "ironfly", "strangle": "strangle", "straddle": "straddle"}[mode]
    if kind and kind != "ironfly" and dte <= 1 and mode == "auto": kind = "ironfly"
    ent = None
    for i in range(len(ts) - 1):
        if ts[i].strftime("%H:%M") > last_entry: break
        f = flipped(i)
        if f: first_flip = first_flip if first_flip is not None else i; break
        if kind:
            ent = i + 1; break
    ent_phase[0] = False
    if ent is not None:
        tE = ts[ent]; em_rem = S[ent] * wiv(sym, V[ent], tE) * math.sqrt(((ts[-1] - tE).total_seconds() / 60 / 375) / 252)
        legs = structure(kind, S[ent], st, em_rem)
        p0 = [black(S[ent], K, T_years(tE, exp), wiv(sym, V[ent], tE), ty) for _, ty, K in legs]
        credit = -sum(s * p for (s, _, _), p in zip(legs, p0))
        xi, why = len(ts) - 1, "time"
        for j in range(ent + 1, len(ts)):
            pj = [black(S[j], K, T_years(ts[j], exp), wiv(sym, V[j], ts[j]), ty) for _, ty, K in legs]
            cur = -sum(s * p for (s, _, _), p in zip(legs, pj))           # cost to close
            if stopx and cur >= (1 + stopx) * credit: xi, why = j, "stop"; break
            if flip_on and flipped(j) and j < len(ts) - 1: xi, why = j + 1, "flip:" + flipped(j); first_flip = j; break
        px = [black(S[xi], K, T_years(ts[xi], exp), wiv(sym, V[xi], ts[xi]), ty) for _, ty, K in legs]
        pnl = sum(s * (x - p) for (s, _, _), p, x in zip(legs, p0, px)) * lot
        c = ocost([("SELL" if s < 0 else "BUY", p, x) for (s, _, _), p, x in zip(legs, p0, px)], lot)
        out.append(dict(sym=sym, day=d, leg="short " + kind, bucket=bucket, dte=dte, why=why, gross=pnl, net=pnl - c))
    if first_flip is None:
        for j in range((ent or 0), len(ts) - 1):
            if flipped(j): first_flip = j; break
    # ---------------- directional after the flip
    if direct and first_flip is not None and ts[first_flip].strftime("%H:%M") <= "14:00" and first_flip + 1 < len(ts) - 1:
        f = flipped(first_flip); e = first_flip + 1; side = 1 if S[first_flip] > S0 else -1
        risk = 0.5 * EMd; stop = S[e] - side * risk; tgt = S[e] + side * 1.5 * risk
        spike = V[first_flip] / D["vprev"] - 1 > m * D["vavg"] or f == "vix"
        how = direct if direct != "auto" else ("fut+hedge" if spike else "buy ATM")
        xi, why = len(ts) - 1, "time"
        for j in range(e + 1, len(ts)):
            if (S[j] - stop) * side <= 0: xi, why = j, "stop"; break
            if (S[j] - tgt) * side >= 0: xi, why = j, "target"; break
        ty, oty = ("CE", "PE") if side > 0 else ("PE", "CE"); atm = round(S[e] / st) * st
        v_e, v_x = wiv(sym, V[e], ts[e]), wiv(sym, V[xi], ts[xi])
        if how == "buy ATM":
            p0, p1 = black(S[e], atm, T_years(ts[e], exp), v_e, ty), black(S[xi], atm, T_years(ts[xi], exp), v_x, ty)
            pnl = (p1 - p0) * lot; c = ocost([("BUY", p0, p1)], lot)
        else:
            kh = strike_for_delta(S[e], T_years(ts[e], exp), v_e, oty, 0.15, st)
            p0, p1 = black(S[e], kh, T_years(ts[e], exp), v_e, oty), black(S[xi], kh, T_years(ts[xi], exp), v_x, oty)
            pnl = ((S[xi] - S[e]) * side + p1 - p0) * lot
            c = ocost([("BUY", p0, p1)], lot) + _leg_cost("BUY", True, lot, S[e], S[xi]) + 2 * S[e] * .0001 * lot
        out.append(dict(sym=sym, day=d, leg="dir " + how, bucket=bucket, dte=dte, why=why + ":" + f, gross=pnl, net=pnl - c))
    return out
def grid():
    rows = []
    for k, m, stopx, mode, flip_on in itertools.product([0.4, 0.5, 0.6, 0.75], [1.0, 1.5, 2.0], [None, 0.3, 0.5], ["auto", "ironfly", "strangle", "straddle"], [True, False]):
        R = pd.DataFrame([r for s in DAYS for d, D in DAYS[s].items() for r in run_day(s, d, D, k, m, stopx, mode, flip_on, direct=None)])
        if R.empty: continue
        rows.append(dict(k=k, m=m, stop=stopx, mode=mode, flip=flip_on, n=len(R), win=round((R.net > 0).mean() * 100), net=round(R.net.sum()), avg=round(R.net.mean()),
                         worst=round(R.net.min()), flips=int(R.why.str.startswith("flip").sum())))
    return pd.DataFrame(rows)
if __name__ == "__main__":
    G = grid(); G.to_pickle("/home/claude/bt3/intra_grid.pkl")
    print(G.sort_values("net", ascending=False).head(25).to_string())
    print("\nflip exit on vs off (median net over matching settings):"); print(G.groupby(["mode", "flip"]).net.median().unstack().round())
    print("\nby k:"); print(G[G.flip].groupby(["mode", "k"]).net.median().unstack().round())
    print("\nby stop:"); print(G[G.flip].groupby(["mode", "stop"], dropna=False).net.median().unstack().round())
