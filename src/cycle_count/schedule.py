"""Count calendar: frequency by class, even daily load, walk-order chunks, triggers and capacity.

How a plan is built
1. Working days = the horizon minus non-working weekdays, holidays and closures.
2. Each class with frequency f gets f cycles. A cycle is a contiguous slice of the working
   days; the class's SKUs, in serpentine walk order (rotated by a seeded offset per class),
   are cut into equal contiguous runs, one run per day. So every SKU is counted once per
   cycle, the gap between its counts is about one cycle, and each day's list for a class is
   a short stretch of neighbouring bins.
3. Snapshots add triggered counts: negative on-hand, or stock at or below a low-stock line.
   A trigger lands on the first working day on or after the snapshot, skips SKUs already
   planned within `trigger_merge_days`, and respects a per-SKU cooldown.
4. Days are closed in order against capacity (counters x hours x 60 / minutes per count).
   Triggers go first; excess cycle counts carry to the next day. Anything still waiting
   after the last day is reported as overflow.

Feeding snapshots and closing days are separate calls, so a simulation can run the same
scheduler one day at a time and get exactly the plan `build_schedule` gives.
"""

from __future__ import annotations

import random
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .classify import ClassResult
from .config import Config, working_days
from .core import Item, Snapshot, aisle_of, walk_order


@dataclass
class Entry:
    day: date
    sku: str
    location: str
    abc: str
    kind: str  # "cycle" or "trigger"
    reason: str
    planned: date
    counter: int = 1
    seq: int = 0


@dataclass
class Schedule:
    start: date
    days: list[date]
    capacity: int
    entries: list[Entry] = field(default_factory=list)
    overflow: list[Entry] = field(default_factory=list)
    targets: dict[str, int] = field(default_factory=dict)

    def by_day(self) -> dict[date, list[Entry]]:
        out: dict[date, list[Entry]] = defaultdict(list)
        for e in self.entries:
            out[e.day].append(e)
        return out

    def stats(self, classes: dict[str, ClassResult]) -> dict:
        per_sku: dict[str, int] = defaultdict(int)
        for e in self.entries:
            if e.kind == "cycle":
                per_sku[e.sku] += 1
        cover: dict[str, dict[str, object]] = {}
        for cls in "ABC":
            skus = [s for s, r in classes.items() if r.abc == cls]
            met = sum(1 for s in skus if per_sku[s] >= self.targets.get(s, 0))
            cover[cls] = {
                "skus": len(skus),
                "target_per_sku": self.targets.get(skus[0], 0) if skus else 0,
                "met": met,
                "coverage": round(met / len(skus), 4) if skus else 1.0,
                "scheduled": sum(per_sku[s] for s in skus),
            }
        loads = [0] * len(self.days)
        aisles: list[set[str]] = [set() for _ in self.days]
        idx = {d: i for i, d in enumerate(self.days)}
        for e in self.entries:
            loads[idx[e.day]] += 1
            aisles[idx[e.day]].add(aisle_of(e.location))
        busy = [n for n in loads if n]
        return {
            "working_days": len(self.days),
            "capacity_per_day": self.capacity,
            "entries": len(self.entries),
            "cycle_entries": sum(1 for e in self.entries if e.kind == "cycle"),
            "trigger_entries": sum(1 for e in self.entries if e.kind == "trigger"),
            "overflow": len(self.overflow),
            "load_mean": round(statistics.fmean(loads), 2) if loads else 0,
            "load_max": max(loads, default=0),
            "load_min": min(loads, default=0),
            "load_stdev": round(statistics.pstdev(loads), 2) if loads else 0,
            "aisles_per_day": round(
                statistics.fmean(len(a) for a, n in zip(aisles, loads, strict=True) if n), 2
            )
            if busy
            else 0,
            "coverage": cover,
            "daily": [{"day": d.isoformat(), "load": n} for d, n in zip(self.days, loads, strict=True)],
        }


@dataclass(order=True)
class _Pending:
    priority: int
    origin: int
    order: int
    sku: str = field(compare=False)
    kind: str = field(compare=False)
    reason: str = field(compare=False)


