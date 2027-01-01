#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The documents say what the tools do today.

    python tests/test_readme.py            OWFK_KIT=<kit folder> tests another copy of the kit

Runs the compare.py and probe.py commands shown in README.md and docs/user-guide.md on the sample files and checks that every output line the
documents show (RESULT, FAIL, not compared, exit code, probe lines) is what the tool prints, word for word; a shown line that ends in " ..." is
a shortened line and only its start is compared. Also checks: the scripts named in the commands exist; every relative link (and its #heading)
resolves; the README has its sections in the agreed order and a Mermaid flow chart with a text fallback; no document names a file format
product (FSDB, PSFXL); README, guide and the three SKILL.md say that the kit does not provide specifications for existing third-party formats; the
CSV part keeps the old verification words out; after the install commands of the guide are run in a temporary project, every file that an installed
skill document names is there (nothing points into the kit); no cache file is tracked and .gitignore lists them. No compiler needed. Exit 0 = all pass.
"""
import atexit
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
KIT = os.environ.get("OWFK_KIT") or os.path.dirname(TESTS)
SK = os.path.join(KIT, "skills")
SAMPLE = os.path.join(KIT, "examples", "synth", "sample")
sys.path.insert(0, TESTS)
from owfk_ps import powershell_env  # noqa: E402
TMP = tempfile.mkdtemp(prefix="owfk-readme-")
atexit.register(shutil.rmtree, TMP, True)
GUIDE = os.path.join("docs", "user-guide.md")
REFERENCE = os.path.join("docs", "reference.md")
DOCS = ["README.md", GUIDE, REFERENCE]
SECTIONS = ["Overview", "Purpose", "How It Works", "What You Need", "Quick Start", "Using Your Own Waveform Files",
            "OpenWaveViewer Integration (Optional)", "Supported Scope and Limitations", "Documentation", "License"]
results = []


def case(name, ok, detail=None):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {detail}"))


def read(rel):
    with open(os.path.join(KIT, rel), encoding="utf-8") as f:
        return f.read()


def blocks(text):
    """The fenced code blocks of a markdown text as (tag, lines)."""
    out, cur, tag = [], None, ""
    for ln in text.splitlines():
        if ln.startswith("```"):
            if cur is None:
                cur, tag = [], ln[3:].strip()
            else:
                out.append((tag, cur))
                cur = None
        elif cur is not None:
            cur.append(ln.rstrip())
    return out


def headings(text):
    out, fenced = [], False
    for ln in text.splitlines():
        if ln.startswith("```"):
            fenced = not fenced
        elif not fenced and ln.startswith("#"):
            out.append(ln)
    return out


def slug(h):
    return re.sub(r"[^\w\- ]", "", h.lstrip("#").strip().lower()).replace(" ", "-")


def run(script, args, cwd):
    r = subprocess.run([sys.executable, "-I", script, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, cwd=cwd)
    return r.returncode, (r.stdout + r.stderr).splitlines()


def shown_ok(shown, real):
    """A shown line is a real line word for word, or a shortened line (ends in ' ...') that starts one."""
    if shown.endswith(" ..."):
        return any(r.startswith(shown[:-4]) for r in real)
    return shown in real


def script_of(cmd):
    m = re.search(r"(?:\.claude/skills|\.agents/skills|skills)/([\w-]+/scripts/[\w.]+)", cmd)
    return m.group(1) if m else None


KIT_ONLY_NAMES = ("gen_synth.py", "FORMAT.md", "reference.md", "expected_status.json", "check_setup.py", "user-guide.md")
WORK_FOLDERS = ("build", "try", "try-owv", ".claude", ".agents")
PINNED_TEXT = ("reader-spec.md",)  # a copy of OWV's own text; it names OWV's files, not ours


def installed_skills():
    """Run the install commands of the guide in a temporary project, then check every file an installed skill document names."""
    root = tempfile.mkdtemp(prefix="owfk-install-")
    shutil.copytree(KIT, os.path.join(root, "owfk"), ignore=shutil.ignore_patterns(".git", "__pycache__", "try", "build"))
    guide = blocks(read(GUIDE))
    win = os.name == "nt"
    install = [lines for tag, lines in guide if tag == ("powershell" if win else "bash") and any("skills" in ln for ln in lines)][0]
    for agent in (".claude", ".agents"):
        lines = [ln.replace(".claude", agent) for ln in install]
        proj = os.path.join(root, "owsy-demo")
        shutil.rmtree(proj, ignore_errors=True)
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "; ".join(lines)] if win else ["bash", "-ec", "\n".join(lines)]
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=120, env=powershell_env(root) if win else None)
        sk = os.path.join(proj, agent, "skills")
        case(f"the documented install into {agent}/skills works and leaves three skills there", r.returncode == 0 and sorted(os.listdir(sk)) == sorted(os.listdir(SK)), (r.returncode, r.stderr[:200]))
        missing, n_names = [], 0
        for d, _dirs, files in os.walk(sk):
            for fn in files:
                if not fn.endswith(".md") or fn in PINNED_TEXT:
                    continue
                path = os.path.join(d, fn)
                own = os.path.join(sk, os.path.relpath(path, sk).split(os.sep)[0])
                for tok in re.findall(r"`([^`\n]+)`", open(path, encoding="utf-8").read()):
                    tok = tok.strip().rstrip(".,:;")
                    if any(tok.endswith(n) or ("/" + n) in tok for n in KIT_ONLY_NAMES):
                        missing.append((os.path.relpath(path, sk), tok, "kit only"))
                        continue
                    if "/" not in tok or " " in tok or not re.search(r"\.(md|py|c|h|json|jsonl|csv|owsy|sh|dll|so)$", tok):
                        continue
                    tok = re.sub(r"^<skills(?: folder)?>/|^\.(?:claude|agents)/skills/", "", tok)
                    if tok.split("/")[0] in WORK_FOLDERS or tok.startswith("<"):
                        continue
                    n_names += 1
                    if not (os.path.exists(os.path.join(own, tok)) or os.path.exists(os.path.join(sk, tok))):
                        missing.append((os.path.relpath(path, sk), tok, "not installed"))
        case(f"every file that an installed skill document names exists in {agent}/skills ({n_names} paths), none is kit only", not missing, missing)
    shutil.rmtree(root, ignore_errors=True)


def main():
    for n in ("basic.csv", "basic.expected.jsonl", "basic.owsy"):
        shutil.copy(os.path.join(SAMPLE, n), os.path.join(TMP, n))
    # a stand-in for the reader's dump (a copy: compare refuses one file against itself); preview.jsonl keeps 10 samples of each signal
    shutil.copy(os.path.join(SAMPLE, "basic.expected.jsonl"), os.path.join(TMP, "actual.jsonl"))
    os.makedirs(os.path.join(TMP, "try"))
    shutil.copy(os.path.join(SAMPLE, "basic.expected.jsonl"), os.path.join(TMP, "try", "actual.jsonl"))
    guide = read(GUIDE)
    import json
    with open(os.path.join(SAMPLE, "basic.expected.jsonl"), encoding="utf-8") as f, open(os.path.join(TMP, "preview.jsonl"), "w", encoding="utf-8", newline="\n") as g:
        for ln in f:
            rec = json.loads(ln)
            if rec.get("type") == "signal":
                rec["data"] = rec["data"][:10]
            g.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
    # the small CSV files the guide tells the reader to save: "Save as `name.csv`" and the next csv block
    for rel in (GUIDE, REFERENCE):
        text = read(rel)
        for m in re.finditer(r"Save (?:this )?as `([\w.]+\.csv)`", text):
            nxt = next(lines for tag, lines in blocks(text[m.end():]) if tag == "csv")
            with open(os.path.join(TMP, m.group(1)), "w", encoding="utf-8", newline="") as f:
                f.write("\n".join(nxt) + "\n")

    # 1. every documented command: the script exists; compare and probe are run and the output block after them is what they print
    n_cmd = n_out = 0
    for rel in DOCS:
        bl = blocks(read(rel))
        for k, (tag, lines) in enumerate(bl):
            if tag not in ("sh", "bash", "powershell", ""):
                continue
            cmds = [ln for ln in lines if ln.startswith("python ")]
            real, rc = [], None
            for ln in cmds:
                if "tests/check_setup.py" in ln:
                    case(f"{rel}: '{ln[:60]}' names a file that exists", os.path.exists(os.path.join(KIT, "tests", "check_setup.py")))
                    continue
                scr = script_of(ln)
                if scr is None:
                    continue
                n_cmd += 1
                path = os.path.join(SK, scr)
                if not os.path.exists(path):
                    case(f"{rel}: '{ln[:70]}' names a script that exists", False, path)
                    continue
                if os.path.basename(path) not in ("compare.py", "probe.py"):
                    continue
                args = [os.path.join("try", "actual.jsonl") if a.endswith("try/actual.jsonl") else
                        "basic.expected.jsonl" if a.endswith("basic.expected.jsonl") else
                        "basic.owsy" if a.endswith("basic.owsy") else a for a in shlex.split(ln)[2:]]
                if any(a.endswith((".jsonl", ".csv", ".owsy", ".dll", ".so")) and not os.path.exists(os.path.join(TMP, a)) for a in args):
                    continue  # needs a file only a built reader makes; the fresh-folder run of the documents covers it
                r, out = run(path, args, TMP)
                real += out
                rc = r
            if rc is None or k + 1 >= len(bl) or bl[k + 1][0] != "text":
                continue
            shown = bl[k + 1][1]
            for s in shown:
                if s.startswith("actual: "):
                    continue
                n_out += 1
                case(f"{rel}: '{s[:50]}' is what the command before it prints", shown_ok(s, real), real[-3:])
            want = re.search(r"exit code (\d)", "\n".join(shown))
            if want:
                case(f"{rel}: the command before '{want.group(0)}' exits {want.group(1)}", rc == int(want.group(1)), rc)
    case("the documents show at least 9 commands of the kit and at least 12 output lines checked", n_cmd >= 9 and n_out >= 12, (n_cmd, n_out))

    # 2. README: the sections in the agreed order, the MATCH example, the Mermaid chart with its text fallback, the links to the guides
    readme = read("README.md")
    h2 = [ln[3:].strip() for ln in headings(readme) if ln.startswith("## ")]
    case("README has its ten sections in the agreed order", h2 == SECTIONS, h2)
    case("README shows the MATCH result of the quick start", any(ln.startswith("RESULT: MATCH") for _t, b in blocks(readme) for ln in b))
    mm = [b for t, b in blocks(readme) if t == "mermaid"]
    chart = "\n".join(mm[0]) if mm else ""
    ids = set(re.findall(r"(\w+)\[\"", chart))
    edges = re.findall(r"(\w+)(?:\[[^\]]*\])?\s*-->\s*(\w+)", chart)
    labels = " ".join(re.findall(r'\["([^"]*)"\]', chart)).lower()
    need = ("waveform file", "analyzes", "spec.md", "reader", "dump.py", "compare.py", "trusted numbers", "result")
    case("README has one Mermaid flowchart with the whole flow (file, analysis, spec, reader, dump, compare, trusted numbers, result)",
         len(mm) == 1 and chart.startswith("flowchart") and len(edges) >= 7 and all(n in labels for n in need) and all(a in ids and b in ids for a, b in edges), (len(mm), len(edges), [n for n in need if n not in labels]))
    case("README has a text fallback under the chart", "In text:" in readme and readme.index("In text:") > readme.index("```mermaid"))
    case("README links the guide, the reference and the status page", all(f"({p})" in readme for p in ("docs/user-guide.md", "docs/reference.md", "docs/status.md")))

    # 3. no document names a file format product; the documents say that the kit does not provide specifications for existing third-party formats
    texts = ["README.md", GUIDE, REFERENCE, os.path.join("docs", "install.md"), os.path.join("docs", "status.md"), os.path.join("docs", "safety.md")]
    for d, _dirs, files in os.walk(os.path.join(KIT, "skills")):
        texts += [os.path.relpath(os.path.join(d, f), KIT) for f in files if f.endswith(".md")]
    texts += [os.path.join("examples", "synth", "FORMAT.md")]
    named = [(rel, i) for rel in texts for i, ln in enumerate(read(rel).splitlines(), 1) if re.search(r"fsdb|psfxl|proprietary", ln, re.I)]
    case("no document names FSDB or PSFXL or calls files proprietary", not named, named)
    case("README, the guide and the three SKILL.md say that the kit does not provide specifications for existing third-party formats",
         all("does not provide specifications for existing third-party formats" in read(r) for r in ("README.md", GUIDE) + tuple(os.path.join("skills", s, "SKILL.md") for s in ("waveform-format-analysis", "waveform-reader-builder", "owv-native-reader"))))

    # 4. the CSV part of the guide says what the check is for and has none of the old verification words
    sec = guide[guide.index("## Read the result"):guide.index("## Use your own file")]
    bad = [w for w in ("VERIFIED", "NOT_VERIFIED", "PARTLY", "verifies", "proves", "guarantee") if w in sec]
    case("guide result section: names DIFFERENT, CONSISTENT and PARTIAL_MATCH, says it is not a proof, no old or stronger words",
         not bad and all(f"| `{r}` |" in sec for r in ("MATCH", "DIFFERENT", "CONSISTENT", "PARTIAL_MATCH")) and "not a proof" in sec and "JSONL with JSONL" in sec, bad)
    case("guide has the exit codes 0, 1, 2 and 3 in its table", all(f"| {c} |" in sec for c in "0123"))
    case("the documents have no em dash", all("\u2014" not in read(r) for r in DOCS))

    # 4b. the two CSV rules the guide states: UTF-8 only, and the time column on the reader's own sample times
    cmp_py = os.path.join(SK, "waveform-reader-builder", "scripts", "compare.py")
    text = "time (s),top/vin\n0.000000e+00,1.80000e+00\n1.000000e-09,1.60000e+00\n2.000000e-09,1.51200e+00\n"
    outs = {}
    for name, raw in (("u8", text.encode("utf-8")), ("u8bom", text.encode("utf-8-sig")), ("u16", text.encode("utf-16"))):
        with open(os.path.join(TMP, name + ".csv"), "wb") as f:
            f.write(raw)
        outs[name] = run(cmp_py, [os.path.join(TMP, name + ".csv"), os.path.join(TMP, "actual.jsonl")], TMP)
    off = "time (s),top/vin\n" + "".join("%.15e,1.0e+00\n" % (0.4e-9 * k) for k in range(1, 6))
    with open(os.path.join(TMP, "off.csv"), "w", newline="\n") as f:
        f.write(off)
    outs["off"] = run(cmp_py, [os.path.join(TMP, "off.csv"), os.path.join(TMP, "actual.jsonl")], TMP)
    case("guide CSV rules: UTF-8 with or without BOM is read (exit 1), UTF-16 is exit 2 and says UTF-8, a time grid of its own is not compared (exit 2)",
         outs["u8"][0] == 1 and outs["u8bom"][0] == 1 and outs["u16"][0] == 2 and any("as UTF-8 text" in ln for ln in outs["u16"][1])
         and outs["off"][0] == 2 and any(ln.startswith("not compared:") and "no reader sample time" in ln for ln in outs["off"][1]),
         {k: v[0] for k, v in outs.items()})

    # 4c. r16: the three statements exist, and the first two are what the tool really does
    t16 = text.encode("utf-16-le")
    with open(os.path.join(TMP, "u16le.csv"), "wb") as f:
        f.write(t16)
    with open(os.path.join(TMP, "u16be.csv"), "wb") as f:
        f.write(text.encode("utf-16-be"))
    with open(os.path.join(TMP, "u16bebom.csv"), "wb") as f:
        f.write(b"\xfe\xff" + text.encode("utf-16-be"))
    enc = {n: run(cmp_py, [os.path.join(TMP, n + ".csv"), os.path.join(TMP, "actual.jsonl")], TMP) for n in ("u16le", "u16be", "u16bebom")}
    enc["u16"] = outs["u16"]
    enc_ok = (all(v[0] == 2 and any(ln.startswith("INVALID expected CSV") for ln in v[1]) for v in enc.values())
              and all(any("as UTF-8 text" in ln for ln in enc[n][1]) for n in ("u16", "u16bebom"))
              and all(not any("as UTF-8 text" in ln for ln in enc[n][1]) for n in ("u16le", "u16be")))  # the text without a BOM depends on the Python version
    mixed = text.replace("top/vin", "top/vin,v(out)").replace("1.80000e+00", "1.80000e+00,0.1").replace("1.60000e+00", "1.65600e+00,0.2").replace("1.51200e+00", "1.51200e+00,0.3")
    with open(os.path.join(TMP, "mixed.csv"), "w", newline="\n") as f:
        f.write(mixed)
    mx = run(cmp_py, [os.path.join(TMP, "mixed.csv"), os.path.join(TMP, "actual.jsonl")], TMP)
    bad = run(cmp_py, [os.path.join(TMP, "u8.csv"), os.path.join(TMP, "actual.jsonl")], TMP)
    pv = run(cmp_py, [os.path.join(TMP, "basic.expected.jsonl"), os.path.join(TMP, "preview.jsonl")], TMP)
    part_ok = (mx[0] == 3 and any(ln.startswith("not compared: column 'v(out)'") for ln in mx[1]) and any(ln.startswith("RESULT: CONSISTENT") for ln in mx[1])
               and any(ln.startswith("not checked (not in the CSV)") for ln in mx[1]) and bad[0] == 1
               and pv[0] == 3 and any(ln.startswith("RESULT: PARTIAL_MATCH") for ln in pv[1]))
    case("guide: UTF-16 messages (with and without BOM, both endians) and partial results (some columns not compared: CONSISTENT exit 3; preview: PARTIAL_MATCH exit 3) are what the tool prints",
         enc_ok and part_ok, ({k: v[0] for k, v in enc.items()}, mx[0], bad[0], pv[0]))
    g16 = guide[guide.index("## Read the result"):guide.index("## Use your own file")]
    case("guide says: the UTF-16 text depends on the byte order mark, some columns not compared still end in exit 3, and what to do",
         all(s in g16 for s in ("cannot read ... as UTF-8 text", "is not a number", "save the file again as UTF-8", "ends with `CONSISTENT` and exit 3", "`PARTIAL_MATCH` and exit 3", "not checked (not in the CSV)", "are not passed")), None)
    gate = ("Before the first read of the user's file, settle where what you read goes", "stop. Do not read, print or summarise the file", "fully local")
    sk = ("waveform-format-analysis", "waveform-reader-builder", "owv-native-reader")
    case("each of the three SKILL.md has the numbered step 1 (Data gate) that stops before the first read (an agent that sends: not allowed or unknown: stop); safety.md says the same",
         all(re.search(r"^1\. \*\*Data gate\.\*\* " + re.escape(gate[0]), read("skills/%s/SKILL.md" % s), re.M) and all(g in re.sub(r"\s+", " ", read("skills/%s/SKILL.md" % s)) for g in gate[1:]) for s in sk)
         and "may leave the machine" in read("docs/safety.md") and "may leave this machine" in guide, None)

    # 5. relative links resolve, and a #heading in a link is a heading of the file linked
    docs = ["README.md"] + [os.path.join("docs", f) for f in sorted(os.listdir(os.path.join(KIT, "docs"))) if f.endswith(".md")]
    broken, n_links = [], 0
    for rel in docs:
        text = re.sub(r"```.*?```", "", read(rel), flags=re.S)
        for _label, tgt in re.findall(r"\[([^\]]*)\]\(([^)\s]+)\)", text):
            if re.match(r"[a-z]+:", tgt):
                continue
            n_links += 1
            file_, _, frag = tgt.partition("#")
            p = os.path.normpath(os.path.join(KIT, os.path.dirname(rel), file_)) if file_ else os.path.join(KIT, rel)
            if not os.path.exists(p):
                broken.append((rel, tgt))
            elif frag and p.endswith(".md") and frag not in [slug(h) for h in headings(open(p, encoding="utf-8").read())]:
                broken.append((rel, tgt))
    case(f"every one of {n_links} relative links in {len(docs)} documents resolves (file and #heading)", not broken and n_links >= 20, (broken, n_links))

    # 6. the words of the old verification scheme are gone from every document and script of the kit
    old_words = ("PARTLY_VERIFIED", "NOT_VERIFIED", "VALUES VERIFIED", "TIME VERIFIED")
    hits = []
    for d, dirs, files in os.walk(KIT):
        dirs[:] = [x for x in dirs if x != ".git"]
        for fn in files:
            if fn.endswith((".md", ".py", ".sh")) and fn not in ("test_readme.py", "compare_csv_checks.py", "compare_prop_checks.py", "RELEASE_CHECKLIST.md", "PROVENANCE.md"):
                body = open(os.path.join(d, fn), encoding="utf-8", errors="replace").read()
                hits += [(fn, w) for w in old_words if w in body]
    case("no document or script of the kit uses the words of the old CSV verification scheme", not hits, hits)
    installed_skills()
    case(".gitignore lists the cache folders, the build folder and the try folder of the quick start",
         all(x in read(".gitignore").split() for x in ("__pycache__/", "*.pyc", "build/", "try/")))
    tracked = subprocess.run(["git", "-C", KIT, "ls-files"], capture_output=True, text=True).stdout.split("\n") if os.path.isdir(os.path.join(KIT, ".git")) else []
    case("no cache or build file is tracked by git", not [f for f in tracked if "__pycache__" in f or f.endswith((".pyc", ".dll", ".so", ".obj"))], [f for f in tracked if "__pycache__" in f])
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
