"""kicad-assembly on small synthetic projects: the settings, the command line, the checks that stop a run."""
import json
import os
import re
import unittest

from kicad_assembly_kit import assembly, sexp

from ._util import part, read_text, run, tmpdir, tree_bytes, write_pro, write_project

LED = dict(value='RED', mpn='T-LED-R', lib='t:LED_0603_1608Metric', pins={'1': 'K', '2': 'A'})
CAP = dict(value='1u', mpn='T-C-1U0', lib='t:C_0603_1608Metric')
TINY = (('1', -0.3, 0.0, 0.3, 0.35), ('2', 0.3, 0.0, 0.3, 0.35))


def basic():
    return [part('R1', 10, 10), part('R2', 16, 10), part('C1', 22, 10, **CAP), part('D1', 28, 10, **LED),
            part('R3', 10, 16, dnp=True), part('C2', 16, 16, side='bottom', **CAP),
            part('TP1', 30, 20, value='VDD', mpn='', no_bom=True, lib='t:TestPoint', pads=(('1', 0, 0, 1, 1),)),
            part('FID1', 36, 26, value='Fiducial', mpn='', board_only=True, in_sch=False, lib='t:Fiducial',
                 pads=(('', 0, 0, 1, 1),))]


class Case(unittest.TestCase):
    def setUp(self):
        ctx = tmpdir()
        self.tmp = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def project(self, parts=None, name='t', settings=None, folder=None, **kw):
        return write_project(os.path.join(self.tmp, folder or name), basic() if parts is None else parts, name=name,
                             settings=settings, **kw)

    def fails(self, args, *said):
        """The run stops with exit 2 and one line that holds every text in said; nothing is written."""
        before = tree_bytes(self.tmp)
        code, out, err = run(assembly.main, args)
        self.assertEqual(code, 2, out + err)
        self.assertTrue(err.startswith('ERROR: ') and err.count('\n') == 1, err)
        for text in said:
            self.assertIn(text, err)
        self.assertEqual(tree_bytes(self.tmp), before)
        return err

    def pick_list(self, folder, name='t'):
        return read_text(os.path.join(folder, 'assembly', name + '_pick_list.md'))


