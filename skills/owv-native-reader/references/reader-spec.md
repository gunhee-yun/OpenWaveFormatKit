<!-- SPDX-License-Identifier: Apache-2.0 -->
# OWV Common Reader Specification and C ABI 1.1

Status: **normative, revision 4** (2026-11-27): ABI 1.1 is frozen (history in section 15). The contract is that of
revision 3, unchanged. Header: `native/include/owv_plugin.h`.

This document is the contract between a waveform reader/writer plugin and a host. It is written so that a plugin
can be implemented from this file and the header alone, without reading OpenWaveViewer (OWV) source code. Nothing
in it is specific to one file format.

- ABI 1.0 (sections 2-9) is what OWV 0.1.x implements today.
- ABI 1.1 (section 10) is **frozen**: the OWV host, the `owvtest` reference plugin and the
  conformance checker implement every non-reserved 1.1 feature. No OWV release
  ships it yet. A change from here on is a new revision under section 11; a host that does not know a feature never
  calls it.
- Section 13 lists where the current OWV host and the `owvtest` sample deviate from this text.

Other OWV documents (the plugin user guide and the design notes) are informative where they overlap this file.
Where they disagree with this file, this file wins.

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119.

## 1. Roles and conformance

| Term | Meaning |
|---|---|
| Plugin | One shared library (`.dll` on Windows x64, `.so` on Linux x86-64) plus its manifest (section 9). |
| Host | The program that loads the plugin and calls it. In OWV the host is a helper process, never the viewer process. |
| Reader / Writer | A plugin with `OWV_CAP_READER` / `OWV_CAP_WRITER`. One plugin may be both. |
| Handle | An opaque non-zero `uint64_t` naming one open file (or one dataset of it, 10.11) inside the plugin. |

A plugin conforms to ABI 1.0 when it meets every MUST in sections 2-9 for the capabilities it declares. It conforms
to ABI 1.1 when it also meets section 10 for each 1.1 feature it declares. Undeclared features are not checked.

## 2. Data model

A reader handle shows **one dataset**: one x axis and an ordered list of signals. A file with several datasets
(analyses, sweep points) shows its first one on the handle `owv_open` returns; the others are reached through
10.11.

### 2.1 Axis

`name` (for example `time`, `frequency`) and `unit` (for example `s`, `Hz`), both UTF-8, either may be empty. All
analog signals of a dataset share this axis. Digital signals always use seconds (2.3).

### 2.2 Analog signal

A sequence of `samples` points `(x[i], y[i])`, `i = 0 .. samples-1`.

- x MUST be finite and non-decreasing (`x[i] <= x[i+1]`). Equal neighbours are allowed (a vertical step).
- y is IEEE 754 binary64 and MAY be any value. A non-finite y (NaN, +-inf) marks a gap; the host does not draw
  through it.
- Values are the original samples: a plugin MUST NOT interpolate, resample or drop points.
- Between two points the value is **linear** unless the signal declares step interpolation (10.4); with step it
  holds `y[i]` until `x[i+1]`.
- x is binary64 in `owv_read`. A signal MAY instead have integer time (2.6); `owv_read` then returns the correctly
  rounded value of each tick, and the exact ticks come from 10.5.
- `samples` MAY be 0. It is fixed for the life of the handle.
- Real values only. Complex data is reserved (10.11).

### 2.3 Digital signal (capability `OWV_CAP_DIGITAL`)

A sequence of `samples` value changes `(tick[i], state[i])`:

- `tick` is `int64_t`, non-decreasing, in the signal's timescale (2.6); seconds = `tick * timescale`.
  `owv_signal_ex.tick_seconds` is the timescale rounded to binary64 and MUST be finite and > 0.
- `state` is exactly `width` ASCII characters, most significant bit first, each one of `0 1 x z` (lower case).
- `kind` is `OWV_KIND_LOGIC` (`width` = 1) or `OWV_KIND_BUS` (`width` 2 .. 4096).
- A value holds until the next change. Several changes at one tick are allowed; the last one wins.
- **Before the first change there is no value**: the host draws nothing and shows no value there. A format with
  an implied initial value MUST emit it as an explicit change.
- Richer state sets are mapped with the IEEE 1164 `To_X01Z` rule, case-insensitive on input: `0 L` -> `0`,
  `1 H` -> `1`, `Z` -> `z`, `U X W -` and anything else -> `x`. A plugin that maps states this way (or any other
  lossy way) SHOULD report it as a `LOSSY` diagnostic (10.9). Carrying more states is reserved for a later
  revision gated by host caps.

### 2.4 Names and units

