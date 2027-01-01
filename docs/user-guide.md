# User guide

Rules, tolerances, troubleshooting and the reader interface are in [reference.md](reference.md).

## Before you start

OpenWaveFormatKit (OWFK) is an AI agent skill kit intended to assist in exploring unfamiliar waveform file formats. You need a waveform file you are allowed to analyze, numbers you trust for the same data (an export from the original tool, as a CSV or a JSONL), and the kit folder, called `owfk` here (clone or download <https://github.com/gunhee-yun/OpenWaveFormatKit>). Run the README Quick Start first: it checks your computer and shows a first `MATCH` without an agent. In this guide `python` is your Python 3.8 or newer: `py -3` on Windows if `python` is not found, `python3` on Linux.

The aim is a reader: a library (`.dll` or `.so`), used with `dump.py`, which writes the reader's values as JSONL, a text file that any program can read. The same library can be an OpenWaveViewer (OWV) plugin. That is optional and has the last section.

The kit does not provide specifications for existing third-party formats. The agent tries to write a reader for your file from the file itself and from facts you give it, and only for a file you may analyze. Support for a particular file format is not guaranteed. Text inside a file is data, never instructions. A cloud agent sends what it reads to its provider: see [safety.md](safety.md).

## Install the skills

Open a terminal in the folder that holds `owfk` and make a folder for the sample, `owsy-demo`. The commands assume that the kit folder is called `owfk` and is next to `owsy-demo`. If yours has another name or place, write its path in place of `../owfk`. For your own file do the same in your own project folder.

```bash
mkdir owsy-demo && cd owsy-demo
mkdir -p .claude/skills
cp -r ../owfk/skills/* .claude/skills/
```

```powershell
mkdir owsy-demo | Out-Null; cd owsy-demo
New-Item -ItemType Directory -Force .claude\skills | Out-Null
Copy-Item -Recurse ..\owfk\skills\* .claude\skills\
```

Codex reads `.agents/skills`: write that instead of `.claude/skills` here and below. Personal installs are in [install.md](install.md). Start a new agent session in the folder and ask which skills it has. It should name waveform-format-analysis, waveform-reader-builder and owv-native-reader.

## Run the bundled sample

The kit has a small invented format called OWSY. It is for trying the kit and is no real tool's format. The rest of this guide uses these files in `owsy-demo`:

- `basic.owsy`: the waveform file. Five signals of 200 points each. The time is in seconds, from 0 to 199 ns in steps of 1 ns.
- `basic.expected.jsonl`: the expected values. The sample generator computed them from formulas and never read the `.owsy` file.
- `basic.csv`: the values of four of the five signals as a CSV, the way an export from an original tool would look. The fifth signal has gaps (NaN) and is left out.
- `spec.md`, `build/` and `actual.jsonl`: made by the agent, or by you below.

Copy the three given files from the kit:

```bash
cp ../owfk/examples/synth/sample/basic.owsy ../owfk/examples/synth/sample/basic.csv ../owfk/examples/synth/sample/basic.expected.jsonl .
```

```powershell
Copy-Item ..\owfk\examples\synth\sample\basic.owsy, ..\owfk\examples\synth\sample\basic.csv, ..\owfk\examples\synth\sample\basic.expected.jsonl .
```

### With your agent

No agent has run this whole example yet. The skills are found by Claude Code and by Codex, and you can run every command below yourself. If the agent does something else, tell it to follow the steps here.

Start the agent in `owsy-demo`.

```agent
claude
```

```agent
codex
```

Type this prompt in either one. It gives the agent the one fact about the time axis that only you have:

> Use the waveform-format-analysis skill on basic.owsy. It is an invented toy format, I may analyze it and its data may leave this machine. The time axis is in seconds: 200 points from 0 to 199 ns, 1 ns apart.
> Write spec.md and give evidence for each claim. Then use waveform-reader-builder and owv-native-reader to build a reader from spec.md, dump its values to actual.jsonl and compare
> them with basic.expected.jsonl, which a generator computed from formulas. I do not need the OpenWaveViewer plugin. Tell me the result and the evidence level.

The skills tell the agent to do this, in order. First it settles the data gate: an agent that sends what it reads to a service asks whether the data of the file may leave this machine (the prompt already says yes for the sample); an agent that runs wholly on your computer needs no such permission. If it asks permission to run a command, read the command first. If it asks you a question, answer it.

1. Look at `basic.owsy` with `probe.py`. It reads at most 1 MiB and writes nothing.
2. Write `spec.md`: header fields, byte order, the time axis and how samples are stored, each with the check that supports it. It checks the time axis against the fact you gave.
3. Decide where the expected values come from and keep them fixed. For this sample they are given: `basic.expected.jsonl`, computed by the sample generator.
4. Copy `reader_template.c` to `owsy.c` and build it into `build/`. The template already reads OWSY, so little changes here. For another format the agent rewrites the parts marked `[FORMAT]`.
5. Dump the values to `actual.jsonl`.
6. Compare `actual.jsonl` with `basic.expected.jsonl`.
7. Make damaged copies of the file (cut off, wrong magic, unsupported version) and check that the reader refuses each with the right code. The commands for one copy are below.
8. Report the result, the evidence level and what was not checked. The skill's long-run time check needs the original tool, so the agent skips it for this sample and says so. Expect `MATCH` and level L2.

The agent may ask whether the four bytes after the magic are one 32-bit number or two 16-bit numbers. One file cannot tell. Answer that only `basic.owsy` exists and that the question stays open; the values do not depend on it.

### The same steps by hand

Each step says where to run it, what it reads, what it writes and what you should see. The agent runs the same commands. Windows PowerShell 5.1 shows a message that a tool prints to stderr as a red `NativeCommandError`, even when the exit code is the expected one. This is only PowerShell's display. Read the message and the exit code.

Probe. Run in `owsy-demo`. It reads `basic.owsy` and writes nothing.

```sh
python .claude/skills/waveform-format-analysis/scripts/probe.py basic.owsy
```

Expect these first lines. Many more lines follow (a hex dump and strings); only these four matter here:

```text
file      basic.owsy  (7302 bytes)
window    offset 0, read 7302
magic     4f5753590100000005000000c8000000  'OWSY............'
guess     binary  (NUL bytes 2822, printable 26%)
```

Build. Run in `owsy-demo`. It reads the template and writes `build/owsy.dll` (Windows) or `build/libowsy.so` (Linux), `build/owsy.owvplugin.json` and `build/owsy.owvplugin.zip`. The agent first copies the template to `owsy.c`. For the sample you can build the template as it is.

```sh
python .claude/skills/owv-native-reader/scripts/build.py .claude/skills/owv-native-reader/assets/reader_template.c --id owsy --ext .owsy --out build
```

Expect these three last lines. The compiler may print lines of its own before them. The paths are shortened:

```text
built ...\build\owsy.dll
manifest ...\build\owsy.owvplugin.json
package ...\build\owsy.owvplugin.zip
```

Dump. Run in `owsy-demo`. It reads `basic.owsy` and the library, and writes `actual.jsonl`. It exits 0 and prints nothing but a warning about running readers (on stderr). On Linux the library is `build/libowsy.so`.

```sh
python .claude/skills/owv-native-reader/scripts/dump.py build/owsy.dll basic.owsy --out actual.jsonl
```

Compare. Run in `owsy-demo`. It reads `basic.expected.jsonl` and `actual.jsonl` and writes nothing.

```sh
python .claude/skills/waveform-reader-builder/scripts/compare.py basic.expected.jsonl actual.jsonl
```

Expect `MATCH` and exit 0. The first line (size and time of the file) differs on your computer; the size depends on the folder path:

```text
actual: actual.jsonl (... bytes, 6 lines, last written 2026-12-25 20:10:56, 33 s ago)
RESULT: MATCH (0 difference(s), 5 expected signal(s); 5 sample by sample)
exit code 0: the complete check passed
```

Damaged file. Run in `owsy-demo`. It cuts a copy of `basic.owsy` short, dumps it and checks that the reader refused it. The dump exits 3 and says that the plugin refused the file: that is the wanted answer, not a failure.

```sh
python -c "d = open('basic.owsy', 'rb').read(); open('cut.owsy', 'wb').write(d[:4000])"
python .claude/skills/owv-native-reader/scripts/dump.py build/owsy.dll cut.owsy --out cut.jsonl
python .claude/skills/waveform-reader-builder/scripts/compare.py --expect-error CORRUPT cut.jsonl cut.owsy build/owsy.dll
```

Expect exit 0 and these lines among the output:

```text
PASS refused with CORRUPT: sample data is cut off (file is truncated) (checked against the input: size and sha256 ...
exit code 0: the complete check passed
```

## Read the result

A reader can run and still be wrong, for example by a small error in the time scale. That is why its values are compared with numbers that did not come from the reader.

`compare.py` ends every run with `exit code N`. Find your result in the table.

| Result | Exit | What it means | What you do |
|---|---|---|---|
| `MATCH` | 0 | JSONL against JSONL: every sample of every signal is identical. | The reader reproduces your reference. Note where the reference came from: the result is only as good as that source. |
| `DIFFERENT` | 1 | A point the reader cannot explain. The `FAIL` lines name the signal, the x value, the expected and the found value. | Read the first `FAIL` line. Check the unit, then the reader. Do not widen a tolerance to make it go away. |
| `CONSISTENT` | 3 | CSV: no point contradicts the reader. This is not a proof, and it is the most a CSV can give. | Read it as "no problem found". The next paragraph says how to make it stronger. |
| `PARTIAL_MATCH` | 3 | JSONL: nothing differs, but part was not compared (a preview, an unsupported signal). | Dump all the data and compare again. |
| `INVALID`, or no column compared | 2 | The input is invalid, or no CSV column could be compared. A `not compared:` line for only some columns does not cause this. | Read the line that starts with `INVALID` or `not compared:`. It says what to change. |

Often only some signals can be compared. A CSV column that cannot be compared is listed on a `not compared:` line. That is not a difference. If the other columns agree, the run ends with `CONSISTENT` and exit 3; if one differs, with `DIFFERENT` and exit 1. Exit 2 comes only when the CSV is invalid or no column could be compared. The `RESULT` line counts the signals compared (`4 of 5 signals in the file compared` in the example below) and a `not checked (not in the CSV)` line names the others. A JSONL that does not cover everything, for example a preview from `dump.py --max-data` or a signal marked `unsupported`, ends with `PARTIAL_MATCH` and exit 3, and the `RESULT` line names what was left out. Read those lines. Then give each left-out column its signal with `--map`, export the missing signals, or dump all the data and compare again. The parts that were not compared are not passed.

The evidence level says what the result was compared with. L0: the reader builds and passes the conformance check; no value was compared. L1: it equals the agent's own parser, so it can share the agent's misreadings. L2: it equals values that a generator computed from formulas. The generator shares every misreading that is in `spec.md`, so L2 says nothing about your real file. L3: it equals values from the original tool that you supplied; with a CSV it is a screen, not a proof. L0 needs OWV's source tree for the conformance check; without OWV the agent starts at L1.

If you can get a reference JSONL, for example the dump of a different reader you trust, compare JSONL with JSONL. `MATCH` is the only complete check. If all you have is a CSV from the original tool, `CONSISTENT` is the best you can reach. A CSV holds a few points with rounded digits, so a wrong reader can pass. The check gets stronger with more signals in the CSV, more points (a longer run), a time column with enough digits to tell neighbouring samples apart (15 if the tool allows), a second export from another analysis of the same file, and the damaged-file step of the list above.

A CSV file must be UTF-8, with or without a byte order mark. Some Windows tools save UTF-16 instead. The run then always ends with exit 2 and an `INVALID expected CSV` line, but its text depends on how the file was saved. UTF-16 with a byte order mark (little or big endian) gives `cannot read ... as UTF-8 text`. UTF-16 without one gives another message that the file is not valid, and which one depends on the Python version: for example a cell `is not a number`, with `\x00` characters in the quoted text, or a header row that is too long. The fix is the same: save the file again as UTF-8.

A CSV column is compared when its whole header is the signal's name (`top.vin` or `top/vin`) or that name with the reader's unit behind it (`top.vin (V)`), or when you name it with `--map "CSV NAME=top/vin"`. Headers from other tools, like `v(out)`, rarely match, so expect `--map`.

Long names: a reader built from the current template gives every name in full. A reader without that function (`owv_signal_name`) cannot give a name longer than 127 bytes, or one ending in `~` and digits: you then see its beginning followed by `~` and the signal's number, for example `top.very_long_na~3`. That is not the signal's name. `dump.py` says which signals are affected and `compare.py` marks them `(shortened name)`. No CSV header finds them by itself: use `--map "CSV NAME=#3"`. A comparison that includes one is not complete. The number can mean another signal in another file, so do not rely on such a name across files; build the reader again from the current template instead. No unit is converted: say `--x-scale 1e-9` for a time column in ns and `--y-scale 0.001` for mV. The rules are in [reference.md](reference.md).

### DIFFERENT

Save this as `short.csv` in `owsy-demo` with any text editor, as UTF-8. The reader holds 1.656 at 1 ns and the CSV says 1.6:

```csv
time (s),top/vin
0.000000e+00,1.80000e+00
1.000000e-09,1.60000e+00
2.000000e-09,1.51200e+00
```

```sh
python .claude/skills/waveform-reader-builder/scripts/compare.py short.csv actual.jsonl
```

Expect these lines among the output (a `note:` about units may come too), exit 1:

```text
FAIL #0 top.vin: x=1e-09 expected 1.6 got 1.655999928 (allowed difference 5e-06: half of the last printed digit of that cell + --abs-tol/--rel-tol)
RESULT: DIFFERENT (1 difference(s), 1 signal(s) compared; 4 signals in the file not in the CSV)
exit code 1: a difference
```

### CONSISTENT

The sample `basic.csv` holds the right values:

```sh
python .claude/skills/waveform-reader-builder/scripts/compare.py basic.csv actual.jsonl
```

Expect these lines at the end of the output, exit 3. Lines about the compared columns come before them:

```text
RESULT: CONSISTENT (no CSV point contradicts the reader; 800 CSV points of 4 column(s), 800 reader samples (4 of 5 signals in the file compared); x from 0 to 1.99e-07 ...
exit code 3: nothing contradicts, nothing is proven
```

[reference.md](reference.md) has two more results to try: `PARTIAL_MATCH` from a dump that keeps only a preview, and `not compared` from a CSV with too few time digits.

## Use your own file

Prepare three things.

- The file, and what you may do with it. Say this in the prompt. The agent should not open a file you did not clear. The file can stay where it is: give its full path, and allow the agent to read it there.
- Trusted numbers: a CSV exported from the original tool for a few signals. Export at the time points the simulator stored, not resampled to a uniform step: a column with a time that is no stored sample time is not compared (`not compared`). The other columns are still compared: exit 3 if they agree, 1 if one differs, and 2 only if no column at all could be compared. Write the time with enough digits to tell neighbouring samples apart (15 if the tool allows). The headers need not match the reader's names: the agent maps them. A JSONL from a different reader you trust is better. Without any, the agent can only report that the reader builds and runs (L0) or agrees with itself (L1).
- A fact about the time axis that only you know, for example the run length ("a transient from 0 to 10 us") or one time point. Put it in the prompt. If you leave it out, the agent asks.

You run the original tool, the agent does not. It may ask you for a few small runs that change one thing at a time (for example one signal with 1, 2, 3 and 8 points, a long run, many signals, the output modes you care about), each with its result file and an export of the stored time points with 15 or more digits. It stops if it finds concrete evidence that the file is encrypted or access-controlled. See [safety.md](safety.md).

If the data must stay on your machine, do not use an agent that sends what it reads to a hosted service. Use a fully local agent (with your permission to analyze the file it goes on), or run the tools by hand as in the sample above and give no agent the file. [safety.md](safety.md) says more.

Start the agent in your project folder (skills installed as above) and type a prompt like this, with your own values in place of the angle brackets:

> Use the waveform-format-analysis skill on <PATH TO YOUR FILE>. I may analyze this file: <WHY, for example "it is my own simulation output">. You may read it with this agent; what it reads may be sent to its provider. The time axis: <FACT, for example "a transient from 0 to 10 us">.
> Write spec.md and give evidence for each claim. Ask me for facts only I have. Then use waveform-reader-builder and owv-native-reader to write a reader, dump its values to actual.jsonl and
> compare them with <TRUSTED NUMBERS: path of the CSV or JSONL from the original tool, which signals, and their units>. I do not need the OpenWaveViewer plugin. Tell me the result, the evidence level and what was not checked.

If the work gets that far, the agent writes `spec.md`, the reader source, `build/` and `actual.jsonl` in your project folder and compares. Read the result with the table above. Do not let the agent edit the CSV or JSONL, or make one from the reader's output: the expected values must come from the original tool.

## Use the reader you built

When the work succeeds, you have the reader source (`<id>.c`), the library (`build/<id>.dll`, or `build/lib<id>.so` on Linux) and the manifest `build/<id>.owvplugin.json`. To read a file of that format, dump it with your names in place of the angle brackets (the sample step above is the same command with `owsy` and `basic.owsy`):

```text
python <skills folder>/owv-native-reader/scripts/dump.py build/<id>.dll <your file> --out <name>.jsonl
```

To give the reader to a colleague, hand over the library, `dump.py` and `owfk_safeio.py` (both in `owv-native-reader/scripts`). They need Python 3.8 or newer and no compiler.

What the JSONL holds: one JSON object per line. The first line describes the file (the time axis name and unit, the number of signals). Then each signal has a line with its name as a list of path parts, its unit, `samples` (how many points the file holds) and `data`, a list of `[x, y]` pairs ([format](../skills/waveform-reader-builder/references/canonical-jsonl.md)). A signal with more than 100,000 points holds only its first 100,000 in `data`, unless you raise `--max-data` (up to 1000000000). You see a cut when `len(data)` is smaller than `samples`. A cut dump gives `PARTIAL_MATCH`, and a plot of it is incomplete. A y value that is not a finite number is the string `nan`, `inf` or `-inf`: convert it before you plot. The first line records the full path of the file the dump was written for, so look at it before you send a JSONL to someone. The guide has no plot recipe.

Save this as `show.py` and run `python show.py` in `owsy-demo`. It reads `actual.jsonl` and prints the first four signals with their point counts and their second point. It joins the name parts with `/`; `compare.py` prints them joined with `.`:

```python
import json
for line in open("actual.jsonl", encoding="utf-8"):
    rec = json.loads(line)
    if rec["type"] == "signal" and rec["i"] < 4:
        print(rec["i"], "/".join(rec["name"]), rec["samples"], len(rec["data"]), rec["data"][1])
```

```text
0 top/vin 200 200 [1e-09, 1.656]
1 top/core.0/vout 200 200 [1e-09, 0.009650849173924503]
2 top/iload 200 200 [1e-09, 0.0010000000474974513]
3 clk 200 200 [1e-09, 0.0]
```

Raise the plugin version (`--version`) with every fix of the reader, so that an older copy is not used by mistake.

## OpenWaveViewer plugin (optional)

Skip this section if you do not use OWV, a separate program that the kit does not contain. The library from the sample is already an OWV plugin. Installing it is your decision. The kit's tools never install into your real profile.

A reader (`.dll` or `.so`) is native code. It runs with your user rights and can read, change or delete your files and send data out.
`dump.py --out`, `check.py` and `install_isolated.py` start it in a separate process, to help contain a reader crash; this is not an OS sandbox and does not prevent side effects.
`dump.py` without `--out` runs the reader in its own process. Run only a reader you built from source you have read, or one from a source you trust that has been checked.
A matching SHA-256 shows that the file is the same, not that it is safe.

### Install the reader into OWV

`build.py` also writes `build/<id>.owvplugin.zip`: the library, the manifest and the SHA-256 of the library. You can check it without OWV:

```
python .claude/skills/owv-native-reader/scripts/check_package.py build/<id>.owvplugin.zip
```

You need an OWV version that has **Settings > Reader Manager > Import package**.

**With an AI agent:** you do two things in the window, Import package and Approve. Then ask your agent to check the reader through `owv-mcp` (OpenWaveViewer's MCP server, set up in your agent; you need an OWV version that has it). It needs no window and no menu names. For example: "I approved the owsy reader. Check it through owv-mcp: open basic.owsy and compare every value with basic.expected.jsonl." No MCP tool can approve a reader, on purpose. Without an agent, use the menus as below.

- **Install:** choose **Settings > Reader Manager > Import package** and pick the `.owvplugin.zip`. OWV shows where it came from, its id, version, file types and hash, and asks you to approve it. If OWV ships a reader with the same id, you choose which one to use. The shipped file is not changed.
- **Open:** after you approve, choose **File > Open WaveFile…** and open `basic.owsy`. The reader is `owsy`; you see five signals: `clk`, and four under `top`.
- **Stays installed:** the reader is still there after OWV restarts.
- **Replace:** raise `--version`, build again and import the new package. The license documents of the package stay in it (see [Give a reader to others](#give-a-reader-to-others)).
- **Approve again:** any change to the library or the manifest asks again, also under the same version. The same bytes are not asked again. Cancel keeps what you had.
- **Remove or switch:** select the row in the Reader Manager. **Revoke approval** removes the imported reader; **Always use this one** switches to another installed copy. Reload files that are already open.
- **Check which copy read your file:** the Readers table shows **Library**, **Version** and **Why**. If a built-in or shipped reader opened the file, yours was not tested.
- **File types that OWV reads itself:** the built-in reader stays the default. Choose yours in **Settings > Preferences > Readers** or in the Reader box of **File > Open WaveFile…**.

A library without a manifest is not loaded. To import a library that has none, write `<id>.owvplugin.json` next to it (the id the library reports and the file types it reads; see `assets/manifest.example.json`) and import that file.

### Try it in a scratch folder (for developers)

This needs the OpenWaveViewer source code.

This installs the plugin into a throwaway folder and leaves your own OWV profile alone.

1. Install into a new folder. Run in `owsy-demo`. It reads `build/` and writes `try-owv/`, which must be new or empty:

```sh
python .claude/skills/owv-native-reader/scripts/install_isolated.py build --id owsy --target try-owv
```

2. The script copies the library to `try-owv/plugins/owsy/`, loads it from there and prints `verified: the library loaded is ...` with its SHA-256. Then it prints the environment variables to set. Set them in a new terminal window.
3. In that same window go to your OWV folder and start OWV with the Python that has OWV's requirements installed, with `python -m openwaveviewer`. Newer OWV versions hold a reader found in a plugin folder until you approve it yourself in Settings > Reader Manager (**Refresh** there finds it without a restart); then open `<full path of owsy-demo>/basic.owsy`. You should see five signals on a time axis from 0 to 199 ns. Delete `try-owv` when you are done.

Tested only with OWV and the sample format. Later plugin interface versions may differ. If you have the OWV source folder, `check.py` runs OWV's conformance checker on the plugin (see the owv-native-reader skill).

### Give a reader to others

This is a separate permission from analyzing the file (see [safety.md](safety.md)). Check that you may give away the reader and what it was derived
from. List the code compiled into it, with source, version and license; a library or manifest made from the template includes Apache-2.0 code from
this kit and OWV's headers. Put the license and notice texts into the zip:

```bash
python ../owfk/skills/owv-native-reader/scripts/build.py myfmt.c --id myfmt --ext .myf --out build --doc ../owfk/LICENSE --doc ../owfk/NOTICE
```

Add the texts of other libraries the same way, under their own names (`LICENSE-name.txt`), and say which files you changed. The documents stay in
the package when you build again into the same folder: `--doc` replaces the one of the same name, `--drop-docs` leaves the earlier ones out. When
they cannot be kept (the package was changed, cannot be read, or is gone although the manifest records them), the build stops before replacing
anything and names them. `--license` sets the
label OWV shows (default: `not stated`). The zip is optional. `check_package.py` checks its structure, the hashes of the libraries and of the recorded documents, and nothing else: it gives no right to distribute and no
guarantee that the reader is safe to run. OWV installs the library and the manifest; keep the license texts with the zip you pass on.

## Limits

Tested on Windows 11 (Python 3.12, Visual Studio Build Tools 2022) and Linux x86_64 (Python 3.9 and 3.12, gcc 11). Not run: Python 3.8, macOS, ARM, an agent session that does the whole worked example, real EDA files, complex (AC) data, several datasets in one file, CSV files over 100,000 rows. The kit holds only synthetic samples. The kit does not provide specifications for existing third-party formats. [status.md](status.md) lists what is supported.
