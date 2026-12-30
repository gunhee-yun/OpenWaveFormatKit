# Supported and tested

## Tested

| Platform | Result |
|---|---|
| Windows 11, Python 3.12, MSVC Build Tools 2022 | `python tests/check_setup.py --owv <OWV folder>`: all checks pass; each `tests/test_*.py` and both `unittest discover` forms pass (steps that need gcc, a POSIX shell or symbolic links are skipped) |
| Windows 11, the same, kit in a folder with spaces and Korean letters | each `tests/test_*.py` and `python tests/check_setup.py` (without OWV) pass |
| Windows 11, the same, PowerShell and cmd | the `python` commands of the user guide, `variants.py`, `dump.py` views and `--stats` run with the results shown there; in cmd the setup and copy blocks need cmd commands (`mkdir`, `xcopy`, `copy`) |
| Linux x86_64 (Rocky Linux 9), Python 3.12, gcc 11 | `python3 tests/check_setup.py --owv <OWV folder>`: every check that runs passes; the PowerShell step is not run and the last line says so |
| Linux x86_64, Python 3.9 | `python3 tests/check_setup.py`: all checks pass (without OWV) |
| Claude Code 2.1.358, Codex 0.172.0 | all three skills are found when copied into the project |

The last changes to `build.py`, `check_package.py`, `owfk_safeio.py`, `install_isolated.py`, `probe.py` and `check_setup.py` were run again on
Windows 11 (Python 3.12, MSVC): each `tests/test_*.py` and `python tests/check_setup.py` pass, with the PowerShell step. Not run there: file
symbolic links, `build.sh`, the gcc and ASan steps, a license file that cannot be read (needs a POSIX system) and OWV. The OWV,
`unittest discover` and user guide results in the Windows rows are from before those changes.
Commit 8a76d81 was run on Windows 11 (Python 3.12): each `tests/test_*.py` passes (11 scripts). The warning that `dump.py`, `check.py` and
`install_isolated.py` print, added after that, has been run on Linux only.

The viewer is OpenWaveViewer (OWV). The format is the invented sample format in `examples/synth/`.

## Supported today

- Analog signals with one time axis per file (real values).
- Reader plugins for OWV, plugin interface 1.0 with full signal names from 1.1 (the template); the rest of 1.1 is described in the specification.
- A quick check of a reader's output against a CSV export from the original tool: it finds contradictions (`DIFFERENT`, exit 1) and otherwise says `CONSISTENT` (exit 3, not a proof: a CSV holds only some points with rounded digits). The complete check is a JSONL file of expected values for every sample (`MATCH`, exit 0).

## Not tested or not supported yet

- Any real file format. The kit contains no direct information about any file format; the agent develops a reader for a format you are allowed to analyze.
- An agent session (Claude Code or Codex) that does the whole worked example of the guide. Both find the skills; no full task was run.
- Viewers other than OWV.
- Real EDA waveform formats: the kit was run on the sample format only.
- AC (complex) data and several datasets in one file.
- Large files (above 4 GiB or 10 million samples), many thousands of signals.
- `asan_harness.c` is for gcc on Linux. With MSVC it was not built: MSVC has no weak symbols, which the harness uses for the optional
  `owv_sniff`, and no UndefinedBehaviorSanitizer. On Windows, dump each damaged copy and compare.
- macOS, ARM, 32-bit, big-endian, clang, other Linux distributions.
