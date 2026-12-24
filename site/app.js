/* F&O Desk - static site on GitHub Pages, data in Supabase.
   Tabs (hash routes): #/stocks  #/index (F&O Index Screener; #/swing redirects here)  #/chain  #/watch  #/trades (stock)  #/itrades (index)  #/record (stock)  #/irecord (index)  #/ai (AI View, Gemini)  #/readme
   Without Supabase settings in config.js it runs in preview mode on ./sample. */
"use strict";

const CFG = window.DESK_CONFIG || {};
const LIVE = Boolean(CFG.supabaseUrl && CFG.supabaseAnonKey && window.supabase);
const sb = LIVE ? window.supabase.createClient(CFG.supabaseUrl, CFG.supabaseAnonKey, {
  auth: { flowType: "pkce", detectSessionInUrl: true, persistSession: true, autoRefreshToken: true },
}) : null;

const state = { idx: "NIFTY", ocSym: "NIFTY", ocExp: null, ocAll: false, tradeView: "all", session: null };
const SYMS = ["NIFTY", "SENSEX", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"];
let refreshTimer = null;

// ------------------------------------------------------------------ helpers
function h(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return node;
}
const SVGNS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...kids) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) node.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid != null) node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return node;
}
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const isNum = (v) => typeof v === "number" && isFinite(v);
const fmt = (v, d = 2) => (isNum(v) ? v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }) : "–");
const fmt0 = (v) => fmt(v, 0);
const pct = (v, d = 2, signed = true) => (isNum(v) ? `${signed && v > 0 ? "+" : ""}${v.toFixed(d)}%` : "–");
const sign = (v) => (isNum(v) ? (v > 0 ? "pos" : v < 0 ? "neg" : "") : "muted");
const inr = (v) => (isNum(v) ? `${v < 0 ? "−" : ""}₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}` : "–");
function compact(v) {
  if (!isNum(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e7) return `${(v / 1e7).toFixed(1)}Cr`;
  if (a >= 1e5) return `${(v / 1e5).toFixed(1)}L`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return fmt(v, Number.isInteger(v) || a >= 10 ? 0 : 2);
}
function when(ts) {
  if (!ts) return "–";
  const d = new Date(String(ts).replace(" ", "T"));
  if (isNaN(d)) return ts;
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}
function dayLabel(ts) {
  const d = new Date(String(ts).replace(" ", "T"));
  return isNaN(d) ? "" : d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}
function sideTag(side) {
  const k = side === "Long" || side === "LONG" ? "long" : side === "Short" || side === "SHORT" ? "short" : "none";
  const label = { long: "Long", short: "Short", none: side === "NO TRADE" ? "No trade" : (side || "–") }[k];
  return h("span", { class: `side ${k}` }, h("i"), label);
}
function stat(k, v, d, cls) {
  return h("div", { class: "stat" }, h("div", { class: "k" }, k), h("div", { class: `v ${cls || ""}` }, v), d ? h("div", { class: "d" }, d) : null);
}
function meterBar(v, max = 100) {
  const w = isNum(v) ? Math.max(0, Math.min(100, (v / max) * 100)) : 0;
  return h("span", { class: "meter" }, h("span", { class: "bar" }, h("b", { style: `width:${w}%` })), h("em", null, isNum(v) ? Math.round(v) : "–"));
}
function render(node, ...kids) { node.replaceChildren(...kids.flat().filter((k) => k != null && k !== false)); }
function store(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* off */ } }

// ------------------------------------------------------------------ data
const sampleTrades = [];
let sampleLoaded = false;
async function doc(key) {
  if (LIVE) {
    const { data, error } = await sb.from("docs").select("data,updated_at").eq("key", key).maybeSingle();
    if (error) throw new Error(error.message);
    return data ? data.data : null;
  }
  const r = await fetch(`sample/${key}.json`, { cache: "no-cache" });
  return r.ok ? r.json() : null;
}
async function loadTrades() {
  if (LIVE) {
    const { data, error } = await sb.from("trades").select("*").order("entry_time", { ascending: false });
    if (error) throw new Error(error.message);
    return data;
  }
  if (!sampleLoaded) {
    const r = await fetch("sample/trades.json", { cache: "no-cache" });
    if (r.ok) sampleTrades.push(...(await r.json()));
    sampleLoaded = true;
  }
  return sampleTrades.slice().sort((a, b) => String(b.entry_time).localeCompare(String(a.entry_time)));
}
async function addTrade(t) {
  if (LIVE) {
    const { error } = await sb.from("trades").insert(t);
    if (error) throw new Error(error.message);
    return;
  }
  sampleTrades.push({ ...t, id: Date.now() });
}
async function updateTrade(id, vals, mustChange = false) {
  if (LIVE) {
    const { data, error } = await sb.from("trades").update(vals).eq("id", id).select("id");
    if (error) throw new Error(error.message);
    // the database refuses changes to a closed trade once its fix window is over
    if (mustChange && !(data && data.length)) throw new Error("this trade is now locked (the 7:40 pm check has passed). Reload the page.");
    return;
  }
  Object.assign(sampleTrades.find((x) => x.id === id) || {}, vals);
}
async function deleteTrade(id) {
  if (LIVE) {
    const { error } = await sb.from("trades").delete().eq("id", id);
    if (error) throw new Error(error.message);
    return;
  }
  const i = sampleTrades.findIndex((x) => x.id === id);
  if (i >= 0) sampleTrades.splice(i, 1);
}
// ------------------------------------------------------------------ watchlist data
const sampleWatch = [];
async function loadWatch() {
  if (!LIVE) return sampleWatch.slice();
  const { data, error } = await sb.from("watchlist").select("*").order("added_at", { ascending: false });
  if (error) throw new Error(/watchlist/i.test(error.message) && /exist|schema/i.test(error.message)
    ? "the watchlist table is not set up yet (run supabase/007_watchlist.sql)" : error.message);
  const today = istDate();
  return data.filter((w) => String(w.expires_on) >= today);
}
async function addWatch(row) {
  if (!LIVE) { sampleWatch.unshift({ ...row, id: Date.now(), added_at: new Date().toISOString() }); return; }
  const { error } = await sb.from("watchlist").insert(row);
  if (error) throw new Error(error.message);
}
async function deleteWatch(id) {
  if (!LIVE) { const i = sampleWatch.findIndex((w) => w.id === id); if (i >= 0) sampleWatch.splice(i, 1); return; }
  const { error } = await sb.from("watchlist").delete().eq("id", id);
  if (error) throw new Error(error.message);
}
/* today's date in India, YYYY-MM-DD */
function istDate(d = new Date()) {
  return new Date(d.getTime() + 330 * 60000).toISOString().slice(0, 10);   // UTC + 5:30
}
function istNowHM() { return new Date(Date.now() + 330 * 60000).toISOString().slice(11, 16); }
/* NSE weekday holidays: keep in step with NSE_HOLIDAYS in desk/config.py */
const NSE_HOLIDAYS = new Set(["2026-10-02", "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25"]);
const isMarketDay = (d) => d.getUTCDay() !== 0 && d.getUTCDay() !== 6 && !NSE_HOLIDAYS.has(d.toISOString().slice(0, 10));
/* the n-th market day after `from` (YYYY-MM-DD), skipping weekends and NSE holidays. */
function marketDaysAfter(from, n) {
  const d = new Date(`${from}T12:00:00Z`);
  let left = n;
  while (left > 0) { d.setUTCDate(d.getUTCDate() + 1); if (isMarketDay(d)) left -= 1; }
  return d.toISOString().slice(0, 10);
}
const WATCH_DAYS = 3;
/* the market day before `day` (YYYY-MM-DD), skipping weekends and NSE holidays. */
function prevMarketDay(day) {
  const d = new Date(`${String(day).slice(0, 10)}T12:00:00Z`);
  do { d.setUTCDate(d.getUTCDate() - 1); } while (!isMarketDay(d));
  return d.toISOString().slice(0, 10);
}

async function swingEvents() {
  if (!LIVE) return [];
  const since = new Date(Date.now() - 8 * 86400000).toISOString().slice(0, 10);
  const { data, error } = await sb.from("swing_events").select("ts,day,symbol,direction,strength,score,spot,signal")
    .gte("day", since).order("ts", { ascending: false }).limit(60);
  return error ? [] : data;
}
async function requestScan(kind) {
  if (!LIVE) return { status: "preview" };
  const { data, error } = await sb.from("scan_requests").insert({ kind }).select("status,created_at").single();
  if (error) throw new Error(error.message);
  return data;
}
async function swingHistory() {
  if (!LIVE) return [];
  const { data, error } = await sb.from("swing_history").select("day,symbol,direction,strength,score,spot")
    .order("day", { ascending: false }).limit(75);
  return error ? [] : data;
}

