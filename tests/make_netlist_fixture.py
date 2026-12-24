"""Write tests/data/demo_netlist.xml again: the example schematic's netlist as kicad-cli exports it, cut down to
its components (the header holds the date and the path of the checkout, which must not be committed).

    python tests/make_netlist_fixture.py

Needs KiCad: 9, 10 or 11, which give the tools the same parts. Run it after the example schematic changes;
tests/test_kicad.py fails until it is run.
"""
import io
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from kicad_assembly_kit import order_sheet  # noqa: E402

SCH = os.path.join(ROOT, 'examples', 'project', 'hw', 'demo', 'demo.kicad_sch')
OUT = os.path.join(ROOT, 'tests', 'data', 'demo_netlist.xml')


def components_only(xml):
    """The text of a netlist that holds only the <components> of the netlist file xml."""
    tree = ET.parse(xml).getroot()
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<export version="%s">' % tree.get('version', 'E'),
             '  ' + ET.tostring(tree.find('components'), encoding='unicode').strip(), '</export>']
    return '\n'.join(lines) + '\n'


def main():
    tmp = tempfile.mkdtemp(prefix='netlist_fixture_')
    xml = os.path.join(tmp, 'netlist.xml')
    r = subprocess.run([order_sheet.kicad_cli(), 'sch', 'export', 'netlist', '--format', 'kicadxml', '-o', xml, SCH],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    if r.returncode or not os.path.exists(xml):
        print('no netlist: %s' % r.stdout, file=sys.stderr)
        return 1
    if not os.path.isdir(os.path.dirname(OUT)):
        os.makedirs(os.path.dirname(OUT))
    with io.open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(components_only(xml))
    print('written %s: %d components' % (os.path.relpath(OUT, ROOT).replace(os.sep, '/'), len(order_sheet.read_netlist(OUT))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
