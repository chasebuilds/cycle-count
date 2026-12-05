"""Synthetic store: SKUs, a year of demand history, then a counting period with planted problems.

Everything here is invented. The same author wrote this generator and the tool it tests,
so a good score shows the tool finds the problems this generator plants, not that it
works on a real store.

What gets planted during the counting period
- shrink: units leave the shelf with no transaction. One category ("Small Electronics")
  loses stock far more often than the rest.
- receiving errors: a receipt is posted for more than arrived.
- mispicks: a sale is scanned under a sibling SKU, so one record drops too far and the
  other not at all (this is what drives most negative on-hand records).
- mis-slots: some stock sits in the wrong bin (at the start and on some put-aways).
  Counters find the stray stock only half the time.
- count errors: about 4% of first counts are off (slips, transposed digits); recounts
  are off 1% of the time.
- cut-off traps: deliveries land between the 06:00 snapshot and the count, so a correct
  count disagrees with the snapshot.

The scheduler runs inside the simulation one day at a time, fed the same snapshots that
are written out, so `cycle-count` rebuilding the schedule from the files gets the same
plan the simulated store followed. After each count, the adjustment the tool would book
is posted back to the record, like a store that works its variance report every day.
"""

from __future__ import annotations

import heapq
import math
import random
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from .classify import avg_daily_usage, classify
from .config import Config, apply
from .core import CountRow, Dataset, Item, Movement, Snapshot, Usage, When
from .export import write_csv
from .schedule import Scheduler
from .variance import Ledger, RoundObs, evaluate_event

CATEGORIES = [
    # name, sku prefix, cost range, demand scale, daily shrink probability, nouns
    (
        "Fasteners",
        "FAS",
        (0.08, 2.5),
        2.5,
        0.002,
        ["Hex bolt", "Wood screw", "Flat washer", "Lock nut", "Drywall anchor", "Lag bolt"],
    ),
    (
        "Plumbing",
        "PLB",
        (1.5, 45.0),
        0.7,
        0.002,
        ["Ball valve", "PVC elbow", "Compression fitting", "Faucet cartridge", "Supply line"],
    ),
    (
        "Electrical",
        "ELE",
        (0.9, 60.0),
        0.8,
        0.003,
        ["Wire nut pack", "Outlet box", "Toggle switch", "Duplex outlet", "Extension cord"],
    ),
    (
        "Paint Supplies",
        "PNT",
        (2.0, 38.0),
        0.7,
        0.002,
        ["Roller cover", "Angled brush", "Drop cloth", "Masking tape", "Paint tray"],
    ),
    (
        "Garden",
        "GDN",
        (3.0, 80.0),
        0.5,
        0.002,
        ["Hose nozzle", "Pruning shear", "Plant food", "Hand trowel", "Sprinkler head"],
    ),
    (
        "Small Electronics",
        "ELX",
        (9.0, 140.0),
        0.4,
        0.07,
        ["Wireless earbud set", "USB-C charger", "Power bank", "Smart plug", "LED flashlight"],
    ),
    (
        "Cleaning",
        "CLN",
        (1.5, 22.0),
        0.8,
        0.002,
        ["Microfiber cloth", "Scrub brush", "Spray bottle", "Mop head", "Sponge pack"],
    ),
]
SHRINK_CATEGORY = "Small Electronics"
VARIANTS = {
    "Fasteners": [
        "1/4 in x 1 in",
        "3/8 in x 2 in",
        "#8 x 1-1/4 in",
        "M6 x 30",
        "M8 x 40",
        "100-pack",
        "25-pack",
    ],
    "Plumbing": ["1/2 in", "3/4 in", "1 in", "3/8 in compression", "12 in", "20 in"],
    "Electrical": ["15 A", "20 A", "white", "ivory", "6 ft", "25 ft", "10-pack"],
    "Paint Supplies": ["9 in", "2 in", "3 in", "1.5 in x 60 yd", "9 x 12 ft", "medium nap"],
    "Garden": ["small", "large", "4 lb", "8-pattern", "bypass", "72-cell"],
    "Small Electronics": ["black", "white", "2-pack", "compact", "fast charge", "rechargeable"],
    "Cleaning": ["6-pack", "12-pack", "24 oz", "heavy duty", "medium", "replacement"],
}

