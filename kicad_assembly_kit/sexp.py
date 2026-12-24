"""sexp: read a KiCad file (board, schematic) as nested lists.

    from kicad_assembly_kit import sexp
    tree = sexp.parse(open('board.kicad_pcb', encoding='utf-8').read())
    tree[0]                              # 'kicad_pcb'
    sexp.find(tree, 'footprint')         # every child list that starts with that word
    sexp.first(tree, 'general')          # the first one, or None

A list is a Python list whose first item is its keyword. A quoted string is a str with its escapes undone, and an
unquoted atom (a keyword or a number) is a Sym, which is a str too: compare either with ==, and turn a number into
one with float(). Early KiCad 9 left out one opening parenthesis in a board with teardrops; it is put back, as KiCad
does. Nothing here writes a file.
"""
import re


class Sym(str):
    """An unquoted atom (keyword or number), kept as it was read."""


_TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
_UNESC = {'n': '\n', 'r': '\r', 't': '\t', '\\': '\\', '"': '"'}


def parse(text):
    stack, cur = [], []
    for tok in _TOKEN.findall(text):
        if tok == '(':
            stack.append(cur)
            cur = []
        elif tok == ')':
            done = cur
            cur = stack.pop()
            cur.append(done)
        elif tok[0] == '"':
            cur.append(re.sub(r'\\(.)', lambda m: _UNESC.get(m.group(1), m.group(0)), tok[1:-1]))
        else:
            if tok == 'filter_ratio' and cur:            # early KiCad 9: "(curved_edges no)filter_ratio 0.9)"
                stack.append(cur)
                cur = []
            cur.append(Sym(tok))
    assert not stack and len(cur) == 1, 'unbalanced parentheses'
    return cur[0]


def find(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]


def first(node, key):
    for x in node:
        if isinstance(x, list) and x and x[0] == key:
            return x
    return None
