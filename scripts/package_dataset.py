"""Package CAMELS-RU dataset for Zenodo release.

Creates the release directory structure described in Table 4 of the CAMELS-RU manuscript:
  - camels_ru_boundaries.gpkg    Watershed boundaries (GeoPackage)
  - camels_ru_discharge.nc       Daily discharge time series (NetCDF-4)
  - camels_ru_forcing.nc         Meteorological forcing (NetCDF-4)
  - camels_ru_attributes.csv     HydroATLAS physiographic attributes
  - camels_ru_signatures.csv     Hydrological signatures
  - camels_ru_water_level.nc     Daily water level time series (NetCDF-4)

Usage:
    pixi run python scripts/package_dataset.py
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import warnings

import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr

if __package__:
    from . import verify_release_revision as revision
else:
    import verify_release_revision as revision

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data" / "CAMELS_RU"
OUTPUT_DIR = PROJECT_ROOT / "release" / "CAMELS_RU_v1.0"

# Source directories
GEOM_DIR = DATA_DIR / "geometry"
DISCHARGE_DIR = DATA_DIR / "HydroData" / "Discharge"
COMPOUND_DIR = DATA_DIR / "HydroData" / "Compound"
LEVEL_DIR = DATA_DIR / "HydroData" / "Level"
# Per-gauge gap-fill mask (1 = day interpolated in place by ParseAisQData) built by
# scripts/derive_discharge_fill_mask.py; absent -> gap-fills cannot be flagged (degrade to 0).
DISCHARGE_FILL_MASK = DATA_DIR / "HydroData" / "discharge_fill_mask.nc"
# Required for stage packaging. Rebuild with scripts/derive_water_level_fill_mask.py.
WATER_LEVEL_FILL_MASK = DATA_DIR / "HydroData" / "water_level_fill_mask.nc"
LEVEL_GTS_DIR = DATA_DIR / "HydroData" / "LevelGTS"
# ERA5-Land aggregation lives on the Russia-wide meteo tree, not the CAMELS-RU one,
# because it is produced by a pipeline that serves multiple projects.
ERA5_DIR = PROJECT_ROOT / "data" / "Russia" / "MeteoData" / "CamelsRU" / "era5_land"
ERA5_FILLED_DIR = PROJECT_ROOT / "data" / "Russia" / "MeteoData" / "CamelsRU" / "era5_land_filled"
# Corrected, de-accumulated ERA5-Land total precipitation (col "prcp"); the
# authoritative source used to recompute the Sect. 6.3 forcing numbers. Shipped
# as the precip_era5 intercomparison variable (MSWEP remains primary).
ERA5_TP_DIR = PROJECT_ROOT / "data" / "Russia" / "MeteoData" / "CamelsRU" / "era5land_tp_new"
MSWEP_DIR = DATA_DIR / "parsed_meteo" / "mswep"
GLEAM_DIR = DATA_DIR / "parsed_meteo" / "gleam"
GPCP_DIR = DATA_DIR / "parsed_meteo" / "gpcp"  # GPCP v3.3 (col "precip"); intercomparison variable
ATTRS_FILE = DATA_DIR / "attributes" / "hydro_atlas_cis_camels.csv"

PERIOD_START = "2008-01-01"
PERIOD_END = "2023-12-31"

# ACDD/CF discovery metadata shared by every released NetCDF (conformance audit
# items C4/C5/C6, docs/camels_conformance_audit.md). Values verified against the
# manuscript author block; the Zenodo DOI is deliberately omitted until assigned
# (no fabricated citations).
INSTITUTION = (
    "International Center for Corporate Data Analysis, Astana, Kazakhstan; "
    "Water Problems Institute, Russian Academy of Sciences, Moscow, Russia"
)
LICENSE = "CC BY 4.0"
REFERENCES = (
    "Abramov et al.: CAMELS-RU dataset description (Earth System Science "
    "Data, in review); processing code: "
    "https://github.com/HydroInformaticsRu/camels_ru"
)
# CF discrete-sampling-geometry attributes for the per-gauge time-series id.
_GAUGE_ID_ATTRS = {"long_name": "Gauge identifier", "cf_role": "timeseries_id"}
_ACDD_ATTRS = {
    "institution": INSTITUTION,
    "references": REFERENCES,
    "license": LICENSE,
    "featureType": "timeSeries",
}


def station_coordinates(
    stations: gpd.GeoDataFrame, gauge_ids: list[str]
) -> tuple[np.ndarray, np.ndarray]:
    """Validate station points and join their coordinates in the requested gauge order."""
    if stations.crs is None or stations.crs.to_epsg() != 4326:
        raise ValueError("Station coordinates require an explicit EPSG:4326 CRS")
    if "gauge_id" not in stations or stations.gauge_id.isna().any():
        raise ValueError("Station gauge IDs are absent or missing")
    source_ids = stations.gauge_id.astype(str)
    target_ids = pd.Index(gauge_ids)
    if (
        source_ids.str.strip().eq("").any()
        or source_ids.duplicated().any()
        or target_ids.hasnans
        or (target_ids.astype(str).str.strip() == "").any()
        or target_ids.astype(str).duplicated().any()
    ):
        raise ValueError("Gauge IDs must be nonempty and unique")
    if (
        stations.geometry.isna().any()
        or stations.geometry.is_empty.any()
        or stations.geom_type.ne("Point").any()
    ):
        raise ValueError("Station geometries must be nonempty points")
    lat, lon = stations.geometry.y.to_numpy(), stations.geometry.x.to_numpy()
    if (
        not np.isfinite(lat).all()
        or not np.isfinite(lon).all()
        or (np.abs(lat) > 90).any()
        or (np.abs(lon) > 180).any()
    ):
        raise ValueError("Station coordinates must be finite and within geographic ranges")
    coordinates = pd.DataFrame({"lat": lat, "lon": lon}, index=source_ids)
    targets = target_ids.astype(str)
    missing = targets.difference(coordinates.index)
    if len(missing):
        raise ValueError(f"Missing station coordinates for {missing.tolist()}")
    aligned = coordinates.loc[targets]
    return aligned.lat.to_numpy(), aligned.lon.to_numpy()


def append_station_coordinates(
    path: Path, stations: gpd.GeoDataFrame | None = None, *, cf19: bool = False
) -> None:
    """Append coordinates without decoding or rewriting any existing NetCDF variable."""
    from netCDF4 import Dataset

    if stations is None:
        stations = gpd.read_file(GEOM_DIR / "camels_gauges.gpkg")
    with Dataset(path, "r") as nc:
        if "lat" in nc.variables or "lon" in nc.variables:
            raise ValueError(f"Coordinates already exist: {path}")
        lat, lon = station_coordinates(stations, list(nc["gauge_id"][:]))
        if cf19 and (
            "station" in nc.dimensions
            or nc["gauge_id"].dimensions != ("gauge_id",)
            or nc["time"].dimensions != ("time",)
        ):
            raise ValueError("CF19 amendment requires the original gauge_id/time dimensions")
    with Dataset(path, "a") as nc:
        if cf19:
            nc.renameDimension("gauge_id", "station")
            nc.Conventions = "CF-1.9"
            nc["time"].setncatts({"standard_name": "time", "long_name": "Time"})
        station_dim = "station" if cf19 else "gauge_id"
        for name, values, standard, units in (
            ("lat", lat, "latitude", "degrees_north"),
            ("lon", lon, "longitude", "degrees_east"),
        ):
            variable = nc.createVariable(name, "f8", (station_dim,), fill_value=False)
            variable[:] = values
            variable.setncatts(
                {
                    "standard_name": standard,
                    "long_name": f"Gauge {standard}",
                    "units": units,
                    "comment": revision.COORDINATE_COMMENT,
                }
            )
        for name, variable in nc.variables.items():
            if station_dim in variable.dimensions and name not in {"gauge_id", "lat", "lon"}:
                previous = str(getattr(variable, "coordinates", "")).split()
                labels = (["gauge_id"] if cf19 else []) + ["lat", "lon"]
                variable.coordinates = " ".join(dict.fromkeys([*previous, *labels]))


def checked_amendment_paths(source: Path, output: Path) -> tuple[Path, Path]:
    """Reject an existing destination or resolved path overlap before any write."""
    source = source.resolve(strict=True)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Amendment destination must not exist: {output}")
    output = output.resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("Source and amendment destination must not overlap")
    if not source.is_dir():
        raise ValueError("Amendment source must be a directory")
    return source, output


def _git_state(path: Path) -> dict:
    import subprocess

    git = shutil.which("git")
    if git is None:
        raise FileNotFoundError("git is required to record amendment code provenance")
    # Fixed read-only git operations; paths are internal repository constants.
    return {
        "commit": subprocess.check_output(  # noqa: S603
            [git, "-C", str(path), "rev-parse", "HEAD"], text=True
        ).strip(),
        "status_porcelain": subprocess.check_output(  # noqa: S603
            [git, "-C", str(path), "status", "--porcelain"], text=True
        ),
    }


def amend_metadata(source: Path, output: Path, *, cf19: bool = False) -> None:
    """Copy a verified frozen bundle and append only the documented v1.1 metadata."""
    from datetime import UTC, datetime

    from netCDF4 import Dataset

    source, output = checked_amendment_paths(source, output)
    source_hashes = revision.verify_manifest(source)
    # Complete all preflight validation before creating the destination.
    metadata_dir = PROJECT_ROOT / "paper" / "metadata"
    revision.validate_metadata(metadata_dir, source)
    metadata_files = {
        "signature_crosswalk.json": "signature_crosswalk.json",
        "hydroatlas_metadata.json": "hydroatlas_metadata.json",
        "README.md": "README_v1.1_cf19.md" if cf19 else "README_v1.1.md",
        "CHANGELOG.md": "CHANGELOG_v1.1_cf19.md" if cf19 else "CHANGELOG_v1.1.md",
    }
    metadata_sources = {
        dest: {"path": str(metadata_dir / src), "sha256": revision.sha256(metadata_dir / src)}
        for dest, src in metadata_files.items()
    }
    station_path = GEOM_DIR / "camels_gauges.gpkg"
    station_hash = revision.sha256(station_path)
    stations = gpd.read_file(station_path)
    if len(stations) != 3353:
        raise ValueError("Expected exactly 3353 station records")
    for name in revision.NETCDFS:
        with Dataset(source / name) as nc:
            ids = list(nc["gauge_id"][:])
            if len(ids) != 3353 or "lat" in nc.variables or "lon" in nc.variables:
                raise ValueError(f"Expected original 3353-gauge NetCDF without lat/lon: {name}")
            station_coordinates(stations, ids)
    if any(name in source_hashes for name in revision.PERMITTED_AMENDMENTS["added_files"]):
        raise ValueError("Source already contains amendment files")

    provenance = {
        "dataset_version": "1.1",
        "created_utc": datetime.now(UTC).isoformat(),
        "source_directory": str(source),
        "source_manifest": source_hashes,
        "source_manifest_text": (source / "SHA256SUMS").read_text(),
        "source_manifest_sha256": revision.sha256(source / "SHA256SUMS"),
        "station_source": {
            "path": str(station_path.resolve()),
            "sha256": station_hash,
            "crs": str(stations.crs),
            "count": len(stations),
        },
        "code_provenance": {
            "repository": _git_state(PROJECT_ROOT),
            "manuscript_repository": _git_state(PROJECT_ROOT / "paper" / "overleaf"),
            "code_sha256": {
                name: revision.sha256(PROJECT_ROOT / name)
                for name in ("scripts/package_dataset.py", "scripts/verify_release_revision.py")
            },
        },
        "metadata_sources": metadata_sources,
        "permitted_amendments": (
            revision.CF19_PERMITTED_AMENDMENTS if cf19 else revision.PERMITTED_AMENDMENTS
        ),
        "validation_scope": (
            "Numerical preservation and enumerated metadata amendment; "
            "not CF compliance or author approval."
        ),
    }
    if cf19:
        provenance["schema_revision"] = "cf19_station"
    for state in (
        provenance["code_provenance"]["repository"],
        provenance["code_provenance"]["manuscript_repository"],
    ):
        state["dirty"] = bool(state["status_porcelain"])
    shutil.copytree(source, output)
    for name in revision.NETCDFS:
        append_station_coordinates(output / name, stations, cf19=cf19)
        with Dataset(output / name, "a") as nc:
            nc.dataset_version = "1.1"
            history_entry = revision.CF19_HISTORY_ENTRY if cf19 else revision.HISTORY_ENTRY
            nc.history = (str(getattr(nc, "history", "")) + "\n" + history_entry).lstrip("\n")
    for dest, src in metadata_files.items():
        shutil.copy2(metadata_dir / src, output / dest)
    (output / "REVISION_PROVENANCE.json").write_text(json.dumps(provenance, indent=2) + "\n")
    if (
        revision.verify_manifest(source) != source_hashes
        or revision.sha256(station_path) != station_hash
    ):
        raise ValueError("Source/stations changed during amendment; candidate is not verified")
    write_checksums(output)
    revision.verify_revision(source, output)
    print(f"Metadata amendment candidate: {output}")


def package_boundaries() -> None:
    """Copy watershed boundaries GeoPackage."""
    print("Packaging boundaries...")
    src = GEOM_DIR / "camels_watersheds.gpkg"
    dst = OUTPUT_DIR / "camels_ru_boundaries.gpkg"

    ws = gpd.read_file(src)
    # Keep essential columns only
    keep_cols = ["gauge_id", "name", "area_km2", "area_roshydromet", "area_diff_perc", "geometry"]
    ws = ws[[c for c in keep_cols if c in ws.columns]]
    ws.to_file(dst, driver="GPKG")
    print(f"  {len(ws)} catchments -> {dst.name}")


ANOMALY_MM_PER_DAY = 20.0  # same threshold as is_anomalous in the signature file


def _specific_discharge_anomaly(q_mm: np.ndarray) -> np.ndarray:
    """Per-gauge flag: 1 if the median runoff depth exceeds ANOMALY_MM_PER_DAY, -1 if no record."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN rows
        median = np.nanmedian(q_mm, axis=1)
    flag = np.where(median > ANOMALY_MM_PER_DAY, 1, 0).astype(np.int8)
    flag[np.isnan(median)] = -1
    return flag


