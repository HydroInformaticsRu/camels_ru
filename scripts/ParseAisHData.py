import multiprocessing as mp
from pathlib import Path

import pandas as pd
from tqdm.auto import tqdm

from data_processing.ais import StageBlock, ais_merger, fill_short_gaps, level_to_csv, stable_stage_zero

LEVEL_XLS_DIR = Path("data/Russia/AISxls/levels_xls")
LEVEL_CSV_DIR = Path("data/CAMELS_RU/AisLevelCsv")
LEVEL_OUT_DIR = Path("data/CAMELS_RU/HydroData/Level")

GTS_XLS_DIR = Path("data/Russia/AISxls/levels_GTS_xls")
GTS_CSV_DIR = Path("data/CAMELS_RU/AisLevelGTSCsv")
GTS_OUT_DIR = Path("data/CAMELS_RU/HydroData/LevelGTS")


def mp_ais_level(level_file: Path) -> list[StageBlock]:
    """Parse a single AIS level .xls file into per-gauge CSVs."""
    history: list[StageBlock] = []
    level_to_csv(data_path=level_file, save_folder=LEVEL_CSV_DIR, history=history)
    return history


def mp_ais_level_gts(level_file: Path) -> list[StageBlock]:
    """Parse a single AIS GTS level .xls file into per-gauge CSVs."""
    history: list[StageBlock] = []
    level_to_csv(data_path=level_file, save_folder=GTS_CSV_DIR, history=history)
    return history


def build_heights_df(label_records: list[dict]) -> pd.DataFrame:
    """Reconstruct first-label heights for historical comparisons."""
    df = pd.concat(
        [pd.DataFrame(record).T for record in label_records],
        ignore_index=False,
    )
    df = df.rename(columns={0: "name", 1: "height"})
    return df[~df.index.duplicated(keep="first")]


def history_heights(history: pd.DataFrame) -> pd.DataFrame:
    """Collapse annual source blocks to names and unambiguous per-gauge zero elevations."""
    rows = []
    for gauge_id, group in history.groupby("gauge_id"):
        blocks = group.to_dict("records")
        name = next(block["name"] for block in blocks if block["selected"])
        rows.append((gauge_id, name, stable_stage_zero(blocks)))
    return pd.DataFrame(rows, columns=["gauge_id", "name", "height"]).set_index("gauge_id")


def replace_zeros_with_seasonal(df: pd.DataFrame, column: str) -> pd.DataFrame:
    """Replace zero values with day-of-year median (excluding zeros).

    Water level of exactly 0 is almost certainly a data artifact in the AIS
    export. The seasonal median is a reasonable fill because level has strong
    annual periodicity.
    """
    zero_mask = df[column] == 0
    if not zero_mask.any():
        return df

    df["month"] = df.index.month
    df["day"] = df.index.day
    seasonal_med = df[~zero_mask].groupby(["month", "day"])[column].median()

    # Vectorized fill via index join
    zero_idx = df.index[zero_mask]
    keys = pd.MultiIndex.from_arrays([zero_idx.month, zero_idx.day])
    fill_vals = seasonal_med.reindex(keys)
    df.loc[zero_mask, column] = fill_vals.values

    return df.drop(columns=["month", "day"])


def interpolate_level(file: Path, column: str = "lvl_sm", *, interp_limit: int = 6) -> None:
    """Replace zeros with the seasonal median, then fill interior gaps of at most ``interp_limit`` days.

    Both alterations are recovered and flagged at packaging time by
    ``scripts/derive_water_level_fill_mask.py`` (quality_flag 2 and 1).
    """
    df = pd.read_csv(file, index_col="date", parse_dates=True)
    if df.index.has_duplicates:
        raise ValueError(f"{file}: duplicate stage dates")
    date = pd.Timestamp("2012-03-03")
    reject_reading = False
    if file.stem == "78040" and date in df.index:
        reading = df.loc[date, column]
        reject_reading = pd.isna(reading) or reading == -6000
    df = replace_zeros_with_seasonal(df, column)
    df[column] = fill_short_gaps(df[column], max_gap=interp_limit)
    if reject_reading:
        # Keep the reviewed reading in the raw fragment and the processed date missing on reruns.
        df.loc[date, column] = float("nan")
    df.to_csv(file)


if __name__ == "__main__":
    # ── Step 1: Regular levels ────────────────────────────────────────────
    h_path = sorted(LEVEL_XLS_DIR.glob("*.xls"))
    with mp.Pool() as pool:
        h_history = list(
            tqdm(pool.imap(mp_ais_level, h_path), total=len(h_path), desc="Parsing level .xls files")
        )

    history = pd.DataFrame(
        {"file": file.name, **block}
        for file, blocks in zip(h_path, h_history, strict=True)
        for block in blocks
    )
    history.to_csv(LEVEL_CSV_DIR / "stage_history.csv", index=False)
    history_heights(history).to_csv(LEVEL_CSV_DIR / "gauge_heights.csv")

    ais_merger(
        files_list=[
            LEVEL_CSV_DIR / file.stem / f"{gauge_id}.csv"
            for file, blocks in zip(h_path, h_history, strict=True)
            for gauge_id in sorted({block["gauge_id"] for block in blocks})
        ],
        save_storage=LEVEL_OUT_DIR,
        initial_column="level",
        column_variable="lvl_sm",
        strict_dates=True,
    )

    for file in tqdm(list(LEVEL_OUT_DIR.glob("*.csv")), desc="Interpolating level files"):
        interpolate_level(file)

    # ── Step 2: GTS levels ────────────────────────────────────────────────
    h_path_gts = sorted(GTS_XLS_DIR.glob("*.xls"))
    with mp.Pool() as pool:
        h_history_gts = list(
            tqdm(
                pool.imap(mp_ais_level_gts, h_path_gts),
                total=len(h_path_gts),
                desc="Parsing GTS level .xls files",
            )
        )

    history_gts = pd.DataFrame(
        {"file": file.name, **block}
        for file, blocks in zip(h_path_gts, h_history_gts, strict=True)
        for block in blocks
    )
    history_gts.to_csv(GTS_CSV_DIR / "stage_history.csv", index=False)
    history_heights(history_gts).to_csv(GTS_CSV_DIR / "GTS_heights.csv")

    ais_merger(
        files_list=[
            GTS_CSV_DIR / file.stem / f"{gauge_id}.csv"
            for file, blocks in zip(h_path_gts, h_history_gts, strict=True)
            for gauge_id in sorted({block["gauge_id"] for block in blocks})
        ],
        save_storage=GTS_OUT_DIR,
        initial_column="lvl_sm",
        column_variable="lvl_sm",
        strict_dates=True,
    )

    for file in tqdm(list(GTS_OUT_DIR.glob("*.csv")), desc="Interpolating GTS level files"):
        interpolate_level(file, interp_limit=15)
