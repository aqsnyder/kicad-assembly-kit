# Demo board, Rev A: pick list

Written by `kicad-assembly` from the board, the schematic and `assembly.json`. Do not edit it: change those and run the tool again. The drawings are `demo_top.svg` and `demo_bottom.svg`. `demo_assembly.html` shows them beside this list.

- A plain board takes 6 parts. An option board takes 8: it has every option.
- Sensor option, drawn with slanted lines in the body: C3, U2. Leave these off a plain board.
- 1 place stays empty on every board (DNP).
- Four boards are built: three plain and one with the sensor option.
- Reflow the top side first. C2 and the sensor parts on the bottom are soldered by hand afterwards.
- The part numbers and their maker are made up: this board is an example for the tools, not a design to build.

## Order of the rows

The rows are sorted for kitting and for finding a part. The top side comes first, then the bottom. On each side the surface-mount parts run from the smallest body to the largest, and the through-hole parts come last. Rows of one body size are in reference order. Place the parts in the order of the rows, and J1 last.

## Parts

| Row | Part number | Value | Package | Side | References | Plain board | Option board | Note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | EX-C0603-1U0 | 1uF | 0603 | Top, Bottom | C1, C2 | 2 | 2 | X7R, 16 V. |
| 2 | EX-LED-G06 | GREEN | 0603 | Top | D1 | 1 | 1 | The cathode goes on the black pad marked K: the east pad, away from R1. |
| 3 | EX-R0603-1K0 | 1k | 0603 | Top | R1 | 1 | 1 |  |
| 4 | EX1133-33 | EX1133 | SOT-23-5 | Top | U1 | 1 | 1 | Top: a dot in the corner beside pin 1. Put the dot at the black pad. |
| 5 | EX-HDR-103 | PWR | PinHeader_1x03_P2.54mm | Top | J1 | 1 | 1 | Through-hole: solder it from the bottom after reflow. Pin 1 is the square pad. |
| 6 | EX-C0603-100N | 100nF | 0603 | Bottom | Sensor option: C3 | 0 | 1 |  |
| 7 | EX70-A | EX70 | SOT-23 | Bottom | Sensor option: U2 | 0 | 1 | Pin 1 is on the side with two pads. Put it at the black pad. |

**Not fitted (DNP): these places stay empty**

| References | Value | Part number | Package | Side | Note |
| --- | --- | --- | --- | --- | --- |
| R2 | 0R | EX-R0603-0R0 | 0603 | Top | 0 Ω. It bypasses U1: fit it only with U1 removed. |

No part goes on: 1 test point, 2 mounting holes, 1 fiducial.
