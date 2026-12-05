"""ABC by annual usage value (or pick count), XYZ by demand variability, and the combined matrix."""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .config import Config
from .core import ZERO, Item, Usage, money


@dataclass
class ClassResult:
    sku: str
    abc: str
    xyz: str
    annual_qty: Decimal
    annual_value: Decimal
    annual_picks: Decimal
    metric: Decimal
    rank: int
    share: Decimal
    cum_share: Decimal
    cv: float | None
    periods: int
    explain_abc: str
    explain_xyz: str

    @property
    def cell(self) -> str:
        return self.abc + self.xyz


def _period_key(d: date, period: str) -> tuple[int, int]:
    if period == "week":
        iso = d.isocalendar()
        return (iso[0], iso[1])
    return (d.year, d.month)


def period_keys(first: date, last: date, period: str) -> list[tuple[int, int]]:
    keys: list[tuple[int, int]] = []
    d = first
    step = timedelta(days=1)
    while d <= last:
        k = _period_key(d, period)
        if not keys or keys[-1] != k:
            keys.append(k)
        d += step
    return keys


def coefficient_of_variation(series: list[Decimal] | list[float]) -> float | None:
    """Population CV of per-period demand. None when mean demand is zero (no demand to vary)."""
    if not series:
        return None
    vals = [float(v) for v in series]
    mean = sum(vals) / len(vals)
    if mean == 0:
        return None
    return statistics.pstdev(vals) / mean


def xyz_of(cv: float | None, cfg: Config) -> str:
    if cv is None:
        return "Z"
    if cv <= cfg.x_cv:
        return "X"
    if cv <= cfg.y_cv:
        return "Y"
    return "Z"


def abc_rank(
    metric: dict[str, Decimal], a_cut: Decimal, b_cut: Decimal
) -> dict[str, tuple[str, int, Decimal, Decimal]]:
    """Return sku -> (class, rank, share, cumulative share after the item).

    Items are ranked by metric, ties broken by SKU for determinism. A tie group always
    shares one class: the class is set by the cumulative share *before* the group, so
    the item that crosses a cut point still lands in the higher class. Zero-metric
    items are always C.
    """
    ranked = sorted(metric, key=lambda s: (-metric[s], s))
    total = sum(metric.values(), ZERO)
    out: dict[str, tuple[str, int, Decimal, Decimal]] = {}
    cum = ZERO
    i = 0
    while i < len(ranked):
        j = i
        while j < len(ranked) and metric[ranked[j]] == metric[ranked[i]]:
            j += 1
        value = metric[ranked[i]]
        before = cum / total if total else Decimal(1)
        if value <= 0:
            cls = "C"
        elif before < a_cut:
            cls = "A"
        elif before < b_cut:
            cls = "B"
        else:
            cls = "C"
        for k in range(i, j):
            sku = ranked[k]
            cum += metric[sku]
            share = metric[sku] / total if total else ZERO
            out[sku] = (cls, k + 1, share, cum / total if total else ZERO)
        i = j
    return out


def classify(items: dict[str, Item], usage: list[Usage], cfg: Config) -> dict[str, ClassResult]:
    qty: dict[str, Decimal] = defaultdict(lambda: ZERO)
    picks: dict[str, int] = defaultdict(int)
    buckets: dict[str, dict[tuple[int, int], Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    known = [u for u in usage if u.sku in items]
    for u in known:
        qty[u.sku] += u.qty
        if u.qty != 0:
            picks[u.sku] += 1
        buckets[u.sku][_period_key(u.day, cfg.period)] += u.qty
    if known:
        first, last = min(u.day for u in known), max(u.day for u in known)
        span = (last - first).days + 1
        keys = period_keys(first, last, cfg.period)
    else:
        span, keys = 365, []
    factor = Decimal(365) / Decimal(span)

    annual_qty = {s: qty[s] * factor for s in items}
    annual_value = {s: money(annual_qty[s] * items[s].unit_cost) for s in items}
    annual_picks = {s: (Decimal(picks[s]) * factor).quantize(Decimal("0.1")) for s in items}
    metric = annual_value if cfg.basis == "value" else annual_picks
    ranks = abc_rank(metric, cfg.a_cut, cfg.b_cut)
    n = len(items)
    unit = "usage value" if cfg.basis == "value" else "picks"

    out: dict[str, ClassResult] = {}
    for sku in items:
        cls, rank, share, cum = ranks[sku]
        series = [buckets[sku].get(k, ZERO) for k in keys]
        cv = coefficient_of_variation(series)
        xyz = xyz_of(cv, cfg)
        shown = f"${metric[sku]:,.2f}" if cfg.basis == "value" else f"{metric[sku]} picks"
        if metric[sku] <= 0:
            why_abc = f"No usage in the history, so C (rank {rank} of {n})."
        else:
            band = {
                "A": f"starts inside the top {cfg.a_cut:.0%}",
                "B": f"starts between {cfg.a_cut:.0%} and {cfg.b_cut:.0%}",
                "C": f"starts past {cfg.b_cut:.0%}",
            }[cls]
            why_abc = (
                f"Annual {unit} {shown}, rank {rank} of {n}, {share:.1%} of total; "
                f"cumulative {cum:.1%}. Its tie group {band} of cumulative {unit}, so {cls}."
            )
        if cv is None:
            why_xyz = f"No demand in {len(keys)} {cfg.period}s, so variability is undefined: Z."
        else:
            mean = sum(float(v) for v in series) / len(series)
            limit = f"<= {cfg.x_cv}" if xyz == "X" else f"<= {cfg.y_cv}" if xyz == "Y" else f"> {cfg.y_cv}"
            why_xyz = f"Mean {mean:.1f} per {cfg.period} over {len(series)} {cfg.period}s, CV {cv:.2f} {limit}, so {xyz}."
            if len(series) == 1:
                why_xyz += " Only one period of history, so CV is 0 by construction."
        out[sku] = ClassResult(
            sku=sku,
            abc=cls,
            xyz=xyz,
            annual_qty=annual_qty[sku].quantize(Decimal("0.01")),
            annual_value=annual_value[sku],
            annual_picks=annual_picks[sku],
            metric=metric[sku],
            rank=rank,
            share=share,
            cum_share=cum,
            cv=cv,
            periods=len(keys),
            explain_abc=why_abc,
            explain_xyz=why_xyz,
        )
    return out


def matrix(classes: dict[str, ClassResult]) -> dict[str, dict[str, object]]:
    cells: dict[str, dict[str, object]] = {}
    for a in "ABC":
        for x in "XYZ":
            cells[a + x] = {"skus": 0, "annual_value": ZERO}
    for r in classes.values():
        cell = cells[r.cell]
        cell["skus"] = int(cell["skus"]) + 1  # type: ignore[call-overload]
        cell["annual_value"] = cell["annual_value"] + r.annual_value  # type: ignore[operator]
    return cells


def avg_daily_usage(items: dict[str, Item], usage: list[Usage]) -> dict[str, Decimal]:
    known = [u for u in usage if u.sku in items]
    if not known:
        return {s: ZERO for s in items}
    span = (max(u.day for u in known) - min(u.day for u in known)).days + 1
    tot: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for u in known:
        tot[u.sku] += u.qty
    return {s: tot[s] / span for s in items}
