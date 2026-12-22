"""AIS GMVO data parsing utilities.

Parses discharge and water level exports from AIS GMVO (https://gmvo.skniivh.ru/)
Excel format into per-gauge CSV files with standardized daily time series.
"""

import calendar
from pathlib import Path
import re
from typing import TypedDict

import numpy as np
import pandas as pd
from tqdm.auto import tqdm

from utils.logger import setup_logger

logger = setup_logger(Path(__file__).name, log_file="")

# Read the measurement separately from the AIS qualifiers. Only these prefixes
# precede a numeric field in the 2008-2023 grids.
_MEASUREMENT = re.compile(r"^(?:[IF^]\s+)?([+−-]?\s*(?:\d+(?:\s*[.,]\d*)?|[.,]\d+))(?=$|[^0-9.,])")
_ZERO_CODE = re.compile(r"^(?:прмз|прсх)(?:$|[^0-9])")


def parse_measurement(value: object) -> float:
    """Parse signed AIS observations. Leave gaps for the dated, flagged fill step."""
    text = str(value).strip()
    match = _MEASUREMENT.match(text)
    if match:
        number = float("".join(match[1].split()).replace("−", "-").replace(",", "."))
        return np.nan if number == -9999 else number
    if _ZERO_CODE.match(text):
        return 0.0
    if any(c.isdigit() for c in text):
        raise ValueError(f"Unrecognised AIS measurement: {text!r}")
    return np.nan


def daily_grid(grid: np.ndarray, year: int) -> np.ndarray:
    """Extract valid calendar cells in date order without dropping missing days."""
    if grid.shape != (31, 12):
        raise ValueError(f"Expected a 31 by 12 AIS grid, received {grid.shape}")
    return np.array(
        [
            parse_measurement(value)
            for month in range(1, 13)
            for value in grid[: calendar.monthrange(year, month)[1], month - 1]
        ]
    )


# Retain the previous cleaning rules only for exact historical replay.
_NEGATIVE_STAGE = re.compile(r"^\s*[-−]\s*(?=\d|[.,]\d)")
_NON_NUMERIC_RE = re.compile(r"[^0-9.]")
_SHORT_MONTH_COLS = ("Unnamed: 4", "Unnamed: 6", "Unnamed: 9", "Unnamed: 11")


def _clean_cell(x: object) -> str:
    """Normalize AIS cell: Cyrillic hydro codes -> '0', comma -> dot, strip non-numeric.

    "npscx" (flow passing) and "npms" (frozen) are standard AIS notation.
    """
    s = str(x).replace("прсх", "0").replace("прмз", "0").replace(",", ".")
    return _NON_NUMERIC_RE.sub("", s)


def _clean_stage_cell(x: object) -> str:
    """Preserve the leading sign of a numeric stage before filling the daily grid."""
    text = str(x)
    magnitude = _clean_cell(text)
    return "-" + magnitude if _NEGATIVE_STAGE.match(text) else magnitude


def _to_float(val: object) -> float:
    """Convert a cleaned cell value to float.

    Returns NaN for non-string padding (from _trim_short_months), and -9999
    sentinel for empty/no-data strings. The sentinel survives the NaN filter
    and is replaced with NaN later in _df_from_observations.
    """
    if not isinstance(val, str):
        return np.nan  # padding cells set by _trim_short_months
    if not val or val.isspace():
        return -9999.0  # no-observation sentinel (e.g. "нб" cleaned to "")
    s = val.rstrip("-")
    if not s:
        return -9999.0
    try:
        return float(s)
    except ValueError:
        return np.nan


def _df_from_observations(
    observations: np.ndarray, dates: pd.DatetimeIndex, col_name: str
) -> pd.DataFrame:
    """Build DataFrame from flat observation array + dates, replacing -9999 with NaN."""
    df = pd.DataFrame({"date": dates, col_name: observations})
    df.loc[df[col_name] == -9999, col_name] = np.nan
    return df


# ---------------------------------------------------------------------------
# Block-level helpers (operating on a 31x12 year-grid)
# ---------------------------------------------------------------------------


def _interpolate_dots(selection: pd.DataFrame) -> None:
    """Replace lone '.' cells with the mean of vertical neighbors (in-place)."""
    if "." not in selection.values:
        return

    mask = (selection == ".").values
    rows, cols = np.divmod(np.flatnonzero(mask), selection.shape[1])

    for r, c in zip(rows, cols, strict=False):
        try:
            prev = pd.to_numeric(selection.iloc[r - 1, c])
        except (IndexError, ValueError):
            prev = pd.to_numeric(selection.iloc[r + 1, c])
        try:
            nxt = pd.to_numeric(selection.iloc[r + 1, c])
        except (IndexError, ValueError):
            nxt = pd.to_numeric(selection.iloc[r - 1, c])
        selection.iat[r, c] = str(np.mean([prev, nxt]))


