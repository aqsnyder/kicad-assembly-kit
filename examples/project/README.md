# Example project

A small project laid out as one of your own would be, with the files the tools wrote committed beside it.

| Path | What it is |
|---|---|
| `hw/demo/` | The board folder: `demo.kicad_pro`, `demo.kicad_sch`, `demo.kicad_pcb` |
| `hw/demo/assembly.json` | Settings of the drawings: the "Sensor" option, notes, remarks |
| `hw/demo/assembly/` | Written by `kicad-assembly hw/demo`: two drawings, the pick list, the page |
| `order/build.json`, `catalog.json`, `supplies.json` | Inputs of the order sheet |
| `order/parts.csv`, `upload.csv`, `supplies.csv` | Written by `kicad-order-sheet` |

Run the tools from this folder:

```bash
kicad-assembly hw/demo
kicad-order-sheet
```

The board is a 3.3 V regulator (U1) with a power LED (D1, the polarized part), a three-pin header (J1,
through-hole), a bypass resistor that is not fitted (R2), a test point, a fiducial and two mounting holes on the
top. One capacitor (C2) and the "Sensor" option (U2 with C3) are on the bottom. Four boards are built, one of them
with the option.

It is an example for the tools, not a design to build:

- The files are in KiCad 9's format, which KiCad 9, 10 and 11 open.
- The part numbers, their maker, the distributor, the prices and the stock are made up.
- The board is placed and not routed.
- The symbols and footprints live in the schematic and the board file; there is no library. KiCad opens the project,
  and its ERC and DRC warn that the library `demo` is not set up.
