"""Regression checks for selecting a single AIS stage block per gauge-year."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from data_processing.ais import ais_merger, level_to_csv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.ParseAisHData import history_heights, interpolate_level  # noqa: E402


def html_workbook(*blocks):
    """Make an in-memory HTML export grid, including its preamble."""
    data = pd.DataFrame("", index=range(52 + 49 * len(blocks)), columns=range(13), dtype=object)
    for block, (gauge, year, zero, system, values) in enumerate(blocks):
        i = 52 + 49 * block
        data.iloc[i : i + 5, 1] = [gauge, year, f"Gauge {gauge}", zero, system]
        data.iloc[i + 7 : i + 38, 1:] = 0
        for day, value in enumerate(values):
            data.iloc[i + 7 + day % 31, 1 + day // 31] = value
    return data


def test_select_complete_block_and_preserve_legacy(path):
    source = path / "test.xls"
    empty = (42, 2019, -99999, "", [])
    reported = (42, 2019, 0, "БС 77", ["-13 _", "", 15])
    for blocks, expected in [([empty, reported], [False, True]), ([reported, empty], [True, False])]:
        workbook = html_workbook(*blocks)
        history = []
        with patch("pandas.read_html", return_value=[workbook]):
            labels = level_to_csv(source, path, history=history)
            daily = pd.read_csv(path / "test" / "42.csv")
            assert daily.date.is_unique and len(daily) == 365
            assert daily.lvl_sm.iloc[0] == -13 and pd.isna(daily.lvl_sm.iloc[1])
            assert daily.lvl_sm.iloc[2] == 15
            assert [r["selected"] for r in history] == expected
            assert sorted(r["reported_days"] for r in history) == [0, 2]
            assert [r["block"] for r in history] == [0, 1]
            assert pd.isna(labels[42][1])
            assert pd.isna(history_heights(pd.DataFrame(history)).loc[42, "height"])
            labels = level_to_csv(source, path, legacy=True)
            daily = pd.read_csv(path / "test" / "42.csv")
            assert len(daily) == 730 and daily.date.duplicated().sum() == 365
            assert labels[42][1] == blocks[0][2]


def test_fail_ambiguous_stage_blocks(path):
    source = path / "test.xls"
    workbook = html_workbook((42, 2019, 2, "БС", [13]), (42, 2019, 2, "БС", [15]))
    with patch("pandas.read_html", return_value=[workbook]):
        try:
            level_to_csv(source, path)
        except ValueError as exc:
            assert "42" in str(exc) and "2019" in str(exc)
        else:
            raise AssertionError("Competing reported blocks were accepted")


def test_reviewed_amgun_block_keeps_relative_stage_only(path):
    source = path / "Amurskii_2019.xls"
    partial = (5762, 2019, 147, "БС 77", [80] * 41)
    full = (5762, 2019, 147, "БС", [13] * (31 * 12))
    workbook = html_workbook(partial, full)
    history = []
    with patch("pandas.read_html", return_value=[workbook]):
        level_to_csv(source, path, history=history)
    assert [r["selected"] for r in history] == [False, True]
    assert pd.isna(history_heights(pd.DataFrame(history)).loc[5762, "height"])
    daily = pd.read_csv(path / source.stem / "5762.csv")
    assert len(daily) == 365 and daily.lvl_sm.eq(13).all()


def test_stage_merge_and_outlier_mask(path):
    fragment = path / "78040.csv"
    days = pd.date_range("2012-03-01", periods=5)
    series = pd.DataFrame({"date": days, "lvl_sm": [8, 9, -6000, 11, 12]})
    series.to_csv(fragment, index=False)
    interpolate_level(fragment)
    actual = pd.read_csv(fragment)
    assert pd.isna(actual.lvl_sm.iloc[2])
    assert actual.lvl_sm.dropna().tolist() == [8, 9, 11, 12]
    interpolate_level(fragment)
    pd.testing.assert_frame_equal(pd.read_csv(fragment), actual)
    pd.concat([series, series]).to_csv(fragment, index=False)
    try:
        ais_merger([fragment], path / "merged", "lvl_sm", "lvl_sm", strict_dates=True)
    except ValueError as exc:
        assert str(fragment) in str(exc)
    else:
        raise AssertionError("A stage merge silently accepted duplicate dates")


if __name__ == "__main__":
    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=temp_root) as directory:
        path = Path(directory)
        test_select_complete_block_and_preserve_legacy(path)
        test_fail_ambiguous_stage_blocks(path)
        test_reviewed_amgun_block_keeps_relative_stage_only(path)
        test_stage_merge_and_outlier_mask(path)
