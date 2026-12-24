"""Runs the uart cores' own test benches (github.com/alexforencich/verilog-uart, tb/) on the chip's RTL.

The core is compiled to a program, the program is proved, and a module with the core's name and ports is made
that has the chip inside (origami/wrap.py). The upstream test file is used as it is.

  python run_uart.py [uart_rx] [uart_tx]    --source runs the bench on the original core, to check the bench itself
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
CORE = os.path.join(ROOT, 'cores', 'build', 'alexforencich__verilog-uart__1b867e53af73')
CHIP = [os.path.join(ROOT, 'src', f) for f in ('slot.v', 'sheet.v', 'exec.v', 'link.v', 'mem.v')] + \
       [os.path.join(ROOT, 'test', 'sram_model', f) for f in ('RM_IHPSG13_1P_256x64_c2_bm_bist.v', 'RM_IHPSG13_1P_core_behavioral_bm_bist.v')]
UIO, UI, OUT, OE, UO = 192, 200, 224, 232, 240
bits = lambda a, n=8: [a + i for i in range(n)]
MAPS = {
    'uart_rx': (dict(rxd=[UIO], rst=[UI], m_axis_tready=[UI + 1]),
                dict(m_axis_tdata=bits(OUT), m_axis_tvalid=[UO], busy=[UO + 1], overrun_error=[UO + 2], frame_error=[UO + 3])),
    'uart_tx': (dict(s_axis_tdata=bits(UIO), rst=[UI], s_axis_tvalid=[UI + 1]),
                dict(txd=[UO], s_axis_tready=[UO + 1], busy=[UO + 2])),
}
PRESCALE = 5        # what the test benches set: 8 ns clock, 3 Mbaud, 8 clocks a bit
CLOCK_PS = 8000


def make(top, out):
    from origami.__main__ import as_dict, build
    from origami.wrap import wrapper
    ins, outs = MAPS[top]
    src = [os.path.join(CORE, 'rtl', top + '.v')]
    fixed = {'prescale': PRESCALE}
    r, d, proof = build(src, top, None, fixed, keep_rst=True, inputs=ins, outputs=outs)
    ports = {n: (dr, len(b)) for n, (dr, b) in d.ports.items()}
    os.makedirs(out, exist_ok=True)
    open(f'{out}/{top}_on_chip.v', 'w').write(wrapper(r, top, ports, ins, outs, CLOCK_PS, {'DATA_WIDTH': 8}, fixed))
    json.dump(as_dict(r, d, src, {}, fixed, proof), open(f'{out}/{top}.json', 'w'), indent=1)


def bench(top, out, source=False):
    from cocotb_test.simulator import run
    files = [os.path.join(CORE, 'rtl', top + '.v')] if source else [f'{out}/{top}_on_chip.v'] + CHIP
    run(python_search=[os.path.join(CORE, 'tb', top)], verilog_sources=files, toplevel=top, module='test_' + top,
        parameters={'DATA_WIDTH': 8}, defines=['SIM', 'FUNCTIONAL'], sim_build=f'{out}/sim_{top}{"_source" if source else ""}',
        extra_env={'PARAM_DATA_WIDTH': '8'}, timescale='1ns/1ps')


if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('-')] or ['uart_rx', 'uart_tx']
    out = os.path.join(HERE, 'build')
    for top in a:
        if '--source' not in sys.argv and '--bench' not in sys.argv: make(top, out)
        if '--make' not in sys.argv: bench(top, out, '--source' in sys.argv)
