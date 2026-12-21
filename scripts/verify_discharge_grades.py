"""Recompute release grades from discharge and precipitation, checking every published cell.

Use the same release as rebuild_signed_stage.py and a separate, new output directory.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from quality import assess_gauge_quality
from utils.release_io import open_release_dataset


def assess(args: tuple[str, pd.Series, pd.Series]) -> tuple[str, str, list]:
    """Apply the same settings as create_year_flags to one discharge record."""
    gid, q, rain = args
    years, summary = assess_gauge_quality(
        discharge=q.dropna(),
        precipitation=rain,
        gauge_id=gid,
        hydro_year_start_month=10,
        min_years=3,
        temperature=None,
        use_temperature_aware_response=False,
    )
    return (
        gid,
        summary.overall_grade.value,
        [
            (
                gid,
                r.year,
                r.grade.value,
                round(r.data_completeness, 4),
                ",".join(f.value for f in r.flags),
            )
            for r in years
        ],
    )


def verify(source: Path, dest: Path, workers: int) -> None:
    """Check all annual flags, annual grades and overall grades without touching the release."""
    dest.mkdir(parents=True, exist_ok=False)
    grades = pd.read_csv(source / "camels_ru_year_grades.csv", dtype={"gauge_id": str}).set_index(
        "gauge_id"
    )
    with open_release_dataset(source / "camels_ru_discharge.nc") as ds:
        q = ds["discharge_mm"].sel(gauge_id=list(grades.index)).to_pandas()
    with open_release_dataset(source / "camels_ru_forcing.nc") as ds:
        rain = ds["precip_mswep"].sel(gauge_id=list(grades.index)).to_pandas()
    pd.testing.assert_index_equal(q.index, grades.index)
    pd.testing.assert_index_equal(rain.index, q.index)
    pd.testing.assert_index_equal(rain.columns, q.columns)
    overall = {}
    rows = []
    jobs = ((gid, q.loc[gid], rain.loc[gid]) for gid in grades.index)
    with ProcessPoolExecutor(workers) as pool:
        for i, (gid, grade, detail) in enumerate(pool.map(assess, jobs, chunksize=8), 1):
            overall[gid] = grade
            rows.extend(detail)
            if i % 100 == 0:
                print(f"Checked {i} gauges", flush=True)
    stats = pd.DataFrame(rows, columns=["gauge_id", "hydro_year", "grade", "completeness", "flag_codes"])
    orig = pd.read_csv(
        source / "camels_ru_year_flags.csv", dtype={"gauge_id": str}, keep_default_na=False
    )
    keys = ["gauge_id", "hydro_year"]
    pd.testing.assert_frame_equal(
        stats.set_index(keys).sort_index(), orig.set_index(keys).sort_index(), check_exact=True
    )
    result = stats.pivot(index="gauge_id", columns="hydro_year", values="grade")
    result.columns = result.columns.astype(str)
    pd.testing.assert_frame_equal(result.loc[grades.index], grades, check_names=False)
    summary = pd.read_csv(source / "camels_ru_gauge_summary.csv", dtype={"gauge_id": str}).set_index(
        "gauge_id"
    )
    pd.testing.assert_series_equal(
        summary.overall_grade.sort_index(), pd.Series(overall).sort_index(), check_names=False
    )
    stats.to_csv(dest / "recomputed_year_flags.csv", index=False)
    result.loc[grades.index].to_csv(dest / "recomputed_year_grades.csv")
    summary.assign(recomputed=pd.Series(overall)).to_csv(dest / "verified_gauge_grades.csv")
    print(f"Exact match for {len(stats)} assessed years and {len(summary)} gauges")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    cfg = parser.parse_args()
    verify(cfg.release, cfg.output, cfg.workers)
