from datetime import date
from decimal import Decimal as D

import pytest

from cycle_count.core import Dataset
from cycle_count.kpi import accuracy, completion, kpis, period_start
from cycle_count.schedule import Entry, Schedule
from cycle_count.variance import analyze
from helpers import cfg, classes_for, count, item, snap

D1, D2 = date(2026, 2, 2), date(2026, 2, 9)


def _analysis():
    items = {s: item(s, "10") for s in ("A1", "A2", "B1", "C1")}
    snaps = [snap(s, 100, d) for s in items for d in (D1, D2)]
    counts = [
        count("A1", 100, D1),  # match
        count("A2", 90, D1),
        count("A2", 90, D1, 10, rnd=2),  # confirmed -10
        count("B1", 99, D2),  # within B tolerance (1% and $10)
        count("C1", 100, D2),  # match
    ]
    ds = Dataset(items=items, snapshots=snaps, counts=counts)
    classes = classes_for(items, {"A1": "A", "A2": "A", "B1": "B", "C1": "C"})
    return ds, classes, analyze(ds, classes, cfg())


def test_ira_and_value_accuracy_math():
    _, _, an = _analysis()
    acc = accuracy(an.events)
    assert acc["events"] == 4 and acc["accurate"] == 3
    assert acc["ira"] == pytest.approx(0.75)
    # record value 4 x 100 x $10 = $4000; gross variance $100 + $10 = $110
    assert acc["record_value"] == D("4000.00")
    assert acc["gross_variance_value"] == D("110.00")
    assert acc["value_accuracy"] == pytest.approx(1 - 110 / 4000, abs=1e-4)
    assert acc["net_value_accuracy"] == pytest.approx(1 - 110 / 4000, abs=1e-4)
    assert accuracy([])["ira"] is None


def test_completion_window_and_unscheduled():
    _, _, an = _analysis()
    entries = [
        Entry(D1, "A1", "01-01-1", "A", "cycle", "", D1),
        Entry(
            date(2026, 2, 4), "A2", "01-01-1", "A", "cycle", "", D1
        ),  # counted 2 days early: inside a 3-day window
        Entry(D1, "B1", "01-01-1", "B", "cycle", "", D1),  # counted 7 days later: missed
        Entry(date(2026, 3, 1), "C1", "01-01-1", "C", "cycle", "", D1),  # after last count: not due yet
    ]
    sch = Schedule(D1, [], 10, entries)
    comp = completion(an.events, sch, cfg())
    assert comp["scheduled"] == 3 and comp["completed"] == 2
    assert comp["rate"] == pytest.approx(2 / 3, abs=1e-4)
    assert comp["unscheduled_counts"] == 2  # B1 on D2 and C1
    assert [m["sku"] for m in comp["missed"]] == ["B1"]
    assert completion(an.events, sch, cfg(completion_window_days=0))["completed"] == 1


def test_kpis_by_class_and_trend():
    _, _, an = _analysis()
    k = kpis(an, None, cfg())
    assert k["by_class"]["A"]["ira"] == pytest.approx(0.5)
    assert k["by_class"]["B"]["ira"] == 1.0
    assert [r["period"] for r in k["trend"]] == ["2026-02-02", "2026-02-09"]
    assert k["trend"][0]["ira"] == pytest.approx(0.5) and k["trend"][1]["ira"] == 1.0
    assert k["shrink_value"] == D("-110.00")  # -100 confirmed plus -10 booked inside tolerance
    assert k["flagged"] == 1


def test_period_start():
    assert period_start(date(2026, 2, 5), "week") == date(2026, 2, 2)
    assert period_start(date(2026, 2, 5), "month") == date(2026, 2, 1)
