"""Cuts the VPWR stripes over the SRAMs out of a finished layout, so that the power check can be tested on a layout that is really wrong.
Each stripe is in the file twice, as a wire and as a box of the chip's VPWR pin. Both are metal, so both are cut.

  python test/power/cut.py STATE_IN.json OUT_FOLDER        writes OUT_FOLDER/cut.def and OUT_FOLDER/state_in.json
"""
import json
import os
import re
import sys

state, out = json.load(open(sys.argv[1])), sys.argv[2]
os.makedirs(out, exist_ok=True)
text = open(state['def']).read()
units = int(re.search(r'UNITS DISTANCE MICRONS (\d+)', text).group(1))
# x ranges of the SRAM blocks: 784.48 um wide, from the placement in the file
srams = [int(m.group(1)) for m in re.finditer(r'^\s*- \S+ RM_IHPSG13_1P_256x64\S* .*?\( (-?\d+) -?\d+ \)', text, re.M)]
assert srams, 'no SRAM in the layout'
inside = lambda x: any(a <= x <= a + 784.48 * units for a in srams)
start, end = text.index('SPECIALNETS'), text.index('END SPECIALNETS')
net, kept, cut = '', [], 0
for line in text[start:end].split('\n'):
    m = re.match(r'\s*- (\S+) ', line)
    if m: net = m.group(1)
    m = re.match(r'\s*(?:\+ ROUTED|NEW) Metal4 [1-9]\d* .*?\( (-?\d+) -?\d+ \) \( ', line)
    if net == 'VPWR' and m and inside(int(m.group(1))) and 'ROUTED' not in line and not line.rstrip().endswith(';'): cut += 1
    else: kept.append(line)
assert cut, 'no stripe found over an SRAM'
text = text[:start] + '\n'.join(kept) + text[end:]

pin = re.search(r'\n\s*- VPWR \+ NET VPWR .*?;', text, re.S)
boxes = 0


def ports(m):
    """One PORT: its boxes are relative to the place at its end."""
    global boxes
    at = int(re.search(r'\+ (?:PLACED|FIXED) \( (-?\d+) -?\d+ \) N', m.group(0)).group(1))
    keep = []
    for line in m.group(0).split('\n'):
        b = re.match(r'\s*\+ LAYER Metal4 \( (-?\d+) -?\d+ \) \( (-?\d+) ', line)
        if b and inside(at + (int(b.group(1)) + int(b.group(2))) // 2): boxes += 1
        else: keep.append(line)
    return '\n'.join(keep)


body = re.sub(r'\+ PORT.*?\+ (?:PLACED|FIXED) [^\n]*', ports, pin.group(0), flags=re.S)
text = text[:pin.start()] + body + text[pin.end():]
assert boxes == cut, f'{cut} stripes but {boxes} pin boxes'
state['def'] = os.path.join(os.path.abspath(out), 'cut.def')
open(state['def'], 'w').write(text)
json.dump(state, open(os.path.join(out, 'state_in.json'), 'w'))
print(f'{cut} VPWR stripes and their pin boxes over {len(srams)} SRAM cut')
