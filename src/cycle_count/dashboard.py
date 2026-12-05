"""Self-contained HTML dashboard in the frosted-glass style. No external requests: no fonts, no CDNs."""

from __future__ import annotations

import json
from decimal import Decimal

from .classify import matrix
from .export import jsonable


def _data(res) -> dict:
    a, k = res.analysis, res.kpis
    st = res.schedule.stats(res.classes)
    ranked = sorted(res.classes.values(), key=lambda c: c.rank)
    n = len(ranked)
    step = max(1, n // 120)
    pareto = [{"x": c.rank / n, "y": float(c.cum_share), "abc": c.abc} for c in ranked[::step]]
    if ranked:
        pareto.append({"x": 1.0, "y": float(ranked[-1].cum_share), "abc": ranked[-1].abc})
    top = [
        {
            "sku": c.sku,
            "desc": res.ds.items[c.sku].description,
            "cell": c.cell,
            "value": c.annual_value,
            "picks": c.annual_picks,
            "cv": None if c.cv is None else round(c.cv, 2),
            "why": c.explain_abc + " " + c.explain_xyz,
        }
        for c in ranked[:30]
    ]
    flagged = sorted((e for e in a.events if e.flagged), key=lambda e: (e.variance_value, e.sku))
    events = [
        {
            "sku": e.sku,
            "day": e.day.isoformat(),
            "abc": e.abc,
            "cat": e.category,
            "loc": e.location,
            "exp": e.expected_qty,
            "first": e.first_count,
            "final": e.final_count,
            "var": e.variance_qty,
            "val": e.variance_value,
            "res": e.resolution,
            "cut": e.cutoff,
            "mis": e.found_at,
            "snap": e.snapshot_qty,
            "raw": e.raw_variance_qty,
            "note": e.note,
        }
        for e in flagged[:400]
    ]
    upcoming = []
    last_count = max((e.day for e in a.events), default=None)
    for e in res.schedule.entries:
        if last_count is None or e.day > last_count:
            upcoming.append(
                {
                    "day": e.day.isoformat(),
                    "sku": e.sku,
                    "loc": e.location,
                    "abc": e.abc,
                    "reason": e.reason,
                    "counter": e.counter,
                }
            )
        if len(upcoming) >= 60:
            break
    return {
        "inputs": res.ds.sources,
        "skus": n,
        "start": res.start.isoformat(),
        "basis": res.cfg.basis,
        "cuts": [float(res.cfg.a_cut), float(res.cfg.b_cut)],
        "freq": res.cfg.frequency,
        "tol": {c: {"pct": float(t.pct), "value": t.value} for c, t in res.cfg.tolerance.items()},
        "tolMode": res.cfg.tolerance_mode,
        "trendPeriod": res.cfg.trend_period,
        "kpi": {kk: v for kk, v in k.items() if kk not in ("missed",)},
        "matrix": matrix(res.classes),
        "pareto": pareto,
        "top": top,
        "sched": {kk: v for kk, v in st.items()},
        "upcoming": upcoming,
        "events": events,
        "nEvents": len(a.events),
        "recurring": a.recurring[:40],
        "cutoff": a.cutoff[:120],
        "cats": a.by_category,
        "locs": a.by_location,
        "journal": {
            "entries": len(a.journal),
            "approved": sum(1 for j in a.journal if j["status"] == "approved"),
            "pending": sum(1 for j in a.journal if j["status"] != "approved"),
            "net": sum((j["value"] for j in a.journal), Decimal(0)),
        },
        "warnings": a.warnings,
    }


def render_dashboard(res) -> str:
    blob = json.dumps(jsonable(_data(res)), ensure_ascii=False).replace("</", "<\\/")
    return PAGE.replace("__DATA__", blob)


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cycle Count Dashboard</title>
<style>
:root {
  --wall: #cdb9a3; --wall-2: #e9ddcf; --wood: #6b4a33; --wood-2: #8a6447; --floor: #b89a80; --glow: #fff6e6; --leaf: #6f7f52; --steel: #3d4a5a; --box: #c9a273; --box-2: #a97f52;
  --ink: #2a2019; --ink-2: rgba(42, 32, 25, .62); --ink-3: rgba(42, 32, 25, .38);
  --glass: rgba(255, 250, 244, .20); --glass-edge: rgba(255, 255, 255, .55); --card: rgba(255, 252, 248, .52); --card-hi: rgba(255, 255, 255, .78); --solidcard: rgba(255, 252, 248, .84);
  --shadow: rgba(70, 40, 20, .22);
  --me: #e2583a; --good: #1f9a72; --good-bg: rgba(31, 154, 114, .14); --bad: #c8452c; --bad-bg: rgba(226, 88, 58, .14); --warn: #a8670f; --warn-bg: rgba(200, 130, 20, .15);
  --ca: #e2583a; --cb: #a8670f; --cc: #4f7a8a;
  --solid: #2a2019; --solid-fg: #fbf5ee; --orb-hi: #fff; --orb-lo: #3f6532;
  --f-ui: "Onest", "Segoe UI", system-ui, -apple-system, sans-serif; --f-num: "Geist Mono", ui-monospace, "Cascadia Mono", "SF Mono", Consolas, monospace;
  --r-lg: 28px; --r-md: 18px; --r-pill: 999px;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24; --steel: #1b2430; --box: #5a4330; --box-2: #46331f;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .66); --ink-3: rgba(246, 236, 226, .38);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --ca: #ff7a55; --cb: #f0b45a; --cc: #7fb6c9;
  --solid: #f6ece2; --solid-fg: #2a2019; color-scheme: dark } }
:root[data-theme="dark"] {
  --wall: #2a1f19; --wall-2: #3b2c22; --wood: #1d140e; --wood-2: #33241a; --floor: #241a14; --glow: #ffb867; --leaf: #2f3a24; --steel: #1b2430; --box: #5a4330; --box-2: #46331f;
  --ink: #f6ece2; --ink-2: rgba(246, 236, 226, .66); --ink-3: rgba(246, 236, 226, .38);
  --glass: rgba(34, 24, 18, .32); --glass-edge: rgba(255, 255, 255, .14); --card: rgba(48, 36, 28, .55); --card-hi: rgba(70, 54, 42, .75); --solidcard: rgba(40, 30, 23, .9);
  --shadow: rgba(0, 0, 0, .45); --me: #ff7a55; --good: #4fd1a1; --good-bg: rgba(79, 209, 161, .14); --bad: #ff8a6a; --bad-bg: rgba(255, 122, 85, .16); --warn: #f0b45a; --warn-bg: rgba(240, 180, 90, .15);
  --ca: #ff7a55; --cb: #f0b45a; --cc: #7fb6c9;
  --solid: #f6ece2; --solid-fg: #2a2019; color-scheme: dark }

* { box-sizing: border-box }
html, body { min-height: 100%; margin: 0 }
body { background: var(--wall); color: var(--ink); font-family: var(--f-ui); font-size: 14px; line-height: 1.5; -webkit-font-smoothing: antialiased }
.num { font-family: var(--f-num); font-variant-numeric: tabular-nums; letter-spacing: -.02em }

.room { position: fixed; inset: 0; z-index: 0; overflow: hidden;
  background: radial-gradient(60% 50% at 78% 18%, var(--glow), transparent 70%), linear-gradient(180deg, var(--wall-2) 0%, var(--wall) 62%, var(--floor) 62.2%, var(--floor) 100%) }
.room i { position: absolute; display: block }
.room .panel { left: 0; top: 0; width: 13%; height: 70%; background: repeating-linear-gradient(90deg, var(--wood) 0 18px, var(--wood-2) 18px 22px) }
.room .rack { right: 5%; top: 9%; width: 34%; height: 54%; border-left: 8px solid var(--steel); border-right: 8px solid var(--steel);
  background:
    repeating-linear-gradient(180deg, transparent 0 calc(25% - 7px), var(--steel) calc(25% - 7px) 25%),
    repeating-linear-gradient(90deg, var(--box) 0 46px, var(--box-2) 46px 50px, transparent 50px 64px, var(--box) 64px 104px, var(--box-2) 104px 108px, transparent 108px 130px) }
.room .lamp { left: 26%; top: 18%; width: 160px; height: 160px; border-radius: 50%; background: radial-gradient(circle, var(--glow) 0%, transparent 65%) }
.room .cart { left: 4%; bottom: 9%; width: 22%; height: 16%; border-radius: 10px; background: linear-gradient(180deg, var(--box) 0 70%, var(--steel) 70% 78%, transparent 78%) }
.room .plant { right: 2%; bottom: 14%; width: 120px; height: 240px; border-radius: 60px 60px 20px 20px; background: radial-gradient(ellipse at 50% 30%, var(--leaf), transparent 70%) }
.room .table { left: 40%; bottom: 4%; width: 26%; height: 9%; border-radius: 50%; background: radial-gradient(ellipse, var(--wood-2), var(--wood) 70%, transparent 72%) }

.glass { background: var(--glass); -webkit-backdrop-filter: blur(26px) saturate(150%); backdrop-filter: blur(26px) saturate(150%);
  border: 1px solid var(--glass-edge); box-shadow: inset 0 1px 0 var(--glass-edge), 0 24px 60px -20px var(--shadow) }
.card { background: var(--card); border: 1px solid var(--glass-edge); border-radius: var(--r-md); box-shadow: inset 0 1px 0 var(--glass-edge);
  transition: transform .25s cubic-bezier(.2,.8,.2,1), background .25s }
.card.lift:hover { transform: translateY(-4px); background: var(--card-hi) }
.card.solid-read { background: var(--solidcard) }

.app { position: relative; z-index: 1; max-width: 1180px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px;
  padding-block: 18px 110px; padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)) }
.bar { display: flex; align-items: center; gap: 12px; padding: 7px 8px; border-radius: var(--r-pill) }
.who { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 13px; white-space: nowrap }
.who b { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; background: var(--solid); color: var(--solid-fg); font-size: 11px; letter-spacing: .04em }
.mid { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; max-width: 460px; margin: 0 auto; padding: 7px 14px; border-radius: var(--r-pill); background: var(--card); font-size: 13px; color: var(--ink-2); overflow: hidden; white-space: nowrap; text-overflow: ellipsis }
.mid .orb { flex: none; width: 14px; height: 14px; border-radius: 50%; background: radial-gradient(circle at 35% 35%, var(--orb-hi), var(--me) 55%, var(--orb-lo)) }
.chip { font: inherit; font-size: 12px; padding: 6px 12px; border-radius: var(--r-pill); background: var(--card); white-space: nowrap; color: var(--ink-2); border: 0 }
button.chip { cursor: pointer }
.stage { border-radius: var(--r-lg); padding: clamp(18px, 3vw, 30px); min-height: 60vh }
.head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 12px; margin-bottom: 20px }
h1 { margin: 0; font-size: clamp(24px, 3.4vw, 32px); font-weight: 600; letter-spacing: -.025em; text-wrap: balance }
.sub { margin: 4px 0 0; color: var(--ink-2); max-width: 70ch }
.tag { font-family: var(--f-num); font-size: 11px; padding: 7px 12px; border-radius: var(--r-pill); background: var(--solid); color: var(--solid-fg); white-space: nowrap }
.view > *, .grid1 > *, .grid2 > * { min-width: 0 }
.view { animation: unfrost .45s cubic-bezier(.2,.8,.2,1) both; display: flex; flex-direction: column; gap: 14px }
@keyframes unfrost { from { filter: blur(14px); opacity: .25; transform: scale(.985) } to { filter: none; opacity: 1; transform: none } }
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px }
.tile { padding: 16px 18px; display: flex; flex-direction: column; gap: 6px; min-width: 0 }
.tile .lbl { font-size: 12px; color: var(--ink-2); display: flex; align-items: center; gap: 6px }
.tile .big { font-size: 30px; font-weight: 500 }
.tile .big small { font-size: 16px; opacity: .5 }
.tile.solid { background: var(--solid); color: var(--solid-fg); border-color: transparent }
.tile.solid .lbl, .tile.solid .note { color: inherit; opacity: .75 }
.note { font-size: 12px; color: var(--ink-2) }
.pill { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: var(--r-pill); width: fit-content; white-space: nowrap }
.pill.good { background: var(--good-bg); color: var(--good) }
.pill.bad { background: var(--bad-bg); color: var(--bad) }
.pill.warn { background: var(--warn-bg); color: var(--warn) }
.pill.flat { background: var(--card); color: var(--ink-2) }
.grid1 { display: flex; flex-direction: column; gap: 14px }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 14px }
.panel-card { padding: 18px 20px; min-width: 0 }
.panel-card h2 { margin: 0 0 8px; font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 6px; flex-wrap: wrap }
.panel-card p { margin: 0 0 10px; max-width: 70ch }
.row-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 12px }
.row-head h2 { margin: 0 }
.legend { display: flex; gap: 14px; font-size: 12px; color: var(--ink-2); flex-wrap: wrap }
.legend span { display: inline-flex; align-items: center; gap: 6px }
.legend .sw { width: 14px; height: 8px; border-radius: 3px; background: var(--c) }
.legend .tk { width: 2px; height: 12px; border-radius: 1px; background: var(--ink) }
.fc { display: grid; grid-template-columns: minmax(110px, 200px) minmax(0, 1fr) auto; column-gap: 14px; row-gap: 4px; align-items: center }
.fc .row { display: contents }
.fc .name { font-size: 13px; padding: 4px 0; min-width: 0 }
.fc .name small { display: block; font-size: 11px; color: var(--ink-3) }
.fc .row:hover .name, .fc .row:focus-visible .name { color: var(--me) }
.fc .row:focus-visible { outline: none }
.ftrack { position: relative; height: 26px; border-radius: 6px }
.fc .row:hover .ftrack, .fc .row:focus-visible .ftrack { background: var(--card) }
.ftrack::before { content: ""; position: absolute; inset: 11px 0 auto; height: 4px; background: var(--ink-3); opacity: .25; border-radius: 4px }
.ftrack .fill { position: absolute; left: 0; top: 7px; height: 12px; border-radius: 0 4px 4px 0; background: var(--c) }
.ftrack .base { position: absolute; top: 2px; width: 3px; height: 22px; margin-left: -1.5px; border-radius: 2px; background: var(--ink); box-shadow: 0 0 0 2px var(--card-hi) }
.fc .val { font-size: 12px; white-space: nowrap; text-align: right }
.axis { position: relative; height: 16px; font-size: 10.5px; color: var(--ink-3); margin-top: 4px }
.axis span { position: absolute; transform: translateX(-50%) }
table { width: 100%; border-collapse: collapse; font-size: 13px }
th { text-align: left; font-weight: 500; color: var(--ink-2); font-size: 12px; padding: 0 8px 10px; white-space: nowrap }
td { padding: 8px 8px; border-top: 1px solid var(--glass-edge); vertical-align: top }
tbody tr:hover td { background: var(--card) }
td.n, th.n { text-align: right; white-space: nowrap }
td.num { white-space: nowrap }
.scroll { overflow-x: auto }
.scroll table { min-width: 560px }
.tall { max-height: 520px; overflow: auto }
.hint { font-size: 11.5px; color: var(--ink-3); margin-top: 10px }
svg.chart { width: 100%; height: auto; display: block; overflow: visible }
svg.chart text { font-family: var(--f-num); font-size: 10.5px; fill: var(--ink-3) }
svg.chart .grid { stroke: var(--ink-3); stroke-opacity: .25; stroke-width: 1 }
.mx { display: grid; grid-template-columns: 34px repeat(3, minmax(0, 1fr)); gap: 6px; font-size: 12px }
.mx .h { color: var(--ink-2); text-align: center; align-self: end; font-weight: 600 }
.mx .cellx { border-radius: 12px; padding: 10px; min-height: 74px; display: flex; flex-direction: column; justify-content: space-between; border: 1px solid var(--glass-edge) }
.mx .cellx b { font-size: 18px; font-family: var(--f-num) }
.heat { display: grid; gap: 4px; font-size: 10.5px }
.heat .hc { aspect-ratio: 1.6; border-radius: 6px; display: grid; place-items: center; border: 1px solid var(--glass-edge); font-family: var(--f-num); color: var(--ink) }
.heat .hl { color: var(--ink-3); display: grid; place-items: center; font-family: var(--f-num) }
.filters { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px }
.filters button { font: inherit; font-size: 12px; border: 1px solid var(--glass-edge); background: var(--card); color: var(--ink-2); padding: 5px 12px; border-radius: var(--r-pill); cursor: pointer }
.filters button[aria-pressed="true"] { background: var(--solid); color: var(--solid-fg) }
[data-tip], [data-f] { cursor: help }
.i { flex: none; display: inline-grid; place-items: center; width: 15px; height: 15px; border-radius: 50%; font-size: 10px; font-weight: 700; line-height: 1; border: 1px solid currentColor; opacity: .7; font-family: var(--f-ui) }
.i:hover, .i:focus-visible { opacity: 1 }
.tip { position: fixed; z-index: 30; left: 0; top: 0; max-width: min(320px, calc(100vw - 24px)); padding: 11px 13px; border-radius: 14px;
  background: var(--solid); color: var(--solid-fg); font-size: 12.5px; line-height: 1.5; box-shadow: 0 14px 34px -10px var(--shadow);
  pointer-events: none; opacity: 0; transform: translateY(4px); transition: opacity .15s, transform .15s }
