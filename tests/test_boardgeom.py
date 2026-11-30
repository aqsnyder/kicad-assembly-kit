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


if __name__ == '__main__':
    unittest.main()