// ------------------------------------------------------------------ charts
function niceTicks(min, max, count = 4) {
  if (!isFinite(min) || !isFinite(max)) return [];
  if (min === max) { min -= 1; max += 1; }
  const step0 = (max - min) / count, mag = Math.pow(10, Math.floor(Math.log10(step0))), n = step0 / mag;
  const step = (n >= 5 ? 10 : n >= 2 ? 5 : n >= 1 ? 2 : 1) * mag;
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}
function dayTicks(xs, maxTicks) {
  const idx = [];
  for (let i = 1; i < xs.length; i++) if (String(xs[i]).slice(0, 10) !== String(xs[i - 1]).slice(0, 10)) idx.push(i);
  const every = Math.max(1, Math.ceil(idx.length / maxTicks));
  return idx.filter((_, k) => k % every === 0);
}
function onResize(node, fn) {
  let last = 0;
  new ResizeObserver(() => { const w = Math.round(node.clientWidth); if (w && w !== last) { last = w; fn(w); } }).observe(node);
}
/* cfg: { xs, series:[{name, values, color}], bars, height, fmt, refs:[{y,label}], tipRows(i), domain } */
function timeChart(cfg) {
  const plot = h("div", { class: "plot" });
  const tip = h("div", { class: "tip", role: "status" });
  plot.append(tip);
  const f = cfg.fmt || ((v) => fmt(v, 2));
  function draw(W) {
    plot.querySelector("svg")?.remove();
    const H = cfg.height || 180, m = { l: 48, r: 10, t: 10, b: 22 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b, n = cfg.xs.length;
    if (!n) { plot.prepend(h("p", { class: "empty" }, "No data yet.")); return; }
    let lo = Infinity, hi = -Infinity;
    for (const ser of cfg.series) for (const v of ser.values) if (isNum(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    for (const r of cfg.refs || []) { lo = Math.min(lo, r.y); hi = Math.max(hi, r.y); }
    if (cfg.bars) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (!isFinite(lo)) { lo = 0; hi = 1; }
    const pad = (hi - lo) * 0.08 || 1;
    if (!cfg.bars) { lo -= pad; hi += pad; } else { hi += pad * 0.5; lo -= lo < 0 ? pad * 0.5 : 0; }
    const x = (i) => m.l + (n <= 1 ? iw / 2 : (i / (n - 1)) * iw);
    const y = (v) => m.t + ih - ((v - lo) / (hi - lo)) * ih;
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": cfg.label || "" });
    for (const t of niceTicks(lo, hi, 4)) {
      svg.append(s("line", { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), stroke: css("--grid") }));
      svg.append(s("text", { x: m.l - 6, y: y(t) + 4, "text-anchor": "end", class: "axis-text" }, (cfg.tickFmt || compact)(t)));
    }
    if (lo < 0 && hi > 0) svg.append(s("line", { x1: m.l, x2: W - m.r, y1: y(0), y2: y(0), stroke: css("--axis") }));
    for (const r of cfg.refs || []) {
      svg.append(s("line", { x1: m.l, x2: W - m.r, y1: y(r.y), y2: y(r.y), stroke: css("--muted"), "stroke-width": 1, opacity: 0.6 }));
      svg.append(s("text", { x: W - m.r - 2, y: y(r.y) - 4, "text-anchor": "end", class: "axis-text" }, r.label));
    }
    if (cfg.timeTicks) {          // intraday: hh:mm labels, the date where a new day starts
      const every = Math.max(1, Math.ceil(n / Math.max(3, Math.floor(iw / 70))));
      for (let i = 0; i < n; i += every) {
        const t = String(cfg.xs[i]), newDay = i > 0 && t.slice(0, 10) !== String(cfg.xs[i - 1]).slice(0, 10);
        svg.append(s("text", { x: x(i), y: H - 6, "text-anchor": i === 0 ? "start" : "middle", class: "axis-text" }, newDay ? dayLabel(t) : t.slice(11, 16)));
      }
    } else {
      for (const i of dayTicks(cfg.xs, Math.max(3, Math.floor(iw / 70)))) {
        svg.append(s("text", { x: x(i), y: H - 6, "text-anchor": "middle", class: "axis-text" }, dayLabel(cfg.xs[i])));
      }
    }
    if (cfg.bars) {
      const ser = cfg.series[0], bw = Math.max(1, Math.min(14, iw / n - 1));
      ser.values.forEach((v, i) => {
        if (!isNum(v)) return;
        svg.append(s("rect", { x: x(i) - bw / 2, y: Math.min(y(0), y(v)), width: bw, height: Math.max(1, Math.abs(y(v) - y(0))),
          fill: v >= 0 ? css("--up") : css("--down"), opacity: ser.marks && ser.marks[i] ? 0.45 : 1 }));
      });
    } else {
      for (const ser of cfg.series) {
        let d = "", pen = false;
        ser.values.forEach((v, i) => { if (!isNum(v)) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
        svg.append(s("path", { d, fill: "none", stroke: ser.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
        ser.values.forEach((v, i) => {   // isolated points (e.g. the first snapshot) get a dot so they stay visible
          if (isNum(v) && !isNum(ser.values[i - 1]) && !isNum(ser.values[i + 1])) svg.append(s("circle", { cx: x(i), cy: y(v), r: 3.5, fill: ser.color }));
        });
        (ser.marks || []).forEach((mk, i) => { if (mk && isNum(ser.values[i])) svg.append(s("rect", { x: x(i) - 3, y: y(ser.values[i]) - 3, width: 6, height: 6, fill: ser.color, transform: `rotate(45 ${x(i)} ${y(ser.values[i])})` })); });
      }
    }
    for (const mk of cfg.markers || []) {   // event markers: up / down triangles, hollow rings
      if (!isNum(mk.v) || mk.i < 0 || mk.i >= n) continue;
      const cx = x(mk.i), cy = y(mk.v), col = mk.color;
      if (mk.shape === "up") svg.append(s("path", { d: `M${cx},${cy - 12}l6,10h-12z`, fill: col }));
      else if (mk.shape === "down") svg.append(s("path", { d: `M${cx},${cy + 12}l6,-10h-12z`, fill: col }));
      else svg.append(s("circle", { cx, cy, r: 6, fill: "none", stroke: col, "stroke-width": 2 }));
    }
    const cross = s("line", { y1: m.t, y2: m.t + ih, stroke: css("--axis"), visibility: "hidden" });
    const dots = cfg.bars ? [] : cfg.series.map((ser) => s("circle", { r: 4, fill: ser.color, stroke: css("--surface"), "stroke-width": 2, visibility: "hidden" }));
    const hit = s("rect", { x: m.l, y: 0, width: iw, height: H, fill: "transparent", tabindex: 0 });
    svg.append(cross, ...dots, hit);
    let cur = n - 1;
    function show(i) {
      i = Math.max(0, Math.min(n - 1, i));
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      cfg.series.forEach((ser, k) => {
        if (!dots[k]) return;
        const v = ser.values[i];
        if (isNum(v)) { dots[k].setAttribute("cx", x(i)); dots[k].setAttribute("cy", y(v)); dots[k].setAttribute("visibility", "visible"); }
        else dots[k].setAttribute("visibility", "hidden");
      });
      const rows = (cfg.tipRows ? cfg.tipRows(i) : cfg.series.map((ser) => [ser.name, f(ser.values[i]), ser.color]))
        .concat((cfg.markers || []).filter((mk) => mk.i === i).map((mk) => [mk.label, "", mk.color]));
      tip.replaceChildren(h("div", { class: "t-date" }, when(cfg.xs[i])), ...rows.map(([nm, val, col]) =>
        h("div", { class: "t-row" }, h("span", null, col ? h("i", { class: "key", style: `background:${col}` }) : null, nm), h("b", null, val))));
      tip.style.display = "block";
      const tw = tip.offsetWidth;
      tip.style.left = `${x(i) + 12 + tw > W ? x(i) - tw - 12 : x(i) + 12}px`;
      tip.style.top = `${m.t}px`;
    }
    const hide = () => { cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); tip.style.display = "none"; };
    hit.addEventListener("pointermove", (e) => { const r = svg.getBoundingClientRect(); cur = Math.round((((e.clientX - r.left) / r.width) * W - m.l) / iw * (n - 1)); show(cur); });
    hit.addEventListener("pointerleave", hide);
    hit.addEventListener("focus", () => show(cur));
    hit.addEventListener("blur", hide);
    hit.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") { cur = Math.max(0, cur - 1); show(cur); e.preventDefault(); }
      if (e.key === "ArrowRight") { cur = Math.min(n - 1, cur + 1); show(cur); e.preventDefault(); }
    });
    plot.prepend(svg);
  }
  onResize(plot, draw);
  return plot;
}
const legend = (items) => h("div", { class: "legend" }, items.map(([n, c]) => h("span", null, h("i", { class: "line", style: `background:${c}` }), n)));
const chartCard = (title, note, chart, leg) => h("div", { class: "chart" }, h("h3", null, title), h("p", null, note), chart, leg || null);


// ------------------------------------------------------------------ chart links (TradingView)
const TV_INDEX = { NIFTY: "NSE:NIFTY", BANKNIFTY: "NSE:BANKNIFTY", FINNIFTY: "NSE:CNXFINANCE", MIDCPNIFTY: "NSE:NIFTY_MID_SELECT", SENSEX: "BSE:SENSEX" };
const TV_FUT = { NIFTY: "NSE:NIFTY1!", BANKNIFTY: "NSE:BANKNIFTY1!", FINNIFTY: "NSE:FINNIFTY1!", MIDCPNIFTY: "NSE:MIDCPNIFTY1!", SENSEX: "BSE:SENSEX1!" };
function tvSymbol(sym, kind) {
  if (kind === "fut") return TV_FUT[sym] || TV_INDEX[sym];
  if (kind === "index") return TV_INDEX[sym];
  return `NSE:${String(sym).toUpperCase().replace(/[&-]/g, "_")}`;
}
/* Small candlestick icon that opens the symbol on TradingView in a new tab.
   kind: "stock" (default), "index" (spot) or "fut" (continuous front-month futures). */
function chartLink(sym, kind = "stock", interval = "60") {
  const tv = tvSymbol(sym, kind);
  if (!tv) return null;
  const a = h("a", { class: "chart-link", href: `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(tv)}&interval=${interval}`,
    target: "_blank", rel: "noopener", title: `Open ${tv} chart on TradingView`, "aria-label": `Open ${sym} chart on TradingView`,
    onclick: (e) => e.stopPropagation() });
  a.append(s("svg", { viewBox: "0 0 16 16", width: 15, height: 15, "aria-hidden": "true" },
    s("line", { x1: 4, y1: 2, x2: 4, y2: 14, stroke: "currentColor", "stroke-width": 1.4 }),
    s("rect", { x: 2.2, y: 5, width: 3.6, height: 6, rx: 0.6, fill: "currentColor" }),
    s("line", { x1: 11, y1: 1.5, x2: 11, y2: 12.5, stroke: "currentColor", "stroke-width": 1.4 }),
    s("rect", { x: 9.2, y: 3.5, width: 3.6, height: 6, rx: 0.6, fill: "none", stroke: "currentColor", "stroke-width": 1.4 })));
  return a;
}

/* A trade closed by hand can be fixed (edited or re-opened) until the next weekday 19:40 IST;
   trades closed by the jobs, and older ones, stay locked. Same rule in the database
   (supabase/011_fix_closed_trades.sql, trade_fix_until). */
function fixUntil(t) {
  if (t.status !== "closed" || !t.closed_at) return null;
  const IST = 5.5 * 3600e3, c = new Date(Date.parse(t.closed_at) + IST);   // IST clock in UTC fields
  for (let i = 0; i < 5; i++) {
    const d = new Date(Date.UTC(c.getUTCFullYear(), c.getUTCMonth(), c.getUTCDate() + i, 19, 40));
    if (d.getUTCDay() >= 1 && d.getUTCDay() <= 5 && d > c) return new Date(d.getTime() - IST);
  }
  return null;
}
const canFix = (t) => { const u = fixUntil(t); return !!u && Date.now() < u.getTime(); };
const fixLabel = (t) => {
  const u = fixUntil(t), sameDay = u && u.toDateString() === new Date().toDateString();
  return u ? `until ${sameDay ? "" : `${u.toLocaleDateString("en-IN", { weekday: "short" })} `}7:40 pm` : "";
};
/* Net % and ₹ for a trade closed at `exit` (same as the Close dialog). */
function exitVals(tr, exit) {
  const dir = tr.side === "Long" ? 1 : -1, vals = {};
  vals.net_pct_after_cost = +(((exit / tr.entry) - 1) * 100 * dir - (tr.kind === "index" ? 0 : 0.1)).toFixed(3);
  const q = tradeQty(tr);
  vals.pnl_inr = q ? +((exit - tr.entry) * dir * q - (tr.charges || 0)).toFixed(2) : null;
  return vals;
}
async function reopenTrade(t, onSaved) {
  if (!confirm(`Reopen ${t.symbol}? The exit (${fmt(t.exit)}, ${t.exit_reason || "closed"}) is removed and the trade goes back to Open.`)) return;
  try {
    await updateTrade(t.id, { status: "open", exit: null, exit_time: null, exit_reason: null, net_pct_after_cost: null, pnl_inr: null }, true);
    onSaved && onSaved();
  } catch (ex) { alert(`Could not reopen: ${ex.message}`); }
}

// ------------------------------------------------------------------ trade dialog
function tradeDialog(prefill, onSaved) {
  if (prefill && prefill.id && prefill.status === "closed" && !canFix(prefill)) return;   // closed trades lock after the 7:40 pm check
  const isClosed = !!(prefill && prefill.id && prefill.status === "closed");
  const dlg = document.getElementById("dlg");
  const t = { kind: "stock", side: "Long", source: "manual", ...prefill };
  const field = (label, name, attrs = {}, wide = false) =>
    h("label", { class: wide ? "wide" : null }, label, h("input", { name, value: t[name] ?? "", ...attrs }));
  const isIndex = t.kind === "index";
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const err = h("p", { class: "err", role: "alert" });
  const form = h("form", { method: "dialog" },
    h("h2", null, prefill.id ? "Edit trade" : prefill.symbol ? `I took this trade: ${prefill.symbol}` : "Add a trade"),
    h("p", { class: "note" }, `${isIndex ? "Index futures" : "Stock futures"}. P&L ₹ = (sell − buy) × lots × lot size − charges: for a long, sell is the exit and buy the entry; for a short, sell is the entry and buy the exit.${isIndex ? "" : " P&L % is after 0.1% costs."}`),
    h("div", { class: "form-grid" },
      h("label", null, "Type", h("select", { name: "kind" },
        ["stock", "index"].map((k) => h("option", { value: k, selected: t.kind === k || null }, k === "stock" ? "Stock" : "Index futures")))),
      field("Symbol", "symbol", { required: true, autocapitalize: "characters" }),
      h("label", null, "Side", h("select", { name: "side" }, ["Long", "Short"].map((k) => h("option", { selected: t.side === k || null }, k)))),
      field("Entry time", "entry_time", { type: "datetime-local", value: (t.entry_time || nowLocal).slice(0, 16), required: true }),
      field("Entry", "entry", { type: "number", step: "any", required: true }),
      field("Stop", "stop", { type: "number", step: "any" }),
      field("Target", "target", { type: "number", step: "any" }),
      field("Lots", "lots", { type: "number", step: "1", min: "1", value: t.lots ?? 1 }),
      field("Lot size", "lot_size", { type: "number", step: "1", placeholder: isIndex ? "" : "filled from NSE if empty" }),
      isIndex ? field("Futures expiry", "expiry", { type: "date" }) : null,
      field("Charges ₹ (optional)", "charges", { type: "number", step: "any" }),
      isIndex ? field("Method", "method") : null,
      h("label", { class: "wide" }, "Notes", h("textarea", { name: "notes" }, t.notes || "")),
      ...(isClosed ? [
        field("Exit price", "exit", { type: "number", step: "any", required: true }),
        field("Exit time", "exit_time", { type: "datetime-local", value: String(t.exit_time || "").slice(0, 16), required: true }),
        field("Reason", "exit_reason", {}, true)] : [])),
    isClosed ? h("p", { class: "note" }, `This trade is closed. You can fix it ${fixLabel(t)}; after that it is locked.`) : null,
    err,
    h("div", { class: "btn-row" },
      h("button", { class: "btn primary", value: "save", type: "submit" }, "Save trade"),
      h("button", { class: "btn", value: "cancel", type: "button", onclick: () => dlg.close() }, "Cancel")));
  form.querySelector("select[name=kind]").addEventListener("change", (e) => tradeDialog({ ...prefill, ...readForm(form), kind: e.target.value }, onSaved));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = readForm(form);
    const row = {
      kind: v.kind, symbol: v.symbol.trim().toUpperCase(), side: v.side, entry_time: v.entry_time,
      entry: +v.entry, stop: v.stop ? +v.stop : null, target: v.target ? +v.target : null, notes: v.notes || null,
      source: t.source || "manual",
    };
    Object.assign(row, { lots: +v.lots || 1, lot_size: +v.lot_size || null, charges: v.charges ? +v.charges : 0 });
    if (v.kind === "index") Object.assign(row, { expiry: v.expiry || null, method: v.method || null, instrument: "Futures" });
    if (isClosed) {
      Object.assign(row, { exit: +v.exit, exit_time: v.exit_time, exit_reason: v.exit_reason || null });
      Object.assign(row, exitVals({ ...t, ...row }, row.exit));
    }
    try {
      if (prefill.id) await updateTrade(prefill.id, row, isClosed); else await addTrade({ ...row, status: "open" });
      dlg.close();
      onSaved && onSaved();
    } catch (ex) { err.textContent = `Could not save: ${ex.message}`; }
  });
  dlg.replaceChildren(form);
  if (!dlg.open) dlg.showModal();
}
function readForm(form) { return Object.fromEntries(new FormData(form).entries()); }

/* "Move to watchlist": confirm Long/Short (and a note), keep for 3 market days. */
function watchDialog(item) {
  const dlg = document.getElementById("dlg");
  const until = marketDaysAfter(istDate(), WATCH_DAYS);
  const err = h("p", { class: "err", role: "alert" });
  const sideBtn = (sd) => h("label", { class: `side-pick ${sd.toLowerCase()}` },
    h("input", { type: "radio", name: "side", value: sd, checked: item.side === sd || null }), sd);
  const form = h("form", { method: "dialog" },
    h("h2", null, `Move ${item.symbol} to watchlist`),
    h("p", { class: "note" }, `${item.kind === "index" ? "Index futures" : "Stock"} · ${item.method || item.source || ""}. It stays on the watchlist until ${new Date(`${until}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })} (${WATCH_DAYS} market days), then it is removed.`),
    h("div", { class: "form-grid" },
      h("div", { class: "wide" }, h("span", { class: "note" }, "Watch for a"), h("div", { class: "side-row" }, sideBtn("Long"), sideBtn("Short"))),
      h("label", { class: "wide" }, "Note (optional)", h("textarea", { name: "notes" }, item.notes || ""))),
    err,
    h("div", { class: "btn-row" },
      h("button", { class: "btn primary", type: "submit" }, "Add to watchlist"),
      h("button", { class: "btn", type: "button", onclick: () => dlg.close() }, "Cancel")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = readForm(form);
    if (!v.side) { err.textContent = "Choose Long or Short."; return; }
    const row = { kind: item.kind, symbol: item.symbol, side: v.side, expires_on: until,
      entry: isNum(item.entry) ? item.entry : null, stop: isNum(item.stop) ? item.stop : null, target: isNum(item.target) ? item.target : null,
      lot_size: item.lot_size || null, expiry: item.expiry || null, method: item.method || null, source: item.source || null,
      notes: v.notes || null, signal_time: item.signal_time || null };
    try { await addWatch(row); dlg.close(); location.hash = "#/watch"; } catch (ex) { err.textContent = `Could not save: ${ex.message}`; }
  });
  dlg.replaceChildren(form);
  dlg.showModal();
}

function closeDialog(tr, onSaved) {
  const dlg = document.getElementById("dlg");
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const err = h("p", { class: "err", role: "alert" });
  const form = h("form", { method: "dialog" },
    h("h2", null, `Close ${tr.symbol} ${tr.side}`),
    h("div", { class: "form-grid" },
      h("label", null, "Exit price", h("input", { name: "exit", type: "number", step: "any", required: true })),
      h("label", null, "Exit time", h("input", { name: "exit_time", type: "datetime-local", value: nowLocal, required: true })),
      h("label", { class: "wide" }, "Reason", h("input", { name: "exit_reason", value: "closed by hand" }))),
    err,
    h("div", { class: "btn-row" }, h("button", { class: "btn primary", type: "submit" }, "Close trade"),
      h("button", { class: "btn", type: "button", onclick: () => dlg.close() }, "Cancel")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = readForm(form), exit = +v.exit;
    const vals = { exit, exit_time: v.exit_time, exit_reason: v.exit_reason, status: "closed", ...exitVals(tr, exit) };
    if (vals.pnl_inr === null) delete vals.pnl_inr;
    try { await updateTrade(tr.id, vals); dlg.close(); onSaved && onSaved(); } catch (ex) { err.textContent = ex.message; }
  });
  dlg.replaceChildren(form);
  dlg.showModal();
}

// ------------------------------------------------------------------ tab 1: stock screener
/* Two views (6 Nov 2026): Price Action (chart only) and Price+OI (chart + futures OI).
   Rule set v2 only since 7 Dec 2026; the old 50 EMA cross rules were removed the same day. */
const SCR_TABS = [["pa", "Price Action"], ["po", "Price+OI"]];
const REJ_LABEL = { strength: "Wick strength", tight: "First touch", length: "Stop room", ema: "Trend strength", margin: "Shakeout depth" };
const SHK_LABEL = { strength: "Wick strength", margin: "Shakeout depth" };
const PART_LABEL = { strength: "Candle strength", size: "Candle size", volume: "Volume", tight: "Base tightness", length: "Base length",
  ema: "Near 50 EMA", margin: "Breakout margin", hour_oi: "Signal-hour OI", day_oi: "Day OI", sector: "Sector" };
function oiText(c, label) {
  if (!c) return null;
  if (c.ok) return `${label}: OI ${pct(c.oi_pct, 2)} = ${c.mult}x usual (${pct(c.usual, 2, false)})`;
  return `${label}: ${c.why}`;
}
async function viewStocks(app) {
  const d = await doc("stock_screener");
  const tab = state.scrTab || "pa";
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Screener view" },
    SCR_TABS.map(([k, l]) => h("button", { type: "button", "aria-pressed": String(tab === k), onclick: () => { state.scrTab = k; route(); } }, l)));
  const head = (sub) => h("div", { class: "page-head" }, h("div", { class: "head-left" }, h("h1", null, "F&O stock screener"), seg), sub ? h("p", null, sub) : null);
  if (!d) return render(app, head(null), h("p", { class: "empty" }, "No scan yet. The first scan runs at about 10:20 on the next market day."));
  const view = (d[tab] || {});
  const ideas = view.ideas || [];
  const isPO = tab === "po";
  const W = isPO ? { strength: 10, size: 8, volume: 7, tight: 12, length: 8, ema: 10, margin: 10, hour_oi: 15, day_oi: 10, sector: 10 }
    : { strength: 14, size: 11, volume: 10, tight: 16, length: 11, ema: 14, margin: 14, sector: 10 };
  const early = d.early ? h("div", { class: "banner expiry" }, h("b", null, "Early scan. "),
    `No hourly candle has closed yet today (the first one closes at 10:15). These setups come from the previous session's candles, up to ${new Date(d.early.last_candle).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}. New setups for today start with the 10:19 scan.`) : null;
  const source = isPO ? "Price+OI" : "Price Action";
  const label = (x) => `${source}: ${x.setup} ${x.signal_time.slice(11, 16)}${x.confirm === "next candle" ? ", OI next candle" : ""}`;
  const watch = (x) => watchDialog({ kind: "stock", symbol: x.symbol, side: x.side, entry: x.levels.entry, stop: x.levels.stop,
    target: x.levels.target, lots: 1, lot_size: x.lot_size, source: "screener", signal_time: x.signal_time, method: label(x) });
  const took = (x) => tradeDialog({ kind: "stock", symbol: x.symbol, side: x.side, entry: x.levels.entry, stop: x.levels.stop,
    target: x.levels.target, lot_size: x.lot_size, source, notes: label(x) }, () => { location.hash = "#/trades"; });
  const futText = (x) => x.futures ? `Futures today: ${x.futures.buildup}, OI ${pct(x.futures.pchg_oi, 1)}, price ${pct(x.futures.pchange)}` : "Futures: no quote";
  const top = ideas.filter((x) => x.top_rank).sort((a, b) => a.top_rank - b.top_rank);

  const topCards = () => top.map((x) => h("div", { class: "idea top" },
    h("h3", null, h("span", null, h("span", { class: "rank" }, `#${x.top_rank}`), " ", x.symbol, " ", chartLink(x.symbol)),
      h("small", null, `score ${Math.round(x.scoring.score)}`)),
    h("div", { class: "btn-row" }, sideTag(x.side), h("span", { class: "meta" }, `${x.setup} · signal ${x.signal_time.slice(11, 16)}, ${x.entry_status}`),
      x.lot_size ? h("span", { class: "flag fno" }, `lot ${x.lot_size}`) : null,
      x.also ? h("span", { class: "flag", title: "The same setup also qualifies on the other tab" }, isPO ? "also Price Action" : "also Price+OI") : null,
      x.confirm === "next candle" ? h("span", { class: "flag", title: "Futures OI surged one candle after the breakout; entry moved one candle later" }, "OI next candle") : null),
    levelsBox(x.levels),
    h("div", { class: "meta" }, x.base ? `Base: ${x.base.n} candles, range ${pct(x.base.range_pct, 1, false)} (${(x.base.range_pct / x.base.adr_pct).toFixed(1)}x daily range). ` : "",
      `Breakout candle ${pct(x.candle_pct, 1, false)}; stop ${pct(x.levels.risk_pct, 1, false)} away.`),
    h("div", { class: "meta" }, futText(x)),
    h("div", { class: "meta" }, oiText(x.oi_breakout, "Breakout candle"), x.oi_next ? ` · ${oiText(x.oi_next, "next candle")}` : ""),
    x.rej_detail ? h("div", { class: "meta" }, `Rejection: wick ${x.rej_detail.wick_vs_adr ?? "–"}× the daily range, flushed ${x.rej_detail.depth_vs_adr ?? "–"}× the daily range past the EMA; ${x.rej_detail.earlier_touches} earlier EMA touch${x.rej_detail.earlier_touches === 1 ? "" : "es"} in ~3 sessions; stop ${x.rej_detail.stop_vs_adr}× the daily range.`) : null,
    x.shk_detail ? h("div", { class: "meta" }, `Shakeout: dipped ${x.shk_detail.dip_vs_adr}× the daily range below the base (${x.shk_detail.base_lo}–${x.shk_detail.base_hi}, ${x.shk_detail.base_candles} candles) and closed back inside; wick ${x.shk_detail.wick_vs_adr}× the daily range.`) : null,
    h("div", { class: "parts" }, Object.keys(W).map((k) => part((x.kind === "rejection" && REJ_LABEL[k]) || (x.kind === "shakeout" && SHK_LABEL[k]) || PART_LABEL[k], (x.scoring[k] || 0) / W[k] * 100, `${Math.round(x.scoring[k] || 0)}/${W[k]}`))),
    x.sector ? h("div", { class: "meta" }, `${x.sector} sector is ${x.sector_quadrant || "leading"} on the Sector Strength RRG`) : null,
    warnList(x.warnings),
    x.v2 && x.v2.market_chop ? h("div", { class: "meta", title: "Nifty's 10-day efficiency ratio is below 0.30: a choppy market. Shown only; it does not remove the idea" },
      h("b", null, "Market choppy: "), `Nifty efficiency ${isNum(x.v2.er) ? x.v2.er.toFixed(2) : "–"} (below 0.30)`) : null,
    h("div", { class: "btn-row" }, h("button", { class: "btn primary small", type: "button", onclick: () => took(x) }, "I took this trade"),
      h("button", { class: "btn small", type: "button", onclick: () => watch(x) }, "Move to watchlist"))));

  // every run of the day (Run 1, Run 2 ...) for this tab
  const dayDoc = await doc("stock_screener_day").catch(() => null);
  let runs = dayDoc && dayDoc.date === String(d.ts).slice(0, 10) && (dayDoc.runs || []).length ? dayDoc.runs.slice() : [];
  if (!runs.some((r) => r.ts === d.ts)) runs.push({ ts: d.ts, early: Boolean(d.early), [tab]: ideas });
  runs = runs.filter((r) => r.pa || r.po).sort((a, b) => String(a.ts).localeCompare(String(b.ts)));
  const seen = new Set(), firstRun = {};
  runs.forEach((r, i) => {
    r.list = (r[tab] || []).map((x) => ({ ...x }));
    r.list.forEach((x) => {
      const k = `${x.symbol}|${x.side}|${x.signal_time}`;
      x.repeat = seen.has(k) ? firstRun[k] : null;
      if (!seen.has(k)) { seen.add(k); firstRun[k] = i + 1; }
    });
    r.list.sort((a, b) => (a.top_rank || 9) - (b.top_rank || 9) || (b.scoring?.score || 0) - (a.scoring?.score || 0));
  });
  const ideaTable = (list) => h("table", null,
    h("thead", null, h("tr", null, ["Stock", "Side", "Setup", "Signal", "Entry", "Stop", "Target", "Risk", isPO ? "OI" : "Futures today", "Warnings", "Score", ""].map((c, i) =>
      h("th", { class: i < 3 ? "l" : null }, c)))),
    h("tbody", null, list.map((x) => h("tr", { style: "cursor:default" },
      h("td", { class: "l name" }, x.symbol, x.top_rank ? h("span", { class: "flag fno" }, `Top ${x.top_rank}`) : null,
        x.repeat ? h("span", { class: "flag", title: `First listed in Run ${x.repeat}` }, `also Run ${x.repeat}`) : null,
        x.also ? h("span", { class: "flag", title: "Also qualifies on the other tab" }, isPO ? "also PA" : "also P+OI") : null, chartLink(x.symbol)),
      h("td", { class: "l" }, sideTag(x.side)),
      h("td", { class: "l" }, x.setup),
      h("td", null, x.signal_time.slice(11, 16)),
      h("td", null, fmt(x.levels.entry)), h("td", { title: x.levels.stop_from }, fmt(x.levels.stop)), h("td", null, fmt(x.levels.target)),
      h("td", null, pct(x.levels.risk_pct, 1, false)),
      isPO ? h("td", { title: [oiText(x.oi_breakout, "Breakout candle"), oiText(x.oi_next, "Next candle"), futText(x)].filter(Boolean).join("\n") },
        `${x.confirm === "next candle" ? (x.oi_next?.mult ?? "–") : (x.oi_breakout?.mult ?? "–")}x${x.confirm === "next candle" ? " (next)" : ""}`)
        : h("td", { title: futText(x) }, x.futures ? `${x.futures.buildup.replace(" build-up", "")} ${pct(x.futures.pchg_oi, 1)}` : "–"),
      h("td", null, x.warnings && x.warnings.length ? h("span", { class: "warn-count", title: x.warnings.join("\n") }, x.warnings.length) : "–"),
      h("td", null, Math.round(x.scoring?.score || 0)),
      h("td", null, h("div", { class: "btn-row nowrap" }, h("button", { class: "btn small", type: "button", onclick: () => took(x) }, "I took this trade"),
        h("button", { class: "btn small", type: "button", onclick: () => watch(x) }, "Watchlist")))))));

  const smallTable = (rows, cols) => h("table", null,
    h("thead", null, h("tr", null, cols.map(([c], i) => h("th", { class: "l" }, c)))),
    h("tbody", null, rows.map((x) => h("tr", { style: "cursor:default" }, cols.map(([, f], i) => h("td", { class: i === 0 ? "l name" : "l" }, f(x)))))));
  const stockCell = (x) => [x.symbol, chartLink(x.symbol)];
  const waiting = isPO ? (view.waiting || []) : [];
  const notListed = isPO ? (view.rejected || []) : (view.others || []);

  const intro = isPO
    ? "Price Action setups that futures OI confirms: the build-up in the trade's direction must be at least 1.5× the stock's usual hourly OI change in the breakout candle, or in the next candle (then entry moves one candle later). A rising or falling 50 EMA also needs the day's futures build-up. Rules v2 apply too (see Price Action). Your trades close only at the stop or by hand; the target is shown. The Top 5 is logged in Stock Track Records."
    : "Chart only. A solid hourly candle breaks out of a base (7–30 candles, range at most 1.5× the stock's daily range). Rising or flat 50 EMA: 1st or 2nd base. Falling 50 EMA: the first breakout is ignored until price holds above it. Shorts mirror this (no shorts on a rising EMA). Stop at the breakout candle (if it is 2%+ of price) or the base; skipped above 5%. Futures OI is shown but not scored. Rules v2 (since 7 Dec 2026): not listed if the stock is choppy (4+ crosses of the 50 EMA in 3 sessions), against its daily trend, on a flat 50 EMA, has results within 5 sessions, or trades against the market (Nifty vs its 20-day average). Your trades close only at the stop or by hand; the target is shown. The Top 5 is logged in Stock Track Records.";
  const scoreNote = isPO ? "Candle 25 (strength 10, size 8, volume 7) + base 20 + near 50 EMA 10 + breakout margin 10 + signal-hour OI 15 + day OI 10 + sector 10"
    : "Candle 35 (strength 14, size 11, volume 10) + base 27 + near 50 EMA 14 + breakout margin 14 + sector 10";
  render(app,
    head(`Last scan ${when(d.ts)}, ${d.scanned} F&O stocks`),
    scanBar(d.ts),
    early,
    h("p", { class: "intro" }, intro),
    h("section", null, h("div", { class: "section-head" }, h("h2", null, "Top 5"), h("p", null, scoreNote)),
      top.length ? h("div", { class: "ideas" }, topCards()) : h("p", { class: "empty" }, "No setups in this scan.")),
    isPO ? h("section", null, h("div", { class: "section-head" }, h("h2", null, `Waiting for OI (${waiting.length})`),
      h("p", null, "Chart setup done; futures OI has not surged yet. Checked again after the next candle")),
      waiting.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, smallTable(waiting, [
        ["Stock", stockCell], ["Side", (x) => sideTag(x.side)], ["Setup", (x) => x.setup], ["Signal", (x) => x.signal_time.slice(11, 16)],
        ["Base high / low", (x) => (x.base ? `${fmt(x.base.hi)} / ${fmt(x.base.lo)}` : "–")], ["Why waiting", (x) => x.reason.replace("Waiting for OI: ", "")]]))) : h("p", { class: "empty" }, "None.")) : null,
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `All trade ideas today (${seen.size})`),
      h("p", null, `${runs.length} run${runs.length === 1 ? "" : "s"}, newest first. Kept for the day; a new day starts fresh.`)),
      runs.slice().reverse().map((r, i) => {
        const n = runs.length - i, list = r.list;
        const tops = list.filter((x) => x.top_rank).sort((a, b) => a.top_rank - b.top_rank).map((x) => x.symbol);
        const fresh = list.filter((x) => !x.repeat).length;
        return h("details", { class: "run", open: i === 0 || null },
          h("summary", null, h("b", null, `Run ${n} · ${String(r.ts).slice(11, 16)}`), r.early ? h("span", { class: "flag" }, "early") : null,
            h("span", { class: "muted" }, ` ${list.length} idea${list.length === 1 ? "" : "s"}${fresh !== list.length ? ` (${fresh} new)` : ""}${tops.length ? ` · Top 5: ${tops.join(", ")}` : ""}`)),
          list.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, ideaTable(list))) : h("p", { class: "empty" }, "No ideas in this run."));
      })),
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `${isPO ? "Rejected by futures OI or rules v2" : "Breakouts that did not qualify"} (${notListed.length})`),
      h("p", null, isPO ? "Good chart, but OI never confirmed, the day's build-up was against the trade, or rules v2 skip it" : "Rules v2 skips, late base, falling-EMA first breakout, stop too far, already stopped …")),
      notListed.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, smallTable(notListed, [
        ["Stock", stockCell], ["Side", (x) => sideTag(x.side)], ["Signal", (x) => x.signal_time.slice(11, 16)], ["Why", (x) => x.reason]]))) : h("p", { class: "empty" }, "None.")),
    d.problems && d.problems.length ? h("p", { class: "note" }, `Data notes: ${d.problems.slice(0, 3).join("; ")}`) : null);
}
let scanPoll = null;
function scanBar(lastTs) {
  const msg = h("span", { class: "note", role: "status" },
    "Scans automatically about 4 minutes after each hourly candle closes: 10:19, 11:19 … 15:19 and 15:34. A manual scan before 10:15 shows the previous session's signals.");
  const btn = h("button", { class: "btn primary", type: "button" }, "Run scanner now");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    msg.textContent = "Starting the scan…";
    try {
      const r = await requestScan("screener");
      if (r.status === "preview") { msg.textContent = "Preview mode: scans run only on the live desk."; btn.disabled = false; return; }
      if (r.status === "skipped") { msg.textContent = "A scan was started less than 3 minutes ago; its results will appear here shortly."; }
      else if (r.status !== "sent") { msg.textContent = "The scan could not be started: the GitHub token is missing in Supabase."; btn.disabled = false; return; }
      else msg.textContent = "Scan started. Results usually appear in 3–5 minutes; this page updates by itself.";
      clearInterval(scanPoll);
      const t0 = Date.now();
      scanPoll = setInterval(async () => {
        const d = await doc("stock_screener").catch(() => null);
        if (d && d.ts !== lastTs) { clearInterval(scanPoll); route(); }
        else if (Date.now() - t0 > 10 * 60000) { clearInterval(scanPoll); msg.textContent = "No new results after 10 minutes. Check the Actions tab on GitHub."; btn.disabled = false; }
      }, 30000);
    } catch (e) { msg.textContent = `Could not start the scan: ${e.message}`; btn.disabled = false; }
  });
  return h("div", { class: "filters" }, btn, msg);
}
/* Futures OI and price over the signal hour (since just after the signal candle opened). */
function hourText(hr) {
  if (!hr) return "Signal hour: no OI snapshot yet (the scan saves one each hour)";
  return `Signal hour: ${hr.buildup}, OI ${pct(hr.oi_pct, 1)}, price ${pct(hr.px_pct)}${hr.from_prev_day ? " (since yesterday's close)" : ` since ${hr.since.slice(11, 16)}`}`;
}
/* Proposed score (testing only; the Top 5 still uses the live score). */
function proposedTitle(x) {
  const v = x.v2;
  return `Proposed score (testing): signal-hour OI ${v.hour_oi}${v.hour_known ? "" : " (day OI used: no snapshot yet)"} + day OI ${v.day_oi} + candle shape ${v.shape} + size ${v.size} + sector ${x.scoring.boost}`;
}
function proposedLine(x) {
  if (!x.v2) return null;
  return h("div", { class: "meta proposed", title: proposedTitle(x) },
    `Proposed (testing): ${Math.round(x.v2.score)}, rank #${x.rank_v2} · hour OI ${Math.round(x.v2.hour_oi)} · day OI ${Math.round(x.v2.day_oi)} · shape ${Math.round(x.v2.shape)} · size ${Math.round(x.v2.size)} · sector ${x.scoring.boost}`);
}
function warnList(w) {
  return w && w.length ? h("ul", { class: "warns", "aria-label": "Warnings" }, w.map((t) => h("li", null, t))) : null;
}
function levelsBox(lv) {
  return h("div", { class: "lv" },
    h("div", null, h("span", null, "Entry"), h("b", null, fmt(lv.entry))),
    h("div", null, h("span", null, `Stop (${lv.stop_from || "stop"})`), h("b", null, fmt(lv.stop))),
    h("div", null, h("span", null, "Target 1:2"), h("b", null, fmt(lv.target))));
}
function part(label, v, txt) {
  return h("div", null, h("span", null, label), h("span", { class: "bar" }, h("b", { style: `width:${Math.max(0, Math.min(100, v || 0))}%` })), h("em", null, txt));
}
function pageHead(title, sub) {
  return h("div", { class: "page-head" }, h("h1", null, title), sub ? h("p", null, sub) : null);
}

// ------------------------------------------------------------------ tab 2: index analysis
/* F&O Index Screener (6 Dec 2026, his request): the old "F&O index analysis" tab on top and, for the selected index,
   the suggested trades (old "Suggested index trades" tab) at the bottom, tied to the Greeks reading. */
async function viewIndex(app) {
  const [d, sig, histAll, eventsAll] = await Promise.all([doc("index_dashboard"), doc("swing_signals").catch(() => null),
    swingHistory().catch(() => []), swingEvents().catch(() => [])]);
  if (!d) return render(app, pageHead("F&O Index Screener", null), h("p", { class: "empty" }, "No snapshot yet. Snapshots run every 15 minutes in market hours."),
    sig ? indexTradesSection(sig, histAll, eventsAll, state.idx, sig) : null);
  const cards = d.cards || [];
  const cur = cards.find((c) => c.symbol === state.idx) || cards[0];
  const pick = (sym) => { state.idx = sym; store("desk-idx", sym); route(); };

  const cardEls = cards.map((c) => h("button", { class: "icard", type: "button", "aria-pressed": String(c.symbol === state.idx), onclick: () => pick(c.symbol) },
    h("div", { class: "k" }, h("span", null, c.symbol), h("span", { class: sign(c.pchange) }, pct(c.pchange))),
    h("div", { class: "v" }, fmt(c.spot)),
    h("div", { class: "x" }, `PCR ${isNum(c.pcr) ? c.pcr.toFixed(2) : "–"} (${c.pcr_kind})`, h("br"),
      c.fut ? `${c.fut.state}` : "No futures feed", h("br"),
      `Swing: ${c.signal === "LONG" ? "Breakout ↑" : c.signal === "SHORT" ? "Breakdown ↓" : "No breakout"}`)));
  if (d.vix) cardEls.push(h("div", { class: "icard", style: "cursor:default" },
    h("div", { class: "k" }, h("span", null, "India VIX"), h("span", { class: sign(-d.vix.pchange) }, pct(d.vix.pchange))),
    h("div", { class: "v" }, fmt(d.vix.last)),
    h("div", { class: "x" }, "Implied volatility of NIFTY options; rising VIX = more fear")));

  const banners = (d.warnings || []).map((w) => h("div", { class: `banner ${w.kind}` }, h("b", null, w.kind === "squeeze" ? "Squeeze risk. " : "Expiry. "), w.text));

  // intraday trend scale for the selected index (every index since 10 Nov 2026; older snapshots had NIFTY only)
  const trends = d.trends || (d.trend ? { NIFTY: d.trend } : {});
  const t = trends[cur.symbol];
  let trendPanel;
  if (t) {
    const posPct = ((Math.max(-5, Math.min(5, t.score)) + 5) / 10) * 100;
    const kind = t.chain === "monthly" ? "Monthly" : "Weekly";
    const exp = t.expiry ? ` (expiry ${t.expiry})` : "";
    const src = t.has_futures === false
      ? `${kind} chain${exp}, as of ${when(t.ts)}. No public futures feed, so the futures factor is 0.`
      : `${kind} chain${exp} plus futures, as of ${when(t.ts)}.`;
    const slow = t.chain === "monthly" ? " Monthly expiries only: monthly OI moves slower during the day, so readings are usually weaker than on a weekly chain." : "";
    trendPanel = h("div", { class: "panel" },
      h("h2", null, `${cur.symbol} intraday trend scale`),
      h("p", { class: "sub" }, `${src} Five factors from −1 to +1; zones at ±1 (mild), ±2 (moderate), ±3.5 (strong). A trend score, not a probability.${slow}`),
      h("div", { class: "zone" }, `${t.zone} (${t.score >= 0 ? "+" : ""}${t.score} of ±5)`),
      h("div", { class: "scale" }, h("div", { class: "track" }, Array.from({ length: 7 }, () => h("i"))),
        h("div", { class: "marker", style: `left:${posPct}%` }),
        h("div", { class: "ends" }, h("span", null, "Strong bearish"), h("span", null, "Neutral"), h("span", null, "Strong bullish"))),
      factorTable(t.factors));
  } else {
    trendPanel = h("div", { class: "panel" },
      h("h2", null, `${cur.symbol} intraday trend scale`),
      h("p", { class: "empty" }, d.trends ? `No trend scale for ${cur.symbol} in this snapshot (no option chain today).` : `The trend scale for ${cur.symbol} appears from the next 15-minute snapshot.`));
  }

  // charts for the selected index
  const ch = (d.charts || {})[cur.symbol] || {};
  const pcr = ch.pcr || {};
  const mon = pcr.monthly || [], wk = pcr.weekly || [];
  const keys = [...new Set([...mon.map((p) => p.ts), ...wk.map((p) => p.ts)])].sort();
  const mMap = Object.fromEntries(mon.map((p) => [p.ts, p.pcr])), wMap = Object.fromEntries(wk.map((p) => [p.ts, p.pcr]));
  const wComb = Object.fromEntries(wk.map((p) => [p.ts, p.combined]));
  const pcrSeries = [{ name: "Monthly PCR", values: keys.map((k) => mMap[k] ?? null), color: css("--s2") }];
  if (wk.length) pcrSeries.push({ name: "Weekly PCR", values: keys.map((k) => wMap[k] ?? null), color: css("--s1"), marks: keys.map((k) => wComb[k]) });
  const fo = ch.futures_oi || [];
  const lv = cur;
  const charts = h("div", { class: "charts" },
    chartCard(`${cur.symbol} PCR, hourly`, `Last snapshot in each market hour, last 30 days. Lines at 0.8 (bearish below) and 1.2 (bullish above).${wk.length ? " Diamonds: weekly PCR includes the next weekly on expiry eve." : ""}`,
      timeChart({ xs: keys, series: pcrSeries, refs: [{ y: 0.8, label: "0.8" }, { y: 1.2, label: "1.2" }], fmt: (v) => (isNum(v) ? v.toFixed(2) : "–"), tickFmt: (v) => v.toFixed(1) }),
      legend(pcrSeries.map((x) => [x.name, x.color]))),
    fo.length ? chartCard(`${cur.symbol} futures OI, hourly`, "Current + next month combined", timeChart({ xs: fo.map((p) => p.ts),
      series: [{ name: "Futures OI", values: fo.map((p) => p.oi), color: css("--s1") }],
      tipRows: (i) => [["Futures OI", compact(fo[i].oi), css("--s1")], ["Near-month price", fmt(fo[i].near_ltp)]] })) :
      chartCard(`${cur.symbol} futures OI`, "", h("p", { class: "empty" }, cur.symbol === "SENSEX" ? "No public BSE futures feed for SENSEX." : "No futures history yet.")),
    fo.length ? chartCard("Hourly change in futures OI", "Like-for-like on the same contracts, so an expiring contract is not read as OI being cut (faded bars span an expiry roll).",
      timeChart({ xs: fo.map((p) => p.ts), bars: true, series: [{ name: "OI change", values: fo.map((p) => p.change), marks: fo.map((p) => p.rolled) }],
        tipRows: (i) => [["OI change", isNum(fo[i].change) ? `${fo[i].change > 0 ? "+" : ""}${compact(fo[i].change)}` : "–"], ...(fo[i].rolled ? [["", "Expiry roll"]] : [])] })) : null);

  render(app, 
    pageHead("F&O Index Screener", `Snapshot ${when(d.ts)} · suggested trades for the selected index below`),
    banners.length ? h("div", null, banners) : null,
    h("div", { class: "cards" }, cardEls),
    h("div", { class: "grid-main" },
      h("div", { class: "panel" }, h("h2", null, `${cur.symbol}: levels and history`),
        h("div", { class: "stats" },
          stat("Support (max put OI)", fmt0(lv.support)), stat("Resistance (max call OI)", fmt0(lv.resistance)),
          stat("Max pain", fmt0(lv.max_pain)), stat("ATM IV", isNum(lv.atm_iv) ? `${lv.atm_iv.toFixed(1)}%` : "–"),
          stat("Futures", lv.fut ? lv.fut.state : "–", lv.fut ? `${pct(lv.fut.fut_pct)}, OI ${lv.fut.coi_total > 0 ? "+" : ""}${compact(lv.fut.coi_total)}` : null, "txt")),
        h("p", { class: "note" }, `${lv.pcr_kind === "weekly" ? "Weekly" : "Monthly"} chain, expiry ${lv.expiry || "–"}.`),
        charts),
      trendPanel),
    (d.problems || []).length ? h("p", { class: "note" }, `Data notes: ${d.problems.slice(0, 3).join("; ")}`) : null,
    indexTradesSection(sig, histAll, eventsAll, cur.symbol, sig));
}
function factorTable(factors) {
  return h("table", { class: "factors" },
    h("thead", null, h("tr", null, h("th", { class: "l" }, "Factor"), h("th", { class: "l" }, "Reading"), h("th", null, "Score"), h("th", { class: "l" }, "Read"))),
    h("tbody", null, (factors || []).map((f) => h("tr", null, h("td", { class: "l" }, f.factor), h("td", { class: "l" }, f.reading),
      h("td", { class: `score ${sign(f.score)}` }, `${f.score > 0 ? "+" : ""}${f.score}`), h("td", { class: "l muted" }, f.note)))));
}

