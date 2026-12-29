# Format spec draft: <short name>

Status: DRAFT. Files examined: <count, sizes>. Written by: <agent/person>, date.
Authorization: <who said these files may be analyzed>.

Confidence words: **proven** (a check that could have failed passed), **likely** (fits, not yet falsified),
**guess** (no check yet).

## 1. Identity

| Item | Value | Evidence | Confidence |
|---|---|---|---|
| Extension(s) | | | |
| Magic / signature (offset, bytes) | | | |
| Version field | | | |
| Text or binary | | | |

## 2. Byte order and word sizes

| Item | Value | Evidence | Confidence |
|---|---|---|---|
| Byte order | little / big | which reading makes the size formula match | |
| Integer sizes used (counts, lengths, offsets) | | | |
| Floating point | f64 / f32 / other | decoded values finite and plausible | |

## 3. Header

| Offset | Size | Type | Meaning | Evidence | Confidence |
|---|---|---|---|---|---|

## 4. Signal table

How signals are listed (fixed records or variable), fields per signal (name, unit, type, count, data offset or
position rule). Name and hierarchy rule (separator, escaping, aliases, duplicates).

## 5. Time axis

Where x comes from (stored list, start + step, per-block), unit and scale, shared by all signals or per signal.
Evidence must include one **externally known** fact (run length, a known sample time) or say "unit unconfirmed".

## 6. Sample data

Layout (contiguous per signal, blocks, interleaved), encoding (type, scale/offset, compression), how the number of
samples per signal is known (stored, or only by walking the data: say what to walk), missing values / gaps. Which bytes are enough to list
the signals (so that a reader can open without reading samples). Packing: bit width and order, chunk headers, codec, items that cross chunks.

## 7. Size rule and damage

Formula for the file size (or end marker). What a truncated, over-long, unfinished or inconsistent file looks like and how a
reader should refuse it. Is there a checksum? Without one a changed value cannot be detected.

## 8. Open questions

- [ ] question - who can answer it - what would change in the reader

## 9. Checks run

| Check | Command or method | Result |
|---|---|---|
