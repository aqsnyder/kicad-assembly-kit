"""schematic: the parts on a schematic's sheets, read from the .kicad_sch files without KiCad.

    from kicad_assembly_kit import schematic
    uses, sheets = schematic.read('hw/board/board.kicad_sch')
    uses[0].ref      # the part's reference
    uses[0].file     # the sheet file it is on; .sheet is the sheet's name, '' for the root sheet
    uses[0].node     # its symbol, as sexp reads it; .lib is the library symbol it was made from
    sheets           # the names of the sheets below the root

A sheet file that is used twice gives every part on it twice, each time with the reference it has there. A project of
KiCad 10 or 11 can have several sheets at the top: all of them are read, and then each has its name. Reads the
schematics of KiCad 9, 10 and 11. The files are read, never written.
"""
import collections
import io
import json
import os
import re

from . import sexp as D
from .cli import shown_path


class Use(object):
    """A symbol on a sheet, once for every place of that sheet in the project."""

    def __init__(self, node, lib, file, sheet, suffix, refs, unit):
        self.node, self.lib, self.file, self.sheet = node, lib, file, sheet
        self.suffix, self.unit = suffix, unit
        self.refs = refs                         # what its reference can be, the likeliest first
        self.ref = refs[0]


def _value(node, key, default=''):
    x = D.first(node, key)
    return default if x is None or len(x) < 2 else str(x[1])


def _expand(text, names):
    return re.sub(r'\$\{([^{}]+)\}', lambda m: str(names.get(m.group(1), m.group(0))), text)


def _project(root):
    """What the project file beside the root schematic says: its text variables, its sheets at the top as [(file, id,
    name)], and whether KiCad 11 ends references with the suffix of their sheet. The id is the file's own if empty."""
    path = root[:-len('.kicad_sch')] + '.kicad_pro'
    names = {'PROJECTNAME': os.path.basename(root)[:-len('.kicad_sch')]}
    try:
        pro = json.load(io.open(path, encoding='utf-8'))
        sch = pro.get('schematic') or {}
        tops = [(os.path.normpath(os.path.join(os.path.dirname(root), t['filename'])), t.get('uuid') or '',
                 t.get('name') or '') for t in sch.get('top_level_sheets') or []]
        suffixes = bool((sch.get('annotation') or {}).get('reused_sheet_suffixes'))
        names.update(pro.get('text_variables') or {})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return names, [(root, '', '')], False
    if len(tops) < 2 or root not in [t[0] for t in tops]:
        return names, [(root, '', '')], suffixes
    return names, [(f, uid if uid.strip('0-') else '', name) for f, uid, name in tops], suffixes


def read(root, known=()):
    """(the uses, the names of the sheets) of a schematic. known: the references of its netlist or its board. They
    settle it where the files alone do not say which reference KiCad gives a part."""
    root = os.path.normpath(root)
    project = os.path.basename(root)[:-len('.kicad_sch')]
    names, tops, suffixes = _project(root)
    uses, sheets, trees, old = [], [], {}, {}

    def references(s, place):
        """[(reference, unit)] a symbol can have at a place, given as the ids of the sheets that lead there. Without
        one stored for the place KiCad takes another: 10 and 11 the project's first, 9 the first."""
        found = [(str(p[1]), str(prj[1]), (_value(p, 'reference'), _value(p, 'unit')))
                 for i in D.find(s, 'instances') for prj in D.find(i, 'project') for p in D.find(prj, 'path')]
        return ([r for where, _, r in found if where == place][-1:]
                or old.get('/'.join([''] + place.split('/')[2:] + [_value(s, 'uuid')]))
                or [r for _, prj, r in found if prj == project][:1] + [r for _, _, r in found][:1])

    def sheet_file(path, place, sheet, suffix, given):
        """Take the symbols of a sheet file at one place. Returns the sheets below it, as arguments of walk."""
        if path not in trees:
            trees[path] = D.parse(io.open(path, encoding='utf-8').read())
        tree, below = trees[path], []
        for i in D.find(tree, 'symbol_instances') if path == root else []:         # KiCad 6 kept them in the root
            for p in D.find(i, 'path'):
                old['/' + str(p[1]).strip('/')] = [(_value(p, 'reference'), _value(p, 'unit'))]
        place = place or '/' + _value(tree, 'uuid')
        libs = dict((str(x[1]), x) for x in D.find(D.first(tree, 'lib_symbols') or [], 'symbol'))
        for s in D.find(tree, 'symbol'):
            drawn = dict((str(p[1]), str(p[2])) for p in D.find(s, 'property')).get('Reference', '')
            found = references(s, place) or [(drawn, '1')]
            refs = [r or drawn for r, _ in found]
            if refs[0] and not refs[0].startswith('#'):                              # power symbols and flags have it
                lib = libs.get(_value(s, 'lib_name')) or libs.get(_value(s, 'lib_id'))
                uses.append(Use(s, lib, path, sheet, suffix, refs, found[0][1]))
        for sh in D.find(tree, 'sheet'):
            props = dict((str(p[1]), str(p[2])) for p in D.find(sh, 'property'))
            fields = dict(given, **props)
            file = _expand(props.get('Sheetfile') or props.get('Sheet file', ''), names)     # KiCad 6 had the space
            file = file.replace('\\', '/')
            below.append((os.path.normpath(os.path.join(os.path.dirname(path), file)),
                          '%s/%s' % (place, _value(sh, 'uuid')), props.get('Sheetname') or props.get('Sheet name', ''),
                          suffix + _expand(props.get('Reference Suffix', ''), fields), fields))
        return below

    def walk(path, place, sheet, suffix, given, above=()):
        if sheet not in sheets and (above or sheet):
            sheets.append(sheet)
        if path in above or os.path.isdir(path):             # a sheet with no file name gives the folder
            return
        try:
            below = sheet_file(path, place, sheet, suffix, given)
        except (AssertionError, AttributeError, IndexError, TypeError, ValueError):
            raise RuntimeError('%s cannot be read as a KiCad schematic' % shown_path(path))
        for args in below:
            walk(*args, above=above + (path,))

    for path, uid, name in tops:
        walk(path, uid and '/' + uid, name, '', {})
    if any(u.suffix for u in uses):
        _suffixes(uses, suffixes)
    for u in uses:
        u.ref = next((r for r in u.refs if r in known), u.refs[0])
    # a power symbol is no part, whatever its reference: KiCad 9 leaves it out of a netlist, 10 and 11 do not
    return [u for u in uses if u.ref in known or D.first(u.lib or [], 'power') is None], sheets


def _suffixes(uses, on):
    """In KiCad 11 a sheet can have a suffix for the references of its parts: R1_A. The files store them with it. If
    the project has it switched off, the reference is the part before it. A part that has its units on several sheets
    has the lowest of their suffixes."""
    parts = collections.OrderedDict()
    for u in uses:
        base = u.refs[0][:-len(u.suffix)] if u.suffix and u.refs[0].endswith(u.suffix) else u.refs[0]
        if on:
            parts.setdefault((base, _value(u.node, 'lib_id')), []).append(u)
        else:
            u.refs.append(base)
    for (base, _), some in parts.items():
        one = len(set(u.unit for u in some)) == len(some)
        for u in some:
            u.refs.insert(0, base + (min(v.suffix for v in some) if one else u.suffix))
