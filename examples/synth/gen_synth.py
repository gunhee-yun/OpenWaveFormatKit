#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate the OWSY example format: sample files, independently computed expected values, and broken files.

OWSY is an invented toy format made for this kit. It describes no real tool's format.

    python gen_synth.py OUTDIR

Writes into OUTDIR:
    basic.owsy, basic.expected.jsonl      5 signals x 200 samples (f64 and f32, a NaN gap, hierarchy, "." in a name, a non-ASCII name and unit)
    basic.csv                             a rounded CSV export of 4 of the 5 signals (what the original tool would write)
    chunked.owsy                          the same values stored in blocks of 64 samples (use basic.expected.jsonl)
    empty.owsy, empty.expected.jsonl      2 signals x 0 samples
    bad/*.owsy, bad/expected_status.json  damaged files and the result each one must produce

The expected files are computed from the formulas below, NOT by reading the .owsy files back.
Python standard library only. Deterministic: the same command always gives the same bytes.

    python gen_synth.py OUTDIR [--overwrite]

Your files are safe. Every file is computed first. A file of the same name that already sits in OUTDIR is left alone when
it holds exactly the bytes this script would write (the output is deterministic); when it differs (you edited it, or it is
another file) the script stops before writing anything and lists the files. --overwrite replaces them on purpose. Files
of other names in OUTDIR are never touched. Each file is written to a new temporary file with a unique name in its folder
and moved into place when complete, so an interrupted run leaves no half file and nothing else changes.
"""
import argparse
import hashlib
import json
import os
import random
import struct
import sys

sys.dont_write_bytecode = True  # running a tool must not create a __pycache__ inside the kit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # also under python -I
import owfk_safeio as safeio  # noqa: E402

MAGIC = b"OWSY"
T0, DT = 0.0, 1e-9
NAN_CANON = struct.pack("<Q", 0x7FF8000000000000)
PLAN = {}  # relative path -> bytes: everything the script writes, computed before the first file is touched


def put(path, data):
    PLAN[path] = data


def flush(out, overwrite):
    """Write PLAN into out. Refuse (writing nothing) when a file there differs from what would be written."""
    clash = []
    for rel, data in PLAN.items():
        path = os.path.join(out, rel)
        if os.path.lexists(path):
            try:
                same = os.path.isfile(path) and not os.path.islink(path) and open(path, "rb").read() == data
            except OSError:
                same = False
            if not same:
                clash.append(rel)
    if clash and not overwrite:
        sys.exit(f"gen_synth: {len(clash)} file(s) in {out} differ from what this script writes ({', '.join(clash[:8])}{' ...' if len(clash) > 8 else ''}); "
                 "nothing was written. Use a new or empty folder, or --overwrite to replace them.")
    try:
        os.makedirs(os.path.join(out, "bad"), exist_ok=True)  # the folders of the output; created only after the check above
    except OSError as e:
        sys.exit(f"gen_synth: cannot create the folder {os.path.join(out, 'bad')}: {e}")
    staged, items = [], []
    try:  # 1. every file is written completely to its own temporary file; 2. all are moved in together (or none)
        for rel, data in PLAN.items():
            path = os.path.join(out, rel)
            if os.path.isfile(path) and rel not in clash:
                continue  # already exactly this content
            st = safeio.Staged(path, overwrite=True)  # the clash check above is the decision (--overwrite or a new file)
            staged.append(st)
            st.file.write(data)
            st.finish()
            items.append((st.tmp, st.target, dict(overwrite=True)))
        safeio.publish_all(items)
        for st in staged:
            st.done = True
    except safeio.NotRestored as e:
        sys.exit(f"gen_synth: cannot write the files: {e}")
    except (safeio.Refused, OSError) as e:
        sys.exit(f"gen_synth: cannot write the files: {e}; every file in {out} is as it was")
    finally:
        for st in staged:
            st.close()

# name = components joined by "/" (stored), unit, dtype (0 = f64, 1 = f32)
BASIC = [
    ("top/vin", "V", 0, lambda i, r: 1.8 * (abs(i % 50 - 25) / 12.5 - 1)),  # triangle wave: + - * / only, so every platform gets the same bits
    ("top/core.0/vout", "V", 0, lambda i, r: float("nan") if 100 <= i < 103 else 0.01 * i + (r.random() - 0.5) * 0.001),
    ("top/iload", "A", 1, lambda i, r: 1e-3 * (i % 7)),
    ("clk", "", 0, lambda i, r: 1.0 if (i // 5) % 2 else 0.0),
    ("top/온도", "µA", 0, lambda i, r: 1.0 * (i % 11)),  # non-ASCII name and unit
]
EMPTY = [("a/b", "V", 0, None), ("c", "", 1, None)]


def pack_file(sigs, n, magic=MAGIC, version=1, n_sig=None, dtype_override=None, chunk=None, t0=T0, dt=DT):
    n_sig = len(sigs) if n_sig is None else n_sig
    out = bytearray(struct.pack("<4sHHIIdd", magic, version, 1 if chunk else 0, n_sig, n, t0, dt))
    if chunk:
        out += struct.pack("<I", chunk)
    for name, unit, dt, _ in sigs:
        nb, ub = name.encode(), unit.encode()
        out += struct.pack("<H", len(nb)) + nb + struct.pack("<B", len(ub)) + ub
        out += struct.pack("<B", dt if dtype_override is None else dtype_override)
    return out


def values(sigs, n):
    r = random.Random(7)
    cols = []
    for name, unit, dt, fn in sigs:
        col = []
        for i in range(n):
            v = fn(i, r)
            if dt == 1:  # what an f32 file really holds
                v = struct.unpack("<f", struct.pack("<f", v))[0]
            col.append(v)
        cols.append(col)
    return cols


def write_owsy(path, sigs, n, chunk=None):
    cols = values(sigs, n) if n else [[] for _ in sigs]
    buf = pack_file(sigs, n, chunk=chunk)
    # unchunked = one block holding all samples
    for lo in range(0, n, chunk or n or 1):
        hi = min(lo + (chunk or n), n)
        for (name, unit, dt, _), col in zip(sigs, cols):
            buf += b"".join(struct.pack("<d" if dt == 0 else "<f", v) for v in col[lo:hi])
    put(path, bytes(buf))
    return buf, cols


def write_expected(path, sigs, n, cols):
    lines = [{"type": "file", "axis": {"name": "time", "unit": "s"}, "signals": len(sigs)}]
    for k, ((name, unit, dt, _), col) in enumerate(zip(sigs, cols)):
        h, data = hashlib.sha256(), []
        for i, y in enumerate(col):
            x = T0 + i * DT
            h.update(struct.pack("<d", x) + (NAN_CANON if y != y else struct.pack("<d", y)))
            data.append([x, "nan" if y != y else y])
        lines.append({"type": "signal", "i": k, "name": name.split("/"), "kind": "analog", "width": 1,
                      "unit": unit, "interp": "linear", "time": "double", "ts": None, "samples": n,
                      "sha256": h.hexdigest(), "data": data})
    put(path, "".join(json.dumps(ln, separators=(",", ":")) + "\n" for ln in lines).encode("utf-8"))


def write_csv(path, sigs, n, cols, skip=("top/core.0/vout",)):
    """What an export from the original tool looks like: rounded, one shared time column, the header is the signal name.
    Written from the expected values (formulas), not by reading any .owsy file. Left out: the signal with the NaN gap."""
    keep = [k for k, s in enumerate(sigs) if s[0] not in skip]
    head = ["time (s)"] + [sigs[k][0] for k in keep]  # the header is the signal's name, exactly: compare.py reads no unit and no v(...) wrapper
    rows = [",".join(head)] + [",".join(["%.6e" % (T0 + i * DT)] + ["%.5e" % cols[k][i] for k in keep]) for i in range(n)]
    put(path, ("\n".join(rows) + "\n").encode("utf-8"))


def main(out, overwrite=False):
    safeio.console()
    if os.path.lexists(out) and not os.path.isdir(out):
        sys.exit(f"gen_synth: {out} is a file, not a folder")
    PLAN.clear()
    n = 200
    buf, cols = write_owsy("basic.owsy", BASIC, n)
    write_expected("basic.expected.jsonl", BASIC, n, cols)
    write_csv("basic.csv", BASIC, n, cols)
    write_owsy("chunked.owsy", BASIC, n, chunk=64)
    _, ecols = write_owsy("empty.owsy", EMPTY, 0)
    write_expected("empty.expected.jsonl", EMPTY, 0, ecols)

    hdr_len = len(pack_file(BASIC, n))
    bad = {  # file -> (bytes, acceptable result names)
        "bad_magic.owsy": (b"XXXX" + bytes(buf[4:]), ["NOT_OURS"]),
        "tiny.owsy": (b"OW", ["NOT_OURS"]),
        "truncated_header.owsy": (bytes(buf[:20]), ["CORRUPT"]),
        "truncated_table.owsy": (bytes(buf[:hdr_len - 5]), ["CORRUPT"]),
        "truncated_data.owsy": (bytes(buf[:-100]), ["CORRUPT"]),
        "trailing_bytes.owsy": (bytes(buf) + b"\0" * 8, ["CORRUPT"]),
        "huge_signal_count.owsy": (bytes(pack_file(BASIC, n, n_sig=0xFFFFFFFF)) + bytes(buf[hdr_len:]), ["CORRUPT", "LIMIT"]),
        "huge_sample_count.owsy": (bytes(pack_file(BASIC, 0xFFFFFFFF)), ["CORRUPT", "LIMIT"]),
        "bad_dtype.owsy": (bytes(pack_file(BASIC, n, dtype_override=9)) + bytes(buf[hdr_len:]), ["UNSUPPORTED", "CORRUPT"]),
        "duplicate_names.owsy": (bytes(pack_file(BASIC[:1] * 2, n)) + bytes(buf[hdr_len:hdr_len + 2 * n * 8]), ["CORRUPT"]),  # right size: only the repeated name is wrong
        "nul_in_name.owsy": (bytes(buf).replace(b"top/vin", b"top/v\x00n", 1), ["CORRUPT"]),
        "infinite_last_x.owsy": (bytes(pack_file(BASIC[:1], 3, t0=1e308, dt=1e308)) + bytes(24), ["CORRUPT"]),
        "bad_utf8_name.owsy": (bytes(buf).replace(b"top/vin", b"top/v\xffn", 1), ["CORRUPT"]),
        "future_version.owsy": (bytes(pack_file(BASIC, n, version=2)) + bytes(buf[hdr_len:]), ["UNSUPPORTED"]),
    }
    status = {}
    for name, (data, ok) in bad.items():
        put(os.path.join("bad", name), data)
        status[name] = ok
    put(os.path.join("bad", "expected_status.json"), (json.dumps(status, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    flush(out, overwrite)


def cli(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdir", metavar="OUTDIR", help="the folder to write into (created if missing)")
    ap.add_argument("--overwrite", action="store_true", help="replace files of the same name that differ from what this script writes")
    a = ap.parse_args(argv)
    if a.outdir.startswith("-"):  # `gen_synth.py -- --help` would create a folder named --help
        ap.error(f"OUTDIR {a.outdir!r} starts with a dash; write ./{a.outdir} if you really mean a folder with that name")
    main(a.outdir, a.overwrite)


if __name__ == "__main__":
    cli()
