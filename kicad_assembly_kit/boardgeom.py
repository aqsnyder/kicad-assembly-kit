"""boardgeom: the outline and the footprints of a .kicad_pcb, read without pcbnew.

    from kicad_assembly_kit import boardgeom
    b = boardgeom.Board('hw/board/board.kicad_pcb')
    b.outline      # [('line', p, q) | ('arc', start, mid, end) | ('circle', centre, radius) | ('poly', [p...])
                   #  | ('pline', [p...])]: a closed polygon, an open line of many points
    b.bbox         # (x0, y0, x1, y1) of the outline, board mm (y down, as in the board editor); None: no outline
    b.footprints   # [Footprint]: ref, value, lib_id, side, x, y, rot, scale, box, drill, dnp
    b.stackup      # [(layer, type, thickness mm or None, material)], top to bottom; b.finish, b.thickness

The outline is every graphic on Edge.Cuts, the board's own and those inside footprints (a footprint's graphics
are stored in its own frame: they are scaled, turned and moved to the board here). Reads the boards of KiCad 9, 10
and 11. An ellipse and a rounded rectangle come as polygons, part of an ellipse as a line of many points. Standard
library and this package's parser only; the board file is read, never written.
"""
import math
import re
import sys

from . import sexp as D


def _xy(node):
    return (float(node[1]), float(node[2]))


def _turn(p, deg):
    """A footprint-frame point turned by the footprint's angle, the way KiCad does it (y points down)."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c + p[1] * s, p[1] * c - p[0] * s)


def arc_points(start, mid, end, n=24):
    """Points along the arc through three points (for extents and for drawing it as a polyline)."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [start, mid, end]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a0, a1, a2 = (math.atan2(p[1] - uy, p[0] - ux) for p in (start, mid, end))
    two_pi = 2 * math.pi
    sweep = (a2 - a0) % two_pi                         # go from a0 to a2 through a1: pick the turn that passes it
    if (a1 - a0) % two_pi > sweep:
        sweep -= two_pi
    return [(ux + r * math.cos(a0 + sweep * i / n), uy + r * math.sin(a0 + sweep * i / n)) for i in range(n + 1)]


def rect_points(p, q, radius=0.0, n=12):
    """The corners of a rectangle given by two opposite ones. With a corner radius, points along its outline."""
    (x0, y0), (x1, y1) = p, q
    r = min(radius, abs(x1 - x0) / 2, abs(y1 - y0) / 2)
    if r <= 0:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    out = []
    for cx, cy, a in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        out += [(cx + r * math.cos(math.radians(a + 90.0 * i / n)), cy + r * math.sin(math.radians(a + 90.0 * i / n)))
                for i in range(n + 1)]
    return out


def ellipse_points(centre, major, minor, rot=0.0, start=0.0, end=360.0, n=96):
    """Points along an ellipse, or the part of it from start to end (degrees round the ellipse from its major axis,
    which stands at rot from the x axis; all of them turn from x to y). Its outermost points are among them."""
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    a0, sweep = math.radians(start), math.radians((end - start) % 360.0 or 360.0)
    turns = [sweep * i / n for i in range(n + 1)]
    for a in (math.atan2(-minor * s, major * c), math.atan2(minor * c, major * s)):
        turns += [t for t in ((a - a0) % (2 * math.pi), (a + math.pi - a0) % (2 * math.pi)) if t < sweep]
    out = []
    for t in sorted(turns):
        x, y = major * math.cos(a0 + t), minor * math.sin(a0 + t)
        out.append((centre[0] + x * c - y * s, centre[1] + x * s + y * c))
    return out


