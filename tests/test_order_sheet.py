"""kicad-order-sheet without KiCad: the quantity rules, the command line and the files, with the components of the
schematics given by the test instead of read through kicad-cli."""
import csv
import io
import json
import os
import unittest
from unittest import mock

from kicad_assembly_kit import order_sheet
from kicad_assembly_kit.cli import split_args

from ._util import read_text, run, sheet, symbol, tmpdir, tree_bytes, write_pro, write_sheet

try:
    import openpyxl
except ImportError:                                # the workbook tests skip themselves
    openpyxl = None

SPARES = {'passive_0201': {'factor': 2, 'min': 20, 'round': 10}, 'passive': {'extra': 10, 'min': 20, 'round': 10},
          'other': {'extra': 1}, 'by_prefix': {'X': {'extra': 2}, 'D': {'extra': 5}},
          'dnp_only': {'passive': 10, 'other': 1}, 'overrides': {'MCU-1': 7}}


def comp(ref, value, footprint, mpn, dnp=False, no_bom=False, maker='Test Parts'):
    return dict(ref=ref, value=value, footprint=footprint, mpn=mpn, maker=maker if mpn else '', dnp=dnp, no_bom=no_bom)


MAIN = [comp('R1', '1k', 't:R_0402_1005Metric', 'R-1K'), comp('R2', '1k', 't:R_0402_1005Metric', 'R-1K'),
        comp('R3', '1k', 't:R_0402_1005Metric', 'R-1K', dnp=True), comp('C1', '100n', 't:C_0201_0603Metric', 'C-100N'),
        comp('U1', 'MCU', 't:QFN-48-1EP_6x6mm', 'MCU-1'), comp('U2', 'SENSOR', 't:LGA_CC-16_3x3', 'SENS-1'),
        comp('D1', 'RED', 't:LED_0603_1608Metric', 'LED-R'), comp('R9', '0R', 't:R_0402_1005Metric', 'R-0R', dnp=True),
        comp('TP1', 'VDD', 't:TestPoint', '', no_bom=True), comp('J1', 'DEBUG', 't:Header_2x05', '')]
PROBE = [comp('R1', '1k', 't:R_0402_1005Metric', 'R-1K'), comp('J1', 'SMA', 't:SMA_Edge', 'SMA-1')]
BOARDS = {'hw/main': MAIN, 'hw/probe': PROBE}


def fake_components(folder, said=None):
    return BOARDS[said]


class Case(unittest.TestCase):
    def setUp(self):
        ctx = tmpdir()
        self.tmp = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        patch = mock.patch.object(order_sheet, 'components', fake_components)
        patch.start()
        self.addCleanup(patch.stop)
        self.order = os.path.join(self.tmp, 'order')
        os.makedirs(self.order)

    def write(self, name, data):
        with io.open(os.path.join(self.order, name), 'w', encoding='utf-8') as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def build_json(self, **kw):
        cfg = {'boards': [{'name': 'Main', 'project': 'hw/main', 'units': 5, 'partial': {'U2': 2}},
                          {'name': 'Probe', 'project': 'hw/probe', 'units': 2, 'unit': 'probes', 'note': 'For the bench.'}],
               'spares': SPARES, 'notes': ['A note.']}
        cfg.update(kw)
        self.write('build.json', cfg)

    def rows(self, name, folder=None):
        with io.open(os.path.join(folder or self.order, name), encoding='utf-8', newline='') as f:
            return list(csv.reader(f))

    def fails(self, args, *said):
        before = tree_bytes(self.tmp)
        code, out, err = run(order_sheet.main, args)
        self.assertEqual(code, 2, out + err)
        self.assertTrue(err.startswith('ERROR: '), err)
        for text in said:
            self.assertIn(text, err)
        self.assertEqual(tree_bytes(self.tmp), before)
        return err


