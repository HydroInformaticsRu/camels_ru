"""Rebuild discharge-derived CSVs in the AIS workbook correction candidate.

The four audited discharge gauges use the release grader with the previous
package's MSWEP forcing. Both signature tables use the existing release script
and its full-precision network calculations. Inputs in the parent package are
read-only.
"""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from multiprocessing import get_context
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from quality import assess_gauge_quality
from utils.release_io import open_release_dataset

AUDITED_GAUGES = ("10524", "12115", "49001", "70085")
DISCHARGE = "camels_ru_discharge.nc"
FORCING = "camels_ru_forcing.nc"
BOUNDARIES = "camels_ru_boundaries.gpkg"
YEAR_FLAGS = "camels_ru_year_flags.csv"
YEAR_GRADES = "camels_ru_year_grades.csv"
GAUGE_SUMMARY = "camels_ru_gauge_summary.csv"
SIGNATURES = "camels_ru_signatures.csv"
SIGNATURES_SUMMARY = "camels_ru_signatures_summary.csv"
GRADE_ORDER = ("A", "B", "C", "D", "F")
YEAR_KEYS = ["gauge_id", "hydro_year"]


def _read_table(path: Path, index: str | list[str]) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False).set_index(index, verify_integrity=True)


def _checked_discharge(parent: Path, package: Path) -> pd.DataFrame:
    with (
        open_release_dataset(parent / DISCHARGE) as old,
        open_release_dataset(package / DISCHARGE) as new,
    ):
        for axis in ("gauge_id", "time"):
            pd.testing.assert_index_equal(old[axis].to_index(), new[axis].to_index())
        ids = old["gauge_id"].to_index()
        changed = set()
        for name in ("discharge_mm", "discharge_m3s", "quality_flag", "specific_discharge_anomaly"):
            # Compare the complete dataset, including rows outside the graded roster.
            a = old[name].transpose("gauge_id", ...).values
            b = new[name].transpose("gauge_id", ...).values
            diff = (a != b) & ~(np.isnan(a) & np.isnan(b))
            changed.update(ids[diff.reshape(len(ids), -1).any(axis=1)])
        unexpected = changed.difference(AUDITED_GAUGES)
        if unexpected:
            raise ValueError(f"Unaudited discharge change at gauge(s): {', '.join(sorted(unexpected))}")
        print(f"Discharge variables changed at {len(changed)} gauge(s): {', '.join(sorted(changed))}")
        return (
            new["discharge_mm"]
            .sel(gauge_id=list(AUDITED_GAUGES))
            .transpose("gauge_id", "time")
            .to_pandas()
        )


