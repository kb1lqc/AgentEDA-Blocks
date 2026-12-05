# AgentEDA-Blocks

[![verify](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml/badge.svg)](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml) [![INA229HighSideMonitor](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/INA229HighSideMonitor/*&label=INA229HighSideMonitor)](https://github.com/kb1lqc/AgentEDA-Blocks/tags) [![TPS48000HighSideSwitch](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/TPS48000HighSideSwitch/*&label=TPS48000HighSideSwitch)](https://github.com/kb1lqc/AgentEDA-Blocks/tags)

Proven circuit blocks you drop onto a board instead of redesigning: each with a worst-case analysis, a test bench and a
reference schematic, run from Claude Code.

## Quick start

Install the AgentEDA plugin and say "set me up" ([quick start](https://github.com/kb1lqc/AgentEDA#quick-start)). Then
open Claude Code in `AgentEDA-Blocks`.

## Usage

| Say | You get |
|---|---|
| "Where does this repo stand?" | Each block's label and what is left |
| "Show me the INA229 bench" | The schematic in your browser |
| "Put an INA229 monitor on my board" | The block, analysed at your operating point |
| "New block: \<your brief\>" | A spec to approve, then the circuit, analysis and schematic ([writing a brief](https://github.com/kb1lqc/AgentEDA/blob/main/docs/examples.md#4-create-a-reusable-block-the-ina229-path)) |
| "I changed the divider; rerun and check" | Updated analysis and checks |
| "Review the INA229 formulas" | One card at a time; reply `ok` |
| "Get it ready to push" | CI's checks, then a pull request |

## Blocks

| Block | What it does | Designed for |
|---|---|---|
| [`INA229HighSideMonitor`](blocks/INA229HighSideMonitor/) | Measures current, voltage, power and energy on a supply line, over SPI | 12-40 V, 6 A. [Analysis](benches/INA229HighSideMonitor/docs/design-analysis.md), [schematic PDF](benches/INA229HighSideMonitor/docs/INA229HighSideMonitor_bench.pdf) |
| [`TPS48000HighSideSwitch`](blocks/TPS48000HighSideSwitch/) | Switches a supply line on and off. Starts up gently, and shuts off and stays off if there's a short | 12-40 V, 6 A. [Analysis](benches/TPS48000HighSideSwitch/docs/design-analysis.md), [schematic PDF](benches/TPS48000HighSideSwitch/docs/TPS48000HighSideSwitch_bench.pdf) |

Example board: [`boards/FourStringSwitchMonitor`](boards/FourStringSwitchMonitor).

## Documentation

- [Contributing](CONTRIBUTING.md): submitting a block, who checks what
- [Reference](docs/reference.md): what runs underneath