class RulesTest(unittest.TestCase):
    def test_natural_and_compact(self):
        self.assertEqual(sorted(['C10', 'C2', 'R1', 'C1'], key=order_sheet.natural), ['C1', 'C2', 'C10', 'R1'])
        self.assertEqual(order_sheet.compact(['C22', 'C20', 'C24', 'C21']), 'C20-C22, C24')
        self.assertEqual(order_sheet.compact(['R2', 'R1']), 'R1, R2')
        self.assertEqual(order_sheet.compact(['R1', 'C1', 'C2', 'C3', 'R3']), 'C1-C3, R1, R3')
        self.assertEqual(order_sheet.compact([]), '')

    def test_package(self):
        for footprint, text in (('Resistor_SMD:R_0402_1005Metric', '0402'), ('lib:C_0201_0603Metric', '0201'),
                                ('lib:LED_0603_1608Metric', '0603'), ('Package_DFN_QFN:QFN-48-1EP_6x6mm', 'QFN48'),
                                ('lib:SOT-23-5', 'SOT-23-5'), ('lib:Texas_DTS0008A', 'SOT-5X3'),
                                ('lib:Crystal_SMD_2016-4Pin_2.0x1.6mm', '2.0 x 1.6 mm'),
                                ('lib:PinHeader_1x03_P2.54mm', 'PinHeader_1x03_P2.54mm'), ('SOT-23', 'SOT-23')):
            self.assertEqual(order_sheet.package(footprint), text)

    def test_buy(self):
        buy = order_sheet.buy
        self.assertEqual(buy(5, 0, 'passive_0201', 'C', 'C-100N', SPARES), 20)       # twice the need, at least 20
        self.assertEqual(buy(26, 0, 'passive_0201', 'C', 'C-100N', SPARES), 60)      # 52, in tens
        self.assertEqual(buy(10, 0, 'passive', 'R', 'R-1K', SPARES), 20)             # the need plus 10
        self.assertEqual(buy(13, 0, 'passive', 'R', 'R-1K', SPARES), 30)             # 23, in tens
        self.assertEqual(buy(5, 0, 'other', 'U', 'SENS-1', SPARES), 6)               # one spare
        self.assertEqual(buy(5, 0, 'other', 'D', 'LED-R', SPARES), 10)               # "by_prefix": five spares
        self.assertEqual(buy(5, 0, 'other', 'U', 'MCU-1', SPARES), 7)                # "overrides"
        self.assertEqual(buy(0, 5, 'passive', 'R', 'R-0R', SPARES), 10)              # only on DNP places
        self.assertEqual(buy(0, 5, 'other', 'U', 'X-1', SPARES), 1)
        self.assertEqual(buy(0, 0, 'other', 'U', 'X-1', SPARES), 0)                  # on no place at all

    def test_buy_without_rules(self):
        self.assertEqual(order_sheet.buy(7, 0, 'passive', 'R', 'R-1K', {}), 7)       # what the builds need
        self.assertEqual(order_sheet.buy(0, 3, 'passive', 'R', 'R-0R', {}), 0)       # nothing for a DNP place
        self.assertEqual(order_sheet.buy(7, 0, 'other', 'U', 'U-1', {'other': {'extra': 2}}), 9)

    def test_kind_of(self):
        self.assertEqual(order_sheet.kind_of(['R2', 'R1'], 'lib:R_0201_0603Metric'), ('passive_0201', 'R'))
        self.assertEqual(order_sheet.kind_of(['FB1'], 'lib:L_0402_1005Metric'), ('passive', 'FB'))
        self.assertEqual(order_sheet.kind_of(['U3'], 'lib:QFN-48'), ('other', 'U'))

    def test_price_at(self):
        breaks = {'1': 0.5, '10': 0.4, '100': 0.3}
        self.assertEqual(order_sheet.price_at(breaks, 1), 0.5)
        self.assertEqual(order_sheet.price_at(breaks, 15), 0.4)
        self.assertEqual(order_sheet.price_at(breaks, 100), 0.3)
        self.assertEqual(order_sheet.price_at({'10': 0.4, '100': 0.3}, 5), 0.4)      # under every break: the lowest
        self.assertIsNone(order_sheet.price_at({}, 5))
        self.assertIsNone(order_sheet.price_at(None, 5))
        self.assertIsNone(order_sheet.price_at({'1': None}, 5))

    def test_clip(self):
        text = 'Main: C1-C9, C11, C12; Probe: C1, C2, C3, C4, C5, C6'
        self.assertEqual(order_sheet.clip('Main: R1'), 'Main: R1')
        self.assertEqual(order_sheet.clip(text[:48]), text[:48])                     # it fits: as it is
        self.assertEqual(order_sheet.clip(text), 'Main: C1-C9, C11, C12; Probe: C1, C2, C3...')    # cut after a whole
        self.assertEqual(order_sheet.clip(text, 30), 'Main: C1-C9, C11, C12...')                 # reference

    def test_out_of_stock(self):
        for stock in ('0', '0 (backorder 12 weeks)', 'None shown', ' 0 at the distributor'):
            self.assertTrue(order_sheet.out_of_stock(stock), stock)
        for stock in ('1,929', '204,822', '', None, 'not checked', '10'):
            self.assertFalse(order_sheet.out_of_stock(stock), stock)

    def test_split_args(self):
        self.assertEqual(split_args(['a', '--check', '--out', 'x', 'b', '--root=y'], ('--check',), ('--out', '--root')),
                         ({'--check': True, '--out': 'x', '--root': 'y'}, ['a', 'b']))
        self.assertEqual(split_args([], ('--check',)), ({}, []))
        for args, said in ((['--nope'], 'unknown option --nope'), (['--out'], '--out needs a value'),
                           (['--out='], '--out needs a value'), (['--out', '--check'], '--out needs a value'),
                           (['--check', '--check'], '--check is given twice'), (['-x'], 'unknown option -x')):
            with self.assertRaises(ValueError) as ctx:
                split_args(args, ('--check',), ('--out',))
            self.assertEqual(str(ctx.exception), said)


