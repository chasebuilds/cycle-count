"""Count versus system: tolerance, recount rules, cut-off, mis-slots, adjustments and shrink.

A count event is every count of one SKU on one day. Round 1 is the first count and
round 2 the recount. The system quantity a count is compared with is the latest snapshot
at or before the count, plus receipts and shipments posted between the snapshot and the
count (the cut-off window). Movements whose order against the snapshot or the count
cannot be told (a date with no time on the same day) are left out and the event is
marked "ambiguous".
"""

from __future__ import annotations

import bisect
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from decimal import Decimal

from .classify import ClassResult
from .config import Config, Tolerance
from .core import ZERO, CountRow, Dataset, Item, Movement, Snapshot, When, aisle_of, bay_of, money

OUT_OF_TOLERANCE = ("confirmed", "single count", "recount pending", "inconsistent")


def within_tolerance(
    var_qty: Decimal, expected: Decimal, unit_cost: Decimal, tol: Tolerance, mode: str = "both"
) -> bool:
    """True when the variance is inside the class tolerance.

    pct test: |var| / |expected| <= tol.pct (a record of zero only passes an exact zero count).
    value test: |var| x unit cost <= tol.value.
    mode "both" needs both tests, "either" needs one.
    """
    a = abs(var_qty)
    pct_ok = a == 0 if expected == 0 else a / abs(expected) <= tol.pct
    value_ok = a * unit_cost <= tol.value
    return (pct_ok and value_ok) if mode == "both" else (pct_ok or value_ok)


@dataclass
class Expectation:
    qty: Decimal | None
    snapshot_qty: Decimal | None
    snapshot_at: When | None
    cutoff_net: Decimal = ZERO
    cutoff_moves: int = 0
    ambiguous: int = 0


def _after(m: When, ref: When) -> bool | None:
    if m.day != ref.day:
        return m.day > ref.day
    if m.has_time and ref.has_time:
        return m.dt > ref.dt
    return None


def _not_after(m: When, ref: When) -> bool | None:
    if m.day != ref.day:
        return m.day < ref.day
    if m.has_time and ref.has_time:
        return m.dt <= ref.dt
    return None


class Ledger:
    """Snapshots and movements by SKU, sorted, for 'what did the system say at time T'."""

    def __init__(self, snapshots: list[Snapshot], movements: list[Movement]):
        self.snaps: dict[str, list[Snapshot]] = defaultdict(list)
        for s in snapshots:
            self.snaps[s.sku].append(s)
        for v in self.snaps.values():
            v.sort(key=lambda s: s.when.dt)
        self.moves: dict[str, list[Movement]] = defaultdict(list)
        for m in movements:
            self.moves[m.sku].append(m)
        self.move_keys: dict[str, list[datetime]] = {}
        for sku, v in self.moves.items():
            v.sort(key=lambda m: m.when.dt)
            self.move_keys[sku] = [m.when.dt for m in v]

    def snapshot_at(self, sku: str, when: When) -> Snapshot | None:
        best = None
        for s in self.snaps.get(sku, ()):
            if s.when.day > when.day:
                break
            ok = s.when.dt <= when.dt if (s.when.has_time and when.has_time) else s.when.day <= when.day
            if ok:
                best = s
        return best

    def expected(self, sku: str, when: When, use_movements: bool = True) -> Expectation:
        snap = self.snapshot_at(sku, when)
        if snap is None:
            return Expectation(None, None, None)
        exp = Expectation(snap.qty, snap.qty, snap.when)
        if not use_movements or sku not in self.moves:
            return exp
        keys = self.move_keys[sku]
        lo = bisect.bisect_left(keys, datetime.combine(snap.when.day, time.min))
        hi = bisect.bisect_right(keys, datetime.combine(when.day, time.max))
        for m in self.moves[sku][lo:hi]:
            a, b = _after(m.when, snap.when), _not_after(m.when, when)
            if a is False or b is False:
                continue
            if a is None or b is None:
                exp.ambiguous += 1
                continue
            exp.cutoff_net += m.qty
            exp.cutoff_moves += 1
        exp.qty = snap.qty + exp.cutoff_net
        return exp


