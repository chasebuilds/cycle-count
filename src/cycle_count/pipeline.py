"""Glue: classify, schedule, analyze, score, and write every output from one dataset."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from . import __version__
from .classify import ClassResult, avg_daily_usage, classify, matrix
from .config import Config
from .core import Dataset, InputError
from .export import write_csv, write_json, write_xlsx
from .kpi import kpis
from .schedule import Schedule, build_schedule
from .variance import Analysis, analyze


@dataclass
class Result:
    ds: Dataset
    cfg: Config
    start: date
    classes: dict[str, ClassResult]
    schedule: Schedule
    analysis: Analysis
    kpis: dict


def resolve_start(cfg: Config, ds: Dataset) -> date:
    if cfg.start:
        return cfg.start
    if ds.usage:
        return max(u.day for u in ds.usage) + timedelta(days=1)
    if ds.snapshots:
        return min(s.when.day for s in ds.snapshots)
    if ds.counts:
        return min(c.when.day for c in ds.counts)
    raise InputError("cannot tell when the schedule starts: set [schedule] start in the config")


def run(ds: Dataset, cfg: Config) -> Result:
    classes = classify(ds.items, ds.usage, cfg)
    start = resolve_start(cfg, ds)
    schedule = build_schedule(
        ds.items, classes, cfg, start, ds.snapshots, avg_daily_usage(ds.items, ds.usage)
    )
    analysis = analyze(ds, classes, cfg)
    return Result(
        ds, cfg, start, classes, schedule, analysis, kpis(analysis, schedule if ds.counts else None, cfg)
    )


def class_rows(res: Result) -> list[dict]:
    rows = []
    for sku, c in sorted(res.classes.items(), key=lambda kv: kv[1].rank):
        it = res.ds.items[sku]
        rows.append(
            {
                "sku": sku,
                "description": it.description,
                "category": it.category,
                "location": it.location,
                "abc": c.abc,
                "xyz": c.xyz,
                "cell": c.cell,
                "rank": c.rank,
                "annual_qty": c.annual_qty,
                "annual_value": c.annual_value,
                "annual_picks": c.annual_picks,
                "share": c.share.quantize(Decimal("0.0001")),
                "cum_share": c.cum_share.quantize(Decimal("0.0001")),
                "cv": round(c.cv, 3) if c.cv is not None else None,
                "why_abc": c.explain_abc,
                "why_xyz": c.explain_xyz,
            }
        )
    return rows


def schedule_rows(res: Result, entries=None) -> list[dict]:
    items = res.ds.items
    return [
        {
            "date": e.day.isoformat(),
            "counter": e.counter,
            "seq": e.seq,
            "location": e.location,
            "sku": e.sku,
            "description": items[e.sku].description,
            "abc": e.abc,
            "kind": e.kind,
            "reason": e.reason,
            "planned": e.planned.isoformat(),
        }
        for e in (res.schedule.entries if entries is None else entries)
    ]


def summary(res: Result) -> dict:
    st = res.schedule.stats(res.classes)
    st.pop("daily")
    return {
        "tool": f"cycle-count {__version__}",
        "inputs": res.ds.sources,
        "skus": len(res.ds.items),
        "schedule_start": res.start.isoformat(),
        "classification": {
            "basis": res.cfg.basis,
            "a_cut": res.cfg.a_cut,
            "b_cut": res.cfg.b_cut,
            "matrix": matrix(res.classes),
        },
        "schedule": st,
        "kpis": {k: v for k, v in res.kpis.items() if k not in ("trend", "missed")},
        "warnings": res.analysis.warnings,
    }


def write_outputs(res: Result, out: Path, formats: set[str] | None = None) -> list[Path]:
    formats = formats or {"csv", "json", "xlsx", "html"}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    a = res.analysis
    tables = {
        "classes": class_rows(res),
        "matrix": [{"cell": k, **v} for k, v in matrix(res.classes).items()],
        "schedule": schedule_rows(res),
        "overflow": schedule_rows(res, res.schedule.overflow),
        "variance": [e.row() for e in a.events],
        "journal": a.journal,
        "shrink_by_category": a.by_category,
        "shrink_by_location": a.by_location,
        "recurring": a.recurring,
        "cutoff": a.cutoff,
        "kpi_trend": res.kpis["trend"],
        "missed_counts": res.kpis["missed"],
    }
    written: list[Path] = []
    if "csv" in formats:
        for name, rows in tables.items():
            written.append(write_csv(out / f"{name}.csv", rows))
    if "json" in formats:
        written.append(write_json(out / "report.json", {"summary": summary(res), **tables}))
    if "xlsx" in formats:
        kpi_rows = [{"scope": "all", **res.kpis["overall"]}] + [
            {"scope": c, **v} for c, v in res.kpis["by_class"].items()
        ]
        x = write_xlsx(
            out / "cycle_count.xlsx",
            [
                ("KPIs", kpi_rows, None),
                ("Trend", tables["kpi_trend"], None),
                ("Classes", tables["classes"], None),
                ("Matrix", tables["matrix"], None),
                ("Schedule", tables["schedule"], None),
                ("Variance", tables["variance"], None),
                ("Journal", tables["journal"], None),
                ("Shrink by category", tables["shrink_by_category"], None),
                ("Shrink by location", tables["shrink_by_location"], None),
                ("Recurring", tables["recurring"], None),
                ("Cutoff", tables["cutoff"], None),
            ],
        )
        if x:
            written.append(x)
    if "html" in formats:
        from .dashboard import render_dashboard

        p = out / "dashboard.html"
        p.write_text(render_dashboard(res), encoding="utf-8")
        written.append(p)
    return written
