"""Assemble the signed-flow candidate from the replayed observation and grade products."""

import argparse
import json
from pathlib import Path
import shutil
import sys

import netCDF4
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.audit_ais_workbooks import MANIFEST, verify_parent
from scripts.rebuild_flow_products import (
    DISCHARGE,
    GAUGE_SUMMARY,
    SIGNATURES,
    SIGNATURES_SUMMARY,
    YEAR_FLAGS,
    YEAR_GRADES,
)
from scripts.rebuild_signed_stage import DATES, sha
from scripts.rebuild_stage_history import write_archive

# REVISION_PROVENANCE.json, source_manifest, DOI 10.5281/zenodo.25504706.
# This replay has a pinned parent and workbook inventory. Pin its five derived
# products as well: the observation ledger cannot detect stale signatures.
FLOW_SHA256 = {
    YEAR_FLAGS: "05cb54922043eb2c0da23b7cf3de2560352ce09a964263164ee1a166c771fc3e",
    YEAR_GRADES: "73ff74366fca0ef27650b44efd67974951e18ea40ff012a4f08b288f0a52dd94",
    GAUGE_SUMMARY: "086748c1b91155d05c96a4178e0884e5bb83f8b80e9e241cf3d0bd3480677b03",
    SIGNATURES: "6898be4cef62470651ec140c42e43f80799cec8b350929429f6b4ee37c162e64",
    SIGNATURES_SUMMARY: "bde68524a5171e77334dd5619f23f8170e3c97fab9def5f843913a81e7ab7188",
}

NOTE = (
    "The parser now preserves the signs of 811 reported discharges. At 49001 (747 "
    "days) and 70085 (63 days), the signed series reproduce the monthly minima in "
    "all 57 affected months. The isolated −1.09 m³/s at 10524 on 2012-04-05 is "
    "retained as printed and remains uncertain. At 12115 on 2023-08-15 we use the "
    "numeric field 4.30 m³/s in ‘4.3 ю5’. The earlier 4.35 matches the printed "
    "monthly mean after rounding, but the daily values disagree with the printed "
    "maximum. The intended precision is unresolved.\n\nThe original critical "
    "negative_values rule still applies. It triggers in 22 assessed years, "
    "including one already graded F. There are 21 changed annual grades. Gauge "
    "49001 moves from B to F and 70085 from B to D. These grades describe "
    "suitability for conventional runoff analysis. They do not prove a measurement "
    "error. Both discharge variables and all derived signatures use signed inputs. "
    "At 49001 the mean annual Q95 is −1.82511 mm/day. Interpret low flows, "
    "baseflow separation and half-flow dates cautiously when flow changes sign.\n\n"
    "The stage correction separates readings from annotations at 41 cells and flags"
    " 15 lone dots as gap fills. The earlier recovery of 29,128 readings, block 181"
    " at 5762, the exclusion at 78040 and the 523 withheld elevations are "
    "preserved. All 868 revised station-days are documented in "
    "camels_ru_ais_corrections.csv. The frozen draft remains unchanged.\n"
)


def ledger(parent, package, audit):
    """Match every changed station-day to its original token and flag, including equal-valued fills."""
    rows = pd.read_csv(audit / "tokens.csv")
    for var, field, units in [
        ("discharge", "discharge_m3s", "m3 s-1"),
        ("water_level", "water_level_cm", "cm"),
    ]:
        subset = rows[rows.network.str.startswith("discharge") == (var == "discharge")]
        for base, key in [(parent, "previous"), (package, "candidate")]:
            with netCDF4.Dataset(base / f"camels_ru_{var}.nc") as ds:
                x = ds[field][:].filled(np.nan)
                f = ds["quality_flag"][:].data
                ids = pd.Index(ds["gauge_id"][:].astype(int))
                ij = ids.get_indexer(subset.gauge_id), DATES.get_indexer(pd.to_datetime(subset.date))
                if min(map(min, ij)) < 0:
                    raise ValueError("Source coordinates missing")
                rows.loc[subset.index, key] = x[ij].astype(str)
                rows.loc[subset.index, key + "_flag"] = f[ij]
                rows.loc[subset.index, "units"] = units
                if key == "previous":
                    old, flags = x, f
                else:
                    diff = ~((old == x) | (np.isnan(old) & np.isnan(x))) | (flags != f)
                    if diff.sum() != len(subset) or not diff[ij].all():
                        raise ValueError("Incomplete token ledger")
                    original = subset.reason != "dot"
                    np.testing.assert_array_equal(
                        x[ij][original], subset.parsed[original].to_numpy("f4")
                    )
                    np.testing.assert_array_equal(f[ij], (~original).astype(int))
    for key in ["candidate_flag", "previous_flag"]:
        rows[key] = rows[key].astype(int)
    if len(rows) != 868 or (rows.candidate.astype(float) < 0).sum() != 811:
        raise ValueError("Unexpected revision")
    rows.to_csv(package / "camels_ru_ais_corrections.csv", index=False)


