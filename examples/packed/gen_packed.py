#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""OWPK: a second invented format, with packed values that cross chunk borders. It describes no real tool's format.

This script stands in for the "original tool" in a controlled run: choose the inputs, then look at the bytes.

    python gen_packed.py OUT.owpk [--points N] [--signals K] [--value CODE] [--compress] [--long-name] [--unfinished]

It writes OUT.owpk and OUT.owpk.csv, the values computed from the formula. Read this source only after you have tried the
analysis skill on the files: the point of the exercise is to find the layout from the bytes.
"""
import argparse
import os
import struct
import sys
import zlib

CHUNK = 47       # payload bytes per chunk before compression; not a multiple of 12 bits, so values are cut at the borders
DT, STEP = 1e-9, 0.001   # seconds per point, volts per code
BITS = 12


def code(signal, point):
    return (point * (7 + 2 * signal) + 300 * signal) % 4096 - 2048


def build(points, signals, value=None, compress=False, long_name=False, unfinished=False):
    names = [f"top/n{s}" for s in range(signals)]
    if long_name and names:
        names[-1] = "top/" + "very_long_instance_name/" * 6 + "out"
    head = struct.pack("<4sBBHdd", b"OWPK", 1, int(compress), signals, DT, STEP)
    head += b"".join(struct.pack("<B", len(n.encode())) + n.encode() for n in names)
    rows = [[code(s, p) if value is None else value for s in range(signals)] for p in range(points)]
    stream = held = 0
    for row in rows:
        for c in row:  # one bit stream, least significant bit first; the point count is not stored
            stream |= (c & (1 << BITS) - 1) << held
            held += BITS
    raw = stream.to_bytes((held + 7) // 8, "little")
    body = b""
    for at in range(0, len(raw), CHUNK):
        piece = raw[at:at + CHUNK]
        if compress:
            piece = zlib.compress(piece)
        body += struct.pack("<H", len(piece)) + piece
    end = b"" if unfinished else struct.pack("<H", 0)  # an empty chunk ends a finished file
    csv = "time," + ",".join(names) + "\n"
    csv += "".join(f"{p * DT:.15e}," + ",".join(f"{c * STEP:.15g}" for c in row) + "\n" for p, row in enumerate(rows))
    return head + body + end, csv


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--points", type=int, default=200)
    ap.add_argument("--signals", type=int, default=3)
    ap.add_argument("--value", type=int, help="every code is this (-2048..2047) instead of the ramp")
    ap.add_argument("--compress", action="store_true", help="the tool's output option: deflate each chunk")
    ap.add_argument("--long-name", action="store_true")
    ap.add_argument("--unfinished", action="store_true", help="as a copy made while the tool was still writing")
    a = ap.parse_args(argv)
    if not (0 <= a.points <= 10 ** 6 and 1 <= a.signals <= 1000):
        print("gen_packed: --points 0..1000000, --signals 1..1000", file=sys.stderr)
        return 2
    if a.value is not None and not -2048 <= a.value <= 2047:  # 12 bits: a wider value would be stored as another one
        print("gen_packed: --value -2048..2047", file=sys.stderr)
        return 2
    data, csv = build(a.points, a.signals, a.value, a.compress, a.long_name, a.unfinished)
    made, done = [], False
    try:
        for path, content in ((a.out, data), (a.out + ".csv", csv.encode())):
            with open(path, "xb") as f:  # never replaces a file
                made.append(path)
                f.write(content)
        done = True
    except OSError as e:
        print(f"gen_packed: {e}", file=sys.stderr)
        return 2
    finally:
        if not done:  # half a result is not left behind
            for path in made:
                os.remove(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