class FilesTest(Case):
    def test_two_boards_are_added_up(self):
        self.build_json()
        self.write('catalog.json', {'checked_on': '2026-01-05', 'parts': {
            'R-1K': {'checked': True, 'distributor': 'Shop', 'distributor_pn': 'S-1', 'price': {'1': 0.1, '10': 0.01},
                     'stock': '9,000', 'lifecycle': 'Active', 'url': 'https://example.com/r'},
            'LED-R': {'checked': True, 'price': {'1': 0.2}, 'stock': '0 (backorder)', 'substitute': 'LED-R2'},
            'SENS-1': {'checked': False, 'price': {'1': 9.0}, 'stock': '5'}}})
        self.write('supplies.json', {'checked_on': '2026-01-06', 'groups': [{'name': 'Boards', 'items': [
            {'item': 'Main, bare', 'qty': '5', 'where': 'Fab', 'price': '12', 'status': 'ordered'}]}]})
        code, out, err = run(order_sheet.main, [self.order, '--no-xlsx'])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(sorted(os.listdir(self.order)), ['build.json', 'catalog.json', 'parts.csv', 'supplies.csv',
                                                          'supplies.json', 'upload.csv'])
        parts = self.rows('parts.csv')
        self.assertEqual(parts[0], order_sheet.PARTS_HEAD)
        by = dict((r[1], r) for r in parts[1:])
        # R-1K: two fitted places on five boards and one on two probes; R3 is a DNP place
        self.assertEqual(by['R-1K'][2:7], ['1k', '0402', 'Main: R1, R2; Main: R3 (DNP); Probe: R1', '12', '30'])
        self.assertEqual(by['R-1K'][7:], ['Shop', 'S-1', '0.0100', '0.30', '9,000', 'Active', '2026-01-05', '',
                                          'https://example.com/r'])
        self.assertEqual(by['C-100N'][5:7], ['5', '20'])
        self.assertEqual(by['MCU-1'][3:7], ['QFN48', 'Main: U1', '5', '7'])
        self.assertEqual(by['SENS-1'][5:7], ['2', '3'])                              # "partial": on two boards
        self.assertEqual(by['SENS-1'][9:14], ['', '', 'not checked', '', ''])        # "checked": false: nothing read
        self.assertEqual(by['LED-R'][5:7], ['5', '10'])
        self.assertEqual(by['LED-R'][14], 'Substitute: LED-R2')
        self.assertEqual(by['R-0R'][4:7], ['Main: R9 (DNP)', '0', '10'])
        self.assertEqual(by['SMA-1'][4:7], ['Probe: J1', '2', '3'])
        # in the order the references run, board after board; J1 and TP1 have no part number: no order line
        self.assertEqual([r[1] for r in parts[1:]], ['C-100N', 'LED-R', 'R-1K', 'R-0R', 'MCU-1', 'SENS-1', 'SMA-1'])
        upload = self.rows('upload.csv')
        self.assertEqual(upload[0], order_sheet.UPLOAD_HEAD)
        self.assertEqual([r[:2] for r in upload[1:]], [[r[1], r[6]] for r in parts[1:]])
        self.assertEqual(upload[3], ['R-1K', '30', 'Main: R1, R2; Main: R3 (DNP); Probe: R1'])
        self.assertEqual(self.rows('supplies.csv'), [order_sheet.SUPPLY_HEAD, [
            'Boards', 'Main, bare', '', '5', '', 'Fab', '12', 'ordered', '2026-01-06', '', '']])
        # ten LEDs at 0.20 and thirty resistors at 0.01; the sensor's price is not read: it is not checked
        self.assertEqual(out.splitlines()[-1], '7 part numbers to buy; 2.30 USD where a price was read; 5 with no price '
                                               'read; 1 with no stock where it was read')
        for name in ('parts.csv', 'upload.csv', 'supplies.csv'):
            self.assertNotIn('\r', read_text(os.path.join(self.order, name)))

    def test_only_build_json_is_needed(self):
        self.write('build.json', {'boards': [{'name': 'Main', 'project': 'hw/main', 'units': 3}]})
        code, out, err = run(order_sheet.main, [self.order, '--no-xlsx'])
        self.assertEqual((code, err), (0, ''))
        by = dict((r[1], r) for r in self.rows('parts.csv')[1:])
        self.assertEqual(by['R-1K'][5:7], ['6', '6'])                                # no spares: what the builds need
        self.assertEqual(by['R-1K'][11], 'not checked')                              # no catalogue
        self.assertNotIn('R-0R', by)                                                 # nothing for a DNP place
        self.assertEqual(self.rows('supplies.csv'), [order_sheet.SUPPLY_HEAD])

    def test_default_folder_is_order_in_the_current_folder(self):
        self.write('build.json', {'boards': [{'name': 'Main', 'project': 'hw/main', 'units': 1}]})
        here = os.getcwd()
        os.chdir(self.tmp)
        try:
            code, out, err = run(order_sheet.main, ['--no-xlsx'])
        finally:
            os.chdir(here)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.splitlines()[:3], ['written    order/parts.csv', 'written    order/upload.csv',
                                                'written    order/supplies.csv'])

    def test_root_is_where_the_board_folders_are(self):
        self.write('build.json', {'boards': [{'name': 'Main', 'project': 'hw/main', 'units': 1}]})
        seen = []
        with mock.patch.object(order_sheet, 'components', lambda folder, said=None: seen.append((folder, said)) or MAIN):
            self.assertEqual(run(order_sheet.main, [self.order, '--no-xlsx', '--root', os.path.join(self.tmp, 'repo')])[0], 0)
            self.assertEqual(run(order_sheet.main, [self.order, '--no-xlsx'])[0], 0)
        self.assertEqual(seen, [(os.path.join(self.tmp, 'repo', 'hw/main'), 'hw/main'),
                                (os.path.join('.', 'hw/main'), 'hw/main')])

    def test_out_and_check(self):
        self.build_json()
        out_dir = os.path.join(self.tmp, 'sheets', 'now')
        before = tree_bytes(self.order)
        code, out, err = run(order_sheet.main, [self.order, '--out', out_dir, '--check'])
        self.assertEqual(code, 1)
        self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['differs'] * 3)
        self.assertFalse(os.path.exists(out_dir))
        self.assertEqual(run(order_sheet.main, [self.order, '--out', out_dir, '--no-xlsx'])[0], 0)
        self.assertEqual(sorted(os.listdir(out_dir)), ['parts.csv', 'supplies.csv', 'upload.csv'])
        self.assertEqual(tree_bytes(self.order), before)                             # the order folder is left alone
        self.assertEqual(run(order_sheet.main, [self.order, '--out', out_dir, '--check'])[0], 0)
        path = os.path.join(out_dir, 'parts.csv')
        text = read_text(path)
        with io.open(path, 'w', encoding='utf-8', newline='') as f:                  # line ends aside
            f.write(text.replace('\n', '\r\n'))
        self.assertEqual(run(order_sheet.main, [self.order, '--out', out_dir, '--check'])[0], 0)
        self.build_json(spares={})
        code, out, err = run(order_sheet.main, [self.order, '--out', out_dir, '--check'])
        self.assertEqual(code, 1)
        self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['differs', 'differs', 'unchanged'])

    def test_what_stops_a_run(self):
        self.fails([os.path.join(self.tmp, 'none')], 'the order folder', 'does not exist', 'Nothing was written.')
        self.fails([self.order], 'build.json is missing')
        self.write('build.json', '{"boards": ')
        self.fails([self.order], 'build.json is not valid JSON')
        self.write('build.json', {'boards': []})
        self.fails([self.order], '"boards" must name at least one board')
        self.write('build.json', {'boards': [{'name': 'Main', 'project': 'hw/main'}]})
        self.fails([self.order], 'a board needs "name", "project" and "units" (units is missing)')
        self.build_json()
        self.write('catalog.json', '[1]')
        self.fails([self.order], 'catalog.json must hold one object')
        os.remove(os.path.join(self.order, 'catalog.json'))
        self.write('build.json', {'boards': [{'name': 'Main', 'project': 'hw/main', 'units': 5, 'partial': {'U7': 1}}]})
        self.fails([self.order], 'Main: "partial" in build.json names U7, which the schematic does not have')
        for args, said in (([self.order, 'more'], 'one order folder at most, 2 given'),
                           ([self.order, '--xlsx'], 'unknown option --xlsx'), ([self.order, '--root'], '--root needs a value')):
            err = self.fails(args, said)
            self.assertIn('(usage: kicad-order-sheet [ORDER_DIR] [--root DIR] [--out DIR] [--check] [--no-xlsx])', err)

    def test_help(self):
        code, out, err = run(order_sheet.main, ['-h'])
        self.assertEqual((code, err), (0, ''))
        self.assertIn('usage:\n  ' + order_sheet.USAGE, out)

