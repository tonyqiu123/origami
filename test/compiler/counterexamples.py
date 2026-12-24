"""States in which an earlier compiler made a wrong program. Each was found by the proof (origami/prove.py), and each must now come
out right: python test/compiler/counterexamples.py

The proof covers every state. This keeps the known ones cheap to try, on the Python model of the datapath and without a solver.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'test', 'upstream')]
from origami import isa
from origami.__main__ import build
import run_uart

CASES = [
    # 2026-12-24. A table that patches one bit of a register ran in the same word as another update of that register. The table half
    # of a word wins, so it wrote the old bit over the new value: data_reg became 128. Fixed in schedule(), see clash().
    dict(core='uart_rx', state=dict(m_axis_tdata=251, m_axis_tvalid=1, rxd_reg=0, busy=0, overrun_error=0, frame_error=0, data_reg=250, prescale_reg=0, bit_cnt=0),
         inputs=dict(rxd=0, rst=0, m_axis_tready=1), expect=dict(data_reg=0, bit_cnt=10, prescale_reg=18, busy=1, m_axis_tvalid=0)),
]


def run(case):
    ins, outs = run_uart.MAPS[case['core']]
    r, d, _ = build([f"{run_uart.CORE}/rtl/{case['core']}.v"], case['core'], None, {'prescale': run_uart.PRESCALE}, do_prove=False,
                    keep_rst=True, inputs=ins, outputs=outs, log=lambda *a: None)
    m = isa.Model(); m.m = list(r.image)

    def put(a, x): m.m[a >> 3] = m.m[a >> 3] & ~(1 << (a & 7)) | x << (a & 7)
    for n, v in case['state'].items():
        for i, b in enumerate(d.regs[n]):
            if b in r.L.addr: put(r.L.addr[b], v >> i & 1 ^ r.L.inv[b])
            else: assert v >> i & 1 == r.p.facts.const[b], (n, i)
    for n, v in case['inputs'].items():
        for i, a in enumerate(ins[n]): put(a, v >> i & 1)
    for w in r.words: m.step(w)
    got = {n: sum((m.bit(r.L.addr[b]) ^ r.L.inv[b] if b in r.L.addr else r.p.facts.const[b]) << i for i, b in enumerate(d.regs[n])) for n in case['expect']}
    return got


if __name__ == '__main__':
    bad = 0
    for c in CASES:
        got = run(c); ok = got == c['expect']; bad += not ok
        print('ok  ' if ok else 'FAIL', c['core'], c['state'], '->', got, '' if ok else f"expected {c['expect']}")
    sys.exit(bool(bad))
