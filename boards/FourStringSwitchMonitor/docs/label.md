# FourStringSwitchMonitor: label

- Label: **DRAFT · 2 blocks without a label at their pinned tag · 11 non-library parts · no board analysis** (computed by `tools/board_label.py`; AgentEDA-Parts `docs/spec/labels.md`, "Composite").

Computed, never typed. A board is never higher than its lowest block, and it stays DRAFT while it has parts that are not library parts or no board analysis. Regenerate with `python3 tools/board_label.py`; `tools/verify.py` fails a stale file.

| Block | Pinned tag | Label at the pinned tag | Label on main |
|---|---|---|---|
| INA229HighSideMonitor | blocks/INA229HighSideMonitor/v0.3.0 | none (release predates labels) | DRAFT · fp 3 UNCHECKED · 3 draft parts · 8 unstamped rows · 6 unstamped formulas |
| TPS48000HighSideSwitch | blocks/TPS48000HighSideSwitch/v0.3.0 | none (release predates labels) | DRAFT · fp 6 UNCHECKED · 6 draft parts · 96 unstamped rows · 26 unstamped formulas |

Non-library parts:
- J_GND1, J_GND2, J_GND3, J_GND4, J_GND_IN, J_HOST, J_OUT1, J_OUT2, J_OUT3, J_OUT4, J_VIN (@stdlib/generics/PinHeader.zen)

Board analysis: none
