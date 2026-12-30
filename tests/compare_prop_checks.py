#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Property test of compare.py in CSV mode: the contract is "a contradiction finder", so two properties are tested, nothing else.

    python tests/test_compare_prop.py [DRAWS [SEED]]       default 300 draws from seed 20261225; OWFK_KIT=<kit folder> tests another copy;
                                                           RIGHT_ONLY=1 checks only the right reader (fast: use it for 50,000 draws); OWFK_SAVE=<folder> keeps failing draws

A draw = one true signal (1..60 samples: constant, flats, ramp, digital, sine, walk, 1e12 and 1e-12 magnitudes, stairs; linear and step; uniform, ragged, close
pairs, equal time stamps), a CSV an exporter would print from it (x and y with 1..16 digits as %e %f %g, whole numbers, x in s/ms/us/ns/ps and y in V/mV/uV/kV printed
with the matching --x-scale / --y-scale; none / every k-th / random subset / cut-out / one row per printed x / a row twice; shared and pairs layout; an index column and the
signal's column twice; --time-tol --abs-tol --rel-tol; a CSV on a grid of its own that lands on samples, on the last sample and on peaks), signal names with spaces,
parentheses and brackets ("I (R1)", "mem[addr]", "out (V)", names in other scripts), hierarchical names written as the full or the slash path, headers that are NOT the
name ("v(out)", "out [V]", "out (mV)", "out Y", another case), a CSV in ns with no --x-scale, file dialects (semicolon, tab, decimal comma, CRLF), the RIGHT reader and
about 35 wrong readers (one of them with a garbage time of 1e300).
  1. The right reader is never DIFFERENT: exit 3 (CONSISTENT), or exit 2 with the sentence that says why (a header that is no name, a CSV x that is no reader sample time,
     an ambiguous decimal mark, a time column printed with too few digits for the sample spacing). A decorated header next to an exact column is listed as "not compared".
     This is asserted for every class, a CSV on a grid of its own included: a row whose x window is wider than a quarter of the reader's sample spacing is not compared.
  2. A wrong reader that an independent oracle proves wrong at a CSV value (a sample inside the cell's printed digits plus the tolerances, but no sample, and no line between
     two samples, comes near the CSV value; the oracle uses a LARGER window than the tool, so it only flags what is certain) is DIFFERENT (V6). A wrong reader with a CSV x
     that no reader sample explains (a smaller window finds no sample) is never DIFFERENT and the column is listed as "not compared" (V7).
  3. Targeted class (the 10 % class): a smooth signal (values 1..2, at least 40 samples per period, y with 6+ digits) with ONE reader sample 10 % too large: DIFFERENT
     (exit 1) whenever the time of that row is printed with a window of at most a quarter of the sample spacing (T1); never DIFFERENT when the window is wider (T2).
No output of a CSV run may contain MATCH, VERIFIED, verified or "exit code 0". Exit 0 = no violation.
"""
from fractions import Fraction
import bisect, contextlib, hashlib, importlib.util, io, json, math, os, random, re, shutil, struct, subprocess, sys, tempfile, collections

def sig(i, name, unit, interp, data, preview=None, nodata=False):
    h = hashlib.sha256()
    for x, y in data:
        h.update(struct.pack("<d", x) + struct.pack("<d", y))
    ln = {"type": "signal", "i": i, "name": name, "kind": "analog", "width": 1, "unit": unit, "interp": interp,
          "time": "double", "ts": None, "samples": len(data), "sha256": h.hexdigest()}
    if not nodata:
        ln["data"] = [[x, y] for x, y in (data if preview is None else data[:preview])]
    return ln


def jsonl(path, sigs, axis_unit="s", **kw):
    """sigs = [(name list, unit, interp, [(x, y)])]"""
    lines = [{"type": "file", "axis": {"name": "time", "unit": axis_unit}, "signals": len(sigs)}]
    lines += [sig(i, *s, **kw) for i, s in enumerate(sigs)]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(json.dumps(ln, separators=(",", ":")) + "\n" for ln in lines))


def wcsv(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)




KIT = os.environ.get("OWFK_KIT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRAWS = int(sys.argv[1]) if len(sys.argv) > 1 else 300
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 20261225
SAVE = os.environ.get("OWFK_SAVE")
spec = importlib.util.spec_from_file_location("compare_r9", os.path.join(KIT, "skills", "waveform-reader-builder", "scripts", "compare.py"))
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)
W = tempfile.mkdtemp(prefix="owfk-prop-")


def call(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = compare.main(list(args))
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
    out = buf.getvalue()
    res = next((ln for ln in out.splitlines() if ln.startswith("RESULT")), "")
    m = re.search(r"RESULT: (\w+)", res)
    v = re.search(r"VALUES VERIFIED at (\d+) of (\d+)", res)
    return code, (m.group(1) if m else None), (int(v.group(1)) if v else -1), res, out


# ---------------------------------------------------------------- signals
def times(rng, n):
    dt = rng.choice([1e-9, 1e-6, 0.5e-12, 1.0, 2.5e-3, 1e-3])
    t0 = rng.choice([0.0, 0.0, -n * dt / 2, 1e-3, 1000 * dt, -3 * dt])
    kind = rng.choice(["uniform", "uniform", "ragged", "closepairs", "duptime", "huge"])
    if kind == "uniform":
        xs = [t0 + i * dt for i in range(n)]
    elif kind == "ragged":
        xs, t = [], t0
        for _ in range(n):
            xs.append(t)
            t += dt * rng.choice([0.5, 1, 1, 2, 3.7])
    elif kind == "huge":
        xs, t = [], t0
        for _ in range(n):
            xs.append(t)
            t += dt * rng.choice([1e-6, 1e-3, 1, 1, 1, 1e3])
    else:
        xs, t = [], t0
        for _ in range(n):
            xs.append(t)
            r = rng.random()
            t += (dt * 1e-6 if kind == "closepairs" else 0.0) if r < 0.3 else dt
    return kind, dt, xs[:n]


def values(rng, n):
    shape = rng.choice(["const", "flats", "ramp", "digital", "sine", "walk", "big", "small", "stairs", "tri", "mixed"])
    if shape == "const":
        c = rng.choice([1.8, 0.0, -3.3, 1.0, 5e-7])
        ys = [c] * n
    elif shape == "flats":
        ys, v = [], 0.0
        while len(ys) < n:
            ys += [v] * rng.randint(3, 15)
            v = round(rng.uniform(-2, 2), 3)
    elif shape == "ramp":
        k = rng.choice([1.0, -0.25, 1e-3])
        ys = [k * i for i in range(n)]
    elif shape == "digital":
        ys, v = [], float(rng.randint(0, 1))
        for _ in range(n):
            ys.append(v)
            if rng.random() < 0.35:
                v = 1.0 - v
    elif shape == "sine":
        w = rng.uniform(0.05, 1.5)
        ys = [math.sin(w * i) for i in range(n)]
    elif shape == "walk":
        ys, v = [], 0.0
        for _ in range(n):
            v += rng.uniform(-1, 1)
            ys.append(v)
    elif shape == "big":
        ys = [1e12 * math.sin(0.3 * i) + 3e12 for i in range(n)]
    elif shape == "small":
        ys = [1e-12 * math.cos(0.3 * i) for i in range(n)]
    elif shape == "stairs":
        ys = [float(i // 2) for i in range(n)]
    elif shape == "mixed":
        ys = [rng.choice([0.007, 1000.0, 5.0, 1.8, 1e-3, -250.0, 0.0]) for _ in range(n)]
    else:
        ys = [float(min(i, n - 1 - i)) for i in range(n)]  # symmetric: reversing it changes nothing
    return shape, ys[:n]


# ---------------------------------------------------------------- CSV formats
def xformat(rng, dt):
    k = rng.choice(["e", "e", "e", "ns", "g", "us_int"]) if rng.random() > 0.04 else "sec"
    n = rng.choice([rng.randint(3, 12), rng.randint(3, 12), rng.randint(13, 16)])
    if k == "sec":
        return f"%.{n}e", "time (sec)", 1.0, lambda x: f"%.{n}e" % x
    if k == "e":
        return f"%.{n}e", "time", 1.0, lambda x: f"%.{n}e" % x
    if k == "ns":
        u, f = rng.choice([("ns", 1e9), ("ns", 1e9), ("ps", 1e12), ("ms", 1e3), ("us", 1e6), ("\u00b5s", 1e6), ("s", 1.0)])
        d = rng.randint(0, 6)
        return f"{u} %.{d}f", rng.choice([f"time ({u})", f"time({u})", f"t [{u}]"]), f, lambda x: f"%.{d}f" % (x * f)
    if k == "g":
        return f"%.{n}g", "time", 1.0, lambda x: f"%.{n}g" % x
    return "us %.0f", "t [us]", 1e6, lambda x: "%.0f" % (x * 1e6)


def yformat(rng):
    k = rng.choice(["e", "f", "g", "mV", "V"]) if rng.random() > 0.03 else "volts"
    n = rng.choice([rng.randint(1, 9), rng.randint(1, 9), rng.randint(10, 17)])
    if k in ("V", "volts"):
        return f"{k} %.{n}f", f" [{k}]", 1.0, lambda y: f"%.{n}f" % y
    if k == "e":
        return f"%.{n}e", "", 1.0, lambda y: f"%.{n}e" % y
    if k == "f":
        return f"%.{n}f", "", 1.0, lambda y: f"%.{n}f" % y
    if k == "g":
        return f"%.{n}g", "", 1.0, lambda y: f"%.{n}g" % y
    u, f = rng.choice([("mV", 1e3), ("mV", 1e3), ("uV", 1e6), ("kV", 1e-3)])
    return f"{u} %.{n}f", f" [{u}]", f, lambda y: f"%.{n}f" % (y * f)


def thin(rng, n, xstr):
    k = rng.choice(["none", "none", "none", "every", "subset", "cut", "dedup_first", "dedup_last", "dup_row"])
    idx = list(range(n))
    if k == "every" and n > 3:
        s = rng.randint(2, 12)
        idx = idx[rng.randrange(s)::s]
    elif k == "subset" and n > 3:
        idx = sorted(rng.sample(idx, rng.randint(1, n - 1)))
    elif k == "cut" and n > 5:
        a = rng.randrange(1, n - 2)
        b = rng.randrange(a + 1, n)
        idx = idx[:a] + idx[b:]
    elif k.startswith("dedup"):
        seen = {}
        for i in idx:
            if k == "dedup_first":
                seen.setdefault(xstr[i], i)
            else:
                seen[xstr[i]] = i
        idx = sorted(seen.values())
    elif k == "dup_row":
        i = rng.randrange(n)
        idx = idx[:i + 1] + idx[i:]
    return k, idx or [0]


# ---------------------------------------------------------------- wrong readers
def mutations(rng, data, interp, csv_idx, ydig, xdig, dt):
    n = len(data)
    xs, ys = [p[0] for p in data], [p[1] for p in data]
    out = {}
    if n >= 2:
        out["drop_first"] = data[1:]
        out["drop_last"] = data[:-1]
        i = rng.randrange(n)
        out["drop_one"] = data[:i] + data[i + 1:]
        flat = [i for i in range(1, n - 1) if ys[i - 1] == ys[i] == ys[i + 1]]
        if flat:
            i = rng.choice(flat)
            out["drop_in_flat"] = data[:i] + data[i + 1:]
        pre = [i for i in range(1, n - 1) if ys[i - 1] == ys[i] != ys[i + 1]]
        if pre:
            out["drop_all_pre_edge"] = [p for i, p in enumerate(data) if i not in set(pre)]
        close = [i for i in range(n - 1) if xs[i + 1] - xs[i] < dt * 1e-3]
        if close:
            cs = set(close)
            out["drop_first_of_close_pairs"] = [p for i, p in enumerate(data) if i not in cs]
            out["drop_second_of_close_pairs"] = [p for i, p in enumerate(data) if i - 1 not in cs]
            m = list(xs)
            for i in close:
                m[i + 1] = m[i]
            out["merge_close_pair_times"] = list(zip(m, ys))
        k = rng.randint(2, 5)
        out["drop_every_k"] = [p for i, p in enumerate(data) if i % k != k - 1]
        out["keep_every_k"] = data[::k]
        i = rng.randrange(n)
        out["dup_one"] = data[:i + 1] + data[i:]
        i = rng.randrange(n - 1)
        y2 = list(ys); y2[i], y2[i + 1] = y2[i + 1], y2[i]
        out["swap_neighbours"] = list(zip(xs, y2))
        if n >= 4:
            i = rng.randrange(n - 2); j = rng.randrange(i + 2, n)
            y2 = list(ys); y2[i], y2[j] = y2[j], y2[i]
            out["swap_far"] = list(zip(xs, y2))
        out["reverse_y"] = list(zip(xs, ys[::-1]))
        out["y_one_sample_late"] = list(zip(xs, [ys[0]] + ys[:-1]))
        out["y_one_sample_early"] = list(zip(xs, ys[1:] + [ys[-1]]))
        out["x_one_sample_late"] = list(zip(xs[1:], ys[:-1]))
        out["extra_between_wrong"] = sorted(data + [((xs[i] + xs[i + 1]) / 2, ys[i] + 99.0) for i in range(n - 1) if xs[i + 1] > xs[i]])
        out["extra_tail_wrong"] = data + [(xs[-1] + (k + 1) * dt, 99.0) for k in range(5)]
        out["extra_head_wrong"] = [(xs[0] - (5 - k) * dt, 99.0) for k in range(5)] + data
        out["garbage_last_time"] = data[:-1] + [(1e300, ys[-1])]
        out["garbage_last_time_reversed"] = list(zip(xs[:-1] + [1e300], ys[::-1]))
    keep = set(csv_idx)
    if len(keep) < n:
        out["wrong_where_csv_omits"] = [(x, y if i in keep else y + 99.0) for i, (x, y) in enumerate(data)]
        out["only_csv_rows"] = [data[i] for i in sorted(keep)]
    amp = max(abs(y) for y in ys) or 1.0
    out["offset_below_ydigit"] = [(x, y + 0.2 * ydig(y)) for x, y in data]
    out["offset_above_ydigit"] = [(x, y + 3.0 * ydig(y)) for x, y in data]
    out["scale_1e-9"] = [(x, y * (1 + 1e-9)) for x, y in data]
    out["scale_1pct"] = [(x, y * 1.01) for x, y in data]
    out["negate"] = [(x, -y) for x, y in data]
    out["all_zero"] = [(x, 0.0) for x, y in data]
    out["constant"] = [(x, ys[0]) for x, y in data]
    out["time_scale_1e-7"] = sorted((x * (1 + 1e-7), y) for x, y in data)
    out["time_shift_dt"] = [(x + dt, y) for x, y in data]
    out["time_shift_tiny"] = [(x + dt * 1e-7, y) for x, y in data]
    f32 = lambda v: struct.unpack("<f", struct.pack("<f", v))[0]
    out["time_as_float32"] = [(f32(x), y) for x, y in data]
    out["value_as_float32"] = [(x, f32(y)) for x, y in data]
    out["time_rounded_to_csv_digit"] = [(xdig(x), y) for x, y in data]
    out["one_wrong_value"] = [(x, y + (amp if i == n // 2 else 0)) for i, (x, y) in enumerate(data)]
    good = {}
    for name, d in out.items():
        d = [(float(x), float(y)) for x, y in d]
        if d and d != data and all(b[0] >= a[0] for a, b in zip(d, d[1:])) and all(math.isfinite(v) for p in d for v in p):
            good[name] = d
    return good


def bidx_of(n):
    return list(range(0, n, 2))


def interp_at(xs, ys, interp, t):
    i = bisect.bisect_right(xs, t)
    if i == 0:
        return ys[0]
    if i == len(xs) or interp == "step" or xs[i] == xs[i - 1]:
        return ys[i - 1]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * ((t - xs[i - 1]) / (xs[i] - xs[i - 1]))


stats = collections.Counter()
viol = collections.defaultdict(list)
invisible = collections.Counter()
inv_text = collections.Counter()
right_fail = collections.Counter()
detected = collections.Counter()
undetected = collections.Counter()
WORD_EXIT = {"DIFFERENT": 1, "CONSISTENT": 3}
FORBIDDEN = re.compile(r"MATCH|VERIFIED|verified|exit code 0")


def half(t):
    m = re.fullmatch(r"[+-]?(\d+)\.?(\d*)(?:[eE]([+-]?\d+))?", t.strip())
    mi, mf, e = m.groups()
    if e is not None and float(t) == 0:
        return 0.0
    return 0.5 * 10.0 ** ((int(e) if e else 0) - len(mf))


def exact_variant(rng, kind, dt, xs):
    """The times the original tool printed: exact multiples of dt (one multiplication), where the reader computes t0 + i*dt (a few ulp apart)."""
    if kind == "uniform" and len(xs) > 1 and rng.random() < 0.4:
        k0 = round(xs[0] / dt)
        if abs(xs[0] - k0 * dt) < 1e-9 * dt:
            return [(k0 + i) * dt for i in range(len(xs))]
    return xs


def local_spacing(xs, x):
    """The contract's spacing: the smaller interval next to the reader sample nearest x (samples at one x are one place); inf with no neighbour. Independent of compare.py."""
    j = min(range(len(xs)), key=lambda j: abs(xs[j] - x))
    lo = [v for v in xs if v < xs[j]]
    hi = [v for v in xs if v > xs[j]]
    gaps = ([xs[j] - max(lo)] if lo else []) + ([min(hi) - xs[j]] if hi else [])
    return min(gaps) if gaps else math.inf


QUARTER = 0.25  # the contract's constant: a row is compared only when its window is at most this fraction of the reader's local sample spacing


def coarse_count(xrows, d, xf, T):
    """(rows surely compared, rows possibly compared) of one CSV column against the reader samples d: the printed x cells xrows, --time-tol T (in CSV units).
    Surely compared: the LARGER window is within a quarter of the spacing; surely not compared (coarse): a sample lies in the SMALLER window, and that is wider than a quarter."""
    xs = [p[0] for p in d]
    medx = sorted(abs(v) for v in xs)[len(xs) // 2] if len(xs) % 2 else sum(sorted(abs(v) for v in xs)[len(xs) // 2 - 1:len(xs) // 2 + 1]) / 2
    sure = poss = 0
    for xt in xrows:
        x = float(xt) / xf
        hx = (half(xt) + T) / xf * 1.001 + 1e-13 * max(medx, abs(x))
        hs = (half(xt) + T) / xf * 0.999
        sp = local_spacing(xs, x)
        sure += hx <= QUARTER * 0.99 * sp
        has = any(abs(v - x) <= hs for v in xs)
        poss += not (has and hs > QUARTER * 1.01 * sp)
    return sure, poss


def definite(rows, d, interp, xf, yf, tol):
    """What the reader samples d provably cannot do, as (row, kind) with the kind "time" (no sample within a window LARGER than the contract's: the CSV x is no
    reader sample time) or "value" (a sample is there, but no sample, and no line between two samples, inside the larger window and allowance comes near the
    CSV value; the value set over the window is bounded by the hull of the samples inside it and of the window ends). Independent of compare.py.
    A "value" row counts only when the row is surely compared (its larger window is within a quarter of the sample spacing); a value no sample explains in a row that
    may be coarse is "coarse" (the tool does not compare it). Second result: True when every row has a sample inside a window SMALLER than the contract's, so the
    column is surely compared (no row is a time-proof) and the values count."""
    xs = [p[0] for p in d]
    ys = [p[1] for p in d]
    T, A, Rl = tol
    bad, strict = [], True
    medx = sorted(abs(v) for v in xs)[len(xs) // 2] if len(xs) % 2 else sum(sorted(abs(v) for v in xs)[len(xs) // 2 - 1:len(xs) // 2 + 1]) / 2  # as compare.py
    ymax = max(abs(float(r[1])) for r in rows) / yf if rows else 0.0
    for k, (xt, yt) in enumerate(rows):
        x, y = float(xt) / xf, float(yt) / yf
        hx = (half(xt) + T) / xf * 1.001 + 1e-13 * max(medx, abs(x))
        hs = (half(xt) + T) / xf * 0.999
        hy = (half(yt) + A) / yf * 1.001 + Rl * abs(y) + 1e-12 * (abs(y) or ymax)
        a, b = x - hx, x + hx
        if not any(abs(v - x) <= hs for v in xs[max(bisect.bisect_left(xs, x - hs) - 1, 0):bisect.bisect_right(xs, x + hs) + 1]):
            strict = False
        i0, i1 = bisect.bisect_left(xs, a), bisect.bisect_right(xs, b)
        if i0 == i1 or b < xs[0] or a > xs[-1]:
            bad.append((k, "time"))
            continue
        vals = ys[i0:i1] + [interp_at(xs, ys, interp, max(a, xs[0])), interp_at(xs, ys, interp, min(b, xs[-1]))]
        if interp == "step" and i0 > 0:
            vals.append(ys[i0 - 1])  # an edge may be written as two rows: the value just before the first sample of the window counts
        if y < min(vals) - hy - 1e-300 or y > max(vals) + hy:
            bad.append((k, "value" if hx <= QUARTER * 0.99 * local_spacing(xs, x) else "coarse"))
    return bad, strict


def tolerances(opt, dt, xf, yf):
    T = A = Rl = 0.0
    for i, o in enumerate(opt):
        if o == "--time-tol":
            T = float(opt[i + 1])
        elif o == "--abs-tol":
            A = float(opt[i + 1])
        elif o == "--rel-tol":
            Rl = float(opt[i + 1])
    return T, A, Rl



def exporter_value(xs, ys, interp, hold, formula, g):
    """What an exporter that makes its own grid prints at g: y0 + (y1 - y0) * f on the first segment [x0, x1] with g <= x1 (so f = 1.0 at a sample and at the
    end), in one of three common forms, or the held value."""
    n = len(xs)
    if n == 1:
        return ys[0]
    g = min(max(g, xs[0]), xs[-1])
    i = 0
    while i < n - 2 and g > xs[i + 1]:
        i += 1
    x0, x1, y0, y1 = xs[i], xs[i + 1], ys[i], ys[i + 1]
    if interp == "step" and hold:
        return y1 if g >= x1 else y0
    if x1 == x0:
        return y1
    F = Fraction
    v = float(F(y0) + (F(y1) - F(y0)) * (F(g) - F(x0)) / (F(x1) - F(x0)))  # the exact line: an exporter's own rounding is not what is tested
    return v if formula == "lerp1" else min(max(v, min(y0, y1)), max(y0, y1))


def draw(seed):
    rng = random.Random(seed)
    n = rng.choice([1, 2, 2, 3, 5, 10, 20, 40, 60])
    tkind, dt, xs = times(rng, n)
    shape, ys = values(rng, n)
    interp = rng.choice(["linear", "linear", "step"])
    data = [(float(x), float(y)) for x, y in zip(xs, ys)]
    xname, xhead, xf, fx = xformat(rng, dt)
    yname, yunit, yf, fy = yformat(rng)
    opt = rng.choice([[], [], [], [], ["--time-tol"], ["--abs-tol"], ["--rel-tol", "1e-4"], ["--own-grid"], ["--own-grid"]])  # --own-grid is this test's word, not an option of the tool
    layout = rng.choice(["shared1", "shared1", "shared2", "pairs", "extra"])
    oname = rng.choice(["out"] * 6 + ["I (R1)", "mem[addr]", "v (out)", "a b c", "out (V)", "x [mV]", "q[3]x", "sig (a) (b)", "\u96fb\u58d3 [V]", "\uc628\ub3c4 (\u00b5A)"])
    rname, hname = [oname], oname
    if oname == "out" and rng.random() < 0.2:  # a hierarchical name: the CSV writes the full path or the slash path, both exactly
        rname, hname = ["top", "core", "out"], rng.choice(["top.core.out", "top/core/out"])
        stats["hier_name"] += 1
    ru_x, ru_y = rng.choice(["s", "s", "s", "s", ""]), rng.choice(["V", "V", "V", ""])
    # the header of the signal column: exactly the name (the only way it is compared), or written with a unit, a wrapper or another case (never compared)
    hmode = rng.choice(["exact"] * 7 + ["decorated"] * 2 + ["x_noscale"]) if xf != 1.0 else rng.choice(["exact"] * 8 + ["decorated"] * 2)
    if hmode == "decorated":
        cands = [f"v({hname})", f"{hname} [V]", f"{hname} (mV)", f"{hname} Y", f"{hname}{yunit}", f"V({'.'.join(rname).upper()})", hname.upper(), hname + " "]
        dec = rng.choice([c for c in cands if c.strip() != hname])
        hhead = dec.strip() if dec.strip() != hname else f"v({hname})"
    else:
        hhead = hname
    stats["odd_name"] += oname != "out"
    stats["hmode_" + hmode] += 1
    xstr = [fx(x) for x in exact_variant(rng, tkind, dt, xs)]
    tname, idx = thin(rng, n, xstr)
    # EXCL=1: leave out the classes already reported by hand (samples closer than the printed x digit, a CSV row twice, whole-number or %g cells,
    # a CSV on its own grid, a CSV with one distinct x), to see whether anything ELSE breaks
    if os.environ.get("EXCL") and (tkind in ("duptime", "closepairs", "huge") or tname == "dup_row" or xname.startswith("us") or "g" in xname or "g" in yname
                                   or opt == ["--own-grid"] or len({xstr[i] for i in idx}) < 2 or len(set(xstr)) < len(xstr)):
        stats["skipped_by_EXCL"] += 1
        return
    own_grid = opt == ["--own-grid"] and n >= 2 and xs[-1] > xs[0] and rng.random() < 0.7
    gmode, printed = None, False
    if own_grid:
        gmode = rng.choice(["uniform", "end", "on_samples", "peaks"])
        stats["grid_" + gmode] += 1
        lo_, hi_ = xs[0], xs[-1]
        if gmode in ("uniform", "end"):
            m = rng.randint(2, 30)
            gexact = [lo_ + (hi_ - lo_) * k / (m - 1) for k in range(m)]
            if gmode == "end":
                gexact[-1] = hi_
        elif gmode == "on_samples":
            gexact = sorted(set(rng.sample(xs, rng.randint(1, len(xs)))) | {hi_})
        else:  # the times of the local extrema and the middle of every segment: a grid that lands on peaks
            gexact = sorted(set([xs[i] for i in range(1, n - 1) if (ys[i] - ys[i - 1]) * (ys[i + 1] - ys[i]) < 0] + [(xs[i] + xs[i + 1]) / 2 for i in range(n - 1)] + [hi_]))
        gexact = [min(max(g, lo_), hi_) for g in gexact]
        formula, hold, printed = rng.choice(["lerp1", "lerp2", "lerp3"]), rng.random() < 0.5, rng.random() < 0.5
        hold = hold or interp == "step"  # a step signal is held by an exporter; a line between its steps is not a value the reader has (outside the contract)
        last = {x: i for i, x in enumerate(xs)}  # a grid point that IS a sample time prints the stored sample (an exporter does not interpolate at a sample)
        rows = [(fx(g), fy(ys[last[g]] if g in last else exporter_value(xs, ys, interp, hold, formula, float(fx(g)) / xf if printed else g))) for g in gexact]
        tname = "own_grid"
        idx = []
    else:
        rows = [(xstr[i], fy(ys[i])) for i in idx]
    if opt == ["--own-grid"]:
        opt = []
    b = [(x, -0.5 * y + 0.25) for x, y in data]  # second signal, always right, always named exactly
    if layout == "shared1":
        text = f"{xhead},{hhead}\n" + "".join(f"{a},{c}\n" for a, c in rows)
    elif layout == "shared2":
        brow = [fy(interp_at(xs, [p[1] for p in b], interp, float(a) / xf)) if own_grid else None for a, _ in rows]
        if not own_grid:
            brow = [fy(b[i][1]) for i in idx]
        text = f"{xhead},{hhead},b\n" + "".join(f"{a},{c},{e}\n" for (a, c), e in zip(rows, brow))
    elif layout == "extra":  # an index column the reader has no signal for, and the signal's own column twice
        stats["extra_columns"] += 1
        text = f"{xhead},{hhead},index,{hhead}\n" + "".join(f"{a},{c},{k},{c}\n" for k, (a, c) in enumerate(rows))
    else:
        bidx = bidx_of(n)
        brows = [(xstr[i], fy(b[i][1])) for i in bidx]
        L = max(len(rows), len(brows))
        pad = lambda r: r + [("", "")] * (L - len(r))
        text = f"{xhead},{hhead},{xhead},b\n" + "".join(f"{a},{c},{e},{g}\n" for (a, c), (e, g) in zip(pad(rows), pad(brows)))
    if opt == ["--time-tol"]:
        opt = ["--time-tol", repr(dt * xf * rng.choice([0.001, 0.004, 0.02, 0.3]))]
    elif opt == ["--abs-tol"]:
        amp = max(abs(y) for y in ys) or 1.0
        opt = ["--abs-tol", repr(amp * yf * rng.choice([1e-6, 1e-3]))]
    if layout == "pairs":
        opt = opt + ["--layout", "pairs"]
    elif layout in ("shared2", "extra"):
        opt = opt + ["--layout", "shared"]
    # the unit is told with a scale, never read from a header; hmode x_noscale leaves it out on purpose
    if xf != 1.0 and hmode != "x_noscale":
        opt = opt + ["--x-scale", repr(1.0 / xf)]
        stats["x_scaled"] += 1
    if yf != 1.0:
        opt = opt + ["--y-scale", repr(1.0 / yf)]
        stats["y_scaled"] += 1

    def ydig(y):  # size of the last printed digit of the cell that prints y, in reader units
        h = compare.parse_cell(fy(y), False)
        return (2 * h[1] / yf) if h and h[1] > 0 else 0.0

    def xdig(x):
        try:
            return float(fx(x)) / xf
        except ValueError:
            return x
    muts = mutations(rng, data, interp, idx if not own_grid else list(range(n)), ydig, xdig, dt)
    if own_grid or tname != "none":
        try:
            parrot = sorted((float(a) / xf, float(c) / yf) for a, c in rows)
            if parrot != data:
                muts["parrot_csv_rows"] = parrot
        except ValueError:
            pass
    dial = rng.choice(["comma"] * 6 + ["semi", "semi_comma", "semi_comma_auto", "tab", "crlf"])  # the file dialect: delimiter, decimal mark, line ends
    stats["dialect_" + dial] += 1
    # what the contract says the RIGHT reader gets: exit 3, or exit 2 with the sentence that says why (never 1, never a traceback)
    rcs, expect_msg = {3}, None
    if own_grid and gmode != "on_samples" or hmode == "x_noscale":
        rcs, expect_msg = {2, 3}, "no CSV column was compared"
    if hmode == "decorated" and layout in ("shared1", "extra"):
        rcs, expect_msg = {2}, "is no signal's name"
    if rcs == {3} and rows:  # rows whose time has too few digits for the reader's spacing are not compared: with none left the run is exit 2 and says so
        T = tolerances(opt, dt, xf, yf)[0]
        cols = ([([r[0] for r in rows], data)] if hmode != "decorated" else []) + ([([xstr[i] for i in bidx_of(n)], b)] if layout == "pairs" else []) + ([([r[0] for r in rows], b)] if layout == "shared2" else [])
        try:
            sure, poss = (sum(v) for v in zip(*(coarse_count(xr, dd, xf, T) for xr, dd in cols)))
        except ValueError:
            sure = poss = 1
        if sure == 0:
            rcs, expect_msg = ({2, 3}, "no CSV column was compared") if poss else ({2}, "more digits")
            stats["right_coarse_all" if not poss else "right_coarse_unsure"] += 1
    head, _, body = text.partition("\n")
    if dial == "semi":
        text = head.replace(",", ";") + "\n" + body.replace(",", ";")
    elif dial in ("semi_comma", "semi_comma_auto"):  # the second one leaves the decimal mark to the tool: it reads a comma when a cell uses one
        text = head.replace(",", ";") + "\n" + body.replace(",", ";").replace(".", ",")
        if dial == "semi_comma":
            opt = opt + ["--decimal", "comma"]
        else:
            commaed = [c for c in re.split(r"[;\t\n]", text.partition("\n")[2]) if re.match(r"[+-]?\d+,\d", c)]
            if commaed and all(re.fullmatch(r"[+-]?[1-9]\d{0,2}(,\d{3})+", c) for c in commaed):
                rcs, expect_msg = {2}, "cannot be told"
                stats["thousands_ambiguous"] += 1
    elif dial == "tab":
        text = head.replace(",", "\t") + "\n" + body.replace(",", "\t")
    elif dial == "crlf":
        text = text.replace("\n", "\r\n")
    if dial in ("semi", "tab"):  # a file whose every dotted number looks like 1.800 could be thousands: the tool asks, the right reader gets exit 2
        dotted = [c for c in re.split(r"[;\t\n]", text.partition("\n")[2]) if re.match(r"[+-]?\d*\.\d", c)]
        if dotted and all(re.fullmatch(r"[+-]?[1-9]\d{0,2}(\.\d{3})+", c) for c in dotted):
            rcs, expect_msg = {2}, "cannot be told"
            stats["thousands_ambiguous"] += 1
    cpath = os.path.join(W, "run.csv")
    wcsv(cpath, text)
    two = layout in ("shared2", "pairs")

    def reader(path, d):
        sigs = [(rname, ru_y, interp, d)]
        if two:
            sigs.append((["b"], ru_y, interp, b))
        jsonl(path, sigs, axis_unit=ru_x)
    rp = os.path.join(W, "right.jsonl")
    reader(rp, data)
    R = call([cpath, rp] + opt)
    if R[0] == 2 and "--allow-wide-tol" in R[4]:  # the guard against a tolerance as wide as the column's whole range: say it is wanted
        opt = opt + ["--allow-wide-tol"]
        R = call([cpath, rp] + opt)
    desc = f"seed={seed} n={n} time={tkind} dt={dt:g} shape={shape} interp={interp} x={xname} y={yname} thin={tname} rows={len(rows)} layout={layout} hmode={hmode} opt={' '.join(opt)}"
    stats["draws"] += 1
    stats["right_exit_%s" % R[0]] += 1
    stats["own_grid_right"] += own_grid
    not_compared = hmode == "decorated" and layout in ("shared2", "pairs") and R[0] == 3 and "not compared: column" not in R[4]
    if R[0] not in rcs or (R[0] == 3 and R[1] != "CONSISTENT") or (R[0] == 2 and (R[1] or (expect_msg and expect_msg not in R[4]))) or not_compared \
            or FORBIDDEN.search(R[4]) or "cannot process the input" in R[4] or "Traceback" in R[4]:
        viol["V5" if R[0] in (2, 3) else "VR"].append((desc, "right", R[:3], R[:3], f"right {R[0]} {R[1]} hmode={hmode} time={tkind} thin={tname} x={xname.split()[0][:3]} y={yname[:3]} opt={opt[0] if opt else '-'}"))
        if SAVE and len(viol["VR"]) + len(viol["V5"]) < 40:
            dd = os.path.join(SAVE, f"right-seed{seed}")
            os.makedirs(dd, exist_ok=True)
            shutil.copy(cpath, dd); shutil.copy(rp, dd)
            with open(os.path.join(dd, "how.txt"), "w", encoding="utf-8") as f:
                f.write(f"{desc}\ncompare.py run.csv right.jsonl {' '.join(opt)}\n  -> exit {R[0]} {R[4][:1500]}\n")
    # wrong readers only where the signal column is surely compared: its header is exact and the CSV is on the reader's own times
    if os.environ.get("RIGHT_ONLY") or rcs != {3} or hmode != "exact" or own_grid:
        return
    tol = tolerances(opt, dt, xf, yf)
    if definite(rows, data, interp, xf, yf, tol)[0]:
        viol["ORACLE"].append((desc, "right", R[:3], R[:3], "oracle flags the right reader"))
    for name, d in muts.items():
        wp = os.path.join(W, "wrong.jsonl")
        reader(wp, d)
        Wr = call([cpath, wp] + opt)
        if Wr[0] == 2 and "--allow-wide-tol" in Wr[4]:  # a wrong reader may be short: a --time-tol as wide as its time range is refused until it is asked for
            Wr = call([cpath, wp] + opt + ["--allow-wide-tol"])
        stats["comparisons"] += 1
        stats["wrong_exit_%s" % Wr[0]] += 1
        if Wr[0] not in (1, 2, 3) or (Wr[0] == 3 and Wr[1] != "CONSISTENT") or FORBIDDEN.search(Wr[4]) or "Traceback" in Wr[4] or "cannot process the input" in Wr[4]:
            viol["V5"].append((desc, name, R[:3], Wr[:3], f"{name} wrong {Wr[0]} {Wr[1]}"))
        bad, strict = definite(rows, d, interp, xf, yf, tol)
        tproof = [x for x in bad if x[1] == "time"]
        if tproof:  # a CSV x that no reader sample explains: the column is not compared and said so, never a difference
            stats["time_proof"] += 1
            if Wr[0] == 1 or "not compared" not in Wr[4]:
                viol["V7"].append((desc, name, R[:3], Wr[:3], f"{name} | no sample at CSV row {tproof[0][0]} but exit {Wr[0]}"))
        elif strict and any(b[1] == "value" for b in bad):  # every row has a sample in the contract's window, and a value nothing explains in a row that is compared: DIFFERENT
            stats["definite"] += 1
            detected[name] += 1
            if Wr[0] != 1:
                viol["V6"].append((desc, name, R[:3], Wr[:3], f"{name} | oracle: {bad[0]} | time={tkind} {interp} opt={opt[0] if opt else '-'} x={xname.split()[0][:2]}"))
                if SAVE and len(viol["V6"]) < 60:
                    dd = os.path.join(SAVE, f"V6-{name}-seed{seed}")
                    os.makedirs(dd, exist_ok=True)
                    shutil.copy(cpath, dd); shutil.copy(rp, dd); shutil.copy(wp, dd)
                    with open(os.path.join(dd, "how.txt"), "w", encoding="utf-8") as f:
                        f.write(f"{desc}\nmutation: {name}\noracle: {bad[:3]}\ncompare.py run.csv wrong.jsonl {' '.join(opt)}\n  -> exit {Wr[0]} {Wr[4][:1500]}\n")
        else:
            undetected[name] += 1


def targeted(seed):
    """The 10 % class: a smooth signal, ONE reader sample 10 % too large, the time column printed with 1..12 digits. Time cells whose window is within a quarter of the
    sample spacing: the row is compared and a value 0.1..0.2 off cannot be explained by a line over twice that window (>= 40 samples per period), so the run is DIFFERENT
    (T1). A window wider than a quarter of the spacing (with margins): the row is not compared, never DIFFERENT (T2). The right reader is never DIFFERENT (TR)."""
    rng = random.Random(seed)
    n, per = rng.randint(60, 200), rng.randint(40, 100)
    dt = rng.choice([1e-9, 1e-6, 0.5e-12, 1.0, 2.5e-3])
    t0 = rng.choice([0.0, 1000 * dt, 3.0 * dt])
    xs = [t0 + i * dt for i in range(n)]
    ys = [1.5 + 0.5 * math.sin(2 * math.pi * i / per) for i in range(n)]
    nd = rng.randint(1, 12)
    xcells = [("%." + str(nd) + "e") % x for x in xs]
    text = "time,a\n" + "".join("%s,%.7f\n" % (a, y) for a, y in zip(xcells, ys))
    k = rng.randrange(n)
    wrong = list(ys)
    wrong[k] = ys[k] * 1.1
    cp = os.path.join(W, "t.csv")
    wcsv(cp, text)
    rp = os.path.join(W, "t-right.jsonl")
    wp = os.path.join(W, "t-wrong.jsonl")
    jsonl(rp, [(["a"], "V", "linear", list(zip(xs, ys)))])
    jsonl(wp, [(["a"], "V", "linear", list(zip(xs, wrong)))])
    desc = f"tseed={seed} n={n} per={per} dt={dt:g} t0={t0:g} xdigits={nd} row={k}"
    R, Wr = call([cp, rp]), call([cp, wp])
    stats["tgt_draws"] += 1
    if R[0] == 1 or "Traceback" in R[4] or R[0] not in (2, 3):
        viol["TR"].append((desc, "right", R[:3], R[:3], f"right reader exit {R[0]}"))
    wk = float(xcells[k])
    hx = half(xcells[k]) * 1.001 + 1e-13 * max(abs(wk), abs(xs[n // 2]))
    hs = half(xcells[k]) * 0.999
    if hx <= QUARTER * 0.99 * dt:
        stats["tgt_T1"] += 1
        if Wr[0] != 1:
            viol["T1"].append((desc, "10pct", R[:3], Wr[:3], f"a compared row 10 % off exit {Wr[0]}"))
    elif hs > QUARTER * 1.01 * dt:
        stats["tgt_T2"] += 1
        if Wr[0] == 1 or Wr[0] not in (2, 3):
            viol["T2"].append((desc, "10pct", R[:3], Wr[:3], f"a coarse row exit {Wr[0]}"))
    else:
        stats["tgt_unsure"] += 1


for s in range(SEED, SEED + DRAWS):
    try:
        draw(s)
    except Exception as e:  # a crash of the generator itself: say so, do not hide it
        stats["generator_error"] += 1
        if stats["generator_error"] <= 5:
            import traceback
            print("GENERATOR ERROR seed", s, traceback.format_exc()[-600:])
for s in range(SEED, SEED + max(DRAWS // 10, 20)):
    try:
        targeted(s)
    except Exception as e:
        stats["generator_error"] += 1
        if stats["generator_error"] <= 5:
            import traceback
            print("GENERATOR ERROR targeted seed", s, traceback.format_exc()[-600:])
shutil.rmtree(W, ignore_errors=True)
print("stats:", dict(sorted(stats.items())))
for kd in ("VR", "V5", "V6", "V7", "ORACLE", "T1", "T2", "TR"):
    by = collections.Counter(v[1] for v in viol[kd])
    print(f"{kd}: {len(viol[kd])} violations in {len({v[0] for v in viol[kd]})} draws; by mutation: {dict(by.most_common())}")
    seen = set()
    keys = collections.Counter(v[4] for v in viol[kd] if len(v) > 4)
    for v in viol[kd]:
        if len(v) > 4 and v[4] not in seen and len(seen) < 40:
            seen.add(v[4])
            print(f"   {keys[v[4]]:4d}x {v[4]} | right {v[2]} wrong {v[3]} | {v[0]}")
print("wrong readers the oracle proves wrong (all DIFFERENT unless listed under V6), by mutation:", dict(detected.most_common()))
print("wrong readers the oracle cannot judge (CONSISTENT is allowed):", dict(undetected.most_common()))
bad = sum(len(viol[k]) for k in ("VR", "V5", "V6", "V7", "ORACLE", "T1", "T2", "TR")) + stats["generator_error"]
print(f"{stats['draws']} draws, {stats['comparisons']} wrong-reader comparisons, {stats['definite']} of them provably wrong: {bad} violation(s)")
sys.exit(1 if bad else 0)
