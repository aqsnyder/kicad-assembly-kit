"""The README against the tools' own text and the example's files (no KiCad needed)."""
import json
import os
import re
import unittest

from kicad_assembly_kit import COMMANDS, __version__, assembly, order_sheet, part_lookup

from ._util import DEMO, ORDER, ROOT, read_text


def read(*parts):
    return read_text(os.path.join(ROOT, *parts)).replace('\r\n', '\n')


def section(text, title, level='##'):
    """The body of the section with that heading, up to the next heading of the same level or above."""
    m = re.search(r'^%s %s\n(.*?)(?=^#{1,%d} |\Z)' % (level, re.escape(title), len(level)), text, re.M | re.S)
    if not m:
        raise AssertionError('no section %r' % title)
    return m.group(1)


def json_blocks(text):
    return [json.loads(b) for b in re.findall(r'```json\n(.*?)```', text, re.S)]


def within(shown, real, path=''):
    """Problems that keep `shown` (JSON the README shows) from being a part of `real` (the example's file): an
    object's keys must be there with the same values, a list's items must be among the real list's items."""
    if isinstance(shown, dict) and isinstance(real, dict):
        out = []
        for k, v in shown.items():
            out += ['%s.%s is not in the file' % (path, k)] if k not in real else within(v, real[k], '%s.%s' % (path, k))
        return out
    if isinstance(shown, list) and isinstance(real, list):
        out = []
        for i, v in enumerate(shown):
            if not any(not within(v, r) for r in real):
                out.append('%s[%d] is not in the file' % (path, i))
        return out
    return [] if shown == real else ['%s is %r in the README and %r in the file' % (path, shown, real)]


class ReadmeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = read('README.md')

    def test_command_lines_are_the_tools(self):
        block = re.search(r'```text\n(.*?)```', section(self.text, 'Command line'), re.S).group(1)
        self.assertEqual(block.strip().splitlines(), [assembly.USAGE, order_sheet.USAGE, part_lookup.USAGE])
        table = section(self.text, 'Command line')
        for usage in (assembly.USAGE, order_sheet.USAGE, part_lookup.USAGE):
            for option in re.findall(r'--[a-z-]+', usage):
                self.assertIn('| `%s' % option, table)
        # and each tool's own description starts from the same line
        self.assertIn('usage:\n  %s\n' % assembly.USAGE, assembly.__doc__)
        self.assertIn('usage:\n  %s\n' % order_sheet.USAGE, order_sheet.__doc__)
        self.assertIn('usage:\n  %s\n' % part_lookup.USAGE, part_lookup.__doc__)
        for cmd, mod in COMMANDS:
            self.assertIn('`%s`' % cmd, self.text)
            self.assertIn('%s = "kicad_assembly_kit.%s:main"' % (cmd, mod), read('pyproject.toml'))

    def test_every_setting_of_the_drawings_has_a_row(self):
        rows = re.findall(r'^\| `(\w+)` \|', section(self.text, '`assembly.json`', '###'), re.M)
        self.assertEqual(rows, list(assembly.SETTING_KEYS))
        for key in assembly.SETTING_KEYS:                            # and a line in the tool's own description
            self.assertRegex(assembly.__doc__, r'(?m)^  %s\b' % key)
        built_in = re.search(r'Built in: (.*?)\. The pick list', section(self.text, '`assembly.json`', '###')).group(1)
        self.assertEqual(dict(re.findall(r'`(\w+)` ([a-z -]+?)(?:,|$)', built_in)), dict(assembly.NO_PART))
        self.assertIn('four options at most', self.text)
        self.assertEqual(len(assembly.OPTION_STYLE), 4)
        self.assertIn('(slanted lines, dots, a grid, level lines, in the order of the list',
                      section(self.text, '`assembly.json`', '###'))
        self.assertEqual([assembly.PATTERN_WORD[k] for k, _ in assembly.OPTION_STYLE],
                         ['slanted lines', 'dots', 'a grid', 'level lines'])

    def test_every_setting_of_the_order_sheet_has_a_row(self):
        sec = section(self.text, '`build.json`', '###')
        rows = re.findall(r'^\| `([\w.\[\]]+)` \|', sec, re.M)
        self.assertEqual(rows, ['boards', 'boards[].name', 'boards[].project', 'boards[].units', 'boards[].partial',
                                'boards[].unit', 'boards[].note', 'spares', 'notes', 'written_by',
                                'passive_0201', 'passive', 'other', 'by_prefix', 'dnp_only', 'overrides'])
        self.assertIn('`R`, `C`, `L`, `FB` or `TH`', sec)
        self.assertEqual(order_sheet.PASSIVE, ('R', 'C', 'L', 'FB', 'TH'))
        for word in ('boards', 'spares', 'notes', 'written_by', 'partial', 'units', 'by_prefix', 'dnp_only', 'overrides',
                     'passive_0201'):
            self.assertIn(word, order_sheet.__doc__)
        self.assertIn('Default `order`', self.text)
        self.assertEqual(order_sheet.ORDER_DIR, 'order')

    def test_json_shown_is_part_of_the_example(self):
        for title, path in (('`assembly.json`', os.path.join(DEMO, 'assembly.json')),
                            ('`build.json`', os.path.join(ORDER, 'build.json')),
                            ('`catalog.json`', os.path.join(ORDER, 'catalog.json')),
                            ('`supplies.json`', os.path.join(ORDER, 'supplies.json'))):
            shown, = json_blocks(section(self.text, title, '###'))
            real = json.loads(read_text(path))
            if title == '`catalog.json`':                            # its "source" line is explained, not quoted
                shown = dict(shown, source=real['source'])
            self.assertEqual(within(shown, real), [], title)

    def test_quick_start_output_is_a_real_run(self):
        block = re.search(r'```text\n(.*?)```', section(self.text, 'Quick start'), re.S).group(1)
        files, said = assembly.build(DEMO)
        expect = ['$ kicad-assembly hw/demo'] + ['written    hw/demo/assembly/%s' % os.path.basename(p) for p in files]
        expect += [said, '', '$ kicad-order-sheet'] + ['written    order/%s' % n for n in ('parts.csv', 'upload.csv',
                                                                                         'supplies.csv')]
        self.assertEqual(block.strip().splitlines()[:len(expect)], expect)
        parts = read_text(os.path.join(ORDER, 'parts.csv')).splitlines()[1:]
        self.assertIn('\n%d part numbers to buy; 5.72 USD where a price was read; 1 with no price read; 1 with no stock '
                      'where it was read\n' % len(parts), block)
        for link in re.findall(r'\]\((examples/[^)]+)\)', self.text):
            self.assertTrue(os.path.exists(os.path.join(ROOT, link)), link)
        self.assertIn('src="examples/project/hw/demo/assembly/demo_top.svg"', self.text)

    def test_files_and_columns(self):
        sec = section(self.text, 'What the tools write')
        for name in ('<board>_top.svg', '<board>_bottom.svg', '<board>_pick_list.md', '<board>_assembly.html',
                     'parts.csv', 'upload.csv', 'supplies.csv', 'order-sheet.xlsx'):
            self.assertIn('`%s`' % name, sec)
        self.assertEqual(sorted(os.listdir(os.path.join(DEMO, 'assembly'))),
                         sorted(n.replace('<board>', 'demo') for n in ('<board>_top.svg', '<board>_bottom.svg',
                                                                      '<board>_pick_list.md', '<board>_assembly.html')))
        supplies = section(self.text, '`supplies.json`', '###')
        self.assertIn("the group's `name`, then `item`, `for`, `qty`, `part`, `where`, `price`, `status`,\n"
                      '`checked_on` (default: the file\'s), `note` and `url`', supplies)
        for column in ('Stock', 'Lifecycle', 'Page', 'Note', 'Checked on'):
            self.assertIn(column, order_sheet.PARTS_HEAD)
            self.assertIn('`%s`' % column, section(self.text, '`catalog.json`', '###'))

    def test_digikey_variables_have_a_row(self):
        for name in re.findall(r"'(DIGIKEY_\w+)'", read('kicad_assembly_kit', 'part_lookup.py')):
            self.assertIn('| `%s` |' % name, self.text)
            self.assertIn(name, part_lookup.__doc__)


class ExampleReadmeTest(unittest.TestCase):
    def test_paths_exist(self):
        text = read('examples', 'project', 'README.md')
        base = os.path.join(ROOT, 'examples', 'project')
        for path in ('hw/demo/demo.kicad_pro', 'hw/demo/demo.kicad_sch', 'hw/demo/demo.kicad_pcb',
                     'hw/demo/assembly.json', 'hw/demo/assembly', 'order/build.json', 'order/catalog.json',
                     'order/supplies.json', 'order/parts.csv', 'order/upload.csv', 'order/supplies.csv'):
            self.assertTrue(os.path.exists(os.path.join(base, path)), path)
        self.assertIn('kicad-assembly hw/demo\nkicad-order-sheet\n', text)


RELEASE_HEADING = re.compile(r'^## \[(\d[^\]]*)\]', re.M)     # '## [0.1.0] - ...', not '## [Unreleased]'


class ChangelogTest(unittest.TestCase):
    def test_newest_release_is_this_version(self):
        self.assertEqual(RELEASE_HEADING.findall(read('CHANGELOG.md'))[:1], [__version__])
        self.assertIn('version = "%s"' % __version__, read('pyproject.toml'))


if __name__ == '__main__':
    unittest.main()