def _trim_short_months(selection: pd.DataFrame, year_days: int) -> None:
    """NaN-pad the 31-row grid for months with fewer than 31 days."""
    feb = "Unnamed: 2"
    if year_days == 365:
        # Non-leap: Feb has 28 days -> last 3 rows are padding
        selection.loc[:, feb].values[-3:] = [np.nan, np.nan, np.nan]
    elif year_days == 366:
        # Leap: Feb has 29 days -> day 29 may be blank, last 2 are padding
        if selection.loc[:, feb].values[-3] == "":
            try:
                avg = selection.loc[selection.index[:-3], feb].astype(int).mean()
                selection.loc[:, feb].values[-3] = str(int(avg))
            except ValueError:
                pass
            selection.loc[:, feb].values[-2:] = [np.nan, np.nan]
        else:
            selection.loc[:, feb].values[-2:] = [np.nan, np.nan]

    # 30-day months: last row is padding
    for col in _SHORT_MONTH_COLS:
        selection.loc[:, col].values[-1:] = [np.nan]


def _process_year_block(
    file_df: pd.DataFrame,
    block_idx: int,
    monthes_range: list[int],
    year_fields: list[int],
    col_name: str,
    *,
    historical: bool = False,
) -> pd.DataFrame | None:
    """Parse one year-block (31x12 grid) into a tidy (date, value) DataFrame.

    Returns None on parsing failure (e.g. date/observation length mismatch).
    """
    month_days = 31
    sel = file_df.iloc[monthes_range[block_idx] : monthes_range[block_idx] + month_days, 1:]
    if not historical:
        year = int(file_df.iloc[year_fields[block_idx], 1])
        values = daily_grid(sel.to_numpy(), year)
        dates = pd.date_range(f"{year}-01-01", periods=len(values))
        return pd.DataFrame({"date": dates, col_name: values})
    sel = sel.map(_clean_stage_cell if col_name == "lvl_sm" else _clean_cell)
    sel.columns = [f"Unnamed: {c}" for c in range(1, 13)]

    year = file_df.iloc[year_fields[block_idx], 1]
    dates = pd.date_range(start=f"{year}-01-01", end=f"{year}-12-31")

    _trim_short_months(sel, len(dates))
    _interpolate_dots(sel)

    # Flatten column-major: each column is one month, rows are days 1-31
    flat = np.array(list(map(_to_float, sel.to_numpy().T.flatten())), dtype=float)
    flat = flat[~np.isnan(flat)]

    try:
        return _df_from_observations(flat, dates, col_name)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Public API: discharge
# ---------------------------------------------------------------------------


def discharge_to_csv(data_path: Path, save_folder: Path) -> dict:
    """Parse AIS GMVO discharge .xls export into per-gauge CSV files.

    Args:
        data_path: Path to .xls file from AIS GMVO discharge export.
        save_folder: Folder where per-gauge CSVs will be saved.

    Returns:
        Dict mapping river_id -> [DataFrame] of daily discharge.
    """
    save_path = save_folder / data_path.stem
    save_path.mkdir(exist_ok=True, parents=True)

    # Read file -- format depends on encoding
    try:
        river_step, river_label, year_step = 4, 6, 5
        month_step, table_step = 9, 47
        xml = pd.read_html(data_path, decimal=".", thousands=" ")
        file_df = xml[0]
    except UnicodeDecodeError:
        river_step, river_label, year_step = 0, 2, 1
        month_step, table_step = 5, 53
        file_df = pd.read_excel(data_path, skiprows=18, skipfooter=0)

    monthes_range = list(range(month_step, file_df.shape[0], table_step))
    river_fields = list(range(river_step, file_df.shape[0], table_step))
    river_labels = list(range(river_label, file_df.shape[0], table_step))
    year_fields = list(range(year_step, file_df.shape[0], table_step))
    n_blocks = len(monthes_range)

    river_ids = np.array(
        [file_df.iloc[river_fields[i], 1] for i in range(n_blocks)],
        dtype=np.int32,
    )
    river_names = np.array([file_df.iloc[river_labels[i], 1] for i in range(n_blocks)])

    unique_rivers = np.unique(river_ids)
    results: dict[int, list[pd.DataFrame]] = {int(r): [] for r in unique_rivers}

    # Single pass: process each year-block once and assign to its river
    for i in range(n_blocks):
        river_id = int(river_ids[i])
        if river_id not in results:
            continue

        df = _process_year_block(file_df, i, monthes_range, year_fields, col_name="discharge")
        if df is not None:
            results[river_id].append(df)
        else:
            logger.warning(
                "%s: length mismatch for river %d at year %s",
                data_path.name,
                river_id,
                file_df.iloc[year_fields[i], 1],
            )

    # Build label_id mapping (river_id -> [river_name])
    label_id: dict[int, list] = {}
    for i, r_id in enumerate(river_ids):
        if r_id not in label_id:
            label_id[int(r_id)] = [river_names[i]]

    # Concatenate per-river DataFrames and save
    for river_id, frames in results.items():
        if frames:
            combined = pd.concat(frames).reset_index(drop=True)
            results[river_id] = [combined]
            combined.to_csv(save_path / f"{river_id}.csv", index=False)

    return results