// ------------------------------------------------------------------ tab 3: option chain
/* Greeks trend (Option chain tab, 22 Nov 2026): table greeks_hist, one row per chain per 15-minute snapshot. */
async function greeksHist(sym, expiry, since) {
  if (!LIVE) {
    const r = await fetch("sample/greeks_hist.json", { cache: "no-cache" });
    const all = r.ok ? await r.json() : [];
    return all.filter((x) => x.symbol === sym && String(x.expiry) === expiry && String(x.ts) >= since);
  }
  const { data, error } = await sb.from("greeks_hist").select("ts,spot,fwd,atm_iv,rr25,call_wall,put_wall,pin,vix,writer_net")
    .eq("symbol", sym).eq("expiry", expiry).gte("ts", since).order("ts").limit(2000);
  if (error) throw new Error(/greeks_hist|does not exist|schema cache/i.test(error.message)
    ? "the Greeks history table is not set up yet (run supabase/013_index_greeks.sql in Supabase)" : error.message);
  return data;
}
/* Wall events from the 15-minute Greeks history. Walls are re-picked around spot every snapshot,
   so a break is measured against the wall as it stood BEFORE the move:
   break_up      spot above the call wall of 2 snapshots earlier, at both of the last 2 snapshots
                 (held 30 minutes), after being at or below it
   reject_top    spot came within 0.12% of the call wall, then fell back 0.10% or more by the next snapshot
   break_down / reject_bottom: the mirror at the put wall. Shown on the chart only; no rule uses them. */
const WALL_TOUCH = 0.0012, WALL_TURN = 0.0010;
/* Sticky walls for the chart (26 Nov 2026, his request after NIFTY's put wall jumped 25,800 -> 25,500 -> 25,800
   whenever spot dipped a few points under 25,800). The engine picks walls strictly above / below spot each snapshot;
   on the chart only, a wall that spot has crossed by less than WALL_STICK is kept until spot is clearly past it.
   Display only: greeks_hist and the Suggested-index-trades engine keep the raw walls. */
const WALL_STICK = 0.003;
function stickyWalls(rows) {
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    const r = { ...rows[i] }, p = out[i - 1], sp = +r.spot;
    const same = p && String(p.ts).slice(0, 10) === String(r.ts).slice(0, 10);
    if (same && isNum(sp)) {
      const pw = +p.put_wall, cw = +p.call_wall;
      if (isNum(pw) && pw && sp < pw && sp >= pw * (1 - WALL_STICK) && !(+r.put_wall >= pw)) r.put_wall = pw;
      if (isNum(cw) && cw && sp > cw && sp <= cw * (1 + WALL_STICK) && !(+r.call_wall <= cw)) r.call_wall = cw;
    }
    out.push(r);
  }
  return out;
}
function wallEvents(rows) {
  const out = [], num = (v) => (isNum(+v) && v !== null ? +v : null);
  for (let i = 2; i < rows.length; i++) {
    const a = rows[i - 2], b = rows[i - 1], c = rows[i];
    if (String(a.ts).slice(0, 10) !== String(c.ts).slice(0, 10)) continue;     // events inside one session
    const s0 = num(a.spot), s1 = num(b.spot), s2 = num(c.spot), cw = num(a.call_wall), pw = num(a.put_wall);
    if ([s0, s1, s2].includes(null)) continue;
    const last = out[out.length - 1], recent = last && i - last.i < 3;
    if (cw && s0 <= cw && s1 > cw && s2 > cw && !(recent && last.kind === "break_up")) { out.push({ i, ts: c.ts, kind: "break_up", level: cw, spot: s2 }); continue; }
    if (pw && s0 >= pw && s1 < pw && s2 < pw && !(recent && last.kind === "break_down")) { out.push({ i, ts: c.ts, kind: "break_down", level: pw, spot: s2 }); continue; }
    const cw1 = num(b.call_wall), pw1 = num(b.put_wall);
    if (cw1 && cw1 - s1 <= s1 * WALL_TOUCH && s1 - s2 >= s1 * WALL_TURN && !(recent && last.kind === "reject_top")) out.push({ i: i - 1, ts: b.ts, kind: "reject_top", level: cw1, spot: s1 });
    else if (pw1 && s1 - pw1 <= s1 * WALL_TOUCH && s2 - s1 >= s1 * WALL_TURN && !(recent && last.kind === "reject_bottom")) out.push({ i: i - 1, ts: b.ts, kind: "reject_bottom", level: pw1, spot: s1 });
  }
  return out;
}
/* Greeks interpretation box (6 Dec 2026, his request; rule set v4 since 7 Dec 2026): what the v4 rules offer on the
   chosen expiry, with the market condition behind it (intraday range / flip, swing breakout), or "No trade" with the
   reason. Read straight from swing_signals (the engine's own ideas, checks and condition), so the box and the
   suggested trades never disagree. Intraday = weekly chain for NIFTY/SENSEX (monthly for the rest, which get no
   intraday ideas); swing = monthly. Display only, nothing is logged. */
const FAMILY = { strangle: "Short strangle (range day)", long_option: "Option buying",
  fut_hedge: "Futures + OTM option hedge", credit_spread: "Credit spread (rich premium)" };
const viewOf = (v) => v || null;
const famOf = (i) => FAMILY[i.strategy] || STRAT_NAME[i.strategy] || i.group;
const PREMIUM_WORD = { rich: "Rich premium", normal: "Normal premium", low: "Very low premium" };
/* market condition of a view: [label, css class, note] */
function condOf(mode, v) {
  if (!v && mode === "swing") return ["No swing view", "muted", "No monthly option chain in this snapshot."];
  if (mode === "swing") {
    const st = v.swing_setup || {};
    const lab = { breakout_up: "Swing breakout ↑", breakdown: "Swing breakdown ↓", stale: "Breakout too old", thin: "Breakout, reward too small",
      failed: "Breakout failed", none: "No hourly breakout", no_data: "No hourly data", wait_915: "09:15 breakout: waiting for 15-min confirmation",
      tight: "Breakout, stop too close", failed_915: "09:15 breakout not confirmed", fo_wait: "09:15 breakout: F&O data not confirming" }[st.state] || "No hourly breakout";
    return [lab, st.state === "breakout_up" ? "pos" : st.state === "breakdown" ? "neg" : "muted", st.note || ""];
  }
  const rg = (v || {}).regime;
  if (!rg) return ["Intraday: not traded", "muted", "Only monthly options for this index: it gets swing ideas (hourly breakouts) only."];
  const lab = { range: "Range day: sell premium", flip: !rg.flip_side ? "VIX spike, direction unclear: wait" : rg.flip_kind === "vix" ? `VIX spike, market ${rg.flip_side > 0 ? "up ↑" : "down ↓"}: directional` : `Range broke ${rg.flip_side > 0 ? "up ↑" : "down ↓"}: directional`, early: "Before 9:30" }[rg.state] || rg.state;
  return [lab, rg.state === "range" ? "pos" : rg.state === "flip" && rg.flip_side ? (rg.flip_side > 0 ? "pos" : "neg") : "muted", rg.note || ""];
}
function picksOf(v) {
  const ok = ((v && v.ideas) || []).filter((i) => i.ok).sort((a, b) => b.fit - a.fit);
  const best = ok[0] || null;
  return { ok, best, second: best ? ok.find((i) => i !== best && famOf(i) !== famOf(best)) || null : null };
}
function greeksRead(sym, expiry, sig, chains, onlyMode = null) {
  const head = h("div", { class: "section-head", style: "margin-top:4px" }, h("h3", { style: "margin:0" }, "What the Greeks favour"),
    h("p", null, sig ? `Rules v4 · ${when(sig.ts)}` : "Rules v4"));
  if (!sig || !sig.views) return h("div", { class: "panel read-box" }, head, h("p", { class: "empty" }, "No suggested-trades snapshot yet."));
  if (!isV4(sig)) return h("div", { class: "panel read-box" }, head, h("p", { class: "empty" }, "Waiting for the first snapshot under rule set v4 (market hours, from 9:15 am); the last one was made by the old engine."));
  const HOLD = { intraday: "Intraday (square off by 3:15 pm)", swing: "Swing (up to 3 sessions)" };
  const views = ["intraday", "swing"].filter((m) => !onlyMode || m === onlyMode).map((m) => [m, viewOf(((sig.views || {})[m] || {})[sym])])
    .filter(([, v]) => v && String(v.expiry).slice(0, 10) === String(expiry).slice(0, 10));
  if (!views.length) {
    const own = ["intraday", "swing"].map((m) => [m, viewOf(((sig.views || {})[m] || {})[sym])]).filter(([, v]) => v && v.expiry);
    return h("div", { class: "panel read-box" }, head,
      h("p", { class: "note" }, `The engine reads ${sym} on ${own.map(([m, v]) => `${dayLabel(v.expiry)} (${m})`).join(" and ") || "another expiry"}, not on this one.`),
      own.length ? h("div", { class: "btn-row" }, own.map(([m, v]) => (chains || []).some((x) => x.expiry === v.expiry)
        ? h("button", { class: "btn small", type: "button", onclick: () => { state.ocExp = v.expiry; route(); } }, `Show ${dayLabel(v.expiry)} (${m})`) : null)) : null);
  }
  const fam = famOf;
  const block = ([mode, v]) => {
    const { best, second } = picksOf(v);
    const pb = v.playbook || {}, vol = v.vol || {}, gm = v.gamma || {};
    const [cLab, cCls, cNote] = condOf(mode, v);
    const prem = v.premium || {};
    // why nothing passes: the most common failed checks across the ideas
    const fails = {};
    (v.ideas || []).forEach((i) => (i.checks || []).filter((c) => !c.ok).forEach((c) => { fails[c.text] = (fails[c.text] || 0) + 1; }));
    const topFails = Object.entries(fails).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([t]) => t);
    const pick = (label, i) => h("div", { class: "read-pick" }, h("span", { class: "read-label" }, label),
      h("b", null, fam(i)), h("div", { class: "note" }, `${i.name} · fit ${i.fit}`), h("div", { class: "note" }, i.why));
    return h("div", { class: "read-mode" },
      h("div", { class: "read-top" }, h("b", null, HOLD[mode]), h("span", { class: cCls }, cLab)),
      !(v.ideas || []).length ? h("div", { class: "read-picks" }, h("div", { class: "read-pick" }, h("span", { class: "read-label" }, "Now"), h("b", { class: "muted" }, "No trade"),
        h("div", { class: "note" }, cNote))) :
      best ? h("div", { class: "read-picks" }, pick("Main", best), second ? pick("Alternative", second) : null)
        : h("div", { class: "read-picks" }, h("div", { class: "read-pick" }, h("span", { class: "read-label" }, "Best fit"), h("b", { class: "neg" }, "No trade"),
            topFails.length ? h("div", { class: "note" }, `Why: ${topFails.join("; ")}.`) : null)),
      h("ul", { class: "read-why" },
        best || !(v.ideas || []).length ? null : h("li", null, h("b", null, "Condition: "), cNote),
        h("li", null, h("b", null, "Premium: "), `${PREMIUM_WORD[prem.level] || "–"}. `, prem.note || ""),
        h("li", null, h("b", null, "Volatility: "), `${VOL_WORD[vol.state] || "–"}, ${vol.trend || "steady"}. `, vol.note || ""),
        h("li", null, h("b", null, "Gamma: "), `${GAMMA_WORD[gm.regime] || gm.regime || "–"}. `, gm.note || ""),
        h("li", null, h("b", null, "Volatility playbook (for reading; v4 does not use it): "), pb.label ? `${pb.label}. ` : "", pb.note || "–", ` Long-volatility triggers ${pb.n_triggers ?? 0} of 4 (needs ${pb.need ?? 2})${(pb.triggers || []).length ? `: ${pb.triggers.join("; ")}` : ""}.`)));
  };
  return h("div", { class: "panel read-box" }, head, views.map(block),
    h("p", { class: "note", style: "margin:8px 0 0" }, "Same engine as the suggested trades on the F&O Index Screener tab: legs, Greeks and exits are there. Rule set v4 is new (7 Dec 2026; thresholds from a 3-year backtest with options priced from India VIX); judge it in the Index Track Record before trading on it."));
}

function greeksTrend(sym, expiry, rows, err, read) {
  const range = state.gtRange || "today";
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Range" }, [["today", "Latest session"], ["5d", "Last 5 sessions"]].map(([k, l]) =>
    h("button", { type: "button", "aria-pressed": String(range === k), onclick: () => { state.gtRange = k; route(); } }, l)));
  const head = h("div", { class: "section-head", style: "margin-top:8px" }, h("h2", null, `Greeks trend · ${sym} ${dayLabel(expiry)}`),
    h("p", null, "From the option chain every 15 minutes (Black-76; see Readme)"));
  if (err) return h("section", null, head, read, h("div", { class: "banner" }, `Could not load: ${err}`));
  if (!rows.length) return h("section", null, head, read, h("div", { class: "filters" }, seg),
    h("p", { class: "empty" }, "No Greeks readings for this expiry yet: they start with the first 15-minute snapshot after supabase/013_index_greeks.sql is run."));
  rows = stickyWalls(rows);
  const xs = rows.map((r) => r.ts);
  const col = (k) => rows.map((r) => (isNum(r[k]) ? +r[k] : null));
  const last = rows[rows.length - 1], first = rows[0];
  const chg = (k, d = 2) => (isNum(last[k]) && isNum(first[k]) ? `${last[k] - first[k] >= 0 ? "+" : ""}${(last[k] - first[k]).toFixed(d)}` : "–");
  const cSpot = css("--s1"), cCall = css("--q-lagging"), cPut = css("--q-leading"), cPin = css("--q-weakening"), cIv = css("--s2"), cVix = css("--s1");
  const base = { xs, timeTicks: range === "today", height: 170 };
  const events = wallEvents(rows);
  const evStyle = { break_up: ["up", cPut, "Break above call wall"], break_down: ["down", cCall, "Break below put wall"],
    reject_top: ["ring", cCall, "Rejected at call wall"], reject_bottom: ["ring", cPut, "Bounced at put wall"] };
  const markers = events.map((e) => ({ i: e.i, v: e.spot, shape: evStyle[e.kind][0], color: evStyle[e.kind][1], label: `${evStyle[e.kind][2]} ${fmt0(e.level)}` }));
  const evList = events.length ? h("div", { class: "note", style: "margin-top:8px" }, h("b", null, "Events: "),
    events.slice(-6).reverse().map((e, k) => h("span", null, k ? " · " : "", `${when(e.ts)} ${evStyle[e.kind][2].toLowerCase()} ${fmt0(e.level)}`))) :
    h("p", { class: "note", style: "margin-top:8px" }, "No wall breaks or rejections in this range.");
  const charts = h("div", { class: "charts" },
    chartCard("Spot and gamma walls", "Call wall = largest call gamma × OI above spot (ceiling); put wall = the same below (floor); pin = largest total. A wall spot has crossed by less than 0.3% is kept until spot is clearly past it. ▲▼ = spot held beyond the earlier wall for 2 snapshots (breakout); ○ = touched a wall and turned back.",
      timeChart({ ...base, series: [{ name: "Spot", values: col("spot"), color: cSpot }, { name: "Call wall", values: col("call_wall"), color: cCall },
        { name: "Put wall", values: col("put_wall"), color: cPut }, { name: "Pin", values: col("pin"), color: cPin }], fmt: (v) => fmt0(v), markers }),
      legend([["Spot", cSpot], ["Call wall", cCall], ["Put wall", cPut], ["Pin", cPin]]),
      h("div", { class: "legend", style: "margin-top:4px" },
        h("span", null, h("b", { style: `color:${cPut}` }, "▲ "), "break above call wall"), h("span", null, h("b", { style: `color:${cCall}` }, "▼ "), "break below put wall"),
        h("span", null, h("b", { style: `color:${cCall}` }, "○ "), "rejected at call wall"), h("span", null, h("b", { style: `color:${cPut}` }, "○ "), "bounced at put wall")),
      evList),
    chartCard("ATM IV and India VIX", `Rising = options getting dearer (fear or demand); falling = premium melting. ATM IV ${chg("atm_iv")} vol pts over the range.`,
      timeChart({ ...base, series: [{ name: "ATM IV %", values: col("atm_iv"), color: cIv }, { name: "India VIX", values: col("vix"), color: cVix }],
        fmt: (v) => (isNum(v) ? v.toFixed(2) : "–"), tickFmt: (v) => v.toFixed(1) }),
      legend([["ATM IV %", cIv], ["India VIX", cVix]])),
    chartCard("25-delta put skew", `Put IV − call IV at delta 0.25, vol points. Rising = downside protection in demand (bearish tilt); falling = calm or bullish. Change ${chg("rr25")}.`,
      timeChart({ ...base, series: [{ name: "Put skew", values: col("rr25"), color: cIv }],
        fmt: (v) => (isNum(v) ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}` : "–"), tickFmt: (v) => v.toFixed(1) })),
    chartCard("Writers' net delta", `All open OI read as written, −1 to +1. Above 0 = put writing outweighs call writing (writers want the index to hold up); below 0 = the reverse. Change ${chg("writer_net")}.`,
      timeChart({ ...base, series: [{ name: "Writers' net delta", values: col("writer_net"), color: cSpot }], refs: [{ y: 0, label: "0" }],
        fmt: (v) => (isNum(v) ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}` : "–"), tickFmt: (v) => v.toFixed(1) })));
  return h("section", null, head, read, h("div", { class: "filters" }, seg),
    h("div", { class: "stats" },
      stat("ATM IV", isNum(last.atm_iv) ? `${(+last.atm_iv).toFixed(1)}%` : "–", `${chg("atm_iv")} over the range`),
      stat("25Δ put skew", isNum(last.rr25) ? `${last.rr25 >= 0 ? "+" : ""}${(+last.rr25).toFixed(2)}` : "–", `${chg("rr25")} over the range`),
      stat("Gamma walls", `${fmt0(last.put_wall)} / ${fmt0(last.call_wall)}`, `Pin ${fmt0(last.pin)}`),
      stat("Writers' net delta", isNum(last.writer_net) ? `${last.writer_net >= 0 ? "+" : ""}${(+last.writer_net).toFixed(2)}` : "–", `${chg("writer_net")} over the range`)),
    h("div", { class: "panel" }, charts));
}

async function viewChain(app) {
  const [d, sig] = await Promise.all([doc("option_chains"), doc("swing_signals").catch(() => null)]);
  if (!d) return render(app, pageHead("Option chain", null), h("p", { class: "empty" }, "No snapshot yet."));
  const list = d.chains[state.ocSym] || [];
  let c = list.find((x) => x.expiry === state.ocExp) || list[0];
  const cols = d.columns;
  const ix = Object.fromEntries(cols.map((k, i) => [k, i]));
  const symSel = h("select", { onchange: (e) => { state.ocSym = e.target.value; state.ocExp = null; route(); } },
    SYMS.map((k) => h("option", { selected: k === state.ocSym || null }, k)));
  const expSel = h("select", { onchange: (e) => { state.ocExp = e.target.value; route(); } },
    list.map((x) => h("option", { value: x.expiry, selected: x === c || null }, `${dayLabel(x.expiry)} (${x.kind}, ${x.dte}d)`)));
  if (!c) return render(app, pageHead("Option chain", null), h("div", { class: "filters" }, symSel), h("p", { class: "empty" }, "No chain for this index yet."));
  const rows = c.rows;
  const atmI = rows.reduce((b, r, i) => (Math.abs(r[0] - c.spot) < Math.abs(rows[b][0] - c.spot) ? i : b), 0);
  const shown = state.ocAll ? rows : rows.slice(Math.max(0, atmI - 12), atmI + 13);
  const maxOI = Math.max(...shown.map((r) => Math.max(r[ix.ce_oi], r[ix.pe_oi])), 1);
  const cell = (r, k, side) => {
    const v = r[ix[k]];
    if (k.endsWith("_oi") && !k.endsWith("coi")) {
      return h("td", { class: `cell ${side} ${(side === "ce" && r[0] === c.resistance) || (side === "pe" && r[0] === c.support) ? "wall" : ""}` },
        h("span", { class: "b", style: `width:${(v / maxOI) * 100}%` }), h("span", null, compact(v)));
    }
    if (k.endsWith("coi")) return h("td", { class: `${side} ${sign(v)}` }, v ? `${v > 0 ? "+" : ""}${compact(v)}` : "–");
    if (k.endsWith("iv")) return h("td", { class: side }, v ? v.toFixed(1) : "–");
    return h("td", { class: side }, v ? fmt(v) : "–");
  };
  const table = h("table", { class: "oc" },
    h("thead", null,
      h("tr", null, h("th", { colspan: 4 }, "Calls"), h("th", null, ""), h("th", { colspan: 4 }, "Puts")),
      h("tr", null, ["OI", "Chg OI", "LTP", "IV", "Strike", "IV", "LTP", "Chg OI", "OI"].map((x) => h("th", null, x)))),
    h("tbody", null, shown.map((r) => {
      const k = r[0], isAtm = k === rows[atmI][0];
      return h("tr", { class: `${isAtm ? "atm" : ""} ${k < c.spot ? "itm-ce" : "itm-pe"}` },
        cell(r, "ce_oi", "ce"), cell(r, "ce_coi", "ce"), cell(r, "ce_ltp", "ce"), cell(r, "ce_iv", "ce"),
        h("td", { class: "k" }, fmt0(k)),
        cell(r, "pe_iv", "pe"), cell(r, "pe_ltp", "pe"), cell(r, "pe_coi", "pe"), cell(r, "pe_oi", "pe"));
    })));
  // last 5 market days; "Latest session" keeps only the newest day present (weekends and holidays show the last session)
  let since = istDate();
  for (let k = 0; k < 6; k++) since = prevMarketDay(since);
  let gRows = [], gErr = null;
  try { gRows = await greeksHist(state.ocSym, c.expiry, since); } catch (e) { gErr = e.message; }
  if ((state.gtRange || "today") === "today" && gRows.length) {
    const lastDay = String(gRows[gRows.length - 1].ts).slice(0, 10);
    gRows = gRows.filter((r) => String(r.ts).slice(0, 10) === lastDay);
  } else if (gRows.length) {
    const days = [...new Set(gRows.map((r) => String(r.ts).slice(0, 10)))].slice(-5);
    gRows = gRows.filter((r) => String(r.ts).slice(0, 10) >= days[0]);
  }
  const ceT = rows.reduce((a, r) => a + r[ix.ce_oi], 0), peT = rows.reduce((a, r) => a + r[ix.pe_oi], 0);
  const ceC = rows.reduce((a, r) => a + r[ix.ce_coi], 0), peC = rows.reduce((a, r) => a + r[ix.pe_coi], 0);
  render(app, 
    pageHead("Option chain", `Snapshot ${when(c.ts)}`),
    h("div", { class: "filters" }, h("span", { class: "filter-label" }, "Index"), symSel, h("span", { class: "filter-label" }, "Expiry"), expSel,
      h("label", { class: "toggle" }, h("input", { type: "checkbox", checked: state.ocAll || null, onchange: (e) => { state.ocAll = e.target.checked; route(); } }), "All strikes")),
    greeksTrend(state.ocSym, c.expiry, gRows, gErr, greeksRead(state.ocSym, c.expiry, sig, list)),
    h("div", { class: "section-head", style: "margin-top:22px" }, h("h2", null, `Option chain · ${state.ocSym} ${dayLabel(c.expiry)}`), h("p", null, `Snapshot ${when(c.ts)}`)),
    h("div", { class: "stats", style: "margin-top:12px" },
      stat("Spot", fmt(c.spot), `ATM ${fmt0(rows[atmI][0])}`),
      stat("PCR (total OI)", isNum(c.pcr) ? c.pcr.toFixed(2) : "–", `Change-in-OI PCR ${ceC > 0 ? (peC / ceC).toFixed(2) : "–"}`),
      stat("Support / resistance", `${fmt0(c.support)} / ${fmt0(c.resistance)}`, "Max put OI below / max call OI above"),
      stat("Max pain", fmt0(c.max_pain), `${c.dte} days to expiry`),
      stat("ATM IV", isNum(c.atm_iv) ? `${c.atm_iv.toFixed(1)}%` : "–", `Calls ${compact(ceT)} / puts ${compact(peT)} OI`)),
    h("div", { class: "panel" }, h("p", { class: "sub" }, "Shaded bars show OI relative to the largest on screen; outlined cells are the support and resistance walls; the thick line marks the ATM strike."),
      h("div", { class: "table-scroll" }, table)));
}

// ------------------------------------------------------------------ tab 4: suggested index trades
// 22 Nov 2026: Greeks + price engine (desk/edge.py, desk/strategies.py) replaces the old 5-factor score.
// Swing / Intraday dropdown; all 5 indices in both. Every idea that passes its checks is logged in the
// Index Track Record; "I took this trade" saves it to My Index Trades.
const IDX_SESSIONS = 5;
const legText = (l) => `${l.action === "BUY" ? "Buy" : "Sell"} ${l.type === "FUT" ? "futures" : `${fmt0(l.strike)} ${l.type}`}${l.synthetic ? " (synthetic)" : ""} @ ${fmt(l.ltp ?? l.entry)}${isNum(l.delta) && l.type !== "FUT" ? ` · Δ ${l.delta >= 0 ? "+" : ""}${l.delta.toFixed(2)}` : ""}`;
const VOL_WORD = { cheap: "Cheap", normal: "Normal", rich: "Rich" };
const GAMMA_WORD = { range: "Range (pinning)", breakout_up: "Breakout up", breakout_down: "Breakout down", open: "Open" };
const STRAT_NAME = { long_option: "Option buying", debit_spread: "Debit spread", credit_spread: "Credit spread",
  fut_protect: "Futures + protective option", fut_cover: "Futures + covered option", fut_collar: "Futures collar", iron_condor: "Iron condor",
  strangle_dh: "Short strangle, delta-hedged", straddle_dh: "Long straddle, delta-hedged", iron_fly: "Iron fly",
  strangle: "Short strangle", fut_hedge: "Futures + OTM hedge", short_strangle: "Short strangle", futures_hedge: "Futures + OTM hedge" };

function edgeFactorTable(factors) {
  return h("table", { class: "factors" },
    h("thead", null, h("tr", null, h("th", { class: "l" }, "Factor"), h("th", { class: "l" }, "Reading"), h("th", null, "Value"), h("th", null, "Weight"), h("th", null, "Points"), h("th", { class: "l" }, "Read"))),
    h("tbody", null, (factors || []).map((f) => h("tr", null, h("td", { class: "l" }, f.factor), h("td", { class: "l" }, f.reading),
      h("td", { class: `score ${sign(f.value)}` }, isNum(f.value) ? `${f.value > 0 ? "+" : ""}${f.value.toFixed(2)}` : "–"),
      h("td", null, f.weight), h("td", { class: `score ${sign(f.points)}` }, isNum(f.points) ? `${f.points > 0 ? "+" : ""}${f.points.toFixed(1)}` : "not used"),
      h("td", { class: "l muted" }, f.note)))));
}