@dataclass
class RoundObs:
    qty: Decimal
    when: When
    locations: tuple[str, ...]
    counters: tuple[str, ...]


@dataclass
class Event:
    sku: str
    day: date
    abc: str
    xyz: str
    category: str
    location: str
    aisle: str
    bay: str
    unit_cost: Decimal
    counted_at: str
    snapshot_qty: Decimal | None
    expected_qty: Decimal
    first_count: Decimal
    final_count: Decimal
    raw_variance_qty: Decimal
    first_variance_qty: Decimal
    variance_qty: Decimal
    variance_value: Decimal
    variance_pct: Decimal | None
    expected_value: Decimal
    within_tolerance: bool
    flagged: bool
    resolution: str
    recount_required: bool
    rounds: int
    cutoff: str
    cutoff_net: Decimal
    cutoff_explains: bool
    misslot: bool
    found_at: str
    negative_record: bool
    no_record: bool
    adjust_qty: Decimal
    note: str = ""

    def row(self) -> dict:
        return asdict(self)


@dataclass
class Analysis:
    events: list[Event] = field(default_factory=list)
    journal: list[dict] = field(default_factory=list)
    by_category: list[dict] = field(default_factory=list)
    by_location: list[dict] = field(default_factory=list)
    recurring: list[dict] = field(default_factory=list)
    cutoff: list[dict] = field(default_factory=list)
    resolutions: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def group_counts(counts: list[CountRow]) -> dict[tuple[str, date], dict[int, RoundObs]]:
    raw: dict[tuple[str, date], dict[int, list[CountRow]]] = defaultdict(lambda: defaultdict(list))
    for c in counts:
        raw[(c.sku, c.when.day)][c.round].append(c)
    out: dict[tuple[str, date], dict[int, RoundObs]] = {}
    for key, rounds in raw.items():
        out[key] = {
            r: RoundObs(
                qty=sum((c.qty for c in rows), ZERO),
                when=min(c.when for c in rows),
                locations=tuple(sorted({c.location for c in rows if c.location})),
                counters=tuple(sorted({c.counter for c in rows if c.counter})),
            )
            for r, rows in rounds.items()
        }
    return out


