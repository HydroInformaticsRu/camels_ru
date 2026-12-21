# Signed stage in the CAMELS-RU manuscript

The manuscript uses the local signed-stage candidate dated 21 December 2026. The frozen draft remains unchanged. This check covers 2008–2023. No grade, threshold, assessment period or individual source entry was changed during the investigation.

## Reading at 78040

In the first sheet of `levels_xls/Donskoii_2012.xls`, D600 contains `-6000 _` for 3 March. The legend defines the underscore as a monthly minimum. The March minimum and mean summary cells are blank. The summary high of 354 cm also differs from the largest numerical daily entry (300 cm). The workbook provides no defensible replacement.

The gauge name identifies the Tsimlyansk tailwater. The preceding numerical entry is 273 cm on 8 February. The 23 intervening cells read `прмз` (frozen). Their stored values have flag 2, including 218 cm on 2 March. The next readings are 291 and 300 cm. The 6291 cm rise to 4 March exceeds the entire 546 cm span of the other 5820 flag-0 days. At the separate upper pool (4000036), `levels_GTS_xls/GTS_2012.xls` reports 390, 392 and 391 cm on 2–4 March relative to its own 28 m zero. These observations cannot supply a tailwater stage.

| Flag-0 statistic at 78040 | Stored | Sensitivity omitting 3 March only |
|---|---:|---:|
| March 2012 mean (cm) | 54.41 | 270.64 |
| 2012 mean (cm) | 449.78 | 468.64 |
| Full-record mean (cm) | 438.05 | 439.16 |
| Full-record median (cm) | 503 | 503 |
| Full-record sample standard deviation (cm) | 149.01 | 122.82 |

The reading sets the network minima of −6000 cm and −52.46 m. Without that cell they are −381 cm and −28.98 m, at different stations. No other stored stage changed at 78040. All 5844 discharge entries are missing, so the screen is −1. A flag of 0 on the reading identifies its processing history, with no assurance of accuracy.

The file uses one zero per station. The 78040 workbooks give 28.00 m in 2009 and 2011 instead of the stored 7.54 m, which agrees with 2012. Other discrepancies include 1409.25 vs 1407.25 m at 84165 in 2011 and 859.78 vs 920.00 m at 84348 in 2014. Resolve these against station histories before interpreting absolute elevations. A constant offset preserves rank order. These discrepancies alone cannot explain the pooled associations.

## Seven negative May–October correlations

We compared the dated flag-0 entries of all eight gauges with the original daily grids by identifier, year, month and day. All 41,110 stages and 34,555 discharges matched the parsed source values within relative tolerance 10⁻⁶. The workbooks are from the Donskoii, Eniseyskii, Uralskii, Okskii, Kamskii and ZapadnoKaspiyskii series. None of the seven negative records changed in the sign correction.

| Gauge and river | Pairs | May–Oct ρ | Jun–Sep ρ | All months ρ | Positive seasons | Median seasonal ρ | Daily change ρ |
|---|---:|---:|---:|---:|---:|---:|---:|
| 9204 Minusinka | 2943 | −0.033 | −0.082 | −0.155 | 16/16 | 0.575 | 0.897 |
| 19016 Bolshoy Uzen | 2911 | −0.034 | −0.040 | 0.242 | 10/16 | 0.042 | 0.229 |
| 75337 Zusha | 2576 | −0.233 | −0.289 | 0.186 | 5/14 | −0.190 | 0.695 |
| 75547 Kishma | 2760 | −0.033 | 0.134 | 0.007 | 3/15 | −0.353 | 0.442 |
| 76492 Bir | 2392 | −0.126 | −0.175 | 0.207 | 4/13 | −0.255 | 0.699 |
| 84165 Gizeldon | 2576 | −0.161 | −0.373 | 0.071 | 14/14 | 0.852 | 0.851 |
| 84348 Usukhchay | 983 | −0.068 | 0.083 | 0.019 | 6/6 | 0.990 | 0.942 |