def _discharge_quality_flags(present: np.ndarray, filled: np.ndarray) -> np.ndarray:
    """Per-day discharge quality flag: 0 observed, 1 gap-filled, 3 missing.

    Args:
        present: bool array, True where discharge.nc carries a value.
        filled: bool array, True where that value was interpolated in place
            (<=6-day second-order-polynomial fill from ParseAisQData).

    A filled day that is somehow absent stays missing (3); flag 1 requires present.
    """
    flags = np.full(present.shape, 3, dtype=np.int8)  # missing
    flags[present] = 0  # observed
    flags[present & filled] = 1  # gap-filled (interpolated in place)
    return flags


def _edge_fills(present: np.ndarray, filled: np.ndarray) -> np.ndarray:
    """Mark gap-filled runs that do not bridge two observed days.

    ``ParseAisQData`` used ``interpolate(limit=6)``, which fills the first six days
    of *every* gap, so most filled runs are polynomial extrapolations into long
    gaps rather than bridges across short ones (2026-08 review, Domain Expert M-3).
    A run is a genuine bridge only when the day before and the day after it are
    both present and not filled; everything else is returned True and is dropped
    from the release (value -> missing, flag 3).
    """
    observed = present & ~filled
    edge = np.zeros(present.shape, dtype=bool)
    for i in range(present.shape[0]):
        row = filled[i]
        if not row.any():
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        for s, e in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1), strict=True):
            bridged = s > 0 and e < row.size and observed[i, s - 1] and observed[i, e]
            if not bridged:
                edge[i, s:e] = True
    return edge


