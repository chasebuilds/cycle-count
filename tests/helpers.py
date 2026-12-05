from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal

from cycle_count.classify import ClassResult
from cycle_count.config import Config
from cycle_count.core import CountRow, Item, Movement, Snapshot, When

D = Decimal


def item(sku: str, cost: str = "10", loc: str = "01-01-1", cat: str = "Hardware") -> Item:
    return Item(sku, f"Test part {sku}", D(cost), loc, "EA", cat)


def fake_class(sku: str, abc: str, xyz: str = "X") -> ClassResult:
    return ClassResult(sku, abc, xyz, D(0), D(0), D(0), D(0), 1, D(0), D(0), 0.0, 1, "", "")


def classes_for(items: dict[str, Item], mapping: dict[str, str]) -> dict[str, ClassResult]:
    return {s: fake_class(s, mapping.get(s, "C")) for s in items}


def at(d: date, hh: int = 9, mm: int = 0) -> When:
    return When(datetime.combine(d, time(hh, mm)), True)


def snap(sku: str, qty: int | str, d: date, hh: int = 6) -> Snapshot:
    return Snapshot(sku, D(qty), at(d, hh))


def count(
    sku: str, qty: int | str, d: date, hh: int = 9, mm: int = 0, loc: str = "01-01-1", rnd: int = 1
) -> CountRow:
    return CountRow(sku, D(qty), at(d, hh, mm), loc, rnd, "C1")


def move(sku: str, qty: int, w: When, kind: str = "receipt") -> Movement:
    return Movement(sku, D(qty), w, kind)


def cfg(**kw) -> Config:
    c = Config()
    for k, v in kw.items():
        setattr(c, k, v)
    return c
