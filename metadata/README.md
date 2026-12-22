# Release metadata

The dictionaries in this directory match [CAMELS-RU v1.0.1](https://doi.org/10.5281/zenodo.25504706) byte for byte.

- [HydroATLAS attributes](hydroatlas_metadata.json) gives the units, spatial support and recommended use of each field.
- [Hydrological signatures](signature_crosswalk.json) gives the formulas, filtering rules, temporal aggregation and comparisons with other datasets.

The [amendment directory](amendment/) holds the historical inputs to the metadata-only packaging workflow and its [validation record](amendment/VALIDATION.md). The internal 1.1 labels predate public release. Keep those templates separate from the published dictionaries. New amendment records use code provenance schema 2. The verifier also accepts the original two-repository provenance.

For exact historical v1.0 verification, use the [original preparation scripts at revision 76ce7e2](https://github.com/HydroInformaticsRu/camels_ru/tree/76ce7e257f9d374af7a69dd8e60158e1f669bcb2/paper/submission) in that checkout. The archived manifests depend on the script contents and original paths.
