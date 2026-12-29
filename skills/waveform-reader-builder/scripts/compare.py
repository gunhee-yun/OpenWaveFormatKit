#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a reader's canonical JSONL output with a reference: another JSONL file, or a CSV exported by the original tool.

EXIT CODES (one table for every mode; the last line of every run says "exit code N" for the code it exits with)
  0  the complete check passed: two JSONL files, every sample of every signal identical (MATCH), or --expect-error with the input file and the reader
     library given and the record fits both (PASS). Nothing else exits 0.
  1  a difference (DIFFERENT); with --require-full also a JSONL result that did not cover every sample
  2  invalid input or usage
  3  nothing contradicts, nothing is proven: a CSV against a reader (CONSISTENT), a JSONL comparison that did not cover every
     sample (PARTIAL_MATCH), --expect-error without the input file and the reader library given

    python compare.py EXPECTED.jsonl ACTUAL.jsonl            the complete check: exact comparison, reports the first differing sample
    python compare.py run1.csv ACTUAL.jsonl                  the quick check against numbers from the original tool (.csv or .tsv; --csv for any other name)
    python compare.py --expect-error CORRUPT,UNSUPPORTED ACTUAL.jsonl [INPUT [LIBRARY]]   a damaged file must be refused cleanly; with the
        INPUT file (the file that was dumped) the record must be about exactly that file's bytes (size, sha256; the name only gets a note), and
        with the reader LIBRARY too (the .dll/.so that was used) the record must have been made by exactly that library (its sha256): a record
        from an older run of a changed reader fails; without them the result is exit 3 and says what was not checked
    add --require-full to a JSONL comparison or to --expect-error: a result that is not complete (exit 3) then exits 1

JSONL against JSONL (full data, or hashes, on both sides) is the complete check. MATCH = every sample of every signal was compared (sample by
sample, or by sha256 when a side holds no sample data): exit 0. DIFFERENT = something differs: exit 1. PARTIAL_MATCH = no difference found, but
not everything was compared: a JSONL signal with a preview (fewer data points than samples), an "unsupported" line, two refusals (only their
codes), or a file with no signal: exit 3.

CSV check (EXPECTED ends in .csv or .tsv): a quick way to catch a wrong reader against numbers from the original tool. Every CSV point has to
be explained by the reader's samples: some reader sample, or the line between two neighbouring samples, lies within the digits the CSV cell
prints (and your tolerances), in time and in value. A point that nothing explains makes the result DIFFERENT (exit 1) and the first differences
are listed. When every point is explained the result is CONSISTENT (exit 3): nothing contradicts the reader. That is not a proof: a CSV holds only
some points of a signal, with rounded digits, so a wrong reader can be consistent too. For a full check, dump the reference with a trusted reader
and compare JSONL to JSONL. --require-full has no meaning for a CSV and is refused there.
One header row; delimiter comma, semicolon or tab; UTF-8 with or without a byte order mark. Layouts: "shared" = one x column then one column per
signal; "pairs" = an x,y column pair per signal (blank cells at the end of shorter pairs are fine). If the file does not show the layout,
pass --layout shared|pairs (a column that merely looks like time does not decide it).
  * A column is compared with a signal only when its WHOLE header is exactly that signal's name: the full path "a.b.c" or the slash path "a/b/c"
    (case and spaces count; "v(out)" is not "out", "out [V]" is not "out"). --map "CSV HEADER=signal name" or --map "CSV HEADER=#index" names the
    signal of one column. One ending is looked past: "name (unit)", when no signal is called by the whole header, the unit in the parentheses is the
    reader's unit of the one signal called "name", and a note says so (two signals called "name": exit 2). Nothing else is read out of a header:
    no "v(...)" wrapper, no " X" / " Y" ending. A column that fits no signal or
    more than one, a column of a signal without samples, an extra column and a column whose x values are not the reader's sample times (below)
    are printed as "not compared" and counted in the result; they are not a difference. Two columns for one signal are both compared. If no
    column is compared at all the result is exit 2 and says what to pass. The x column is matched against nothing: the axis name is not compared.
  * The tool reads no unit. The CSV is taken to be in the reader's unit; if it is not, say so: --x-scale F and --y-scale F (default 1) multiply
    the CSV x and values by F (ns CSV, s reader: --x-scale 1e-9; mV CSV, V reader: --y-scale 0.001). Without them nothing is converted.
  * The window of a CSV point is its x plus or minus half of the last digit printed in THAT x cell (plus --time-tol, plus rounding noise: a few
    units of the last place of the larger of that x and the median reader x). A CSV x with no reader sample in its window is no reader sample
    time (another time grid: a CSV with its own points, a sample the reader lost or moved, a unit that is not the reader's): the tool does not know
    which, so the whole column is "not compared" with the first and the last such point named. Export the CSV on the reader's own sample times, or
    dump the reference with a trusted reader and compare JSONL to JSONL.
  * Precision of the time: a row whose window is wider than a quarter of the reader's sample spacing there (the smaller interval next to the nearest
    sample; samples at one x count as one place) is not compared: with so few digits the x does not say which sample it is, and a wrong value
    could hide on the line between samples. This is what a time printed with %g does (0.001 prints one digit: a window of 0.0005) or a time in whole
    units far above the spacing. Such rows are counted in the result; a column with no row left is not compared and, if no column is, exit 2 says to
    export the time column with more digits.
  * The value of a point is explained when the reader takes it somewhere inside the window: at one of its samples, or on the line between two
    neighbours (linear), or as the held value (step), within half of the last digit printed in THAT y cell plus --abs-tol plus --rel-tol times
    |value|. Samples at one x (a jump stored as two samples) each count, and for a step signal so does the value held just before the first
    sample inside the window (an edge may be written as two rows). A reader value that is nan or infinite explains nothing. A point that
    nothing explains makes the result DIFFERENT (exit 1).
  * The digit of a number is the last one printed: "1.8" stands for 1.75 .. 1.85, "100" for 99.5 .. 100.5, "1e-09" for 0.5e-09 .. 1.5e-09;
    a zero in exponent form ("0.000000e+00") is an exact zero.
  * In a semicolon or tab CSV a comma is the decimal mark only when some cell uses one; a file that writes some numbers with a comma and
    some with a dot is refused until --decimal point|comma says which (the other mark is then only a thousands mark in groups of three).
The result says how many CSV points and reader samples there were, the largest time and value allowance, and what was left out.
--abs-tol A, --rel-tol R and --time-tol T are for an exporter that rounded more than its digits show (finite numbers, 0 or more). --rel-tol is a
FRACTION of the CSV value (0.01 = 1 %); 1 or more is refused unless --allow-wide-tol is also given, and so is an --abs-tol/--rel-tol/--time-tol as wide as
the whole range of a column's values (of the time axis). --abs-tol and --time-tol are in the CSV's unit (the reader's unit unless --x-scale/--y-scale
say otherwise); --abs-tol and --rel-tol do not apply to time. As soon as one is given the RESULT line states it and the allowance at a typical value.
The first line printed names the reader file, its size and when it was last written (a failed dump.py leaves an old file behind).
--signals A,B limits the comparison to those columns (a column header, a signal path or #index; a name that fits more than one column or signal is an
error; the result line says how many were left out).
INVALID (exit 2): a non-numeric cell, a value that is not finite after --x-scale/--y-scale, no column compared at all, reader data that is missing
or cut short (use dump.py without --no-data), a --time-tol, --abs-tol or --rel-tol as wide as the whole range. A difference (exit 1) is a CSV
point that nothing the reader holds explains in a row whose x is a reader sample time printed with enough digits, or a reader file that is malformed or is a refusal.

Python standard library only. Files may start with a UTF-8 byte order mark. An ACTUAL stream whose lines are valid JSON but not valid canonical
JSONL is a difference (exit 1); a file that cannot be read or is not JSON, or an EXPECTED file that is not valid canonical JSONL, is exit 2.

Both streams are checked before they are compared (references/canonical-jsonl.md):
  * a refusal is exactly ONE error line and nothing else; otherwise the first line is the single "file" line, followed by
    "signal" / "unsupported" lines whose indexes 0..signals-1 each appear once; an error line after the header fails;
  * every required field is present with the right type and an allowed value (kind analog, width 1, interp linear or step, time double,
    ts null; error codes NOT_OURS CORRUPT IO UNSUPPORTED LIMIT BUFFER ARG INTERNAL); sha256 is 64 hex digits; an invalid file is never a
    match, and its message names the file, the line and the field;
  * "data" is optional; its x values are finite numbers that never decrease. When it holds ALL samples it must hash to the stated sha256; when it holds fewer than "samples"
    points it is a preview and is only compared over the points both sides have. A side without "data" (hash only,
    e.g. dump.py --no-data) is compared by sha256 alone.
Compared per signal: name (component list), kind, width, unit, interp, time, ts, samples, sha256, and every sample both
sides carry, exactly (same bits; NaN equals NaN; no tolerance on purpose: if the stored value is not what you expect,
decide why before you accept a difference).
"""
import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import os
import re
import statistics
import struct
import sys
import time

EXIT_OK, EXIT_DIFFERENT, EXIT_INVALID, EXIT_INCOMPLETE = 0, 1, 2, 3  # the exit-code table at the top of this file
EXIT_TEXT = {0: "the complete check passed", 1: "a difference", 2: "invalid input or usage", 3: "nothing contradicts, nothing is proven"}

FIELDS = ("name", "kind", "width", "unit", "interp", "time", "ts", "samples", "sha256")
TYPES = ("file", "signal", "unsupported", "error")
SPECIAL = ("nan", "inf", "-inf")
NAN_CANON = struct.pack("<Q", 0x7FF8000000000000)
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def die(msg):
    print(msg, file=sys.stderr)
    sys.exit(EXIT_INVALID)


class Lines(list):
    """The parsed lines of one JSONL file, remembering the file name and each line's number in the file."""
    src = "stream"
    nums = None


