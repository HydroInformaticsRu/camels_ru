# Signed stage in the CAMELS-RU manuscript

**Historical audit.** See [stage recovery and gauge-zero histories](stage_history.md) for the current manuscript and dataset candidate.

The previous manuscript used the local signed-stage QC candidate, 2008–2023. The frozen draft, the first signed candidate and the original workbooks remain unchanged. The only data edit relative to the first signed candidate is one missing stage and its corresponding elevation and quality flag. No grade, threshold, gauge zero or assessment period was changed.

## Reading at 78040

In the first sheet of `levels_xls/Donskoii_2012.xls`, D600 contains `-6000 _` for 3 March. The legend defines the underscore as a monthly minimum. The March minimum and mean summary cells are blank. The summary high of 354 cm also differs from the largest numerical daily entry (300 cm). The workbook provides no defensible replacement.

The gauge name identifies the Tsimlyansk tailwater. The preceding numerical entry is 273 cm on 8 February. The 23 intervening cells read `прмз` (frozen). Their stored values have flag 2, including 218 cm on 2 March. The next readings are 291 and 300 cm. The 6291 cm rise to 4 March exceeds the entire 546 cm span of the other 5820 flag-0 days. At the separate upper pool (4000036), `levels_GTS_xls/GTS_2012.xls` reports 390, 392 and 391 cm on 2–4 March relative to its own 28 m zero. These observations cannot supply a tailwater stage.

| Flag-0 statistic at 78040 | First signed candidate | QC candidate |
|---|---:|---:|
| March 2012 mean (cm) | 54.41 | 270.64 |
| 2012 mean (cm) | 449.78 | 468.64 |
| Full-record mean (cm) | 438.05 | 439.16 |
| Full-record median (cm) | 503 | 503 |
| Full-record sample standard deviation (cm) | 149.01 | 122.82 |

The QC candidate stores NaN for stage and elevation and flag 3 on 3 March 2012. The mask is applied after historical filling so that the value cannot be interpolated back in. Other years have reported stages on 3 March. There are no gap fills and all 23 parsed-zero replacements at 78040 remain inside the new reported range of 165–711 cm. The network minima change from −6000 cm and −52.46 m to −381 cm and −28.98 m at different gauges. All 5844 discharge entries at 78040 are missing, so its screen stays −1. The updated file has 15,431,537 flag-0 days including 545,526 negative readings at 377 gauges, 551,064 negative stages including derived values, and 3,999,944 missing cells.

The file uses one zero per station. The 78040 workbooks give 28.00 m in 2009 and 2011 instead of the stored 7.54 m, which agrees with 2012. Other discrepancies include 1409.25 vs 1407.25 m at 84165 in 2011 and 859.78 vs 920.00 m at 84348 in 2014. Resolve these against station histories before interpreting absolute elevations. A constant offset preserves rank order. These discrepancies alone cannot explain the pooled associations.

## Gauge zeros across the network

We verified checksums for all 330 river and 16 GTS workbooks. Of 47,307 source blocks at 3,222 identifiers, 44,220 belong to the network and identifier pairs in CAMELS-RU. We compared the first block per station-year, as used for daily observations. The resulting 44,122 headers cover all 2,989 water-level gauges. The other 364 rows have no stage record. Among 98 additional blocks, 35 station-years at six gauges have conflicting zeros within a year. This is separate from changes between years. Including all duplicate blocks adds just one gauge to the numerical conflict set, 84279 (290.55 and 335.96 m in 2012).

An independent read of all 196 daily grids at the 98 duplicated station-years matched the dates and magnitudes of all 35,388 nonzero numeric stages in the parser output. In 81 station-years across nine gauges (84004, 84127, 84130, 84133, 84256, 84259, 84277, 84279 and 84284), the first block contained no nonzero numeric stage, while the second contained 29,128 in total. Of these 81 station-years, 34 had differing zeros. In 16 other station-years only the first block contained nonzero stages. At 5762 in 2019 both did. No discarded observations were reinstated. Resolve station identity, vertical reference and timing before considering recovery.

We compared numeric values at the original 0.01 m precision, retaining negative and zero values. Two 2011 headers at 70627 and 70628 in `Dvinsko_Pechorskii_2011.xls` contain −99999 m. These are unusable. Counting them as real numbers would raise the total from 345 to 347. No threshold was applied to the other numerical differences.

| Comparison | Gauges | Excluding 78040 |
|---|---:|---:|
| Different numerical zeros in at least two usable annual headers | 345 of 2965 | 344 |
| Same comparison restricted to years with flag-0 data | 342 of 2964 | 341 |
| Numeric span at least 1 m | 127 | 126 |
| Numeric span at least 10 m | 55 | 54 |
| Numeric span at least 100 m | 20 | 20 |
| Different height-system labels | 1052 | 1052 |

The [station table](gauge_zero_audit.csv) identifies 344 river gauges and one reservoir or hydropower gauge (5100201) with numerical changes. At 84130, 84256 and 84277 the stored zero matches only years without flag-0 data. Across 2,407 station-years, 837,818 flag-0 days have a corresponding annual zero different from the one used for elevation. These are exposures to a metadata conflict. Neither zero is independently validated by this comparison.

Of the 1,052 gauges with label changes, 217 also have numerical changes. At 864 the set of labels is exactly `БС` and `БС 77`. Labels `усл.` or `абс.` occur at 197 gauges. The count of annual headers marked `БС 77` rises from zero in 2020 to 857 in 2021. This widespread change is consistent with revised reporting conventions. It cannot date a physical change at a particular station.

### Parser history and replay

