#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Dump what an OWV native reader returns for one file as canonical JSONL. Python standard library only.

    python dump.py LIBRARY FILE [--no-data] [--max-data N] [--chunk N] [--stats] --out actual.jsonl
    python dump.py LIBRARY FILE --signal NAME [--x-from A] [--x-to B] [--out view.jsonl]

LIBRARY is the built .dll/.so. The script calls the plugin's C functions directly (ABI 1.0 reader
functions); it does not need OWV. It reads the file only through the plugin. Analog signals only: a digital
signal ends the dump with an "error" line from the plugin.

Names: a reader with full names (owv_signal_name and its capability bit, spec 10.2) is asked for them. One without
gives at most 127 bytes; a longer name, or one ending in ~digits, then arrives as P~#index (P = its beginning). That is
not the signal's name: its line has "shortened": true, and a note on stderr says so. Choose such a signal by #index.

--signal (the escaped name as compare.py prints it, a.b.c, a/b/c or #index; repeatable; a name that fits two signals in any of these forms is exit 2,
with the list to choose from), --x-from and --x-to print a VIEW: only those signals and that x range
(both ends included), found by binary search on x, at most --max-data points each. A view is not a dump: compare.py
refuses it. A view, and --stats on a full dump, also print on stderr the time taken by open, the signal list and the
reads, and the peak memory of the reading process (Python included); with --out also that of the second process, which
writes: both run at once.

--out FILE writes the JSONL as UTF-8 with LF line ends on every system. Prefer it to shell redirection: Windows
PowerShell 5.1 writes UTF-16 with ">" and Python uses the console code page for redirected output, either of
which makes names and units that are not ASCII unreadable for compare.py.
--out never damages your data: it refuses (exit 2, nothing written) a file that is the input, the library, or the same
file through a link, another spelling of the path or a different letter case, a link, and any existing file that it cannot PROVE
is byte for byte an earlier dump of this tool AT THIS PLACE: every dump carries the tool ("written_by"), its own real path ("written_for")
and a sha256 of its whole content ("written_by_check") in its first line, all checked again, under a lock, right before the file is replaced.
A file another tool of the kit stamped (a build manifest) is not a dump of this tool. So a
dump you edited, a file of yours with a copied first line, a copy or rename of a dump (it is a file of yours now: a reference
copy is safe) and a dump of an older kit version are all refused; your own expected.jsonl and the other files of a multi-file input
are safe. --overwrite replaces such a file on purpose, but only when this run SUCCEEDS (never the input or the library). A read-only dump is not replaced
either; a replaced dump keeps the permission bits of the old one. The reader runs in a child process and the output is written
to a new temporary file next to the target (a unique name: a file of yours with a .tmp name is never touched); it is moved
into place only when the run is finished, so a reader that crashes (segmentation fault) leaves nothing behind and the message says so.
A run that does not exit 0 never replaces a file that exists at --out when it is about to publish (checked under the same lock as the
replace, so two runs on one --out cannot undo each other), whatever that file holds, a good older dump included, with or without
--overwrite (--overwrite decides WHAT may be replaced, never WHETHER a failed run may replace it); it says on stderr what happened, prints
the error record there and says the older file is unchanged. When --out does not exist, a plugin refusal of the file at open (exit 3)
writes the error record there (compare.py --expect-error reads it; the record names the input: its name, size and sha256, so
compare.py can check that the record is about the file you dumped; the message says so); a failure after the file line was written writes
nothing at all.
A missing input is refused before anything is written. To dump several damaged files, give each its own --out name.

Exit code: 0 = dumped. 3 = the plugin refused the file or failed part way and an error record was printed (stdout) or written
to the new --out file. 4 = with --out: NOTHING was written, the older file at --out is unchanged (a refusal or failure while the
file exists, a failure part way, a crash of the reader): do not read --out after a 4 as this run's result. 2 = usage or library
problem or a refused --out (also a library without the ABI functions).