def _load_fill_mask(
    ws_ids: list[str], dates: pd.DatetimeIndex, path: Path = DISCHARGE_FILL_MASK
) -> np.ndarray:
    """Load a per-gauge provenance mask aligned to ``ws_ids`` x ``dates``.

    Returns a (n_gauges, n_dates) int8 array of the mask codes (0 = untouched).
    Returns all-zero and warns when the mask artefact is absent, so packaging still
    works (altered days simply remain unflagged, the pre-2026-06 behaviour).
    """
    out = np.zeros((len(ws_ids), len(dates)), dtype=np.int8)
    if not path.exists():
        print(f"  WARNING: {path.name} absent -> altered days will not be flagged")
        return out
    with xr.open_dataset(path) as ds:
        da = ds["fill_mask"].copy()
        da["gauge_id"] = da["gauge_id"].astype(str)
        da = da.reindex(gauge_id=ws_ids, time=dates, fill_value=0)
        out = da.to_numpy().astype(np.int8)
    n_days, n_gauges = int((out > 0).sum()), int((out > 0).any(1).sum())
    print(f"  loaded {path.name}: {n_days:,} altered gauge-days across {n_gauges} gauges")
    return out


def package_discharge() -> None:
    """Build discharge NetCDF from per-gauge CSVs."""
    print("Packaging discharge...")

    # Get gauge list from geometry
    ws = gpd.read_file(GEOM_DIR / "camels_watersheds.gpkg")
    ws_ids = sorted(ws.gauge_id.astype(str).unique())

    dates = pd.date_range(PERIOD_START, PERIOD_END, freq="D")
    n_dates = len(dates)
    n_gauges = len(ws_ids)

    # Initialize arrays
    q_mm = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    q_m3s = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    present = np.zeros((n_gauges, n_dates), dtype=bool)  # True where a value is shipped

    for i, gid in enumerate(ws_ids):
        # Try Compound first (has q_mm_day), then raw Discharge
        compound_file = COMPOUND_DIR / f"{gid}.csv"
        discharge_file = DISCHARGE_DIR / f"{gid}.csv"

        if compound_file.exists():
            df = pd.read_csv(compound_file, index_col="date", parse_dates=True)
            if "q_mm_day" in df.columns:
                sub = df["q_mm_day"].reindex(dates)
                valid = sub.notna()
                q_mm[i, valid.values] = sub[valid].values.astype(np.float32)
                present[i, valid.values] = True
            if "q_cms" in df.columns:
                sub = df["q_cms"].reindex(dates)
                valid = sub.notna()
                q_m3s[i, valid.values] = sub[valid].values.astype(np.float32)
        elif discharge_file.exists():
            df = pd.read_csv(discharge_file, index_col="date", parse_dates=True)
            col = [c for c in df.columns if "q" in c.lower() or "discharge" in c.lower()]
            if col:
                sub = df[col[0]].reindex(dates)
                valid = sub.notna()
                q_m3s[i, valid.values] = sub[valid].values.astype(np.float32)
                present[i, valid.values] = True

    # Flag the <=6-day in-place gap-fills (1) separately from observed (0) / missing (3),
    # after reverting the fills that extrapolate into longer gaps (2026-08-23).
    filled = _load_fill_mask(ws_ids, dates) == 1
    edge = _edge_fills(present, filled)
    q_mm[edge] = np.nan
    q_m3s[edge] = np.nan
    present[edge] = False
    filled[edge] = False
    print(f"  reverted {int(edge.sum()):,} gap-filled gauge-days that did not bridge observed days")
    q_flag = _discharge_quality_flags(present, filled)
    anomaly = _specific_discharge_anomaly(q_mm)
    print(f"  {int((anomaly == 1).sum())} gauges flagged specific_discharge_anomaly")

    ds = xr.Dataset(
        {
            "discharge_mm": (
                ["gauge_id", "time"],
                q_mm,
                {
                    "long_name": "Daily mean discharge as runoff depth",
                    # No CF standard_name: 'runoff_flux' is canonically kg m-2 s-1,
                    # not UDUNITS-convertible to the depth-rate mm d-1 (audit C2).
                    "units": "mm d-1",
                    "source": "AIS GMVO / Roshydromet",
                },
            ),
            "discharge_m3s": (
                ["gauge_id", "time"],
                q_m3s,
                {
                    "long_name": "Daily mean discharge volume",
                    "standard_name": "water_volume_transport_in_river_channel",
                    "units": "m3 s-1",
                    "source": "AIS GMVO / Roshydromet",
                },
            ),
            "specific_discharge_anomaly": (
                ["gauge_id"],
                anomaly,
                {
                    "long_name": "Implausible specific discharge flag",
                    "flag_values": np.array([-1, 0, 1], dtype=np.int8),
                    "flag_meanings": "no_discharge_record plausible implausible",
                    "description": (
                        f"1 = median discharge_mm exceeds {ANOMALY_MM_PER_DAY:g} mm d-1 over the "
                        "record, i.e. the reported volume is inconsistent with the catchment "
                        "area: delta distributaries, an underestimated catchment, or a small "
                        "creek whose reported discharge is implausible (likely a unit error at "
                        "source that the closed archive does not allow us to confirm). "
                        "Exclude these gauges from specific-discharge work; discharge_m3s is "
                        "released unchanged. 0 = plausible. -1 = no discharge record."
                    ),
                },
            ),
            "quality_flag": (
                ["gauge_id", "time"],
                q_flag,
                {
                    "long_name": "Data quality flag",
                    "flag_values": np.array([0, 1, 3], dtype=np.int8),
                    "flag_meanings": "observed gap_filled missing",
                    "description": (
                        "0 = observed (gauge-reported). 1 = gap-filled (a gap of "
                        "at most 6 days bounded by observations on both sides, "
                        "interpolated in place with a second-order polynomial; "
                        "the value is present but not an original observation). "
                        "3 = missing. Filter to flag == 0 for a strict "
                        "observed-only series."
                    ),
                },
            ),
        },
        coords={
            "gauge_id": ws_ids,
            "time": dates,
        },
        attrs={
            "title": "CAMELS-RU daily discharge",
            "Conventions": "CF-1.8",
            "source": "AIS GMVO / Roshydromet",
            "period": f"{PERIOD_START} to {PERIOD_END}",
            "quality_flag_values": "0=observed, 1=gap_filled, 3=missing",
            **_ACDD_ATTRS,
        },
    )
    ds["gauge_id"].attrs = dict(_GAUGE_ID_ATTRS)
    out = OUTPUT_DIR / "camels_ru_discharge.nc"
    ds.to_netcdf(
        out,
        encoding={
            "discharge_mm": {"dtype": "float32", "zlib": True, "complevel": 4},
            "discharge_m3s": {"dtype": "float32", "zlib": True, "complevel": 4},
            "quality_flag": {"dtype": "int8", "zlib": True, "complevel": 4},
            "specific_discharge_anomaly": {"dtype": "int8"},
        },
    )
    append_station_coordinates(out)
    n_with_data = int((q_flag != 3).any(axis=1).sum())
    print(f"  {n_with_data}/{n_gauges} gauges with data -> {out.name}")


