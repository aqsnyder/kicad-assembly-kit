# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `kicad-part-lookup`: reads price breaks, stock, lifecycle, product page and data sheet of every part number from DigiKey
  into `catalog.json`, for the boards of an order folder or for any parts list (`.csv`, `.xlsx`), and saves the data sheets
  with `--datasheets`. It needs a free DigiKey API key.
- `kicad-order-sheet`: the `Note` column tells a smallest order above what is bought, and a tariff (`min_order` and
  `tariff` in `catalog.json`).
- KiCad 9 and 11 beside KiCad 10. `kicad-assembly` reads the boards and schematics of all three, and draws a board the
  same, byte for byte, whichever of them saved it. New for KiCad 11: a footprint's `transform` with its scale, and
  ellipses. `kicad-order-sheet` runs with the `kicad-cli` of any of them. Tested with 9.0.9, 10.0.9 and 11.0.0 RC1.
- `assembly.json`: `page` sets a drawing's page to A3 or A2 instead of A4, for a board so dense that its labels fit an A4
  page at no scale.

### Changed

- The example project is stored in KiCad 9's format, so that KiCad 9, 10 and 11 all open it.
- The drawings of some boards are out of date for `--check` until they are made again once: those with the pads described
  below, and those of a board still stored as KiCad 9 or an early KiCad 10 saved it. The second kind looks the same, but
  the outline is now written in the same order for every KiCad.

### Fixed

- `kicad-assembly`: a part that stands out past the board's edge, such as a USB-C socket, stopped the run with "lies in
  none of the views". The drawing's page now takes in every part as well as the outline.
- `kicad-assembly`: a board whose outline has gaps too small to see (the ends of its lines miss each other by a few
  thousandths of a millimetre, as after drawing with arcs) stopped the run as a board without an outline. Ends up to
  0.01 mm apart are joined now, as KiCad does.
- `kicad-assembly`: a rectangle with rounded corners (KiCad 10) was drawn with square ones, and a polygon lost the arcs
  between its corners.
- `kicad-assembly`: a pad whose copper lies to one side of its hole was drawn centred on the hole, and the shapes of a
  custom pad (a solder jumper has them) left a white hole where they overlap.
- `kicad-assembly`: a board with teardrops that an early KiCad 9 saved could not be read.
- `kicad-assembly`: a symbol with an empty value stopped the run, because KiCad writes `~` on the board for it.
- `kicad-assembly`: a project with several sheets at the top (KiCad 10 and 11) stopped the run, because only the first
  was read. All of them are read now, and `drawings` can name them.
- `kicad-assembly`: a schematic file that is used for two sheets, or in another project too, gave its parts the wrong
  sheet or references that are not on the board. Now `drawings` can name each of the two sheets.
- `kicad-assembly`: a board with an outline and no footprints ended in "list index out of range". The message now says it.
- `kicad-order-sheet`: `kicad-cli` leaves out a sheet file that it cannot read, such as one that a newer KiCad saved, and
  reports success, and the order lacked its parts. The run now stops when a part of the schematic is not in the netlist,
  and names the part and its sheet file. It also stops when a sheet file is missing.

## [0.1.0] - 2026-11-29

First version.

### Added

- `kicad-assembly`: for each board folder, one A4 assembly drawing a side as SVG (every reference placed inside its
  part or beside it with a leader, detail views for groups of small parts, pin 1 and polarity marks, DNP places,
  option parts, the pins of through-hole parts on the other side), a pick list as Markdown with one row per part
  number, and an HTML page that shows the drawings beside the list and marks a row's parts on a click. For a panel of
  small boards, one drawing per design (`drawings`).
- `assembly.json` settings: `title`, `sides`, `options`, `notes`, `remarks`, `drawings`, `order_note`, `no_part` and
  `written_by`. `--settings FILE` gives settings to every board folder of a run.
- `kicad-order-sheet`: from the schematics (through `kicad-cli`) and an order folder's `build.json`, `catalog.json`
  and `supplies.json`, the files `parts.csv`, `upload.csv`, `supplies.csv` and `order-sheet.xlsx`: need and quantity
  to buy per part number over all the boards, with spares by kind of part, price breaks, stock and lifecycle. Only
  `build.json` is needed; without spares rules the sheet buys what the builds need.
- `--check` on both commands: write nothing, exit 1 when a committed file is stale. `--out DIR` writes somewhere
  else than beside the inputs.
- An example project in `examples/project` with its committed outputs, and tests that compare a run with them byte
  for byte.
