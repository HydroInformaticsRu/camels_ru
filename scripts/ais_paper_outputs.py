"""Recompute the grade and signature displays in a new directory for the chosen candidate.

Run from the repository root as a module. Existing generators keep their frozen defaults.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
from unittest.mock import patch

import geopandas as gpd
import numpy as np
import pandas as pd

from quality.anomaly_detection import detect_implausible_spikes
from utils.release_io import open_release_dataset


def _spikes(record):
    """Apply the published rolling-window detector at both manuscript thresholds."""
    from scripts.spike_threshold_sensitivity import THRESHOLDS

    return [bool(detect_implausible_spikes(record, sigma_threshold=h)) for h in THRESHOLDS]


def spike_table(discharge, output, workers):
    """Parallelize the existing per-gauge census without changing the assessed roster."""
    from scripts.spike_threshold_sensitivity import THRESHOLDS

    with open_release_dataset(discharge) as ds:
        rows = ds.discharge_m3s.transpose("gauge_id", "time").to_pandas().dropna(how="all")
    with ProcessPoolExecutor(workers) as pool:
        counts = np.asarray(list(pool.map(_spikes, (s for _, s in rows.iterrows()), chunksize=7))).sum(0)
    pd.DataFrame(
        {
            "sigma_threshold": THRESHOLDS,
            "gauges_assessed": len(rows),
            "gauges_flagged": counts,
            "pct_flagged": 100 * counts / len(rows),
        }
    ).to_csv(output, index=False)


def generate(release, geometry, output, workers):
    """Use the candidate for every data read, with a scratch output root for every writer."""
    from scripts import (
        flag_frequencies,
        grade_regime_stratification as grade,
        plot_gauge_reliability as reliability,
        plot_signature_maps as maps,
    )

    for layer in ["camels_gauges.gpkg", "ne_land_clipped.gpkg"]:
        if gpd.read_file(geometry / layer, rows=0).crs is None:
            raise ValueError(f"{layer} has no declared CRS")
    output.mkdir(parents=True, exist_ok=False)
    discharge = release / "camels_ru_discharge.nc"
    with patch.multiple(
        flag_frequencies, FLAGS=release / "camels_ru_year_flags.csv", OUT=output / "flag_frequencies.csv"
    ):
        flag_frequencies.main()
    with patch.multiple(
        grade,
        REPO=output,
        RELEASE=release,
        OUT=output / "grade_regime.csv",
        OUT_TEX=output / "grade_regime.tex",
    ):
        grade.main()
    with (
        patch.object(sys, "argv", ["plot_gauge_reliability.py"]),
        patch.multiple(
            reliability,
            GEOM_DIR=geometry,
            GRADES_CSV=release / "camels_ru_year_grades.csv",
            SUMMARY_CSV=release / "camels_ru_gauge_summary.csv",
            DISCHARGE_NC=discharge,
            TEST_OUTPUT=output / reliability.OUT_NAME,
        ),
    ):
        reliability.main()
    with (
        patch.object(sys, "argv", ["plot_signature_maps.py"]),
        patch.multiple(
            maps, GEOM_DIR=geometry, SIGNATURES_CSV=release / "camels_ru_signatures.csv", TEST_DIR=output
        ),
    ):
        maps.main()
    from scripts import plot_coldregion_gradient as cold

    with patch.multiple(cold, RELEASE=release, RESULTS=output, IMG_DIRS=[output]):
        cold.main()
    spike_table(discharge, output / "spike_threshold_sensitivity.csv", workers)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ["release", "geometry", "output"]:
        cli.add_argument("--" + key, type=Path, required=True)
    cli.add_argument("--workers", type=int, default=8)
    generate(**vars(cli.parse_args()))