def load(path):
    def bad_constant(tok):
        raise ValueError(f"bare {tok} is not JSON here (write non-finite y values as \"nan\", \"inf\" or \"-inf\")")
    lines = Lines()
    lines.src, lines.nums = path, []
    try:
        with open(path, encoding="utf-8-sig") as f:
            for n, ln in enumerate(f, 1):
                if ln.strip():
                    try:
                        lines.append(json.loads(ln, parse_constant=bad_constant))
                        lines.nums.append(n)
                    except ValueError as e:
                        hint = " (if this file is a CSV: CSV mode needs a name ending in .csv or .tsv, or add --csv)" if n == 1 and not ln.lstrip().startswith("{") else ""
                        die(f"compare: cannot read {path}: line {n}: {e}{hint}")
    except RecursionError:
        die(f"compare: cannot read {path}: the JSON is nested too deeply to be a canonical stream")
    except UnicodeDecodeError as e:
        with open(path, "rb") as f:
            head = f.read(2)
        hint = " (the file is UTF-16: PowerShell '>' does that; write it with dump.py --out FILE)" if head in (b"\xff\xfe", b"\xfe\xff") else ""
        die(f"compare: cannot read {path}: not UTF-8 text{hint}: {e}")
    except OSError as e:
        die(f"compare: cannot read {path}: {e}")
    if lines and isinstance(lines[0], dict) and lines[0].get("type") == "view":
        die(f"compare: {path} is a view (dump.py --signal/--x-from/--x-to), a part of the file only; compare a full dump")
    return lines


def is_int(v, lo=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= lo


def is_num(v, special=True):
    """A finite JSON number (an int beyond the double range is refused), or for y one of "nan", "inf", "-inf"."""
    if isinstance(v, str):
        return special and v in SPECIAL
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(float(v))
    except OverflowError:
        return False


def as_float(v):
    return float(v)  # also parses the strings "nan", "inf", "-inf"


def same_bits(a, b):
    a, b = as_float(a), as_float(b)
    if a != a and b != b:
        return True
    return struct.pack("<d", a) == struct.pack("<d", b)


def stream_hash(data):
    h = hashlib.sha256()
    for x, y in data:
        y = as_float(y)
        h.update(struct.pack("<d", as_float(x)) + (NAN_CANON if y != y else struct.pack("<d", y)))
    return h.hexdigest()


EMPTY_SHA = hashlib.sha256(b"").hexdigest()
ALLOWED = {"kind": ("analog",), "interp": ("linear", "step"), "time": ("double",)}  # references/canonical-jsonl.md
CODES = ("NOT_OURS", "CORRUPT", "IO", "UNSUPPORTED", "LIMIT", "BUFFER", "ARG", "INTERNAL")


def check_signal(e, errs, tag):
    """Validate one signal line; append problems to errs, each naming the field (tag = file, line and signal)."""
    name = e.get("name")
    if not (isinstance(name, list) and name and all(isinstance(c, str) for c in name)):
        errs.append(f"{tag}: field name must be a non-empty list of strings")
    for k in ("kind", "interp", "time"):
        v = e.get(k)
        if not isinstance(v, str):
            errs.append(f"{tag}: field {k} must be a string")
        elif v not in ALLOWED[k]:
            errs.append(f"{tag}: field {k} is {v!r}; the canonical form allows only {' or '.join(map(repr, ALLOWED[k]))}")
    if not isinstance(e.get("unit"), str):
        errs.append(f"{tag}: field unit must be a string")
    if not (is_int(e.get("width"), 1) and e["width"] == 1):
        errs.append(f"{tag}: field width must be 1 (the canonical form holds analog signals of width 1)")
    if "ts" not in e:
        errs.append(f"{tag}: field ts is missing (use null)")
    elif e["ts"] is not None:
        errs.append(f"{tag}: field ts is {e['ts']!r}; the canonical form allows only null")
    n = e.get("samples")
    if not is_int(n):
        errs.append(f"{tag}: field samples must be a non-negative integer")
    sha = e.get("sha256")
    if not (isinstance(sha, str) and HEX64.match(sha)):
        errs.append(f"{tag}: field sha256 must be 64 lowercase hex digits")
    if "data" in e:
        d = e["data"]
        if not (isinstance(d, list) and all(isinstance(p, list) and len(p) == 2 and is_num(p[0], False) and is_num(p[1]) for p in d)):
            errs.append(f"{tag}: field data must be a list of [x, y] pairs: x a finite number, y a number or \"nan\"/\"inf\"/\"-inf\"")
        elif any(b[0] < a[0] for a, b in zip(d, d[1:])):
            errs.append(f"{tag}: field data: x goes backwards at sample {next(i + 1 for i, (a, b) in enumerate(zip(d, d[1:])) if b[0] < a[0])}")
        elif is_int(n) and len(d) > n:
            errs.append(f"{tag}: field data has {len(d)} points but samples is {n}")
        elif is_int(n) and len(d) == n and isinstance(sha, str) and stream_hash(d) != sha:
            errs.append(f"{tag}: field data holds all {n} samples but does not hash to its sha256")
    if is_int(n) and n == 0 and isinstance(sha, str) and sha != EMPTY_SHA:  # with or without a data field: no samples means no bytes
        errs.append(f"{tag}: field samples is 0 but sha256 is not the SHA-256 of zero bytes ({EMPTY_SHA})")


def validate(lines):
    """Return (kind, errors, info): kind is 'refusal' or 'file'; info has 'head' and 'entries' {i: line}."""
    errs, entries, head = [], {}, None
    src = getattr(lines, "src", "stream")
    nums = getattr(lines, "nums", None) or list(range(1, len(lines) + 1))

    def at(k):
        return f"{src}: line {nums[k]}"
    if not lines:
        return "file", [f"{src}: the file has no lines"], {"head": None, "entries": {}}
    for k, ln in enumerate(lines):
        if not (isinstance(ln, dict) and ln.get("type") in TYPES):
            errs.append(f"{at(k)}: not an object with a field type of file, signal, unsupported or error")
    if errs:
        return "file", errs, {"head": None, "entries": {}}
    if lines[0]["type"] == "error":
        code = lines[0].get("code")
        if code not in CODES:
            errs.append(f"{at(0)}: field code is {code!r}; it must be one of {', '.join(CODES)}")
        if "message" in lines[0] and not isinstance(lines[0]["message"], str):
            errs.append(f"{at(0)}: field message must be a string")
        if len(lines) != 1:
            errs.append(f"{src}: a refusal is exactly one error line, but the file has {len(lines)} lines (line {nums[1]} is the first extra one)")
        return "refusal", errs, {"head": lines[0], "entries": {}}
    if lines[0]["type"] != "file":
        errs.append(f"{at(0)}: the first line must be the file line (or a single error line for a refusal)")
    for k, ln in enumerate(lines):
        t = ln["type"]
        if t == "error":
            errs.append(f"{at(k)}: an error line inside a successful stream (the reader failed midway or output was appended)")
        elif t == "file":
            if k:
                errs.append(f"{at(k)}: a second file line")
            elif head is None:
                head = ln
        else:
            i = ln.get("i")
            if not is_int(i):
                errs.append(f"{at(k)}: field i of the {t} line must be a non-negative integer")
            elif i in entries:
                errs.append(f"{at(k)}: field i is {i}, which an earlier line already has")
            else:
                entries[i] = ln
            tag = f"{at(k)}: signal {i}"
            if t == "signal":
                check_signal(ln, errs, tag)
            elif not isinstance(ln.get("reason"), str):
                errs.append(f"{tag}: field reason must be a string")
    if head is not None:
        ax = head.get("axis")
        if not (isinstance(ax, dict) and isinstance(ax.get("name"), str) and isinstance(ax.get("unit"), str)):
            errs.append(f"{at(0)}: field axis must be {{\"name\": str, \"unit\": str}}")
        n = head.get("signals")
        if not is_int(n):
            errs.append(f"{at(0)}: field signals must be a non-negative integer")
        elif len(entries) != n or max(entries, default=-1) >= n:  # count first: n comes from an unchecked file
            errs.append(f"{at(0)}: field signals is {n} but {src} has {len(entries)} signal/unsupported lines (field i must be 0..{n - 1}, each once)")
    else:
        errs.append(f"{src}: there is no file line")
    return "file", errs, {"head": head, "entries": entries}


def first_diff(e, a):
    for i, (pe, pa) in enumerate(zip(e, a)):
        if not (same_bits(pe[0], pa[0]) and same_bits(pe[1], pa[1])):
            return f"sample {i}: expected (x={pe[0]}, y={pe[1]}) got (x={pa[0]}, y={pa[1]})"
    return None


def largest_jsonl(ei, ai):
    """One line: the largest |x| and |y| difference over every sample that both sides carry."""
    best = {"x": (0.0, None), "y": (0.0, None)}
    points = odd = 0
    for i, e in ei["entries"].items():
        a = ai["entries"].get(i)
        if not (a and isinstance(e.get("data"), list) and isinstance(a.get("data"), list)):
            continue
        for pe, pa in zip(e["data"], a["data"]):
            try:
                pairs = [(axis, as_float(pe[c]), as_float(pa[c])) for c, axis in enumerate("xy")]
            except (TypeError, ValueError, OverflowError, IndexError, KeyError):
                continue  # malformed data is reported by the validation
            points += 1
            for axis, u, v in pairs:
                if math.isfinite(u) and math.isfinite(v):
                    if abs(u - v) > best[axis][0]:
                        best[axis] = (abs(u - v), f"signal {i} {esc_name(e['name'])} at expected x={pe[0]}")
                elif not same_bits(pe[axis == "y"], pa[axis == "y"]):
                    odd += 1
    if not points:
        return "largest difference: not measured (no sample that both sides carry as data)"
    parts = [f"{axis} {d!r}" + (f" ({where})" if where else "") for axis, (d, where) in best.items()]
    note = f"; {odd} value(s) differ where one side is nan or infinite" if odd else ""
    return f"largest difference: {', '.join(parts)}; {points} samples with data on both sides{note}"


def coverage(ei, ai):
    """(signals compared sample by sample, signals compared by hash, reasons why something was not fully compared).

    sample by sample: both sides carry all samples. by hash: no side carries a partial preview, so the sha256 over all samples
    (taken from the independent expected file) decided. A preview (some but not all samples) or an unsupported line is partial."""
    by_sample = by_hash = 0
    partial = []
    for i in sorted(ei["entries"]):
        e, a = ei["entries"][i], ai["entries"].get(i)
        if e["type"] == "unsupported":
            partial.append(f"signal {i} is marked unsupported")
            continue
        n = e.get("samples")
        full = [isinstance(x.get("data"), list) and len(x["data"]) == n for x in (e, a)]
        shown = [len(x["data"]) if isinstance(x.get("data"), list) else None for x in (e, a)]
        if all(full):
            by_sample += 1
        elif any(sh is not None and sh < n for sh in shown):
            partial.append(f"signal {i} {esc_name(e['name'])} only a preview ({min(sh for sh in shown if sh is not None)} of {n} points)")
        else:
            by_hash += 1
        if e.get("shortened") is True or a.get("shortened") is True:  # equal P~index says nothing about what follows P
            partial.append(f"signal {i} {esc_name(e['name'])} has a shortened name: its full name was not compared")
    if not by_sample and not by_hash and not partial:
        partial.append("no signal was compared (the expected file lists none)")  # a comparison of nothing is never complete
    return by_sample, by_hash, partial


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def expect_error(want, act, inp=None, lib=None):
    """A damaged file must be refused with one of the codes. A record made by dump.py names the input it is about (size, sha256 of its bytes) and the
    reader library that refused it (sha256); with the input file given it is checked against it, and with the library given too against that: a record
    left by another file, or by another build of the reader, fails. What this cannot know: a record written by hand, or by a reader that lies."""
    kind, errs, info = validate(act)
    if kind != "refusal" or errs:
        first = json.dumps(act[0])[:200] if act else "nothing"
        why = "; ".join(errs) if kind == "refusal" else f"got: {first}"
        print(f"FAIL expected a clean refusal with one of {sorted(want)}, {why}")
        return EXIT_DIFFERENT
    if info["head"]["code"] not in want:
        print(f"FAIL expected a refusal with one of {sorted(want)}, got {info['head']['code']}")
        return EXIT_DIFFERENT
    bound = info["head"].get("input")
    full = inp is not None and lib is not None
    if inp is None:
        why = "NOT checked against the input: this record may be about another file; give the input file as the third argument"
    else:
        try:
            have = {"size": os.path.getsize(inp), "sha256": file_hash(inp)}
        except OSError as e:
            print(f"compare: cannot read the input {inp}: {e.strerror or e}")
            return EXIT_INVALID
        if not (isinstance(bound, dict) and all(k in bound for k in have)):
            print(f"FAIL the record does not say which input it is about (an older dump.py, or the reader failed part way), so it cannot be tied to {inp}; dump it again to a new --out name")
            return EXIT_DIFFERENT
        bad = [f"{k} {bound[k]!r} in the record, {have[k]!r} for {inp}" for k in have if bound[k] != have[k]]
        if bad:
            print(f"FAIL the record is about another input ({'; '.join(bad)}): it is stale or belongs to another file")
            return EXIT_DIFFERENT
        why = f"checked against the input: size and sha256 {have['sha256'][:12]}... are the ones in the record"
        if str(bound.get("name", "")).lower() != os.path.basename(inp).lower():
            why += f" (the record calls it {bound.get('name')!r}: only the name differs, the bytes are the same)"
        if lib is not None:
            try:
                lh = file_hash(lib)
            except OSError as e:
                print(f"compare: cannot read the reader library {lib}: {e.strerror or e}")
                return EXIT_INVALID
            rd = info["head"].get("reader")
            if not (isinstance(rd, dict) and isinstance(rd.get("sha256"), str)):
                print(f"FAIL the record does not say which reader library made it (an older dump.py), so it cannot be tied to {lib}; dump it again to a new --out name")
                return EXIT_DIFFERENT
            if rd["sha256"] != lh:
                print(f"FAIL the record was made by another reader library (sha256 {rd['sha256'][:12]}... in the record, {lh[:12]}... for {lib}): the reader changed after this record was written; dump again to a new --out name")
                return EXIT_DIFFERENT
            why += f"; and made by the reader library {os.path.basename(lib)} (sha256 {lh[:12]}...)"
        else:
            why += "; NOT checked against the reader library: this record may come from an older build of the reader; give the library as the fourth argument"
    print(f"{'PASS' if full else 'INCOMPLETE'} refused with {info['head']['code']}: {info['head'].get('message', '')} ({why})")
    return EXIT_OK if full else EXIT_INCOMPLETE


# ---------------------------------------------------------------- CSV mode
NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d{1,5})?$")
XLIKE = re.compile(r"^(time|t|x|freq\w*|sweep|index)\d*$", re.I)
class CsvError(Exception):
    """The CSV cannot be used as an expected file (exit 2)."""


