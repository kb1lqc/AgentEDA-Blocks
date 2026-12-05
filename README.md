# AgentEDA-Blocks

[![verify](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml/badge.svg)](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml) [![INA229HighSideMonitor](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/INA229HighSideMonitor/*&label=INA229HighSideMonitor)](https://github.com/kb1lqc/AgentEDA-Blocks/tags) [![TPS48000HighSideSwitch](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/TPS48000HighSideSwitch/*&label=TPS48000HighSideSwitch)](https://github.com/kb1lqc/AgentEDA-Blocks/tags)

Small, proven pieces of circuit that you drop onto a board instead of redesigning each time.

Each block is a finished mini-design (say, a current monitor) written in [Zener](https://docs.pcb.new). It comes with
a worst-case analysis that shows how the circuit behaves at its limits, a test board, and a reference schematic. The
parts inside come from the component library, [AgentEDA-Parts](https://github.com/kb1lqc/AgentEDA-Parts) (formerly
`zener-library`; this repo was `circuit-blocks`).

The idea behind it: AI agents do the writing and the number-crunching, and **a person checks the things a machine can't**,
such as a value read off a datasheet page or the formula behind a result. Nothing is called checked until a person has
looked.

## Working with Claude Code (recommended)

The default way to work here is the AgentEDA Claude Code plugin. Setup and a 10-minute test drive are in
[AgentEDA](https://github.com/kb1lqc/AgentEDA#get-started). Open this repo in Claude Code (local or claude.ai/code) with
the plugin on, and ask in plain words:

| Ask | The agent runs |
|---|---|
| "Where does this repo stand?" | `agenteda status`: each report's label, live versus the last release |
| "What must a person check before TPS48000HighSideSwitch is REVIEWED?" | `agenteda review list --feeds` |
| "I changed the divider; rerun and check." | the block's `analysis.py`, then `agenteda verify` |
| "Get it ready to push." | `agenteda verify --ci` (CI's steps, `tools/preflight.py`) |
| "Show me the INA229 bench." | `agenteda show INA229HighSideMonitor` |
| "New block: <what it must do and its limits>." | spec first, then the steps in [CONTRIBUTING](CONTRIBUTING.md#submit-a-circuit-block), one decision card at a time |

Worked examples, from first session to a new block and a board built from blocks:
[AgentEDA, "Examples"](https://github.com/kb1lqc/AgentEDA#examples-all-in-claude-code).

The plugin carries the skills (`ee-design`, `reusable-blocks`, `schematic-style`, `zener-language`, ...), refuses the
stamp tools to the agent, and warns on edits to generated reports. The commands below still work without it.

## The blocks

| Block | What it does | Designed for |
|---|---|---|
| [`INA229HighSideMonitor`](blocks/INA229HighSideMonitor/) | Measures current, voltage, power and energy on a supply line, over SPI | 12-40 V, 6 A. [Analysis](benches/INA229HighSideMonitor/docs/design-analysis.md), [schematic PDF](benches/INA229HighSideMonitor/docs/INA229HighSideMonitor_bench.pdf) |
| [`TPS48000HighSideSwitch`](blocks/TPS48000HighSideSwitch/) | Switches a supply line on and off. Starts up gently, and shuts off and stays off if there's a short | 12-40 V, 6 A. [Analysis](benches/TPS48000HighSideSwitch/docs/design-analysis.md), [schematic PDF](benches/TPS48000HighSideSwitch/docs/TPS48000HighSideSwitch_bench.pdf) |

Each block's `spec.md` has its connections, settings, limits and open questions.

## How the pieces fit

```mermaid
flowchart LR
  LIB["Component library<br/>checked part data<br/>and datasheet formulas"]
  subgraph Block["One block"]
    ZEN["The circuit (.zen file)<br/>the source of truth"]
    EQ["Its formulas<br/>(equations.py)"]
    AN["analysis.py<br/>works out the worst case"]
  end
  LIB --> ZEN
  LIB --> AN
  ZEN -- "circuit values" --> AN
  EQ --> AN
  AN --> REP["Analysis report<br/>generated, never hand-edited"]
  ZEN --> SCH["Schematic and PDF<br/>for reading"]
  ZEN -- "pcb add" --> BOARD["Your board"]
  AN -- "rerun with your values" --> BOARD
```

The circuit lives in the `.zen` file. Everything else, including the report and the schematic, is made from it.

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

The list of every formula is [`docs/EQUATIONS.md`](docs/EQUATIONS.md); the rules are in
[`docs/spec/equations.md`](docs/spec/equations.md).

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
[`boards/FourStringSwitchMonitor`](boards/FourStringSwitchMonitor); see
[AgentEDA, example 5](https://github.com/kb1lqc/AgentEDA#5-a-larger-circuit-made-of-blocks-a-board).

## What's where

| Path | What |
|---|---|
| `blocks/<Block>/` | The block: circuit, spec, analysis, formulas |
| `benches/<Block>/` | Its test board, schematic sheets and generated reports |
| `equations/`, `analysis/` | Formulas and helpers shared between blocks |
| `tools/`, `docs/` | Checks and generators; specs and agent briefs |

Adding a new block, step by step: [CONTRIBUTING.md](CONTRIBUTING.md).
