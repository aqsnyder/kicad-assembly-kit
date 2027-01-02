"""Assembly drawings, pick lists and a component order sheet for KiCad 9, 10 and 11 boards that are built by hand.

Commands (console scripts; each also runs as `python -m kicad_assembly_kit.<module>`):

  kicad-assembly      assembly      one A4 drawing a side with every reference on it, a pick list with one row per
                                    part number, and an HTML page that shows them side by side
  kicad-order-sheet   order_sheet   what to buy for the builds: parts.csv, upload.csv, supplies.csv and a workbook
  kicad-part-lookup   part_lookup   price, stock, lifecycle and data sheet of every part number, read from DigiKey

Library modules: boardgeom (outline and footprints of a board file), schematic (the parts on a schematic's sheets),
sexp (reads a KiCad file as nested lists), cli (the command lines' helpers).
"""
__version__ = '0.1.0'

COMMANDS = (
    ('kicad-assembly', 'assembly'),
    ('kicad-order-sheet', 'order_sheet'),
    ('kicad-part-lookup', 'part_lookup'),
)