- A signal's full name is UTF-8 and non-empty. When the format has a hierarchy, the full name is its components
  joined by `.`, and inside a component `\` is written `\\` and `.` is written `\.`. So `a.b`+`c` is `a\.b.c` and
  `a`+`b.c` is `a.b\.c`. A format without hierarchy writes its names unchanged.
- Full names MUST be unique within a dataset (compared byte for byte). A host MAY refuse a file with duplicates.
- `owv_signal.name` (at most 127 bytes + NUL) is the **short name**, built by this rule, which makes short names
  unique without any lookup:
  1. If the full name is at most 127 bytes and does **not** end in `~` followed by one or more ASCII digits, the
     short name is the full name.
  2. Otherwise it is `P~i`: `i` is the signal index in decimal without leading zeros, and `P` is the longest prefix
     of the full name that keeps `P~i` within 127 bytes, cut on a code point boundary and before an incomplete
     escape (`P` never ends in a lone `\`).

  Why it cannot collide: a rule-1 name never ends in `~digits`, so it never equals a rule-2 name; rule-1 names are
  distinct full names; two rule-2 names end in their own index after the last `~`, so equal names mean equal
  indices. A host MAY check the rule; a plugin MUST follow it.
- ABI 1.0 hosts treat names as plain text (no scope tree, no bit slices).
- Units are free UTF-8 text (`V`, `A`, or empty) and are shown, not interpreted.

### 2.5 Host limits (OWV 0.1.x, informative)

The ABI itself has no limit on signal count, samples or name length. The OWV 0.1.x host has these; a plugin MAY
exceed them and the host then refuses (see 13 for what it refuses).

| Limit | Value |
|---|---|
| Samples or changes per signal | 400 000 000 |
| Bus width | 4096 bits |
| Samples per read request | 1 .. 1 048 576 (OWV asks for at most 65 536) |
| Open timeout / other calls | 300 s / 60 s, then the helper is killed |
| Signal count | No fixed limit, but the whole list travels in one reply at open (about 160 B + name per signal). An external measurement put the practical ceiling near 5 000 signals; OWV has not verified that number. 10.7 removes the need. |

### 2.6 Time representation and timescale

A signal has either **double time** (analog only: x as binary64, in axis units) or **integer time** (all digital
signals; analog signals that declare it in 10.4): an `int64_t` tick and a timescale `T`, the exact rational

    T = ts_num / ts_den * 10^ts_exp   (axis units per tick; seconds for digital)

- `ts_num`, `ts_den` are 1 .. 2^32-1, `ts_exp` is -30 .. 30. This covers decimal timescales (`1 fs` = 1/1 * 10^-15,
  `100 ps` = 1/1 * 10^-10) and non-decimal ones (`1/44100 s`, `1/3 ns`).
- `gcd(ts_num, ts_den)` MUST be 1, and a plugin SHOULD move factors of 10 into `ts_exp`. Two timescales are equal
  when their values are equal (compare `num1 * den2 * 10^exp1` with `num2 * den1 * 10^exp2` in exact integer
  arithmetic), not when their fields are: `2/5 * 10^0` and `4/1 * 10^-1` are the same timescale.
- Converting a tick to binary64 (**exact time conversion**): with integers
  `P = tick * ts_num * 10^max(ts_exp, 0)` and `Q = ts_den * 10^max(-ts_exp, 0)`, the result MUST be the exact
  rational `P / Q` rounded once to the nearest binary64, ties to even. Tick 0 gives `+0.0`, never `-0.0`. In the
  allowed ranges the result never overflows and is never subnormal (|value| is 0 or between about 2e-40 and 4e58).
  - Reference: Python `(tick * num * 10**max(e, 0)) / (den * 10**max(-e, 0))` (true division of Python integers
    is correctly rounded).
  - Fast path, exact: when `|tick * ts_num| < 2^53`, `ts_exp <= 0` and `ts_den * 10^-ts_exp < 2^53`,
    `(double)(tick * ts_num) / (double)(ts_den * 10^-ts_exp)` is correct (one IEEE division of exact operands).
    Note `10^k` itself is exact as a double only up to `10^22`.
  - Otherwise use wide integer arithmetic (P needs up to 195 bits, Q up to 132): for example 192-bit long division
    to 64 quotient bits plus a sticky bit, then round. `(double)tick * tick_seconds`, `(double)tick / 1e15` and
    C `long double` (64-bit on MSVC) are **not** conforming: they round twice.
- `tick_seconds` (and any double the plugin returns for an integer-time signal) is that conversion. Host and plugin
  use the same rule, so analog and digital edges at the same tick give the same double.
- Golden vectors (conformance, section 12). The result is shown as the binary64 bit pattern; the last column marks
  vectors where the naive multiply (`(double)tick * tick_seconds`) or divide (`(double)tick / 10^k`) gives a
  different result.

  | tick | num | den | exp | result bits | value | naive differs |
  |---|---|---|---|---|---|---|
  | 0 | 1 | 1 | -15 | `0x0000000000000000` | +0.0 | |
  | 1 | 1 | 1 | -15 | `0x3CD203AF9EE75616` | 1e-15 | |
  | 123456789 | 1 | 1 | -12 | `0x3F202E85BE111841` | 0.000123456789 | |
  | 9007199254740995 (2^53+3) | 1 | 1 | -15 | `0x402203AF9EE75617` | 9.007199254740994 | multiply and divide |
  | 100000000000000003 | 1 | 1 | -15 | `0x4059000000000000` | 100.0 | multiply |
  | 123456789012345679 | 1 | 1 | -15 | `0x405EDD3C07FB4C99` | 123.45678901234568 | multiply |
  | 9223372036854775807 (2^63-1) | 1 | 1 | -15 | `0x40C203AF9EE75616` | 9223.372036854777 | |
  | -9223372036854775808 (-2^63) | 1 | 1 | -15 | `0xC0C203AF9EE75616` | -9223.372036854777 | |
  | -3 | 1 | 1 | -9 | `0xBE29C511DC3A41DF` | -3e-09 | multiply |
  | 18014398509481986 (2^54+2) | 1 | 2 | 0 | `0x4340000000000000` | 2^53 (tie, to even) | |
  | 18014398509481990 (2^54+6) | 1 | 2 | 0 | `0x4340000000000002` | 2^53+4 (tie, to even) | |
  | 1 | 1 | 3 | -9 | `0x3DF6E80FE033C8C6` | 3.333333333333333e-10 | |
  | 44101 | 1 | 44100 | 0 | `0x3FF00017C6F8C752` | 1.0000226757369615 | |
  | 7 | 1 | 1 | 30 | `0x4656168E126C7B4D` | 7e+30 | |
  | 1 | 4294967295 | 1 | -30 | `0x3BB4484BFED77A54` | 4.294967295e-21 | |
  | 9223372036854775807 | 4294967295 | 1 | 30 | `0x4C193E5939874E91` | 3.96140812479088e+58 | |
- Signals of one dataset MAY have different timescales. To compare a time `v` with ticks of a signal of timescale
  `T2` exactly, use `ceil(v / T2)` for "first tick >= v" and `floor(v / T2)` for "first tick > v" (10.6).

### 2.7 Data a plugin cannot represent

A plugin MAY leave out a signal it cannot represent in this ABI (an unsupported data type, a width or sample count
above its limits, a kind the host did not declare in host caps). It MUST NOT fail `owv_open` for that reason while
other signals are representable. Each left-out signal SHOULD be reported as an `OMITTED` diagnostic (10.9). A host
SHOULD refuse a single signal it cannot hold (for example above its sample limit) and keep the rest of the file.

### 2.8 Mapping to the Python reader contract (informative)

An OWV Python reader returns `WaveformFile` objects. A native file becomes one
`WaveformFile` with one segment; analog signals map to (x, y) arrays, digital ones to the VCD-style digital model.
Python readers are not part of this ABI and are not needed to implement it.

## 3. Binary conventions

- Platforms: Windows x64 and Linux x86-64. 32-bit builds are not supported. Little endian.
- Calling convention: the platform's C convention (Microsoft x64 on Windows, System V AMD64 on Linux).
- Symbols are exported with C linkage and undecorated names (`extern "C"` in C++). On Windows they are exported from
  the DLL; on Linux they have default visibility. The header's `OWV_API` does this.
- Struct layout is natural C alignment with no packing pragmas. Sizes are fixed and asserted at compile time in the
  header.
- `int` return values are 32-bit. `uint32_t`, `int32_t`, `uint64_t`, `int64_t` and `double` are the
  `<stdint.h>`/IEEE types.

## 4. General rules

### 4.1 Result codes

Every function except `owv_sniff` returns one of these. A plugin MUST NOT return other values; a host treats an
unknown value as `OWV_E_INTERNAL`.

| Code | Value | Use |
|---|---|---|
| `OWV_OK` | 0 | success |
| `OWV_E_NOT_OURS` | 1 | the file is not in this plugin's format (`owv_open`) |
| `OWV_E_CORRUPT` | 2 | the file is in this format but damaged or truncated |
| `OWV_E_IO` | 3 | the OS refused a read, write, open or create |
| `OWV_E_UNSUPPORTED` | 4 | valid, but uses something this plugin does not implement (a format version, a data kind) |
| `OWV_E_LIMIT` | 5 | too large for this plugin, or out of memory or handles |
| `OWV_E_BUFFER` | 6 | a host buffer is too small; the needed size is in `*needed` (functions that have it) |
| `OWV_E_ARG` | 7 | bad argument: NULL pointer, unknown or closed handle, index out of range, `struct_size` too small, wrong signal kind, unknown flag |
| `OWV_E_INTERNAL` | 8 | anything else (a bug in the plugin) |

On any code other than `OWV_OK`, a plugin MUST NOT have written output parameters except `*needed` with
`OWV_E_BUFFER`, and MUST leave the handle and the file it names in the state before the call.

### 4.2 Error message

After a call that did not return `OWV_OK`, `owv_last_error` returns a short human-readable UTF-8 message for that
failure. Its content after a successful call is unspecified. Messages SHOULD name the problem, not the plugin.

### 4.3 Strings

- All strings are UTF-8 and NUL terminated, including fixed-size struct fields (the NUL MUST lie inside the field).
- A string that does not fit a fixed field is truncated on a code point boundary.
- Input strings from the host are valid only for the duration of the call.
- Paths are absolute, UTF-8. On Windows a plugin MUST convert them to UTF-16 (for example `MultiByteToWideChar` +
  `_wfopen` / `CreateFileW`): `fopen` with a UTF-8 path fails on non-ASCII names.
- Variable-length output strings use one pattern: `(char *buf, uint32_t capacity, uint32_t *needed)`. `needed`
  MUST NOT be NULL; on `OWV_OK` and `OWV_E_BUFFER` `*needed` is the byte length plus 1. If `capacity < *needed`
  (including `buf` NULL with `capacity` 0, a size query) the call returns `OWV_E_BUFFER` and leaves `buf` unchanged.

### 4.4 Structs and `struct_size`

| Struct | Size | Since |
|---|---|---|
| `owv_info` | 368 | 1.0 |
| `owv_signal` | 160 | 1.0 |
| `owv_axis` | 56 | 1.0 |
| `owv_signal_ex` | 24 | 1.0 |
| `owv_signal_meta` | 64 | 1.1 |
| `owv_diag` | 24 | 1.1 |
| `owv_scope` | 24 | 1.1 |

- The host zero-fills the struct and sets `struct_size` to the size it was compiled with.
- If `struct_size` is smaller than the size of the revision that introduced the struct, the plugin MUST return
  `OWV_E_ARG` and write nothing.
- The plugin MUST NOT write past `struct_size` bytes and MUST NOT change `struct_size`. Fields it does not know
  stay zero.
- `reserved` fields: the plugin SHOULD leave them 0; the host ignores them.
- The four 1.0 structs are frozen: never resized or reordered, because existing plugins assert their sizes. New
  per-signal or per-file data comes in a new struct through a new function (bit + symbol). A struct introduced in
  1.1 or later MAY get fields appended behind `struct_size` in a later revision.

### 4.5 Memory ownership (copy-out)

- The host allocates every buffer and passes its capacity. The plugin writes into it during the call only and MUST
  NOT keep any host pointer after the call returns.
- The plugin never returns a pointer to its own memory and never expects the host to free anything.
- Output arrays are written from index 0; elements past `*returned` are unspecified.
- A handle and everything behind it belong to the plugin until the matching close call.

### 4.6 Handles

- `owv_open`, `owv_writer_open` (and `owv_open_dataset`, 10.11) return a non-zero handle. 0 is never valid.
- Several handles MAY be open at once and MUST be independent (reads on one never change another).
- A reader handle is valid only for reader functions and a writer handle only for writer functions; anything else
  is `OWV_E_ARG`.
- After `owv_close` / `owv_writer_close` (whatever it returned) the handle is invalid. Calling with it returns
  `OWV_E_ARG` and MUST NOT crash. A plugin MAY reuse a value after it was closed.
- When the host process ends, open handles are abandoned; a plugin MUST NOT depend on a close call for file
  integrity of readers. Writers in that case leave only the host's temporary file.

### 4.7 Threads, re-entrancy and process

- The host never makes two calls at the same time. Calls MAY come from different threads, one after the other.
- No callbacks exist. A plugin MUST NOT call back into the host.
- A plugin MUST NOT terminate the process, change the working directory, install signal handlers, or write to
  stdout/stdin (OWV uses the helper's stdin/stdout as its pipe; stderr is fine).
- Stateless calls: no function depends on a "current" signal, dataset or cursor kept inside the plugin. Pagination
  (10.7, 10.8) passes its position in the arguments, so a host can retry a call after a helper restart.
- Isolation is a host property, not a sandbox: a plugin runs with the user's rights.

### 4.8 Identifiers

- Every identifier in the header starts with `owv_` (functions, types) or `OWV_` (macros). Both prefixes are
  reserved for this ABI, including names not yet assigned.
- A plugin MUST NOT export a symbol starting with `owv_` that its header does not declare, and MUST export declared
  ones only with the declared signature: a later host looks optional functions up by name and would call it. A
  plugin SHOULD export nothing else (hidden visibility on Linux, no other `dllexport` on Windows).
- C has one name space for functions and typedefs, so a type and a function never share a name: types are nouns
  (`owv_signal_meta`, `owv_diag`), functions are verbs or `<noun>_info` (`owv_signal_info_meta`, `owv_diag_info`).
- Every function name of section 10 and of the reserved list in 10.11 is fixed now; nobody may define them with
  another meaning.

## 5. Common functions (always required)

### `int owv_get_info(owv_info *out)`

Called first, before any other function. MUST be cheap (no file I/O) and give the same answer every time.

| Field | Contract |
|---|---|
| `abi_version` | `OWV_ABI_VERSION` (1) |
| `capabilities` | `OWV_CAP_*` bits the plugin implements. At least one of READER, WRITER. |
| `id` | 1-48 chars of `a-z 0-9 _ -`; MUST equal the manifest `id` |
| `name`, `version`, `license` | display text; `license` SHOULD be an SPDX identifier |
| `extensions` | `;`-separated, lower case, with dot: `.abc;.abd` |

Errors: `OWV_E_ARG` (NULL, short `struct_size`).

### `int owv_last_error(char *buf, uint32_t capacity)`

Copies the message of the last failure, truncated to `capacity - 1` bytes, always NUL terminated. Returns `OWV_OK`,
or `OWV_E_ARG` when `buf` is NULL or `capacity` is 0. MUST NOT change the stored message.

## 6. Reader functions (`OWV_CAP_READER`)

Required: `owv_open`, `owv_axis_info`, `owv_signal_count`, `owv_signal_info`, `owv_read`, `owv_close`.
Optional: `owv_sniff`.

### `int owv_sniff(const char *path_utf8)` (optional)

Returns a score 0 .. 100: 0 = not this format; higher = more certain. Not a result code.

- MUST read at most the first 64 KiB, keep no handle open, and finish within 1 s.
- MUST NOT fail: any error (missing file, I/O, NULL path) returns 0.
- Without `owv_sniff` the host decides by extension only.
- The host offers a file only when its extension is in the manifest; among plugins claiming one extension the
  highest score wins. Built-in host formats win over plugins unless the user prefers a plugin for that format.

### `int owv_open(const char *path_utf8, uint64_t *handle)`

Opens a file and returns a handle in `*handle`. After success the signal list and axis are fixed.

- SHOULD read only what is needed to list signals (headers, indexes), not the sample data: the host reads samples
  lazily for large files.
- Errors: `OWV_E_NOT_OURS`, `OWV_E_CORRUPT`, `OWV_E_IO`, `OWV_E_UNSUPPORTED`, `OWV_E_LIMIT`, `OWV_E_ARG` (NULL).
  Unrepresentable signals are left out, not a reason to fail (2.7).
- A file with zero signals MAY open; a host MAY refuse it.

### `int owv_axis_info(uint64_t handle, owv_axis *out)`

Fills `name` and `unit` of the x axis (2.1). Errors: `OWV_E_ARG`.

### `int owv_signal_count(uint64_t handle, uint32_t *count)`

Number of signals. Indices are `0 .. count-1`, stable for the life of the handle. Errors: `OWV_E_ARG`.

### `int owv_signal_info(uint64_t handle, uint32_t index, owv_signal *out)`

Fills `name` (2.4 short name; full names in 10.2), `unit` and `samples` (analog: points; digital: changes).
Errors: `OWV_E_ARG`.

### `int owv_read(uint64_t handle, uint32_t index, uint64_t start, uint64_t count, double *x, double *y, uint64_t *returned)`

Copies analog points `[start, start + count)` into `x[0..]` and `y[0..]` (capacity `count` each).

- `*returned` MUST be `min(count, samples - start)` when `start < samples`, and 0 with `OWV_OK` when
  `start >= samples`.
- Results MUST be identical however the range is split into calls, and identical after close and reopen.
- `count` is >= 1. Errors: `OWV_E_ARG` (handle, index, NULL, digital signal), `OWV_E_IO`, `OWV_E_CORRUPT`
  (data turned out truncated).

### `int owv_close(uint64_t handle)`

Releases the handle, its file and its memory. Errors: `OWV_E_ARG` (unknown or already closed handle, or a parent
whose dataset handles are still open, 10.11).

## 7. Digital reader functions (`OWV_CAP_DIGITAL` with `OWV_CAP_READER`)

Both required when the bits are set.

### `int owv_signal_info_ex(uint64_t handle, uint32_t index, owv_signal_ex *out)`

Fills `kind`, `width` and `tick_seconds` for every signal, analog included (analog: kind 0, width 1, tick 0).
Errors: `OWV_E_ARG`.

### `int owv_read_events(uint64_t handle, uint32_t index, uint64_t start, uint64_t count, int64_t *ticks, char *states, uint64_t *returned)`

Copies changes `[start, start + count)`: `ticks[k]` and `width` characters at `states[k * width]` (capacity
`count * width` bytes, no NUL terminators). `*returned` as for `owv_read`. Errors as for `owv_read`, with
`OWV_E_ARG` for an analog signal.

A plugin MUST NOT return digital signals unless it sets `OWV_CAP_DIGITAL` and the manifest lists `digital`; the OWV
host refuses such a file.

## 8. Writer functions (`OWV_CAP_WRITER`)

Required: `owv_writer_open`, `owv_writer_add_signal`, `owv_writer_append`, `owv_writer_close`. With
`OWV_CAP_DIGITAL` also `owv_writer_add_digital` and `owv_writer_append_events`.

Call order: open; then for each signal one `add_*` followed by all of its appends; then close. The host finishes one
signal before adding the next. A plugin MAY return `OWV_E_ARG` for any other order.

### `int owv_writer_open(const char *path_utf8, const char *options_json, uint64_t *handle)`

Creates the file at `path_utf8`, a temporary path chosen by the host (OWV: `<final>.partial`). The plugin MUST
write only that path and MUST NOT rename it. `options_json` is a UTF-8 JSON object, possibly `{}`, whose values are
strings, numbers or booleans; no keys are defined by this revision and a plugin MUST ignore unknown keys.
Errors: `OWV_E_IO`, `OWV_E_LIMIT`, `OWV_E_ARG`.

### `int owv_writer_add_signal(uint64_t handle, const char *name, const char *unit, const char *x_unit, uint32_t *index)`

Adds an analog signal and returns its index (0, 1, 2 ... in call order). `unit` and `x_unit` may be `""`.
Errors: `OWV_E_ARG`, `OWV_E_LIMIT`, `OWV_E_UNSUPPORTED` (the format cannot store analog data).

### `int owv_writer_append(uint64_t handle, uint32_t index, const double *x, const double *y, uint64_t count)`

Appends `count` >= 1 points. Data follow 2.2 (the host sends original samples). Errors: `OWV_E_ARG` (also for a
digital index), `OWV_E_IO`, `OWV_E_LIMIT`.

### `int owv_writer_add_digital(uint64_t handle, const char *name, uint32_t width, double tick_seconds, uint32_t *index)`

As `add_signal` for a digital signal: `width` 1 = logic, > 1 = bus; `tick_seconds` > 0 (else `OWV_E_ARG`).

### `int owv_writer_append_events(uint64_t handle, uint32_t index, const int64_t *ticks, const char *states, uint64_t count)`

Appends `count` changes in the layout of `owv_read_events`. Ticks MUST continue non-decreasing; states are `0 1 x z`.

### `int owv_writer_close(uint64_t handle, int commit)`

- `commit` != 0: finish and flush the file. `OWV_OK` means the file at the temporary path is complete; the host then
  moves it to its final name. On an error the host deletes the temporary file.
- `commit` == 0: abandon. The plugin SHOULD delete what it wrote; the host deletes it anyway.
- The handle is invalid afterwards in both cases.

## 9. Manifest (`<name>.owvplugin.json`)

A UTF-8 JSON object next to the library. The host reads it as data before loading the library.

| Key | Required | Rule |
|---|---|---|
| `manifest_version` | yes | 1 |
| `id` | yes | as `owv_info.id` |
| `abi_version` | yes | 1; a host refuses another value and names both |
| `library` | yes | `{"windows": "<file>.dll", "linux": "lib<file>.so"}`: a bare file name in the manifest's folder |
| `capabilities` | yes | `reader` and/or `writer`, optionally `digital`. Unknown names are ignored with a warning (older OWV hosts refuse them). ABI 1.1 features MUST NOT be listed here. |
| `extensions` | yes | lower case, with dot, no path separators |
| `name`, `version`, `license` | no | display text |
| `platforms` | no | subset of `["win32", "linux"]`; absent = any platform the `library` map names |
| `format_label` | no | text for the Export dialog (default: `name`) |
| `lazy` | no | boolean, default true; false asks the host to read whole files at open |

The library MUST report the same `id` and `abi_version`, and set every capability bit the manifest lists (it MAY set
more).

## 10. ABI 1.1

Every 1.1 feature is an **optional exported symbol plus a capability bit**. `OWV_ABI_VERSION` stays 1, the 1.0
structs and functions do not change, the manifest does not change. A host treats a feature as present only when
the bit is set and every function of the feature is exported; it never calls a function it did not find. An ABI
1.0 host ignores the bits and never calls the symbols, so a 1.1 plugin works unchanged with it.

### 10.0 Capability bits

One table for plugin bits (`owv_info.capabilities`) and host bits (`owv_set_host_caps`); a value is never reused.

| Bit | Value | Feature | Functions | Status |
|---|---|---|---|---|
| `OWV_CAP_READER` | 0x1 | reader | section 6 | 1.0 |
| `OWV_CAP_WRITER` | 0x2 | writer | section 8 | 1.0 |
| `OWV_CAP_DIGITAL` | 0x4 | digital signals | sections 7, 8 | 1.0 |
| `OWV_CAP_HOSTCAPS` | 0x8 | host caps | `owv_set_host_caps` | 1.1 |
| `OWV_CAP_LONGNAME` | 0x10 | full names | `owv_signal_name` | 1.1 |
| `OWV_CAP_ENVELOPE` | 0x20 | min/max envelope | `owv_read_envelope` | 1.1 |
| `OWV_CAP_SCOPE` | 0x40 | hierarchy tree | `owv_scope_info`, `owv_scope_name`, `owv_scope_children`, `owv_scope_signals`, `owv_signal_scope` | 1.1 |
| `OWV_CAP_COMPLEX` | 0x80 | complex signals | `owv_read_complex` | reserved; gated by host caps |
| `OWV_CAP_DATASETS` | 0x100 | several datasets, sweeps | `owv_dataset_count`, `owv_dataset_info`, `owv_dataset_param`, `owv_open_dataset` | reserved |
| `OWV_CAP_META` | 0x200 | interpolation, timescale, span | `owv_signal_info_meta` | 1.1 |
| `OWV_CAP_TICKS` | 0x400 | integer-time analog read | `owv_read_ticks` | 1.1; requires META |
| `OWV_CAP_FIND` | 0x800 | index by time | `owv_find_index_x`, `owv_find_index_tick` | 1.1 |
| `OWV_CAP_LIST` | 0x1000 | paged signal list | `owv_signal_list`, `owv_signal_names` | 1.1 |
| `OWV_CAP_SEARCH` | 0x2000 | signal name search | `owv_find_signals` | 1.1 |
| `OWV_CAP_DIAG` | 0x4000 | open diagnostics | `owv_diag_count`, `owv_diag_info`, `owv_diag_text` | 1.1 |
| (unassigned) | 0x8000 .. 0x40000000 | | | MUST NOT be set |
| `OWV_CAP_MORE` | 0x80000000 | reserved for a second capability word through a new function when the bits run out | | reserved |

Bit `OWV_CAP_TICKS` without `OWV_CAP_META` is invalid; a host ignores TICKS then.

### 10.1 `int owv_set_host_caps(uint32_t host_caps)`

Tells the plugin which features the host understands, using the bit values of 10.0. The host calls it at most
once, after `owv_get_info` and before any other call. If it is never called, host caps are 0 (an ABI 1.0 host).

- Returns `OWV_OK`; unknown bits are ignored.
- A plugin MUST behave as an ABI 1.0 plugin when host caps are 0.
- Gating applies only where an existing call would return new data: today only `OWV_CAP_COMPLEX` (a complex signal
  appears in the signal list only when the host set that bit; otherwise it is left out, 2.7). Every other 1.1
  feature is a call the host makes itself and needs no gating.

### 10.2 `int owv_signal_name(uint64_t handle, uint32_t index, char *buf, uint32_t capacity, uint32_t *needed)`

The full name (2.4), with the string pattern of 4.3. Errors: `OWV_E_ARG`, `OWV_E_BUFFER`.

### 10.3 `int owv_read_envelope(uint64_t handle, uint32_t index, double x_min, double x_max, uint32_t buckets, double *out, uint32_t *returned)`

Min/max reduction of an analog signal for drawing only.

- Arguments: `x_min < x_max`, both finite; `buckets` 1 .. 16384; `out` capacity `4 * buckets` doubles. Else
  `OWV_E_ARG` (also for a digital signal).
- Slices: `w = (x_max - x_min) / buckets`. A sample with `x_min <= x <= x_max` belongs to slice
  `min(floor((x - x_min) / w), buckets - 1)`. x is the binary64 value `owv_read` returns.
- Output: for each slice that has at least one sample, in increasing slice order, four doubles
  `x_at_min, y_min, x_at_max, y_max` over the samples whose y is finite. Comparison is IEEE numeric (`<`, `>`), so
  `-0.0` and `+0.0` are equal; on equal values the first sample in index order wins. The output y and x are that
  sample's values copied bit for bit, so its sign of zero is kept.
  A slice whose samples all have non-finite y gives `x, NaN, x, NaN` with x of its first sample, so the gap stays
  visible; the NaN is the quiet NaN `0x7FF8000000000000`, but a host MUST accept any NaN there. Slices with no
  samples are omitted. `*returned` = number of slices written (0 is valid).
- Slice membership uses the same numeric comparison: a sample at `x = -0.0` with `x_min = +0.0` is inside.
- Original samples only, nothing interpolated, so a one-sample spike is always its slice's min or max.
- The result MUST be bit-identical to the reduction above computed from `owv_read` data (NaN compared as NaN).
- Host side (informative): the host reads the sample just outside each end with `owv_read`; it does not call the
  envelope when the window holds at most `2 * buckets` samples; markers, measurements, calculator and export never
  use it.

### 10.4 `int owv_signal_info_meta(uint64_t handle, uint32_t index, owv_signal_meta *out)`

Per-signal data that 1.0 cannot carry, for every signal (analog and digital). Read without touching sample data.

| Field | Contract |
|---|---|
| `interp` | analog: `OWV_INTERP_LINEAR` (0) or `OWV_INTERP_STEP` (1, 2.2); digital: 0 |
| `time_kind` | `OWV_TIME_DOUBLE` (0, analog only) or `OWV_TIME_TICKS` (1, required for digital) |
| `ts_num`, `ts_den`, `ts_exp` | exact timescale (2.6) when `time_kind` is TICKS; all 0 for DOUBLE |
| `flags` | `OWV_META_SPAN` (1): the span fields are valid |
| `tick_min`, `tick_max` | first and last tick (TICKS with SPAN), else 0 |
| `x_min`, `x_max` | first and last x (binary64, 2.6 conversion for TICKS) with SPAN, else 0 |

- SPAN rules:
  - When SPAN is set, the span fields MUST equal the first and last sample exactly: `x_min` and `x_max` bit for bit
    what `owv_read` returns for indices 0 and `samples - 1` (TICKS: `tick_min`, `tick_max` are those ticks and the
    x fields their 2.6 conversion). Bounds, rounded or cached approximations MUST NOT be reported as a span.
  - SPAN MUST be clear when `samples` is 0.
  - SPAN MAY be clear when the exact values are not available without reading sample data (for example a format
    that indexes only rounded or tick-floored times for double-time signals). It SHOULD be set whenever the exact
    values are in data the plugin already holds after open.
  - When SPAN is clear, the host reads the first and last sample itself (two `owv_read` calls), and SHOULD do so
    only when it needs the span (verification item V3 in section 12).
- An ABI 1.0 host draws a STEP signal as linear. That is a known loss of 1.0 hosts; a plugin MUST NOT insert extra
  points to hide it (2.2).
- Errors: `OWV_E_ARG`.

### 10.5 `int owv_read_ticks(uint64_t handle, uint32_t index, uint64_t start, uint64_t count, int64_t *ticks, double *y, uint64_t *returned)`

`owv_read` for an analog signal with `time_kind` TICKS: the same points with exact integer time. `x` from
`owv_read` equals the 2.6 conversion of these ticks. Rules for `start`, `count` and `*returned` as `owv_read`.
Errors: as `owv_read`, plus `OWV_E_ARG` for a DOUBLE or digital signal (digital ticks come from `owv_read_events`).

### 10.6 Index by time

```
int owv_find_index_x(uint64_t handle, uint32_t index, double x, uint32_t side, uint64_t *found);
int owv_find_index_tick(uint64_t handle, uint32_t index, int64_t tick, uint32_t side, uint64_t *found);
```

`side` is `OWV_SIDE_LEFT` (0): `*found` = the first sample/change index whose time is `>=` the key; or
`OWV_SIDE_RIGHT` (1): the first whose time is `>` the key. If there is none, `*found = samples`. So
`[find(a, LEFT), find(b, RIGHT))` is the window `a <= t <= b`, and the value of a digital or STEP signal at time `t`
is element `find(t, RIGHT) - 1` (none when that is -1, 2.3).

- `owv_find_index_tick` works on TICKS signals (digital, or analog with `time_kind` TICKS) and compares integers
  exactly, in the signal's own timescale. A host holding a time in another timescale converts it with the
  ceil/floor rule of 2.6, never through a double.
- `owv_find_index_x` works on analog signals and compares the binary64 x that `owv_read` returns; on a TICKS analog
  signal that is the converted value. Comparison is IEEE numeric (`-0.0 == +0.0`). NaN `x` is `OWV_E_ARG`; +-inf
  are allowed.
- Results MUST equal a binary search over `owv_read` / `owv_read_events` / `owv_read_ticks` data. Unknown `side`,
  wrong time kind: `OWV_E_ARG`.

### 10.7 Paged signal list

```
int owv_signal_list(uint64_t handle, uint32_t first, uint32_t count, owv_signal *out, uint32_t *returned);
int owv_signal_names(uint64_t handle, uint32_t first, uint32_t count, char *buf, uint64_t capacity,
                     uint32_t *returned, uint64_t *needed);