class NetlistTest(unittest.TestCase):
    def test_read_netlist(self):
        with tmpdir() as tmp:
            path = os.path.join(tmp, 'n.xml')
            with io.open(path, 'w', encoding='utf-8') as f:
                f.write('<export version="E"><components>'
                        '<comp ref="R1"><value> 1k </value><footprint>lib:R_0402_1005Metric</footprint><fields>'
                        '<field name="MPN"> R-1K </field><field name="Manufacturer">Maker</field></fields></comp>'
                        '<comp ref="R2"><value>1k</value><footprint>lib:R_0402_1005Metric</footprint>'
                        '<property name="dnp"/><property name="exclude_from_bom"/></comp>'
                        '</components></export>')
            self.assertEqual(order_sheet.read_netlist(path), [
                dict(ref='R1', value='1k', footprint='lib:R_0402_1005Metric', mpn='R-1K', maker='Maker', dnp=False,
                     no_bom=False),
                dict(ref='R2', value='1k', footprint='lib:R_0402_1005Metric', mpn='', maker='', dnp=True, no_bom=True)])

    def test_newest_kicad_is_used(self):
        found = [r'C:\Program Files\KiCad\%s\bin\kicad-cli.exe' % v for v in ('9.0', '11.0', '10.0')]
        with mock.patch.dict(os.environ), mock.patch.object(order_sheet.shutil, 'which', return_value=None), \
                mock.patch.object(order_sheet.glob, 'glob', return_value=found), \
                mock.patch.object(order_sheet.os.path, 'exists', side_effect=lambda p: p in found):
            os.environ.pop('KICAD_CLI', None)
            self.assertEqual(order_sheet.kicad_cli(), found[1])
            os.environ['KICAD_CLI'] = 'my-kicad-cli'                         # unless one is named
            self.assertEqual(order_sheet.kicad_cli(), 'my-kicad-cli')

    def test_sheet_that_kicad_cannot_read(self):
        # kicad-cli leaves out a sheet file of a newer KiCad and reports success: the order would lack its parts
        def netlist(*refs):
            def kicad(cmd, **_):
                with io.open(cmd[cmd.index('-o') + 1], 'w', encoding='utf-8') as f:
                    f.write('<export><components>%s</components></export>' % ''.join('<comp ref="%s"/>' % r for r in refs))
                return mock.Mock(returncode=0, stdout='')
            return mock.patch.object(order_sheet.subprocess, 'run', side_effect=kicad)

        with tmpdir() as tmp, mock.patch.object(order_sheet, 'kicad_cli', return_value='kicad-cli'):
            write_pro(tmp, 'x', ('x.kicad_sch', 'x', 'Main'), ('two.kicad_sch', 'id2', 'Second'))
            write_sheet(tmp, 'x', symbol(('x', '/x', 'U1', 1)), sheet('a', 'A', 'new.kicad_sch'))
            write_sheet(tmp, 'new', symbol(('x', '/x/a', 'U1', 2)), symbol(('y', '/y', 'U1'), ('x', '/x/a', 'C1')),
                        symbol(('x', '/x/a', '#PWR01')), sheet('b', 'B', 'power.kicad_sch'))
            write_sheet(tmp, 'power', symbol(('x', '/x/a/b', '#PWR02')))
            write_sheet(tmp, 'two', symbol(('x', '/id2', 'R1')), sheet('c', 'C', 'low.kicad_sch'))
            write_sheet(tmp, 'low', symbol(('x', '/id2/c', 'R2')), symbol(('x', '/id2/c', 'R3')))
            with netlist('U1', 'C1', 'R1', 'R2', 'R3'):
                self.assertEqual([c['ref'] for c in order_sheet.components(tmp)], ['U1', 'C1', 'R1', 'R2', 'R3'])
            # U1 has a unit on another sheet too, and in another project C1 is a U1
            for refs, said in ((('U1', 'R1', 'R2', 'R3'), 'C1 of new.kicad_sch'),
                               (('U1', 'C1', 'R1'), 'R2, R3 of low.kicad_sch'),
                               (('U1', 'R1'), 'C1 of new.kicad_sch; R2, R3 of low.kicad_sch')):
                with netlist(*refs), self.assertRaises(RuntimeError) as ctx:
                    order_sheet.components(tmp)
                self.assertEqual(str(ctx.exception), 'kicad-cli left out parts of %s: %s. A newer KiCad is needed, or '
                                 'the file is damaged' % (os.path.join(tmp, 'x.kicad_sch'), said))
            os.remove(os.path.join(tmp, 'power.kicad_sch'))                   # kicad-cli passes over this one as well
            with netlist('U1', 'C1', 'R1', 'R2', 'R3'), self.assertRaises(OSError) as ctx:
                order_sheet.components(tmp)
            self.assertIn('power.kicad_sch', str(ctx.exception))

    def test_components_needs_one_project_in_the_folder(self):
        with tmpdir() as tmp:
            with self.assertRaises(RuntimeError) as ctx:
                order_sheet.components(tmp, 'hw/none')
            self.assertEqual(str(ctx.exception), 'hw/none: one .kicad_pro expected, 0 found')