def _load_forcing_notes() -> dict[str, str]:
    """Load the per-gauge fill notes produced by scripts/fill_meteo_gaps.py."""
    notes_file = ERA5_FILLED_DIR / "forcing_notes.json"
    if not notes_file.exists():
        return {}
    with notes_file.open() as fh:
        return json.load(fh)


def _select_era5_temp_file(gid: str, forcing_notes: dict[str, str]) -> Path:
    """Pick the ERA5-Land temperature CSV for a gauge by fill provenance.

    Returns the gap-filled CSV only when the gauge is listed in
    ``forcing_notes`` (the authoritative fill record written by
    ``scripts/fill_meteo_gaps.py``). Selecting by bare file existence would
    ship a stale climatology-filled CSV left behind from an earlier run while
    the notes -- and the per-gauge provenance shown to users -- say no fill
    was applied. This deliberately does not consult the filesystem.
    """
    if gid in forcing_notes:
        return ERA5_FILLED_DIR / f"{gid}.csv"
    return ERA5_DIR / f"{gid}.csv"


def _read_gauge_series(path: Path, col: str, dates: pd.DatetimeIndex) -> np.ndarray | None:
    """Read one daily column from a per-gauge forcing CSV, reindexed to ``dates``.

    Returns a float32 array aligned to ``dates`` (NaN where the source has no
    value for a date) or ``None`` when the file or column is absent.
    """
    if not path.exists():
        return None
    df = pd.read_csv(path, index_col="date", parse_dates=True)
    if col not in df.columns:
        return None
    return df[col].reindex(dates).to_numpy(dtype=np.float32)


