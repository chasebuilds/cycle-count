import json
import re
from pathlib import Path

import pytest

from cycle_count.cli import main
from cycle_count.evaluate import evaluate_seed, to_markdown
from cycle_count.generate import generate

ROOT = Path(__file__).resolve().parents[1]


def test_generator_is_deterministic():
    a, b = generate(7, 60, count_days=20), generate(7, 60, count_days=20)
    assert a.counts == b.counts and a.movements == b.movements and a.truth == b.truth
    assert generate(8, 60, count_days=20).counts != a.counts
    shrink = {i.category for i in a.items.values()}
    assert "Small Electronics" in shrink


def test_eval_seed_scores():
    r = evaluate_seed(1, 120)
    s = r["schedule"]
    assert s["rebuild_matches_followed_plan"]
    assert all(v == 1.0 for v in s["coverage"].values())
    f = r["flags"]
    assert f["full"]["precision"] >= f["cutoff"]["precision"] >= f["naive"]["precision"]
    assert f["full"]["recall"] >= 0.8
    md = to_markdown({"seeds": [1], "runs": [r]})
    assert "synthetic" in md and "| 1 |" in md


def test_cli_generate_analyze_sheets(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    syn, out = tmp_path / "syn", tmp_path / "out"
    assert main(["generate", "--seed", "3", "--skus", "60", "--days", "21", "--out", str(syn)]) == 0
    assert main(["analyze", "--data", str(syn), "--out", str(out)]) == 0
    for name in (
        "variance.csv",
        "journal.csv",
        "kpi_trend.csv",
        "report.json",
        "dashboard.html",
        "schedule.csv",
    ):
        assert (out / name).exists(), name
    assert main(["sheets", "--data", str(syn), "--blind", "--out", str(tmp_path / "sh")]) == 0
    assert main(["classify", "--data", str(syn), "--out", str(tmp_path / "cl")]) == 0
    assert main(["schedule", "--data", str(syn), "--out", str(tmp_path / "sc")]) == 0
    printed = capsys.readouterr().out
    assert str(tmp_path) not in printed

    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["summary"]["inputs"]["items"] == "items.csv"
    dash = (out / "dashboard.html").read_text(encoding="utf-8")
    assert not re.search(r"""(src|href)\s*=\s*["']?https?:""", dash)
    assert "@import" not in dash and "fonts.googleapis" not in dash
    assert "prefers-color-scheme: dark" in dash
    em = chr(0x2014)
    home = str(Path.home())
    for p in out.iterdir():
        if p.suffix in (".csv", ".json", ".html"):
            text = p.read_text(encoding="utf-8")
            assert em not in text, p.name
            assert str(tmp_path) not in text and home not in text, p.name


def test_cli_reports_input_errors(tmp_path, capsys):
    bad = tmp_path / "items.csv"
    bad.write_text("sku,cost\nA,1\n", encoding="utf-8")
    assert main(["classify", "--items", str(bad), "--usage", str(bad), "--out", str(tmp_path / "o")]) == 2
    assert "location" in capsys.readouterr().err


@pytest.mark.parametrize("pattern", [chr(0x2014), "C:" + "\\" + "Users", "/home/" + "chay"])
def test_repo_has_no_banned_text(pattern):
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or any(
            part in {".git", "__pycache__", ".pytest_cache", ".ruff_cache", "out", "build"}
            for part in p.parts
        ):
            continue
        if p.suffix.lower() not in {
            ".py",
            ".md",
            ".toml",
            ".yml",
            ".yaml",
            ".txt",
            ".html",
            ".cfg",
            ".csv",
            "",
        }:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if pattern in text:
            hits.append(p.relative_to(ROOT).as_posix())
    assert hits == []


def test_example_shop_runs_with_mapped_headers(tmp_path):
    from cycle_count.config import load_config
    from cycle_count.pipeline import run
    from cycle_count.readers import find_file, load_dataset

    folder = ROOT / "examples" / "small-shop"
    cfg = load_config(folder / "config.toml")
    paths = {k: find_file(folder, k) for k in ("items", "usage", "snapshots", "counts", "movements")}
    res = run(load_dataset(paths, cfg.columns), cfg)
    ev = {e.sku: e for e in res.analysis.events}
    assert ev["EL-202"].cutoff_explains and ev["EL-202"].resolution == "match"
    assert ev["EL-201"].misslot and ev["EL-201"].found_at == "03-02-1"
    assert ev["HW-102"].resolution == "count error"
    assert ev["HW-101"].resolution == "confirmed" and ev["HW-101"].adjust_qty == -3
    assert ev["GD-301"].negative_record
    assert res.kpis["overall"]["ira"] == round(4 / 6, 4)
