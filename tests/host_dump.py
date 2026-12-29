# SPDX-License-Identifier: Apache-2.0
"""Open a file through the real OWV host (plugin discovery, helper process, reader manager) and print canonical JSONL.

    python host_dump.py FILE [--approve MANIFEST]     # needs numpy, OWV on PYTHONPATH

Used by check_setup.py with --owv. Not a skill script: it depends on OWV internals (openwaveviewer.readers.manager,
openwaveviewer.native.names, .plugin and .userpkg), which may change between OWV versions. Only analog signals.

It runs only in a throw-away OWV profile that check_setup.py made: a home folder holding the file owfk-throwaway, with the
plugin folder (OPENWAVEVIEWER_PLUGIN_DIR) next to it. Anywhere else, and always in your real home, it exits 2 and does nothing.

A newer OWV loads a reader from a plugin folder only after the person approved it in Settings > Reader Manager. --approve
records that approval for the one manifest named, in the throw-away profile, so that the check can open a file. It is never a
way to approve a reader for yourself. An OWV from before approvals needs none.
"""
import hashlib
import json
import os
import struct
import sys
from pathlib import Path

MARK = "owfk-throwaway"  # check_setup.py puts this file into the home folder it makes


def account_home():
    """The home folder of this account as the system records it: HOME and USERPROFILE do not change it."""
    if os.name != "nt":
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir
    import ctypes
    from ctypes import wintypes
    kernel32, advapi32, userenv = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32"), ctypes.WinDLL("userenv")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    userenv.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    token, buf = wintypes.HANDLE(), ctypes.create_unicode_buffer(32768)
    size = wintypes.DWORD(len(buf))
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise OSError("cannot read this account's home folder")
    try:
        if not userenv.GetUserProfileDirectoryW(token, buf, ctypes.byref(size)):
            raise OSError("cannot read this account's home folder")
    finally:
        kernel32.CloseHandle(token)
    return buf.value


def same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def refusal():
    """Why OWV must not be started here, or None. OWV writes under <home>/.openwaveviewer."""
    home = Path.home()  # what OWV itself uses
    owv = home / ".openwaveviewer"
    for real in (account_home(), os.environ.get("OWFK_REAL_HOME")):  # the second: what HOME was when check_setup.py started
        if real and (same(home, real) or same(owv, os.path.join(real, ".openwaveviewer"))):
            return f"{owv} belongs to your real home"
    if not (home / MARK).is_file():
        return f"{home} is not a throw-away home made by check_setup.py (no {MARK} file)"
    if os.path.lexists(owv) and not same(owv, os.path.join(os.path.realpath(home), ".openwaveviewer")):
        return f"{owv} is a link to another folder"
    plugins = os.environ.get("OPENWAVEVIEWER_PLUGIN_DIR", "")
    if not plugins or os.pathsep in plugins or not same(os.path.dirname(os.path.abspath(plugins)), home.parent):
        return "OPENWAVEVIEWER_PLUGIN_DIR is not the one plugin folder next to that home"
    return None


def approve(manifest):
    """The approval of exactly this manifest, in the throw-away profile. Nothing to do in an OWV without approvals."""
    from openwaveviewer.native import plugin
    try:
        from openwaveviewer.native import userpkg
    except ImportError:
        return
    if hasattr(userpkg, "approve_in_place"):
        userpkg.approve_in_place(plugin.load_manifest(Path(manifest)))


def main(path, manifest=None):
    why = refusal()
    if not why and manifest and not os.path.realpath(manifest).startswith(os.path.realpath(os.environ["OPENWAVEVIEWER_PLUGIN_DIR"]) + os.sep):
        why = f"{manifest} is not in the throw-away plugin folder"
    if why:
        print(f"host_dump: refused, nothing was opened or written: {why}", file=sys.stderr)
        return 2
    import numpy as np
    from openwaveviewer.native.names import split_name
    if manifest:
        approve(manifest)
    from openwaveviewer.readers.manager import get_manager
    try:
        waves = get_manager().open(path)
    except Exception as exc:  # the host refused the file: that is the expected result for damaged input
        print(json.dumps({"type": "error", "code": "HOST", "message": str(exc)[:300]}))
        return 3
    if len(waves) != 1:
        print(json.dumps({"type": "error", "code": "HOST", "message": f"{len(waves)} datasets"}))
        return 1
    w = waves[0]
    seg = w.segments[0]
    x = np.asarray(seg.x, dtype="<f8")
    names = [s.name for s in w.signals]
    print(json.dumps({"type": "file", "axis": {"name": w.independent.name, "unit": w.independent.unit}, "signals": len(names)},
                     separators=(",", ":")))
    for i, name in enumerate(names):
        y = np.asarray(seg.values[name], dtype="<f8")
        z = np.empty(2 * len(x), dtype="<f8")
        z[0::2], z[1::2] = x, y
        # canonical NaN: replace the y bit patterns of every NaN
        bits = z.view("<u8")
        bits[1::2][np.isnan(y)] = 0x7FF8000000000000
        print(json.dumps({"type": "signal", "i": i, "name": split_name(name), "kind": "analog", "width": 1,
                          "unit": w.signal_info(name).unit or "", "interp": "linear", "time": "double", "ts": None,
                          "samples": int(len(x)), "sha256": hashlib.sha256(bits.tobytes()).hexdigest()},
                         separators=(",", ":"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if len(sys.argv) not in (2, 4) or sys.argv[2:3] not in ([], ["--approve"]):
        print("usage: host_dump.py FILE [--approve MANIFEST]", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], *sys.argv[3:]))