.tip.on { opacity: 1; transform: none }
.tip .t { display: block; font-weight: 600; margin-bottom: 3px }
.tip .r { display: flex; justify-content: space-between; gap: 14px }
.tip .v { font-family: var(--f-num); font-variant-numeric: tabular-nums }
.tip hr { border: 0; border-top: 1px solid currentColor; opacity: .2; margin: 7px 0 }
.dock { position: fixed; z-index: 5; left: 50%; transform: translateX(-50%); bottom: calc(16px + env(safe-area-inset-bottom, 0px));
  display: flex; gap: 4px; padding: 6px; border-radius: var(--r-pill); max-width: calc(100vw - 24px); overflow-x: auto }
.dock button { font: inherit; font-size: 13px; font-weight: 500; color: var(--ink-2); background: transparent; border: 0; padding: 9px 15px; border-radius: var(--r-pill); cursor: pointer; transition: background .2s, color .2s; white-space: nowrap }
.dock button:hover { color: var(--ink) }
.dock button[aria-current="page"] { background: var(--card-hi); color: var(--ink); box-shadow: 0 4px 14px -6px var(--shadow) }
button:focus-visible, [tabindex]:focus-visible { outline: 2px solid var(--me); outline-offset: 2px }
@media (prefers-reduced-motion: reduce) { .view { animation: none } .card, .tip { transition: none } }
@media (max-width: 860px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)) } .bar .chip.src { display: none } }
@media (max-width: 520px) {
  .who span { display: none }
  .mid { display: none }
  .bar { justify-content: space-between }
  .fc { grid-template-columns: minmax(0, 1fr) auto }
  .fc .name { grid-column: 1 / -1; margin-top: 6px }
  .tile .big { font-size: 20px; overflow-wrap: anywhere }
  .tile .pill { white-space: normal }
  .tile { padding: 14px }
  .dock button { padding: 9px 11px; font-size: 12.5px }
}
</style>
</head>
<body>
<div class="room" aria-hidden="true"><i class="panel"></i><i class="rack"></i><i class="lamp"></i><i class="cart"></i><i class="plant"></i><i class="table"></i></div>
<div class="app">
  <header class="bar glass">
    <div class="who" data-tip="who" tabindex="0"><b>CC</b><span>Cycle count</span></div>
    <div class="mid" id="mid"><span class="orb" aria-hidden="true"></span><span id="midtext"></span></div>
    <span class="chip src" data-tip="data" tabindex="0" id="srcchip"></span>
    <button class="chip" type="button" id="theme" aria-label="Switch light or dark">Theme</button>
  </header>
  <main class="stage glass" id="stage"></main>
