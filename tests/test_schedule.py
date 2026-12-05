import statistics
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D
from itertools import pairwise

from cycle_count.config import working_days
from cycle_count.core import walk_order
from cycle_count.schedule import build_schedule
from helpers import cfg, classes_for, item, snap

START = date(2026, 1, 5)  # a Monday


def store(n_a=24, n_b=36, n_c=60):
    items, mapping = {}, {}
    k = 0
    for cls, n in (("A", n_a), ("B", n_b), ("C", n_c)):
        for _ in range(n):
            sku = f"S{k:03d}"
            items[sku] = item(sku, loc=f"{k // 30 + 1:02d}-{(k // 3) % 10 + 1:02d}-{k % 3 + 1}")
            mapping[sku] = cls
            k += 1
    return items, classes_for(items, mapping)


def test_frequency_targets_met_exactly():
    items, classes = store()
    sch = build_schedule(items, classes, cfg(days=364), START)
    per = defaultdict(int)
    for e in sch.entries:
        per[e.sku] += 1
    for sku, c in classes.items():
        assert per[sku] == {"A": 12, "B": 4, "C": 1}[c.abc]
    st = sch.stats(classes)
    assert all(v["coverage"] == 1.0 for v in st["coverage"].values())
    assert st["overflow"] == 0


def test_daily_load_is_balanced_and_gaps_are_even():
    items, classes = store()
    c = cfg(days=364)
    sch = build_schedule(items, classes, c, START)
    loads = [d["load"] for d in sch.stats(classes)["daily"]]
    assert max(loads) - min(loads) <= 3
    assert statistics.pstdev(loads) < 1.0
    idx = {d: i for i, d in enumerate(sch.days)}
    cycle = len(sch.days) / 12
    for sku, cl in classes.items():
        if cl.abc != "A":
            continue
        days = sorted(idx[e.day] for e in sch.entries if e.sku == sku)
        gaps = [b - a for a, b in pairwise(days)]
        assert max(gaps) <= cycle + 2 and min(gaps) >= cycle - 2


def test_holidays_closures_and_weekends_skipped():
    items, classes = store(4, 4, 4)
    hol = date(2026, 1, 7)
    c = cfg(days=60, holidays=(hol,), closures=((date(2026, 2, 2), date(2026, 2, 4)),))
    sch = build_schedule(items, classes, c, START)
    used = {e.day for e in sch.entries}
    assert hol not in used
    assert not any(date(2026, 2, 2) <= d <= date(2026, 2, 4) for d in used)
    assert all(d.weekday() < 5 for d in used)
    assert len(working_days(c, START)) == len(sch.days)
    assert hol not in sch.days


def test_each_day_is_a_contiguous_run_of_bins():
    items, classes = store(40, 0, 0)
    sch = build_schedule(items, classes, cfg(days=364), START)
    order = walk_order([i.location for i in items.values()])
    ranked = sorted(items, key=lambda s: (order[items[s].location], s))
    pos = {s: i for i, s in enumerate(ranked)}
    m = len(ranked)
    for day, entries in sch.by_day().items():
        p = sorted(pos[e.sku] for e in entries)
        breaks = sum(1 for a, b in pairwise(p) if b - a != 1)
        wraps = p[0] == 0 and p[-1] == m - 1
        assert breaks == 0 or (breaks == 1 and wraps), day


def test_deterministic_with_seed():
    items, classes = store()
    a = build_schedule(items, classes, cfg(days=120, seed=3), START)
    b = build_schedule(items, classes, cfg(days=120, seed=3), START)
    c = build_schedule(items, classes, cfg(days=120, seed=4), START)
    key = lambda s: [(e.day, e.sku) for e in s.entries]  # noqa: E731
    assert key(a) == key(b)
    assert key(a) != key(c)


def test_negative_trigger_with_cooldown():
    items = {s: item(s) for s in ("N1", "N2")}
    classes = classes_for(items, {})
    c = cfg(days=60, frequency={"A": 12, "B": 4, "C": 0}, trigger_cooldown_days=14)
    snaps = [
        snap("N1", -2, date(2026, 1, 7)),
        snap("N1", -2, date(2026, 1, 8)),
        snap("N1", -1, date(2026, 1, 26)),
    ]
    sch = build_schedule(items, classes, c, START, snaps)
    days = [e.day for e in sch.entries if e.sku == "N1"]
    assert days == [date(2026, 1, 7), date(2026, 1, 26)]
    assert all(e.kind == "trigger" and "negative" in e.reason for e in sch.entries)


def test_weekend_snapshot_triggers_next_working_day_and_low_stock_line():
    items = {s: item(s) for s in ("L1", "L2")}
    classes = classes_for(items, {})
    c = cfg(days=30, frequency={"A": 0, "B": 0, "C": 0}, low_stock_days=D(2))
    usage = {"L1": D(2), "L2": D(2)}
    snaps = [snap("L1", 3, date(2026, 1, 10)), snap("L2", 5, date(2026, 1, 10))]  # Saturday
    sch = build_schedule(items, classes, c, START, snaps, usage)
    assert [(e.sku, e.day) for e in sch.entries] == [("L1", date(2026, 1, 12))]
    assert "low stock" in sch.entries[0].reason


def test_trigger_merges_into_nearby_cycle_count():
    items = {"M": item("M")}
    classes = classes_for(items, {"M": "C"})
    c = cfg(days=30, frequency={"A": 0, "B": 0, "C": 1})
    first = build_schedule(items, classes, c, START)
    cycle_day = first.entries[0].day
    sch = build_schedule(items, classes, c, START, [snap("M", -1, cycle_day - timedelta(days=1))])
    assert len(sch.entries) == 1 and sch.entries[0].kind == "cycle"


def test_capacity_carries_over_and_overflows():
    items = {f"T{i}": item(f"T{i}", loc=f"01-{i + 1:02d}-1") for i in range(5)}
    classes = classes_for(items, {})
    c = cfg(days=3, frequency={"A": 0, "B": 0, "C": 0}, hours_per_day=D(2), minutes_per_count=D(60))
    assert c.capacity() == 2
    sch = build_schedule(items, classes, c, START, [snap(s, -1, START) for s in items])
    per_day = defaultdict(list)
    for e in sch.entries:
        per_day[e.day].append(e)
    assert [len(v) for _, v in sorted(per_day.items())] == [2, 2, 1]
    assert any("carried from" in e.reason for e in sch.entries)
    c2 = cfg(days=2, frequency={"A": 0, "B": 0, "C": 0}, hours_per_day=D(2), minutes_per_count=D(60))
    sch2 = build_schedule(items, classes, c2, START, [snap(s, -1, START) for s in items])
    assert len(sch2.entries) == 4 and len(sch2.overflow) == 1


def test_counters_split_day_into_contiguous_chunks():
    items = {f"K{i}": item(f"K{i}", loc=f"01-{i + 1:02d}-1") for i in range(4)}
    classes = classes_for(items, {})
    c = cfg(days=1, counters=2, frequency={"A": 0, "B": 0, "C": 0})
    sch = build_schedule(items, classes, c, START, [snap(s, -1, START) for s in items])
    assert [(e.sku, e.counter, e.seq) for e in sch.entries] == [
        ("K0", 1, 1),
        ("K1", 1, 2),
        ("K2", 2, 1),
        ("K3", 2, 2),
    ]


def test_walk_order_serpentine():
    order = walk_order(["01-01-1", "01-02-1", "02-01-1", "02-02-1", "03-01-1"])
    ranked = sorted(order, key=order.get)
    assert ranked == ["01-01-1", "01-02-1", "02-02-1", "02-01-1", "03-01-1"]