# ---------------------------------------------------------------------------
# Public API: water level
# ---------------------------------------------------------------------------


class StageBlock(TypedDict):
    """Source metadata and selection status for a single annual stage grid."""

    gauge_id: int
    year: int
    block: int
    name: str
    zero_m: float
    system: str
    reported_days: int
    selected: bool


_BALTIC_STAGE_SYSTEMS = {"БС", "БС 77"}


def stable_stage_zero(blocks: list[StageBlock]) -> float:
    """Return a single usable zero only when all source blocks agree."""
    heights = {block["zero_m"] for block in blocks}
    systems = {block["system"] for block in blocks}
    # The overlapping 5762 series report different stage despite their identical numeric zeros.
    if len(heights) == 1 and systems <= _BALTIC_STAGE_SYSTEMS and blocks[0]["gauge_id"] != 5762:
        height = next(iter(heights))
        if np.isfinite(height) and height != -99999:
            return height
    return np.nan


def _choose_stage_block(data_path: Path, blocks: list[StageBlock]) -> StageBlock:
    """Select the sole reported block or the reviewed Amgun' exception."""
    if len(blocks) == 1:
        return blocks[0]
    reported = [block for block in blocks if block["reported_days"] > 0]
    if len(reported) == 1:
        return reported[0]
    if (
        data_path.name == "Amurskii_2019.xls"
        and {(block["gauge_id"], block["year"], block["zero_m"]) for block in blocks}
        == {(5762, 2019, 147.0)}
        and sorted((block["reported_days"], block["system"]) for block in blocks)
        == [(41, "БС 77"), (365, "БС")]
    ):
        return max(blocks, key=lambda block: block["reported_days"])
    raise ValueError(
        f"{data_path}: ambiguous stage blocks for {blocks[0]['gauge_id']} in {blocks[0]['year']}"
    )


def _select_annual_stage_blocks(data_path: Path, blocks: list[StageBlock]) -> str:
    """Mark one whole source block per year and return the first selected label."""
    by_year: dict[int, list[StageBlock]] = {}
    for block in blocks:
        by_year.setdefault(block["year"], []).append(block)
    for year_blocks in by_year.values():
        _choose_stage_block(data_path, year_blocks)["selected"] = True
    return next(block["name"] for block in blocks if block["selected"])


def level_to_csv(
    data_path: Path,
    save_folder: Path,
    *,
    history: list[StageBlock] | None = None,
    legacy: bool = False,
    historical: bool = False,
) -> dict:
    """Parse AIS GMVO water level .xls export into per-gauge CSV files.

    Args:
        data_path: Path to .xls file from AIS GMVO level export.
        save_folder: Folder where per-gauge CSVs will be saved.
        history: Optional output list for source metadata from every annual block.
        historical: Reproduce the archived stage-history candidate token policy.
        legacy: Retain duplicate blocks and original first labels for the frozen release replay.

    Returns:
        Dict mapping river_id -> [river_name, baltic_height].
    """
    save_path = save_folder / data_path.stem
    save_path.mkdir(exist_ok=True, parents=True)

    try:
        river_step, river_label, year_step, m_bs_step = 52, 54, 53, 55
        month_step, table_step = 59, 49
        xml = pd.read_html(data_path, decimal=".", thousands=" ")
        file_df = xml[0]
    except UnicodeDecodeError:
        river_step, river_label, year_step, m_bs_step = 0, 2, 1, 3
        month_step, table_step = 7, 55
        file_df = pd.read_excel(data_path, skiprows=39, skipfooter=0)

    monthes_range = list(range(month_step, file_df.shape[0], table_step))
    river_fields = list(range(river_step, file_df.shape[0], table_step))
    river_labels = list(range(river_label, file_df.shape[0], table_step))
    m_bs_fields = list(range(m_bs_step, file_df.shape[0], table_step))
    year_fields = list(range(year_step, file_df.shape[0], table_step))
    n_blocks = len(monthes_range)

    river_ids = np.array(
        [file_df.iloc[river_fields[i], 1] for i in range(n_blocks)],
        dtype=np.int32,
    )
    river_names = np.array([file_df.iloc[river_labels[i], 1] for i in range(n_blocks)])
    results: dict[int, list[pd.DataFrame]] = {}
    source: dict[int, list[StageBlock]] = {}
    frames: dict[int, pd.DataFrame] = {}
    for i in range(n_blocks):
        river_id = int(river_ids[i])
        year = int(file_df.iloc[year_fields[i], 1])
        df = _process_year_block(
            file_df, i, monthes_range, year_fields, col_name="lvl_sm", historical=historical or legacy
        )
        if df is None:
            if not legacy:
                raise ValueError(f"{data_path}: length mismatch for gauge {river_id} in {year}")
            logger.warning(
                "%s: length mismatch for river %d at year %s",
                data_path.name,
                river_id,
                year,
            )
        else:
            frames[i] = df
        values = df["lvl_sm"] if df is not None else pd.Series(dtype=float)
        system = file_df.iloc[m_bs_fields[i] + 1, 1]
        source.setdefault(river_id, []).append(
            StageBlock(
                gauge_id=river_id,
                year=year,
                block=i,
                name=str(river_names[i]),
                zero_m=float(pd.to_numeric(file_df.iloc[m_bs_fields[i], 1], errors="coerce")),
                system="" if pd.isna(system) else str(system),
                reported_days=int((np.isfinite(values) & (values != 0)).sum()),
                selected=legacy and df is not None,
            )
        )

    label_id: dict[int, list] = {}
    for river_id, blocks in source.items():
        if legacy:
            first = blocks[0]["block"]
            label_id[river_id] = [river_names[first], np.float32(file_df.iloc[m_bs_fields[first], 1])]
        else:
            name = _select_annual_stage_blocks(data_path, blocks)
            label_id[river_id] = [name, stable_stage_zero(blocks)]
        results[river_id] = [frames[block["block"]] for block in blocks if block["selected"]]
    if history is not None:
        history.extend(
            sorted(
                (block for blocks in source.values() for block in blocks),
                key=lambda block: block["block"],
            )
        )
    for river_id, selected_frames in results.items():
        if selected_frames:
            pd.concat(selected_frames).to_csv(save_path / f"{river_id}.csv", index=False)

    return label_id