class Scheduler:
    def __init__(
        self,
        items: dict[str, Item],
        classes: dict[str, ClassResult],
        cfg: Config,
        start: date,
        daily_usage: dict[str, Decimal] | None = None,
    ):
        self.items, self.classes, self.cfg, self.start = items, classes, cfg, start
        self.days = working_days(cfg, start)
        self.n = len(self.days)
        self.daily_usage = daily_usage or {}
        self.order = walk_order([it.location for it in items.values()])
        self.capacity = cfg.capacity()
        self.demand: list[list[_Pending]] = [[] for _ in range(self.n)]
        self.planned: dict[str, set[int]] = defaultdict(set)
        self.last_trigger: dict[str, date] = {}
        self.carry: list[_Pending] = []
        self.closed = 0
        self.schedule = Schedule(start=start, days=self.days, capacity=self.capacity)
        self._plan_cycles()

    def _key(self, sku: str) -> tuple[int, str]:
        return (self.order.get(self.items[sku].location, 0), sku)

    def _plan_cycles(self) -> None:
        rng = random.Random(self.cfg.seed)
        for cls in "ABC":
            skus = sorted((s for s in self.items if self.classes[s].abc == cls), key=self._key)
            f = min(self.cfg.frequency.get(cls, 0), self.n)
            for s in skus:
                self.schedule.targets[s] = f
            if not skus or f <= 0:
                continue
            rot = rng.randrange(len(skus))
            skus = skus[rot:] + skus[:rot]
            m = len(skus)
            for k in range(f):
                d0, d1 = k * self.n // f, (k + 1) * self.n // f
                # Equal contiguous runs: day j of the cycle gets skus[j*m//L : (j+1)*m//L].
                length = d1 - d0
                for j in range(length):
                    for s in skus[j * m // length : (j + 1) * m // length]:
                        i = d0 + j
                        reason = f"cycle {cls} {k + 1}/{f}"
                        self.demand[i].append(_Pending(1, i, self._key(s)[0], s, "cycle", reason))
                        self.planned[s].add(i)

    def day_index(self, d: date) -> int | None:
        """First working-day index on or after d, or None past the horizon."""
        lo, hi = 0, self.n
        while lo < hi:
            mid = (lo + hi) // 2
            if self.days[mid] < d:
                lo = mid + 1
            else:
                hi = mid
        return lo if lo < self.n else None

    def low_line(self, sku: str) -> Decimal:
        return max(self.cfg.low_stock_qty, self.daily_usage.get(sku, Decimal(0)) * self.cfg.low_stock_days)

    def trigger_reason(self, snap: Snapshot) -> str | None:
        if self.cfg.trigger_negative and snap.qty < 0:
            return "trigger: negative on-hand"
        if self.cfg.trigger_low_stock and snap.qty >= 0:
            line = self.low_line(snap.sku)
            if line > 0 and snap.qty <= line:
                return "trigger: low stock"
        return None

    def feed(self, snapshots: list[Snapshot]) -> None:
        """Add triggers from snapshots. Feed in date order; days already closed are not touched."""
        for snap in sorted(snapshots, key=lambda s: (s.when, s.sku)):
            if snap.sku not in self.items or snap.when.day < self.start - timedelta(days=7):
                continue
            reason = self.trigger_reason(snap)
            if reason is None:
                continue
            i = self.day_index(max(snap.when.day, self.start))
            if i is None:
                continue
            i = max(i, self.closed)
            if i >= self.n:
                continue
            last = self.last_trigger.get(snap.sku)
            if last is not None and (self.days[i] - last).days < self.cfg.trigger_cooldown_days:
                continue
            window = range(i, min(self.n, i + self.cfg.trigger_merge_days + 1))
            if any(j in self.planned[snap.sku] for j in window):
                continue
            self.demand[i].append(_Pending(0, i, self._key(snap.sku)[0], snap.sku, "trigger", reason))
            self.planned[snap.sku].add(i)
            self.last_trigger[snap.sku] = self.days[i]

    def close_day(self) -> list[Entry]:
        """Fix the plan for the next open working day and return its entries in walk order."""
        i = self.closed
        if i >= self.n:
            return []
        seen: dict[str, _Pending] = {}
        for p in sorted(self.carry + self.demand[i]):
            if p.sku in seen:
                kept = seen[p.sku]
                if p.kind == "cycle" and kept.kind == "trigger":
                    # one count serves both; keep the cycle credit so coverage stays honest
                    seen[p.sku] = _Pending(
                        kept.priority, p.origin, kept.order, p.sku, "cycle", p.reason + " + " + kept.reason
                    )
                continue
            seen[p.sku] = p
        queue = sorted(seen.values())
        take, self.carry = queue[: self.capacity], queue[self.capacity :]
        take.sort(key=lambda p: (p.order, p.sku))
        day = self.days[i]
        counters = self.cfg.counters
        out = []
        for pos, p in enumerate(take):
            counter = pos * counters // len(take) + 1
            reason = (
                p.reason if p.origin == i else f"{p.reason} (carried from {self.days[p.origin].isoformat()})"
            )
            it = self.items[p.sku]
            out.append(
                Entry(
                    day,
                    p.sku,
                    it.location,
                    self.classes[p.sku].abc,
                    p.kind,
                    reason,
                    self.days[p.origin],
                    counter,
                )
            )
        per_counter: dict[int, int] = defaultdict(int)
        for e in out:
            per_counter[e.counter] += 1
            e.seq = per_counter[e.counter]
        self.schedule.entries.extend(out)
        self.closed += 1
        return out

    def finish(self) -> Schedule:
        while self.closed < self.n:
            self.close_day()
        for p in self.carry:
            it = self.items[p.sku]
            self.schedule.overflow.append(
                Entry(
                    self.days[-1],
                    p.sku,
                    it.location,
                    self.classes[p.sku].abc,
                    p.kind,
                    p.reason + " (no capacity left)",
                    self.days[p.origin],
                )
            )
        self.carry = []
        return self.schedule


def build_schedule(
    items: dict[str, Item],
    classes: dict[str, ClassResult],
    cfg: Config,
    start: date,
    snapshots: list[Snapshot] | None = None,
    daily_usage: dict[str, Decimal] | None = None,
) -> Schedule:
    sch = Scheduler(items, classes, cfg, start, daily_usage)
    by_date: dict[date, list[Snapshot]] = defaultdict(list)
    for s in snapshots or []:
        by_date[s.when.day].append(s)
    pending = sorted(by_date)
    p = 0
    for d in sch.days:
        while p < len(pending) and pending[p] <= d:
            sch.feed(by_date[pending[p]])
            p += 1
        sch.close_day()
    return sch.finish()
