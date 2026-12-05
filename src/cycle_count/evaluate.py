"""Score the tool against planted problems in synthetic stores, across several seeds.

Ground truth for a count event is "material": the true shelf quantity differs from the
system record at the moment of the first count by more than the class tolerance. The
tool never sees truth.csv. Three variance pipelines are compared:
  naive   first count vs the raw snapshot (no cut-off movements, no recount rule)
  cutoff  first count vs snapshot + movements posted before the count
  full    cut-off plus the recount rule (the tool's default)
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from .classify import avg_daily_usage, classify
from .generate import generate
from .kpi import kpis
from .schedule import build_schedule
from .variance import analyze, within_tolerance


def _prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": _r(p), "recall": _r(r), "f1": _r(f)}


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def evaluate_seed(seed: int, n_skus: int = 300) -> dict:
    store = generate(seed, n_skus)
    cfg, ds = store.cfg, store.dataset()
    classes = classify(ds.items, ds.usage, cfg)
    start = cfg.start
    schedule = build_schedule(
        ds.items, classes, cfg, start, ds.snapshots, avg_daily_usage(ds.items, ds.usage)
    )
    st = schedule.stats(classes)
    end = start + timedelta(days=90)
    rebuilt = [(e.day, e.sku, e.kind) for e in schedule.entries if e.day <= end]
    followed = [(e.day, e.sku, e.kind) for e in store.plan]

    truth = {(t["sku"], t["date"]): t for t in store.truth}
    material = {}
    for key, t in truth.items():
        it = ds.items[t["sku"]]
        tol = cfg.tolerance[classes[t["sku"]].abc]
        material[key] = not within_tolerance(
            Decimal(t["true_variance"]), Decimal(t["system_qty"]), it.unit_cost, tol, cfg.tolerance_mode
        )

    pipes = {"naive": (False, False), "cutoff": (True, False), "full": (True, True)}
    scores, flagged_by = {}, {}
    full = None
    for name, (mv, rc) in pipes.items():
        an = analyze(ds, classes, cfg, use_movements=mv, use_recount=rc)
        flags = {(e.sku, e.day.isoformat()): e.flagged for e in an.events}
        flagged_by[name] = flags
        tp = sum(1 for k, f in flags.items() if f and material.get(k))
        fp = sum(1 for k, f in flags.items() if f and not material.get(k))
        fn = sum(1 for k, f in flags.items() if not f and material.get(k))
        scores[name] = _prf(tp, fp, fn)
        if name == "full":
            full = an

    assert full is not None
    rec: dict[str, int] = defaultdict(int)
    for e in full.events:
        k = (e.sku, e.day.isoformat())
        if not e.recount_required:
            continue
        rec["recounts"] += 1
        m = material.get(k, False)
        rec[f"{e.resolution}|{'material' if m else 'not material'}"] += 1
    planted_errors = [k for k, t in truth.items() if t["count_error"]]
    caught = sum(
        1
        for k in planted_errors
        if flagged_by["cutoff"].get(k) and not flagged_by["full"].get(k) and not material[k]
    )
    errors_flagged_single = sum(1 for k in planted_errors if flagged_by["cutoff"].get(k) and not material[k])
    removed_fp = sum(
        1 for k in truth if flagged_by["cutoff"].get(k) and not flagged_by["full"].get(k) and not material[k]
    )
    lost_tp = sum(
        1 for k in truth if flagged_by["cutoff"].get(k) and not flagged_by["full"].get(k) and material[k]
    )

    cut_keys = [k for k, t in truth.items() if t["cutoff_moves"]]
    cut_fp_naive = sum(1 for k in cut_keys if flagged_by["naive"].get(k) and not material[k])
    cut_fp_cut = sum(1 for k in cut_keys if flagged_by["cutoff"].get(k) and not material[k])
    events = {(e.sku, e.day.isoformat()): e for e in full.events}
    mis = [k for k, t in truth.items() if t["misslot"]]
    mis_found = [k for k in mis if truth[k]["misslot_found"]]
    mis_flag = sum(1 for k in mis if events[k].misslot)
    mis_false = sum(1 for k, e in events.items() if e.misslot and not truth[k]["misslot"])

    k = kpis(full, schedule, cfg)
    cause_recall: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for key, t in truth.items():
        if not material[key]:
            continue
        for c in (t["causes"] or "none").split(";"):
            cause_recall[c][1] += 1
            cause_recall[c][0] += int(bool(flagged_by["full"].get(key)))

    return {
        "seed": seed,
        "skus": len(ds.items),
        "events": len(truth),
        "material": sum(material.values()),
        "schedule": {
            "coverage": {c: v["coverage"] for c, v in st["coverage"].items()},
            "targets": {c: v["target_per_sku"] for c, v in st["coverage"].items()},
            "skus_by_class": {c: v["skus"] for c, v in st["coverage"].items()},
            "load_mean": st["load_mean"],
            "load_max": st["load_max"],
            "load_stdev": st["load_stdev"],
            "capacity": st["capacity_per_day"],
            "overflow": st["overflow"],
            "aisles_per_day": st["aisles_per_day"],
            "triggers": st["trigger_entries"],
            "rebuild_matches_followed_plan": rebuilt == followed,
        },
        "flags": scores,
        "recount": {
            **dict(sorted(rec.items())),
            "planted_first_count_errors": len(planted_errors),
            "errors_that_broke_tolerance": errors_flagged_single,
            "errors_cleared_by_recount": caught,
            "false_flags_removed": removed_fp,
            "true_flags_lost": lost_tp,
        },
        "cutoff": {
            "events_with_moves": len(cut_keys),
            "false_flags_naive": cut_fp_naive,
            "false_flags_with_cutoff": cut_fp_cut,
        },
        "misslot": {
            "planted_events": len(mis),
            "stray_found_by_counter": len(mis_found),
            "flagged": mis_flag,
            "false_flags": mis_false,
        },
        "cause_recall": {c: {"flagged": v[0], "material": v[1]} for c, v in sorted(cause_recall.items())},
        "kpis": {
            "ira": k["overall"]["ira"],
            "value_accuracy": k["overall"]["value_accuracy"],
            "completion": k["completion"]["rate"],
            "ira_by_class": {c: v["ira"] for c, v in k["by_class"].items()},
            "recurring_skus": k["recurring_skus"],
        },
    }


def evaluate(seeds: list[int], n_skus: int = 300) -> dict:
    runs = [evaluate_seed(s, n_skus) for s in seeds]
    return {"seeds": seeds, "runs": runs}


def _fmt(x) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, float):
        return f"{x:.3f}"
    return str(x)


def to_markdown(result: dict) -> str:
    runs = result["runs"]
    lines = [
        "# Evaluation on synthetic stores",
        "",
        "All data is synthetic, made by `cycle-count generate`. One author wrote the generator and the tool,",
        "so these numbers show the tool finds what this generator plants. They are not field accuracy.",
        "",
        "## Schedule coverage (365-day plan)",
        "",
        "| Seed | SKUs A/B/C | Target A/B/C | Coverage A | Coverage B | Coverage C | Load mean/max (cap) | Load stdev | Aisles/day | Triggers | Overflow | Rebuild = followed plan |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        s = r["schedule"]
        n, t, c = s["skus_by_class"], s["targets"], s["coverage"]
        lines.append(
            f"| {r['seed']} | {n['A']}/{n['B']}/{n['C']} | {t['A']}/{t['B']}/{t['C']} | {_fmt(c['A'])} | {_fmt(c['B'])} | {_fmt(c['C'])} | "
            f"{s['load_mean']}/{s['load_max']} ({s['capacity']}) | {s['load_stdev']} | {s['aisles_per_day']} | {s['triggers']} | {s['overflow']} | "
            f"{'yes' if s['rebuild_matches_followed_plan'] else 'NO'} |"
        )
    lines += [
        "",
        "## Variance flags vs planted material discrepancies",
        "",
        "| Seed | Events | Material | Pipeline | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        for name, sc in r["flags"].items():
            lines.append(
                f"| {r['seed']} | {r['events']} | {r['material']} | {name} | {sc['tp']} | {sc['fp']} | {sc['fn']} | "
                f"{_fmt(sc['precision'])} | {_fmt(sc['recall'])} | {_fmt(sc['f1'])} |"
            )
    lines += [
        "",
        "## Recount rule",
        "",
        "| Seed | Recounts | Planted first-count errors | Errors outside tolerance | Cleared by recount | False flags removed | True flags lost | Confirmed (material / not) | Inconsistent |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        rc = r["recount"]
        inc = rc.get("inconsistent|material", 0) + rc.get("inconsistent|not material", 0)
        lines.append(
            f"| {r['seed']} | {rc.get('recounts', 0)} | {rc['planted_first_count_errors']} | {rc['errors_that_broke_tolerance']} | "
            f"{rc['errors_cleared_by_recount']} | {rc['false_flags_removed']} | {rc['true_flags_lost']} | "
            f"{rc.get('confirmed|material', 0)} / {rc.get('confirmed|not material', 0)} | {inc} |"
        )
    lines += [
        "",
        "## Cut-off and mis-slots",
        "",
        "| Seed | Events with moves in window | False flags naive | False flags with cut-off | Mis-slot events | Stray found by counter | Mis-slot flagged | Mis-slot false flags |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in runs:
        c, m = r["cutoff"], r["misslot"]
        lines.append(
            f"| {r['seed']} | {c['events_with_moves']} | {c['false_flags_naive']} | {c['false_flags_with_cutoff']} | "
            f"{m['planted_events']} | {m['stray_found_by_counter']} | {m['flagged']} | {m['false_flags']} |"
        )
    lines += [
        "",
        "## Recall by planted cause (full pipeline, material events)",
        "",
        "| Seed | Cause | Flagged / material |",
        "|---|---|---|",
    ]
    for r in runs:
        for cause, v in r["cause_recall"].items():
            lines.append(f"| {r['seed']} | {cause} | {v['flagged']} / {v['material']} |")
    lines += [
        "",
        "## KPIs the tool reports on the synthetic counts",
        "",
        "| Seed | IRA | IRA A/B/C | Value accuracy | Completion | Recurring SKUs |",
        "|---|---|---|---|---|---|",
    ]
    for r in runs:
        k = r["kpis"]
        b = k["ira_by_class"]
        lines.append(
            f"| {r['seed']} | {_fmt(k['ira'])} | {_fmt(b['A'])}/{_fmt(b['B'])}/{_fmt(b['C'])} | {_fmt(k['value_accuracy'])} | "
            f"{_fmt(k['completion'])} | {k['recurring_skus']} |"
        )
    return "\n".join(lines) + "\n"
