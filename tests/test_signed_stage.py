"""Regression cases for signed river / GTS stage relative to gauge zero."""

import numpy as np
import pandas as pd

from data_processing.ais import _process_year_block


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
    np.testing.assert_allclose(level.iloc[:5], [-10, -3, 4, np.nan, 2.5])
    assert level.loc["2020-02-29"] == 12
    np.testing.assert_allclose(parse("discharge", ["-11", "2,5 ^", "прсх"]).iloc[:3], [11, 2.5, 0])


if __name__ == "__main__":
    test_signed_stage()
    test_signed_neighbours_and_discharge()
