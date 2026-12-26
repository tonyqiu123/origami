"""States in which an earlier compiler made a wrong program. Each was found by the proof (origami/prove.py), and each must now come
out right: python test/compiler/counterexamples.py

The proof covers every state. This keeps the known ones cheap to try, on the Python model of the datapath and without a solver.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'test', 'upstream'), os.path.join(ROOT, 'programs')]
from origami import isa
from origami.build import build
from build import sources
import run_uart

CASES = [
    # 2026-12-24. A table that patches one bit of a register ran in the same word as another update of that register. The table half
    # of a word wins, so it wrote the old bit over the new value: data_reg became 128. Fixed in schedule(), see clash().
    dict(core='uart_rx', state=dict(m_axis_tdata=251, m_axis_tvalid=1, rxd_reg=0, busy=0, overrun_error=0, frame_error=0, data_reg=250, prescale_reg=0, bit_cnt=0),
         inputs=dict(rxd=0, rst=0, m_axis_tready=1), expect=dict(data_reg=0, bit_cnt=10, prescale_reg=18, busy=1, m_axis_tvalid=0)),
    # 2026-12-24. The register shifts right, but its top bit stays. The table that keeps the bit ran in a later word than the shift, so it
    # read the new byte. Such a table now shares the word with its byte operation, see "tied" in compile.py.
    dict(pool='uart_tx_ben_marshall', options=dict(seed=1, abc=True), state={'core.fsm_state': 2, 'core.cycle_counter': 104, 'core.data_to_send': 0xA4, 'core.bit_counter': 3},
         inputs=dict(in_valid=0, in_data=0, ui_in=0), expect={'core.data_to_send': 0xD2, 'core.bit_counter': 4, 'core.cycle_counter': 0, 'core.fsm_state': 2}),
] + [
    # 2026-12-24. A ring of values that wait for each other is broken by computing one early. The value was the guard of a byte operation, which can
    # only read flags, but it was put elsewhere. The compiler's own random check caught it, so building without an error is the test.
    dict(pool='spi_master_nandland', options=dict(seed=s, abc=True, shrinks=3), state={}, inputs={}, expect={}) for s in (9, 12, 31)
]


def run(case):
    if 'pool' in case:
        core = next(c for c in json.load(open(os.path.join(ROOT, 'cores', 'pool.json')))['cores'] if c['name'] == case['pool'])
        top, files = sources(core)
        r, d, _ = build(files, top, do_prove=False, log=lambda *a: None, **case['options'])
        ins = r.p.inputs
    else:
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


def refused():
    """2026-12-25. Yosys keeps six decimals of a real number that is handed to a module as a parameter, so 0.5e-6 became 0. The proof of the WS2812 driver was
    then right about another circuit, and its bench on the chip found out. Such a design is refused now."""
    from origami.front import Design, SourceError
    text = """module pulse #(parameter real HIGH = 0.4e-6) (input wire clk, input wire rst, output reg [2:0] n);
    localparam TIMES = $rtoi(HIGH * 6e6 + 0.5);
    always @(posedge clk) n <= rst || n == TIMES ? 3'd0 : n + 3'd1;
endmodule
module real_parameter (input wire clk, input wire rst, output wire [2:0] uo_out); pulse%s p(.clk(clk), .rst(rst), .n(uo_out)); endmodule
"""
    with tempfile.TemporaryDirectory() as d:
        for name, how, fine in (('default', '', True), ('override', ' #(.HIGH(0.5e-6))', False)):
            f = os.path.join(d, name + '.v')
            with open(f, 'w') as o: o.write(text % how)
            try: Design([f], 'real_parameter'); ok, why = fine, 'accepted'
            except SourceError as e: ok, why = not fine and 'real number' in str(e), str(e)[-200:]
            print('ok  ' if ok else 'FAIL', 'a real parameter,', name + ':', why); yield ok


def example():
    """2026-12-26. An example of the solver gave a wrong value for a node that was in no question yet. The search for constant registers of an open S/PDIF
    receiver then asked the same question for ever, and the core was listed as one for which the time ran out."""
    from origami.aig import Aig
    g = Aig(); a, b = g.pi('a'), g.pi('b'); s = g.solver()
    ok = s.sat([a, b ^ 1]) and s.values([a, b, g.and_(a, b ^ 1), g.or_(a, b) ^ 1]) == [1, 0, 1, 0]
    print('ok  ' if ok else 'FAIL', 'the example of the solver, for nodes that it was not asked about'); yield ok


if __name__ == '__main__':
    bad = sum(not ok for ok in (*refused(), *example()))
    for c in CASES:
        got = run(c); ok = got == c['expect']; bad += not ok
        print('ok  ' if ok else 'FAIL', c.get('core') or c['pool'], c.get('options', ''), c['state'], '->', got, '' if ok else f"expected {c['expect']}")
    sys.exit(bool(bad))
