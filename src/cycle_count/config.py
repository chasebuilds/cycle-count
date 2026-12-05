"""Settings, with defaults that suit a small store. Override any of them in a TOML file."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .core import InputError, parse_date, to_decimal

CLASSES = ("A", "B", "C")


@dataclass
class Tolerance:
    """A count is accurate when |variance| is within pct of the record AND within value dollars.

    mode = "either" relaxes that to pct OR value.
    """

    pct: Decimal
    value: Decimal


@dataclass
class Config:
    # classification
    basis: str = "value"  # "value" (annual usage value) or "picks" (order lines)
    a_cut: Decimal = Decimal("0.80")
    b_cut: Decimal = Decimal("0.95")
    x_cv: float = 0.5
    y_cv: float = 1.0
    period: str = "month"  # demand bucket for XYZ: "month" or "week"
    # schedule
    start: date | None = None
    days: int = 365
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)
    holidays: tuple[date, ...] = ()
    closures: tuple[tuple[date, date], ...] = ()
    counters: int = 1
    hours_per_day: Decimal = Decimal("1.0")
    minutes_per_count: Decimal = Decimal("1.5")
    seed: int = 7
    frequency: dict[str, int] = field(default_factory=lambda: {"A": 12, "B": 4, "C": 1})
    trigger_negative: bool = True
    trigger_low_stock: bool = True
    low_stock_qty: Decimal = Decimal("0")
    low_stock_days: Decimal = Decimal("2")
    trigger_cooldown_days: int = 14
    trigger_merge_days: int = 3
    # variance
    tolerance: dict[str, Tolerance] = field(
        default_factory=lambda: {
            "A": Tolerance(Decimal("0.01"), Decimal("25")),
            "B": Tolerance(Decimal("0.02"), Decimal("50")),
            "C": Tolerance(Decimal("0.05"), Decimal("100")),
        }
    )
    tolerance_mode: str = "both"
    recount: bool = True
    use_movements: bool = True
    adjust_within_tolerance: bool = True
    approval_limit: Decimal = Decimal("250")
    recurring_min: int = 2
    completion_window_days: int = 3
    trend_period: str = "week"
    # input column overrides: kind -> canonical field -> header in the file
    columns: dict[str, dict[str, str]] = field(default_factory=dict)

    def capacity(self) -> int:
        return int(self.counters * self.hours_per_day * 60 // self.minutes_per_count)

    def is_working(self, d: date) -> bool:
        if d.weekday() not in self.weekdays or d in self.holidays:
            return False
        return not any(a <= d <= b for a, b in self.closures)


def _dec(v: object, what: str) -> Decimal:
    return to_decimal(v, what)


def load_config(path: Path | None = None, overrides: dict | None = None) -> Config:
    cfg = Config()
    data: dict = {}
    if path is not None:
        try:
            data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise InputError(f"{Path(path).name}: bad TOML: {exc}") from exc
    if overrides:
        data = {**data, **overrides}
    return apply(cfg, data)


def apply(cfg: Config, data: dict) -> Config:
    c = data.get("classification", {})
    if "basis" in c:
        if c["basis"] not in ("value", "picks"):
            raise InputError("classification.basis must be 'value' or 'picks'")
        cfg.basis = c["basis"]
    for key in ("a_cut", "b_cut"):
        if key in c:
            setattr(cfg, key, _dec(c[key], f"classification.{key}"))
    for key in ("x_cv", "y_cv"):
        if key in c:
            setattr(cfg, key, float(c[key]))
    if "period" in c:
        if c["period"] not in ("month", "week"):
            raise InputError("classification.period must be 'month' or 'week'")
        cfg.period = c["period"]
    if not (Decimal(0) <= cfg.a_cut <= cfg.b_cut <= Decimal(1)):
        raise InputError("need 0 <= a_cut <= b_cut <= 1")
    if cfg.x_cv > cfg.y_cv:
        raise InputError("need x_cv <= y_cv")

    s = data.get("schedule", {})
    if "start" in s:
        cfg.start = parse_date(s["start"], "schedule.start")
    for key in ("days", "counters", "seed", "trigger_cooldown_days", "trigger_merge_days"):
        if key in s:
            setattr(cfg, key, int(s[key]))
    for key in ("hours_per_day", "minutes_per_count", "low_stock_qty", "low_stock_days"):
        if key in s:
            setattr(cfg, key, _dec(s[key], f"schedule.{key}"))
    for key in ("trigger_negative", "trigger_low_stock"):
        if key in s:
            setattr(cfg, key, bool(s[key]))
    if "weekdays" in s:
        cfg.weekdays = tuple(sorted({int(d) for d in s["weekdays"]}))
        if not cfg.weekdays or any(d < 0 or d > 6 for d in cfg.weekdays):
            raise InputError("schedule.weekdays: list of 0 (Mon) to 6 (Sun)")
    if "holidays" in s:
        cfg.holidays = tuple(parse_date(d, "schedule.holidays") for d in s["holidays"])
    if "closures" in s:
        spans = []
        for pair in s["closures"]:
            a, b = parse_date(pair[0], "closure"), parse_date(pair[-1], "closure")
            spans.append((min(a, b), max(a, b)))
        cfg.closures = tuple(spans)
    if "frequency" in s:
        for k, v in s["frequency"].items():
            if k.upper() not in CLASSES or int(v) < 0:
                raise InputError(f"schedule.frequency.{k}: class A/B/C with a count >= 0")
            cfg.frequency[k.upper()] = int(v)
    if cfg.days < 1 or cfg.counters < 1 or cfg.minutes_per_count <= 0 or cfg.hours_per_day <= 0:
        raise InputError("schedule: days, counters, hours_per_day and minutes_per_count must be positive")

    t = data.get("tolerance", {})
    if "mode" in t:
        if t["mode"] not in ("both", "either"):
            raise InputError("tolerance.mode must be 'both' or 'either'")
        cfg.tolerance_mode = t["mode"]
    for k in CLASSES:
        if k in t:
            cur = cfg.tolerance[k]
            cfg.tolerance[k] = Tolerance(
                _dec(t[k].get("pct", cur.pct), f"tolerance.{k}.pct"),
                _dec(t[k].get("value", cur.value), f"tolerance.{k}.value"),
            )

    v = data.get("variance", {})
    for key in ("recount", "use_movements", "adjust_within_tolerance"):
        if key in v:
            setattr(cfg, key, bool(v[key]))
    if "approval_limit" in v:
        cfg.approval_limit = _dec(v["approval_limit"], "variance.approval_limit")
    for key in ("recurring_min", "completion_window_days"):
        if key in v:
            setattr(cfg, key, int(v[key]))
    if "trend_period" in v:
        if v["trend_period"] not in ("week", "month"):
            raise InputError("variance.trend_period must be 'week' or 'month'")
        cfg.trend_period = v["trend_period"]

    for kind, mapping in data.get("columns", {}).items():
        cfg.columns[kind] = {str(k): str(val) for k, val in mapping.items()}
    return cfg


def working_days(cfg: Config, start: date) -> list[date]:
    return [d for d in (start + timedelta(days=i) for i in range(cfg.days)) if cfg.is_working(d)]
