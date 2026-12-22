"""Make a new candidate with the reviewed 78040 reading marked missing after filling."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import zipfile

import netCDF4
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rebuild_signed_stage import DATES, FILE, check_time, sha  # noqa: E402

VERSION = "signed-stage-qc-candidate"
DAY = "2012-03-03"
SOURCE_SHA = "6f907d301f6e51c524a50ada101ae628ba95feb2869dd832c49f328a24a241fd"
NOTE = (
    "At 78040 on 2012-03-03 the AIS source (Donskoii_2012.xls, D600) reports -6000 cm. "
    "This isolated extreme is missing in stage and elevation (flag 3), without interpolation. "
    "The source record is unchanged."
)
DATUM = (
    "One gauge zero is used for all years. Annual source zeros and height-system labels "
    "can differ. A common BHS-77 datum is not established for all records."
)


def mask_source_error(ids, dates, stage, flags):
    """Reject unexpected inputs and mask only the reviewed station-day."""
    ix = np.flatnonzero(ids == "78040")
    if len(ix) != 1 or DAY not in dates or not dates.is_unique:
        raise ValueError("Missing or ambiguous target")
    key = int(ix[0]), dates.get_loc(DAY)
    if stage[key] != -6000 or flags[key] != 0:
        raise ValueError("Expected the signed, reported 78040 source reading")
    stage[key] = np.nan
    flags[key] = 3
    return key


def package(source: Path, dest: Path):
    """Verify the reviewed package, create a sibling copy and check its archive."""
    hashes = {
        line.split()[1]: line.split()[0] for line in (source / "SHA256SUMS").read_text().splitlines()
    }
    if hashes.get(FILE) != SOURCE_SHA or any(
        Path(n).name != n or sha(source / n) != h for n, h in hashes.items()
    ):
        raise ValueError("Expected the reviewed signed-stage input and intact manifest")
    dest.mkdir(parents=True, exist_ok=False)
    for name in hashes:
        shutil.copyfile(source / name, dest / name)
    with netCDF4.Dataset(dest / FILE, "r+") as ds:
        check_time(ds)
        h = ds["water_level_cm"][:].filled(np.nan)
        f = ds["quality_flag"][:].data
        i, j = mask_source_error(ds["gauge_id"][:], DATES, h, f)
        ds["water_level_cm"][i, j] = np.nan
        ds["water_level_mbs"][i, j] = np.nan
        ds["quality_flag"][i, j] = 3
        ds[
            "water_level_mbs"
        ].long_name = "Daily stage converted to elevation using the stored gauge zero"
        ds["water_level_mbs"].comment = "water_level_cm / 100 + gauge_zero_m. " + DATUM
        ds["gauge_zero_m"].long_name = "Stored gauge zero-post elevation"
        ds["gauge_zero_m"].comment = DATUM
        ds["quality_flag"].description = (
            "0 reported, 1 gap fill, 2 parsed zero replaced (including dry and frozen codes), "
            "3 missing. " + NOTE
        )
        ds.datum = DATUM
        ds["water_level_cm"].comment = (
            "Negative stages are below gauge zero. See water_level_mbs for calculated elevations."
        )
        ds.gap_fill_method = (
            "Second-order polynomial interpolation with limits of 6 days for rivers and 15 days "
            "for reservoir/hydropower gauges. Parsed zeros, including dry and frozen codes, "
            "are replaced by calendar-date medians where available, then remaining gaps are "
            "subject to interpolation. Flags 1 and 2 distinguish fills from zero replacements."
        )
        ds.dataset_version = VERSION
        ds.history += "\n" + NOTE
    with netCDF4.Dataset(source / FILE) as before, netCDF4.Dataset(dest / FILE) as after:
        if after.datum != DATUM or after["gauge_zero_m"].comment != DATUM:
            raise ValueError("Inconsistent vertical reference metadata")
        for name, var in before.variables.items():
            var.set_auto_mask(False)
            after[name].set_auto_mask(False)
            expected = var[:]
            if name in ("water_level_cm", "water_level_mbs", "quality_flag"):
                expected[i, j] = 3 if name == "quality_flag" else np.nan
            np.testing.assert_array_equal(expected, after[name][:])
    path = dest / "REVISION_PROVENANCE.json"
    previous = json.loads(path.read_text())
    path.write_text(
        json.dumps(
            {
                "dataset_version": VERSION,
                "parent": previous,
                "input_sha256": SOURCE_SHA,
                "output_sha256": sha(dest / FILE),
                "script": "scripts/stage_qc.py",
                "exclusion": NOTE,
                "gauge_zero": DATUM,
                "flag_counts": np.bincount(f.ravel()).tolist(),
            },
            indent=2,
        )
        + "\n"
    )
    for name in ("README.md", "CHANGELOG.md"):
        path = dest / name
        text = path.read_text().replace(
            "# CAMELS-RU signed-stage candidate", "# CAMELS-RU signed-stage QC candidate"
        )
        start = text.index("**Source check required.**")
        end = text.index("\n\n", start)
        text = text[:start] + NOTE + "\n\n" + DATUM + text[end:]
        text = text.replace("Absolute elevation in metres", "Calculated elevation in metres")
        text = text.replace(
            "Restored 545,527 negative relative-stage readings at 378 stations.",
            "Before the exclusion, the signed rebuild restored 545,527 negative "
            "readings at 378 stations.",
        )
        text = text.replace(
            "Zero reading (0 cm) replaced by the gauge's day-of-year median",
            "Parsed zero (including dry and frozen codes) replaced by a calendar-date "
            "median or interpolation",
        )
        path.write_text(text)
    (dest / "SHA256SUMS").write_text("".join(f"{sha(dest / n)}  {n}\n" for n in sorted(hashes)))
    archive = dest.with_name(dest.name + ".zip")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for path in sorted(dest.iterdir()):
            z.write(path, dest.name + "/" + path.name)
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError("Archive failed CRC check")
    print(sha(dest / FILE), sha(archive))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    package(args.source, args.output)