</div>
<nav class="dock glass" aria-label="Views">
  <button type="button" data-view="overview">Overview</button>
  <button type="button" data-view="classes">Classes</button>
  <button type="button" data-view="schedule">Schedule</button>
  <button type="button" data-view="variance">Variance</button>
  <button type="button" data-view="map">Map</button>
  <button type="button" data-view="trend">Trend</button>
</nav>
<div class="tip" id="tip" role="tooltip"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById("data").textContent);
const stage = document.getElementById("stage"), tip = document.getElementById("tip");
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const N = v => v == null || v === "" ? null : Number(v);
const pct = (v, d = 1) => v == null ? "n/a" : (Number(v) * 100).toFixed(d) + "%";
const money = v => { const x = N(v); if (x == null) return "n/a"; const s = Math.abs(x).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2}); return (x < 0 ? "-$" : "$") + s };
const qty = v => { const x = N(v); return x == null ? "n/a" : (Number.isInteger(x) ? String(x) : x.toFixed(2)) };
const info = key => `<span class="i" data-tip="${key}" tabindex="0" aria-label="What does this mean?">?</span>`;
const clsColor = c => c === "A" ? "var(--ca)" : c === "B" ? "var(--cb)" : "var(--cc)";
const K = D.kpi, O = K.overall;
const TOL = Object.entries(D.tol).map(([c, t]) => `${c}: ${(t.pct * 100).toFixed(1)}% and $${N(t.value)}`).join(", ");
const TIPS = {
  who: `<span class="t">Who it is for</span>Whoever runs counts in a small store or stockroom: what to count next, what the counts found, and how accurate the records are.`,
  data: `<span class="t">Where the numbers come from</span>Files: ${esc(Object.values(D.inputs).join(", "))}. ${D.skus} SKUs. Schedule starts ${esc(D.start)}.`,
  ira: `<span class="t">Inventory record accuracy</span>Share of count events where the final verified count is within tolerance of the system record. Tolerance (${esc(D.tolMode)}): ${esc(TOL)}. Waiting recounts count as misses.`,
  va: `<span class="t">Value accuracy</span>1 minus total absolute variance value over total record value of the counted SKUs. A few big misses hurt it more than many small ones.`,
  comp: `<span class="t">Counts completed vs scheduled</span>A scheduled count is done if the SKU was counted within the completion window of its date, through the last count date.`,
  shrink: `<span class="t">Net adjustments</span>Sum of booked adjustment value. Negative means stock lost (shrink); the journal holds every line with approval status.`,
  target: `<span class="t">Target line</span>The dark tick marks 95%, a common goal for record accuracy. Set your own goal; the tool does not enforce one.`,
  pareto: `<span class="t">Pareto curve</span>SKUs ranked by ${D.basis === "value" ? "annual usage value" : "annual picks"}, left to right; the line is the running share of the total. Dashed lines are the A and B cut points.`,
  matrix: `<span class="t">ABC-XYZ matrix</span>ABC = how much an item matters (usage value or picks). XYZ = how steady its demand is (coefficient of variation per period). AZ items matter and swing, so they deserve the tightest watch.`,
  load: `<span class="t">Daily load</span>Counts planned per working day. The dashed line is capacity (counters x hours / minutes per count). Spikes come from triggered counts.`,
  cover: `<span class="t">Coverage</span>Share of SKUs whose planned cycle counts in the horizon meet the class frequency target.`,
  res: `<span class="t">Recount rule</span>A first count outside tolerance asks for a recount. If the recount is inside tolerance the first count was a counting error. If both agree on the variance, it is confirmed and adjusted. If they disagree, a third count is needed.`,
  cut: `<span class="t">Cut-off</span>Receipts and shipments posted between the snapshot and the count change what the shelf should hold. The tool adds them before judging the count. Same-day movements without a time are left out and marked ambiguous.`,
  heat: `<span class="t">Warehouse heatmap</span>Rows are aisles, columns are bays. Color shows net adjustment value booked in that bay: coral for loss, green for gain. Darker means larger.`,
  recur: `<span class="t">Recurring variance</span>SKUs flagged out of tolerance at least twice. Repeat shortages in one direction usually mean theft, a receiving habit, or a unit-of-measure mix-up.`
};

