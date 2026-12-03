"""Risk-controlled gate (RQ4). Owner: B.

Question: can we cut unnecessary nudges (false alarms) without losing the stress we catch?

The gate acts only when a person's ADJUSTED score (RQ3 personal line; 0.5 = on the line) is
strictly above a threshold tau. tau is NOT typed in. For each person it is computed from the OTHER
people's calm windows with the Conformal Risk Control rule (Angelopoulos et al., ICLR 2024):

    k   = ceil((n + 1) * (1 - alpha))        n = number of other people's calm windows
    tau = the k-th smallest of their adjusted scores   (no k-th score -> never act)

For a new calm window exchangeable with those, P(score > tau) <= alpha. Windows overlap and come
in runs from one person, so this is an approximate guarantee, and we check it per person.

Optional rules for a realistic nudge budget:
  persist   : act only after `persist` consecutive windows above tau (a laugh is a blip)
  cooldown  : after a nudge, stay quiet for `cooldown_min` minutes
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from src.reliability.baseline import GLOBAL_THRESHOLD, WARMUP, adjust_scores  # noqa: F401

STEP_SEC = 30.0                 # windows start every 30 s (60 s windows, 50% overlap)
ALPHAS = (0.02, 0.05, 0.10)
PERSONAL_LINE = 0.5             # adjusted_score == 0.5 means "exactly on the personal line"


# --------------------------------------------------------------------------------------------
# The threshold rule
# --------------------------------------------------------------------------------------------
def conformal_threshold(calm_scores, alpha: float) -> float:
    """k-th smallest calm score, k = ceil((n+1)(1-alpha)). inf if there are too few scores."""
    a = np.sort(np.asarray(calm_scores, dtype=float))
    n = len(a)
    if n == 0:
        return float("inf")
    k = math.ceil((n + 1) * (1 - alpha))
    if k > n:
        return float("inf")
    return float(a[k - 1])


def prepare(adjusted_df: pd.DataFrame, windows_df: pd.DataFrame, warmup: int = WARMUP) -> pd.DataFrame:
    """Adjusted scores + window start times, sorted, with a `graded` flag (after warm-up)."""
    keys = ["subject_id", "window_id"]
    df = adjusted_df.merge(windows_df[keys + ["t_start"]], on=keys, how="left")
    if df["t_start"].isna().any():
        raise ValueError("some scored windows have no t_start in windows.parquet")
    df = df.sort_values(keys).reset_index(drop=True)
    df["order"] = df.groupby("subject_id").cumcount()
    df["graded"] = df["order"] >= warmup
    return df


def loo_thresholds(df: pd.DataFrame, alpha: float) -> dict:
    """{person: tau}, each computed from the OTHER people's graded calm windows only."""
    calm = df[df["graded"] & (df["label"] == 0)]
    out = {}
    for s in sorted(df["subject_id"].unique()):
        others = calm.loc[calm["subject_id"] != s, "adjusted_score"].to_numpy()
        out[s] = conformal_threshold(others, alpha)
    return out


# --------------------------------------------------------------------------------------------
# Rules on top of the threshold
# --------------------------------------------------------------------------------------------
def require_consecutive(flag, n: int) -> np.ndarray:
    """True only where the last `n` windows were all True."""
    flag = np.asarray(flag, dtype=bool)
    if n <= 1:
        return flag.copy()
    out = np.zeros(len(flag), dtype=bool)
    run = 0
    for i, f in enumerate(flag):
        run = run + 1 if f else 0
        out[i] = run >= n
    return out


def apply_cooldown(flag, t_start, cooldown_sec: float) -> np.ndarray:
    """Keep a nudge only if the previous kept nudge was at least `cooldown_sec` seconds earlier."""
    flag = np.asarray(flag, dtype=bool)
    out = np.zeros(len(flag), dtype=bool)
    last = -math.inf
    for i, (f, t) in enumerate(zip(flag, t_start)):
        if f and (t - last) >= cooldown_sec:
            out[i] = True
            last = t
    return out


def run_policy(df: pd.DataFrame, kind: str, thr: dict | None = None, persist: int = 1,
               cooldown_min: float = 0.0) -> pd.Series:
    """True/False 'nudge delivered' for every window. kind: always | global | personal | gate."""
    flags = pd.Series(False, index=df.index)
    for s, g in df.groupby("subject_id", sort=False):
        if kind == "always":
            f = np.ones(len(g), dtype=bool)
        elif kind == "global":
            f = g["score"].to_numpy(dtype=float) >= GLOBAL_THRESHOLD
        elif kind == "personal":
            f = g["adjusted_score"].to_numpy(dtype=float) >= PERSONAL_LINE
        elif kind == "gate":
            f = g["adjusted_score"].to_numpy(dtype=float) > thr[s]
        else:
            raise ValueError(f"unknown policy kind {kind!r}")
        f = require_consecutive(f, persist)
        if cooldown_min > 0:
            f = apply_cooldown(f, g["t_start"].to_numpy(dtype=float), cooldown_min * 60.0)
        flags.loc[g.index] = f
    return flags


# --------------------------------------------------------------------------------------------
# Grading
# --------------------------------------------------------------------------------------------
def _runs(mask) -> list:
    """[(start, end)] of consecutive True values (end exclusive)."""
    runs, start = [], None
    for i, m in enumerate(mask):
        if m and start is None:
            start = i
        if (not m) and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(mask)))
    return runs


