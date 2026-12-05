# cycle-count

Offline inventory cycle counting for small warehouses and stores. It reads your item master, on-hand snapshots, sales history and count results (CSV or xlsx), then:

- sorts items into ABC classes by annual usage value (or by picks) and XYZ classes by demand variability, and says why each SKU landed where it did;
- builds a count calendar that hits a per-class frequency, spreads the load evenly over working days, keeps each day's list to a short run of neighbouring bins, and adds counts when on-hand goes negative or low;
- prints count sheets in walk order, with a blind option that hides the system quantity;
- compares counts with the record, applies receipts and shipments that landed between the snapshot and the count, runs a recount rule, flags stock found in the wrong bin, writes an adjustments journal with approval status, and finds shrink by category and by location plus SKUs that keep coming back;
- reports inventory record accuracy (IRA) by class, value accuracy, counts completed vs scheduled, and the trend;
- writes xlsx, CSV, JSON and one self-contained HTML dashboard (light and dark, no network requests).

Runtime is the Python standard library only (3.11+). `openpyxl` is optional and only needed for xlsx input and output.

> **About the data in this repo.** Every SKU, store, number and location in the examples, tests and screenshots is synthetic, produced by `cycle-count generate` or written by hand for the example. The same author wrote the generator and the tool, so the evaluation below shows the tool finds what this generator plants. It is not a measure of accuracy on a real store.

![Overview](docs/dashboard-overview.png)

## Install

```bash
pip install -e .            # stdlib only: CSV in, CSV/JSON/HTML out
pip install -e ".[xlsx]"    # adds xlsx input and output
pip install -e ".[dev]"     # pytest, ruff, openpyxl
```

## Quick start

```bash
cycle-count generate --seed 1 --out out/store          # synthetic store, all invented
cycle-count analyze --data out/store --out out/run      # everything below, plus dashboard.html
cycle-count sheets  --data out/store --date 2026-04-06 --blind --out out/sheets
cycle-count eval    --seeds 1 2 3 --out out/eval       # scores against planted problems
```

A small hand-written example with its own header names lives in `examples/small-shop/`:

```bash
cycle-count analyze --data examples/small-shop --out out/shop
```

Commands:

| Command | What it writes |
|---|---|
| `classify` | `classes.csv` (class, rank, shares, CV and a plain-language reason per SKU), `matrix.csv`, `classes.json`, `classes.xlsx` |
| `schedule` | `schedule.csv` (date, counter, walk sequence, location, SKU, reason), `overflow.csv`, `schedule.json` with load and coverage stats, `schedule.xlsx` |
| `sheets` | `count_sheets.html` (printable, one page per day and counter) and `count_sheets.xlsx`; `--blind` hides the system quantity |
| `analyze` | all of the above plus `variance.csv`, `journal.csv`, `shrink_by_category.csv`, `shrink_by_location.csv`, `recurring.csv`, `cutoff.csv`, `kpi_trend.csv`, `missed_counts.csv`, `report.json`, `cycle_count.xlsx`, `dashboard.html`, and count sheets for the next count day |
| `generate` | a synthetic store: `items.csv`, `usage.csv`, `snapshots.csv`, `movements.csv`, `counts.csv`, `truth.csv` (planted answers, never read by the tool), `config.toml` |
| `eval` | `eval.md` and `eval.json` |

Every input command takes `--data DIR` (looks for `items`, `usage`, `snapshots`, `counts`, `movements` as `.csv` or `.xlsx`, and `config.toml`) or explicit `--items`, `--usage` and so on. Output paths are printed relative to the working folder; no output file contains an absolute local path.

## Inputs

| File | Required columns | Optional | Header names recognized without mapping (case and punctuation ignored) |
|---|---|---|---|
| items | sku, unit_cost, location | description, uom, category | sku: `sku`, `item`, `item no`, `item code`, `part number`; cost: `unit cost`, `cost`, `avg cost`, `std cost`; location: `location`, `bin`, `slot`, `home bin` |
| snapshots | sku, qty | as_of (or pass `--as-of`) | qty: `on hand`, `qty on hand`, `system qty`, `book qty`; as_of: `as of`, `snapshot date`, `timestamp`, `date` |
| usage | sku, date, qty | | date: `date`, `ship date`, `transaction date`; qty: `qty`, `qty shipped`, `units`, `sold` |
| counts | sku, qty, counted_at | location (bin where found), round (1 = count, 2 = recount), counter | qty: `counted qty`, `count`, `physical qty`; counted_at: `count date`, `count time`, `timestamp` |
| movements | sku, qty (+ in, - out), at | kind | at: `posted at`, `timestamp`, `date` |

