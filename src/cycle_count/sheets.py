"""Printable count sheets in walk order, one per day and counter, with an optional blind mode."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path

from .core import Item, When, fmt_qty
from .export import write_xlsx
from .schedule import Entry
from .variance import Ledger


def sheet_rows(
    entries: list[Entry], items: dict[str, Item], ledger: Ledger | None, blind: bool
) -> list[dict]:
    rows = []
    for e in sorted(entries, key=lambda e: (e.day, e.counter, e.seq)):
        it = items[e.sku]
        system = ""
        if not blind and ledger is not None:
            snap = ledger.snapshot_at(e.sku, When(datetime.combine(e.day, time(23, 59)), True))
            system = fmt_qty(snap.qty) if snap else "n/a"
        rows.append(
            {
                "sheet": f"{e.day.isoformat()}-C{e.counter}",
                "date": e.day.isoformat(),
                "counter": e.counter,
                "seq": e.seq,
                "location": e.location,
                "sku": e.sku,
                "description": it.description,
                "uom": it.uom,
                "class": e.abc,
                "reason": e.reason,
                "system_qty": "" if blind else system,
                "counted_qty": "",
                "found_in_other_bin": "",
                "initials": "",
            }
        )
    return rows


CSS = """
:root { --paper: #fffdf9; --ink: #2a2019; --ink-2: rgba(42,32,25,.62); --rule: rgba(42,32,25,.18); --me: #e2583a; --wall: #e9ddcf }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --paper: #2b211b; --ink: #f6ece2; --ink-2: rgba(246,236,226,.66); --rule: rgba(246,236,226,.2); --me: #ff7a55; --wall: #1d140e } }
:root[data-theme="dark"] { --paper: #2b211b; --ink: #f6ece2; --ink-2: rgba(246,236,226,.66); --rule: rgba(246,236,226,.2); --me: #ff7a55; --wall: #1d140e }
* { box-sizing: border-box }
body { margin: 0; background: var(--wall); color: var(--ink); font: 13px/1.45 "Segoe UI", system-ui, sans-serif; padding: 24px 16px }
.sheet { max-width: 900px; margin: 0 auto 28px; background: var(--paper); border-radius: 18px; padding: 24px 28px; box-shadow: 0 20px 50px -24px rgba(70,40,20,.4) }
header { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 24px; border-bottom: 2px solid var(--ink); padding-bottom: 10px; margin-bottom: 12px }
h1 { font-size: 20px; margin: 0 }
.meta { color: var(--ink-2); font-size: 12px }
.blind { display: inline-block; font-size: 11px; font-weight: 700; letter-spacing: .06em; color: #fff; background: var(--me); border-radius: 999px; padding: 2px 10px; margin-left: 8px; vertical-align: 3px }
table { width: 100%; border-collapse: collapse }
th { text-align: left; font-size: 11px; color: var(--ink-2); font-weight: 600; padding: 4px 6px; border-bottom: 1px solid var(--rule) }
td { padding: 9px 6px; border-bottom: 1px solid var(--rule); vertical-align: top }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums }
td.box { width: 90px; border-left: 1px solid var(--rule); border-right: 1px solid var(--rule) }
.mono { font-family: ui-monospace, "Cascadia Mono", monospace; font-size: 12px }
.small { font-size: 11px; color: var(--ink-2) }
footer { display: flex; justify-content: space-between; gap: 20px; margin-top: 18px; font-size: 12px; color: var(--ink-2) }
footer span { border-top: 1px solid var(--ink); padding-top: 4px; min-width: 180px }
@media print {
  :root { --paper: #fff; --ink: #000; --ink-2: #444; --rule: #999; --wall: #fff }
  body { padding: 0; background: #fff }
  .sheet { box-shadow: none; border-radius: 0; max-width: none; margin: 0; padding: 0; break-after: page }
  .blind { color: #000; border: 1px solid #000; background: none }
}
@media (max-width: 600px) { .sheet { padding: 16px } td.box { width: 60px } .hide-sm { display: none } }
"""


def render_html(rows: list[dict], blind: bool, title: str = "Count sheets") -> str:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["sheet"]].append(r)
    e = html.escape
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>{e(title)}</title><style>{CSS}</style></head><body>",
    ]
    if not groups:
        parts.append("<section class='sheet'><h1>No counts scheduled for this range.</h1></section>")
    for sheet, rs in groups.items():
        first = rs[0]
        badge = "<span class='blind'>BLIND</span>" if blind else ""
        parts.append("<section class='sheet'><header><div>")
        parts.append(f"<h1>Cycle count {e(first['date'])}{badge}</h1>")
        parts.append(
            f"<div class='meta'>Sheet {e(sheet)} &middot; Counter {first['counter']} &middot; {len(rs)} lines in walk order</div>"
        )
        parts.append(
            "</div><div class='meta'>Count every bin listed. Record stock found in other bins on the line.</div></header>"
        )
        sys_head = "" if blind else "<th class='n'>System</th>"
        parts.append(
            "<table><thead><tr><th>#</th><th>Location</th><th>SKU</th><th>Description</th>"
            f"<th class='hide-sm'>UOM</th>{sys_head}<th>Counted</th><th class='hide-sm'>Other bin / qty</th></tr></thead><tbody>"
        )
        for r in rs:
            sys_cell = "" if blind else f"<td class='n mono'>{e(str(r['system_qty']))}</td>"
            parts.append(
                f"<tr><td class='mono'>{r['seq']}</td><td class='mono'>{e(r['location'])}</td>"
                f"<td class='mono'>{e(r['sku'])}</td><td>{e(r['description'])}"
                f"<div class='small'>{e(r['class'])} &middot; {e(r['reason'])}</div></td>"
                f"<td class='hide-sm'>{e(r['uom'])}</td>{sys_cell}<td class='box'></td><td class='box hide-sm'></td></tr>"
            )
        parts.append(
            "</tbody></table><footer><span>Counted by</span><span>Time started / finished</span><span>Checked by</span></footer></section>"
        )
    parts.append("</body></html>")
    return "".join(parts)


def write_sheets(out_dir: Path, rows: list[dict], blind: bool, stem: str = "count_sheets") -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    p = out_dir / f"{stem}.html"
    p.write_text(render_html(rows, blind), encoding="utf-8")
    written.append(p)
    cols = (
        ["seq", "location", "sku", "description", "uom", "class"]
        + ([] if blind else ["system_qty"])
        + [
            "counted_qty",
            "found_in_other_bin",
            "initials",
        ]
    )
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["sheet"]].append(r)
    if len(groups) <= 40:
        sheets = [(name, rs, cols) for name, rs in groups.items()] or [("empty", [], cols)]
    else:
        sheets = [("count sheets", rows, ["sheet", *cols])]
    x = write_xlsx(out_dir / f"{stem}.xlsx", sheets)
    if x:
        written.append(x)
    return written


def select_days(entries: list[Entry], day: date | None, until: date | None) -> list[Entry]:
    if day is None:
        if not entries:
            return []
        day = min(e.day for e in entries)
    until = until or day
    return [e for e in entries if day <= e.day <= until]
