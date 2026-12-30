# Reference

Technical detail for the [user guide](user-guide.md). Read it when a result needs explaining or something fails, not before your first run. `compare.py -h` prints
the same rules from the code.

## Exit codes of compare.py

The last line of every run says `exit code N`.

- 0: the complete check passed. Two JSONL files, every sample of every signal identical (`MATCH`), or `--expect-error` with the input file and the
  reader library given and the record fits both (`PASS`). `-h` also exits 0. Nothing else exits 0.
- 1: a difference (`DIFFERENT`). With `--require-full` also a JSONL result that did not cover every sample.
- 2: invalid input or usage. For a CSV also: no column could be compared.
- 3: nothing contradicts and nothing is proven. A CSV against a reader (`CONSISTENT`), a JSONL comparison that did not cover every sample
  (`PARTIAL_MATCH`), `--expect-error` without the input file and the reader library.

## JSONL against JSONL

This is the complete check. Both files are validated first ([canonical-jsonl.md](../skills/waveform-reader-builder/references/canonical-jsonl.md)):
a refusal is exactly one `error` line; otherwise one `file` line followed by `signal` or `unsupported` lines whose indexes 0 to N-1 each appear once.

Compared per signal: name (component list), kind, width, unit, interp, time, ts, samples, sha256 and every sample both sides carry. The comparison is
exact: same bits, NaN equals NaN, no tolerance. Every run prints the largest x and y difference over the samples both sides carry as data. If a stored value is not what you expect, find out why before you accept the difference.

- A signal with fewer `data` points than `samples` is a preview. It is compared over the points both sides have, and the result is `PARTIAL_MATCH`.
- A side without `data` (`dump.py --no-data`) is compared by sha256 only.
- An `unsupported` line, or two refusals (only their codes are compared), also gives `PARTIAL_MATCH`.
- An invalid expected file is exit 2. An actual file whose lines are valid JSON but not valid canonical JSONL is a difference (exit 1).

`--expect-error CODES actual.jsonl [INPUT [LIBRARY]]` checks that a damaged file was refused with one of the codes. With INPUT the record must be about
exactly that file's bytes (size and sha256). With LIBRARY too, it must have been made by exactly that library. Without them the result is exit 3 and says
what was not checked. A record written by hand, or by a reader that lies, is not detected.

## CSV against JSONL

The CSV check is a screen. It prints the largest x and y difference between a compared CSV point and the reader's nearest sample; the CSV's own
rounding is part of that figure. It asks one question of every CSV point: do the reader's samples explain it, within the digits the CSV prints? A point that
nothing explains is `DIFFERENT`. When every point is explained the result is `CONSISTENT`: nothing contradicts the reader, nothing is proven. A CSV holds
only some points, with rounded digits, so a wrong reader can pass.

### File layout

- One header row. Delimiter comma, semicolon or tab. UTF-8 with or without a byte order mark.
- A file is read as CSV when its name ends in `.csv` or `.tsv`, or with `--csv`.
- Layouts: `shared` is one x column then one column per signal; `pairs` is an x,y column pair per signal. If the file does not show the layout, pass
  `--layout shared|pairs`.
- In a semicolon or tab CSV a comma is the decimal mark only when some cell uses one. A file with both marks is refused until `--decimal point|comma` says which.

### Which column is which signal

- A column is compared only when its whole header is exactly the signal's full name (`a.b.c`; a dot inside a component as `\.` or plain) or slash name (`a/b/c`). Case and spaces count.
  `v(out)` and `out [mV]` are not `out`. One ending is looked past: `out (V)` is `out` when no signal is called `out (V)`, the
  reader's unit of `out` is exactly `V`, and a `note:` line says so (two signals called `out`: exit 2). Nothing else is read: no wrapper, no ` X` or ` Y` ending.
