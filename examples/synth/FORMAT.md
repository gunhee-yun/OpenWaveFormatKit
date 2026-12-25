# OWSY - an invented example format

OWSY exists only to demonstrate the kit. It describes no real tool's format. All fields little-endian.

```
header (32 bytes)   "OWSY", u16 version = 1, u16 flags, u32 n_signals, u32 n_samples, f64 t0, f64 dt
[u32 chunk_len K]   only when flags bit 0 is set (K >= 1)
table, per signal   u16 name_len, name bytes (UTF-8; "/" separates hierarchy levels), u8 unit_len, unit bytes,
                    u8 dtype (0 = f64, 1 = f32)
data                flags bit 0 clear: for each signal in table order, its n_samples values
                    flags bit 0 set:   for each block of K samples (the last may be shorter), for each signal in
                                       table order, that block's values of the signal
```

- Time axis, shared by all signals: `x[i] = t0 + i * dt`, unit seconds.
- A stored y may be NaN (a gap). f32 values are widened to f64 without change.
- The file size must equal header (+4) + table + n_samples * (sum of signal value sizes), exactly.
- Version other than 1, unknown flag bits or an unknown dtype: unsupported. Wrong signature: not this format.
  Anything else inconsistent (cut-off data, extra bytes, empty, duplicate or non-UTF-8 names, absurd counts): corrupt.

Generate everything with `python gen_synth.py <out dir>`: `basic.owsy`, `chunked.owsy` (same values in blocks of 64),
`empty.owsy`, their expected values (`*.expected.jsonl`, computed from formulas, never by reading the files) and
`bad/` (damaged files with `expected_status.json`).