def evaluate_event(
    sku: str,
    rounds: dict[int, RoundObs],
    item: Item,
    cls: ClassResult,
    ledger: Ledger,
    cfg: Config,
    use_movements: bool | None = None,
    use_recount: bool | None = None,
) -> Event:
    use_movements = cfg.use_movements if use_movements is None else use_movements
    use_recount = cfg.recount if use_recount is None else use_recount
    tol = cfg.tolerance[cls.abc]
    order = sorted(rounds)
    r1 = rounds[order[0]]
    r2 = rounds[order[1]] if len(order) > 1 else None

    def check(obs: RoundObs) -> tuple[Decimal, Expectation, bool]:
        exp = ledger.expected(sku, obs.when, use_movements)
        expected = exp.qty if exp.qty is not None else ZERO
        var = obs.qty - expected
        return var, exp, within_tolerance(var, expected, item.unit_cost, tol, cfg.tolerance_mode)

    v1, e1, ok1 = check(r1)
    raw_var = r1.qty - (e1.snapshot_qty if e1.snapshot_qty is not None else ZERO)
    raw_ok = within_tolerance(raw_var, e1.snapshot_qty or ZERO, item.unit_cost, tol, cfg.tolerance_mode)

    final, var, exp, ok, used = r1, v1, e1, ok1, 1
    recount_required = not ok1 and use_recount
    if v1 == 0:
        resolution = "match"
    elif ok1:
        resolution = "within tolerance"
    elif not use_recount:
        resolution = "single count"
    elif r2 is None:
        resolution = "recount pending"
    else:
        v2, e2, ok2 = check(r2)
        final, var, exp, used = r2, v2, e2, 2
        exp2 = e2.qty if e2.qty is not None else ZERO
        if ok2:
            resolution, ok = "count error", True
        elif within_tolerance(v2 - v1, exp2, item.unit_cost, tol, cfg.tolerance_mode):
            resolution, ok = "confirmed", False
        else:
            resolution, ok = "inconsistent", False

    expected = exp.qty if exp.qty is not None else ZERO
    flagged = resolution in OUT_OF_TOLERANCE
    if resolution in ("confirmed", "single count") or (
        resolution in ("within tolerance", "count error") and cfg.adjust_within_tolerance
    ):
        adjust = var
    else:
        adjust = ZERO

    used_rounds = [rounds[r] for r in order[:used]]
    home = item.location.strip().upper()
    found = sorted({loc for o in used_rounds for loc in o.locations if loc.strip().upper() != home})
    if not use_movements or (e1.cutoff_moves == 0 and e1.ambiguous == 0):
        cutoff = "none"
    elif e1.ambiguous:
        cutoff = "ambiguous"
    else:
        cutoff = "applied"
    notes = []
    if e1.qty is None:
        notes.append("no system record before this count; treated as 0")
    if e1.ambiguous:
        notes.append(f"{e1.ambiguous} movement(s) on the count day without times; not applied")
    return Event(
        sku=sku,
        day=r1.when.day,
        abc=cls.abc,
        xyz=cls.xyz,
        category=item.category,
        location=item.location,
        aisle=aisle_of(item.location),
        bay=bay_of(item.location),
        unit_cost=item.unit_cost,
        counted_at=r1.when.iso(),
        snapshot_qty=e1.snapshot_qty,
        expected_qty=expected,
        first_count=r1.qty,
        final_count=final.qty,
        raw_variance_qty=raw_var,
        first_variance_qty=v1,
        variance_qty=var,
        variance_value=money(var * item.unit_cost),
        variance_pct=(var / abs(expected)).quantize(Decimal("0.0001")) if expected else None,
        expected_value=money(expected * item.unit_cost),
        within_tolerance=ok,
        flagged=flagged,
        resolution=resolution,
        recount_required=recount_required,
        rounds=used,
        cutoff=cutoff,
        cutoff_net=e1.cutoff_net,
        cutoff_explains=bool(use_movements and not raw_ok and ok1 and e1.cutoff_moves),
        misslot=bool(found),
        found_at=";".join(found),
        negative_record=bool(e1.snapshot_qty is not None and e1.snapshot_qty < 0),
        no_record=e1.qty is None,
        adjust_qty=adjust,
        note="; ".join(notes),
    )


