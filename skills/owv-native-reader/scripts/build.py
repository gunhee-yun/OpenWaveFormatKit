#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build one single-file OWV native reader and write its manifest. Python standard library only.

    python build.py reader.c --id owsy --ext .owsy --out build/ [--name "My format"] [--cc cl|gcc|cc|clang] [--doc LICENSE --doc NOTICE]

Output in --out: <id>.dll (Windows) or lib<id>.so (Linux) and <id>.owvplugin.json. The manifest names the
libraries present in --out (build on both systems into one folder to get both: copy the folder to the other system, build there, copy it
back; each run keeps the other system's entry as long as that library is unchanged).
The id and extension are passed to the compiler as -DFORMAT_ID="<id>" -DFORMAT_EXT="<ext>" -DFORMAT_VERSION="<version>", so a source that uses
them (the template does) always agrees with the manifest. No shell is involved: paths with & % spaces or
non-ASCII characters are fine.
--out is created if missing and is never an OWV plugin directory unless YOU pass one: this script
does not install anything anywhere (see references/install-isolated.md).
Your files are safe: everything is compiled in a new temporary folder inside --out (unique name, removed afterwards), so a
compiler failure changes nothing in --out, and the library and manifest are moved into place together only after the build worked (both or neither: if the second move fails the earlier pair is put back).
A library or manifest that already sits in --out is replaced only when this tool can PROVE it made exactly that file: the manifest
carries the name of this tool and a sha256 of its own bytes (an edited manifest, a layout-only rewrite and a file another tool of the
kit wrote are refused; the proof does not depend on the folder's path, so a folder built on Windows and on Linux or copied to
another place is still ours) and the sha256 of every library it lists (a library of another
project, an edited or rebuilt one, or a library with no manifest is refused, whatever it exports). Anything else stops the build
before the compiler runs, unless you pass --overwrite. With --overwrite the manifest is written new: it lists the library built
now and only those other libraries that an intact manifest of this tool listed with their sha256; the message names what was dropped.
The source file is never replaced. Without --overwrite a read-only file or a link is not replaced.
--doc adds a license, notice or readme text file of yours to the package (only to the zip, under its own file name, which must start with
license, notice or readme and end in .txt, .md or nothing). The script does not know which texts your reader needs: that depends on the code in it.
The documents already in the package in --out stay when you build again: a --doc file replaces the one of the same name, --drop-docs leaves all
of the earlier ones out. When they cannot be kept (the package was changed, cannot be read, or is gone although the manifest records them) the
run stops before anything is replaced and names them.
Two builds into one folder at the same time take turns (a lock file .owfk-build.lock while the files are moved), so the library and the
manifest always come from one build. The manifest lists the library of the other system only when an intact manifest of this tool listed it
at the same version and its sha256 is still the file's (so it was built by this tool, on its system, into this folder); otherwise it
is left out and the message says what to do.

Compiler order: --cc, env OWV_CC, then cl, gcc, cc, clang on PATH. On Windows, when none is on PATH, a
Visual Studio / Build Tools install is found with vswhere and its vcvars64.bat is used for this one build.
Tested with MSVC (Build Tools 2022) on Windows 11 and gcc 11.5 on x86_64 Linux. clang and other platforms are untested.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)  # also under python -I
import check_package  # noqa: E402
import owfk_safeio as safeio  # noqa: E402
DEFAULT_INCLUDE = os.path.join(HERE, "..", "references")


