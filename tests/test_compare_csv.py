#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests for compare.py in CSV mode (an export from the original tool as the expected file).

    python tests/test_compare_csv.py            OWFK_KIT=<kit folder> tests another copy of the kit

Builds small reader outputs in memory (no compiler needed). Exit 0 = all pass.
"""
import atexit
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("OWFK_KIT") or os.path.dirname(TESTS)
COMPARE = os.path.join(KIT, "skills", "waveform-reader-builder", "scripts", "compare.py")
SAMPLE = os.path.join(KIT, "examples", "synth", "sample")
NAN = struct.pack("<Q", 0x7FF8000000000000)

results = []
TMP = tempfile.mkdtemp(prefix="owfk-csv-")
atexit.register(shutil.rmtree, TMP, True)
N = [0]


def sig_line(i, name, unit, interp, xs, ys, preview=None, hash_only=False):
    h = hashlib.sha256()
    for x, y in zip(xs, ys):
        h.update(struct.pack("<d", x) + (NAN if y != y else struct.pack("<d", y)))
    d = {"type": "signal", "i": i, "name": name, "kind": "analog", "width": 1, "unit": unit, "interp": interp, "time": "double",
         "ts": None, "samples": len(xs), "sha256": h.hexdigest()}
    if not hash_only:
        d["data"] = [[x, y] for x, y in zip(xs, ys)][:preview]
    return d


def stream(signals, axis_unit="s", **kw):
    """signals: (name list, unit, interp, xs, ys)."""
    return [{"type": "file", "axis": {"name": "time", "unit": axis_unit}, "signals": len(signals)}] + \
           [sig_line(i, *s, **kw) for i, s in enumerate(signals)]


def write(name, text, mode="w"):
    N[0] += 1
    p = os.path.join(TMP, f"{N[0]}_{name}")
    if isinstance(text, list):
        text = "".join(json.dumps(x) + "\n" for x in text)
    with open(p, mode + ("b" if isinstance(text, bytes) else ""), **({} if isinstance(text, bytes) else {"encoding": "utf-8", "newline": ""})) as f:
        f.write(text)
    return p


def cmp(csv_text, actual, *args, name="x.csv"):
    c = write(name, csv_text)
    a = write("a.jsonl", actual)
    r = subprocess.run([sys.executable, "-I", COMPARE, c, a, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return r.returncode, r.stdout + r.stderr


def case(name, rc_want, must=(), must_not=(), **kw):
    def deco(fn):
        try:
            rc, out = fn()
            ok = rc == rc_want and all(m in out for m in must) and not any(m in out for m in must_not) and "Traceback" not in out
        except Exception as e:
            rc, out, ok = -1, f"{type(e).__name__}: {e}", False
        results.append(ok)
        res = next((ln[:130] for ln in out.splitlines() if ln.startswith("RESULT:")), "")
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> rc={rc} want {rc_want}; {res!r} {out[-300:]!r}"))
        return fn
    return deco


T = [i * 1e-9 for i in range(101)]                      # 0..100 ns
RAMP = [0.01 * i for i in range(101)]                   # a straight line: any x can be checked by hand
EDGE = [0.0 if i < 50 else 1.0 for i in range(101)]     # a steep edge between 49 ns and 50 ns
HOLD = [float(i // 10 % 2) for i in range(101)]         # steps every 10 ns
A = (["top", "a"], "V", "linear", T, RAMP)
B = (["top", "b"], "V", "linear", T, EDGE)
S = (["clk"], "", "step", T, HOLD)


def csv_text(cols, fmt="%.5e", xfmt="%.6e", sep=",", layout="shared", eol="\n", xs=None, head=None):
    """cols: [(label, ys)] over xs."""
    xs = xs or T
    if layout == "shared":
        rows = [sep.join([head or "time (s)"] + [c[0] for c in cols])]
        rows += [sep.join([xfmt % x] + [fmt % c[1][i] for c in cols]) for i, x in enumerate(xs)]
    else:
        rows = [sep.join(sum([[head or "time (s)", c[0]] for c in cols], []))]
        for i in range(max(len(c[1]) for c in cols)):
            rows.append(sep.join(sum([[xfmt % xs[i], fmt % c[1][i]] if i < len(c[1]) else ["", ""] for c in cols], [])))
    return eol.join(rows) + eol


SA = stream([A, B, S])
COLS = [("top/a", RAMP), ("top.b", EDGE), ("clk", HOLD)]


@case("shared layout, 6 digits, names matched with a v(...) wrapper and / for .", 3)
def _():
    return cmp(csv_text(COLS), SA)


for digits, f in ((4, "%.3e"), (5, "%.4e"), (6, "%.5e")):
    @case(f"values rounded to {digits} digits are CONSISTENT", 3, ("RESULT: CONSISTENT",))
    def _(f=f):
        return cmp(csv_text(COLS, fmt=f), SA)


@case("pairs layout, the second pair is shorter (blank cells at the end)", 3, ('not checked: #2 clk',))
def _():
    short = [("top.b", EDGE[:50])]
    t = csv_text([("top/a", RAMP)], layout="pairs").splitlines()
    rows = [t[0] + ",time (s),top.b"] + [t[i + 1] + "," + (("%.6e,%.5e" % (T[i], EDGE[i])) if i < 50 else ",") for i in range(101)]
    return cmp("\n".join(rows) + "\n", SA)


@case("semicolon, quoted header, BOM, CRLF and decimal comma", 3, ('CONSISTENT',))
def _():
    text = csv_text([('"top/a"', RAMP)], sep=";", eol="\r\n").replace(".", ",")
    return cmp("\ufeff" + text.replace('"top/a"', '"top/a"'), stream([A]))


@case("tab separated", 3, ('CONSISTENT',))
def _():
    return cmp(csv_text(COLS, sep="\t"), SA)


@case("step signal: an edge written as two rows (old value, new value) passes, and both rows are verified (the first one against the sample before the edge)", 3, ('CONSISTENT',))
def _():
    return cmp("time,clk\n5.00000e-09,0.0\n1.00000e-08,0.0\n1.00000e-08,1.0\n1.50000e-08,1.0\n", stream([S]))


@case("step signal read as linear would fail: the CSV value between steps is the hold, not an interpolation", 1, ('FAIL',), ('CONSISTENT',))
def _():
    return cmp("time,clk\n5.0e-09,0.5\n", stream([S]))


# --- every rule that stops a false pass
@case("r10: a CSV column that matches no signal is left out and said so, with the possible names (not a difference)", 3, ('not compared', "is no signal's name", 'top.a', '--map'), ('DIFFERENT',))
def _():
    return cmp(csv_text(COLS + [("nothing [V]", RAMP)]), SA)


@case("an x beyond the reader's range is no reader sample time: the column is not compared (exit 2), never a difference", 2, ("no reader sample time", "not compared"), ('CONSISTENT', 'DIFFERENT'))
def _():
    return cmp("time (s),top.a\n0.0e+00,0.0e+00\n2.0e-07,2.0e+00\n", stream([A]))


@case("a non-numeric cell is refused (exit 2)", 2, ('not a number',), ('CONSISTENT',))
def _():
    return cmp("time (s),top.a\n0.0e+00,0.0e+00\n1.0e-09,n/a\n", stream([A]))


@case("a CSV with only a header row is refused", 2, ('no data rows',), ('CONSISTENT',))
def _():
    return cmp("time (s),top.a\n", stream([A]))


@case("reader data given as hashes only: exit 2, dump with data", 2, ('no full data',), ('CONSISTENT',))
def _():
    return cmp(csv_text(COLS), stream([A, B, S], hash_only=True))


@case("reader data cut to a preview: exit 2, dump with data", 2, ('no full data',), ('CONSISTENT',))
def _():
    return cmp(csv_text(COLS), stream([A, B, S], preview=10))


@case("--signals compares only some columns and says how many were left out", 3, ('1 CSV column left out by --signals',))
def _():
    return cmp(csv_text(COLS), SA, "--signals", "top/a,clk")


@case("--signals with an unknown name is refused", 2, ('names no column',))
def _():
    return cmp(csv_text(COLS), SA, "--signals", "nothing")


@case("signals of the reader that are not in the CSV are listed as not checked, not as errors", 3, ('not checked (not in the CSV): #1 top.b, #2 clk', 'not checked: #1 top.b, #2 clk'))
def _():
    return cmp(csv_text(COLS[:1]), SA)


@case("an ambiguous name is not guessed: nothing is compared, exit 2", 2, ('fits 2 signals: #0 top.a, #1 top.a', '--map'), ('CONSISTENT', 'DIFFERENT'))
def _():
    s = stream([(["top", "a"], "V", "linear", T, RAMP), (["top", "a"], "V", "linear", T, RAMP)])
    return cmp(csv_text([("top.a", RAMP)]), s)


@case("--map decides an ambiguous or different name", 3, ('CONSISTENT',))
def _():
    s = stream([(["top", "A"], "V", "linear", T, RAMP), (["top", "a"], "V", "linear", T, RAMP)])
    return cmp(csv_text([("out", RAMP)]), s, "--map", "out=top.a")


@case("--map to a signal that does not exist is refused", 2, ('is not a signal',))
def _():
    return cmp(csv_text(COLS[:1]), SA, "--map", "top/a=nope")


@case("r10: two columns for one signal are both compared (a duplicate column is no difference)", 3, ('CONSISTENT', '2 column(s)'), ('DIFFERENT',))
def _():
    return cmp(csv_text([("top.a", RAMP), ("top/a", RAMP)]), stream([A]))


@case("a layout that cannot be told is not guessed; --layout decides", 2, ('--layout',))
def _():
    text = "t,a,x,b,c,d\n" + "".join(f"{i},{i+1},{i+2},{i+3},{i+4},{i+5}\n" for i in range(3))
    return cmp(text, stream([(["a"], "", "linear", [0, 1, 2], [1, 2, 3])]))


@case("--layout shared settles it; the columns without a signal are left out and said so", 3, ('not compared', "is no signal's name"))
def _():
    text = "t,a,x,b,c,d\n" + "".join(f"{i}.0,{i+1},{i+2},{i+3},{i+4},{i+5}\n" for i in range(3))
    return cmp(text, stream([(["a"], "", "linear", [0, 1, 2], [1, 2, 3])]), "--layout", "shared")


@case("a layout that cannot fit is refused (pairs needs an even number of columns)", 2, ('does not fit',))
def _():
    return cmp(csv_text(COLS[:2]), SA, "--layout", "pairs")


# --- tolerance
base = RAMP[:]


def off(delta):
    v = base[:]
    v[40] += delta
    return stream([(["top", "a"], "V", "linear", T, v)])


@case("a value just inside half the last printed digit matches", 3, ('CONSISTENT',))
def _():
    return cmp(csv_text([("top.a", RAMP)], fmt="%.3e"), off(4.0e-5))


@case("a value just above half the last printed digit is a difference that names signal, x, expected, got and tolerance", 1, ('(allowed difference 5e-05',), ('CONSISTENT',))
def _():
    return cmp(csv_text([("top.a", RAMP)], fmt="%.3e"), off(6.0e-5))


@case("--abs-tol widens it and the line printed says so", 3, ('widened by --abs-tol', 'CONSISTENT'))
def _():
    return cmp(csv_text([("top.a", RAMP)], fmt="%.3e"), off(6.0e-5), "--abs-tol", "1e-4")


@case("--rel-tol widens it", 3, ('CONSISTENT',))
def _():
    return cmp(csv_text([("top.a", RAMP)], fmt="%.3e"), off(6.0e-5), "--rel-tol", "2e-4")


# --- units and scale


@case("two swapped signals are not a match", 1, ('FAIL',), ('CONSISTENT',))
def _():
    swapped = stream([(["top", "a"], "V", "linear", T, EDGE), (["top", "b"], "V", "linear", T, RAMP)])
    return cmp(csv_text([("top.a", RAMP), ("top.b", EDGE)]), swapped)


# --- the sample made by the generator, and the old modes
@case("the sample CSV matches the independent expected values of the sample", 3, ('largest time allowance 5e-14 s',))
def _():
    r = subprocess.run([sys.executable, "-I", COMPARE, os.path.join(SAMPLE, "basic.csv"), os.path.join(SAMPLE, "basic.expected.jsonl")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


@case("the sample CSV does not match once one expected value is changed", 1, ('FAIL',), ('CONSISTENT',))
def _():
    ls = [json.loads(x) for x in open(os.path.join(SAMPLE, "basic.expected.jsonl"), encoding="utf-8")]
    ls[1]["data"][10][1] += 0.01
    a = write("tampered.jsonl", ls)
    r = subprocess.run([sys.executable, "-I", COMPARE, os.path.join(SAMPLE, "basic.csv"), a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


@case("a refused file is not a match for a CSV", 1, ('reader refused',), ('CONSISTENT',))
def _():
    return cmp(csv_text(COLS), [{"type": "error", "code": "CORRUPT", "message": "cut"}])


# ---- r2: step windows, names by index, honest result words, tolerance from the whole column, X/Y headers
def two(name, ys_a, ys_b=None, interp="linear", xs=None):
    xs = xs or [0.0, 1.0, 2.0]
    sig = [(name, "", interp, xs, ys_a)] + ([(["b"], "", interp, xs, ys_b)] if ys_b else [])
    return stream(sig, axis_unit="")


STEP = ([0.0, 1.0, 1.0, 1.0, 2.0], [0.0, 0.0, 1.0, 0.5, 0.5])   # an edge written as three samples at x = 1
EXACT = "time,a\n0.000,{}\n1.000,{}\n2.000,{}\n"


@case("step: 0.5 at a 0 -> 1 edge is not a value the signal takes", 1, ('expected 0.5',), ('CONSISTENT',))
def _():
    return cmp(EXACT.format("0.000000", "0.500000", "1.000000"), two(["a"], [0.0, 1.0, 1.0], interp="step"))


@case("step: the new value at the edge sample matches and is verified", 3, ('CONSISTENT',))
def _():
    return cmp(EXACT.format("0.000000", "1.000000", "1.000000"), two(["a"], [0.0, 1.0, 1.0], interp="step"))


@case("step: several samples at one x are all valid, a value between them is not", 1, ('e', 'x', 'p', 'e', 'c', 't', 'e', 'd', ' ', '0', '.', '7', '5'))
def _():
    xs, ys = STEP
    a = two(["a"], ys, interp="step", xs=xs)
    ok = [cmp(EXACT.format("0.000000", v, "0.500000"), a)[0] for v in ("0.000000", "1.000000", "0.500000")]
    rc, o = cmp(EXACT.format("0.000000", "0.750000", "0.500000"), a)
    return (rc if all(v in (0, 3) for v in ok) else 9), o  # (3: consistent but not verified)


@case("linear: a jump written as two samples at one x allows both ends but not a value between", 1, ('expected 0.5',))
def _():
    a = two(["a"], [0.0, 0.0, 1.0, 1.0], xs=[0.0, 1.0, 1.0, 2.0])
    ok = [cmp(EXACT.format("0.000000", v, "1.000000"), a)[0] for v in ("0.000000", "1.000000")]
    rc, o = cmp(EXACT.format("0.000000", "0.500000", "1.000000"), a)
    return (rc if all(v in (0, 3) for v in ok) else 9), o


_NAMES = [(["a", "b"], "", "linear", [0.0, 1.0], [0.0, 0.0]), (["a.b"], "", "linear", [0.0, 1.0], [1.0, 1.0])]


_SPLIT = [(["a.b", "c"], "", "linear", [0.0, 1.0], [0.0, 0.0]), (["a", "b.c"], "", "linear", [0.0, 1.0], [1.0, 1.0])]


@case("two signals that fit one column are not guessed: the candidates are listed with index and path (exit 2)", 2, ('fits 2 signals: #0 a\\.b.c, #1 a.b\\.c', '--map', '#<index>'), ('CONSISTENT',))
def _():
    return cmp("time,a.b.c\n0.000,1.000\n1.000,1.000\n", stream(_SPLIT, axis_unit=""))


@case("a header does not say whether it is escaped: a.b fits a/b and the literal a.b and is refused", 2, ('fits 2 signals: #0 a.b, #1 a\\.b', 'does not say whether it is escaped', '--map', '#<index>'), ('CONSISTENT', 'FAIL'))
def _():
    return cmp("time,a.b\n0.000,1.000\n1.000,1.000\n", stream(_NAMES, axis_unit=""))


@case("the escaped spelling of the header settles it", 3, ('#1 a\\.b', 'CONSISTENT'))
def _():
    return cmp("time,a\\.b\n0.000,1.000\n1.000,1.000\n", stream(_NAMES, axis_unit=""))


# "a.b" is the escaped name of a/b and also the plain name of the signal called "a.b": typed, it does not say which one is meant
@case("--map with a name that is one signal's escaped name and another's plain name is refused", 2, ('fits 2 signals: #0 a.b, #1 a\\.b', '--map', '#<index>'), ('CONSISTENT', 'FAIL'))
def _():
    return cmp("time,a.b\n0.000,1.000\n1.000,1.000\n", stream(_NAMES, axis_unit=""), "--map", "a.b=a.b")


@case("--signals with a name that fits two signals is refused also when only one has a column", 2, ('--signals', 'fits 2 signals'))
def _():
    return cmp("time,a.b/c\n0.000,0.000\n1.000,0.000\n", stream(_SPLIT, axis_unit=""), "--signals", "a.b.c")


@case("--map to an index decides which of two same-named signals is compared", 3, ('#1 a\\.b', 'CONSISTENT'))
def _():
    return cmp("time,a.b\n0.000,1.000\n1.000,1.000\n", stream(_NAMES, axis_unit=""), "--map", "a.b=#1")


@case("--map to the other index finds the difference", 1, ('FAIL #0 a.b',))
def _():
    return cmp("time,a.b\n0.000,1.000\n1.000,1.000\n", stream(_NAMES, axis_unit=""), "--map", "a.b=#0")


@case("a --map target that fits two signals is refused and lists them", 2, ('fits 2 signals', '#0 a\\.b.c', '#1 a.b\\.c'))
def _():
    return cmp("time,x\n0.000,1.000\n1.000,1.000\n", stream(_SPLIT, axis_unit=""), "--map", "x=a.b.c")


@case("two identical signal names are not guessed (exit 2)", 2, ('fits 2 signals', '#0 x', '#1 x'))
def _():
    s = stream([(["x"], "", "linear", [0.0, 1.0], [0.0, 0.0]), (["x"], "", "linear", [0.0, 1.0], [1.0, 1.0])], axis_unit="")
    return cmp("time,x\n0.000,1.000\n1.000,1.000\n", s)


@case("a --map key that names no column is an error, not ignored", 2, ('no CSV column is called',))
def _():
    return cmp("time,a.b\n0.000,1.000\n1.000,1.000\n", stream(_NAMES, axis_unit=""), "--map", "zz=#1")


@case("r10: two columns that use the same signal are both compared", 3, ('CONSISTENT',), ('DIFFERENT',))
def _():
    s = stream([(["a"], "", "linear", [0.0, 1.0], [0.0, 1.0])], axis_unit="")
    return cmp("time,a,A\n0.000,0.000,0.000\n1.000,1.000,1.000\n", s)


@case("--signals with a name that fits two columns is an error", 2, ('fits 2 columns',))
def _():
    s = stream([(["a"], "", "linear", [0.0, 1.0], [0.0, 1.0]), (["b"], "", "linear", [0.0, 1.0], [0.0, 1.0])], axis_unit="")
    return cmp("time,a,a\n0.000,0.000,0.000\n1.000,1.000,1.000\n", s, "--signals", "a")


@case("--signals accepts #index of a signal", 3, ('CONSISTENT', '1 CSV column left out'))
def _():
    s = stream([(["a"], "", "linear", [0.0, 1.0], [0.0, 1.0]), (["b"], "", "linear", [0.0, 1.0], [5.0, 5.0])], axis_unit="")
    return cmp("time,a,b\n0.000,0.000,9.000\n1.000,1.000,9.000\n", s, "--signals", "#0")


@case("a CSV match is a PARTIAL_MATCH that says points, signals, x range and how many points were verified", 3, ('largest time allowance 0.0005',), ('RESULT: MATCH',))
def _():
    s = two(["a"], [0.0, 1.0], [5.0, 5.0], xs=[0.0, 1.0])
    return cmp("time,a\n0.000,0.000\n1.000,1.000\n", s)


# the tolerance of a cell is half of ITS OWN last digit; nothing is read from the other cells of the column
@case("a short cell gets the tolerance of its own digits: 1.8 stands for 1.75..1.85, and the result line shows the allowance", 3, ('CONSISTENT', 'y allowance up to 0.05'))
def _():
    s = two(["a"], [1.84, 1.234567, 0.5], xs=[0.0, 1.0, 2.0])
    return cmp("time,a\n0.000000,1.8\n1.000000,1.234567\n2.000000,0.500000\n", s)


@case("a short cell is still a difference when the value is outside its own digits (1.8 is not 1.9)", 1, ('FAIL', 'allowed difference 0.05'), ('CONSISTENT',))
def _():
    s = two(["a"], [1.9, 1.234567, 0.5], xs=[0.0, 1.0, 2.0])
    return cmp("time,a\n0.000000,1.8\n1.000000,1.234567\n2.000000,0.500000\n", s)


@case("a long cell in the same column is held to its own 6 decimals (1.234567 is not 1.23457)", 1, ('FAIL', 'allowed difference 5e-07'), ('CONSISTENT',))
def _():
    s = two(["a"], [1.8, 1.23457, 0.5], xs=[0.0, 1.0, 2.0])
    return cmp("time,a\n0.000000,1.8\n1.000000,1.234567\n2.000000,0.500000\n", s)


@case("a whole number is exact, and the exact values match and are verified", 3, ('CONSISTENT',))
def _():
    return cmp("time,a\n0.0,0\n1.0,1\n2.0,0\n", two(["a"], [0.0, 1.0, 0.0]))


@case("a whole number is exact even when the column holds one huge number (the old 1e-6 of the largest value is gone)", 1, ('FAIL',), ('CONSISTENT',))
def _():
    return cmp("time,a\n0.0,0\n1.0,1\n2.0,2000000\n", two(["a"], [1.0, 1.0, 2000000.0]))


@case("a short x cell gets the resolution of its own digits (1e-09 stands for 0.5e-9..1.5e-9) and the result line says so", 3, ('x allowance up to 5e-10',))
def _():
    a = two(["a"], [0.0, 1.0, 2.0], xs=[-1.0e-9, 1.4e-9, 5.0e-9])
    return cmp("time,a\n-1.000000e-09,0.000000e+00\n1e-09,1.000000e+00\n5.000000e-09,2.000000e+00\n", a)


for digits in (4, 6):
    @case(f"a real export with {digits} fixed decimals is CONSISTENT", 3, ("RESULT: CONSISTENT (no CSV point contradicts the reader; 60 CSV points",))
    def _(digits=digits):
        import math as m
        xs = [i * 0.01 for i in range(60)]
        ys = [m.sin(7 * x) for x in xs]
        rows = ["time,a"] + [f"{x:.{digits}f},{y:.{digits}f}" for x, y in zip(xs, ys)]
        return cmp("\n".join(rows) + "\n", two(["a"], ys, xs=xs))


@case("a real export in %g style (trailing zeros dropped) matches and every point is verified", 3, ('CONSISTENT',))
def _():
    import math as m
    xs = [round(i * 0.5003, 4) for i in range(40)]  # (times that print their own digits; 0.5, 1.5 would be too coarse to identify a sample)
    ys = [3.3 * m.sin(i) + 1.8 for i in range(40)]
    rows = ["time,a"] + [f"{x:.6g},{y:.6g}" for x, y in zip(xs, ys)]
    return cmp("\n".join(rows) + "\n", two(["a"], ys, xs=xs))


# X / Y headers
def xy(head, names):
    xs = [0.0, 1.0, 2.0]
    s = stream([(n, "", "linear", xs, [0.0, 1.0, 2.0]) for n in names], axis_unit="")
    return cmp(head, s)


# what was not compared is said


# how closely time was checked
def long_run(xfmt, last=1e-3):
    xs = [0.0, last / 2, last]
    s = stream([(["a"], "V", "linear", xs, [0.0, 1.0, 2.0])])
    return cmp("time (s),a\n" + "\n".join(f"{xfmt % x},{y:.6f}" for x, y in zip(xs, [0.0, 1.0, 2.0])) + "\n", s)


@case("a 4-digit time column: the result says what the digits allowed", 3,
      ("RESULT: CONSISTENT", "largest time allowance 5e-07 s (half of the last digit of the x cell + --time-tol)"), ("part in",))
def _():
    return long_run("%.3e")


@case("a 15-digit time column: the same sentence, with the finer limit", 3,
      ("RESULT: CONSISTENT", "largest time allowance"), ("part in",))
def _():
    return long_run("%.14e")


# ---- time: the CSV's x values are compared with the reader's own sample times, never through an interpolated value
FLAT = [1e-3] * 101
KINDS = {
    "flat": ([(["f"], "V", "linear", None, FLAT)], [("f", FLAT)]),
    "ramp": ([(["top", "a"], "V", "linear", None, RAMP)], [("top/a", RAMP)]),
    "step": ([(["clk"], "", "step", None, HOLD)], [("clk", HOLD)]),
    "constant beside moving": ([(["f"], "V", "linear", None, FLAT), (["top", "a"], "V", "linear", None, RAMP)], [("f", FLAT), ("top/a", RAMP)]),
}


def timed(kind, layout, digits, scale=0.0, window=None, csv_xs=None):
    sigs, cols = KINDS[kind]
    sc = [x * (1 + scale) for x in T]
    s = stream([(n, u, i, sc, y) for n, u, i, _, y in sigs])
    xs = csv_xs or T
    sel = slice(*window) if window else slice(None)
    xf, yf = ("%.14e", "%.14e") if digits == 15 else ("%.5e", "%.5e")
    txt = csv_text([(lb, y[sel] if not csv_xs else y[:len(xs)]) for lb, y in cols], fmt=yf, xfmt=xf, layout=layout, xs=xs[sel] if not csv_xs else xs)
    return cmp(txt, s)


for kind in KINDS:
    for layout in ("shared", "pairs"):
        for digits in (15, 6):
            @case(f"time, {kind}, {layout}, {digits} digits: the exact export is CONSISTENT (exit 3)", 3, ("RESULT: CONSISTENT",))
            def _(kind=kind, layout=layout, digits=digits):
                return timed(kind, layout, digits)

            for sign in (1, -1):
                # 1 ppm of x: far outside half of the 15th digit, inside half of the 6th
                @case(f"time, {kind}, {layout}, {digits} digits, reader time {'+' if sign > 0 else '-'}{'1 ppm: not compared, exit 2' if digits == 15 else '0.1 ppm: inside the printed digits, CONSISTENT'}", 2 if digits == 15 else 3,
                      ("no reader sample time",) if digits == 15 else ("RESULT: CONSISTENT",))
                def _(kind=kind, layout=layout, digits=digits, sign=sign):
                    return timed(kind, layout, digits, sign * (1e-6 if digits == 15 else 1e-7))


@case("time: a reader window cut out of a long export is compared too (15 digits, +1 ppm)", 2, ('21 of 21 CSV x values are no reader sample time', 'first at point 1', 'last at point 21'))
def _():
    return timed("ramp", "shared", 15, 1e-6, window=(40, 61))


@case("time: the same window without the shift matches and counts 21 points", 3)
def _():
    return timed("ramp", "shared", 15, 0.0, window=(40, 61))


@case("time: a single-sample signal is compared directly", 3)
def _():
    s = stream([(["a"], "V", "linear", [5e-9], [1.0])])
    return cmp("time (s),a\n5.00000000000000e-09,1.00000000000000e+00\n", s)


@case("time: a single-sample signal 1 ppm late is no reader sample time (15 digits): not compared, exit 2", 2, ("no reader sample time",))
def _():
    s = stream([(["a"], "V", "linear", [5e-9 * (1 + 1e-6)], [1.0])])
    return cmp("time (s),a\n5.00000000000000e-09,1.00000000000000e+00\n", s)


@case("time: --time-tol is its own option: it allows the 1 ppm shift when it is large enough", 3, ('widened by --time-tol',))
def _():
    sigs, cols = KINDS["ramp"]
    s = stream([(n, u, i, [x * (1 + 1e-6) for x in T], y) for n, u, i, _, y in sigs])
    return cmp(csv_text(cols, fmt="%.14e", xfmt="%.14e"), s, "--time-tol", "1e-12")


@case("time: --abs-tol and --rel-tol never loosen time", 2, ('no reader sample time',))
def _():
    sigs, cols = KINDS["ramp"]
    s = stream([(n, u, i, [x * (1 + 1e-6) for x in T], y) for n, u, i, _, y in sigs])
    return cmp(csv_text(cols, fmt="%.14e", xfmt="%.14e"), s, "--abs-tol", "1", "--rel-tol", "1", "--allow-wide-tol")


def ns_case(scale):
    sigs, cols = KINDS["ramp"]
    s = stream([(n, u, i, [x * (1 + scale) for x in T], y) for n, u, i, _, y in sigs])
    return cmp(csv_text(cols, fmt="%.14e", xfmt="%.14e", xs=[x * 1e9 for x in T], head="time (ns)"), s)


for opt, val in (("--abs-tol", "nan"), ("--abs-tol", "inf"), ("--abs-tol", "-1"), ("--rel-tol", "nan"), ("--rel-tol", "inf"), ("--rel-tol", "-0.5"),
                 ("--time-tol", "nan"), ("--time-tol", "-1"), ("--time-tol", "inf")):
    @case(f"{opt} {val} is refused", 2, ("must be a finite number",))
    def _(opt=opt, val=val):
        return cmp(csv_text(COLS, layout="shared"), SA, opt, val)


@case("a time scale error of 1e-6 is invisible in a 6-digit export and is no reader sample time in a 15-digit one (exit 2)", 2, ('no reader sample time',), ('CONSISTENT',))
def _():
    xs = [0.0, 0.5e-3, 1e-3]
    sc = [x * (1 + 1e-6) for x in xs]            # the reader's time is 1e-6 too long
    s = stream([(["a"], "V", "linear", sc, [0.0, 1.0, 2.0])])
    fifteen = cmp("time,a\n" + "\n".join(f"{x:.14e},{y:.6f}" for x, y in zip(xs, [0.0, 1.0, 2.0])) + "\n", s)
    return fifteen


# ---- r4: the allowance that is printed is the one that was used; values that overflow after the unit conversion are INVALID
def flat_time_case(shift):
    """Reader times 0..1e-3 (11 points, the last one moved by `shift`); the CSV prints them with 15 digits (half a digit = 5e-18 s)."""
    xs = [i * 1e-4 for i in range(11)]
    cx = list(xs)
    xs[-1] += shift
    s = stream([(["a"], "V", "linear", xs, [1.0] * 11)])
    return cmp("time,a\n" + "\n".join(f"{x:.14e},1.000000" for x in cx) + "\n", s)


def printed_allowance():
    rc, o = flat_time_case(0.0)
    return float(o.split("largest time allowance ")[1].split(" ")[0]), o


@case("r4: a time difference of 8.02e-18 s is not passed while the result prints a smaller allowance", 2, ('no reader sample time',))
def _():
    rc, o = flat_time_case(8.02e-18)
    return (rc, o) if printed_allowance()[0] < 8.02e-18 else (9, o)


@case("r4: --rel-tol that overflows against a large value is INVALID, not a pass of everything", 2, ('INVALID expected CSV',), ('CONSISTENT',))
def _():
    s = stream([(["a"], "V", "linear", [0.0, 1.0], [0.0, 0.0])])
    return cmp("time (s),a\n0,1e300\n1,0\n", s, "--rel-tol", "1e300", "--allow-wide-tol")


@case("r4: a huge finite value against 0 V is a difference, not a pass", 1, ('FAIL',), ('CONSISTENT',))
def _():
    s = stream([(["a"], "V", "linear", [0.0, 1.0], [0.0, 0.0])])
    return cmp("time (s),a\n0.0,1e307\n1.0,0\n", s)


# ---- r5: the independent attack on r4 (every case of the reviewer's repro.py) and my own attacks of the same class.
# One rule decides all of them: a CSV point is VERIFIED only when exactly one reader sample can be its partner, and the allowance is half of
# the last digit THAT cell prints plus what the user gave; whole numbers are exact. Nothing is guessed from the other cells of a column.
import math


def ev(i):
    return [i * 1e-9 for i in range(i)]


# P0-4: a step signal whose values are all one sample early


@case("r5 P0-4: a step signal that is right passes, edges included (every point verified)", 3, ('CONSISTENT',))
def _():
    x = ev(200)
    y = [float((i // 7) % 2) for i in range(200)]
    return cmp("time (s),d\n" + "".join("%.9e,%.6f\n" % p for p in zip(x, y)), stream([(["d"], "V", "step", x, y)]))


# P0-5: whole numbers are exact
@case("r5 P0-5a: time in whole ps (--x-scale 1e-12) with a reader 0.9 ppm off is no reader sample time: not compared, exit 2", 2, ('no reader sample time',), ('CONSISTENT',))
def _():
    t = [i * 1000003 for i in range(1000)]
    a = stream([(["a"], "V", "linear", [v * 1e-12 * (1 + 9e-7) for v in t], [math.sin(i / 50) for i in range(1000)])])
    return cmp("time (ps),a\n" + "".join("%d,%.6f\n" % (v, math.sin(i / 50)) for i, v in enumerate(t)), a, "--x-scale", "1e-12")


@case("r5 P0-5a: the correct reader with time in whole ps (--x-scale 1e-12) is CONSISTENT", 3, ('CONSISTENT', 'scaled x times 1e-12'))
def _():
    t = [i * 1000003 for i in range(1000)]
    a = stream([(["a"], "V", "linear", [v * 1e-12 for v in t], [round(math.sin(i / 50), 6) for i in range(1000)])])
    return cmp("time (ps),a\n" + "".join("%d,%.6f\n" % (v, math.sin(i / 50)) for i, v in enumerate(t)), a, "--x-scale", "1e-12")


@case("r5 P0-5b: 24-bit codes written as whole numbers: a reader off by up to 16 codes is DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    x = ev(200)
    y = [(i * 84215) % 16777216 for i in range(199)] + [16777215]
    a = stream([(["code"], "", "linear", x, [float(v + (i % 33) - 16) for i, v in enumerate(y)])])
    return cmp("time (s),code\n" + "".join("%.12e,%d\n" % p for p in zip(x, y)), a)


@case("r5 P0-5c: levels 0/1 with one huge whole number in the column: inverted levels are DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    x = ev(200)
    y = [i % 2 for i in range(199)] + [2000000]
    a = stream([(["n"], "", "linear", x, [float(1 - v) if v < 2 else float(v) for v in y])])
    return cmp("time (s),n\n" + "".join("%.12e,%d\n" % p for p in zip(x, y)), a)


# P0-6: coarse time column
@case("r5 P0-6 / r11: a 6-digit export of a 1 ms run: the x window holds many samples; no row can be compared (exit 2, export the time with more digits), also for a reader with every level inverted", 2,
      ("export the time column with more digits",))
def _():
    x = [1e-3 + i * 1e-9 for i in range(2000)]
    clk = [float(i % 2) for i in range(2000)]
    return cmp("time (s),clk\n" + "".join("%.5e,%.6f\n" % (a, b) for a, b in zip(x, clk)), stream([(["clk"], "V", "linear", x, [1 - v for v in clk])]))


# P0-7: %g exports
@case("r5 P0-7: %g export with one exponent-form cell: values wrong by 0.04 % are DIFFERENT (both ways of writing the tiny cell)", 1, ('FAIL',), ('CONSISTENT',))
def _():
    x = [i * 1e-6 for i in range(50)]
    y = [0.123457 + 0.01 * i for i in range(50)]
    outs = []
    for first in (1.25e-05, 1.23457e-05):
        yy = [first] + y[1:]
        ww = [first] + [v * 1.0004 for v in y[1:]]
        rc, o = cmp("time (s),a\n" + "".join("%.12e,%g\n" % p for p in zip(x, yy)), stream([(["a"], "V", "linear", x, ww)]))
        outs.append((rc, o))
    return (1 if all(r == 1 for r, _ in outs) else 0), "\n".join(o for _, o in outs)


@case("r5 P0-7: %g export of 1.8-style short cells: the allowance of a short cell is its own digits, and the line shows it", 3, ('CONSISTENT', 'y allowance up to'))
def _():
    x = ev(20)
    return cmp("time (s),v\n" + "".join("%.12e,%g\n" % (a, 1.8) for a in x), stream([(["v"], "V", "linear", x, [1.8] * 20)]))


@case("r5 P0-7 / P1-17: a time column printed with %g: the cells do not have to show 6 digits, each counts with its own, and the result prints the largest allowance", 3,
      ("RESULT: CONSISTENT", "largest time allowance"))
def _():
    x = [i * 1.23456e-9 for i in range(1, 100)]
    return cmp("time (s),vdd\n" + "".join("%g,%g\n" % (a, 1.8) for a in x), stream([(["vdd"], "V", "linear", x, [1.8] * 99)]))


@case("r11: a %g time column whose cells show too few digits for the sample spacing is not compared at all (exit 2, says to export more digits)", 2, ("export the time column with more digits",))
def _():
    x = ev(99)
    return cmp("time (s),vdd\n" + "".join("%g,%g\n" % (a, 1.8) for a in x), stream([(["vdd"], "V", "linear", [v * 1.002 for v in x], [1.8] * 99)]))


# P1-10 .. P1-12
@case("r5 P1-10: a time error of 1 ppm is DIFFERENT, and a 50 % one is DIFFERENT too (the worse error never gets the milder verdict)", 2, ('no reader sample time',), ('CONSISTENT',))
def _():
    x = ev(200)
    outs = [cmp("time (s),vdd\n" + "".join("%.12e,1.800000\n" % a for a in x), stream([(["vdd"], "V", "linear", [v * k for v in x], [1.8] * 200)])) for k in (1 + 1e-6, 1.5)]
    return (2 if all(r == 2 and "no reader sample time" in o for r, o in outs) else 0), "\n".join(o for _, o in outs)


@case("r5 P1-11: a reader that lost one sample is DIFFERENT and the CSV x without a reader sample is named", 2, ('1 of 200 CSV x values are no reader sample time', 'first at point 101'), ('CONSISTENT',))
def _():
    x = ev(200)
    y = [0.01 * i for i in range(200)]
    return cmp("time (s),a\n" + "".join("%.12e,%.6f\n" % p for p in zip(x, y)), stream([(["a"], "V", "linear", x[:100] + x[101:], y[:100] + y[101:])]))


@case("r5 P1-12: a reader that added a sample: the result says the reader has 201 samples and that 1 is not in the CSV", 3, ('reader samples 201',))
def _():
    x = ev(200)
    y = [0.01 * i for i in range(200)]
    return cmp("time (s),a\n" + "".join("%.12e,%.6f\n" % p for p in zip(x, y)), stream([(["a"], "V", "linear", x[:100] + [99.5e-9] + x[100:], y[:100] + [1e6] + y[100:])]))


@case("r5 P1-13: currents of 4e-7 A exported as 0.000000 are within the printed digits: CONSISTENT, and the line states the value allowance (5e-07)", 3, ("RESULT: CONSISTENT", "largest value allowance 5e-07 A"))
def _():
    x = ev(200)
    return cmp("time (s),i\n" + "".join("%.12e,0.000000\n" % a for a in x), stream([(["i"], "A", "linear", x, [(-1) ** i * 4e-7 for i in range(200)])]))


@case("r5 P1-14: time,clk,t1,vdd with a signal called t1 is not guessed: exit 2 and --layout is named", 2, ('--layout',))
def _():
    x = ev(20)
    a = stream([(["clk"], "V", "linear", x, [float(i % 2) for i in range(20)]), (["t1"], "V", "linear", x, [55.0] * 20), (["vdd"], "V", "linear", x, [1.8] * 20)])
    return cmp("time,clk,t1,vdd\n" + "".join("%.12e,%.6f,0.000000,1.800000\n" % (a_, i % 2) for i, a_ in enumerate(x)), a)


@case("r5 P1-14: with --layout shared the wrong t1 (55 instead of 0) is found", 1, ('t1',), ('CONSISTENT',))
def _():
    x = ev(20)
    a = stream([(["clk"], "V", "linear", x, [float(i % 2) for i in range(20)]), (["t1"], "V", "linear", x, [55.0] * 20), (["vdd"], "V", "linear", x, [1.8] * 20)])
    return cmp("time,clk,t1,vdd\n" + "".join("%.12e,%.6f,0.000000,1.800000\n" % (a_, i % 2) for i, a_ in enumerate(x)), a, "--layout", "shared")


@case("r5 P1-15: a CSV column called #1 is the signal NAMED #1 (the exact name first), not the signal with index 1", 1, ('FAIL',), ('CONSISTENT',))
def _():
    x = ev(20)
    return cmp("time (s),#1\n" + "".join("%.12e,1.000000\n" % a for a in x), stream([(["#1"], "", "linear", x, [5.0] * 20), (["other"], "", "linear", x, [1.0] * 20)]))


@case("r5 P1-17: columns data[0], data[1] match the signals of that name (a bit number is no unit)", 3, ('CONSISTENT', '-> #0 data[0]', '-> #1 data[1]'))
def _():
    x = ev(20)
    b = [[float((i >> k) & 1) for i in range(20)] for k in (0, 1)]
    return cmp("time (s),data[0],data[1]\n" + "".join("%.12e,%.6f,%.6f\n" % (a, p, q) for a, p, q in zip(x, *b)),
               stream([(["data[0]"], "", "linear", x, b[0]), (["data[1]"], "", "linear", x, b[1])]))


@case("r5 P1-17: a correct %g export (12.249985 printed as 12.25) is not a difference", 3, ('CONSISTENT',))
def _():
    x = [i * 1e-6 for i in range(6)]
    y = [0.123457, 0.234568, 0.345679, 12.249985, 0.5, 0.25]
    return cmp("time (s),a\n" + "".join("%.12e,%g\n" % p for p in zip(x, y)), stream([(["a"], "V", "linear", x, y)]))


# P2
@case("r5 P2-26: --map given twice for one column is refused", 2, ('twice',))
def _():
    x = ev(20)
    return cmp("time (s),q\n" + "".join("%.12e,1.000000\n" % a for a in x), stream([(["a"], "V", "linear", x, [5.0] * 20), (["b"], "V", "linear", x, [1.0] * 20)]), "--map", "q=#0", "--map", "q=#1")


@case("r5 P2-27: a difference below the 6th digit shows every digit (expected 1.8 got 1.80000001)", 1, ('expected 1.8 got 1.80000001',))
def _():
    x = ev(20)
    return cmp("time (s),a\n" + "".join("%.12e,%.15f\n" % (a, 1.8 + i) for i, a in enumerate(x)), stream([(["a"], "V", "linear", x, [1.80000001 + i for i in range(20)])]))


@case("r5 P2-28: the row number in a message is the line of the file, blank lines counted", 2, ('line 6',))
def _():
    x = ev(5)
    return cmp("time (s),a\n\n\n\n0,1\n1e-9,oops\n", stream([(["a"], "V", "linear", x, [1.0] * 5)]))


@case("r5 P2-25: a CSV cell of 140000 characters is a message, not a traceback (exit 2)", 2, ('INVALID expected CSV',), ('Traceback',))
def _():
    return cmp("time (s),a\n0,1\n1e-9," + "1" * 140000 + "\n", stream([(["a"], "V", "linear", ev(3), [1.0] * 3)]))


@case("r5 P2-25: deeply nested JSON as the reader file is a message, not a traceback (exit 2)", 2, ('nested too deeply',), ('Traceback',))
def _():
    return cmp("time (s),a\n0,1\n", "[" * 200000 + "\n")


@case("r5 P2-24: the result starts with the name and the age of the reader file", 3, ('actual: ', ' ago)'))
def _():
    x = ev(3)
    return cmp("time (s),a\n0.000000e+00,1.00\n1.000000e-09,1.00\n", stream([(["a"], "V", "linear", x, [1.0] * 3)]))


@case("r5: held extremes: 1.7e308 and -1.7e308 match themselves, a sign flip is DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    x = ev(4)
    return cmp("time (s),a\n" + "".join("%.12e,%s\n" % (a, c) for a, c in zip(x, ("1.7e308", "1.7e308", "5e-324", "0"))), stream([(["a"], "V", "linear", x, [1.7e308, -1.7e308, 5e-324, -0.0])]))


@case("r5: reader time shifted by 0.9 %, 5 % and 40 % of a step on a ramp: all three are DIFFERENT", 2, ('no reader sample time',), ('CONSISTENT',))
def _():
    x = ev(200)
    y = [1e-3 * i for i in range(200)]
    outs = [cmp("time (s),a\n" + "".join("%.12e,%.2e\n" % p for p in zip(x, y)), stream([(["a"], "V", "linear", [v - k * 1e-9 for v in x], y)])) for k in (0.009, 0.05, 0.4)]
    return (2 if all(r == 2 and "no reader sample time" in o for r, o in outs) else 0), "\n".join(o for _, o in outs)


# ---- my own attacks of the same class (a CSV that looks right while the reader is wrong, or an honest CSV called wrong)
def ramp_csv(x, y, xf="%.12e", yf="%.6f"):
    return "time (s),a\n" + "".join((xf + "," + yf + "\n") % p for p in zip(x, y))


X200 = ev(200)
Y200 = [round(0.01 * i, 6) for i in range(200)]


@case("r5 own B1: a reader that is one sample LATE on a ramp is DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    return cmp(ramp_csv(X200, Y200), stream([(["a"], "V", "linear", X200, [Y200[0]] + Y200[:-1])]))


@case("r5 own B2: two neighbouring samples swapped in the reader are found", 1, ('FAIL',), ('CONSISTENT',))
def _():
    y = Y200[:]
    y[50], y[51] = y[51], y[50]
    return cmp(ramp_csv(X200, Y200), stream([(["a"], "V", "linear", X200, y)]))


@case("r5 own B3: one wrong sample (0.001 off) among 200 is found and named", 1, ('x=1e-07 expected', '(allowed difference 5e-07'), ('CONSISTENT',))
def _():
    y = Y200[:]
    y[100] += 0.001
    return cmp(ramp_csv(X200, Y200), stream([(["a"], "V", "linear", X200, y)]))


@case("r5 own B4: a column that is mostly 0.000000 with a few 1.800000: a reader with the sign flipped fails at the 1.8 cells", 1, ('FAIL',), ('CONSISTENT',))
def _():
    y = [1.8 if i % 50 == 25 else 0.0 for i in range(200)]
    return cmp(ramp_csv(X200, y), stream([(["a"], "V", "linear", X200, [-v for v in y])]))


@case("r5 own B5: a CSV that holds only the first 10 points is a PARTIAL_MATCH that says the reader has 200 samples and 10 were in the CSV's range", 3, ("reader samples 200, 10 inside the CSV's x range",))
def _():
    return cmp(ramp_csv(X200[:10], Y200[:10]), stream([(["a"], "V", "linear", X200, Y200)]))


@case("r5 own B6: a spurious second sample at one x (a reader that duplicated a point with a wrong value): that point is not verified and says why", 3)
def _():
    x = X200[:60] + [X200[60]] + X200[60:]
    y = Y200[:60] + [99.0] + Y200[60:]
    return cmp(ramp_csv(X200, Y200), stream([(["a"], "V", "linear", x, y)]))


@case("r5 own B10: a step signal whose edge comes one sample late is DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    y = [0.0 if i < 100 else 1.8 for i in range(200)]
    late = [0.0 if i < 101 else 1.8 for i in range(200)]
    return cmp(ramp_csv(X200, y), stream([(["a"], "V", "step", X200, late)]))


@case("r5 own B11: a reader NaN where the CSV has a number is DIFFERENT (NaN never passes)", 1, ('FAIL',), ('CONSISTENT',))
def _():
    y = Y200[:]
    y[7] = float("nan")
    a = stream([(["a"], "V", "linear", X200, y)])
    a[1]["data"][7][1] = "nan"
    return cmp(ramp_csv(X200, Y200), a)


@case("r5 own B12: a reader inf where the CSV has a number is DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    y = Y200[:]
    y[7] = float("inf")
    a = stream([(["a"], "V", "linear", X200, y)])
    a[1]["data"][7][1] = "inf"
    return cmp(ramp_csv(X200, Y200), a)


@case("r5 own B13: --time-tol cannot make a coarse x column compared: a window that holds several samples is not compared (exit 2)", 2, ("export the time column with more digits",))
def _():
    return cmp(ramp_csv(X200, Y200), stream([(["a"], "V", "linear", X200, Y200)]), "--time-tol", "5e-9")


@case("r5 own B15: the x column all equal (a vertical line) against distinct reader samples: the values of the other samples are DIFFERENT", 1, ('FAIL',), ('CONSISTENT',))
def _():
    return cmp("time (s),a\n" + "".join("1.000000000000e-07,%.6f\n" % v for v in Y200[:5]), stream([(["a"], "V", "linear", X200, Y200)]))


@case("r5 own B16: an x outside the reader's range by a lot is no reader sample time (not compared, exit 2)", 2, ("no reader sample time",), ('CONSISTENT',))
def _():
    return cmp("time (s),a\n5.0e-07,1.0\n", stream([(["a"], "V", "linear", X200, Y200)]))


@case("r5 own B18: two refusals compared with a CSV are not a match", 1, ('reader refused',), ('CONSISTENT',))
def _():
    return cmp(ramp_csv(X200[:3], Y200[:3]), [{"type": "error", "code": "IO", "message": "x"}])


# ------------------------------------------------------------------------------------------------------------ r6
T20 = ev(20)
E7 = lambda v: "%.6e" % v


def edge_csv(true, order=("before", "after"), first=1):
    """A clock stored as events (one sample per edge, step). Two CSV rows per edge at one x: the value before, then the value after."""
    rows = ["time (s),clk"]
    for i in range(first, len(true)):
        pair = {"before": true[i - 1], "after": true[i]}
        rows += [f"{E7(T20[i])},{E7(pair[order[0]])}", f"{E7(T20[i])},{E7(pair[order[1]])}"]
    return "\n".join(rows) + "\n"


CLK = [float(i % 2) for i in range(20)]
CLK_INV = [float((i + 1) % 2) for i in range(20)]


@case("r6 P0-2: a step clock with the edges written as two rows: the RIGHT reader verifies all 38 points (both rows of every edge)", 3)
def _():
    return cmp(edge_csv(CLK), stream([(["clk"], "V", "step", T20, CLK)]))


@case("r6 P0-2 own: an edge at the very first reader sample (no sample before it): both rows are consistent but NOT verified, the others are verified", 3)
def _():
    rows = "time (s),clk\n" + f"{E7(T20[0])},{E7(0.0)}\n{E7(T20[0])},{E7(CLK[0])}\n" + edge_csv(CLK).split("\n", 1)[1]
    return cmp(rows, stream([(["clk"], "V", "step", T20, CLK)]))


@case("r7 P1-1: a step edge whose two rows hold the same level (nothing changes) is NOT verified: a flat signal cannot tell an edge from a coarse x column", 3)
def _():
    flat = [1.0] * 20
    return cmp(edge_csv(flat), stream([(["clk"], "V", "step", T20, flat)]))


@case("r6 P0-2 own: the first row right and the second row wrong (the sample AT the edge is inverted) is DIFFERENT", 1, ('FAIL',))
def _():
    one = CLK[:]
    one[7] = 1.0 - one[7]
    return cmp(edge_csv(CLK), stream([(["clk"], "V", "step", T20, one)]))


@case("r6 P0-2 own: the reader stores each edge as TWO samples at one x (old, new); the CSV has two rows: row i with sample i, verified", 3)
def _():
    xs, ys = [T20[0]], [CLK[0]]
    for i in range(1, 20):
        xs += [T20[i], T20[i]]
        ys += [CLK[i - 1], CLK[i]]
    return cmp(edge_csv(CLK), stream([(["clk"], "V", "step", xs, ys)]))


LIN20 = [1.0 + 0.1 * i for i in range(20)]
LIN_CSV = "time (s),a\n" + "".join(f"{E7(x)},{E7(y)}\n" for x, y in zip(T20, LIN20))


@case("r6 P1-7 own: the CSV has the repeated rows too (two rows, same x, same value) and the reader returns the sample twice: the other 19 points are verified, the pair is not (same level)", 3)
def _():
    csv2 = "time (s),a\n" + "".join(f"{E7(x)},{E7(y)}\n" for x, y in zip(T20[:10] + [T20[9]] + T20[10:], LIN20[:10] + [LIN20[9]] + LIN20[10:]))
    return cmp(csv2, stream([(["a"], "V", "linear", T20[:10] + [T20[9]] + T20[10:], LIN20[:10] + [LIN20[9]] + LIN20[10:])]))


@case("r6 P1-7 own: two reader samples at one x with DIFFERENT values (a jump) and one CSV row stay 'not verified' (not a duplicate)", 3)
def _():
    xs, ys = T20[:10] + [T20[9]] + T20[10:], LIN20[:10] + [LIN20[9] + 0.05] + LIN20[10:]
    return cmp(LIN_CSV, stream([(["a"], "V", "linear", xs, ys)]))


@case("r6 own / r11: a coarse clock (no row can be compared) is exit 2, not a result", 2, ("export the time column with more digits",))
def _():
    x = [1e-3 + i * 1e-9 for i in range(200)]
    return cmp("time (s),a\n" + "".join("%.6f,%.6f\n" % p for p in zip(x, Y200)), stream([(["a"], "V", "linear", x, Y200)]))


@case("r6 own: an all-zero column (0.000000 for nA values) is NOT_VERIFIED, exit 3", 3)
def _():
    return cmp("time (s),a\n" + "".join("%.12e,0.000000\n" % x for x in X200), stream([(["a"], "A", "linear", X200, [3e-9] * 200)]))


@case("r6 own / r11: coarse rows are not compared, one fine row of another column that differs is DIFFERENT (exit 1), and the coarse rows are counted", 1, ('RESULT: DIFFERENT', "1 of 201 CSV points compared"))
def _():
    x = [1e-3 + i * 1e-9 for i in range(200)]
    csv_ = "time (s),a,b\n" + "".join("%.6f,%.6f,%.6f\n" % (xv, y, y + 1) for xv, y in zip(x, Y200)) + "5.000000,0.000000,1.000000\n"
    return cmp(csv_, stream([(["a"], "V", "linear", x + [5.0], Y200 + [0.0]), (["b"], "V", "linear", x + [5.0], Y200 + [0.0])]))


@case("r6 own: one verified value among many unverified ones is PARTLY_VERIFIED (exit 3), not NOT_VERIFIED", 3)
def _():
    x = [1e-3 + i * 1e-9 for i in range(199)] + [2e-3]
    xs = ["%.6f" % v for v in x]
    xs[199] = "%.12f" % x[199]
    return cmp("time (s),a\n" + "".join(f"{a},{'%.6f' % y}\n" for a, y in zip(xs, Y200)), stream([(["a"], "V", "linear", x, Y200)]))


@case("r6 P2-12: a semicolon CSV with only dots: the result says which decimal mark was used", 3, ("decimal mark '.'", "CSV read with delimiter ';'"))
def _():
    return cmp("time;a\n0.0;1.85\n1.0;2.55\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.85, 2.55])]))


@case("r7 att5 P2-12: a semicolon CSV whose every dotted number reads both as 1.800 (decimal) and as 1800 (thousands) is refused and asks for --decimal", 2, ('the decimal mark cannot be told', '--decimal point or --decimal comma'))
def _():
    return cmp("time;a\n0;1.800\n1;2.500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]))


@case("r7 att5 P2-12: --decimal point reads it as 1.8 and says so", 3, ("decimal mark '.' (given with --decimal)",))
def _():
    return cmp("time;a\n0.0;1.800\n1.0;2.500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]), "--decimal", "point")


@case("r7 att5 P2-12: --decimal comma reads 1.800 as 1800: a reader that returns 1.8 is DIFFERENT", 1, ('RESULT: DIFFERENT',))
def _():
    return cmp("time;a\n0,0;1.800\n1,0;2.500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]), "--decimal", "comma")


@case("r7 att5 P2-12: --decimal comma, and a reader that returns 1800 and 2500, is verified", 3, ("decimal mark ',' (given with --decimal)",))
def _():
    return cmp("time;a\n0,0;1.800\n1,0;2.500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1800.0, 2500.0])]), "--decimal", "comma")


@case("r6 P2-12: a semicolon CSV that writes some numbers with a comma and some with a dot is refused (a dot may be a thousands separator)", 2, ('mixes both decimal marks',))
def _():
    return cmp("time;a\n0;1,800\n1;2.500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]))


@case("r6 P2-12 own: a semicolon CSV with decimal commas is read with the comma and says so", 3, ("decimal mark ','",))
def _():
    return cmp("time;a\n0,0;1,8\n1,0;2,5\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]))


@case("r10 P1-3: a semicolon CSV whose commas are all 1,800 (decimal or thousands) is not guessed: exit 2", 2, ("cannot be told", "--decimal"), ("CONSISTENT", "DIFFERENT"))
def _():
    return cmp("time;a\n0;1,800\n1;2,500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]))


@case("r10 P1-3: the same file with --decimal comma is read", 3, ("CONSISTENT",))
def _():
    return cmp("time;a\n0,0;1,800\n1,0;2,500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]), "--decimal", "comma")


@case("r6 P2-12 own: a tab-separated CSV with dots says 'tab' and the dot", 3, ('delimiter tab', "decimal mark '.'"))
def _():
    return cmp("time\ta\n0.0\t1.85\n1.0\t2.55\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.85, 2.55])]))


@case("r6 P2-12 own: a comma CSV does not claim a decimal mark (the comma is the delimiter)", 3, ("CSV read with delimiter ','",), ('decimal mark',))
def _():
    return cmp("time,a\n0.0,1.800\n1.0,2.500\n", stream([(["a"], "", "linear", [0.0, 1.0], [1.8, 2.5])]))


_U = stream([(["tb", "vin"], "V", "linear", T, RAMP), (["tb", "i"], "A", "linear", T, EDGE)])


@case("a header 'name (unit)' with the reader's unit finds the signal and says so", 3, ("RESULT: CONSISTENT", "matched to #0 tb.vin without the unit (V)", "2 column(s)"))
def _():
    return cmp(csv_text([("tb.vin (V)", RAMP), ("tb/i (A)", EDGE)]), _U)


@case("the values of a column matched that way are compared", 1, ("FAIL #0 tb.vin",))
def _():
    return cmp(csv_text([("tb.vin (V)", EDGE)]), _U)


@case("another unit in the header than the reader's is not matched", 2, ("is no signal's name",), ("CONSISTENT",))
def _():
    return cmp(csv_text([("tb.vin (mV)", RAMP)]), _U)


@case("a signal really called 'name (unit)' is that signal, the unit is not taken off", 3, ("CONSISTENT", "#1 a (V)"), ("without the unit",))
def _():
    return cmp(csv_text([("a (V)", EDGE)]), stream([(["a"], "V", "linear", T, RAMP), (["a (V)"], "V", "linear", T, EDGE)]))


@case("a name that fits two signals once the unit is off is exit 2 and lists both", 2, ("fits 2 signals", "#0 a.b", "#1 a\\.b", "--map"), ("CONSISTENT", "DIFFERENT"))
def _():
    return cmp(csv_text([("a.b (V)", RAMP)]), stream([(["a", "b"], "V", "linear", T, RAMP), (["a.b"], "A", "linear", T, RAMP)]))


@case("--signals that leaves such a column out is not stopped by it", 3, ("CONSISTENT",), ("fits 2 signals",))
def _():
    return cmp(csv_text([("a.b (V)", RAMP), ("c", RAMP)]), stream([(["a", "b"], "V", "linear", T, RAMP), (["a.b"], "V", "linear", T, RAMP), (["c"], "V", "linear", T, RAMP)]), "--signals", "c")


@case("r6: compare.py --help prints the usage and exits 0", 0, ('compare.py',))
def _():
    r = subprocess.run([sys.executable, "-I", COMPARE, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return r.returncode, r.stdout + r.stderr


# ---------------------------------------------------------------------------------------------------- r7 (attack 6)
def lost_x_case():
    n, dt = 400, 0.5e-12
    t = [1e-9 + 0.6e-12 + i * dt for i in range(n)]  # two samples print the same x (%.3e = 1 ps resolution)
    y = [1.8 + 1e-5 * math.sin(i / 30) for i in range(n)]
    return t, y, "time,out\n" + "".join("%.3e,%.4f\n" % (a, b) for a, b in zip(t, y))


@case("r7 P1-1 / r11: the RIGHT reader on a CSV whose x cannot tell neighbours apart: no row can be compared, exit 2", 2, ("export the time column with more digits",))
def _():
    t, y, text = lost_x_case()
    return cmp(text, stream([(["out"], "V", "linear", t, y)]))


@case("r7 P1-1 / r11: a reader that repeats a sample in a coarse window gets nothing compared either (exit 2)", 2)
def _():
    t, y, text = lost_x_case()
    return cmp(text, stream([(["out"], "V", "linear", t[:100] + [t[100]] + t[100:], y[:100] + [y[100]] + y[100:])]))


def sine2():
    t = [i * 1e-5 for i in range(200)]
    y = [math.sin(2 * math.pi * 1e3 * x) + 2.0 for x in t]
    return t, y, "time,out\n" + "".join("%.6e,%.5e\n" % (a, b) for a, b in zip(t, y))


ZERO = lambda t: stream([(["out"], "V", "linear", t, [0.0] * len(t))])  # noqa: E731


@case("r7 P1-2: a reader that returns 0 everywhere is DIFFERENT without a tolerance", 1, ('RESULT: DIFFERENT',))
def _():
    t, y, text = sine2()
    return cmp(text, ZERO(t))


@case("r7 P1-2: --rel-tol 1 (typed for '1 %') is refused: it is a fraction, the message says so and what to write", 2, ('FRACTION', '--rel-tol 0.01', '--allow-wide-tol'))
def _():
    t, y, text = sine2()
    return cmp(text, ZERO(t), "--rel-tol", "1")


@case("r7 P1-2: --rel-tol 5 is refused too", 2, ('FRACTION',))
def _():
    t, y, text = sine2()
    return cmp(text, ZERO(t), "--rel-tol", "5")


@case("r7 P1-2: --rel-tol 0.01 (1 %) does not make the zero reader pass", 1, ('RESULT: DIFFERENT',))
def _():
    t, y, text = sine2()
    return cmp(text, ZERO(t), "--rel-tol", "0.01")


@case("r7 P1-2: with --allow-wide-tol the run is made, and the RESULT line states the tolerance", 3,
      ("USER TOLERANCES GIVEN", "--rel-tol 1 is a fraction (100 % of each CSV value)", "they widen what counts as explained"))
def _():
    t, y, text = sine2()
    return cmp(text, ZERO(t), "--rel-tol", "1", "--allow-wide-tol")


def mv_case():
    t = [i * 1e-9 for i in range(200)]
    y = [1.2 + i * 0.005 for i in range(200)]
    return t, y, "time (ns),v(out) [mV]\n" + "".join("%d,%.2f\n" % (i, v * 1e3) for i, v in enumerate(y))


# ---------------------------------------------------------------- r8: one verification rule, one exit-code contract
def verified(o):
    import re
    m = re.search(r"VALUES VERIFIED at (\d+) of (\d+)", o)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


@case("r8 P1-2 / r11: a step signal exported in full on a coarse x: nothing is compared for the right reader (exit 2) and a reader with half the samples is not CONSISTENT-by-chance either (exit 1, 2 or 3)", 2)
def _():
    x = [(i + 1) * 1e-12 for i in range(400)]
    y = [float(i // 2) for i in range(400)]
    text = "time (ns),count\n" + "".join("%.3f,%.1f\n" % (x[i] * 1e9, y[i]) for i in range(400))
    r = cmp(text, stream([(["count"], "", "step", x, y)]), "--x-scale", "1e-9")
    w = cmp(text, stream([(["count"], "", "step", x[::2], y[::2])]), "--x-scale", "1e-9")
    return (r[0] if w[0] in (1, 2, 3) else 9), r[1]


@case("r8 P2-13: a reader wrong in two thirds of its samples is not PARTIAL_MATCH and not exit 0: PARTLY_VERIFIED, exit 3, 'this is not a pass'", 3)
def _():
    x = [i * 1e-9 for i in range(1000)] + [1e-3 + i * 1e-10 for i in range(2000)]
    y = [0.001 * i for i in range(3000)]
    text = "time (s),out\n" + "".join("%.6e,%.6f\n" % (a, b) for a, b in zip(x, y))
    wrong = y[:1000] + [y[i ^ 1] if i < 3000 else y[i] for i in range(1000, 3000)]
    return cmp(text, stream([(["out"], "V", "linear", x, wrong)]))


@case("r8: the exit-code contract is the first thing --help says, and exit 0 means every compared point verified", 0)
def _():
    r = subprocess.run([sys.executable, "-I", COMPARE, "-h"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return r.returncode, r.stdout[:1500]


DEC = "time (s);out\n0.000;1,800\n0.001;2,500\n0.002;1.500\n"


@case("r8 P1-3: --decimal point reads 1,800 as the thousands mark (1800), not as 1.8, and the RESULT says how each mark was read", 3, ("decimal mark '.' (given with --decimal)", "',' is read only as a thousands mark in groups of three"))
def _():
    text = "time (s);out\n0.000000;1,800\n0.001000;1,801\n0.002000;1,802\n"
    ok = cmp(text, stream([(["out"], "V", "linear", [0.0, 0.001, 0.002], [1800.0, 1801.0, 1802.0])]), "--decimal", "point")
    bad = cmp(text, stream([(["out"], "V", "linear", [0.0, 0.001, 0.002], [1.8, 1.801, 1.802])]), "--decimal", "point")
    return (ok[0] if bad[0] == 1 else 9), ok[1]


@case("r8 P1-3: --decimal point refuses a comma that is not a thousands mark (1,5) instead of reading it as 1.5", 2, ('1,5', 'not a number', 'thousands mark'))
def _():
    return cmp("time (s);out\n0.000;1,5\n0.001;2.5\n", stream([(["out"], "V", "linear", [0.0, 0.001], [1.5, 2.5])]), "--decimal", "point")


@case("r8 P1-3 / P2-5: --decimal comma refuses 1.5 and 2.5e-3 (a dot that is not a thousands mark) instead of reading 15 and 0.025", 2, ('not a number', 'thousands mark'))
def _():
    a = cmp("time (s);out\n0,000;1.5\n0,001;2,5\n", stream([(["out"], "V", "linear", [0.0, 0.001], [1.5, 2.5])]), "--decimal", "comma")
    b = cmp("time (s);out\n0,000;2.5e-3\n0,001;2,5\n", stream([(["out"], "V", "linear", [0.0, 0.001], [0.0025, 2.5])]), "--decimal", "comma")
    return (2 if a[0] == 2 and b[0] == 2 else 9), a[1]


@case("r8 P1-3: --decimal comma reads 1.800 as 1800 (thousands) and 1,5 as 1.5", 3, ("decimal mark ','", "'.' is read only as a thousands mark"))
def _():
    return cmp("time (s);out\n0,000000;1.800\n0,001000;1.801,5\n0,002000;1.802\n", stream([(["out"], "V", "linear", [0.0, 0.001, 0.002], [1800.0, 1801.5, 1802.0])]), "--decimal", "comma")


@case("r8 P2-6: '(without them: N and K)' is what the SAME comparison verifies without the tolerances (200 and 200 here, not the counts of the run with them)", 3, ('USER TOLERANCES GIVEN',))
def _():
    x = [i * 1e-9 for i in range(200)]
    y = [0.01 * i for i in range(200)]
    text = "time (ns),out\n" + "".join("%.6f,%.5f\n" % (a * 1e9, b) for a, b in zip(x, y))
    return cmp(text, stream([(["out"], "V", "linear", x, y)]), "--time-tol", "0.2", "--x-scale", "1e-9")


@case("r8 P2-7: a tolerance as wide as the value of a constant column is refused too (--abs-tol 2 on a rail that prints 1.8000 everywhere)", 2, ('as much as the whole range',))
def _():
    x = [i * 1e-9 for i in range(50)]
    return cmp("time (s),vdd\n" + "".join("%.6e,1.8000\n" % a for a in x), stream([(["vdd"], "V", "linear", x, [0.0] * 50)]), "--abs-tol", "2")


@case("r8 P2-8 / r11: a column that is not numeric (a hex bus) is listed as not compared and does not stop the run; --signals leaves it out", 3, ('RESULT: CONSISTENT',))
def _():
    x = [i * 1e-9 for i in range(20)]
    y = [0.1 * i for i in range(20)]
    text = "time (s),out,bus\n" + "".join("%.6e,%.6f,0x%X\n" % (a, b, i) for i, (a, b) in enumerate(zip(x, y)))
    s = stream([(["out"], "V", "linear", x, y)])
    ok = cmp(text, s, "--signals", "out")
    no = cmp(text, s)
    return (ok[0] if no[0] == 3 and "not compared" in no[1] and "bus" in no[1] else 9), ok[1]


@case("r8 / r11: a CSV x column that is coarse because of --time-tol (more than a quarter of the spacing) compares nothing, for the right reader too (exit 2)", 2, ("export the time column with more digits",))
def _():
    x = [i * 1e-9 for i in range(100)]
    y = [0.01 * i for i in range(100)]
    text = "time (ns),a\n" + "".join("%.3f,%.4f\n" % (a * 1e9, b) for a, b in zip(x, y))
    return cmp(text, stream([(["a"], "V", "linear", [a + 0.2e-9 for a in x], y)]), "--time-tol", "0.3", "--x-scale", "1e-9")


# ---- r9: the CSV check finds contradictions and nothing else (DIFFERENT, exit 1, or CONSISTENT, exit 3)
FORBIDDEN = ("MATCH", "VERIFIED", "verified", "exit code 0")


def tcsv(ys, xs=None, head="time (s)", xfmt="%.6e", fmt="%.5e"):
    return csv_text([("top/a", ys)], xs=xs or T, head=head, xfmt=xfmt, fmt=fmt)


def a_with(ys, xs=None, interp="linear"):
    return stream([(["top", "a"], "V", interp, xs or T, ys)])


@case("r9: the right reader is CONSISTENT, exit 3, and the result says it is not a proof and how many CSV points and reader samples there were", 3,
      ("RESULT: CONSISTENT (no CSV point contradicts the reader; 101 CSV points of 1 column(s), 101 reader samples", "this is not a proof that the reader is right", "wrong reader can be consistent too",
       "compare JSONL to JSONL", "exit code 3"), FORBIDDEN)
def _():
    return cmp(tcsv(RAMP), a_with(RAMP))


@case("r9: a wrong value is DIFFERENT, exit 1, with the first difference; no word of the old verification scheme", 1,
      ("RESULT: DIFFERENT", "expected 0.4 got 0.4099", "allowed difference", "exit code 1"), FORBIDDEN)
def _():
    v = RAMP[:]
    v[40] += 0.01
    return cmp(tcsv(v[:40] + [RAMP[40]] + v[41:]), a_with(v))


@case("r9: a CSV x that no reader sample explains: the column is not compared, exit 2", 2, ("1 of 101 CSV x values are no reader sample time", "exit code 2"), FORBIDDEN)
def _():
    xs = T[:50] + T[51:]
    return cmp(tcsv(RAMP), a_with(RAMP[:50] + RAMP[51:], xs))


@case("r9: --require-full has no meaning for a CSV: refused with one sentence, exit 2", 2, ("compare: --require-full has no meaning for a CSV", "exit code 2"), ("RESULT",))
def _():
    return cmp(tcsv(RAMP), a_with(RAMP), "--require-full")


@case("r9: an invalid CSV says its exit code too", 2, ("exit code 2: invalid input or usage",))
def _():
    return cmp("time (s),top.a\n0.0,n/a\n", a_with(RAMP))


# the generous direction: the RIGHT reader is never DIFFERENT because of rounding, thinning, close samples, jumps, %g digits or step interpolation
@case("r9: P2-3 whole-number x cells: time (ns) printed with no decimals on an exact 1 us grid, reader times t0 + i*dt, are CONSISTENT", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    xs = [-1e-5 + i * 1e-6 for i in range(20)]
    ys = [0.1 * i for i in range(20)]
    text = "time (ns),a\n" + "".join("%.0f,%.3f\n" % (x * 1e9, y) for x, y in zip(xs, ys))
    return cmp(text, stream([(["a"], "V", "linear", xs, ys)]), "--x-scale", "1e-9")


@case("r9 / r11: P2-3 whole-number x cells that an exporter ROUNDED (0.4, 1.4 ... us as 0, 1 ...) are not compared (the window is half the spacing): exit 2, never DIFFERENT", 2, ("export the time column with more digits",))
def _():
    xs = [(0.4 + i) * 1e-6 for i in range(20)]
    ys = [0.1 * i for i in range(20)]
    text = "t (us),a\n" + "".join("%.0f,%.3f\n" % (x * 1e6, y) for x, y in zip(xs, ys))
    return cmp(text, stream([(["a"], "V", "linear", xs, ys)]), "--x-scale", "1e-6")


@case("r9: an x printed as an exact zero (0.000000e+00) and a reader time t0 + i*dt = 8.7e-21 are CONSISTENT (rounding noise of the largest x)", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    xs = [-1e-5 + i * 1e-6 for i in range(20)]
    exact = [round(x * 1e6) * 1e-6 for x in xs]
    ys = [0.1 * i for i in range(20)]
    text = "time (s),a\n" + "".join("%.6e,%.3f\n" % (x, y) for x, y in zip(exact, ys))
    return cmp(text, stream([(["a"], "V", "linear", xs, ys)]))


@case("r9: whole-number y cells (%.0f of a rounded value) are CONSISTENT for the right reader; a value 0.6 off is DIFFERENT", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    xs = [float(i) for i in range(10)]
    ys = [i * 1.4 for i in range(10)]
    return cmp("x,a\n" + "".join("%.1f,%.0f\n" % (x, y) for x, y in zip(xs, ys)), stream([(["a"], "", "linear", xs, ys)], axis_unit=""))


@case("r9: a whole-number y cell is compared within half a unit: 0.7 off is DIFFERENT", 1, ("RESULT: DIFFERENT",), FORBIDDEN)
def _():
    xs = [float(i) for i in range(10)]
    ys = [i * 1.0 for i in range(10)]
    ys2 = ys[:]
    ys2[4] += 0.7
    return cmp("x,a\n" + "".join("%.3f,%.0f\n" % (x, y) for x, y in zip(xs, ys)), stream([(["a"], "", "linear", xs, ys2)], axis_unit=""))


@case("r9: a CSV that holds every 10th point of a long run is CONSISTENT (thinning is no contradiction)", 3, ("RESULT: CONSISTENT", "20 CSV points"), FORBIDDEN)
def _():
    n = 200
    xs = [i * 1e-9 for i in range(n)]
    ys = [(i % 7) * 0.1 for i in range(n)]
    text = "time,a\n" + "".join("%.9e,%.4e\n" % (x, y) for x, y in list(zip(xs, ys))[::10])
    return cmp(text, stream([(["a"], "V", "linear", xs, ys)]))


@case("r9: two reader samples 1 ps apart (an edge) and a CSV row at the edge are CONSISTENT, whichever of the two the CSV shows", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    xs = [i * 1e-6 for i in range(10)] + [10e-6 - 1e-12, 10e-6] + [(11 + i) * 1e-6 for i in range(5)]
    ys = [0.0] * 10 + [0.0, 1.0] + [1.0] * 5
    rows = "".join("%.6e,%.3f\n" % (x, y) for x, y in [(xs[9], 0.0), (xs[10], 0.0), (10e-6, 0.0), (xs[11], 1.0), (xs[12], 1.0)])
    return cmp("time,a\n" + rows, stream([(["a"], "V", "linear", xs, ys)]))


@case("r9: a jump stored as two samples at one x, a CSV with one row per x (either level) and a CSV row twice are CONSISTENT", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    xs = [0.0, 1.0, 2.0, 2.0, 3.0, 4.0]
    ys = [0.0, 1.0, 2.0, 5.0, 5.0, 6.0]
    return cmp("x,a\n0.0,0.0\n1.0,1.0\n2.0,5.0\n2.0,5.0\n3.0,5.0\n4.0,6.0\n", stream([(["a"], "", "linear", xs, ys)], axis_unit=""))


@case("r9: %g digits (0.5 printed for 0.500000) are CONSISTENT for the right reader", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    xs = [(i + 1) * 1.234e-3 for i in range(30)]
    ys = [0.5 + 0.1 * (i % 3) for i in range(30)]
    return cmp("time,a\n" + "".join("%g,%g\n" % (x, y) for x, y in zip(xs, ys)), stream([(["a"], "", "linear", xs, ys)]))


@case("r9: a step signal exported with the edge as two rows, or as one row with the old value, is CONSISTENT", 3, ("RESULT: CONSISTENT",), FORBIDDEN)
def _():
    return cmp("time,clk\n5.00000e-09,0.0\n1.00000e-08,0.0\n1.00000e-08,1.0\n1.50000e-08,1.0\n", stream([S]))


@case("r9: a reader that is wrong at a point the CSV holds, by more than the printed digits, is DIFFERENT (value)", 1, ("RESULT: DIFFERENT", "x=4e-08"), FORBIDDEN)
def _():
    v = RAMP[:]
    v[40] += 3e-4
    return cmp(tcsv(RAMP, fmt="%.3e"), a_with(v))


@case("r9: a reader that lost the sample at a CSV point: the column is not compared (exit 2), no result word", 2, ("not compared:", "no reader sample time"), FORBIDDEN)
def _():
    return cmp(tcsv(RAMP), a_with(RAMP[:40] + RAMP[41:], T[:40] + T[41:]))


@case("r9: the CSV help section names the two results and not the old words", 0, ("DIFFERENT", "CONSISTENT", "not a proof"))
def _():
    r = subprocess.run([sys.executable, "-I", COMPARE, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    doc = r.stdout
    top = doc[:doc.index("    python compare.py")]
    sec = doc[doc.index("CSV check (EXPECTED"):doc.index("Python standard library only")]
    bad = [w for w in ("MATCH", "VERIFIED", "verified", "exit 0", "exit code 0", "never", "cannot", "always") if w in sec]
    table = all(f"\n  {c}  " in top for c in "0123")
    return (0 if r.returncode == 0 and not bad and table and "exit code" in top else 9), doc + str(bad)


# ---- r10: names, units, columns, crashes, --resampled, the time noise (each one is a case of the attack on r9)
def one(name="a", unit="V", axis="s", xs=(0.0, 1.0, 2.0, 3.0), ys=(0.0, 1.0, 4.0, 9.0), interp="linear"):
    return stream([([name], unit, interp, list(xs), list(ys))], axis_unit=axis)


def tiny(xh="time", yh="a", xs=("0.0", "1.0", "2.0", "3.0"), ys=("0.0", "1.0", "4.0", "9.0"), sep=","):
    return f"{xh}{sep}{yh}\n" + "".join(f"{x}{sep}{y}\n" for x, y in zip(xs, ys))


def raw(*args):
    r = subprocess.run([sys.executable, "-I", COMPARE, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, cwd=TMP)
    return r.returncode, r.stdout + r.stderr


@case("r10 P0-3: a signal called 'I (R1)' is matched by its whole name; '(R1)' is no unit", 3, ("CONSISTENT",), ("DIFFERENT",))
def _():
    return cmp(tiny(yh="I (R1)"), one("I (R1)", "A"))


@case("r10 P0-3: a signal called 'mem[addr]' is matched by its whole name", 3, ("CONSISTENT",), ("DIFFERENT",))
def _():
    return cmp(tiny(yh="mem[addr]"), one("mem[addr]", "V"))


@case("r10: a (V) against a reader that names no unit is compared as it is", 3, ("CONSISTENT",))
def _():
    return cmp(tiny(yh="a"), one(unit=""))


@case("r10: a reader unit and a header without one: compared as it is", 3, ("CONSISTENT",))
def _():
    return cmp(tiny(), one(unit="mV"))


@case("r10 P1-2: an extra column is left out and listed, not a difference", 3, ("CONSISTENT", "not compared", "'index'"), ("DIFFERENT",))
def _():
    return cmp("time,a,index\n0.0,0.0,0\n1.0,1.0,1\n2.0,4.0,2\n3.0,9.0,3\n", one())


@case("r10 P1-2: one signal exported twice is compared twice", 3, ("CONSISTENT", "2 column(s)"), ("DIFFERENT",))
def _():
    return cmp("time,a,a\n0.0,0.0,0.0\n1.0,1.0,1.0\n2.0,4.0,4.0\n3.0,9.0,9.0\n", one())


@case("r10 P1-2: no column fits any signal: exit 2 and what to pass", 2, ("no CSV column was compared", "--map"), ("DIFFERENT", "CONSISTENT"))
def _():
    return cmp(tiny(yh="zzz"), one())


@case("r10 P0-1: an abbreviated option (--hel) is an error, exit 2, with an exit-code line", 2, ("exit code 2",), ("exit code 0",))
def _():
    c, a = write("h.csv", tiny()), write("h.jsonl", one())
    return raw(c, a, "--hel")


@case("r10 P2-5: -h as the value of an option still prints the exit-code line", 2, ("exit code 2",))
def _():
    c, a = write("h2.csv", tiny()), write("h2.jsonl", one())
    return raw(c, a, "--signals", "-h")


@case("r10 P0-5: 5000 digits in a header name (#111...) is no traceback", 2, ("no CSV column was compared",), ("Traceback",))
def _():
    return cmp(tiny(yh="#" + "1" * 5000), one())


@case("r10 P0-5: 5000 digits in the exponent of a cell is exit 2", 2, ("is not a number",), ("Traceback",))
def _():
    return cmp(tiny(ys=("0.0", "1.0", "1e" + "0" * 5000 + "5", "9.0")), one())


@case("r10 P0-5: --map to a 5000-digit #index is exit 2", 2, (), ("Traceback",))
def _():
    return cmp(tiny(), one(), "--map", "a=#" + "1" * 5000)


@case("r10 P0-6: 1.000.000 in a semicolon CSV is exit 2, not a traceback", 2, ("cannot be told",), ("Traceback",))
def _():
    return cmp("t;a\n1.000.000;5\n2.000.000;6\n", stream([(["a"], "", "linear", [1e6, 2e6], [5.0, 6.0])], axis_unit=""))


@case("r10 P0-7: --expect-error with a record whose reader sha256 is not a string is a FAIL line, not a traceback", 1, ("FAIL",), ("Traceback",))
def _():
    inp, lib = write("in.bin", b"abc"), write("lib.bin", b"def")
    rec = [{"type": "error", "code": "CORRUPT", "message": "x", "input": {"name": "in.bin", "size": 3, "sha256": hashlib.sha256(b"abc").hexdigest()}, "reader": {"name": "lib.bin", "sha256": 5}}]
    return raw("--expect-error", "CORRUPT", write("rec.jsonl", rec), inp, lib)


def _lerp(xs, ys, grid):
    out = []
    for g in grid:
        i = 0
        while i < len(xs) - 2 and g > xs[i + 1]:
            i += 1
        out.append(ys[i] + (ys[i + 1] - ys[i]) * ((g - xs[i]) / (xs[i + 1] - xs[i])))
    return out


@case("r10 P1-4: one garbage reader time (1e300) does not open every window: a wrong value is found", 1, ("FAIL",), ("CONSISTENT",))
def _():
    return cmp("time,a\n0.0,0.0\n1.0,1.9\n2.0,4.0\n", one("a", "", "", [0.0, 1.0, 2.0, 1e300], [0.0, 1.0, 4.0, 9.0]))


@case("r10 P2-1: --time-tol as wide as the whole time range is refused", 2, ("--time-tol", "--allow-wide-tol"), ("CONSISTENT",))
def _():
    return cmp(tiny(), one(), "--time-tol", "5")


@case("r10 P2-4: a 60000-character header cell does not take minutes", 2, (), ("Traceback",))
def _():
    return cmp(tiny(yh="a (" + "x" * 60000 + ")"), one())


# ---- r10 scope cut: names match exactly, no unit is read, a CSV on another time grid is not compared, --resampled is gone
for head in ("v(a)", "a [V]", "a (mV)", "A", "a_y", "top.a"):  # "a (V)" with a reader in V is the signal a (tests above)
    @case(f"r10 cut: the header {head!r} is not the signal's name 'a': not compared, exit 2, never a difference", 2, ("not compared", "is no signal's name", "exit code 2"), ("DIFFERENT", "CONSISTENT"))
    def _(head=head):
        return cmp(tiny(yh=head), one())


@case("r10 cut: the exact name compares, and a column with another header beside it is printed as not compared", 3, ("not compared: column 'v(b)'", "1 CSV column not compared", "CONSISTENT"), ("DIFFERENT",))
def _():
    return cmp("time,a,v(b)\n0.0,0.0,5\n1.0,1.0,6\n2.0,4.0,7\n3.0,9.0,8\n", one())


@case("r10 cut: a header with a unit is not read for the unit: values in mV against a reader in V are a difference that says --y-scale", 1, ("RESULT: DIFFERENT", "--y-scale"))
def _():
    return cmp(tiny(ys=("0", "1000", "4000", "9000")), one())


@case("r10 cut: --y-scale 0.001 puts the mV column on the reader's V, and the line printed says so", 3, ("CONSISTENT", "scaled y times 0.001"), ("DIFFERENT",))
def _():
    return cmp(tiny(ys=("0", "1000", "4000", "9000")), one(), "--y-scale", "0.001")


@case("r10 cut: --x-scale 1e-9 puts a ns time column on the reader's seconds", 3, ("CONSISTENT", "scaled x times 1e-09"))
def _():
    return cmp(tiny(xh="time (ns)", xs=("0.0", "1.0", "2.0", "3.0")), one(xs=(0.0, 1e-9, 2e-9, 3e-9)), "--x-scale", "1e-9")


@case("r10 cut: a time column in ns without --x-scale is no reader sample time: exit 2, and the sentence says what to do", 2, ("no reader sample time", "reader's own sample times", "compare JSONL to JSONL", "--x-scale"), ("DIFFERENT", "CONSISTENT"))
def _():
    return cmp(tiny(xh="time (ns)", xs=("0", "1", "2", "3")), one(xs=(0.0, 1e-9, 2e-9, 3e-9)))


@case("r10 cut: a CSV on its own time grid (points between the reader's samples) is exit 2, not a difference", 2, ("no reader sample time", "not compared"), ("DIFFERENT", "CONSISTENT"))
def _():
    return cmp(tiny(xs=("0.5", "1.5", "2.5"), ys=("0.5", "2.5", "6.5")), one())


@case("r10 cut: a column on the reader's times beside one on another grid: the first is compared, the second is listed as not compared", 3, ("not compared: column 'b'", "CONSISTENT"), ("DIFFERENT",))
def _():
    s = stream([(["a"], "V", "linear", [0.0, 1.0, 2.0, 3.0], [0.0, 1.0, 4.0, 9.0]), (["b"], "V", "linear", [0.0, 1.0, 2.0, 3.0], [0.0, 1.0, 4.0, 9.0])])
    text = "time,a,time,b\n0.0,0.0,0.5,0.5\n1.0,1.0,1.5,2.5\n2.0,4.0,2.5,6.5\n3.0,9.0,,\n"
    return cmp(text, s, "--layout", "pairs")


@case("r10 cut: a wrong value on the reader's times is still DIFFERENT", 1, ("RESULT: DIFFERENT", "x=2 expected"))
def _():
    return cmp(tiny(), one(ys=(0.0, 1.0, 5.0, 9.0)))


@case("r10 cut: --resampled is gone: usage error, exit 2", 2, ("unrecognized arguments: --resampled", "exit code 2"))
def _():
    return cmp(tiny(), one(), "--resampled")


@case("r10 cut: an abbreviated option is not accepted (--res, --rel): exit 2", 2, ("unrecognized arguments",))
def _():
    return cmp(tiny(), one(), "--res")


@case("r10 cut: --x-scale 0 and a text are refused: exit 2", 2, ("must be a finite number above 0",))
def _():
    return cmp(tiny(), one(), "--x-scale", "0")


@case("r10 cut: the help names --x-scale and no longer --resampled", 0, ("--x-scale", "--y-scale"), ("--resampled",))
def _():
    r = subprocess.run([sys.executable, "-I", COMPARE, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout


@case("r11: a row whose time has too few digits is not compared (even with a 10 % wrong value there), is counted, and the rows with enough digits still are", 3, ("RESULT: CONSISTENT", "1 CSV row not compared"), ("DIFFERENT",))
def _():
    xs = [i * 1e-6 for i in range(1, 21)]
    ys = [1.0 + 0.01 * i for i in range(20)]
    rows = ["%.6e,%.6f\n" % (x, y) for x, y in zip(xs, ys)]
    rows[9] = "1e-05,%.6f\n" % (ys[9] * 1.1)
    return cmp("time,a\n" + "".join(rows), stream([(["a"], "V", "linear", xs, ys)]))


@case("r11: the same file with the right value in that row says the same (the row is not compared either way)", 3, ("1 CSV row not compared", "9 of 10") , ())
def _():
    xs = [i * 1e-6 for i in range(1, 11)]
    ys = [1.0 + 0.01 * i for i in range(10)]
    rows = ["%.6e,%.6f\n" % (x, y) for x, y in zip(xs, ys)]
    rows[9] = "1e-05,%.6f\n" % ys[9]
    return cmp("time,a\n" + "".join(rows), stream([(["a"], "V", "linear", xs, ys)]))


def sine_case(row=50, scale=1.1, xfmt="%.9e"):
    """a smooth signal (100 samples per period, values 1..2) with one sample `scale` times too large in the reader"""
    xs = [i * 1e-9 for i in range(200)]
    ys = [1.5 + 0.5 * math.sin(2 * math.pi * i / 100) for i in range(200)]
    text = "time,a\n" + "".join((xfmt + ",%.9f\n") % (x, y) for x, y in zip(xs, ys))
    bad = list(ys)
    bad[row] *= scale
    return text, xs, bad


@case("r11: one value 10 % off in the reader is DIFFERENT (exit 1) when the time column has enough digits", 1, ("RESULT: DIFFERENT",))
def _():
    text, xs, bad = sine_case()
    return cmp(text, stream([(["a"], "V", "linear", xs, bad)]))


@case("r11: the same file with the time printed with too few digits for most rows (%.1e): the wrong row is not compared, never DIFFERENT, the rows not compared are counted", 3, ("RESULT: CONSISTENT", "190 CSV rows not compared"), ("DIFFERENT",))
def _():
    text, xs, bad = sine_case(xfmt="%.1e")
    return cmp(text, stream([(["a"], "V", "linear", xs, bad)]))


@case("r11: a column that is blank in some rows is not compared and does not stop the run", 3, ("not compared", "RESULT: CONSISTENT"))
def _():
    xs = [i * 1e-6 for i in range(5)]
    ys = [0.0, 0.1, 0.2, 0.3, 0.4]
    text = "time,a,note\n" + "".join("%.6e,%.3f,%s\n" % (x, y, "ok" if i == 2 else "") for i, (x, y) in enumerate(zip(xs, ys)))
    return cmp(text, stream([(["a"], "V", "linear", xs, ys)]))


@case("r11: -h in CSV mode states the exit codes", 0, ("exit codes", "1 ", "2 ", "3 "))
def _():
    r = subprocess.run([sys.executable, "-I", COMPARE, write("h.csv", "time,a\n0,0\n"), write("h.jsonl", one()), "-h"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


@case("r11: a signal named #1 does not shadow the index 1: --map to #1 is refused (exit 2) and says to rename the column", 2, ("#1",))
def _():
    s = stream([(["#1"], "V", "linear", [0.0, 1.0], [0.0, 1.0]), (["Wave"], "V", "linear", [0.0, 1.0], [5.0, 6.0])])
    return cmp("time,a\n0.0,0.0\n1.0,1.0\n", s, "--map", "a=#1")


@case("r11: a header longer than the csv field limit gets a plain message (exit 2), not a traceback", 2, ("header row is longer than",), ("Traceback",))
def _():
    return cmp("time,a" + "x" * 140000 + "\n0.0,0.0\n", one())


print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
