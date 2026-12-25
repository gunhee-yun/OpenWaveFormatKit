# SPDX-License-Identifier: Apache-2.0
"""Open a file through the real OWV host (plugin discovery, helper process, reader manager) and print canonical JSONL.

    python host_dump.py FILE            # run with OWV on PYTHONPATH and OPENWAVEVIEWER_PLUGIN_DIR set; needs numpy

Used by check_setup.py with --owv. Not a skill script: it depends on OWV internals (openwaveviewer.readers.manager,
openwaveviewer.native.names), which may change between OWV versions. Only analog signals.
"""
import hashlib
import json
import struct
import sys

import numpy as np
from openwaveviewer.native.names import split_name
from openwaveviewer.readers.manager import get_manager

NAN = struct.pack("<Q", 0x7FF8000000000000)


def main(path):
    try:
        waves = get_manager().open(path)
    except Exception as exc:  # the host refused the file: that is the expected result for damaged input
        print(json.dumps({"type": "error", "code": "HOST", "message": str(exc)[:300]}))
        return 3
    if len(waves) != 1:
        print(json.dumps({"type": "error", "code": "HOST", "message": f"{len(waves)} datasets"}))
        return 1
    w = waves[0]
    seg = w.segments[0]
    x = np.asarray(seg.x, dtype="<f8")
    names = [s.name for s in w.signals]
    print(json.dumps({"type": "file", "axis": {"name": w.independent.name, "unit": w.independent.unit}, "signals": len(names)},
                     separators=(",", ":")))
    for i, name in enumerate(names):
        y = np.asarray(seg.values[name], dtype="<f8")
        z = np.empty(2 * len(x), dtype="<f8")
        z[0::2], z[1::2] = x, y
        # canonical NaN: replace the y bit patterns of every NaN
        bits = z.view("<u8")
        bits[1::2][np.isnan(y)] = 0x7FF8000000000000
        print(json.dumps({"type": "signal", "i": i, "name": split_name(name), "kind": "analog", "width": 1,
                          "unit": w.signal_info(name).unit or "", "interp": "linear", "time": "double", "ts": None,
                          "samples": int(len(x)), "sha256": hashlib.sha256(bits.tobytes()).hexdigest()},
                         separators=(",", ":"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main(sys.argv[1]))
