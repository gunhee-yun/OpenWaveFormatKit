#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Copy a built plugin into an ISOLATED OWV plugin folder and print how to start OWV against it.

    python install_isolated.py BUILD_DIR --id myfmt --target SCRATCH_DIR

Creates SCRATCH_DIR/plugins/<id>/ (the manifest and the library it names) and SCRATCH_DIR/home/ (an empty profile).
SCRATCH_DIR must be new or empty: a folder that already holds anything (an older plugin could be loaded instead of
the one you just built) is refused with a list of what is there, and nothing in it is changed or deleted.
Afterwards it loads the installed library in a separate process and prints the full path that was really loaded and
its SHA-256, which must equal the SHA-256 of the library you built; if it cannot show that (or any step fails, or you press
Ctrl-C), it exits non-zero and removes again exactly what this run created: the target is as it was before, never half installed.
It refuses a target that is, contains or lies inside your real home folder's OWV settings, an id that is not
[a-z0-9_-]{1,48} (or is a reserved Windows device name), and any path under SCRATCH_DIR that is a symbolic link,
junction or resolves outside it, so nothing is ever written outside SCRATCH_DIR. It does not start OWV and does not
change any environment. Python standard library only.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # running a tool must not create a __pycache__ inside the kit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # also under python -I
import owfk_safeio as safeio  # noqa: E402

RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def is_link(p):
    """Symbolic link, or a Windows junction / other reparse point."""
    if os.path.islink(p):
        return True
    isj = getattr(os.path, "isjunction", None)
    return bool(isj and isj(p))


def inside(p, root):
    try:
        return os.path.commonpath([os.path.realpath(p), root]) == root
    except ValueError:  # other drive
        return False


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# Run in a child process: loads the library and asks the operating system which file it really mapped.
_PROBE = r"""
import ctypes, json, os, sys
p = sys.argv[1]
try:
    if os.name == "nt":
        lib = ctypes.WinDLL(p)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetModuleHandleW.restype = ctypes.c_void_p
        k.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
        buf = ctypes.create_unicode_buffer(32768)
        k.GetModuleFileNameW(ctypes.c_void_p(lib._handle), buf, 32768)
        path = buf.value
    else:
        lib = ctypes.CDLL(p)
        dl = None
        for name in (None, "libdl.so.2"):
            try:
                f = ctypes.CDLL(name).dlinfo
                dl = f
                break
            except (AttributeError, OSError):
                pass
        if dl is None:
            raise OSError("dlinfo is not available on this system")
        dl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        lm = ctypes.c_void_p()
        if dl(ctypes.c_void_p(lib._handle), 2, ctypes.byref(lm)) != 0:  # RTLD_DI_LINKMAP
            raise OSError("dlinfo failed")
        path = ctypes.cast(lm, ctypes.POINTER(ctypes.c_void_p * 2)).contents[1]
        path = ctypes.string_at(path).decode("utf-8", "replace")
    print(json.dumps({"path": path}))
except Exception as e:
    print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
"""
loaded_error = ""


def loaded_library(lib):
    """(real path, SHA-256) of the file the operating system loaded for `lib`, or None (the reason is in loaded_error)."""
    global loaded_error
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _PROBE, str(lib)], capture_output=True, text=True, timeout=120)
        out = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        loaded_error = f"the test load did not run: {e}"
        return None
    if "path" not in out:
        loaded_error = out.get("error") or f"the test load crashed (exit {r.returncode}) {r.stderr.strip()[-200:]}"
        return None
    shown = out["path"]
    real = os.path.realpath(shown[4:] if shown.startswith("\\\\?\\") else shown)  # Windows: drop the long-path prefix
    if not os.path.isfile(real):
        loaded_error = f"the loaded path {out['path']} is not a file I can read"
        return None
    return real, sha256(real)


def shown(text):
    """True when stdout has every letter of `text`: what console() would print as \\x.. is not part of any real name."""
    try:
        text.encode(sys.stdout.encoding or "ascii")
        return True
    except (UnicodeError, LookupError):
        return False


def runs(text):
    """`text` cut into (printable, piece) runs."""
    out = []
    for c in text:
        ok = shown(c)
        if out and out[-1][0] == ok:
            out[-1][1] += c
        else:
            out.append([ok, c])
    return out