def graphic(node):
    """The shape of a gr_... or fp_... graphic, in the frame it is written in. None for one that is no shape."""
    kind = str(node[0])[3:]
    if kind == 'line':
        return ('line', _xy(D.first(node, 'start')), _xy(D.first(node, 'end')))
    if kind == 'rect':
        radius = D.first(node, 'radius')
        return ('poly', rect_points(_xy(D.first(node, 'start')), _xy(D.first(node, 'end')),
                                    float(radius[1]) if radius else 0.0))
    if kind == 'arc':
        return ('arc',) + tuple(_xy(D.first(node, k)) for k in ('start', 'mid', 'end'))
    if kind == 'circle':
        c, e = _xy(D.first(node, 'center')), _xy(D.first(node, 'end'))
        return ('circle', c, math.hypot(e[0] - c[0], e[1] - c[1]))
    if kind == 'poly':
        pts = []
        for p in D.first(node, 'pts')[1:]:               # corners, and arcs between them
            pts += [_xy(p)] if p[0] == 'xy' else arc_points(*[_xy(D.first(p, k)) for k in ('start', 'mid', 'end')])
        return ('poly', pts)
    if kind in ('ellipse', 'ellipse_arc'):               # KiCad 11
        keys = ('major_radius', 'minor_radius', 'rotation_angle') + (('start_angle', 'end_angle')
                                                                     if kind == 'ellipse_arc' else ())
        pts = ellipse_points(_xy(D.first(node, 'center')), *[float(D.first(node, k)[1]) for k in keys])
        return ('poly', pts[:-1]) if kind == 'ellipse' else ('pline', pts)
    return None


def in_order(nodes, place=None):
    """The gr_... graphics among a board's items, or the fp_... among a footprint's (place: its own frame to the
    board's), in the order of where they lie. Each KiCad sorts them its own way when it saves a board; this is the
    way of KiCad 9 and 10 for a footprint and of 10 and 11 for a board, so all of them give the same drawing."""
    def key(node):
        kind = str(node[0])[3:]
        pts = [_xy(p) for p in (D.first(node, k) for k in ('start', 'center', 'end', 'mid')) if p is not None]
        if kind == 'poly':
            pts = [_xy(p) for p in D.find(D.first(node, 'pts'), 'xy')]
        if place is None:
            return pts
        kinds = ('line', 'rect', 'arc', 'circle', 'poly')
        return (kinds.index(kind) if kind in kinds else len(kinds), len(pts),
                [tuple(round(v, 6) for v in place(p)) for p in pts])
    start = 'gr_' if place is None else 'fp_'
    return sorted((n for n in nodes if isinstance(n, list) and str(n[0]).startswith(start)
                   and str(n[0])[3:] not in ('text', 'text_box')), key=key)


def moved(shape, place, scale=(1.0, 1.0)):
    """A footprint's shape on the board: place gives the board's point for one of the footprint's, scale is the
    footprint's. With unequal scales a circle becomes an ellipse, and an arc part of one."""
    kind, even = shape[0], abs(scale[0] - scale[1]) < 1e-9
    if kind in ('poly', 'pline'):
        return (kind, [place(p) for p in shape[1]])
    if kind == 'circle':
        return ('circle', place(shape[1]), shape[2] * scale[0]) if even else \
            ('poly', [place(p) for p in ellipse_points(shape[1], shape[2], shape[2])[:-1]])
    if kind == 'arc' and not even:
        return ('pline', [place(p) for p in arc_points(*shape[1:])])
    return (kind,) + tuple(place(p) for p in shape[1:])


def placement(node):
    """(x, y, angle, (x scale, y scale)) of a footprint. KiCad 11 writes a transform (the footprint's own frame is
    scaled, then turned, then moved); KiCad 9 and 10 write (at x y angle)."""
    move = D.first(node, 'transform')
    if move is None:
        at = D.first(node, 'at')
        return float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0, (1.0, 1.0)
    x, y = _xy(D.first(move, 'translate'))
    return x, y, float(D.first(move, 'rotate')[1]), _xy(D.first(move, 'scale'))


