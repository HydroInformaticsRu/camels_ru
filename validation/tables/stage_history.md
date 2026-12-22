# CAMELS-RU stage recovery and gauge-zero histories

The local stage-history candidate supersedes the [earlier signed-stage QC candidate](signed_stage.md) for the manuscript. Only the water-level data, the associated stage diagnostics and package documentation changed. The previous candidates and frozen package are unchanged.

## Recovery

Re-reading 330 river and 16 reservoir/hydropower workbooks yielded 47,307 annual blocks. The 2,989 water-level stations account for 44,220 blocks and 44,122 unique station-years. We compared the block identities, numerical zeros and system labels to the independently extracted source headers. Both grids in each of 98 repeated station-years were read again by calendar position, including leap days, with an independent numeric parser. Every retained nonzero entry matched the date and value in the final NetCDF at float32 precision.

Of those pairs, 16 contained nonzero stages only in the first block and 81 only in the second. The other pair had two populated records. Each selected block keeps its own name, year, gauge zero and height-system label. The parser stops on unreviewed competing blocks. It retains signed stage, including readings below gauge zero. The rejected −6000 cm entry at 78040 on 3 March 2012 remains missing after filling.

| ID | River and locality | Recovered years | Recovered days | Added fills | Elevations |
|---|---|---:|---:|---:|---|
| 84004 | Amta-Burgusta, Ketchenery | 8 | 2,923 | 0 | retained |
| 84127 | Terek, Vinogradnoye | 10 | 3,653 | 0 | retained |
| 84130 | Gekhi, Gekhi | 3 | 903 | 0 | withheld |
| 84133 | Terek, Grebenskaya | 10 | 3,653 | 0 | withheld |
| 84256 | Sunzha, Grozny | 10 | 3,653 | 0 | withheld |
| 84259 | Sunzha, Braguny | 10 | 3,653 | 0 | withheld |
| 84277 | Argun, Shatoy | 10 | 3,622 | 0 | withheld |
| 84279 | Argun, Duba-Yurt | 10 | 3,471 | 0 | withheld |
| 84284 | Belka, Gudermes | 10 | 3,597 | 4 | retained |
| **Total** | | **81** | **29,128** | **4** | |

The selected localities match the gauge identifiers and names in the project station layer. The separate hydropost catalog uses different locality names at 84004 and 84277. At both, the populated workbook names match the project gauge layer and single-block years. At 84130 the empty Khangish-Yurt block gives 20.78 m. The populated Gekhi block gives 217.81 m and matches the station catalog, gauge layer and 2013 record. Identity evidence supports ingesting the relative readings. Station history and vertical reference remain separate questions.

At 5762 in 2019, both grids report 147 m. The complete 365-day block agrees with the adjacent records at the year boundaries (401 to 401 cm and 397 to 396 cm). The alternate 41-day series conflicts on every overlapping day, including 514 versus −25.7 cm on 20 September. We kept the complete record and documented every disputed date in `camels_ru_stage_conflicts.csv`. The provider's intended values remain unresolved. No alternate value was blended into the main series.

## Zero histories and elevation

The audit file `zero_history_345.csv` includes the 345 original gauges in each year from 2008 through 2023. Of 5,520 station-years, 5,202 have a selected header and 318 have no header. Gaps remain explicit. Annual reported values are source evidence, with separate columns for competing zeros, the earlier stored zero, the inventory height, observed counts, median relative stage and changes across year boundaries. The hypothetical step using annual zeros is diagnostic only. It is never applied to the data.

The original 345 gauges include 342 whose selected zeros still vary across years. At 84130, 84256 and 84277 the apparent changes disappear after selection. Gauge 84279 joins the selected set because the recovered 2012 block gives 335.96 m versus 290.55 m in 2013, despite 90 cm stage on both sides of the boundary. This yields 343 gauges with differing selected zeros and 346 when all blocks are considered. No change in a workbook header alone establishes a physical shift.

We withheld both the zero and the calculated elevation at **523 stations** for all years. The following counts are mutually exclusive in the stated order.

- 346 with multiple numerical zeros among all blocks, including the original 345.
- 170 more with unclear or local height systems. This includes 70627 and 70628 with unusable −99999 m entries, recorded as missing in the new history. We accepted generic Baltic and explicitly 1977 Baltic labels where numeric values agreed.
- Six additional inventory discrepancies at 1103, 9358, 70057, 78471, 83026 and 84259. For example, 84259 has 29.49 m in the source versus 38.20 m in the gauge layer. The inventory is a consistency check only. No value was substituted.
- Gauge 5762 with competing stages.

The 2,466 remaining stations have 12,891,412 calculated elevations. Agreement is assessed at centimetre precision where an inventory height is available. It cannot certify absolute elevation accuracy. The relative-stage quality flag continues to describe stage, independently of elevation availability. A total of 2,732,708 non-missing relative stages have no elevation.

## Recomputed checks

The updated file has 15,460,665 flag-0 days, 10,045 gap fills, 153,410 parsed-zero replacements and 3,970,812 missing cells. All 29,132 additions came from previously missing days. The four gap fills at 84284 cover 10–13 February 2020. The historical release interpolation and range rules were held fixed. No previously non-missing stage or quality classification changed.

On 2,108 assessed gauges the median May–October Spearman correlation is 0.9364502. The 124 weak and seven negative records are unchanged. The two newly eligible gauges, 84256 and 84279, each have 368 paired days, with correlations 0.88213 and 0.70572. At 84004 the correlation rose from 0.17524 to 0.26204 and remains weak. The [station correlations](stage_discharge.csv) use the same threshold and 365-day minimum as before. No duplicate station identifiers within an annual workbook were found in the 330 discharge exports. Recomputing grade evidence reproduced all 28,668 assessed years and 2,065 overall grades.

## Reproduction

Use fresh output directories. The build verifies the pinned prior candidate, annual source inventory and station layer. It regenerates all stage arrays from the workbooks and checks the original observations, selected duplicate cells and output arrays. The companion CSV files inside the ZIP include all in-scope blocks, station-level screening and daily conflict evidence. The separate audit directory adds the original 345-gauge panel, all restored readings and the impact by station.

```sh
export TMPDIR="$PWD/.tmp"
parent=/media/dmbrmv/hdd_data/Archive/camels_ru/stage-qc-20261221
out=.tmp/history-repeat
candidate="$out/CAMELS_RU_stage_history_candidate"
pixi run --as-is python scripts/rebuild_stage_history.py --ais /media/dmbrmv/ssd_2tb/Russia/AISxls --parent "$parent" --inventory /media/dmbrmv/ssd_2tb/CAMELS_RU/geometry/camels_gauges.gpkg --output "$out" --workers 8
pixi run --as-is python scripts/signed_stage_tables.py --release-dir "$candidate" --fragments "$out/fragments" --output "$out/tables"
pixi run --as-is python scripts/verify_discharge_grades.py --release "$candidate" --output "$out/grades" --workers 8
if [ -f paper/overleaf/macros.tex ]; then
    pixi run --as-is python scripts/verify_macros.py --release-dir "$candidate"
fi
```

The manuscript verifier reads the checked-in diagnostic tables. Compare the four regenerated tables to their namesakes in this directory. The old first-block replay remains available for reproduction of the earlier signed candidate only.
