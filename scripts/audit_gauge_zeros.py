"""Audit annual AIS gauge zeros against the station-level water-level NetCDF.

Keep every source block. Use the same first block per station-year as the
released daily grid. A label change alone does not establish a vertical shift.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import html
from pathlib import Path
import re
import sys

import netCDF4
import numpy as np
import pandas as pd
import xlrd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rebuild_signed_stage import DATES, FILE, NETWORKS, check_time, sha  # noqa: E402


def headers(path):
    """Read labelled headers directly, before the parser collapses station IDs."""
    data = path.read_bytes()
    if data.startswith(b"<meta"):
        text = data.decode()
        fields = re.findall(
            r'id="(kod_hp[rl]|year|river_post|lake_post|altitude|alt_system)">([^<]*)', text
        )
        if len(fields) != 5 * text.count("Отметка нуля"):
            raise ValueError(f"Incomplete HTML header in {path}")
        rows = []
        for i in range(0, len(fields), 5):
            block = fields[i : i + 5]
            keys = [k for k, _ in block]
            if (
                keys[0] not in ("kod_hpr", "kod_hpl")
                or keys[1] != "year"
                or keys[2] not in ("river_post", "lake_post")
                or keys[3:] != ["altitude", "alt_system"]
            ):
                raise ValueError(f"Unexpected HTML fields in {path}")
            rows.append([html.unescape(v).strip() for _, v in block])
    else:
        sheet = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
        offsets = [
            i for i in range(sheet.nrows) if str(sheet.cell_value(i, 0)).strip() == "Отметка нуля"
        ]
        if offsets != list(range(43, sheet.nrows - 34, 55)):
            raise ValueError(f"Unexpected XLS headers in {path}")
        rows = [[sheet.cell_value(i + j, 1) for j in range(-3, 2)] for i in offsets]
    return [
        [path.parent.name, path.name, j, int(g), int(y), name, float(z), system]
        for j, (g, y, name, z, system) in enumerate(rows)
    ]


def summarize(blocks):
    """Count numeric changes across years separately from within-year conflicts."""
    data = blocks.drop_duplicates(["gauge_id", "year"]).sort_values(["gauge_id", "year"]).copy()
    # Two unusable 2011 headers. Preserve the source token only in the raw audit.
    data["zero_m"] = data.zero_m.mask(data.zero_m == -99999)
    data["observed_m"] = data.zero_m.where(data.reported_days > 0)
    data["differs"] = data.zero_m.notna() & (data.zero_m != data.stored_m)
    data["mismatch_days"] = data.reported_days.where(data.differs, 0)
    data["other_label"] = ~data.system.isin(["БС", "БС 77"])
    result = data.groupby("gauge_id").agg(
        stored_m=("stored_m", "first"),
        years=("year", "size"),
        usable=("zero_m", "count"),
        observed_years=("observed_m", "count"),
        min_m=("zero_m", "min"),
        max_m=("zero_m", "max"),
        distinct_zeros=("zero_m", "nunique"),
        observed_zeros=("observed_m", "nunique"),
        systems=("system", "nunique"),
        other_label=("other_label", "any"),
        mismatch_years=("differs", "sum"),
        mismatch_days=("mismatch_days", "sum"),
    )
    result["span_m"] = (result.max_m - result.min_m).round(2)
    result["numeric_change"] = result.distinct_zeros > 1
    result["observed_year_change"] = result.observed_zeros > 1
    result["system_change"] = result.systems > 1
    return result


def transitions(blocks, gid, stage, flags):
    """Compare reported Dec 31 and Jan 1 stages at consecutive annual zero changes."""
    annual = blocks[blocks.selected].copy()
    annual["zero_m"] = annual.zero_m.replace(-99999, np.nan)
    prev = annual.groupby("gauge_id")[["year", "zero_m"]].shift()
    annual["prior_m"] = prev.zero_m
    annual["delta_m"] = (annual.zero_m - prev.zero_m).round(2)
    changes = annual.loc[
        (annual.year == prev.year + 1) & annual.delta_m.notna() & (annual.delta_m != 0),
        ["gauge_id", "year", "prior_m", "zero_m", "delta_m"],
    ].copy()
    i = pd.Index(gid).get_indexer(changes.gauge_id)
    j = DATES.get_indexer(pd.to_datetime(changes.year.astype(str) + "-01-01"))
    if (i < 0).any() or (j < 1).any():
        raise ValueError("Invalid transition date or gauge")
    for day, key in [(j - 1, "dec31_cm"), (j, "jan01_cm")]:
        changes[key] = np.where(flags[i, day] == 0, stage[i, day], np.nan)
    changes["stage_step_m"] = (changes.jan01_cm.astype(float) - changes.dec31_cm) / 100
    changes["step_if_applied_m"] = (changes.stage_step_m + changes.delta_m).round(6)
    return changes


def audit(source, candidate, manifest, output):
    """Require the original workbook inventory and match network, year and station."""
    inventory = pd.read_csv(manifest)
    files = [p for n in NETWORKS for p in (source / n).glob("*.xls")]
    expected = {
        Path(row.workbook).parts[-2:]: (row.sha256, row.gauges) for row in inventory.itertuples()
    }
    if len(files) != len(inventory) or {p.parts[-2:] for p in files} != set(expected):
        raise ValueError("Workbook inventory mismatch")
    rows = []
    with ProcessPoolExecutor(6) as pool:
        for path, group in zip(files, pool.map(headers, files), strict=True):
            if (sha(path), len({r[3] for r in group})) != expected[path.parts[-2:]]:
                raise ValueError(f"Source mismatch at {path}")
            rows.extend(group)
    raw = pd.DataFrame(rows, columns="network file block gauge_id year name zero_m system".split())
    if not np.allclose(raw.zero_m, raw.zero_m.round(2), atol=1e-8, rtol=0) or raw.system.isna().any():
        raise ValueError("Review header precision and missing labels")
    raw["zero_m"] = raw.zero_m.round(2)
    with netCDF4.Dataset(candidate / FILE) as ds:
        check_time(ds)
        gid = ds["gauge_id"][:].astype(int)
        types = ds["gauge_type"][:].data
        flags = ds["quality_flag"][:].data
        stage = ds["water_level_cm"][:].filled(np.nan)
        zero = ds["gauge_zero_m"][:].filled(np.nan)
    selected = types >= 0
    stored = zero[selected].astype(float).round(2)
    np.testing.assert_array_equal(stored.astype("f4"), zero[selected])
    grid = pd.concat(
        [
            pd.DataFrame(
                {
                    "gauge_id": gid[selected],
                    "network": np.array(NETWORKS)[types[selected]],
                    "year": y,
                    "stored_m": stored,
                    "reported_days": (flags[selected][:, DATES.year == y] == 0).sum(1),
                }
            )
            for y in DATES.year.unique()
        ]
    )
    keys = ["network", "gauge_id", "year"]
    all_rows = raw.merge(grid, on=keys, how="outer", validate="many_to_one", indicator=True)
    if (all_rows.loc[all_rows._merge == "right_only", "reported_days"] > 0).any():
        raise ValueError("Reported stages without a matching source header")
    blocks = all_rows[all_rows._merge == "both"].drop(columns="_merge").copy()
    if blocks.groupby(keys).file.nunique().max() != 1:
        raise ValueError("Multiple workbooks for a station-year")
    blocks = blocks.sort_values([*keys, "block"])
    blocks["selected"] = ~blocks.duplicated(keys)
    blocks["reported_days"] = blocks.reported_days.where(blocks.selected).astype("Int64")
    stats = summarize(blocks)
    np.testing.assert_array_equal(stats.index.to_numpy(), np.sort(gid[selected]))
    stats.insert(0, "network", blocks.groupby("gauge_id").network.first())
    multiple = blocks.groupby(keys)
    for col, name in [("zero_m", "duplicate_zero_conflicts"), ("system", "duplicate_label_conflicts")]:
        stats[name] = multiple[col].nunique().gt(1).groupby("gauge_id").sum()
    output.mkdir(parents=True, exist_ok=False)
    blocks.rename(columns={"zero_m": "source_zero_raw_m"}).to_csv(
        output / "source_blocks.csv", index=False
    )
    stats.to_csv(output / "gauge_zero_audit.csv")
    transitions(blocks, gid, stage, flags).to_csv(output / "january_transitions.csv", index=False)
    print(
        stats.groupby("network")[
            [
                "numeric_change",
                "observed_year_change",
                "system_change",
                "mismatch_years",
                "mismatch_days",
                "duplicate_zero_conflicts",
                "duplicate_label_conflicts",
            ]
        ]
        .sum()
        .to_string()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("ais", "candidate", "manifest", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    cfg = parser.parse_args()
    audit(cfg.ais, cfg.candidate, cfg.manifest, cfg.output)
