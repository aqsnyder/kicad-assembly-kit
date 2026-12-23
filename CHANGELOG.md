# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `assembly.json`: `page` sets a drawing's page to A3 or A2 instead of A4, for a board so dense that its labels fit an A4
  page at no scale.

### Fixed

- `kicad-assembly`: a part that stands out past the board's edge, such as a USB-C socket, stopped the run with "lies in
  none of the views". The drawing's page now takes in every part as well as the outline.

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
