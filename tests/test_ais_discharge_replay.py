"""Verify daily discharge replay, conversion and provenance."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.replay_ais_discharge import replay  # noqa: E402


def test_signed_observation_and_short_gaps() -> None:
    dates = pd.date_range("2020-01-01", periods=16)
    raw = np.full((2, len(dates)), np.nan)
    raw[0, [1, 2, 4, 5, 13, 14]] = [3, 5, 9, 11, 27, 29]
    raw[1, 14] = -2
    q, mm, flags = replay(raw, np.array([86.4, 86.4]), dates)

    np.testing.assert_array_equal(flags[0], [3, 0, 0, 1, 0, 0, 3, 3, 3, 3, 3, 3, 3, 0, 0, 3])
    np.testing.assert_allclose(q[0, 3], 7)
    assert q[1, 14] == -2 and flags[1, 14] == 0
    np.testing.assert_array_equal(q, mm)
    assert np.isnan(raw[0, 3])


def test_production_fragment_keeps_negative_readings():
    """Neither the fragment merge nor the short-gap step may strip a source sign."""
    from scripts.ParseAisQData import interpolate_discharge

    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder:
        path = Path(folder) / "10524.csv"
        pd.DataFrame(
            {"date": pd.date_range("2012-04-03", periods=5), "q_cms": [0, 0.55, -1.09, 1.64, 2.19]}
        ).to_csv(path, index=False)
        interpolate_discharge(path)
        assert pd.read_csv(path).q_cms.iloc[2] == -1.09


def test_rejects_negative_polynomial_overshoot_and_partial_bridge() -> None:
    dates = pd.date_range("2020-01-01", periods=8)
    raw = np.array([[36.0, 15, np.nan, np.nan, 0, 6, 15, 30]])
    q, _, flags = replay(raw, np.array([12.0]), dates)

    assert np.isnan(q[0, 2:4]).all()
    np.testing.assert_array_equal(flags[0], [0, 0, 3, 3, 0, 0, 0, 0])


if __name__ == "__main__":
    test_signed_observation_and_short_gaps()
    test_production_fragment_keeps_negative_readings()
    test_rejects_negative_polynomial_overshoot_and_partial_bridge()
    print("PASS: test_ais_discharge_replay")
