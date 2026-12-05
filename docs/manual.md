# Working without Claude Code

The [README](../README.md) is the normal way in: install the AgentEDA plugin and ask in plain words. This page is the
reference behind it: what the agent runs for you, how stamps work, and how to do it all by hand from a terminal.

## Who checks what

A machine re-checks everything it can, every time. A person is needed for two things:

1. **Numbers taken from a datasheet** (a table, a graph, a formula). Someone compares each one to the page.
2. **Formulas.** Each calculation behind a reported result is one named function with a short write-up. Someone reads
   it once and confirms it's right. That sign-off then applies everywhere the formula is used.

The sign-offs are called **stamps**. Only people stamp, never an agent, and stamps go in their own small pull request
so they're easy to review.

```mermaid
flowchart TD
  CHG["You change the circuit or analysis"] --> V["Run verify<br/>builds, regenerates, cross-checks"]
  V --> PRE["Run preflight<br/>the same checks CI will run"]
  PRE --> PR["Open a pull request"]
  PR --> CI["CI repeats the checks<br/>and lists anything unchecked"]
  CI --> Q{"Anything still<br/>unchecked by a person?"}
  Q -- "No" --> MERGE["Merge"]
  Q -- "Yes" --> H
  subgraph H["A person reviews, in separate stamp-only PRs"]
    P["Datasheet numbers<br/>(done in the library repo)"]
    E["Formulas<br/>(done here)"]
  end
  H --> BUMP["New library release,<br/>then update the pinned version here"]
  BUMP --> V
```

Every report carries a computed label, for example `DRAFT · fp 3 UNCHECKED · 3 draft parts · 17 unstamped rows`:
DRAFT while a part's footprint is not verified against its datasheet land pattern (or a part is a quick import), CHECKED
when every machine check passes, REVIEWED when every row and formula it uses has a human stamp (AgentEDA-Parts
`docs/spec/labels.md`). Labels are not failures; the verdicts stay PASS or FAIL.