class Row(list):
    """The cells of one CSV row and the number of its line in the file."""
    line = 0


def axis_stem(name, tok):
    """'v(out) X' -> 'v(out)' for tok 'x'; None when the name does not end in a separate X (or Y)."""
    if len(name) > 300:
        return None
    m = re.match(r"^(.*?)(?:[\s_.:-]+|(?<=\)))" + tok + r"$", name.strip(), re.I)
    return m.group(1).strip() if m and m.group(1).strip() else None


THOUSANDS = {"point": re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d*)?([eE][+-]?\d+)?$"), "comma": re.compile(r"^[+-]?\d{1,3}(\.\d{3})+(,\d*)?([eE][+-]?\d+)?$")}


def parse_cell(text, decimal_comma):
    """With --decimal given ("point" or "comma") only that mark is a decimal mark; the other one is a thousands mark in groups of three
    (1,800 = 1800 with point; 1.800 = 1800 with comma) and anything else with it ("1,5" with point, "1.5" or "2.5e-3" with comma) is not a number.
    (value, half) or None when the text is not a plain number. half = half of the last digit THIS cell prints: 0.5e-3 for
    "1.800", 0.05e-3 for "1.8e-3", 0.5 for "100" (an exporter that rounds to whole numbers prints it), 0.5e6 for "1e+06". A zero in
    exponent form ("0.000000e+00") is an exact zero. Nothing is read from the other cells of the column."""
    t = text.strip()
    if decimal_comma in ("point", "comma"):
        other = "," if decimal_comma == "point" else "."
        if other in t:
            if not THOUSANDS[decimal_comma].match(t):
                return None
            t = t.replace(other, "")
        if decimal_comma == "comma":
            t = t.replace(",", ".")
    elif decimal_comma and "," in t and "." not in t:
        t = t.replace(",", ".")
    m = NUMBER.match(t)
    if not m:
        return None
    v = float(t)
    if not math.isfinite(v):
        return None
    mant, exp = m.group(1), m.group(2)
    if exp is not None and v == 0:
        return v, 0.0  # a zero in exponent form is an exact zero: the exponent says nothing about a resolution
    dec = len(mant.split(".")[1]) if "." in mant else 0
    try:
        return v, 0.5 * 10.0 ** ((int(exp[1:]) if exp else 0) - dec)
    except OverflowError:
        return None