function tile(label, big, note, key, solid) {
  return `<div class="card lift tile${solid ? " solid" : ""}"><span class="lbl">${label}${key ? " " + info(key) : ""}</span><span class="big num">${big}</span>${note}</div>`;
}
function bars(rows, max, baseline) {
  return `<div class="fc">${rows.map((r, i) => `<div class="row" data-f="${r.key}" tabindex="0" aria-label="${esc(r.n)}: ${esc(r.label)}">
    <div class="name">${esc(r.n)}<small>${esc(r.sub || "")}</small></div>
    <div class="ftrack"><i class="fill" style="width:${Math.max(0, Math.min(100, r.v / max * 100))}%;--c:${r.c}"></i>${baseline == null ? "" : `<i class="base" style="left:${baseline / max * 100}%"></i>`}</div>
    <div class="val num">${esc(r.label)}</div></div>`).join("")}</div>`;
}
const FTIPS = {};

function overview() {
  const by = K.by_class, comp = K.completion;
  const ira = O.ira, good = ira != null && ira >= 0.95;
  const rows = ["A", "B", "C"].map(c => {
    const v = by[c].ira; FTIPS["ira" + c] = `<span class="t">Class ${c}</span><div class="r"><span>Events</span><span class="v">${by[c].events}</span></div><div class="r"><span>Accurate</span><span class="v">${by[c].accurate}</span></div><div class="r"><span>IRA</span><span class="v">${pct(v)}</span></div><div class="r"><span>Value accuracy</span><span class="v">${pct(by[c].value_accuracy)}</span></div><hr>Tolerance: ${(D.tol[c].pct * 100).toFixed(1)}% and $${N(D.tol[c].value)}.`;
    return {key: "ira" + c, n: `Class ${c}`, sub: `${by[c].events} events`, v: v == null ? 0 : v * 100, c: clsColor(c), label: pct(v)};
  });
  const res = K.resolutions || {};
  const resOrder = ["match", "within tolerance", "count error", "confirmed", "single count", "recount pending", "inconsistent"];
  const resRows = resOrder.filter(k => res[k]).map(k => {
    const bad = ["confirmed", "single count", "recount pending", "inconsistent"].includes(k);
    FTIPS["res" + k] = `<span class="t">${esc(k)}</span>${res[k]} of ${D.nEvents} count events.`;
    return {key: "res" + k, n: k, v: res[k], c: bad ? "var(--me)" : k === "count error" ? "var(--warn)" : "var(--good)", label: String(res[k])};
  });
  const maxRes = Math.max(1, ...resRows.map(r => r.v));
  return `<div class="head"><div><h1>How accurate are the stock records?</h1>
    <p class="sub">${D.nEvents} count events checked against the system record, with receipts and shipments between snapshot and count taken into account. ${K.flagged} are out of tolerance, ${K.recurring_skus} SKUs keep coming back.</p></div>
    <span class="tag">through ${esc(comp.through || D.start)}</span></div>
  <div class="tiles">
    ${tile("Record accuracy (IRA)", pct(ira), `<span class="pill ${good ? "good" : ira != null && ira >= 0.85 ? "warn" : "bad"}">${O.accurate} of ${O.events} within tolerance</span>`, "ira", true)}
    ${tile("Value accuracy", pct(O.value_accuracy), `<span class="note">gross variance ${money(O.gross_variance_value)}</span>`, "va")}
    ${tile("Counts completed", pct(comp.rate), `<span class="note">${comp.completed} of ${comp.scheduled} scheduled</span>`, "comp")}
    ${tile("Net adjustments", money(N(K.shrink_value) + N(K.gain_value)), `<span class="pill ${N(K.shrink_value) < 0 ? "bad" : "flat"}">shrink ${money(K.shrink_value)}</span>`, "shrink")}
  </div>
  <div class="grid2">
    <section class="card panel-card"><div class="row-head"><h2>IRA by class ${info("target")}</h2>
      <div class="legend"><span><i class="sw" style="--c:var(--ca)"></i>A</span><span><i class="sw" style="--c:var(--cb)"></i>B</span><span><i class="sw" style="--c:var(--cc)"></i>C</span><span><i class="tk"></i>95% goal</span></div></div>
      ${bars(rows, 100, 95)}<div class="hint">Hover or tap a row for counts and tolerance.</div></section>
    <section class="card panel-card"><div class="row-head"><h2>What the recount rule decided ${info("res")}</h2></div>
      ${bars(resRows, maxRes, null)}
      <p class="hint">${K.cutoff_events} events had movements between snapshot and count; ${K.cutoff_explained} of those were only off because of timing. ${K.misslots} counts found stock in a second bin. ${K.adjustments} adjustments, ${K.adjustments_needing_approval} above the approval limit.</p></section>
  </div>
  ${D.warnings.length ? `<section class="card panel-card solid-read"><h2>Warnings</h2>${D.warnings.map(w => `<p>${esc(w)}</p>`).join("")}</section>` : ""}`;
}