### Reviewing datasheet numbers
In Claude Code, from a working clone of the library on a branch: "show the rows INA229HighSideMonitor reads" shows one
row and its datasheet crop at a time; you reply `ok` or what is wrong, then approve one stamp command
([AgentEDA, example 3](https://github.com/kb1lqc/AgentEDA#3-verify-a-part-parameter-stamp-a-row)). Without Claude Code:

1. See which numbers a block uses that nobody has checked: `python3 tools/review_packet.py <Block> --out-dir <folder>`.
2. In the library repo, run `python3 tools/review.py --block <Block> --blocks-repo <this repo>`. It opens a page with each
   number beside its datasheet image and a tick box.
3. Tick only what matches the page. Stamps reach this repo with the next library release and version bump.

### Reviewing formulas
1. **Run it.** In your own terminal (Python 3.12, `gh` logged in): `python3 tools/equations.py review <Block>`. It opens a
   page on your machine with one card per formula. (`python3 tools/equations.py page --out-dir <folder> <Block>` writes
   the same page as a file, for CI artifacts.)
2. **Read a card, top to bottom, without the math.** What it calculates and why; a real case with every input, its unit
   and where it came from; the steps with the numbers substituted, ending in the result; an error budget; a sanity test
   you can do by hand. The math, symbols and code are folded under "Details". Every number was produced by running the
   function.
3. **What to compare.** Units and sign; the one or two cited numbers that drive the result; the sanity test. Choices such
   as "we picked this resistor" are listed separately, with the reason, and need no tick.
4. **Three outcomes.** Tick it (it matches); leave it unticked (wrong or unclear); or it shows FIX FIRST (a machine check
   failed: no tick box).
5. **Stamp.** Press **Stamp N equations and open PR**. It creates a `review/<block>-eq-<you>-<date>` branch from
   `origin/main`, stamps, runs verify, commits only the stamped files and opens the PR. Editing a formula afterwards
   cancels its stamp, which is on purpose.

The list of every formula is [`docs/EQUATIONS.md`](EQUATIONS.md); the rules are in
[`docs/spec/equations.md`](spec/equations.md).

## Getting set up

You need `pcb` 0.4.x ([install](https://docs.pcb.new)), Python 3.12 with matplotlib, and KiCad 10 for schematics.

```sh
git clone https://github.com/kb1lqc/AgentEDA-Blocks.git
# The component library goes in a folder next to this repo, at the version pinned in analysis/_zl.py (PARTS_VERSION):
git clone --branch "$(sed -n 's/^PARTS_VERSION = "\(.*\)"/\1/p' AgentEDA-Blocks/analysis/_zl.py)" \
  https://github.com/kb1lqc/AgentEDA-Parts.git AgentEDA-Parts
git -C AgentEDA-Blocks config core.hooksPath tools/git      # checks run automatically on commit
```

Python 3.12 comes from [`uv`](https://docs.astral.sh/uv/), which downloads it if your machine lacks it (no system
Python change). Install `uv` once (`brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh | sh`), then:

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv matplotlib
source .venv/bin/activate
python3 --version        # must say 3.12
```

No `uv`? `python3.12 -m venv .venv && .venv/bin/pip install matplotlib` works if 3.12 is already installed.

With Claude Code, add the plugin once (see [AgentEDA](https://github.com/kb1lqc/AgentEDA#get-started)); this repo's
`.claude/settings.json` already declares it.

Activate the venv in every terminal you use for these tools (`source .venv/bin/activate`), and check `python3 --version`
says 3.12. Two errors you may meet:
- `every state shows UNKNOWN` or `running Python 3.14`: you're not on 3.12.
- `library ... has no lib/equations.py`: your library checkout isn't at the `PARTS_VERSION` tag. Re-clone it, or set
  `AGENTEDA_PARTS` to a clean checkout of that tag, and run `python3 tools/check_env.py`.

Why Python 3.12: the stamps depend on how Python reads the code, and that differs between versions. On any other
version the stamps show UNKNOWN and stamping is refused. Keep the library outside this repo (`pcb` refuses nested
projects); set `AGENTEDA_PARTS` if yours lives elsewhere.

## Everyday commands

Run these from the repo root.

| I want to... | Run |
|---|---|
| Build a block's test board | `pcb build -Dwarnings benches/<Block>/bench.zen` |
| Regenerate a report | `python3 blocks/<Block>/analysis.py` |
| Check everything after a change | `python3 tools/verify.py` |
| Check the schematic too | `python3 tools/verify.py --schematic benches/<Block>` |
| Run CI's checks before I push | `python3 tools/preflight.py` |
| Start the formulas for a new block | `python3 tools/equations.py new-block <Block>` |
| Update schematic notes, PDFs, sync | `tools/schematic/update_notes.py`, `export_pdf.sh`, `check_sync.sh` (wants `IN SYNC`) |
| Move to a new library release | `python3 tools/bump_library.py <tag>` |

Two habits keep this repo trustworthy. Change the circuit only in the `.zen`; KiCad edits are for presentation. And never
hand-edit a generated report: rerun the analysis, and `verify` will tell you if one is stale.

## Using a block on your board

```sh
pcb add github.com/kb1lqc/AgentEDA-Blocks/blocks/INA229HighSideMonitor@<version>
```

```zen
INA229HighSideMonitor = Module("github.com/kb1lqc/AgentEDA-Blocks/blocks/INA229HighSideMonitor/INA229HighSideMonitor.zen")
```

Then rerun the analysis with your own values, from a checkout at the same version:
`python3 blocks/<Block>/analysis.py --params <your.json> --out <your docs folder> --instance <NAME>`.
To copy the reference schematic onto your board, use `tools/schematic/stamp_block.py` (`docs/spec/blocks.md`,
"Schematic reuse"). No tool yet runs every instance at once or adds up results that span blocks: until it exists, a
bench number reused at a different operating point is an open item.
A board in `boards/` gets a computed label (`boards/<B>/docs/label.md`, `docs/spec/blocks.md` "Board label"):
DRAFT until its blocks, parts and board analysis allow more. A worked board made of blocks is
[`boards/FourStringSwitchMonitor`](../boards/FourStringSwitchMonitor); see
[AgentEDA, example 5](https://github.com/kb1lqc/AgentEDA#5-a-larger-circuit-made-of-blocks-a-board).