def read_csv_table(path, decimal=None):
    try:
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise CsvError(f"cannot read {path} as UTF-8 text: {e}")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    try:
        counts = {d: len(next(csv.reader([first], delimiter=d))) for d in (",", ";", "\t")}
    except csv.Error:
        raise CsvError(f"the header row is longer than {csv.field_size_limit()} characters without one of the delimiters (a header cell, or the whole row for the delimiter that is not used): this tool cannot read it")
    best = max(counts.values())
    winners = [d for d, c in counts.items() if c == best]
    if best < 2:
        raise CsvError("the header row has fewer than 2 columns (the delimiter must be a comma, semicolon or tab)")
    if len(winners) > 1:
        raise CsvError(f"cannot tell the delimiter ({' or '.join(repr(d) for d in winners)} give {best} columns); remove the ambiguity from the header row")
    rows = []
    try:
        rd = csv.reader(io.StringIO(text, newline=""), delimiter=winners[0])
        for r in rd:
            if any(c.strip() for c in r):
                rows.append((rd.line_num, r))  # the line number in the FILE: blank lines count
    except csv.Error as e:
        raise CsvError(f"cannot read the CSV: {e} (a cell longer than {csv.field_size_limit()} characters is not a number)")
    if not rows:
        raise CsvError("the CSV is empty")
    header = [c.strip() for c in rows[0][1]]
    body = []
    for line, r in rows[1:]:
        if len(r) > len(header) and any(c.strip() for c in r[len(header):]):
            raise CsvError(f"line {line}: the row has more cells than the header row")
        row = Row([c.strip() for c in r][:len(header)] + [""] * (len(header) - len(r)))
        row.line = line
        body.append(row)
    if not body:
        raise CsvError("the CSV has a header row but no data rows")
    delim = winners[0]
    mark = ","
    if delim == "," and decimal == "comma":
        raise CsvError("--decimal comma: a comma-delimited file cannot use the comma as its decimal mark")
    if delim != ",":  # a comma is the decimal mark in such a file only when some cell says so; a dot-only file is read with the dot
        if decimal:
            mark = "," if decimal == "comma" else "."
        else:
            comma_at = next((r.line for r in body for c in r if re.match(r"[+-]?\d+,\d", c)), None)
            dot_at = next((r.line for r in body for c in r if re.match(r"[+-]?\d*\.\d", c)), None)
            if comma_at and dot_at:
                raise CsvError(f"the CSV mixes both decimal marks: line {comma_at} writes a number with a comma (1,5), line {dot_at} with a dot (1.5); "
                               "a dot may be a thousands separator there, so the values cannot be read: export with one convention, or say which with --decimal point|comma")
            mark = "," if comma_at else "."
            dotted = [c for r in body for c in r if re.match(r"[+-]?\d*\.\d", c)]
            commaed = [c for r in body for c in r if re.match(r"[+-]?\d+,\d", c)]
            for m_, cells_, pat in (("dot", dotted, r"[+-]?[1-9]\d{0,2}(\.\d{3})+"), ("comma", commaed, r"[+-]?[1-9]\d{0,2}(,\d{3})+")):
                if cells_ and (m_ == "dot") == (mark == ".") and all(re.fullmatch(pat, c) for c in cells_):
                    raise CsvError(f"the decimal mark cannot be told: every number with a {m_} (e.g. {cells_[0]!r}) reads both as a decimal number and as a thousands mark in groups of three; "
                                   "say which with --decimal point or --decimal comma (a guess here would read every value wrongly)")
    other = "," if mark == "." else "."
    note = (f"CSV read with delimiter {'tab' if delim == chr(9) else repr(delim)}" + (f" and decimal mark {mark!r}{' (given with --decimal)' if decimal else ''}" if delim != "," else "")
            + (f"; {other!r} is read only as a thousands mark in groups of three (1{other}800 = 1800), any other use of it is refused" if decimal else ""))
    return header, body, decimal or delim != ",", note


def column_values(body, i, header, decimal_comma, allow_trailing_blank):
    out, blank_from = [], None
    for k, row in enumerate(body):
        c = row[i]
        if c == "":
            if not allow_trailing_blank:
                raise CsvError(f"line {row.line}, column {header[i]!r}: empty cell (if the signals have different x values, use --layout pairs)")
            blank_from = k if blank_from is None else blank_from
            continue
        if blank_from is not None:
            raise CsvError(f"line {row.line}, column {header[i]!r}: a cell after an empty one (blank cells are allowed only at the end of a column)")
        v = parse_cell(c, decimal_comma)
        if v is None:
            hint = f" (with --decimal {decimal_comma} the {',' if decimal_comma == 'point' else '.'} is only a thousands mark in groups of three: 1{',' if decimal_comma == 'point' else '.'}800)" if decimal_comma in ("point", "comma") else ""
            raise CsvError(f"line {row.line}, column {header[i]!r}: {c[:40]!r} is not a number{hint}")
        out.append(v)
    return out


def sorted_x(cells):
    return all(b[0] >= a[0] for a, b in zip(cells, cells[1:]))


def csv_columns(header, body, decimal_comma, layout):
    """(layout, columns): each column has its header (label), xs and ys as (value, half unit) pairs, and the header of its x column."""
    n = len(header)
    names = header

    def num_ok(i, trailing):
        try:
            return sorted_x(column_values(body, i, header, decimal_comma, trailing))
        except CsvError:
            return False
    shared_ok = n >= 2 and num_ok(0, False)
    pairs_ok = n >= 2 and n % 2 == 0 and all(num_ok(i, True) for i in range(0, n, 2))
    if layout == "shared" and not shared_ok or layout == "pairs" and not pairs_ok:
        raise CsvError(f"--layout {layout} does not fit this file (shared: a non-decreasing first column and no empty cells; pairs: an even number of columns with a non-decreasing x column in each pair)")
    if not layout:
        if n == 2 or (shared_ok and not pairs_ok):
            layout = "shared"
        elif pairs_ok and not shared_ok:
            layout = "pairs"
        elif shared_ok and pairs_ok:
            def strong(i):  # the x column of a pair says so: it is named like the first one, or "<name> X" next to "<name> Y"
                sx, sy = axis_stem(names[i], "x"), axis_stem(names[i + 1], "y")
                return names[i] == names[0] or bool(sx and sy and sx.lower() == sy.lower())
            if all(strong(i) for i in range(2, n, 2)):
                layout = "pairs"
            elif not any(XLIKE.match(names[i]) or strong(i) for i in range(2, n, 2)):
                layout = "shared"  # no column in an x position looks like an x column; anything in between is left to --layout
        if not layout:
            raise CsvError("cannot tell the layout (one shared x column, or an x,y pair per signal); pass --layout shared or --layout pairs")
    cols = []
    if layout == "shared":
        xcells = column_values(body, 0, header, decimal_comma, False)
        xs = xcells
        for j in range(1, n):
            try:
                ys, bad = column_values(body, j, header, decimal_comma, False), None
            except CsvError as e:  # only an error when this column is compared: --signals may leave a digital or hex column out
                ys, bad = [], e
            cols.append(dict(label=header[j], xs=xs, ys=ys, x_label=header[0], bad=bad))
    else:
        for j in range(0, n, 2):
            try:
                xcells, ycells, bad = column_values(body, j, header, decimal_comma, True), column_values(body, j + 1, header, decimal_comma, True), None
                if len(xcells) != len(ycells):
                    raise CsvError(f"columns {header[j]!r} and {header[j + 1]!r} do not have the same number of values")
            except CsvError as e:
                xcells, ycells, bad = [], [], e
            cols.append(dict(label=header[j + 1], xs=xcells, ys=ycells, x_label=header[j], bad=bad))
    for c in cols:
        if not c["bad"] and (not c["xs"] or not sorted_x(c["xs"])):
            raise CsvError(f"column {c['label']!r}: no values, or x values that go backwards")
    return layout, cols


def full_name(sig):
    return ".".join(sig["name"])


def slash_name(sig):
    return "/".join(sig["name"])


def esc_name(parts):
    """The full name as OWV spec 2.4 writes it: components joined by ".", a "." or "\\" inside one escaped."""
    return ".".join(c.replace("\\", "\\\\").replace(".", "\\.") for c in parts)


def signals_named(target, sigs, by_index=True):
    """The signals (dicts with "i" and "name", a list of components) that `target` fits. More than one is ambiguous: never take the first.
    Every form counts and none goes first: the escaped name, the plain a.b.c and a/b/c. "#3" is the index, and both the signal called
    "#3" and signal 3 when there are two such. compare.py and dump.py hold the same text of esc_name() and this function."""
    hit = [s for s in sigs if target in (esc_name(s["name"]), ".".join(s["name"]), "/".join(s["name"]))]
    if by_index and re.match(r"^#\d{1,9}$", target):
        hit += [s for s in sigs if s["i"] == int(target[1:]) and s not in hit]
    return hit


def desc(sig):
    return f"#{sig['i']} {esc_name(sig['name'])}" + (" (shortened name)" if sig.get("shortened") is True else "")


