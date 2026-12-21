"""Rebuild signed CAMELS-RU stage from original river and GTS workbooks.

Use a new directory. No source or frozen release file is modified.
The control must reproduce the unsigned CF-1.9 release exactly, including fills.
This is a release-specific sign correction, not the current pipeline's gap policy.
Annual and overall discharge grades are checked by verify_discharge_grades.py.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys

import netCDF4
import numpy as np
import pandas as pd

from data_processing.ais import level_to_csv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import stage_discharge_consistency as screen
from scripts.package_dataset import _edge_fills
from scripts.ParseAisHData import replace_zeros_with_seasonal
from scripts.repair_water_level_fills import out_of_range_mask

DATES = pd.date_range("2008-01-01", "2023-12-31")
NETWORKS = ("levels_xls", "levels_GTS_xls")
FILE = "camels_ru_water_level.nc"


def sha(path: Path) -> str:
    """Hash a local input or product."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def parse(job: tuple[Path, Path]) -> tuple[str, str, int]:
    """Use the production parser. Fail if a workbook did not produce all listed stations."""
    path, folder = job
    labels = level_to_csv(path, folder, legacy=True)
    if not labels or {str(k) for k in labels} != {f.stem for f in (folder / path.stem).glob("*.csv")}:
        raise ValueError(f"Incomplete workbook {path}")
    return str(path), sha(path), len(labels)


