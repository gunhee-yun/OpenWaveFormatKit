#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Your files are never damaged by a tool of the kit, whatever fails. Also: the kit runs on Python 3.8.

    python tests/test_protect.py              OWFK_KIT=<kit folder> tests another copy of the kit

Every command-line tool is run in a folder seeded with files of the user: files with the names of the tool's outputs, of
its temporary names, of its inputs and an older good result. Failures are injected (a reader that fails in the middle of
a file, a compiler that fails, a library or input that is missing, a run that is killed). After every run each seeded file
must be byte-identical, except a file the run was explicitly told to replace (--overwrite) or an earlier output of the
same tool that a successful run replaces. Then: the copies of the shared write helper are identical, and no Python 3.9+
feature is used anywhere (a syntax check against 3.8 plus a scan for 3.9+ library calls and annotations).
Needs a C compiler (it builds the example reader once with two test hooks). Exit 0 = all pass.
"""
import ast
import atexit
import ctypes
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("OWFK_KIT") or os.path.dirname(TESTS)
SK = os.path.join(KIT, "skills")
NR, FA, RB = (os.path.join(SK, d, "scripts") for d in ("owv-native-reader", "waveform-format-analysis", "waveform-reader-builder"))
BUILD, DUMP, CHECK, INSTALL = (os.path.join(NR, f) for f in ("build.py", "dump.py", "check.py", "install_isolated.py"))
BUILD_SH = os.path.join(NR, "build.sh")
PROBE, COMPARE = os.path.join(FA, "probe.py"), os.path.join(RB, "compare.py")
GEN = os.path.join(KIT, "examples", "synth", "gen_synth.py")
TEMPLATE = os.path.join(SK, "owv-native-reader", "assets", "reader_template.c")
SAMPLE = os.path.join(KIT, "examples", "synth", "sample")
results = []
TMP = tempfile.mkdtemp(prefix="owfk-protect-")
atexit.register(shutil.rmtree, TMP, True)
COUNT = [0]


def case(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {str(detail)[-500:]}"))


def run(*cmd, env=None, cwd=None, timeout=300):
    r = subprocess.run([sys.executable, "-I", *map(str, cmd)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, cwd=cwd, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def fast_env():
    if os.name != "nt" or shutil.which("cl"):
        return None
    try:
        spec = importlib.util.spec_from_file_location("buildmod", BUILD)
        m = importlib.util.module_from_spec(spec)
        sys.path.insert(0, NR)
        spec.loader.exec_module(m)
        via = m.find_vcvars()
        return m.vcvars_env(via) if via and via[0] else None
    except Exception:
        return None


FAST = None


def fresh(name="f"):
    COUNT[0] += 1
    d = os.path.join(TMP, f"{name}{COUNT[0]}")
    os.makedirs(d)
    return d


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def seed(folder, files):
    """Create the user's files; returns {path: bytes}."""
    made = {}
    for name, data in files.items():
        p = os.path.join(folder, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        made[p] = data if isinstance(data, bytes) else data.encode("utf-8")
    return made


def kept(seeds, replaced=()):
    """Every seeded file still exists with exactly its bytes, except those named in `replaced`. Returns '' or what changed."""
    bad = []
    for p, data in seeds.items():
        if os.path.basename(p) in replaced:
            continue
        try:
            now = open(p, "rb").read()
        except OSError:
            bad.append(f"{os.path.basename(p)} is gone")
            continue
        if now != data:
            bad.append(f"{os.path.basename(p)} changed ({len(data)} -> {len(now)} bytes)")
    return "; ".join(bad)


def check(name, seeds, ok_rc, rc, out, replaced=(), extra=True, extra_detail=""):
    bad = kept(seeds, replaced)
    case(name, ok_rc(rc) and not bad and extra and "Traceback" not in out, f"rc={rc} {bad} {extra_detail} {out[-300:]}")


def leftovers(folder, before):
    return sorted(set(os.listdir(folder)) - set(before))


# ---------------------------------------------------------------------------------------------------------- the reader
HOOK = r'''
    { const char *fa = getenv("OWFK_FAIL_AT");  /* test hooks: fail from this sample on / wait before every read */
      const char *sl = getenv("OWFK_SLOW_MS");
      if (sl) { int ms = atoi(sl); if (ms > 0) { OWFK_SLEEP(ms); } }
      if (fa && start >= (uint64_t)strtoull(fa, NULL, 10)) return fail(OWV_E_IO, "injected IO error"); }
'''
OPEN_HOOK = r'''
    { const char *om = getenv("OWFK_OPEN_MS");  /* test hook: wait before the file is opened (a slow refusal) */
      if (om) { int ms = atoi(om); if (ms > 0) { OWFK_SLEEP(ms); } } }
'''
SLEEP = '''#ifdef _WIN32
#include <windows.h>
#define OWFK_SLEEP(ms) Sleep(ms)
#else
#include <time.h>
#define OWFK_SLEEP(ms) do { struct timespec ts_; ts_.tv_sec = (ms) / 1000; ts_.tv_nsec = ((ms) % 1000) * 1000000L; nanosleep(&ts_, NULL); } while (0)
#endif
'''


def build_reader():
    src = open(TEMPLATE, encoding="utf-8", newline="").read()
    sig = "OWV_API int owv_read(uint64_t handle, uint32_t index, uint64_t start, uint64_t count, double *x, double *y, uint64_t *returned) {\n"
    osig = "OWV_API int owv_open(const char *path, uint64_t *handle) {\n"
    assert src.count(sig) == 1 and src.count(osig) == 1
    src = "#define _POSIX_C_SOURCE 200809L\n" + SLEEP + src.replace(sig, sig + HOOK).replace(osig, osig + OPEN_HOOK)
    d = fresh("reader")
    c = os.path.join(d, "hooked.c")
    open(c, "w", encoding="utf-8", newline="\n").write(src)
    out = os.path.join(d, "out")
    rc, o = run(BUILD, c, "--id", "owsy", "--ext", ".owsy", "--out", out, env=FAST)
    lib = glob.glob(os.path.join(out, "*owsy.dll")) + glob.glob(os.path.join(out, "libowsy.so"))
    if rc != 0 or not lib:
        print("cannot build the test reader:", o[-800:])
        sys.exit(2)
    return lib[0]


def good_sample(folder, name="in.owsy"):
    p = os.path.join(folder, name)
    shutil.copy(os.path.join(SAMPLE, "basic.owsy"), p)
    return p


# ------------------------------------------------------------------------------------------------------------ dump.py
def test_dump(lib):
    FOREIGN = "user's own notes, not a dump\n"
    # the owner's case: an IO error in the middle of reading must leave a good older dump as it was
    d = fresh()
    inp = good_sample(d)
    out = os.path.join(d, "actual.jsonl")
    rc, o = run(DUMP, lib, inp, "--out", out)
    good = open(out, "rb").read()
    case("setup: a good dump of 5 signals exists", rc == 0 and len(good) > 5000, o)
    before = os.listdir(d)
    for at in ("0", "100", "150"):
        rc, o = run(DUMP, lib, inp, "--out", out, "--chunk", "50", env=dict(os.environ, OWFK_FAIL_AT=at))
        case(f"P0-1 a read error from sample {at} on leaves the older dump byte-identical and says so", rc == 4 and open(out, "rb").read() == good
             and "nothing was written" in o and not leftovers(d, before), f"rc={rc} size={os.path.getsize(out)} {o[-200:]}")
    rc, o = run(DUMP, lib, inp, "--out", out, "--chunk", "7", env=dict(os.environ, OWFK_FAIL_AT="100"))
    case("P0-1 the same with 7 samples per read", rc == 4 and open(out, "rb").read() == good and not leftovers(d, before), o)
    rc, o = run(DUMP, lib, inp, "--chunk", "50", env=dict(os.environ, OWFK_FAIL_AT="100"))
    case("a read error without --out still prints the error line on stdout and exits 3", rc == 3 and '"type":"error"' in o, o)
    rc, o = run(DUMP, lib, inp, "--out", os.path.join(d, "new.jsonl"), "--chunk", "50", env=dict(os.environ, OWFK_FAIL_AT="100"))
    case("a failed run creates no output file and no temporary file", rc == 4 and not os.path.exists(os.path.join(d, "new.jsonl"))
         and not leftovers(d, before), (rc, os.listdir(d)))
    # r5: the owner's own check: a damaged input (cut files) is refused by the plugin with exit 3 and must not replace the good dump
    raw = open(inp, "rb").read()
    for cut in (3651, 700, len(raw) - 9):
        cutf = os.path.join(d, f"cut{cut}.owsy")
        open(cutf, "wb").write(raw[:cut])
        rc, o = run(DUMP, lib, cutf, "--out", out)
        case(f"r5: a refusal at open of a file cut at {cut} bytes (exit 3) leaves the good dump byte-identical and says so", rc == 4 and open(out, "rb").read() == good
             and "NOT replaced" in o and '"type":"error"' in o and "unchanged" in o and not leftovers(d, before + [f"cut{c}.owsy" for c in (3651, 700, len(raw) - 9)]), f"rc={rc} size={os.path.getsize(out)} {o[-300:]}")
    empty = os.path.join(d, "empty.jsonl")
    open(empty, "wb").close()
    rc, o = run(DUMP, lib, os.path.join(d, "cut700.owsy"), "--out", empty)
    case("r5: a refusal does not replace an existing empty file either (an empty file is not proven to be a dump: refused up front, exit 2)", rc == 2 and os.path.getsize(empty) == 0, o)
    newname = os.path.join(d, "refused-new.jsonl")
    rc, o = run(DUMP, lib, os.path.join(d, "cut700.owsy"), "--out", newname)
    first = open(newname, "rb").read() if os.path.exists(newname) else b""
    case("r5: with a new --out name the refusal writes the error record (compare --expect-error reads it) and the message says so", rc == 3 and b'"type":"error"' in first
         and "now holds that error record" in o, o)
    rc2, o2 = run(COMPARE, "--expect-error", "CORRUPT,UNSUPPORTED,NOT_OURS,IO", newname, os.path.join(d, "cut700.owsy"), lib)
    case("r5: compare.py --expect-error accepts that record (input and library given)", rc2 == 0 and "PASS" in o2, o2)
    before_ow = open(out, "rb").read()
    rc, o = run(DUMP, lib, os.path.join(d, "cut700.owsy"), "--out", out, "--overwrite")
    case("r7 P1-4 (was r5): with --overwrite a refusal still replaces NOTHING: exit 4, the file is unchanged", rc == 4 and open(out, "rb").read() == before_ow and "NOT replaced" in o, o)
    open(out, "wb").write(good)
    # unreadable / missing things
    seeds = seed(d, {"keep.jsonl": good, "other.txt": FOREIGN, ".dump-x.tmp": "my tmp", "actual.jsonl.tmp": "my tmp 2", ".actual.jsonl.tmp": "my tmp 3"})
    seeds[out] = good
    rc, o = run(DUMP, lib, os.path.join(d, "missing.owsy"), "--out", out)
    check("a missing input leaves every seeded file and the older dump as they were", seeds, lambda r: r == 2, rc, o)
    rc, o = run(DUMP, os.path.join(d, "missing.dll"), inp, "--out", out)
    check("a missing library leaves every seeded file and the older dump as they were", seeds, lambda r: r == 2, rc, o)
    rc, o = run(DUMP, inp, inp, "--out", out)  # the input as 'library': not loadable
    check("a library that is not a reader leaves every seeded file as it was", seeds, lambda r: r == 2, rc, o)
    # outputs onto user files
    for tgt, why in (("other.txt", "a foreign file"), ("in.owsy", "the input"), (os.path.basename(lib) if os.path.dirname(lib) == d else None, "x")):
        if not tgt:
            continue
        seeds2 = dict(seeds)
        seeds2.update(seed(d, {"other.txt": FOREIGN}))
        seeds2[inp] = open(inp, "rb").read()
        rc, o = run(DUMP, lib, inp, "--out", os.path.join(d, tgt))
        check(f"--out onto {why} is refused and every seeded file stays", seeds2, lambda r: r == 2, rc, o)
    seeds3 = dict(seeds)
    seeds3[inp] = open(inp, "rb").read()
    rc, o = run(DUMP, lib, inp, "--out", inp, "--overwrite")
    check("--overwrite never allows replacing the input", seeds3, lambda r: r == 2, rc, o)
    lib_copy = os.path.join(d, os.path.basename(lib))
    shutil.copy(lib, lib_copy)
    seeds3[lib_copy] = open(lib_copy, "rb").read()
    rc, o = run(DUMP, lib_copy, inp, "--out", lib_copy, "--overwrite")
    check("--overwrite never allows replacing the library", seeds3, lambda r: r == 2, rc, o)
    # success next to the temp-name seeds
    d2 = fresh()
    inp2 = good_sample(d2)
    seeds4 = seed(d2, {".dump-x.tmp": "t1", "actual.jsonl.tmp": "t2", ".actual.jsonl.tmp": "t3", "actual.jsonl.bak": "t4", "notes.txt": FOREIGN})
    seeds4[inp2] = open(inp2, "rb").read()
    rc, o = run(DUMP, lib, inp2, "--out", os.path.join(d2, "actual.jsonl"))
    check("a good run next to files with the tool's possible temporary names leaves those files alone", seeds4, lambda r: r == 0, rc, o,
          extra=os.path.isfile(os.path.join(d2, "actual.jsonl")))
    rc, o = run(DUMP, lib, inp2, "--out", os.path.join(d2, "notes.txt"), "--overwrite")
    case("--overwrite replaces a foreign --out file (the user asked)", rc == 0 and b'"type":"file"' in open(os.path.join(d2, "notes.txt"), "rb").read(), o)
    # interrupted: killed while writing; the older dump stays
    d3 = fresh()
    inp3 = good_sample(d3)
    out3 = os.path.join(d3, "actual.jsonl")
    rc, o = run(DUMP, lib, inp3, "--out", out3)
    good3 = open(out3, "rb").read()
    before3 = set(os.listdir(d3))
    p = subprocess.Popen([sys.executable, "-I", DUMP, lib, inp3, "--out", out3, "--chunk", "1"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=dict(os.environ, OWFK_SLOW_MS="40"))
    seen = False
    for _ in range(100):
        time.sleep(0.1)
        if set(os.listdir(d3)) - before3:
            seen = True
            break
    p.kill()
    p.communicate()
    case("a run killed while it was writing leaves the older dump byte-identical (the temporary file was in use: this really was mid-run)",
         seen and open(out3, "rb").read() == good3, (seen, os.listdir(d3)))


# ---------------------------------------------------------------------------------------------------------- build.py
def fake_manifest(extra=None):
    m = {"manifest_version": 1, "id": "owsy", "name": "my own plugin, hand written", "note": "do not lose me"}
    m.update(extra or {})
    return json.dumps(m, indent=1)


def test_build():
    src = os.path.join(TMP, "reader.c")
    shutil.copy(TEMPLATE, src)
    bad_src = os.path.join(TMP, "broken.c")
    open(bad_src, "w").write('#include "owv_plugin.h"\nint broken( { \n')
    lib_name = "owsy.dll" if os.name == "nt" else "libowsy.so"
    ext = ["--id", "owsy", "--ext", ".owsy"]
    # P0-3: the owner's case, and every plausible temporary name
    d = fresh()
    tmpnames = {"owsy.owvplugin.json.tmp": "user data in a file called .tmp", "owsy.obj": "user obj", "owsy.exp": "user exp", "owsy.lib": "user lib",
                lib_name + ".tmp": "user lib tmp", ".owsy.owvplugin.json.tmp": "dot tmp", "notes.txt": "notes"}
    seeds = seed(d, tmpnames)
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    check("P0-3 a build next to files with the tool's possible temporary and by-product names leaves them alone and works", seeds, lambda r: r == 0, rc, o,
          extra=os.path.isfile(os.path.join(d, lib_name)) and os.path.isfile(os.path.join(d, "owsy.owvplugin.json")))
    case("the manifest names the library and says who wrote it (and a work folder is not left behind)",
         json.load(open(os.path.join(d, "owsy.owvplugin.json"))).get("written_by") and not [n for n in os.listdir(d) if n.startswith(".owfk-build")], os.listdir(d))
    # a rebuild replaces its own earlier output; a compiler failure leaves it
    before = {n: sha(os.path.join(d, n)) for n in (lib_name, "owsy.owvplugin.json")}
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    case("a rebuild over this tool's own earlier library and manifest works", rc == 0, o)
    seeds_all = dict(seeds)
    seeds_all.update({os.path.join(d, n): open(os.path.join(d, n), "rb").read() for n in (lib_name, "owsy.owvplugin.json")})
    rc, o = run(BUILD, bad_src, *ext, "--out", d, env=FAST)
    check("a compiler failure leaves the earlier library, manifest and every seeded file byte-identical and no work folder behind", seeds_all, lambda r: r != 0, rc, o,
          extra=not [n for n in os.listdir(d) if n.startswith(".owfk-build")], extra_detail=os.listdir(d))
    # foreign files with the output names
    d = fresh()
    seeds = seed(d, {"owsy.owvplugin.json": fake_manifest(), lib_name: b"MZ not a reader, a user file\n", "notes.txt": "n"})
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    check("a hand-written manifest and a foreign file with the library's name stop the build; nothing changes", seeds, lambda r: r != 0, rc, o,
          extra="already exists" in o and not [n for n in os.listdir(d) if n.startswith(".owfk-build")])
    d = fresh()
    seeds = seed(d, {"owsy.owvplugin.json": fake_manifest()})
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    check("a hand-written manifest alone stops the build before the compiler runs; no library is made", seeds, lambda r: r != 0, rc, o,
          extra=not os.path.exists(os.path.join(d, lib_name)))
    d = fresh()
    seeds = seed(d, {lib_name: b"foreign library bytes"})
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    check("a foreign file with the library's name stops the build", seeds, lambda r: r != 0, rc, o)
    # a manifest that this tool wrote and the user then edited
    d = fresh()
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    mp = os.path.join(d, "owsy.owvplugin.json")
    m = json.load(open(mp))
    m["lazy"] = False  # the user's edit
    open(mp, "w").write(json.dumps(m, indent=2))
    seeds = {mp: open(mp, "rb").read()}
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    check("a manifest this tool wrote but you edited since is kept", seeds, lambda r: r != 0, rc, o)
    rc, o = run(BUILD, src, *ext, "--out", d, "--overwrite", env=FAST)
    case("--overwrite replaces it on purpose", rc == 0 and "lazy" not in open(mp).read(), o)
    # the source is never replaced
    d = fresh()
    own = os.path.join(d, lib_name)
    shutil.copy(src, own)
    seeds = {own: open(own, "rb").read()}
    rc, o = run(BUILD, own, *ext, "--out", d, "--overwrite", env=FAST)
    check("the source file is never replaced, not even with --overwrite", seeds, lambda r: r != 0, rc, o)
    # --out is a file
    f = os.path.join(fresh(), "afile")
    seeds = seed(os.path.dirname(f), {"afile": "i am a file"})
    rc, o = run(BUILD, src, *ext, "--out", f, env=FAST)
    check("--out that is a file is refused", seeds, lambda r: r != 0, rc, o)
    # no compiler at all
    d = fresh()
    seeds = seed(d, {"owsy.owvplugin.json": fake_manifest()})
    rc, o = run(BUILD, src, *ext, "--out", d, "--cc", "no-such-compiler-xyz", "--overwrite", env=FAST)
    case("a compiler that does not exist changes nothing in --out (also with --overwrite)", rc != 0 and not [n for n in os.listdir(d) if n != "owsy.owvplugin.json"] and open(os.path.join(d, "owsy.owvplugin.json")).read() == fake_manifest(),
         (rc, os.listdir(d), o[-200:]))


def test_build_sh():
    if os.name == "nt" or not shutil.which("sh"):
        print("SKIP build.sh (needs a POSIX shell and gcc)")
        return
    src = os.path.join(TMP, "reader.c")
    shutil.copy(TEMPLATE, src)
    bad_src = os.path.join(TMP, "broken.c")

    def sh(*args, env=None):
        r = subprocess.run(["sh", BUILD_SH, *args], capture_output=True, text=True, errors="replace", env=env)
        return r.returncode, r.stdout + r.stderr
    d = fresh()
    seeds = seed(d, {"libowsy.so.tmp": "mine", "owsy.owvplugin.json.tmp": "mine2", "notes.txt": "n"})
    rc, o = sh(src, "owsy", d)
    check("build.sh next to files with temporary names leaves them alone and builds", seeds, lambda r: r == 0, rc, o, extra=os.path.isfile(os.path.join(d, "libowsy.so")))
    seeds[os.path.join(d, "libowsy.so")] = open(os.path.join(d, "libowsy.so"), "rb").read()
    rc, o = sh(bad_src, "owsy", d)
    check("build.sh: a compiler failure leaves the earlier library and every seeded file as they were; no work folder left", seeds, lambda r: r != 0, rc, o,
          extra=not [n for n in os.listdir(d) if n.startswith(".owfk-build")])
    # r6 P0-1/P1-6: the proof is lib<id>.so.owfk-build (names the script, the real path and the sha256); a checksum file proves nothing
    lib = os.path.join(d, "libowsy.so")
    mark = lib + ".owfk-build"
    rc, o = sh(src, "owsy", d)
    case("build.sh: a second build over its own library works", rc == 0, o)
    first = open(mark).read().split("\n")[0] if os.path.isfile(mark) else ""
    case("build.sh: the mark names the script, the library's sha256 and its real path", first.startswith("owfk-build.sh 1 " + sha(lib) + " ") and first.endswith("libowsy.so"), first)
    good = open(lib, "rb").read()
    with open(lib, "ab") as f:
        f.write(b"\0 edited")
    edited = open(lib, "rb").read()
    rc, o = sh(src, "owsy", d)
    case("build.sh: an edited library (sha256 no longer matches) is not replaced", rc != 0 and open(lib, "rb").read() == edited, o)
    markbytes = open(mark, "rb").read()
    os.remove(mark)
    open(lib, "wb").write(good)
    rc, o = sh(src, "owsy", d)
    case("build.sh: a genuine reader library without its mark (any other tool's) is not replaced", rc != 0 and open(lib, "rb").read() == good, o)
    open(mark, "wb").write(markbytes)
    d2 = fresh()
    shutil.copy(lib, os.path.join(d2, "libowsy.so"))
    shutil.copy(mark, os.path.join(d2, "libowsy.so.owfk-build"))
    before = open(os.path.join(d2, "libowsy.so"), "rb").read()
    rc, o = sh(src, "owsy", d2)
    case("build.sh P0-1: a library and its mark copied to another folder prove nothing there (the mark is bound to its real path)", rc != 0 and open(os.path.join(d2, "libowsy.so"), "rb").read() == before, o)
    # P0-1: what every release ships, a checksum file made by sha256sum, is no proof
    d3 = fresh()
    foreign = os.path.join(d3, "libforeign.so")
    open(foreign, "wb").write(b"ANOTHER PROJECT'S READER\n")
    r = subprocess.run(["sha256sum", "libforeign.so"], cwd=d3, capture_output=True, text=True)
    open(foreign + ".sha256", "w").write(r.stdout)
    seeds3 = {foreign: open(foreign, "rb").read(), foreign + ".sha256": open(foreign + ".sha256", "rb").read()}
    rc, o = sh(src, "foreign", d3)
    check("build.sh P0-1: a foreign library with its sha256sum checksum file is not replaced, the checksum file is not touched", seeds3, lambda r: r != 0, rc, o)
    # P1-6: a lib<id>.so.sha256 of the user's is never read, rewritten or removed, whether or not the build runs
    d4 = fresh()
    note = os.path.join(d4, "libdemo.so.sha256")
    open(note, "w").write("my note: checksum of the v1 release was abc123\n")
    rc, o = sh(src, "demo", d4)
    case("build.sh P1-6: a file lib<id>.so.sha256 of yours is left byte-identical by a build that works", rc == 0 and open(note).read() == "my note: checksum of the v1 release was abc123\n", o)
    rc, o = sh(src, "demo", d4)
    case("build.sh P1-6: and by the next build over the script's own library", rc == 0 and open(note).read() == "my note: checksum of the v1 release was abc123\n", o)
    d5 = fresh()
    os.mkdir(os.path.join(d5, "libdemo.so.owfk-build"))
    rc, o = sh(src, "demo", d5)
    case("build.sh: a folder named like the mark is refused before the compiler runs", rc == 2 and not os.path.exists(os.path.join(d5, "libdemo.so")), o)
    rc, o = sh("--help")
    case("build.sh --help prints the usage and exits 0", rc == 0 and "sh build.sh" in o, o)
    rc, o = sh(src, "demo", "-x")
    case("build.sh refuses an out_dir that starts with a dash", rc == 2 and not os.path.exists("-x"), o)
    d = fresh()
    seeds = seed(d, {"libowsy.so": "a user file, not a library"})
    rc, o = sh(src, "owsy", d)
    check("build.sh: a foreign file with the library's name is not replaced", seeds, lambda r: r != 0, rc, o)
    rc, o = sh(src, "owsy", d, env=dict(os.environ, OWFK_OVERWRITE="1"))
    case("build.sh: OWFK_OVERWRITE=1 replaces it on purpose", rc == 0 and open(os.path.join(d, "libowsy.so"), "rb").read(4) == b"\x7fELF", o)
    # a cleanup step that fails after the library was replaced must not report the build as failed
    d6, fake = fresh(), fresh()
    with open(os.path.join(fake, "rm"), "w", newline="\n") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(os.path.join(fake, "rm"), 0o755)
    rc, o = sh(src, "demo", d6, env=dict(os.environ, PATH=fake + os.pathsep + os.environ["PATH"]))
    case("build.sh: a cleanup that fails after the library is in place still exits 0", rc == 0 and os.path.isfile(os.path.join(d6, "libdemo.so")), (rc, o[-300:]))


# ------------------------------------------------------------------------------------------------------- gen_synth.py
def test_gen():
    d = fresh()
    seeds = seed(d, {"basic.csv": "time,v\n0,1\n", "basic.csv.tmp": "t", ".basic.csv.tmp": "t2", "basic.owsy.tmp": "t3", "notes.txt": "n",
                     "bad/expected_status.json.tmp": "t4", "bad/mine.owsy": "my own damaged file"})
    rc, o = run(GEN, d)
    check("P0-2 an edited basic.csv stops gen_synth.py before it writes anything", seeds, lambda r: r != 0, rc, o,
          extra=sorted(os.listdir(d)) == sorted({"basic.csv", "basic.csv.tmp", ".basic.csv.tmp", "basic.owsy.tmp", "notes.txt", "bad"}), extra_detail=os.listdir(d))
    d = fresh()  # the owner's case: an earlier run, then the user edits basic.csv, then the script runs again
    run(GEN, d)
    open(os.path.join(d, "basic.csv"), "wb").write(b"my edited csv\n")
    seeds = {os.path.join(d, "basic.csv"): b"my edited csv\n", os.path.join(d, "basic.owsy"): open(os.path.join(d, "basic.owsy"), "rb").read()}
    rc, o = run(GEN, d)
    check("P0-2 an earlier run followed by an edited basic.csv: the next run stops and keeps the edit", seeds, lambda r: r != 0, rc, o)
    d = fresh()
    seeds = seed(d, {"basic.csv.tmp": "t", ".basic.csv.tmp": "t2", "basic.owsy.tmp": "t3", "notes.txt": "n", "bad/mine.owsy": "mine", "bad/expected_status.json.tmp": "t4"})
    rc, o = run(GEN, d)
    check("gen_synth.py next to files with temporary names and other files leaves them alone and writes its own", seeds, lambda r: r == 0, rc, o,
          extra=os.path.isfile(os.path.join(d, "basic.owsy")) and os.path.isfile(os.path.join(d, "bad", "expected_status.json")))
    rc, o = run(GEN, d)
    case("a second run over its own unchanged output works", rc == 0, o)
    seeds = seed(d, {"notes.txt": "n2"})
    edited = os.path.join(d, "basic.expected.jsonl")
    open(edited, "w").write("user")
    seeds[edited] = b"user"
    rc, o = run(GEN, d)
    check("an edited expected file is kept too", seeds, lambda r: r != 0, rc, o)
    rc, o = run(GEN, d, "--overwrite")
    case("--overwrite replaces the edited file on purpose and keeps notes.txt", rc == 0 and open(edited, "rb").read() != b"user" and open(os.path.join(d, "notes.txt")).read() == "n2", o)
    d = fresh()
    seeds = seed(d, {"bad": "i am a file called bad"})
    rc, o = run(GEN, d)
    check("a file called bad (the name of its subfolder) stops it without damage", seeds, lambda r: r != 0, rc, o)
    d = fresh()
    seeds = seed(d, {"basic.owsy": "a folder named like an output will be made below"})
    os.makedirs(os.path.join(d, "basic.csv"))
    rc, o = run(GEN, d)
    case("a folder with an output's name is refused and the other files stay", rc != 0 and open(os.path.join(d, "basic.owsy")).read().startswith("a folder"), o)


# ------------------------------------------------------------------------------------- install_isolated, check, probe, compare
def test_others(lib):
    # install_isolated: inputs are read only; a non-empty target is kept
    d = fresh()
    b = os.path.join(d, "build")
    rc, o = run(BUILD, os.path.join(TMP, "reader.c"), "--id", "owsy", "--ext", ".owsy", "--out", b, env=FAST)
    seeds = {os.path.join(b, n): open(os.path.join(b, n), "rb").read() for n in os.listdir(b)}
    seeds.update(seed(b, {"owsy.obj": "user obj", "owsy.owvplugin.json.tmp": "user"}))
    t = os.path.join(d, "target")
    tseeds = seed(t, {"plugins/other/readme.txt": "an older plugin dir", "keep.txt": "k"})
    rc, o = run(INSTALL, b, "--id", "owsy", "--target", t)
    check("install_isolated: a target that holds files is refused; the build folder and the target files stay", {**seeds, **tseeds}, lambda r: r != 0, rc, o)
    t2 = os.path.join(d, "target2")
    rc, o = run(INSTALL, b, "--id", "owsy", "--target", t2)
    check("install_isolated: a new target works and the build folder (with a user's temporary-name files) stays as it was", seeds, lambda r: r == 0, rc, o,
          extra=os.path.isfile(os.path.join(t2, "plugins", "owsy", "owsy.owvplugin.json")) and not [n for r_, _, fs in os.walk(t2) for n in fs if n.endswith(".tmp")])
    os.remove(os.path.join(b, [n for n in os.listdir(b) if n.endswith(("owsy.dll", "libowsy.so"))][0]))
    seeds = {p: v for p, v in seeds.items() if os.path.exists(p)}
    t3 = os.path.join(d, "target3")
    rc, o = run(INSTALL, b, "--id", "owsy", "--target", t3)
    check("install_isolated: the library missing from the build folder: fails and changes nothing there; no half installation is left behind", seeds, lambda r: r != 0, rc, o,
          extra=not [n for r_, _, fs in os.walk(t3) for n in fs] if os.path.isdir(t3) else True)
    # check.py: a missing OWV folder, bad option; the sample and manifest stay
    d = fresh()
    seeds = seed(d, {"keep.txt": "k"})
    good_sample(d)
    seeds[os.path.join(d, "in.owsy")] = open(os.path.join(d, "in.owsy"), "rb").read()
    man = os.path.join(d, "m.owvplugin.json")
    seeds.update(seed(d, {"m.owvplugin.json": fake_manifest()}))
    rc, o = run(CHECK, man, os.path.join(d, "in.owsy"), "--owv", os.path.join(d, "no-owv"))
    check("check.py without an OWV folder: exit 2, every file stays", seeds, lambda r: r == 2, rc, o)
    rc, o = run(CHECK, man, os.path.join(d, "in.owsy"), "--owv", d, "--timeout", "0")
    check("check.py with a bad timeout: exit 2, every file stays", seeds, lambda r: r == 2, rc, o)
    # probe.py and compare.py never write
    for tool, args, okrc in ((PROBE, [os.path.join(d, "in.owsy")], lambda r: r in (0, 1, 2)), (PROBE, [os.path.join(d, "keep.txt")], lambda r: r in (0, 1, 2)),
                             (PROBE, [os.path.join(d, "nothing")], lambda r: r != 0)):
        rc, o = run(tool, *args)
        check(f"probe.py {os.path.basename(args[0])}: every file stays", seeds, okrc, rc, o)
    exp = os.path.join(SAMPLE, "basic.expected.jsonl")
    shutil.copy(exp, os.path.join(d, "e.jsonl"))
    seeds[os.path.join(d, "e.jsonl")] = open(exp, "rb").read()
    shutil.copy(os.path.join(SAMPLE, "basic.csv"), os.path.join(d, "e.csv"))
    seeds[os.path.join(d, "e.csv")] = open(os.path.join(d, "e.csv"), "rb").read()
    rc, o = run(DUMP, lib, os.path.join(d, "in.owsy"), "--out", os.path.join(d, "a.jsonl"))
    seeds[os.path.join(d, "a.jsonl")] = open(os.path.join(d, "a.jsonl"), "rb").read()
    for args, okrc in (([os.path.join(d, "e.jsonl"), os.path.join(d, "a.jsonl")], lambda r: r == 0),
                       ([os.path.join(d, "e.csv"), os.path.join(d, "a.jsonl")], lambda r: r == 3),
                       ([os.path.join(d, "e.jsonl"), os.path.join(d, "keep.txt")], lambda r: r == 2),
                       (["--expect-error", "CORRUPT", os.path.join(d, "a.jsonl")], lambda r: r == 1),
                       ([os.path.join(d, "e.jsonl"), os.path.join(d, "e.jsonl")], lambda r: r == 2)):
        rc, o = run(COMPARE, *args)
        check(f"compare.py {' '.join(os.path.basename(x) for x in args)}: every file stays", seeds, okrc, rc, o)


# ---------------------------------------------------------------------------------------------- the shared helper itself
def test_helper():
    if not os.path.isfile(os.path.join(NR, "owfk_safeio.py")):  # a kit from before the helper existed (used to show what the tests catch)
        case("the shared write helper exists in the skill folder", False, "owfk_safeio.py is missing")
        return
    spec = importlib.util.spec_from_file_location("owfk_safeio", os.path.join(NR, "owfk_safeio.py"))
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    copies = [os.path.join(d, "owfk_safeio.py") for d in (NR, FA, RB, os.path.dirname(GEN))]
    case("the four copies of the shared write helper are identical", len({sha(c) for c in copies}) == 1, [sha(c)[:8] for c in copies])
    d = fresh()
    t = os.path.join(d, "out.txt")
    seeds = seed(d, {"out.txt": "mine", "out.txt.tmp": "t", ".out.txt.tmp": "t2"})
    try:
        S.write_atomic(t, "new")
        refused = False
    except S.Refused:
        refused = True
    case("helper: an existing file that is not ours is refused", refused and not kept(seeds))
    S.write_atomic(t, "new", ours=lambda p: True)
    case("helper: a file that is ours is replaced; the user's temporary-name files stay", open(t).read() == "new" and not kept(seeds, ("out.txt",)))
    try:
        with S.Staged(t, ours=lambda p: True, text=True) as st:
            st.file.write("half")
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    case("helper: an interrupted write leaves the old file and no temporary file", open(t).read() == "new" and sorted(os.listdir(d)) == sorted(["out.txt", "out.txt.tmp", ".out.txt.tmp"]), os.listdir(d))
    try:
        S.write_atomic(d, "x", overwrite=True)
        ok = False
    except S.Refused:
        ok = True
    case("helper: a folder is never replaced, not even with overwrite", ok and os.path.isdir(d))
    try:
        S.write_atomic(t, "x", protect=[t], overwrite=True)
        ok = False
    except S.Refused:
        ok = True
    case("helper: a protected input is never replaced, not even with overwrite", ok and open(t).read() == "new")
    try:
        S.write_atomic(os.path.join(d, "no-folder", "x"), "x")
        ok = False
    except S.Refused:
        ok = True
    case("helper: a folder that does not exist is refused (it is not created)", ok and not os.path.exists(os.path.join(d, "no-folder")))
    src = os.path.join(d, "src.bin")
    open(src, "wb").write(os.urandom(3 * (1 << 20) + 5))
    S.copy_atomic(src, os.path.join(d, "copy.bin"))
    case("helper: copy_atomic copies large files exactly", sha(src) == sha(os.path.join(d, "copy.bin")))


# ----------------------------------------------------------------------- r5: a non-zero exit never replaces or removes what was there
def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec.loader.exec_module(m)
    finally:
        sys.path.pop(0)
    return m


class FailOnce:
    """Make the k-th call of os.replace fail (OSError, or KeyboardInterrupt), once; the rollback calls that follow work normally."""

    def __init__(self, k, exc=None):
        self.k, self.n, self.exc, self.real = k, 0, exc, os.replace

    def __enter__(self):
        def flaky(a, b, *x, **y):
            self.n += 1
            if self.n == self.k:
                raise (self.exc or OSError(5, "injected failure", str(b)))
            return self.real(a, b, *x, **y)
        os.replace = flaky
        return self

    def __exit__(self, *e):
        os.replace = self.real
        return False


def tree(folder):
    """{relative path: bytes} of every file under folder."""
    out = {}
    for r, _, fs in os.walk(folder):
        for f in fs:
            p = os.path.join(r, f)
            out[os.path.relpath(p, folder)] = open(p, "rb").read()
    return out


def test_nonzero(lib):
    src = os.path.join(TMP, "reader.c")
    shutil.copy(TEMPLATE, src)
    bad_src = os.path.join(TMP, "broken.c")
    lib_name = "owsy.dll" if os.name == "nt" else "libowsy.so"
    ext = ["--id", "owsy", "--ext", ".owsy"]
    have_helper = os.path.isfile(os.path.join(NR, "owfk_safeio.py")) and "def publish_all" in open(os.path.join(NR, "owfk_safeio.py"), encoding="utf-8").read()
    # --- the helper: several files as one step
    if have_helper:
        S = load_module("owfk_safeio_r5", os.path.join(NR, "owfk_safeio.py"))
        for k, exc, label in [(1, None, "the first move"), (2, None, "the second move"), (3, None, "the third"), (4, None, "the fourth"), (5, None, "the fifth"),
                              (3, KeyboardInterrupt(), "an interrupt in the third")]:  # a.txt and c.txt take 2 moves each (old aside, new in), b.txt 1
            d = fresh()
            stage = os.path.join(d, "stage")
            os.makedirs(stage)
            old = {"a.txt": b"old a", "c.txt": b"old c"}  # b.txt does not exist yet
            for n, data in old.items():
                open(os.path.join(d, n), "wb").write(data)
            items = []
            for n in ("a.txt", "b.txt", "c.txt"):
                open(os.path.join(stage, n), "wb").write(b"new " + n.encode())
                items.append((os.path.join(stage, n), os.path.join(d, n), dict(overwrite=True)))
            try:
                with FailOnce(k, exc):
                    S.publish_all(items)
                ok = False
            except (S.Refused, KeyboardInterrupt):
                ok = True
            now = {n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d) if os.path.isfile(os.path.join(d, n))}
            case(f"r5 helper: publish_all failing at {label} puts every old file back and leaves no new one", ok and now == old and sorted(os.listdir(d)) == ["a.txt", "c.txt", "stage"], (ok, now, os.listdir(d)))
        d = fresh()
        os.makedirs(os.path.join(d, "stage"))
        for n in ("a.txt", "b.txt"):
            open(os.path.join(d, "stage", n), "wb").write(b"new")
            open(os.path.join(d, n), "wb").write(b"old")
        S.publish_all([(os.path.join(d, "stage", n), os.path.join(d, n), dict(overwrite=True)) for n in ("a.txt", "b.txt")])
        case("r5 helper: publish_all without a failure replaces all and leaves no backup", tree(d) == {"a.txt": b"new", "b.txt": b"new"}, tree(d))
    else:
        case("r5 helper: publish_all exists", False, "owfk_safeio.py is missing")
    # --- build.py: a compile failure after a good build keeps both files, and they still match each other
    d = fresh()
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    mp = os.path.join(d, "owsy.owvplugin.json")
    pair = tree(d)
    open(bad_src, "w").write('#include "owv_plugin.h"\nint broken( { \n')
    rc, o = run(BUILD, bad_src, *ext, "--out", d, "--version", "0.2.0", env=FAST)
    m = json.load(open(mp))
    here = os.name == "nt" and "windows" or "linux"
    rc2, o2 = run(DUMP, os.path.join(d, lib_name), os.path.join(SAMPLE, "basic.owsy"), "--out", os.path.join(fresh(), "x.jsonl"))
    case("r5 build.py: a compile failure after a good build keeps library and manifest byte-identical, and the pair still works together",
         rc != 0 and tree(d) == pair and m["library"][here] == lib_name and m["version"] == "0.1.0" and rc2 == 0, (rc, sorted(tree(d)), o[-200:], o2[-100:]))
    if os.name == "nt":
        hold = open(mp, "rb")  # another program has the manifest open: it cannot be moved
        try:
            rc, o = run(BUILD, src, *ext, "--out", d, "--version", "0.3.0", env=FAST)
        finally:
            hold.close()
        case("r5 build.py (Windows): the manifest cannot be replaced after the library could: both are put back, the pair is as before", rc != 0 and tree(d) == pair, (rc, sorted(tree(d)), o[-250:]))
        h = ctypes.CDLL(os.path.join(d, lib_name))
        rc, o = run(BUILD, src, *ext, "--out", d, "--version", "0.4.0", env=FAST)
        m2 = json.load(open(mp))
        case("r5 build.py (Windows): a library that another program has loaded is moved aside and replaced, the manifest follows (the pair is new and consistent), and the leftover work folder is reported",
             rc == 0 and m2["version"] == "0.4.0" and m2["library"]["windows"] == lib_name and "could not remove the work folder" in o, (rc, m2.get("version"), o[-300:]))
        del h
    # --- install_isolated: whatever fails part way, the target is as it was
    inst_path = os.path.join(NR, "install_isolated.py")
    b = fresh()
    rc, o = run(BUILD, src, *ext, "--out", os.path.join(b, "build"), env=FAST)
    bdir = os.path.join(b, "build")
    inst = load_module("inst_r5", inst_path)
    before_build = tree(bdir)
    for tag, make in (("new", lambda t: None), ("existing and empty", lambda t: os.makedirs(t))):
        t = os.path.join(b, "t-" + tag.replace(" ", "-") + "-copy")
        make(t)
        calls = [0]
        real_copy = inst.safeio.copy_atomic

        def second_fails(s_, d_, **kw):
            calls[0] += 1
            if calls[0] == 2:
                raise OSError(28, "injected: no space left", str(d_))
            return real_copy(s_, d_, **kw)
        inst.safeio.copy_atomic = second_fails
        try:
            try:
                inst.main([bdir, "--id", "owsy", "--target", t])
                code = None
            except SystemExit as e:
                code = e.code
        finally:
            inst.safeio.copy_atomic = real_copy
        left = (os.listdir(t) if os.path.isdir(t) else None)
        case(f"r5 install: the library copy fails after the manifest was copied (target {tag}): the target is as before",
             isinstance(code, str) and "cannot install" in code and left == ([] if tag != "new" else None) and tree(bdir) == before_build, (code, left))
        t = os.path.join(b, "t-" + tag.replace(" ", "-") + "-ctrlc")
        make(t)
        real_loaded = inst.loaded_library

        def interrupted(lib_):
            raise KeyboardInterrupt
        inst.loaded_library = interrupted
        try:
            try:
                inst.main([bdir, "--id", "owsy", "--target", t])
                got = "returned"
            except KeyboardInterrupt:
                got = "interrupted"
        finally:
            inst.loaded_library = real_loaded
        left = (os.listdir(t) if os.path.isdir(t) else None)
        case(f"r5 install: Ctrl-C during the verification (target {tag}): the target is as before", got == "interrupted" and left == ([] if tag != "new" else None), (got, left))
    # a library that cannot be shown to be the one loaded: exit 1 and the installation is removed again
    junk = fresh()
    shutil.copytree(bdir, os.path.join(junk, "build"))
    open(os.path.join(junk, "build", lib_name), "wb").write(b"this is not a library\n")
    mj = os.path.join(junk, "build", "owsy.owvplugin.json")
    hand = json.load(open(mj))  # a hand-written manifest (no hashes): the refusal then comes from the load check, not from the manifest's hash (r6 P1-8)
    for k in ("library_sha256", "written_by", "written_by_check", "written_for"):
        hand.pop(k, None)
    json.dump(hand, open(mj, "w"), indent=2)
    for tag, make in (("new", lambda t: None), ("existing and empty", lambda t: os.makedirs(t))):
        t = os.path.join(junk, "t-" + tag.replace(" ", "-"))
        make(t)
        rc, o = run(INSTALL, os.path.join(junk, "build"), "--id", "owsy", "--target", t)
        left = (os.listdir(t) if os.path.isdir(t) else None)
        case(f"r5 install: verification fails (exit {rc}): the installation is removed again, target {tag} is as before", rc == 1 and "NOT VERIFIED" in o and "removed again" in o and left == ([] if tag != "new" else None), (rc, left, o[-200:]))
    # --- gen_synth with --overwrite that fails part way
    gen = load_module("gen_r5", GEN)
    d = fresh()
    gen.main(d)
    for rel, data in list(tree(d).items()):  # the user changed every file
        open(os.path.join(d, rel), "wb").write(data + b"\nuser change")
    snap = tree(d)
    for k in (1, 2, 15, 41, 42):
        try:
            with FailOnce(k):
                gen.main(d, overwrite=True)
            code = None
        except SystemExit as e:
            code = e.code
        case(f"r5 gen_synth --overwrite failing at file move {k} of 42: every file is as it was, no temporary or backup file", isinstance(code, str) and tree(d) == snap, (code, sorted(set(tree(d)) ^ set(snap))))
    if os.name == "nt":
        hold = open(os.path.join(d, "bad", "tiny.owsy"), "rb")
        try:
            rc, o = run(GEN, d, "--overwrite")
        finally:
            hold.close()
        case("r5 gen_synth --overwrite (Windows): one file is held open by another program: the run fails and every file is as it was", rc != 0 and tree(d) == snap, (rc, sorted(set(tree(d)) ^ set(snap)), o[-200:]))
    gen.main(d, overwrite=True)
    case("r5 gen_synth: after the failures a normal --overwrite run still restores the generated files", tree(d) != snap and not [n for n in tree(d) if n.endswith((".tmp", ".old"))])
    # --- check.py reports a failing checker: nothing of yours changes
    owv = fresh()
    pkg = os.path.join(owv, "openwaveviewer", "native")
    os.makedirs(pkg)
    open(os.path.join(owv, "openwaveviewer", "__init__.py"), "w").close()
    open(os.path.join(pkg, "__init__.py"), "w").close()
    open(os.path.join(pkg, "check.py"), "w").write('import sys\nprint("PASS one")\nprint("FAIL two: broken")\nsys.exit(1)\n')
    d = fresh()
    seeds = seed(d, {"m.owvplugin.json": fake_manifest(), "keep.txt": "k"})
    smp = good_sample(d)
    seeds[smp] = open(smp, "rb").read()
    rc, o = run(CHECK, os.path.join(d, "m.owvplugin.json"), smp, "--owv", owv)
    check("r5 check.py: a checker that reports FAIL (exit 1) leaves manifest, sample and every file as they were", seeds, lambda r: r == 1, rc, o, extra="FAIL two" in o)
    open(os.path.join(pkg, "check.py"), "w").write('import sys\nsys.exit(2)\n')
    rc, o = run(CHECK, os.path.join(d, "m.owvplugin.json"), smp, "--owv", owv)
    check("r5 check.py: a checker that cannot run (exit 2) leaves every file as it was", seeds, lambda r: r == 2, rc, o)


# ------------------------------------------------------------------------- round D: cases that were not in the owner's list
def can_symlink(d):
    try:
        os.symlink(os.path.join(d, "a"), os.path.join(d, "b"))
        os.remove(os.path.join(d, "b"))
        return True
    except (OSError, NotImplementedError, AttributeError):
        return False


def test_round_d(lib):
    d = fresh()
    inp = good_sample(d)
    expected = os.path.join(d, "expected.jsonl")
    shutil.copy(os.path.join(SAMPLE, "basic.expected.jsonl"), expected)  # a hand-made file with the same line types as a dump
    seeds = {expected: open(expected, "rb").read(), inp: open(inp, "rb").read()}
    rc, o = run(DUMP, lib, inp, "--out", expected)
    check("D: --out onto your own hand-made expected.jsonl (the same line types as a dump) is refused", seeds, lambda r: r == 2, rc, o)
    own = os.path.join(d, "mine.jsonl")
    rc, o = run(DUMP, lib, inp, "--out", own)
    rc2, o2 = run(DUMP, lib, inp, "--out", own)
    case("D: the tool's own earlier dump is replaced without any flag", rc == 0 and rc2 == 0, o + o2)
    if os.name == "nt":
        for tgt in ("nul", "NUL", "con", os.path.join(d, "in.owsy:stream"), os.path.join(d, "expected.jsonl::$DATA"), os.path.join(d, "IN.OWSY"), os.path.join(d, "EXPECTED.JSONL")):
            before = set(os.listdir(d))
            rc, o = run(DUMP, lib, inp, "--out", tgt)
            check(f"D: --out {os.path.basename(tgt)} (device name, alternate stream or other letter case) is refused and nothing is created", seeds, lambda r: r == 2, rc, o,
                  extra=set(os.listdir(d)) == before, extra_detail=sorted(set(os.listdir(d)) ^ before))
    # a folder as --out, a path through a missing folder, a trailing slash
    before = set(os.listdir(d))
    for tgt in (d, d + os.sep, os.path.join(d, "no", "such", "x.jsonl")):
        rc, o = run(DUMP, lib, inp, "--out", tgt)
        check(f"D: --out {tgt[-12:]!r} (a folder or a missing folder) is refused and nothing is created", seeds, lambda r: r == 2, rc, o, extra=set(os.listdir(d)) == before)
    # symbolic links: the link is replaced, never what it points to
    if can_symlink(d):
        d2 = fresh()
        inp2 = good_sample(d2)
        mine = os.path.join(d2, "precious.txt")
        open(mine, "w").write("precious")
        link = os.path.join(d2, "actual.jsonl")
        os.symlink(mine, link)
        seeds2 = {mine: b"precious", inp2: open(inp2, "rb").read()}
        rc, o = run(DUMP, lib, inp2, "--out", link)
        check("D: --out that is a link to a foreign file is refused, the target of the link stays", seeds2, lambda r: r == 2, rc, o)
        rc, o = run(DUMP, lib, inp2, "--out", link, "--overwrite")
        case("D: with --overwrite the link itself is replaced; the file it pointed to stays", rc == 0 and open(mine).read() == "precious" and not os.path.islink(link), o)
        d3 = fresh()
        mine3 = os.path.join(fresh(), "precious.csv")
        open(mine3, "w").write("precious csv")
        os.symlink(mine3, os.path.join(d3, "basic.csv"))
        rc, o = run(GEN, d3)
        case("D: gen_synth.py leaves a link called basic.csv alone and writes nothing", rc != 0 and open(mine3).read() == "precious csv" and os.path.islink(os.path.join(d3, "basic.csv")) and not os.path.exists(os.path.join(d3, "basic.owsy")), o)
        rc, o = run(GEN, d3, "--overwrite")
        case("D: gen_synth.py --overwrite replaces the link, not the file behind it", rc == 0 and open(mine3).read() == "precious csv" and not os.path.islink(os.path.join(d3, "basic.csv")), o)
    else:
        print("SKIP D: symbolic-link cases (this account cannot create links; they run on Linux)")
    # a read-only folder: the failure is a message, the files stay
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0:
        d4 = fresh()
        seeds4 = seed(d4, {"notes.txt": "n"})
        os.chmod(d4, 0o500)
        try:
            rc, o = run(BUILD, os.path.join(TMP, "reader.c"), "--id", "owsy", "--ext", ".owsy", "--out", d4)
            rc2, o2 = run(DUMP, lib, os.path.join(d4, "..", os.path.basename(inp)) if False else inp, "--out", os.path.join(d4, "x.jsonl"))
        finally:
            os.chmod(d4, 0o700)
        check("D: build.py and dump.py into a read-only folder give a message, not a traceback, and change nothing", seeds4, lambda r: r != 0, rc, o + o2, extra=rc2 != 0 and sorted(os.listdir(d4)) == ["notes.txt"])
    # two runs at once into the same --out: each has its own temporary file; the result is one complete dump
    d5 = fresh()
    inp5 = good_sample(d5)
    out5 = os.path.join(d5, "actual.jsonl")
    ps = [subprocess.Popen([sys.executable, "-I", DUMP, lib, inp5, "--out", out5, "--chunk", "3"], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(4)]
    codes = [p.wait() for p in ps]
    for p in ps:
        p.communicate()
    rc, o = run(COMPARE, os.path.join(SAMPLE, "basic.expected.jsonl"), out5)
    case("D: four dumps started at once into one --out leave one complete, correct dump and no temporary file (a run that loses the race says so, exit 2)", set(codes) <= {0, 2} and 0 in codes and rc == 0 and "MATCH" in o
         and sorted(os.listdir(d5)) == ["actual.jsonl", "in.owsy"], (codes, os.listdir(d5), o[-200:]))


# ------------------------------------------------------------------------------------------------------------ Python 3.8
NEW_ATTRS = {  # attribute names that first appeared after Python 3.8: name -> (major, minor)
    "removeprefix": (3, 9), "removesuffix": (3, 9), "bit_count": (3, 10), "randbytes": (3, 9), "is_relative_to": (3, 9), "with_stem": (3, 9),
    "pairwise": (3, 10), "file_digest": (3, 11), "waitstatus_to_exitcode": (3, 9), "BooleanOptionalAction": (3, 9), "lcm": (3, 9),
    "cbrt": (3, 11), "exp2": (3, 11), "nextafter": (3, 9), "ulp": (3, 9), "unparse": (3, 9), "isjunction": (3, 12),
    "stdlib_module_names": (3, 10), "orig_argv": (3, 10),
}
OK_GUARDED = {"isjunction"}  # used through getattr(..., None) in install_isolated.py


def scan_py38(path):
    src = open(path, encoding="utf-8").read()
    try:
        tree = ast.parse(src, filename=path, feature_version=(3, 8))
    except SyntaxError as e:
        return [f"{os.path.basename(path)}:{e.lineno}: syntax newer than 3.8 ({e.msg})"]
    probs = []
    future = any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names) for n in ast.walk(tree))
    annotations = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotations += [a.annotation for a in n.args.args + n.args.kwonlyargs + n.args.posonlyargs if a.annotation] + ([n.returns] if n.returns else [])
        elif isinstance(n, ast.AnnAssign):
            annotations.append(n.annotation)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for dec in n.decorator_list:  # Python 3.8 allows only a dotted name, optionally called (PEP 614 came in 3.9)
                core = dec.func if isinstance(dec, ast.Call) else dec
                while isinstance(core, ast.Attribute):
                    core = core.value
                if not isinstance(core, ast.Name):
                    probs.append(f"{os.path.basename(path)}:{dec.lineno}: a decorator that is not a dotted name needs Python 3.9")
        if isinstance(n, ast.Attribute) and n.attr in NEW_ATTRS and n.attr not in OK_GUARDED and NEW_ATTRS[n.attr] > (3, 8):
            probs.append(f"{os.path.basename(path)}:{n.lineno}: .{n.attr} needs Python {NEW_ATTRS[n.attr]}")
        if isinstance(n, ast.Name) and n.id in ("aiter", "anext"):
            probs.append(f"{os.path.basename(path)}:{n.lineno}: {n.id} needs Python 3.10")
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for mod in ([a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]):
                if mod.split(".")[0] in ("zoneinfo", "graphlib", "tomllib"):
                    probs.append(f"{os.path.basename(path)}:{n.lineno}: module {mod} is newer than 3.8")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "zip" and any(k.arg == "strict" for k in n.keywords):
            probs.append(f"{os.path.basename(path)}:{n.lineno}: zip(strict=) needs Python 3.10")
        if isinstance(n, ast.Call) and any(k.arg in ("slots", "kw_only") for k in n.keywords) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "dataclass":
            probs.append(f"{os.path.basename(path)}:{n.lineno}: dataclass(slots/kw_only) needs Python 3.10")
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr) and any(isinstance(x, ast.Dict) or (isinstance(x, ast.Call) and getattr(x.func, "id", "") == "dict") for x in (n.left, n.right)):
            probs.append(f"{os.path.basename(path)}:{n.lineno}: dict | dict needs Python 3.9")
        if isinstance(n, ast.AugAssign) and isinstance(n.op, ast.BitOr) and isinstance(n.value, ast.Dict):
            probs.append(f"{os.path.basename(path)}:{n.lineno}: dict |= needs Python 3.9")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("cache",) and getattr(n.func.value, "id", "") == "functools":
            probs.append(f"{os.path.basename(path)}:{n.lineno}: functools.cache needs Python 3.9")
        if isinstance(n, ast.Name) and n.id == "cache":
            probs.append(f"{os.path.basename(path)}:{n.lineno}: functools.cache needs Python 3.9")
    if not future:
        for a in annotations:
            for n in ast.walk(a):
                if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in ("list", "dict", "set", "tuple", "frozenset", "type"):
                    probs.append(f"{os.path.basename(path)}:{n.lineno}: {n.value.id}[...] in an annotation is evaluated on 3.8 (use typing or a string)")
                if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr):
                    probs.append(f"{os.path.basename(path)}:{n.lineno}: X | Y in an annotation needs Python 3.10")
    # `with (a, b):` with parentheses around several items and `match` are caught by the parse above; a `with (` line is flagged for a human
    for no, ln in enumerate(src.splitlines(), 1):
        if ln.strip().startswith("with (") and ln.rstrip().endswith("):"):
            probs.append(f"{os.path.basename(path)}:{no}: parenthesised with-items need Python 3.9: {ln.strip()[:60]}")
    return probs