def size_scale(scale, angle, round_=False):
    """How much the width and the height of a pad (or of its drill) grow with its footprint. angle is the pad's in the
    footprint's frame. What is round stays round and takes the mean, as in KiCad."""
    sx, sy = scale
    if sx == sy:
        return scale
    if round_:
        return ((sx + sy) / 2, (sx + sy) / 2)
    c2 = math.cos(math.radians(angle)) ** 2
    return (sx * c2 + sy * (1 - c2), sx * (1 - c2) + sy * c2)


def drill_size(pad, scale=(1.0, 1.0), angle=0.0):
    """The larger size of a pad's drill, 0.0 without one. scale and angle are as in size_scale."""
    drill = D.first(pad, 'drill')
    nums = [float(v) for v in drill[1:] if not isinstance(v, list) and re.match(r'^-?[\d.]+$', str(v))] \
        if drill else []
    # an oval with one number has it as its width and its height
    return max([v * k for v, k in zip(nums + nums, size_scale(scale, angle, 'oval' not in drill))]) if nums else 0.0


class Footprint:
    def __init__(self, node):
        self.lib_id = node[1]
        self.x, self.y, self.rot, self.scale = placement(node)
        self.side = 'bottom' if D.first(node, 'layer')[1].startswith('B.') else 'top'
        props = {p[1]: p[2] for p in D.find(node, 'property')}
        self.ref, self.value = props.get('Reference', ''), props.get('Value', '')
        attrs = [str(a) for attr in D.find(node, 'attr') for a in attr[1:]]
        self.dnp = 'dnp' in attrs
        self.edge = []                                   # Edge.Cuts shapes, board frame
        court, pads = [], []
        self.drill = 0.0
        for g in D.find(node, 'pad'):
            pat = D.first(g, 'at')
            c = self.place((float(pat[1]), float(pat[2])))
            turned = (float(pat[3]) if len(pat) > 3 else 0.0) - self.rot         # the file has the board's angle
            size = D.first(g, 'size')
            kx, ky = size_scale(self.scale, turned, g[3] == 'circle')
            half = max(float(size[1]) * kx, float(size[2]) * ky) / 2
            pads += [(c[0] - half, c[1] - half), (c[0] + half, c[1] + half)]
            self.drill = max(self.drill, drill_size(g, self.scale, turned))
        for g in in_order(node[2:], self.place):
            layer = D.first(g, 'layer')
            layer = layer[1] if layer else ''
            shape = graphic(g)
            if shape is None:
                continue
            shape = moved(shape, self.place, self.scale)
            if layer == 'Edge.Cuts':
                self.edge.append(shape)
            elif layer.endswith('.CrtYd'):
                court += shape_points(shape)
        pts = court or pads or [(self.x, self.y)]
        self.box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))

    def place(self, p):
        """The board's point for one of the footprint's own frame."""
        q = _turn((p[0] * self.scale[0], p[1] * self.scale[1]), self.rot)
        return (self.x + q[0], self.y + q[1])


def shape_points(shape):
    """Points that bound a shape."""
    kind = shape[0]
    if kind == 'line':
        return [shape[1], shape[2]]
    if kind == 'arc':
        return arc_points(*shape[1:])
    if kind == 'circle':
        (cx, cy), r = shape[1], shape[2]
        return [(cx - r, cy - r), (cx + r, cy + r)]
    return list(shape[1])


