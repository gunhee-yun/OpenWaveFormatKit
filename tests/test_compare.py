#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Regression tests for compare.py: a wrong, malformed or doctored output must never be reported as MATCH.

    python tests/test_compare.py                    test the compare.py in this kit
    OWFK_COMPARE=path/to/other_compare.py python tests/test_compare.py     test another copy (e.g. an old one)

Uses only examples/synth/sample/basic.expected.jsonl as the base. Exit 0 = all pass.
"""
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
COMPARE = os.environ.get("OWFK_COMPARE") or os.path.join(KIT, "skills", "waveform-reader-builder", "scripts", "compare.py")
BASE = os.path.join(KIT, "examples", "synth", "sample", "basic.expected.jsonl")


def lines_of(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def run(tmp, name, exp, act, *flags):
    paths = []
    for tag, ls in (("exp", exp), ("act", act)):
        if ls is None:
            continue
        p = os.path.join(tmp, f"{name}.{tag}.jsonl")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join((l if isinstance(l, str) else json.dumps(l, separators=(",", ":"))) + "\n" for l in ls))
        paths.append(p)
    r = subprocess.run([sys.executable, "-I", COMPARE, *flags, *paths], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return r.returncode, r.stdout + r.stderr


def main():
    base = lines_of(BASE)
    sig = [i for i, l in enumerate(base) if l["type"] == "signal"]
    results = []

    def case(name, got, ok, detail=""):
        results.append(ok)
        print(("PASS" if ok else "FAIL"), name, "" if ok else f"-> rc={got[0]} {got[1][-300:]!r} {detail}")

    with tempfile.TemporaryDirectory(prefix="owfk-cmp-") as tmp:
        def go(name, exp, act, *flags):
            return run(tmp, name, exp, act, *flags)

        def mod(fn):
            c = copy.deepcopy(base)
            fn(c)
            return c

        g = go("same", base, base)
        case("identical streams match", g, g[0] == 0 and "MATCH" in g[1])

        # four ways a doctored or malformed output could once pass
        g = go("a", base, mod(lambda c: c[sig[0]]["data"][0].__setitem__(1, 999)))
        case("(a) a doctored data value with the hash kept is not a match", g, g[0] == 1 and "MATCH" not in g[1].replace("DIFFERENT", ""))
        g = go("b", base, mod(lambda c: c.append(copy.deepcopy(c[sig[0]]))))
        case("(b) a duplicate signal index is not a match", g, g[0] == 1 and "already has" in g[1] and "b.act.jsonl: line" in g[1] and "field i" in g[1])
        g = go("c", base, mod(lambda c: c.append({"type": "error", "code": "CORRUPT", "message": "late"})))
        case("(c) a late error line is not a match", g, g[0] == 1 and "error line" in g[1])
        g = go("d", mod(lambda c: c.pop(0)), base)
        case("(d) an expected file without its header is rejected (exit 2)", g, g[0] == 2 and "no file line" in g[1] and "d.exp.jsonl" in g[1])

        # the same wrong value on both sides must not pass: every field is checked against the documented canonical form
        def both_wrong(label, fn, field):
            def f(c):
                fn(c[sig[1]])
            bad = mod(f)
            for flags in ((), ("--require-full",)):
                g = go("bw", bad, bad, *flags)
                case(f"the same wrong {label} on both sides is refused (exit 2){' with --require-full' if flags else ''}", g,
                     g[0] == 2 and "MATCH" not in g[1].replace("DIFFERENT", "") and "bw.exp.jsonl: line 3" in g[1] and f"field {field}" in g[1])
            g = go("bw2", base, bad)
            case(f"a wrong {label} in the actual file only is not a match and names file, line and field", g,
                 g[0] == 1 and "bw2.act.jsonl: line 3" in g[1] and f"field {field}" in g[1])
        both_wrong("kind", lambda e: e.__setitem__("kind", "mystery"), "kind")
        both_wrong("interp", lambda e: e.__setitem__("interp", "cubic"), "interp")
        both_wrong("time", lambda e: e.__setitem__("time", "int64"), "time")
        both_wrong("ts", lambda e: e.__setitem__("ts", 1e-9), "ts")
        both_wrong("width", lambda e: e.__setitem__("width", 2), "width")
        both_wrong("sha256 form", lambda e: e.__setitem__("sha256", e["sha256"].upper()), "sha256")
        both_wrong("sample count", lambda e: e.__setitem__("samples", len(e["data"]) - 1), "data")
        both_wrong("unit type", lambda e: e.__setitem__("unit", 5), "unit")
        both_wrong("time going backwards", lambda e: e["data"].__setitem__(2, [e["data"][3][0] + 1.0, e["data"][2][1]]), "data")
        both_wrong("infinite time", lambda e: e["data"][1].__setitem__(0, 1e999 if False else "inf"), "data")
        g = go("bw3", [{"type": "error", "code": "WHATEVER", "message": "x"}], [{"type": "error", "code": "WHATEVER", "message": "x"}])
        case("the same unknown refusal code on both sides is refused (exit 2)", g, g[0] == 2 and "field code" in g[1])

        # more malformed streams
        g = go("nofield", base, mod(lambda c: c[sig[1]].pop("unit")))
        case("a signal line missing a required field is not a match", g, g[0] == 1)
        g = go("count", base, mod(lambda c: c[0].__setitem__("signals", c[0]["signals"] + 1)))
        case("a wrong signal count is not a match", g, g[0] == 1)
        g = go("empty", base, [])
        case("an empty actual stream is not a match", g, g[0] == 1)
        g = go("nan", base, ['{"type":"file","axis":{"name":"time","unit":"s"},"signals":0}', '{"type":"x","v":NaN}'])
        case("a bare NaN token is refused as unreadable (exit 2)", g, g[0] == 2)
        g = go("badexp", mod(lambda c: c[sig[0]].__setitem__("sha256", "xyz")), base)
        case("an expected file with a bad sha256 is rejected (exit 2)", g, g[0] == 2)

        # legitimate comparisons that must keep working
        g = go("hashonly", base, mod(lambda c: [l.pop("data", None) for l in c]))
        case("hash-only actual (no data lines) matches", g, g[0] == 0)
        g = go("hashonly_exp", mod(lambda c: [l.pop("data", None) for l in c]), base)
        case("hash-only expected matches an actual with data", g, g[0] == 0)

        def cut(c):
            for i in sig:
                c[i]["data"] = c[i]["data"][:10]
        g = go("preview", base, mod(cut))
        case("a truncated preview with the full hash is PARTIAL_MATCH, exit 3", g, g[0] == 3)

        def cut_bad(c):
            cut(c)
            c[sig[0]]["data"][3][1] = 123.0
        g = go("preview_bad", base, mod(cut_bad))
        case("a changed value inside a truncated preview is found (sample 3)", g, g[0] == 1 and "sample 3" in g[1])

        def wrong_all(c):  # consistent data AND hash, but not what was expected
            import hashlib
            import struct
            d = c[sig[0]]["data"]
            d[5][1] += 1e-12
            h = hashlib.sha256()
            for x, y in d:
                yy = float(y)
                h.update(struct.pack("<d", float(x)) + (struct.pack("<Q", 0x7FF8000000000000) if yy != yy else struct.pack("<d", yy)))
            c[sig[0]]["sha256"] = h.hexdigest()
        g = go("consistent_wrong", base, mod(wrong_all))
        case("a consistent but different reader output names the first differing sample", g, g[0] == 1 and "sample 5" in g[1])

        refusal = [{"type": "error", "code": "CORRUPT", "message": "file is truncated"}]
        g = go("ref_same", refusal, refusal)
        case("expected refusal and the same refusal: PARTIAL_MATCH, exit 3 (only the codes were compared)", g, g[0] == 3)
        g = go("ref_code", refusal, [{"type": "error", "code": "IO", "message": "x"}])
        case("a different refusal code is not a match", g, g[0] == 1)

        # refusal checks of damaged files
        g = go("e_ok", None, refusal, "--expect-error", "CORRUPT,UNSUPPORTED")
        case("--expect-error accepts one clean refusal, but without the input and the library it is exit 3 (INCOMPLETE)", g, g[0] == 3 and "INCOMPLETE" in g[1] and "exit code 3" in g[1])
        g = go("e_wrong", None, refusal, "--expect-error", "NOT_OURS")
        case("--expect-error rejects another code", g, g[0] == 1)
        g = go("e_extra", None, refusal + [base[1]], "--expect-error", "CORRUPT")
        case("--expect-error rejects a refusal followed by more lines", g, g[0] == 1)
        g = go("e_data", None, base, "--expect-error", "CORRUPT")
        case("--expect-error rejects a successful read", g, g[0] == 1)
        g = go("e_none", None, [], "--expect-error", "CORRUPT")
        case("--expect-error rejects an empty output", g, g[0] == 1)

        # the result word says how much was compared: MATCH only when every sample of every signal was
        g = go("w_same", base, base)
        case("full data on both sides: MATCH, sample by sample", g, g[0] == 0 and "RESULT: MATCH" in g[1] and "5 sample by sample" in g[1])
        g = go("w_hash", base, mod(lambda c: [l.pop("data", None) for l in c]))
        case("hash-only actual: MATCH, by hash", g, g[0] == 0 and "RESULT: MATCH" in g[1] and "5 by hash" in g[1])
        g = go("w_prev", base, mod(cut))
        case("a preview (fewer points than samples) is PARTIAL_MATCH, exit 3", g, g[0] == 3 and "RESULT: PARTIAL_MATCH" in g[1] and "only a preview (10 of 200 points)" in g[1])
        g = go("w_prev_full", base, mod(cut), "--require-full")
        case("--require-full turns a PARTIAL_MATCH into exit 1", g, g[0] == 1 and "PARTIAL_MATCH" in g[1] and "--require-full" in g[1])
        g = go("w_full_req", base, base, "--require-full")
        case("--require-full keeps a full MATCH at exit 0", g, g[0] == 0 and "RESULT: MATCH" in g[1])
        g = go("w_exp_prev", mod(cut), base)
        case("a preview on the expected side is PARTIAL_MATCH too", g, g[0] == 3 and "RESULT: PARTIAL_MATCH" in g[1])

        def unsup(c):
            c[sig[1]] = {"type": "unsupported", "i": c[sig[1]]["i"], "reason": "digital"}
        g = go("w_unsup", mod(unsup), mod(unsup))
        case("an unsupported signal is not compared: PARTIAL_MATCH", g, g[0] == 3 and "RESULT: PARTIAL_MATCH" in g[1] and "unsupported" in g[1])
        g = go("w_diff", base, mod(cut_bad), "--require-full")
        case("a difference stays DIFFERENT with --require-full", g, g[0] == 1 and "RESULT: DIFFERENT" in g[1])

        # r4: an empty set is never a complete comparison, and samples, data and sha256 must agree with each other
        empty_sha = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        zero = lambda sha, data: [{"type": "file", "axis": {"name": "time", "unit": "s"}, "signals": 1},
                                  dict({"type": "signal", "i": 0, "name": ["a"], "kind": "analog", "width": 1, "unit": "V", "interp": "linear",
                                        "time": "double", "ts": None, "samples": 0, "sha256": sha}, **({} if data is None else {"data": data}))]
        bad_sha = "0" * 64
        for tag, data in (("no data", None), ("data []", [])):
            g = go("z_bad_" + tag[:2], zero(bad_sha, data), zero(bad_sha, data), "--require-full")
            case(f"samples 0 with a wrong sha256 and {tag} on both sides is INVALID, not a pass", g, g[0] == 2 and "SHA-256 of zero bytes" in g[1] and "MATCH" not in g[1].replace("INVALID", ""))
            g = go("z_act_" + tag[:2], zero(empty_sha, data), zero(bad_sha, data), "--require-full")
            case(f"samples 0 with a wrong sha256 in the actual file ({tag}) is DIFFERENT", g, g[0] == 1 and "SHA-256 of zero bytes" in g[1])
            g = go("z_ok_" + tag[:2], zero(empty_sha, data), zero(empty_sha, data), "--require-full")
            case(f"samples 0 with the SHA-256 of zero bytes ({tag}) matches", g, g[0] == 0 and "RESULT: MATCH" in g[1])
        no_sig = [{"type": "file", "axis": {"name": "time", "unit": "s"}, "signals": 0}]
        g = go("n_none", no_sig, no_sig, "--require-full")
        case("two files without any signal compare nothing: PARTIAL_MATCH, and --require-full fails", g, g[0] == 1 and "PARTIAL_MATCH" in g[1] and "no signal was compared" in g[1])
        g = go("n_none2", no_sig, no_sig)
        case("two files without any signal: PARTIAL_MATCH without --require-full, exit 3", g, g[0] == 3 and "RESULT: PARTIAL_MATCH" in g[1])
        two_unsup = [{"type": "file", "axis": {"name": "time", "unit": "s"}, "signals": 1}, {"type": "unsupported", "i": 0, "reason": "digital"}]
        g = go("n_unsup", two_unsup, two_unsup, "--require-full")
        case("only unsupported signals: --require-full fails", g, g[0] == 1)
        ref = [{"type": "error", "code": "CORRUPT", "message": "x"}]
        g = go("n_ref", ref, ref, "--require-full")
        case("the same refusal on both sides is not a full match under --require-full: only the codes were compared (exit 1)", g, g[0] == 1 and "PARTIAL_MATCH" in g[1] and "no sample was compared" in g[1])
        g = go("n_ref0", ref, ref)
        case("the same refusal on both sides without --require-full: PARTIAL_MATCH naming the codes, exit 3", g, g[0] == 3 and "RESULT: PARTIAL_MATCH" in g[1] and "only the codes were compared" in g[1])
        g = go("n_ref2", ref, [{"type": "error", "code": "IO", "message": "x"}], "--require-full")
        case("a different refusal code is DIFFERENT", g, g[0] == 1)

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
