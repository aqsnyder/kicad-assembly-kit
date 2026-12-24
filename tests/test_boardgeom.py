"""The two library modules: sexp (a KiCad file as nested lists) and boardgeom (outline and footprints of a board)."""
import math
import os
import unittest

from kicad_assembly_kit import boardgeom, sexp

from ._util import DEMO, part, tmpdir, write_project


class SexpTest(unittest.TestCase):
    def test_parse(self):
        tree = sexp.parse('(kicad_pcb (version 20260206)\n\t(net "GND") (text "a \\"b\\"\\nc (d)") (at 1.5 -2) (empty))')
        self.assertEqual(tree[0], 'kicad_pcb')
        self.assertEqual(sexp.first(tree, 'version'), ['version', '20260206'])
        self.assertIsInstance(sexp.first(tree, 'version')[1], sexp.Sym)          # unquoted: a number or a keyword
        self.assertNotIsInstance(sexp.first(tree, 'net')[1], sexp.Sym)           # quoted: a text
        self.assertEqual(sexp.first(tree, 'text')[1], 'a "b"\nc (d)')
        self.assertEqual([float(v) for v in sexp.first(tree, 'at')[1:]], [1.5, -2.0])
        self.assertEqual(sexp.first(tree, 'empty'), ['empty'])
        self.assertIsNone(sexp.first(tree, 'nothing'))
        self.assertEqual(sexp.find(sexp.parse('(a (b 1) (c) (b 2) b)'), 'b'), [['b', '1'], ['b', '2']])

    def test_teardrops_of_early_kicad_9(self):
        # it left out the parenthesis before filter_ratio; KiCad reads such a board, and so does this
        pad = '(pad "1" smd (teardrops (max_width 2) (curved_edges no)%sfilter_ratio 0.9) (enabled yes)) (uuid "u"))'
        self.assertEqual(sexp.parse(pad % ''), sexp.parse(pad % ' ('))
        self.assertEqual(sexp.first(sexp.parse(pad % ''), 'uuid'), ['uuid', 'u'])

    def test_unbalanced(self):
        for text in ('(a (b)', '(a) (b)'):
            with self.assertRaises(AssertionError):
                sexp.parse(text)
        with self.assertRaises(IndexError):
            sexp.parse('(a))')


class BoardTest(unittest.TestCase):
    def test_example_board(self):
        b = boardgeom.Board(os.path.join(DEMO, 'demo.kicad_pcb'))
        for got, want in zip(b.bbox + b.size, (100.0, 100.0, 132.0, 122.0, 32.0, 22.0)):     # rounded corners: arcs
            self.assertAlmostEqual(got, want, places=6)
        self.assertEqual(sorted(s[0] for s in b.outline), ['arc'] * 4 + ['line'] * 4)
        self.assertEqual(b.thickness, 1.6)
        self.assertEqual(len(b.footprints), 13)
        by = dict((f.ref, f) for f in b.footprints)
        self.assertEqual((by['U1'].side, by['U2'].side, by['R2'].dnp, by['R1'].dnp), ('top', 'bottom', True, False))
        self.assertEqual((by['D1'].x, by['D1'].y, by['D1'].rot), (125.0, 106.5, 180.0))
        self.assertEqual([(f.ref, f.drill) for f in b.holes()], [('H1', 2.2), ('H2', 2.2)])
        self.assertEqual([f.ref for f in b.connectors()], ['J1'])
        self.assertEqual([f.ref for f in b.connectors(extra=('TP1',))], ['J1', 'TP1'])
        self.assertEqual(b.tabs(), [])
        self.assertIsNone(b.rails())

    def test_rectangle_and_no_outline(self):
        with tmpdir() as tmp:
            p = write_project(tmp, [part('R1', 10, 10, rot=90)], size=(40.0, 30.0))
            b = boardgeom.Board(os.path.join(p, 't.kicad_pcb'))
            self.assertEqual(b.bbox, (0.0, 0.0, 40.0, 30.0))
            self.assertEqual([s[0] for s in b.outline], ['poly'])
            box = b.footprints[0].box                                # no courtyard: the pads, turned with the part
            self.assertEqual([round(v, 3) for v in box], [9.55, 8.75, 10.45, 11.25])
            with open(os.path.join(p, 'bare.kicad_pcb'), 'w', encoding='utf-8') as f:
                f.write('(kicad_pcb (version 20260206))')
            self.assertIsNone(boardgeom.Board(os.path.join(p, 'bare.kicad_pcb')).bbox)

    def test_arc_points(self):
        pts = boardgeom.arc_points((1.0, 0.0), (math.sqrt(0.5), math.sqrt(0.5)), (0.0, 1.0), n=8)
        self.assertEqual(len(pts), 9)
        for x, y in pts:
            self.assertAlmostEqual(math.hypot(x, y), 1.0)
        self.assertAlmostEqual(pts[0][0], 1.0)
        self.assertAlmostEqual(pts[-1][1], 1.0)
        self.assertTrue(all(x >= -1e-9 and y >= -1e-9 for x, y in pts))          # the short way, through the middle
        self.assertEqual(boardgeom.arc_points((0, 0), (1, 1), (2, 2)), [(0, 0), (1, 1), (2, 2)])      # no arc: a line


