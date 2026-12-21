"""Re-read every AIS grid on the original calendar and audit token changes."""

import argparse
import calendar
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import re
import sys

import netCDF4
import numpy as np
import pandas as pd

from data_processing.ais import daily_grid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rebuild_signed_stage import DATES, sha
from scripts.verify_stage_blocks import read_grid

MANIFEST = "ab0e6641bd9471fa72f0d8a134d3c4b2062776cba44986619dc99e1e63f3cae2"
PARENT = "4740ab7fd848efe86fdd1934e3012a47268396114de47262bd12fbe901c053e5"


@lru_cache(maxsize=65536)
def independent(token):
    """Second extraction from the raw cell, without merging digit groups."""
    t = token.replace("−", "-").replace(",", ".").replace(" .", ".")
    if t.startswith(("I ", "F ", "^ ")):
        t = t[2:].strip()
    if t.startswith(("прсх", "прмз")):
        return 0.0
    m = re.match(r"^[-+]?\d+(?:\.\d*)?", t)
    return float(m[0]) if m and m[0] != "-9999" else np.nan


@lru_cache(maxsize=65536)
def previous_number(token, q):
    """Number before the token fix, with lone dots handled as a separate case."""
    t = re.sub("[^0-9.]", "", token.replace("прмз", "0").replace("прсх", "0").replace(",", "."))
    if t in ("", "."):
        return np.nan
    return float(t) * (-1 if not q and token.startswith(("-", "−")) else 1)


def inspect(path):
    """Read calendar slots in both workbook encodings and log changed tokens."""
    q = path.parent.name == "discharge_xls"
    grid, start, stride = read_grid(path)
    if q:
        start, stride = (4, 47) if start == 52 else (19, 53)
    offset = 5 if q else 7
    rows = []
    exceptions = []
    total = 0
    for b, i in enumerate(range(start, len(grid) - offset - 30, stride)):
        gid = int(grid[i, 1])
        y = int(grid[i + 1, 1])
        if y != int(path.stem.split("_")[-1]):
            raise ValueError((path, gid, y))
        original = grid[i + offset : i + offset + 31, 1:13]
        vals = daily_grid(original, y)
        tokens = [
            str(t).strip() for m in range(1, 13) for t in original[: calendar.monthrange(y, m)[1], m - 1]
        ]
        separate = np.array([independent(t) for t in tokens])
        np.testing.assert_array_equal(vals, separate, err_msg=f"{path.name} {b}")
        old = np.array([previous_number(t, q) for t in tokens])
        diff = ~((old == vals) | (np.isnan(old) & np.isnan(vals)))
        for j in np.flatnonzero(diff | np.equal(tokens, ".")):
            day = pd.Timestamp(y, 1, 1) + pd.Timedelta(days=int(j))
            m = day.month
            reason = "dot" if tokens[j] == "." else "signed Q" if q and vals[j] < 0 else "annotation"
            summary = grid[i + offset + 35 : i + offset + 38, m]
            exceptions.append(
                [path.parent.name, path.name, gid, b, day.date(), tokens[j], reason, vals[j], *summary]
            )
        rows.append((gid, y, b, vals, grid[i + 3, 1] if not q else None))
        total += len(vals)
    return (path.parent.name + "-" + path.name, len(rows), total, sha(path)), rows, exceptions


def select_stage(path, row, blocks, seen, history):
    """Reuse the reviewed block selection only after matching the source identity."""
    g, y, b, vals, zero = row
    key = path.parent.name, path.name, b
    if key not in blocks:
        return False
    r = blocks[key]
    if (g, y) != (r.gauge_id, r.year):
        raise ValueError(key)
    z = pd.to_numeric(zero, errors="coerce")
    if not (z == r.zero_m or (pd.isna(r.zero_m) and (pd.isna(z) or z == -99999))):
        raise ValueError(key)
    seen.add(key)
    history.loc[r.Index, "reported_days"] = int((np.isfinite(vals) & (vals != 0)).sum())
    return r.selected