function ideaRows(view, lots, took) {
  const lot = lots[view.symbol];
  const rs = (v, word = "Open") => (isNum(v) ? (lot ? inr(v * lot) : fmt(v)) : word);
  const list = view.ideas || [];
  if (!list.length) return h("p", { class: "empty" }, `No idea now. ${condOf(view.mode, view)[2]}`);
  return h("div", { class: "table-scroll" }, h("table", { class: "ideas-tbl" },
    h("thead", null, h("tr", null, ["Idea", "Legs", "Net", "Greeks per lot", "Max profit / loss", "Check"].map((c, i) => h("th", { class: [0, 1, 5].includes(i) ? "l" : null }, c)))),
    h("tbody", null, list.map((i) => {
      const failed = (i.checks || []).filter((c) => !c.ok);
      const g = i.greeks || {};
      const best = i.ok && i.role === "main";
      return h("tr", { style: `cursor:default${i.ok ? "" : ";opacity:.62"}` },
        h("td", { class: "l name", style: "min-width:220px;max-width:330px;white-space:normal" }, i.name, best ? h("span", { class: "flag fno" }, "Main") : i.role === "alternative" ? h("span", { class: "flag" }, "Alternative") : null, h("small", null, `${i.group} · fit ${i.fit}`), h("small", null, i.why),
          h("small", null, h("b", null, "Exit: "), i.exit),
          i.rules && isNum(i.rules.stop_pnl) && lot ? h("small", null, isNum(i.rules.target_pnl) ? `≈ stop ${inr(i.rules.stop_pnl * lot)} / target ${inr(i.rules.target_pnl * lot)} per lot`
            : `≈ stop ${inr(i.rules.stop_pnl * lot)} per lot (30% of the credit), or earlier on the condition flip`) : null),
        h("td", { class: "l", style: "font-size:13px;min-width:190px" }, (i.legs || []).map((l) => h("div", null, legText(l)))),
        h("td", null, fmt(i.net), h("small", null, i.net_kind), lot ? h("small", null, inr(i.net * lot)) : null),
        h("td", { style: "white-space:nowrap" }, h("div", null, `Δ ${g.delta >= 0 ? "+" : ""}${fmt(g.delta, 2)} lot`), h("small", null, `Θ ${lot ? inr(g.theta * lot) : fmt(g.theta)}/day`), h("small", null, `Vega ${lot ? inr(g.vega * lot) : fmt(g.vega)}/vol pt`)),
        h("td", null, `${rs(i.max_profit)} / ${rs(i.max_loss, "no cap")}`, h("small", null, lot ? `per lot of ${lot}` : "per unit"),
          i.strategy === "strangle" ? h("small", { class: "neg" }, "Naked short options: loss not capped by wings") : null,
          (i.breakeven || []).length ? h("small", null, `Breakeven ${(i.breakeven || []).map(fmt0).join(" / ")}`) : null),
        h("td", { class: "l" }, h("span", { class: i.ok ? "pos" : "neg" }, i.ok ? "Passes" : "Fails"),
          failed.map((c) => h("small", { class: "neg" }, c.text)),
          h("details", null, h("summary", { class: "note", style: "cursor:pointer" }, "All checks"),
            (i.checks || []).map((c) => h("div", { class: "note" }, `${c.ok ? "✓" : "✗"} ${c.text}`))),
          h("button", { class: "btn small", style: "margin-top:6px", type: "button", onclick: () => took(view, i) }, "I took this trade")));
    }))));
}

const ENGINE_START = "2026-11-23";   // first market day of the Greeks engine; older rows used the 5-factor score (±5)
/* Top 5 index ideas across all indices (7 Dec 2026, his request: same look as the stock screener's Top 5, with a
   Swing / Intraday box by the name). Only ideas that pass their checks; one card per trade (the main structure, the
   alternative as a line inside). Ranked by backtest strength (his choice): swing breakout (futures + 0.20Δ hedge PF 1.11
   over 3 years) > intraday strangle on rich premium > on normal premium > directional after a flip (unproven); ties
   by reward vs risk (swing) or freshness (flip). */
const TOP_GROUP = { swing: [1, "Swing breakout · backtest PF 1.11 with the 0.20Δ hedge (3 years)"], rich: [2, "Range day, rich premium · backtest +₹797 a day"],
  normal: [3, "Range day, normal premium · backtest ≈ flat"], directional: [4, "After a flip · unproven in the backtest"] };
const testOnly = () => h("span", { class: "flag warn", title: "Swing is being tested, not traded: 1 of the first 8 breakouts won (review of 24 Dec 2026). Still logged in the Index Track Record." }, "Test only");
const V4_STRATS = new Set(["strangle", "long_option", "fut_hedge", "credit_spread"]);
const isV4 = (d) => !!d && d.engine === "regime-v4";      // snapshots from the old engines carry v1 ideas
function indexTop(views, lots, took, pickSym, v4 = true) {
  if (!v4) return h("section", null, h("div", { class: "section-head", style: "margin-top:6px" }, h("h3", { style: "margin:0" }, "Top 5 index ideas (all indices)")),
    h("p", { class: "empty" }, "Waiting for the first snapshot under rule set v4: it runs in market hours (from 9:15 am). The last snapshot was made by the old engine, so its ideas are not shown."));
  const cards = [];
  ["swing", "intraday"].forEach((mode) => Object.values((views || {})[mode] || {}).forEach((v) => {
    const ok = (v.ideas || []).filter((i) => i.ok && V4_STRATS.has(i.strategy));
    if (!ok.length || (mode === "swing" && !(v.swing_setup || {}).side) || (mode === "intraday" && !v.regime)) return;
    const main = ok.find((i) => i.role === "main") || ok[0];
    const alt = ok.find((i) => i !== main);
    const st = v.swing_setup || {}, rg = v.regime || {};
    const kind = mode === "swing" ? "swing" : main.strategy === "strangle" ? ((v.premium || {}).level === "rich" ? "rich" : "normal") : "directional";
    const tie = kind === "swing" ? (st.risk ? st.reward / st.risk : 0) : kind === "directional" ? -(rg.flip_age || 0) : ((v.premium || {}).level === "rich" ? 1 : 0);
    cards.push({ v, mode, main, alt, kind, grp: TOP_GROUP[kind][0], tie });
  }));
  cards.sort((a, b) => a.grp - b.grp || b.tie - a.tie);
  const top = cards.slice(0, 5);
  const box = (mode) => h("span", { class: `mode-box ${mode}`, title: mode === "swing" ? "Swing: monthly futures / options, up to 3 sessions" : "Intraday: weekly options, square off by 3:15 pm" },
    mode === "swing" ? "Swing" : "Intraday");
  const legsTxt = (i) => (i.legs || []).map((l) => `${l.action === "BUY" ? "Buy" : "Sell"} ${l.type === "FUT" ? "futures" : `${fmt0(l.strike)} ${l.type}`}${l.synthetic ? " (synthetic)" : ""} @ ${fmt(l.ltp)}${isNum(l.oi) && l.type !== "FUT" && !l.synthetic ? ` (Δ ${Math.abs(l.delta).toFixed(2)}, OI ${fmt0(l.oi)})` : ""}`).join(" · ");
  const card = (c, k) => {
    const { v, mode, main, alt } = c, lot = lots[v.symbol], r = main.rules || {}, st = v.swing_setup || {}, rg = v.regime || {};
    const side = main.bias === "LONG" ? "LONG" : main.bias === "SHORT" ? "SHORT" : null;
    const sub = mode === "swing"
      ? `Hourly ${st.side > 0 ? "breakout above" : "breakdown below"} a ${st.base_height ? "20-candle" : ""} base · candle ${String(st.candle_ts || "").slice(11, 16)}, enter at the next snapshot`
      : main.strategy === "strangle" ? `Range day, ${(v.premium || {}).level} premium · enter 9:30–10:30`
      : `${rg.flip_kind === "vix" ? "VIX spike, market" : "Range broke"} ${rg.flip_side > 0 ? "up" : "down"} at ${String(rg.flip_ts || "").slice(11, 16)} · ${rg.flip_reason || ""}`;
    const lv = main.strategy === "strangle"
      ? h("div", { class: "lv" },
          h("div", null, h("span", null, "Credit"), h("b", null, fmt(main.net)), lot ? h("small", null, inr(main.net * lot)) : null),
          h("div", null, h("span", null, "Stop (30%)"), h("b", null, lot ? inr(r.stop_pnl * lot) : fmt(r.stop_pnl))),
          h("div", null, h("span", null, "Exit band"), h("b", null, r.exit_band ? `${fmt0(r.exit_band[0])}–${fmt0(r.exit_band[1])}` : "–")))
      : h("div", { class: "lv" },
          h("div", null, h("span", null, "Spot now"), h("b", null, fmt(v.spot))),
          h("div", null, h("span", null, mode === "swing" ? "Stop (candle)" : "Stop (0.5× EM)"), h("b", null, fmt(r.spot_stop))),
          h("div", null, h("span", null, mode === "swing" ? "Target (base height)" : "Target 1.5×"), h("b", null, fmt(r.spot_target))));
    const risk = Math.abs((r.spot_stop || 0) - v.spot), rew = Math.abs((r.spot_target || 0) - v.spot);
    return h("div", { class: "idea top" },
      h("h3", null, h("span", null, h("span", { class: "rank" }, `#${k + 1}`), " ", v.symbol, " ", chartLink(v.symbol, "fut", mode === "swing" ? "60" : "15"), " ", box(mode), mode === "swing" ? [" ", testOnly()] : null),
        h("small", null, `${mode === "swing" ? "monthly" : "weekly"} ${dayLabel(v.expiry)} (${v.dte}d)`)),
      h("div", { class: "btn-row" }, side ? sideTag(side) : h("span", { class: "side none" }, h("i"), "Neutral (range)"),
        h("span", { class: "meta" }, sub)),
      h("div", { class: `trade-name ${side === "LONG" ? "long" : side === "SHORT" ? "short" : "neutral"}` }, main.name),
      lot ? h("div", { class: "btn-row" }, h("span", { class: "flag fno" }, `lot ${lot}`)) : null,
      lv,
      h("div", { class: "meta" }, legsTxt(main)),
      mode === "swing" ? h("div", { class: "meta" }, `Base ${fmt0(st.base_low)}–${fmt0(st.base_high)} (height ${fmt0(st.base_height)}${isNum(st.base_adr) ? `, ${st.base_adr}× the daily range` : ""}); reward ${fmt0(rew)} vs risk ${fmt0(risk)} from here (${risk ? (rew / risk).toFixed(1) : "–"}×).`)
        : main.strategy === "strangle" ? h("div", { class: "meta" }, `Premium: ${(v.premium || {}).note || "–"}. Naked: closed when the day flips (spot leaves the band or India VIX passes ${r.exit_vix ?? "–"}), at a 30% loss or 3:15 pm.`)
        : h("div", { class: "meta" }, `Reward ${fmt0(rew)} vs risk ${fmt0(risk)} on spot; square off by 3:15 pm.`),
      alt ? h("div", { class: "meta" }, h("b", null, "Alternative: "), `${legsTxt(alt)}${alt.strategy === "long_option" && mode === "swing" ? "; also exits when the premium doubles" : alt.strategy === "credit_spread" ? "; rich premium and VIX not rising, so a credit spread instead of buying; takes 50% of the credit" : ""}.`) : null,
      h("div", { class: "meta" }, h("b", null, "Exit: "), main.exit),
      h("div", { class: "meta muted" }, TOP_GROUP[c.kind][1]),
      h("div", { class: "btn-row" }, h("button", { class: "btn primary small", type: "button", onclick: () => took(v, main) }, "I took this trade"),
        alt ? h("button", { class: "btn small", type: "button", onclick: () => took(v, alt) }, "Took the alternative") : null,
        h("button", { class: "btn small", type: "button", onclick: () => pickSym(v.symbol) }, `${v.symbol} details`)));
  };
  return h("section", null, h("div", { class: "section-head", style: "margin-top:6px" }, h("h3", { style: "margin:0" }, "Top 5 index ideas (all indices)"),
      h("p", null, "Ranked by backtest strength: swing breakout, then range-day strangle (rich, then normal premium), then directional after a flip")),
    top.length ? h("div", { class: "ideas" }, top.map(card))
      : h("p", { class: "empty" }, "No index idea passes its checks right now. Short strangles are offered 9:30–10:30 on NIFTY / SENSEX range days; swing ideas appear when an hourly base breaks out (any index); a directional idea follows a flip."));
}

/* Suggested trades for the selected index (bottom of the F&O Index Screener tab since 6 Dec 2026; was its own tab
   "Suggested index trades"). Rule set v4 since 7 Dec 2026: the market condition decides intraday vs swing, so there
   is no Intraday / Swing switch. Intraday (NIFTY / SENSEX, weekly chain): range day = short strangle, flip = a
   directional trade; swing (all 5, monthly chain): hourly base breakout = futures + OTM hedge, ATM buying as the
   alternative. */
function indexTradesSection(d, histAll, eventsAll, sym, sig) {
  const hist = histAll.filter((r) => String(r.day) >= ENGINE_START && r.symbol === sym);
  const events = eventsAll.filter((e) => String(e.ts).slice(0, 10) >= ENGINE_START && e.symbol === sym);
  const head = h("div", { class: "section-head" }, h("h2", null, "Suggested trades"),
    h("p", null, d ? `Market condition + Greeks, every 15 minutes; last update ${when(d.ts)}` : ""));
  if (!d) return h("section", null, head, h("p", { class: "empty" }, "No snapshot yet."));
  const lots = d.lot_sizes || {};
  const vi = ((d.views || {}).intraday || {})[sym], vs = ((d.views || {}).swing || {})[sym];
  const intraOn = !!(vi && vi.regime);
  const took = (vv, i) => idxTradeDialog({
    symbol: vv.symbol, mode: vv.mode, strategy: i.strategy, name: i.name, source: "Suggested index trades",
    legs: i.legs.map((l) => ({ action: l.action, type: l.type, strike: l.strike, expiry: l.expiry, lots: 1, entry: l.ltp, basis: l.basis })),
    lot_size: lots[vv.symbol], delta_hedge: false,
    stop_inr: i.rules && isNum(i.rules.stop_pnl) && lots[vv.symbol] ? Math.round(Math.abs(i.rules.stop_pnl) * lots[vv.symbol]) : null,
    target_inr: i.rules && isNum(i.rules.target_pnl) && lots[vv.symbol] ? Math.round(i.rules.target_pnl * lots[vv.symbol]) : null,
    time_exit: vv.mode === "intraday" ? `${istDate()}T15:15` : `${[marketDaysAfter(istDate(), IDX_SESSIONS - 1), prevMarketDay(vv.expiry)].sort()[0]}T15:15`,
    notes: `${condOf(vv.mode, vv)[0]}; ${(vv.premium || {}).level || "–"} premium; vol ${vv.vol.state}/${vv.vol.trend}; gamma ${vv.gamma.regime}`,
  }, () => { location.hash = "#/itrades"; });

  const rulesNote = h("p", { class: "note", style: "margin:2px 0 10px" },
    "Rules v4 (7 Dec 2026): NIFTY / SENSEX range day → short strangle (rich premium 2 strikes out, normal 4, none when premium is very low), entered 9:30–10:30, closed when the day flips; " +
    "flip (a move of 1× the expected move from 9:30, or a VIX spike) → a directional trade; any index, hourly breakout of a 20-candle base → futures + OTM hedge (ATM buying as the alternative), up to 3 sessions. Since 24 Dec 2026: swing ideas are test only (logged, not for trading); after a VIX spike the direction comes from yesterday's close and the direction score, or it waits; strikes and stops are checked again when an idea is filled.");

  const v = intraOn ? vi : (vs || vi);       // the 3 monthly-only indices read from their swing view
  let panel;
  if (!v) {
    panel = h("p", { class: "empty" }, `No view for ${sym} in this snapshot (no option chain for it).`);
  } else {
    const vol = v.vol || {}, gm = v.gamma || {}, lv = v.levels || {};
    const condRow = (mode, vv) => {
      const [lab, cls, note] = condOf(mode, vv);
      return h("div", { class: "read-mode", style: "margin-top:8px" },
        h("div", { class: "read-top" }, h("b", null, mode === "intraday" ? "Intraday" : "Swing (hourly)"), h("span", { class: cls }, lab),
          mode === "intraday" && vv && vv.premium ? h("span", { class: "muted" }, ` · ${PREMIUM_WORD[vv.premium.level] || ""}`) : null),
        h("div", { class: "note" }, note),
        mode === "intraday" && vv && vv.premium ? h("div", { class: "note" }, `Premium: ${vv.premium.note}.`) : null);
    };
    const ideasBlock = (mode, vv) => !isV4(d) ? (mode === "swing" ? h("p", { class: "empty", style: "margin-top:12px" }, "Ideas appear with the first rule set v4 snapshot (market hours, from 9:15 am).") : null) : vv ? [
      h("div", { class: "section-head", style: "margin:14px 0 6px" }, h("h3", { style: "margin:0;font-size:15px" }, mode === "intraday" ? "Intraday ideas" : ["Swing ideas ", testOnly()]),
        h("p", null, `${mode === "intraday" ? "Weekly" : "Monthly"} expiry ${dayLabel(vv.expiry)} (${vv.dte}d). Greyed ideas fail a check.`)),
      ideaRows(vv, lots, took)] : null;
    panel = h("div", { class: "panel", style: "margin-bottom:14px" },
      h("div", { class: "section-head", style: "margin:0 0 4px" },
        h("h2", null, v.symbol, " ", chartLink(v.symbol, "fut", "60")),
        h("p", null, `Direction score ${v.score >= 0 ? "+" : ""}${v.score} of ±100, for reading only (v4 trades the market condition, not the score)`)),
      h("div", { class: "read-box", style: "padding:10px 12px" }, h("h3", { style: "margin:0" }, "Market condition"),
        condRow("intraday", vi || {}), condRow("swing", vs)),
      h("div", { class: "stats", style: "margin-top:12px" },
        stat("Spot / forward", fmt(v.spot), isNum(v.fwd) ? `Forward ${fmt(v.fwd)} (${v.fwd_src})` : null),
        stat("ATM IV", isNum(vol.atm_iv) ? `${vol.atm_iv.toFixed(1)}%` : "–", isNum(vol.rv10) ? `Realised 5-day ${isNum(vol.rv5) ? vol.rv5.toFixed(1) + "%" : "–"} · 10-day ${vol.rv10.toFixed(1)}%` : "Realised vol: needs more history"),
        stat("India VIX", isNum(vol.vix) ? vol.vix.toFixed(2) : "–", [isNum(vol.vix_pct) ? `${pct(vol.vix_pct)} today` : null, isNum(vol.vix_rank) ? `rank ${Math.round(vol.vix_rank)}` : null].filter(Boolean).join(", ")),
        stat("Volatility", VOL_WORD[vol.state] || "–", vol.trend, "txt"),
        stat("Gamma", GAMMA_WORD[gm.regime] || "–", `Put wall ${fmt0(gm.put_wall)} · call wall ${fmt0(gm.call_wall)}`, "txt"),
        stat("25Δ skew", isNum(v.rr25) ? `${v.rr25 >= 0 ? "+" : ""}${v.rr25.toFixed(2)}` : "–", "Put IV − call IV, vol pts"),
        stat("Expected move", isNum(v.em) ? `±${fmt0(v.em)}` : "–", `${v.em_sessions} session${v.em_sessions > 1 ? "s" : ""}, from ATM IV`),
        stat("Futures", lv.state || "No data", lv.fut_ltp ? `${fmt(lv.fut_ltp)} (${pct(lv.fut_pct)})` : null, "txt")),
      h("p", { class: "note", style: "margin:8px 0 0" }, `${vol.note || ""} ${gm.note || ""}`),
      (v.warnings || []).map((w) => h("div", { class: "banner" }, w)),
      intraOn ? ideasBlock("intraday", vi) : null,
      ideasBlock("swing", vs),
      h("div", { style: "margin-top:14px" }, greeksRead(sym, v.expiry, sig || d, null, v.mode)),
      h("details", null, h("summary", { class: "note", style: "cursor:pointer;margin-top:10px" }, "What makes up the direction score (for reading)"), edgeFactorTable(v.factors)));
  }

  const histTable = hist.length ? h("table", null,
    h("thead", null, h("tr", null, ["Day", "Swing state at 3:15", "Score", "Spot at 3:15"].map((c, i) => h("th", { class: i < 2 ? "l" : null }, c)))),
    h("tbody", null, hist.map((r) => h("tr", { style: "cursor:default" }, h("td", { class: "l" }, dayLabel(r.day)),
      h("td", { class: "l" }, sideTag(r.direction), r.strength ? ` ${r.strength}` : ""), h("td", null, isNum(r.score) ? r.score : "–"), h("td", null, fmt(r.spot)))))) : null;
  const setupTable = events.length ? h("table", null,
    h("thead", null, h("tr", null, ["Formed at", "Direction", "Score", "Spot", "Best idea then"].map((c, i) => h("th", { class: i < 2 || i === 4 ? "l" : null }, c)))),
    h("tbody", null, events.map((e) => h("tr", { style: "cursor:default" }, h("td", { class: "l" }, when(e.ts)),
      h("td", { class: "l" }, e.direction === "ENDED" ? h("span", { class: "muted" }, "Direction ended") : [sideTag(e.direction), e.strength ? ` ${e.strength}` : ""]),
      h("td", null, isNum(e.score) ? `${e.score > 0 ? "+" : ""}${e.score}` : "–"), h("td", null, fmt(e.spot)),
      h("td", { class: "l" }, (e.signal && e.signal.best) || "–"))))) : null;

  const pickSym = (s2) => { state.idx = s2; store("desk-idx", s2); route(); setTimeout(() => { const el = document.getElementById("idx-detail"); if (el) el.scrollIntoView({ behavior: "smooth" }); }, 300); };
  return h("section", { id: "trades" }, head, rulesNote, indexTop(d.views, lots, took, pickSym, isV4(d)),
    h("div", { class: "section-head", id: "idx-detail", style: "margin-top:18px" }, h("h3", { style: "margin:0" }, `${sym}: market condition and all ideas`),
      h("p", null, "Click an index card at the top of the tab to switch")),
    panel,
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `${sym}: swing signals as they formed`), h("p", null, "Last 8 days. From 8 Dec 2026 a signal = an hourly base breakout (rule set v4); before that, the direction score")),
      setupTable ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, setupTable)) : h("p", { class: "empty" }, `No swing signal has formed for ${sym} yet.`)),
    histTable ? h("section", null, h("div", { class: "section-head" }, h("h2", null, `${sym}: 3:15 pm swing state, recent days`), h("p", null, "From 23 Nov 2026")), h("div", { class: "panel" }, h("div", { class: "table-scroll" }, histTable))) : null);
}

// ------------------------------------------------------------------ index trades data (My Index Trades, Index Track Record)
const sampleIdx = [];
async function loadIdxTrades() {
  if (!LIVE) return sampleIdx.slice();
  const { data, error } = await sb.from("index_trades").select("*").order("entry_time", { ascending: false });
  if (error) throw new Error(/index_trades|does not exist|schema cache/i.test(error.message)
    ? "the My Index Trades table is not set up yet (run supabase/013_index_greeks.sql in Supabase)" : error.message);
  return data;
}
async function saveIdxTrade(row, id) {
  if (!LIVE) { if (id) Object.assign(sampleIdx.find((x) => x.id === id) || {}, row); else sampleIdx.push({ ...row, id: Date.now() }); return; }
  const q = id ? sb.from("index_trades").update(row).eq("id", id).select("id") : sb.from("index_trades").insert(row).select("id");
  const { data, error } = await q;
  if (error) throw new Error(error.message);
  if (id && !(data && data.length)) throw new Error("this trade is now locked (the 7:40 pm check has passed). Reload the page.");
}
async function deleteIdxTrade(id) {
  if (!LIVE) { const i = sampleIdx.findIndex((x) => x.id === id); if (i >= 0) sampleIdx.splice(i, 1); return; }
  const { error } = await sb.from("index_trades").delete().eq("id", id);
  if (error) throw new Error(error.message);
}
async function loadIdxIdeas() {
  if (!LIVE) { const r = await fetch("sample/index_ideas.json", { cache: "no-cache" }); return r.ok ? r.json() : []; }
  const { data, error } = await sb.from("index_ideas").select("*").order("logged_ts", { ascending: false }).limit(4000);
  if (error) throw new Error(/index_ideas|does not exist|schema cache/i.test(error.message)
    ? "the Index Track Record table is not set up yet (run supabase/013_index_greeks.sql in Supabase)" : error.message);
  return data;
}
const legSign = (l) => (l.action === "BUY" ? 1 : -1);
/* P&L in rupees of legs + hedges at the given prices (same order), minus charges. */
function idxPnl(t, prices) {
  const all = [...(t.legs || []), ...(t.hedges || [])];
  const lot = t.lot_size || 1;
  let v = 0;
  for (let i = 0; i < all.length; i++) {
    if (!isNum(prices[i])) return null;
    v += legSign(all[i]) * (all[i].lots || 1) * lot * (prices[i] - all[i].entry);
  }
  return v - (t.charges || 0);
}

/* Multi-leg index trade form: prefilled from an idea, or blank (Add a trade). */
function idxTradeDialog(prefill, onSaved) {
  const dlg = document.getElementById("dlg");
  const t = { legs: [], hedges: [], lot_size: null, delta_hedge: false, ...prefill };
  const legs = (t.legs.length ? t.legs : [{ action: "BUY", type: "CE", strike: "", expiry: "", lots: 1, entry: "" }]).map((l) => ({ ...l }));
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const err = h("p", { class: "err", role: "alert" });
  const legBox = h("div");
  const sel = (name, opts, v) => h("select", { name }, opts.map((o) => h("option", { value: o, selected: o === v || null }, o)));
  const drawLegs = () => legBox.replaceChildren(h("div", { class: "table-scroll" }, h("table", null,
    h("thead", null, h("tr", null, ["Buy/Sell", "Type", "Strike", "Expiry", "Lots", "Entry price", ""].map((c) => h("th", { class: "l" }, c)))),
    h("tbody", null, legs.map((l, i) => h("tr", { style: "cursor:default", "data-i": i },
      h("td", null, sel("action", ["BUY", "SELL"], l.action)), h("td", null, sel("type", ["CE", "PE", "FUT"], l.type)),
      h("td", null, h("input", { name: "strike", type: "number", step: "any", value: l.strike ?? "", style: "width:90px" })),
      h("td", null, h("input", { name: "expiry", type: "date", value: String(l.expiry || "").slice(0, 10) })),
      h("td", null, h("input", { name: "lots", type: "number", min: "1", step: "1", value: l.lots ?? 1, style: "width:60px" })),
      h("td", null, h("input", { name: "entry", type: "number", step: "any", value: l.entry ?? "", required: true, style: "width:90px" })),
      h("td", null, h("button", { class: "btn small", type: "button", onclick: () => { readLegs(); legs.splice(i, 1); drawLegs(); } }, "Remove"))))))));
  const readLegs = () => legBox.querySelectorAll("tbody tr").forEach((tr) => {
    const l = legs[+tr.dataset.i], q = (n) => tr.querySelector(`[name=${n}]`).value;
    Object.assign(l, { action: q("action"), type: q("type"), strike: q("strike") === "" ? null : +q("strike"), expiry: q("expiry") || null, lots: +q("lots") || 1, entry: q("entry") === "" ? null : +q("entry") });
  });
  drawLegs();
  const field = (label, name, attrs = {}, wide = false) => h("label", { class: wide ? "wide" : null }, label, h("input", { name, value: t[name] ?? "", ...attrs }));
  const form = h("form", { method: "dialog" },
    h("h2", null, t.id ? `Edit ${t.symbol} trade` : t.name ? `I took this trade: ${t.symbol}` : "Add an index trade"),
    h("p", { class: "note" }, "Enter your actual fill prices. P&L ₹ = Σ (sell − buy) × lots × lot size − charges, over every leg and hedge. Stop / target are for the whole position in rupees; leave empty to close only by hand."),
    t.name ? h("p", { class: "note" }, h("b", null, t.name)) : null,
    h("div", { class: "form-grid" },
      field("Index", "symbol", { required: true, autocapitalize: "characters" }),
      field("Lot size", "lot_size", { type: "number", step: "1", required: true }),
      field("Entry time", "entry_time", { type: "datetime-local", value: String(t.entry_time || nowLocal).slice(0, 16), required: true }),
      field("Stop ₹ (loss)", "stop_inr", { type: "number", step: "any" }),
      field("Target ₹ (profit)", "target_inr", { type: "number", step: "any" }),
      field("Time exit", "time_exit", { type: "datetime-local", value: String(t.time_exit || "").slice(0, 16) }),
      field("Charges ₹ (optional)", "charges", { type: "number", step: "any" }),
      h("label", null, "Delta hedge prompts", h("select", { name: "delta_hedge" }, h("option", { value: "1", selected: t.delta_hedge || null }, "On"), h("option", { value: "0", selected: !t.delta_hedge || null }, "Off"))),
      h("label", { class: "wide" }, "Notes", h("textarea", { name: "notes" }, t.notes || ""))),
    h("h3", { class: "readme-h" }, "Legs"), legBox,
    h("div", { class: "btn-row" }, h("button", { class: "btn small", type: "button", onclick: () => { readLegs(); legs.push({ action: "BUY", type: "CE", strike: null, expiry: legs[0]?.expiry || null, lots: legs[0]?.lots || 1, entry: null }); drawLegs(); } }, "Add a leg")),
    err,
    h("div", { class: "btn-row" },
      h("button", { class: "btn primary", type: "submit" }, "Save trade"),
      h("button", { class: "btn", type: "button", onclick: () => dlg.close() }, "Cancel")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    readLegs();
    const v = readForm(form);
    if (!legs.length) { err.textContent = "Add at least one leg."; return; }
    if (legs.some((l) => !isNum(l.entry) || (l.type !== "FUT" && !isNum(l.strike)))) { err.textContent = "Every leg needs an entry price, and options a strike."; return; }
    const row = { symbol: v.symbol.trim().toUpperCase(), lot_size: +v.lot_size, entry_time: v.entry_time,
      legs: legs.map((l) => ({ action: l.action, type: l.type, strike: l.type === "FUT" ? null : l.strike, expiry: l.expiry, lots: l.lots, entry: l.entry, ...(isNum(l.basis) ? { basis: l.basis } : {}) })),
      stop_inr: v.stop_inr ? Math.abs(+v.stop_inr) : null, target_inr: v.target_inr ? Math.abs(+v.target_inr) : null,
      time_exit: v.time_exit || null, charges: v.charges ? +v.charges : 0, delta_hedge: v.delta_hedge === "1", notes: v.notes || null };
    if (!t.id) Object.assign(row, { mode: t.mode || "manual", strategy: t.strategy || null, name: t.name || null, source: t.source || "manual", hedges: [], status: "open" });
    try { await saveIdxTrade(row, t.id); dlg.close(); onSaved && onSaved(); } catch (ex) { err.textContent = `Could not save: ${ex.message}`; }
  });
  dlg.replaceChildren(form);
  if (!dlg.open) dlg.showModal();
}