def package_forcing() -> dict[str, str]:
    """Build meteorological forcing NetCDF.

    For each gauge's ERA5 temperature we read ``era5_land_filled/<gid>.csv``
    when it exists (the 24 gauges whose 2023 or 2008-2022 ERA5-Land coverage
    had gaps — see ``scripts/fill_meteo_gaps.py``) and fall back to the
    as-aggregated CSV at ``era5_land/`` otherwise. Returns the fill-notes
    dict so downstream packaging (``gauge_summary.csv``) can attach
    per-gauge provenance strings.
    """
    print("Packaging forcing...")

    ws = gpd.read_file(GEOM_DIR / "camels_watersheds.gpkg")
    ws_ids = sorted(ws.gauge_id.astype(str).unique())
    dates = pd.date_range(PERIOD_START, PERIOD_END, freq="D")
    n_dates = len(dates)
    n_gauges = len(ws_ids)

    forcing_notes = _load_forcing_notes()
    n_filled_gauges = sum(1 for gid in ws_ids if gid in forcing_notes)
    print(
        f"  reading forcing: {n_gauges} gauges, {n_filled_gauges} with gap-fill applied "
        f"(from {ERA5_FILLED_DIR.name}/)"
    )

    # Variables: MSWEP precip (primary) + ERA5-Land/GPCP precip (intercomparison),
    # ERA5-Land temp (mean, min, max), PET
    precip = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    precip_era5 = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    precip_gpcp = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    t_mean = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    t_min = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    t_max = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    pet = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)

    for i, gid in enumerate(ws_ids):
        # MSWEP precipitation (primary released forcing)
        s = _read_gauge_series(MSWEP_DIR / f"{gid}.csv", "precipitation", dates)
        if s is not None:
            precip[i] = s

        # ERA5-Land precipitation (corrected, de-accumulated) — intercomparison only
        s = _read_gauge_series(ERA5_TP_DIR / f"{gid}.csv", "prcp", dates)
        if s is not None:
            precip_era5[i] = s

        # GPCP v3.3 precipitation — intercomparison only
        s = _read_gauge_series(GPCP_DIR / f"{gid}.csv", "precip", dates)
        if s is not None:
            precip_gpcp[i] = s

        # ERA5-Land temperature — use the filled CSV only for gauges the fill
        # record (forcing_notes) actually lists, never by bare file existence.
        era5_file = _select_era5_temp_file(gid, forcing_notes)
        for var, arr in (("t_mean", t_mean), ("t_min", t_min), ("t_max", t_max)):
            s = _read_gauge_series(era5_file, var, dates)
            if s is not None:
                arr[i] = s

        # GLEAM4 potential evaporation
        s = _read_gauge_series(GLEAM_DIR / f"{gid}.csv", "potential_evaporation", dates)
        if s is not None:
            pet[i] = s

    ds = xr.Dataset(
        {
            "precip_mswep": (
                ["gauge_id", "time"],
                precip,
                {
                    "long_name": "Precipitation (MSWEP v2.8)",
                    "units": "mm d-1",
                    "source": "MSWEP v2.8 (Beck et al., 2019)",
                    "note": "Recommended primary precipitation forcing.",
                },
            ),
            "precip_era5": (
                ["gauge_id", "time"],
                precip_era5,
                {
                    "long_name": "Precipitation (ERA5-Land, de-accumulated)",
                    "units": "mm d-1",
                    "source": "ERA5-Land (Munoz-Sabater et al., 2021)",
                    "note": (
                        "Corrected de-accumulated ERA5-Land total precipitation, "
                        "provided for forcing intercomparison (manuscript Sect. 6.3). "
                        "Not the recommended forcing; use precip_mswep for modelling."
                    ),
                },
            ),
            "precip_gpcp": (
                ["gauge_id", "time"],
                precip_gpcp,
                {
                    "long_name": "Precipitation (GPCP v3.3)",
                    "units": "mm d-1",
                    "source": "GPCP v3.3 (NASA MEaSUREs, doi:10.5067/MEASURES/GPCP/DATA307)",
                    "note": (
                        "Provided for forcing intercomparison (manuscript Sect. 6.3). "
                        "0.5-degree product; coverage is sparser than MSWEP/ERA5-Land. "
                        "Not the recommended forcing; use precip_mswep for modelling."
                    ),
                },
            ),
            "temp_mean": (
                ["gauge_id", "time"],
                t_mean,
                {
                    "long_name": "Mean daily air temperature at 2m",
                    "standard_name": "air_temperature",
                    "cell_methods": "time: mean",
                    "units": "degC",
                    "source": "ERA5-Land (Munoz-Sabater et al., 2021)",
                },
            ),
            "temp_min": (
                ["gauge_id", "time"],
                t_min,
                {
                    "long_name": "Minimum daily air temperature at 2m",
                    "standard_name": "air_temperature",
                    "cell_methods": "time: minimum",
                    "units": "degC",
                    "source": "ERA5-Land (Munoz-Sabater et al., 2021)",
                },
            ),
            "temp_max": (
                ["gauge_id", "time"],
                t_max,
                {
                    "long_name": "Maximum daily air temperature at 2m",
                    "standard_name": "air_temperature",
                    "cell_methods": "time: maximum",
                    "units": "degC",
                    "source": "ERA5-Land (Munoz-Sabater et al., 2021)",
                },
            ),
            "pet": (
                ["gauge_id", "time"],
                pet,
                {
                    "long_name": "Potential evaporation (GLEAM4)",
                    "units": "mm d-1",
                    "source": "GLEAM4 (Miralles et al., 2025, Sci. Data 12, 416)",
                    "method": (
                        "Penman equation from net radiation, air temperature, wind "
                        "speed, vegetation height, and vapour pressure deficit "
                        "(GLEAM4 v4.2a potential evaporation)"
                    ),
                },
            ),
        },
        coords={"gauge_id": ws_ids, "time": dates},
        attrs={
            "title": "CAMELS-RU meteorological forcing",
            "time_convention": (
                "UTC calendar days as defined by each gridded product; discharge and "
                "water level are Roshydromet local days"
            ),
            "Conventions": "CF-1.8",
            "precip_source": "MSWEP v2.8 (Beck et al., 2019)",
            "alt_precip_sources": (
                "precip_era5 = ERA5-Land de-accumulated total precipitation (corrected); "
                "precip_gpcp = GPCP v3.3. Both are provided for the forcing "
                "intercomparison of manuscript Sect. 6.3; precip_mswep (MSWEP v2.8) "
                "is the recommended primary forcing."
            ),
            "temp_source": "ERA5-Land (Munoz-Sabater et al., 2021)",
            "pet_source": "GLEAM4 (Miralles et al., 2025)",
            "pet_method": "Penman potential evaporation (GLEAM4 v4.2a)",
            "period": f"{PERIOD_START} to {PERIOD_END}",
            "precip_units": "mm d-1",
            "temp_units": "degC",
            "pet_units": "mm d-1",
            "gap_fill_method": (
                "ERA5-Land temperature is gap-filled for 7 gauges sitting east of the "
                "locally-downloaded ERA5-Land tile domain (~170°E): their 2008–2022 "
                "series is spliced from the nearest valid land cell of the raw tiles, "
                "with 2023 retained from native basin aggregation. No other temperature "
                "fill is applied — all 2023 basin-mean temperature is real aggregation, "
                "and MSWEP precipitation and GLEAM4 PET have 0 % NaN. See "
                "camels_ru_gauge_summary.csv forcing_note column and "
                "camels_ru_forcing_notes.csv for per-gauge provenance."
            ),
            "gap_fill_n_gauges_affected": len(forcing_notes),
            **_ACDD_ATTRS,
        },
    )
    ds["gauge_id"].attrs = dict(_GAUGE_ID_ATTRS)
    out = OUTPUT_DIR / "camels_ru_forcing.nc"
    encoding = {v: {"dtype": "float32", "zlib": True, "complevel": 4} for v in ds.data_vars}
    ds.to_netcdf(out, encoding=encoding)
    append_station_coordinates(out)
    print(f"  {n_gauges} gauges -> {out.name}")
    return forcing_notes


def package_attributes() -> None:
    """Copy HydroATLAS attributes CSV."""
    print("Packaging attributes...")
    if not ATTRS_FILE.exists():
        print(f"  WARNING: {ATTRS_FILE} not found, skipping")
        return
    df = pd.read_csv(ATTRS_FILE)
    out = OUTPUT_DIR / "camels_ru_attributes.csv"
    df.to_csv(out, index=False)
    print(f"  {len(df)} catchments, {len(df.columns)} columns -> {out.name}")


SIGNATURES_STATS_DIR = DATA_DIR / "statistics"
README_SOURCE = PROJECT_ROOT / "release" / "CAMELS_RU_v1.0" / "README.md"


def package_readme() -> None:
    """Copy the canonical Zenodo README into OUTPUT_DIR.

    The source-of-truth lives at ``release/CAMELS_RU_v1.0/README.md`` and is
    hand-maintained (file descriptions, gauge counts, quality-grading summary).
    When OUTPUT_DIR is that same directory we skip the copy (no-op on a
    production build); rebuilds to alternate dirs (e.g. ``.tmp/zenodo_rebuild/``)
    get the README so the bundle is self-contained.
    """
    print("Packaging README...")
    dst = OUTPUT_DIR / "README.md"
    if README_SOURCE.resolve() == dst.resolve():
        print(f"  source == destination ({dst}); skipping copy")
        return
    if not README_SOURCE.exists():
        raise FileNotFoundError(f"README source missing: {README_SOURCE}")
    shutil.copy2(README_SOURCE, dst)
    print(f"  {README_SOURCE.name} -> {dst}")


def package_signatures() -> None:
    """Copy the 15-signature CSVs produced by scripts/create_paper_signatures.py.

    create_paper_signatures.py writes to ``data/CAMELS_RU/statistics/`` by
    default; ``main()`` orchestrates a fresh run before this step, so both files
    are expected to exist when we get here.
    """
    print("Packaging signatures...")
    per_gauge = SIGNATURES_STATS_DIR / "camels_ru_signatures.csv"
    summary = SIGNATURES_STATS_DIR / "camels_ru_signatures_summary.csv"
    missing = [p for p in (per_gauge, summary) if not p.exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing signature CSVs: {[str(p) for p in missing]}. "
            "Run scripts/create_paper_signatures.py first (orchestrated by main())."
        )
    shutil.copy2(per_gauge, OUTPUT_DIR / per_gauge.name)
    shutil.copy2(summary, OUTPUT_DIR / summary.name)
    print(f"  {per_gauge.name} + {summary.name} -> release/")