class OutputTest(Case):
    def test_files_of_a_two_sided_board(self):
        p = self.project()
        code, out, err = run(assembly.main, [p])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(sorted(os.listdir(os.path.join(p, 'assembly'))),
                         ['t_assembly.html', 't_bottom.svg', 't_pick_list.md', 't_top.svg'])
        self.assertEqual(out.splitlines()[-1], 't: 2 drawings at 5:1, 0 detail views, 6 references placed (0 with a '
                                               'leader); 5 fitted, 1 DNP')
        text = self.pick_list(p)
        self.assertIn('# t: pick list\n', text)                      # no title, no text variable: the project's name
        self.assertIn('- The board takes 5 parts.\n', text)
        self.assertIn('| Row | Part number | Value | Package | Side | References | Quantity | Note |\n', text)
        self.assertIn('| 1 | T-C-1U0 | 1u | 0603 | Top, Bottom | C1, C2 | 2 |  |\n', text)      # one body size:
        self.assertIn('| 2 | T-LED-R | RED | 0603 | Top | D1 | 1 |  |\n', text)                  # in reference order
        self.assertIn('| 3 | T-R-1K0 | 1k | 0603 | Top | R1, R2 | 2 |  |\n', text)
        self.assertIn('| R3 | 1k | T-R-1K0 | 0603 | Top |  |\n', text)
        self.assertIn('No part goes on: 1 test point, 1 other footprint.\n', text)
        self.assertTrue(text.rstrip('\n').split('\n\n')[4].endswith('Rows of one body size are in reference order.'))

    def test_a_board_with_one_side_gets_one_drawing(self):
        p = self.project([part('R1', 10, 10), part('R2', 16, 10)])
        self.assertEqual(run(assembly.main, [p])[0], 0)
        self.assertEqual(sorted(os.listdir(os.path.join(p, 'assembly'))),
                         ['t_assembly.html', 't_pick_list.md', 't_top.svg'])

    def test_a_part_past_the_board_edge_is_drawn(self):
        # a USB-C socket: its body and its pads stand well out past the 40 x 30 mm outline
        jack = part('J1', 44, 15, value='USB-C', mpn='T-USB', lib='t:USB_C',
                    pads=(('1', -3, 0, 1, 1), ('2', 3, 0, 1, 1)))
        p = self.project([part('R1', 10, 10), jack])
        code, out, err = run(assembly.main, [p])
        self.assertEqual((code, err), (0, ''))
        self.assertIn('2 references placed', out)

    def test_title_and_revision_come_from_the_project(self):
        p = self.project(text_vars={'BOARD_NAME': 'Sensor head', 'REVISION': 'B2'})
        self.assertEqual(run(assembly.main, [p])[0], 0)
        self.assertIn('# Sensor head, Rev B2: pick list\n', self.pick_list(p))
        self.assertIn('>Sensor head, Rev B2: assembly, top side<', read_text(os.path.join(p, 'assembly', 't_top.svg')))
        q = self.project(name='u', text_vars={'BOARD_NAME': 'Sensor head'}, settings={'title': 'Head, first build'})
        self.assertEqual(run(assembly.main, [q])[0], 0)
        self.assertIn('# Head, first build: pick list\n', self.pick_list(q, 'u'))

    def test_polarity_marks(self):
        prj = assembly.Project(self.project())
        mark = prj.by_ref['D1'].pin1()
        self.assertEqual((mark[0], mark[2]), ('name', 'K'))          # two pads, pins K and A: the pin's name
        self.assertIsNone(prj.by_ref['R1'].pin1())                   # goes on either way round
        svg = assembly.make_drawings(prj)[0].svg()
        self.assertEqual(len(re.findall(r'class="pad p1"', svg)), 2)            # D1's pad 1, and the key's sample
        self.assertIn('>K<', svg)

    def test_a_two_pad_part_with_no_pad_1_stops_the_run(self):
        p = self.project([part('D1', 10, 10, pads=(('A', -0.8, 0, 0.8, 0.9), ('K', 0.8, 0, 0.8, 0.9)),
                               **dict(LED, pins={'A': 'A', 'K': 'K'}))])
        self.fails([p], 'D1 has pads A and K and no pad 1: its polarity cannot be marked')

    def test_small_parts_close_together_get_a_detail_view(self):
        parts = [part('U1', 30, 30, value='IC', mpn='T-IC', lib='t:QFN', body=(4, 4),
                      pads=tuple((str(i + 1), -2.0, -1.5 + i, 0.6, 0.3) for i in range(4)) +
                      tuple((str(i + 5), 2.0, 1.5 - i, 0.6, 0.3) for i in range(4)))]
        parts += [part('C%d' % (i + 1), 26.0, 26.0 + i * 0.55, value='100n', mpn='T-C-100N',
                       lib='t:C_0201_0603Metric', body=(0.6, 0.3), pads=TINY) for i in range(6)]
        p = self.project(parts, size=(90.0, 60.0))
        code, out, err = run(assembly.main, [p])
        self.assertEqual((code, err), (0, ''))
        self.assertIn('1 detail views, 7 references placed', out)
        svg = read_text(os.path.join(p, 'assembly', 't_top.svg'))
        self.assertEqual(re.findall(r'data-kind="(\w+)"', svg), ['main', 'detail'])
        self.assertIn('Drawn again, enlarged, as that detail', svg)
        self.assertIn('| 1 | T-C-100N | 100n | 0201 | Top | C1-C6 | 6 |  |\n', self.pick_list(p))

    def test_a_run_is_reproducible(self):
        p = self.project(settings={'options': [{'name': 'LED', 'refs': ['D1']}]})
        self.assertEqual(run(assembly.main, [p])[0], 0)
        first = tree_bytes(os.path.join(p, 'assembly'))
        code, out, err = run(assembly.main, [p])
        self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['unchanged'] * 4)
        self.assertEqual(tree_bytes(os.path.join(p, 'assembly')), first)
        for data in first.values():
            self.assertNotIn(b'\r', data)
            self.assertNotIn(self.tmp.encode('utf-8'), data)