- A name you type (`--map`, `--signals`, `dump.py --signal`) may be the escaped name (`a.b\.c`), `a.b.c`, `a/b/c` or `#index`. One that fits more than one
  signal in any of these forms is not guessed: exit 2, the signals are listed and nothing is written. Use `#index`, or a spelling that fits one signal only.
  A CSV header does not say whether it is escaped: one that fits two signals in any form is not guessed either; write it escaped or use `--map`.
- `--map "CSV HEADER=signal name"` or `--map "CSV HEADER=#index"` names the signal of one column. `--signals A,B` limits the check to those columns.
- A column that fits no signal or more than one, a text or blank column, a column of a signal without samples, and a column whose x values are
  not the reader's sample times are listed as `not compared` and counted. They are not a difference.
- If no column is compared at all the run is exit 2 and says what to pass.

### Units

The tool reads no unit. The CSV is taken to be in the reader's unit. `--x-scale F` and `--y-scale F` multiply the CSV x and values by F:
`--x-scale 1e-9` for a time column in ns, `--y-scale 0.001` for mV against V. Nothing is converted without them.

### Time: window and digits

- The window of a CSV point is its x plus or minus half of the last digit printed in that x cell, plus `--time-tol`, plus rounding noise of a few units of
  the last place. `1e-09` stands for 0.5e-09 to 1.5e-09. `0.000000e+00` is an exact zero.
- A CSV x with no reader sample in its window is no reader sample time (another grid, a unit that is not the reader's). The whole column is
  `not compared`, with the first and the last such point named. Export on the reader's own sample times, or compare JSONL to JSONL.
- A row whose window is wider than a quarter of the reader's sample spacing there is not compared. With so few digits the x does not say which
  sample it is. This is what a time printed with `%g` does. Such rows are counted. If no row of any column is left, the run is exit 2 and says to
  export the time column with more digits.

### Values

A value is explained when the reader takes it somewhere inside the window: at one of its samples, on the line between two neighbours (linear), or as
the held value (step), within half of the last digit printed in that y cell, plus `--abs-tol`, plus `--rel-tol` times the value. Samples at one x (a jump stored as two
samples) each count. A reader value that is nan or infinite explains nothing.

### Tolerances

`--abs-tol A`, `--rel-tol R` and `--time-tol T` are for an exporter that rounded more than its digits show. Each is 0 or more.

- `--rel-tol` is a fraction of the value: 0.01 is 1 %. A value of 1 or more is refused unless `--allow-wide-tol` is also given.
- `--abs-tol` and `--time-tol` are in the CSV's unit (the reader's unit unless a scale says otherwise). `--abs-tol` and `--rel-tol` do not apply to time.
- A tolerance as wide as the whole range of a column is refused unless `--allow-wide-tol` is given.
- As soon as one is given, the RESULT line states it. Do not widen a tolerance to make a difference go away.

## Writing output without overwriting

This is about your files on disk. It is not the rule on encryption and access control, which is in [safety.md](safety.md).

Every tool that writes (`dump.py --out`, `build.py`, `install_isolated.py`, `gen_synth.py`) writes to a new temporary file in the target's folder and moves
it into place only when the whole result exists. It replaces an existing file only when it can prove the bytes there are what the tool wrote earlier,
or when you pass `--overwrite`. `--overwrite` decides what may be replaced, never whether a failed run may replace it: a run that does not exit 0
replaces nothing. Several files (library, manifest, zip) are restored if a step fails, which is not a single atomic step; a restore that fails is reported, with the place of the old content. Inputs, the library and the source file are never replaced. Details and the reasons are in [safety.md](safety.md).

## The reader interface

A reader is one C file built into a shared library (`.dll` or `.so`) with a small C interface: the OpenWaveViewer plugin interface, version 1.0
in the template, plus full signal names from 1.1 (the rest of 1.1 is described in the specification). The library reports its id, extensions and version, opens a file, lists signals and
reads samples in ranges.

- Handles one dataset of real-valued analog signals with one time axis per file. Complex (AC) data and several datasets per file cannot be expressed.
- Header: `skills/owv-native-reader/references/owv_plugin.h` and `owv_time.h`. Short digest: `abi-digest.md`. Normative text: `reader-spec.md`. Pinned
  copies: `PINNED.md`.
