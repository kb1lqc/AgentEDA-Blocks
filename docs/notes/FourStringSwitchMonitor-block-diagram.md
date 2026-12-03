# FourStringSwitchMonitor: block diagram

What the board does: one 28 V input is split into four independent outputs. Each output has a protected on/off switch and a current and voltage monitor, and a host controller drives all of it over one SPI bus plus a few logic lines per string.

Sources: `boards/FourStringSwitchMonitor/*.zen` and the block `spec.md` files. Schematic phase, no layout. Two levels, each readable on its own.

## Level 1: board

![FourStringSwitchMonitor block diagram](../../boards/FourStringSwitchMonitor/docs/block-diagram.svg)

Generated from `boards/FourStringSwitchMonitor/block-diagram.toml` by `python3 tools/diagram/diagram.py <spec> <out.svg>`; never hand-edit the SVG. Thick line is the power path, green labels are the 3.3 V logic signals on each block (down arrow in, up arrow out). The four strings are identical (`SwitchString`).

## Level 2: one string

![SwitchString detail](../../boards/FourStringSwitchMonitor/docs/string-detail.svg)

Generated from `boards/FourStringSwitchMonitor/string-detail.toml` (type `free`) by the same tool. Thick line is the power path, grey lines are signals inside a block, green lines are the 3.3 V logic to the host.

How it reads, left to right:
- The power path is FET, 4 mΩ shunt, 10 mΩ shunt, output.
- The switch block watches its own shunt and latches the FET off on a short.
- The host turns the string on with EN and reads FAULT_N and PGOOD_N. PGOOD_N is a status flag, not a load interlock.
- The monitor block measures the second shunt and the output voltage and reports over SPI. ALERT_N is its interrupt to the host.

## Open items (from the `.zen` docstring)
- VIN tolerance is not given; 12 V to 40 V is the block rating.
- Board ambient range is not confirmed.
- All connectors, including the host header, are placeholders with no MPN.