def person_metrics(y: np.ndarray, act: np.ndarray) -> dict:
    """One person's grades. y = 1 stressed / 0 calm; act = nudge delivered (graded windows only)."""
    y = np.asarray(y, dtype=int)
    act = np.asarray(act, dtype=bool)
    n_calm, n_stress = int((y == 0).sum()), int((y == 1).sum())
    far = float((act & (y == 0)).sum() / n_calm) if n_calm else np.nan
    caught = float((act & (y == 1)).sum() / n_stress) if n_stress else np.nan
    episodes = _runs(y == 1)
    ep = float(np.mean([act[a:b].any() for a, b in episodes])) if episodes else np.nan
    hours = len(y) * STEP_SEC / 3600.0
    return {"n": len(y), "n_calm": n_calm, "n_stress": n_stress,
            "nudges": int(act.sum()),
            "nudges_per_hour": float(act.sum() / hours),
            "false_alarm_rate": far,          # share of calm windows that got a nudge
            "stress_caught": caught,          # share of stressed windows that got a nudge
            "episode_caught": ep,             # share of stress episodes with at least 1 nudge
            "balanced_acc": (caught + (1 - far)) / 2.0}


def _graded_rows(df: pd.DataFrame, flags: pd.Series, policy: str, alpha) -> list:
    rows = []
    for s, g in df[df["graded"]].groupby("subject_id", sort=False):
        act = flags.loc[g.index].to_numpy(dtype=bool)
        rows.append({"subject_id": s, "policy": policy, "alpha": alpha,
                     **person_metrics(g["label"].to_numpy(dtype=int), act)})
    return rows


def evaluate(df: pd.DataFrame, alphas=ALPHAS, persist: int = 2, cooldown_min: float = 60.0) -> pd.DataFrame:
    """One row per (person, policy). Policies: always nudge, one line, personal line, gates."""
    rows = []
    rows += _graded_rows(df, run_policy(df, "always"), "always nudge", np.nan)
    rows += _graded_rows(df, run_policy(df, "global"), "one line (0.5)", np.nan)
    rows += _graded_rows(df, run_policy(df, "personal"), "personal line", np.nan)
    for a in alphas:
        thr = loo_thresholds(df, a)
        name = f"gate {a:.0%}"
        rows += _graded_rows(df, run_policy(df, "gate", thr), name, a)
        rows += _graded_rows(df, run_policy(df, "gate", thr, persist=persist),
                             f"{name} + {persist} in a row", a)
        rows += _graded_rows(df, run_policy(df, "gate", thr, persist=persist, cooldown_min=cooldown_min),
                             f"{name} + {persist} in a row + {cooldown_min:g} min gap", a)
    return pd.DataFrame(rows)


def summarise(per_person: pd.DataFrame) -> pd.DataFrame:
    """Average person and worst person per policy (the RQ4 headline table)."""
    over = (per_person["false_alarm_rate"] > per_person["alpha"]).groupby(per_person["policy"], sort=False).sum()
    g = per_person.groupby("policy", sort=False)
    out = g.agg(alpha=("alpha", "first"),
                mean_false_alarm=("false_alarm_rate", "mean"),
                worst_false_alarm=("false_alarm_rate", "max"),
                mean_stress_caught=("stress_caught", "mean"),
                worst_stress_caught=("stress_caught", "min"),
                mean_episode_caught=("episode_caught", "mean"),
                mean_nudges_per_hour=("nudges_per_hour", "mean"),
                max_nudges_per_hour=("nudges_per_hour", "max"),
                mean_bal_acc=("balanced_acc", "mean"),
                worst_bal_acc=("balanced_acc", "min")).reset_index()
    out["people_over_alpha"] = out["policy"].map(over).where(out["alpha"].notna())
    return out


def sweep_alphas(df: pd.DataFrame, alphas) -> pd.DataFrame:
    """Plain gate (no extra rules) for many alphas: the supporting curve for choosing alpha."""
    rows = []
    for a in alphas:
        flags = run_policy(df, "gate", loo_thresholds(df, a))
        pm = pd.DataFrame(_graded_rows(df, flags, "gate", a))
        rows.append({"alpha": a,
                     "mean_false_alarm": pm["false_alarm_rate"].mean(),
                     "worst_false_alarm": pm["false_alarm_rate"].max(),
                     "mean_stress_caught": pm["stress_caught"].mean(),
                     "worst_stress_caught": pm["stress_caught"].min(),
                     "mean_nudges_per_hour": pm["nudges_per_hour"].mean()})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------------
# decisions.csv for C (contract: subject_id, window_id, decision, adjusted_score, threshold, nudge_rate)
# --------------------------------------------------------------------------------------------
def make_decisions(df: pd.DataFrame, alpha: float, alpha_watch: float, persist: int,
                   cooldown_min: float) -> pd.DataFrame:
    """act = nudge delivered; watch = above the looser threshold but no nudge delivered; none."""
    thr = loo_thresholds(df, alpha)
    thr_watch = loo_thresholds(df, alpha_watch)
    act = run_policy(df, "gate", thr, persist=persist, cooldown_min=cooldown_min)
    above_watch = df["adjusted_score"] > df["subject_id"].map(thr_watch)
    decision = np.where(act, "act", np.where(above_watch, "watch", "none"))
    running = act.astype(int).groupby(df["subject_id"]).cumsum() / (df.groupby("subject_id").cumcount() + 1)
    return pd.DataFrame({"subject_id": df["subject_id"], "window_id": df["window_id"],
                         "decision": decision,
                         "adjusted_score": df["adjusted_score"],
                         "threshold": df["subject_id"].map(thr).round(6),
                         "nudge_rate": running.round(4)})