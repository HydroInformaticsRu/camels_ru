"""Station-level elevation policy and annual source history tests."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rebuild_stage_history import station_summary  # noqa: E402


def test_disputed():
    """Never infer a vertical offset or fill a missing source zero from geometry."""
    h = pd.DataFrame(
        [
            (84130, 2012, 20.78, "БС", False),
            (84130, 2012, 217.81, "БС", True),
            (84130, 2013, 217.81, "БС", True),
            (84259, 2010, 29.49, "БС", True),
            (84004, 2012, 49.0, "БС", True),
            (84004, 2013, 49.0, "БС 77", True),
            (70627, 2011, -99999, "БС", True),
            (70627, 2012, 39.75, "БС", True),
            (84277, 2011, 476.64, "усл.", True),
        ],
        columns=["gauge_id", "year", "zero_m", "system", "selected"],
    )
    h["name"] = "test"
    h["reported_days"] = h.selected.astype(int)
    inventory = pd.DataFrame(
        {"height": [217.81, 38.2, 49, 39.75, np.nan]}, index=[84130, 84259, 84004, 70627, 84277]
    )
    stats = station_summary(h, inventory)
    assert stats.loc[84004, "usable_zero_m"] == 49
    assert stats.loc[[84130, 84259, 70627, 84277], "usable_zero_m"].isna().all()
    pd.testing.assert_frame_equal(stats, station_summary(h.iloc[::-1], inventory))


def test_fresh_screen():
    """An old screen cannot supply the classifications after recovery."""
    from scripts.package_dataset import stage_screen_from_discharge

    (Path.cwd() / ".tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=Path.cwd() / ".tmp") as work:
        dates = pd.date_range("2020-01-01", "2021-12-31")
        h = np.tile(np.arange(len(dates), dtype=float), (3, 1))
        q = h.copy()
        q[1] *= -1
        flags = np.zeros_like(h, dtype="i1")
        flags[2, :10] = 3
        path = Path(work) / "discharge.nc"
        ids = ["84256", "84004", "5762"]
        xr.Dataset(
            {"discharge_m3s": (("gauge_id", "time"), q), "quality_flag": (("gauge_id", "time"), flags)},
            coords={"gauge_id": ids, "time": dates},
        ).to_netcdf(path)
        got = stage_screen_from_discharge(path, ids, dates, h, flags, np.array([0, 0, 1]))
        np.testing.assert_array_equal(got, [0, 1, -1])
        with np.testing.assert_raises(ValueError):
            stage_screen_from_discharge(path, ids[::-1], dates, h, flags, np.array([0, 0, 1]))


def test_recovered_mask():
    """A stale mask cannot label the four fills at 84284 as observations."""
    from scripts.package_dataset import check_duplicate_year_flags

    dates = pd.date_range("2020-01-01", "2020-12-31")
    history = pd.DataFrame(
        {
            "gauge_id": [84284, 84284],
            "year": [2020, 2020],
            "reported_days": [0, 362],
            "selected": [False, True],
        }
    )
    flags = np.zeros((1, len(dates)), dtype="i1")
    with np.testing.assert_raises(ValueError):
        check_duplicate_year_flags(history, ["84284"], dates, flags)
    flags[0, 40:44] = 1
    check_duplicate_year_flags(history, ["84284"], dates, flags)


if __name__ == "__main__":
    test_recovered_mask()
    test_fresh_screen()
    test_disputed()
