"""assembly: the drawings and the pick list for a board that is built by hand.

usage:
  kicad-assembly PROJECT_DIR... [--check] [--out DIR] [--settings FILE]

  PROJECT_DIR      a board folder: one .kicad_pro with its board and root sheet
  --check          write nothing; exit 1 if a file on disk differs from what a run would write (line ends aside)
  --out DIR        write each board's files into DIR/<board> instead of PROJECT_DIR/assembly
  --settings FILE  settings for every board folder given (the keys of assembly.json, below). A board's own
                   assembly.json wins, key by key

It reads the board and the schematic as text and writes into PROJECT_DIR/assembly:

  <board>_top.svg, <board>_bottom.svg   one page a side: the board as seen from that side (the bottom as it
                    looks when the board is turned over left to right), every footprint's body and pads, and
                    every reference: inside the body where it fits, beside it with a leader where it does not.
                    A group of parts too small for that is drawn again, enlarged, as a detail view on the page
  <board>_pick_list.md     one row per part number: value, package, references, how many go on a plain board
                    and on an option board, a note. Then the places that stay empty and what takes no part
  <board>_assembly.html    the drawings beside the pick list on one page with nothing loaded from elsewhere.
                    A click on a row marks its parts, a click on a part finds its row. It prints as the
                    drawings, a page each, then the list

A board whose settings name "drawings" (a panel of small boards) gets one drawing per entry instead of the two
sides: both sides of that design in one file, with a small view that shows where the enlarged views lie.

What the marks mean (each drawing carries the key):
  solid outline, white body      fitted on every board
  patterned body and pads        fitted on option boards only; one pattern per option (slanted lines, dots)
  dashed outline with a cross    not fitted (DNP): the place stays empty
  light grey                     takes no part: test point, solder jumper, net tie, hole, logo
  black pad                      pin 1, with a dot beside it inside the body where one fits unmistakably. On a
                                 two-pad part the black pad carries the pin's name from the schematic symbol:
                                 K (cathode), + or FEED
  dashed pads with a hole        the pins of a through-hole part on the other side: they are soldered here
  dashed frame with a letter     that area is drawn again, enlarged, as the detail view of that letter

Where the facts come from. Position, rotation, side, body outline (the Fab layer), pads, value, part number and
the DNP and "exclude from BOM" flags are read from the board file; the schematic gives the pin names, and the
run stops if the two disagree on a value, a part number or a flag. The part number is the field "MPN", the maker
the field "Manufacturer". A footprint takes a part unless it is left out of the BOM and has no part number (a
test point) or is board-only (a logo). Pin 1 is marked on every part with three or more pad numbers, and on a
part with two pad numbers whose pins have different names and whose pads would take it turned half round (a
diode, an antenna, a cell holder). The mark goes on the pad numbered 1: the run stops at a two-pad part that
would go on turned half round and has no pad 1.

PROJECT_DIR/assembly.json holds what the files cannot say. Every key is optional:

  title      the board's name on the drawings (default: the project's BOARD_NAME text variable, then the
             project's name). The project's REVISION text variable follows it as ", Rev <revision>"
  sides      ["Top", "Bottom"]: what the two sides are called
  options    [{"name": "Sensor", "refs": ["U2", "C3"]}, ...]: parts that go on option boards only, four options
             at most. The pick list counts a plain board (no option) and an option board (every option)
  notes      {"U1": "...", "R24, R26": "...", "ABC-123": "..."}: an orientation or handling note for a
             reference, a list of references, or a part number; shown in the pick list
  remarks    lines printed above the pick list
  drawings   [{"file": "unit_a", "title": "Unit A", "sheets": ["A1", "A2"]}, ...]: one drawing per entry, for
             the parts on those schematic sheets. Sheets of one entry must hold the same design (same
             footprints, values and places): the first is drawn and the others are named beside it
  order_note    a sentence added to the pick list's "Order of the rows" paragraph, such as where the order of
             placing the parts is written down
  no_part    {"FID": "fiducial"}: what the footprints that take no part are called, by reference prefix,
             besides the built-in TP (test point), JP (solder jumper), NT (net tie), H (mounting hole), MB
             (break-off tab) and LOGO (logo). The pick list counts them and the key of a drawing names them
  page       "A4", "A3" or "A2": the size of a drawing's page, landscape (default: "A4"). A dense board whose
             drawings fit an A4 page at no scale needs a larger one
  written_by    how the outputs name what wrote them (default: kicad-assembly). A project that runs the tool
             from a script of its own names that script here

The run stops with a message if the settings name a reference, part number or sheet the board does not have.

The run checks its own drawings and fails if a reference label overlaps another label, covers a footprint it
does not belong to, leaves the page, or if two leaders cross. Labels are placed and checked with the upright box
round a body, so on a part that is not at a right angle a label can lie beside the body instead of inside it.
Any error is one line and exit 2 (with ASSEMBLY_DEBUG set in the environment, the traceback instead). Output is
the same bytes on every run: no date, no path, no user name. Standard library only; the board and schematic are
read, never written.
"""
import collections
import html
import io
import itertools
import json
import math
import os
import re
import sys

from . import boardgeom
from . import sexp as D
from .cli import shown_path, split_args
from .order_sheet import compact, natural, package

TOOL = 'kicad-assembly'
USAGE = 'kicad-assembly PROJECT_DIR... [--check] [--out DIR] [--settings FILE]'

# ---------------------------------------------------------------- the page (mm)
PAGES = {'A4': (297.0, 210.0), 'A3': (420.0, 297.0), 'A2': (594.0, 420.0)}
MARGIN = 6.0
TITLE_H = 11.0
LEGEND_H = 20.0
CAP_H = 5.0                                    # a view's caption sits above it
GAP = 6.0                                      # between views


def set_page(size):
    """The page of the project at hand. The views, labels, title and key go between AX0, AY0 and AX1, AY1."""
    global PAGE, PAGE_W, PAGE_H, AX0, AX1, AY0, AY1, AW, AH
    PAGE, (PAGE_W, PAGE_H) = size, PAGES[size]
    AX0, AX1 = MARGIN, PAGE_W - MARGIN
    AY0, AY1 = MARGIN + TITLE_H, PAGE_H - MARGIN - LEGEND_H
    AW, AH = AX1 - AX0, AY1 - AY0


set_page('A4')

SCALES = [10, 9, 8, 7.5, 7, 6.5, 6, 5.5, 5, 4.5, 4, 3.5, 3, 2.5, 2, 1.5, 1]
DETAIL_SCALES = [16, 15, 14, 13, 12, 11.5, 11, 10.5, 10, 9.5, 9, 8.5, 8, 7.5, 7, 6.5, 6, 5.5, 5, 4.5, 4, 3.5, 3]
LOCATOR_SCALES = [2, 1.5, 1.25, 1, 0.8]
BOARD_MARGIN = 0.8                             # board mm shown around a whole board
UNIT_MARGIN = 1.6                              # board mm shown around a group of parts on a panel
LOCATOR_MARGIN = 3.5
VIEW_GAP = 10.0                                # footprints of one design farther apart than this get views of their own
CLUSTER_GAP = 1.0                              # small parts closer than this share a detail view
DETAIL_MARGIN = 0.45
ABSORB = 1.8                                   # a part no longer than this is drawn whole in a detail it touches

SIZES = (2.4, 2.2, 2.0)                        # reference labels, mm
BIG_SIZE = 3.4                                 # on a body with room to spare
LIGHT_SIZE = 1.8                               # references of what takes no part
INPAD = 0.2                                    # a label inside a body keeps this from its outline
LPAD = 0.25                                    # between two labels
CAP = 0.716                                    # cap height of the font, in em

OPTION_STYLE = [('lines', '#1a56b0'), ('dots', '#b05a00'), ('cross', '#2b7a3d'), ('bars', '#7a3d8a')]
NO_PART = collections.OrderedDict((('TP', 'test point'), ('JP', 'solder jumper'), ('NT', 'net tie'),
                                   ('H', 'mounting hole'), ('MB', 'break-off tab'), ('LOGO', 'logo')))

# Advance widths of a plain sans-serif (1/1000 em), for laying text out without a font file. Labels are written with
# textLength, so a browser that uses another font still draws them in the box the layout gave them.
_W = dict(zip(' !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~',
              [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 +
              [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556,
               833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
               333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333,
               500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]))


def text_w(s, size, bold=False):
    return sum(_W.get(ch, 600) for ch in s) * size / 1000.0 * (1.08 if bold else 1.0)


def n(v):
    s = ('%.3f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def esc(s):
    return html.escape(str(s), quote=True)


# ---------------------------------------------------------------- geometry
turn = boardgeom._turn


def aabb(pts):
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def grow(b, d):
    return (b[0] - d, b[1] - d, b[2] + d, b[3] + d)


def hit(a, b, pad=0.0):
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def within(a, b, pad=0.0):
    return a[0] >= b[0] + pad and a[1] >= b[1] + pad and a[2] <= b[2] - pad and a[3] <= b[3] - pad


def box_gap(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def poly_area(pts):
    return sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
               for i in range(len(pts))) / 2.0


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def seg_cross(p1, p2, p3, p4):
    """True if the segments p1-p2 and p3-p4 cross or touch."""
    d1, d2 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    d3, d4 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 * d2 != 0 and d3 * d4 != 0:
        return True
    for a, b, c in ((p3, p4, p1), (p3, p4, p2), (p1, p2, p3), (p1, p2, p4)):
        if abs(_orient(a, b, c)) < 1e-9 and min(a[0], b[0]) - 1e-9 <= c[0] <= max(a[0], b[0]) + 1e-9 \
                and min(a[1], b[1]) - 1e-9 <= c[1] <= max(a[1], b[1]) + 1e-9:
            return True
    return False


def seg_hits_box(p, q, b):
    if b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]:
        return True
    if b[0] <= q[0] <= b[2] and b[1] <= q[1] <= b[3]:
        return True
    c = ((b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]))
    return any(seg_cross(p, q, c[i], c[(i + 1) % 4]) for i in range(4))


def chain_loops(shapes):
    """Closed polygons: the polygons among the shapes, and lines and arcs chained end to end."""
    loops = [list(s[1]) for s in shapes if s[0] == 'poly' and len(s[1]) >= 3]
    segs = [[s[1], s[2]] if s[0] == 'line' else list(s[1]) for s in shapes if s[0] in ('line', 'pline')]

    def key(p):
        return (round(p[0], 3), round(p[1], 3))
    ends = collections.defaultdict(list)
    for i, pts in enumerate(segs):
        ends[key(pts[0])].append(i)
        ends[key(pts[-1])].append(i)
    used = set()
    for i in range(len(segs)):
        if i in used:
            continue
        used.add(i)
        chain = list(segs[i])
        start = key(chain[0])
        while True:
            cur = key(chain[-1])
            if cur == start and len(chain) > 2:
                loops.append(chain[:-1])
                break
            nxt = [j for j in ends[cur] if j not in used]
            if not nxt:
                break
            used.add(nxt[0])
            pts = segs[nxt[0]]
            chain += (pts if key(pts[0]) == cur else pts[::-1])[1:]
    return loops


def shape_pts(s):
    if s[0] == 'line':
        return [s[1], s[2]]
    if s[0] == 'circle':
        (cx, cy), r = s[1], s[2]
        return [(cx - r, cy - r), (cx + r, cy + r)]
    return list(s[1])


# ---------------------------------------------------------------- the board
def _xy(node):
    return (float(node[1]), float(node[2]))


