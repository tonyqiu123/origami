"""Moves one ground via of a finished layout onto the nearest supply stripe, so that power_shorts.py can be tested on a layout that is wrong.

  python3 test/power/plant_short.py LAYOUT.def OUT.def
"""
import re
import sys

text = open(sys.argv[1], encoding='utf-8').read()
a, b = text.index('\nSPECIALNETS'), text.index('\nEND SPECIALNETS')
nets = {m[1]: (m.start(), m.end()) for m in re.finditer(r'\n\s*- (VPWR|VGND) .*?;', text[a:b], re.S)}
stripes = [int(x) for x in re.findall(r'Metal4 [1-9]\d* \+ SHAPE STRIPE \( (-?\d+) ', text[a:b][slice(*nets['VPWR'])])]
via = re.compile(r'(Metal3 0 \+ SHAPE STRIPE \( )(-?\d+)( -?\d+ \) via3_4_\S+)')
s, e = nets['VGND']
m = via.search(text, a + s, a + e)
x = min(stripes, key=lambda v: abs(v - int(m[2])))
open(sys.argv[2], 'w', encoding='utf-8').write(text[:m.start()] + m[1] + str(x) + m[3] + text[m.end():])
print(f'the VGND via at x {m[2]} is now at x {x}, on a VPWR stripe')