def sh_word(path):
    """One sh word that is `path`; a letter the output cannot show is written as the bytes of the file name."""
    text = str(path)
    if shown(text):
        return shlex.quote(text)
    return "".join(shlex.quote(piece) if ok else '"$(printf \'' + "".join("\\%03o" % b for b in os.fsencode(piece)) + '\')"'
                   for ok, piece in runs(text))


def ps_word(path):
    """A PowerShell value that is `path`: single quotes (nothing inside is expanded), a letter the output cannot show as [char]."""
    def quoted(piece):
        return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", piece) + "'"  # PowerShell takes all of these as a single quote

    parts = []
    for ok, piece in runs(str(path)):
        if ok:
            parts.append(quoted(piece))
            continue
        units = piece.encode("utf-16-le", "surrogatepass")
        parts += ["[char]0x%04X" % (units[i] | units[i + 1] << 8) for i in range(0, len(units), 2)]
    if parts[0].startswith("["):
        parts.insert(0, "''")  # a string first, so that + joins text
    return parts[0] if len(parts) == 1 else "(" + " + ".join(parts) + ")"


READER_WARNING = ("warning: a reader is native code with your user rights: it can read, change or delete your files and send data out.\n"
                  "No sandbox. Run only one built from source you read, or checked and from a source you trust; a SHA-256 match is not safety.")