def analyze(
    ds: Dataset,
    classes: dict[str, ClassResult],
    cfg: Config,
    use_movements: bool | None = None,
    use_recount: bool | None = None,
) -> Analysis:
    ledger = Ledger(
        ds.snapshots, ds.movements if (cfg.use_movements if use_movements is None else use_movements) else []
    )
    res = Analysis()
    unknown: set[str] = set()
    for (sku, _day), rounds in sorted(group_counts(ds.counts).items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if sku not in ds.items:
            unknown.add(sku)
            continue
        res.events.append(
            evaluate_event(sku, rounds, ds.items[sku], classes[sku], ledger, cfg, use_movements, use_recount)
        )
    if unknown:
        shown = ", ".join(sorted(unknown)[:10])
        res.warnings.append(f"{len(unknown)} counted SKU(s) not in the item master were skipped: {shown}")
    summarize(res, ds.items, cfg)
    return res


def summarize(res: Analysis, items: dict[str, Item], cfg: Config) -> None:
    resolutions: dict[str, int] = defaultdict(int)
    for e in res.events:
        resolutions[e.resolution] += 1
    res.resolutions = dict(sorted(resolutions.items()))

    n = 0
    for e in res.events:
        if e.adjust_qty == 0:
            continue
        n += 1
        value = money(e.adjust_qty * e.unit_cost)
        res.journal.append(
            {
                "entry": f"ADJ-{n:05d}",
                "date": e.day.isoformat(),
                "sku": e.sku,
                "description": items[e.sku].description,
                "category": e.category,
                "location": e.location,
                "abc": e.abc,
                "qty": e.adjust_qty,
                "uom": items[e.sku].uom,
                "unit_cost": e.unit_cost,
                "value": value,
                "reason": "count variance"
                if e.resolution in ("confirmed", "single count")
                else "within tolerance",
                "resolution": e.resolution,
                "status": "approved" if abs(value) <= cfg.approval_limit else "needs approval",
            }
        )

    cats: dict[str, dict] = {}
    locs: dict[tuple[str, str], dict] = {}
    for e in res.events:
        c = cats.setdefault(
            e.category, {"category": e.category, "events": 0, "flagged": 0, "loss": ZERO, "gain": ZERO}
        )
        k = (e.aisle, e.bay)
        lo = locs.setdefault(
            k,
            {
                "aisle": e.aisle,
                "bay": e.bay,
                "events": 0,
                "flagged": 0,
                "misslots": 0,
                "net_value": ZERO,
                "abs_value": ZERO,
            },
        )
        c["events"] += 1
        lo["events"] += 1
        c["flagged"] += int(e.flagged)
        lo["flagged"] += int(e.flagged)
        lo["misslots"] += int(e.misslot)
    for j in res.journal:
        it = items[j["sku"]]
        c = cats[it.category]
        lo = locs[(aisle_of(it.location), bay_of(it.location))]
        if j["value"] < 0:
            c["loss"] += j["value"]
        else:
            c["gain"] += j["value"]
        lo["net_value"] += j["value"]
        lo["abs_value"] += abs(j["value"])
    for c in cats.values():
        c["net"] = c["loss"] + c["gain"]
    res.by_category = sorted(cats.values(), key=lambda c: (c["net"], c["category"]))
    res.by_location = sorted(locs.values(), key=lambda r: (r["aisle"], r["bay"]))

    per_sku: dict[str, list[Event]] = defaultdict(list)
    for e in res.events:
        if e.flagged:
            per_sku[e.sku].append(e)
    for sku, evs in sorted(per_sku.items()):
        if len(evs) < cfg.recurring_min:
            continue
        neg = sum(1 for e in evs if e.variance_qty < 0)
        pos = sum(1 for e in evs if e.variance_qty > 0)
        res.recurring.append(
            {
                "sku": sku,
                "description": items[sku].description,
                "category": items[sku].category,
                "location": items[sku].location,
                "abc": evs[0].abc,
                "flagged_events": len(evs),
                "short": neg,
                "over": pos,
                "direction": "short" if neg > pos else "over" if pos > neg else "mixed",
                "net_value": money(sum((e.variance_value for e in evs), ZERO)),
                "dates": ";".join(e.day.isoformat() for e in evs),
            }
        )
    res.recurring.sort(key=lambda r: (-r["flagged_events"], r["net_value"], r["sku"]))
    res.cutoff = [
        {
            "sku": e.sku,
            "date": e.day.isoformat(),
            "counted_at": e.counted_at,
            "snapshot_qty": e.snapshot_qty,
            "moves_net": e.cutoff_net,
            "expected_qty": e.expected_qty,
            "first_count": e.first_count,
            "raw_variance": e.raw_variance_qty,
            "adjusted_variance": e.first_variance_qty,
            "status": e.cutoff,
            "explains_variance": e.cutoff_explains,
        }
        for e in res.events
        if e.cutoff != "none"
    ]
