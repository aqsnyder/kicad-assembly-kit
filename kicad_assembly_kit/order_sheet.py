"""order_sheet: the component order sheet for boards that are assembled by hand.

usage:
  kicad-order-sheet [ORDER_DIR] [--root DIR] [--out DIR] [--check] [--no-xlsx]

  ORDER_DIR    the folder that holds build.json (default: order)
  --root DIR   the folder the board folders named in build.json are relative to (default: the current folder)
  --out DIR    write the files into DIR instead of ORDER_DIR
  --check      write nothing; exit 1 if a CSV on disk differs from what a run would write (line ends aside). The
               workbook is not compared: its bytes change from run to run
  --no-xlsx    do not write the workbook

It reads the schematics (through kicad-cli, so the part numbers are the ones on the sheets) and three files in
ORDER_DIR:

  build.json     which boards are built and how many of each, which parts go on only some of them, and how many
                 spares to buy of each kind of part
  catalog.json   what a distributor said about each part number on the day it was checked: order number, stock,
                 price breaks, lifecycle, a substitute. kicad-part-lookup fills it from DigiKey. A part that is not
                 in it, or has "checked": false, shows as "not checked". Without the file every part shows so
  supplies.json  what is ordered besides board parts: the boards and the stencil, cables, bench supplies.
                 Without the file the supplies sheet is empty

and writes, into ORDER_DIR:

  parts.csv          one row per part number, all the boards together: how many the builds need, how many to buy
  upload.csv         part number, quantity and a reference, for a distributor's BOM upload
  supplies.csv       the supplies
  order-sheet.xlsx   the same as a workbook, with one more sheet per board (needs openpyxl)

build.json:

  boards    [{"name": "Main board", "project": "hw/main", "units": 5, ...}, ...]. "project" is the board
            folder, with one .kicad_pro in it; "units" is how many are built. Optional: "partial", {"U4": 2,
            "C22": 2}, for the references that go on fewer of them than "units"; "unit", the word after the
            number in the workbook (default: boards); "note", a line for the workbook
  spares    how many more to buy than the builds need, by kind of part: "passive_0201" (a 0201 passive),
            "passive" (another R, C, L, FB or TH) and "other" each take {"factor": 2, "extra": 10, "min": 20,
            "round": 10}: the need times the factor plus the extra, at least the minimum, rounded up to a
            multiple. "by_prefix", {"D": {"extra": 5}}, changes a rule for one reference prefix. "dnp_only",
            {"passive": 10, "other": 1}, is what to buy of a part that is only on DNP places. "overrides",
            {"ABC-123": 7}, sets a part number's quantity outright. Without "spares" the sheet buys what the
            builds need and nothing for a DNP place
  notes     lines for the workbook's first sheet
  written_by    how the workbook names what wrote it (default: kicad-order-sheet)

Quantities. A part's need is the number of fitted places on one board times the boards built ("units"), or the
count in "partial" for a part that goes on fewer. What to buy is the need plus spares by kind. The part number is
the schematic field "MPN", the maker the field "Manufacturer"; a symbol with no part number is on its board's
sheet of the workbook and not on the order. Prices are in US dollars and are the price break at or below the
quantity bought.

Standard library and kicad-cli of KiCad 9, 10 or 11 (KICAD_CLI, PATH or the default install folder: the newest
there). Run it with the projects closed in KiCad. A KiCad older than the one that saved a sheet cannot read it: the run
stops, and names the sheet and its parts if it is not the root.
"""
import collections
import csv
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from . import schematic
from .cli import shown_path, split_args

TOOL = 'kicad-order-sheet'
USAGE = 'kicad-order-sheet [ORDER_DIR] [--root DIR] [--out DIR] [--check] [--no-xlsx]'
ORDER_DIR = 'order'
PASSIVE = ('R', 'C', 'L', 'FB', 'TH')
PARTS_HEAD = ['Manufacturer', 'Part number', 'Value', 'Package', 'Used on', 'Need', 'Buy', 'Distributor',
              'Order number', 'Unit price (USD)', 'Cost (USD)', 'Stock', 'Lifecycle', 'Checked on', 'Note', 'Page']
UPLOAD_HEAD = ['Manufacturer Part Number', 'Quantity', 'Customer Reference']
SUPPLY_HEAD = ['Group', 'Item', 'What it is for', 'Quantity', 'Part number or product', 'Where', 'Price (USD)',
               'Status', 'Checked on', 'Note', 'Page']
BOM_HEAD = ['References', 'Per unit', 'Value', 'Part number', 'Manufacturer', 'Footprint', 'Fitted', 'Units',
            'Need']