When a header is not recognized, map it in the config:

```toml
[columns.counts]
counted_at = "Count Time"
sku = "Artikel"
```

Dates may be `YYYY-MM-DD`, `MM/DD/YYYY`, `DD.MM.YYYY`, with or without a time (`T07:30`, ` 07:30:00`). Money accepts `$1,234.50` and `(4.00)`. All money and quantities are `Decimal`; floats appear only inside the CV statistic and chart coordinates.

## Settings

All keys are optional. Defaults shown.

```toml
[classification]
basis = "value"        # or "picks" (count of order lines)
a_cut = 0.80           # cumulative share that ends class A
b_cut = 0.95
x_cv = 0.5             # CV at or below: X
y_cv = 1.0             # CV at or below: Y, above: Z
period = "month"       # demand bucket for CV: "month" or "week"

[schedule]
start = "2026-01-05"   # default: day after the last usage date
days = 365
weekdays = [0, 1, 2, 3, 4]          # 0 = Monday
holidays = ["2026-12-25"]
closures = [["2026-08-03", "2026-08-07"]]
counters = 1
hours_per_day = 1.0
minutes_per_count = 1.5
seed = 7
trigger_negative = true
trigger_low_stock = true
low_stock_qty = 0                   # count when on-hand <= max(this, daily usage x low_stock_days)
low_stock_days = 2
trigger_cooldown_days = 14
trigger_merge_days = 3

[schedule.frequency]
A = 12
B = 4
C = 1

[tolerance]
mode = "both"          # "both": inside pct AND value; "either": inside one
A = { pct = 0.01, value = 25 }
B = { pct = 0.02, value = 50 }
C = { pct = 0.05, value = 100 }

[variance]
recount = true
use_movements = true
adjust_within_tolerance = true
approval_limit = 250   # adjustments above this value wait for approval
recurring_min = 2
completion_window_days = 3
trend_period = "week"  # or "month"
```

## Method notes

**ABC.** Usage is annualized (total over the history span, times 365 / span days). SKUs are ranked by annual usage value (or picks), ties broken by SKU. A SKU's class is set by the cumulative share *before* it, so the item that crosses a cut point stays in the higher class, and a tie group always shares one class. Zero usage is always C.

**XYZ.** Demand is bucketed per calendar month (or ISO week) across the whole history, empty periods included, and the population coefficient of variation is taken. No demand at all has no defined CV and is classed Z with that reason. One period of history gives CV 0 and the reason says so.

**Schedule.** Working days are the horizon minus non-working weekdays, holidays and closures. A class with frequency f gets f cycles, each a contiguous slice of working days. Its SKUs, in serpentine walk order (aisles ascending, bays up one aisle and down the next), rotated by a seeded offset, are cut into equal contiguous runs, one per day. Each SKU is therefore counted once per cycle, the gap between its counts stays close to one cycle, each day's list for a class is a stretch of neighbouring bins, and the per-day load differs by at most one per class. Triggered counts (negative on-hand, or on-hand at or below the low-stock line) land on the first working day on or after the snapshot, skip SKUs already planned within `trigger_merge_days`, and respect a per-SKU cooldown. Days are closed in order against capacity (counters x hours x 60 / minutes per count); triggers go first and extra cycle counts carry to the next day. With several counters, each day is split into contiguous chunks of the walk. The same seed gives the same plan.

**Variance.** A count event is all rows for one SKU on one day; rows in different bins are summed and any bin other than the home bin is flagged as a mis-slot. The record is the latest snapshot at or before the count, plus movements posted after the snapshot and at or before the count. A movement whose order cannot be told (same day, no time) is left out and the event is marked "ambiguous". Tolerance is per class, by percent of the record and by value. The recount rule:

| First count | Recount | Outcome | Adjustment |
|---|---|---|---|
| matches | | match | none |
| inside tolerance | | within tolerance | booked if `adjust_within_tolerance` |
| outside | none yet | recount pending | none, flagged |
| outside | inside tolerance | count error | booked if `adjust_within_tolerance` |
| outside | outside, same variance within tolerance | confirmed | booked, flagged |
| outside | outside, different variance | inconsistent | none, flagged, count again |

With `recount = false` an out-of-tolerance first count is booked as "single count". Adjustments above `approval_limit` are marked "needs approval". Shrink is the sum of negative adjustment value by category and by aisle and bay. Recurring SKUs are those flagged at least `recurring_min` times.