def verify_parent(parent):
    """Check all files in the prior reviewed local candidate."""
    if sha(parent / "SHA256SUMS") != PARENT:
        raise ValueError("Unexpected stage-history input")
    for line in (parent / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        if sha(parent / name) != digest:
            raise ValueError(name)


def check_months(tokens, ids, raw):
    """Compare signed discharge with the workbook monthly summaries, preserving gaps."""
    signed = tokens.loc[tokens.reason.eq("signed Q")].copy()
    signed["month"] = pd.to_datetime(signed.date).dt.to_period("M")
    rows = []
    index = pd.Index(ids.astype(int))
    months = DATES.to_period("M")
    for (gid, month), part in signed.groupby(["gauge_id", "month"]):
        q = raw[index.get_loc(gid), months == month]
        mean, minimum = [
            pd.to_numeric(str(part[key].iloc[0]).replace(",", "."), errors="coerce")
            for key in ["mean", "min"]
        ]
        rows.append(
            (gid, str(month), len(part), np.nanmin(q), minimum, np.nanmean(q), np.nanmean(abs(q)), mean)
        )
    cols = "gauge_id month negatives signed_min reported_min signed_mean magnitude_mean reported_mean"
    frame = pd.DataFrame(rows, columns=cols.split())
    checked = frame[frame.gauge_id.isin([49001, 70085])]
    if len(checked) != 57 or checked.negatives.sum() != 810:
        raise ValueError("Unexpected coverage for signed discharge")
    np.testing.assert_array_equal(checked.signed_min, checked.reported_min)
    return frame


def audit(source, parent, out, workers):
    """Rebuild both raw series and check coverage against pinned source manifests."""
    verify_parent(parent)
    out.mkdir(parents=True, exist_ok=False)
    history = pd.read_csv(parent / "camels_ru_stage_history.csv")
    blocks = {(r.network, r.file, r.block): r for r in history.itertuples()}
    with netCDF4.Dataset(parent / "camels_ru_water_level.nc") as ds:
        ids = ds["gauge_id"][:].astype(str)
        index = {int(g): i for i, g in enumerate(ids)}
    files = sorted(
        p
        for network in ["discharge_xls", "levels_xls", "levels_GTS_xls"]
        for p in (source / network).glob("*.xls")
    )
    raw = np.full((2, len(ids), len(DATES)), np.nan)
    present = np.zeros_like(raw, dtype=bool)
    checks = []
    special = []
    seen = set()
    with ProcessPoolExecutor(workers) as pool:
        for path, (meta, rows, changes) in zip(files, pool.map(inspect, files), strict=True):
            checks.append(meta)
            special.extend(changes)
            q = int(path.parent.name == "discharge_xls")
            for g, y, b, vals, zero in rows:
                if not q and not select_stage(path, (g, y, b, vals, zero), blocks, seen, history):
                    continue
                if g not in index:
                    continue
                i = index[g]
                j = DATES.get_loc(pd.Timestamp(y, 1, 1))
                sl = slice(j, j + len(vals))
                if present[q, i, sl].any():
                    raise ValueError((g, y, "duplicate source"))
                raw[q, i, sl] = vals
                present[q, i, sl] = True
    manifest = out / "files.csv"
    pd.DataFrame(checks, columns=["key", "blocks", "days", "sha256"]).to_csv(manifest, index=False)
    if sha(manifest) != MANIFEST or seen != set(blocks):
        raise ValueError("Incomplete source replay")
    changes = pd.DataFrame(
        special, columns="network file gauge_id block date token reason parsed mean max min".split()
    )
    changes.to_csv(out / "tokens.csv", index=False)
    check_months(changes, ids, raw[1]).to_csv(out / "q_months.csv", index=False)
    print(changes.groupby(["network", "reason"]).size(), flush=True)
    for i, name in enumerate(["stage", "q"]):
        np.savez(out / f"{name}.npz", ids=ids, raw=raw[i], present=present[i])
    history.to_csv(out / "camels_ru_stage_history.csv", index=False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ["ais", "parent", "output"]:
        cli.add_argument("--" + key, type=Path, required=True)
    cli.add_argument("--workers", type=int, default=8)
    cfg = cli.parse_args()
    audit(cfg.ais, cfg.parent, cfg.output, cfg.workers)