1. In revision `4dee4f8`, the stage sanitizer allowed a minus sign. The rewrite in `5e9a4e3` retained digits and periods only. Revision `b30247e` restored leading signs specifically for stage. The zero elevation is read separately from the daily cells.
2. [level_to_csv](../../src/data_processing/ais.py) reads the numerical zero as float32 from each block and retains the first name and height per station in the workbook. It omits the next row, the height system. [ParseAisHData](../../scripts/ParseAisHData.py) enumerates files with unsorted `Path.glob`. Ordered `Pool.imap` and `build_heights_df` keep the first occurrence across files. The date-indexed stage series and station metadata then follow separate paths.
3. [package_dataset](../../scripts/package_dataset.py) reads the two collapsed height CSVs and applies a single zero throughout each record. NetCDF packaging dates to `23dd02e`. Replaying the parser with the current filesystem order matched all 2,989 stored zeros. Reversing workbook order changed 240 river and one GTS selection. Choosing the earliest raw header, including the two unusable entries, would change 69 selections. At 140 stations the selected value is less frequent than another usable value. Frequency alone cannot establish the true level.

### Check at year boundaries

There were 474 differences between usable zeros in adjacent years. At 425, both 31 December and 1 January had flag-0 stage. Of 69 such transitions with zero changes of at least 10 m, 68 had stage changes below 1 m in magnitude. At 75503 the 2008 header gives 2128.62 m, retained for the whole record, and all 14 later available headers give 128.62 m. Both daily stages at that boundary are 164 cm. Applying the new zero automatically would create a −2000 m step. At 7063 the 2015–2016 boundary has 274 cm on both days but a +1101.28 m zero difference. At 78040 four header switches of 20.46 m accompany daily stage changes of only 1–7 cm.

These checks test the implications of changing zero on 1 January. They cannot establish a change date within a year, distinguish an instrument move from a transcription error, or rule out compensating changes. Use the annual headers and station histories to verify elevations before combining years or stations. The annual audit preserves conflicts without assigning replacement zeros.

## Seven negative May–October correlations

Before masking the single reading, we compared the dated flag-0 entries of all eight gauges with the original daily grids by identifier, year, month and day. All 41,110 stages and 34,555 discharges matched the parsed source values within relative tolerance 10⁻⁶. The workbooks are from the Donskoii, Eniseyskii, Uralskii, Okskii, Kamskii and ZapadnoKaspiyskii series. None of the seven negative records changed in the sign correction.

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

The SHA-256 values for `camels_ru_water_level.nc` are `ce95b4fda87119290d5ebe2957956eafddb7a1548274484a35802329ad642fa1` (frozen) and `6f907d301f6e51c524a50ada101ae628ba95feb2869dd832c49f328a24a241fd` (first signed candidate). The QC file hash is `a1b07ac9acac8f4db86f8e3e1d324334015ca47a13e689217eaaac545e6d6535`. The discharge SHA-256 is `391037ce1ebbd174d26c97ba66df2e7ee04c209f26965c2f187d603faa463649` in both. The archived audit includes workbook hashes, station statistics and cell changes. The counts reproduced by ranking each series independently are below.

| Diagnostic | Frozen | Signed |
|---|---:|---:|
| May–October median ρ, 2106 rivers | 0.92907 | 0.93646 |
| ρ below 0.5 / below 0 / at or below −0.5 | 188 / 51 / 22 | 124 / 7 / 0 |
| June–September below 0.5, 2078 rivers | 200 | 130 |
| May–October below 0.5 on those same 2078 rivers | 186 | 123 |
| Retained fills / parsed-zero replacements | 10035 / 153563 | 10041 / 153410 |
| Reversions / affected gauges / negative reversions | 3420 / 89 / 991 | 3567 / 88 / 1162 |
| Nested ordering failures with neither endpoint otherwise flagged | 31 | 33 |

All 64 screen transitions cleared the threshold. Pairs 11412–11414 and 12010–12014 account for the two additional unflagged failures. Before the single exclusion, the 545,527 sign restorations at 378 stations and 8,233 derived changes affect 553,760 stored stages. The 167,018 pre-reversion estimates are a separate count. Discharge, signatures including low-flow metrics, annual flags, annual grades and gauge summaries are byte-identical across packages. The manuscript figures use no changed stage series or screen classes.

To reproduce the four CSV tables in a fresh directory, use the candidate and the fragments generated by `scripts/rebuild_signed_stage.py` (processing revision 42da66c). The table script checks stage, quality flags, dates, station identifiers and screen codes before writing. It carries forward the three discharge-only columns of the ice-window table. The older unsigned reversion script and the original stage-screen writer do not generate these candidate tables.

```sh
export TMPDIR="$PWD/.tmp"
base=/media/dmbrmv/hdd_data/Archive/camels_ru/signed-stage-20261221
candidate=.tmp/stage-qc-repeat/CAMELS_RU_stage_qc_candidate
pixi run --as-is python scripts/stage_qc.py --source "$base/CAMELS_RU_signed_stage_candidate" --output "$candidate"
pixi run --as-is python scripts/audit_gauge_zeros.py --ais /media/dmbrmv/ssd_2tb/Russia/AISxls --candidate "$candidate" --manifest "$base/audit/workbooks.csv" --output .tmp/stage-qc-repeat/audit
pixi run --as-is python scripts/signed_stage_tables.py --release-dir "$candidate" --fragments .tmp/signed-stage/rebuilt/fragments --output .tmp/signed-paper-repeat
if [ -f paper/overleaf/macros.tex ]; then
    pixi run --as-is python scripts/verify_macros.py --release-dir "$candidate"
fi
```

The verifier reads the checked-in tables and the current nested Overleaf manuscript. Compare the newly generated CSVs with the files here separately. The diagnostic seasonal and lag comparisons do not change the screen or the grades.
