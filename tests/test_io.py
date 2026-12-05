import csv
import json
from datetime import date
from decimal import Decimal as D

import pytest

from cycle_count.config import load_config
from cycle_count.core import InputError, parse_when, to_decimal
from cycle_count.export import guard, write_csv, write_json
from cycle_count.readers import load_counts, load_items, load_snapshots, map_columns


def _write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return path


def test_auto_detect_headers(tmp_path):
    p = _write(
        tmp_path / "items.csv",
        [
            ["Item No", "Desc", "Avg Cost", "Bin", "U/M", "Dept"],
            ["X-1", "Bolt", "$1,234.50", "01-02-1", "EA", "Hardware"],
        ],
    )
    items = load_items(p)
    assert items["X-1"].unit_cost == D("1234.50")
    assert items["X-1"].uom == "EA" and items["X-1"].category == "Hardware"


def test_toml_mapping_wins(tmp_path):
    cfgp = tmp_path / "c.toml"
    cfgp.write_text(
        '[columns.items]\nsku = "Artikel"\nunit_cost = "Preis"\nlocation = "Platz"\n', encoding="utf-8"
    )
    cfg = load_config(cfgp)
    p = _write(tmp_path / "items.csv", [["Artikel", "Preis", "Platz"], ["A9", "2.5", "03-01-1"]])
    assert load_items(p, cfg.columns["items"])["A9"].location == "03-01-1"
    with pytest.raises(InputError, match="not found"):
        map_columns("items", ["a", "b"], {"sku": "Nope"}, "x.csv")


def test_missing_column_and_bad_row_messages(tmp_path):
    p = _write(tmp_path / "items.csv", [["sku", "cost"], ["A", "1"]])
    with pytest.raises(InputError, match="location"):
        load_items(p)
    p = _write(tmp_path / "items2.csv", [["sku", "cost", "bin"], ["A", "1", "x"], ["B", "abc", "y"]])
    with pytest.raises(InputError, match="row 3"):
        load_items(p)
    p = _write(tmp_path / "dup.csv", [["sku", "cost", "bin"], ["A", "1", "x"], ["A", "1", "y"]])
    with pytest.raises(InputError, match="duplicate"):
        load_items(p)


def test_snapshots_need_as_of_and_counts_parse(tmp_path):
    p = _write(tmp_path / "s.csv", [["sku", "on hand"], ["A", "4"]])
    with pytest.raises(InputError, match="as-of"):
        load_snapshots(p)
    assert load_snapshots(p, as_of="2026-01-05T06:00")[0].when.has_time
    p = _write(
        tmp_path / "c.csv", [["sku", "counted qty", "count date", "bin"], ["A", "7", "01/05/2026", "01-01-1"]]
    )
    c = load_counts(p)[0]
    assert c.when.day == date(2026, 1, 5) and not c.when.has_time and c.round == 1


def test_number_and_date_parsing():
    assert to_decimal("(4)") == D(-4)
    assert to_decimal(2.5) == D("2.5")
    with pytest.raises(InputError):
        to_decimal("nan")
    assert parse_when("2026-01-05T07:30:00Z").has_time
    assert parse_when("2026-01-05 07:30").dt.hour == 7
    with pytest.raises(InputError):
        parse_when("yesterday")


def test_xlsx_roundtrip(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["SKU", "Description", "Unit Cost", "Location"])
    ws.append([1001, "Hinge", 3.1, "02-01-2"])
    p = tmp_path / "items.xlsx"
    wb.save(p)
    items = load_items(p)
    assert items["1001"].unit_cost == D("3.1")


def test_formula_guard():
    assert guard("=SUM(A1:A9)") == "'=SUM(A1:A9)"
    assert guard("@cmd") == "'@cmd"
    assert guard("+1 555 0100") == "'+1 555 0100"
    assert guard("-3") == "-3"
    assert guard("plain") == "plain"
    assert guard(5) == 5


def test_csv_and_json_writers(tmp_path):
    p = write_csv(tmp_path / "o.csv", [{"a": "=HYPERLINK(1)", "b": D("-2.50"), "c": True}])
    rows = list(csv.reader(p.open(encoding="utf-8")))
    assert rows[1] == ["'=HYPERLINK(1)", "-2.50", "yes"]
    j = write_json(tmp_path / "o.json", {"v": D("1.10"), "d": date(2026, 1, 1)})
    assert json.loads(j.read_text(encoding="utf-8")) == {"v": "1.10", "d": "2026-01-01"}


def test_config_validation(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text("[classification]\na_cut = 0.9\nb_cut = 0.8\n", encoding="utf-8")
    with pytest.raises(InputError):
        load_config(p)
    p.write_text(
        '[schedule]\nholidays = ["2026-12-25"]\nclosures = [["2026-08-03", "2026-08-01"]]\n', encoding="utf-8"
    )
    c = load_config(p)
    assert not c.is_working(date(2026, 12, 25)) and not c.is_working(date(2026, 8, 2))
