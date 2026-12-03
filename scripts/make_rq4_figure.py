"""RQ4 figure: how the target alpha behaves. Reads results/rq4/rq4_alpha_sweep.csv."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.common.config import ROOT
from src.recommender.figures import use_style

BLUE, ORANGE, AQUA, INK2 = "#2a78d6", "#eb6834", "#1baf7a", "#52514e"


def main():
    use_style()
    sweep = pd.read_csv(ROOT / "results" / "rq4" / "rq4_alpha_sweep.csv")
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))

    ax = axes[0]
    ax.plot(sweep["alpha"], sweep["alpha"], color=INK2, ls="--", lw=1, label="target (alpha)")
    ax.plot(sweep["alpha"], sweep["mean_false_alarm"], color=BLUE, lw=2, marker="o", ms=4,
            label="average person")
    ax.plot(sweep["alpha"], sweep["worst_false_alarm"], color=ORANGE, lw=2, marker="o", ms=4,
            label="worst person")
    ax.set_xlabel("target false-alarm rate (alpha)")
    ax.set_ylabel("achieved share of calm windows nudged")
    ax.set_title("Does the gate keep its promise?")
    ax.legend(frameon=False, fontsize=9)

    ax = axes[1]
    ax.plot(sweep["alpha"], sweep["mean_stress_caught"], color=BLUE, lw=2, marker="o", ms=4,
            label="average person")
    ax.plot(sweep["alpha"], sweep["worst_stress_caught"], color=ORANGE, lw=2, marker="o", ms=4,
            label="worst person")
    ax.set_xlabel("target false-alarm rate (alpha)")
    ax.set_ylabel("share of stressed windows nudged")
    ax.set_title("What it costs in stress caught")
    ax.legend(frameon=False, fontsize=9)

    fig.suptitle("RQ4: risk-controlled gate, alpha sweep (fair test, all sensors)", y=1.02)
    out = ROOT / "results" / "rq4" / "fig7_rq4_alpha_sweep.png"
    fig.savefig(out, bbox_inches="tight")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()