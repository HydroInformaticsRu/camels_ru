"""Verify recovered values against individual AIS cells, independently of the parser."""

import calendar
from pathlib import Path
import re

import netCDF4
import numpy as np
import pandas as pd
import xlrd


def read_grid(path: Path):
    """Return original cells, first station offset and block stride in either AIS encoding."""
    with path.open("rb") as stream:
        if stream.read(5) == b"<meta":
            return pd.read_html(path, decimal=".", thousands=" ")[0].to_numpy(), 52, 49
    sheet = xlrd.open_workbook(path).sheet_by_index(0)
    return np.array([sheet.row_values(i) for i in range(sheet.nrows)], dtype=object), 40, 55


def read_days(grid, start, stride, row):
    """Read calendar slots in place, keeping numeric signs and decimal commas."""
    i = start + stride * row.block
    if (int(grid[i, 1]), int(grid[i + 1, 1]), float(grid[i + 3, 1])) != (
        row.gauge_id,
        row.year,
        row.zero_m,
    ):
        raise ValueError(f"Wrong source block in {row.file} at {row.block}")
    days = {}
    for month in range(1, 13):
        for day in range(1, calendar.monthrange(row.year, month)[1] + 1):
            token = str(grid[i + 6 + day, month]).strip()
            match = re.match(r"^([-−+]?\s*\d+(?:[.,]\d*)?)", token)
            if match:
                value = float(match[1].replace(",", ".").replace("−", "-").replace(" ", ""))
                if value:
                    days[pd.Timestamp(row.year, month, day)] = (value, token)
    if len(days) != row.reported_days:
        raise ValueError(f"Source support differs at {row.file} block {row.block}")
    return days


def check_duplicates(source, history, level_file, output):
    """Verify all 196 source blocks, including the 41 discordant Amgun days."""
    dup = history[history.duplicated(["gauge_id", "year"], keep=False)]
    with netCDF4.Dataset(level_file) as ds:
        ids = pd.Index(ds["gauge_id"][:].astype(int))
        time = ds["time"]
        dates = pd.DatetimeIndex(
            netCDF4.num2date(
                time[:], time.units, calendar=time.calendar, only_use_cftime_datetimes=False
            )
        )
        stage = ds["water_level_cm"][:].filled(np.nan)
        flag = ds["quality_flag"][:].data
    recovered = []
    conflicts = []
    for (net, file), rows in dup.groupby(["network", "file"]):
        grid = read_grid(source / net / file)
        for (gid, year), pair in rows.groupby(["gauge_id", "year"]):
            chosen, other = pair.sort_values("selected", ascending=False).itertuples()
            primary = read_days(*grid, chosen)
            alternate = read_days(*grid, other)
            i = ids.get_loc(gid)
            observed = dates[(dates.year == year) & (flag[i] == 0)]
            if set(primary) != set(observed):
                raise ValueError(f"Reported dates differ at {gid} in {year}")
            for day, (value, token) in primary.items():
                if stage[i, dates.get_loc(day)] != np.float32(value):
                    raise ValueError(f"Wrong stage for {gid} at {day}")
                if not chosen.prior_selected:
                    recovered.append(
                        [gid, day, file, chosen.block, token, value, chosen.zero_m, chosen.system]
                    )
            for day, (value, token) in alternate.items():
                if day not in primary or primary[day][0] == value:
                    raise ValueError(f"Unexpected competing record at {gid} on {day}")
                conflicts.append(
                    [gid, day, file, chosen.block, primary[day][0], other.block, value, token]
                )
    if len(recovered) != 29128 or len(conflicts) != 41 or {r[0] for r in conflicts} != {5762}:
        raise ValueError("Unexpected duplicate evidence")
    pd.DataFrame(
        recovered, columns=["gauge_id", "date", "file", "block", "token", "stage_cm", "zero_m", "system"]
    ).sort_values(["gauge_id", "date"]).to_csv(output / "recovered.csv", index=False)
    return pd.DataFrame(
        conflicts,
        columns=[
            "gauge_id",
            "date",
            "file",
            "selected_block",
            "selected_cm",
            "alternate_block",
            "alternate_cm",
            "alternate_token",
        ],
    )