def find_vcvars():
    pf = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vswhere = os.path.join(pf, "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if not os.path.isfile(vswhere):
        return None, None
    r = subprocess.run([vswhere, "-latest", "-products", "*", "-requires",
                        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                       capture_output=True, text=True)
    root = r.stdout.strip()
    bat = os.path.join(root, "VC", "Auxiliary", "Build", "vcvars64.bat") if root else ""
    return (bat, os.path.dirname(vswhere)) if os.path.isfile(bat) else (None, None)


def vcvars_env(via):
    """Environment after vcvars64.bat, read back as data (the only shell line holds the .bat path from vswhere)."""
    bat, vswhere_dir = via
    # A short clean PATH: a long inherited PATH containing "(" can break vcvars64.bat.
    env = dict(os.environ, PATH=os.pathsep.join([r"C:\Windows\System32", r"C:\Windows", vswhere_dir]))
    r = subprocess.run(f'cmd /s /c ""{bat}" >nul && set"', env=env, capture_output=True, text=True, errors="replace")
    out = dict(ln.split("=", 1) for ln in r.stdout.splitlines() if "=" in ln and not ln.startswith("="))
    return {k.upper() if k.upper() == "PATH" else k: v for k, v in out.items()} if r.returncode == 0 else None


def build_msvc(src, inc, out_dll, defs, via_vcvars):
    obj = os.path.splitext(out_dll)[0] + ".obj"  # out_dll is in the private work folder: the .obj, .exp and .lib go there too
    env, cl = None, "cl"
    if via_vcvars:
        env = vcvars_env(via_vcvars)
        cl = shutil.which("cl", path=(env or {}).get("PATH", "")) if env else None
        if not cl:
            return 1
    cmd = [cl, "/nologo", "/O2", "/W3", "/D_CRT_SECURE_NO_WARNINGS", *defs, "/LD", f"/I{inc}", src, f"/Fe:{out_dll}", f"/Fo:{obj}"]
    return subprocess.call(cmd, env=env)


GENERATOR = "OpenWaveFormatKit build.py"


def manifest_text(manifest):
    """The manifest as the bytes the tool writes: the first line carries the stamp placeholder and the tool ("written_by"); safeio.stamp()
    fills in the sha256 of the whole file. An edit, or a file another tool wrote, proves nothing. No place is in it: the manifest lists
    its libraries by sha256, so it stays ours in another folder and on another system."""
    body = json.dumps(manifest, indent=2)  # "{\n  ..." : the first line is added in front of the first key
    return '{"written_by_check":"' + "0" * 64 + '","written_by":' + json.dumps(GENERATOR) + "," + body[1:] + "\n"


def my_manifest(path):
    """True for a manifest this script wrote and nobody edited since."""
    return good_manifest(path) is not None


def good_manifest(path):
    """The manifest at `path` as a dict when this script wrote it and nobody edited it since (a byte-exact proof), else None."""
    if not safeio.stamp_ok(path, tool=GENERATOR, bound=False):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    ok = isinstance(m, dict) and m.get("written_by") == GENERATOR
    return m if ok and isinstance(m.get("library_sha256"), dict) else None


def library_checker(mpath):
    """ours() for a library: true only when the manifest next to it is intact and records this very file's sha256."""
    def ours(path):
        m = good_manifest(mpath)
        try:
            return bool(m) and m["library_sha256"].get(os.path.basename(path)) == safeio.file_sha256(path) and not os.path.islink(path)
        except OSError:
            return False
    return ours


def my_package(path):
    """True for a package this script wrote and nobody edited since: its manifest is stamped and lists exactly its libraries."""
    try:
        if os.path.islink(path):
            return False
        check_package.check(path)
        with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
            names = [n for n in z.namelist() if n.endswith(".owvplugin.json")]
            copy = os.path.join(tmp, names[0])
            with open(copy, "wb") as f:
                f.write(z.read(names[0]))
            m = good_manifest(copy)
            docs = m.get("package_docs_sha256", {}) if m else {}
            return (bool(m) and isinstance(docs, dict) and set(z.namelist()) == {names[0], *m["library"].values(), *docs}
                    and all(hashlib.sha256(z.read(name)).hexdigest() == sha for name, sha in docs.items()))
    except (OSError, ValueError, zipfile.BadZipFile):
        return False


def recorded_docs(mpath):
    """The document names the manifest at `mpath` records, also when it was edited since (the names are what a build could lose)."""
    try:
        with open(mpath, encoding="utf-8") as f:
            return sorted(json.load(f).get("package_docs_sha256") or ())
    except (OSError, ValueError, TypeError, AttributeError):
        return []


def old_docs(zpath, mpath, given, drop):
    """(keep, removed): the documents of the package already in --out. keep = {name: bytes} to put into the new package beside the
    `given` ones (a given file replaces the one of the same name); removed = the names that --drop-docs takes out. Refused when a
    document would be lost without the caller saying so: the package here is not one this tool can prove it wrote, or cannot be
    read, or is gone although the manifest records documents."""
    new = {name.lower() for name in given}
    keep, there, why = {}, set(recorded_docs(mpath)), "the package is not in --out"
    if os.path.lexists(zpath):
        ours = my_package(zpath)
        try:
            with zipfile.ZipFile(zpath) as z:
                for name in z.namelist():
                    if check_package.is_doc(name):
                        there.add(name)
                        if ours:
                            keep[name] = z.read(name)
            why = "the package in --out was changed, or this tool did not make it"
        except (OSError, ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as e:
            why = f"the package {zpath} cannot be read: {e}"
    if drop:
        return {}, sorted(n for n in there if n.lower() not in new)
    keep = {name: data for name, data in keep.items() if name.lower() not in new}
    lost = sorted(n for n in there if n.lower() not in new and n not in keep)
    if lost:
        raise safeio.Refused(f"the documents {', '.join(lost)} of the package cannot be kept ({why}); nothing was changed. "
                             "Give each of them again with --doc FILE, or pass --drop-docs to build a package without them.")
    return keep, []


def old_files(work):
    """The earlier files that are still in the work folder, read from the disk; None when it cannot be read."""
    try:
        return [os.path.join(work, n) for n in sorted(os.listdir(work)) if n.endswith(".old")]
    except FileNotFoundError:
        return []
    except OSError:
        return None


def set_aside(out):
    """The earlier files a failed restore left next to their targets in `out`, read from the disk."""
    try:
        return {os.path.join(out, n) for n in os.listdir(out) if n.endswith(".owfk-old")}
    except OSError:
        return set()


def main(argv=None):
    safeio.console()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source")
    ap.add_argument("--id", required=True, help="1-48 chars of a-z 0-9 _ - ; the template reports it from -DFORMAT_ID")
    ap.add_argument("--ext", required=True, help="file extension with dot, lower case, e.g. .owsy")
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--version", default="0.1.0", help="plugin version, reported by the library and written to the manifest: raise it with every fix")
    ap.add_argument("--license", default="not stated", help="shown by OWV; it is a label only and grants or checks nothing")
    ap.add_argument("--doc", action="append", default=[], help="a license, notice or readme file to put into the package (may be given again); those already there stay")
    ap.add_argument("--drop-docs", action="store_true", help="do not carry the documents of the earlier package over: only the --doc files of this run go in")
    ap.add_argument("--include", default=DEFAULT_INCLUDE, help="folder holding owv_plugin.h")
    ap.add_argument("--cc", default=None)
    ap.add_argument("--overwrite", action="store_true", help="replace a library or manifest of the same name in --out even when this tool did not make it (never the source file)")
    a = ap.parse_args(argv)

    try:
        safeio.refuse_dash(a.out)
    except safeio.Refused as e:
        sys.exit(f"build: {e}")
    if not re.fullmatch(r"[a-z0-9_-]{1,48}", a.id) or not re.fullmatch(r"\.[a-z0-9_]+", a.ext):
        sys.exit("build: --id must match [a-z0-9_-]{1,48} and --ext must look like .abc")
    if not re.fullmatch(r"[A-Za-z0-9._+-]{1,31}", a.version):
        sys.exit("build: --version must be 1-31 characters of letters, digits and . _ + -")
    if os.path.lexists(a.out) and not os.path.isdir(a.out):
        sys.exit(f"build: --out {a.out} is a file, not a folder")
    win = os.name == "nt"
    lib = f"{a.id}.dll" if win else f"lib{a.id}.so"
    out_lib = os.path.abspath(os.path.join(a.out, lib))
    mpath = os.path.join(a.out, f"{a.id}.owvplugin.json")
    zpath = os.path.join(a.out, f"{a.id}.owvplugin.zip")
    src, inc = os.path.abspath(a.source), os.path.abspath(a.include)
    if not os.path.isfile(src):
        sys.exit(f"build: source file {src} not found")
    docs = {}
    for path in a.doc:
        name = os.path.basename(path)
        stem, dot, ending = name.lower().rpartition(".")
        if not name.lower().startswith(("license", "notice", "readme")) or (dot and ending not in ("txt", "md")):
            sys.exit(f"build: --doc {name}: the name must start with license, notice or readme and end in .txt, .md or nothing")
        if not os.path.isfile(path):
            sys.exit(f"build: --doc {path} is not a file")
        if name.lower() in (other.lower() for other in docs):
            sys.exit(f"build: two --doc files are named {name}")
        try:  # read now: a file that cannot be read stops the run before anything is built
            with open(path, "rb") as f:
                docs[name] = f.read()
        except OSError as e:
            sys.exit(f"build: cannot read --doc {path}: {e.strerror or e}; nothing was changed")
    try:
        os.makedirs(a.out, exist_ok=True)  # --out itself is what you asked for
    except OSError as e:
        sys.exit(f"build: cannot create --out {a.out}: {e.strerror or e}")
    try:  # every refusal comes before the compiler runs and before anything is created
        safeio.check_target(out_lib, protect=[src], ours=library_checker(mpath), overwrite=a.overwrite)
        safeio.check_target(mpath, protect=[src], ours=my_manifest, overwrite=a.overwrite)
        safeio.check_target(zpath, protect=[src], ours=my_package, overwrite=a.overwrite)
        old_docs(zpath, mpath, docs, a.drop_docs)
    except safeio.Refused as e:
        other = f"lib{a.id}.so" if win else f"{a.id}.dll"
        hint = ""
        if os.path.lexists(os.path.join(a.out, other)):
            hint = (f"\n  ({other} is in this folder too. With --overwrite the manifest is written new and lists {lib}"
                    f" only; to list {other} again, build on its system into this folder once more at the same version, with --overwrite: the manifest this run writes is accepted there)")
        sys.exit(f"build: {e}{hint}")

    cc = a.cc or os.environ.get("OWV_CC")
    if not cc:
        cc = next((c for c in ("cl", "gcc", "cc", "clang") if shutil.which(c)), None)
    via = None
    if not cc and win:
        via = find_vcvars()
        cc = "cl" if via[0] else None
    if not cc:
        sys.exit("build: no C compiler found (tried cl, gcc, cc, clang). Install one or pass --cc.")
    ms, defs = win and os.path.splitext(os.path.basename(cc))[0].lower() == "cl", [f'FORMAT_ID="{a.id}"', f'FORMAT_EXT="{a.ext}"', f'FORMAT_VERSION="{a.version}"']
    try:
        work = tempfile.mkdtemp(prefix=".owfk-build-", dir=a.out)  # unique and ours: the compiler writes only in here
    except OSError as e:
        sys.exit(f"build: cannot write in --out {a.out}: {e.strerror or e}")
    published = told = False
    earlier = set_aside(a.out)  # left by a run before this one: not this run's to report
    try:
        work_lib = os.path.join(work, lib)
        if ms:
            rc = build_msvc(src, inc, work_lib, [f"/D{d}" for d in defs], via)
        else:
            cmd = [cc, "-shared", "-O2", "-std=c99", "-Wall", "-Wextra", *[f"-D{d}" for d in defs], f"-I{inc}", src, "-o", work_lib, "-lm"]
            if not win:
                cmd[1:1] = ["-fPIC", "-fvisibility=hidden"]
            print(" ".join(cmd))
            try:
                rc = subprocess.call(cmd)
            except OSError as e:  # --cc or OWV_CC names a program that does not exist or cannot run
                print(f"build: cannot run the compiler {cc!r}: {e.strerror or e}. Install one or pass a working --cc.", file=sys.stderr)
                sys.exit(2)
        if rc != 0 or not os.path.isfile(work_lib):
            sys.exit(f"build: compiler failed (exit {rc}); nothing in {a.out} was changed")
        work_manifest = os.path.join(work, "manifest.json")  # staged in the private work folder, moved together with the library
        try:  # the lock makes the check, the manifest and the move one step: two builds at once take turns
            with safeio.Lock(a.out, ".owfk-build.lock"):
                prev = good_manifest(mpath)
                shas = {lib: safeio.file_sha256(work_lib)}
                libs = {"windows" if win else "linux": lib}
                for k, f in (("windows", f"{a.id}.dll"), ("linux", f"lib{a.id}.so")):
                    other = os.path.join(a.out, f)
                    if f == lib or not os.path.lexists(other):
                        continue
                    if prev and prev.get("id") == a.id and prev.get("version") == a.version and prev["library_sha256"].get(f) == safeio.file_sha256(other):
                        libs[k], shas[f] = f, prev["library_sha256"][f]
                    else:
                        why = ("the manifest here was not written by this tool, or was edited" if not prev else
                               f"the manifest has another id or version, or lists {f} with another sha256 than this file's {safeio.file_sha256(other)[:12]}... "
                               f"(it lists {', '.join(sorted(prev['library_sha256'])) or 'no library'}, version {prev.get('version')}; the file there changed, or the manifest never listed it)")
                        print(f"build: {f} in {a.out} is NOT listed in the manifest ({why}). To list it, build again on the system it belongs to into this folder, "
                              f"at the same version {a.version}, with --overwrite (that library is not listed yet, so it is not proven; the manifest this run writes is accepted there); the manifest now lists {', '.join(shas)} only", file=sys.stderr)
                manifest = {
                    "manifest_version": 1, "id": a.id, "name": a.name or a.id, "version": a.version, "abi_version": 1,
                    "library": libs, "library_sha256": shas,
                    "platforms": [{"windows": "win32", "linux": "linux"}[k] for k in libs], "license": a.license, "capabilities": ["reader"],
                    "extensions": [a.ext], "format_label": f"{a.name or a.id} (*{a.ext})",
                }
                keep, removed = old_docs(zpath, mpath, docs, a.drop_docs)  # again, now that no other build can write
                texts = {**keep, **docs}
                if texts:  # so that a later build can prove this package is its own
                    manifest["package_docs_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in texts.items()}
                with open(work_manifest, "w", encoding="utf-8", newline="\n") as f:
                    f.write(manifest_text(manifest))
                safeio.stamp(work_manifest)
                work_zip = os.path.join(work, "package.zip")  # what OWV imports: the manifest and every library it lists
                with zipfile.ZipFile(work_zip, "w", zipfile.ZIP_DEFLATED) as z:
                    z.write(work_manifest, os.path.basename(mpath))
                    for name in libs.values():
                        z.write(work_lib if name == lib else os.path.join(a.out, name), name)
                    for name, data in texts.items():
                        z.writestr(name, data)
                check_package.check(work_zip)
                # all or none: a failure puts the earlier library and manifest back, so they still match each other
                safeio.publish_all([(work_lib, out_lib, dict(protect=[src], ours=library_checker(mpath), overwrite=a.overwrite)),
                                    (work_manifest, mpath, dict(protect=[src], ours=my_manifest, overwrite=a.overwrite)),
                                    (work_zip, zpath, dict(protect=[src], ours=my_package, overwrite=a.overwrite))])
                published = True
        except safeio.NotRestored as e:
            told = True
            sys.exit(f"build: {e}")
        except safeio.Refused as e:
            sys.exit(f"build: {e}")
        except (OSError, ValueError) as e:  # a file that cannot be read, or a package that would not pass the check
            sys.exit(f"build: {e}; nothing in {a.out} was changed")
    finally:
        # Until the new files are all in place, an old file in the work folder may be the only copy: the disk decides, not which
        # exception arrived (a Ctrl-C can land anywhere in the restore).
        left = [] if published else old_files(work)
        aside = [] if published or told else sorted(set_aside(a.out) - earlier)  # a Ctrl-C cut the report short
        if aside:
            print(f"build: earlier files that were not put back are in {', '.join(aside)}", file=sys.stderr)
        if left == []:
            shutil.rmtree(work, ignore_errors=True)
            if os.path.exists(work):  # Windows: the old library was moved here and is still loaded by another program
                print(f"build: could not remove the work folder {work} (a program still has a file in it open); delete it when that program is closed", file=sys.stderr)
        elif not told:
            print(f"build: the work folder {work} was kept: it holds earlier files that may be the only copy"
                  f"{': ' + ', '.join(left) if left else ''}", file=sys.stderr)
    if keep:
        print(f"build: kept in the package from the earlier one: {', '.join(sorted(keep))}")
    if removed:
        print(f"build: removed from the package (--drop-docs): {', '.join(removed)}")
    print(f"built {out_lib}\nmanifest {os.path.abspath(mpath)}\npackage {os.path.abspath(zpath)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
