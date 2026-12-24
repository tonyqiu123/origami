"""Random words on random states: src/exec.v against the Python model written from SPEC.md."""
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
from origami import isa

n = int(sys.argv[1]) if len(sys.argv) > 1 else 50000
rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
b = os.path.join(HERE, 'build'); os.makedirs(b, exist_ok=True)
seen = set()
with open(b + '/vec.hex', 'w') as f:
    for i in range(n):
        w = isa.Word.decode(rng.getrandbits(64))
        if rng.random() < .3: w.fl = rng.choice((0, 8))
        if rng.random() < .2: w.d = 0
        m = isa.Model()
        m.m = [rng.choice((rng.getrandbits(8), 0, 255, 1)) for _ in range(32)]
        if rng.random() < .2: m.m[w.A] = m.m[w.B]
        if rng.random() < .2: m.m[w.A] = (w.fl & 7) << 5 | w.B
        m.m[0] |= 1; m.m[isa.UO] &= 0x3F
        before = list(m.m)
        end = m.step(w)
        after = list(m.m)
        # the model consumes the strobes; the datapath shows them
        if m.popped: after[isa.UO] |= 0x40
        if m.pushed is not None: after[isa.UO] |= 0x80
        seen.add((w.op, w.fl >> 3, before[0] >> (w.fl & 7) & 1))
        num = lambda x: int.from_bytes(bytes(x), 'little')
        f.write(f'{w.encode():016x}{num(before):064x}{num(after):064x}{end << 1 | w.commit:02x}\n')
assert len(seen) >= 60, len(seen)
subprocess.run(['iverilog', '-g2012', '-o', b + '/tb', f'-DN={n}', f'-DVEC="{b}/vec.hex"', HERE + '/tb_exec.v', ROOT + '/src/exec.v'], check=True)
sys.exit(subprocess.run(['vvp', '-n', b + '/tb']).returncode)
