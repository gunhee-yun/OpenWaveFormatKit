#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests for dump.py views, compare.py's largest differences and escaped names, variants.py, the ASan harness, long names in the
template and the second invented format (with the snippets the analysis troubleshooting prints).

    python tests/test_agent_tools.py          OWFK_KIT=<kit folder> tests another copy of the kit

Needs a C compiler. The harness case is skipped where gcc with AddressSanitizer is not available. Exit 0 = all pass.
"""
import atexit
import glob
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

KIT = os.environ.get("OWFK_KIT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SK = os.path.join(KIT, "skills")
NR = os.path.join(SK, "owv-native-reader")
BUILD = os.path.join(NR, "scripts", "build.py")
DUMP = os.path.join(NR, "scripts", "dump.py")
TEMPLATE = os.path.join(NR, "assets", "reader_template.c")
COMPARE = os.path.join(SK, "waveform-reader-builder", "scripts", "compare.py")
VARIANTS = os.path.join(SK, "waveform-reader-builder", "scripts", "variants.py")
BASIC = os.path.join(KIT, "examples", "synth", "sample", "basic.owsy")
EXPECTED = os.path.join(KIT, "examples", "synth", "sample", "basic.expected.jsonl")
results = []


def case(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {str(detail)[-600:]}"))


def run(*cmd):
    r = subprocess.run([sys.executable, "-I", *map(str, cmd)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return r.returncode, r.stdout, r.stderr


def jsonl(text):
    return [json.loads(x) for x in text.splitlines()]


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


def owsy(names, n=3):
    """A small OWSY file with these stored names ("/" between levels), all f64."""
    b = struct.pack("<4sHHIIdd", b"OWSY", 1, 0, len(names), n, 0.0, 1.0)
    for name in names:
        raw = name.encode()
        b += struct.pack("<H", len(raw)) + raw + b"\x01V\x00"
    return b + b"".join(struct.pack("<d", k + 0.5) for _ in names for k in range(n))


def main():
    tmp = tempfile.mkdtemp(prefix="owfk-agent-")
    atexit.register(shutil.rmtree, tmp, True)
    rc, out, err = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", os.path.join(tmp, "b"))
    libs = glob.glob(os.path.join(tmp, "b", "*.so")) + glob.glob(os.path.join(tmp, "b", "*.dll"))
    if rc or not libs:
        print("FAIL the example reader does not build:", out + err)
        return 1
    lib = libs[0]

    # views
    rc, out, err = run(DUMP, lib, BASIC, "--signal", "top/vin", "--x-from", "5e-9", "--x-to", "7.5e-9")
    full = jsonl(open(EXPECTED, encoding="utf-8").read())
    recs = jsonl(out) if rc == 0 else [{}, {}]
    case("a view gives exactly the samples of one signal inside the x range", rc == 0 and len(recs) == 2 and recs[0]["type"] == "view"
         and recs[1]["first"] == 5 and recs[1]["in_range"] == 3 and recs[1]["data"] == full[1]["data"][5:8], (rc, out, err))
    case("a view prints open, list and read time and peak memory", re.search(r"open [\d.]+ s, signal list [\d.]+ s, reads [\d.]+ s, peak memory [\d.]+ MiB", err), err)
    rc, out, err = run(DUMP, lib, BASIC, "--x-from", "1", "--out", os.path.join(tmp, "v.jsonl"))
    rc2, out2, err2 = run(COMPARE, EXPECTED, os.path.join(tmp, "v.jsonl"))
    case("a range past the end is empty, and compare.py refuses a view", rc == 0 and rc2 == 2 and "view" in out2 + err2, (rc, rc2, out2, err2))
    rc, out, err = run(DUMP, lib, BASIC, "--signal", "nothing", "--out", os.path.join(tmp, "n.jsonl"))
    case("a view of a name no signal has is exit 2 and writes nothing", rc == 2 and "nothing" in err and not os.path.exists(os.path.join(tmp, "n.jsonl")), (rc, err))
    act = os.path.join(tmp, "a.jsonl")
    rc, out, err = run(DUMP, lib, BASIC, "--stats", "--out", act)
    case("--stats on a full dump prints the figures and the dump still matches", rc == 0 and "peak memory" in err and run(COMPARE, EXPECTED, act)[0] == 0, (rc, err))

    # largest differences
    rc, out, err = run(COMPARE, EXPECTED, act)
    case("a MATCH also prints the largest difference", rc == 0 and "largest difference: x 0.0, y 0.0;" in out, out)
    lines = jsonl(open(act, encoding="utf-8").read())
    lines[1]["data"][3][1] += 0.25
    lines[1]["data"][9][1] += 0.5
    off = write(os.path.join(tmp, "off.jsonl"), "".join(json.dumps(x) + "\n" for x in lines).encode())
    rc, out, err = run(COMPARE, EXPECTED, off)
    case("JSONL: the largest y difference is printed, not the first one", rc == 1 and re.search(r"largest difference: x 0\.0, y 0\.(5|49999)", out) and "signal 0 top.vin at expected x=9.0" in out, out)
    x9, y9 = full[1]["data"][9]
    csv = write(os.path.join(tmp, "o.csv"), f"time,top/vin\n{x9:.15e},{y9 + 0.5:.6e}\n".encode())
    rc, out, err = run(COMPARE, csv, act)
    case("CSV: the largest difference is printed, on DIFFERENT too", rc == 1 and re.search(r"largest difference from the nearest reader sample.*y 0\.(5|49999)\d* V", out), out)

    # a name with a literal dot
    for header in ("top.core\\.0.vout", "top.core.0.vout", "top/core.0/vout"):
        x1, y1 = full[2]["data"][1]
        csv = write(os.path.join(tmp, "d.csv"), f"time,{header}\n{x1:.15e},{y1:.15e}\n".encode())
        rc, out, err = run(COMPARE, csv, act)
        case(f"CSV header {header} finds the signal with a dot in a name", rc == 3 and "CONSISTENT" in out and "top.core\\.0.vout" in out, out)

    # long names
    long_a, long_b = "top/" + "a" * 200, "top/" + "a" * 126 + "é" * 40
    names = [long_a, long_b, "x~7", "top/" + "b" * 122 + ".tail"]
    p = write(os.path.join(tmp, "long.owsy"), owsy(names))
    rc, out, err = run(DUMP, lib, p)
    got = [".".join(r["name"]) for r in jsonl(out)[1:]] if rc == 0 else []
    case("long names and names ending in ~digits are listed as prefix~index", rc == 0 and len(got) == 4 and got[0].endswith("a~0") and got[2] == "x~7~2"
         and got[1].endswith("~1") and all(len(g.encode()) <= 128 for g in got) and "\ufffd" not in out, (rc, got, err))
    rc, out, err = run(DUMP, lib, write(os.path.join(tmp, "dup.owsy"), owsy([long_a, long_a])))
    case("two equal long names are still refused", rc == 3 and "duplicate" in out, (rc, out))

    # equal names with different structure: one rule in dump.py and compare.py
    rule = lambda p: re.search(r"^def esc_name.*?return hit\n", open(p, encoding="utf-8").read(), re.S | re.M).group(0)
    case("dump.py and compare.py hold the same name rule", rule(DUMP) == rule(COMPARE), "")
    p = write(os.path.join(tmp, "split.owsy"), owsy(["a.b/c", "a/b.c", "d/e", "d.e", "#0"]))

    def pick(name):
        rc, out, err = run(DUMP, lib, p, "--signal", name)
        return rc, [r["i"] for r in jsonl(out)[1:]] if rc == 0 else out, err

    rc, out, err = pick("a.b.c")
    case("a plain name that fits two signals is exit 2 and lists their escaped names and indexes", rc == 2 and out == ""
         and "#0 a\\.b.c" in err and "#1 a.b\\.c" in err, (rc, out, err))
    got = [pick(n)[:2] for n in ("a\\.b.c", "a.b\\.c", "a.b/c", "d\\.e", "d/e", "#3")]
    case("an escaped name, a/b/c and #index that fit one signal work", got == [(0, [0]), (0, [1]), (0, [0]), (0, [3]), (0, [2]), (0, [3])], got)
    # "d.e" is the escaped name of d/e and also the plain name of the signal called "d.e": typed, it does not say which one is meant
    rc, out, err = pick("d.e")
    case("an escaped name that is also another signal's plain name is exit 2 and lists both", rc == 2 and "#2 d.e" in err and "#3 d\\.e" in err, (rc, out, err))
    rc, out, err = run(DUMP, lib, p, "--signal", "#0", "--out", os.path.join(tmp, "amb.jsonl"))
    case("a signal called #0 next to index 0 is ambiguous, and nothing is written", rc == 2 and "#4 #0" in err and not os.path.exists(os.path.join(tmp, "amb.jsonl")), (rc, err))

    # a typed name that one signal has as its escaped name and another as a plain name, on every option that takes a name
    p = write(os.path.join(tmp, "two.owsy"), owsy(["top/core.0/vout", "top/core/0/vout"]))  # #0 and #1
    both = ("#0 top.core\\.0.vout", "#1 top.core.0.vout")
    act2 = os.path.join(tmp, "two.jsonl")
    run(DUMP, lib, p, "--out", act2)
    before = open(act2, "rb").read()
    rc, out, err = run(DUMP, lib, p, "--signal", "top.core.0.vout", "--out", act2)
    case("--signal with a name that fits two signals is exit 2 and leaves the earlier dump as it was", rc == 2 and all(b in err for b in both)
         and open(act2, "rb").read() == before, (rc, err, len(before), os.path.getsize(act2)))

    def one(name):
        rc, out, err = run(DUMP, lib, p, "--signal", name)
        return [r["i"] for r in jsonl(out)[1:]] if rc == 0 else err

    got = [one(n) for n in ("top/core.0/vout", "top/core/0/vout", "top.core\\.0.vout", "#0", "#1")]
    case("each of the two signals can still be named", got == [[0], [1], [0], [0], [1]], got)
    act2 = os.path.join(tmp, "two-full.jsonl")  # compare.py takes full dumps only
    run(DUMP, lib, p, "--out", act2)
    csv = write(os.path.join(tmp, "two.csv"), b"time,q\n0.0,0.5\n1.0,1.5\n")
    rc, out, err = run(COMPARE, csv, act2, "--map", "q=top.core.0.vout")
    case("--map with a name that fits two signals is exit 2 and lists them", rc == 2 and all(b in out + err for b in both), (rc, out, err))
    csv = write(os.path.join(tmp, "both.csv"), b"time,top/core.0/vout,top/core/0/vout\n0.0,0.5,0.5\n1.0,1.5,1.5\n")
    rc, out, err = run(COMPARE, csv, act2, "--signals", "top.core.0.vout")
    case("--signals with a name that fits two signals is exit 2 and lists them", rc == 2 and all(b in out + err for b in both), (rc, out, err))

    # variants
    vdir = os.path.join(tmp, "variants")
    rc, out, err = run(VARIANTS, BASIC, vdir, "--cut", "32", "--change", "8", "--flips", "5")
    raw = open(BASIC, "rb").read()
    made = {f: open(os.path.join(vdir, f), "rb").read() for f in os.listdir(vdir)} if rc == 0 else {}
    case("variants.py writes cut, extended and changed copies", rc == 0 and made.get("cut-32.owsy") == raw[:32] and made.get("append-zero1.owsy") == raw + b"\0"
         and made.get("change-8.owsy") == raw[:8] + bytes([raw[8] ^ 0xFF]) + raw[9:] and sum(f.startswith("flip-") for f in made) == 5
         and all(len(v) == len(raw) and v != raw for f, v in made.items() if f.startswith("flip-")) and open(BASIC, "rb").read() == raw, (rc, err, sorted(made)))
    rc, out, err = run(VARIANTS, BASIC, vdir)
    rc2, out2, err2 = run(VARIANTS, BASIC, os.path.join(tmp, "big"), "--max-total", "100")
    rc3, out3, err3 = run(VARIANTS, BASIC, os.path.join(tmp, "bad"), "--change", "999999")
    case("variants.py refuses a folder that is not empty, too much data and an offset outside the file", (rc, rc2, rc3) == (2, 2, 2)
         and not os.path.exists(os.path.join(tmp, "big")), (rc, rc2, rc3, err, err2, err3))

    # ASan harness
    exe = os.path.join(tmp, "harness")
    san = ["gcc", "-g", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
    probe = write(os.path.join(tmp, "p.c"), b"int main(void){return 0;}\n")
    if os.name == "nt" or not shutil.which("gcc") or subprocess.run(san + [probe, "-o", exe], capture_output=True).returncode:
        print("SKIP the ASan harness (gcc with AddressSanitizer not available)")
    else:
        b = subprocess.run(san + ["-Wall", "-Werror", "-I", os.path.join(NR, "references"), os.path.join(NR, "assets", "asan_harness.c"), TEMPLATE,
                                  "-lm", "-o", exe], capture_output=True, text=True)
        files = [BASIC, p] + sorted(glob.glob(os.path.join(vdir, "*"))) + sorted(glob.glob(os.path.join(os.path.dirname(BASIC), "bad", "*.owsy")))
        r = subprocess.run([exe] + files, capture_output=True, text=True, errors="replace", timeout=300) if b.returncode == 0 else b
        rows = dict(x.split(": ", 1) for x in r.stdout.splitlines()) if r.returncode == 0 else {}
        case("the harness runs every good and damaged file without a memory error", r.returncode == 0 and len(rows) == len(files), (r.returncode, r.stderr))
        hashes = {os.path.basename(f): rows.get(f, "") for f in files}
        case("the harness refuses cut and extended copies and tells a changed value by its hash", hashes.get("basic.owsy", "").startswith("OK signals=5 points=1000")
             and hashes.get("cut-32.owsy") == "CORRUPT" and hashes.get("append-zero1.owsy") == "CORRUPT"
             and any(v.startswith("OK") and v != hashes["basic.owsy"] for k, v in hashes.items() if k.startswith("flip-")) , hashes)

    # the second invented format, with the snippets the troubleshooting page prints
    doc = open(os.path.join(SK, "waveform-format-analysis", "references", "troubleshooting.md"), encoding="utf-8").read()
    ns = {}
    for block in re.findall(r"```python\n(.*?)```", doc, re.S):
        exec(block, ns)
    gen = os.path.join(KIT, "examples", "packed", "gen_packed.py")

    def make(name, *args):
        path = os.path.join(tmp, name)
        rc, out, err = run(gen, path, *args)
        return open(path, "rb").read() if rc == 0 else b""

    sizes = {n: len(make(f"s{n}.owpk", "--signals", "1", "--value", "1365", "--points", str(n))) for n in (8, 16, 24)}
    case("OWPK: 8 points add 12 bytes, so no fixed width fits", sizes[16] - sizes[8] == 12 and sizes[24] - sizes[16] == 12, sizes)
    head = 24 + 1 + len("top/n0")
    d = open(os.path.join(tmp, "s8.owpk"), "rb").read()[head + 2:-2]
    case("OWPK: the bit search finds a known value every 12 bits", set(range(0, 96, 12)) <= set(ns["bit_find"](d, 1365, 12)), ns["bit_find"](d, 1365, 12))
    d = make("long.owpk", "--signals", "1", "--points", "100")[head:-2]
    parts, at = [], 0
    while at < len(d):
        size = struct.unpack_from("<H", d, at)[0]
        parts.append(d[at + 2:at + 2 + size])
        at += 2 + size

    def codes_of(raw):
        n = int.from_bytes(raw, "little")
        return [((n >> 12 * k & 4095) ^ 2048) - 2048 for k in range(len(raw) * 8 // 12)]

    want = [p * 7 % 4096 - 2048 for p in range(100)]  # signal 0 of the generator's formula
    cut = [8 * sum(map(len, parts[:k])) for k in range(1, len(parts))]
    case("OWPK: at least one value lies across a chunk border", len(parts) > 1 and any(c % 12 for c in cut), cut)
    alone = [c for piece in parts for c in codes_of(piece)]
    case("OWPK: chunk by chunk gives wrong values, the joined chunks give the right ones", alone[:31] == want[:31] and alone[:len(want)] != want
         and codes_of(b"".join(parts))[:100] == want, alone[28:36])
    d = make("z.owpk", "--points", "1000", "--compress")
    plain = make("plain.owpk", "--points", "1000")
    streams = b"".join(o for _, w, o in ns["zlib_streams"](d) if w == 15)
    start = 24 + 3 * 7
    case("OWPK: the codec search opens the compressed chunks", streams.startswith(plain[start + 2:start + 49]) and len(streams) == 4500, (len(streams), len(d)))
    case("OWPK: an unfinished file lacks the empty last chunk", make("u.owpk", "--unfinished") + b"\0\0" == make("f.owpk"), "")

    codes = []
    for v in ("2048", "-2049", "4096"):
        path = os.path.join(tmp, f"v{v}.owpk")
        codes.append((run(gen, path, f"--value={v}")[0], os.path.exists(path) or os.path.exists(path + ".csv")))
    case("OWPK: a value that does not fit 12 bits is exit 2 before a file is written", codes == [(2, False)] * 3, codes)
    ends = [run(gen, os.path.join(tmp, f"e{v}.owpk"), f"--value={v}", "--points", "1")[0] for v in ("-2048", "2047")]
    case("OWPK: both ends of the range are written", ends == [0, 0], ends)
    rc, out, err = run(VARIANTS, BASIC, os.path.join(tmp, "neg"), "--flips", "-1")
    rc2, out2, err2 = run(DUMP, lib, BASIC, "--x-from", "nan")
    case("a negative --flips and a nan range end are refused", (rc, rc2) == (2, 2) and not os.path.exists(os.path.join(tmp, "neg")) and not out2, (rc, rc2, err, err2))

    # a run that fails leaves nothing behind
    half = os.path.join(tmp, "half.owpk")
    write(half + ".csv", b"mine")
    rc, out, err = run(gen, half)
    case("gen_packed.py that cannot write the CSV removes the file it had written and keeps yours", rc == 2 and not os.path.exists(half)
         and open(half + ".csv", "rb").read() == b"mine", (rc, err))
    if os.name != "nt":
        limit = ("import resource, runpy, signal, sys; signal.signal(signal.SIGXFSZ, signal.SIG_IGN); "
                 "resource.setrlimit(resource.RLIMIT_FSIZE, (4000, 4000)); sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        full = os.path.join(tmp, "full")
        rc, out, err = run("-c", limit, VARIANTS, BASIC, full)
        case("variants.py that fails part way leaves neither copies nor the folder it made", rc == 2 and not os.path.exists(full), (rc, err))
        os.mkdir(full)
        rc, out, err = run("-c", limit, VARIANTS, BASIC, full)
        case("variants.py that fails part way in your empty folder leaves it empty", rc == 2 and os.listdir(full) == [], (rc, err))

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
