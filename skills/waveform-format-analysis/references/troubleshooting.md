# Troubleshooting: analysis

Format: **symptom -> hypothesis -> local check -> fix / acceptance.** Every example uses the kit's invented toy
format OWSY. Numbers below are
real output for `basic.owsy` (7302 bytes). Commands are `python scripts/probe.py FILE ...`.

## Stop: encryption or access control

Stop the analysis of the file and report it on concrete evidence: an explicit flag in the file, a key, password or license check needed to open
it, or the user says so. Do not try to get round it. High entropy, a high compression ratio, packed differences or floats, and a size formula
that does not close are not such evidence: go on below.

## When the size formula does not close

Signs of packed or compressed data: the file grows by a fraction of a byte, or by a changing amount, per added point; a value you wrote is nowhere in
the file in any integer or float type; a constant signal makes the file much smaller; the bytes look random.

Work from controlled runs where the user can make them (`SKILL.md` step 3 (Experiments)), changing one known value or one count at a time.

1. **Search at every bit offset.** Fields need not start on a byte. Try your value as it is, and as value/step for likely steps, at widths 8 to 64, in both
   bit orders. Hits that repeat at a fixed distance give the width.

```python
def bit_find(data, value, width, msb_first=False):
    """Bit offsets at which `value` (an integer code) stands as a field of `width` bits."""
    order = 1 if msb_first else -1
    bits = "".join(format(b, "08b")[::order] for b in data)
    pat = format(value & (1 << width) - 1, "0%db" % width)[::order]
    return [i for i in range(len(bits) - width + 1) if bits.startswith(pat, i)]
```

2. **Streams cut into chunks.** If the first chunk decodes and later ones start with garbage, items cross the border: remove each chunk's header, join the
   payloads, then decode. A producer may cut anywhere, also inside one value.
3. **Standard codecs.** `zlib` (raw, zlib and gzip), `bz2` and `lzma` are in Python; zstd and lz4 need a package (ask before installing). Try at every
   offset, and on each chunk as well as on the joined chunks:

```python
import zlib

def zlib_streams(data):
    for off in range(len(data)):
        for wbits in (15, 31, -15):  # zlib, gzip, raw deflate
            d = zlib.decompressobj(wbits)
            try:
                out = d.decompress(data[off:])
            except zlib.error:
                continue
            if d.eof and len(out) >= 16:  # raw deflate also gives chance hits: check what comes out
                yield off, wbits, out
```

4. Still nothing: values may be stored as differences from the previous one (look at a ramp: the same code again and again), or byte-shuffled. Write it in
   `spec.md` as an open question, with the evidence, and ask the user for more runs. Do not guess.

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| A chain of links or offsets ends early, only in some files | The producer leaves its own links unset in long or many-signal files | Compare with the sizes and order of the blocks read by position | Read by position and require every link that is set to agree; say so in the draft |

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
| A count or end marker is zero or missing, or the last block is short, in a file copied during a run or from a stopped run | The file is still being written, or never was finished | Compare with a finished file of the same kind; use a real unfinished file if the user already has one (cut copies of `variants.py` show only damage by cutting) | Refuse it (CORRUPT) with a message that says unfinished; never return the written part as if it were all |
| Header says 4 294 967 295 samples in a 102-byte file (`huge_sample_count.owsy`) | Damaged count | Size formula wildly exceeds the file size | Refuse **before** allocating anything from that count |
