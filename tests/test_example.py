"""Both tools on the example project (examples/project), compared byte for byte with the outputs committed beside
it. No KiCad is needed: the drawings read the board and the schematic as text, and the order sheet gets the
example's netlist from tests/data instead of asking kicad-cli (tests/test_kicad.py asks kicad-cli)."""
import os
import re
import unittest
from unittest import mock

from kicad_assembly_kit import assembly, order_sheet

from ._util import DEMO, NETLIST, ORDER, PROJECT, read_bytes, read_text, run, tmpdir, tree_bytes

ASSEMBLY_FILES = ['demo_assembly.html', 'demo_bottom.svg', 'demo_pick_list.md', 'demo_top.svg']
ORDER_FILES = ['parts.csv', 'supplies.csv', 'upload.csv']


def fixture_netlist(folder, said=None):
    """Stands in for order_sheet.components: the example's components without kicad-cli."""
    assert os.path.normcase(os.path.abspath(folder)) == os.path.normcase(os.path.abspath(DEMO)), folder
    return order_sheet.read_netlist(NETLIST)


class AssemblyExampleTest(unittest.TestCase):
    def test_a_run_writes_the_committed_files(self):
        files, said = assembly.build(DEMO)
        self.assertEqual(sorted(os.path.basename(p) for p in files), ASSEMBLY_FILES)
        self.assertEqual(sorted(os.listdir(os.path.join(DEMO, 'assembly'))), ASSEMBLY_FILES)
        for path, text in files.items():
            self.assertEqual(os.path.dirname(path), os.path.join(DEMO, 'assembly'))
            self.assertEqual(read_bytes(path), text.encode('utf-8'), os.path.basename(path))
        self.assertEqual(said, 'demo: 2 drawings at 6.5:1, 0 detail views, 9 references placed (0 with a leader); '
                               '8 fitted, 1 DNP')

    def test_check_passes_and_writes_nothing(self):
        before = tree_bytes(DEMO)
        code, out, err = run(assembly.main, [DEMO, '--check'])
        self.assertEqual((code, err), (0, ''))
        lines = out.splitlines()
        self.assertEqual([l.split()[0] for l in lines[:-1]], ['unchanged'] * 4)
        self.assertEqual(tree_bytes(DEMO), before)

    def test_a_second_run_writes_the_same_bytes(self):
        with tmpdir() as tmp:
            for n in ('one', 'two'):
                code, out, err = run(assembly.main, [DEMO, '--out', os.path.join(tmp, n)])
                self.assertEqual((code, err), (0, ''))
            one, two = tree_bytes(os.path.join(tmp, 'one')), tree_bytes(os.path.join(tmp, 'two'))
            self.assertEqual(sorted(one), ['demo/' + f for f in ASSEMBLY_FILES])
            self.assertEqual(one, two)
            self.assertEqual(one, dict(('demo/' + k, v) for k, v in tree_bytes(os.path.join(DEMO, 'assembly')).items()))
            # and a run into the same folder says so, and leaves the files as they are
            code, out, err = run(assembly.main, [DEMO, '--out', os.path.join(tmp, 'one')])
            self.assertEqual(code, 0)
            self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['unchanged'] * 4)

    def test_outputs_hold_no_date_path_or_line_end_of_this_machine(self):
        for name, data in tree_bytes(os.path.join(DEMO, 'assembly')).items():
            text = data.decode('utf-8')
            self.assertNotIn('\r', text, name)
            self.assertNotIn(os.path.dirname(PROJECT), text, name)
            self.assertIsNone(re.search(r'20\d\d-\d\d-\d\d', text), name)

    def test_the_example_has_what_it_is_there_to_show(self):
        prj = assembly.Project(DEMO)
        by = prj.by_ref
        self.assertEqual((prj.title, prj.rev), ('Demo board', 'A'))                 # the project's text variables
        self.assertEqual(sorted(f.ref for f in prj.parts if f.side == 'bottom'), ['C2', 'C3', 'U2'])
        self.assertEqual(sorted(f.ref for f in prj.parts if f.side == 'top'), ['C1', 'D1', 'J1', 'R1', 'R2', 'U1'])
        self.assertEqual(by['R2'].kind, 'dnp')                                       # the unfitted part
        self.assertEqual(sorted(f.ref for f in prj.fps if f.option == 0), ['C3', 'U2'])     # the optional group
        mark = by['D1'].pin1()                                                       # the polarized part
        self.assertEqual((mark[0], [p.num for p in mark[1]], mark[2]), ('name', ['1'], 'K'))
        self.assertEqual(by['U1'].pin1()[0], 'dot')
        self.assertIsNone(by['R1'].pin1())
        self.assertTrue(by['J1'].tht)
        self.assertEqual(sorted(f.ref for f in prj.fps if f.kind == 'none'), ['FID1', 'H1', 'H2', 'TP1'])

    def test_pick_list_of_the_example(self):
        text = read_text(os.path.join(DEMO, 'assembly', 'demo_pick_list.md'))
        self.assertIn('# Demo board, Rev A: pick list\n', text)
        self.assertIn('- A plain board takes 6 parts. An option board takes 8: it has every option.\n', text)
        self.assertIn('- Sensor option, drawn with slanted lines in the body: C3, U2. Leave these off a plain board.\n',
                      text)
        self.assertIn('- 1 place stays empty on every board (DNP).\n', text)
        self.assertIn('| Row | Part number | Value | Package | Side | References | Plain board | Option board | Note |\n',
                      text)
        self.assertIn('| 1 | EX-C0603-1U0 | 1uF | 0603 | Top, Bottom | C1, C2 | 2 | 2 | X7R, 16 V. |\n', text)
        self.assertIn('| 6 | EX-C0603-100N | 100nF | 0603 | Bottom | Sensor option: C3 | 0 | 1 |  |\n', text)
        self.assertIn('| R2 | 0R | EX-R0603-0R0 | 0603 | Top | 0 Ω. It bypasses U1: fit it only with U1 removed. |\n',
                      text)
        self.assertIn('No part goes on: 1 test point, 2 mounting holes, 1 fiducial.\n', text)     # "no_part"
        self.assertIn('in reference order. Place the parts in the order of the rows, and J1 last.\n', text)
        # the through-hole part is the last row of its side
        rows = re.findall(r'^\| (\d+) \| \S+ \| \S+ \| \S+ \| (\w+)[^|]* \| ([^|]+) \|', text, re.M)
        self.assertEqual([r[2] for r in rows if r[1] == 'Top'][-1], 'J1')

    def test_drawings_of_the_example(self):
        top = read_text(os.path.join(DEMO, 'assembly', 'demo_top.svg'))
        bottom = read_text(os.path.join(DEMO, 'assembly', 'demo_bottom.svg'))
        self.assertIn('>Demo board, Rev A: assembly, top side<', top)
        self.assertIn('Written by kicad-assembly: do not edit.', top)
        self.assertIn('as seen with the board turned over left to right', bottom)
        for ref in ('C1', 'D1', 'J1', 'R1', 'R2', 'U1', 'TP1', 'H1', 'H2', 'FID1'):
            self.assertIn('data-ref="%s"' % ref, top)
        for ref in ('C2', 'C3', 'U2'):
            self.assertIn('data-ref="%s"' % ref, bottom)
            self.assertNotIn('data-ref="%s"' % ref, top)
        self.assertIn('No part: test point, mounting hole, fiducial', top)           # the key names them
        self.assertIn('Sensor option: on option boards only', bottom)
        self.assertIn('Pins of a part on the other side: solder here', bottom)        # J1's pins

    def test_page_holds_both_drawings_and_the_list(self):
        html = read_text(os.path.join(DEMO, 'assembly', 'demo_assembly.html'))
        self.assertEqual(html.count('<svg'), 2)
        self.assertEqual(re.findall(r'<button type="button" data-name="(\w+)">', html), ['demo_top', 'demo_bottom'])
        self.assertIn('<tr data-refs="C1 C2">', html)
        self.assertIsNone(re.search(r'(?:src|href)="https?:', html))                 # nothing loaded from elsewhere


