"""Regression checks for the manuscript's signed-stage counts."""

from pathlib import Path
import sys

import numpy as np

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


if __name__ == "__main__":
    test_reversions()
