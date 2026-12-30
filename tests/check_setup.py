#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that this computer is ready to use OWFK. Python standard library only.

    python tests/check_setup.py [--owv OWV_FOLDER [--python PYTHON_WITH_NUMPY]] [--keep]

It builds a reader for the small sample format in examples/synth, reads the sample waveforms and compares every
value, feeds it damaged files, and runs the self-tests of the tools. Every line says PASS, FAIL or SKIP; the last line says
whether you are ready and names what was not run. Exit code 0 = ready (no check failed).

--owv   optional: a folder that contains the `openwaveviewer` package (an OpenWaveViewer checkout or unpacked release).
        Adds the OWV plugin checker and a real open of the sample files by OWV.
--keep  keep the temporary folder (printed at the end) instead of deleting it.
Everything is built in a temporary folder; nothing else is written.
"""
import argparse
import atexit
import ctypes
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

KIT = os.environ.get("OWFK_KIT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SK = os.path.join(KIT, "skills")
GEN = os.path.join(KIT, "examples", "synth", "gen_synth.py")
SAMPLE = os.path.join(KIT, "examples", "synth", "sample")
BUILD = os.path.join(SK, "owv-native-reader", "scripts", "build.py")
DUMP = os.path.join(SK, "owv-native-reader", "scripts", "dump.py")
CHECK = os.path.join(SK, "owv-native-reader", "scripts", "check.py")
COMPARE = os.path.join(SK, "waveform-reader-builder", "scripts", "compare.py")
INSTALL = os.path.join(SK, "owv-native-reader", "scripts", "install_isolated.py")
PROBE = os.path.join(SK, "waveform-format-analysis", "scripts", "probe.py")
TEMPLATE = os.path.join(SK, "owv-native-reader", "assets", "reader_template.c")
TESTS = os.path.dirname(os.path.abspath(__file__))
HOSTDUMP = os.path.join(TESTS, "host_dump.py")
sys.path.insert(0, TESTS)
from owfk_ps import powershell_env  # noqa: E402

results = []
skipped = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + name, flush=True)
    if not ok and detail:
        print("      " + str(detail).strip().replace("\n", "\n      ")[-700:], flush=True)


def skip(name, why):
    skipped.append(f"{name} ({why})")
    print(f"SKIP  {name} ({why})", flush=True)


def script_check(name, rc, output):
    """The result line of one test script: a script that passed but left a part out is not called passed."""
    left = [ln[4:].strip() for ln in output.splitlines() if ln.startswith("SKIP")]
    if rc == 0 and left:
        skip(name, "the rest of this check passed; not run: " + "; ".join(left))
    else:
        check(name, rc == 0, "\n".join(ln for ln in output.splitlines() if ln.startswith("FAIL"))[-600:] or output)


def run(*cmd, env=None):
    r = subprocess.run([sys.executable, "-I", *map(str, cmd)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env)
    return r.returncode, r.stdout + r.stderr


def read(p):
    with open(p, "rb") as f:
        return f.read()


def refused_cleanly(host_message, plugin_message):
    """True when OWV's refusal text is the plugin's own message or "unrecognized" (a crash gives 'access violation' or an exception)."""
    low = host_message.lower()
    if any(w in low for w in ("access violation", "exception", "crash", "died", "terminated")):
        return False
    if "unrecognized waveform format" in low:  # the reader's sniff declined the file, so OWV never opened it
        return True
    return bool(plugin_message) and host_message.endswith(plugin_message)


def lib_info(lib):
    """(id, extensions) as the library itself reports them."""
    class Info(ctypes.Structure):
        _fields_ = [("struct_size", ctypes.c_uint32), ("abi_version", ctypes.c_uint32), ("capabilities", ctypes.c_uint32),
                    ("reserved", ctypes.c_uint32), ("id", ctypes.c_char * 64), ("name", ctypes.c_char * 64),
                    ("version", ctypes.c_char * 32), ("license", ctypes.c_char * 64), ("extensions", ctypes.c_char * 128)]
    i = Info()
    i.struct_size = ctypes.sizeof(Info)
    ctypes.CDLL(os.path.abspath(lib)).owv_get_info(ctypes.byref(i))
    return i.id.decode(), i.extensions.decode()


def built(out_dir, id_):
    return [p for p in glob.glob(os.path.join(out_dir, "*" + id_ + ".*")) if p.endswith((".dll", ".so"))]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owv", help="OWV folder (optional): adds the OWV plugin checker and a real open by OWV")
    ap.add_argument("--python", default=sys.executable, help="Python with numpy, used for the OWV parts")
    ap.add_argument("--keep", action="store_true", help="keep the temporary folder")
    a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="owfk-check-")
    if a.keep:
        print("temporary folder:", tmp)
    else:
        atexit.register(shutil.rmtree, tmp, True)
    print("OWFK setup check. It takes a few minutes: it builds and runs a C reader several times.\n", flush=True)
    gen_dir, out_dir = os.path.join(tmp, "sample"), os.path.join(tmp, "build")

    rc, o = run(GEN, gen_dir)
    same = rc == 0 and all(read(os.path.join(gen_dir, os.path.relpath(p, SAMPLE))) == read(p)
                           for p in glob.glob(os.path.join(SAMPLE, "**", "*.*"), recursive=True))
    check("The sample waveform files can be generated and match the ones in examples/synth", same, o)

    rc, o = run(PROBE, os.path.join(SAMPLE, "basic.owsy"))
    check("The probe tool looks into a sample file (it finds the OWSY signature)", rc == 0 and "OWSY" in o, o)

    rc, o = run(BUILD, TEMPLATE, "--id", "owsy", "--ext", ".owsy", "--name", "OWSY example reader", "--out", out_dir)
    lib = built(out_dir, "owsy")
    check("A C compiler builds the example reader", rc == 0 and len(lib) == 1, o)
    if not lib:
        print("\n      Install a C compiler (Visual Studio Build Tools with the C++ workload, or gcc) and run this again.")
        return finish()
    manifest = os.path.join(out_dir, "owsy.owvplugin.json")

    for f, exp in (("basic", "basic"), ("chunked", "basic"), ("empty", "empty")):
        act = os.path.join(tmp, f + ".actual.jsonl")
        rc, o = run(DUMP, lib[0], os.path.join(SAMPLE, f + ".owsy"), "--out", act)
        rc2, o2 = run(COMPARE, os.path.join(SAMPLE, exp + ".expected.jsonl"), act)
        check(f"The reader reads {f}.owsy and every value matches the expected values", rc == 0 and rc2 == 0, o + o2)

    rc, o = run(COMPARE, os.path.join(SAMPLE, "basic.csv"), os.path.join(tmp, "basic.actual.jsonl"))
    check("No point of a CSV export of the sample contradicts the reader (CONSISTENT, exit 3: a quick check, not a proof)", rc == 3 and "RESULT: CONSISTENT" in o, o)

    rc, small = run(DUMP, lib[0], os.path.join(SAMPLE, "basic.owsy"), "--chunk", "1", "--no-data")
    rc2, big = run(DUMP, lib[0], os.path.join(SAMPLE, "basic.owsy"), "--chunk", "65536", "--no-data")
    check("The result does not depend on how the reads are split", rc == 0 and rc2 == 0 and small == big)

    want = json.load(open(os.path.join(SAMPLE, "bad", "expected_status.json")))
    plugin_msgs, bad_ones = {}, []
    for name, codes in sorted(want.items()):
        act = os.path.join(tmp, name + ".jsonl")  # one new file per damaged input: a refusal never replaces an existing file
        rc, o = run(DUMP, lib[0], os.path.join(SAMPLE, "bad", name), "--out", act)
        rc2, o2 = run(COMPARE, "--expect-error", ",".join(codes), act, os.path.join(SAMPLE, "bad", name), lib[0])  # the record is checked against its input and the library
        try:
            plugin_msgs[name] = json.loads(read(act).decode("utf-8").splitlines()[0]).get("message", "")
        except (ValueError, IndexError):
            plugin_msgs[name] = ""
        if not (rc == 3 and rc2 == 0):
            bad_ones.append(f"{name}: {(o + o2).strip()[-200:]}")
    check(f"The reader refuses all {len(want)} damaged sample files cleanly (none crashes or is read as valid)", not bad_ones, "\n".join(bad_ones))

    wrong = os.path.join(tmp, "wrong.actual.jsonl")  # a reader that is off by 1e-12 in one sample
    lines = read(os.path.join(tmp, "basic.actual.jsonl")).decode("utf-8").split("\n")
    rec = json.loads(lines[2])
    rec["data"][5][1] += 1e-12
    rec["sha256"] = "0" * 64
    lines[2] = json.dumps(rec, separators=(",", ":"))
    with open(wrong, "w", newline="\n", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    rc, o = run(COMPARE, os.path.join(SAMPLE, "basic.expected.jsonl"), wrong)
    check("The compare tool notices a value that is wrong by 1e-12 and names the sample", rc == 1 and "sample 5" in o, o)

    for t, what in (("test_compare.py", "The compare tool rejects doctored, duplicated and malformed output"),
                    ("test_compare_csv.py", "The compare tool checks a CSV export: a wrong or missing signal is DIFFERENT, a reader that is right is CONSISTENT"),
                    ("test_compare_prop.py", "Thousands of generated CSV exports: the right reader is never DIFFERENT, a reader that is provably wrong at a CSV point always is"),
                    ("test_readme.py", "The example result lines in the README are what the compare tool prints"),
                    ("test_install_isolated.py", "The install tool refuses bad names, unsafe folders and links to outside"),
                    ("test_protect.py", "A failed, refused or killed run of any tool leaves the user's files byte-identical; no Python 3.9+ feature is used"),
                    ("test_tools.py", "The tools work in folders with spaces, & and % in the name, with non-ASCII names, and in a new format name"),
                    ("test_agent_tools.py", "Views, largest differences, damaged copies, the ASan harness, long names and the packed example work"),
                    ("test_steps.py", "Every step number in the skills points at the step whose title stands beside it"),
                    ("test_package.py", "A package keeps its license documents, and a replace that cannot be undone says so")):
        rc, o = run(os.path.join(TESTS, t), env=dict(os.environ, OWFK_KIT=KIT))
        script_check(what, rc, o)

    if os.name == "nt" and shutil.which("powershell"):
        pact = os.path.join(tmp, "ps.actual.jsonl")
        ps = (f"& '{sys.executable}' '{DUMP}' '{lib[0]}' '{os.path.join(SAMPLE, 'basic.owsy')}' --out '{pact}'; "
              f"if ($LASTEXITCODE -ne 0) {{ exit 10 }}; & '{sys.executable}' '{COMPARE}' '{os.path.join(SAMPLE, 'basic.expected.jsonl')}' '{pact}'; exit $LASTEXITCODE")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=powershell_env(tmp))
        check("The dump and compare steps work when typed in Windows PowerShell", r.returncode == 0 and "RESULT: MATCH" in r.stdout, r.stdout + r.stderr)
    else:
        skip("The dump and compare steps in Windows PowerShell", "Windows only")

    if a.owv:
        owv_part(a, tmp, lib, manifest, out_dir, want, plugin_msgs)
    else:
        skip("OWV plugin checker and a real open by OWV", "optional: add --owv <OWV folder>")
    return finish(bool(a.owv))


def owv_part(a, tmp, lib, manifest, out_dir, want, plugin_msgs):
    checker_home = os.path.join(tmp, "checker-home")  # OWV's checker writes a log under the home folder when something is wrong
    os.makedirs(checker_home)
    checker_env = throwaway_env(a.owv, checker_home)
    cmd = [CHECK, manifest, os.path.join(SAMPLE, "basic.owsy"), os.path.join(SAMPLE, "chunked.owsy"),
           os.path.join(SAMPLE, "empty.owsy"), "--owv", a.owv, "--python", a.python]
    rc, o = run(*cmd, env=checker_env)
    last = [ln for ln in o.splitlines() if ln.startswith("summary")]
    check("OWV's plugin checker finds nothing wrong with the example reader" + (f" ({last[0][9:]})" if last else ""), rc == 0, o[-600:])

    # a reader for another format name and extension, built the way skills/owv-native-reader/SKILL.md says
    new_dir = os.path.join(tmp, "newname")
    rc, o = run(BUILD, TEMPLATE, "--id", "myfmt", "--ext", ".myf", "--out", new_dir)
    sample = os.path.join(tmp, "file.myf")
    shutil.copy(os.path.join(SAMPLE, "basic.owsy"), sample)
    rc2, o2 = run(CHECK, os.path.join(new_dir, "myfmt.owvplugin.json"), sample, "--owv", a.owv, "--python", a.python, env=checker_env)
    check("OWV's plugin checker also passes a reader built under a new name and extension (myfmt, .myf)", rc == 0 and rc2 == 0, o + o2[-500:])

    scratch = os.path.join(tmp, "scratch")
    rc, o = run(INSTALL, out_dir, "--id", "owsy", "--target", scratch)
    check("The reader installs into a separate test folder", rc == 0, o)
    home = os.path.join(scratch, "home")
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, "owfk-throwaway"), "w") as fh:  # host_dump.py opens OWV nowhere else
        fh.write("made by check_setup.py\n")
    env = throwaway_env(a.owv, home, OPENWAVEVIEWER_PLUGIN_DIR=os.path.join(scratch, "plugins"))
    installed = os.path.join(scratch, "plugins", "owsy", "owsy.owvplugin.json")  # the one reader that is approved

    def host(path):
        r = subprocess.run([a.python, HOSTDUMP, path, "--approve", installed], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env)
        return r.returncode, r.stdout + r.stderr[-400:]

    for f, exp in (("basic", "basic"), ("chunked", "basic"), ("empty", "empty")):
        rc, o = host(os.path.join(SAMPLE, f + ".owsy"))
        act = os.path.join(tmp, f + ".host.jsonl")
        with open(act, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(o)
        rc2, o2 = run(COMPARE, os.path.join(SAMPLE, exp + ".expected.jsonl"), act)
        check(f"OWV opens {f}.owsy through the installed reader and the values match", rc == 0 and rc2 == 0, o if rc == 2 else o2)
    bad_ones = []
    for n in sorted(want):
        rc, o = host(os.path.join(SAMPLE, "bad", n))
        try:
            msg = json.loads(o.splitlines()[0]).get("message", "")
        except (ValueError, IndexError):
            msg = o
        if rc != 3 or not refused_cleanly(msg, plugin_msgs.get(n, "")):
            bad_ones.append(f"{n}: rc={rc} {msg[:150]}")
    check(f"OWV refuses all {len(want)} damaged sample files with the reader's own message (no crash)", not bad_ones, "\n".join(bad_ones))


def throwaway_env(owv, home, **more):
    """The environment for every run of OWV's code: a home of this run only, and none of your OWV settings."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("OWV_", "OPENWAVEVIEWER_"))}
    env.update(PYTHONPATH=owv, HOME=home, USERPROFILE=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
               XDG_CACHE_HOME=os.path.join(home, ".cache"), XDG_DATA_HOME=os.path.join(home, ".local", "share"),
               APPDATA=os.path.join(home, "AppData", "Roaming"), LOCALAPPDATA=os.path.join(home, "AppData", "Local"),
               OWFK_REAL_HOME=os.path.expanduser("~"), **more)
    return env


def finish(owv=False):
    n, bad = len(results), results.count(False)
    print()
    if bad:
        print(f"NOT READY: {bad} of {n} checks failed (marked FAIL above). docs/install.md and the skills' "
              "references/troubleshooting.md list the usual causes.")
        return 1
    if skipped:
        print(f"READY: {n} checks passed. NOT run, so not passed: {'; '.join(skipped)}.")
    else:
        print(f"READY: all {n} checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
