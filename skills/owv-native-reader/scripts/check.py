#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the OpenWaveViewer (OWV) native-plugin conformance checker on your plugin. Needs an OWV source tree.

    python check.py MANIFEST.owvplugin.json [SAMPLE ...] --owv PATH_TO_OWV [--python PYTHON] [--timeout S]

--owv     folder that contains the `openwaveviewer` Python package (an OWV checkout or unpacked release)
SAMPLE files must be VALID files of your format (the checker builds its own damaged copies).
--python  interpreter that has numpy installed (default: the one running this script)

It runs `python -m openwaveviewer.native.check` in a child process with PYTHONPATH pointing at --owv and prints
that output plus a short summary. The checker loads your library; run it only on a library you built yourself.

What a pass means: the plugin follows the ABI contract (codes, struct sizes, copy-out, splitting reads, names,
clean handling of truncated and bit-flipped copies of the samples you pass). It does NOT mean the values are right for the format:
compare them yourself (compare.py). It loads the library itself, so it needs no approval, and a pass approves nothing: in OWV the person
still approves the reader in Settings > Reader Manager. Exit code: 0 = no failing check, 1 = failing checks, 2 = could not run.
"""
import argparse
import os
import subprocess
import sys


def seconds(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number")
    if not 0 < v <= 86400:
        raise argparse.ArgumentTypeError(f"{text!r} must be a number of seconds above 0 and up to 86400")
    return v


READER_WARNING = ("warning: a reader is native code with your user rights: it can read, change or delete your files and send data out.\n"
                  "No sandbox. Run only one built from source you read, or checked and from a source you trust; a SHA-256 match is not safety.")


def main(argv=None):
    for st in (sys.stdout, sys.stderr):  # a name the console code page cannot show must not stop the run
        if hasattr(st, "reconfigure"):
            st.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("manifest")
    ap.add_argument("samples", nargs="*")
    ap.add_argument("--owv", required=True)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--timeout", type=seconds, default=600.0)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not os.path.isdir(os.path.join(a.owv, "openwaveviewer")):
        print(f"check: no 'openwaveviewer' folder in {a.owv}", file=sys.stderr)
        return 2
    env = dict(os.environ, PYTHONPATH=a.owv, PYTHONDONTWRITEBYTECODE="1")  # nothing is written into the OWV folder, no __pycache__
    cmd = [a.python, "-m", "openwaveviewer.native.check", os.path.abspath(a.manifest),
           *[os.path.abspath(s) for s in a.samples], "--timeout", str(a.timeout)]
    print(READER_WARNING, file=sys.stderr, flush=True)
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=a.timeout + 60)
    except subprocess.TimeoutExpired:
        print("check: checker did not finish in time", file=sys.stderr)
        return 2
    except OSError as e:  # for example --python names a program that does not exist
        print(f"check: cannot run {a.python}: {e}", file=sys.stderr)
        return 2
    lines = r.stdout.splitlines()
    print("\n".join(lines))
    if r.returncode == 2 or (r.returncode and not lines):
        print(r.stderr[-1500:], file=sys.stderr)
        return 2
    n = {k: sum(1 for ln in lines if ln.startswith(k + " ")) for k in ("PASS", "FAIL", "NOTE")}
    print(f"\nsummary: {n['PASS']} PASS, {n['FAIL']} FAIL, {n['NOTE']} NOTE (checker exit {r.returncode})")
    if n["PASS"] == 0:
        print("check: the checker reported no passing check at all; is --owv a complete OWV folder?", file=sys.stderr)
        return 2
    if not a.samples:
        print("check: no SAMPLE files were given, so only the checks that need no file ran", file=sys.stderr)
    for ln in lines:
        if ln.startswith("FAIL "):
            print("  " + ln)
    return 0 if r.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
