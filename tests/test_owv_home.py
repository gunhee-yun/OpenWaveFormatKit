#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The OWV part of the setup check never writes to a person's home folder.

    python tests/test_owv_home.py                      the refusals of host_dump.py (no OWV needed)
    OWFK_OWV=<OWV folder> [OWFK_PYTHON=<python>] python tests/test_owv_home.py
                                                       also runs check_setup.py --owv with a stand-in home and compares it

A stand-in home with OWV settings and approvals in it stands for the person's home. Exit 0 = all pass.
"""
import atexit
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
HOSTDUMP = os.path.join(TESTS, "host_dump.py")
results = []


def case(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {str(detail)[-900:]}"), flush=True)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def snapshot(top):
    """Every folder, link and file under top, with content and time of change."""
    seen = {}
    for folder, dirs, files in os.walk(top):
        for name in dirs + files:
            p = os.path.join(folder, name)
            what = os.readlink(p) if os.path.islink(p) else ""
            if name in files and not os.path.islink(p):
                with open(p, "rb") as f:
                    what = hashlib.sha256(f.read()).hexdigest()
            seen[os.path.relpath(p, top)] = (what, os.lstat(p).st_mtime_ns)
    return seen


def stand_in(top):
    for name, text in (("readers/approvals.json", '{"mine": {"versions": {}}}'), ("settings.json", '{"a": 1}'),
                       ("plugins/mine/mine.owvplugin.json", "{}"), ("plugins.log", "old line\n")):
        put(os.path.join(top, ".openwaveviewer", name), text)
    return top


def main():
    tmp = tempfile.mkdtemp(prefix="owfk-home-")
    atexit.register(shutil.rmtree, tmp, True)
    real = stand_in(os.path.join(tmp, "person"))
    run_dir = os.path.join(tmp, "run")
    home, plugins = os.path.join(run_dir, "home"), os.path.join(run_dir, "plugins")
    os.makedirs(home)
    os.makedirs(plugins)
    before = snapshot(real)

    def host(home_, real_=real, plugins_=plugins, *more):
        env = dict(os.environ, HOME=home_, USERPROFILE=home_, OWFK_REAL_HOME=real_, OPENWAVEVIEWER_PLUGIN_DIR=plugins_, PYTHONPATH="")
        r = subprocess.run([sys.executable, HOSTDUMP, "x.owsy", *more], capture_output=True, text=True, env=env, errors="replace")
        return r.returncode, r.stderr

    def refused(name, why, rc_err):
        rc, err = rc_err
        case(name, rc == 2 and "refused" in err and why in err, (rc, err))

    refused("the person's home is refused", "real home", host(real))
    put(os.path.join(real, "owfk-throwaway"), "")
    before = snapshot(real)
    refused("the person's home is refused even with the throw-away mark in it", "real home", host(real))
    refused("a home without the mark is refused", "not a throw-away home", host(home))
    put(os.path.join(home, "owfk-throwaway"), "")
    refused("a plugin folder elsewhere is refused", "PLUGIN_DIR", host(home, plugins_=os.path.join(real, ".openwaveviewer", "plugins")))
    refused("approving a manifest outside the throw-away plugin folder is refused", "not in the throw-away plugin folder",
            host(home, real, plugins, "--approve", os.path.join(real, ".openwaveviewer", "plugins", "mine", "mine.owvplugin.json")))
    if os.name != "nt":
        os.symlink(os.path.join(real, ".openwaveviewer"), os.path.join(home, ".openwaveviewer"))
        refused("a throw-away home whose OWV folder links to the person's is refused", "real home", host(home))
        os.remove(os.path.join(home, ".openwaveviewer"))

    # the account's own home, whatever HOME says: asked from the module, so that nothing is written there
    spec = importlib.util.spec_from_file_location("host_dump", HOSTDUMP)
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(mod)
    old = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "OWFK_REAL_HOME")}
    try:
        os.environ.pop("OWFK_REAL_HOME", None)
        os.environ["HOME"] = os.environ["USERPROFILE"] = mod.account_home()
        case("this account's recorded home is refused without any other hint", "real home" in (mod.refusal() or ""), mod.refusal())
    finally:
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    case("after all refusals the stand-in home is unchanged", snapshot(real) == before, sorted(set(snapshot(real).items()) ^ set(before.items())))

    spec = importlib.util.spec_from_file_location("check_setup", os.path.join(TESTS, "check_setup.py"))
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    own = os.path.join(tmp, "setup-run")
    env = setup.powershell_env(own) if hasattr(setup, "powershell_env") else {}
    case("check_setup.py gives PowerShell a home inside its own temporary folder (PowerShell makes AppData folders in the home it is given)",
         all(env.get(k, "").startswith(own + os.sep) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")), env and {k: env.get(k) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")})

    owv = os.environ.get("OWFK_OWV")
    if not owv:
        print("SKIP the full check with a stand-in home (set OWFK_OWV to an OWV folder)")
    else:
        env = dict(os.environ, HOME=real, USERPROFILE=real)
        env.pop("OWFK_OWV")
        r = subprocess.run([sys.executable, os.path.join(TESTS, "check_setup.py"), "--owv", os.path.abspath(owv), "--python",
                            os.environ.get("OWFK_PYTHON", sys.executable)], capture_output=True, text=True, env=env, errors="replace")
        case("check_setup.py --owv passes with the stand-in as the person's home", r.returncode == 0 and "READY: all " in r.stdout and "FAIL  " not in r.stdout, r.stdout + r.stderr)  # the count differs by system
        after = snapshot(real)
        case("and it leaves that home exactly as it was", after == before, sorted(set(after.items()) ^ set(before.items()))[:8])

    print(f"\n{results.count(True)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