class KiCadVersionTest(Case):
    """The same board as KiCad 9, 10 and 11 write it gives the same files."""
    PARTS = (part('R1', 10, 10, rot=30), part('C1', 22, 10, rot=-90, **CAP), part('D1', 28, 10, rot=180, **LED),
             part('J1', 12, 20, value='Pins', mpn='T-PINS', lib='t:Pins', tht=True, body=(8, 2.5), rot=90,
                  pads=tuple((str(i + 1), -2.54 + 2.54 * i, 0, 1.7, 1.7) for i in range(3))),
             part('C2', 24, 20, side='bottom', rot=45, **CAP), part('R2', 32, 20, dnp=True))

    def files(self, parts, folder, **kw):
        return assembly.build(self.project(parts, folder=folder, **kw))

    def test_the_three_formats(self):
        out = [self.files(self.PARTS, 'k%d' % v, kicad=v) for v in (9, 10, 11)]
        texts = [list(files.values()) for files, said in out]
        self.assertEqual(len(texts[0]), 4)
        self.assertEqual(texts[0], texts[1])
        self.assertEqual(texts[1], texts[2])

    def test_the_order_a_board_was_saved_in(self):
        lines = ['(fp_line (start %s) (end %s) (layer "F.Fab"))' % v for v in (
            ('-0.8 -0.4', '0.8 -0.4'), ('0.8 -0.4', '0.8 0.4'), ('0.8 0.4', '-0.8 0.4'), ('-0.8 0.4', '-0.8 -0.4'))]
        texts = []
        for i, some in enumerate((lines, lines[::-1], lines[2:] + lines[:2])):
            p = self.project([part('R1', 10, 10, rot=30)], folder='o%d' % i)
            pcb = os.path.join(p, 't.kicad_pcb')
            text = read_text(pcb).replace('(fp_rect (start -0.8 -0.4) (end 0.8 0.4) (layer "F.Fab"))', ' '.join(some))
            self.assertIn('fp_line', text)
            with open(pcb, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
            texts.append(list(assembly.build(p)[0].values()))
        self.assertEqual(texts[0], texts[1])
        self.assertEqual(texts[0], texts[2])

    def test_a_scaled_footprint(self):
        # a footprint at twice its size is drawn as one that was made twice as large
        big = dict(rot=30, body=(6, 5), pads=(('1', -2, -1, 1, 2), ('2', 2, -1, 1, 2), ('3', 2, 1, 1, 1)))
        half = dict(rot=30, body=(3, 2.5), pads=(('1', -1, -0.5, 0.5, 1), ('2', 1, -0.5, 0.5, 1), ('3', 1, 0.5, 0.5, 0.5)),
                    scale=(2, 2))
        for tht in (False, True):
            a = self.files([part('U1', 20, 15, tht=tht, **half)], 'half', kicad=11)
            b = self.files([part('U1', 20, 15, tht=tht, **big)], 'big', kicad=11)
            self.assertEqual(list(a[0].values()), list(b[0].values()))
            self.assertEqual(a[1], b[1])


class OutlineTest(unittest.TestCase):
    """The lines and arcs of an outline, put together into closed loops."""
    def lines(self, miss):
        """A square of 10 mm whose lines are out of order and in both directions. Each misses the next by `miss`."""
        a, b, c, d = (0, 0), (10, 0), (10, 10), (0, 10)
        return [('line', a, (b[0] - miss, b[1])), ('line', (c[0], c[1] - miss), b), ('line', d, a),
                ('line', c, (d[0] + miss, d[1]))]

    def test_ends_that_nearly_meet_are_joined_as_in_kicad(self):
        for miss in (0, 0.0035, 0.009):
            loops = assembly.chain_loops(self.lines(miss))
            self.assertEqual([len(lp) for lp in loops], [4], miss)
            self.assertAlmostEqual(abs(assembly.poly_area(loops[0])), 100, delta=0.2)

    def test_a_gap_is_no_outline(self):
        self.assertEqual(assembly.chain_loops(self.lines(0.02)), [])

    def test_two_boards_in_one_file(self):
        far = [('line', *((x + 50, y) for x, y in s[1:])) for s in self.lines(0.0035)]
        self.assertEqual(len(assembly.chain_loops(self.lines(0) + far)), 2)


class PadTest(unittest.TestCase):
    def pad(self, text, scale='1 1'):
        fp = assembly.Footprint(sexp.parse(
            '(footprint "t:X" (layer "F.Cu") (transform (translate 10 20) (rotate 0) (scale %s)) '
            '(property "Reference" "X1") %s)' % (scale, text)))
        return fp.pads[0]

    def test_copper_beside_its_hole(self):
        text = '(pad "1" thru_hole rect (at 1 0 90) (size 4 2) (drill 1 (offset 1 0)) (layers "*.Cu"))'
        for scale, k in (('1 1', 1), ('2 2', 2)):
            p = self.pad(text, scale)
            self.assertEqual((p.pos, p.drill), ((10 + k, 20.0), k))          # the hole, and the copper 1 mm up from it
            self.assertEqual([round(v, 6) for v in p.box], [10, 20 - 3 * k, 10 + 2 * k, 20 + k])

    def test_the_shapes_of_a_custom_pad_go_round_the_same_way(self):
        # drawn as one path: a shape that goes round the other way would leave a hole where the two overlap
        p = self.pad('(pad "1" smd custom (at 0 0) (size 1 1) (layers "F.Cu") (options (anchor circle)) (primitives '
                     '(gr_poly (pts (xy 0 0) (xy 0 1) (xy 2 1) (xy 2 0)) (width 0) (fill yes)) '
                     '(gr_poly (pts (xy 0 0) (xy 2 0) (xy 2 -1) (xy 0 -1)) (width 0) (fill yes)) '
                     '(gr_circle (center 2 0) (end 3 0) (width 0) (fill yes))))')
        view = assembly.View('main', 'top', (0, 0, 40, 40), 1)
        way = []
        for s in p.shapes():
            d = view.shape(s)
            pts = [tuple(float(v) for v in q) for q in re.findall(r'(-?[\d.]+) (-?[\d.]+)(?= [LAZ]|$)', d)]
            way.append(assembly.poly_area(pts) > 0)
        self.assertEqual(way, [True] * 4)
        self.assertEqual([round(v, 6) for v in p.box], [9.5, 19.0, 13.0, 21.0])


class SettingsTest(Case):
    def test_options_notes_remarks_and_sides(self):
        p = self.project(settings={
            'sides': ['Front', 'Back'],
            'options': [{'name': 'LED', 'refs': ['D1']}, {'name': 'Bulk', 'refs': ['C2']}],
            'notes': {'R1, R2': 'One per cent.', 'D1': 'Cathode at the black pad.', 'T-C-1U0': 'X7R.',
                      'R3': 'For tuning.'},
            'remarks': ['Wash nothing.', 'See `build.md`.']})
        code, out, err = run(assembly.main, [p])
        self.assertEqual((code, err), (0, ''))
        text = self.pick_list(p)
        self.assertIn('- A plain board takes 3 parts. An option board takes 5: it has every option.\n', text)
        self.assertIn('- LED option, drawn with slanted lines in the body: D1. Leave these off a plain board.\n', text)
        self.assertIn('- Bulk option, drawn with dots in the body: C2. Leave these off a plain board.\n', text)
        self.assertIn('- Wash nothing.\n- See `build.md`.\n', text)
        self.assertIn('The front side comes first, then the back.', text)
        self.assertIn('| 1 | T-C-1U0 | 1u | 0603 | Front, Back | C1; Bulk option: C2 | 1 | 2 | X7R. |\n', text)
        self.assertIn('| 2 | T-LED-R | RED | 0603 | Front | LED option: D1 | 0 | 1 | Cathode at the black pad. |\n', text)
        self.assertIn('| 3 | T-R-1K0 | 1k | 0603 | Front | R1, R2 | 2 | 2 | One per cent. |\n', text)
        self.assertIn('| R3 | 1k | T-R-1K0 | 0603 | Front | For tuning. |\n', text)
        self.assertEqual(sorted(os.listdir(os.path.join(p, 'assembly'))),
                         ['t_assembly.html', 't_bottom.svg', 't_pick_list.md', 't_top.svg'])
        back = read_text(os.path.join(p, 'assembly', 't_bottom.svg'))
        self.assertIn('assembly, back side<', back)
        self.assertIn('Bulk option: on option boards only', back)
        self.assertIn('<code>build.md</code>', read_text(os.path.join(p, 'assembly', 't_assembly.html')))

    def test_a_note_for_some_references_of_a_row_names_them(self):
        p = self.project(settings={'notes': {'R2': 'Thin film.'}})
        self.assertEqual(run(assembly.main, [p])[0], 0)
        self.assertIn('| R1, R2 | 2 | R2: Thin film. |\n', self.pick_list(p))

    def test_written_by_order_note_and_no_part(self):
        p = self.project()
        self.assertEqual(run(assembly.main, [p])[0], 0)
        plain = self.pick_list(p)
        self.assertIn('Written by `kicad-assembly` from the board', plain)
        self.assertIn('. Written by kicad-assembly: do not edit.<', read_text(os.path.join(p, 'assembly', 't_top.svg')))
        q = self.project(name='u', settings={'written_by': 'tools/build_docs.py', 'no_part': {'FID': 'fiducial'},
                                             'order_note': ' The placing order is in the build plan. '})
        self.assertEqual(run(assembly.main, [q])[0], 0)
        text = self.pick_list(q, 'u')
        self.assertIn('Written by `tools/build_docs.py` from the board', text)
        self.assertIn('are in reference order. The placing order is in the build plan.\n', text)
        self.assertIn('No part goes on: 1 test point, 1 fiducial.\n', text)
        top = read_text(os.path.join(q, 'assembly', 'u_top.svg'))
        self.assertIn('. Written by tools/build_docs.py: do not edit.<', top)
        self.assertIn('>No part: test point, fiducial<', top)
        self.assertNotIn('kicad-assembly', top + text + read_text(os.path.join(q, 'assembly', 'u_assembly.html')))
        # nothing else differs: the three settings account for every changed line
        changed = [(a, b) for a, b in zip(plain.replace('`t_', '`u_').replace('# t:', '# u:').split('\n'),
                                          text.split('\n')) if a != b]
        self.assertEqual(len(changed), 3)

    def test_a_built_in_word_can_be_changed(self):
        p = self.project(settings={'no_part': {'TP': 'probe pad'}})
        self.assertEqual(run(assembly.main, [p])[0], 0)
        self.assertIn('No part goes on: 1 probe pad, 1 other footprint.\n', self.pick_list(p))

    def test_drawings_of_a_panel(self):
        parts = []
        for n, (sheet, x0) in enumerate((('A1', 10.0), ('A2', 40.0))):
            parts += [part('R%d' % (n * 10 + 1), x0, 10, sheet=sheet), part('C%d' % (n * 10 + 1), x0 + 4, 10, sheet=sheet,
                                                                             **CAP),
                      part('D%d' % (n * 10 + 1), x0, 14, sheet=sheet, side='bottom', **LED)]
        parts += [part('R21', 70, 10, sheet='B', value='10k', mpn='T-R-10K'), part('R22', 74, 10, sheet='B', dnp=True)]
        p = self.project(parts, size=(90.0, 30.0), settings={
            'drawings': [{'file': 'unit_a', 'title': 'Unit A', 'sheets': ['A1', 'A2']},
                         {'file': 'unit_b', 'sheets': ['B']}]})
        code, out, err = run(assembly.main, [p])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(sorted(os.listdir(os.path.join(p, 'assembly'))),
                         ['t_assembly.html', 't_pick_list.md', 'unit_a.svg', 'unit_b.svg'])
        a = read_text(os.path.join(p, 'assembly', 'unit_a.svg'))
        self.assertEqual(re.findall(r'data-kind="(\w+)"', a), ['main', 'main', 'locator'])      # both sides, overview
        self.assertIn('data-ref="R1"', a)
        self.assertNotIn('data-ref="R21"', a)
        text = self.pick_list(p)
        self.assertIn('- The panel takes 7 parts on 4 part numbers. The table at the end counts them.\n', text)
        self.assertIn('Drawing: `unit_a.svg`. Two on the panel: A1 and A2. Each takes 3 parts.\n', text)
        self.assertIn('A2 is the same design with references 10 higher: C11 for C1.\n', text)
        self.assertIn('| 1 | T-C-1U0 | 1u | 0603 | Top | C1 (A2: C11) | 1 |  |\n', text)
        self.assertIn('## unit_b\n', text)                           # no title: the file's name
        self.assertIn('Each takes 1 part; 1 place stays empty.\n', text)
        self.assertIn('| Part number | Value | Package | Unit A (x2) | unit_b | Panel |\n', text)
        self.assertIn('| T-R-1K0 | 1k | 0603 | 1 |  | 2 |\n', text)
        # A1 and A2 can also be two uses of one sheet file: the same drawings and list
        for name in ('a1', 't'):
            path = os.path.join(p, name + '.kicad_sch')
            text = re.sub(r'\(path "/root/u-A1" \(reference "(\w)(\d)"\) \(unit 1\)\)', r'\g<0>'
                          r' (path "/root/u-A2" (reference "\g<1>1\2") (unit 1))', read_text(path))
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text.replace('a2.kicad_sch', 'a1.kicad_sch'))
        os.remove(os.path.join(p, 'a2.kicad_sch'))
        self.assertEqual(run(assembly.main, [p, '--check'])[::2], (0, ''))

    def test_several_sheets_at_the_top(self):
        # a project of KiCad 10 or 11 can have them; a drawing can be of one of them, by its name
        p = self.project([part('R1', 10, 10), part('R2', 20, 10, sheet='B')], settings={
            'drawings': [{'file': 'one', 'sheets': ['Main']}, {'file': 'two', 'sheets': ['Second']}]})
        write_pro(p, 't', ('t.kicad_sch', 'root', 'Main'), ('b.kicad_sch', 'id2', 'Second'))
        for name, old, new in (('t', '(sheet ', '(no_sheet '), ('b', '"/root/u-B"', '"/id2"')):
            path = os.path.join(p, name + '.kicad_sch')
            text = read_text(path)
            self.assertIn(old, text)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text.replace(old, new))
        self.assertEqual(run(assembly.main, [p])[::2], (0, ''))
        for name, ref in (('one', 'R1'), ('two', 'R2')):
            svg = read_text(os.path.join(p, 'assembly', name + '.svg'))
            self.assertEqual(set(re.findall(r'data-ref="(\w+)"', svg)), {ref})

    def test_a_part_on_no_drawing_stops_the_run(self):
        p = self.project([part('R1', 10, 10, sheet='A'), part('R2', 20, 10, sheet='B')],
                         settings={'drawings': [{'file': 'a', 'sheets': ['A']}]})
        self.fails([p], 'on none of the drawings in assembly.json: R2')

    def test_page(self):
        # more small parts than an A4 page has room to name; the page after it is A4 again
        parts = [part('R%d' % (100 + 40 * j + i), 4 + 2.2 * i, 4 + 1.5 * j, lib='t:R_0402_1005Metric', pads=TINY)
                 for j in range(16) for i in range(40)]
        self.fails([self.project(parts, size=(96.0, 32.0))], 'the drawings fit an A4 page at no scale')
        p = self.project(parts, name='u', size=(96.0, 32.0), settings={'page': 'A2'})
        code, out, err = run(assembly.main, [p, self.project(name='v')])
        self.assertEqual((code, err), (0, ''))
        self.assertIn('width="594mm" height="420mm"', read_text(os.path.join(p, 'assembly', 'u_top.svg')))
        self.assertIn('@page{size:A2 landscape', read_text(os.path.join(p, 'assembly', 'u_assembly.html')))
        self.assertIn('width="297mm" height="210mm"', read_text(os.path.join(self.tmp, 'v', 'assembly', 'v_top.svg')))

    def test_settings_that_stop_the_run(self):
        five = [{'name': 'O%d' % i, 'refs': []} for i in range(5)]
        for settings, said in (
                ({'colour': 'red'}, 't/assembly.json: unknown key colour (known: title, sides, options, notes, '
                                    'remarks, drawings, order_note, no_part, page, written_by)'),
                ({'page': 'A5'}, 't/assembly.json: "page" is "A5", not A2, A3, A4'),
                ('{"title": ', 't/assembly.json is not valid JSON'),
                ('[]', 't/assembly.json must hold one object'),
                ({'sides': ['Top']}, '"sides" takes two names'),
                ({'title': 3}, '"title" takes a text'),
                ({'written_by': ['x']}, '"written_by" takes a text'),
                ({'order_note': 1}, '"order_note" takes a text'),
                ({'remarks': 'one line'}, '"remarks" takes a list of lines'),
                ({'notes': ['R1']}, '"notes" takes references or part numbers'),
                ({'no_part': {'E1': 'pad'}}, '"no_part" names "E1", which is not a reference prefix'),
                ({'no_part': {'E': ''}}, '"no_part" takes reference prefixes and what each is called'),
                ({'options': five}, 'at most 4 options'),
                ({'options': [{'name': 'X'}]}, 'an option needs "name" and "refs"'),
                ({'options': [{'name': 'X', 'refs': ['R9']}]}, 'option X names R9, which the board does not have'),
                ({'options': [{'name': 'X', 'refs': ['R3']}]}, 'option X names R3, which is DNP'),
                ({'options': [{'name': 'X', 'refs': ['TP1']}]}, 'option X names TP1, which is not a part'),
                ({'options': [{'name': 'X', 'refs': ['R1']}, {'name': 'Y', 'refs': ['R1']}]},
                 'R1 is in the options X and Y'),
                ({'notes': {'R1, R9': 'x'}}, '"notes" names R9, which is neither a reference nor a part number'),
                ({'drawings': [{'file': 'a'}]}, 'a drawing needs "file" and "sheets"'),
                ({'drawings': [{'file': 'a b', 'sheets': ['A']}]}, 'may hold letters, digits, - and _ only'),
                ({'drawings': [{'file': 'a', 'sheets': ['A']}]}, 'names the sheet A, which the schematic does not have')):
            with self.subTest(settings=settings):
                self.fails([self.project(settings=settings)], said)


