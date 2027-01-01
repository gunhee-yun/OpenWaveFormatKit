# OpenWaveFormatKit (OWFK)

OpenWaveFormatKit is a general-purpose AI agent skill kit intended to assist in exploring unfamiliar waveform file formats. It provides guidance, example scripts, and sample data that may help with format analysis.

Use only data you are authorized to analyze. Support for any particular file format is not guaranteed.

## Overview

Three agent skills (instruction files that Claude Code and Codex read) and a few example scripts in Python, standard library only. The sample is made-up data in an
invented format, with a template reader for that format. The kit does not provide specifications for existing third-party formats.

## Purpose

To help you explore a waveform file format and, where the analysis succeeds, to help you write a reader for it.

## How It Works

```mermaid
flowchart LR
    F["your waveform file"] --> A["agent analyzes it (probe.py)"]
    A --> S["spec.md"]
    S --> R["reader (C source, library)"]
    R --> D["dump.py: actual.jsonl"]
    D --> C["compare.py"]
    T["trusted numbers (CSV or JSONL)"] --> C
    C --> X["result and exit code"]
```

In text: the agent analyzes your file and can help you write `spec.md` (a description of the format), then a reader. `dump.py` writes the reader's values and
`compare.py` compares them with your trusted numbers. The [user guide](docs/user-guide.md#read-the-result) explains the result.

## What You Need

- The kit (v0.1.0 preview): clone <https://github.com/gunhee-yun/OpenWaveFormatKit> or download it there (Code > Download ZIP). The guide calls the folder
  `owfk`: `git clone https://github.com/gunhee-yun/OpenWaveFormatKit owfk` gives that name. Otherwise rename the folder, or write its path where the guide says `../owfk`.
- Windows 11 or Linux x86_64.
- Python 3.8 or newer (tested with 3.9 and 3.12). Below, `python` is the command of that Python: `python` or `py -3` on Windows, `python3` on Linux.
- A C compiler: Visual Studio Build Tools with the C++ workload on Windows (no Developer Command Prompt needed), gcc on Linux.
- For the agent steps: Claude Code or Codex.
- OpenWaveViewer only if you want the optional plugin (below).

## Quick Start

A reader (`.dll` or `.so`) is native code. It runs with your user rights and can read, change or delete your files and send data out.
`dump.py --out`, `check.py` and `install_isolated.py` start it in a separate process, to help contain a reader crash; this is not an OS sandbox and does not prevent side effects.
`dump.py` without `--out` runs the reader in its own process. Run only a reader you built from source you have read, or one from a source you trust that has been checked.
A matching SHA-256 shows that the file is the same, not that it is safe.

You need no agent for this. It runs the bundled sample from install to the first check result. Open a terminal in the kit folder, the one that holds `tests/`.
It writes a folder `try` with the built reader, and may leave Python cache folders, in the kit, so use a copy of the kit if the kit is read-only or shared.

1. Check the computer. This builds and runs a sample reader and takes about five minutes; it prints a line for each check. Expect a last line that starts with `READY`.

```sh
python tests/check_setup.py
```

2. Read the sample waveform (made-up data) with the reader built from the template. This creates the folder `try` inside the kit folder. The build prints `built ...`, `manifest ...` and `package ...`
   (the compiler may print lines before them). The dump prints nothing but a warning about running readers (on stderr).

```sh
python skills/owv-native-reader/scripts/build.py skills/owv-native-reader/assets/reader_template.c --id owsy --ext .owsy --out try
python skills/owv-native-reader/scripts/dump.py try/owsy.dll examples/synth/sample/basic.owsy --out try/actual.jsonl
python skills/waveform-reader-builder/scripts/compare.py examples/synth/sample/basic.expected.jsonl try/actual.jsonl
```

On Linux type `python3` for `python` and `try/libowsy.so` for `try/owsy.dll`. The compare prints a line about `actual.jsonl`, then:

```text
RESULT: MATCH (0 difference(s), 5 expected signal(s); 5 sample by sample)
exit code 0: the complete check passed
```

`MATCH` means every sample of the five signals of this made-up sample equals the values that the sample generator computed from formulas. It says nothing about another file or format.

3. Remove the Python cache folders (`__pycache__`), so that the guide can copy the skills out of the kit cleanly. Keep `try`: it holds the reader you built.
   Delete it when you no longer need that reader.

```bash
find . -name __pycache__ -type d -prune -exec rm -rf {} +
```

```powershell
Get-ChildItem -Recurse -Directory -Filter __pycache__ -Force | Remove-Item -Recurse -Force
```

The same steps with an agent: [docs/user-guide.md](docs/user-guide.md).

## Using Your Own Waveform Files

Install the skills in your project (the guide has the commands for Claude Code and Codex), start the agent in that folder and tell it four things:
where the file is, that you may analyze it, a fact about the time axis, and which numbers you trust. For example:

> Use the waveform-format-analysis skill on ./data/run1.dat. I may analyze this file. The time axis is a transient from 0 to 10 us. Write the format description
> to spec.md and give evidence for each claim. Then use waveform-reader-builder and owv-native-reader to write a reader, and compare its values with ./data/run1.csv,
> which I exported from the original tool.

You run the original tool: the agent asks you for small experiments and exports. The guide explains each step and how to read the result.

## OpenWaveViewer Integration (Optional)

A reader you build with the kit is a library that OpenWaveViewer (OWV) can load as a plugin. You can skip this: the library and the JSONL output work without OWV.

**With an AI agent:** you do two things in the window, Import package and Approve. Then ask your agent to check the reader through `owv-mcp` (OpenWaveViewer's MCP server, set up in your agent; you need an OWV version that has it). It needs no window and no menu names. For example: "I approved the owsy reader. Check it through owv-mcp: open examples/synth/sample/basic.owsy and compare every value with examples/synth/sample/basic.expected.jsonl." No MCP tool can approve a reader, on purpose. The check covers only what the reference file covers; with a reference for part of the data it is a partial check. A mismatch is not always a decoding error: the agent first checks the reader, signal mapping, units and range. Without an agent, use the menus as below.

If you use OWV, remember that a reader is a program with your rights (see [Quick Start](#quick-start)). Then install it:

1. In OWV choose Settings > Reader Manager > Import package and pick `<id>.owvplugin.zip`, which `build.py` writes next to the library (the Quick Start
   made `try/owsy.owvplugin.zip`). The manifest `<id>.owvplugin.json` next to the library also works.
2. OWV asks you to approve the reader. Approve it.
3. Choose File > Open WaveFile… and open `examples/synth/sample/basic.owsy`. The reader is `owsy`; you see five signals: `clk`, and four under `top`.

The reader stays installed after a restart. Revoke approval in the Reader Manager removes it. Details, and a scratch-folder install for developers:
[the guide](docs/user-guide.md#openwaveviewer-plugin-optional).

## Supported Scope and Limitations

- In scope: analog signals with one time axis per file, a reader in one C file, and a check of its values against a JSONL or CSV export. This does not mean that a given file format will work.
- Not supported: complex (AC) data, several datasets in one file.
- Limits: the kit was tested on its invented sample format only, on Windows 11 and Linux x86_64. A CSV check can find a contradiction but cannot
  prove a reader right.
- The skills do not get round encryption or access control, and do not decompile programs.
- Analyzing a file, sending its contents to a cloud service and giving a reader to others are three separate permissions: see
  [docs/safety.md](docs/safety.md).

What was tested and what was not: [docs/status.md](docs/status.md).

## Documentation

- [docs/user-guide.md](docs/user-guide.md): install, the worked example, your own file, reading results
- [docs/reference.md](docs/reference.md): exit codes, CSV rules, tolerances, file protection, the reader interface
- [docs/install.md](docs/install.md): skills for Claude Code and Codex, personal installs
- [docs/safety.md](docs/safety.md): your data and cloud agents
- [docs/status.md](docs/status.md): tested platforms
- `skills/`: the three skills, written for the agent

## License

[Apache-2.0](LICENSE)
