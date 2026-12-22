"""Regression cases for signed river / GTS stage relative to gauge zero."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

from data_processing.ais import _process_year_block

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rebuild_signed_stage import DATES, absolute_height, consistency, fill  # noqa: E402


def parse(column: str, values: list[object], year: int = 2019) -> pd.Series:
    data = pd.DataFrame("12", index=range(32), columns=range(13), dtype=object)
    data.iloc[0, 1] = year
    data.iloc[1 : len(values) + 1, 1] = values
    frame = _process_year_block(data, 0, [1], [0], column)
    assert frame is not None and len(frame) == (366 if year == 2020 else 365)
    return frame.set_index("date")[column]


def test_signed_stage():
    # 78011 (Liski), plus annotated negative GTS levels and decimal commas.
    vals = [-11.0, " -35 _Z", "-17 R", "−3,5 I", "12 -", "0", "прсх", "прмз", "нб", "—"]
    stage = parse("lvl_sm", vals)
    np.testing.assert_allclose(stage.iloc[:10], [-11, -35, -17, -3.5, 12, 0, 0, 0, np.nan, np.nan])
    assert stage.loc["2019-03-01"] == 12


def test_signed_neighbours_and_discharge():
    level = parse("lvl_sm", ["-10", ".", "4 I", "-9999", "2,5"], 2020)
    np.testing.assert_allclose(level.iloc[:5], [-10, np.nan, 4, np.nan, 2.5])
    assert level.loc["2020-02-29"] == 12
    np.testing.assert_allclose(parse("discharge", ["-11", "2,5 ^", "прсх"]).iloc[:3], [-11, 2.5, 0])


def test_signed_replay_and_screen():
    stage_cm = np.array([[-1, -2, np.nan], [3, 0, 5]], dtype="f4")
    zero = np.array([0.56, np.nan], dtype="f4")
    expected = np.array([[0.55, 0.54, np.nan], [np.nan] * 3], dtype="f4")
    np.testing.assert_array_equal(absolute_height(stage_cm, zero), expected)
    stage = np.full((2, len(DATES)), np.nan)
    stage[0] = -np.arange(1, len(DATES) + 1, dtype=float)
    stage[0, 0] = 0
    stage[0, 10] = np.nan
    stage[0, -2:] = np.nan
    new, flags = fill(stage, np.array([0, -1]))
    assert flags[0, 0] == 2 and new[0, 0] < 0
    assert flags[0, 10] == 1 and new[0, 10] < 0
    np.testing.assert_array_equal(flags[0, -2:], [3, 3])
    assert np.isnan(new[1]).all() and (flags[1] == 3).all()
    np.testing.assert_array_equal(new[flags == 0], stage[flags == 0])
    q = len(DATES) + new + 1
    _, orig = consistency(q, abs(new), flags == 0)
    _, fixed = consistency(q, new, flags == 0)
    np.testing.assert_array_equal(orig, [1, -1])
    np.testing.assert_array_equal(fixed, [0, -1])


if __name__ == "__main__":
    test_signed_stage()
    test_signed_neighbours_and_discharge()
    test_signed_replay_and_screen()