def merge(folder: Path, ids: np.ndarray, types: np.ndarray) -> tuple[np.ndarray, int]:
    """Align the exports by exact station and date, retaining first duplicate year blocks."""
    raw = np.full((len(ids), len(DATES)), np.nan)
    lookup = {
        (NETWORKS[int(t)], gid): i for i, (gid, t) in enumerate(zip(ids, types, strict=True)) if t >= 0
    }
    seen = set()
    duplicate = 0
    year_days = {y: DATES[DATES.year == y] for y in range(2008, 2024)}
    expected = {y: d.strftime("%Y-%m-%d").tolist() for y, d in year_days.items()}
    for f in sorted(folder.glob("*/*/*.csv")):
        key = f.parent.parent.name, f.stem
        if key not in lookup:
            continue
        i = lookup[key]
        y = int(f.parent.name.rsplit("_", 1)[1])
        if (i, y) in seen:
            raise ValueError(f"Ambiguous source for {key} {y}")
        seen.add((i, y))
        with f.open(newline="") as stream:
            reader = csv.reader(stream)
            if next(reader) != ["date", "lvl_sm"]:
                raise ValueError(f"Unexpected columns in {f}")
            rows = list(reader)
        n = len(expected[y])
        if not rows or len(rows) % n or [d for d, _ in rows] != expected[y] * (len(rows) // n):
            raise ValueError(f"Unexpected daily sequence in {f}")
        duplicate += len(rows) // n - 1
        start = DATES.get_loc(year_days[y][0])
        raw[i, start : start + n] = [float(v) if v else np.nan for _, v in rows[:n]]
    if {i for i, _ in seen} != set(lookup.values()):
        raise ValueError("Missing original workbook for a released stage station")
    return raw, duplicate


def before_range_check(raw: np.ndarray, types: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Replay historical interpolation and edge cleanup for the provenance table."""
    x = raw.copy()
    for i in np.flatnonzero(types >= 0):
        s = replace_zeros_with_seasonal(pd.DataFrame({"lvl_sm": raw[i]}, index=DATES), "lvl_sm")[
            "lvl_sm"
        ]
        if s.notna().sum() >= 3 and s.isna().any():
            # The frozen release used a limit, then removed non-bridging type-1 fills.
            s = s.interpolate(method="polynomial", order=2, limit=15 if types[i] == 1 else 6)
        x[i] = s
    flags = np.select([~np.isfinite(x), np.isnan(raw), raw == 0], [3, 1, 2], default=0).astype("i1")
    stage = x.astype("f4")
    edge = _edge_fills(flags != 3, flags == 1)
    stage[edge] = np.nan
    flags[edge] = 3
    return stage, flags


def fill(raw: np.ndarray, types: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Replay the historical fill and range rules."""
    stage, flags = before_range_check(raw, types)
    bad = out_of_range_mask(stage, flags)
    stage[bad] = np.nan
    flags[bad] = 3
    return stage, flags


def consistency(q: np.ndarray, h: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute the published May to October rank screen including unassessed rows."""
    season = DATES.month.isin(screen.OPEN_WATER_MONTHS)
    pairs = valid & np.isfinite(q) & np.isfinite(h) & season
    rho = np.array([screen.rho_for(a, b, m)[0] for a, b, m in zip(q, h, pairs, strict=True)])
    return rho, np.where(np.isfinite(rho), (rho < screen.WEAK).astype(int), -1).astype("i1")


def absolute_height(stage: np.ndarray, zero: np.ndarray) -> np.ndarray:
    """Match the release's double-precision datum addition before storing float32."""
    return (stage.astype(float) / 100 + zero.astype(float)[:, None]).astype("f4")


def changed(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Compare exact stored values with coincident missing cells equal."""
    return (a != b) & ~(np.isnan(a) & np.isnan(b))


def rebuild(source: Path, release: Path, dest: Path, workers: int) -> None:
    """Create the replacement NetCDF plus per-station and per-year audit evidence."""
    dest.mkdir(parents=True, exist_ok=False)
    files = [
        (f, dest / "fragments" / net) for net in NETWORKS for f in sorted((source / net).glob("*.xls"))
    ]
    if not files:
        raise ValueError(f"No workbooks found at {source}")
    with ProcessPoolExecutor(workers) as pool:
        inventory = list(pool.map(parse, files))
    pd.DataFrame(inventory, columns=["workbook", "sha256", "gauges"]).to_csv(
        dest / "workbooks.csv", index=False
    )
    print(f"Parsed {len(files)} workbooks", flush=True)
    with netCDF4.Dataset(release / FILE) as ds:
        ids = ds["gauge_id"][:].astype(str)
        types = ds["gauge_type"][:].data
        old = ds["water_level_cm"][:].filled(np.nan)
        oldflags = ds["quality_flag"][:].data
        zero = ds["gauge_zero_m"][:].filled(np.nan)
        oldscreen = ds["stage_discharge_screen"][:].data
        oldabs = ds["water_level_mbs"][:].filled(np.nan)
        if len(set(ids)) != len(ids) or set(types) != {-1, 0, 1}:
            raise ValueError("Unexpected station identifiers or gauge types")
        check_time(ds)
    raw, duplicates = merge(dest / "fragments", ids, types)
    # The control also detects any change in magnitude caused by upstream preprocessing.
    control, controlflags = fill(np.abs(raw), types)
    np.testing.assert_array_equal(control, old)
    np.testing.assert_array_equal(controlflags, oldflags)
    print("Unsigned stage and flag replay matched exactly", flush=True)
    new, newflags = fill(raw, types)
    np.testing.assert_array_equal(oldflags == 0, newflags == 0)
    np.testing.assert_array_equal(new[newflags == 0], raw.astype("f4")[newflags == 0])
    np.testing.assert_array_equal(np.isfinite(new), newflags != 3)
    with netCDF4.Dataset(release / "camels_ru_discharge.nc") as ds:
        np.testing.assert_array_equal(ids, ds["gauge_id"][:].astype(str))
        check_time(ds)
        q = ds["discharge_m3s"][:].filled(np.nan)
        valid = (ds["quality_flag"][:] == 0).filled(False) & (newflags == 0)
    oldrho, baseline = consistency(q, old, valid)
    np.testing.assert_array_equal(oldscreen, baseline)
    rho, code = consistency(q, new, valid)
    np.testing.assert_array_equal(absolute_height(control, zero), oldabs)
    elevation = absolute_height(new, zero)
    change = changed(old, new)
    np.testing.assert_array_equal(elevation[~change], oldabs[~change])
    direct = change & (oldflags == 0)
    np.testing.assert_array_equal(direct, (raw < 0) & (oldflags == 0))
    stations = pd.DataFrame(
        {
            "gauge_id": ids,
            "gauge_type": types,
            "reported": (oldflags == 0).sum(1),
            "signed_readings": direct.sum(1),
            "changed_stage": change.sum(1),
            "changed_elevation": changed(oldabs, elevation).sum(1),
            "changed_quality_flag": (oldflags != newflags).sum(1),
            "old_rho": oldrho,
            "new_rho": rho,
            "old_screen": oldscreen,
            "new_screen": code,
        }
    )
    stations.to_csv(dest / "station_audit.csv", index=False)
    stations[stations.signed_readings > 0].to_csv(dest / "affected_gauges.csv", index=False)
    stations[oldscreen != code].to_csv(dest / "screen_changes.csv", index=False)
    i, j = np.where(change | (oldflags != newflags))
    daily = pd.DataFrame(
        {
            "gauge_id": ids[i],
            "date": DATES[j],
            "before_cm": old[i, j],
            "after_cm": new[i, j],
            "before_flag": oldflags[i, j],
            "after_flag": newflags[i, j],
        }
    )
    daily.to_csv(dest / "changed_cells.csv.gz", index=False)
    daily[(daily.after_flag == 0) & (daily.after_cm.abs() >= 1000)].to_csv(
        dest / "inspect_large_changes.csv", index=False
    )
    daily.groupby(["before_flag", "after_flag"]).size().to_csv(dest / "transitions.csv")
    hy = daily.date.dt.year + (daily.date.dt.month >= 10)
    daily[daily.before_flag == 0].groupby(hy).gauge_id.agg(["nunique", "size"]).to_csv(
        dest / "by_hydro_year.csv", index_label="hydro_year"
    )
    summary = {
        "workbooks": len(files),
        "duplicate_blocks": duplicates,
        "stage_gauges": int((types >= 0).sum()),
        "reported": int((oldflags == 0).sum()),
        "affected_gauges": int(direct.any(1).sum()),
        "signed_readings": int(direct.sum()),
        "changed_stage": int(change.sum()),
        "derived_changes": int((change & ~direct).sum()),
        "changed_elevation": int(changed(oldabs, elevation).sum()),
        "flag_changes": int((oldflags != newflags).sum()),
        "screen_changes": int((oldscreen != code).sum()),
        "new_flag_counts": np.bincount(newflags.ravel(), minlength=4).tolist(),
        "input_sha256": sha(release / FILE),
    }
    path = dest / FILE
    shutil.copyfile(release / FILE, path)
    with netCDF4.Dataset(path, "r+") as ds:
        ds["water_level_cm"][:] = new
        ds["water_level_mbs"][:] = elevation
        ds["quality_flag"][:] = newflags
        ds["stage_discharge_screen"][:] = code
        ds["water_level_cm"].long_name = "Daily signed water level relative to gauge zero-post"
        ds[
            "water_level_cm"
        ].comment = "Negative values are below gauge zero. See water_level_mbs for absolute heights."
        ds["stage_discharge_screen"].comment = (
            "Observed-only May to October Spearman correlation. Values below 0.5 are flagged. "
            "At least 365 pairs and nonconstant series are required."
        )
        ds.dataset_version = "signed-stage-candidate"
        ds.history += (
            "\nSigned stage candidate. Reparsed AIS workbooks and recomputed fills, heights "
            "and stage-discharge consistency."
        )
    with netCDF4.Dataset(path) as ds:
        for k, values in [
            ("water_level_cm", new),
            ("water_level_mbs", elevation),
            ("quality_flag", newflags),
            ("stage_discharge_screen", code),
        ]:
            v = ds[k][:]
            np.testing.assert_array_equal(v.filled(np.nan) if v.dtype.kind == "f" else v.data, values)
    summary["output_sha256"] = sha(path)
    (dest / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary)


def check_time(ds: netCDF4.Dataset) -> None:
    """Reject other calendars or date ranges."""
    v = ds["time"]
    np.testing.assert_array_equal(
        netCDF4.num2date(
            v[:], v.units, calendar=getattr(v, "calendar", "standard"), only_use_cftime_datetimes=False
        ),
        DATES.to_pydatetime(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ais", type=Path, required=True, help="Directory containing levels_xls and levels_GTS_xls"
    )
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    cfg = parser.parse_args()
    rebuild(cfg.ais, cfg.release, cfg.output, cfg.workers)
