"""Regenerate the nested-flow and Budyko diagnostics for an explicit candidate release.

Run from the repository root with ``python -m scripts.ais_validation_tables``.
The legacy generators keep their original methods and output names. All results
from this entry point go into a new output directory for comparison and review.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd


def main() -> None:
    """Run both validation generators with isolated inputs, outputs, and logs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path, help="candidate release directory")
    parser.add_argument("--output", required=True, type=Path, help="new diagnostic output directory")
    args = parser.parse_args()
    release = args.release.resolve(strict=True)
    output = args.output.resolve()

    for name in (
        "camels_ru_attributes.csv",
        "camels_ru_boundaries.gpkg",
        "camels_ru_discharge.nc",
        "camels_ru_forcing.nc",
        "camels_ru_gauge_summary.csv",
        "camels_ru_signatures.csv",
    ):
        if not (release / name).is_file():
            parser.error(f"release input missing: {release / name}")
    crs = gpd.read_file(release / "camels_ru_boundaries.gpkg", rows=0).crs
    if crs is None or crs.to_epsg() != 4326:
        parser.error(f"the nested-gauge diagnostic requires WGS84 boundaries for gauge lat/lon: {crs}")

    output.mkdir(parents=True, exist_ok=False)
    # The legacy modules configure relative log paths when imported.
    os.chdir(output)
    os.environ.setdefault("MPLCONFIGDIR", str(output / ".matplotlib"))
    os.environ.setdefault("MPLBACKEND", "Agg")
    from scripts import generate_budyko_figure, nested_mass_balance

    with patch.multiple(
        nested_mass_balance,
        RELEASE=release,
        REPO=output,
        PAIRS_CSV=output / nested_mass_balance.PAIRS_CSV.name,
        STRAT_CSV=output / nested_mass_balance.STRAT_CSV.name,
        STRAT_TEX=output / nested_mass_balance.STRAT_TEX.name,
    ):
        nested_mass_balance.main()
    with patch.multiple(
        generate_budyko_figure,
        RELEASE=release,
        OUT_TABLE=output / generate_budyko_figure.OUT_TABLE.name,
        OUT_PNG=output / generate_budyko_figure.OUT_PNG.name,
        OVERLEAF_OUT_PNG=output / "overleaf" / generate_budyko_figure.OUT_PNG.name,
    ):
        generate_budyko_figure.main()


if __name__ == "__main__":
    main()
