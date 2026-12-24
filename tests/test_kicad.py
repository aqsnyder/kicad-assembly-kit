"""The example project and a few small ones through a real kicad-cli. Skipped unless KiCad 9 or newer is
found (KICAD_CLI, PATH or the default install folder); set KAK_SKIP_INTEGRATION=1 to skip it on purpose, or
KAK_REQUIRE_KICAD=1 to have it fail instead of skipping (CI does, in KiCad's own images). The files go to a scratch
folder. kicad-cli only reads the schematic; it leaves a demo.kicad_prl beside it, which .gitignore covers."""
import os
import shutil
import subprocess
import unittest

from kicad_assembly_kit import assembly, order_sheet

from ._util import (DEMO, NETLIST, ORDER, PROJECT, part, read_bytes, read_text, run, symbol, tmpdir, write_pro,
                    write_project, write_sheet)

try:
    import openpyxl
except ImportError:
    openpyxl = None


def find_cli():
    try:
        cli = order_sheet.kicad_cli()
    except RuntimeError:
        return None
    return cli if os.path.isfile(cli) else None


def kicad_major(cli):
    try:
        out = subprocess.run([cli, 'version'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                             timeout=60).stdout
        return int(out.strip().split('.')[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


CLI = find_cli()
REASON = (None if os.environ.get('KAK_REQUIRE_KICAD') else
          'KAK_SKIP_INTEGRATION is set' if os.environ.get('KAK_SKIP_INTEGRATION') else
          'kicad-cli not found' if not CLI else
          'KiCad 9 or newer needed' if kicad_major(CLI) < 9 else None)


@unittest.skipIf(REASON, REASON or '')
class KiCadTest(unittest.TestCase):
    def test_fixture_netlist_is_what_kicad_cli_exports(self):
        # the tests without KiCad read tests/data/demo_netlist.xml; tests/make_netlist_fixture.py writes it again
        self.assertEqual(order_sheet.components(DEMO), order_sheet.read_netlist(NETLIST))

    def test_order_sheet_of_the_example(self):
        with tmpdir() as tmp:
            code, out, err = run(order_sheet.main, [ORDER, '--root', PROJECT, '--out', tmp])
            self.assertEqual((code, err), (0, ''))
            for name in ('parts.csv', 'upload.csv', 'supplies.csv'):
                self.assertEqual(read_bytes(os.path.join(tmp, name)), read_bytes(os.path.join(ORDER, name)), name)
            if openpyxl is not None:
                wb = openpyxl.load_workbook(os.path.join(tmp, 'order-sheet.xlsx'))
                self.assertEqual(wb.sheetnames, ['Summary', 'Parts to buy', 'Demo board BOM', 'Supplies'])
                self.assertEqual(wb['Demo board BOM'].max_row, 9)                    # the header and eight groups

    def test_check_of_the_example(self):
        code, out, err = run(order_sheet.main, [ORDER, '--root', PROJECT, '--check'])
        self.assertEqual((code, err), (0, ''))

    def test_drawings_of_the_board_as_this_kicad_saves_it(self):
        with tmpdir() as tmp:
            folder = os.path.join(tmp, 'demo')
            shutil.copytree(DEMO, folder, ignore=shutil.ignore_patterns('assembly', '*.kicad_prl'))
            if kicad_major(CLI) >= 10:               # KiCad 9 has no upgrade command; the example is in its format
                for kind, name in (('pcb', 'demo.kicad_pcb'), ('sch', 'demo.kicad_sch')):
                    path = os.path.join(folder, name)
                    before = read_bytes(path)
                    subprocess.run([CLI, kind, 'upgrade', '--force', path], check=True, stdout=subprocess.DEVNULL)
                    self.assertNotEqual(read_bytes(path), before)
            files, _ = assembly.build(folder)
            self.assertEqual(len(files), 4)
            for path, text in files.items():
                name = os.path.basename(path)
                self.assertEqual(text.encode('utf-8'), read_bytes(os.path.join(DEMO, 'assembly', name)), name)

    def test_a_sheet_saved_by_a_newer_kicad(self):
        # kicad-cli leaves the sheet out and reports success. U1 has a unit on each of the two sheets
        with tmpdir() as tmp:
            write_project(tmp, [part('U1', 10, 10), part('U2', 20, 10, sheet='Low'), part('R1', 30, 10, sheet='Low')],
                          kicad=9)
            path = os.path.join(tmp, 'low.kicad_sch')
            text = read_text(path).replace('(reference "U2") (unit 1)', '(reference "U1") (unit 2)')
            for version, saved_by in (('20250114', '9.0'), ('20991231', '99.0')):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text.replace('(version 20250114) (generator "test")',
                                         '(version %s) (generator "test") (generator_version "%s")' % (version, saved_by)))
                if saved_by == '9.0':
                    self.assertEqual({c['ref'] for c in order_sheet.components(tmp)}, {'U1', 'R1'})
            with self.assertRaises(RuntimeError) as ctx:
                order_sheet.components(tmp)
            self.assertIn('t.kicad_sch: R1 of low.kicad_sch. A newer KiCad is needed', str(ctx.exception))

    def test_several_sheets_at_the_top(self):
        with tmpdir() as tmp:
            write_sheet(tmp, 't', '(lib_symbols (symbol "t:X"))', symbol(('t', '/t', 'R1')))
            write_sheet(tmp, 'two', '(lib_symbols (symbol "t:X"))', symbol(('t', '/id2', 'R2')))
            write_pro(tmp, 't', ('t.kicad_sch', 't', 'Main'), ('two.kicad_sch', 'id2', 'Second'))
            if kicad_major(CLI) >= 10:
                self.assertEqual({c['ref'] for c in order_sheet.components(tmp)}, {'R1', 'R2'})
                return
            with self.assertRaises(RuntimeError) as ctx:                             # KiCad 9 reads the first one only
                order_sheet.components(tmp)
            self.assertIn('t.kicad_sch: R2 of two.kicad_sch. A newer KiCad is needed', str(ctx.exception))

    def test_a_folder_with_no_schematic(self):
        with tmpdir() as tmp:
            with open(os.path.join(tmp, 'x.kicad_pro'), 'w') as f:
                f.write('{}')
            with self.assertRaises(RuntimeError) as ctx:
                order_sheet.components(tmp)
            self.assertIn('no netlist of ', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
