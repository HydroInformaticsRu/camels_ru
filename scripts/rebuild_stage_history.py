"""Reparse the pinned AIS archive and build a new CAMELS-RU level-history candidate."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import shutil
import sys
import zipfile

import geopandas as gpd
import netCDF4
import numpy as np
import pandas as pd

from data_processing.ais import level_to_csv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import rebuild_signed_stage as base, stage_qc  # noqa: E402
from scripts.package_dataset import check_inventory_heights  # noqa: E402

VERSION = "stage-history-candidate"
HISTORY = "camels_ru_stage_history.csv"
SUMMARY = "camels_ru_gauge_zeros.csv"
PARENT = "a1b07ac9acac8f4db86f8e3e1d324334015ca47a13e689217eaaac545e6d6535"
MANIFEST = "5a29ad44b0c9985fb0af37d9e543fdb78af0a7140691ef994faa1391f866fd4f"


def parse(job):
    """Keep the workbook row that supplied each daily block."""
    path, folder, expected, n = job
    if base.sha(path) != expected:
        raise ValueError(f"Workbook digest changed: {path}")
    rows = []
    labels = level_to_csv(path, folder / path.parent.name, history=rows, historical=True)
    if len(labels) != n or len(rows) < n:
        raise ValueError(f"Incomplete parse of {path}")
    return pd.DataFrame(rows).assign(network=path.parent.name, file=path.name)


def parse_all(source, manifest, folder, workers):
    """Validate all river and GTS files before joining by station and date."""
    if base.sha(manifest) != MANIFEST:
        raise ValueError("Expected the pinned 346-workbook inventory")
    jobs = [
        (source.joinpath(*Path(r.workbook).parts[-2:]), folder, r.sha256, r.gauges)
        for r in pd.read_csv(manifest).itertuples()
    ]
    if {j[0] for j in jobs} != {p for net in base.NETWORKS for p in (source / net).glob("*.xls")}:
        raise ValueError("Workbook inventory mismatch")
    folder.mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(workers) as pool:
        blocks = pd.concat(pool.map(parse, jobs), ignore_index=True)
    if len(blocks) != 47307:
        raise ValueError("Expected 47307 source blocks")
    blocks.to_csv(folder / "blocks.csv", index=False)
    return blocks


def station_summary(history, inventory):
    """Retain a station zero only when all source blocks support it."""
    groups = history.groupby("gauge_id")
    zero = history.zero_m.replace(-99999, np.nan)
    valid = zero.groupby(history.gauge_id)
    from scripts.ParseAisHData import history_heights

    heights = history_heights(history).height.astype(float).round(2)
    result = pd.DataFrame(
        {
            "header_years": groups.year.nunique(),
            "blocks": groups.size(),
            "distinct_zeros": valid.nunique(),
            "min_m": valid.min(),
            "max_m": valid.max(),
            "systems": groups.system.agg(lambda x: " | ".join(sorted(set(x)))),
            "missing_zero": valid.count() != groups.size(),
            "unclear_system": ~history.system.isin(["БС", "БС 77"]).groupby(history.gauge_id).all(),
            "inventory_height_m": inventory.height.reindex(heights.index).round(2),
        }
    )
    result["selected_zeros"] = zero[history.selected].groupby(history.gauge_id).nunique()
    result["span_m"] = (result.max_m - result.min_m).round(2)
    result["competing_stages"] = result.index == 5762
    result["usable_zero_m"] = check_inventory_heights(heights, inventory.height)
    result["inventory_disagrees"] = heights.notna() & result.usable_zero_m.isna()
    hold = (
        (result.distinct_zeros != 1)
        | result.missing_zero
        | result.unclear_system
        | result.competing_stages
        | result.inventory_disagrees
    )
    np.testing.assert_array_equal(result.usable_zero_m.isna(), hold)
    return result.sort_index()


def read_inventory(path):
    """Use only the gauge ID, name and height, without any spatial operations."""
    if base.sha(path) != "eb7e009825c031c4a21e1db8548737b1563f86a7dad195ea34fd34a1a04b9cd1":
        raise ValueError("Station inventory changed, review before proceeding")
    data = gpd.read_file(path, columns=["gauge_id", "name_ru", "height"], ignore_geometry=True)
    return data.astype({"gauge_id": int}).set_index("gauge_id", verify_integrity=True)


def reconcile(blocks, inventory, ids, types, previous):
    """Match the audited roster and require independent header agreement."""
    stations = pd.DataFrame(
        {"gauge_id": ids[types >= 0].astype(int), "network": np.array(base.NETWORKS)[types[types >= 0]]}
    )
    history = blocks.merge(stations, on=["gauge_id", "network"], validate="many_to_one")
    key = ["network", "file", "block", "gauge_id", "year"]
    for name, digest in [
        ("source_blocks.csv", "0d4722f293b1421a7e5da62b08f0b40cc193ff708e0e2e532b45d0c9a3e1c556"),
        ("gauge_zero_audit.csv", "6a7dc63e91c1819d411681ab8d1ed48f1f818a8f369b95811d3d1de9d39fe7f1"),
    ]:
        if base.sha(previous / name) != digest:
            raise ValueError(f"Unreviewed prior audit: {name}")
    prior = pd.read_csv(previous / "source_blocks.csv")
    history = history.sort_values(key).reset_index(drop=True)
    prior = prior.sort_values(key).reset_index(drop=True)
    pd.testing.assert_frame_equal(history[key], prior[key], check_dtype=False)
    np.testing.assert_array_equal(history.zero_m, prior.source_zero_raw_m)
    np.testing.assert_array_equal(history.system, prior.system)
    history["prior_selected"] = prior.selected
    history["inventory_name"] = history.gauge_id.map(inventory.name_ru)
    history["zero_m"] = history.zero_m.replace(-99999, np.nan)
    history["prior_zero_m"] = prior.stored_m
    history["source_year_status"] = np.select(
        [~history.selected, ~history.prior_selected, history.reported_days == 0],
        ["alternate", "recovered", "no_reported_stage"],
        default="retained",
    )
    if not history.groupby(["gauge_id", "year"]).selected.sum().eq(1).all():
        raise ValueError("Expected one selected block per station-year")
    recovered = history[history.selected & ~history.prior_selected]
    if len(recovered) != 81 or recovered.reported_days.sum() != 29128:
        raise ValueError("Unexpected block recovery")
    if not history.loc[~history.selected & history.prior_selected, "reported_days"].eq(0).all():
        raise ValueError("Replacement would discard reported stages")
    stats = station_summary(history, inventory)
    original = pd.read_csv(previous / "gauge_zero_audit.csv", index_col="gauge_id")
    np.testing.assert_array_equal(original.index, stats.index)
    stats["prior_numeric_change"] = original.numeric_change
    stats["prior_zero_m"] = original.stored_m
    stats["recovered_days"] = (
        recovered.groupby("gauge_id").reported_days.sum().reindex(stats.index, fill_value=0)
    )
    if stats.loc[stats.prior_numeric_change, "usable_zero_m"].notna().any():
        raise ValueError("A previously disputed zero would be released")
    history["zero_withheld"] = history.gauge_id.map(stats.usable_zero_m.isna())
    return history.sort_values(["gauge_id", "year", "block"]), stats


def rebuild_arrays(parent, fragments, stats, audit):
    """Replay the same interpolation, provenance, range and outlier rules."""
    with netCDF4.Dataset(parent / base.FILE) as ds:
        base.check_time(ds)
        ids = ds["gauge_id"][:].astype(str)
        types = ds["gauge_type"][:].data
        old = ds["water_level_cm"][:].filled(np.nan)
        oldflag = ds["quality_flag"][:].data
        oldscreen = ds["stage_discharge_screen"][:].data
        oldabs = ds["water_level_mbs"][:].filled(np.nan)
    raw, duplicates = base.merge(fragments, ids, types)
    if duplicates:
        raise ValueError("Duplicate daily output after parsing")
    stage, flags = base.fill(raw, types)
    stage_qc.mask_source_error(ids, base.DATES, stage, flags)
    new_obs = (flags == 0) & (oldflag != 0)
    changed = base.changed(stage, old)
    if (
        new_obs.sum() != 29128
        or np.any(changed & (oldflag != 3))
        or np.any((flags != oldflag) & ~changed)
    ):
        raise ValueError("Unexpected changes to previously stored records")
    ix = pd.Index(ids.astype(int))
    np.testing.assert_array_equal(new_obs.sum(1), stats.recovered_days.reindex(ix, fill_value=0))
    zero = stats.usable_zero_m.reindex(ix).to_numpy("f4")
    elevation = base.absolute_height(stage, zero)
    retained = np.isfinite(elevation) & np.isfinite(oldabs)
    np.testing.assert_array_equal(elevation[retained], oldabs[retained])
    with netCDF4.Dataset(parent / "camels_ru_discharge.nc") as ds:
        base.check_time(ds)
        np.testing.assert_array_equal(ids, ds["gauge_id"][:].astype(str))
        q = ds["discharge_m3s"][:].filled(np.nan)
        valid = (ds["quality_flag"][:] == 0).filled(False)
    rho, code = base.consistency(q, stage, valid & (flags == 0))
    i, j = np.where(changed)
    pd.DataFrame(
        {"gauge_id": ids[i], "date": base.DATES[j], "stage_cm": stage[i, j], "flag": flags[i, j]}
    ).to_csv(audit / "stage_changes.csv", index=False)
    pd.DataFrame(
        {
            "gauge_id": ids,
            "before": oldscreen,
            "after": code,
            "rho": rho,
            "added_observations": new_obs.sum(1),
            "added_fills": (changed & (flags == 1)).sum(1),
            "withheld_elevation_days": (np.isfinite(stage) & ~np.isfinite(elevation)).sum(1),
        }
    ).to_csv(audit / "impact.csv", index=False)
    print(
        "Quality counts",
        np.bincount(flags.ravel()),
        "screen",
        np.unique(code, return_counts=True),
        "changed classifications",
        ids[code != oldscreen],
        "median",
        np.nanmedian(rho),
        "zero range",
        np.nanmin(zero),
        np.nanmax(zero),
        "elevation range",
        np.nanmin(elevation),
        np.nanmax(elevation),
        "withheld",
        stats.usable_zero_m.isna().sum(),
        flush=True,
    )
    return {
        "water_level_cm": stage,
        "quality_flag": flags,
        "water_level_mbs": elevation,
        "gauge_zero_m": zero,
        "stage_discharge_screen": code,
    }


def write_level(parent, package, arrays):
    """Keep the original station and time axes, storage layout and flags."""
    target = package / base.FILE
    shutil.copyfile(parent / base.FILE, target)
    with netCDF4.Dataset(target, "r+") as ds:
        for name, value in arrays.items():
            ds[name][:] = value
        ds.dataset_version = VERSION
        ds.datum = "Screened station zeros. Disputed or unclear vertical references withheld."
        ds["gauge_zero_m"].long_name = "Screened station gauge zero"
        ds["gauge_zero_m"].source = "AIS GMVO annual source blocks and CAMELS-RU gauge inventory"
        ds["gauge_zero_m"].comment = f"NaN if withheld or no record. See {SUMMARY} and {HISTORY}."
        ds[
            "water_level_mbs"
        ].comment = "water_level_cm / 100 + gauge_zero_m. Missing if stage or zero is missing."
        ds["water_level_mbs"].source = ds["gauge_zero_m"].source
        ds["water_level_cm"].comment = (
            "Signed relative stage. At 5762 in 2019 the complete block is retained. "
            "See camels_ru_stage_conflicts.csv for the 41 competing readings."
        )
        ds.history += (
            "\nReparsed duplicate blocks, screened gauge zeros and recomputed fills and stage screens."
        )
    with netCDF4.Dataset(target) as ds, netCDF4.Dataset(parent / base.FILE) as src:
        for key, v in ds.variables.items():
            v.set_auto_mask(False)
            src[key].set_auto_mask(False)
            np.testing.assert_array_equal(v[:], arrays[key] if key in arrays else src[key][:])


def annual_panel(history, stats, arrays, ids):
    """Report each of the 16 years, leaving absent headers and unsupported boundaries blank."""
    affected = stats.index[stats.prior_numeric_change]
    grid = pd.MultiIndex.from_product([affected, range(2008, 2024)], names=["gauge_id", "year"])
    key = ["gauge_id", "year"]
    df = history[history.selected].set_index(key).reindex(grid)
    alternate = history[~history.selected].set_index(key)
    df["alternate_zero_m"] = alternate.zero_m
    df["alternate_system"] = alternate.system
    df["source_year_status"] = df.source_year_status.fillna("no_header")
    df["prior_zero_m"] = stats.prior_zero_m.reindex(affected).repeat(16).values
    df["inventory_height_m"] = stats.inventory_height_m.reindex(affected).repeat(16).values
    df["zero_withheld"] = True
    df["reported_zero_change_m"] = (df.zero_m - df.groupby(level=0).zero_m.shift()).round(2)
    stage, flag = arrays["water_level_cm"], arrays["quality_flag"]
    ix = pd.Index(ids.astype(int)).get_indexer(affected)
    if (ix < 0).any():
        raise ValueError("Missing station in annual panel")
    obs = np.where(flag[ix] == 0, stage[ix], np.nan)
    days = []
    med = []
    steps = []
    for year in range(2008, 2024):
        yr = obs[:, base.DATES.year == year]
        days.append(np.isfinite(yr).sum(1))
        med.append(pd.DataFrame(yr).median(axis=1).to_numpy())
        j = base.DATES.get_loc(f"{year}-01-01")
        steps.append((obs[:, j] - obs[:, j - 1]) / 100 if j else np.full(len(ix), np.nan))
    df["flag0_days"] = np.column_stack(days).ravel()
    df["median_stage_cm"] = np.column_stack(med).ravel()
    df["dec31_jan01_stage_change_m"] = np.column_stack(steps).ravel().round(5)
    df["step_if_annual_zeros_applied_m"] = (
        df.reported_zero_change_m + df.dec31_jan01_stage_change_m
    ).round(5)
    return df


def document(parent, package, stats, arrays):
    """Describe exactly the candidate and distinguish header evidence from applied zeros."""
    note = (
        "Recovered 29,128 reported relative stages from 81 station-years at nine gauges. "
        "Four additional days are interpolated (flag 1). Gauge 78040 on 2012-03-03 remains missing. "
        "No previous reported stage or discharge grade changed.\n\n"
        "The gauge zero and calculated elevation are missing for all years at 523 stations. "
        "All source blocks must have a single usable numeric zero and only Baltic labels "
        "(БС or БС 77). The station inventory must agree to 0.01 m where available. "
        "The conflicting records at 5762 also preclude elevation. A missing elevation "
        "does not invalidate relative stage. These screens do not verify a common datum.\n"
    )
    for name in ("README.md", "CHANGELOG.md"):
        text = (parent / name).read_text()
        if name == "README.md":
            text = (
                "# CAMELS-RU stage-history candidate\n\nLocal candidate for review. No new deposit.\n\n"
                + note
                + "\n"
                + text[text.index("A large-sample") :]
            )
            fills = int((arrays["quality_flag"] == 1).sum())
            if text.count("10,041 gauge-days") != 1:
                raise ValueError("Unexpected parent stage fill table")
            text = text.replace("10,041 gauge-days", f"{fills:,} gauge-days")
            row = next(
                line for line in text.splitlines() if line.startswith("| `camels_ru_water_level.nc`")
            )
            text = text.replace(
                row,
                "| `camels_ru_water_level.nc` | NetCDF-4 | Signed stage (cm) for 2,989 "
                "stations. Calculated elevation (m) uses the screened gauge zero plus stage "
                "divided by 100. The May–October screen requires 365 pairs flagged 0 in "
                "both files and nonconstant series. Of 2,108 assessed gauges, 124 have "
                "Spearman correlations below 0.5. |\n"
                "| `camels_ru_stage_history.csv` | CSV | Every source block for these "
                "stations. Zero-based block numbers within each file. Only selected blocks "
                "supply stage. Reported days count nonzero parsed values before the 78040 "
                "exclusion. Blank zeros represent unusable headers. No row implies no "
                "source block. |\n"
                "| `camels_ru_gauge_zeros.csv` | CSV | Station-level evidence. Only "
                "usable_zero_m enters elevation calculations. prior_zero_m and the "
                "inventory height are comparison fields. inventory_disagrees identifies "
                "additional exclusions after the source checks. |\n"
                "| `camels_ru_stage_conflicts.csv` | CSV | Both values at the 41 "
                "conflicting dates at 5762 in 2019. The 365-day block supplies the series. "
                "The 41-day alternate is retained here only. |",
            )
        else:
            text = "# Stage-history revision\n\n" + note + "\n## Previous candidate\n\n" + text
        (package / name).write_text(text)
    meta = {
        "dataset_version": VERSION,
        "script": "scripts/rebuild_stage_history.py",
        "parent_water_level_sha256": PARENT,
        "workbook_manifest_sha256": MANIFEST,
        "parent": json.loads((parent / "REVISION_PROVENANCE.json").read_text()),
        "water_level_sha256": base.sha(package / base.FILE),
        "withheld": int(stats.usable_zero_m.isna().sum()),
        "flag_counts": np.bincount(arrays["quality_flag"].ravel()).tolist(),
        "changes": note,
    }
    (package / "REVISION_PROVENANCE.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n"
    )
    (package / "SHA256SUMS").write_text(
        "".join(f"{base.sha(p)}  {p.name}\n" for p in sorted(package.iterdir()))
    )


def build(source, parent_dir, inventory_path, output, workers):
    """Use a fresh destination and fail closed on unexpected inputs or data changes."""
    from scripts.verify_stage_blocks import check_duplicates

    parent = parent_dir / "CAMELS_RU_stage_qc_candidate"
    prior = parent_dir / "audit"
    if base.sha(parent / base.FILE) != PARENT:
        raise ValueError("Expected the signed QC candidate")
    inventory = read_inventory(inventory_path)
    output.mkdir(parents=True, exist_ok=False)
    audit = output / "audit"
    audit.mkdir()
    package = output / "CAMELS_RU_stage_history_candidate"
    package.mkdir()
    for line in (parent / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        if Path(name).name != name or base.sha(parent / name) != digest:
            raise ValueError(f"Invalid source manifest entry: {name}")
        if name not in (base.FILE, "README.md", "CHANGELOG.md", "REVISION_PROVENANCE.json"):
            shutil.copyfile(parent / name, package / name)
            if base.sha(package / name) != digest:
                raise ValueError(f"Copy mismatch: {name}")
    fragments = output / "fragments"
    blocks = parse_all(source, prior / "workbooks.csv", fragments, workers)
    with netCDF4.Dataset(parent / base.FILE) as ds:
        ids = ds["gauge_id"][:].astype(str)
        history, stats = reconcile(blocks, inventory, ids, ds["gauge_type"][:].data, prior)
    history.to_csv(package / HISTORY, index=False)
    stats.to_csv(package / SUMMARY)
    arrays = rebuild_arrays(parent, fragments, stats, audit)
    if stats.usable_zero_m.isna().sum() != 523 or (arrays["quality_flag"] == 1).sum() != 10045:
        raise ValueError("Unexpected elevation or interpolation counts")
    write_level(parent, package, arrays)
    check_duplicates(source, history, package / base.FILE, audit).to_csv(
        package / "camels_ru_stage_conflicts.csv", index=False
    )
    annual_panel(history, stats, arrays, ids).to_csv(audit / "zero_history_345.csv")
    document(parent, package, stats, arrays)
    write_archive(package)


def write_archive(package):
    """Write all final package members and verify the resulting archive."""
    archive = package.with_name(package.name + ".zip")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for path in sorted(package.iterdir()):
            z.write(path, package.name + "/" + path.name)
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError("Archive CRC mismatch")
    print("Verified", base.sha(archive))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("ais", "parent", "inventory", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    cfg = parser.parse_args()
    build(cfg.ais, cfg.parent, cfg.inventory, cfg.output, cfg.workers)
