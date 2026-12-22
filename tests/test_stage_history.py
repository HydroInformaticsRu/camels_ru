"""Station-level elevation policy and annual source history tests."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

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
    from scripts.package_dataset import check_stage_year_flags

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
        check_stage_year_flags(history, ["84284"], dates, flags)
    flags[0, 40:44] = 1
    check_stage_year_flags(history, ["84284"], dates, flags)


def test_single_year_mask_and_source_exclusion():
    """A dot fill cannot be counted as observed, even outside duplicate years."""
    from scripts.package_dataset import check_stage_year_flags

    dates = pd.date_range("2012-01-01", "2017-12-31")
    history = pd.DataFrame(
        [(1367, 2017, 364, True), (78040, 2012, 366, True)],
        columns=["gauge_id", "year", "reported_days", "selected"],
    )
    ids = ["1367", "78040"]
    flags = np.full((2, len(dates)), 3, dtype="i1")
    flags[0, dates.year == 2017] = 0
    flags[1, dates.year == 2012] = 0
    excluded = dates.get_loc("2012-03-03")
    flags[1, excluded] = 3
    with np.testing.assert_raises_regex(ValueError, "1367"):
        check_stage_year_flags(history, ids, dates, flags)
    flags[0, dates.get_loc("2017-01-13")] = 1
    check_stage_year_flags(history, ids, dates, flags)
    flags[1, excluded] = 0
    flags[1, excluded + 1] = 3
    with np.testing.assert_raises_regex(ValueError, "78040"):
        check_stage_year_flags(history, ids, dates, flags)


def test_packaged_elevation():
    """Round once, as in the released value for gauge 10008 on 21 May 2008."""
    from scripts import package_dataset as package

    root = Path(__file__).resolve().parents[1] / ".tmp"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root) as work:
        folder = Path(work)
        dates = pd.date_range("2008-05-21", periods=1)
        pd.DataFrame({"date": dates, "lvl_sm": [484]}).to_csv(folder / "10008.csv", index=False)
        history = pd.DataFrame(
            [(10008, 2008, 1, True)], columns=["gauge_id", "year", "reported_days", "selected"]
        )
        history.to_csv(folder / "stage_history.csv", index=False)
        other = folder / "gts"
        other.mkdir()
        history.iloc[:0].to_csv(other / "stage_history.csv", index=False)
        coords = {"gauge_id": ["10008"], "time": dates}
        dims = ("gauge_id", "time")
        xr.Dataset({"fill_mask": (dims, [[0]])}, coords=coords).to_netcdf(folder / "mask.nc")
        xr.Dataset(
            {"discharge_m3s": (dims, [[1.0]]), "quality_flag": (dims, [[0]])}, coords=coords
        ).to_netcdf(folder / "camels_ru_discharge.nc")
        with (
            patch.multiple(
                package,
                OUTPUT_DIR=folder,
                LEVEL_DIR=folder,
                LEVEL_GTS_DIR=other,
                _LEVEL_HEIGHTS_FILE=folder / "heights.csv",
                _LEVEL_GTS_HEIGHTS_FILE=other / "heights.csv",
                WATER_LEVEL_FILL_MASK=folder / "mask.nc",
                PERIOD_START=dates[0],
                PERIOD_END=dates[-1],
            ),
            patch.object(package.gpd, "read_file", return_value=pd.DataFrame({"gauge_id": [10008]})),
            patch.object(package, "_load_gauge_zero_heights", return_value={"10008": 118.93}),
            patch.object(package, "append_station_coordinates"),
        ):
            package.package_water_level()
        with xr.open_dataset(folder / "camels_ru_water_level.nc") as ds:
            assert ds.water_level_mbs.item() == np.float32(123.77)


if __name__ == "__main__":
    test_single_year_mask_and_source_exclusion()
    test_packaged_elevation()
    test_recovered_mask()
    test_fresh_screen()
    test_disputed()
