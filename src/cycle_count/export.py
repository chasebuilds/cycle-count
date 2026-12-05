"""CSV, JSON and xlsx writers. Text cells that a spreadsheet would run as a formula are defused."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .core import When

RISKY = ("=", "+", "-", "@", "\t", "\r", "\n")


def _is_number(text: str) -> bool:
    try:
        Decimal(text)
    except Exception:
        return False
    return True


def guard(value: object) -> object:
    """Prefix a quote to text that starts like a formula, unless it is just a number such as -3."""
    if isinstance(value, str) and value.startswith(RISKY) and not _is_number(value.strip()):
        return "'" + value
    return value


def cell(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, When):
        return value.iso()
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple, set)):
        return ";".join(str(v) for v in value)
    return value


def write_csv(path: Path, rows: list[dict], columns: list[str] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if columns is None:
        columns = []
        for r in rows:
            for k in r:
                if k not in columns:
                    columns.append(k)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for r in rows:
            vals = [cell(r.get(c)) for c in columns]
            w.writerow([guard(v) if isinstance(v, str) else v for v in vals])
    return path


def jsonable(obj: object) -> object:
    if is_dataclass(obj) and not isinstance(obj, type):
        return jsonable(asdict(obj))
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, When):
        return obj.iso()
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    return obj


def write_json(path: Path, obj: object) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(jsonable(obj), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def have_openpyxl() -> bool:
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        return False
    return True


def write_xlsx(path: Path, sheets: list[tuple[str, list[dict], list[str] | None]]) -> Path | None:
    """Write one worksheet per (name, rows, columns). Returns None when openpyxl is missing."""
    if not have_openpyxl():
        return None
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="2A2019")
    for name, rows, columns in sheets:
        ws = wb.create_sheet(name[:31])
        if columns is None:
            columns = []
            for r in rows:
                for k in r:
                    if k not in columns:
                        columns.append(k)
        ws.append(columns)
        for c in ws[1]:
            c.font, c.fill = head_font, head_fill
        for r in rows:
            vals = []
            for col in columns:
                v = cell(r.get(col))
                vals.append(guard(v) if isinstance(v, str) else v)
            ws.append(vals)
        ws.freeze_panes = "A2"
        for i, col in enumerate(columns, start=1):
            width = max([len(str(col))] + [len(str(cell(r.get(col)))) for r in rows[:200]])
            ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 8), 48)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