**KPIs.** IRA = share of count events whose final count is inside tolerance; pending and inconsistent events count as misses. Value accuracy = 1 - sum of |variance value| / sum of record value. Completion = scheduled counts through the last count date that were done within `completion_window_days` of their date. The trend groups all three by week or month.

## Evaluation (synthetic)

`cycle-count eval --seeds 1 2 3` builds three 300-SKU stores with a year of demand history and a 91-day counting period. The simulated store follows the tool's own schedule one day at a time and books the adjustments the tool proposes. Planted problems: shrink (one category loses stock far more often), short receipts, mispicks scanned under a sibling SKU (the main source of negative on-hand), stock put away in the wrong bin (counters find it half the time), first-count errors (about 4%, recounts 1%), and deliveries or pickups between the 06:00 snapshot and the count. A count event is a "material discrepancy" when the true shelf quantity differs from the record by more than the class tolerance. Full tables: [docs/eval.md](docs/eval.md).

Schedule (365-day plan): every SKU in every class met its frequency target on all three seeds (A 12, B 4, C 1 per year), with a mean load of 4.2 to 4.9 counts per day against a capacity of 8, a daily standard deviation under 1, 2.6 to 2.8 aisles per day, no overflow, and the schedule rebuilt from the written files matched the plan the simulated store followed.

Variance flags vs planted material discrepancies:

| Seed | Material | Pipeline | Precision | Recall |
|---|---|---|---|---|
| 1 | 124 | naive (raw snapshot, single count) | 0.717 | 1.000 |
| 1 | 124 | + cut-off movements | 0.905 | 1.000 |
| 1 | 124 | + recount rule (default) | 0.984 | 1.000 |
| 2 | 94 | naive | 0.585 | 0.989 |
| 2 | 94 | + cut-off | 0.844 | 0.979 |
| 2 | 94 | + recount rule | 0.989 | 0.979 |
| 3 | 91 | naive | 0.599 | 1.000 |
| 3 | 91 | + cut-off | 0.875 | 1.000 |
| 3 | 91 | + recount rule | 0.978 | 1.000 |

Recount rule: of the planted first-count errors that broke tolerance (10, 15 and 8), the recount cleared 9, 15 and 8. It removed 11, 16 and 11 false flags and lost no true ones. The remaining false positives (2, 1 and 2) all involve stock sitting in a wrong bin that the counts did not find, which is what a real recount would miss too. Cut-off handling cut false flags among events with movements in the window from 37, 50 and 53 to 1, 1 and 5.

Read these as a regression check on a known simulation, not a promise.

## Screenshots

| | |
|---|---|
| ![Classes](docs/dashboard-classes.png) | ![Schedule](docs/dashboard-schedule.png) |
| ![Variance](docs/dashboard-variance.png) | ![Map, dark](docs/dashboard-map-dark.png) |
| ![Trend](docs/dashboard-trend.png) | ![Blind count sheet](docs/count-sheet-blind.png) |

Screenshots were taken with headless Edge from `cycle-count analyze` on synthetic seed 1.

## Limits

- One home bin per SKU. Multi-bin SKUs work for counting (rows are summed) but the schedule and heatmap use the home bin.
- The schedule plans counts, not people: it balances count lines per day, not minutes per line, and assumes every count takes the same time.
- Low-stock triggers use average daily usage from history, not a forecast.
- Cut-off needs timestamps. With date-only data on the count day the movement is skipped and the event is marked ambiguous rather than guessed.
- XYZ uses calendar buckets, so a partial first or last month pulls the CV up. Use at least a year of history if you can.
- IRA depends on the tolerance you set. Compare IRA figures only when the tolerance and mode match.
- Unit of measure is taken as given; a case counted as eaches will show as a variance, not be converted.
- The evaluation is synthetic and was written by the same author as the tool. No real store data was used.

## Development

```bash
pip install -e ".[dev]"
ruff check .
pytest -q
```

Tests write only to pytest's `tmp_path`. CI runs ruff and pytest on Ubuntu and Windows with Python 3.11 and 3.14.

## Related projects

- [stock-forecast](https://github.com/chasebuilds/stock-forecast): inventory demand forecasting and reorder points
- [mrp-lite](https://github.com/chasebuilds/mrp-lite): material requirements planning with lot sizing and pegging
- [inv-valuation](https://github.com/chasebuilds/inv-valuation): FIFO, LIFO and average costing, NRV and landed cost

## License

MIT, see [LICENSE](LICENSE).
