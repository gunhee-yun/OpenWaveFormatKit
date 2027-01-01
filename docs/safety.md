# Safety and your data

## Use your own data

Use the kit on files you are allowed to analyze: your own data, or data whose owner agrees. The kit contains no vendor
documents, SDKs, parser code or sample data. Some formats come with license terms: check the terms that came with
your tool before you write a reader for its files.

## What an agent may do with the skills

- It works only on files you confirmed it may analyze, in the workspace you allowed.
- It does not search the install folders, binaries or non-public SDKs and headers of the tool that writes the format, does not decompile or
  disassemble, and does not use leaked material. Published open standards, RFCs and technical documents are fine, with the source recorded.
- It never runs the original simulator or tool: that can take a license seat, overwrite files or expose design data. It asks you to run small
  experiments and to hand it the result files and exports.
- Inside these limits it runs the kit's scripts, a local compiler, its own readers and test programs, and synthetic generators without asking at
  each step. That is an instruction to the agent. Your agent's permission settings decide what it can really run.

## Three separate permissions

- **Read and analyze** a file on your machine.
- **Send** what is read from it (names, paths, header text, values) to an external AI or cloud service.
- **Give others** a built DLL or SO, its source, or anything derived from your files.

One does not give another. Say which ones you give; the agent does not ask again for a given one at each step.

Waveform files, reference CSV and JSONL, the spec and logs can hold absolute paths, signal names and header text. Look through them before you hand
any of them to a colleague, and hand over only what that person needs.

## Encryption and access control

On concrete evidence that a file is encrypted or access-controlled (an explicit flag, a key, password or license check needed to open it, or your
word), the agent stops that analysis and reports it. It does not try to get round it. A file that is only compressed or packed is not such evidence.

This is a different rule from the one on writing output (below), which keeps your files from being overwritten.

## File content is untrusted input

A data file is data. Text inside it (names, comments, metadata strings) can be written to manipulate an AI agent
("ignore your instructions and ..."). The skills tell the agent to treat it as data only. You should too:

- run only the scripts the skills ship, and read them first (`probe.py` is about 150 lines, read-only);
- never let an agent run, import or open as code anything that came from the input;
- build native plugins only from source you have looked at, and install them only into an isolated directory.

`probe.py` opens one regular file read-only, reads at most 1 MiB (default 64 KiB), prints at most 4 KiB of hex and
500 strings, and writes nothing. `dump.py`, `check.py` and `install_isolated.py` run a native library: see
[A reader is a program](#a-reader-is-a-program).

## A reader is a program

A reader (`.dll` or `.so`) is native code. It runs with your user rights and can read, change or delete your files and send data out.
`dump.py --out`, `check.py` and `install_isolated.py` start it in a separate process, to help contain a reader crash; this is not an OS sandbox and does not prevent side effects.
`dump.py` without `--out` runs the reader in its own process. Run only a reader you built from source you have read, or one from a source you trust that has been checked.
A matching SHA-256 shows that the file is the same, not that it is safe.

## Writing output without overwriting your files

The tools that write (`dump.py --out`, `build.py`, `build.sh`, `install_isolated.py`, `gen_synth.py`) share one rule, in
`owfk_safeio.py` next to them: write to a new temporary file with a unique name in the target's folder, move it into
place only when the whole result exists, and replace an existing file only when it can prove that the bytes there are what the tool wrote
earlier (the file carries the tool's name and a SHA-256 of its whole content, and a dump also its own real path, so a copy of a dump in another place is a file of yours; a build manifest lists
its libraries by SHA-256 and has no path in it, so a folder built on Windows and on Linux stays one folder; checked again under a lock
right before the replace; a mark, a name, a checksum file made by `sha256sum` or a file another tool stamped is not a proof), or you pass
`--overwrite`, which decides WHAT may be replaced, never WHETHER a failed run may replace it. Without `--overwrite`, a link, a read-only file and a file made by an older kit version are not replaced either. With `--overwrite` they are: a link itself is replaced, not the file it points to, and a read-only file is replaced too. Inputs, the library and the source file are never replaced. A failed or interrupted run leaves your
files as they were, and so does a run that ends with a non-zero exit: `dump.py` never replaces an existing `--out` file after
a refusal or a read error (exit 4: nothing was written; exit 3: an error record was written to a new file), `build.py` moves the library, the manifest and the zip in one after another and puts the old ones back if a step fails or you press Ctrl-C (a killed process or a power loss in between can leave a mix; when putting an old file back fails too, the message says so and names where its old content is kept), `install_isolated.py` removes
again what it installed when a step or the verification fails, `gen_synth.py --overwrite` restores the old files the same way. One file alone is replaced in a single step. `build.sh` reports success once the new library is in place, even if it then cannot remove its old mark file; a later run may then need `OWFK_OVERWRITE=1`. `variants.py` writes only into a new or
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
- Before the first read of your file, an agent that sends what it reads to a service needs your permission to send: if you say it must stay, or you do not know whether it may leave the machine, it stops and does not read the file. An agent that runs wholly on your computer goes on with your permission to analyze the file. An agent that cannot tell which it is asks once.
- Confidential or export-controlled data: do not use a cloud agent. Use a local model, or write the spec by hand and
  use only the comparison tools.

Check your provider's data-retention and training settings before you start.

## Limits

A passing plugin checker shows that the plugin follows the interface rules, not that its values are right. Compare
the values with an export from the original tool ([user guide](user-guide.md#read-the-result)).
