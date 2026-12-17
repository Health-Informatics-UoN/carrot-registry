# SSSOM specification artifacts (vendored)

Pinned copies of the SSSOM specification, used by the import
(`importer/steps/full_validate_and_load_checks.py`) to validate uploaded SSSOM
files without depending on a third-party SSSOM parser. The official example
files are the import tests' positive controls
(`tests/importer/test_registry_import_validate.py`).

- Source: https://github.com/mapping-commons/sssom
- Release tag: `v1.0.0` (commit `658de421c21a686f1213ff41879c9245ac0b4925`)
- Licence: BSD 3-Clause, see `LICENSE`

| File | Source path in that repo |
| --- | --- |
| `sssom_schema.schema.json` | `project/jsonschema/sssom_schema.schema.json` |
| `sssom_schema.yaml` | `src/sssom_schema/schema/sssom_schema.yaml` (LinkML source of truth) |
| `examples/*.sssom.tsv` | `examples/embedded/` (official example files, used as positive controls) |
| `examples/schema/extension-slots.sssom.tsv` | `examples/schema/` (official example of extension slots) |
| `examples/schema/literals.sssom.tsv` | `examples/schema/` (official example of literal mappings) |
