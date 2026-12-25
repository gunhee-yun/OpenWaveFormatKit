# Troubleshooting: analysis

Format: **symptom -> hypothesis -> local check -> fix / acceptance.** Every example uses the kit's invented toy
format OWSY. Numbers below are
real output for `basic.owsy` (7302 bytes). Commands are `python scripts/probe.py FILE ...`.

## Endianness and word size

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| A count field reads huge (200 samples show as 3 355 443 200), or a double is `-1.77e-203` | Opposite byte order | `probe FILE --hex 32`: bytes at offset 12 are `c8 00 00 00`. Little-endian = 200, big-endian = 3 355 443 200. The 8 bytes at offset 24, `95 d6 26 e8 0b 2e 11 3e`, are 1e-9 little-endian and -1.77e-203 big-endian | Choose the order for which the **size formula equals the file size to the byte** and decoded doubles are finite and plausible. Write both in the draft |
| Name length looks like `07 00` before `top/vin` but a 1-byte reading gives 7 then a stray NUL | Length field is 2 bytes, not 1 | Strings view: the name text starts 2 bytes after the length byte pair | Accept when every name in the table ends exactly where the next length field starts |
| Later signals decode as garbage, or the size formula is off by 4 bytes per sample | 32-bit floats read as 64-bit (or the reverse) | `iload` in `basic.owsy` is f32 (type byte `01` after its unit): rows are 4 bytes, not 8. The size formula only closes with the right mix | Accept when the size formula closes **and** a value you know is reproduced |

## Time and unit scaling

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Time axis spans 2e-7 but the user expects 200 ns... or 200 s | The stored step is in seconds, or in some other unit; the number alone cannot say | Decode `dt` = 1e-9 and `n` = 200: span = (n-1)*dt = 1.99e-7. Ask the user for a **known** duration or known event time | Accept only when the span (or one known point) matches a fact given by the user. Otherwise write "unit unconfirmed" in section 5 of the draft and do not guess |
| x values drift slowly from the expected ones | x built by repeated addition (`x += dt`) instead of `t0 + i*dt`, or an integer tick scaled once vs per step | Compute x[199] both ways with dt = 1e-9: `t0 + 199*dt` = `1.9900000000000002e-07`, 199 repeated additions = `1.9899999999999947e-07` | Take the formula the file defines; when it does not say, expect `t0 + i*dt` and record it. In a generator that writes expected values, compute x the same way the format defines it, in the generator's own code. Never take expected values from the reader under test |
| A time axis is fine but one signal is scaled wrongly | Per-signal scale/offset or unit prefix (mV vs V) | Compare that signal's decoded range with a value the user knows | Accept with one known value per scaled signal |

## Multi-block or multi-section records

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| First N samples are right, then garbage or a jump (here at sample 64) | Data is stored in blocks, not contiguously | `chunked.owsy` has the same signals as `basic.owsy` but is 4 bytes longer and bytes 6-7 (flags) are `01 00` instead of `00 00`; a `40 00 00 00` (64) sits right after the 32-byte header. `probe` period hints change too (`basic.owsy`: 88, 176, 200; `chunked.owsy`: 88, 56, 8) | Write the block layout as a formula ("block b of K samples: for each signal, its samples of that block") and check it predicts the file size and the sample at each block boundary (samples 63/64 and the short last block 192..199) |
| Counts do not add up: sum of signal sizes is smaller than the file | Extra sections (index, directory, footer) between or after the data | `probe --offset <size-256> --hex 256` to see the tail; look for repeated structures | Accept when every byte of the file is assigned to a field or an explained padding |
| Two files of the same format differ in layout | A flag or version selects the layout | Diff the headers of two files byte by byte (`probe --hex 64` on both) | One row per flag value in the draft; the reader should refuse flag values it never saw (UNSUPPORTED) instead of guessing |

## Hierarchy and alias identity

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| A name with a dot splits into two tree levels (`top/core.0/vout` shown as core / 0) | The format's separator is `/`; the dot belongs to the name | Strings view: `top/core.0/vout` stored with `/` between levels | Keep the components as stored. In the canonical output the name is the list `["top","core.0","vout"]` |
| Two signals have the same name | Duplicate (a damaged file), or the format uses the name only as a label | `duplicate_names.owsy` has two entries `top/vin` | A reader must not invent suffixes silently: refuse (CORRUPT) or, if the format allows duplicates, report both and say how they are told apart. Accept when the draft states which |
| The same data shows under two names | Alias: several names point at one stored signal | Decode both and compare the sha256 of their canonical streams: equal hashes, different names | Keep **each name as its own signal** with identical data; never merge or rename. Record "alias" in the draft with the evidence |

## Incomplete or truncated files

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Size formula predicts 7302 bytes, file has 7202 (`truncated_data.owsy`) | File cut off during copy or write | `probe` shows size; compare with the formula. The last signal's data ends early | A reader must refuse (CORRUPT) and never return partial data as if complete. Accept when every file in the damaged set is refused and none crashes |
| File is 8 bytes longer than the formula (`trailing_bytes.owsy`) | Trailing data, or a wrong formula | `probe --offset 7302 --hex 16` | Decide: unknown trailing bytes are an error for a strict reader. Record the decision |
| Header says 4 294 967 295 samples in a 102-byte file (`huge_sample_count.owsy`) | Damaged count | Size formula wildly exceeds the file size | Refuse **before** allocating anything from that count |

## Lazy metadata vs data on demand

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Looking at the header is quick, looking at values needs the whole file | The signal list is at the start, the samples are far away | `probe --offset N` at the data start; the list is complete within the first bytes | Note in the draft: "metadata = first K bytes, samples at offset f(signal)". The builder uses this to open lazily |
