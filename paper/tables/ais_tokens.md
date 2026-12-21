# CAMELS-RU daily workbook audit, 21 December 2026

This local revision follows the [stage-history candidate](stage_history.md). The previous candidates, source workbooks and frozen draft remain unchanged. The current station correlations and other derived tables in this directory refer to the reparsed series. Earlier audit snapshots are retained in the corresponding local candidate directories.

## Source and observations

We read every valid calendar position in 676 AIS exports for 2008–2023. There were 31,018 discharge blocks (11,329,346 days), 42,016 river-stage blocks (15,346,341 days) and 5,291 hydropower or reservoir blocks (1,932,550 days). The total of 28,608,237 cells includes empty dates and blocks outside the catchment roster. The audit checks the file manifest, a second extraction of each token and the identities of the selected stage blocks. Existing selection and datum screening remain fixed.

| Change from the previous candidate | Station-days | Gauges |
|---|---:|---:|
| Restore the discharge sign | 811 | 3 |
| Separate a discharge value from an annotation | 1 | 1 |
| Separate a stage from an annotation or condition code | 41 | 5 |
| Treat a lone dot as a gap and flag the resulting interpolation | 15 | 15 |

All 811 signed values remain observations in both discharge variables. The monthly minimum of the signed daily values matches the reported minimum in all 49 affected months at 49001 and all eight at 70085. At 10524 on 5 April 2012, the printed −1.09 m³/s is uncertain. An unsigned value fits the neighbouring sequence and the printed summary under a full-calendar divisor that treats two unreported days as zero. Neither imputation nor a sign change is justified. The ledger retains the source token. The control using the old discharge interpretation reproduces the earlier NetCDF data and provenance arrays exactly.

The field in “4.3 ю5” at 12115 on 15 August 2023 gives 4.30 m³/s. Restoring the last digit to the number instead would give 4.35. The two monthly means from printed values are 5.054516 and 5.056129 m³/s. The latter rounds to the printed 5.06. The other 17 observations at the same 112 cm stage in July–September 2023 also read 4.35 m³/s. The printed maximum is 7.88 but the highest printed daily value is 7.39. The numeric field is used consistently, with the original token supplied for sensitivity analysis.

All 41 previously inflated stages exceeded the workbook monthly maximum, and all 41 revised values are inside the reported range. The 15 dots are now flag 1. Two retain the same number after interpolation. There are 54 numerical stage changes and 56 changed stage records including provenance. The water-level file contains 15,460,650 flag-0 days, 10,060 gap fills, 153,410 replaced zeros and 3,970,812 missing cells. The 523 screened-out elevation series remain missing. The 364 catchments without a stage record have no elevation either. The 78040 exclusion remains missing and the complete 2019 block 181 supplies 5762.

## Consequences

The negative discharge flag fires in 22 assessed hydrological years. Twenty-one move to F from A (13), B (4) or C (4). One was already F. Gauge 49001 changes from B to F and 70085 from B to D. Counts across 2,065 graded gauges are A 936, B 805, C 130, D 179 and F 15. The strict definition of grade A and all other thresholds are unchanged. Regrading all 28,668 years against the packaged discharge and MSWEP precipitation reproduced every annual grade, flag list, completeness value and overall grade.

Three signature rows changed. At 49001 the mean depth falls from 1.33930 to 0.878584 mm/day and the mean of the annual 95% exceedance discharges becomes −1.82511 mm/day. Signatures based on positive runoff assumptions warrant separate scrutiny. The screened cold-region sample loses one gauge, leaving 1,116. The May–October stage screen remains at 124 weak and seven negative correlations out of 2,108. The 7,276 nested pairs include 24 revised ratios and the same 48 flags.

## Reproduction

Run from the repository root in the project environment. Each command writes to a new or explicitly staged local directory. The cross-check of manuscript macros uses the corresponding version of the repository tables. The historical companion-only Eckhardt verdict remains outside the paper analysis.

```bash
set -eu
export TMPDIR="$PWD/.tmp" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
mkdir -p "$TMPDIR"
work=$(mktemp -d "$TMPDIR/ais-repeat-XXXXXXXX")
parent=/media/dmbrmv/hdd_data/Archive/camels_ru/stage-history-20261221/CAMELS_RU_stage_history_candidate
candidate="$work/CAMELS_RU_ais_candidate"
pixi run --as-is python scripts/audit_ais_workbooks.py --ais /media/dmbrmv/ssd_2tb/Russia/AISxls --parent "$parent" --output "$work/audit" --workers 10
for mode in control signed; do
    pixi run --as-is python scripts/replay_ais_discharge.py --raw "$work/audit/q.npz" --parent "$parent" --output "$work/$mode" --mode "$mode"
done
pixi run --as-is python scripts/replay_ais_stage.py --parent "$parent" --audit "$work/audit" --discharge "$work/signed/camels_ru_discharge.nc" --output "$work/stage"
pixi run --as-is python scripts/rebuild_flow_products.py --parent "$parent" --package "$work/signed" --workers 8
pixi run --as-is python scripts/package_ais_candidate.py --parent "$parent" --audit "$work/audit" --stage "$work/stage" --discharge "$work/signed" --products "$work/signed" --output "$candidate"
pixi run --as-is python scripts/verify_discharge_grades.py --release "$candidate" --output "$work/grades" --workers 10
pixi run --as-is python scripts/signed_stage_tables.py --release-dir "$candidate" --fragments "$work/audit/stage.npz" --output "$work/tables"
pixi run --as-is python -m scripts.ais_validation_tables --release "$candidate" --output "$work/validation"
pixi run --as-is python -m scripts.ais_paper_outputs --release "$candidate" --geometry /media/dmbrmv/ssd_2tb/CAMELS_RU/geometry --output "$work/figures" --workers 12
pixi run --as-is python scripts/verify_macros.py --release-dir "$candidate"
```

The table and figure generators write to scratch. Compare the output CSVs with their namesakes under paper/tables and results/hess_quality, and the signature JSON files with paper/figure_data/hex_support. The grade and nested LaTeX generators provide the numerical rows. The manuscript retains its reviewed captions. The Budyko PDF comes from the validation output. The reliability, cold-region and four signature panels come from the figures output, with the _test suffix removed for the signature PDFs. Identical copies of the revised PDFs are kept under paper/images and paper/overleaf/images. PDF timestamps and scatter-point drawing order may vary.
