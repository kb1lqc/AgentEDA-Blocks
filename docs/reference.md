# Reference: what the agent runs

You work in Claude Code ([README](../README.md), [CONTRIBUTING](../CONTRIBUTING.md)). This page is what the agent and
CI run underneath, for anyone who wants to look: the tools, the stamps, and the same steps by hand.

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
([AgentEDA, example 3](https://github.com/kb1lqc/AgentEDA/blob/main/docs/examples.md#3-verify-a-part-parameter-stamp-a-row)). Without Claude Code:

1. See which numbers a block uses that nobody has checked: `python3 tools/review_packet.py <Block> --out-dir <folder>`.
2. In the library repo, run `python3 tools/review.py --block <Block> --blocks-repo <this repo>`. It opens a page with each
   number beside its datasheet image and a tick box.
3. Tick only what matches the page. Stamps reach this repo with the next library release and version bump.

### Reviewing formulas
In Claude Code: "review the INA229HighSideMonitor formulas" shows one card per turn (from
`tools/equations.py page --out-dir <folder> <Block>`). You reply `ok` or what is wrong. "Stamp the ok formulas" then runs
one plain `tools/equations.py stamp --approved-in-claude-code <id>...` on a fresh `review/<block>-eq-<you>-<date>`
branch, which you approve at the permission prompt. The stamp line is marked as made through Claude Code, and CI
(`tools/check_stamps.py`) fails the PR if a new stamp names anyone but its author. The browser page by hand:

1. **Run it.** In your own terminal (Python 3.12, `gh` logged in), the `review <Block>` subcommand of
   `tools/equations.py`. It opens a page on your machine with one card per formula.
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

With Claude Code, add the plugin once (see [AgentEDA](https://github.com/kb1lqc/AgentEDA#quick-start)); this repo's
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
[AgentEDA, example 5](https://github.com/kb1lqc/AgentEDA/blob/main/docs/examples.md#5-a-larger-circuit-made-of-blocks-a-board).

## Submitting a block by hand

Work on a branch. Do not push to `main`.

1. **Write the spec first.** Copy the structure in `docs/spec/blocks.md`. Cover purpose, operating conditions, ports,
   settings with valid ranges, the part list with the reason for each part, and the limits the block must meet.
   Put design values in the `.zen` configs and analysis-only inputs in `params.json`, each with a reason. Do not
   guess a number.
2. **Check the parts exist in the library.** Every part must come from the library. Never type a datasheet
   number here. If a part is missing, add it to AgentEDA-Parts first, with its own review, and then bump the
   library version here.
3. **Write the block folder** `blocks/<Block>/`:
   - `<Block>.zen`: the module (ports, settings)
   - `reference.zen`: the reference instance values
   - `pcb.toml`: its library dependencies. Add them with `pcb add`, never by hand.
   - `analysis.py`: the worst-case analysis
   - `topology.toml`: what the analysis assumes about the circuit, and where its design values come from. Start it
     with `python3 tools/bind.py --init <Block>` once the bench builds (`docs/spec/blocks.md` "Binding")
   - `spec.md`: the spec from step 1
   Ports and naming: the standard table in `docs/spec/blocks.md`.
4. **Write the bench board** `benches/<Block>/`: `bench.zen`, `params.json` (analysis-only inputs, each with a basis);
   `bind.zen` is generated by `tools/bind.py --init`.
5. **Build the bench.**

   ```sh
   pcb build -Dwarnings benches/<Block>/bench.zen
   ```

   Expected: no errors and no warnings.
6. **Write the equations first.** `python3 tools/equations.py new-block <Block>`, then every reported calculation is a
   registered equation (function plus record) that `analysis.py` calls; see `docs/briefs/equations-block.md`.
   Never write a `verified` value: stamps are a person's, in a separate review PR.
7. **Run the analysis.** This regenerates the bench report in `benches/<Block>/docs/`.

   ```sh
   python3 blocks/<Block>/analysis.py
   ```

   Every requirement in the report needs a margin. A margin is the room left between the worst case and the limit.
8. **Update the schematic notes and PDF** (the bench reference sheet: the arranged KiCad schematic of the bench board,
   kept in sync with the `.zen`). Run each command on its own:

   ```sh
   python3 tools/schematic/update_notes.py benches/<Block>
   python3 tools/schematic/update_notes.py benches/<Block>   # second run must change nothing
   tools/schematic/export_pdf.sh benches/<Block>
   tools/schematic/check_sync.sh
   ```

   `export_pdf.sh` looks for `kicad-cli` at `/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli` (macOS). On another
   system, set `KICAD_CLI=<path to kicad-cli>` first.

   Expected from `check_sync.sh`: a line `RESULT: IN SYNC - ...`. If it does not print that, the schematic and the `.zen`
   differ. Fix the `.zen` file, or regenerate the schematic, and run the check again.
   Commit only when `check_sync.sh` prints `IN SYNC`. The pre-commit hook enforces this. Never skip it with `--no-verify`.
9. **Run the full check.**

   ```sh
   python3 tools/verify.py [<bench>]
   ```

   Expected: one line that starts with `PASS`. If it fails, it prints the first 5 problems and a log path.
   For the schematic gates (the checks that the schematic builds, its netlist matches and it is in sync), run
   `python3 tools/verify.py --schematic benches/<Block>`.
10. **Open a pull request.** Run `python3 tools/preflight.py` first. CI runs the same checks (see below). Name every item marked `UNVERIFIED` and every waiver
   (an accepted exception, with its reason) in the PR text.

Releases (version tags and `pcb publish`) are done by the maintainer. See `docs/spec/blocks.md`, "Versioning". Ask the
maintainer before you tag anything.

## What CI tells you about part data

CI runs `tools/verify.py` and the schematic gates for each bench. It also runs a **human review packet** step.

- The packet lists every library row that the analysis reads, and that has no current human check.
- The packet is a warning only. It never fails CI.
- The packet is uploaded as the CI artifact `human-review-packet`. There is one HTML page per block, plus a summary.
- A report's **label** (the `- Label:` line and the "Label" section) says how far its inputs are checked: DRAFT (a draft
  part: footprint not verified, quick import, library check errors; or a text-derived row), CHECKED (unstamped rows or
  formulas remain), REVIEWED (every row and formula used carries a current human stamp). Treat a result below REVIEWED as
  provisional. "No current human stamp" means: never checked, or a check that no longer matches the row or the PDF.

How to get rows verified: the rows are checked in the library repo. Read the library guide, section "Verify
parameters (the human check)":
https://github.com/kb1lqc/AgentEDA-Parts/blob/main/docs/reference.md#verify-parameters-the-human-check

Rows are checked and stamped only by a person, in the library repo. Agents never stamp. Equations are reviewed here, in
your own terminal: `python3 tools/equations.py review <Block>` ("Reviewing formulas" above).

The quick way: in your library working copy, run `python3 tools/review.py --block <Block>` (for example
`--block INA229HighSideMonitor`; add `--blocks-repo <path to this repo>` if it is not next to the library). It reads
`benches/<Block>/docs/design-analysis/library-inputs.json` (the rows the block reads, written by its `analysis.py`),
opens one page with the rows still to check, and one button stamps the rows you ticked and opens the library PR.

Verified stamps show up here only after two things happen:

- the library rows are verified and a new library version is released, and
- `PARTS_VERSION` in `analysis/_zl.py` is bumped here, together with the `pcb.toml` dependency versions (`pcb add`).

Until both happen, this repo's reports keep showing the unverified warning.

## Run the packet locally

From the repo root:

```sh
python3 tools/review_packet.py --out-dir <folder for the output>
```

- Add block names to limit it, for example `python3 tools/review_packet.py INA229HighSideMonitor --out-dir <folder>`.
- The library is found with `--library PATH`, or the `AGENTEDA_PARTS` variable, or `../AgentEDA-Parts`.
- Output in the folder: `<Block>.html` (one page per block), `summary.md` and `annotations.txt`.
- The tool does not change the committed bench reports. It works in a temporary folder.
- Exit code 0: every packet was built. Exit code 1: a tool error. Read the message it prints.
