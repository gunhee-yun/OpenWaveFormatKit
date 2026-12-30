# Copies from OpenWaveViewer (OWV)

Plugin interface version: 1.1 (`OWV_ABI_VERSION` 1).

| File | SHA-256 |
|---|---|
| `owv_plugin.h` | `790444046fd4a853806aa2d29091da6c05e47598c6b3d93b3b09db734fb7022d` |
| `owv_time.h` | `0be2fb0fa565cad75d177104f1bafdb2dd2bc8e65e489496635a729ad52292eb` |
| `reader-spec.md` | `05cd45b285de4e7d03417c7d893ddeab34533da4e13965b998ddbf152ee0f18a` |

Origin in the OWV source: the files of the same names, the two headers in its native include folder and the specification in its docs folder. Checked on 2026-12-30 against OWV
commit `3c9311f4`: the two headers are byte for byte the same (last changed in `aef4c6bd` and `5ddb2be2`). `reader-spec.md` here is an edited copy
(references to OWV's other documents differ) and matches no revision of that file, so no origin commit is recorded for it.

To update: copy the three files from a newer OWV, replace the hashes above, rebuild `assets/reader_template.c` and
run the kit's setup check.