def main(argv=None):
    safeio.console()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("build_dir")
    ap.add_argument("--id", required=True)
    ap.add_argument("--target", required=True, help="a scratch folder you are happy to delete afterwards")
    a = ap.parse_args(argv)
    try:
        safeio.refuse_dash(a.target)
    except safeio.Refused as e:
        sys.exit(f"install_isolated: {e}")

    if not re.fullmatch(r"[a-z0-9_-]{1,48}", a.id) or a.id in RESERVED:
        sys.exit("install_isolated: --id must be 1-48 characters of a-z 0-9 _ - and not a reserved device name")
    build = Path(a.build_dir).resolve()
    target = Path(a.target).resolve()
    real = Path.home().resolve()
    if target == real or real / ".openwaveviewer" in (target, *target.parents) or target in real.parents:
        sys.exit("install_isolated: --target must be a scratch folder, not your home folder or OWV's real settings")
    if target == Path(target.anchor):
        sys.exit("install_isolated: --target must not be a drive or filesystem root")
    if build == target or build in target.parents or target in build.parents:
        sys.exit("install_isolated: --target and the build folder must be separate folders")
    if target.exists() and not target.is_dir():
        sys.exit(f"install_isolated: --target {target} is a file, not a folder")
    held = sorted(c.name for c in target.iterdir()) if target.is_dir() else []
    if held:
        sys.exit(f"install_isolated: --target {target} is not empty, so an older plugin there could be loaded instead of the new one; "
                 f"it holds {len(held)} item(s): {', '.join(held[:8])}{' ...' if len(held) > 8 else ''}. Nothing was changed. Use a new folder name.")
    root = os.path.realpath(target)
    manifest_src = build / f"{a.id}.owvplugin.json"
    try:
        manifest = json.loads(manifest_src.read_text(encoding="utf-8"))
        lib_name = manifest["library"]["windows" if os.name == "nt" else "linux"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        sys.exit(f"install_isolated: cannot read {manifest_src}: {e}")
    if not isinstance(manifest, dict) or manifest.get("id") != a.id or not isinstance(lib_name, str) or Path(lib_name).name != lib_name:
        sys.exit("install_isolated: manifest id differs from --id, or its library is not a bare file name")
    lib_src = build / lib_name
    if not lib_src.is_file():
        sys.exit(f"install_isolated: {lib_src} not found (build first)")
    recorded = manifest.get("library_sha256")
    recorded = recorded.get(lib_name) if isinstance(recorded, dict) else None
    try:
        built = sha256(lib_src)
    except OSError as e:
        sys.exit(f"install_isolated: cannot read {lib_src}: {e.strerror or e}; nothing was installed or changed")
    if recorded is not None and recorded != built:
        sys.exit(f"NOT VERIFIED: install_isolated: {lib_src} is not the library its manifest records (manifest SHA-256 {recorded}, file SHA-256 {sha256(lib_src)}); "
                 "it was changed or replaced after the build, or it is another program's file. Nothing was installed or changed; build again into a new folder.")

    dest = target / "plugins" / a.id
    wanted = [(target / "plugins", True), (dest, True), (target / "home", True),
              (dest / manifest_src.name, False), (dest / lib_name, False)]
    made_dirs, made_files = [], []  # what THIS run created: the only things it ever removes again

    def undo():
        """Remove what this run created. What to say about it: that it was removed, or what is still there."""
        left = []
        for f in reversed(made_files):
            try:
                os.remove(f)
            except FileNotFoundError:
                pass
            except OSError:
                left.append(str(f))
        for d in reversed(made_dirs):
            try:
                os.rmdir(d)  # only when empty
            except FileNotFoundError:
                pass
            except OSError:
                left.append(str(d))
        made_files.clear()
        made_dirs.clear()
        if left:
            return f"removing what this run created FAILED for: {', '.join(left)}; delete it by hand"
        return f"what this run created was removed again: {target} is as it was before"

    ok = False
    try:
        for sub, is_dir in wanted:  # check before every write: nothing under the target may lead outside it
            if is_link(sub) or not inside(sub, root) or (sub.exists() and sub.is_dir() != is_dir):
                sys.exit(f"install_isolated: refusing {sub}: it is a link/junction, resolves outside {target}, or has the wrong kind")
            if is_dir:
                chain, q = [], sub
                while not q.exists():
                    chain.append(q)
                    q = q.parent
                for d in reversed(chain):
                    d.mkdir()
                    made_dirs.append(d)
                if is_link(sub) or not inside(sub, root):
                    sys.exit(f"install_isolated: refusing {sub}: it resolves outside {target}")
        for src, dst in ((manifest_src, dest / manifest_src.name), (lib_src, dest / lib_name)):
            try:
                safeio.copy_atomic(src, dst)  # refuses an existing dst: the target folder was empty, so nothing of yours is replaced
            except (safeio.Refused, OSError) as e:
                sys.exit(f"install_isolated: cannot install {dst.name}: {e}; {undo()}")
            made_files.append(dst)
        print(f"installed into {dest}\n")
        print(READER_WARNING, file=sys.stderr, flush=True)
        loaded = loaded_library(dest / lib_name)
        want = sha256(lib_src)
        if loaded is None or not os.path.samefile(loaded[0], dest / lib_name) or loaded[1] != want:
            removed = undo()
            print(f"NOT VERIFIED: the library that loads from {dest / lib_name} is not shown to be the one just built from {lib_src}\n"
                  f"  built  SHA-256 {want}\n  loaded {loaded and loaded[0]}\n  loaded SHA-256 {loaded and loaded[1]}\n"
                  f"  ({loaded_error})\n  {removed}.", file=sys.stderr)
            return 1
        said = ("equal to the library in the build folder and to the SHA-256 its manifest records" if recorded is not None else
                "equal to the library in the build folder; the manifest records no SHA-256, so nothing more was compared")
        print(f"verified: the library loaded is {loaded[0]}\n  SHA-256 {loaded[1]} ({said})\n")
        ok = True
    finally:
        if not ok and (made_files or made_dirs):  # an error or Ctrl-C that has not reported yet
            said = undo()
            if "FAILED" in said:
                print(f"install_isolated: {said}", file=sys.stderr)
    home = target / "home"
    if not shown(str(target)) or not shown(loaded[0]):
        print(f"note: this output ({sys.stdout.encoding}) cannot show every letter of these paths: a \\x.., \\u.... or \\U........ in a path above stands for "
              "one letter of the real name. The commands below spell it so that pasting them is right.\n")
    if os.name == "nt":
        print("PowerShell, in a NEW window (variables apply to that window only):")
        print(f"  $env:USERPROFILE = {ps_word(home)}; $env:APPDATA = {ps_word(home / 'AppData' / 'Roaming')}; $env:LOCALAPPDATA = {ps_word(home / 'AppData' / 'Local')}")
        print(f"  $env:OPENWAVEVIEWER_PLUGIN_DIR = {ps_word(target / 'plugins')}")
    else:
        print("sh, in a NEW shell (variables apply to that shell only):")
        print(f"  export HOME={sh_word(home)} XDG_CONFIG_HOME={sh_word(home / '.config')}")
        print(f"  export OPENWAVEVIEWER_PLUGIN_DIR={sh_word(target / 'plugins')}")
    print("then start OWV from that same window. Approve the reader yourself in Settings > Reader Manager (newer OWV versions hold it until you do; "
          "Refresh there finds it without a restart), then open a file with the plugin's extension.")
    print("Remove everything again by deleting the scratch folder.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