- Manifest `<id>.owvplugin.json` next to the library: id, version, library names with their sha256.
- `dump.py` runs the library in a child process, so a reader that crashes leaves no file behind. It prints canonical JSONL. `--signal`, `--x-from` and
  `--x-to` print a view of one part instead, with times and peak memory (with `--out`, one figure for each of its two processes); `compare.py` does not take a view.
- An OWV install goes only into a scratch folder: `install_isolated.py` copies the library and manifest to `<target>/plugins/<id>/`, loads it from there and
  prints the environment variables for a new terminal window. Newer OWV versions then load it only after the person approves it in Settings > Reader Manager. See `skills/owv-native-reader/references/install-isolated.md`.

## More results to try

Run these in `owsy-demo` after the guide's steps. They show the two results the guide does not.

`PARTIAL_MATCH`. This dump keeps only 10 points of each signal, so the rest cannot be compared:

```sh
python .claude/skills/owv-native-reader/scripts/dump.py build/owsy.dll basic.owsy --max-data 10 --out preview.jsonl
python .claude/skills/waveform-reader-builder/scripts/compare.py basic.expected.jsonl preview.jsonl
```

Expect exit 3 and these lines among the output:

```text
RESULT: PARTIAL_MATCH (0 difference(s), 5 expected signal(s); not fully compared: signal 0 top.vin only a preview (10 of 200 points); ...
exit code 3: nothing contradicts, nothing is proven
```

`not compared`. Save this as `coarse.csv` with any text editor. The time has one digit, so a cell does not say which sample it is:

```csv
time (s),top/vin
0,1.80000e+00
1e-09,1.65600e+00
2e-09,1.51200e+00
```

```sh
python .claude/skills/waveform-reader-builder/scripts/compare.py coarse.csv actual.jsonl
```

Expect exit 2 and this line among the output:

```text
not compared: column 'top/vin' -> #0 top.vin: the time column is printed with too few digits to compare: all 3 rows have a window (half of the last printed digit + --time-tol) wider than a quarter of the reader's sample spacing there (worst at x=0: window 0.5, spacing 1e-09); export the time column with more digits
exit code 2: invalid input or usage
```

Export the time with more digits (`1.000000e-09`) and run it again. If the original tool cannot, ask for the reference as JSONL.

## Troubleshooting

Messages of the tools, and what to do.

- `build: no C compiler found (tried cl, gcc, cc, clang). Install one or pass --cc.` Install the Visual Studio Build Tools C++ workload or gcc. Open a new terminal afterwards.
- `dump: the input nofile.owsy is not an existing file; nothing was written` The path is wrong.
- `dump: the plugin refused the file (exit 3); ...` The reader declined this file. The error record names the code: `NOT_OURS` for another format, `CORRUPT` for a damaged file, `UNSUPPORTED` for a version it does not know.
- `dump: ... already exists and this tool cannot prove it is exactly what it wrote earlier ...` You edited the old output, or it is not the tool's. Pick a new `--out` name.
- `compare: cannot read nofile.jsonl: [Errno 2] ...` The dump failed or the name is wrong. Run the dump again and read its message first.
- `not compared: column 'vin [mV]' is no signal's name ... use --map ...` The header must be exactly a signal's name. Pass `--map "vin [mV]=top/vin" --y-scale 0.001`.
- `... the time column is printed with too few digits to compare ... export the time column with more digits` Export the time column with more digits, as above.
- `not compared: column 'top/vin' -> #0 top.vin: 2 of 2 CSV x values are no reader sample time ...` The CSV has its own time grid. Export it on the reader's sample times, or compare JSONL with JSONL.
- `FAIL #0 top.vin: x=1e-09 expected 1.6 got 1.655999928 ...` followed by a note about units. Check the unit first (`--y-scale`), then the reader. Do not widen `--abs-tol` to make it pass.
- `install_isolated: --target ... is not empty, so an older plugin there could be loaded ...` Use a new folder name.
