"""Command line: generate, classify, schedule, sheets, analyze, eval."""

from __future__ import annotations

import argparse
import contextlib
import sys
from datetime import timedelta
from pathlib import Path

from . import __version__
from .config import load_config
from .core import InputError, parse_date
from .export import write_csv, write_json, write_xlsx
from .readers import find_file, load_dataset

KINDS = ("items", "usage", "snapshots", "counts", "movements")


def _inputs(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--data", type=Path, help="folder holding items/usage/snapshots/counts/movements .csv or .xlsx"
    )
    for k in KINDS:
        p.add_argument(f"--{k}", type=Path, help=f"{k} file (CSV or xlsx); overrides --data")
    p.add_argument("--config", type=Path, help="TOML settings (default: config.toml in --data if present)")
    p.add_argument("--as-of", help="snapshot time when the snapshot file has no as_of column")
    p.add_argument("--out", type=Path, default=Path("out"), help="output folder (default: out)")


def _load(args, need):
    paths = {}
    for k in KINDS:
        explicit = getattr(args, k)
        paths[k] = explicit or (find_file(args.data, k) if args.data else None)
    cfg_path = args.config or (
        args.data / "config.toml" if args.data and (args.data / "config.toml").exists() else None
    )
    cfg = load_config(cfg_path)
    ds = load_dataset(paths, cfg.columns, args.as_of, need)
    return ds, cfg


def _report(paths, out: Path) -> None:
    """Print written files relative to the working folder, never as absolute local paths."""
    for p in paths:
        try:
            shown = Path(p).resolve().relative_to(Path.cwd().resolve()).as_posix()
        except ValueError:
            shown = f"{out.name}/{Path(p).name}"
        print(f"  wrote {shown}")


def cmd_generate(args) -> int:
    from .generate import generate, write_store

    store = generate(args.seed, args.skus, count_days=args.days)
    files = write_store(store, args.out)
    print(
        f"Synthetic store, seed {args.seed}: {len(store.items)} SKUs, {len(store.counts)} count rows, {len(store.truth)} count events."
    )
    _report(files, args.out)
    return 0


def cmd_classify(args) -> int:
    from .classify import classify, matrix
    from .pipeline import Result, class_rows

    ds, cfg = _load(args, ("items", "usage"))
    classes = classify(ds.items, ds.usage, cfg)
    res = Result(ds, cfg, None, classes, None, None, {})  # type: ignore[arg-type]
    rows = class_rows(res)
    mx = [{"cell": k, **v} for k, v in matrix(classes).items()]
    files = [
        write_csv(args.out / "classes.csv", rows),
        write_csv(args.out / "matrix.csv", mx),
        write_json(args.out / "classes.json", {"classes": rows, "matrix": mx}),
    ]
    x = write_xlsx(args.out / "classes.xlsx", [("Classes", rows, None), ("Matrix", mx, None)])
    files += [x] if x else []
    for cell in ("AX", "AY", "AZ", "BX", "BY", "BZ", "CX", "CY", "CZ"):
        print(f"  {cell}: {matrix(classes)[cell]['skus']:>4} SKUs")
    _report(files, args.out)
    return 0


def cmd_schedule(args) -> int:
    from .classify import avg_daily_usage, classify
    from .pipeline import Result, resolve_start, schedule_rows
    from .schedule import build_schedule

    ds, cfg = _load(args, ("items",))
    classes = classify(ds.items, ds.usage, cfg)
    start = resolve_start(cfg, ds)
    sch = build_schedule(ds.items, classes, cfg, start, ds.snapshots, avg_daily_usage(ds.items, ds.usage))
    res = Result(ds, cfg, start, classes, sch, None, {})  # type: ignore[arg-type]
    rows, over = schedule_rows(res), schedule_rows(res, sch.overflow)
    st = sch.stats(classes)
    files = [
        write_csv(args.out / "schedule.csv", rows),
        write_csv(args.out / "overflow.csv", over),
        write_json(args.out / "schedule.json", {"stats": st, "schedule": rows}),
    ]
    x = write_xlsx(
        args.out / "schedule.xlsx",
        [("Schedule", rows, None), ("Overflow", over, None), ("Daily load", st["daily"], None)],
    )
    files += [x] if x else []
    print(
        f"Schedule from {start}: {st['entries']} counts over {st['working_days']} working days, mean {st['load_mean']}/day, max {st['load_max']}, capacity {st['capacity_per_day']}."
    )
    for c, v in st["coverage"].items():
        print(f"  {c}: {v['met']}/{v['skus']} SKUs meet {v['target_per_sku']} counts")
    _report(files, args.out)
    return 0