function idxHedgeDialog(t, mark, onSaved) {
  const dlg = document.getElementById("dlg");
  const err = h("p", { class: "err", role: "alert" });
  const s = (mark && mark.hedge) || {};
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const form = h("form", { method: "dialog" },
    h("h2", null, `Add a futures hedge: ${t.symbol}`),
    h("p", { class: "note" }, s.note || (mark ? `Net delta ${fmt(mark.delta_lots, 2)} lots.` : "")),
    h("div", { class: "form-grid" },
      h("label", null, "Buy / Sell", h("select", { name: "action" }, ["BUY", "SELL"].map((o) => h("option", { selected: o === s.action || null }, o)))),
      h("label", null, "Lots", h("input", { name: "lots", type: "number", step: "1", min: "1", value: s.lots || 1, required: true })),
      h("label", null, "Futures price", h("input", { name: "entry", type: "number", step: "any", value: mark && isNum(mark.fut_px) ? mark.fut_px : "", required: true })),
      h("label", null, "Time", h("input", { name: "time", type: "datetime-local", value: nowLocal, required: true }))),
    err,
    h("div", { class: "btn-row" }, h("button", { class: "btn primary", type: "submit" }, "Add hedge"), h("button", { class: "btn", type: "button", onclick: () => dlg.close() }, "Cancel")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = readForm(form);
    const hedges = [...(t.hedges || []), { action: v.action, type: "FUT", lots: +v.lots, entry: +v.entry, time: v.time, expiry: (t.legs[0] || {}).expiry || null }];
    try { await saveIdxTrade({ hedges }, t.id); dlg.close(); onSaved && onSaved(); } catch (ex) { err.textContent = ex.message; }
  });
  dlg.replaceChildren(form);
  dlg.showModal();
}

function idxCloseDialog(t, mark, onSaved) {
  const dlg = document.getElementById("dlg");
  const err = h("p", { class: "err", role: "alert" });
  const all = [...(t.legs || []), ...(t.hedges || [])];
  const nowLocal = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const form = h("form", { method: "dialog" },
    h("h2", null, `Close ${t.symbol}: ${t.name || "index trade"}`),
    h("p", { class: "note" }, "Exit price of each leg (filled with the latest 15-minute prices; change them to your fills)."),
    h("div", { class: "form-grid" },
      all.map((l, i) => h("label", null, `${l.action === "BUY" ? "Bought" : "Sold"} ${l.lots || 1} × ${l.type === "FUT" ? "futures" : `${fmt0(l.strike)} ${l.type}`} @ ${fmt(l.entry)}`,
        h("input", { name: `px${i}`, type: "number", step: "any", required: true, value: mark && mark.px && isNum(mark.px[i]) ? mark.px[i] : "" }))),
      h("label", null, "Exit time", h("input", { name: "exit_time", type: "datetime-local", value: nowLocal, required: true })),
      h("label", { class: "wide" }, "Reason", h("input", { name: "exit_reason", value: "closed by hand" }))),
    err,
    h("div", { class: "btn-row" }, h("button", { class: "btn primary", type: "submit" }, "Close trade"), h("button", { class: "btn", type: "button", onclick: () => dlg.close() }, "Cancel")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = readForm(form);
    const px = all.map((_, i) => +v[`px${i}`]);
    const pnl = idxPnl(t, px);
    try {
      await saveIdxTrade({ status: "closed", exit_time: v.exit_time, exit_reason: v.exit_reason || "closed by hand", exit_px: px, pnl_inr: isNum(pnl) ? +pnl.toFixed(2) : null }, t.id);
      dlg.close(); onSaved && onSaved();
    } catch (ex) { err.textContent = ex.message; }
  });
  dlg.replaceChildren(form);
  dlg.showModal();
}

// ------------------------------------------------------------------ tab: my index trades
async function viewIdxTrades(app) {
  const rerender = () => route();
  let rows = [], loadErr = null;
  try { rows = await loadIdxTrades(); } catch (e) { loadErr = e.message; }
  const [mk, legacyAll, tpIndex] = await Promise.all([
    LIVE ? doc("index_trade_marks").catch(() => null) : null,
    loadTrades().catch(() => []),
    LIVE ? doc("trade_prices_index").catch(() => null) : null]);
  const marks = (mk && mk.marks) || {};
  const legacy = legacyAll.filter((t) => t.kind === "index");
  const open = rows.filter((t) => t.status === "open"), closed = rows.filter((t) => t.status === "closed");
  const now = new Date(), curFy = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  const fyOf = (ts) => { const y = +String(ts).slice(0, 4), m = +String(ts).slice(5, 7); return m >= 4 ? y : y - 1; };
  const fy = closed.filter((t) => isNum(t.pnl_inr) && fyOf(t.exit_time || t.entry_time) === curFy)
    .concat(legacy.filter((t) => t.status === "closed" && isNum(t.pnl_inr) && fyOf(t.exit_time || t.entry_time) === curFy));
  const wins = fy.filter((t) => t.pnl_inr > 0), gain = wins.reduce((a, t) => a + t.pnl_inr, 0);
  const loss = fy.filter((t) => t.pnl_inr <= 0).reduce((a, t) => a + t.pnl_inr, 0), net = gain + loss;
  const legName = (l) => `${l.action === "BUY" ? "Buy" : "Sell"} ${l.lots || 1} × ${l.type === "FUT" ? "futures" : `${fmt0(l.strike)} ${l.type}`}${l.expiry ? ` ${dayLabel(l.expiry)}` : ""}`;

  const card = (t) => {
    const m = marks[String(t.id)];
    const all = [...(t.legs || []), ...(t.hedges || []).map((x) => ({ ...x, hedge: true }))];
    const lot = t.lot_size || 1;
    const legRows = all.map((l, i) => {
      const px = m && m.px ? m.px[i] : null;
      const p = isNum(px) ? legSign(l) * (l.lots || 1) * lot * (px - l.entry) : null;
      return h("tr", { style: "cursor:default" }, h("td", { class: "l" }, legName(l), l.hedge ? h("span", { class: "flag" }, "hedge") : null),
        h("td", null, fmt(l.entry)), h("td", null, isNum(px) ? fmt(px) : "–"), h("td", { class: sign(p) }, isNum(p) ? inr(p) : "–"));
    });
    return h("div", { class: "panel", style: "margin-bottom:12px" },
      h("div", { class: "section-head", style: "margin:0 0 6px" },
        h("h2", null, t.symbol, " ", chartLink(t.symbol, "fut", "15"), " ", h("span", { style: "font-weight:500" }, t.name || STRAT_NAME[t.strategy] || "Index trade"),
          t.mode ? h("span", { class: "flag" }, t.mode) : null),
        h("p", null, `Entered ${when(t.entry_time)} · lot ${lot}${t.time_exit ? ` · time exit ${when(t.time_exit)}` : ""}${t.stop_inr ? ` · stop ${inr(-t.stop_inr)}` : ""}${t.target_inr ? ` · target ${inr(t.target_inr)}` : ""}`)),
      h("div", { class: "stats" },
        stat("P&L now", m && isNum(m.pnl_inr) ? inr(m.pnl_inr) : "–", m ? `at ${when(m.t)}${m.missing ? " (a leg has no price)" : ""}` : "Updated by the next 15-minute snapshot", m ? sign(m.pnl_inr) : null),
        stat("Net delta", m ? `${m.delta_lots >= 0 ? "+" : ""}${fmt(m.delta_lots, 2)} lots` : "–", m ? `≈ ${inr(m.delta_lots * lot)} per index point` : null),
        stat("Theta", m ? `${inr(m.theta_inr)}/day` : "–"), stat("Vega", m ? `${inr(m.vega_inr)}/vol pt` : "–"),
        stat("Gamma", m ? fmt(m.gamma_inr, 3) : "–", "Δ change per point, × lot")),
      m && m.hedge && (t.delta_hedge || Math.abs(m.delta_lots) >= 1) ? h("div", { class: "banner" }, h("b", null, "Delta hedge: "), m.hedge.note,
        m.hedge.lots ? h("button", { class: "btn small", style: "margin-left:8px", type: "button", onclick: () => idxHedgeDialog(t, m, rerender) }, "Add this hedge") : null) : null,
      h("div", { class: "table-scroll" }, h("table", null, h("thead", null, h("tr", null, ["Leg", "Entry", "Now", "P&L ₹"].map((c, i) => h("th", { class: i === 0 ? "l" : null }, c)))), h("tbody", null, legRows))),
      t.notes ? h("p", { class: "note" }, t.notes) : null,
      h("div", { class: "btn-row", style: "margin-top:8px" },
        h("button", { class: "btn small primary", type: "button", onclick: () => idxCloseDialog(t, m, rerender) }, "Close"),
        h("button", { class: "btn small", type: "button", onclick: () => idxHedgeDialog(t, m, rerender) }, "Add a hedge"),
        h("button", { class: "btn small", type: "button", onclick: () => idxTradeDialog(t, rerender) }, "Edit"),
        h("button", { class: "btn small", type: "button", onclick: async () => { if (confirm(`Delete the ${t.symbol} trade? This cannot be undone.`)) { await deleteIdxTrade(t.id); rerender(); } } }, "Delete")));
  };
  const closedTable = h("table", null,
    h("thead", null, h("tr", null, ["Entry", "Index", "Trade", "Exit", "Reason", "P&L ₹", ""].map((c, i) => h("th", { class: [0, 1, 2, 4].includes(i) ? "l" : null }, c)))),
    h("tbody", null, closed.map((t) => h("tr", { style: "cursor:default" }, h("td", { class: "l" }, when(t.entry_time)), h("td", { class: "l name" }, t.symbol),
      h("td", { class: "l" }, t.name || STRAT_NAME[t.strategy] || "–", h("small", null, (t.legs || []).map(legName).join(" · ") + ((t.hedges || []).length ? ` · ${t.hedges.length} hedge${t.hedges.length > 1 ? "s" : ""}` : ""))),
      h("td", null, when(t.exit_time)), h("td", { class: "l" }, t.exit_reason || "–"), h("td", { class: sign(t.pnl_inr) }, inr(t.pnl_inr)),
      h("td", { class: "l" }, canFix(t) ? h("div", { class: "btn-row" },
        h("button", { class: "btn small", type: "button", onclick: async () => { if (confirm("Reopen this trade?")) { await saveIdxTrade({ status: "open", exit_time: null, exit_reason: null, exit_px: null, pnl_inr: null }, t.id); rerender(); } } }, "Reopen"),
        h("small", { class: "muted" }, fixLabel(t))) : h("span", { class: "muted" }, "Locked"))))));
  const legacyRow = (t) => {
    const L = t.status === "open" ? livePnl(t, tpIndex) : null;
    return h("tr", { style: "cursor:default" }, h("td", { class: "l" }, when(t.entry_time)), h("td", { class: "l name" }, t.symbol, h("small", null, `${t.lots || 1} × ${t.lot_size || "–"}`)),
      h("td", { class: "l" }, sideTag(t.side)), h("td", null, fmt(t.entry)), h("td", null, fmt(t.stop)), h("td", null, fmt(t.target)),
      h("td", null, t.status === "open" ? (L ? fmt(L.px) : "–") : fmt(t.exit)),
      h("td", { class: sign(t.status === "open" ? L?.inr : t.pnl_inr) }, inr(t.status === "open" ? L?.inr : t.pnl_inr)),
      h("td", { class: "l" }, t.status === "open" ? h("div", { class: "btn-row" }, h("button", { class: "btn small", type: "button", onclick: () => closeDialog(t, rerender) }, "Close"),
        h("button", { class: "btn small", type: "button", onclick: () => tradeDialog(t, rerender) }, "Edit")) : (t.exit_reason || "closed")));
  };
  render(app,
    pageHead("My index trades", LIVE ? "Multi-leg index trades with futures hedges, saved to your private database" : "Preview: changes are not saved"),
    loadErr ? h("div", { class: "banner" }, `Could not load: ${loadErr}`) : null,
    h("div", { class: "filters" }, h("button", { class: "btn primary", type: "button", onclick: () => idxTradeDialog({}, rerender) }, "Add an index trade")),
    h("p", { class: "note" }, "Every 15 minutes the snapshot prices each leg from the option chain (futures from the futures feed; SENSEX from the option forward), shows P&L, net Greeks and a delta-hedge prompt when the net delta passes ±0.25 lot per lot of the trade (always shown once it reaches a full lot). It closes the trade at your stop or target in rupees, or at the time exit, if you set them; otherwise close it by hand. Use \"Add this hedge\" after you place the hedge so its P&L counts."),
    h("div", { class: "stats" },
      stat("Closed this FY", fy.length, `${open.length} open`),
      stat("Win rate", fy.length ? `${Math.round((wins.length / fy.length) * 100)}%` : "–", `${wins.length} won, ${fy.length - wins.length} lost`),
      stat("Net P&L", fy.length ? inr(net) : "–", "Index trades, this financial year", sign(net)),
      stat("Average per trade", fy.length ? inr(net / fy.length) : "–"),
      stat("Profit factor", loss < 0 ? (gain / Math.abs(loss)).toFixed(2) : "–")),
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `Open (${open.length})`)), open.length ? open.map(card) : h("p", { class: "empty" }, "No open index trades.")),
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `Closed (${closed.length})`)),
      closed.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, closedTable)) : h("p", { class: "empty" }, "No closed index trades yet.")),
    legacy.length ? h("section", null, h("div", { class: "section-head" }, h("h2", null, `Index futures, older form (${legacy.length})`), h("p", null, "Single-leg index futures trades saved before 23 Nov 2026; they still close at their stop, target or after 5 sessions.")),
      h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", null,
        h("thead", null, h("tr", null, ["Entry", "Index", "Side", "Entry", "Stop", "Target", "Now / exit", "P&L ₹", ""].map((c, i) => h("th", { class: [0, 1, 2, 8].includes(i) ? "l" : null }, c)))),
        h("tbody", null, legacy.map(legacyRow)))))) : null);
}

// ------------------------------------------------------------------ tab: index track record
async function viewIdxRecord(app) {
  let rows = [], loadErr = null;
  try { rows = await loadIdxIdeas(); } catch (e) { loadErr = e.message; }
  const mode = "all", sym = state.irSym || "all";   // all modes together (v4)
  // rule set v4 only (7 Dec 2026: v1 / v2 rows were deleted; v3 never ran; any stray older row is not shown)
  const shown = rows.filter((r) => (r.info || {}).ruleset === "v4" && (mode === "all" || r.mode === mode) && (sym === "all" || r.symbol === sym));
  const done = shown.filter((r) => r.status === "closed" && isNum(+r.pnl_inr) && r.pnl_inr !== null);
  const openNow = shown.filter((r) => r.status === "open" || r.status === "pending");
  const agg = (list) => {
    const n = list.length, w = list.filter((r) => +r.pnl_inr > 0);
    const gain = w.reduce((a, r) => a + +r.pnl_inr, 0), loss = list.filter((r) => +r.pnl_inr <= 0).reduce((a, r) => a + +r.pnl_inr, 0);
    const rr = list.filter((r) => r.r_mult !== null && isNum(+r.r_mult));
    const cost = list.reduce((a, r) => a + (+((r.info || {}).cost_inr) || 0), 0);
    return { n, win: n ? (w.length / n) * 100 : null, net: gain + loss, avg: n ? (gain + loss) / n : null, cost, after: gain + loss - cost,
      pf: loss < 0 ? gain / Math.abs(loss) : null, r: rr.length ? rr.reduce((a, r) => a + +r.r_mult, 0) / rr.length : null };
  };
  const tot = agg(done);
  const groupTable = (title, sub, keyFn, labelFn, src = done) => {
    const g = {};
    src.forEach((r) => { (g[keyFn(r)] ||= []).push(r); });
    const keys = Object.keys(g).sort((a, b) => g[b].length - g[a].length);
    if (!keys.length) return null;
    return h("section", null, h("div", { class: "section-head" }, h("h2", null, title), sub ? h("p", null, sub) : null),
      h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", null,
        h("thead", null, h("tr", null, ["Group", "Finished", "Win rate", "Avg ₹ / lot", "Total ₹ / lot", "After costs ₹", "Avg R", "Profit factor"].map((c, i) => h("th", { class: i === 0 ? "l" : null }, c)))),
        h("tbody", null, keys.map((k) => { const a = agg(g[k]); return h("tr", { style: "cursor:default" }, h("td", { class: "l name" }, labelFn(k)), h("td", null, a.n),
          h("td", null, isNum(a.win) ? `${Math.round(a.win)}%` : "–"), h("td", { class: sign(a.avg) }, inr(a.avg)), h("td", { class: sign(a.net) }, inr(a.net)), h("td", { class: sign(a.after) }, inr(a.after)),
          h("td", { class: sign(a.r) }, isNum(a.r) ? a.r.toFixed(2) : "–"), h("td", null, isNum(a.pf) ? a.pf.toFixed(2) : "–")); }))))));
  };
  const seg = (k, cur, opts) => h("div", { class: "seg", role: "group" }, opts.map(([v, l]) =>
    h("button", { type: "button", "aria-pressed": String(cur === v), onclick: () => { state[k] = v; route(); } }, l)));
  const legs = (r) => (r.legs || []).map((l) => `${l.action === "BUY" ? "B" : "S"} ${l.type === "FUT" ? "FUT" : `${fmt0(l.strike)}${l.type}`}`).join(" · ");
  const logTable = h("table", null,
    h("thead", null, h("tr", null, ["Logged", "Index", "Mode", "Idea", "View", "Filled", "Status", "P&L ₹ / lot", "R"].map((c, i) => h("th", { class: i < 7 ? "l" : null }, c)))),
    h("tbody", null, shown.slice(0, 300).map((r) => {
      const live = r.status === "open";
      const pnl = r.status === "closed" ? +r.pnl_inr : live ? +r.last_pnl_inr : null;
      return h("tr", { style: "cursor:default" }, h("td", { class: "l" }, when(r.logged_ts)), h("td", { class: "l name" }, r.symbol), h("td", { class: "l" }, r.mode),
        h("td", { class: "l name" }, r.name || STRAT_NAME[r.strategy], h("small", null, legs(r)),
          (r.hedges || []).length ? h("small", null, `${r.hedges.length} delta hedge${r.hedges.length > 1 ? "s" : ""}`) : null),
        h("td", { class: "l name" }, r.bias === "NEUTRAL" ? "No direction" : sideTag(r.bias), r.strength ? ` ${r.strength}` : "", h("small", null, `${isNum(+r.score) ? `${+r.score > 0 ? "+" : ""}${r.score}` : ""} · vol ${(r.info || {}).vol || "–"} · gamma ${(r.info || {}).gamma || "–"}`)),
        h("td", { class: "l" }, r.entry_ts ? when(r.entry_ts) : "–"),
        h("td", { class: "l" }, r.status === "closed" ? `${r.exit_reason} ${when(r.exit_ts)}` : r.status === "void" ? h("span", { class: "muted" }, `void: ${r.exit_reason || ""}`) : live ? `open (${when(r.last_ts)})${(r.rules || {}).trail ? ` · stop trailed to ${fmt0(r.rules.spot_stop)}` : ""}` : "waiting for the next snapshot"),
        h("td", { class: sign(pnl) }, isNum(pnl) ? inr(pnl) : "–", r.status === "closed" && isNum(+((r.info || {}).cost_inr)) ? h("small", null, `costs ${inr(+r.info.cost_inr)}`) : null), h("td", null, r.status === "closed" && r.r_mult !== null ? (+r.r_mult).toFixed(2) : "–"));
    })));
  render(app,
    pageHead("Index track record", "Rule set v4: suggested index trades (F&O Index Screener) that pass their checks, filled at the next 15-minute snapshot and closed by their own rules"),
    loadErr ? h("div", { class: "banner" }, `Could not load: ${loadErr}`) : null,
    h("div", { class: "filters" },
      h("select", { "aria-label": "Index", onchange: (e) => { state.irSym = e.target.value; route(); } },
        [["all", "All indices"], ...SYMS.map((s2) => [s2, s2])].map(([v, l]) => h("option", { value: v, selected: v === sym || null }, l)))),
    h("p", { class: "note" }, "Rule set v4 (from 8 Dec 2026). Logged: intraday NIFTY / SENSEX at most one short strangle and one directional trade per index a day (the main structure); swing (all indices) one hourly breakout at a time per index, with both structures (futures + hedge = main, ATM buying = alternative) so they can be compared. Filled at the next snapshot's prices, so there is no look-ahead; checked only every 15 minutes, so exits can be worse than their level. Exit \"regime\" = the short strangle closed because the day stopped being a range day (spot left the band or India VIX spiked). P&L is per 1 lot and fills at the last traded price (real fills are a little worse); \"after costs\" takes off approximate brokerage, STT, exchange charges, stamp duty and GST (desk/costs.py). From 24 Dec 2026 every idea is checked again at the fill: a strangle is moved to the ATM of that moment, intraday stops and targets move with the fill, and a swing idea too near its stop is skipped (status void). Until that day a VIX spike at 9:30 was always traded long, which is a fault: read the 11 and 21 Dec directional trades with that in mind. Swing is test only.  R = P&L ÷ risk to the stop (the strangle's 30%-of-credit stop). Older records: v1 / v2 (23 Nov–7 Dec 2026) were deleted on 7 Dec 2026."),
    h("div", { class: "stats" },
      stat("Finished ideas", tot.n, `${openNow.length} open or waiting`),
      stat("Win rate", isNum(tot.win) ? `${Math.round(tot.win)}%` : "–"),
      stat("Average ₹ / lot", inr(tot.avg), null, sign(tot.avg)),
      stat("Total ₹ / lot", tot.n ? inr(tot.net) : "–", "Sum over finished ideas", sign(tot.net)),
      stat("After costs ₹", tot.n ? inr(tot.after) : "–", tot.n ? `costs ${inr(tot.cost)}` : null, sign(tot.after)),
      stat("Average R", isNum(tot.r) ? tot.r.toFixed(2) : "–", "P&L ÷ risk to the stop"),
      stat("Profit factor", isNum(tot.pf) ? tot.pf.toFixed(2) : "–")),
    groupTable("By trade type", "Intraday short (range day), intraday directional (after a flip), swing breakout", (r) => (r.info || {}).kind || r.mode,
      (k) => ({ short: "Intraday short strangle", directional: "Intraday directional (after a flip)", swing: "Swing breakout" }[k] || k)),
    groupTable("By strategy", "Which structures work", (r) => `${r.strategy}|${r.mode}`, (k) => { const [st, md] = k.split("|"); return `${STRAT_NAME[st] || st} · ${md}`; }),
    groupTable("Swing: main vs alternative", "Futures + OTM hedge (main) vs ATM option buying (alternative) on the same breakouts", (r) => (r.mode === "swing" ? (r.info || {}).role || "main" : null),
      (k) => (k === "main" ? "Futures + OTM hedge" : "ATM option buying / credit spread"), done.filter((r) => r.mode === "swing")),
    groupTable("By premium level (intraday)", null, (r) => (r.info || {}).premium || "–", (k) => (PREMIUM_WORD[k] || k), done.filter((r) => r.mode === "intraday")),
    groupTable("By volatility regime", null, (r) => (r.info || {}).vol || "–", (k) => VOL_WORD[k] || k),
    groupTable("By direction", null, (r) => `${r.bias}|${r.strength || ""}`, (k) => { const [b, s2] = k.split("|"); return b === "NEUTRAL" ? "No direction" : `${s2 ? s2 + " " : ""}${b === "LONG" ? "long" : "short"}`.replace(/^./, (c) => c.toUpperCase()); }),
    groupTable("By index", null, (r) => r.symbol, (k) => k),
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `Ideas (${shown.length})`), h("p", null, "Newest first, up to 300")),
      shown.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, logTable)) : h("p", { class: "empty" }, "No v4 ideas logged yet. They start with the first market-hours snapshot after the v4 update (from 9:30 am).")));
}