function paretoSVG() {
  const W = 560, H = 230, L = 36, B = 22, T = 8, R = 8, w = W - L - R, h = H - T - B;
  const pts = D.pareto.map(p => [L + p.x * w, T + h - p.y * h]);
  const path = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  const grid = [0, .25, .5, .75, 1].map(g => `<line class="grid" x1="${L}" x2="${L + w}" y1="${T + h - g * h}" y2="${T + h - g * h}"/><text x="${L - 6}" y="${T + h - g * h + 3}" text-anchor="end">${g * 100}%</text>`).join("");
  const cuts = D.cuts.map((c, i) => `<line x1="${L}" x2="${L + w}" y1="${T + h - c * h}" y2="${T + h - c * h}" style="stroke:${i ? "var(--cb)" : "var(--ca)"};stroke-dasharray:4 4;stroke-width:1.2"/><text x="${L + w}" y="${T + h - c * h - 4}" text-anchor="end">${i ? "B" : "A"} cut ${(c * 100).toFixed(0)}%</text>`).join("");
  const dots = D.pareto.map((p, i) => `<circle cx="${pts[i][0].toFixed(1)}" cy="${pts[i][1].toFixed(1)}" r="2.4" style="fill:${clsColor(p.abc)}"/>`).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Pareto curve of cumulative share by SKU rank">${grid}${cuts}
    <path d="${path}" style="fill:none;stroke:var(--ink);stroke-width:1.6"/>${dots}
    <text x="${L}" y="${H - 4}">top SKU</text><text x="${L + w}" y="${H - 4}" text-anchor="end">all ${D.skus} SKUs</text></svg>`;
}
function classes() {
  const m = D.matrix, maxV = Math.max(1, ...Object.values(m).map(c => N(c.annual_value)));
  let mx = `<div class="mx"><span></span><span class="h">X steady</span><span class="h">Y variable</span><span class="h">Z erratic</span>`;
  for (const a of "ABC") {
    mx += `<span class="h" style="align-self:center">${a}</span>`;
    for (const x of "XYZ") {
      const c = m[a + x], share = N(c.annual_value) / maxV;
      FTIPS["mx" + a + x] = `<span class="t">${a}${x}</span><div class="r"><span>SKUs</span><span class="v">${c.skus}</span></div><div class="r"><span>Annual value</span><span class="v">${money(c.annual_value)}</span></div>`;
      mx += `<div class="cellx" data-f="mx${a}${x}" tabindex="0" style="background:color-mix(in srgb, ${clsColor(a)} ${Math.round(8 + share * 55)}%, transparent)"><b>${c.skus}</b><span class="num">${money(c.annual_value)}</span></div>`;
    }
  }
  mx += `</div>`;
  D.top.forEach((t, i) => FTIPS["top" + i] = `<span class="t">${esc(t.sku)} (${esc(t.cell)})</span>${esc(t.why)}`);
  return `<div class="head"><div><h1>Which items matter most?</h1>
    <p class="sub">ABC by ${D.basis === "value" ? "annual usage value" : "annual picks"} with cut points at ${(D.cuts[0] * 100).toFixed(0)}% and ${(D.cuts[1] * 100).toFixed(0)}%; XYZ by how much monthly demand swings. Hover any SKU for the reason it landed where it did.</p></div><span class="tag">${D.skus} SKUs</span></div>
  <div class="grid2">
    <section class="card panel-card"><div class="row-head"><h2>ABC-XYZ matrix ${info("matrix")}</h2></div>${mx}</section>
    <section class="card panel-card"><div class="row-head"><h2>Pareto curve ${info("pareto")}</h2></div>${paretoSVG()}</section>
  </div>
  <section class="card panel-card solid-read"><h2>Top 30 SKUs</h2><div class="scroll tall"><table><thead><tr><th>#</th><th>SKU</th><th>Description</th><th>Class</th><th class="n">Annual value</th><th class="n">Picks/yr</th><th class="n">CV</th></tr></thead><tbody>
    ${D.top.map((t, i) => `<tr data-f="top${i}" tabindex="0"><td class="num">${i + 1}</td><td class="num">${esc(t.sku)}</td><td>${esc(t.desc)}</td><td><span class="pill flat">${esc(t.cell)}</span></td><td class="n num">${money(t.value)}</td><td class="n num">${qty(t.picks)}</td><td class="n num">${t.cv == null ? "n/a" : t.cv.toFixed(2)}</td></tr>`).join("")}
  </tbody></table></div></section>`;
}

function loadSVG() {
  const days = D.sched.daily, cap = D.sched.capacity_per_day, n = days.length;
  const W = 900, H = 200, L = 30, B = 22, T = 10, R = 6, w = W - L - R, h = H - T - B;
  const mx = Math.max(1, ...days.map(d => d.load));
  const top = cap <= mx * 1.5 ? Math.max(mx, cap) * 1.1 : mx * 1.15, bw = w / Math.max(n, 1);
  const y = v => T + h - v / top * h;
  const ticks = [0, Math.round(top / 2), Math.round(top)].map(t => `<line class="grid" x1="${L}" x2="${L + w}" y1="${y(t)}" y2="${y(t)}"/><text x="${L - 5}" y="${y(t) + 3}" text-anchor="end">${t}</text>`).join("");
  const bars = days.map((d, i) => `<rect x="${(L + i * bw).toFixed(2)}" y="${y(d.load).toFixed(1)}" width="${Math.max(bw - .6, .6).toFixed(2)}" height="${(T + h - y(d.load)).toFixed(1)}" style="fill:${d.load > cap ? "var(--bad)" : "var(--me)"};opacity:.85"><title>${d.day}: ${d.load} counts</title></rect>`).join("");
  const capLine = cap <= top ? `<line x1="${L}" x2="${L + w}" y1="${y(cap)}" y2="${y(cap)}" style="stroke:var(--ink);stroke-dasharray:5 4"/><text x="${L + w}" y="${y(cap) - 4}" text-anchor="end">capacity ${cap}</text>` : `<text x="${L + w}" y="${T + 8}" text-anchor="end">capacity ${cap} (above chart)</text>`;
  const months = days.map((d, i) => [d.day, i]).filter(([d], i, a) => i === 0 || d.slice(5, 7) !== a[i - 1][0].slice(5, 7));
  const labels = months.filter(([, i]) => i * bw < w - 50).map(([d, i]) => `<text x="${L + i * bw}" y="${H - 6}">${d.slice(0, 7)}</text>`).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Counts per working day">${ticks}${bars}${capLine}${labels}</svg>`;
}
function schedule() {
  const s = D.sched, cov = s.coverage;
  const rows = ["A", "B", "C"].map(c => {
    FTIPS["cov" + c] = `<span class="t">Class ${c}</span><div class="r"><span>SKUs</span><span class="v">${cov[c].skus}</span></div><div class="r"><span>Target per SKU</span><span class="v">${cov[c].target_per_sku}</span></div><div class="r"><span>Cycle counts planned</span><span class="v">${cov[c].scheduled}</span></div><div class="r"><span>SKUs meeting target</span><span class="v">${cov[c].met}</span></div>`;
    return {key: "cov" + c, n: `Class ${c}`, sub: `${cov[c].target_per_sku}x a year, ${cov[c].skus} SKUs`, v: cov[c].coverage * 100, c: clsColor(c), label: pct(cov[c].coverage, 0)};
  });
  return `<div class="head"><div><h1>What gets counted, and when?</h1>
    <p class="sub">${s.working_days} working days from ${esc(D.start)} after weekends, holidays and closures. A items ${D.freq.A}x a year, B ${D.freq.B}x, C ${D.freq.C}x, cut into short runs of neighbouring bins so a counter walks one or two aisles a day.</p></div>
    <span class="tag">${s.entries} counts planned</span></div>
  <div class="tiles">
    ${tile("Mean per day", s.load_mean, `<span class="note">min ${s.load_min}, max ${s.load_max}, sd ${s.load_stdev}</span>`, "load")}
    ${tile("Capacity per day", s.capacity_per_day, `<span class="note">counters x hours / minutes per count</span>`, null, true)}
    ${tile("Triggered counts", s.trigger_entries, `<span class="note">negative or low on-hand</span>`, null)}
    ${tile("Aisles per day", s.aisles_per_day, `<span class="pill ${s.overflow ? "bad" : "good"}">${s.overflow} left unplanned</span>`, null)}
  </div>
  <section class="card panel-card"><div class="row-head"><h2>Counts per working day ${info("load")}</h2></div>${loadSVG()}</section>
  <div class="grid2">
    <section class="card panel-card"><div class="row-head"><h2>Frequency coverage ${info("cover")}</h2></div>${bars(rows, 100, 100)}</section>
    <section class="card panel-card solid-read"><h2>Next counts</h2><div class="scroll tall"><table><thead><tr><th>Date</th><th>Counter</th><th>Location</th><th>SKU</th><th>Class</th><th>Why</th></tr></thead><tbody>
      ${D.upcoming.map(u => `<tr><td class="num">${esc(u.day)}</td><td class="num">${u.counter}</td><td class="num">${esc(u.loc)}</td><td class="num">${esc(u.sku)}</td><td>${esc(u.abc)}</td><td>${esc(u.reason)}</td></tr>`).join("") || `<tr><td colspan="6">Nothing left in the horizon.</td></tr>`}
    </tbody></table></div></section>
  </div>`;
}

