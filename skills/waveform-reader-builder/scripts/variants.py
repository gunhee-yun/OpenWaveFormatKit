#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write cut, extended and changed copies of a good file, to check what a reader refuses. Python standard library only.

    python variants.py FILE OUTDIR [--cut N ...] [--change OFFSET ...] [--flips N] [--seed S] [--max-total BYTES]

OUTDIR must be new or empty. FILE is only read. The copies keep FILE's extension:
  cut-N          the first N bytes (0, 1, 4, 16, quarters, size-8, size-1 and every --cut)
  append-*       FILE plus one zero byte, plus 8 zero bytes, plus its own last 64 bytes
  change-OFFSET  every bit of the byte at OFFSET inverted (--change; give every count, offset and length field)
  flip-OFFSET-B  bit B of the byte at OFFSET inverted, at N random places (--flips, default 32)
Cut and appended copies must be refused. A changed copy may open: without a checksum nothing can tell.
"""
import argparse
import os
import random
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("outdir")
    ap.add_argument("--cut", type=int, action="append", default=[])
    ap.add_argument("--change", type=int, action="append", default=[])
    ap.add_argument("--flips", type=int, default=32)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-total", type=int, default=2 ** 30, help="refuse to write more than this many bytes (default 1 GiB)")
    a = ap.parse_args(argv)
    if a.flips < 0:
        print("variants: --flips is 0 or more", file=sys.stderr)
        return 2
    try:
        with open(a.file, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            if size == 0:
                print("variants: the input is empty", file=sys.stderr)
                return 2
            cuts = sorted({n for n in [0, 1, 4, 16, size // 4, size // 2, 3 * size // 4, size - 8, size - 1] if 0 <= n < size} | set(a.cut))
            bad = [n for n in cuts + a.change if not 0 <= n < size]
            if bad:
                print(f"variants: {bad[0]} is not an offset inside the {size} bytes of the input", file=sys.stderr)
                return 2
            total = sum(cuts) + (3 + len(a.change) + a.flips) * (size + 64)
            if total > a.max_total:
                print(f"variants: the copies would take about {total} bytes, more than --max-total {a.max_total}; use a smaller file or fewer --flips", file=sys.stderr)
                return 2
            data = f.read()
        os.makedirs(a.outdir, exist_ok=True)
        if os.listdir(a.outdir):
            print(f"variants: {a.outdir} is not empty", file=sys.stderr)
            return 2
        ext = os.path.splitext(a.file)[1]
        count = 0

        def put(name, content):
            nonlocal count
            with open(os.path.join(a.outdir, name + ext), "xb") as out:
                out.write(content)
            count += 1

        def inverted(off, mask):
            b = bytearray(data)
            b[off] ^= mask
            return b

        for n in cuts:
            put(f"cut-{n}", data[:n])
        put("append-zero1", data + bytes(1))
        put("append-zero8", data + bytes(8))
        put("append-tail", data + data[-64:])
        for off in sorted(set(a.change)):
            put(f"change-{off}", inverted(off, 0xFF))
        rng = random.Random(a.seed)
        places = rng.sample(range(8 * len(data)), min(a.flips, 8 * len(data)))
        for p in sorted(places):
            put(f"flip-{p // 8}-{p % 8}", inverted(p // 8, 1 << (p % 8)))
    except OSError as e:
        print(f"variants: {e}", file=sys.stderr)
        return 2
    print(f"{count} copies of {a.file} ({len(data)} bytes) in {a.outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