@unittest.skipIf(openpyxl is None, 'openpyxl not installed')
class WorkbookTest(Case):
    def test_workbook(self):
        self.build_json(written_by='tools/order.sh')
        self.write('catalog.json', {'checked_on': '2026-01-05', 'source': 'Read by hand.', 'parts': {
            'R-1K': {'checked': True, 'price': {'1': 0.1, '10': 0.01}, 'stock': '9,000', 'url': 'https://example.com/r'},
            'LED-R': {'checked': True, 'price': {'1': 0.2}, 'stock': '0 (backorder)'}}})
        code, out, err = run(order_sheet.main, [self.order])
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.splitlines()[-1].startswith('written    '))
        self.assertTrue(out.splitlines()[-1].endswith('order-sheet.xlsx'))
        wb = openpyxl.load_workbook(os.path.join(self.order, 'order-sheet.xlsx'))
        self.assertEqual(wb.sheetnames, ['Summary', 'Parts to buy', 'Main BOM', 'Probe BOM', 'Supplies'])
        summary = [[c.value for c in row] for row in wb['Summary'].iter_rows()]
        self.assertEqual(summary[0][0], 'Component order sheet')
        self.assertRegex(summary[1][0], r'^Written by tools/order\.sh from the schematics and \S*order/\*\.json\. '
                                        r'Edit those, not this file\.$')
        self.assertEqual(summary[4][:3], ['Main', '5 boards', None])
        self.assertEqual(summary[5][:3], ['Probe', '2 probes', 'For the bench.'])
        cells = dict((row[0], row[1:]) for row in summary if row[0])
        self.assertEqual(cells['Part numbers to buy'][0], 7)
        self.assertEqual(cells['Parts cost where a price was read (USD)'][0], 2.3)
        self.assertEqual(cells['Part numbers with no price read'][:2], [5, 'C-100N, R-0R, MCU-1, SENS-1, SMA-1'])
        self.assertEqual(cells['Part numbers with no stock where it was read'][:2], [1, 'LED-R'])
        self.assertEqual(cells['Prices and stock read on'][:2], ['2026-01-05', 'Read by hand.'])
        self.assertIn('A note.', cells)
        buy = wb['Parts to buy']
        self.assertEqual([c.value for c in buy[1]], order_sheet.PARTS_HEAD)
        self.assertEqual(buy.cell(row=buy.max_row, column=11).value, '=SUM(K2:K8)')
        self.assertEqual([c.value for c in wb['Main BOM'][1]], order_sheet.BOM_HEAD)
        main = dict((row[0].value, [c.value for c in row]) for row in wb['Main BOM'].iter_rows(min_row=2))
        self.assertEqual(main['R1, R2'][1:], [2, '1k', 'R-1K', 'Test Parts', 'R_0402_1005Metric', 'yes', 5, 10])
        self.assertEqual(main['U2'][6:], ['yes', 'U2 on 2', 2])
        self.assertEqual(main['J1'][3], None)                                        # no part number: on the BOM sheet,
        self.assertNotIn('TP1', main)                                                # left out of the BOM: not even there

    def test_default_name_of_the_tool(self):
        self.build_json()
        self.assertEqual(run(order_sheet.main, [self.order])[0], 0)
        wb = openpyxl.load_workbook(os.path.join(self.order, 'order-sheet.xlsx'))
        self.assertTrue(wb['Summary']['A2'].value.startswith('Written by kicad-order-sheet from the schematics and '))


class NoOpenpyxlTest(Case):
    def test_csv_files_are_complete_without_openpyxl(self):
        self.build_json()
        with mock.patch.dict('sys.modules', {'openpyxl': None}):
            code, out, err = run(order_sheet.main, [self.order])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.splitlines()[-1], 'note: openpyxl is not installed, so order-sheet.xlsx was not written; '
                                               'the CSV files are complete')
        self.assertEqual(sorted(os.listdir(self.order)), ['build.json', 'parts.csv', 'supplies.csv', 'upload.csv'])


if __name__ == '__main__':
    unittest.main()
