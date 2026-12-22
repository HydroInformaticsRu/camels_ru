"""Recompute the signed stage, fills, elevation and consistency screen from audited grids."""

import argparse
from pathlib import Path
import shutil
import sys

import netCDF4
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import rebuild_signed_stage as base, stage_qc
from scripts.package_dataset import stage_screen_from_discharge
from scripts.rebuild_stage_history import HISTORY, SUMMARY, annual_panel
from scripts.signed_stage_tables import reversions


def replay(parent, audit, output, discharge):
    """Verify every changed observation against the source-token ledger."""
    output.mkdir(parents=True, exist_ok=False)
    with netCDF4.Dataset(parent / base.FILE) as h:
        base.check_time(h)
        ids = h["gauge_id"][:].astype(str)
        old = h["water_level_cm"][:].filled(np.nan)
        of = h["quality_flag"][:].data
        types = h["gauge_type"][:].data
        zero = h["gauge_zero_m"][:].filled(np.nan)
        oldscreen = h["stage_discharge_screen"][:].data
    with np.load(audit / "stage.npz") as data:
        np.testing.assert_array_equal(ids, data["ids"])
        raw = data["raw"]
    x, f = base.before_range_check(raw, types)
    rv = reversions(ids, x, f)
    rv.to_csv(output / "water_level_reversion.csv", index=False)
    stage_qc.mask_source_error(ids, base.DATES, x, f)
    print(
        "flags",
        np.bincount(f.ravel()),
        "negative",
        np.sum(x < 0),
        "range checks",
        rv.sum(numeric_only=True),
        flush=True,
    )
    i, j = np.where(base.changed(x, old) | (of != f))
    df = pd.DataFrame(
        {
            "gauge_id": ids[i].astype(int),
            "date": base.DATES[j],
            "old_cm": old[i, j],
            "new_cm": x[i, j],
            "before": of[i, j],
            "after": f[i, j],
        }
    )
    print(pd.crosstab(df.before, df.after), flush=True)
    tokens = pd.read_csv(audit / "tokens.csv", parse_dates=["date"])
    df = df.merge(
        tokens[tokens.network != "discharge_xls"], on=["gauge_id", "date"], how="outer", validate="1:1"
    )
    df.to_csv(output / "stage_changes.csv", index=False)
    if (
        df.before.isna().any()
        or df[df.before == 0].reason.isna().any()
        or (df.after.eq(0) & df.before.ne(0)).any()
    ):
        raise ValueError("Unexplained changed observation")
    for column in ["min", "max", "mean"]:
        df[column] = pd.to_numeric(df[column].astype(str).str.replace(",", "."), errors="coerce")
    observed = df[df.reason == "annotation"]
    if not (
        observed.old_cm.gt(observed["max"]) & observed.new_cm.between(observed["min"], observed["max"])
    ).all():
        raise ValueError("Check daily stage against source extrema")
    np.testing.assert_array_equal(x[f == 0], raw[f == 0].astype("f4"))
    history = pd.read_csv(audit / HISTORY)
    stats = pd.read_csv(parent / SUMMARY, index_col="gauge_id")
    if stats.usable_zero_m.isna().sum() != 523:
        raise ValueError("Check prior zero decisions")
    np.testing.assert_array_equal(zero, stats.usable_zero_m.reindex(ids.astype(int)).to_numpy("f4"))
    if not history.query("gauge_id==5762 and year==2019 and selected").block.tolist() == [181]:
        raise ValueError("Unexpected Amgun block")
    screen = stage_screen_from_discharge(discharge, ids.tolist(), base.DATES, x, f, types)
    print("screen", np.unique(screen, return_counts=True), ids[screen != oldscreen], flush=True)
    arrays = {
        "water_level_cm": x,
        "quality_flag": f,
        "water_level_mbs": base.absolute_height(x, zero),
        "stage_discharge_screen": screen,
    }
    annual_panel(history, stats, arrays, ids).to_csv(output / "zero_history_345.csv")
    shutil.copyfile(parent / base.FILE, output / base.FILE)
    with netCDF4.Dataset(output / base.FILE, "r+") as h:
        for name, value in arrays.items():
            h[name][:] = value
        h.dataset_version = "ais-token-candidate"
        h.history += "\nRecomputed stage, flags, elevations and screens from audited tokens."
    with netCDF4.Dataset(output / base.FILE) as h, netCDF4.Dataset(parent / base.FILE) as src:
        for name, v in h.variables.items():
            v.set_auto_mask(False)
            src[name].set_auto_mask(False)
            np.testing.assert_array_equal(v[:], arrays[name] if name in arrays else src[name][:])
        assert np.isnan(arrays["water_level_mbs"][np.isnan(zero)]).all()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ["parent", "audit", "output", "discharge"]:
        cli.add_argument("--" + key, type=Path, required=True)
    replay(**vars(cli.parse_args()))
