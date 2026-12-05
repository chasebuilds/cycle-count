from datetime import date

import pytest

from cycle_count.schedule import Entry
from cycle_count.sheets import render_html, select_days, sheet_rows, write_sheets
from cycle_count.variance import Ledger
from helpers import item, snap

DAY = date(2026, 1, 6)


def _entries():
    items = {
        "S1": item("S1", loc="01-01-1"),
        "S2": item("S2", loc="01-02-1"),
        "S3": item("S3", loc="02-01-1"),
    }
    entries = [
        Entry(DAY, "S2", "01-02-1", "A", "cycle", "cycle A 1/12", DAY, 1, 2),
        Entry(DAY, "S1", "01-01-1", "A", "cycle", "cycle A 1/12", DAY, 1, 1),
        Entry(date(2026, 1, 7), "S3", "02-01-1", "C", "trigger", "trigger: negative on-hand", DAY, 1, 1),
    ]
    return items, entries, Ledger([snap("S1", 4321, DAY), snap("S2", 8765, DAY)], [])


def test_blind_sheet_hides_system_quantity(tmp_path):
    items, entries, ledger = _entries()
    rows = sheet_rows(entries, items, ledger, blind=True)
    assert all(r["system_qty"] == "" for r in rows)
    html = render_html(rows, blind=True)
    assert "4321" not in html and "8765" not in html and ">System<" not in html and "BLIND" in html
    files = write_sheets(tmp_path, rows, blind=True)
    assert files[0].name == "count_sheets.html"


def test_open_sheet_shows_system_and_walk_order():
    items, entries, ledger = _entries()
    rows = sheet_rows(select_days(entries, DAY, None), items, ledger, blind=False)
    assert [r["sku"] for r in rows] == ["S1", "S2"]
    assert rows[0]["system_qty"] == "4321"
    html = render_html(rows, blind=False)
    assert "4321" in html and ">System<" in html and "BLIND" not in html


def test_select_days_defaults_to_first_day_and_range():
    _, entries, _ = _entries()
    assert {e.day for e in select_days(entries, None, None)} == {DAY}
    assert len(select_days(entries, DAY, date(2026, 1, 7))) == 3
    assert select_days([], None, None) == []


def test_xlsx_sheet_omits_system_column_when_blind(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    items, entries, ledger = _entries()
    files = write_sheets(tmp_path, sheet_rows(entries, items, ledger, blind=True), blind=True)
    wb = openpyxl.load_workbook(files[1])
    header = [c.value for c in wb.worksheets[0][1]]
    assert "system_qty" not in header and "counted_qty" in header
    wb.close()
