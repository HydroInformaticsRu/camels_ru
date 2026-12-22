"""Recompute manuscript tables from a signed-stage rebuild and its packaged candidate."""

import argparse
from pathlib import Path
import sys

import netCDF4
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import rebuild_signed_stage as rebuild, stage_qc  # noqa: E402
from scripts.stage_discharge_consistency import OPEN_WATER_MONTHS, WEAK, rho_for  # noqa: E402


def reversions(ids, stage, flags):
    """Record the pre-reversion values by origin, then apply the range check in place."""
    bad = rebuild.out_of_range_mask(stage, flags)
    table = pd.DataFrame(
        {
            "gauge_id": ids,
            "n_reverted": bad.sum(1),
            "n_from_gap_fill": (bad & (flags == 1)).sum(1),
            "n_from_zero_replacement": (bad & (flags == 2)).sum(1),
            "n_negative": (bad & (stage < 0)).sum(1),
        }
    )
    stage[bad] = np.nan
    flags[bad] = 3
    return table.loc[bad.any(1)].sort_values("gauge_id")


def apply_reviewed_exclusion(version, ids, dates, stage, flags):
    """Replay the Don exclusion only for products that incorporate that decision."""
    if version in (stage_qc.VERSION, "stage-history-candidate", "ais-token-candidate", "1.0.1"):
        stage_qc.mask_source_error(ids, dates, stage, flags)


def main():
    """Verify packaged arrays and write the stage-dependent audit tables."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path, required=True)
    parser.add_argument("--fragments", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory for review")
    args = parser.parse_args()
    with netCDF4.Dataset(args.release_dir / rebuild.FILE) as ds:
        rebuild.check_time(ds)
        ids = ds["gauge_id"][:].astype(str)
        types = ds["gauge_type"][:].data
        if args.fragments.is_file():
            with np.load(args.fragments) as matrix:
                np.testing.assert_array_equal(matrix["ids"], ids)
                raw = matrix["raw"]
        else:
            raw, _ = rebuild.merge(args.fragments, ids, types)
        stage, flags = rebuild.before_range_check(raw, types)
        rev = reversions(ids, stage, flags)
        apply_reviewed_exclusion(getattr(ds, "dataset_version", None), ids, rebuild.DATES, stage, flags)
        np.testing.assert_array_equal(stage, ds["water_level_cm"][:].filled(np.nan))
        np.testing.assert_array_equal(flags, ds["quality_flag"][:].data)
        screen = ds["stage_discharge_screen"][:].data

    with netCDF4.Dataset(args.release_dir / "camels_ru_discharge.nc") as ds:
        rebuild.check_time(ds)
        np.testing.assert_array_equal(ids, ds["gauge_id"][:].astype(str))
        q = ds["discharge_m3s"][:].filled(np.nan)
        paired = (flags == 0) & (ds["quality_flag"][:] == 0).filled(False)
        paired &= np.isfinite(stage) & np.isfinite(q)

    months = rebuild.DATES.month
    may = months.isin(OPEN_WATER_MONTHS)
    june = months.isin([6, 7, 8, 9])
    rows = []
    seasons = []
    code = np.full(len(ids), -1)
    for i in np.flatnonzero(paired.any(1)):
        mask = paired[i]
        annual, n = rho_for(q[i], stage[i], mask)
        ow, n_ow = rho_for(q[i], stage[i], mask & may)
        summer, n_summer = rho_for(q[i], stage[i], mask & june)
        if types[i] == 0 and np.isfinite(ow):
            code[i] = int(ow < WEAK)
            if ow < 0:
                # Descriptive seasons, including partial ones. Never reclassify a gauge.
                keep = mask & may
                daily = pd.DataFrame(
                    {"h": stage[i, keep], "q": q[i, keep]}, index=rebuild.DATES[keep]
                ).astype(float)
                for year, part in daily.groupby(daily.index.year):
                    rho = part.h.corr(part.q, method="spearman") if part.nunique().min() > 1 else np.nan
                    seasons.append(
                        (
                            ids[i],
                            year,
                            len(part),
                            part.h.min(),
                            part.h.median(),
                            part.h.max(),
                            part.q.median(),
                            rho,
                        )
                    )
        rows.append((ids[i], types[i], n, annual, n_ow, ow, n_summer, summer))
    np.testing.assert_array_equal(code, screen)
    pairs = pd.DataFrame(
        rows,
        columns=[
            "gauge_id",
            "gauge_type",
            "n_paired",
            "rho_all",
            "n_paired_open_water",
            "rho_open_water",
            "n_paired_jun_sep",
            "rho_jun_sep",
        ],
    )
    rivers = pairs.loc[pairs.gauge_type == 0]
    from scripts import ice_window_sensitivity

    ice_window_sensitivity.RELEASE = args.release_dir
    ice = pd.DataFrame([ice_window_sensitivity.constant_run_sensitivity()])
    ice["n_stage_weak_may_oct"] = (rivers.rho_open_water < WEAK).sum()
    ice["n_stage_weak_jun_sep"] = (rivers.rho_jun_sep < WEAK).sum()
    args.output.mkdir(parents=True, exist_ok=False)
    pd.DataFrame(
        seasons,
        columns=["gauge_id", "year", "pairs", "min_cm", "median_cm", "max_cm", "median_m3s", "rho"],
    ).to_csv(args.output / "negative_stage_correlations_by_year.csv", index=False, float_format="%.6f")
    rev.to_csv(args.output / "water_level_reversion.csv", index=False)
    pairs.to_csv(args.output / "stage_discharge.csv", index=False)
    ice.to_csv(args.output / "ice_window_sensitivity.csv", index=False)
    print(len(rev), "gauges with reversions", rev.sum(numeric_only=True))
    print(ice.to_string(index=False))


if __name__ == "__main__":
    main()
