"""Regression checks for the manuscript's signed-stage counts."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.signed_stage_tables import reversions  # noqa: E402


def test_reversions():
    # Keep negative observations and in-range fills. Count only reverted negatives.
    stage = np.array([[-10, 5, -4, -11, 6], [1, 2, 1, 1, 2]], dtype="f4")
    flags = np.array([[0, 0, 1, 2, 1], [0, 0, 1, 1, 2]])
    result = reversions(np.array(["9204", "19016"]), stage, flags)
    assert result.values.tolist() == [["9204", 2, 1, 1, 1]]
    np.testing.assert_array_equal(stage[0], [-10, 5, -4, np.nan, np.nan])
    np.testing.assert_array_equal(flags[0], [0, 0, 1, 3, 3])


def test_reviewed_exclusion():
    from scripts.signed_stage_tables import apply_reviewed_exclusion

    dates = pd.date_range("2012-03-02", periods=3)
    for label in (
        "signed-stage-qc-candidate",
        "stage-history-candidate",
        "ais-token-candidate",
        "1.0.1",
    ):
        stage = np.array([[218.0, -6000.0, 291.0]])
        flags = np.zeros_like(stage, dtype="i1")
        for earlier in (None, "1.0", "signed-stage-candidate"):
            apply_reviewed_exclusion(earlier, np.array(["78040"]), dates, stage, flags)
            assert stage[0, 1] == -6000 and flags[0, 1] == 0
        apply_reviewed_exclusion(label, np.array(["78040"]), dates, stage, flags)
        np.testing.assert_array_equal(stage, [[218, np.nan, 291]])
        np.testing.assert_array_equal(flags, [[0, 3, 0]])


if __name__ == "__main__":
    test_reviewed_exclusion()
    test_reversions()