class OrderExampleTest(unittest.TestCase):
    def run_order(self, *args):
        with mock.patch.object(order_sheet, 'components', fixture_netlist):
            return run(order_sheet.main, [ORDER, '--root', PROJECT] + list(args))

    def test_a_run_writes_the_committed_files(self):
        with tmpdir() as tmp:
            code, out, err = self.run_order('--out', tmp, '--no-xlsx')
            self.assertEqual((code, err), (0, ''))
            self.assertEqual(sorted(os.listdir(tmp)), ORDER_FILES)
            for name in ORDER_FILES:
                self.assertEqual(read_bytes(os.path.join(tmp, name)), read_bytes(os.path.join(ORDER, name)), name)
            self.assertEqual(out.splitlines()[-1], '8 part numbers to buy; 5.72 USD where a price was read; 1 with no '
                                                   'price read; 1 with no stock where it was read')
            again = tree_bytes(tmp)
            code, out, err = self.run_order('--out', tmp, '--no-xlsx')              # a second run: the same bytes
            self.assertEqual(code, 0)
            self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['unchanged'] * 3)
            self.assertEqual(tree_bytes(tmp), again)

    def test_check_passes_and_writes_nothing(self):
        before = tree_bytes(ORDER)
        code, out, err = self.run_order('--check')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['unchanged'] * 3)
        self.assertEqual(tree_bytes(ORDER), before)
        self.assertNotIn('order-sheet.xlsx', before)                                 # its bytes change: not committed

    def test_quantities_of_the_example(self):
        with mock.patch.object(order_sheet, 'components', fixture_netlist):
            cfg, catalog, boms, parts, upload, supply, missing = order_sheet.build(ORDER, PROJECT)
        buy = dict((r[1], (r[5], r[6])) for r in parts)                              # part number: need, buy
        self.assertEqual(buy, {
            'EX-C0603-1U0': (8, 15),          # two places on four boards; a passive: 5 more, in fives
            'EX-C0603-100N': (1, 10),         # "partial": on one board; at least ten of a passive
            'EX-R0603-1K0': (4, 10),
            'EX-R0603-0R0': (0, 5),           # only on a DNP place: "dnp_only"
            'EX-LED-G06': (4, 6),             # "by_prefix" D: two spares
            'EX1133-33': (4, 6),              # "overrides"
            'EX-HDR-103': (4, 5),             # anything else: one spare
            'EX70-A': (1, 2)})
        self.assertEqual(missing, ['EX70-A'])                                        # "checked": false
        row = dict((r[1], r) for r in parts)
        self.assertEqual(row['EX70-A'][9:12], ['', '', 'not checked'])
        self.assertEqual(row['EX-C0603-1U0'][9:11], ['0.0320', '0.48'])              # the break at ten, for fifteen
        self.assertEqual(row['EX-LED-G06'][14], 'No stock on the day it was read.; Substitute: EX-LED-G06B, the same '
                                                'LED in a brighter bin')
        self.assertEqual(row['EX-LED-G06'][13], '2026-11-05')                        # the part's own date
        self.assertEqual(row['EX-HDR-103'][13], '2026-11-02')                        # the catalogue's
        self.assertNotIn('', row)                                                    # TP1 has no part number
        self.assertEqual([r[:2] for r in upload][:2], [['EX-C0603-1U0', 15], ['EX-C0603-100N', 10]])
        self.assertEqual([r[0] for r in supply], ['Boards and stencil', 'Boards and stencil', 'Bench'])
        (board, rows), = boms
        self.assertEqual([r[0] for r in rows], ['C1, C2', 'C3', 'D1', 'J1', 'R1', 'R2', 'U1', 'U2'])
        self.assertEqual(rows[1][7], 'C3 on 1')
        self.assertEqual(rows[5][6:9], ['DNP', '', 0])


if __name__ == '__main__':
    unittest.main()