def kicad_cli():
    exe = os.environ.get('KICAD_CLI') or shutil.which('kicad-cli')
    if exe:
        return exe

    def version(c):
        return [int(n) for n in re.findall(r'\d+', c.split('\\')[-3])]
    for c in sorted(glob.glob(r'C:\Program Files\KiCad\*\bin\kicad-cli.exe'), key=version, reverse=True) + \
            ['/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli']:
        if os.path.exists(c):
            return c
    raise RuntimeError('kicad-cli not found: install KiCad (9, 10 or 11) or set KICAD_CLI')


def natural(ref):
    head = ref.rstrip('0123456789')
    return head, int(ref[len(head):] or 0)


def compact(refs):
    """C20, C21, C22, C24 as 'C20-C22, C24'."""
    out, run = [], []
    for ref in sorted(refs, key=natural):
        if run and natural(ref)[0] == natural(run[-1])[0] and natural(ref)[1] == natural(run[-1])[1] + 1:
            run.append(ref)
            continue
        if run:
            out.append(run)
        run = [ref]
    if run:
        out.append(run)
    return ', '.join(r[0] if len(r) == 1 else '%s, %s' % (r[0], r[1]) if len(r) == 2 else '%s-%s' % (r[0], r[-1])
                     for r in out)


def package(footprint):
    name = footprint.split(':')[-1]
    m = re.search(r'_(0201|0402|0603|0805|1206)_', name)
    if m:
        return m.group(1)
    for key, text in (('QFN-48', 'QFN48'), ('SOT-23-5', 'SOT-23-5'), ('SOT-23-6', 'SOT-23-6'), ('USON-10', 'USON-10'),
                      ('VSSOP-8', 'VSSOP-8'), ('DTS0008A', 'SOT-5X3'), ('LGA_CC-16', 'LGA-16'), ('OLGA-8', 'OLGA-8'),
                      ('DFN-4', 'DFN-4'), ('2012-2Pin', '2.0 x 1.2 mm'), ('2016-4Pin', '2.0 x 1.6 mm')):
        if key in name:
            return text
    return name


def read_netlist(xml):
    """Every component in a netlist that kicad-cli wrote as XML (--format kicadxml): reference, value, footprint,
    part number, maker, DNP."""
    out = []
    for c in ET.parse(xml).getroot().find('components'):
        fields = {f.get('name'): (f.text or '').strip() for f in c.findall('fields/field')}
        props = {p.get('name') for p in c.findall('property')}
        out.append(dict(ref=c.get('ref'), value=(c.findtext('value') or '').strip(),
                        footprint=(c.findtext('footprint') or '').strip(), mpn=fields.get('MPN', ''),
                        maker=fields.get('Manufacturer', ''), dnp='dnp' in props,
                        no_bom='exclude_from_bom' in props))
    return out


