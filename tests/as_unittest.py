# SPDX-License-Identifier: Apache-2.0
"""Lets unittest discovery run a test script: in its own process, as it is run by hand. A test fails when the script exits non-zero,
or when its output shows that no check ran."""
import os
import re
import subprocess
import sys
import unittest

RAN = (re.compile(r"^(\d+)/(\d+) passed", re.M), re.compile(r"^(\d+) draws", re.M), re.compile(r"^(PASS) ", re.M))


def suite(script):
    name = os.path.basename(script)

    def run(self):
        r = subprocess.run([sys.executable, os.path.abspath(script)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = r.stdout + r.stderr
        lines = out.splitlines()
        bad = "\n".join([ln for ln in lines if ln.startswith("FAIL")][:20] + lines[-8:])
        self.assertEqual(r.returncode, 0, f"{name} exit {r.returncode}\n{bad}")
        counted = [m for m in (RAN[0].search(out), RAN[1].search(out)) if m and int(m.group(1))] or RAN[2].findall(out)
        self.assertTrue(counted, f"{name}: no check ran\n{out[-800:]}")
        passed = sum(1 for ln in lines if ln.startswith("PASS "))
        skipped = sum(1 for ln in lines if ln.startswith("SKIP"))
        summary = next((ln for ln in reversed(lines) if RAN[0].match(ln) or RAN[1].match(ln)), "")
        print(f"\n{name}: {summary or str(passed) + ' PASS lines'}; {skipped} SKIP line(s)", file=sys.stderr)

    case = type(name[:-3], (unittest.TestCase,), {"test_script": run})
    return unittest.TestSuite([case("test_script")])
