# CAMELS-RU

[![Code license: MIT](https://img.shields.io/badge/Code-MIT-blue.svg)](LICENSE)

Processing and validation code for **3,353 Russian catchments** covering 2008–2023.
[Download CAMELS-RU v1.0.1 from Zenodo](https://doi.org/10.5281/zenodo.25504706)
or read the [dataset description](https://doi.org/10.5194/essd-2026-847).

## Dataset

| Component | Coverage |
|---|---|
| Catchments | 3,353 manually inspected boundaries; 3,011 have reference areas |
| Discharge | 2,170 gauges; 2,065 graded, including 936 strict Grade A |
| Water level | 2,989 gauges |
| Primary forcing | MSWEP v2.8 precipitation, ERA5-Land temperature, GLEAM4 potential evapotranspiration |
| Attributes | 281 HydroATLAS source fields plus 7 derived fields; 3,339 catchments |
| Signatures | 16 signatures plus 3 precipitation-product variants; 1,729 rows, of which 1,716 are non-anomalous |

Grades are conditional screening diagnostics, not independent measurements of
observational accuracy. A gauge is strict Grade A only when **every assessed year**
is Grade A. The release-default configuration evaluates 16 of the 21 defined flag
types. Coverage, interpolation provenance, and application-specific checks remain
necessary regardless of grade.

## Data and metadata

Use the [v1.0.1 release](https://doi.org/10.5281/zenodo.25504706) for new analyses.
It restores signed observations, recovers omitted water levels and updates grades
and signatures. Relative stage is available at 523 stations where the vertical
reference or series selection is uncertain and elevation is withheld. The
reported signs of 811 negative discharges are preserved. Reverse flow remains
unconfirmed. See the [validation notes](validation/) for scope and checks.

- [Signature crosswalk](metadata/signature_crosswalk.json) documents definitions,
  thresholds, annual aggregation and missing-date handling.
- [Attribute metadata](metadata/hydroatlas_metadata.json) documents units and
  spatial support. Exclude the eleven invalid averages of categorical codes
  (`*_smj`) from analysis.
- [Loading example](examples/load_camels_ru.py) supports both `gauge_id` and
  `station` NetCDF dimensions and applies the attribute exclusions.

## Installation and checks

Install [pixi](https://pixi.sh), then:

```bash
git clone https://github.com/HydroInformaticsRu/camels_ru.git
cd camels_ru
pixi install
pixi run lint
for t in tests/test_*.py; do pixi run python "$t" || exit 1; done
```

The tests use synthetic inputs and retained small scientific audit tables; they do
not require executing notebooks or rebuilding the dataset. Processing scripts have
separate input requirements, documented in their command-line help and source.
Raw source products and the locally configured `data/` directory are not included.

To check a download, extract `CAMELS_RU_v1.0.1.zip` under `release/` and run
the following commands from the repository root.

```bash
(cd release/CAMELS_RU_v1.0.1 && sha256sum --check SHA256SUMS)
pixi run python examples/load_camels_ru.py release/CAMELS_RU_v1.0.1
```

## Repository structure

| Path | Contents |
|---|---|
| `src/` | Parsing, geospatial processing, forcing aggregation, grading, signatures, and plotting modules |
| `scripts/` | Processing, verification, and figure-generation entry points |
| `notebooks/` | Analysis notebooks and paired Python sources |
| `tests/` | Self-checking regression scripts used by CI |
| `examples/` | Dataset-loading example |
| `app/` | Local web application for inspecting records |
| [`metadata/`](metadata/) | Release dictionaries and historical metadata templates |
| [`validation/`](validation/) | Quality checks, audit tables and diagnostic summaries |

Raw inputs, datasets, local manuscripts and rendered figures stay outside Git.
The processing and validation workflows do not require a Git submodule.

## Citation and licensing

Dmitrii V. Abramov develops and maintains the processing software. Cite the
[software](CITATION.cff) with the revision you used. For the data, cite the full
author list and version on [Zenodo](https://doi.org/10.5281/zenodo.25504706).
The [ESSD preprint](https://doi.org/10.5194/essd-2026-847) describes version 1.0.
The [author comment](https://doi.org/10.5194/essd-2026-847-AC1) explains the
corrections in version 1.0.1.

The [MIT license](LICENSE) covers the processing software. The Zenodo deposit
uses [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Consult the
release README for source attribution and upstream terms.

The work uses observations from Roshydromet/AIS GMVO and products from MERIT Hydro,
HydroATLAS, MSWEP, ERA5-Land, and GLEAM4. Product references and processing methods
are given in the manuscript and release metadata.

Contact: Dmitrii V. Abramov — dmbrmv@icloud.com.