def match_columns(cols, sigs, maps):
    """([(column, signal or None)], problems). A header is a signal's name only when it is exactly its full (a.b.c) or slash (a/b/c) path; --map says the rest."""
    forced, forced_by = {}, {}
    for key, target in maps.items():
        hit = [k for k, c in enumerate(cols) if c["label"] == key]
        if not hit:
            raise CsvError(f"--map: no CSV column is called {key!r} (columns: {', '.join(repr(c['label']) for c in cols[:12])})")
        if len(hit) > 1:
            raise CsvError(f"--map: {key!r} fits {len(hit)} columns ({', '.join(repr(cols[k]['label']) for k in hit)}); use the full column header")
        cand = signals_named(target, sigs)
        if len(cand) > 1 and len(signals_named(target, sigs, by_index=False)) == 1 and re.match(r"^#\d{1,9}$", target):
            raise CsvError(f"--map: {target!r} is the name of one signal and the index of another; give the column a header that is exactly the signal's name instead of a --map")
        if not cand:
            raise CsvError(f"--map: {target!r} is not a signal of the reader (use a name such as {esc_name(sigs[0]['name']) if sigs else 'a.b'} or #<index>)")
        if len(cand) > 1:
            raise CsvError(f"--map: {target!r} fits {len(cand)} signals: {', '.join(desc(s) for s in cand)}; use \"{key}=#<index>\"")
        if hit[0] in forced_by:
            raise CsvError(f"--map: {key!r} and {forced_by[hit[0]]!r} name the same column {cols[hit[0]]['label']!r}; give each column one --map")
        forced_by[hit[0]] = key
        forced[hit[0]] = cand[0]
        if cand[0].get("shortened") is True and target != f"#{cand[0]['i']}":
            print(f"note: --map {target!r} is the shortened name of #{cand[0]['i']}, not a real name; a signal really called that would be another one")
    problems, out = [], []
    for k, c in enumerate(cols):
        if k in forced:
            out.append((c, forced[k]))
            continue
        # the whole header, exactly: nothing is read out of it. It does not say whether it is escaped, so no form wins over another here
        cand = [s for s in sigs if c["label"] in (esc_name(s["name"]), full_name(s), slash_name(s))]
        tail = None if cand else re.match(r"^(.*\S) \(([^()]+)\)$", c["label"])  # "name (unit)": only when no signal has the whole header
        if tail:
            named = [s for s in sigs if tail[1] in (esc_name(s["name"]), full_name(s), slash_name(s))]
            if len(named) > 1:
                c["ambiguous"] = (f"column {c['label']!r}: without its unit the header fits {len(named)} signals: {', '.join(desc(s) for s in named)}; "
                                  f"choose one with --map \"{c['label']}=#<index>\"")
                out.append((c, None))
                continue
            if named and named[0].get("unit") == tail[2] and named[0].get("shortened") is not True:  # the reader's own unit, nothing else in the brackets
                c["note"] = f"note: column {c['label']!r} is matched to {desc(named[0])} without the unit ({tail[2]}), which is the reader's unit for it"
                out.append((c, named[0]))
                continue
        if len(cand) == 1 and cand[0].get("shortened") is True:  # P~index is not the signal's name: a header that reads so may mean another signal
            out.append((c, None))
            problems.append(f"column {c['label']!r} reads as the shortened name of #{cand[0]['i']}, whose real name the reader does not give; "
                            f"if it is that signal, say so with --map \"{c['label']}=#{cand[0]['i']}\"")
            continue
        if len(cand) == 1:
            out.append((c, cand[0]))
            continue
        out.append((c, None))
        if cand:
            problems.append(f"column {c['label']!r} fits {len(cand)} signals: {', '.join(desc(s) for s in cand)}; a header does not say whether it is escaped: write it as the escaped name (a \".\" inside a component as \"\\.\"), or choose one with --map \"{c['label']}=#<index>\"")
        else:
            problems.append(f"column {c['label']!r} is no signal's name; signals: " + ", ".join(desc(x) for x in sigs[:15]) + f"; use --map \"{c['label']}=<signal name or #index>\"")
    return out, problems


def select_columns(pairs, only, sigs):
    """Keep the columns that --signals names. A name that fits no column or more than one column is an error."""
    keep = []
    for t in only:
        hit = [k for k, (c, s) in enumerate(pairs) if c["label"] == t]
        if not hit:
            named = signals_named(t, sigs)
            if len(named) > 1:
                raise CsvError(f"--signals {t!r} fits {len(named)} signals: {', '.join(desc(s) for s in named)}; use \"#<signal index>\" or the full column header")
            hit = [k for k, (c, s) in enumerate(pairs) if s is not None and s in named]
        if not hit:
            raise CsvError(f"--signals names no column: {t!r}")
        if len(hit) > 1:
            raise CsvError(f"--signals {t!r} fits {len(hit)} columns: " + ", ".join(f"{pairs[k][0]['label']!r}" + (f" ({desc(pairs[k][1])})" if pairs[k][1] else "") for k in hit) + "; use \"#<signal index>\" or the full column header")
        if hit[0] not in keep:
            keep.append(hit[0])
    return [pairs[k] for k in sorted(keep)]


def value_at(xs, ys, interp, t):
    i = bisect.bisect_right(xs, t)
    if i == 0:
        return ys[0]
    if i == len(xs) or interp == "step":
        return ys[i - 1]
    x0, x1 = xs[i - 1], xs[i]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * ((t - x0) / (x1 - x0))


def valid_values(xs, ys, interp, lo, hi):
    """The values the signal really takes over x in [lo, hi], as (a, b) pieces, or None when the window misses the data.

    step: only the sample values, the value held when the window starts and the value of every sample inside it
          (so a 0 -> 1 edge allows 0 and 1, never 0.5; several samples at one x all count).
    linear: a continuous piece between neighbours that have different x, so a ramp allows every value on it; samples at the
          same x are separate points (a jump allows both of its ends, not what lies between)."""
    if hi < xs[0] or lo > xs[-1]:
        return None
    lo, hi = max(lo, xs[0]), min(hi, xs[-1])
    i0, i1 = bisect.bisect_left(xs, lo), bisect.bisect_right(xs, hi)
    inside = list(zip(xs[i0:i1], ys[i0:i1]))
    if interp == "step":
        pts = ([ys[i0 - 1]] if i0 > 0 else []) + [y for _, y in inside]
        return [(y, y) for y in pts if math.isfinite(y)] or None
    verts = [(lo, value_at(xs, ys, interp, lo))] + inside + [(hi, value_at(xs, ys, interp, hi))]
    pieces = [(y, y) for _, y in verts if math.isfinite(y)]
    for (xa, ya), (xb, yb) in zip(verts, verts[1:]):
        if xa != xb and math.isfinite(ya) and math.isfinite(yb):
            pieces.append((min(ya, yb), max(ya, yb)))
    return pieces or None


def fmt(v):
    return f"{v:.6g}"


def gfmt(got, want):
    """The reader value for a message: 12 digits (a value read off the edge of a window carries rounding noise), all digits when 12 would hide the difference."""
    s = f"{got:.12g}"
    return s if float(s) != want else repr(got)


def tfmt(v):
    return f"{v:.15g}"


EPS4 = 4 * sys.float_info.epsilon  # rounding noise of the unit conversion, in units of the value itself


def x_reach(w, tol, scale):
    """How far a reader sample may lie from a CSV x and still be its partner: half of the last digit THIS x cell prints, plus --time-tol, plus rounding noise:
    a time computed as t0 + i*dt is off by a few units of the last place of the times around it (scale: the larger of this x and the median |x| of the
    reader; one garbage time does not move a median; also where the CSV prints an exact 0)."""
    return (w + tol) * (1 + 1e-12) + 2 * EPS4 * scale


def y_reach(h, ey, abs_tol, rel_tol, scale):
    """The y allowance of one CSV cell: half of its own last printed digit plus what the user gave (--abs-tol in the reader's unit, --rel-tol
    as a fraction of the value), plus rounding noise (of the value itself; of the largest value of the column where the CSV prints an exact 0)."""
    return (h + abs_tol + rel_tol * abs(ey)) * (1 + 1e-12) + EPS4 * (abs(ey) or scale)


def has_partner(xs, ex, reach):
    """Is some reader sample within `reach` of the CSV point at ex (it can be the partner of the point)? One test, not a list: a window over thousands of samples is tested for every row of a coarse column."""
    lo, hi = bisect.bisect_left(xs, ex - reach), bisect.bisect_right(xs, ex + reach)
    return any(abs(xs[j] - ex) <= reach + EPS4 * abs(xs[j]) for j in range(lo, hi))


def convert(c, fx, fy, tols, what, xscale=0.0):
    """Everything the comparison uses for one CSV column after the unit conversion: ex (x), ey (y), rx and ry (the x and y allowance of each cell:
    half of its last printed digit plus the user's tolerances); tols = (--abs-tol, --rel-tol, --time-tol) as typed; xscale = the median |x| the reader holds
    (a reader that computes its times as t0 + i*dt is a few units of the last place off, relative to the times it holds). CsvError when anything is not finite: a value that overflows (1e308 GV in V)
    would otherwise make every comparison pass."""
    ex = [x * fx for x, _ in c["xs"]]
    wx = [h * fx for _, h in c["xs"]]
    ey = [y * fy for y, _ in c["ys"]]
    hy = [h * fy for _, h in c["ys"]]
    abs_tol, rel_tol, time_tol = tols[0] * fy, tols[1], tols[2] * fx  # --abs-tol and --time-tol are given in the CSV column's unit, as the user sees them
    ymax = max(abs(v) for v in ey)
    ry = [y_reach(h, v, abs_tol, rel_tol, ymax) for h, v in zip(hy, ey)]
    rx = [x_reach(w, time_tol, max(xscale, abs(v))) for w, v in zip(wx, ex)]
    for name, vals in (("x", ex), ("x resolution", wx), ("y", ey), ("y resolution", hy), ("y allowance", ry), ("x allowance", rx)):
        for k, v in enumerate(vals):
            if not math.isfinite(v):
                raise CsvError(f"{what}: {name} of CSV point {k + 1} is {v!r} after the unit conversion (x factor {fx:g}, y factor {fy:g}); "
                               "a comparison against a value that is not finite would pass by default")
    return ex, ey, rx, ry


QUARTER = 0.25  # a CSV x is compared only when its window is at most this fraction of the reader's sample spacing there (documented in the module docstring)


