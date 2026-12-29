# Canonical JSONL (OWFK form)

One JSON object per line, UTF-8, `\n` line ends. This is the form `compare.py` reads. A reader (any language) only
has to print it; it is deliberately small.

```
{"type":"file","axis":{"name":"time","unit":"s"},"signals":4}
{"type":"signal","i":0,"name":["top","vin"],"kind":"analog","width":1,"unit":"V","interp":"linear","time":"double","ts":null,"samples":200,"sha256":"<64 hex>","data":[[0.0,1.8],[1e-09,1.656],...]}
{"type":"error","code":"CORRUPT","message":"file is truncated"}
{"type":"unsupported","i":3,"reason":"digital signal"}
```

| Field | Meaning |
|---|---|
| `axis` | name and unit of the shared x axis (either may be `""`) |
| `i` | signal index, 0-based, stable order |
| `name` | **list of hierarchy components** (no escaping); a flat name is a one-element list |
| `shortened` | only as `true`: the reader has no `owv_signal_name`, so `name` is `P~index`, a beginning of the real name and the index, not the name itself. Such a signal is never compared completely (`PARTIAL_MATCH` at best) and no CSV header finds it by itself |
| `kind` / `width` | `analog` / 1 and nothing else (this kit compares analog signals; an expected file may list other kinds as `unsupported`. `dump.py` stops with an `error` line when the reader reports a digital signal) |
| `unit` | text, may be empty |
| `interp` / `time` / `ts` | `interp` is `linear` or `step`; `time` is `double`; `ts` is `null`. Any other value is refused |
| `samples` | number of points |
| `sha256` | hash of the canonical stream below |
| `data` | optional `[[x,y],...]`; a non-finite y is the string `"nan"`, `"inf"` or `"-inf"`. Only for small signals; it makes the first differing sample visible |
| `error` | the reader refused the file; `code` is one of `NOT_OURS CORRUPT IO UNSUPPORTED LIMIT BUFFER ARG INTERNAL` |

## The hash

SHA-256 over the samples in order; for each sample, 16 bytes: `x` as IEEE-754 binary64 little-endian, then `y` as
binary64 little-endian. Rules that make equal data hash equal:

- every NaN y is hashed as the bytes of `0x7FF8000000000000`;
- `-0.0` and `+0.0` are different (different bits);
- an empty signal is the SHA-256 of zero bytes (`e3b0c442...b855`).

Python reference: `h.update(struct.pack("<dd", x, y if y == y else NAN))` with
`NAN = struct.unpack("<d", struct.pack("<Q", 0x7FF8000000000000))[0]`.

## Expected files

An expected file has the same shape. Produce it from formulas (a generator that writes the file and the values without calling the reader) or from a
known export of the original tool, **never** by running the reader under test, a copy of it, or anything computed from its output. Such a file is not an
expectation: a comparison against it is L1 at best (`waveform-reader-builder`). Say where each expected file came from.

## Expected values from a CSV export

`compare.py export.csv actual.jsonl` (any argument ending in `.csv` or `.tsv`, or `--csv`) compares the reader's output with a CSV export
from the original tool; no conversion is needed. It accepts:

- one header row; comma, semicolon or tab; UTF-8 with or without BOM; LF or CRLF; quoted names;
- a shared x column (`time, a, b, ...`) or x,y pairs side by side (shorter pairs end in blank cells); if the layout is
  not clear it stops and asks for `--layout shared` or `--layout pairs` instead of guessing;
- no unit is read: the CSV is taken to be in the reader's unit. If it is not, `--x-scale F` and `--y-scale F` (default 1) multiply the CSV x and values by F
  (`--x-scale 1e-9` for ns against a reader in s, `--y-scale 0.001` for mV against V). Nothing is converted without them.

