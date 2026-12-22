"""Annotated values, calendar positions and raw source provenance in AIS grids."""

import numpy as np
import pandas as pd

from data_processing.ais import _process_year_block


def test_annotated_cells():
    grid = pd.DataFrame("", index=range(32), columns=range(13), dtype=object)
    grid.iloc[0, 1] = 2020
    grid.iloc[1:12, 1] = [
        "118 прмз",
        "424 П9",
        "365 *0",
        "174 _Ш0",
        "F 185",
        "I 236",
        ".",
        "- N",
        "прмз I",
        "-35 _",
        "0 .",
    ]
    grid.iloc[1:29, 2] = "12"
    grid.iloc[1, 3] = "25"
    grid.iloc[1, 4] = "нб"
    grid.iloc[31, 4] = "93"
    grid.iloc[1, 5] = "-1,09"
    grid.iloc[2, 5] = "4 ,62^"
    grid.iloc[3, 5] = "^ 6.55"
    for variable in ("lvl_sm", "discharge"):
        result = _process_year_block(grid, 0, [1], [0], variable)
        assert result is not None
        values = result.set_index("date")[variable]
        np.testing.assert_allclose(
            values.iloc[:11], [118, 424, 365, 174, 185, 236, np.nan, np.nan, 0, -35, 0]
        )
        assert len(values) == 366 and np.isnan(values.loc["2020-02-29"])
        assert values.loc["2020-03-01"] == 25
        np.testing.assert_allclose(values.loc["2020-05-01":"2020-05-03"], [-1.09, 4.62, 6.55])


if __name__ == "__main__":
    test_annotated_cells()
