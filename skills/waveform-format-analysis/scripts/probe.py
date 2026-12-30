#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bounded, read-only look at one unknown file. Python standard library only.

It opens the file once in binary read mode, reads at most --max-bytes (hard cap 1 MiB), prints what it
saw and exits. It never writes, never executes or imports anything from the input, never follows
anything the file contains, and refuses anything that is not a regular file.

    python probe.py FILE [--offset N] [--hex N] [--max-bytes N] [--strings-min N] [--max-strings N] [--json]

The output is bounded too (hex dump <= 4096 bytes, <= 500 strings, <= 3 period hints), so it is
safe to paste into a chat only after you decided that sharing it is allowed (see docs/safety.md).
"""
import argparse
import json
import os
import stat
import sys

HARD_READ_CAP = 1 << 20      # never read more than 1 MiB
HARD_HEX_CAP = 4096          # never print more than 4096 bytes as hex
HARD_STRINGS_CAP = 500
HARD_STRING_LEN = 120        # one printed string is cut here


def hexdump(buf, base):
    rows = []
    for i in range(0, len(buf), 16):
        chunk = buf[i:i + 16]
        hx = " ".join(f"{b:02x}" for b in chunk).ljust(47)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        rows.append(f"{base + i:08x}  {hx}  {asc}")
    return rows


def strings(buf, min_len, limit):
    out, cur, start = [], bytearray(), 0
    for i, b in enumerate(buf + b"\0"):
        if 32 <= b < 127 or b == 9:
            if not cur:
                start = i
            cur.append(b)
            continue
        if len(cur) >= min_len:
            out.append((start, cur[:HARD_STRING_LEN].decode("ascii")))
            if len(out) >= limit:
                break
        cur = bytearray()
    return out


def period_hints(buf):
    """Cheap record-length guess: how often byte i equals byte i+p. Only a hint, often wrong."""
    sample = buf[:16384]
    n = len(sample)
    if n < 512:
        return []
    scores = []
    for p in range(2, min(257, n // 4)):
        same = sum(1 for i in range(n - p) if sample[i] == sample[i + p])
        scores.append((same / (n - p), p))
    scores.sort(reverse=True)
    return [{"period": p, "equal_fraction": round(s, 3)} for s, p in scores[:3]]


def text_hints(buf):
    lines = buf.split(b"\n")[:20]
    delim = {}
    for ch in (b",", b";", b"\t", b" ", b"|"):
        counts = {ln.count(ch) for ln in lines[1:] if ln.strip()}
        if len(counts) == 1 and counts != {0}:
            delim[ch.decode().replace("\t", "\\t")] = counts.pop()
    return {"lines_seen": len(lines), "crlf": b"\r\n" in buf, "constant_columns_per_delimiter": delim}


def whole(lo, hi=2 ** 63):
    def conv(text):
        try:
            v = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a whole number")
        if not lo <= v <= hi:
            raise argparse.ArgumentTypeError(f"{v} is out of range ({lo}..{hi})")
        return v
    return conv


def main(argv=None):
    for st in (sys.stdout, sys.stderr):  # a name the console code page cannot show must not stop the run
        if hasattr(st, "reconfigure"):
            st.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("--offset", type=whole(0), default=0, help="start of the window to read (default 0)")
    ap.add_argument("--max-bytes", type=whole(1), default=65536, help="bytes to read, capped at 1 MiB")
    ap.add_argument("--hex", type=whole(0), default=256, help="bytes to show as hex, capped at 4096")
    ap.add_argument("--strings-min", type=whole(1, 4096), default=4)
    ap.add_argument("--max-strings", type=whole(0, 10 ** 6), default=100)
    ap.add_argument("--json", action="store_true", help="machine readable output")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0

    try:
        st = os.stat(a.file)
    except OSError as e:
        print(f"probe: cannot stat: {e.strerror}", file=sys.stderr)
        return 2
    if not stat.S_ISREG(st.st_mode):
        print("probe: not a regular file (refusing devices, pipes, directories)", file=sys.stderr)
        return 2
    off = max(0, min(a.offset, st.st_size))
    cap = max(0, min(a.max_bytes, HARD_READ_CAP))
    try:
        with open(a.file, "rb") as f:
            f.seek(off)
            buf = f.read(cap)
    except OSError as e:
        print(f"probe: cannot read {a.file}: {e.strerror or e}", file=sys.stderr)
        return 2
    hex_n = max(0, min(a.hex, HARD_HEX_CAP, len(buf)))
    nul = buf.count(0)
    printable = sum(1 for b in buf if 32 <= b < 127 or b in (9, 10, 13))
    ratio = printable / len(buf) if buf else 1.0
    kind = "empty" if not buf else ("text" if nul == 0 and ratio > 0.95 else "binary")
    rep = {
        "file_name": os.path.basename(a.file),
        "size": st.st_size,
        "window": {"offset": off, "read": len(buf), "truncated": off + len(buf) < st.st_size},
        "magic_hex": buf[:16].hex() if off == 0 else None,
        "magic_ascii": "".join(chr(b) if 32 <= b < 127 else "." for b in buf[:16]) if off == 0 else None,
        "guess": kind,
        "nul_bytes": nul,
        "printable_ratio": round(ratio, 3),
        "hexdump": hexdump(buf[:hex_n], off),
        "strings": [{"offset": off + o, "text": s} for o, s in strings(buf, max(1, a.strings_min),
                                                                        max(0, min(a.max_strings, HARD_STRINGS_CAP)))],
    }
    if kind == "text":
        rep["text_hints"] = text_hints(buf)
    elif kind == "binary":
        rep["period_hints"] = period_hints(buf)
    if a.json:
        print(json.dumps(rep, indent=1))
        return 0
    print(f"file      {rep['file_name']}  ({rep['size']} bytes)")
    w = rep["window"]
    print(f"window    offset {w['offset']}, read {w['read']}{' (file continues)' if w['truncated'] else ''}")
    if rep["magic_hex"] is not None:
        print(f"magic     {rep['magic_hex']}  '{rep['magic_ascii']}'")
    print(f"guess     {kind}  (NUL bytes {nul}, printable {ratio:.0%})")
    for k in ("text_hints", "period_hints"):
        if k in rep:
            print(f"{k:<9} {json.dumps(rep[k])}")
    print("hexdump")
    print("\n".join("  " + r for r in rep["hexdump"]))
    print(f"strings (min {a.strings_min}, {len(rep['strings'])} shown)")
    for s in rep["strings"]:
        print(f"  {s['offset']:08x}  {s['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