WARNING: this loads and runs native code. Only run it on a library you built yourself from source you read.
"""
import argparse
import ctypes as C
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from array import array

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # also under python -I
import owfk_safeio as safeio  # noqa: E402

# the exit codes of this tool: one constant per code, used for what the process returns AND in every message that names it
EXIT_OK, EXIT_USAGE, EXIT_RECORD, EXIT_NOTHING = 0, 2, 3, 4
MARK = "OpenWaveFormatKit dump.py"  # names the writer in the first line of every dump (part of the proof with written_by_check: another tool's stamped file is not a dump)
ZEROS = "0" * 64  # placeholder of the stamp that the --out parent fills in with the sha256 of the finished file
CODES = {0: "OK", 1: "NOT_OURS", 2: "CORRUPT", 3: "IO", 4: "UNSUPPORTED", 5: "LIMIT", 6: "BUFFER", 7: "ARG", 8: "INTERNAL"}
NAN_CANON = struct.unpack("<d", struct.pack("<Q", 0x7FF8000000000000))[0]


class Info(C.Structure):
    _fields_ = [("struct_size", C.c_uint32), ("abi_version", C.c_uint32), ("capabilities", C.c_uint32),
                ("reserved", C.c_uint32), ("id", C.c_char * 64), ("name", C.c_char * 64),
                ("version", C.c_char * 32), ("license", C.c_char * 64), ("extensions", C.c_char * 128)]


class Signal(C.Structure):
    _fields_ = [("struct_size", C.c_uint32), ("reserved", C.c_uint32), ("name", C.c_char * 128),
                ("unit", C.c_char * 16), ("samples", C.c_uint64)]


class Axis(C.Structure):
    _fields_ = [("struct_size", C.c_uint32), ("reserved", C.c_uint32), ("name", C.c_char * 32), ("unit", C.c_char * 16)]


def split_name(full):
    """Escaped full name (spec 2.4) -> list of hierarchy components."""
    parts, cur, i = [], [], 0
    while i < len(full):
        ch = full[i]
        if ch == "\\" and i + 1 < len(full):
            cur.append(full[i + 1])
            i += 2
            continue
        if ch == ".":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return parts


def esc_name(parts):
    """The full name as OWV spec 2.4 writes it: components joined by ".", a "." or "\\" inside one escaped."""
    return ".".join(c.replace("\\", "\\\\").replace(".", "\\.") for c in parts)


def signals_named(target, sigs, by_index=True):
    """The signals (dicts with "i" and "name", a list of components) that `target` fits. More than one is ambiguous: never take the first.
    Every form counts and none goes first: the escaped name, the plain a.b.c and a/b/c. "#3" is the index, and both the signal called
    "#3" and signal 3 when there are two such. compare.py and dump.py hold the same text of esc_name() and this function."""
    hit = [s for s in sigs if target in (esc_name(s["name"]), ".".join(s["name"]), "/".join(s["name"]))]
    if by_index and re.match(r"^#\d{1,9}$", target):
        hit += [s for s in sigs if s["i"] == int(target[1:]) and s not in hit]
    return hit


def num(v):
    return "nan" if v != v else ("inf" if v > 0 and v == float("inf") else "-inf" if v == float("-inf") else v)


OUT = sys.stdout
STAMP = [False]  # the child process of --out puts the placeholder into the first line
MIDWAY = []  # filled when the reader fails after the file line was written: the result is not complete
ERROR = []   # the error record of the run (a refusal at open, or a failure part way), for stderr


def out(obj):
    print(json.dumps(obj, separators=(",", ":"), ensure_ascii=False), file=OUT)


def peak_memory():
    """Peak resident memory of this process in bytes, or None."""
    try:
        if os.name == "nt":
            class Counters(C.Structure):
                _fields_ = [("cb", C.c_uint32), ("faults", C.c_uint32)] + [(n, C.c_size_t) for n in
                            ("peak", "ws", "qpp", "qp", "qnpp", "qnp", "page", "peakpage")]
            c = Counters()
            c.cb = C.sizeof(c)
            k32, psapi = C.WinDLL("kernel32"), C.WinDLL("psapi")
            k32.GetCurrentProcess.restype = C.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [C.c_void_p, C.POINTER(Counters), C.c_uint32]
            return c.peak if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), C.byref(c), c.cb) else None
        if os.path.exists("/proc/self/status"):  # ru_maxrss would keep the parent's peak across exec
            with open("/proc/self/status") as f:
                return next(int(ln.split()[1]) * 1024 for ln in f if ln.startswith("VmHWM:"))
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r if sys.platform == "darwin" else r * 1024
    except Exception:  # a figure for information must never fail the run
        return None


def mib(mem):
    return "unknown" if mem is None else "%.1f MiB" % (mem / 2 ** 20)


def print_stats(spent):
    print(f"dump: open {spent['open']:.3f} s, signal list {spent['list']:.3f} s, reads {spent['read']:.3f} s, "
          f"peak memory {mib(peak_memory())} (the reading process, Python included)", file=sys.stderr)


def declare(lib):
    """argtypes for every call: without them Python passes sample positions as 32-bit ints (fails at 2**32)."""
    u64, u32, P = C.c_uint64, C.c_uint32, C.POINTER
    sig = {"owv_get_info": [P(Info)], "owv_open": [C.c_char_p, P(u64)], "owv_last_error": [C.c_char_p, u32],
           "owv_close": [u64], "owv_axis_info": [u64, P(Axis)], "owv_signal_count": [u64, P(u32)],
           "owv_signal_info": [u64, u32, P(Signal)],
           "owv_read": [u64, u32, u64, u64, P(C.c_double), P(C.c_double), P(u64)]}
    if hasattr(lib, "owv_signal_name"):  # ABI 1.1, optional
        sig["owv_signal_name"] = [u64, u32, C.c_char_p, u32, P(u32)]
    for name, types in sig.items():
        f = getattr(lib, name)  # AttributeError when the library is not an OWV reader
        f.argtypes, f.restype = types, C.c_int


CAP_LONGNAME = 0x10
MAX_NAME = 1 << 20  # as OWV: a longer name means a broken plugin


def signal_name(timed, has_full, h, i, s):
    """(name, shortened) of signal i, or None when the reader's owv_signal_name fails. s is its owv_signal."""
    if not has_full:
        name = s.name.decode("utf-8", "replace")
        return name, name.endswith(f"~{i}")  # spec 2.4: only a shortened name ends in ~digits, and they are its own index
    need, size = C.c_uint32(0), 256
    for _ in range(2):
        buf = C.create_string_buffer(size)
        rc = timed("list", "owv_signal_name", h, i, buf, size, C.byref(need))
        if rc == 6 and size < need.value <= MAX_NAME:  # E_BUFFER: once more with the size it asks for
            size = need.value
            continue
        if rc or not 1 < need.value == len(buf.value) + 1:
            return None
        try:
            return buf.value.decode("utf-8"), False
        except UnicodeDecodeError:
            return None
    return None


