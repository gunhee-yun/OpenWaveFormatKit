#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests for dump.py views, compare.py's largest differences and escaped names, variants.py, the ASan harness, long names (with and without
owv_signal_name) in the template and the second invented format (with the snippets the analysis troubleshooting prints).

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


def short_of(full, i):
    """Spec 2.4, written again here: what owv_signal_info must give for this full name at index i."""
    raw, tail = full.encode(), b"~%d" % i
    if len(raw) <= 127 and not re.search(rb"~[0-9]+$", raw):
        return full
    cut = raw[:127 - len(tail)].decode("utf-8", "ignore")
    if (len(cut) - len(cut.rstrip("\\"))) % 2:
        cut = cut[:-1]
    return cut + tail.decode()


def esc(stored):
    return ".".join(c.replace("\\", "\\\\").replace(".", "\\.") for c in stored.split("/"))


def long_names(tmp, lib):
    """Names over 127 bytes or ending in ~digits, with a reader that has owv_signal_name (the template) and one that has not."""
    stored = ["a" * 127, "b" * 128,  # 0, 1: just fits, one byte too long
              "c" * 124 + "é" * 20, "d" * 122 + "\U0001F600" * 8,  # 2, 3: the cut falls inside a character
              "e" * 124 + ".tail", "f" * 123 + "\\tail",  # 4, 5: the cut falls inside "\." and after "\\"
              "g" * 140 + "one", "g" * 140 + "two",  # 6, 7: the same first 127 bytes
              "x" * 200, "x" * 125 + "~8",  # 8, 9: 9 is really called what 8 is shortened to
              "v~7", "w~", "top/" + "y" * 200 + "/z"]
    full = [esc(n) for n in stored]
    short = [short_of(f, i) for i, f in enumerate(full)]
    assert short[9] != short[8] == full[9]
    values = [[100.0 * i + k for k in range(3)] for i in range(len(stored))]
    body = struct.pack("<4sHHIIdd", b"OWSY", 1, 0, len(stored), 3, 0.0, 1.0)
    for n in stored:
        body += struct.pack("<H", len(n.encode())) + n.encode() + b"\x01V\x00"
    p = write(os.path.join(tmp, "long.owsy"), body + b"".join(struct.pack("<3d", *v) for v in values))

    # a reader as they were before: the same template, no owv_signal_name and no capability bit
    source = open(TEMPLATE, encoding="utf-8").read()
    source = source.replace(" | OWV_CAP_LONGNAME;", ";").replace("int owv_signal_name(", "int not_exported_name(").replace("OWV_API int not_exported", "static int not_exported")
    old_c = write(os.path.join(tmp, "old.c"), source.encode())
    rc, out, err = run(BUILD, old_c, "--id", "old", "--ext", ".owsy", "--include", os.path.join(NR, "references"), "--out", os.path.join(tmp, "old"))
    old = (glob.glob(os.path.join(tmp, "old", "*.so")) + glob.glob(os.path.join(tmp, "old", "*.dll")) + [""])[0]
    case("the template without the export still builds", rc == 0 and old, out + err)

    # the export itself (spec 10.2, strings as 4.3)
    code = """if 1:
        import ctypes as C, sys
        class S(C.Structure):
            _fields_ = [("struct_size", C.c_uint32), ("reserved", C.c_uint32), ("name", C.c_char * 128), ("unit", C.c_char * 16), ("samples", C.c_uint64)]
        L = C.CDLL(sys.argv[1]); h = C.c_uint64(0)
        assert L.owv_open(sys.argv[2].encode(), C.byref(h)) == 0
        name = L.owv_signal_name
        name.argtypes = [C.c_uint64, C.c_uint32, C.c_void_p, C.c_uint32, C.POINTER(C.c_uint32)]
        out = []
        for i in range(int(sys.argv[3])):
            need, sig = C.c_uint32(0), S(struct_size=C.sizeof(S))
            assert L.owv_signal_info(h, i, C.byref(sig)) == 0
            assert name(h, i, None, 0, C.byref(need)) == 6 and need.value > 1       # size query
            n, buf = need.value, C.create_string_buffer(b"#" * 400, 400)
            for cap in (0, 1, n - 1):
                need.value = 0
                assert name(h, i, buf, cap, C.byref(need)) == 6 and need.value == n and buf.raw == b"#" * 400
            assert name(h, i, buf, n, C.byref(need)) == 0 and need.value == n and buf.raw[n - 1:] == b"\\0" + b"#" * (400 - n)
            assert name(h, i, None, n, C.byref(need)) == 7 and name(h, i, buf, 400, None) == 7
            out.append(sig.name.decode() + "\\t" + buf.value.decode())
        need, buf = C.c_uint32(77), C.create_string_buffer(b"#" * 8, 8)
        assert name(h, int(sys.argv[3]), buf, 8, C.byref(need)) == 7 and name(h.value + 1, 0, buf, 8, C.byref(need)) == 7
        assert need.value == 77 and buf.raw == b"#" * 8
        sys.stdout.buffer.write("\\n".join(out).encode())
    """
    rc, out, err = run("-c", code, lib, p, len(stored))
    case("owv_signal_name: size query, small buffer unchanged, exact size, bad index, bad handle, NULL; short names by the rule",
         rc == 0 and out.split("\n") == [f"{s}\t{f}" for s, f in zip(short, full)], (rc, out[-300:], err))

    act, was = os.path.join(tmp, "long.full.jsonl"), os.path.join(tmp, "long.old.jsonl")
    rc, out, err = run(DUMP, lib, p, "--out", act)
    rows = jsonl(open(act, encoding="utf-8").read())[1:] if rc == 0 else []
    case("dump.py gives every full name, and marks none", rc == 0 and "note" not in err and [r["name"] for r in rows] == [n.split("/") for n in stored]
         and not any("shortened" in r for r in rows), (rc, err))
    rc, out, err = run(DUMP, old, p, "--out", was)
    rows = jsonl(open(was, encoding="utf-8").read())[1:] if rc == 0 else []
    marked = [r["i"] for r in rows if r.get("shortened") is True]
    case("without the export dump.py gives the short names, marks them and says so", rc == 0 and [".".join(r["name"]) for r in rows][:4] == short[:4]
         and marked == [i for i, (s, f) in enumerate(zip(short, full)) if s != f] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12]
         and "11 signal name(s) are shortened" in err and "not the real name" in err, (rc, marked, err))

    def view(library, name):
        rc, out, err = run(DUMP, library, p, "--signal", name)
        return (rc, [r["i"] for r in jsonl(out)[1:]] if rc == 0 else out), err

    got = [view(lib, full[i])[0] for i in (6, 7, 9, 10)]
    case("a full name chooses its own signal, also one that reads like another one's short name",
         got == [(0, [6]), (0, [7]), (0, [9]), (0, [10])], got)
    got, err = view(old, short[8])
    got2, err2 = view(old, "#9")
    case("without the export a short name still chooses, with a note; #index is quiet about it", got == (0, [8]) and "not a real name" in err
         and got2 == (0, [9]) and "not a real name" not in err2, (got, err, got2, err2))

    copy = write(os.path.join(tmp, "long.expected.jsonl"), open(act, "rb").read())
    rc, out, err = run(COMPARE, copy, act)
    case("full names on both sides are a MATCH", rc == 0 and "RESULT: MATCH" in out, out + err)
    rc, out, err = run(COMPARE, copy, was)
    case("full names against a reader without them: DIFFERENT, and it says why", rc == 1 and "that reader has no owv_signal_name" in out, out + err)
    rc, out, err = run(COMPARE, write(os.path.join(tmp, "long.expected.old.jsonl"), open(was, "rb").read()), was)
    case("equal short names are not a MATCH: the full names were never compared", rc == 3 and "PARTIAL_MATCH" in out and "full name was not compared" in out, out + err)

    def csv(header, i, *more):
        text = f'time,"{header}"\n' + "".join(f"{k}.000000,{values[i][k]:.6f}\n" for k in range(3))
        return run(COMPARE, write(os.path.join(tmp, "h.csv"), text.encode()), *more)[:2]

    got = [csv(full[i], i, act) for i in (6, 7, 9)]
    case("CSV headers with full names find their own signal", all(rc == 3 and f"#{i} " in o and "CONSISTENT" in o for (rc, o), i in zip(got, (6, 7, 9))), got)
    rc, o = csv(full[6], 7, act)
    case("the values of the signal that differs only after 127 bytes are DIFFERENT", rc == 1, o)
    rc, o = csv(short[8], 8, was)
    case("without the export a header that reads like a short name is not matched by itself", rc == 2 and "shortened name of #8" in o
         and "CONSISTENT" not in o, o)
    rc, o = csv(short[8], 8, was, "--map", short[8] + "=#8")
    case("--map with #index compares it, marked as shortened", rc == 3 and "(shortened name)" in o and "CONSISTENT" in o, o)

