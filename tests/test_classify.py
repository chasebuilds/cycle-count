from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from cycle_count.classify import abc_rank, classify, coefficient_of_variation, matrix, xyz_of
from cycle_count.core import Usage
from helpers import cfg, item


def test_abc_cut_points_include_the_crossing_item():
    m = {"a": D(50), "b": D(30), "c": D(10), "d": D(5), "e": D(5)}
    r = abc_rank(m, D("0.80"), D("0.95"))
    assert {k: v[0] for k, v in r.items()} == {"a": "A", "b": "A", "c": "B", "d": "B", "e": "B"}
    # b starts at 50% < 70%, so it stays A although its own cumulative is 80%
    r = abc_rank(m, D("0.70"), D("0.95"))
    assert r["b"][0] == "A" and r["c"][0] == "B"
    assert r["a"][1] == 1 and r["e"][3] == D(1)


def test_abc_tie_group_shares_one_class_and_order_is_deterministic():
    m = {"x": D(40), "y2": D(20), "y1": D(20), "w": D(10), "v": D(10)}
    r = abc_rank(m, D("0.5"), D("0.95"))
    assert r["y1"][0] == r["y2"][0] == "A"  # y2 alone would cross 50%, the tie keeps them together
    assert r["w"][0] == r["v"][0] == "B"
    assert r["y1"][1] < r["y2"][1]  # ties broken by SKU
    shuffled = dict(reversed(list(m.items())))
    assert abc_rank(shuffled, D("0.5"), D("0.95")) == r


def test_abc_zero_metric_is_always_c():
    r = abc_rank({"a": D(0), "b": D(0)}, D("0.8"), D("0.95"))
    assert {v[0] for v in r.values()} == {"C"}
    r = abc_rank({"a": D(10), "b": D(0)}, D("0.8"), D("0.95"))
    assert r["a"][0] == "A" and r["b"][0] == "C"


@pytest.mark.parametrize(
    ("series", "expected"),
    [([], None), ([0, 0, 0], None), ([5, 5, 5], 0.0), ([10, 0], 1.0), ([7], 0.0)],
)
def test_cv_edge_cases(series, expected):
    got = coefficient_of_variation([D(x) for x in series])
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected)


def test_xyz_thresholds_inclusive_and_no_demand_is_z():
    c = cfg()
    assert xyz_of(0.5, c) == "X"
    assert xyz_of(0.51, c) == "Y"
    assert xyz_of(1.0, c) == "Y"
    assert xyz_of(1.01, c) == "Z"
    assert xyz_of(None, c) == "Z"


def _usage(sku, start, qtys):
    return [Usage(sku, start + timedelta(days=i), D(q)) for i, q in enumerate(qtys) if q]


def test_classify_counts_empty_periods_and_explains():
    items = {s: item(s, cost) for s, cost in (("S1", "2"), ("S2", "100"), ("S3", "1"))}
    start = date(2026, 1, 1)
    usage = [Usage("S1", start + timedelta(days=d), D(3)) for d in range(0, 90, 3)]  # steady
    usage += [Usage("S2", date(2026, 1, 10), D(5))]  # one burst in January only
    usage += [Usage("S1", date(2026, 3, 31), D(0))]
    res = classify(items, usage, cfg())
    assert res["S2"].abc == "A" and res["S3"].abc == "C"
    assert res["S2"].periods == 3
    assert res["S2"].xyz == "Z"  # [5, 0, 0] -> CV 1.41
    assert res["S1"].xyz == "X"
    assert res["S3"].cv is None and res["S3"].xyz == "Z"
    assert "No demand" in res["S3"].explain_xyz
    assert "rank 1 of 3" in res["S2"].explain_abc
    assert "No usage" in res["S3"].explain_abc


def test_classify_annualizes_and_picks_basis():
    items = {"P": item("P", "1"), "Q": item("Q", "50")}
    start = date(2026, 1, 1)
    usage = [Usage("P", start + timedelta(days=d), D(1)) for d in range(73)]  # many small picks
    usage += [Usage("Q", start, D(10)), Usage("Q", start + timedelta(days=72), D(10))]
    by_value = classify(items, usage, cfg())
    assert by_value["Q"].annual_value == D("50") * D(20) * 5  # 73 days -> x5 to a year
    assert by_value["Q"].abc == "A"
    by_picks = classify(items, usage, cfg(basis="picks"))
    assert by_picks["P"].abc == "A" and by_picks["P"].annual_picks == D("365.0")


def test_matrix_totals():
    items = {s: item(s) for s in ("a", "b")}
    res = classify(items, [Usage("a", date(2026, 1, 1), D(1))], cfg())
    mx = matrix(res)
    assert sum(c["skus"] for c in mx.values()) == 2
    assert set(mx) == {a + x for a in "ABC" for x in "XYZ"}