A column is matched to a reader signal only when its whole header is exactly the signal's full name (`a.b.c`) or slash name (`a/b/c`); case and spaces count, and nothing is read out of a header
(`v(out)`, `out [mV]` and `out X` are not `out`). One ending is looked past: a header `name (unit)` that is no signal's whole name is matched to
`name` when the unit is exactly the reader's unit of that one signal; a `note:` line says so. If two signals are called `name`, the run is exit 2. `--map "CSV HEADER=signal name"` or `--map "CSV HEADER=#index"` names the signal of one column (one `--map` per column).
A column that fits no signal or more than one (text and blank columns included), a column of a signal without samples, an extra column and a column whose x values are not the reader's sample times are left out of the comparison and listed as
`not compared: ...`; they are never a difference, and if no column is compared at all the run is exit 2 (`--signals a,b` names the columns to check). Two columns for one signal are both compared. A file that
could be one shared x column or an x,y pair per signal is read as pairs only when every second column is named like the first x column
(or `<name> X` next to `<name> Y`), as shared when no column in an x position looks like time; anything else stops the run and asks for
`--layout shared|pairs`.

**The CSV check finds contradictions and nothing else.** It is a quick way to catch a wrong reader against numbers from the original tool. A CSV point is *explained* when the
reader's samples can produce it; the result is `DIFFERENT` (exit 1) when some point is not explained, and `CONSISTENT` (exit 3) when every point is. `CONSISTENT` is not a proof: a CSV
holds only some points of a signal, with rounded digits, so a wrong reader can be consistent too. For a full check, dump the reference with a different reader that the user trusts (not this reader or an earlier build of it) and compare JSONL to JSONL.