class Pad(object):
    def __init__(self, node, fp):
        self.num = str(node[1])
        self.kind = str(node[2])                 # smd, thru_hole, np_thru_hole, connect
        self.shape = str(node[3])                # rect, roundrect, oval, circle, trapezoid, custom
        at = D.first(node, 'at')
        self.local = (float(at[1]), float(at[2]))
        self.pos = fp.place(self.local)
        self.angle = float(at[3]) if len(at) > 3 else 0.0          # the file gives it in the board's frame
        size = D.first(node, 'size')
        self.w, self.h = float(size[1]), float(size[2])
        rr = D.first(node, 'roundrect_rratio')
        self.rr = float(rr[1]) if rr else 0.0
        drill = D.first(node, 'drill')
        nums = [float(v) for v in drill[1:] if not isinstance(v, list) and re.match(r'^-?[\d.]+$', str(v))] \
            if drill else []
        self.drill = max(nums) if nums else 0.0
        layers = D.first(node, 'layers')
        self.layers = [str(v) for v in layers[1:]] if layers else []
        self.anchor = 'rect'
        opts = D.first(node, 'options')
        if opts is not None and D.first(opts, 'anchor') is not None:
            self.anchor = str(D.first(opts, 'anchor')[1])
        self.prims = []
        prims = D.first(node, 'primitives')
        for g in (prims[1:] if prims else []):
            if not isinstance(g, list):
                continue
            k = str(g[0])
            if k == 'gr_poly':
                self.prims.append(('poly', [_xy(p) for p in D.find(D.first(g, 'pts'), 'xy')]))
            elif k == 'gr_circle':
                c, e = _xy(D.first(g, 'center')), _xy(D.first(g, 'end'))
                self.prims.append(('circle', c, math.hypot(e[0] - c[0], e[1] - c[1])))
            elif k == 'gr_rect':
                (x0, y0), (x1, y1) = _xy(D.first(g, 'start')), _xy(D.first(g, 'end'))
                self.prims.append(('poly', [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]))
        self._box = None

    def on(self, side, layer='Cu'):
        own = ('F.' if side == 'top' else 'B.') + layer
        return own in self.layers or ('*.' + layer) in self.layers or ('F&B.' + layer) in self.layers

    def loc(self, q):
        t = turn(q, self.angle)
        return (self.pos[0] + t[0], self.pos[1] + t[1])

    def shapes(self):
        """What the pad's copper looks like, in board mm: ('circle', c, r), ('rrect', c, w, h, r, angle) for a
        rectangle with corner radius r (0: square corners, half the short side: an oval), ('poly', points)."""
        out = []
        sh = self.anchor if self.shape == 'custom' else self.shape
        if sh == 'circle':
            out.append(('circle', self.pos, self.w / 2.0))
        else:
            r = self.rr * min(self.w, self.h) if sh == 'roundrect' else min(self.w, self.h) / 2.0 if sh == 'oval' \
                else 0.0
            out.append(('rrect', self.pos, self.w, self.h, r, self.angle))
        for p in self.prims:
            if p[0] == 'poly':
                out.append(('poly', [self.loc(q) for q in p[1]]))
            else:
                out.append(('circle', self.loc(p[1]), p[2]))
        return out

    @property
    def box(self):
        if self._box is None:
            pts = []
            for s in self.shapes():
                if s[0] == 'rrect':
                    hw, hh = s[2] / 2.0, s[3] / 2.0
                    pts += [self.loc(q) for q in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
                else:
                    pts += shape_pts(s)
            if self.kind == 'np_thru_hole' and self.drill:
                r = self.drill / 2.0
                pts += [(self.pos[0] - r, self.pos[1] - r), (self.pos[0] + r, self.pos[1] + r)]
            self._box = aabb(pts)
        return self._box


class Footprint(object):
    def __init__(self, node):
        self.lib = str(node[1])
        at = D.first(node, 'at')
        self.x, self.y = float(at[1]), float(at[2])
        self.rot = float(at[3]) if len(at) > 3 else 0.0
        self.side = 'bottom' if str(D.first(node, 'layer')[1]).startswith('B.') else 'top'
        props = collections.OrderedDict((str(p[1]), str(p[2])) for p in D.find(node, 'property'))
        self.ref, self.value = props.get('Reference', ''), props.get('Value', '')
        self.mpn, self.maker = props.get('MPN', '').strip(), props.get('Manufacturer', '').strip()
        attrs = set(str(a) for attr in D.find(node, 'attr') for a in attr[1:])
        self.dnp, self.no_bom = 'dnp' in attrs, 'exclude_from_bom' in attrs
        self.board_only, self.tht = 'board_only' in attrs, 'through_hole' in attrs
        self.pads = [Pad(g, self) for g in D.find(node, 'pad')]
        pre = 'B.' if self.side == 'bottom' else 'F.'
        self.fab, self.silk, self.court = [], [], []
        for g in node[2:]:
            if not isinstance(g, list) or str(g[0]) not in ('fp_line', 'fp_rect', 'fp_poly', 'fp_circle', 'fp_arc'):
                continue
            layer = D.first(g, 'layer')
            name = str(layer[1]) if layer else ''
            if name in (pre + 'Fab', pre + 'SilkS', pre + 'CrtYd'):
                (self.fab if name.endswith('Fab') else self.silk if name.endswith('SilkS') else self.court).append(
                    self._shape(g))
        # set later, from the schematic and the settings
        self.kind = 'fitted'                     # fitted, dnp or none (takes no part)
        self.option = None                       # index into the settings' options
        self.pins = {}                           # pad number -> pin name
        self.sheet = ''
        self.twins = []                          # references of the same place on the other units of a design
        self.body = self._body()                 # polygon, board mm
        self.box = aabb(self.body)               # of the body
        own = [p.box for p in self.pads if p.on(self.side) or p.kind == 'np_thru_hole']
        self.extent = self.box                   # body and pads
        for b in own:
            self.extent = union(self.extent, b)
        loc = [turn((p[0] - self.x, p[1] - self.y), -self.rot) for p in self.body]
        lb = aabb(loc)
        self.length = max(lb[2] - lb[0], lb[3] - lb[1])
        self.area = (lb[2] - lb[0]) * (lb[3] - lb[1])

    def place(self, p):
        q = turn(p, self.rot)
        return (self.x + q[0], self.y + q[1])

    def _shape(self, g):
        kind = str(g[0])[3:]
        if kind == 'line':
            return ('line', self.place(_xy(D.first(g, 'start'))), self.place(_xy(D.first(g, 'end'))))
        if kind == 'rect':
            (x0, y0), (x1, y1) = _xy(D.first(g, 'start')), _xy(D.first(g, 'end'))
            return ('poly', [self.place(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
        if kind == 'arc':
            return ('pline', boardgeom.arc_points(*[self.place(_xy(D.first(g, k))) for k in ('start', 'mid', 'end')]))
        if kind == 'circle':
            c, e = _xy(D.first(g, 'center')), _xy(D.first(g, 'end'))
            return ('circle', self.place(c), math.hypot(e[0] - c[0], e[1] - c[1]))
        return ('poly', [self.place(_xy(p)) for p in D.find(D.first(g, 'pts'), 'xy')])

    def _rect(self, pts):
        """The rectangle around points, square to the footprint's own axes."""
        loc = aabb([turn((p[0] - self.x, p[1] - self.y), -self.rot) for p in pts])
        return [self.place(p) for p in ((loc[0], loc[1]), (loc[2], loc[1]), (loc[2], loc[3]), (loc[0], loc[3]))]

    def _body(self):
        """The body outline: the Fab layer's closed outline, else the box round what the Fab layer draws, else
        the courtyard, the pads, the silkscreen."""
        for src in (self.fab, self.court):
            lines = [s for s in src if s[0] != 'circle']
            if lines:
                box = self._rect([p for s in lines for p in shape_pts(s)])
                loops = chain_loops(lines)
                if loops:
                    best = max(loops, key=lambda lp: abs(poly_area(lp)))
                    if abs(poly_area(best)) >= 0.7 * abs(poly_area(box)):
                        return best
                return box
            if src:
                return self._rect([p for s in src for p in shape_pts(s)])
        if self.pads:
            return self._rect([q for p in self.pads for q in ((p.box[0], p.box[1]), (p.box[2], p.box[3]))])
        if self.silk:
            return self._rect([p for s in self.silk for p in shape_pts(s)])
        return [(self.x, self.y)] * 4

    def numbers(self):
        return sorted(set(p.num for p in self.pads if p.num and p.on(self.side)))

    def _either_way(self):
        """True if the pads would take the part turned half round."""
        pads = [p for p in self.pads if p.num and p.on(self.side)]
        cx = sum(p.local[0] for p in pads) / len(pads)
        cy = sum(p.local[1] for p in pads) / len(pads)
        return all(any(abs(q.local[0] + p.local[0] - 2 * cx) < 0.01 and abs(q.local[1] + p.local[1] - 2 * cy) < 0.01
                       and (q.w, q.h, q.shape) == (p.w, p.h, p.shape) for q in pads) for p in pads)

    def pin1(self):
        """('dot', pads) for a part with three or more pad numbers, ('name', pads, pin name) for a two-pad part
        whose pins have different names (K and A, + and -, FEED and PCB_Trace), None for a part that can go
        either way round. The pads are those numbered 1. A two-pad part that would go on turned half round and
        has no pad 1 (a diode with pads A and K) cannot be marked: it stops the run."""
        if self.kind == 'none':
            return None
        nums = self.numbers()
        ones = [p for p in self.pads if p.num == '1' and p.on(self.side)]
        if not ones:
            if len(nums) == 2 and self._either_way():
                raise RuntimeError('%s has pads %s and %s and no pad 1: its polarity cannot be marked'
                                   % (self.ref, nums[0], nums[1]))
            return None
        if len(nums) >= 3:
            return ('dot', ones)
        if len(nums) == 2:
            a, b = (self.pins.get(k, '') for k in nums)
            plain = ('', '~') + tuple(nums)
            if a != b and a not in plain and b not in plain and self._either_way():
                return ('name', ones, self.pins.get('1', ''))
        return None


def read_board(path):
    tree = D.parse(io.open(path, encoding='utf-8').read())
    if tree[0] != 'kicad_pcb':
        raise RuntimeError('%s is not a board file' % path)
    fps = [Footprint(f) for f in D.find(tree, 'footprint')]
    seen = collections.Counter(f.ref for f in fps)
    twice = sorted(r for r, c in seen.items() if c > 1)
    if twice:
        raise RuntimeError('%s has the reference %s more than once' % (os.path.basename(path), ', '.join(twice)))
    return fps


def outline_loops(board):
    """The board's Edge.Cuts as closed polygons, the largest (the board itself) first."""
    shapes = []
    for s in board.outline:
        if s[0] == 'arc':
            shapes.append(('pline', boardgeom.arc_points(*s[1:])))
        elif s[0] == 'circle':
            (cx, cy), r = s[1], s[2]
            shapes.append(('poly', [(cx + r * math.cos(2 * math.pi * i / 48), cy + r * math.sin(2 * math.pi * i / 48))
                                    for i in range(48)]))
        else:
            shapes.append(s)
    return sorted(chain_loops(shapes), key=lambda lp: -abs(poly_area(lp)))


# ---------------------------------------------------------------- the schematic
def _lib_pins(node, out):
    for x in node or []:
        if isinstance(x, list) and x:
            if x[0] == 'pin':
                name, num = D.first(x, 'name'), D.first(x, 'number')
                if name is not None and num is not None:
                    out[str(num[1])] = str(name[1])
            elif x[0] == 'symbol':
                _lib_pins(x, out)
    return out


def read_schematic(root):
    """{reference: value, mpn, maker, dnp, no_bom, sheet, pins} for every symbol that goes on the board, and
    the sheet names in page order of reading."""
    parts, sheets, done = collections.OrderedDict(), [], set()

    def walk(path, names):
        if path in done:
            return
        done.add(path)
        tree = D.parse(io.open(path, encoding='utf-8').read())
        libs = dict((str(x[1]), x) for x in D.find(D.first(tree, 'lib_symbols') or [], 'symbol'))
        for s in D.find(tree, 'symbol'):
            props = dict((str(p[1]), str(p[2])) for p in D.find(s, 'property'))

            def flag(k, default):
                node = D.first(s, k)
                return default if node is None else str(node[1]) == 'yes'
            if not flag('on_board', True):
                continue
            refs = []
            inst = D.first(s, 'instances')
            for prj in (D.find(inst, 'project') if inst else []):
                for p in D.find(prj, 'path'):
                    ref = D.first(p, 'reference')
                    if ref is not None:
                        refs.append((str(ref[1]), str(p[1])))
            if not refs:
                refs = [(props.get('Reference', ''), '')]
            lib = None
            for k in ('lib_name', 'lib_id'):
                node = D.first(s, k)
                if lib is None and node is not None:
                    lib = libs.get(str(node[1]))
            pins = _lib_pins(lib, {})
            for ref, where in refs:
                if not ref or ref.startswith('#'):
                    continue
                d = parts.setdefault(ref, dict(value=props.get('Value', ''), mpn=props.get('MPN', '').strip(),
                                               maker=props.get('Manufacturer', '').strip(),
                                               dnp=flag('dnp', False), no_bom=not flag('in_bom', True),
                                               sheet=names.get(where.rstrip('/').split('/')[-1], ''), pins={}))
                d['pins'].update(pins)
        for sh in D.find(tree, 'sheet'):
            props = dict((str(p[1]), str(p[2])) for p in D.find(sh, 'property'))
            uid = D.first(sh, 'uuid')
            if uid is not None:
                names[str(uid[1])] = props.get('Sheetname', '')
            if props.get('Sheetname', '') not in sheets:
                sheets.append(props.get('Sheetname', ''))
            if props.get('Sheetfile'):
                walk(os.path.join(os.path.dirname(path), props['Sheetfile']), names)

    walk(root, {})
    return parts, sheets


# ---------------------------------------------------------------- a project: board, schematic, settings
SETTING_KEYS = ('title', 'sides', 'options', 'notes', 'remarks', 'drawings', 'order_note', 'no_part', 'page',
                'written_by')


def read_settings(path, where):
    """The object in a settings file. `where` is how a message names the file."""
    try:
        cfg = json.load(io.open(path, encoding='utf-8'))
    except ValueError as e:
        raise RuntimeError('%s is not valid JSON: %s' % (where, e))
    if not isinstance(cfg, dict):
        raise RuntimeError('%s must hold one object' % where)
    unknown = sorted(set(cfg) - set(SETTING_KEYS))
    if unknown:
        raise RuntimeError('%s: unknown key %s (known: %s)' % (where, ', '.join(unknown), ', '.join(SETTING_KEYS)))
    if str(cfg.get('page', 'A4')) not in PAGES:
        raise RuntimeError('%s: "page" is %s, not %s' % (where, json.dumps(cfg['page']), ', '.join(sorted(PAGES))))
    return cfg


class Project(object):
    def __init__(self, folder, shared=None, shared_name=''):
        """folder: the board folder. shared: settings every board gets (the object of --settings FILE), which
        the folder's assembly.json overrides key by key; shared_name: how a message names that file."""
        self.dir = os.path.abspath(folder)
        pros = sorted(f for f in os.listdir(self.dir) if f.endswith('.kicad_pro')) if os.path.isdir(self.dir) else []
        if len(pros) != 1:
            raise RuntimeError('%s: one .kicad_pro expected, %d found' % (folder, len(pros)))
        self.name = pros[0][:-len('.kicad_pro')]
        pcb = os.path.join(self.dir, self.name + '.kicad_pcb')
        sch = os.path.join(self.dir, self.name + '.kicad_sch')
        for f in (pcb, sch):
            if not os.path.isfile(f):
                raise RuntimeError('%s: %s is missing' % (folder, os.path.basename(f)))
        pro = json.load(io.open(os.path.join(self.dir, pros[0]), encoding='utf-8'))
        tv = pro.get('text_variables') or {}
        try:
            self.board = boardgeom.Board(pcb)
            self.fps = read_board(pcb)
        except (AssertionError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise RuntimeError('%s cannot be read as a KiCad board (%s)'
                               % (os.path.basename(pcb), str(e) or type(e).__name__))
        if not self.board.bbox:
            raise RuntimeError('%s has no outline on Edge.Cuts' % os.path.basename(pcb))
        self.loops = outline_loops(self.board)
        self.by_ref = dict((f.ref, f) for f in self.fps)
        try:
            self.sch, self.sheets = read_schematic(sch)
        except (AssertionError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise RuntimeError('the schematic of %s cannot be read (%s)' % (self.name, str(e) or type(e).__name__))
        self._join()
        self.cfg = self._settings(shared or {}, shared_name)
        self.tool = self.cfg.get('written_by') or TOOL
        self.order_note = self.cfg.get('order_note', '')
        self.no_part = collections.OrderedDict(NO_PART)
        self.no_part.update(self.cfg.get('no_part', {}))
        self.title = self.cfg.get('title') or tv.get('BOARD_NAME') or self.name
        self.rev = tv.get('REVISION', '')
        self.sides = dict(zip(('top', 'bottom'), self.cfg.get('sides', ['Top', 'Bottom'])))
        self.options = self.cfg.get('options', [])
        for i, opt in enumerate(self.options):
            for ref in opt['refs']:
                self.by_ref[ref].option = i
        self.parts = [f for f in self.fps if f.kind != 'none']

    def _join(self):
        """Give each footprint what the schematic knows, and stop if board and schematic disagree."""
        bad = []
        for f in self.fps:
            s = self.sch.get(f.ref)
            if s is None:
                if not f.board_only and (f.mpn or not f.no_bom or f.dnp):
                    bad.append('%s is on the board and not in the schematic' % f.ref)
                f.kind = 'none'
                continue
            for what, a, b in (('value', f.value, s['value']), ('part number', f.mpn, s['mpn']),
                               ('DNP flag', f.dnp, s['dnp']), ('BOM flag', f.no_bom, s['no_bom'])):
                if a != b:
                    bad.append('%s: %s is %s on the board and %s in the schematic'
                               % (f.ref, what, a if a != '' else 'empty', b if b != '' else 'empty'))
            f.pins, f.sheet = s['pins'], s['sheet']
            f.kind = 'dnp' if f.dnp else 'none' if (f.no_bom and not f.mpn) or f.board_only else 'fitted'
        missing = sorted(set(self.sch) - set(f.ref for f in self.fps), key=natural)
        if missing:
            bad.append('%s in the schematic and not on the board' % compact(missing))
        if bad:
            raise RuntimeError('%s: board and schematic differ (update the board from the schematic): %s%s'
                               % (self.name, '; '.join(bad[:4]), '; and %d more' % (len(bad) - 4) if len(bad) > 4
                                  else ''))

    def _settings(self, shared, shared_name):
        path = os.path.join(self.dir, 'assembly.json')
        self.notes, self.mpn_notes = {}, {}      # reference -> note, part number -> note
        own = read_settings(path, '%s/assembly.json' % self.name) if os.path.exists(path) else {}
        cfg = dict(shared)
        cfg.update(own)
        if not cfg:
            return {}
        for key in SETTING_KEYS:                 # each check names the file its key came from
            if key not in cfg:
                continue
            where = '%s/assembly.json' % self.name if key in own else '%s (for %s)' % (shared_name, self.name)
            self._check(key, cfg[key], where)
        return cfg

    def _check(self, key, value, where):
        """Stop at a setting of the wrong shape, or one that names what the board does not have."""
        cfg = {key: value}
        if key in ('title', 'order_note', 'written_by') and not isinstance(value, str):
            raise RuntimeError('%s: "%s" takes a text' % (where, key))
        if key == 'remarks' and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            raise RuntimeError('%s: "remarks" takes a list of lines' % where)
        if key == 'no_part':
            if not isinstance(value, dict) or not all(isinstance(v, str) and v for v in value.values()):
                raise RuntimeError('%s: "no_part" takes reference prefixes and what each is called' % where)
            for pre in value:
                if not re.match(r'^[A-Za-z_#]+$', pre):
                    raise RuntimeError('%s: "no_part" names "%s", which is not a reference prefix (letters only: '
                                       'TP for TP1, TP2)' % (where, pre))
        if key == 'notes' and not isinstance(value, dict):
            raise RuntimeError('%s: "notes" takes references or part numbers and the note of each' % where)
        if 'sides' in cfg and not (isinstance(cfg['sides'], list) and len(cfg['sides']) == 2):
            raise RuntimeError('%s: "sides" takes two names' % where)
        taken = {}
        if len(cfg.get('options', [])) > len(OPTION_STYLE):
            raise RuntimeError('%s: at most %d options' % (where, len(OPTION_STYLE)))
        for opt in cfg.get('options', []):
            if not isinstance(opt, dict) or not opt.get('name') or not isinstance(opt.get('refs'), list):
                raise RuntimeError('%s: an option needs "name" and "refs"' % where)
            for ref in opt['refs']:
                f = self.by_ref.get(ref)
                if f is None:
                    raise RuntimeError('%s: option %s names %s, which the board does not have'
                                       % (where, opt['name'], ref))
                if f.kind != 'fitted':
                    raise RuntimeError('%s: option %s names %s, which is %s' % (
                        where, opt['name'], ref, 'DNP' if f.kind == 'dnp' else 'not a part'))
                if ref in taken:
                    raise RuntimeError('%s: %s is in the options %s and %s' % (where, ref, taken[ref], opt['name']))
                taken[ref] = opt['name']
        mpns = set(f.mpn for f in self.fps if f.mpn)
        for key, text in cfg.get('notes', {}).items():
            if key in mpns:
                self.mpn_notes[key] = text
                continue
            for ref in [r for r in re.split(r'[,\s]+', key) if r]:
                if ref not in self.by_ref:
                    raise RuntimeError('%s: "notes" names %s, which is neither a reference nor a part number of '
                                       'the board' % (where, ref))
                self.notes[ref] = text
        for d in cfg.get('drawings', []):
            if not isinstance(d, dict) or not d.get('file') or not d.get('sheets'):
                raise RuntimeError('%s: a drawing needs "file" and "sheets"' % where)
            if not re.match(r'^[A-Za-z0-9_-]+$', d['file']):
                raise RuntimeError('%s: the drawing name "%s" may hold letters, digits, - and _ only'
                                   % (where, d['file']))
            for sh in d['sheets']:
                if sh not in self.sheets:
                    raise RuntimeError('%s: drawing %s names the sheet %s, which the schematic does not have'
                                       % (where, d['file'], sh))

    def note(self, refs, mpn):
        """The note of a pick list row: the part number's, then each reference's. A note that is not for every
        reference of the row names the ones it is for."""
        out = [self.mpn_notes[mpn]] if mpn in self.mpn_notes else []
        by = collections.OrderedDict()
        for r in refs:
            if self.notes.get(r):
                by.setdefault(self.notes[r], []).append(r)
        for text, some in by.items():
            out.append(text if len(some) == len(refs) else '%s: %s' % (compact(some), text))
        return ' '.join(out)


# ---------------------------------------------------------------- views
class View(object):
    """A rectangle of the board (win, board mm) seen from one side at a scale, placed on the page at ox, oy.
    The bottom is mirrored left to right: the board turned over."""

    def __init__(self, kind, side, win, scale, name=''):
        self.kind, self.side, self.win, self.scale, self.name = kind, side, tuple(win), float(scale), name
        self.w, self.h = (win[2] - win[0]) * self.scale, (win[3] - win[1]) * self.scale
        self.ox = self.oy = 0.0
        self.parent = None                       # a detail's main view
        self.caption = ''
        self.frame = True

    def put(self, ox, oy):
        self.ox, self.oy = ox, oy

    @property
    def rect(self):
        return (self.ox, self.oy, self.ox + self.w, self.oy + self.h)

    def pt(self, p):
        x = (self.win[2] - p[0]) if self.side == 'bottom' else (p[0] - self.win[0])
        return (self.ox + x * self.scale, self.oy + (p[1] - self.win[1]) * self.scale)

    def box(self, b):
        return aabb([self.pt((b[0], b[1])), self.pt((b[2], b[3]))])

    # -- SVG paths, page mm
    def poly(self, pts, close=True):
        q = [self.pt(p) for p in pts]
        return 'M' + ' L'.join('%s %s' % (n(x), n(y)) for x, y in q) + (' Z' if close else '')

    def circle(self, c, r):
        (x, y), r = self.pt(c), r * self.scale
        return 'M%s %s A%s %s 0 1 0 %s %s A%s %s 0 1 0 %s %s Z' % (n(x - r), n(y), n(r), n(r), n(x + r), n(y),
                                                                    n(r), n(r), n(x - r), n(y))

    def rrect(self, c, w, h, r, ang):
        hw, hh = w / 2.0, h / 2.0
        r = min(r, hw, hh)

        def loc(q):
            t = turn(q, ang)
            return self.pt((c[0] + t[0], c[1] + t[1]))
        if r < 1e-6:
            q = [loc(p) for p in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
            return 'M' + ' L'.join('%s %s' % (n(x), n(y)) for x, y in q) + ' Z'
        q = [loc(p) for p in ((-hw + r, -hh), (hw - r, -hh), (hw, -hh + r), (hw, hh - r), (hw - r, hh),
                              (-hw + r, hh), (-hw, hh - r), (-hw, -hh + r))]
        sweep = 1 if poly_area(q) > 0 else 0
        rr = n(r * self.scale)
        out = ['M%s %s' % (n(q[0][0]), n(q[0][1]))]
        for i in range(1, 9):
            x, y = q[i % 8]
            out.append(('L%s %s' % (n(x), n(y))) if i % 2 else 'A%s %s 0 0 %d %s %s' % (rr, rr, sweep, n(x), n(y)))
        return ' '.join(out) + ' Z'

    def shape(self, s):
        if s[0] == 'line':
            return self.poly([s[1], s[2]], close=False)
        if s[0] == 'pline':
            return self.poly(s[1], close=False)
        if s[0] == 'circle':
            return self.circle(s[1], s[2])
        if s[0] == 'rrect':
            return self.rrect(*s[1:])
        return self.poly(s[1])


class Label(object):
    def __init__(self, fp, text, view, cx, cy, size, vert, leader=None, light=False):
        self.fp, self.text, self.view, self.cx, self.cy = fp, text, view, cx, cy
        self.size, self.vert, self.leader, self.light = size, vert, leader, light
        w, h = text_w(text, size), CAP * size
        self.tw = w
        if vert:
            w, h = h, w
        self.box = (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)


class NeedDetail(Exception):
    def __init__(self, fp, view):
        Exception.__init__(self, fp.ref)
        self.fp, self.view = fp, view


def label_fits(fp, scale):
    """The largest label size that goes inside the body at this scale, or None."""
    bw, bh = (fp.box[2] - fp.box[0]) * scale, (fp.box[3] - fp.box[1]) * scale
    for size in SIZES:
        w, h = text_w(fp.ref, size) + 2 * INPAD, CAP * size + 2 * INPAD
        if (w <= bw and h <= bh) or (w <= bh and h <= bw):
            return size
    return None


def shown(fp, view):
    """How a footprint shows in a view: 'own' (it is on that side), 'ghost' (its through-hole pads, seen from
    the other side) or None."""
    if not hit(fp.extent, view.win):
        return None
    if fp.side == view.side:
        return 'own'
    if any(p.kind == 'thru_hole' and p.on(view.side) and p.on(view.side, 'Mask') for p in fp.pads) \
            or any(p.kind == 'np_thru_hole' for p in fp.pads):
        return 'ghost'
    return None


def drawn_pads(fp, view, how):
    """The pads a view shows: those with copper on its side. A via inside a larger pad of the same number (a
    thermal via) is left out; so is, from the other side, a pad that solder mask covers."""
    out = []
    smd = [p for p in fp.pads if p.kind == 'smd' and p.on(view.side)]
    for p in fp.pads:
        if p.kind == 'np_thru_hole':
            out.append(p)
        elif how == 'ghost':
            if p.kind == 'thru_hole' and p.on(view.side) and p.on(view.side, 'Mask'):
                out.append(p)
        elif p.on(view.side):
            if p.kind == 'thru_hole' and any(q.num == p.num and within(p.box, q.box) for q in smd):
                continue
            out.append(p)
    return out


def marks(fp, view):
    """Pin-1 marks in page mm: ('dot', x, y, r) beside pad 1 inside the body, and ('name', x, y, size, vert,
    text) on a two-pad part's pad 1."""
    info = fp.pin1()
    if info is None or fp.side != view.side:
        return []
    out = []
    bb = view.box(fp.box)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    mid = ((fp.box[0] + fp.box[2]) / 2.0, (fp.box[1] + fp.box[3]) / 2.0)
    others = [view.box(p.box) for p in drawn_pads(fp, view, 'own') if p not in info[1] and p.kind != 'np_thru_hole'
              and not (p.box[0] <= mid[0] <= p.box[2] and p.box[1] <= mid[1] <= p.box[3])]   # not a centre pad
    for pad in info[1]:
        pb = view.box(pad.box)
        if info[0] == 'dot':
            # A dot beside pad 1, inside the body: in line with the pad, just clear of it, on the side where it is
            # plainly nearer pad 1 than any other pad. Smaller where room is short; left out where there is none.
            pc = view.pt(pad.pos)
            best = None
            for r in sorted(set((max(0.45, min(0.85, 0.07 * min(bw, bh))), 0.45, 0.32)), reverse=True):
                inset = min(r + 0.3, bw / 2.0, bh / 2.0)
                x = min(max(pc[0], bb[0] + inset), bb[2] - inset)
                y = min(max(pc[1], bb[1] + inset), bb[3] - inset)
                cands = [(x, y)] if not hit((x - r, y - r, x + r, y + r), pb, 0.15 - 1e-6) else []
                cands += [(pb[2] + 0.15 + r, y), (pb[0] - 0.15 - r, y), (x, pb[3] + 0.15 + r), (x, pb[1] - 0.15 - r)]
                for c in cands:
                    if not (bb[0] + r <= c[0] <= bb[2] - r and bb[1] + r <= c[1] <= bb[3] - r):
                        continue
                    d1 = box_gap((c[0], c[1], c[0], c[1]), pb)
                    d2 = min([box_gap((c[0], c[1], c[0], c[1]), o) for o in others] or [1e9])
                    if d2 >= 1.6 * d1 and d2 - d1 >= 0.3 and (best is None or d2 - d1 > best[0] + 1e-9):
                        best = (d2 - d1, c[0], c[1], r)
                if best:
                    break
            if best:
                out.append(('dot', best[1], best[2], best[3]))
        elif info[2] and len(info[2]) <= 5:
            pw, ph = pb[2] - pb[0], pb[3] - pb[1]
            for size in (3.4, 2.8, 2.4, 2.0, 1.7, 1.4):
                w, h = text_w(info[2], size, bold=True), CAP * size
                if w <= pw - 0.4 and h <= ph - 0.4:
                    out.append(('name', (pb[0] + pb[2]) / 2.0, (pb[1] + pb[3]) / 2.0, size, False, info[2]))
                    break
                if w <= ph - 0.4 and h <= pw - 0.4:
                    out.append(('name', (pb[0] + pb[2]) / 2.0, (pb[1] + pb[3]) / 2.0, size, True, info[2]))
                    break
    return out


# ---------------------------------------------------------------- a drawing: one SVG page
class Drawing(object):
    def __init__(self, prj, name, heading, unit, mains, extra_notes=()):
        self.prj, self.name, self.heading = prj, name, heading
        self.unit = unit                          # the footprints this drawing is about
        self.unit_refs = set(f.ref for f in unit)
        self.mains = mains                        # [(side, window, caption)]
        self.extra_notes = list(extra_notes)
        self.views, self.labels, self.tags = [], [], []
        self.home = {}                            # reference -> the view that carries its label

    # -- layout
    def plan(self, scale, forced=()):
        """Place the views for this scale of the main views. False if the page cannot hold them."""
        views, x = [], AX0
        for i, (side, win, cap) in enumerate(self.mains):
            v = View('main', side, win, scale, str(i + 1))
            v.caption, v.frame = cap, not within(self.prj.board.bbox, win)
            v.put(x, AY0 + CAP_H)
            x += v.w + GAP
            views.append(v)
        row_w = x - GAP - AX0
        if row_w > AW + 1e-6 or max(v.h for v in views) + CAP_H > AH + 1e-6:
            return False
        home = {}
        for fp in self.unit:
            mine = [v for v in views if v.side == fp.side and within(fp.box, v.win)]
            if not mine:
                raise RuntimeError('%s: %s lies in none of the views' % (self.name, fp.ref))
            home[fp.ref] = mine[0]
        # detail views: groups of parts too small to carry their reference at this scale
        details = []
        for v in views:
            mine = [fp for fp in self.unit if home[fp.ref] is v and fp.kind != 'none']
            small = [fp for fp in mine if label_fits(fp, scale) is None or fp.ref in forced]
            groups = []
            for fp in small:
                near = [g for g in groups if any(box_gap(fp.extent, o.extent) <= CLUSTER_GAP for o in g)]
                for g in near:
                    groups.remove(g)
                groups.append(sum(near, []) + [fp])
            wins = []
            for g in groups:
                if len(g) < 2 and not any(fp.ref in forced for fp in g):
                    continue
                win = None
                for fp in g:
                    win = grow(fp.extent, DETAIL_MARGIN) if win is None else union(win, grow(fp.extent, DETAIL_MARGIN))
                wins.append(win)
            others = [fp for fp in self.prj.fps if fp.side == v.side and fp.length <= ABSORB]
            changed = True
            while changed:
                changed = False
                for i, win in enumerate(wins):
                    for fp in others:
                        if hit(fp.extent, win, 0.25) and not within(fp.extent, win, DETAIL_MARGIN * 0.6):
                            wins[i] = win = union(win, grow(fp.extent, DETAIL_MARGIN * 0.6))
                            changed = True
                for i in range(len(wins)):
                    for j in range(i + 1, len(wins)):
                        if hit(wins[i], wins[j], 0.3):
                            wins[i] = union(wins[i], wins[j])
                            del wins[j]
                            changed = True
                            break
                    else:
                        continue
                    break
            for win in wins:
                win = (max(win[0], v.win[0]), max(win[1], v.win[1]), min(win[2], v.win[2]), min(win[3], v.win[3]))
                details.append((v, win))
        details.sort(key=lambda d: (views.index(d[0]), round(d[1][1], 1), d[1][0]))
        # locators: where the main views lie on the unit, when they do not show all of it
        locators = []
        if any(v.frame for v in views):
            ext = None
            for fp in self.unit:
                ext = fp.extent if ext is None else union(ext, fp.extent)
            ext = grow(ext, LOCATOR_MARGIN)
            bb = self.prj.board.bbox
            ext = (max(ext[0], bb[0]), max(ext[1], bb[1]), min(ext[2], bb[2]), min(ext[3], bb[3]))
            locators.append((views[0].side, ext))
        col_x = AX0 + row_w + GAP
        col_w = AX1 - col_x
        side_views = None
        if details or locators:
            floor = scale * 1.4
            for ds in ([s for s in DETAIL_SCALES if s >= floor] if details else [0]):
                for ls in (LOCATOR_SCALES if locators else [0]):
                    blocks = [View('detail', v.side, win, ds, chr(65 + i)) for i, (v, win) in enumerate(details)]
                    for b, (v, win) in zip(blocks, details):
                        b.parent, b.caption = v, 'DETAIL %s' % b.name
                    for side, win in locators:
                        blocks.append(View('locator', side, win, ls))
                        blocks[-1].caption = 'OVERVIEW'
                    if pack(blocks, col_x, AY0, col_w, AH):
                        side_views = blocks
                        break
                if side_views is not None:
                    break
            if side_views is None:
                return False
        self.views = views + (side_views or [])
        for v in self.views:
            if v.kind == 'detail':
                for fp in self.unit:
                    if fp.side == v.side and home[fp.ref] is v.parent and within(fp.extent, v.win):
                        home[fp.ref] = v
            elif v.kind == 'main':
                v.caption = '%s (%s : 1)' % (v.caption, n(v.scale))
        self.home = home
        return True

    # -- what stands in a label's way, page mm
    def obstacles(self, v):
        out = []
        for fp in self.prj.fps:
            how = shown(fp, v)
            if not how:
                continue
            if how == 'own' and (fp.kind != 'none' or not fp.pads):
                out.append((v.box(fp.box), fp, 'body'))
            for p in drawn_pads(fp, v, how):
                out.append((v.box(p.box), fp, 'pad'))
        return [o for o in out if hit(o[0], v.rect)]

    def place_labels(self):
        self.labels, self.tags = [], []
        obst = dict((id(v), self.obstacles(v)) for v in self.views)
        # the letter of each detail, at a corner of its frame in the main view
        for d in [v for v in self.views if v.kind == 'detail']:
            fr = d.parent.box(d.win)
            best = None
            for cx, cy in ((fr[0] + 1.6, fr[1] - 1.9), (fr[2] - 1.6, fr[1] - 1.9), (fr[0] + 1.6, fr[3] + 1.9),
                           (fr[2] - 1.6, fr[3] + 1.9), (fr[0] - 1.9, fr[1] + 1.6), (fr[2] + 1.9, fr[1] + 1.6),
                           (fr[0] - 1.9, fr[3] - 1.6), (fr[2] + 1.9, fr[3] - 1.6)):
                box = (cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5)
                if not within(box, d.parent.rect) or any(hit(box, t[2], 0.3) for t in self.tags):
                    continue
                cost = sum(1 for o in obst[id(d.parent)] if hit(box, o[0]))
                if best is None or cost < best[0]:
                    best = (cost, cx, cy, box)
            if best is None:
                raise RuntimeError('%s: no room for the letter of detail %s' % (self.name, d.name))
            self.tags.append((d, (best[1], best[2]), best[3], fr))
        leaders = []
        for v in self.views:
            if v.kind == 'locator':
                continue
            mine = sorted([fp for fp in self.unit if self.home[fp.ref] is v and fp.kind != 'none'],
                          key=lambda f: natural(f.ref))
            outs = []
            for fp in mine:
                lab = self._inside(fp, v, obst[id(v)], SIZES)
                if lab:
                    self.labels.append(lab)
                else:
                    outs.append(fp)
            outs.sort(key=lambda f: (v.pt((f.x, f.y))[1], v.pt((f.x, f.y))[0]))
            for fp in outs:
                lab = self._outside(fp, v, obst[id(v)], leaders)
                if lab is None:
                    raise NeedDetail(fp, v)
                self.labels.append(lab)
                leaders.append(lab.leader)
        # what takes no part: its reference in grey, only where it goes inside
        for v in self.views:
            if v.kind == 'locator':
                continue
            for fp in sorted(self.unit, key=lambda f: natural(f.ref)):
                if fp.kind == 'none' and fp.pads and self.home[fp.ref] is v:
                    lab = self._inside(fp, v, obst[id(v)], (LIGHT_SIZE,), light=True)
                    if lab and not any(seg_hits_box(a, b, grow(lab.box, 0.2)) for a, b in leaders):
                        self.labels.append(lab)
            if v.kind != 'main':
                continue
            for fp in sorted(self.prj.fps, key=lambda f: natural(f.ref)):     # pins that come through the board
                pads = [p for p in drawn_pads(fp, v, 'ghost') if p.kind == 'thru_hole'] if shown(fp, v) == 'ghost' \
                    else []
                if not pads:
                    continue
                bb = v.box(pads[0].box)
                for p in pads[1:]:
                    bb = union(bb, v.box(p.box))
                text = fp.ref + (' (DNP)' if fp.kind == 'dnp' else '')
                w, h = text_w(text, LIGHT_SIZE), CAP * LIGHT_SIZE
                mx, my = (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0
                for cx, cy in ((mx, bb[3] + 0.9 + h / 2.0), (mx, bb[1] - 0.9 - h / 2.0),
                               (bb[2] + 0.9 + w / 2.0, my), (bb[0] - 0.9 - w / 2.0, my)):
                    lab = Label(fp, text, v, cx, cy, LIGHT_SIZE, False, light=True)
                    near = [o for o in obst[id(v)] if hit(o[0], lab.box, 0.3)]
                    if within(lab.box, v.rect, 0.3) and not near and not self._blocked(lab.box, fp, v, []) \
                            and not any(seg_hits_box(a, b, grow(lab.box, 0.2)) for a, b in leaders):
                        self.labels.append(lab)
                        break

    def _blocked(self, box, fp, v, near, pad=0.1):
        if any(o[1] is not fp and hit(box, o[0], pad) for o in near):
            return True
        if any(hit(box, lab.box, LPAD) for lab in self.labels):
            return True
        for d, c, tbox, fr in self.tags:
            if hit(box, tbox, 0.3):
                return True
        return False

    def _inside(self, fp, v, obst, sizes, light=False):
        bb = v.box(fp.box)
        if not within(bb, v.rect):
            return None
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        own = [v.box(p.box) for p in (fp.pin1() or (0, []))[1]]
        for m in marks(fp, v):
            if m[0] == 'dot':
                own.append((m[1] - m[3], m[2] - m[3], m[1] + m[3], m[2] + m[3]))
        if light:                                 # grey text is not put over the item's own holes
            own += [v.box(p.box) for p in fp.pads if p.drill]
        near = [o for o in obst if hit(o[0], bb)]
        if not light and text_w(fp.ref, BIG_SIZE) * 2.5 <= bw and CAP * BIG_SIZE * 3.0 <= bh:
            sizes = (BIG_SIZE,) + tuple(sizes)    # a large body carries a large reference
        for size in sizes:
            w, h = text_w(fp.ref, size), CAP * size
            for vert in (False, True):
                lw, lh = (h, w) if vert else (w, h)
                if lw + 2 * INPAD > bw + 1e-9 or lh + 2 * INPAD > bh + 1e-9:
                    continue
                x0, x1 = bb[0] + INPAD + lw / 2.0, bb[2] - INPAD - lw / 2.0
                y0, y1 = bb[1] + INPAD + lh / 2.0, bb[3] - INPAD - lh / 2.0
                xs = [x0 + (x1 - x0) * i / 8.0 for i in range(9)] if x1 - x0 > 0.05 else [(x0 + x1) / 2.0]
                ys = [y0 + (y1 - y0) * i / 8.0 for i in range(9)] if y1 - y0 > 0.05 else [(y0 + y1) / 2.0]
                mid = ((bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0)
                for cx, cy in sorted(((x, y) for x in xs for y in ys),
                                     key=lambda p: (round(math.hypot(p[0] - mid[0], p[1] - mid[1]), 6), p[1], p[0])):
                    box = (cx - lw / 2.0, cy - lh / 2.0, cx + lw / 2.0, cy + lh / 2.0)
                    if any(hit(box, o, 0.15) for o in own) or self._blocked(box, fp, v, near):
                        continue
                    for d, c, tbox, fr in self.tags:
                        if d.parent is v and hit(box, fr) and not within(fp.box, d.win):
                            break                 # a main view's label keeps out of a detail's frame
                    else:
                        return Label(fp, fp.ref, v, cx, cy, size, vert, light=light)
        return None

    def _outside(self, fp, v, obst, leaders):
        bb = v.box(fp.box)
        target = ((bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0)
        size = SIZES[0]
        w, h = text_w(fp.ref, size), CAP * size
        frames = [fr for d, c, tbox, fr in self.tags if d.parent is v and not within(fp.box, d.win)]
        for reach in (9.0, 18.0, 30.0):
            near = [o for o in obst if box_gap(o[0], bb) <= reach + w]
            best = None
            steps = int(round(reach / 0.4))
            for iy in range(-steps, steps + 1):
                for ix in range(-steps, steps + 1):
                    cx, cy = target[0] + ix * 0.4, target[1] + iy * 0.4
                    box = (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)
                    gap = box_gap(box, bb)
                    if gap < 0.6 or gap > reach or not within(box, v.rect, 0.3):
                        continue
                    if best is not None and gap >= best[0]:
                        continue
                    if any(hit(box, o[0], 0.25) for o in near) or any(hit(box, lab.box, LPAD) for lab in self.labels):
                        continue
                    if any(hit(box, t[2], 0.3) for t in self.tags) or any(hit(box, fr, 0.2) for fr in frames):
                        continue
                    a = (min(max(target[0], box[0]), box[2]), min(max(target[1], box[1]), box[3]))
                    if any(seg_cross(a, target, p, q) for p, q in leaders):
                        continue
                    if any(lab.fp is not fp and seg_hits_box(a, target, grow(lab.box, 0.2)) for lab in self.labels):
                        continue
                    cost = gap
                    for o in near:
                        if o[1] is not fp and seg_hits_box(a, target, o[0]):
                            cost += 4.0 if o[2] == 'body' else 2.0
                    if abs(a[0] - target[0]) > 0.05 and abs(a[1] - target[1]) > 0.05:
                        cost += 0.3               # a straight leader reads better than a slanted one
                    if best is None or cost < best[0] - 1e-9:
                        best = (cost, cx, cy, a)
            if best is not None:
                return Label(fp, fp.ref, v, best[1], best[2], size, False, leader=(best[3], target))
        return None

    # -- the checks that fail the run
    def problems(self):
        """What is wrong with the labels as placed: a part without exactly one label, a label over another
        label, over a footprint that is not its own or outside its view, a leader through a label or across
        another leader. Written apart from the code that places the labels, so that it checks that code."""
        bad = []
        obst = dict((id(v), self.obstacles(v)) for v in self.views)
        page = (0.0, 0.0, PAGE_W, PAGE_H)
        want = collections.Counter(fp.ref for fp in self.unit if fp.kind != 'none')
        have = collections.Counter(lab.fp.ref for lab in self.labels if not lab.light)
        for ref in sorted(set(want) | set(have), key=natural):
            if want[ref] != have[ref]:
                bad.append('%s has %d labels' % (ref, have[ref]))
        for i, a in enumerate(self.labels):
            if not within(a.box, page) or not within(a.box, a.view.rect):
                bad.append('the label %s leaves its view' % a.text)
            for b in self.labels[i + 1:]:
                if hit(a.box, b.box, -0.01):
                    bad.append('the labels %s and %s overlap' % (a.text, b.text))
            for o in obst[id(a.view)]:
                if o[1] is not a.fp and hit(a.box, o[0], -0.01):
                    bad.append('the label %s covers %s' % (a.text, o[1].ref))
                    break
            for d, c, tbox, fr in self.tags:
                if hit(a.box, tbox, -0.01):
                    bad.append('the label %s covers the letter of detail %s' % (a.text, d.name))
            if a.leader:
                for b in self.labels:
                    if b is not a and seg_hits_box(a.leader[0], a.leader[1], b.box):
                        bad.append('the leader of %s runs through the label %s' % (a.text, b.text))
                    if b is not a and b.leader and self.labels.index(b) > i and seg_cross(
                            a.leader[0], a.leader[1], b.leader[0], b.leader[1]):
                        bad.append('the leaders of %s and %s cross' % (a.text, b.text))
        for v in self.views:
            if not within(v.rect, (AX0 - 0.01, AY0 - 0.01, AX1 + 0.01, AY1 + 0.01)):
                bad.append('a view leaves the page')
        return bad

    def check(self):
        bad = self.problems()
        if bad:
            raise RuntimeError('%s: %s%s' % (self.name, '; '.join(bad[:5]),
                                             '; and %d more' % (len(bad) - 5) if len(bad) > 5 else ''))

    # -- SVG
    def svg(self):
        prj = self.prj
        uid = self.name
        o = ['<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm" viewBox="0 0 %s %s" id="%s" '
             'class="asm">' % (n(PAGE_W), n(PAGE_H), n(PAGE_W), n(PAGE_H), esc(uid)),
             '<title>%s</title>' % esc(self.heading), STYLE, '<defs>']
        for i, opt in enumerate(prj.options):
            o.append(pattern('%s-o%d' % (uid, i), *OPTION_STYLE[i]))
        for i, v in enumerate(self.views):
            x0, y0, x1, y1 = v.rect
            o.append('<clipPath id="%s-c%d"><rect x="%s" y="%s" width="%s" height="%s"/></clipPath>'
                     % (uid, i, n(x0), n(y0), n(x1 - x0), n(y1 - y0)))
        o.append('</defs>')
        o.append('<rect class="page" width="%s" height="%s"/>' % (n(PAGE_W), n(PAGE_H)))
        o.append('<text class="title" x="%s" y="%s">%s</text>' % (n(AX0), n(MARGIN + 4.6), esc(self.heading)))
        o.append('<text class="sub" x="%s" y="%s">%s</text>' % (n(AX0), n(MARGIN + 8.9), esc(self.subtitle())))
        for i, v in enumerate(self.views):
            o.append(self._view(i, v))
        o.append(self._legend())
        o.append('</svg>')
        return '\n'.join(o) + '\n'

    def subtitle(self):
        mains = [v for v in self.views if v.kind == 'main']
        s = 'Drawn %s times full size' % n(mains[0].scale)
        details = [v for v in self.views if v.kind == 'detail']
        if details:
            s += '; detail%s %s, %s times' % ('s' if len(details) > 1 else '',
                                               details[0].name if len(details) == 1 else '%s to %s' % (
                                                   details[0].name, details[-1].name), n(details[0].scale))
        if any(v.side == 'bottom' for v in mains):
            s += '. %s side: as seen with the board turned over left to right' % self.prj.sides['bottom']
        for v in self.views:
            if v.kind == 'locator':
                s += '. Overview: %s : 1, from the %s, with the views numbered' % (
                    n(v.scale), self.prj.sides[v.side].lower())
        return s + '. Written by %s: do not edit.' % self.prj.tool

    def _view(self, i, v):
        prj = self.prj
        x0, y0, x1, y1 = v.rect
        o = ['<g class="view %s" data-kind="%s" data-name="%s" data-side="%s" data-scale="%s" data-win="%s" '
             'data-org="%s">' % (v.kind, v.kind, esc(v.name), v.side, n(v.scale), ' '.join(n(c) for c in v.win),
                                 '%s %s' % (n(v.ox), n(v.oy))),
             '<text class="cap" x="%s" y="%s">%s</text>' % (n(x0), n(y0 - 1.4), esc(v.caption)),
             '<g clip-path="url(#%s-c%d)">' % (self.name, i)]
        for j, loop in enumerate(prj.loops):
            if hit(aabb(loop), v.win):
                o.append('<path class="%s" d="%s"/>' % ('board' if j == 0 else 'cut', v.poly(loop)))
        fps = [fp for fp in prj.fps if shown(fp, v)]
        fps.sort(key=lambda f: (f.kind != 'none', -f.area, natural(f.ref)))
        for fp in fps:
            o.append(self._footprint(fp, v) if v.kind != 'locator' else self._blob(fp, v))
        o.append('</g>')
        if v.frame or v.kind != 'main':
            o.append('<rect class="%s" x="%s" y="%s" width="%s" height="%s"/>'
                     % ('dframe' if v.kind == 'detail' else 'frame', n(x0), n(y0), n(x1 - x0), n(y1 - y0)))
        if v.kind == 'locator':
            wins = collections.OrderedDict()
            for m in [m for m in self.views if m.kind == 'main']:
                wins.setdefault(m.win, []).append(m.name)
            for win, names in wins.items():
                b = v.box(win)
                o.append('<rect class="lframe" x="%s" y="%s" width="%s" height="%s"/>'
                         % (n(b[0]), n(b[1]), n(b[2] - b[0]), n(b[3] - b[1])))
                o.append('<text class="lnum" x="%s" y="%s">%s</text>' % (n((b[0] + b[2]) / 2.0), n(b[1] + 3.4),
                                                                         esc(', '.join(names))))
        for d, (cx, cy), tbox, fr in self.tags:
            if d.parent is v:
                o.append('<rect class="dframe" x="%s" y="%s" width="%s" height="%s"/>'
                         % (n(fr[0]), n(fr[1]), n(fr[2] - fr[0]), n(fr[3] - fr[1])))
                o.append('<circle class="dtag" cx="%s" cy="%s" r="1.5"/>' % (n(cx), n(cy)))
                o.append('<text class="dlet" x="%s" y="%s">%s</text>' % (n(cx), n(cy + 0.86), esc(d.name)))
        for lab in self.labels:
            if lab.view is v and lab.leader:
                (ax, ay), (bx, by) = lab.leader
                o.append('<path class="lead" d="M%s %s L%s %s"/><circle class="leadend" cx="%s" cy="%s" r="0.32"/>'
                         % (n(ax), n(ay), n(bx), n(by), n(bx), n(by)))
        for lab in self.labels:
            if lab.view is v:
                cls = 'lref' if lab.light else 'ref' + (' dnp' if lab.fp.kind == 'dnp' else '')
                o.append('<text class="%s" data-ref="%s" x="%s" y="%s" font-size="%s" textLength="%s" '
                         'lengthAdjust="spacingAndGlyphs"%s>%s</text>'
                         % (cls, esc(lab.fp.ref), n(lab.cx), n(lab.cy + CAP * lab.size / 2.0), n(lab.size),
                            n(lab.tw), ' transform="rotate(-90 %s %s)"' % (n(lab.cx), n(lab.cy)) if lab.vert else '',
                            esc(lab.text)))
        o.append('</g>')
        return '\n'.join(o)

    def _blob(self, fp, v):
        if fp.side != v.side or fp.kind == 'none':
            return ''
        return '<path class="blob" d="%s"/>' % v.poly(fp.body)

    def _footprint(self, fp, v):
        how = shown(fp, v)
        mine = fp.ref in self.unit_refs
        pads = drawn_pads(fp, v, how)
        holes = ''.join('<path class="hole" d="%s"/>' % v.circle(p.pos, p.drill / 2.0) for p in pads if p.drill)
        if how == 'ghost':
            if not pads:
                return ''
            d = ' '.join(v.shape(s) for p in pads if p.kind != 'np_thru_hole' for s in p.shapes())
            return '<g class="ghost"><title>%s, through the board</title>%s%s</g>' % (
                esc(fp.ref), '<path class="pad" d="%s"/>' % d if d else '', holes)
        if fp.kind == 'none' or not mine:
            o = ['<g class="k-none"><title>%s</title>' % esc(self._tip(fp))]
            lines = fp.fab + fp.silk
            if lines:
                o.append('<path class="fab" d="%s"/>' % ' '.join(v.shape(s) for s in lines))
            d = ' '.join(v.shape(s) for p in pads if p.kind != 'np_thru_hole' for s in p.shapes())
            if d:
                o.append('<path class="pad" d="%s"/>' % d)
            o.append(holes + '</g>')
            return ''.join(o)
        cls = 'part k-%s' % fp.kind
        if fp.option is not None:
            cls += ' opt o%d' % fp.option
        o = ['<g class="%s" data-ref="%s" data-side="%s" data-at="%s %s %s"%s%s>' % (
            cls, esc(fp.ref), fp.side, n(fp.x), n(fp.y), n(fp.rot),
            ' data-twin="%s"' % esc(' '.join(fp.twins)) if fp.twins else '',
            ' data-copy="1"' if v.kind != 'main' else ''),
            '<title>%s</title>' % esc(self._tip(fp))]
        fill = ' fill="url(#%s-o%d)"' % (self.name, fp.option) if fp.option is not None and fp.kind == 'fitted' else ''
        o.append('<path class="%s"%s d="%s"/>' % ('obody' if fill else 'body', fill, v.poly(fp.body)))
        if fp.kind == 'dnp':
            b = fp._rect(fp.body)
            o.append('<path class="x" d="%s %s"/>' % (v.poly([b[0], b[2]], False), v.poly([b[1], b[3]], False)))
        elif fp.fab:
            o.append('<path class="fab" d="%s"/>' % ' '.join(v.shape(s) for s in fp.fab))
        info = fp.pin1()
        ones = info[1] if info else []
        d = ' '.join(v.shape(s) for p in pads if p not in ones and p.kind != 'np_thru_hole' for s in p.shapes())
        if d:                                     # an option part's pads carry its pattern too: on a small part
            o.append('<path class="%s"%s d="%s"/>' % ('opad' if fill else 'pad', fill, d))   # they are most of it
        for p in pads:
            if p in ones:
                o.append('<path class="pad p1" data-pad="%s" d="%s"/>' % (esc(p.num), ' '.join(v.shape(s)
                                                                                                for s in p.shapes())))
        o.append(holes)
        for m in marks(fp, v):
            if m[0] == 'dot':
                o.append('<circle class="pin1" cx="%s" cy="%s" r="%s"/>' % (n(m[1]), n(m[2]), n(m[3])))
            else:
                o.append('<text class="pn" x="%s" y="%s" font-size="%s"%s>%s</text>' % (
                    n(m[1]), n(m[2] + CAP * m[3] / 2.0), n(m[3]),
                    ' transform="rotate(-90 %s %s)"' % (n(m[1]), n(m[2])) if m[4] else '', esc(m[5])))
        o.append('</g>')
        return ''.join(o)

    def _tip(self, fp):
        prj = self.prj
        s = fp.ref
        if fp.twins:
            s += ' (%s)' % ', '.join(fp.twins)
        if fp.kind == 'none':
            return '%s: %s, no part' % (s, fp.value) if fp.value else s
        s += ': %s' % fp.value
        if fp.mpn:
            s += ', %s' % fp.mpn
        if fp.kind == 'dnp':
            s += ', not fitted (DNP)'
        elif fp.option is not None:
            s += ', %s option' % prj.options[fp.option]['name']
        return s

    def _legend(self):
        prj = self.prj
        kinds = set(fp.kind for fp in self.unit)
        items = [('fitted', 'Fitted' + (' on every board' if prj.options else ''))]
        for i, opt in enumerate(prj.options):
            if any(fp.option == i for fp in self.unit):
                items.append(('o%d' % i, '%s option: on option boards only' % opt['name']))
        if 'dnp' in kinds:
            items.append(('dnp', 'Not fitted (DNP): leave empty'))
        if any(fp.pin1() for fp in self.unit):
            items.append(('pin1', 'Pin 1: black pad, with a dot beside it. Two-pad part: black pad with the pin name'))
        if 'none' in kinds:
            words = [w for pre, w in prj.no_part.items() if any(fp.kind == 'none' and natural(fp.ref)[0] == pre
                                                                for fp in self.unit)]
            items.append(('none', 'No part' + (': ' + ', '.join(words) if words else '')))
        if any(lab.leader for lab in self.labels):
            items.append(('lead', 'Reference beside its part'))
        if any(v.kind == 'detail' for v in self.views):
            items.append(('detail', 'Drawn again, enlarged, as that detail'))
        if any(v.kind == 'main' and shown_ghost(self.prj, v) for v in self.views):
            items.append(('ghost', 'Pins of a part on the other side: solder here'))
        o = ['<g class="legend">']
        y0 = AY1 + 3.2
        o.append('<path class="rule" d="M%s %s L%s %s"/>' % (n(AX0), n(AY1 + 1.0), n(AX1), n(AY1 + 1.0)))
        x, y = AX0, y0 + 2.6
        for key, text in items:
            w = 9.0 + text_w(text, 2.6) + 6.0
            if x + w - 6.0 > AX1:
                x, y = AX0, y + 5.2
            o.append(self._swatch(key, x, y - 2.6))
            o.append('<text class="note" x="%s" y="%s">%s</text>' % (n(x + 9.0), n(y), esc(text)))
            x += w
        y += 5.2
        for line in self.extra_notes:
            o.append('<text class="note" x="%s" y="%s">%s</text>' % (n(AX0), n(y), esc(line)))
            y += 3.6
        o.append('</g>')
        return '\n'.join(o)

    def _swatch(self, key, x, y):
        """A 7 x 3.4 mm sample at x, y (its top left)."""
        box = 'M%s %s L%s %s L%s %s L%s %s Z' % (n(x), n(y), n(x + 7), n(y), n(x + 7), n(y + 3.4), n(x), n(y + 3.4))
        if key == 'fitted':
            return '<g class="part k-fitted"><path class="body" d="%s"/></g>' % box
        if key.startswith('o'):
            return '<g class="part k-fitted opt %s"><path class="obody" fill="url(#%s-%s)" d="%s"/></g>' % (
                key, self.name, key, box)
        if key == 'dnp':
            return ('<g class="part k-dnp"><path class="body" d="%s"/><path class="x" d="M%s %s L%s %s M%s %s L%s %s"/>'
                    '</g>' % (box, n(x), n(y), n(x + 7), n(y + 3.4), n(x + 7), n(y), n(x), n(y + 3.4)))
        if key == 'pin1':
            return ('<g class="part k-fitted"><path class="body" d="%s"/>'
                    '<path class="pad p1" d="M%s %s h1.6 v1 h-1.6 Z"/>'
                    '<circle class="pin1" cx="%s" cy="%s" r="0.5"/></g>' % (box, n(x - 0.6), n(y + 0.5), n(x + 2.0),
                                                                             n(y + 1.0)))
        if key == 'none':
            return '<g class="k-none"><circle class="pad" cx="%s" cy="%s" r="1.7"/></g>' % (n(x + 3.5), n(y + 1.7))
        if key == 'lead':
            return ('<path class="lead" d="M%s %s L%s %s"/><circle class="leadend" cx="%s" cy="%s" r="0.32"/>'
                    % (n(x + 0.5), n(y + 0.4), n(x + 6.5), n(y + 3.0), n(x + 6.5), n(y + 3.0)))
        if key == 'ghost':
            return ('<g class="ghost"><path class="pad" d="M%s %s h3 v3 h-3 Z"/><circle class="hole" cx="%s" cy="%s" '
                    'r="0.8"/></g>' % (n(x + 2.0), n(y + 0.2), n(x + 3.5), n(y + 1.7)))
        return '<rect class="dframe" x="%s" y="%s" width="7" height="3.4"/>' % (n(x), n(y))


def shown_ghost(prj, v):
    return any(shown(fp, v) == 'ghost' and any(p.kind == 'thru_hole' for p in drawn_pads(fp, v, 'ghost'))
               for fp in prj.fps)


def pack(blocks, x0, y0, w, h):
    """Put the blocks (views, each with a caption above) into a column, in rows. True if they fit."""
    if not blocks:
        return True
    wide = dict((id(b), max(b.w, text_w(b.caption, 2.8, bold=True))) for b in blocks)   # the caption needs room too
    if any(wide[id(b)] > w + 1e-6 for b in blocks):
        return False
    best = None
    orders = [list(blocks)]
    if len(blocks) <= 6:
        orders = [list(p) for p in itertools.permutations(blocks)]
    for order in orders:
        rows, row, used = [], [], 0.0
        for b in order:
            if row and used + 4.0 + wide[id(b)] > w + 1e-6:
                rows.append(row)
                row, used = [], 0.0
            used += (4.0 if row else 0.0) + wide[id(b)]
            row.append(b)
        rows.append(row)
        total = sum(CAP_H + max(b.h for b in r) for r in rows) + 3.0 * (len(rows) - 1)
        if total <= h + 1e-6 and (best is None or total < best[0] - 1e-6):
            best = (total, rows)
    if best is None:
        return False
    y = y0
    for r in best[1]:
        x = x0
        for b in r:
            b.put(x, y + CAP_H)
            x += wide[id(b)] + 4.0
        y += CAP_H + max(b.h for b in r) + 3.0
    return True


def pattern(pid, kind, colour):
    if kind == 'lines':
        body = ('<path d="M-0.3 1.5 L1.5 -0.3 M-0.3 0.3 L0.3 -0.3 M0.9 1.5 L1.5 0.9" stroke="%s" '
                'stroke-width="0.22"/>' % colour)
        size = 1.2
    elif kind == 'dots':
        body = '<circle cx="0.55" cy="0.55" r="0.26" fill="%s"/>' % colour
        size = 1.1
    elif kind == 'cross':
        body = '<path d="M0 0.7 H1.4 M0.7 0 V1.4" stroke="%s" stroke-width="0.2"/>' % colour
        size = 1.4
    else:
        body = '<path d="M0 0.6 H1.2" stroke="%s" stroke-width="0.24"/>' % colour
        size = 1.2
    return ('<pattern id="%s" width="%s" height="%s" patternUnits="userSpaceOnUse"><rect width="%s" height="%s" '
            'fill="#fff"/>%s</pattern>' % (esc(pid), n(size), n(size), n(size), n(size), body))


STYLE = """<style>
svg.asm{font-family:Arial,Helvetica,sans-serif}
svg.asm .page{fill:#fff}
svg.asm .title{font-size:4.2px;font-weight:bold;fill:#111}
svg.asm .sub{font-size:2.6px;fill:#444}
svg.asm .cap{font-size:2.8px;font-weight:bold;fill:#222}
svg.asm .note{font-size:2.6px;fill:#222}
svg.asm .rule{stroke:#999;stroke-width:.2;fill:none}
svg.asm .board{fill:#f2f4ef;stroke:#222;stroke-width:.4;stroke-linejoin:round}
svg.asm .cut{fill:#cfd3d8;stroke:#555;stroke-width:.2}
svg.asm .frame{fill:none;stroke:#666;stroke-width:.2}
svg.asm .dframe{fill:none;stroke:#0a7d4f;stroke-width:.35;stroke-dasharray:1.8 .9}
svg.asm .dtag{fill:#0a7d4f}
svg.asm .dlet{font-size:2.4px;font-weight:bold;fill:#fff;text-anchor:middle}
svg.asm .lframe{fill:none;stroke:#111;stroke-width:.3}
svg.asm .lnum{font-size:2.6px;font-weight:bold;fill:#111;text-anchor:middle;paint-order:stroke;stroke:#fff;stroke-width:.6px}
svg.asm .blob{fill:#8d949c}
svg.asm .body{fill:#fff;stroke:#111;stroke-width:.28;stroke-linejoin:round}
svg.asm .obody{stroke:#111;stroke-width:.55;stroke-linejoin:round}
svg.asm .opad{stroke:#111;stroke-width:.3;stroke-linejoin:round}
svg.asm .o0 .obody,svg.asm .o0 .opad{stroke:#1a56b0}
svg.asm .o1 .obody,svg.asm .o1 .opad{stroke:#b05a00}
svg.asm .o2 .obody,svg.asm .o2 .opad{stroke:#2b7a3d}
svg.asm .o3 .obody,svg.asm .o3 .opad{stroke:#7a3d8a}
svg.asm .fab{fill:none;stroke:#111;stroke-width:.16;stroke-linejoin:round}
svg.asm .pad{fill:#b9bdc4}
svg.asm .p1{fill:#111}
svg.asm .pin1{fill:#111}
svg.asm .pn{fill:#fff;font-weight:bold;text-anchor:middle}
svg.asm .hole{fill:#fff;stroke:#777;stroke-width:.12}
svg.asm .k-dnp .body{fill:none;stroke:#8a1c1c;stroke-width:.26;stroke-dasharray:1.1 .7}
svg.asm .k-dnp .pad{fill:none;stroke:#b08a8a;stroke-width:.14}
svg.asm .k-dnp .p1{fill:#8a1c1c;stroke:none}
svg.asm .k-dnp .pin1{fill:#8a1c1c}
svg.asm .k-dnp .x{fill:none;stroke:#8a1c1c;stroke-width:.16}
svg.asm .k-none .pad{fill:#dde0e4}
svg.asm .k-none .fab{fill:none;stroke:#a9afb6;stroke-width:.14}
svg.asm .k-none .hole{fill:#fff;stroke:#a9afb6;stroke-width:.16}
svg.asm .ghost .pad{fill:#eceef0;stroke:#555;stroke-width:.2;stroke-dasharray:.7 .4}
svg.asm .ref{fill:#000;text-anchor:middle;paint-order:stroke;stroke:#fff;stroke-width:.55px;stroke-linejoin:round}
svg.asm .ref.dnp{fill:#8a1c1c;stroke-width:.9px}
svg.asm .lref{fill:#6f767e;text-anchor:middle}
svg.asm .lead{fill:none;stroke:#000;stroke-width:.2}
svg.asm .leadend{fill:#000}
</style>"""


# ---------------------------------------------------------------- a project's drawings
def clusters(fps, gap):
    groups = []
    for fp in fps:
        near = [g for g in groups if any(box_gap(fp.extent, o.extent) <= gap for o in g)]
        for g in near:
            groups.remove(g)
        groups.append(sum(near, []) + [fp])
    return groups


def extent_of(fps):
    ext = None
    for fp in fps:
        ext = fp.extent if ext is None else union(ext, fp.extent)
    return ext


def pair(a_name, a, b_name, b):
    """Check that two units hold the same design, and note each footprint's twin. Returns how much higher the
    twin's reference numbers are, or None if there is no one figure."""
    why = '%s and %s are not the same design' % (a_name, b_name)
    if len(a) != len(b):
        raise RuntimeError('%s: %d and %d footprints' % (why, len(a), len(b)))
    ea, eb = extent_of(a), extent_of(b)
    dx, dy = eb[0] - ea[0], eb[1] - ea[1]
    left, steps = list(b), set()
    for fa in a:
        m = [fb for fb in left if fb.lib == fa.lib and fb.side == fa.side and abs(fb.x - fa.x - dx) < 0.005
             and abs(fb.y - fa.y - dy) < 0.005 and abs((fb.rot - fa.rot + 180.0) % 360.0 - 180.0) < 0.01]
        if not m:
            raise RuntimeError('%s: %s has no twin at the same place' % (why, fa.ref))
        fb = m[0]
        left.remove(fb)
        if (fa.value, fa.mpn, fa.kind) != (fb.value, fb.mpn, fb.kind):
            raise RuntimeError('%s: %s and %s differ in value, part number or fitting' % (why, fa.ref, fb.ref))
        fa.twins.append(fb.ref)
        (pa, na), (pb, nb) = natural(fa.ref), natural(fb.ref)
        steps.add(nb - na if pa == pb else None)
    return steps.pop() if len(steps) == 1 else None


def make_drawings(prj):
    """The project's drawings, laid out at one scale, labelled and checked."""
    rev = ', Rev %s' % prj.rev if prj.rev else ''
    bb = prj.board.bbox
    drawings = []
    if prj.cfg.get('drawings'):
        covered = set()
        for d in prj.cfg['drawings']:
            units = [[fp for fp in prj.fps if fp.sheet == sh] for sh in d['sheets']]
            first, notes = units[0], []
            if not first:
                raise RuntimeError('%s: the sheet %s has no footprint on the board' % (d['file'], d['sheets'][0]))
            for sh, other in zip(d['sheets'][1:], units[1:]):
                step = pair(d['sheets'][0], first, sh, other)
                eg = sorted((fp for fp in first if fp.kind != 'none'), key=lambda f: natural(f.ref))
                if step is not None and eg:
                    notes.append('Drawn with the references of %s. %s is the same design with references %d '
                                 'higher: %s for %s.' % (d['sheets'][0], sh, step, eg[0].twins[-1], eg[0].ref))
                else:
                    notes.append('Drawn with the references of %s. %s is the same design; the pick list has its '
                                 'references.' % (d['sheets'][0], sh))
            groups = sorted(clusters(first, VIEW_GAP), key=lambda g: (extent_of(g)[1], extent_of(g)[0]))
            mains = []
            for g in groups:
                win = grow(extent_of(g), UNIT_MARGIN)
                win = (max(win[0], bb[0]), max(win[1], bb[1]), min(win[2], bb[2]), min(win[3], bb[3]))
                for side in ('top', 'bottom'):
                    if any(fp.side == side for fp in g):
                        mains.append((side, win, '%s, VIEW %d' % (prj.sides[side].upper(), len(mains) + 1)))
            dr = Drawing(prj, d['file'], '%s%s: assembly, %s' % (prj.title, rev, d.get('title', d['file'])), first,
                         mains, notes)
            dr.label, dr.sheets, dr.units = d.get('title', d['file']), list(d['sheets']), units
            drawings.append(dr)
            covered |= set(fp.ref for u in units for fp in u)
        left = sorted((fp.ref for fp in prj.parts if fp.ref not in covered), key=natural)
        if left:
            raise RuntimeError('%s: on none of the drawings in assembly.json: %s' % (prj.name, compact(left)))
    else:
        for fp in prj.fps:                       # a connector may stand out past the board's edge
            bb = union(bb, fp.box)
        win = grow(bb, BOARD_MARGIN)
        for side in ('top', 'bottom'):
            unit = [fp for fp in prj.fps if fp.side == side]
            if not unit:
                continue
            dr = Drawing(prj, '%s_%s' % (prj.name, side), '%s%s: assembly, %s side'
                         % (prj.title, rev, prj.sides[side].lower()), unit,
                         [(side, win, '%s SIDE' % prj.sides[side].upper())])
            dr.label, dr.sheets, dr.units = prj.sides[side], [], [unit]
            drawings.append(dr)
    names = [dr.name for dr in drawings]
    if len(set(names)) != len(names):
        raise RuntimeError('%s: two drawings share a name' % prj.name)
    why = ''
    for scale in SCALES:
        ok = True
        for dr in drawings:
            forced = set()
            while True:
                if not dr.plan(scale, forced):
                    ok = False
                    break
                try:
                    dr.place_labels()
                    break
                except NeedDetail as e:
                    why = 'no room for the label of %s' % e.fp.ref
                    if e.view.kind != 'main' or e.fp.ref in forced:
                        ok = False
                        break
                    forced.add(e.fp.ref)
            if not ok:
                break
        if ok:
            for dr in drawings:
                dr.check()
            return drawings
    raise RuntimeError('%s: the drawings fit an %s page at no scale%s' % (prj.name, PAGE, ' (%s)' % why if why else ''))


# ---------------------------------------------------------------- the pick list
SIDE_IX = {'top': 0, 'bottom': 1}
ORDER_TEXT = ('The rows are sorted for kitting and for finding a part. The %(top)s side comes first, then the '
              '%(bottom)s. On each side the surface-mount parts run from the smallest body to the largest, and the '
              'through-hole parts come last. Rows of one body size are in reference order.')
PATTERN_WORD = {'lines': 'slanted lines', 'dots': 'dots', 'cross': 'a grid', 'bars': 'level lines'}


def plural(count, word):
    return '%d %s%s' % (count, word, '' if count == 1 else 's')


def rows_for(prj, fps):
    """(fitted rows, DNP rows) for some footprints: one row per part number, in placing order."""
    groups = collections.OrderedDict()
    for fp in sorted(fps, key=lambda f: natural(f.ref)):
        if fp.kind != 'none':
            empty = fp.kind == 'dnp'              # an empty place is listed by side; a part number has one row
            groups.setdefault((empty, fp.mpn or (fp.value, fp.lib), fp.side if empty else ''), []).append(fp)
    fitted, dnp = [], []
    for (is_dnp, _, _), g in groups.items():
        values, packs = [], []
        for f in g:
            if f.value not in values:
                values.append(f.value)
            if package(f.lib) not in packs:
                packs.append(package(f.lib))
        refs = [f.ref for f in g]
        row = dict(mpn=g[0].mpn, value=' / '.join(values), package=' / '.join(packs), fps=g, refs=refs,
                   sides=sorted(set(f.side for f in g), key=SIDE_IX.get), note=prj.note(refs, g[0].mpn))
        (dnp if is_dnp else fitted).append(row)

    def key(r):
        return (min(SIDE_IX[s] for s in r['sides']), any(f.tht for f in r['fps']),
                round(min(f.area for f in r['fps']), 3), natural(r['refs'][0]))
    return sorted(fitted, key=key), sorted(dnp, key=key)


def no_part(prj, fps):
    words = []
    for pre, word in prj.no_part.items():
        c = sum(1 for f in fps if f.kind == 'none' and natural(f.ref)[0] == pre)
        if c:
            words.append(plural(c, word))
    rest = sum(1 for f in fps if f.kind == 'none' and natural(f.ref)[0] not in prj.no_part)
    if rest:
        words.append(plural(rest, 'other footprint'))
    return 'No part goes on: %s.' % ', '.join(words) if words else ''


def stays(count):
    return plural(count, 'place') + (' stays' if count == 1 else ' stay')


def dnp_table(prj, dnp, twins=None):
    rows = []
    for r in dnp:
        cell = compact(r['refs']) + (twins(r) if twins else '')
        rows.append(dict(cells=[cell, r['value'], r['mpn'] or 'none', r['package'],
                                ', '.join(prj.sides[s] for s in r['sides']), r['note']],
                         refs=r['refs'] + [t for f in r['fps'] for t in f.twins]))
    return dict(caption='Not fitted (DNP): these places stay empty',
                head=['References', 'Value', 'Part number', 'Package', 'Side', 'Note'], rows=rows)


def pick_doc(prj, drawings):
    """The pick list as data: the Markdown file and the HTML page are both written from it."""
    rev = ', Rev %s' % prj.rev if prj.rev else ''
    doc = dict(title='%s%s: pick list' % (prj.title, rev), intro=[], bullets=[], sections=[],
               order=ORDER_TEXT % dict(top=prj.sides['top'].lower(), bottom=prj.sides['bottom'].lower()) +
               (' ' + prj.order_note.strip() if prj.order_note.strip() else ''))
    names = ['`%s.svg`' % dr.name for dr in drawings]
    files = names[0] if len(names) == 1 else '%s and %s' % (', '.join(names[:-1]), names[-1])
    doc['intro'].append('Written by `%s` from the board, the schematic and `assembly.json`. Do not '
                        'edit it: change those and run the tool again. The drawings are %s. '
                        '`%s_assembly.html` shows them beside this list.' % (prj.tool, files, prj.name))
    if prj.cfg.get('drawings'):
        total = collections.OrderedDict()
        for dr in drawings:
            fitted, dnp = rows_for(prj, dr.unit)
            many = len(dr.units) > 1

            def twins(r, dr=dr):
                if len(dr.units) < 2:
                    return ''
                return ' (%s)' % '; '.join('%s: %s' % (sh, compact([f.twins[i] for f in r['fps']]))
                                           for i, sh in enumerate(dr.sheets[1:]))
            rows = []
            for i, r in enumerate(fitted):
                rows.append(dict(cells=[str(i + 1), r['mpn'] or 'none', r['value'], r['package'],
                                        ', '.join(prj.sides[s] for s in r['sides']), compact(r['refs']) + twins(r),
                                        str(len(r['refs'])), r['note']],
                                 refs=r['refs'] + [t for f in r['fps'] for t in f.twins]))
                t = total.setdefault(r['mpn'] or r['value'], dict(row=r, per={}, refs=[]))
                t['per'][dr.name] = len(r['refs'])
                t['refs'] += rows[-1]['refs']
            count = sum(len(r['refs']) for r in fitted)
            empty = sum(len(r['refs']) for r in dnp)
            lines = ['Drawing: `%s.svg`. %s on the panel%s. Each takes %s%s.' % (
                dr.name, {1: 'One', 2: 'Two', 3: 'Three'}.get(len(dr.units), str(len(dr.units))),
                ': ' + ' and '.join(dr.sheets) if many else '', plural(count, 'part'),
                '; %s empty' % stays(empty) if empty else '')]
            lines += dr.extra_notes
            tables = [dict(caption='', head=['Row', 'Part number', 'Value', 'Package', 'Side', 'References',
                                             'Each', 'Note'], rows=rows)]
            if dnp:
                tables.append(dnp_table(prj, dnp, twins))
            doc['sections'].append(dict(heading=dr.label, drawing=dr.name, lines=lines, tables=tables,
                                        tail=[no_part(prj, dr.unit)]))
        head = ['Part number', 'Value', 'Package'] + [
            dr.label + (' (x%d)' % len(dr.units) if len(dr.units) > 1 else '') for dr in drawings] + ['Panel']
        rows = []
        for key, t in total.items():
            per = [t['per'].get(dr.name, 0) for dr in drawings]
            rows.append(dict(cells=[t['row']['mpn'] or 'none', t['row']['value'], t['row']['package']] +
                             [str(c) if c else '' for c in per] +
                             [str(sum(c * len(dr.units) for c, dr in zip(per, drawings)))], refs=t['refs']))
        parts = sum(int(r['cells'][-1]) for r in rows)
        doc['bullets'].append('The panel takes %s on %s. The table at the end counts them.'
                              % (plural(parts, 'part'), plural(len(rows), 'part number')))
        doc['sections'].append(dict(heading='Whole panel', drawing=None,
                                    lines=['Parts for each design, and for one panel.'],
                                    tables=[dict(caption='', head=head, rows=rows)], tail=[]))
    else:
        fitted, dnp = rows_for(prj, prj.fps)
        opts = prj.options
        rows = []
        for i, r in enumerate(fitted):
            plain = [f.ref for f in r['fps'] if f.option is None]
            cell = compact(plain)
            for j, opt in enumerate(opts):
                mine = [f.ref for f in r['fps'] if f.option == j]
                if mine:
                    cell += ('; ' if cell else '') + '%s option: %s' % (opt['name'], compact(mine))
            qty = [str(len(plain)), str(len(r['refs']))] if opts else [str(len(r['refs']))]
            rows.append(dict(cells=[str(i + 1), r['mpn'] or 'none', r['value'], r['package'],
                                    ', '.join(prj.sides[s] for s in r['sides']), cell] + qty + [r['note']],
                             refs=r['refs']))
        plain = sum(1 for f in prj.parts if f.kind == 'fitted' and f.option is None)
        every = sum(1 for f in prj.parts if f.kind == 'fitted')
        if opts:
            doc['bullets'].append('A plain board takes %s. An option board takes %d: it has every option.'
                                  % (plural(plain, 'part'), every))
            for j, opt in enumerate(opts):
                doc['bullets'].append('%s option, drawn with %s in the body: %s. Leave these off a plain board.'
                                      % (opt['name'], PATTERN_WORD[OPTION_STYLE[j][0]], compact(opt['refs'])))
        else:
            doc['bullets'].append('The board takes %s.' % plural(every, 'part'))
        empty = sum(len(r['refs']) for r in dnp)
        if empty:
            doc['bullets'].append('%s empty on every board (DNP).' % stays(empty))
        tables = [dict(caption='', head=['Row', 'Part number', 'Value', 'Package', 'Side', 'References'] +
                       (['Plain board', 'Option board'] if opts else ['Quantity']) + ['Note'], rows=rows)]
        if dnp:
            tables.append(dnp_table(prj, dnp))
        doc['sections'].append(dict(heading='Parts', drawing=None, lines=[], tables=tables, tail=[no_part(prj, prj.fps)]))
    doc['bullets'] += list(prj.cfg.get('remarks', []))
    return doc


def markdown(doc):
    def cell(s):
        return str(s).replace('|', '\\|').replace('\n', ' ')
    o = ['# %s' % doc['title'], '']
    for p in doc['intro']:
        o += [p, '']
    o += ['- %s' % b for b in doc['bullets']] + ([''] if doc['bullets'] else [])
    o += ['## Order of the rows', '', doc['order'], '']
    for s in doc['sections']:
        o += ['## %s' % s['heading'], '']
        for line in s['lines']:
            o += [line, '']
        for t in s['tables']:
            if t['caption']:
                o += ['**%s**' % t['caption'], '']
            o.append('| ' + ' | '.join(t['head']) + ' |')
            o.append('| ' + ' | '.join('---' for _ in t['head']) + ' |')
            o += ['| ' + ' | '.join(cell(c) for c in r['cells']) + ' |' for r in t['rows']]
            o.append('')
        for line in s['tail']:
            if line:
                o += [line, '']
    return '\n'.join(o).rstrip('\n') + '\n'


# ---------------------------------------------------------------- the HTML page
PAGE_CSS = """
*{box-sizing:border-box}
body{margin:0;font:14px/1.4 Arial,Helvetica,sans-serif;color:#111;background:#fff;display:flex;flex-direction:column;height:100vh}
header{padding:8px 14px;border-bottom:1px solid #bbb}
h1{font-size:18px;margin:0}
h2{font-size:15px;margin:16px 0 4px}
p{margin:4px 0}
ul{margin:4px 0;padding-left:20px}
code{font-family:Consolas,Menlo,monospace;font-size:.95em}
main{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,11fr) minmax(360px,10fr)}
#drawings{overflow:auto;padding:8px 10px}
#list{overflow:auto;padding:4px 12px 24px;border-left:1px solid #bbb}
.tabs{margin:0 0 6px}
.tabs button{font:inherit;padding:3px 12px;margin-right:4px;border:1px solid #888;border-radius:3px;background:#f2f2f2;cursor:pointer}
.tabs button.on{background:#222;color:#fff}
.sheet.off{display:none}
.sheet svg{display:block;width:100%;height:auto;border:1px solid #ccc}
.sheet .part{cursor:pointer}
table{border-collapse:collapse;width:100%;font-size:12px;line-height:1.3;margin:4px 0 10px}
caption{text-align:left;font-weight:bold;padding:6px 0 2px}
th,td{border:1px solid #bbb;padding:2px 4px;text-align:left;vertical-align:top}
.c-part-number{white-space:nowrap}
td.c-package{overflow-wrap:anywhere}
.c-references{min-width:8em}
.c-note{min-width:12em}
th{background:#eee}
tr[data-refs]{cursor:pointer}
tr[data-refs]:hover td{background:#eef3f8}
tr.sel td{background:#ffe24a}
svg.asm .part.hl .body,svg.asm .part.hl .obody{fill:#ffe24a;stroke:#d40000;stroke-width:.7}
svg.asm .part.hl .pad,svg.asm .part.hl .opad{fill:#e07800}
svg.asm .part.hl .p1{fill:#111}
svg.asm text.hl{fill:#d40000;font-weight:bold}
.ptitle{display:none}
@media print{
@page{size:%(page)s landscape;margin:0}
body{display:block;height:auto}
header,.tabs{display:none}
.ptitle{display:block;font-size:16px;font-weight:bold;margin:0 0 6px}
main{display:block}
#drawings{overflow:visible;padding:0;border:0}
#list{overflow:visible;padding:10mm 12mm;border:0}
.sheet,.sheet.off{display:block;break-after:page;page-break-after:always;break-inside:avoid}
.sheet svg{border:0;width:%(w)smm;height:%(h)smm}
tr{break-inside:avoid;page-break-inside:avoid}
tr.sel td,svg.asm .part.hl .body,svg.asm .part.hl .obody{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
"""

PAGE_JS = """
(function () {
  var each = function (list, f) { Array.prototype.forEach.call(list, f); };
  var sheets = document.querySelectorAll('.sheet'), tabs = document.querySelectorAll('.tabs button');
  var rows = document.querySelectorAll('tr[data-refs]');
  function show(name) {
    each(sheets, function (s) { s.classList.toggle('off', s.getAttribute('data-name') !== name); });
    each(tabs, function (b) { b.classList.toggle('on', b.getAttribute('data-name') === name); });
  }
  function pick(row, scroll) {
    each(document.querySelectorAll('.hl, .sel'), function (e) { e.classList.remove('hl'); e.classList.remove('sel'); });
    row.classList.add('sel');
    var first = null, seen = false;
    row.getAttribute('data-refs').split(' ').forEach(function (ref) {
      each(document.querySelectorAll('.sheet [data-ref="' + ref + '"]'), function (e) {
        var sheet = e.closest('.sheet');
        e.classList.add('hl');
        first = first || sheet;
        seen = seen || !sheet.classList.contains('off');
      });
    });
    if (first && !seen) { show(first.getAttribute('data-name')); }
    if (scroll) { row.scrollIntoView({block: 'center'}); }
  }
  each(tabs, function (b) { b.addEventListener('click', function () { show(b.getAttribute('data-name')); }); });
  each(rows, function (row) { row.addEventListener('click', function () { pick(row, false); }); });
  each(document.querySelectorAll('.sheet .part'), function (part) {
    part.addEventListener('click', function () {
      var ref = ' ' + part.getAttribute('data-ref') + ' ';
      for (var i = 0; i < rows.length; i++) {
        if ((' ' + rows[i].getAttribute('data-refs') + ' ').indexOf(ref) >= 0) { pick(rows[i], true); break; }
      }
    });
  });
  if (tabs.length) { show(tabs[0].getAttribute('data-name')); }
})();
"""


def rich(s):
    """Escaped text, with `code` spans."""
    return re.sub(r'`([^`]*)`', r'<code>\1</code>', esc(s))


def page(prj, drawings, svgs, doc):
    rev = ', Rev %s' % prj.rev if prj.rev else ''
    o = ['<!DOCTYPE html>', '<html lang="en">', '<head>', '<meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width, initial-scale=1">',
         '<title>%s</title>' % esc('%s%s: assembly' % (prj.title, rev)),
         '<style>%s</style>' % (PAGE_CSS.replace('%(page)s', PAGE).replace('%(w)s', n(PAGE_W))
                                .replace('%(h)s', n(PAGE_H - 0.5))), '</head>', '<body>', '<header>',
         '<h1>%s</h1>' % esc('%s%s: assembly drawings and pick list' % (prj.title, rev)),
         '<p class="how">Click a row to mark its parts on the drawing. Click a part to find its row. The page '
         'prints as the drawings, one to a page, then the list.</p>', '</header>', '<main>',
         '<section id="drawings">', '<div class="tabs">']
    for dr in drawings:
        o.append('<button type="button" data-name="%s">%s</button>' % (esc(dr.name), esc(dr.label)))
    o.append('</div>')
    for dr in drawings:
        o.append('<div class="sheet" data-name="%s">' % esc(dr.name))
        o.append(svgs[dr.name].rstrip('\n'))
        o.append('</div>')
    o += ['</section>', '<section id="list">',
          '<p class="ptitle">%s</p>' % esc(doc['title'])]
    for p in doc['intro']:
        o.append('<p>%s</p>' % rich(p))
    if doc['bullets']:
        o.append('<ul>' + ''.join('<li>%s</li>' % rich(b) for b in doc['bullets']) + '</ul>')
    o.append('<h2>Order of the rows</h2>')
    o.append('<p>%s</p>' % rich(doc['order']))
    for s in doc['sections']:
        o.append('<h2>%s</h2>' % esc(s['heading']))
        for line in s['lines']:
            o.append('<p>%s</p>' % rich(line))
        for t in s['tables']:
            o.append('<table>')
            if t['caption']:
                o.append('<caption>%s</caption>' % esc(t['caption']))
            cls = ['c-' + re.sub(r'[^a-z0-9]+', '-', h.lower()).strip('-') for h in t['head']]
            o.append('<thead><tr>%s</tr></thead>' % ''.join('<th class="%s">%s</th>' % (c, esc(h))
                                                              for c, h in zip(cls, t['head'])))
            o.append('<tbody>')
            for r in t['rows']:
                o.append('<tr data-refs="%s">%s</tr>' % (esc(' '.join(r['refs'])),
                                                         ''.join('<td class="%s">%s</td>' % (k, esc(c))
                                                                 for k, c in zip(cls, r['cells']))))
            o.append('</tbody></table>')
        for line in s['tail']:
            if line:
                o.append('<p>%s</p>' % rich(line))
    o += ['</section>', '</main>', '<script>%s</script>' % PAGE_JS, '</body>', '</html>']
    return '\n'.join(o) + '\n'


# ---------------------------------------------------------------- command line
def build(folder, out=None, shared=None, shared_name=''):
    """{path: text} of everything a run writes for one board folder, and a line that says what it holds. The
    files go into the folder's own assembly folder, or into out/<board>."""
    prj = Project(folder, shared, shared_name)
    set_page(prj.cfg.get('page', 'A4'))
    drawings = make_drawings(prj)
    out = os.path.join(out, prj.name) if out else os.path.join(prj.dir, 'assembly')
    files = collections.OrderedDict()
    svgs = collections.OrderedDict((dr.name, dr.svg()) for dr in drawings)
    for name, text in svgs.items():
        files[os.path.join(out, name + '.svg')] = text
    doc = pick_doc(prj, drawings)
    files[os.path.join(out, prj.name + '_pick_list.md')] = markdown(doc)
    files[os.path.join(out, prj.name + '_assembly.html')] = page(prj, drawings, svgs, doc)
    mains = [v for dr in drawings for v in dr.views if v.kind == 'main']
    details = [v for dr in drawings for v in dr.views if v.kind == 'detail']
    said = '%s: %d drawings at %s:1, %d detail views, %d references placed (%d with a leader); %d fitted, %d DNP' % (
        prj.name, len(drawings), n(mains[0].scale), len(details),
        sum(1 for dr in drawings for lab in dr.labels if not lab.light),
        sum(1 for dr in drawings for lab in dr.labels if lab.leader),
        sum(1 for f in prj.parts if f.kind == 'fitted'), sum(1 for f in prj.parts if f.kind == 'dnp'))
    return files, said


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a in ('-h', '--help') for a in args):
        print(__doc__)
        return 0
    try:
        opts, folders = split_args(args, flags=('--check',), valued=('--out', '--settings'))
        if not folders:
            raise ValueError('no board folder given')
    except ValueError as e:
        print('ERROR: %s (usage: %s)' % (e, USAGE), file=sys.stderr)
        return 2
    check, stale = '--check' in opts, 0
    try:
        shared, shared_name = {}, ''
        if '--settings' in opts:
            shared_name = shown_path(opts['--settings'])
            if not os.path.isfile(opts['--settings']):
                raise RuntimeError('the settings file %s does not exist' % shared_name)
            shared = read_settings(opts['--settings'], shared_name)
        built = [build(folder, opts.get('--out'), shared, shared_name) for folder in folders]
        names = [path for files, _ in built for path in files]     # every board first: an error writes nothing
        if len(set(os.path.normcase(os.path.abspath(p)) for p in names)) != len(names):
            raise RuntimeError('two of the boards would write the same file: give each project its own name')
        for files, said in built:
            for path, text in files.items():
                old = None
                if os.path.exists(path):
                    try:
                        old = io.open(path, encoding='utf-8', newline='').read()
                    except UnicodeDecodeError:
                        old = ''
                if old is not None and old.replace('\r\n', '\n') == text:
                    print('unchanged  %s' % shown_path(path))
                    continue
                stale += 1
                if check:
                    print('differs    %s' % shown_path(path))
                    continue
                if not os.path.isdir(os.path.dirname(path)):
                    os.makedirs(os.path.dirname(path))
                with io.open(path, 'w', encoding='utf-8', newline='') as f:
                    f.write(text)
                print('written    %s' % shown_path(path))
            print(said)
    except Exception as e:                       # one line, never a traceback
        if os.environ.get('ASSEMBLY_DEBUG'):
            raise
        text = ' '.join(str(e).split())
        if not text or isinstance(e, (KeyError, IndexError, AttributeError, TypeError, AssertionError)):
            text = ('%s: %s' % (type(e).__name__, text)).rstrip(': ')
        print('ERROR: %s' % text, file=sys.stderr)
        return 2
    return 1 if check and stale else 0


if __name__ == '__main__':
    sys.exit(main())
