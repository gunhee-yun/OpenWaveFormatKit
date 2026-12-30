#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The package keeps its license documents, a failed replace says what it could not put back, and nothing left out is called passed.

    python tests/test_package.py             OWFK_KIT=<kit folder> tests another copy of the kit

Needs a C compiler (it builds the example reader a few times). Exit 0 = all pass.
"""
import contextlib
import glob
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import warnings
import zipfile

sys.dont_write_bytecode = True
TESTS = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("OWFK_KIT") or os.path.dirname(TESTS)
SCRIPTS = os.path.join(KIT, "skills", "owv-native-reader", "scripts")
BUILD = os.path.join(SCRIPTS, "build.py")
CHECKPKG = os.path.join(SCRIPTS, "check_package.py")
TEMPLATE = os.path.join(KIT, "skills", "owv-native-reader", "assets", "reader_template.c")

# Runs build.py as a program with os.replace (and friends) failing as the plan says. The manifest cannot be moved in; then, for the
# compound plans, the earlier library cannot be moved back and Ctrl-C arrives at the point the plan names.
FAULTY = r'''
import errno, os, runpy, sys, tempfile
plan, script = sys.argv[1], sys.argv[2]
sys.argv = sys.argv[2:]
replace, lexists, mkstemp = os.replace, os.path.lexists, tempfile.mkstemp
failed = []  # filled once the move back of the library has failed

def io_error():
    raise OSError(errno.EIO, "I/O error")

def fake_replace(src, dst):
    src, dst = str(src), str(dst)
    if src.endswith("manifest.json") and dst.endswith(".owvplugin.json"):
        if plan == "interrupt":
            raise KeyboardInterrupt
        io_error()
    if src.endswith(".old") and dst.endswith((".so", ".dll")) and plan not in ("error", "interrupt"):
        if plan == "restore-before":
            raise KeyboardInterrupt
        failed.append(src)
        io_error()
    if dst.endswith(".owfk-old"):
        if plan in ("aside-before", "twice"):
            if plan == "twice":
                os.replace = twice
            raise KeyboardInterrupt
        replace(src, dst)
        if plan == "aside-after":
            raise KeyboardInterrupt
        return
    return replace(src, dst)

def twice(src, dst):
    raise KeyboardInterrupt

def fake_lexists(path):
    if failed and str(path).endswith(".old"):
        if plan == "between" and not hasattr(fake_lexists, "done"):
            fake_lexists.done = True  # the first look after the failure: raised inside the handler of that file
            raise KeyboardInterrupt
        if plan == "in-report":
            fake_lexists.seen = getattr(fake_lexists, "seen", 0) + 1
            if fake_lexists.seen == 3:
                raise KeyboardInterrupt
    return lexists(path)

def fake_mkstemp(*a, **k):
    if failed and k.get("suffix") == ".owfk-old" and plan == "aside-mkstemp":
        raise KeyboardInterrupt
    return mkstemp(*a, **k)

os.replace, os.path.lexists, tempfile.mkstemp = fake_replace, fake_lexists, fake_mkstemp
runpy.run_path(script, run_name="__main__")
'''


results = []


def case(name, fn):
    try:
        ok, detail = fn()
    except BaseException as e:  # a crash in the tool or the test is a failure, not a stop
        ok, detail = False, f"{type(e).__name__}: {e}"
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {str(detail)[-500:]}"))


def run(*cmd):
    r = subprocess.run([sys.executable, "-I", *map(str, cmd)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return r.returncode, r.stdout + r.stderr


def build(out, *extra, version="0.1.0"):
    return run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", out, "--version", version, *extra)


def package(out):
    return os.path.join(out, "owsy.owvplugin.zip")


def docs_in(out):
    with zipfile.ZipFile(package(out)) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist() if n.lower().startswith(("license", "notice", "readme"))}


def rewrite(path, change):
    """The zip at `path` with change(entries) applied."""
    with zipfile.ZipFile(path) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    change(entries)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    tmp = tempfile.mkdtemp(prefix="owfk-pkg-")
    texts = {}
    for name in ("LICENSE", "NOTICE"):
        texts[name] = os.path.join(tmp, name)
        with open(texts[name], "w") as f:
            f.write("text of " + name)
    both = ("--doc", texts["LICENSE"], "--doc", texts["NOTICE"])
    want = {"LICENSE": "text of LICENSE", "NOTICE": "text of NOTICE"}
    first = os.path.join(tmp, "first")
    rc, o = build(first, *both)
    assert rc == 0, o

    def copy(name):
        out = os.path.join(tmp, name)
        shutil.copytree(first, out)
        return out

    def snapshot(out):
        return {n: read(os.path.join(out, n)) for n in sorted(os.listdir(out))}

    def kept():
        out = copy("kept")
        rc, o = build(out, version="0.2.0")
        return rc == 0 and docs_in(out) == want and run(CHECKPKG, package(out))[0] == 0, (rc, o, docs_in(out))
    case("a build at a new version keeps the license documents of its package", kept)

    def one_new():
        out, new = copy("onenew"), os.path.join(tmp, "new", "NOTICE")
        os.makedirs(os.path.dirname(new))
        with open(new, "w") as f:
            f.write("second notice")
        rc, o = build(out, "--doc", new, version="0.2.0")
        return rc == 0 and docs_in(out) == {"LICENSE": "text of LICENSE", "NOTICE": "second notice"}, (rc, o)
    case("a new document replaces the one of the same name; the others stay", one_new)

    def dropped():
        out = copy("dropped")
        rc, o = build(out, "--drop-docs", version="0.2.0")
        return rc == 0 and docs_in(out) == {} and "LICENSE" in o, (rc, o)
    case("--drop-docs removes them, and says which", dropped)

    def refused(name, change, *extra, names=("LICENSE", "NOTICE")):
        def fn():
            out = copy(name)
            change(out)
            before = snapshot(out)
            rc, o = build(out, *extra, version="0.2.0")
            ok = rc != 0 and all(n in o for n in names) and "--drop-docs" in o and "Traceback" not in o and snapshot(out) == before
            return ok, (rc, o)
        return fn

    def edit_package(out):
        rewrite(package(out), lambda e: e.update({"LICENSE": b"changed by hand"}))

    case("--overwrite of a package somebody changed stops before replacing and names its documents", refused("edited", edit_package, "--overwrite"))
    case("a package deleted while the manifest records documents: the build stops and names them", refused("gone", lambda out: os.remove(package(out))))

    def broken():
        def spoil(out):
            with open(package(out), "wb") as f:
                f.write(b"not a zip")
        return refused("broken", spoil, "--overwrite")()
    case("a package that cannot be read: the build stops and names the recorded documents", broken)

    def checker(name, change):
        def fn():
            out = copy(name)
            rewrite(package(out), change)
            rc, o = run(CHECKPKG, package(out))
            return rc == 1 and "LICENSE" in o and "Traceback" not in o, (rc, o)
        return fn

    case("check_package refuses a package whose LICENSE was removed", checker("removed", lambda e: e.pop("LICENSE")))
    case("check_package refuses a package whose LICENSE was changed", checker("changed", lambda e: e.update({"LICENSE": b"other"})))
    case("check_package refuses a LICENSE under another case of its name", checker("recased", lambda e: e.update({"license": e.pop("LICENSE")})))
    case("check_package refuses a document that was added next to the recorded ones", checker("added", lambda e: e.update({"README-LICENSE": b"x", "LICENSE-x": b"y"})))

    def unreadable(arguments, what):
        def fn():
            out = copy("unreadable-" + what)
            path = os.path.join(tmp, "locked-" + what, "LICENSE")
            os.makedirs(os.path.dirname(path))
            with open(path, "w") as f:
                f.write("x")
            os.chmod(path, 0)
            before = snapshot(out)
            rc, o = build(out, *arguments(path), version="0.2.0")
            os.chmod(path, 0o600)
            lines = [ln for ln in o.splitlines() if ln.strip()]
            return rc != 0 and len(lines) == 1 and "cannot read" in lines[0] and path in lines[0] and snapshot(out) == before, (rc, o)
        return fn

    if os.name == "nt" or os.geteuid() == 0:
        print("SKIP a license file that cannot be read (needs a POSIX account that is not root)")
    else:
        case("a license file that cannot be read: one sentence, non-zero exit, nothing changed", unreadable(lambda p: ("--doc", p), "doc"))

        def one_sentence(script, arguments, locked):
            def fn():
                os.chmod(locked, 0)
                rc, o = run(script, *arguments)
                os.chmod(locked, 0o600)
                return rc != 0 and "Traceback" not in o and "cannot read" in o, (rc, o)
            return fn

        data = os.path.join(tmp, "data.bin")
        with open(data, "wb") as f:
            f.write(b"x")
        probe = os.path.join(KIT, "skills", "waveform-format-analysis", "scripts", "probe.py")
        case("probe.py says in one sentence that it cannot read a file", one_sentence(probe, (data,), data))
        locked = copy("locked-lib")
        lib = glob.glob(os.path.join(locked, "libowsy.so"))[0]
        case("install_isolated.py says in one sentence that it cannot read the built library",
             one_sentence(os.path.join(SCRIPTS, "install_isolated.py"), (locked, "--id", "owsy", "--target", os.path.join(tmp, "never")), lib))

    safeio = load("owfk_safeio_pkg", os.path.join(SCRIPTS, "owfk_safeio.py"))

    def failing_replace(fail):
        real = os.replace

        def fake(src, dst):
            if fail(str(src), str(dst)):
                raise PermissionError(13, "Permission denied", str(dst))
            return real(src, dst)

        os.replace = fake
        return real

    def pair(name):
        d = os.path.join(tmp, name)
        os.makedirs(os.path.join(d, "work"))
        items = []
        for n in ("a", "b"):
            for path, text in ((os.path.join(d, n), "old " + n), (os.path.join(d, "work", n), "new " + n)):
                with open(path, "w") as f:
                    f.write(text)
            items.append((os.path.join(d, "work", n), os.path.join(d, n), dict(overwrite=True)))
        return d, items

    def old_copies(d, text):
        return [p for p in glob.glob(os.path.join(d, "**", "*"), recursive=True) + glob.glob(os.path.join(d, "**", ".*"), recursive=True)
                if os.path.isfile(p) and read(p) == text.encode()]

    def rollback(name, fail):
        def fn():
            d, items = pair(name)
            real = failing_replace(lambda src, dst: fail(d, src, dst))
            try:
                safeio.publish_all(items)
                return False, "no error"
            except safeio.Refused as e:
                message = str(e)
            finally:
                os.replace = real
            shutil.rmtree(os.path.join(d, "work"), ignore_errors=True)  # what a caller does next
            saved = old_copies(d, "old a")
            ok = "put back as it was" not in message and "NOT" in message and len(saved) == 1 and saved[0] in message
            return ok, (message, saved)
        return fn

    def b_and_restore_of_a(d, src, dst):  # the second file cannot be moved in, and the first cannot be moved back
        return (src == os.path.join(d, "work", "b")) or (dst == os.path.join(d, "a") and src != os.path.join(d, "work", "a"))

    case("a failed replace whose old file cannot be put back says so, keeps the copy and names it", rollback("noback", b_and_restore_of_a))

    def build_keeps_copy():
        out = copy("inprocess")
        lib = [n for n in os.listdir(out) if n.endswith((".so", ".dll"))][0]
        old = read(os.path.join(out, lib))
        mod = load("owfk_build_pkg", BUILD)

        def fail(src, dst):  # the manifest cannot be moved in, and nothing can be moved out of the work folder afterwards
            return (".owfk-build-" in src and src.endswith("manifest.json")) or (".owfk-build-" in src and dst.startswith(out) and (src.endswith(".old") or ".owfk-old" in dst))

        real = failing_replace(fail)
        said = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    mod.main([TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", out, "--version", "0.2.0"])
                    message = ""
                except SystemExit as e:
                    message = str(e.code)
        finally:
            os.replace = real
        saved = [p for p in glob.glob(os.path.join(out, "**", "*"), recursive=True) + glob.glob(os.path.join(out, ".*", "*"))
                 if os.path.isfile(p) and read(p) == old and os.path.basename(p) != lib]
        return bool(message) and "NOT" in message and bool(saved) and any(p in message for p in saved), (message, saved, said.getvalue())
    case("build.py does not delete the only copy of the old library when it cannot put it back", build_keeps_copy)

    def install_cannot_remove():
        inst = load("owfk_install_pkg", os.path.join(SCRIPTS, "install_isolated.py"))
        inst.loaded_library = lambda lib: None  # the load is not shown: the installation is taken back
        target = os.path.join(tmp, "installed")
        real = os.remove

        def no_remove(path, *a, **k):
            if str(path).startswith(target):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *a, **k)

        os.remove = no_remove
        said = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
                rc = inst.main([first, "--id", "owsy", "--target", target])
        finally:
            os.remove = real
        o = said.getvalue()
        return rc != 0 and "FAILED" in o and "owsy.owvplugin.json" in o and "as it was" not in o and "was removed" not in o, (rc, o)
    case("install_isolated does not say it removed what it could not remove", install_cannot_remove)

    driver = os.path.join(tmp, "faulty_build.py")  # build.py as it is run, with moves that fail: argv = plan, build.py, its arguments
    with open(driver, "w") as f:
        f.write(FAULTY)

    def state_of(out):
        """{relative path: bytes} of every file under `out`, hidden ones and work folders included."""
        return {os.path.relpath(os.path.join(d, n), out): read(os.path.join(d, n)) for d, _, names in os.walk(out) for n in names}

    def faulty(out, plan):
        return run(driver, plan, BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--out", out, "--version", "0.2.0")

    def only_copy(plan):
        def fn():
            out = copy("compound-" + plan)
            lib = glob.glob(os.path.join(out, "libowsy.so")) or glob.glob(os.path.join(out, "owsy.dll"))
            old = read(lib[0])
            rc, o = faulty(out, plan)
            now = state_of(out)
            holding = [os.path.join(out, rel) for rel, data in now.items() if data == old]
            named = [p for p in holding if p in o]
            empty = [rel for rel, data in now.items() if rel.endswith(".owfk-old") and not data]
            return rc != 0 and bool(named) and not empty, (rc, "holding", holding, "empty", empty, o[-700:])
        return fn

    for plan, when in (("aside-before", "before the backup is moved aside"), ("aside-after", "after the backup was moved aside"),
                       ("aside-mkstemp", "while a name for it is made"), ("restore-before", "before the failing move back"),
                       ("between", "between one file and the next"), ("twice", "twice"), ("in-report", "while what is left is looked up")):
        case(f"the old library survives a failed restore with Ctrl-C {when}, and the message says where it is", only_copy(plan))

    def normal():
        out = os.path.join(tmp, "normal")
        rc, o = build(out)
        rc2, o2 = build(out, version="0.2.0")
        names = sorted(os.listdir(out))
        return rc == 0 and rc2 == 0 and len(names) == 3 and not any(n.startswith(".") for n in names), (rc, rc2, names, o2[-300:])
    case("a build and a rebuild over it leave the library, the manifest and the package and nothing else", normal)

    def plain(plan, name):
        def fn():
            out = copy("plain-" + plan)
            before = state_of(out)
            rc, o = faulty(out, plan)
            return rc != 0 and state_of(out) == before and sorted(os.listdir(out)) == sorted(before) and "NOT put back" not in o, (rc, sorted(os.listdir(out)), o[-500:])
        case(name, fn)

    plain("error", "one failed move: everything is put back and nothing is left over")
    plain("interrupt", "Ctrl-C during the replace: everything is put back and nothing is left over")

    setup = load("owfk_check_setup", os.path.join(TESTS, "check_setup.py"))

    def said(fn):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = fn()
        return rc, out.getvalue()

    def names_skipped():
        setup.results[:], setup.skipped[:] = [True, True], []
        said(lambda: setup.skip("The window check", "Windows only"))
        rc, o = said(setup.finish)
        last = o.strip().splitlines()[-1]
        return rc == 0 and last.startswith("READY") and "all" not in last and "The window check" in last, (rc, o)
    case("check_setup names what was skipped and does not say that all passed", names_skipped)

    def skip_inside():
        setup.results[:], setup.skipped[:] = [], []
        _, o = said(lambda: setup.script_check("The tool tests", 0, "PASS a\nSKIP the harness (no gcc)\n1/1 passed\n"))
        rc, last = said(setup.finish)
        return ("PASS  The tool tests" not in o and "the harness (no gcc)" in o and "the harness (no gcc)" in last and "all" not in last), (o, last)
    case("a test script that skipped a part is not reported as passed", skip_inside)

    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, TESTS)
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