def _rebuild_grades(parent: Path, out: Path, discharge: pd.DataFrame) -> None:
    flags = _read_table(parent / YEAR_FLAGS, YEAR_KEYS)
    grades = _read_table(parent / YEAR_GRADES, "gauge_id")
    summary = _read_table(parent / GAUGE_SUMMARY, "gauge_id")

    with open_release_dataset(parent / FORCING) as ds:
        rain = (
            ds["precip_mswep"]
            .sel(gauge_id=list(discharge.index))
            .transpose("gauge_id", "time")
            .to_pandas()
        )
    pd.testing.assert_index_equal(rain.index, discharge.index)
    pd.testing.assert_index_equal(rain.columns, discharge.columns)

    updated = []
    for gid in discharge.index:
        if gid not in grades.index or gid not in summary.index:
            raise ValueError(f"Missing parent grade or summary at gauge {gid}")
        years, result = assess_gauge_quality(
            discharge=discharge.loc[gid].dropna(),
            precipitation=rain.loc[gid],
            gauge_id=gid,
            hydro_year_start_month=10,
            min_years=3,
            temperature=None,
            use_temperature_aware_response=False,
        )
        by_year = {str(year.year): year.grade.value for year in years}
        if set(by_year).difference(grades.columns):
            raise ValueError(f"Unexpected hydrological year at gauge {gid}")
        if not by_year:
            grades = grades.drop(index=gid)
            summary = summary.drop(index=gid)
            continue

        updated.extend(
            (
                gid,
                str(year.year),
                year.grade.value,
                str(round(year.data_completeness, 4)),
                ",".join(flag.value for flag in year.flags),
            )
            for year in years
        )
        annual = list(by_year.values())
        grades.loc[gid] = [by_year.get(year, "") for year in grades.columns]
        fields = {
            "overall_grade": result.overall_grade.value,
            "n_years": str(len(annual)),
            **{f"n_{grade}": str(annual.count(grade)) for grade in GRADE_ORDER},
            "worst_grade": max(annual, key=GRADE_ORDER.index),
            "recommendation": result.recommendation,
        }
        summary.loc[gid, list(fields)] = list(fields.values())
        print(f"{gid}: {len(annual)} assessed years, overall grade {result.overall_grade.value}")

    new_flags = pd.DataFrame(updated, columns=[*YEAR_KEYS, *flags.columns]).set_index(YEAR_KEYS)
    flags = flags.loc[~flags.index.get_level_values("gauge_id").isin(discharge.index)]
    pd.concat([flags, new_flags]).sort_index().to_csv(out / YEAR_FLAGS)
    grades.to_csv(out / YEAR_GRADES)
    summary.to_csv(out / GAUGE_SUMMARY)


def _signature_cli(parent: Path, package: Path, out: Path, workers: int) -> None:
    # Keep the existing CLI's working directory, logs and argument parsing in a child.
    os.chdir(out)
    with (out / "signatures.log").open("w") as stream, redirect_stdout(stream), redirect_stderr(stream):
        from create_paper_signatures import main

        sys.argv = [
            "create_paper_signatures.py",
            "--discharge-nc",
            str(package / DISCHARGE),
            "--forcing-nc",
            str(parent / FORCING),
            "--boundaries",
            str(parent / BOUNDARIES),
            "--output-dir",
            str(out),
            "--workers",
            str(workers),
        ]
        main()


def _rebuild_signatures(parent: Path, package: Path, out: Path, workers: int) -> None:
    process = get_context("fork").Process(target=_signature_cli, args=(parent, package, out, workers))
    process.start()
    process.join()
    log = out / "signatures.log"
    if not log.exists():
        raise RuntimeError(f"Signature calculation exited before logging (status {process.exitcode})")
    log_text = log.read_text()
    # The signature worker logs unexpected per-gauge failures and returns no row.
    errors = [line for line in log_text.splitlines() if " | ERROR    | " in line]
    if process.exitcode or errors:
        raise RuntimeError(
            "Signature calculation failed:\n" + "\n".join(errors or log_text.splitlines()[-12:])
        )

    old = _read_table(parent / SIGNATURES, "gauge_id").drop(index=list(AUDITED_GAUGES), errors="ignore")
    new = _read_table(out / SIGNATURES, "gauge_id").drop(index=list(AUDITED_GAUGES), errors="ignore")
    pd.testing.assert_frame_equal(old, new, check_exact=True)
    print(f"Verified {len(new)} unaffected signature rows")


def rebuild(parent: Path, package: Path, workers: int) -> None:
    """Recompute and check every product before replacing the candidate CSVs."""
    parent, package = parent.resolve(), package.resolve()
    if parent == package:
        raise ValueError("The parent and candidate must be different directories")
    discharge = _checked_discharge(parent, package)
    with TemporaryDirectory(prefix=".flow-products-", dir=package) as scratch:
        out = Path(scratch)
        _rebuild_grades(parent, out, discharge)
        _rebuild_signatures(parent, package, out, workers)
        for name in (YEAR_FLAGS, YEAR_GRADES, GAUGE_SUMMARY, SIGNATURES, SIGNATURES_SUMMARY):
            (out / name).replace(package / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    rebuild(args.parent, args.package, args.workers)
