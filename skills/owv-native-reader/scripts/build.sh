#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Linux build without Python: sh build.sh reader.c myfmt out_dir [.ext [version]]
# (build.py does the same and also writes the manifest.) Built with gcc on x86_64 Linux; other compilers are untested.
# Your files are safe: the compiler works in a new private folder inside out_dir (unique name, removed afterwards) and the
# library is moved into place only after a successful build. A file lib<id>.so that already sits in out_dir is replaced only when
# this script can prove it wrote it THERE: the file lib<id>.so.owfk-build (written by this script after each build; it is not a
# checksum file and nothing else makes one like it) must name this script, the library's real path and its current sha256. A checksum
# file of yours (lib<id>.so.sha256) is never read, changed or removed. Anything else (a foreign file, an edited library, a library
# from build.py, a library copied here from another folder, a missing sha256sum) stops the script before the compiler runs,
# unless you set OWFK_OVERWRITE=1. A read-only library is not replaced either, and a file lib<id>.so.owfk-build that this script did not
# write (its first line does not start with "owfk-build.sh 1 ") is never removed or rewritten. The source file is never replaced.
set -eu
case ${1:-} in --help|-h) sed -n '3,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0;; esac
[ $# -ge 3 ] && [ $# -le 5 ] || { echo "usage: sh build.sh reader.c id out_dir [.ext [version]]" >&2; exit 2; }
src=$1; id=$2; out=$3; ext=${4:-.$id}; ver=${5:-0.1.0}
here=$(cd "$(dirname "$0")" && pwd)
case $id in *[!a-z0-9_-]*|"") echo "build.sh: id must be 1-48 characters of a-z 0-9 _ -" >&2; exit 2;; esac
[ ${#id} -le 48 ] || { echo "build.sh: id must be 1-48 characters of a-z 0-9 _ -" >&2; exit 2; }
case $out in -*) echo "build.sh: the out_dir $out starts with a dash; give a path such as ./$out" >&2; exit 2;; esac
[ -f "$src" ] || { echo "build.sh: source file $src not found" >&2; exit 2; }
[ -d "$out" ] || [ ! -e "$out" ] || { echo "build.sh: $out is not a folder" >&2; exit 2; }
mkdir -p "$out"
outabs=$(cd "$out" && pwd -P)
target="$out/lib$id.so"; tabs="$outabs/lib$id.so"; mark="$target.owfk-build"
if [ -d "$mark" ] || [ -L "$mark" ]; then echo "build.sh: $mark is a folder or a link; nothing was changed" >&2; exit 2; fi
if [ -e "$mark" ] && [ "${OWFK_OVERWRITE:-}" != 1 ]; then  # a file of yours with the script's mark name: never removed or rewritten
    case $(head -n 1 "$mark" 2>/dev/null || true) in
        "owfk-build.sh 1 "*) ;;
        *) echo "build.sh: $mark exists and this script did not write it; nothing was changed (move it away, use a new out_dir, or set OWFK_OVERWRITE=1)" >&2; exit 2;;
    esac
fi
if [ -e "$target" ] || [ -L "$target" ]; then
    if [ "$src" -ef "$target" ]; then echo "build.sh: the source file is the library the build would overwrite" >&2; exit 2; fi
    if [ -d "$target" ]; then echo "build.sh: $target is a folder" >&2; exit 2; fi
    if [ "${OWFK_OVERWRITE:-}" != 1 ]; then
        have=$(sha256sum "$target" 2>/dev/null | cut -d' ' -f1 || true)
        line=$(head -n 1 "$mark" 2>/dev/null || true)
        if [ -z "$have" ] || [ ! -f "$target" ] || [ -L "$target" ] || [ "$line" != "owfk-build.sh 1 $have $tabs" ]; then
            echo "build.sh: $target already exists and this script cannot prove it built it here (no matching $mark); nothing was changed (use a new out_dir, or set OWFK_OVERWRITE=1 to replace it)" >&2
            exit 2
        fi
        if [ ! -w "$target" ]; then
            echo "build.sh: $target is read-only for you; refusing to replace it (make it writable, use a new out_dir, or set OWFK_OVERWRITE=1)" >&2
            exit 2
        fi
    fi
fi
work=$(mktemp -d "$out/.owfk-build-XXXXXX")
trap 'rm -rf "$work" 2>/dev/null || :' EXIT
trap 'exit 130' INT TERM HUP
"${CC:-cc}" -shared -fPIC -fvisibility=hidden -O2 -std=c99 -Wall -Wextra "-DFORMAT_ID=\"$id\"" "-DFORMAT_EXT=\"$ext\"" "-DFORMAT_VERSION=\"$ver\"" \
    -I"$here/../references" "$src" -o "$work/lib$id.so" -lm || { echo "build.sh: compiler failed; nothing in $out was changed" >&2; exit 1; }
mv -f "$work/lib$id.so" "$target"
# The library is replaced from here on: nothing below may make the run report a failure.
trap '' INT TERM HUP PIPE
rm -f "$mark" 2>/dev/null || echo "build.sh: could not remove the old $mark" >&2
if command -v sha256sum >/dev/null 2>&1; then echo "owfk-build.sh 1 $(sha256sum "$target" | cut -d' ' -f1) $tabs" > "$mark" || echo "build.sh: could not write $mark; the next build here needs OWFK_OVERWRITE=1" >&2; fi
echo "built $target (write $id.owvplugin.json by hand or with build.py)" || :