let vfilter = "all";
function variance() {
  const ev = D.events.filter(e => vfilter === "all" || e.abc === vfilter || (vfilter === "mis" && e.mis) || (vfilter === "pending" && (e.res === "recount pending" || e.res === "inconsistent")));
  ev.forEach((e, i) => FTIPS["ev" + i] = `<span class="t">${esc(e.sku)} on ${esc(e.day)}</span>
    <div class="r"><span>Snapshot</span><span class="v">${qty(e.snap)}</span></div><div class="r"><span>Expected after cut-off</span><span class="v">${qty(e.exp)}</span></div>
    <div class="r"><span>First count</span><span class="v">${qty(e.first)}</span></div><div class="r"><span>Final count</span><span class="v">${qty(e.final)}</span></div><hr>
    ${esc(e.res)}${e.cut !== "none" ? `; cut-off ${esc(e.cut)}` : ""}${e.mis ? `; stock also found at ${esc(e.mis)}` : ""}${e.note ? `<hr>${esc(e.note)}` : ""}`);
  const btn = (k, l) => `<button type="button" data-vf="${k}" aria-pressed="${vfilter === k}">${l}</button>`;
  return `<div class="head"><div><h1>Which counts are off?</h1>
    <p class="sub">Every count event out of tolerance after the recount rule, worst value first. Pending and inconsistent ones need another count before anyone books an adjustment.</p></div>
    <span class="tag">${D.events.length} flagged</span></div>
  <section class="card panel-card solid-read"><div class="filters">${btn("all", "All")}${btn("A", "Class A")}${btn("B", "Class B")}${btn("C", "Class C")}${btn("pending", "Needs recount")}${btn("mis", "Found in other bin")}</div>
    <div class="scroll tall"><table><thead><tr><th>Date</th><th>SKU</th><th>Class</th><th>Location</th><th class="n">Expected</th><th class="n">Counted</th><th class="n">Variance</th><th class="n">Value</th><th>Outcome</th></tr></thead><tbody>
    ${ev.map((e, i) => `<tr data-f="ev${i}" tabindex="0"><td class="num">${esc(e.day)}</td><td class="num">${esc(e.sku)}</td><td>${esc(e.abc)}</td><td class="num">${esc(e.loc)}</td><td class="n num">${qty(e.exp)}</td><td class="n num">${qty(e.final)}</td><td class="n num">${qty(e.var)}</td><td class="n num" style="color:${N(e.val) < 0 ? "var(--bad)" : "var(--good)"}">${money(e.val)}</td><td><span class="pill ${e.res === "confirmed" || e.res === "single count" ? "bad" : "warn"}">${esc(e.res)}</span>${e.mis ? ` <span class="pill flat">other bin</span>` : ""}${e.cut !== "none" ? ` <span class="pill flat">cut-off</span>` : ""}</td></tr>`).join("") || `<tr><td colspan="9">No flagged counts in this filter.</td></tr>`}
    </tbody></table></div></section>
  <div class="grid1">
    <section class="card panel-card solid-read"><h2>Recurring variance ${info("recur")}</h2><div class="scroll tall"><table><thead><tr><th>SKU</th><th>Category</th><th class="n">Flags</th><th>Direction</th><th class="n">Net value</th></tr></thead><tbody>
      ${D.recurring.map(r => `<tr><td class="num">${esc(r.sku)}</td><td>${esc(r.category)}</td><td class="n num">${r.flagged_events}</td><td>${esc(r.direction)}</td><td class="n num">${money(r.net_value)}</td></tr>`).join("") || `<tr><td colspan="5">None yet.</td></tr>`}</tbody></table></div></section>
    <section class="card panel-card solid-read"><h2>Cut-off timing ${info("cut")}</h2><div class="scroll tall"><table><thead><tr><th>SKU</th><th>Counted</th><th class="n">Snapshot</th><th class="n">Moves</th><th class="n">Raw var</th><th class="n">Adj. var</th><th>Status</th></tr></thead><tbody>
      ${D.cutoff.map(c => `<tr><td class="num">${esc(c.sku)}</td><td class="num">${esc(c.counted_at)}</td><td class="n num">${qty(c.snapshot_qty)}</td><td class="n num">${qty(c.moves_net)}</td><td class="n num">${qty(c.raw_variance)}</td><td class="n num">${qty(c.adjusted_variance)}</td><td>${c.explains_variance ? `<span class="pill good">timing only</span>` : esc(c.status)}</td></tr>`).join("") || `<tr><td colspan="7">No movements fell between a snapshot and a count.</td></tr>`}</tbody></table></div></section>
  </div>`;
}

