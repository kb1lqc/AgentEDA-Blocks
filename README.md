# AgentEDA-Blocks

[![verify](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml/badge.svg)](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml) [![INA229HighSideMonitor](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/INA229HighSideMonitor/*&label=INA229HighSideMonitor)](https://github.com/kb1lqc/AgentEDA-Blocks/tags) [![TPS48000HighSideSwitch](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/TPS48000HighSideSwitch/*&label=TPS48000HighSideSwitch)](https://github.com/kb1lqc/AgentEDA-Blocks/tags)

Reusable circuit blocks in [Zener](https://docs.pcb.new) (`pcb` 0.4.x). A block is a versioned package that boards
import by URL. Each ships a worst-case analysis a board reruns for its own values, a bench board and an arranged
reference schematic. Parts come from the component library ([zener-library](https://github.com/kb1lqc/zener-library),
the `AgentEDA-Parts` repo). One rule decides who checks what: **a person checks what a machine cannot.**

## Blocks

| Block | What | Reference instance |
|---|---|---|
| [`INA229HighSideMonitor`](blocks/INA229HighSideMonitor/) | High-side current, bus voltage, power, energy monitor; Kelvin shunt; SPI | 12-40 V, 6 A ([analysis](benches/INA229HighSideMonitor/docs/design-analysis.md), [PDF](benches/INA229HighSideMonitor/docs/INA229HighSideMonitor_bench.pdf)) |
| [`TPS48000HighSideSwitch`](blocks/TPS48000HighSideSwitch/) | High-side load switch: N-FET, slew-limited turn-on, shunt short-circuit latch-off, PGOOD | 12-40 V, 6 A ([analysis](benches/TPS48000HighSideSwitch/docs/design-analysis.md), [PDF](benches/TPS48000HighSideSwitch/docs/TPS48000HighSideSwitch_bench.pdf)) |

Ports, configs, limits and open items: each block's `spec.md`.

## How it fits together

```mermaid
flowchart LR
  LIB[zener-library<br/>parts: rows + equations<br/>pinned by ZL_VERSION]
  subgraph Block["blocks/&lt;Block&gt;"]
    ZEN[".zen module<br/>circuit = source of truth"]
    EQ["equations.py + .toml<br/>registered equations"]
    AN[analysis.py]
  end
  LIB --> ZEN
  LIB --> AN
  ZEN -- bind.py: netlist values --> AN
  EQ --> AN
  AN --> REP["bench docs/<br/>design-analysis, values.json<br/>generated, never edited"]
  ZEN --> SCH["bench schematic + PDF<br/>presentation only"]
  ZEN -- "pcb add + Module()" --> BOARD[your board]
  AN -- "rerun per instance" --> BOARD
```

## Verify and review

```mermaid
flowchart TD
  CHG[Change .zen / analysis / params] --> V["python3 tools/verify.py<br/>env, build, reports, bind, equations, sync"]
  V -- PASS --> PRE["python3 tools/preflight.py<br/>CI's steps; before push or PR"]
  PRE --> PR[Pull request]
  PR --> CI[CI: same checks + review packet]
  CI --> OK{"Report says<br/>UNVERIFIED INPUTS<br/>or unstamped equations?"}
  OK -- no --> MERGE[Merge]
  OK -- yes --> H
  subgraph H["Human review: separate stamp-only PRs"]
    P["Parts rows<br/>tools/review_packet.py, then<br/>tools/review.py --block in the library"]
    Q["Equations<br/>tools/equations.py page, then stamp"]
  end
  H --> BUMP["Library release + ZL_VERSION bump<br/>(tools/bump_library.py)"]
  BUMP --> V
```

**Parts rows (library data a block reads).** A machine re-proves derived values; a person ticks every value read from a
datasheet table, figure or equation against the page image. List what a block still needs:
`python3 tools/review_packet.py <Block> --out-dir <dir>`, then in the library repo
`python3 tools/review.py --block <Block> --blocks-repo <this repo>`. Stamps land in the library and reach this repo
through a release and a `ZL_VERSION` bump. Until then a report reads `PASS (UNVERIFIED INPUTS)`.

**Equations (each reported calculation).** Every number a report judges comes from a registered equation: a pure function
in `blocks/<Block>/equations.py` (or `equations/<topic>.py`) plus a record in `equations.toml` (LaTeX, symbols, cite).
Review one equation once; the stamp follows it to every use.
1. `python3 tools/equations.py page --out-dir <dir> [<Block>]`: one card per equation with the formula, symbols, source, and
   the function recomputed at the analysis's own arguments.
2. Compare the card with the source it cites and check units and signs. Selections such as chosen resistor values are
   listed as "not equations" with their reason.
3. `python3 tools/equations.py stamp <id>` (your terminal, Python 3.12). A stamp is invalid after any edit to the function
   or record. Library equations are stamped in the library repo.

Agents never stamp. A stamp-only review PR carries nothing else. The index of all equations is
[`docs/EQUATIONS.md`](docs/EQUATIONS.md) (generated); the contract is [`docs/spec/equations.md`](docs/spec/equations.md).

## Setup

```sh
# pcb 0.4.x: https://docs.pcb.new ; Python 3.12 with matplotlib; KiCad 10 for schematics
git clone https://github.com/kb1lqc/AgentEDA-Blocks.git
# library checkout beside this repo, at the tag in ZL_VERSION (analysis/_zl.py):
git clone --branch "$(sed -n 's/^ZL_VERSION = "\(.*\)"/\1/p' AgentEDA-Blocks/analysis/_zl.py)" \
  https://github.com/kb1lqc/zener-library.git zener-library
git -C AgentEDA-Blocks config core.hooksPath tools/git     # commit hook: env and schematic-sync checks
python3.12 -m venv .venv && .venv/bin/pip install matplotlib
```

The library checkout must stay outside this repo (`pcb` rejects a nested `[workspace]`); `ZENER_LIBRARY` overrides the
path. Use Python 3.12: equation hashes and stamps come from `ast.dump`, which differs between minors (other versions
read UNKNOWN and stamping is refused).

## Everyday commands (repo root)

| Do | Command |
|---|---|
| Build a bench | `pcb build -Dwarnings benches/<Block>/bench.zen` |
| Regenerate a report | `python3 blocks/<Block>/analysis.py` |
| Check everything after a change | `python3 tools/verify.py [bench]` (schematic gates: `--schematic <bench>`) |
| Before a push or PR | `python3 tools/preflight.py` |
| Equations: new block, check, index | `python3 tools/equations.py new-block <Block>` / `check` / `index` |
| Schematic notes, PDF, sync | `tools/schematic/update_notes.py`, `export_pdf.sh`, `check_sync.sh` (must print `IN SYNC`) |
| New library release | `python3 tools/bump_library.py <tag> [--commit]` |

Circuit changes go in the `.zen`; KiCad edits are presentation only. Reports (`design-analysis.*`, charts, `values.json`)
are generated and never hand-edited; `tools/check_reports.py` fails a stale one. Analysis design values come from the
`.zen` netlist (`tools/bind.py`); `params.json` holds analysis-only inputs (`docs/spec/blocks.md` "Binding").

## Use a block on a board

```sh
pcb add github.com/kb1lqc/AgentEDA-Blocks/blocks/INA229HighSideMonitor@<version>
```

```zen
INA229HighSideMonitor = Module("github.com/kb1lqc/AgentEDA-Blocks/blocks/INA229HighSideMonitor/INA229HighSideMonitor.zen")
```

Per instance, from a checkout at the same tag:
`python3 blocks/<Block>/analysis.py --params <instance.json> --out <board docs dir> --instance <NAME>`, then stamp the
reference sheet onto the board with `tools/schematic/stamp_block.py`.

## Layout

| Path | What |
|---|---|
| `blocks/<Block>/` | `<Block>.zen`, `reference.zen`, `spec.md`, `analysis.py`, `equations.*`, `topology.toml`, `pcb.toml` |
| `benches/<Block>/` | `bench.zen`, `params.json`, `eda/` (sheets), generated `docs/` |
| `equations/`, `analysis/` | Shared topic equations; shared analysis helpers |
| `tools/`, `docs/` | Checks, generators, hooks; specs (`docs/spec/`) and briefs |

New block, step by step: [CONTRIBUTING.md](CONTRIBUTING.md).
