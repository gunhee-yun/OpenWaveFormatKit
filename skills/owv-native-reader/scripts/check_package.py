#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a reader package (<id>.owvplugin.zip) without OWV. Nothing in it is run or written to disk.

    python check_package.py PACKAGE.owvplugin.zip

The rules are the ones OWV applies on import: every file at the top of the zip; one <id>.owvplugin.json; only the libraries it
names and license/notice/readme text; manifest version 1, ABI 1, id, extensions, capabilities; a matching SHA-256 for every
library (OWV accepts a manifest without hashes, this kit's packages always carry them). When the manifest records its documents
(package_docs_sha256), they must be exactly those, unchanged. Exit 0: passed. Exit 1: refused, with
the reason. A pass is a check of the package's structure only: not that the reader is safe to run or its values right, not that
the license texts it needs are in it, and not that you have the right to give it to anyone.
Python standard library only.
"""
import hashlib
import json
import re
import sys
import zipfile

SUFFIX = ".owvplugin.json"
MAX_ENTRIES, MAX_BYTES = 16, 256 * 1024 * 1024


def is_doc(name):
    """A license, notice or readme text file, by its name."""
    _, dot, ending = name.lower().rpartition(".")
    return name.lower().startswith(("license", "notice", "readme")) and (not dot or ending in ("txt", "md"))


def check(path):
    """The manifest of a good package; ValueError with the reason otherwise."""
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError(f"{len(infos)} entries, at most {MAX_ENTRIES}")
        names = [i.orig_filename for i in infos]
        for i, name in zip(infos, names):
            if i.is_dir() or name in ("", ".", "..") or any(c in name for c in "/\\:\0"):
                raise ValueError(f"entry {name!r} is a path; every file must be at the top of the zip")
        if len({n.lower() for n in names}) != len(names):
            raise ValueError("a file name appears twice")
        if sum(i.file_size for i in infos) > MAX_BYTES:
            raise ValueError("too large")
        manifests = [n for n in names if n.endswith(SUFFIX)]
        if len(manifests) != 1:
            raise ValueError(f"exactly one *{SUFFIX} is needed, found {len(manifests)}")
        m = json.loads(z.read(manifests[0]).decode("utf-8"))
        if not isinstance(m, dict) or m.get("manifest_version") != 1:
            raise ValueError("manifest_version must be 1")
        if not re.fullmatch(r"[a-z0-9_-]{1,48}", str(m.get("id") or "")):
            raise ValueError("id must be 1-48 characters of a-z 0-9 _ -")
        if m.get("abi_version") != 1:
            raise ValueError("abi_version must be 1")
        if not str(m.get("version") or ""):
            raise ValueError("version is missing")
        caps = set(m.get("capabilities") or ())
        if not caps & {"reader", "writer"}:
            raise ValueError("capabilities must list reader and/or writer")
        ext = m.get("extensions") or []
        if not ext or not all(str(e).startswith(".") and len(e) > 1 and "/" not in e and "\\" not in e for e in ext):
            raise ValueError("extensions must be file name endings such as .abc")
        libs, hashes = m.get("library"), m.get("library_sha256")
        if not isinstance(libs, dict) or not libs or set(libs) - {"windows", "linux"}:
            raise ValueError("library must name a windows and/or linux file")
        for name in libs.values():
            if not isinstance(name, str) or any(c in name for c in "/\\:") or not name.lower().endswith((".dll", ".so")):
                raise ValueError(f"library {name!r} must be a .dll or .so file name, not a path")
            if name not in names:
                raise ValueError(f"library {name} is not in the package")
            if not isinstance(hashes, dict) or hashes.get(name) != hashlib.sha256(z.read(name)).hexdigest():
                raise ValueError(f"the SHA-256 of {name} is missing or does not match")
        for name in names:
            if name != manifests[0] and name not in libs.values() and not is_doc(name):
                raise ValueError(f"unexpected file {name}")
        recorded = m.get("package_docs_sha256")  # this kit's packages with documents record them; one made by hand need not
        if "package_docs_sha256" in m:
            if not isinstance(recorded, dict):
                raise ValueError("package_docs_sha256 must list file names and their SHA-256")
            for name, sha in recorded.items():
                if name not in names:
                    raise ValueError(f"the document {name} is recorded in the manifest and is not in the package")
                if sha != hashlib.sha256(z.read(name)).hexdigest():
                    raise ValueError(f"the document {name} is not the one the manifest records (SHA-256 differs)")
            for name in names:
                if name != manifests[0] and name not in libs.values() and name not in recorded:
                    raise ValueError(f"the document {name} is not recorded in the manifest")
    return m


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        m = check(argv[0])
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as e:
        print(f"check_package: refused: {e}", file=sys.stderr)
        return 1
    print(f"ok: id {m['id']} version {m['version']} extensions {' '.join(m['extensions'])}")
    for name in m["library"].values():
        print(f"  {name} sha256 {m['library_sha256'][name]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