// ------------------------------------------------------------------ tab 5: my trades
// ------------------------------------------------------------------ watchlist tab
async function viewWatch(app) {
  const rows = await loadWatch();
  const today = istDate();
  const rerender = () => route();
  const daysLeft = (w) => { let n = 0, d = today; while (d < String(w.expires_on)) { d = marketDaysAfter(d, 1); n += 1; } return n; };
  const toTrade = (w) => tradeDialog({ kind: w.kind, symbol: w.symbol, side: w.side, entry: w.entry ?? undefined, stop: w.stop ?? undefined,
    target: w.target ?? undefined, lots: 1, lot_size: w.lot_size ?? undefined, expiry: w.expiry ?? undefined,
    method: w.method ?? undefined, source: w.source === "swing signal" ? "swing signal" : "watchlist",
    notes: [w.method, w.notes].filter(Boolean).join("; ") }, async () => { try { await deleteWatch(w.id); } catch (e) { /* keep going */ } location.hash = w.kind === "index" ? "#/itrades" : "#/trades"; });
  const table = (list) => h("table", null,
    h("thead", null, h("tr", null, ["Added", "Symbol", "Type", "Entry", "Stop", "Target", "Kept until", ""].map((c, i) =>
      h("th", { class: [0, 1, 2, 7].includes(i) ? "l" : null }, c)))),
    h("tbody", null, list.map((w) => {
      const left = daysLeft(w);
      return h("tr", { style: "cursor:default" },
        h("td", { class: "l" }, when(w.added_at)),
        h("td", { class: "l name" }, w.symbol, chartLink(w.symbol, w.kind === "index" ? "fut" : "stock", "60"), h("small", null, w.method || w.source || "")),
        h("td", { class: "l" }, w.kind === "index" ? `Index futures${w.lot_size ? `, lot ${w.lot_size}` : ""}` : `Stock${w.lot_size ? `, lot ${w.lot_size}` : ""}`),
        h("td", null, fmt(w.entry)), h("td", null, fmt(w.stop)), h("td", null, fmt(w.target)),
        h("td", { class: left <= 0 ? "neg" : null, title: "Removed automatically after this day" },
          `${new Date(`${w.expires_on}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}${left <= 0 ? " (last day)" : ` (${left} more day${left > 1 ? "s" : ""})`}`),
        h("td", { class: "l" }, h("div", { class: "btn-row nowrap" },
          h("button", { class: "btn primary small", type: "button", onclick: () => toTrade(w) }, w.kind === "index" ? "Add to My index trades" : "Add to My stock trades"),
          h("button", { class: "btn small", type: "button", onclick: async () => { await deleteWatch(w.id); rerender(); } }, "Remove"))));
    })));
  const section = (side) => {
    const list = rows.filter((w) => w.side === side);
    return h("section", null,
      h("div", { class: "section-head" }, h("h2", null, h("span", { class: `dot-side ${side.toLowerCase()}` }), `${side} (${list.length})`)),
      list.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, table(list)))
        : h("p", { class: "empty" }, `No ${side.toLowerCase()} ideas on the watchlist.`));
  };
  render(app,
    pageHead("Watchlist", `Ideas you are watching. Each stays for ${WATCH_DAYS} market days after the day you added it, then it is removed.`),
    h("p", { class: "note" }, "Add from the stock screener or the suggested index trades with “Move to watchlist”. “Add to My stock trades” (or My index trades) opens the trade form with the saved levels; after you save, the idea leaves the watchlist. Prices shown are the levels when you added it; check the chart icon for the current price."),
    section("Long"), section("Short"));
}

/* Shares / units traded: lots × lot size; older stock trades may have a quantity instead. */
function tradeQty(t, lotFallback) {
  const lot = t.lot_size || lotFallback;
  if (lot) return (t.lots || 1) * lot;
  return t.qty || null;
}
/* Current price and unrealised P&L of an open trade, from the latest scan (stocks:
   hourly screener / Run scan; index futures: every 15 minutes). */
function livePnl(t, tp) {
  const p = tp?.prices?.[String(t.id)];
  if (!p || !isNum(p.px) || !isNum(t.entry)) return null;
  const dir = t.side === "Long" ? 1 : -1;
  const pctv = (p.px / t.entry - 1) * 100 * dir - (t.kind === "index" ? 0 : 0.1);   // same as when it closes
  const lot = t.lot_size || p.lot;
  const q = tradeQty(t, p.lot);
  const inrv = q ? (p.px - t.entry) * dir * q - (t.charges || 0) : null;
  const basis = lot ? `${t.lots || 1} lot${(t.lots || 1) > 1 ? "s" : ""} × ${lot}` : t.qty ? `${t.qty} qty` : "";
  return { px: p.px, t: p.t, pct: pctv, inr: inrv, basis };
}

async function viewTrades(app) {
  const all = await loadTrades();
  const [tpStock, tpIndex] = LIVE ? await Promise.all([doc("trade_prices_stock").catch(() => null), doc("trade_prices_index").catch(() => null)]) : [null, null];
  // 22 Nov 2026: stock trades only; index trades have their own tab (My Index Trades, #/itrades)
  const view = "stock";
  const trades = all.filter((t) => t.kind === view);
  const open = trades.filter((t) => t.status === "open"), closed = trades.filter((t) => t.status === "closed");
  const rerender = () => route();
  // closed trades older than 3 months are kept only as monthly totals (table trade_months)
  let archive = [];
  if (LIVE) {
    const { data, error } = await sb.from("trade_months").select("*").eq("book", "fno");
    if (!error && data) archive = data.filter((r) => r.kind === view);
  }
  const blank = () => ({ n: 0, pctN: 0, w: 0, sum: 0, gain: 0, loss: 0, inrN: 0, inr: 0 });
  const addTrade = (g, t) => {
    g.n += 1;
    const v = t.net_pct_after_cost;
    if (isNum(v)) { g.pctN += 1; g.sum += v; if (v > 0) { g.w += 1; g.gain += v; } else g.loss += v; }
    if (isNum(t.pnl_inr)) { g.inrN += 1; g.inr += t.pnl_inr; }
  };
  const addMonth = (g, r) => {
    g.n += r.trades; g.pctN += r.pct_count; g.w += r.wins; g.sum += r.sum_pct; g.gain += r.gain_pct;
    g.loss += r.loss_pct; g.inrN += r.inr_count; g.inr += r.pnl_inr;
  };
  // financial year (April–March), by the month a trade was closed; "2026-11" -> 2026 (FY 2026-27)
  const closeMonth = (t) => String(t.exit_time || t.entry_time || "").slice(0, 7);
  const fyOf = (m) => { const y = +m.slice(0, 4), mo = +m.slice(5, 7); return mo >= 4 ? y : y - 1; };
  const fyLabel = (y) => `FY ${y}-${String((y + 1) % 100).padStart(2, "0")}`;
  const now = new Date();
  const curFy = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  // totals at the top: current financial year only (starts fresh every 1 April)
  const tot = blank();
  closed.forEach((t) => { const m = closeMonth(t); if (m && fyOf(m) === curFy) addTrade(tot, t); });
  archive.forEach((r) => { if (fyOf(r.month) === curFy) addMonth(tot, r); });
  const pf = tot.loss < 0 ? tot.gain / Math.abs(tot.loss) : null;
  const archivedN = archive.filter((r) => fyOf(r.month) === curFy).reduce((a2, r) => a2 + r.trades, 0);
  const openNote = `${open.length} open${archivedN ? ` · ${archivedN} older than 3 months kept as monthly totals` : ""}`;
  const stats = h("div", { class: "stats" },
    stat("Closed trades", tot.n, openNote),
    stat("Win rate", tot.pctN ? `${Math.round((tot.w / tot.pctN) * 100)}%` : "–", `${tot.w} won, ${tot.pctN - tot.w} lost`),
    stat("Average per trade", tot.pctN ? pct(tot.sum / tot.pctN) : "–", "Net % after costs", sign(tot.sum)),
    stat("Profit factor", isNum(pf) ? pf.toFixed(2) : "–", "Total % won ÷ total % lost"),
    stat("Net P&L in %", tot.pctN ? pct(tot.sum) : "–", "Sum of net % of closed trades", sign(tot.sum)),
    stat("Net P&L in ₹", tot.inrN ? inr(tot.inr) : "–", "Closed trades, lots × lot size", sign(tot.inr)));

  // month-wise: by the month a trade was closed (entry month if no exit time was recorded)
  const months = {};
  for (const t of closed) {
    const m = String(t.exit_time || t.entry_time || "").slice(0, 7);
    if (m) addTrade(months[m] ||= blank(), t);
  }
  for (const r of archive) addMonth(months[r.month] ||= blank(), r);
  const monthRows = Object.keys(months).sort().reverse().map((m) => {
    const g = months[m];
    const label = new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "numeric" });
    return h("tr", { style: "cursor:default" }, h("td", { class: "l name" }, label), h("td", null, g.n),
      h("td", null, `${g.w} / ${g.pctN - g.w}`), h("td", null, g.pctN ? `${Math.round((g.w / g.pctN) * 100)}%` : "–"),
      h("td", { class: sign(g.sum) }, pct(g.sum)), h("td", { class: sign(g.sum) }, g.pctN ? pct(g.sum / g.pctN) : "–"),
      h("td", null, g.loss < 0 ? (g.gain / Math.abs(g.loss)).toFixed(2) : g.pctN ? "∞" : "–"), h("td", { class: sign(g.inr) }, g.inrN ? inr(g.inr) : "–"));
  });
  const monthTable = h("table", null,
    h("thead", null, h("tr", null, ["Month", "Trades", "Won / lost", "Win rate", "Net %", "Avg per trade", "Profit factor", "Net ₹"].map((c, i) => h("th", { class: i === 0 ? "l" : null }, c)))),
    h("tbody", null, monthRows));

  // year by year: completed financial years (Apr–Mar); the running year stays in the totals at the top
  const years = {};
  for (const m of Object.keys(months)) {
    const y = fyOf(m);
    if (y >= curFy) continue;
    const g = years[y] ||= blank(), s = months[m];
    for (const k of Object.keys(g)) g[k] += s[k];
  }
  const yearRows = Object.keys(years).map(Number).sort((a2, b2) => b2 - a2).map((y) => {
    const g = years[y];
    return h("tr", { style: "cursor:default" }, h("td", { class: "l name" }, fyLabel(y), h("small", null, `Apr ${y} – Mar ${y + 1}`)), h("td", null, g.n),
      h("td", null, `${g.w} / ${g.pctN - g.w}`), h("td", null, g.pctN ? `${Math.round((g.w / g.pctN) * 100)}%` : "–"),
      h("td", { class: sign(g.sum) }, pct(g.sum)), h("td", { class: sign(g.sum) }, g.pctN ? pct(g.sum / g.pctN) : "–"),
      h("td", null, g.loss < 0 ? (g.gain / Math.abs(g.loss)).toFixed(2) : g.pctN ? "∞" : "–"), h("td", { class: sign(g.inr) }, g.inrN ? inr(g.inr) : "–"));
  });
  const yearTable = h("table", null,
    h("thead", null, h("tr", null, ["Financial year", "Trades", "Won / lost", "Win rate", "Net %", "Avg per trade", "Profit factor", "Net ₹"].map((c, i) => h("th", { class: i === 0 ? "l" : null }, c)))),
    h("tbody", null, yearRows));

  const row = (t, isOpen) => h("tr", { style: "cursor:default" },
    h("td", { class: "l" }, when(t.entry_time)),
    h("td", { class: "l name" }, t.symbol, chartLink(t.symbol, t.kind === "index" ? "fut" : "stock", "60"), h("small", null, `${t.kind === "index" ? "Index futures" : (t.source || "stock")}${t.lot_size ? ` · ${t.lots || 1} × ${t.lot_size}` : ""}`)),
    h("td", { class: "l" }, sideTag(t.side)),
    h("td", null, fmt(t.entry)), h("td", null, fmt(t.stop)), h("td", null, fmt(t.target)),
    ...(isOpen ? (() => {
      const L = livePnl(t, t.kind === "index" ? tpIndex : tpStock);
      return [
        h("td", { class: "live-cell", title: L ? `Price at ${when(L.t)}` : "Updated by the next scan" }, L ? [fmt(L.px), h("small", null, when(L.t))] : h("span", { class: "muted" }, "–")),
        h("td", { class: L ? sign(L.pct) : null }, L ? pct(L.pct) : "–"),
        h("td", { class: `live-cell ${L && isNum(L.inr) ? sign(L.inr) : ""}`, title: L?.basis || (t.kind === "stock" ? "Add a quantity to see rupees" : "Add the lot size to see rupees") },
          L && isNum(L.inr) ? [inr(L.inr), h("small", null, L.basis)] : "–")];
    })() : []),
    isOpen ? null : h("td", null, fmt(t.exit)),
    isOpen ? null : h("td", { class: "l" }, t.exit_reason || "–"),
    isOpen ? null : h("td", { class: sign(t.net_pct_after_cost) }, pct(t.net_pct_after_cost)),
    isOpen ? null : h("td", { class: sign(t.pnl_inr) }, inr(t.pnl_inr)),
    h("td", { class: "l" }, h("div", { class: "btn-row" },
      isOpen ? h("button", { class: "btn small", type: "button", onclick: () => closeDialog(t, rerender) }, "Close") : null,
      isOpen || canFix(t) ? h("button", { class: "btn small", type: "button", onclick: () => tradeDialog(t, rerender) }, "Edit") : h("span", { class: "muted", title: "Closed trades are locked" }, "Locked"),
      !isOpen && canFix(t) ? h("button", { class: "btn small", type: "button", onclick: () => reopenTrade(t, rerender) }, "Reopen") : null,
      !isOpen && canFix(t) ? h("small", { class: "muted", title: "Closed trades lock after the 7:40 pm check" }, fixLabel(t)) : null,
      isOpen ? h("button", { class: "btn small", type: "button", onclick: async () => { if (confirm(`Delete the ${t.symbol} trade? This cannot be undone.`)) { await deleteTrade(t.id); rerender(); } } }, "Delete") : null)));
  const table = (rows, isOpen) => h("table", null,
    h("thead", null, h("tr", null, ["Entry time", "Symbol", "Side", "Entry", "Stop", "Target", ...(isOpen ? ["Now", "P&L %", "P&L ₹"] : ["Exit", "Reason", "Net %", "P&L ₹"]), ""].map((c, i) =>
      h("th", { class: [0, 1, 2].includes(i) || c === "Reason" ? "l" : null }, c)))),
    h("tbody", null, rows.map((t) => row(t, isOpen))));
  render(app, 
    pageHead("My stock trades", LIVE ? "Saved to your private database; index trades are in My Index Trades" : "Preview: changes are not saved"),
    h("div", { class: "filters" },
      h("button", { class: "btn primary", type: "button", onclick: () => tradeDialog({ kind: "stock" }, rerender) }, "Add a trade"),
      h("button", { class: "btn", type: "button", onclick: () => exportCsv(trades) }, "Export CSV")),
    h("p", { class: "note" }, "Open trades close automatically: stocks from the Price Action and Price+OI tabs only at the stop (close the rest by hand; the target is shown), older stock trades at the stop, target or after 5 sessions (hourly candles). \"Now\" is the price at the latest check: every hour and when you press Run scan. P&L ₹ = (sell − buy) × lots × lot size − charges (long: sell = exit, buy = entry; short: sell = entry, buy = exit). P&L % is after 0.1% costs."),
    h("div", { class: "section-head" }, h("h2", null, `This financial year · ${fyLabel(curFy)}`),
      h("p", null, `Closed trades from 1 Apr ${curFy} to 31 Mar ${curFy + 1}. On 1 April the totals start fresh and this year moves to “Year by year”.`)),
    stats,
    yearRows.length ? h("section", null, h("div", { class: "section-head" }, h("h2", null, "Year by year"), h("p", null, "Completed financial years (April–March), by the date trades were closed.")),
      h("div", { class: "panel" }, h("div", { class: "table-scroll" }, yearTable))) : null,
    monthRows.length ? h("section", null, h("div", { class: "section-head" }, h("h2", null, "Month by month"), h("p", null, "Closed trades, by the month they were closed. Trade details are kept for 3 months; monthly totals are kept for good.")),
      h("div", { class: "panel" }, h("div", { class: "table-scroll" }, monthTable))) : null,
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `Open (${open.length})`)),
      open.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, table(open, true))) : h("p", { class: "empty" }, "No open trades.")),
    h("section", null, h("div", { class: "section-head" }, h("h2", null, `Closed (${closed.length})`)),
      closed.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, table(closed, false))) : h("p", { class: "empty" }, "No closed trades yet.")));
}
function exportCsv(rows) {
  const cols = ["entry_time", "kind", "symbol", "side", "entry", "stop", "target", "exit_time", "exit", "exit_reason", "status",
    "net_pct_after_cost", "pnl_inr", "lots", "lot_size", "qty", "expiry", "method", "source", "notes"];
  const esc = (v) => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
  const a = h("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: "trade_journal.csv" });
  document.body.append(a); a.click(); a.remove();
}

// ------------------------------------------------------------------ sign-in
function viewSignIn(app, message) {
  const email = h("input", { type: "email", value: CFG.email || "", required: true, autocomplete: "username" });
  const pass = h("input", { type: "password", required: true, autocomplete: "current-password" });
  const msg = h("p", { class: "err", role: "status" }, message || "");
  const show = h("label", { class: "toggle", style: "margin-top:8px" },
    h("input", { type: "checkbox", onchange: (e) => { pass.type = e.target.checked ? "text" : "password"; } }), "Show password");
  const btn = h("button", { class: "btn primary", type: "submit" }, "Sign in");
  const form = h("form", { class: "panel signin" },
    h("h1", null, "Sign in"),
    h("p", { class: "intro" }, "This desk is private. You stay signed in on this device until you sign out."),
    h("label", { class: "note" }, "Email", email), h("div", { style: "height:10px" }),
    h("label", { class: "note" }, "Password", pass), show, h("div", { style: "height:14px" }),
    btn, msg);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    btn.disabled = true;
    msg.textContent = "";
    const { error } = await sb.auth.signInWithPassword({ email: email.value.trim(), password: pass.value });
    btn.disabled = false;
    if (error) msg.textContent = /invalid/i.test(error.message) ? "Email or password is wrong." : `Could not sign in: ${error.message}`;
    else route();
  });
  render(app, form);
}

// ------------------------------------------------------------------ track record (signal log)
async function loadSignals() {
  if (LIVE) {
    const { data, error } = await sb.from("signal_log").select("*").order("signal_time", { ascending: false }).limit(5000);
    if (error) throw new Error(/signal_log|does not exist|schema cache/i.test(error.message)
      ? "the signal log table is not set up yet (run supabase/010_signal_log.sql in Supabase)" : error.message);
    return data;
  }
  const r = await fetch("sample/signal_log.json", { cache: "no-cache" });
  return r.ok ? r.json() : [];
}

async function viewRecord(app) {
  // 7 Dec 2026 (his decision): the Track record tests only the Top 5 of Price Action ("pa") and Price+OI ("po"),
  // rule set v2. Other ideas, rejected setups, base 3 and v1 rows were deleted. Exits: stop, 1:2 target or
  // 5 sessions. A candle that reaches both the stop and the target is "unclear" and left out of every average.
  const rulesOf = (r) => (r.info && r.info.rules) || "old";
  const rows = await loadSignals();
  const shown = rows.filter((r) => ["pa", "po"].includes(rulesOf(r)) && r.kind === "idea" && r.top_rank);
  const res = (r) => r.result;
  const net = (r) => +r.net_pct;
  const rr = (r) => +r.r_mult;
  const finished = (r) => res(r) && !["no data", "no valid stop", "unclear"].includes(res(r));
  const info = (r) => r.info || {};
  const RULE_NAME = { pa: "Price Action", po: "Price+OI" };
  const pa = shown.filter((r) => rulesOf(r) === "pa");
  const po = shown.filter((r) => rulesOf(r) === "po");

  const agg = (rows) => {
    const f = rows.filter(finished);
    const n = f.length, wins = f.filter((r) => net(r) > 0);
    const gain = wins.reduce((a, r) => a + net(r), 0), loss = f.filter((r) => net(r) <= 0).reduce((a, r) => a + net(r), 0);
    const mf = f.filter((r) => isNum(+r.mfe_r) && r.mfe_r != null);
    return { signals: rows.length, n, unclear: rows.filter((r) => res(r) === "unclear").length,
      target: f.filter((r) => res(r) === "target").length, stop: f.filter((r) => res(r) === "stop").length,
      time: f.filter((r) => res(r) === "time").length,
      win: n ? (wins.length / n) * 100 : null, avg: n ? f.reduce((a, r) => a + net(r), 0) / n : null,
      r: n ? f.reduce((a, r) => a + rr(r), 0) / n : null, pf: loss < 0 ? gain / -loss : n && gain > 0 ? Infinity : null,
      oneR: mf.length ? (mf.filter((r) => +r.mfe_r >= 1).length / mf.length) * 100 : null };
  };
  const MIN_N = 20;
  const rFmt = (v) => (isNum(v) ? `${v > 0 ? "+" : ""}${v.toFixed(2)}R` : "–");
  const groupRow = (label, note, rows) => {
    const g = agg(rows);
    return h("tr", { class: g.n < MIN_N ? "few" : null, style: "cursor:default" },
      h("td", { class: "l" }, label, note ? h("small", null, note) : null),
      h("td", null, g.signals), h("td", null, g.n),
      h("td", { title: "Target / Stop / 5 sessions" }, g.n ? `${g.target} / ${g.stop} / ${g.time}` : "–"),
      h("td", null, g.unclear || "–"),
      h("td", null, isNum(g.win) ? `${Math.round(g.win)}%` : "–"),
      h("td", { class: sign(g.avg) }, pct(g.avg)), h("td", { class: sign(g.r) }, rFmt(g.r)),
      h("td", null, g.pf === Infinity ? "∞" : isNum(g.pf) ? g.pf.toFixed(2) : "–"),
      h("td", null, isNum(g.oneR) ? `${Math.round(g.oneR)}%` : "–"));
  };
  const groupTable = (title, sub, rows) => h("section", null,
    h("div", { class: "section-head" }, h("h2", null, title), sub ? h("p", null, sub) : null),
    h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", { class: "tr-groups" },
      h("thead", null, h("tr", null, ["Group", "Signals", "Finished", "Target / Stop / 5 sess.", "Unclear", "Win rate", "Avg net %", "Avg R", "Profit factor", "Reached 1R"].map((c, i) =>
        h("th", { class: i ? null : "l" }, c)))),
      h("tbody", null, rows.map(([label, note, list]) => groupRow(label, note, list)))))));

  const kindOf = (r) => info(r).kind;
  const isBase = (r) => !["rejection", "shakeout"].includes(kindOf(r));
  const LIVE_FROM = "2026-12-08";   // v2 on the live lists from 8 Dec 2026; earlier rows = v2 verdicts on the v1 lists
  const sets = (rows, extra) => [
    ["Top 5", null, rows],
    ["Top 5, from 8 Dec 2026", "Live v2 lists (earlier rows: v2-passing ideas of the old lists, re-ranked)", rows.filter((r) => String(r.signal_time) >= LIVE_FROM)],
    ["Rank #1–2", null, rows.filter((r) => r.top_rank <= 2)],
    ["Rank #3–5", null, rows.filter((r) => r.top_rank >= 3)],
    ["Base breakouts", "Base 1 or 2, including a flattening EMA", rows.filter(isBase)],
    ["Shakeout in the base", null, rows.filter((r) => kindOf(r) === "shakeout")],
    ["Rejection at the 50 EMA", null, rows.filter((r) => kindOf(r) === "rejection")],
  ].concat(extra || []);
  const poExtra = [
    ["OI in the breakout candle", null, po.filter((r) => info(r).confirm === "breakout candle")],
    ["OI in the next candle", "One-candle wait; entry a candle later", po.filter((r) => info(r).confirm === "next candle")],
  ];
  const detail = (rows) => [
    ["Rising 50 EMA", null, rows.filter((r) => info(r).state === "rising")],
    ["Falling 50 EMA", null, rows.filter((r) => info(r).state === "falling")],
    ["Base 1", null, rows.filter((r) => info(r).base_no === 1)],
    ["Base 2", null, rows.filter((r) => info(r).base_no === 2)],
    ["Sector leading", null, rows.filter((r) => info(r).sector)],
    ["No sector boost", null, rows.filter((r) => !info(r).sector)],
    ["Market calm (Nifty efficiency ≥ 0.30)", null, rows.filter((r) => info(r).v2 && !info(r).v2.market_chop)],
    ["Market choppy (Nifty efficiency < 0.30)", null, rows.filter((r) => info(r).v2 && info(r).v2.market_chop)],
    ["Longs", null, rows.filter((r) => r.side === "Long")],
    ["Shorts", null, rows.filter((r) => r.side === "Short")],
  ];
  const aPA = agg(pa), aPO = agg(po);
  const unclearN = shown.filter((r) => res(r) === "unclear").length;
  const openN = shown.filter((r) => !res(r) && !r.done).length;
  const first = shown.length ? shown[shown.length - 1].signal_time : null;
  const stats = h("div", { class: "stats" },
    stat("Top 5 ideas logged", shown.length, `${pa.length} Price Action, ${po.length} Price+OI${first ? ` · since ${dayLabel(first)}` : ""}`),
    stat("Still running", openN, "Not finished yet"),
    stat("Price Action", rFmt(aPA.r), `${aPA.n} finished · win ${isNum(aPA.win) ? Math.round(aPA.win) + "%" : "–"} · avg ${pct(aPA.avg)}`, sign(aPA.r)),
    stat("Price+OI", rFmt(aPO.r), `${aPO.n} finished · win ${isNum(aPO.win) ? Math.round(aPO.win) + "%" : "–"} · avg ${pct(aPO.avg)}`, sign(aPO.r)),
    stat("Unclear", unclearN, "Stop and target in one candle; left out"));

  const resTag = (r) => {
    const v = res(r);
    if (!v) return h("span", { class: "muted" }, "running");
    return h("span", { class: `res-tag ${v}`, title: v === "unclear" ? "One candle reached both the stop and the target" : "" },
      { target: "Target", stop: "Stop", time: "5 sessions", unclear: "Unclear" }[v] || v);
  };
  const recent = h("table", null,
    h("thead", null, h("tr", null, ["Signal", "Stock", "Side", "Tab", "Rank", "Setup", "Score", "Warnings", "Result", "Net %", "R", "Best R"].map((c, i) =>
      h("th", { class: i < 6 || i === 8 ? "l" : null }, c)))),
    h("tbody", null, shown.slice(0, 80).map((r) => {
      const w = info(r).warnings || [];
      return h("tr", { style: "cursor:default" },
        h("td", { class: "l" }, when(r.signal_time)),
        h("td", { class: "l name" }, r.symbol, chartLink(r.symbol)),
        h("td", { class: "l" }, sideTag(r.side)),
        h("td", { class: "l" }, RULE_NAME[rulesOf(r)]),
        h("td", { class: "l" }, h("span", { class: "flag fno" }, `Top ${r.top_rank}`)),
        h("td", { class: "l" }, info(r).setup || "–"),
        h("td", null, isNum(+r.score) && r.score != null ? Math.round(r.score) : "–"),
        h("td", null, w.length ? h("span", { class: "warn-count", title: w.join("\n") }, w.length) : "–"),
        h("td", { class: "l" }, resTag(r)),
        h("td", { class: finished(r) ? sign(net(r)) : null }, finished(r) ? pct(net(r)) : "–"),
        h("td", { class: finished(r) ? sign(rr(r)) : null }, finished(r) ? rFmt(rr(r)) : "–"),
        h("td", null, r.mfe_r != null ? `${(+r.mfe_r).toFixed(1)}R` : "–"));
    })));

  render(app,
    pageHead("Stock track records", LIVE ? "Top 5 of Price Action and Price+OI, rule set v2 (index ideas: Index Track Record)" : "Preview: sample data"),
    h("p", { class: "intro" }, "Since 7 Dec 2026 only the Top 5 of each screener tab is tested, under rule set v2 (no choppy stocks, nothing against its daily trend or the market, no flat 50 EMA, no results within 5 sessions). Each idea is saved the first time a scan puts it in the Top 5, with its rank, setup, score and warnings. Later scans fill in what happened from the entry candle's open: the stop, the 1:2 target, or the close of the 5th session. If one candle reaches both the stop and the target, the order is unknown, so the signal is marked Unclear and left out of the averages. R = result ÷ the risk to the stop (target +2R, stop −1R). Net % is after 0.1% costs. Reached 1R = at least 1R in profit at some point. Greyed rows have fewer than 20 finished signals: too few to judge. Rows before 8 Dec 2026 are the v2-passing ideas of the old lists, re-ranked by score within their scan; v1, other ideas, rejected setups and base 3 were deleted on 7 Dec 2026."),
    shown.length ? stats : h("p", { class: "empty" }, "No signals logged yet. New Top 5 ideas appear with the next stock scan."),
    pa.length ? groupTable("Price Action Top 5", "Chart only. Stop, 1:2 target or 5 sessions", sets(pa)) : null,
    po.length ? groupTable("Price+OI Top 5", "Chart + futures OI. Stop, 1:2 target or 5 sessions", sets(po, poExtra)) : null,
    pa.length ? groupTable("Price Action details", "Which kind of setup works", detail(pa)) : null,
    po.length ? groupTable("Price+OI details", "Which kind of setup works", detail(po)) : null,
    shown.length ? h("section", null, h("div", { class: "section-head" }, h("h2", null, "Latest Top 5 signals"), h("p", null, "Newest first, up to 80")),
      h("div", { class: "panel" }, h("div", { class: "table-scroll" }, recent))) : null);
}

// ------------------------------------------------------------------ readme: current rules and scoring
/* Static text: keep in step with desk/config.py, desk/screener.py, desk/signals.py,
   desk/engine.py and desk/journal.py when a rule changes. */
function viewReadme(app) {
  const sec = (title, sub, ...kids) => h("section", null,
    h("div", { class: "section-head" }, h("h2", null, title), sub ? h("p", null, sub) : null), ...kids);
  const list = (items) => h("ul", { class: "readme-list" }, items.map((t) => h("li", null, t)));
  const tbl = (head, rows) => h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", { class: "static readme-tbl" },
    h("thead", null, h("tr", null, head.map((c, i) => h("th", { class: "l" }, c)))),
    h("tbody", null, rows.map((r) => h("tr", { style: "cursor:default" }, r.map((c, i) => h("td", { class: i === 0 ? "l name" : "l" }, c))))))));
  const tag = (t, cls) => h("span", { class: `flag ${cls || ""}` }, t);

  render(app,
    pageHead("Readme", "How the desk decides: the rules and scores in use today"),
    h("p", { class: "intro" }, "Personal analysis only, not investment advice. Exchange feeds are unofficial NSE/BSE website endpoints and can change without notice."),

    sec("F&O stock screener", "Live rules since 6 Nov 2026: two tabs, Price Action (default) and Price+OI",
      h("h3", { class: "readme-h" }, "1. 50 EMA state"),
      list([
        "Hourly candles, 50 EMA on the close. The slope over the 20 candles before the signal (about 3 sessions) sets the state: rising above +0.5%, flat between −0.5% and +0.5%, falling below −0.5%.",
        "Setups are checked on the last 2 completed hourly candles at every scan.",
      ]),
      h("h3", { class: "readme-h" }, "2. Base and breakout"),
      list([
        "Base: 7 to 30 candles before the breakout whose high–low range is at most 1.5× the stock's average daily range (last 20 sessions), moving sideways: the move from its first close to its last is at most half its range (a rising or falling leg is not a base).",
        "Breakout: a solid candle (body at least 50% of its range, close in the top third) closes above the base high and above the 50 EMA. Short: the mirror, below the base low and the EMA. A gap in the trade's direction counts as part of the candle (body measured from the previous close).",
        "The longest qualifying base is used; if the longest one fails a rule, shorter bases (down to 7 candles) are tried.",
        "Base count: only bases on the trade's side of the 50 EMA count (above it for Longs, below it for Shorts, 80% of closes), stepping one way since price crossed the EMA; each new base starts after the previous breakout. A close on the other side of the EMA resets the count, so a zig-zag never builds one. Only the 1st and 2nd base are taken; later ones are shown as late.",
      ]),
      h("h3", { class: "readme-h" }, "3. Which setups count"),
      tbl(["50 EMA", "Long", "Short"], [
        ["Rising", "Base 1 or 2, with 80% of the base's closes at or above the EMA. Or a rejection at the EMA: price had been above it, the candle's low touches or pierces it and it closes back at or above it, with a lower wick of at least half the candle and the close in the upper half (stop below the wick). It must also pass the rejection checks below.", "None. The 1st breakdown below a rising EMA is ignored."],
        ["Flat", "Base 1 or 2, held above the EMA (80% of closes).", "A base more than 1% below the EMA (80% of closes) breaks down."],
        ["Falling", "The 1st breakout above it is ignored (selling not absorbed). Counts only after price has held above the EMA for 7+ candles and formed a base.", "A base below the EMA breaks down, or a rejection: price had been below it, the candle's high touches or pierces the EMA and it closes back at or below it, with an upper wick of at least half the candle and the close in the lower half (stop above the wick)."],
        ["Flattening", "After a fall, the EMA has gone flat over the last 7 candles (changed less than 0.15%) and a base sits on it (80% of closes no more than 0.3% below it): breakout above the base and the EMA.", "After a rise, the same flat EMA with a base on or just under it (80% of closes no more than 0.3% above it): breakdown below the base and the EMA. Example: ICICIBANK 24 Apr 2026, 9:15."],
      ]),
      h("h3", { class: "readme-h" }, "4. Entry, stop, target, exit"),
      list([
        "Entry: the next candle's open (Price+OI with OI in the next candle: one candle later).",
        "Rejection checks (all must pass, both sides): A. the rejection candle is at least 1.5× the stock's usual candle for that hour; B. its wick is at least 0.5× the average daily range; C. the wick went at least 0.25× the daily range past the EMA (a real shakeout, not a light touch); D. the next candle closes beyond the rejection candle's close (above for a Long) without touching the stop, and entry is at the open of the candle after that. Shakeout in the base (Long on a rising or flat EMA, Short the mirror on a falling or flat EMA): a base that qualifies (base 1 or 2, held on the trade's side of the EMA), then a candle dips below the base low by at least 0.25× the daily range and closes back inside the base and above the EMA, with a lower wick of at least half the candle and at least 0.4× the daily range, close in the upper half. Entry at the next open (no wait), stop below the shakeout wick. At most 2 rejection + shakeout setups in each Top 5. Rejections that fail are not listed.",
        "Stop: if the breakout candle's range is 2% of price or more, 0.1% beyond its low (high for a Short); otherwise 0.1% beyond the base low (high). Rejections: beyond the rejection candle's wick. A stop more than 5% from entry is skipped.",
        "Target: 1:2, shown only. Your trades close automatically only at the stop; otherwise you close them by hand.",
        "Track record (Top 5 only): stop, 1:2 target or 5 sessions, whichever comes first.",
      ]),
      h("h3", { class: "readme-h" }, "5. Price+OI: futures OI"),
      list([
        "Signal-hour OI: futures OI (all expiries) over the breakout candle, from the snapshot taken just after it opened to the one just after it closed. For the 9:15 candle: from yesterday's closing OI.",
        "Usual hourly OI: the stock's average absolute hourly OI change over the stored snapshots (about 10 sessions). The first hour has its own usual (1.65× a normal hour until 3 days of history exist).",
        "Needed: build-up in the trade's direction of at least 1.5× usual. Rising or falling 50 EMA also needs the day's futures build-up in the trade's direction; on a flat EMA the day's OI only adds points.",
        "One-candle wait: if the breakout candle has no surge, the setup shows under Waiting for OI. If the next candle brings the surge and price stays beyond the base, it becomes an idea with entry one candle later; if not, it is dropped and logged as rejected by OI.",
      ]),
      h("h3", { class: "readme-h" }, "6. Top 5 score"),
      tbl(["Part", "Price Action", "Price+OI", "How it is measured"], [
        ["Candle strength", "14", "10", "Body 50% → 0, 80%+ → full; close in the top third → 0, top 10% → full (averaged)."],
        ["Candle size", "11", "8", "Range vs the usual for that hour (last 10 sessions): 1× → 0, 2×+ → full."],
        ["Volume", "10", "7", "Volume vs the usual for that hour: 1× → 0, 2×+ → full. Missing (Yahoo's 9:15 candle): half."],
        ["Base tightness", "16", "12", "Base range vs the daily range: 1.5× → 0, 0.5× or tighter → full."],
        ["Base length", "11", "8", "7 candles → 0, 21+ → full."],
        ["Near the 50 EMA", "14", "10", "Breakout close vs the EMA: 2% or less → full, 6%+ → 0."],
        ["Breakout margin", "14", "10", "Close beyond the base: just beyond → 0, 1%+ → full."],
        ["Signal-hour OI", "–", "15", "1.5× usual → 5, 4×+ usual → 15."],
        ["Day OI", "–", "10", "The day's build-up in the trade's direction: 0% → 0, 8%+ → 10."],
        ["Rejection setups", "same slots", "same slots", "No base, so the slots measure the rejection instead: candle strength → wick strength (half wick size vs the daily range: 0.3× = 0, 1×+ = full; half close position); base tightness → first touch (no earlier EMA touch in ~3 sessions = full, 3+ = 0); base length → stop room (stop 0.25× the daily range = 0, 0.6×+ = full); near 50 EMA → trend strength (EMA slope 0.5% = 0, 2%+ = full over 20 candles); breakout margin → shakeout depth (how far the wick went past the EMA: 0 = 0, 0.5× the daily range+ = full)."],
        ["Sector", "10", "10", "Long: sector Leading or Improving on the Sector Strength RRG. Short: Lagging or Weakening."],
      ]),
      h("h3", { class: "readme-h" }, "7. Warnings (never remove an idea)"),
      tbl(["Warning", "When"], [
        ["F&O ban", "The stock is in NSE's F&O ban list today (no new positions allowed)."],
        ["Results", "Quarterly results within 5 sessions (dates from Sector Strength)."],
        ["Stop distance", "Stop closer than 0.4% from the entry (noise can hit it)."],
        ["Daily trend", "Long below / Short above the 20-day simple average of daily closes."],
        ["Market regime", "Long while Sector Strength's regime light is Red, or Short while it is Green."],
        ["Breakout volume", "Breakout candle's volume below the usual for that hour."],
        ["Candle size", "Range below 0.6× (small) or above 2.5× (very big) the usual for that hour."],
        ["Chop", "4 or more 50 EMA crosses in the 3 sessions before the signal: not listed (rules v2)."],
      ]),
      h("h3", { class: "readme-h" }, "8. All trade ideas today"),
      list([
        "Every run's ideas are kept for the day, per tab, as Run 1 (about 10:19), Run 2 (11:19) … plus any Run scanner presses. A setup already listed in an earlier run is tagged “also Run N”; “also PA” / “also P+OI” means it qualifies on the other tab too.",
      ]),
      h("h3", { class: "readme-h" }, "9. Rules v2 (on both lists since 7 Dec 2026)"),
      list([
        "A setup is listed (and can reach the Top 5) only if it passes all of these: the stock is not choppy (fewer than 4 crosses of the 50 EMA in the 3 sessions before the signal); it is not against its daily trend (Long above / Short below its 20-day average); the 50 EMA is not flat; no quarterly results within 5 sessions; and it is not against the market (no Shorts while Nifty 50 closed above its 20-day average the day before, no Longs while below). Setups that fail are shown at the bottom of the tab with the reason.",
        "Choppy market: when Nifty's 10-day efficiency ratio (net move ÷ the sum of daily moves) is below 0.30, the card says so. Shown only; it does not remove ideas.",
        "Why: the Stock Track Records review of 30 Nov 2026 (project doc fno-desk-stock-record-review-2026-11-30). The old v1 lists and the original 50 EMA cross rules were removed on 7 Dec 2026.",
      ])),

    sec("Stock Track Records", "Top 5 of Price Action and Price+OI, rule set v2 (since 7 Dec 2026)",
      list([
        "Each tab's Top 5 is saved the first time a scan puts an idea in it, with its rank, setup, score parts and warnings. Ideas outside the Top 5, rejected setups and base 3 are no longer logged; their old records, and the v1 records, were deleted on 7 Dec 2026.",
        "Rows before 8 Dec 2026 are the v2-passing ideas of the old lists, re-ranked by score within the scan that first listed them.",
        "Later scans fill in the result from the entry candle's open: the stop, the 1:2 target, or the close of the 5th session, whichever comes first. If one candle reaches both the stop and the target, the order is unknown: the signal is marked Unclear and left out of win rate, R and profit factor.",
        "R = result ÷ risk to the stop (target +2R, stop −1R). Net % is after 0.1% costs. Reached 1R = at least 1R in profit at some point. Groups with fewer than 20 finished signals are greyed out.",
      ])),

    sec("F&O Index Screener: suggested trades", "Greeks engine since 23 Nov 2026, rule set v4 (market condition) since 8 Dec 2026; for the index card you click (bottom of the tab; a tab of its own until 6 Dec 2026)",
      h("h3", { class: "readme-h" }, "1. Greeks from the free option chain"),
      list([
        "Black-76 on each expiry's forward price. Forward from put-call parity on the strikes nearest spot (F = K + (call − put) ÷ discount), so no dividend guess is needed and SENSEX works without a futures feed; the futures price, then spot, are fall-backs.",
        "Time to expiry to 3:30 pm on expiry day (never under 15 minutes). One IV per strike, solved from the out-of-the-money option's LTP (calls at and above the forward, puts below); stale or missing prices are filled from the neighbours. Delta, gamma, theta (points per day) and vega (points per vol point) follow.",
        "Chain readings: ATM IV; 25-delta skew (put IV − call IV at delta 0.25); call and put gamma walls (largest gamma × OI above / below the forward) and the pin strike; writers' net delta (all open OI read as written, −1 to +1).",
        "Gamma walls are picked around spot each snapshot (call wall above, put wall below). A breakout is spot beyond the wall as it stood earlier: 60 minutes ago intraday, the previous session's last reading for swing. On the Option chain chart: ▲/▼ = spot held beyond the wall of 2 snapshots earlier for 2 snapshots (30 minutes); ○ = spot came within 0.12% of a wall and turned back 0.10% or more by the next snapshot. The chart markers are for reading only; no rule uses them. On the chart only (26 Nov 2026), a wall that spot has crossed by less than 0.3% is kept (\"sticky\") until spot is clearly past it, so a dip of a few points under a wall does not make the line jump to the next strike; the engine still uses the raw walls.",
        "Option chain tab, \"What the Greeks favour\" box (6 Dec 2026; rule set v4 since 8 Dec): for the chosen index and expiry, the market condition and the v4 idea it gives (main and alternative), with the premium, volatility, gamma and playbook readings; \"No trade\" with the reason otherwise. It reads the engine's own ideas, so it never disagrees with the suggested trades on the F&O Index Screener; it covers the two expiries the engine reads (intraday: weekly NIFTY / SENSEX; swing: monthly) and offers a button to switch to them on other expiries. Display only.",
        "Option chain tab, Greeks trend (22 Nov 2026): for the chosen index and expiry, the latest session or the last 5 sessions of spot with the gamma walls and pin, ATM IV with India VIX, the 25-delta put skew, and writers' net delta (table greeks_hist, every 15 minutes).",
      ]),
      h("h3", { class: "readme-h" }, "2. Direction score (−100 to +100)"),
      tbl(["Factor", "Weight", "Intraday", "Swing"], [
        ["Price momentum", "25", "Spot move over the last 30 minutes (from the open in the first 30) in expected-move units; 1.5σ = full", "Today's move and the 3-day move, same units"],
        ["Price structure", "20", "Place in the day's range, vs the open, vs yesterday's close", "Vs the 5- and 20-day averages of closes, and their slope"],
        ["Writer delta flow", "20", "Change in OI × delta over the last 30 minutes, read as written (puts written / calls covered = bullish)", "The day's change in OI × delta"],
        ["Futures build-up", "15", "Last 60 minutes (SENSEX: none, weights rescaled)", "Today"],
        ["Put-skew change", "10", "25-delta skew vs 60 minutes ago: dearer puts = bearish", "Vs yesterday's last reading"],
        ["IV vs price", "10", "Price down + IV up = fear (−1); price up + IV up = buyers chasing (+0.8); price up + IV easing = steady (+0.5); price down + IV easing = weak selling (−0.3)", "Same, vs yesterday"],
      ]),
      list([
        "Each factor is −1 to +1; points = factor × weight, rescaled when a factor has no data yet. Moderate at ±30, Strong at ±55. A direction also needs price to agree: momentum or structure at least 0.15 the same way; otherwise the view stays neutral (\"positions lean … but price has not moved\").",
        "Volatility: three votes — India VIX (≤13 cheap, ≥18 rich), ATM IV vs the lower of 5-day and 10-day realised volatility (below 0.9× cheap, above 1.25× rich; so a market that has gone quiet does not make options look cheap on last week's movement), VIX rank once 20 sessions are stored (≤25 cheap, ≥75 rich). Expanding when ATM IV rises 0.5 vol point in the window or India VIX is up 3%+ today; contracting the mirror. Shown for reading; v4 does not use it (its own premium level is IV ÷ 10-day realised and VIX rank, below).",
        "Gamma regime: spot between the put and call gamma walls with the walls within 2.5 expected moves = range (moves tend to stall); spot beyond the earlier wall = breakout (writers covering adds to the move); otherwise open.",
        "Intraday comparisons (IV, skew, gamma walls) never use the 09:15 snapshot (wide opening quotes); the first reference is 09:30 (30 Nov 2026). No snapshots, ideas or session counts on NSE holidays (list in desk/config.py; 24 Nov 2026 ran on frozen prices before it existed and its ideas are void).",
      ]),
      h("h3", { class: "readme-h" }, "3. Rule set v4: the market condition decides (from 8 Dec 2026)"),
      list([
        "Why: the Index Track Record review of 7 Dec 2026 showed option buying and futures ideas losing on a direction score that was right about half the time; only premium selling made money. His design (7 Dec 2026): pick the structure from the market condition, intraday or swing, and test it first. Backtest: 3 years of hourly candles for all 5 indices and 60 sessions of 15-minute NIFTY / SENSEX, options priced from India VIX and checked against our own stored chains (project doc fno-desk-regime-backtest-2026-12-07). Rule sets v1 / v2 were deleted on 7 Dec 2026; v3 was replaced the same evening before it ran.",
        "There is no Intraday / Swing switch: each index shows its intraday condition (NIFTY / SENSEX only) and its swing condition, with the ideas for each. BANKNIFTY, FINNIFTY and MIDCPNIFTY have only monthly options, so they get swing ideas only.",
        "Top 5 index ideas (all indices), at the top of Suggested trades: the ideas that pass their checks right now, one card per trade (main structure; the alternative as a line inside), each with a Swing or Intraday box by the name. Ranked by backtest strength: swing breakout first (futures + 0.20-delta hedge, profit factor 1.11 over 3 years), then range-day strangles on rich premium, then on normal premium, then the directional trade after a flip (unproven); ties by reward vs risk (swing) or the freshest flip.",
      ]),
      list([
        "Second check at the fill (24 Dec 2026): ideas are filled 15 minutes after they are made. A strangle is moved to the same number of strikes around the ATM of that moment, and dropped if the day has flipped. An intraday directional idea keeps its stop and target distance, measured from the fill (skipped if spot is already past the stop). Swing ideas and AI plans have their stop at a chart level, so they are skipped when spot is closer to it than half the planned distance or the reward is under the risk. Skipped ideas show as void and may be offered again while the signal is fresh.",
        "Swing is test only (24 Dec 2026): 1 of the first 8 breakouts won. The ideas are still shown and logged so the test can go on; the backtest had 41% winners, so 8 trades settle nothing. A swing idea whose stop is closer than 0.15× the average daily range is skipped.",
      ]),
      h("h3", { class: "readme-h" }, "Intraday, NIFTY and SENSEX (weekly chain)"),
      tbl(["Condition", "How it is read", "Idea", "Exit"], [
        ["Range day", "From the 9:30 price: spot stays within ±1× the day's expected move (9:30 price × ATM IV × √(345 min ÷ 375 ÷ 252)), and India VIX is not up more than 1.5× its usual daily change (20-day average)", "Short strangle, entered 9:30–10:30: rich premium (IV ≥ 1.2× 10-day realised, or VIX rank ≥ 60) 2 strikes out each side; normal premium 4 strikes out; very low premium (IV < 0.9× realised, or VIX rank < 25) no trade. Not on event days (RBI policy etc.). Naked, his choice.", "Closed when the day flips (spot leaves the band or VIX passes its spike level), at a loss of 30% of the credit, or at 3:15 pm"],
        ["Flip", "The first time either test above fails; the day stays a flip day", "A directional trade in the move's direction (after a VIX spike, which has no direction of its own: spot vs yesterday's close, and the direction score must agree by 10 points or more, else wait; fixed 24 Dec 2026), within 30 minutes of the flip and before 2 pm: buy the ATM weekly option; when VIX / IV is spiking or premium is rich, futures + an OTM option (the strike nearest 0.20 delta, within 0.20–0.50, with good OI) instead (no naked buying on expensive premium). Both are shown; the main one is logged.", "Stop 0.5× the day's expected move against the entry, target 1.5× that, square off at 3:15 pm"],
      ]),
      list([
        "Backtest: selling only on rich-premium days made +₹43k over 54 days (76% won); a 0.5× band exit cost money (intraday moves mostly come back), the VIX-spike exit added about ₹30k, and a 30%-of-credit stop was the best stop. The strangle beat the iron fly (the wings cost more than they saved). Normal-premium days were about flat with the 4-strike strangle; he chose to trade them. The directional trade after a flip was inconsistent month to month in the backtest: watch it in the Index Track Record.",
      ]),
      h("h3", { class: "readme-h" }, "Swing, all 5 indices (monthly chain, 7+ days to expiry, else next month)"),
      tbl(["Condition", "How it is read", "Idea", "Exit"], [
        ["Hourly breakout / breakdown", "Base = the last 20 completed hourly candles (about 3 sessions), high–low within 2× the 20-day average daily range, moving sideways (first-to-last close within half the range). The last hourly candle closes beyond the base with a body at least half its range. Counts for 75 minutes after the candle closes; skipped when the target is under 1.2× the risk from the current price.", "Futures + an OTM option (main): the strike nearest 0.20 delta, within 0.20–0.50 delta, among strikes whose OI is at least 25% of the highest OI in that band (8 Dec 2026: the 0.15-delta strikes often had almost no OI). Alternative: ATM option buying, or, when premium is rich (IV ≥ 1.2× 10-day realised or VIX rank ≥ 60) and India VIX is not rising, a credit spread on the other side (sell delta 0.30, buy 0.10, each within ±0.05 delta and with the same OI rule). On rich premium there is no naked buying at all (with VIX rising, futures + hedge only). Both logged. Swing trades are always directional: no iron condors or strangles.", "Stop 0.1% beyond the breakout candle (its middle if the candle is wider than 1 average daily range); target = the base height from the breakout level (option buying also exits when the premium doubles); time exit at 3:15 pm of the 3rd session. Breakouts on the 09:15 opening candle are never traded as they are (8 Dec 2026, his rule; backtest: 10 such trades in 3 years, 20% won). From 10:15, at least 4 fifteen-minute candles must close beyond the middle of the 09:15 candle within a range of half the daily range; then a 15-minute candle (closing by 2:00 pm) must close beyond that range, with the monthly futures showing a build-up in the trade's direction (OI up and price up for a long) and the monthly PCR moving the same way (up for a long) since the day's first reading (SENSEX: PCR only; MIDCPNIFTY: no F&O check, his call, as it reacts less to F&O data). The stop then goes just beyond the 15-minute range; the target stays the base height. Profit protection (8 Dec 2026, his choice): once spot is 1× the risk in profit, the stop trails behind each completed hourly candle's low (high for a short); it only tightens (backtest: profit factor 1.34 → 1.44, wins 42% → 53%). One swing trade per index at a time."],
      ]),
      list([
        "Backtest (415 breakouts, 3 years, per lot after costs): futures + 0.20-delta hedge +₹505 a trade (profit factor 1.11; 0.15-delta +₹634, 0.30-delta +₹254, 0.40-delta −₹5), futures alone +₹1,074 (1.20, positive every year), ATM buying +₹73 (1.02), credit spread +₹122 (1.11; on rich premium +₹453, 1.46), debit spreads lost. 20-candle bases beat 10-candle bases (10 lost after costs). Breakdowns worked better than breakouts. No VIX / IV filter was stable, so swing trades are not filtered by premium.",
        "Every idea shows its legs with delta, net debit or credit, position Greeks per lot, maximum profit and loss and breakevens at expiry, and its checks (greyed when one fails). SENSEX futures are synthetic (ATM call and put).",
        "The direction score and the volatility playbook are still shown for reading; v4 does not use them. The intraday trend scale on the F&O Index Screener still uses the old 5-factor OI score.",
        "All numbers are in desk/config.py (V4_*); the Index Track Record is there to test them live.",
      ])),

    sec("Index Track Record", "Rule set v4",
      list([
        "Logged: only the Top 5 cards of each snapshot (his rule, 8 Dec 2026), each with its main idea and the alternative shown in the card, so the two can be compared. Limits: intraday NIFTY / SENSEX at most one short strangle and one directional card per index a day; swing one breakout at a time per index.",
        "Filled at the next 15-minute snapshot's prices (no look-ahead, last traded prices: real fills are a little worse), marked every 15 minutes from the chain, and closed by its own rules: stop / target (on spot for directional and swing trades; option buying on a swing also when the premium doubles), \"regime\" for a short strangle when the day stops being a range day, the time exit, or expiry.",
        "P&L is per 1 lot. \"After costs\" takes off approximate round-trip charges (brokerage ₹20 an order, STT, exchange charges, stamp duty, GST; desk/costs.py, CHG_* in desk/config.py). R = P&L ÷ risk to the stop. Exits are only checked every 15 minutes, so they can be worse than the level. An idea whose legs have no price at the fill is void.",
        "Older records: v1 / v2 (23 Nov–7 Dec 2026: 395 finished ideas, −₹5.73 lakh after costs; 459 rows in all) were deleted on 7 Dec 2026; the review doc keeps the summary.",
      ])),

    sec("Intraday trend scale (F&O Index Screener)", "Every index; follows the card you click",
      list([
        "The original five OI factors (OI shift, PCR, PCR slope, change-in-OI PCR, futures build-up), read on the index's main chain: weekly for NIFTY and SENSEX, monthly for BANKNIFTY, FINNIFTY and MIDCPNIFTY (monthly expiries only, so readings are usually weaker). Futures build-up uses the last 60 minutes.",
        "SENSEX has no public futures feed, so its futures factor is 0 (4 factors in play).",
        "Total −5 to +5. Zones: Mild at ±1, Moderate at ±2, Strong at ±3.5. A trend score, not a probability; no trade is taken from it.",
      ])),

    sec("F&O Index Screener warnings", null,
      list([
        "Squeeze: PCR at 0.50 or below, spot up 0.15%+ in 60 minutes and call OI near ATM falling (put-writer covering is the mirror at PCR 1.80+).",
        "Expiry day and expiry eve: OI readings are less reliable as positions close or roll.",
      ])),

    sec("My Stock Trades", null,
      list([
        "Stock trades from the Price Action and Price+OI tabs close automatically only at the stop; you close the rest by hand (the target is shown). Older stock trades close at the stop, the target, or after 5 sessions (hourly candles).",
        "P&L ₹ = (sell − buy) × lots × lot size − charges. P&L % is after 0.1% costs.",
        "Totals at the top cover the current financial year (April–March) and start fresh each 1 April; completed years move to Year by year. Closed trades are locked; a trade you close by hand can still be edited or reopened until the 7:40 pm check (trades closed automatically lock at once).",
      ])),

    sec("My Index Trades", "Multi-leg index trades (23 Nov 2026)",
      list([
        "\"I took this trade\" on any idea opens the form with its legs; enter your real fills and lots. Stop and target are in rupees for the whole position, plus an optional time exit; the snapshot closes the trade when one is reached, otherwise close it by hand.",
        "Every 15 minutes each leg is priced from the option chain (futures from the futures feed; SENSEX from the option forward). The card shows P&L, net delta in lots, theta, vega and gamma.",
        "Delta hedge prompt: when the net delta passes ±0.25 lot per lot of the trade (shown always once it reaches a full lot), it suggests the futures lots to buy or sell. After you place it, \"Add this hedge\" records it so its P&L counts.",
        "Older single-leg index futures trades are listed at the bottom and still close at their stop, target or after 5 sessions. Same lock rule as stock trades.",
      ])),

    sec("AI View (Google Gemini, free tier; trigger plans since 24 Dec 2026)", null,
      list([
        "Why it changed: until 24 Dec 2026 all 9 of its own ideas were iron condors. They made ₹941 before costs and lost ₹1,043 after (8 orders each), and on intraday trades its Disagree verdicts did better than its Agree ones.",
        "Once an hour, after the index snapshot at about :30 (9:30 am – 2:30 pm), the desk sends Gemini what it already has for the 5 indices: the v4 reading and Top 5 cards, the option chain around ATM with Greeks, today's Greeks trend, hourly / daily / 15-min candles, your index trades, the track records and how its earlier calls turned out. If Gemini is busy, the :45 snapshot tries again.",
        "a. Trigger plans, NIFTY and SENSEX intraday only: \"if a 15-minute candle closes above / below this level, do this trade\", at most 4 an hour, valid until 2 pm at the latest. Structures: option buying, debit spread, credit spread, futures + OTM hedge. No strangles or iron condors: v4 already sells range days.",
        "The desk checks every plan first: strikes in the chain with a price; the trigger ahead of spot and within the day's expected move; stop and target on the right sides with reward ≥ 1.2× risk from the trigger; stop at least 0.15× the day's expected move away; profit at the target at least 3× the charges; no naked buying on rich premium. Rejected plans are shown with the reason.",
        "Plans with confidence 60 or more are watched at every 15-minute snapshot (spot then = the 15-minute close). When the trigger hits, the trade is logged and filled at the next snapshot. It is not taken when spot has already run past the trigger by more than half the planned risk, when an AI trade on that index is open, or after 2 a day per index. Each hourly view replaces the plans that have not triggered.",
        "Each v4 Top 5 card gets Take, Skip or Wait. All rated cards are logged once and followed whatever the verdict, so Take can be compared with Skip.",
        "b. Trades logged for the AI: triggered plans and the v4 cards rated Take. c. Track records: plans, v4 cards by verdict and all v4 main ideas over the same days, after costs; plus the hourly Bullish / Bearish / Range calls per index, scored at 3:15 pm (50% = a coin). The first version's trades are listed apart.",
        "d. Suggested improvements: every Friday about 4:15 pm Gemini reviews the last 4 weeks and suggests at most 3 changes each to the index rules v4, the AI View and the stock screener v2, with the evidence (under 10 trades = thin evidence). It counts a main idea and its alternative as one view, and reads a Skip that made money as an AI mistake. Nothing changes until you approve a change and ask for it.",
        "Sentences that quote numbers not in the desk's data are dropped. On the free tier Google may use what is sent (market data and your trades) to improve its products. The AI never changes the v4 rules or ideas.",
      ])),

    sec("Timing", null,
      list([
        "Stock screener: about 4 minutes after each hourly candle closes (10:19 … 15:19, and 15:34), plus the Run scanner button.",
        "Index analysis, option chain, suggested index trades (with Greeks), Index Track Record and My Index Trades: every 15 minutes, 9:15–15:30.",
        "Sector boost, regime light and results dates come from the Sector Strength site's evening update.",
        "AI View: hourly after the ~:30 index snapshot, 9:30 am – 2:30 pm; its plans are checked at every 15-minute snapshot, its calls scored at 3:15 pm; Friday review about 4:15 pm.",
      ])));
}

// ------------------------------------------------------------------ tab: AI View (Gemini, 8 Dec 2026; plans since 24 Dec 2026)
/* His layout (8 Dec 2026), rebuilt 24 Dec 2026 after its own ideas were 9 iron condors out of 9: a. trigger plans (NIFTY /
   SENSEX intraday, watched every 15 min by desk/ai_plans.py) + Take / Skip / Wait on the v4 Top 5, b. trades logged for
   the AI, c. track records (plans, v4 cards by verdict, hourly calls scored at 15:15), d. Friday review (doc ai_review).
   Docs: ai_view, ai_plans, ai_plan_status, ai_calls. Rows: index_ideas with info.ruleset "ai_plan" or "ai_v4" (info.verdict);
   "ai" and the verdicts Agree / Partly / Disagree are the first version (to 24 Dec 2026), shown apart. */
const AI_MOOD = { Bullish: "long", Bearish: "short", Range: "none", Volatile: "none", Unclear: "none", "Stand aside": "none" };
const AI_VERDICT_CLS = { Take: "long", Wait: "none", Skip: "short" };
const AI_AREA = { index_v4: "Index rules v4", ai_view: "AI View itself", stock_v2: "Stock screener v2" };
async function viewAi(app) {
  const [d, rv, sig, rows0, planSt, callDoc] = await Promise.all([doc("ai_view"), doc("ai_review").catch(() => null), doc("swing_signals").catch(() => null),
    loadIdxIdeas().catch(() => []), doc("ai_plan_status").catch(() => null), doc("ai_calls").catch(() => null)]);
  const lots = (sig || {}).lot_sizes || {};
  const rsOf = (r) => (r.info || {}).ruleset;
  const own = rows0.filter((r) => rsOf(r) === "ai_plan"), rated = rows0.filter((r) => rsOf(r) === "ai_v4" && AI_VERDICT_CLS[(r.info || {}).verdict]);
  const old = rows0.filter((r) => rsOf(r) === "ai" || (rsOf(r) === "ai_v4" && !AI_VERDICT_CLS[(r.info || {}).verdict]));
  const first = [...own, ...rated].map((r) => String(r.day)).sort()[0] || null;
  const v4 = first ? rows0.filter((r) => rsOf(r) === "v4" && (r.info || {}).role !== "alternative" && String(r.day) >= first) : [];
  const netOf = (r) => (isNum(+((r.info || {}).net_inr)) && (r.info || {}).net_inr !== null ? +r.info.net_inr : +r.pnl_inr);
  const agg = (list) => {
    const done = list.filter((r) => r.status === "closed" && r.pnl_inr !== null && isNum(+r.pnl_inr));
    const v = done.map(netOf), win = v.filter((x) => x > 0), gain = win.reduce((a, x) => a + x, 0), loss = v.filter((x) => x <= 0).reduce((a, x) => a + x, 0);
    return { n: done.length, open: list.filter((r) => ["open", "pending"].includes(r.status)).length, win: done.length ? (win.length / done.length) * 100 : null,
      after: gain + loss, avg: done.length ? (gain + loss) / done.length : null, pf: loss < 0 ? gain / Math.abs(loss) : null };
  };
  const legsShort = (r) => (r.legs || []).map((l) => `${l.action === "BUY" ? "B" : "S"} ${l.type === "FUT" ? "FUT" : `${fmt0(l.strike)}${l.type}`}`).join(" · ");
  const legLine = (l) => `${l.action === "BUY" ? "Buy" : "Sell"} ${l.type === "FUT" ? "futures" : `${fmt0(l.strike)} ${l.type}`}${isNum(l.ltp) ? ` @ ${fmt(l.ltp)}` : ""}${isNum(l.delta) && l.type !== "FUT" ? ` (Δ ${Math.abs(l.delta).toFixed(2)}${isNum(l.oi) ? `, OI ${fmt0(l.oi)}` : ""})` : ""}`;
  const box = (mode) => h("span", { class: `mode-box ${mode}` }, mode === "swing" ? "Swing" : "Intraday");
  const verdictTag = (v) => h("span", { class: `side ${AI_VERDICT_CLS[v] || "none"}` }, h("i"), v ? `AI: ${v}` : "AI: no verdict");
  const statusTxt = (r) => r.status === "closed" ? `${r.exit_reason} ${when(r.exit_ts)}` : r.status === "void" ? h("span", { class: "muted" }, `void: ${r.exit_reason || ""}`)
    : r.status === "open" ? `open (${when(r.last_ts)})${(r.rules || {}).trail ? ` · stop trailed to ${fmt0(r.rules.spot_stop)}` : ""}` : "waiting for the next snapshot";
  const pnlCell = (r) => { const p = r.status === "closed" ? netOf(r) : r.status === "open" ? +r.last_pnl_inr : null;
    return h("td", { class: sign(p) }, isNum(p) ? inr(p) : "–", r.status === "closed" ? h("small", null, "after costs") : null); };
  const sec = (letter, title, sub, ...kids) => h("section", null, h("div", { class: "section-head" }, h("h2", null, `${letter}. ${title}`), sub ? h("p", null, sub) : null), ...kids);
  const head = pageHead("AI View", "Google Gemini reads the index desk every hour (9:30 am – 2:30 pm), writes trigger plans for NIFTY and SENSEX, says Take / Skip / Wait on the v4 ideas, and is scored on all of it");

  const took = (c, src) => idxTradeDialog({
    symbol: c.symbol, mode: c.mode, strategy: c.strategy, name: c.name, source: src,
    legs: c.legs.map((l) => ({ action: l.action, type: l.type, strike: l.strike, expiry: l.expiry, lots: 1, entry: l.ltp, basis: l.basis })),
    lot_size: lots[c.symbol], delta_hedge: false,
    stop_inr: isNum((c.rules || {}).stop_pnl) && lots[c.symbol] ? Math.round(Math.abs(c.rules.stop_pnl) * lots[c.symbol]) : null,
    target_inr: isNum((c.rules || {}).target_pnl) && lots[c.symbol] ? Math.round(c.rules.target_pnl * lots[c.symbol]) : null,
    time_exit: (c.rules || {}).time_exit || null, notes: `${src} ${when((d || {}).updated)}${c.risk_text ? `; ${c.risk_text}` : ""}`,
  }, () => { location.hash = "#/itrades"; });
  const levels = (c, r) => (r.exit_band
    ? h("div", { class: "lv" },
        h("div", null, h("span", null, "Credit"), h("b", null, fmt(c.net)), lots[c.symbol] && isNum(c.net) ? h("small", null, inr(c.net * lots[c.symbol])) : null),
        h("div", null, h("span", null, "Stop"), h("b", null, lots[c.symbol] && isNum(r.stop_pnl) ? inr(r.stop_pnl * lots[c.symbol]) : fmt(r.stop_pnl))),
        h("div", null, h("span", null, "Exit band"), h("b", null, `${fmt0(r.exit_band[0])}–${fmt0(r.exit_band[1])}`)))
    : h("div", { class: "lv" },
        h("div", null, h("span", null, "Spot"), h("b", null, fmt(c.spot))),
        h("div", null, h("span", null, "Stop (spot)"), h("b", null, fmt(r.spot_stop))),
        h("div", null, h("span", null, "Target (spot)"), h("b", null, fmt(r.spot_target)))));

  // ---- a. ideas with AI comments
  const v4Card = (c) => {
    const side = c.bias === "LONG" ? "LONG" : c.bias === "SHORT" ? "SHORT" : null;
    return h("div", { class: "idea top" },
      h("h3", null, h("span", null, h("span", { class: "rank" }, `v4 #${c.rank}`), " ", c.symbol, " ", box(c.mode), c.mode === "swing" ? [" ", testOnly()] : null), h("small", null, `${c.mode === "swing" ? "monthly" : "weekly"} ${dayLabel(c.expiry)}`)),
      h("div", { class: "btn-row" }, side ? sideTag(side) : h("span", { class: "side none" }, h("i"), "Neutral (range)"), verdictTag(c.verdict)),
      h("div", { class: `trade-name ${side === "LONG" ? "long" : side === "SHORT" ? "short" : "neutral"}` }, c.name),
      levels(c, c.rules || {}),
      h("div", { class: "meta" }, (c.legs || []).map(legLine).join(" · ")),
      h("div", { class: "meta" }, h("b", null, "AI comment: "), c.comment || "–"),
      h("div", { class: "meta muted" }, c.note || ""),
      h("div", { class: "btn-row" }, h("button", { class: "btn small", type: "button", onclick: () => took(c, "AI View (v4 card)") }, "I took this trade")));
  };
  const stOf = ((planSt || {}).plans) || {};
  const PLAN_STATE = { triggered: ["Triggered", "flag fno"], missed: ["Triggered, not taken", "flag warn"], expired: ["Expired", "flag"] };
  const trigTxt = (t) => (t && isNum(t.level) ? `15-min close ${t.type === "close_above" ? "above" : "below"} ${fmt0(t.level)}` : "–");
  const planState = (p) => {
    const st = stOf[p.id];
    if (st) return [...(PLAN_STATE[st.state] || [st.state, "flag"]), `${when(st.ts)}: ${st.note}`];
    if (!p.watch) return ["Shown only", "flag", p.note || ""];
    const now = istNowHM(), sameDay = String(d.updated).slice(0, 10) === istDate();
    return !sameDay || now > p.valid_until ? ["Not triggered", "flag", `valid until ${p.valid_until}`] : ["Watching", "flag fno", `checked every 15 minutes until ${p.valid_until}`];
  };
  const planCard = (p) => {
    const c = p.checked;
    if (!c) return h("div", { class: "idea top" },
      h("h3", null, h("span", null, p.symbol || "–"), h("small", null, STRAT_NAME[p.strategy] || p.strategy || "")),
      h("div", { class: "trade-name neutral" }, "Plan rejected by the desk's checks"),
      h("div", { class: "meta" }, h("b", null, "Why: "), p.rejected),
      p.why ? h("div", { class: "meta muted" }, h("b", null, "Gemini's reason: "), p.why) : null);
    const side = c.bias === "BULLISH" ? "LONG" : "SHORT", r = c.rules, [lab, cls, note] = planState(p);
    return h("div", { class: "idea top" },
      h("h3", null, h("span", null, c.symbol, " ", chartLink(c.symbol, "fut", "15")), h("small", null, `weekly ${dayLabel(c.expiry)}`)),
      h("div", { class: "btn-row" }, sideTag(side), h("span", { class: cls }, lab), h("span", { class: "meta" }, `Confidence ${isNum(p.confidence) ? p.confidence : "–"}/100`)),
      h("div", { class: "meta" }, "If ", h("b", null, trigTxt(p.trigger)), ", then:"),
      h("div", { class: `trade-name ${side === "LONG" ? "long" : "short"}` }, c.name),
      h("div", { class: "lv" },
        h("div", null, h("span", null, "Trigger"), h("b", null, fmt0(p.trigger.level))),
        h("div", null, h("span", null, "Stop (spot)"), h("b", null, fmt0(r.spot_stop))),
        h("div", null, h("span", null, "Target (spot)"), h("b", null, fmt0(r.spot_target)))),
      h("div", { class: "meta" }, c.legs.map(legLine).join(" · "), " (prices when the plan was made)"),
      isNum(c.gain_at_target_inr) ? h("div", { class: "meta" }, `About ${inr(c.gain_at_target_inr)} per lot at the target, charges about ${inr(c.charges_inr)}.`) : null,
      h("div", { class: "meta" }, h("b", null, "Why: "), p.why || "–"),
      p.risks ? h("div", { class: "meta" }, h("b", null, "Risk: "), p.risks) : null,
      h("div", { class: "meta muted" }, note),
      h("div", { class: "btn-row" }, h("button", { class: "btn small", type: "button", onclick: () => took(c, "AI View plan") }, "I took this trade")));
  };
  const mk = (d || {}).market || {};
  const idxRows = SYMS.map((s2) => [s2, ((d || {}).indices || {})[s2]]).filter(([, v]) => v);
  const secA = d ? sec("a", "Trigger plans and verdicts", `By ${d.model || "–"} at ${when(d.updated)} (snapshot ${when(d.snapshot)})`,
    d.error ? h("div", { class: "banner" }, `Last try ${when(d.error_at)}: ${d.error}. The view below is the last good one.`) : null,
    h("div", { class: "panel", style: "padding:12px 14px;margin-bottom:12px" }, h("p", { style: "margin:0" }, h("b", null, mk.headline || ""), mk.mood ? ` (mood: ${mk.mood}) ` : " ", mk.summary || ""),
      d.lessons ? h("p", { class: "meta", style: "margin:8px 0 0" }, h("b", null, "From past results: "), d.lessons) : null),
    h("h3", null, "Trigger plans: NIFTY and SENSEX, intraday"),
    h("p", { class: "note" }, "Not trades yet. Each waits for a 15-minute close beyond its trigger; the desk checks every 15 minutes and logs the trade only if that happens."),
    (d.plans || []).length ? h("div", { class: "ideas" }, d.plans.map(planCard)) : h("p", { class: "empty" }, d.plans ? "No plan this hour: Gemini sees no level worth trading, or it is past 2 pm." : "The first plans come with the next hourly view (market days, from 9:30 am)."),
    (() => { const ids = new Set((d.plans || []).map((p) => p.id)), e = Object.entries(stOf).filter(([id]) => !ids.has(id)).map(([, v]) => v);
      return (planSt || {}).day === istDate() && e.length ? h("div", { class: "meta" }, h("b", null, "Earlier plans today: "), e.map((x) => `${x.symbol} ${trigTxt(x.trigger)}: ${(PLAN_STATE[x.state] || [x.state])[0].toLowerCase()} (${x.note})`).join(" · ")) : null; })(),
    h("h3", null, "Rule engine v4 Top 5: Take, Skip or Wait"),
    (d.v4_cards || []).length ? h("div", { class: "ideas" }, d.v4_cards.map(v4Card)) : h("p", { class: "empty" }, "No v4 Top 5 card at the time of this view."),
    h("h3", null, "View by index"),
    h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", null,
      h("thead", null, h("tr", null, ["Index", "View", "Conf.", "Why", "Watch"].map((c) => h("th", { class: "l" }, c)))),
      h("tbody", null, idxRows.map(([s2, v]) => h("tr", { style: "cursor:default" },
        h("td", { class: "l name" }, s2), h("td", { class: "l" }, h("span", { class: `side ${AI_MOOD[v.view] || "none"}` }, h("i"), v.view || "–")),
        h("td", null, isNum(v.confidence) ? v.confidence : "–"),
        h("td", { class: "l", style: "white-space:normal;min-width:260px" }, v.why || "–"),
        h("td", { class: "l", style: "white-space:normal;min-width:180px" }, v.watch || "–"))))))))
    : sec("a", "Trigger plans and verdicts", null, h("p", { class: "empty" }, "No AI view yet. The first one comes after the 9:30 am index snapshot on a market day (or run \"AI View\" in GitHub Actions with force)."));

  // ---- b. auto-logged picks
  const picks = [...own, ...rated.filter((r) => (r.info || {}).verdict === "Take")].sort((a, b) => String(b.logged_ts).localeCompare(String(a.logged_ts)));
  const today = istDate();
  const showB = picks.filter((r) => ["open", "pending"].includes(r.status) || String(r.day) === today);
  const pickTable = (list) => h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", null,
    h("thead", null, h("tr", null, ["Logged", "Index", "Mode", "Source", "Idea", "Status", "P&L ₹ / lot"].map((c, i) => h("th", { class: i < 6 ? "l" : null }, c)))),
    h("tbody", null, list.map((r) => h("tr", { style: "cursor:default" }, h("td", { class: "l" }, when(r.logged_ts)), h("td", { class: "l name" }, r.symbol), h("td", { class: "l" }, r.mode),
      h("td", { class: "l" }, rsOf(r) === "ai_plan" ? `AI plan, ${trigTxt(r.info.trigger)} (conf. ${r.info.confidence ?? "–"})` : rsOf(r) === "ai" ? `AI idea (conf. ${(r.info || {}).confidence ?? "–"})` : `v4 #${(r.info || {}).top_rank ?? "–"}, AI ${(r.info || {}).verdict}`),
      h("td", { class: "l name" }, STRAT_NAME[r.strategy] || r.strategy, h("small", null, legsShort(r)), (r.info || {}).why || (r.info || {}).comment ? h("small", null, (r.info || {}).why || r.info.comment) : null),
      h("td", { class: "l" }, statusTxt(r)), pnlCell(r)))))));
  const secB = sec("b", "Trades logged for the AI", "Its plans that triggered and the v4 cards it rated Take; open, waiting and today's",
    showB.length ? pickTable(showB) : h("p", { class: "empty" }, "Nothing open or logged today."));

  // ---- c. track records
  const vd = (k) => rated.filter((r) => (r.info || {}).verdict === k);
  const groups = [["AI trigger plans", own], ["v4 cards rated Take", vd("Take")], ["v4 cards rated Wait", vd("Wait")], ["v4 cards rated Skip", vd("Skip")],
    ["All v4 main ideas (same days)", v4]];
  // hourly calls, scored at 15:15 by the snapshot job
  const calls = ((callDoc || {}).calls || []).filter((c) => c.right === true || c.right === false);
  const callRow = (label, list) => { const ok = list.filter((c) => c.right).length;
    return h("tr", { style: "cursor:default" }, h("td", { class: "l name" }, label), h("td", null, list.length), h("td", null, ok), h("td", null, list.length ? `${Math.round((ok / list.length) * 100)}%` : "–")); };
  const callsBox = [h("h3", null, "Hourly calls, scored at 3:15 pm"),
    h("p", { class: "note" }, "Bullish / Bearish is right when the index moved that way by 3:15 pm; Range is right when it stayed within 0.67× the expected move left in the day. 50% is no better than a coin, and calls from the same day overlap, so wait for a few weeks."),
    calls.length ? h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", null,
      h("thead", null, h("tr", null, ["Calls", "Scored", "Right", "Right %"].map((c, i) => h("th", { class: i === 0 ? "l" : null }, c)))),
      h("tbody", null, callRow("All", calls), ["Bullish", "Bearish", "Range"].map((v) => callRow(v, calls.filter((c) => c.view === v))),
        SYMS.map((s2) => callRow(s2, calls.filter((c) => c.symbol === s2)))))))
      : h("p", { class: "empty" }, "No scored call yet: the first ones are scored at 3:15 pm on the next market day.")];
  const secC = sec("c", "Track records", first ? `Since ${dayLabel(first)}; per lot, after costs. If "Take" beats "Skip", the AI's judgement adds value` : "Starts with the first triggered plan or Take / Skip / Wait verdict",
    h("div", { class: "panel" }, h("div", { class: "table-scroll" }, h("table", null,
      h("thead", null, h("tr", null, ["Group", "Finished", "Open", "Win rate", "After costs ₹", "Avg ₹", "Profit factor"].map((c, i) => h("th", { class: i === 0 ? "l" : null }, c)))),
      h("tbody", null, groups.map(([label, list]) => { const g = agg(list); return h("tr", { style: "cursor:default" }, h("td", { class: "l name" }, label), h("td", null, g.n), h("td", null, g.open),
        h("td", null, isNum(g.win) ? `${Math.round(g.win)}%` : "–"), h("td", { class: sign(g.after) }, g.n ? inr(g.after) : "–"), h("td", { class: sign(g.avg) }, inr(g.avg)),
        h("td", null, isNum(g.pf) ? g.pf.toFixed(2) : "–")); }))))),
    callsBox,
    old.length ? h("details", { style: "margin-top:10px" }, h("summary", null, `First version of the AI View, to 24 Dec 2026 (${old.length}: iron condors and Agree / Partly / Disagree)`),
      pickTable(old.slice().sort((a, b) => String(b.logged_ts).localeCompare(String(a.logged_ts))))) : null,
    [...own, ...rated].length ? h("details", { style: "margin-top:10px" }, h("summary", null, `All AI-logged rows (${own.length + rated.length})`),
      pickTable([...own, ...rated].sort((a, b) => String(b.logged_ts).localeCompare(String(a.logged_ts))).slice(0, 300))) : null);

  // ---- d. Friday review
  const L = (rv || {}).latest;
  const suggCard = (s2) => h("div", { class: "idea top" },
    h("h3", null, h("span", null, s2.title || "–"), h("small", null, AI_AREA[s2.area] || s2.area || "")),
    h("div", { class: "btn-row" }, h("span", { class: "flag" }, `${s2.priority || "–"} priority`), h("span", { class: "flag" }, `${s2.sample_trades ?? "–"} trades`),
      s2.thin_evidence ? h("span", { class: "flag warn" }, "thin evidence: keep watching") : null),
    h("div", { class: "meta" }, h("b", null, "Change: "), s2.change || "–"),
    s2.config_key ? h("div", { class: "meta" }, h("b", null, "Setting: "), `${s2.config_key}: ${JSON.stringify(s2.current)} → ${JSON.stringify(s2.proposed)}`) : null,
    s2.note ? h("div", { class: "meta muted" }, s2.note) : null,
    h("div", { class: "meta" }, h("b", null, "Evidence: "), s2.evidence || "–"),
    s2.expected_effect ? h("div", { class: "meta" }, h("b", null, "Expected: "), s2.expected_effect) : null,
    s2.risk ? h("div", { class: "meta" }, h("b", null, "Risk: "), s2.risk) : null);
  const secD = sec("d", "Suggested improvements (Friday review)", L ? `Week ${L.week}, made ${when(L.made)} by ${L.model}. Nothing changes until you approve a suggestion and ask for it` : "Every Friday about 4:15 pm",
    (rv || {}).error ? h("div", { class: "banner" }, `Last try ${when(rv.error_at)}: ${rv.error}`) : null,
    L ? [
      h("div", { class: "panel", style: "padding:12px 14px;margin-bottom:12px" }, h("p", { style: "margin:0" }, L.summary || "–"),
        h("ul", { class: "meta", style: "margin:8px 0 0 18px;padding:0" }, Object.entries(L.scorecard || {}).map(([k, v]) => h("li", null, h("b", null, `${{ index_v4: "Index v4", ai_own_ideas: "AI plans and calls", ai_verdicts_on_v4: "AI verdicts", stock_v2: "Stock v2", his_stock_trades: "Your stock trades" }[k] || k}: `), v)))),
      ...["index_v4", "ai_view", "stock_v2"].flatMap((ar) => { const list = (L.suggestions || []).filter((s2) => s2.area === ar);
        return list.length ? [h("h3", null, AI_AREA[ar]), h("div", { class: "ideas" }, list.map(suggCard))] : []; }),
      (L.keep || []).length ? h("div", { class: "meta", style: "margin-top:10px" }, h("b", null, "Working, leave it: "), L.keep.map((k) => `${AI_AREA[k.area] || k.area}: ${k.text}`).join(" · ")) : null,
      (L.watch_next_week || []).length ? h("div", { class: "meta" }, h("b", null, "Watch next week: "), L.watch_next_week.join(" · ")) : null,
      ((rv || {}).history || []).length ? h("details", { style: "margin-top:10px" }, h("summary", null, "Earlier weeks"),
        rv.history.map((w) => h("div", { class: "meta" }, h("b", null, `${w.week}: `), (w.suggestions || []).map((s2) => s2.title).join(" · ") || "no suggestions"))) : null,
    ] : h("p", { class: "empty" }, "No review yet. The first one comes on Friday after the close."));

  render(app, head,
    h("p", { class: "note" }, "Gemini (free tier) gets only the desk's own data: the v4 reading, the option chain with Greeks, the Greeks trend, hourly / daily / 15-min candles, your index trades and the track records. The desk checks every plan (strikes in the chain, trigger ahead of spot, stop / target on the right side with reward ≥ 1.2× risk, profit at the target ≥ 3× the charges, no naked buying on rich premium, no strangles or condors, up to 2 pm). A triggered plan is filled at the next 15-minute snapshot, after a second check, and closed by its own rules. Personal analysis, not advice."),
    secA, secB, secC, secD,
    d && (d.removed || []).length ? h("p", { class: "note" }, `${d.removed.length} sentence(s) were dropped because they quoted numbers that are not in the desk's data.`) : null);
}

