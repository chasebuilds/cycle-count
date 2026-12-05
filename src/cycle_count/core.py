"""Shared record types and small parsing helpers.

Money and quantities are Decimal end to end. Floats only appear inside
statistics (coefficient of variation) and in chart coordinates.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
ZERO = Decimal("0")


class InputError(ValueError):
    """Raised for bad input data, with the file name and row when known."""


def money(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(CENT, ROUND_HALF_UP)


def to_decimal(raw: object, what: str = "number") -> Decimal:
    """Parse '1,234.50', '$3.20', '(4)' or a float from a spreadsheet into Decimal."""
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, bool):
        raise InputError(f"{what}: expected a number, got {raw!r}")
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, float):
        if math.isnan(raw) or math.isinf(raw):
            raise InputError(f"{what}: not a finite number")
        return Decimal(repr(raw))
    text = str(raw or "").strip().replace(",", "").replace("$", "").replace(" ", "")
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    if not text:
        raise InputError(f"{what}: empty value")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise InputError(f"{what}: not a number: {raw!r}") from exc
    if not value.is_finite():
        raise InputError(f"{what}: not a finite number")
    return -value if negative else value


def fmt_qty(q: Decimal) -> str:
    """Drop trailing zeros so 12.000 prints as 12 but 2.5 stays 2.5."""
    if q == q.to_integral_value():
        return str(q.quantize(Decimal(1)))
    return format(q.normalize(), "f")


@dataclass(frozen=True, order=True)
class When:
    """A timestamp that remembers whether the source gave a time of day."""

    dt: datetime
    has_time: bool = True

    @property
    def day(self) -> date:
        return self.dt.date()

    def iso(self) -> str:
        return self.dt.isoformat(timespec="minutes") if self.has_time else self.dt.date().isoformat()


_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d.%m.%Y", "%Y/%m/%d")
_DT_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
)


def parse_when(raw: object, what: str = "timestamp") -> When:
    if isinstance(raw, When):
        return raw
    if isinstance(raw, datetime):
        has_time = raw.time() != time(0, 0)
        return When(raw.replace(tzinfo=None), has_time)
    if isinstance(raw, date):
        return When(datetime.combine(raw, time(0, 0)), False)
    text = str(raw or "").strip()
    if not text:
        raise InputError(f"{what}: empty value")
    text = re.sub(r"(Z|[+-]\d\d:?\d\d)$", "", text)
    text = re.sub(r"\.\d+$", "", text)
    for fmt in _DT_FORMATS:
        try:
            return When(datetime.strptime(text, fmt), True)
        except ValueError:
            pass
    for fmt in _DATE_FORMATS:
        try:
            return When(datetime.strptime(text, fmt), False)
        except ValueError:
            pass
    raise InputError(f"{what}: cannot read date {raw!r} (use YYYY-MM-DD or YYYY-MM-DDTHH:MM)")


def parse_date(raw: object, what: str = "date") -> date:
    return parse_when(raw, what).day


@dataclass(frozen=True)
class Item:
    sku: str
    description: str
    unit_cost: Decimal
    location: str
    uom: str = "EA"
    category: str = "Uncategorized"


@dataclass(frozen=True)
class Snapshot:
    sku: str
    qty: Decimal
    when: When


@dataclass(frozen=True)
class Usage:
    sku: str
    day: date
    qty: Decimal


@dataclass(frozen=True)
class CountRow:
    sku: str
    qty: Decimal
    when: When
    location: str = ""
    round: int = 1
    counter: str = ""


@dataclass(frozen=True)
class Movement:
    sku: str
    qty: Decimal
    when: When
    kind: str = ""


@dataclass
class Dataset:
    items: dict[str, Item]
    usage: list[Usage] = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)
    counts: list[CountRow] = field(default_factory=list)
    movements: list[Movement] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------- locations

_TOKEN = re.compile(r"[A-Za-z]+|\d+")


def loc_tokens(location: str) -> list[str]:
    return _TOKEN.findall(location or "")


def _tok_key(tok: str) -> tuple[int, int, str]:
    return (0, int(tok), "") if tok.isdigit() else (1, 0, tok.upper())


def aisle_of(location: str) -> str:
    toks = loc_tokens(location)
    return toks[0].upper() if toks else "?"


def bay_of(location: str) -> str:
    toks = loc_tokens(location)
    return toks[1].upper() if len(toks) > 1 else "-"


def walk_order(locations: list[str] | set[str]) -> dict[str, int]:
    """Serpentine pick-path order: aisles ascending, bays up one aisle and down the next.

    Locations are split into letter and number runs, so '03-07-2', 'A3-7-2' and
    'Aisle 3 Bay 7 Level 2' all sort the same way. Unparseable locations go last.
    """
    unique = sorted(set(locations))
    aisles = sorted({aisle_of(loc) for loc in unique}, key=_tok_key)
    rank = {a: i for i, a in enumerate(aisles)}

    def key(loc: str):
        toks = loc_tokens(loc)
        if not toks:
            return (1, 0, (), (), loc)
        a = rank[toks[0].upper()]
        bay = _tok_key(toks[1]) if len(toks) > 1 else (0, 0, "")
        if a % 2 == 1:  # walk back down odd aisles
            bay = (-bay[0], -bay[1], "".join(chr(0x10FFFF - ord(c)) for c in bay[2]))
        rest = tuple(_tok_key(t) for t in toks[2:])
        return (0, a, bay, rest, loc)

    return {loc: i for i, loc in enumerate(sorted(unique, key=key))}


def daterange(start: date, days: int):
    for i in range(days):
        yield start + timedelta(days=i)