def shape(text):
    return boardgeom.graphic(sexp.parse(text))


def box(pts):
    return [round(v, 4) for v in (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                                  max(p[1] for p in pts))]


class ShapeTest(unittest.TestCase):
    def test_rounded_rectangle(self):                                        # since KiCad 10
        kind, pts = shape('(gr_rect (start 30 20) (end 10 5) (radius 2) (layer "Edge.Cuts"))')
        self.assertEqual((kind, box(pts)), ('poly', [10, 5, 30, 20]))
        self.assertNotIn((10, 5), pts)
        for x, y in pts:                                                     # on a side, or 2 mm from a corner's centre
            cx, cy = min(max(x, 12), 28), min(max(y, 7), 18)
            self.assertAlmostEqual(math.hypot(x - cx, y - cy), 2.0)
        self.assertEqual(shape('(gr_rect (start 0 0) (end 4 2))')[1], [(0, 0), (4, 0), (4, 2), (0, 2)])
        self.assertEqual(box(shape('(gr_rect (start 0 0) (end 4 2) (radius 9))')[1]), [0, 0, 4, 2])

    def test_ellipse(self):                                                  # since KiCad 11
        kind, pts = shape('(gr_ellipse (center 40 60) (major_radius 9) (minor_radius 4) (rotation_angle 30))')
        dx, dy = math.sqrt(81 * 0.75 + 16 * 0.25), math.sqrt(81 * 0.25 + 16 * 0.75)
        self.assertEqual((kind, box(pts)), ('poly', [round(v, 4) for v in (40 - dx, 60 - dy, 40 + dx, 60 + dy)]))
        self.assertTrue(any(math.hypot(x - 40 - 9 * math.cos(math.radians(30)), y - 64.5) < 1e-6 for x, y in pts))

    def test_part_of_an_ellipse(self):
        text = '(fp_ellipse_arc (center 0 0) (major_radius 9) (minor_radius 4) (rotation_angle %d) (start_angle 300) ' \
               '(end_angle 60))'
        kind, pts = shape(text % 0)                                          # through 0 degrees, not the long way
        self.assertEqual((kind, box(pts)), ('pline', [4.5, -3.4641, 9, 3.4641]))
        for got, want in zip((pts[0], pts[-1]), ((4.5, -3.4641), (4.5, 3.4641))):
            self.assertEqual([round(v, 4) for v in got], list(want))
        self.assertEqual(box(shape(text % 90)[1]), [-3.4641, 4.5, 3.4641, 9])

    def test_polygon_with_an_arc_between_its_corners(self):
        pts = shape('(gr_poly (pts (xy -1 -1) (xy 1 -1) (arc (start 1 0) (mid 0 1) (end -1 0))))')[1]
        self.assertEqual((pts[:2], box(pts)), ([(-1, -1), (1, -1)], [-1, -1, 1, 1]))


