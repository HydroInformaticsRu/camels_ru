"""Strict map counts require either intermediate inputs or a local macro."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import hess_quality_audit as audit

ROOT = Path(__file__).resolve().parents[1]


def test_optional_counts() -> None:
    data = {
        "attrs": pd.DataFrame(),
        "boundaries": pd.DataFrame(),
        "gauge_summary": pd.DataFrame(),
        "year_grades": pd.DataFrame({"2012": ["A"]}),
        "sigs": pd.DataFrame(
            {
                "is_anomalous": [False],
                "half_flow_date": [50],
                "runoff_ratio": [0.4],
                "aridity_index": [1.1],
                "evaporative_index": [0.6],
            }
        ),
    }
    dataset = xr.Dataset({var: ("time", [1.0]) for var in ("discharge_mm", "water_level_cm")})
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / ".tmp") as tmp:
        out = Path(tmp)
        for count in (None, 0, 1234):
            with (
                patch.object(audit, "ROOT", out),
                patch.object(
                    audit,
                    "_parse_macro_int",
                    side_effect={"nsigngaugesstrict": count}.get,
                ),
                patch.object(audit, "open_release_dataset", return_value=dataset),
            ):
                trace = audit._build_strict_subset_trace(out, workers=1)
                flow = audit._build_subset_flow(data, out, trace)
                direct = audit._build_subset_flow(data, out)
            for frame in (trace, flow, direct):
                rows = frame.tail(2).to_dict(orient="records")
                json.dumps(rows, allow_nan=False)
                assert rows[0]["n"] == count and rows[1]["n"] is None
                assert rows[1]["status"].startswith("unavailable")
                if count is not None:
                    assert rows[0]["status"].startswith("macro_only")
            assert pd.read_csv(out / "subset_flow.csv")["n"].isna().sum() == 1 + (count is None)


if __name__ == "__main__":
    test_optional_counts()