def _write_forcing_notes_csv(forcing_notes: dict[str, str]) -> None:
    """Ship the full per-gauge fill-provenance table in the release directory.

    The discharge-gauge-only ``camels_ru_gauge_summary.csv`` captures
    ``forcing_note`` for filled gauges that are also tracked there, but 17 of
    the 24 filled gauges are water-level-only and have no summary row. The
    standalone ``camels_ru_forcing_notes.csv`` file documents all 24 so that
    every fill is discoverable without cross-referencing a JSON artefact.
    """
    out = OUTPUT_DIR / "camels_ru_forcing_notes.csv"
    if not forcing_notes:
        # Still emit the header so downstream tooling has a stable schema.
        pd.DataFrame(columns=["gauge_id", "forcing_note"]).to_csv(out, index=False)
        print(f"  forcing_notes: no gap-fills applied; empty {out.name} written")
        return
    df = pd.DataFrame(
        sorted(forcing_notes.items()),
        columns=["gauge_id", "forcing_note"],
    )
    df.to_csv(out, index=False)
    print(f"  forcing_notes: {len(df)} filled gauges -> {out.name}")


def _update_gauge_summary_with_forcing_notes(forcing_notes: dict[str, str]) -> None:
    """Attach the per-gauge ``forcing_note`` column to ``camels_ru_gauge_summary.csv``.

    The summary file lists only the discharge-gauge subset, so problem gauges
    absent from it are documented separately via ``camels_ru_forcing_notes.csv``
    (see :func:`_write_forcing_notes_csv`). We emit a one-line reminder listing
    the absent gauge IDs so a future diff shows which artefact contains which
    provenance.
    """
    summary = OUTPUT_DIR / "camels_ru_gauge_summary.csv"
    if not summary.exists():
        print(f"  WARNING: {summary} missing, cannot attach forcing_note")
        return
    df = pd.read_csv(summary, dtype={"gauge_id": str})
    df["forcing_note"] = df["gauge_id"].map(forcing_notes).fillna("")
    df.to_csv(summary, index=False)
    n_annotated = int((df["forcing_note"] != "").sum())
    missing = [g for g in forcing_notes if g not in set(df["gauge_id"])]
    print(f"  gauge_summary: {n_annotated} rows annotated with forcing_note")
    if missing:
        print(
            f"  note: {len(missing)} filled gauges absent from gauge_summary "
            f"(water-level only); see camels_ru_forcing_notes.csv for provenance "
            f"({sorted(missing)})"
        )


_LEVEL_HEIGHTS_FILE = DATA_DIR / "AisLevelCsv" / "gauge_heights.csv"
_LEVEL_GTS_HEIGHTS_FILE = DATA_DIR / "AisLevelGTSCsv" / "GTS_heights.csv"


def check_inventory_heights(heights: pd.Series, reference: pd.Series) -> pd.Series:
    """Withhold disagreements at source precision. Never substitute inventory heights."""
    other = reference.reindex(heights.index).round(2)
    return heights.mask(other.notna() & heights.round(2).ne(other))


def _load_gauge_zero_heights() -> dict[str, float]:
    """Require the conservative annual-header calculation, not legacy first-file heights."""
    if __package__:
        from .ParseAisHData import history_heights
    else:
        from ParseAisHData import history_heights

    rows = []
    for path in (_LEVEL_HEIGHTS_FILE, _LEVEL_GTS_HEIGHTS_FILE):
        history = pd.read_csv(path.parent / "stage_history.csv")
        rows.append(history_heights(history).height)
    heights = pd.concat(rows, verify_integrity=True).astype(float).round(2)
    gauges = (
        gpd.read_file(
            GEOM_DIR / "camels_gauges.gpkg", columns=["gauge_id", "height"], ignore_geometry=True
        )
        .astype({"gauge_id": int})
        .set_index("gauge_id", verify_integrity=True)
    )
    valid = check_inventory_heights(heights, gauges.height).dropna()
    return {str(gid): float(h) for gid, h in valid.items()}


def check_stage_year_flags(history, ids, dates, flags):
    """Compare every station-year's observed count with its selected source block."""
    selected = history.loc[history["selected"], ["gauge_id", "year", "reported_days"]].copy()
    selected["gauge_id"] = selected["gauge_id"].astype(str)
    selected = selected[selected.gauge_id.isin(ids) & selected.year.isin(dates.year.unique())]
    if selected.reported_days.isna().any():
        raise ValueError("Missing reported-day count in stage history")
    # Pivot also rejects competing selected blocks for the same station-year.
    expected = selected.pivot(index="gauge_id", columns="year", values="reported_days")
    years = dates.year
    expected = expected.reindex(index=ids, columns=years.unique()).astype(float)
    # The raw table includes this one reviewed reading. The delivered series must not.
    excluded = pd.Timestamp("2012-03-03")
    if (
        "78040" in expected.index
        and excluded in dates
        and pd.notna(expected.loc["78040", excluded.year])
    ):
        i = expected.index.get_loc("78040")
        if flags[i, dates.get_loc(excluded)] != 3:
            raise ValueError("Expected missing stage at 78040 on 2012-03-03")
        expected.loc["78040", excluded.year] -= 1
    expected = expected.fillna(0)
    for year in expected.columns:
        observed = np.count_nonzero(flags[:, years == year] == 0, axis=1)
        mismatch = np.flatnonzero(observed != expected[year].to_numpy())
        if mismatch.size:
            raise ValueError(
                f"Stage support differs for {ids[mismatch[0]]} in {year}. "
                "Rebuild stage fragments, daily records and fill mask together."
            )


def absolute_height(stage: np.ndarray, zero: np.ndarray) -> np.ndarray:
    """Add the datum in float64 and round only the final elevation to float32."""
    return (stage.astype(float) / 100 + zero.astype(float)[:, None]).astype("f4")


def stage_screen_from_discharge(path, ids, dates, stage, flags, types):
    """Compute the observed-only screen from the paired files of this build."""
    from utils.release_io import open_release_dataset

    if __package__:
        from .stage_discharge_consistency import OPEN_WATER_MONTHS, WEAK, rho_for
    else:
        from stage_discharge_consistency import OPEN_WATER_MONTHS, WEAK, rho_for

    with open_release_dataset(path) as ds:
        if list(ds.gauge_id.values.astype(str)) != ids or not dates.equals(
            pd.DatetimeIndex(ds.time.values)
        ):
            raise ValueError("Discharge and stage axes differ")
        q = ds.discharge_m3s.values
        paired = (ds.quality_flag.values == 0) & (flags == 0)
    paired &= np.isfinite(q) & np.isfinite(stage) & dates.month.isin(OPEN_WATER_MONTHS)
    result = np.full(len(ids), -1, dtype="i1")
    for i in np.flatnonzero(types == 0):
        rho, _ = rho_for(q[i], stage[i], paired[i])
        if np.isfinite(rho):
            result[i] = int(rho < WEAK)
    return result


