"""Read the five input tables from CSV or xlsx, mapping columns by TOML or by header aliases."""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from pathlib import Path

from .core import (
    CountRow,
    Dataset,
    InputError,
    Item,
    Movement,
    Snapshot,
    Usage,
    parse_date,
    parse_when,
    to_decimal,
)

ALIASES: dict[str, dict[str, list[str]]] = {
    "items": {
        "sku": [
            "sku",
            "item",
            "itemno",
            "itemnumber",
            "itemcode",
            "itemid",
            "partnumber",
            "partno",
            "productcode",
        ],
        "description": ["description", "desc", "itemdescription", "name", "itemname", "productname"],
        "unit_cost": ["unitcost", "cost", "avgcost", "averagecost", "standardcost", "stdcost", "costeach"],
        "location": ["location", "bin", "binlocation", "loc", "slot", "homebin", "binloc"],
        "uom": ["uom", "unitofmeasure", "unit", "units", "um"],
        "category": ["category", "cat", "department", "dept", "productgroup", "family"],
    },
    "snapshots": {
        "sku": ["sku", "item", "itemno", "itemnumber", "itemcode", "itemid", "partnumber", "productcode"],
        "qty": ["qty", "onhand", "onhandqty", "qtyonhand", "quantity", "systemqty", "bookqty", "balance"],
        "as_of": ["asof", "snapshotat", "snapshotdate", "timestamp", "datetime", "date"],
    },
    "usage": {
        "sku": ["sku", "item", "itemno", "itemnumber", "itemcode", "itemid", "partnumber", "productcode"],
        "date": ["date", "day", "txndate", "transactiondate", "shipdate", "orderdate", "timestamp"],
        "qty": ["qty", "quantity", "units", "qtysold", "usage", "sold", "qtyshipped"],
    },
    "counts": {
        "sku": ["sku", "item", "itemno", "itemnumber", "itemcode", "itemid", "partnumber", "productcode"],
        "qty": ["qty", "countedqty", "counted", "count", "physicalqty", "quantity", "countqty"],
        "counted_at": ["countedat", "countdate", "counttime", "timestamp", "datetime", "date"],
        "location": ["location", "bin", "countedbin", "binlocation", "loc", "slot"],
        "round": ["round", "countround", "pass", "attempt", "countno"],
        "counter": ["counter", "countedby", "user", "initials", "operator"],
    },
    "movements": {
        "sku": ["sku", "item", "itemno", "itemnumber", "itemcode", "itemid", "partnumber", "productcode"],
        "qty": ["qty", "quantity", "netqty", "change", "delta"],
        "at": ["at", "postedat", "timestamp", "datetime", "time", "date"],
        "kind": ["kind", "type", "movementtype", "txntype", "reason"],
    },
}

REQUIRED = {
    "items": ("sku", "unit_cost", "location"),
    "snapshots": ("sku", "qty"),
    "usage": ("sku", "date", "qty"),
    "counts": ("sku", "qty", "counted_at"),
    "movements": ("sku", "qty", "at"),
}

DEFAULT_NAMES = {
    "items": "items",
    "snapshots": "snapshots",
    "usage": "usage",
    "counts": "counts",
    "movements": "movements",
}