# -------------------------------------------------------------------- r5: only a file that is PROVEN to be the tool's own is replaced
def make_reader(tag, edits, sid="owsy"):
    """Build the example reader with source edits (a list of (old, new)); returns (library, out folder)."""
    src = open(TEMPLATE, encoding="utf-8", newline="").read()
    for a, b in edits:
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    d = fresh(tag)
    c = os.path.join(d, tag + ".c")
    open(c, "w", encoding="utf-8", newline="\n").write(src)
    rc, o = run(BUILD, c, "--id", sid, "--ext", ".owsy", "--out", os.path.join(d, "out"), env=FAST)
    lib = glob.glob(os.path.join(d, "out", "*" + sid + ".dll")) + glob.glob(os.path.join(d, "out", "lib" + sid + ".so"))
    return (lib[0] if rc == 0 and lib else None), d, o


def lib_version(path):
    """The version a library reports (read in a child process, so the file is not left loaded)."""
    code = ("import ctypes,sys\nclass I(ctypes.Structure): _fields_=[('s',ctypes.c_uint32),('a',ctypes.c_uint32*3),('id',ctypes.c_char*64),"
            "('n',ctypes.c_char*64),('v',ctypes.c_char*32),('l',ctypes.c_char*64),('e',ctypes.c_char*128)]\n"
            "i=I(); i.s=ctypes.sizeof(I); ctypes.CDLL(sys.argv[1]).owv_get_info(ctypes.byref(i)); print(i.v.decode())\n")
    r = subprocess.run([sys.executable, "-I", "-c", code, path], capture_output=True, text=True)
    return r.stdout.strip()