def name_fields(name, shortened):
    return {"name": split_name(name), "shortened": True} if shortened else {"name": split_name(name)}


def int_in(lo, hi):
    def conv(text):
        try:
            v = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a whole number")
        if not lo <= v <= hi:
            raise argparse.ArgumentTypeError(f"{v} is out of range ({lo}..{hi})")
        return v
    return conv


READER_WARNING = ("warning: a reader is native code with your user rights: it can read, change or delete your files and send data out.\n"
                  "No sandbox. Run only one built from source you read, or checked and from a source you trust; a SHA-256 match is not safety.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("library")
    ap.add_argument("file")
    ap.add_argument("--no-data", action="store_true", help="print hashes only")
    ap.add_argument("--max-data", type=int_in(0, 10 ** 9), default=100000, help="samples per signal printed as data (0..1000000000, default 100000)")
    ap.add_argument("--chunk", type=int_in(1, 65536), default=4096, help="samples per owv_read call (1..65536)")
    ap.add_argument("--signal", action="append", default=[], metavar="NAME", help="view only this signal (a.b.c, a/b/c or #index; repeatable)")
    ap.add_argument("--x-from", type=float, help="view: first x, included")
    ap.add_argument("--x-to", type=float, help="view: last x, included")
    ap.add_argument("--stats", action="store_true", help="print open and read time and peak memory on stderr (a view always does)")
    ap.add_argument("--out", help="write the JSONL to this file (UTF-8, \\n) instead of stdout")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing --out file that is not provably an unedited earlier dump, when this run succeeds (a failed run replaces nothing; never the input or the library)")
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)  # internal: the child process that talks to the reader
    ap.add_argument("--written-for", default="", help=argparse.SUPPRESS)  # internal: the place the stamp is bound to
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else EXIT_OK
    MIDWAY.clear()
    ERROR.clear()
    safeio.console()
    if any(v is not None and v != v for v in (a.x_from, a.x_to)):
        print("dump: --x-from and --x-to need a number, not nan", file=sys.stderr)
        return EXIT_USAGE
    if not os.path.isfile(a.file):
        print(f"dump: the input {a.file} is not an existing file; nothing was written", file=sys.stderr)
        return EXIT_USAGE
    if a.worker:  # child of --out: writes the stream to its stdout (the temporary file); 4 = failed part way, 3 = refused at open
        STAMP[0] = a.written_for or True
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        rc = run_checked(a)
        return EXIT_NOTHING if rc == EXIT_RECORD and MIDWAY else rc
    print(READER_WARNING, file=sys.stderr, flush=True)  # once, by the process the user started
    if a.out:
        return to_file(a)
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    return run_checked(a)