SYNTH_CONFIG = """# Settings for the synthetic store. Every name and number here is invented.
[classification]
basis = "value"
a_cut = 0.80
b_cut = 0.95
period = "month"

[schedule]
start = "{start}"
days = 365
weekdays = [0, 1, 2, 3, 4, 5]
holidays = ["2026-01-19", "2026-02-16", "2026-05-25", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"]
closures = [["2026-03-30", "2026-04-01"]]
counters = 1
hours_per_day = 0.2
minutes_per_count = 1.5
seed = {seed}

[schedule.frequency]
A = 12
B = 4
C = 1

[tolerance]
mode = "both"
A = {{ pct = 0.01, value = 25 }}
B = {{ pct = 0.02, value = 50 }}
C = {{ pct = 0.05, value = 100 }}

[variance]
approval_limit = 250
recurring_min = 2
trend_period = "week"
"""


@dataclass
class Store:
    seed: int
    cfg: Config
    config_text: str
    items: dict[str, Item]
    usage: list[Usage]
    snapshots: list[Snapshot]
    movements: list[Movement]
    counts: list[CountRow]
    truth: list[dict]
    plan: list = field(default_factory=list)  # schedule entries the store followed

    def dataset(self) -> Dataset:
        return Dataset(self.items, self.usage, self.snapshots, self.counts, self.movements)


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


@dataclass
class _Sku:
    item: Item
    lam: float
    pattern: str
    phase: float
    lot: float
    rop: int
    order_up: int
    lead: int


def _demand(rng: random.Random, s: _Sku, d: date) -> int:
    if s.lam <= 0:
        return 0
    if s.pattern == "steady":
        return _poisson(rng, s.lam)
    if s.pattern == "seasonal":
        f = 1 + 0.85 * math.sin(2 * math.pi * (d.timetuple().tm_yday / 365 + s.phase))
        return _poisson(rng, s.lam * max(f, 0.05))
    # lumpy: occasional big orders with the same long-run mean
    if rng.random() < s.lam / s.lot:
        return max(1, round(rng.uniform(0.5, 1.5) * s.lot))
    return 0


def _at(d: date, minutes: float) -> datetime:
    return datetime.combine(d, time(0, 0)) + timedelta(seconds=round(minutes * 60))


def _miscount(rng: random.Random, qty: int) -> int:
    kind = rng.random()
    if kind < 0.45:
        err = rng.choice([-1, 1])
    elif kind < 0.7:
        err = rng.choice([-2, 2, -3, 3])
    elif kind < 0.85 and qty >= 10 and str(qty)[-1] != str(qty)[-2]:
        s = str(qty)
        return int(s[:-2] + s[-1] + s[-2])
    else:
        err = rng.choice([-1, 1]) * max(3, round(qty * 0.1))
    return max(0, qty + err) if qty + err != qty else qty + 1


