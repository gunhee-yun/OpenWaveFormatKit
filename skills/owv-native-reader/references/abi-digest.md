# OWV plugin ABI 1.x: digest for reader authors

Digest only. If it disagrees with `reader-spec.md`, the spec wins. Section numbers refer to that file.

## Files of a plugin

`<id>.owvplugin.json` + the library next to it (`<id>.dll` / `lib<id>.so`, x86-64). `id`: 1-48 of `a-z 0-9 _ -`,
equal in the manifest and in `owv_get_info`. `abi_version` 1. `capabilities`: `reader` (+ `digital`). `extensions`:
lower case with a dot. Optional ABI 1.1 features are **not** listed in the manifest (section 9).

## Functions of a reader (section 5-6)

| Function | Must |
|---|---|
| `owv_get_info(owv_info*)` | cheap, no file I/O, same answer every time; sets `abi_version`, `capabilities`, `id`, `name`, `version`, `license`, `extensions` |
| `owv_last_error(buf, cap)` | message of the last failure, NUL terminated |
| `owv_sniff(path)` (optional) | score 0..100; read <= 64 KiB; never fail (errors -> 0); < 1 s |
| `owv_open(path, &handle)` | read only what lists the signals; non-zero handle; independent handles |
| `owv_axis_info`, `owv_signal_count`, `owv_signal_info` | fixed for the life of the handle |
| `owv_read(h, i, start, count, x, y, &returned)` | `returned = min(count, samples - start)`; 0 with OK when `start >= samples`; same result however the range is split |
| `owv_close(h)` | releases everything; later calls with the handle return `OWV_E_ARG`, never crash |

## Result codes (4.1)

`OK 0`, `NOT_OURS 1` (not this format), `CORRUPT 2` (this format, damaged/truncated), `IO 3`, `UNSUPPORTED 4` (valid but
unimplemented: a version, a data kind), `LIMIT 5` (too large / out of memory), `BUFFER 6`, `ARG 7` (bad handle, index,
NULL, `struct_size` too small), `INTERNAL 8`. On any code but OK **do not write outputs** and leave the state unchanged.

## Data rules

- Analog: x finite and non-decreasing; y any double; non-finite y = gap; never interpolate, resample or drop points (2.2).
- Time: double x (this template) or integer ticks with an exact rational timescale (2.6, `owv_time.h`).
- Names (2.4): full name = hierarchy components joined by `.`, with `\` -> `\\` and `.` -> `\.` inside a component.
  `owv_signal.name` is the short name: the full name if <= 127 bytes and not ending in `~digits`, else `P~index`.
  The full name, any length, comes from `owv_signal_name` with `OWV_CAP_LONGNAME` (10.2); the template has both.
  Names must be unique in a dataset.
- Strings are UTF-8 (a reader must validate or sanitize names taken from the file: bytes that are not valid UTF-8 are not allowed) and NUL terminated inside their field; truncate on a code point boundary.
- Paths are absolute UTF-8. **On Windows convert to UTF-16 and use `_wfopen`** (`fopen` fails on non-ASCII paths).

## Structs (4.4)

`owv_info` 368, `owv_signal` 160, `owv_axis` 56 bytes (ABI 1.0, frozen). The host zero-fills and sets `struct_size`; return
`OWV_E_ARG` if it is smaller than your struct; never write past it.

## Process rules (4.7, 4.8)

No two calls at once; no callbacks; do not exit the process, change the working directory, install signal handlers
or write to stdout (stderr is fine). Export only the `owv_*` functions of the header (hidden visibility on Linux).

## Host limits (2.5, informative)

400 000 000 samples per signal, reads of up to 65 536 samples, open 300 s / other calls 60 s, then the helper
process is killed. The plugin runs in a helper process: a crash does not take the viewer down. This isolates faults;
it is not a sandbox.
