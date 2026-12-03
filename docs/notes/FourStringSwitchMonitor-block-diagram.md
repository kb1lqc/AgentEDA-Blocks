# FourStringSwitchMonitor: block diagram

What the board does: one 28 V input is split into four independent outputs. Each output has a protected on/off switch and a current and voltage monitor, and a host controller drives all of it over one SPI bus plus a few logic lines per string.

Sources: `boards/FourStringSwitchMonitor/*.zen` and the block `spec.md` files. Schematic phase, no layout. Two levels, each readable on its own.

## Level 1: board

![FourStringSwitchMonitor block diagram](../../boards/FourStringSwitchMonitor/docs/block-diagram.svg)

Generated from `boards/FourStringSwitchMonitor/block-diagram.toml` by `python3 tools/diagram/diagram.py <spec> <out.svg>`; never hand-edit the SVG. Thick line is the power path, green labels are the 3.3 V logic signals on each block (down arrow in, up arrow out). The four strings are identical (`SwitchString`).

## Level 2: one string (interim Mermaid; to move to the SVG tool)

```mermaid
flowchart LR
    classDef ext fill:#d9d9d9,stroke:#444,color:#000
    classDef sw fill:#fbe5c8,stroke:#8a5a00,color:#000,stroke-width:1.5px
    classDef mon fill:#dae3f3,stroke:#2f4a8a,color:#000,stroke-width:1.5px
    classDef host fill:#e2f0d9,stroke:#3a6b1f,color:#000,stroke-width:1.5px

    IN["<b>Input</b><br/>VIN"]:::ext

    subgraph SW["Switch: TPS48000HighSideSwitch"]
        direction LR
        FET["<b>Power FET</b><br/>soft-start turn-on"]:::sw
        SH["<b>Shunt</b><br/>4 mΩ"]:::sw
        PROT["<b>Protection</b><br/>UVLO, OV,<br/>short-circuit latch-off"]:::sw
        FET ==> SH
        SH -- "short-circuit sense" --> PROT
        PROT -- "gate drive" --> FET
    end

    subgraph MON["Monitor: INA229HighSideMonitor"]
        direction LR
        RS["<b>Shunt</b><br/>10 mΩ"]:::mon
        ADC["<b>INA229</b><br/>current, bus voltage,<br/>power, energy"]:::mon
        RS -- "Vsense" --> ADC
    end

    OUT["<b>Output</b><br/>VOUTn<br/>up to 6 A"]:::ext
    HOST["<b>Host</b>"]:::host

    IN ==> FET
    SH ==> RS
    RS ==> OUT
    OUT -. "VBUS sense" .-> ADC

    HOST -- "EN" --> PROT
    PROT -- "FAULT_N, PGOOD_N" --> HOST
    HOST <-- "SPI + CS" --> ADC
    ADC -- "ALERT_N" --> HOST

    linkStyle 0,4,5,6 stroke:#000,stroke-width:4px
```

How it reads, left to right:
- The power path is FET, 4 mΩ shunt, 10 mΩ shunt, output.
- The switch block watches its own shunt and latches the FET off on a short.
- The host turns the string on with EN and reads FAULT_N and PGOOD_N. PGOOD_N is a status flag, not a load interlock.
- The monitor block measures the second shunt and the output voltage and reports over SPI. ALERT_N is its interrupt to the host.

## Open items (from the `.zen` docstring)
- VIN tolerance is not given; 12 V to 40 V is the block rating.
- Board ambient range is not confirmed.
- All connectors, including the host header, are placeholders with no MPN.
