from datetime import date, datetime, time
from decimal import Decimal as D

import pytest

from cycle_count.config import Tolerance
from cycle_count.core import Dataset, Movement, When
from cycle_count.variance import Ledger, analyze, evaluate_event, group_counts, within_tolerance
from helpers import at, cfg, classes_for, count, fake_class, item, move, snap

DAY = date(2026, 2, 3)
A_TOL = Tolerance(D("0.01"), D("25"))


@pytest.mark.parametrize(
    ("var", "expected", "cost", "mode", "ok"),
    [
        (0, 100, "10", "both", True),
        (-1, 100, "10", "both", True),  # 1% and $10: both inside
        (-2, 100, "10", "both", False),  # 2% breaks pct
        (-1, 100, "30", "both", False),  # $30 breaks value
        (2, 100, "1", "both", False),
        (2, 100, "1", "either", True),  # value passes, pct fails
        (0, 0, "10", "both", True),
        (1, 0, "10", "both", False),  # record of zero only passes an exact zero
        (1, -5, "1", "both", False),  # negative record, 20%
    ],
)
def test_within_tolerance(var, expected, cost, mode, ok):
    assert within_tolerance(D(var), D(expected), D(cost), A_TOL, mode) is ok


def _event(rows, moves=(), snaps=None, **cfg_kw):
    it = item("P1", "10")
    ledger = Ledger(snaps if snaps is not None else [snap("P1", 100, DAY)], list(moves))
    rounds = group_counts(rows)[("P1", DAY)]
    return evaluate_event("P1", rounds, it, fake_class("P1", "A"), ledger, cfg(**cfg_kw))


def test_match_and_within_tolerance():
    assert _event([count("P1", 100, DAY)]).resolution == "match"
    e = _event([count("P1", 99, DAY)])
    assert e.resolution == "within tolerance" and not e.flagged and e.adjust_qty == D(-1)
    e = _event([count("P1", 99, DAY)], adjust_within_tolerance=False)
    assert e.adjust_qty == 0


def test_recount_clears_count_error():
    e = _event([count("P1", 97, DAY), count("P1", 100, DAY, 9, 30, rnd=2)])
    assert e.resolution == "count error" and not e.flagged and e.recount_required
    assert e.first_count == 97 and e.final_count == 100 and e.rounds == 2


def test_recount_confirms_and_adjusts():
    e = _event([count("P1", 90, DAY), count("P1", 90, DAY, 9, 30, rnd=2)])
    assert e.resolution == "confirmed" and e.flagged
    assert e.adjust_qty == D(-10) and e.variance_value == D("-100.00")


def test_inconsistent_and_pending_do_not_adjust():
    e = _event([count("P1", 90, DAY), count("P1", 95, DAY, 9, 30, rnd=2)])
    assert e.resolution == "inconsistent" and e.flagged and e.adjust_qty == 0
    e = _event([count("P1", 90, DAY)])
    assert e.resolution == "recount pending" and e.flagged and e.adjust_qty == 0


def test_recount_rule_off_uses_single_count():
    e = _event([count("P1", 97, DAY), count("P1", 100, DAY, 9, 30, rnd=2)], recount=False)
    assert e.resolution == "single count" and e.flagged and e.adjust_qty == D(-3)


def test_cutoff_receipt_between_snapshot_and_count():
    moves = [move("P1", 10, at(DAY, 7, 30))]
    e = _event([count("P1", 110, DAY)], moves)
    assert e.resolution == "match" and e.cutoff == "applied" and e.cutoff_explains
    assert e.raw_variance_qty == 10 and e.expected_qty == 110
    late = [move("P1", 10, at(DAY, 11, 0))]  # after the count: ignored
    assert _event([count("P1", 100, DAY)], late).cutoff == "none"
    off = _event([count("P1", 110, DAY), count("P1", 110, DAY, 9, 30, rnd=2)], moves, use_movements=False)
    assert off.resolution == "confirmed"


def test_movement_without_time_on_count_day_is_ambiguous():
    m = Movement("P1", D(10), When(datetime.combine(DAY, time(0, 0)), False), "receipt")
    e = _event([count("P1", 100, DAY)], [m])
    assert e.cutoff == "ambiguous" and "without times" in e.note and e.expected_qty == 100
    prev = Movement("P1", D(5), When(datetime(2026, 2, 2), False), "receipt")
    e2 = _event([count("P1", 105, DAY)], [prev], snaps=[snap("P1", 100, date(2026, 2, 1))])
    assert e2.cutoff == "applied" and e2.resolution == "match"


def test_misslot_found_in_other_bin():
    rows = [count("P1", 95, DAY, loc="01-01-1"), count("P1", 5, DAY, loc="04-09-3")]
    e = _event(rows)
    assert e.resolution == "match" and e.misslot and e.found_at == "04-09-3"


def test_no_record_and_negative_record():
    e = _event([count("P1", 3, DAY), count("P1", 3, DAY, 10, rnd=2)], snaps=[])
    assert e.no_record and "no system record" in e.note
    e = _event([count("P1", 0, DAY), count("P1", 0, DAY, 10, rnd=2)], snaps=[snap("P1", -4, DAY)])
    assert e.negative_record and e.resolution == "confirmed" and e.adjust_qty == 4


def _ds(counts, snaps, items=None):
    items = items or {
        "P1": item("P1", "10", cat="Tools"),
        "P2": item("P2", "40", loc="02-03-1", cat="Gadgets"),
    }
    return Dataset(items=items, snapshots=snaps, counts=counts)


def test_analyze_journal_shrink_recurring_and_unknown():
    d2 = date(2026, 3, 3)
    counts = [
        count("P1", 90, DAY),
        count("P1", 90, DAY, 9, 30, rnd=2),
        count("P1", 80, d2),
        count("P1", 80, d2, 9, 30, rnd=2),
        count("P2", 0, DAY),
        count("P2", 0, DAY, 9, 30, rnd=2),
        count("ZZ", 1, DAY),
    ]
    snaps = [snap("P1", 100, DAY), snap("P1", 90, d2), snap("P2", 10, DAY)]
    ds = _ds(counts, snaps)
    res = analyze(ds, classes_for(ds.items, {"P1": "A", "P2": "A"}), cfg(approval_limit=D("250")))
    assert len(res.events) == 3
    assert any("not in the item master" in w for w in res.warnings)
    by_sku = {(j["sku"], j["date"]): j for j in res.journal}
    assert by_sku[("P1", DAY.isoformat())]["status"] == "approved"
    assert by_sku[("P2", DAY.isoformat())]["value"] == D("-400.00")
    assert by_sku[("P2", DAY.isoformat())]["status"] == "needs approval"
    cats = {c["category"]: c for c in res.by_category}
    assert cats["Gadgets"]["loss"] == D("-400.00") and cats["Tools"]["loss"] == D("-200.00")
    assert [r["sku"] for r in res.recurring] == ["P1"]
    assert res.recurring[0]["direction"] == "short" and res.recurring[0]["flagged_events"] == 2
    locs = {(r["aisle"], r["bay"]): r for r in res.by_location}
    assert locs[("02", "03")]["net_value"] == D("-400.00")


def test_snapshot_choice_uses_latest_before_count():
    led = Ledger([snap("P1", 5, DAY, 6), snap("P1", 7, DAY, 12)], [])
    assert led.snapshot_at("P1", at(DAY, 9)).qty == 5
    assert led.snapshot_at("P1", at(DAY, 13)).qty == 7
    assert led.snapshot_at("P1", at(date(2026, 2, 2), 13)) is None
