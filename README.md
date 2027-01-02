# kicad-assembly-kit

**Assembly drawings, a pick list and a component order sheet for KiCad 9, 10 and 11 boards that are built by hand.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.9 | 3.10 | 3.11 | 3.12 | 3.13 | 3.14](https://img.shields.io/badge/python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg)](pyproject.toml)
[![KiCad 9 | 10 | 11](https://img.shields.io/badge/KiCad-9%20%7C%2010%20%7C%2011-blue.svg)](#requirements)
[![tests](https://github.com/aqsnyder/kicad-assembly-kit/actions/workflows/tests.yml/badge.svg)](https://github.com/aqsnyder/kicad-assembly-kit/actions/workflows/tests.yml)

`kicad-assembly` draws each side of a board on an A4 page with every reference on it, writes a pick list with one
row per part number, and puts both on one HTML page where a click on a row marks its parts. `kicad-order-sheet`
works out what to buy for the builds: how many of each part number the boards need, how many to order with spares,
and what that costs at the price break you reach. `kicad-part-lookup` reads the prices, the stock, the lifecycle and
the data sheets for it from DigiKey.

<p align="center">
  <img src="examples/project/hw/demo/assembly/demo_top.svg" alt="The top-side assembly drawing of the example board: every part with its reference, pin 1 as a black pad, the unfitted place dashed with a cross" width="100%">
</p>

## Why

A board that goes to an assembly house needs a placement file. A board you build yourself needs something a person
can read at the bench, and KiCad does not export it:

- **Where each part goes.** On a dense board most references are not in silkscreen. The drawing has every one,
  inside the part's body where it fits and beside it with a leader where it does not. Groups of parts too small for
  that are drawn again, enlarged.
- **Which way round.** Pin 1 is a black pad on every part with three or more pads. On a diode or another two-pad
  part that must not be turned, the black pad carries the pin's name from the schematic symbol (`K`, `+`).
- **What stays off.** A DNP place is dashed with a cross. Parts that go on only some of the boards are patterned,
  one pattern per option, and the pick list counts a plain board and an option board.
- **What to pull from stock, and what to buy.** One row per part number, sorted for kitting, with your handling
  notes beside it. The order sheet turns the same schematics into quantities with spares.

Everything is written from the design files, so it is redone in a second after a change. The output is the same
bytes on every run, so it can be committed, and `--check` in CI tells you when it is stale.

## What the tools write

### `kicad-assembly`

Into `<board folder>/assembly/`:

| File | What it is for |
|---|---|
| `<board>_top.svg`, `<board>_bottom.svg` | The drawing you place parts from: one A4 page a side, to print or to keep on a screen at the bench. The bottom is drawn as the board looks turned over left to right. A side with no footprint gets no drawing |
| `<board>_pick_list.md` | Kitting: one row per part number with value, package, side, references, quantity and your note, then the places that stay empty and a count of what takes no part. It reads well on a repository host and in a diff |
| `<board>_assembly.html` | The bench page: the drawings beside the pick list in one file that loads nothing from elsewhere. A click on a row marks its parts on the drawing, a click on a part finds its row. It prints as the drawings, a page each, then the list |

Each drawing carries its own key:

| Mark | Meaning |
|---|---|
| solid outline, white body | fitted on every board |
| patterned body and pads | fitted on option boards only; one pattern per option |
| dashed outline with a cross | not fitted (DNP): the place stays empty |
| light grey | takes no part: test point, solder jumper, net tie, hole, logo |
| black pad | pin 1, with a dot beside it; on a two-pad part, the pin's name instead |
| dashed pads with a hole | pins of a through-hole part on the other side: they are soldered here |
| dashed frame with a letter | that area is drawn again, enlarged, as the detail view of that letter |

### `kicad-order-sheet`

Into the order folder:

| File | What it is for |
|---|---|
| `parts.csv` | The order as a table you can review in a diff: one row per part number, all the boards together, with how many the builds need, how many to buy, the distributor's order number, the unit price at that quantity, the cost, stock, lifecycle and a note |
| `upload.csv` | The same quantities as part number, quantity and a customer reference, for a distributor's BOM upload |
| `supplies.csv` | What is ordered besides board parts: the bare boards, a stencil, cables, bench supplies |
| `order-sheet.xlsx` | All of it as one workbook to hand to whoever places the order: a summary (cost, part numbers with no price, part numbers with no stock), the parts, one BOM sheet per board and the supplies. Its bytes change from run to run, so keep it out of git |

### `kicad-part-lookup`

Into the order folder, or beside a parts list:

| File | What it is for |
|---|---|
| `catalog.json` | What DigiKey says today about each part number: order number, price breaks, stock, lifecycle, product page and data sheet. `kicad-order-sheet` reads it. Your own notes and substitutes in it stay |
| `prices.csv` | For parts lists only (`.csv` or `.xlsx`, such as a fab's BOM): each part with its price at the quantity you build |
| `<part number>.pdf` | With `--datasheets DIR`: the data sheets |

The run names what needs a look: a part number DigiKey does not have, too little stock, a part that is no longer active
and its last order date.

## Install

```bash
pip install git+https://github.com/aqsnyder/kicad-assembly-kit
```

From a checkout:

```bash
git clone https://github.com/aqsnyder/kicad-assembly-kit
cd kicad-assembly-kit
pip install .
```

The three commands are installed as console scripts. Each also runs as a module (`python -m
kicad_assembly_kit.assembly ...`), and `python -m kicad_assembly_kit` lists them.

## Requirements

| What | Needed for | Notes |
|---|---|---|
| **Python 3.9 or newer** | all commands | |
| **KiCad 9, 10 or 11** (`kicad-cli`) | `kicad-order-sheet` | it reads the schematics through `kicad-cli sch export netlist`. Found in `KICAD_CLI`, on `PATH` or in the default install folder (the newest one there). It must be as new as the KiCad that saved the schematics: an older one cannot read them, and the run stops |
| a free DigiKey API key | `kicad-part-lookup` | [how to get one](#the-digikey-key) |
| nothing else | `kicad-assembly` | it reads the board and the schematic as text, as KiCad 9, 10 and 11 save them: no KiCad, no browser, standard library only |
| `openpyxl` | `order-sheet.xlsx` | installed with the package. Without it the CSV files are still written |

Tested with KiCad 9.0.9, 10.0.9 and 11.0.0 RC1. A board gives the same drawings, byte for byte, whichever of them
saved it, so opening a project in a newer KiCad does not make the committed files stale.

## Quick start

The repository holds an example project in [`examples/project`](examples/project): a board folder `hw/demo` and an
order folder `order`, laid out as a project of your own would be. From that folder:

```text
$ kicad-assembly hw/demo
written    hw/demo/assembly/demo_top.svg
written    hw/demo/assembly/demo_bottom.svg
written    hw/demo/assembly/demo_pick_list.md
written    hw/demo/assembly/demo_assembly.html
demo: 2 drawings at 6.5:1, 0 detail views, 9 references placed (0 with a leader); 8 fitted, 1 DNP

$ kicad-order-sheet
written    order/parts.csv
written    order/upload.csv
written    order/supplies.csv
8 part numbers to buy; 5.72 USD where a price was read; 1 with no price read; 1 with no stock where it was read
written    order/order-sheet.xlsx
```

The files are committed beside the example, so you can read them without running anything:
[the pick list](examples/project/hw/demo/assembly/demo_pick_list.md),
[the bottom side](examples/project/hw/demo/assembly/demo_bottom.svg) and
[parts.csv](examples/project/order/parts.csv). A second run prints `unchanged` for each file.

The example board has a regulator, a power LED and a header on the top, an unfitted bypass resistor (R2), and a
temperature sensor with its capacitor on the bottom as the "Sensor" option. Its part numbers, their maker, the
distributor and the prices are made up. The board is placed and not routed, and its symbols and footprints live in
the schematic and board files, so KiCad's own checks warn that the library `demo` is not set up.

## Adding it to a project

1. **Give the parts their fields.** The tools read the part number from the symbol field `MPN` and the maker from
   `Manufacturer`. Mark unfitted parts DNP and leave test points and the like out of the BOM. Then update the board
   from the schematic: `kicad-assembly` stops when the two disagree on a value, a part number or a flag.
2. **Install the tool** where you run your other project tools. To give every machine the same version, pin a tag
   or a commit in a requirements file:

   ```text
   kicad-assembly-kit @ git+https://github.com/aqsnyder/kicad-assembly-kit@<tag or commit>
   ```

3. **Run `kicad-assembly` on each board folder** (a folder with one `.kicad_pro`, its board and its root sheet):

   ```bash
   kicad-assembly hw/main hw/probe
   ```

   Look at the drawings, then add `hw/main/assembly.json` for what the design files cannot say: the options, the
   notes, the remarks ([settings](#assemblyjson)). No settings file is needed for a first run.
4. **Make an order folder** with a `build.json` that names the boards ([settings](#buildjson)), and run
   `kicad-order-sheet`. The default folder is `order` in the folder you run it from; give another as the first
   argument (`kicad-order-sheet docs/order`). Add `catalog.json` as you look parts up, and `supplies.json` for what
   is not a board part.
5. **Commit what the tools wrote**, except `order-sheet.xlsx`, and never edit it: change the design or the settings
   and run the tool again.
6. **Check it in CI.** `--check` writes nothing and exits 1 when a file on disk differs from what a run would
   write:

   ```bash
   kicad-assembly hw/main hw/probe --check      # needs no KiCad
   kicad-order-sheet --check                    # needs kicad-cli
   ```

Run the tools with the projects closed in KiCad, or after saving: they read the files on disk.

## Settings

### `assembly.json`

`<board folder>/assembly.json` holds what the board and the schematic cannot say. Every key is optional, and an
unknown key is an error, so a typo does not pass silently. The example's file:

```json
{
  "options": [
    {"name": "Sensor", "refs": ["U2", "C3"]}
  ],
  "remarks": [
    "Four boards are built: three plain and one with the sensor option.",
    "Reflow the top side first. C2 and the sensor parts on the bottom are soldered by hand afterwards."
  ],
  "notes": {
    "U1": "Top: a dot in the corner beside pin 1. Put the dot at the black pad.",
    "R2": "0 Ω. It bypasses U1: fit it only with U1 removed.",
    "EX-C0603-1U0": "X7R, 16 V."
  },
  "no_part": {"FID": "fiducial"},
  "order_note": "Place the parts in the order of the rows, and J1 last."
}
```

| Key | Value | What it does |
|---|---|---|
| `title` | text | The board's name on the drawings, the pick list and the page. Default: the project's `BOARD_NAME` text variable, then the project file's name. The project's `REVISION` text variable follows it as `, Rev A` |
| `sides` | two texts | What the two sides are called, top first. Default `["Top", "Bottom"]`. A board that stands upright might use `["Front", "Back"]` |
| `options` | list of `{"name", "refs"}` | Parts that go on some boards only. Each option names its references; a reference is in one option at most and must be a fitted part. On the drawings an option's parts are patterned (slanted lines, dots, a grid, level lines, in the order of the list: four options at most). The pick list gets a `Plain board` and an `Option board` quantity: a board with no option and a board with every option |
| `notes` | object | A note for the pick list's `Note` column. The key is a reference (`"U1"`), several references (`"R24, R26"`) or a part number (`"EX-C0603-1U0"`). A note that is not for every reference of its row names the ones it is for |
| `remarks` | list of texts | Lines printed above the pick list, after the tool's own counts: how many boards are built, the order of work, what not to wash. Text between backticks is shown as code |
| `drawings` | list of `{"file", "title", "sheets"}` | For a panel of small boards: one drawing per entry instead of one per side, with both sides of that design on the page and a small overview that shows where the views lie. `file` names the SVG (letters, digits, `-` and `_`), `title` is its heading (default: the file's name), `sheets` lists schematic sheet names. Sheets of one entry must hold the same design: the first is drawn and the others are named beside it with their references. Every part must be on a sheet of one of the drawings. The pick list then has a section per drawing and a table for the whole panel |
| `order_note` | text | A sentence added to the pick list's "Order of the rows" paragraph, such as where the order of placing the parts is written down |
| `no_part` | object | What footprints that take no part are called, by reference prefix: `{"FID": "fiducial"}`. Built in: `TP` test point, `JP` solder jumper, `NT` net tie, `H` mounting hole, `MB` break-off tab, `LOGO` logo. The pick list counts them (`1 test point, 2 mounting holes, 1 fiducial`) and a drawing's key names them; a prefix that is not listed counts as "other footprint" |
| `page` | text | `"A4"`, `"A3"` or `"A2"`: the size of a drawing's page, landscape. Default `"A4"`. A dense board whose drawings fit an A4 page at no scale needs a larger one |
| `written_by` | text | How the outputs name what wrote them. Default `kicad-assembly`. A project that runs the tool from a script of its own names the script, so a reader knows what to run |

A footprint takes a part unless it is left out of the BOM and has no part number (a test point) or is board-only (a
logo, a fiducial). The run stops with one line if a setting names a reference, part number or sheet the board does
not have.

`--settings FILE` gives settings to every board folder on the command line, for a repository with several boards
that share a wording. The file takes the same keys. A board's own `assembly.json` wins key by key, and a key is
replaced whole, not merged.

### `build.json`

The order folder's `build.json` says what is built. The example's file:

```json
{
  "boards": [
    {
      "name": "Demo board",
      "project": "hw/demo",
      "units": 4,
      "unit": "boards",
      "partial": {"U2": 1, "C3": 1},
      "note": "Four boards are built. The sensor option (U2 with C3) goes on one of them."
    }
  ],
  "spares": {
    "passive_0201": {"factor": 2, "min": 20, "round": 10},
    "passive": {"extra": 5, "min": 10, "round": 5},
    "other": {"extra": 1},
    "by_prefix": {"D": {"extra": 2}},
    "dnp_only": {"passive": 5, "other": 1},
    "overrides": {"EX1133-33": 6}
  },
  "notes": ["Need is the number of fitted places times the boards built."]
}
```

| Key | Value | What it does |
|---|---|---|
| `boards` | list, at least one | The boards that are built. All of them are added up into one order |
| `boards[].name` | text | The board's name in the `Used on` column and on its BOM sheet |
| `boards[].project` | folder | The board folder, with one `.kicad_pro` in it. Relative to `--root`, which is the folder you run the tool from unless you say otherwise |
| `boards[].units` | number | How many are built. A part's need is its fitted places on one board times this |
| `boards[].partial` | object, optional | References that go on fewer boards than `units`, with the count of each: `{"U2": 1, "C3": 1}`. This is how the parts of an option are counted. A reference the schematic does not have stops the run |
| `boards[].unit` | text, optional | The word after the number on the workbook's summary. Default `boards`; a panel might say `panel of seven` |
| `boards[].note` | text, optional | A line beside the board on the workbook's summary |
| `spares` | object, optional | How many more to buy than the builds need, below. Without it the sheet buys exactly the need |
| `notes` | list of texts, optional | Lines for the workbook's summary sheet: how the quantities were chosen, what to order first |
| `written_by` | text, optional | How the workbook names what wrote it. Default `kicad-order-sheet` |

The spares rules go by kind of part. The kind comes from the reference prefix and the footprint:

| Key in `spares` | Applies to | Value |
|---|---|---|
| `passive_0201` | a part with prefix `R`, `C`, `L`, `FB` or `TH` whose footprint name holds `0201` | a rule |
| `passive` | any other part with one of those prefixes | a rule |
| `other` | everything else | a rule |
| `by_prefix` | parts of one reference prefix: `{"D": {"extra": 2}}` | the fields of a rule to change for them |
| `dnp_only` | a part number that is only on DNP places: `{"passive": 5, "other": 1}` | how many to buy for the bench. Default: none |
| `overrides` | one part number: `{"EX1133-33": 6}` | the quantity, outright |

A rule is `{"factor": 2, "extra": 10, "min": 20, "round": 10}`, each field optional: buy the need times `factor`
(default 1) plus `extra` (default 0), at least `min`, rounded up to a multiple of `round`. In the example the two
1 µF capacitors on four boards are a need of 8: plus 5 is 13, in fives is 15.

A symbol with no part number is on its board's BOM sheet in the workbook and not on the order. A symbol that is
left out of the BOM and has no part number is on neither.

### `catalog.json`

What a distributor said about each part number on the day you looked. `kicad-part-lookup` fills it from
[DigiKey](#looking-parts-up-at-digikey), and you can keep it by hand for what you buy elsewhere. It may be left out, and
so may any part: a part that is not in it, or has `"checked": false`, shows as `not checked` with no price.

```json
{
  "checked_on": "2026-11-02",
  "source": "Where the figures were read, and how far to trust them.",
  "parts": {
    "EX-LED-G06": {
      "checked": true,
      "checked_on": "2026-11-05",
      "distributor": "Example Supply",
      "distributor_pn": "ES-520-G06",
      "price": {"1": 0.21, "10": 0.17},
      "stock": "0 (expected 2027-01-11)",
      "lifecycle": "Active; lead time 12 weeks",
      "url": "https://example.com/parts/EX-LED-G06",
      "note": "No stock on the day it was read.",
      "substitute": "EX-LED-G06B, the same LED in a brighter bin"
    }
  }
}
```

| Key | What it does |
|---|---|
| `checked_on` | The date for every part that has none of its own. `Checked on` column |
| `source` | A line for the workbook's summary |
| `parts.<part number>.checked` | `true` once the figures were read. Anything else: `not checked`, and the price is not used |
| `…checked_on` | The date for this part, when it differs |
| `…distributor`, `…distributor_pn` | Where to buy it and its order number there |
| `…price` | Price breaks in US dollars: quantity to unit price. The sheet uses the break at or below the quantity it buys, and the lowest break when it buys fewer than that |
| `…stock` | Text for the `Stock` column. A text that starts with `0` or `none` counts as no stock on the summary |
| `…lifecycle`, `…url` | The `Lifecycle` and `Page` columns |
| `…note`, `…substitute` | The `Note` column: the note, then `Substitute: …` |
| `…min_order`, `…tariff` | Also in the `Note` column: the smallest order when it is more than you buy, and that a tariff may come on top of the price |
| `…datasheet` | The data sheet's address, which `kicad-part-lookup --datasheets` saves |

### Looking parts up at DigiKey

```bash
kicad-part-lookup                                        # the boards in order/build.json, into order/catalog.json
kicad-order-sheet                                        # the order sheet with those prices
kicad-part-lookup bom.xlsx --units 20 --out prices       # or any parts list, without an order folder
```

- A part number counts as found only if DigiKey has exactly that number. When several makers use one number, the maker on
  the schematic decides; when that does not settle it, the part is reported and not guessed.
- DigiKey sells most parts in several packagings. The one that costs least for your quantity is taken, one with enough
  stock first.
- A run replaces what it read before and keeps what a person wrote: `note`, `substitute`, any key of your own, and the
  whole entry of a part whose `distributor` is another shop.
- Prices are DigiKey's list prices in US dollars for the US, without shipping, duty or tariff.
- A part that DigiKey no longer finds goes back to `"checked": false`, so an old price does not pass for one of today.
- Some makers' sites refuse to hand a data sheet to a program. The run names those with their address.

#### The DigiKey key

At [developer.digikey.com](https://developer.digikey.com), create an organization, and in it a production app with
**Product Information V4** (a callback address is asked for and not used: `https://localhost`). Its page shows the client
ID and the client secret. Put them into the environment, never into a file of the project:

| Variable | Value |
|---|---|
| `DIGIKEY_CLIENT_ID` | the app's client ID |
| `DIGIKEY_CLIENT_SECRET` | its client secret |
| `DIGIKEY_ACCESS_TOKEN` | instead of the secret: a token that is sent as it is. For a network where a proxy puts the real one into the request; any text will do there |
| `DIGIKEY_ACCOUNT_ID` | optional: your DigiKey account number |

DigiKey allows 1000 requests a day, and a part takes two. When the day's limit is used up, what was read is saved, and
`--max-age 3` the next day reads only the rest.

### `supplies.json`

What is ordered besides board parts. It may be left out. Every field of an item is a text and optional.

```json
{
  "checked_on": "2026-11-02",
  "groups": [
    {
      "name": "Boards and stencil",
      "items": [
        {"item": "Stencil", "for": "Printing paste on the top side", "qty": "1",
         "part": "Frameless, 0.12 mm foil, top side only", "where": "Example Fab, with the boards", "price": "8",
         "status": "to order", "note": "", "url": "https://example.com/fab/stencil"}
      ]
    }
  ]
}
```

The columns of `supplies.csv` are the group's `name`, then `item`, `for`, `qty`, `part`, `where`, `price`, `status`,
`checked_on` (default: the file's), `note` and `url`.

## Command line

```text
kicad-assembly PROJECT_DIR... [--check] [--out DIR] [--settings FILE]
kicad-order-sheet [ORDER_DIR] [--root DIR] [--out DIR] [--check] [--no-xlsx]
kicad-part-lookup [ORDER_DIR | BOM_FILE...] [--root DIR] [--out DIR] [--units N] [--max-age DAYS] [--datasheets DIR]
```

| Option | Command | Meaning |
|---|---|---|
| `PROJECT_DIR...` | `kicad-assembly` | one or more board folders. Every board is built before a file is written, so an error in one writes nothing |
| `ORDER_DIR` | `kicad-order-sheet`, `kicad-part-lookup` | the folder that holds `build.json`. Default `order` |
| `BOM_FILE...` | `kicad-part-lookup` | parts lists instead of an order folder, `.csv` or `.xlsx`, with a column for the part number, and for the maker and the quantity per board if there are any |
| `--root DIR` | `kicad-order-sheet`, `kicad-part-lookup` | the folder the board folders in `build.json` are relative to. Default: the current folder |
| `--out DIR` | all | where the files go. `kicad-assembly` writes each board's files into `DIR/<board>` instead of the board's own `assembly` folder; the other two write into `DIR` instead of the order folder (`kicad-part-lookup` with parts lists: instead of the current folder) |
| `--units N` | `kicad-part-lookup` | parts lists only: how many of each board are built. Default 1 |
| `--max-age DAYS` | `kicad-part-lookup` | leave alone what was read less than that many days ago. Default 0: read every part |
| `--datasheets DIR` | `kicad-part-lookup` | also save each part's data sheet there as `<part number>.pdf`, unless it is there already |
| `--settings FILE` | `kicad-assembly` | settings for every board folder given |
| `--check` | `kicad-assembly`, `kicad-order-sheet` | write nothing; exit 1 if a file on disk differs from what a run would write, line ends aside. The workbook is not compared |
| `--no-xlsx` | `kicad-order-sheet` | do not write the workbook |
| `-h`, `--help` | all | the full description |

Exit codes: `0` done (with `--check`: nothing differs), `1` `--check` found a file that differs, `2` an error, said
in one line (`kicad-assembly` shows the traceback instead when `ASSEMBLY_DEBUG` is set). `kicad-part-lookup`: `1` when
a part number was not found.

## What a run checks

`kicad-assembly` stops, and writes nothing, when:

- board and schematic disagree on a value, a part number, the DNP flag or the BOM flag of a part, or a part is in
  one and not in the other;
- a reference is on the board twice, or the board has no outline on `Edge.Cuts`;
- a two-pad part that would go on turned half round has differently named pins and no pad numbered 1, so its
  polarity cannot be marked;
- a reference label would overlap another label, cover a footprint that is not its own or leave the page, two
  leaders would cross, or the drawings fit the page at no scale;
- the settings name something the board does not have.

`kicad-order-sheet` stops when a board folder has no single project, `kicad-cli` gives no netlist, a sheet file is
missing, a JSON file cannot be read, or `partial` names a reference the schematic does not have. It also compares the
netlist with the sheet files, and stops when `kicad-cli` left out a part because its sheet was saved by a newer KiCad or
is damaged.

## Limitations

- **KiCad 9, 10 and 11 files.** Older formats are not tested. A board folder holds one `.kicad_pro`, with the board
  and the root sheet named after it.
- **Landscape, one scale per board.** A very large or very dense board may fit at no scale; the run says so. A larger
  `page` than A4 helps.
- Labels are placed with the upright box round a body, so on a part that is not at a right angle a label can lie
  beside the body instead of inside it.
- The pick list counts a plain board and a board with every option, not each combination of options.
- Since KiCad 10 a project can have several sheets at the top. `kicad-assembly` reads all of them. KiCad 9 reads only
  the first, so with KiCad 9 `kicad-order-sheet` stops at such a project if the others have parts.
- In a pad of a free shape, a ring is drawn as a full disc, and lines and arcs are left out.
- With `drawings`, sheets go by their names: two sheets with the same name are not told apart.
- After a drawing is renamed in the settings, delete the old file by hand: the tool does not.
- The `Package` column knows the chip sizes 0201 to 1206 and a handful of IC package names. Anything else shows the
  footprint's name.
- The order sheet's prices are in US dollars, and its part kinds go by reference prefix. Stock and prices are what
  `catalog.json` says, as old as its dates.
- `kicad-part-lookup` asks DigiKey only. What it does not sell, you look up yourself and write into `catalog.json`.
- `kicad-cli` leaves a `<project>.kicad_prl` beside a project it reads. Keep `*.kicad_prl` in `.gitignore`.

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). The tests need no KiCad; seven more
run through `kicad-cli` when KiCad 9, 10 or 11 is installed and skip themselves otherwise.

## License and credits

MIT; see [LICENSE](LICENSE).

- The tools read files written by [KiCad](https://www.kicad.org) and run its `kicad-cli` as an external program;
  KiCad is not included.
- [openpyxl](https://openpyxl.readthedocs.io) (MIT) is installed separately and not bundled.
