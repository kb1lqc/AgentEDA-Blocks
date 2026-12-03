---
name: block-diagram
description: Make a block diagram of a board or block as SVG from a TOML spec (tools/diagram/diagram.py) with a docs/notes/<Name>-block-diagram.md page. Use when asked for a block diagram, overview figure or "what does this board do" picture of a design in this repo.
---
Tool: `python3 tools/diagram/diagram.py boards/<Board>/block-diagram.toml boards/<Board>/docs/block-diagram.svg` (stdlib only). Write the spec (copy `boards/FourStringSwitchMonitor/block-diagram.toml`), generate, rasterize to check (macOS: `qlmanage -t -s 1400 -o <scratch> <svg>`, crop with a viewBox for wide figures), and read the PNG before pushing. Mermaid auto-layout cannot make the fixed-grid Fox-1 look, so use it only for a quick internal-loop sketch. Two spec types: `channels` (level 1, identical rows) and `free` (level 2, nodes at x,y plus wires; copy `boards/FourStringSwitchMonitor/string-detail.toml`). Extend the script, do not hand-edit the SVG.

Style target: the AMSAT Fox-1 MPPT figures. High level, but enough detail to be useful. Read the `.zen` files and the block `spec.md` and `reference.zen` first; every value on a diagram comes from them.

## Structure: levels, each readable alone
1. **Board (level 1).** Repeated channels as one box each (Switch + Monitor), the input, the outputs, the host. Per-channel control lines collapse into one junction and one host box. No pin lists, no part numbers.
2. **One channel (level 2).** Functional blocks in signal-flow order, like Fox-1 Figure 7: the power path as a thick line, the feedback or protection loop as thin labeled lines, the host signals at the edge.
3. **Optional level 3.** One function in isolation (like the RTD driver figure) only when the user asks.

Open the file with one paragraph on what the design does (its point), not what it contains.

## Rules
- Five to seven boxes per diagram. If it is busier, push detail down a level or drop it.
- Colour means one thing: grey external (connectors, input, outputs), light blue function block, light orange the protective switch, light green host and logic. Power path thick black (`linkStyle`, check the edge indices: edges count in textual order, subgraph edges included), logic dotted.
- Label lines with signal names the host or reader knows (EN, FAULT_N, SPI), not net lists. V3V3 and GND go to every block and are not drawn.
- Values only from the `.zen`, `spec.md` or `reference.zen` (config values, not analysis results). No arithmetic. A value you cannot cite is left off.
- Say below the diagram how to read it (power path, protection loop, who talks to the host) in a few bullets, then the open items from the `.zen` docstring.
- Signal directions inferred from pin names are not facts: confirm them against the block port tables or leave the arrows undirected.
- Look at the rendered image before claiming it is done; say so if you could not render it.

Reference: `docs/notes/FourStringSwitchMonitor-block-diagram.md`.
