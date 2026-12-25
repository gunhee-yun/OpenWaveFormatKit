# Installing the skills

The three folders under `skills/` follow the open [Agent Skills](https://agentskills.io/specification) format.
Copy them into the folder your agent reads skills from, then restart the agent.

## Claude Code

Documentation: <https://code.claude.com/docs/en/skills>. Run these in the folder you work in:

```
mkdir -p .claude/skills
cp -r path/to/owfk/skills/* .claude/skills/
```

Windows PowerShell:

```
New-Item -ItemType Directory -Force .claude\skills | Out-Null
Copy-Item -Recurse path\to\owfk\skills\* .claude\skills\
```

To use the skills in all your projects, copy them to `~/.claude/skills/` instead. Start a new Claude Code session.

## Codex

Documentation: <https://learn.chatgpt.com/docs/build-skills>. Run these in the folder you work in:

```
mkdir -p .agents/skills
cp -r path/to/owfk/skills/* .agents/skills/
```

Windows PowerShell:

```
New-Item -ItemType Directory -Force .agents\skills | Out-Null
Copy-Item -Recurse path\to\owfk\skills\* .agents\skills\
```

Personal skills for Codex go to `$CODEX_HOME/skills` (default `~/.codex/skills`). Restart Codex.

## Run the tools

The scripts are inside the skill folders you copied, so from your project they are at
`<skills folder>/<skill>/scripts/...`. The skills folder is `.claude/skills` (Claude Code, project),
`.agents/skills` (Codex, project), `~/.claude/skills` (Claude Code, personal) or `$CODEX_HOME/skills` (Codex, personal;
`~/.codex/skills` by default). In the kit folder itself it is `skills`.

Set it once per terminal window. The two project lines are relative to the folder you set them in, so run every command below from
that same folder (after a `cd` use the personal lines, or an absolute path). Linux or macOS shell (pick one line):

```
SKILLS=.claude/skills
SKILLS=.agents/skills
SKILLS=~/.claude/skills
SKILLS="${CODEX_HOME:-$HOME/.codex}/skills"
```

Windows PowerShell (pick one line):

```
$SKILLS = ".claude\skills"
$SKILLS = ".agents\skills"
$SKILLS = "$HOME\.claude\skills"
$SKILLS = if ($env:CODEX_HOME) { "$env:CODEX_HOME\skills" } else { "$HOME\.codex\skills" }
```

A first run that needs no data of yours (it builds the example reader that comes with the skill and installs it into a
new test folder; it needs your C compiler):

```
python "$SKILLS/owv-native-reader/scripts/build.py" "$SKILLS/owv-native-reader/assets/reader_template.c" --id demo --ext .demo --out demo-build
python "$SKILLS/owv-native-reader/scripts/install_isolated.py" demo-build --id demo --target demo-test
```

It prints `verified: the library loaded is ...` with its SHA-256 (and which comparisons were made: build folder, manifest) near the start, then how to start OWV
against the scratch folder; the last line only says how to remove the scratch folder again. `NOT VERIFIED` (exit 1) means the
install was removed again.
The other tools work the same way, for example
`python "$SKILLS/waveform-reader-builder/scripts/compare.py" run1.csv actual.jsonl`. The full self-check
(`tests/check_setup.py`, with its sample format) lives in the kit folder, not in the skills: run it there.

## Check that the agent sees them

Ask your agent which skills it has. You should see `waveform-format-analysis`, `waveform-reader-builder` and
`owv-native-reader`. If one is missing, check that its folder contains `SKILL.md` and restart the agent.

## Try it on the sample format

Copy only `examples/synth/sample/basic.owsy` to an empty folder and ask your agent:

> Use the waveform-format-analysis skill on basic.owsy. It is an invented toy format and I may analyze it. Write
> `spec.md` and give evidence for each claim.

Compare `spec.md` with `examples/synth/FORMAT.md`. The skills' troubleshooting files use this sample as their example,
so this shows that the skill is found and followed, not that it can analyze an unknown format.

## Other agents

An agent without Agent Skills can still use the folders as documents: tell it to read `SKILL.md` and follow it.

## Keep the scripts safe

Read `scripts/` before the first run, keep your agent's permission prompts on, and do not give an agent access to
folders with data you cannot share. More in [safety.md](safety.md).