def norm(header: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


def read_table(path: Path) -> tuple[list[str], list[dict[str, object]]]:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(fh, dialect)
        rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return [], []
    header = [h.strip() for h in rows[0]]
    return header, [dict(zip(header, r, strict=False)) for r in rows[1:]]


def _read_xlsx(path: Path) -> tuple[list[str], list[dict[str, object]]]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise InputError(
            f"{path.name}: reading xlsx needs openpyxl (pip install 'cycle-count[xlsx]')"
        ) from exc
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    header_row = next(it, None)
    if header_row is None:
        wb.close()
        return [], []
    header = [str(h).strip() if h is not None else "" for h in header_row]
    rows = []
    for r in it:
        if r is None or all(v is None or str(v).strip() == "" for v in r):
            continue
        rows.append({h: ("" if v is None else v) for h, v in zip(header, r, strict=False)})
    wb.close()
    return header, rows


def map_columns(
    kind: str, header: list[str], explicit: dict[str, str] | None = None, source: str = ""
) -> dict[str, str]:
    """Return canonical field -> header. Explicit TOML mapping wins, then aliases, first match per field."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    by_norm = {norm(h): h for h in reversed(header)}
    for fld, col in (explicit or {}).items():
        if col not in header:
            hit = by_norm.get(norm(col))
            if hit is None:
                raise InputError(f"{source}: mapped column {col!r} for {fld} not found; headers are {header}")
            col = hit
        mapping[fld] = col
        used.add(col)
    for fld, aliases in ALIASES[kind].items():
        if fld in mapping:
            continue
        for alias in aliases:
            col = by_norm.get(alias)
            if col is not None and col not in used:
                mapping[fld] = col
                used.add(col)
                break
    missing = [f for f in REQUIRED[kind] if f not in mapping]
    if missing:
        raise InputError(
            f"{source}: cannot find column(s) {missing} for {kind}; headers are {header}. "
            f"Map them in config under [columns.{kind}]."
        )
    return mapping


def _rows(kind: str, path: Path, explicit: dict[str, str] | None):
    header, rows = read_table(path)
    if not header:
        raise InputError(f"{path.name}: empty file")
    m = map_columns(kind, header, explicit, path.name)
    for i, raw in enumerate(rows, start=2):
        yield i, {f: raw.get(col, "") for f, col in m.items()}


def _err(path: Path, line: int, exc: Exception) -> InputError:
    return InputError(f"{path.name} row {line}: {exc}")


def _sku(v: object) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def load_items(path: Path, explicit=None) -> dict[str, Item]:
    items: dict[str, Item] = {}
    for line, r in _rows("items", path, explicit):
        try:
            sku = _sku(r["sku"])
            if not sku:
                raise InputError("blank SKU")
            if sku in items:
                raise InputError(f"duplicate SKU {sku}")
            cost = to_decimal(r["unit_cost"], "unit_cost")
            if cost < 0:
                raise InputError("negative unit_cost")
            items[sku] = Item(
                sku=sku,
                description=str(r.get("description") or "").strip(),
                unit_cost=cost,
                location=str(r["location"]).strip(),
                uom=str(r.get("uom") or "EA").strip() or "EA",
                category=str(r.get("category") or "Uncategorized").strip() or "Uncategorized",
            )
        except InputError as exc:
            raise _err(path, line, exc) from exc
    return items


def load_snapshots(path: Path, explicit=None, as_of: str | None = None) -> list[Snapshot]:
    out = []
    default = parse_when(as_of, "--as-of") if as_of else None
    for line, r in _rows("snapshots", path, explicit):
        try:
            raw = r.get("as_of")
            when = parse_when(raw, "as_of") if raw not in (None, "") else default
            if when is None:
                raise InputError("no as_of column or value; pass --as-of")
            out.append(Snapshot(_sku(r["sku"]), to_decimal(r["qty"], "qty"), when))
        except InputError as exc:
            raise _err(path, line, exc) from exc
    return out


def load_usage(path: Path, explicit=None) -> list[Usage]:
    out = []
    for line, r in _rows("usage", path, explicit):
        try:
            out.append(Usage(_sku(r["sku"]), parse_date(r["date"]), to_decimal(r["qty"], "qty")))
        except InputError as exc:
            raise _err(path, line, exc) from exc
    return out


def load_counts(path: Path, explicit=None) -> list[CountRow]:
    out = []
    for line, r in _rows("counts", path, explicit):
        try:
            qty = to_decimal(r["qty"], "qty")
            if qty < 0:
                raise InputError("negative counted qty")
            rnd = r.get("round")
            out.append(
                CountRow(
                    sku=_sku(r["sku"]),
                    qty=qty,
                    when=parse_when(r["counted_at"], "counted_at"),
                    location=str(r.get("location") or "").strip(),
                    round=int(to_decimal(rnd, "round")) if rnd not in (None, "") else 1,
                    counter=str(r.get("counter") or "").strip(),
                )
            )
        except InputError as exc:
            raise _err(path, line, exc) from exc
    return out


def load_movements(path: Path, explicit=None) -> list[Movement]:
    out = []
    for line, r in _rows("movements", path, explicit):
        try:
            out.append(
                Movement(
                    _sku(r["sku"]),
                    to_decimal(r["qty"], "qty"),
                    parse_when(r["at"], "at"),
                    str(r.get("kind") or "").strip(),
                )
            )
        except InputError as exc:
            raise _err(path, line, exc) from exc
    return out


def find_file(folder: Path, stem: str) -> Path | None:
    for ext in (".csv", ".xlsx", ".tsv", ".txt"):
        p = folder / f"{stem}{ext}"
        if p.exists():
            return p
    return None


def load_dataset(
    paths: dict[str, Path | None],
    columns: dict[str, dict[str, str]] | None = None,
    as_of: str | None = None,
    need: Iterable[str] = ("items",),
) -> Dataset:
    columns = columns or {}
    for kind in need:
        if paths.get(kind) is None:
            raise InputError(f"missing input: {kind} (pass --{kind} or put {kind}.csv in --data)")
    items = load_items(paths["items"], columns.get("items"))
    ds = Dataset(items=items)
    if paths.get("usage"):
        ds.usage = load_usage(paths["usage"], columns.get("usage"))
    if paths.get("snapshots"):
        ds.snapshots = load_snapshots(paths["snapshots"], columns.get("snapshots"), as_of)
    if paths.get("counts"):
        ds.counts = load_counts(paths["counts"], columns.get("counts"))
    if paths.get("movements"):
        ds.movements = load_movements(paths["movements"], columns.get("movements"))
    ds.sources = {k: Path(p).name for k, p in paths.items() if p}
    return ds
