"""Does supply metal touch ground metal anywhere? Reads a layout file (DEF) and needs nothing else: python3 power_shorts.py LAYOUT.def

Why: a gap of 11.28 um beside an SRAM got power stripes 0.26 um wide, but the vias on them stayed 2.1 um wide, so each via also touched the
stripe of the other net. The IR-drop report found it, 50 minutes into the layout. This check finds it right after the power grid is made, and
again in the finished layout. It looks at drawn wires, vias and pin boxes, layer by layer, and shares no code with the tools that drew them.
"""
import re
import sys


def shapes(text, nets=('VPWR', 'VGND')):
    """{net: {layer: [(x0, y0, x1, y1)]}} in the units of the file."""
    vias = {}
    for line in section(text, 'VIAS').split('\n'):
        m = re.match(r'\s*- (\S+) ', line)
        if not m: continue
        f = {k: v.split() for k, v in re.findall(r'\+ (\w+) ([^+;]*)', line)}
        boxes = []
        if 'VIARULE' in f:
            (cx, cy), (sx, sy) = map(int, f['CUTSIZE']), map(int, f['CUTSPACING'])
            rows, cols = map(int, f.get('ROWCOL', (1, 1)))
            w, h = cols * cx + (cols - 1) * sx, rows * cy + (rows - 1) * sy
            e = list(map(int, f['ENCLOSURE']))
            for layer, ex, ey in ((f['LAYERS'][0], e[0], e[1]), (f['LAYERS'][2], e[2], e[3])):
                boxes.append((layer, (-w // 2 - ex, -h // 2 - ey, w // 2 + ex, h // 2 + ey)))
        for r in re.findall(r'\+ RECT (\S+) \( (-?\d+) (-?\d+) \) \( (-?\d+) (-?\d+) \)', line): boxes.append((r[0], tuple(map(int, r[1:]))))
        if not boxes: raise ValueError(f'cannot read the via {m[1]}')
        vias[m[1]] = boxes
    out = {n: {} for n in nets}
    add = lambda net, layer, box: out[net].setdefault(layer, []).append(box)
    net = None
    for line in section(text, 'SPECIALNETS').split('\n'):
        m = re.match(r'\s*- (\S+) ', line)
        if m: net = m[1]
        m = re.match(r'\s*(?:\+ ROUTED|NEW) (\S+) (\d+) (?:\+ SHAPE \w+ )?\( (-?\d+) (-?\d+) \)(?: \( (-?\d+|\*) (-?\d+|\*) \))?(?: ([A-Za-z]\S*))?', line)
        if not m:
            if re.match(r'\s*(\+ ROUTED|NEW) ', line): raise ValueError(f'cannot read "{line.strip()}"')
            continue
        if net not in out: continue
        layer, width, x, y = m[1], int(m[2]), int(m[3]), int(m[4])
        if m[5] or m[6]:
            x1, y1 = x if m[5] == '*' else int(m[5]), y if m[6] == '*' else int(m[6])
            dx, dy = (width // 2, 0) if x == x1 else (0, width // 2)
            add(net, layer, (min(x, x1) - dx, min(y, y1) - dy, max(x, x1) + dx, max(y, y1) + dy))
            x, y = x1, y1
        if m[7]:
            for layer, (a, b, c, d) in vias[m[7]]: add(net, layer, (x + a, y + b, x + c, y + d))
    for pin in re.split(r'\n\s*- ', section(text, 'PINS')):
        n = re.search(r'\+ NET (\S+)', pin)
        if not n or n[1] not in out: continue
        for port in pin.split('+ PORT')[1:]:
            x, y = map(int, re.search(r'\+ (?:PLACED|FIXED) \( (-?\d+) (-?\d+) \) N', port).groups())
            for layer, a, b, c, d in re.findall(r'\+ LAYER (\S+) \( (-?\d+) (-?\d+) \) \( (-?\d+) (-?\d+) \)', port):
                add(n[1], layer, (x + int(a), y + int(b), x + int(c), y + int(d)))
    return out


def section(text, name):
    m = re.search(rf'^{name} \d+ ;(.*?)^END {name}', text, re.S | re.M)
    return m[1] if m else ''


def shorts(text):
    """[(layer, box of one net, box of the other)] of all pairs that overlap or touch, and the number of shapes looked at."""
    s = shapes(text)
    (_, a), (_, b) = s.items()
    if not a or not b: raise ValueError('a power net has no metal at all')
    size, bad = 20000, set()                    # a grid of buckets, so that only neighbours are compared
    cover = lambda r: [(i, j) for i in range(r[0] // size, r[2] // size + 1) for j in range(r[1] // size, r[3] // size + 1)]
    for layer in set(a) & set(b):
        near = {}
        for r in b[layer]:
            for c in cover(r): near.setdefault(c, []).append(r)
        for q in a[layer]:
            for c in cover(q):
                for r in near.get(c, ()):
                    if q[0] <= r[2] and r[0] <= q[2] and q[1] <= r[3] and r[1] <= q[3]: bad.add((layer, q, r))
    return sorted(bad), sum(len(v) for n in s.values() for v in n.values())


def main():
    text = open(sys.argv[1], encoding='utf-8').read()
    bad, n = shorts(text)
    u = int(re.search(r'UNITS DISTANCE MICRONS (\d+)', text)[1])
    um = lambda r: '({:.3f}, {:.3f}) to ({:.3f}, {:.3f})'.format(*(x / u for x in r))
    for layer, q, r in bad[:5]: print(f'{layer}: VPWR {um(q)} touches VGND {um(r)}')
    print(f'{n} shapes of VPWR and VGND, {len(bad)} pairs touch')
    sys.exit(bool(bad))


if __name__ == '__main__': main()