* The window of a CSV point is the CSV x plus or minus `half of the last digit printed in that x cell + --time-tol` (plus a few units of the last place of the larger of that x and the median reader x).
  No reader sample in it: the CSV x is no reader sample time (another time grid, a sample the reader lost or moved, a unit that is not the reader's). The tool cannot tell which, so the column is
  `not compared` (exit 2 when no other column is compared) and the sentence says to export the CSV on the reader's own sample times or to compare JSONL to JSONL; it is never a difference.
* A row is compared only when its window is at most a quarter of the reader's sample spacing there (the smaller interval next to the nearest sample; one constant, `QUARTER` in `compare.py`).
  A time printed with too few digits (`%g`, a whole number of ns on a 1 ns grid, `--time-tol` as wide as the spacing) cannot say which sample it is, so such a row is not compared and the result counts it
  (`N CSV rows not compared`); when no row of any column can be compared the run is exit 2 and says to export the time column with more digits. `%g` is fine when the time prints a digit or more below the spacing
  (`1.23456e-09` on a 1.2 ns grid) and not when the time needs all its digits (`1e-09`, `2e-09`, ... on a 1 ns grid).
* The value is explained when the reader takes it anywhere inside the window, within the allowance: at a sample (samples at one x, a jump stored as two samples, all count), on the line between
  two neighbouring samples (linear), or as the held value (step; the value held just before the first sample of the window counts too, because an edge may be written as two rows).
  Rounding, a thinned CSV, close samples, `%g` digits and a CSV row that appears twice therefore do not make a reader that is right `DIFFERENT`.
* The allowance of a value is `half of the last digit printed in that y cell + --abs-tol + --rel-tol * |value|`; `--rel-tol` is a fraction
  (0.01 = 1 %; 1 or more needs `--allow-wide-tol`), `--abs-tol` and `--time-tol` are in the unit the CSV column shows (converted like the values),
  and a user tolerance as wide as the whole range of a column needs `--allow-wide-tol` too. When one is given the result line states it. The allowance comes from the cell
  itself and from what the user gave, not from the other cells of the column or from the data: a short cell (`1.8`) stands for 1.75 ..
  1.85 and the result line prints the largest allowance; a whole number written without a decimal point stands for half a unit either way (`100` is 99.5 .. 100.5: an exporter may have rounded it).
  A zero in exponent form (`0.000000e+00`) is an exact zero. A reader value that is `nan` or infinite explains nothing.
* A reader sample that the CSV does not mention is not an error (the CSV may be thinned or cut out), so the result states how many CSV points and reader samples there were
  and how many reader samples lie inside the CSV's x range.

The result line says `no CSV point contradicts the reader`, how many CSV points and reader samples there were, and the largest time and value allowance. `--abs-tol` and `--rel-tol` apply to values only.
`--require-full` has no meaning for a CSV and is refused (exit 2).

A column without a signal (or with two) is left out and printed as `not compared`; when no column is compared at all the run is exit 2. An x that is no reader sample time (outside the signal's range included) is not compared, never a difference; a non-numeric cell in a compared column and an actual stream without
full data are exit 2. `--signals a,b` limits the check (a column name, a signal path or `#index`; a name that
fits two columns, or two signals, is an error).

Result words and exit codes, one table for every mode (the last line of every run says `exit code N`):

| Code | Result | Meaning |
|---|---|---|
| 0 | `MATCH` | JSONL against JSONL: every sample of every signal was compared (sample by sample, or by sha256 when a side holds no sample data) and is identical; also `--expect-error` with the input file and the reader library given, when the record fits both (`PASS`). Nothing else exits 0. |
| 1 | `DIFFERENT` | a difference (a CSV point nothing explains; a JSONL sample, field or hash that differs); with `--require-full` also a JSONL result that is not complete |
| 2 | `INVALID` / usage | unreadable or invalid input (a CSV cell of 140000 characters or JSON nested 200000 deep is exit 2, not a traceback), wrong arguments, `--require-full` with a CSV, no CSV column compared (no matching header, an x that is no reader sample time, a time printed with too few digits) |
| 3 | `CONSISTENT` / `PARTIAL_MATCH` | nothing contradicts, nothing is proven: a CSV against a reader (`CONSISTENT`); a JSONL comparison that did not cover every sample (`PARTIAL_MATCH`: a signal with a preview, an `unsupported` line, a file with no signal, two refusals with the same code compare only the code); `--expect-error` without the input file and the reader library |

The first line printed names the reader file, its size and when it was last written, so an old file left by a
failed `dump.py` is recognised. Messages show values with every digit (`expected 1.8 got 1.80000001`), and a row is named by its line
in the file, blank lines counted.


## What compare.py checks before it compares

Both streams must be well formed, otherwise the run is not a match: a refusal is exactly one `error` line; a success is
one `file` line first, then `signal` / `unsupported` lines whose indexes `0..signals-1` each appear once, with no `error`
line anywhere after the header; every field above is present with the right type and one of the allowed values (a wrong `kind`, `interp`, `time`, `ts` or `width` is refused even when both files have it); x values never decrease and are finite. `data` that holds all `samples` points
must hash to `sha256` (a doctored value with an old hash is caught), `data` with fewer points is a preview and is compared
over the points both sides have, and a side without `data` is compared by `sha256` alone. An invalid **expected** file
stops the run with exit 2. Each message names the file, the line and the field.
A signal with `samples` 0 must carry the SHA-256 of zero bytes (`e3b0c442...b855`), with or without `data`: samples, data and
`sha256` must agree. Two files that list no signal compare nothing: the result is PARTIAL_MATCH (exit 3), and `--require-full` makes it exit 1.
`dump.py --out` adds the fields `written_by`, `written_for` and `written_by_check` to its `file` and `error` line, and an `input` object (`name`, `size`, `sha256` of the dumped file) to the `error` line of a refusal at open: and a `reader` object (`name`, `sha256` of the library): `compare.py --expect-error CODES actual.jsonl INPUT LIBRARY` checks the record against the bytes of INPUT and of LIBRARY (PASS, exit 0; with one of them missing the result is exit 3 and says what was not checked), the other fields are ignored (`written_for`
is the real path the dump was written for and `written_by_check` a SHA-256 of the whole file: together they are how `dump.py --out` proves that a file is an
unedited earlier dump of its own AT THAT PLACE; a copy or a rename is a file of yours).