def small_fixes(tmp):
    """A template without f64 builds without a warning; check.py leaves the OWV folder as it found it."""
    gcc = shutil.which("gcc")
    if gcc and os.name != "nt":
        source = open(TEMPLATE, encoding="utf-8").read()
        for call in ("lef64(hdr + 16)", "lef64(hdr + 24)", "lef64(raw + 8 * i)"):
            assert source.count(call) == 1, call
            source = source.replace(call, "0.0")
        no_f64 = write(os.path.join(tmp, "nof64.c"), source.encode())
        r = subprocess.run([gcc, "-c", "-Wall", "-Wextra", "-Werror=unused-function", "-I", os.path.join(NR, "references"), no_f64,
                            "-o", os.path.join(tmp, "nof64.o")], capture_output=True, text=True, errors="replace")
        case("a template whose format has no f64 compiles without an unused-function warning", r.returncode == 0, r.stderr)
    else:
        print("SKIP the unused-function warning (needs gcc)")

    owv = os.path.join(tmp, "fake-owv")  # stands for an OWV folder: a package whose checker is one line
    os.makedirs(os.path.join(owv, "openwaveviewer", "native"))
    for rel, text in (("__init__.py", ""), ("native/__init__.py", ""), ("native/check.py", "print('PASS one')\n")):
        write(os.path.join(owv, "openwaveviewer", *rel.split("/")), text.encode())
    found = lambda: sorted(os.path.relpath(os.path.join(d, n), owv) for d, dirs, files in os.walk(owv) for n in dirs + files)
    before = found()
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    r = subprocess.run([sys.executable, os.path.join(NR, "scripts", "check.py"), "no.owvplugin.json", "--owv", owv], env=env,
                       capture_output=True, text=True, errors="replace", timeout=300)
    case("check.py writes nothing into the OWV folder", r.returncode == 0 and found() == before, (r.returncode, r.stderr, sorted(set(found()) - set(before))))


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

    # peak memory of the whole run: with --out two processes work, and the one that puts the file in place must not hold the dump
    big = write(os.path.join(tmp, "large.owsy"), owsy(["a", "b", "c", "d", "e"], 400000))  # the output is about 50 MB
    rc, out, err = run(DUMP, lib, big, "--max-data", "1000000", "--stats", "--out", os.path.join(tmp, "large.jsonl"))
    peaks = [float(x) for x in re.findall(r"peak memory(?: of the \S+ process)? ([\d.]+) MiB", err)]
    case("--stats with --out prints the peak memory of both processes", rc == 0 and len(peaks) == 2 and "reading process" in err and "writing process" in err, (rc, err))
    case("the writing process does not read the whole dump into memory", len(peaks) == 2 and peaks[1] < 60, (rc, err))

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

    long_names(tmp, lib)
    small_fixes(tmp)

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

    if os.name != "nt" and shutil.which("gcc") and os.path.isfile(exe):  # owv_sniff is optional: the harness links without it
        source = open(TEMPLATE, encoding="utf-8").read().replace("OWV_API int owv_sniff(", "static __attribute__((unused)) int not_exported_sniff(")
        bare = write(os.path.join(tmp, "nosniff.c"), source.encode())
        exe2 = os.path.join(tmp, "harness2")
        b = subprocess.run(san + ["-Wall", "-Werror", "-I", os.path.join(NR, "references"), os.path.join(NR, "assets", "asan_harness.c"), bare,
                                  "-lm", "-o", exe2], capture_output=True, text=True)
        r = subprocess.run([exe2, BASIC], capture_output=True, text=True, errors="replace", timeout=300) if b.returncode == 0 else b
        case("the harness builds and runs with a reader that leaves out owv_sniff", r.returncode == 0 and "OK signals=5" in r.stdout, r.stdout + r.stderr)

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


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