def components(folder, said=None):
    """Every component of the schematic of the project in a board folder. `said` is how a message names the
    folder (default: the folder as given)."""
    sch = glob.glob(os.path.join(folder, '*.kicad_pro'))
    if len(sch) != 1:
        raise RuntimeError('%s: one .kicad_pro expected, %d found' % (said or folder, len(sch)))
    sch = sch[0][:-len('.kicad_pro')] + '.kicad_sch'
    tmp = tempfile.mkdtemp(prefix='order_sheet_')
    try:
        xml = os.path.join(tmp, 'netlist.xml')
        r = subprocess.run([kicad_cli(), 'sch', 'export', 'netlist', '--format', 'kicadxml', '-o', xml, sch],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        if r.returncode or not os.path.exists(xml):
            raise RuntimeError('no netlist of %s:\n%s' % (sch, r.stdout))
        out = read_netlist(xml)
        refs, lacks = {c['ref'] for c in out}, collections.OrderedDict()
        for use in schematic.read(sch, refs)[0]:     # kicad-cli leaves out a sheet file it cannot read without an error
            if use.ref not in refs:
                lacks.setdefault(os.path.basename(use.file), set()).add(use.ref)
        if lacks:
            raise RuntimeError('kicad-cli left out parts of %s: %s. A newer KiCad is needed, or the file is damaged'
                               % (sch, '; '.join('%s of %s' % (compact(r), f) for f, r in lacks.items())))
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def kind_of(refs, footprint):
    prefix = natural(sorted(refs, key=natural)[0])[0]
    if prefix in PASSIVE:
        return 'passive_0201' if '0201' in footprint else 'passive', prefix
    return 'other', prefix


def buy(need, dnp_places, kind, prefix, mpn, spares):
    """How many to order of one part number."""
    if mpn in spares.get('overrides', {}):
        return int(spares['overrides'][mpn])
    if need == 0:
        only = spares.get('dnp_only', {}).get('passive' if kind.startswith('passive') else 'other', 0)
        return int(only) if dnp_places else 0
    rule = dict(spares.get(kind, {}))
    rule.update(spares.get('by_prefix', {}).get(prefix, {}))
    n = need * rule.get('factor', 1) + rule.get('extra', 0)
    n = max(n, rule.get('min', 0))
    step = rule.get('round', 1)
    return int(-(-n // step) * step)


def price_at(breaks, qty):
    """The unit price at the break at or below qty; the lowest break if qty is under all of them."""
    table = sorted((int(q), float(p)) for q, p in (breaks or {}).items() if p not in (None, ''))
    if not table:
        return None
    best = table[0][1]
    for q, p in table:
        if q <= qty:
            best = p
    return best


def catalog_note(cat, qty):
    """The Note cell of a part that qty are bought of: the note, the substitute, and what changes the price."""
    least = int(cat.get('min_order') or 1)
    return '; '.join(x for x in (
        cat.get('note', ''), 'Substitute: ' + cat['substitute'] if cat.get('substitute') else '',
        'Smallest order: %d' % least if least > qty else '',
        'A tariff may come on top' if cat.get('tariff') else '') if x)


def load(order, name, default=None):
    """The object in one of the order folder's JSON files; `default` for a file that may be left out."""
    path = os.path.join(order, name)
    if not os.path.exists(path):
        if default is None:
            raise RuntimeError('%s is missing: the order folder holds build.json, and may hold catalog.json and '
                               'supplies.json' % shown_path(path))
        return default
    try:
        data = json.load(io.open(path, encoding='utf-8'))
    except ValueError as e:
        raise RuntimeError('%s is not valid JSON: %s' % (shown_path(path), e))
    if not isinstance(data, dict):
        raise RuntimeError('%s must hold one object' % shown_path(path))
    return data


def build(order, root='.'):
    """Everything a run writes, from the order folder's files and the schematics of the boards build.json names
    (their folders are relative to root)."""
    cfg = load(order, 'build.json')
    catalog = load(order, 'catalog.json', {'parts': {}})
    supplies = load(order, 'supplies.json', {'groups': []})
    if not isinstance(cfg.get('boards'), list) or not cfg['boards']:
        raise RuntimeError('%s: "boards" must name at least one board' % shown_path(os.path.join(order, 'build.json')))
    for board in cfg['boards']:
        lacks = [k for k in ('name', 'project', 'units') if not isinstance(board, dict) or k not in board]
        if lacks:
            raise RuntimeError('%s: a board needs "name", "project" and "units" (%s is missing)'
                               % (shown_path(os.path.join(order, 'build.json')), ', '.join(lacks)))
    spares = cfg.get('spares', {})
    total = collections.OrderedDict()          # part number -> what the builds need of it
    boms = []                                  # (board, rows) for the workbook
    for board in cfg['boards']:
        units, partial = int(board['units']), board.get('partial', {})
        groups = collections.OrderedDict()
        comps = components(os.path.join(root, board['project']), board['project'])
        unknown = sorted(set(partial) - {c['ref'] for c in comps})
        if unknown:
            raise RuntimeError('%s: "partial" in build.json names %s, which the schematic does not have'
                               % (board['name'], ', '.join(unknown)))
        for c in sorted(comps, key=lambda c: natural(c['ref'])):
            if c['no_bom'] and not c['mpn']:
                continue
            groups.setdefault((c['mpn'], c['value'], c['footprint'], c['dnp']), []).append(c)
        rows = []
        for (mpn, value, footprint, dnp), g in groups.items():
            refs = [c['ref'] for c in g]
            need = 0 if dnp else sum(int(partial.get(r, units)) for r in refs)
            on = units if not dnp and all(r not in partial for r in refs) else \
                '' if dnp else ', '.join('%s on %d' % (r, int(partial.get(r, units))) for r in refs)
            rows.append([compact(refs), len(refs), value, mpn, g[0]['maker'], footprint.split(':')[-1],
                         'DNP' if dnp else 'yes', on, need])
            if not mpn:
                continue
            t = total.setdefault(mpn, dict(maker=g[0]['maker'], value=value, footprint=footprint, refs=[],
                                           need=0, dnp=0, used=[]))
            t['need'] += need
            t['dnp'] += len(refs) * units if dnp else 0
            t['refs'] += refs
            t['used'].append('%s: %s%s' % (board['name'], compact(refs), ' (DNP)' if dnp else ''))
        boms.append((board, rows))
    parts, upload, missing = [], [], []
    for mpn, t in total.items():
        kind, prefix = kind_of(t['refs'], t['footprint'])
        qty = buy(t['need'], t['dnp'], kind, prefix, mpn, spares)
        if not qty:
            continue
        cat = catalog.get('parts', {}).get(mpn, {})
        checked = bool(cat.get('checked'))
        unit = price_at(cat.get('price'), qty) if checked else None
        if unit is None:
            missing.append(mpn)
        parts.append([t['maker'], mpn, t['value'], package(t['footprint']), '; '.join(t['used']), t['need'], qty,
                      cat.get('distributor', ''), cat.get('distributor_pn', ''),
                      '' if unit is None else '%.4f' % unit, '' if unit is None else '%.2f' % (unit * qty),
                      cat.get('stock', '') if checked else 'not checked', cat.get('lifecycle', ''),
                      cat.get('checked_on', catalog.get('checked_on', '')) if checked else '',
                      catalog_note(cat, qty), cat.get('url', '')])
        upload.append([mpn, qty, clip('; '.join(t['used']))])
    supply = [[g['name'], i.get('item', ''), i.get('for', ''), i.get('qty', ''), i.get('part', ''),
               i.get('where', ''), i.get('price', ''), i.get('status', ''),
               i.get('checked_on', supplies.get('checked_on', '')), i.get('note', ''), i.get('url', '')]
              for g in supplies.get('groups', []) for i in g['items']]
    return cfg, catalog, boms, parts, upload, supply, missing


def clip(text, n=48):
    """text in at most n characters, cut after a whole reference and ended '...' when something is left off."""
    if len(text) <= n:
        return text
    cut = text[:n - 3]
    if text[len(cut)] not in ',;':
        cut = cut[:max(cut.rfind(', '), cut.rfind('; '), 0)] or cut
    return cut.rstrip(' ,;') + '...'


def out_of_stock(stock):
    """True for a stock cell that reads as none: '0 (backorder ...)', '0 at the distributor ...', 'None shown ...'."""
    return bool(re.match(r'\s*(0\b|none\b)', stock or '', re.I))


def csv_text(head, rows):
    out = io.StringIO()
    w = csv.writer(out, lineterminator='\n')
    w.writerow(head)
    w.writerows(rows)
    return out.getvalue()


def workbook(path, cfg, catalog, boms, parts, supply, missing, order=ORDER_DIR):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    bold, fill = Font(bold=True), PatternFill('solid', fgColor='DDE8DD')

    def table(ws, head, rows, widths, money=(), numbers=()):
        ws.append(head)
        for cell in ws[ws.max_row]:
            cell.font, cell.fill = bold, fill
            cell.alignment = Alignment(wrap_text=True, vertical='top')
        first = ws.max_row + 1
        for row in rows:
            ws.append([float(v) if i in money and v not in ('', None) else v for i, v in enumerate(row)])
        for i, width in enumerate(widths):
            ws.column_dimensions[get_column_letter(i + 1)].width = width
        for row in ws.iter_rows(min_row=first, max_row=ws.max_row):
            for i, cell in enumerate(row):
                cell.alignment = Alignment(wrap_text=True, vertical='top')
                if i in money and cell.value not in ('', None):
                    cell.number_format = '0.00' if head[i].startswith('Cost') else '0.0000'
                if isinstance(cell.value, str) and cell.value.startswith('http'):
                    cell.hyperlink, cell.font = cell.value, Font(color='0563C1', underline='single')
        return first, ws.max_row

    ws = wb.active
    ws.title = 'Summary'
    ws.append(['Component order sheet'])
    ws['A1'].font = Font(bold=True, size=14)
    ws.append(['Written by %s from the schematics and %s/*.json. Edit those, not this file.'
               % (cfg.get('written_by') or TOOL, shown_path(order))])
    ws.append([])
    ws.append(['Builds'])
    ws['A4'].font = bold
    for board in cfg['boards']:
        ws.append([board['name'], '%s %s' % (board['units'], board.get('unit', 'boards')), board.get('note', '')])
    ws.append([])
    known = sum(float(r[10]) for r in parts if r[10] != '')
    ws.append(['Part numbers to buy', len(parts)])
    ws.append(['Parts cost where a price was read (USD)', round(known, 2)])
    ws.append(['Part numbers with no price read', len(missing), ', '.join(missing)])
    short = [r[1] for r in parts if out_of_stock(r[11])]
    ws.append(['Part numbers with no stock where it was read', len(short), ', '.join(short)])
    ws.append(['Prices and stock read on', catalog.get('checked_on', ''), catalog.get('source', '')])
    ws.append([])
    for line in cfg.get('notes', []):
        ws.append([line])
    ws.column_dimensions['A'].width, ws.column_dimensions['B'].width = 46, 26
    ws.column_dimensions['C'].width = 110

    ws = wb.create_sheet('Parts to buy')
    first, last = table(ws, PARTS_HEAD, parts, (20, 26, 16, 12, 44, 7, 7, 12, 26, 11, 11, 14, 14, 12, 50, 50),
                        money=(9, 10))
    ws.append([])
    ws.append(['', '', '', '', 'Total where a price was read', '', '', '', '', '', '=SUM(K%d:K%d)' % (first, last)])
    ws.cell(row=ws.max_row, column=11).number_format = '0.00'
    ws.cell(row=ws.max_row, column=5).font = bold
    ws.freeze_panes = 'C2'

    for board, rows in boms:
        ws = wb.create_sheet(board['name'][:28] + ' BOM')
        table(ws, BOM_HEAD, rows, (34, 8, 20, 26, 20, 46, 8, 18, 7))
        ws.freeze_panes = 'A2'

    ws = wb.create_sheet('Supplies')
    table(ws, SUPPLY_HEAD, supply, (26, 34, 44, 10, 30, 22, 11, 14, 12, 50, 50))
    ws.freeze_panes = 'C2'
    wb.save(path)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a in ('-h', '--help') for a in args):
        print(__doc__)
        return 0
    try:
        opts, dirs = split_args(args, flags=('--check', '--no-xlsx'), valued=('--root', '--out'))
        if len(dirs) > 1:
            raise ValueError('one order folder at most, %d given' % len(dirs))
    except ValueError as e:
        print('ERROR: %s (usage: %s)' % (e, USAGE), file=sys.stderr)
        return 2
    order = dirs[0] if dirs else ORDER_DIR
    out = opts.get('--out', order)
    check = '--check' in opts
    try:
        if not os.path.isdir(order):
            raise RuntimeError('the order folder %s does not exist' % shown_path(order))
        cfg, catalog, boms, parts, upload, supply, missing = build(order, opts.get('--root', '.'))
    except (RuntimeError, OSError, KeyError, ValueError, TypeError, AttributeError) as e:
        print('ERROR: %s: %s\nNothing was written.' % (type(e).__name__, e), file=sys.stderr)
        return 2
    files = collections.OrderedDict((
        ('parts.csv', csv_text(PARTS_HEAD, parts)),
        ('upload.csv', csv_text(UPLOAD_HEAD, upload)),
        ('supplies.csv', csv_text(SUPPLY_HEAD, supply))))
    stale = 0
    for name, text in files.items():
        path = os.path.join(out, name)
        said = shown_path(path)
        try:
            old = io.open(path, encoding='utf-8', newline='').read() if os.path.exists(path) else None
        except UnicodeDecodeError:
            old = ''                           # not UTF-8 (saved from a spreadsheet?): it differs
        except OSError as e:
            print('ERROR: %s cannot be read: %s' % (said, e), file=sys.stderr)
            return 2
        if old is not None and old.replace('\r\n', '\n') == text:
            print('unchanged  %s' % said)
            continue
        stale += 1
        if check:
            print('differs    %s' % said)
            continue
        try:
            if not os.path.isdir(out):
                os.makedirs(out)
            with io.open(path, 'w', encoding='utf-8', newline='') as f:
                f.write(text)
        except OSError as e:
            print('ERROR: %s cannot be written (open in another program?): %s\nThe files named above '
                  'as written are new, this one and the ones after it are not. Close it and run again.' % (said, e),
                  file=sys.stderr)
            return 2
        print('written    %s' % said)
    known = sum(float(r[10]) for r in parts if r[10] != '')
    print('%d part numbers to buy; %.2f USD where a price was read; %d with no price read; %d with no stock where '
          'it was read' % (len(parts), known, len(missing), sum(1 for r in parts if out_of_stock(r[11]))))
    if check:
        return 1 if stale else 0
    if '--no-xlsx' not in opts:
        said = shown_path(os.path.join(out, 'order-sheet.xlsx'))
        try:
            workbook(os.path.join(out, 'order-sheet.xlsx'), cfg, catalog, boms, parts, supply, missing, order)
            print('written    %s' % said)
        except ImportError:
            print('note: openpyxl is not installed, so order-sheet.xlsx was not written; the CSV files are complete')
        except OSError as e:
            print('ERROR: %s cannot be written (open in another program?): %s\nThe CSV '
                  'files are complete. Close it and run again.' % (said, e), file=sys.stderr)
            return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
