#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""compare.py on generated CSV exports. The checks are in compare_prop_checks.py, which runs from top to bottom; this file runs them by hand or under unittest.

    python tests/test_compare_prop.py [draws] [seed]
"""
import os
import runpy
import sys


def load_tests(loader, tests, pattern):  # python -m unittest: the whole script, in its own process (tests/as_unittest.py)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from as_unittest import suite
    return suite(__file__)


if __name__ == "__main__":
    runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "compare_prop_checks.py"), run_name="__main__")
