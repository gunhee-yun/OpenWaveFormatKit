#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests for install_isolated.py: bad ids and unsafe targets are refused, nothing is written outside the scratch folder.

    python tests/test_install_isolated.py

Runs the script with HOME/USERPROFILE pointed at a scratch "home", so your real profile is never involved.
Symbolic-link and junction cases are SKIPped when the OS or your rights do not allow creating one.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("OWFK_KIT") or os.path.dirname(HERE)
SCRIPT = os.environ.get("OWFK_INSTALL") or os.path.join(os.path.dirname(HERE), "skills", "owv-native-reader", "scripts", "install_isolated.py")
sys.path.insert(0, HERE)
from owfk_ps import powershell_env  # noqa: E402


def link(src, dst):
    """Make dst a link to directory src; return False when that is not possible here."""
    try:
        os.symlink(src, dst, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", dst, src], capture_output=True)
        return r.returncode == 0
    return False


def main():
    results = []
    with tempfile.TemporaryDirectory(prefix="owfk-inst-") as tmp:
        home, build, outside = (os.path.join(tmp, d) for d in ("home", "build", "outside"))
        for d in (home, build, outside):
            os.makedirs(d)
        lib = "libdemo.so" if os.name != "nt" else "demo.dll"
        # a real library, built from the kit's template (the installer loads it to prove which file was loaded)
        bscript = os.path.join(KIT, "skills", "owv-native-reader", "scripts", "build.py")
        benv = None
        if os.name == "nt" and not shutil.which("cl"):
            spec = importlib.util.spec_from_file_location("buildmod", bscript)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            via = m.find_vcvars()
            benv = m.vcvars_env(via) if via and via[0] else None
        r = subprocess.run([sys.executable, "-I", bscript, os.path.join(KIT, "skills", "owv-native-reader", "assets", "reader_template.c"),
                            "--id", "demo", "--ext", ".demo", "--out", build], capture_output=True, text=True, env=benv, timeout=600)
        if r.returncode != 0:
            print("FAIL the example reader does not build:", (r.stdout + r.stderr)[-300:])
            return 1
        fake = os.path.join(tmp, "fake")  # bytes that are no library at all
        os.makedirs(fake)
        with open(os.path.join(fake, lib), "wb") as f:
            f.write(b"not a real library")
        with open(os.path.join(fake, "demo.owvplugin.json"), "w") as f:
            json.dump({"id": "demo", "library": {"windows": "demo.dll", "linux": "libdemo.so"}}, f)
        env = dict(os.environ, HOME=home, USERPROFILE=home)

        def run(*args):
            r = subprocess.run([sys.executable, "-I", SCRIPT, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60)
            return r.returncode, r.stdout + r.stderr

        def case(name, ok, detail=""):
            results.append(ok)
            print("PASS" if ok else "FAIL", name, "" if ok else "-> " + detail[-300:])

        n = 0

        def tree(path):
            return sorted(os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs)

        def target():
            nonlocal n
            n += 1
            return os.path.join(tmp, f"scratch{n}")

        t0 = target()
        rc, o = run(build, "--id", "demo", "--target", t0)
        digest = hashlib.sha256(open(os.path.join(build, lib), "rb").read()).hexdigest()
        full = os.path.realpath(os.path.join(t0, "plugins", "demo", lib))
        case("a normal install works", rc == 0 and "installed into" in o, o)
        case("it prints the full path of the library that was loaded and its SHA-256, equal to the built one",
             digest in o and "verified" in o and full.lower() in o.lower(), o)
        before = tree(t0)
        stamp = [open(f, "rb").read() for f in before]
        rc, o = run(build, "--id", "demo", "--target", t0)
        case("a target that already holds plugins is refused with a list of what is there, and nothing in it changes",
             rc != 0 and "not empty" in o and "plugins" in o and tree(t0) == before and [open(f, "rb").read() for f in before] == stamp, o)
        # a folder with a letter the output's code page does not have (a pipe on Korean Windows is cp949): what is printed must paste
        t = os.path.join(tmp, "scratch-caf\u00e9 \U0001f600 it's \u2019q")
        r = subprocess.run([sys.executable, SCRIPT, build, "--id", "demo", "--target", t], capture_output=True, env=dict(env, PYTHONIOENCODING="cp949", PYTHONUTF8="0"), timeout=60)
        o = r.stdout.decode("cp949", "replace")
        lines = [ln.strip() for ln in o.splitlines() if ln.startswith(("  $env:", "  export "))]
        base = os.path.realpath(t)
        home_t = os.path.join(base, "home")
        if os.name == "nt":
            names = ("USERPROFILE", "APPDATA", "LOCALAPPDATA", "OPENWAVEVIEWER_PLUGIN_DIR")
            want = "|".join((home_t, os.path.join(home_t, "AppData", "Roaming"), os.path.join(home_t, "AppData", "Local"), os.path.join(base, "plugins")))
            show = "; [int[]][char[]]((" + ", ".join("$env:" + n for n in names) + ") -join '|') -join ','"
            p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "; ".join(lines) + show], capture_output=True, text=True,
                               timeout=60, env=powershell_env(tmp))
            units = want.encode("utf-16-le")
            got_ok = p.stdout.strip() == ",".join(str(units[i] | units[i + 1] << 8) for i in range(0, len(units), 2))
        else:
            want = "|".join((home_t, os.path.join(home_t, ".config"), os.path.join(base, "plugins")))
            show = "\nprintf '%s|%s|%s' \"$HOME\" \"$XDG_CONFIG_HOME\" \"$OPENWAVEVIEWER_PLUGIN_DIR\""
            p = subprocess.run(["sh", "-c", "\n".join(lines) + show], capture_output=True, timeout=60)
            got_ok = p.stdout == os.fsencode(want)
        case("on a cp949 pipe the printed commands still name the real folder when pasted", r.returncode == 0 and got_ok, o + str(p.stdout))
        case("and the output says what a \\x or \\u in a printed path stands for", "cannot show" in o, o)

        t = target()
        rc, o = run(fake, "--id", "demo", "--target", t)
        case("a library that cannot be loaded is not reported as verified (exit 1)", rc == 1 and "NOT VERIFIED" in o and "verified:" not in o, o)
        t = target()
        os.makedirs(t)
        open(os.path.join(t, "keep.txt"), "w").write("mine")
        rc, o = run(build, "--id", "demo", "--target", t)
        case("a target folder holding any file is refused and the file is kept", rc != 0 and open(os.path.join(t, "keep.txt")).read() == "mine" and "keep.txt" in o, o)
        for bad in ("../x", "a/b", "A", "demo ", "", "con", "NUL", "x" * 49, "a.b", "-rf"):
            t = target()
            rc, o = run(build, "--id", bad, "--target", t)
            case(f"id {bad!r} is refused and nothing is created", rc != 0 and not os.path.exists(t), o)
        for what, t in (("the home folder", home), ("a parent of home", tmp), ("OWV's real settings", os.path.join(home, ".openwaveviewer", "x")),
                        ("the build folder", build), ("a folder inside the build folder", os.path.join(build, "sub"))):
            rc, o = run(build, "--id", "demo", "--target", t)
            case(f"target {what} is refused", rc != 0 and not os.path.exists(os.path.join(t, "plugins")), o)

        t = target()
        os.makedirs(t)
        if link(outside, os.path.join(t, "plugins")):
            rc, o = run(build, "--id", "demo", "--target", t)
            case("a plugins folder that is a link to outside is refused; nothing lands outside", rc != 0 and not tree(outside), o)
        else:
            print("SKIP link-to-outside (cannot create a link here)")
        t = target()
        os.makedirs(os.path.join(t, "plugins"))
        if link(outside, os.path.join(t, "plugins", "demo")):
            rc, o = run(build, "--id", "demo", "--target", t)
            case("a plugin folder that is a link to outside is refused", rc != 0 and not tree(outside), o)
        else:
            print("SKIP link-to-outside (second case)")
        t = target()
        os.makedirs(os.path.join(t, "plugins", "demo"))
        if link(outside, os.path.join(t, "home")):
            rc, o = run(build, "--id", "demo", "--target", t)
            case("a home folder that is a link to outside is refused", rc != 0 and not tree(outside), o)
        else:
            print("SKIP link-to-outside (third case)")
        t = target()
        os.makedirs(os.path.join(t, "plugins", "demo"))
        victim = os.path.join(outside, "victim.txt")
        with open(victim, "w") as f:
            f.write("keep me")
        try:
            os.symlink(victim, os.path.join(t, "plugins", "demo", "demo.owvplugin.json"))
            made = True
        except (OSError, NotImplementedError):
            made = False
        if made:
            rc, o = run(build, "--id", "demo", "--target", t)
            case("a manifest destination that is a symlink to a file outside is refused and not overwritten",
                 rc != 0 and open(victim).read() == "keep me", o)
        else:
            print("SKIP file-symlink (cannot create a file symlink here)")
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