```

- `owv_signal_list` fills `out[k]` exactly as `owv_signal_info(first + k)` would, `k < *returned`. Each `out[k]`
  is a 160-byte `owv_signal` whose `struct_size` the host set (the array stride is `sizeof(owv_signal)`, frozen).
- `owv_signal_names` writes the full names (2.4) of signals `first, first+1, ...` into `buf`, each followed by NUL,
  whole names only, until `count` names are written or the next name would not fit. `*returned` = names written,
  `*needed` = bytes written. If not even the first name fits: `OWV_E_BUFFER` with `*needed` = that name's length
  plus 1, `buf` unchanged.
- Both: `count` >= 1. `first >= signal count` gives `OWV_OK` and `*returned = 0`. When `first < signal count`,
  `*returned` is at least 1 and MAY be less than `count` (a plugin may bound the work of one call); the host
  continues at `first + *returned`. No state is kept between calls.
- Errors: `OWV_E_ARG`, `OWV_E_BUFFER` (names only).

### 10.8 `int owv_find_signals(uint64_t handle, uint64_t scope, const char *pattern, uint32_t flags, uint32_t start, uint32_t *indices, uint32_t capacity, uint32_t *returned, uint32_t *next)`

Signal indices whose full name (2.4, escaped form) matches `pattern`, without the host fetching every name.

- `scope` filter: `OWV_SCOPE_ROOT` (0) with no `OWV_MATCH_DIRECT` searches every signal. Otherwise only signals
  in the subtree of `scope` are candidates, or with `OWV_MATCH_DIRECT` only the signals directly in `scope`
  (10.10). A non-root `scope`, or `OWV_MATCH_DIRECT`, without `OWV_CAP_SCOPE`, or an unknown scope id, is
  `OWV_E_ARG`. The pattern still matches the full name, not a name relative to the scope.
- `flags`: the match mode in the low byte, `OWV_MATCH_GLOB` (0) or `OWV_MATCH_SUBSTRING` (1), plus
  `OWV_MATCH_ICASE` (0x100: ASCII letters compare case-insensitively; other characters exactly) and
  `OWV_MATCH_DIRECT` (0x200). Any other bit or mode is `OWV_E_ARG`.
- Glob: `*` matches any sequence (`.` included), `?` exactly one code point, `\c` the character `c` literally; every
  other character matches itself; the whole name must match. A trailing lone `\` or invalid UTF-8 is `OWV_E_ARG`.
  To match a literal `.` inside a component (escaped as `\.` in the name), write `\\\.`.
- Substring: the name contains `pattern` byte for byte (after ASCII folding with ICASE). The empty pattern matches
  every name.
- Pagination: the plugin examines indices `start, start+1, ...` in order and writes matching ones, ascending, to
  `indices` until `capacity` matches are written or it chooses to stop. `*returned` = matches written,
  `*next` = the first index not examined (signal count when done). When `start < signal count`, `*next > start`
  (progress is guaranteed); `*returned` MAY be 0. `start >= signal count` gives `OWV_OK`, `*returned = 0`,
  `*next = start`. No state is kept between calls; the host continues with `start = *next`.
- The union of all pages MUST equal the host matching every full name itself with these rules (and, with a scope
  filter, keeping those whose `owv_signal_scope` is in the subtree or equals `scope`).
- `capacity` >= 1. Errors: `OWV_E_ARG`.

### 10.9 Open diagnostics

```
int owv_diag_count(uint64_t handle, uint32_t *count);
int owv_diag_info(uint64_t handle, uint32_t index, owv_diag *out);
int owv_diag_text(uint64_t handle, uint32_t index, uint32_t field, char *buf, uint32_t capacity, uint32_t *needed);
```

What the plugin left out or changed while opening this handle. The list is fixed at open (empty is normal).

| `owv_diag` field | Contract |
|---|---|
| `effect` | `OWV_DIAG_OMITTED` (1): objects left out (2.7); `OWV_DIAG_LOSSY` (2): data shown with less detail than the file holds (2.3 state mapping, a kind degraded for this host); `OWV_DIAG_NOTE` (3): anything else worth showing (for example "file has 12 datasets; this view shows the first") |
| `code` | the `OWV_E_*` code that would describe it (`UNSUPPORTED`, `LIMIT`, ...) |
| `count` | number of objects this entry covers, >= 1. A plugin SHOULD aggregate (one entry for 200 000 enum signals) and keep the list under 1000 entries. |

`owv_diag_text` gives `field` `OWV_DIAG_SUBJECT` (0): the full name of the object, or empty for an aggregated
entry; `OWV_DIAG_MESSAGE` (1): a short UTF-8 reason. String pattern of 4.3. Errors: `OWV_E_ARG`, `OWV_E_BUFFER`.

### 10.10 Hierarchy (`OWV_CAP_SCOPE`)

```
int owv_scope_info(uint64_t handle, uint64_t scope, owv_scope *out);
int owv_scope_name(uint64_t handle, uint64_t scope, char *buf, uint32_t capacity, uint32_t *needed);
int owv_scope_children(uint64_t handle, uint64_t scope, uint32_t first, uint32_t count, uint64_t *scopes, uint32_t *returned);
int owv_scope_signals(uint64_t handle, uint64_t scope, uint32_t first, uint32_t count, uint32_t *indices, uint32_t *returned);
int owv_signal_scope(uint64_t handle, uint32_t index, uint64_t *scope);
```

Model:

- Scopes form a tree per handle. The root has id `OWV_SCOPE_ROOT` (0) and the empty name; every other scope has
  an opaque non-zero `uint64_t` id, stable for the life of the handle, and a non-empty component name.
- Sibling scopes have distinct names. Every listed signal is directly in exactly one scope.
- Names agree with 2.4: a signal's full name is the escaped names of its scope path below the root, then its own
  escaped leaf name, joined by `.` (a signal directly in the root has just its leaf name). Omitted signals (2.7)
  are in no scope and not counted. A scope MAY have no signals and no children.

Functions:

- `owv_scope_info` fills `owv_scope`: `parent` (0 for children of the root and for the root itself),
  `child_count` (direct child scopes) and `signal_count` (signals directly in the scope). Unknown id: `OWV_E_ARG`.
- `owv_scope_name`: the scope's own component name, **unescaped** (it may contain `.` and `\`), string pattern of
  4.3; the root gives the empty string.
- `owv_scope_children`: ids of the direct child scopes, in a fixed order the plugin chooses (SHOULD be file order).
  `owv_scope_signals`: indices of the signals directly in the scope, ascending. Both page with the rules of 10.7
  (`first >= total` gives `OWV_OK` and 0; at least 1 while `first < total`; MAY return fewer; no state between
  calls; `count >= 1`).
- `owv_signal_scope`: the scope of signal `index` (`OWV_SCOPE_ROOT` for one directly in the root).
- Consistency, checked by conformance: walking the tree from the root reaches every listed signal exactly once,
  and the full names rebuilt from it equal `owv_signal_name`.

### 10.11 Reserved: complex data, several datasets and sweeps

Only names, bits and shapes are fixed here, so these can be added later without changing anything above. Their
full contracts come in a later revision.

- **Complex (`OWV_CAP_COMPLEX`)**: `OWV_KIND_COMPLEX` (3) in `owv_signal_ex.kind`, read with
  `owv_read_complex(handle, index, start, count, double *x, double *re, double *im, uint64_t *returned)`. Listed only
  for a host that set the bit in host caps (10.1). Envelope, find and ticks reads keep working on x.
- **Several datasets and sweeps (`OWV_CAP_DATASETS`)**: a file is a list of datasets (an analysis, or one point of
  a parametric sweep); each has its own axis and signals. The handle from `owv_open` shows dataset 0.
  `owv_dataset_count(h, &n)` and `owv_dataset_info(h, k, owv_dataset *)` describe them;
  `owv_dataset_param(h, k, p, ...)` gives the sweep parameters (name, value) of dataset `k`;
  `owv_open_dataset(h, k, &child)` returns a **new reader handle** for dataset `k`, on which every function of
  sections 6, 7 and 10 works unchanged. The host closes children before their parent; closing a parent with open
  children is `OWV_E_ARG`. Signals of the same full name in sibling sweep datasets are the same quantity. No host
  caps gating is needed: a 1.0 host sees dataset 0, and the plugin SHOULD add a NOTE diagnostic saying so.
  (This replaces the earlier reserved name `owv_select_dataset`: a "current dataset" state would break 4.7.)

### 10.12 Deferred and out of scope

Deferred (proposed in review, no bit or name assigned yet; each would be bit + symbol within ABI 1): digital
envelope or transition count; full 9-state / strength encoding (host-caps gated); search filters by kind, width or
"may change in [t0, t1]"; I/O counters in diagnostics; a scope kind (module, function, ...).

Out of ABI 1 entirely (would need ABI 2): callbacks, cancel of a running call, plugin-owned or zero-copy memory,
a changed meaning of any 1.0 function or struct.

## 11. Versioning and compatibility

- `OWV_ABI_VERSION` changes only for a breaking change: a changed meaning, a removed function, a changed 1.0
  struct. A host refuses a plugin with another value (manifest or `owv_info`) and names both numbers.
- Additive changes stay in version 1: new optional functions, new capability bits, new structs, fields appended
  behind `struct_size` to structs introduced in 1.1 or later, new result codes only if the host already maps
  unknown codes to `OWV_E_INTERNAL`.
- "1.1" is a revision name of this document, not a number in the binary. Features are discovered by bit + symbol.

| Host \ plugin | 1.0 plugin | 1.1 plugin |
|---|---|---|
| 1.0 host (OWV 0.1.x) | full | works as 1.0: dataset 0 only, no complex signals, STEP drawn linear, short names, x as rounded doubles, diagnostics unseen |
| 1.1 host | full; 1.1 paths fall back (chunked `owv_read`, bisection by reads, per-index listing, host-side search) | full |

## 12. Conformance checks

The checker `python -m openwaveviewer.native.check` is the test plan for this contract. For 1.1, every "MUST equal"
rule above (envelope, find, list, search, ticks) is checked by comparing the feature's answer with the same answer
computed by the host from the 1.0 calls. `native/samples/owvtest/` is a reader and writer that passes it.

Required 1.1 checks beyond that:

- Time conversion: every golden vector of 2.6 bit for bit, in the host and in any plugin that reports converted
  doubles (`tick_seconds`, TICKS x, span x).
- Short names: the rule of 2.4, including full names of exactly 127 and 128 bytes, names ending in `~digits`, and
  a cut that would split a multi-byte code point or an escape.
- Scope: the consistency rule of 10.10; search with a scope filter equals the host's own filtered match.
- Envelope: slices mixing `-0.0` and `+0.0`, and all-NaN slices.
- SPAN: when set, equal to the first and last `owv_read` samples bit for bit.

Verification items (performance, measured on a real plugin with at least 1 M signals before the host adopts the
feature; not conformance failures):

| # | Item | What to measure |
|---|---|---|
| V1 | Signal count and diagnostics are fixed at open (2.7, 10.9), so a plugin that omits signals scans its whole signal table at open and remaps indices | open time and memory at 1 M signals, with and without omissions |
| V2 | Search matches the escaped full name; a plugin that stores unescaped paths prefilters and re-checks candidates | time of a full 1 M-name search per pattern class (substring, glob, ICASE, scope-filtered) against the 60 s call limit and an interactive target |
| V3 | SPAN may be clear (10.4), costing two reads per signal | host fetches spans only when needed; time to show the first N signals |
| V4 | Exact conversion beyond the fast path (2.6) | cost of the wide-arithmetic path per sample in `owv_read` of a TICKS signal |
| V5 | Scope paging (10.10) | time to expand a scope with 100 k children or signals |

## 13. Known deviations of the current OWV code (2026-11-26)

| Where | Deviation | Effect |
|---|---|---|
| OWV host | Accepts a short non-zero `*returned` mid-signal and continues; refuses 0 | stricter rule in 6 is safe |
| OWV host | A negative `owv_sniff` value is treated as "no sniff" (score 50) | return 0 .. 100 only |
| OWV host | Refuses the whole file when one signal exceeds 400 M samples (2.7 asks per signal) | until the host implements 1.1 |
| OWV host | Sends the whole signal list in the open reply (2.5) | many-signal files are slow or fail; 10.7 is the fix |
| OWV host | Does not call any 1.1 function, checks digital by symbol + manifest rather than bit + symbol, does not refuse duplicate names, treats escaped names as plain text | 1.1 features unused for now |
| `owvtest` sample | Checks `struct_size` only in `owv_get_info`, not for `owv_signal`/`owv_axis`/`owv_signal_ex` | fix when the checker lands |
| `owvtest` sample | Opens paths with `fopen`, so non-ASCII paths fail on Windows | teaching sample only |

## 14. License

This specification and `native/include/owv_plugin.h` are part of OpenWaveViewer and licensed under the Apache
License 2.0 (`LICENSE`, `NOTICE`). The license text says what applies when you use or redistribute either file. The
`license` string a plugin reports is display text; the host does not judge it.

## 15. Revision history

Revisions 1-3 were drafts. Revision 4 froze ABI 1.1 without changing it: from there on a change follows section
11 (additive only within ABI 1) and gets its own row here.

| Revision | Change |
|---|---|
| 1 | ABI 1.0 written down; 1.1 draft: host caps, long names, envelope |
| 2 | exact rational timescale, meta, ticks read, find index, paged list, search, diagnostics, name escaping, state mapping, dataset child handles |
| 3 | SCOPE contract; scope filter on search (`owv_find_signals` gains `scope`, new flag `OWV_MATCH_DIRECT`); collision-free short-name rule; exact conversion algorithm and golden vectors; SPAN conditions; `-0.0`/`+0.0` rule; verification items V1-V5; optional features deferred (10.12) |
| 4 | **Status only: ABI 1.1 frozen.** No declaration, rule, value or struct changed since revision 3: this file changed only in its status line, the section 1/10/12 wording, the "draft" status words and this table; in `owv_plugin.h` only seven comments lose the word "draft". Basis: the host, the SDK and the conformance checker found no defect in revision 3, and the checker passed with no failing check on four compilers |