def package_water_level() -> None:
    """Build water-level NetCDF from per-gauge CSVs.

    Produces a single ``gauge × time`` NetCDF mirroring the discharge layout:

    - ``water_level_cm``: signed stage relative to gauge zero-post (native AIS GMVO ``lvl_sm``)
    - ``water_level_mbs``: calculated elevation in metres, computed as
      ``water_level_cm / 100 + gauge_zero_m``; NaN for gauges without a
      known zero-post elevation
    - ``gauge_zero_m`` (per-gauge 1D): screened zero-post elevation in m
    - ``gauge_type`` (per-gauge 1D): 0 = river, 1 = reservoir / hydropower

    No A–F quality grading is applied to water-level data; users should assess
    per-gauge completeness before use.
    """
    print("Packaging water level...")

    # Remove legacy CSV-per-gauge folder from prior releases to keep the
    # bundle single-source-of-truth and avoid stale files in SHA256SUMS.
    legacy_dir = OUTPUT_DIR / "camels_ru_water_level"
    if legacy_dir.exists() and legacy_dir.is_dir():
        shutil.rmtree(legacy_dir)
        print(f"  removed legacy folder: {legacy_dir.name}/")

    ws = gpd.read_file(GEOM_DIR / "camels_watersheds.gpkg")
    ws_ids = sorted(ws.gauge_id.astype(str).unique())
    dates = pd.date_range(PERIOD_START, PERIOD_END, freq="D")
    n_dates = len(dates)
    n_gauges = len(ws_ids)

    heights = _load_gauge_zero_heights()

    lvl_cm = np.full((n_gauges, n_dates), np.nan, dtype=np.float32)
    gauge_zero_m = np.full(n_gauges, np.nan, dtype=np.float32)
    gauge_type = np.full(n_gauges, -1, dtype=np.int8)  # -1 = no water-level record (documented class)

    n_river = 0
    n_reservoir = 0
    for i, gid in enumerate(ws_ids):
        river_file = LEVEL_DIR / f"{gid}.csv"
        gts_file = LEVEL_GTS_DIR / f"{gid}.csv"
        if river_file.exists():
            src = river_file
            gauge_type[i] = 0
            n_river += 1
        elif gts_file.exists():
            src = gts_file
            gauge_type[i] = 1
            n_reservoir += 1
        else:
            continue

        df = pd.read_csv(src, index_col="date", parse_dates=True)
        if "lvl_sm" in df.columns:
            sub = df["lvl_sm"].reindex(dates)
            valid = sub.notna()
            lvl_cm[i, valid.values] = sub[valid].values.astype(np.float32)

        if gid in heights:
            gauge_zero_m[i] = np.float32(heights[gid])

    # Provenance: revert interpolations that do not bridge observed days (same rule as
    # discharge), then flag 0 observed / 1 gap-filled / 2 zero-replaced / 3 missing.
    if not WATER_LEVEL_FILL_MASK.exists():
        raise FileNotFoundError("Regenerate the stage fill mask before packaging")
    mask = _load_fill_mask(ws_ids, dates, WATER_LEVEL_FILL_MASK)
    present = ~np.isnan(lvl_cm)
    filled = (mask == 1) & present
    edge = _edge_fills(present, filled)
    lvl_cm[edge] = np.nan
    present[edge] = False
    filled[edge] = False
    print(f"  reverted {int(edge.sum()):,} interpolated gauge-days that did not bridge observed days")
    lvl_flag = _discharge_quality_flags(present, filled)
    lvl_flag[present & (mask == 2)] = 2
    n_fill, n_zero = int((lvl_flag == 1).sum()), int((lvl_flag == 2).sum())
    print(f"  flagged {n_fill:,} gap-filled and {n_zero:,} zero-replaced gauge-days")

    history = pd.concat(
        pd.read_csv(path.parent / "stage_history.csv")
        for path in (_LEVEL_HEIGHTS_FILE, _LEVEL_GTS_HEIGHTS_FILE)
    )
    check_stage_year_flags(history, ws_ids, dates, lvl_flag)
    stage_screen = stage_screen_from_discharge(
        OUTPUT_DIR / "camels_ru_discharge.nc", ws_ids, dates, lvl_cm, lvl_flag, gauge_type
    )
    # Calculated elevation (m) = stage (cm) / 100 + zero-post (m)
    lvl_mbs = absolute_height(lvl_cm, gauge_zero_m)

    ds = xr.Dataset(
        {
            "water_level_cm": (
                ["gauge_id", "time"],
                lvl_cm,
                {
                    "long_name": "Daily water level (signed stage relative to gauge zero-post)",
                    "units": "cm",
                    "source": "AIS GMVO / Roshydromet",
                    "comment": (
                        "Relative stage reading in centimetres, measured from the "
                        "gauge zero-post as reported by AIS GMVO. Negative stage is permitted."
                    ),
                },
            ),
            "water_level_mbs": (
                ["gauge_id", "time"],
                lvl_mbs,
                {
                    "long_name": "Daily elevation using the screened gauge zero",
                    "units": "m",
                    "source": "AIS GMVO / Roshydromet + gauge_heights",
                    "comment": (
                        "Calculated water-surface elevation in metres, computed as "
                        "water_level_cm / 100 + gauge_zero_m. NaN where the "
                        "zero-post elevation is unknown."
                    ),
                },
            ),
            "gauge_zero_m": (
                ["gauge_id"],
                gauge_zero_m,
                {
                    "long_name": "Screened gauge zero-post elevation",
                    "units": "m",
                    "source": "AIS GMVO gauge_heights.csv + GTS_heights.csv",
                },
            ),
            "quality_flag": (
                ["gauge_id", "time"],
                lvl_flag,
                {
                    "long_name": "Data quality flag",
                    "flag_values": np.array([0, 1, 2, 3], dtype=np.int8),
                    "flag_meanings": "observed gap_filled zero_replaced missing",
                    "description": (
                        "0 = observed (gauge-reported). 1 = gap-filled (a gap of at most "
                        "6 days, 15 for reservoir gauges, bounded by observations on both "
                        "sides and interpolated in place with a second-order polynomial). "
                        "2 = parsed zero replaced, including dry and frozen codes. 3 = missing. "
                        "Filter to flag == 0 for a strict observed-only series."
                    ),
                },
            ),
            "gauge_type": (
                ["gauge_id"],
                gauge_type,
                {
                    "long_name": "Gauge classification",
                    "flag_values": np.array([-1, 0, 1], dtype=np.int8),
                    "flag_meanings": ("no_water_level_record river reservoir_or_hydropower"),
                    "comment": (
                        "-1 marks gauges with no water-level series (discharge-only "
                        "gauges on the shared 3353-gauge axis); their water_level_* "
                        "values are NaN. It is a documented class, not a missing-data "
                        "sentinel (audit C1)."
                    ),
                },
            ),
            "stage_discharge_screen": (
                ["gauge_id"],
                stage_screen,
                {
                    "long_name": "Stage-discharge consistency screen",
                    "flag_values": np.array([-1, 0, 1], dtype=np.int8),
                    "flag_meanings": "not_assessed consistent inconsistent",
                    "comment": (
                        "Spearman rank correlation between water_level_cm and "
                        "discharge_m3s over days observed in both files (quality_flag "
                        "= 0), restricted to the open-water months May to October "
                        "because backwater shifts the rating under ice. 1 marks a "
                        "correlation below 0.5, which includes a small set of gauges "
                        "whose stage falls as discharge rises; the closed AIS GMVO "
                        "archive does not allow the cause to be confirmed at source. "
                        "-1 marks gauges with fewer than 365 jointly observed days or "
                        "no discharge record. This screens ingestion consistency, not "
                        "observational accuracy: it cannot detect an error shared by "
                        "both series at source."
                    ),
                },
            ),
        },
        coords={
            "gauge_id": ws_ids,
            "time": dates,
        },
        attrs={
            "title": "CAMELS-RU daily water level",
            "Conventions": "CF-1.8",
            "source": "AIS GMVO / Roshydromet",
            "period": f"{PERIOD_START} to {PERIOD_END}",
            "datum": "Screened AIS station zero. Disputed elevations are withheld.",
            "grading": (
                "No A-F quality grade is assigned to water-level data; "
                "users should assess per-gauge completeness before use."
            ),
            "gap_fill_method": (
                "Second-order polynomial interpolation of gaps of at most 6 days "
                "(river gauges) or 15 days (reservoir/hydropower gauges) bounded by "
                "observations on both sides. Parsed zeros use calendar-date medians "
                "or interpolation. Both are flagged in "
                "quality_flag (1 and 2)."
            ),
            "quality_flag_values": "0=observed, 1=gap_filled, 2=zero_replaced, 3=missing",
            **_ACDD_ATTRS,
        },
    )
    ds["gauge_id"].attrs = dict(_GAUGE_ID_ATTRS)
    out = OUTPUT_DIR / "camels_ru_water_level.nc"
    ds.to_netcdf(
        out,
        encoding={
            "water_level_cm": {"dtype": "float32", "zlib": True, "complevel": 4},
            "water_level_mbs": {"dtype": "float32", "zlib": True, "complevel": 4},
            "gauge_zero_m": {"dtype": "float32", "zlib": True, "complevel": 4},
            "quality_flag": {"dtype": "int8", "zlib": True, "complevel": 4},
            "gauge_type": {"dtype": "int8", "zlib": True, "complevel": 4},
            "stage_discharge_screen": {"dtype": "int8", "zlib": True, "complevel": 4},
        },
    )
    append_station_coordinates(out)
    n_with_mbs = int(np.isfinite(gauge_zero_m).sum())
    n_with_data = n_river + n_reservoir
    print(
        f"  {n_with_data}/{n_gauges} gauges with data "
        f"({n_river} river, {n_reservoir} reservoir/hydropower); "
        f"{n_with_mbs} with zero-post elevation -> {out.name}"
    )