function heatmap() {
  const aisles = [...new Set(D.locs.map(l => l.aisle))];
  const bays = [...new Set(D.locs.map(l => l.bay))].sort((a, b) => (Number(a) - Number(b)) || a.localeCompare(b));
  const maxAbs = Math.max(1, ...D.locs.map(l => Math.abs(N(l.net_value))));
  const at = {}; D.locs.forEach(l => at[l.aisle + "|" + l.bay] = l);
  let g = `<div class="heat" style="grid-template-columns:42px repeat(${bays.length}, minmax(0, 1fr))"><span></span>${bays.map(b => `<span class="hl">${esc(b)}</span>`).join("")}`;
  aisles.forEach(a => {
    g += `<span class="hl">${esc(a)}</span>`;
    bays.forEach(b => {
      const l = at[a + "|" + b];
      if (!l) { g += `<span class="hc" style="opacity:.3"></span>`; return }
      const v = N(l.net_value), s = Math.min(1, Math.abs(v) / maxAbs), col = v < 0 ? "var(--bad)" : v > 0 ? "var(--good)" : "var(--ink-3)";
      const key = "h" + a + "-" + b;
      FTIPS[key] = `<span class="t">Aisle ${esc(a)}, bay ${esc(b)}</span><div class="r"><span>Count events</span><span class="v">${l.events}</span></div><div class="r"><span>Flagged</span><span class="v">${l.flagged}</span></div><div class="r"><span>Found in other bin</span><span class="v">${l.misslots}</span></div><div class="r"><span>Net adjustments</span><span class="v">${money(v)}</span></div>`;
      g += `<span class="hc" data-f="${key}" tabindex="0" style="background:color-mix(in srgb, ${col} ${Math.round(10 + s * 75)}%, transparent)">${l.flagged || ""}</span>`;
    });
  });
  g += `</div>`;
  const cats = D.cats.slice().sort((x, y) => N(x.net) - N(y.net));
  const maxC = Math.max(1, ...cats.map(c => Math.abs(N(c.loss))));
  const crow = cats.map((c, i) => { FTIPS["cat" + i] = `<span class="t">${esc(c.category)}</span><div class="r"><span>Loss</span><span class="v">${money(c.loss)}</span></div><div class="r"><span>Gain</span><span class="v">${money(c.gain)}</span></div><div class="r"><span>Net</span><span class="v">${money(c.net)}</span></div><div class="r"><span>Flagged / events</span><span class="v">${c.flagged} / ${c.events}</span></div>`;
    return {key: "cat" + i, n: c.category, sub: `${c.flagged} of ${c.events} flagged`, v: Math.abs(N(c.loss)) / maxC * 100, c: "var(--bad)", label: money(c.loss)} });
  return `<div class="head"><div><h1>Where is stock going missing?</h1>
    <p class="sub">Booked adjustments by bay and by category. Numbers in cells are flagged counts. One hot bay next to quiet ones often points at a mis-slot or a put-away habit; one hot category points at shrink.</p></div><span class="tag">${D.journal.entries} adjustments</span></div>
  <section class="card panel-card"><div class="row-head"><h2>Warehouse heatmap ${info("heat")}</h2>
    <div class="legend"><span><i class="sw" style="--c:var(--bad)"></i>net loss</span><span><i class="sw" style="--c:var(--good)"></i>net gain</span></div></div><div class="scroll">${g}</div></section>
  <section class="card panel-card"><div class="row-head"><h2>Shrink by category</h2></div>${bars(crow, 100, null)}
    <p class="hint">Journal: ${D.journal.approved} approved, ${D.journal.pending} waiting for approval, net ${money(D.journal.net)}.</p></section>`;
}

