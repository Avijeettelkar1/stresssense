"""RQ4 follow-up: check act/watch/none against labels, then apply a nudge budget.

Reads handoff/decisions.csv and handoff/scores.csv (labels). Run:
  python scripts/rq4_decisions_report.py --gap-min 30 --max-per-session 4
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from src.common.config import ROOT

STEP_MIN = 0.5   # windows start every 30 s
WARMUP = 10


def load(split: str, cfg: str) -> pd.DataFrame:
    dec = pd.read_csv(ROOT / "handoff" / "decisions.csv")
    sc = pd.read_csv(ROOT / "handoff" / "scores.csv")
    sc = sc[(sc["split"] == split) & (sc["sensor_config"] == cfg)]
    sc = sc[["subject_id", "window_id", "label"]]
    df = dec.merge(sc, on=["subject_id", "window_id"], how="inner")
    if len(df) != len(dec):
        print(f"[warn] {len(dec) - len(df)} decision rows had no label match")
    df = df.sort_values(["subject_id", "window_id"]).reset_index(drop=True)
    df["order"] = df.groupby("subject_id").cumcount()
    return df[df["order"] >= WARMUP].copy()          # graded windows only


def stress_soon(df: pd.DataFrame, k: int) -> pd.Series:
    def f(s):
        return pd.concat([s.shift(-i) for i in range(1, k + 1)], axis=1).max(axis=1)
    return df.groupby("subject_id")["label"].transform(f).fillna(0)


def apply_budget(df: pd.DataFrame, gap_min: float, max_n: int) -> pd.Series:
    kept = pd.Series(False, index=df.index)
    for _, g in df.groupby("subject_id"):
        last, n = -10**9, 0
        for idx, o, d in zip(g.index, g["order"], g["decision"]):
            if d == "act" and (o - last) * STEP_MIN >= gap_min and n < max_n:
                kept[idx] = True
                last, n = o, n + 1
    return kept


def episodes_caught(g: pd.DataFrame, flag: pd.Series) -> tuple[int, int]:
    total = caught = 0
    run = False
    hit = False
    for lab, f in zip(g["label"], flag.loc[g.index]):
        if lab == 1:
            if not run:
                run, hit = True, False
                total += 1
            hit = hit or bool(f)
        elif run:
            run = False
            caught += int(hit)
    if run:
        caught += int(hit)
    return total, caught


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--split", default="loso")
    p.add_argument("--sensor-config", default="all")
    p.add_argument("--soon", type=int, default=4, help="windows ahead for the watch check")
    p.add_argument("--gap-min", type=float, default=30.0)
    p.add_argument("--max-per-session", type=int, default=4)
    a = p.parse_args()

    df = load(a.split, a.sensor_config)

    # Table A: what each decision looks like against the labels
    print("\nA. Decisions vs labels (graded windows)")
    rows = []
    for d, g in df.groupby("decision"):
        rows.append({"decision": d, "windows": len(g),
                     "calm %": round(100 * (g["label"] == 0).mean(), 1),
                     "stress %": round(100 * (g["label"] == 1).mean(), 1)})
    print(pd.DataFrame(rows).to_string(index=False))

    # Table B: do watch windows lead to stress soon?
    df["soon"] = stress_soon(df, a.soon)
    calm = df[df["label"] == 0]
    print(f"\nB. Calm windows: stress starts within {a.soon} windows ({a.soon * STEP_MIN:g} min)?")
    rows = []
    for d, g in calm.groupby("decision"):
        rows.append({"decision": d, "calm windows": len(g),
                     "stress soon %": round(100 * g["soon"].mean(), 1)})
    print(pd.DataFrame(rows).to_string(index=False))

    # Table C: raw act flags vs after gap and per-session cap
    df["raw"] = df["decision"] == "act"
    df["kept"] = apply_budget(df, a.gap_min, a.max_per_session)
    print(f"\nC. Per person: raw act flags vs delivered "
          f"(gap {a.gap_min:g} min, max {a.max_per_session} per session)")
    rows = []
    for sid, g in df.groupby("subject_id"):
        ep, ep_hit = episodes_caught(g, df["kept"])
        rows.append({"person": sid,
                     "raw flags": int(g["raw"].sum()),
                     "delivered": int(g["kept"].sum()),
                     "false delivered": int((g["kept"] & (g["label"] == 0)).sum()),
                     "stress episodes": ep, "episodes caught": ep_hit})
    out = pd.DataFrame(rows)
    print(out.to_string(index=False))
    print(f"\nTotals: raw {out['raw flags'].sum()}, delivered {out['delivered'].sum()}, "
          f"false delivered {out['false delivered'].sum()}, "
          f"episodes caught {out['episodes caught'].sum()} of {out['stress episodes'].sum()}")

    res = ROOT / "results" / "rq4"
    res.mkdir(parents=True, exist_ok=True)
    out.to_csv(res / "rq4_budget_per_person.csv", index=False)


if __name__ == "__main__":
    main()