def spacing(xs, e):
    """The smaller interval next to the reader sample nearest to e (samples at one x count as one place), math.inf when there is no neighbour."""
    k = bisect.bisect_left(xs, e)
    j = min((j for j in (k - 1, k) if 0 <= j < len(xs)), key=lambda j: abs(e - xs[j]))
    lo, hi = bisect.bisect_left(xs, xs[j]), bisect.bisect_right(xs, xs[j]) - 1
    return min(([xs[lo] - xs[lo - 1]] if lo else []) + ([xs[hi + 1] - xs[hi]] if hi + 1 < len(xs) else []), default=math.inf)


def worse(best, d, where):
    return (d, where) if best is None or d > best[0] else best


def largest_line(results, unit):
    """The largest x and y difference of the compared CSV points from the nearest reader sample (the CSV's rounding included)."""
    out = []
    for axis, key in (("x", "dx"), ("y", "dy")):
        got = [(r[key][0], r[key][1], label, unit if key == "dx" else r["yunit"]) for label, _, r, _, _ in results if r[key] is not None]
        if not got:
            out.append(f"{axis} not measured")
            continue
        d, at, label, u = max(got, key=lambda t: t[0])
        out.append(f"{axis} {fmt(d)}{' ' + u if u else ''}" + (f" (column {label!r} at CSV x={tfmt(at)})" if d else ""))
    return "largest difference from the nearest reader sample (CSV rounding included): " + ", ".join(out)


def check_column(ex, ey, rx, ry, xs, ys, interp):
    """Does the reader explain every CSV point of one column? The generous direction: a point is a difference only when NOTHING the reader
    holds inside its window explains it, so a reader that is right is never a difference because of rounding, thinning, close samples, a jump
    stored as two samples at one x, shortest-digits numbers or step interpolation.
    Time: some reader sample lies within the x allowance of the CSV x; a CSV x with none is no reader sample time (the column is not compared, never a difference).
    Value: the reader takes the CSV value somewhere in the window [x - allowance, x + allowance] within the y allowance: at a sample, on the line
    between two neighbours (linear) or as the held value (step); valid_values lists those pieces.
    Precision: a row whose window is wider than QUARTER of the reader's sample spacing around it (the time is printed with too few digits to say which
    sample it is) is not compared (coarse); then the window holds one place of the reader only, and a value cannot be explained by a line between far samples.
    """
    r = dict(n=len(ex), tbad=[], vbad=[], nofinite=[], coarse=[], max_rx=0.0, max_ry=0.0, dx=None, dy=None)  # dx, dy: (largest difference from the nearest reader sample, at which CSV x)
    for k, e in enumerate(ex):
        wr, vr = rx[k], ry[k]
        sp = spacing(xs, e)
        near = has_partner(xs, e, wr)
        if near and wr > QUARTER * sp:
            r["coarse"].append((k, e, wr, sp))
            continue
        r["max_rx"], r["max_ry"] = max(r["max_rx"], wr), max(r["max_ry"], vr)
        if not near:
            k2 = bisect.bisect_left(xs, e)
            j = min((j for j in (k2 - 1, k2) if 0 <= j < len(xs)), key=lambda j: abs(e - xs[j]))
            r["tbad"].append((k, e, xs[j], abs(e - xs[j]), wr))
            continue
        k2 = bisect.bisect_left(xs, e)
        xn = xs[min((j for j in (k2 - 1, k2) if 0 <= j < len(xs)), key=lambda j: abs(e - xs[j]))]
        r["dx"] = worse(r["dx"], abs(e - xn), e)
        dys = [abs(ey[k] - ys[j]) for j in range(bisect.bisect_left(xs, xn), bisect.bisect_right(xs, xn)) if math.isfinite(ys[j])]
        if dys:
            r["dy"] = worse(r["dy"], min(dys), e)
        pieces = valid_values(xs, ys, interp, e - wr, e + wr)
        if pieces is None:
            r["nofinite"].append((k, e))
        elif not any(lo - vr <= ey[k] <= hi + vr for lo, hi in pieces):
            r["vbad"].append((k, e, ey[k], min((q for pc in pieces for q in pc), key=lambda q: abs(q - ey[k])), vr))
    return r



