# Troubleshooting: building and comparing

Format: **symptom -> hypothesis -> local check -> fix / acceptance.** Examples use the kit's invented toy format
OWSY. Scripts: `scripts/compare.py` (here) and whatever dump command your reader offers.

## Comparing

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| `compare.py` says the file looks like UTF-16 (exit 2) | The output was made with `>` in Windows PowerShell 5.1, which writes UTF-16 | Look for the message that names UTF-16 | Write the output with `dump.py ... --out actual.jsonl` instead of a redirect |
| `compare.py` with a CSV lists a column as `not compared`, the layout is unclear, the whole run is exit 2 (no column compared) or a name is ambiguous | A header is not exactly a signal's name (`v(out)`, `out [mV]`), the CSV x values are not the reader's sample times (another time grid, or ns for s), or its columns could be read two ways | Read the list of names it prints | Pass `--map "CSV NAME=#index"` (signals with the same name are told apart by index; one `--map` per column) or `--layout shared` / `--layout pairs` (a column that merely looks like time does not decide it); for a CSV in ns or mV pass `--x-scale 1e-9` / `--y-scale 0.001`; a CSV on its own time grid is not compared: export on the reader's points or compare JSONL to JSONL; a time column printed with too few digits for the sample spacing (`%g`, whole numbers of ns) is not compared either: export the time column with more digits; do not widen the tolerance to hide it |
| The values match in short runs, but time is off by a tiny constant ratio in a long run | The time unit, scale or integer decoding is slightly wrong: invisible in a few microseconds, in a 6-digit export, and when files are only compared with other files read by the same reader | Export the last time point of a run of 1 ms or more from the original tool with 15 or more digits; read `largest time allowance` in the result (a point is explained anywhere inside that window, so a tiny error hides inside a wide one); look at (reader x - expected x) / expected x at several times | A ratio that stays the same is a scale or unit error: fix the decoding, then confirm against a second source or another file format of the same run |
| `compare.py` says `sha256 differs (sample 5: expected ... got ...)` | A value is decoded wrongly from that sample on or only there | The named sample is the **first** difference: look at the bytes of that sample (`probe --offset`) and at its neighbours | Fix the decode and re-run. If you think the expectation is wrong, see "After a check" in `SKILL.md`. Never loosen the comparison to make it pass |
| Only samples after a position differ (here 64, 128, 192) | A read range crosses a block boundary and the reader restarts at the wrong offset | Dump with a tiny read size and a huge one (`--chunk 1` vs `--chunk 65536`); the outputs must be identical | The split bug is fixed when the hashes are identical for every split. This does not check the values |
| Everything matches except one hash and the data lines look equal | NaN or `-0.0`: NaN gaps hash as one canonical NaN; `-0.0` and `0.0` are different values | Look for `"nan"` and `-0.0` in both data lists | Keep the sign of zero and the gaps exactly as stored |
| float32 signal differs in the 8th digit | The expected values were computed in double and never rounded to float32 | The file holds the float32 value; the expectation must be that value widened to double | In the generator, round the formula value to float32 and write that same rounded value to the file and to the expected file |
| Expected file produced by running your own parser | The comparison is L1, not L2 | Check where `expected.jsonl` came from | Regenerate it from a generator or a user-supplied reference, or call the result L1 |

## Hierarchy, duplicates, aliases

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| `name` expected `["top","core.0","vout"]`, got `["top","core","0","vout"]` | The reader split on the dot of a component, or escaped it twice | Print the raw name and the list side by side | Split only on the format's real separator; escape only when a flat string is required (OWV: spec 2.4) |
| Two table entries have one name | Duplicate names in a damaged file (`duplicate_names.owsy`) | Count distinct names against the signal count | Refuse with CORRUPT, or document how duplicates are told apart; never suffix silently |
| Two names, identical data | Alias | Equal `sha256` for two signals | Expose both as separate signals; do not merge |

## Per-signal time axes and block chains

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Signals have different sample counts or x values | Each signal carries its own time stamps (no shared axis) | Compare the first and last x of two signals in the dump | Report per-signal x as stored; the shared axis name/unit is still one pair |
| A damaged file passes although x goes backwards at a block boundary | Monotonic x is checked only inside a block | Build a variant that lowers one block's start time | Check `x[i] <= x[i+1]` across block starts, at open if cheap, otherwise when the block is read (then fail with CORRUPT, never return it) |

## Incomplete or truncated files

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Reader returns fewer samples without an error | Truncation not detected at open | Run the damaged copies of the file (step 8 of `SKILL.md`): each must give an error line | Check `size >= offset + count*size_of_type` with overflow-safe arithmetic at open. Acceptance: every damaged file refused (CORRUPT/UNSUPPORTED/NOT_OURS), none crashes |
| Reader allocates gigabytes for a tiny file | A count from the header is trusted | `huge_sample_count.owsy` (102 bytes, 4 294 967 295 samples) | Validate counts against the file size **before** allocating |
| File shrinks after open | The file was truncated or replaced while open | Not reproducible from the file alone | A read past the end must return an error, not stale or zero data |

## Lazy metadata vs sample data on demand

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Opening a 2 GB file takes minutes | `open` reads the samples | Time `open` on a big file with the signal count only | Open reads header and table only; samples are read per range. Acceptance: open time independent of the sample count |
| The viewer asks for 1 sample at a time | Reads are tiny | Count read calls in the dump with `--chunk 1` | Correctness must not depend on the split; speed comes from larger chunks (<= 65 536 in OWV) |

## Memory and large files

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Memory grows with file size | The reader loads the file or all samples | Watch the process memory while dumping a generated 100 MB file | Stream: read a bounded chunk, decode, hash, drop. Memory proportional to the chunk |
| Hash of a huge signal needs all samples in memory | The comparison script buffers everything | Use `--no-data` (hash only; the hash is computed chunk by chunk) | Print `data` only for small signals |
| Reader crashes on a >4 GiB file | 32-bit offsets or `int` sizes | Use 64-bit file offsets (`fseeko`/`_fseeki64`) and `uint64_t` sizes everywhere | Acceptance: a generated sparse test file larger than 4 GiB opens and reads its last sample |
