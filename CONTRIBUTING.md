# Contributing to AgentEDA-Blocks

Everything happens in Claude Code with the AgentEDA plugin ([README](README.md#start)). A block is one reusable piece
of circuit, such as a current monitor, with its ports, settings, worst-case analysis, a bench board that uses it, and a
reference schematic. Boards import a block by its URL.

## Submit a circuit block

1. **Brief.** Say "new block <Name>: <your brief>". What a brief needs, with the TPS48000 brief as the model:
   [AgentEDA, example 4](https://github.com/kb1lqc/AgentEDA#4-create-a-reusable-block-the-ina229-path).
2. **Spec.** The agent writes `spec.md` and stops. Read it, correct it, then say "build it". A part not in the library
   is added in AgentEDA-Parts first.
3. **Decisions.** Anything your brief did not settle (topology, a trade-off, a margin below target, a part you did not
   name) comes back as one decision card. Answer it.
4. **Sheet.** "Show me the sheet." Give all your comments in one message; a remark for every block goes in the style
   notes with "add that to the style notes".
5. **PR.** "Get it ready to push." The PR names every UNVERIFIED net, waiver and open item, and the agent reads CI.
   You merge.

## Who checks what

A machine re-checks everything it can, every time. A person checks two things, each in its own stamp-only PR:

- **Datasheet numbers**, in AgentEDA-Parts-dev: "show the rows INA229HighSideMonitor reads", reply `ok` per row, then
  "stamp the ok rows". They reach this repo with the next library release and "bump Parts to <version>".
- **Formulas**, here: "review the INA229HighSideMonitor formulas", reply `ok` per card, then "stamp the ok formulas".

A stamp is written only by the one command you approve at the permission prompt; agents never stamp. Every report
carries a computed label: DRAFT, CHECKED (machine checks pass) or REVIEWED (every row and formula it uses is stamped).
Treat a result below REVIEWED as provisional.

## Release

`/agenteda:release blocks` shows which block tags the release would create, then releases after you approve it.

What the agent and CI run underneath: [docs/reference.md](docs/reference.md).