def _run(cmd: list[str], label: str) -> None:
    """Run a pipeline step as a subprocess, streaming output."""
    import subprocess

    print(f"\n[{label}] {' '.join(cmd)}")
    # Command list is constructed internally from hardcoded binary + pipeline flags, not user input.
    subprocess.run(cmd, check=True, cwd=PROJECT_ROOT)  # noqa: S603


def run_year_grades() -> None:
    """Regenerate year_grades.csv + gauge_summary.csv from Compound/by_grade/."""
    _run(
        [
            "pixi",
            "run",
            "python",
            "scripts/create_year_grades.py",
            "--output-dir",
            str(OUTPUT_DIR),
        ],
        "year_grades",
    )


def run_signatures() -> None:
    """Regenerate the 15-signature CSVs into data/CAMELS_RU/statistics/."""
    SIGNATURES_STATS_DIR.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "pixi",
            "run",
            "python",
            "scripts/create_paper_signatures.py",
            "--discharge-nc",
            str(OUTPUT_DIR / "camels_ru_discharge.nc"),
            "--boundaries",
            str(OUTPUT_DIR / "camels_ru_boundaries.gpkg"),
            "--output-dir",
            str(SIGNATURES_STATS_DIR),
        ],
        "signatures",
    )


def write_checksums(directory: Path | None = None) -> None:
    """Write SHA256SUMS for every file in OUTPUT_DIR (relative paths, one per line)."""
    import hashlib

    print("Writing SHA256SUMS...")
    directory = OUTPUT_DIR if directory is None else directory
    checksum_path = directory / "SHA256SUMS"
    # Collect files, sorted, skipping the checksums file itself if already present
    files = sorted(p for p in directory.rglob("*") if p.is_file() and p != checksum_path)
    lines: list[str] = []
    for f in files:
        h = hashlib.sha256()
        with f.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        rel = f.relative_to(directory).as_posix()
        lines.append(f"{h.hexdigest()}  {rel}")
    checksum_path.write_text("\n".join(lines) + "\n")
    print(f"  {len(lines)} files -> {checksum_path.name}")


def main() -> None:
    """Parse CLI args and orchestrate the full Zenodo-bundle build pipeline."""
    global OUTPUT_DIR  # noqa: PLW0603 — single override at startup so nested helpers see the new dir
    import argparse

    default_out = OUTPUT_DIR
    parser = argparse.ArgumentParser(
        description="Build the CAMELS-RU Zenodo release bundle.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=f"Release directory (default: {default_out})",
    )
    parser.add_argument(
        "--skip-year-grades",
        action="store_true",
        help="Skip regenerating year_grades.csv / gauge_summary.csv",
    )
    parser.add_argument(
        "--skip-signatures",
        action="store_true",
        help="Skip regenerating signature CSVs (reuses data/CAMELS_RU/statistics/)",
    )
    parser.add_argument(
        "--skip-checksums",
        action="store_true",
        help="Skip writing SHA256SUMS at end",
    )
    parser.add_argument(
        "--amend-metadata-from",
        type=Path,
        help="Verified source bundle for metadata-only v1.1 amendment",
    )
    parser.add_argument(
        "--cf19",
        action="store_true",
        help="Apply the approved CF-1.9 station dimension schema (metadata amendment only)",
    )
    args = parser.parse_args()
    if args.cf19 and args.amend_metadata_from is None:
        parser.error("--cf19 requires --amend-metadata-from")

    if args.amend_metadata_from is not None:
        if args.output_dir is None:
            parser.error("--amend-metadata-from requires an explicit --output-dir")
        if args.skip_year_grades or args.skip_signatures or args.skip_checksums:
            parser.error("--skip-* flags are not applicable to metadata amendment")
        amend_metadata(args.amend_metadata_from, args.output_dir, cf19=args.cf19)
        return

    OUTPUT_DIR = args.output_dir if args.output_dir is not None else default_out
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Packaging CAMELS-RU dataset to {OUTPUT_DIR}\n")

    # Stage 1: static artefacts + time-series NetCDFs (both needed before grading/signatures)
    package_readme()
    package_boundaries()
    package_attributes()
    package_discharge()
    package_water_level()
    forcing_notes = package_forcing()

    # Stage 2: quality grading (reads Compound/by_grade/, writes year_grades + gauge_summary)
    if not args.skip_year_grades:
        run_year_grades()

    # Stage 3: forcing-note column on gauge_summary + standalone forcing_notes CSV
    _update_gauge_summary_with_forcing_notes(forcing_notes)
    _write_forcing_notes_csv(forcing_notes)

    # Stage 4: signatures (reads the just-built discharge.nc + boundaries + meteo inputs)
    if not args.skip_signatures:
        run_signatures()
    package_signatures()

    # Stage 5: integrity manifest
    if not args.skip_checksums:
        write_checksums()

    print(f"\nDone. Release package at: {OUTPUT_DIR}")
    total = 0
    for f in OUTPUT_DIR.rglob("*"):
        if f.is_file():
            total += f.stat().st_size
    print(f"Total size: {total / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