def document(parent, package, audit):
    """Describe the reviewed changes without modifying earlier candidate documentation."""
    readme = (parent / "README.md").read_text()
    readme = (
        "# CAMELS-RU AIS token revision\n\nLocal candidate for review. No new deposit.\n\n"
        + NOTE
        + "\n"
        + readme[readme.index("The gauge zero and calculated elevation") :]
    )
    readme = readme.replace(
        "| `camels_ru_stage_history.csv`",
        "| `camels_ru_ais_corrections.csv` | CSV | Source workbook, zero-based block, "
        "token, parsed number, monthly summaries as printed, earlier and revised values"
        " and flags. Units refer to daily values. The previous columns refer to the "
        "stage-history candidate. |\n| `camels_ru_stage_history.csv`",
    )
    for old, new in [
        ("| 807 |", "| 805 |"),
        ("| 178 |", "| 179 |"),
        ("| Any critical flag | 14 |", "| All assessed years F | 15 |"),
        ("1,873", "1,871"),
        ("10,045", "10,060"),
    ]:
        if readme.count(old) != 1:
            raise ValueError(old)
        readme = readme.replace(old, new)
    (package / "README.md").write_text(readme)
    (package / "CHANGELOG.md").write_text(
        "# AIS token revision\n\n"
        + NOTE
        + "\n## Previous candidate\n\n"
        + (parent / "CHANGELOG.md").read_text()
    )
    meta = {
        "dataset_version": "ais-token-candidate",
        "script": "scripts/package_ais_candidate.py",
        "parent": json.loads((parent / "REVISION_PROVENANCE.json").read_text()),
        "parent_manifest": sha(parent / "SHA256SUMS"),
        "workbook_manifest": sha(audit / "files.csv"),
        "changes": NOTE,
    }
    (package / "REVISION_PROVENANCE.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n"
    )
    (package / "SHA256SUMS").write_text(
        "".join(f"{sha(p)}  {p.name}\n" for p in sorted(package.iterdir()))
    )


def verify_flow_products(folder):
    """Reject mixed release inputs, including a single stale signature or grade table."""
    for name, digest in FLOW_SHA256.items():
        if sha(folder / name) != digest:
            raise ValueError(f"{name} differs from the reviewed v1.0.1 flow products")


def build(parent, audit, stage, discharge, products, output):
    """Copy the unchanged assets only from the verified parent and verify the revision before zipping."""
    verify_parent(parent)
    if sha(audit / "files.csv") != MANIFEST:
        raise ValueError("Wrong source inventory")
    verify_flow_products(products)
    output.mkdir(parents=True, exist_ok=False)
    sources = dict.fromkeys(FLOW_SHA256, products)
    sources.update(
        {DISCHARGE: discharge, "camels_ru_water_level.nc": stage, "camels_ru_stage_history.csv": audit}
    )
    for line in (parent / "SHA256SUMS").read_text().splitlines():
        _, name = line.split()
        if name in {"CHANGELOG.md", "README.md", "REVISION_PROVENANCE.json"}:
            continue
        shutil.copyfile(sources.get(name, parent) / name, output / name)
    verify_flow_products(output)
    ledger(parent, output, audit)
    document(parent, output, audit)
    write_archive(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("parent", "audit", "stage", "discharge", "products", "output"):
        cli.add_argument("--" + key, type=Path, required=True)
    build(**vars(cli.parse_args()))
