"""Unit tests for the RQ4 gate helpers. Run: pytest"""
import math
import sys
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("pandas")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.reliability.risk_gate import (_runs, apply_cooldown, conformal_threshold,  # noqa: E402
                                       require_consecutive)


def test_conformal_threshold_rank():
    calm = [i / 10 for i in range(1, 11)]                       # 0.1 ... 1.0, n = 10
    assert conformal_threshold(calm, 0.10) == 1.0               # k = ceil(11*0.9) = 10
    assert conformal_threshold(calm, 0.20) == 0.9               # k = ceil(11*0.8) = 9
    assert conformal_threshold(calm, 0.05) == math.inf          # k = 11 > n -> never act
    assert conformal_threshold([], 0.05) == math.inf


def test_require_consecutive():
    assert require_consecutive([1, 1, 0, 1, 1, 1], 2).tolist() == [False, True, False, False, True, True]
    assert require_consecutive([1, 0, 1], 1).tolist() == [True, False, True]


def test_apply_cooldown():
    out = apply_cooldown([1, 1, 1, 1], [0, 30, 3600, 3630], 3600)
    assert out.tolist() == [True, False, True, False]


def test_runs():
    assert _runs([0, 1, 1, 0, 1]) == [(1, 3), (4, 5)]