# ---------------------------------------------------------------------------
# Public API: merger (combine per-district CSVs into unified time series)
# ---------------------------------------------------------------------------


def fill_short_gaps(series: pd.Series, max_gap: int = 6) -> pd.Series:
    """Second-order polynomial fill of interior gaps of at most ``max_gap`` days.

    ``interpolate(limit=max_gap)`` would fill the first ``max_gap`` days of every
    gap, extrapolating into long ones; here only runs whose full length is at
    most ``max_gap`` and that lie between observations are filled.
    """
    missing = series.isna()
    run_id = (missing != missing.shift()).cumsum()
    run_len = missing.groupby(run_id).transform("size")
    short_gap = missing & (run_len <= max_gap)
    interpolated = series.interpolate(method="polynomial", order=2, limit_area="inside")
    return series.where(~short_gap, interpolated)


def ais_merger(
    files_list: list[Path],
    save_storage: Path,
    initial_column: str,
    column_variable: str,
    *,
    strict_dates: bool = False,
) -> None:
    """Merge per-gauge CSVs into standardized daily time series (2008-2023).

    Groups source files by gauge, merges all sources in memory, then writes
    once per gauge. This avoids the race condition of parallel read-modify-write
    on shared output files.

    Args:
        files_list: Paths to per-gauge CSV files to merge.
        save_storage: Output directory for merged time series.
        initial_column: Column name in input files to rename.
        column_variable: Target column name after renaming.
        strict_dates: Reject repeated dates within or across source fragments.
    """
    save_storage.mkdir(exist_ok=True, parents=True)

    # Group source files by gauge_id (filename stem)
    gauge_files: dict[str, list[Path]] = {}
    for f in files_list:
        gauge_files.setdefault(f.stem, []).append(f)

    for gauge_id, files in tqdm(
        gauge_files.items(), desc="Merging per-gauge files", total=len(gauge_files)
    ):
        out_path = save_storage / f"{gauge_id}.csv"

        base_df = pd.DataFrame(
            index=pd.date_range(start="2008-01-01", end="2023-12-31", freq="D"),
            columns=[column_variable],
            dtype=float,
        )
        base_df.index.name = "date"

        source_dates = pd.DatetimeIndex([])
        for f in files:
            new_data = pd.read_csv(f, index_col="date", parse_dates=True)
            if strict_dates:
                if new_data.index.has_duplicates or not source_dates.intersection(new_data.index).empty:
                    raise ValueError(f"{f}: duplicate stage dates for gauge {gauge_id}")
                source_dates = source_dates.union(new_data.index)
            new_data = new_data.rename(columns={initial_column: column_variable})
            base_df = base_df.combine_first(new_data)

        if not strict_dates:
            base_df = base_df[~base_df.index.duplicated(keep="first")]
        base_df.to_csv(out_path)