def test_rule_a(lib):
    """A tool replaces an existing file without --overwrite only when it can prove the file is byte for byte what it wrote."""
    d = fresh()
    inp = good_sample(d)
    out = os.path.join(d, "actual.jsonl")
    rc, o = run(DUMP, lib, inp, "--out", out)
    good = open(out, "rb").read()
    first = good.split(b"\n", 1)[0]
    case("A setup: the dump's first line carries a sha256 of the whole file", rc == 0 and b'"written_by_check":"' in first and b'"written_by_check":"' + b"0" * 64 not in first, (rc, first[:200]))
    rc, o = run(DUMP, lib, inp, "--out", out)
    case("A: its own unedited dump is replaced without --overwrite, and the new one is stamped too", rc == 0 and open(out, "rb").read() == good, o)
    cp = os.path.join(d, "copy.jsonl")
    shutil.copy(out, cp)
    rc, o = run(DUMP, lib, inp, "--out", cp)
    case("A (r6 P1-5): a plain byte for byte copy of a dump is NOT the tool's own: it is a file of the user, refused and kept", rc == 2 and open(cp, "rb").read() == good.replace(b"actual.jsonl", b"actual.jsonl") and "cannot prove" in o, o)

    def refused(name, content, extra=()):
        p = os.path.join(fresh(), "x.jsonl")
        open(p, "wb").write(content)
        before = os.listdir(os.path.dirname(p))
        rc, o = run(DUMP, lib, inp, "--out", p, *extra)
        case(name, rc == 2 and open(p, "rb").read() == content and "cannot prove" in o and not leftovers(os.path.dirname(p), before), f"rc={rc} {o[-200:]}")
        return p, content

    refused("P0-1 a file whose FIRST LINE IS EMPTY is the user's, not an earlier dump", b"\nmy notes: do not lose\n")
    refused("P0-1 a file that is only a newline is not empty", b"\n")
    refused("P0-2 an edited copy of a dump (one letter changed) is refused", good.replace(b'"unit":"V"', b'"unit":"v"', 1))
    refused("A own: a dump with one byte appended is refused", good + b"\n")
    refused("A own: a dump cut in half is refused", good[:len(good) // 2])
    refused("A own: a user file that starts with a copy of a real dump's first line is refused", first + b"\nmy own lines\n")
    refused("A own: a dump whose stamp was set back to 64 zeros is refused", good.replace(first, first.split(b'"written_by_check":"')[0] + b'"written_by_check":"' + b"0" * 64 + b'"}', 1))
    refused("A own: a dump of an older kit version (written_by only, no check) is refused", b'{"type":"file","axis":{"name":"time","unit":"s"},"signals":0,"written_by":"OpenWaveFormatKit dump.py"}\n')
    refused("A own: an old error record with the mark but no check is refused", b'{"type":"error","code":"CORRUPT","message":"x","written_by":"OpenWaveFormatKit dump.py"}\n')
    refused("A own: a first line that holds the stamp key twice is refused", first + b"," + first.split(b",", 1)[1] + b"\n")
    p, content = refused("P0-2 an edited dump is refused (setup of the --overwrite case)", good.replace(b'"unit":"V"', b'"unit":"v"', 1))
    rc, o = run(DUMP, lib, inp, "--out", p, "--overwrite")
    now = open(p, "rb").read()
    case("P0-2 --overwrite replaces it on purpose (and the new dump is stamped for its own place)", rc == 0 and now != content and b'"type":"signal"' in now and b"x.jsonl" in now.split(b"\n", 1)[0], o)
    # a link, a read-only file, the mode of the old file
    link = os.path.join(d, "link.jsonl")
    try:
        os.symlink(out, link)
        linked = True
    except (OSError, NotImplementedError, AttributeError):
        linked = False
    if linked:
        rc, o = run(DUMP, lib, inp, "--no-data", "--out", link)
        case("P2-20 --out on a link is refused, the link and the file it points to stay", rc == 2 and os.path.islink(link) and open(out, "rb").read() == good and "link" in o, o)
    else:
        print("NOTE no symbolic links here: the link case is not run")
    ro = os.path.join(d, "ro.jsonl")
    run(DUMP, lib, inp, "--out", ro)
    good_ro = open(ro, "rb").read()
    os.chmod(ro, 0o444)
    writable = os.access(ro, os.W_OK)  # root ignores the bit
    rc, o = run(DUMP, lib, inp, "--out", ro)
    case("P2-19 a dump the user made read-only is not replaced", writable or (rc == 2 and open(ro, "rb").read() == good_ro and "read-only" in o), o)
    os.chmod(ro, 0o666)
    if os.name != "nt":
        pr = os.path.join(d, "private.jsonl")
        run(DUMP, lib, inp, "--out", pr)
        os.chmod(pr, 0o600)
        rc, o = run(DUMP, lib, inp, "--out", pr)
        case("P2-19 a private (0600) dump stays private after it was replaced", rc == 0 and (os.stat(pr).st_mode & 0o777) == 0o600, oct(os.stat(pr).st_mode))
    # P2-21 / P2-22: a reader that crashes, a reader that says it returned more than it was asked for
    sig = "OWV_API int owv_read(uint64_t handle, uint32_t index, uint64_t start, uint64_t count, double *x, double *y, uint64_t *returned) {\n"
    crash, cd, o = make_reader("crash", [(sig, sig + "    *(volatile int *)0 = 0;\n")], "crash")
    if crash:
        out2 = os.path.join(d, "crashed.jsonl")
        before = os.listdir(d)
        rc, o = run(DUMP, crash, inp, "--out", out2)
        case("P2-21 a reader that crashes leaves no temporary file, no output, and the message says what happened", rc == 4 and "ended abnormally" in o and not os.path.exists(out2) and not leftovers(d, before), (rc, os.listdir(d), o[-200:]))
        rc, o = run(DUMP, crash, inp, "--out", out)
        case("P2-21 the same onto an existing good dump leaves it byte-identical", rc == 4 and open(out, "rb").read() == good and "unchanged" in o, o)
    else:
        case("P2-21 the crashing reader was built", False, o[-300:])
    over, od, o = make_reader("over", [("    *returned = m;", "    *returned = m + 7;")], "over")
    if over:
        out3 = os.path.join(d, "over.jsonl")
        rc, o = run(DUMP, over, inp, "--out", out3)
        case("P2-22 a reader that reports more samples than it was asked for is an error, nothing is written", rc == 4 and not os.path.exists(out3) and "were asked for" in o, (rc, o[-300:]))
    else:
        case("P2-22 the over-reporting reader was built", False, o[-300:])


def test_rule_a_build(lib):
    src = TEMPLATE
    ext = ["--id", "owsy", "--ext", ".owsy"]
    lib_name = "owsy.dll" if os.name == "nt" else "libowsy.so"
    other_name = "libowsy.so" if os.name == "nt" else "owsy.dll"
    base = fresh()
    o1 = os.path.join(base, "b")
    rc, o = run(BUILD, src, *ext, "--out", o1, env=FAST)
    case("A build setup: a first build writes a library and a manifest with the library's sha256", rc == 0 and '"library_sha256"' in open(os.path.join(o1, "owsy.owvplugin.json")).read(), o[-300:])
    pair = tree(o1)

    def refused_build(name, seed_files, extra=(), keep=True, want=("cannot prove",)):
        d = fresh()
        seeds = seed(d, seed_files)
        rc, o = run(BUILD, src, *ext, "--out", d, *extra, env=FAST)
        left = [n for n in os.listdir(d) if n.startswith(".owfk-build-")]
        case(name, rc != 0 and not kept(seeds) and not left and all(w in o for w in want), f"rc={rc} {kept(seeds)} {left} {o[-300:]}")
        return d

    other, od, o = make_reader("other", [], "other")  # a reader of another project: exports owv_get_info like every OWV plugin
    if other:
        blob = open(other, "rb").read()
        refused_build("P0-3 a reader library of ANOTHER project (it exports owv_get_info) with no manifest is not replaced", {lib_name: blob})
        refused_build("A own: the same with a manifest the user wrote by hand (no check) is refused too", {lib_name: blob, "owsy.owvplugin.json": json.dumps({"id": "owsy", "library": {"windows": "owsy.dll", "linux": "libowsy.so"}})})
        d = fresh()
        for n, b in pair.items():
            open(os.path.join(d, n), "wb").write(b)
        open(os.path.join(d, lib_name), "wb").write(blob)  # a valid manifest of OURS, next to a library that is not the one it names
        seeds = {os.path.join(d, n): open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}
        rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
        case("A own: a valid manifest copied next to another library: the library's sha256 does not match, the build is refused", rc != 0 and not kept(seeds) and "cannot prove" in o, (rc, kept(seeds), o[-200:]))
    else:
        case("the second reader was built", False, od)
    # the library was edited after the build (a byte appended) while the manifest is intact
    d = fresh()
    for n, b in pair.items():
        open(os.path.join(d, n), "wb").write(b)
    open(os.path.join(d, lib_name), "ab").write(b"\0")
    seeds = {os.path.join(d, n): open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    case("A own: a library with one byte appended after the build is not the one the manifest names: refused, both files kept", rc != 0 and not kept(seeds), (rc, kept(seeds), o[-200:]))
    rc, o = run(BUILD, src, *ext, "--out", d, "--overwrite", env=FAST)
    case("A own: --overwrite replaces it on purpose, and the pair is consistent again", rc == 0 and lib_version(os.path.join(d, lib_name)) == "0.1.0", o[-300:])
    # an edited manifest
    d = fresh()
    for n, b in pair.items():
        open(os.path.join(d, n), "wb").write(b)
    mp = os.path.join(d, "owsy.owvplugin.json")
    open(mp, "w").write(open(mp).read().replace('"version": "0.1.0"', '"version": "0.1.1"'))
    seeds = {os.path.join(d, n): open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    case("A own: a manifest edited by hand is refused, and the library next to it is left alone", rc != 0 and not kept(seeds), (rc, kept(seeds), o[-200:]))
    # a read-only manifest (P1-8): the library must not be replaced first
    d = fresh()
    for n, b in pair.items():
        open(os.path.join(d, n), "wb").write(b)
    os.chmod(os.path.join(d, "owsy.owvplugin.json"), 0o444)
    seeds = {os.path.join(d, n): open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}
    if os.access(os.path.join(d, "owsy.owvplugin.json"), os.W_OK):
        print("NOTE the read-only manifest case is not run (the permission bit is ignored for this user)")
    else:
        rc, o = run(BUILD, src, *ext, "--version", "0.2.0", "--out", d, env=FAST)
        case("P1-8 a read-only manifest: the build is refused and the library is NOT replaced first (both as they were)", rc != 0 and not kept(seeds) and lib_version(os.path.join(d, lib_name)) == "0.1.0", (rc, kept(seeds), o[-300:]))
    os.chmod(os.path.join(d, "owsy.owvplugin.json"), 0o666)
    # a folder with the library's name, a junk file of the other system, another id in the same folder
    d = fresh()
    os.makedirs(os.path.join(d, lib_name))
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    case("A own: a folder called like the library is refused", rc != 0 and os.path.isdir(os.path.join(d, lib_name)) and "folder" in o, o[-200:])
    d = fresh()
    open(os.path.join(d, other_name), "wb").write(b"MZ not a library")
    rc, o = run(BUILD, src, *ext, "--version", "9.9.9", "--out", d, env=FAST)
    m = json.load(open(os.path.join(d, "owsy.owvplugin.json"))) if rc == 0 else {}
    case("P2-23 a file of the other system's library name is not listed under the new version, and the message says so", rc == 0 and list(m.get("library", {})) == ["windows" if os.name == "nt" else "linux"] and "not listed" in o, (rc, m.get("library"), o[-300:]))
    d = fresh()
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    first = tree(d)
    rc2, o2 = run(BUILD, src, "--id", "demo", "--ext", ".demo", "--out", d, env=FAST)
    now = tree(d)
    case("A own: a build of another id into the same folder leaves the files of the first id byte-identical", rc == 0 and rc2 == 0 and all(now.get(k) == v for k, v in first.items()), (rc, rc2, o2[-200:]))
    # a lock left behind by a killed build
    d = fresh()
    rc, o = run(BUILD, src, *ext, "--out", d, env=FAST)
    seeds = {os.path.join(d, n): open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}
    open(os.path.join(d, ".owfk-build.lock"), "w").write("123")
    rc, o = run(BUILD, src, *ext, "--version", "0.3.0", "--out", d, env=dict(FAST or os.environ, OWFK_LOCK_WAIT="1"))
    case("A own: a lock file left by a killed build stops the next one with a message that names it; nothing is replaced", rc != 0 and "lock file" in o and not kept(seeds) and not [n for n in os.listdir(d) if n.startswith(".owfk-build-")], (rc, kept(seeds), o[-300:]))
    # P1-9: two builds of one id at the same time must leave a library and a manifest of ONE build
    bad = []
    for k in range(6):
        d = fresh()
        ps = [subprocess.Popen([sys.executable, "-I", BUILD, src, *ext, "--version", v, "--out", d], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=FAST) for v in ("1.1.1", "2.2.2")]
        codes = [p.wait() for p in ps]
        mp = os.path.join(d, "owsy.owvplugin.json")
        if not os.path.exists(mp) or not os.path.exists(os.path.join(d, lib_name)):
            bad.append((k, codes, "files missing"))
            continue
        if json.load(open(mp))["version"] != lib_version(os.path.join(d, lib_name)):
            bad.append((k, codes, "manifest and library disagree"))
    case("P1-9 two builds of one id started together leave a library and a manifest of one build (6 rounds)", not bad, bad)


def test_rule_a_misc():
    # P1-18: a name the console code page cannot show (piped output) must not stop a tool
    base = fresh()
    odd = os.path.join(base, "caf\u00e9-\u0e01")
    os.makedirs(odd)
    env = dict(os.environ, PYTHONIOENCODING="ascii")
    env.pop("PYTHONUTF8", None)

    def run_plain(*cmd):
        r = subprocess.run([sys.executable, *map(str, cmd)], capture_output=True, text=True, encoding="ascii", errors="replace", env=env, timeout=300)
        return r.returncode, r.stdout + r.stderr
    b = os.path.join(odd, "b")
    if FAST:
        env.update(FAST)
    rc, o = run_plain(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b)
    case("P1-18 build.py in a folder with characters outside the output code page, output piped: it finishes", rc == 0 and "UnicodeEncodeError" not in o, o[-300:])
    rc, o = run_plain(INSTALL, b, "--id", "owsy", "--target", os.path.join(odd, "t"))
    case("P1-18 install_isolated.py: the same, and it verifies the library after copying", rc == 0 and "UnicodeEncodeError" not in o and "verified" in o, o[-300:])
    f = os.path.join(odd, "in.owsy")
    shutil.copy(os.path.join(SAMPLE, "basic.owsy"), f)
    rc, o = run_plain(PROBE, f)
    case("P1-18 probe.py: the same", rc == 0 and "UnicodeEncodeError" not in o, o[-300:])
    rc, o = run_plain(COMPARE, os.path.join(SAMPLE, "basic.csv"), os.path.join(SAMPLE, "basic.expected.jsonl"))
    case("P1-18 compare.py: the same (its CSV has non-ASCII names)", rc == 3 and "UnicodeEncodeError" not in o, o[-300:])
    # P2-31: running the tools must not create __pycache__ in the kit
    if not os.environ.get("OWFK_KIT"):
        copy = os.path.join(fresh(), "kit")
        shutil.copytree(KIT, copy, ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc"))
        env2 = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        scripts = [os.path.join(copy, "skills", s, "scripts", n) for s, n in (("owv-native-reader", "build.py"), ("owv-native-reader", "dump.py"), ("owv-native-reader", "install_isolated.py"),
                   ("owv-native-reader", "check.py"), ("waveform-format-analysis", "probe.py"), ("waveform-reader-builder", "compare.py"))] + [os.path.join(copy, "examples", "synth", "gen_synth.py")]
        for s in scripts:
            subprocess.run([sys.executable, "-I", s, "--help"], capture_output=True, env=env2, timeout=60, cwd=fresh())
        made = [os.path.join(r, n) for r, ds, _ in os.walk(copy) for n in ds if n == "__pycache__"]
        case("P2-31 running every tool (--help) creates no __pycache__ inside the kit", not made, made)


# ----------------------------------------------------------------------------------------------------------------- r6
def lib_ext():
    return "owsy.dll" if os.name == "nt" else "libowsy.so"


def tree_files(top):
    out = {}
    for r, ds, fs in os.walk(top):
        for n in fs:
            out[os.path.relpath(os.path.join(r, n), top)] = open(os.path.join(r, n), "rb").read()
    return out


def writable(path):
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


def test_r6_dump(lib):
    bad = os.path.join(SAMPLE, "bad")
    empty = os.path.join(SAMPLE, "empty.owsy")
    # P1-4: "an error record was written" (3) and "nothing was written, the older file is kept" (4) are different exit codes
    d = fresh()
    out = os.path.join(d, "err.jsonl")
    rc1, o1 = run(DUMP, lib, os.path.join(bad, "bad_magic.owsy"), "--out", out)
    rec = open(out, "rb").read()
    rc2, o2 = run(DUMP, lib, os.path.join(bad, "truncated_data.owsy"), "--out", out)
    case("r6 P1-4: a refusal written to a new --out exits 3, the next refusal that finds the file and writes nothing exits 4 (not the same code)",
         rc1 == 3 and rc2 == 4 and open(out, "rb").read() == rec and "NOT replaced" in o2 and "nothing was written" in o2, (rc1, rc2, o2[-300:]))
    rc3, o3 = run(DUMP, lib, os.path.join(bad, "truncated_data.owsy"), "--out", out, "--overwrite")
    case("r7 P1-4 (was r6): with --overwrite the refusal does not replace the record either: exit 4, unchanged", rc3 == 4 and open(out, "rb").read() == rec and "NOT replaced" in o3, o3)
    # P1-5: a plain copy or a rename of a dump is a file of the user, not the tool's output
    d = fresh()
    inp = good_sample(d)
    a = os.path.join(d, "actual.jsonl")
    rc, o = run(DUMP, lib, inp, "--out", a)
    gold = os.path.join(d, "golden_basic.jsonl")
    shutil.copy(a, gold)
    ref = open(gold, "rb").read()
    rc, o = run(DUMP, lib, empty, "--out", gold)
    case("r6 P1-5: dumping onto an unedited COPY of a dump is refused, the copy is kept", rc == 2 and open(gold, "rb").read() == ref and "cannot prove" in o, (rc, o[-300:]))
    moved = os.path.join(d, "moved.jsonl")
    os.replace(a, moved)
    rc, o = run(DUMP, lib, empty, "--out", moved)
    case("r6 P1-5: a renamed dump is refused too (the stamp names the place it was written for)", rc == 2 and open(moved, "rb").read() == ref, (rc, o[-300:]))
    sub = os.path.join(d, "sub")
    os.mkdir(sub)
    shutil.copy(moved, os.path.join(sub, "moved.jsonl"))
    rc, o = run(DUMP, lib, empty, "--out", os.path.join(sub, "moved.jsonl"))
    case("r6 P1-5: a copy in another folder under the same name is refused", rc == 2 and open(os.path.join(sub, "moved.jsonl"), "rb").read() == ref, (rc, o[-300:]))
    first = ref.split(b"\n", 1)[0]
    case("r6 P1-5: the first line of a dump names the tool, the place and the hash (written_by, written_for, written_by_check)",
         b'"written_by"' in first and b'"written_for"' in first and b'"written_by_check"' in first and b"actual.jsonl" in first, first[:300])
    b2 = os.path.join(d, "again.jsonl")
    rc, o = run(DUMP, lib, inp, "--out", b2)
    rc2, o2 = run(DUMP, lib, empty, "--out", "./sub/../again.jsonl", cwd=d)
    rc3, o3 = run(DUMP, lib, inp, "--out", b2)
    case("r6 P1-5: the tool's own dump is still replaced by the next run, whatever way the path is spelt (relative, ./sub/..)", rc == 0 and rc2 == 0 and rc3 == 0, (rc, rc2, rc3, o2[-200:]))
    # P1-3: two runs on one --out: the one that exits 3/4 never undoes the good dump of the other
    d = fresh()
    inp = good_sample(d)
    cut = os.path.join(d, "cut.owsy")
    open(cut, "wb").write(open(inp, "rb").read()[:3651])
    out = os.path.join(d, "r.jsonl")
    env = dict(os.environ, OWFK_OPEN_MS="9000")
    slow = subprocess.Popen([sys.executable, "-I", DUMP, lib, cut, "--out", out], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    time.sleep(2.5)
    rc, o = run(DUMP, lib, inp, "--out", out)
    mid = open(out, "rb").read() if os.path.exists(out) else b""
    so, se = slow.communicate(timeout=300)
    now = open(out, "rb").read()
    case("r6 P1-3: a refusal that ends AFTER a good dump to the same --out was published does not replace it (exit 4, 'NOT replaced')",
         rc == 0 and slow.returncode == 4 and now == mid and len(mid) > 5000 and "NOT replaced" in se, (rc, slow.returncode, len(mid), len(now), se[-300:]))
    case("r6 P1-3: no lock file or temporary file is left behind", not [n for n in os.listdir(d) if n.endswith(".tmp") or n.endswith(".lock")], os.listdir(d))
    # the other order: the good run is slow, the refusal publishes first (new file), then the good dump replaces the record
    d = fresh()
    inp = good_sample(d)
    cut = os.path.join(d, "cut.owsy")
    open(cut, "wb").write(open(inp, "rb").read()[:3651])
    out = os.path.join(d, "r.jsonl")
    slow = subprocess.Popen([sys.executable, "-I", DUMP, lib, inp, "--out", out], env=dict(os.environ, OWFK_SLOW_MS="300"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    time.sleep(1.5)
    rc, o = run(DUMP, lib, cut, "--out", out)
    so, se = slow.communicate(timeout=300)
    case("r6 P1-3: the other order (the good run is slow): the record that the quick run wrote is replaced by the good dump at the end", rc in (3, 4) and slow.returncode == 0 and b'"type":"signal"' in open(out, "rb").read(), (rc, slow.returncode, se[-200:]))


def test_r6_readonly(lib):
    # P2-10: a read-only file replaced on purpose, or refused, leaves nothing behind and keeps its read-only flag
    d = fresh()
    ro = os.path.join(d, "ro.jsonl")
    inp = good_sample(d)
    rc, o = run(DUMP, lib, inp, "--out", ro)
    os.chmod(ro, stat.S_IREAD)
    rc, o = run(DUMP, lib, os.path.join(SAMPLE, "empty.owsy"), "--out", ro)
    case("r6 P2-10: a read-only dump is refused without --overwrite and nothing is left behind", rc == 2 and not [n for n in os.listdir(d) if n.endswith(".tmp")], (rc, os.listdir(d)))
    rc, o = run(DUMP, lib, os.path.join(SAMPLE, "empty.owsy"), "--out", ro, "--overwrite")
    left = [n for n in os.listdir(d) if n.endswith(".tmp") or ".old" in n]
    case("r6 P2-10: --overwrite replaces a read-only dump, leaves no temporary file, and the new file is read-only again",
         rc == 0 and not left and b'"signals":2' in open(ro, "rb").read() and not os.stat(ro).st_mode & stat.S_IWRITE, (rc, left, o[-200:]))
    writable(ro)
    # gen_synth --overwrite onto a read-only edited file
    g = os.path.join(fresh(), "g")
    run(GEN, g)
    csv = os.path.join(g, "basic.csv")
    good = open(csv, "rb").read()
    open(csv, "ab").write(b"my edit\n")
    os.chmod(csv, stat.S_IREAD)
    rc, o = run(GEN, g, "--overwrite")
    left = [os.path.join(r, n) for r, _, fs in os.walk(g) for n in fs if n.endswith(".tmp") or ".old" in n]
    case("r6 P2-10: gen_synth --overwrite replaces a read-only edited file and leaves no .tmp/.old", rc == 0 and open(csv, "rb").read() == good and not left, (rc, left, o[-200:]))
    writable(csv)
    for r, _, fs in os.walk(g):
        for n in fs:
            writable(os.path.join(r, n))
    # build.py --overwrite onto a read-only manifest
    b = os.path.join(fresh(), "b")
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b, env=FAST)
    mp = os.path.join(b, "owsy.owvplugin.json")
    os.chmod(mp, stat.S_IREAD)
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b, "--overwrite", env=FAST)
    case("r6 P2-10: build.py --overwrite replaces a read-only manifest; no work folder is left and no 'program still has a file open' message",
         rc == 0 and "could not remove" not in o and not [n for n in os.listdir(b) if n.startswith(".owfk-build")], (rc, os.listdir(b), o[-300:]))
    writable(mp)


def test_r6_build_install():
    # P2-11: the manifest proof is over the BYTES: a rewrite with other layout is an edit
    b = os.path.join(fresh(), "b")
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b, env=FAST)
    case("r6 setup: a build of the template works", rc == 0, o[-300:])
    mp = os.path.join(b, "owsy.owvplugin.json")
    first = open(mp, "rb").read().split(b"\n", 1)[0]
    case("r7 P1-5 (was r6 P2-11): the first line of the manifest carries the stamp and the tool, and no place", b'"written_by_check":"' in first and b'"written_by":"OpenWaveFormatKit build.py"' in first and b'"written_for"' not in first, first[:200])
    b5 = os.path.join(fresh(), "b5")
    shutil.copytree(b, b5)
    mp5 = os.path.join(b5, "owsy.owvplugin.json")
    # a copy of the whole pair into another folder proves nothing there
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b5, env=FAST)
    m5n = json.load(open(mp5)) if rc == 0 else {}
    case("r7 P1-5 (was r6): the library and manifest COPIED to another folder are still the tool's files (the proof is the content): the build there works", rc == 0 and m5n.get("library_sha256") and "cannot prove" not in o, o[-300:])
    m = json.load(open(mp))
    before = open(mp, "rb").read()
    shutil.rmtree(b5)
    shutil.copytree(b, b5)
    # the same JSON values, another layout (indent, key order, blank lines)
    m5 = dict(reversed(list(m.items())))
    open(mp, "w").write(json.dumps(m5, indent=8) + "\n\n\n")
    edited = open(mp, "rb").read()
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b, env=FAST)
    case("r6 P2-11: a manifest rewritten with another indent and key order (same values) is an edit: refused, kept", rc != 0 and open(mp, "rb").read() == edited, o[-300:])
    open(mp, "wb").write(before)
    # P1-8: install_isolated says 'verified' only for what it compared
    t = os.path.join(fresh(), "t")
    rc, o = run(INSTALL, b, "--id", "owsy", "--target", t)
    case("r6 P1-8: a normal install says the library equals the build folder's AND the manifest's SHA-256", rc == 0 and "SHA-256 its manifest records" in o, o[-400:])
    b6 = os.path.join(fresh(), "b6")
    shutil.copytree(b, b6)
    with open(os.path.join(b6, lib_ext()), "ab") as f:
        f.write(b"x")
    t6 = os.path.join(fresh(), "t6")
    rc, o = run(INSTALL, b6, "--id", "owsy", "--target", t6)
    case("r6 P1-8: a library that differs from the SHA-256 in the manifest is NOT VERIFIED, exit 1, nothing installed",
         rc == 1 and "NOT VERIFIED" in o and "manifest SHA-256" in o and not os.path.exists(t6), (rc, o[-400:]))
    b7 = os.path.join(fresh(), "b7")
    shutil.copytree(b, b7)
    m7 = json.load(open(os.path.join(b7, "owsy.owvplugin.json")))
    for k in ("library_sha256", "written_by", "written_by_check", "written_for"):
        m7.pop(k, None)
    json.dump(m7, open(os.path.join(b7, "owsy.owvplugin.json"), "w"), indent=2)
    t7 = os.path.join(fresh(), "t7")
    rc, o = run(INSTALL, b7, "--id", "owsy", "--target", t7)
    case("r6 P1-8: a hand-written manifest without a hash: installs, and the message says that nothing more than the build folder was compared",
         rc == 0 and "manifest records no SHA-256" in o and "equal to the library in the build folder" in o and "its manifest records)" not in o, o[-400:])


def test_r6_args(lib):
    # P1-9: real argument parsing in every tool; a name that starts with a dash is refused; nothing is created by --help
    d = fresh()
    scripts = [BUILD, DUMP, CHECK, INSTALL, PROBE, COMPARE, GEN]
    for s in scripts:
        rc, o = run(s, "--help", cwd=d)
        case(f"r6 P1-9: {os.path.basename(s)} --help prints help, exits 0 and creates nothing", rc == 0 and "usage" in o.lower() or rc == 0 and len(o) > 200, (rc, o[-200:]))
    case("r6 P1-9: the folder the --help runs started in is still empty", not os.listdir(d), os.listdir(d))
    for args, label in (([GEN, "--", "--help"], "gen_synth.py -- --help"), ([GEN, "-x"], "gen_synth.py -x"), ([GEN, "--", "-x"], "gen_synth.py -- -x")):
        d = fresh()
        rc, o = run(*args, cwd=d)
        case(f"r6 P1-9: {label} makes no folder (exit 2)", rc == 2 and not os.listdir(d), (rc, os.listdir(d), o[-200:]))
    d = fresh()
    inp = good_sample(d)
    rc, o = run(DUMP, lib, inp, "--out=--help", cwd=d)
    case("r6 P1-9: dump.py --out=--help is refused (a name that starts with a dash), nothing is created", rc == 2 and "dash" in o and not os.path.exists(os.path.join(d, "--help")), (rc, o[-200:]))
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out=--help", cwd=d, env=FAST)
    case("r6 P1-9: build.py --out=--help is refused", rc != 0 and "dash" in o and not os.path.exists(os.path.join(d, "--help")), (rc, o[-200:]))
    rc, o = run(INSTALL, d, "--id", "owsy", "--target=--help", cwd=d)
    case("r6 P1-9: install_isolated.py --target=--help is refused", rc != 0 and "dash" in o and not os.path.exists(os.path.join(d, "--help")), (rc, o[-200:]))
    # the published tree: only the documented layout
    allowed_top = {"LICENSE", "NOTICE", "README.md", "docs", "examples", "skills", "tests", ".gitignore", ".gitattributes", "PROVENANCE.md", "RELEASE_CHECKLIST.md", ".git"}
    top = set(os.listdir(KIT))
    case("r6 P1-9: the kit folder holds only the documented top-level names", top <= allowed_top, sorted(top - allowed_top))
    odd = []
    for r, ds, fs in os.walk(KIT):
        ds[:] = [x for x in ds if x not in (".git", "__pycache__")]  # the tests import the tools and may leave a git-ignored __pycache__; test P2-31 checks that running the tools does not
        for n in ds + fs:
            rel = os.path.relpath(os.path.join(r, n), KIT)
            if n.startswith("-") or n.endswith((".tmp", ".lock")):
                odd.append(rel)
    case("r6 P1-9: no file or folder whose name starts with a dash, no .tmp or .lock file anywhere in the kit", not odd, odd[:8])
    skills_ok = {"owv-native-reader": {"SKILL.md", "assets", "references", "scripts"}, "waveform-format-analysis": {"SKILL.md", "references", "scripts"},
                 "waveform-reader-builder": {"SKILL.md", "references", "scripts"}}
    ls = lambda *p: [n for n in os.listdir(os.path.join(KIT, *p)) if n != "__pycache__"]  # git-ignored, made by the tests' own imports
    wrong = [f"{k}/{n}" for k, ok in skills_ok.items() for n in ls("skills", k) if n not in ok]
    wrong += [n for n in ls("skills") if n not in skills_ok]
    wrong += [n for n in ls("examples") if n not in {"synth", "packed"}]
    wrong += ["examples/packed/" + n for n in ls("examples", "packed") if n not in {"README.md", "gen_packed.py"}]
    wrong += ["examples/synth/" + n for n in ls("examples", "synth") if n not in {"FORMAT.md", "gen_synth.py", "owfk_safeio.py", "sample"}]
    case("r6 P1-9: the skills and examples folders hold only the documented folders and files", not wrong, wrong)
    g = os.path.join(fresh(), "g")
    run(GEN, g)
    made = tree_files(g)
    shipped = tree_files(SAMPLE)
    case("r6 P1-9: examples/synth/sample holds exactly the files gen_synth.py writes, byte for byte (no stray file, nothing missing)", made == shipped,
         sorted(set(made) ^ set(shipped)) or [k for k in made if made[k] != shipped.get(k)][:5])
    case("r6 P1-9: tests/ holds only test files", all(n.endswith(".py") for n in os.listdir(TESTS) if n != "__pycache__"), os.listdir(TESTS))


def test_r6_own(lib):
    # my own attacks on the proof and the lock (not from the findings file)
    empty = os.path.join(SAMPLE, "empty.owsy")
    d = fresh()
    inp = good_sample(d)
    a = os.path.join(d, "a.jsonl")
    run(DUMP, lib, inp, "--out", a)
    good = open(a, "rb").read()
    safeio = load_module("safeio_r6", os.path.join(NR, "owfk_safeio.py"))

    def forged(name, content):
        p = os.path.join(d, name)
        open(p, "wb").write(content)
        rc, o = run(DUMP, lib, empty, "--out", p)
        case(f"r6 own: {name}: refused, kept byte for byte", rc == 2 and open(p, "rb").read() == content and "cannot prove" in o, (rc, o[-200:]))
        return p
    # O1: a copy whose written_for was edited to name the copy, the hash left alone
    key_a, key_b = json.dumps(safeio.target_key(a)).encode(), json.dumps(safeio.target_key(os.path.join(d, "b.jsonl"))).encode()
    forged("b.jsonl", good.replace(key_a, key_b, 1))
    # O2: written_for edited AND the hash recomputed by a user who knows the format: that is a deliberate forgery, it passes (the proof is not a secret)
    c = os.path.join(d, "c.jsonl")
    body = good.replace(key_a, json.dumps(safeio.target_key(c)).encode(), 1)
    open(c, "wb").write(body)
    safeio.stamp(c)
    rc, o = run(DUMP, lib, empty, "--out", c)
    case("r6 own: a deliberate forgery by someone who rewrites place and hash is accepted (the stamp is no secret; it stops accidents, not attackers)", rc == 0, o)
    # O3: a hard link to a dump: the second name is refused (the stamp names the first one)
    h = os.path.join(d, "hard.jsonl")
    try:
        os.link(a, h)
        linked = True
    except (OSError, AttributeError, NotImplementedError):
        linked = False
    if linked:
        before = open(a, "rb").read()
        rc, o = run(DUMP, lib, empty, "--out", h)
        case("r6 own: a hard link of a dump under another name is refused", rc == 2 and open(a, "rb").read() == before and "cannot prove" in o, (rc, o[-200:]))
    # O4: the real path decides, not the spelling: through a folder link (when links exist) the same file is still ours
    sub = os.path.join(d, "real")
    os.mkdir(sub)
    via = os.path.join(d, "via")
    try:
        os.symlink(sub, via, target_is_directory=True)
        lk = True
    except (OSError, AttributeError, NotImplementedError):
        lk = False
    if lk:
        rc1, o1 = run(DUMP, lib, inp, "--out", os.path.join(sub, "x.jsonl"))
        rc2, o2 = run(DUMP, lib, empty, "--out", os.path.join(via, "x.jsonl"))
        case("r6 own: the same dump reached through a folder link is still the tool's own", rc1 == 0 and rc2 == 0, (rc1, rc2, o2[-200:]))
    # O5: a lock file left behind by a killed run stops the next run with a message; the older file is untouched; nothing else is left
    out = os.path.join(d, "locked.jsonl")
    run(DUMP, lib, inp, "--out", out)
    ref = open(out, "rb").read()
    key = safeio.target_key(out)
    lock = os.path.join(d, ".owfk-dump-" + hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16] + ".lock")
    open(lock, "w").write("123")
    rc, o = run(DUMP, lib, empty, "--out", out, env=dict(os.environ, OWFK_LOCK_WAIT="1"))
    case("r6 own: a stale lock file stops a dump with a message that names it; the older dump is unchanged and no temporary file is left",
         rc == 2 and "lock file" in o and open(out, "rb").read() == ref and not [n for n in os.listdir(d) if n.endswith(".tmp")], (rc, o[-200:]))
    os.remove(lock)
    # O6: a good dump into a folder where another file is being written for ANOTHER name is not blocked (the lock is per --out)
    other = os.path.join(d, "other.jsonl")
    rc, o = run(DUMP, lib, inp, "--out", other, env=dict(os.environ, OWFK_LOCK_WAIT="1"))
    case("r6 own: the lock is per output file: a stale lock of another name does not block this one", rc == 0, o)
    # O7: a FOREIGN file appears at --out while the run is going (the user saves something there): refused at the replace, kept
    d2 = fresh()
    inp2 = good_sample(d2)
    o2 = os.path.join(d2, "late.jsonl")
    slow = subprocess.Popen([sys.executable, "-I", DUMP, lib, inp2, "--out", o2], env=dict(os.environ, OWFK_SLOW_MS="400"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    time.sleep(1.0)
    open(o2, "w").write("my own notes, written while the dump runs\n")
    so, se = slow.communicate(timeout=300)
    case("r6 own: a file of the user that appears at --out while the dump runs is not replaced (checked again at the replace)",
         slow.returncode == 2 and open(o2).read() == "my own notes, written while the dump runs\n" and "cannot prove" in se and not [n for n in os.listdir(d2) if n.endswith(".tmp")], (slow.returncode, se[-200:]))
    # O8: the same, with --overwrite: it is replaced on purpose
    d3 = fresh()
    inp3 = good_sample(d3)
    o3 = os.path.join(d3, "late.jsonl")
    open(o3, "w").write("mine\n")
    rc, o = run(DUMP, lib, inp3, "--out", o3, "--overwrite")
    case("r6 own: --overwrite replaces it on purpose, and the new dump is the tool's own again (the next run replaces it without --overwrite)",
         rc == 0 and run(DUMP, lib, empty, "--out", o3)[0] == 0, o)
    # O9: exit codes: a usage error and a refused --out are 2, never 3 or 4
    rc, o = run(DUMP, lib, os.path.join(d3, "nope.owsy"), "--out", os.path.join(d3, "z.jsonl"))
    case("r6 own: a missing input exits 2 (not 3 or 4) and writes nothing", rc == 2 and not os.path.exists(os.path.join(d3, "z.jsonl")), (rc, o[-200:]))
    # O10: without --out the refusal prints the record on stdout and exits 3 (the old meaning), a failure part way exits 3 too
    rc, o = run(DUMP, lib, os.path.join(SAMPLE, "bad", "bad_magic.owsy"))
    case("r6 own: without --out a refusal prints the error record and exits 3", rc == 3 and '"type":"error"' in o, (rc, o[-200:]))
    # O11: build.sh (POSIX): a library that is a link to a good library is not replaced
    if os.name != "nt" and shutil.which("sh"):
        db = fresh()
        src = os.path.join(db, "reader.c")
        shutil.copy(TEMPLATE, src)
        r = subprocess.run(["sh", BUILD_SH, src, "owsy", os.path.join(db, "o")], capture_output=True, text=True)
        outd = os.path.join(db, "o")
        lib_ = os.path.join(outd, "libowsy.so")
        keep = os.path.join(db, "keep.so")
        shutil.copy(lib_, keep)
        os.remove(lib_)
        os.symlink(keep, lib_)
        r2 = subprocess.run(["sh", BUILD_SH, src, "owsy", outd], capture_output=True, text=True)
        case("r6 own: build.sh does not replace a library that is a link, whatever its mark says", r.returncode == 0 and r2.returncode != 0 and os.path.islink(lib_), (r.stderr[-200:], r2.stderr[-200:]))
        # O12: the mark of a library that was built in a folder that is now moved: the real path no longer matches
        db2 = fresh()
        subprocess.run(["sh", BUILD_SH, src, "owsy", os.path.join(db2, "o")], capture_output=True, text=True)
        moved = os.path.join(db2, "moved")
        os.rename(os.path.join(db2, "o"), moved)
        before = open(os.path.join(moved, "libowsy.so"), "rb").read()
        r3 = subprocess.run(["sh", BUILD_SH, src, "owsy", moved], capture_output=True, text=True)
        case("r6 own: a build folder that was moved or renamed no longer proves its library (the mark names the old real path)",
             r3.returncode != 0 and open(os.path.join(moved, "libowsy.so"), "rb").read() == before, (r3.returncode, r3.stderr[-200:]))


def test_r7_dump(lib):
    bad = os.path.join(SAMPLE, "bad")
    # att5 P1-4: the error record names its input; compare.py --expect-error with the input given checks it
    d = fresh()
    dmg = os.path.join(d, "dmg1.owsy")
    shutil.copy(os.path.join(bad, "bad_magic.owsy"), dmg)
    rec = os.path.join(d, "e1.jsonl")
    rc, o = run(DUMP, lib, dmg, "--out", rec)
    first = open(rec, "rb").read().split(b"\n", 1)[0] if os.path.exists(rec) else b""
    case("r7 att5 P1-4: the error record of a refusal names its input (name, size, sha256)", rc == 3 and b'"input":{"name":"dmg1.owsy"' in first and b'"sha256"' in first, (rc, first[:300]))
    codes = "NOT_OURS,CORRUPT,UNSUPPORTED,IO,LIMIT"
    rc, o = run(COMPARE, "--expect-error", codes, rec, dmg)
    case("r9: --expect-error with the input but no library is exit 3 (INCOMPLETE), says it checked the input, and is no PASS", rc == 3 and "checked against the input" in o and "INCOMPLETE" in o and "PASS" not in o and "NOT checked against the reader library" in o, (rc, o[-300:]))
    rc, o = run(COMPARE, "--expect-error", codes, rec, "--require-full")
    case("r9: --expect-error ... --require-full is read as the option, not as the input: an incomplete record check exits 1", rc == 1 and "--require-full" in o and "cannot read" not in o, (rc, o[-300:]))
    rc, o = run(COMPARE, "--expect-error", codes, rec, dmg, os.path.join(d, "nolib.dll"))
    case("r9: a missing library is exit 2 with the code line", rc == 2 and "exit code 2" in o, (rc, o[-300:]))
    other = os.path.join(d, "dmg2.owsy")
    shutil.copy(os.path.join(bad, "truncated_data.owsy"), other)
    rc, o = run(COMPARE, "--expect-error", codes, rec, other)
    case("r7 att5 P1-4: a stale record of ANOTHER input (name, size and hash differ) fails, exit 1, and no PASS is printed", rc == 1 and "another input" in o and "PASS" not in o, (rc, o[-300:]))
    same_name = os.path.join(d, "dmg1b.owsy")
    shutil.copy(dmg, same_name)
    with open(same_name, "r+b") as f:
        f.seek(5)
        f.write(b"\xff")
    os.replace(same_name, os.path.join(d, "dmg1.owsy"))
    rc, o = run(COMPARE, "--expect-error", codes, rec, dmg)
    case("r7 att5 P1-4: the same name and size but other content (hash) fails", rc == 1 and "sha256" in o and "PASS" not in o, (rc, o[-300:]))
    rc, o = run(COMPARE, "--expect-error", codes, rec)
    case("r7 att5 P1-4: without the input the result is exit 3 and says it was NOT checked against the input", rc == 3 and "NOT checked against the input" in o and "PASS" not in o, (rc, o[-300:]))
    old = os.path.join(d, "old.jsonl")
    open(old, "w").write('{"type":"error","code":"CORRUPT","message":"x"}\n')
    rc, o = run(COMPARE, "--expect-error", codes, old, dmg)
    case("r7 att5 P1-4: a record that names no input cannot be tied to the given input: fails", rc == 1 and "does not say which input" in o, (rc, o[-300:]))
    # P2-6: a file another tool of the kit stamped (a build manifest) is not a dump
    b = os.path.join(fresh(), "b")
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b, env=FAST)
    mp = os.path.join(b, "owsy.owvplugin.json")
    mbytes = open(mp, "rb").read()
    rc, o = run(DUMP, os.path.join(b, lib_ext()), os.path.join(SAMPLE, "basic.owsy"), "--out", mp)
    case("r7 P2-6: dump.py onto a build manifest is refused without --overwrite (the stamp names the tool), the manifest is kept", rc == 2 and open(mp, "rb").read() == mbytes, (rc, o[-300:]))
    d = fresh()
    dp = os.path.join(d, "a.jsonl")
    run(DUMP, lib, os.path.join(SAMPLE, "basic.owsy"), "--out", dp)
    mark = os.path.join(d, "b2")
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", mark, env=FAST)
    shutil.copy(dp, os.path.join(mark, "owsy.owvplugin.json"))
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", mark, env=FAST)
    case("r7 P2-6: and build.py does not take a dump for its manifest either", rc != 0 and "cannot prove" in o, (rc, o[-300:]))


def test_r8_dump(lib):
    bad = os.path.join(SAMPLE, "bad")
    d = fresh()
    dmg = os.path.join(d, "dmg1.owsy")
    shutil.copy(os.path.join(bad, "bad_magic.owsy"), dmg)
    rec = os.path.join(d, "e1.jsonl")
    rc, o = run(DUMP, lib, dmg, "--out", rec)
    first = open(rec, "rb").read().split(b"\n", 1)[0] if os.path.exists(rec) else b""
    codes = "NOT_OURS,CORRUPT,UNSUPPORTED,IO,LIMIT"
    libhash = hashlib.sha256(open(lib, "rb").read()).hexdigest().encode()
    case("r8 P1-4: the error record names the reader library that refused the file (name, sha256)", rc == 3 and b'"reader":{"name":"' + os.path.basename(lib).encode() in first and libhash in first, (rc, first[:400]))
    rc, o = run(COMPARE, "--expect-error", codes, rec, dmg, lib)
    case("r8 P1-4: --expect-error with the input AND the library passes and says both were checked", rc == 0 and "made by the reader library" in o and "checked against the input" in o, (rc, o[-300:]))
    rc, o = run(COMPARE, "--expect-error", codes, rec, dmg)
    case("r8 P1-4: without the library the result says the library was NOT checked (exit 3, no PASS)", rc == 3 and "NOT checked against the reader library" in o and "PASS" not in o, (rc, o[-300:]))
    changed = os.path.join(d, "changed" + os.path.splitext(lib)[1])
    shutil.copy(lib, changed)
    with open(changed, "ab") as f:
        f.write(b"\0")
    rc, o = run(COMPARE, "--expect-error", codes, rec, dmg, changed)
    case("r8 P1-4: the same input and a reader that changed afterwards: the old record fails (exit 1), no PASS", rc == 1 and "another reader library" in o and "PASS" not in o, (rc, o[-300:]))
    old = os.path.join(d, "noreader.jsonl")
    open(old, "w").write(json.dumps({"type": "error", "code": "CORRUPT", "message": "x", "input": json.loads(first)["input"]}) + "\n")
    rc, o = run(COMPARE, "--expect-error", codes, old, dmg, lib)
    case("r8 P1-4: a record that names no reader library cannot be tied to the given library: fails", rc == 1 and "does not say which reader library" in o, (rc, o[-300:]))
    sub = os.path.join(d, "sub")
    os.makedirs(sub)
    upper, renamed = os.path.join(sub, "DMG1.OWSY"), os.path.join(sub, "renamed.owsy")
    shutil.copy(dmg, upper)
    shutil.copy(dmg, renamed)
    rc, o = run(COMPARE, "--expect-error", codes, rec, upper, lib)
    rc2, o2 = run(COMPARE, "--expect-error", codes, rec, renamed, lib)
    case("r8 P2-10: the same bytes in another letter case pass (a case-insensitive file system is not 'another input'), and under another name pass with a note", rc == 0 and "PASS" in o and rc2 == 0 and "only the name differs" in o2, (rc, o[-200:], rc2, o2[-300:]))
    ex = os.path.join(d, "keep.jsonl")
    run(DUMP, lib, os.path.join(SAMPLE, "basic.owsy"), "--out", ex)
    rc, o = run(DUMP, lib, dmg, "--out", ex, "--overwrite")
    case("r8 P1-4: the exit-4 message says exit 4 (what the process returns), and names exit 3 only as what a new file would hold", rc == 4 and "exit 4" in o and "NOT replaced" in o, (rc, o[-400:]))


def other_system(b, id_="owsy"):
    """Make the folder look as if the other system had built into it with this tool: a library file of the other system's name,
    listed in a manifest that build.py's own manifest_text() and stamp() write (the same bytes the tool would write there)."""
    bm = load_module("r7build", BUILD)
    sf = load_module("r7safeio", os.path.join(NR, "owfk_safeio.py"))
    mp = os.path.join(b, id_ + ".owvplugin.json")
    m = json.load(open(mp))
    here = lib_ext()
    other = f"lib{id_}.so" if os.name == "nt" else f"{id_}.dll"
    open(os.path.join(b, other), "wb").write(b"the other system's library " + os.urandom(8))
    m["library"]["linux" if os.name == "nt" else "windows"] = other
    m["library_sha256"][other] = sf.file_sha256(os.path.join(b, other))
    m["platforms"] = [{"windows": "win32", "linux": "linux"}[k] for k in m["library"]]
    m.pop("written_by", None)
    m.pop("written_by_check", None)
    tmp = mp + ".new"
    open(tmp, "w", encoding="utf-8", newline="\n").write(bm.manifest_text(m))
    sf.stamp(tmp)
    os.replace(tmp, mp)
    return other, here


def test_r7_build():
    # P1-5: one manifest lists the libraries of both systems; a copy of the folder (another path) keeps both
    b = os.path.join(fresh(), "b")
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b, env=FAST)
    other, here = other_system(b)
    b2 = os.path.join(fresh(), "elsewhere", "b")
    os.makedirs(os.path.dirname(b2))
    shutil.copytree(b, b2)
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b2, env=FAST)
    m = json.load(open(os.path.join(b2, "owsy.owvplugin.json"))) if rc == 0 else {}
    case("r7 P1-5: a folder with a manifest listing both systems' libraries, copied to another path and built again, still lists BOTH (no --overwrite needed)",
         rc == 0 and set(m.get("library_sha256", {})) == {here, other} and len(m.get("platforms", [])) == 2 and os.path.isfile(os.path.join(b2, other)), (rc, m, o[-400:]))
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b2, env=FAST)
    m = json.load(open(os.path.join(b2, "owsy.owvplugin.json"))) if rc == 0 else {}
    case("r7 P1-5: and the next build keeps both again", rc == 0 and set(m.get("library_sha256", {})) == {here, other}, (rc, o[-300:]))
    # when the proof does not hold: the message says what to do, and doing it works
    b3 = os.path.join(fresh(), "b3")
    shutil.copytree(b2, b3)
    mp3 = os.path.join(b3, "owsy.owvplugin.json")
    with open(mp3, "ab") as f:
        f.write(b"\n")
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b3, env=FAST)
    case("r7 P1-5: an edited manifest is refused and the message names the other system's library and the way out (--overwrite, then build there again)",
         rc != 0 and other in o and "--overwrite" in o and "build on its system" in o, (rc, o[-600:]))
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b3, "--overwrite", env=FAST)
    m = json.load(open(mp3)) if rc == 0 else {}
    case("r7 P1-5: with --overwrite the manifest lists this system's library only and says that the other one is NOT listed and how to list it",
         rc == 0 and set(m.get("library_sha256", {})) == {here} and f"{other} in" in o and "NOT listed" in o and "build again on the system it belongs to" in o, (rc, m, o[-600:]))
    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", b3, env=FAST)
    case("r7 P1-5: the manifest written by that run is accepted by the next build without --overwrite (what the other system's run will find)", rc == 0, o[-300:])


