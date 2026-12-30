#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests for the helper tools: odd folder names, non-ASCII names, a new format name, bad libraries, hard links.

    python tests/test_tools.py              OWFK_KIT=<kit folder> tests another copy of the kit

Needs a C compiler (it builds the example reader a few times). Exit 0 = all pass.
"""
import atexit
import ctypes
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

TESTS = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("OWFK_KIT") or os.path.dirname(TESTS)
SK = os.path.join(KIT, "skills")
BUILD = os.path.join(SK, "owv-native-reader", "scripts", "build.py")
DUMP = os.path.join(SK, "owv-native-reader", "scripts", "dump.py")
CHECK = os.path.join(SK, "owv-native-reader", "scripts", "check.py")
COMPARE = os.path.join(SK, "waveform-reader-builder", "scripts", "compare.py")
INSTALL = os.path.join(SK, "owv-native-reader", "scripts", "install_isolated.py")
TEMPLATE = os.path.join(SK, "owv-native-reader", "assets", "reader_template.c")
SAMPLE = os.path.join(KIT, "examples", "synth", "sample")
BASIC = os.path.join(SAMPLE, "basic.owsy")
EXPECTED = os.path.join(SAMPLE, "basic.expected.jsonl")

results = []


def case(name, fn):
    try:
        ok, detail = fn()
    except Exception as e:  # a crash in the tool or the test is a failure, not a stop
        ok, detail = False, f"{type(e).__name__}: {e}"
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {str(detail)[-400:]}"))


def run(*cmd, env=None, cwd=None):
    r = subprocess.run([sys.executable, "-I", *map(str, cmd)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, cwd=cwd, timeout=300)
    return r.returncode, r.stdout + r.stderr


def fast_env():
    """Windows: the compiler environment prepared once, so most builds skip the slow vcvars step (the odd-folder builds do not)."""
    if os.name != "nt" or shutil.which("cl"):
        return None
    try:
        spec = importlib.util.spec_from_file_location("buildmod", BUILD)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        via = m.find_vcvars()
        return m.vcvars_env(via) if via and via[0] else None
    except Exception:
        return None


FAST = None


def build(src, out, id_="owsy", ext=".owsy", fast=True, *extra):
    rc, o = run(BUILD, src, "--id", id_, "--ext", ext, "--out", out, *extra, env=FAST if fast else None)
    lib = [p for p in glob.glob(os.path.join(out, "*.*")) if p.endswith((".dll", ".so"))]
    return (lib[0] if rc == 0 and lib else None), o


def lib_info(lib, version=False):
    class Info(ctypes.Structure):
        _fields_ = [("struct_size", ctypes.c_uint32), ("abi_version", ctypes.c_uint32), ("capabilities", ctypes.c_uint32),
                    ("reserved", ctypes.c_uint32), ("id", ctypes.c_char * 64), ("name", ctypes.c_char * 64),
                    ("version", ctypes.c_char * 32), ("license", ctypes.c_char * 64), ("extensions", ctypes.c_char * 128)]
    i = Info()
    i.struct_size = ctypes.sizeof(Info)
    ctypes.CDLL(os.path.abspath(lib)).owv_get_info(ctypes.byref(i))
    return (i.id.decode(), i.extensions.decode()) + ((i.version.decode(),) if version else ())


def dump_matches(lib, file, expected, tmp, extra_env=None):
    act = os.path.join(tmp, "act.jsonl")
    rc, o = run(DUMP, lib, file, "--out", act)
    rc2, o2 = run(COMPARE, expected, act)
    return rc == 0 and rc2 == 0 and "MATCH" in o2, o + o2


def main():
    global FAST
    FAST = fast_env()
    tmp = tempfile.mkdtemp(prefix="owfk-tools-")
    atexit.register(shutil.rmtree, tmp, True)  # a library loaded by this process cannot be deleted on Windows: ignore
    if True:
        lib, o = build(TEMPLATE, os.path.join(tmp, "base"))
        if not lib:
            print("FAIL the example reader does not build:", o[-400:])
            return 1

        # S4: the build and the dump must not depend on shell parsing of the folder name
        for folder in ("R&D 100% 한글(1)", "a^b!c;d,e"):
            def odd(folder=folder):
                d = os.path.join(tmp, folder)
                os.makedirs(d)
                shutil.copy(TEMPLATE, os.path.join(d, "reader.c"))
                lb, o = build(os.path.join(d, "reader.c"), os.path.join(d, "out dir"), fast=False)
                if not lb:
                    return False, o
                return dump_matches(lb, BASIC, EXPECTED, tmp)
            case(f"build and read in a folder named {folder!r}", odd)

        # S3: the id and extension given to build.py are the ones the library reports
        def newname():
            lb, o = build(TEMPLATE, os.path.join(tmp, "newname"), "myfmt", ".myf")
            return (lb is not None and lib_info(lb) == ("myfmt", ".myf")), f"{lb and lib_info(lb)} {o[-200:]}"
        case("a reader built with --id myfmt --ext .myf reports that id and extension", newname)

        def version_reported():
            lb, o = build(TEMPLATE, os.path.join(tmp, "newver"), "myfmt", ".myf", True, "--version", "0.2.5")
            m = json.load(open(os.path.join(tmp, "newver", "myfmt.owvplugin.json")))
            return lb is not None and lib_info(lb, True) == ("myfmt", ".myf", "0.2.5") and m["version"] == "0.2.5", f"{lb and lib_info(lb, True)} {m.get('version')} {o[-200:]}"
        case("--version reaches both the library and the manifest, so an older installed copy can be told apart", version_reported)

        def package():
            out = os.path.join(tmp, "pkg")
            lb, o = build(TEMPLATE, out, "myfmt", ".myf")
            z, checker = os.path.join(out, "myfmt.owvplugin.zip"), os.path.join(os.path.dirname(BUILD), "check_package.py")
            rc, c = run(checker, z)
            lb2, o2 = build(TEMPLATE, out, "myfmt", ".myf", True, "--version", "0.2.0")  # a rebuild replaces its own package
            rc2, c2 = run(checker, z)
            with zipfile.ZipFile(z) as good:
                files = {n: good.read(n) for n in good.namelist()}
            bad = os.path.join(tmp, "bad.zip")
            refused = []
            for change in ({"setup.exe": b"x"}, {"../x.dll": b"x"}, {os.path.basename(lb): b"changed"}):
                with zipfile.ZipFile(bad, "w") as w:
                    for n, data in {**files, **change}.items():
                        w.writestr(n, data)
                refused.append(run(checker, bad)[0])
            open(z, "wb").write(b"mine")
            rc3, o3 = run(BUILD, TEMPLATE, "--id", "myfmt", "--ext", ".myf", "--out", out)
            ok = lb and lb2 and rc == 0 and rc2 == 0 and "0.2.0" in c2 and refused == [1, 1, 1] and rc3 != 0 and open(z, "rb").read() == b"mine"
            return bool(ok), (rc, c, rc2, c2, refused, rc3, o3[-200:])
        case("one build writes a package that passes check_package.py; damaged ones fail; a foreign file is not replaced", package)

        def package_texts():
            out = os.path.join(tmp, "pkgdoc")
            os.makedirs(os.path.join(tmp, "texts"))
            paths = []
            for name in ("LICENSE", "NOTICE", "tool.py"):
                paths.append(os.path.join(tmp, "texts", name))
                with open(paths[-1], "w") as f:
                    f.write("text of " + name)
            docs = ["--doc", paths[0], "--doc", paths[1]]
            lb, o = build(TEMPLATE, out, "myfmt", ".myf", True, *docs)
            z, checker = os.path.join(out, "myfmt.owvplugin.zip"), os.path.join(os.path.dirname(BUILD), "check_package.py")
            rc, c = run(checker, z)
            with zipfile.ZipFile(z) as got:
                texts = [got.read(n).decode() for n in ("LICENSE", "NOTICE")]
            lb2, o2 = build(TEMPLATE, out, "myfmt", ".myf", True, *docs)  # its own package with texts is replaced
            with zipfile.ZipFile(z, "a") as w:
                w.writestr("readme", "added by hand")
            edited = open(z, "rb").read()
            rc3, o3 = run(BUILD, TEMPLATE, "--id", "myfmt", "--ext", ".myf", "--out", out)  # an edited package is not
            rc4, o4 = run(BUILD, TEMPLATE, "--id", "myfmt", "--ext", ".myf", "--out", os.path.join(tmp, "nodoc"), "--doc", paths[2])
            ok = (lb and lb2 and rc == 0 and texts == ["text of LICENSE", "text of NOTICE"] and rc3 != 0 and open(z, "rb").read() == edited
                  and rc4 != 0 and not os.path.exists(os.path.join(tmp, "nodoc")))
            return bool(ok), (rc, c, o2[-200:], rc3, o3[-200:], rc4, o4[-200:])
        case("--doc puts license and notice texts into the package; the next build still knows its own package; another file is refused", package_texts)

        def bad_version():
            rc, o = run(BUILD, TEMPLATE, "--id", "myfmt", "--ext", ".myf", "--out", os.path.join(tmp, "badver"), "--version", 'x"y')
            return rc != 0 and "--version" in o and "Traceback" not in o, o
        case("a version with a quote is refused", bad_version)

        def manifest_lists_built():
            m = json.load(open(os.path.join(tmp, "newname", "myfmt.owvplugin.json")))
            here = "windows" if os.name == "nt" else "linux"
            return list(m["library"]) == [here] and m["platforms"] == [{"windows": "win32", "linux": "linux"}[here]], m
        case("the manifest lists only the library that was built", manifest_lists_built)

        if os.name != "nt":
            def build_sh():
                out = os.path.join(tmp, "sh out")
                r = subprocess.run(["sh", os.path.join(SK, "owv-native-reader", "scripts", "build.sh"), TEMPLATE, "myfmt", out, ".myf"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                so = os.path.join(out, "libmyfmt.so")
                return r.returncode == 0 and lib_info(so) == ("myfmt", ".myf"), r.stderr[-300:]
            case("build.sh with an id and an extension builds a reader that reports them", build_sh)

            def build_sh_bad():
                r = subprocess.run(["sh", os.path.join(SK, "owv-native-reader", "scripts", "build.sh"), TEMPLATE, "../x", os.path.join(tmp, "shbad")],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace")
                r2 = subprocess.run(["sh", os.path.join(SK, "owv-native-reader", "scripts", "build.sh"), os.path.join(tmp, "nope.c"), "ok", os.path.join(tmp, "shbad")],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace")
                return r.returncode == 2 and r2.returncode == 2 and not os.path.exists(os.path.join(tmp, "shbad")), r.stderr + r2.stderr
            case("build.sh refuses an id that is not a plain name and a missing source, creating nothing", build_sh_bad)

        # check_setup prints each line when it happens (a redirected run looked hung for minutes) and says how long it takes
        def unbuffered():
            import threading
            scratch = os.path.join(tmp, "cs tmp")  # the killed child cannot clean up its temporary folder: give it one to throw away
            os.makedirs(scratch)
            p = subprocess.Popen([sys.executable, os.path.join(TESTS, "check_setup.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 env=dict(os.environ, OWFK_KIT=KIT, PYTHONUNBUFFERED="", TMP=scratch, TEMP=scratch, TMPDIR=scratch),
                                 text=True, encoding="utf-8", errors="replace")
            lines = []
            t = threading.Thread(target=lambda: [lines.append(p.stdout.readline()) for _ in range(3)], daemon=True)
            t.start()
            t.join(40)
            running = p.poll() is None
            p.kill()
            p.wait()
            return running and len(lines) == 3 and "takes a few minutes" in lines[0] and lines[2].startswith(("PASS", "FAIL")), repr(lines)
        case("check_setup says it takes a few minutes and prints its first lines while still running", unbuffered)

        # S5 / S6: files made here, so the test does not depend on the committed samples
        raw = open(BASIC, "rb").read()

        def refused(data, code, name):
            p = os.path.join(tmp, name)
            open(p, "wb").write(data)
            act = os.path.join(tmp, name + ".jsonl")
            rc, o = run(DUMP, lib, p, "--out", act)
            rc2, o2 = run(COMPARE, "--expect-error", code, act, p, lib)
            return rc == 3 and rc2 == 0, o + o2
        case("a NUL byte inside a name is refused as CORRUPT", lambda: refused(raw.replace(b"top/vin", b"top/v\x00n", 1), "CORRUPT", "nul.owsy"))
        case("a unit with a NUL byte is refused as CORRUPT", lambda: refused(raw.replace(b"\x01V", b"\x01\x00", 1), "CORRUPT", "nulunit.owsy"))
        inf = struct.pack("<4sHHIIdd", b"OWSY", 1, 0, 1, 3, 1e308, 1e308) + struct.pack("<H", 1) + b"a" + struct.pack("<BB", 0, 0) + bytes(24)
        case("a time axis whose last x overflows to infinity is refused as CORRUPT", lambda: refused(inf, "CORRUPT", "inf.owsy"))

        # S7: the duplicate-name sample must be exactly as long as its header says, so only the names are wrong
        def dup_size():
            d = open(os.path.join(SAMPLE, "bad", "duplicate_names.owsy"), "rb").read()
            n_sig, n = struct.unpack_from("<II", d, 8)
            pos = 32
            for _ in range(n_sig):
                nl = struct.unpack_from("<H", d, pos)[0]
                pos += 2 + nl
                ul = d[pos]
                pos += 1 + ul + 1
            return len(d) == pos + n_sig * n * 8, f"size {len(d)}, header says {pos + n_sig * n * 8}"
        case("bad/duplicate_names.owsy has exactly the size its header declares", dup_size)

        # B1: output through a redirect with a non-UTF-8 console code page, and a file with a byte order mark
        def redirect():
            act = os.path.join(tmp, "redirect.jsonl")
            with open(act, "wb") as fh:
                r = subprocess.run([sys.executable, "-I", DUMP, lib, BASIC], stdout=fh, stderr=subprocess.PIPE,
                                   env=dict(os.environ, PYTHONIOENCODING="cp1252"))
            rc2, o2 = run(COMPARE, EXPECTED, act)
            return r.returncode == 0 and rc2 == 0, r.stderr.decode(errors="replace") + o2
        case("dump.py to a redirected stdout under a western code page still gives UTF-8 that compare.py reads", redirect)

        def bom():
            p = os.path.join(tmp, "bom.jsonl")
            open(p, "wb").write(b"\xef\xbb\xbf" + open(EXPECTED, "rb").read())
            rc, o = run(COMPARE, p, EXPECTED)
            return rc == 0 and "MATCH" in o, o
        case("compare.py reads a file that starts with a UTF-8 byte order mark", bom)

        def utf16():
            p = os.path.join(tmp, "u16.jsonl")
            open(p, "wb").write(open(EXPECTED, encoding="utf-8").read().encode("utf-16"))
            rc, o = run(COMPARE, EXPECTED, p)
            return rc == 2 and "UTF-16" in o and "--out" in o and "Traceback" not in o, o
        case("compare.py explains a UTF-16 file (PowerShell '>') and exits 2", utf16)

        # minors 3, 4, 5
        def with_lines(mod):
            ls = [json.loads(x) for x in open(EXPECTED, encoding="utf-8")]
            mod(ls)
            p = os.path.join(tmp, "mod.jsonl")
            open(p, "w", encoding="utf-8", newline="\n").write("".join(json.dumps(x) + "\n" for x in ls))
            return p

        def hugeint():
            p = with_lines(lambda ls: ls[1]["data"][0].__setitem__(1, 10 ** 400))
            rc, o = run(COMPARE, p, EXPECTED)
            rc2, o2 = run(COMPARE, EXPECTED, p)
            return rc == 2 and rc2 == 1 and "Traceback" not in o + o2, o + o2
        case("an integer beyond the double range gives exit 2 (expected) or 1 (actual), not a traceback", hugeint)

        def xnan():
            p = with_lines(lambda ls: ls[1]["data"][0].__setitem__(0, "nan"))
            rc, o = run(COMPARE, EXPECTED, p)
            return rc == 1 and "MATCH" not in o.replace("DIFFERENT", ""), o
        case("an x value that is 'nan' is not a match", xnan)

        def xback():
            def mod(ls):
                d = ls[1]["data"]
                d[3][0], d[4][0] = d[4][0], d[3][0]
            p = with_lines(mod)
            rc, o = run(COMPARE, EXPECTED, p)
            return rc == 1 and "backwards" in o, o
        case("x values that go backwards are not a match", xback)

        def bigcount():
            p = with_lines(lambda ls: ls[0].__setitem__("signals", 4000000000))
            t = time.time()
            rc, o = run(COMPARE, EXPECTED, p)
            return rc == 1 and time.time() - t < 10, f"{time.time() - t:.1f}s {o[-200:]}"
        case("a huge signal count is rejected at once", bigcount)

        # minors 6, 7
        def argtypes():
            spec = importlib.util.spec_from_file_location("dumpmod", DUMP)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            lb = ctypes.CDLL(os.path.abspath(lib))
            m.declare(lb)
            return lb.owv_read.argtypes[2] is ctypes.c_uint64 and lb.owv_read.argtypes[3] is ctypes.c_uint64, "no argtypes"
        case("dump.py declares 64-bit argument types for owv_read", argtypes)

        def barename():
            rc, o = run(DUMP, os.path.basename(lib), BASIC, "--out", os.path.join(tmp, "bn.jsonl"), cwd=os.path.dirname(lib))
            return rc == 0, o
        case("dump.py finds a library given by bare file name", barename)

        def notowv():
            src = os.path.join(tmp, "plain.c")
            open(src, "w").write("int owfk_not_a_reader = 1;\n")
            lb, o = build(src, os.path.join(tmp, "plain"), "plain", ".pl")
            if not lb:
                return False, o
            rc, o = run(DUMP, lb, BASIC, "--out", os.path.join(tmp, "np.jsonl"))
            return rc == 2 and "Traceback" not in o, o
        case("dump.py gives exit 2 and a message for a library that is not an OWV reader", notowv)

        # P0: --out must never damage the user's only copy of a result, however the path is spelled
        def keeps(name, make_out, expect_rc2=True):
            d = os.path.join(tmp, "safe-" + name)
            os.makedirs(d)
            src = os.path.join(d, "in.owsy")
            shutil.copy(BASIC, src)
            out, cwd = make_out(d, src)
            before = open(src, "rb").read()
            rc, o = run(DUMP, lib, src, "--out", out, cwd=cwd)
            same = open(src, "rb").read() == before
            left = [f for f in os.listdir(d) if f.endswith(".tmp")]
            return (rc == 2 if expect_rc2 else rc != 0) and same and not left and "Traceback" not in o and ("refus" in o or " is a link" in o), f"rc={rc} intact={same} tmp={left} {o[-200:]}"
        case("--out the input file is refused, nothing written", lambda: keeps("same", lambda d, s: (s, None)))
        case("--out the input file given as a relative path is refused", lambda: keeps("rel", lambda d, s: ("in.owsy", d)))
        case("--out the input file spelled with ./ and .. is refused", lambda: keeps("dots", lambda d, s: (os.path.join(d, ".", "x", "..", "in.owsy"), None)))
        if os.name == "nt":
            case("--out the input file with other letter case is refused", lambda: keeps("case", lambda d, s: (s.upper(), None)))

        def hard():
            def mk(d, s):
                h = os.path.join(d, "hard.jsonl")
                os.link(s, h)
                return h, None
            return keeps("hard", mk)
        case("--out a hard link of the input file is refused", hard)

        def sym():
            def mk(d, s):
                h = os.path.join(d, "sym.jsonl")
                os.symlink(s, h)
                return h, None
            try:
                return keeps("sym", mk)
            except OSError:
                return True, "symbolic links cannot be created here (skipped)"
        case("--out a symbolic link to the input file is refused", sym)

        def liblib():
            d = os.path.join(tmp, "safe-lib")
            os.makedirs(d)
            copy = os.path.join(d, os.path.basename(lib))
            shutil.copy(lib, copy)
            before = open(copy, "rb").read()
            rc, o = run(DUMP, copy, BASIC, "--out", copy)
            return rc == 2 and open(copy, "rb").read() == before, o
        case("--out the library is refused", liblib)

        def othername():
            d = os.path.join(tmp, "safe-other")  # another file of a multi-file input, or any file that is not an earlier dump
            os.makedirs(d)
            other = os.path.join(d, "result.data")
            open(other, "wb").write(b"precious bytes" * 50)
            rc, o = run(DUMP, lib, BASIC, "--out", other)
            return rc == 2 and open(other, "rb").read() == b"precious bytes" * 50, o
        case("--out an existing file that is not an earlier dump is refused", othername)

        def folderout():
            rc, o = run(DUMP, lib, BASIC, "--out", tmp)
            return rc == 2 and "Traceback" not in o, o
        case("--out a folder gives a message, not a traceback", folderout)

        def failkeeps():
            out = os.path.join(tmp, "older.jsonl")
            rc, o = run(DUMP, lib, BASIC, "--out", out)
            before = open(out, "rb").read()
            rc2, o2 = run(DUMP, lib, os.path.join(tmp, "no-such-file.owsy"), "--out", out)
            left = [f for f in os.listdir(tmp) if f.startswith(".dump-")]
            return rc == 0 and rc2 != 0 and open(out, "rb").read() == before and not left, f"{rc2} {left} {o2[-200:]}"
        case("a failed run leaves an older output file as it was and no temporary file", failkeeps)

        def replaces():
            out = os.path.join(tmp, "again.jsonl")
            run(DUMP, lib, BASIC, "--out", out)
            rc, o = run(DUMP, lib, BASIC, "--out", out)
            rc2, o2 = run(COMPARE, EXPECTED, out)
            return rc == 0 and rc2 == 0, o + o2
        case("an earlier dump is replaced by a new complete one", replaces)

        # numeric options: nothing but a sensible number is accepted by any script
        PROBE = os.path.join(SK, "waveform-format-analysis", "scripts", "probe.py")
        for script, args in ((DUMP, [lib, BASIC]), (PROBE, [BASIC]), (CHECK, [os.path.join(tmp, "base", "owsy.owvplugin.json"), "--owv", tmp])):
            name = os.path.basename(script)
            for opt, vals in (("--max-data", ("-1", "nan", "inf", "x", "1.5")), ("--chunk", ("0", "-5", "65537", "nan")),
                              ("--offset", ("-1", "nan")), ("--max-bytes", ("0", "-1")), ("--hex", ("-1",)), ("--strings-min", ("0", "-1")),
                              ("--max-strings", ("-1",)), ("--timeout", ("nan", "inf", "-1", "0"))):
                if opt not in open(script, encoding="utf-8").read():
                    continue
                def refuse(script=script, args=args, opt=opt, vals=vals):
                    bad = []
                    for v in vals:
                        out = os.path.join(tmp, "numopt.jsonl")
                        rc, o = run(script, *args, opt, v, *(["--out", out] if script == DUMP else []))
                        if rc != 2 or "Traceback" in o or os.path.exists(out):
                            bad.append((v, rc, o[-120:]))
                    return not bad, bad
                case(f"{name} {opt} refuses {', '.join(vals)}", refuse)

        # everything dump.py can write is valid canonical JSONL (compare.py checks both sides of every comparison)
        def dump_valid():
            bad = []
            for extra in ((), ("--no-data",), ("--max-data", "10"), ("--max-data", "0"), ("--chunk", "7")):
                out = os.path.join(tmp, "valid.jsonl")
                rc, o = run(DUMP, lib, BASIC, "--out", out, *extra)
                twin = out + ".copy"
                shutil.copy(out, twin)  # compare.py refuses a file against itself
                rc2, o2 = run(COMPARE, twin, out)
                if rc != 0 or rc2 not in (0, 3) or "INVALID" in o2 or "malformed" in o2:  # 3 = a preview is only partly compared
                    bad.append((extra, o2[-200:]))
            for name in sorted(os.listdir(os.path.join(SAMPLE, "bad"))):
                if name.endswith(".owsy"):
                    out = os.path.join(tmp, "validbad-" + name + ".jsonl")  # one new file per damaged input: an existing --out is never replaced by a refusal
                    rc, o = run(DUMP, lib, os.path.join(SAMPLE, "bad", name), "--out", out)
                    rc2, o2 = run(COMPARE, "--expect-error", "NOT_OURS,CORRUPT,UNSUPPORTED,LIMIT,IO", out, os.path.join(SAMPLE, "bad", name), lib)
                    if rc != 3 or rc2 != 0:
                        bad.append((name, rc, o2[-200:]))
            return not bad, bad
        case("every kind of line dump.py writes (full, hashes only, previews, refusals) is valid canonical JSONL", dump_valid)

        # A time scale that is wrong by 1 part in 2**32 (raw ticks taken as the display unit): a synthetic reproduction.
        # Made from the template only: the "wrong" reader multiplies every x by 1 - 2**-32. 1 ms is then off by 0.23 ps,
        # 1 s by 233 ps. A CSV whose time column prints picoseconds (12 decimals) cannot show 0.23 ps, but shows 233 ps.
        src_t = open(TEMPLATE, encoding="utf-8").read()
        line_t = "x[i] = ft->t0 + (double)(start + i) * ft->dt;"
        assert src_t.count(line_t) == 1
        wrong_c = os.path.join(tmp, "wrongscale.c")
        open(wrong_c, "w", encoding="utf-8").write(src_t.replace(line_t, "x[i] = (ft->t0 + (double)(start + i) * ft->dt) * (1.0 - 1.0 / 4294967296.0);"))
        lib_wrong, ow = build(wrong_c, os.path.join(tmp, "wrongscale"))

        def owsy_ramp(path, n, dt):
            nm = b"a"
            data = b"".join(struct.pack("<d", 0.001 * i) for i in range(n))
            open(path, "wb").write(b"OWSY" + struct.pack("<HHIIdd", 1, 0, 1, n, 0.0, dt) + struct.pack("<H", len(nm)) + nm + bytes([1]) + b"V" + bytes([0]) + data)

        def scale_case(span_name, dt, wrong_expect_rc):
            f = os.path.join(tmp, f"scale_{span_name}.owsy")
            owsy_ramp(f, 1001, dt)
            csv = os.path.join(tmp, f"scale_{span_name}.csv")  # what the original tool prints: picosecond decimals, from the formulas
            open(csv, "w", encoding="utf-8", newline="\n").write("time (s),a\n" + "".join(f"{i * dt:.12f},{0.001 * i:.6f}\n" for i in range(1001)))
            res = {}
            for tag, lb in (("right", lib), ("wrong", lib_wrong)):
                out = os.path.join(tmp, f"scale_{span_name}_{tag}.jsonl")
                rc, o = run(DUMP, lb, f, "--out", out)
                res[tag] = run(COMPARE, csv, out)
            return res

        def short_run():
            r = scale_case("1ms", 1e-6, 0)
            wrong = r["wrong"][1]
            line = [ln for ln in wrong.splitlines() if ln.startswith("RESULT")][0]
            lim = float(line.split("largest time allowance ")[1].split(" ")[0])
            ok = (r["right"][0] == 3 and r["wrong"][0] == 3 and "RESULT: CONSISTENT" in line  # the short run alone misses the error: both are consistent
                  and 1e-13 < lim <= 5.1e-13                          # and the result states the window the error hides in (0.5 ps)
                  and "part in" not in wrong)
            return ok, r
        case("scale error 1 part in 2^32, 1 ms run, CSV in ps: not seen (0.23 ps inside a 0.5 ps window), and the result states the window", short_run)

        def long_run_():
            r = scale_case("1s", 1e-3, 1)
            ok = r["right"][0] == 3 and r["wrong"][0] == 2 and "no reader sample time" in r["wrong"][1] and "first at point" in r["wrong"][1]
            return ok, r
        case("scale error 1 part in 2^32, 1 s run, same CSV style: the wrong reader is not compared (exit 2, its times are no CSV time), the correct one passes", long_run_)

        def exact_route():
            f = os.path.join(tmp, "scale_exact.owsy")
            owsy_ramp(f, 1001, 1e-6)
            exp = os.path.join(tmp, "scale_exact.expected.jsonl")  # expected values from the formulas (same operations as the reader), not from a reader
            h = hashlib.sha256()
            data = []
            for i in range(1001):
                x, y = 0.0 + i * 1e-6, 0.001 * i
                h.update(struct.pack("<dd", x, y))
                data.append([x, y])
            open(exp, "w", encoding="utf-8", newline="\n").write(
                json.dumps({"type": "file", "axis": {"name": "time", "unit": "s"}, "signals": 1}) + "\n" +
                json.dumps({"type": "signal", "i": 0, "name": ["a"], "kind": "analog", "width": 1, "unit": "V", "interp": "linear", "time": "double",
                            "ts": None, "samples": 1001, "sha256": h.hexdigest(), "data": data}) + "\n")
            res = {}
            for tag, lb in (("right", lib), ("wrong", lib_wrong)):
                out = os.path.join(tmp, f"scale_exact_{tag}.jsonl")
                run(DUMP, lb, f, "--out", out)
                res[tag] = run(COMPARE, exp, out)
            return res["right"][0] == 0 and "RESULT: MATCH" in res["right"][1] and res["wrong"][0] == 1, res
        case("the exact comparison with formula values finds the same error even on the 1 ms run", exact_route)

        def self_compare():
            rc, o = run(COMPARE, EXPECTED, EXPECTED)
            rc2, o2 = run(COMPARE, EXPECTED, os.path.join(os.path.dirname(EXPECTED), ".", os.path.basename(EXPECTED)))
            return rc == 2 and rc2 == 2 and "same file" in o and "MATCH" not in o + o2, o + o2
        case("compare.py refuses to compare a file with itself (it would match without checking anything)", self_compare)

        # the tools that only read leave their inputs byte for byte as they were (made read-only: a write would fail too)
        def readers_leave_inputs():
            import stat
            d = os.path.join(tmp, "ro-inputs")
            os.makedirs(d)
            files = {}
            for name, src in (("in.owsy", BASIC), ("exp.jsonl", EXPECTED), ("rd" + os.path.splitext(lib)[1], lib), ("exp.csv", os.path.join(SAMPLE, "basic.csv"))):
                files[name] = os.path.join(d, name)
                shutil.copy(src, files[name])
                os.chmod(files[name], stat.S_IREAD)
            before = {n: hashlib.sha256(open(p_, "rb").read()).hexdigest() for n, p_ in files.items()}
            out = os.path.join(tmp, "ro-out.jsonl")
            rcs = [run(DUMP, files["rd" + os.path.splitext(lib)[1]], files["in.owsy"], "--out", out)[0],
                   run(os.path.join(SK, "waveform-format-analysis", "scripts", "probe.py"), files["in.owsy"])[0],
                   run(COMPARE, files["exp.jsonl"], out)[0], run(COMPARE, files["exp.csv"], out)[0]]
            after = {n: hashlib.sha256(open(p_, "rb").read()).hexdigest() for n, p_ in files.items()}
            for p_ in files.values():
                os.chmod(p_, stat.S_IWRITE | stat.S_IREAD)
            return rcs == [0, 0, 0, 3] and before == after, (rcs, before == after)  # 3 = the CSV check is consistent
        case("dump, probe and compare leave read-only input files, library and expected files unchanged", readers_leave_inputs)

        GEN = os.path.join(KIT, "examples", "synth", "gen_synth.py")

        def gen_refuses():
            d = os.path.join(tmp, "gen-foreign")
            os.makedirs(d)
            mine, edited = os.path.join(d, "notes.txt"), os.path.join(d, "basic.csv")
            open(mine, "w").write("my data")
            open(edited, "w").write("my edited csv")
            rc, o = run(GEN, d)
            return (rc != 0 and open(mine).read() == "my data" and open(edited).read() == "my edited csv"
                    and sorted(os.listdir(d)) == ["basic.csv", "notes.txt"] and "Traceback" not in o), f"{rc} {os.listdir(d)} {o[-200:]}"
        case("gen_synth.py stops without writing when a file of its names was edited; other files are left alone", gen_refuses)

        def gen_twice():
            d = os.path.join(tmp, "gen-twice")
            rc, o = run(GEN, d)
            first = open(os.path.join(d, "basic.owsy"), "rb").read()
            rc2, o2 = run(GEN, d)
            tmps = [f for dp, _, fs in os.walk(d) for f in fs if f.endswith(".tmp")]
            return rc == 0 and rc2 == 0 and open(os.path.join(d, "basic.owsy"), "rb").read() == first and not tmps, o + o2
        case("gen_synth.py can be run again into the folder of its own earlier run, and leaves no temporary files", gen_twice)

        def gen_same_bytes():  # "the same command always gives the same bytes" (gen_synth.py)
            ds = [os.path.join(tmp, "gen-same-a"), os.path.join(tmp, "gen-same-b")]
            for d in ds:
                run(GEN, d)
            tree = lambda d: {os.path.relpath(os.path.join(dp, f), d): open(os.path.join(dp, f), "rb").read() for dp, _, fs in os.walk(d) for f in fs}
            a, b = tree(ds[0]), tree(ds[1])
            return bool(a) and a == b, sorted(set(a) ^ set(b))
        case("gen_synth.py: the same command gives the same bytes in two new folders (the documented determinism)", gen_same_bytes)

        def probe_bounds():  # probe.py: "reads at most 1 MiB", "hex dump <= 4096 bytes", "never writes"
            d = os.path.join(tmp, "probe-bounds")
            os.makedirs(d)
            big = os.path.join(d, "big.bin")
            with open(big, "wb") as f:
                f.write(b"\0" * 3000000)
            before = sorted(os.listdir(d))
            rc, o = run(PROBE, big, "--max-bytes", "5000000", "--hex", "100000", "--json")
            try:
                j = json.loads(o)
            except ValueError:
                return False, o[-300:]
            hexbytes = sum(len(ln.split("  ")[1].split()) if "  " in ln else 0 for ln in j.get("hexdump", []))
            return rc == 0 and j["nul_bytes"] <= 1 << 20 and len(j["hexdump"]) <= 256 and sorted(os.listdir(d)) == before and os.path.getsize(big) == 3000000, (rc, j.get("nul_bytes"), len(j.get("hexdump", [])), hexbytes)
        case("probe.py: reads at most 1 MiB and prints at most 4096 bytes of hex however large --max-bytes and --hex are, and writes nothing", probe_bounds)

        def build_over_source():
            d = os.path.join(tmp, "build-src")
            os.makedirs(d)
            src = os.path.join(d, "owsy.owvplugin.json")
            open(src, "w").write("keep me")
            rc, o = run(BUILD, src, "--id", "owsy", "--ext", ".owsy", "--out", d)
            return rc != 0 and open(src).read() == "keep me" and "overwrite" in o, o
        case("build.py refuses a source file that it would overwrite", build_over_source)

        def build_missing_cc():
            d = os.path.join(tmp, "build-nocc")
            rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--cc", "no-such-compiler-owfk", "--out", d)
            return rc == 2 and "Traceback" not in o and "cannot run the compiler" in o and not [f for f in os.listdir(d) if not f.startswith(".")], (rc, o[-300:])
        case("build.py with --cc naming a program that does not exist exits 2 with a message, no traceback, no file", build_missing_cc)

        # minors 1, 2
        def badpython():
            owv = os.path.join(tmp, "fakeowv")
            os.makedirs(os.path.join(owv, "openwaveviewer"))
            rc, o = run(CHECK, os.path.join(tmp, "base", "owsy.owvplugin.json"), "--owv", owv, "--python", os.path.join(tmp, "no_such_python"))
            return rc == 2 and "Traceback" not in o, o
        case("check.py with a missing --python exits 2 with a message", badpython)

        def emptychecker():
            owv = os.path.join(tmp, "fakeowv2")
            pkg = os.path.join(owv, "openwaveviewer", "native")
            os.makedirs(pkg)
            for f in (os.path.join(owv, "openwaveviewer", "__init__.py"), os.path.join(pkg, "__init__.py"), os.path.join(pkg, "check.py")):
                open(f, "w").write("")
            rc, o = run(CHECK, os.path.join(tmp, "base", "owsy.owvplugin.json"), BASIC, "--owv", owv)
            return rc == 2, o
        case("check.py does not report success when the checker ran no check", emptychecker)

        # installer: minors 9, 10, 11
        def mk_build():
            b = os.path.join(tmp, "ibuild")
            os.makedirs(b, exist_ok=True)
            name = os.path.basename(lib)
            shutil.copy(lib, os.path.join(b, name))
            json.dump({"id": "owsy", "library": {"windows": name, "linux": name}}, open(os.path.join(b, "owsy.owvplugin.json"), "w"))
            return b

        def hardlink():
            b, t = mk_build(), os.path.join(tmp, "hl_target")
            os.makedirs(os.path.join(t, "plugins", "owsy"))
            outside = os.path.join(tmp, "hl_outside.json")
            open(outside, "w").write("keep me")
            try:
                os.link(outside, os.path.join(t, "plugins", "owsy", "owsy.owvplugin.json"))
            except OSError:
                return False, "cannot create a hard link here"
            rc, o = run(INSTALL, b, "--id", "owsy", "--target", t)
            return open(outside).read() == "keep me", o
        case("a hard link to a file outside is not written through", hardlink)

        def listmanifest():
            b = mk_build()
            open(os.path.join(b, "owsy.owvplugin.json"), "w").write("[]")
            rc, o = run(INSTALL, b, "--id", "owsy", "--target", os.path.join(tmp, "lm_target"))
            return rc != 0 and "Traceback" not in o, o
        case("a manifest that is a JSON list gives a message, not a traceback", listmanifest)

        def dollar():
            t = os.path.join(tmp, "dollar$x")
            rc, o = run(INSTALL, mk_build(), "--id", "owsy", "--target", t)
            line = [ln for ln in o.splitlines() if "OPENWAVEVIEWER_PLUGIN_DIR" in ln]
            return rc == 0 and bool(line) and "'" in line[0] and '"' not in line[0], o
        case("a target with a $ is printed in single quotes", dollar)

        def programlike():
            t = os.path.join(tmp, "prog")
            os.makedirs(os.path.join(t, "plugins"))
            open(os.path.join(t, "OpenWaveViewer.exe"), "w").write("x")
            rc, o = run(INSTALL, mk_build(), "--id", "owsy", "--target", t)
            return rc != 0 and not os.path.exists(os.path.join(t, "plugins", "owsy")), o
        case("a target that already holds other files (a program folder) is refused", programlike)

        def dashid():
            t = os.path.join(tmp, "dash")
            b = mk_build()
            m = json.load(open(os.path.join(b, "owsy.owvplugin.json")))
            m["id"] = "-rf"
            json.dump(m, open(os.path.join(b, "-rf.owvplugin.json"), "w"))
            rc, o = run(INSTALL, b, "--id=-rf", "--target", t)
            inside = os.path.isfile(os.path.join(t, "plugins", "-rf", "-rf.owvplugin.json"))
            return rc == 0 and inside, o
        case("--id=-rf (allowed by the spec) installs only inside the target", dashid)

        # S8: what counts as a clean refusal by OWV
        spec = importlib.util.spec_from_file_location("checksetup", os.path.join(TESTS, "check_setup.py"))
        cs = importlib.util.module_from_spec(spec)

        def refusal_rule():
            spec.loader.exec_module(cs)
            ok1 = cs.refused_cleanly("native.owsy: owsy: sample data is cut off", "sample data is cut off")
            ok2 = not cs.refused_cleanly("native.owsy: owsy: OSError: exception: access violation writing 0x0", "sample data is cut off")
            ok3 = not cs.refused_cleanly("something else", "sample data is cut off")
            return ok1 and ok2 and ok3, (ok1, ok2, ok3)
        case("a crash in the plugin is not accepted as a refusal", refusal_rule)

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