class Board:
    def __init__(self, path):
        self.path = path
        tree = D.parse(open(path, encoding='utf-8').read())
        assert tree[0] == 'kicad_pcb', path
        self.outline = []
        for g in in_order(tree[1:]):
            layer = D.first(g, 'layer')
            if layer is None or layer[1] != 'Edge.Cuts':
                continue
            shape = graphic(g)
            if shape is not None:
                self.outline.append(shape)
        self.footprints = [Footprint(f) for f in D.find(tree, 'footprint')]
        for f in self.footprints:
            self.outline += f.edge
        pts = [p for s in self.outline for p in shape_points(s)]
        self.bbox = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts),
                     max(p[1] for p in pts)) if pts else None
        general = D.first(tree, 'general')
        thick = D.first(general, 'thickness') if general else None
        self.thickness = float(thick[1]) if thick else None
        self.stackup, self.finish = [], None
        setup = D.first(tree, 'setup')
        stack = D.first(setup, 'stackup') if setup else None
        if stack:
            for layer in D.find(stack, 'layer'):
                t = D.first(layer, 'thickness')
                m = D.first(layer, 'material')
                self.stackup.append((layer[1], D.first(layer, 'type')[1] if D.first(layer, 'type') else '',
                                     float(t[1]) if t else None, m[1] if m else ''))
            fin = D.first(stack, 'copper_finish')
            self.finish = fin[1] if fin else None

    @property
    def size(self):
        x0, y0, x1, y1 = self.bbox
        return (x1 - x0, y1 - y0)

    def holes(self):
        """Mounting holes: footprints named H<n> or from a MountingHole library, with their drill."""
        out = [f for f in self.footprints
               if re.match(r'^H\d+$', f.ref) or 'MountingHole' in f.lib_id]
        return sorted(out, key=lambda f: _ref_key(f.ref))

    def connectors(self, extra=()):
        """Footprints J<n>, and any reference named in `extra`."""
        out = [f for f in self.footprints if re.match(r'^J\d+$', f.ref) or f.ref in extra]
        return sorted(out, key=lambda f: _ref_key(f.ref))

    def tabs(self):
        """Break-off tabs: footprints MB<n> or from a mouse-bite footprint (a row of stamp holes)."""
        out = [f for f in self.footprints if re.match(r'^MB\d+$', f.ref) or 'MouseBite' in f.lib_id]
        return sorted(out, key=lambda f: _ref_key(f.ref))

    def rails(self):
        """(left, top, right, bottom) in mm: how far the cuts inside the outline (a panel's routed slots) stay
        from its bounding box. None for a board with no cut inside, or one that is not a rectangle."""
        if not self.bbox:
            return None
        x0, y0, x1, y1 = self.bbox
        eps = 1e-6

        def on_edge(p):
            return abs(p[0] - x0) < eps or abs(p[0] - x1) < eps or abs(p[1] - y0) < eps or abs(p[1] - y1) < eps

        inner, edge_len = [], 0.0
        for s in self.outline:
            pts = shape_points(s)
            if all(on_edge(p) for p in pts):
                if s[0] == 'line':
                    edge_len += math.hypot(s[2][0] - s[1][0], s[2][1] - s[1][1])
                elif s[0] == 'poly':
                    edge_len += sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:] + pts[:1]))
            else:
                inner += pts
        if not inner or edge_len < 2 * (x1 - x0 + y1 - y0) - 1e-3:       # the outline is not the whole rectangle
            return None
        out = (min(p[0] for p in inner) - x0, min(p[1] for p in inner) - y0,
               x1 - max(p[0] for p in inner), y1 - max(p[1] for p in inner))
        return tuple(round(v, 4) for v in out) if min(out) > 0.5 else None


def _ref_key(ref):
    m = re.match(r'^([A-Za-z#]+)(\d*)', ref)
    return (m.group(1), int(m.group(2) or 0)) if m else (ref, 0)


if __name__ == '__main__':
    b = Board(sys.argv[1])
    print('outline: %d shapes, bbox %s' % (len(b.outline), b.bbox))
    for f in b.holes() + b.connectors(sys.argv[2:]):
        print('%-5s %-12s %-6s at %.2f, %.2f  box %s  drill %.2f%s' % (
            f.ref, f.value, f.side, f.x, f.y, tuple(round(v, 2) for v in f.box), f.drill, '  DNP' if f.dnp else ''))
    for row in b.stackup:
        print(row)
    print('finish', b.finish, 'thickness', b.thickness)
