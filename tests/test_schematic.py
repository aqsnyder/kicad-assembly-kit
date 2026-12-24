"""The parts on a schematic's sheets, read from small sheet files. No KiCad needed."""
import io
import os
import shutil
import tempfile
import unittest

from kicad_assembly_kit import schematic

from ._util import sheet, symbol, write_sheet, write_pro


class ReadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kak_test_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write(self, name, *items):
        write_sheet(self.tmp, name, *items)

    def read(self, known=()):
        """['reference at sheet', ...] and the names of the sheets."""
        uses, sheets = schematic.read(os.path.join(self.tmp, 't.kicad_sch'), known)
        return ['%s at %s' % (u.ref, u.sheet or '/') for u in uses], sheets

    def test_a_sheet_file_that_is_used_twice(self):
        # another project uses the file too, and its references are not this project's
        self.write('t', symbol(('t', '/t', 'R1')), sheet('a', 'A', 'mid.kicad_sch'), sheet('b', 'B', 'mid.kicad_sch'))
        self.write('mid', symbol(('other', '/o/x', 'R9'), ('t', '/t/a', 'R2'), ('t', '/t/b', 'R3')),
                   symbol(('t', '/t/a', '#PWR01'), ('t', '/t/b', '#PWR02')), sheet('c', 'C', 'low.kicad_sch'))
        self.write('low', symbol(('t', '/t/b/c', 'C2'), ('t', '/t/a/c', 'C1')))
        self.assertEqual(self.read(), (['R1 at /', 'R2 at A', 'C1 at C', 'R3 at B', 'C2 at C'], ['A', 'C', 'B']))

    def test_a_part_with_no_reference_for_its_place(self):
        # KiCad 10 and 11 take the project's first one, KiCad 9 the first: the netlist says which it was
        self.write('t', sheet('a', 'A', 'low.kicad_sch'))
        self.write('low', symbol(('other', '/o', 'R77'), ('t', '/old', 'R78')), symbol(text='R5'))
        self.assertEqual(self.read()[0], ['R78 at A', 'R5 at A'])
        self.assertEqual(self.read({'R77', 'R5'})[0], ['R77 at A', 'R5 at A'])
        self.write('low', symbol(('t', '/old', 'R1'), ('before', '/t/a', 'R2'), ('t', '/t/a', 'R3')))
        self.assertEqual(self.read({'R1', 'R2'})[0], ['R3 at A'])           # of two for the place KiCad takes the last

    def test_several_sheets_at_the_top(self):
        self.write('t', symbol(('t', '/t', 'R1')))
        self.write('two', symbol(('t', '/id2', 'R2')), sheet('a', 'A', 'low.kicad_sch'))
        self.write('low', symbol(('t', '/id2/a', 'R3')))
        self.assertEqual(self.read(), (['R1 at /'], []))
        write_pro(self.tmp, 't', ('t.kicad_sch', '', 'Main'), ('two.kicad_sch', 'id2', 'Second'))
        self.assertEqual(self.read(), (['R1 at Main', 'R2 at Second', 'R3 at A'], ['Main', 'Second', 'A']))
        write_pro(self.tmp, 't', ('t.kicad_sch', 't', 'Main'))       # one sheet at the top is the root
        self.assertEqual(self.read(), (['R1 at /'], []))

    def test_reference_suffixes(self):
        # KiCad 11: the netlist has R1_A for an R1 on a sheet with the suffix _A. A part with units on several sheets
        # has the lowest suffix of them, and without the project's setting there are none
        def suffix(text):
            return '(property "Reference Suffix" "%s") (property "CH" "7")' % text
        self.write('t', symbol(('t', '/t', 'U1')), sheet('a', 'A', 'low.kicad_sch', suffix('_B')),
                   sheet('b', 'B', 'low.kicad_sch', suffix('_A${CH}')))
        self.write('low', symbol(('t', '/t/a', 'R1'), ('t', '/t/b', 'R1_A7')),
                   symbol(('t', '/t/a', 'U2', 1), ('t', '/t/b', 'U2', 2)))
        write_pro(self.tmp, 't', reused_sheet_suffixes=True)
        self.assertEqual(self.read()[0], ['U1 at /', 'R1_B at A', 'U2_A7 at A', 'R1_A7 at B', 'U2_A7 at B'])
        write_pro(self.tmp, 't')
        self.assertEqual(self.read({'U1', 'U2', 'R1'})[0], ['U1 at /', 'R1 at A', 'U2 at A', 'R1 at B', 'U2 at B'])

    def test_names_of_sheet_files(self):
        write_pro(self.tmp, 't', text_variables={'DIR': 'sub'})
        self.write('t', sheet('a', 'A', '${DIR}/low.kicad_sch'), sheet('b', 'B', '${PROJECTNAME}_b.kicad_sch'),
                   sheet('c', 'C', 'sub\\\\low.kicad_sch'))
        os.mkdir(os.path.join(self.tmp, 'sub'))
        self.write(os.path.join('sub', 'low'), symbol(('t', '/t/a', 'R1'), ('t', '/t/c', 'R3')))
        self.write('t_b', symbol(('t', '/t/b', 'R2')))
        self.assertEqual(self.read()[0], ['R1 at A', 'R2 at B', 'R3 at C'])

    def test_power_symbols_are_no_parts(self):
        # KiCad 9 leaves one out of the netlist whatever its reference, 10 and 11 only if it starts with a #
        power = '(lib_symbols (symbol "t:X" (power) (property "Reference" "PWR")))'
        self.write('t', power, symbol(('t', '/t', 'PWR1')), symbol(('t', '/t', '#PWR02')))
        self.assertEqual(self.read()[0], [])
        self.assertEqual(self.read({'PWR1'})[0], ['PWR1 at /'])

    def test_sheets_of_kicad_6(self):
        self.write('t', '(sheet (uuid "a") (property "Sheet name" "A") (property "Sheet file" "low.kicad_sch"))',
                   '(symbol_instances (path "/id-R" (reference "R1") (unit 1))',
                   '(path "/a/id-C" (reference "C1") (unit 1)))', symbol(text='R'))
        self.write('low', symbol(text='C'))
        self.assertEqual(self.read(), (['R1 at /', 'C1 at A'], ['A']))

    def test_what_is_no_schematic(self):
        self.write('t', sheet('a', 'A', 'low.kicad_sch'))
        with self.assertRaises(OSError):
            self.read()
        for text in ('', '(kicad_sch (symbol', '(kicad_sch))', '(kicad_sch (symbol (property "Reference")))'):
            with io.open(os.path.join(self.tmp, 'low.kicad_sch'), 'w') as f:
                f.write(text)
            with self.assertRaises(RuntimeError) as ctx:
                self.read()
            self.assertIn('low.kicad_sch cannot be read as a KiCad schematic', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