def csv_compare(exp_path, act, a):
    diffs, info = [], []
    try:
        header, body, dec, note = read_csv_table(exp_path, a.decimal)
        layout, cols = csv_columns(header, body, dec, a.layout)
    except CsvError as e:
        print("INVALID expected CSV:", e)
        return EXIT_INVALID
    akind, aerrs, ai = validate(act)
    for m in aerrs:
        diffs.append(f"actual stream is malformed: {m}")
    if akind == "refusal":
        diffs.append(f"reader refused the file: {ai['head'].get('code')} {ai['head'].get('message', '')}")
    sigs = [dict(e, i=i) for i, e in sorted(ai["entries"].items()) if e["type"] == "signal"]
    try:
        maps = {}
        for m in a.map:
            k, v = m.split("=", 1)
            if k in maps:
                print(f"compare: --map names the column {k!r} twice; give each column one target")
                return EXIT_INVALID
            maps[k] = v
    except ValueError:
        print("compare: --map needs the form \"CSV NAME=signal name\" (or \"CSV NAME=#index\")")
        return EXIT_INVALID
    only = [t.strip() for t in a.signals.split(",")] if a.signals else None
    if diffs:
        for d in diffs:
            print("FAIL", d)
        print(f"RESULT: DIFFERENT ({len(diffs)} difference(s))")
        return EXIT_DIFFERENT
    total_points = sum(len(c["xs"]) for c in cols)
    try:
        pairs, problems = match_columns(cols, sigs, maps)
        left_out = 0
        if only is not None:
            kept = select_columns(pairs, only, sigs)
            left_out = len(pairs) - len(kept)
            pairs = kept
            problems = [p for p in problems if any(f"column {c['label']!r} " in p for c, _ in pairs)]
    except CsvError as e:
        print("compare:", e)
        return EXIT_INVALID
    for c, _ in pairs:  # of the columns that are to be compared
        if "ambiguous" in c:
            print("compare:", c["ambiguous"])
            return EXIT_INVALID
        if "note" in c:
            print(c["note"])
    for c, s in pairs:
        if c["bad"] and s is not None:  # a column that is no signal's name may hold text or blanks: it is "not compared", it does not stop the run
            print("INVALID expected CSV:", c["bad"])
            return EXIT_INVALID
    skipped = list(problems)  # a column the tool cannot tie to one signal is not compared (and said so); it is not a difference
    used = {s["i"] for c, s in pairs if s is not None}
    points = compared = coarse_rows = 0
    xmin, xmax = math.inf, -math.inf
    results = []  # per compared column: (label, signal description, result of check_column, reader sample count)
    for c, s in pairs:
        if s is None:
            continue
        sname = desc(s)
        d = s.get("data")
        if s.get("samples") == 0:
            skipped.append(f"column {c['label']!r} -> {sname} has no samples")
            continue
        if not (isinstance(d, list) and len(d) == s.get("samples")):
            print(f"compare: {sname}: the actual file has no full data for this signal (dump without --no-data and with a large --max-data)")
            return EXIT_INVALID
        if s.get("interp") not in ("linear", "step"):
            skipped.append(f"column {c['label']!r} -> {sname} has interp {s.get('interp')!r}; only linear and step are compared")
            continue
        fx, fy = a.x_scale, a.y_scale  # no unit is read from anywhere: the CSV is in the reader's unit unless the user says by what factor it is not
        xs, ys = [float(p[0]) for p in d], [float(p[1]) for p in d]
        try:
            exs, eys, rxs, rys = convert(c, fx, fy, (a.abs_tol, a.rel_tol, a.time_tol), f"{sname}: column {c['label']!r}", statistics.median(abs(v) for v in xs))
        except CsvError as e:
            print("INVALID expected CSV:", e)
            return EXIT_INVALID
        yu = s.get("unit", "")
        if a.time_tol and not a.allow_wide_tol and xs[-1] > xs[0] and a.time_tol * fx >= xs[-1] - xs[0]:
            print(f"compare: --time-tol {a.time_tol:g} is as wide as the whole time range of the reader signal ({fmt(xs[-1] - xs[0])}): any reader time would pass. "
                  "--time-tol is in the unit the CSV x column shows. If a tolerance that wide is what you want, add --allow-wide-tol")
            return EXIT_INVALID
        if (a.abs_tol or a.rel_tol) and not a.allow_wide_tol:
            span, wide = max(eys) - min(eys), a.abs_tol * fy + a.rel_tol * max(abs(v) for v in eys)
            span = span or max(abs(v) for v in eys)  # a constant column: the size of its value is the range that counts
            if span > 0 and wide >= span:
                print(f"compare: --abs-tol/--rel-tol allow +-{fmt(wide)}{' ' + yu if yu else ''} on the column {c['label']!r}, as much as the whole range of its values "
                      f"({fmt(span)}{' ' + yu if yu else ''}): any reader value would pass. --abs-tol is in the CSV's unit (the reader's unit times 1 / --y-scale), "
                      "--rel-tol is a fraction (0.01 = 1 %). If a tolerance that wide is what you want, add --allow-wide-tol")
                return EXIT_INVALID
        r = check_column(exs, eys, rxs, rys, xs, ys, s["interp"])
        if r["tbad"]:  # the CSV x values are not the reader's sample times: another time grid, or a wrong reader; the tool cannot tell which, so it says nothing about the values
            first, last = r["tbad"][0], r["tbad"][-1]
            skipped.append(f"column {c['label']!r} -> {sname}: {len(r['tbad'])} of {r['n']} CSV x values are no reader sample time (within half of the last printed digit of the CSV x + --time-tol); "
                           f"first at point {first[0] + 1}: CSV x={tfmt(first[1])}, nearest reader x={tfmt(first[2])}, difference {tfmt(first[3])}, allowed {fmt(first[4])}; last at point {last[0] + 1}: "
                           f"CSV x={tfmt(last[1])}, nearest reader x={tfmt(last[2])}. Export the CSV on the reader's own sample times (the original tool's own points), or dump the reference and compare JSONL to JSONL; "
                           "if the CSV is in another unit than the reader, say so with --x-scale")
            continue
        if len(r["coarse"]) == r["n"]:  # no row can be compared: the time column has too few digits
            c0 = max(r["coarse"], key=lambda t: t[2] / t[3])
            skipped.append(f"column {c['label']!r} -> {sname}: the time column is printed with too few digits to compare: all {r['n']} rows have a window (half of the last printed digit + --time-tol) "
                           f"wider than a quarter of the reader's sample spacing there (worst at x={tfmt(c0[1])}: window {fmt(c0[2])}, spacing {fmt(c0[3])}); export the time column with more digits")
            continue
        coarse_rows += len(r["coarse"])
        r["yunit"], r["xunit"] = yu, act_axis_unit(ai)
        r["typ"] = statistics.median(rys)
        r["typv"] = statistics.median(abs(v) for v in eys)
        r["fx"], r["fy"] = fx, fy
        results.append((c["label"], sname, r, len(xs), xs))
        xmin, xmax = min(xmin, min(exs)), max(xmax, max(exs))
        for k, e in r["nofinite"][:3]:
            diffs.append(f"{sname}: x={tfmt(e)} has no finite reader value there")
        if len(r["nofinite"]) > 3:
            diffs.append(f"{sname}: {len(r['nofinite']) - 3} more point(s) without a finite reader value")
        for k, e, y, got, allow in r["vbad"][:3]:
            diffs.append(f"{sname}: x={tfmt(e)} expected {y!r} got {gfmt(got, y)} (allowed difference {fmt(allow)}: half of the last printed digit of that cell + --abs-tol/--rel-tol)")
        if len(r["vbad"]) > 3:
            diffs.append(f"{sname}: {len(r['vbad']) - 3} more differing point(s)")
        points += r["n"] - len(r["coarse"])
        compared += 1
        info.append(column_line(c, sname, s, r, len(xs), xs, exs, bool(a.abs_tol or a.rel_tol), bool(a.time_tol)))
    print("compared column -> signal:")
    for ln in info:
        print(ln)
    unchecked = [desc(s) for s in sigs if s["i"] not in used]
    if unchecked:
        print("not checked (not in the CSV):", ", ".join(unchecked))
    for sk in skipped:
        print("not compared:", sk)
    if compared == 0 and not diffs:
        print(f"compare: no CSV column was compared ({len(skipped)} left out, see above). A column is compared when its header is exactly a signal's name (or --map \"CSV NAME=signal name\" says which) "
              "and its x values are the reader's sample times, printed with enough digits (a window wider than a quarter of the sample spacing is not compared: export the time column with more digits); "
              "for another time grid export on the reader's points, or dump the reference and compare JSONL to JSONL")
        return EXIT_INVALID
    if info:
        print("axis name and units: not compared (the tool reads no unit; the CSV is taken to be in the reader's unit" + (f", times --x-scale {a.x_scale:g} / --y-scale {a.y_scale:g}" if a.x_scale != 1 or a.y_scale != 1 else "") + ")")
    print(largest_line(results, act_axis_unit(ai)))
    for dd in diffs:
        print("FAIL", dd)
    if diffs:
        if any(r_[2]["vbad"] for r_ in results):
            print("note: the tool reads no unit; a CSV in another unit than the reader (mV for V) differs everywhere: say it with --y-scale (CSV value times the factor = reader unit; mV: 0.001)")
        extra = []
        if unchecked:
            extra.append(f"{len(unchecked)} signal{'s' if len(unchecked) != 1 else ''} in the file not in the CSV")
        if left_out:
            extra.append(f"{left_out} CSV column{'s' if left_out != 1 else ''} left out by --signals")
        print(f"RESULT: DIFFERENT ({len(diffs)} difference(s), {len({r_[1] for r_ in results})} signal(s) compared{'; ' + '; '.join(extra) if extra else ''})")
        return EXIT_DIFFERENT
    unit = act_axis_unit(ai)
    n_reader = sum(nr for _, _, _, nr, _ in results)
    parts = [f"{points} CSV points of {compared} column(s), {n_reader} reader samples ({len({r_[1] for r_ in results})} of {len(sigs)} signal{'s' if len(sigs) != 1 else ''} in the file compared)",
             f"x from {fmt(xmin)} to {fmt(xmax)}", note]
    wide = max((r["max_rx"] for _, _, r, _, _ in results), default=0.0)
    yus = {r["yunit"] for _, _, r, _, _ in results}
    yu = " " + next(iter(yus)) if len(yus) == 1 and next(iter(yus)) else " in each column's own unit" if len(yus) > 1 else ""
    parts.append(f"largest time allowance {fmt(wide)}{' ' + unit if unit else ''} (half of the last digit of the x cell + --time-tol), largest value allowance "
                 f"{fmt(max((r['max_ry'] for _, _, r, _, _ in results), default=0.0))}{yu} (half of the last digit of the y cell + --abs-tol/--rel-tol)")
    if a.abs_tol or a.rel_tol or a.time_tol:
        parts.append(tol_text(a, results))
    if unchecked:
        parts.append("not checked: " + ", ".join(unchecked))
    if left_out:
        parts.append(f"{left_out} CSV column{'s' if left_out != 1 else ''} left out by --signals")
    if skipped:
        parts.append(f"{len(skipped)} CSV column{'s' if len(skipped) != 1 else ''} not compared (listed above)")
    if coarse_rows:
        parts.append(f"{coarse_rows} CSV row{'s' if coarse_rows != 1 else ''} not compared: the time is printed with too few digits (window wider than a quarter of the reader's sample spacing); export the time column with more digits to compare them")
    print(f"RESULT: CONSISTENT (no CSV point contradicts the reader; {'; '.join(parts)}; this is not a proof that the reader is right: a CSV holds only some points of a signal, "
          "with rounded digits, so a wrong reader can be consistent too; for a full check, dump the reference with a trusted reader and compare JSONL to JSONL)")
    return EXIT_INCOMPLETE



def tol_text(a, results):
    """What the user's tolerances are in the units the user sees, and what they allow at a typical value."""
    bits = []
    for lb, _, r, _, _ in results:
        yu = r["yunit"]
        one = []
        if a.rel_tol:
            one.append(f"--rel-tol {a.rel_tol:g} is a fraction ({a.rel_tol * 100:g} % of each CSV value)")
        if a.abs_tol:
            one.append(f"--abs-tol {a.abs_tol:g} in the CSV's unit{' = ' + fmt(a.abs_tol * r['fy']) + ' ' + yu if r['fy'] != 1 else ''}")
        if a.time_tol:
            xu = r["xunit"]
            one.append(f"--time-tol {a.time_tol:g} in the CSV's unit{' = ' + fmt(a.time_tol * r['fx']) + ' ' + xu if r['fx'] != 1 else ''}")
        one.append(f"the value allowance of a typical cell (|value| about {fmt(r['typv'])}{' ' + yu if yu else ''}) is +-{fmt(r['typ'])}{' ' + yu if yu else ''}, half of its last printed digit included")
        bits.append(f"{lb!r}: " + ", ".join(one))
    return f"USER TOLERANCES GIVEN ({'; '.join(bits)}): they widen what counts as explained"


def column_line(c, sname, s, r, n_reader, xs, exs, widened=False, wide_t=False):
    lo, hi = (min(exs), max(exs)) if exs else (0, 0)
    inrange = bisect.bisect_right(xs, hi + r["max_rx"]) - bisect.bisect_left(xs, lo - r["max_rx"])
    conv = [f"{ax} times {f:g}" for ax, f in (("x", r["fx"]), ("y", r["fy"])) if f != 1]
    return (f"  {c['label']!r} -> {sname}: {r['n'] - len(r['coarse'])} of {r['n']} CSV points compared, {s['interp']}; reader samples {n_reader}, {inrange} inside the CSV's x range; "
            f"y allowance up to {fmt(r['max_ry'])}{' (widened by --abs-tol/--rel-tol)' if widened else ''}, x allowance up to {fmt(r['max_rx'])}{' (widened by --time-tol)' if wide_t else ''}"
            + (f"; scaled {' and '.join(conv)} (--x-scale/--y-scale)" if conv else ""))



def act_axis_unit(ai):
    return ((ai["head"] or {}).get("axis") or {}).get("unit", "")


