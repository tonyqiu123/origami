"""Cuts the VPWR stripes over the SRAMs out of a finished layout, so that the power check can be tested on a layout that is really wrong.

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
state['def'] = os.path.join(os.path.abspath(out), 'cut.def')
open(state['def'], 'w').write(text[:start] + '\n'.join(kept) + text[end:])
json.dump(state, open(os.path.join(out, 'state_in.json'), 'w'))
print(f'{cut} VPWR stripes over {len(srams)} SRAM cut')
