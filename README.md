# AgentEDA-Blocks

[![verify](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml/badge.svg)](https://github.com/kb1lqc/AgentEDA-Blocks/actions/workflows/verify.yml) [![INA229HighSideMonitor](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/INA229HighSideMonitor/*&label=INA229HighSideMonitor)](https://github.com/kb1lqc/AgentEDA-Blocks/tags) [![TPS48000HighSideSwitch](https://img.shields.io/github/v/tag/kb1lqc/AgentEDA-Blocks?filter=blocks/TPS48000HighSideSwitch/*&label=TPS48000HighSideSwitch)](https://github.com/kb1lqc/AgentEDA-Blocks/tags)

Small, proven pieces of circuit that you drop onto a board instead of redesigning each time. Each block comes with a
worst-case analysis, a test board and a reference schematic. Agents do the work; **a person checks what a machine
can't**, and nothing is called checked until a person has looked.

## Start

Everything happens inside Claude Code. In a Claude Code session:

```
/plugin marketplace add kb1lqc/AgentEDA
/plugin install agenteda@agenteda
```

Then, in Claude Code opened in an empty folder, say **"set me up"**. The agent clones this repo and the library,
installs the tools they need, and asks before anything that needs your password.

To update later:

```
/plugin marketplace update agenteda
```

## Then just ask

| Say | |
|---|---|
| "Where does this repo stand?" | Each block's label and what is left |
| "Show me the INA229 bench." | Opens the schematic |
| "What must I check before TPS48000HighSideSwitch is reviewed?" | The list, one item at a time |
| "I changed the divider; rerun and check." | Reruns the analysis and every check |
| "Get it ready to push." | Runs what CI will run, then opens the pull request |
| "Review the INA229 formulas." | One formula card at a time; reply `ok`, then "stamp the ok formulas" |
| `/agenteda:release blocks` | The release plan, then the release after you approve it |
| "Put an INA229 monitor on my board." | Adds the block and reruns its analysis with your values |
| "New block: \<your brief\>." | Writes the spec for you to approve, then builds and draws it |

A clear schematic starts with a clear brief: range, limits, load and fault behaviour, what to leave out, and the sheet's
layout. See [what to put in it](https://github.com/kb1lqc/AgentEDA#4-create-a-reusable-block-the-ina229-path), with
the TPS48000 brief as the model. New parts: drop the datasheet PDF into the prompt, or paste its URL, and say "add this
part".

The agent asks you only for real decisions (scope, topology, parts, a margin below target) and for checks only a
person may do. It never stamps, merges or releases.

## The blocks

| Block | What it does | Designed for |
|---|---|---|
| [`INA229HighSideMonitor`](blocks/INA229HighSideMonitor/) | Measures current, voltage, power and energy on a supply line, over SPI | 12-40 V, 6 A. [Analysis](benches/INA229HighSideMonitor/docs/design-analysis.md), [schematic PDF](benches/INA229HighSideMonitor/docs/INA229HighSideMonitor_bench.pdf) |
| [`TPS48000HighSideSwitch`](blocks/TPS48000HighSideSwitch/) | Switches a supply line on and off. Starts up gently, and shuts off and stays off if there's a short | 12-40 V, 6 A. [Analysis](benches/TPS48000HighSideSwitch/docs/design-analysis.md), [schematic PDF](benches/TPS48000HighSideSwitch/docs/TPS48000HighSideSwitch_bench.pdf) |

A board built from blocks: [`boards/FourStringSwitchMonitor`](boards/FourStringSwitchMonitor).

## More

- Worked examples: [AgentEDA, "Examples"](https://github.com/kb1lqc/AgentEDA#examples-all-in-claude-code).
- Submitting a block, and who checks what: [CONTRIBUTING.md](CONTRIBUTING.md).
- What the agent and CI run underneath: [docs/reference.md](docs/reference.md).
- Parts come from [AgentEDA-Parts](https://github.com/kb1lqc/AgentEDA-Parts); circuits are written in
  [Zener](https://docs.pcb.new).
