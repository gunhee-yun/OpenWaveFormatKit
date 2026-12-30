#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Every step number in the skills points at the step whose title stands beside it.

    python tests/test_steps.py             OWFK_KIT=<kit folder> tests another copy of the kit

A reference is written `step N (Title)`, `steps N (Title) to M (Title)`, and `<skill name>` step N (Title) for a step of another skill (the name
in backticks stands before the word "step"). The test also checks that the Boundaries section is the same in the three SKILL.md, and that it
fails on a wrong number and on a wrong title. No compiler needed. Exit 0 = all pass.
"""
import os
import re
import sys

KIT = os.environ.get("OWFK_KIT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = ("waveform-format-analysis", "waveform-reader-builder", "owv-native-reader")
PINNED = ("reader-spec.md", "abi-digest.md")  # OWV's own text
REFERENCE = re.compile(r"(?:`([\w.-]+)`(?: |\n\s*))?\b[Ss]teps?[ \n] *(?=\d)")
ITEM = re.compile(r"(\d+)(?:\s*\(((?:[^()]|\([^()]*\))*)\))?")
JOIN = re.compile(r",?\s+(?:to|and)\s+|,\s*(?=\d)")


def read(rel):
    with open(os.path.join(KIT, rel), encoding="utf-8") as f:
        return f.read()


def titles(skill):
    body = read("skills/%s/SKILL.md" % skill).split("\n## Steps\n")[1].split("\n## ")[0]
    found = [(int(n), t) for n, t in re.findall(r"(?m)^(\d+)\. \*\*(.+?)\.\*\*", body)]
    assert [n for n, _t in found] == list(range(1, len(re.findall(r"(?m)^\d+\. ", body)) + 1)), (skill, "steps are not 1, 2, 3 ... each with a **Title.**")
    return dict(found)


def wrong(text, own, table):
    """(reference, why) for every step number of `text` that lacks the title of that step; and the number of step numbers seen."""
    bad, seen = [], 0
    for m in REFERENCE.finditer(text):
        name = m.group(1)
        skill = name if name in SKILLS else own  # `SKILL.md` step N is this skill's
        pos = m.end()
        while True:
            item = ITEM.match(text, pos)
            if not item:
                break
            seen += 1
            number, title = int(item.group(1)), item.group(2)
            want = table[skill].get(number)
            if want is None or title is None or " ".join(title.split()) != want:
                bad.append((text[m.start():item.end()].replace("\n", " "), "%s step %d is %r" % (skill, number, want)))
            pos = item.end()
            join = JOIN.match(text, pos)
            if not join:
                break
            pos = join.end()
        if re.match(r"\s+of\s+`", text[pos:]):
            bad.append((text[m.start():pos + 40].replace("\n", " "), "write the skill's name before the word step"))
    return bad, seen


def documents():
    for skill in SKILLS:
        for folder, _dirs, files in os.walk(os.path.join(KIT, "skills", skill)):
            for name in sorted(files):
                if name.endswith(".md") and name not in PINNED:
                    yield os.path.relpath(os.path.join(folder, name), KIT), skill
    yield os.path.join("examples", "packed", "README.md"), "waveform-format-analysis"


def main():
    results = []

    def case(name, ok, detail=None):
        results.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" -> {detail}"))

    table = {s: titles(s) for s in SKILLS}
    total = 0
    for rel, skill in documents():
        bad, seen = wrong(read(rel), skill, table)
        total += seen
        case(f"{rel.replace(os.sep, '/')}: {seen} step numbers, each beside its step's title", not bad, bad)
    case("the documents hold at least 25 step numbers", total >= 25, total)
    good = "`owv-native-reader` steps 3 (Template) to 5 (Dump), then step 7 (Compare)."
    own = "waveform-reader-builder"
    case("a right reference passes", wrong(good, own, table) == ([], 3), wrong(good, own, table))
    for what, text in (("a wrong number", good.replace("7 (Compare)", "6 (Compare)")), ("a wrong title", good.replace("Dump", "Build")),
                       ("a number without a title", "see step 7."), ("a number that no step has", "step 99 (Compare)"),
                       ("another skill's title", good.replace("`owv-native-reader` ", ""))):
        case(f"the check fails on {what}", wrong(text, own, table)[0], text)
    bounds = {s: read("skills/%s/SKILL.md" % s).split("\n## Boundaries")[1].split("\n## ")[0] for s in SKILLS}
    case("the Boundaries section is the same in the three SKILL.md", len(set(bounds.values())) == 1)
    gates = {s: " ".join(re.sub(r"[Gg]o on to step \d+ \([^)]*\)", "go on", read("skills/%s/SKILL.md" % s).split("\n1. **Data gate.**")[1].split("\n2. **")[0]).split()) for s in SKILLS}
    case("the data gate is the same in the three SKILL.md", len(set(gates.values())) == 1)
    for skill, gate in gates.items():
        low = gate.lower()
        case(f"{skill}: a local AI goes on with the permission for local analysis, a service needs the permission to send, unknown is asked once",
             all(w in low for w in ("wholly on the user's computer", "permission to analyze", "sends", "permission to send", "cannot tell", "ask once", "not asked again")), gate)
    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    sys.exit(main())
