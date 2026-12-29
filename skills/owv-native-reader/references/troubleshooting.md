# Troubleshooting: OWV plugin target

Format: **symptom -> hypothesis -> local check -> fix / acceptance.** Examples use the kit's toy format OWSY.

## Manifest and ABI mismatch

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| OWV or `check.py` says the id differs | `id` in the manifest and in `owv_get_info` are not the same string | `python -c "import json;print(json.load(open('owsy.owvplugin.json'))['id'])"` and `grep -n 'snprintf(out->id' reader.c` | One id everywhere (`build.py --id` writes the manifest; keep the source in step). Acceptance: `check.py` group `[detection]` passes |
| "built for plugin ABI N" | `abi_version` is not 1, or the header copy is newer/older than the host | `grep abi_version *.owvplugin.json`; `grep OWV_ABI_VERSION references/owv_plugin.h` | Both 1. A host that supports a newer ABI is a reason to re-pin the header, not to edit the manifest |
| Library not found / "wrong bit width" | Manifest `library` names a file that is not next to it, or a 32-bit build | Open the folder: manifest and library side by side; `build.py` prints the path; x64 compiler prompt for MSVC | Rebuild with the x64 toolchain (`build.py` uses `vcvars64`) |
| Checker fails a bit "without functions" | A capability bit is set without exporting its functions (ABI 1.1 features are bit **and** symbols) | Compare `capabilities` in `owv_get_info` with the exported functions | Set only the bits you implement. The template sets `OWV_CAP_READER` only |
| Unexpected `owv_*` export | A helper function named `owv_...` or a missing `static` | `dumpbin /exports owsy.dll` (MSVC) or `nm -D libowsy.so` | Only header functions may use the `owv_`/`OWV_` prefix (spec 4.8); make helpers `static` |

## Plugin discovery and the isolated directory

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| OWV says "unrecognized waveform format" | Plugin not in a scanned folder, or extension differs | The message lists the folders read; check the plugin folder contains manifest **and** library; extensions are lower case with a dot | Put both in `<plugins>/<id>/`. Acceptance: the file opens |
| OWV says the reader is waiting for approval in the Reader Manager | Newer OWV versions do not load a reader from a plugin folder until the person says yes | Settings > Reader Manager shows it as waiting | The person approves it there (Refresh finds a newly copied one without a restart); an agent never does |
| Works in your shell, not in the viewer | Environment variables were set in another window | `echo $env:OPENWAVEVIEWER_PLUGIN_DIR` (PowerShell) / `echo $OPENWAVEVIEWER_PLUGIN_DIR` in the window that starts OWV | Start OWV from the window that has the variables (`install-isolated.md`) |
| Your real plugins show up in the "isolated" run | The profile variables were not set (OWV still reads the real home) | In the window: `echo $env:USERPROFILE` / `$HOME` must be the scratch `home` | Set them before starting OWV; never copy into the real folder to "make it work" |
| Plugin switched off after crashes | OWV disables a plugin after 3 failures per session | Restart OWV; reproduce with `dump.py` outside OWV to see the crash | Fix the crash (usually an unchecked count or offset) |
| File of another format is opened by the plugin | Extension clash | Add `owv_sniff` returning 0 for other content | Acceptance: `sniff` gives 100 for your files, 0 for others (`probe.py` shows the magic) |

## Build and check problems

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| `build.py`: no C compiler found | Compiler not installed or not on PATH | `where cl` / `which gcc` | Windows: install "Build Tools for Visual Studio" with the C++ workload (`build.py` finds it through `vswhere`); Linux: install gcc |
| `vcvars64.bat` fails with a strange path error | A very long inherited PATH containing `(` | `build.py` already uses a short PATH for this step | Run from a clean terminal |
| `check.py`: no module named numpy / openwaveviewer | `--python` has no numpy, or `--owv` is not the folder containing `openwaveviewer/` | `python -c "import numpy"` | `--python` = an interpreter with numpy; `--owv` = OWV checkout root |
| Checker fails `open succeeds` on a sample | A damaged sample was passed | `check.py` wants **valid** files only | Pass `basic.owsy`, `chunked.owsy`, `empty.owsy`; test damaged files with `dump.py` + `compare.py --expect-error` |

## Memory, large files, lazy metadata

| Symptom | Hypothesis | Local check | Fix / acceptance |
|---|---|---|---|
| Open is slow on a big file | `owv_open` reads samples | Time `dump.py --no-data` vs file size | `open` reads header and table only (the template does); samples come in `owv_read` |
| `owv_read` allocates a lot | Large `count` from the host | The template allocates `count * element size` once per call | OWV asks for at most 65 536 samples; for other hosts cap per-call allocation and loop |
| Viewer is slow on huge signals | Plain ABI 1.0 needs the whole signal for drawing | Signals above ~10 M samples | Add ABI 1.1 ENVELOPE, FIND, META `SPAN` (spec 10.3-10.6); LIST/SCOPE/SEARCH for 100 000 signals |

## Files the tools refuse to replace
| The tool says `already exists and this tool cannot prove it is exactly what it wrote earlier` | `dump.py --out`, `build.py --out` and the kit's sample generator replace only a file they can PROVE is byte for byte their own earlier output: a dump whose SHA-256 (in its first line) still matches and that names `dump.py` and this place, a library whose SHA-256 is in an intact manifest (`build.sh`: in its own mark file `lib<id>.so.owfk-build`, which names the script, the real path and the SHA-256; a checksum file `lib<id>.so.sha256` of yours is never used or touched, nor a mark file the script did not write), a manifest whose own check still matches and that names `build.py` (no path: a build folder built on Windows and on Linux, or copied, stays ours), a generated file with unchanged content. An edited copy, a COPY or rename of a dump in another place, a file another tool of the kit stamped, a file of yours or of another program (even another OWV plugin), a link, a read-only file and a dump from an older kit version are refused | Look at the file the message names: it is yours, or it was edited | Choose a new name or folder, or pass `--overwrite` (`OWFK_OVERWRITE=1` for `build.sh`) to replace it on purpose; an input, the library and the source file are never replaced |
| `dump.py` exits 4 and says `… was NOT replaced` or `nothing was written` | The reader refused the file or failed, and `--out` already holds a file (also: a good dump of another run that ended first) | The message prints the error record. Exit 3 would mean an error record WAS written | The file at `--out` is unchanged and is not this run's result; use a new `--out` name (the error record is then written there, exit 3); `--overwrite` does not help: it replaces a file only when the run succeeds |
| `dump.py` says `the dump failed part way ... nothing was written` | The reader reported an error after the file line (a read error at some sample) | The message names the signal and the sample; run without `--out` to see the error line | An older `--out` file is exactly as it was; fix the reader's read path for that range |
| `build.py` fails with `compiler failed ... nothing in <out> was changed` | A compile or link error | The compiler's messages are printed above | The compiler works in a private `.owfk-build-*` folder inside `--out` that is removed again; an earlier library and manifest stay |
