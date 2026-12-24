"""Test helpers: the example project's paths, running a command's main(), and a writer of small synthetic KiCad
projects (text the tools can read; only tests/test_kicad.py has a KiCad open a few of them)."""
import contextlib
import io
import json
import os
import shutil
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.join(ROOT, 'examples', 'project')          # the example: a project's top folder
DEMO = os.path.join(PROJECT, 'hw', 'demo')                   # its board folder
ORDER = os.path.join(PROJECT, 'order')                       # its order folder
NETLIST = os.path.join(ROOT, 'tests', 'data', 'demo_netlist.xml')


def read_bytes(path):
    with io.open(path, 'rb') as f:
        return f.read()


def read_text(path):
    with io.open(path, encoding='utf-8', newline='') as f:
        return f.read()


def run(main, args):
    """(exit code, stdout, stderr) of a command's main() with these arguments."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def tmpdir():
    path = tempfile.mkdtemp(prefix='kak_test_')
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def tree_bytes(folder):
    """{relative path: bytes} of every file under a folder."""
    out = {}
    for base, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            out[os.path.relpath(path, folder).replace(os.sep, '/')] = read_bytes(path)
    return out


# ---------------------------------------------------------------- synthetic projects
FORMATS = {9: (20241229, 20250114), 10: (20260206, 20260306), 11: (20261031, 20261130)}   # board, schematic
CHIP_PADS = (('1', -0.8, 0.0, 0.8, 0.9), ('2', 0.8, 0.0, 0.8, 0.9))


def part(ref, x, y, **kw):
    """One part of a synthetic project. Defaults: a fitted 0603 resistor on the top, in the root sheet.

    value, mpn, maker, lib      what the board and the schematic say
    side, rot                   'top' or 'bottom', degrees
    body                        (width, height) of the Fab outline, mm
    pads                        ((number, x, y, width, height), ...) in the footprint's frame
    pins                        {pad number: pin name} of the schematic symbol
    dnp, no_bom, board_only, tht    flags
    sheet                       the schematic sheet's name (None: the root sheet)
    in_sch                      False: on the board only
    scale                       (x, y) of the footprint: KiCad 11 only
    sch                         {field: value} the schematic says differently from the board
    """
    d = dict(ref=ref, x=x, y=y, value='1k', mpn='T-R-1K0', maker='Test Parts', lib='t:R_0603_1608Metric', side='top',
             rot=0, body=(1.6, 0.8), pads=CHIP_PADS, pins=None, dnp=False, no_bom=False, board_only=False, tht=False,
             sheet=None, in_sch=True, sch={}, scale=(1, 1))
    unknown = set(kw) - set(d)
    assert not unknown, unknown
    d.update(kw)
    if d['pins'] is None:
        d['pins'] = dict((p[0], '~') for p in d['pads'])
    return d


def _num(v):
    s = ('%.4f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def _footprint(p, kicad):
    back = p['side'] == 'bottom'
    layer = 'B.' if back else 'F.'
    mx = -1.0 if back else 1.0
    attrs = ['through_hole' if p['tht'] else 'smd']
    attrs += ['board_only'] if p['board_only'] else []
    attrs += ['exclude_from_bom'] if p['no_bom'] or p['board_only'] else []
    attrs += ['dnp'] if p['dnp'] else []
    w, h = p['body']
    at = '(at %s %s %s)' if kicad < 11 else '(transform (translate %s %s) (rotate %s) (scale {} {}))'.format(*p['scale'])
    o = ['(footprint "%s" (layer "%sCu") %s' % (p['lib'], layer, at % (_num(p['x']), _num(p['y']), _num(p['rot']))),
         '(property "Reference" "%s") (property "Value" "%s")' % (p['ref'], p['value']),
         '(property "MPN" "%s") (property "Manufacturer" "%s")' % (p['mpn'], p['maker'] if p['mpn'] else ''),
         '(attr %s)' % ' '.join(attrs),
         '(fp_rect (start %s %s) (end %s %s) (layer "%sFab"))' % (_num(-w / 2), _num(-h / 2), _num(w / 2), _num(h / 2),
                                                                 layer)]
    for num, px, py, pw, ph in p['pads']:
        if p['tht']:
            o.append('(pad "%s" thru_hole %s (at %s %s %s) (size %s %s) (drill %s) (layers "*.Cu" "*.Mask"))' % (
                num, 'rect' if num == '1' else 'oval', _num(mx * px), _num(py), _num(p['rot']), _num(pw), _num(ph),
                _num(min(pw, ph) * 0.6)))
        else:
            o.append('(pad "%s" smd roundrect (at %s %s %s) (size %s %s) (layers "%sCu" "%sPaste" "%sMask") '
                     '(roundrect_rratio 0.25))' % (num, _num(mx * px), _num(py), _num(p['rot']), _num(pw), _num(ph),
                                                    layer, layer, layer))
    return '\n  '.join(o) + ')'


def _symbol(p, name, path):
    s = dict(value=p['value'], mpn=p['mpn'], dnp=p['dnp'], no_bom=p['no_bom'])
    s.update(p['sch'])
    return ('(symbol (lib_id "t:%s") (at 0 0 0) (in_bom %s) (on_board yes) (dnp %s)\n'
            '  (property "Reference" "%s") (property "Value" "%s") (property "MPN" "%s") '
            '(property "Manufacturer" "%s")\n'
            '  (instances (project "%s" (path "%s" (reference "%s") (unit 1)))))'
            % (p['ref'], 'no' if s['no_bom'] else 'yes', 'yes' if s['dnp'] else 'no', p['ref'], s['value'], s['mpn'],
               p['maker'] if s['mpn'] else '', name, path, p['ref']))


def _lib_symbol(p):
    pins = ' '.join('(pin passive line (at 0 0 0) (length 1) (name "%s") (number "%s"))' % (name, num)
                    for num, name in sorted(p['pins'].items()))
    return '(symbol "t:%s" (symbol "%s_1_1" %s))' % (p['ref'], p['ref'], pins)


def _sheet_file(parts, name, path, uid, kicad, extra=''):
    return ('(kicad_sch (version %d) (generator "test") (uuid "%s")\n(lib_symbols %s)\n%s\n%s)\n'
            % (FORMATS[kicad][1], uid, '\n'.join(_lib_symbol(p) for p in parts), '\n'.join(_symbol(p, name, path) for p in parts), extra))


def write_project(folder, parts, name='t', size=(40.0, 30.0), text_vars=None, settings=None, kicad=10):
    """Write <folder>/<name>.kicad_pro, .kicad_pcb and .kicad_sch (and one more schematic file per sheet a part
    names), and assembly.json when settings are given. kicad is the version whose format the board gets. Returns
    the folder."""
    if not os.path.isdir(folder):
        os.makedirs(folder)
    files = {name + '.kicad_pro': json.dumps({'text_variables': text_vars or {}}, indent=2) + '\n'}
    files[name + '.kicad_pcb'] = (
        '(kicad_pcb (version %d) (generator "test")\n(gr_rect (start 0 0) (end %s %s) (layer "Edge.Cuts"))\n%s)\n'
        % (FORMATS[kicad][0], _num(size[0]), _num(size[1]), '\n'.join(_footprint(p, kicad) for p in parts)))
    in_sch = [p for p in parts if p['in_sch']]
    sheets = []
    for p in in_sch:
        if p['sheet'] and p['sheet'] not in sheets:
            sheets.append(p['sheet'])
    refs = ''
    for sh in sheets:
        fname = '%s.kicad_sch' % sh.lower()
        refs += '(sheet (uuid "u-%s") (property "Sheetname" "%s") (property "Sheetfile" "%s"))\n' % (sh, sh, fname)
        files[fname] = _sheet_file([p for p in in_sch if p['sheet'] == sh], name, '/root/u-%s' % sh, 'file-%s' % sh,
                                   kicad)
    files[name + '.kicad_sch'] = _sheet_file([p for p in in_sch if not p['sheet']], name, '/root', 'root', kicad,
                                             refs)
    if settings is not None:
        files['assembly.json'] = settings if isinstance(settings, str) else json.dumps(settings, indent=2) + '\n'
    for fname, text in files.items():
        with io.open(os.path.join(folder, fname), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    return folder


# ---------------------------------------------------------------- single sheet files
def symbol(*uses, **kw):
    """A schematic symbol with nothing but its references: uses is (project, path of sheet ids, reference[, unit]) for
    every place it has. lib: its library symbol; text: the reference written beside it."""
    return '(symbol (lib_id "%s") (uuid "id-%s") (property "Reference" "%s") (instances %s))' % (
        kw.get('lib', 't:X'), kw.get('text', ''), kw.get('text', ''),
        ' '.join('(project "%s" (path "%s" (reference "%s") (unit %s)))' % (tuple(u) + (1,))[:4] for u in uses))


def sheet(uid, name, file, more=''):
    """The symbol of a sheet, as it is drawn on the sheet above it."""
    return ('(sheet (uuid "%s") (property "Sheetname" "%s") (property "Sheetfile" "%s") %s)' % (uid, name, file, more))


def write_sheet(folder, name, *items):
    """Write <folder>/<name>.kicad_sch with these items. The id of the file is its name."""
    with io.open(os.path.join(folder, name + '.kicad_sch'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('(kicad_sch (version 20250114) (generator "test") (uuid "%s") %s)\n' % (name, '\n'.join(items)))


def write_pro(folder, name, *tops, **settings):
    """Write <folder>/<name>.kicad_pro. tops: (file, id, name) of the sheets at the top; settings: text_variables, and
    reused_sheet_suffixes of KiCad 11."""
    pro = {'schematic': {'top_level_sheets': [dict(zip(('filename', 'uuid', 'name'), top)) for top in tops],
                         'annotation': {'reused_sheet_suffixes': settings.get('reused_sheet_suffixes', False)}},
           'text_variables': settings.get('text_variables', {})}
    with io.open(os.path.join(folder, name + '.kicad_pro'), 'w', encoding='utf-8') as f:
        f.write(json.dumps(pro))