def nonneg(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number")
    if not math.isfinite(v) or v < 0:
        raise argparse.ArgumentTypeError(f"{text!r} must be a finite number that is 0 or more")
    return v


def posnum(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number")
    if not math.isfinite(v) or v <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} must be a finite number above 0")
    return v


def describe(path, lines):
    """One line that names the reader stream that is being judged and how old it is: after a failed dump the old file is still there."""
    try:
        st = os.stat(path)
        age = max(0, int(time.time() - st.st_mtime))
        ago = f"{age} s" if age < 120 else f"{age // 60} min" if age < 7200 else f"{age // 3600} h" if age < 172800 else f"{age // 86400} days"
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
        return f"actual: {path} ({st.st_size} bytes, {len(lines)} lines, last written {when}, {ago} ago)"
    except OSError:
        return f"actual: {path}"


def same_input(a, b):
    """Comparing a file with itself (or a link to it) would 'match' without checking anything."""
    try:
        if os.path.samefile(a, b):
            die(f"compare: {a} and {b} are the same file; comparing it with itself checks nothing")
    except OSError:
        pass


HELPED = False  # --help was answered: that run has no exit-code line


def csv_main(argv):
    global HELPED
    ap = argparse.ArgumentParser(prog="compare.py", description="Compare a CSV exported by the original tool with a reader's JSONL output.", allow_abbrev=False,
                                 epilog="exit codes: 1 a difference (DIFFERENT), 2 invalid input or usage (including no column compared), 3 nothing contradicts, nothing is proven (CONSISTENT); "
                                        "a CSV comparison never exits 0, only -h/--help (this text, no comparison made) and a complete JSONL MATCH or --expect-error PASS do. Every comparison ends with a line 'exit code N'.")
    ap.add_argument("expected")
    ap.add_argument("actual")
    ap.add_argument("--csv", action="store_true", help="read EXPECTED as CSV although its name does not end in .csv or .tsv (a .txt export)")
    ap.add_argument("--layout", choices=("shared", "pairs"))
    ap.add_argument("--rel-tol", type=nonneg, default=0.0, metavar="FRACTION",
                    help="extra y allowance as a FRACTION of the CSV value: 0.01 = 1 %%, 1 = 100 %% (refused at 1 or more unless --allow-wide-tol)")
    ap.add_argument("--abs-tol", type=nonneg, default=0.0, metavar="A",
                    help="extra y allowance in the CSV's unit (the reader's unit unless --y-scale is given)")
    ap.add_argument("--time-tol", type=nonneg, default=0.0, metavar="T",
                    help="extra allowed difference between a CSV x and the reader's sample time, in the CSV's x unit (default 0; --abs-tol and --rel-tol apply to values only)")
    ap.add_argument("--allow-wide-tol", action="store_true", help="accept --rel-tol of 1 or more, or an --abs-tol/--rel-tol/--time-tol as large as the whole range of a column's values or of the time axis (they explain almost any reader value)")
    ap.add_argument("--decimal", choices=("point", "comma"), help="the decimal mark of a semicolon or tab CSV; needed when the file does not tell (every number with a dot looks like 1.800)")
    ap.add_argument("--x-scale", type=posnum, default=1.0, metavar="F", help="the CSV x column times F is in the reader's unit (ns CSV, s reader: 1e-9); default 1: no conversion, the tool reads no unit")
    ap.add_argument("--y-scale", type=posnum, default=1.0, metavar="F", help="the CSV values times F are in the reader's unit (mV CSV, V reader: 0.001); default 1")
    ap.add_argument("--map", action="append", default=[], metavar='"CSV NAME=signal name"')
    ap.add_argument("--signals", help="compare only these columns (comma separated; a name, a column header or #<signal index>)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        HELPED = not e.code  # argparse exits 0 only after printing the help
        return EXIT_INVALID if e.code else EXIT_OK
    if a.rel_tol >= 1 and not a.allow_wide_tol:
        print(f"compare: --rel-tol {a.rel_tol:g} is a FRACTION of the value: 1 means 100 %, so every reader value between 0 and {1 + a.rel_tol:g} times the CSV value would pass. "
              "For 1 % write --rel-tol 0.01. If a tolerance that wide is what you want, add --allow-wide-tol")
        return EXIT_INVALID
    same_input(a.expected, a.actual)
    act = load(a.actual)
    print(describe(a.actual, act))
    return csv_compare(a.expected, act, a)


def main(argv):
    for st in (sys.stdout, sys.stderr):  # names and units may not fit the console code page
        if hasattr(st, "reconfigure"):
            st.reconfigure(errors="backslashreplace")
    try:
        code = run(argv)
    except SystemExit as e:  # die() and argparse
        code = e.code if isinstance(e.code, int) else EXIT_INVALID
    except Exception as e:  # whatever an input makes the checks trip over is a usage problem, not a traceback and not "differences"
        print(f"compare: cannot process the input: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        code = EXIT_INVALID
    if not HELPED:
        print(f"exit code {code}: {EXIT_TEXT[code]}")  # every run says which code it exits with
    return code


def run(argv):
    global HELPED
    if argv and argv[0] in ("-h", "--help"):
        HELPED = True
        print(__doc__)
        return EXIT_OK
    require_full = "--require-full" in argv
    argv = [x for x in argv if x != "--require-full"]
    if len(argv) in (3, 4, 5) and argv[0] == "--expect-error":
        act = load(argv[2])
        print(describe(argv[2], act))  # a stale record left by an older run is recognised by its age
        code = expect_error(set(argv[1].split(",")), act, argv[3] if len(argv) > 3 else None, argv[4] if len(argv) > 4 else None)
        if code == EXIT_INCOMPLETE and require_full:
            print("FAIL --require-full: the record was not checked against both the input file and the reader library")
            return EXIT_DIFFERENT
        return code
    if "--csv" in argv or any(x.lower().endswith((".csv", ".tsv")) for x in argv):
        if require_full:
            print("compare: --require-full has no meaning for a CSV; compare JSONL to JSONL for a full check")
            return EXIT_INVALID
        return csv_main([x for x in argv if x != "--csv"])
    if len(argv) != 2:
        die(__doc__)
    same_input(argv[0], argv[1])
    exp, act = load(argv[0]), load(argv[1])
    print(describe(argv[1], act))
    ekind, eerrs, ei = validate(exp)
    if eerrs:
        for m in eerrs[:20]:
            print("INVALID expected:", m)
        print("compare: the EXPECTED file is not valid canonical JSONL; fix it first (it is the reference)")
        return EXIT_INVALID
    akind, aerrs, ai = validate(act)
    diffs = [f"actual stream is malformed: {m}" for m in aerrs]
    if ekind == "refusal":
        if akind != "refusal":
            diffs.append(f"expected a refusal ({ei['head'].get('code')}) but the reader returned data")
        elif ai["head"].get("code") != ei["head"].get("code"):
            diffs.append(f"refusal code: expected {ei['head'].get('code')} got {ai['head'].get('code')}")
    elif akind == "refusal":
        diffs.append(f"reader refused the file: {ai['head'].get('code')} {ai['head'].get('message', '')}")
    else:
        for k in ("axis", "signals"):
            if ei["head"].get(k) != (ai["head"] or {}).get(k):
                diffs.append(f"file {k}: expected {ei['head'].get(k)} got {(ai['head'] or {}).get(k)}")
        for i in sorted(set(ei["entries"]) | set(ai["entries"])):
            e, a = ei["entries"].get(i), ai["entries"].get(i)
            label = f"signal {i} {esc_name(e['name']) if e and e['type'] == 'signal' else '?'}"
            if e is None or a is None:
                diffs.append(f"{label}: {'missing in actual' if a is None else 'not expected'}")
                continue
            if e["type"] != a["type"]:
                diffs.append(f"{label}: expected a {e['type']} line, got {a['type']}")
                continue
            if e["type"] == "unsupported":
                continue
            for k in FIELDS:
                if k != "sha256" and e.get(k) != a.get(k):
                    short = k == "name" and (e.get("shortened") is True or a.get("shortened") is True)
                    diffs.append(f"{label}: {k} expected {e.get(k)!r} got {a.get(k)!r}"
                                 + (" (a shortened name: that reader has no owv_signal_name, so the full name is not known)" if short else ""))
            where = None
            if isinstance(e.get("data"), list) and isinstance(a.get("data"), list):
                try:
                    where = first_diff(e["data"], a["data"])
                except (TypeError, ValueError, OverflowError):
                    where = None  # malformed data is already reported above
                if where:
                    diffs.append(f"{label}: {where}")
            if e.get("sha256") != a.get("sha256"):
                diffs.append(f"{label}: sha256 differs ({where or 'no data on one side, or the data shown is identical'})")
    if ekind != "refusal" and akind != "refusal":
        print(largest_jsonl(ei, ai))
    for d in diffs:
        print("FAIL", d)
    n_sig = len(ei["entries"])
    if diffs:
        print(f"RESULT: DIFFERENT ({len(diffs)} difference(s), {n_sig} expected signal(s))")
        return EXIT_DIFFERENT
    if ekind == "refusal":  # two refusals with the same code: the codes were compared, no sample was
        print(f"RESULT: PARTIAL_MATCH (0 difference(s); both streams are refusals with code {ei['head'].get('code')}: only the codes were compared, no sample)")
        if require_full:
            print("FAIL --require-full: both files are refusals; no sample was compared")
            return EXIT_DIFFERENT
        return EXIT_INCOMPLETE
    by_sample, by_hash, partial = coverage(ei, ai)
    if not partial:
        how = ", ".join(x for x in (f"{by_sample} sample by sample" if by_sample else "", f"{by_hash} by hash" if by_hash else "") if x)
        print(f"RESULT: MATCH (0 difference(s), {n_sig} expected signal(s){'; ' + how if how else ''})")
        return EXIT_OK
    print(f"RESULT: PARTIAL_MATCH (0 difference(s), {n_sig} expected signal(s); not fully compared: {'; '.join(partial)})")
    if require_full:
        print("FAIL --require-full: the comparison is not complete")
        return EXIT_DIFFERENT
    return EXIT_INCOMPLETE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
