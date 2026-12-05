# Contributing

All in Claude Code ([quick start](https://github.com/kb1lqc/AgentEDA#quick-start)).

## Submit a block

1. **Brief.** "New block <Name>: <your brief>". What a brief needs:
   [example 4](https://github.com/kb1lqc/AgentEDA/blob/main/docs/examples.md#4-create-a-reusable-block-the-ina229-path).
2. **Spec.** Read the spec the agent writes, correct it, then say "build it".
3. **Decisions.** Answer the decision cards for anything your brief left open.
4. **Sheet.** "Show me the sheet", then give all your comments in one message.
5. **PR.** "Get it ready to push". You merge.

## Check the results

- **Formulas:** "review the <Block> formulas", reply `ok` per card, then "stamp the ok formulas".
- **Datasheet numbers:** in AgentEDA-Parts-dev, "show the rows <Block> reads", then "stamp the ok rows".

Each report's label (DRAFT, CHECKED, REVIEWED) says how much of it a person has checked.

## Release

`/agenteda:release blocks`.

Underneath: [docs/reference.md](docs/reference.md).