def generate(seed: int = 1, n_skus: int = 300, start: date = date(2026, 1, 5), count_days: int = 91) -> Store:
    rng = random.Random(seed)
    text = SYNTH_CONFIG.format(start=start.isoformat(), seed=seed)
    cfg = apply(Config(), tomllib.loads(text))

    # ------------------------------------------------------------ item master
    weights = [3, 2, 2, 2, 1.5, 1.5, 1.5]
    cat_of = rng.choices(range(len(CATEGORIES)), weights=weights, k=n_skus)
    cat_of.sort()
    aisles = max(1, math.ceil(n_skus / 30))
    slots = [
        f"{a:02d}-{b:02d}-{lv}" for a in range(1, aisles + 1) for b in range(1, 11) for lv in range(1, 4)
    ]
    specs: dict[str, _Sku] = {}
    counters: dict[str, int] = {}
    for i, ci in enumerate(cat_of):
        name, prefix, (lo, hi), scale, _shrink, nouns = CATEGORIES[ci]
        counters[prefix] = counters.get(prefix, 0) + 1
        sku = f"{prefix}-{counters[prefix]:04d}"
        cost = Decimal(str(math.exp(rng.uniform(math.log(lo), math.log(hi))))).quantize(Decimal("0.01"))
        desc = f"{rng.choice(nouns)}, {rng.choice(VARIANTS[name])}"
        uom = "PK" if "pack" in desc else "EA"
        item = Item(sku, desc, cost, slots[i], uom, name)
        r = rng.random()
        pattern = "dead" if r < 0.05 else "steady" if r < 0.5 else "seasonal" if r < 0.75 else "lumpy"
        lam = 0.0 if pattern == "dead" else min(40.0, scale * math.exp(rng.gauss(-0.6, 1.1)))
        lot = max(3.0, lam * rng.uniform(5, 15))
        rop = math.ceil(lam * 7) + 2 if lam else 0
        specs[sku] = _Sku(
            item,
            lam,
            pattern,
            rng.random(),
            lot,
            rop,
            math.ceil(lam * 25) + 6 if lam else 0,
            rng.randint(2, 4),
        )
    items = {s: sp.item for s, sp in specs.items()}
    skus = sorted(items)
    by_cat: dict[str, list[str]] = {}
    for s in skus:
        by_cat.setdefault(items[s].category, []).append(s)

    # ------------------------------------------------------------ usage history
    usage: list[Usage] = []
    for k in range(364, 0, -1):
        d = start - timedelta(days=k)
        for s in skus:
            q = _demand(rng, specs[s], d)
            if q:
                usage.append(Usage(s, d, Decimal(q)))

    classes = classify(items, usage, cfg)
    sched = Scheduler(items, classes, cfg, start, avg_daily_usage(items, usage))

    # ------------------------------------------------------------ counting period
    true = {}
    for s in skus:
        sp = specs[s]
        true[s] = rng.randint(sp.rop + 1, max(sp.rop + 2, sp.order_up)) if sp.lam else rng.randint(2, 15)
    sys_q = dict(true)
    stray: dict[str, int] = dict.fromkeys(skus, 0)
    stray_loc: dict[str, str] = {}
    causes: dict[str, set[str]] = {s: set() for s in skus}
    for s in skus:
        if rng.random() < 0.03 and true[s] >= 6:
            stray[s] = rng.randint(2, min(6, true[s] // 2))
            stray_loc[s] = rng.choice([x for x in slots[: len(skus)] if x != items[s].location])
    orders: dict[str, tuple[date, int]] = {}
    snapshots: list[Snapshot] = []
    movements: list[Movement] = []
    counts: list[CountRow] = []
    truth: list[dict] = []
    plan = []

    for k in range(count_days):
        d = start + timedelta(days=k)
        snap_when = When(_at(d, 6 * 60), True)
        today_snaps = [Snapshot(s, Decimal(sys_q[s]), snap_when) for s in skus]
        snapshots.extend(today_snaps)
        sched.feed(today_snaps)
        entries = []
        if cfg.is_working(d):
            assert sched.days[sched.closed] == d
            entries = sched.close_day()
            plan.extend(entries)
            if rng.random() < 0.04:
                entries = []  # the count was skipped that day
        today_moves: dict[str, list[Movement]] = {}
        heap: list[tuple] = []
        seq = 0

        def push(when: datetime, prio: int, kind: str, payload: tuple) -> None:
            nonlocal seq
            seq += 1
            heapq.heappush(heap, (when, prio, seq, kind, payload))

        for s, (arrive, q) in list(orders.items()):
            if arrive == d:
                push(_at(d, 7 * 60 + rng.uniform(0, 150)), 0, "receipt", (s, q))
                del orders[s]
        for s in skus:
            q = _demand(rng, specs[s], d)
            parts = rng.randint(1, 3) if q >= 3 else 1
            for j in range(parts if q else 0):
                share = q // parts + (1 if j < q % parts else 0)
                if share:
                    push(_at(d, 8 * 60 + rng.uniform(0, 720)), 0, "sale", (s, share))
            sh = CATEGORIES[[c[0] for c in CATEGORIES].index(items[s].category)][4]
            if rng.random() < sh:
                push(_at(d, 9 * 60 + rng.uniform(0, 660)), 0, "shrink", (s, rng.randint(1, 2)))
        day_start = 6 * 60 + 15 + rng.randint(0, 180)
        for e in entries:
            if rng.random() < 0.02:
                continue
            at = day_start + (e.seq - 1) * float(cfg.minutes_per_count)
            push(_at(d, at), 1, "count", (e.sku, e.counter))
            trap = rng.random()
            if trap < 0.12:  # cut-off trap: a delivery posts after the snapshot, before the count
                push(
                    _at(d, max(6 * 60 + 1, at - rng.uniform(5, 50))),
                    0,
                    "receipt",
                    (e.sku, rng.randint(6, 24)),
                )
            elif trap < 0.17:  # or an early customer pickup
                push(_at(d, max(6 * 60 + 1, at - rng.uniform(5, 50))), 0, "sale", (e.sku, rng.randint(1, 3)))

        rounds_today: dict[str, dict[int, RoundObs]] = {}

        def record(s: str, qty: int, when: datetime, kind: str) -> None:
            m = Movement(s, Decimal(qty), When(when, True), kind)
            movements.append(m)
            today_moves.setdefault(s, []).append(m)

        def count_rows(
            s: str, when: datetime, rnd: int, counter: int, err_p: float
        ) -> tuple[int, bool, bool]:
            home = true[s] - stray[s]
            c = _miscount(rng, home) if rng.random() < err_p else home
            w = When(when, True)
            counts.append(CountRow(s, Decimal(c), w, items[s].location, rnd, f"C{counter}"))
            locs = [items[s].location]
            total, found = c, False
            if stray[s] and rng.random() < 0.5:
                counts.append(CountRow(s, Decimal(stray[s]), w, stray_loc[s], rnd, f"C{counter}"))
                locs.append(stray_loc[s])
                total += stray[s]
                found = True
            obs = RoundObs(Decimal(total), w, tuple(sorted(locs)), (f"C{counter}",))
            rounds_today.setdefault(s, {})[rnd] = obs
            return total, c != home, found

        def settle(s: str, when: datetime) -> None:
            ledger = Ledger([x for x in today_snaps if x.sku == s], today_moves.get(s, []))
            ev = evaluate_event(s, rounds_today[s], items[s], classes[s], ledger, cfg)
            if ev.adjust_qty:
                q = int(ev.adjust_qty)
                sys_q[s] += q
                record(s, q, when + timedelta(minutes=1), "adjust")
            if any(o.locations != (items[s].location,) for o in rounds_today[s].values()):
                stray[s] = 0  # stray stock found and put back
            if sys_q[s] == true[s] and not stray[s]:
                causes[s].clear()
            elif sys_q[s] != true[s] and ev.adjust_qty and not causes[s]:
                causes[s].add("bad adjustment")

        while heap:
            when, _prio, _seq, kind, payload = heapq.heappop(heap)
            if kind == "receipt":
                s, q = payload
                actual = q
                if rng.random() < 0.04:
                    actual = q - rng.randint(1, max(1, q // 5))
                    causes[s].add("receiving")
                sys_q[s] += q
                true[s] += actual
                record(s, q, when, "receipt")
                if rng.random() < 0.03 and actual >= 4:
                    stray[s] += min(actual // 2, 4)
                    stray_loc.setdefault(
                        s, rng.choice([x for x in slots[: len(skus)] if x != items[s].location])
                    )
                    causes[s].add("putaway")
            elif kind == "sale":
                s, q = payload
                q = min(q, true[s] - stray[s])
                if q <= 0:
                    continue
                true[s] -= q
                scanned = s
                if rng.random() < 0.003 and len(by_cat[items[s].category]) > 1:
                    scanned = rng.choice([x for x in by_cat[items[s].category] if x != s])
                    causes[s].add("mispick")
                    causes[scanned].add("mispick")
                sys_q[scanned] -= q
                record(scanned, -q, when, "sale")
            elif kind == "shrink":
                s, q = payload
                q = min(q, true[s] - stray[s])
                if q > 0:
                    true[s] -= q
                    causes[s].add("shrink")
            elif kind == "count":
                s, counter = payload
                if s in rounds_today:
                    continue
                total, err, found = count_rows(s, when, 1, counter, 0.04)
                had_stray = stray[s] > 0
                cut = any(m.when.dt > snap_when.dt for m in today_moves.get(s, []))
                truth.append(
                    {
                        "sku": s,
                        "date": d.isoformat(),
                        "counted_at": When(when, True).iso(),
                        "true_qty": true[s],
                        "system_qty": sys_q[s],
                        "true_variance": true[s] - sys_q[s],
                        "first_count": total,
                        "count_error": err,
                        "misslot": had_stray,
                        "misslot_found": found,
                        "cutoff_moves": cut,
                        "causes": ";".join(sorted(causes[s])),
                        "recount": total != sys_q[s],
                    }
                )
                if total != sys_q[s]:
                    push(when + timedelta(minutes=25), 1, "recount", (s, counter))
                else:
                    settle(s, when)
            elif kind == "recount":
                s, counter = payload
                count_rows(s, when, 2, counter, 0.01)
                settle(s, when)

        for s in skus:
            sp = specs[s]
            if sp.lam and s not in orders and sys_q[s] <= sp.rop:
                orders[s] = (d + timedelta(days=sp.lead), max(1, sp.order_up - sys_q[s]))

    return Store(seed, cfg, text, items, usage, snapshots, movements, counts, truth, plan)


def write_store(store: Store, out: Path) -> list[Path]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = [
        write_csv(
            out / "items.csv",
            [
                {
                    "sku": i.sku,
                    "description": i.description,
                    "category": i.category,
                    "unit_cost": i.unit_cost,
                    "location": i.location,
                    "uom": i.uom,
                }
                for i in store.items.values()
            ],
        ),
        write_csv(
            out / "usage.csv", [{"date": u.day.isoformat(), "sku": u.sku, "qty": u.qty} for u in store.usage]
        ),
        write_csv(
            out / "snapshots.csv",
            [{"as_of": s.when.iso(), "sku": s.sku, "qty": s.qty} for s in store.snapshots],
        ),
        write_csv(
            out / "movements.csv",
            [
                {"at": m.when.dt.isoformat(), "sku": m.sku, "qty": m.qty, "kind": m.kind}
                for m in store.movements
            ],
        ),
        write_csv(
            out / "counts.csv",
            [
                {
                    "counted_at": c.when.dt.isoformat(),
                    "sku": c.sku,
                    "location": c.location,
                    "qty": c.qty,
                    "round": c.round,
                    "counter": c.counter,
                }
                for c in store.counts
            ],
        ),
        write_csv(out / "truth.csv", store.truth),
    ]
    p = out / "config.toml"
    p.write_text(store.config_text, encoding="utf-8")
    files.append(p)
    readme = out / "README.txt"
    readme.write_text(
        "Synthetic store data made by `cycle-count generate`. Every SKU, number and location is invented.\n"
        "truth.csv holds the planted answers (true quantity at each first count) and is never read by the tool.\n",
        encoding="utf-8",
    )
    files.append(readme)
    return files
