# CAMELS-RU validation

The [v1.0.1 deposit](https://doi.org/10.5281/zenodo.25504706) records [the processing revision](https://github.com/HydroInformaticsRu/camels_ru/tree/f7c3af94c6cff4140a1d98b4d0094fd6e6556096). The [follow-up safeguards](https://github.com/HydroInformaticsRu/camels_ru/commit/0fa8992c82ae591e7c8440783bebee07f81afc27) check rebuilds against that release.

## What to check

- [Workbook audit](tables/ais_tokens.md) covers the final parsing changes. The [stage history](tables/stage_history.md) and [signed-stage audit](tables/signed_stage.md) document earlier steps. Intermediate counts refer to the indicated processing stage.
- [Grade flags](tables/flag_frequencies.csv) summarise 28,668 assessed gauge-years. A strict grade-A gauge must have grade A in every assessed year.
- [Stage and discharge](tables/stage_discharge.csv) provide an internal consistency check. Of 2,108 river gauges with sufficient paired observations from May through October, 124 have Spearman correlations below 0.5. Seven are negative.
- [Diagnostic summaries](diagnostics/) retain the cold-region example and historical sensitivity checks. The archived robustness verdict concerns a separate sensitivity analysis. Additional outputs from local audit runs are ignored.
- The [original flag census](v1.0/flag_frequencies.csv) is specific to v1.0. Its counts predate the signed-discharge correction.

The tables in this directory are reference copies. Legacy analysis scripts that
use v1.0 write local results under `results/`. To reproduce the corrected stage
and discharge tables, follow the [v1.0.1 workbook audit](tables/ais_tokens.md).
The historical `hess_quality_audit.py` also requires the local forcing sources
listed in its preflight. If neither intermediate records nor local manuscript
counts are available, it leaves strict map counts blank.

## Recheck a downloaded dataset

Extract the complete archive to `release/CAMELS_RU_v1.0.1/`. The following command compares the grades and flags with the observations and forcing in that download. It needs a new output directory.

```bash
mkdir -p .tmp
pixi run python scripts/verify_discharge_grades.py --release release/CAMELS_RU_v1.0.1 --output .tmp/verified-grades
```

The historical workbook replay also requires the original exports and intermediate data. The optional `scripts/verify_macros.py` check compares these tables with a separate local LaTeX checkout in `paper/overleaf/`. The dataset checks work without that checkout.

## Local files when upgrading

Before updating a checkout that tracks manuscript files, back up the entire local manuscript and results directories, including any nested Git repository and uncommitted changes. A Git update can remove files tracked by the previous version. Keep working copies outside Git and restore them locally after updating. The new layout ignores both directories.