// ------------------------------------------------------------------ routing
async function route() {
  const app = document.getElementById("app");
  let tab = (location.hash.match(/^#\/(\w+)/) || [])[1] || "stocks";
  if (tab === "swing") { tab = "index"; history.replaceState(null, "", "#/index"); }   // old "Suggested index trades" tab (merged 6 Dec 2026)
  document.querySelectorAll(".tabs a").forEach((a) => (a.dataset.tab === tab ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  const who = document.getElementById("who");
  if (LIVE) {
    const { data } = await sb.auth.getSession();
    state.session = data.session;
    if (!state.session) { who.replaceChildren(); return viewSignIn(app); }
    const mail = state.session.user.email;
    who.replaceChildren(h("span", null, mail), h("button", { type: "button", onclick: async () => { await sb.auth.signOut(); route(); } }, "Sign out"));
    if (CFG.email && mail.toLowerCase() !== CFG.email.toLowerCase()) return viewSignIn(app, `${mail} does not have access to this desk.`);
  } else {
    who.replaceChildren(h("span", null, "Preview with sample data"));
  }
  try {
    if (tab === "index") await viewIndex(app);
    else if (tab === "chain") await viewChain(app);
    else if (tab === "trades") await viewTrades(app);
    else if (tab === "itrades") await viewIdxTrades(app);
    else if (tab === "irecord") await viewIdxRecord(app);
    else if (tab === "watch") await viewWatch(app);
    else if (tab === "record") await viewRecord(app);
    else if (tab === "ai") await viewAi(app);
    else if (tab === "readme") viewReadme(app);
    else await viewStocks(app);
  } catch (err) {
    render(app, h("p", { class: "empty" }, `Could not load the data (${err.message}). Refresh to try again.`));
  }
  clearInterval(refreshTimer);
  if (!["trades", "itrades", "readme"].includes(tab)) refreshTimer = setInterval(() => { if (!document.getElementById("dlg").open) route(); }, 5 * 60 * 1000);
}

(function restore() {
  try { const i = localStorage.getItem("desk-idx"); if (SYMS.includes(i)) state.idx = i; } catch (e) { /* off */ }
})();
window.addEventListener("hashchange", () => { window.scrollTo(0, 0); route(); });
document.getElementById("theme").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "light" : "dark";
  store("desk-theme", dark ? "light" : "dark");
  route();
});
if (LIVE) {
  sb.auth.onAuthStateChange((event) => {
    if (event === "SIGNED_IN") {
      if (location.search.includes("code=")) history.replaceState(null, "", location.pathname + (location.hash || "#/stocks"));
      route();
    }
  });
}
route();
