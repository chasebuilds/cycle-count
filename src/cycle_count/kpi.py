"""Inventory record accuracy (IRA), value accuracy and schedule completion, overall and over time.

IRA = share of count events whose final, verified count is within the class tolerance of
the system record. Events still waiting on a recount, or with two disagreeing counts,
count as inaccurate. Value accuracy = 1 - sum(|variance value|) / sum(record value).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from .config import Config
from .core import ZERO
from .schedule import Schedule
from .variance import Analysis, Event


def _ratio(num: int | Decimal, den: int | Decimal) -> float | None:
    return round(float(Decimal(num) / Decimal(den)), 4) if den else None


def period_start(d: date, period: str) -> date:
    if period == "month":
        return d.replace(day=1)
    return d - timedelta(days=d.weekday())


def accuracy(events: list[Event]) -> dict:
    n = len(events)
    ok = sum(1 for e in events if not e.flagged)
    rec = sum((abs(e.expected_value) for e in events), ZERO)
    gross = sum((abs(e.variance_value) for e in events), ZERO)
    net = sum((e.variance_value for e in events), ZERO)
    return {
        "events": n,
        "accurate": ok,
        "ira": _ratio(ok, n),
        "record_value": rec,
        "gross_variance_value": gross,
        "net_variance_value": net,
        "value_accuracy": round(1 - float(gross / rec), 4) if rec else None,
        "net_value_accuracy": round(1 - float(abs(net) / rec), 4) if rec else None,
    }


def completion(
    events: list[Event], schedule: Schedule | None, cfg: Config, through: date | None = None
) -> dict:
    if schedule is None or not events:
        return {"scheduled": 0, "completed": 0, "rate": None, "unscheduled_counts": 0, "missed": []}
    last = through or max(e.day for e in events)
    counted: dict[str, list[date]] = defaultdict(list)
    for e in events:
        counted[e.sku].append(e.day)
    w = cfg.completion_window_days
    due = [x for x in schedule.entries if x.day <= last]
    done = [x for x in due if any(abs((d - x.day).days) <= w for d in counted.get(x.sku, ()))]
    sched_days: dict[str, list[date]] = defaultdict(list)
    for x in schedule.entries:
        sched_days[x.sku].append(x.day)
    unscheduled = sum(
        1 for e in events if not any(abs((d - e.day).days) <= w for d in sched_days.get(e.sku, ()))
    )
    done_ids = {id(x) for x in done}
    missed = [
        {"day": x.day.isoformat(), "sku": x.sku, "location": x.location, "abc": x.abc, "reason": x.reason}
        for x in due
        if id(x) not in done_ids
    ]
    return {
        "scheduled": len(due),
        "completed": len(done),
        "rate": _ratio(len(done), len(due)),
        "unscheduled_counts": unscheduled,
        "through": last.isoformat(),
        "missed": missed,
    }


def kpis(analysis: Analysis, schedule: Schedule | None, cfg: Config) -> dict:
    events = analysis.events
    overall = accuracy(events)
    by_class = {c: accuracy([e for e in events if e.abc == c]) for c in "ABC"}
    comp = completion(events, schedule, cfg)

    trend = []
    groups: dict[date, list[Event]] = defaultdict(list)
    for e in events:
        groups[period_start(e.day, cfg.trend_period)].append(e)
    sched_groups: dict[date, list] = defaultdict(list)
    if schedule is not None and events:
        last = max(e.day for e in events)
        for x in schedule.entries:
            if x.day <= last:
                sched_groups[period_start(x.day, cfg.trend_period)].append(x)
    counted: dict[str, list[date]] = defaultdict(list)
    for e in events:
        counted[e.sku].append(e.day)
    w = cfg.completion_window_days
    for p in sorted(set(groups) | set(sched_groups)):
        evs = groups.get(p, [])
        acc = accuracy(evs)
        due = sched_groups.get(p, [])
        done = sum(1 for x in due if any(abs((d - x.day).days) <= w for d in counted.get(x.sku, ())))
        row = {
            "period": p.isoformat(),
            "events": acc["events"],
            "ira": acc["ira"],
            "value_accuracy": acc["value_accuracy"],
            "scheduled": len(due),
            "completed": done,
            "completion": _ratio(done, len(due)),
        }
        for c in "ABC":
            row[f"ira_{c}"] = accuracy([e for e in evs if e.abc == c])["ira"]
        trend.append(row)
    return {
        "overall": overall,
        "by_class": by_class,
        "completion": {k: v for k, v in comp.items() if k != "missed"},
        "missed": comp["missed"],
        "trend": trend,
        "resolutions": analysis.resolutions,
        "flagged": sum(1 for e in events if e.flagged),
        "misslots": sum(1 for e in events if e.misslot),
        "cutoff_events": sum(1 for e in events if e.cutoff != "none"),
        "cutoff_explained": sum(1 for e in events if e.cutoff_explains),
        "recurring_skus": len(analysis.recurring),
        "adjustments": len(analysis.journal),
        "adjustments_needing_approval": sum(1 for j in analysis.journal if j["status"] != "approved"),
        "shrink_value": sum((j["value"] for j in analysis.journal if j["value"] < 0), ZERO),
        "gain_value": sum((j["value"] for j in analysis.journal if j["value"] > 0), ZERO),
    }
