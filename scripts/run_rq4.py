"""RQ4 runner: personal line -> risk-controlled gate -> compare policies -> (optional) decisions.csv

Reads  handoff/scores.csv and handoff/windows.parquet (real data, no mocks).
Writes results/rq4/rq4_per_person.csv, rq4_summary.csv, rq4_alpha_sweep.csv   (all columns)
       handoff/decisions.csv only with --write-decisions   (B -> C contract)

Usage:
  python scripts/run_rq4.py
  python scripts/run_rq4.py --write-decisions --alpha-main 0.05 --alpha-watch 0.10
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

from src.common import io
from src.common.config import ROOT, set_seeds
from src.reliability.baseline import adjust_scores
from src.reliability.risk_gate import (ALPHAS, evaluate, make_decisions, prepare, summarise,
                                       sweep_alphas)


def _pct(x, d=0):
    return "-" if pd.isna(x) else f"{100 * x:.{d}f}%"


def _table(summary, names, n_people, show_caught=True):
    """A small, readable table: only the columns that matter, as percentages."""
    rows = []
    for name in names:
        hit = summary[summary["policy"] == name]
        if hit.empty:
            continue
        r = hit.iloc[0]
        over = r["people_over_alpha"]
        rows.append({
            "Policy": name,
            "False alarms (avg)": _pct(r["mean_false_alarm"], 1),
            "False alarms (worst person)": _pct(r["worst_false_alarm"], 0),
            "Stress caught (avg)": _pct(r["mean_stress_caught"], 0) if show_caught else "n/a",
            "Episodes with a nudge": _pct(r["mean_episode_caught"], 0),
            "People over target": "-" if pd.isna(over) else f"{int(over)}/{n_people}",
        })
    return pd.DataFrame(rows).to_string(index=False, justify="left")


def _print_report(summary, per_person, args):
    n_people = per_person["subject_id"].nunique()
    gate = lambda a: f"gate {a:.0%}"                                        # noqa: E731
    persist = lambda a: f"gate {a:.0%} + {args.persist} in a row"           # noqa: E731
    gap = lambda a: f"{persist(a)} + {args.cooldown_min:g} min gap"         # noqa: E731

    main = ["always nudge", "one line (0.5)", "personal line",
            gate(args.alpha_main), persist(args.alpha_main)]
    sens = [f(a) for a in args.alphas for f in (gate, persist)]
    gaps = [gap(a) for a in args.alphas]

    print(f"\n[rq4] split={args.split} sensors={args.sensor_config} "
          f"({n_people} people, graded windows only; first 10 windows of each person skipped)")
    print("\n=== 1. MAIN COMPARISON ===")
    print(_table(summary, main, n_people))
    print("\n=== 2. SENSITIVITY: different alpha (the target false-alarm rate) ===")
    print(_table(summary, sens, n_people))
    print(f"\n=== 3. WITH A {args.cooldown_min:g}-MINUTE QUIET GAP (read with care) ===")
    print(_table(summary, gaps, n_people, show_caught=False))
    print("\nHow to read:")
    print("  False alarms   = share of calm windows that got a nudge (lower is better)")
    print("  Stress caught  = share of stressed windows that got a nudge (higher is better)")
    print("  Episodes       = share of stress episodes with at least one nudge")
    print("  People over    = people whose false-alarm rate is above the target alpha")
    print("  Table 3: only one nudge is allowed per gap, so 'stress caught' is not meaningful there;")
    print("  WESAD sessions are ~100 min with a single stress episode, so an early false nudge")
    print("  can block the real one. Use 'Episodes with a nudge' for that table.")


def main():
    p = argparse.ArgumentParser(description="RQ4: risk-controlled gate vs always-nudge")
    p.add_argument("--split", default="loso")
    p.add_argument("--sensor-config", default="all")
    p.add_argument("--alphas", type=float, nargs="+", default=list(ALPHAS))
    p.add_argument("--alpha-main", type=float, default=0.05, help="alpha for decisions.csv")
    p.add_argument("--alpha-watch", type=float, default=0.10, help="looser alpha for the watch zone")
    p.add_argument("--persist", type=int, default=2, help="consecutive windows above tau needed")
    p.add_argument("--cooldown-min", type=float, default=60.0, help="minutes of quiet after a nudge")
    p.add_argument("--out", default="results/rq4")
    p.add_argument("--write-decisions", action="store_true")
    args = p.parse_args()

    set_seeds()
    scores = io.read_table("scores")
    scores = scores[(scores["split"] == args.split) & (scores["sensor_config"] == args.sensor_config)]
    if scores.empty:
        raise SystemExit(f"No scores for split={args.split} sensor_config={args.sensor_config}")
    scores = scores.reset_index(drop=True)
    windows = io.read_table("windows")

    adjusted = adjust_scores(scores, mode="label-free")      # RQ3 personal line, no labels used
    df = prepare(adjusted, windows)
    assert len(df) == len(scores), "merge with windows.parquet changed the number of rows"

    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)

    per_person = evaluate(df, alphas=args.alphas, persist=args.persist, cooldown_min=args.cooldown_min)
    summary = summarise(per_person)
    sweep = sweep_alphas(df, np.round(np.arange(0.01, 0.31, 0.01), 2))
    per_person.to_csv(out / "rq4_per_person.csv", index=False)
    summary.to_csv(out / "rq4_summary.csv", index=False)
    sweep.to_csv(out / "rq4_alpha_sweep.csv", index=False)

    _print_report(summary, per_person, args)
    print(f"\n[rq4] full numbers (all columns) -> {out}")

    if args.write_decisions:
        dec = make_decisions(df, args.alpha_main, args.alpha_watch, args.persist, args.cooldown_min)
        path = io.write_table(dec, "decisions")
        print(f"[rq4] decisions: {dec['decision'].value_counts().to_dict()}  -> {path}")


if __name__ == "__main__":
    main()