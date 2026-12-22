"""Regression checks for GRDC daily exports and the archive inventory."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.validate_grdc import load_grdc_stations, parse_grdc_file

ROOT = Path(__file__).resolve().parents[1]


def test_daily_export(folder: Path) -> None:
    path = folder / "test.txt"
    header = (
        "# GRDC-No.: 0007\r\n# River: Test\r\n# Station: Rîver: West\r\n# Country: RU\r\n"
        "# Latitude (DD): 60.5\r\n# Longitude (DD): 25.75\r\n# Catchment area (km²): 120.5\r\n"
        "# Time series: 2008-01 - 2008-02\r\nYYYY-MM-DD;hh:mm; Value\r\n"
    )
    rows = (
        "2008-01-01;--:--; -1.25\r\n2008-01-02;--:--; -999.0\r\n"
        "short row\r\n2008-01-03;--:--; bad\r\n2008-01-04;--:--; 0; extra\r\n"
    )
    path.write_bytes((header + rows).encode("latin-1"))
    station = parse_grdc_file(path)
    assert station is not None
    assert (station.grdc_no, station.country, station.river) == ("0007", "RU", "Test")
    assert station.station == "Rîver: West"
    assert (station.lat, station.lon, station.area_km2) == (60.5, 25.75, 120.5)
    assert station.time_series_range == "2008-01 - 2008-02"
    expected = pd.Series([-1.25, 0.0], index=pd.to_datetime(["2008-01-01", "2008-01-04"]), name="q_cms")
    pd.testing.assert_series_equal(station.discharge, expected)

    for area in ("0", "-1", "unknown"):
        path.write_bytes((header.replace("120.5", area) + rows).encode("latin-1"))
        station = parse_grdc_file(path)
        assert station is not None and station.area_km2 is None
    for field in ("60.5", "25.75"):
        path.write_bytes((header.replace(field, "unknown") + rows).encode("latin-1"))
        assert parse_grdc_file(path) is None


def test_archive_inventory(folder: Path) -> None:
    # The inventory counts distinct IDs even if no usable observations remain after filtering.
    cases = [
        ("001", "RU", "2007-12-31", "1"),
        ("001", "RU", "2008-01-01", "2"),
        ("002", "RU", "2007-12-31", "3"),
        ("003", "RU", "2010-01-01", "-999"),
        ("004", "FI", "2010-01-01", "4"),
    ]
    for i, (station_id, country, date, value) in enumerate(cases):
        (folder / f"{i}_Q_Day.Cmd.txt").write_text(
            f"# GRDC-No.: {station_id}\n# Country: {country}\n"
            f"YYYY-MM-DD;hh:mm; Value\n{date};--:--;{value}\n"
        )
    stations, count = load_grdc_stations(folder)
    assert count == 3
    assert [st.grdc_no for st in stations] == ["001"]


if __name__ == "__main__":
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / ".tmp") as directory:
        test_daily_export(Path(directory))
        test_archive_inventory(Path(directory))