The main screen requires 365 non-missing pairs with flag 0 for both variables and variation in each series. The [annual diagnostics](negative_stage_correlations_by_year.csv) use all available May–October pairs separately by calendar year (63–184 days), including a partial 2021 at 84348. Each season contributes once to the median. Daily changes use adjacent calendar days with valid pairs on both days in that window. Shifting discharge by each integer lag from −30 through +30 days and matching on dates valid in both paired series never gave ρ above 0.150. This provides little support for a simple fixed date shift. The upstream regulation proxy is zero for all seven, which cannot exclude local controls.

At 9204, 84165 and 84348 the pooled sign reverses the sign in every available season. At 84348 the 2013–2015 and 2021–2023 stage ranges are disjoint, even comparing years with identical recorded zeros. At 19016 seasonal signs vary. At 75337, 75547 and 76492 most seasons have negative correlations despite positive correlations between daily changes. For example, at 75547 the pooled monthly median stage rises from 175 cm in May to 221 cm in August while median discharge falls from 2.85 to 2.26 m³/s. The screen alone cannot identify backwater, rating changes or a recording error. The seven flags remain in place.

## Reproduction and checks

The SHA-256 values for `camels_ru_water_level.nc` are `ce95b4fda87119290d5ebe2957956eafddb7a1548274484a35802329ad642fa1` (frozen) and `6f907d301f6e51c524a50ada101ae628ba95feb2869dd832c49f328a24a241fd` (candidate). The discharge SHA-256 is `391037ce1ebbd174d26c97ba66df2e7ee04c209f26965c2f187d603faa463649` in both. The archived audit includes workbook hashes, station statistics and cell changes. The counts reproduced by ranking each series independently are below.

| Diagnostic | Frozen | Signed |
|---|---:|---:|
| May–October median ρ, 2106 rivers | 0.92907 | 0.93646 |
| ρ below 0.5 / below 0 / at or below −0.5 | 188 / 51 / 22 | 124 / 7 / 0 |
| June–September below 0.5, 2078 rivers | 200 | 130 |
| May–October below 0.5 on those same 2078 rivers | 186 | 123 |
| Retained fills / parsed-zero replacements | 10035 / 153563 | 10041 / 153410 |
| Reversions / affected gauges / negative reversions | 3420 / 89 / 991 | 3567 / 88 / 1162 |
| Nested ordering failures with neither endpoint otherwise flagged | 31 | 33 |

All 64 screen transitions cleared the threshold. Pairs 11412–11414 and 12010–12014 account for the two additional unflagged failures. The 545,527 sign restorations at 378 stations and 8,233 derived changes affect 553,760 stored stages. The 167,018 pre-reversion estimates are a separate count. Discharge, signatures including low-flow metrics, annual flags, annual grades and gauge summaries are byte-identical across packages. The manuscript figures use no changed stage series or screen classes.

To reproduce the four CSV tables in a fresh directory, use the candidate and the fragments generated by `scripts/rebuild_signed_stage.py` (processing revision 42da66c). The table script checks stage, quality flags, dates, station identifiers and screen codes before writing. It carries forward the three discharge-only columns of the ice-window table. The older unsigned reversion script and the original stage-screen writer do not generate these candidate tables.

```sh
export TMPDIR="$PWD/.tmp"
candidate=/media/dmbrmv/hdd_data/Archive/camels_ru/signed-stage-20261221/CAMELS_RU_signed_stage_candidate
pixi run --as-is python scripts/signed_stage_tables.py --release-dir "$candidate" --fragments .tmp/signed-stage/rebuilt/fragments --output .tmp/signed-paper-repeat
pixi run --as-is python scripts/verify_macros.py --release-dir "$candidate"
```

The verifier reads the checked-in tables and the current nested Overleaf manuscript. Compare the newly generated CSVs with the files here separately. The diagnostic seasonal and lag comparisons do not change the screen or the grades.
