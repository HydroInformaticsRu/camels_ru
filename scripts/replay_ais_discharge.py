"""Rebuild discharge and its audit from a station-aligned AIS raw observation matrix."""

import argparse
import json
from pathlib import Path
import shutil
import sys

import geopandas as gpd
import netCDF4
import numpy as np
import pandas as pd

from data_processing.ais import fill_short_gaps
from utils.release_io import open_release_dataset

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.package_dataset import (  # noqa: E402
    _discharge_quality_flags,
    _edge_fills,
    _specific_discharge_anomaly,
)

FILE = "camels_ru_discharge.nc"
DATES = pd.date_range("2008-01-01", "2023-12-31")
MODES = ("control", "signed")


def replay(
    raw: np.ndarray, area: np.ndarray, dates: pd.DatetimeIndex
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Interpolate bounded short gaps and keep the frozen nonnegative-fill rule."""
    observed = raw
    discharge = observed.copy()
    has_anchors = np.count_nonzero(~np.isnan(observed), axis=1) >= 3
    for i in np.flatnonzero(has_anchors & np.isnan(observed).any(axis=1)):
        discharge[i] = fill_short_gaps(pd.Series(observed[i], index=dates)).to_numpy()

    estimated = np.isnan(observed)
    discharge[estimated & (discharge < 0)] = np.nan
    present = ~np.isnan(discharge)
    filled = estimated & present
    partial = _edge_fills(present, filled)
    discharge[partial] = np.nan
    flags = _discharge_quality_flags(present & ~partial, filled)

    # Apply the compound conversion before either variable is rounded for storage.
    depth = (discharge * 86400) / (area[:, None] * 1e3)
    return discharge.astype("f4"), depth.astype("f4"), flags


def _apply_policy(raw: np.ndarray, ids: np.ndarray, dates: pd.DatetimeIndex, mode: str) -> np.ndarray:
    """Use the earlier token interpretation only for the historical control."""
    if mode == "control":
        raw = np.abs(raw)
        i = pd.Index(ids).get_loc("12115")
        j = dates.get_loc("2023-08-15")
        if raw[i, j] != 4.3:
            raise ValueError("The control expects the source interpretation of 4.3 ю5")
        raw[i, j] = 4.35
    elif mode != "signed":
        raise ValueError(f"Unknown discharge replay mode {mode!r}")
    return raw


def _diff(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    return (before != after) & ~(np.isnan(before) & np.isnan(after))


def rebuild(raw_path: Path, parent: Path, dest: Path, mode: str) -> dict:
    """Copy the archived schema to scratch and record every changed release cell."""
    parent = parent.resolve(strict=True)
    dest = dest.resolve()
    if dest == parent or parent in dest.parents:
        raise ValueError("Discharge replay destination must be outside the parent candidate")

    with np.load(raw_path, allow_pickle=False) as data:
        ids = data["ids"]
        raw = data["raw"]
        covered = data["present"]
    with open_release_dataset(parent / FILE) as ds:
        dates = pd.DatetimeIndex(ds.time.values)
        if not dates.equals(DATES) or not np.array_equal(ids, ds.gauge_id.values):
            raise ValueError("Raw matrix must match the candidate station order and daily period")
        before_q = ds.discharge_m3s.values
        before_depth = ds.discharge_mm.values
        before_flags = ds.quality_flag.values
        before_anomaly = ds.specific_discharge_anomaly.values
    if (
        raw.shape != before_q.shape
        or covered.shape != raw.shape
        or covered.dtype != np.bool_
        or raw.dtype != np.float64
        or np.isinf(raw).any()
        or np.any(~np.isnan(raw) & ~covered)
    ):
        raise ValueError("Invalid raw discharge or source coverage matrix")

    watersheds = gpd.read_file(
        parent / "camels_ru_boundaries.gpkg", columns=["gauge_id", "area_km2"], ignore_geometry=True
    )
    area = (
        watersheds.set_index(watersheds.gauge_id.astype(str), verify_integrity=True)
        .loc[ids, "area_km2"]
        .to_numpy()
    )
    if not np.all(np.isfinite(area) & (area > 0)):
        raise ValueError("Every discharge gauge must have a positive, finite catchment area")

    observations = _apply_policy(raw, ids, dates, mode)
    discharge, depth, flags = replay(observations, area, dates)
    anomaly = _specific_discharge_anomaly(depth)
    changed_q = _diff(before_q, discharge)
    changed_depth = _diff(before_depth, depth)
    changed_flags = before_flags != flags
    changed = changed_q | changed_depth | changed_flags
    if mode == "control" and (changed.any() or np.any(before_anomaly != anomaly)):
        raise ValueError(
            f"Historical discharge fails to reproduce {changed.sum():,} cells "
            f"and {np.count_nonzero(before_anomaly != anomaly):,} anomaly flags"
        )

    i, j = np.where(changed)
    changes = pd.DataFrame(
        {
            "gauge_id": ids[i],
            "date": dates[j],
            "raw_m3s": raw[i, j],
            "before_m3s": before_q[i, j],
            "after_m3s": discharge[i, j],
            "before_mm": before_depth[i, j],
            "after_mm": depth[i, j],
            "before_flag": before_flags[i, j],
            "after_flag": flags[i, j],
        }
    )
    summary = {
        "mode": mode,
        "gauges_with_data": int((flags != 3).any(axis=1).sum()),
        "observed_days": int((flags == 0).sum()),
        "filled_days": int((flags == 1).sum()),
        "missing_days": int((flags == 3).sum()),
        "negative_raw_days": int((raw < 0).sum()),
        "negative_observed_days": int(((discharge < 0) & (flags == 0)).sum()),
        "changed_gauges": ids[changed.any(axis=1)].tolist(),
        "changed_cells": int(changed.sum()),
        "changed_m3s_cells": int(changed_q.sum()),
        "changed_mm_cells": int(changed_depth.sum()),
        "changed_flags": int(changed_flags.sum()),
        "changed_anomaly_gauges": ids[before_anomaly != anomaly].tolist(),
    }

    dest.mkdir(parents=True, exist_ok=False)
    output = dest / FILE
    shutil.copy2(parent / FILE, output)
    if mode != "control":
        with netCDF4.Dataset(output, "r+") as ds:
            ds["discharge_m3s"][:] = discharge
            ds["discharge_mm"][:] = depth
            ds["quality_flag"][:] = flags
            ds["specific_discharge_anomaly"][:] = anomaly
            ds.dataset_version = "ais-token-candidate"
            ds["discharge_m3s"].comment = (
                "Signed daily discharge as reported, including negative observations. "
                "See camels_ru_ais_corrections.csv for the original tokens."
            )
            ds["discharge_mm"].comment = (
                "Signed discharge divided by delineated area, converted to mm/day. "
                "Negative observations are retained."
            )
            ds.history += f" AIS workbook discharge replay ({mode})."
    changes.to_csv(dest / "discharge_changes.csv.gz", index=False)
    (dest / "discharge_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True, help="Aligned ids/raw/present NPZ")
    parser.add_argument("--parent", type=Path, required=True, help="Archived candidate directory")
    parser.add_argument("--output", type=Path, required=True, help="New diagnostic output directory")
    parser.add_argument("--mode", choices=MODES, required=True)
    args = parser.parse_args()
    print(json.dumps(rebuild(args.raw, args.parent, args.output, args.mode), indent=2))