def cmd_sheets(args) -> int:
    from .classify import avg_daily_usage, classify
    from .pipeline import resolve_start
    from .schedule import build_schedule
    from .sheets import select_days, sheet_rows, write_sheets
    from .variance import Ledger

    ds, cfg = _load(args, ("items",))
    classes = classify(ds.items, ds.usage, cfg)
    start = resolve_start(cfg, ds)
    sch = build_schedule(ds.items, classes, cfg, start, ds.snapshots, avg_daily_usage(ds.items, ds.usage))
    day = parse_date(args.date) if args.date else None
    until = parse_date(args.until) if args.until else None
    entries = select_days(sch.entries, day, until)
    rows = sheet_rows(entries, ds.items, Ledger(ds.snapshots, []), args.blind)
    files = write_sheets(args.out, rows, args.blind)
    print(
        f"{len(rows)} lines on {len({r['sheet'] for r in rows})} sheet(s){' (blind)' if args.blind else ''}."
    )
    _report(files, args.out)
    return 0


def cmd_analyze(args) -> int:
    from .pipeline import run, write_outputs
    from .sheets import select_days, sheet_rows, write_sheets
    from .variance import Ledger

    ds, cfg = _load(args, ("items", "counts"))
    res = run(ds, cfg)
    formats = {f.strip() for f in args.format.split(",") if f.strip()}
    files = write_outputs(res, args.out, formats)
    last = max((e.day for e in res.analysis.events), default=res.start - timedelta(days=1))
    nxt = [e for e in res.schedule.entries if e.day > last]
    if nxt:
        rows = sheet_rows(select_days(nxt, nxt[0].day, None), ds.items, Ledger(ds.snapshots, []), args.blind)
        files += write_sheets(args.out, rows, args.blind, stem="next_count_sheets")
    k = res.kpis
    print(
        f"{k['overall']['events']} count events: IRA {_p(k['overall']['ira'])}, value accuracy {_p(k['overall']['value_accuracy'])}, "
        f"completion {_p(k['completion']['rate'])}, {k['flagged']} flagged, {k['recurring_skus']} recurring SKUs."
    )
    for w in res.analysis.warnings:
        print(f"  warning: {w}")
    _report(files, args.out)
    return 0


def _p(v) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def cmd_eval(args) -> int:
    from .evaluate import evaluate, to_markdown

    result = evaluate(args.seeds, args.skus)
    md = to_markdown(result)
    files = [write_json(args.out / "eval.json", result)]
    p = args.out / "eval.md"
    p.write_text(md, encoding="utf-8")
    files.append(p)
    print(md)
    _report(files, args.out)
    bad = [r["seed"] for r in result["runs"] if not r["schedule"]["rebuild_matches_followed_plan"]]
    return 1 if bad else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cycle-count", description="Offline inventory cycle counting for small warehouses and stores."
    )
    p.add_argument("--version", action="version", version=f"cycle-count {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write a synthetic store (all data invented)")
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--skus", type=int, default=300)
    g.add_argument("--days", type=int, default=91, help="length of the counting period in days")
    g.add_argument("--out", type=Path, default=Path("out/synthetic"))
    g.set_defaults(func=cmd_generate)

    c = sub.add_parser("classify", help="ABC-XYZ classes with reasons")
    _inputs(c)
    c.set_defaults(func=cmd_classify)

    s = sub.add_parser("schedule", help="count calendar")
    _inputs(s)
    s.set_defaults(func=cmd_schedule)

    sh = sub.add_parser("sheets", help="printable count sheets (HTML + xlsx)")
    _inputs(sh)
    sh.add_argument("--date", help="first day (default: first scheduled day)")
    sh.add_argument("--until", help="last day (default: same as --date)")
    sh.add_argument("--blind", action="store_true", help="hide the system quantity")
    sh.set_defaults(func=cmd_sheets)

    a = sub.add_parser("analyze", help="variance, adjustments, KPIs, dashboard and every export")
    _inputs(a)
    a.add_argument("--format", default="csv,json,xlsx,html", help="comma list of csv,json,xlsx,html")
    a.add_argument("--blind", action="store_true", help="blind count sheets for the next count day")
    a.set_defaults(func=cmd_analyze)

    e = sub.add_parser("eval", help="score the tool on synthetic stores")
    e.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    e.add_argument("--skus", type=int, default=300)
    e.add_argument("--out", type=Path, default=Path("out/eval"))
    e.set_defaults(func=cmd_eval)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(OSError, ValueError):
            sys.stdout.reconfigure(encoding="utf-8")
    try:
        return args.func(args)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"error: file not found: {Path(exc.filename or '').name}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