class TransformTest(unittest.TestCase):
    """A footprint as KiCad 11 writes it: scaled, then turned, then moved."""
    TEXT = ('(footprint "t:X" (layer "F.Cu") %s (property "Reference" "X1") %s '
            '(pad "1" smd rect (at 2 0 %d) (size 1 3) (layers "F.Cu")) '
            '(pad "" np_thru_hole circle (at 0 1) (size 2 2) (drill 2) (layers "*.Cu")))')

    def footprint(self, place, graphics='', angle=0):
        return boardgeom.Footprint(sexp.parse(self.TEXT % (place, graphics, angle)))

    def test_the_same_place_as_before(self):
        a = self.footprint('(at 100 50 30)')
        b = self.footprint('(transform (translate 100 50) (rotate 30) (scale 1 1))')
        self.assertEqual((a.x, a.y, a.rot, a.scale, a.box, a.drill), (b.x, b.y, b.rot, b.scale, b.box, b.drill))
        self.assertEqual((a.x, a.y, a.rot, a.scale, a.drill), (100.0, 50.0, 30.0, (1.0, 1.0), 2.0))

    def test_equal_scales(self):
        f = self.footprint('(transform (translate 100 50) (rotate 90) (scale 1.5 1.5))',
                           '(fp_circle (center 1 0) (end 3 0) (layer "Edge.Cuts")) '
                           '(fp_arc (start 1 0) (mid 0 1) (end -1 0) (layer "Edge.Cuts"))', angle=90)
        self.assertEqual([round(v, 6) for v in f.place((2, 1))], [101.5, 47.0])
        circle, arc = f.edge if f.edge[0][0] == 'circle' else f.edge[::-1]
        self.assertEqual((circle[0], arc[0], circle[2]), ('circle', 'arc', 3.0))
        self.assertEqual([round(v, 6) for v in circle[1]], [100.0, 48.5])
        self.assertEqual(f.drill, 3.0)
        self.assertEqual([round(v, 6) for v in f.box], [97.75, 44.75, 103.0, 51.5])      # two pads: 4.5 and 3 mm

    def test_unequal_scales(self):
        f = self.footprint('(transform (translate 0 0) (rotate 0) (scale 2 1))',
                           '(fp_circle (center 0 0) (end 1 0) (layer "Edge.Cuts")) '
                           '(fp_arc (start 1 0) (mid 0 1) (end -1 0) (layer "Edge.Cuts")) '
                           '(fp_rect (start 0 0) (end 1 1) (layer "F.CrtYd"))')
        self.assertEqual(sorted((s[0], tuple(box(s[1]))) for s in f.edge),
                         [('pline', (-2, 0, 2, 1)), ('poly', (-2, -1, 2, 1))])
        self.assertEqual(f.box, (0, 0, 2, 1))
        self.assertEqual(f.drill, 3.0)                                       # round: the mean of the two scales
        self.assertEqual(boardgeom.size_scale((2, 1), 0), (2, 1))
        for got, want in ((boardgeom.size_scale((2, 1), 90), (1, 2)), (boardgeom.size_scale((2, 1), 45), (1.5, 1.5))):
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w)
        slot = sexp.parse('(pad "1" thru_hole oval (drill oval 1 1.5 (offset 9 9)))')
        self.assertEqual((boardgeom.drill_size(slot), boardgeom.drill_size(slot, (2, 1))), (1.5, 2.0))
        round_ = sexp.parse('(pad "1" thru_hole oval (drill oval 2))')          # one number: the width and the height
        self.assertEqual(boardgeom.drill_size(round_, (1, 3)), 6.0)

    def test_the_order_of_a_footprints_graphics_does_not_matter(self):
        lines = ['(fp_line (start %s) (end %s) (layer "Edge.Cuts"))' % v for v in (('0 0', '1 0'), ('1 0', '1 2'),
                                                                                  ('1 2', '0 0'))]
        a, b = (self.footprint('(at 0 0 45)', ' '.join(v)).edge for v in (lines, lines[::-1]))
        self.assertEqual(a, b)
        self.assertEqual([s[1][0] for s in a], sorted(s[1][0] for s in a))   # by where they start on the board


if __name__ == '__main__':
    unittest.main()
