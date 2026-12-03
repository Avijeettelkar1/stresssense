"""RQ4 explainer figures -> results/rq4/fig8_per_person.png and fig9_timelines.png

Run AFTER scripts/run_rq4.py (it reads results/rq4/rq4_per_person.csv).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.common import io
from src.common.config import ROOT
from src.recommender.figures import use_style
from src.reliability.baseline import WARMUP, adjust_scores
from src.reliability.risk_gate import loo_thresholds, prepare, run_policy

ALPHA, PERSIST = 0.05, 2
SHOW = ["S11", "S14", "S9", "S6"]          # people drawn in the timeline figure
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#d3d1c7"
OUT = ROOT / "results" / "rq4"


def fig_per_person(pp):
    gate_name = f"gate {ALPHA:.0%} + {PERSIST} in a row"
    personal = pp[pp["policy"] == "personal line"].set_index("subject_id")
    gate = pp[pp["policy"] == gate_name].set_index("subject_id")
    order = personal["false_alarm_rate"].sort_values().index
    y = np.arange(len(order))

    fig, axes = plt.subplots(1, 2, figsize=(11, 6), sharey=True)
    for ax, col, title in [(axes[0], "false_alarm_rate", "False alarms: calm minutes that got a nudge"),
                           (axes[1], "stress_caught", "Stress caught: stressed minutes that got a nudge")]:
        a = personal.loc[order, col].to_numpy()
        b = gate.loc[order, col].to_numpy()
        for i in range(len(order)):
            ax.plot([a[i], b[i]], [i, i], color=GRID, lw=2.5, zorder=1)
        ax.scatter(a, y, s=45, color=BLUE, zorder=3, label="personal line (RQ3)")
        ax.scatter(b, y, s=45, color=ORANGE, zorder=3, label=gate_name)
        ax.set_yticks(y, order)
        ax.set_title(title, fontsize=11)
        ax.set_xlim(-0.02, 1.02)
    axes[0].axvline(ALPHA, color=INK2, ls="--", lw=1)
    axes[0].text(ALPHA + 0.01, len(order) - 0.6, "target 5%", fontsize=8, color=INK2)
    axes[0].legend(loc="lower right", frameon=False, fontsize=9)
    fig.suptitle("RQ4: each dot is one person; the line shows what the gate changed", y=0.98)
    fig.savefig(OUT / "fig8_per_person.png", bbox_inches="tight")
    print(f"wrote {OUT / 'fig8_per_person.png'}")


def fig_timelines(df, thr, flags):
    people = [s for s in SHOW if s in set(df["subject_id"])]
    fig, axes = plt.subplots(len(people), 1, figsize=(11, 2.9 * len(people)), sharex=False)
    axes = np.atleast_1d(axes)
    for ax, s in zip(axes, people):
        g = df[df["subject_id"] == s]
        x = g["order"].to_numpy()
        yv = g["adjusted_score"].to_numpy()
        lab = g["label"].to_numpy()
        nud = flags.loc[g.index].to_numpy(dtype=bool)
        graded = g["graded"].to_numpy()

        ax.axvspan(-0.5, WARMUP - 0.5, color=GRID, alpha=0.6, lw=0)
        ax.scatter(x[lab == 0], yv[lab == 0], s=16, color=BLUE, label="calm minute", zorder=3)
        ax.scatter(x[lab == 1], yv[lab == 1], s=16, color=ORANGE, label="stressed minute", zorder=3)
        ax.axhline(0.5, color=INK2, ls="--", lw=1)
        ax.axhline(thr[s], color=AQUA, lw=1.6)
        ax.scatter(x[nud], np.full(int(nud.sum()), 1.07), marker="v", s=36, color=INK,
                   clip_on=False, label="nudge delivered", zorder=4)
        ax.text(x.max(), 0.5, " personal line", fontsize=8, color=INK2, va="bottom", ha="right")
        ax.text(x.max(), thr[s], f" gate threshold ({thr[s]:.2f})", fontsize=8, color=AQUA,
                va="bottom", ha="right")
        calm_g, stress_g = graded & (lab == 0), graded & (lab == 1)
        fa = (nud & calm_g).sum()
        ax.set_title(f"{s}:  {int(fa)} false nudges in {int(calm_g.sum())} calm minutes;  "
                     f"nudges in {int((nud & stress_g).sum())} of {int(stress_g.sum())} stressed minutes",
                     fontsize=10, loc="left", pad=14)
        ax.set_ylim(-0.03, 1.03)
        ax.set_ylabel("adjusted score")
    axes[-1].set_xlabel("minute of the recording (window number; grey = warm-up, not graded)")
    axes[0].legend(loc="center left", frameon=False, fontsize=8, ncol=1, bbox_to_anchor=(1.0, 0.5))
    fig.suptitle(f"RQ4: gate {ALPHA:.0%} + {PERSIST} in a row, person by person", y=1.0)
    fig.tight_layout()
    fig.savefig(OUT / "fig9_timelines.png", bbox_inches="tight")
    print(f"wrote {OUT / 'fig9_timelines.png'}")


def main():
    use_style()
    OUT.mkdir(parents=True, exist_ok=True)
    pp = pd.read_csv(OUT / "rq4_per_person.csv")
    fig_per_person(pp)

    scores = io.read_table("scores")
    scores = scores[(scores["split"] == "loso") & (scores["sensor_config"] == "all")].reset_index(drop=True)
    df = prepare(adjust_scores(scores, mode="label-free"), io.read_table("windows"))
    thr = loo_thresholds(df, ALPHA)
    flags = run_policy(df, "gate", thr, persist=PERSIST)
    fig_timelines(df, thr, flags)


if __name__ == "__main__":
    main()