def run_checked(a):
    """run(), but a full disk or a closed pipe is a message and exit 2, not a traceback."""
    try:
        rc = run(a)
        sys.stdout.flush()
        return rc
    except OSError as e:
        if e.errno is None:  # not the output: ctypes reports a crash of the reader (access violation) this way
            raise
        print(f"dump: cannot write the output: {e.strerror or e}", file=sys.stderr)
        return EXIT_USAGE


def last_line(path):
    """The last line of the dump when it is short, as an error record is. Only the end is read: a dump can be gigabytes."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - (1 << 16)))
            lines = f.read().splitlines()
        return lines[-1].decode("utf-8", "replace").replace(',"written_by_check":"' + ZEROS + '"', "") if lines else ""
    except OSError:
        return ""


def to_file(a):
    """--out: the reader runs in a child process that writes into a new temporary file; the result replaces --out only when all went well."""
    try:
        st = safeio.Staged(a.out, text=False, protect=(a.file, a.library), ours=lambda p: safeio.stamp_ok(p, tool=MARK), overwrite=a.overwrite)
    except safeio.Refused as e:
        print("dump:", e, file=sys.stderr)
        return EXIT_USAGE
    except OSError as e:
        print(f"dump: cannot write {a.out}: {e.strerror or e}", file=sys.stderr)
        return EXIT_USAGE
    with st:
        key = safeio.target_key(st.target)
        cmd = [sys.executable, "-I", os.path.abspath(__file__), "--worker", "--written-for", key, a.library, a.file, "--max-data", str(a.max_data), "--chunk", str(a.chunk)]
        if a.no_data:
            cmd.append("--no-data")
        cmd += [f"--signal={n}" for n in a.signal]
        cmd += [f"--{k}={v!r}" for k, v in (("x-from", a.x_from), ("x-to", a.x_to)) if v is not None]
        if a.stats:
            cmd.append("--stats")
        try:
            st.file.flush()
            rc = subprocess.call(cmd, stdout=st.file)
        except OSError as e:
            print(f"dump: cannot start the reader process: {e.strerror or e}; nothing was written", file=sys.stderr)
            return EXIT_USAGE
        st.finish()
        rec = last_line(st.tmp)
        err = f"; the error record: {rec}" if rc in (EXIT_RECORD, EXIT_NOTHING) and rec else ""
        if rc == EXIT_USAGE:
            return EXIT_USAGE
        if rc == EXIT_NOTHING:
            print(f"dump: the dump failed part way; nothing was written to {a.out}, an older file there is unchanged (exit {EXIT_NOTHING}){err}", file=sys.stderr)
            return EXIT_NOTHING
        if rc not in (EXIT_OK, EXIT_RECORD):
            print(f"dump: the reader process ended abnormally (exit status {rc}: a crash inside the plugin); nothing was written to {a.out}, "
                  "an older file there is unchanged", file=sys.stderr)
            return EXIT_NOTHING
        lockname = ".owfk-dump-" + hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16] + ".lock"
        try:  # the decision "may this replace what is there" and the replace are one step: no other run can come between
            with safeio.Lock(os.path.dirname(st.target), lockname):
                if rc == EXIT_RECORD and os.path.lexists(st.target):  # --overwrite does not change this: a failed run replaces nothing
                    print(f"dump: the plugin refused the file (a new {a.out} would hold its error record, exit {EXIT_RECORD}), but {a.out} exists and was NOT replaced: "
                          f"nothing was written, it is unchanged, exit {EXIT_NOTHING} "
                          f"(use another --out name to keep the error record; --overwrite replaces a file only when the run succeeds){err}", file=sys.stderr)
                    return EXIT_NOTHING
                safeio.stamp(st.tmp)
                st.publish()
        except (safeio.Refused, OSError, ValueError) as e:
            print(f"dump: {e}", file=sys.stderr)
            return EXIT_USAGE
        if rc == EXIT_RECORD:
            print(f"dump: the plugin refused the file (exit {EXIT_RECORD}); {a.out} now holds that error record{err}", file=sys.stderr)
        elif a.stats or a.signal or a.x_from is not None or a.x_to is not None:  # the child has printed its own figure
            print(f"dump: peak memory of the writing process {mib(peak_memory())} (it waits for the reading process and puts the file in place; "
                  "both run at once, so the run needs at most the two figures together)", file=sys.stderr)
        return rc


def run(a):
    chunk = a.chunk
    try:
        lib = C.CDLL(os.path.abspath(a.library))
        declare(lib)
    except (OSError, AttributeError) as e:
        print(f"dump: cannot load library or it is not an OWV reader: {e}", file=sys.stderr)
        return EXIT_USAGE

    def call(name, *args):
        return getattr(lib, name)(*args)

    info = Info()
    info.struct_size = C.sizeof(Info)
    rc = call("owv_get_info", C.byref(info))
    if rc:
        print(f"dump: owv_get_info returned {CODES.get(rc, rc)}", file=sys.stderr)
        return EXIT_USAGE
    h = C.c_uint64(0)
    view = bool(a.signal) or a.x_from is not None or a.x_to is not None
    spent = {"open": 0.0, "list": 0.0, "read": 0.0}

    def timed(key, name, *args):
        t = time.perf_counter()
        r = call(name, *args)
        spent[key] += time.perf_counter() - t
        return r

    rc = timed("open", "owv_open", os.path.abspath(a.file).encode("utf-8"), C.byref(h))
    if rc:
        msg = C.create_string_buffer(512)
        call("owv_last_error", msg, 512)
        rec = {"type": "error", "code": CODES.get(rc, str(rc)), "message": msg.value.decode("utf-8", "replace"), "written_by": MARK}
        try:  # which input this refusal is about: compare.py --expect-error checks it, so a stale record of another file cannot pass
            rec["input"] = {"name": os.path.basename(a.file), "size": os.path.getsize(a.file), "sha256": safeio.file_sha256(a.file)}
            rec["reader"] = {"name": os.path.basename(a.library), "sha256": safeio.file_sha256(a.library)}  # which build refused it: a record of an older build must not pass for this one
        except OSError:
            pass
        if STAMP[0]:
            rec["written_by_check"], rec["written_for"] = ZEROS, STAMP[0]
        ERROR.append(json.dumps(rec, separators=(",", ":"), ensure_ascii=False))
        out(rec)
        return EXIT_RECORD
    has_full = bool(info.capabilities & CAP_LONGNAME) and hasattr(lib, "owv_signal_name")
    short = []  # indices whose name the reader could only give shortened
    try:
        axis, n = Axis(), C.c_uint32(0)
        axis.struct_size = C.sizeof(Axis)
        if call("owv_axis_info", h, C.byref(axis)) or call("owv_signal_count", h, C.byref(n)):
            print("dump: axis/count failed", file=sys.stderr)
            return EXIT_USAGE
        head = {"type": "view" if view else "file", "axis": {"name": axis.name.decode("utf-8", "replace"), "unit": axis.unit.decode("utf-8", "replace")}, "signals": n.value, "written_by": MARK}
        if STAMP[0]:
            head["written_by_check"], head["written_for"] = ZEROS, STAMP[0]
        chosen = None
        if a.signal:
            listed = []
            for i in range(n.value):
                s = Signal()
                s.struct_size = C.sizeof(Signal)
                if timed("list", "owv_signal_info", h, i, C.byref(s)):
                    print(f"dump: owv_signal_info failed for signal {i}", file=sys.stderr)
                    return EXIT_USAGE
                got_name = signal_name(timed, has_full, h, i, s)
                if got_name is None:
                    print(f"dump: owv_signal_name failed for signal {i}", file=sys.stderr)
                    return EXIT_USAGE
                listed.append(dict(name_fields(*got_name), i=i))
            chosen = set()
            for target in a.signal:
                hit = signals_named(target, listed)
                if not hit:
                    print(f"dump: no signal is called {target!r}", file=sys.stderr)
                    return EXIT_USAGE
                if len(hit) > 1:
                    print(f"dump: --signal {target!r} fits {len(hit)} signals: {', '.join('#%d %s' % (s['i'], esc_name(s['name'])) for s in hit)}; "
                          "give its #index, or a spelling of the name that fits it alone", file=sys.stderr)
                    return EXIT_USAGE
                chosen.add(hit[0]["i"])
                if hit[0].get("shortened") and target != f"#{hit[0]['i']}":
                    print(f"dump: note: --signal {target!r} is the shortened name of #{hit[0]['i']}, not a real name; a signal really called that "
                          "would be another one", file=sys.stderr)
        out(head)
        for i in range(n.value):
            if chosen is not None and i not in chosen:
                continue
            s = Signal()
            s.struct_size = C.sizeof(Signal)
            if timed("list", "owv_signal_info", h, i, C.byref(s)):
                ERROR.append(json.dumps({"type": "error", "i": i, "code": "SIGNAL_INFO"}))
                out({"type": "error", "i": i, "code": "SIGNAL_INFO"})
                MIDWAY.append(f"signal {i}: owv_signal_info failed")
                return EXIT_RECORD
            got_name = signal_name(timed, has_full, h, i, s)
            if got_name is None:
                rec = {"type": "error", "i": i, "code": "SIGNAL_NAME"}
                ERROR.append(json.dumps(rec))
                out(rec)
                MIDWAY.append(f"signal {i}: owv_signal_name failed")
                return EXIT_RECORD
            named = name_fields(*got_name)
            if got_name[1]:
                short.append(i)
            if view:
                rec = view_signal(a, timed, h, i, s, named)
                if rec["type"] == "error":
                    ERROR.append(json.dumps(rec, separators=(",", ":")))
                    out(rec)
                    MIDWAY.append(f"signal {i}: {rec['message']}")
                    return EXIT_RECORD
                out(rec)
                continue
            sha, data, got = hashlib.sha256(), [], 0
            while got < s.samples:
                want = min(chunk, s.samples - got)
                xs, ys = (C.c_double * want)(), (C.c_double * want)()
                ret = C.c_uint64(0)
                rc = timed("read", "owv_read", h, i, got, want, xs, ys, C.byref(ret))
                if rc or ret.value == 0 or ret.value > want:
                    why = "read failed" if rc or ret.value == 0 else f"the reader returned {ret.value} samples but {want} were asked for"
                    rec = {"type": "error", "i": i, "code": CODES.get(rc, str(rc)) if rc else "INTERNAL", "message": "%s at sample %d" % (why, got)}
                    ERROR.append(json.dumps(rec, separators=(",", ":")))
                    out(rec)
                    MIDWAY.append(f"signal {i}, sample {got}: {CODES.get(rc, str(rc))}")
                    return EXIT_RECORD
                x, y = array("d", xs[:ret.value]), array("d", ys[:ret.value])
                ys_list = [NAN_CANON if v != v else v for v in y]
                z = array("d", bytes(16 * len(x)))
                z[0::2], z[1::2] = x, array("d", ys_list)
                if sys.byteorder == "big":
                    z.byteswap()
                sha.update(z.tobytes())
                if not a.no_data and got < a.max_data:
                    data += [[num(xv), num(yv)] for xv, yv in zip(xs[:ret.value], ys[:ret.value])][: a.max_data - got]
                got += ret.value
            rec = {"type": "signal", "i": i, **named, "kind": "analog", "width": 1,
                   "unit": s.unit.decode("utf-8", "replace"), "interp": "linear", "time": "double", "ts": None,
                   "samples": s.samples, "sha256": sha.hexdigest()}
            if not a.no_data:
                rec["data"] = data
            out(rec)
    finally:
        call("owv_close", h)
    if short:
        print(f"dump: note: {len(short)} signal name(s) are shortened ({', '.join('#%d' % i for i in short[:10])}{', ...' if len(short) > 10 else ''}): "
              "the reader has no owv_signal_name, so P~index stands for a name that begins with P; it is not the real name. Choose such a signal by #index", file=sys.stderr)
    if view or a.stats:
        print_stats(spent)
    return 0


def view_signal(a, timed, h, i, s, named):
    """One signal's points with x inside [--x-from, --x-to]. x never decreases, so both ends are found by binary search."""
    def read(start, want):
        xs, ys, ret = (C.c_double * want)(), (C.c_double * want)(), C.c_uint64(0)
        rc = timed("read", "owv_read", h, i, start, want, xs, ys, C.byref(ret))
        if rc or not 0 < ret.value <= want:
            raise ReadFailed(rc, start)
        return xs[:ret.value], ys[:ret.value]

    def first_where(past):
        lo, hi = 0, s.samples
        while lo < hi:
            mid = (lo + hi) // 2
            if past(read(mid, 1)[0][0]):
                hi = mid
            else:
                lo = mid + 1
        return lo

    try:
        lo = 0 if a.x_from is None else first_where(lambda x: x >= a.x_from)
        hi = s.samples if a.x_to is None else max(lo, first_where(lambda x: x > a.x_to))
        data, at, end = [], lo, min(hi, lo + a.max_data)
        while at < end and not a.no_data:
            xs, ys = read(at, min(a.chunk, end - at))
            data += [[num(u), num(v)] for u, v in zip(xs, ys)]
            at += len(xs)
    except ReadFailed as e:
        rc, start = e.args
        return {"type": "error", "i": i, "code": CODES.get(rc, str(rc)) if rc else "INTERNAL", "message": "read failed at sample %d" % start}
    return {"type": "signal", "i": i, **named, "unit": s.unit.decode("utf-8", "replace"),
            "samples": s.samples, "first": lo, "in_range": hi - lo, "data": data}


class ReadFailed(Exception):
    pass


if __name__ == "__main__":
    sys.exit(main())
