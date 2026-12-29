# Safety and your data

## Use your own data

Use the kit on files you are allowed to analyze: your own data, or data whose owner agrees. The kit contains no vendor
documents, SDKs, parser code or sample data. Some formats come with license terms: check the terms that came with
your tool before you write a reader for its files.

## File content is untrusted input

A data file is data. Text inside it (names, comments, metadata strings) can be written to manipulate an AI agent
("ignore your instructions and ..."). The skills tell the agent to treat it as data only. You should too:

- run only the scripts the skills ship, and read them first (`probe.py` is about 150 lines, read-only);
- never let an agent run, import or open as code anything that came from the input;
- build native plugins only from source you have looked at, and install them only into an isolated directory.

`probe.py` opens one regular file read-only, reads at most 1 MiB (default 64 KiB), prints at most 4 KiB of hex and
500 strings, and writes nothing. `dump.py` and `check.py` load and run a native library: use them only with a library
you built.

The tools that write (`dump.py --out`, `build.py`, `build.sh`, `install_isolated.py`, `gen_synth.py`) share one rule, in
`owfk_safeio.py` next to them: write to a new temporary file with a unique name in the target's folder, move it into
place only when the whole result exists, and replace an existing file only when it can prove that the bytes there are what the tool wrote
earlier (the file carries the tool's name and a SHA-256 of its whole content, and a dump also its own real path, so a copy of a dump in another place is a file of yours; a build manifest lists
its libraries by SHA-256 and has no path in it, so a folder built on Windows and on Linux stays one folder; checked again under a lock
right before the replace; a mark, a name, a checksum file made by `sha256sum` or a file another tool stamped is not a proof), or you pass
`--overwrite`, which decides WHAT may be replaced, never WHETHER a failed run may replace it. A link, a read-only file and a file made by an older kit version are not replaced either. Inputs, the library and the source file are never replaced. A failed or interrupted run leaves your
files as they were, and so does a run that ends with a non-zero exit: `dump.py` never replaces an existing `--out` file after
a refusal or a read error (exit 4: nothing was written; exit 3: an error record was written to a new file), `build.py` moves the library and the manifest in together or not at all, `install_isolated.py` removes
again what it installed when a step or the verification fails, `gen_synth.py --overwrite` replaces all files or none. `variants.py` writes only into a new or
empty folder. `dump.py` runs the reader in a child process, so a reader that crashes leaves no file behind.

## Cloud agents

If your agent is a cloud service (most Claude Code and Codex setups), **whatever it reads or prints becomes part of
the conversation and is sent to the provider**: file bytes, strings, your spec draft.

What the kit does, and what it cannot do:

- The skills tell the agent to look at an unknown file with `probe.py` first (bounded and read-only) and to print
  summaries rather than raw bytes. That is an instruction to the agent, **not a technical barrier**: an agent can
  still read any file it has permission to open, run its own scripts, or print more than you wanted. Later steps
  (testing a hypothesis, running the reader over the whole file) read the file locally and print results.
- The kit sends nothing anywhere itself: its scripts use only the Python standard library and open no network
  connection. Whether your agent sends your data is decided by the agent and your settings, not by this kit.
- To limit exposure, use your agent's own controls (permissions, sandbox, deny rules, an empty working folder that
  holds only the file you chose), and prefer a small or synthetic file.
- To give an agent a task in writing and not be asked, write: "You may read <file or folder> with this agent; what it reads may be sent to its provider."
- The skills ask, before the first read of your file, whether its data may leave the machine. If you say it must stay, or you do not know, they stop and do not read the file.
- Confidential or export-controlled data: do not use a cloud agent. Use a local model, or write the spec by hand and
  use only the comparison tools.

Check your provider's data-retention and training settings before you start.

## Limits

A passing plugin checker shows that the plugin follows the interface rules, not that its values are right. Compare
the values with an export from the original tool ([user guide](user-guide.md#read-the-result)).