def test_r7_build_sh():
    if os.name == "nt" or not shutil.which("sh"):
        print("SKIP r7 build.sh cases (need a POSIX shell and gcc)")
        return
    src = os.path.join(TMP, "reader7.c")
    shutil.copy(TEMPLATE, src)

    def sh(*args, env=None):
        r = subprocess.run(["sh", BUILD_SH, *args], capture_output=True, text=True, errors="replace", env=env)
        return r.returncode, r.stdout + r.stderr
    d = fresh()
    mark = os.path.join(d, "libdemo.so.owfk-build")
    open(mark, "w").write("my notes\n")
    rc, o = sh(src, "demo", d)
    case("r7 P2-7: a file lib<id>.so.owfk-build the script did not write is not removed or rewritten; nothing is built", rc == 2 and open(mark).read() == "my notes\n" and not os.path.exists(os.path.join(d, "libdemo.so")), (rc, o[-300:]))
    rc, o = sh(src, "demo", d, env=dict(os.environ, OWFK_OVERWRITE="1"))
    case("r7 P2-7: OWFK_OVERWRITE=1 replaces it on purpose", rc == 0 and open(mark).read().startswith("owfk-build.sh 1 "), (rc, o[-300:]))
    os.remove(os.path.join(d, "libdemo.so"))
    rc, o = sh(src, "demo", d)
    case("r7 P2-7: a stale mark the script wrote itself (its library was deleted) is replaced by the next build", rc == 0 and os.path.isfile(os.path.join(d, "libdemo.so")), (rc, o[-300:]))
    lib = os.path.join(d, "libdemo.so")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("SKIP r7 P2-8 (root can write a read-only file)")
        return
    os.chmod(lib, 0o444)
    before = open(lib, "rb").read()
    rc, o = sh(src, "demo", d)
    case("r7 P2-8: a read-only library of its own is not replaced (like build.py), exit 2, nothing changed", rc == 2 and "read-only" in o and open(lib, "rb").read() == before, (rc, o[-300:]))
    rc, o = sh(src, "demo", d, env=dict(os.environ, OWFK_OVERWRITE="1"))
    case("r7 P2-8: OWFK_OVERWRITE=1 replaces it", rc == 0, (rc, o[-300:]))