class SharedSettingsTest(Case):
    def shared(self, data):
        path = os.path.join(self.tmp, 'shared.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def test_every_board_gets_them_and_its_own_file_wins(self):
        a = self.project(name='a')
        b = self.project(name='b', settings={'written_by': 'make docs', 'remarks': ['Only b.']})
        shared = self.shared({'written_by': 'tools/assembly.sh', 'sides': ['Front', 'Back'], 'remarks': ['Both.']})
        code, out, err = run(assembly.main, [a, b, '--settings', shared])
        self.assertEqual((code, err), (0, ''))
        ta, tb = self.pick_list(a, 'a'), self.pick_list(b, 'b')
        self.assertIn('Written by `tools/assembly.sh` from the board', ta)
        self.assertIn('Written by `make docs` from the board', tb)
        self.assertIn('- Both.\n', ta)
        self.assertIn('- Only b.\n', tb)
        self.assertNotIn('- Both.\n', tb)                             # a key is replaced whole, not merged
        for text in (ta, tb):
            self.assertIn('The front side comes first, then the back.', text)

    def test_a_message_names_the_file_a_setting_came_from(self):
        a = self.project(name='a')
        shared = self.shared({'options': [{'name': 'X', 'refs': ['R9']}]})
        err = self.fails([a, '--settings', shared], 'option X names R9, which the board does not have')
        self.assertIn('shared.json (for a): option X', err)
        b = self.project(name='b', settings={'options': [{'name': 'Y', 'refs': ['R8']}]})
        self.assertIn('b/assembly.json: option Y', self.fails([b, '--settings', shared]))

    def test_a_settings_file_that_cannot_be_used(self):
        a = self.project(name='a')
        self.fails([a, '--settings', os.path.join(self.tmp, 'none.json')], 'the settings file', 'does not exist')
        self.fails([a, '--settings', self.shared('{')], 'shared.json is not valid JSON')
        self.fails([a, '--settings', self.shared({'colour': 1})], 'shared.json: unknown key colour')


class CommandLineTest(Case):
    def test_usage_errors(self):
        p = self.project()
        for args, said in (([], 'no board folder given'), ([p, '--chekc'], 'unknown option --chekc'),
                           ([p, '--out'], '--out needs a value'), ([p, '--out', '--check'], '--out needs a value'),
                           ([p, '--check', '--check'], '--check is given twice')):
            with self.subTest(args=args):
                err = self.fails(args, said)
                self.assertIn('(usage: kicad-assembly PROJECT_DIR... [--check] [--out DIR] [--settings FILE])', err)

    def test_help(self):
        code, out, err = run(assembly.main, ['--help'])
        self.assertEqual((code, err), (0, ''))
        self.assertIn('usage:\n  ' + assembly.USAGE, out)
        for key in assembly.SETTING_KEYS:
            self.assertRegex(out, r'(?m)^  %s\b' % key)

    def test_a_folder_that_is_no_board_folder(self):
        os.makedirs(os.path.join(self.tmp, 'empty'))
        self.fails([os.path.join(self.tmp, 'empty')], 'one .kicad_pro expected, 0 found')
        self.fails([os.path.join(self.tmp, 'missing')], 'one .kicad_pro expected, 0 found')
        p = self.project()
        os.remove(os.path.join(p, 't.kicad_pcb'))
        self.fails([p], 't.kicad_pcb is missing')

    def test_board_and_schematic_must_agree(self):
        for parts, said in (
                ([part('R1', 10, 10, sch={'value': '2k'})], 'R1: value is 1k on the board and 2k in the schematic'),
                ([part('R1', 10, 10, sch={'mpn': ''})], 'R1: part number is T-R-1K0 on the board and empty in the '
                                                        'schematic'),
                ([part('R1', 10, 10, sch={'dnp': True})], 'R1: DNP flag is False on the board and True in the '
                                                          'schematic'),
                ([part('R1', 10, 10), part('R2', 20, 10, in_sch=False)], 'R2 is on the board and not in the schematic')):
            with self.subTest(said=said):
                self.fails([self.project(parts)], 'board and schematic differ (update the board from the schematic)',
                           said)
        p = self.project([part('R1', 10, 10, value='~', sch={'value': ''}), part('R2', 20, 10)])     # no value: KiCad
        self.assertEqual(run(assembly.main, [p])[0], 0)                                              # writes ~ on the
        self.assertIn('| 1 | T-R-1K0 | 1k | 0603 | Top | R1, R2 | 2 |  |\n', self.pick_list(p))      # board
        svg = read_text(os.path.join(p, 'assembly', 't_top.svg'))
        self.assertEqual(re.findall(r'<title>(R\d.*?)</title>', svg), ['R1, T-R-1K0', 'R2: 1k, T-R-1K0'])
        p = self.project([part('R1', 10, 10), part('R2', 20, 10)])
        pcb = os.path.join(p, 't.kicad_pcb')
        text = read_text(pcb)
        with open(pcb, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text[:text.index('(footprint', text.index('(footprint') + 1)] + ')\n')
        self.fails([p], 'R2 in the schematic and not on the board')
        self.fails([self.project([])], 't.kicad_pcb has no footprints')

    def test_out_writes_each_board_into_its_own_folder(self):
        a, b = self.project(name='a'), self.project(name='b')
        out_dir = os.path.join(self.tmp, 'drawings')
        before = tree_bytes(a), tree_bytes(b)
        code, out, err = run(assembly.main, [a, b, '--out', out_dir])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(sorted(os.listdir(out_dir)), ['a', 'b'])
        self.assertEqual(sorted(os.listdir(os.path.join(out_dir, 'b'))),
                         ['b_assembly.html', 'b_bottom.svg', 'b_pick_list.md', 'b_top.svg'])
        self.assertEqual((tree_bytes(a), tree_bytes(b)), before)     # the board folders are left alone
        # the same bytes as a run into the board folder
        self.assertEqual(run(assembly.main, [a])[0], 0)
        self.assertEqual(tree_bytes(os.path.join(a, 'assembly')), tree_bytes(os.path.join(out_dir, 'a')))

    def test_two_boards_of_one_name_cannot_share_an_out_folder(self):
        a = self.project(name='t', folder='first')
        b = self.project(name='t', folder='second')
        self.fails([a, b, '--out', os.path.join(self.tmp, 'o')], 'two of the boards would write the same file')

    def test_check(self):
        p = self.project(settings={'remarks': ['First.']})
        code, out, err = run(assembly.main, [p, '--check'])
        self.assertEqual(code, 1)
        self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['differs'] * 4)
        self.assertFalse(os.path.exists(os.path.join(p, 'assembly')))
        self.assertEqual(run(assembly.main, [p])[0], 0)
        self.assertEqual(run(assembly.main, [p, '--check'])[0], 0)
        # line ends aside: a checkout that turned them into CRLF is still up to date
        md = os.path.join(p, 'assembly', 't_pick_list.md')
        text = read_text(md)
        with open(md, 'w', encoding='utf-8', newline='') as f:
            f.write(text.replace('\n', '\r\n'))
        self.assertEqual(run(assembly.main, [p, '--check'])[0], 0)
        write_project(p, basic(), settings={'remarks': ['Second.']})
        code, out, err = run(assembly.main, [p, '--check'])
        self.assertEqual(code, 1)
        self.assertEqual([l.split()[0] for l in out.splitlines()[:-1]], ['unchanged', 'unchanged', 'differs', 'differs'])
        self.assertIn('- First.', read_text(md))

    def test_an_error_in_one_board_writes_nothing_for_the_others(self):
        good = self.project(name='good')
        bad = self.project([part('R1', 10, 10, sch={'value': '2k'})], name='bad')
        self.fails([good, bad], 'bad: board and schematic differ')
        self.assertFalse(os.path.exists(os.path.join(good, 'assembly')))


if __name__ == '__main__':
    unittest.main()