function trendSVG() {
  const t = K.trend.filter(r => r.events > 0 || r.scheduled > 0);
  const W = 900, H = 240, L = 36, B = 24, T = 10, R = 10, w = W - L - R, h = H - T - B, n = t.length;
  if (!n) return `<p class="note">No counts yet.</p>`;
  const x = i => L + (n === 1 ? w / 2 : i / (n - 1) * w), y = v => T + h - v * h;
  const lo = Math.max(0, Math.floor(Math.min(...t.flatMap(r => [r.ira, r.completion, r.ira_A, r.ira_B, r.ira_C].filter(v => v != null))) * 10) / 10 - .1);
  const yy = v => T + h - (v - lo) / (1 - lo) * h;
  const line = (k, col, dash) => { const pts = t.map((r, i) => r[k] == null ? null : [x(i), yy(r[k])]); let d = "", pen = false;
    pts.forEach(p => { if (!p) { pen = false; return } d += (pen ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1); pen = true });
    return `<path d="${d}" style="fill:none;stroke:${col};stroke-width:${k === "ira" ? 2.6 : 1.5};${dash ? "stroke-dasharray:5 4" : ""}"/>` + pts.map((p, i) => p ? `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${k === "ira" ? 3.2 : 2}" style="fill:${col}"><title>${t[i].period} ${k}: ${pct(t[i][k])}</title></circle>` : "").join("") };
  const grid = [0, .25, .5, .75, 1].map(g => lo + g * (1 - lo)).map(v => `<line class="grid" x1="${L}" x2="${L + w}" y1="${yy(v)}" y2="${yy(v)}"/><text x="${L - 5}" y="${yy(v) + 3}" text-anchor="end">${Math.round(v * 100)}%</text>`).join("");
  const labels = t.map((r, i) => i % Math.ceil(n / 8) === 0 ? `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${r.period.slice(5)}</text>` : "").join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Record accuracy and completion by period">${grid}${line("ira_A", "var(--ca)")}${line("ira_B", "var(--cb)")}${line("ira_C", "var(--cc)")}${line("completion", "var(--good)", true)}${line("ira", "var(--ink)")}${labels}</svg>`;
}
function trend() {
  return `<div class="head"><div><h1>Is accuracy getting better?</h1><p class="sub">Record accuracy per ${esc(D.trendPeriod)} overall and by class, with the share of scheduled counts done. Early periods with few counts swing a lot.</p></div><span class="tag">${K.trend.length} periods</span></div>
  <section class="card panel-card"><div class="row-head"><h2>Trend ${info("ira")}</h2><div class="legend"><span><i class="sw" style="--c:var(--ink)"></i>IRA all</span><span><i class="sw" style="--c:var(--ca)"></i>A</span><span><i class="sw" style="--c:var(--cb)"></i>B</span><span><i class="sw" style="--c:var(--cc)"></i>C</span><span><i class="sw" style="--c:var(--good)"></i>completion</span></div></div>${trendSVG()}</section>
  <section class="card panel-card solid-read"><h2>By period</h2><div class="scroll tall"><table><thead><tr><th>Period starting</th><th class="n">Events</th><th class="n">IRA</th><th class="n">A</th><th class="n">B</th><th class="n">C</th><th class="n">Value acc.</th><th class="n">Done / due</th></tr></thead><tbody>
  ${K.trend.map(r => `<tr><td class="num">${esc(r.period)}</td><td class="n num">${r.events}</td><td class="n num">${pct(r.ira)}</td><td class="n num">${pct(r.ira_A)}</td><td class="n num">${pct(r.ira_B)}</td><td class="n num">${pct(r.ira_C)}</td><td class="n num">${pct(r.value_accuracy)}</td><td class="n num">${r.completed} / ${r.scheduled}</td></tr>`).join("")}
  </tbody></table></div></section>`;
}

document.getElementById("midtext").textContent = `Cycle counts: IRA ${pct(O.ira)}, ${K.flagged} flagged, ${D.skus} SKUs`;
document.getElementById("srcchip").textContent = Object.values(D.inputs).length ? Object.values(D.inputs).slice(0, 2).join(", ") + (Object.values(D.inputs).length > 2 ? " +" + (Object.values(D.inputs).length - 2) : "") : "no files";

const SEL = "[data-tip],[data-f]";
let tipFor = null;
function tipHTML(el) { if (el.dataset.tip) return TIPS[el.dataset.tip] || ""; if (el.dataset.f) return FTIPS[el.dataset.f] || ""; return "" }
function showTip(el) {
  const html = tipHTML(el); if (!html) return hideTip();
  tipFor = el; tip.innerHTML = html; tip.classList.add("on");
  const r = (el.classList.contains("row") ? el.querySelector(".ftrack") : el).getBoundingClientRect();
  const t = tip.getBoundingClientRect(), pad = 12;
  const left = Math.max(pad, Math.min(r.left + r.width / 2 - t.width / 2, innerWidth - t.width - pad));
  let top = r.top - t.height - 10; if (top < pad) top = Math.min(r.bottom + 10, innerHeight - t.height - pad);
  tip.style.left = left + "px"; tip.style.top = Math.max(pad, top) + "px";
}
function hideTip() { tipFor = null; tip.classList.remove("on") }
document.addEventListener("pointerover", e => { if (e.pointerType !== "mouse") return; const el = e.target.closest(SEL); if (el && el !== tipFor) showTip(el); else if (!el && tipFor) hideTip() });
document.addEventListener("pointerleave", hideTip);
document.addEventListener("click", e => {
  const f = e.target.closest("[data-vf]"); if (f) { vfilter = f.dataset.vf; show("variance", true); return }
  const el = e.target.closest(SEL); if (el) { el === tipFor && e.pointerType !== "mouse" ? hideTip() : showTip(el) } else hideTip();
});
document.addEventListener("focusin", e => { const el = e.target.closest(SEL); if (el && e.target === el) showTip(el) });
document.addEventListener("focusout", hideTip);
document.addEventListener("keydown", e => { if (e.key === "Escape") hideTip() });
addEventListener("scroll", hideTip, {passive: true});
addEventListener("resize", hideTip);
document.getElementById("theme").addEventListener("click", () => {
  const root = document.documentElement, dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
});
const VIEWS = {overview, classes, schedule, variance, map: heatmap, trend};
let current = "overview";
function show(name, keepHash) {
  hideTip(); current = VIEWS[name] ? name : "overview";
  stage.innerHTML = `<div class="view">${VIEWS[current]()}</div>`;
  document.querySelectorAll(".dock button").forEach(b => b.dataset.view === current ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (!keepHash) { try { history.replaceState(null, "", "#" + current) } catch (_) {} scrollTo({top: 0}) }
}
document.querySelectorAll(".dock button").forEach(b => b.addEventListener("click", () => show(b.dataset.view)));
addEventListener("hashchange", () => show(location.hash.slice(1), true));
const q = new URLSearchParams(location.search); if (q.get("theme")) document.documentElement.dataset.theme = q.get("theme");
show(location.hash.slice(1), true);
</script>
</body>
</html>
"""