def test_py38():
    files = [p for p in glob.glob(os.path.join(KIT, "**", "*.py"), recursive=True) if "__pycache__" not in p]
    allp = []
    for p in files:
        allp += scan_py38(p)
    case(f"no Python 3.9+ feature in any of the kit's {len(files)} Python files (syntax parsed as 3.8, library calls, annotations, dict |)", not allp, "; ".join(allp[:8]))
    # the scanner itself must find what it looks for
    bad = os.path.join(TMP, "bad38.py")
    open(bad, "w").write('x = "a".removeprefix("b")\ndef f(a: list[int]): return {1: 2} | {3: 4}\nfor a, b in zip([1], [2], strict=True): pass\n')
    found = scan_py38(bad)
    case("the scanner finds removeprefix, list[int] in an annotation, dict | dict and zip(strict=)", len(found) >= 4, found)
    open(bad, "w").write("@fns[0]\ndef f(): pass\n")
    case("the scanner finds a decorator that is an expression (PEP 614)", len(scan_py38(bad)) == 1, scan_py38(bad))
    open(bad, "w").write("match x:\n    case 1: pass\n")
    case("the scanner finds a match statement", len(scan_py38(bad)) == 1, scan_py38(bad))
    ver = [v for v in ("3.8",) if shutil.which("python3.8")]
    if ver:
        env = dict(os.environ)
        r = subprocess.run(["python3.8", os.path.join(TESTS, "test_compare.py")], capture_output=True, text=True, env=env, errors="replace")
        case("test_compare.py passes on a real Python 3.8", r.returncode == 0, r.stdout[-300:])
    else:
        print("NOTE no Python 3.8 interpreter on this machine: 3.8 is covered by the scan above, not by a run")


def main():
    global FAST
    FAST = fast_env()
    lib = build_reader()
    for fn in (test_helper, test_dump, test_build, test_build_sh, test_gen, test_others, test_nonzero, test_rule_a, test_rule_a_build, test_rule_a_misc, test_round_d, test_r6_dump, test_r6_readonly, test_r6_build_install, test_r7_dump, test_r8_dump, test_r7_build, test_r7_build_sh, test_r6_args, test_r6_own, test_py38):
        try:
            fn(lib) if fn.__code__.co_argcount else fn()
        except Exception as e:  # a tool that fails differently from what a test expects is a failure of that group, not the end of the run
            case(f"{fn.__name__} stopped early", False, f"{type(e).__name__}: {e}")
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
