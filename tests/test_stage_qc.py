"""One-cell stage exclusion and annual gauge-zero comparisons."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.audit_gauge_zeros import summarize  # noqa: E402
from scripts.stage_qc import mask_source_error  # noqa: E402


def test_mask():
    days = pd.date_range("2012-03-02", periods=3)
    ids = np.array(["10", "78040"])
    h = np.array([[1.0, -6000.0, 2.0], [218.0, -6000.0, 291.0]])
    f = np.array([[0, 0, 0], [2, 0, 0]])
    mask_source_error(ids, days, h, f)
    np.testing.assert_array_equal(h, [[1.0, -6000.0, 2.0], [218.0, np.nan, 291.0]])
    np.testing.assert_array_equal(f, [[0, 0, 0], [2, 3, 0]])
    with np.testing.assert_raises(ValueError):
        mask_source_error(ids, days, h, f)


def test_headers():
    rows = pd.DataFrame(
        {
            "gauge_id": [1, 1, 1, 2, 2, 3, 3],
            "year": [2008, 2008, 2009, 2008, 2009, 2008, 2009],
            "zero_m": [0, 7, -99999, -3, -3.01, 4, 4.01],
            "system": ["A", "B", "A", "A", "B", "A", "A"],
            "stored_m": [0, 0, 0, -3, -3, 4, 4],
            "reported_days": [1, 1, 1, 0, 365, 365, 365],
        }
    )
    stats = summarize(rows)
    assert stats.index.tolist() == [1, 2, 3]
    assert stats.numeric_change.tolist() == [False, True, True]
    assert stats.observed_year_change.tolist() == [False, False, True]
    assert stats.system_change.tolist() == [False, True, False]
    assert stats.mismatch_days.tolist() == [0, 365, 365]


if __name__ == "__main__":
    test_mask()
    test_headers()
