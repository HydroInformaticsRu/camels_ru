"""Rebuilding flow products must reject discharge changes outside the audited gauges."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from rebuild_flow_products import rebuild  # noqa: E402


def test_rebuild_rejects_an_unaudited_gauge_change() -> None:
    scratch = ROOT / ".tmp"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch) as work:
        parent = Path(work) / "parent"
        package = Path(work) / "candidate"
        parent.mkdir()
        package.mkdir()
        coords = {"gauge_id": ["49001", "99999"], "time": pd.date_range("2020-01-01", periods=1)}
        for folder, unaudited_q in [(parent, 3.0), (package, 4.0)]:
            dims = ("gauge_id", "time")
            ds = xr.Dataset(
                {
                    "discharge_mm": (dims, [[1.0], [unaudited_q]]),
                    "discharge_m3s": (dims, [[10.0], [30.0]]),
                    "quality_flag": (dims, [[0], [0]]),
                    "specific_discharge_anomaly": ("gauge_id", [0, 0]),
                },
                coords=coords,
            )
            ds.to_netcdf(folder / "camels_ru_discharge.nc")

        try:
            rebuild(parent, package, workers=1)
        except ValueError as exc:
            assert str(exc) == "Unaudited discharge change at gauge(s): 99999"
        else:
            raise AssertionError("Rebuild accepted a change at an unaudited gauge")
        assert list(package.iterdir()) == [package / "camels_ru_discharge.nc"]


def test_packaging_rejects_mixed_products() -> None:
    """Changing just one of the five reviewed CSVs must prevent archive creation."""
    import package_ais_candidate as pack

    scratch = ROOT / ".tmp"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch) as work:
        folder = Path(work)
        products = (
            pack.YEAR_FLAGS,
            pack.YEAR_GRADES,
            pack.GAUGE_SUMMARY,
            pack.SIGNATURES,
            pack.SIGNATURES_SUMMARY,
        )
        assert set(products) == set(pack.FLOW_SHA256)
        for name in products:
            (folder / name).write_text(f"reviewed {name}")
        digests = {name: pack.sha(folder / name) for name in products}
        (folder / "files.csv").write_text("audit")
        out = folder / "candidate"
        with (
            patch.object(pack, "verify_parent"),
            patch.object(pack, "MANIFEST", pack.sha(folder / "files.csv")),
            patch.object(pack, "FLOW_SHA256", digests),
        ):
            pack.verify_flow_products(folder)
            for name in products:
                (folder / name).write_text("old product")
                with np.testing.assert_raises_regex(ValueError, name):
                    pack.build(folder, folder, folder, folder, folder, out)
                assert not out.exists() and not out.with_suffix(".zip").exists()
                (folder / name).write_text(f"reviewed {name}")


if __name__ == "__main__":
    test_packaging_rejects_mixed_products()
    test_rebuild_rejects_an_unaudited_gauge_change()
    print("PASS: test_flow_products")
