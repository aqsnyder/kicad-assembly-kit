"""The order sheet on the example project through a real kicad-cli. Skipped unless KiCad 10 is found (KICAD_CLI,
PATH or the default install folder); set KAK_SKIP_INTEGRATION=1 to skip it on purpose. The files go to a scratch
folder. kicad-cli only reads the schematic; it leaves a demo.kicad_prl beside it, which .gitignore covers."""
import os
import subprocess
import unittest

from kicad_assembly_kit import order_sheet

from ._util import DEMO, NETLIST, ORDER, PROJECT, read_bytes, run, tmpdir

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
REASON = ('KAK_SKIP_INTEGRATION is set' if os.environ.get('KAK_SKIP_INTEGRATION') else
          'kicad-cli not found' if not CLI else
          'KiCad 10 or newer needed' if kicad_major(CLI) < 10 else None)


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

    def test_a_folder_with_no_schematic(self):
        with tmpdir() as tmp:
            with open(os.path.join(tmp, 'x.kicad_pro'), 'w') as f:
                f.write('{}')
            with self.assertRaises(RuntimeError) as ctx:
                order_sheet.components(tmp)
            self.assertIn('no netlist of ', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
